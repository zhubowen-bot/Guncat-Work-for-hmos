import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView } from './gen-prod/ContextLegacyIngest.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

class FaultDriver extends SqlDriver {
  constructor() {
    super(); this.db = new DatabaseSync(':memory:');
    this.watch = false; this.execCount = 0; this.failAt = 0; this.failures = 0;
  }
  execute(sql, binds = []) {
    if (this.watch) {
      this.execCount++;
      if (this.failAt > 0 && this.execCount === this.failAt) {
        this.failures++;
        throw new Error('INJECTED_SQL_FAILURE_AT_' + this.execCount);
      }
    }
    if (sql.startsWith('CREATE')) { this.db.exec(sql); return; }
    this.db.prepare(sql).run(...binds);
  }
  query(sql, binds = []) { return this.db.prepare(sql).all(...binds); }
  begin() { this.db.exec('BEGIN IMMEDIATE'); }
  commit() { this.db.exec('COMMIT'); }
  rollback() { try { this.db.exec('ROLLBACK'); } catch (e) {} }
}
function profile() {
  const p = new ContextProfile();
  p.provider = 'deepseek'; p.model = 'deepseek-v4'; p.protocol = 'openai-completions';
  p.baseUrl = 'https://api.deepseek.com'; p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = true; p.uploadAllImagesViaFilesApi = true;
  return p;
}
const P = (o) => JSON.parse(o.resultJson);
const SUMMARY = {
  summaryText: 'fault-injection handoff summary: goal preserved; next: verify recovery.',
  complete: true, finishReason: 'stop', estimatedOutputTokens: 20, maxOutputTokens: 32768,
  promptTokens: 90, completionTokens: 20, hasToolCalls: false, responseHash: hash.sha256Hex('fault-summary'),
};

function prefixToCompaction(driver) {
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-ff', profile()).ok);
  const msgs = [];
  const u0 = new LegacyMessageView(); u0.id = 'FF-U0'; u0.role = 'user'; u0.content = 'task with exact evidence';
  msgs.push(u0);
  for (let i = 0; i < 12; i++) {
    const m = new LegacyMessageView(); m.id = 'FF-' + i; m.role = i % 2 === 0 ? 'user' : 'assistant';
    m.content = ('fault-injection history ' + i + ': ' + 'evidence-cache-prefix ').repeat(40);
    msgs.push(m);
  }
  assert.ok(svc.ingestConversation('ing-ff', msgs, null).ok);
  assert.ok(svc.pinItem('pin-ff', 'user_message', 'item-ff', 'FF-U0', 'PIN: keep exact evidence').ok);
  const cr = svc.requestCompaction('creq-ff'); assert.ok(cr.ok, cr.resultJson); const ca = P(cr);
  assert.equal(ca.ok, true);
  const ar = svc.armAttempt('carm-ff', ca.attemptId, 0); assert.ok(ar.ok); assert.equal(P(ar).ok, true);
  return { actor, svc, attemptId: ca.attemptId };
}

test('per-statement fault injection: a crash at every SQL write inside compaction commit rolls back fully (old state/frame/ledger/archive unchanged); retry same txn succeeds and matches reference', () => {
  // reference execution
  const refDriver = new FaultDriver();
  const ref = prefixToCompaction(refDriver);
  const refBefore = ContextDigest.stateDigest(ref.svc.getState(), hash);
  const refFrameBefore = ContextProjection.composeFrame(ref.svc.getState(), hash).bytes;
  refDriver.watch = true; refDriver.execCount = 0; refDriver.failAt = 0;
  const okIns = ref.svc.recordCompactionResult('cres-ff-target', ref.attemptId, SUMMARY, '', 'auto', 5);
  assert.ok(okIns.ok, okIns.resultJson);
  assert.equal(P(okIns).status, 'INSTALLED');
  const totalStatements = refDriver.execCount;
  refDriver.watch = false;
  assert.ok(totalStatements >= 20, 'expected many SQL writes in compaction commit, got ' + totalStatements);
  const refDigest = ContextDigest.stateDigest(ref.svc.getState(), hash);
  const refFrame = ContextProjection.composeFrame(ref.svc.getState(), hash).bytes;
  assert.notEqual(refDigest, refBefore);
  assert.notEqual(refFrame, refFrameBefore);

  for (let k = 1; k <= totalStatements; k++) {
    const driver = new FaultDriver();
    const run = prefixToCompaction(driver);
    const before = ContextDigest.stateDigest(run.svc.getState(), hash);
    const frameBefore = ContextProjection.composeFrame(run.svc.getState(), hash).bytes;
    const cpsBefore = run.svc.getState().checkpoints.length;
    const archivedRows = driver.query('SELECT COUNT(*) AS c FROM archived_items', [])[0].c;
    driver.watch = true; driver.execCount = 0; driver.failAt = k;
    const failed = run.svc.recordCompactionResult('cres-ff-target', run.attemptId, SUMMARY, '', 'auto', 5);
    driver.watch = false; driver.failAt = 0;
    assert.equal(failed.ok, false, 'fault at statement ' + k + ' must fail the transaction: ' + failed.resultJson);
    assert.equal(driver.failures >= 1, true, 'fault at statement ' + k + ' was never triggered');
    // full rollback: no visible mutation, no partial ledger/archive/checkpoint, no stale in-memory state
    assert.equal(ContextDigest.stateDigest(run.svc.getState(), hash), before, 'digest changed after rollback at k=' + k);
    assert.equal(ContextProjection.composeFrame(run.svc.getState(), hash).bytes, frameBefore, 'frame changed after rollback at k=' + k);
    assert.equal(run.svc.getState().checkpoints.length, cpsBefore, 'checkpoint leaked at k=' + k);
    assert.equal(ContextSqlStore.lookupLedger(driver, 'cres-ff-target'), null, 'ledger row leaked at k=' + k);
    assert.equal(driver.query('SELECT COUNT(*) AS c FROM archived_items', [])[0].c, archivedRows, 'archive row leaked at k=' + k);
    assert.equal(driver.query('SELECT COUNT(*) AS c FROM items', [])[0].c, driver.query("SELECT COUNT(*) AS c FROM items WHERE item_id NOT LIKE 'x%'", [])[0].c);
    assert.equal(run.svc.getState().attempts.find(a => a.attemptId === run.attemptId).state, 'armed');

    // retry same txn after fault cleared succeeds and produces reference digest/frame
    const retried = run.svc.recordCompactionResult('cres-ff-target', run.attemptId, SUMMARY, '', 'auto', 5);
    assert.ok(retried.ok, 'retry after k=' + k + ' failed: ' + retried.resultJson + ' ' + retried.message);
    assert.equal(P(retried).status, 'INSTALLED', 'retry after k=' + k + ': ' + retried.resultJson);
    assert.equal(ContextDigest.stateDigest(run.svc.getState(), hash), refDigest, 'digest mismatch after retry k=' + k);
    assert.equal(ContextProjection.composeFrame(run.svc.getState(), hash).bytes, refFrame, 'frame mismatch after retry k=' + k);
  }
});

test('adversarial state machine: stale plan/compaction candidates rejected, accepted input never lost across compaction/tool batch, late tool result rejected after abort, duplicate recovery/idempotency safe', () => {
  const driver = new FaultDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-adv', profile()).ok);

  // 1) stale prepared turn plan after history mutation is rejected by armAttempt
  const in1 = svc.acceptInput('acc-adv1', 'client-adv1', 'p1');
  assert.ok(in1.ok, in1.resultJson);
  const input1 = P(in1).inputId;
  const prep1 = svc.prepareTurn('prep-adv1', { [input1]: 'first real task input' });
  assert.ok(prep1.ok, prep1.resultJson); const plan1 = P(prep1);
  assert.equal(plan1.status, 'TURN_PLAN');
  // mutate tail while plan is prepared (steer/harness message arrives)
  assert.equal(P(svc.recordUserMessage('steer-during-prep', '[用户插话] arrive while preparing', 'steer', 'legacy:SteerMid')).ok, true);
  const arm1 = svc.armAttempt('arm-adv1', plan1.attemptId, 0);
  assert.ok(arm1.ok);
  assert.equal(P(arm1).ok, false);
  assert.equal(P(arm1).code, 'STALE_PLAN');
  assert.equal(svc.failAttempt('fail-adv1', plan1.attemptId, 'stale_plan').ok, true);
  // history still intact (user input + steer), new plan allowed and accepts new input
  const prep2 = svc.prepareTurn('prep-adv2', {});
  assert.ok(prep2.ok, prep2.resultJson); const plan2 = P(prep2);
  const frame2 = svc.requestFrameJson();
  assert.match(frame2, /first real task input/);
  assert.match(frame2, /arrive while preparing/);
  assert.equal(svc.armAttempt('arm-adv2', plan2.attemptId, 0).ok, true);
  assert.equal(P(svc.armAttempt('arm-adv2-replay', plan2.attemptId, 0)).ok, false); // already armed
  // complete with tool call -> open batch; accept new user input while batch in flight
  const done2 = svc.completeTurn('done-adv2', plan2.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls', toolCalls: [{ name: 'view_image', argsJson: '{"path":"a.png"}' }],
    promptTokens: 500, completionTokens: 20, responseHash: hash.sha256Hex('adv-2'),
  });
  assert.ok(done2.ok, done2.resultJson); const d2 = P(done2);
  const in2 = svc.acceptInput('acc-adv2', 'client-adv2', 'p2');
  assert.ok(in2.ok, in2.resultJson); const input2 = P(in2).inputId;
  // prepareTurn blocked while batch open; accepted input preserved as accepted
  const blocked = svc.prepareTurn('prep-blocked', {});
  assert.ok(blocked.ok); assert.equal(P(blocked).ok, false); assert.equal(P(blocked).code, 'BLOCKED_IN_FLIGHT');
  assert.equal(svc.getState().inputs.find(i => i.inputId === input2).state, 'accepted');
  // late/double result before begin rejected; abort batch seals; late result after abort rejected
  const callUid = d2.callUids[0];
  assert.equal(P(svc.beginToolExecution('tb-adv', d2.batchId, callUid)).ok, true);
  assert.equal(P(svc.recordToolResult('tr-adv-pre', d2.batchId, callUid, 'partial', false)).status, 'TOOL_BATCH_SEALED');
  const aborted = svc.abortToolBatch('abort-adv', d2.batchId, '(取消)');
  assert.ok(aborted.ok); assert.equal(P(aborted).status, 'TOOL_BATCH_SEALED');
  const late = svc.recordToolResult('tr-adv-late', d2.batchId, callUid, 'late result', false);
  assert.ok(late.ok); assert.equal(P(late).ok, false); assert.equal(P(late).code, 'BATCH_NOT_OPEN');
  // duplicate recovery/open is harmless (no extra items/outputs)
  const itemsBeforeRecover = svc.getState().items.length;
  const rec1 = svc.recoverAfterRestart('rec-adv-1'); assert.ok(rec1.ok); assert.equal(P(rec1).status, 'CLEAN');
  const rec2 = svc.recoverAfterRestart('rec-adv-2'); assert.ok(rec2.ok); assert.equal(P(rec2).status, 'CLEAN');
  assert.equal(svc.getState().items.length, itemsBeforeRecover);

  // 2) compaction in flight while new input accepted: input must NOT disappear when checkpoint installs
  const prep3 = svc.prepareTurn('prep-adv3', { [P(in2).inputId]: 'second real task input' });
  // Note accepted input materializes only at prepareTurn; since input2 accepted after prep2, prep3 materializes it
  assert.ok(prep3.ok, prep3.resultJson); const plan3 = P(prep3);
  assert.ok(svc.armAttempt('arm-adv3', plan3.attemptId, 0).ok);
  assert.equal(P(svc.armAttempt('arm-adv3-dup', plan3.attemptId, 0)).ok, false);
  const done3 = svc.completeTurn('done-adv3', plan3.attemptId, {
    text: 'checkpoint answer', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 510, completionTokens: 12, responseHash: hash.sha256Hex('adv-3'),
  });
  assert.ok(done3.ok, done3.resultJson); assert.equal(P(done3).status, 'RUN_COMPLETED');
  const in2Rec = svc.getState().inputs.find(i => i.inputId === input2);
  assert.equal(in2Rec.state, 'materialized');
  assert.equal(svc.getState().itemDeliveries.find(d => d.itemId === in2Rec.materializedItemId).state, 'sampled');

  // request compaction; accept a brand-new input while compaction attempt is prepared/armed
  const creq = svc.requestCompaction('creq-adv'); assert.ok(creq.ok); const ca = P(creq); assert.equal(ca.ok, true);
  assert.equal(svc.armAttempt('carm-adv', ca.attemptId, 0).ok, true);
  assert.ok(P(svc.armAttempt('carm-adv', ca.attemptId, 0)).ok);
  const inDuring = svc.acceptInput('acc-during-compact', 'client-during', 'p-during');
  assert.ok(inDuring.ok, inDuring.resultJson); const duringId = P(inDuring).inputId;
  assert.equal(svc.getState().inputs.find(i => i.inputId === duringId).state, 'accepted');
  // stale compaction candidate: a direct harness message changes headSequence while compaction armed
  assert.equal(P(svc.recordUserMessage('msg-during-compaction', '[并发消息] arrives during compaction', 'steer', 'legacy:CompMid')).ok, true);
  const staleCp = svc.recordCompactionResult('cres-adv-stale', ca.attemptId, {
    summaryText: 'stale summary must not install', complete: true, finishReason: 'stop', estimatedOutputTokens: 10, maxOutputTokens: 32768,
    promptTokens: 50, completionTokens: 10, hasToolCalls: false, responseHash: hash.sha256Hex('stale-cp'),
  }, '', 'manual', 3);
  assert.ok(staleCp.ok); const staleObj = P(staleCp);
  assert.equal(staleObj.status, ''); // not installed
  assert.equal(staleObj.code, 'STALE_PLAN');
  assert.equal(svc.getState().checkpoints.length, 0);
  assert.equal(svc.getState().compactionRecords.filter(r => r.installed).length, 0);
  // new compaction succeeds and must keep the concurrently accepted input + concurrent message
  const creq2 = svc.requestCompaction('creq-adv2'); assert.ok(creq2.ok); const ca2 = P(creq2); assert.equal(ca2.ok, true);
  assert.equal(svc.armAttempt('carm-adv2', ca2.attemptId, 0).ok, true);
  assert.equal(P(svc.armAttempt('carm-adv2', ca2.attemptId, 0)).ok, true);
  // Another new input accepted right before install
  const inBeforeInstall = svc.acceptInput('acc-before-install', 'client-before', 'p-before');
  assert.ok(inBeforeInstall.ok); const beforeInstallId = P(inBeforeInstall).inputId;
  const cres = svc.recordCompactionResult('cres-adv-ok', ca2.attemptId, {
    summaryText: 'valid handoff summary preserving all work state', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 12, maxOutputTokens: 32768, promptTokens: 60, completionTokens: 12, hasToolCalls: false,
    responseHash: hash.sha256Hex('ok-cp'),
  }, '', 'manual', 4);
  assert.ok(cres.ok, cres.resultJson); assert.equal(P(cres).status, 'INSTALLED');
  assert.equal(svc.getState().inputs.find(i => i.inputId === duringId).state, 'accepted');
  assert.equal(svc.getState().inputs.find(i => i.inputId === beforeInstallId).state, 'accepted');
  const prep4 = svc.prepareTurn('prep-adv4', { [duringId]: 'input accepted during compaction', [beforeInstallId]: 'input accepted just before install' });
  assert.ok(prep4.ok, prep4.resultJson + ' ' + prep4.message); const plan4 = P(prep4);
  const frame4 = svc.requestFrameJson();
  assert.match(frame4, /input accepted during compaction/);
  assert.match(frame4, /input accepted just before install/);
  // the concurrent message that preceded the successful compaction is summarized into archive evidence
  assert.ok(ContextSqlStore.loadAllArchivedItems(driver).some(it => it.text.includes('arrives during compaction')));
  assert.match(frame4, /valid handoff summary preserving all work state/);
  assert.equal(svc.getState().inputs.find(i => i.inputId === duringId).state, 'materialized');
  assert.equal(svc.getState().inputs.find(i => i.inputId === beforeInstallId).state, 'materialized');
  // late duplicate compaction result for already installed attempt rejected, history intact
  const dup = svc.recordCompactionResult('cres-adv-dup', ca2.attemptId, {
    summaryText: 'duplicate must not install', complete: true, finishReason: 'stop', estimatedOutputTokens: 10, maxOutputTokens: 32768,
    promptTokens: 50, completionTokens: 10, hasToolCalls: false, responseHash: hash.sha256Hex('dup-cp'),
  }, '', 'manual', 1);
  assert.ok(dup.ok); assert.equal(P(dup).ok, false);
  assert.equal(svc.getState().checkpoints.length, 1);
  // stale completeTurn for plan4 after failing attempt rejected
  assert.ok(svc.failAttempt('fail-adv4', plan4.attemptId, 'cancel').ok);
  const lateComplete = svc.completeTurn('done-adv4-late', plan4.attemptId, {
    text: 'late', complete: true, finishReason: 'stop', toolCalls: [], promptTokens: 1, completionTokens: 1, responseHash: hash.sha256Hex('late'),
  });
  assert.ok(lateComplete.ok); assert.equal(P(lateComplete).ok, false);
});

import { ContextKernel, CompleteResponse, SummaryResponse } from './gen-prod/ContextKernel.ts';
import { ContextFork } from './gen-prod/ContextFork.ts';

test('fork makes prior armed turn/compaction attempts stale: late completions are rejected and never leak into T2', () => {
  const driver = new FaultDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-fork-stale', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'FS-U1'; u.role = 'user'; u.content = 'question before fork';
  assert.ok(svc.ingestConversation('ing-fork-stale', [u], null).ok);
  const st = actor.state;
  const userId = st.items.find(it => it.kind === 'user_message' && it.legacyRef === 'legacy:FS-U1').itemId;

  // armed turn attempt on T1, then fork T2 after the question
  const kernel = new ContextKernel(st, hash);
  const prep = kernel.prepareTurn({});
  assert.equal(prep.ok, true, prep.code);
  assert.equal(kernel.armAttempt(prep.attemptId, 0).ok, true);
  const fork = ContextFork.forkThread(st, 'T1', userId, 'after_item', hash);
  assert.equal(fork.threadId, 'T2');
  const resp = new CompleteResponse();
  resp.text = 'stale T1 answer'; resp.complete = true; resp.finishReason = 'stop'; resp.responseHash = 'stale-t';
  const late = kernel.completeTurn(prep.attemptId, resp);
  assert.equal(late.ok, false);
  assert.equal(late.code, 'STALE_PLAN');
  assert.equal(st.attempts.find(a => a.attemptId === prep.attemptId).state, 'rejected');
  assert.equal(st.items.some(it => it.kind === 'assistant_message' && it.text === 'stale T1 answer'), false);
  assert.equal(st.activeThreadId, 'T2');

  // armed compaction attempt on T1: fork then late summary must be rejected and not install a checkpoint
  const st2 = ContextStateOps.newState(profile(), hash);
  const u2 = ContextStateOps.appendUserMessage(st2, 'question before compact fork');
  const k2 = new ContextKernel(st2, hash);
  const creq = k2.requestCompaction();
  assert.equal(creq.ok, true, creq.code);
  assert.equal(k2.armAttempt(creq.attemptId, 0).ok, true);
  const fork2 = ContextFork.forkThread(st2, 'T1', u2.itemId, 'after_item', hash);
  assert.equal(st2.checkpoints.length, 1, 'only fork checkpoint exists');
  const sum = new SummaryResponse();
  sum.summaryText = 'stale T1 summary'; sum.complete = true; sum.finishReason = 'stop';
  sum.estimatedOutputTokens = 8; sum.maxOutputTokens = 32768; sum.promptTokens = 10; sum.completionTokens = 8;
  sum.responseHash = 'stale-cp';
  const cpLate = k2.recordCompactionResult(creq.attemptId, sum, '', 'manual', 1);
  assert.equal(cpLate.ok, false);
  assert.equal(cpLate.code, 'STALE_PLAN');
  assert.equal(st2.checkpoints.length, 1, 'stale summary must not add checkpoint');
  assert.equal(st2.checkpoints[0].checkpointId, fork2.checkpointId);
  assert.equal(st2.compactionRecords.filter(r => r.installed).length, 0);
  assert.equal(st2.items.some(it => it.kind === 'compaction_summary'), false);
});

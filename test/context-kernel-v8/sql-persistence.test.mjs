import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextKernel, CompleteResponse, ToolCallRequest } from './gen-prod/ContextKernel.ts';
import { ContextDeliveryOps } from './gen-prod/ContextDeliveryOps.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver, LedgerEntry } from './gen-prod/ContextSqlStore.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

class NodeSqliteDriver extends SqlDriver {
  constructor() { super(); this.db = new DatabaseSync(':memory:'); this.inTx = false; this.failBeforeCommit = false; this.failAfterCommit = false; }
  execute(sql, binds = []) {
    if (sql.startsWith('CREATE')) { this.db.exec(sql); return; }
    this.db.prepare(sql).run(...binds);
  }
  query(sql, binds = []) {
    return this.db.prepare(sql).all(...binds);
  }
  begin() { this.db.exec('BEGIN IMMEDIATE'); this.inTx = true; }
  commit() {
    if (this.failBeforeCommit) { this.failBeforeCommit = false; throw new Error('SIMULATED_COMMIT_FAILURE_BEFORE'); }
    this.db.exec('COMMIT'); this.inTx = false;
    if (this.failAfterCommit) { this.failAfterCommit = false; throw new Error('SIMULATED_COMMIT_LOST_RESPONSE'); }
  }
  rollback() {
    if (this.inTx) { this.db.exec('ROLLBACK'); this.inTx = false; }
  }
}

function profile() {
  const p = new ContextProfile();
  p.provider = 'deepseek'; p.model = 'deepseek-v4'; p.protocol = 'openai-completions';
  p.baseUrl = 'https://api.deepseek.com'; p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = true; p.uploadAllImagesViaFilesApi = true;
  return p;
}

test('production SQL store: full kernel state commit/load roundtrip preserves digest and byte-identical cache prefix', () => {
  const driver = new NodeSqliteDriver();
  ContextSqlStore.init(driver);
  const state = ContextStateOps.newState(profile(), hash);
  const kernel = new ContextKernel(state, hash);
  const inp = ContextDeliveryOps.acceptInput(state, 'c1', 'payload');
  const texts = {}; texts[inp.inputId] = 'hello kernel';
  const prep = kernel.prepareTurn(texts);
  assert.equal(prep.ok, true);
  assert.equal(kernel.armAttempt(prep.attemptId, 1000).ok, true);
  const tc = new ToolCallRequest(); tc.name = 'read_file'; tc.argsJson = '{"path":"a.ts"}';
  const resp = new CompleteResponse(); resp.text = 'checking'; resp.toolCalls = [tc]; resp.responseHash = 'rh1';
  assert.equal(kernel.completeTurn(prep.attemptId, resp).ok, true);
  const batch = state.toolBatches[0];
  assert.equal(kernel.beginToolExecution(batch.batchId, batch.calls[0].callUid).ok, true);
  assert.equal(kernel.recordToolResult(batch.batchId, batch.calls[0].callUid, 'file content').ok, true);
  const preDigest = ContextDigest.stateDigest(state, hash);
  const preFrame = ContextProjection.buildRequestFrame(state, hash);

  ContextSqlStore.commitState(driver, state, 'txn-1', 'test-command', 1, hash, preDigest, '{}');
  const loaded = ContextSqlStore.loadState(driver);
  assert.equal(ContextDigest.stateDigest(loaded, hash), preDigest);
  const replayedFrame = ContextProjection.buildRequestFrame(loaded, hash);
  assert.equal(replayedFrame.bytes, preFrame.bytes);
  assert.equal(replayedFrame.hash, preFrame.hash);
  const led = ContextSqlStore.lookupLedger(driver, 'txn-1');
  assert.equal(led.txnId, 'txn-1');
  assert.equal(led.postDigest, preDigest);
});

test('production SQL store: before-commit failure rolls back; commit-lost-response keeps committed state recoverable from ledger', () => {
  const driver = new NodeSqliteDriver();
  ContextSqlStore.init(driver);
  const state1 = ContextStateOps.newState(profile(), hash);
  ContextStateOps.appendUserMessage(state1, 'base state');
  const f1 = ContextProjection.buildRequestFrame(state1, hash);
  const d1 = ContextDigest.stateDigest(state1, hash);
  ContextSqlStore.commitState(driver, state1, 'txn-a', 'cmd-a', 1, hash, d1, '{}');

  // before-commit failure: rollback, no ledger row, old state intact
  const state2 = JSON.parse(JSON.stringify(state1));
  ContextStateOps.appendUserMessage(state2, 'must rollback');
  driver.failBeforeCommit = true;
  assert.throws(() => ContextSqlStore.commitState(driver, state2, 'txn-b', 'cmd-b', 1, hash, '', '{}'), /SIMULATED_COMMIT_FAILURE_BEFORE/);
  assert.equal(ContextSqlStore.lookupLedger(driver, 'txn-b'), null);
  const afterRollback = ContextSqlStore.loadState(driver);
  assert.equal(ContextDigest.stateDigest(afterRollback, hash), d1);
  const fAfterRollback = ContextProjection.buildRequestFrame(afterRollback, hash);
  assert.equal(fAfterRollback.hash, f1.hash);

  // after-commit response lost: ledger row exists, new state persisted, reload matches
  const state3 = JSON.parse(JSON.stringify(state1));
  ContextStateOps.appendUserMessage(state3, 'committed despite lost response');
  const d3 = ContextDigest.stateDigest(state3, hash);
  driver.failAfterCommit = true;
  assert.throws(() => ContextSqlStore.commitState(driver, state3, 'txn-c', 'cmd-c', 1, hash, d3, '{}'), /SIMULATED_COMMIT_LOST_RESPONSE/);
  const led = ContextSqlStore.lookupLedger(driver, 'txn-c');
  assert.notEqual(led, null);
  assert.equal(led.postDigest, d3);
  const afterLost = ContextSqlStore.loadState(driver);
  assert.equal(ContextDigest.stateDigest(afterLost, hash), d3);
  const payload = ContextProjection.buildRequestFrame(afterLost, hash);
  assert.ok(payload.bytes.startsWith(f1.bytes));
});

import { ContextActor } from './gen-prod/ContextActor.ts';

test('production actor: ledger idempotency, commit-unknown reconciliation, reopen state/prefix consistent', () => {
  const driver = new NodeSqliteDriver();
  const hashP = hash;
  const actor = new ContextActor(driver, hashP, 1);
  actor.state = ContextStateOps.newState(profile(), hashP);
  // seed initial state via submit
  let out = actor.submit('txn-seed', 'seed', (st) => { ContextStateOps.appendUserMessage(st, 'seed message'); return '{"ok":true}'; });
  assert.equal(out.ok, true);
  const rSeed = ContextProjection.buildRequestFrame(actor.state, hashP);

  // idempotent replay same txnId does not duplicate item
  const countBefore = actor.state.items.length;
  out = actor.submit('txn-seed', 'seed', (st) => { ContextStateOps.appendUserMessage(st, 'duplicate must not commit'); return '{}'; });
  assert.equal(out.ok, true); assert.equal(out.replayed, true);
  assert.equal(actor.state.items.length, countBefore);

  // commit succeeds but response lost -> actor reconciles from ledger and keeps committed state
  driver.failAfterCommit = true;
  out = actor.submit('txn-lost', 'append', (st) => { ContextStateOps.appendUserMessage(st, 'committed lost response'); return '{"ok":true}'; });
  assert.equal(out.ok, true); assert.equal(out.replayed, true);
  assert.equal(actor.state.items.some(i => i.text === 'committed lost response'), true);
  const rLost = ContextProjection.buildRequestFrame(actor.state, hashP);
  assert.ok(rLost.bytes.startsWith(rSeed.bytes));

  // before commit failure -> no state change, no ledger
  const digestBefore = ContextDigest.stateDigest(actor.state, hashP);
  driver.failBeforeCommit = true;
  out = actor.submit('txn-fail', 'append', (st) => { ContextStateOps.appendUserMessage(st, 'must not commit'); return '{}'; });
  assert.equal(out.ok, false);
  assert.equal(ContextDigest.stateDigest(actor.state, hashP), digestBefore);
  assert.equal(ContextSqlStore.lookupLedger(driver, 'txn-fail'), null);

  // reopen actor: state/prefix identical
  const reopened = new ContextActor(driver, hashP, 1);
  assert.equal(ContextDigest.stateDigest(reopened.state, hashP), digestBefore);
  const rReopen = ContextProjection.buildRequestFrame(reopened.state, hashP);
  assert.equal(rReopen.bytes, rLost.bytes);
});

import { ContextSessionService } from './gen-prod/ContextSessionService.ts';

test('production session service: full turn/tool/compaction flow through actor+SQLite; idempotent replay; reopen digest/prefix identical', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash);

  let o = svc.initSession('txn-init', profile());
  assert.ok(o.ok, o.message);
  o = svc.acceptInput('txn-in1', 'client-1', 'payload-1');
  assert.ok(o.ok, o.message);
  const in1 = JSON.parse(o.resultJson);
  assert.ok(in1.inputId.length > 0);

  o = svc.prepareTurn('txn-prep1', { [in1.inputId]: 'fix the cache prefix bug' });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const plan1 = JSON.parse(o.resultJson);
  assert.equal(plan1.status, 'TURN_PLAN');
  const frame1 = svc.requestFrameJson();

  o = svc.armAttempt('txn-arm1', plan1.attemptId, 0);
  assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).status, 'ARMED');

  o = svc.completeTurn('txn-done1', plan1.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls',
    toolCalls: [{ name: 'read_file', argsJson: '{"path":"a.ets"}' }],
    promptTokens: 120, completionTokens: 30, responseHash: hash.sha256Hex('resp-1'),
  });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const done1 = JSON.parse(o.resultJson);
  assert.equal(done1.status, 'TOOL_CALLS_PENDING');
  assert.equal(done1.callUids.length, 1);

  // idempotent replay of the same txnId does not duplicate state
  const itemsAfterComplete = svc.getState().items.length;
  o = svc.completeTurn('txn-done1', plan1.attemptId, {
    text: 'must not commit twice', complete: true, finishReason: 'stop', toolCalls: [{ name: 'x', argsJson: '{}' }],
  });
  assert.ok(o.ok); assert.equal(o.replayed, true);
  assert.equal(svc.getState().items.length, itemsAfterComplete);

  o = svc.beginToolExecution('txn-tb1', done1.batchId, done1.callUids[0]);
  assert.ok(o.ok, o.resultJson);
  o = svc.recordToolResult('txn-tr1', done1.batchId, done1.callUids[0], 'file content: cache prefix assertion');
  assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).status, 'TOOL_BATCH_SEALED');
  const frame2 = svc.requestFrameJson();
  assert.ok(frame2.startsWith(frame1));

  // second turn completes run
  o = svc.prepareTurn('txn-prep2', {});
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const plan2 = JSON.parse(o.resultJson);
  o = svc.armAttempt('txn-arm2', plan2.attemptId, 0);
  o = svc.completeTurn('txn-done2', plan2.attemptId, {
    text: 'fixed', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 140, completionTokens: 10, responseHash: hash.sha256Hex('resp-2'),
  });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  assert.equal(JSON.parse(o.resultJson).status, 'RUN_COMPLETED');
  const frame3 = svc.requestFrameJson();
  assert.ok(frame3.startsWith(frame2));

  // compaction: invalid summary rejected, history unchanged
  o = svc.requestCompaction('txn-creq1');
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const creq1 = JSON.parse(o.resultJson);
  assert.equal(creq1.status, 'COMPACTION_REQUEST');
  o = svc.armAttempt('txn-carm1', creq1.attemptId, 0);
  assert.ok(o.ok, o.resultJson);
  const itemsBeforeBad = svc.getState().items.length;
  o = svc.recordCompactionResult('txn-cbad', creq1.attemptId, {
    summaryText: '   ', complete: true, finishReason: 'stop', estimatedOutputTokens: 0,
    promptTokens: 50, completionTokens: 0, responseHash: hash.sha256Hex('bad'),
  });
  assert.ok(o.ok);
  assert.equal(JSON.parse(o.resultJson).ok, false);
  assert.equal(svc.getState().items.length, itemsBeforeBad);
  const frameAfterBad = svc.requestFrameJson();
  assert.equal(frameAfterBad, frame3);

  // valid free-text summary installs checkpoint and next request carries explicit invalidation
  o = svc.requestCompaction('txn-creq2');
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const creq2 = JSON.parse(o.resultJson);
  o = svc.armAttempt('txn-carm2', creq2.attemptId, 0);
  assert.ok(o.ok, o.resultJson);
  const invBefore = svc.getState().invalidations.length;
  o = svc.recordCompactionResult('txn-cok', creq2.attemptId, {
    summaryText: 'Goal: keep cache prefix stable. Fixed a.ets. Next: verify on device.',
    complete: true, finishReason: 'stop', estimatedOutputTokens: 30,
    promptTokens: 200, completionTokens: 30, responseHash: hash.sha256Hex('good'),
  });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  assert.equal(JSON.parse(o.resultJson).status, 'INSTALLED');

  // committed invalidation pending before reopen; two fresh opens produce identical bytes
  const a2 = new ContextActor(driver, hash, 2);
  const a3 = new ContextActor(driver, hash, 3);
  const d2 = ContextDigest.stateDigest(a2.state, hash);
  const d3 = ContextDigest.stateDigest(a3.state, hash);
  assert.equal(d2, d3);
  const f2 = ContextProjection.buildRequestFrame(a2.state, hash);
  const f3 = ContextProjection.buildRequestFrame(a3.state, hash);
  assert.equal(f2.bytes, f3.bytes);
  assert.notEqual(f2.bytes, frame3);

  // continue on reopened service: invalidation gets committed with next prepareTurn, then append-only resumes
  const svc2 = new ContextSessionService(a2, hash);
  o = svc2.acceptInput('txn-in2', 'client-2', 'payload-2');
  assert.ok(o.ok, o.message);
  const in2 = JSON.parse(o.resultJson);
  o = svc2.prepareTurn('txn-prep3', { [in2.inputId]: 'go on after reload' });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const plan3 = JSON.parse(o.resultJson);
  o = svc2.armAttempt('txn-arm3', plan3.attemptId, 0);
  assert.ok(o.ok, o.resultJson);
  o = svc2.completeTurn('txn-done3', plan3.attemptId, {
    text: 'done', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 210, completionTokens: 5, responseHash: hash.sha256Hex('resp-3'),
  });
  assert.ok(o.ok, o.resultJson + ' ' + o.message);
  assert.ok(svc2.getState().invalidations.length > invBefore);
  const frame4 = svc2.requestFrameJson();
  assert.ok(frame4.startsWith(f2.bytes));

  // third open after further commits is consistent
  const a4 = new ContextActor(driver, hash, 4);
  assert.equal(ContextDigest.stateDigest(a4.state, hash), ContextDigest.stateDigest(svc2.getState(), hash));
  const f4 = ContextProjection.buildRequestFrame(a4.state, hash);
  assert.equal(f4.bytes, frame4);
});

import { ContextLegacyIngest, LegacyMessageView } from './gen-prod/ContextLegacyIngest.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';

test('production SQL store: legacy-ingested reasoning/tool-call ids/interrupted flags/bindings/legacyRef survive commit+reopen and re-ingest stays idempotent', () => {
  const driver = new NodeSqliteDriver();
  const state = ContextStateOps.newState(profile(), hash);
  const u = new LegacyMessageView(); u.id = 'L1'; u.role = 'user'; u.content = 'old ask';
  u.attachments = [{ name: 'x.png', parsedText: '', type: 'image', dataUrl: '', fileId: 'file-legacy-9', fileUploadTried: true }];
  const a = new LegacyMessageView(); a.id = 'L2'; a.role = 'assistant'; a.content = 'answer';
  a.reasoning = 'legacy chain of thought'; a.thinkingSignature = 'lsig'; a.redactedThinking = 'lred'; a.reasoningItems = '[{"type":"r"}]';
  a.toolCalls = [{ id: 'call_legacy_7', name: 'read_file', argsJson: '{}', result: '', isError: false }];
  const msgs = [u, a];
  ContextLegacyIngest.ingestConversation(state, msgs, hash, null);
  const d1 = ContextDigest.stateDigest(state, hash);
  const proj1 = ContextLoopProjection.project(state, hash);
  ContextSqlStore.init(driver);
  ContextSqlStore.commitState(driver, state, 'txn-legacy-1', 'legacy_import', 1, hash, d1, '{"ok":true}');

  const loaded = ContextSqlStore.loadState(driver);
  assert.equal(ContextDigest.stateDigest(loaded, hash), d1);
  const proj2 = ContextLoopProjection.project(loaded, hash);
  assert.equal(JSON.stringify(proj2), JSON.stringify(proj1));
  assert.equal(proj2.messages[1].reasoning, 'legacy chain of thought');
  assert.equal(proj2.messages[1].thinkingSignature, 'lsig');
  assert.equal(proj2.messages[1].redactedThinking, 'lred');
  assert.equal(proj2.messages[1].reasoningItems, '[{"type":"r"}]');
  assert.equal(proj2.messages[1].toolCalls[0].callUid, 'call_legacy_7');
  assert.equal(proj2.messages[1].toolCalls[0].outputText, '(执行被中断, 无结果)');
  assert.equal(proj2.messages[1].toolCalls[0].isError, true);
  assert.equal(proj2.messages[0].attachments[0].mode, 'file_id');
  assert.equal(proj2.messages[0].attachments[0].fileId, 'file-legacy-9');
  assert.equal(loaded.bindings[0].immutable, true);
  assert.equal(loaded.items[0].legacyRef, 'legacy:L1');

  const again = ContextLegacyIngest.ingestConversation(loaded, msgs, hash, null);
  assert.equal(again.ingestedMessages, 0);
  assert.equal(again.skippedMessages, 2);
  assert.equal(ContextDigest.stateDigest(loaded, hash), d1);
});

test('production session service: profile switch requires explicit profile_change invalidation and resumes append-only; transactional legacy ingest', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('t-init', profile()).ok);

  const u1 = new LegacyMessageView(); u1.id = 'P1'; u1.role = 'user'; u1.content = 'first ask';
  const ing1 = svc.ingestConversation('t-ing1', [u1], null);
  assert.ok(ing1.ok, ing1.message);
  assert.equal(JSON.parse(ing1.resultJson).ingestedMessages, 1);

  const prep0 = svc.prepareTurn('t-prep0', {});
  assert.ok(prep0.ok, prep0.resultJson + ' ' + prep0.message);
  const plan0 = JSON.parse(prep0.resultJson);
  const r0 = svc.requestFrameJson();
  assert.ok(svc.armAttempt('t-arm0', plan0.attemptId, 0).ok);
  assert.ok(svc.completeTurn('t-done0', plan0.attemptId, {
    text: 'first answer', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 10, completionTokens: 3, responseHash: hash.sha256Hex('first'),
  }).ok);

  const p2 = profile(); p2.model = 'deepseek-v5';
  const up = svc.updateProfile('t-prof', p2);
  assert.ok(up.ok, up.message);
  assert.equal(JSON.parse(up.resultJson).changed, true);

  const prep1 = svc.prepareTurn('t-prep1', {});
  assert.ok(prep1.ok, prep1.resultJson + ' ' + prep1.message);
  const inv = svc.getState().invalidations;
  assert.ok(inv.length >= 1);
  assert.equal(inv[inv.length - 1].reason, 'profile_change');
  const r1 = svc.requestFrameJson();
  assert.notEqual(r1, r0);
  assert.ok(!r1.startsWith(r0));
  assert.match(r1.split('\n')[0], /"model":"deepseek-v5"/);

  const plan1 = JSON.parse(prep1.resultJson);
  assert.ok(svc.armAttempt('t-arm1', plan1.attemptId, 0).ok);
  assert.ok(svc.completeTurn('t-done1', plan1.attemptId, {
    text: 'second answer', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 12, completionTokens: 4, responseHash: hash.sha256Hex('second'),
  }).ok);

  const u2 = new LegacyMessageView(); u2.id = 'P2'; u2.role = 'user'; u2.content = 'second ask';
  assert.ok(svc.ingestConversation('t-ing2', [u2], null).ok);
  const prep2 = svc.prepareTurn('t-prep2', {});
  assert.ok(prep2.ok, prep2.resultJson + ' ' + prep2.message);
  const r2 = svc.requestFrameJson();
  assert.ok(r2.startsWith(r1));

  // reopen from SQL keeps the recorded invalidation and identical bytes
  const reopened = new ContextActor(driver, hash, 2);
  const svc2 = new ContextSessionService(reopened, hash, p2);
  const digestSame = ContextDigest.stateDigest(svc.getState(), hash) === ContextDigest.stateDigest(svc2.getState(), hash);
  assert.equal(digestSame, true);
  assert.equal(ContextProjection.buildRequestFrame(svc2.getState(), hash).bytes, r2);
});

import { BudgetLedger, BudgetEvaluation } from './gen-prod/ContextSummary.ts';

test('kernel budget ledger & compaction audit: provider usage calibrates conservative estimates, compaction records installed/rejected facts and survives SQL reopen', () => {
  // Pure calibration policy: underestimate scaled up (clamped 4x), overestimate kept raw, fixed thresholds.
  const led = [{ attemptId: 'a1', kind: 'turn', rawEstimateTokens: 1000, providerPromptTokens: 4000, providerCompletionTokens: 10 }];
  assert.equal(BudgetLedger.latestCalibrationRatio(led), 4);
  const evOk = BudgetLedger.evaluate(200000, led);
  assert.equal(evOk.effectiveEstimateTokens, 800000);
  assert.equal(evOk.needsCompact, false);
  assert.equal(evOk.overHard, false);
  const evCompact = BudgetLedger.evaluate(220000, led);
  assert.equal(evCompact.effectiveEstimateTokens, 880000);
  assert.equal(evCompact.needsCompact, true);
  assert.equal(evCompact.ok, true);
  const evHard = BudgetLedger.evaluate(260000, led);
  assert.equal(evHard.overHard, true);
  assert.equal(evHard.ok, false);
  assert.equal(evHard.code, 'BLOCKED_CONTEXT_CAPACITY');
  const ledOver = [{ attemptId: 'a1', kind: 'turn', rawEstimateTokens: 1000, providerPromptTokens: 500, providerCompletionTokens: 10 }];
  assert.equal(BudgetLedger.latestCalibrationRatio(ledOver), 1);
  const evRaw = BudgetLedger.evaluate(900000, ledOver);
  assert.equal(evRaw.effectiveEstimateTokens, 900000);
  assert.equal(evRaw.needsCompact, true);

  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-b', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'B1'; u.role = 'user'; u.content = 'budget calibration test';
  assert.ok(svc.ingestConversation('ing-b', [u], null).ok);

  const p1 = svc.prepareTurn('prep-b1', {}); const plan1 = JSON.parse(p1.resultJson); assert.ok(p1.ok, p1.resultJson);
  const e1 = svc.getState().budgetLedger[0];
  assert.ok(e1.rawEstimateTokens > 0);
  assert.equal(e1.kind, 'turn');
  assert.equal(e1.model, 'deepseek-v4');
  assert.ok(svc.armAttempt('arm-b1', plan1.attemptId, 0).ok);
  const promptTokens1 = Math.min(e1.rawEstimateTokens * 2, e1.rawEstimateTokens + 100000);
  assert.ok(svc.completeTurn('done-b1', plan1.attemptId, {
    text: 'answer', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: promptTokens1, completionTokens: 5, responseHash: hash.sha256Hex('b1'),
  }).ok);
  const e1After = svc.getState().budgetLedger[0];
  assert.equal(e1After.providerPromptTokens, promptTokens1);
  assert.equal(e1After.providerCompletionTokens, 5);

  const p2 = svc.prepareTurn('prep-b2', {}); assert.ok(p2.ok, p2.resultJson); const plan2 = JSON.parse(p2.resultJson);
  const e2 = svc.getState().budgetLedger[svc.getState().budgetLedger.length - 1];
  assert.ok(e2.rawEstimateTokens > e1.rawEstimateTokens);
  assert.equal(e2.estimatedTokens, Math.max(e2.rawEstimateTokens, Math.ceil(e2.rawEstimateTokens * (promptTokens1 / e1.rawEstimateTokens))));
  assert.ok(svc.armAttempt('arm-b2', plan2.attemptId, 0).ok);
  const done2 = svc.completeTurn('done-b2', plan2.attemptId, {
    text: 'done', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 500, completionTokens: 7, responseHash: hash.sha256Hex('b2'),
  });
  assert.ok(done2.ok, done2.resultJson);

  // rejected summary audit
  const cr1 = svc.requestCompaction('creq-b1'); const ca1 = JSON.parse(cr1.resultJson); assert.ok(cr1.ok);
  assert.ok(svc.armAttempt('carm-b1', ca1.attemptId, 0).ok);
  const rej = svc.recordCompactionResult('cres-bad', ca1.attemptId, {
    summaryText: '  ', complete: true, finishReason: 'stop', estimatedOutputTokens: 0, maxOutputTokens: 32768,
    promptTokens: 300, completionTokens: 2, hasToolCalls: false, responseHash: hash.sha256Hex('bad'),
  }, 'PIN', 'manual', 45);
  assert.ok(rej.ok); assert.equal(JSON.parse(rej.resultJson).ok, false);
  const recsBad = svc.getState().compactionRecords;
  assert.equal(recsBad.length, 1);
  assert.equal(recsBad[0].installed, false);
  assert.equal(recsBad[0].trigger, 'manual');
  assert.equal(recsBad[0].durationMs, 45);
  assert.ok(recsBad[0].rejectedCode.length > 0);
  assert.equal(recsBad[0].savedTokens, 0);

  // add bulk history so compaction genuinely saves tokens
  const bulk = [];
  for (let i = 0; i < 24; i++) {
    const bu = new LegacyMessageView(); bu.id = 'bulk-u-' + i; bu.role = 'user';
    bu.content = ('上下文历史条目 ' + i + ': ' + 'cache prefix stability evidence and workspace notes. ').repeat(60);
    const ba = new LegacyMessageView(); ba.id = 'bulk-a-' + i; ba.role = 'assistant';
    ba.content = ('assistant reply ' + i + ': ' + 'recorded findings and verification details. ').repeat(50);
    bulk.push(bu); bulk.push(ba);
  }
  const bulkRes = svc.ingestConversation('ing-bulk', bulk, null);
  assert.ok(bulkRes.ok, bulkRes.resultJson);

  // installed summary audit with savings/model/tokens/trigger/duration/pinned text
  const cr2 = svc.requestCompaction('creq-b2'); const ca2 = JSON.parse(cr2.resultJson); assert.ok(cr2.ok);
  assert.ok(svc.armAttempt('carm-b2', ca2.attemptId, 0).ok);
  const ins = svc.recordCompactionResult('cres-good', ca2.attemptId, {
    summaryText: 'Goal: verify budget ledger. Next: run device checks.',
    complete: true, finishReason: 'stop', estimatedOutputTokens: 12, maxOutputTokens: 32768,
    promptTokens: 420, completionTokens: 12, hasToolCalls: false, responseHash: hash.sha256Hex('good'),
  }, 'PINNED-BUDGET-CONSTRAINT', 'auto', 321);
  assert.ok(ins.ok, ins.resultJson);
  assert.equal(JSON.parse(ins.resultJson).status, 'INSTALLED');
  const rec = svc.getState().compactionRecords[1];
  assert.equal(rec.installed, true);
  assert.equal(rec.trigger, 'auto');
  assert.equal(rec.durationMs, 321);
  assert.equal(rec.model, 'deepseek-v4');
  assert.equal(rec.protocol, 'openai-completions');
  assert.equal(rec.promptTokens, 420);
  assert.equal(rec.completionTokens, 12);
  assert.ok(rec.beforeEstimatedTokens > rec.afterEstimatedTokens);
  assert.ok(rec.savedTokens > 0);
  assert.ok(rec.beforeFrameChars > rec.afterFrameChars);
  assert.ok(rec.checkpointId.length > 0);
  const ev = svc.getState().events.filter(e => e.eventType === 'compaction_installed');
  assert.ok(ev.length >= 1);
  assert.match(ev[ev.length - 1].payloadJson, /"trigger":"auto"/);
  assert.match(ev[ev.length - 1].payloadJson, /"durationMs":321/);

  // SQL roundtrip keeps ledger + audit + digest + frame bytes
  const digestNow = ContextDigest.stateDigest(svc.getState(), hash);
  const reopened = new ContextActor(driver, hash, 2);
  const svc2 = new ContextSessionService(reopened, hash, profile());
  const st2 = svc2.getState();
  assert.equal(ContextDigest.stateDigest(st2, hash), digestNow);
  assert.equal(st2.budgetLedger.length, svc.getState().budgetLedger.length);
  assert.equal(st2.compactionRecords.length, 2);
  assert.equal(st2.compactionRecords[1].trigger, 'auto');
  assert.equal(st2.compactionRecords[1].durationMs, 321);
  assert.equal(st2.compactionRecords[1].savedTokens, rec.savedTokens);
  assert.equal(st2.budgetLedger[0].providerPromptTokens, promptTokens1);
  const prepAfter = svc2.prepareTurn('prep-b3', {});
  assert.ok(prepAfter.ok, prepAfter.resultJson + ' ' + prepAfter.message);
  const f2 = ContextProjection.composeFrame(st2, hash);
  assert.match(f2.bytes, /PINNED-BUDGET-CONSTRAINT/);
});

test('explicit pin constraints: only user_message/ask_user_question allowed, preserved across compaction without auto-extraction, unpin reflected, persisted+digest', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-pin', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'PIN-USER-1'; u.role = 'user'; u.content = 'Never drop cache prefix stability.';
  assert.ok(svc.ingestConversation('ing-pin', [u], null).ok);

  // invalid source kind / empty text rejected conservatively
  const bad1 = svc.pinItem('pin-bad1', 'assistant_inference', 'x', '', 'auto extracted');
  assert.equal(bad1.ok, false);
  const bad2 = svc.pinItem('pin-bad2', 'user_message', 'x', '', '   ');
  assert.equal(bad2.ok, false);
  assert.equal(svc.getState().pins.length, 0);

  const p1 = svc.pinItem('pin-1', 'user_message', 'item-x', 'PIN-USER-1', 'Never drop cache prefix stability.');
  assert.ok(p1.ok, p1.resultJson); const pin1 = JSON.parse(p1.resultJson).pinId;
  const p2 = svc.pinItem('pin-2', 'ask_user_question', 'tool-call-uid', '', 'User answered: use Files API only, no base64.');
  assert.ok(p2.ok, p2.resultJson); const pin2 = JSON.parse(p2.resultJson).pinId;
  // idempotent re-pin same source/text returns same pin
  const p1again = svc.pinItem('pin-1-again', 'user_message', 'item-x', 'PIN-USER-1', 'Never drop cache prefix stability.');
  assert.equal(JSON.parse(p1again.resultJson).pinId, pin1);
  assert.equal(svc.getState().pins.length, 2);

  // bulk history then compact with pinnedText='' -> kernel renders active pins itself
  const bulk = [];
  for (let i = 0; i < 12; i++) {
    const m = new LegacyMessageView(); m.id = 'pin-bulk-' + i; m.role = 'user';
    m.content = ('filler history ' + i + ' ').repeat(120);
    bulk.push(m);
  }
  assert.ok(svc.ingestConversation('ing-pin-bulk', bulk, null).ok);
  const cr = svc.requestCompaction('creq-pin'); const ca = JSON.parse(cr.resultJson); assert.ok(cr.ok);
  assert.ok(svc.armAttempt('carm-pin', ca.attemptId, 0).ok);
  const ins = svc.recordCompactionResult('cres-pin', ca.attemptId, {
    summaryText: 'Goal: keep cache stable. Pins preserved by kernel.', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 15, maxOutputTokens: 32768, promptTokens: 100, completionTokens: 15,
    hasToolCalls: false, responseHash: hash.sha256Hex('pin-sum'),
  }, '', 'auto', 10);
  assert.ok(ins.ok, ins.resultJson); assert.equal(JSON.parse(ins.resultJson).status, 'INSTALLED');

  const pr = svc.prepareTurn('prep-pin', {});
  assert.ok(pr.ok, pr.resultJson + ' ' + pr.message);
  const frame1 = svc.requestFrameJson();
  assert.match(frame1, /Never drop cache prefix stability\./);
  assert.match(frame1, /User answered: use Files API only, no base64\./);
  assert.match(frame1, /ask_user_question/);
  assert.ok(frame1.includes('pin ' + pin1));
  // no automatic extraction of arbitrary unpinned history: filler text absent
  assert.equal(frame1.includes('filler history 11'), false);

  // unpin second pin, run another turn + compaction -> only active pin remains in new checkpoint
  const plan = JSON.parse(pr.resultJson);
  assert.ok(svc.armAttempt('arm-pin', plan.attemptId, 0).ok);
  assert.ok(svc.completeTurn('done-pin', plan.attemptId, {
    text: 'ok', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 20, completionTokens: 2, responseHash: hash.sha256Hex('pin-turn'),
  }).ok);
  const un = svc.unpinItem('unpin-2', pin2);
  assert.ok(un.ok, un.resultJson);
  const cr2 = svc.requestCompaction('creq-pin2'); const ca2 = JSON.parse(cr2.resultJson); assert.ok(cr2.ok);
  assert.ok(svc.armAttempt('carm-pin2', ca2.attemptId, 0).ok);
  const ins2 = svc.recordCompactionResult('cres-pin2', ca2.attemptId, {
    summaryText: 'Goal: continue with one active pin.', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 8, maxOutputTokens: 32768, promptTokens: 60, completionTokens: 8,
    hasToolCalls: false, responseHash: hash.sha256Hex('pin-sum2'),
  }, '', 'auto', 5);
  assert.ok(ins2.ok, ins2.resultJson);
  const pr2 = svc.prepareTurn('prep-pin2', {}); assert.ok(pr2.ok, pr2.resultJson + ' ' + pr2.message);
  const frame2 = svc.requestFrameJson();
  assert.match(frame2, /Never drop cache prefix stability\./);
  assert.equal(frame2.includes('User answered: use Files API only, no base64.'), false);

  // reopen persists pins, active flags, digest and frame bytes
  const reopened = new ContextActor(driver, hash, 2);
  assert.equal(ContextDigest.stateDigest(reopened.state, hash), ContextDigest.stateDigest(svc.getState(), hash));
  assert.equal(reopened.state.pins.length, svc.getState().pins.length);
  assert.equal(reopened.state.pins.find(p => p.pinId === pin2).active, false);
  assert.equal(reopened.state.pins.find(p => p.pinId === pin1).active, true);
  assert.equal(ContextProjection.composeFrame(reopened.state, hash).bytes, frame2);
});

test('compaction audit records summary-input overflow drops (droppedSummaryMessages) and persists through SQL/reopen', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-drop', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'DROP-1'; u.role = 'user'; u.content = 'task history needing summary trim';
  assert.ok(svc.ingestConversation('ing-drop', [u], null).ok);
  const cr = svc.requestCompaction('creq-drop'); const ca = JSON.parse(cr.resultJson); assert.ok(cr.ok); assert.equal(ca.ok, true);
  assert.ok(JSON.parse(svc.armAttempt('carm-drop', ca.attemptId, 0).resultJson).ok);
  const cres = svc.recordCompactionResult('cres-drop', ca.attemptId, {
    summaryText: 'trimmed summary handoff', complete: true, finishReason: 'stop', estimatedOutputTokens: 10,
    maxOutputTokens: 32768, promptTokens: 80, completionTokens: 10, hasToolCalls: false,
    responseHash: hash.sha256Hex('drop-sum'),
  }, '', 'auto', 33, 4);
  assert.ok(cres.ok, cres.resultJson); assert.equal(JSON.parse(cres.resultJson).status, 'INSTALLED');
  const rec = svc.getState().compactionRecords[0];
  assert.equal(rec.droppedSummaryMessages, 4);
  assert.ok(svc.getState().events.some(e => e.eventType === 'compaction_installed' && e.payloadJson.includes('"droppedSummaryMessages":4')));
  const digest = ContextDigest.stateDigest(svc.getState(), hash);
  const reopened = new ContextActor(driver, hash, 2);
  assert.equal(ContextDigest.stateDigest(reopened.state, hash), digest);
  assert.equal(reopened.state.compactionRecords[0].droppedSummaryMessages, 4);
  assert.equal(reopened.state.compactionRecords[0].trigger, 'auto');
  assert.equal(reopened.state.compactionRecords[0].durationMs, 33);
});

test('production SQL store: >2MB request frame split into bounded chunks, restored exactly, corruption rejected', () => {
  const driver = new NodeSqliteDriver();
  ContextSqlStore.init(driver);
  const state = ContextStateOps.newState(profile(), hash);
  const big = 'a'.repeat(2100000) + '-tail-marker';
  state.lastRequestBytes = big;
  state.lastRequestHash = hash.sha256Hex(big);
  const digest = ContextDigest.stateDigest(state, hash);
  ContextSqlStore.commitState(driver, state, 'txn-frame-big', 'frame_test', 1, hash, digest, '{"ok":true}');
  const chunks = driver.query('SELECT seq, chunk FROM request_frame_chunks ORDER BY seq ASC');
  assert.ok(chunks.length >= 11, 'a >2MB frame must split into small rows');
  for (const row of chunks) assert.ok(row.chunk.length <= 200000, 'each chunk stays below the RDB single-row ceiling');
  const metaFrame = driver.query("SELECT value FROM meta WHERE key='lastRequestBytes'");
  assert.equal(metaFrame.length, 0, 'full frame must never be stored as one meta row');
  const loaded = ContextSqlStore.loadState(driver);
  assert.equal(loaded.lastRequestBytes.length, big.length);
  assert.equal(loaded.lastRequestBytes, big);
  assert.equal(loaded.lastRequestHash, state.lastRequestHash);
  assert.equal(ContextDigest.stateDigest(loaded, hash), digest);

  // Deleting a chunk changes reconstructed length -> fail loud instead of silently accepting a partial frame.
  driver.execute('DELETE FROM request_frame_chunks WHERE seq=?', [1]);
  assert.throws(() => ContextSqlStore.loadState(driver), /REQUEST_FRAME_STORE_CORRUPT/);
});

test('durable transcript identities survive compaction, explicit archive purge and reopen; re-ingest adds nothing', () => {
  const driver = new NodeSqliteDriver();
  ContextSqlStore.init(driver);
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash);
  assert.ok(svc.initSession('txn-id-init', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'OLD-U1'; u.role = 'user'; u.content = 'old question';
  const a = new LegacyMessageView(); a.id = 'OLD-A1'; a.role = 'assistant'; a.content = 'old answer';
  const legacy = [u, a];
  let o = svc.ingestConversation('txn-id-ing1', legacy, null);
  assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).ingestedMessages, 2);

  // one short turn so compaction can install; then compact and purge all archived evidence
  o = svc.acceptInput('txn-id-in', 'client-old', 'payload-old'); assert.ok(o.ok, o.message);
  const inputId = JSON.parse(o.resultJson).inputId;
  o = svc.prepareTurn('txn-id-prep', { [inputId]: 'new turn after legacy' }); assert.ok(o.ok, o.resultJson + ' ' + o.message);
  const plan = JSON.parse(o.resultJson); assert.equal(plan.status, 'TURN_PLAN');
  o = svc.armAttempt('txn-id-arm', plan.attemptId, 0); assert.ok(o.ok, o.resultJson);
  o = svc.completeTurn('txn-id-done', plan.attemptId, {
    text: 'ok', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 50, completionTokens: 2, responseHash: hash.sha256Hex('id-turn'),
  }); assert.ok(o.ok, o.resultJson);
  o = svc.requestCompaction('txn-id-creq'); assert.ok(o.ok, o.resultJson);
  const creq = JSON.parse(o.resultJson);
  o = svc.armAttempt('txn-id-carm', creq.attemptId, 0); assert.ok(o.ok, o.resultJson);
  o = svc.recordCompactionResult('txn-id-cok', creq.attemptId, {
    summaryText: 'Old question/answer retained in summary.', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 12, promptTokens: 80, completionTokens: 12, responseHash: hash.sha256Hex('id-sum'),
  }); assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).status, 'INSTALLED');
  assert.ok(svc.getState().archivedItemCount > 0, 'compaction archived raw legacy items');

  const purged = ContextSqlStore.purgeArchivedItems(driver, 0);
  assert.ok(purged.removedCount > 0);
  actor.reload();
  assert.equal(actor.state.archivedItemCount, 0);
  // Raw items are gone from active/archive storage, but their transcript identities are durable.
  assert.equal(actor.state.items.some(it => it.legacyRef === 'legacy:OLD-U1'), false);
  const digest = ContextDigest.stateDigest(actor.state, hash);
  o = svc.ingestConversation('txn-id-ing2', legacy, null);
  assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).ingestedMessages, 0);
  assert.equal(JSON.parse(o.resultJson).skippedMessages, 2);
  assert.equal(ContextDigest.stateDigest(actor.state, hash), digest);

  // Fresh reopen (SQL load) keeps the same identities and digest across another ingest attempt.
  const actor2 = new ContextActor(driver, hash, 2);
  const svc2 = new ContextSessionService(actor2, hash);
  assert.equal(ContextDigest.stateDigest(actor2.state, hash), digest);
  o = svc2.ingestConversation('txn-id-ing3', legacy, null);
  assert.ok(o.ok, o.resultJson);
  assert.equal(JSON.parse(o.resultJson).ingestedMessages, 0);
  assert.equal(JSON.parse(o.resultJson).skippedMessages, 2);
  assert.equal(ContextDigest.stateDigest(actor2.state, hash), digest);
});

test('live fast path: prepare+arm and pending tool completion each use one actor transaction/ledger row', () => {
  const driver = new NodeSqliteDriver();
  ContextSqlStore.init(driver);
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('fp-init', profile()).ok);
  const inp = svc.acceptInput('fp-acc', 'fp-client', 'fp-payload');
  assert.ok(inp.ok, inp.resultJson);
  const inputId = JSON.parse(inp.resultJson).inputId;
  const prep = svc.prepareTurnAndArm('fp-prep-arm', { [inputId]: 'fast path user input' });
  assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  const plan = JSON.parse(prep.resultJson);
  assert.equal(plan.ok, true);
  assert.equal(plan.status, 'ARMED');
  assert.ok(plan.attemptId.length > 0);
  assert.equal(svc.getState().attempts.find(a => a.attemptId === plan.attemptId).state, 'armed');
  assert.equal(driver.query('SELECT txn_id FROM txn_ledger WHERE txn_id=?', ['fp-prep-arm']).length, 1);
  const done = svc.completeTurn('fp-done', plan.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls',
    toolCalls: [{ name: 'run_python', argsJson: '{"code":"1"}' }],
    promptTokens: 40, completionTokens: 4, responseHash: hash.sha256Hex('fp-done'),
  });
  assert.ok(done.ok, done.resultJson + ' ' + done.message);
  const batch = JSON.parse(done.resultJson);
  assert.equal(batch.status, 'TOOL_CALLS_PENDING');
  const out = svc.recordToolOutcome('fp-tool-out', batch.batchId, batch.callUids[0], 'fast result', false);
  assert.ok(out.ok, out.resultJson);
  assert.equal(JSON.parse(out.resultJson).ok, true);
  assert.equal(JSON.parse(out.resultJson).status, 'TOOL_BATCH_SEALED');
  assert.equal(svc.getState().toolBatches.find(b => b.batchId === batch.batchId).state, 'sealed');
  assert.equal(driver.query('SELECT txn_id FROM txn_ledger WHERE txn_id=?', ['fp-tool-out']).length, 1);
  const reopened = new ContextActor(driver, hash, 2);
  assert.equal(ContextDigest.stateDigest(reopened.state, hash), ContextDigest.stateDigest(actor.state, hash));
});

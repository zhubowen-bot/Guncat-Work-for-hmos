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

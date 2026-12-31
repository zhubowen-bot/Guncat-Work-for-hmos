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

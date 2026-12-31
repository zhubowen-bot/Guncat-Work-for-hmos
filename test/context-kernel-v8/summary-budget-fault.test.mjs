import test from 'node:test';
import assert from 'node:assert/strict';
import {
  newState, appendUserMessage, buildRequest, cloneState, validateFreeSummary,
  CONTEXT_BUDGET_TOKENS, AUTO_COMPACT_THRESHOLD_TOKENS, budgetDecision,
  supportsModelWindow, compactThread, beginTxn, recoverFromCommitUnknown,
  stateFingerprint,
} from './model.mjs';

const stub = { upload() { throw new Error('no images'); }, base64For() { throw new Error('no images'); } };

test('free-text summary: only basic checks; unstructured prose accepted (not boxing the model)', () => {
  const freeText = 'We fixed the cache prefix bug.\n\nDecisions: keep runtime snapshots append-only; see src/cache.ts line 40.\nFailed attempt: earlier marker replacement broke KV cache.\nNext: run restart test, then measure real usage.';
  assert.deepEqual(validateFreeSummary({ text: freeText, complete: true, finishReason: 'stop', toolCalls: [], estimatedOutputTokens: 120 }), { ok: true });
  assert.deepEqual(validateFreeSummary({ text: 'anything at all', complete: true, finishReason: 'end_turn', toolCalls: [], estimatedOutputTokens: 2 }), { ok: true });
  assert.equal(validateFreeSummary({ text: '   ', complete: true, finishReason: 'stop' }).ok, false);
  assert.equal(validateFreeSummary({ text: 'x', complete: false, finishReason: 'stop' }).reason, 'incomplete_response');
  assert.equal(validateFreeSummary({ text: 'x', complete: true, finishReason: 'length' }).reason, 'invalid_finish');
  assert.equal(validateFreeSummary({ text: 'x', complete: true, finishReason: 'stop', toolCalls: [{}] }).reason, 'tool_calls_in_summary');
  assert.equal(validateFreeSummary({ text: 'x', complete: true, finishReason: 'stop', estimatedOutputTokens: 999999 }).reason, 'too_long');
});

test('fixed 1M budget: 1M hard budget, 850k threshold, small-window models unsupported', () => {
  assert.equal(CONTEXT_BUDGET_TOKENS, 1_000_000);
  assert.equal(AUTO_COMPACT_THRESHOLD_TOKENS, 850_000);
  assert.equal(supportsModelWindow(1_000_000), true);
  assert.equal(supportsModelWindow(128_000), false);
  assert.deepEqual(budgetDecision(800_000, 1_000_000), { ok: true, needsCompact: false });
  assert.deepEqual(budgetDecision(900_000, 1_000_000), { ok: true, needsCompact: true });
  assert.deepEqual(budgetDecision(1_000_001, 1_000_000), { ok: false, code: 'BLOCKED_CONTEXT_CAPACITY' });
  assert.deepEqual(budgetDecision(100, 32_000), { ok: false, code: 'UNSUPPORTED_SMALL_WINDOW_MODEL' });
});

test('commit-unknown recovery: committed txn recovered from ledger; before-commit txn absent; restart request bytes identical', () => {
  const state = newState();
  appendUserMessage(state, 'seed');
  const r0 = buildRequest(state, stub);

  // commit succeeds then response is lost
  assert.throws(() => beginTxn(state, 'txn-1', {
    fault: 'commit_lost_response',
    apply(st) { appendUserMessage(st, 'committed during unknown'); return { inputId: 'in1' }; },
  }), /COMMIT_UNKNOWN/);
  assert.equal(recoverFromCommitUnknown(state, 'txn-1').committed, true);
  const r1 = buildRequest(state, stub);
  assert.ok(r1.bytes.startsWith(r0.bytes));

  // failure during commit after partial writes: apply must have mutated, rollback restores snapshot
  // and the ledger must stay absent.
  const before = stateFingerprint(cloneState(state));
  let applied = false;
  assert.equal(beginTxn(state, 'txn-2', {
    fault: 'before_commit',
    apply(st) { applied = true; appendUserMessage(st, 'must not exist'); return {}; },
  }).committed, false);
  assert.equal(applied, true, 'fault must occur after command.apply, not before it');
  assert.equal(stateFingerprint(cloneState(state)), before, 'partial writes must be rolled back');
  assert.equal(recoverFromCommitUnknown(state, 'txn-2').committed, false);

  // restart: persisted state reconstructs exact same request
  const persisted = cloneState(state);
  delete persisted.lastRequest;
  const reopened = buildRequest(persisted, stub);
  assert.equal(reopened.bytes, r1.bytes);
  assert.equal(reopened.hash, r1.hash);
});

test('compaction summary is free-form and installation stays explicit prefix invalidation', () => {
  const state = newState();
  appendUserMessage(state, 'task');
  buildRequest(state, stub);
  const cp = compactThread(state, 'Anything the model decides to write, no sections required.');
  assert.ok(cp.checkpointId);
  const r = buildRequest(state, stub, { reason: 'compaction', checkpointId: cp.checkpointId });
  assert.ok(r.hash);
  assert.equal(state.invalidations.length, 1);
});

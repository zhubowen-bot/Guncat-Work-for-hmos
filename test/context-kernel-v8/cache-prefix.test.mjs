import test from 'node:test';
import assert from 'node:assert/strict';
import {
  newState, appendUserMessage, appendAssistantTurn, appendToolBatch, sealToolBatch,
  appendHostContextIfChanged, buildRequest, assertPrefixStable, cloneState,
  compactThread, stateFingerprint,
} from './model.mjs';

test('cache: append-only turns, tool batches, host snapshots keep byte-identical prefix; restart identical', () => {
  const state = newState();
  const stub = { upload() { throw new Error('no images expected'); }, base64For() { throw new Error('no images expected'); } };

  appendUserMessage(state, 'Fix the cache bug in the agent');
  const r1 = buildRequest(state, stub);
  assert.match(r1.bytes, /Fix the cache bug/);

  appendAssistantTurn(state, { text: 'I will inspect the cache path.', toolCalls: [] });
  const batch = appendToolBatch(state, [{ name: 'read_file', argsJson: '{"path":"Cache.ts"}' }]);
  const r2pre = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2pre.bytes);

  sealToolBatch(state, batch, [{ callIndex: 0, result: 'cache code read ok' }]);
  const r2 = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2.bytes);

  // Repeating a request with no changes must produce identical bytes and no invalidation.
  const r2b = buildRequest(state, stub);
  assert.equal(r2b.hash, r2.hash);
  assert.equal(state.invalidations.length, 0);

  // Host runtime snapshot appended at history end only when changed.
  const h1 = appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 workspace=files=[a,b]');
  assert.equal(h1.appended, true);
  const r3 = buildRequest(state, stub);
  assertPrefixStable(r2.bytes, r3.bytes);

  const hSame = appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 workspace=files=[a,b]');
  assert.equal(hSame.appended, false);
  const r3b = buildRequest(state, stub);
  assert.equal(r3b.hash, r3.hash);

  const h2 = appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 workspace=files=[a,b,c]');
  assert.equal(h2.appended, true);
  const r4 = buildRequest(state, stub);
  assertPrefixStable(r3.bytes, r4.bytes);

  // Simulated restart: drop volatile lastRequest, keep persisted state; request bytes must be identical.
  const persisted = cloneState(state);
  const fpBefore = stateFingerprint(persisted);
  delete persisted.lastRequest;
  const stub2 = { upload() { throw new Error('no upload'); }, base64For() { throw new Error('no encode'); } };
  const reopened = buildRequest(persisted, stub2);
  assert.equal(reopened.bytes, r4.bytes);
  assert.equal(reopened.hash, r4.hash);
  assert.equal(stateFingerprint(cloneState(persisted)), fpBefore);
});

test('cache: compaction is the only explicit prefix rewrite; after it append-only resumes', () => {
  const state = newState();
  const stub = { upload() { throw new Error('no images'); }, base64For() { throw new Error('no images'); } };
  appendUserMessage(state, 'Goal: fix bug');
  const r1 = buildRequest(state, stub);
  appendAssistantTurn(state, { text: 'done some work' });
  const r2 = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2.bytes);

  const cp = compactThread(state, 'Free-form handoff: goal fix bug; decisions; next steps: run tests.', { pinnedText: 'PINNED: user constraint' });
  assert.ok(cp.checkpointId);
  assert.throws(() => buildRequest(state, stub), /CACHE_PREFIX_BROKEN/);
  const r3 = buildRequest(state, stub, { reason: 'compaction', checkpointId: cp.checkpointId });
  assert.equal(state.invalidations.length, 1);
  assert.equal(state.invalidations[0].reason, 'compaction');
  assert.notEqual(r3.hash, r2.hash);

  // After compaction new tail items must again be append-only relative to compacted request.
  appendUserMessage(state, 'continue after compaction');
  const r4 = buildRequest(state, stub);
  assertPrefixStable(r3.bytes, r4.bytes);

  // Host snapshot append after compaction is also append-only.
  appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2027-01-01');
  const r5 = buildRequest(state, stub);
  assertPrefixStable(r4.bytes, r5.bytes);
});

test('cache: any in-place rewrite of old history without compaction is detected', () => {
  const state = newState();
  const stub = { upload() { throw new Error('no images'); }, base64For() { throw new Error('no images'); } };
  appendUserMessage(state, 'original user request');
  buildRequest(state, stub);
  appendAssistantTurn(state, { text: 'original assistant answer' });
  buildRequest(state, stub);
  // Forbidden mutation: editing an old item in place (e.g. tool-result pruning / image marker rewrite).
  const first = state.items.find(i => i.kind === 'user_message');
  first.text = 'original user request MUTATED';
  assert.throws(() => buildRequest(state, stub), /CACHE_PREFIX_BROKEN/);
});

test('cache: profile change requires explicit invalidation and requests are deterministic', () => {
  const state = newState();
  const stub = { upload() { throw new Error('no images'); }, base64For() { throw new Error('no images'); } };
  appendUserMessage(state, 'hi');
  const r1 = buildRequest(state, stub);
  state.profile.model = 'other-model';
  assert.throws(() => buildRequest(state, stub), /CACHE_PREFIX_BROKEN/);
  const r2 = buildRequest(state, stub, { reason: 'profile_change' });
  assert.ok(!r2.bytes.startsWith(r1.bytes));
  assert.equal(state.invalidations[0].reason, 'profile_change');
});

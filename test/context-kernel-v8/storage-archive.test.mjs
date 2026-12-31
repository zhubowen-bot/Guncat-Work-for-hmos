import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, ContextState, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView } from './gen-prod/ContextLegacyIngest.ts';
import { ContextStorageGuard, STORAGE_BUDGET_BYTES } from './gen-prod/ContextStorage.ts';
import { ContextFork } from './gen-prod/ContextFork.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();
class NodeSqliteDriver extends SqlDriver {
  constructor() { super(); this.db = new DatabaseSync(':memory:'); }
  execute(sql, binds = []) { if (sql.startsWith('CREATE')) { this.db.exec(sql); return; } this.db.prepare(sql).run(...binds); }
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

test('archive evidence + checkpoint retention: archived raw items retrievable in full, archived bytes/count persisted, current+recent 8 checkpoints kept with monotonic seq', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-sa', profile()).ok);
  const OLD = 'UNIQUE-OLD-EVIDENCE: exact user hard requirement and file path src/main.ets';
  const u0 = new LegacyMessageView(); u0.id = 'SA-U0'; u0.role = 'user'; u0.content = OLD;
  const bulk = [];
  for (let i = 0; i < 30; i++) {
    const u = new LegacyMessageView(); u.id = 'SA-B' + i; u.role = 'user';
    u.content = ('bulk history entry ' + i + ' evidence cache prefix ' + 'x'.repeat(80));
    bulk.push(u);
  }
  assert.ok(svc.ingestConversation('ing-sa', [u0, ...bulk], null).ok);
  assert.ok(svc.pinItem('pin-sa', 'user_message', 'item-u0', 'SA-U0', 'HARD-PIN keep evidence').ok);

  const seqs = [];
  let lastSummary = '';
  for (let i = 0; i < 10; i++) {
    const cr = svc.requestCompaction('creq-sa-' + i); const ca = P(cr); assert.ok(cr.ok, cr.resultJson);
    const ar = svc.armAttempt('carm-sa-' + i, ca.attemptId, 0); assert.ok(ar.ok, ar.resultJson);
    assert.equal(P(ar).ok, true);
    lastSummary = 'free handoff summary v' + i + ' preserving goal and next steps';
    const res = svc.recordCompactionResult('cres-sa-' + i, ca.attemptId, {
      summaryText: lastSummary, complete: true, finishReason: 'stop', estimatedOutputTokens: 20, maxOutputTokens: 32768,
      promptTokens: 100 + i, completionTokens: 20, hasToolCalls: false, responseHash: hash.sha256Hex('sum-sa-' + i),
    }, '', i === 0 ? 'auto' : 'manual', 10 + i);
    assert.ok(res.ok, res.resultJson);
    assert.equal(P(res).status, 'INSTALLED');
    const st = svc.getState();
    assert.ok(st.checkpoints.length <= 8, 'checkpoint count capped at 8, got ' + st.checkpoints.length + ' at i=' + i);
    seqs.push(st.checkpoints[st.checkpoints.length - 1].seq);
  }
  const st = svc.getState();
  assert.equal(st.checkpoints.length, 8);
  assert.equal(st.checkpoints[st.checkpoints.length - 1].checkpointId, st.threads[0].currentCheckpointId);
  // seq monotonic strictly increasing across installs
  for (let i = 1; i < seqs.length; i++) assert.ok(seqs[i] > seqs[i - 1], 'checkpoint seq must increase: ' + seqs.join(','));
  assert.deepEqual(seqs.slice(-8), [...seqs.slice(-8)].sort((a, b) => a - b));
  assert.ok(st.archivedItemCount > 0);
  assert.ok(st.archivedPayloadBytes > 0);
  assert.ok(st.checkpoints.every(c => c.replacementItemIds.length > 0));

  // Full raw evidence retrievable from append-only archive, including the original old user message text
  const archived = ContextSqlStore.loadAllArchivedItems(driver);
  assert.equal(archived.length, st.archivedItemCount);
  const archOld = archived.find(it => it.kind === 'user_message' && it.text === OLD);
  assert.ok(archOld, 'old raw user message must remain retrievable in archive');
  assert.ok(archived.some(it => it.kind === 'assistant_message') === false); // no live turns in this test
  const seqsOrder = archived.map(it => it.historySequence);
  assert.ok(archived.length > 10);

  // projection/frame after repeated compaction still valid and contains active pin + latest summary; old raw text not in frame
  const pr = svc.prepareTurn('prep-sa', {}); assert.ok(pr.ok, pr.resultJson + ' ' + pr.message);
  const frame = svc.requestFrameJson();
  assert.match(frame, /HARD-PIN keep evidence/);
  assert.match(frame, /free handoff summary v9/);
  assert.equal(frame.includes(OLD), false);
  assert.equal(frame.includes('base64,'), false);

  // reopen keeps archive counters/counts/digest and checkpoint retention
  const reopened = new ContextActor(driver, hash, 2);
  const st2 = reopened.state;
  assert.equal(ContextDigest.stateDigest(st2, hash), ContextDigest.stateDigest(st, hash));
  assert.equal(st2.archivedItemCount, st.archivedItemCount);
  assert.equal(st2.archivedPayloadBytes, st.archivedPayloadBytes);
  assert.equal(st2.checkpoints.length, 8);
  assert.equal(st2.archivedDigestTail, st.archivedDigestTail);
  // storage report stays sane under default budget
  const report = ContextStorageGuard.evaluate(st2, 0, STORAGE_BUDGET_BYTES);
  assert.equal(report.level, 'ok');
  assert.ok(report.logicalStateBytes > 0);
  assert.ok(report.archivedBytes > 0);
});

test('storage quota policy: 256MB default thresholds soft warning/hard read-only; actor blocks new inputs/turns at hard limit while allowing maintenance/compaction; state unchanged when blocked', () => {
  const empty = new ContextState();
  assert.equal(ContextStorageGuard.evaluate(empty, 899, 1000).level, 'ok');
  assert.equal(ContextStorageGuard.evaluate(empty, 900, 1000).level, 'soft_warning');
  assert.equal(ContextStorageGuard.evaluate(empty, 999, 1000).level, 'soft_warning');
  assert.equal(ContextStorageGuard.evaluate(empty, 1000, 1000).level, 'hard_readonly');
  const big = ContextStorageGuard.evaluate(empty, 0, STORAGE_BUDGET_BYTES);
  assert.equal(big.hardLimitBytes, 256 * 1024 * 1024);
  assert.equal(big.softLimitBytes, Math.floor(256 * 1024 * 1024 * 0.9));

  const driver = new NodeSqliteDriver();
  // tiny budget to exercise hard read-only deterministically
  const actor = new ContextActor(driver, hash, 1, 3000);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-q', profile()).ok);
  const pin = svc.pinItem('pin-q', 'user_message', 'item-q', 'Q1', 'Q-PIN');
  assert.ok(pin.ok, pin.resultJson);
  const pinId = P(pin).pinId;
  // ingest pushes state over 3000 bytes (ingest itself was allowed because pre-state was small)
  const u = new LegacyMessageView(); u.id = 'Q1'; u.role = 'user'; u.content = 'Q-EVIDENCE '.repeat(300);
  const ing = svc.ingestConversation('ing-q', [u], null);
  assert.ok(ing.ok, ing.resultJson);
  const reportBefore = actor.storageReport();
  assert.equal(reportBefore.level, 'hard_readonly');
  assert.ok(reportBefore.totalBytes >= 3000);

  const digestBefore = ContextDigest.stateDigest(actor.state, hash);
  const blocked = svc.recordUserMessage('txn-blocked-new-input', 'blocked-new-input', 'user');
  assert.equal(blocked.ok, false);
  assert.equal(blocked.message, 'STORAGE_HARD_LIMIT_READONLY');
  assert.equal(ContextDigest.stateDigest(actor.state, hash), digestBefore);
  const blockedIng = svc.ingestConversation('ing-q2', [u], null);
  assert.equal(blockedIng.ok, false);
  assert.equal(blockedIng.message, 'STORAGE_HARD_LIMIT_READONLY');
  const blockedPrep = svc.prepareTurn('prep-q', {});
  assert.equal(blockedPrep.ok, false);
  assert.equal(blockedPrep.message, 'STORAGE_HARD_LIMIT_READONLY');

  // maintenance allowed: unpin, compaction lifecycle, recovery
  const unp = svc.unpinItem('unpin-q', pinId);
  assert.ok(unp.ok, unp.resultJson);
  const recovered = svc.recoverAfterRestart('rec-q');
  assert.ok(recovered.ok, recovered.resultJson);
  const creq = svc.requestCompaction('creq-q');
  assert.ok(creq.ok, creq.resultJson);
  const ca = P(creq);
  assert.equal(ca.ok, true, creq.resultJson);
  const arm = svc.armAttempt('carm-q', ca.attemptId, 0);
  assert.ok(arm.ok, arm.resultJson);
  assert.equal(P(arm).ok, true);
  const cres = svc.recordCompactionResult('cres-q', ca.attemptId, {
    summaryText: 'quota summary keeps work state', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 8, maxOutputTokens: 32768, promptTokens: 20, completionTokens: 8,
    hasToolCalls: false, responseHash: hash.sha256Hex('sum-q'),
  }, '', 'manual', 7);
  assert.ok(cres.ok, cres.resultJson);
  assert.equal(P(cres).status, 'INSTALLED');

  // after maintenance (archive retains raw evidence, so still hard) new inputs remain blocked
  const stillBlocked = svc.recordUserMessage('txn-still-blocked', 'still-blocked', 'user');
  assert.equal(stillBlocked.ok, false);
  assert.equal(stillBlocked.message, 'STORAGE_HARD_LIMIT_READONLY');
  // a normal-budget actor on same tiny state is allowed (no false positives)
  const normalActor = new ContextActor(new NodeSqliteDriver(), hash, 1);
  normalActor.state = ContextStateOps.newState(profile(), hash);
  const normalSvc = new ContextSessionService(normalActor, hash, profile());
  assert.ok(normalSvc.initSession('init-normal', profile()).ok);
  assert.ok(normalSvc.recordUserMessage('txn-normal-allowed', 'allowed', 'user').ok);
});

test('explicit archive purge: keeps newest N, updates archive counters/bytes, never reuses seq, actor reloads, and hard-read-only can be cleared by explicit purge', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1, 6000);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-pg', profile()).ok);
  const msgs = [];
  for (let i = 0; i < 3; i++) {
    const u = new LegacyMessageView(); u.id = 'PG-' + i; u.role = 'user';
    u.content = ('PURGE-EVIDENCE-' + i + ' ').repeat(150); msgs.push(u);
  }
  assert.ok(svc.ingestConversation('ing-pg', msgs, null).ok);
  assert.equal(actor.storageReport().level, 'hard_readonly');
  assert.equal(svc.recordUserMessage('txn-blocked-at-hard', 'blocked-at-hard', 'user').ok, false);

  // compaction allowed at hard; archives the 3 raw items
  const creq = svc.requestCompaction('creq-pg'); const ca = JSON.parse(creq.resultJson); assert.ok(creq.ok); assert.equal(ca.ok, true);
  assert.ok(JSON.parse(svc.armAttempt('carm-pg', ca.attemptId, 0).resultJson).ok);
  const cres = svc.recordCompactionResult('cres-pg', ca.attemptId, {
    summaryText: 'purge test summary', complete: true, finishReason: 'stop', estimatedOutputTokens: 6, maxOutputTokens: 32768,
    promptTokens: 30, completionTokens: 6, hasToolCalls: false, responseHash: hash.sha256Hex('pg-sum'),
  }, '', 'manual', 2);
  assert.ok(cres.ok, cres.resultJson); assert.equal(JSON.parse(cres.resultJson).status, 'INSTALLED');
  let st = svc.getState();
  assert.equal(st.archivedItemCount, 3);
  assert.equal(st.archivedSeqMax, 3);
  assert.ok(st.archivedPayloadBytes > 0);
  const maxSeq = st.archivedSeqMax;
  const payloadBefore = st.archivedPayloadBytes;

  // explicit purge keeps newest 1 archive row
  const purge1 = ContextSqlStore.purgeArchivedItems(driver, 1);
  assert.equal(purge1.removedCount, 2);
  assert.equal(purge1.remainingCount, 1);
  assert.ok(purge1.removedBytes > 0);
  assert.ok(purge1.remainingBytes > 0);
  actor.reload();
  st = svc.getState();
  assert.equal(st.archivedItemCount, 1);
  assert.equal(st.archivedSeqMax, maxSeq, 'seq max must stay monotonic after purge');
  assert.ok(st.archivedPayloadBytes < payloadBefore);
  assert.equal(st.archivedPayloadBytes, purge1.remainingBytes);
  const rowsAfter1 = driver.query('SELECT archived_seq FROM archived_items ORDER BY archived_seq ASC', []);
  assert.equal(rowsAfter1.length, 1);
  assert.equal(rowsAfter1[0].archived_seq, maxSeq);

  // purge everything -> hard limit clears (active state small) and new input allowed
  const purgeAll = ContextSqlStore.purgeArchivedItems(driver, 0);
  assert.equal(purgeAll.removedCount, 1);
  assert.equal(purgeAll.remainingCount, 0);
  actor.reload();
  st = svc.getState();
  assert.equal(st.archivedItemCount, 0);
  assert.equal(st.archivedPayloadBytes, 0);
  assert.equal(st.archivedSeqMax, maxSeq);
  assert.notEqual(actor.storageReport().level, 'hard_readonly');
  const allowedAgain = svc.recordUserMessage('txn-allowed-after-purge', 'allowed-after-purge', 'user');
  assert.ok(allowedAgain.ok, allowedAgain.message);

  // new compaction archives the new item using a fresh seq (> old max), no row overwrite
  const creq2 = svc.requestCompaction('creq-pg2'); const ca2 = JSON.parse(creq2.resultJson); assert.ok(creq2.ok); assert.equal(ca2.ok, true);
  assert.ok(JSON.parse(svc.armAttempt('carm-pg2', ca2.attemptId, 0).resultJson).ok);
  const cres2 = svc.recordCompactionResult('cres-pg2', ca2.attemptId, {
    summaryText: 'purge test summary 2', complete: true, finishReason: 'stop', estimatedOutputTokens: 6, maxOutputTokens: 32768,
    promptTokens: 25, completionTokens: 6, hasToolCalls: false, responseHash: hash.sha256Hex('pg-sum2'),
  }, '', 'manual', 2);
  assert.ok(cres2.ok, cres2.resultJson); assert.equal(JSON.parse(cres2.resultJson).status, 'INSTALLED');
  assert.equal(svc.getState().archivedSeqMax, maxSeq + 1);
  assert.equal(svc.getState().archivedItemCount, 1);
  assert.ok(ContextSqlStore.loadAllArchivedItems(driver).some(it => it.text === 'allowed-after-purge'));
  const shelf = driver.query('SELECT archived_seq FROM archived_items ORDER BY archived_seq ASC', []);
  assert.equal(shelf.length, 1);
  assert.equal(shelf[0].archived_seq, maxSeq + 1);
});

test('multi-thread checkpoint retention protects every thread current checkpoint; actor external bytes gate allows complete_turn at hard limit; mutation failure committed=false', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-mt', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'MT-U1'; u.role = 'user'; u.content = 'parent history';
  assert.ok(svc.ingestConversation('ing-mt', [u], null).ok);
  // compact T1 -> cp1; add a visible user message then fork T2 after it -> cp2
  let cr = svc.requestCompaction('creq-mt1'); const ca1 = P(cr); assert.ok(cr.ok && ca1.ok, cr.resultJson);
  assert.ok(svc.armAttempt('carm-mt1', ca1.attemptId, 0).ok);
  let res = svc.recordCompactionResult('cres-mt1', ca1.attemptId, {
    summaryText: 'parent summary v1', complete: true, finishReason: 'stop', estimatedOutputTokens: 8,
    maxOutputTokens: 32768, promptTokens: 30, completionTokens: 8, hasToolCalls: false, responseHash: hash.sha256Hex('mt-1'),
  }, '', 'manual', 2);
  assert.ok(res.ok && P(res).status === 'INSTALLED', res.resultJson);
  const st0 = svc.getState();
  const t1Cp = st0.threads[0].currentCheckpointId;
  assert.ok(t1Cp.length > 0);
  const u2 = new LegacyMessageView(); u2.id = 'MT-U2'; u2.role = 'user'; u2.content = 'branch question';
  // directly ingest a new visible item in T1 after compaction
  ContextLegacyIngest.ingestConversation(st0, [u2], hash, null);
  const u2item = st0.items.find(it => it.kind === 'user_message' && it.legacyRef === 'legacy:MT-U2');
  const fork = ContextFork.forkThread(st0, 'T1', u2item.itemId, 'after_item', hash);
  assert.equal(fork.threadId, 'T2');
  const t1 = st0.threads.find(t => t.threadId === 'T1');
  const t2 = st0.threads.find(t => t.threadId === 'T2');
  assert.equal(t1.status, 'archived');
  const t2ForkCp = t2.currentCheckpointId;
  const forkCpAtCreation = st0.checkpoints.find(c => c.checkpointId === t2ForkCp);
  assert.ok(forkCpAtCreation && forkCpAtCreation.seq > 1, 'fork checkpoint seq must continue global monotonic sequence');

  // compact T2 repeatedly; retention must never evict archived T1's current checkpoint.
  for (let i = 0; i < 9; i++) {
    const req = svc.requestCompaction('creq-mt2-' + i); const ca = P(req); assert.ok(req.ok && ca.ok, req.resultJson);
    assert.ok(svc.armAttempt('carm-mt2-' + i, ca.attemptId, 0).ok);
    const r = svc.recordCompactionResult('cres-mt2-' + i, ca.attemptId, {
      summaryText: 'child summary v' + i, complete: true, finishReason: 'stop', estimatedOutputTokens: 8,
      maxOutputTokens: 32768, promptTokens: 25, completionTokens: 8, hasToolCalls: false,
      responseHash: hash.sha256Hex('mt2-' + i),
    }, '', 'manual', 2);
    assert.ok(r.ok && P(r).status === 'INSTALLED', r.resultJson);
    const st = svc.getState();
    assert.ok(st.checkpoints.length <= 8);
    assert.ok(st.checkpoints.some(c => c.checkpointId === t1.currentCheckpointId),
      'archived parent current checkpoint must survive child compaction retention');
    assert.ok(st.checkpoints.some(c => c.checkpointId === st.threads.find(th => th.threadId === 'T2').currentCheckpointId));
  }
  const stAfter = svc.getState();
  assert.equal(stAfter.checkpoints.length, 8);
  assert.ok(stAfter.checkpoints.some(c => c.checkpointId === t1Cp), 'original T1 checkpoint remains protected as T1 current');
  // Projection of archived T1 still has its summarized view (checkpoint not evicted).
  const t1vis = ContextProjection.visibleItems(stAfter, 'T1');
  assert.ok(t1vis.some(it => it.kind === 'compaction_summary' && it.text.includes('parent summary v1')));
});

test('actor hard-limit gate counts external attachment bytes, allows in-flight complete_turn, and reports committed=false on mutation failure', () => {
  const driver = new NodeSqliteDriver();
  let external = 0;
  const actor = new ContextActor(driver, hash, 1, 3000, () => external);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-ext', profile()).ok);
  const inp = svc.acceptInput('acc-ext', 'client-ext', 'p-ext'); assert.ok(inp.ok, inp.resultJson);
  const inputId = P(inp).inputId;
  const prep = svc.prepareTurn('prep-ext', { [inputId]: 'external quota turn' });
  assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  const plan = P(prep); assert.equal(plan.status, 'TURN_PLAN');
  assert.ok(svc.armAttempt('arm-ext', plan.attemptId, 0).ok);
  // attachment binaries push the session over hard limit while attempt is armed
  external = 5000;
  const blocked = svc.recordUserMessage('blocked-ext', 'new input blocked by external bytes', 'user');
  assert.equal(blocked.ok, false);
  assert.equal(blocked.message, 'STORAGE_HARD_LIMIT_READONLY');
  assert.equal(blocked.committed, false);
  const done = svc.completeTurn('done-ext', plan.attemptId, {
    text: 'in-flight completion allowed', complete: true, finishReason: 'stop', toolCalls: [],
    promptTokens: 20, completionTokens: 8, responseHash: hash.sha256Hex('ext-done'),
  });
  assert.ok(done.ok, done.resultJson + ' ' + done.message);
  assert.equal(P(done).status, 'RUN_COMPLETED');
  assert.ok(svc.getState().items.some(it => it.kind === 'assistant_message' && it.text === 'in-flight completion allowed'));

  // Mutation that throws must report committed=false and restore committed state.
  const digest = ContextDigest.stateDigest(actor.state, hash);
  const failed = actor.submit('txn-mut-throw', 'record_user_message', () => { throw new Error('SIMULATED_MUTATION_FAILURE'); });
  assert.equal(failed.ok, false);
  assert.equal(failed.committed, false);
  assert.equal(ContextDigest.stateDigest(actor.state, hash), digest);
});

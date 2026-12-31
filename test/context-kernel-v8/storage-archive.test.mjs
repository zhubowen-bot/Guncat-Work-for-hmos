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

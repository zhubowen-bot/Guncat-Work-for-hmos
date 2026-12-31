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

test('live sync: kernel turn/tool/tool-image/reminder/steer explicitly recorded; legacy re-ingest of conv.messages skips live turn; compaction uses free text + pinnedText and invalidates once', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init', profile()).ok);

  // old legacy message imported at run start
  const u1 = new LegacyMessageView(); u1.id = 'L1'; u1.role = 'user'; u1.content = 'first ask';
  assert.ok(svc.ingestConversation('ing1', [u1], null).ok);

  // turn 1: plan/arm/complete with tool call + reasoning + live legacyRef
  const p1 = svc.prepareTurn('prep1', {});
  assert.ok(p1.ok, p1.resultJson); const plan1 = P(p1);
  const r1 = svc.requestFrameJson();
  assert.ok(svc.armAttempt('arm1', plan1.attemptId, 0).ok);
  const comp = svc.completeTurn('done1', plan1.attemptId, {
    text: 'let me look', complete: true, finishReason: 'tool_calls',
    reasoning: 'think-1', thinkingSignature: 'sig-1', redactedThinking: 'red-1', reasoningItems: '[{"type":"r"}]',
    toolCalls: [{ name: 'view_image', argsJson: '{"path":"a.png"}' }],
    promptTokens: 100, completionTokens: 20, responseHash: hash.sha256Hex('live-1'),
    legacyRef: 'legacy:LiveA',
  });
  assert.ok(comp.ok, comp.resultJson); const done1 = P(comp);
  assert.equal(done1.batchId.length > 0, true);
  assert.equal(done1.callUids.length, 1);
  assert.equal(svc.beginToolExecution('tb1', done1.batchId, done1.callUids[0]).ok, true);
  assert.equal(P(svc.recordToolResult('tr1', done1.batchId, done1.callUids[0], 'image loaded', false)).status, 'TOOL_BATCH_SEALED');
  // tool image file_id binding recorded on its function_call_output
  const ti = svc.recordToolImage('ti1', done1.callUids[0], 'tool.png', 'image/png', 'file_id', 'file-tool-1', '',
    hash.sha256Hex('file_id:file-tool-1'), 0, '');
  assert.ok(ti.ok, ti.resultJson); assert.equal(P(ti).ok, true);
  // harness reminder + steer (raw steer message S1 also exists in conv.messages)
  assert.equal(P(svc.recordUserMessage('rem1', '[重复提醒] 换一个工具', 'harness', '')).ok, true);
  assert.equal(P(svc.recordUserMessage('steer-injected', '[用户插话] 请先验证缓存', 'steer', 'legacy:S1')).ok, true);

  const stateAfterLive = svc.getState();
  const digestBeforeReingest = ContextDigest.stateDigest(stateAfterLive, hash);
  const itemCountBefore = stateAfterLive.items.length;
  // conv.messages as ChatViewModel persists them: old L1, live assistant turn LiveA (same content as streamed),
  // raw steer message S1 (id matches legacyRef). Re-ingest must add NOTHING.
  const liveA = new LegacyMessageView(); liveA.id = 'LiveA'; liveA.role = 'assistant';
  liveA.content = 'let me look'; liveA.reasoning = 'think-1'; liveA.thinkingSignature = 'sig-1';
  liveA.redactedThinking = 'red-1'; liveA.reasoningItems = '[{"type":"r"}]';
  liveA.toolCalls = [{ id: 'provider-call-id', name: 'view_image', argsJson: '{"path":"a.png"}', result: 'image loaded', isError: false }];
  const s1 = new LegacyMessageView(); s1.id = 'S1'; s1.role = 'user'; s1.content = 'please verify cache';
  const reing = svc.ingestConversation('ing2', [u1, liveA, s1], null);
  assert.ok(reing.ok, reing.resultJson);
  assert.equal(P(reing).ingestedMessages, 0);
  assert.equal(P(reing).skippedMessages, 3);
  assert.equal(svc.getState().items.length, itemCountBefore);
  assert.equal(ContextDigest.stateDigest(svc.getState(), hash), digestBeforeReingest);

  // projection: assistant grouped with output attachment + preserved reasoning; harness/steer in order
  const proj = ContextLoopProjection.project(svc.getState(), hash);
  const kinds = proj.messages.map(m => m.kind);
  assert.deepEqual(kinds, ['user_message', 'assistant_message', 'user_message', 'user_message']);
  const am = proj.messages[1];
  assert.equal(am.reasoning, 'think-1');
  assert.equal(am.toolCalls.length, 1);
  assert.equal(am.toolCalls[0].outputFound, true);
  assert.equal(am.toolCalls[0].outputText, 'image loaded');
  assert.equal(am.toolCalls[0].outputAttachments.length, 1);
  assert.equal(am.toolCalls[0].outputAttachments[0].mode, 'file_id');
  assert.equal(am.toolCalls[0].outputAttachments[0].fileId, 'file-tool-1');
  assert.equal(proj.messages[2].text, '[重复提醒] 换一个工具');
  assert.ok(proj.messages[3].text.includes('请先验证缓存'));

  const f1 = svc.requestFrameJson();
  assert.match(f1, /"file_id":"file-tool-1"/);

  // compaction while run is active: free-text accepted, pinnedText carried, explicit invalidation recorded once
  const creq = svc.requestCompaction('creq');
  assert.ok(creq.ok, creq.resultJson); const ca = P(creq);
  assert.ok(svc.armAttempt('carm', ca.attemptId, 0).ok);
  const cres = svc.recordCompactionResult('cres', ca.attemptId, {
    summaryText: 'Goal: verify cache prefix. Tool image view confirmed. Next: finish integration.',
    complete: true, finishReason: 'stop', estimatedOutputTokens: 20, maxOutputTokens: 32768,
    promptTokens: 150, completionTokens: 20, hasToolCalls: false, responseHash: hash.sha256Hex('sum1'),
  }, 'PINNED: user requires byte-identical prefix');
  assert.ok(cres.ok, cres.resultJson); assert.equal(P(cres).status, 'INSTALLED');
  // next prepareTurn commits invalidation and frame contains pinned memory + summary
  const p2 = svc.prepareTurn('prep2', {});
  assert.ok(p2.ok, p2.resultJson + ' ' + p2.message);
  const inv = svc.getState().invalidations;
  assert.ok(inv.length >= 1);
  assert.equal(inv[inv.length - 1].reason, 'compaction');
  const f2 = svc.requestFrameJson();
  assert.notEqual(f2, f1);
  assert.ok(!f2.startsWith(f1));
  assert.match(f2, /PINNED: user requires byte-identical prefix/);
  assert.match(f2, /Goal: verify cache prefix\. Tool image view confirmed\. Next: finish integration\./);

  // failed attempt releases state machine: abort request without response, then next prepareTurn works
  const plan2 = P(p2);
  assert.ok(svc.failAttempt('fail2', plan2.attemptId, 'aborted').ok);
  const p3 = svc.prepareTurn('prep3', {});
  assert.ok(p3.ok, p3.resultJson + ' ' + p3.message);
  const plan3 = P(p3);
  assert.ok(svc.armAttempt('arm3', plan3.attemptId, 0).ok);
  const done3 = svc.completeTurn('done3', plan3.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls', toolCalls: [{ name: 'bash', argsJson: '{}' }],
    promptTokens: 110, completionTokens: 10, responseHash: hash.sha256Hex('live-3'), legacyRef: 'legacy:LiveB',
  });
  assert.ok(done3.ok); const d3 = P(done3);
  // abort in-flight tool batch seals remaining calls conservatively and does not block next prepareTurn
  const ab = svc.abortToolBatch('abort-b', d3.batchId, '(执行被中断, 无结果)');
  assert.ok(ab.ok, ab.resultJson);
  assert.equal(P(ab).status, 'TOOL_BATCH_SEALED');
  const pAfterAbort = svc.prepareTurn('prep4', {});
  assert.ok(pAfterAbort.ok, pAfterAbort.resultJson + ' ' + pAfterAbort.message);
});

test('restart recovery: armed turn attempt + open tool batch + armed compaction recover conservatively; next prepareTurn works; protocol pairs valid', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, profile());
  assert.ok(svc.initSession('init-r', profile()).ok);
  const u = new LegacyMessageView(); u.id = 'R1'; u.role = 'user'; u.content = 'crash test';
  assert.ok(svc.ingestConversation('ing-r', [u], null).ok);

  // turn with tool call -> open batch; also leave armed compaction attempt? Can't both active; do batch case
  const p1 = svc.prepareTurn('prep-r1', {}); const plan1 = P(p1); assert.ok(p1.ok);
  assert.ok(svc.armAttempt('arm-r1', plan1.attemptId, 0).ok);
  const c1 = svc.completeTurn('done-r1', plan1.attemptId, {
    text: 'running tool', complete: true, finishReason: 'tool_calls',
    toolCalls: [{ name: 'bash', argsJson: '{"cmd":"rm -rf tmp"}' }],
    promptTokens: 10, completionTokens: 2, responseHash: hash.sha256Hex('r1'), legacyRef: 'legacy:LiveCrash',
  });
  assert.ok(c1.ok); const d1 = P(c1);
  // simulate crash before any tool result recorded (batch open, one pending)
  assert.ok(svc.armAttempt('x', plan1.attemptId, 0).ok === true); // replay/no-op? actually NOT_PREPARED -> not ok; ignore

  // also simulate a second fresh session crash while compaction armed? Instead test reopen recovery on this state:
  // force an armed turn attempt too by manually preparing after fixing? Can't prepare while batch open. So first recover, then test armed attempt separately.
  const reopened = new ContextActor(driver, hash, 2);
  const svc2 = new ContextSessionService(reopened, hash, profile());
  assert.ok(svc2.initSession('init-r2', profile()).ok);
  const rec = svc2.recoverAfterRestart('recover-1');
  assert.ok(rec.ok, rec.resultJson);
  assert.equal(P(rec).status, 'RECOVERED');
  const st = svc2.getState();
  assert.equal(st.toolBatches[0].state, 'sealed');
  assert.equal(st.toolBatches[0].calls[0].state, 'unknown');
  assert.equal(st.toolBatches[0].calls[0].isError, true);
  const outItem = st.items.find(it => it.kind === 'function_call_output' && it.callUid === d1.callUids[0]);
  assert.ok(outItem);
  assert.ok(outItem.text.includes('执行结果未知'));
  assert.equal(outItem.isError, true);
  assert.equal(st.events[st.events.length - 1].eventType, 'recovered_after_restart');
  // projection groups unknown output under tool call; next prepareTurn works and invalidation/prefix consistent
  const proj = ContextLoopProjection.project(st, hash);
  const am = proj.messages.find(m => m.kind === 'assistant_message');
  assert.equal(am.toolCalls.length, 1);
  assert.equal(am.toolCalls[0].outputFound, true);
  assert.equal(am.toolCalls[0].isError, true);

  const p2 = svc2.prepareTurn('prep-r2', {});
  assert.ok(p2.ok, p2.resultJson + ' ' + p2.message);
  const plan2 = P(p2);
  assert.ok(svc2.armAttempt('arm-r2', plan2.attemptId, 0).ok);
  // crash while armed with NO response: reopen again, recover abandons attempt, history unchanged
  const reopened2 = new ContextActor(driver, hash, 3);
  const svc3 = new ContextSessionService(reopened2, hash, profile());
  assert.ok(svc3.initSession('init-r3', profile()).ok);
  const beforeItems = svc3.getState().items.length;
  const rec2 = svc3.recoverAfterRestart('recover-2');
  assert.ok(rec2.ok);
  assert.equal(P(rec2).status, 'RECOVERED');
  assert.equal(svc3.getState().items.length, beforeItems);
  const staleAttempt = svc3.getState().attempts.find(a => a.attemptId === plan2.attemptId);
  assert.equal(staleAttempt.state, 'failed_request');
  assert.equal(staleAttempt.errorCode, 'recovered_after_restart');
  const p3 = svc3.prepareTurn('prep-r3', {});
  assert.ok(p3.ok, p3.resultJson + ' ' + p3.message);
  const plan3 = P(p3);
  // compaction armed crash recovery: fail before summary, reopen recovers it
  assert.ok(svc3.failAttempt('fail-r3', plan3.attemptId, 'test').ok);
  const creq = svc3.requestCompaction('creq-r3'); const ca = P(creq); assert.ok(creq.ok);
  assert.ok(svc3.armAttempt('carm-r3', ca.attemptId, 0).ok);
  const reopened3 = new ContextActor(driver, hash, 4);
  const svc4 = new ContextSessionService(reopened3, hash, profile());
  assert.ok(svc4.initSession('init-r4', profile()).ok);
  const rec3 = svc4.recoverAfterRestart('recover-3');
  assert.ok(rec3.ok);
  assert.equal(P(rec3).status, 'RECOVERED');
  const cpAttempt = svc4.getState().attempts.find(a => a.attemptId === ca.attemptId);
  assert.equal(cpAttempt.state, 'failed_validation');
  const p4 = svc4.prepareTurn('prep-r4', {});
  assert.ok(p4.ok, p4.resultJson + ' ' + p4.message);
});

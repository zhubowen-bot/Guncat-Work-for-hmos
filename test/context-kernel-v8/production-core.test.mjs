import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { ContextProfile, SummaryValidationInput, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { SummaryGate, FixedBudget } from './gen-prod/ContextSummary.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

function deepseekProfile() {
  const p = new ContextProfile();
  p.provider = 'deepseek';
  p.model = 'deepseek-v4';
  p.protocol = 'openai-completions';
  p.baseUrl = 'https://api.deepseek.com';
  p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'STATIC SYSTEM PROMPT';
  p.fixedUiPrompt = 'STATIC UI MODE PROMPT';
  p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = true;
  p.uploadAllImagesViaFilesApi = true;
  return p;
}

test('production pure kernel: cache prefix stable across turns/tools/host snapshots, restart bytes equal', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const u = ContextStateOps.appendUserMessage(state, 'fix cache bug');
  const r1 = ContextProjection.buildRequestFrame(state, hash);
  ContextStateOps.appendAssistantMessage(state, 'inspecting');
  ContextStateOps.appendToolCall(state, 'tb1', 0, 'read_file', '{"path":"a.ts"}');
  const r2pre = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r2pre.bytes.startsWith(r1.bytes));
  const out = ContextStateOps.appendToolOutput(state, 'tb1:0', 'file content');
  const r2 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r2.bytes.startsWith(r1.bytes));
  assert.ok(r2.bytes.includes(out.itemId) === false); // item id is not leaked into request; text is present
  const h1 = ContextStateOps.appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 files=[a]', hash);
  assert.equal(h1.appended, true);
  const r3 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r3.bytes.startsWith(r2.bytes));
  const hSame = ContextStateOps.appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 files=[a]', hash);
  assert.equal(hSame.appended, false);
  const r3b = ContextProjection.buildRequestFrame(state, hash);
  assert.equal(r3b.hash, r3.hash);
  const h2 = ContextStateOps.appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 files=[a,b]', hash);
  assert.equal(h2.appended, true);
  const r4 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r4.bytes.startsWith(r3.bytes));

  // Simulated cold restart: reset only lastRequest then rebuild => byte-identical request.
  const savedBytes = state.lastRequestBytes;
  const savedHash = state.lastRequestHash;
  state.lastRequestBytes = '';
  state.lastRequestHash = '';
  const reopened = ContextProjection.buildRequestFrame(state, hash);
  assert.equal(reopened.bytes, savedBytes);
  assert.equal(reopened.hash, savedHash);
});

test('production pure kernel: Files API binding before first request is immutable and no base64 is stored in items', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const u = ContextStateOps.appendUserMessage(state, 'images');
  const bytes = 'IMAGEDATA';
  const sha = hash.sha256Hex(bytes);
  const att = ContextStateOps.appendAttachment(state, u.itemId, 'user_message', 0, 'a.png', 'image/png', 'image', 'upload', sha, bytes.length, 'files/a.png');
  assert.equal(att.text, ''); // no base64 text in item
  assert.throws(() => ContextProjection.buildRequestFrame(state, hash), /MISSING_ATTACHMENT_BINDING/);
  const endpointKey = ContextProjection.endpointKey(state.profile, hash);
  ContextStateOps.registerAttachmentBinding(state, att.itemId, endpointKey, 'file_id', 'file-abc123', '', sha, 'txn1');
  // binding immutable
  assert.throws(() => ContextStateOps.registerAttachmentBinding(state, att.itemId, endpointKey, 'base64_fallback', '', '', sha, 'txn2'), /ATTACHMENT_BINDING_IMMUTABLE/);
  const r1 = ContextProjection.buildRequestFrame(state, hash);
  assert.match(r1.bytes, /"file_id":"file-abc123"/);
  assert.match(r1.bytes, /"type":"file"/);
  assert.doesNotMatch(r1.bytes, /base64/);
  ContextStateOps.appendAssistantMessage(state, 'seen');
  const r2 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r2.bytes.startsWith(r1.bytes));
  assert.match(r2.bytes, /file-abc123/);
});

test('production pure kernel: compaction requires explicit invalidation; tamper detected; free summary and 1M budget basic', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  ContextStateOps.appendUserMessage(state, 'task');
  const r1 = ContextProjection.buildRequestFrame(state, hash);
  ContextStateOps.appendAssistantMessage(state, 'done step');
  const r2 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r2.bytes.startsWith(r1.bytes));

  // forbidden in-place rewrite
  state.items[0].text = 'task MUTATED';
  assert.throws(() => ContextProjection.buildRequestFrame(state, hash), /CACHE_PREFIX_BROKEN/);
  state.items[0].text = 'task';
  ContextProjection.buildRequestFrame(state, hash); // restore lastRequest to original

  const cp = ContextStateOps.compactThread(state, 'Free-form summary, no required sections.\nDecisions: keep prefix cache.', 'PINNED constraint', 0);
  assert.ok(cp.checkpointId);
  assert.throws(() => ContextProjection.buildRequestFrame(state, hash), /CACHE_PREFIX_BROKEN/);
  const r3 = ContextProjection.buildRequestFrame(state, hash, 'compaction', cp.checkpointId);
  assert.equal(state.invalidations.length, 1);
  assert.equal(state.invalidations[0].reason, 'compaction');
  ContextStateOps.appendUserMessage(state, 'continue');
  const r4 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(r4.bytes.startsWith(r3.bytes));

  // free-text summary basic gate
  const inp = new SummaryValidationInput();
  inp.text = 'Arbitrary free-form prose.\nNo sections, no markers, no citations.';
  inp.complete = true;
  inp.finishReason = 'stop';
  assert.equal(SummaryGate.validateBasic(inp).ok, true);
  // normalized completion reasons from Anthropic stop_reason and Responses completed
  inp.finishReason = 'end_turn';
  assert.equal(SummaryGate.validateBasic(inp).ok, true);
  inp.finishReason = 'completed';
  assert.equal(SummaryGate.validateBasic(inp).ok, true);
  inp.finishReason = 'max_tokens';
  assert.equal(SummaryGate.validateBasic(inp).reason, 'invalid_finish');
  inp.finishReason = '';
  assert.equal(SummaryGate.validateBasic(inp).reason, 'invalid_finish');
  inp.finishReason = 'stop';
  inp.text = '   ';
  assert.equal(SummaryGate.validateBasic(inp).reason, 'empty_summary');
  inp.text = 'x'; inp.complete = true; inp.finishReason = 'stop'; inp.hasToolCalls = true;
  assert.equal(SummaryGate.validateBasic(inp).reason, 'tool_calls_in_summary');
  inp.hasToolCalls = false; inp.complete = false;
  assert.equal(SummaryGate.validateBasic(inp).reason, 'incomplete_response');
  inp.complete = true; inp.finishReason = 'stop'; inp.estimatedOutputTokens = 999999; inp.maxOutputTokens = 32768;
  assert.equal(SummaryGate.validateBasic(inp).reason, 'too_long');

  // fixed 1M budget
  assert.equal(FixedBudget.decide(800000).needsCompact, false);
  assert.equal(FixedBudget.decide(900000).needsCompact, true);
  assert.equal(FixedBudget.decide(1000001).code, 'BLOCKED_CONTEXT_CAPACITY');
  assert.equal(FixedBudget.decide(100, 32000).code, 'UNSUPPORTED_SMALL_WINDOW_MODEL');
});

import { ContextDeliveryOps } from './gen-prod/ContextDeliveryOps.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextFork } from './gen-prod/ContextFork.ts';

test('production pure kernel: inputs/item_delivery pending -> sampled/excluded; attachments follow parent; raw path excludes old branches', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const in1 = ContextDeliveryOps.acceptInput(state, 'client-1', 'p1');
  const again = ContextDeliveryOps.acceptInput(state, 'client-1', 'p1');
  assert.equal(again.inputId, in1.inputId);
  const u = ContextDeliveryOps.materializeInput(state, in1.inputId, 'user says fix cache');
  assert.equal(ContextDeliveryOps.findDelivery(state, 'T1', u.itemId).state, 'pending');
  const att = ContextStateOps.appendAttachment(state, u.itemId, 'user_message', 0, 'a.png', 'image/png', 'image', 'upload', hash.sha256Hex('img'), 3, 'files/a.png');
  // no binding yet; test visibility only
  assert.equal(ContextProjection.visibleItems(state).some(it => it.itemId === u.itemId), true);
  assert.equal(ContextProjection.visibleItems(state).some(it => it.itemId === att.itemId), true);
  const digest1 = ContextDigest.stateDigest(state, hash);
  ContextDeliveryOps.excludeInput(state, in1.inputId);
  assert.equal(ContextDeliveryOps.findDelivery(state, 'T1', u.itemId).state, 'excluded');
  assert.equal(ContextProjection.visibleItems(state).some(it => it.itemId === u.itemId), false);
  assert.equal(ContextProjection.visibleItems(state).some(it => it.itemId === att.itemId), false);
  const digest2 = ContextDigest.stateDigest(state, hash);
  assert.notEqual(digest1, digest2);
  const cloned = JSON.parse(JSON.stringify(state));
  assert.equal(ContextDigest.stateDigest(cloned, hash), digest2);
});

test('production pure kernel: fork after user excludes future items, T1 archived read-only, T2 starts with prefix/H_T2; new T2 write works', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const u1 = ContextStateOps.appendUserMessage(state, 'first request');
  const att = ContextStateOps.appendAttachment(state, u1.itemId, 'user_message', 0, 'a.png', 'image/png', 'image', 'upload', hash.sha256Hex('img1'), 4, 'files/a.png');
  const endpointKey = ContextProjection.endpointKey(state.profile, hash);
  ContextStateOps.registerAttachmentBinding(state, att.itemId, endpointKey, 'file_id', 'file-x', '', hash.sha256Hex('img1'), 't1');
  ContextStateOps.appendAssistantMessage(state, 'answer one');
  const u2 = ContextStateOps.appendUserMessage(state, 'second request future branch');
  ContextStateOps.appendHostContextIfChanged(state, 'runtime_snapshot', 'date=2026-12-31 files=[a]', hash);
  const r1 = ContextProjection.buildRequestFrame(state, hash);

  const fork = ContextFork.forkThread(state, 'T1', u1.itemId, 'after_item', hash);
  assert.equal(state.activeThreadId, 'T2');
  assert.equal(ContextProjection.findThread(state, 'T1').status, 'archived');
  const visT2 = ContextProjection.visibleItems(state, 'T2');
  const ids = visT2.map(it => it.itemId);
  assert.equal(ids.includes(u1.itemId), true);
  assert.equal(ids.includes(att.itemId), true);
  assert.equal(ids.includes(u2.itemId), false, 'future T1 branch item must not leak into T2');
  assert.equal(visT2[0].kind, 'memory_context');
  assert.equal(visT2.some(it => it.kind === 'host_context'), true, 'latest host aggregate H_T2 present');
  // T1 archived visible history unchanged (still includes its own original items).
  assert.equal(ContextProjection.visibleItems(state, 'T1').some(it => it.itemId === u2.itemId), true);

  // Fork pre-records an explicit pending invalidation (reason='fork'), so the first child request is
  // accepted by the cache guard and audited; subsequent child requests remain append-only.
  const rT2 = ContextProjection.buildRequestFrame(state, hash);
  assert.equal(state.invalidations.length, 1);
  assert.equal(state.invalidations[0].reason, 'fork');
  assert.equal(state.invalidations[0].checkpointId, fork.checkpointId);
  assert.equal(state.pendingInvalidationReason, '');
  assert.equal(state.pendingInvalidationCheckpointId, '');
  const rT2NoNew = rT2.bytes;
  ContextStateOps.appendUserMessage(state, 'continue on T2');
  const rT2b = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(rT2b.bytes.startsWith(rT2NoNew));
});

import { ContextKernel, CompleteResponse, SummaryResponse, ToolCallRequest } from './gen-prod/ContextKernel.ts';

test('production kernel: prepare/arm/complete turn, tool batch execution+seal, two-phase compaction, explicit cache invalidation', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const kernel = new ContextKernel(state, hash);
  const inp = ContextDeliveryOps.acceptInput(state, 'c-turn1', 'payload1');
  const texts = {}; texts[inp.inputId] = 'Please inspect then edit';
  const prep = kernel.prepareTurn(texts);
  assert.equal(prep.ok, true);
  assert.equal(prep.status, 'TURN_PLAN');
  const arm = kernel.armAttempt(prep.attemptId, 1000);
  assert.equal(arm.ok, true);
  const tc = new ToolCallRequest(); tc.name = 'read_file'; tc.argsJson = '{"path":"a.ts"}';
  const resp = new CompleteResponse(); resp.text = 'reading file'; resp.complete = true; resp.finishReason = 'stop'; resp.toolCalls = [tc]; resp.responseHash = 'rh1';
  const done = kernel.completeTurn(prep.attemptId, resp);
  assert.equal(done.ok, true);
  assert.equal(done.status, 'TOOL_CALLS_PENDING');
  const batch = state.toolBatches[0];
  assert.equal(batch.state, 'open');
  assert.equal(kernel.beginToolExecution(batch.batchId, batch.calls[0].callUid).ok, true);
  const tr = kernel.recordToolResult(batch.batchId, batch.calls[0].callUid, 'file body');
  assert.equal(tr.status, 'TOOL_BATCH_SEALED');
  assert.equal(batch.state, 'sealed');
  assert.equal(state.itemDeliveries.find(d => d.itemId === state.items.find(i => i.inputId === inp.inputId).itemId).state, 'pending');

  // next turn without tools completes run, marks sampled
  const prep2 = kernel.prepareTurn({});
  assert.equal(prep2.ok, true);
  assert.equal(kernel.armAttempt(prep2.attemptId, 1200).ok, true);
  const resp2 = new CompleteResponse(); resp2.text = 'done'; resp2.complete = true; resp2.finishReason = 'stop'; resp2.responseHash = 'rh2';
  const done2 = kernel.completeTurn(prep2.attemptId, resp2);
  assert.equal(done2.status, 'RUN_COMPLETED');
  assert.equal(state.activeRunId, '');
  const userItem = state.items.find(i => i.inputId === inp.inputId);
  assert.equal(state.itemDeliveries.find(d => d.itemId === userItem.itemId).state, 'sampled');

  // compaction: invalid free-text response (incomplete) must not install
  const cr = kernel.requestCompaction();
  assert.equal(cr.ok, true);
  assert.equal(kernel.armAttempt(cr.attemptId, 500).ok, true);
  const bad = new SummaryResponse(); bad.summaryText = 'x'; bad.complete = false; bad.finishReason = 'stop'; bad.responseHash = 'sbad';
  const badRes = kernel.recordCompactionResult(cr.attemptId, bad);
  assert.equal(badRes.ok, false);
  assert.equal(badRes.code, 'incomplete_response');
  assert.equal(state.checkpoints.length, 0);

  const cr2 = kernel.requestCompaction();
  assert.equal(cr2.ok, true);
  assert.equal(kernel.armAttempt(cr2.attemptId, 500).ok, true);
  const good = new SummaryResponse(); good.summaryText = 'Free text: fixed cache, next run tests.'; good.complete = true; good.finishReason = 'stop'; good.estimatedOutputTokens = 20; good.responseHash = 'sgood';
  const goodRes = kernel.recordCompactionResult(cr2.attemptId, good);
  assert.equal(goodRes.ok, true);
  assert.equal(goodRes.status, 'INSTALLED');
  // Next request after compaction auto-records explicit invalidation and does not break.
  const frameAfter = ContextProjection.buildRequestFrame(state, hash);
  assert.equal(state.invalidations.length, 1);
  assert.equal(state.invalidations[0].reason, 'compaction');
  ContextStateOps.appendUserMessage(state, 'continue after compact');
  const frameAfter2 = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(frameAfter2.bytes.startsWith(frameAfter.bytes));
});

import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';

test('production loop projection: reasoning preserved, tool calls grouped with outputs, Files API modes projected, append-only prefix stable', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const inp = ContextDeliveryOps.acceptInput(state, 'client-lp1', 'payload');
  const u1 = ContextDeliveryOps.materializeInput(state, inp.inputId, 'look at this image');
  const pngHash = hash.sha256Hex('png-bytes');
  const att = ContextStateOps.appendAttachment(state, u1.itemId, 'user_message', 0, 'a.png', 'image/png', 'image', 'upload', pngHash, 4, 'attachments/a.png');
  const ep = ContextProjection.endpointKey(state.profile, hash);
  ContextStateOps.registerAttachmentBinding(state, att.itemId, ep, 'file_id', 'file-abc', '', pngHash, 'txn-bind');

  const k = new ContextKernel(state, hash);
  const prep = k.prepareTurn({});
  assert.ok(prep.ok);
  const arm = k.armAttempt(prep.attemptId, 0);
  assert.ok(arm.ok);
  const done = k.completeTurn(prep.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls',
    toolCalls: [{ name: 'view_image', argsJson: '{"path":"a.png"}' }],
    reasoning: 'I should look at the image first.', thinkingSignature: 'tsig-1', redactedThinking: 'redacted-1', reasoningItems: '[{"type":"reasoning"}]',
    promptTokens: 100, completionTokens: 20, responseHash: hash.sha256Hex('r1'),
  });
  assert.ok(done.ok, done.code + ' ' + done.status);
  assert.equal(done.status, 'TOOL_CALLS_PENDING');
  assert.equal(k.beginToolExecution(done.batchId, done.callUids[0]).ok, true);
  const rec = k.recordToolResult(done.batchId, done.callUids[0], 'image loaded', true);
  assert.ok(rec.ok, rec.code);
  assert.equal(rec.status, 'TOOL_BATCH_SEALED');
  const outItem = state.items[state.items.length - 1];
  assert.equal(outItem.kind, 'function_call_output');
  const outAtt = ContextStateOps.appendAttachment(state, outItem.itemId, 'tool_output', 0, 'result.png', 'image/png', 'image', 'tool_image', hash.sha256Hex('out-png'), 7, 'attachments/result.png');
  const outHash = hash.sha256Hex('out-png');
  ContextStateOps.registerAttachmentBinding(state, outAtt.itemId, ep, 'url', '', 'https://example.com/result.png', outHash, 'txn-bind2');

  const proj1 = ContextLoopProjection.project(state, hash);
  assert.equal(proj1.systemPrompt, 'STATIC SYSTEM PROMPT');
  assert.equal(proj1.messages.length, 2);
  assert.equal(proj1.messages[0].kind, 'user_message');
  assert.equal(proj1.messages[0].text, 'look at this image');
  assert.equal(proj1.messages[0].attachments.length, 1);
  assert.equal(proj1.messages[0].attachments[0].mode, 'file_id');
  assert.equal(proj1.messages[0].attachments[0].fileId, 'file-abc');
  assert.equal(proj1.messages[0].attachments[0].contentSha256, pngHash);
  const am = proj1.messages[1];
  assert.equal(am.kind, 'assistant_message');
  assert.equal(am.reasoning, 'I should look at the image first.');
  assert.equal(am.thinkingSignature, 'tsig-1');
  assert.equal(am.redactedThinking, 'redacted-1');
  assert.equal(am.reasoningItems, '[{"type":"reasoning"}]');
  assert.equal(am.toolCalls.length, 1);
  assert.equal(am.toolCalls[0].name, 'view_image');
  assert.equal(am.toolCalls[0].outputFound, true);
  assert.equal(am.toolCalls[0].outputText, 'image loaded');
  assert.equal(am.toolCalls[0].isError, true);
  assert.equal(am.toolCalls[0].outputAttachments.length, 1);
  assert.equal(am.toolCalls[0].outputAttachments[0].mode, 'url');
  assert.equal(am.toolCalls[0].outputAttachments[0].url, 'https://example.com/result.png');

  // append-only host snapshots preserve the earlier projected message prefix
  const before = JSON.stringify(proj1.messages);
  const h1 = ContextStateOps.appendHostContextIfChanged(state, 'runtime', '【运行时上下文】snapshot v1', hash);
  assert.equal(h1.appended, true);
  const h2 = ContextStateOps.appendHostContextIfChanged(state, 'runtime', '【运行时上下文】snapshot v1', hash);
  assert.equal(h2.appended, false);
  const proj2 = ContextLoopProjection.project(state, hash);
  assert.ok(JSON.stringify(proj2.messages).startsWith(before.slice(0, before.length - 1)));
  assert.equal(proj2.messages[2].kind, 'host_context');
  assert.ok(proj2.messages[2].text.includes('snapshot v1'));
  assert.ok(proj2.messages[2].text.includes('取代此前所有runtime快照'));

  // reasoning item also survives the canonical request frame
  const frame = ContextProjection.buildRequestFrame(state, hash);
  assert.match(frame.bytes, /"reasoning":"I should look at the image first\."/);
  assert.match(frame.bytes, /"thinkingSignature":"tsig-1"/);
  assert.match(frame.bytes, /"isError":true/);
});

import { ContextSha256, Sha256HashProvider } from './gen-prod/ContextSha256.ts';

test('production SHA-256 provider matches node:crypto across empty/ascii/CJK/emoji/block boundaries/large input', () => {
  const provider = new Sha256HashProvider();
  const samples = [
    '', 'a', 'abc', '中文测试', 'emoji 😀🚀 mixed 123', 'x'.repeat(55), 'x'.repeat(56), 'x'.repeat(64),
    'y'.repeat(119), 'y'.repeat(120), '上下文工程'.repeat(5000),
  ];
  for (const s of samples) {
    const expected = createHash('sha256').update(s, 'utf8').digest('hex');
    assert.equal(provider.sha256Hex(s), expected);
    assert.equal(ContextSha256.hexOfUtf8(s), expected);
  }
  assert.equal(ContextSha256.hexOfUtf8('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
});

import { SummaryInputTrim } from './gen-prod/ContextSummary.ts';

test('summary overflow trim policy: system + protected context (pinned/summary/host aggregate) never dropped; oldest unprotected dropped first in chunks', () => {
  // indices: 0 system, 1 unprotected, 2 unprotected, 3 protected(pinned/summary), 4 unprotected, 5 unprotected, 6 unprotected
  const protectedFlags = [false, false, false, true, false, false, false];
  const systemFlags = [true, false, false, false, false, false, false];
  assert.deepEqual(SummaryInputTrim.selectDropIndices(protectedFlags, systemFlags, 0.2), [1]);
  assert.deepEqual(SummaryInputTrim.selectDropIndices(protectedFlags, systemFlags, 0.4), [1, 2]);
  // protected flags on system entries and already-protected entries are excluded
  const onlyProtected = [false, true, true];
  assert.deepEqual(SummaryInputTrim.selectDropIndices(onlyProtected, [true, false, false], 0.5), []);
  const allProtected = [false, true, true, true];
  assert.deepEqual(SummaryInputTrim.selectDropIndices(allProtected, [true, false, false, false], 0.5), []);
  // large fraction eventually drops all remaining unprotected messages but never protected/system
  assert.deepEqual(SummaryInputTrim.selectDropIndices(protectedFlags, systemFlags, 5), [1, 2, 4, 5, 6]);
});


test('production fork semantics: explicit pins survive, inherited input is sampled on child only, final output attachments allowed', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const inp = ContextDeliveryOps.acceptInput(state, 'client-fork', 'payload-fork');
  const u = ContextDeliveryOps.materializeInput(state, inp.inputId, 'fork question with pin');
  const pin = ContextStateOps.addPin(state, 'user_message', u.itemId, 'legacy:U1', 'HARD PIN survives fork');
  assert.ok(pin.pinId.length > 0);
  // establish a T1 request so fork's rewritten prefix is audited as explicit invalidation
  assert.ok(ContextProjection.buildRequestFrame(state, hash).bytes.length > 0);
  const fork = ContextFork.forkThread(state, 'T1', u.itemId, 'after_item', hash);
  assert.equal(fork.threadId, 'T2');
  const visT2 = ContextProjection.visibleItems(state, 'T2');
  const mem = visT2.find(it => it.kind === 'memory_context');
  assert.ok(mem, 'fork M_T2 memory context must carry active pins');
  assert.ok(mem.text.includes('HARD PIN survives fork'));
  const frame = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(frame.bytes.includes('HARD PIN survives fork'), 'pinned text must be visible in T2 frame');
  assert.equal(state.invalidations[state.invalidations.length - 1].reason, 'fork');
  assert.equal(ContextDeliveryOps.findDelivery(state, 'T2', u.itemId).state, 'pending');

  const kernel = new ContextKernel(state, hash);
  const prep = kernel.prepareTurn({});
  assert.equal(prep.ok, true, prep.code);
  const att = state.attempts.find(a => a.attemptId === prep.attemptId);
  assert.ok(att.coveredInputIds.includes(inp.inputId), 'forked child must cover inherited pending input');
  assert.ok(kernel.armAttempt(prep.attemptId, 0).ok);
  const resp = new CompleteResponse();
  resp.text = 'answer on T2'; resp.complete = true; resp.finishReason = 'stop'; resp.responseHash = 'fork-resp';
  const done = kernel.completeTurn(prep.attemptId, resp);
  assert.equal(done.ok, true, done.code);
  assert.equal(ContextDeliveryOps.findDelivery(state, 'T2', u.itemId).state, 'sampled');
  assert.equal(ContextDeliveryOps.findDelivery(state, 'T1', u.itemId).state, 'pending',
    'child sampling must not mutate archived parent delivery');

  // Tool-batch boundary: after_item rejects a non-final function_call_output (would split a batch),
  // but allows the final output together with its own attachment group.
  const s2 = ContextStateOps.newState(deepseekProfile(), hash);
  assert.ok(ContextStateOps.appendUserMessage(s2, 'run two tools').itemId.length > 0);
  const o1 = ContextStateOps.appendToolOutput(s2, 'tb:0', 'first output');
  const a1 = ContextStateOps.appendAttachment(s2, o1.itemId, 'tool_output', 0, 'a.png', 'image/png', 'image',
    'tool_image', hash.sha256Hex('a'), 4, 'files/a.png');
  const o2 = ContextStateOps.appendToolOutput(s2, 'tb:1', 'second output');
  const a2 = ContextStateOps.appendAttachment(s2, o2.itemId, 'tool_output', 0, 'b.png', 'image/png', 'image',
    'tool_image', hash.sha256Hex('b'), 4, 'files/b.png');
  assert.ok(a1.itemId.length > 0);
  assert.throws(() => ContextFork.forkThread(s2, 'T1', o1.itemId, 'after_item', hash), /INVALID_FORK_BOUNDARY/);
  assert.equal(s2.activeThreadId, 'T1', 'rejected fork must not mutate active thread');
  const f2 = ContextFork.forkThread(s2, 'T1', o2.itemId, 'after_item', hash);
  assert.equal(f2.threadId, 'T2');
  const v2 = ContextProjection.visibleItems(s2, 'T2');
  assert.ok(v2.some(it => it.itemId === o2.itemId));
  assert.ok(v2.some(it => it.itemId === a2.itemId), 'final output attachment group must be included in fork prefix');
});

test('production account scope: endpoint/profile keys isolate file_id reuse across accounts', () => {
  const pA = deepseekProfile(); pA.accountScope = 'account-a';
  const pA2 = deepseekProfile(); pA2.accountScope = 'account-a';
  const pB = deepseekProfile(); pB.accountScope = 'account-b';
  const epA = ContextProjection.endpointKey(pA, hash);
  assert.equal(epA, ContextProjection.endpointKey(pA2, hash));
  assert.notEqual(epA, ContextProjection.endpointKey(pB, hash));
  assert.notEqual(ContextProjection.profileHash(pA, hash), ContextProjection.profileHash(pB, hash));

  const state = ContextStateOps.newState(pA, hash);
  const u = ContextStateOps.appendUserMessage(state, 'show image');
  const sha = hash.sha256Hex('img-bytes');
  const att = ContextStateOps.appendAttachment(state, u.itemId, 'user_message', 0, 'a.png', 'image/png', 'image',
    'upload', sha, 9, 'files/a.png');
  ContextStateOps.registerAttachmentBinding(state, att.itemId, epA, 'file_id', 'file-account-a', '', sha, 't-bind');
  assert.ok(ContextProjection.findBinding(state, att.itemId, epA));
  assert.equal(ContextProjection.findBinding(state, att.itemId, ContextProjection.endpointKey(pB, hash)), null);
  const frameA = ContextProjection.buildRequestFrame(state, hash);
  assert.ok(frameA.bytes.includes('"file_id":"file-account-a"'));

  // Same attachment under a different account must not reuse account A's binding/file_id.
  const stateB = ContextStateOps.newState(pB, hash);
  const uB = ContextStateOps.appendUserMessage(stateB, 'show image');
  const attB = ContextStateOps.appendAttachment(stateB, uB.itemId, 'user_message', 0, 'a.png', 'image/png', 'image',
    'upload', sha, 9, 'files/a.png');
  ContextStateOps.registerAttachmentBinding(stateB, attB.itemId, epA, 'file_id', 'file-account-a', '', sha, 't-bind');
  const epB = ContextProjection.endpointKey(pB, hash);
  assert.equal(ContextProjection.findBinding(stateB, attB.itemId, epB), null);
  assert.throws(() => ContextProjection.buildRequestFrame(stateB, hash), /MISSING_ATTACHMENT_BINDING/);
});

test('tool outcome fast path: pending -> completed/sealed in one kernel call; strict record-before-begin remains rejected', () => {
  const state = ContextStateOps.newState(deepseekProfile(), hash);
  const inp = ContextDeliveryOps.acceptInput(state, 'client-fast-tool', 'payload-fast');
  const texts = {};
  texts[inp.inputId] = 'run tool fast';
  const kernel = new ContextKernel(state, hash);
  const prep = kernel.prepareTurn(texts);
  assert.equal(prep.ok, true, prep.code);
  assert.equal(kernel.armAttempt(prep.attemptId, 0).ok, true);
  const resp = new CompleteResponse();
  resp.text = '';
  resp.complete = true;
  resp.finishReason = 'tool_calls';
  resp.responseHash = 'fast-tool';
  const tc = new ToolCallRequest();
  tc.name = 'run_python';
  tc.argsJson = '{"code":"1"}';
  resp.toolCalls = [tc];
  const done = kernel.completeTurn(prep.attemptId, resp);
  assert.equal(done.ok, true, done.code);
  assert.equal(done.status, 'TOOL_CALLS_PENDING');
  const batch = state.toolBatches[0];
  const uid = batch.calls[0].callUid;
  // Existing strict API still rejects a result before beginTool.
  const strict = kernel.recordToolResult(done.batchId, uid, 'out', false);
  assert.equal(strict.ok, false);
  assert.equal(strict.code, 'CALL_NOT_EXECUTING');
  // Live fast path completes the pending call and seals the batch atomically.
  const fast = kernel.recordToolResult(done.batchId, uid, 'out', false, true);
  assert.equal(fast.ok, true, fast.code);
  assert.equal(fast.status, 'TOOL_BATCH_SEALED');
  assert.equal(state.toolBatches[0].calls[0].state, 'completed');
  assert.ok(state.items.some(it => it.kind === 'function_call_output' && it.callUid === uid && it.text === 'out'));
});

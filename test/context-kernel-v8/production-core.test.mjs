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

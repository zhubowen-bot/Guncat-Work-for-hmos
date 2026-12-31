import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import {
  ContextLegacyIngest, LegacyMessageView, LegacyBinarySink, StoredLegacyBinary,
} from './gen-prod/ContextLegacyIngest.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

function profile() {
  const p = new ContextProfile();
  p.provider = 'deepseek'; p.model = 'deepseek-v4'; p.protocol = 'openai-completions';
  p.baseUrl = 'https://api.deepseek.com'; p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = true; p.uploadAllImagesViaFilesApi = true;
  return p;
}

class MemorySink extends LegacyBinarySink {
  constructor() { super(); this.store = []; this.n = 0; }
  storeDataUrl(name, mime, dataUrl) {
    const out = new StoredLegacyBinary();
    out.contentHash = hash.sha256Hex(dataUrl);
    out.fileRef = 'legacy/' + (++this.n) + '-' + name;
    out.byteLength = dataUrl.length;
    this.store.push({ name, mime, dataUrl, ref: out.fileRef, sha: out.contentHash });
    return out;
  }
}

function legacyMessages() {
  const u1 = new LegacyMessageView();
  u1.id = 'm1'; u1.role = 'user'; u1.content = 'hello';
  const a1 = { name: 'a.png', parsedText: '', type: 'image', dataUrl: 'data:image/png;base64,AAAA', fileId: '', fileUploadTried: true };
  const f1 = { name: 'notes.txt', parsedText: 'secret notes', type: 'file', dataUrl: '', fileId: '', fileUploadTried: false };
  u1.attachments = [a1, f1];

  const u2 = new LegacyMessageView();
  u2.id = 'm2'; u2.role = 'user'; u2.content = 'old file_id image';
  u2.attachments = [{ name: 'b.png', parsedText: '', type: 'image', dataUrl: '', fileId: 'file-old-1', fileUploadTried: true }];

  const u3 = new LegacyMessageView();
  u3.id = 'm3'; u3.role = 'user'; u3.content = 'remote image';
  u3.attachments = [{ name: 'c.png', parsedText: '', type: 'image', dataUrl: 'https://example.com/c.png', fileId: '', fileUploadTried: false }];

  const asst = new LegacyMessageView();
  asst.id = 'm4'; asst.role = 'assistant'; asst.content = 'calling tools';
  asst.reasoning = 'reason R'; asst.thinkingSignature = 'sig-9'; asst.redactedThinking = 'red-9'; asst.reasoningItems = '[{"type":"reasoning"}]';
  asst.toolCalls = [
    { id: 'call_1', name: 'read_file', argsJson: '{"path":"a"}', result: 'file content', isError: false },
    { id: 'call_2', name: 'bash', argsJson: '{"cmd":"pwd"}', result: '', isError: false },
  ];

  const u4 = new LegacyMessageView();
  u4.id = 'm5'; u4.role = 'user'; u4.content = 'next step';
  return [u1, u2, u3, asst, u4];
}

test('production legacy ingest: one-time migration, idempotent re-run, bindings pinned, reasoning/tool results preserved, frame valid', () => {
  const state = ContextStateOps.newState(profile(), hash);
  const sink = new MemorySink();
  const msgs = legacyMessages();

  const res = ContextLegacyIngest.ingestConversation(state, msgs, hash, sink);
  assert.equal(res.ingestedMessages, 5);
  assert.equal(res.userItems, 4);
  assert.equal(res.assistantItems, 1);
  assert.equal(res.imageAttachments, 3);
  assert.equal(res.fileAttachments, 1);
  assert.equal(res.bindingsRegistered, 3);
  assert.equal(res.toolCalls, 2);
  assert.equal(res.toolOutputs, 2);
  assert.equal(res.interruptedToolCalls, 1);
  assert.equal(sink.store.length, 1);
  // no base64 data URL in kernel items / attachments
  assert.equal(state.items.some(it => it.text.includes('base64,AAAA')), false);
  assert.equal(state.attachments.some(a => a.fileRef.includes('base64,')), false);

  // bindings are immutable and typed per legacy evidence
  const bindings = state.bindings;
  assert.equal(bindings.length, 3);
  assert.deepEqual(bindings.map(b => b.mode).sort(), ['base64_fallback', 'file_id', 'url']);
  const base = bindings.find(b => b.mode === 'base64_fallback');
  assert.equal(base.immutable, true);
  assert.equal(base.fileId, '');
  assert.ok(base.contentHash.length === 64);

  // re-run is idempotent
  const digest1 = ContextDigest.stateDigest(state, hash);
  const again = ContextLegacyIngest.ingestConversation(state, msgs, hash, sink);
  assert.equal(again.ingestedMessages, 0);
  assert.equal(again.skippedMessages, 5);
  assert.equal(ContextDigest.stateDigest(state, hash), digest1);

  // JSON state roundtrip (as persisted by SQL/actor) keeps idempotency and projection bytes
  const reopened = JSON.parse(JSON.stringify(state));
  const third = ContextLegacyIngest.ingestConversation(reopened, msgs, hash, sink);
  assert.equal(third.ingestedMessages, 0);
  assert.equal(ContextDigest.stateDigest(reopened, hash), digest1);

  // protocol-neutral projection preserves reasoning, tool ids/results/interruption, attachment modes
  const proj = ContextLoopProjection.project(state, hash);
  assert.equal(proj.messages.length, 5);
  assert.equal(proj.messages[0].kind, 'user_message');
  assert.equal(proj.messages[0].attachments.length, 1); // non-image file attachment not projected as media
  assert.equal(proj.messages[0].attachments[0].mode, 'base64_fallback');
  assert.equal(proj.messages[1].attachments[0].mode, 'file_id');
  assert.equal(proj.messages[1].attachments[0].fileId, 'file-old-1');
  assert.equal(proj.messages[2].attachments[0].mode, 'url');
  assert.equal(proj.messages[2].attachments[0].url, 'https://example.com/c.png');
  const am = proj.messages[3];
  assert.equal(am.reasoning, 'reason R');
  assert.equal(am.thinkingSignature, 'sig-9');
  assert.equal(am.redactedThinking, 'red-9');
  assert.equal(am.reasoningItems, '[{"type":"reasoning"}]');
  assert.equal(am.toolCalls.length, 2);
  assert.equal(am.toolCalls[0].callUid, 'call_1');
  assert.equal(am.toolCalls[0].outputText, 'file content');
  assert.equal(am.toolCalls[0].isError, false);
  assert.equal(am.toolCalls[1].callUid, 'call_2');
  assert.equal(am.toolCalls[1].outputText, '(执行被中断, 无结果)');
  assert.equal(am.toolCalls[1].isError, true);
  assert.equal(proj.messages[4].text, 'next step');

  // canonical frame validates all bindings and carries no base64 bytes
  const frame = ContextProjection.buildRequestFrame(state, hash);
  assert.match(frame.bytes, /"file_id":"file-old-1"/);
  assert.match(frame.bytes, /"url":"https:\/\/example\.com\/c\.png"/);
  assert.match(frame.bytes, /"type":"image_base64_fallback"/);
  assert.equal(frame.bytes.includes('AAAA'), false);
  // repeat frame identical (deterministic migration)
  const frame2 = ContextProjection.buildRequestFrame(state, hash);
  assert.equal(frame2.bytes, frame.bytes);
});

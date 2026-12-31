import test from 'node:test';
import assert from 'node:assert/strict';
import {
  newState, appendUserMessage, appendAssistantTurn, appendToolBatch, sealToolBatch,
  buildRequest, assertPrefixStable, cloneState, FileApiStub, visibleItems, sha256Hex,
} from './model.mjs';

function img(n) { return { bytes: 'PNGDATA' + n + 'x'.repeat(16), mime: 'image/png', name: 'photo' + n + '.png', source: 'upload' }; }

test('Files API: uploads once before first request, reuses persisted file_id across turns/tool loop/restart; no base64', () => {
  const state = newState({ provider: 'deepseek', protocol: 'openai-completions', baseUrl: 'https://api.deepseek.com', endpointClass: 'deepseek-official' });
  const stub = new FileApiStub();
  const atts = [];
  for (let i = 0; i < 5; i++) atts.push(img(i));
  appendUserMessage(state, 'look at these five images', atts);

  const r1 = buildRequest(state, stub);
  assert.equal(stub.uploadCalls, 5, 'one upload per attachment before first request');
  assert.equal(stub.encodeCalls, 0, 'Files API path must not base64-encode');
  for (let i = 0; i < 5; i++) assert.match(r1.bytes, new RegExp('file-' + state.attachments[visibleItems(state)[1 + i].attachmentId].sha256.slice(0, 12)));

  appendAssistantTurn(state, { text: 'I see the images', toolCalls: [] });
  const batch = appendToolBatch(state, [{ name: 'write_file', argsJson: '{"path":"notes.md"}' }]);
  sealToolBatch(state, batch, [{ callIndex: 0, result: 'written' }]);
  const r2 = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2.bytes);
  assert.equal(stub.uploadCalls, 5, 'no re-upload on later turn/tool loop');
  assert.equal(stub.encodeCalls, 0);
  // All five images still present (no recent-3 dropping / marker replacement).
  assert.equal((r2.bytes.match(/file-/g) || []).length >= 5, true);

  // Restart: persisted file_ids reused; still no upload/encode.
  const persisted = cloneState(state);
  delete persisted.lastRequest;
  const stub2 = new FileApiStub();
  const reopened = buildRequest(persisted, stub2);
  assert.equal(reopened.bytes, r2.bytes);
  assert.equal(stub2.uploadCalls, 0);
  assert.equal(stub2.encodeCalls, 0);

  // Sixth image appended later: only new upload, old prefix untouched.
  appendUserMessage(state, 'one more', [img(5)]);
  const r3 = buildRequest(state, stub);
  assertPrefixStable(r2.bytes, r3.bytes);
  assert.equal(stub.uploadCalls, 6);
  assert.equal(stub.encodeCalls, 0);
  assert.equal((r3.bytes.match(/file-/g) || []).length >= 6, true);
});

test('Files API fallback: upload failure fixes base64_fallback mode forever and bytes stay identical', () => {
  const state = newState({ supportsFilesApi: false });
  const stub = new FileApiStub();
  appendUserMessage(state, 'image on legacy endpoint', [img(1)]);
  const r1 = buildRequest(state, stub);
  assert.equal(stub.uploadCalls, 0);
  assert.equal(stub.encodeCalls, 1);
  assert.match(r1.bytes, /"type":"image_base64"/);
  const bindingKey = Object.keys(state.bindings)[0];
  assert.equal(state.bindings[bindingKey].mode, 'base64_fallback');

  appendAssistantTurn(state, { text: 'ok' });
  const r2 = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2.bytes);
  assert.equal(stub.uploadCalls, 0);

  // Even if the provider later gains Files API support within the same endpoint key,
  // the already-used binding must not flip (that would change the prefix/bytes).
  state.profile.supportsFilesApi = true;
  const r3 = buildRequest(state, stub);
  assertPrefixStable(r2.bytes, r3.bytes);
  assert.equal(stub.uploadCalls, 0);
  assert.equal(state.bindings[bindingKey].mode, 'base64_fallback');
});

test('Files API: public URL binds to url mode, no upload/base64; tool images reuse Files API and stay after outputs', () => {
  const state = newState();
  const stub = new FileApiStub();
  appendUserMessage(state, 'fetch this image', [{ bytes: 'https://example.com/image.png', mime: 'image/png', name: 'remote.png', source: 'upload' }]);
  const r1 = buildRequest(state, stub);
  assert.equal(stub.uploadCalls, 0);
  assert.equal(stub.encodeCalls, 0);
  assert.match(r1.bytes, /"type":"image_url","url":"https:\/\/example.com\/image.png"/);

  appendAssistantTurn(state, { text: 'viewing image tool', toolCalls: [] });
  const batch = appendToolBatch(state, [{ name: 'view_image', argsJson: '{"path":"a.png"}' }]);
  sealToolBatch(state, batch, [{ callIndex: 0, result: 'image read', attachments: [{ bytes: 'TOOLPNGDATA', mime: 'image/png', name: 'a.png' }] }]);
  const r2 = buildRequest(state, stub);
  assertPrefixStable(r1.bytes, r2.bytes);
  assert.equal(stub.uploadCalls, 1, 'tool image uploaded once');
  assert.equal(stub.encodeCalls, 0);
  const frames = r2.bytes.split('\n').slice(1).map(line => JSON.parse(line));
  const fcIndex = frames.findIndex(b => b.role === 'function_call');
  const outIndex = frames.findIndex(b => b.role === 'function_call_output');
  assert.ok(fcIndex >= 0 && outIndex > fcIndex, 'outputs follow calls');
  const outBlock = frames[outIndex];
  assert.ok(Array.isArray(outBlock.attachments) && outBlock.attachments.length === 1);
  assert.equal(outBlock.attachments[0].type, 'file');
  assert.match(outBlock.attachments[0].file_id, /^file-/);
  // There must be no standalone attachment frame between call and output.
  for (let k = fcIndex + 1; k < outIndex; k++) assert.notEqual(frames[k].role, 'attachment');

  const r2b = buildRequest(state, stub);
  assert.equal(r2b.hash, r2.hash);
  assert.equal(stub.uploadCalls, 1);
});

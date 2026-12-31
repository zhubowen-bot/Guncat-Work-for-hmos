import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView, LegacyBinarySink } from './gen-prod/ContextLegacyIngest.ts';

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
class MemorySink extends LegacyBinarySink {
  constructor() { super(); this.store = []; this.n = 0; }
  storeDataUrl(name, mime, dataUrl) {
    const out = { contentHash: hash.sha256Hex(dataUrl), fileRef: 'ctxattach/' + (++this.n) + '-' + name, byteLength: dataUrl.length };
    this.store.push(out);
    return out;
  }
}
function profile(provider, protocol, model, baseUrl, endpointClass) {
  const p = new ContextProfile();
  p.provider = provider; p.model = model; p.protocol = protocol;
  p.baseUrl = baseUrl; p.endpointClass = endpointClass;
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = endpointClass === 'deepseek-official';
  p.uploadAllImagesViaFilesApi = p.supportsFilesApi;
  p.anthropicCompatibleBase64Only = protocol === 'anthropic' && endpointClass !== 'anthropic-official';
  return p;
}
const P = (o) => JSON.parse(o.resultJson);
const DS = () => profile('deepseek', 'openai-completions', 'deepseek-v4', 'https://api.deepseek.com', 'deepseek-official');
const RESP = () => profile('openai-responses', 'responses', 'gpt-5', 'https://api.openai.com/v1', 'openai-official');
const ANTH = () => profile('anthropic-messages', 'anthropic', 'claude-sonnet-4', 'https://api.anthropic.com/v1', 'anthropic-official');

test('protocol/endpoint switch: endpoint change requires explicit new immutable binding per endpoint (missing binding fails loudly); model-only switch reuses binding; profile_change invalidation recorded; frame headers/attachments follow protocol; pins preserved; reopen consistent', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, DS());
  assert.ok(svc.initSession('init-ps', DS()).ok);
  assert.ok(svc.pinItem('pin-ps', 'user_message', 'item-ps', 'PS-U1', 'PIN-PS: preserve image policy decision').ok);

  const u = new LegacyMessageView(); u.id = 'PS-U1'; u.role = 'user'; u.content = 'inspect the attached image';
  u.attachments = [{ name: 'shot.png', parsedText: '', type: 'image', dataUrl: 'data:image/png;base64,AAAA', fileId: 'file-ds-old', fileUploadTried: true }];
  const sink = new MemorySink();
  const ing = ContextLegacyIngest.ingestConversation(svc.getState(), [], hash, sink); // no-op to validate API
  assert.equal(ing.ingestedMessages, 0);
  // use service transactional ingest with binary sink so legacy file_id keeps binary for future rebind
  const ingOut = actor.submit('ing-ps', 'ingest_legacy', (st) => {
    const r = ContextLegacyIngest.ingestConversation(st, [u], hash, sink);
    return '{"ok":true,"ingestedMessages":' + r.ingestedMessages + '}';
  });
  assert.ok(ingOut.ok, ingOut.message);
  assert.equal(JSON.parse(ingOut.resultJson).ingestedMessages, 1);
  assert.equal(sink.store.length, 1, 'legacy file_id with dataUrl must persist binary for future endpoint rebind');
  const attItem = svc.getState().items.find(it => it.kind === 'attachment');
  assert.ok(attItem);
  const attRec = svc.getState().attachments[0];
  assert.ok(attRec.fileRef.length > 0);

  // establish first request frame on deepseek endpoint
  let prep = svc.prepareTurn('prep-ds', {}); assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  let plan = P(prep); assert.equal(plan.ok, true);
  const frameDs = svc.requestFrameJson();
  assert.match(frameDs, /"protocol":"openai-completions"/);
  assert.match(frameDs, /"file_id":"file-ds-old"/);
  assert.equal(svc.armAttempt('arm-ds', plan.attemptId, 0).ok, true);
  let done = svc.completeTurn('done-ds', plan.attemptId, {
    text: 'looks good', complete: true, finishReason: 'stop', toolCalls: [], promptTokens: 200, completionTokens: 10,
    responseHash: hash.sha256Hex('ds-turn'),
  });
  assert.ok(done.ok); assert.equal(P(done).status, 'RUN_COMPLETED');

  // model-only switch on same endpoint: binding reused, explicit profile_change invalidation recorded, no rebind needed
  const dsNewModel = DS(); dsNewModel.model = 'deepseek-v5';
  const upModel = svc.updateProfile('prof-model', dsNewModel);
  assert.ok(upModel.ok); assert.equal(P(upModel).changed, true);
  const bindingsBefore = svc.getState().bindings.length;
  prep = svc.prepareTurn('prep-ds2', {}); assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  assert.equal(svc.getState().bindings.length, bindingsBefore);
  const frameDs2 = svc.requestFrameJson();
  assert.match(frameDs2, /"model":"deepseek-v5"/);
  assert.ok(svc.getState().invalidations.some(i => i.reason === 'profile_change'));
  plan = P(prep); assert.ok(svc.armAttempt('arm-ds2', plan.attemptId, 0).ok);
  done = svc.completeTurn('done-ds2', plan.attemptId, {
    text: 'ack', complete: true, finishReason: 'stop', toolCalls: [], promptTokens: 210, completionTokens: 5,
    responseHash: hash.sha256Hex('ds2'),
  });
  assert.ok(done.ok); assert.equal(P(done).status, 'RUN_COMPLETED');

  // protocol endpoint switch to OpenAI Responses: old binding does not cover new endpoint -> fails loudly
  const respProf = RESP();
  assert.ok(svc.updateProfile('prof-resp', respProf).ok);
  const invBefore = svc.getState().invalidations.length;
  const digestBeforeFail = ContextDigest.stateDigest(svc.getState(), hash);
  const prepFail = svc.prepareTurn('prep-resp-fail', {});
  assert.equal(prepFail.ok, true);
  const prepFailObj = P(prepFail);
  assert.equal(prepFailObj.ok, false, 'missing attachment binding for new endpoint must fail loudly');
  assert.match(prepFailObj.code, /MISSING_ATTACHMENT_BINDING/);
  assert.equal(svc.getState().invalidations.length, invBefore, 'failed plan must not commit invalidation');
  assert.equal(ContextDigest.stateDigest(svc.getState(), hash), digestBeforeFail, 'failed plan must not mutate state');
  assert.equal(svc.getState().pendingInvalidationReason, 'profile_change');
  // bind for new endpoint (host would upload/fallback; kernel registers immutable new binding)
  const bindResp = svc.bindAttachmentForCurrentEndpoint('bind-resp', attItem.itemId, 'base64_fallback', '', '', attRec.sha256);
  assert.ok(bindResp.ok, bindResp.message);
  assert.equal(svc.getState().bindings.length, bindingsBefore + 1);
  assert.equal(svc.getState().bindings.filter(b => b.attachmentItemId === attItem.itemId).length, 2);
  prep = svc.prepareTurn('prep-resp', {}); assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  plan = P(prep); assert.equal(plan.ok, true);
  const frameResp = svc.requestFrameJson();
  assert.match(frameResp, /"protocol":"responses"/);
  assert.match(frameResp, /"model":"gpt-5"/);
  assert.match(frameResp, /"type":"image_base64_fallback"/);
  assert.equal(frameResp.includes('file_id":"file-ds-old"'), false);
  assert.ok(svc.getState().invalidations.some(i => i.reason === 'profile_change'));
  assert.ok(svc.armAttempt('arm-resp', plan.attemptId, 0).ok);
  // simulate protocol-required reasoning payload fields carried for Responses
  done = svc.completeTurn('done-resp', plan.attemptId, {
    text: 'responses answer', complete: true, finishReason: 'stop', toolCalls: [], reasoning: 'think-resp',
    reasoningItems: '[{"type":"reasoning","summary":[]}]', promptTokens: 120, completionTokens: 8,
    responseHash: hash.sha256Hex('resp-turn'),
  });
  assert.ok(done.ok); assert.equal(P(done).status, 'RUN_COMPLETED');

  // switch to Anthropic: again needs explicit binding per endpoint; base64 fallback under anthropic endpoint
  const anthProf = ANTH();
  assert.ok(svc.updateProfile('prof-anth', anthProf).ok);
  const prepFail2 = svc.prepareTurn('prep-anth-fail', {});
  assert.equal(prepFail2.ok, true);
  const prepFail2Obj = P(prepFail2);
  assert.equal(prepFail2Obj.ok, false);
  assert.match(prepFail2Obj.code, /MISSING_ATTACHMENT_BINDING/);
  const bindAnth = svc.bindAttachmentForCurrentEndpoint('bind-anth', attItem.itemId, 'base64_fallback', '', '', attRec.sha256);
  assert.ok(bindAnth.ok, bindAnth.message);
  assert.equal(svc.getState().bindings.filter(b => b.attachmentItemId === attItem.itemId).length, 3);
  prep = svc.prepareTurn('prep-anth', {}); assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  plan = P(prep);
  const frameAnth = svc.requestFrameJson();
  assert.match(frameAnth, /"protocol":"anthropic"/);
  assert.match(frameAnth, /"model":"claude-sonnet-4"/);
  assert.equal(frameAnth.includes('file_id":"file-ds-old"'), false);
  // release the anthropic plan before switching back
  const failAnth = svc.failAttempt('fail-anth-plan', plan.attemptId, 'switch-test');
  assert.ok(failAnth.ok); assert.equal(P(failAnth).ok, true);
  // all bindings remain immutable per endpoint; switching back to deepseek endpoint reuses original binding (no rebind)
  assert.ok(svc.updateProfile('prof-back-ds', DS()).ok);
  const prepBack = svc.prepareTurn('prep-back-ds', {});
  assert.ok(prepBack.ok, prepBack.resultJson + ' ' + prepBack.message);
  const backPlan = P(prepBack);
  assert.equal(backPlan.ok, true, prepBack.resultJson);
  assert.equal(svc.getState().bindings.length, bindingsBefore + 2, 'switching back to known endpoint must not add a duplicate binding');
  const frameBack = svc.requestFrameJson();
  assert.match(frameBack, /"protocol":"openai-completions"/);
  assert.match(frameBack, /"file_id":"file-ds-old"/);
  // finish this plan then compact: explicit pin must be rendered by kernel into the checkpoint memory
  const failOut = svc.failAttempt('fail-back-plan', backPlan.attemptId, 'test-cleanup');
  assert.ok(failOut.ok);
  assert.equal(P(failOut).ok, true);
  const cr = svc.requestCompaction('creq-ps'); assert.ok(cr.ok);
  const ca = P(cr); assert.equal(ca.ok, true);
  assert.ok(P(svc.armAttempt('carm-ps', ca.attemptId, 0)).ok);
  const cpRes = svc.recordCompactionResult('cres-ps', ca.attemptId, {
    summaryText: 'protocol switch summary preserving goals and decisions', complete: true, finishReason: 'stop',
    estimatedOutputTokens: 12, maxOutputTokens: 32768, promptTokens: 80, completionTokens: 12, hasToolCalls: false,
    responseHash: hash.sha256Hex('ps-summary'),
  }, '', 'manual', 6);
  assert.ok(cpRes.ok, cpRes.resultJson); assert.equal(P(cpRes).status, 'INSTALLED');
  const prCompact = svc.prepareTurn('prep-ps-compact', {}); assert.ok(prCompact.ok, prCompact.resultJson + ' ' + prCompact.message);
  const frameCompact = svc.requestFrameJson();
  assert.match(frameCompact, /PIN-PS: preserve image policy decision/);
  assert.match(frameCompact, /protocol switch summary preserving goals and decisions/);
  assert.match(frameCompact, /"protocol":"openai-completions"/);

  // reopen consistency and digest
  const reopened = new ContextActor(driver, hash, 2);
  assert.equal(ContextDigest.stateDigest(reopened.state, hash), ContextDigest.stateDigest(svc.getState(), hash));
  assert.equal(ContextProjection.composeFrame(reopened.state, hash).bytes, frameCompact);
  assert.equal(reopened.state.bindings.length, svc.getState().bindings.length);
});

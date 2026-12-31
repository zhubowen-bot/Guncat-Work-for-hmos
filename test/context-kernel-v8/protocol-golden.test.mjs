import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextStateOps } from './gen-prod/ContextStateOps.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextState } from './gen-prod/ContextTypes.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView, LegacyBinarySink } from './gen-prod/ContextLegacyIngest.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { SqlDriver, ContextSqlStore } from './gen-prod/ContextSqlStore.ts';
import { DatabaseSync } from 'node:sqlite';

const root = fileURLToPath(new URL('../../entry/src/main/ets/', import.meta.url));
const bridgeSource = readFileSync(root + 'service/ContextLoopBridge.ts', 'utf8');
const loopSource = readFileSync(root + 'service/AgentLoopService.ts', 'utf8');
const chatServiceSource = readFileSync(root + 'service/ChatService.ts', 'utf8');
const thinkingSource = readFileSync(root + 'common/AnthropicThinking.ts', 'utf8');

function extractBalanced(source, startIdx) {
  const bodyStart = source.indexOf('{', startIdx);
  let depth = 1;
  let i = bodyStart + 1;
  while (depth > 0 && i < source.length) {
    if (source[i] === '{') depth++;
    else if (source[i] === '}') depth--;
    i++;
  }
  assert.equal(depth, 0, 'unbalanced source extraction at ' + startIdx);
  return source.slice(startIdx, i);
}
function extractMethod(source, signature) {
  const start = source.indexOf(signature);
  assert.notEqual(start, -1, 'missing method: ' + signature);
  return extractBalanced(source, start).replace('private static', 'static');
}
function extractFunction(source, signature) {
  const start = source.indexOf(signature);
  assert.notEqual(start, -1, 'missing function: ' + signature);
  return extractBalanced(source, start).replace(/^export /, '');
}

// ---- faithful LoopMessage / ToolCallRecord stubs (same public surface the bridge/builders consume) ----
class ToolCallRecordStub {
  constructor() { this.id = ''; this.name = ''; this.argsJson = ''; this.result = ''; this.isError = false; this.durationMs = -1; }
  static of(id, name, argsJson) { const r = new ToolCallRecordStub(); r.id = id; r.name = name; r.argsJson = argsJson; return r; }
}
class LoopMessageStub {
  constructor() {
    this.role = 'user'; this.content = ''; this.toolCalls = [];
    this.imageDataUrl = ''; this.imageFileId = ''; this.imageUrl = ''; this.imageBytes = null;
    this.imageMime = ''; this.imageName = ''; this.imageUploadTried = false; this.imageOrigin = null;
    this.reasoning = ''; this.thinkingSignature = ''; this.redactedThinking = ''; this.reasoningItems = '';
    this.reasoningFromHistory = false; this.sourceMessageId = ''; this.contextProtected = false;
  }
  static system(content) { const m = new LoopMessageStub(); m.role = 'system'; m.content = content; return m; }
  static user(content) { const m = new LoopMessageStub(); m.role = 'user'; m.content = content; return m; }
  static assistant(content, calls) { const m = new LoopMessageStub(); m.role = 'assistant'; m.content = content; m.toolCalls = calls; return m; }
  static userImage(content, imageDataUrl, imageFileId = '', imageUrl = '', imageBytes = null,
    imageMime = '', imageName = '', uploadTried = false, imageOrigin = null) {
    const m = new LoopMessageStub(); m.role = 'user'; m.content = content;
    m.imageDataUrl = imageDataUrl; m.imageFileId = imageFileId; m.imageUrl = imageUrl;
    m.imageBytes = imageBytes; m.imageMime = imageMime; m.imageName = imageName;
    m.imageUploadTried = uploadTried; m.imageOrigin = imageOrigin; return m;
  }
  hasImage() {
    return this.imageFileId !== '' || this.imageUrl !== '' || this.imageDataUrl !== '' || this.imageBytes !== null;
  }
}

// ---- compile the REAL ContextLoopBridge methods from production source ----
const bridgeMethods = [
  'private static attachmentToUserImage(att: ProjectedAttachment, caption: string,',
  'static toLoopMessages(proj: LoopProjectionResult, resolver: ContextBinaryResolver | null): LoopMessage[] {',
].map(sig => extractMethod(bridgeSource, sig)).join('\n');
const bridgeCode = stripTypeScriptTypes('class ContextLoopBridge {\n' + bridgeMethods + '\n}');
const ContextLoopBridgeReal = new Function('LoopMessage', 'ToolCallRecord', bridgeCode + '\nreturn ContextLoopBridge;')(LoopMessageStub, ToolCallRecordStub);

// ---- compile the REAL protocol body builders + helpers from production source ----
const responsesReasoningItemsReal = new Function(
  stripTypeScriptTypes(extractFunction(chatServiceSource, 'export function responsesReasoningItems(')) +
  '\nreturn responsesReasoningItems;')();

const builderMethods = [
  'private static buildCompletionsBody(config: ApiConfig, messages: LoopMessage[],',
  'private static buildResponsesBody(config: ApiConfig, messages: LoopMessage[],',
  'private static buildAnthropicBody(config: ApiConfig, messages: LoopMessage[],',
  'private static mergeExtraBody(body: Record<string, Object>, extraBody: string): void {',
  'private static anthropicThinkingBlocks(m: LoopMessage, thinkingEnabled: boolean,',
  'private static splitDataUrl(dataUrl: string): string[] {',
  'private static appendAnthropicText(msgs: Record<string, Object>[], role: string, content: string): void {',
  'private static appendAnthropicBlocks(msgs: Record<string, Object>[], role: string, blocks: Object[]): void {',
  'private static parseArgsObject(argsJson: string): Record<string, Object> {',
].map(sig => extractMethod(loopSource, sig)).join('\n');
const AnthropicThinkingModule = new Function(
  stripTypeScriptTypes(thinkingSource.replace(/export\s+/g, '')) +
  '\nreturn { AnthropicThinking, ThinkingBlockInput, ThinkingBlockPolicy };')();
const AgentLoopServiceReal = new Function('ToolDefAdapter', 'Constants', 'LLMProtocol', 'responsesReasoningItems',
  'AnthropicThinking', 'ThinkingBlockInput', 'ThinkingBlockPolicy',
  stripTypeScriptTypes('class AgentLoopService {\n' + builderMethods + '\n}') + '\nreturn AgentLoopService;')(
  {
    completionsTools: (tools) => tools.map(t => ({ type: 'function', function: { name: t.name, description: t.description, parameters: t.parameters } })),
    responsesTools: (tools) => tools.map(t => ({ type: 'function', name: t.name, description: t.description, parameters: t.parameters })),
    anthropicTools: (tools) => tools.map(t => ({ name: t.name, description: t.description, input_schema: t.parameters })),
  },
  { DEFAULT_JSON_OUTPUT_TOKENS: 4096, DEFAULT_MAX_OUTPUT_TOKENS: 128000 },
  {
    isOfficialOpenAI: (baseUrl) => baseUrl.indexOf('api.openai.com') >= 0,
    isOfficialAnthropic: (baseUrl) => baseUrl.indexOf('api.anthropic.com') >= 0,
  },
  responsesReasoningItemsReal,
  AnthropicThinkingModule.AnthropicThinking, AnthropicThinkingModule.ThinkingBlockInput,
  AnthropicThinkingModule.ThinkingBlockPolicy);

const chatThinkingBlocksReal = new Function('AnthropicThinking', 'ThinkingBlockInput', 'ThinkingBlockPolicy',
  stripTypeScriptTypes(extractFunction(chatServiceSource, 'function chatThinkingBlocks(')) +
  '\nreturn chatThinkingBlocks;')(AnthropicThinkingModule.AnthropicThinking,
  AnthropicThinkingModule.ThinkingBlockInput, AnthropicThinkingModule.ThinkingBlockPolicy);

class NodeHashProvider extends HashProvider { sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); } }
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
  constructor() { super(); this.n = 0; }
  storeDataUrl(name, mime, dataUrl) { return { contentHash: hash.sha256Hex(dataUrl), fileRef: 'gold/' + (++this.n) + '-' + name, byteLength: dataUrl.length }; }
}
function mkProfile(baseUrl, protocol) {
  const p = new ContextProfile();
  p.provider = protocol === 'responses' ? 'openai-responses' : (protocol === 'anthropic' ? 'anthropic-messages' : 'deepseek');
  p.model = protocol === 'responses' ? 'gpt-5-gold' : (protocol === 'anthropic' ? 'claude-gold' : 'deepseek-gold');
  p.protocol = protocol; p.baseUrl = baseUrl;
  p.endpointClass = protocol === 'responses' ? 'openai-official' : (protocol === 'anthropic' ? 'anthropic-official' : 'deepseek-official');
  p.systemPrompt = 'GOLD SYSTEM PROMPT'; p.fixedUiPrompt = ''; p.toolRegistryHash = 'tools-gold';
  p.supportsFilesApi = protocol === 'openai-completions'; p.uploadAllImagesViaFilesApi = p.supportsFilesApi;
  return p;
}
const P = (o) => JSON.parse(o.resultJson);
const resolveBinary = (itemId, sha, fileRef) => fileRef === 'gold/tool-output-ref' ? 'data:image/png;base64,R09MRFRPT0w=' : '';

test('protocol golden: REAL ContextLoopBridge + REAL protocol body builders produce structured, paired, reasoning-preserving multimodal payloads with append-only prefix stability across completions/responses/anthropic', () => {
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const prof = mkProfile('https://api.deepseek.com', 'openai-completions');
  const svc = new ContextSessionService(actor, hash, prof);
  assert.ok(svc.initSession('init-gold', prof).ok);
  const sink = new MemorySink();
  const u1 = new LegacyMessageView(); u1.id = 'G-U1'; u1.role = 'user'; u1.content = 'please inspect images';
  u1.attachments = [
    { name: 'a.png', parsedText: '', type: 'image', dataUrl: 'data:image/png;base64,R09MRA==', fileId: 'file-gold-1', fileUploadTried: true },
    { name: 'b.png', parsedText: '', type: 'image', dataUrl: 'https://cdn.example/gold/b.png', fileId: '', fileUploadTried: false },
  ];
  const u2 = new LegacyMessageView(); u2.id = 'G-U2'; u2.role = 'user'; u2.content = 'follow up text only';
  const ing = actor.submit('ing-gold', 'ingest_legacy', (st) => {
    const r = ContextLegacyIngest.ingestConversation(st, [u1, u2], hash, sink);
    return '{"ok":true,"ingestedMessages":' + r.ingestedMessages + '}';
  });
  assert.ok(ing.ok && P(ing).ok);
  assert.ok(P(svc.pinItem('pin-gold', 'user_message', 'item-gold', 'G-U1', 'GOLD-PIN hard requirement')).ok);
  let prep = svc.prepareTurn('prep-gold-1', {}); const plan1 = P(prep); assert.ok(prep.ok && plan1.ok);
  assert.ok(P(svc.armAttempt('arm-gold-1', plan1.attemptId, 0)).ok);
  const done = svc.completeTurn('done-gold-1', plan1.attemptId, {
    text: '', complete: true, finishReason: 'tool_calls',
    reasoning: 'GOLD reasoning text', thinkingSignature: 'GOLD-sig', redactedThinking: '',
    reasoningItems: '[{"type":"reasoning","id":"rs_gold","encrypted_content":"enc_gold"}]',
    toolCalls: [{ name: 'view_image', argsJson: '{"path":"out.png"}' }],
    promptTokens: 321, completionTokens: 21, responseHash: hash.sha256Hex('gold-resp'), legacyRef: 'legacy:GoldLive',
  });
  assert.ok(done.ok); const d = P(done); assert.equal(d.status, 'TOOL_CALLS_PENDING');
  assert.ok(P(svc.beginToolExecution('tb-gold', d.batchId, d.callUids[0])).ok);
  assert.ok(P(svc.recordToolResult('tr-gold', d.batchId, d.callUids[0], 'tool pixels loaded', false)).status, 'TOOL_BATCH_SEALED');
  const ti = svc.recordToolImage('ti-gold', d.callUids[0], 'tool-out.png', 'image/png', 'base64_fallback', '',
    '', hash.sha256Hex('TOOL-OUT'), 12, 'gold/tool-output-ref');
  assert.ok(ti.ok && P(ti).ok, ti.resultJson + ' ' + ti.message);
  svc.completeTurn('done-gold-run-end', (svc.prepareTurn('prep-gold-end', {}).ok ? P(svc.prepareTurn('prep-gold-end2', {})).attemptId : 'none'), { text: 'x', complete: true, finishReason: 'stop', toolCalls: [] });

  // host snapshot at history tail (protected context)
  assert.equal(P(svc.appendHostContext('host-gold', 'runtime', 'GOLD snapshot body')).appended, true);
  // simplify: complete active run isn't required for projection

  const projectAndBuild = (state) => {
    const proj = ContextLoopProjection.project(state, hash);
    const loopMsgs = ContextLoopBridgeReal.toLoopMessages(proj, resolveBinary);
    const configFor = (proto) => ({
      model: proto === 'responses' ? 'gpt-5-gold' : (proto === 'anthropic' ? 'claude-gold' : 'deepseek-gold'),
      baseUrl: proto === 'responses' ? 'https://api.openai.com/v1' : (proto === 'anthropic' ? 'https://api.anthropic.com/v1' : 'https://api.deepseek.com'),
      extraBody: '', temperature: null, topP: null, maxTokens: 777,
    });
    return {
      loopMsgs,
      completions: AgentLoopServiceReal.buildCompletionsBody(configFor('completions'), loopMsgs, [], true, 'high', false, false),
      responses: AgentLoopServiceReal.buildResponsesBody(configFor('responses'), loopMsgs, [], true, 'high', false, false),
      anthropic: AgentLoopServiceReal.buildAnthropicBody(configFor('anthropic'), loopMsgs, [], true, 'high', false),
    };
  };
  const state1 = svc.getState();
  const b1 = projectAndBuild(state1);

  // common bridge message shape checks
  assert.ok(b1.loopMsgs[0].role === 'system' && b1.loopMsgs[0].content === 'GOLD SYSTEM PROMPT');
  const userImgMsgs = b1.loopMsgs.filter(m => m.role === 'user' && m.hasImage());
  assert.equal(userImgMsgs.length, 3, 'two user images + one tool output image');
  assert.ok(userImgMsgs.some(m => m.imageFileId === 'file-gold-1'));
  assert.ok(userImgMsgs.some(m => m.imageUrl === 'https://cdn.example/gold/b.png'));
  assert.ok(userImgMsgs.some(m => m.imageDataUrl === 'data:image/png;base64,R09MRFRPT0w=' && m.imageUploadTried === true));
  assert.ok(userImgMsgs.every(m => m.imageBytes === null));
  const asst = b1.loopMsgs.find(m => m.role === 'assistant' && m.toolCalls.length === 1);
  assert.ok(asst);
  assert.equal(asst.reasoning, 'GOLD reasoning text');
  assert.equal(asst.thinkingSignature, 'GOLD-sig');
  assert.equal(asst.reasoningItems, '[{"type":"reasoning","id":"rs_gold","encrypted_content":"enc_gold"}]');
  assert.equal(asst.reasoningFromHistory, true);
  assert.equal(asst.toolCalls[0].name, 'view_image');
  assert.equal(asst.toolCalls[0].result, 'tool pixels loaded');
  const hostMsg = b1.loopMsgs.find(m => m.contextProtected === true);
  assert.ok(hostMsg && hostMsg.content.includes('GOLD snapshot body'));

  // --- OpenAI completions body ---
  const cm = b1.completions.messages;
  assert.deepEqual(cm[0], { role: 'system', content: 'GOLD SYSTEM PROMPT' });
  const cUserImg = cm.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(p => p.type === 'file'));
  assert.ok(cUserImg);
  assert.deepEqual(cUserImg.content.find(p => p.type === 'file'), { type: 'file', file_id: 'file-gold-1' });
  const cUserUrlMsg = cm.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(p => p.type === 'image_url' && p.image_url.url.startsWith('https://cdn.example')));
  assert.ok(cUserUrlMsg, 'remote URL image user message missing in completions');
  assert.deepEqual(cUserUrlMsg.content.find(p => p.type === 'image_url' && p.image_url.url.startsWith('https://cdn.example')), { type: 'image_url', image_url: { url: 'https://cdn.example/gold/b.png' } });
  const cAsst = cm.find(m => m.role === 'assistant' && m.tool_calls && m.tool_calls.length === 1);
  assert.ok(cAsst, 'completions assistant tool_calls missing');
  assert.equal(cAsst.reasoning_content, 'GOLD reasoning text');
  assert.equal(cAsst.tool_calls[0].id, d.callUids[0]);
  assert.equal(cAsst.tool_calls[0].function.name, 'view_image');
  assert.equal(cAsst.tool_calls[0].function.arguments, '{"path":"out.png"}');
  const cToolMsg = cm.find(m => m.role === 'tool');
  assert.equal(cToolMsg.tool_call_id, cAsst.tool_calls[0].id);
  assert.equal(cToolMsg.content, 'tool pixels loaded');
  const cToolImgMsg = cm.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(p => p.type === 'image_url' && p.image_url.url === 'data:image/png;base64,R09MRFRPT0w='));
  assert.ok(cToolImgMsg, 'tool image base64_fallback must project as inline image_url in completions');
  assert.equal(cToolMsg.tool_call_id, cAsst.tool_calls[0].id);
  assert.equal(b1.completions.thinking.type, 'enabled');
  assert.equal(b1.completions.reasoning_effort, 'high');

  // --- OpenAI responses body ---
  const resp = b1.responses;
  assert.equal(resp.instructions, 'GOLD SYSTEM PROMPT');
  assert.equal(resp.store, false);
  assert.deepEqual(resp.include, ['reasoning.encrypted_content']);
  assert.ok(Array.isArray(resp.input));
  const rUserImg = resp.input.find(it => it.role === 'user' && Array.isArray(it.content) && it.content.some(p => p.type === 'input_image' && p.file_id === 'file-gold-1'));
  assert.ok(rUserImg);
  assert.ok(resp.input.some(it => it.role === 'user' && it.content === 'please inspect images'), 'responses text user message missing');
  assert.ok(rUserImg.content.some(p => p.type === 'input_image' && p.file_id === 'file-gold-1'));
  const rUserUrl = resp.input.find(it => it.role === 'user' && Array.isArray(it.content) && it.content.some(p => p.type === 'input_image' && p.image_url === 'https://cdn.example/gold/b.png'));
  assert.ok(rUserUrl);
  // reasoning item must appear immediately before assistant/tool call items
  const reasoningIdx = resp.input.findIndex(it => it.type === 'reasoning' || it.id === 'rs_gold');
  assert.ok(reasoningIdx >= 0, 'reasoning item missing');
  assert.equal(resp.input[reasoningIdx].id, 'rs_gold');
  const fcIdx = resp.input.findIndex(it => it.type === 'function_call');
  const fcoIdx = resp.input.findIndex(it => it.type === 'function_call_output');
  assert.ok(reasoningIdx < fcIdx && fcIdx < fcoIdx);
  assert.equal(resp.input[fcIdx].call_id, d.callUids[0]);
  assert.equal(resp.input[fcoIdx].call_id, d.callUids[0]);
  assert.equal(resp.input[fcoIdx].output, 'tool pixels loaded');
  assert.ok(resp.input.some(it => it.role === 'user' && Array.isArray(it.content) && it.content.some(p => p.type === 'input_image' && p.image_url === 'data:image/png;base64,R09MRFRPT0w=')));
  assert.equal(resp.reasoning.effort, 'high');

  // --- Anthropic body ---
  const anth = b1.anthropic;
  assert.equal(anth.system, 'GOLD SYSTEM PROMPT');
  assert.equal(anth.max_tokens, 777);
  const aUserImg = anth.messages.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(b => b.type === 'image' && b.source.type === 'file'));
  assert.ok(aUserImg);
  assert.deepEqual(aUserImg.content.find(b => b.type === 'image' && b.source.type === 'file'), { type: 'image', source: { type: 'file', file_id: 'file-gold-1' } });
  assert.ok(anth.messages.some(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(b => b.type === 'image' && b.source.type === 'url' && b.source.url === 'https://cdn.example/gold/b.png')));
  const aAsst = anth.messages.find(m => m.role === 'assistant' && Array.isArray(m.content) && m.content.some(b => b.type === 'tool_use'));
  assert.ok(aAsst);
  assert.equal(aAsst.content[0].type, 'thinking');
  assert.equal(aAsst.content[0].thinking, 'GOLD reasoning text');
  assert.equal(aAsst.content[0].signature, 'GOLD-sig');
  const toolUse = aAsst.content.find(b => b.type === 'tool_use');
  assert.equal(toolUse.id, d.callUids[0]);
  assert.equal(toolUse.name, 'view_image');
  assert.deepEqual(toolUse.input, { path: 'out.png' });
  const aToolResultMsg = anth.messages.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(b => b.type === 'tool_result'));
  assert.ok(aToolResultMsg);
  assert.deepEqual(aToolResultMsg.content.find(b => b.type === 'tool_result'), { type: 'tool_result', tool_use_id: d.callUids[0], content: 'tool pixels loaded' });
  assert.ok(anth.messages.some(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(b => b.type === 'image' && b.source.type === 'base64' && b.source.media_type === 'image/png' && b.source.data === 'R09MRFRPT0w=')));
  assert.equal(anth.thinking.type, 'enabled');
  assert.equal(anth.output_config.effort, 'high');

  // --- append-only protocol-body prefix stability when new tail content is added ---
  const appended = ContextStateOps.appendUserMessage(svc.getState(), 'new tail message after snapshot');
  assert.ok(appended.itemId.length > 0);
  const b2 = projectAndBuild(svc.getState());
  assert.deepEqual(b2.completions.messages.slice(0, cm.length), cm, 'completions body prefix must be stable on append');
  assert.deepEqual(b2.responses.input.slice(0, resp.input.length), resp.input, 'responses input prefix must be stable on append');
  assert.equal(b2.completions.messages.length, cm.length + 1);
  assert.equal(b2.responses.input.length, resp.input.length + 1);
  // Anthropic builder merges adjacent same-role messages (documented protocol constraint). When the new
  // tail message is appendable as a separate message (previous role assistant) full array prefix holds;
  // when previous role is also user, the last merged message gains the tail block while all earlier
  // message objects stay byte-identical. This is recorded as a protocol-layer cache caveat.
  const prevAnthLast = anth.messages[anth.messages.length - 1];
  if (prevAnthLast.role === 'user') {
    assert.deepEqual(b2.anthropic.messages.slice(0, anth.messages.length - 1), anth.messages.slice(0, anth.messages.length - 1),
      'anthropic earlier messages must stay prefix-stable');
    const newLast = b2.anthropic.messages[b2.anthropic.messages.length - 1];
    assert.equal(newLast.role, 'user');
    // Token/block-level cache prefix is still preserved: the old last message's content is an exact
    // prefix of the merged content (string prefix or block-array prefix); only JSON closing bytes change.
    if (typeof prevAnthLast.content === 'string' && typeof newLast.content === 'string') {
      assert.ok(newLast.content.startsWith(prevAnthLast.content), 'merged anthropic text tail must keep old string as prefix');
    } else {
      assert.ok(Array.isArray(prevAnthLast.content) && Array.isArray(newLast.content));
      assert.deepEqual(newLast.content.slice(0, prevAnthLast.content.length), prevAnthLast.content,
        'merged anthropic block tail must keep old content blocks as exact prefix');
    }
    assert.ok(JSON.stringify(newLast.content).includes('new tail message after snapshot'),
      'merged anthropic user tail must contain appended text');
  } else {
    assert.deepEqual(b2.anthropic.messages.slice(0, anth.messages.length), anth.messages,
      'anthropic messages prefix must be stable when previous role is assistant');
    assert.equal(b2.anthropic.messages.length, anth.messages.length + 1);
  }
});

test('DeepSeek Anthropic-compatible thinking replay: tool_use turns with empty thinking get a synthetic thinking block; real reasoning is preserved; official Anthropic unchanged', () => {
  const p = new ContextProfile();
  p.provider = 'anthropic-messages';
  p.model = 'deepseek-flash';
  p.protocol = 'anthropic-messages';
  p.baseUrl = 'https://api.deepseek.com/anthropic';
  p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'PPT SYSTEM';
  p.fixedUiPrompt = '';
  p.toolRegistryHash = 'tools-ppt';
  const P2 = (o) => JSON.parse(o.resultJson);
  const config = (overrides = {}) => Object.assign({
    model: 'deepseek-flash', baseUrl: 'https://api.deepseek.com/anthropic',
    extraBody: '', temperature: null, topP: null, maxTokens: 777,
  }, overrides);
  const build = (state, cfg = config(), thinking = true) => {
    const proj = ContextLoopProjection.project(state, hash);
    const loopMsgs = ContextLoopBridgeReal.toLoopMessages(proj, resolveBinary);
    return AgentLoopServiceReal.buildAnthropicBody(cfg, loopMsgs, [], thinking, 'high', false);
  };

  // 1) DeepSeek tool_use turn with empty reasoning: the exact production 400 trigger.
  const s1 = ContextStateOps.newState(p, hash);
  ContextStateOps.appendUserMessage(s1, '做一份年度复盘 PPT');
  ContextStateOps.appendAssistantMessage(s1, '', '', '', '', '');
  ContextStateOps.appendToolCall(s1, 'tb:0', 'run_python', '{"code":"print(1)"}');
  ContextStateOps.appendToolOutput(s1, 'tb:0', 'python failed', true);
  const b1 = build(s1);
  const a1 = b1.messages.find(m => m.role === 'assistant');
  assert.ok(Array.isArray(a1.content), 'empty-thinking tool turn must still become an Anthropic blocks array');
  assert.equal(a1.content[0].type, 'thinking', 'DeepSeek requires thinking block before tool_use');
  assert.equal(a1.content[0].thinking, '');
  assert.ok(a1.content.some(b => b.type === 'tool_use'));
  const tr1 = b1.messages.find(m => m.role === 'user' && Array.isArray(m.content) && m.content.some(b => b.type === 'tool_result'));
  assert.ok(tr1, 'tool_result must follow the normalized assistant turn');

  // 2) Real thinking text from the kernel is replayed verbatim (not replaced by synthetic empty text).
  const s2 = ContextStateOps.newState(p, hash);
  ContextStateOps.appendUserMessage(s2, '继续');
  ContextStateOps.appendAssistantMessage(s2, '开始做 PPT', '先查技能再调用工具', 'ds-sig', '', '');
  ContextStateOps.appendToolCall(s2, 'tb:1', 'Skill', '{"name":"ppt"}');
  ContextStateOps.appendToolOutput(s2, 'tb:1', 'skill loaded', false);
  const b2 = build(s2);
  const a2 = b2.messages.find(m => m.role === 'assistant');
  assert.equal(a2.content[0].type, 'thinking');
  assert.equal(a2.content[0].thinking, '先查技能再调用工具');
  assert.equal(a2.content[0].signature, 'ds-sig');
  assert.ok(a2.content.some(b => b.type === 'text' && b.text === '开始做 PPT'));

  // 3) DeepSeek plain assistant text without thinking and without tool_use stays unchanged (no injection).
  const s3 = ContextStateOps.newState(p, hash);
  ContextStateOps.appendUserMessage(s3, '你好');
  ContextStateOps.appendAssistantMessage(s3, '直接回答', '', '', '', '');
  const b3 = build(s3);
  const a3 = b3.messages.find(m => m.role === 'assistant');
  assert.equal(a3.content, '直接回答');

  // 4) thinking off: no synthetic thinking block.
  const b4 = build(s1, config(), false);
  const a4 = b4.messages.find(m => m.role === 'assistant');
  assert.equal(a4.content[0].type, 'tool_use');

  // 5) Official Anthropic keeps legacy behavior (no synthetic unsigned/empty thinking injection).
  const official = build(s1, config({ baseUrl: 'https://api.anthropic.com/v1', model: 'claude-sonnet' }));
  const ao = official.messages.find(m => m.role === 'assistant');
  assert.equal(ao.content[0].type, 'tool_use');

  // 6) ChatService shares the same policy helper (no divergent chat-mode builder).
  assert.ok(chatServiceSource.includes('AnthropicThinking.blocks('));
  const chatBlocks = chatThinkingBlocksReal({
    reasoning: '', thinkingSignature: '', redactedThinking: '',
  }, true, true, true, 2);
  assert.equal(chatBlocks.length, 1);
  assert.equal(chatBlocks[0].type, 'thinking');
  assert.equal(chatBlocks[0].thinking, '');

  // 7) End-to-end through the real kernel/session/actor path: model returns tool_use with empty
  //    thinking text; the next request after tool execution must replay a thinking block.
  const driver = new NodeSqliteDriver();
  const actor = new ContextActor(driver, hash, 1);
  const svc = new ContextSessionService(actor, hash, p);
  assert.ok(svc.initSession('dp-init', p).ok);
  const user = new LegacyMessageView();
  user.id = 'DS-TURN-U1'; user.role = 'user'; user.content = '做一份年度复盘 PPT';
  assert.ok(svc.ingestConversation('dp-ing', [user], null).ok);
  const prep = svc.prepareTurn('dp-prep1', {});
  assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
  const plan = P2(prep);
  assert.equal(plan.status, 'TURN_PLAN');
  assert.equal(svc.armAttempt('dp-arm1', plan.attemptId, 0).ok, true);
  const done = svc.completeTurn('dp-done1', plan.attemptId, {
    text: '开始做 PPT', complete: true, finishReason: 'tool_calls',
    reasoning: '', thinkingSignature: '', redactedThinking: '', reasoningItems: '',
    toolCalls: [{ name: 'run_python', argsJson: '{"code":"print(1)"}' }],
    promptTokens: 100, completionTokens: 5, responseHash: hash.sha256Hex('ds-empty-thinking'),
  });
  assert.ok(done.ok, done.resultJson + ' ' + done.message);
  const batch = P2(done);
  assert.equal(batch.status, 'TOOL_CALLS_PENDING');
  // Live UI fast path: one transaction completes the pending tool call and seals the batch.
  assert.equal(P2(svc.recordToolOutcome('dp-tr1', batch.batchId, batch.callUids[0], 'failed', true)).status, 'TOOL_BATCH_SEALED');
  const prep2 = svc.prepareTurn('dp-prep2', {});
  assert.ok(prep2.ok, prep2.resultJson + ' ' + prep2.message);
  const bodyAfterTool = build(svc.getState());
  const asstAfterTool = bodyAfterTool.messages.find(m => m.role === 'assistant' && Array.isArray(m.content) && m.content.some(b => b.type === 'tool_use'));
  assert.ok(asstAfterTool, 'assistant tool_use turn must be present in next request');
  assert.equal(asstAfterTool.content[0].type, 'thinking');
  assert.equal(asstAfterTool.content[0].thinking, '');
  assert.ok(asstAfterTool.content.some(b => b.type === 'text' && b.text === '开始做 PPT'));
});

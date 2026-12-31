// v8 Context Kernel — independent executable VALIDATION MODEL (not production code).
// Purpose: exercise v8 invariants (cache prefix byte stability, Files API bindings,
// free-text summary gate, fixed 1M budget, recovery consistency) with deterministic,
// adversary-controllable software. It does NOT implement the production kernel or
// touch entry/src/main/ets. See README.md.

import { createHash } from 'node:crypto';

export const CONTEXT_BUDGET_TOKENS = 1_000_000;
export const AUTO_COMPACT_THRESHOLD_TOKENS = Math.floor(0.85 * CONTEXT_BUDGET_TOKENS);

export function canonicalJson(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map(canonicalJson).join(',') + ']';
  const keys = Object.keys(value).sort();
  return '{' + keys.map(k => JSON.stringify(k) + ':' + canonicalJson(value[k])).join(',') + '}';
}

export function sha256Hex(text) {
  // Node built-in in validation runtime; imported lazily so model functions stay pure-ish.
  return createHash('sha256').update(text, 'utf8').digest('hex');
}

export const SUMMARY_PREFIX = '[Guncat compaction summary v6]\n';

export function newState(profileOverrides = {}) {
  const profile = Object.assign({
    provider: 'deepseek', protocol: 'openai-completions', baseUrl: 'https://api.deepseek.com',
    endpointClass: 'deepseek-official', model: 'deepseek-v4',
    systemPrompt: 'STATIC SYSTEM PROMPT (immutable for cache)',
    fixedUiPrompt: 'STATIC UI/MODE PROMPT (immutable for cache)',
    toolRegistryHash: 'tools-v1',
  }, profileOverrides);
  const state = {
    schema: 'v8-validation-0',
    profile,
    nextSeq: 1,
    nextItemId: 1,
    items: [],              // {id, ownerThread, seq, kind, role, text?, parentId?, parentKind?, meta?, installArtifact}
    threads: { T1: { status: 'active', headSequence: 0, nextHistorySequence: 1, currentCheckpointId: null } },
    activeThread: 'T1',
    checkpoints: {},        // id -> {id, threadId, replacementIds, installedThroughSequence, summaryItemId}
    hostSnapshots: {},      // channel -> {seq, contentHash, text, itemId}
    attachments: {},        // attachmentId -> {bytes: string (utf8-safe digest surrogate), byteLength, sha256, mime, name, source, workspaceRelPath?}
    bindings: {},           // `${attachmentId}|${endpointKey}` -> {mode, fileId?, url?, contentHash}
    endpointKey: null,
    events: [],
    invalidations: [],
    lastRequest: null,      // {bytes, hash, profileHash, threadId}
    usage: [],
    ledger: {},             // txnId -> {committed, result}
    txnCounter: 0,
  };
  state.endpointKey = endpointKey(profile);
  return state;
}

export function endpointKey(profile) {
  return sha256Hex(canonicalJson({ provider: profile.provider, baseUrl: profile.baseUrl, protocol: profile.protocol, endpointClass: profile.endpointClass }));
}

export function cloneState(state) {
  return JSON.parse(JSON.stringify(state));
}

export function profileHash(profile) {
  return sha256Hex(canonicalJson(profile));
}

export function baseContext(profile) {
  return [
    { role: 'system', name: 'base_instructions', text: profile.systemPrompt },
    { role: 'system', name: 'fixed_ui_mode', text: profile.fixedUiPrompt },
    { role: 'tools', toolRegistryHash: profile.toolRegistryHash, text: 'TOOL_SCHEMAS:' + profile.toolRegistryHash },
  ];
}

function addItem(state, attrs) {
  const seq = state.nextSeq++;
  const id = 'it_' + (state.nextItemId++);
  const item = Object.assign({ id, ownerThread: state.activeThread, seq, installArtifact: false }, attrs);
  state.items.push(item);
  const t = state.threads[item.ownerThread];
  t.headSequence = Math.max(t.headSequence, seq);
  t.nextHistorySequence = Math.max(t.nextHistorySequence, seq + 1);
  return item;
}

export function appendUserMessage(state, text, attachments = []) {
  const u = addItem(state, { kind: 'user_message', role: 'user', text });
  u.attachmentIds = [];
  for (let i = 0; i < attachments.length; i++) {
    const a = attachments[i];
    const attId = 'att_' + (state.nextItemId++);
    state.attachments[attId] = {
      bytes: a.bytes, byteLength: a.byteLength || a.bytes.length,
      sha256: sha256Hex(a.bytes), mime: a.mime || 'image/png', name: a.name || ('image' + i + '.png'),
      source: a.source || 'upload', workspaceRelPath: a.workspaceRelPath || null,
    };
    const ai = addItem(state, {
      kind: 'attachment', role: 'attachment', parentItemId: u.id, parentKind: 'user_message',
      ordinal: i, attachmentId: attId,
    });
    u.attachmentIds.push(ai.id);
  }
  return u;
}

export function appendAssistantTurn(state, { text = '', toolCalls = [] } = {}) {
  const item = addItem(state, { kind: 'assistant_message', role: 'assistant', text, toolCalls });
  return item;
}

// Tool batch: call items appended at assistant output, results sealed later in order.
export function appendToolBatch(state, calls) {
  const batch = { batchId: 'tb_' + (state.nextItemId++), calls: [], outputs: [] };
  for (let i = 0; i < calls.length; i++) {
    const c = calls[i];
    const callItem = addItem(state, { kind: 'function_call', role: 'tool_call', name: c.name, argsJson: c.argsJson || '{}', callUid: batch.batchId + ':' + i });
    batch.calls.push(callItem);
  }
  return batch;
}

export function sealToolBatch(state, batch, outputs) {
  // outputs: [{callIndex, result, attachments?:[{bytes,mime,name}]}]
  const outByIndex = new Map(outputs.map(o => [o.callIndex, o]));
  for (let i = 0; i < batch.calls.length; i++) {
    const o = outByIndex.get(i) || { result: 'aborted', attachments: [] };
    const outItem = addItem(state, { kind: 'function_call_output', role: 'tool', callUid: batch.calls[i].callUid, text: o.result });
    outItem.attachmentIds = [];
    for (let k = 0; k < (o.attachments || []).length; k++) {
      const a = o.attachments[k];
      const attId = 'att_' + (state.nextItemId++);
      state.attachments[attId] = { bytes: a.bytes, byteLength: a.byteLength || a.bytes.length, sha256: sha256Hex(a.bytes), mime: a.mime || 'image/png', name: a.name || 'tool.png', source: 'tool_image', workspaceRelPath: a.workspaceRelPath || null };
      const ai = addItem(state, { kind: 'attachment', role: 'attachment', parentItemId: outItem.id, parentKind: 'tool_output', ordinal: k, attachmentId: attId });
      outItem.attachmentIds.push(ai.id);
    }
    batch.outputs.push(outItem);
  }
  batch.sealed = true;
  return batch.outputs;
}

const RUNTIME_PREFIX = '【运行时上下文】';
const PROJECT_PREFIX = '【项目指令】';

export function appendHostContextIfChanged(state, channel, text) {
  // Only append at safe boundary, only if content differs from last same-channel snapshot.
  const hash = sha256Hex(text);
  const last = state.hostSnapshots[channel];
  if (last && last.contentHash === hash) return { appended: false, item: null };
  const seq = (last ? last.seq : 0) + 1;
  const label = channel === 'project_instructions' ? PROJECT_PREFIX : RUNTIME_PREFIX;
  const item = addItem(state, {
    kind: 'host_context', role: 'context', channel, snapshotSeq: seq,
    contentHash: hash, text: label + text + '\n本消息为最新状态快照，取代此前所有' + channel + '快照。',
  });
  state.hostSnapshots[channel] = { seq, contentHash: hash, text, itemId: item.id };
  return { appended: true, item };
}

export function attachmentBindingFor(state, attId, fileApiStub, options = {}) {
  const att = state.attachments[attId];
  if (!att) throw new Error('unknown attachment ' + attId);
  const key = attId + '|' + state.endpointKey;
  if (state.bindings[key]) return state.bindings[key];

  const profile = state.profile;
  const supportsFiles = profile.supportsFilesApi !== false && !(profile.protocol === 'anthropic-messages' && profile.baseUrl !== 'https://api.deepseek.com');
  const isUrl = /^https?:\/\//i.test(att.bytes);
  let binding;
  if (isUrl) {
    binding = { mode: 'url', url: att.bytes, contentHash: att.sha256, immutable: true };
  } else if (supportsFiles && !options.failUpload && !att.forceFallback) {
    const fileId = fileApiStub.upload(att.name, att.mime, att.bytes, att.sha256);
    binding = { mode: 'file_id', fileId, contentHash: att.sha256, immutable: true };
  } else {
    binding = { mode: 'base64_fallback', contentHash: att.sha256, immutable: true };
  }
  state.bindings[key] = binding;
  return binding;
}

export class FileApiStub {
  constructor() {
    this.uploads = [];
    this.encodes = [];
    this.uploadCalls = 0;
    this.encodeCalls = 0;
  }
  upload(name, mime, bytes, sha256) {
    this.uploadCalls++;
    const fileId = 'file-' + sha256.slice(0, 12);
    this.uploads.push({ name, mime, sha256, fileId });
    return fileId;
  }
  base64For(att) {
    this.encodeCalls++;
    const b64 = Buffer.from(att.bytes, 'utf8').toString('base64');
    this.encodes.push({ sha256: att.sha256, b64 });
    return b64;
  }
}

// Visible history: checkpoint replacement vector (array order) + suffix seq > installedThrough not in vector.
export function visibleItems(state, threadId = state.activeThread) {
  const t = state.threads[threadId];
  const cp = t.currentCheckpointId ? state.checkpoints[t.currentCheckpointId] : null;
  if (!cp) {
    return state.items.filter(it => it.ownerThread === threadId && it.seq <= t.headSequence && !it.installArtifact)
      .sort((a, b) => a.seq - b.seq);
  }
  const byId = new Map(state.items.map(it => [it.id, it]));
  const seen = new Set();
  const out = [];
  for (const id of cp.replacementIds) {
    const it = byId.get(id);
    if (it && !seen.has(id)) { seen.add(id); out.push(it); }
  }
  const suffix = state.items.filter(it => it.ownerThread === threadId && it.seq > cp.installedThroughSequence && !seen.has(it.id) && !it.installArtifact)
    .sort((a, b) => a.seq - b.seq);
  return out.concat(suffix);
}

function projectAttachmentBlock(attItem, parentBlock, state, fileApiStub) {
  const att = state.attachments[attItem.attachmentId];
  const binding = attachmentBindingFor(state, attItem.attachmentId, fileApiStub);
  if (binding.mode === 'file_id') return { type: 'file', file_id: binding.fileId, name: att.name, mime: att.mime };
  if (binding.mode === 'url') return { type: 'image_url', url: binding.url };
  return { type: 'image_base64', data: fileApiStub.base64For(att), mime: att.mime };
}

export function projectHistory(state, fileApiStub) {
  const items = visibleItems(state);
  const blocks = [];
  const byParent = new Map();
  for (const it of items) {
    if (it.kind === 'attachment') {
      const key = it.parentItemId;
      if (!byParent.has(key)) byParent.set(key, []);
      byParent.get(key).push(it);
    }
  }
  let i = 0;
  while (i < items.length) {
    const it = items[i];
    if (it.kind === 'attachment') { i++; continue; }
    if (it.kind === 'user_message') {
      const atts = byParent.get(it.id) || [];
      if (atts.length === 0) {
        blocks.push({ role: 'user', content: [{ type: 'text', text: it.text }] });
      } else {
        const parts = [{ type: 'text', text: it.text }];
        for (const ai of atts) parts.push(projectAttachmentBlock(ai, null, state, fileApiStub));
        blocks.push({ role: 'user', content: parts });
      }
    } else if (it.kind === 'assistant_message') {
      blocks.push({ role: 'assistant', text: it.text, toolCalls: (it.toolCalls || []).map(tc => ({ name: tc.name, argsJson: tc.argsJson || '{}' })) });
    } else if (it.kind === 'function_call') {
      blocks.push({ role: 'function_call', callUid: it.callUid, name: it.name, argsJson: it.argsJson });
    } else if (it.kind === 'function_call_output') {
      const atts = byParent.get(it.id) || [];
      const block = { role: 'function_call_output', callUid: it.callUid, output: it.text };
      if (atts.length > 0) block.attachments = atts.map(ai => projectAttachmentBlock(ai, block, state, fileApiStub));
      blocks.push(block);
    } else if (it.kind === 'host_context') {
      blocks.push({ role: 'user', content: [{ type: 'text', text: it.text, hostContext: { channel: it.channel, seq: it.snapshotSeq } }] });
    } else if (it.kind === 'compaction_summary') {
      blocks.push({ role: 'user', content: [{ type: 'text', text: it.text, summary: true }] });
    } else if (it.kind === 'memory_context') {
      blocks.push({ role: 'user', content: [{ type: 'text', text: it.text, memory: true }] });
    } else {
      blocks.push({ role: it.role || 'context', kind: it.kind, text: it.text || '' });
    }
    i++;
  }
  return blocks;
}

export function buildRequest(state, fileApiStub, explicitInvalidation = null) {
  const blocks = baseContext(state.profile).concat(projectHistory(state, fileApiStub));
  // Prefix bytes = deterministic framed header + one canonical JSON frame per model-visible block.
  // This mirrors token/KV prefix semantics (provider prompt cache is over the token sequence,
  // not over the trailing closing brackets of an HTTP JSON body); appending a block appends bytes.
  const header = canonicalJson({ version: 'v8-request-1', model: state.profile.model, protocol: state.profile.protocol });
  const bytes = header + '\n' + blocks.map(canonicalJson).join('\n');
  const hash = sha256Hex(bytes);
  const prev = state.lastRequest;
  if (prev && prev.hash !== hash) {
    const appendOnly = bytes.startsWith(prev.bytes);
    if (!appendOnly) {
      if (!explicitInvalidation) {
        throw new Error('CACHE_PREFIX_BROKEN: request no longer extends previous request bytes');
      }
      state.invalidations.push({ reason: explicitInvalidation.reason, oldHash: prev.hash, newHash: hash, checkpointId: explicitInvalidation.checkpointId || null, seq: state.events.length + 1 });
      state.events.push({ type: 'cache_prefix_invalidated', reason: explicitInvalidation.reason, oldHash: prev.hash, newHash: hash });
    }
  }
  state.lastRequest = { bytes, hash, profileHash: profileHash(state.profile), threadId: state.activeThread };
  return { bytes, hash };
}

export function assertPrefixStable(prevBytes, nextBytes) {
  if (!nextBytes.startsWith(prevBytes)) throw new Error('prefix bytes changed: cache would miss');
}

// Free-text summary basic validation (Codex-style, no structure). Returns {ok, reason}.
export function validateFreeSummary({ text, complete, finishReason, toolCalls = [], estimatedOutputTokens, maxOutputTokens = 32768 }) {
  if (complete !== true) return { ok: false, reason: 'incomplete_response' };
  const fr = String(finishReason || '').toLowerCase();
  if (!(fr === 'stop' || fr === 'end_turn' || fr === 'completed')) return { ok: false, reason: 'invalid_finish' };
  if (toolCalls && toolCalls.length > 0) return { ok: false, reason: 'tool_calls_in_summary' };
  if (typeof text !== 'string' || text.trim() === '') return { ok: false, reason: 'empty_summary' };
  if (typeof estimatedOutputTokens === 'number' && estimatedOutputTokens > maxOutputTokens) return { ok: false, reason: 'too_long' };
  return { ok: true };
}

// Minimal compaction for validation: replaces visible history with M_new/H_new/S_new + raw tail;
// summary text stays FREE-FORM (no sections/markers/citations validated).
export function compactThread(state, summaryText, { keepTailCount = 0, pinnedText = '' } = {}) {
  const t = state.threads[state.activeThread];
  const visible = visibleItems(state);
  const cut = Math.max(0, visible.length - keepTailCount);
  const replaced = visible.slice(0, cut);
  const tail = visible.slice(cut);
  const summaryItem = addItem(state, {
    kind: 'compaction_summary', role: 'context', installArtifact: true,
    text: SUMMARY_PREFIX + summaryText,
  });
  const vectorIds = [];
  if (pinnedText !== '') {
    const m = addItem(state, { kind: 'memory_context', role: 'context', installArtifact: true, text: pinnedText });
    vectorIds.push(m.id);
  }
  // Latest host snapshots are re-rendered into an H_new aggregate at compaction boundary (prefix rewrite expected).
  const hostChannels = Object.keys(state.hostSnapshots).sort();
  if (hostChannels.length > 0) {
    const htext = hostChannels.map(ch => (ch === 'project_instructions' ? PROJECT_PREFIX : RUNTIME_PREFIX) + state.hostSnapshots[ch].text).join('\n');
    const h = addItem(state, { kind: 'host_context', role: 'context', installArtifact: true, channel: 'aggregate', text: htext + '\n本消息为最新状态快照，取代此前所有运行时上下文快照。' });
    vectorIds.push(h.id);
  }
  vectorIds.push(summaryItem.id);
  for (const it of tail) vectorIds.push(it.id);
  // Note: tail attachment items kept with parent; attachments all retained (no recent-N pruning).
  const cpId = 'cp_' + state.nextItemId++;
  const installedThrough = state.nextSeq - 1;
  state.checkpoints[cpId] = { id: cpId, threadId: state.activeThread, replacementIds: vectorIds, installedThroughSequence: installedThrough, summaryItemId: summaryItem.id };
  t.currentCheckpointId = cpId;
  t.headSequence = installedThrough;
  t.nextHistorySequence = state.nextSeq;
  return { checkpointId: cpId, replacedCount: replaced.length, keptTailCount: tail.length };
}

// Fixed 1M budget gate.
export function supportsModelWindow(contextWindowTokens) {
  return contextWindowTokens >= CONTEXT_BUDGET_TOKENS;
}
export function budgetDecision(estimatedTokens, contextWindowTokens = CONTEXT_BUDGET_TOKENS) {
  if (!supportsModelWindow(contextWindowTokens)) return { ok: false, code: 'UNSUPPORTED_SMALL_WINDOW_MODEL' };
  if (estimatedTokens > contextWindowTokens) return { ok: false, code: 'BLOCKED_CONTEXT_CAPACITY' };
  return { ok: true, needsCompact: estimatedTokens > AUTO_COMPACT_THRESHOLD_TOKENS };
}

// Transaction + commit-unknown/fault simulation for recovery/cache consistency checks.
export function beginTxn(state, txnId, command) {
  const snapshotBefore = cloneState(state);
  state.txnCounter++;
  try {
    const result = command.apply(state);
    // Simulate a failed commit AFTER partial writes were applied: rollback must restore the
    // pre-transaction snapshot (including txnCounter and any mutated collections).
    if (command.fault === 'before_commit') {
      for (const k of Object.keys(state)) delete state[k];
      Object.assign(state, snapshotBefore);
      return { committed: false, txnId };
    }
    state.ledger[txnId] = { committed: true, result };
    if (command.fault === 'commit_lost_response') {
      throw new Error('COMMIT_UNKNOWN');
    }
    return { committed: true, txnId, result };
  } catch (e) {
    if (e.message === 'COMMIT_UNKNOWN') throw e;
    return { committed: false, txnId };
  }
}

export function recoverFromCommitUnknown(state, txnId) {
  const entry = state.ledger[txnId];
  if (entry && entry.committed) return { committed: true, txnId, result: entry.result };
  return { committed: false, txnId };
}

export function stateFingerprint(state) {
  // Exclude lastRequest (cache view) from persistence digest except reconstruct check.
  const { lastRequest, ...persisted } = state;
  return sha256Hex(canonicalJson(persisted));
}

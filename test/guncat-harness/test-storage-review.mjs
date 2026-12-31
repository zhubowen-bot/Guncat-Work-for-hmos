// Execute the real refresh and cleanup methods with controlled platform stubs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';
import { Message } from './gen/Message.ts';
import { ToolCallRecord } from './gen/ToolCallRecord.ts';
import {
  ContextCheckpoint,
  ContextCheckpointLogic,
  ContextUsageAnchor,
  ConversationContextState
} from './gen/ContextCheckpoint.ts';
import {
  CompactionSummaryContract,
  CompactionMetricsLogic,
  ContextCompactionMetrics,
  CompactionSummaryResult,
  ToolPruneStats
} from './gen/ContextCompression.ts';
import { SlashCommandExecutionResult } from './gen/SlashCommand.ts';

const root = fileURLToPath(new URL('../../entry/src/main/ets/', import.meta.url));
function method(source, signature) {
  const start = source.indexOf(signature);
  assert.notEqual(start, -1, signature);
  const bodyStart = source.indexOf('{', start);
  let depth = 1;
  let i = bodyStart + 1;
  for (; depth > 0 && i < source.length; i++) {
    if (source[i] === '{') depth++;
    if (source[i] === '}') depth--;
  }
  assert.equal(depth, 0);
  return source.slice(start, i).replace('private async', 'async');
}
function compileClass(source, names, globals) {
  const methods = names.map((name) => method(source, name)).join('\n');
  const js = stripTypeScriptTypes('class Subject {\n' + methods + '\n}');
  return new Function(...Object.keys(globals), js + '\nreturn Subject;')(...Object.values(globals));
}
function deferred() {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
}

const pageSource = readFileSync(root + 'pages/StorageSpacePage.ets', 'utf8');
let summaryCalls = 0;
let detailCalls = 0;
const firstSummary = deferred();
const firstDetails = deferred();
const service = {
  scanSummary: async () => {
    summaryCalls++;
    return summaryCalls === 1 ? firstSummary.promise : { total: 300, app: 30 };
  },
  scanDetails: async () => {
    detailCalls++;
    return detailCalls === 1 ? firstDetails.promise : { workspace: 3, history: 4, runtime: 5 };
  }
};
const Page = compileClass(pageSource,
  ['private async refresh(', 'private async refreshAfterCleanup('], { StorageSpaceService: service });
const page = new Page();
Object.assign(page, { ctx: {}, busy: false, scanInProgress: false, refreshPending: false });
page.loadCleanupTargets = () => {};
const firstScan = page.refresh();
await page.refresh();
await page.refresh();
assert.equal(summaryCalls, 1, 'first scan must not overlap');
firstSummary.resolve({ total: 200, app: 20 });
await new Promise((resolve) => setImmediate(resolve));
assert.equal(page.snapshot.app, 20, 'summary must appear before details');
assert.equal(page.loading, false);
assert.equal(page.detailsLoading, true);
await page.refreshAfterCleanup();
firstDetails.resolve({ workspace: 1, history: 2, runtime: 3 });
await firstScan;
await new Promise((resolve) => setImmediate(resolve));
assert.equal(summaryCalls, 2, 'cleanup must queue exactly one rescan');
assert.equal(page.snapshot.workspace, 3);
assert.equal(page.scanInProgress, false);
page.busy = true;
await page.refresh();
assert.equal(summaryCalls, 2, 'manual refresh must not race with cleanup');
page.busy = false;
let failOnce = true;
const retryPage = new Page();
Object.assign(retryPage, { ctx: {}, busy: false, scanInProgress: false, refreshPending: false });
retryPage.loadCleanupTargets = () => {};
const originalSummary = service.scanSummary;
service.scanSummary = async () => {
  if (failOnce) { failOnce = false; throw new Error('unavailable'); }
  return { total: 100, app: 10 };
};
await retryPage.refresh();
assert.equal(retryPage.scanInProgress, false, 'failed scan releases the guard');
await retryPage.refresh();
assert.equal(retryPage.snapshot.total, 100, 'retry can succeed');
service.scanSummary = originalSummary;

const vmSource = readFileSync(root + 'viewmodel/ChatViewModel.ets', 'utf8');
const entries = new Map([['empty', true], ['full', true], ['stuck', true]]);
const markers = new Set(['empty', 'full', 'missing', 'denied', 'stuck']);
const noEntry = () => Object.assign(new Error('missing'), { code: 13900002 });
const io = { listFileSync: () => [], lstatSync: (path) => {
  const id = path.split('/').pop();
  if (id === 'denied') throw Object.assign(new Error('denied'), { code: 13900012 });
  if (!entries.has(id)) throw noEntry();
  return {};
} };
const work = {
  workspaceRoot: (_ctx, id) => '/work/' + id,
  deleteWorkspace: (_ctx, id) => { if (id !== 'stuck') entries.delete(id); }
};
let selected = ['empty', 'full', 'missing', 'denied'];
const retained = {
  list: () => selected.map((id) => ({ id })),
  forget: (_ctx, id) => markers.delete(id)
};
const Vm = compileClass(vmSource, ['async cleanStorageWorkspaces('], {
  fileIo: io, WorkFileService: work, RetainedWorkspaces: retained,
  StorageManager: { conversationsLoadOk: () => true }
});
const vm = new Vm();
Object.assign(vm, { context: {}, isStreaming: false, isParsing: false, conversations: [],
  refreshWorkspace: async () => {} });
await assert.rejects(vm.cleanStorageWorkspaces(), /workspace check failed/);
assert.equal(markers.has('denied'), true, 'retain marker on access error');
assert.equal(markers.has('empty'), false, 'remove marker after deleting empty directory');
assert.equal(markers.has('missing'), false, 'remove marker when directory is absent');
assert.equal(markers.has('full'), false, 'remove marker after deleting populated directory');
selected = ['stuck'];
await assert.rejects(vm.cleanStorageWorkspaces(), /workspace deletion failed/);
assert.equal(markers.has('stuck'), true, 'retain marker when deletion fails');
selected = [];
entries.set('live-empty', true);
vm.conversations = [{ id: 'live-empty' }];
assert.equal(await vm.cleanStorageWorkspaces(), 0);
assert.equal(entries.has('live-empty'), true, 'keep existing empty live workspace');

entries.set('picked', true);
entries.set('other', true);
markers.add('picked');
markers.add('other');
selected = ['picked', 'other'];
vm.conversations = [];
assert.equal(await vm.cleanStorageWorkspaces(['picked']), 1);
assert.equal(entries.has('picked'), false, 'delete explicitly selected workspace');
assert.equal(entries.has('other'), true, 'keep unselected workspace');
assert.equal(markers.has('picked'), false);
assert.equal(markers.has('other'), true);

let retainedIds = [];
let closedLogs = [];
const selectedVm = compileClass(vmSource, ['async cleanStorageConversations('], {
  StorageCleanupPolicy: { eligible: () => { throw new Error('selected cleanup must not use cutoff policy'); } },
  RetainedWorkspaces: { retain: (_ctx, conv) => { retainedIds.push(conv.id); return true; } },
  WorkFileService: { deleteWorkspace: () => {} },
  SessionLogService: { close: (_ctx, id) => { closedLogs.push(id); } },
  fileIo: { accessSync: () => false },
  StorageManager: { conversationsLoadOk: () => true }
});
const selectedState = new selectedVm();
Object.assign(selectedState, {
  context: {}, currentConversationId: 'current', runningConvId: 'running',
  conversations: [
    { id: 'current', title: '', messages: [] },
    { id: 'running', title: '', messages: [] },
    { id: 'picked', title: '', messages: [] },
    { id: 'other', title: '', messages: [] }
  ],
  persistConversations: async () => {}, flushConversations: async () => {}, notifyUIChange: () => {}
});
assert.equal(await selectedState.cleanStorageConversations(0, false, ['current', 'running', 'picked']), 1);
assert.deepEqual(selectedState.conversations.map((item) => item.id), ['current', 'running', 'other']);
assert.deepEqual(retainedIds, ['picked'], 'detached history keeps its workspace marker');
assert.deepEqual(closedLogs, ['picked']);

const storageSource = readFileSync(root + 'data/StorageManager.ts', 'utf8')
  .replaceAll('StorageManager', 'Subject');
const Storage = compileClass(storageSource, [
  'private static sanitizeConversations(',
  'private static sanitizeMessage('
], {});
const persistedContext = {
  checkpoint: {
    version: 1,
    id: 'cp-1',
    trigger: 'manual',
    summary: '状态摘要',
    coveredThroughMessageId: 'm2',
    coveredMessageCount: 2,
    prefixFingerprint: 'deadbeef',
    retained: [{ messageId: 'm1', content: '保留要求', originalChars: 4, truncated: false }],
    createdAt: 10,
    beforeChars: 200,
    afterChars: 40,
    model: 'deepseek-chat',
    provider: 'deepseek'
  },
  usage: {
    provider: 'deepseek',
    model: 'deepseek-chat',
    protocol: 'openai-completions',
    promptTokens: 100,
    promptChars: 400,
    updatedAt: 11
  }
};
const sanitizedStorage = Storage.sanitizeConversations([{
  id: 'conv-context',
  agentId: 'agent',
  title: '上下文',
  createdAt: 7,
  mode: 'work',
  context: persistedContext,
  messages: [{
    id: 'm1',
    role: 'user',
    content: '图片说明',
    attachments: [{
      name: 'photo.png',
      parsedText: '解析文本',
      type: 'image',
      thumbnail: 'heavy-thumbnail',
      dataUrl: 'heavy-data-url',
      fileId: 'file-1',
      fileUploadTried: true
    }],
    timestamp: 8
  }]
}]);
assert.deepEqual(sanitizedStorage[0].context, persistedContext,
  'attachment slimming must retain checkpoint and usage anchor');
assert.equal(sanitizedStorage[0].messages[0].attachments[0].dataUrl, '',
  'heavy inline media is still removed');
assert.equal(sanitizedStorage[0].messages[0].attachments[0].thumbnail, '',
  'heavy thumbnail is still removed');
assert.equal(sanitizedStorage[0].messages[0].attachments[0].fileId, 'file-1',
  'remote file reference survives slimming');
const oldSanitized = Storage.sanitizeConversations([{
  id: 'legacy',
  messages: []
}])[0];
assert.equal('context' in oldSanitized, false,
  'legacy conversations without context keep the old shape');

class LoopMessageStub {
  constructor(role, content, toolCalls = []) {
    this.role = role;
    this.content = content;
    this.toolCalls = toolCalls;
    this.sourceMessageId = '';
    this.reasoning = '';
    this.thinkingSignature = '';
    this.redactedThinking = '';
    this.reasoningItems = [];
  }
  static system(content) { return new LoopMessageStub('system', content); }
  static user(content) { return new LoopMessageStub('user', content); }
  static assistant(content, toolCalls = []) {
    return new LoopMessageStub('assistant', content, toolCalls);
  }
  hasImage() { return false; }
  discardBoundReasoningState() {
    this.thinkingSignature = '';
    this.redactedThinking = '';
    this.reasoningItems = [];
  }
}

class AbortSignalStub {
  constructor() { this.aborted = false; }
}

// Persistence failure propagation must never be silently swallowed by the async save APIs.
const quietConsole = { error: () => {}, log: () => {} };
const PendingStore = compileClass(storageSource, ['private static writePending('], { console: quietConsole });
Object.assign(PendingStore, {
  writeInFlight: false,
  writeAgain: false,
  pendingContext: {},
  pendingConversations: [{}]
});
PendingStore.writeStore = () => false;
assert.equal(PendingStore.writePending(), false, 'writePending propagates write failure');
PendingStore.pendingContext = {};
PendingStore.pendingConversations = [{}];
PendingStore.writeStore = () => true;
assert.equal(PendingStore.writePending(), true, 'writePending returns confirmed success');
PendingStore.writeInFlight = true;
PendingStore.writeAgain = false;
assert.equal(PendingStore.writePending(), false, 'in-flight write is not falsely confirmed');
PendingStore.writeInFlight = false;
PendingStore.writeAgain = false;

const Store = compileClass(storageSource, ['private static writeStore('], {
  console: quietConsole,
  fileIo: {
    OpenMode: { READ_WRITE: 1, CREATE: 2, TRUNC: 4 },
    openSync: () => ({ fd: 1 }),
    closeSync: () => {}
  }
});
Store.conversationsFilePath = () => '/tmp/conversations.json';
Store.hasHeavyAttachments = () => false;
Store.writeTextToFd = () => true;
Store.sanitizeConversations = (items) => items;
Store.capReasoning = () => {};
Store.commitTempFile = () => false;
assert.equal(Store.writeStore({}, [{ toJson: () => ({ id: 'c1' }) }]), false,
  'writeStore reports failed commit');
Store.commitTempFile = () => true;
assert.equal(Store.writeStore({}, [{ toJson: () => ({ id: 'c1' }) }]), true,
  'writeStore reports committed write');
Store.writeConversationsFile = () => false;
assert.equal(Store.writeStore({}, []), false, 'empty store also propagates failure');
Store.writeConversationsFile = () => true;
assert.equal(Store.writeStore({}, []), true, 'empty store reports confirmed success');

const FlushStore = compileClass(storageSource, ['static async flushConversations('], { console: quietConsole });
Object.assign(FlushStore, {
  saveTimer: -1,
  pendingContext: {},
  latestContext: {},
  pendingConversations: [],
  latestConversations: []
});
FlushStore.writePending = () => false;
assert.equal(await FlushStore.flushConversations({}), false,
  'StorageManager.flushConversations propagates failure');
FlushStore.writePending = () => true;
assert.equal(await FlushStore.flushConversations({}), true,
  'StorageManager.flushConversations propagates confirmed success');
console.log('storage review regression passed');

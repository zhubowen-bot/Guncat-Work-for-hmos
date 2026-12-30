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

class RunOwnershipStub {
  constructor() {
    this.serial = 0;
    this.signal = new AbortSignalStub();
    this.convId = '';
  }
}

class RetainedCandidateSetStub {
  constructor() {
    this.contents = [];
    this.messageIds = [];
  }
}

// 构造一份通过 v2 契约校验的完整六节摘要结果。长文本通过 nextSteps 注入，
// 用来证明应用侧不存在任何固定字符上限的裁切。
function makeSummaryResult(nextSteps = '继续完成任务') {
  const raw = CompactionSummaryContract.BEGIN_MARKER + '\n' +
    '## 1. 当前目标与硬约束\n目标：完整压缩当前会话上下文。\n' +
    '## 2. 进度\n测试夹具中的历史已整理。\n' +
    '## 3. 关键决策与理由\n使用可校验的六节交接单。\n' +
    '## 4. 发现与证据\n已验证压缩与持久化路径。\n' +
    '## 5. 关键引用\nChatViewModel.ets\n' +
    '## 6. 下一步\n' + nextSteps + '\n' +
    CompactionSummaryContract.END_MARKER;
  const result = CompactionSummaryContract.validateOutput(raw, 'stop', 0);
  assert.equal(result.ok, true, 'test summary fixture must satisfy the contract: ' + result.error);
  result.modelAttempts = 1;
  result.promptTokens = 100;
  result.outputTokens = 20;
  return result;
}

const BuildVm = compileClass(vmSource, [
  'private cloneToolCallsForLoop(',
  'private markToolCallInterrupted(',
  'private buildWorkLoopMessages('
], {
  ContextCheckpointLogic,
  CompactionRetention: { PREAMBLE: '保留要求' },
  LoopMessage: LoopMessageStub,
  ToolCallRecord
});
BuildVm.prototype.modeSystemPrompt = () => 'system';
BuildVm.prototype.pushUserImageMessages = () => {};
BuildVm.prototype.assistantLoopContent = (message) => message.content;

const makeReadOnlyFixture = () => {
  const user = Message.ofUser('u1', '请继续', '请继续', []);
  user.timestamp = 1;
  const assistant = Message.ofAssistant('a1', '正在处理');
  assistant.timestamp = 2;
  const call = ToolCallRecord.of('call-1', 'shell', '{"command":"true"}');
  call.result = '';
  assistant.toolCalls = [call];
  const checkpoint = new ContextCheckpoint();
  checkpoint.version = 99;
  checkpoint.summary = '旧摘要';
  const usage = new ContextUsageAnchor();
  usage.promptTokens = 10;
  usage.promptChars = 100;
  const state = new ConversationContextState();
  state.checkpoint = checkpoint;
  state.usage = usage;
  return {
    conversation: { id: 'conv-readonly', mode: 'work', messages: [user, assistant], contextState: state },
    call,
    checkpoint,
    usage
  };
};

const readOnlyFixture = makeReadOnlyFixture();
let readOnlyPersists = 0;
const readOnlyVm = new BuildVm();
readOnlyVm.persistConversations = () => { readOnlyPersists++; };
const readOnlyMessages = readOnlyVm.buildWorkLoopMessages(readOnlyFixture.conversation, true);
const readOnlyAssistant = readOnlyMessages.find((item) => item.sourceMessageId === 'a1');
assert.equal(readOnlyAssistant.toolCalls[0].result, '(执行被中断, 无结果)');
assert.equal(readOnlyFixture.call.result, '', 'manual preparation must not repair source tool results');
assert.equal(readOnlyFixture.conversation.contextState.checkpoint, readOnlyFixture.checkpoint,
  'manual preparation must not clear an invalid checkpoint');
assert.equal(readOnlyFixture.conversation.contextState.usage, readOnlyFixture.usage,
  'manual preparation must not clear the usage anchor');
assert.equal(readOnlyPersists, 0, 'manual preparation must not persist state');

const mutableFixture = makeReadOnlyFixture();
let mutablePersists = 0;
const mutableVm = new BuildVm();
mutableVm.persistConversations = () => { mutablePersists++; };
mutableVm.buildWorkLoopMessages(mutableFixture.conversation, false);
assert.equal(mutableFixture.call.result, '(执行被中断, 无结果)',
  'normal task preparation still repairs stored interrupted tool results');
assert.equal(mutableFixture.conversation.contextState.checkpoint, null);
assert.equal(mutableFixture.conversation.contextState.usage, null);
assert.equal(mutablePersists, 1, 'normal task preparation still persists checkpoint invalidation');

const CoordinatorVm = compileClass(vmSource, [
  'async compactCurrentConversation(',
  'private beginRunOwnership('
], {
  AbortSignal: AbortSignalStub,
  Constants: { MODE_WORK: 'work', MODE_INTERACTIVE: 'interactive' },
  ContextCheckpointLogic,
  SlashCommandExecutionResult,
  RunOwnership: RunOwnershipStub
});
const newCompactVm = () => {
  const vm = new CoordinatorVm();
  Object.assign(vm, {
    currentConversation: { id: 'conv-a', mode: 'work', messages: [{}], contextState: new ConversationContextState() },
    isStreaming: false,
    isParsing: false,
    runningConvId: '',
    runSerial: 0,
    activeRun: null,
    context: {},
    apiConfig: { apiKey: 'test' },
    abortSignal: new AbortSignalStub(),
    streamTimer: -1,
    streamTarget: null
  });
  const started = { count: 0 };
  const ended = { count: 0 };
  vm.markStreamStart = () => { started.count++; vm.isStreaming = true; };
  vm.markStreamEnd = () => { ended.count++; vm.isStreaming = false; vm.runningConvId = ''; };
  vm.notifyUIChange = () => {};
  vm.loadWorkUsageAnchor = () => {};
  vm.buildWorkLoopMessages = () => [];
  return { vm, started, ended };
};

{
  const { vm, ended } = newCompactVm();
  let resolveCompaction;
  let capturedSignal = null;
  vm.compactWorkHistoryIfNeeded = async (...args) => {
    capturedSignal = args[5];
    return await new Promise((resolve) => { resolveCompaction = resolve; });
  };
  const pending = vm.compactCurrentConversation();
  assert.notEqual(capturedSignal, null, 'manual compaction captures its operation signal');
  const replacementSignal = new AbortSignalStub();
  const replacementTarget = {};
  vm.abortSignal = replacementSignal;
  vm.runningConvId = 'conv-new';
  vm.activeRun = new RunOwnershipStub();
  vm.isStreaming = true;
  vm.streamTimer = 77;
  vm.streamTarget = replacementTarget;
  capturedSignal.aborted = true;
  resolveCompaction({ persisted: true, beforeChars: 10, afterChars: 5, error: '' });
  await pending;
  assert.equal(vm.abortSignal, replacementSignal);
  assert.equal(vm.runningConvId, 'conv-new', 'old compaction must not clear replacement ownership');
  assert.equal(vm.isStreaming, true, 'old compaction must not end the replacement stream');
  assert.equal(vm.streamTimer, 77, 'old compaction must not clear replacement timer');
  assert.equal(vm.streamTarget, replacementTarget);
  assert.equal(ended.count, 0, 'old compaction must not call markStreamEnd after losing ownership');
}

{
  const { vm, ended } = newCompactVm();
  vm.compactWorkHistoryIfNeeded = async () => ({ persisted: true, beforeChars: 10, afterChars: 5, error: '' });
  await vm.compactCurrentConversation();
  assert.equal(ended.count, 1, 'owning compaction still performs normal runtime cleanup');
  assert.equal(vm.isStreaming, false);
  assert.equal(vm.runningConvId, '');
}

class OutcomeStub {
  constructor() {
    this.compacted = false;
    this.persisted = false;
    this.error = '';
    this.beforeChars = 0;
    this.afterChars = 0;
  }
}
class RepairSnapshotStub {
  constructor() {
    this.messageIndex = 0;
    this.callIndex = 0;
    this.result = '';
    this.isError = false;
    this.cancelled = false;
    this.durationMs = 0;
  }
}
const agentLoopStub = { summarizeHistory: null, toolDefsForMode: () => [] };
const sessionLogStub = { entries: [], append: (...args) => { sessionLogStub.entries.push(args); } };
const CompactVm = compileClass(vmSource, [
  'private markToolCallInterrupted(',
  'private repairInterruptedToolCalls(',
  'private restoreInterruptedToolCalls(',
  'private appendCompactionTelemetry(',
  'private estimateWorkRequestChars(',
  'private async compactWorkHistoryIfNeeded('
], {
  AbortSignal: AbortSignalStub,
  Constants: {
    WORK_COMPACT_KEEP_MESSAGES: 12,
    WORK_COMPACT_RETAIN_USER_MAX_CHARS: 16000,
    WORK_COMPACT_RETAIN_PER_MESSAGE_CHARS: 6000,
    WORK_CONTEXT_WINDOW_TOKENS: 1000000,
    WORK_COMPACT_TOKEN_RATIO: 0.85,
    WORK_CONTEXT_MAX_CHARS: 2000000
  },
  ContextCheckpointLogic,
  CompactionRetention: { PREAMBLE: '保留要求', select: () => [] },
  CompactionSummaryContract,
  CompactionMetricsLogic,
  ContextCompactionMetrics,
  CompactionSummaryResult,
  ToolPruneStats,
  LoopMessage: LoopMessageStub,
  AgentLoopService: agentLoopStub,
  SessionLogService: sessionLogStub,
  generateMessageId: () => 'cp-test',
  WorkCompactionOutcome: OutcomeStub,
  ToolCallRepairSnapshot: RepairSnapshotStub,
  RetainedCandidateSet: RetainedCandidateSetStub,
  loopMsgChars: (items) => items.reduce((sum, item) => sum + item.content.length, 0),
  msgChars: (item) => item.content.length,
  pruneOldToolResults: () => false
});
CompactVm.prototype.modeSystemPrompt = () => 'system';
CompactVm.prototype.dropThinkingSignatures = () => {};
CompactVm.prototype.workHistoryOverBudget = () => true;
CompactVm.prototype.estimateWorkTokens = () => 0;
CompactVm.prototype.clearWorkUsageAnchor = () => {};
agentLoopStub.requestOverheadChars = () => 0;

const makeCompactionFixture = () => {
  const user = Message.ofUser('u1', '请整理', '请整理', []);
  user.timestamp = 1;
  const assistant = Message.ofAssistant('a1', '已完成');
  assistant.timestamp = 2;
  const state = new ConversationContextState();
  const usage = new ContextUsageAnchor();
  usage.provider = 'p';
  usage.model = 'm';
  usage.promptTokens = 20;
  usage.promptChars = 200;
  state.usage = usage;
  const conv = { id: 'conv-compact', mode: 'work', messages: [user, assistant], contextState: state };
  const system = LoopMessageStub.system('system');
  const userLoop = LoopMessageStub.user('请整理');
  userLoop.sourceMessageId = 'u1';
  const assistantLoop = LoopMessageStub.assistant('已完成', []);
  assistantLoop.sourceMessageId = 'a1';
  return { conv, state, usage, messages: [system, userLoop, assistantLoop] };
};

const makeAutoCompactionFixture = () => {
  const state = new ConversationContextState();
  const usage = new ContextUsageAnchor();
  usage.provider = 'p';
  usage.model = 'm';
  usage.promptTokens = 20;
  usage.promptChars = 200;
  state.usage = usage;
  const conv = { id: 'conv-compact', mode: 'work', messages: [], contextState: state };
  const loopMessages = [LoopMessageStub.system('system')];
  for (let i = 0; i < 15; i++) {
    const id = 'm' + i.toString();
    const text = '历史消息' + i.toString();
    const stored = i % 2 === 0 ?
      Message.ofUser(id, text, text, []) :
      Message.ofAssistant(id, text);
    stored.timestamp = i + 1;
    const loop = i % 2 === 0 ?
      LoopMessageStub.user(text) :
      LoopMessageStub.assistant(text, []);
    loop.sourceMessageId = id;
    conv.messages.push(stored);
    loopMessages.push(loop);
  }
  return { conv, state, usage, messages: loopMessages };
};

{
  const fixture = makeCompactionFixture();
  const vm = new CompactVm();
  const oldSignal = new AbortSignalStub();
  const newSignal = new AbortSignalStub();
  Object.assign(vm, {
    context: {},
    apiConfig: { model: 'm', provider: 'p' },
    loopThinkingEnabled: false,
    loopEffortForRequest: '',
    webSearchEnabled: false,
    interactiveTier: '',
    abortSignal: oldSignal,
    runningConvId: fixture.conv.id,
    lastWorkPromptTokens: 0,
    lastWorkPromptChars: 0
  });
  let resolveSummary;
  let summarySignal = null;
  agentLoopStub.summarizeHistory = async (...args) => {
    summarySignal = args[5];
    return await new Promise((resolve) => { resolveSummary = resolve; });
  };
  const pending = vm.compactWorkHistoryIfNeeded(
    fixture.messages, true, 'work', fixture.conv, true, oldSignal);
  assert.equal(summarySignal, oldSignal, 'summary request must use the captured operation signal');
  oldSignal.aborted = true;
  vm.abortSignal = newSignal;
  vm.runningConvId = 'conv-new';
  resolveSummary(makeSummaryResult('取消后的部分摘要'));
  const outcome = await pending;
  assert.equal(outcome.persisted, false);
  assert.equal(fixture.state.usage, fixture.usage, 'cancelled summary must preserve usage anchor');
  assert.equal(fixture.state.checkpoint, null, 'cancelled summary must not install a checkpoint');
  assert.match(outcome.error, /取消/);
  const cancelledLog = sessionLogStub.entries.filter((entry) => entry[2] === 'context_compaction').pop();
  assert.ok(cancelledLog, 'cancelled manual compaction must emit telemetry');
  assert.equal(cancelledLog[3].status, 'failed');
  assert.equal(cancelledLog[3].stage, 'cancelled');
  assert.equal(cancelledLog[3].trigger, 'manual');
  assert.ok(cancelledLog[3].summaryRaw.includes('取消后的部分摘要'),
    'failed telemetry still keeps the raw model output for diagnosis');
}

{
  const fixture = makeCompactionFixture();
  const originalMessages = fixture.messages.slice();
  const vm = new CompactVm();
  const signal = new AbortSignalStub();
  Object.assign(vm, {
    context: {},
    apiConfig: { model: 'm', provider: 'p' },
    loopThinkingEnabled: false,
    loopEffortForRequest: '',
    webSearchEnabled: false,
    interactiveTier: '',
    abortSignal: signal,
    runningConvId: fixture.conv.id,
    lastWorkPromptTokens: 123,
    lastWorkPromptChars: 456
  });
  agentLoopStub.summarizeHistory = async () => makeSummaryResult('有效摘要');
  let persistCalls = 0;
  let flushCalls = 0;
  vm.persistConversations = async () => { persistCalls++; return true; };
  vm.flushConversations = async () => {
    flushCalls++;
    return flushCalls !== 1;
  };
  const outcome = await vm.compactWorkHistoryIfNeeded(
    fixture.messages, true, 'work', fixture.conv, true, signal);
  assert.equal(outcome.persisted, false, 'unconfirmed write must not mark compaction persisted');
  assert.match(outcome.error, /无法保存/);
  assert.equal(fixture.state.checkpoint, null, 'failed write must roll back new checkpoint');
  assert.equal(fixture.state.usage, fixture.usage, 'failed write must restore usage anchor');
  assert.deepEqual(fixture.messages, originalMessages,
    'failed write must keep the manual active window unchanged');
  assert.equal(outcome.compacted, false,
    'unconfirmed write must not report a compacted model window');
  assert.equal(outcome.afterChars, outcome.beforeChars);
  assert.equal(vm.lastWorkPromptTokens, 123);
  assert.equal(vm.lastWorkPromptChars, 456);
  assert.equal(persistCalls, 2);
  assert.equal(flushCalls, 2, 'rollback attempts to write the restored state');
  const failedLog = sessionLogStub.entries.filter((entry) => entry[2] === 'context_compaction').pop();
  assert.ok(failedLog, 'failed persistence must emit compaction telemetry');
  assert.equal(failedLog[3].status, 'failed');
  assert.equal(failedLog[3].stage, 'persistence');
  assert.match(failedLog[3].error, /无法保存/);
  assert.equal(failedLog[3].checkpointId, '', 'uninstalled checkpoint must not leak an id into telemetry');
}

{
  const fixture = makeAutoCompactionFixture();
  const originalMessages = fixture.messages.slice();
  const vm = new CompactVm();
  const signal = new AbortSignalStub();
  Object.assign(vm, {
    context: {},
    apiConfig: { model: 'm', provider: 'p' },
    loopThinkingEnabled: false,
    loopEffortForRequest: '',
    webSearchEnabled: false,
    interactiveTier: '',
    abortSignal: signal,
    runningConvId: fixture.conv.id,
    lastWorkPromptTokens: 123,
    lastWorkPromptChars: 456
  });
  vm.workHistoryOverBudget = (items) => items.length > 5;
  const autoSummary = makeSummaryResult('自动摘要');
  agentLoopStub.summarizeHistory = async () => autoSummary;
  let persistCalls = 0;
  let flushCalls = 0;
  vm.persistConversations = async () => {
    persistCalls++;
    assert.deepEqual(fixture.messages, originalMessages,
      'automatic compaction must keep the active window until write confirmation');
    return true;
  };
  vm.flushConversations = async () => {
    flushCalls++;
    assert.deepEqual(fixture.messages, originalMessages,
      'automatic compaction must not replace the window before flush confirmation');
    return flushCalls !== 1;
  };
  const outcome = await vm.compactWorkHistoryIfNeeded(
    fixture.messages, false, 'work', fixture.conv, false, signal);
  assert.equal(outcome.persisted, false);
  assert.equal(outcome.compacted, true,
    'automatic path may degrade to deterministic trim so the next request can still run');
  assert.equal(outcome.trimmed, true);
  assert.equal(
    fixture.messages.some((item) => item.content.startsWith('【上下文压缩】')), false,
    'failed automatic write must not leave a temporary summary window');
  assert.ok(fixture.messages[1].content.includes('【上下文压缩失败后的确定性裁剪】'),
    'degraded automatic trim must be explicit in the model-visible history');
  assert.equal(fixture.messages.length, 6);
  assert.ok(outcome.afterChars > 0);
  assert.equal(fixture.state.checkpoint, null);
  assert.equal(fixture.state.usage, fixture.usage);
  assert.equal(vm.lastWorkPromptTokens, 123);
  assert.equal(vm.lastWorkPromptChars, 456);
  assert.equal(persistCalls, 2);
  assert.equal(flushCalls, 2);
  const fallbackLog = sessionLogStub.entries.filter((entry) => entry[2] === 'context_compaction').pop();
  assert.ok(fallbackLog, 'degraded automatic trim must emit telemetry');
  assert.equal(fallbackLog[3].status, 'fallback_trimmed');
  assert.equal(fallbackLog[3].stage, 'summary_failed_fallback');
  assert.match(fallbackLog[3].error, /无法保存/);
  assert.ok(fallbackLog[3].fallbackTrimmedMessages > 0);
}

{
  const fixture = makeAutoCompactionFixture();
  const originalMessages = fixture.messages.slice();
  const vm = new CompactVm();
  const signal = new AbortSignalStub();
  Object.assign(vm, {
    context: {},
    apiConfig: { model: 'm', provider: 'p' },
    loopThinkingEnabled: false,
    loopEffortForRequest: '',
    webSearchEnabled: false,
    interactiveTier: '',
    abortSignal: signal,
    runningConvId: fixture.conv.id,
    lastWorkPromptTokens: 123,
    lastWorkPromptChars: 456
  });
  vm.workHistoryOverBudget = (items) => items.length > 5;
  const autoSummary = makeSummaryResult('自动摘要');
  agentLoopStub.summarizeHistory = async () => autoSummary;
  let persistCalls = 0;
  let flushCalls = 0;
  vm.persistConversations = async () => {
    persistCalls++;
    assert.deepEqual(fixture.messages, originalMessages,
      'automatic compaction must keep the active window before persistence');
    return true;
  };
  vm.flushConversations = async () => {
    flushCalls++;
    assert.deepEqual(fixture.messages, originalMessages,
      'automatic compaction must keep the active window until confirmed persistence');
    return true;
  };
  const outcome = await vm.compactWorkHistoryIfNeeded(
    fixture.messages, false, 'work', fixture.conv, false, signal);
  assert.equal(outcome.persisted, true);
  assert.equal(outcome.compacted, true);
  assert.equal(outcome.error, '');
  assert.ok(outcome.afterChars > 0);
  assert.equal(persistCalls, 1);
  assert.equal(flushCalls, 1);
  assert.equal(fixture.messages.length, 14,
    'confirmed persistence replaces the active history with summary plus retained tail');
  assert.ok(fixture.messages[1].content.includes('自动摘要'));
  assert.equal(fixture.messages[1].content,
    ContextCheckpointLogic.formatSummaryMessage(autoSummary.summary, 3),
    'live install and restart rebuild must share the exact summary framing text');
  assert.equal(fixture.state.checkpoint.id, 'cp-test');
  assert.equal(fixture.state.checkpoint.version, 2);
  assert.equal(fixture.state.checkpoint.summaryFormat, CompactionSummaryContract.FORMAT);
  assert.equal(fixture.state.checkpoint.summarySections.length, 6);
  assert.ok(fixture.state.checkpoint.summaryRaw.includes(CompactionSummaryContract.END_MARKER));
  assert.equal(fixture.state.checkpoint.metrics.summaryRawChars,
    fixture.state.checkpoint.summaryRaw.length);
  assert.equal(fixture.state.usage, null);
  assert.equal(vm.lastWorkPromptTokens, 0);
  assert.equal(vm.lastWorkPromptChars, 0);
  const successLog = sessionLogStub.entries.filter((entry) => entry[2] === 'context_compaction').pop();
  assert.ok(successLog, 'successful compaction must emit telemetry');
  assert.equal(successLog[3].status, 'succeeded');
  assert.equal(successLog[3].stage, 'checkpoint_installed');
  assert.equal(successLog[3].trigger, 'auto');
  assert.equal(successLog[3].checkpointId, 'cp-test');
  assert.ok(successLog[3].summaryRaw.includes('自动摘要'));
  assert.ok(successLog[3].beforeChars > 0);
  assert.ok(successLog[3].afterChars > 0);
  assert.ok(successLog[3].durationMs >= 0);
}

{
  // 超长但结构完整的摘要必须逐字安装，绝不允许旧式 substring 按字符位置硬切。
  const fixture = makeAutoCompactionFixture();
  const vm = new CompactVm();
  const signal = new AbortSignalStub();
  Object.assign(vm, {
    context: {},
    apiConfig: { model: 'm', provider: 'p' },
    loopThinkingEnabled: false,
    loopEffortForRequest: '',
    webSearchEnabled: false,
    interactiveTier: '',
    abortSignal: signal,
    runningConvId: fixture.conv.id,
    lastWorkPromptTokens: 0,
    lastWorkPromptChars: 0
  });
  vm.workHistoryOverBudget = (items) => items.length > 5;
  const hugeTail = 'LONG-SUMMARY-BEGIN-' + 'x'.repeat(55000) + '-END-SENTINEL';
  const hugeSummary = makeSummaryResult(hugeTail);
  agentLoopStub.summarizeHistory = async () => hugeSummary;
  vm.persistConversations = async () => true;
  vm.flushConversations = async () => true;
  const outcome = await vm.compactWorkHistoryIfNeeded(
    fixture.messages, false, 'work', fixture.conv, false, signal);
  assert.equal(outcome.persisted, true);
  const checkpoint = fixture.state.checkpoint;
  assert.ok(checkpoint !== null);
  assert.ok(checkpoint.summaryRaw.includes('-END-SENTINEL'),
    'raw long summary must be stored in full');
  assert.ok(checkpoint.summaryRaw.endsWith(CompactionSummaryContract.END_MARKER));
  assert.ok(checkpoint.metrics.summaryChars > 55000, 'installed summary must not be truncated');
  assert.ok(checkpoint.summaryRaw.length > 55000);
  assert.ok(fixture.messages[1].content.includes('-END-SENTINEL'),
    'live model window must carry the complete summary tail');
}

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
const unlinkedTemps = [];
Store.unlinkQuietly = (path) => { unlinkedTemps.push(path); };
let committedReadable = true;
Store.hasReadableCommittedStore = () => committedReadable;
Store.commitTempFile = () => false;
assert.equal(Store.writeStore({}, [{ toJson: () => ({ id: 'c1' }) }]), false,
  'writeStore reports failed commit');
assert.deepEqual(unlinkedTemps, ['/tmp/conversations.json.tmp'],
  'failed commit removes the uncommitted tmp when a committed store is readable');
unlinkedTemps.length = 0;
committedReadable = false;
assert.equal(Store.writeStore({}, [{ toJson: () => ({ id: 'c1' }) }]), false,
  'writeStore without committed copy still reports failure');
assert.deepEqual(unlinkedTemps, [],
  'the only available complete tmp is retained when no committed store is readable');
committedReadable = true;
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

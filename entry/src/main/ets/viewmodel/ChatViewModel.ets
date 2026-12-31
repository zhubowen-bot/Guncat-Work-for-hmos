// ChatViewModel: 整体状态 + 行为 (对齐 web 版本的 store)
//  - @Observed + 内部 version 计数器, 通过 ChatPage 的 @State vm 触发刷新
import { Agent } from '../model/Agent';
import { Conversation } from '../model/Conversation';
import { ConversationListItem } from '../model/ConversationListItem';
import { Message } from '../model/Message';
import { Attachment } from '../model/Attachment';
import { ApiConfig } from '../model/ApiConfig';
import { MultimodalConfig } from '../model/MultimodalConfig';
import { ApiProfile } from '../model/ApiProfile';
import { UsageSnapshot } from '../model/UsageModels';
import { PersonalInstruction } from '../model/PersonalInstruction';
import { LLMProtocol } from '../common/LLMProtocol';
import { InteractiveTier, InteractiveTiers } from '../common/InteractiveTiers';
import { PersonalInstructionPrompt } from '../common/PersonalInstructionPrompt';
import { FileItem, StreamCallbacks, AbortSignal, ParsedFileResult } from '../common/Types';
import { ToolExecutionGuard } from '../common/ToolExecutionGuard';
import { LoopMetrics } from '../common/LoopMetrics';
import { ToolScheduler, ScheduledGroup } from '../common/ToolScheduler';
import { RepeatDetector } from '../common/RepeatDetector';
import { LoopDecisions } from '../common/LoopDecisions';
import { CompactionRetention, RetainedUserRequirement } from '../common/CompactionRetention';
import {
  ContextCheckpoint,
  ContextCheckpointLogic,
  ContextProjection,
  ContextUsageAnchor
} from '../common/ContextCheckpoint';
import { ContextConversationHost, HostPlan, HostBudget } from '../context/ContextConversationHost';
import { ContextLoopBridge } from '../service/ContextLoopBridge';
import { ContextProfileFactory } from '../service/ContextProfileFactory';
import { ContextProfile } from '../context/ContextTypes';
import {
  CompactionSummaryContract,
  CompactionMetricsLogic,
  CompactionSummaryResult,
  ContextCompactionMetrics,
  ToolPruneStats
} from '../common/ContextCompression';
import { SlashCommandExecutionResult } from '../common/SlashCommand';
import { ShellCommandPolicy } from '../common/ShellCommandPolicy';
import { WorkLoopStateMachine } from '../common/WorkLoopStateMachine';
import { WorkLoopPlanner, WorkLoopTurnInfo, WorkLoopStep } from '../common/WorkLoopPlanner';
import { WorkLoopStepInfoBuilder } from '../common/WorkLoopStepInfoBuilder';
import { SkillRuntime } from '../common/SkillRuntime';
import { SteerAction, SteerQueue } from '../common/SteerQueue';
import { SessionLogAggregator } from '../common/SessionLogAggregator';
import { AgentLoader } from '../service/AgentLoader';
import { PluginHotLoader } from '../service/PluginHotLoader';
import { ChatService, ChatStreamResult } from '../service/ChatService';
import { LOCAL_SEARCH_TOOL_NAME, LOCAL_SEARCH_LEGACY_TOOL_NAME, isLocalSearchToolName, LocalWebSearch,
  SearchEngineSettings, LocalSearchOutcome } from '../service/LocalWebSearch';
import { AgentLoopService, LoopError, LoopMessage, LoopTurnCallbacks, LoopTurnResult,
  ToolImageAttachment } from '../service/AgentLoopService';
import { WorkFileService, WorkspaceFileInfo, ToolExecResult } from '../service/WorkFileService';
import { PythonService } from '../service/PythonService';
import { WorkToolRunner } from '../service/WorkToolRunner';
import { WorkLoopDriverBridge } from '../service/WorkLoopDriverBridge';
import { WebFetchService } from '../service/WebFetchService';
import { SpillStore } from '../service/SpillStore';
import { AskUserBridge, PendingAsk, AskAnswer } from '../service/AskUserBridge';
import { ScheduleService } from '../service/ScheduleService';
import { GoalService } from '../service/GoalService';
import { SessionLogService } from '../service/SessionLogService';
import { BackgroundTaskService } from '../service/BackgroundTaskService';
import { WorkspaceMentionService, MentionRender } from '../service/WorkspaceMentionService';
import { SubagentService } from '../service/SubagentService';
import { PersonalInstructionStore } from '../service/PersonalInstructionStore';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { FileUploadService } from '../service/FileUploadService';
import { FileService, PickedFile, SharedFileMeta } from '../service/FileService';
import { MultimodalService } from '../service/MultimodalService';
import { HarnessTools, WEB_FETCH_TOOL_NAME } from '../service/HarnessTools';
import { StorageManager } from '../data/StorageManager';
import { RetainedWorkspaces } from '../service/RetainedWorkspaces';
import { StorageCleanupSettings } from '../service/StorageCleanupSettings';
import { StorageCleanupPolicy, StorageCleanupTarget } from '../common/StorageCleanupPolicy';
import { Constants } from '../common/Constants';
import { AigcMark } from '../common/AigcMark';
import { generateMessageId } from '../common/Utils';
import { arrayBufferToBase64, isHttpUrl } from '../common/Utils';
import {
  GuncatUiParts
} from '../common/GuncatUiParts';
import {
  GuncatUiEvent,
  GuncatUiRuntime,
  GuncatUiSplit,
  GuncatUiTrailer
} from '../common/GuncatUiRuntime';
import { GuncatUiLang, UiProgram } from '../common/GuncatUiLang';
import { promptAction } from '@kit.ArkUI';
import { BusinessError } from '@kit.BasicServicesKit';
import { pasteboard } from '@kit.BasicServicesKit';
import { common, Want, wantConstant } from '@kit.AbilityKit';
import { cameraPicker, camera } from '@kit.CameraKit';
import { util } from '@kit.ArkTS';
import { image } from '@kit.ImageKit';
import { fileIo, fileUri } from '@kit.CoreFileKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { filePreview } from '@kit.PreviewKit';
import { systemShare } from '@kit.ShareKit';

// executeWorkLoop 单步执行的外部可变状态(驱动接管后由 runWorkStep 读写)
class WorkLoopStepState {
  traceSeq: number = 0;
  turnEndStatus: string = 'complete';
  finalAnswerText: string = '';
}

class WorkCompactionOutcome {
  compacted: boolean = false;
  pruned: boolean = false;
  trimmed: boolean = false;
  persisted: boolean = false;
  error: string = '';
  beforeChars: number = 0;
  afterChars: number = 0;
  beforeTokens: number = 0;
  afterTokens: number = 0;
  metrics: ContextCompactionMetrics = new ContextCompactionMetrics();
}

class RetainedCandidateSet {
  contents: string[] = [];
  messageIds: string[] = [];
}

class RunOwnership {
  serial: number = 0;
  signal: AbortSignal = new AbortSignal();
  convId: string = '';
}

class SteerBoundaryOutcome {
  actionCount: number = 0;
  textCount: number = 0;
  compactRequested: boolean = false;
  hasMore: boolean = false;
  aborted: boolean = false;
}

class ToolCallRepairSnapshot {
  messageIndex: number = 0;
  callIndex: number = 0;
  result: string = '';
  isError: boolean = false;
  cancelled: boolean = false;
  durationMs: number = 0;
}

// 「等待发送区 → 沙箱工作区」的一次同步结果。
// savedNames 是本次对应到工作区的文件名(含此前已同步过的); failedIds 是没能落盘的 FileItem id,
// 调用方据此决定"哪些还留在附件区", 避免写失败的文件被静默清掉(系统分享场景会丢用户的文件)。
class WorkspaceSyncOutcome {
  savedNames: string[] = [];
  failedIds: string[] = [];
}

@Observed
export class ChatViewModel {
  // Kernel compaction prompt: free-form handoff summary (no rigid section contract).
  private static readonly KERNEL_COMPACTION_INSTRUCTION: string =
    '【上下文压缩请求】以上是当前任务的历史。请用自由文本写一份完整、精确的交接摘要，供后续接手的模型无缝继续当前工作。必须保留：当前目标与用户硬约束；已作出的决策及理由；关键发现、证据与精确引用（文件路径、命令、输出、错误）；已修改或产出的文件与位置；失败尝试及原因；已确认与尚未验证的事项；剩余步骤、依赖与下一步。不得编造未验证事实，不得只写模糊概括，不要调用任何工具。直接输出摘要正文。';
  agents: Agent[] = [];
  conversations: Conversation[] = [];
  // 当前会话指针缓存: 页面 build 里 currentConversation/currentMessages 会被读取
  // 几十次, 每次都线性扫 conversations(长会话列表下是 O(消息数 × 会话数))。
  // 按 id 命中即可, 会话对象本身在内存里不会被同 id 替换。
  private cachedConversation: Conversation | null = null;
  currentAgent: Agent | null = null;
  currentConversationId: string = '';
  isStreaming: boolean = false;
  // 本次运行归属哪个会话。isStreaming 是全局的(同时只跑一个任务), 但"这个任务属于谁"必须记下来:
  // 用户切到别的会话后, 那边既不能把消息当成插话塞进正在跑的任务(会串台), 也不该看到"插话/停止"按钮。
  runningConvId: string = '';
  // 每次任务/离线压缩拥有独立的 signal 与所有权令牌。stop 后立即启动新任务时，
  // 旧异步循环即使晚返回也不能清理新任务的 stream/timer/state。
  private runSerial: number = 0;
  private activeRun: RunOwnership | null = null;
  thinkingEnabled: boolean = false;
  // 工作模式的推理强度('max' / 'high' / 'low'), Agent Loop 每轮请求都带上。
  // 注意: 工作模式与交互模式都强制开启深度思考(工具行不显示开关), 档位在模型弹层里选。
  reasoningEffort: string = 'high';
  // 交互模式的推理强度('high' / 'low' / 'off'), 与工作模式分开保存:
  // 交互模式的交付物是界面、追求响应快, 所以不给 极高(max)、多了 关闭(off), 且**默认「快速(low)」** ——
  // 这个模式的产品力是"一句话进来, 一张界面出去", 首答速度比多思考两秒更重要(用户仍可手动切回均衡)。
  interactiveEffort: string = 'low';
  // 交互模式「能力调度」档位(持久化键 guncat_interactive_tier): 决定交互模式的系统提示词主体与工具面。
  // 轻简档 = 原交互模式提示词(默认); 其余档位把聊天引擎的成熟提示词移植进来(见 InteractiveTiers)。
  interactiveTier: string = InteractiveTiers.DEFAULT_ID;
  webSearchEnabled: boolean = true;
  autoReadEnabled: boolean = false;
  // AI 生成标识总开关: 默认关闭(升级后也关闭); 与 Python 侧配置、界面角标同步。
  aigcMarkEnabled: boolean = false;
  pendingFiles: FileItem[] = [];
  drawerOpen: boolean = false;
  apiConfig: ApiConfig = ApiConfig.default();
  multimodalConfig: MultimodalConfig = MultimodalConfig.default();
  // 本地内置联网搜索配置(引擎 + 各引擎 Key/BaseUrl), 与服务端联网搜索开关独立
  localSearchConfig: SearchEngineSettings = new SearchEngineSettings();
  apiProfiles: ApiProfile[] = [];
  currentApiProfileId: string = '';
  // 个性化指令: 用户在设置页维护的长期偏好, 按生效范围自动拼进系统提示词末尾
  // (拼装规则见 common/PersonalInstructionPrompt.ts; 持久化见 service/PersonalInstructionStore.ts)
  personalInstructions: PersonalInstruction[] = [];

  // 工作模式(Agent Loop): 当前会话的工作区文件列表 + 刚上传尚未随任务发送的文件名
  workspaceFiles: WorkspaceFileInfo[] = [];
  workspaceLoading: boolean = false;
  // 工作区扫描节流: 并行工具/多个调用方会在几十毫秒内连续触发 refreshWorkspace,
  // 每次都要遍历最多 400 个条目并 stat。300ms 内的重复请求直接复用上一次结果。
  private lastWorkspaceRefreshAt: number = 0;
  // 会话工作时间(秒): 任务执行期间由 ChatPage 每秒累计, 工作区面板显示用
  workElapsedSec: number = 0;
  // 上一工作请求的真实 prompt tokens 与该请求的字符量(usage 锚定,
  // 用于推导本会话的字符→token 比例并做上下文预算判断; 0 表示未知)
  private lastWorkPromptTokens: number = 0;
  private lastWorkPromptChars: number = 0;
  // 最近一次模型请求的真实 token 总量(仅当前运行期, 不落盘; 详情面板展示用)
  lastTurnTokens: number = 0;
  lastTurnCostText: string = '—';
  // @deprecated 重复调用防护已迁移到 RepeatDetector, 保留兼容
  private workRepeatKey: string = '';
  // v8 context kernel hosts per conversation (RDB-backed); kernelHost is bound to the active driver run.
  private contextHosts: Map<string, ContextConversationHost> = new Map();
  private kernelHost: ContextConversationHost | null = null;
  private kernelHostConvId: string = '';
  private kernelTurnAttemptId: string = '';
  private kernelToolBatchId: string = '';
  private kernelToolCallUids: string[] = [];
  private workRepeatCount: number = 0;
  // 重复调用防护状态(连续同工具同参数计数, 每次任务循环开始时重置)
  private workRepeatDetector: RepeatDetector = new RepeatDetector();
  // 工作模式显式状态机(idle/running/paused/awaiting_user/aborting)
  private workStateMachine: WorkLoopStateMachine = new WorkLoopStateMachine();
  private workspaceJustAdded: string[] = [];
  // 最近一次使用的真实智能体(退出工作模式时回切)
  private lastChatAgentId: string = '';
  // ===== Guncat Work 6.1 (dsh 移植) =====
  // 插话队列(对齐 dsh 的 next-step steering): 任务执行中用户发送的消息先入队,
  // 只在"安全插话点"(一轮工具结果全部落地、本轮 assistant 收尾之后)注入下一步请求;
  // 绝不在工具/流式输出执行到一半时把它们切断(见 common/SteerQueue.ts 的边界说明)。
  private workSteerQueue: SteerQueue = new SteerQueue();
  private compactAtBoundaryRunning: boolean = false;
  private compactBoundaryRunId: number = 0;
  // 待回答的 ask_user_question(由 ChatPage 定时同步, 渲染问题卡片)
  pendingAsk: PendingAsk | null = null;
  // 已生成过 LLM 标题的会话(每会话一次, 应用运行期内)
  private titleJobs: Set<string> = new Set();

  // 文件解析内部状态
  private fileBuffers: Map<string, ArrayBuffer> = new Map();
  // 已落进沙箱工作区的来源文件: '会话 id\n来源 uri(无 uri 时用文件名)' → 工作区文件名。
  // 系统分享的文件有两条入口(分享到达即同步 / 发送前兜底同步), 没有这张表同一份文件会在工作区
  // 留下两份重名副本(WorkFileService.uniqueName 只会追加序号, 不会判重)。
  private workspaceSyncedSources: Map<string, string> = new Map();
  // 流式更新节流
  private streamTimer: number = -1;
  private pendingUIChange: boolean = false;
  private streamTarget: Message | null = null;
  // 实时 token 速度刷新节流 (500ms, 避免频繁触发 @Observed 重渲染)
  private lastSpeedUpdateTime: number = 0;
  // 取消信号
  private abortSignal: AbortSignal = new AbortSignal();
  // context(公开: 详情面板等 UI 组件读取工作区路径用)
  context: common.UIAbilityContext | null = null;
  // 初始化完成
  ready: boolean = false;
  // 全局文件解析中标志(显式管理, 不依赖每个 FileItem.isParsing)
  private _isParsing: boolean = false;
  get isParsing(): boolean {
    return this._isParsing;
  }
  // UI 状态变化回调(用于在 VM 内部状态变化时通知 ChatPage 触发 refreshTick)
  onStateChange: () => void = (): void => {};
  onReadText: (id: string, text: string) => Promise<void> =
    async (_id: string, _text: string): Promise<void> => {};
  onStopReading: () => Promise<void> = async (): Promise<void> => {};

  setStateChangeListener(cb: () => void): void {
    this.onStateChange = cb;
  }

  private notifyUIChange(): void {
    try {
      this.onStateChange();
    } catch (e) {
      // ignore
    }
  }

  setContext(context: common.UIAbilityContext): void {
    this.context = context;
  }

  get currentConversation(): Conversation | null {
    if (this.currentConversationId === '') {
      this.cachedConversation = null;
      return null;
    }
    if (this.cachedConversation !== null &&
      this.cachedConversation.id === this.currentConversationId) {
      return this.cachedConversation;
    }
    for (let i: number = 0; i < this.conversations.length; i++) {
      if (this.conversations[i].id === this.currentConversationId) {
        this.cachedConversation = this.conversations[i];
        return this.cachedConversation;
      }
    }
    this.cachedConversation = null;
    return null;
  }

  get currentMessages(): Message[] {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return [];
    }
    return conv.messages;
  }

  // 当前会话是否工作模式(由会话自身 mode 决定, 切换会话自动跟随)
  get workMode(): boolean {
    let conv: Conversation | null = this.currentConversation;
    if (conv !== null) {
      return conv.mode === Constants.MODE_WORK;
    }
    return this.currentAgent !== null && this.currentAgent.id === Constants.WORK_AGENT_ID;
  }

  // 当前会话是否交互模式(Intelligent UI); 与工作模式共用 Agent Loop, 仅提示词与渲染不同
  get interactiveMode(): boolean {
    let conv: Conversation | null = this.currentConversation;
    if (conv !== null) {
      return conv.mode === Constants.MODE_INTERACTIVE;
    }
    return this.currentAgent !== null && this.currentAgent.id === Constants.INTERACTIVE_AGENT_ID;
  }

  // 当前会话是否走 Agent Loop(工作模式或交互模式)
  get agentLoopMode(): boolean {
    let conv: Conversation | null = this.currentConversation;
    if (conv !== null) {
      return conv.mode === Constants.MODE_WORK || conv.mode === Constants.MODE_INTERACTIVE;
    }
    return this.currentAgent !== null &&
      (this.currentAgent.id === Constants.WORK_AGENT_ID ||
        this.currentAgent.id === Constants.INTERACTIVE_AGENT_ID);
  }

  // Agent Loop 模式的界面标识与文案(工作模式 / 交互模式共用时间线布局)
  get loopModeTitle(): string {
    return this.interactiveMode ? '交互模式' : '工作模式';
  }

  // 输入框占位与工具行文案
  get loopToolLabel(): string {
    return this.interactiveMode ? '工作区' : '工作区';
  }

  get loopModeHint(): string {
    if (this.interactiveMode) {
      return this.isStreaming ? '正在生成界面…' : 'Canvas 就绪 · 生成可交互的卡片和面板';
    }
    return this.isStreaming ? '任务执行中...' : 'Harness 就绪 · 配合数十种工具和技能交付结果';
  }

  get loopInputPlaceholder(): string {
    // 输入行的可用宽度很窄(流式时还要让出"插话"和"停止"两个按钮), 占位文案必须短到一行放得下:
    // 末尾省略号在中文断行里不能单独落在行首, 会把最后一个字一起带到第二行、把输入框撑成两行,
    // 所以这里只保留四个字的原意、去掉省略号。
    return this.interactiveMode ? '描述问题' : '描述任务';
  }

  get loopEmptyDescription(): string {
    if (this.interactiveMode) {
      return '回答即界面，可视可交互。适用于生活中的大部分场景。';
    }
    return '数十种工具和技能，端到端交付成果。适用于对质量要求较高的复杂长程任务。';
  }

  async init(): Promise<void> {
    if (this.context === null) {
      return;
    }
    await this.restoreState();
  }

  async restoreState(): Promise<void> {
    if (this.context === null) {
      return;
    }
    // 加载多套 API 配置；旧版单配置会自动迁移为第一套配置。
    this.apiProfiles = await StorageManager.loadApiProfiles(this.context);
    if (this.apiProfiles.length === 0) {
      let cfg: ApiConfig | null = await StorageManager.loadApiConfig(this.context);
      let legacyApi: ApiConfig = cfg !== null ? cfg : ApiConfig.default();
      let legacyMm: MultimodalConfig = await StorageManager.loadMultimodalConfig(this.context);
      this.apiProfiles.push(ApiProfile.fromLegacy('默认配置', legacyApi, legacyMm, true));
      await StorageManager.saveApiProfiles(this.context, this.apiProfiles);
    }
    // 预置方案: 补齐 Deepseek / Opencode Go; 旧的 DeepSeek 主域名方案并入 Deepseek 预置
    let savedProfileId: string = await StorageManager.loadString(
      this.context, Constants.LS_KEY_CURRENT_API_PROFILE_ID, '');
    let presetId: string = ApiProfile.ensurePresetProfiles(this.apiProfiles, savedProfileId);
    if (presetId !== '') {
      await StorageManager.saveApiProfiles(this.context, this.apiProfiles);
    }
    // 当前方案被合并进预置时, 选中项跟着落到预置上, 不要退回列表第一项
    if (savedProfileId !== '' && !ApiProfile.hasProfileId(this.apiProfiles, savedProfileId) &&
      presetId !== '') {
      savedProfileId = presetId;
    }
    let selectedProfile: ApiProfile = this.apiProfiles[0];
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === savedProfileId) {
        selectedProfile = this.apiProfiles[i];
        break;
      }
    }
    this.applyApiProfile(selectedProfile);
    this.thinkingEnabled = await StorageManager.loadBoolean(this.context, Constants.LS_KEY_THINKING_ENABLED, false);
    let savedEffort: string = await StorageManager.loadString(
      this.context, Constants.LS_KEY_REASONING_EFFORT, 'high');
    this.reasoningEffort = (savedEffort === 'max' || savedEffort === 'low') ? savedEffort : 'high';
    let savedInteractiveEffort: string = await StorageManager.loadString(
      this.context, Constants.LS_KEY_INTERACTIVE_EFFORT, 'low');
    this.interactiveEffort = (savedInteractiveEffort === 'off' || savedInteractiveEffort === 'low') ?
      savedInteractiveEffort : 'high';
    // 能力调度档位: 持久化值不认识时回退轻简(旧版本数据/脏值不能把交互模式打崩)
    let savedTier: string = await StorageManager.loadString(
      this.context, Constants.LS_KEY_INTERACTIVE_TIER, InteractiveTiers.DEFAULT_ID);
    this.interactiveTier = InteractiveTiers.normalize(savedTier);
    // 读取各档位主体提示词(interactive-tier-*.md)到内存注册表。必须在任何交互模式请求之前完成;
    // 读不到的档位由 AgentLoopService 回退轻简档, 不会因此拿不到系统提示词。
    await AgentLoader.loadInteractiveTierPrompts(this.context);
    this.webSearchEnabled = await StorageManager.loadBoolean(this.context, Constants.LS_KEY_WEB_SEARCH_ENABLED, true);
    this.autoReadEnabled = await StorageManager.loadBoolean(
      this.context, Constants.LS_KEY_AUTO_READ_ENABLED, false);
    // AI 生成标识开关: 新键默认 false, 升级后全部关闭, 只有用户手动打开才写入标识。
    this.aigcMarkEnabled = await StorageManager.loadBoolean(
      this.context, Constants.LS_KEY_AIGC_MARK_ENABLED, false);
    AigcMark.setEnabled(this.aigcMarkEnabled);
    PythonService.writeAigcMarkConfig(this.context, this.aigcMarkEnabled);
    // setOrCreate 在 key 不存在时创建、已存在时更新, 无需再调用一次 set
    AppStorage.setOrCreate<boolean>('aigcMarkEnabled', this.aigcMarkEnabled);
    // 本地内置联网搜索配置加载并注入运行时快照
    let searchCfgJson: string = await StorageManager.loadString(
      this.context, Constants.LS_KEY_LOCAL_SEARCH_CONFIG, '');
    this.localSearchConfig = SearchEngineSettings.parse(searchCfgJson);
    LocalWebSearch.bind(this.localSearchConfig);

    // 加载智能体; 工作模式作为与智能体平行的固定项注入列表顶部
    this.agents = await AgentLoader.loadAllAgents(this.context);
    // 个性化指令: 纯偏好文本, 只用于拼系统提示词末尾; 读失败按空列表处理
    this.personalInstructions = await PersonalInstructionStore.load(this.context);

    // 热加载 rawfile/plugins 插件(注册进 ToolRegistry, 工作模式动态目录自动包含)
    await PluginHotLoader.loadAll(this.context);
    // 交互模式 / 工作模式两个虚拟项注入到列表最前, 顺序 = 侧边栏「Agent引擎（推荐）」/「引擎」分组的显示顺序:
    // **交互模式在上、工作模式在下** —— 应用的启动落点就是交互模式, 侧边栏第一项与它一致;
    // 空态那颗模式胶囊也是「交互模式 | 工作模式」的同一顺序, 上下与左右不会打架。
    this.agents.unshift(this.buildInteractiveAgent());
    this.agents.splice(1, 0, this.buildWorkAgent());
    // 记录第一个真实智能体(退出工作/交互模式时回切)
    for (let i: number = 0; i < this.agents.length; i++) {
      if (this.agents[i].id !== Constants.WORK_AGENT_ID &&
        this.agents[i].id !== Constants.INTERACTIVE_AGENT_ID) {
        this.lastChatAgentId = this.agents[i].id;
        break;
      }
    }

    // 加载对话(旧数据迁移: 工作会话统一挂到 work 虚拟智能体下)
    this.conversations = await StorageManager.loadConversations(this.context);
    for (let i: number = 0; i < this.conversations.length; i++) {
      if (this.conversations[i].mode === Constants.MODE_WORK &&
        this.conversations[i].agentId !== Constants.WORK_AGENT_ID) {
        this.conversations[i].agentId = Constants.WORK_AGENT_ID;
      }
      // 交互模式会话同理(agentId 固定为 interactive; 早期数据可能缺失)
      if (this.conversations[i].mode === Constants.MODE_INTERACTIVE &&
        this.conversations[i].agentId !== Constants.INTERACTIVE_AGENT_ID) {
        this.conversations[i].agentId = Constants.INTERACTIVE_AGENT_ID;
      }
    }
    // 旧版每个模式各留一条空草稿。升级时合并为一条, 已有工作区文件不能丢。
    this.consolidateEmptyDrafts();
    // 启动清扫: 清掉没有对应会话的工作区目录与会话事件日志(旧版本残留/删除过程中崩溃/运行中被删后又被写回)。
    // 延后到首屏之后再做: 它要遍历 workspaces/sessions 目录, 大目录时会让冷启动
    // 多卡几百毫秒。清扫只处理孤儿, 晚一两秒没有任何副作用。
    setTimeout((): void => {
      this.sweepOrphanData();
    }, 1200);

    // 启动落点: 没有草稿时固定进入交互模式(Intelligent UI), 不恢复"上次使用的智能体"。
    // 已有统一草稿时保留它尚未发送的待定归属; 系统分享把草稿切到工作模式后重启, 不能被启动逻辑改回去。
    let firstAgent: Agent | null = null;
    let interactiveAgent: Agent | null = null;
    for (let i: number = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === Constants.INTERACTIVE_AGENT_ID) {
        interactiveAgent = this.agents[i];
      }
      if (firstAgent === null && this.agents[i].id !== Constants.WORK_AGENT_ID &&
        this.agents[i].id !== Constants.INTERACTIVE_AGENT_ID) {
        firstAgent = this.agents[i];
      }
    }
    // interactiveAgent 必然存在(上面已 splice 进列表), firstAgent 只是极端兜底。
    let draft: Conversation | null = this.findDraftConversation();
    let startupAgent: Agent | null = interactiveAgent !== null ? interactiveAgent : firstAgent;
    let draftAgent: Agent | null = null;
    if (draft !== null) {
      draftAgent = this.agentById(draft.agentId);
      if (draftAgent !== null) {
        startupAgent = draftAgent;
      }
    }
    if (startupAgent !== null) {
      this.currentAgent = startupAgent;
      if (this.context !== null) {
        await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_AGENT_ID, startupAgent.id);
      }
      if (draft !== null && draftAgent !== null) {
        await this.openConversation(draft.id);
      } else if (draft !== null) {
        await this.openDraftForAgent(startupAgent.id);
      } else {
        this.currentConversationId = '';
        if (this.context !== null) {
          await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_CONV_ID, '');
        }
      }
    }
    this.ready = true;
    setTimeout((): void => { this.runAutomaticStorageCleanup(); }, 2000);
  }

  private findLatestConversationForAgent(agentId: string): Conversation | null {
    let latest: Conversation | null = null;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let c: Conversation = this.conversations[i];
      if (c.agentId === agentId) {
        if (latest === null || c.createdAt > latest.createdAt) {
          latest = c;
        }
      }
    }
    return latest;
  }

  private findDraftConversation(): Conversation | null {
    let draft: Conversation | null = null;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let c: Conversation = this.conversations[i];
      if (c.messages.length > 0) {
        continue;
      }
      if (draft === null || c.createdAt > draft.createdAt) {
        draft = c;
      }
    }
    return draft;
  }

  private agentById(agentId: string): Agent | null {
    for (let i: number = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === agentId) {
        return this.agents[i];
      }
    }
    return null;
  }

  private modeForAgent(agentId: string): string {
    if (agentId === Constants.WORK_AGENT_ID) {
      return Constants.MODE_WORK;
    }
    if (agentId === Constants.INTERACTIVE_AGENT_ID) {
      return Constants.MODE_INTERACTIVE;
    }
    return Constants.MODE_CHAT;
  }

  // 旧版本按智能体/模式各保留一条空草稿。保留最新一条作为统一草稿,
  // 将其余草稿的工作区逐个并入; 合并失败时保留来源记录, 下次启动可继续。
  private consolidateEmptyDrafts(): void {
    if (this.context === null) {
      return;
    }
    let kept: Conversation | null = null;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let c: Conversation = this.conversations[i];
      if (c.messages.length > 0) {
        continue;
      }
      if (kept === null || c.createdAt > kept.createdAt) {
        kept = c;
      }
    }
    if (kept === null) {
      return;
    }
    let canonical: Conversation = kept;
    let next: Conversation[] = [];
    let removed: boolean = false;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let c: Conversation = this.conversations[i];
      if (c.messages.length > 0 || c.id === canonical.id) {
        next.push(c);
        continue;
      }
      if (!WorkFileService.mergeWorkspace(this.context, c.id, canonical.id)) {
        next.push(c);
        continue;
      }
      this.deleteConversationData(c.id);
      removed = true;
    }
    if (removed) {
      this.conversations = next;
      this.persistConversations();
    }
  }

  // 切换智能体('work' / 'interactive' 即工作模式 / 交互模式虚拟智能体)
  async selectAgent(agentId: string): Promise<void> {
    let target: Agent | null = null;
    for (let i: number = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === agentId) {
        target = this.agents[i];
        break;
      }
    }
    if (target === null) {
      return;
    }
    this.currentAgent = target;
    if (agentId !== Constants.WORK_AGENT_ID && agentId !== Constants.INTERACTIVE_AGENT_ID) {
      this.lastChatAgentId = agentId;
    }
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_AGENT_ID, agentId);
    }
    // 侧栏选智能体优先进入该智能体的历史; 没有历史时复用并改绑统一草稿。
    let latest: Conversation | null = this.findLatestConversationForAgent(agentId);
    if (latest !== null) {
      await this.openConversation(latest.id);
    } else {
      await this.openDraftForAgent(agentId);
    }
  }

  // 打开唯一草稿并把"最终采用哪个智能体"设为当前选择。
  // 草稿的消息数仍为 0, 因而切多少次都不换会话 ID、不搬工作区; 首次发送后归属才固化。
  private async openDraftForAgent(agentId: string): Promise<void> {
    let target: Agent | null = this.agentById(agentId);
    if (target === null) {
      return;
    }
    this.currentAgent = target;
    if (agentId !== Constants.WORK_AGENT_ID && agentId !== Constants.INTERACTIVE_AGENT_ID) {
      this.lastChatAgentId = agentId;
    }
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_AGENT_ID, agentId);
    }
    let draft: Conversation | null = this.findDraftConversation();
    if (draft !== null) {
      draft.agentId = agentId;
      draft.mode = this.modeForAgent(agentId);
      draft.title = '';
      this.persistConversations();
      await this.openConversation(draft.id);
      return;
    }
    await this.createConversationForCurrentAgent();
  }

  // 胶囊换挡或抽屉选择"新对话"都走这里: 不进入历史, 复用唯一草稿并改待定归属。
  async selectAgentForNewConversation(agentId: string): Promise<void> {
    await this.openDraftForAgent(agentId);
  }

  // 打开/切换对话
  async openConversation(convId: string): Promise<void> {
    let conv: Conversation | null = null;
    for (let i: number = 0; i < this.conversations.length; i++) {
      if (this.conversations[i].id === convId) {
        conv = this.conversations[i];
        break;
      }
    }
    if (conv === null) {
      return;
    }
    this.currentConversationId = convId;
    LLMProtocol.bindConversationSession(convId);
    this.releaseOldImagePayloads(conv);
    // 立刻通知 UI (scrollTo bottom + rebuildPreviewItems), 不等 storage 落盘
    this.notifyUIChange();
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_CONV_ID, convId);
    }
    // 同步 agent
    if (this.currentAgent === null || this.currentAgent.id !== conv.agentId) {
      for (let i: number = 0; i < this.agents.length; i++) {
        if (this.agents[i].id === conv.agentId) {
          this.currentAgent = this.agents[i];
          if (this.context !== null) {
            await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_AGENT_ID, this.agents[i].id);
          }
          break;
        }
      }
    }
    // 空对话等价于新对话：打开效率/专家模式的空对话时按智能体名称重置深度思考默认值（效率模式关、专家模式开）
    if (conv.messages.length === 0) {
      await this.applyAgentThinkingDefault();
    }
    // Agent Loop 会话(工作/交互模式): 深度思考保持开启并刷新工作区文件列表。
    // 说明: 这里强制的是**全局** thinkingEnabled(Agent Loop 不显示深度思考开关);
    // 交互模式选「关闭」时不改这个全局值, 而是下发请求时由 loopThinkingEnabled 覆盖为 false,
    // 所以"关闭"只影响交互模式本身, 不会把工作模式或聊天模式的深度思考一起关掉。
    if (conv.mode === Constants.MODE_WORK || conv.mode === Constants.MODE_INTERACTIVE) {
      if (!this.thinkingEnabled) {
        await this.setThinkingEnabled(true);
      }
      // 切换会话必须绕过扫描节流, 否则可能继续显示上一个会话的文件
      this.workspaceFiles = [];
      this.lastWorkspaceRefreshAt = 0;
      await this.refreshWorkspace();
    } else {
      this.workspaceFiles = [];
      this.workspaceJustAdded = [];
    }
  }

  // 新建对话: 历史会话上点新建时, 打开/创建唯一草稿并把待定模式设为当前智能体。
  // 已经站在空草稿上则什么也不做, 草稿中的文件不能因为重复点击而丢失。
  async startNewConversation(): Promise<void> {
    if (this.currentAgent === null) {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv !== null && conv.messages.length === 0) {
      this.notifyUIChange();
      return;
    }
    await this.openDraftForAgent(this.currentAgent.id);
  }

  // 按当前智能体创建唯一草稿并切过去。
  private async createConversationForCurrentAgent(): Promise<void> {
    if (this.currentAgent === null) {
      return;
    }
    let mode: string = this.modeForAgent(this.currentAgent.id);
    let conv: Conversation = Conversation.create(this.currentAgent.id, '', mode);
    this.conversations.unshift(conv);
    this.currentConversationId = conv.id;
    LLMProtocol.bindConversationSession(conv.id);
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_CONV_ID, conv.id);
    }
    this.persistConversations();
    if (mode === Constants.MODE_WORK || mode === Constants.MODE_INTERACTIVE) {
      this.workspaceJustAdded = [];
      this.workspaceFiles = [];
      this.lastWorkspaceRefreshAt = 0;
      // Agent Loop 模式默认强制开启深度思考(工具行不再显示该开关);
      // 交互模式的档位(含「关闭」)另存在 interactiveEffort, 由 loopThinkingEnabled 在下发时生效
      await this.setThinkingEnabled(true);
      await this.refreshWorkspace();
    } else {
      // 效率模式默认关闭深度思考、专家模式默认开启：新建对话时按当前智能体重置开关
      await this.applyAgentThinkingDefault();
    }
    // 立即刷新侧栏/抽屉的会话列表投影, 新建的会话马上可见
    this.notifyUIChange();
  }

  // 删除会话在磁盘上的全部痕迹: 工作区目录 + 会话事件日志。
  // 不区分会话模式: 聊天模式通常没有工作区(空操作), 而"模式"一旦被改过, 按模式判断就会漏删。
  private deleteConversationData(convId: string): void {
    if (this.context === null || convId === '') {
      return;
    }
    WorkFileService.deleteWorkspace(this.context, convId);
    SessionLogService.close(this.context, convId, true);
  }

  // 任务收尾时再确认一次: 运行期间会话被删了(用户点了垃圾桶), 循环随后可能又写入过工作区,
  // 把刚删掉的目录重新建出来 —— 这里补删一次, 保证"会话没了, 目录也不会残留"。
  private reapDeletedConversation(convId: string): void {
    if (convId === '') {
      return;
    }
    for (let i: number = 0; i < this.conversations.length; i++) {
      if (this.conversations[i].id === convId) {
        return;
      }
    }
    if (this.context !== null) {
      try {
        if (RetainedWorkspaces.protectedIds(this.context).indexOf(WorkFileService.workspaceDirName(convId)) >= 0) {
          SessionLogService.close(this.context, convId, true);
          return;
        }
      } catch (e) { return; }
    }
    this.deleteConversationData(convId);
  }

  // 启动清扫: 清掉没有对应会话的工作区目录与会话事件日志。
  // **只在会话存档确实读出来时执行** —— 读失败时列表为空, 拿空列表去扫等于删光用户的工作区。
  private sweepOrphanData(): void {
    if (this.context === null) {
      return;
    }
    if (!StorageManager.conversationsLoadOk()) {
      return;
    }
    let live: string[] = [];
    for (let i: number = 0; i < this.conversations.length; i++) {
      live.push(this.conversations[i].id);
    }
    let protectedIds: string[] = [];
    try { protectedIds = RetainedWorkspaces.protectedIds(this.context); } catch (e) { return; }
    let ws: number = WorkFileService.gcOrphanWorkspaces(this.context, live.concat(protectedIds));
    let logs: number = SessionLogService.gcOrphans(this.context, live);
    if (ws > 0 || logs > 0) {
      console.info('orphan sweep: workspaces=' + ws.toString() + ', sessions=' + logs.toString());
    }
  }

  // 仅在用户启用时于启动后执行；最近消息时间不明的会话不自动删除。
  async runAutomaticStorageCleanup(): Promise<void> {
    if (this.context === null || this.isStreaming || this.isParsing || !StorageManager.conversationsLoadOk()) { return; }
    try {
      if (!await StorageManager.loadBoolean(this.context, StorageCleanupSettings.ENABLED, false)) { return; }
      let days: number = await StorageCleanupSettings.days(this.context);
      let withFiles: boolean = await StorageManager.loadBoolean(this.context, StorageCleanupSettings.WORKSPACES, false);
      await this.cleanStorageConversations(Date.now() - days * 86400000, withFiles);
    } catch (e) { console.error('automatic storage cleanup failed: ' + JSON.stringify(e)); }
  }

  private storageTargetTitle(conv: Conversation): string {
    let title: string = conv.title.trim();
    if (title !== '') { return title; }
    if (conv.mode === Constants.MODE_WORK) { return '工作模式会话'; }
    if (conv.mode === Constants.MODE_INTERACTIVE) { return '交互模式会话'; }
    return '未命名对话';
  }

  // 手动清理页的候选项来自真实会话与现有工作区；locked 项仅供展示，不会被选中或删除。
  storageHistoryTargets(): StorageCleanupTarget[] {
    let result: StorageCleanupTarget[] = [];
    for (let i: number = 0; i < this.conversations.length; i++) {
      let conv: Conversation = this.conversations[i];
      if (conv.id === '') { continue; }
      let timestamps: number[] = [];
      for (let j: number = 0; j < conv.messages.length; j++) {
        timestamps.push(conv.messages[j].timestamp);
      }
      let target: StorageCleanupTarget = new StorageCleanupTarget();
      target.id = conv.id;
      target.title = this.storageTargetTitle(conv);
      target.time = StorageCleanupPolicy.activityAt(conv.createdAt, timestamps);
      target.locked = conv.id === this.currentConversationId || conv.id === this.runningConvId;
      result.push(target);
    }
    result.sort((a: StorageCleanupTarget, b: StorageCleanupTarget): number => {
      if (a.locked !== b.locked) { return a.locked ? -1 : 1; }
      if (a.time !== b.time) { return b.time - a.time; }
      return a.title.localeCompare(b.title);
    });
    return result;
  }

  // 工作区以整组为单位清理；空的活动工作区沿用原规则不列入，独立保留的空工作区仍可清理。
  storageWorkspaceTargets(): StorageCleanupTarget[] {
    if (this.context === null) { return []; }
    let items: Conversation[] = this.conversations.concat(RetainedWorkspaces.list(this.context));
    let seen: Set<string> = new Set<string>();
    let result: StorageCleanupTarget[] = [];
    for (let i: number = 0; i < items.length; i++) {
      let conv: Conversation = items[i];
      let id: string = conv.id;
      if (id === '' || seen.has(id)) { continue; }
      seen.add(id);
      let root: string = WorkFileService.workspaceRoot(this.context, id);
      try { fileIo.lstatSync(root); } catch (e) { continue; }
      let retainedOnly: boolean = !this.conversations.some((item: Conversation): boolean => item.id === id);
      if (!retainedOnly && fileIo.listFileSync(root).length === 0) { continue; }
      let target: StorageCleanupTarget = new StorageCleanupTarget();
      target.id = id;
      target.title = retainedOnly ? '已保留的工作区' : this.storageTargetTitle(conv);
      target.time = WorkFileService.workspaceRootMtime(this.context, id) * 1000;
      result.push(target);
    }
    result.sort((a: StorageCleanupTarget, b: StorageCleanupTarget): number => {
      if (a.time !== b.time) { return b.time - a.time; }
      return a.title.localeCompare(b.title);
    });
    return result;
  }

  // cutoff=0 表示全部历史；当前会话和运行中的会话始终保护。
  // selectedIds 非空时只清理这些 id；自动清理仍传 null，沿用时间规则。
  async cleanStorageConversations(cutoff: number, withFiles: boolean,
    selectedIds: string[] | null = null): Promise<number> {
    if (this.context === null || !StorageManager.conversationsLoadOk()) { return 0; }
    let keep: Conversation[] = [];
    let removed: number = 0;
    let failed: boolean = false;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let conv: Conversation = this.conversations[i];
      let timestamps: number[] = [];
      for (let j: number = 0; j < conv.messages.length; j++) {
        timestamps.push(conv.messages[j].timestamp);
      }
      let eligible: boolean = selectedIds === null ?
        StorageCleanupPolicy.eligible(conv.id, this.currentConversationId, this.runningConvId,
          conv.createdAt, timestamps, cutoff) :
        conv.id !== '' && conv.id !== this.currentConversationId && conv.id !== this.runningConvId &&
          selectedIds.indexOf(conv.id) >= 0;
      if (!eligible) { keep.push(conv); continue; }
      if (!withFiles && !RetainedWorkspaces.retain(this.context, conv)) { failed = true; keep.push(conv); continue; }
      if (withFiles) {
        WorkFileService.deleteWorkspace(this.context, conv.id);
        try {
          if (fileIo.accessSync(WorkFileService.workspaceRoot(this.context, conv.id))) {
            failed = true; keep.push(conv); continue;
          }
        } catch (e) { failed = true; keep.push(conv); continue; }
        RetainedWorkspaces.forget(this.context, conv.id);
      }
      SessionLogService.close(this.context, conv.id, true);
      removed++;
    }
    if (removed > 0) {
      this.conversations = keep;
      await this.persistConversations();
      await this.flushConversations();
      // 再次提交使备份也不再保存已清理的历史。
      await this.flushConversations();
      this.notifyUIChange();
    }
    if (failed) { throw new Error('some conversations could not be cleaned'); }
    return removed;
  }

  async cleanStorageWorkspaces(selectedIds: string[] | null = null): Promise<number> {
    if (this.context === null || this.isStreaming || this.isParsing) { return 0; }
    if (!StorageManager.conversationsLoadOk()) { throw new Error('conversation archive unavailable'); }
    let items: Conversation[] = this.conversations.concat(RetainedWorkspaces.list(this.context));
    let seen: Set<string> = new Set<string>();
    let removed: number = 0;
    for (let i: number = 0; i < items.length; i++) {
      let id: string = items[i].id;
      if (id === '' || seen.has(id)) { continue; }
      seen.add(id);
      if (selectedIds !== null && selectedIds.indexOf(id) < 0) { continue; }
      let root: string = WorkFileService.workspaceRoot(this.context, id);
      let exists: boolean = true;
      try { fileIo.lstatSync(root); } catch (e) {
        if ((e as BusinessError).code !== 13900002) { throw new Error('workspace check failed'); }
        exists = false;
      }
      // 仍有关联对话的空工作区无需删除，避免改变其既有生命周期。
      let retainedOnly: boolean = !this.conversations.some((conv: Conversation): boolean => conv.id === id);
      if (exists && !retainedOnly && fileIo.listFileSync(root).length === 0) { continue; }
      if (exists) {
        WorkFileService.deleteWorkspace(this.context, id);
        try {
          fileIo.lstatSync(root);
          throw new Error('workspace deletion failed');
        } catch (e) {
          if ((e as BusinessError).code !== 13900002) { throw new Error('workspace deletion failed'); }
        }
        removed++;
      }
      // 确认目录已不存在后才移除标记；任何检查失败都保留保护。
      RetainedWorkspaces.forget(this.context, id);
    }
    await this.refreshWorkspace();
    return removed;
  }

  // 删除对话
  async deleteConversation(convId: string): Promise<void> {
    // 正在跑的就是这个会话: 先停。否则删完目录, 循环还会把工具结果写回去,
    // 工作区被"复活"成一个界面上再也看不到的孤儿目录。
    if (this.isStreaming && this.runningConvId === convId) {
      this.stopStreaming();
    }
    // 工作区里还有文件时问一句: 会话记录和工作区文件是一起删的, 而工作区里往往是用户要的交付物。
    // 空工作区(聊天模式/刚建的空会话)不问, 保持"点一下就删干净"的轻快。
    let fileCount: number = this.workspaceEntryCount(convId);
    if (fileCount > 0 && this.context !== null) {
      let confirmed: boolean = await this.confirmDeleteWithWorkspace(fileCount);
      if (!confirmed) {
        return;
      }
    }
    this.deleteConversationData(convId);
    this.conversations = this.conversations.filter((c: Conversation): boolean => c.id !== convId);
    // 立刻把新数组交给合并写: 下面还有 await, 若此时定时器/切后台先触发,
    // latestConversations 仍指向旧数组, 会把刚删的会话又写回磁盘。
    this.persistConversations();
    if (this.currentConversationId === convId) {
      this.currentConversationId = '';
      let draft: Conversation | null = this.findDraftConversation();
      if (draft !== null) {
        this.currentConversationId = draft.id;
      } else if (this.conversations.length > 0) {
        this.currentConversationId = this.conversations[0].id;
      }
      if (this.context !== null && this.currentConversationId !== '') {
        await StorageManager.saveString(this.context, Constants.LS_KEY_CURRENT_CONV_ID, this.currentConversationId);
      }
      LLMProtocol.bindConversationSession(this.currentConversationId);
    }
    this.persistConversations();
    // 立即通知 UI 重建侧栏/抽屉的会话列表投影, 删除后马上从列表消失
    this.notifyUIChange();
  }

  // 抽屉
  toggleDrawer(): void {
    this.drawerOpen = !this.drawerOpen;
  }
  closeDrawer(): void {
    this.drawerOpen = false;
  }
  openDrawer(): void {
    this.drawerOpen = true;
  }

  // 能力调度: 当前交互模式档位(设置页、系统提示词与工具面共用一个来源)
  get interactiveTierInfo(): InteractiveTier {
    return InteractiveTiers.byId(this.interactiveTier);
  }

  get interactiveTierName(): string {
    return InteractiveTiers.nameOf(this.interactiveTier);
  }

  // 设置首页一行的副标题: "轻简 · 最快 · 一句话一张界面"
  get interactiveTierSummary(): string {
    let tier: InteractiveTier = this.interactiveTierInfo;
    return tier.name + ' · ' + tier.tagline;
  }

  // 切换能力调度档位: 校验 → 落盘 → 同步该档位推荐的思考强度 → 刷新界面。
  // 提示词与工具面不在这里重建: AgentLoopService 按档位缓存, 下一轮请求自然取到新档位(旧档缓存保留,
  // 切回去时 KV 缓存前缀还能复用)。思考强度只做"切档时按推荐值设置", 用户之后仍可在模型弹层手动改。
  async setInteractiveTier(id: string): Promise<void> {
    let normalized: string = InteractiveTiers.normalize(id);
    if (normalized === this.interactiveTier) {
      return;
    }
    this.interactiveTier = normalized;
    let tier: InteractiveTier = InteractiveTiers.byId(normalized);
    if (InteractiveTiers.isValidEffort(tier.defaultEffort)) {
      this.interactiveEffort = tier.defaultEffort;
      if (this.context !== null) {
        await StorageManager.saveString(this.context, Constants.LS_KEY_INTERACTIVE_EFFORT, tier.defaultEffort);
      }
    }
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_INTERACTIVE_TIER, normalized);
    }
    this.notifyUIChange();
  }

  // 设置页/详情页展示用: 当前档位详情
  get interactiveTierDescription(): string {
    return this.interactiveTierInfo.description;
  }

  // 思考/联网开关
  async setThinkingEnabled(enabled: boolean): Promise<void> {
    this.thinkingEnabled = enabled;
    if (this.context !== null) {
      await StorageManager.saveBoolean(this.context, Constants.LS_KEY_THINKING_ENABLED, enabled);
    }
  }

  // 推理强度选择: 两个模式各有各的档位集合, 校验后写入对应字段并各自持久化。
  //   工作模式: 'max' / 'high' / 'low'
  //   交互模式: 'high' / 'low' / 'off'(关闭)
  async setReasoningEffort(effort: string): Promise<void> {
    if (this.interactiveMode) {
      if (effort !== 'high' && effort !== 'low' && effort !== 'off') {
        return;
      }
      this.interactiveEffort = effort;
      if (this.context !== null) {
        await StorageManager.saveString(this.context, Constants.LS_KEY_INTERACTIVE_EFFORT, effort);
      }
      return;
    }
    if (effort !== 'max' && effort !== 'high' && effort !== 'low') {
      return;
    }
    this.reasoningEffort = effort;
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_REASONING_EFFORT, effort);
    }
  }

  // ===== Agent Loop 的思考参数(按模式取值) =====
  // 弹层里当前该高亮哪一档
  get loopEffort(): string {
    return this.interactiveMode ? this.interactiveEffort : this.reasoningEffort;
  }

  // 下发请求的强度值: 交互模式选「关闭」时思考已经关掉了, 强度退回 'low'
  // (部分服务端即使 thinking=disabled 也会校验 reasoning_effort 的取值合法性)
  get loopEffortForRequest(): string {
    if (this.interactiveMode) {
      return this.interactiveEffort === 'off' ? 'low' : this.interactiveEffort;
    }
    return this.reasoningEffort;
  }

  // 下发请求的思考开关: 两个模式都强制开启, 只有交互模式选「关闭」时才是 false
  get loopThinkingEnabled(): boolean {
    if (this.interactiveMode) {
      return this.interactiveEffort !== 'off';
    }
    return this.thinkingEnabled;
  }

  // 智能体深度思考默认值：按名称匹配（效率模式默认关、轻简模式默认关、专家模式默认开）。
  // 以名称匹配而非 id，便于将来改名；默认值调整也只需改这里。
  private defaultThinkingForAgent(agent: Agent | null): boolean | null {
    if (agent === null) {
      return null;
    }
    if (agent.name === '效率模式') return false;
    if (agent.name === '轻简模式') return false;
    if (agent.name === '专家模式') return true;
    return null;
  }

  // 新建对话/启动时按当前智能体重置深度思考开关（含持久化）
  private async applyAgentThinkingDefault(): Promise<void> {
    let def: boolean | null = this.defaultThinkingForAgent(this.currentAgent);
    if (def !== null) {
      this.thinkingEnabled = def;
      if (this.context !== null) {
        await StorageManager.saveBoolean(this.context, Constants.LS_KEY_THINKING_ENABLED, def);
      }
    }
  }

  async setWebSearchEnabled(enabled: boolean): Promise<void> {
    this.webSearchEnabled = enabled;
    if (this.context !== null) {
      await StorageManager.saveBoolean(this.context, Constants.LS_KEY_WEB_SEARCH_ENABLED, enabled);
    }
  }

  // ===== 个性化指令(设置页维护; 按生效范围拼进系统提示词末尾) =====

  // 当前全部条目(设置页/编辑页读取快照; 不改内存对象)
  listPersonalInstructions(): PersonalInstruction[] {
    return this.personalInstructions.slice();
  }

  personalInstructionById(id: string): PersonalInstruction | null {
    let index: number = PersonalInstruction.indexOfId(this.personalInstructions, id);
    return index >= 0 ? this.personalInstructions[index] : null;
  }

  // 新建或更新一条(id 命中则原位替换, 否则追加到末尾), 落盘后通知界面刷新
  async savePersonalInstruction(item: PersonalInstruction): Promise<void> {
    let index: number = PersonalInstruction.indexOfId(this.personalInstructions, item.id);
    if (index >= 0) {
      this.personalInstructions[index] = item;
    } else {
      this.personalInstructions.push(item);
    }
    this.personalInstructions = this.personalInstructions.slice();
    if (this.context !== null) {
      await PersonalInstructionStore.save(this.context, this.personalInstructions);
    }
    this.notifyUIChange();
  }

  // 删除一条; 返回是否真的删到了(设置页据此提示)
  async deletePersonalInstruction(id: string): Promise<boolean> {
    let index: number = PersonalInstruction.indexOfId(this.personalInstructions, id);
    if (index < 0) {
      return false;
    }
    this.personalInstructions.splice(index, 1);
    this.personalInstructions = this.personalInstructions.slice();
    if (this.context !== null) {
      await PersonalInstructionStore.save(this.context, this.personalInstructions);
    }
    this.notifyUIChange();
    return true;
  }

  // 开启/关闭某一条; 内容与生效范围保持不变, 只切换是否拼进提示词
  async setPersonalInstructionEnabled(id: string, enabled: boolean): Promise<boolean> {
    let index: number = PersonalInstruction.indexOfId(this.personalInstructions, id);
    if (index < 0) {
      return false;
    }
    let current: PersonalInstruction = this.personalInstructions[index];
    if (current.enabled === enabled) {
      return true;
    }
    let next: PersonalInstruction = new PersonalInstruction();
    next.id = current.id;
    next.name = current.name;
    next.content = current.content;
    next.scopes = current.scopes.slice();
    next.updatedAt = current.updatedAt;
    next.enabled = enabled;
    this.personalInstructions[index] = next;
    this.personalInstructions = this.personalInstructions.slice();
    if (this.context !== null) {
      await PersonalInstructionStore.save(this.context, this.personalInstructions);
    }
    this.notifyUIChange();
    return true;
  }

  // 聊天引擎列表(排除交互/工作两个虚拟项): 编辑页的「聊天引擎」范围分组用
  chatEngines(): Agent[] {
    let out: Agent[] = [];
    for (let i: number = 0; i < this.agents.length; i++) {
      let id: string = this.agents[i].id;
      if (id !== Constants.WORK_AGENT_ID && id !== Constants.INTERACTIVE_AGENT_ID) {
        out.push(this.agents[i]);
      }
    }
    return out;
  }

  // 生效范围的可读名: 两个模式有固定中文名, 聊天引擎取智能体名, 未登记的旧值原样显示
  personalScopeLabel(scope: string): string {
    let fixed: string = PersonalInstructionPrompt.fixedScopeLabel(scope);
    if (fixed !== '') {
      return fixed;
    }
    for (let i: number = 0; i < this.agents.length; i++) {
      if (this.agents[i].id === scope) {
        return this.agents[i].name;
      }
    }
    return scope;
  }

  // 列表副标题: 本条指令的生效范围摘要
  personalScopeSummary(item: PersonalInstruction): string {
    if (item.scopes.length === 0) {
      return '未设置生效范围';
    }
    let labels: string[] = [];
    for (let i: number = 0; i < item.scopes.length; i++) {
      labels.push(this.personalScopeLabel(item.scopes[i]));
    }
    return labels.join('、');
  }

  // 某条指令生效时, 它在系统提示词末尾贡献的段落; 无条目生效返回空串
  private personalPromptSection(scope: string): string {
    return PersonalInstructionPrompt.section(scope, this.personalInstructions);
  }

  // 工作/交互模式的系统提示词: 原有提示词 + 本模式生效的个性化指令
  private modeSystemPrompt(mode: string): string {
    let base: string = AgentLoopService.buildWorkSystemPromptFor(mode, this.interactiveTier);
    let scope: string = mode === Constants.MODE_INTERACTIVE ?
      PersonalInstructionPrompt.SCOPE_INTERACTIVE : PersonalInstructionPrompt.SCOPE_WORK;
    return PersonalInstructionPrompt.appendSection(base, this.personalPromptSection(scope));
  }

  // 聊天模式的请求智能体: 复制一份并把当前引擎生效的个性化指令拼进 systemPrompt。
  // 不原地改 this.currentAgent, 避免把偏好写进会话状态/下次切引擎时串味。
  private agentWithPersonalInstructions(agent: Agent | null): Agent | null {
    if (agent === null) {
      return null;
    }
    let section: string = this.personalPromptSection(agent.id);
    if (section === '') {
      return agent;
    }
    let copy: Agent = Agent.of(agent.id, agent.name, agent.description, agent.category,
      agent.promptFile, '');
    copy.shortDescription = agent.shortDescription;
    copy.icon = agent.icon;
    copy.systemPrompt = PersonalInstructionPrompt.appendSection(agent.systemPrompt, section);
    return copy;
  }

  // ===== 工作模式 (Agent Loop + 沙箱工作区) =====

  // 工作模式虚拟智能体(与 agents.json 智能体平行展示)
  private buildWorkAgent(): Agent {
    let agent: Agent = Agent.of(Constants.WORK_AGENT_ID, '工作模式',
      'Agent Loop 工作台: 自动调用工具、读写沙箱工作区文件, 完成复杂长程任务', '系统', '', '');
    agent.shortDescription = 'Guncat Harness';
    agent.icon = '';
    return agent;
  }

  // 交互模式虚拟智能体(Intelligent UI): 与工作模式共用 Agent Loop, 但回答交付为可交互界面
  private buildInteractiveAgent(): Agent {
    let agent: Agent = Agent.of(Constants.INTERACTIVE_AGENT_ID, '交互模式',
      'Intelligent UI 交互台: 每一轮回答都交付成一个原生可操作界面——图表 / 表格 / 卡片 / 表单, ' +
      '拖动参数即时重算, 需要换算法时点按钮让助手重新生成', '系统', '', '');
    agent.shortDescription = 'Guncat Canvas';
    agent.icon = '';
    return agent;
  }

  // 进入/退出交互模式: 即切换到/切离 interactive 虚拟智能体。
  // 进入时走 selectAgentForNewConversation —— 胶囊换挡落在"新建对话"上, 不会被带进该模式的历史会话;
  // 退出时仍回到最近聊天智能体的最新会话。
  async setInteractiveMode(enabled: boolean): Promise<void> {
    let conv: Conversation | null = this.currentConversation;
    if ((enabled && this.interactiveMode && conv !== null && conv.messages.length === 0) ||
      (!enabled && !this.interactiveMode)) {
      return;
    }
    if (this.isStreaming || this.isParsing) {
      promptAction.showToast({ message: '请等待当前任务完成后再切换模式', duration: 2000 });
      return;
    }
    // 进入模式总是回到唯一草稿并改待定状态; 退出仍回到最近聊天智能体的最新会话。
    if (enabled) {
      await this.openDraftForAgent(Constants.INTERACTIVE_AGENT_ID);
    } else if (this.lastChatAgentId !== '') {
      await this.selectAgent(this.lastChatAgentId);
    }
    this.notifyUIChange();
  }

  // 进入/退出工作模式: 即切换到/切离 work 虚拟智能体。
  // 进入时走 selectAgentForNewConversation —— 胶囊换挡落在"新建对话"上, 不会被带进该模式的历史会话;
  // 退出时仍回到最近聊天智能体的最新会话。
  async setWorkMode(enabled: boolean): Promise<void> {
    let conv: Conversation | null = this.currentConversation;
    if ((enabled && this.workMode && conv !== null && conv.messages.length === 0) ||
      (!enabled && !this.workMode)) {
      return;
    }
    if (this.isStreaming || this.isParsing) {
      promptAction.showToast({ message: '请等待当前任务完成后再切换模式', duration: 2000 });
      return;
    }
    // 进入模式总是回到唯一草稿并改待定状态; 退出仍回到最近聊天智能体的最新会话。
    if (enabled) {
      await this.openDraftForAgent(Constants.WORK_AGENT_ID);
    } else if (this.lastChatAgentId !== '') {
      await this.selectAgent(this.lastChatAgentId);
    }
    this.notifyUIChange();
  }

  // 刷新当前 Agent Loop 会话(工作/交互模式)的文件列表(其他会话为空)
  async refreshWorkspace(force: boolean = false): Promise<void> {
    if (this.context === null) {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null ||
      (conv.mode !== Constants.MODE_WORK && conv.mode !== Constants.MODE_INTERACTIVE)) {
      return;
    }
    const now: number = Date.now();
    if (!force && this.workspaceFiles.length > 0 && now - this.lastWorkspaceRefreshAt < 300) {
      return;
    }
    this.lastWorkspaceRefreshAt = now;
    this.workspaceLoading = true;
    let items: WorkspaceFileInfo[] = WorkFileService.listWorkspace(this.context, conv.id);
    this.workspaceFiles = items;
    this.workspaceLoading = false;
    this.notifyUIChange();
  }

  // 会话列表的轻量投影(侧栏/抽屉用, 避免 @Prop 深拷贝全部消息)
  getConversationListItems(): ConversationListItem[] {
    let items: ConversationListItem[] = [];
    let draft: ConversationListItem | null = null;
    let draftCreatedAt: number = 0;
    for (let i: number = 0; i < this.conversations.length; i++) {
      let c: Conversation = this.conversations[i];
      let item: ConversationListItem = new ConversationListItem();
      item.id = c.id;
      item.title = c.title;
      item.agentId = c.agentId;
      item.mode = c.mode;
      item.isDraft = c.messages.length === 0;
      if (item.isDraft) {
        if (draft === null || c.createdAt > draftCreatedAt) {
          draft = item;
          draftCreatedAt = c.createdAt;
        }
      } else {
        items.push(item);
      }
    }
    if (draft !== null) {
      items.unshift(draft);
    }
    return items;
  }

  // 从系统选择器上传文件到工作区根目录(重名自动追加序号)
  // 工作模式与交互模式共用同一个沙箱工作区, 门禁必须用 agentLoopMode:
  // 之前写的是 workMode, 交互模式下点"上传"会在这里静默返回 —— 按钮看起来完全没反应。
  async uploadToWorkspace(): Promise<void> {
    if (this.context === null || !this.agentLoopMode) {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    promptAction.showToast({ message: '请在选择器中挑选要加入工作区的文件', duration: 1500 });
    let files: PickedFile[] = [];
    try {
      files = await FileService.pickFiles();
    } catch (e) {
      promptAction.showToast({ message: '文件选择失败: ' + (e as Error).message, duration: 2000 });
      return;
    }
    if (files.length === 0) {
      return;
    }
    let saved: string[] = WorkFileService.savePickedFiles(this.context, conv.id, files);
    if (saved.length === 0) {
      promptAction.showToast({ message: '文件保存失败', duration: 2000 });
      return;
    }
    for (let i: number = 0; i < saved.length; i++) {
      this.workspaceJustAdded.push(saved[i]);
    }
    await this.refreshWorkspace(true);
    promptAction.showToast({ message: saved.length.toString() + ' 个文件已加入工作区', duration: 2000 });
  }

  // ===== 系统分享 / 拍照暂存文件 → 工作区 =====
  //
  // 交接口径(工作模式与交互模式一致, 由 agentLoopMode 判断):
  //   - 拍照 / 工作区上传: 只落工作区, 从不进附件区(交互模式此前会落到附件区再当附件发给模型);
  //   - 系统分享: 任意文件按 URI 直接写进工作区, 只有图片另暂存一份附件作为切回聊天模式的退路;
  //     若分享到达时不在 Agent Loop 模式(还没有工作区可用), 就先暂存, 等真正发送时再补写 ——
  //     见 sendMessage 里对 pendingFiles 的兜底同步。
  //   附件区在工作/交互模式里**只作为暂存**, 不再送到模型: 那两个模式的模型入口是工作区。
  //
  // 同一份来源(会话 + uri)只落盘一次: 分享到达时同步过、发送前又兜底同步一次, 不能变成两份副本。

  // 把已经读进内存的来源文件写进当前会话的工作区, 返回每个文件在工作区里的文件名
  // (此前已同步过的直接复用记录, 不重复落盘; 写入失败的文件名记为空串)
  private syncPickedFilesToWorkspace(conv: Conversation, files: PickedFile[]): string[] {
    let out: string[] = [];
    if (this.context === null) {
      return out;
    }
    for (let i: number = 0; i < files.length; i++) {
      let file: PickedFile = files[i];
      let source: string = file.uri !== '' ? file.uri : file.name;
      let key: string = conv.id + '\n' + source;
      let known: string | undefined = this.workspaceSyncedSources.get(key);
      if (known !== undefined && known !== '') {
        out.push(known);
        continue;
      }
      let name: string = WorkFileService.savePickedFile(this.context, conv.id, file);
      if (name === '') {
        out.push('');
        continue;
      }
      this.workspaceSyncedSources.set(key, name);
      this.workspaceJustAdded.push(name);
      out.push(name);
    }
    return out;
  }

  // 把"等待发送区"里尚未落盘的文件补写进工作区(发送前的兜底同步)。
  // 场景: 分享到达时还在聊天模式(只暂存), 用户随后切到交互/工作模式并直接发送 ——
  // 不补这一次, 文件就只当附件飞给模型, 工作区里什么都没有(用户看到的"同步过但工作区丢了")。
  private syncStagedFilesToWorkspace(conv: Conversation, items: FileItem[]): WorkspaceSyncOutcome {
    let outcome: WorkspaceSyncOutcome = new WorkspaceSyncOutcome();
    if (this.context === null) {
      return outcome;
    }
    for (let i: number = 0; i < items.length; i++) {
      let item: FileItem = items[i];
      let buf: ArrayBuffer | undefined = this.fileBuffers.get(item.id);
      if (buf === undefined) {
        outcome.failedIds.push(item.id);
        continue;
      }
      let picked: PickedFile = {
        name: item.name,
        uri: item.uri,
        fileType: item.type,
        size: buf.byteLength,
        buffer: buf
      };
      let names: string[] = this.syncPickedFilesToWorkspace(conv, [picked]);
      let name: string = names.length > 0 ? names[0] : '';
      if (name === '') {
        outcome.failedIds.push(item.id);
      } else {
        outcome.savedNames.push(name);
      }
    }
    return outcome;
  }

  // 只保留指定文件的内存缓冲(其余释放): 发送后 pendingFiles 里可能还留着写盘失败的文件,
  // 它们的 buffer 必须跟着留下, 否则下次发送既补不了工作区、也发不出去。
  private keepBuffersFor(items: FileItem[]): Map<string, ArrayBuffer> {
    let kept: Map<string, ArrayBuffer> = new Map();
    for (let i: number = 0; i < items.length; i++) {
      let buf: ArrayBuffer | undefined = this.fileBuffers.get(items[i].id);
      if (buf !== undefined) {
        kept.set(items[i].id, buf);
      }
    }
    return kept;
  }

  // 工作区里的条目数(文件 + 目录), 删除会话时用来判断"要不要先问一句"
  private workspaceEntryCount(convId: string): number {
    if (this.context === null || convId === '') {
      return 0;
    }
    return WorkFileService.listWorkspace(this.context, convId).length;
  }

  // 详情面板"最近一轮费用": DeepSeek 显示人民币估算, OpenCode 显示美元额度/成本。
  private static formatUsageCost(s: UsageSnapshot): string {
    if (s.costCny > 0) {
      if (s.costCny < 0.01) {
        return '¥' + s.costCny.toFixed(4);
      }
      return '¥' + s.costCny.toFixed(3);
    }
    let usd: number = s.costUsd > 0 ? s.costUsd : s.listCostUsd;
    if (usd > 0) {
      if (usd < 0.01) {
        return '$' + usd.toFixed(4);
      }
      return '$' + usd.toFixed(3);
    }
    if (s.allowanceUsd > 0) {
      return '$' + s.allowanceUsd.toFixed(3);
    }
    return '—';
  }

  // 删除会话且工作区非空时的人工确认: 说清"会话记录与工作区文件一起删、不可恢复"。
  // 弹窗不可用/用户取消一律按"不删"处理(fail-closed)。
  private async confirmDeleteWithWorkspace(count: number): Promise<boolean> {
    try {
      let res: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
        title: '删除会话',
        message: '该会话的工作区里还有 ' + count.toString() +
          ' 个文件/目录。删除会话会一并删除这些文件，且不可恢复。确定继续吗？',
        buttons: [
          { text: '取消', color: '#6B7280' },
          { text: '删除', color: '#E05252' }
        ]
      });
      return res.index === 1;
    } catch (e) {
      return false;
    }
  }

  // 文件名是否图片(工作区里新到的图片要在消息里点一句"用 view_image 看", 否则模型只看文件树容易忽略)
  private isImageFileName(name: string): boolean {
    let lower: string = name.toLowerCase();
    return lower.endsWith('.jpg') || lower.endsWith('.jpeg') || lower.endsWith('.png') ||
      lower.endsWith('.webp') || lower.endsWith('.gif') || lower.endsWith('.bmp');
  }

  private hasImageFileName(names: string[]): boolean {
    for (let i: number = 0; i < names.length; i++) {
      if (this.isImageFileName(names[i])) {
        return true;
      }
    }
    return false;
  }

  // 把整个工作区打包为 zip 并通过系统保存面板导出, 返回文件名
  async exportWorkspaceZip(): Promise<string> {
    if (this.context === null) {
      throw new Error('上下文未初始化');
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      throw new Error('当前没有工作会话');
    }
    let bytes: Uint8Array = WorkFileService.zipWorkspace(this.context, conv.id);
    return WorkFileService.saveZipViaPicker(this.context, bytes);
  }

  // 清空工作区(带确认弹窗)
  async clearWorkspace(): Promise<void> {
    if (this.context === null) {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    try {
      let res: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
        title: '清空工作区',
        message: '将删除工作区中的全部文件, 该操作不可恢复。确定继续吗?',
        buttons: [
          { text: '取消', color: '#6B7280' },
          { text: '清空', color: '#E05252' }
        ]
      });
      if (res.index !== 1) {
        return;
      }
    } catch (e) {
      // 用户取消或弹窗不可用
      return;
    }
    WorkFileService.deleteWorkspace(this.context, conv.id);
    WorkFileService.ensureWorkspace(this.context, conv.id);
    this.workspaceJustAdded = [];
    await this.refreshWorkspace(true);
    promptAction.showToast({ message: '工作区已清空', duration: 2000 });
  }

  // 删除工作区中的单个文件/目录
  async deleteWorkspaceFile(path: string): Promise<void> {
    if (this.context === null) {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    let removed: boolean = WorkFileService.removePath(this.context, conv.id, path);
    if (removed) {
      this.workspaceJustAdded = this.workspaceJustAdded.filter((n: string): boolean => n !== path);
      await this.refreshWorkspace(true);
    }
  }

  // 就地预览工作区文件: 使用系统 Preview Kit 的预览弹窗, 不暴露路径/压缩包/格式选择
  async previewWorkspaceFile(rel: string): Promise<void> {
    if (this.context === null) {
      promptAction.showToast({ message: '上下文未初始化', duration: 1500 });
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      promptAction.showToast({ message: '当前没有工作会话', duration: 1500 });
      return;
    }
    let root: string = WorkFileService.workspaceRoot(this.context, conv.id);
    let abs: string | null = WorkFileService.resolveSafe(root, rel);
    if (abs === null || !fileIo.accessSync(abs) || fileIo.statSync(abs).isDirectory()) {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      return;
    }
    let uri: string = fileUri.getUriFromPath(abs);
    let baseName: string = rel.substring(rel.lastIndexOf('/') + 1);
    try {
      let supported: boolean = await filePreview.canPreview(this.context, uri);
      if (!supported) {
        // 系统预览不支持该格式: 直接拉起系统“打开方式”选择框
        await this.openWorkspaceFileWithOtherApp(rel);
        return;
      }
      await filePreview.openPreview(this.context, {
        title: baseName,
        uri: uri,
        mimeType: FileService.guessTypeByName(rel)
      });
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({ message: '预览失败: ' + (err.message !== undefined ? err.message : String(e)), duration: 2000 });
    }
  }

  // 用其他应用打开工作区文件: 通过隐式 Want 强制展示系统“打开方式”选择框
  async openWorkspaceFileWithOtherApp(rel: string): Promise<void> {
    if (this.context === null) {
      promptAction.showToast({ message: '上下文未初始化', duration: 1500 });
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      promptAction.showToast({ message: '当前没有工作会话', duration: 1500 });
      return;
    }
    let root: string = WorkFileService.workspaceRoot(ctx, conv.id);
    let abs: string | null = WorkFileService.resolveSafe(root, rel);
    if (abs === null || !fileIo.accessSync(abs) || fileIo.statSync(abs).isDirectory()) {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      return;
    }
    let uri: string = fileUri.getUriFromPath(abs);
    // type 推荐使用 UTD 类型，且必须与 uri 文件类型一致，否则系统可能匹配不到应用
    let dot: number = rel.lastIndexOf('.');
    let ext: string = dot >= 0 ? rel.substring(dot) : '';
    let utd: string = ext !== '' ?
      uniformTypeDescriptor.getUniformDataTypeByFilenameExtension(ext) : 'general.file';
    if (utd === '') {
      utd = 'general.file';
    }
    let want: Want = {
      action: 'ohos.want.action.viewData',
      uri: uri,
      type: utd,
      // 授权目标应用读写该文件（与官方示例一致）
      flags: wantConstant.Flags.FLAG_AUTH_WRITE_URI_PERMISSION |
        wantConstant.Flags.FLAG_AUTH_READ_URI_PERMISSION,
      parameters: {
        // 携带文件 URI 流，值必须为 string 类型的 URI 数组
        'ability.params.stream': [uri],
        // 强制展示文件打开方式选择弹框，避免直接拉起默认的文件预览应用
        'ohos.ability.params.showDefaultPicker': true
      }
    };
    try {
      await ctx.startAbility(want);
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({ message: '未找到可打开该文件的应用', duration: 2000 });
      console.error(`openWorkspaceFileWithOtherApp failed: ${err.message !== undefined ? err.message : String(e)}`);
    }
  }

  // 一键分享工作区原始文件: 直接拉起系统分享面板, 不要求用户选路径/打包/格式
  async shareWorkspaceFile(rel: string): Promise<void> {
    if (this.context === null) {
      promptAction.showToast({ message: '上下文未初始化', duration: 1500 });
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      promptAction.showToast({ message: '当前没有工作会话', duration: 1500 });
      return;
    }
    let root: string = WorkFileService.workspaceRoot(this.context, conv.id);
    let abs: string | null = WorkFileService.resolveSafe(root, rel);
    let stat: fileIo.Stat | null = null;
    if (abs !== null) {
      try {
        stat = await fileIo.stat(abs);
      } catch (e) {
        // 文件可能已被删除。
      }
    }
    if (abs === null || stat === null || stat.isDirectory()) {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      return;
    }
    // 分享属于"生成合成内容导出/下载": 文本类文件在临时副本里补显式标识,
    // 不改动工作区里的原始文件。Office/SVG 在生成时已写入标识。
    let shareAbs: string = await this.buildAigcShareCopy(rel, abs, stat.size);
    if (this.currentConversationId !== conv.id) {
      if (shareAbs !== abs) {
        try {
          await fileIo.unlink(shareAbs);
        } catch (e) {
          // 清理临时文件失败不应中断会话切换。
        }
      }
      return;
    }
    let uri: string = fileUri.getUriFromPath(shareAbs);
    let baseName: string = rel.substring(rel.lastIndexOf('/') + 1);
    let dot: number = rel.lastIndexOf('.');
    let ext: string = dot >= 0 ? rel.substring(dot) : '';
    let utd: string = ext !== '' ?
      uniformTypeDescriptor.getUniformDataTypeByFilenameExtension(ext) : 'general.file';
    try {
      let data: systemShare.SharedData = new systemShare.SharedData({
        utd: utd,
        uri: uri,
        title: baseName
      });
      let controller: systemShare.ShareController = new systemShare.ShareController(data);
      await controller.show(this.context, { selectionMode: systemShare.SelectionMode.SINGLE });
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({ message: '分享失败: ' + (err.message !== undefined ? err.message : String(e)), duration: 2000 });
    }
  }

  // 分享前生成带显式标识的临时副本(md/txt/svg); 其他格式原样返回。
  // 只写 cacheDir, 不触碰工作区原文件; 失败时回退原文件, 保证分享可用。
  // 「AI生成标识」关闭时直接分享原文件, 不生成带标识副本。
  private async buildAigcShareCopy(rel: string, abs: string, size: number): Promise<string> {
    if (this.context === null || !AigcMark.isEnabled() || size > 4 * 1024 * 1024) {
      return abs;
    }
    let lower: string = rel.toLowerCase();
    if (!lower.endsWith('.md') && !lower.endsWith('.txt') && !lower.endsWith('.svg') &&
      !lower.endsWith('.html') && !lower.endsWith('.htm')) {
      return abs;
    }
    let incompleteCopy: string | null = null;
    try {
      // 多读一个字节，区分完整文件和刚好填满旧大小的截断副本。
      let buf: ArrayBuffer = new ArrayBuffer(size + 1);
      let source: fileIo.File = await fileIo.open(abs, fileIo.OpenMode.READ_ONLY);
      try {
        if ((await fileIo.read(source.fd, buf)) !== size) {
          return abs;
        }
      } finally {
        await fileIo.close(source);
      }
      let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
      let text: string = decoder.decodeToString(new Uint8Array(buf, 0, size), { stream: false });
      let marked: string = text;
      if (lower.endsWith('.md')) {
        marked = AigcMark.stampMarkdown(text);
      } else if (lower.endsWith('.txt')) {
        marked = AigcMark.stampPlainText(text);
      } else if (lower.endsWith('.html') || lower.endsWith('.htm')) {
        marked = AigcMark.stampHtml(text);
      } else {
        marked = AigcMark.stampSvg(text, AigcMark.newProduceId());
      }
      if (marked === text) {
        return abs;
      }
      let dir: string = this.context.cacheDir + '/aigc_share';
      if (!(await fileIo.access(dir))) {
        try {
          await fileIo.mkdir(dir, true);
        } catch (e) {
          // 并发分享时目录可能已由另一个任务建好。
          if (!(await fileIo.access(dir))) {
            return abs;
          }
        }
      }
      let name: string = rel.substring(rel.lastIndexOf('/') + 1);
      let out: string = dir + '/' + AigcMark.newProduceId() + '_' + name;
      let encoder: util.TextEncoder = new util.TextEncoder();
      let bytes: Uint8Array = encoder.encode(marked);
      let file: fileIo.File = await fileIo.open(out,
        fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
      incompleteCopy = out;
      try {
        let buffer: ArrayBuffer = bytes.buffer as ArrayBuffer;
        if (bytes.byteOffset !== 0 || bytes.byteLength !== buffer.byteLength) {
          buffer = bytes.slice().buffer as ArrayBuffer;
        }
        if ((await fileIo.write(file.fd, buffer)) !== buffer.byteLength) {
          return abs;
        }
      } finally {
        await fileIo.close(file);
      }
      incompleteCopy = null;
      return out;
    } catch (e) {
      return abs;
    } finally {
      if (incompleteCopy !== null) {
        try {
          await fileIo.unlink(incompleteCopy);
        } catch (e) {
          // 清理失败不应妨碍分享原文件。
        }
      }
    }
  }

  // 设置页「AI生成标识」开关: 立即更新运行期标志/界面角标/Python 配置, 再落盘。
  async setAigcMarkEnabled(enabled: boolean): Promise<void> {
    this.aigcMarkEnabled = enabled;
    AigcMark.setEnabled(enabled);
    AppStorage.setOrCreate<boolean>('aigcMarkEnabled', enabled);
    this.notifyUIChange();
    if (this.context !== null) {
      PythonService.writeAigcMarkConfig(this.context, enabled);
      await StorageManager.saveBoolean(this.context, Constants.LS_KEY_AIGC_MARK_ENABLED, enabled);
    }
  }

  async setAutoReadEnabled(enabled: boolean): Promise<void> {
    this.autoReadEnabled = enabled;
    if (this.context !== null) {
      await StorageManager.saveBoolean(this.context, Constants.LS_KEY_AUTO_READ_ENABLED, enabled);
    }
    if (!enabled) {
      await this.onStopReading();
    }
    this.notifyUIChange();
  }

  get currentApiProfile(): ApiProfile | null {
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === this.currentApiProfileId) {
        return this.apiProfiles[i];
      }
    }
    return null;
  }

  get currentApiProfileIndex(): number {
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === this.currentApiProfileId) {
        return i;
      }
    }
    return 0;
  }

  async selectApiProfile(profileId: string): Promise<void> {
    if (this.isStreaming) {
      return;
    }
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === profileId) {
        this.applyApiProfile(this.apiProfiles[i]);
        if (this.context !== null) {
          await StorageManager.saveString(
            this.context, Constants.LS_KEY_CURRENT_API_PROFILE_ID, profileId);
        }
        this.notifyUIChange();
        return;
      }
    }
  }

  async addApiProfile(): Promise<void> {
    let profile: ApiProfile = ApiProfile.create(`新配置 ${this.apiProfiles.length + 1}`);
    this.apiProfiles.push(profile);
    this.applyApiProfile(profile);
    await this.persistApiProfiles();
    this.notifyUIChange();
  }

  // 删除一套配置(带确认弹窗): 内置方案(默认配置 / 预置方案)不可删, 只删用户自己新建的
  async deleteApiProfile(profileId: string): Promise<boolean> {
    if (this.isStreaming) {
      return false;
    }
    let index: number = -1;
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === profileId) {
        index = i;
        break;
      }
    }
    if (index < 0) {
      return false;
    }
    let target: ApiProfile = this.apiProfiles[index];
    if (target.builtin) {
      promptAction.showToast({ message: '默认配置与预置方案不可删除', duration: 2000 });
      return false;
    }
    if (this.apiProfiles.length <= 1) {
      promptAction.showToast({ message: '至少保留一套配置', duration: 2000 });
      return false;
    }
    try {
      let res: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
        title: '删除配置',
        message: '确定删除「' + target.name + '」吗？该操作不可恢复。',
        buttons: [
          { text: '取消', color: '#6B7280' },
          { text: '删除', color: '#E05252' }
        ]
      });
      if (res.index !== 1) {
        return false;
      }
    } catch (e) {
      // 用户取消或弹窗不可用
      return false;
    }
    let wasCurrent: boolean = target.id === this.currentApiProfileId;
    this.apiProfiles.splice(index, 1);
    if (wasCurrent && this.apiProfiles.length > 0) {
      // 落到相邻的一套(优先前一套), 保证始终有一个可用的当前配置
      let nextIndex: number = index > 0 ? index - 1 : 0;
      this.applyApiProfile(this.apiProfiles[nextIndex]);
    }
    await this.persistApiProfiles();
    this.notifyUIChange();
    promptAction.showToast({ message: '配置已删除', duration: 2000 });
    return true;
  }

  // 模型选择器按"方案 + 模型"逐项选择: 切换方案并把当前模型落到点中的那个
  async selectApiProfileModel(profileId: string, model: string): Promise<void> {
    if (this.isStreaming) {
      return;
    }
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id !== profileId) {
        continue;
      }
      let profile: ApiProfile = this.apiProfiles[i];
      let target: string = model.trim();
      profile.apiConfig.models = ApiConfig.normalizeModels(profile.apiConfig.models, target);
      if (target !== '') {
        profile.apiConfig.model = target;
      }
      this.applyApiProfile(profile);
      // 模型是选择器里的可持久化状态, 选完要落盘, 下次启动保持同一模型
      await this.persistApiProfiles();
      this.notifyUIChange();
      return;
    }
  }

  async saveCurrentApiProfile(
    name: string,
    apiConfig: ApiConfig,
    multimodalConfig: MultimodalConfig
  ): Promise<void> {
    await this.saveApiProfile(this.currentApiProfileId, name, apiConfig, multimodalConfig);
  }

  // 按方案 id 保存: 设置页的自动保存可能在用户已经切到别的方案之后才落盘,
  // 不能依赖"当前方案"指针, 否则会把旧草稿写进新方案。找不到方案(已删除)时静默跳过。
  async saveApiProfile(
    profileId: string,
    name: string,
    apiConfig: ApiConfig,
    multimodalConfig: MultimodalConfig
  ): Promise<void> {
    let profile: ApiProfile | null = null;
    for (let i: number = 0; i < this.apiProfiles.length; i++) {
      if (this.apiProfiles[i].id === profileId) {
        profile = this.apiProfiles[i];
        break;
      }
    }
    if (profile === null) {
      return;
    }
    profile.name = name.trim() !== '' ? name.trim() : '未命名配置';
    profile.apiConfig = apiConfig;
    profile.multimodalConfig = multimodalConfig;
    let isCurrent: boolean = profile.id === this.currentApiProfileId;
    if (isCurrent) {
      this.applyApiProfile(profile);
    }
    // 只写方案列表, 不碰"当前方案 id": 自动保存可能在用户切方案之后才执行,
    // 当前 id 由 selectApiProfile / addApiProfile / deleteApiProfile 统一维护。
    if (this.context !== null) {
      await StorageManager.saveApiProfiles(this.context, this.apiProfiles);
    }
    // 旧键只跟随当前方案, 后台保存非当前方案时不能覆盖它, 便于降级到旧版本应用。
    if (isCurrent && this.context !== null) {
      await StorageManager.saveApiConfig(this.context, apiConfig);
      await StorageManager.saveMultimodalConfig(this.context, multimodalConfig);
    }
    if (isCurrent) {
      this.notifyUIChange();
    }
  }

  private applyApiProfile(profile: ApiProfile): void {
    this.currentApiProfileId = profile.id;
    this.apiConfig = profile.apiConfig;
    this.multimodalConfig = profile.multimodalConfig;
  }

  // 保存本地内置联网搜索配置并刷新运行时快照(引擎切换/Key 更新立即生效)
  async saveLocalSearchConfig(cfg: SearchEngineSettings): Promise<void> {
    this.localSearchConfig = cfg;
    LocalWebSearch.bind(cfg);
    if (this.context !== null) {
      await StorageManager.saveString(this.context, Constants.LS_KEY_LOCAL_SEARCH_CONFIG,
        JSON.stringify(cfg.toJson()));
    }
  }

  private async persistApiProfiles(): Promise<void> {
    if (this.context !== null) {
      await StorageManager.saveApiProfiles(this.context, this.apiProfiles);
      await StorageManager.saveString(
        this.context, Constants.LS_KEY_CURRENT_API_PROFILE_ID, this.currentApiProfileId);
    }
  }

  // 应用预设
  applyOpenAICompletionsPreset(): ApiConfig {
    return ApiConfig.openAICompletionsPreset();
  }
  applyOpenAIResponsesPreset(): ApiConfig {
    return ApiConfig.openAIResponsesPreset();
  }
  applyAnthropicMessagesPreset(): ApiConfig {
    return ApiConfig.anthropicMessagesPreset();
  }

  // 附件发送策略：
  // - DeepSeek 官方端点的图片优先全部走 Files API, 后续轮次只引用 file_id;
  // - 公网图片 URL 直接透传, 不下载也不上传;
  // - 上传失败自动保留 dataUrl 走 base64 内联兜底;
  // - 非 DeepSeek 端点维持原策略: 小图 base64, 大图尝试 Files API, Responses 文档走 Files API。
  private async prepareAttachmentFileIds(attachments: Attachment[], ready: FileItem[]): Promise<void> {
    let provider: string = this.apiConfig.provider;
    if (provider !== 'openai-completions' &&
      provider !== 'openai-responses' &&
      provider !== 'anthropic-messages') {
      return;
    }
    let FILE_API_THRESHOLD_BYTES: number = 4 * 1024 * 1024;
    let uploadCount: number = 0;
    for (let i: number = 0; i < ready.length; i++) {
      let att: Attachment = attachments[i];
      if (att.parsedText !== '' || att.dataUrl === '' || att.fileId !== '' || att.fileUploadTried) {
        continue;
      }
      let buf: ArrayBuffer | undefined = this.fileBuffers.get(ready[i].id);
      if (buf === undefined) {
        continue;
      }
      let shouldUpload: boolean = false;
      if (att.type === 'file') {
        shouldUpload = provider === 'openai-responses';
      } else if (att.type === 'image') {
        if (isHttpUrl(att.dataUrl)) {
          shouldUpload = false;
        } else if (LLMProtocol.supportsFilesApi(this.apiConfig.baseUrl)) {
          shouldUpload = true;
        } else if (provider === 'anthropic-messages') {
          // 非 DeepSeek 的 Anthropic 端点不尝试 Files API 上传, 保持 base64 内联
          shouldUpload = false;
        } else {
          shouldUpload = buf.byteLength > FILE_API_THRESHOLD_BYTES;
        }
      }
      if (shouldUpload) {
        uploadCount++;
      }
    }
    if (uploadCount === 0) {
      return;
    }
    promptAction.showToast({ message: '正在上传附件...', duration: 2000 });
    for (let i: number = 0; i < ready.length; i++) {
      let att: Attachment = attachments[i];
      if (att.parsedText !== '' || att.dataUrl === '' || att.fileId !== '' || att.fileUploadTried) {
        continue;
      }
      let buf: ArrayBuffer | undefined = this.fileBuffers.get(ready[i].id);
      if (buf === undefined) {
        continue;
      }
      let shouldUpload: boolean = false;
      if (att.type === 'file') {
        shouldUpload = provider === 'openai-responses';
      } else if (att.type === 'image') {
        if (isHttpUrl(att.dataUrl)) {
          shouldUpload = false;
        } else if (LLMProtocol.supportsFilesApi(this.apiConfig.baseUrl)) {
          shouldUpload = true;
        } else if (provider === 'anthropic-messages') {
          // 非 DeepSeek 的 Anthropic 端点不尝试 Files API 上传, 保持 base64 内联
          shouldUpload = false;
        } else {
          shouldUpload = buf.byteLength > FILE_API_THRESHOLD_BYTES;
        }
      }
      if (!shouldUpload) {
        continue;
      }
      att.fileUploadTried = true;
      try {
        let mimeType: string = ready[i].type !== '' ? ready[i].type : 'application/octet-stream';
        att.fileId = await FileUploadService.uploadFile(this.apiConfig, att.name, mimeType, buf);
      } catch (e) {
        // 上传失败时保留 dataUrl，回退 Base64 内联发送
        att.fileId = '';
      }
    }
  }

  // 文件选择 + 解析
  async pickAndParseFiles(): Promise<void> {
    if (this.context === null) {
      return;
    }
    if (!this.checkAttachmentSupported()) {
      return;
    }
    // 提前 toast, 避免 picker 返回后到文件读取之间的空白期页面无反馈
    promptAction.showToast({ message: '正在读取文件...', duration: 2000 });
    let files: PickedFile[] = [];
    try {
      // 同时支持图片与文档
      let docs: PickedFile[] = await FileService.pickFiles();
      files = files.concat(docs);
    } catch (e) {
      promptAction.showToast({ message: '文件选择失败: ' + (e as Error).message, duration: 2000 });
      return;
    }
    if (files.length === 0) {
      return;
    }
    await this.enqueueFiles(files);
  }

  // 快捷拍照: 系统相机(CameraPicker, 无需相机权限)拍照后加入附件并解析
  async capturePhoto(): Promise<void> {
    if (this.context === null) {
      return;
    }
    if (!this.checkAttachmentSupported()) {
      return;
    }
    let uri: string = '';
    try {
      // 注意: PickerProfile 字段为只读, 必须用对象字面量初始化(不能 new 后赋值)
      let profile: cameraPicker.PickerProfile = {
        cameraPosition: camera.CameraPosition.CAMERA_POSITION_BACK
      };
      let result: cameraPicker.PickerResult = await cameraPicker.pick(this.context,
        [cameraPicker.PickerMediaType.PHOTO], profile);
      // resultCode 非 0 表示用户取消或失败
      if (result.resultCode !== 0 || result.resultUri === '') {
        return;
      }
      uri = result.resultUri;
    } catch (e) {
      promptAction.showToast({ message: '拍照失败: ' + (e as Error).message, duration: 2000 });
      return;
    }
    promptAction.showToast({ message: '正在读取照片...', duration: 2000 });
    let stamp: string = new Date().getTime().toString();
    // Agent Loop 模式(工作/交互): 照片直接存入工作区, 不作为聊天附件。
    // 门禁必须是 agentLoopMode —— 之前写的是 workMode, 交互模式下拍的照片会掉进附件区,
    // 再以附件形式发给模型(用户看到的是"照片没进工作区")。
    if (this.agentLoopMode && this.context !== null) {
      let conv: Conversation | null = this.currentConversation;
      if (conv === null) {
        promptAction.showToast({ message: '当前没有工作会话, 照片未保存', duration: 2000 });
        return;
      }
      try {
        let savedName: string = await WorkFileService.saveUriFile(this.context, conv.id, uri, 'IMG_' + stamp + '.jpg');
        this.workspaceJustAdded.push(savedName);
        await this.refreshWorkspace();
        promptAction.showToast({ message: '照片已存入工作区: ' + savedName, duration: 2000 });
      } catch (e) {
        promptAction.showToast({ message: '照片存入工作区失败: ' + (e as Error).message, duration: 2000 });
      }
      return;
    }
    // 聊天模式: 没有沙箱工作区, 照片仍走聊天附件(与图片选择器一致)
    let picked: PickedFile | null = await FileService.readUri(uri, 'IMG_' + stamp + '.jpg');
    if (picked === null) {
      promptAction.showToast({ message: '照片读取失败', duration: 2000 });
      return;
    }
    let files: PickedFile[] = [picked];
    await this.enqueueFiles(files);
    promptAction.showToast({ message: '照片已加入附件', duration: 2000 });
  }

  private isImageFile(name: string, fileType: string): boolean {
    if (fileType.startsWith('image/')) {
      return true;
    }
    let lower: string = name.toLowerCase();
    return lower.endsWith('.png') || lower.endsWith('.jpg') || lower.endsWith('.jpeg') ||
      lower.endsWith('.webp') || lower.endsWith('.gif') || lower.endsWith('.bmp') ||
      lower.endsWith('.heic') || lower.endsWith('.heif');
  }

  private async syncSharedFileToWorkspace(conv: Conversation, file: SharedFileMeta): Promise<string> {
    if (this.context === null) {
      return '';
    }
    let source: string = file.uri !== '' ? file.uri : file.name;
    let key: string = conv.id + '\n' + source;
    let known: string | undefined = this.workspaceSyncedSources.get(key);
    if (known !== undefined && known !== '') {
      return known;
    }
    let name: string = await WorkFileService.saveUriFileDirect(this.context, conv.id, file.uri, file.name);
    if (name === '') {
      return '';
    }
    this.workspaceSyncedSources.set(key, name);
    this.workspaceJustAdded.push(name);
    return name;
  }

  // 系统分享 / 打开方式入口(URIs 来自 EntryAbility 解析的 Share Kit / ability.params.stream / want.uri)
  async acceptSharedFiles(uris: string[]): Promise<void> {
    if (uris.length === 0) {
      return;
    }
    let sharedFiles: SharedFileMeta[] = FileService.inspectSharedFiles(uris);
    if (sharedFiles.length === 0) {
      promptAction.showToast({ message: '无法读取分享的文件', duration: 2000 });
      return;
    }
    // 非图片文件进入尚未发送的统一草稿时, 直接采用工作模式。
    // 只改草稿的待定归属, 不换会话 ID; 用户仍可继续换挡。历史会话不自动切走。
    let convNow: Conversation | null = this.currentConversation;
    if (convNow === null && this.currentAgent !== null) {
      await this.openDraftForAgent(this.currentAgent.id);
      convNow = this.currentConversation;
    }
    if (convNow !== null && convNow.messages.length === 0) {
      let hasNonImage: boolean = false;
      for (let i: number = 0; i < sharedFiles.length; i++) {
        if (!this.isImageFile(sharedFiles[i].name, sharedFiles[i].fileType)) {
          hasNonImage = true;
          break;
        }
      }
      if (hasNonImage && convNow.agentId !== Constants.WORK_AGENT_ID) {
        await this.openDraftForAgent(Constants.WORK_AGENT_ID);
      }
    }
    // Agent Loop 模式下按 URI 直接写入工作区, 不整份读入内存, 也不让任意二进制文件进入
    // 聊天附件预解析。图片仍暂存一份附件, 留给用户切回聊天模式时继续使用。
    let workspaceSynced: number = -1;
    let attachmentCount: number = 0;
    if (this.agentLoopMode && this.context !== null) {
      let conv: Conversation | null = this.currentConversation;
      if (conv === null) {
        workspaceSynced = 0;
      } else {
        workspaceSynced = 0;
        let imageUris: string[] = [];
        for (let i: number = 0; i < sharedFiles.length; i++) {
          let saved: string = await this.syncSharedFileToWorkspace(conv, sharedFiles[i]);
          if (saved !== '') {
            workspaceSynced++;
          }
          if (this.isImageFile(sharedFiles[i].name, sharedFiles[i].fileType)) {
            imageUris.push(sharedFiles[i].uri);
          }
        }
        if (workspaceSynced > 0) {
          await this.refreshWorkspace();
        }
        if (imageUris.length > 0) {
          let imageFiles: PickedFile[] = await FileService.readSharedFiles(imageUris);
          attachmentCount = imageFiles.length;
          if (attachmentCount > 0) {
            await this.enqueueFiles(imageFiles);
          }
        }
      }
    } else {
      let files: PickedFile[] = await FileService.readSharedFiles(uris);
      attachmentCount = files.length;
      if (attachmentCount > 0) {
        await this.enqueueFiles(files);
      }
    }
    let total: number = sharedFiles.length;
    if (workspaceSynced === total) {
      promptAction.showToast({
        message: total.toString() + ' 个分享文件已写入工作区',
        duration: 2000
      });
    } else if (workspaceSynced > 0) {
      promptAction.showToast({
        message: workspaceSynced.toString() + '/' + total.toString() + ' 个分享文件已写入工作区',
        duration: 2000
      });
    } else if (attachmentCount > 0) {
      promptAction.showToast({
        message: attachmentCount.toString() + ' 个分享文件已加入附件' +
          (workspaceSynced === 0 ? ', 但写入工作区失败' : ''),
        duration: 2500
      });
    } else if (workspaceSynced === 0) {
      promptAction.showToast({ message: '分享文件写入工作区失败', duration: 2500 });
    } else {
      promptAction.showToast({ message: '无法读取分享的文件', duration: 2000 });
    }
  }

  // 附件能力前置检查
  private checkAttachmentSupported(): boolean {
    if (this.multimodalConfig.preparseEnabled && this.multimodalConfig.apiKey === '') {
      promptAction.showToast({ message: '请先配置多模态解析 API 密钥', duration: 2000 });
      return false;
    }
    if (!this.multimodalConfig.preparseEnabled &&
      this.apiConfig.provider !== 'openai-completions' &&
      this.apiConfig.provider !== 'openai-responses' &&
      this.apiConfig.provider !== 'anthropic-messages') {
      promptAction.showToast({ message: '当前接入方式不支持附件直传', duration: 2000 });
      return false;
    }
    return true;
  }

  // 把已读取的文件加入 pendingFiles 并逐个解析
  private async enqueueFiles(files: PickedFile[]): Promise<void> {
    this._isParsing = true;
    this.notifyUIChange();
    let firstNewIndex: number = this.pendingFiles.length;
    let newPending: FileItem[] = [];
    for (let i: number = 0; i < files.length; i++) {
      let item: FileItem = FileService.createFileItem(files[i]);
      this.fileBuffers.set(item.id, files[i].buffer);
      newPending.push(item);
    }
    // 必须整体重新赋值, 不能 push, 否则 @Observed 检测不到数组变更
    this.pendingFiles = [...this.pendingFiles, ...newPending];
    // 文件列表已经出现在预览条上, 立刻刷新一次, 再开始解析
    this.notifyUIChange();
    for (let index: number = firstNewIndex; index < this.pendingFiles.length; index++) {
      if (index > firstNewIndex) {
        await this.sleep(Constants.FILE_PARSE_INTERLEAVE_MS);
      }
      await this.parseOneFile(index);
    }
    // 所有文件解析完毕
    this._isParsing = false;
    this.notifyUIChange();
  }

  private async parseOneFile(index: number): Promise<void> {
    let item: FileItem = this.pendingFiles[index];
    if (item === undefined || item.error) {
      return;
    }
    let buf: ArrayBuffer | undefined = this.fileBuffers.get(item.id);
    if (buf === undefined) {
      // buffer 不存在 → 创建新对象并替换
      let updated: FileItem[] = [...this.pendingFiles];
      updated[index] = FileItem.withError(item);
      this.pendingFiles = updated;
      this.notifyUIChange();
      return;
    }
    let attempts: number = 0;
    let lastErr: Error | null = null;
    if (!this.multimodalConfig.preparseEnabled) {
      let dataUrl: string = 'data:' + item.type + ';base64,' + arrayBufferToBase64(buf);
      let directItems: FileItem[] = [...this.pendingFiles];
      directItems[index] = FileItem.withParsed(item, '', dataUrl);
      // 生成缩略图, 列表/气泡显示小图, 避免全尺寸原图反复解码撑爆内存
      directItems[index].thumbnail = await this.makeThumbnail(dataUrl);
      this.pendingFiles = directItems;
      this.notifyUIChange();
      return;
    }
    while (attempts < Constants.MAX_FILE_PARSE_RETRY) {
      try {
        let result: ParsedFileResult = await MultimodalService.parseFile(
          this.multimodalConfig, item.name, buf, item.type
        );
        // 创建新 FileItem 实例替换旧对象 → @Prop 能检测到属性变化
        let updated: FileItem[] = [...this.pendingFiles];
        updated[index] = FileItem.withParsed(item, result.content, result.dataUrl);
        // 生成缩略图, 列表/气泡显示小图, 避免全尺寸原图反复解码撑爆内存
        updated[index].thumbnail = await this.makeThumbnail(result.dataUrl);
        this.pendingFiles = updated;
        this.notifyUIChange();
        return;
      } catch (e) {
        lastErr = e as Error;
        attempts++;
        if (attempts < Constants.MAX_FILE_PARSE_RETRY) {
          await this.sleep(Constants.MAX_FILE_PARSE_RETRY_WAIT_MS);
        }
      }
    }
    // 所有重试均失败 → 创建失败状态的新对象
    let updated: FileItem[] = [...this.pendingFiles];
    updated[index] = FileItem.withError(item);
    this.pendingFiles = updated;
    this.notifyUIChange();
    if (lastErr !== null) {
      promptAction.showToast({ message: item.name + ' 解析失败: ' + lastErr.message, duration: 2500 });
    }
  }

  removePendingFile(id: string): void {
    this.pendingFiles = this.pendingFiles.filter((f: FileItem): boolean => f.id !== id);
    this.fileBuffers.delete(id);
    this.notifyUIChange();
  }

  private sleep(ms: number): Promise<void> {
    return new Promise<void>((resolve: () => void) => {
      setTimeout(() => {
        resolve();
      }, ms);
    });
  }

  // 交互模式: 最后一条 assistant 消息里的界面是否需要重做一次。
  // guncat-ui lang 是按行语句, 截断本身不会让整块作废(已写完的语句照样渲染),
  // 所以这里只在"**完全没有可渲染的界面**"时才补救 —— 也就是模型根本没写出可用程序。
  private needsUiContinuation(conv: Conversation): boolean {
    if (conv.mode !== Constants.MODE_INTERACTIVE) {
      return false;
    }
    for (let i: number = conv.messages.length - 1; i >= 0; i--) {
      let m: Message = conv.messages[i];
      if (m.role !== 'assistant') {
        continue;
      }
      return GuncatUiParts.needsRepair(m.content);
    }
    return false;
  }

  // 交互模式: 把消息里携带的界面绑定值翻译成一句模型能读懂的话。
  // 对齐参考项目把 `]]>openui:context` 改写成 "(User's edits to this route: …)" 的做法:
  // 状态尾标记本身对模型是噪音, 必须换成自然语言; 界面程序源码保持原样。
  private assistantLoopContent(m: Message): string {
    if (m.content === '') {
      return m.content;
    }
    let split: GuncatUiSplit = GuncatUiTrailer.split(m.content);
    let body: string = split.body.trim();
    if (!split.hasState) {
      return body;
    }
    // 有状态时才解析程序(为了拿到"金额"这类用户可见标签)
    let program: UiProgram | null = null;
    if (GuncatUiParts.hasProgram(body)) {
      program = GuncatUiLang.parse(body);
    }
    let sentence: string = GuncatUiRuntime.describeStateForModel(program, split.stateJson);
    if (sentence === '') {
      return body;
    }
    return body + '\n\n' + sentence;
  }

  // ===== 交互模式 (Intelligent UI): 界面回传 =====
  // 用户在交互界面上的操作有两种语义:
  //   kind='action' —— 需要模型重新计算(例如"按新口径重算"), 转成一条 user 消息走 Agent Loop;
  //   kind='state'  —— 只是本地调参(拖动滑块/勾选项), 只更新随消息持久化的绑定值, 不发请求。
  // 历史界面块视为已归档: 只允许操作最后一条 assistant 消息上的界面。
  sendUiInteraction(messageId: string, ev: GuncatUiEvent): void {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    // 本地调参(拖动/勾选)在任何模式下都允许: 它只改随消息保存的绑定值, 不发请求
    if (ev.kind === 'state') {
      this.persistUiState(conv, messageId, ev.stateJson);
      return;
    }
    // 需要模型重算的动作只在交互模式下有意义(其他模式没有对应的提示词与回传链路)
    if (conv.mode !== Constants.MODE_INTERACTIVE) {
      promptAction.showToast({ message: '该界面交互需在「交互模式」下使用', duration: 2000 });
      return;
    }
    let lastAssistantId: string = '';
    for (let i: number = conv.messages.length - 1; i >= 0; i--) {
      if (conv.messages[i].role === 'assistant') {
        lastAssistantId = conv.messages[i].id;
        break;
      }
    }
    if (lastAssistantId === '' || lastAssistantId !== messageId) {
      promptAction.showToast({ message: '该界面已归档，请在最新界面中操作', duration: 2000 });
      return;
    }
    // 先把最新绑定值写回消息, 再追加用户消息 —— 模型看到的是"设置 + 诉求"
    this.persistUiState(conv, messageId, ev.stateJson);
    let text: string = ev.message.trim();
    if (text === '') {
      return;
    }
    let userMsg: Message = Message.ofUser(generateMessageId(), text, text, []);
    conv.messages.push(userMsg);
    this.persistConversations();
    this.notifyUIChange();
    if (this.isStreaming) {
      this.workSteerQueue.push(text, userMsg.id);
      return;
    }
    this.executeWorkLoop(conv);
  }

  // 绑定值随消息持久化(尾标记): 滚动/切会话/重启后用户填过的参数仍在。
  // 刻意**不调用 notifyUIChange()**: 本地调参不需要整页重渲染, 而重渲染会让正在操作的
  // 界面所在列表重建、滚动位置跳动(真机反馈"在卡片里操作时突然置底")。
  // 界面组件自己是这次交互的权威状态, 持久化只负责"下次回来还在"。
  private persistUiState(conv: Conversation, messageId: string, stateJson: string): void {
    for (let i: number = conv.messages.length - 1; i >= 0; i--) {
      let m: Message = conv.messages[i];
      if (m.id !== messageId || m.role !== 'assistant') {
        continue;
      }
      let next: string = GuncatUiTrailer.append(m.content, stateJson);
      if (next === m.content) {
        return;
      }
      m.content = next;
      this.persistConversations();
      return;
    }
  }

  // 当前会话自己是否在跑任务(输入区据此决定"插话/停止"还是普通发送)。
  // isStreaming 是全局的; 切到别的会话时这里返回 false —— 那边不该出现插话/停止按钮,
  // 否则点了会作用到另一个会话的任务上。
  get streamingHere(): boolean {
    if (!this.isStreaming) {
      return false;
    }
    return this.runningConvId === '' || this.runningConvId === this.currentConversationId;
  }

  // 当前是否有可交互的界面(最后一条 assistant 消息含界面程序), 供 UI 判定置灰
  get pendingUiMessageId(): string {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null || conv.mode !== Constants.MODE_INTERACTIVE) {
      return '';
    }
    for (let i: number = conv.messages.length - 1; i >= 0; i--) {
      let m: Message = conv.messages[i];
      if (m.role === 'assistant') {
        return GuncatUiParts.hasProgram(m.content) ? m.id : '';
      }
    }
    return '';
  }

  // ===== Guncat Work 6.1: steering / ask_user / schedule / title =====

  // 用户消息里的 @文件引用: 把点名文件的正文附在本轮发送内容之后(界面与会话记录里仍是原话)。
  // 解析、体积预算与越界拒绝都在 WorkspaceMentionService 内部收口; 这里只负责"有没有 @ 值不值得走一趟"。
  private expandMentions(convId: string, text: string): string {
    if (text.indexOf('@') < 0 || this.context === null) {
      return text;
    }
    let root: string = WorkFileService.workspaceRoot(this.context, convId);
    let render: MentionRender = WorkspaceMentionService.render(root, text);
    if (render.section === '') {
      return text;
    }
    return text + '\n\n' + render.section;
  }

  // 任务执行中的用户插话(对齐 dsh 的 steer):
  //   - 立刻进会话历史(用户马上能看到自己说的话, 也保证切会话/重启后不丢);
  //   - 同时进插话队列, 等最近的**安全插话点**(本轮工具结果全部落地、本轮 assistant 收尾之后)
  //     作为【用户补充】注入下一步请求 —— 不打断在途工具, 也不打断正在流式输出的这一轮。
  private steerWork(text: string): void {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null ||
      (conv.mode !== Constants.MODE_WORK && conv.mode !== Constants.MODE_INTERACTIVE)) {
      return;
    }
    // 防御性二道闸: 插话队列是全局唯一的一份, 只有"正在跑的那个会话"才有资格往里写。
    // (sendMessage 已经拦过一次, 这里再拦是为了让以后新增的调用点也绕不过去。)
    if (this.runningConvId !== '' && this.runningConvId !== conv.id) {
      return;
    }
    let value: string = text.trim();
    if (value === '') {
      return;
    }
    // @引用同样生效: 插话里点名 @a.md 就把正文带进这次注入(比如"按 @requirements.md 的口径重做")
    let msg: Message = Message.ofUser(generateMessageId(), value, value, []);
    let queued: string = this.expandMentions(conv.id, value);
    let accepted: boolean = this.workSteerQueue.push(queued, msg.id);
    if (!accepted) {
      return;
    }
    conv.messages.push(msg);
    this.persistConversations();
    this.notifyUIChange();
    // 留痕: 插话在哪个时刻入队、当时队列里有几条(排查"插话没回应"时看这一条)
    if (this.context !== null) {
      SessionLogService.append(this.context, conv.id, 'steer_queued',
        { 'chars': value.length, 'queued': this.workSteerQueue.size() });
    }
    // 明确回执: 插话不是"发出去没反应", 而是排队到本轮结束后生效;
    // 若循环正挂在 ask_user_question 上, 说清楚"先答题再接手", 否则回执会与实际时序不符
    let reply: string = this.pendingAsk !== null ?
      '已插话：先回答上面的问题，随后接手' : '已插话：本轮执行完就接手';
    promptAction.showToast({ message: reply, duration: 2000 });
  }

  // ChatPage 每秒同步一次待回答提问(工具挂起在等答案, 事件无法主动推送 UI)
  syncPendingAsk(): void {
    // 提问卡只属于"正在跑的那个会话": 切到别的会话时不该看到它(看到了就会答给 A 的任务,
    // 而 B 里那条回答没有任何去处)。切回去时下一拍会重新同步出来。
    if (this.runningConvId !== '' && this.runningConvId !== this.currentConversationId) {
      if (this.pendingAsk !== null) {
        this.pendingAsk = null;
        this.notifyUIChange();
      }
      return;
    }
    let cur: PendingAsk | null = AskUserBridge.current();
    if (cur === null && this.pendingAsk === null) {
      return;
    }
    if (cur !== null && this.pendingAsk !== null && cur.id === this.pendingAsk.id) {
      return;
    }
    this.pendingAsk = cur;
    this.notifyUIChange();
  }

  // 用户回答问题卡片
  answerAsk(askId: string, selections: string[], note: string): void {
    let answer: AskAnswer = new AskAnswer();
    answer.selections = selections;
    answer.note = note;
    AskUserBridge.answer(askId, answer);
    this.pendingAsk = null;
    this.notifyUIChange();
  }

  // 用户取消问题卡片
  cancelAsk(askId: string): void {
    AskUserBridge.cancel(askId);
    this.pendingAsk = null;
    this.notifyUIChange();
  }

  // 定时提醒推进(ChatPage 每秒调用): 到期提醒注入为用户消息; 任务执行中走插话通道
  tickSchedules(): void {
    if (this.context === null || this.currentConversationId === '') {
      return;
    }
    let conv: Conversation | null = this.currentConversation;
    if (conv === null ||
      (conv.mode !== Constants.MODE_WORK && conv.mode !== Constants.MODE_INTERACTIVE)) {
      return;
    }
    let curConv: Conversation = conv;
    let root: string = WorkFileService.workspaceRoot(this.context, conv.id);
    ScheduleService.tick(root, (message: string): void => {
      let text: string = '【定时提醒】' + message;
      let userMsg: Message = Message.ofUser(generateMessageId(), text, text, []);
      curConv.messages.push(userMsg);
      if (this.isStreaming) {
        // 只有这个会话自己在跑时才走插话通道; 别的会话在跑时先留在历史里,
        // 等用户下次在这个会话里发消息时一起带给模型(绝不能塞进另一个会话的任务)。
        if (this.runningConvId === curConv.id) {
          this.workSteerQueue.push(text, userMsg.id);
        }
      } else {
        this.executeWorkLoop(curConv);
      }
      this.persistConversations();
      this.notifyUIChange();
    });
  }

  // 首次任务收尾后生成 LLM 会话标题(每会话一次; 失败静默)
  private maybeGenerateTitle(conv: Conversation, userText: string, answerText: string): void {
    if (this.titleJobs.has(conv.id)) {
      return;
    }
    this.titleJobs.add(conv.id);
    let config: ApiConfig = this.apiConfig;
    AgentLoopService.generateSessionTitle(config, userText, answerText).then(
      (title: string): void => {
        if (title !== '' && this.context !== null) {
          conv.title = title;
          this.persistConversations();
          this.notifyUIChange();
        }
      }).catch((_e: Error): void => {
      // 标题生成失败静默
    });
  }

  // `/compact` 的唯一执行入口：只汇总当前模型窗口并持久化检查点，不把命令写成用户消息，
  // 也不触发普通任务/插话。失败时完整 UI 历史、已有检查点与 usage 锚点均保持不变。
  // 生成中的命令由这里先入队，等当前流式/工具回合完整落定后在活动循环安全边界执行；
  // 绝不能直接调用下面的离线入口，否则会覆盖活动循环的 abortSignal/runningConvId/stream 状态。
  queueCompactAtSafeBoundary(): boolean {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null || !this.agentLoopMode || !this.isStreaming ||
      this.runningConvId !== conv.id) {
      return false;
    }
    if (this.apiConfig.apiKey.trim() === '') {
      promptAction.showToast({ message: '请先配置 API Key', duration: 2000 });
      return false;
    }
    if (conv.messages.length === 0) {
      promptAction.showToast({ message: '当前会话还没有可压缩的上下文', duration: 2000 });
      return false;
    }
    let added: boolean = !this.compactAtBoundaryRunning && this.workSteerQueue.pushCompact();
    promptAction.showToast({
      message: added ? '已排队：当前步骤安全结束后压缩上下文' :
        '上下文压缩已排队或正在执行，无需重复发送',
      duration: 2500
    });
    if (added && this.context !== null) {
      SessionLogService.append(this.context, conv.id, 'compact_queued',
        { 'queued': this.workSteerQueue.size() });
    }
    return true;
  }

  async compactCurrentConversation(): Promise<SlashCommandExecutionResult> {
    let result: SlashCommandExecutionResult = new SlashCommandExecutionResult();
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      result.message = '当前没有可压缩的会话';
      return result;
    }
    if (conv.mode !== Constants.MODE_WORK && conv.mode !== Constants.MODE_INTERACTIVE) {
      result.message = '/compact 仅支持工作模式和交互模式';
      return result;
    }
    if (this.isStreaming || this.isParsing || this.runningConvId !== '') {
      result.message = '当前有任务正在执行，请等待结束或先停止后再压缩';
      return result;
    }
    if (this.context === null) {
      result.message = '应用尚未完成初始化，暂时无法压缩';
      return result;
    }
    if (this.apiConfig.apiKey === '') {
      result.message = '请先配置 API Key';
      return result;
    }
    if (conv.messages.length === 0) {
      result.message = '当前会话还没有可压缩的上下文';
      return result;
    }
    let operation: RunOwnership = this.beginRunOwnership(conv.id);
    let operationSignal: AbortSignal = operation.signal;
    this.streamTarget = null;
    this.streamTimer = -1;
    try {
      // 冷启动后的第一个动作可能直接是 /compact；必须先把持久化的真实 usage 锚点装入，
      // 否则预算判定与压缩遥测会错误退回“历史正文/2”，丢失系统提示、工具面与图片开销。
      this.loadWorkUsageAnchor(conv);
      const host: ContextConversationHost = this.ensureKernelHost(conv);
      this.kernelHost = host;
      this.kernelHostConvId = conv.id;
      const bindPlan: HostPlan = await host.ensureEndpointBindings();
      if (!bindPlan.ok) {
        throw new Error('CONTEXT_ATTACHMENT_BINDING_FAILED:' + bindPlan.code);
      }
      let messages: LoopMessage[] = host.buildLoopMessages(conv);
      let outcome: WorkCompactionOutcome =
        await this.kernelCompactIfNeeded(host, messages, conv, true, true, operationSignal, 'manual');
      if (!outcome.persisted) {
        result.message = outcome.error !== '' ? outcome.error : '上下文压缩失败，历史保持不变';
        return result;
      }
      result.ok = true;
      result.message = '上下文已压缩：模型窗口由 ' + outcome.beforeChars.toString() +
        ' 字符缩减为 ' + outcome.afterChars.toString() +
        ' 字符；完整会话历史仍保留，后续任务将从摘要继续。';
      return result;
    } catch (e) {
      let err: Error = e as Error;
      let detail: string = err.message !== undefined && err.message !== '' ?
        err.message : '未知错误';
      result.message = '上下文压缩失败，历史保持不变：' + detail;
      return result;
    } finally {
      // 停止后用户可立即开始新任务；旧压缩只能清理自己仍在持有的运行态。
      if (this.activeRun === operation) {
        if (this.streamTimer !== -1) {
          clearTimeout(this.streamTimer);
          this.streamTimer = -1;
        }
        this.streamTarget = null;
        this.markStreamEnd();
        this.activeRun = null;
        if (this.kernelHostConvId === conv.id) {
          this.kernelHost = null;
          this.kernelHostConvId = '';
        }
        this.notifyUIChange();
      }
    }
  }

  // 发送消息
  async sendMessage(displayText: string): Promise<void> {
    let userText: string = displayText;
    if (userText.trim() === '') {
      return;
    }
    if (this.isStreaming) {
      // 正在跑的是**别的**会话: 这句话既不能当成插话塞进那个任务(它会写进 A 的历史,
      // 而 B 里永远等不到回应), 也不能在这里直接开第二个循环(单实例循环 + 工作区绑定)。
      // 诚实地告诉用户去等/去停, 而不是静默串台。
      if (this.runningConvId !== '' && this.runningConvId !== this.currentConversationId) {
        promptAction.showToast({ message: '另一个会话正在执行任务，请等它结束或先停止', duration: 2500 });
        return;
      }
      // 任务执行中: 工作/交互模式不打断, 转为插话(next-step steering);
      // 判定用 agentLoopMode 而不是 workMode —— 输入区的插话按钮对两种模式都开着,
      // 这里若只认工作模式, 交互模式点了发送就变成一句"请稍候"的空响应。
      if (this.agentLoopMode) {
        this.steerWork(userText);
        return;
      }
      promptAction.showToast({ message: 'AI 正在回复中，请稍候', duration: 2000 });
      return;
    }
    if (this.context === null) {
      return;
    }
    if (this.apiConfig.apiKey === '') {
      promptAction.showToast({ message: '请先配置 API Key', duration: 2000 });
      return;
    }
    if (this.currentAgent === null) {
      promptAction.showToast({ message: '请先选择一个智能体', duration: 2000 });
      return;
    }
    let parsing: FileItem[] = this.pendingFiles.filter((f: FileItem): boolean => f.isParsing);
    if (parsing.length > 0) {
      promptAction.showToast({ message: '文件解析中，请稍候', duration: 2000 });
      return;
    }
    // 确保有对话
    if (this.currentConversationId === '' || this.currentConversation === null) {
      await this.startNewConversation();
    }
    let convOpt: Conversation | null = this.currentConversation;
    if (convOpt === null) {
      return;
    }
    // 闭包内不继承可空变量的收窄, 先落成非空局部量
    let conv: Conversation = convOpt;

    // ===== Agent Loop 模式(工作模式 / 交互模式): 走同一个循环, 系统提示词按会话模式选择 =====
    if (conv.mode === Constants.MODE_WORK || conv.mode === Constants.MODE_INTERACTIVE) {
      // 工作/交互模式的模型入口是工作区, 不是附件。
      // 附件区(等待发送区)在这两个模式里只是"系统分享的暂存位" —— 它存在的意义是让用户
      // 切回聊天模式后还能把这份文件作为附件发出去, **不能**在被清掉之前顺手发给模型。
      // 这条分支以前把 pendingFiles 全部转成 attachments 送给模型, 于是同一份分享文件
      // 既进了工作区又当附件飞了一趟(用户看到的是"同步过, 但工作区里好像没有")。
      // 现在的口径: 未落盘的文件先补写进工作区, 只把"文件已就位"告诉模型, 一个附件都不带。
      let staged: FileItem[] = this.pendingFiles.filter((f: FileItem): boolean => !f.isParsing);
      let leftover: FileItem[] = [];
      let syncedNames: string[] = [];
      if (staged.length > 0) {
        let outcome: WorkspaceSyncOutcome = this.syncStagedFilesToWorkspace(conv, staged);
        syncedNames = outcome.savedNames;
        for (let i: number = 0; i < staged.length; i++) {
          if (outcome.failedIds.indexOf(staged[i].id) !== -1) {
            leftover.push(staged[i]);
          }
        }
        if (syncedNames.length > 0) {
          await this.refreshWorkspace();
        }
        if (leftover.length > 0) {
          // 写盘失败的文件不静默丢弃: 留在附件区, 让用户看得见、可以重试
          promptAction.showToast({
            message: leftover.length.toString() + ' 个文件写入工作区失败, 已留在附件区',
            duration: 2500
          });
        }
      }
      let notes: string[] = [];
      if (this.workspaceJustAdded.length > 0) {
        let added: string[] = this.workspaceJustAdded;
        this.workspaceJustAdded = [];
        notes.push('【已上传到工作区的文件】' + added.join(', '));
        // 图片要么用 view_image 看, 要么就是一堆文件名: 点一句, 省掉模型"要不要读"的犹豫
        if (this.hasImageFileName(added)) {
          notes.push('【图片素材】上面的图片就在工作区根目录, 需要看图内容时用 view_image 读取(一次一张, 不必重复读)。');
        }
      }
      let workFullText: string = notes.length > 0 ? notes.join('\n\n') + '\n\n' + userText : userText;
      // @文件引用: 只改写"发给模型的这一份", 会话记录与界面仍是用户原话
      workFullText = this.expandMentions(conv.id, workFullText);
      // attachments 传空数组: 这两个模式的附件通道已关闭(见本分支开头的口径说明)
      let noAttachments: Attachment[] = [];
      let workUserMsg: Message = Message.ofUser(generateMessageId(), workFullText, userText, noAttachments);
      conv.messages.push(workUserMsg);
      // 已落工作区/未落盘的都从预览区收走: leftover 留在 pendingFiles 里(下次发送再补)
      this.pendingFiles = leftover;
      this.fileBuffers = this.keepBuffersFor(leftover);
      if (conv.title === '') {
        conv.title = userText.length > 24 ? userText.substring(0, 24) + '...' : userText;
      }
      this.persistConversations();
      await this.executeWorkLoop(conv);
      return;
    }

    // 可发送附件包含先行解析结果与直传附件；只有前者需要拼接解析文本。
    let ready: FileItem[] = this.pendingFiles.filter((f: FileItem): boolean =>
      !f.isParsing && !f.error && (f.parsedText !== '' || f.dataUrl !== ''));
    let parsedReady: FileItem[] = ready.filter((f: FileItem): boolean => f.parsedText !== '');
    let fullText: string = userText;
    if (parsedReady.length > 0) {
      let parts: string[] = [];
      for (let i: number = 0; i < parsedReady.length; i++) {
        parts.push('【文件解析：' + parsedReady[i].name + '】\n' + parsedReady[i].parsedText);
      }
      fullText = parts.join('\n\n') + '\n\n' + userText;
    }
    // 构造附件
    let attachments: Attachment[] = [];
    for (let i: number = 0; i < ready.length; i++) {
      let f: FileItem = ready[i];
      let type: string = f.type.startsWith('image/') ? 'image' : 'file';
      attachments.push(Attachment.of(f.name, f.parsedText, type, f.thumbnail, f.dataUrl, ''));
    }
    // 混合发送策略：大图/火山文档优先上传 Files API，上传失败自动回退 Base64
    await this.prepareAttachmentFileIds(attachments, ready);
    // 添加 user 消息
    let userMsg: Message = Message.ofUser(generateMessageId(), fullText, userText, attachments);
    conv.messages.push(userMsg);
    // 自动命名
    if (conv.title === '') {
      conv.title = userText.length > 24 ? userText.substring(0, 24) + '...' : userText;
    }
    this.pendingFiles = [];
    this.fileBuffers.clear();
    this.persistConversations();

    // 添加 assistant 占位
    let assistantMsg: Message = Message.ofAssistant(generateMessageId(), '');
    conv.messages.push(assistantMsg);

    this.abortSignal = new AbortSignal();
    this.markStreamStart();
    this.streamTarget = assistantMsg;
    this.streamTimer = -1;

    // 构造 history(不包含 user 占位 assistant)
    let history: Message[] = conv.messages.slice(0, conv.messages.length - 1);

    // 流式请求 + 本地联网搜索工具循环(search_web 由模型决定, 本地执行后回灌)
    await this.runChatStream(conv, assistantMsg, history, fullText);
  }

  // ===== 工作模式 Agent Loop 主循环 (Codex 式时间线) =====
  // 每轮独立一条 assistant 消息; 模型每轮按 思考 → 叙述文字 → 工具调用 的顺序流式输出,
  // 工具调用在生成参数过程中即以 preparing 态进入时间线(WorkTurnView 按此顺序渲染),
  // 执行期间保持可见, 结果写回后翻转为完成态。有工具调用则执行后继续下一轮, 无则收尾。
  // 缓存设计(对齐 DeepSeek Harness): 系统提示词静态不变; 日期/文件树/任务清单通过
  // 「运行时上下文」快照 user 消息追加到历史末尾且仅在内容变化时追加; 历史严格
  // 追加式增长(压缩是唯一改写历史的操作)。相邻两轮请求因此共享逐字节相同的前缀,
  // 模型侧 KV 缓存可跨轮命中, 每轮只有真正新增的尾部需要重新计算。
  // 把用户消息随附的图片附件展开成多模态循环消息。
  // LoopMessage 一条 user 消息只能带一张图(imageDataUrl 单值), 所以每张图各追加一条带说明的消息,
  // 与 view_image 工具注入图片的方式保持一致。
  private pushUserImageMessages(messages: LoopMessage[], m: Message): void {
    for (let i: number = 0; i < m.attachments.length; i++) {
      let att: Attachment = m.attachments[i];
      if (att.type === 'image' && (att.dataUrl !== '' || att.fileId !== '')) {
        let remoteUrl: string = isHttpUrl(att.dataUrl) ? att.dataUrl : '';
        let inlineData: string = remoteUrl === '' ? att.dataUrl : '';
        messages.push(LoopMessage.userImage(
          '【用户上传的图片】' + att.name + '\n这是用户随本条消息发来的图片, 请结合图片内容处理当前请求。',
          inlineData, att.fileId, remoteUrl, null, '', '', att.fileUploadTried, att));
      }
    }
  }

  // 把工具执行结果里的图片转成循环附件(原始字节/URL 优先, data URL 兼容插件旧形态)
  private appendExecImage(imageAtts: ToolImageAttachment[], toolName: string,
    argsJson: string, exec: ToolExecResult): void {
    if (exec.imageDataUrl === '' && exec.imageBytes === null && exec.imageUrl === '') {
      return;
    }
    let att: ToolImageAttachment = new ToolImageAttachment();
    att.toolName = toolName;
    att.argsJson = argsJson;
    att.imageDataUrl = exec.imageDataUrl;
    att.imageBytes = exec.imageBytes;
    att.imageMime = exec.imageMime;
    att.imageName = exec.imageName;
    att.imageUrl = exec.imageUrl;
    att.note = '';
    imageAtts.push(att);
  }

  // 从会话历史组装循环请求时必须复制工具调用对象, 不能把 conv.messages 里的
  // ToolCallRecord 直接挂到 LoopMessage 上: 上下文压缩(pruneOldToolResults)会原地
  // 改写 call.result, 共享引用等于把用户唯一的历史记录也永久截断(UI 时间线、
  // 下一次存档、之后的每一轮请求都会看到被裁剪的版本)。字符串本身不可变,
  // 这里只复制对象外壳, 内存开销很小。
  // 释放历史消息里的内联图片大字符串(只保留缩略图/文件名/解析文本)。
  //
  // dataUrl 是 base64, 一张 4MB 照片在内存里约 5.3MB; 一个聊过几十张图的会话会长期
  // 占着几十到上百 MB, 这也是鸿蒙侧内存余量小时最容易先崩的场景。策略保守:
  // 总内联图片 < 12MB 不动; 超过后从最旧的消息开始释放, 始终保留最近 20 条,
  // 并且只在 thumbnail 非空时释放(缩略图仍能显示和点开)。后续轮次不再重复上传
  // 这些很早的图片, 请求体也随之变小。
  private releaseOldImagePayloads(conv: Conversation): void {
    const softLimit: number = 12 * 1024 * 1024;
    const hardLimit: number = 8 * 1024 * 1024;
    let total: number = 0;
    for (let i: number = 0; i < conv.messages.length; i++) {
      let atts: Attachment[] = conv.messages[i].attachments;
      for (let j: number = 0; j < atts.length; j++) {
        total += atts[j].dataUrl.length;
      }
    }
    if (total <= softLimit) {
      return;
    }
    let keepFrom: number = Math.max(0, conv.messages.length - 20);
    for (let i: number = 0; i < keepFrom && total > hardLimit; i++) {
      let atts: Attachment[] = conv.messages[i].attachments;
      for (let j: number = 0; j < atts.length; j++) {
        let att: Attachment = atts[j];
        if (att.type !== 'image' || att.dataUrl === '' || att.thumbnail === '') {
          continue;
        }
        total -= att.dataUrl.length;
        att.dataUrl = '';
      }
    }
  }

  private cloneToolCallsForLoop(calls: ToolCallRecord[]): ToolCallRecord[] {
    let out: ToolCallRecord[] = [];
    for (let i: number = 0; i < calls.length; i++) {
      let src: ToolCallRecord = calls[i];
      let dst: ToolCallRecord = new ToolCallRecord();
      dst.id = src.id;
      dst.name = src.name;
      dst.argsJson = src.argsJson;
      dst.result = src.result;
      dst.isError = src.isError;
      dst.durationMs = src.durationMs;
      dst.meta = src.meta;
      dst.timeout = src.timeout;
      dst.cancelled = src.cancelled;
      dst.schemaError = src.schemaError;
      dst.traceId = src.traceId;
      dst.preparing = src.preparing;
      dst.started = src.started;
      out.push(dst);
    }
    return out;
  }

  private markToolCallInterrupted(call: ToolCallRecord): void {
    call.result = '(执行被中断, 无结果)';
    call.isError = true;
    call.cancelled = true;
    if (call.durationMs < 0) {
      call.durationMs = 0;
    }
  }

  private repairInterruptedToolCalls(conv: Conversation,
    start: number): ToolCallRepairSnapshot[] {
    let snapshots: ToolCallRepairSnapshot[] = [];
    for (let i: number = start; i < conv.messages.length; i++) {
      let msg: Message = conv.messages[i];
      if (msg.role !== 'assistant') {
        continue;
      }
      for (let c: number = 0; c < msg.toolCalls.length; c++) {
        let call: ToolCallRecord = msg.toolCalls[c];
        if (call.result !== '') {
          continue;
        }
        let snapshot: ToolCallRepairSnapshot = new ToolCallRepairSnapshot();
        snapshot.messageIndex = i;
        snapshot.callIndex = c;
        snapshot.result = call.result;
        snapshot.isError = call.isError;
        snapshot.cancelled = call.cancelled;
        snapshot.durationMs = call.durationMs;
        snapshots.push(snapshot);
        this.markToolCallInterrupted(call);
      }
    }
    return snapshots;
  }

  private restoreInterruptedToolCalls(conv: Conversation,
    snapshots: ToolCallRepairSnapshot[]): void {
    for (let i: number = 0; i < snapshots.length; i++) {
      let snapshot: ToolCallRepairSnapshot = snapshots[i];
      if (snapshot.messageIndex < 0 || snapshot.messageIndex >= conv.messages.length) {
        continue;
      }
      let calls: ToolCallRecord[] = conv.messages[snapshot.messageIndex].toolCalls;
      if (snapshot.callIndex < 0 || snapshot.callIndex >= calls.length) {
        continue;
      }
      let call: ToolCallRecord = calls[snapshot.callIndex];
      call.result = snapshot.result;
      call.isError = snapshot.isError;
      call.cancelled = snapshot.cancelled;
      call.durationMs = snapshot.durationMs;
    }
  }

  // 从完整 UI 历史构造模型窗口：若最新检查点仍与覆盖前缀匹配，只恢复
  // 「摘要 + 原始用户要求 + 边界之后的消息」；否则安全回退完整历史。
  // ===== v8 context kernel host helpers =====
  private buildContextProfile(conv: Conversation): ContextProfile {
    const tools: Record<string, Object>[] | null =
      AgentLoopService.toolDefsForMode(conv.mode, this.webSearchEnabled, this.interactiveTier);
    const flags: string = (this.loopThinkingEnabled ? 'think' : 'nothink') + ':' +
      this.loopEffortForRequest + ':' + (this.webSearchEnabled ? 'web' : 'noweb');
    const toolHash: string = ContextProfileFactory.toolRegistryHash(tools, conv.mode, this.webSearchEnabled, flags);
    const systemPrompt: string = this.modeSystemPrompt(conv.mode);
    return ContextProfileFactory.build(this.apiConfig, systemPrompt, '', toolHash);
  }

  private ensureKernelHost(conv: Conversation): ContextConversationHost {
    if (this.context === null) {
      throw new Error('CONTEXT_UNAVAILABLE');
    }
    const ctx: common.UIAbilityContext = this.context;
    const profile: ContextProfile = this.buildContextProfile(conv);
    let host: ContextConversationHost | undefined = this.contextHosts.get(conv.id);
    if (host === undefined) {
      host = new ContextConversationHost(ctx, conv.id, this.apiConfig, profile);
      this.contextHosts.set(conv.id, host);
    } else {
      host.updateConfig(this.apiConfig, profile);
    }
    return host;
  }

  private currentKernelHost(conv: Conversation): ContextConversationHost | null {
    if (this.kernelHost !== null && this.kernelHostConvId === conv.id) {
      return this.kernelHost;
    }
    return null;
  }

  private static replaceLoopMessages(target: LoopMessage[], next: LoopMessage[]): void {
    target.length = 0;
    for (let i: number = 0; i < next.length; i++) {
      target.push(next[i]);
    }
  }

  // Host-owned runtime snapshot + project instructions: kernel appends at history tail only on
  // content change (dedupe by content hash); prefix stays byte-identical across turns.
  private async kernelAppendRuntimeContext(host: ContextConversationHost, conv: Conversation,
    ctx: common.UIAbilityContext): Promise<void> {
    const tree: string = await WorkFileService.listWorkspaceTree(ctx, conv.id);
    const todoText: string = WorkFileService.readTodo(ctx, conv.id);
    let goalText: string = '';
    const root: string = WorkFileService.workspaceRoot(ctx, conv.id);
    const goal = GoalService.read(root);
    if (goal !== null) {
      goalText = GoalService.render(goal);
    }
    const scheduleText: string = ScheduleService.renderList(ScheduleService.list(root));
    const projectInstructions: string = WorkFileService.loadProjectInstructions(ctx, conv.id);
    if (projectInstructions !== '') {
      host.appendHostSnapshot('project_instructions', projectInstructions);
    }
    const snapshot: string = AgentLoopService.buildRuntimeSnapshot(tree, todoText, goalText, scheduleText);
    host.appendHostSnapshot('runtime', snapshot);
  }

  // Two-phase kernel compaction: request -> arm -> free-text summary model call -> basic gate ->
  // install checkpoint (explicit cache invalidation on next request) -> rebuild messages from kernel.
  // On any failure history is untouched.
  private async kernelCompactIfNeeded(host: ContextConversationHost, messages: LoopMessage[],
    conv: Conversation, force: boolean, manual: boolean,
    operationSignal?: AbortSignal | null, trigger: string = ''): Promise<WorkCompactionOutcome> {
    const startedAt: number = Date.now();
    const outcome: WorkCompactionOutcome = new WorkCompactionOutcome();
    const signal: AbortSignal = operationSignal !== undefined && operationSignal !== null ?
      operationSignal : this.abortSignal;
    const triggerName: string = trigger !== '' ? trigger : (manual ? 'manual' : (force ? 'overflow' : 'auto'));
    const budget: HostBudget = host.budgetDecision();
    const beforeChars: number = this.estimateWorkRequestChars(messages, conv.mode);
    outcome.beforeChars = beforeChars;
    outcome.beforeTokens = budget.effectiveEstimateTokens;
    outcome.metrics.thresholdTokens = budget.thresholdTokens;
    outcome.metrics.beforeChars = beforeChars;
    outcome.metrics.beforeTokens = outcome.beforeTokens;
    if (manual && messages.length <= 1) {
      outcome.error = '当前会话还没有可压缩的上下文';
      return outcome;
    }
    if (!manual && !force) {
      if (!budget.supported) {
        outcome.error = budget.code;
        return outcome;
      }
      if (!budget.needsCompact && !budget.overHard) {
        outcome.afterChars = beforeChars;
        outcome.afterTokens = budget.effectiveEstimateTokens;
        return outcome;
      }
    }
    const req: HostPlan = host.requestCompaction();
    if (!req.ok) {
      outcome.error = req.code !== '' ? req.code : 'COMPACTION_BLOCKED';
      return outcome;
    }
    const attemptId: string = req.attemptId;
    const arm: HostPlan = host.armAttempt(attemptId);
    if (!arm.ok) {
      host.failAttempt(attemptId, arm.code);
      outcome.error = arm.code !== '' ? arm.code : 'COMPACTION_ARM_FAILED';
      return outcome;
    }
    try {
      const input: LoopMessage[] = host.projectLoopMessages();
      let droppedSummaryMessages: number = 0;
      let overflowRounds: number = 0;
      let turn: LoopTurnResult | null = null;
      while (true) {
        const send: LoopMessage[] = [];
        for (let i: number = 0; i < input.length; i++) {
          send.push(input[i]);
        }
        send.push(LoopMessage.user(ChatViewModel.KERNEL_COMPACTION_INSTRUCTION));
        const callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
        try {
          turn = await AgentLoopService.runTurnWithRetry(
            this.apiConfig, send, this.loopThinkingEnabled, this.loopEffortForRequest, false,
            callbacks, signal, false, 1, null);
          break;
        } catch (e) {
          const err: Error = e as Error;
          const overflow: boolean = err instanceof LoopError && (err as LoopError).isContextOverflow();
          if (overflow && !signal.aborted && overflowRounds < 8) {
            const removed: number = ContextLoopBridge.trimOldestForSummaryOverflow(input, 0.2);
            if (removed > 0) {
              droppedSummaryMessages += removed;
              overflowRounds++;
              continue;
            }
          }
          throw err;
        }
      }
      if (turn === null) {
        throw new Error('SUMMARY_TURN_MISSING');
      }
      const summaryTurn: LoopTurnResult = turn;
      if (signal.aborted && this.abortSignal === signal) {
        host.failAttempt(attemptId, 'cancelled');
        outcome.error = '上下文压缩已取消';
        return outcome;
      }
      const durationMs: number = Date.now() - startedAt;
      const installed: HostPlan = host.recordCompactionResult(attemptId, summaryTurn.content, true, summaryTurn.finishReason,
        summaryTurn.usage.output, 32768, summaryTurn.usage.totalInput(), summaryTurn.usage.output,
        summaryTurn.toolCalls.length > 0, '', '', triggerName, durationMs, droppedSummaryMessages);
      if (!installed.ok) {
        outcome.error = installed.code !== '' ? installed.code : 'SUMMARY_REJECTED';
        return outcome;
      }
      const rebuilt: LoopMessage[] = host.projectLoopMessages();
      ChatViewModel.replaceLoopMessages(messages, rebuilt);
      outcome.compacted = true;
      outcome.persisted = true;
      outcome.afterChars = this.estimateWorkRequestChars(messages, conv.mode);
      outcome.afterTokens = Math.ceil(outcome.afterChars / 4);
      outcome.metrics.afterChars = outcome.afterChars;
      outcome.metrics.afterTokens = outcome.afterTokens;
      outcome.metrics.savedChars = Math.max(0, beforeChars - outcome.afterChars);
      outcome.metrics.durationMs = Date.now() - startedAt;
      const afterBudget: HostBudget = host.budgetDecision();
      outcome.afterTokens = afterBudget.effectiveEstimateTokens;
      outcome.metrics.afterTokens = outcome.afterTokens;
      return outcome;
    } catch (e) {
      host.failAttempt(attemptId, 'summary_request_failed');
      const err: Error = e as Error;
      outcome.error = err.message !== undefined && err.message !== '' ? err.message : '摘要请求失败';
      return outcome;
    }
  }

  // Record completed/aborted tool executions + tool images into the kernel batch state.
  private async kernelSyncToolBatch(host: ContextConversationHost, turn: LoopTurnResult,
    imageAtts: ToolImageAttachment[], aborted: boolean): Promise<void> {
    const batchId: string = this.kernelToolBatchId;
    const callUids: string[] = this.kernelToolCallUids;
    if (batchId === '' || callUids.length === 0) {
      return;
    }
    let recorded: number = 0;
    for (let i: number = 0; i < turn.toolCalls.length && i < callUids.length; i++) {
      const call: ToolCallRecord = turn.toolCalls[i];
      if (!call.started) {
        continue;
      }
      if (call.durationMs < 0 && call.result === '') {
        continue;
      }
      const b: HostPlan = host.beginTool(batchId, callUids[i]);
      if (!b.ok) {
        continue;
      }
      const r: HostPlan = host.recordToolResult(batchId, callUids[i], call.result, call.isError);
      if (r.ok) {
        recorded++;
      }
    }
    if (aborted || recorded < callUids.length) {
      host.abortToolBatch(batchId, aborted ? '(执行被中断, 无结果)' : '(执行未完成, 无结果)');
    }
    // Bind + attach tool-returned images to their function_call_output (upload once / URL / fallback).
    const usedCall: Record<number, boolean> = {};
    for (let a: number = 0; a < imageAtts.length; a++) {
      const img: ToolImageAttachment = imageAtts[a];
      let target: number = -1;
      for (let i: number = 0; i < turn.toolCalls.length && i < callUids.length; i++) {
        if (usedCall[i] === true) {
          continue;
        }
        if (turn.toolCalls[i].name === img.toolName && turn.toolCalls[i].argsJson === img.argsJson) {
          target = i;
          break;
        }
      }
      if (target < 0) {
        for (let i: number = 0; i < turn.toolCalls.length && i < callUids.length; i++) {
          if (usedCall[i] !== true && turn.toolCalls[i].name === img.toolName) {
            target = i;
            break;
          }
        }
      }
      if (target < 0) {
        continue;
      }
      usedCall[target] = true;
      const imgPlan: HostPlan = await host.recordToolImage(callUids[target], img);
      if (!imgPlan.ok && imgPlan.code !== 'NO_IMAGE') {
        throw new Error('KERNEL_TOOL_IMAGE_FAILED:' + imgPlan.code);
      }
    }
    this.kernelToolBatchId = '';
    this.kernelToolCallUids = [];
  }

  private buildWorkLoopMessages(conv: Conversation, readOnly: boolean = false): LoopMessage[] {
    let messages: LoopMessage[] = [];
    messages.push(LoopMessage.system(this.modeSystemPrompt(conv.mode)));
    let projection: ContextProjection =
      ContextCheckpointLogic.project(conv.messages, conv.contextState);
    if (!readOnly && conv.contextState.checkpoint !== null && !projection.checkpointUsed) {
      // 历史被编辑/重生成或检查点损坏：丢弃不可信窗口，避免摘要引用不存在的旧状态。
      conv.contextState.checkpoint = null;
      conv.contextState.usage = null;
      this.persistConversations();
    }
    let start: number = 0;
    if (projection.checkpointUsed) {
      let checkpoint: ContextCheckpoint | null = projection.checkpoint;
      if (checkpoint !== null) {
        messages.push(LoopMessage.user(ContextCheckpointLogic.formatSummaryMessage(
          checkpoint.summary, checkpoint.coveredMessageCount)));
        if (checkpoint.retained.length > 0) {
          messages.push(LoopMessage.user(CompactionRetention.PREAMBLE));
          for (let r: number = 0; r < checkpoint.retained.length; r++) {
            let retained: RetainedUserRequirement = checkpoint.retained[r];
            let retainedMessage: LoopMessage = LoopMessage.user(retained.content);
            retainedMessage.sourceMessageId = retained.messageId;
            messages.push(retainedMessage);
          }
        }
        start = projection.suffixStartIndex;
      }
    }

    // 只把窗口内最近 3 条用户消息的图片重新注入请求；更早图片仍可由工作区 read_file 找回。
    let userTotal: number = 0;
    for (let ui: number = start; ui < conv.messages.length; ui++) {
      if (conv.messages[ui].role === 'user' && conv.messages[ui].content !== '') {
        userTotal++;
      }
    }
    let userSeen: number = 0;
    for (let i: number = start; i < conv.messages.length; i++) {
      let m: Message = conv.messages[i];
      if (m.role === 'user' && m.content !== '') {
        let userMessage: LoopMessage = LoopMessage.user(m.content);
        userMessage.sourceMessageId = m.id;
        messages.push(userMessage);
        userSeen++;
        if (userTotal - userSeen < 3) {
          this.pushUserImageMessages(messages, m);
        }
      } else if (m.role === 'assistant' &&
        (m.content !== '' || m.toolCalls.length > 0 || m.reasoning !== '')) {
        // 中断遗留的空结果标记为已中断，避免模型把空串当成功。
        let sourceCalls: ToolCallRecord[] = m.toolCalls;
        let calls: ToolCallRecord[] = this.cloneToolCallsForLoop(sourceCalls);
        for (let c: number = 0; c < calls.length; c++) {
          if (calls[c].result === '') {
            this.markToolCallInterrupted(calls[c]);
            if (!readOnly && c < sourceCalls.length) {
              this.markToolCallInterrupted(sourceCalls[c]);
            }
          }
        }
        let loopMsg: LoopMessage = LoopMessage.assistant(this.assistantLoopContent(m), calls);
        loopMsg.reasoning = m.reasoning;
        loopMsg.thinkingSignature = m.thinkingSignature;
        loopMsg.redactedThinking = m.redactedThinking;
        loopMsg.reasoningItems = m.reasoningItems;
        loopMsg.reasoningFromHistory = true;
        // 从 UI 历史重建会漏掉当时未落盘的运行时快照/项目指令等合成前缀；
        // 因而所有历史 assistant 都不能证明旧签名仍绑定同一前缀，统一只保留思考正文。
        loopMsg.discardBoundReasoningState();
        loopMsg.sourceMessageId = m.id;
        messages.push(loopMsg);
      }
    }
    return messages;
  }

  private loadWorkUsageAnchor(conv: Conversation): void {
    this.lastWorkPromptTokens = 0;
    this.lastWorkPromptChars = 0;
    let anchor: ContextUsageAnchor | null = conv.contextState.usage;
    let protocol: string = LLMProtocol.pick(this.apiConfig.provider);
    if (anchor === null || anchor.promptTokens <= 0 || anchor.promptChars <= 0 ||
      anchor.provider !== this.apiConfig.provider || anchor.model !== this.apiConfig.model ||
      (anchor.protocol !== '' && anchor.protocol !== protocol)) {
      return;
    }
    this.lastWorkPromptTokens = anchor.promptTokens;
    this.lastWorkPromptChars = anchor.promptChars;
  }

  private appendTurnStartEvent(conv: Conversation, lastUserText: string,
    messages: LoopMessage[], loopMode: string): void {
    if (this.context === null) {
      return;
    }
    let threshold: number = Constants.WORK_CONTEXT_WINDOW_TOKENS *
      Constants.WORK_COMPACT_TOKEN_RATIO;
    let requestChars: number = this.estimateWorkRequestChars(messages, loopMode);
    let decision = ContextCheckpointLogic.budgetDecision(requestChars,
      this.lastWorkPromptTokens, this.lastWorkPromptChars, threshold,
      Constants.WORK_CONTEXT_MAX_CHARS);
    let payload: Record<string, Object> = {
      'user': lastUserText,
      'protocol': LLMProtocol.pick(this.apiConfig.provider),
      'contextChars': requestChars,
      'contextEstimatedTokens': decision.estimatedTokens,
      'contextThresholdTokens': threshold,
      'contextTokenRatio': decision.tokenRatio,
      'overBudget': decision.overBudget
    };
    if (AgentLoopService.lastPromptBudget !== null) {
      // 静态系统提示预算单独留作诊断，字段名不再冒充整次请求的上下文预算。
      payload['systemPromptBudget'] = AgentLoopService.lastPromptBudget;
    }
    SessionLogService.append(this.context, conv.id, 'turn_start', payload);
  }

  private recordWorkUsage(conv: Conversation, turn: LoopTurnResult, requestChars: number): void {
    if (turn.promptTokens <= 0) {
      return;
    }
    let actualChars: number = turn.requestChars > 0 ? turn.requestChars : requestChars;
    this.lastWorkPromptTokens = turn.promptTokens;
    this.lastWorkPromptChars = actualChars;
    let anchor: ContextUsageAnchor = new ContextUsageAnchor();
    anchor.provider = this.apiConfig.provider;
    anchor.model = this.apiConfig.model;
    anchor.protocol = turn.requestProtocol !== '' ? turn.requestProtocol :
      LLMProtocol.pick(this.apiConfig.provider);
    anchor.promptTokens = turn.promptTokens;
    anchor.promptChars = actualChars;
    anchor.updatedAt = Date.now();
    conv.contextState.usage = anchor;
    this.persistConversations();
  }

  // 安全边界按 FIFO 消费插话与控制命令：普通文本进入模型历史，`/compact` 只压缩当前
  // live window，绝不作为用户补充文本发给模型。压缩期间新到条目留在队列给下一边界。
  private async consumePendingSteerActions(messages: LoopMessage[], conv: Conversation,
    metrics: LoopMetrics, boundarySignal: AbortSignal): Promise<SteerBoundaryOutcome> {
    let outcome: SteerBoundaryOutcome = new SteerBoundaryOutcome();
    const host: ContextConversationHost | null = this.currentKernelHost(conv);
    do {
      // 旧运行晚到安全边界时不得取走新任务刚入队的用户输入。
      if (boundarySignal.aborted || this.abortSignal !== boundarySignal) {
        outcome.aborted = true;
        break;
      }
      let actions: SteerAction[] = this.workSteerQueue.drainActions();
      if (actions.length === 0) {
        break;
      }
      outcome.actionCount += actions.length;
      for (let i: number = 0; i < actions.length; i++) {
        if (boundarySignal.aborted) {
          outcome.aborted = true;
          break;
        }
        let action: SteerAction = actions[i];
        if (action.kind === SteerAction.COMPACT) {
          outcome.compactRequested = true;
          promptAction.showToast({ message: '正在安全边界压缩上下文…', duration: 2000 });
          this.compactBoundaryRunId++;
          let operationId: number = this.compactBoundaryRunId;
          this.compactAtBoundaryRunning = true;
          let compacted: WorkCompactionOutcome = new WorkCompactionOutcome();
          let unexpectedError: string = '';
          try {
            if (host !== null) {
              compacted = await this.kernelCompactIfNeeded(
                host, messages, conv, true, true, boundarySignal, 'boundary');
            } else {
              compacted = await this.compactWorkHistoryIfNeeded(
                messages, true, conv.mode, conv, true, boundarySignal);
            }
          } catch (e) {
            let err: Error = e as Error;
            unexpectedError = err.message !== undefined && err.message !== '' ?
              err.message : '未知错误';
          } finally {
            if (this.compactBoundaryRunId === operationId) {
              this.compactAtBoundaryRunning = false;
            }
          }
          if (boundarySignal.aborted) {
            outcome.aborted = true;
            break;
          }
          if (unexpectedError === '' && compacted.persisted) {
            metrics.recordCompaction();
            promptAction.showToast({
              message: '上下文已压缩：模型窗口由 ' + compacted.beforeChars.toString() +
                ' 字符缩减为 ' + compacted.afterChars.toString() + ' 字符',
              duration: 2500
            });
          } else {
            promptAction.showToast({
              message: '上下文压缩失败，已保留原历史并继续任务：' +
                (unexpectedError !== '' ? unexpectedError :
                  (compacted.error !== '' ? compacted.error : '未知错误')),
              duration: 3000
            });
          }
          continue;
        }
        let injected: LoopMessage = LoopMessage.user(SteerQueue.inject(action.text));
        if (action.sourceMessageId !== '') {
          injected.sourceMessageId = action.sourceMessageId;
        }
        if (host !== null) {
          const injectedPlan: HostPlan = host.recordUserMessage(injected.content, 'steer', action.sourceMessageId);
          if (!injectedPlan.ok) {
            throw new Error('KERNEL_STEER_FAILED:' + injectedPlan.code);
          }
        } else {
          messages.push(injected);
        }
        outcome.textCount++;
      }
      outcome.hasMore = this.workSteerQueue.hasPending();
    } while (outcome.hasMore && !boundarySignal.aborted);
    outcome.aborted = outcome.aborted || boundarySignal.aborted;
    outcome.hasMore = this.workSteerQueue.hasPending();
    if (host !== null && !outcome.aborted) {
      ChatViewModel.replaceLoopMessages(messages, host.projectLoopMessages());
    }
    return outcome;
  }

  private async executeWorkLoop(conv: Conversation): Promise<void> {
    // 每次运行独立登记 signal/所有权。停止后立即开新任务时，旧循环持有自己的 aborted
    // signal，后续检查和清理不能再看全局可变字段而误伤新任务。
    let operation: RunOwnership = this.beginRunOwnership(conv.id);
    let runSignal: AbortSignal = operation.signal;
    if (Constants.WORK_USE_DRIVER_LOOP) {
      await this.executeWorkLoopDriver(conv, operation);
      return;
    }
    this.workStateMachine.reset();
    this.workStateMachine.start();
    let metrics: LoopMetrics = new LoopMetrics();
    let traceSeq: number = 0;
    this.streamTimer = -1;
    this.workRepeatKey = '';
    this.workRepeatCount = 0;
    this.workRepeatDetector.reset();
    // 新任务从空队列开始: 上一轮遗留的插话早已进了会话历史(会随历史一起带给模型), 不会丢
    this.workSteerQueue.clear();
    this.compactBoundaryRunId++;
    this.compactAtBoundaryRunning = false;
    this.pendingAsk = null;
    if (this.context !== null) {
      SubagentService.bind(this.apiConfig, this.loopThinkingEnabled, this.loopEffortForRequest,
        (ctx: common.UIAbilityContext, cid: string, name: string, argsJson: string,
          abortSignal?: AbortSignal | null): Promise<ToolExecResult> => {
          let signal: AbortSignal | null =
            abortSignal !== undefined && abortSignal !== null ? abortSignal : null;
          return WorkToolRunner.execute(ctx, cid, name, argsJson, signal);
        });
    }

    let turnToolEvents: Record<string, Object>[] = [];

    try {
      // 模型窗口由检查点投影；完整 UI 历史仍保留在 conv.messages 中供展示和回溯。
      let messages: LoopMessage[] = this.buildWorkLoopMessages(conv);
      this.loadWorkUsageAnchor(conv);

      // 会话事件日志(对齐 dsh append-only session log): turn/start 留痕
      let lastUserText: string = '';
      for (let i: number = conv.messages.length - 1; i >= 0; i--) {
        if (conv.messages[i].role === 'user' && conv.messages[i].content !== '') {
          lastUserText = conv.messages[i].content;
          break;
        }
      }
      if (this.ownsRun(operation)) {
        this.appendTurnStartEvent(conv, lastUserText, messages, conv.mode);
      }
      let turnEndStatus: string = 'complete';
      let finalAnswerText: string = '';

      let step: number = 0;
      for (step = 0; step < Constants.WORK_MAX_STEPS; step++) {
        if (runSignal.aborted || !this.ownsRun(operation)) {
          turnEndStatus = 'aborted';
          break;
        }
        if (this.context === null) {
          break;
        }
        let ctx: common.UIAbilityContext = this.context;
        // 本轮独立消息: 本轮的思考/工具/文本都挂在这一条上
        let turnMsg: Message = Message.ofAssistant(generateMessageId(), '');
        conv.messages.push(turnMsg);
        this.streamTarget = turnMsg;
        this.persistConversations();
        this.notifyUIChange();

        // 上下文预算管理(缓存感知): 超预算先无模型剪枝, 再前缀复用式压缩, 最后整条裁剪。
        // assistant 与其工具结果在同一条消息内, 压缩/裁剪都不会拆散协议对;
        // 任务清单与工作区文件不参与压缩, 始终可由模型 read_file 找回。
        let compactOutcome: WorkCompactionOutcome =
          await this.compactWorkHistoryIfNeeded(
            messages, false, conv.mode, conv, false, runSignal);
        if (runSignal.aborted || !this.ownsRun(operation)) {
          turnEndStatus = 'aborted';
          break;
        }
        if (compactOutcome.compacted) {
          metrics.recordCompaction();
        }
        // 运行时快照(取代旧的系统提示词内嵌刷新): 内容与历史末尾快照一致时不追加,
        // 请求前缀保持逐字节稳定——这是跨轮 KV 缓存命中的关键。
        await this.appendRuntimeSnapshotIfNeeded(messages, ctx, conv.id);

        let streamStartMs: number = Date.now();
        let callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
        callbacks.onToken = (delta: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          turnMsg.content += delta;
          this.updateLiveTokenSpeed(turnMsg, streamStartMs);
          this.scheduleStreamUpdate();
        };
        callbacks.onReasoning = (text: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          turnMsg.reasoning = text;
          this.updateLiveTokenSpeed(turnMsg, streamStartMs);
          this.scheduleStreamUpdate();
        };
        callbacks.onToolCalls = (calls: ToolCallRecord[]): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          // 模型生成调用参数的过程中即时同步到时间线(preparing 态),
          // 由 WorkTurnView 的流式定时器在 33ms 内上屏, 不等整轮响应结束
          for (let i: number = 0; i < calls.length; i++) {
            let call: ToolCallRecord = calls[i];
            if (call.name === '' || turnMsg.toolCalls.indexOf(call) >= 0) {
              continue;
            }
            turnMsg.toolCalls.push(call);
            call.preparing = true;
          }
        };
        callbacks.onUsage = (speed: number, hit: number): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          if (speed > 0) {
            turnMsg.tokenSpeed = speed;
          }
          if (hit >= 0) {
            turnMsg.cacheHitRate = hit;
          }
          this.scheduleStreamUpdate();
        };

        callbacks.onRetry = (attempt: number, reason: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          metrics.recordRetry();
          // 重试会重新流式输出: 清掉上一次尝试已流出的正文/思考/未完成工具行, 避免"旧半截 + 新全文"。
          // 重试提示只做临时 toast, 不写进回答正文 —— 正文里的话会永久留在消息里, 很难看。
          turnMsg.content = '';
          turnMsg.reasoning = '';
          turnMsg.toolCalls = [];
          this.scheduleStreamUpdate();
          promptAction.showToast({
            message: reason + '，正在自动重试(第 ' + attempt.toString() + ' 次)…',
            duration: 3000
          });
        };

        // 请求成功后再读取实际历史字符量：若中途做过溢出强制压缩，
        // usage 对应的已是压缩后的重试请求，不能在调用前提前取字符数。
        let turn: LoopTurnResult = await this.runStepWithOverflowRetry(
          messages, turnMsg, callbacks, ctx, conv, (): void => {
            // 上下文超限强制压缩后重试: 清掉上一次尝试已流出的部分工具行
            metrics.recordCompaction();
            turnMsg.toolCalls = [];
          }, runSignal);
        // Anthropic 思考块签名 / 加密思考块、Responses reasoning item 随消息持久化：
        // 下一轮（含重启后）回传思考时必须原样携带。
        turnMsg.thinkingSignature = turn.thinkingSignature;
        turnMsg.redactedThinking = turn.redactedThinking;
        turnMsg.reasoningItems = turn.reasoningItems;
        if (runSignal.aborted || !this.ownsRun(operation)) {
          turnEndStatus = 'aborted';
          this.finalizeWorkTurn(turnMsg, true, conv);
          break;
        }
        // 评估指标: 每轮记录是否携带工具调用(无工具调用的轮次计为无效步)
        metrics.recordTurn(turn.toolCalls.length > 0);
        this.recordWorkUsage(conv, turn, loopMsgChars(messages));
        this.lastTurnTokens = turn.usage.totalTokens();
        this.lastTurnCostText = ChatViewModel.formatUsageCost(turn.usage);
        // 步骤事件留痕(assistant 内容 + 思考摘要 + 调用清单)
        if (ctx !== null) {
          let callsForLog: Object[] = [];
          for (let i: number = 0; i < turn.toolCalls.length; i++) {
            let callLog: Record<string, Object> = {
              'id': turn.toolCalls[i].id,
              'name': turn.toolCalls[i].name,
              'args': turn.toolCalls[i].argsJson.substring(0, 2000)
            };
            callsForLog.push(callLog);
          }
          let logPayload: Record<string, Object> = {
            'step': step,
            'content': turn.content,
            'reasoning': turn.reasoning.length > Constants.WORK_LOG_REASONING_CHARS ?
              turn.reasoning.substring(0, Constants.WORK_LOG_REASONING_CHARS) +
              '…(已截断)' : turn.reasoning,
            'toolCalls': callsForLog,
            'finishReason': turn.finishReason
          };
          SessionLogService.append(ctx, conv.id, 'assistant_message', logPayload);
        }

        // 单轮评估: 由纯决策层 WorkLoopPlanner 决定下一步(工具/收尾/压缩/中止)
        let planInfo: WorkLoopTurnInfo = new WorkLoopTurnInfo();
        planInfo.toolCallsCount = turn.toolCalls.length;
        planInfo.contentLength = turn.content.length;
        planInfo.finishReason = turn.finishReason;
        planInfo.aborted = runSignal.aborted || !this.ownsRun(operation);
        let plan = WorkLoopPlanner.decide(planInfo);
        if (plan.action === WorkLoopStep.FINISH) {
          // 收尾前先看插话队列: 有插话时"收尾"就是最近的安全插话点 —— 本轮 assistant 已完整落地,
          // 先按 FIFO 处理普通补充与 `/compact`, 有补充时再跑一轮。
          let finishBoundary: SteerBoundaryOutcome | null = null;
          let maxTokensHandled: boolean = false;
          if (this.workSteerQueue.hasPending()) {
            this.finalizeWorkTurn(turnMsg, false, conv);
            messages.push(LoopMessage.fromTurn(turn, turnMsg.id));
            if (!this.workSteerQueue.hasPendingText() &&
              LoopDecisions.shouldBreakOnMaxTokens(turn.finishReason)) {
              metrics.recordMaxTokens();
              let tailNote: string = this.needsUiContinuation(conv) ?
                ' 本轮输出达到模型上限(max tokens), 界面还没成形, 正在自动重新生成…' :
                ' 本轮输出达到模型上限(max tokens), 已自动收尾。发送"继续"接着输出。';
              this.appendTurnNote(turnMsg, tailNote);
              turnEndStatus = 'max_tokens';
              maxTokensHandled = true;
            }
            finishBoundary = await this.consumePendingSteerActions(
              messages, conv, metrics, runSignal);
            if (finishBoundary.aborted || runSignal.aborted || !this.ownsRun(operation)) {
              turnEndStatus = 'aborted';
              break;
            }
            if (finishBoundary.textCount > 0) {
              continue;
            }
          } else {
            this.finalizeWorkTurn(turnMsg, false, conv);
          }
          finalAnswerText = turn.content;
          // 粘性 max-tokens(对齐 dsh): 输出顶到上限即收尾并提示续跑
          if (!maxTokensHandled && LoopDecisions.shouldBreakOnMaxTokens(turn.finishReason)) {
            metrics.recordMaxTokens();
            let tailNote: string = this.needsUiContinuation(conv) ?
              ' 本轮输出达到模型上限(max tokens), 界面还没成形, 正在自动重新生成…' :
              ' 本轮输出达到模型上限(max tokens), 已自动收尾。发送"继续"接着输出。';
            this.appendTurnNote(turnMsg, tailNote);
            turnEndStatus = 'max_tokens';
          }
          break;
        }

        // 工具轮: 连续的“只读或并行安全”调用经有界滚动池并发执行(上限 WORK_MAX_PARALLEL_TOOLS,
        // UI 按完成顺序展示, 给模型的 tool_result 仍按模型顺序提交), 其余调用逐个执行(对齐 dsh 的 exclusive/parallel 调度)。
        // subagent 为并行安全工具: 独立上下文/独立 LLM 循环, 多个子代理可并行派发。
        // fromTurn 携带思考文本与签名: Anthropic 思考模式下下一轮请求需回传 thinking 块
        let turnLoopMsg: LoopMessage = LoopMessage.fromTurn(turn, turnMsg.id);
        let imageAtts: ToolImageAttachment[] = [];
        let reminders: string[] = [];
        let parallelFlags: boolean[] = [];
        for (let f: number = 0; f < turn.toolCalls.length; f++) {
          parallelFlags.push(this.isParallelizableToolCall(turn.toolCalls[f]));
        }
        let groups: ScheduledGroup[] = ToolScheduler.schedule(
          parallelFlags, Constants.WORK_MAX_PARALLEL_TOOLS, Constants.WORK_ALLOW_PARALLEL_TOOLS);
        for (let g: number = 0; g < groups.length; g++) {
          let group: ScheduledGroup = groups[g];
          let ci: number = group.start;
          let gj: number = ci + group.count;
          if (runSignal.aborted || !this.ownsRun(operation)) {
            break;
          }
          let headCall: ToolCallRecord = turn.toolCalls[ci];
          if (group.parallel) {
            // 并行组: 先整体展示“执行中”状态, 再经有界滚动池并发执行;
            // 谁先完成谁先回填结果/刷新 UI(不再按模型顺序等待); 给模型的 tool_result 仍按原顺序保留。
            for (let k: number = ci; k < gj; k++) {
              this.ensureToolRecordOnTimeline(turnMsg, turn.toolCalls[k]);
            }
            for (let k: number = ci; k < gj; k++) {
              // 模型参数已生成完: 未启动的进入“等待中”, 已启动的进入“执行中”
              turn.toolCalls[k].preparing = false;
            }
            this.persistConversations();
            this.notifyUIChange();
            // 先让"执行中"工具行上屏, 再开始可能长时间占用主线程的同步工具执行
            await this.sleep(30);
            let groupCount: number = gj - ci;
            let poolSize: number = ToolScheduler.poolSize(group, Constants.WORK_MAX_PARALLEL_TOOLS);
            let nextIdx: number = poolSize;
            let remaining: number = groupCount;
            await new Promise<void>((resolve: () => void, _reject: (e: Error) => void): void => {
              let finishExec = (cur: ToolCallRecord, exec: ToolExecResult, execStart: number): void => {
                this.applyToolResult(ctx, conv.id, cur, exec, execStart);
                metrics.recordToolCall(!cur.isError, cur.timeout, cur.cancelled, cur.schemaError);
                if (cur.name === 'subagent') {
                  metrics.recordSubagentCall();
                }
                if (cur.traceId === '') {
                  cur.traceId = 'call-' + traceSeq.toString();
                }
                traceSeq++;
                this.appendExecImage(imageAtts, cur.name, cur.argsJson, exec);
                if (ctx !== null) {
                  let toolEvent: Record<string, Object> = {
                    'step': step,
                    'name': cur.name,
                    'ok': !cur.isError,
                    'durationMs': cur.durationMs,
                    'timeout': cur.timeout,
                    'cancelled': cur.cancelled,
                    'schemaError': cur.schemaError,
                    'traceId': cur.traceId,
                    'result': cur.result
                  };
                  turnToolEvents.push(toolEvent);
                  SessionLogService.append(ctx, conv.id, 'tool_result', toolEvent);
                }
                let reminder: string = this.noteWorkRepeat(cur);
                if (reminder !== '') {
                  reminders.push(reminder);
                }
                this.persistConversations();
                this.notifyUIChange();
                remaining--;
                if (remaining === 0) {
                  resolve();
                  return;
                }
                if (nextIdx < groupCount) {
                  let n: number = nextIdx;
                  nextIdx++;
                  launchOne(n);
                }
              };
              let launchOne = (idx: number): void => {
                let cur: ToolCallRecord = turn.toolCalls[ci + idx];
                let execStart: number = Date.now();
                // 每个调用只允许完成一次(成功或失败二选一), 防止 then 处理器内部抛错时
                // 被 catch 再次回填导致计数重复
                let settled: boolean = false;
                let finishOnce = (exec: ToolExecResult): void => {
                  if (settled) {
                    return;
                  }
                  settled = true;
                  finishExec(cur, exec, execStart);
                };
                cur.preparing = false;
                cur.started = true;
                WorkToolRunner.execute(ctx, conv.id, cur.name, cur.argsJson, runSignal)
                  .then((exec: ToolExecResult): void => {
                    finishOnce(exec);
                  })
                  .catch((e: Error): void => {
                    let exec: ToolExecResult = new ToolExecResult();
                    exec.ok = false;
                    let msg: string = e.message !== undefined ? e.message : '并行工具执行失败';
                    exec.output = 'ERROR: ' + msg;
                    finishOnce(exec);
                  });
              };
              for (let k: number = 0; k < poolSize; k++) {
                launchOne(k);
              }
              this.notifyUIChange();
            });
            // 并行组也可能产生 .spill 溢出文件, 组结束后同样刷新面板
            await this.refreshWorkspace();
          } else {
            this.ensureToolRecordOnTimeline(turnMsg, headCall);
            this.persistConversations();
            this.notifyUIChange();
            await this.sleep(30);
            headCall.preparing = false;
            headCall.started = true;
            this.notifyUIChange();
            let execStart: number = Date.now();
            let exec: ToolExecResult = await WorkToolRunner.execute(
              ctx, conv.id, headCall.name, headCall.argsJson, runSignal);
            this.applyToolResult(ctx, conv.id, headCall, exec, execStart);
            metrics.recordToolCall(!headCall.isError, headCall.timeout, headCall.cancelled, headCall.schemaError);
            if (headCall.name === 'subagent') {
              metrics.recordSubagentCall();
            }
            if (headCall.traceId === '') {
              headCall.traceId = 'call-' + traceSeq.toString();
            }
            traceSeq++;
            this.appendExecImage(imageAtts, headCall.name, headCall.argsJson, exec);
            if (WorkFileService.isMutatingTool(headCall.name) || headCall.name === 'subagent') {
              await this.refreshWorkspace();
            }
            if (ctx !== null) {
              let toolEvent: Record<string, Object> = {
                'step': step,
                'name': headCall.name,
                'ok': !headCall.isError,
                'durationMs': headCall.durationMs,
                'timeout': headCall.timeout,
                'cancelled': headCall.cancelled,
                'schemaError': headCall.schemaError,
                'traceId': headCall.traceId,
                'result': headCall.result
              };
              turnToolEvents.push(toolEvent);
              SessionLogService.append(ctx, conv.id, 'tool_result', toolEvent);
            }
            let reminder: string = this.noteWorkRepeat(headCall);
            if (reminder !== '') {
              reminders.push(reminder);
            }
            this.persistConversations();
            this.notifyUIChange();
          }
        }
        if (runSignal.aborted || !this.ownsRun(operation)) {
          turnEndStatus = 'aborted';
          this.finalizeWorkTurn(turnMsg, true, conv);
          break;
        }
        this.finalizeWorkTurn(turnMsg, false, conv);
        // 本轮(assistant + 工具结果)进入下一轮请求历史
        messages.push(turnLoopMsg);
        // view_image: 每张图各作为一条多模态用户消息注入(逐张追加, 不覆盖),
        // 图片不能塞进 tool_result —— 三种协议的工具结果通道都只能带文本。
        AgentLoopService.appendToolImageMessages(messages, imageAtts);
        // 重复调用提醒在本轮结果之后追加, 时序上紧跟触发它的那轮工具调用
        for (let r: number = 0; r < reminders.length; r++) {
          messages.push(LoopMessage.user(reminders[r]));
        }
        // 本轮工具结果已全部落地: 按 FIFO 注入普通补充，并在命令位置压缩 live window。
        let boundary: SteerBoundaryOutcome =
          await this.consumePendingSteerActions(messages, conv, metrics, runSignal);
        if (boundary.aborted || runSignal.aborted || !this.ownsRun(operation)) {
          turnEndStatus = 'aborted';
          break;
        }
      }

      // 步数耗尽: 在最后一条消息上标注(防失控保险, 正常长任务触不到)
      if (this.ownsRun(operation) && step >= Constants.WORK_MAX_STEPS && conv.messages.length > 0) {
        turnEndStatus = 'max_steps';
        let last: Message = conv.messages[conv.messages.length - 1];
        if (last.role === 'assistant') {
          this.appendTurnNote(last, ' 已连续执行 ' + Constants.WORK_MAX_STEPS.toString() +
            ' 轮工具调用(防失控保险), 发送"继续"可接着执行。');
        }
      }
      if (this.context !== null && this.ownsRun(operation)) {
        SessionLogService.append(this.context, conv.id, 'turn_end', {
          'status': turnEndStatus,
          'metrics': metrics.snapshot()
        });
        this.appendToolLatencyEvents(conv, turnToolEvents);
      }
      if (finalAnswerText !== '' && this.ownsRun(operation)) {
        this.maybeGenerateTitle(conv, lastUserText, finalAnswerText);
      }
    } catch (e) {
      let err: Error = e as Error;
      if (this.ownsRun(operation)) {
        let userMsg: string = '';
        if (err instanceof LoopError && (err as LoopError).userMessage !== '') {
          userMsg = (err as LoopError).userMessage;
        }
        let msg: string = userMsg !== '' ? userMsg :
          (err.message !== undefined ? err.message : '任务执行失败');
        let last: Message | null = conv.messages.length > 0 ? conv.messages[conv.messages.length - 1] : null;
        if (last !== null && last.role === 'assistant') {
          this.appendTurnNote(last, '【请求失败】' + msg);
        } else {
          let errMsg: Message = Message.ofAssistant(generateMessageId(), '【请求失败】' + msg);
          errMsg.displayContent = errMsg.content;
          conv.messages.push(errMsg);
        }
        if (this.context !== null) {
          SessionLogService.append(this.context, conv.id, 'turn_end',
            { 'status': 'error', 'error': msg, 'metrics': metrics.snapshot() });
          this.appendToolLatencyEvents(conv, turnToolEvents);
        }
      }
    } finally {
      // 只有仍拥有运行权的操作才能清理全局 stream/timer/state。stop 后立即启动的新任务
      // 已有新的 RunOwnership；旧 finally 即使晚到也只能静默退出。
      if (this.activeRun === operation) {
        this.markStreamEnd();
        if (runSignal.aborted) {
          this.workStateMachine.abort();
          this.workStateMachine.aborted();
        } else {
          this.workStateMachine.finish();
        }
        this.activeRun = null;
        this.streamTarget = null;
        this.pendingAsk = null;
        AskUserBridge.cancelAll();
        if (this.streamTimer !== -1) {
          clearTimeout(this.streamTimer);
          this.streamTimer = -1;
        }
        this.persistConversations();
        this.notifyUIChange();
        // 运行期间会话被删掉的话, 上面这些写盘动作可能已经把工作区目录重新建出来了 —— 补删一次
        this.reapDeletedConversation(conv.id);
      }
    }
  }


private async executeWorkLoopDriver(conv: Conversation, operation: RunOwnership): Promise<void> {
    let runSignal: AbortSignal = operation.signal;
    this.workStateMachine.reset();
    this.workStateMachine.start();
    let metrics: LoopMetrics = new LoopMetrics();
    let traceSeq: number = 0;
    this.streamTimer = -1;
    this.workRepeatKey = '';
    this.workRepeatCount = 0;
    this.workRepeatDetector.reset();
    // 新任务从空队列开始: 上一轮遗留的插话早已进了会话历史(会随历史一起带给模型), 不会丢
    this.workSteerQueue.clear();
    this.compactBoundaryRunId++;
    this.compactAtBoundaryRunning = false;
    this.pendingAsk = null;
    if (this.context !== null) {
      SubagentService.bind(this.apiConfig, this.loopThinkingEnabled, this.loopEffortForRequest,
        (ctx: common.UIAbilityContext, cid: string, name: string, argsJson: string,
          abortSignal?: AbortSignal | null): Promise<ToolExecResult> => {
          let signal: AbortSignal | null =
            abortSignal !== undefined && abortSignal !== null ? abortSignal : null;
          return WorkToolRunner.execute(ctx, cid, name, argsJson, signal);
        });
    }

    let turnToolEvents: Record<string, Object>[] = [];

    try {
      if (this.context !== null) {
        const host: ContextConversationHost = this.ensureKernelHost(conv);
        this.kernelHost = host;
        this.kernelHostConvId = conv.id;
        const bindPlan: HostPlan = await host.ensureEndpointBindings();
        if (!bindPlan.ok) {
          throw new Error('CONTEXT_ATTACHMENT_BINDING_FAILED:' + bindPlan.code);
        }
        const storage = host.storageReport();
        if (storage.level === 'soft_warning') {
          SessionLogService.append(this.context, conv.id, 'storage_warning',
            { 'bytes': storage.totalBytes, 'softLimit': storage.softLimitBytes, 'hardLimit': storage.hardLimitBytes });
        }
      }
      let messages: LoopMessage[] = this.kernelHost !== null ?
        this.kernelHost.buildLoopMessages(conv) : this.buildWorkLoopMessages(conv);
      this.loadWorkUsageAnchor(conv);

      // 会话事件日志(对齐 dsh append-only session log): turn/start 留痕
      let lastUserText: string = '';
      for (let i: number = conv.messages.length - 1; i >= 0; i--) {
        if (conv.messages[i].role === 'user' && conv.messages[i].content !== '') {
          lastUserText = conv.messages[i].content;
          break;
        }
      }
      if (this.ownsRun(operation)) {
        this.appendTurnStartEvent(conv, lastUserText, messages, conv.mode);
      }
      let turnEndStatus: string = 'complete';
      let finalAnswerText: string = '';

      let step: number = 0;
      let state: WorkLoopStepState = new WorkLoopStepState();
      // 自动续写: 交互模式下的界面块可能被输出上限截断(块没闭合), 此时自动追补一轮请求把它写完。
      // 最多 Constants.UI_CONTINUE_MAX_ROUNDS 轮, 且每个界面块只补一次, 避免死循环。
      let continueRounds: number = 0;
      let startStep: number = 0;
      let res = await WorkLoopDriverBridge.runWithStep(async (i: number): Promise<WorkLoopTurnInfo> => {
        return await this.runDriverStep(conv, messages, metrics, turnToolEvents, state,
          i + startStep, runSignal, operation);
      }, Constants.WORK_MAX_STEPS, (s: number, action: string, reason?: string): void => {
        if (this.context !== null) {
          SessionLogService.append(this.context, conv.id, 'driver_step',
            { 'step': s, 'action': action, 'reason': reason !== undefined ? reason : '' });
        }
      });
      while (this.ownsRun(operation) &&
        continueRounds < Constants.UI_CONTINUE_MAX_ROUNDS &&
        this.needsUiContinuation(conv) && messages.length > 0) {
        continueRounds++;
        if (this.context !== null) {
          SessionLogService.append(this.context, conv.id, 'ui_continue', { 'round': continueRounds });
        }
        // 首选: 单独请求一份界面程序(不带工具、低推理档), 从根本上绕开
        // "聊天输出里写长程序被截断/模型忘了写 root"的问题。
        let programText: string = '';
        try {
          programText = await AgentLoopService.generateUiProgram(
            this.apiConfig, messages, runSignal);
        } catch (e) {
          programText = '';
        }
        if (runSignal.aborted || !this.ownsRun(operation)) {
          break;
        }
        let uiMsgId: string = generateMessageId();
        if (programText !== '') {
          let blockText: string = '```' + GuncatUiLang.FENCE_LANG + '\n' + programText + '\n```';
          let uiMsg: Message = Message.ofAssistant(uiMsgId, blockText);
          uiMsg.displayContent = '（界面已重新生成）';
          conv.messages.push(uiMsg);
          this.persistConversations();
          this.notifyUIChange();
          // 让下一轮请求也能看到这份界面(保持历史完整)
          let uiLoopMsg: LoopMessage = LoopMessage.assistant(blockText, []);
          uiLoopMsg.sourceMessageId = uiMsg.id;
          messages.push(uiLoopMsg);
          if (this.kernelHost !== null) {
            this.kernelHost.ingestConversation(conv);
          }
          break;
        }
        // 兜底: 单独生成也失败, 退回"文本续写"路径(让模型接着把界面写完)
        let continueText: string = Constants.UI_CONTINUE_MESSAGE;
        let continueMsg: Message = Message.ofUser(uiMsgId, continueText,
          '（界面输出被截断，已自动续写）', []);
        conv.messages.push(continueMsg);
        let continueLoopMsg: LoopMessage = LoopMessage.user(continueText);
        continueLoopMsg.sourceMessageId = continueMsg.id;
        if (this.kernelHost !== null) {
          const continuePlan: HostPlan = this.kernelHost.recordUserMessage(continueText, 'harness', continueMsg.id);
          if (!continuePlan.ok) {
            throw new Error('KERNEL_CONTINUE_FAILED:' + continuePlan.code);
          }
        } else {
          messages.push(continueLoopMsg);
        }
        this.persistConversations();
        this.notifyUIChange();
        startStep = startStep + Math.max(1, res.steps);
        state = new WorkLoopStepState();
        this.markStreamStart();
        res = await WorkLoopDriverBridge.runWithStep(async (i: number): Promise<WorkLoopTurnInfo> => {
          return await this.runDriverStep(conv, messages, metrics, turnToolEvents, state,
            i + startStep, runSignal, operation);
        }, Constants.WORK_MAX_STEPS, (s: number, action: string, reason?: string): void => {
          if (this.context !== null) {
            SessionLogService.append(this.context, conv.id, 'driver_step',
              { 'step': s, 'action': action, 'reason': reason !== undefined ? reason : '' });
          }
        });
      }
      // 收尾竞态兜底: 循环已经决定收尾(或界面续写)之后才到达的插话, 队列里还留着。
      // 这时不能再"等下一轮"——下一轮开始会清空队列; 也不能塞进已经定稿的历史。
      // 补跑有限几轮, 把插话交给模型(依然是轮边界, 不打断任何在途工具)。
      let tailSteerRounds: number = 0;
      while (this.ownsRun(operation) &&
        tailSteerRounds < Constants.WORK_STEER_TAIL_ROUNDS && this.workSteerQueue.hasPending() &&
        (!res.maxStepsReached || !this.workSteerQueue.hasPendingText())) {
        tailSteerRounds++;
        let tailBoundary: SteerBoundaryOutcome =
          await this.consumePendingSteerActions(messages, conv, metrics, runSignal);
        if (this.context !== null) {
          SessionLogService.append(this.context, conv.id, 'steer_tail',
            { 'round': tailSteerRounds, 'count': tailBoundary.actionCount });
        }
        if (tailBoundary.aborted || runSignal.aborted || !this.ownsRun(operation) ||
          (tailBoundary.textCount === 0 && !this.workSteerQueue.hasPending())) {
          break;
        }
        startStep = startStep + Math.max(1, res.steps);
        state = new WorkLoopStepState();
        this.markStreamStart();
        res = await WorkLoopDriverBridge.runWithStep(async (i: number): Promise<WorkLoopTurnInfo> => {
          return await this.runDriverStep(conv, messages, metrics, turnToolEvents, state,
            i + startStep, runSignal, operation);
        }, Constants.WORK_MAX_STEPS, (s: number, action: string, reason?: string): void => {
          if (this.context !== null) {
            SessionLogService.append(this.context, conv.id, 'driver_step',
              { 'step': s, 'action': action, 'reason': reason !== undefined ? reason : '' });
          }
        });
      }
      if (res.maxStepsReached) {
        step = Constants.WORK_MAX_STEPS;
      }
      turnEndStatus = state.turnEndStatus;
      finalAnswerText = state.finalAnswerText;
      if (this.context !== null && this.ownsRun(operation)) {
        SessionLogService.append(this.context, conv.id, 'driver_summary', {
          'steps': res.steps, 'toolSteps': res.toolSteps, 'textSteps': res.textSteps,
          'compactSteps': res.compactSteps, 'steerSteps': res.steerSteps, 'retries': res.retries,
          'steerTailRounds': tailSteerRounds,
          'aborted': res.aborted, 'maxStepsReached': res.maxStepsReached,
          'finalReason': res.finalReason, 'finalState': res.finalState
        });
      }

      // 步数耗尽: 在最后一条消息上标注(防失控保险, 正常长任务触不到)
      if (this.ownsRun(operation) && step >= Constants.WORK_MAX_STEPS && conv.messages.length > 0) {
        turnEndStatus = 'max_steps';
        let last: Message = conv.messages[conv.messages.length - 1];
        if (last.role === 'assistant') {
          this.appendTurnNote(last, ' 已连续执行 ' + Constants.WORK_MAX_STEPS.toString() +
            ' 轮工具调用(防失控保险), 发送"继续"可接着执行。');
        }
      }
      if (this.context !== null && this.ownsRun(operation)) {
        SessionLogService.append(this.context, conv.id, 'turn_end', {
          'status': turnEndStatus,
          'metrics': metrics.snapshot()
        });
        this.appendToolLatencyEvents(conv, turnToolEvents);
      }
      if (finalAnswerText !== '' && this.ownsRun(operation)) {
        this.maybeGenerateTitle(conv, lastUserText, finalAnswerText);
      }
    } catch (e) {
      let err: Error = e as Error;
      if (this.kernelHost !== null) {
        if (this.kernelTurnAttemptId !== '') {
          this.kernelHost.failAttempt(this.kernelTurnAttemptId, 'run_failed');
          this.kernelTurnAttemptId = '';
        }
        if (this.kernelToolBatchId !== '') {
          this.kernelHost.abortToolBatch(this.kernelToolBatchId, '任务执行失败');
          this.kernelToolBatchId = '';
          this.kernelToolCallUids = [];
        }
      }
      if (this.ownsRun(operation)) {
        let userMsg: string = '';
        if (err instanceof LoopError && (err as LoopError).userMessage !== '') {
          userMsg = (err as LoopError).userMessage;
        }
        let msg: string = userMsg !== '' ? userMsg :
          (err.message !== undefined ? err.message : '任务执行失败');
        let last: Message | null = conv.messages.length > 0 ? conv.messages[conv.messages.length - 1] : null;
        if (last !== null && last.role === 'assistant') {
          this.appendTurnNote(last, '【请求失败】' + msg);
        } else {
          let errMsg: Message = Message.ofAssistant(generateMessageId(), '【请求失败】' + msg);
          errMsg.displayContent = errMsg.content;
          conv.messages.push(errMsg);
        }
        if (this.context !== null && this.ownsRun(operation)) {
          SessionLogService.append(this.context, conv.id, 'turn_end',
            { 'status': 'error', 'error': msg, 'metrics': metrics.snapshot() });
          this.appendToolLatencyEvents(conv, turnToolEvents);
        }
      }
    } finally {
      if (this.activeRun === operation) {
        this.markStreamEnd();
        if (runSignal.aborted) {
          this.workStateMachine.abort();
          this.workStateMachine.aborted();
        } else {
          this.workStateMachine.finish();
        }
        this.activeRun = null;
        this.streamTarget = null;
        this.pendingAsk = null;
        AskUserBridge.cancelAll();
        if (this.streamTimer !== -1) {
          clearTimeout(this.streamTimer);
          this.streamTimer = -1;
        }
        this.persistConversations();
        this.notifyUIChange();
        if (this.kernelHostConvId === conv.id) {
          this.kernelHost = null;
          this.kernelHostConvId = '';
          this.kernelTurnAttemptId = '';
          this.kernelToolBatchId = '';
          this.kernelToolCallUids = [];
        }
        // 同旧路径: 收尾后再确认一次会话是否已被删除, 有就补删工作区/日志
        this.reapDeletedConversation(conv.id);
      }
    }
  }

  // 执行一次步骤请求; 若因上下文窗口超限失败(对齐 DeepSeek Harness 对
  // CONTEXT_WINDOW_EXCEEDED 的响应式压缩), 强制压缩历史后重试一次。
  // onForcedRetry: 重试前清掉上一次尝试已流出的部分工具行


  private async runDriverStep(conv: Conversation, messages: LoopMessage[], metrics: LoopMetrics,
    turnToolEvents: Record<string, Object>[], state: WorkLoopStepState, stepIndex: number,
    runSignal: AbortSignal, operation: RunOwnership): Promise<WorkLoopTurnInfo> {
let info: WorkLoopTurnInfo = new WorkLoopTurnInfo();
        if (runSignal.aborted || !this.ownsRun(operation)) {
          state.turnEndStatus = 'aborted';
          return WorkLoopStepInfoBuilder.aborted();
        }
        if (this.context === null) {
          return info;
        }
        let step: number = stepIndex;
        let lastTurn: LoopTurnResult | null = null;
        // 本轮收尾时若有插话待注入: 记下"插话续跑"的单步信息, 让驱动继续而不是结束
        let pendingSteerInfo: WorkLoopTurnInfo | null = null;
        for (let once: number = 0; once < 1; once++) {
if (runSignal.aborted || !this.ownsRun(operation)) {
          state.turnEndStatus = 'aborted';
          break;
        }
        if (this.context === null) {
          break;
        }
        let ctx: common.UIAbilityContext = this.context;
        // 本轮独立消息: 本轮的思考/工具/文本都挂在这一条上
        let turnMsg: Message = Message.ofAssistant(generateMessageId(), '');
        conv.messages.push(turnMsg);
        this.streamTarget = turnMsg;
        this.persistConversations();
        this.notifyUIChange();

        // v8 kernel path: rebuild model-visible messages from kernel state, compact inside kernel
        // (explicit invalidation only), then append host runtime snapshots at history tail on change.
        const host: ContextConversationHost | null = this.currentKernelHost(conv);
        let compactOutcome: WorkCompactionOutcome;
        if (host !== null) {
          ChatViewModel.replaceLoopMessages(messages, host.projectLoopMessages());
          compactOutcome = await this.kernelCompactIfNeeded(host, messages, conv, false, false, runSignal);
        } else {
          compactOutcome = await this.compactWorkHistoryIfNeeded(
            messages, false, conv.mode, conv, false, runSignal);
        }
        if (runSignal.aborted || !this.ownsRun(operation)) {
          state.turnEndStatus = 'aborted';
          break;
        }
        if (compactOutcome.compacted) {
          metrics.recordCompaction();
        }
        if (host !== null) {
          await this.kernelAppendRuntimeContext(host, conv, ctx);
          ChatViewModel.replaceLoopMessages(messages, host.projectLoopMessages());
        } else {
          // 运行时快照(取代旧的系统提示词内嵌刷新): 内容与历史末尾快照一致时不追加,
          // 请求前缀保持逐字节稳定——这是跨轮 KV 缓存命中的关键。
          await this.appendRuntimeSnapshotIfNeeded(messages, ctx, conv.id);
        }

        let streamStartMs: number = Date.now();
        let callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
        callbacks.onToken = (delta: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          turnMsg.content += delta;
          this.updateLiveTokenSpeed(turnMsg, streamStartMs);
          this.scheduleStreamUpdate();
        };
        callbacks.onReasoning = (text: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          turnMsg.reasoning = text;
          this.updateLiveTokenSpeed(turnMsg, streamStartMs);
          this.scheduleStreamUpdate();
        };
        callbacks.onToolCalls = (calls: ToolCallRecord[]): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          // 模型生成调用参数的过程中即时同步到时间线(preparing 态),
          // 由 WorkTurnView 的流式定时器在 33ms 内上屏, 不等整轮响应结束
          for (let i: number = 0; i < calls.length; i++) {
            let call: ToolCallRecord = calls[i];
            if (call.name === '' || turnMsg.toolCalls.indexOf(call) >= 0) {
              continue;
            }
            turnMsg.toolCalls.push(call);
            call.preparing = true;
          }
        };
        callbacks.onUsage = (speed: number, hit: number): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          if (speed > 0) {
            turnMsg.tokenSpeed = speed;
          }
          if (hit >= 0) {
            turnMsg.cacheHitRate = hit;
          }
          this.scheduleStreamUpdate();
        };

        callbacks.onRetry = (attempt: number, reason: string): void => {
          if (!this.ownsRun(operation)) {
            return;
          }
          metrics.recordRetry();
          // 重试会重新流式输出: 清掉上一次尝试已流出的正文/思考/未完成工具行, 避免"旧半截 + 新全文"。
          // 重试提示只做临时 toast, 不写进回答正文 —— 正文里的话会永久留在消息里, 很难看。
          turnMsg.content = '';
          turnMsg.reasoning = '';
          turnMsg.toolCalls = [];
          this.scheduleStreamUpdate();
          promptAction.showToast({
            message: reason + '，正在自动重试(第 ' + attempt.toString() + ' 次)…',
            duration: 3000
          });
        };

        // 请求成功后再读取实际历史字符量：若中途做过溢出强制压缩，
        // usage 对应的已是压缩后的重试请求，不能在调用前提前取字符数。
        let turn: LoopTurnResult = await this.runStepWithOverflowRetry(
          messages, turnMsg, callbacks, ctx, conv, (): void => {
            // 上下文超限强制压缩后重试: 清掉上一次尝试已流出的部分工具行
            metrics.recordCompaction();
            turnMsg.toolCalls = [];
          }, runSignal);
        lastTurn = turn;
        // Anthropic 思考块签名 / 加密思考块、Responses reasoning item 随消息持久化：
        // 下一轮（含重启后）回传思考时必须原样携带。
        turnMsg.thinkingSignature = turn.thinkingSignature;
        turnMsg.redactedThinking = turn.redactedThinking;
        turnMsg.reasoningItems = turn.reasoningItems;
        if (runSignal.aborted || !this.ownsRun(operation)) {
          if (host !== null && this.kernelTurnAttemptId !== '') {
            host.failAttempt(this.kernelTurnAttemptId, 'aborted');
            this.kernelTurnAttemptId = '';
            this.kernelToolBatchId = '';
            this.kernelToolCallUids = [];
          }
          state.turnEndStatus = 'aborted';
          this.finalizeWorkTurn(turnMsg, true, conv);
          info = WorkLoopStepInfoBuilder.aborted();
          break;
        }
        // Kernel authoritative record: assistant message (incl. reasoning payloads) + tool calls;
        // legacyRef ties the live turn to conv.messages so later idempotent ingestion skips it.
        if (host !== null) {
          const kp: HostPlan = host.completeTurn(this.kernelTurnAttemptId, turn.content, turn.reasoning,
            turn.thinkingSignature, turn.redactedThinking, turn.reasoningItems, turn.toolCalls,
            turn.finishReason, true, turn.usage.totalInput(), turn.usage.output, turnMsg.id);
          if (!kp.ok) {
            throw new Error('CONTEXT_COMPLETE_FAILED:' + kp.code);
          }
          this.kernelTurnAttemptId = '';
          this.kernelToolBatchId = kp.batchId;
          this.kernelToolCallUids = kp.callUids;
        }
        // 评估指标: 每轮记录是否携带工具调用(无工具调用的轮次计为无效步)
        metrics.recordTurn(turn.toolCalls.length > 0);
        this.recordWorkUsage(conv, turn, loopMsgChars(messages));
        this.lastTurnTokens = turn.usage.totalTokens();
        this.lastTurnCostText = ChatViewModel.formatUsageCost(turn.usage);
        // 步骤事件留痕(assistant 内容 + 思考摘要 + 调用清单)
        if (ctx !== null) {
          let callsForLog: Object[] = [];
          for (let i: number = 0; i < turn.toolCalls.length; i++) {
            let callLog: Record<string, Object> = {
              'id': turn.toolCalls[i].id,
              'name': turn.toolCalls[i].name,
              'args': turn.toolCalls[i].argsJson.substring(0, 2000)
            };
            callsForLog.push(callLog);
          }
          let logPayload: Record<string, Object> = {
            'step': step,
            'content': turn.content,
            'reasoning': turn.reasoning.length > Constants.WORK_LOG_REASONING_CHARS ?
              turn.reasoning.substring(0, Constants.WORK_LOG_REASONING_CHARS) +
              '…(已截断)' : turn.reasoning,
            'toolCalls': callsForLog,
            'finishReason': turn.finishReason
          };
          SessionLogService.append(ctx, conv.id, 'assistant_message', logPayload);
        }

        // 单轮评估: 由纯决策层 WorkLoopPlanner 决定下一步(工具/收尾/压缩/中止)
        let planInfo: WorkLoopTurnInfo = new WorkLoopTurnInfo();
        planInfo.toolCallsCount = turn.toolCalls.length;
        planInfo.contentLength = turn.content.length;
        planInfo.finishReason = turn.finishReason;
        planInfo.aborted = runSignal.aborted || !this.ownsRun(operation);
        let plan = WorkLoopPlanner.decide(planInfo);
        if (plan.action === WorkLoopStep.FINISH) {
          // 收尾前先看插话队列: 本轮 assistant 已经完整落地(没有工具在跑), 这里就是最近的安全插话点。
          // 按 FIFO 处理补充/压缩；只有确有文本补充时才让驱动再跑一轮。
          let finishBoundary: SteerBoundaryOutcome | null = null;
          let maxTokensHandled: boolean = false;
          if (this.workSteerQueue.hasPending()) {
            this.finalizeWorkTurn(turnMsg, false, conv);
            if (host === null) {
              messages.push(LoopMessage.fromTurn(turn, turnMsg.id));
            }
            if (!this.workSteerQueue.hasPendingText() &&
              LoopDecisions.shouldBreakOnMaxTokens(turn.finishReason)) {
              metrics.recordMaxTokens();
              let tailNote: string = this.needsUiContinuation(conv) ?
                ' 本轮输出达到模型上限(max tokens), 界面还没成形, 正在自动重新生成…' :
                ' 本轮输出达到模型上限(max tokens), 已自动收尾。发送"继续"接着输出。';
              this.appendTurnNote(turnMsg, tailNote);
              state.turnEndStatus = 'max_tokens';
              maxTokensHandled = true;
            }
            finishBoundary = await this.consumePendingSteerActions(
              messages, conv, metrics, runSignal);
            if (finishBoundary.aborted || runSignal.aborted || !this.ownsRun(operation)) {
              state.turnEndStatus = 'aborted';
              info = WorkLoopStepInfoBuilder.aborted();
              break;
            }
            if (finishBoundary.textCount > 0) {
              pendingSteerInfo = WorkLoopStepInfoBuilder.steer(
                finishBoundary.textCount, turn.content.length, turn.finishReason);
              break;
            }
          } else {
            this.finalizeWorkTurn(turnMsg, false, conv);
          }
          state.finalAnswerText = turn.content;
          // 粘性 max-tokens(对齐 dsh): 输出顶到上限即收尾并提示续跑
          if (!maxTokensHandled && LoopDecisions.shouldBreakOnMaxTokens(turn.finishReason)) {
            metrics.recordMaxTokens();
            let tailNote: string = this.needsUiContinuation(conv) ?
              ' 本轮输出达到模型上限(max tokens), 界面还没成形, 正在自动重新生成…' :
              ' 本轮输出达到模型上限(max tokens), 已自动收尾。发送"继续"接着输出。';
            this.appendTurnNote(turnMsg, tailNote);
            state.turnEndStatus = 'max_tokens';
          }
          info = WorkLoopStepInfoBuilder.finish(turn.content.length, turn.finishReason);
          break;
        }

        // 工具轮: 连续的“只读或并行安全”调用经有界滚动池并发执行(上限 WORK_MAX_PARALLEL_TOOLS,
        // UI 按完成顺序展示, 给模型的 tool_result 仍按模型顺序提交), 其余调用逐个执行(对齐 dsh 的 exclusive/parallel 调度)。
        // subagent 为并行安全工具: 独立上下文/独立 LLM 循环, 多个子代理可并行派发。
        // fromTurn 携带思考文本与签名: Anthropic 思考模式下下一轮请求需回传 thinking 块
        let turnLoopMsg: LoopMessage = LoopMessage.fromTurn(turn, turnMsg.id);
        let imageAtts: ToolImageAttachment[] = [];
        let reminders: string[] = [];
        let parallelFlags: boolean[] = [];
        for (let f: number = 0; f < turn.toolCalls.length; f++) {
          parallelFlags.push(this.isParallelizableToolCall(turn.toolCalls[f]));
        }
        let groups: ScheduledGroup[] = ToolScheduler.schedule(
          parallelFlags, Constants.WORK_MAX_PARALLEL_TOOLS, Constants.WORK_ALLOW_PARALLEL_TOOLS);
        for (let g: number = 0; g < groups.length; g++) {
          let group: ScheduledGroup = groups[g];
          let ci: number = group.start;
          let gj: number = ci + group.count;
          if (runSignal.aborted || !this.ownsRun(operation)) {
            break;
          }
          let headCall: ToolCallRecord = turn.toolCalls[ci];
          if (group.parallel) {
            // 并行组: 先整体展示“执行中”状态, 再经有界滚动池并发执行;
            // 谁先完成谁先回填结果/刷新 UI(不再按模型顺序等待); 给模型的 tool_result 仍按原顺序保留。
            for (let k: number = ci; k < gj; k++) {
              this.ensureToolRecordOnTimeline(turnMsg, turn.toolCalls[k]);
            }
            for (let k: number = ci; k < gj; k++) {
              // 模型参数已生成完: 未启动的进入“等待中”, 已启动的进入“执行中”
              turn.toolCalls[k].preparing = false;
            }
            this.persistConversations();
            this.notifyUIChange();
            // 先让"执行中"工具行上屏, 再开始可能长时间占用主线程的同步工具执行
            await this.sleep(30);
            let groupCount: number = gj - ci;
            let poolSize: number = ToolScheduler.poolSize(group, Constants.WORK_MAX_PARALLEL_TOOLS);
            let nextIdx: number = poolSize;
            let remaining: number = groupCount;
            await new Promise<void>((resolve: () => void, _reject: (e: Error) => void): void => {
              let finishExec = (cur: ToolCallRecord, exec: ToolExecResult, execStart: number): void => {
                this.applyToolResult(ctx, conv.id, cur, exec, execStart);
                metrics.recordToolCall(!cur.isError, cur.timeout, cur.cancelled, cur.schemaError);
                if (cur.name === 'subagent') {
                  metrics.recordSubagentCall();
                }
                if (cur.traceId === '') {
                  cur.traceId = 'call-' + state.traceSeq.toString();
                }
                state.traceSeq++;
                this.appendExecImage(imageAtts, cur.name, cur.argsJson, exec);
                if (ctx !== null) {
                  let toolEvent: Record<string, Object> = {
                    'step': step,
                    'name': cur.name,
                    'ok': !cur.isError,
                    'durationMs': cur.durationMs,
                    'timeout': cur.timeout,
                    'cancelled': cur.cancelled,
                    'schemaError': cur.schemaError,
                    'traceId': cur.traceId,
                    'result': cur.result
                  };
                  turnToolEvents.push(toolEvent);
                  SessionLogService.append(ctx, conv.id, 'tool_result', toolEvent);
                }
                let reminder: string = this.noteWorkRepeat(cur);
                if (reminder !== '') {
                  reminders.push(reminder);
                }
                this.persistConversations();
                this.notifyUIChange();
                remaining--;
                if (remaining === 0) {
                  resolve();
                  return;
                }
                if (nextIdx < groupCount) {
                  let n: number = nextIdx;
                  nextIdx++;
                  launchOne(n);
                }
              };
              let launchOne = (idx: number): void => {
                let cur: ToolCallRecord = turn.toolCalls[ci + idx];
                let execStart: number = Date.now();
                // 每个调用只允许完成一次(成功或失败二选一), 防止 then 处理器内部抛错时
                // 被 catch 再次回填导致计数重复
                let settled: boolean = false;
                let finishOnce = (exec: ToolExecResult): void => {
                  if (settled) {
                    return;
                  }
                  settled = true;
                  finishExec(cur, exec, execStart);
                };
                cur.preparing = false;
                cur.started = true;
                WorkToolRunner.execute(ctx, conv.id, cur.name, cur.argsJson, runSignal)
                  .then((exec: ToolExecResult): void => {
                    finishOnce(exec);
                  })
                  .catch((e: Error): void => {
                    let exec: ToolExecResult = new ToolExecResult();
                    exec.ok = false;
                    let msg: string = e.message !== undefined ? e.message : '并行工具执行失败';
                    exec.output = 'ERROR: ' + msg;
                    finishOnce(exec);
                  });
              };
              for (let k: number = 0; k < poolSize; k++) {
                launchOne(k);
              }
              this.notifyUIChange();
            });
            // 并行组也可能产生 .spill 溢出文件, 组结束后同样刷新面板
            await this.refreshWorkspace();
          } else {
            this.ensureToolRecordOnTimeline(turnMsg, headCall);
            this.persistConversations();
            this.notifyUIChange();
            await this.sleep(30);
            headCall.preparing = false;
            headCall.started = true;
            this.notifyUIChange();
            let execStart: number = Date.now();
            let exec: ToolExecResult = await WorkToolRunner.execute(
              ctx, conv.id, headCall.name, headCall.argsJson, runSignal);
            this.applyToolResult(ctx, conv.id, headCall, exec, execStart);
            metrics.recordToolCall(!headCall.isError, headCall.timeout, headCall.cancelled, headCall.schemaError);
            if (headCall.name === 'subagent') {
              metrics.recordSubagentCall();
            }
            if (headCall.traceId === '') {
              headCall.traceId = 'call-' + state.traceSeq.toString();
            }
            state.traceSeq++;
            this.appendExecImage(imageAtts, headCall.name, headCall.argsJson, exec);
            if (WorkFileService.isMutatingTool(headCall.name) || headCall.name === 'subagent') {
              await this.refreshWorkspace();
            }
            if (ctx !== null) {
              let toolEvent: Record<string, Object> = {
                'step': step,
                'name': headCall.name,
                'ok': !headCall.isError,
                'durationMs': headCall.durationMs,
                'timeout': headCall.timeout,
                'cancelled': headCall.cancelled,
                'schemaError': headCall.schemaError,
                'traceId': headCall.traceId,
                'result': headCall.result
              };
              turnToolEvents.push(toolEvent);
              SessionLogService.append(ctx, conv.id, 'tool_result', toolEvent);
            }
            let reminder: string = this.noteWorkRepeat(headCall);
            if (reminder !== '') {
              reminders.push(reminder);
            }
            this.persistConversations();
            this.notifyUIChange();
          }
        }
        const abortedAfterTools: boolean = runSignal.aborted || !this.ownsRun(operation);
        if (host !== null) {
          await this.kernelSyncToolBatch(host, turn, imageAtts, abortedAfterTools);
        }
        if (runSignal.aborted || !this.ownsRun(operation)) {
          state.turnEndStatus = 'aborted';
          this.finalizeWorkTurn(turnMsg, true, conv);
          info = WorkLoopStepInfoBuilder.aborted();
          break;
        }
        this.finalizeWorkTurn(turnMsg, false, conv);
        if (host !== null) {
          // Reminders are appended at history tail as harness user-role messages (no conv.messages copy).
          for (let r: number = 0; r < reminders.length; r++) {
            const rp: HostPlan = host.recordUserMessage(reminders[r], 'harness');
            if (!rp.ok) {
              throw new Error('KERNEL_REMINDER_FAILED:' + rp.code);
            }
          }
        } else {
          // 本轮(assistant + 工具结果)进入下一轮请求历史
          messages.push(turnLoopMsg);
          // view_image: 每张图各作为一条多模态用户消息注入(逐张追加, 不覆盖),
          // 图片不能塞进 tool_result —— 三种协议的工具结果通道都只能带文本。
          AgentLoopService.appendToolImageMessages(messages, imageAtts);
          // 重复调用提醒在本轮结果之后追加, 时序上紧跟触发它的那轮工具调用
          for (let r: number = 0; r < reminders.length; r++) {
            messages.push(LoopMessage.user(reminders[r]));
          }
        }
        // 本轮工具结果已全部落地: 按 FIFO 注入普通补充，并在命令位置压缩 live window。
        let boundary: SteerBoundaryOutcome =
          await this.consumePendingSteerActions(messages, conv, metrics, runSignal);
        if (host !== null && !boundary.aborted) {
          ChatViewModel.replaceLoopMessages(messages, host.projectLoopMessages());
        }
        if (boundary.aborted || runSignal.aborted || !this.ownsRun(operation)) {
          state.turnEndStatus = 'aborted';
          info = WorkLoopStepInfoBuilder.aborted();
          break;
        }
        }
        if (pendingSteerInfo !== null) {
          return pendingSteerInfo;
        }
        if (lastTurn !== null) {
          return WorkLoopStepInfoBuilder.tool(lastTurn.toolCalls.length,
            lastTurn.content.length, lastTurn.finishReason);
        }
        return info;

  }

  private async runStepWithOverflowRetry(messages: LoopMessage[], turnMsg: Message,
    callbacks: LoopTurnCallbacks, ctx: common.UIAbilityContext, conv: Conversation,
    onForcedRetry: () => void, runSignal: AbortSignal): Promise<LoopTurnResult> {
    // 工具面按会话模式取: 交互模式下发**裁剪后**的工具定义(只有 27 个, 长程/维护类工具不在请求里),
    // 其余模式传 null 走全量工具面。主循环与下面的溢出重试、以及上下文压缩必须用同一份工具面 ——
    // 请求前缀里工具定义不一致会让 KV 缓存整段失效，也会让模型看到前后矛盾的工具清单。
    let toolOverride: Record<string, Object>[] | null =
      AgentLoopService.toolDefsForMode(conv.mode, this.webSearchEnabled, this.interactiveTier);
    const host: ContextConversationHost | null = this.currentKernelHost(conv);
    if (host === null) {
      try {
        return await AgentLoopService.runTurnWithRetry(
          this.apiConfig, messages, this.loopThinkingEnabled, this.loopEffortForRequest,
          this.webSearchEnabled, callbacks, runSignal,
          true, Constants.WORK_LLM_RETRY_MAX, toolOverride);
      } catch (e) {
        let err: Error = e as Error;
        if (LoopDecisions.shouldForceCompactOnOverflow(runSignal.aborted,
          err instanceof LoopError && (err as LoopError).isContextOverflow(), false)) {
          let forced: WorkCompactionOutcome =
            await this.compactWorkHistoryIfNeeded(
              messages, true, conv.mode, conv, false, runSignal);
          if (forced.compacted) {
            if (runSignal.aborted || this.abortSignal !== runSignal) {
              throw err;
            }
            turnMsg.content = '';
            onForcedRetry();
            this.scheduleStreamUpdate();
            await this.appendRuntimeSnapshotIfNeeded(messages, ctx, conv.id);
            return await AgentLoopService.runTurnWithRetry(
              this.apiConfig, messages, this.loopThinkingEnabled, this.loopEffortForRequest, this.webSearchEnabled,
              callbacks, runSignal, true, Constants.WORK_LLM_RETRY_MAX, toolOverride);
          }
        }
        throw err;
      }
    }
    let lastErr: Error = new Error('CONTEXT_OVERFLOW_RETRY_EXHAUSTED');
    for (let tries: number = 1; tries <= 2; tries++) {
      const plan: HostPlan = await host.prepareTurn();
      if (!plan.ok) {
        throw new Error('CONTEXT_PREPARE_FAILED:' + plan.code);
      }
      const arm: HostPlan = host.armAttempt(plan.attemptId);
      if (!arm.ok) {
        host.failAttempt(plan.attemptId, arm.code !== '' ? arm.code : 'ARM_FAILED');
        throw new Error('CONTEXT_ARM_FAILED:' + arm.code);
      }
      this.kernelTurnAttemptId = plan.attemptId;
      try {
        const turn: LoopTurnResult = await AgentLoopService.runTurnWithRetry(
          this.apiConfig, messages, this.loopThinkingEnabled, this.loopEffortForRequest,
          this.webSearchEnabled, callbacks, runSignal,
          true, Constants.WORK_LLM_RETRY_MAX, toolOverride);
        return turn;
      } catch (e) {
        const err: Error = e as Error;
        lastErr = err;
        host.failAttempt(plan.attemptId, runSignal.aborted ? 'aborted' : 'request_failed');
        this.kernelTurnAttemptId = '';
        if (tries === 1 && LoopDecisions.shouldForceCompactOnOverflow(runSignal.aborted,
          err instanceof LoopError && (err as LoopError).isContextOverflow(), false)) {
          const forced: WorkCompactionOutcome =
            await this.kernelCompactIfNeeded(host, messages, conv, true, false, runSignal, 'overflow');
          if (forced.compacted) {
            if (runSignal.aborted || this.abortSignal !== runSignal) {
              throw err;
            }
            turnMsg.content = '';
            onForcedRetry();
            this.scheduleStreamUpdate();
            continue;
          }
        }
        throw err;
      }
    }
    throw lastErr;
  }

  // 把工具调用同步到时间线(若流式阶段已同步过则跳过, 保持一次且仅一次)
  private ensureToolRecordOnTimeline(turnMsg: Message, call: ToolCallRecord): void {
    if (turnMsg.toolCalls.indexOf(call) >= 0) {
      return;
    }
    turnMsg.toolCalls.push(call);
  }

  // 追加运行时快照(日期/文件树/任务清单/目标/提醒): 仅当与历史末尾已有快照内容不一致时追加
  private async appendRuntimeSnapshotIfNeeded(messages: LoopMessage[],
    ctx: common.UIAbilityContext, convId: string): Promise<void> {
    let tree: string = await WorkFileService.listWorkspaceTree(ctx, convId);
    let todoText: string = WorkFileService.readTodo(ctx, convId);
    let goalText: string = '';
    let scheduleText: string = '';
    let root: string = WorkFileService.workspaceRoot(ctx, convId);
    let goal = GoalService.read(root);
    if (goal !== null) {
      goalText = GoalService.render(goal);
    }
    scheduleText = ScheduleService.renderList(ScheduleService.list(root));
    let projectInstructions: string = WorkFileService.loadProjectInstructions(ctx, convId);
    // 项目指令独立成消息、只在正文/来源变化时追加; 不放进每次文件树变化的快照里,
    // 否则 24KB 约定会随文件树反复复制进上下文。
    if (projectInstructions !== '' &&
      projectInstructions !== AgentLoopService.findLastProjectInstructions(messages)) {
      messages.push(LoopMessage.user(projectInstructions));
    }
    let snapshot: string = AgentLoopService.buildRuntimeSnapshot(tree, todoText, goalText, scheduleText);
    if (LoopDecisions.shouldAppendSnapshot(AgentLoopService.findLastSnapshot(messages), snapshot)) {
      messages.push(LoopMessage.user(snapshot));
    }
  }

  // 把本 turn 的 tool_result 聚合成 tool_latency 事件落日志
  private appendToolLatencyEvents(conv: Conversation, turnToolEvents: Record<string, Object>[]): void {
    if (this.context === null) {
      return;
    }
    let evs: Record<string, Object>[] = SessionLogAggregator.buildToolLatencyEvents(turnToolEvents);
    for (let i: number = 0; i < evs.length; i++) {
      SessionLogService.append(this.context, conv.id, 'tool_latency', evs[i]);
    }
  }

  private clearWorkUsageAnchor(conv: Conversation): void {
    this.lastWorkPromptTokens = 0;
    this.lastWorkPromptChars = 0;
    if (conv.contextState.usage !== null) {
      conv.contextState.usage = null;
      this.persistConversations();
    }
  }

  // 缓存感知的上下文压缩：
  // 1) 以持久化的服务端 usage 锚点为基线，只估算锚点后的新增字符；
  // 2) 先做无模型的确定性工具结果修剪，改写前缀后立即失效旧 usage；
  // 3) 模型摘要成功后先写检查点并落盘，再把 live history 换成「摘要 + 原始要求 + 尾部」；
  // 4) 自动路径失败仍保留有限兜底裁剪；手动 /compact 失败时绝不裁剪或覆盖历史。
  private appendCompactionTelemetry(convId: string, status: string, trigger: string,
    stage: string, error: string, checkpointId: string,
    summaryResult: CompactionSummaryResult | null, metrics: ContextCompactionMetrics): void {
    if (this.context === null) {
      return;
    }
    let payload: Record<string, Object> = {};
    let metricJson: Record<string, Object> = metrics.toJson();
    let metricKeys: string[] = Object.keys(metricJson);
    for (let i: number = 0; i < metricKeys.length; i++) {
      payload[metricKeys[i]] = metricJson[metricKeys[i]];
    }
    payload['status'] = status;
    payload['trigger'] = trigger;
    payload['stage'] = stage;
    payload['error'] = error;
    payload['checkpointId'] = checkpointId;
    if (summaryResult !== null) {
      payload['summaryFormat'] = CompactionSummaryContract.FORMAT;
      payload['summaryRaw'] = summaryResult.rawText;
      payload['summary'] = summaryResult.summary;
      payload['summaryErrorCode'] = summaryResult.errorCode;
      payload['summaryError'] = summaryResult.error;
      payload['summaryDroppedInputMessages'] = summaryResult.droppedInputMessages;
    }
    SessionLogService.append(this.context, convId, 'context_compaction', payload);
  }

  private async compactWorkHistoryIfNeeded(messages: LoopMessage[], force: boolean,
    loopMode: string, conv: Conversation, manual: boolean = false,
    operationSignal?: AbortSignal | null): Promise<WorkCompactionOutcome> {
    let startedAt: number = Date.now();
    let outcome: WorkCompactionOutcome = new WorkCompactionOutcome();
    let signal: AbortSignal = operationSignal !== undefined && operationSignal !== null ?
      operationSignal : this.abortSignal;
    let trigger: string = manual ? ContextCheckpointLogic.TRIGGER_MANUAL :
      (force ? ContextCheckpointLogic.TRIGGER_OVERFLOW : ContextCheckpointLogic.TRIGGER_AUTO);
    let threshold: number = Constants.WORK_CONTEXT_WINDOW_TOKENS *
      Constants.WORK_COMPACT_TOKEN_RATIO;
    let anchorTokensBefore: number = this.lastWorkPromptTokens;
    let anchorCharsBefore: number = this.lastWorkPromptChars;
    let beforeRequestChars: number = this.estimateWorkRequestChars(messages, loopMode);
    let beforeDecision = ContextCheckpointLogic.budgetDecision(beforeRequestChars,
      anchorTokensBefore, anchorCharsBefore, threshold, Constants.WORK_CONTEXT_MAX_CHARS);
    let metrics: ContextCompactionMetrics = new ContextCompactionMetrics();
    let beforeMessagesCount: number = messages.length;
    metrics.thresholdTokens = threshold;
    metrics.anchorTokens = anchorTokensBefore;
    metrics.anchorChars = anchorCharsBefore;
    metrics.anchorRatio = anchorTokensBefore > 0 && anchorCharsBefore > 0 ?
      anchorTokensBefore / anchorCharsBefore : 0;
    outcome.beforeChars = beforeRequestChars;
    outcome.beforeTokens = beforeDecision.estimatedTokens;
    outcome.metrics = metrics;
    if (manual && messages.length <= 1) {
      outcome.error = '当前会话还没有可压缩的上下文';
      return outcome;
    }
    if (!manual && !force && !this.workHistoryOverBudget(messages, loopMode)) {
      return outcome;
    }

    let keepMessages: number = manual ? 0 : Constants.WORK_COMPACT_KEEP_MESSAGES;
    let oldEnd: number = messages.length -
      Math.min(keepMessages, messages.length - 1);
    // 已有检查点的摘要/原始要求是压缩后骨架，兜底裁剪必须跳过它；
    // 自动切分点也不能落进这个骨架，否则会把旧的保留消息再次当成“新历史”摘要。
    let projection: ContextProjection =
      ContextCheckpointLogic.project(conv.messages, conv.contextState);
    let fallbackTrimStart: number = 1;
    let previousBoundaryId: string = '';
    if (projection.checkpointUsed && projection.checkpoint !== null) {
      let retainedCount: number = projection.checkpoint.retained.length;
      fallbackTrimStart = retainedCount > 0 ? 3 + retainedCount : 2;
      previousBoundaryId = projection.checkpoint.coveredThroughMessageId;
      if (!manual && oldEnd < fallbackTrimStart + 1) {
        oldEnd = Math.min(messages.length, fallbackTrimStart + 1);
      }
    }

    // 手动 /compact 要求完整汇总当前窗口，跳过无模型修剪；自动路径先做确定性工具修剪。
    let pruneStats: ToolPruneStats = new ToolPruneStats();
    if (!manual && oldEnd > 1 &&
      pruneOldToolResults(messages, 1, oldEnd, pruneStats)) {
      outcome.pruned = pruneStats.calls > 0;
      CompactionMetricsLogic.applyPruneStats(metrics, pruneStats);
      // 前缀已经改写，服务端 usage 与旧签名都不再对应这条请求。锚点已备份到 metrics，
      // 后续仍按压缩前的实测比例展示压缩量，不能用清除后的默认 0.5 冒充。
      this.dropThinkingSignatures(messages);
      this.clearWorkUsageAnchor(conv);
    }
    if (!manual && !force && !this.workHistoryOverBudget(messages, loopMode)) {
      let afterRequestChars: number = this.estimateWorkRequestChars(messages, loopMode);
      let afterTokens: number = ContextCheckpointLogic.estimateTokens(
        anchorTokensBefore, anchorCharsBefore, afterRequestChars);
      outcome.afterChars = afterRequestChars;
      outcome.afterTokens = afterTokens;
      CompactionMetricsLogic.fillWindow(metrics, beforeRequestChars, afterRequestChars,
        outcome.beforeTokens, afterTokens, messages.length, messages.length);
      metrics.durationMs = Date.now() - startedAt;
      if (outcome.pruned) {
        this.appendCompactionTelemetry(conv.id, 'pruned', trigger, 'deterministic_prune',
          '', '', null, metrics);
      }
      return outcome;
    }

    // 手动路径需要在摘要前修补中断工具，并把修补后的完整历史作为候选边界。
    // 任何失败都会按 snapshot 逐字段回滚；这样 CAS 指纹与最终安装状态针对同一份历史。
    let repairSnapshots: ToolCallRepairSnapshot[] = [];
    if (manual) {
      let repairProjection: ContextProjection =
        ContextCheckpointLogic.project(conv.messages, conv.contextState);
      let repairStart: number = repairProjection.checkpointUsed ?
        repairProjection.suffixStartIndex : 0;
      repairSnapshots = this.repairInterruptedToolCalls(conv, repairStart);
    }

    let previousCheckpoint: ContextCheckpoint | null = conv.contextState.checkpoint;
    let previousUsage: ContextUsageAnchor | null = conv.contextState.usage;
    let previousPromptTokens: number = this.lastWorkPromptTokens;
    let previousPromptChars: number = this.lastWorkPromptChars;
    let errorMessage: string = '';
    let failedStage: string = '';
    let summaryResult: CompactionSummaryResult | null = null;
    let summaryInputMessageCount: number = 0;
    let previousCoveredCount: number = 0;
    if (projection.checkpointUsed && projection.checkpoint !== null) {
      previousCoveredCount = projection.checkpoint.coveredMessageCount;
    }
    let boundaryId: string = previousBoundaryId;
    let boundaryCoveredCount: number = previousCoveredCount;
    for (let k: number = oldEnd - 1; k >= 1; k--) {
      let candidateId: string = messages[k].sourceMessageId;
      if (candidateId === '') {
        continue;
      }
      let candidateIndex: number = -1;
      for (let ui: number = 0; ui < conv.messages.length; ui++) {
        if (conv.messages[ui].id === candidateId) {
          candidateIndex = ui;
          break;
        }
      }
      if (candidateIndex < 0) {
        continue;
      }
      if (boundaryId === '' || candidateIndex + 1 > previousCoveredCount) {
        boundaryId = candidateId;
        break;
      }
    }
    let expectedPrefixFingerprint: string = '';
    for (let ui: number = 0; ui < conv.messages.length; ui++) {
      if (conv.messages[ui].id === boundaryId) {
        boundaryCoveredCount = ui + 1;
        expectedPrefixFingerprint =
          ContextCheckpointLogic.fingerprintPrefix(conv.messages, ui);
        break;
      }
    }

    if (oldEnd > 1) {
      if (boundaryId === '' || expectedPrefixFingerprint === '') {
        errorMessage = '未能为当前历史建立稳定覆盖边界，原历史保持不变';
        failedStage = 'boundary_check';
      } else {
        try {
          // 自动路径只把即将被覆盖的早期窗口交给摘要，近期保留尾部直接原样接在后面，
          // 避免同一段近期历史既被概括又被原文重复发送；手动路径则汇总整个当前窗口。
          let summaryInput: LoopMessage[] = manual ? messages : messages.slice(0, oldEnd);
          summaryInputMessageCount = summaryInput.length;
          summaryResult = await AgentLoopService.summarizeHistory(
            this.apiConfig, summaryInput, this.loopThinkingEnabled, this.loopEffortForRequest,
            this.webSearchEnabled, signal,
            AgentLoopService.toolDefsForMode(loopMode, this.webSearchEnabled,
              this.interactiveTier));
        } catch (e) {
          let err: Error = e as Error;
          summaryResult = CompactionSummaryResult.failure('request_failed',
            err.message !== undefined && err.message !== '' ?
              err.message : '模型未返回可用摘要');
        }
      }
    }

    if (summaryResult !== null && failedStage === '') {
      CompactionMetricsLogic.applySummaryResult(metrics, summaryResult);
      let ownsOperation: boolean = !signal.aborted && this.abortSignal === signal &&
        this.runningConvId === conv.id;
      if (!ownsOperation) {
        failedStage = signal.aborted ? 'cancelled' : 'stale_operation';
        errorMessage = signal.aborted ? '上下文压缩已取消' : '历史已经被新操作改写，丢弃过期摘要';
      } else if (!summaryResult.ok) {
        failedStage = 'summary_contract';
        errorMessage = summaryResult.error !== '' ? summaryResult.error :
          '模型未返回完整、可验证的状态摘要';
      } else if (boundaryId === '' || expectedPrefixFingerprint === '') {
        failedStage = 'boundary_check';
        errorMessage = '未能为当前历史建立稳定覆盖边界，原历史保持不变';
      }
    }

    if (summaryResult !== null && summaryResult.ok && failedStage === '') {
      let kept: LoopMessage[] = manual ? [] : messages.slice(oldEnd);
      // 从完整 UI 历史按来源 ID 重新取原始用户正文，而不是再次读取上一次已经截断的保留副本。
      // 这样第二次、第三次压缩不会把旧用户要求越压越短。
      let candidates: RetainedCandidateSet = new RetainedCandidateSet();
      let seenIds: Set<string> = new Set<string>();
      for (let k: number = 1; k < oldEnd; k++) {
        let oldMsg: LoopMessage = messages[k];
        if (oldMsg.role !== 'user' || oldMsg.hasImage() || oldMsg.sourceMessageId === '' ||
          seenIds.has(oldMsg.sourceMessageId)) {
          continue;
        }
        let sourceContent: string = '';
        for (let ui: number = 0; ui < conv.messages.length; ui++) {
          if (conv.messages[ui].id === oldMsg.sourceMessageId &&
            conv.messages[ui].role === 'user') {
            sourceContent = conv.messages[ui].content;
            break;
          }
        }
        if (sourceContent.trim() === '') {
          continue;
        }
        seenIds.add(oldMsg.sourceMessageId);
        candidates.contents.push(sourceContent);
        candidates.messageIds.push(oldMsg.sourceMessageId);
      }
      let retained: RetainedUserRequirement[] = CompactionRetention.select(
        candidates.contents, Constants.WORK_COMPACT_RETAIN_USER_MAX_CHARS,
        Constants.WORK_COMPACT_RETAIN_PER_MESSAGE_CHARS, candidates.messageIds);

      let rebuilt: LoopMessage[] = [LoopMessage.system(this.modeSystemPrompt(loopMode)),
        LoopMessage.user(ContextCheckpointLogic.formatSummaryMessage(
          summaryResult.summary, boundaryCoveredCount))];
      if (retained.length > 0) {
        rebuilt.push(LoopMessage.user(CompactionRetention.PREAMBLE));
        for (let k: number = 0; k < retained.length; k++) {
          let retainedMsg: LoopMessage = LoopMessage.user(retained[k].content);
          retainedMsg.sourceMessageId = retained[k].messageId;
          rebuilt.push(retainedMsg);
        }
      }
      let skeletonLength: number = rebuilt.length;
      for (let k: number = 0; k < kept.length; k++) {
        rebuilt.push(kept[k]);
      }
      // 摘要正文不按字符硬切；但替换窗口若自身仍超过真实预算，先丢掉自动路径的近期尾部，
      // 仍放不下则拒绝整次候选。绝不能为“安装成功”而偷偷裁掉摘要尾部。
      let replacementTrimmed: number = 0;
      while (rebuilt.length > skeletonLength) {
        let requestCharsNow: number = this.estimateWorkRequestChars(rebuilt, loopMode);
        let tokensNow: number = ContextCheckpointLogic.estimateTokens(
          anchorTokensBefore, anchorCharsBefore, requestCharsNow);
        if (requestCharsNow < Constants.WORK_CONTEXT_MAX_CHARS && tokensNow < threshold) {
          break;
        }
        let removedChars: number = msgChars(rebuilt[skeletonLength]);
        rebuilt.splice(skeletonLength, 1);
        replacementTrimmed++;
        metrics.fallbackTrimmedMessages++;
        metrics.fallbackTrimmedChars += removedChars;
      }
      let afterChars: number = this.estimateWorkRequestChars(rebuilt, loopMode);
      let afterTokens: number = ContextCheckpointLogic.estimateTokens(
        anchorTokensBefore, anchorCharsBefore, afterChars);
      if (afterChars >= Constants.WORK_CONTEXT_MAX_CHARS || afterTokens >= threshold) {
        failedStage = 'replacement_budget';
        errorMessage = '完整摘要与保留要求仍无法装入当前上下文预算，原历史保持不变';
      } else {
        CompactionMetricsLogic.fillWindow(metrics, beforeRequestChars, afterChars,
          outcome.beforeTokens, afterTokens, messages.length, rebuilt.length);
        metrics.retainedUserMessages = retained.length;
        metrics.retainedUserChars = 0;
        for (let k: number = 0; k < retained.length; k++) {
          metrics.retainedUserChars += retained[k].content.length;
        }
        metrics.summaryInputMessages = summaryInputMessageCount;
        metrics.summaryDroppedInputMessages = summaryResult.droppedInputMessages;
        metrics.durationMs = Date.now() - startedAt;
        let checkpoint: ContextCheckpoint | null = ContextCheckpointLogic.createCheckpoint(
          generateMessageId(), trigger, summaryResult.summary, retained, conv.messages, boundaryId,
          beforeRequestChars, afterChars, this.apiConfig.model, this.apiConfig.provider,
          summaryResult, metrics, expectedPrefixFingerprint);
        if (checkpoint === null) {
          failedStage = 'checkpoint_validate';
          errorMessage = '压缩期间历史发生变化，过期摘要未安装；原历史保持不变';
        } else {
          conv.contextState.checkpoint = checkpoint;
          conv.contextState.usage = null;
          this.lastWorkPromptTokens = 0;
          this.lastWorkPromptChars = 0;
          // 检查点必须与完整 UI 历史一起写入同一份会话存档后再继续，
          // 否则进程中断时“摘要已替换 live history、检查点却未落盘”会造成窗口反复重建。
          let queued: boolean = await this.persistConversations();
          let persisted: boolean = await this.flushConversations();
          if (!queued) {
            persisted = false;
          }
          let stillOwns: boolean = !signal.aborted && this.abortSignal === signal &&
            this.runningConvId === conv.id;
          if (persisted && stillOwns) {
            outcome.persisted = true;
            // 活跃循环窗口只能在检查点确认落盘后替换；写盘失败时本轮与下次运行
            // 都必须继续使用同一份未压缩历史，不能让临时摘要窗口泄漏到失败分支。
            fallbackTrimStart = skeletonLength;
            messages.splice(0, messages.length);
            for (let k: number = 0; k < rebuilt.length; k++) {
              messages.push(rebuilt[k]);
            }
            this.dropThinkingSignatures(messages);
            outcome.compacted = true;
            outcome.afterChars = afterChars;
            outcome.afterTokens = afterTokens;
            this.appendCompactionTelemetry(conv.id, 'succeeded', trigger, 'checkpoint_installed',
              '', checkpoint.id, summaryResult, metrics);
          } else {
            // 写盘未确认或操作已过期时撤销候选状态，并把旧状态重新落盘。
            conv.contextState.checkpoint = previousCheckpoint;
            conv.contextState.usage = previousUsage;
            this.lastWorkPromptTokens = previousPromptTokens;
            this.lastWorkPromptChars = previousPromptChars;
            if (manual) {
              this.restoreInterruptedToolCalls(conv, repairSnapshots);
            }
            let failureStage: string = stillOwns ? 'persistence' : 'cancelled';
            errorMessage = stillOwns ? '无法保存上下文检查点，历史保持不变' :
              '上下文压缩已取消，原历史保持不变';
            failedStage = failureStage;
            let rollbackQueued: boolean = await this.persistConversations();
            let rollbackFlushed: boolean = await this.flushConversations();
            if (!rollbackQueued || !rollbackFlushed) {
              errorMessage += '（回滚存档也未能确认写入）';
            }
          }
        }
      }
    }

    if (repairSnapshots.length > 0 && !outcome.persisted) {
      // 手工路径的修补只有在检查点成功安装后才保留；其余所有失败分支统一恢复。
      // 已执行恢复时 repeat 安全，因为 snapshot 记录的是修补前值。
      this.restoreInterruptedToolCalls(conv, repairSnapshots);
    }

    if (manual) {
      if (outcome.persisted) {
        return outcome;
      }
      outcome.error = errorMessage !== '' ? errorMessage : '上下文压缩失败，历史保持不变';
      outcome.afterChars = outcome.beforeChars;
      outcome.afterTokens = outcome.beforeTokens;
      metrics.durationMs = Date.now() - startedAt;
      this.appendCompactionTelemetry(conv.id, 'failed', trigger,
        failedStage !== '' ? failedStage : 'unknown', outcome.error, '', summaryResult, metrics);
      return outcome;
    }

    // 自动路径：摘要失败或压缩后仍超预算时，才从受保护骨架之后逐条裁剪；
    // 手动路径已在上方返回成功或失败，绝不执行这里的破坏性兜底。
    if (outcome.persisted) {
      return outcome;
    }
    let trimmedCount: number = 0;
    let trimmedChars: number = 0;
    while (messages.length > 2 && messages.length > fallbackTrimStart &&
      this.workHistoryOverBudget(messages, loopMode)) {
      trimmedChars += msgChars(messages[fallbackTrimStart]);
      messages.splice(fallbackTrimStart, 1);
      trimmedCount++;
    }
    if (trimmedCount > 0) {
      metrics.fallbackTrimmedMessages += trimmedCount;
      metrics.fallbackTrimmedChars += trimmedChars;
      if (fallbackTrimStart <= messages.length) {
        messages.splice(fallbackTrimStart, 0, LoopMessage.user(
          '【上下文压缩失败后的确定性裁剪】模型摘要未成功安装（' +
          (errorMessage !== '' ? errorMessage : '未得到完整摘要') + '），为避免请求超出窗口，' +
          '已省略 ' + trimmedCount.toString() + ' 条较早执行消息（共 ' + trimmedChars.toString() +
          ' 字符）。完整过程仍保留在会话时间线与事件日志中；需要早期细节时请通过会话检索或工作区文件恢复。'));
      }
      outcome.compacted = true;
      outcome.trimmed = true;
      this.dropThinkingSignatures(messages);
      this.clearWorkUsageAnchor(conv);
    }
    if (outcome.compacted || outcome.pruned) {
      let afterRequestChars: number = this.estimateWorkRequestChars(messages, loopMode);
      let afterTokens: number = ContextCheckpointLogic.estimateTokens(
        anchorTokensBefore, anchorCharsBefore, afterRequestChars);
      outcome.afterChars = afterRequestChars;
      outcome.afterTokens = afterTokens;
      CompactionMetricsLogic.fillWindow(metrics, beforeRequestChars, afterRequestChars,
        outcome.beforeTokens, afterTokens, beforeMessagesCount, messages.length);
      metrics.durationMs = Date.now() - startedAt;
      this.appendCompactionTelemetry(conv.id, outcome.trimmed ? 'fallback_trimmed' : 'pruned',
        trigger, outcome.trimmed ? 'summary_failed_fallback' : 'deterministic_prune',
        errorMessage, '', summaryResult, metrics);
    }
    return outcome;
  }

  /**
   * 清掉循环消息里的 Anthropic thinking 签名。
   *
   * signature 绑定在「生成该思考块时的完整前缀」（系统提示词 + 工具面 + 更早的消息）上。
   * 修剪工具结果 / 摘要压缩 / 整条裁剪都会改写前缀，旧签名随即失效，官方 API 会直接 400
   * （Invalid signature in thinking block）。清掉签名并标记为历史消息后，构建器会按
   * 「无签名」规则处理：兼容端点照常回传思考正文，官方端点省略该块；后续轮次会拿到新签名。
   */
  private dropThinkingSignatures(messages: LoopMessage[]): void {
    LoopMessage.discardBoundReasoningStates(messages);
  }

  // 上下文是否超预算：由纯逻辑层按服务端 usage 锚点估算当前历史，
  // 并同时检查 token 阈值与请求字符硬上限。
  private estimateWorkRequestChars(messages: LoopMessage[], loopMode: string): number {
    return loopMsgChars(messages) + AgentLoopService.requestOverheadChars(
      loopMode, this.webSearchEnabled, this.interactiveTier);
  }

  private workHistoryOverBudget(messages: LoopMessage[], loopMode: string): boolean {
    let threshold: number = Constants.WORK_CONTEXT_WINDOW_TOKENS * Constants.WORK_COMPACT_TOKEN_RATIO;
    let decision = ContextCheckpointLogic.budgetDecision(
      this.estimateWorkRequestChars(messages, loopMode),
      this.lastWorkPromptTokens, this.lastWorkPromptChars, threshold, Constants.WORK_CONTEXT_MAX_CHARS);
    return decision.overBudget;
  }

  // 字符量 → token 估算: 有本会话实测比例时按实测, 否则按 中英混合 ≈ 2 字符/token 的保守值
  private estimateWorkTokens(chars: number): number {
    return ContextCheckpointLogic.estimateTokens(this.lastWorkPromptTokens,
      this.lastWorkPromptChars, chars);
  }

  // 工具调用能否进入「连续只读/并行安全」并发组: 文件类只读工具、并行安全工具,
  // 以及经静态判定确认只读的 shell 命令(对齐 Codex 的只读命令分类)。
  private isParallelizableToolCall(call: ToolCallRecord): boolean {
    if (WorkFileService.isReadOnlyTool(call.name)) {
      return true;
    }
    if (Constants.WORK_ALLOW_PARALLEL_SUBAGENTS && WorkFileService.isParallelSafeTool(call.name)) {
      return true;
    }
    if (call.name === Constants.WORK_SHELL_TOOL_NAME) {
      return ShellCommandPolicy.isReadOnly(shellCommandOf(call.argsJson));
    }
    return false;
  }

  // 工具结果送回模型前的最后一步处理: 溢出暂存 + 头尾保留式截断(对齐 DeepSeek Harness
  // spill store + output-retention 的 headTail 策略)——超过送回上限的全文先落盘工作区
  // .spill/ 目录(模型可用 read_file 读回), 再以头尾节选 + 定位提示替代中段; 末尾的
  // 汇总/结论往往落在结果尾部, 不能一刀切丢弃。meta(如 diff 卡片)随记录持久化。
  private applyToolResult(ctx: common.UIAbilityContext, convId: string,
    call: ToolCallRecord, exec: ToolExecResult, execStart: number): void {
    call.meta = exec.meta;
    call.timeout = exec.timeout;
    call.cancelled = exec.cancelled;
    call.schemaError = exec.schemaError;
    // 技能正文是专家工作流，按独立的技能预算送回（1M 上下文模型无需在 12k 处腰斩）；
    // 其它工具结果仍沿用通用上限与 spill 机制。
    let resultLimit: number = SkillRuntime.resultLimit(call.name);
    if (exec.output.length > resultLimit) {
      let root: string = WorkFileService.workspaceRoot(ctx, convId);
      // shell 工具可能已经在 .spill/iec-*.log 落了**完整**输出（exec.spillRel）。
      // 这时不能再把 exec.output（本身已是截断后的头段）存成"完整结果"——那会
      // 生成一个更小、且缺少尾部 END MARKER 的 shell_*.txt，把模型引向残缺文件。
      let spillRel: string = exec.spillRel;
      if (spillRel === '') {
        spillRel = SpillStore.save(root, call.name, exec.output);
      }
      let headLen: number = Constants.WORK_SPILL_HEAD_CHARS;
      let tailLen: number = Math.min(Constants.WORK_SPILL_TAIL_CHARS,
        Math.max(0, exec.output.length - headLen));
      let head: string = exec.output.substring(0, headLen);
      let tail: string = tailLen > 0 ?
        exec.output.substring(exec.output.length - tailLen) : '';
      let omitted: number = exec.output.length - headLen - tailLen;
      let locator: string = spillRel !== '' ?
        '完整结果已保存到工作区 ' + spillRel + ', 需要原文用 read_file 读取' :
        '完整结果暂存失败, 请用 search_files/parse_document 从源文件重新获取';
      call.result = head + '\n\n...(中段省略 ' + omitted.toString() +
        ' 字符；' + locator + ')...\n\n' + tail;
    } else {
      call.result = exec.output;
    }
    call.isError = !exec.ok;
    call.durationMs = Date.now() - execStart;
  }

  // 重复调用防护(对齐 DeepSeek Harness repeat-tool-reminder): 连续同工具同参数调用
  // 计数, 第 3/5/8 次时生成一条系统提醒文本(仅提示不阻断; 新任务开始时重置)。
  // 提醒由调用方在本轮工具结果入史之后追加, 保证时序自然。返回空串表示本次无需提醒。
  private noteWorkRepeat(call: ToolCallRecord): string {
    let outcome = this.workRepeatDetector.record(call.name, call.argsJson);
    if (!outcome.shouldRemind) {
      return '';
    }
    return '【系统提醒】你已连续 ' + outcome.count.toString() +
      ' 次以完全相同的参数调用 ' + call.name + '，相同调用不会产生新结果。请停下分析: 核对参数、' +
      '改用其他工具或调整方法；确有无法逾越的障碍时，如实向用户说明并收口。';
  }

  // 收尾一条本轮消息: 同步展示内容; 中断且无任何产出时直接移除
  private finalizeWorkTurn(turnMsg: Message, aborted: boolean, conv: Conversation): void {
    // 未走完的 preparing 记录在收尾时落定为"被打断"态, 时间线以 ⏹ 呈现而非永远转圈
    for (let i: number = 0; i < turnMsg.toolCalls.length; i++) {
      turnMsg.toolCalls[i].preparing = false;
    }
    if (aborted && turnMsg.content === '' && turnMsg.toolCalls.length === 0) {
      conv.messages = conv.messages.filter((m: Message): boolean => m !== turnMsg);
      return;
    }
    if (aborted) {
      this.appendTurnNote(turnMsg, Constants.WORK_STOPPED_NOTE);
    }
    turnMsg.displayContent = turnMsg.content;
  }

  // 在轮次消息末尾追加标注(手动停止/超步/执行失败)
  private appendTurnNote(msg: Message, note: string): void {
    msg.content = msg.content === '' ? note : msg.content + '\n\n' + note;
    msg.displayContent = msg.content;
  }

  private scheduleStreamUpdate(): void {
    // 流式期间仅低频存档(5s, STREAM_THROTTLE_MS): 全量序列化所有会话开销大,
    // 曾经 50ms 一次直接撑爆共享堆(OOM)。常规持久化依赖工具步骤边界与
    // handleStreamDone/handleStreamError; @Observed Message 自身驱动子组件更新
    if (this.streamTimer !== -1) {
      return;
    }
    this.streamTimer = setTimeout(() => {
      this.streamTimer = -1;
      this.persistConversations();
    }, Constants.STREAM_THROTTLE_MS);
  }

  // 流式中按已累积输出字符数实时估算 token 速度 (约 1 字符 ≈ 1 token, 中文场景近似);
  // 流式结束后由 API 返回的 usage 派生的精确值覆盖.
  private updateLiveTokenSpeed(msg: Message, startMs: number): void {
    const now: number = Date.now();
    if (now - this.lastSpeedUpdateTime < 500) {
      return;
    }
    this.lastSpeedUpdateTime = now;
    const elapsedSec: number = (now - startMs) / 1000;
    if (elapsedSec <= 0) {
      return;
    }
    msg.tokenSpeed = (msg.content.length + msg.reasoning.length) / elapsedSec;
  }

  // 聊天模式流式请求(含本地内置联网搜索工具循环):
  // search_web 强制注入请求体(三协议), 是否调用由模型决定; 调用后在手机本地执行并回灌下一轮。
  // 服务端联网搜索开关(webSearchEnabled)完全不动; 引用格式指引随搜索结果回传,
  // 不改写系统提示词与请求前缀(保护跨轮 KV 缓存)。
  private async runChatStream(conv: Conversation, assistantMsg: Message,
    history: Message[], userText: string): Promise<void> {
    // 聊天流同样登记归属会话(与工作循环同一口径), 供"另一个会话在跑"的判定使用
    this.runningConvId = conv.id;
    let round: number = 0;
    let currentUserText: string = userText;
    let currentHistory: Message[] = history;
    let failed: boolean = false;
    // 当前聊天引擎生效的个性化指令拼进系统提示词(只复制一份请求用智能体, 不改会话状态)
    let requestAgent: Agent | null = this.agentWithPersonalInstructions(this.currentAgent);
    while (true) {
      round++;
      let streamStartMs: number = Date.now();
      let callbacks: StreamCallbacks = new StreamCallbacks();
      callbacks.onToken = (delta: string): void => {
        assistantMsg.content += delta;
        this.updateLiveTokenSpeed(assistantMsg, streamStartMs);
        this.scheduleStreamUpdate();
      };
      callbacks.onReasoning = (text: string): void => {
        assistantMsg.reasoning = text;
        this.updateLiveTokenSpeed(assistantMsg, streamStartMs);
        this.scheduleStreamUpdate();
      };
      callbacks.onUsage = (speed: number, hit: number): void => {
        if (speed > 0) {
          assistantMsg.tokenSpeed = speed;
        }
        if (hit >= 0) {
          assistantMsg.cacheHitRate = hit;
        }
        this.scheduleStreamUpdate();
      };
      callbacks.onToolCalls = (calls: ToolCallRecord[]): void => {
        // 模型生成调用参数过程中即时同步(preparing 态), 与工作模式行为一致
        for (let i: number = 0; i < calls.length; i++) {
          let call: ToolCallRecord = calls[i];
          if (call.name === '' || assistantMsg.toolCalls.indexOf(call) >= 0) {
            continue;
          }
          assistantMsg.toolCalls.push(call);
          call.preparing = true;
        }
      };
      callbacks.onRetry = (attempt: number, reason: string): void => {
        // 请求级自动重试开始(网络中断/流截断/429/5xx): 先清掉上一次尝试的半截正文、思考与
        // 未完成的工具行, 否则重试成功后会出现"旧半截 + 新全文"的重复(安卓版踩过的坑)。
        // 重试提示只做临时 toast, 不写进回答正文(会永久留在消息里)。
        assistantMsg.content = '';
        assistantMsg.reasoning = '';
        assistantMsg.toolCalls = [];
        this.updateLiveTokenSpeed(assistantMsg, streamStartMs);
        this.scheduleStreamUpdate();
        promptAction.showToast({
          message: reason + '，正在自动重试(第 ' + attempt.toString() + ' 次)…',
          duration: 3000
        });
      };
      callbacks.onError = (err: string): void => {
        failed = true;
        this.handleStreamError(assistantMsg, err);
      };
      // 多轮循环的收尾由本方法在结束时统一调用 handleStreamDone, 每轮不重复收尾
      callbacks.onDone = (_full: string): void => {};

      let result: ChatStreamResult = await ChatService.streamChat(
        this.apiConfig, requestAgent, currentHistory, currentUserText,
        this.thinkingEnabled, this.webSearchEnabled, callbacks, this.abortSignal);
      this.lastTurnTokens = result.usage.totalTokens();
      this.lastTurnCostText = ChatViewModel.formatUsageCost(result.usage);
      assistantMsg.thinkingSignature = result.thinkingSignature;
      assistantMsg.redactedThinking = result.redactedThinking;
      assistantMsg.reasoningItems = result.reasoningItems;
      // 中断: 与旧流程一致, 不做收尾(由 stopStreaming 负责状态)
      if (this.abortSignal.aborted) {
        return;
      }
      // 出错: handleStreamError 已提示, 继续走 handleStreamDone 同步 displayContent(与旧流程一致)
      if (failed) {
        break;
      }
      // 只看本轮是否有新工具调用: assistantMsg.toolCalls 是跨轮累计的(旧调用保留供回灌/展示),
      // 若用它判断, 模型给出最终回答(无新调用)的轮次也永远不满足退出条件
      let roundCalls: ToolCallRecord[] = result.toolCalls;
      if (roundCalls.length === 0) {
        break;
      }
      if (round >= Constants.CHAT_SEARCH_MAX_ROUNDS) {
        assistantMsg.content += '\n\n 已连续搜索 ' + Constants.CHAT_SEARCH_MAX_ROUNDS.toString() +
          ' 轮(防失控保险), 停止继续搜索。';
        break;
      }
      // 执行模型发起的本地工具调用(search_web / web_fetch 均在手机本地执行;
      // 其余未知调用填错误结果送回, 由模型自行纠正)
      for (let i: number = 0; i < roundCalls.length; i++) {
        let call: ToolCallRecord = roundCalls[i];
        call.preparing = false;
        if (call.result !== '') {
          continue;
        }
        let execStart: number = Date.now();
        // 新旧工具名都认: 历史消息里模型自己写过的旧名调用仍要能执行(否则会被判为未知工具)
        if (isLocalSearchToolName(call.name)) {
          let query: string = ChatViewModel.parseSearchQuery(call.argsJson);
          let outcome: LocalSearchOutcome = await ToolExecutionGuard.run(
            LocalWebSearch.searchWeb(query, this.abortSignal),
            Constants.WORK_TOOL_TIMEOUT_MS, this.abortSignal,
            (): LocalSearchOutcome => ChatViewModel.searchOutcomeWithError('本机搜索执行超时', true),
            (): LocalSearchOutcome => ChatViewModel.searchOutcomeWithError('本机搜索已取消', false, true));
          call.durationMs = Date.now() - execStart;
          call.timeout = outcome.timeout;
          call.cancelled = outcome.cancelled;
          if (outcome.ok) {
            call.isError = false;
            call.result = outcome.contentForAI;
            assistantMsg.content += '\n\n 进行了一次本机联网搜索(' + outcome.engineLabel + ')：' + query + '\n';
          } else {
            call.isError = true;
            call.result = '搜索失败: ' + outcome.errorMessage;
            assistantMsg.content += '\n\n 本机联网搜索失败：' + outcome.errorMessage + '\n';
          }
        } else if (call.name === WEB_FETCH_TOOL_NAME) {
          let args: Record<string, Object> = ChatViewModel.parseArgsObject(call.argsJson);
          let url: string = ChatViewModel.readArgString(args, 'url');
          let fetchResult: ToolExecResult = await ToolExecutionGuard.run(
            HarnessTools.toolWebFetch(args),
            Constants.WORK_TOOL_TIMEOUT_MS, this.abortSignal,
            (): ToolExecResult => ChatViewModel.toolResultError('web_fetch 执行超时', true),
            (): ToolExecResult => ChatViewModel.toolResultError('web_fetch 执行已取消', false, true));
          call.durationMs = Date.now() - execStart;
          call.timeout = fetchResult.timeout;
          call.cancelled = fetchResult.cancelled;
          call.isError = !fetchResult.ok;
          call.result = fetchResult.output;
          if (fetchResult.ok) {
            assistantMsg.content += '\n\n 读取了一次网页：' + (url === '' ? '(未提供 url)' : url) + '\n';
          } else {
            assistantMsg.content += '\n\n 读取网页失败：' +
              (url === '' ? '(未提供 url)' : url) + '\n';
          }
        } else {
          call.durationMs = 0;
          call.isError = true;
          call.result = '未知工具: ' + call.name +
            '(聊天模式仅支持 ' + LOCAL_SEARCH_TOOL_NAME + ' / ' + WEB_FETCH_TOOL_NAME + ')';
        }
      }
      this.persistConversations();
      this.notifyUIChange();
      // 下一轮: 历史包含带工具结果的 assistant 消息(conv.messages 末条), 不追加用户消息
      currentHistory = conv.messages;
      currentUserText = '';
    }
    this.handleStreamDone(assistantMsg, conv);
  }

  // search_web 参数解析: 取 query 字段, 解析失败回落原始参数文本
  private static parseSearchQuery(argsJson: string): string {
    try {
      let parsed: Object = JSON.parse(argsJson === '' ? '{}' : argsJson);
      if (typeof parsed === 'object' && parsed !== null && !(parsed instanceof Array)) {
        let q: Object = (parsed as Record<string, Object>)['query'];
        if (typeof q === 'string' && (q as string).trim() !== '') {
          return q as string;
        }
      }
    } catch (e) {
      // ignore
    }
    return argsJson.trim();
  }

  // 本地搜索的超时/取消兜底结果(与工具护栏一致: ok=false + errorMessage)
  private static searchOutcomeWithError(msg: string,
    timeout: boolean = false, cancelled: boolean = false): LocalSearchOutcome {
    let o: LocalSearchOutcome = new LocalSearchOutcome();
    o.ok = false;
    o.errorMessage = msg;
    o.timeout = timeout;
    o.cancelled = cancelled;
    return o;
  }

  // web_fetch 等工具的超时/取消兜底结果
  private static toolResultError(msg: string,
    timeout: boolean = false, cancelled: boolean = false): ToolExecResult {
    let r: ToolExecResult = new ToolExecResult();
    r.ok = false;
    r.output = 'ERROR: ' + msg;
    r.timeout = timeout;
    r.cancelled = cancelled;
    return r;
  }

  // 工具调用参数 JSON → 对象(解析失败回落空对象)
  private static parseArgsObject(argsJson: string): Record<string, Object> {
    try {
      let parsed: Object = JSON.parse(argsJson === '' ? '{}' : argsJson);
      if (typeof parsed === 'object' && parsed !== null && !(parsed instanceof Array)) {
        return parsed as Record<string, Object>;
      }
    } catch (e) {
      // ignore
    }
    let empty: Record<string, Object> = {};
    return empty;
  }

  private static readArgString(args: Record<string, Object>, key: string): string {
    let v: Object | undefined = args[key];
    if (typeof v === 'string') {
      return v as string;
    }
    return '';
  }

  private handleStreamError(msg: Message, err: string): void {
    if (msg.content === '') {
      msg.content = '【请求失败】' + err;
    } else {
      msg.content = msg.content + '\n\n【请求失败】' + err;
    }
    msg.displayContent = msg.content;
    this.markStreamEnd();
    this.streamTarget = null;
    if (this.streamTimer !== -1) {
      clearTimeout(this.streamTimer);
      this.streamTimer = -1;
    }
    // 失败也要立刻落盘: 这是用户最可能直接退出应用的时刻
    this.flushConversations();
  }

  private handleStreamDone(msg: Message, conv: Conversation): void {
    this.markStreamEnd();
    this.streamTarget = null;
    // 流式结束前同步 displayContent, 让 RichTextView 解析最终完整内容
    msg.displayContent = msg.content;
    if (this.streamTimer !== -1) {
      clearTimeout(this.streamTimer);
      this.streamTimer = -1;
    }
    this.pendingUIChange = false;
    if (this.abortSignal.aborted && msg.content === '') {
      // 中断且无内容, 移除 assistant
      conv.messages = conv.messages.filter((m: Message): boolean => m !== msg);
    }
    // 长会话里释放早期图片的内联 base64(缩略图仍在), 防止图片随历史无限常驻
    this.releaseOldImagePayloads(conv);
    // 一轮结束立刻落盘, 不等合并窗口: 用户此时切后台/杀进程的概率最高
    this.flushConversations();
    if (this.autoReadEnabled && !this.abortSignal.aborted && msg.content !== '') {
      this.readText(msg.id, msg.content);
    }
    // 通知 ChatPage isStreaming 等 VM 字段变化 (与流式内容无关, 走 refreshTick)
    this.notifyUIChange();
  }

  async readMessage(msgId: string): Promise<void> {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    for (let i: number = 0; i < conv.messages.length; i++) {
      let msg: Message = conv.messages[i];
      if (msg.id === msgId && msg.role === 'assistant') {
        await this.readText(msg.id, msg.content);
        return;
      }
    }
  }

  async stopReading(): Promise<void> {
    await this.onStopReading();
  }

  private async readText(id: string, markdown: string): Promise<void> {
    if (this.context === null) {
      return;
    }
    let plainText: string = stripMarkdown(markdown).trim();
    if (plainText === '') {
      return;
    }
    try {
      await this.onReadText(id, plainText);
    } catch (e) {
      let err: Error = e as Error;
      let message: string = err.message !== undefined ? err.message : '设备暂不支持朗读';
      promptAction.showToast({ message: '朗读失败：' + message, duration: 2500 });
    }
  }

  // 流式任务开始: 同步 AppStorage 标记, 供 EntryAbility.onBackground 判断是否申请后台保活
  private beginRunOwnership(convId: string): RunOwnership {
    this.runSerial++;
    let operation: RunOwnership = new RunOwnership();
    operation.serial = this.runSerial;
    operation.convId = convId;
    this.activeRun = operation;
    this.abortSignal = operation.signal;
    this.runningConvId = convId;
    this.markStreamStart();
    return operation;
  }

  private ownsRun(operation: RunOwnership): boolean {
    return this.activeRun === operation && !operation.signal.aborted;
  }

  private markStreamStart(): void {
    this.isStreaming = true;
    AppStorage.setOrCreate<boolean>('chatStreamingActive', true);
    // 任务可能是在应用已经处于后台时由定时提醒/分享入口启动的 —— 这时不会再收到
    // onBackground 回调, 必须主动申请长时任务, 否则进程随时可能被挂起, 表现为
    // "后台跑久了回来卡死/任务没跑完"。前台启动时 onBackground 仍会兜底。
    if (this.context !== null) {
      // 前台也预申请短时任务: 只有真正退后台才会计时/消耗配额, 但能把 3 分钟硬窗口
      // 提前挂好, 不依赖 onBackground 的到达时机。
      BackgroundTaskService.prepare(this.context);
      if (AppStorage.get<boolean>('appForeground') === false) {
        BackgroundTaskService.start(this.context);
      }
    }
  }

  // 流式任务结束: 同步标记并释放后台保活(前台期间未申请时为空操作)
  private markStreamEnd(): void {
    this.isStreaming = false;
    this.runningConvId = '';
    AppStorage.set<boolean>('chatStreamingActive', false);
    if (this.context !== null) {
      BackgroundTaskService.stop(this.context);
    }
  }

  // 停止流式(聊天流/工作模式循环通用)
  stopStreaming(): void {
    if (!this.isStreaming) {
      return;
    }
    let stoppedRun: RunOwnership | null = this.activeRun;
    this.activeRun = null;
    if (stoppedRun !== null) {
      stoppedRun.signal.aborted = true;
    }
    this.markStreamEnd();
    this.abortSignal.aborted = true;
    // Stop 是用户明确中止当前任务：尚未消费的插话/压缩命令不再作用于后续任务；
    // 已写入 UI 历史的普通插话仍保留，用户可重新发送或直接继续。
    this.workSteerQueue.clear();
    this.compactBoundaryRunId++;
    this.compactAtBoundaryRunning = false;
    ChatService.abort();
    AgentLoopService.abort();
    // 深度取消工具内 HTTP: 真正销毁在途 download_file / web_fetch 请求, 避免底层继续占用
    WorkToolRunner.abortToolRequests();
    WebFetchService.abortToolRequests();
    // 挂起中的 ask_user_question 立即落定(以取消收场), 避免工具永久挂起
    AskUserBridge.cancelAll();
    this.pendingAsk = null;
    if (this.streamTimer !== -1) {
      clearTimeout(this.streamTimer);
      this.streamTimer = -1;
    }
    this.streamTarget = null;
    // 停止生成后把已收到的内容立刻保存: 旧实现只清定时器不落盘,
    // 紧接着杀进程就会丢掉最后一段回复。
    this.flushConversations();
    this.notifyUIChange();
  }

  // 重新回答
  async regenerateMessage(msgId: string): Promise<void> {
    if (this.isStreaming) {
      promptAction.showToast({ message: 'AI 正在回复中，请稍候', duration: 2000 });
      return;
    }
    let convOpt: Conversation | null = this.currentConversation;
    if (convOpt === null) {
      return;
    }
    // 闭包内不继承可空变量的收窄, 先落成非空局部量
    let conv: Conversation = convOpt;
    let aiIdx: number = -1;
    for (let i: number = 0; i < conv.messages.length; i++) {
      if (conv.messages[i].id === msgId) {
        aiIdx = i;
        break;
      }
    }
    if (aiIdx < 0 || conv.messages[aiIdx].role !== 'assistant') {
      return;
    }
    let lastUser: Message | null = null;
    for (let i: number = aiIdx - 1; i >= 0; i--) {
      if (conv.messages[i].role === 'user') {
        lastUser = conv.messages[i];
        break;
      }
    }
    if (lastUser === null) {
      promptAction.showToast({ message: '未找到对应的问题', duration: 2000 });
      return;
    }
    if (this.apiConfig.apiKey === '') {
      promptAction.showToast({ message: '请先配置 API Key', duration: 2000 });
      return;
    }
    // 删除该 assistant 消息
    conv.messages.splice(aiIdx, 1);

    // 复制一份 user 消息(在末尾重新发送, 对齐 web 版 "重新回答" 行为)
    let regenContent: string = '重新回答：' + lastUser.content;
    let regenDisplay: string = '重新回答：' + (lastUser.displayContent === '' ? lastUser.content : lastUser.displayContent);
    let regenAttachments: Attachment[] = lastUser.attachments;
    let regenUserMsg: Message = Message.ofUser(generateMessageId(), regenContent, regenDisplay, regenAttachments);
    conv.messages.push(regenUserMsg);

    // 工作/交互模式: 重新执行任务循环(重走 Agent Loop)
    if (conv.mode === Constants.MODE_WORK || conv.mode === Constants.MODE_INTERACTIVE) {
      this.persistConversations();
      await this.executeWorkLoop(conv);
      return;
    }

    let newAssistant: Message = Message.ofAssistant(generateMessageId(), '');
    conv.messages.push(newAssistant);

    this.abortSignal = new AbortSignal();
    this.markStreamStart();
    this.streamTarget = newAssistant;
    this.streamTimer = -1;

    let history: Message[] = conv.messages.slice(0, conv.messages.length - 1);
    // 流式请求 + 本地联网搜索工具循环(与 sendUserMessage 共用)
    await this.runChatStream(conv, newAssistant, history, regenContent);
  }

  // 复制
  async copyText(text: string): Promise<void> {
    try {
      let pb = pasteboard.getSystemPasteboard();
      let data = pasteboard.createData(pasteboard.MIMETYPE_TEXT_PLAIN, text);
      await pb.setData(data);
    } catch (e) {
      // ignore
    }
  }

  async copyMessagePlain(msgId: string): Promise<void> {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    for (let i: number = 0; i < conv.messages.length; i++) {
      if (conv.messages[i].id === msgId) {
        let plain: string = stripMarkdown(conv.messages[i].content);
        // 仅在用户打开「AI生成标识」时, 复制文本末尾才带显式标识。
        await this.copyText(AigcMark.stampPlainText(plain));
        return;
      }
    }
  }

  async copyMessageMarkdown(msgId: string): Promise<void> {
    let conv: Conversation | null = this.currentConversation;
    if (conv === null) {
      return;
    }
    for (let i: number = 0; i < conv.messages.length; i++) {
      if (conv.messages[i].id === msgId) {
        await this.copyText(AigcMark.stampMarkdown(conv.messages[i].content));
        return;
      }
    }
  }

  // 生成图片缩略图(最长边 256px JPEG): 消息列表/气泡/预览条显示小图,
  // 点击灯箱才加载原图, 避免全尺寸 PixelMap 反复解码撑爆内存
  private async makeThumbnail(dataUrl: string): Promise<string> {
    if (!dataUrl.startsWith('data:image/')) {
      return '';
    }
    let src: image.ImageSource | null = null;
    let pixel: image.PixelMap | null = null;
    let packer: image.ImagePacker | null = null;
    try {
      let comma: number = dataUrl.indexOf(',');
      if (comma === -1) {
        return '';
      }
      let helper: util.Base64Helper = new util.Base64Helper();
      let bytes: Uint8Array = helper.decodeSync(dataUrl.substring(comma + 1));
      src = image.createImageSource(bytes.buffer);
      pixel = await src.createPixelMap({
        desiredSize: { width: 256, height: 256 }
      });
      packer = image.createImagePacker();
      let packed: ArrayBuffer = await packer.packToData(pixel, { format: 'image/jpeg', quality: 55 });
      return 'data:image/jpeg;base64,' + helper.encodeToStringSync(new Uint8Array(packed));
    } catch (error) {
      return '';
    } finally {
      try {
        if (pixel !== null) {
          pixel.release();
        }
      } catch (e) {
        // ignore
      }
      try {
        if (packer !== null) {
          packer.release();
        }
      } catch (e) {
        // ignore
      }
      try {
        if (src !== null) {
          src.release();
        }
      } catch (e) {
        // ignore
      }
    }
  }

  // 持久化(合并写): 工具步骤边界会连续请求, StorageManager 会在 800ms 内合并成一次。
  private async persistConversations(): Promise<boolean> {
    if (this.context === null) {
      return false;
    }
    try {
      await StorageManager.saveConversations(this.context, this.conversations);
      return true;
    } catch (e) {
      return false;
    }
  }

  /** 立即落盘(停止生成/切后台/退出前调用), 不等待合并窗口。 */
  async flushConversations(): Promise<boolean> {
    if (this.context === null) {
      return false;
    }
    try {
      return await StorageManager.flushConversations(this.context);
    } catch (e) {
      return false;
    }
  }
}

function stripMarkdown(md: string): string {
  // 先抽掉界面程序(否则整份程序源码会被当成"正文"复制出去)
  let text: string = GuncatUiParts.plainSummary(md);
  if (text.trim() === '') {
    text = md;
  }
  text = text.replace(/```[\s\S]*?```/g, '');
  text = text.replace(/`([^`]+)`/g, '$1');
  text = text.replace(/!\[[^\]]*\]\([^)]*\)/g, '');
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');
  text = text.replace(/^#{1,6}\s+/gm, '');
  text = text.replace(/\*\*([^*]+)\*\*/g, '$1');
  text = text.replace(/\*([^*]+)\*/g, '$1');
  text = text.replace(/^>\s?/gm, '');
  text = text.replace(/\|/g, '');
  text = text.replace(/^-{3,}$/gm, '');
  return text.trim();
}

// 整个循环历史消息数组的字符量(正文 + 工具参数与结果), 用于上下文预算
function loopMsgChars(messages: LoopMessage[]): number {
  let n: number = 0;
  for (let i: number = 0; i < messages.length; i++) {
    n += msgChars(messages[i]);
  }
  return n;
}

// 单条循环消息的字符量(正文 + 工具参数与结果 + 回传的思考内容)
function msgChars(m: LoopMessage): number {
  let n: number = m.content.length + m.reasoning.length +
    m.thinkingSignature.length + m.redactedThinking.length + m.reasoningItems.length;
  // 多模态载荷也是真实请求体的一部分。优先按最终会发送的形态计一次：
  // data URL > 原始字节编码后的 base64 > URL/file_id 引用。原图与 data URL 同时存在时不能重复累计。
  if (m.imageDataUrl !== '') {
    n += m.imageDataUrl.length;
  } else if (m.imageBytes !== null) {
    n += Math.ceil(m.imageBytes.byteLength * 4 / 3) + 64;
  } else {
    n += m.imageUrl.length + m.imageFileId.length;
  }
  n += m.imageMime.length + m.imageName.length;
  for (let c: number = 0; c < m.toolCalls.length; c++) {
    n += m.toolCalls[c].id.length + m.toolCalls[c].name.length +
      m.toolCalls[c].argsJson.length + m.toolCalls[c].result.length;
  }
  return n;
}

// 从 shell 工具调用参数里取命令正文; 解析失败返回空串(按写入处理, 串行执行)
function shellCommandOf(argsJson: string): string {
  if (argsJson === '') {
    return '';
  }
  try {
    let parsed: Object = JSON.parse(argsJson);
    if (typeof parsed === 'object' && parsed !== null && !(parsed instanceof Array)) {
      let v: Object = (parsed as Record<string, Object>)['command'];
      if (typeof v === 'string') {
        return v as string;
      }
    }
  } catch (e) {
    return '';
  }
  return '';
}

// 第一级压缩(无模型参与): 把 [from, to) 范围内过长的工具结果替换为头尾节选 +
// 精确省略提示(原文可随时用 read_file/search_files/parse_document 重新获取)。
// 返回是否有任何修剪发生。assistant 与其工具结果同在一条消息内, 不会拆散协议对。
// 压缩专用浅拷贝: 只复制对象外壳, 字符串字段继续共享(不可变)。
// 上下文压缩必须 copy-on-write, 不能直接改 LoopMessage 里的调用对象:
// 当前任务运行期间 LoopMessage 与时间线 Message 共用同一批 ToolCallRecord,
// 原地修剪会把用户看到/落盘的工具结果也永久截断。
function cloneToolCallsForPrune(calls: ToolCallRecord[]): ToolCallRecord[] {
  let out: ToolCallRecord[] = [];
  for (let i: number = 0; i < calls.length; i++) {
    let s: ToolCallRecord = calls[i];
    let d: ToolCallRecord = new ToolCallRecord();
    d.id = s.id;
    d.name = s.name;
    d.argsJson = s.argsJson;
    d.result = s.result;
    d.isError = s.isError;
    d.durationMs = s.durationMs;
    d.meta = s.meta;
    d.preparing = s.preparing;
    d.started = s.started;
    d.timeout = s.timeout;
    d.cancelled = s.cancelled;
    d.schemaError = s.schemaError;
    d.traceId = s.traceId;
    d.argsChunks = s.argsChunks.slice();
    d.displaySummary = s.displaySummary;
    d.displaySummaryKey = s.displaySummaryKey;
    out.push(d);
  }
  return out;
}

function pruneOldToolResults(messages: LoopMessage[], from: number, to: number,
  stats?: ToolPruneStats | null): boolean {
  let pruned: boolean = false;
  let end: number = Math.min(to, messages.length);
  for (let i: number = from; i < end; i++) {
    let m: LoopMessage = messages[i];
    if (m.role !== 'assistant') {
      continue;
    }
    let calls: ToolCallRecord[] = m.toolCalls;
    let copied: boolean = false;
    for (let c: number = 0; c < calls.length; c++) {
      let call: ToolCallRecord = calls[c];
      const trimArgs: boolean = call.argsJson.length > 16384;
      const trimResult: boolean = call.result.length > Constants.WORK_PRUNE_RESULT_MAX_CHARS;
      if (!trimArgs && !trimResult) {
        continue;
      }
      if (!copied) {
        // 第一条需要修剪的调用出现时, 整个数组换成副本并挂回 LoopMessage,
        // 之后的修改只影响请求历史。
        calls = cloneToolCallsForPrune(calls);
        m.toolCalls = calls;
        copied = true;
      }
      call = calls[c];
      let callSaved: number = 0;
      let trimmedArgs: boolean = false;
      let trimmedResult: boolean = false;
      // 旧调用的参数同样会永久占上下文: write_file/append_file 的 argsJson 最大
      // 512KB, 几次之后就能把一轮请求推到几十 MB。参数本身对后续推理的边际价值
      // 很低, 超过阈值后替换成合法 JSON 占位(保持 tool_calls 协议可解析)。
      if (trimArgs) {
        let beforeArgs: number = call.argsJson.length;
        call.argsJson = '{"_note":"早期调用参数已在历史压缩中省略"}';
        callSaved += beforeArgs - call.argsJson.length;
        trimmedArgs = true;
        pruned = true;
      }
      if (trimResult) {
        let originalResult: string = call.result;
        let headEnd: number = Constants.WORK_PRUNE_KEEP_HEAD;
        if (headEnd > 0 && headEnd < originalResult.length) {
          let headCode: number = originalResult.charCodeAt(headEnd - 1);
          if (headCode >= 0xD800 && headCode <= 0xDBFF) {
            headEnd--;
          }
        }
        let tailStart: number = originalResult.length - Constants.WORK_PRUNE_KEEP_TAIL;
        if (tailStart >= 0 && tailStart < originalResult.length) {
          let tailCode: number = originalResult.charCodeAt(tailStart);
          if (tailCode >= 0xDC00 && tailCode <= 0xDFFF) {
            tailStart++;
          }
        }
        let omitted: number = originalResult.length - headEnd -
          (originalResult.length - tailStart);
        call.result = originalResult.substring(0, headEnd) +
          '\n[...早期工具结果已修剪, 省略 ' + omitted.toString() +
          ' 字符; 需要原文时用 read_file/search_files/parse_document 重新获取...]\n' +
          originalResult.substring(tailStart);
        callSaved += originalResult.length - call.result.length;
        trimmedResult = true;
        pruned = true;
      }
      if ((trimmedArgs || trimmedResult) && stats !== undefined && stats !== null) {
        stats.calls++;
        stats.charsSaved += callSaved;
        if (trimmedArgs) {
          stats.argsTrimmed++;
        }
        if (trimmedResult) {
          stats.resultsTrimmed++;
        }
      }
    }
  }
  return pruned;
}

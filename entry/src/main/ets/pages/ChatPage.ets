import { ChatViewModel } from '../viewmodel/ChatViewModel';
import { SettingsSession } from '../viewmodel/SettingsSession';
import { ChatBubbleView } from '../views/ChatBubbleView';
import { MessageInputView } from '../views/MessageInputView';
import { ToggleSwitch } from '../components/ToggleSwitch';
import { AgentDrawerView } from '../views/AgentDrawerView';
import { DswSidebar } from '../views/DswSidebar';
import { AskUserCard } from '../views/AskUserCard';
import { FlyInLaunchView } from '../views/FlyInLaunchView';
import { ToastView } from '../views/ToastView';
import { ImageLightbox } from '../views/ImageLightbox';
import { PlayGuidePanel } from '../views/PlayGuidePanel';
import { WorkspaceBar, WorkspaceFileIcons } from '../views/WorkspaceBar';
import { AigcBadge } from '../views/AigcBadge';
import { WorkTurnView } from '../views/WorkTurnView';
import { WorkArtifactsCard } from '../views/WorkArtifactsCard';
import { WorkArtifactFile, WorkArtifactSummary, WorkArtifactUtil } from '../common/WorkArtifacts';
import { Constants } from '../common/Constants';
import { GuncatUiEvent } from '../common/GuncatUiRuntime';
import { GuncatUiParts } from '../common/GuncatUiParts';
import { SendRoute } from '../common/SteerQueue';
import { SlashCommandCatalog, SlashCommandExecutionResult } from '../common/SlashCommand';
import { Message } from '../model/Message';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { Agent } from '../model/Agent';
import { Conversation } from '../model/Conversation';
import { ConversationListItem } from '../model/ConversationListItem';
import { ApiProfile } from '../model/ApiProfile';
import { FileItem, PreviewData } from '../common/Types';
import { WorkFileService, WorkspaceFileInfo } from '../service/WorkFileService';
import { GoalService, GoalItem } from '../service/GoalService';
import { generateMessageId } from '../common/Utils';
import { VoiceInputService } from '../service/VoiceInputService';
import {
  ReaderCallbacks,
  ReaderProgress,
  ReaderVoiceOption,
  TextReaderService
} from '../service/TextReaderService';
import { abilityAccessCtrl, common, PermissionRequestResult } from '@kit.AbilityKit';
import {KeyboardAvoidMode, router, window, promptAction } from '@kit.ArkUI';
import { BusinessError } from '@kit.BasicServicesKit';
import { DocxExporter } from '../export/DocxExporter';

// 详情面板统计快照(仅 ChatPage 内部使用): rebuildWorkStats 每次整体重建后赋值,
// 面板统计区只依赖这一个顶层状态 —— 顶层 @State 整体重赋值是与文件预览条 previewItems
// 相同的已验证刷新通道, 避免统计文本因零散属性/getter 缺少观察通道而冻结
class WorkPanelStats {
  elapsedSec: number = 0;
  speedText: string = '—';
  cacheText: string = '—';
  toolCalls: number = 0;
  goalText: string = '';
  turnTokensText: string = '—';
  turnCostText: string = '—';
}

@Entry
@Component
struct ChatPage {
  @State private vm: ChatViewModel = new ChatViewModel();
  // 设置页「AI生成标识」开关(默认关闭): 关闭时朗读控制条等界面不显示 AI 角标
  @StorageProp('aigcMarkEnabled') private aigcMarkEnabled: boolean = false;
  @StorageLink('sharedFileUris') @Watch('onSharedFileUrisChanged')
  private sharedFileUris: string = '';
  // 前后台状态(EntryAbility 写入): 后台期间不重建页面/不滚动态, 回前台补一次刷新
  @StorageLink('appForeground') @Watch('onAppForegroundChanged')
  private appForeground: boolean = true;
  @State private inputText: string = '';
  // 手动压缩借用流式忙碌态时, 不再把输入当成普通任务的插话送入队列。
  @State private compactCommandRunning: boolean = false;
  @State private drawerOpen: boolean = false;
  @State private playGuideOpen: boolean = false;
  // ===== 桌面宽屏三栏布局(对齐 dsh AppFrame): 侧栏 | 会话 | 详情 =====
  @State private isWide: boolean = false;
  @State private sidebarCollapsed: boolean = false;
  @State private detailsOpen: boolean = false;
  // 宽屏下详情面板只自动打开一次, 之后尊重用户手动开合
  private detailsAutoOpened: boolean = false;
  // 会话列表轻量投影(传给侧栏/抽屉, 避免 @Prop 深拷贝全部消息)
  @State private convListItems: ConversationListItem[] = [];
  // 工作模式计时计数(流式期间每 3 秒兜底刷新一次工作区面板)
  private workTickCounter: number = 0;
  // 页面根 Stack 相对窗口的偏移(状态栏等安全区): 全局坐标 → 页面坐标换算用
  private rootOffsetX: number = 0;
  private rootOffsetY: number = 0;
  // 空状态锚点最近一次上报的窗口全局坐标(-1 表示尚未布局)
  private anchorGlobalX: number = -1;
  private anchorGlobalY: number = -1;

  // 用最新偏移重算英雄图标落点: 根布局与锚点的 onAreaChange 触发顺序不保证,
  // 双方都只存值并调用本方法, 任何一侧后到都能得到正确结果(最大化/还原后自动纠正)。
  // 启动动画已结束时图标常驻空状态, 直接平滑跟随新落点(否则位置停在旧窗口坐标)。
  private recomputeHeroTarget(): void {
    if (this.anchorGlobalX < 0 || this.anchorGlobalY < 0) {
      return;
    }
    this.heroTargetX = this.anchorGlobalX - this.rootOffsetX;
    this.heroTargetY = this.anchorGlobalY - this.rootOffsetY;
    this.heroTargetSize = 96;
    if (!this.launchVisible) {
      animateTo({
        duration: 200,
        curve: Curve.EaseOut
      }, () => {
        this.heroX = this.heroTargetX;
        this.heroY = this.heroTargetY;
        this.heroSize = this.heroTargetSize;
      });
    }
  }
  @State private launchVisible: boolean = true;
  @State private inputAreaVisible: boolean = false;
  // 单一“hero 图标”节点：不依赖共享元素转场，避免交叉淡化导致的发白闪烁
  @State private heroVisible: boolean = true;
  @State private heroX: number = 0;
  @State private heroY: number = 0;
  @State private heroSize: number = 60;
  private heroTargetX: number = 0;
  private heroTargetY: number = 0;
  private heroTargetSize: number = 96;
  private emptyStateBaseX: number = 0;
  private emptyStateBaseY: number = 0;
  private rootW: number = 360;
  private rootH: number = 780;
  @State private lightboxVisible: boolean = false;
  @State private lightboxUrl: string = '';
  @State private toastMessage: string = '';
  @State private toastVisible: boolean = false;
  @State private isListening: boolean = false;
  @State private refreshTick: number = 0;
  // 空态模式胶囊"正在切往哪一档"(agentId, 空串 = 没有换挡在飞, 完全跟随 vm 的真实模式)。
  // 存在的理由见 switchLoopMode(): 点击后深色滑块必须**立刻**落到手点的那一档, 不能等会话切过来。
  @State private pendingModeTab: string = '';
  // 详情面板统计快照: rebuildWorkStats 整体重建后赋值, 统计区只读这份快照
  @State private workStats: WorkPanelStats = new WorkPanelStats();
  // 工作模式工作区弹层开关(挂在"工作模式"胶囊上方)
  @State private workspacePopupOpen: boolean = false;
  // 模型选择弹层开关(挂在输入区左下角模型胶囊上方)
  @State private modelMenuOpen: boolean = false;
  @State private previewItems: PreviewData[] = [];
  // 工作模式产物汇总卡(对话流末尾 Codex 风格 Changes 卡片)
  @State private workArtifacts: WorkArtifactFile[] = [];
  @State private workArtifactAdds: number = 0;
  @State private workArtifactDels: number = 0;
  @State private readerVisible: boolean = false;
  @State private readerPhase: string = '';
  @State private readerProgress: number = 0;
  @State private readerVoiceIndex: number = 0;
  @State private readerVoices: ReaderVoiceOption[] = [];
  @State private readerSpeed: number = 1;
  @State private readerPaused: boolean = false;
  @State private readerOffsetX: number = 0;
  @State private readerOffsetY: number = 0;
  private readerDragStartX: number = 0;
  private readerDragStartY: number = 0;
  // 消息列表滚动控制器 + 自动置底
  private messageScroller: Scroller = new Scroller();
  // 是否仍处于“贴底跟随”状态。只有停在底部时才跟随流式内容继续下滚；
  // 用户一旦手动上翻就立刻脱离，回到底部后自动恢复。
  private followBottom: boolean = true;
  // 手动上翻后显示“回到底部”胶囊按钮(仅状态切换时赋值, 不在滚动帧里反复刷新)
  @State private showScrollToBottom: boolean = false;
  private toastTimer: number = -1;
  // 会话工作时间计时: 工作模式任务执行期间每秒累计(秒数存 VM 供工作区面板显示), 切换/新建会话归零
  private workTickTimer: number = -1;
  private lastWorkConvId: string = '';
  // 上一次流式状态: 用于任务结束瞬间自动滚到底部, 让刚生成的产物卡片直接可见
  private lastStreamingState: boolean = false;
  private voiceInputService: VoiceInputService = new VoiceInputService();
  // 用户手指触摸/惯性滚动期间暂停自动置底。
  // 注意不能在 TouchType.Up 时立刻放开：Fling 惯性还在继续，自动置底会把它
  // 反复拽回底部，表现就是用户上翻时页面持续抖动。这里等 onScrollStop 再释放。
  private userScrolling: boolean = false;
  // 当前是否有触摸/惯性滚动事件在进行(用于区分“轻点”和“真的在滚”)
  private scrollGestureActive: boolean = false;
  // 轻点后手指已抬起、但没有产生滚动时的兜底释放定时器
  private scrollReleaseTimer: number = -1;
  // 自动置底的合并定时器: VM 一刷新就立刻滚动会在同一帧堆多个 scrollTo
  private scrollToBottomTimer: number = -1;
  // 流式自动置底定时器句柄(页面销毁时需清理)
  private streamScrollTimer: number = -1;
  // VM 通知合并: 工具步骤边界可能一次触发多条 notifyUIChange, 原先每条都重建
  // 预览条/统计/产物/侧栏并整页刷新。60ms 合并窗口把一轮工具事件压成一次刷新。
  private uiRefreshTimer: number = -1;
  // 产物汇总的输入签名: 消息/工具结果没变时跳过 JSON.parse 全量扫描
  private artifactsSig: string = '';
  // 消息时间线窗口: 只渲染最近 N 条(可点顶部按钮向前扩展)。
  // 长会话里每条历史消息都会实例化 ChatBubbleView/RichTextView(以及交互模式的
  // GuncatUiView), 打开一个几百轮的会话等于在主线程一次性解析几百份 Markdown,
  // 这正是"历史对话积累过多"后闪退/卡死的直接原因。窗口化后渲染成本与历史总长
  // 解耦, 仍可按需回看更早内容。
  private static readonly MESSAGE_WINDOW_STEP: number = 40;
  @State private messageWindowSize: number = ChatPage.MESSAGE_WINDOW_STEP;
  private lastWindowConvId: string = '';

  // 输入区是"输入容器 + 底栏按钮"的复合块: 默认的键盘避让(OFFSET)只保证光标所在行可见,
  // 键盘弹起后容器底栏(语音/拍照/附件/发送)会落到键盘下面点不到。改成 RESIZE 让页面整体
  // 让出键盘高度, 输入时整块输入区都留在键盘上方; 空态 hero 图标由锚点 onAreaChange 跟随新落点。
  onPageShow(): void {
    this.getUIContext().setKeyboardAvoidMode(KeyboardAvoidMode.RESIZE);
    // 从文件管理 / 设置等独立页返回时重新读盘当前会话工作区, 外部改动立即可见
    if (this.vm.ready) {
      this.vm.refreshWorkspace(true);
    }
  }

  aboutToAppear(): void {
    let context: common.UIAbilityContext = getContext(this) as common.UIAbilityContext;
    this.vm.setContext(context);
    this.initHeroLayout();
    let readerCallbacks: ReaderCallbacks = new ReaderCallbacks();
    readerCallbacks.onChange = (state: ReaderProgress): void => {
      this.readerVisible = state.visible;
      this.readerPhase = state.phase;
      this.readerProgress = state.progress;
      this.readerVoiceIndex = state.voiceIndex;
      this.readerVoices = state.voices;
      this.readerSpeed = state.speed;
      this.readerPaused = state.paused;
    };
    TextReaderService.setCallbacks(readerCallbacks);
    this.vm.onReadText = async (id: string, text: string): Promise<void> => {
      await TextReaderService.read(context, id, text);
    };
    this.vm.onStopReading = async (): Promise<void> => {
      await TextReaderService.stop();
    };
    this.vm.setStateChangeListener(() => {
      this.scheduleUiRefresh();
    });
    this.vm.init().then(() => {
      this.refreshTick++;
      this.lastWindowConvId = this.vm.currentConversationId;
      this.messageWindowSize = ChatPage.MESSAGE_WINDOW_STEP;
      this.convListItems = this.vm.getConversationListItems();
      this.rebuildWorkArtifacts();
      this.consumeSharedFiles();
      setTimeout(() => {
        if (!this.userScrolling) {
          this.followBottom = true;
          this.showScrollToBottom = false;
          this.scrollToBottomNow(true);
        }
      }, 100);
    });
    // 工作模式工作时间计时: 面板随开随关, 计时必须挂在常驻的 ChatPage 上才不中断
    this.workTickTimer = setInterval((): void => {
      // 后台时只保留计时, 不做任何文件 IO / UI 投影。系统在后台本来就会限制
      // 进程调度, 这里每秒读 .schedule.json + 每 3 秒全量扫工作区会显著放大
      // "后台待久了回来卡死"的概率。
      if (AppStorage.get<boolean>('appForeground') === false) {
        if (this.vm.agentLoopMode && this.vm.isStreaming) {
          this.vm.workElapsedSec++;
        }
        return;
      }
      if (!this.vm.agentLoopMode) {
        return;
      }
      if (this.vm.currentConversationId !== this.lastWorkConvId) {
        this.lastWorkConvId = this.vm.currentConversationId;
        this.vm.workElapsedSec = 0;
      }
      if (this.vm.isStreaming) {
        this.vm.workElapsedSec++;
      }
      // Guncat Work 6.1: 定时提醒推进 + ask_user 待答同步(秒级轮询足够)
      this.vm.tickSchedules();
      this.vm.syncPendingAsk();
      // 每 3 秒兜底刷新工作区文件列表: 流式期间始终刷新(工具结果已有即时刷新, 这里覆盖其余变化);
      // 非流式但工作区面板/弹层可见时也刷新, 覆盖定时任务等后台写入
      this.workTickCounter++;
      if (this.vm.agentLoopMode && this.workTickCounter % 3 === 0 &&
        (this.vm.isStreaming || this.detailsOpen || this.workspacePopupOpen)) {
        this.vm.refreshWorkspace();
      }
      // 详情面板统计快照每秒重建: 顶层 @State 整体重赋值驱动统计区逐秒刷新
      // (任务用时逐秒走字, 流式速度/缓存命中随最新消息更新)
      if (this.vm.agentLoopMode && this.detailsOpen) {
        this.rebuildWorkStats();
      }
    }, 1000);
    // 流式期间每 100ms 检查一次: 只有仍在“贴底跟随”时才置底。
    // 用户手动上翻后 followBottom=false, 这里完全不动滚动位置, 因此不会和
    // 手势/惯性抢滚动、也不会出现页面被反复拽回的抖动。
    this.startStreamScrollTimer();
  }

  // 100ms 跟随定时器只在前后台前台运行: 后台不需要滚动, 停掉可减少唤醒与 CPU 占用。
  private startStreamScrollTimer(): void {
    if (this.streamScrollTimer !== -1) {
      return;
    }
    this.streamScrollTimer = setInterval(() => {
      if (AppStorage.get<boolean>('appForeground') === false) {
        return;
      }
      if (this.vm.isStreaming && !this.userScrolling && this.followBottom) {
        this.scrollToBottomNow(false);
      }
    }, 100);
  }

  private stopStreamScrollTimer(): void {
    if (this.streamScrollTimer !== -1) {
      clearInterval(this.streamScrollTimer);
      this.streamScrollTimer = -1;
    }
  }

  private onAppForegroundChanged(): void {
    if (this.appForeground) {
      // 后台期间积压的 VM 变更没有刷新, 回前台补一次。
      // 是否置底由 runUiRefresh 依据"是否刚结束流式/是否有新产物"决定,
      // 不在这里无条件滚动, 避免用户回前台时丢失原来的阅读位置。
      this.startStreamScrollTimer();
      this.scheduleUiRefresh();
      return;
    }
    // 切后台: 取消尚未执行的刷新, 不让整页重建在后台发生
    this.stopStreamScrollTimer();
    if (this.uiRefreshTimer !== -1) {
      clearTimeout(this.uiRefreshTimer);
      this.uiRefreshTimer = -1;
    }
  }

  // 合并多次 VM 通知, 60ms 内只做一次重投影 + 整页刷新。
  private scheduleUiRefresh(): void {
    if (!this.appForeground) {
      return;
    }
    if (this.uiRefreshTimer !== -1) {
      return;
    }
    this.uiRefreshTimer = setTimeout((): void => {
      this.uiRefreshTimer = -1;
      this.runUiRefresh();
    }, 60);
  }

  private runUiRefresh(): void {
    if (!this.appForeground) {
      return;
    }
    // 记录本次回调前的流式状态与产物数量, 用于判断“任务刚结束/产物卡刚出现”时需要置底
    const wasStreaming: boolean = this.lastStreamingState;
    const prevArtifacts: number = this.workArtifacts.length;
    // 切到非 Agent Loop 模式的智能体/会话时收起工作区弹层
    if (!this.vm.agentLoopMode && this.workspacePopupOpen) {
      this.workspacePopupOpen = false;
    }
    // 切换/新建会话时工作时间归零
    if (this.vm.currentConversationId !== this.lastWorkConvId) {
      this.lastWorkConvId = this.vm.currentConversationId;
      this.vm.workElapsedSec = 0;
    }
    // 切会话时把消息窗口收回默认大小: 新会话不应继承上一个会话"展开了 300 条"的状态
    if (this.vm.currentConversationId !== this.lastWindowConvId) {
      this.lastWindowConvId = this.vm.currentConversationId;
      this.messageWindowSize = ChatPage.MESSAGE_WINDOW_STEP;
      // 不同会话的工作区是不同目录, 旧的产物签名必须失效
      this.artifactsSig = '';
    }
    this.rebuildPreviewItems();
    // 详情面板统计快照随 VM 状态变化重建(工具结果/流式统计到达后立刻反映)
    this.rebuildWorkStats();
    // 产物汇总卡同样随工具结果/工作区刷新即时重建
    this.rebuildWorkArtifacts();
    // 侧栏/抽屉的会话列表轻量投影(新增/删除/改名后同步)
    this.convListItems = this.vm.getConversationListItems();
    this.lastStreamingState = this.vm.isStreaming;
    this.refreshTick++;
    // 流式中的常态跟随由 100ms 定时器负责, 这里不重复排队。
    // 任务刚结束或产物卡刚出现时, 补一次置底, 避免用户手动下翻才能看到产物；
    // 只有仍在贴底跟随时才滚动: 用户上翻后不能被 60ms 的 VM 刷新反复拽回底部。
    if (this.followBottom && !this.userScrolling && !this.vm.isStreaming &&
      (wasStreaming || (this.workArtifacts.length > 0 && prevArtifacts === 0))) {
      this.scrollToBottomDelayed(false);
    }
  }

  private onSharedFileUrisChanged(): void {
    this.consumeSharedFiles();
  }

  private consumeSharedFiles(): void {
    if (this.sharedFileUris === '') {
      return;
    }
    // VM 还没恢复完状态时不能消费: 此刻 currentConversation 为 null, 分享文件会"既落不进
    // 工作区、也没有任何提示", 只剩附件区里一个缩略图 —— 报障里的"概率性不同步到工作区"
    // 就是这条时序(AppStorage 的分享载荷可能早于 init 完成到达)。
    // 不消费也不清空载荷: init().then() 里会再走一次 consumeSharedFiles。
    if (!this.vm.ready) {
      return;
    }
    let payload: string = this.sharedFileUris;
    this.sharedFileUris = '';
    try {
      let parsed: Object = JSON.parse(payload);
      if (!(parsed instanceof Array)) {
        return;
      }
      let values: Object[] = parsed as Object[];
      let uris: string[] = [];
      for (let i: number = 0; i < values.length; i++) {
        if (typeof values[i] === 'string') {
          uris.push(values[i] as string);
        }
      }
      this.vm.acceptSharedFiles(uris);
    } catch (error) {
      console.error('Failed to consume shared files');
    }
  }

  aboutToDisappear(): void {
    if (this.isListening) {
      this.voiceInputService.cancel();
    }
    // 页面销毁时把合并窗口里的存档落盘(不阻塞, flush 内部同步写)
    this.vm.flushConversations();
    if (this.toastTimer !== -1) {
      clearTimeout(this.toastTimer);
      this.toastTimer = -1;
    }
    if (this.workTickTimer !== -1) {
      clearInterval(this.workTickTimer);
      this.workTickTimer = -1;
    }
    if (this.streamScrollTimer !== -1) {
      this.stopStreamScrollTimer();
    }
    if (this.scrollToBottomTimer !== -1) {
      clearTimeout(this.scrollToBottomTimer);
      this.scrollToBottomTimer = -1;
    }
    if (this.scrollReleaseTimer !== -1) {
      clearTimeout(this.scrollReleaseTimer);
      this.scrollReleaseTimer = -1;
    }
    if (this.uiRefreshTimer !== -1) {
      clearTimeout(this.uiRefreshTimer);
      this.uiRefreshTimer = -1;
    }
  }

  private async initHeroLayout(): Promise<void> {
    try {
      const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
      const win = await window.getLastWindow(context);
      const rect = win.getWindowProperties().windowRect;
      const w: number = this.getUIContext().px2vp(rect.width);
      const h: number = this.getUIContext().px2vp(rect.height);
      const startSize: number = 60;
      const targetSize: number = 96;
      const headerH: number = 64;
      const inputH: number = 108;
      this.heroSize = startSize;
      this.heroX = w / 2 - startSize / 2;
      this.heroY = h / 2 - startSize / 2;
      this.heroTargetX = w / 2 - targetSize / 2;
      const msgH: number = h - headerH - inputH;
      this.heroTargetY = headerH + msgH / 2 - targetSize / 2;
      this.heroTargetSize = targetSize;
    } catch (error) {
      const w: number = 360;
      const h: number = 780;
      this.heroSize = 60;
      this.heroX = w / 2 - 30;
      this.heroY = h / 2 - 30;
      this.heroTargetX = w / 2 - 48;
      this.heroTargetY = h / 2 - 48 - 22;
      this.heroTargetSize = 96;
    }
  }

  private updateHeroStart(): void {
    const startSize: number = 60;
    this.heroSize = startSize;
    this.heroX = this.rootW / 2 - startSize / 2;
    this.heroY = this.rootH / 2 - startSize / 2;
  }

  private startHeroTransition(): void {
    animateTo({
      duration: 360,
      curve: Curve.EaseOut
    }, () => {
      this.heroX = this.heroTargetX;
      this.heroY = this.heroTargetY;
      this.heroSize = this.heroTargetSize;
    });
    // 等 hero 到位后再关闭启动层、显示底部输入区
    setTimeout(() => {
      this.launchVisible = false;
      this.inputAreaVisible = true;
    }, 380);
  }

  private showToast(msg: string): void {
    if (this.toastTimer !== -1) {
      clearTimeout(this.toastTimer);
    }
    this.toastMessage = msg;
    this.toastVisible = true;
    this.toastTimer = setTimeout(() => {
      this.toastVisible = false;
      this.toastTimer = -1;
    }, 1000);
  }

  // 设置页是独立路由页: 把当前 VM 交给设置页共享, 保存后由 VM 通知本页刷新。
  // 不再常驻挂载整棵设置表单, 聊天页流式刷新时也不会重复求值配置项。
  private openSettings(): void {
    SettingsSession.bind(this.vm);
    router.pushUrl({ url: 'pages/SettingsPage' }).catch((): void => {
      this.showToast('无法打开设置');
    });
  }

  // 文件管理页独立路由: 交接当前 VM, 用于读取实时对话列表并在改动后刷新工作区索引
  private openWorkspaceManager(): void {
    SettingsSession.bind(this.vm);
    router.pushUrl({ url: 'pages/WorkspaceManagerPage' }).catch((): void => {
      this.showToast('无法打开文件管理');
    });
  }

  // 用量页独立路由: 只读取本地日聚合账本, 不把统计对象挂到聊天页状态里。
  private openUsage(): void {
    router.pushUrl({ url: 'pages/UsagePage' }).catch((): void => {
      this.showToast('无法打开用量统计');
    });
  }

  // 同步“是否贴底”到 UI 状态。只在值变化时写 @State, 避免滚动帧里反复触发重建。
  private setFollowBottom(follow: boolean): void {
    this.followBottom = follow;
    const shouldShow: boolean = !follow;
    if (this.showScrollToBottom !== shouldShow) {
      this.showScrollToBottom = shouldShow;
    }
  }

  private isMessageAtEnd(): boolean {
    try {
      return this.messageScroller.isAtEnd();
    } catch (e) {
      // Scroller 尚未和 Scroll 绑定(启动瞬间/页面销毁)时按“已到底”处理,
      // 避免误显示回到底部按钮。
      return true;
    }
  }

  // 立即滚到消息底部。force=false 用于自动跟随: 已经贴底时跳过, 省掉无意义的
  // scrollTo 调用; force=true 用于发送/切换会话/点击回到底部等显式动作。
  private scrollToBottomNow(force: boolean): void {
    if (!force) {
      if (this.isMessageAtEnd()) {
        return;
      }
    }
    try {
      this.messageScroller.scrollTo({
        xOffset: 0,
        yOffset: 999999,
        animation: { duration: 0 }
      });
    } catch (e) {
      // 控制器未绑定(首帧/销毁中): 下一轮定时器会重试, 不在这里抛错
    }
  }

  // 滚动到消息底部(延迟到布局更新后执行)。
  // force=true: 发送消息 / 切换·新建会话等用户显式动作, 同时恢复贴底跟随;
  // force=false: 流式/VM 刷新触发的自动跟随, 用户已上翻时直接放弃。
  private scrollToBottomDelayed(force: boolean = true): void {
    if (force) {
      this.userScrolling = false;
      this.scrollGestureActive = false;
      this.setFollowBottom(true);
      if (this.scrollReleaseTimer !== -1) {
        clearTimeout(this.scrollReleaseTimer);
        this.scrollReleaseTimer = -1;
      }
      // 作废之前排队的自动置底，改为在最新布局完成后重新滚一次
      if (this.scrollToBottomTimer !== -1) {
        clearTimeout(this.scrollToBottomTimer);
        this.scrollToBottomTimer = -1;
      }
    } else if (this.userScrolling || !this.followBottom) {
      return;
    }
    // 合并同一帧内的多次请求: 60ms 的 VM 刷新 + 100ms 流式定时器可能同时到达
    if (this.scrollToBottomTimer !== -1) {
      return;
    }
    this.scrollToBottomTimer = setTimeout((): void => {
      this.scrollToBottomTimer = -1;
      if (!force && (this.userScrolling || !this.followBottom)) {
        return;
      }
      this.scrollToBottomNow(force);
    }, 80);
  }

  // 用户手指抬起后，等一小段时间确认没有进入惯性滚动再恢复自动跟随。
  // 真正有 Fling 时 onDidScroll 会先把 scrollGestureActive 置 true，这里不抢跑。
  private scheduleScrollRelease(): void {
    if (this.scrollReleaseTimer !== -1) {
      clearTimeout(this.scrollReleaseTimer);
    }
    this.scrollReleaseTimer = setTimeout((): void => {
      this.scrollReleaseTimer = -1;
      if (!this.scrollGestureActive) {
        // 只是轻点/长按，没有产生滚动: 恢复触摸前的跟随状态。
        // 不能在这里重新判断 isAtEnd —— 流式内容可能刚好把底部顶高，
        // 轻点一下消息就会被误判成“用户上翻”并弹出回到底部按钮。
        this.userScrolling = false;
        this.scrollGestureActive = false;
      }
    }, 180);
  }

  private finishUserScroll(): void {
    if (this.scrollReleaseTimer !== -1) {
      clearTimeout(this.scrollReleaseTimer);
      this.scrollReleaseTimer = -1;
    }
    this.userScrolling = false;
    this.scrollGestureActive = false;
    this.setFollowBottom(this.isMessageAtEnd());
  }

  // 点击“回到底部”: 恢复贴底跟随并立刻追上最新内容
  private jumpToBottom(): void {
    this.userScrolling = false;
    this.scrollGestureActive = false;
    if (this.scrollReleaseTimer !== -1) {
      clearTimeout(this.scrollReleaseTimer);
      this.scrollReleaseTimer = -1;
    }
    this.setFollowBottom(true);
    this.scrollToBottomNow(true);
  }

  // 把某条消息内容原样填回输入框(用户消息下方的"重新编辑"入口, 对齐主流 Agent)
  private fillInputFromMessage(msg: Message): void {
    this.inputText = msg.displayContent !== '' ? msg.displayContent : msg.content;
    this.showToast('已填入输入框');
  }

  build() {
    Stack() {
      // 三栏框架(对齐 dsh AppFrame): 左侧栏 | 会话列 | 右详情列; 窄屏时只有会话列
      Row() {
        if (this.isWide) {
          DswSidebar({
            agents: this.vm.agents,
            conversations: this.convListItems,
            currentAgentId: this.vm.currentAgent !== null ? this.vm.currentAgent.id : '',
            currentConversationId: this.vm.currentConversationId,
            collapsed: this.sidebarCollapsed,
            onToggleCollapse: () => {
              this.sidebarCollapsed = !this.sidebarCollapsed;
            },
            onSelectAgent: (id: string) => {
              this.vm.selectAgent(id).then(() => {
                this.refreshTick++;
                this.scrollToBottomDelayed();
              });
            },
            onSelectConversation: (id: string) => {
              this.vm.openConversation(id).then(() => {
                this.refreshTick++;
                this.scrollToBottomDelayed();
              });
            },
            onDeleteConversation: (id: string) => {
              this.vm.deleteConversation(id).then(() => {
                this.refreshTick++;
                this.scrollToBottomDelayed();
              });
            },
            onNewConversation: () => {
              this.vm.startNewConversation().then(() => {
                this.refreshTick++;
                this.scrollToBottomDelayed();
              });
            },
            onOpenWorkspaceManager: () => {
              this.openWorkspaceManager();
            },
            onSettings: () => {
              this.openSettings();
            },
            onUsage: () => {
              this.openUsage();
            },
            onPlayGuide: () => {
              this.playGuideOpen = true;
            },
            onOpenDetails: () => {
              this.detailsOpen = !this.detailsOpen;
              if (this.detailsOpen) {
                this.vm.refreshWorkspace().then(() => {
                  this.refreshTick++;
                });
              }
            }
          })
            .width(this.sidebarCollapsed ? 56 : 240)
            .height('100%')
            .border({ width: { right: 1 }, color: { right: $r('app.color.divider') } })
        }

      // 主聊天布局
      Column() {
        // 顶部 Header
        this.buildHeader()

        // 消息区
        if (this.vm.currentMessages.length === 0) {
          // 空状态始终渲染以测量 hero 图标终点；启动期间被启动层遮挡，不会露出
          this.buildEmptyState();
        } else {
          this.buildMessageList();
        }

        // 输入区(工具开关行 + 文件预览 + 输入行, 由 ChatPage 直接组合避免 @Prop 深拷)
        if (this.inputAreaVisible) {
          Column() {
            // 工具开关行: 输入容器上方的独立悬浮胶囊, 彼此留出间距(不再像一整条工具栏)
            Row({ space: 8 }) {
              this.buildModelSelector()
              if (this.vm.agentLoopMode) {
                // Agent Loop 模式(工作/交互): 联网搜索摆在原深度思考的位置; 深度思考默认开启不再显示开关
                ToggleSwitch({
                  isOn: this.vm.webSearchEnabled,
                  label: '联网搜索',
                  toggleEnabled: true,
                  onChange: (v: boolean) => {
                    this.vm.setWebSearchEnabled(v);
                    this.refreshTick++;
                  }
                })
                ToggleSwitch({
                  isOn: true,
                  label: this.vm.loopToolLabel,
                  // 点击不再直接退出该模式, 而是在胶囊上方弹出面板(退出入口在面板里)
                  onChange: (_v: boolean) => {
                    this.workspacePopupOpen = !this.workspacePopupOpen;
                    if (this.workspacePopupOpen) {
                      this.vm.refreshWorkspace().then(() => {
                        this.refreshTick++;
                      });
                    }
                  }
                })
                  .bindPopup(this.workspacePopupOpen, {
                    builder: this.buildWorkspacePopup,
                    placement: Placement.Top,
                    // 透明遮罩: 点击面板外任意区域即收起, 且不压暗页面
                    mask: { color: Color.Transparent },
                    showInSubWindow: false,
                    onStateChange: (e: PopupStateChangeParam) => {
                      if (this.workspacePopupOpen !== e.isVisible) {
                        this.workspacePopupOpen = e.isVisible;
                      }
                    }
                  })
              } else {
                ToggleSwitch({
                  isOn: this.vm.thinkingEnabled,
                  label: '深度思考',
                  onChange: (v: boolean) => {
                    this.vm.setThinkingEnabled(v);
                    this.refreshTick++;
                  }
                })
                ToggleSwitch({
                  isOn: this.vm.webSearchEnabled,
                  label: '联网搜索',
                  toggleEnabled: true,
                  onChange: (v: boolean) => {
                    this.vm.setWebSearchEnabled(v);
                    this.refreshTick++;
                  }
                })
              }
            }
            .width('100%')
            // 上方一排小胶囊刻意比大输入容器再往右缩一点: 小按钮与大容器左边缘完全对齐会显得生硬,
            // 留出 6vp 视觉错位后两者更像"悬浮在不同层", 右侧仍延伸到容器右边
            .padding({ left: 18, right: 12, top: 8, bottom: 6 })
            // 文件预览条
            if (this.vm.pendingFiles.length > 0) {
              this.buildFilePreview();
            }
            // 输入行 + 按钮
            MessageInputView({
              inputText: $inputText,
              // streamingHere: 只有"当前会话自己在跑"时才显示插话/停止按钮。
              // 切到别的会话时那边应当是一个普通发送框(点了会提示另一个会话在跑, 不会串台)。
              isStreaming: this.vm.streamingHere,
              isParsing: this.vm.isParsing,
              isListening: this.isListening,
              allowSteer: this.vm.agentLoopMode && !this.compactCommandRunning,
              allowSlashCommands: this.vm.agentLoopMode && !this.vm.isParsing &&
                !this.isListening && !this.compactCommandRunning,
              getMentionPaths: (): string[] => this.mentionCandidatePaths(),
              // 聊天模式的输入框也要保持一行: 占位文案不带省略号, 避免被挤成两行
              placeholder: this.vm.agentLoopMode ? this.vm.loopInputPlaceholder : '输入消息',
              onSend: (text: string): Promise<boolean> => {
                return this.handleSend(text);
              },
              onStop: () => {
                this.handleStop();
              },
              onFileUpload: () => {
                this.handleFileUpload();
              },
              onVoiceInput: () => {
                this.handleVoiceInput();
              },
              onCameraCapture: () => {
                this.handleCameraCapture();
              }
            })
          }
          .width('100%')
          // 输入区不再铺一层 surface 色块: 底部与页面同底色, 悬浮感交给
          // 输入容器和上方胶囊各自的圆角/描边/阴影来表达
          // 从屏幕底部外滑入
          .transition(TransitionEffect.translate({ y: '100%' })
            .combine(TransitionEffect.OPACITY)
            .animation({ duration: 360, curve: Curve.EaseOut }))
          // 底部安全区不再用 surface 色延伸, 直接保持页面底色
          .expandSafeArea([SafeAreaType.SYSTEM], [SafeAreaEdge.BOTTOM])
        } else {
          // 输入区出现前先用等高的占位保住消息区布局，
          // 避免空状态头像在 geometryTransition 过程中因布局变化而闪烁。
          // 高度 = 胶囊行(30 + 8 + 6) + 输入容器(92 + 上 2 下 10), 与下面实际输入区一致。
          Column()
            .width('100%')
            .height(148)
            .backgroundColor(Color.Transparent)
        }
      }
      .layoutWeight(1)
      .height('100%')
      .backgroundColor($r('app.color.background'))

      // 右详情列(宽屏 + 开关开启): 内联渲染, 不经过任何子组件/@ObjectLink/@Prop 观察链路,
      // 随页面每秒重建逐秒刷新(机制与消息时间线/文件预览条相同), 见 buildDetailsPanel
      if (this.isWide && this.detailsOpen) {
        this.buildDetailsPanel()
      }
      }

      // 单一 hero 图标：启动时在屏幕中心，随后移动到空状态中心，全程清晰无交叉淡化。
      // 保持常驻渲染，但层级低于抽屉/设置浮层，让浮层自然遮盖它，避免主动消失感。
      if (this.heroVisible && (this.launchVisible || this.vm.currentMessages.length === 0)) {
        this.buildHeroIcon()
      }

      if (this.readerVisible) {
        this.buildReaderControl()
      }

      // 抽屉 - 从左侧滑入/滑出；全屏 scrim 固定覆盖，滑动过程中右侧始终有阴影
      if (this.drawerOpen) {
        Column()
          .width('100%')
          .height('100%')
          .backgroundColor($r('app.color.modal_backdrop'))
          .onClick(() => {
            this.drawerOpen = false;
          })
          .transition(
            TransitionEffect.opacity(0).animation({ duration: 200, curve: Curve.EaseOut })
          )
        AgentDrawerView({
          agents: this.vm.agents,
          conversations: this.convListItems,
          currentAgentId: this.vm.currentAgent !== null ? this.vm.currentAgent.id : '',
          currentConversationId: this.vm.currentConversationId,
          onSelectAgent: (id: string) => {
            this.vm.selectAgent(id).then(() => {
              this.drawerOpen = false;
              this.refreshTick++;
              this.scrollToBottomDelayed();
            });
          },
          onSelectConversation: (id: string) => {
            this.vm.openConversation(id).then(() => {
              this.drawerOpen = false;
              this.refreshTick++;
              this.scrollToBottomDelayed();
            });
          },
          onDeleteConversation: (id: string) => {
            this.vm.deleteConversation(id).then(() => {
              this.refreshTick++;
              this.scrollToBottomDelayed();
            });
          },
          onNewConversation: () => {
            this.vm.startNewConversation().then(() => {
              this.drawerOpen = false;
              this.refreshTick++;
              this.scrollToBottomDelayed();
            });
          },
          onOpenWorkspaceManager: () => {
            this.drawerOpen = false;
            this.openWorkspaceManager();
          },
          onPlayGuide: () => {
            this.playGuideOpen = true;
          },
          onClose: () => {
            this.drawerOpen = false;
          }
        })
          .transition(
            TransitionEffect.asymmetric(
              TransitionEffect.translate({ x: '-100%' }).animation({ duration: 300, curve: Curve.FastOutSlowIn }),
              TransitionEffect.translate({ x: '-100%' }).animation({ duration: 250, curve: Curve.FastOutSlowIn })
            )
          )
        // 右侧透明点击层：视觉阴影由全屏 scrim 提供，这里只保证点击右侧空白能关闭
        Column()
          .width('18%')
          .height('100%')
          .position({ x: '82%', y: 0 })
          .backgroundColor(Color.Transparent)
          .onClick(() => {
            this.drawerOpen = false;
          })
          .transition(
            TransitionEffect.opacity(0).animation({ duration: 200, curve: Curve.EaseOut })
          )
      }

      // 玩转应用
      PlayGuidePanel({
        visible: this.playGuideOpen,
        isWide: this.isWide,
        onClose: () => {
          this.playGuideOpen = false;
        }
      })

      // 灯箱
      ImageLightbox({
        visible: this.lightboxVisible,
        imageUrl: this.lightboxUrl,
        onClose: () => {
          this.lightboxVisible = false;
          this.lightboxUrl = '';
        }
      })

      // Toast
      if (this.toastVisible) {
        Stack() {
          ToastView({ message: this.toastMessage })
        }
        .width('100%')
        .height('100%')
        .alignContent(Alignment.Top)
        .padding({ top: 76 })
        .hitTestBehavior(HitTestMode.None)
      }

      // 开屏飞入动效
      if (this.launchVisible) {
        FlyInLaunchView({
          showCenter: false,
          onFinish: () => {
            this.startHeroTransition();
          }
        })
      }

    }
    .width('100%')
    .height('100%')
    .backgroundColor($r('app.color.background'))
    .onAreaChange((_old: Area, newArea: Area) => {
      const wValue = newArea.width;
      const hValue = newArea.height;
      this.rootW = wValue === undefined ? this.rootW :
        (typeof wValue === 'string' ? parseFloat(wValue) : (typeof wValue === 'number' ? wValue : this.rootW));
      this.rootH = hValue === undefined ? this.rootH :
        (typeof hValue === 'string' ? parseFloat(hValue) : (typeof hValue === 'number' ? hValue : this.rootH));
      // 根 Stack 的窗口偏移(状态栏等), 供英雄图标全局坐标换算
      const gx = newArea.globalPosition.x;
      const gy = newArea.globalPosition.y;
      this.rootOffsetX = gx === undefined ? this.rootOffsetX :
        (typeof gx === 'string' ? parseFloat(gx) : (typeof gx === 'number' ? gx : this.rootOffsetX));
      this.rootOffsetY = gy === undefined ? this.rootOffsetY :
        (typeof gy === 'string' ? parseFloat(gy) : (typeof gy === 'number' ? gy : this.rootOffsetY));
      // 桌面宽屏阈值: 2in1/平板分屏窗口 ≥700vp 启用三栏布局
      this.isWide = this.rootW >= 700;
      // 首次进入宽屏时自动展开右侧工作区详情面板
      if (this.isWide && !this.detailsAutoOpened) {
        this.detailsAutoOpened = true;
        this.detailsOpen = true;
        this.vm.refreshWorkspace().then(() => {
          this.refreshTick++;
        });
      }
      // 启动动画期间窗口变化才重置"起点"; 动画已结束后窗口变化只重算落点,
      // 否则最大化/还原会把已落位的图标拽回屏幕中心(启动起点)
      if (this.launchVisible) {
        this.updateHeroStart();
      } else {
        this.recomputeHeroTarget();
      }
    })
  }

  @Builder
  buildReaderControl() {
    Column({ space: 4 }) {
      Row({ space: 6 }) {
        SymbolGlyph($r('sys.symbol.waveform'))
          .fontSize(16)
          .fontColor([$r('app.color.brand')])
        Text(this.readerPhase)
          .fontSize(12)
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .fontColor($r('app.color.text_primary'))
        .layoutWeight(1)
        // 朗读的是 AI 生成文本; 仅当「AI生成标识」打开时控制条上才显示显式提示。
        if (this.aigcMarkEnabled) {
          AigcBadge()
        }
        Button() {
          Text('×')
            .fontSize(16)
            .fontColor($r('app.color.text_secondary'))
        }
        .width(32)
        .height(32)
        .padding(0)
        .borderRadius(16)
        .backgroundColor($r('app.color.raised_surface'))
        .shadow({ radius: 10, color: '#12000000', offsetX: 0, offsetY: 2 })
        .onClick(() => {
          this.vm.stopReading();
        })
      }
      .gesture(
        PanGesture({ fingers: 1, direction: PanDirection.All, distance: 4 })
          .onActionStart((_event: GestureEvent): void => {
            this.readerDragStartX = this.readerOffsetX;
            this.readerDragStartY = this.readerOffsetY;
          })
          .onActionUpdate((event: GestureEvent): void => {
            this.readerOffsetX = Math.max(-34,
              Math.min(34, this.readerDragStartX + event.offsetX));
            this.readerOffsetY = Math.max(-55,
              Math.min(620, this.readerDragStartY + event.offsetY));
          })
      )

      Row({ space: 6 }) {
        Slider({
          value: this.readerProgress * 100,
          min: 0,
          max: 100,
          step: 1,
          style: SliderStyle.OutSet
        })
          .layoutWeight(1)
          .trackThickness(3)
          .selectedColor($r('app.color.brand'))
          .blockColor($r('app.color.brand'))
          .onChange((value: number, mode: SliderChangeMode): void => {
            this.readerProgress = value / 100;
            if (mode === SliderChangeMode.End) {
              TextReaderService.seek(this.readerProgress);
            }
          })
        Text(Math.round(this.readerProgress * 100).toString() + '%')
          .fontSize(10)
          .fontColor($r('app.color.text_secondary'))
          .width(30)
      }
      .height(20)

      Row({ space: 8 }) {
        Button(this.readerPaused ? '▶' : 'Ⅱ')
          .fontSize(11)
          .fontColor($r('app.color.text_primary'))
          .height(32)
          .width(36)
          .padding(0)
          .borderRadius(16)
          .backgroundColor($r('app.color.raised_surface'))
          .shadow({ radius: 10, color: '#12000000', offsetX: 0, offsetY: 2 })
          .onClick((): void => {
            if (this.readerPaused) {
              TextReaderService.resume();
            } else {
              TextReaderService.pause();
            }
          })

        Button(this.getReaderSpeedLabel())
          .fontSize(11)
          .fontColor($r('app.color.text_primary'))
          .height(32)
          .width(48)
          .padding(0)
          .borderRadius(16)
          .backgroundColor($r('app.color.raised_surface'))
          .shadow({ radius: 10, color: '#12000000', offsetX: 0, offsetY: 2 })
          .onClick((): void => {
            let nextSpeed: number = this.readerSpeed >= 1.75 ? 0.75 : this.readerSpeed + 0.25;
            TextReaderService.setSpeed(nextSpeed);
          })

        Button(this.getReaderVoiceLabel())
          .fontSize(11)
          .fontColor($r('app.color.text_primary'))
          .width(128)
          .height(32)
          .padding({ left: 10, right: 10 })
          .borderRadius(16)
          .backgroundColor($r('app.color.raised_surface'))
          .shadow({ radius: 10, color: '#12000000', offsetX: 0, offsetY: 2 })
          .bindMenu(this.buildReaderVoiceMenu(), { placement: Placement.Bottom })
      }
      .width('100%')
    }
    .width('82%')
    .padding({ left: 14, right: 12, top: 12, bottom: 12 })
    .backgroundColor($r('app.color.surface'))
    .borderRadius(24)
    .shadow({ radius: 18, color: '#1F000000', offsetX: 0, offsetY: 6 })
    .position({ x: '9%', y: 72 })
    .translate({ x: this.readerOffsetX, y: this.readerOffsetY })
    .zIndex(20)
  }

  private getReaderVoiceOptions(): SelectOption[] {
    let options: SelectOption[] = [];
    for (let index: number = 0; index < this.readerVoices.length; index++) {
      options.push({ value: this.readerVoices[index].label });
    }
    if (options.length === 0) {
      options.push({ value: '正在查询音色…' });
    }
    return options;
  }

  @Builder
  private buildReaderVoiceMenu() {
    Column() {
      ForEach(this.readerVoices, (voice: ReaderVoiceOption, index: number) => {
        MenuItem({ content: voice.label })
          .selected(index === this.readerVoiceIndex)
          .onChange((): void => {
            TextReaderService.selectVoice(index).catch((error: Error): void => {
              this.readerPhase = '切换音色失败：' + error.message;
            });
          })
      }, (voice: ReaderVoiceOption) =>
        voice.language + voice.person.toString() + voice.style)
    }
  }

  private getReaderVoiceLabel(): string {
    if (this.readerVoiceIndex >= 0 && this.readerVoiceIndex < this.readerVoices.length) {
      return this.readerVoices[this.readerVoiceIndex].label;
    }
    return '正在查询音色…';
  }

  private getReaderSpeedLabel(): string {
    return this.readerSpeed.toFixed(1) + '×';
  }

  // 文件预览条(由 ChatPage 直接渲染, 避免子组件 @Prop 深拷不更新)
  @Builder
  buildFilePreview() {
    Column() {
      Scroll() {
        Row() {
          ForEach(this.previewItems, (item: PreviewData) => {
            this.buildPreviewItem(item)
          }, (item: PreviewData) => item.renderKey)
        }
        .padding({ left: 12, right: 12 })
      }
      .width('100%')
      .scrollable(ScrollDirection.Horizontal)
      .scrollBar(BarState.Off)
    }
    .width('100%')
    .padding({ top: 4, bottom: 2 })
  }

  @Builder
  buildPreviewItem(item: PreviewData) {
    Row() {
      if (item.type.startsWith('image/') && item.thumbnail !== '') {
        Image(item.thumbnail)
          .width(42)
          .height(42)
          .borderRadius(12)
          .objectFit(ImageFit.Cover)
          .backgroundColor(Color.White)
      } else {
        Text('FILE')
          .fontSize(10)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.brand'))
          .width(40)
          .height(38)
          .textAlign(TextAlign.Center)
          .backgroundColor($r('app.color.surface'))
          .borderRadius(12)
      }
      Column() {
        Text(item.name)
          .fontSize(12)
          .fontColor($r('app.color.text_primary'))
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .width('100%')
        if (item.status === 'parsing') {
          Text('解析中...')
            .fontSize(11)
            .fontColor($r('app.color.text_secondary'))
            .margin({ top: 2 })
        } else if (item.status === 'error') {
          Text('解析失败')
            .fontSize(11)
            .fontColor($r('app.color.danger'))
            .margin({ top: 2 })
        } else {
          Text('已就绪')
            .fontSize(11)
            .fontColor($r('app.color.success'))
            .margin({ top: 2 })
        }
      }
      .layoutWeight(1)
      .margin({ left: 8 })
      .alignItems(HorizontalAlign.Start)
      if (item.status !== 'parsing') {
        Text('✕')
          .fontSize(14)
          .fontColor($r('app.color.text_secondary'))
          .padding({ left: 6, right: 2, top: 2, bottom: 2 })
          .onClick(() => {
            this.vm.removePendingFile(item.fileId);
            // rebuildPreviewItems 已由 VM 的 onStateChange 自动调用
          })
      }
    }
    .padding({ left: 12, right: 10, top: 8, bottom: 8 })
    .backgroundColor($r('app.color.raised_surface'))
    .shadow({ radius: 10, color: '#12000000', offsetX: 0, offsetY: 2 })
    .borderRadius(18)
    .margin({ right: 10 })
    .constraintSize({ maxWidth: 250 })
  }

  @Builder
  buildHeader() {
    Row() {
      // 菜单(窄屏抽屉入口; 宽屏由常驻侧栏接管, 不渲染)
      if (!this.isWide) {
        Button() {
          Text('☰')
            .fontSize(22)
            .fontColor($r('app.color.text_secondary'))
        }
        .width(44)
        .height(44)
        .borderRadius(22)
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          this.drawerOpen = true;
        })

        // 与右侧两个按钮保持等宽，让标题仍处于屏幕正中。
        Blank()
          .width(44)
      }

      // 标题 (智能体名, 居中显示)
      Column({ space: 2 }) {
        if (this.vm.currentAgent !== null) {
          Text(this.vm.currentAgent.name)
            .fontSize(17)
            .fontWeight(FontWeight.Bold)
            .fontColor($r('app.color.text_primary'))
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .constraintSize({ maxWidth: this.isWide ? 200 : 180 })
        }
      }
      .layoutWeight(1)
      .justifyContent(FlexAlign.Center)
      .alignItems(HorizontalAlign.Center)

      // 自动朗读
      Button() {
        if (this.vm.autoReadEnabled) {
          SymbolGlyph($r('sys.symbol.speaker_wave_3'))
            .fontSize(21)
            .fontColor([$r('app.color.brand')])
        } else {
          SymbolGlyph($r('sys.symbol.speaker_wave_3_slash'))
            .fontSize(21)
            .fontColor([$r('app.color.text_secondary')])
        }
      }
      .width(44)
      .height(44)
      .borderRadius(22)
      .backgroundColor(this.vm.autoReadEnabled ? $r('app.color.brand_light') : Color.Transparent)
      .margin({ right: 3 })
      .onClick(() => {
        let enabled: boolean = !this.vm.autoReadEnabled;
        this.vm.setAutoReadEnabled(enabled);
        this.showToast(enabled ? '已开启自动朗读' : '已关闭自动朗读');
        this.refreshTick++;
      })

      // 设置
      Button() {
        SymbolGlyph($r('sys.symbol.dot_grid_2x2'))
          .fontSize(20)
          .fontColor([$r('app.color.text_secondary')])
      }
      .width(44)
      .height(44)
      .borderRadius(22)
      .backgroundColor(Color.Transparent)
      .onClick(() => {
        this.openSettings();
      })
    }
    .width('100%')
    .height(64)
    .padding({ left: 8, right: 8 })
    .backgroundColor($r('app.color.surface'))
    .shadow({ radius: 18, color: '#0D000000', offsetX: 0, offsetY: 2 })
    .alignItems(VerticalAlign.Center)
  }

  @Builder
  buildHeroIcon() {
    Column() {
      Image($r('app.media.cat_avatar'))
        .width('100%')
        .height('100%')
        .objectFit(ImageFit.Cover)
    }
    .width(this.heroSize)
    .height(this.heroSize)
    .borderRadius(this.heroSize / 2)
    .backgroundColor($r('app.color.brand_light'))
    .shadow({ radius: 24, color: '#1A000000', offsetX: 0, offsetY: 8 })
    .clip(true)
    .position({ x: this.heroX, y: this.heroY })
    .hitTestBehavior(HitTestMode.None)
    .zIndex(this.launchVisible ? 101 : 0)
  }

  // 模式切换胶囊: 交互模式 ⇄ 工作模式 一键换挡(对齐豆包首页的「对话 / 工作」大按钮)。
  //
  // 两个 Tab 刻意**不抽成带参 Builder**: ArkUI 的 @Builder 传值参数不会自己刷新 UI, 只能靠
  // 父组件重渲染重跑; 而这里"谁被选中"完全由 vm 的 mode 决定, 内联写死最不容易踩坑
  // (本项目在 ArkUI 刷新机制上已经栽过几次, 见 README「ArkUI 刷新机制」)。
  //
  // 选中态 = pendingModeTab 非空时以"手点的那一档"为准(换挡途中), 否则以 vm 的真实模式为准;
  // **不加 .animation**: 之前给背景加了 180ms 过渡, 深色滑块在"被点走"的那一档上会淡出一小会儿
  // —— 用户看到的就是"我点的明明是工作模式, 交互模式却先亮了个深色"。现在深色是瞬移的。
  @Builder
  buildModeSwitch() {
    Row() {
      // 交互模式(左): 选中段是白底滑块 + 轻阴影, 未选中段透明
      Text('交互模式')
        .fontSize(15)
        .fontWeight(this.modeTabActive(Constants.INTERACTIVE_AGENT_ID) ? FontWeight.Medium : FontWeight.Normal)
        .fontColor(this.modeTabActive(Constants.INTERACTIVE_AGENT_ID) ?
          $r('app.color.text_primary') : $r('app.color.text_secondary'))
        .textAlign(TextAlign.Center)
        .height(38)
        .padding({ left: 20, right: 20 })
        .borderRadius(19)
        .backgroundColor(this.modeTabActive(Constants.INTERACTIVE_AGENT_ID) ?
          $r('app.color.surface') : Color.Transparent)
        // 深色模式下 surface(#232324) 与轨道 surface_secondary(#2C2C2E) 只差 9 级灰, 加一圈
        // border 才看得出"这一格是选中的"; 浅色模式它就是白底滑块上一道几乎看不见的描边
        .border({
          width: 1,
          color: this.modeTabActive(Constants.INTERACTIVE_AGENT_ID) ?
            $r('app.color.border') : Color.Transparent
        })
        .shadow(this.modeTabActive(Constants.INTERACTIVE_AGENT_ID)
          ? { radius: 8, color: '#14000000', offsetX: 0, offsetY: 2 }
          : { radius: 0, color: '#00000000', offsetX: 0, offsetY: 0 })
        .onClick(() => {
          this.switchLoopMode(Constants.INTERACTIVE_AGENT_ID);
        })

      // 工作模式(右)
      Text('工作模式')
        .fontSize(15)
        .fontWeight(this.modeTabActive(Constants.WORK_AGENT_ID) ? FontWeight.Medium : FontWeight.Normal)
        .fontColor(this.modeTabActive(Constants.WORK_AGENT_ID) ?
          $r('app.color.text_primary') : $r('app.color.text_secondary'))
        .textAlign(TextAlign.Center)
        .height(38)
        .padding({ left: 20, right: 20 })
        .borderRadius(19)
        .backgroundColor(this.modeTabActive(Constants.WORK_AGENT_ID) ?
          $r('app.color.surface') : Color.Transparent)
        .border({
          width: 1,
          color: this.modeTabActive(Constants.WORK_AGENT_ID) ? $r('app.color.border') : Color.Transparent
        })
        .shadow(this.modeTabActive(Constants.WORK_AGENT_ID)
          ? { radius: 8, color: '#14000000', offsetX: 0, offsetY: 2 }
          : { radius: 0, color: '#00000000', offsetX: 0, offsetY: 0 })
        .onClick(() => {
          this.switchLoopMode(Constants.WORK_AGENT_ID);
        })
    }
    .padding(3)
    .borderRadius(22)
    .backgroundColor($r('app.color.surface_secondary'))
    // 与上方的 hero 图标拉开距离: 图标占位本身还有 12vp 下边距, 这里再给 22vp —— 原来只有 12vp
    // 时胶囊贴着图标, 视觉上像图标的一部分; 拉开后它才像一颗独立的"换挡"控件。
    .margin({ top: 22, bottom: 18 })
  }

  // 空态说明文案。Agent Loop 模式(交互/工作)的说明是"两句话"结构, 这里在**第一个句号后强制换行**,
  // 让两句各占一行 —— 自动换行会按屏幕宽度断在句子中间, 出来是"满行 + 第二行只剩半句"。
  // 聊天智能体的 description 是长段介绍, 不强行断行(它们本来就要占三四行), 交给自动换行。
  private emptyDescriptionText(): string {
    if (this.vm.agentLoopMode) {
      return this.vm.loopEmptyDescription.replace('。', '。\n');
    }
    return this.vm.currentAgent !== null ? this.vm.currentAgent.description : '选择一个智能体开始对话';
  }

  // 空态胶囊换挡: 先**同步**把深色落到手点的那一档, 再走 VM 的 setInteractiveMode / setWorkMode。
  // 换挡落在目标模式的"新建对话"上(VM 内部走 selectAgentForNewConversation), 不会进入该模式的历史会话;
  // 目标模式已有空对话时直接复用, 来回换挡不会重复建会话。
  //
  // 为什么需要本地 pending: 换挡要经过 selectAgentForNewConversation → (异步写盘之后)切/建会话, 而胶囊的选中态原本
  // 完全派生自 vm.interactiveMode / vm.workMode(即当前会话的 mode)。会话 mode 变过来之前那两个值
  // 还是旧的 —— 深色滑块会先留在"被点走"的那一档上, 用户看到的就是"我点工作模式, 交互模式却先亮了
  // 一个深色"。这里在点击时同步记下目标档, 让深色立刻到位; 切换完成后清空, 交回 vm 派生 —— 最后
  // 高亮的仍然是 VM 的真实状态(切换万一被拒也不会留下错误的高亮)。
  private switchLoopMode(agentId: string): void {
    if (this.pendingModeTab !== '') {
      // 上一次换挡还没落地: 忽略连点, 避免两次 selectAgent 交叉
      return;
    }
    if (this.modeTabActive(agentId)) {
      // 点的是当前已经在的那一档: 什么都不做。尤其不能重走一次换挡 ——
      // 多余的状态写入/空对话探测没有意义, 也会让胶囊闪一下。
      return;
    }
    if (this.vm.isStreaming || this.vm.isParsing) {
      this.showToast('请等待当前任务完成后再切换模式');
      return;
    }
    this.pendingModeTab = agentId;
    let switching: Promise<void> = agentId === Constants.INTERACTIVE_AGENT_ID
      ? this.vm.setInteractiveMode(true)
      : this.vm.setWorkMode(true);
    switching.then(() => {
      this.pendingModeTab = '';
      this.refreshTick++;
      this.scrollToBottomDelayed();
    });
  }

  // 胶囊某一档是否高亮: 换挡途中(pending 非空)以手点的那一档为准, 否则以 vm 的真实模式为准。
  // 这是 build() 期间读取的派生方法 —— 只读 @State / @Observed, 无副作用; 两处状态任一变化
  // (pendingModeTab 是 @State, vm 的模式变化走 refreshTick++) 都会让 ChatPage 重跑 build 重新求值。
  private modeTabActive(agentId: string): boolean {
    if (this.pendingModeTab !== '') {
      return this.pendingModeTab === agentId;
    }
    return agentId === Constants.INTERACTIVE_AGENT_ID ? this.vm.interactiveMode : this.vm.workMode;
  }

  @Builder
  buildEmptyState() {
    Column() {
      Blank()
      // 图标由 ChatPage 根部的 heroIcon 单节点负责，这里只留等高空位，避免重复渲染
      Column()
        .width(96)
        .height(96)
        .margin({ bottom: 12 })
        .id('emptyStateIconAnchor')
        .onAreaChange((_old: Area, newArea: Area) => {
          // 用窗口全局坐标定位英雄图标落点: 三栏布局下相对坐标会漏加侧栏宽度导致图标偏左
          const px = newArea.globalPosition.x;
          const py = newArea.globalPosition.y;
          this.anchorGlobalX = px === undefined ? this.anchorGlobalX :
            (typeof px === 'string' ? parseFloat(px) : (typeof px === 'number' ? px : this.anchorGlobalX));
          this.anchorGlobalY = py === undefined ? this.anchorGlobalY :
            (typeof py === 'string' ? parseFloat(py) : (typeof py === 'number' ? py : this.anchorGlobalY));
          this.recomputeHeroTarget();
        })
      // 大标题的位置: Agent Loop 模式下换成「交互模式 ⇄ 工作模式」切换胶囊(对齐豆包「对话/工作」大按钮)。
      // 它本身就是"当前在哪个模式"的标题 —— 比一行死文字多一个动作, 也是启动默认落在交互模式后的换挡入口。
      // 聊天智能体(轻简/效率/专家…)仍显示自己的名字, 它们不属于这两个模式。
      if (this.vm.agentLoopMode) {
        this.buildModeSwitch()
      } else {
        Text(this.vm.currentAgent !== null ? this.vm.currentAgent.name : 'Guncat Work')
          .fontSize(22)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.text_primary'))
          .margin({ bottom: 12 })
      }
      Text(this.emptyDescriptionText())
        .fontSize(14)
        .fontColor($r('app.color.text_secondary'))
        .textAlign(TextAlign.Center)
        .lineHeight(22)
        // 左右留白 36: 断行已由「按第一个句号换行」决定(见 emptyDescriptionText()), 这里只需保证
        // 最长的那句(20 字 ≈ 273vp)不被迫二次折行 —— 360vp 级屏幕下 36 留下约 300vp, 刚好够。
        // 早先为了凑匀两行曾收到 52, 那是在自动断行下凑数, 有了强制断行就不需要了。
        .padding({ left: 36, right: 36 })
      Blank()
    }
    .layoutWeight(1)
    .width('100%')
    .justifyContent(FlexAlign.Center)
    .onAreaChange((_old: Area, newArea: Area) => {
      // 同样记录窗口全局坐标(仅作 hero 初始落点兜底, 锚点自身已上报全局坐标)
      const bx = newArea.globalPosition.x;
      const by = newArea.globalPosition.y;
      this.emptyStateBaseX = bx === undefined ? 0 :
        (typeof bx === 'string' ? parseFloat(bx) : (typeof bx === 'number' ? bx : 0));
      this.emptyStateBaseY = by === undefined ? 0 :
        (typeof by === 'string' ? parseFloat(by) : (typeof by === 'number' ? by : 0));
    })
  }

  private visibleMessageStart(): number {
    const total: number = this.vm.currentMessages.length;
    // 切会话后的第一次构建可能早于 runUiRefresh 重置窗口; 这时先按默认步长算,
    // 避免拿着上一个会话展开的 3000 条窗口去渲染新会话。
    const window: number = this.vm.currentConversationId !== this.lastWindowConvId ?
      ChatPage.MESSAGE_WINDOW_STEP : this.messageWindowSize;
    return Math.max(0, total - window);
  }

  private visibleMessages(): Message[] {
    const msgs: Message[] = this.vm.currentMessages;
    const start: number = this.visibleMessageStart();
    return start === 0 ? msgs : msgs.slice(start);
  }

  private loadEarlierMessages(): void {
    this.messageWindowSize += ChatPage.MESSAGE_WINDOW_STEP;
  }

  // 列表顶部的"加载更早消息"入口(仅在窗口截断了历史时出现)
  @Builder
  buildEarlierMessagesHint() {
    Row({ space: 6 }) {
      SymbolGlyph($r('sys.symbol.chevron_up'))
        .fontSize(12)
        .fontColor([$r('app.color.text_tertiary')])
      Text('加载更早的消息')
        .fontSize(12)
        .fontColor($r('app.color.text_tertiary'))
    }
    .padding({ top: 4, bottom: 8 })
    .onClick(() => {
      this.loadEarlierMessages();
    })
  }

  @Builder
  buildMessageList() {
    Stack({ alignContent: Alignment.Bottom }) {
      Scroll(this.messageScroller) {
        Column() {
        if (this.visibleMessageStart() > 0) {
          this.buildEarlierMessagesHint()
        }
        if (this.vm.agentLoopMode) {
          this.buildWorkTimeline()
        } else {
          ForEach(this.visibleMessages(), (msg: Message) => {
            ChatBubbleView({
              message: msg,
              isStreaming: this.vm.isStreaming &&
                msg === this.vm.currentMessages[this.vm.currentMessages.length - 1] &&
                msg.role === 'assistant',
              isWork: this.vm.agentLoopMode,
              isLastAssistant: this.vm.currentMessages.length > 0 &&
                msg === this.vm.currentMessages[this.vm.currentMessages.length - 1] &&
                msg.role === 'assistant',
              onCopyPlain: (id: string) => {
                this.vm.copyMessagePlain(id);
                this.showToast('已复制');
              },
              onCopyMarkdown: (id: string) => {
                this.vm.copyMessageMarkdown(id);
                this.showToast('已复制 Markdown');
              },
              onRegenerate: (id: string) => {
                this.vm.regenerateMessage(id);
                this.refreshTick++;
              },
              onRead: (id: string) => {
                this.vm.readMessage(id);
              },
              onExportWord: (id: string) => {
                this.handleExportWord(id);
              },
              onImageTap: (url: string) => {
                this.lightboxUrl = url;
                this.lightboxVisible = true;
              },
              onEditToInput: (id: string) => {
                let msg: Message | null = this.findMessage(id);
                if (msg !== null) {
                  this.fillInputFromMessage(msg);
                }
              },
              // 聊天模式兜底: 消息体若含界面程序同样可交互(同样只在 action 时刷新)
              uiLocked: this.vm.isStreaming,
              onUiInteract: (messageId: string, ev: GuncatUiEvent): void => {
                this.vm.sendUiInteraction(messageId, ev);
                if (ev.kind === 'action') {
                  this.refreshTick++;
                }
              }
            })
          }, (msg: Message) => msg.id)
        }

        // ask_user_question 问题卡片(工具挂起等待作答时渲染在时间线末尾)
        if (this.vm.pendingAsk !== null) {
          AskUserCard({
            ask: this.vm.pendingAsk,
            onAnswer: (askId: string, selections: string[], note: string) => {
              this.vm.answerAsk(askId, selections, note);
            },
            onCancel: (askId: string) => {
              this.vm.cancelAsk(askId);
            }
          })
            .margin({ top: 4 })
        }

        Blank().height(8)
        }
        .width('100%')
        .padding({ top: 16, bottom: 16, left: 12, right: 12 })
      }
      .width('100%')
      .height('100%')
      .edgeEffect(EdgeEffect.Spring)
      .scrollBar(BarState.Off)
      // 单击消息区(含气泡内点击冒泡至此): 广播复位信号, 让发生过拖选的回答取消文本选区
      .onClick(() => {
        AppStorage.setOrCreate('richSelectionResetTick',
          ((AppStorage.get<number>('richSelectionResetTick') ?? 0) + 1));
      })
      // 只有用户主动滚动才改变跟随状态。程序化 scrollTo 的 scrollState 是 Idle,
      // 不会被误判成“用户上翻”; Fling 惯性期间仍算用户滚动, 因此不会中途恢复跟随。
      .onDidScroll((_x: number, _y: number, state: ScrollState) => {
        if (state !== ScrollState.Scroll && state !== ScrollState.Fling) {
          return;
        }
        this.scrollGestureActive = true;
        this.userScrolling = true;
        this.setFollowBottom(this.isMessageAtEnd());
      })
      .onScrollStop(() => {
        this.scrollGestureActive = false;
        if (this.userScrolling) {
          this.finishUserScroll();
        }
      })
      // 触摸/惯性期间暂停自动置底; 松手后先等 180ms, 确认没有 Fling 再恢复。
      // 这样上翻过程中不会被 100ms 自动置底定时器反复拽回，页面不会抖动。
      .onTouch((event: TouchEvent) => {
        if (event.type === TouchType.Down || event.type === TouchType.Move) {
          this.userScrolling = true;
          if (this.scrollReleaseTimer !== -1) {
            clearTimeout(this.scrollReleaseTimer);
            this.scrollReleaseTimer = -1;
          }
        } else if (event.type === TouchType.Up || event.type === TouchType.Cancel) {
          this.scheduleScrollRelease();
        }
      })
      // 宽屏三栏时加宽留白, 会话内容保持舒适阅读宽度
      .padding({ left: this.isWide ? 28 : 0, right: this.isWide ? 28 : 0 })

      // 用户上翻后显示的“回到底部”小圆钮: 贴在消息区底部(输入框上方),
      // 点击后立刻恢复贴底跟随。符号使用系统 SymbolGlyph, 不使用 emoji。
      if (this.showScrollToBottom) {
        Button() {
          SymbolGlyph($r('sys.symbol.chevron_down'))
            .fontSize(18)
            .fontColor([$r('app.color.text_primary')])
        }
        .type(ButtonType.Circle)
        .width(34)
        .height(34)
        .backgroundColor($r('app.color.surface'))
        .border({ width: 1, color: $r('app.color.divider') })
        .shadow({ radius: 12, color: '#1A000000', offsetX: 0, offsetY: 2 })
        .margin({ bottom: 12 })
        .accessibilityText('回到底部')
        .onClick(() => {
          this.jumpToBottom();
        })
        .transition(
          TransitionEffect.OPACITY
            .combine(TransitionEffect.scale({ x: 0.85, y: 0.85 }))
            .animation({ duration: 150, curve: Curve.EaseOut })
        )
      }
    }
    .layoutWeight(1)
    .width('100%')
  }

  // ===== 交互模式: 把"一个用户任务"之后的连续若干轮 assistant 消息看成一个回合 =====
  //
  // 为什么在渲染层合并而不是合并数据: 一轮一条 assistant 消息是 Agent Loop 的既定结构 ——
  // 下一轮请求的历史由 conv.messages 重建(assistant 与它的 toolCalls 必须同进同出),
  // 把多轮并成一条会让模型看到"一条 assistant 同时调了所有工具", 时序错乱。所以只在渲染层
  // 把多轮的思考/工具收进同一个折叠栏, 数据保持原样。
  //
  // 索引越界/非 assistant 一律返回安全值, 避免流式中间态(消息数组正在变)读到 undefined。
  private isLoopRunLast(index: number): boolean {
    let msgs: Message[] = this.vm.currentMessages;
    if (index < 0 || index >= msgs.length || msgs[index].role !== 'assistant') {
      return false;
    }
    if (index + 1 >= msgs.length) {
      return true;
    }
    return msgs[index + 1].role !== 'assistant';
  }

  private turnSection(msg: Message, index: number): string {
    if (!this.vm.interactiveMode) {
      return 'full';
    }
    return this.isLoopRunLast(index) ? 'grouped' : 'content';
  }

  // 历史轮没有正文就整条不渲染(否则折叠栏旁边会多出一片空白)
  private shouldRenderTurn(msg: Message, index: number): boolean {
    if (!this.vm.interactiveMode || this.isLoopRunLast(index)) {
      return true;
    }
    return msg.content !== '';
  }

  // 本回合中位于 index 之前的若干轮(用于折叠栏里的历史活动)
  private priorRunMessages(index: number): Message[] {
    let msgs: Message[] = this.vm.currentMessages;
    let out: Message[] = [];
    if (!this.vm.interactiveMode) {
      return out;
    }
    let lead: number = index;
    while (lead > 0 && msgs[lead - 1].role === 'assistant') {
      lead--;
    }
    // 折叠栏只展示最近的活动即可; 极端长回合(几十轮工具)时把整段历史塞进
    // @Prop 会带来一次深拷贝, 这里限制在最近 40 条。
    const from: number = Math.max(lead, index - 40);
    for (let i: number = from; i < index && i < msgs.length; i++) {
      out.push(msgs[i]);
    }
    return out;
  }

  // 工作模式 / 交互模式时间线: 单容器 + 单一标识, 用户任务与各轮 思考→工具→正文 按发生顺序排列
  @Builder
  buildWorkTimeline() {
    Column({ space: 14 }) {
      // 时间线头(全时间线唯一的标识, 不再逐轮出现头像)
      Row({ space: 10 }) {
        // 模式标识: 无背景底色, 放大显示。交互模式用的是自己的 ✦ 图标,
        // 不能沿用工作模式的 🛠(两个模式共用这条时间线, 图标是唯一的模式区分).
        Image(this.vm.interactiveMode ? $r('app.media.ic_interactive') : $r('app.media.ic_work'))
          .width(32)
          .height(32)
          .fillColor($r('app.color.brand'))

        Column() {
          Text(this.vm.loopModeTitle)
            .fontSize(15)
            .fontWeight(FontWeight.Bold)
            .fontColor($r('app.color.text_primary'))
          Text(this.vm.loopModeHint)
            .fontSize(11)
            .fontColor($r('app.color.text_secondary'))
            .margin({ top: 2 })
        }
        .alignItems(HorizontalAlign.Start)
        .layoutWeight(1)
      }
      .width('100%')
      .alignItems(VerticalAlign.Center)

      ForEach(this.visibleMessages(), (msg: Message, i: number) => {
        // i 是窗口内相对下标, 语义判断(回合分组/前序历史)要用绝对下标。
        // 注意: @Builder 体里不能声明局部变量(ArkTS 只认 UI 语法), 所以直接内联换算。
        if (msg.role === 'user') {
          this.buildWorkTaskCard(msg)
        } else if (this.shouldRenderTurn(msg, this.visibleMessageStart() + i)) {
          WorkTurnView({
            message: msg,
            // 工作模式一輪一条(思考条 + 正文 + 工具行);
            // 交互模式按"一个用户任务 = 一个回合"合并: 只有回合最后一条出活动折叠栏,
            // 历史轮只出正文(没有正文就整条不渲染, 它的思考/工具已收进折叠栏)
            section: this.turnSection(msg, this.visibleMessageStart() + i),
            priorMessages: this.priorRunMessages(this.visibleMessageStart() + i),
            isStreaming: this.vm.isStreaming &&
              msg === this.vm.currentMessages[this.vm.currentMessages.length - 1],
            isLastAssistant: msg === this.vm.currentMessages[this.vm.currentMessages.length - 1] &&
              msg.role === 'assistant',
            // 交互模式选「关闭」思考时不再挂空的"思考中"条(历史消息有思考内容仍会显示)
            thinkingExpected: this.vm.loopThinkingEnabled,
            pinnedAskKeys: this.vm.pinnedAskAnswerKeys(),
            // 交互模式: 仅最新一轮界面可交互, 历史界面块与执行中的界面置灰防重复提交
            // 只有交互模式渲染交互卡片; 工作模式一律纯文本(同一个 WorkTurnView)
            allowUi: this.vm.interactiveMode,
            uiLocked: this.vm.interactiveMode &&
              (msg.id !== this.vm.pendingUiMessageId || this.vm.isStreaming),
            // 界面回传分两类:
            //   action = 需要模型重算 → 会追加一条用户消息, 滚到底部让用户看到新一轮;
            //   state  = 只是本地调参(拖动/勾选/填表) → **不动滚动位置、不整页刷新**,
            //            否则用户在卡片里操作时页面会突然被拽到底部(真机反馈的问题)。
            onUiInteract: (messageId: string, ev: GuncatUiEvent): void => {
              this.vm.sendUiInteraction(messageId, ev);
              if (ev.kind === 'action') {
                this.refreshTick++;
                this.scrollToBottomDelayed();
              }
            },
            onCopyPlain: (id: string) => {
              this.vm.copyMessagePlain(id);
              this.showToast('已复制');
            },
            onCopyMarkdown: (id: string) => {
              this.vm.copyMessageMarkdown(id);
              this.showToast('已复制 Markdown');
            },
            onPinAskAnswer: (messageId: string, callId: string): void => {
              const pinMsg: string = this.vm.togglePinAskAnswer(messageId, callId);
              this.showToast(pinMsg);
              this.refreshTick++;
            },
            onExportWord: (id: string) => {
              this.handleExportWord(id);
            },
            onRegenerate: (id: string) => {
              this.vm.regenerateMessage(id);
              this.refreshTick++;
            }
          })
        }
      }, (msg: Message) => msg.id)

      // 工作模式产物汇总卡: 放在对话流末尾, 默认折叠(Codex 风格 Changes)
      if (!this.vm.isStreaming && this.workArtifacts.length > 0) {
        WorkArtifactsCard({
          files: this.workArtifacts,
          totalAdds: this.workArtifactAdds,
          totalDels: this.workArtifactDels,
          onPreview: (path: string) => {
            this.vm.previewWorkspaceFile(path);
          },
          onShare: (path: string) => {
            this.vm.shareWorkspaceFile(path);
          }
        })
      }
    }
    .width('100%')
    .padding(14)
    .backgroundColor($r('app.color.surface'))
    .borderRadius(20)
    .shadow({ radius: 16, color: '#14000000', offsetX: 0, offsetY: 4 })
  }

  @Builder
  buildWorkTaskCard(msg: Message) {
    Column({ space: 6 }) {
      Row({ space: 10 }) {
        Text('任务')
          .fontSize(10)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.brand'))
          .padding({ left: 8, right: 8, top: 3, bottom: 3 })
          .borderRadius(8)
          .backgroundColor($r('app.color.raised_surface'))
        Text(msg.displayContent !== '' ? msg.displayContent : msg.content)
          .fontSize(14)
          .fontColor($r('app.color.text_primary'))
          .lineHeight(21)
          .layoutWeight(1)
      }
      .width('100%')
      .alignItems(VerticalAlign.Top)

      // 操作行: 填入输入框(重新编辑) + 复制原文。
      // 左侧缩进 46vp(任务标签宽 36 + 间距 10), 使图标与任务文本起始位置对齐
      Row({ space: 8 }) {
        Button() {
          Image($r('sys.media.ohos_ic_public_edit'))
            .width(14)
            .height(14)
            .fillColor($r('app.color.text_secondary'))
        }
        .width(26)
        .height(26)
        .borderRadius(13)
        .padding(0)
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          this.fillInputFromMessage(msg);
        })
        Button() {
          Image($r('sys.media.ohos_ic_public_copy'))
            .width(14)
            .height(14)
            .fillColor($r('app.color.text_secondary'))
        }
        .width(26)
        .height(26)
        .borderRadius(13)
        .padding(0)
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          this.vm.copyMessagePlain(msg.id).then((): void => {
            this.showToast('已复制');
          });
        })
        Button() {
          Text(this.vm.isUserMessagePinned(msg.id) ? '已钉住' : '钉住')
            .fontSize(11)
            .fontColor(this.vm.isUserMessagePinned(msg.id) ? $r('app.color.brand') : $r('app.color.text_secondary'))
        }
        .height(26)
        .borderRadius(13)
        .padding({ left: 9, right: 9 })
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          const pinResult: string = this.vm.togglePinUserMessage(msg.id);
          this.showToast(pinResult);
          this.refreshTick++;
        })
      }
      .width('100%')
      .padding({ left: 46 })
      .justifyContent(FlexAlign.Start)
    }
    .width('100%')
    .padding(12)
    .borderRadius(14)
    .backgroundColor($r('app.color.brand_light'))
    .alignItems(HorizontalAlign.Start)
  }

  // 导出消息为 Word 文档
  private handleExportWord(msgId: string): void {
    let msg: Message | null = this.findMessage(msgId);
    if (msg === null || msg.role !== 'assistant') {
      this.showToast('消息不存在');
      return;
    }
    if (msg.content.trim() === '') {
      this.showToast('消息内容为空');
      return;
    }
    this.showToast('正在导出…');
    let context: common.UIAbilityContext = getContext(this) as common.UIAbilityContext;
    // 交互模式的回答主体是界面程序, 直接导出会把程序源码写进 Word:
    // 先抽成"正文 + 界面里用户可见的文字", 再交给 DocxExporter。
    let exportText: string = GuncatUiParts.plainSummary(msg.content);
    if (exportText.trim() === '') {
      exportText = msg.content;
    }
    DocxExporter.exportToDocx(context, exportText, 'Guncat Work 对话导出').then((fileName: string) => {
      this.showToast('已导出 ' + fileName);
    }).catch((error: Error) => {
      this.showToast('导出失败: ' + error.message);
    });
  }

  private findMessage(id: string): Message | null {
    let msgs: Message[] = this.vm.currentMessages;
    for (let i: number = 0; i < msgs.length; i++) {
      if (msgs[i].id === id) {
        return msgs[i];
      }
    }
    return null;
  }

  // @文件引用的候选: 只在有工作区的形态给(@ 引用的是工作区里的文件);
  // 聊天模式的素材入口是附件直传, 跟工作区不是一条路, 给了也选不中。
  private mentionCandidatePaths(): string[] {
    let out: string[] = [];
    if (!this.vm.agentLoopMode) {
      return out;
    }
    let files: WorkspaceFileInfo[] = this.vm.workspaceFiles;
    for (let i: number = 0; i < files.length; i++) {
      if (!files[i].isDir) {
        out.push(files[i].path);
      }
    }
    return out;
  }

  private async handleSend(text: string): Promise<boolean> {
    // 斜杠命令只在工作/交互模式成立, 不走普通消息、插话或发送路由。
    if (this.vm.agentLoopMode && SlashCommandCatalog.isCompactCommand(text)) {
      return await this.handleCompactCommand();
    }
    if (this.vm.agentLoopMode && SlashCommandCatalog.isStorageCommand(text)) {
      return await this.handleStorageCommand();
    }
    if (this.vm.agentLoopMode && SlashCommandCatalog.isPurgeArchiveCommand(text)) {
      return await this.handlePurgeArchivePreview();
    }
    if (this.vm.agentLoopMode && SlashCommandCatalog.isPurgeArchiveConfirmCommand(text)) {
      return await this.handlePurgeArchiveConfirm();
    }
    // 执行中点击发送必须先落到"插话"上, 不能在这里被 isStreaming 直接吞掉:
    // 之前这里无条件 `if (isStreaming) return`, 而输入框在确认"已发送"后就把文本清空了,
    // 于是插话按钮点下去的实际效果是"字消失、任务无感"。
    // 路由判定收敛在 SendRoute(纯逻辑, 有断言守着): 空闲→发送; 执行中+Agent Loop→插话; 执行中+聊天→提示等待。
    let route: string = SendRoute.decide(text, this.vm.streamingHere, this.vm.agentLoopMode);
    if (route === SendRoute.IGNORE) {
      return false;
    }
    if (route === SendRoute.WAIT) {
      this.showToast('AI 正在回复中，请稍候');
      return false;
    }
    if (this.vm.apiConfig.apiKey === '') {
      this.showToast('请先配置 API Key');
      this.openSettings();
      return false;
    }
    if (this.vm.currentAgent === null) {
      this.showToast('请先选择一个智能体');
      return false;
    }
    // 注意: inputText 的清空由 MessageInputView 内部 onClick 在确认真正发送后才执行;
    // 插话(route=STEER)同样走 sendMessage, 由 VM 入队并在安全插话点注入(不打断任务)。
    this.vm.sendMessage(text);
    this.refreshTick++;
    this.scrollToBottomDelayed();
    return true;
  }

  private async handlePurgeArchivePreview(): Promise<boolean> {
    try {
      let result: SlashCommandExecutionResult = await this.vm.contextArchivePurgePreview();
      if (result.message !== '') {
        try {
          await promptAction.showDialog({
            title: '清理上下文归档',
            message: result.message,
            buttons: [{ text: '知道了', color: '#666666' }]
          });
        } catch (e) {
          this.showToast(result.message);
        }
      }
      return result.ok;
    } catch (e) {
      this.showToast('归档清理预览失败: ' + (e as Error).message);
      return false;
    }
  }

  private async handlePurgeArchiveConfirm(): Promise<boolean> {
    try {
      let result: SlashCommandExecutionResult = await this.vm.contextArchivePurgeConfirmed();
      if (result.message !== '') {
        this.showToast(result.message);
      }
      if (result.ok) {
        this.refreshTick++;
      }
      return result.ok;
    } catch (e) {
      this.showToast('归档清理失败: ' + (e as Error).message);
      return false;
    }
  }

  private async handleStorageCommand(): Promise<boolean> {
    try {
      let result: SlashCommandExecutionResult = await this.vm.contextStorageStatus();
      if (result.message !== '') {
        try {
          await promptAction.showDialog({
            title: '上下文存储与压缩审计',
            message: result.message,
            buttons: [{ text: '关闭', color: '#666666' }]
          });
        } catch (e) {
          this.showToast(result.message);
        }
      }
      return result.ok;
    } catch (e) {
      this.showToast('上下文存储状态读取失败: ' + (e as Error).message);
      return false;
    }
  }

  private async handleCompactCommand(): Promise<boolean> {
    if (this.compactCommandRunning) {
      this.showToast('正在压缩上下文，请稍候');
      return false;
    }
    if (this.vm.isParsing) {
      this.showToast('正在解析文件，请稍后再压缩上下文');
      return false;
    }
    if (this.vm.isStreaming) {
      if (!this.vm.streamingHere) {
        this.showToast('另一个会话正在执行任务，请切回该会话后再压缩');
        return false;
      }
      if (!this.vm.queueCompactAtSafeBoundary()) {
        this.showToast('当前无法排队压缩，请稍后再试');
        return false;
      }
      return true;
    }
    this.compactCommandRunning = true;
    try {
      let result: SlashCommandExecutionResult = await this.vm.compactCurrentConversation();
      if (result.message !== '') {
        this.showToast(result.message);
      }
      if (result.ok) {
        this.refreshTick++;
        this.scrollToBottomDelayed();
      }
      return result.ok;
    } catch (e) {
      this.showToast('上下文压缩失败: ' + (e as Error).message);
      return false;
    } finally {
      this.compactCommandRunning = false;
    }
  }

  @Builder
  private buildModelSelector() {
    Row() {
      // 胶囊只显示模型名: 服务商只在下方弹层里显示, 不在这里拼 "· 服务商"
      Text(this.currentModelLabel())
        // 与右侧 ToggleSwitch 完全一致(12fp / 行高 16), 输入区上方所有胶囊同一套字号
        .fontSize(12)
        .lineHeight(16)
        .fontColor($r('app.color.text_secondary'))
        .maxLines(1)
        .textOverflow({ overflow: TextOverflow.Ellipsis })
        .textAlign(TextAlign.Center)
    }
    .justifyContent(FlexAlign.Center)
    .alignItems(VerticalAlign.Center)
    // 悬浮胶囊按内容取宽、靠左排列, 不再吃满整行; 上限 132 保证窄屏上三个胶囊 + 间距不会撑出屏幕
    .constraintSize({ minWidth: 92, maxWidth: 132 })
    // 与 ToggleSwitch 等高(30): 上方一排悬浮胶囊大小统一, 行间距交给外层 Row({ space: 8 })
    .height(30)
    .padding({ left: 12, right: 12 })
    .borderRadius(15)
    .backgroundColor($r('app.color.raised_surface'))
    .shadow({ radius: 12, color: '#12000000', offsetX: 0, offsetY: 2 })
    .enabled(!this.vm.isStreaming && !this.vm.isParsing && !this.isListening)
    // bindPopup 是纯状态驱动(不像 bindMenu 点击自动弹出), 需自行点击置位开关
    .onClick(() => {
      this.modelMenuOpen = !this.modelMenuOpen;
    })
    .bindPopup(this.modelMenuOpen, {
      builder: this.buildModelProfilePopup,
      placement: Placement.Top,
      // 透明遮罩: 点击弹层外任意区域即收起, 且不压暗页面
      mask: { color: Color.Transparent },
      showInSubWindow: false,
      onStateChange: (e: PopupStateChangeParam) => {
        if (this.modelMenuOpen !== e.isVisible) {
          this.modelMenuOpen = e.isVisible;
        }
      }
    })
  }

  // 模型选择弹层: 上半部分为 API 配置(模型)列表; 工作模式下横线分隔后额外显示能力预设(推理强度)选择
  @Builder
  private buildModelProfilePopup() {
    Column() {
      Scroll() {
        Column() {
          // 只列填了 API Key 的方案; 每个方案下的多个模型逐个成行(服务商显示在模型名下方)
          if (this.selectableProfiles().length === 0) {
            Text('暂无可用模型\n请先在设置中填写 API Key')
              .fontSize(12)
              .fontColor($r('app.color.text_secondary'))
              .lineHeight(20)
              .textAlign(TextAlign.Center)
              .width('100%')
              .padding({ left: 12, right: 12, top: 12, bottom: 12 })
          }
          ForEach(this.selectableProfiles(), (profile: ApiProfile) => {
            ForEach(profile.apiConfig.modelList(), (modelName: string) => {
              Row() {
                Column() {
                  Text(modelName)
                    .fontSize(14)
                    .fontColor($r('app.color.text_primary'))
                    .maxLines(1)
                    .textOverflow({ overflow: TextOverflow.Ellipsis })
                    .width('100%')
                  Text(profile.name)
                    .fontSize(11)
                    .fontColor($r('app.color.text_secondary'))
                    .maxLines(1)
                    .textOverflow({ overflow: TextOverflow.Ellipsis })
                    .width('100%')
                    .margin({ top: 2 })
                }
                .alignItems(HorizontalAlign.Start)
                .layoutWeight(1)

                if (profile.id === this.vm.currentApiProfileId &&
                  modelName === this.vm.apiConfig.model) {
                  Text('✓')
                    .fontSize(14)
                    .fontWeight(FontWeight.Bold)
                    .fontColor($r('app.color.brand'))
                }
              }
              .width('100%')
              .height(48)
              .padding({ left: 12, right: 12 })
              .borderRadius(12)
              .backgroundColor(profile.id === this.vm.currentApiProfileId &&
                modelName === this.vm.apiConfig.model ?
                $r('app.color.brand_light') : Color.Transparent)
              .onClick(() => {
                this.vm.selectApiProfileModel(profile.id, modelName);
                this.modelMenuOpen = false;
                this.refreshTick++;
              })
            }, (modelName: string) => profile.id + '|' + modelName)
          }, (profile: ApiProfile) => profile.id)
        }
        .width('100%')
      }
      .width('100%')
      .constraintSize({ maxHeight: 240 })
      .scrollBar(BarState.Off)

      if (this.vm.agentLoopMode) {
        // Agent Loop 模式(工作/交互): 相关能力预设(推理强度)同样可用
        // 推理强度区仅 Agent Loop 模式显示: 分隔横线 + 档位选择(聊天模式弹层保持只有模型列表)
        Divider()
          .strokeWidth(1)
          .color($r('app.color.divider'))
          .margin({ top: 6, bottom: 8 })

        Text('能力预设')
          .fontSize(11)
          .fontColor($r('app.color.text_secondary'))
          .width('100%')
          .padding({ left: 12 })
          .margin({ bottom: 8 })

        Row({ space: 6 }) {
          // 档位胶囊直接内联(选中高亮随 vm.reasoningEffort 实时变化);
          // 勿改回带参 @Builder: 按值传参的 @Builder 子树不随状态刷新
          //
          // 档位按模式分叉(两个模式各有各的字段与持久化 key, 互不影响):
          //   工作模式: 极高(Max) / 均衡(High) / 快速(Low)  —— 长程工具任务, 保留 max
          //   交互模式: 均衡(High) / 快速(Low) / 关闭(Off)  —— 交付物是界面, 追求响应快, 去掉 max、多了关闭,
          //             且**默认落在快速(Low)**(首答速度优先; 用户仍可手动切回均衡)
          if (!this.vm.interactiveMode) {
            Text('极高(Max)')
              .fontSize(12)
              .fontWeight(this.vm.reasoningEffort === 'max' ? FontWeight.Medium : FontWeight.Normal)
              .fontColor(this.vm.reasoningEffort === 'max' ?
                $r('app.color.brand') : $r('app.color.text_secondary'))
              .textAlign(TextAlign.Center)
              .maxLines(1)
              .height(30)
              .layoutWeight(1)
              .borderRadius(15)
              .backgroundColor(this.vm.reasoningEffort === 'max' ?
                $r('app.color.brand_light') : $r('app.color.raised_surface'))
              .onClick(() => {
                this.vm.setReasoningEffort('max');
                this.refreshTick++;
              })
          }
          Text('均衡(High)')
            .fontSize(12)
            .fontWeight(this.vm.loopEffort === 'high' ? FontWeight.Medium : FontWeight.Normal)
            .fontColor(this.vm.loopEffort === 'high' ?
              $r('app.color.brand') : $r('app.color.text_secondary'))
            .textAlign(TextAlign.Center)
            .maxLines(1)
            .height(30)
            .layoutWeight(1)
            .borderRadius(15)
            .backgroundColor(this.vm.loopEffort === 'high' ?
              $r('app.color.brand_light') : $r('app.color.raised_surface'))
            .onClick(() => {
              this.vm.setReasoningEffort('high');
              this.refreshTick++;
            })
          Text('快速(Low)')
            .fontSize(12)
            .fontWeight(this.vm.loopEffort === 'low' ? FontWeight.Medium : FontWeight.Normal)
            .fontColor(this.vm.loopEffort === 'low' ?
              $r('app.color.brand') : $r('app.color.text_secondary'))
            .textAlign(TextAlign.Center)
            .maxLines(1)
            .height(30)
            .layoutWeight(1)
            .borderRadius(15)
            .backgroundColor(this.vm.loopEffort === 'low' ?
              $r('app.color.brand_light') : $r('app.color.raised_surface'))
            .onClick(() => {
              this.vm.setReasoningEffort('low');
              this.refreshTick++;
            })
          // 「关闭」只在交互模式出现: 关掉思考后响应更快, 界面这类产出通常不需要长思考
          if (this.vm.interactiveMode) {
            Text('关闭(Off)')
              .fontSize(12)
              .fontWeight(this.vm.interactiveEffort === 'off' ?
                FontWeight.Medium : FontWeight.Normal)
              .fontColor(this.vm.interactiveEffort === 'off' ?
                $r('app.color.brand') : $r('app.color.text_secondary'))
              .textAlign(TextAlign.Center)
              .maxLines(1)
              .height(30)
              .layoutWeight(1)
              .borderRadius(15)
              .backgroundColor(this.vm.interactiveEffort === 'off' ?
                $r('app.color.brand_light') : $r('app.color.raised_surface'))
              .onClick(() => {
                this.vm.setReasoningEffort('off');
                this.refreshTick++;
              })
          }
        }
        .width('100%')
        .padding({ left: 6, right: 6, bottom: 2 })
      }
    }
    .width(240)
    .padding(6)
    .backgroundColor($r('app.color.surface'))
    .borderRadius(18)
    .shadow({ radius: 16, color: '#1A000000', offsetX: 0, offsetY: 6 })
  }

  // 胶囊只显示模型名(服务商只在弹层里显示)
  private currentModelLabel(): string {
    let name: string = this.vm.apiConfig.model.trim();
    return name !== '' ? name : '选择模型';
  }

  // 模型选择框只列已填 API Key 的方案: 预置方案只是快捷填入项, 没 Key 时不应出现
  private selectableProfiles(): ApiProfile[] {
    let list: ApiProfile[] = [];
    for (let i: number = 0; i < this.vm.apiProfiles.length; i++) {
      let profile: ApiProfile = this.vm.apiProfiles[i];
      if (profile.apiConfig.apiKey.trim() !== '' && profile.apiConfig.modelList().length > 0) {
        list.push(profile);
      }
    }
    return list;
  }

  private handleStop(): void {
    this.vm.stopStreaming();
    this.refreshTick++;
  }

  private async handleVoiceInput(): Promise<void> {
    if (this.voiceInputService.isListening()) {
      await this.voiceInputService.stop();
      return;
    }
    if (!canIUse('SystemCapability.AI.SpeechRecognizer')) {
      this.showToast('当前设备不支持语音输入');
      return;
    }
    let granted: boolean = await this.requestMicrophonePermission();
    if (!granted) {
      this.showToast('请允许麦克风权限后再使用语音输入');
      return;
    }
    await this.voiceInputService.start(
      this.inputText,
      (text: string): void => {
        this.inputText = text;
      },
      (listening: boolean): void => {
        this.isListening = listening;
      },
      (message: string): void => {
        this.isListening = false;
        this.showToast(message);
      }
    );
  }

  private async requestMicrophonePermission(): Promise<boolean> {
    try {
      let context: common.UIAbilityContext = getContext(this) as common.UIAbilityContext;
      let manager: abilityAccessCtrl.AtManager = abilityAccessCtrl.createAtManager();
      let result: PermissionRequestResult =
        await manager.requestPermissionsFromUser(context, ['ohos.permission.MICROPHONE']);
      if (result.authResults.length === 0) {
        return false;
      }
      return result.authResults[0] === abilityAccessCtrl.GrantStatus.PERMISSION_GRANTED;
    } catch (error) {
      let businessError: BusinessError = error as BusinessError;
      console.error(`Request microphone permission failed: ${businessError.code}, ${businessError.message}`);
      return false;
    }
  }

  private async handleFileUpload(): Promise<void> {
    // Agent Loop 模式(工作/交互): 上传直接进入沙箱工作区, 不作为聊天附件
    if (this.vm.agentLoopMode) {
      await this.vm.uploadToWorkspace();
      this.refreshTick++;
      return;
    }
    await this.vm.pickAndParseFiles();
    this.rebuildPreviewItems();
    this.refreshTick++;
  }

  // "工作模式"胶囊上方的工作区弹层
  @Builder
  buildWorkspacePopup() {
    WorkspaceBar({
      vm: this.vm,
      onUpload: () => {
        this.handleWorkspaceUpload();
      },
      onExport: () => {
        this.handleWorkspaceExport();
      }
    })
  }

  // 工作区面板: 上传
  private handleWorkspaceUpload(): void {
    this.vm.uploadToWorkspace().then(() => {
      this.refreshTick++;
    });
  }

  // ===== 右侧工作区详情面板(宽屏常驻, 内联渲染) =====
  // 不再使用独立子组件: 子组件的 @ObjectLink/@Prop 观察链路在该常驻面板上不生效(弹层正常、侧栏冻结)。
  // 这里直接内联在页面 build 里, 数据每次页面重建时现读 vm —— 与消息时间线/文件预览条同一条
  // 已验证的刷新路径; 秒级定时器每秒递增 refreshTick, 面板头部绿点即本版本的可见标识。

  private detailLastAssistant(): Message | null {
    let msgs: Message[] = this.vm.currentMessages;
    for (let i: number = msgs.length - 1; i >= 0; i--) {
      if (msgs[i].role === 'assistant') {
        return msgs[i];
      }
    }
    return null;
  }

  // 工具调用总轮数: 汇总当前会话所有 assistant 轮的工具调用次数。
  // 工作循环每轮各有一条 assistant 消息、工具记录挂在各自轮次上,
  // 而收尾轮通常是纯文本回答 —— 只看最后一条会恒为 0
  private detailToolCallTotal(): number {
    let msgs: Message[] = this.vm.currentMessages;
    let total: number = 0;
    for (let i: number = 0; i < msgs.length; i++) {
      if (msgs[i].role === 'assistant') {
        total += msgs[i].toolCalls.length;
      }
    }
    return total;
  }

  // 重建统计快照并整体赋值: 面板统计区只依赖 workStats 这一个顶层状态
  private rebuildWorkStats(): void {
    let s: WorkPanelStats = new WorkPanelStats();
    s.elapsedSec = this.vm.workElapsedSec;
    let last: Message | null = this.detailLastAssistant();
    s.speedText = last !== null && last.tokenSpeed > 0 ?
      Math.round(last.tokenSpeed).toString() + ' 字符/秒' : '—';
    s.cacheText = last !== null && last.cacheHitRate >= 0 ?
      Math.round(last.cacheHitRate * 100).toString() + '%' : '—';
    s.toolCalls = this.detailToolCallTotal();
    s.goalText = this.detailGoalText();
    s.turnTokensText = this.vm.lastTurnTokens > 0 ? this.formatUsageTokens(this.vm.lastTurnTokens) : '—';
    s.turnCostText = this.vm.lastTurnCostText;
    this.workStats = s;
  }

  private formatUsageTokens(v: number): string {
    if (v >= 1000000) {
      return (v / 1000000).toFixed(2) + 'M';
    }
    if (v >= 1000) {
      return (v / 1000).toFixed(1) + 'K';
    }
    return Math.round(v).toString();
  }

  // 产物汇总的输入指纹: 会话 + 消息数 + 每次工具调用的完成态 + 工作区文件数。
  // 只做 O(调用数) 的整数拼接, 比 JSON.parse 全量扫描便宜一个数量级。
  private workArtifactsSignature(): string {
    const msgs: Message[] = this.vm.currentMessages;
    let parts: string[] = [this.vm.currentConversationId, msgs.length.toString()];
    for (let i: number = 0; i < msgs.length; i++) {
      const calls: ToolCallRecord[] = msgs[i].toolCalls;
      if (calls.length === 0) {
        continue;
      }
      parts.push('m' + i.toString() + ':' + calls.length.toString());
      for (let j: number = 0; j < calls.length; j++) {
        const c: ToolCallRecord = calls[j];
        parts.push(c.name + ':' + c.argsJson.length.toString() + ':' +
          c.result.length.toString() + ':' + c.durationMs.toString() + ':' +
          c.meta.length.toString());
      }
    }
    // 只取数量不够: 两个工作区文件数相同但名字不同时, 产物卡会错误复用上一次过滤结果。
    const files: WorkspaceFileInfo[] = this.vm.workspaceFiles;
    parts.push('w' + files.length.toString());
    for (let i: number = 0; i < files.length; i++) {
      parts.push(files[i].path + ':' + files[i].size.toString());
    }
    return parts.join('|');
  }

  // 重建 Agent Loop 模式产物汇总卡: 从消息工具调用中聚合改动文件, 并只保留工作区仍存在的文件
  private rebuildWorkArtifacts(): void {
    if (!this.vm.agentLoopMode) {
      this.workArtifacts = [];
      this.workArtifactAdds = 0;
      this.workArtifactDels = 0;
      this.artifactsSig = '';
      return;
    }
    // 产物汇总要遍历所有消息、对每个写文件调用 JSON.parse(argsJson/meta)。
    // 工具步骤边界和秒级刷新会重复调用, 输入没变时直接复用上一次结果。
    const sig: string = this.workArtifactsSignature();
    if (sig === this.artifactsSig) {
      return;
    }
    this.artifactsSig = sig;
    let summary: WorkArtifactSummary = WorkArtifactUtil.collect(this.vm.currentMessages);
    let existing: Map<string, boolean> = new Map<string, boolean>();
    let files: WorkspaceFileInfo[] = this.vm.workspaceFiles;
    for (let i: number = 0; i < files.length; i++) {
      if (!files[i].isDir) {
        existing.set(files[i].path, true);
      }
    }
    let kept: WorkArtifactFile[] = [];
    let adds: number = 0;
    let dels: number = 0;
    for (let i: number = 0; i < summary.files.length; i++) {
      let f: WorkArtifactFile = summary.files[i];
      if (existing.has(f.path)) {
        kept.push(f);
        adds += f.adds;
        dels += f.dels;
      }
    }
    this.workArtifacts = kept;
    this.workArtifactAdds = adds;
    this.workArtifactDels = dels;
  }

  // 目标文本需读文件, 加 3 秒缓存避免每秒渲染都做 IO
  private goalCacheConvId: string = '';
  private goalCacheAt: number = 0;
  private goalCacheText: string = '';

  private detailGoalText(): string {
    let now: number = Date.now();
    if (this.goalCacheConvId === this.vm.currentConversationId &&
      now - this.goalCacheAt < 3000) {
      return this.goalCacheText;
    }
    let text: string = '';
    if (this.vm.context !== null && this.vm.currentConversationId !== '') {
      let ctx: common.UIAbilityContext = this.vm.context;
      let root: string = WorkFileService.workspaceRoot(ctx, this.vm.currentConversationId);
      let goal: GoalItem | null = GoalService.read(root);
      text = goal !== null ? goal.objective : '';
    }
    this.goalCacheConvId = this.vm.currentConversationId;
    this.goalCacheAt = now;
    this.goalCacheText = text;
    return text;
  }

  @Builder
  private buildDetailsPanel() {
    Column() {
      // 面板头: 标题 + 实时标记(绿点) + 刷新 + 收起
      Row({ space: 8 }) {
        Text('工作区详情')
          .fontSize(16)
          .fontWeight(FontWeight.Medium)
          .fontColor($r('app.color.text_primary'))
          .layoutWeight(1)
        Text('●')
          .fontSize(9)
          .fontColor($r('app.color.success'))
        Text('实时')
          .fontSize(11)
          .fontColor($r('app.color.text_tertiary'))
        Button() {
          SymbolGlyph($r('sys.symbol.arrow_clockwise'))
            .fontSize(16)
            .fontColor([$r('app.color.text_secondary')])
        }
        .width(30)
        .height(30)
        .borderRadius(15)
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          this.vm.refreshWorkspace().then(() => {
            this.refreshTick++;
          });
        })
        Button() {
          SymbolGlyph($r('sys.symbol.chevron_right'))
            .fontSize(16)
            .fontColor([$r('app.color.text_secondary')])
        }
        .width(30)
        .height(30)
        .borderRadius(15)
        .backgroundColor(Color.Transparent)
        .onClick(() => {
          this.detailsOpen = false;
        })
      }
      .width('100%')
      .padding({ left: 16, right: 12, top: 14, bottom: 12 })

      Scroll() {
        Column({ space: 16 }) {
          // 统计卡: 行内容直接内联读快照状态。切勿改回带参 @Builder ——
          // @Builder 按值传参时整块子树不随状态刷新(此前统计区冻结的根因)
          Column({ space: 10 }) {
            Text('本轮统计')
              .fontSize(12)
              .fontColor($r('app.color.text_tertiary'))
              .letterSpacing(1.5)
            Row() {
              Text('任务用时')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.elapsedSec.toString() + ' 秒')
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
            Row() {
              Text('输出速度')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.speedText)
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
            Row() {
              Text('缓存命中')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.cacheText)
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
            Row() {
              Text('工具调用轮数')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.toolCalls.toString())
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
            Row() {
              Text('最近一轮 Token')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.turnTokensText)
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
            Row() {
              Text('最近一轮费用')
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .layoutWeight(1)
              Text(this.workStats.turnCostText)
                .fontSize(13)
                .fontWeight(FontWeight.Medium)
                .fontColor($r('app.color.text_primary'))
            }
            .width('100%')
          }
          .width('100%')
          .padding(16)
          .borderRadius(14)
          .border({ width: 1, color: $r('app.color.divider') })
          .alignItems(HorizontalAlign.Start)

          // 目标卡
          if (this.workStats.goalText !== '') {
            Column({ space: 10 }) {
              Text('当前目标')
                .fontSize(12)
                .fontColor($r('app.color.text_tertiary'))
                .letterSpacing(1.5)
              Text(this.workStats.goalText)
                .fontSize(13)
                .fontColor($r('app.color.text_secondary'))
                .lineHeight(20)
                .width('100%')
            }
            .width('100%')
            .padding(16)
            .borderRadius(14)
            .border({ width: 1, color: $r('app.color.divider') })
            .alignItems(HorizontalAlign.Start)
          }

          // 文件卡
          Column({ space: 10 }) {
            Row() {
              Text('文件 (' + this.vm.workspaceFiles.length.toString() + ')')
                .fontSize(12)
                .fontColor($r('app.color.text_tertiary'))
                .letterSpacing(1.5)
                .layoutWeight(1)
              Text('上传')
                .fontSize(13)
                .fontColor($r('app.color.brand'))
                .padding({ left: 10, right: 4, top: 3, bottom: 3 })
                .onClick(() => {
                  this.handleWorkspaceUpload();
                })
              Text('导出')
                .fontSize(13)
                .fontColor($r('app.color.brand'))
                .padding({ left: 4, right: 4, top: 3, bottom: 3 })
                .onClick(() => {
                  this.handleWorkspaceExport();
                })
            }
            .width('100%')

            if (this.vm.workspaceFiles.length === 0) {
              Text('(工作区为空)')
                .fontSize(13)
                .fontColor($r('app.color.text_tertiary'))
                .width('100%')
                .padding({ top: 12, bottom: 12 })
            } else {
              ForEach(this.vm.workspaceFiles, (item: WorkspaceFileInfo) => {
                Row({ space: 8 }) {
                  Row({ space: 8 }) {
                    if (item.isDir) {
                      SymbolGlyph($r('sys.symbol.folder'))
                        .fontSize(16)
                        .fontColor([$r('app.color.text_tertiary')])
                    } else {
                      SymbolGlyph(WorkspaceFileIcons.iconFor(item.path))
                        .fontSize(16)
                        .fontColor([$r('app.color.text_tertiary')])
                    }
                    Text(item.path)
                      .fontSize(13)
                      .fontColor($r('app.color.text_secondary'))
                      .maxLines(1)
                      .textOverflow({ overflow: TextOverflow.Ellipsis })
                      .layoutWeight(1)
                  }
                  .layoutWeight(1)
                  .onClick(() => {
                    if (this.vm.isStreaming || item.isDir) {
                      return;
                    }
                    this.vm.previewWorkspaceFile(item.path);
                  })
                  if (!item.isDir) {
                    Text(WorkFileService.formatSize(item.size))
                      .fontSize(11)
                      .fontColor($r('app.color.text_tertiary'))
                    Text('分享')
                      .fontSize(11)
                      .fontColor($r('app.color.brand'))
                      .padding({ left: 6, right: 6, top: 3, bottom: 3 })
                      .borderRadius(8)
                      .backgroundColor($r('app.color.brand_light'))
                      .onClick(() => {
                        if (this.vm.isStreaming) {
                          return;
                        }
                        this.vm.shareWorkspaceFile(item.path);
                      })
                    SymbolGlyph($r('sys.symbol.trash'))
                      .fontSize(14)
                      .fontColor([$r('app.color.text_tertiary')])
                      .padding(4)
                      .onClick(() => {
                        this.vm.deleteWorkspaceFile(item.path).then(() => {
                          this.refreshTick++;
                        });
                      })
                  }
                }
                .width('100%')
                .padding({ left: 10, right: 10, top: 7, bottom: 7 })
                .borderRadius(10)
                .backgroundColor($r('app.color.input_bg'))
              }, (item: WorkspaceFileInfo) => item.path + '#' + item.size.toString())
            }
          }
          .width('100%')
          .padding(16)
          .borderRadius(14)
          .border({ width: 1, color: $r('app.color.divider') })
          .alignItems(HorizontalAlign.Start)
        }
        .width('100%')
        .padding({ left: 14, right: 14, bottom: 16 })
      }
      .layoutWeight(1)
      .width('100%')
      .scrollBar(BarState.Auto)
      // 内容不足一屏时顶对齐(Scroll 默认把不满屏的内容垂直居中, 导致统计卡悬在半空)
      .align(Alignment.Top)
    }
    .width(300)
    .height('100%')
    .backgroundColor($r('app.color.background'))
    .border({ width: { left: 1 }, color: { left: $r('app.color.divider') } })
  }

  // 工作区面板: 打包导出 zip
  private handleWorkspaceExport(): void {
    if (this.vm.workspaceFiles.length === 0) {
      this.showToast('工作区为空, 无可导出内容');
      return;
    }
    this.showToast('正在打包工作区...');
    this.vm.exportWorkspaceZip().then((fileName: string) => {
      this.showToast('已导出 ' + fileName);
    }).catch((error: Error) => {
      this.showToast('导出失败: ' + error.message);
    });
  }

  // 快捷拍照: 系统相机拍照后加入附件
  private async handleCameraCapture(): Promise<void> {
    if (this.vm.isStreaming || this.vm.isParsing || this.isListening) {
      return;
    }
    try {
      await this.vm.capturePhoto();
    } catch (error) {
      let err: Error = error as Error;
      this.showToast('拍照失败: ' + err.message);
    }
    this.refreshTick++;
  }

  // 从 VM.pendingFiles 重建预览数据(每次状态变更时调用)
  private rebuildPreviewItems(): void {
    let items: PreviewData[] = [];
    let files: FileItem[] = this.vm.pendingFiles;
    for (let i: number = 0; i < files.length; i++) {
      items.push(PreviewData.fromFileItem(files[i]));
    }
    this.previewItems = items;
  }

  // 从预览数组中移除已删除的项
  private removePreviewItem(id: string): void {
    let remaining: PreviewData[] = [];
    for (let i: number = 0; i < this.previewItems.length; i++) {
      if (this.previewItems[i].fileId !== id) {
        remaining.push(this.previewItems[i]);
      }
    }
    this.previewItems = remaining;
  }
}

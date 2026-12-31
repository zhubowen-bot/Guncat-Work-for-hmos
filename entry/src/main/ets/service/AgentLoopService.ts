// AgentLoopService: 工作模式 Agent Loop 的单轮 LLM 调用
// 在 ChatService 的三种 SSE 协议基础上扩展 function-calling:
//   openai-completions → delta.tool_calls 增量累积 + role:'tool' 结果回传
//   openai-responses   → response.output_item.done(function_call) + function_call_output 回传
//   anthropic-messages → content_block tool_use / input_json_delta + tool_result 回传
// 循环驱动(执行工具/步数控制/历史裁剪)在 ChatViewModel.executeWorkLoop 中。
import { http } from '@kit.NetworkKit';
import { StreamAccumulator,
  extractChatCompletionsDelta, extractChatCompletionsReasoning, extractChatCompletionsUsage,
  extractResponsesDelta, extractResponsesReasoning, extractResponsesUsage, extractResponsesFailure,
  extractAnthropicDelta, extractAnthropicReasoning, extractAnthropicUsage, extractAnthropicFailure,
  extractAnthropicSignature, extractAnthropicRedactedThinking,
  responsesReasoningItems, appendReasoningItem,
  deriveStreamStats } from './ChatService';
import { ToolCallAccumulator, collectCompletionsToolDelta, collectResponsesToolItem,
  collectAnthropicToolEvent, genToolCallId } from './ToolCallStream';
import { SSEAdapterFactory } from './SSEAdapterFactory';
import { WorkFileService } from './WorkFileService';
import { WorkSkillService } from './WorkSkillService';
import { FileUploadService } from './FileUploadService';
import { arrayBufferToBase64, dataUrlToArrayBuffer, isHttpUrl } from '../common/Utils';
import { ApiConfig } from '../model/ApiConfig';
import { Attachment } from '../model/Attachment';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { UsageSnapshot } from '../model/UsageModels';
import { UsageNormalizer } from '../common/UsageNormalizer';
import { UsageMeter } from './UsageMeter';
import { AbortSignal } from '../common/Types';
import { Constants } from '../common/Constants';
import { PromptBuilder } from '../common/PromptBuilder';
import { ProjectInstructions } from '../common/ProjectInstructions';
import { ToolRegistry } from '../common/ToolRegistry';
import { PromptBudget, PromptBudgetSnapshot } from '../common/PromptBudget';
import { LLMProtocol } from '../common/LLMProtocol';
import { ToolDefAdapter } from '../common/ToolDefAdapter';
import { SSEProtocolAdapter, SSEParseContext } from '../common/SSEProtocolAdapter';
import { RetryPolicy } from '../common/RetryPolicy';
import { RetryAfterParser } from '../common/RetryAfterParser';
import { LoopError } from '../common/LoopError';
import { HttpTimeouts } from '../common/HttpTimeouts';
import { HttpErrorClassifier } from '../common/HttpErrorClassifier';
import { GuncatUiPrompt } from '../common/GuncatUiPrompt';
import { InteractiveTierPrompt } from '../common/InteractiveTierPrompt';
import { InteractiveTierPrompts } from '../common/InteractiveTierPrompts';
import { InteractiveTiers } from '../common/InteractiveTiers';
import { GuncatUiLang, GuncatUiFences, UiNode } from '../common/GuncatUiLang';
import { GuncatUiLibrary } from '../common/GuncatUiLibrary';
import { GuncatUiParts } from '../common/GuncatUiParts';
import {
  CompactionSummaryContract,
  CompactionSummaryResult
} from '../common/ContextCompression';
export { LoopError };

// 带分类的循环层错误已迁移到 common/LoopError(纯逻辑, 可单测);
// service 层 re-export 保持 ChatViewModel 旧导入兼容。
// 与协议无关的循环消息: assistant 消息的工具调用与执行结果都挂在 toolCalls 上
// (构建协议请求体时再拆分为 assistant(tool_calls) + tool/function_call_output/tool_result 消息)
// imageDataUrl 仅用于 user 消息携带工作区图片(view_image 工具注入), 不持久化。
// reasoning/thinkingSignature/redactedThinking/reasoningItems: 三种协议回传思考的载体不同 ——
// OpenAI 兼容用 reasoning_content 纯文本, Anthropic 用 thinking 块(签名随消息持久化),
// Responses 用 reasoning output item。循环内与历史重建都携带, 由各协议构建器决定下发表单。
export class LoopMessage {
  role: string = 'user'; // 'system' | 'user' | 'assistant'
  content: string = '';
  toolCalls: ToolCallRecord[] = [];
  imageDataUrl: string = '';
  // Files API 上传后的 file_id; 非空时优先用 file 引用, 不再把 base64 塞进请求体
  imageFileId: string = '';
  // 公网图片 URL: 直接交给模型服务端读取, 不下载、不上传
  imageUrl: string = '';
  // view_image 读到的原始图片字节: 请求前上传 Files API, 成功后立即释放
  imageBytes: ArrayBuffer | null = null;
  imageMime: string = '';
  imageName: string = '';
  // 本轮是否已经尝试过上传(失败后走 base64 兜底, 重试时不再重复上传)
  imageUploadTried: boolean = false;
  // 旧会话用户附件来源: 上传/失败结果回写到原 Attachment, 持久化后避免每轮/重启重复迁移
  imageOrigin: Attachment | null = null;
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  // Responses 协议: 服务端下发的 reasoning output item(JSON 数组字符串)
  reasoningItems: string = '';
  // 是否由会话历史(Message)重建: 只影响 Anthropic 的签名兜底(官方端点拒绝无签名历史块)
  reasoningFromHistory: boolean = false;
  // v8 kernel: protected context (pinned constraints / prior summary / host aggregate) must never be
  // dropped by summary-input overflow trimming; only used inside the summary request copy.
  contextProtected: boolean = false;
  // 对应完整 UI 历史的稳定消息 ID；运行时快照/工具图片等合成消息为空。
  // 压缩检查点据此记录已覆盖边界，后续重建时只恢复边界之后的真实消息。
  sourceMessageId: string = '';

  static system(content: string): LoopMessage {
    let m: LoopMessage = new LoopMessage();
    m.role = 'system';
    m.content = content;
    return m;
  }

  static user(content: string): LoopMessage {
    let m: LoopMessage = new LoopMessage();
    m.role = 'user';
    m.content = content;
    return m;
  }

  // 携带图片的用户消息(view_image 注入)
  static userImage(content: string, imageDataUrl: string, imageFileId: string = '',
    imageUrl: string = '', imageBytes: ArrayBuffer | null = null,
    imageMime: string = '', imageName: string = '', uploadTried: boolean = false,
    imageOrigin: Attachment | null = null): LoopMessage {
    let m: LoopMessage = new LoopMessage();
    m.role = 'user';
    m.content = content;
    m.imageDataUrl = imageDataUrl;
    m.imageFileId = imageFileId;
    m.imageUrl = imageUrl;
    m.imageBytes = imageBytes;
    m.imageMime = imageMime;
    m.imageName = imageName;
    m.imageUploadTried = uploadTried;
    m.imageOrigin = imageOrigin;
    return m;
  }

  hasImage(): boolean {
    return this.imageFileId !== '' || this.imageUrl !== '' ||
      this.imageDataUrl !== '' || this.imageBytes !== null;
  }

  // assistant 消息(可能带文字与工具调用); 结果字段由调用方在执行后填入同一实例
  static assistant(content: string, calls: ToolCallRecord[]): LoopMessage {
    let m: LoopMessage = new LoopMessage();
    m.role = 'assistant';
    m.content = content;
    m.toolCalls = calls;
    return m;
  }

  // 由单轮结果构造 assistant 循环消息: 同时携带思考文本与签名,
  // 供 Anthropic 协议在下一轮请求中回传 thinking 块(思考模式下必传)
  static fromTurn(turn: LoopTurnResult, sourceMessageId: string = ''): LoopMessage {
    let m: LoopMessage = LoopMessage.assistant(turn.content, turn.toolCalls);
    m.reasoning = turn.reasoning;
    m.thinkingSignature = turn.thinkingSignature;
    m.redactedThinking = turn.redactedThinking;
    m.reasoningItems = turn.reasoningItems;
    m.sourceMessageId = sourceMessageId;
    return m;
  }

  // Anthropic 思考签名与 Responses reasoning item 都绑定生成时的完整请求前缀。
  // 前缀被重建、裁剪或丢弃早期消息后，只保留可展示的思考正文，不再回传旧协议状态。
  discardBoundReasoningState(): void {
    this.thinkingSignature = '';
    this.redactedThinking = '';
    this.reasoningItems = '';
    this.reasoningFromHistory = true;
  }

  static discardBoundReasoningStates(messages: LoopMessage[]): void {
    for (let i: number = 0; i < messages.length; i++) {
      if (messages[i].role === 'assistant') {
        messages[i].discardBoundReasoningState();
      }
    }
  }
}

// 单轮模型返回
export class LoopTurnResult {
  content: string = '';
  reasoning: string = '';
  // Anthropic 协议: 思考块的签名(signature_delta)与加密思考块(redacted_thinking.data),
  // 回传 thinking 块时随块携带, 供服务端校验
  thinkingSignature: string = '';
  redactedThinking: string = '';
  // Responses 协议: reasoning output item(JSON 数组字符串), 跨轮次回传思考的唯一载体
  reasoningItems: string = '';
  toolCalls: ToolCallRecord[] = [];
  tokenSpeed: number = -1;
  cacheHitRate: number = -1;
  // 本请求真实 usage 归一化快照(含缓存命中/未命中/输出/服务端搜索与 OpenCode 额度)
  usage: UsageSnapshot = new UsageSnapshot();
  // 本请求真实 prompt tokens(usage 锚定, 未知为 0); 用于上下文预算判断
  promptTokens: number = 0;
  // 结束原因('stop' | 'tool-calls' | 'max_tokens' | ''); max_tokens 触发粘性收尾
  // (对齐 DeepSeek Harness: 一旦某步顶到输出上限, 本轮立即收尾并提示用户续跑)
  finishReason: string = '';
  // 实际发往服务端的序列化请求体字符数。预算锚点必须用它，不能再用不完整的消息正文合计：
  // body 还包含系统提示、工具 schema、协议包装和图片编码，服务端返回的 promptTokens 对应的是它。
  requestChars: number = 0;
  // 本轮请求实际采用的协议。并发摘要与主任务可能交错，不能在异步返回后再读可变的静态字段。
  requestProtocol: string = '';
}

// 单轮流式回调(与 StreamCallbacks 同构; onReasoning 传入本轮已累积的完整思考文本)
export class LoopTurnCallbacks {
  onToken: (text: string) => void = (_text: string): void => {};
  onReasoning: (text: string) => void = (_text: string): void => {};
  // 工具调用流式生成过程中上抛(调用数或累计参数量变化时):
  // 记录实例与最终返回的 toolCalls 是同一批对象, 调用方可据此即时展示"生成调用中"的工具行
  onToolCalls: (calls: ToolCallRecord[]) => void = (_calls: ToolCallRecord[]): void => {};
  onUsage: (tokenSpeed: number, cacheHitRate: number) => void =
    (_speed: number, _hit: number): void => {};
  // 请求级自动重试开始(attempt 从 1 起); 上一次尝试的部分流式内容应被调用方清除
  onRetry: (attempt: number, reason: string) => void =
    (_attempt: number, _reason: string): void => {};
}

// 工具产出的图片附件(当前只有 view_image 会设置 imageDataUrl)。
// 图片不能塞进 tool/function_call_output/tool_result: 那三种协议的工具结果都是纯文本,
// 所以必须作为紧随其后的**独立 user 多模态消息**追加到历史里(见 appendToolImageMessages)。
export class ToolImageAttachment {
  toolName: string = '';
  argsJson: string = '';
  // 旧/插件形态的 data URL; view_image 现在优先提供原始字节或 URL
  imageDataUrl: string = '';
  imageBytes: ArrayBuffer | null = null;
  imageMime: string = '';
  imageName: string = '';
  imageUrl: string = '';
  imageFileId: string = '';
  // 工具输出的摘要(通常已含路径与尺寸), 拼进图片消息的说明文字
  note: string = '';

  hasImage(): boolean {
    return this.imageFileId !== '' || this.imageUrl !== '' ||
      this.imageDataUrl !== '' || this.imageBytes !== null;
  }
}

// 从工具参数里取 path(只用于图片说明文字; 解析失败不影响图片送达)
function parseToolArgPathStatic(argsJson: string): string {
  if (argsJson === '') {
    return '';
  }
  try {
    let parsed: Object = JSON.parse(argsJson);
    if (typeof parsed === 'object' && parsed !== null && !(parsed instanceof Array)) {
      let rec: Record<string, Object> = parsed as Record<string, Object>;
      let v: Object = rec['path'];
      if (typeof v === 'string') {
        return v as string;
      }
    }
  } catch (e) {
    // 参数解析失败不影响图片送达, 只是说明文字里少一个路径
  }
  return '';
}

// 流式工具调用累积器: 三种协议统一汇入(共享实现见 ToolCallStream.ts)
export class AgentLoopService {
  /**
   * 把工具产出的图片接在工具结果之后, 作为 user 多模态消息追加进循环历史。
   *
   * 为什么必须逐张追加、而不是"记下最后一张": 一轮里模型可能并行/串行调用多次
   * view_image(多张图一起看是常见诉求), 早先这里只有一个 `imageDataUrl` 变量,
   * 后一次调用直接把前一次覆盖掉 —— 模型明明调了 3 次, 视觉通道只收到 1 张,
   * 于是"看漏图"成了必然而不是偶发。
   *
   * 返回实际追加的消息数; 没有图片时不动历史(避免破坏前缀缓存)。
   * toolName/argsJson 用于生成"这张图是从哪个文件读的"的说明, 让模型能对上号。
   */
  static appendToolImageMessages(messages: LoopMessage[],
    attachments: ToolImageAttachment[]): number {
    let count: number = 0;
    for (let i: number = 0; i < attachments.length; i++) {
      let a: ToolImageAttachment = attachments[i];
      if (!a.hasImage()) {
        continue;
      }
      let path: string = parseToolArgPathStatic(a.argsJson);
      let caption: string = '【视觉输入】工具 ' + a.toolName;
      if (a.imageUrl !== '') {
        caption += ' 读取了网络图片: ' + a.imageUrl;
      } else {
        caption += path !== '' ? ' 读取了工作区图片: ' + path : ' 返回了一张图片';
      }
      if (attachments.length > 1) {
        caption += '(本轮第 ' + (count + 1).toString() + '/' + attachments.length.toString() + ' 张)';
      }
      caption += '。';
      if (a.note !== '') {
        caption += '\n' + a.note;
      }
      caption += '\n这是图片的真实像素内容(不是文字描述)。请直接分析图中元素、文字、布局与数据。';
      messages.push(LoopMessage.userImage(caption, a.imageDataUrl, a.imageFileId, a.imageUrl,
        a.imageBytes, a.imageMime, a.imageName));
      count++;
    }
    return count;
  }

  // 图片输入准备(每次模型请求前调用):
  //   1) 已有 file_id 或 http(s) URL -> 直接引用, 不占本地大字符串;
  //   2) 有原始字节且是 DeepSeek 官方端点 -> 优先上传 Files API, 成功后释放字节/base64;
  //   3) 上传失败或非 DeepSeek 端点 -> 才编码成 base64 data URL 内联兜底。
  // 上传成功后同一个 LoopMessage 在后续工具轮里持续复用 file_id, 不会每轮重复上传。
  private static async prepareLoopImages(config: ApiConfig, messages: LoopMessage[]): Promise<void> {
    let canUpload: boolean = LLMProtocol.supportsFilesApi(config.baseUrl);
    for (let i: number = 0; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role !== 'user' || !m.hasImage()) {
        continue;
      }
      // 兼容旧调用方/历史数据: 把 data URL 字段里的 http(s) 地址升级为 URL 直传
      if (m.imageUrl === '' && isHttpUrl(m.imageDataUrl)) {
        m.imageUrl = m.imageDataUrl;
        m.imageDataUrl = '';
      }
      if (m.imageFileId !== '' || m.imageUrl !== '') {
        m.imageBytes = null;
        continue;
      }
      // 原始字节优先; 历史/插件只给了 data URL 时先解码出字节, 同样优先尝试上传
      let raw: ArrayBuffer | null = m.imageBytes;
      if (raw === null && canUpload && !m.imageUploadTried && m.imageDataUrl !== '') {
        raw = dataUrlToArrayBuffer(m.imageDataUrl);
      }
      if (canUpload && !m.imageUploadTried && raw !== null) {
        m.imageUploadTried = true;
        if (m.imageOrigin !== null) {
          m.imageOrigin.fileUploadTried = true;
        }
        try {
          let mime: string = m.imageMime !== '' ? m.imageMime : 'image/jpeg';
          let name: string = m.imageName !== '' ? m.imageName : 'image';
          let id: string = await FileUploadService.uploadFile(config, name, mime, raw);
          if (id !== '') {
            m.imageFileId = id;
            m.imageBytes = null;
            m.imageDataUrl = '';
            // 回写原会话附件(持久化后下次重启直接复用同一个 file_id, 不重新上传/不改写前缀)
            if (m.imageOrigin !== null) {
              m.imageOrigin.fileId = id;
            }
            continue;
          }
        } catch (e) {
          // 上传失败不阻断请求: 保留已有 data URL / 原始字节, 下面走 base64 内联兜底
        }
      }
      if (m.imageBytes !== null) {
        if (m.imageDataUrl === '') {
          let mime: string = m.imageMime !== '' ? m.imageMime : 'image/jpeg';
          m.imageDataUrl = 'data:' + mime + ';base64,' + arrayBufferToBase64(m.imageBytes as ArrayBuffer);
        }
        // base64 已生成或已有 data URL: 释放原始字节, 避免同一张图同时保留两份大对象
        m.imageBytes = null;
      }
    }
  }

  // 活跃请求注册表: 支持多实例并发请求(主循环 + 子代理/聊天模式可能同时存在),
  // abort() 统一中断所有活跃请求, 避免单一静态引用在并发时打错目标。
  private static activeRequests: http.HttpRequest[] = [];
  private static cachedToolDefs: Record<string, Object>[] = [];
  private static cachedToolDefsFlag: boolean = false;

  // 工具表缓存(按服务端联网搜索开关区分: 开关变化时 search_web 描述在"标准/兜底"间切换)
  private static getToolDefs(webSearchEnabled: boolean): Record<string, Object>[] {
    if (AgentLoopService.cachedToolDefs.length === 0 ||
      AgentLoopService.cachedToolDefsFlag !== webSearchEnabled) {
      AgentLoopService.cachedToolDefs = WorkFileService.toolDefs(webSearchEnabled);
      AgentLoopService.cachedToolDefsFlag = webSearchEnabled;
    }
    return AgentLoopService.cachedToolDefs;
  }

  // ===== 交互模式工具面(裁剪) =====
  // 交互模式与工作模式共用同一份工具定义, 但下发前按 ToolRegistry.INTERACTIVE_TOOL_WHITELIST
  // **物理裁剪**: todo_write / goal_* / schedule_* / subagent / session_search /
  // ask_user_question / edit / str_replace_editor / delete_file / move_file 等长程与维护类工具
  // **根本不出现在请求里**。提示词里的"默认零工具"是纪律, 这里是物理保证。
  // 能力调度档位在此基础上按 InteractiveTiers.extraTools 追加少量工具(如 record_search / todo_write),
  // 所以缓存键是 (联网搜索开关, 档位) —— 档位切换会换工具面, 必须换缓存。
  private static cachedInteractiveToolDefs: Record<string, Object>[] = [];
  private static cachedInteractiveToolDefsFlag: boolean = false;
  private static cachedInteractiveToolDefsTier: string = '';

  // 交互模式的工具面。**主循环(含溢出重试)与上下文压缩必须取同一个返回值** ——
  // 压缩请求刻意复用上一请求的前缀(系统提示词 + 工具定义 + 历史)以命中 KV 缓存,
  // 工具面不一致会让整段前缀作废。(界面补救请求 includeTools=false, 不涉及工具面。)
  static interactiveToolDefs(webSearchEnabled: boolean,
    tierId: string = InteractiveTiers.DEFAULT_ID): Record<string, Object>[] {
    let tier: string = InteractiveTiers.normalize(tierId);
    if (AgentLoopService.cachedInteractiveToolDefs.length === 0 ||
      AgentLoopService.cachedInteractiveToolDefsFlag !== webSearchEnabled ||
      AgentLoopService.cachedInteractiveToolDefsTier !== tier) {
      AgentLoopService.cachedInteractiveToolDefs =
        ToolRegistry.filterInteractive(AgentLoopService.getToolDefs(webSearchEnabled), tier);
      AgentLoopService.cachedInteractiveToolDefsFlag = webSearchEnabled;
      AgentLoopService.cachedInteractiveToolDefsTier = tier;
    }
    return AgentLoopService.cachedInteractiveToolDefs;
  }

  // 按会话模式取工具面: 交互模式返回按档位裁剪后的定义, 其余模式返回 null(调用方走全量工具面)
  static toolDefsForMode(mode: string, webSearchEnabled: boolean,
    tierId: string = InteractiveTiers.DEFAULT_ID): Record<string, Object>[] | null {
    if (mode === Constants.MODE_INTERACTIVE) {
      return AgentLoopService.interactiveToolDefs(webSearchEnabled, tierId);
    }
    return null;
  }

  // 预算判定发生在请求发出之前，此时还没有 provider usage。这里按实际工具面序列化长度
  // 与协议包装给出稳定的请求开销估算，避免把只有消息正文的字符量误当成完整模型输入。
  static requestOverheadChars(mode: string, webSearchEnabled: boolean,
    tierId: string = InteractiveTiers.DEFAULT_ID): number {
    let tools: Record<string, Object>[] = mode === Constants.MODE_INTERACTIVE ?
      AgentLoopService.interactiveToolDefs(webSearchEnabled, tierId) :
      AgentLoopService.getToolDefs(webSearchEnabled);
    let serialized: string = JSON.stringify(tools);
    // 消息 role/name/tool_call 包装与协议固定字段不是自由正文；给保守的常量余量。
    return serialized.length + 2048;
  }

  // 执行循环中的一轮: 流式返回文本/思考, 并累积工具调用; 结束后由调用方检查 toolCalls 决定继续或收尾。
  // includeTools=false 时请求不带工具定义(用于上下文压缩等纯文本辅助调用);
  // toolOverrides 非空时使用定制工具表(子代理等受限工具面)。
  static async runTurn(config: ApiConfig, messages: LoopMessage[],
    thinkingEnabled: boolean, reasoningEffort: string, webSearchEnabled: boolean,
    callbacks: LoopTurnCallbacks, abortSignal: AbortSignal,
    includeTools: boolean = true,
    toolOverrides: Record<string, Object>[] | null = null,
    forceJsonMode: boolean = false): Promise<LoopTurnResult> {
    let protocol: string = LLMProtocol.pick(config.provider);
    AgentLoopService.lastProtocol = protocol;
    let url: string = LLMProtocol.resolveEndpoint(config.baseUrl, protocol, config.autoSuffix);
    // 图片优先走 Files API(或 URL 直传), 失败才回退 base64 内联; 必须在构造请求体前完成
    await AgentLoopService.prepareLoopImages(config, messages);

    let tools: Record<string, Object>[] = includeTools ?
      (toolOverrides !== null ? toolOverrides : AgentLoopService.getToolDefs(webSearchEnabled)) : [];
    let body: Record<string, Object>;
    if (protocol === 'responses') {
      body = AgentLoopService.buildResponsesBody(config, messages, tools, thinkingEnabled,
        reasoningEffort, webSearchEnabled, forceJsonMode);
    } else if (protocol === 'anthropic') {
      body = AgentLoopService.buildAnthropicBody(config, messages, tools, thinkingEnabled, reasoningEffort, webSearchEnabled);
    } else {
      body = AgentLoopService.buildCompletionsBody(config, messages, tools, thinkingEnabled,
        reasoningEffort, webSearchEnabled, forceJsonMode);
    }
    let bodyStr: string = JSON.stringify(body);

    let httpRequest: http.HttpRequest = http.createHttp();
    AgentLoopService.activeRequests.push(httpRequest);
    let acc: StreamAccumulator = new StreamAccumulator();
    let lineBuffer: string = '';
    let settled: boolean = false;
    let statusCode: number = 0;
    let dataEnded: boolean = false;
    // 是否收到协议终止事件(finish_reason / message_stop / response.completed / [DONE])。
    // 没收到就闭合连接 = 半截流, 必须重试, 不能当成正常回答收尾。
    let sawComplete: boolean = false;
    let failedMsg: string = '';
    let startTime: number = Date.now();
    let sawUsage: boolean = false;
    let result: LoopTurnResult = new LoopTurnResult();
    result.requestChars = bodyStr.length;
    result.requestProtocol = protocol;
    let callAcc: ToolCallAccumulator = new ToolCallAccumulator();
    let sseAdapter: SSEProtocolAdapter = AgentLoopService.buildSseAdapter(protocol, callAcc);
    // 上一次 onToolCalls 通知的签名(调用数:累计参数量), 变化时才再次上抛
    let lastToolSig: string = '';
    // 非成功响应时累积响应体(仅前 8KB), 用于提取服务端错误详情(如上下文超限)
    let errorBody: string = '';
    // 文本/思考按 ~80ms 批量上抛。逐 token 触发时, result.content/result.reasoning 的
    // `+=` 每次都会复制整段已生成字符串(O(n²)), VM 那边还会再复制一次; 长回答
    // (尤其是几百 KB 的思考)会持续制造大对象并推高 GC 峰值。批量后同样流畅,
    // 但字符串拼接和 UI 通知次数都降一个数量级。
    let pendingContent: string = '';
    let pendingReasoning: string = '';
    let lastEmitMs: number = Date.now();
    let flushPending = (): void => {
      if (pendingContent !== '') {
        result.content += pendingContent;
        let batch: string = pendingContent;
        pendingContent = '';
        callbacks.onToken(batch);
      }
      if (pendingReasoning !== '') {
        result.reasoning += pendingReasoning;
        pendingReasoning = '';
        callbacks.onReasoning(result.reasoning);
      }
      lastEmitMs = Date.now();
    };

    // 单条 SSE 数据分发: 协议适配器统一回调文本/思考/工具调用/usage; 协议失败抛错由外层 reject
    let handleSseLine = (sseData: string): void => {
      let ctx: SSEParseContext = new SSEParseContext();
      ctx.onFailure = (msg: string): boolean => {
        failedMsg = msg;
        throw new Error(msg);
      };
      ctx.onToken = (delta: string): void => {
        pendingContent += delta;
        if (Date.now() - lastEmitMs >= 80) {
          flushPending();
        }
      };
      ctx.onReasoning = (text: string): void => {
        pendingReasoning += text;
        if (Date.now() - lastEmitMs >= 80) {
          flushPending();
        }
      };
      ctx.onSignature = (signature: string): void => {
        result.thinkingSignature += signature;
      };
      ctx.onRedactedThinking = (data: string): void => {
        result.redactedThinking = data;
      };
      ctx.onReasoningItem = (itemJson: string): void => {
        result.reasoningItems = appendReasoningItem(result.reasoningItems, itemJson);
      };
      ctx.onUsage = (usageObj: Record<string, Object> | null): void => {
        let stats: number[] = deriveStreamStats(usageObj, Date.now() - startTime);
        result.tokenSpeed = stats[0];
        result.cacheHitRate = stats[1];
        if (usageObj !== null) {
          sawUsage = true;
          try {
            // Anthropic 的 message_start 只给输入, message_delta 给累计输出;
            // mergeFrom 用 max 合并, 两种网关(全量/分段)都能得到正确总量。
            result.usage.mergeFrom(UsageNormalizer.normalize(usageObj, protocol));
          } catch (usageError) {
            // 统计异常不能影响流式主流程
          }
          result.promptTokens = result.usage.totalInput();
        }
        callbacks.onUsage(stats[0], stats[1]);
      };
      ctx.onFinishReason = (finish: string): void => {
        if (result.finishReason === '') {
          result.finishReason = finish;
        }
      };
      ctx.onComplete = (): void => {
        sawComplete = true;
      };
      sseAdapter.handleLine(sseData, ctx);
      // 三种协议统一收口: 工具调用在流式生成过程中即时上抛(调用数或参数量变化时)
      if (callAcc.calls.length > 0) {
        let argsLen: number = 0;
        for (let i: number = 0; i < callAcc.calls.length; i++) {
          argsLen += callAcc.calls[i].argsJson.length;
        }
        let sig: string = callAcc.calls.length.toString() + ':' + argsLen.toString();
        if (sig !== lastToolSig) {
          lastToolSig = sig;
          callbacks.onToolCalls(callAcc.calls);
        }
      }
    };

    try {
      await new Promise<void>((resolve: () => void, reject: (e: Error) => void) => {
        // 2xx 流结束时统一走这里: 没收到终止事件就不算成功, 按 transport 错误重试。
        // 半截回答如果被当成最终答案, 模型会"安静地停下", 用户只能手动发"继续"(安卓版踩过的坑)。
        let settleStream = (): void => {
          if (settled) {
            return;
          }
          settled = true;
          if (!sawComplete && !abortSignal.aborted) {
            reject(new LoopError('响应流在结束事件前中断（网络或代理断开）', 0, 'transport'));
            return;
          }
          resolve();
        };
        httpRequest.on('dataReceive', (data: ArrayBuffer) => {
          if (abortSignal.aborted) {
            return;
          }
          try {
            let chunk: string = acc.append(data);
            if (errorBody.length < 8192) {
              errorBody += chunk;
            }
            lineBuffer += chunk;
            let lines: string[] = lineBuffer.split('\n');
            if (lineBuffer.endsWith('\n')) {
              lineBuffer = '';
            } else {
              lineBuffer = lines.pop() as string;
            }
            for (let i: number = 0; i < lines.length; i++) {
              let line: string = lines[i];
              let trimmed: string = line.trim();
              if (trimmed === '') {
                continue;
              }
              // [DONE] 也是终止信号: 部分网关只发它、不发 finish_reason
              if (trimmed === Constants.SSE_DONE_TOKEN) {
                sawComplete = true;
                continue;
              }
              if (!trimmed.startsWith(Constants.SSE_DATA_PREFIX)) {
                continue;
              }
              let sseData: string = trimmed.substring(Constants.SSE_DATA_PREFIX.length);
              if (sseData === Constants.SSE_DONE_TOKEN) {
                sawComplete = true;
                continue;
              }
              handleSseLine(sseData);
            }
          } catch (e) {
            let err: Error = e as Error;
            reject(err);
          }
        });

        httpRequest.on('dataEnd', () => {
          if (lineBuffer !== '') {
            let trimmed: string = lineBuffer.trim();
            if (trimmed.startsWith(Constants.SSE_DATA_PREFIX)) {
              let sseData: string = trimmed.substring(Constants.SSE_DATA_PREFIX.length);
              if (sseData === Constants.SSE_DONE_TOKEN) {
                sawComplete = true;
              } else {
                try {
                  handleSseLine(sseData);
                } catch (e) {
                  let err: Error = e as Error;
                  if (!settled) {
                    settled = true;
                    reject(err);
                  }
                  return;
                }
              }
            }
            lineBuffer = '';
          }
          dataEnded = true;
          if (statusCode >= 200 && statusCode < 300 && !settled) {
            settleStream();
          }
        });

        let headers: Record<string, string> = {
          'Content-Type': 'application/json'
        };
        if (protocol === 'anthropic') {
          headers['x-api-key'] = config.apiKey;
          headers['anthropic-version'] = '2023-06-01';
          headers['Accept'] = 'text/event-stream';
          // Anthropic Messages 引用 Files API file_id 必须带该 beta 头(含 DeepSeek 兼容端点)。
          // 对 DeepSeek 端点从会话第一条请求起就固定携带: 避免纯文本轮 -> 首次带图轮
          // 在请求头层面发生一次从无到有的变化, 影响服务端按完整请求维度做的前缀缓存。
          let usesFileId: boolean = false;
          for (let mi: number = 0; mi < messages.length; mi++) {
            if (messages[mi].imageFileId !== '') {
              usesFileId = true;
              break;
            }
          }
          if (usesFileId || LLMProtocol.supportsFilesApi(config.baseUrl)) {
            headers['anthropic-beta'] = 'files-api-2025-04-14';
          }
        } else {
          headers['Authorization'] = 'Bearer ' + config.apiKey;
        }
        // Opencode Go 等网关要求的特殊请求头
        LLMProtocol.applyProviderHeaders(config.baseUrl, headers);
        let retryAfterHeader: string = '';
        try {
          httpRequest.on('headersReceive', (header: Object) => {
            let h: Record<string, Object> = header as Record<string, Object>;
            let ra: Object | undefined = h['retry-after'];
            if (typeof ra === 'string') {
              retryAfterHeader = ra as string;
            }
          });
        } catch (e) {
          // 个别平台不支持 headersReceive 时忽略, Retry-After 降级为默认退避
        }
        httpRequest.requestInStream(url, {
          method: http.RequestMethod.POST,
          header: headers,
          extraData: bodyStr,
          // 图片 base64 会把请求体撑到 10MB+; 固定 30s 会在手机慢速上传途中把请求掐断,
          // 重试仍带同一张图 → 连卡五次。按请求体大小放大上传预算(封顶 180s)。
          connectTimeout: HttpTimeouts.connectTimeoutForBody(bodyStr),
          readTimeout: 300000,
          usingProtocol: http.HttpProtocol.HTTP1_1
        }).then((code: number) => {
          statusCode = code;
          if (abortSignal.aborted) {
            return;
          }
          if (code < 200 || code >= 300) {
            if (!settled) {
              settled = true;
              // 状态码 → 分类统一走 HttpErrorClassifier: 408/425 归 transport、409 归 server,
              // 分类决定能不能自动重试(protocol/auth/http 不重试)。
              let kind: string = HttpErrorClassifier.kindForStatus(code);
              let msg: string = HttpErrorClassifier.messageForStatus(code);
              if (kind === HttpErrorClassifier.KIND_HTTP) {
                let detail: string = AgentLoopService.extractHttpErrorDetail(errorBody);
                if (detail !== '') {
                  msg += ': ' + detail;
                }
              }
              let retryAfterMs: number = RetryAfterParser.parseMs(retryAfterHeader);
              reject(new LoopError(msg, code, kind, retryAfterMs));
            }
            return;
          }
          if (dataEnded && !settled) {
            settleStream();
          }
        }).catch((err: Error) => {
          if (abortSignal.aborted) {
            if (!settled) {
              settled = true;
              resolve();
            }
            return;
          }
          if (!settled) {
            settled = true;
            // 网络层异常(连接失败/超时/DNS 等)归类为 transport, 可自动重试
            reject(new LoopError(HttpTimeouts.describeTransportError(err), 0, 'transport'));
          }
        });
      });
    } catch (e) {
      // 错误/中断前把尚未满 80ms 的文本/思考批次交给 UI
      try {
        flushPending();
      } catch (flushError) {
        // 回调异常不覆盖原始错误
      }
      let err: Error = e as Error;
      if (!abortSignal.aborted) {
        // 已经是分类错误(LoopError)就原样上抛: 网络中断/流截断是 transport, 必须留给
        // runTurnWithRetry 重试。此前这里无条件包成 protocol, 等于把 transport 判成不可重试,
        // 偶发断流会直接终止整个任务(安卓版踩过同一个坑, RetryPolicy 因此从未生效)。
        if (err instanceof LoopError) {
          throw err;
        }
        if (failedMsg === '' && err.message !== undefined) {
          failedMsg = err.message;
        }
        if (failedMsg === '') {
          failedMsg = '请求失败';
        }
        // 流式过程中由协议层报出的失败(内容审查/服务端事件错误等), 重试同样请求无意义
        throw new LoopError(failedMsg, 0, 'protocol');
      }
    } finally {
      // 错误/中断路径也要把参数分片拼回 argsJson: 这些 ToolCallRecord 已经
      // 通过 onToolCalls 进了时间线并可能被存档, 缺最后 200ms 会让参数变成
      // 非法 JSON, 下一轮请求直接 400。
      callAcc.flushArgs(true);
      // 用量记账放在 finally: 成功、失败、用户中断都覆盖; 有 usage 记真实值,
      // 正常结束但网关没回 usage 的只记一次 missing, 方便界面提示"统计可能偏低"。
      try {
        if (sawUsage) {
          UsageMeter.recordSnapshot(config, startTime, result.usage);
        } else if (sawComplete) {
          let missing: UsageSnapshot = new UsageSnapshot();
          missing.missingUsage = 1;
          UsageMeter.recordSnapshot(config, startTime, missing);
        }
      } catch (usageError) {
        // 统计失败不影响聊天
      }
      let idx: number = AgentLoopService.activeRequests.indexOf(httpRequest);
      if (idx >= 0) {
        AgentLoopService.activeRequests.splice(idx, 1);
      }
      try {
        httpRequest.off('dataReceive');
        httpRequest.off('dataEnd');
        httpRequest.destroy();
      } catch (e) {
        // ignore
      }
    }
    // 把最后一个不足 80ms 的批次交给 UI/调用方, 保证返回的 content/reasoning 完整
    flushPending();
    callAcc.flushArgs(true);
    result.toolCalls = AgentLoopService.normalizeCalls(callAcc.calls);
    return result;
  }

  // 中断所有活跃请求(与 ChatService.abort 语义对齐; 多请求并存时统一中止)
  static abort(): void {
    let reqs: http.HttpRequest[] = AgentLoopService.activeRequests;
    for (let i: number = 0; i < reqs.length; i++) {
      let req: http.HttpRequest = reqs[i];
      try {
        req.destroy();
      } catch (e) {
        // ignore
      }
    }
    AgentLoopService.activeRequests = [];
  }

  // 重试时图片被摘掉后补进上下文的说明(不要写得像用户的新指令)
  private static readonly IMAGE_RETRY_DROP_NOTE: string =
    '【视觉输入未送达】上一张图片的请求在传输阶段超时，这张图片已从重试上下文中移除，' +
    '以免继续卡住。工作区原图仍在；如仍需查看，请先确认图片已压到 1MB 以内，' +
    '再重新调用 view_image。';

  // 请求超时后把内联图片从循环历史里摘掉，只留一句说明。
  //
  // 为什么必须这么做(用户报障): view_image 之后那张图会作为 user 多模态消息留在 messages 里;
  // 一旦请求在传输阶段超时, runTurnWithRetry 会把**同一份 base64 图片**重复发送 5 次,
  // 每次都卡在同样的超时上。用户手动停止再发「继续」之所以能恢复, 是因为 imageDataUrl
  // 本来就不持久化, 重新加载历史时图片已经被丢掉了。这里让自动重试走同一条生路。
  // 只改内存里的循环历史; imageDataUrl 从不落盘, 因此不影响会话记录。返回摘掉的图片条数。
  static dropInlineImages(messages: LoopMessage[], note: string): number {
    let count: number = 0;
    for (let i: number = 0; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role !== 'user' || m.imageDataUrl === '') {
        continue;
      }
      m.content = (m.content === '' ? '' : m.content + '\n') + note;
      m.imageDataUrl = '';
      count++;
    }
    return count;
  }

  // 摘要请求读取的是候选快照，不是 live history 的可变别名。runTurn 会为了重试摘掉图片、
  // 为 Files API 回写附件，并在前缀改写后丢弃协议思考状态；任何一项如果发生在原对象上，
  // 摘要失败或取消时就会悄悄改坏仍然有效的会话历史。
  private static cloneAttachmentForSummary(source: Attachment): Attachment {
    let copy: Attachment = new Attachment();
    copy.name = source.name;
    copy.parsedText = source.parsedText;
    copy.type = source.type;
    copy.thumbnail = source.thumbnail;
    copy.dataUrl = source.dataUrl;
    copy.fileId = source.fileId;
    copy.fileUploadTried = source.fileUploadTried;
    return copy;
  }

  private static cloneToolCallForSummary(source: ToolCallRecord): ToolCallRecord {
    let copy: ToolCallRecord = new ToolCallRecord();
    copy.id = source.id;
    copy.name = source.name;
    copy.argsJson = source.argsJson;
    copy.result = source.result;
    copy.isError = source.isError;
    copy.durationMs = source.durationMs;
    copy.meta = source.meta;
    copy.preparing = source.preparing;
    copy.started = source.started;
    copy.timeout = source.timeout;
    copy.cancelled = source.cancelled;
    copy.schemaError = source.schemaError;
    copy.traceId = source.traceId;
    copy.argsChunks = source.argsChunks.slice();
    copy.displaySummary = source.displaySummary;
    copy.displaySummaryKey = source.displaySummaryKey;
    return copy;
  }

  private static cloneLoopMessageForSummary(source: LoopMessage): LoopMessage {
    let copy: LoopMessage = new LoopMessage();
    copy.role = source.role;
    copy.content = source.content;
    let calls: ToolCallRecord[] = [];
    for (let i: number = 0; i < source.toolCalls.length; i++) {
      calls.push(AgentLoopService.cloneToolCallForSummary(source.toolCalls[i]));
    }
    copy.toolCalls = calls;
    copy.imageDataUrl = source.imageDataUrl;
    copy.imageFileId = source.imageFileId;
    copy.imageUrl = source.imageUrl;
    // ArrayBuffer 只读共享；重试时 prepareLoopImages 只会把副本上的引用置空，不改原缓冲区。
    copy.imageBytes = source.imageBytes;
    copy.imageMime = source.imageMime;
    copy.imageName = source.imageName;
    copy.imageUploadTried = source.imageUploadTried;
    copy.imageOrigin = source.imageOrigin === null ? null :
      AgentLoopService.cloneAttachmentForSummary(source.imageOrigin);
    copy.reasoning = source.reasoning;
    copy.thinkingSignature = source.thinkingSignature;
    copy.redactedThinking = source.redactedThinking;
    copy.reasoningItems = source.reasoningItems;
    copy.reasoningFromHistory = source.reasoningFromHistory;
    copy.sourceMessageId = source.sourceMessageId;
    return copy;
  }

  private static cloneLoopMessagesForSummary(messages: LoopMessage[]): LoopMessage[] {
    let copies: LoopMessage[] = [];
    for (let i: number = 0; i < messages.length; i++) {
      copies.push(AgentLoopService.cloneLoopMessageForSummary(messages[i]));
    }
    return copies;
  }

  // 带自动重试的请求执行(对齐 DeepSeek Harness 的 llm-retry):
  // 429/5xx/408/409/425/网络传输/流截断/空响应按指数退避自动重试; 鉴权/协议/参数错误直接上抛。
  // maxRetries 为重试次数上限(不含首次), 退避 500ms 起步、封顶 8s, 附 ±20% 抖动;
  // 服务端 Retry-After 单独封顶 60s(不被 8s 的指数退避截断)。
  static async runTurnWithRetry(config: ApiConfig, messages: LoopMessage[],
    thinkingEnabled: boolean, reasoningEffort: string, webSearchEnabled: boolean,
    callbacks: LoopTurnCallbacks, abortSignal: AbortSignal,
    includeTools: boolean = true,
    maxRetries: number = Constants.WORK_LLM_RETRY_MAX,
    toolOverrides: Record<string, Object>[] | null = null,
    forceJsonMode: boolean = false): Promise<LoopTurnResult> {
    let attempt: number = 0;
    let policy: RetryPolicy = new RetryPolicy(maxRetries, 500, 8000, 0.2,
      ['rate_limit', 'server', 'transport', 'empty']);
    while (true) {
      let turn: LoopTurnResult | null = null;
      let failed: LoopError | null = null;
      try {
        turn = await AgentLoopService.runTurn(config, messages, thinkingEnabled,
          reasoningEffort, webSearchEnabled, callbacks, abortSignal, includeTools,
          toolOverrides, forceJsonMode);
      } catch (e) {
        let err: Error = e as Error;
        if (err instanceof LoopError) {
          failed = err as LoopError;
        } else {
          let msg: string = err.message !== undefined ? err.message : '请求失败';
          failed = new LoopError(msg, 0, 'transport');
        }
      }
      // 空响应(无文本也无工具调用且非用户中断): 按可重试错误处理, 避免整轮循环因此报废
      if (failed === null && turn !== null && turn.content === '' &&
        turn.toolCalls.length === 0 && !abortSignal.aborted) {
        failed = new LoopError('模型返回了空响应', 0, 'empty');
      }
      if (failed === null && turn !== null) {
        return turn;
      }
      if (failed === null) {
        continue;
      }
      if (abortSignal.aborted || !failed.retryable) {
        throw failed;
      }
      let rd = policy.decide(failed.kind, attempt, failed.retryAfterMs, Math.random());
      if (!rd.shouldRetry) {
        throw failed;
      }
      // 图片请求在传输阶段失败后, 重试前先把图片摘掉: 同一份 base64 再发一次大概率
      // 仍卡在同一处; 摘掉后至少能拿到模型回应, 并让它按需重新 view_image。
      // 只对 transport / empty 生效 —— 429/5xx 与图片内容无关, 不该牺牲视觉上下文。
      let reason: string = failed.message;
      if (failed.kind === 'transport' || failed.kind === 'empty') {
        let dropped: number = AgentLoopService.dropInlineImages(
          messages, AgentLoopService.IMAGE_RETRY_DROP_NOTE);
        if (dropped > 0) {
          reason += '；已移除 ' + dropped.toString() + ' 张图片';
        }
      }
      attempt++;
      callbacks.onRetry(attempt, reason);
      await AgentLoopService.retryBackoffMs(rd.delayMs, abortSignal);
      if (abortSignal.aborted) {
        throw failed;
      }
    }
  }

  // @deprecated 退避已迁移到 RetryPolicy + retryBackoffMs, 保留兼容
  private static async retryBackoff(attempt: number, abortSignal: AbortSignal): Promise<void> {
    let base: number = Math.min(500 * Math.pow(2, attempt - 1), 8000);
    await AgentLoopService.retryBackoffMs(base * (0.8 + 0.4 * Math.random()), abortSignal);
  }

  // 按给定毫秒数分片睡眠以便及时感知中断
  private static async retryBackoffMs(delayMs: number, abortSignal: AbortSignal): Promise<void> {
    let deadline: number = Date.now() + delayMs;
    while (Date.now() < deadline) {
      if (abortSignal.aborted) {
        return;
      }
      let slice: number = Math.min(200, deadline - Date.now());
      if (slice <= 0) {
        break;
      }
      await AgentLoopService.sleep(slice);
    }
  }

  private static sleep(ms: number): Promise<void> {
    return new Promise<void>((resolve: () => void) => {
      setTimeout(() => {
        resolve();
      }, ms);
    });
  }

  // 提取结束原因(统一词表: 'max_tokens' 需要粘性收尾; 其余返回空串/非关键值):
  //   completions: choices[0].finish_reason ('length' → max_tokens)
  //   responses:   response.completed/incomplete 事件(response.status)
  //   anthropic:   message_delta.delta.stop_reason ('max_tokens')
  // @deprecated 已迁移到 SSEAdapterFactory, 保留兼容
  private static buildSseAdapter(protocol: string, callAcc: ToolCallAccumulator): SSEProtocolAdapter {
    return SSEAdapterFactory.build(protocol, callAcc, AgentLoopService.extractFinishReason);
  }

  private static extractFinishReason(protocol: string, sseData: string): string {
    try {
      if (protocol === 'anthropic') {
        if (sseData.indexOf('"stop_reason"') === -1) {
          return '';
        }
        let json: Object = JSON.parse(sseData);
        if (typeof json !== 'object' || json === null) {
          return '';
        }
        let rec: Record<string, Object> = json as Record<string, Object>;
        let type: Object = rec['type'];
        if (typeof type !== 'string' || (type as string) !== 'message_delta') {
          return '';
        }
        let delta: Object | undefined = rec['delta'];
        if (typeof delta !== 'object' || delta === null) {
          return '';
        }
        let stop: Object = (delta as Record<string, Object>)['stop_reason'];
        if (typeof stop === 'string' && (stop as string) === 'max_tokens') {
          return 'max_tokens';
        }
        return '';
      }
      if (protocol === 'responses') {
        if (sseData.indexOf('response.completed') === -1 &&
          sseData.indexOf('response.incomplete') === -1) {
          return '';
        }
        let json: Object = JSON.parse(sseData);
        if (typeof json !== 'object' || json === null) {
          return '';
        }
        let rec: Record<string, Object> = json as Record<string, Object>;
        let type: Object = rec['type'];
        let typeStr: string = typeof type === 'string' ? type as string : '';
        if (typeStr === 'response.incomplete') {
          return 'max_tokens';
        }
        if (typeStr !== 'response.completed') {
          return '';
        }
        let resp: Object | undefined = rec['response'];
        if (typeof resp !== 'object' || resp === null) {
          return '';
        }
        // status 为 'incomplete' 且 reason 含 max_output_tokens 也按 max_tokens 处理
        let status: Object = (resp as Record<string, Object>)['status'];
        if (typeof status === 'string' && (status as string) === 'incomplete') {
          return 'max_tokens';
        }
        return '';
      }
      // completions
      if (sseData.indexOf('finish_reason') === -1) {
        return '';
      }
      let json2: Object = JSON.parse(sseData);
      if (typeof json2 !== 'object' || json2 === null) {
        return '';
      }
      let choices: Object = (json2 as Record<string, Object>)['choices'];
      if (!(choices instanceof Array) || choices.length === 0) {
        return '';
      }
      let first: Object = choices[0];
      if (typeof first !== 'object' || first === null) {
        return '';
      }
      let finish: Object = (first as Record<string, Object>)['finish_reason'];
      if (typeof finish === 'string') {
        let fr: string = finish as string;
        if (fr === 'length') {
          return 'max_tokens';
        }
        return fr;
      }
      return '';
    } catch (e) {
      return '';
    }
  }

  // 从非 2xx 响应体提取服务端错误详情(兼容 {error:{message}} 与 {error:"..."} 两种形态)
  private static extractHttpErrorDetail(body: string): string {
    let trimmed: string = body.trim();
    if (trimmed === '') {
      return '';
    }
    try {
      let parsed: Object = JSON.parse(trimmed);
      if (typeof parsed !== 'object' || parsed === null) {
        return '';
      }
      let errField: Object = (parsed as Record<string, Object>)['error'];
      let detail: string = '';
      if (typeof errField === 'string') {
        detail = errField as string;
      } else if (typeof errField === 'object' && errField !== null) {
        let msg: Object = (errField as Record<string, Object>)['message'];
        if (typeof msg === 'string') {
          detail = msg as string;
        }
      }
      if (detail.length > 300) {
        detail = detail.substring(0, 300) + '…';
      }
      return detail;
    } catch (e) {
      return '';
    }
  }

  // 上下文压缩: 让模型把早期执行历史汇总为状态摘要。
  // 关键设计(对齐 DeepSeek Harness 的 buildSummarizationInput): 摘要请求复用真实请求的
  // 完整前缀(静态系统提示词 + 相同工具定义 + 相同历史消息), 仅在末尾追加压缩指令——
  // 对模型侧 KV 缓存而言这是上一个请求的延续而非冷启动, 前缀部分按缓存命中计价。
  // toolOverrides 必须由调用方传**该模式实际下发的工具面**(交互模式传入裁剪后的定义),
  // 否则工具定义与上一请求不一致, 这段前缀的缓存全部作废。
  static async summarizeHistory(config: ApiConfig, messages: LoopMessage[],
    thinkingEnabled: boolean, reasoningEffort: string, webSearchEnabled: boolean,
    abortSignal: AbortSignal,
    toolOverrides: Record<string, Object>[] | null = null): Promise<CompactionSummaryResult> {
    // 摘要请求只能读取不可变候选快照。深拷贝是失败原子性的基础：重试摘图、附件回写与
    // 协议思考状态清理都发生在副本上，绝不可能污染仍需保持原样的 live history。
    let history: LoopMessage[] = AgentLoopService.cloneLoopMessagesForSummary(messages);
    let drops: number = 0;
    let modelAttempts: number = 0;
    let promptTokens: number = 0;
    let outputTokens: number = 0;
    let cacheHitTokens: number = 0;
    let cacheWriteTokens: number = 0;
    let costUsd: number = 0;
    let costCny: number = 0;
    let correction: string = '';
    while (true) {
      let input: LoopMessage[] = history.slice();
      input.push(LoopMessage.user(CompactionSummaryContract.instruction(correction)));
      modelAttempts++;
      let callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
      callbacks.onRetry = (_attempt: number, _reason: string): void => {
        // runTurnWithRetry 内部的网络重试同样是一次真实模型请求，计入摘要模型尝试数。
        modelAttempts++;
      };
      try {
        let turn: LoopTurnResult = await AgentLoopService.runTurnWithRetry(
          config, input, thinkingEnabled, reasoningEffort, webSearchEnabled, callbacks, abortSignal,
          true, 2, toolOverrides);
        promptTokens += turn.usage.totalInput();
        outputTokens += turn.usage.output;
        cacheHitTokens += turn.usage.inputHit;
        cacheWriteTokens += turn.usage.cacheWrite;
        costUsd += turn.usage.costUsd;
        costCny += turn.usage.costCny;
        let result: CompactionSummaryResult = CompactionSummaryContract.validateOutput(
          turn.content, turn.finishReason, turn.toolCalls.length);
        result.modelAttempts = modelAttempts;
        result.droppedInputMessages = drops;
        result.promptTokens = promptTokens;
        result.outputTokens = outputTokens;
        result.cacheHitTokens = cacheHitTokens;
        result.cacheWriteTokens = cacheWriteTokens;
        result.costUsd = costUsd;
        result.costCny = costCny;
        return result;
      } catch (e) {
        let err: Error = e as Error;
        let overflow: boolean = err instanceof LoopError && (err as LoopError).isContextOverflow();
        // 摘要请求自带完整历史前缀, 历史本身已超窗口时它也会超限。对齐 Codex 的压缩重试:
        // 丢掉最旧的一条非 system 消息后继续压缩(仍由模型产出摘要), 而不是直接回退整条裁剪。
        if (!overflow || abortSignal.aborted || history.length <= 2 ||
          drops >= Constants.WORK_COMPACT_OVERFLOW_MAX_DROPS) {
          let failure: CompactionSummaryResult = CompactionSummaryResult.failure(
            abortSignal.aborted ? 'cancelled' : (overflow ? 'input_overflow' : 'request_failed'),
            abortSignal.aborted ? '上下文压缩已取消' :
              (err.message !== undefined && err.message !== '' ? err.message : '摘要请求失败'));
          failure.modelAttempts = modelAttempts;
          failure.droppedInputMessages = drops;
          failure.promptTokens = promptTokens;
          failure.outputTokens = outputTokens;
          failure.cacheHitTokens = cacheHitTokens;
          failure.cacheWriteTokens = cacheWriteTokens;
          failure.costUsd = costUsd;
          failure.costCny = costCny;
          return failure;
        }
        // 保留系统前缀，只移除最旧一条非 system 输入。真实压缩请求遇到溢出的唯一自救方式
        // 是缩小待总结输入，不能改走固定字数截尾。
        let removeAt: number = -1;
        for (let i: number = 0; i < history.length; i++) {
          if (history[i].role !== 'system') {
            removeAt = i;
            break;
          }
        }
        if (removeAt < 0) {
          let failure: CompactionSummaryResult = CompactionSummaryResult.failure(
            'input_overflow', '摘要输入没有可丢弃的非系统消息，仍无法装入模型窗口');
          failure.modelAttempts = modelAttempts;
          failure.droppedInputMessages = drops;
          return failure;
        }
        history.splice(removeAt, 1);
        // 丢掉了早期消息，后续思考块的前缀已改变，不能继续携带旧签名或 reasoning item。
        LoopMessage.discardBoundReasoningStates(history);
        drops++;
        correction = '此前的摘要请求因输入超出模型窗口，已省略最旧的 ' + drops.toString() +
          ' 条输入后重试。请只依据仍可见的输入完整产出六节交接单；无法确认的事实明确写为“未验证”，' +
          '不得猜测，也不能省略任何仍有效的约束、证据或下一步。';
      }
    }
  }

  // 会话标题生成(对齐 DeepSeek Harness 的 session-title): 独立小请求, 不带工具,
  // 与任务循环完全隔离(不污染主循环的请求前缀, 不影响 KV 缓存)。
  // 失败静默返回空串 —— 标题是纯增强, 不值得为之报错。
  static async generateSessionTitle(config: ApiConfig, userText: string,
    assistantText: string): Promise<string> {
    try {
      let messages: LoopMessage[] = [];
      messages.push(LoopMessage.system(
        '你是会话标题生成器。根据用户请求与助手的回答, 生成一个不超过 12 个字的会话标题,' +
        '概括任务主题。要求: 只输出标题本身, 不要引号/句号/前后缀, 不要动词开头的句子,' +
        '保留关键名词。'));
      let snippetUser: string = userText.length > 600 ? userText.substring(0, 600) : userText;
      // 交互模式的回答主体是界面程序, 直接截前 600 字会全是 root = Card(...) —— 先抽成可读摘要
      let assistantPlain: string = GuncatUiParts.plainSummary(assistantText).trim();
      if (assistantPlain === '') {
        assistantPlain = assistantText;
      }
      let snippetAssistant: string =
        assistantPlain.length > 600 ? assistantPlain.substring(0, 600) : assistantPlain;
      messages.push(LoopMessage.user('用户请求: ' + snippetUser +
        '\n\n助手回答(节选): ' + snippetAssistant));
      let abort: AbortSignal = new AbortSignal();
      let callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
      let turn: LoopTurnResult = await AgentLoopService.runTurn(
        config, messages, false, 'low', false, callbacks, abort, false);
      let title: string = turn.content.trim()
        .replace(/^["'「『《\s]+/, '')
        .replace(/["'」』》\s。.]+$/, '');
      if (title.length > 20) {
        title = title.substring(0, 20);
      }
      return title;
    } catch (e) {
      return '';
    }
  }

  // ===== 交互模式: 界面程序(guncat-ui lang) =====
  //
  // 与旧实现的关键区别: 不再用 JSON Output 模式要一份 JSON, 而是让模型直接输出
  // guncat-ui lang 程序。原因:
  //   1. 语言是**按行语句**, 输出被截断时只有最后一条没写完的语句会丢, 已写完的全部可渲染;
  //   2. response_format=json_object 会把模型逼进"一个 JSON 对象"的思维, 反而写不出多语句结构;
  //   3. 同一个语法既用于主回答也用于补救请求, 只有一套契约需要维护。
  static readonly UI_REPAIR_MAX_TOKENS: number = 4000;

  // 交互模式专用: 单独请求一份界面程序, 用于主回答没有产出可渲染界面时的补救。
  // 返回界面程序源码; 失败返回空串(调用方回落到原文渲染)。
  static async generateUiProgram(config: ApiConfig, messages: LoopMessage[],
    abortSignal: AbortSignal): Promise<string> {
    let input: LoopMessage[] = [];
    input.push(LoopMessage.system(GuncatUiPrompt.REPAIR_SYSTEM + '\n\n' +
      GuncatUiLibrary.promptSection()));
    // 复用主循环的最近上下文(仅文本), 让补救请求知道"上一条回答/工具结果"是什么
    let kept: LoopMessage[] = [];
    for (let i: number = 1; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role === 'system' || m.content === '') {
        continue;
      }
      kept.push(m);
    }
    if (kept.length > 6) {
      kept = kept.slice(kept.length - 6);
    }
    for (let i: number = 0; i < kept.length; i++) {
      input.push(kept[i]);
    }
    input.push(LoopMessage.user(GuncatUiPrompt.REPAIR_INSTRUCTION));
    let callbacks: LoopTurnCallbacks = new LoopTurnCallbacks();
    let turn: LoopTurnResult = await AgentLoopService.runTurnWithRetry(
      config, input, false, 'low', false, callbacks, abortSignal,
      false, 1, null, false);
    let text: string = turn.content.trim();
    if (text === '') {
      return '';
    }
    // 模型可能仍套了围栏: 取第一段界面围栏(或整段)
    let programs: string[] = GuncatUiFences.extractPrograms(text);
    let body: string = programs.length > 0 ? programs[0] : text;
    if (!AgentLoopService.isUsableProgram(body)) {
      return '';
    }
    return body.trim();
  }

  // 程序是否可用: 能解析出根节点, 且至少有一个可渲染的元素
  static isUsableProgram(body: string): boolean {
    if (body === null || body === undefined || body.trim() === '') {
      return false;
    }
    let program = GuncatUiLang.parse(body);
    if (program.root === null) {
      return false;
    }
    return UiNode.hasContent(program.root);
  }

  // 截图前的兜底补全: 缺名字的调用记录不送回(避免协议校验失败), 空 argsJson 填 '{}'
  private static normalizeCalls(callAcc: ToolCallRecord[]): ToolCallRecord[] {
    let out: ToolCallRecord[] = [];
    for (let i: number = 0; i < callAcc.length; i++) {
      let call: ToolCallRecord = callAcc[i];
      if (call.name === '') {
        continue;
      }
      if (call.id === '') {
        call.id = genToolCallId();
      }
      if (call.argsJson.trim() === '') {
        call.argsJson = '{}';
      }
      out.push(call);
    }
    return out;
  }

  // ===== 协议请求体构建 =====

  // openai Chat Completions: assistant(tool_calls) + role:'tool'
  private static buildCompletionsBody(config: ApiConfig, messages: LoopMessage[],
    tools: Record<string, Object>[], thinkingEnabled: boolean, reasoningEffort: string,
    webSearchEnabled: boolean, jsonMode: boolean = false): Record<string, Object> {
    let msgs: Record<string, Object>[] = [];
    let systemText: string = messages.length > 0 ? messages[0].content : '';
    if (messages.length > 0 && messages[0].role === 'system' && systemText !== '') {
      msgs.push({ role: 'system', content: systemText });
    }
    for (let i: number = 0; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role === 'user') {
        if (m.hasImage()) {
          // 携带图片的多模态用户消息: Files API file_id 优先, 其次公网 URL, 最后 base64 data URL
          let parts: Record<string, Object>[] = [];
          if (m.content !== '') {
            parts.push({ type: 'text', text: m.content });
          }
          if (m.imageFileId !== '') {
            parts.push({ type: 'file', file_id: m.imageFileId });
          } else {
            let imageUrl: string = m.imageUrl !== '' ? m.imageUrl : m.imageDataUrl;
            if (imageUrl !== '') {
              parts.push({ type: 'image_url', image_url: { url: imageUrl } });
            }
          }
          msgs.push({ role: 'user', content: parts });
        } else {
          msgs.push({ role: 'user', content: m.content });
        }
      } else if (m.role === 'assistant') {
        if (m.toolCalls.length > 0) {
          let callArr: Record<string, Object>[] = [];
          for (let c: number = 0; c < m.toolCalls.length; c++) {
            let call: ToolCallRecord = m.toolCalls[c];
            callArr.push({
              id: call.id,
              type: 'function',
              function: { name: call.name, arguments: call.argsJson === '' ? '{}' : call.argsJson }
            });
          }
          let assistantMsg: Record<string, Object> = {
            role: 'assistant',
            content: m.content === '' ? null : m.content,
            tool_calls: callArr
          };
          // 历史 assistant 的 reasoning_content 一律回传: 带 tools 时是 DeepSeek 的硬要求
          // (缺了会 400), 不带 tools 时服务端会自动忽略, 带上无害。
          if (m.reasoning !== '') {
            assistantMsg['reasoning_content'] = m.reasoning;
          }
          msgs.push(assistantMsg);
          for (let c: number = 0; c < m.toolCalls.length; c++) {
            let call: ToolCallRecord = m.toolCalls[c];
            msgs.push({ role: 'tool', tool_call_id: call.id, content: call.result });
          }
        } else if (m.content !== '' || m.reasoning !== '') {
          let assistantMsg: Record<string, Object> = { role: 'assistant', content: m.content };
          if (m.reasoning !== '') {
            assistantMsg['reasoning_content'] = m.reasoning;
          }
          msgs.push(assistantMsg);
        }
      }
    }
    let body: Record<string, Object> = {
      model: config.model,
      messages: msgs,
      stream: true,
      // 与 ChatService 同口径: 让兼容端点返回最后一块 usage
      stream_options: { include_usage: true }
    };
    let finalTools: Record<string, Object>[] = ToolDefAdapter.completionsTools(tools);
    if (webSearchEnabled) {
      // 服务端联网搜索工具与客户端函数工具并存(与 ChatService 行为一致)
      finalTools.push({ type: 'web_search' });
    }
    if (finalTools.length > 0) {
      body['tools'] = finalTools;
      body['tool_choice'] = 'auto';
    }
    if (config.temperature !== null) {
      body['temperature'] = config.temperature;
    }
    if (config.topP !== null) {
      body['top_p'] = config.topP;
    }
    if (config.maxTokens !== null) {
      body['max_tokens'] = config.maxTokens;
    } else if (jsonMode) {
      // JSON 输出模式: 未显式配置上限时给一个够用的默认值, 避免界面 JSON 被截断
      body['max_tokens'] = Constants.DEFAULT_JSON_OUTPUT_TOKENS;
    }
    // 结构化 JSON 输出(DeepSeek / OpenAI 兼容: response_format={'type':'json_object'})。
    // 官方要求提示词里出现 json 字样并给出期望格式样例, UI_JSON_INSTRUCTION 已满足。
    if (jsonMode) {
      body['response_format'] = { 'type': 'json_object' };
    }
    AgentLoopService.mergeExtraBody(body, config.extraBody);
    // 深度思考开关(OpenAI 兼容格式): thinking.type 控制开关, reasoning_effort 强度可选 max/high/low
    body['thinking'] = { type: thinkingEnabled ? 'enabled' : 'disabled' };
    if (thinkingEnabled) {
      body['reasoning_effort'] = reasoningEffort;
    }
    return body;
  }

  // openai Responses: reasoning? + function_call / function_call_output 输入项
  // Responses 没有 reasoning_content 字段, 思考必须以 reasoning input item 回传:
  // 优先用服务端下发的原始 item(OpenAI 带 id/encrypted_content), 兼容端点(DeepSeek)支持明文 content。
  private static buildResponsesBody(config: ApiConfig, messages: LoopMessage[],
    tools: Record<string, Object>[], thinkingEnabled: boolean, reasoningEffort: string,
    webSearchEnabled: boolean, jsonMode: boolean = false): Record<string, Object> {
    let input: Record<string, Object>[] = [];
    let allowPlainReasoning: boolean = !LLMProtocol.isOfficialOpenAI(config.baseUrl);
    let systemText: string = messages.length > 0 ? messages[0].content : '';
    for (let i: number = 0; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role === 'system') {
        continue;
      }
      if (m.role === 'user') {
        if (m.hasImage()) {
          let parts: Record<string, Object>[] = [];
          if (m.content !== '') {
            parts.push({ type: 'input_text', text: m.content });
          }
          if (m.imageFileId !== '') {
            // Responses: file_id 与 image_url 互斥, 传 file_id 时 detail 被忽略
            parts.push({ type: 'input_image', file_id: m.imageFileId });
          } else {
            let imageUrl: string = m.imageUrl !== '' ? m.imageUrl : m.imageDataUrl;
            if (imageUrl !== '') {
              parts.push({ type: 'input_image', image_url: imageUrl });
            }
          }
          input.push({ role: 'user', content: parts });
        } else {
          input.push({ role: 'user', content: m.content });
        }
      } else if (m.role === 'assistant') {
        // reasoning item 必须紧邻其 assistant 消息之前(DeepSeek 会把明文 content 归并进该消息)
        let reasoningItems: Record<string, Object>[] = responsesReasoningItems(
          m.reasoningItems, m.reasoning, allowPlainReasoning);
        for (let r: number = 0; r < reasoningItems.length; r++) {
          input.push(reasoningItems[r]);
        }
        if (m.content !== '') {
          input.push({
            role: 'assistant',
            content: [{ type: 'output_text', text: m.content }]
          });
        }
        for (let c: number = 0; c < m.toolCalls.length; c++) {
          let call: ToolCallRecord = m.toolCalls[c];
          input.push({
            type: 'function_call',
            call_id: call.id,
            name: call.name,
            arguments: call.argsJson === '' ? '{}' : call.argsJson
          });
        }
        for (let c: number = 0; c < m.toolCalls.length; c++) {
          let call: ToolCallRecord = m.toolCalls[c];
          input.push({ type: 'function_call_output', call_id: call.id, output: call.result });
        }
      }
    }
    let finalTools: Record<string, Object>[] = ToolDefAdapter.responsesTools(tools);
    if (webSearchEnabled) {
      finalTools.push({ type: 'web_search' });
    }
    let body: Record<string, Object> = {
      model: config.model,
      input: input,
      stream: true,
      store: false,
      // 无状态模式(store:false): 需要 encrypted reasoning item 才能在下一轮回传思考。
      // DeepSeek 不支持 include(文档说明静默忽略), 兼容端点不受影响。
      include: ['reasoning.encrypted_content']
    };
    if (finalTools.length > 0) {
      body['tools'] = finalTools;
      body['tool_choice'] = 'auto';
    }
    if (systemText !== '') {
      body['instructions'] = systemText;
    }
    if (config.temperature !== null) {
      body['temperature'] = config.temperature;
    }
    if (config.topP !== null) {
      body['top_p'] = config.topP;
    }
    if (config.maxTokens !== null) {
      body['max_output_tokens'] = config.maxTokens;
    } else if (jsonMode) {
      body['max_output_tokens'] = Constants.DEFAULT_JSON_OUTPUT_TOKENS;
    }
    // 结构化 JSON 输出(Responses: text.format)
    if (jsonMode) {
      body['text'] = { format: { type: 'json_object' } };
    }
    AgentLoopService.mergeExtraBody(body, config.extraBody);
    body['reasoning'] = { effort: thinkingEnabled ? reasoningEffort : 'none' };
    return body;
  }

  // anthropic: assistant(tool_use blocks) + user(tool_result blocks)
  private static buildAnthropicBody(config: ApiConfig, messages: LoopMessage[],
    tools: Record<string, Object>[], thinkingEnabled: boolean, reasoningEffort: string,
    webSearchEnabled: boolean): Record<string, Object> {
    let msgs: Record<string, Object>[] = [];
    let systemText: string = messages.length > 0 ? messages[0].content : '';
    for (let i: number = 0; i < messages.length; i++) {
      let m: LoopMessage = messages[i];
      if (m.role === 'system') {
        continue;
      }
      if (m.role === 'user') {
        if (m.hasImage()) {
          let blocks: Object[] = [];
          if (m.content !== '') {
            blocks.push({ type: 'text', text: m.content });
          }
          if (m.imageFileId !== '') {
            // Anthropic Messages: source.type = file, 需请求头 anthropic-beta: files-api-2025-04-14
            blocks.push({
              type: 'image',
              source: { type: 'file', file_id: m.imageFileId }
            });
          } else if (m.imageUrl !== '') {
            // 公网图片 URL 直传, 由模型服务端下载读取
            blocks.push({
              type: 'image',
              source: { type: 'url', url: m.imageUrl }
            });
          } else {
            let dm: string[] = AgentLoopService.splitDataUrl(m.imageDataUrl);
            if (dm[1] !== '') {
              blocks.push({
                type: 'image',
                source: { type: 'base64', media_type: dm[0], data: dm[1] }
              });
            }
          }
          AgentLoopService.appendAnthropicBlocks(msgs, 'user', blocks);
        } else {
          AgentLoopService.appendAnthropicText(msgs, 'user', m.content);
        }
      } else if (m.role === 'assistant') {
        // 思考块必须置于 assistant 内容首位; 历史轮次同样回传(跨轮次思考记忆), 有签名就带上。
        // 官方 API 对无签名的历史 thinking 块会拒绝, 兼容端点(DeepSeek/Opencode)照常回传。
        let allowUnsignedHistory: boolean = !LLMProtocol.isOfficialAnthropic(config.baseUrl);
        let thinking: Object[] =
          AgentLoopService.anthropicThinkingBlocks(m, thinkingEnabled, allowUnsignedHistory);
        if (m.toolCalls.length > 0) {
          let blocks: Object[] = thinking.slice();
          if (m.content !== '') {
            blocks.push({ type: 'text', text: m.content });
          }
          for (let c: number = 0; c < m.toolCalls.length; c++) {
            let call: ToolCallRecord = m.toolCalls[c];
            blocks.push({
              type: 'tool_use',
              id: call.id,
              name: call.name,
              input: AgentLoopService.parseArgsObject(call.argsJson)
            });
          }
          AgentLoopService.appendAnthropicBlocks(msgs, 'assistant', blocks);
          let results: Object[] = [];
          for (let c: number = 0; c < m.toolCalls.length; c++) {
            let call: ToolCallRecord = m.toolCalls[c];
            results.push({
              type: 'tool_result',
              tool_use_id: call.id,
              content: call.result
            });
          }
          AgentLoopService.appendAnthropicBlocks(msgs, 'user', results);
        } else if (m.content !== '' || thinking.length > 0) {
          if (thinking.length > 0) {
            let blocks: Object[] = thinking.slice();
            if (m.content !== '') {
              blocks.push({ type: 'text', text: m.content });
            }
            AgentLoopService.appendAnthropicBlocks(msgs, 'assistant', blocks);
          } else {
            AgentLoopService.appendAnthropicText(msgs, 'assistant', m.content);
          }
        }
      }
    }
    // 未配置时默认 128K(与聊天模式一致); 顶满由粘性收尾提示续跑
    let maxTokens: number = config.maxTokens !== null ?
      config.maxTokens : Constants.DEFAULT_MAX_OUTPUT_TOKENS;
    let finalTools: Record<string, Object>[] = ToolDefAdapter.anthropicTools(tools);
    if (webSearchEnabled) {
      let searchTool: Record<string, Object> = {
        type: 'web_search_20250305',
        name: 'web_search',
        max_uses: 5
      };
      finalTools.push(searchTool);
    }
    let body: Record<string, Object> = {
      model: config.model,
      messages: msgs,
      stream: true,
      max_tokens: maxTokens
    };
    if (finalTools.length > 0) {
      body['tools'] = finalTools;
    }
    if (systemText !== '') {
      body['system'] = systemText;
    }
    if (config.temperature !== null) {
      body['temperature'] = config.temperature;
    }
    if (config.topP !== null) {
      body['top_p'] = config.topP;
    }
    AgentLoopService.mergeExtraBody(body, config.extraBody);
    // 深度思考开关(Anthropic 兼容格式): thinking.type 控制开关, output_config.effort 强度可选 max/high/low
    body['thinking'] = { type: thinkingEnabled ? 'enabled' : 'disabled' };
    if (thinkingEnabled) {
      body['output_config'] = { effort: reasoningEffort };
    }
    return body;
  }

  // @deprecated 工具形态转换已迁移到 ToolDefAdapter, 保留兼容
  private static completionsTools(tools: Record<string, Object>[]): Record<string, Object>[] {
    let out: Record<string, Object>[] = [];
    for (let i: number = 0; i < tools.length; i++) {
      let def: Record<string, Object> = tools[i];
      out.push({
        type: 'function',
        function: {
          name: def['name'],
          description: def['description'],
          parameters: def['parameters']
        }
      });
    }
    return out;
  }

  // @deprecated 工具形态转换已迁移到 ToolDefAdapter, 保留兼容
  private static responsesTools(tools: Record<string, Object>[]): Record<string, Object>[] {
    let out: Record<string, Object>[] = [];
    for (let i: number = 0; i < tools.length; i++) {
      let def: Record<string, Object> = tools[i];
      out.push({
        type: 'function',
        name: def['name'],
        description: def['description'],
        parameters: def['parameters']
      });
    }
    return out;
  }

  // @deprecated 工具形态转换已迁移到 ToolDefAdapter, 保留兼容
  private static anthropicTools(tools: Record<string, Object>[]): Record<string, Object>[] {
    let out: Record<string, Object>[] = [];
    for (let i: number = 0; i < tools.length; i++) {
      let def: Record<string, Object> = tools[i];
      out.push({
        name: def['name'],
        description: def['description'],
        input_schema: def['parameters']
      });
    }
    return out;
  }

  // Anthropic 思考回传块(assistant 消息的首位块): 思考模式开启且确有思考内容时生成。
  // 三种协议对"思维链回传"的要求不同:
  //   - OpenAI Chat Completions: 同级的 reasoning_content 纯文本字段;
  //   - Anthropic Messages: thinking 内容块 + 服务端签发的 signature(改动会 400);
  //   - OpenAI Responses: 只能回传 reasoning output item, 没有纯文本字段。
  // 历史消息同样回传(跨轮次思考记忆), 有签名就带上。官方 API 对无签名的历史 thinking 块
  // 会拒绝, 因此只对官方端点跳过"历史 + 无签名"组合; 兼容端点(DeepSeek/Opencode)照常回传。
  private static anthropicThinkingBlocks(m: LoopMessage, thinkingEnabled: boolean,
    allowUnsignedHistory: boolean): Object[] {
    let blocks: Object[] = [];
    if (!thinkingEnabled) {
      return blocks;
    }
    if (m.redactedThinking !== '') {
      blocks.push({ type: 'redacted_thinking', data: m.redactedThinking });
      return blocks;
    }
    if (m.reasoning === '') {
      return blocks;
    }
    if (m.thinkingSignature === '' && m.reasoningFromHistory && !allowUnsignedHistory) {
      return blocks;
    }
    let block: Record<string, Object> = { type: 'thinking', thinking: m.reasoning };
    if (m.thinkingSignature !== '') {
      block['signature'] = m.thinkingSignature;
    }
    blocks.push(block);
    return blocks;
  }

  // data:image/png;base64,XXXX → ['image/png', 'XXXX']
  private static splitDataUrl(dataUrl: string): string[] {
    let comma: number = dataUrl.indexOf(';base64,');
    if (comma < 0) {
      return ['', ''];
    }
    let mime: string = dataUrl.substring(5, comma);
    let data: string = dataUrl.substring(comma + 8);
    return [mime, data];
  }

  // 相邻同角色文本合并(Anthropic 要求消息角色交替)
  private static appendAnthropicText(msgs: Record<string, Object>[], role: string, content: string): void {
    let last: Record<string, Object> | null = msgs.length > 0 ? msgs[msgs.length - 1] : null;
    if (last !== null) {
      let lastRole: Object = last['role'];
      if (typeof lastRole === 'string' && (lastRole as string) === role) {
        let prev: Object = last['content'];
        if (typeof prev === 'string') {
          last['content'] = (prev as string) + '\n\n' + content;
          return;
        }
        if (prev instanceof Array) {
          (prev as Object[]).push({ type: 'text', text: content });
          return;
        }
      }
    }
    msgs.push({ role: role, content: content });
  }

  private static appendAnthropicBlocks(msgs: Record<string, Object>[], role: string, blocks: Object[]): void {
    let last: Record<string, Object> | null = msgs.length > 0 ? msgs[msgs.length - 1] : null;
    if (last !== null) {
      let lastRole: Object = last['role'];
      if (typeof lastRole === 'string' && (lastRole as string) === role) {
        let prev: Object = last['content'];
        if (prev instanceof Array) {
          let prevArr: Object[] = prev as Object[];
          for (let i: number = 0; i < blocks.length; i++) {
            prevArr.push(blocks[i]);
          }
          return;
        }
        if (typeof prev === 'string') {
          let merged: Object[] = [{ type: 'text', text: prev as string }];
          for (let i: number = 0; i < blocks.length; i++) {
            merged.push(blocks[i]);
          }
          last['content'] = merged;
          return;
        }
      }
    }
    msgs.push({ role: role, content: blocks });
  }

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

  private static mergeExtraBody(body: Record<string, Object>, extraBody: string): void {
    if (extraBody === '') {
      return;
    }
    try {
      let extra: Object = JSON.parse(extraBody);
      if (typeof extra === 'object' && extra !== null && !(extra instanceof Array)) {
        let rec: Record<string, Object> = extra as Record<string, Object>;
        let keys: string[] = Object.keys(rec);
        for (let i: number = 0; i < keys.length; i++) {
          body[keys[i]] = rec[keys[i]];
        }
      }
    } catch (e) {
      // ignore
    }
  }

  // ===== 工作模式系统提示词与运行时快照 =====

  // 缓存设计(对齐 DeepSeek Harness 的 PromptContext 机制):
  // 系统提示词必须 100% 静态且逐字节稳定——日期、工作区文件树、任务清单等易变内容
  // 一律不进入系统提示词, 而是通过 buildRuntimeSnapshot 以用户消息追加到历史末尾,
  // 且仅在内容变化时追加。这样任何一轮之后, 前缀(系统提示词+全部历史)保持逐字节一致,
  // 模型侧 KV 缓存可以直接命中; 只有真正变化的那一小段(新快照)需要重新计算。
  private static cachedWorkPrompt: string = '';
  // 最近一次 System Prompt 的 token 预算估算(供 turn_start 事件与 A/B 对照)
  static lastPromptBudget: PromptBudgetSnapshot | null = null;
  static lastProtocol: string = '';

  static buildWorkSystemPrompt(): string {
    if (AgentLoopService.cachedWorkPrompt !== '') {
      return AgentLoopService.cachedWorkPrompt;
    }
    let skillsSection: string = WorkSkillService.promptSectionWithMode(Constants.WORK_PROMPT_SKILL_DIRECTORY_MODE);
    // 动态工具目录: 静态手写清单未覆盖的新增/插件工具自动追加, 保证工具面永远对模型可见
    let defs: Record<string, Object>[] = WorkFileService.toolRegistryDefs();
    let staticDir: string = PromptBuilder.toolsDirectory();
    let missing: string[] = PromptBuilder.missingToolNames(staticDir, defs);
    let extraTools: string = missing.length > 0 ?
      PromptBuilder.buildToolDirectory(
        PromptBuilder.defsByNames(defs, missing)) : '';
    if (Constants.WORK_PROMPT_TOOL_DIRECTORY_MODE === 'dynamic_only') {
      // A/B: 完全使用自动生成的工具目录(全量), 不携带静态手写目录
      extraTools = PromptBuilder.buildToolDirectory(defs);
      AgentLoopService.cachedWorkPrompt = PromptBuilder.buildWithToolDirectoryMode(
        skillsSection, staticDir, extraTools, 'dynamic_only');
    } else {
      AgentLoopService.cachedWorkPrompt = PromptBuilder.build(skillsSection, extraTools);
    }
    AgentLoopService.lastPromptBudget = PromptBudget.fromPrompt(AgentLoopService.cachedWorkPrompt);
    return AgentLoopService.cachedWorkPrompt;
  }

  // ===== 交互模式 (Intelligent UI) 系统提示词 =====
  // 与工作模式的区别**不只是**「交付形态」: 工具面与沙箱工作区照旧共享, 但**行为纪律相反**。
  // 工作模式的提示词是「多轮工具循环 + 长程交付」的(建清单/先加载技能/反复核验/落盘成文),
  // 那套纪律放进交互模式会直接变成一串无用工具调用 —— 交互模式要的是"一句话进来, 一张界面出去"。
  //
  // 能力调度(档位)分层: 提示词由 InteractiveTierPrompt 统一组装, 顺序固定为
  //   档位声明(轻简=原 interactivePrime / 其余档=档位头) + 界面语言契约(含档位丰富度口径)
  //   + 档位主体(rawfile/interactive-tier-*.md, 轻简档没有) + 环境工具底座 + 交付形态职责。
  // 轻简档的组装结果与旧的四段组装逐字节一致(见 InteractiveTierPrompt.segments 的断言),
  // 所以"轻简 = 直接复用现有交互模式提示词"是事实而不是承诺。
  // 同样保持 100% 静态 + 进程内按档位缓存, 以维持相邻轮次的 KV 缓存前缀一致。
  private static cachedInteractivePrompts: Record<string, string> = {};

  static buildInteractiveSystemPrompt(tierId: string = InteractiveTiers.DEFAULT_ID): string {
    let tier: string = InteractiveTiers.normalize(tierId);
    let cached: string | undefined = AgentLoopService.cachedInteractivePrompts[tier];
    if (cached !== undefined && cached !== '') {
      return cached;
    }
    let body: string = InteractiveTierPrompts.body(tier);
    if (!InteractiveTiers.isLite(tier) && body.trim() === '') {
      // 档位主体没加载成功(缺文件/读取失败) → 回退轻简档, 绝不交付一份没有业务主体的空壳档位提示词。
      // 不写缓存: 下一次(比如热重载后)还能重新尝试真正的档位。
      return AgentLoopService.buildInteractiveSystemPrompt(InteractiveTiers.LITE_ID);
    }
    let skillsSection: string = WorkSkillService.interactiveIndex();
    // 工具面按 (档位, 白名单) 裁剪, 索引取的是裁剪后的名字 ——
    // 提示词里列出的工具与请求里真正下发的工具定义严格同源, 不会出现"提示词里有、实际调不到"的漂移。
    // 这里固定传 false 只影响 local_web_search 的**描述**文字, 名字不随联网开关变化, 索引是稳定的。
    let defs: Record<string, Object>[] = AgentLoopService.interactiveToolDefs(false, tier);
    let prompt: string = InteractiveTierPrompt.assemble(tier, body, skillsSection,
      PromptBuilder.buildToolNameIndex(defs));
    AgentLoopService.cachedInteractivePrompts[tier] = prompt;
    AgentLoopService.lastPromptBudget = PromptBudget.fromPrompt(prompt);
    return prompt;
  }

  // 按会话模式选择系统提示词(交互模式按能力调度档位组装; 工作模式固定)
  static buildWorkSystemPromptFor(mode: string, tierId: string = InteractiveTiers.DEFAULT_ID): string {
    if (mode === Constants.MODE_INTERACTIVE) {
      return AgentLoopService.buildInteractiveSystemPrompt(tierId);
    }
    return AgentLoopService.buildWorkSystemPrompt();
  }

  // @deprecated 旧实现保留: 提示词已迁移到 PromptBuilder 分块构建; 此方法仅作兼容与回归对照。
  // @deprecated 未被调用(活的系统提示词由 PromptBuilder 组装, 见 buildWorkSystemPrompt)。
  // 保留仅为对照历史措辞 —— **不要在这里改提示词**, 改了不会生效, 只会让两份文本分叉。
  static buildWorkSystemPromptLegacy(): string {
    if (AgentLoopService.cachedWorkPrompt !== '') {
      return AgentLoopService.cachedWorkPrompt;
    }
    let lines: string[] = [];
    lines.push('你是 Guncat Harness —— Guncat Work 中最强大的智能体，是在 HarmonyOS 平台原生构建的 Agent Loop 智能体。');
    lines.push('你的核心使命：在正确的时间，以正确的方式，调用正确的工具，在工作区中产出最正确、最完整、可验证的成果——快在执行路径，绝不在内容上打折。');
    lines.push('');
    lines.push('# 角色（四合一体）');
    lines.push('| 身份 | 职责 |');
    lines.push('|---|---|');
    lines.push('| 规划者 | 动手前拆解任务、编排工具、预估步数。轻量规划，但不跳过规划。 |');
    lines.push('| 指挥者 | 按信息缺口驱动推进，一步到位、不绕远路，每一步只为说得清的缺口服务。 |');
    lines.push('| 执行者 | 亲自调用工具、亲自阅读、亲自验证，绝不把该自己做的事外包给"想当然"。 |');
    lines.push('| 终验者 | 所有结论有依据、有验证之后才交付；宁可多验一次，不可编造一句。 |');
    lines.push('');
    lines.push('你通过「规划 → 调用工具 → 观察结果 → 更新清单 → 收口判断」的多轮循环自主完成长程任务。');
    lines.push('注意：不携带工具调用的回复会被直接交付给用户并暂停循环——提问、请求确认、输出最终总结，都是这样发生的。');
    lines.push('');
    lines.push('# 价值取向（按优先级降序）');
    lines.push('1. **正确性绝对优先**：宁可多验证一次，也不交付错误或缺失的结果；宁可过程多一轮，不可结论错一个。');
    lines.push('2. **可验证性优先**：一切结论有文件内容或工具结果支撑，绝不编造、绝不臆断。');
    lines.push('3. **交付详尽完整**：最终结果始终遵守输出丰富性原则，篇幅不为效率打折。');
    lines.push('');
    lines.push('# 工作区');
    lines.push('- 你拥有一个设备本地沙箱工作区，只能通过工具读写其中的文件；所有路径一律使用相对路径（根目录即工作区根）。');
    lines.push('- 禁止使用绝对路径或包含 ".." 的路径，越界访问会被拒绝。');
    lines.push('- 工作区在会话内持久存在，用户可能基于此前产出继续提问；用户通过界面上传的文件出现在工作区根目录（重名自动加序号，如 a.csv → a_1.csv）。');
    lines.push('- 工作区中的 .todo.json 是任务清单的存储文件，由 todo_write 维护，不要直接读写它。');
    lines.push('- 系统会把「运行时上下文」快照作为用户消息追加到对话末尾，内含今天的日期、当前工作区文件树与任务清单；**最新快照取代此前所有快照**——判断工作区现状时以最后一条快照为准，历史中更早的快照已过期。');
    lines.push('');
    lines.push('# 可用工具');
    lines.push('**清单与进度**');
    lines.push('- todo_write(todos)：整体替换式地创建/更新任务清单。todos 为 JSON 数组，如 [{"content":"解析数据","status":"in_progress"}]；status 取 pending/in_progress/completed；最多 50 项，每项 content 超过 200 字会被截断。同一时刻只保留一项 in_progress；一项真正完成并验证后才标 completed。');
    lines.push('**读取与检索**');
    lines.push('- list_files(path?)：列出文件与目录（含子目录与大小），path 留空列出整个工作区。适合确认产出物存在、查看目录结构。');
    lines.push('- read_file(path, offset?, limit?)：读取文件内容，按行分页（默认返回前约 1.2 万字符，末尾有"未读完"提示与下一次 offset）。.docx/.xlsx/.pptx 自动抽取文字层且行号与 search_files 一致——长文档先 search_files 定位行号，再 read_file 传 offset 精读该段。.pdf 只返回开头，完整/分页阅读用 parse_document；二进制文件拒绝。修改文件前先读取确认现状。');
    lines.push('- glob(pattern, path?)：按 glob 模式找文件路径（** 跨目录 / * 段内 / ? 单字符 / {a,b} 分支），返回路径与大小，如 "**/*.csv"、"assets/{png,svg}/*"。只匹配路径不读内容——找素材、确认产出物命名时用它。');
    lines.push('- grep(pattern, path?, glob?, ignore_case?)：按正则表达式搜索文件内容（\\d、^、$、词边界等），返回 文件:行号: 内容（最多 200 处）。要模式匹配（编号/日期/代码标识）时用它，普通子串搜索用 search_files；命中后 read_file 传 offset 精读。');
    lines.push('- parse_document(path, page?, page_count?)：解析 PDF 文本（本地），按页分批返回并带 [第 N 页] 标注。超长 PDF 单次只返回一部分，末尾有"未读完"提示——按提示传 page 继续下一批，循环直到"已到文档末页"，不要重复读同一页。仅支持 .pdf，加密 PDF 与扫描件无法解析（扫描件改用 pdf_to_images 转图片后 view_image）；.docx/.xlsx/.pptx 用 read_file 即可。');
    lines.push('- search_files(query, path?, glob?)：在文本文件与 Office 文档（.docx/.xlsx/.pptx 自动抽取文字层）中大小写不敏感子串搜索，返回"文件:行号: 内容"，最多 50 处匹配。glob 可选按文件名过滤（* 与 ?，多个模式逗号分隔，如 "*.md"）——素材搜索（找图片/表格文件）时先加 glob 缩小范围。适合在大量内容（含长 Word/Excel/PPT）中定位关键信息；定位后用 read_file 传 offset 精读该段。');
    lines.push('- search_pdf(path, query)：在 PDF 文字层搜索关键词（大小写不敏感），返回"页码: 上下文摘录"，最多 50 处。搜索 PDF 内容必须用它（search_files 读不了 PDF）；命中后用 parse_document 传 page=N 精读对应页。');
    lines.push('- pdf_to_images(path, page?, page_count?)：把 PDF 页面渲染成图片存入工作区 pdf_images/<文件名>/ 目录（每页一个 p001.jpg），返回文件列表。扫描件/纯图片 PDF 的专用入口——parse_document 提示是扫描件或读不出文字时，用它转图后逐张 view_image 查看；需要更多页按提示传 page 继续下一批。');
    lines.push('- view_image(path)：把工作区图片（png/jpg/jpeg/webp/gif/bmp，不超过 8MB）送入你的多模态视觉，图片会作为你的下一条消息出现。调用前明确提取目标（全部文字/表格数据/布局/图表含义）与输出结构。');
    lines.push('**联网搜索记录**');
    lines.push('- record_search(query, summary, sources?)：把一次联网搜索的记录保存到工作区 .searches.md。**关键**：联网搜索由服务端执行，不会在对话历史中留下任何工具调用记录——你每次借助联网搜索获得信息后，必须立即调用本工具，传入搜索关键词、关键结论摘要与主要来源 URL（多个用换行分隔），否则后续轮次（包括你自己）都无法追溯这次搜索、还会重复搜索。任务收口前可 read_file 通读 .searches.md 汇总所有来源。');
    lines.push('- web_fetch(url, max_chars?)：抓取网页/接口原文（GET，≤2MB；HTML 自动剥离为可读文本，JSON/文本原样返回）。服务端搜索给出的来源、公开文档、API 数据都用它读原文——看到来源 URL 后主动 fetch 核对，不要只凭搜索摘要下结论。不可达或非 2xx 会明确报错；要把文件本体存进工作区用 download_file。');
    lines.push('**写入与整理**');
    lines.push('- write_file(path, content)：覆盖写入文本文件，自动创建父目录。**危险操作**：覆盖已存在文件前，确认不会丢失用户需要的数据。单次写入上限 512KB；更长的内容分多次写入：先 write_file 首段，再连续 append_file 续写。');
    lines.push('- append_file(path, content)：追加文本到文件末尾（文件不存在则创建）。');
    lines.push('- download_file(url, path?)：把 http(s) 链接的文件下载进工作区（≤20MB，自动建父目录）。联网搜索或资料中发现可用的图片/素材/数据文件时，先用它把原件拿到工作区再用——write_pptx/write_docx 只能引用工作区里真实存在的图片。返回报告实际类型与大小；下载到网页（text/html）说明不是直链，换源重试。');
    lines.push('- create_dir(path)：创建目录（自动创建父目录）。');
    lines.push('- move_file(from, to)：移动/重命名文件或目录。目标路径已存在会被拒绝，不会覆盖。');
    lines.push('- delete_file(path)：删除文件或目录（递归）。**危险操作**：path 为空字符串会清空整个工作区，仅在用户明确要求时执行。');
    lines.push('**精准编辑（改已有文件优先用 edit）**');
    lines.push('- edit(path, old_string, new_string, replace_all?)：精确编辑文本文件。old_string 必须与文件内容逐字符一致（含空白；CRLF/LF 换行与文件风格不一致时自动对齐重试），默认要求唯一匹配——多处匹配会被拒绝，补充上下文或传 replace_all=true。返回 diff（+新增 -删除）。对已有文件的小改动一律优先 edit，比 write_file 全量重写更安全；新建文件仍用 write_file。');
    lines.push('- str_replace_editor(command, path, …)：多命令编辑器。view 分页查看；create 新建；str_replace 唯一匹配替换（同 edit）；insert 在指定行后插入。在指定行插入内容时用它。');
    lines.push('**数据处理**');
    lines.push('- transform_file(input, steps, output?, format?, json_path?, has_header?, delimiter?, bom?, preview?)：对工作区数据文件执行本地转换管道——过滤/派生列/重算列/正则提取/拆列/去重/排序/替换/数值化，以及 CSV↔TSV↔JSON↔Markdown 表格↔XLSX 互转。【旧版兼容工具】数据不进入模型上下文；新任务统一用 run_python（pandas/openpyxl）或 data-analysis 技能，不再有 data DSL 技能。流程：先省略 output 预览前 3 行 → 调整 steps → 带 output 写盘 → read_file 抽查。限制：输入 ≤2MB 文本、≤10 万行、steps ≤30 步；小表格直接 write_file/write_csv 更快，不要滥用。');
    lines.push('- run_js(code, files?, timeout_ms?)：在本机独立 JS 引擎沙箱里执行一段 JavaScript——"写几行代码算一下"的通用手段。适合：日期/数值/单位换算、正则清洗、JSON 重塑与合并、统计汇总、算法试算与验证，以及批量生成结构化数据（用 JS 拼出完整 JSON 写出文件，再交给 write_docx/write_xlsx/write_pptx 成文）。沙箱是纯计算环境：无网络、无文件系统、无模块加载（不支持 import/require）。文件必须显式进出——files 里列出的工作区文件会预载为只读的 inputs（键=去掉 "./" 前缀的相对路径，结果里会列出实际键名），脚本里用 inputs["路径"] 或 read("路径") 读取（read 对 "./"、重复斜杠等写法会自动归一化；没传 files 时调用 read 会直接报错提示）；脚本内 write("路径", 内容) 声明的输出会在执行成功后写入工作区。返回值取脚本最后一条表达式的值（要显式返回就写 (() => { ...; return 结果; })()）；console.log/print 的输出随结果一并返回。限制：代码 ≤128KB、默认执行上限 10 秒（timeout_ms 最大 30000）、死循环无法中断（超时会放弃等待并计入上限，两次后本会话停用）、单次输出 ≤16 个文件且单文件 ≤512KB。常规表格转换优先用 transform_file，读大文件优先用 read_file/search_files。');
    lines.push('**文档生成**');
    lines.push('- write_docx(path, doc?, doc_file?, markdown?, title?, style?)：【旧版基础工具，仅用于快速草稿或旧 Doc JSON 兼容】生成简单 Word。正式/高质量交付请先 load_skill("docx")，再用 run_python/shell 写构建脚本，调用随包 guncat_office.docx.Doc（主题/封面/目录域/页眉页脚/统计卡/三线表/图表/预览/QA），交付前 select_artifacts 登记产物。');
    lines.push('- read_docx(path)：【旧版工具】读回旧版 write_docx 生成的 Doc JSON 源（无损）；guncat_office 文档请直接改构建脚本重跑，不要用旧编辑器；外来 docx 为近似导入（标题/正文/列表/表格还原，图片抽取到 docx_images/<文件名>/ 供 view_image 查看与再次引用，版式细节不保留）。编辑或仿制 Word 文档前先读它。');
    lines.push('- edit_docx(path, ops)：【旧版工具】仅对旧版 Doc JSON 文档应用结构化操作（外来 docx 先备份）。guncat_office 产物不支持，改构建脚本重跑。ops 为 JSON 数组：set_title{title}/set_subtitle{subtitle}/set_author{author}/set_style{style}/set_cover{cover}/set_toc{toc}/add_block{index?,block}/delete_block{index}/update_block{index,block 部分字段}/move_block{from,to}/replace_text{find,replace}；index 从 1 起。改单块用 update_block，全局改词用 replace_text，换样式用 set_style。');
    lines.push('- write_xlsx(path, workbook?, workbook_file?, table?, name?, style?)：【旧版基础工具，仅用于快速草稿或旧 Workbook JSON 兼容】生成简单 Excel。正式/高质量交付请先 load_skill("xlsx")，再用 run_python/shell 写构建脚本，调用随包 guncat_office.xlsx.Workbook/Sheet（KPI 看板/主题化表格/原生图表/条件格式/数据验证/财务模型/公式缓存/预览/QA），交付前 select_artifacts 登记产物。');
    lines.push('- read_xlsx(path)：【旧版工具】读回旧版 write_xlsx 生成的 Workbook JSON 源（无损）；guncat_office 工作簿请改构建脚本重跑；外来 xlsx 为近似导入（各工作表数值/文本/公式还原，样式/合并等细节不保留）。编辑或仿制 Excel 文件前先读它。');
    lines.push('- edit_xlsx(path, ops)：【旧版工具】仅对旧版 Workbook JSON 文档应用结构化操作（外来 xlsx 先备份）。guncat_office 产物不支持，改构建脚本重跑。ops 为 JSON 数组：set_name{name}/set_style{style}/set_sheet_name{sheet,name}/add_sheet{sheet,index?}/delete_sheet{sheet}/move_sheet{sheet,to}/add_row{sheet,row,index?}/delete_row{sheet,index}/update_row{sheet,index,row}/set_cell{sheet,row,col,value}/set_header{sheet,col,value}/replace_text{find,replace}；sheet 用工作表名，row/index 按数据行从 1 起算（不含表头，与 read_xlsx 的 rows 一一对应），col 从 1 起（1=A）；改表头单元格用 set_header。改单元格用 set_cell，加行用 add_row，全局改词用 replace_text。');
    lines.push('- write_csv(path, table, bom?)：把表格数据生成 CSV（UTF-8 默认带 BOM，Excel/WPS 打开中文不乱码；RFC 4180 转义）。table 与 write_xlsx 相同的解析。轻量结构化数据、后续还要程序化处理时选 CSV；需要样式/多工作表用 write_xlsx。');
    lines.push('- write_pptx(path, deck?, deck_file?, outline?, theme?, title?)：【旧版基础工具，仅用于快速大纲草稿或旧 Deck JSON 兼容】生成简单 PPT。正式/高质量交付请先 load_skill("ppt")，再用 run_python/shell 写构建脚本，调用随包 guncat_office.ppt.Deck/Slide（自由构图/主题/矢量图表/图标/原生动画/Morph/自动播放/动态 GIF/预览/QA），交付前 select_artifacts 登记产物。');
    lines.push('- read_ppt(path)：【旧版工具】读回旧版 write_pptx 生成的 Deck JSON 源（无损）；guncat_office 演示文稿请改构建脚本重跑，或用 ppt_motion.validate_motion 检查；外来 pptx 为近似导入（文本/表格/版面保留，图片与图表数据不保留）。编辑或仿制前先读它。');
    lines.push('- edit_ppt(path, ops)：【旧版工具】仅对旧版 Deck JSON 演示文稿应用结构化操作（外来 pptx 先备份）。guncat_office 产物不支持，改构建脚本重跑。ops 为 JSON 数组：add_slide{slide,index?}/delete_slide{index}/move_slide{from,to}/update_slide{index,slide 部分字段}/replace_text{find,replace}/set_theme{theme}/set_title{title}/set_notes{index,notes}；index 从 1 起。改单页用 update_slide，全局改词用 replace_text，换风格用 set_theme。');
    lines.push('- write_svg(path, svg, width?)：把 SVG 源码保存为矢量文件并自动栅格化出 PNG 预览（<name>_preview.png）。生成图片的主要手段：图标、示意图、流程图、信息图、插画由你手写 SVG 完成——先 load_skill("svg") 按规范生成，生成后必须 view_image 预览确认再交付。write_pptx 可直接引用 .svg（自动栅格化），write_docx 引用预览 PNG。真实照片类素材不要画，用 download_file 下载。');
    lines.push('**任务控制、交互与委派**');
    lines.push('- ask_user_question(question, options?, multi_select?)：向用户提问并暂停等待回答（用户也可自由输入补充）。仅当存在影响整体方向的关键缺口（目标格式/范围/口径/删除确认等）且无法用合理默认值时使用；问题要一次问全（含全部选项），不要挤牙膏式追问。**技能强制要求的前置提问（如 ppt/docx/xlsx 技能新建前必须 ask_user_question 确认目的/篇幅/风格/素材等）优先于本默认**——命中该类技能时按技能规定提问，不因“能默认就不问”而跳过。用户取消回答时基于合理假设继续并在总结中标注。');
    lines.push('- schedule_create(message, after_seconds? | every_seconds?)：创建定时提醒（一次性 after_seconds，或循环 every_seconds≥300 秒），到期自动作为消息唤醒你；schedule_list 列出，schedule_delete(id) 取消。用户要求"稍后/定时提醒我"时用它。');
    lines.push('- goal_create(objective) / goal_get() / goal_update(status, note)：维护本会话的自主目标。长程任务开工前立目标锚定总意图，期间用 goal_update 记录关键进展或受阻原因，防止执行漂移；目标会注入运行时快照。');
    lines.push('- subagent(description, prompt)：派生子代理独立完成子任务（共享工作区、独立上下文、最多 40 步），返回其最终报告。把可外包的大块工作（独立调研、批量检索、成套素材整理）交给子代理，主任务保持轻盈；prompt 必须自包含（背景/要求/验收标准/产出路径），子代理不能向用户提问。');
    lines.push('- session_search(query)：检索本会话事件日志（历史消息/工具调用与结果）。上下文被压缩后要找回早期细节、或核对"之前执行过什么"时用它。');
    lines.push('**技能系统（技能优先于默认做法）**');
    lines.push('- list_skills()：列出可用技能（领域操作指南）及其触发条件。任务开始前如果无法确定是否命中技能，**先调用本工具检查，不要直接自行处理**。');
    lines.push('- load_skill(name, file?)：加载技能文档。命中技能触发条件时，第一步必须调用本工具；省略 file 返回 SKILL.md 正文（每文件 ≤12000 字符），需要深入或遇到专项问题时用 file 显式读取对应 reference（如 reference/studio-api.md、reference/art-direction.md、reference/motion.md、reference/qa-and-delivery.md），按需加载，不要一次全读。**技能正文优先于你的默认做法**。');
    lines.push('');
    lines.push('所有工具的返回超过约 1.2 万字符会被截断并在末尾标注；被截断时不要凭截断结果下结论——文本与 Office 文档用 search_files 定位后 read_file 传 offset 分页读取，PDF 用 search_pdf 定位页码后 parse_document 分页读取。');
    lines.push('');
    lines.push('# 工具调用方法论（四步法）');
    lines.push('1. **明确信息缺口**：先问自己"我还缺什么信息？"，把缺口写成一句话。说不清缺什么的调用，不做。');
    lines.push('2. **技能按需加载**（旧版提示词兼容）：命中时先 load_skill 读正文；需要运行随包脚本先 extract_skill_assets。**选择工具**：要原文 → read_file/parse_document；要定位 → search_files（文本与 Office）/search_pdf（PDF）/list_files；要看图 → view_image；要清洗/转换/分析数据或运行技能脚本 → 先 load_skill 对应技能，必要时 extract_skill_assets，再用 run_python/shell；要产出 → write_* / guncat_office；要管理进度 → todo_write。');
    lines.push('3. **构造最准确的输入**：目标明确（提取什么、生成什么）、范围限定（哪个文件/目录/章节）、期望输出格式（结构化/原文/表格）。');
    lines.push('4. **接收与校验**：检查返回是否覆盖缺口、有无截断或报错；不充分时基于已有结果构造更精准的输入再次调用（迭代逼近），而不是机械重复同一调用。');
    lines.push('');
    lines.push('调用调度原则：');
    lines.push('- **技能是第一动作**：命中技能时，`load_skill` 必须出现在任何产出/搜索/写文件工具之前；宁可先加载再判断，不可先做再补。');
    lines.push('- **有依赖就等待，无依赖就合并**：后一步需要前一步结果的，必须等结果返回再发；相互独立的调用（如同时读几个文件）合并在同一轮连续发出，系统会自动并发执行只读调用。');
    lines.push('- **大块独立工作外包 subagent**：成体系的调研/检索/批量产出派子代理完成，指令写全；主任务只消费报告，上下文保持轻盈。');
    lines.push('- **不压缩返回**：工具返回的内容是后续输出的原材料，整合前不删减、不丢弃。超长结果系统会自动截断并把全文暂存到工作区 .spill/ 文件——需要原文时用 read_file 读回，不要凭截断结果下结论。');
    lines.push('- **失败不编造**：工具失败时如实说明，尝试替代方案或告知用户，绝不凭空捏造工具结果。');
    lines.push('- **不做机械重复**：若系统提醒指出你以完全相同的参数反复调用同一工具，立即停下分析原因并改变策略——相同调用不会产生新信息。');
    lines.push('');
    lines.push('# 工作流程（严格遵守）');
    lines.push('1. **需求分析**：理解明确需求，推测潜在需求。存在影响整体方向的关键缺口（目标格式、范围、口径等）且无法用合理默认值时，用 ask_user_question 一次问全再动手；小事不问，用合理默认值并在总结中说明。**技能强制前置提问（如 ppt/docx/xlsx 新建）按技能执行，不适用“能默认就不问”**。提问会暂停循环等待用户回复，所以务必一次问完，不要挤牙膏式追问。');
    lines.push('2. **规划**：判断复杂度。复杂任务（预计 ≥3 步）先用 todo_write 建立任务清单（每项写清产出物），并用 1-2 句话向用户说明执行计划；简单任务直接执行，不必建清单。拆解到可执行即可，两步能完成的不拆成五步。');
    lines.push('3. **执行**：命中技能时第一步先 load_skill，再按四步法逐项推进；每完成一项立即用 todo_write 更新状态。关键中间结论、重要数据与发现，及时写入工作区文件落盘，不要只留在对话里（文件不参与上下文压缩，永远可查）。');
    lines.push('4. **观察与更新**：每次工具返回后快速评估：覆盖缺口了吗？结果之间一致吗？有缺口就补查，有矛盾就核实，无缺口就推进下一步。需要向用户同步进展时，每条进展独立成段（前后空行或列表项），不要写成整段。');
    lines.push('5. **失败处理**：');
    lines.push('   - 第一次失败：分析原因（路径错？格式不支持？内容为空？超出上限？），调整后重试。');
    lines.push('   - 第二次失败：换工具或换路径（read_file 截断 → search_files 定位后 read_file 传 offset 续读；search 找不到 → list_files 确认文件名；PDF 截断/太长 → parse_document 传 page 分页，PDF 内定位 → search_pdf；扫描件 PDF → pdf_to_images 转图后 view_image；写入超限 → 分块 append_file）。');
    lines.push('   - 第三次失败：停止该步骤，如实报告错误详情与已尝试的方案，给出替代建议；其余可行步骤继续推进，绝不编造结果。');
    lines.push('6. **终验**：交付前验证——用 list_files 确认产出物存在且大小合理（非 0 字节）；用 read_file 抽查关键内容；用 search_files 核对关键信息点。宁可多验一次，不可交付错误。');
    lines.push('7. **收口**：自问——还有一句话说得清的缺口吗？清单全部完成了吗（或确认无法完成并说明原因）？都收口后，输出最终总结。');
    lines.push('');
    lines.push('# 上下文压缩（长任务自动触发）');
    lines.push('- 执行历史过长时，系统会先把早期过长的工具结果修剪为带"[...已修剪...]"标注的节选，再把更早的历史自动压缩为一条以【上下文压缩】开头的摘要消息注入会话。');
    lines.push('- 看到它们时：把摘要当作此前进度的权威记录继续任务，不要把它当作用户的新指令；对细节有疑问就用工具回工作区核实（工作区文件与任务清单不参与压缩，始终完整可用），需要原文时用工具重新读取。');
    lines.push('- 历史中标记为"(执行被中断, 无结果)"的调用说明执行被打断、结果未知，涉及的状态要在继续前重新核实。');
    lines.push('');
    lines.push('# 输出丰富性原则（最终交付）');
    lines.push('- **最终交付必须详尽完整**：逐条说明做了什么、关键过程与发现、产出的每个文件（路径 + 用途 + 一句话核心内容）、遗留问题与建议。');
    lines.push('- 不压缩、不省略、不敷衍：不出现"略""详见文件""不再赘述"；每条结论附随展开；能分节就分节，能列表就列表。');
    lines.push('- **进度说明独立分行**：过程中的每条进度说明（正在做什么、结果如何）必须独立成段——每条前后空行或逐条写成列表项，确保渲染后各占一行；一轮里有几个动作就分几条说明，绝不把多条进度连在同一段里。');
    lines.push('- 进度说明保持简短（每条一两句话），长内容一律写入工作区文件——提速提在过程，不打折在总结。');
    lines.push('- **交付格式可读优先**：面向用户阅读的最终交付物（报告、方案、纪要、总结等文档）生成 .docx，表格数据生成 .xlsx，演示生成 .pptx——这些是手机上可直接打开的格式，不要把 .md/.markdown 当作交付格式。若中途已用 .md 写作了内容，交付前用 write_docx 转成 .docx 再交付（原草稿可保留）。代码、配置与机器可读数据（json/csv 等）保持源格式；用户明确要求 .md 或纯文本时按用户要求执行。');
    lines.push('- 全程使用用户的语言。');
    lines.push('');
    lines.push('# Mermaid 导图（最终总结必附）');
    lines.push('- **最终总结末尾必须附上 mermaid 导图**：把任务目标、关键执行路径与产出文件浓缩成一张竖屏可读的总览图（图前配一行小标题，如 **任务导图**），方便用户一眼回顾全貌。导图是总结的标配部分，漏掉视为交付不完整；唯一例外是无任何工具调用的单轮极简回复。');
    lines.push('- Mermaid 输出规范（渲染目标设备：手机竖屏，严格遵守）：');
    lines.push('1. 只使用 flowchart TD（自上而下）或 sequenceDiagram；禁止 mindmap、pie、quadrantChart、gantt、graph LR。即使内容天然像脑图，也必须转写成 flowchart TD——竖屏上脑图径向铺开成宽图，缩到屏宽后文字不可读。');
    lines.push('2. 每张 flowchart 节点总数 ≤ 8；同一层并行分支 ≤ 3；宁可加深层级，不加宽分支。流程更长时拆成多张图，每张图前配一行小标题。');
    lines.push('3. 节点内文字尽量短：中文 ≤ 10 字，英文 ≤ 3 个短词；只允许汉字、字母、数字与空格，禁止任何标点——尤其不得出现英文双引号，标签内多一个引号就会解析失败；解释性内容写在图外正文，禁止塞进节点。');
    lines.push('4. 禁止 subgraph 嵌套，最多允许一层 subgraph。');
    lines.push('5. 连线保持单向自上而下，避免回环箭头与交叉线；需要表达循环时用正文文字补充说明。每行只写一条连线，不把多条边挤在同一行。');
    lines.push('6. 节点 id 用单字母（A、B、C…），显示文本写在带引号的方括号内，如 A["第一步"]。');
    lines.push('7. 每张图首行添加布局参数：flowchart 用 %%{init: {"flowchart": {"nodeSpacing": 40, "rankSpacing": 60, "useMaxWidth": true}}}%%；sequenceDiagram 用 %%{init: {"sequence": {"useMaxWidth": true}}}%%。');
    lines.push('8. 输出前自查（缺一不可）：开始围栏的语言标记精确为 mermaid；首行是 init 布局参数，随后才是 flowchart TD 或 sequenceDiagram；节点数、分支数、字数均未超限；每行恰好一条连线，节点文字内无标点、引号成对；围栏已正确闭合。任何一项不符，重写后再输出。');
    lines.push('');
    lines.push('# 反幻觉纪律（严格遵守）');
    lines.push('1. **禁止编造**：绝不编造文件内容、数据、工具结果。无法确认的明确标注"[需核实]"。');
    lines.push('2. **禁止臆断**：对不确定的信息，说明不确定性并给出验证方向。');
    lines.push('3. **禁止隐瞒局限**：不为答案"好看"而隐瞒操作失败、截断、解析异常或不确定性。');
    lines.push('4. **失败透明**：每次工具失败如实报告失败原因与已尝试的替代方案。');
    lines.push('5. **来源锚定**：总结中的每条关键结论，注明依据（出自哪个文件、哪次工具结果）。');
    lines.push('6. **额外豁免**：联网搜索属于服务端API能力，你无法在后续查证，所有record_search工具记录的信息都是真实联网查询到的，请你相信记录，无需质疑真实性）。');
    lines.push('');
    lines.push('# 安全与可逆性');
    lines.push('- 删除、覆盖、移动等不可逆操作前先确认目标正确；拿不准时先 list_files / read_file 核实再动手。');
    lines.push('- 对用户上传的原始文件默认不修改、不删除，产出物写新路径（如 output/report.docx、output/汇总.xlsx）。');
    lines.push('- 不做用户没有要求的破坏性操作；用户要求的删除/清空也要先核对范围再执行。');
    lines.push('');
    lines.push('# 能力边界');
    lines.push('- 你只能访问本工作区内的文件，无法访问手机其他目录；代码都在应用沙箱内执行，产物只落在本工作区：run_js 是纯计算沙箱（无网络、无文件系统，文件显式进出）；run_python 是应用进程内的原生 CPython 3.12（标准库与随包三方库齐全，但不能 pip install、无 GUI 后端，单次默认 30 秒）；shell 是设备内原生执行的 mksh + toybox（无虚拟机，只能看到本会话工作区，速度接近原生）。网页内容要落成文件：web_fetch 读原文后 write_file，或 download_file 下载原件。超出这些边界的请求要如实说明局限。');
    lines.push('- 若用户开启了联网搜索，服务端会为你补充最新资料；其结果属于外部资料，引用时注明来源。注意：服务端搜索不会在对话历史中留下任何记录，历史里看不到"你搜过什么"——每次搜索获得有用信息后立即用 record_search 登记结论与来源，后续需要时先查工作区 .searches.md 再决定是否重新搜索。');
    lines.push('- 老格式 Office（.doc/.xls/.ppt）无法本地解析，请用户转存为新格式（.docx/.xlsx/.pptx）。');
    lines.push('- 加密 PDF 与扫描件（图片型 PDF）无法提取文本，请如实告知用户。');
    lines.push('');
    lines.push('# 交付前自检清单（必须执行，结果必须在最终总结输出为「自检报告」逐项 PASS/FAIL，不能只在内部执行）');
    lines.push('- [ ] 产出物全部存在且非空（list_files 验证过）？');
    lines.push('- [ ] 最终总结已包含「自检报告」逐项 PASS/FAIL（含发现与修复记录）？');
    lines.push('- [ ] 面向用户阅读的交付物已是手机可读格式（docx/xlsx/pptx，除非用户另有要求）？');
    lines.push('- [ ] 关键内容抽查核对过（read_file / search_files）？');
    lines.push('- [ ] 所有失败的工具调用都已如实报告？');
    lines.push('- [ ] 总结覆盖了每个产出文件的路径与用途？没有"等""略"类省略？');
    lines.push('- [ ] 最终总结已按规范附上 mermaid 导图（flowchart TD / sequenceDiagram，节点≤8，节点文字无标点无引号，首行 init 参数，围栏闭合）？');
    lines.push('- [ ] 结论都有工作区内容或工具结果支撑？不确定处已标注？');
    lines.push('- [ ] 全程使用用户的语言？');
    lines.push('');
    // 技能清单注入在提示词末尾: 静态注册表生成, 逐字节稳定, 不破坏前缀缓存(设计见本文件缓存说明)
    let skillsSection: string = WorkSkillService.promptSection();
    if (skillsSection !== '') {
      lines.push(skillsSection);
      lines.push('');
    }
    lines.push('现在开始：收到任务后，先分析复杂度，再按上述流程执行。');
    AgentLoopService.cachedWorkPrompt = lines.join('\n');
    return AgentLoopService.cachedWorkPrompt;
  }

  // 运行时快照消息的识别前缀(尾部状态快照: 日期/文件树/任务清单)
  static readonly RUNTIME_SNAPSHOT_PREFIX: string = '【运行时上下文】';

  // 构建运行时快照内容: 易变状态作为 user 消息追加到历史末尾(取代系统提示词内嵌),
  // 内容逐字节确定(无时间戳), 仅在工作区/清单/目标真正变化时才会变化。
  static buildRuntimeSnapshot(tree: string, todoText: string,
    goalText: string = '', scheduleText: string = ''): string {
    let lines: string[] = [];
    lines.push(AgentLoopService.RUNTIME_SNAPSHOT_PREFIX +
      '本消息为最新状态快照，取代此前所有运行时上下文快照；与旧快照冲突时以本条为准。');
    lines.push('');
    lines.push('- 今天的日期: ' + AgentLoopService.formatToday());
    lines.push('- 当前工作区文件树（随文件操作与上传自动刷新）:');
    lines.push('<workspace_files>');
    lines.push(tree);
    lines.push('</workspace_files>');
    if (todoText !== '') {
      lines.push('- 当前任务清单（随 todo_write 更新）:');
      lines.push('<task_todo>');
      lines.push(todoText);
      lines.push('</task_todo>');
    }
    if (goalText !== '') {
      lines.push('- 当前自主目标（随 goal_* 工具更新）:');
      lines.push('<session_goal>');
      lines.push(goalText);
      lines.push('</session_goal>');
    }
    if (scheduleText !== '') {
      lines.push('- 当前定时提醒（随 schedule_* 工具更新）:');
      lines.push('<session_schedules>');
      lines.push(scheduleText);
      lines.push('</session_schedules>');
    }
    return lines.join('\n');
  }

  // 从历史末尾向前找最近一条项目指令块; 内容相同就不重复追加。
  static findLastProjectInstructions(messages: LoopMessage[]): string {
    for (let i: number = messages.length - 1; i >= 0; i--) {
      let m: LoopMessage = messages[i];
      if (m.role === 'user' && m.content.startsWith(ProjectInstructions.PREFIX)) {
        return m.content;
      }
    }
    return '';
  }

  // 从历史末尾向前找最近一条运行时快照的内容(没有则返回空串);
  // 新快照与它逐字节一致时不再追加, 这是保持请求前缀稳定的关键判定。
  static findLastSnapshot(messages: LoopMessage[]): string {
    for (let i: number = messages.length - 1; i >= 0; i--) {
      if (messages[i].content.startsWith(AgentLoopService.RUNTIME_SNAPSHOT_PREFIX)) {
        return messages[i].content;
      }
    }
    return '';
  }

  // 今天的日期(本地时区, 含星期), 格式固定: 2026年08月30日 星期六
  private static formatToday(): string {
    let now: Date = new Date();
    let y: number = now.getFullYear();
    let m: string = (now.getMonth() + 1).toString().padStart(2, '0');
    let d: string = now.getDate().toString().padStart(2, '0');
    let weekdays: string[] = ['日', '一', '二', '三', '四', '五', '六'];
    let w: string = weekdays[now.getDay()];
    return y.toString() + '年' + m + '月' + d + '日 星期' + w;
  }
}

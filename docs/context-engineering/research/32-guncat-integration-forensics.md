# 32 — Guncat 目标工作树集成取证（RDB 内核重写前的第一手边界）

时间：2026-12-30 UTC  
取证根：`C:/Users/a1519/Documents/GitHub/Guncat-Work-for-hmos/.tmp/worktrees/context-engineering`  
对象：分支 `refactor/context-engineering`，HEAD `b08e26dbbf0e03032896b8d1d098d07eaaf71b82`。  
状态：候选代码已在 `b08e26d` 提交；工作树唯一未跟踪项是 `docs/context-engineering/`。本次只读源码，不运行构建或测试，不修改任何代码文件；只新建本报告。

**证据约定**：每条路径均相对取证根；行号来自亲自读取的当前工作树文件，标 `[直]`。标 `[推]` 的是由源码结构推导出的行为或风险，未在真机/宿主执行中复现。`19-migration-verification-architecture.md`、`27-stage-conclusion-handoff.md` 仅用于对照，不当作代码事实。

## 0. 结论摘要

1. **默认只走驱动循环，但双循环代码仍在。** `executeWorkLoop` 在 `:3421`，`WORK_USE_DRIVER_LOOP=true`（`Constants.ts:325`）时在 `:3426-3428` 转 `executeWorkLoopDriver`；旧内联 `for` 循环仍完整保留在 `:3474-3853`。这是编译期常量分支，不是运行时热切换。[直]
2. **“先持久化再换窗、失败回滚”确实存在，但回执只是 boolean。** `compactWorkHistoryIfNeeded` 在 `:4959-5004` 先写 checkpoint/usage、`persistConversations` + `flushConversations`，确认后 `:4977-4980` 替换 live window，否则回滚并重写。`flushConversations` 最终只是 `StorageManager.writePending()` 的返回值；无事务 ID、无 fsync/目录同步、无 CommitMarker，且并发写期间直接返回 `false`。[直]（无事务语义为 [推]）
3. **checkpoint v2 是“六节摘要 + 预算内用户原话 + 尾窗”的结构校验，不是工作记忆。** 摘要本身已无固定字符硬切，但工具结果修剪、保留用户原话、磁盘 reasoning/args 仍有多处固定字数裁剪；指纹是进程内非加密 128 位乐观校验，不是存储 CAS，也不校验摘要事实或保留原话逐字一致。[直]
4. **工具结果按完成即落盘，无批次屏障与迟到写 fencing。** 模型侧仍按原调用顺序拼结果，但并行/串行工具完成回调直接改 `turnMsg` 并 `persistConversations`；取消后工具底层可能继续运行，旧循环可能在失去所有权后仍写入旧会话消息。[直]/[推]
5. **进程重启不会恢复运行。** 冷启动只恢复会话列表与 checkpoint 投影；`RunOwnership`、`isStreaming`、`SteerQueue`、在途请求/工具均不持久化，也没有重放/裁决表。空白工具结果只在重建模型窗口时被读时补成“已中断”。[直]
6. **RDB 在权限与包配置层面可直接引入，但迁移必须单权威、先挡掉旧启动清扫。** 现有 `module.json5` 仅有 INTERNET/MICROPHONE/KEEP_BACKGROUND_RUNNING，`@kit.ArkData` 已在用，`oh-package.json5` 无额外依赖需求，target 26.0.0 / compatible 6.1.1(24)。是否编译通过和真实 RDB 事务/持久语义需 HAP+真机验证；本地库本身无需额外权限。[直]/[推]
7. **现有 harness 是可复用的宿主测试底座，不是系统级证明。** 可移植纯逻辑并直接抽真实 `.ets` 私有方法编译；但 `FaultInjector` 目前只脚本化工具结果标志，`WorkLoopSimulator/Driver` 不接真实 ChatViewModel、存储或工具；`storage.log` 是缺 `gen/Message.ts` 的旧失败日志，不能当通过证据。[直]

---

## 1. 上下文创建/恢复入口、状态所有权与双循环

### 1.1 入口与职责（直读）

| 入口 | 位置 | 实际职责 |
|---|---|---|
| 应用启动调用 | `entry/src/main/ets/pages/ChatPage.ets:232` | `this.vm.init()` 后刷新 UI、工作产物与分享文件。 |
| `init` | `ChatViewModel.ets:370-375` | 仅在有 `context` 时调用 `restoreState()`。 |
| `restoreState` | `:377-524` | 加载 API 配置/画像、设置、agents、插件；`:463` `StorageManager.loadConversations`；`:464-474` 旧 `agentId` 迁移；`:476` 合并空草稿；`:480-482` `setTimeout(1200ms)` 启动孤儿清扫；`:484-518` 选择启动 agent/草稿并 `openConversation`；`:523` `ready=true`；`:524` `setTimeout(2000ms)` 自动存储清理。没有恢复或续跑上次循环。[直] |
| `openConversation` | `:674-725` | 切换当前会话、绑定 `LLMProtocol` 会话、释放旧图载荷、保存当前会话 ID、刷新工作区；不启动循环。 |
| `startNewConversation` / `createConversationForCurrentAgent` | `:729-739`、`:742-769` | 唯一草稿策略；创建 `Conversation.create`（带空 `ContextState` 与空消息），push 到 `conversations` 并持久化。 |
| 首次发消息建会话 | `:2930-2932` | 无当前会话时 `startNewConversation()`。 |
| 发送驱动循环 | `:2941-2995` | 工作/交互模式先把用户消息 push `conv.messages`（`:2985-2986`），存标题/持久化（`:2990-2993`），`:2994` `await executeWorkLoop(conv)`。 |
| 其他循环启动点 | `:2589`、`:2756`、`:5651` | 交互界面 action、定时提醒、regenerate 均先改 UI 历史再调用 `executeWorkLoop`。 |
| 模型窗口重建 `buildWorkLoopMessages(conv, readOnly)` | `:3207-3282` | 由检查点决定注入摘要骨架与 suffix，或完整历史；立即生成 `LoopMessage[]`，不是持久事实。[直] |
| `/compact` 页面入口 | `ChatPage.ets:2060-2090` | 任务执行中且属于当前会话时 `queueCompactAtSafeBoundary()`（`:2069-2079`）；空闲时 `compactCurrentConversation()`（`:2082`）；`compactCommandRunning` 防重入。 |
| 入队 `/compact` | `ChatViewModel.ets:2786-2811` | 仅 agent loop、正在跑当前会话、非空消息、有 API Key；`workSteerQueue.pushCompact()`；只合并紧邻重复命令。 |
| 空闲手动 `/compact` | `:2813-2887` | 拒绝 streaming/parsing/`runningConvId !=''`；若检查点已覆盖最后一条则直接返回“已压缩”；否则 `beginRunOwnership`，`loadWorkUsageAnchor`，`buildWorkLoopMessages(conv, true)`（只读预读，不清理坏检查点），`compactWorkHistoryIfNeeded(..., force=true, manual=true)`；`finally` 只清理仍归属于自己的运行态。 |
| 循环内部安全边界压缩 | `:3346-3418` | `consumePendingSteerActions` 在轮次结束后整体 `drainActions()`；文本注入 live window；`COMPACT` 动作以同一 `boundarySignal` 调 `compactWorkHistoryIfNeeded(..., true, ..., manual=true)`。`/compact` 不写成用户消息。 |
| `executeWorkLoop` | `:3421-3429` | 每次运行 `beginRunOwnership`；默认常量真转 `executeWorkLoopDriver`；否则进入旧内联循环。 |
| `executeWorkLoopDriver` | `:3925-4152` | 驱动版外层：状态机 start、清队列、`buildWorkLoopMessages`、`WorkLoopDriverBridge.runWithStep`、UI 续写、tail-steer、收尾日志；`finally` 按 `activeRun===operation` 清理全局态。 |
| `runDriverStep` | `:4159-4570` | 真正单轮：push 空 assistant、自动压缩、运行时快照、请求/重试、计划器、工具调度/执行/结果写回、注入插话、收尾。 |
| `WorkLoopDriverBridge.runWithStep` | `service/WorkLoopDriverBridge.ts:16-29` | 把单步回调交给 `WorkLoopDriver`；`maxSteps=maxSteps`、`maxRetriesPerTurn=0`（重试在 `runStepWithOverflowRetry`/`AgentLoopService` 内部）。 |

### 1.2 状态在哪一层拥有（直读）

| 状态 | 所有者/载体 | 关键证据 |
|---|---|---|
| UI 历史与模型事实来源 | `Conversation.messages: Message[]`，由 `ChatViewModel.conversations` 持有；同一数组既用于展示又用于重建模型窗口 | `Conversation.ts:8-15`；`ChatViewModel.ets:3205-3206`。消息 `id` 由时间+随机数生成（`common/Utils.ts:6-13`），不是持久序号。 |
| 当前模型窗口 | 每次运行局部 `LoopMessage[] messages`；`turnMsg` 先 push 进 `conv.messages`，工具结果挂到共享 `ToolCallRecord` | `ChatViewModel.ets:4184-4188`、`4376`、`4412-4442`、`4542-4544`。 |
| 上下文检查点/usage | `Conversation.contextState`，随会话 JSON 持久化 | `Conversation.ts:15`、`:34-38`、`:62`；`ContextCheckpoint.ts:161-184`。 |
| 运行所有权 | `ChatViewModel` 实例的 `runSerial/activeRun` 与 `RunOwnership{serial,signal,convId}`；仅进程内 | `ChatViewModel.ets:125-129`、`:170-173`、`:5523-5537`。 |
| 全局运行标志 | `isStreaming`、`runningConvId`、`abortSignal`、`streamTarget`、`streamTimer`、`pendingAsk`、`lastWorkPromptTokens/Chars`、`workStateMachine` | `:166-173`、`:209-212`、`:219-235`、`:245-253`。 |
| 插话/控制队列 | 单个 `ChatViewModel` 实例的 `workSteerQueue: SteerQueue`，纯内存 | `:227-232`；`SteerQueue.ts:42-102`。 |
| 模型请求执行 | `AgentLoopService` 静态类；除 `activeRequests`（HTTP 请求销毁表）与 `lastPromptBudget` 外不持有会话事实 | `AgentLoopService.ts:356`、`:449`、`:775-805`；`:911-973`、`:1133-1225`。 |
| 驱动/状态机 | `WorkLoopDriver` 只持有单次调用的计数/最终状态；`WorkLoopStateMachine` 只是 `ChatViewModel` 的一个名义状态字段 | `WorkLoopDriver.ts:38-126`；`ChatViewModel.ets:222`、`:3927-3928`、`:4132-4137`。`ownsRun` 才是并发闸，不是状态机转移。 |
| 存档 | `StorageManager` 静态 `pending*/latest*/writeInFlight/writeAgain` 引用全集数组 | `StorageManager.ts:34-45`、`:52-125`。 |
| 事件日志 | `SessionLogService` 静态文件句柄表 + JSONL 文件；不参与恢复 | `SessionLogService.ts:11-18`、`:46-100`、`:103-160`。 |

### 1.3 双循环是否仍在：是，且默认路径与旧路径高度复制

- 旧路径：`executeWorkLoop` 在 `:3430-3853` 初始化状态机/清空 `workSteerQueue`（`:3438-3441`），主体 `for (step...)` 在 `:3475-3853`；含工具调度（`:3675-3830`）、`finalizeWorkTurn`、push live `turnLoopMsg`（`:3836-3838`）、边界消费（`:3847-3848`）、异常补 `【请求失败】`（`:3874-3895`）、finally 清理（`:3897-3921`）。
- 驱动路径：`executeWorkLoopDriver` 在 `:3925-4152`；清队列 `:3935-3939`；`WorkLoopDriverBridge.runWithStep` 调 `runDriverStep`（`:3976-3984`）；UI 续写循环 `:3985-4040`；收尾后 tail-steer 补跑 `:4044-4071`；日志 `driver_summary` `:4078-4084`；finally `:4129-4151`。
- 两路径逐行相似：都 buildWorkLoopMessages/loadWorkUsageAnchor，都 push `turnMsg`、调用 `compactWorkHistoryIfNeeded`、`runStepWithOverflowRetry`、`recordWorkUsage`、`finalizeWorkTurn`、`consumePendingSteerActions`、`persistConversations`。旧路径多 `for step`；驱动路径多外层 continuation/tail-steer。
- `RunOwnership` 阻止旧路径晚到的回调、定时器清理和 finally：`onToken/onReasoning/onToolCalls/onUsage/onRetry` 均检查 `ownsRun`（驱动路径 `:4209-4268`，旧路径 `:3510-3569`），finally 只在 `activeRun===operation` 时执行（`:4130`、`:3900`），`beginRunOwnership` 递增 serial 并替换 `activeRun/abortSignal/runningConvId`（`:5523-5533`），`ownsRun` 为对象身份+signal 未中止（`:5535-5537`）。

### 1.4 驱动层与生产行为的偏差（对迁移很重要）

- `WorkLoopDriver` 在 `WorkLoopDriver.ts:48-124` 只消费 `WorkLoopTurnInfo` 并计步；生产 `runDriverStep` 在 `ChatViewModel.ets:4193-4195` 先做自动压缩、在 `:4572-4608` 做溢出强制压缩后重试，最终返回 Builder 的 `tool/finish/steer/aborted`（`:4561-4568`）。
- `WorkLoopStepInfoBuilder` 只有 `aborted()/finish()/tool()/steer()`（`WorkLoopStepInfoBuilder.ts:6-39`），没有 `contextOverflow` 构造；`WorkLoopPlanner` 的 `COMPACT` 分支（`WorkLoopPlanner.ts:43-65`）和 `WorkLoopDriver` 的重试分支在生产 bridge（`maxRetriesPerTurn=0`）中都不会走真实压缩/LLM 重试。[直；实际后果为推]
- 因此现有 `WorkLoopSimulator`/`WorkLoopDriver` 测试里的 `compactSteps/retries` 不能代表生产中 ChatViewModel 的压缩与重试。要验证生产，必须把压缩/重试/工具/持久化接进同一内核，或者继续用 `test-storage-review` 抽真实方法。
- 200 步上限是**每段 `runWithStep`** 的 200：UI 续写、tail-steer 都新建一次 `runWithStep(..., Constants.WORK_MAX_STEPS, ...)`（`:3985-3983`、`:4044-4070`），`startStep` 只影响日志步号；单一用户任务可跨多段超过 200 步。[直：常量 `Constants.ts:105`；跨段累计为推]

### 1.5 模型窗口重建的实际规则与隐藏假设

- 合法投影时顺序固定为：当前模式 system prompt → `ContextCheckpointLogic.formatSummaryMessage(checkpoint.summary, coveredMessageCount)` → 若有 retained，先 `CompactionRetention.PREAMBLE`，再逐条原话（`sourceMessageId=messageId`）→ suffix 中的真实 user/assistant 消息（`buildWorkLoopMessages:3207-3282`）。`formatSummaryMessage` 与安装共用同一函数（`ContextCheckpoint.ts:443-449`，`:4903-4905`）。
- 只回补窗口内**最后 3 条**用户消息的图片（`:3237-3254`）；图片是请求时合成消息，不在 UI 历史中。
- 非只读重建若发现 `checkpoint` 存在但 `project()` 失败，会清空 checkpoint 与 usage 并 `persistConversations`（`:3212-3217`）；手动 `/compact` 的 `readOnly=true` 不清理旧状态，只按完整历史生成新候选（`:2813-2858`）。
- 中断工具修复：重建时复制 calls；复制体空结果都为 `(执行被中断, 无结果)`+error+cancelled（`:3258-3267`）；非只读时还同步改 `conv.messages` 中源 call（`:3263-3265`）。这只是读时修补，不是启动时持久事实。
- 所有从 UI 历史重建的 assistant 一律 `discardBoundReasoningState()`（`:3276`），因为运行时快照/项目指令等合成前缀不保存在 `conv.messages` 中，无法证明旧思考签名仍绑定同一前缀。这是正确的协议自保，但也说明**UI 历史永远不能逐字重建原请求前缀**；新内核若要求 prefix identity，必须把合成前缀也作为可重建事实或明确不携带旧签名。

---

## 2. `AgentLoopService.summarizeHistory`、摘要契约、保留策略与 checkpoint

### 2.1 `summarizeHistory` 的实际行为（直读）

`AgentLoopService.ts:1133-1225`：

- **入参不可变快照**：进入即 `cloneLoopMessagesForSummary(messages)`（`:1139`；克隆实现 `:838-905`，连 `ToolCallRecord`、附件、reasoning 字段深复制，ArrayBuffer 只共享只读引用）。后续 `history.slice()` 后再加压缩指令 `CompactionSummaryContract.instruction(correction)`（`:1150-1151`）；不会修改调用方传进来的 `messages`。这是应保留的好模式。
- **模型请求**：`runTurnWithRetry(config, input, thinkingEnabled, reasoningEffort, webSearchEnabled, callbacks, abortSignal, true, 2, toolOverrides)`（`:1159-1161`）——仍带工具定义（`includeTools=true`、最多 2 次重试，调用方传当前模式裁剪后的 `toolDefsForMode`，`ChatViewModel.ets:4841-4845`）；所以摘要 prompt/工具面前缀与主请求尽量一致；但若模型返回任何工具调用，契约校验会拒绝整份摘要。
- **尝试与 usage**：`modelAttempts` 每次 while 自增，且 `callbacks.onRetry` 也自增（`:1152-1157`）；成功返回前把多次累计的 `promptTokens/outputTokens/cacheHitTokens/cacheWriteTokens/costUsd/costCny` 写入 `CompactionSummaryResult`（`:1162-1178`），即使 `validateOutput` 失败（`result.ok=false`）也带着 usage 返回（`:1168-1178`），以便遥测看到“写坏了但花了多少钱”。仅当 `runTurnWithRetry` 成功返回 `turn` 才累加 usage；若请求直接抛错（网络/HTTP/取消）该次请求的 usage 无法取得，通常为 0。[直；请求失败时无 usage 的归因为推]
- **取消**：把 `abortSignal` 传入 `runTurnWithRetry`；catch 中 `abortSignal.aborted` 优先判 `cancel_code='cancelled'`（`:1179-1198`）。但取消若发生在请求已返回之后，`summarizeHistory` 仍可能返回 `ok=true`；安装前由调用方的 `ownsOperation`（`ChatViewModel.ets:4857-4862`：`!signal.aborted && this.abortSignal===signal && runningConvId===conv.id`）丢弃；写盘后又以 `stillOwns` 再检查（`:4970-4972`）。这两层检查是真实存在的。
- **溢出重试**：只有 `LoopError.isContextOverflow()` 且未取消、`history.length > 2`、`drops < 8` 才进入（`:1181-1185`、常量 `Constants.ts:152`）：找最旧一条非 system 删除，`discardBoundReasoningStates(history)`，`drops++`，把说明写入 correction，再 loop（`:1200-1222`）。若没有非 system 可丢，返回 `input_overflow`（`:1209-1215`）。这是整条消息丢弃，不是截断摘要正文。
- **失败路径**：取消/不可重试/超重试/无消息可丢均返回 `CompactionSummaryResult.failure(...)` 并补上已有累计 usage/attempts/drops（`:1186-1198`、`:1210-1215`）。它没有对结构校验失败做第二次纠正请求：`validateOutput` 失败直接返回失败结果（`:1168-1178`），`correction` 只用于溢出丢消息后的重试说明（`:1220-1222`）。[直]
- **与 checkpoint v2 的交互**：`summarizeHistory` 本身不读不写 `ContextCheckpoint` 或半持久状态。它返回的 `summaryRaw/sections/summary` 由 `compactWorkHistoryIfNeeded` 消费：只有 `summaryResult.ok && failedStage===''` 才重建窗口（`:4855-4954`）；`createCheckpoint(..., summaryResult, metrics, ...)` 会再次 `validateOutput` 并要求 `result.ok`、`rawText` 非空、`summary` 一致（`ContextCheckpoint.ts:385-397`）；`v2` 才存 `summaryRaw/summarySections/metrics`（`:399-415`）。失败/取消不创建 v2 checkpoint。
- **固定字数裁剪**：`summarizeHistory` 对**摘要正文**没有 substring 硬上限；`instruction`/`validateOutput` 明确不设固定字符上限（`ContextCompression.ts:96-108`、`:132-249`）。但 summary 输入溢出会按条丢消息（上限 8 条），不是按 chars 裁一段；这是另一类确定性缩减。

### 2.2 `CompactionSummaryContract` 的真实契约（直读）

`ContextCompression.ts:71-267`：

- 格式 `guncat_state_summary_v2`（`:72`）；唯一 BEGIN/END 标记（`:73-74`）；固定六节顺序：`objective/progress/decisions/evidence/references/next_steps`（`:75-94`）。
- `validateOutput(raw, finishReason, toolCallCount)`：
  - 先 `\r\n`/`\r` 归一、trim（`:138`）；
  - 拒绝 `finishReason === 'max_tokens'`（`:139-143`）和任何工具调用（`:144-148`）；
  - 起止标记必须各恰好一次、顺序正确（`:149-169`）；
  - 标记前后不得有文字（`:170-176`）；正文非空（`:177-182`）；
  - 不允许以 ```` ``` ```` 开头的行（`:188-192`）；正文开始前不能有额外行（`:193-198`）；不允许额外/乱序/改写的 `##` 标题（`:201-216`）；必须六节、每节非空（`:217-243`）；
  - 返回 `summary=body`、`rawText` 原文、六节 `chars/tokens`（`:244-248`）；不校验摘要陈述是否被历史证据支持、不校验“未验证”标注是否真实，只校验格式与完整性。
- **无固定字数上限**由 `instruction`（`:96-108`）和 `validateOutput`（无长度拒绝）明确；`test-core` 用 >50k 摘要、`test-storage-review` 用 >55k 摘要验证（`test-core.mjs:870-872`；`test-storage-review.mjs:783-818`）。
- `ContextCompactionMetrics`（`:269-385`）记录前后字符/token、锚点、摘要用量、保留数、修剪数、兜底量、耗时等；`CompactionMetricsLogic.fillWindow/applyPruneStats/applySummaryResult`（`:394-432`）只是统计填充，不是事实校验。

### 2.3 `CompactionRetention` 的真实契约（直读）

`CompactionRetention.ts:30-97`：

- `select(contents, maxChars, perMessageChars, messageIds)`：<=0 直接返回空（`:46-48`）；从最新往旧遍历（`:52`），去除首尾空白、跳过注入前缀（`:53-55`；`isInjectedContext` 识别 `【运行时上下文】`、`【上下文压缩】`、`【上下文压缩：原始用户要求】`、`【上下文压缩失败后的确定性裁剪】`、`【项目指令】`，`:35-41`）、按正文去重（`seen`，`:54-57`）；总预算 `maxChars`，单条预算 `min(perMessageChars, remaining)`（`:58`）；`originalChars` 记原长，只有超预算才 `truncated=true`；超长用 `cutMiddle` 保留头 70%/尾 30%，加截断标记，并处理代理对边界（`:62-64`、`:75-97`）；最终返回仍按时间正序（`:67-71`）。
- 当前调用：`WORK_COMPACT_RETAIN_USER_MAX_CHARS=16000`、`WORK_COMPACT_RETAIN_PER_MESSAGE_CHARS=6000`（`Constants.ts:134-135`），调用点在 `ChatViewModel.ets:4899-4901`。
- 原话来源优先从完整 `conv.messages` 按 `sourceMessageId` 重新取原始 `content`，避免第二次压缩把上一次已截短的 retained 再截短（`ChatViewModel.ets:4874-4898`）；只取 `role==='user'`、无图片、有非空 `sourceMessageId`、去重。
- 因此 retained 仍是**有损摘要的补充摘录**，不是“逐字硬约束台账”；当超长时截断标记也说明并非原文完整。新内核若把硬约束放在 retained 上，必须拒绝把 `truncated=true` 当成硬约束已完整保留。[直；迁移结论为推]

### 2.4 `ContextCheckpoint` 的契约、指纹、失效条件（直读）

`ContextCheckpoint.ts`：

- **字段**（`:13-32`）：`version/id/trigger/summary/summaryFormat/summaryRaw/summarySections/metrics/coveredThroughMessageId/coveredMessageCount/prefixFingerprint/retained/createdAt/beforeChars/afterChars/model/provider`。`ConversationContextState` 为 `checkpoint + usage`（`:161-184`）；`ContextUsageAnchor` 存 provider/model/protocol/promptTokens/promptChars/updatedAt（`:130-159`）。
- **版本**：`VERSION=2`、`LEGACY_VERSION=1`、trigger auto/overflow/manual（`:199-204`）。`createCheckpoint` 只有传入 `summaryResult` 才建 v2（`:385-415`）；不传时建 v1，使用 8 位旧指纹（`:399-407`），仅用于读取旧存档，生产调用都会传 `summaryResult`。
- **指纹 v2**：`fingerprintPrefix(messages, endInclusive)`（`:208-238`）四条 FNV 风格 lane（`Math.imul`），输出 32 位十六进制（128 bit）；覆盖每条消息的 `id/role/content/timestamp/attachments.length`，附件 `name/type/parsedText/fileId`，`toolCalls.length`，每个 call 的 `id/name/result/isError`；**不覆盖** `reasoning/thinkingSignature/redactedThinking/reasoningItems`、`ToolCallRecord.argsJson`、`timeout/cancelled/schemaError/meta`、附件 `dataUrl/thumbnail/fileUploadTried`、`displayContent/tokenSpeed/cacheHitRate` 等。这是为了兼容磁盘裁剪（`StorageManager.capReasoning/sanitizeConversations`）而有意排除易变/落盘丢失字段；代价是这些字段变化不会让 checkpoint 失效，也不能当完整请求前缀 hash。不是密码学哈希。
- **定位/验证** `locateCoveredIndex`（`:269-308`）：
  1. 版本必须 1/2；`summary` 为 string 且 trim 非空；`coveredThroughMessageId`、`prefixFingerprint` 非空；`coveredMessageCount` 是正整数；
  2. v2 还要求 `summaryFormat===guncat_state_summary_v2`、`summaryRaw.trim()!==''`、`summarySections.length===6`，重新 `validateOutput(summaryRaw,'stop',0)` 必须 ok 且 `verified.summary===checkpoint.summary.trim()`（`:280-290`）；
  3. 在 `messages` 里找 `id===coveredThroughMessageId` 且 `i+1===coveredMessageCount` 的消息，重算对应版本指纹必须等于 `prefixFingerprint`，且 `retainedSourcesValid`（`:292-306`）。
- **retained 来源校验**（`:310-344`）：要求每条 `content` 非空 string、`originalChars` 为有限数且不小于 `content.length`；v2 的 `messageId` 不得为空/重复，必须能在覆盖前缀找到且 `role==='user'`；v1 允许 `messageId===''`。**它不比对 retained.content 是否为源消息的子串/原文**，也不校验 `truncated` 与 `originalChars` 的一致性——所以“来源有效”不等于“摘要原话逐字可信”。[直；安全含义为推]
- **失效**：上述任一条失败、checkpoint 为空、消息被删/改 `id/content/role/timestamp`/附件稳定字段/工具结果稳定字段、覆盖数量变化、v2 raw 被改写等，`project()` 返回未使用、`suffixStartIndex=0`（`:346-360`）；正常任务重建随后清空 checkpoint+usage 并持久化（`ChatViewModel.ets:3212-3217`）；手动 `readOnly` 不清理，只当它不可用。后缀（覆盖边界之后）新增消息合法，不失效。
- **创建** `createCheckpoint`（`:362-426`）：空 summary/空目标、目标不存在、`expectedPrefixFingerprint` 非空且与对 `conv.messages` 重算不一致、v2 result 校验失败、`summaryResult.summary` 与传入 summary 不一致、retained 来源校验失败，都会返回 `null`。成功时写入 `coveredMessageCount=coveredIndex+1`，v2 指纹是 32 hex，v1 是 8 hex。
- **CAS 的准确性质**：`compactWorkHistoryIfNeeded` 在摘要前先捕获 `expectedPrefixFingerprint`（`ChatViewModel.ets:4821-4829`，从 `conv.messages` 的边界消息位置算），摘要返回后 `createCheckpoint` 再算一次并比对（`ContextCheckpoint.ts:381-384`）；这能防止“摘要生成期间覆盖前缀被改写”的**进程内乐观竞态**。它不是数据库 CAS：没有 revision 列、没有 compare-and-swap 提交、没有把候选与旧版本在同一事务中比较；只靠当前内存对象和后续 flush。

### 2.5 安装/回滚的真实流程（直读）

`ChatViewModel.compactWorkHistoryIfNeeded`（`:4697-5071`）：

1. 决策与边界：计算预算/阈值（`:4706-4729`）；手动或超预算才继续；`keepMessages=manual ? 0 : 12`（`:4731`，`Constants.ts:132`）；已有有效 checkpoint 时保护骨架，并让自动 `oldEnd` 至少越过骨架（`:4734-4747`）。手动路径先 `repairInterruptedToolCalls(conv, repairStart)` 并留快照（`:4776-4785`）；自动路径不在此修补。
2. 自动路径先无模型修剪旧工具结果：`pruneOldToolResults(messages, 1, oldEnd, pruneStats)`（`:4749-4758`）；只对非手动；命中后清旧思考签名、清 usage 锚点。若已不超预算则直接返回 `pruned`（`:4760-4773`）。
3. 边界选择：从 `oldEnd-1` 倒找第一个 `sourceMessageId` 能映射到 `conv.messages` 的项，且索引+1 大于上次覆盖数；找不到/无指纹则失败（`:4801-4834`）。
4. 摘要：手动 `summaryInput=messages`（整个 live 窗口）；自动 `messages.slice(0, oldEnd)`（不重复总结将被保留的尾窗）；调用 `summarizeHistory`，异常转 `failure('request_failed')`（`:4836-4852`）。
5. 结果校验：`applySummaryResult` 入 metrics（`:4855-4856`）；`ownsOperation` 检查 signal/global abortSignal/runningConvId（`:4857-4861`）→ result.ok（`:4862-4865`）→ 边界指纹存在（`:4866-4869`）。
6. 重建候选：`kept=manual?[]:messages.slice(oldEnd)`（`:4872-4873`）；从 `conv.messages` 按来源重取用户原话并 `CompactionRetention.select`（`:4874-4901`）；`rebuilt = [system, formatted summary, preamble?, retained..., kept...]`（`:4903-4917`）。若候选仍超预算，**循环丢弃 rebuilt 骨架之后的尾部消息**直到满足字符/token 阈值（`:4918-4933`）；若骨架本身仍超预算，拒绝整次候选 `replacement_budget`（`:4937-4939`）——它不裁摘要正文，但可能丢掉自动路径原本要保留的近期尾部。
7. 候选 checkpoint：`createCheckpoint`（`:4951-4954`）；null 则 `checkpoint_validate` 失败（`:4955-4957`）。
8. 写盘与安装：先 `conv.contextState.checkpoint=checkpoint`、`usage=null`、清内存 prompt 锚点（`:4959-4962`），`persistConversations()`（`:4965`）、`flushConversations()`（`:4966`）；若 `flush=false` 或 `persist` false 则 `persisted=false`（`:4967-4969`）。再查 `stillOwns`（`:4970-4971`，与步骤 5 同一组条件）。只有 `persisted && stillOwns`：`outcome.persisted=true`、替换 `messages` 为 rebuilt（`:4972-4980`）、清思考签名（`:4981`）、`outcome.compacted=true`、写 `checkpoint_installed` 遥测（`:4982-4986`）。
9. 回滚：否则恢复 `previousCheckpoint/previousUsage/previousPrompt*`（`:4989-4992`）；手动路径恢复工具修补快照（`:4993-4995`）；失败阶段 `persistence` 或 `cancelled`（`:4996-4999`）；再 `persistConversations`+`flushConversations`（`:5000-5004`），失败只追加错误提示，不回滚成功承诺（`无法确认回滚写入`）。手动所有失败在 `:5016-5027` 返回 `persisted=false`，绝不进入自动兜底；自动路径在 `:5029-5070` 若仍超预算，则从 `fallbackTrimStart` 逐条删消息（`:5036-5041`），插入 `【上下文压缩失败后的确定性裁剪】` 说明（`:5046-5050`），清签名/usage（`:5054-5055`），并写 `fallback_trimmed` 遥测（`:5066-5068`）。
- **必须注意的隐含缺口**：自动失败降级在 `:5029` 之后并不重新检查 `signal.aborted`/`ownsRun`；如果自动压缩因取消/失去所有权而未安装且仍超预算，旧运行仍可能继续删自己 live messages 并调用 `clearWorkUsageAnchor`（`:4655-4661` 会改共享 `conv.contextState.usage` 并 persist）。旧 `messages` 数组通常是旧运行局部的，但 `conv.contextState.usage`、`conv.messages` 与 `lastWorkPrompt*` 是共享可变对象；这是潜在跨新运行污染，未见 fencing。[直读代码结构；是否可在 UI 触发为推]
- **写盘可靠性缺口**：步骤 8 先改内存 `conv.contextState` 再去 flush；若 flush 失败/取消后回滚，磁盘上可能已留下候选，或并发写仍会稍后序列化最新数组（`StorageManager.ts:52-125`）。测试 `test-storage-review.mjs:604-781` 只验证在 boolean 桩失败时内存回滚和调用次数，不验证真实磁盘竞态。

### 2.6 固定字数裁剪清单（直读；反驳“彻底移除”只适用于摘要正文）

| 位置 | 阈值/行为 | 性质 |
|---|---|---|
| 自动压缩早期工具修剪 `ChatViewModel.ets:5897-5945` | `argsJson.length > 16384` → 替换占位 JSON；`result.length > 2500` → 头 1200 + 尾 400 + 省略提示；常量 `Constants.ts:160-162` | 固定字符硬切（对 live window，copy-on-write） |
| 自动压缩兜底 `ChatViewModel.ets:5036-5050` | 按整条消息逐条删除直到字符/token 低于阈值；不是按单条 chars 切，但属于有损确定性裁剪 | 预算驱动整条裁剪 |
| 保留用户原话 `CompactionRetention.ts:58-64,75-97` | 总 16000、单条 6000；超过则保留头尾+截断标记 | 固定字数硬切（保留摘录） |
| 摘要请求溢出 `AgentLoopService.ts:1182-1222` | 超过窗口才逐条丢最旧非 system，最多 `WORK_COMPACT_OVERFLOW_MAX_DROPS=8` | 整条消息丢弃替代摘要硬切 |
| 工具结果回落 live window `ChatViewModel.ets:5125-5159` | 超技能预算先写 `.spill/`，保留头 `WORK_SPILL_HEAD_CHARS=6000` + 尾 600；常量 `Constants.ts:238-239` | 工具输出固定头尾截断（不是摘要） |
| 磁盘瘦身 `StorageManager.ts:589-623` | `reasoning > 20000` 只留末尾 20001；`argsJson > 32768` 替占位；`Constants.ts:86` | 落盘副本硬切（内存仍完整） |
| 磁盘附件 `StorageManager.ts:626-641,644-721` | 附件内联字节总量 > 4MB（`LS_CONVERSATIONS_SAFE_BYTES`，`Constants.ts:84`）时全部会话消息剥离 `dataUrl/thumbnail`，保留 `fileId` 与解析文本；保留 `context`（`:664-668`） | 媒体剥离，不是文本摘要硬切 |

摘要正文本身确实没有 2400/20000 字硬上限；`test-storage-review.mjs:783-818` 验证了 >55k 摘要安装完整。但把“摘要不硬切”扩大为“所有上下文/历史都不再固定字数裁剪”不成立。

---

## 3. 持久化协议、会话日志与插话队列

### 3.1 `StorageManager` 写盘协议（直读）

- **文件布局**：单个全集文件 `<filesDir>/guncat_conversations.json`（`StorageManager.ts:25,48-50`），备份 `.bak`、临时 `.tmp`。`context` 嵌在每条会话 JSON（`Conversation.ts:62`；`StorageManager.ts:664-668` 在附件瘦身时保留）。没有每会话独立提交单元。
- **合并写**：`saveConversations(context, convs)` 只保存 `pending*/latest*` 的**数组引用**并启 800ms 定时器（`SAVE_COALESCE_MS=800`；`:34,52-66`）；到期才调用 `writePending`，实际序列化的是届时最新对象图。调用方拿不到单次保存的 Promise/回执。
- **`flushConversations`**（`:69-88`）：清合并定时器；**总是**在没有 pending 时用 `latestConversations` 补写；调用 `writePending` 并返回其 boolean。它是 `async` 但内部全部同步。
- **`writePending`**（`:90-125`）：`writeInFlight` 为真时置 `writeAgain=true` 并返回 `false`（`:91-95`）；否则清 pending、同步 `writeStore`；finally 清 inFlight，若 `writeAgain` 或有新 pending 则 `setTimeout(...,0)` 再写（`:114-123`）。所以 `false` 可能只是“正在写，稍后再写”，不是确定持久化失败；`true` 也只代表本次同步 `writeStore` 返回真。
- **写文件**：`writeTextToFd` 用 `fileIo.writeSync` 循环并检查 `n>0`，可发现短写（不过只判断 `n<=0`，不核对文件系统最终长度）；`writeStore` 逐会话写 `[` + JSON + `,` + `]` 到 `.tmp`，写完 `closeSync`，再 `commitTempFile`（`:152-218`）；无 `fsync`/`fdatasync` 调用（全文件 grep 未见；写入段 `:129-150,191-198`，提交段 `:475-529`）。`capReasoning`/`sanitizeConversations` 只作用于输出副本；heavy 判断基于全部会话附件总量（`:589-641`）。
- **提交** `commitTempFile`（`:475-529`）：若主文件存在，先删 `.bak`（`:486-494`），再 `renameSync(main,bak)`；然后 `renameSync(tmp,main)`；若 rename 失败且目标存在则删主文件后再试一次（`:495-509`）；仍失败且主文件缺失则尽量把 `.bak` 改回主文件（`:510-527`）。这是 `.tmp → 主文件` 与 `.bak` 后备的多步文件协议，没有提交标记/序号/校验和；多个 rename 之间有崩溃窗口，`renameSync` 在并发或目标存在时的语义依赖平台。
- **失败清理**：`writeStore` 失败时仅在已有可读主/备时删 `.tmp`，否则保留 `.tmp` 供下次启动恢复（`:200-216`；`:531-550` `hasReadableCommittedStore` 会解析确认）；`writeConversationsFile`（空数组、旧 Preferences 迁移、从 `.bak` 恢复时用）在 commit 失败后还会**原地截断重写主文件**作兜底（`:426-473`），这是额外的非原子路径。
- **启动解析/恢复顺序**（`:220-382`）：先看 `.tmp`：只要 `parseConversations` 成功，就把它当最新完整数据优先采用，不比较 mtime（`:246-265`）；损坏则删 `.tmp`。否则读主文件；若主不存在（可能 rename 中断），再试 `.tmp`；仍失败读 `.bak`；若主存在但解析失败，最后再试 `.tmp`（`:302-354`）。从 `.tmp` 恢复时会 `commitTempFile` 再提升为主（`:355-361`）；从 `.bak` 恢复会先删主、再 `writeConversationsFile`（`:362-365`）。`loadOk` 仅在 `trusted && recoveredKind==='' && !legacyUnpersisted` 时为真（`:375`），从 `.tmp/.bak` 恢复也置 false。
- **启动清理闸门**：`sweepOrphanData`（`ChatViewModel.ets:805-823`）与 `runAutomaticStorageCleanup`（`:826-834`）都看 `StorageManager.conversationsLoadOk()`；清理对话（`:901-960`）与工作区（`:944-946`）也用它。若读盘失败/恢复态，宁可不清扫，避免按空列表删工作区/日志。
- **事务回执判定**：**没有事务回执**。判断依据：(a) 返回 boolean，不是带 txnId/seq/revision 的回执；(b) 合并写/inFlight 的 false 语义不区分“忙”与“失败”；(c) 无 fsync 文件/目录，成功只证明 API 返回“写完/rename 成功”；(d) `.tmp` 解析成功即被信任，无 commit marker 区分“候选写入”和“已提交”；(e) 阻断旧候选复活的清理只在“已有可读主/备”时生效，无法证明崩溃边界。`EntryAbility.ets:137-140,190-203` 在 onDestroy/onBackground 调用 `flushConversations` 不 await（fire-and-forget），进一步不能把该调用当持久确认。
- **启动旧数据**：只有主/`.tmp`/`.bak` 都不存在时才从 Preferences 迁移旧 JSON；写入成功才删旧 key（`:277-301,407-423`）。

### 3.2 `SessionLogService` 追加/读取（直读）

- 每会话 `<filesDir>/sessions/<sanitized convId>.jsonl`（`SessionLogService.ts:40-43`）；最多同时保留 8 个 fd（`:12-18,56-58`）。
- `append` 同步打开/追加；新文件或 0 字节文件才写 `{"type":"session","version":1,"id":...,"createdAt":...}` 头（`:59-79`）；事件对象先设 `type/ts`，再把 payload 键逐个拷入（payload 可覆盖 `type/ts`）（`:81-86`）；`writeLine` 单次 `fileIo.writeSync(file.fd, JSON+'\n')`，**不检查返回值、不 fsync**（`:97-100`）。任何异常在 `append` 内部 catch，记录 `lastWriteError` 后吞掉，不拖垮主流程（`:88-94`）。`lastWriteError` 可读（`:20-22`）。
- `readAll` 按 64KB 分块用 `TextDecoder` stream 解码、去 BOM、读全文件不截断；出错/不完整返回空串（`:102-160`）。
- `close(context, convId, deleteLog)` 释放 fd 并可删文件（`:162-187`）；`gcOrphans` 根据存活会话 id 清孤儿（`:194-243`）。
- **定位**：这符合“审计/检索投影”；它没有序号、校验和、提交标记，也不是崩溃恢复的事实源。代码头部注释“崩溃后可据日志恢复/审计”（`:1-4`）并未在代码中由恢复路径兑现；只有 `session_search` 等检索读取它。启动清扫也把它当可清理的派生数据。

### 3.3 `SteerQueue` 内存队列语义（直读）

- `SteerAction` 有 `TEXT/COMPACT`，字段 `kind/text/sourceMessageId`（`SteerQueue.ts:15-35`），无 seq/时间戳/持久化字段。
- `push(text, sourceMessageId='')`：trim 后空串拒绝，否则 append 文本动作（`:44-52`）。`pushCompact`：仅当**队尾**不是 COMPACT 才入队；只合并紧邻重复，保留 `compact→text→compact`（`:54-64`）。`hasPending/hasPendingCompact/hasPendingText/size` 遍历/计数（`:66-90`）。`drainActions()` 整体取走当前数组并换新数组；执行期间新入队项留在下一批（`:92-97`）。`clear()` 清空（`:99-102`）。`inject` 返回 `【用户补充】`+trim（`:104-107`）。
- 实际入口：`steerWork` 先 push `conv.messages` 再入队并持久化（`ChatViewModel.ets:2673-2685`）；`sendUiInteraction` 生成消息后 push（`:2581-2588`）；`queueCompactAtSafeBoundary` 仅入队命令，不写消息（`:2800-2809`）；`sendMessage` 在 `isStreaming` 且当前会话 agentLoop 时走 `steerWork`（`:2895-2909`）。
- 消费：`consumePendingSteerActions` 只在轮次收尾/工具全部落定后的边界 `drainActions`；文本变成 `LoopMessage.user(SteerQueue.inject(text))` 并保留 `sourceMessageId`；COMPACT 触发当前运行的手动压缩（`:3346-3418`）。循环起手 `workSteerQueue.clear()`（旧 `:3439`，驱动 `:3936`），`stopStreaming` 也 `clear()`（`:5577-5581`）。
- **语义缺口**：队列只是“待注入意图”，没有 accepted/materialized/sampled 状态。普通插话先写 UI 历史，故 stop/重启后文本仍在历史（下次会作为普通用户消息重新出现，失去 `【用户补充】` 提示语义）；但队列里的 `/compact` 和“尚未注入”的边界位置不会持久化，stop/进程死亡后静默丢失。没有跨会话/跨运行恢复；队内无稳定序号，不能作为事实邮箱。[直读结构；重启后语义变化为推]

---

## 4. 工具调度、结果追加、取消/停止、并发与重启恢复

### 4.1 调度与结果追加（直读）

- 并行分类：`ToolScheduler.schedule(readOnlyFlags,maxParallel,allowParallel)` 将连续“可并行”标志切成一个 `parallel` 组，其余各一个串行组（`ToolScheduler.ts:20-52`）；`poolSize` 为 `min(maxParallel, group.count)`，最大并发来自 `Constants.WORK_MAX_PARALLEL_TOOLS=4`（`Constants.ts:318`）。`ChatViewModel.isParallelizableToolCall`（`:5108-5119`）把只读工具、`WORK_ALLOW_PARALLEL_SUBAGENTS` 下的 parallel-safe 工具（当前只有 `subagent`，`WorkFileService.ts:1445-1455`）、以及 `ShellCommandPolicy.isReadOnly` 静态判定的 shell 归为可并行；其余（写文件/未知命令/非只读）串行。
- 执行：驱动 `turnMsg` 走后，构造 `turnLoopMsg = LoopMessage.fromTurn(turn, turnMsg.id)`（`:4376`），但**不立即 push 到 live `messages`**；先按组执行工具。并行组先展示 preparing 状态、持久化，`await sleep(30)`，运行有界滚动池；每个任务完成即 `applyToolResult`、记 metrics、写 `tool_result` 日志、`persistConversations()`、`notifyUIChange()`，再从等待队列补下一个（`:4376-4535`，完成回调 `:4412-4454`，串行分支 `:4490-4533`）。UI 展示顺序/完成顺序不回写数组顺序；`turn.toolCalls` 本身保持模型顺序。子代理另有全局并发闸，超过 `WORK_MAX_PARALLEL_SUBAGENTS=4` 会在 `acquire` 等待（`SubagentService.ts:29-49,174-176`；`Constants.ts:322`）；子代理内部工具逐个顺序执行（`:219-233`）。
- `applyToolResult`（`:5125-5159`）：写 `meta/timeout/cancelled/schemaError`；超过 `SkillRuntime.resultLimit(call.name)` 时先把全文存 `.spill`（`SpillStore.save`，若 shell 已有 `exec.spillRel` 则复用），再以头 6000 + 尾 600 + 中段省略/定位提示替换 `call.result`；否则直接 `call.result=exec.output`；最后 `isError=!exec.ok`、`durationMs`。它原地改共享 `ToolCallRecord`。
- **无持久化批次屏障**：assistant 的 `turnMsg` 在请求**前**就 push 并持久化（`:4184-4188`）；每个工具完成就改/落盘（`:4412-4442`、`:4500-4533`），没有 `ToolBatchCreated/Intent/Completed/Sealed` 事实。并行时完成顺序写盘、退出后模型仍按原调用序（`turn.toolCalls`）；最终模型结果能保持配对，但磁盘上没有封口点，崩溃可能留下部分工具结果、无结果或与 assistant 半截内容混在一起。[直读；崩溃语义为推]

### 4.2 取消/停止（直读）

- `AbortSignal` 只是 `{aborted:boolean}`（`common/Types.ts:101-104`）；`RunOwnership.signal` 持其一。
- `stopStreaming()`（`ChatViewModel.ets:5566-5599`）：
  1. 若 `!isStreaming` 返回；
  2. 保存 `activeRun`，置 `this.activeRun=null`，设 `stoppedRun.signal.aborted=true`，`markStreamEnd()`（isStreaming=false、runningConvId=''、AppStorage false、停后台保活）；
  3. `this.abortSignal.aborted=true`；
  4. `workSteerQueue.clear()`、递增 `compactBoundaryRunId`、`compactAtBoundaryRunning=false`；
  5. `ChatService.abort()`、`AgentLoopService.abort()`（销毁静态 `activeRequests` 所有 HTTP，`:795-805`）、`WorkToolRunner.abortToolRequests()`、`WebFetchService.abortToolRequests()`、`AskUserBridge.cancelAll()`；
  6. 清理 timer/streamTarget，`flushConversations()`（不 await），notify。
- `ToolExecutionGuard.run`（`common/ToolExecutionGuard.ts:11-68`）：若已 aborted 立即返回 fallback；启动任务后每 100ms 轮询 `abortSignal`，超时/取消时 resolve fallback，**不取消底层 Promise**；注释明确“同步工具无法安全中断，底层可能继续执行，结果丢弃”。`WorkToolRunner.execute`（`:42-79`）在外层套 guard，按 `ToolRetryPolicy` 对 timeout/失败做有限重试（`:56-78`）；`abortToolRequests` 只销毁注册过的 HTTP（`:37-39,139-149`）。`WorkToolRunner.abortToolRequests`/`WebFetchService.abortToolRequests` 是全局请求表，不按运行/会话隔离。
- **并非所有工具都响应取消**：`HarnessTools.dispatch` 里 `web_fetch`（`:163`）、`ask_user_question`（`:166`）、`run_js`（`:230`）、`shell`（`:238`）、`run_python`（`:241`）调用没有把 `abortSignal` 传进去；shell/python 靠 `ToolExecutionGuard` 放弃等待，实际进程可能继续（shell 自身 timeout/后台任务另算）；Python 文档也承认阻塞 C 调用无法中断（`HarnessTools.ts:777` 附近）。子代理用父信号轮询（`SubagentService.ts:176-186`），停止后其循环检查 `abortSignal` 并标未执行工具为取消（`:199-225`）。[直读；底层继续运行的表现为推]
- 循环检查：驱动每步前 `runSignal.aborted || !ownsRun`（`:4163-4166`、`:4175-4178`）；请求返回后检查（`:4284-4288`）；工具组前检查（`:4389-4391`）；工具组后检查（`:4536-4540`）；旧路径同构（`:3476`、`:3584-3588`、`:3684`、`:3831`）。`consumePendingSteerActions` 检查 `boundarySignal.aborted || this.abortSignal !== boundarySignal`（`:3351-3354`），所以旧运行晚到边界不能偷走新任务队列。
- **取消/并发缺口**：
  - stop 后旧运行晚到的 `finally` 不会清全局（`activeRun===operation` 不成立），但 `runDriverStep` 在 `:4284-4288`、`:4536-4540` 仍会调用 `finalizeWorkTurn(turnMsg,true,conv)` 改历史；串行工具 `await` 返回后 `:4498-4500` 直接 `applyToolResult`，并行 `finishExec` 也不先查 `ownsRun`；这些路径可在一个新任务已启动后继续改旧会话的 `conv.messages` 并 `persistConversations`（`:4412-4442`、`:4498-4533`）。全局所有权只保护了回调/定时器/finally，未保护工具结果的写入闭包。[直读；竞态可达性为推]
  - `HarnessTools` 忽略 signal 的工具在 stop 后仍可能产生副作用；没有 outbox/unknown 记录。
  - 工具重试对非幂等工具由 `ToolRetryPolicy`/meta 配置决定；而 `runTurnWithRetry` 的 LLM 重试对已发出但未确认的请求没有 `SamplingIntent/DeliveryUnknown`，可能重复计费/重复生成；摘要请求也有同样结构。[直 + 推]
- `RunOwnership` 与并发：`beginRunOwnership` 无互斥检查，自己不会拒绝已有 `activeRun`；它靠 UI 入口约定（`sendMessage` 的 `isStreaming` 分支、`compactCurrentConversation` 的 `runningConvId` 分支）保证单实例单任务。若新增入口漏检，后到会覆盖 `activeRun/abortSignal/runningConvId`，旧运行静默失权。跨会话只允许一个任务；切到别的会话可查看但不允许发送/插话/停止按钮作用到错会话（`streamingHere` `ChatViewModel.ets:2600-2609`；`sendMessage` 异会话提示 `:2895-2902`；`steerWork` 二道闸 `:2663-2667`）。[直读；入口遗漏风险为推]

### 4.3 进程重启后的真实恢复（直读）

- 没有持久化 `RunOwnership`、`isStreaming`、`runningConvId`、`streamTimer/streamTarget`、`pendingAsk`、`workSteerQueue`、`lastWorkPrompt*`、`titleJobs`。冷启动 `restoreState` 只恢复 `conversations` 并打开草稿；不会调用 `executeWorkLoop`。
- 重启后：
  - 会话列表若能从主文件/`.tmp`/`.bak` 解析则加载；从 `.tmp/.bak` 恢复时 `loadOk=false`，本轮禁用孤儿清扫和自动清理（`StorageManager.ts:375`；`ChatViewModel.ets:805-823,826-834`）。
  - 会话里可能留有：运行前已 push 的空白 assistant `turnMsg`、已流式写入的部分正文/思考、部分已回填的工具结果；是否有最新内容取决于上次落盘（5s 流式节流 `scheduleStreamUpdate` `:5197-5208` 与步骤边界；退出时 fire-and-forget flush）。
  - 下次运行 `buildWorkLoopMessages` 会按 checkpoint（若仍有效）或完整历史重建；对空结果的工具调用读时标 `(执行被中断, 无结果)`；不自动重试工具/LLM，不把未完成 assistant 变成新的采样意图；不恢复队列中的文本/`/compact`。
  - 若 checkpoint 失效（例如前缀被改/落盘损坏），正常任务重建清空并持久化 checkpoint/usage，退回完整历史；不会自动重摘要。
  - `SessionLogService` 的 JSONL 可用于 `session_search` 查历史，但不参与重建。
- 因此当前“重启恢复”= **UI 会话存档 + 有效摘要投影 + 读时工具中断修补**；不是运行恢复，也没有未知投递/未知副作用的裁决。

---

## 5. `test/guncat-harness` 能做什么、不能做什么、如何扩充

### 5.1 现有能力（直读）

| 载体 | 能编译/运行的真实对象 | 覆盖范围 |
|---|---|---|
| `test/guncat-harness/setup.mjs:33-120` | 把约 72 个纯逻辑/模型/服务模块从 `entry/src/main/ets` 复制到 `test/guncat-harness/gen/`，把无扩展名相对 import 改为 `.ts`；`Message.ts` 去 `@Observed`，生成 `ConversationId.ts` 替代 `Utils`。`port` 列表不包含 `WorkToolRunner.ets`、`ChatViewModel.ets`、`AgentLoopService.ts`、`StorageManager.ts`、`SessionLogService.ts`；`test-core` 只在源码层读取后两者周边的字符串/正则，不执行它们。 | 纯函数、模型序列化、`ContextCheckpoint`、`ContextCompression`、`CompactionRetention`、`SteerQueue`、`ToolScheduler`、`WorkLoopStateMachine/Planner/Driver/Simulator`、`SessionLogSearch/Aggregator`、`FaultInjector` 等可在 Node 跑；**不移植** `ChatViewModel.ets`、`AgentLoopService.ts`、`StorageManager.ts`、`SessionLogService.ts` 的带平台依赖实现。 |
| `test/guncat-harness/test-core.mjs` | 直接 import `./gen/*.ts`；文件开头 `:10` `import './test-storage-review.mjs'` 一并执行后者；有大量纯逻辑断言；也做源码字符串/正则断言（例如 `:1204-1220` 检查 `dropThinkingSignatures`、`history.splice...discardBoundReasoningStates`，`:3805-3830` 检查 ChatPage/ChatViewModel 的 `/compact` 路由）。 | 核心纯逻辑 + 源码形状；不执行真实循环/存储/网络。 |
| `test/guncat-harness/test-storage-review.mjs:24-41` | `compileClass(source, names, globals)`：按完整签名从**真实** `.ets/.ts` 源码中截出指定方法（靠字符串搜索 + 花括号计数），`stripTypeScriptTypes` 后拼成 `class Subject { methods }`，用 `new Function(...globals)` 返回类；`private async` 改写为 `async`，其余 private 交由 TS 类型剥离。 | 能直接调用真实私有方法（已用：`buildWorkLoopMessages`、`markToolCallInterrupted`、`repair/restoreInterruptedToolCalls`、`compactWorkHistoryIfNeeded`、`appendCompactionTelemetry`、`estimateWorkRequestChars`、`compactCurrentConversation`、`beginRunOwnership`、`writePending`、`writeStore`、`flushConversations`、`sanitizeConversations`、`cleanStorageWorkspaces/Conversations`、`StorageSpacePage.refresh*` 等）。类字段/构造器/导入模块/装饰器不编译；依赖靠 `globals` stub、原型打补丁或手工 `Object.assign`。 |
| `test-storage-review` 具体断言 | `:48-101` StorageSpacePage 并发刷新/重试；`:103-179` 存储清理错误/保留；`:181-248` 附件瘦身保留 context；`:250-374` buildWorkLoopMessages 的只读/可变修补与失效清理；`:411-447` 压缩所有权；`:560-818` 手动取消失败、写失败回滚、自动失败降级、成功安装、>55k 摘要完整；`:820-891` writePending/writeStore/flush 的失败/成功/in-flight。 | 都是桩注入下的逻辑层，不验证真实 `fileIo` 时序/崩溃/`.tmp` 恢复，也不验证 `AgentLoopService.summarizeHistory`（stub）。 |
| `check-setup.mjs` + `check/tsconfig.json` | 把全部模块扁平复制到 `check/all/`，`@kit.*` 映射到 stubs，`tsc --noEmit` 做类型级检查。 | 不是运行测试；提交的 `tsc.log` 为 0 字节，`check-setup.log` 只到 `done`，不能证明类型检查当前通过。 |

### 5.2 当前日志的证据效力（直读）

- `test/guncat-harness/test-core.log:1154`：`passed=1082 failed=0`（历史日志）。
- `test/guncat-harness/storage.log:1-21`：`ERR_MODULE_NOT_FOUND ... gen/Message.ts`，即直接跑 `test-storage-review.mjs` 时未先运行 `setup.mjs`，失败原因是环境/生成物缺失，不是断言失败；它不能证明当前存储测试通过。
- 本次未运行 `setup/test-core/test-storage-review`，因此不宣称当前绿灯；尤其没有真实 ArkTS 编译/真机验证。

### 5.3 可扩充为系统级载体的方式

1. **把新内核做成可移植纯层（H1）**：将 reducer/状态机/投影/预算/事务模型放在不 import `@kit.*` 的 `common/*.ts`，由 `setup.mjs` 自动 port 到 `gen/`；用 `test-core` 做穷举/有界 BFS 模型检查、随机种子属性测试和确定性反例。现有 `WorkLoopStateMachine/Planner/Simulator` 只覆盖抽象 loop，必须新增 Journal/Input/Mailbox/ToolBatch/Checkpoint 的显式转移与不变量。
2. **保留并加固 commit-in-place 私有方法 harness（H2）**：对真实 ChatViewModel/StorageManager 的桥接方法继续用 `compileClass`，注入 `AbortSignal/RunOwnership/ContextCheckpoint/AgentLoopService/SessionLogService/StorageManager` 桩；用于迁移期“旧路径行为对拍”和“回滚不变量”。注意 `method()` 的朴素花括号计数不解析字符串/注释/模板/regex 中的 `{}`（`test-storage-review.mjs:24-35`），新方法含 JSON/模板字面量时可能截错；扩充时应换真正的 TS AST 或用明确边界/独立纯层，不要依赖脆弱切片。[直读并推]
3. **新增适配器故障注入（H3）**：现有 `FaultInjector` 只是按调用序号返回 `timeout/cancelled/schemaError/fail` 标志（`common/FaultInjector.ts:1-107`，测试 `test-core.mjs:1531-1547`），不是磁盘/事务故障注入。应为新内核的 Store/Clock/Network/Tool 端口提供可注入实现：在每次写、fsync、提交、回滚、rename、读取后模拟崩溃/短写/坏字节/旧值再生；宿主可用 Node 内置 SQLite 或内存 WAL 模型做算法级对拍，但不得把宿主 SQLite 当 HarmonyOS RDB 证明。H2 也要注入真实 `relationalStore` 的失败码/事务异常，而不是只测纯状态。
4. **长程仿真**：用虚拟时钟 + 脚本化 LLM 回合 + 可注入工具完成/迟到/重复 + 真实持久层适配器，生成数百步、多次压缩、多次进程崩溃重启、用户插话/取消/回滚交错序列；每步检查输入水位、工具封口、投影等价、预算不超、无重复采样。现有 `WorkLoopSimulator` 测试只有 3–10 步和抽象状态（`test-core.mjs:2079-2136`），`WorkLoopDriver` 仅 200 步抽象循环；`ChatViewModel` 的 200 步限制按段重置，不能靠它证明数百步/跨重启不变量。
5. **分两层验证**：H1/H2/H3 在宿主机闭合逻辑/协议/故障模型；D1 仍必须在 HAP/真机验证真实 `@kit.CoreFileKit`/`relationalStore` 事务、WAL/fsync 语义、进程 kill/后台挂起、多模态/真实 provider。**是否依赖真机**：现有测试不依赖真机（Node ≥22.6；`storage.log` 显示 Node v25.2.1）；新 RDB 适配器/真持久语义测试依赖真机或 HarmonyOS 模拟器；脚本/类型层仍可在宿主跑。

---

## 6. RDB 可行性、权限配置与迁移/并行边界

### 6.1 现有配置是否足够直接引入 `relationalStore`

- **依赖**：`entry/oh-package.json5:8-11` 只有 `@luvi/lv-markdown-in` 与本地 `iec`；根 `oh-package.json5:4-8` 只有测试依赖。当前没有任何 `relationalStore`/`rdb` 引用。`StorageManager.ts:3` 已经 `import { preferences } from '@kit.ArkData'`；ChatViewModel 与两个页面也 import `@kit.ArkData` 的 `uniformTypeDescriptor`。`relationalStore` 与 `preferences` 同属 `@kit.ArkData` 系统 Kit，不需要在 `oh-package.json5` 增加 npm/三方包依赖。[直 + 平台常识推]
- **权限**：`entry/src/main/module.json5:18-42` 的 `requestPermissions` 只有 INTERNET、MICROPHONE、KEEP_BACKGROUND_RUNNING。本地应用沙箱 RDB 不需要用户授权权限（若要分布式同步/跨设备才涉及其他权限；当前需求未涉及）；从现有配置看无需新增 `module.json5` 权限。[推；平台 API 约束]
- **API 版本**：`build-profile.json5:22-24`：`targetSdkVersion 26.0.0`、`compatibleSdkVersion 6.1.1(24)`、`runtimeOS HarmonyOS`；`entry/build-profile.json5:2` 为 stageMode。兼容 API 24 处于 ArkData RDB 可用范围，现有 `@kit.ArkData` 已在构建中被解析。[平台常识/推断；本轮未执行 HAP 构建，导入和 API 细节需编译确认]
- **结论**：从权限/依赖/API 配置角度，**可直接引入** `import { relationalStore } from '@kit.ArkData'`；不需要改 `oh-package.json5` 或新增权限。必须补真实编译与设备测试；不要因 API 存在推断 WAL/FULL 默认值或原子持久性。

### 6.2 现有文件存档与 RDB 的迁移/并行边界

现状是**全应用一个 JSON 文件**的整包快照（保存全部 `Conversation` 含 `context`），RDB 天然更细粒度；直接并行双写会制造两个权威。建议边界：

1. **切换前单一权威仍是 legacy 文件**：`StorageManager.loadConversations` 读源；新 RDB 只做离线导入/影子读，不接 UI 写。一有 RDB 写权威，就必须冻结 `StorageManager.saveConversations/flushConversations` 对同一会话的写，不能 UI 仍持旧 `conversations` 数组再写回 JSON。
2. **一次性、可重入导入**：先备份 legacy 文件（含 `.tmp/.bak` 状态说明），解析成功后在一个 RDB 事务内导入指定的全部会话（或按会话+全局导入完成标记分批），记录 `schemaVersion/源文件 hash/源路径/导入完成标记`；重试按 `conversation.id` 幂等。全部导入并提交成功后才切读指针。因为旧文件没有全局 revision，建议导入快照时冻结 legacy 写；否则导入中 UI 继续写文件会漏/混版本。
3. **兼容投影层**：保留 `Conversation.fromJson/toJson` 形状作为 UI 投影/复盘导出；`context` 内的 checkpoint/usage 在 RDB 中可拆表，但导出成 legacy 时需能重建原形状。注意旧 JSON 已经被 `sanitizeConversations`/`capReasoning` 裁剪（大附件 dataUrl/thumbnail、超长 reasoning/args），这些数据无法从旧档恢复；不要把“迁移后仍是原文”作为承诺。
4. **启动/清理闸门**：`StorageManager.loadOk` 目前保护孤儿清扫（`ChatViewModel.ets:805-823`）、自动清理（`:826-834`）与存储空间清理（`:901-960`）。RDB 切换后必须把这一闸门接到“RDB 成功加载/迁移完成”的新检查；RDB 读失败/迁移半完成时返回空列表绝不能触发清扫。`EntryAbility`/`ChatPage` 的启动顺序、1200ms/2000ms 定时器与 `StorageSpacePage` 的加载都要纳入切换门。
5. **文件产物不在首批 RDB 事实内**：`workspaces/<convId>/`、`.spill/`、`sessions/<convId>.jsonl` 各有生命周期/路径；会话被删时的清理（`deleteConversationData`、`cleanStorageConversations`）目前同时删工作区/日志并依赖会话列表。RDB 可作为 manifest 索引，但在明确迁移策略前应继续把这些文件当外部产物，不放进事务提交；否则部分提交会产生“会话在 RDB、工作区只剩半份”或反过来的不可见状态。
6. **不要继承的提交假设**：RDB 事务提供了比 `flushConversations` 更强的边界机会，但“事务返回成功”是否等于盘上持久取决于 HarmonyOS 实现/配置（如 `FULL` 等）；必须用真机 kill/掉电测试验证。`persistConversations` 在过渡期可保留为 legacy 导出信号（供 UI 旧路径），但不能继续被新内核当作 CommitReceipt。
7. **每会话 single-writer**：当前 UI 约定单任务，但 RDB 层仍需持久 writer 版本/租约或等价的单写约束；`RunOwnership` 只在本进程有效，跨进程/重启无 fencing。影子对拍时只读旧档、只写新 RDB，禁止 legacy 与 RDB 同时被业务当作权威写。

---

## 7. 上一轮候选实现：值得保留的资产 vs 必须抛弃的假设

### 7.1 值得保留的资产（及其正确落点）

| 资产 | 位置 | 迁移价值/保留方式 |
|---|---|---|
| 六节摘要严格契约 + 标记/无围栏/拒绝 max_tokens/工具调用/前后杂文 | `ContextCompression.ts:71-267`；测试 `test-core.mjs:870-913` | 保留为“模型只提交 delta/结构，宿主验收”的既有范式；升级为 WorkingMemory delta schema，但不要保留“六节即全部状态”的权威假设。 |
| 摘要输入深拷贝 + 请求后前缀再校验 + `ownsOperation`/`stillOwns` | `AgentLoopService.ts:838-905,1139`；`ChatViewModel.ets:4821-4829,4857-4871,4970-4972` | 保留为模型调用隔离/提交前复核范式；接新内核时绑定持久 revision/prefix，不靠进程内对象可变性。 |
| “写成功前不换 live window、失败回滚 previous checkpoint/usage/repair、手动失败不降级、写回回执” | `ChatViewModel.ets:4959-5004,5010-5027`；测试 `test-storage-review.mjs:604-818` | 核心语义应迁成 RDB 事务中的 candidate→commit；保留“Committed 优先于 Installed”的原则，但把 `flushConversations` 替换为真实回执。 |
| 手动/自动差异、自动确定性修剪作为最后兜底且显式提示、摘要完整不裁 | `ChatViewModel.ets:4749-4774,4836-4851,4918-4939,5029-5070` | 保留作为降级策略/迁移期行为；新内核需把修剪记成显式 Replacement/WorkingMemory 的 omitted，不可作为隐式事实覆盖。 |
| 128 位前缀指纹、边界 ID/数量、v1 兼容、全局一致摘要包装、retained 来源 ID | `ContextCheckpoint.ts:199-238,269-426,443-449` | 保留为 legacy 检查点读取/影子对拍/旧档兼容；不作为新内核的唯一 CAS/完整性证明（字段覆盖有限、非密码学、无事务）。 |
| retained 从完整 UI 历史按 sourceMessageId 重取，避免二次压缩重复截短 | `ChatViewModel.ets:4874-4898` | 方向对：原始约束应从权威原文按引用取，而非从旧摘要取；新内核应直接用不可变原文/引用与可用性，不再依赖截断摘录。 |
| `RunOwnership` 的进程内新任务隔离（旧 finally/回调不清理新任务） | `ChatViewModel.ets:5523-5537`；测试 `test-storage-review.mjs:411-447` | 保留为迁移期 UI 安全网/测试；映射为持久 `runGeneration/fencing token`，覆盖晚到工具完成与持久化。 |
| 工具批次“模型顺序结果”与只读并行分类 | `ToolScheduler.ts`、`ChatViewModel.ets:4376-4559`、`WorkFileService.ts:1433-1455` | 保留并行策略和模型序投影；增加显式 ToolBatch 事实/封口/Intent/Unknown，保留并行度（4）。 |
| 文本+`/compact` 共用 FIFO，紧邻重复 `/compact` 合并，边界整体 drain | `SteerQueue.ts:42-107`；`ChatViewModel.ets:3346-3418` | 保留 UI 顺序与安全点语义；把 accepted 文本/命令提升为持久 mailbox，`SteerQueue` 仅做展示/调度缓存。 |
| 完整日志分块读取、日志检索与压缩遥测 | `SessionLogService.ts:102-160`；`ContextCompression.ts:269-385`；`ChatViewModel.ets:4669-4694` | 保留为审计/搜索投影和观测指标；不把它当事实源或恢复依据。 |
| 附件瘦身保留 `context`、`loadOk` 保护清扫、短写检测、失败候选清理 | `StorageManager.ts:129-150,200-216,534-550,664-668`；`ChatViewModel.ets:805-813` | 保留为 legacy 读取/迁移保护；RDB 导入前作为防误删闸门；短写检查在文件适配器继续有用。 |
| 现有 harness 的纯逻辑移植、源码方法抽取、stub 注入、fixture/遥测断言 | `setup.mjs`、`test-storage-review.mjs:24-41,250-310,560-818` | 保留为 H1/H2 迁移期对拍底座；扩成系统级前需补真实持久适配器和故障注入。 |

### 7.2 必须抛弃的假设（或不得原样继承）

1. **`Conversation.messages` 既是 UI 展示又是唯一事实，in-place mutate 即可**：`conv.messages` 被 regenerate splice/改 `content`、工具结果原地回填、运行中 push，无 append-only/版本/分支；事实与投影耦合。新内核应以不可变/追加事实+可重建投影替换，旧数组只做 UI 导出。证据：`ChatViewModel.ets:5638-5646`、`:4184-4188`、`:516-518`、`:5125-5159`；无任何 revision/seq。
2. **checkpoint 六节摘要+retained 已足以恢复长期工作**：无 WorkingMemory 的硬约束/证据/可用性/currentness、无 ReplacementManifest、无连续压缩/分支/rollback；`retained` 还会截断；摘要只校验格式，不校验事实支持。新内核可以把六节作为输入格式，但不能把它当权威记忆。
3. **“128 位指纹/乐观校验”就是事务 CAS**：它只做进程内重算比对，未与存储版本绑定；不覆盖易变字段，非密码学；`createCheckpoint` 与 flush 非同一事务。需要 RDB 事务/版本条件与 commit marker。
4. **`flushConversations()` 的 true 等于已持久提交，false 等于失败**：800ms 合并、引用延迟序列化、inFlight 返回 false、无 fsync/目录同步、`.tmp` 解析即信任、onBackground/onDestroy fire-and-forget。迁移必须换真实存储回执语义。
5. **`SteerQueue` 内存 FIFO 等于已接受输入**：无 accepted/materialized/sampled 状态；stop 清队列、重启丢 `/compact`，普通插话只剩 UI 历史变成普通用户消息；无序号。需要持久输入邮箱与明确水位，不能靠启动 clear/历史补。
6. **同一 assistant 消息挂 toolCalls 就等于工具批次屏障**：没有持久 Intent/Completed/Sealed，结果按完成即写；取消未真正终止多数工具；迟到写无 fencing。新内核必须显式批次与 unknown 裁决，而不是只靠数组布局。
7. **`RunOwnership` 可当跨重启/跨进程锁或完整并发控制**：它只有 `serial/signal/convId`、无持久身份；`beginRunOwnership` 无互斥，只保护回调/finally；工具完成闭包仍可写旧会话。应升级为持久执行代次/租约并覆盖所有副作用写入。
8. **自动失败兜底裁剪是“同义的摘要替代”**：它只改 live window，插入说明并清 usage，不是新 checkpoint；下一步重建可能回到完整历史/旧摘要；不属于持久事实。新内核降级要显式记录 omitted 并绑定投影，而不是临时 splice。
9. **`SessionLogService` 是恢复事实源**：代码只有审计追加/检索；无 seq/校验和/fsync/恢复扫描；`readAll` 完整不代表可回放。
10. **双循环/纯驱动测试已经覆盖生产循环**：`WorkLoopDriver` 的 COMPACT/retry 分支在生产 bridge 不接真实路径；旧内联循环仍在；200 步按段重启。必须把真实压缩/工具/持久化接进唯一内核并从测试中退役旧路径。
11. **`.tmp` 只要可解析就是已提交**：它是崩溃恢复的默认优先候选，会复活未完成提交的候选/回滚前的候选；Test 858 仅在“可读主/备”时清理失败候选。新 RDB 事务与旧文件恢复策略不能混用同一权威假设。
12. **附件瘦身/落盘裁剪只影响展示**：它们会改写入磁盘的 `reasoning/argsJson/dataUrl`，磁盘存档不等于内存原文；迁移前需明确这些字段已丢失，且新权威持久层不应继续按显示策略裁事实。

### 7.3 对 19 号文档的两处直接校正

- 19 号说 `call→user→result` 在现有单消息/重启重建中仍可能形成（`docs/context-engineering/research/19-migration-verification-architecture.md:61`）。**本次按实际数据结构核对**：当前 UI 顺序是先 push `turnMsg`（assistant，带全部 toolCalls/结果字段），插话 `user` 后 push；模型 live window 是在工具组全部完成后才 push `turnLoopMsg`，然后才注入 `User` 补充（`ChatViewModel.ets:4184-4188,4376,4542-4554`），因此正常路径的“同一条 assistant 内工具结果”没有出现 `call→user→result` 的三段拆分。更准确的现有缺口是：**没有持久 ToolBatch 封口/Intent，工具结果完成即持久化且迟到写无 fencing**；如果新内核把 assistant 与 tool 结果拆成独立消息，就必须用屏障防止该错序，不能把旧注释当已证事实。[直读当前实现；19 的结论未被复现]
- 19 号/CHANGELOG 把“CAS 安装”“固定字数硬切已彻底移除”作为候选卖点（`CHANGELOG.md:21-23`）。代码只支持“摘要正文不硬切 + 进程内乐观指纹校验 + 手写 flush 回滚”；checkpoint 不是存储 CAS，其他层仍有固定阈值/保留截断（§2.6）。应保留其实现经验，不应把这些措辞带入新内核的证明。

---

## 8. 集成接缝/风险清单（给主线评估用）

| 优先级 | 接缝 | 现有证据 | 迁移建议/验证门槛 |
|---|---|---|---|
| P0 | 事实与 UI 投影同体 | `ChatViewModel.ets:4184-4188`、`:4959-4984`、`:5638-5651`；`Conversation.ts:8-15` | 先把所有写入收口到 kernel facade；UI 只读投影。双读对照固定场景，禁两套事实同时写。 |
| P0 | checkpoint 安装无真实提交回执 | `:4959-5004`；`StorageManager.ts:52-125,475-529`；`EntryAbility.ets:137-140,190-203` | 新内核一次事务写候选+提交；真机 kill 注入验证。旧 `flush` 降级为导出信号。 |
| P0 | 取消/新任务后工具迟到写与全局副作用 | `:4498-4500`（无 ownsRun 检查）、`:4412-4442`、`:5566-5599`；`HarnessTools.ts:238,241` | 对每个工具结果/副作用写加持久执行代次 fencing；工具 outbox/Intent + Unknown 裁决；取消测试覆盖“stop 后立即新任务”。 |
| P0 | 重启后无运行恢复/无未投递裁决 | `:377-524` 只恢复列表；无 journal/queue/outbox 代码 | 新内核断言 accepted/materialized/sampled；重启后只认未决事实并显式裁决，不自动重发未知 LLM/工具副作用。 |
| P1 | 自动降级路径可在失权后改共享状态 | `ChatViewModel.ets:5029-5061`、`:4655-4661` | 在降级前重新检查所有权或让降级只作用于本次局部快照；测试注入 cancel + new run + 超预算。 |
| P1 | 摘要/保留语义无事实支持校验 | `ContextCompression.ts:132-249`；`ContextCheckpoint.ts:310-344` | 迁移期把六节当模型 delta；新内核用 WorkingMemory/证据引用/availability/support 校验，禁止把截断 retained 当硬约束。 |
| P1 | 固定字数丢失与归档裁剪 | §2.6 表；`StorageManager.ts:589-641` | 权威原文与 UI 导出分离；旧档丢失字段明确标 legacy loss；新内核不要对权威事实跑 display sanitizer。 |
| P1 | 启动清扫/存储页与 RDB 加载断链 | `ChatViewModel.ets:805-823,826-834,901-960`；`StorageManager.ts:375` | 把 `loadOk` 换成新 store 的加载/迁移状态；迁移导入成功前不清扫；更新 `StorageSpacePage` 的容量/清理口径。 |
| P1 | 200 步按段重置、driver 与实际压缩脱节 | `:3985-4071`；`WorkLoopStepInfoBuilder.ts:6-39`；`service/WorkLoopDriverBridge.ts:26-29` | 在唯一内核里设真正的任务级/安全步数策略与压缩调用；测试数百步多压缩/重启。 |
| P1 | 测试证据陈旧/不能覆盖真实 IO | `storage.log:1-21` vs `test-core.log:1154`；`test-storage-review` 仅桩 | 先让 `node setup.mjs && node test-core.mjs` 可复现于干净 checkout；新增适配器层和故障注入；再补 HAP+真机。 |

### 建议的最小验证顺序（不授权实现，仅取证结论）

1. 用真实 `setup/test-core/test-storage-review` 在目标 commit 干净生成 `gen/` 后复跑，记录当前基线；用 `compileClass` 加一个失败探针验证方法抽取对字符串花括号是否安全。
2. 在宿主建立新内核的 Store/Clock/LLM/Tool 端口 + 崩溃注入器，先对 RDB 事务与投影不变量做模型检查；同时保留旧 checkpoint/六节契约做影子对拍。
3. 真机上确认 `relationalStore` 的实际事务/持久配置、WAL/FULL、kill 后恢复、迁移导入与启动清扫门；再谈切权威和删旧文件路径。
4. 过渡期任何时刻每会话只允许一个权威（legacy 或 RDB）；旧 `guncat_conversations.json` 只读或只写，不得被双层业务同时提交。

---

## 9. 关键文件索引（便于复核）

- 入口/循环/状态：`entry/src/main/ets/viewmodel/ChatViewModel.ets`（:100-260 字段；:370-524 初始化；:2786-2887 `/compact`；:3207-3282 投影；:3421-4570 循环；:4655-5083 压缩/回滚；:5523-5666 所有权/stop；:5758-5780 持久化）。
- 请求/摘要：`entry/src/main/ets/service/AgentLoopService.ts`（:838-973 clone/retry；:1133-1225 summarize；:795-805 abort）。
- 检查点：`entry/src/main/ets/common/ContextCheckpoint.ts`；摘要契约：`ContextCompression.ts`；保留：`CompactionRetention.ts`；循环纯层：`WorkLoopStateMachine.ts`、`WorkLoopPlanner.ts`、`WorkLoopDriver.ts`、`WorkLoopSimulator.ts`、`WorkLoopStepInfoBuilder.ts`；桥：`service/WorkLoopDriverBridge.ts`。
- 存储：`entry/src/main/ets/data/StorageManager.ts`；日志：`service/SessionLogService.ts`；插话：`common/SteerQueue.ts`；工具：`service/WorkToolRunner.ets`、`service/WorkFileService.ts`、`service/HarnessTools.ts`、`common/ToolScheduler.ts`、`common/ToolExecutionGuard.ts`、`service/SubagentService.ts`。
- 配置：`entry/src/main/module.json5:18-42`；`entry/oh-package.json5:8-11`；`build-profile.json5:22-24`；`entry/src/main/ets/data/StorageManager.ts:3`。
- 测试：`test/guncat-harness/setup.mjs`；`test-core.mjs`；`test-storage-review.mjs`；`test-core.log:1154`；`storage.log:1-21`；`check-setup.mjs`。
- 命名对照（仅作二手材料）：`docs/context-engineering/research/19-migration-verification-architecture.md`、`research/27-stage-conclusion-handoff.md`、`CHANGELOG.md:20-25`、`docs/architecture/context-compaction.md`。

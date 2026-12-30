# 19 — 迁移顺序与系统级验证架构（对 design/12 + research/13–18 的落地裁决）

时间：2026-12-30 UTC
性质：只读设计；不修改 Guncat 仓库、不建代码目录、不构建、不提交、不授权实现。

**取证根路径（唯一实现依据）：`C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\.tmp\worktrees\context-engineering`（worktree，HEAD `b08e26d`）。**
本文所有“现状”行号、测试载体、构建器顺序、harness 能力，均只从该根路径取证。主工作区 `C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos` 是**非目标现场**：它的行号与部分实现状态不同，禁止作为后续实现的依据；仅在 §8 单列对照，防止再次混用。

对象（均相对取证根）：`entry/src/main/ets/viewmodel/ChatViewModel.ets`、`service/AgentLoopService.ts`、`common/ContextCheckpoint.ts`、`common/ContextCompression.ts`、`data/StorageManager.ts`、`service/SessionLogService.ts`、`common/SteerQueue.ts`、`common/Constants.ts`，以及 `test/guncat-harness/{setup.mjs,test-core.mjs,test-storage-review.mjs}`。
输入：`design/12-coherent-v3-architecture.md`、`research/13-unified-input-arbitration.md`、`14-persistence-root-closure.md`、`15-tool-sampling-barrier.md`、`16-delivery-unknown-rollback-branch.md`，并补读 `17-journal-format-commit-protocol.md`、`18-final-emission-protocol-binding.md`。
定位：不重述目标架构，只回答：目标现场到底是什么、按什么顺序迁、怎么证明没迁坏、哪些必须在真机上闭合。

---

## 0. 核心裁决（先给结论）

1. **目标是“一套所有权 + 两个循环壳”，但所有权已经有一层显式令牌。** `executeWorkLoop`（`ChatViewModel.ets:3421`）创建 `RunOwnership`（`:125-129`，`beginRunOwnership` `:5523`），驱动路径 `executeWorkLoopDriver(conv, operation)`（`:3925`）与旧内联路径共享 `conv.messages`、单个 `LoopMessage[]` live window、全局 `isStreaming/runningConvId/abortSignal/workSteerQueue`。`ownsRun(operation)`（`:5535`）已能阻止旧异步循环晚到清理新任务（测试见 `test-storage-review.mjs:411-447`）。**但 `RunOwnership` 不是事实版本**：它只有进程内 `serial/signal/convId`，没有 journal seq、inputRevision、rollbackEpoch、projectionEpoch，也没有跨重启语义。迁移第一刀仍是收敛双循环，第二刀才是把进程内所有权提升为持久事实版本。
2. **目标已有明显的“先持久化再换窗 + 失败回滚”压缩语义，但仍不是事务。** `compactWorkHistoryIfNeeded` 在 `ChatViewModel.ets:4959-5004` 先写候选 checkpoint，`persistConversations()` + `flushConversations()` 双确认后才 `messages.splice` 安装（`:4972-4981`）；失败时恢复 previous checkpoint/usage/prompt 锚点，并再次 `persistConversations()+flushConversations()`（`:5000-5004`），还校验 `stillOwns`（`:4970`）。这是应保留的“Committed 优先于 Installed”雏形。但 `flushConversations()` 仍只是 `StorageManager.writePending()` 的 boolean（`StorageManager.ts:69-124`），无事务身份、无 fsync 证明、无 CommitMarker。
3. **目标 checkpoint 已是“可校验六节摘要 v2”，不是主工作区旧版。** `ContextCheckpointLogic.VERSION = 2`（`ContextCheckpoint.ts:200`），指纹是 128 位四通道（`:206-238`），v2 checkpoint 强制 `CompactionSummaryContract` 六节结构、`summaryRaw` 逐字原文、`summarySections` 与 `ContextCompactionMetrics`，并在 `locateCoveredIndex` 重新 `validateOutput`（`:280-290`）；超长摘要不做字符硬切（`test-storage-review.mjs:783-818`）。**但它仍是“六节摘要 + retained 原文 + 边界指纹”，不是 WorkingMemory，也没有 replacement manifest、投递水位、证据闭包、分支/rollback 语义。** 新设计“禁止只存六节摘要”针对的就是这个权威，而不是说它可以倒退到旧版弱指纹。
4. **目标的 `RunOwnership`、压缩回滚、摘要契约、测试覆盖是资产，应映射进新设计而不是被重写掉。** 其中 `RunOwnership` 是 `executionId/runGeneration` 的进程内前身；`CompactionSummaryContract` 是迁移期“模型只提交 delta/宿主校验”的已有范式；`test-storage-review.mjs` 已把真实私有方法编译进 Node 并验证 flush 失败回滚，是 H2 载体的现成基础。
5. **迁移顺序不可交换：收敛双循环 → 单写者日志/CommitMarker → 输入事实与 mailbox → 工具批次屏障 → ReplacementManifest → WorkingMemory → DeliveryUnknown/rollback/branch/legacy baseline。** 没有提交协议，mailbox/屏障都是内存语义；没有投递事实，manifest 的 `sampledThrough` 是伪造；没有屏障，真实历史会被 `call→user→result` 污染，投影不得再重排补救。
6. **“不中断业务”靠会话代次 + 影子对拍，不靠新旧语义混跑。** legacy/v3 每会话单权威；切换只在空闲且无 open batch/未裁决提交时；旧档只读保留，回退只读导出，绝不双写。
7. **验证主战场在目标 worktree 的宿主机 harness。** 目标已有 `setup.mjs` 端口化、`test-core.mjs`、`test-storage-review.mjs`（`stripTypeScriptTypes` 编译真实 `.ets` 方法、`RunOwnershipStub`、flush 故障测试），以及 `FaultInjector/WorkLoopSimulator`。状态机模型检查、确定性模型桩、持久化断点故障注入、并发交错、240+ 步仿真、三协议 golden、反事实成本、负对照都能先在宿主机闭合；HAP/真机只补真实 `fileIo` 语义、进程 kill、后台切换、耗电/延迟、真实 provider 探测。
8. **两个现成资产有缺陷，不可直接当权威：**
   - `research/gen_vectors.js`（设计目录，非目标代码）与 `17` 冻结条款不一致：`chain()` 只喂 `header.subarray(0,32)`（17 要求完整 64B header）、genesis 用全零 `Buffer.alloc(32)`（生产禁止）、缺 CommitMarker `payloadHash` 长度前缀编码与负例。向量必须按 17 重生成，Node/ArkTS 同源。
   - `18` 的“最终发射对象指纹”必须在最终胜负之后计算。目标三构建器顺序已核实：Completions `mergeExtraBody` `AgentLoopService.ts:1444` 后再覆盖 `thinking/reasoning_effort`（`:1445-1449`）；Responses `:1549` 后再覆盖 `reasoning`（`:1550`）；Anthropic `:1670` 后再覆盖 `thinking/output_config`（`:1671-1675`）。`mergeExtraBody`（`:1826-1842`）仍是浅覆盖、非法 JSON 静默忽略。

---

## 1. 现状：双循环与状态所有权（目标 worktree）

### 1.1 双循环的真实结构

| 维度 | 旧路径 `executeWorkLoop` | 驱动路径 `executeWorkLoopDriver` |
|---|---|---|
| 入口 | `ChatViewModel.ets:3421`；`beginRunOwnership(conv.id)` 后按 `Constants.WORK_USE_DRIVER_LOOP` 分流（`:3424-3428`） | `:3925`，签名 `(conv, operation)`；当前默认路径 |
| 单轮 | 旧内联 `for step`（从 `:3476` 起）包含完整“建 turnMsg→压缩→快照→请求→工具→边界” | `WorkLoopDriverBridge.runWithStep` 回调 `runDriverStep(conv,messages,metrics,turnToolEvents,state,index,runSignal,operation)`（`:3977`、`:4159`） |
| 额外能力 | 基线能力 | `startStep` 续步、UI 续写、tail-steer 补跑、`driver_summary` |
| 所有权 | 入口持有同一 `RunOwnership` | 同一 `RunOwnership`；每轮检查 `runSignal.aborted || !ownsRun(operation)`（`:4163`、`:4175` 等） |
| 收尾 | `finally` 只在 `activeRun === operation` 时清理（`:3897-3920`） | 同样依赖所有权；`activeRun=null`（`:3908`） |

**差异**：目标已经用 `RunOwnership` 解决“stop 后立即开新任务，旧 finally 误清新任务”的问题；但两套循环仍是两份几乎逐行复制的单轮逻辑，且都先 `workSteerQueue.clear()`（`:3438-3439`、`:3935-3936`）。

### 1.2 状态所有权清单

| 状态 | 目标权威 | 读写方式 | 崩溃/并发风险 |
|---|---|---|---|
| UI 历史 + 模型历史 | `Conversation.messages: Message[]` | push/splice/改字段；`regenerateMessage` 仍 `splice(aiIdx,1)` 后追加“重新回答：”用户消息（`:5638-5646`），无真实轮次边界/branch/投递裁决 | 同一对象兼任事实、投影、审计；rollback/edit/regenerate 仍缺统一版本轴 |
| 模型窗口 | `buildWorkLoopMessages(conv, readOnly)`（`:3207`）；循环内 `LoopMessage[]` 是 live window | 先 `conv.messages.push(turnMsg)` + `persistConversations()`（`:4184-4188`），响应后 `messages.push(turnLoopMsg)`（`:4542-4544`） | UI 存档先有半截 assistant；重建靠 `buildWorkLoopMessages` 的中断结果修补 |
| 运行所有权 | `RunOwnership{serial,signal,convId}` + `activeRun`（`:125-129`、`:172-173`、`:5523-5536`） | `beginRunOwnership` 递增 serial、替换全局 signal/runningConvId；旧循环用 `ownsRun` 退出 | 进程内有效；不跨重启、不进持久化、不与消息/投递事实绑定 |
| 投递水位 | **不存在** | 无 `sampledThrough/InputAccepted/InputMaterialized/SamplingIntent/DeliveryUnknown` | `runTurnWithRetry` 的自动重试无请求覆盖集合；断网/重启可能重复发送 |
| 压缩状态 | `Conversation.contextState.checkpoint`（`ContextCheckpoint` v2）+ `usage` | 先持久化再安装（`:4959-4981`），失败回滚并再 flush（`:4987-5004`）；`expectedPrefixFingerprint` 在摘要返回后重算并由 `createCheckpoint` 复核（`:4821-4829`、`:381-383`） | 已有“陈旧摘要不安装”保护；但 checkpoint 仍是六节摘要，不是 manifest，不能表达真实历史边界/投递/证据闭包 |
| 插话/控制队列 | 全局内存 `workSteerQueue`（`SteerQueue`） | 文本与 `/compact` 同 FIFO；`pushCompact` 只合并**紧邻**重复命令（`SteerQueue.ts:55-64`），保留 `/compact→文本→/compact`；`drainActions()` 整体取走；两循环起手 `clear()` | 无 sequence、无 accepted/materialized 状态、不持久；启动 clear 丢失“待物化”语义 |
| 工具结果 | `Message.toolCalls[]` | 并行完成即 `applyToolResult` + `persistConversations()`（`:4442`、`:4532`）；给模型结果仍按 `turn.toolCalls` 原序 | 与 assistant 同消息避免 UI 拆对；但无独立持久化屏障，工具副作用与结果入档不可区分 |
| 审计 | `SessionLogService` JSONL | `append()` 仍静默吞异常，但记录 `lastWriteError`（`SessionLogService.ts:24-30`、`:75-84`）；`writeLine` 仅 `writeSync`；`readAll` 已分块流式解码（`:21-22`、`:90-140`） | 只能当派生投影；无序号/无 fsync/无 CommitMarker，不能承载事实恢复 |
| 会话存档 | `StorageManager` 单文件 `guncat_conversations.json` | `saveConversations` 800ms 合并；`flushConversations` 返回 `writePending()`；`writeInFlight` 时置 `writeAgain` 并返回 false（`StorageManager.ts:90-124`） | 无事务身份；`false` 可能只是并发合并写，不是持久化失败；`true` 也不等于 fsync 持久 |

### 1.3 三个必须正视的“半成品语义”

- **Reasoning 绑定仍是“全有/全无”。** `buildWorkLoopMessages` 对历史 assistant 保留思考正文但 `discardBoundReasoningState()`；`dropThinkingSignatures` 在压缩/裁剪后整批清理。目标没有 `18` 要求的 per-assistant `ReasoningBinding`，也没有 final-emission 级双指纹；`prefixFingerprint` 只是 UI 消息字段的 128 位非加密哈希，不能当 `reasoningBindingPrefixHash`。
- **工具配对靠“同消息”与注释，而非真实历史屏障。** `SteerQueue.ts:3-11` 明确避免拆对，`runDriverStep` 先构造 `turnLoopMsg` 再入史（`:4542-4544`），但工具执行期 `steerWork` 已把用户消息写进 `conv.messages`；压缩/重启重建命中时仍可能形成 `call→user→result`。`15` 的屏障要把“碰巧不发生”变成“协议禁止发生”。
- **自动重试没有 DeliveryUnknown。** `runTurnWithRetry`（`AgentLoopService.ts:911`）+ `sawComplete` 判定 + `callbacks.onRetry`（`:967`）会清流式状态后重发。请求可能已发送/计费，目标没有 `SamplingIntent/attemptId/coverage`，也没有 `CancelledUnknown`。

### 1.4 `flushConversations()` 不是提交回执（目标）

目标测试已经明确“in-flight write is not falsely confirmed”（`test-storage-review.mjs:834-836`）和“flush propagates failure/success”（`:877-890`）。这证明团队已意识到 boolean 语义，但**传播一个非事务 boolean 仍不是提交协议**：

- `writePending` 在 `writeInFlight` 时 `writeAgain=true; return false`（`StorageManager.ts:91-95`）；压缩路径把 `persisted=false` 当失败并回滚（`:4987-5004`），属于保守正确，但会把并发写状态误当持久化失败；
- 成功只代表 `writeStore` 没失败；`commitTempFile`（`:477-522`）是 `.tmp→.bak→rename` 序列，无 fsync/目录 fsync/事务身份；
- 因此迁移时 `flushConversations` 应降级为“UI 存档导出完成信号”，事实提交必须由 `JournalSequencer` 的 CommitReceipt 承担。

---

## 2. 迁移阶段：删除什么、禁止混用什么、如何回滚、如何不中断业务

### 2.0 贯穿机制（目标现场约束）

- **会话级代次**：`legacy`（`guncat_conversations.json` + `.bak`）与 `v3`（`ctx/<convId>/` journal/segments/snapshots/retention/blobs）并存；`journal.json` 的 `journalId/writerEpoch` 是该会话唯一事实权威。
- **会话级开关**：`contextKernel = legacy | shadow | v3`。切换仅允许在“无在途 `RunOwnership`、无 open batch、无 CommitUnknown、无未物化 mailbox”的空闲点。
- **影子对拍**：shadow 只读旧档重建 v3 投影，与目标当前 `buildWorkLoopMessages` 的最终发射对象做差分；只记录差异，不改请求。连续 N 次差异为零或全在白名单，才允许切 v3。
- **只读回退**：切 v3 后 legacy 只读；回退=冻结 v3 新写入、由 v3 导出当前可见投影成 legacy 格式、指针切回。禁止 legacy 与 v3 双写；禁止旧档继续接受事实后假装没迁移。
- **每阶段完成定义**：目标代码路径 + 目标宿主机 harness + HAP 冒烟，缺一不可进入下一阶段；阶段开关只回退到上一已验证阶段。

### 2.1 阶段表

| 阶段 | 目标 | 删除/退役 | 禁止混用的新旧语义 | 回滚 | 不中断业务 |
|---|---|---|---|---|---|
| **S0 收口写入** | 所有事实写进入口 facade，行为不变 | 无 | 禁止新代码绕过 facade 直改 `conv.messages`；禁止把 `flushConversations()` 当 commit | 关 facade 开关 | 先只做包裹，目标现有测试全绿才继续 |
| **S1 收敛双循环** | 单一循环壳；`runDriverStep` 成为唯一单轮实现；保留 `RunOwnership` | 删除 `executeWorkLoop` 旧内联主循环，或变薄壳；删除两处重复的单轮实现 | 禁止“旧循环修 bug、driver 漏修”；禁止 `WORK_USE_DRIVER_LOOP` 长期行为分叉 | 保留常量一个版本；旧路径只读冻结 | 用目标 `WorkLoopSimulator`/driver 等价测试把旧/driver 对拍到一致再删 |
| **S2 JournalSequencer + CommitMarker** | 每会话唯一提交点；`RunOwnership` 升级为带 `journalSeq/inputRevision/resetVersion` 的持久版本 | 删除“会话存档=事实”假设；`SessionLogService` 事实性注释降级为审计投影 | **禁单帧自提交**；禁数据帧完整即生效；禁跳过坏帧；禁 `flush` 兼任提交；禁随机 txnId | 回 S1；v3 日志只读 | 先 Node/ArkTS 同源 vectors，再接真实 IO；vectors 不过不接 `fileIo` |
| **S3 输入事实 + mailbox** | `InputAccepted/Materialized/Sampled`、PrepareSampling 唯一物化点、连续 coverage | 退役 `SteerQueue` 的事实队列角色（保留 UI 决策壳）；删除两循环起手 `clear()` 作为恢复策略 | **禁 `pending=seq>sampledThrough`**；禁统一 FIFO 物化；禁摘要/恢复/失败推进 `InputSampled`；禁跨洞 | 回 S2：mailbox 只审计，accepted 输入导出为可见草稿，不静默丢 | shadow 对拍 mailbox 物化 vs 当前 `buildWorkLoopMessages`；工具结果仍直写真实历史 |
| **S4 工具批次屏障** | `ToolBatchCreated/Intent/Completed/Sealed`、call 序封口、采样硬门 | 退役“结果随整包会话存档才算保存”；`markToolCallInterrupted` 读时修补只留遗留兜底 | 禁 `call→user→result` 正常路径；禁投影重排；禁完成序当历史序；禁无 intent 执行；禁随机 callId/aborted ID | 屏障失败拒绝采样，不降级重排；回 S3 | 结果逐项尽快提交，采样屏障只等 terminal；保留并行执行 |
| **S5 ReplacementManifest** | safeCut、连续压缩、WorkingMemory 继承 | 退役 `ContextCheckpoint` 作为模型窗口权威；退役 `messages.splice` 直接换窗；退役“摘要的摘要” | **禁只存六节摘要**；禁冻结 `pendingRange`；禁安装自动扩展；禁 safeCut 跨 open batch/投递洞；禁摘要推进水位 | 回 S4：manifest 只读，恢复用真实历史全量投影 | 保留目标 `compactWorkHistoryIfNeeded` 的“双确认后安装 + 失败回滚 + `stillOwns` + stage telemetry”语义 |
| **S6 WorkingMemory + 三账** | 宿主权威 WorkingMemory、delta reconcile、availability、上下文/计费/价值账 | `CompactionRetention.select` 降为迁移期基线提取器；`ContextUsageAnchor` 不再单独决定预算 | 禁模型自报硬约束/验证通过/完成；禁 quote=supported；禁截断例外当硬约束 | 回 S5：WorkingMemory 只读不发射；证据缺失只读 | 复用 `CompactionSummaryContract` 作为“模型输出必须宿主校验”的已有范式；影子 delta 与 retained/六节对账 |
| **S7 DeliveryUnknown/rollback/branch/legacy baseline** | `SamplingIntent`、双水位、`RollbackApplied`、edit/regenerate=branch | 退役 `regenerateMessage` 的 splice+“重新回答：”语义；退役 `dropThinkingSignatures` 整批清状态；退役原地改 `Message.content` | **禁只存 numTurns 的 rollback**；禁回退 sampledThrough；禁跨协议默认沿用 reasoning；禁随机 callId；禁旧数据全量 pending | 各破坏性动作独立开关；回退保留 branch 审计只读 | 旧档写 `LegacyDeliveryBaselined{throughSequence,confidence:legacy_assumed,ruleVersion}`；仅明显中断尾部 pending |

### 2.2 全局禁止清单

`pending = seq > sampledThrough`；`pending→suffix` 固定重排；冻结 `pendingRange` 并安装时扩展；单帧自提交；`InputSampled` 由摘要/恢复/失败推进；只存六节摘要；quote 等于支持结论；只靠 `appliedSeq/stateHash` 判断快照；只存 `numTurns` 的 rollback；最终发射对象之前算指纹；随机 callId 兜底进入可恢复投影。并吸收 13/15：所有生产者共享一个物化 FIFO；工具结果按完成序进模型历史；投影重排修复工具对。

---

## 3. 系统级验证矩阵（目标 worktree 载体）

### 3.0 载体与边界

| 载体 | 目标现有基础 | 承载 | 不承载 |
|---|---|---|---|
| **H1 Node/TS 状态机/模型检查** | `test/guncat-harness/setup.mjs` 已端口化 `ContextCheckpoint/ContextCompression/SteerQueue/WorkLoopStateMachine/WorkLoopPlanner/ToolScheduler/WorkLoopDriver/RetryPolicy/...`；`test-core.mjs` | 穷举/随机交错、reducer/sequencer 模型检查、mailbox/投递/屏障不变量、journal vectors、长程仿真、反事实、负对照 | 真实 `fileIo`、真实网络、UI |
| **H2 ArkTS 逻辑层 harness** | `test-storage-review.mjs` 的 `compileClass()` + `stripTypeScriptTypes` 直接编译真实 `.ets` 私有方法；已有 `RunOwnershipStub`、`LoopMessageStub`、压缩 fixture、flush 失败注入 | `compactWorkHistoryIfNeeded` 的双确认/回滚/stillOwns、`StorageManager.writePending/flush`、regenerate/edit、`buildWorkLoopMessages`、三构建器 final emission | 完整 ArkTS 运行时、真实文件系统时序 |
| **H3 文件故障注入模拟器** | 需在目标测试目录新增（不碰业务代码）；按 `17` 的 write/fsync/close/rename/truncate/dirsync 建模 | 每个持久化断点短写、fsync 前后 crash、rename 新旧不确定、旧字节残留、目录项丢失、CommitUnknown/GC 清单裁决 | 真实内核页缓存、断电、Flash 行为 |
| **D1 HAP/真机** | 目标 `tools/build-check.ps1`（仅实现阶段） | 真实 `fileIo`、进程 kill/重启、前后台切换、大文件/内存/耗电/fsync 延迟、真实 provider 幂等与 reasoning 能力探测 | 不能替代 H1–H3 的逻辑证明 |

### 3.1 状态机模型检查（H1，硬门槛）

建模：`JournalSequencer`、mailbox、`ToolBatch`、sampling/DeliveryUnknown、rollback/branch、writer 状态。

- 穷举：并发命令交错（插话、工具完成、`/compact`、取消、回滚、协议切换、恢复）、旧压缩候选、响应晚到、断网重试。
- 必过：`13 INV-I1..I10`、`15 INV-T1..T10`、`17 P1..P6/P3`、`16` 双水位与不自动重发、`14 INV-PR-1..12`，以及目标 `RunOwnership` 的“旧操作不清理新流”性质。
- 负对照：把“统一 FIFO 物化”“投影重排修工具对”“pending=seq>sampledThrough”“flush=commit”做成可切换错误实现，必须触发反例。

### 3.2 确定性模型桩（H1/H2）

脚本化 `runTurn/runTurnWithRetry/summarizeHistory`：

- 摘要丢硬约束、幻觉、超长、空、六节缺节/重复 marker/尾部缺 END；
- 工具 call 分片、并发乱序完成、孤儿 result、空 result；
- 三协议切换、同协议换 endpoint class、extraBody 非法/污染；
- 流中断无 `sawComplete`、usage 缺失、响应在提交前/后晚到。

断言：状态裁决只由事实决定；同一桩重复运行得到相同 `stateHash/finalEmissionHash/abortedResultId`。

### 3.3 每个持久化断点的故障注入（H3，对 `14 §14` + `17 §10/§11`）

断点至少覆盖：`blob rename 后/日志提交前`、`marker 提交/blob 缺失`、`清单无 marker`、`清单已提交未删`、`删一半崩溃`、`新事务引用旧对象`、`快照 appliedSeq 对但 evidence 闭包缺`、`stateHash 自洽但 chainAnchor 错`、`审计未 fsync 却推进水位`、`accepted 未物化段被截断`、`坏尾存在时 append/GC`、`CommitUnknown 时 GC`、`available→omitted 未提交就删`、`擦除 prepared/切指针/删旧代次中途`、`空间不足只剩恢复根`、`工具批次部分结果已提交崩溃`、`ref delta 坏但计数正常`、`未知 schema`、`当前清单坏旧清单好`、`目录 fsync 失败`。

每断点三段断言：崩溃前无未提交生效；恢复后 `appliedSeq/appliedChainHash/stateHash` 符合裁决表且 `CommitUnknown` 不被 UI/定时器裁决；重复恢复幂等并按清单续删/隔离。

### 3.4 并发交错（H1 + H2）

用受控 deferred（目标 `test-storage-review.mjs` 已有范式）显式排程：

- `C(call)→U accepted→T(result)`：最终发射工具对完整，真实历史 `C,T,U`；
- 工具期 20 插话：mailbox 全保留、屏障不解除、T 不阻塞持久化；
- `/compact` 与工具结果同时到达：各自原子提交、压缩不吞插话；
- `flushConversations` 合并写冲突：压缩不得把 `writeInFlight` 误判为持久化失败；目标现有测试只验证“回滚发生”，还需新增“冲突下不应回滚已成功写入”的语义区分；
- 旧 run 响应在新 run 后晚到：只进审计，不污染新 run；
- `RunOwnership`：旧压缩/旧循环晚到不得清理新流（目标已有 `:411-447` 测试，需扩展到 journal 恢复场景）。

### 3.5 240+ 步长程仿真（H1，必须超过 `WORK_MAX_STEPS=200`）

固定种子，至少：≥10 次压缩且跨代、插话、`/compact`、取消、协议切换、模拟重启重放、rollback/edit/regenerate/branch、超大工具 spill、预算降级。每事件后校验：真实历史顺序=发射顺序；`sampledThrough` 连续无洞且只由成功常规响应推进；WorkingMemory 稳定 ID/证据跨压缩继承；恢复后 `stateHash` 一致或符合 CommitUnknown 裁决；成本账可重建。

### 3.6 三协议 final-emission golden（H1/H2，18）

固定 `HistoryProjection→ProtocolDraft→FinalEmission`，断言 `bodyCanonical` 字节级 golden 与双指纹，并验证：

1. **extraBody 污染矩阵**：覆盖 `messages/input/system/instructions/tools/tool_choice/thinking/reasoning/include/store/response_format/text/max_tokens`；默认拒绝；显式覆盖需 `allowProtectedOverrides` 且指纹不同。
2. **顺序污染**：指纹必须在最终胜负之后；Completions `thinking/reasoning_effort`、Responses `reasoning`、Anthropic `thinking/output_config` 分别断言。
3. **invalid extraBody** 必须 `ExtraBodyInvalid` 且默认请求失败，禁止静默当空。
4. **Anthropic** 同角色合并不拆工具对；tool_result 提升 user block；thinking 首位；官方端点拒绝无签名历史 thinking。
5. **Responses** reasoning item 紧邻 assistant；非 OpenAI provider 清 encrypted function args；明文 reasoning 不发官方 OpenAI。
6. **Completions** provider 必填 `reasoning_content` 时缺失显式失败/降级。
7. **callId/aborted 稳定**：provider 原 id 优先；宿主 `uuidv5(TOOL_CALL_NAMESPACE, conversationId:responseId:callIndex:toolName)`；`abortedResultId=uuidv5(TOOL_RESULT_NAMESPACE,batchId:callId:aborted)`，payload 固定 `aborted`；跨恢复/跨协议映射稳定。
8. **双指纹分离**：追加消息只改 usage 指纹，不清旧 reasoning binding；压缩替换前缀按协议裁决 unbound；跨协议/endpoint class 默认 unbound。

### 3.7 Journal vectors（H1 + ArkTS，17 硬门）

`17-journal-vectors.json` 由单一生成器产出，Node 与 ArkTS 同消费。先修正 `gen_vectors.js`：完整 64B header 进链；genesis 按 `17 §2.3`；CommitMarker `payloadHash=SHA256(u32be(n)||repeat(u64le(seq)||u8(type)||u64le(len)||payload))`；补 canonical JSON 非法 UTF-16/键序/数字边界、短写、跨段、旧字节、坏帧、半提交、group commit、CommitUnknown。门槛：Node/ArkTS 任一不一致，禁止接真实文件 IO。

### 3.8 反事实成本与负对照（H1）

四臂：不压缩 / 目标现有六节摘要 v2 / WorkingState / 预算化 WorkingState；统一桩、统一 240+ 步脚本、统一价格表，输出 token/调用/费用/保留丢弃/净收益。

负对照必须能失败：真引用错结论；截断例外；证据悬空；回滚复活；全量保留作弊。目标现有测试已证明“超长六节摘要逐字安装”（`test-storage-review.mjs:783-818`），这只能证明存在性，不能证明状态/支持/经济性正确；连续 10 次压缩必须四项同时通过。

---

## 4. 宿主机可跑 vs HAP/真机边界

| 验证类 | 宿主机载体 | HAP/真机边界 | 进入实现判据 |
|---|---|---|---|
| 状态机、并发交错、长程仿真、负对照 | H1 | 无 | H1 全绿且负对照确实失败 |
| 压缩/投递/屏障真实方法回归 | H2（目标 `.ets` 真方法） | 无 | H2 覆盖真实方法而非复制品；目标现有 storage review 纳入 |
| Journal 协议、恢复、GC/擦除 | H1 vectors + H3 | D1 验证真实 `fileIo` 短写/fsync/rename/目录项/kill | 双端向量一致 + H3 断点全绿后才接真实 IO |
| 三协议 golden、extraBody、callId | H1/H2 编译目标三构建器 | D1 只做一次真实请求冒烟，不作 golden 来源 | 字节级 golden 跨运行一致 |
| Provider 幂等/reasoning 可移植 | H1 能力矩阵与保守默认 | **真实网络/账号探测**，结果版本化带过期；未探测默认 unknown/unsupported | 未探测不得宣称同 key 重试 |
| 性能/耗电/内存/大文件 | H1 相对回归与上界 | D1 必测 fsync 合并窗口、8MiB 段、1MiB 事务、大 blob、后台切换 | 宿主上界 + 真机预算均满足 |

硬规则：无真机不得豁免 H1–H3；H1–H3 全绿也不等于可发布，真实 IO 与 provider 能力必须闭合。

---

## 5. 进入实现前的可证伪验收门槛

1. **单循环**：`WORK_USE_DRIVER_LOOP` 双路径差异测试为零；`executeWorkLoop` 旧壳不存在或只转发。仍找到两份独立单轮实现即禁止进 S2。
2. **事实提交**：数据帧完整无 CommitMarker 的崩溃镜像，Node/ArkTS 均判未提交；合法 marker 无 ack 也 apply。任一实现把数据帧当提交即失败。
3. **向量同源**：`17-journal-vectors.json` 被目标 Node 与 ArkTS 同消费；canonical JSON、CRC32、SHA-256、短写、跨段、旧字节、坏帧、半提交完全一致。`gen_vectors.js` 未修正前禁止接真实 IO。
4. **投递**：断网/崩溃后无自动重发；`sampledThrough` 只由成功常规响应推进且连续；摘要/恢复/失败能推进即失败。
5. **工具屏障**：模型检查穷尽 `C0,C1` 并发、C1 先完成、20 插话、取消、崩溃恢复；真实历史恒 `assistant -> C0 -> C1 -> R0 -> R1` 且 open batch 不采样；出现 `call→user→result`、把完成回执当历史 result、或投影重排即失败。
6. **稳定 ID**：同 batch/call 跨恢复/重试/跨协议得到相同 callId/abortedResultId；`Math.random()`/`Date.now()` 进入可恢复投影即失败。
7. **压缩**：safeCut 不跨 open batch/DeliveryUnknown/工具对；连续 10 次压缩后硬约束/证据/未决事项可追溯；出现摘要的摘要或 pendingRange 冻结扩展即失败。
8. **最终发射**：三协议 golden 字节级稳定；extraBody 默认不能改 `messages/input/system/instructions/tools`；指纹在最终发射对象上算。改 extraBody 指纹不变或 invalid JSON 静默忽略即失败。
9. **持久根**：`14 §14` 30 断点全部符合只读/续删/隔离；缺强引用仍开放写、缺 closure 页仍截断、无清单先 unlink 任一发生即失败。
10. **回滚/分支**：`RollbackApplied` 记录真实用户轮次；sampledThrough 不回退；edit/regenerate 产生 branch 且旧证据不串线；只存 numTurns 或原地改 `Message.content` 沿用旧投递证明即失败。
11. **不中断**：legacy 无需一次性迁移；shadow 差异为零/白名单才切 v3；回退只读后无双写、无事实丢失、无重复投递。
12. **真机边界**：真实 `fileIo` fsync/rename/目录项能力探测写入 `journal.json.durability`；能力不明禁多进程写、擦除文案降级；不能豁免前 11 条。

---

## 6. 仍需主线/用户裁决

- `design/12 §12` 的 provider 幂等矩阵、WorkingMemory 支持性判定边界、预算净收益校准仍开放；不阻塞 S0–S2，阻塞 S6/S7 默认策略。
- `18` extraBody 白名单是产品策略：默认受保护字段需用户确认，不能由实现者放开。
- `14` 跨会话 blob 去重、弱审计、取证级擦除文案默认关闭/禁止，需用户显式选择。

---

## 7. 本次返工修正的结论（相对上一版 19）

1. **取证根纠正**：上一版所有现状行号来自主工作区；本版全部改为目标 worktree 行号，并在文首锁定取证根。
2. **`RunOwnership` 结论纠正**：上一版称运行态只有全局 `isStreaming/runningConvId/abortSignal`，忽略目标已有 `RunOwnership{serial,signal,convId}`、`beginRunOwnership/ownsRun` 与“旧 finally 不清理新流”的测试。本版明确它是进程内所有权资产，但不是持久事实版本。
3. **压缩回滚结论纠正**：上一版只说“恢复 previous checkpoint”；目标实际是双确认持久化后才安装、失败恢复锚点、再次 persist+flush、校验 `stillOwns`、记录 `stale_operation/cancelled/persistence` 等 stage telemetry。本版保留这些语义为 manifest 事务前身，同时指出 `flush` 仍非事务回执。
4. **checkpoint 结论纠正**：上一版按主工作区描述“六节摘要 + 32 位 FNV”；目标已是 v2：128 位四通道指纹、六节结构契约、逐字 `summaryRaw`、metrics、超长不截断、retained 来源校验。裁决改为“可校验六节摘要，但仍不是 WorkingMemory/manifest”。
5. **SteerQueue 细节纠正**：目标 `pushCompact()` 只合并紧邻重复命令，保留 `/compact→文本→/compact`；但仍是内存 FIFO、无 accepted/materialized、两循环起手 clear。
6. **SessionLogService 纠正**：目标已有 `lastWriteError` 与分块流式 `readAll`，但 append 仍静默、无 fsync/序号/CommitMarker，仍只能作派生审计。
7. **测试载体纠正**：目标 `test-storage-review.mjs` 已直接编译真实 `compactWorkHistoryIfNeeded`/`StorageManager` 方法并覆盖 flush 失败回滚、自动裁剪降级、超长摘要、RunOwnership 竞态；本版把它列为 H2 主载体，新增验证应建立其上而不是从零开始。
8. **三构建器顺序确认**：目标行号确为 Completions 1347、Responses 1456、Anthropic 1555；mergeExtraBody 在运行时字段覆盖前这一污染风险原样成立。

## 8. 非目标现场对照（禁止作为实现依据）

主工作区 `C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos` 与目标的差异仅作防混用提醒：

| 项 | 主工作区（非目标） | 目标 worktree |
|---|---|---|
| `executeWorkLoop` | 3359 | **3421** |
| `executeWorkLoopDriver` | 3845 | **3925** |
| `runDriverStep` | 4081 | **4159** |
| 压缩安装 flush | 约 4704 | **4966**，且另有回滚 flush **5001** |
| 三构建器 | 1207/1316/1415 | **1347/1456/1555** |
| 运行所有权 | 无 `RunOwnership` | **有 `RunOwnership`/`ownsRun`** |
| Checkpoint | v1、32 位 FNV、无摘要契约 | **v2、128 位、六节契约 + raw + metrics** |
| 压缩持久化测试 | 较弱 | **`test-storage-review.mjs` 覆盖 flush 失败/回滚/竞态** |

后续所有实现、评审、PR 描述必须只引用目标 worktree 路径与行号；若必须引用主工作区，须显式标注“非目标现场，仅供历史对照”。

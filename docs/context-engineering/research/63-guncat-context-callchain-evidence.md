# 63 — Guncat 现有上下文/压缩调用链实查（对 v7.4 接入面的源码证据）

时间：2026-12-31 UTC（Round 23）
范围：只读 `entry/src/main/ets/` 与 `entry/src/main/ets/common/Constants.ts`；不改应用代码、不构建、不提交代码。
目的：从真实调用入口确认现有上下文从创建、截取、压缩、替换、写盘到请求构造的所有权与状态；核对 v7.4 内核规格的接入面、隐藏状态与缺口。
（本文件编号用 63；Codex remote/WorldState 取证由独立子代理写入 research/62。）

## 0. 结论先行

现有实现（上一轮留下的候选）**不是** v7.4 内核的雏形，而是「UI 历史 + Conversation 内嵌 checkpoint + ChatViewModel 内压缩流程 + 全量 conversations JSON 合并写」的结构：

- 模型可见历史的组装、压缩触发、摘要调用、安装、回滚、自动失败裁剪全部在 **ChatViewModel**（5962 行）里；`Conversation.contextState` 与 `Message[]` 一起存在 UI 会话对象中。
- 不是不可变 transcript/items，没有 `item_delivery`/checkpoint replacement 向量/线程 actor；checkpoint 只存 summary + retained user 要求 + `coveredThroughMessageId` + 前缀指纹，投影时按 UI 消息位置重建。
- 持久化是所有会话的 `guncat_conversations.json` 合并写（800ms timer），检查点与 UI 历史在同一份 JSON 中，但没有 RDB 事务、txn_ledger、postDigest、CAS SQL、oracle 恢复；`flushConversations` 在写盘 in-flight 时直接返回 false，压缩安装把 false 当失败并尝试回滚。
- 自动压缩失败后仍有**确定性裁剪兜底**（从 live window 丢较旧消息并插入一条“上下文压缩失败后的确定性裁剪”合成用户消息），这与 v7.4 的“失败摘要不替换历史 / 不静默降级”目标直接冲突，必须随新内核推翻。
- 当前阈值仍是固定常数（窗口 1,000,000 tokens、比例 0.85、保留 12 条、retained user 16,000/6,000 **字符**上限、总 chars 2,000,000），没有按模型 profile 的动态窗口/hardWindow/grace/summaryWindow/threshold 真值表；也没有 token 账本（usage 锚点仅按 provider/model/protocol 失效后粗估）。
- 多模态/附件（`Message.attachments`、`LoopMessage.image*`、最近 3 条用户消息重注入图片）、Anthropic 签名/redacted thinking/Responses reasoning items 都在 UI/LoopMessage 层；v7.4 的 items 种类与 projection 尚未定义图片/附件/思考签名的精确映射规则（这是实查发现的接入设计缺口，需补规范）。

**结论：不能把 v7.4 作为现有类上的补丁接入；它需要新内核拥有 transcript/checkpoint/预算/恢复，现有 ChatViewModel/StorageManager 的上下文路径必须被替换或改为只读 UI 适配。当前仍无开工自信，且存在下述未闭合设计项。**

## 1. 数据所有权与路径（源码）

| 事实 | 源码位置 |
|---|---|
| `Conversation` 持有 `messages: Message[]` + `contextState: ConversationContextState`，并一起 `toJson/fromJson` | `entry/src/main/ets/model/Conversation.ts:6-69`（contextState 字段:10-11；fromJson:34-37；toJson:57-68） |
| `Message` 是 UI 模型：id/role/content/displayContent/attachments/timestamp/toolCalls/reasoning/thinkingSignature/redactedThinking/reasoningItems/usage 指标；被 ChatViewModel 原地修改 | `entry/src/main/ets/model/Message.ts:7-30`（字段），`toJson` 约 :90+ |
| 当前上下文检查点结构：version/id/trigger/summary/summaryRaw/sections/metrics/coveredThroughMessageId/coveredMessageCount/prefixFingerprint/retained/createdAt/beforeChars/afterChars/model/provider | `entry/src/main/ets/common/ContextCheckpoint.ts:13-112` |
| 当前投影：`ContextCheckpointLogic.project(messages,state)` 只按 `coveredThroughMessageId` 定位覆盖位置并返回 suffixStartIndex；找不到覆盖边界返回未使用 | `ContextCheckpoint.ts:346-359`；`locateCoveredIndex` :269-309 |
| 检查点损坏/前缀变化：ChatViewModel 在 `buildWorkLoopMessages` 中把 `conv.contextState.checkpoint=null; usage=null; persistConversations()`，回退完整 UI 历史 | `ChatViewModel.ets:3211-3218` |
| 模型窗口构造：`buildWorkLoopMessages` 从 `conv.messages` 读 UI 历史；若有 checkpoint，push summary user message（格式化 summary）、retained user 原文，再从 suffixStartIndex 遍历 UI 消息；只给最近 3 条用户消息重注入图片 | `ChatViewModel.ets:3199-3290`（3231-3255 为图片/遍历；3057 `pushUserImageMessages`） |
| assistant 历史重建：复制 ToolCallRecord，空 result 标记中断（并回写 UI `sourceCalls`）；重建 LoopMessage 后 `discardBoundReasoningState()` 清掉思考签名绑定 | `ChatViewModel.ets:3256-3286` |
| 工具结果处理：`applyToolResult` 溢出暂存 + 头尾保留式截断（.spill/）+ meta；UI ToolCallRecord 持久化 | `ChatViewModel.ets:5125` 起；`markToolCallInterrupted` 约 :3170-3205 |
| 旧工具结果确定性修剪：`pruneOldToolResults(messages,1,oldEnd,stats)` 原地改写 live messages | `ChatViewModel.ets:4816-4828`（调用），`:5884`（定义） |

## 2. 压缩流程现状（ChatViewModel 内）

入口与流程：
- `/compact` 唯一入口 `compactCurrentConversation`（`ChatViewModel.ets:2813`），运行中通过 `workSteerQueue.pushCompact()` 排队（2782-2807），安全边界 FIFO 消费（3344-3405）。
- 自动/溢出/手动压缩实际实现 `compactWorkHistoryIfNeeded(messages, force, loopMode, conv, manual, signal)`（4697-5069）：
  1. 固定阈值与固定字符窗口：`Constants.ts:132-158`：
     - `WORK_COMPACT_KEEP_MESSAGES = 12`
     - `WORK_COMPACT_RETAIN_USER_MAX_CHARS = 16000`
     - `WORK_COMPACT_RETAIN_PER_MESSAGE_CHARS = 6000`
     - `WORK_CONTEXT_WINDOW_TOKENS = 1000000`
     - `WORK_COMPACT_OVERFLOW_MAX_DROPS = 8`
     - `WORK_COMPACT_TOKEN_RATIO = 0.85`
     - `WORK_CONTEXT_MAX_CHARS = 2000000`
     `threshold = WORK_CONTEXT_WINDOW_TOKENS * WORK_COMPACT_TOKEN_RATIO`（4703-4706, 5060-5063）。
  2. 自动路径先 `pruneOldToolResults` 原地裁剪旧工具结果（4816-4828），若已 over-budget 解除则直接 returned（4828-4840）；手动路径跳过修剪。
  3. 手动路径先 `repairInterruptedToolCalls(conv,start)` 生成 `ToolCallRepairSnapshot[]`（4800-4805），在 `conv.messages` 上修补中断工具，失败时恢复（4869-4895 / 4995-5008）。
  4. 边界选择：从 `oldEnd` 向前找 `sourceMessageId`，在 `conv.messages` 定位 UI boundary 和 `prefixFingerprint`（4832-4860）。没有稳定边界则失败不安装。
  5. 摘要输入：手动=整个 `messages`；自动=`messages.slice(0,oldEnd)`（4835-4844）。调用 `AgentLoopService.summarizeHistory`（1133-1190）：深拷贝 `cloneLoopMessagesForSummary`、追加 `CompactionSummaryContract.instruction`、`runTurnWithRetry`（带网络重试，重试计 modelAttempts）；若摘要请求 context overflow，**直接丢最旧的非 system 消息继续**（最多 `WORK_COMPACT_OVERFLOW_MAX_DROPS=8`，1170-1185）→ 这是会改变摘要输入/丢历史内容的降级路径，v7.4 的前缀压缩预算不包含这种“丢摘要输入”的语义。
  6. 摘要契约：`ContextCompression.ts` CompactionSummaryContract（FORMAT `guncat_state_summary_v2`、BEGIN/END markers、六节 objective/progress/decisions/evidence/references/next_steps、validateOutput；`ContextCompression.ts:71-251`）。
  7. 保留用户要求：从 UI 历史按 `sourceMessageId` 取原始用户正文，经 `CompactionRetention.select(contents, 16000, 6000, messageIds)` 选入（4880-4899）；`RetainedUserRequirement` 不是 pinned/host facts，没有 pro/con 权限策略。
  8. 构造 rebuilt：[system, formatSummaryMessage(summary), retained preamble+items] + kept `messages.slice(oldEnd)`（4900-4913）。若预算超，**先丢 kept 尾部（自动路径）**，仍放不下返回 `replacement_budget` 失败（4920-4947）。
  9. 创建 checkpoint：`ContextCheckpointLogic.createCheckpoint(...)`（4949-4970）；校验 summary contract 重验、boundary、fingerprint、retained sources；然后 `conv.contextState.checkpoint = checkpoint; usage=null; persistConversations(); flushConversations()`；写盘/own 失败则恢复 previous checkpoint/usage/repaired tools 并再次 persist+flush 回滚（4960-5010）。
  10. **自动失败兜底裁剪**：若 outcome 未 persisted 且为自动路径，则 while over-budget 从 `fallbackTrimStart` 删除消息（`messages.splice`），插入合成 user 消息“【上下文压缩失败后的确定性裁剪】模型摘要未成功安装…已省略 N 条较早执行消息…”（5036-5057）；仅改本轮 live `messages` 数组，不落 checkpoint；标记 trimmed/clear usage anchor/drop thinking signatures（5052-5057, 5069-5076）。

## 3. 并发/所有权（当前不是内核状态机）

- `ChatViewModel` 持有：`runningConvId`（:169）、`workSteerQueue: SteerQueue`（:230）、`compactAtBoundaryRunning`/`compactBoundaryRunId`（:231-232）、`abortSignal`（:251）、`this.isStreaming`、`runningConvId` 等 UI 态。
- 压缩 owns 判定：`let ownsOperation = !signal.aborted && this.abortSignal === signal && this.runningConvId === conv.id`（约 :4863-4866）以及 `stillOwns` 同式（:4968）；这是内存比较，不是持久 state/generation/CAS。
- 取消/抢跑：工作区进入/离开、停止生成、切换会话等处调用 abort/清状态（:3440-3441 等），没有持久 attempt/`delivery_unknown`/Resolve 命令。
- 写盘并发：`StorageManager.saveConversations` 800ms 合并 timer；`writePending()` 若 `writeInFlight` 直接置 `writeAgain=true; return false`；`flushConversations()` 返回 `writePending()` 的 boolean（`StorageManager.ts:52-118`；尤其 :84-99）。因此压缩安装里的 `flushConversations()` 返回 false 可能只是“其他写正在飞行”，但 `compactWorkHistoryIfNeeded` 把它当持久化失败并尝试回滚/重写（`ChatViewModel.ets:4965-5007`）——这是现有代码的确定性脆弱点（未改代码）。

## 4. 持久化现状

- 所有会话存单一文件 `guncat_conversations.json`（`StorageManager.ts:24` `CONVERSATIONS_FILE`）；`writeStore(context, convs)` 全量 `toJson` 写入（StorageManager 约 :118 起）。
- 备忘录/会话存档包含 `messages`（含 toolCalls 的完整 result/meta、reasoning、thinkingSignature、attachments）与 `context`（checkpoint/usage）同一个 JSON（`Conversation.ts:57-68`）。
- 没有：per-session 独立加密 RDB、txn_ledger、RDB 行 CAS、commit 后 postDigest、RecoverStore/epoch fencing、ResumeGc/GC 审计、item_delivery 等 v7.4 存储模型。
- 文件级写入失败/被中断的恢复依赖 `StorageManager` 的主/备存档/tmp 清理（前序报告提到 `StorageManager` writeStore/flush；本次未深入其 tmp 交易细节）；但至少“检查点在 JSON 内 + 合并写 + flush in-flight false”已是与 v7.4 事务协议不一致的确证。

## 5. 模型请求构造（AgentLoopService）

- `LoopMessage`（`AgentLoopService.ts:60-88`）：role/system/user/assistant，content/toolCalls/imageDataUrl/imageFileId/imageUrl/imageBytes/imageMime/imageName/reasoning/thinkingSignature/redactedThinking/reasoningItems/sourceMessageId；注释明确“assistant 工具调用与执行结果都挂在 toolCalls 上，构建请求体时拆成协议消息”。
- 三协议构造：Completions（1345-1410：system，user 多模态 parts，assistant tool_calls + role tool 顺序）、Responses（约 1453-1510：reasoning/function_call/function_call_output）、Anthropic（约 1554-1621：tool_use/tool_result，thinking blocks/signature）；
- 摘要 `summarizeHistory` 直接复用同一协议请求构造（1133-1190），即摘要模型与主协议/模型共享 `this.apiConfig`（没有 summaryProfile/summaryWindow 独立配置）；这是 v7.4 的 `summaryProfile` 接入要替换/改造的点。
- 关键：当前请求装配没有 `projectVisible(E, profile)` 纯函数/`COVERED_VISIBLE`/`request_digest`；系统提示由 `modeSystemPrompt(loopMode)` 每次拼接（3215 行 system 插入），运行时还有 GuncatUiPrompt/ProjectInstructions 等项目指令/合成前缀（`AgentLoopService.ts` 工具定义与 prompt 构造处，约 :399 等），v7.4 尚未定义“运行时合成前缀（项目指令/UI 提示）如何与 base instructions/tools 一样按 profile 投影、不写入 transcript”的映射。

## 6. 对 v7.4 规范的实际缺口（必须补设计/验证的项）

1. **多模态/附件（新缺口，未闭合）**：`LoopMessage`/`Message` 有图片 dataUrl/fileId/url、Attachment 列表；当前只在最近 3 条用户消息重注入图片（ChatViewModel 3250-3255），历史图片通过工作区找回；`Conversation.attachments` 存于 UI JSON。v7.4 的 `items.kind` 只有 user_message/assistant_message/reasoning/function_call/function_call_output/compaction_summary/memory_context/interrupted_turn_marker/host_context，没有 image/attachment 的 kind、range、replay budget、file_id/URL 生命周期、跨协议投影规则；也没有“压缩后图片是否重注入/预算记账”规则。**这应在 v7.4 中补一节或明确 v1 排除并声明能力边界**；否则移动端真实长程任务（view_image/附件分析）的语义不完整。
2. **思考签名/reasoning 绑定**：当前 `LoopMessage` 支持 DeepSeek `reasoning_content`、Anthropic `thinkingSignature`/`redactedThinking`、Responses `reasoningItems`，但历史重建一律 `discardBoundReasoningState()`（防旧签名绑定旧前缀 400）。v7.4 `projectVisible` 只说“剥离不兼容协议字段并记录 unbound”，未规定 thinkingSignature/reasoningItems 的 per-protocol 回传/剥离/缓存前缀处理；需映射并纳入协议切换测试。
3. **系统提示与合成前缀**：当前 system + GuncatUiPrompt/ProjectInstructions/技能注入等运行时前缀每次重建；v7.4 说 base/system/tools 不入 transcript，但未写这些合成的 developer/host 前缀如何进入 profile/projectVisible 及是否缓存、是否出现在摘要上下文（应不进 transcript）。
4. **摘要输入降级**：当前 `summarizeHistory` overflow 时丢最旧消息直至 8 条；v7.4 不允许静默改变摘要输入（前缀 plan 若装不下返回 BLOCKED_SUMMARY_WINDOW）。接入时不能保留旧降级。
5. **自动失败兜底裁剪**：当前失败后 trim live window + 合成提示消息；v7.4 必须删除此路径，用 try-compaction/TURN_PLAN/no-prefix 真值表/`BLOCKED_CONTEXT_CAPACITY` 或压缩安装事务代替；否则 silently dropped 历史与 v7.4 语义冲突。
6. **保留用户要求的硬约束**：当前 `CompactionRetention.select` 是字符上限（16000/6000 字符）按内容选择；v7.4 是 R_user token 预算（20k/15% hardWindow）+ pinned_constraint host facts + AskUser output pin；接入时旧 `retained` 字段/算法不兼容，需要迁移映射（旧 retained 可转 host/user item 或仅作为历史）。
7. **阈值与 usage 锚点**：当前固定 1M tokens/0.85/2M chars/12 keep；无 profile hardWindow/grace/summaryWindow；`ContextUsageAnchor` 以 provider+model+protocol 匹配并在切换后失效（`loadWorkUsageAnchor` :3289-3308），但只用于估算 display/threshold，不是 v7.4 的 `windowEstimate`/providerUsage 分离和预算账本。必须推翻旧常数和 UI 逻辑。
8. **事务/并发协议**：当前合并写+flush bool+ViewModel 布尔为事实上的并发控制，不能在其上补 CAS；v7.4 单 actor/RDB txn_ledger/postDigest/RecoverStore 需要替代整个上下文持久化路径（UI 历史可保留为展示/迁移输入，但模型可见历史与 checkpoint 必须以 kernel 为唯一权威）。
9. **协议切换与历史重建**：当前 `promptBuilder`/`AgentLoopService` 直接按当前 apiConfig 组装；切模型/协议时 thinking signature 清、usage anchor 失效，但没有 attempt profile hash/projection fingerprint、request_digest、旧 in-flight 取消/unknown 处理（这些是 v7.4 已有但在现有代码中不存在）。
10. **工具结果截断/存储**：当前 `applyToolResult` 溢出写 `.spill/`（工作区相对路径）并 head-tail 截断后写回 ToolCallRecord.result；`meta`（diff/artifacts）持久化；v7.4 的 items/function_call_output + payload_refs + live vs full payload + `MISSING_PAYLOAD` 需要明确与 `.spill` 的映射（spill 是模型可取回的文件，不等于 v7.4 external payload store；两者关系/去重/GC 需定义）。

## 7. 对开工判断的影响

- 已证实：v7.4 不是对现有 ViewModel 的局部修补；接管点包括 `buildWorkLoopMessages`（3199-3290）、`compactWorkHistoryIfNeeded`（4697-5069）、`StorageManager` conversation JSON 合并写（`StorageManager.ts:52-118`）、`AgentLoopService` request builders/summarizeHistory（1345-1630 / 1133-1190）、以及 tool result `.spill` 应用（ChatViewModel:5125 起）。需要一次性替换/重建，与用户“允许完全性大幅重构/推翻旧模型”一致。
- 未闭合：上述 §6 第 1/2/3/10 项是**接入前的设计缺口**（尤其多模态/附件与思考签名/合成前缀），在未写入 v7.x 前不能声称“语义完整”；也再次说明现在不能开工。
- 建议下一步：主线把 v7.4 补成 v7.5（加入 image/attachment/thinking-signature/synthetic-prefix/spill-payload 的明确模型或 v1 排除声明）；同时等待 `codex-scope-evidence` 的 research/62（remote compaction / WorldState / rollout pagination / legacy ThreadRolledBack）合并；再补一份可执行验证体系设计（不建代码目录，先作为设计文档）；最后把 §11 产品裁决 + 真机探针/验证许可交用户。

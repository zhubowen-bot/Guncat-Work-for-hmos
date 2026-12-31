# 对抗审查：Guncat 上下文内核目标架构 v1

时间：2026-12-30 UTC
性质：只读对抗审查；不修改仓库，不写实现。核对对象包括 v1 设计稿、00-04 报告，以及 Guncat/Codex 源码。
结论：**v1 不能直接进入实现。** 第 1、2、3 项是会推翻当前方案的否决级缺陷；第 4、5、6 项会造成可复现的可用性、成本或正确性事故。建议 v2 先删改本文第 8 节列出的条款，再谈模块落地。

---

## 1. 完整 replacementHistory + 全量主存档：移动端不可承受的物理模型

### 1.1 反例：一次 200 步工作任务把写入放大到 GB 级

v1 §3.2 要求 `replacementHistory` 是“完整模型窗口”，§7 又要求主存档全量代次提交。Guncat 现有常量使这个组合不是理论风险：

- `WORK_MAX_STEPS = 200`，`WORK_CONTEXT_MAX_CHARS = 2,000,000`，`WORK_CONTEXT_WINDOW_TOKENS = 1,000,000`，压缩阈值 85%（`entry/src/main/ets/common/Constants.ts:105,151,156,160`）。
- 单条工具结果可到 `WORK_RESULT_MAX_CHARS = 12,000`，旧结果 prune 后仍可留 `WORK_PRUNE_RESULT_MAX_CHARS = 2,500`（`Constants.ts:111,162`）。
- UI 历史里的 assistant 消息携带 `toolCalls[].result`，`Message.toJson()` 全量序列化（`entry/src/main/ets/model/Message.ts:90-116`）。

取一个保守场景：200 步，每步 1 条 assistant，平均正文+思考 2,500 字符、2 个工具调用、每个结果 3,000 字符。单会话 UI 历史约：

```
200 × (2,500 + 2 × 3,000) ≈ 1.7 MB
```

若工具结果平均打到 12,000 字符上限，则约 5.3 MB；图片内联、附件、reasoning 尚未计入。10 个此类会话的全量主存档就是 **17-53 MB**，而 `StorageManager.writeStore` 每次写的是**全部会话**，不是当前会话（`entry/src/main/ets/data/StorageManager.ts:152-218`）。

`ChatViewModel` 每步至少在 usage、assistant、工具结果、turn 边界多次调用 `persistConversations()`；800ms 合并只能消掉“快于 800ms 的连续调用”，不能消掉“每步一次全量快照”。按保守的每步一次有效写入估算：

| 项目 | 数量级 |
|---|---:|
| 单次主存档写入 | 17-53 MB |
| 200 步任务总写入 | **3.4-10.6 GB** |
| 按 100-300 MB/s 顺序写折算 | 11-106 秒纯写入，不含 JSON 序列化/GC |
| v1 再加 intent/stage/trailer/目录 fsync | 每事务约 3-4 次 fsync；200 事务约 600-800 次 fsync |

这不是“优化问题”，而是闪存磨损、切后台超时和主线程卡顿的直接来源。v1 §7 还要求 `intent -> stage -> commit -> apply -> receipt`，若每个工具结果都成为事务，fsync 次数还会再乘数倍。

### 1.2 反例：replacementHistory 让同一批尾部内容被反复复制

压缩后窗口是 `summary + retained + kept`，其中 `kept` 是最近 `WORK_COMPACT_KEEP_MESSAGES = 12` 条原文（`Constants.ts:132`）。这 12 条完全可以各自带 12,000 字符工具结果，因此一个 replacement 仅 kept 部分就可达 **约 300 KB-1 MB**，还没算 summary、16,000 字符 retained 和 envelope metadata。

v1 §3.3 规定 checkpoint 链“只追加”，没有链压缩/GC；§3.2 又要求每条 replacement 完整。于是：

- 第 N 次压缩保留的 12 条，与第 N-1 次 replacement 的尾部高度重叠，但物理上整份再存一次；
- 旧 replacement 永不删除，重复部分长期占 70% 以上；
- 连续压缩 5 次，一个会话可新增数 MB“窗口副本”，而这些原文本来就在真实历史里。

更严重的是恢复内存：全量 JSON 文本、解析对象图、stage 候选文本同时存在时，峰值是存档体积的数倍。50 MB 存档在移动端 ArkTS 堆上很容易把峰值推到数百 MB；v1 没有写预算、链保留策略或大对象外置策略。

### 1.3 必须替换成的物理模型

“replacement 必须完整到可直接作为下次请求窗口”应是**逻辑性质**，不能是物理复制。建议 v2 改为：

1. **按会话分段的追加日志 + 周期 manifest**：真实历史按 `conversationId` 分段追加，主清单只记录 generation、segment 引用、hash、appliedLogSeq；不再每事务重写全库。
2. **结构共享 replacement**：物理存 `{baseCheckpointId, summaryBlobHash, retainedRefs[], suffixItemIds[], projectionVersion}`，由纯函数物化出完整 `replacementHistory`。相邻 checkpoint 共享未变化条目。
3. **大内容 blob 化**：工具结果、reasoning、图片等按内容 hash 存独立 blob；envelope 只存引用。blob 有引用计数和 GC，隐私删除可显式 secure erase。
4. **有界 checkpoint 链**：默认只保留最近 K 个可恢复 checkpoint、当前 resume 引用 checkpoint，以及用户显式 pin 的 checkpoint；其余合并进基线快照。
5. **写入预算写进设计**：例如“每步只允许一次事务、p95 业务追加 <= 256 KB、全量基线每 20-50 个事务或累计 5-10 MB 脏数据才做一次、后台压缩不阻塞输入事务”。达不到预算的实现不得合入。

否则 §11 的“200+ 步成本曲线可解释”会先被磁盘和内存证伪。

---

## 2. ArkTS 单线程 + async：v1 的 CAS/串行 mutate 边界不闭合

### 2.1 反例 A：把锁持有跨 await，会阻塞插话并可能自死锁

ArkTS/JS 的“单线程”只保证**同步段**不交错，不保证 async 函数原子。v1 §4.2 的“单一 `ContextKernel.mutate()` 串行执行状态迁移；网络/摘要在 mutate 外”没有说明 commit 的 await 是否在 mutate 内。

若实现成“mutate 占住串行权 -> await 主存档 commit -> 再安装 live”，则：

1. 压缩 commit 的 fsync/rename 期间，用户插话、停止、工具结果回写全部排队；
2. commit 的 apply/receipt 若回调 `mutate()`，而回调又被 commit 等待，形成**自死锁**；
3. 即使不死锁，移动端一次 50 MB 写入也足以让“插话”数百毫秒到数秒无响应。

这直接违反 §4.3 的输入 FIFO 体验，也违反 §5“准备/安装分离”的初衷。

### 2.2 反例 B：锁不跨 await，只做前置 CAS，会丢已提交输入

若为了不阻塞而释放串行权，只保留“Validating 时 CAS 通过”，则存在以下合法交错：

| 时刻 | 事件 |
|---|---|
| t0 | 压缩候选基于 `historyVersion=7, prefixLength=100, inputRevision=3`，校验通过 |
| t1 | 压缩开始 `await stage/commit`，把“真实历史 + checkpoint”整份快照写入 |
| t2 | 用户插话事务提交：InputMailbox 与真实历史都追加 sequence=101，`inputRevision=4` |
| t3 | 压缩事务后提交，以 t0 的整份历史快照覆盖主存档 |
| t4 | 压缩安装 live；sequence=101 在主存档中消失，但 UI/队列曾显示它已入队 |

v1 §5 的 Committed 写“新真实历史（如有）+ checkpoint + 应用水位 + 会话状态”，恰好给这种整快照覆盖留下空间。§11.A 只要求“两个 replacement 不互相覆盖”，没有覆盖“replacement 事务覆盖普通 append 事务”。

### 2.3 反例 C：把 inputRevision 放进 CAS 会导致活锁

v1 §4.1 要求压缩 CAS 额外校验 `inputRevision`。但用户每插话一次它就 +1，而摘要请求可能持续数秒。连续插话/工具注入会让每个候选都 stale；自动路径再退去确定性裁剪。结果是：**越活跃的任务越不可能安装摘要，越容易被裁掉早期历史**，与“保留工作记忆”的目标相反。

### 2.4 必须写进 v2 的并发条款

1. `mutate` 只能是**无 await 的同步 reducer**；所有 I/O 是 reducer 之外的 effect。effect 完成只能投递新命令，不能重入当前 mutate。
2. 命令队列必须有因果令牌 `commandId/expectedAppendSeq/txnId`；完成命令只有在仍是队首事务时才能安装。
3. CAS 与内存安装必须在**同一次同步 drain** 中完成；commit 返回后必须重新校验，而不是沿用 Validating 结果。
4. 增加独立的 `appendSeq`（每次真实历史 append 都 +1）。`historyVersion` 管重写，`appendSeq` 管追加；只靠 `prefixLength` 不能识别同长度截断、编辑或替换。
5. **压缩事务禁止写真实历史全量快照**，只写 checkpoint/manifest；真实历史由 append 事务拥有。这样 suffix 增长可以 rebase，用户插话不必使候选失效。
6. `inputRevision` 不应作为“任意变化即拒绝”的全局 CAS。正确条件是：base prefix 未变、pending 起点 sequence 仍被完整保留；新 pending 由安装时合并。
7. 必须给反例 A/B/C 建模型检查测试，而不是只测“两个 replacement 竞争”。

---

## 3. 迁移 `sampledThrough=0`：会把旧会话永久卡死在“全部未投递”

### 3.1 反例：首请求溢出，压缩又不能摘要，形成不可恢复死锁

v1 §10 规定所有导入项 `sampledThrough=0`；§4.3 又规定未投递输入必须整体保留，顺序为 `replacement -> unsampled -> subsequent`。

对一个已有 200 步、1.7-5.3 MB 的旧会话，迁移后所有条目都是 unsampled，于是：

1. 第一次正常请求就要发送完整历史；若超过模型窗口，响应无法记录，`sampledThrough` 无法推进；
2. 即使触发压缩，所有历史都是 pending，replacement 只能是 `summary + 全部历史`，比原窗口更大；
3. Validating 的预算校验必败，自动路径转入确定性裁剪；
4. 若实现遵守“pending 不得丢”，则裁剪也不能推进，任务永久超预算；若实现允许裁 pending，则直接违反 §4.3。

**结果：老用户升级后，长会话要么第一轮就失败，要么被裁掉早期目标；没有一条路径能自然恢复到正常 sampledThrough。**

### 3.2 可实施的迁移方案

1. 引入 `deliveryConfidence: proven | legacy_assumed | unknown`，不要只用 0/非 0 表达。
2. 迁移时按 UI 事实建立**基线水位**：最后一个完整 user→assistant/tool turn 的末尾视为 `legacy_assumed_sampled`；只有末尾不完整 turn、空工具结果、明显中断的尾部才保持 pending。
3. 压缩保留规则使用 `pendingStartSequence`，不是“`sampledThrough=0` 的全部历史”。`legacy_assumed` 前缀允许被摘要，但必须在事件中记 `legacy_assumed_compacted`。
4. 首次请求前先做一次**本地可降级的迁移投影**：超预算时先摘要 assumed 前缀；无网络则确定性裁剪 assumed 前缀，保留最后 N 个完整 turn 和 pending 尾部，并记录 `legacy_degraded`。不能把首次网络请求当成唯一推进水位的机会。
5. 验收用例必须包含：“断网启动一个 2MB 旧会话，首屏可继续、pending 尾部不丢、投影不超预算、恢复幂等”。

---

## 4. “最新 checkpoint 失败不回退旧 checkpoint”会把可恢复故障升级成任务损失

### 4.1 反例：单个 bit 损坏导致离线会话不可用

v1 §3.3 规定最新 checkpoint 校验失败时，不回退旧 checkpoint，而是保留完整真实历史、重新构建窗口。

真实场景：

1. checkpoint N 完整可用，覆盖前 150 步；
2. checkpoint N+1 只因 payload 一个 bit 损坏；其后只有 2 条真实消息；
3. 用户在地铁/飞机打开会话，无网络。

此时从 N 回放 N..N+1 的 suffix 完全可恢复；但 v1 选择“完整真实历史重建”，而完整历史可能 5 MB、已超窗口。重建后还要重新摘要，离线又无法摘要。最终结果是：**一个可局部恢复的坏块，变成整段长任务不可继续。**

即使在线，这也强制一次全量重摘要，带来额外模型费用、时延和新摘要前缀，直接损失 prompt cache。

### 4.2 设计误读了 Codex 的适用条件

Codex 不信任坏最新 checkpoint 而全量 replay，是因为它有 append-only rollout 作为完整重建基底。Guncat 的“真实历史”并不完整保真：`reasoning` 落盘截到末尾 20,000 字符、`argsJson` 超 32KB 被替换、heavy 时附件 dataUrl/thumbnail 被剥离（`StorageManager.ts:591-721`）。因此“完整真实历史”既可能超窗，也不等于原模型窗口。

### 4.3 必须采用的裁决规则

把“物理损坏”和“语义失效”分开：

| 条件 | 动作 |
|---|---|
| 最新记录校验失败，旧 checkpoint 的 `rollbackEpoch` 等于当前 epoch，且其 base prefix hash/appliedLogSeq 能匹配当前历史 | **回退到最新有效 checkpoint + 回放 suffix**，记录 `degraded_checkpoint_fallback` |
| 发生过 rollback/reset，旧 checkpoint 属于旧 epoch | 禁止旧 checkpoint 复活，按当前真实历史重建 |
| 链中间缺失但前后 hash 能接上 | 允许跳过损坏记录，按有效链恢复 |
| 无任何有效 checkpoint | 才全量重建；超预算时走本地确定性降级，不依赖网络 |

“最新失败不回退”只能用于**语义失效**，不能用于 bit rot。否则 v1 的可用性边界不成立。

---

## 5. ProtocolBinding 在三协议下不可由一个 requestFingerprint 可判定

### 5.1 反例：同一个 envelope 投影，三种不同请求前缀

v1 §3.4 用 `bound = 生成前缀与当前投影前缀在协议相关内容上相同` 定义绑定，但没有定义指纹。现有构建器证明“协议相关内容”不是同一份 canonical JSON：

- Completions：system 是首条 message；assistant 拆成 `reasoning_content` + `tool_calls`，结果是 `role:'tool'`（`AgentLoopService.ts:1206-1265`）。
- Responses：system 进 `instructions`；reasoning item 插在 assistant 前；工具是 `function_call/function_call_output`；官方 OpenAI 与兼容端点的 `allowPlainReasoning` 不同（`AgentLoopService.ts:1314-1392`）。
- Anthropic：system 是顶层字段；tool result 变成 user 的 `tool_result` block；相邻同角色会合并；thinking block 是否发送取决于签名、历史标记和 `allowUnsignedHistory`（`AgentLoopService.ts:1414-1522,1587-1615`）。

所以“envelope 内容相同”既不推出“请求前缀相同”，反之亦然。

### 5.2 误判/漏判的具体例子

| 变化 | 若指纹覆盖整个 envelope/canonical history | 若指纹只覆盖文本/摘要 | 正确判定 |
|---|---|---|---|
| 修改 `displayContent`、`tokenSpeed`、UI 时间戳 | 误判为前缀变化，reasoning 全部失效 | 可能漏判 | 二者都不应影响模型发射前缀 |
| Anthropic 官方 baseUrl 切到兼容代理，provider/model 字符串不变 | 若不含 endpoint class，漏判 | 漏判 | `isOfficialAnthropic` 改变无签名 thinking 是否发射，必须解绑 |
| Responses 官方/兼容端点切换 | 若不含 `allowPlainReasoning`，漏判 | 漏判 | reasoning item 发射形态改变，必须解绑 |
| 工具 `argsJson` 超过 32KB，重启后被 `capReasoning` 替换 | 用旧指纹会漏判；重算则误判 | 漏判 | 发射内容真实改变，必须解绑，且要避免 live/restored 漂移 |
| 压缩只清空 `reasoningItems`，正文不变 | 若不含协议字段，漏判 | 漏判 | Responses 前缀已变，必须解绑 |
| 修改 `sampledThrough`/provenance metadata | 误判 | 可能漏判 | 不应影响发射前缀 |

v1 还把 usage 锚点的 `requestFingerprint` 与 reasoning 的 `bindingPrefixHash` 混在一个 `ProtocolBinding` 里。二者目标不同：usage 指纹关心“本次请求 token 账是否可比”，reasoning 绑定关心“签名对应的发射前缀是否逐字节相同”。一个哈希同时承担两职，必然既过度失效又漏掉协议发射差异。

### 5.3 可实施的指纹方案

1. 定义**每协议发射投影** `projectForRequest(protocol, endpointClass, model, projection)`，指纹只对投影后的有序发射单元计算，metadata 永不进入。
2. 发射单元至少包括：system/instructions、工具 schema 规范化 JSON、role、实际 content parts、tool call `id/name/args`、tool result `id/body`、实际发射的 reasoning/thinking/redacted 字段。
3. 用前缀链：`h[0]=H(protocol, endpointClass, toolSchemaHash, systemHash)`，`h[i]=H(h[i-1], emissionHash[i])`。每条 assistant 保存它对应的 `bindingPrefixHash=h[i]`，才能判定“这条签名是否仍绑定当前前缀”，而不是只给整请求一个哈希。
4. `endpointClass` 必须包含 `officialOpenAI/officialAnthropic/allowPlainReasoning/allowUnsignedHistory/thinkingEnabled` 等**实际改变发射**的开关；`baseUrl` 至少归类后进入指纹。
5. 拆成两个值：`usageRequestFingerprint`（token 相关）与 `reasoningBindingPrefixHash`（签名相关）。协议切换时默认所有 reasoning 状态 unbound，只保留可展示文本；不要跨协议“翻译签名”。
6. 工具配对使用独立于协议的 canonical `callId`，合成 aborted 结果用固定 namespace UUIDv5；三协议只改变包装，不改变配对身份。

验收必须覆盖：同一会话在三协议间切换、官方/兼容端点切换、压缩前后、重启前后，均不得出现孤儿 tool result、非法 signature、明文/加密 reasoning 错发。

---

## 6. 缺少结构化工作记忆：六节摘要不能防止逐代变糊

### 6.1 反例：硬约束在第三次压缩后消失

v1 §11.E 要求“目标/约束/决策/证据/产物/下一步可恢复”，但模块表里没有工作记忆，只有 `SummaryArtifact` 和 retained 文本。§3.2 又允许连续压缩基于上一条 replacement 构造下一条。

具体衰减路径：

1. 用户第 1 条消息 8,000 字符，硬禁止写在中段。retained 单条上限 6,000 且 `cutMiddle` 保留头尾，中段禁止项先丢（`CompactionRetention.ts:55-83`，`Constants.ts:137`）。
2. 第一次摘要可能从完整历史提炼出该禁止项；第二次摘要的输入是“第一次 summary + suffix”，第三次又摘要第二次 summary。
3. 每次都是有损改写。到第三次，条目可能退化成“遵守用户约束”；原路径、命令、错误码、产物位置已不可恢复。
4. v1 的 Validating 只校验“六节齐全/预算/配对/投递顺序”，**不校验任何事实是否仍在**。格式完整但内容漂移的摘要会一路通过。

工具证据也一样：`read_file` 得到的路径、失败命令的退出码、已验证结论，可能先被 prune 截断，再被摘要泛化。没有 `sourceRefs` 就无法证明“已验证”仍然有证据。

### 6.2 必须新增 WorkingMemory，而不是继续加摘要提示词

建议 v2 在 `ContextSession` 下增加独立 `WorkingMemory`，与主存档同事务提交，模型窗口只放它的有界渲染视图。最少条目：

- `Constraint`：`id, sourceMessageId, exactQuote, scope, hard|soft, status, revokedBy`
- `Decision`：`id, chosen, rejected[], rationale, sourceRefs[], supersedes`
- `Evidence`：`id, claim, sourceRefs[](messageId/toolCallId/filePath+contentHash), verified|inferred|unverified`
- `Artifact`：`path, operation, contentHash, version, lastVerifiedSeq`
- `FailureAttempt`：`signature, attemptedFix, outcome, count`
- `OpenLoop`：`question, nextAction, blockedBy, owner`

防糊机制必须是**棘轮**而不是“提示词要求详细”：

1. 每次压缩必须产出 `memoryDelta`；旧 active 条目只能 `carried / mergedInto / superseded / tombstoned` 四选一，禁止静默消失。
2. `hard constraint`、未完成 open loop、仍存在的 artifact 不得被摘要器单方面删除；只有用户显式撤销才能 tombstone。
3. `Evidence.sourceRefs` 必须能在真实历史或工作区 hash 中解析；悬空引用使候选校验失败。
4. 校验失败不安装模型摘要，退化为“旧 WorkingMemory 规范化渲染 + 新事件增量”，保证不丢硬约束。
5. 规范化稳定排序、稳定 ID；摘要只是渲染结果，不是事实源。大证据按需检索，不全塞 prompt。
6. 增加“连续 10 次压缩后，所有 hard constraint/artifact path/failure signature 仍逐字存在”的审计测试。

Codex 的 `RetainedContext` 正是独立于模型窗口的 host-owned facts（01 报告 §1.1、§8.9）。v1 只借了 replacement，却漏掉了这块，是结构性缺口。

---

## 7. 最应该先删除/替换的现有模块顺序

按“先移除错误事实源，再解除接线阻塞”的顺序，不建议从 UI 或提示词开始。

1. **`entry/src/main/ets/data/StorageManager.ts` 的提交核心**：`writeStore`、`commitTempFile`、`loadConversations` 的 tmp 优先、`flushConversations/writePending` 的布尔语义。保留 Preferences/配置部分。理由：幻影 checkpoint、丢 append、`.bak` 隐私残留都源于这里；不先换提交协议，ContextKernel 只会继承假提交。
2. **`entry/src/main/ets/viewmodel/ChatViewModel.ets` 的上下文所有权**：`compactWorkHistoryIfNeeded`（约 4565-4798）、`buildWorkLoopMessages`（3178）、`recordWorkUsage/loadWorkUsageAnchor/clearWorkUsageAnchor`（3257-3283,4551）、`consumePendingSteerActions`（3288）、`pruneOldToolResults`（5559）。UI 壳可留，这些方法必须整体移出，不能继续加防线。
3. **`entry/src/main/ets/common/ContextCheckpoint.ts` 与 `CompactionRetention.ts` 的运行时地位**：只保留为 legacy migration reader。前缀指纹 CAS、summary+retained、coveredMessageCount 不是新内核边界；继续扩展会把 v1 的错误模型固化。
4. **`entry/src/main/ets/service/AgentLoopService.ts` 中 `LoopMessage` 兼任历史账本的角色**：保留三协议请求构建器，但把它降级为请求 DTO；历史 envelope、协议发射投影、绑定指纹移到新 Projection。否则 `imageDataUrl/imageBytes/sourceMessageId/reasoningFromHistory` 等瞬态/UI 字段会继续污染事实模型。
5. **`entry/src/main/ets/service/SessionLogService.ts`**：静默 append、无 seq/hash/txnId、`readAll` 截 2MB 的实现替换为可校验 journal；它必须跟主存档 appliedLogSeq 绑定，不能继续独立宣称事实。
6. **双循环与输入队列收尾**：`ChatViewModel` legacy loop、`executeWorkLoopDriver/runDriverStep`、`WorkLoopDriverBridge` 收敛为一条命令主链；`SteerQueue.ts` 由 InputMailbox 取代。放在存储和上下文所有权之后，避免同时改太多行为。

不建议先删 `WorkLoopDriver.ts`/`WorkLoopStateMachine.ts` 这类纯逻辑，也不建议先动 `Constants.ts` 的冻结取值。`PromptBudget.ts` 与 `ContextCheckpointLogic.estimateTokens` 的估算口径不一致（中文 1 字≈1 token vs 字符/2），应在 BudgetLedger 落地时一并退役，避免第三套账本。

---

## 8. v2 必须先改的条款与否决性验收

| v1 条款 | 必须修改 |
|---|---|
| §3.2 完整 replacementHistory 物理存储 | 改为逻辑完整、物理结构共享；给出写入/磁盘/内存预算 |
| §3.3 最新失败不回退 | 区分物理损坏与 rollback/reset 语义失效；允许有效旧 checkpoint + suffix |
| §4.1 CAS 含 inputRevision | 引入 appendSeq；pending 合并代替全局失效；CAS 与安装同同步段 |
| §4.2 mutate 串行 | 明确同步 reducer/异步 effect 边界、禁止重入、完成命令因果校验 |
| §5 Committed 写真实历史+checkpoint | 压缩事务只写 checkpoint/manifest；真实历史由 append 事务拥有 |
| §10 全部 sampledThrough=0 | legacy assumed baseline + pendingStartSequence + 断网迁移降级 |
| §3.4 单一 ProtocolBinding/requestFingerprint | 每协议发射投影、前缀链、usage/reasoning 双指纹、endpointClass |
| §2 模块表 | 新增 WorkingMemory；摘要只是渲染视图，压缩必须提交可校验 memoryDelta |

以下任一测试不能通过，就不应进入编码：

1. 200 步、10 会话压力下，记录总写入字节、p95 commit 时延、峰值堆；不能达到第 1.3 节预算。
2. 模型检查覆盖第 2 节三个交错，证明用户插话不丢、无自死锁、连续插话不导致反复裁剪。
3. 断网迁移 2MB 旧会话，首次投影可继续且 pending 尾部完整。
4. 注入最新 checkpoint bit 损坏，离线仍能从旧 checkpoint 恢复；rollback 后旧 epoch 不复活。
5. 三协议/官方兼容端点切换后，签名与 reasoning 发射无漏判、无误判。
6. 连续 10 次压缩后，hard constraints、证据引用、产物路径、失败签名逐字可审计。

**总判定：v1 的方向（真实历史/投递/准备安装/事实投影分离）是对的，但物理存储、并发边界、迁移水位、恢复裁决、协议指纹和工作记忆六处没有闭合。按现稿实现，最先崩的不是摘要质量，而是写入放大、迁移死锁和假原子性。**

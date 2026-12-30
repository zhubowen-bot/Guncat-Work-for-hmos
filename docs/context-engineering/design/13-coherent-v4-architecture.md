# 设计 13：连贯的 v4 目标架构（对抗修订版，禁止据此直接编码）

> **[SUPERSEDED — 2026-12-31]** 本文的存储/事务/保留章节（§9 自建 Journal 帧格式/CommitMarker/链/段、§9.4 CommitUnknown、§9.5 GCJ-1、§9.6、§10 Merkle closure/RetentionManifest 授权/代次/快照）已被 `design/21-storage-route-decision.md` 与 `design/22-coherent-v5-architecture.md` 取代，禁止作为实现依据。本文 §3-§8、§11-§13 的逻辑协议在 v5 复审通过前继续作为历史参考与反例来源保留。全文不删除。

时间：2026-12-30 UTC
状态：用户明确要求当前阶段只做调研、设计与审稿；本文不授权实现。
定位：收敛 `design/12` 与 `research/13-22`，作为后续实现和对抗审查的唯一主线候选。
边界：不改 Guncat 仓库；不建代码目录；不构建；不提交；不修改预算常量。

## 0. 文档效力

本文与旧稿冲突时，以本文为准。

- `design/12` 保留为 v3 历史候选；
- `design/00-11` 只保留取证和演进价值，其中 `pendingRange`、统一 FIFO、单帧自提交、单一 requestFingerprint 等条款不得实现；
- `design/18` 是并行代理误建的冲突主线，仅保留为历史合并稿；其残留工具交错顺序、旧迁移行号和旧向量状态不得作为实现依据；
- `research/13-22` 是本文的详细证明和反例来源；
- `research/20` 是第一轮组合对抗审查，`research/21` 是阶段成熟度评估；二者中的状态描述若与本文冲突，以本文和最新复审为准；
- 任何实现必须同时满足本文和对应研究稿的具体协议；实现者不得在旧条款之间自行挑选。
- `research/19` 已按目标 worktree 重新取证；主工作区只作非目标现场对照。

## 1. 目标与非目标

目标是移动端长期工作记忆基础设施：数百步、数小时、多次压缩、进程重启、用户插话、模型/协议切换后，仍能恢复同一工作的目标、硬约束、决策、证据、产物、剩余步骤；同时解释 token、调用、费用、保留和丢弃。

不是目标：

- 更长的六节摘要；
- 保留旧数据结构以减少 diff；
- 把主流程跑通当成正确性证明；
- 跨进程 exactly-once 投递；
- 当前阶段直接编码；
- 宣称已经达到 Codex 同级。

## 2. 八层结构

1. **接入层**：`AcceptInput`、工具回执、宿主事实、控制命令；只接受与定序，不压缩。
2. **事实层**：每会话单写者 Journal，记录 accepted/materialized/sampled/response/tool/compaction/rollback/branch/protocol switch/retention。
3. **工作状态层**：宿主权威 `WorkingMemory`，模型只提交 delta。
4. **窗口投影层**：真实历史 + 安全前缀 replacement -> RequestPlan -> ProtocolDraft -> FinalEmission。
5. **预算层**：上下文账、计费账、价值账；统一口径、真实 usage 校准。
6. **事务层**：同步 reducer + 异步 effect + 单写者 JournalSequencer + 独立 CommitMarker。
7. **保留层**：认证根/语义根/运行根、RetentionManifest、分页 Merkle closure、隐私代次。
8. **审计层**：事件即事实，能重建因果、成本、保留/丢弃、恢复一致性。

UI、AgentLoop、协议适配器只能通过内核命令和只读投影访问上下文。

## 3. 三序列与事实分流

### 3.1 三序列

- `ingressSeq`：所有外部命令/事实的持久化全序，只用于审计、恢复和入口幂等；
- `mailboxSequence`：可能进入模型历史的用户/上下文输入顺序；
- `historySequence`：真实模型历史顺序。

三者不得互相推导。

### 3.2 事实分流

所有事实先经同一 `JournalSequencer` 定序持久化，之后按类型分流：

| 事实 | 进入模型历史 | 进入 mailbox | 采样屏障 | 说明 |
|---|---|---|---|---|
| `InputAccepted` | 否，物化后才进入 | 是 | 否 | 用户/系统上下文输入 |
| `ToolExecutionCompleted` | 否，只进事实层 | 否 | 是 | 宿主已发生事实；封口后才生成历史 result |
| `ControlAccepted` | 否 | 否 | 否 | `/compact`、取消、回滚、审批等 |
| `HostFactRecorded` | 否 | 否 | 否 | 网络/权限/文件观察等 |
| `ToolBatchSealed` | 是，按 call 顺序组织 result | 否 | 解除条件 | 逻辑采样屏障 |

**不采用统一物化 FIFO。** 统一持久化入口不等于统一生命周期。

### 3.3 控制命令

控制命令接受后立即进入同步 reducer 裁决，不等待 `PrepareSampling`。命令本身不进入模型历史，不被摘要“确认”。

`/compact` 可以在任务运行中接受；候选准备不阻塞普通 append，但 safeCut 不得跨越 open tool batch、DeliveryUnknown 或未闭合事务。

### 3.4 系统注入

系统注入拆成：

- **模型上下文输入**：进入 `InputAccepted` 和 mailbox；
- **宿主状态事实**：进入 `HostFactRecorded`，只更新宿主/WorkingMemory，不伪装成用户消息。

## 4. Mailbox 与投递证明

### 4.1 Mailbox

`InputAccepted` 持久化成功才算 UI accepted。mailbox 状态：

```
accepted -> materialized -> sampled
         -> cancelled
         -> orphaned
```

同一 `clientMessageId` 重试必须返回原 inputId；同一 inputId 正文只存一份。

`PrepareSampling` 是唯一模型输入物化点。它必须先产生 `SamplingPlan`，只物化本次确实要发射的连续前缀；事务提交 `InputMaterialized + HistoryAppended` 后，才生成 RequestPlan。

禁止“物化了却没发”。若某条输入因预算/模态/策略不能发射，则它及其后的输入都不能物化。

### 4.2 accepted-but-unmaterialized 硬约束

mailbox 原文不进入摘要正文，但宿主接受事实必须进入 WorkingMemory 的 `acceptedInputs/pendingDirectives`：

- 只存 `inputId/contentHash/mailboxSequence/acceptance` 和必要的最小约束投影；
- 原文仍在 mailbox/blob 一份；
- 每次 request projection 都必须带上 pending directive，或显式阻塞；
- 物化后按 inputId 去重，不重复渲染；
- 预算不足时禁止安装会把硬约束排除在外的 replacement。

accepted 不等于 delivered；UI 必须分别显示。

pending directive 使用独立 `DirectiveProjection` 通道，不进入真实历史，并写 `DirectiveDelivery` 事实：

```ts
DirectiveDelivery {
  inputId: string
  projectionId: string
  requestId: string
  attemptId: string
  mode: 'directive_projection'
  coveredAtSeq: u64
  disposition: 'pending' | 'superseded_by_materialization'
}
```

`SamplingIntent` 必须记录本次覆盖的 directive inputIds。`DirectiveDelivery` 只证明请求覆盖了该约束投影，不推进 `sampledThrough`。

一旦输入被 `PrepareSampling` 物化，同一最终发射对象中必须用真实历史原文替代 pending directive，二者按 inputId 互斥；后续 projection 不再注入该 inputId 的 pending directive。rollback/orphaned 也必须裁决 pending directive。

### 4.3 sampledThrough

`sampledThrough` 是**按 branch 命名空间的投递事实水位**，只由成功的常规模型响应推进。

- 失败、取消、摘要、恢复均不推进；
- 请求记录实际覆盖集合，标量水位只能推进到连续已覆盖前缀，禁止跨洞；
- `InputSampled` 带 `responseId + executionId + branchId + lineageId + projectionEpoch + usageRequestFingerprint`；
- 与 assistant envelope、usage 在同一事务。

branch 规则：

- 每个 branch 独立维护 `BranchDeliveryState{branchId, lineageId, materializedThrough, sampledCoverage[]}`；
- 旧 branch 的响应不得推进新 branch 的投递证明；
- rollback 不改变任何 branch 的 sampledThrough，只改变 `visibleHistoryThrough`；
- 跨 branch 比较时只能比较投递事实，不得继承数值水位；
- `reDeliveryForbidden` 按 inputId 全局生效：旧 branch 已 sampled 的输入即使用户带到新 branch，也必须创建新 inputId，不得复用旧投递证明。

不变量：

- `INV-X4`：投递证明按 branch 命名空间；旧 branch 响应不推进新 branch。
- `INV-X5`：rollback 只改变可见性，不改变任何 branch 的 sampledThrough。
- `INV-X6`：同一 inputId 全局禁止重复投递；用户重新发送必须新 inputId。

### 4.4 visibleHistoryThrough

`visibleHistoryThrough` 表示当前 branch 可见历史边界，可被 rollback/branch 改写。

rollback 后，旧输入曾经被模型看过的事实不可撤销；因此：

- `sampledThrough` 只增不减；
- `visibleHistoryThrough` 独立裁决；
- 旧 sampled input 不重投；
- 新输入使用新 inputId。

## 5. 工具批次屏障

### 5.1 批次创建

一次常规模型响应包含 0..N 个 tool call。包含 call 时，响应事务创建 `ToolBatchCreated`，并持久化所有 call envelope。

顺序固定为模型输出顺序：

```
assistant message/reasoning -> call[0] -> call[1] -> ... -> call[N-1]
```

真实历史唯一合法顺序是：

```
assistant -> call[0] -> call[1] -> ... -> call[N-1]
          -> result[0] -> result[1] -> ... -> result[N-1]
```

`C0 -> R0 -> C1 -> R1` 只能是逻辑配对视图，不能是真实历史物理顺序。协议发射中的原子区间展开不是投影重排。

### 5.2 执行意图与完成事实

每个 call 执行前写 `ToolExecutionIntent`，声明：

- `read_only`
- `idempotent_write`
- `non_idempotent`
- `unknown_side_effect`

工具可并发执行，完成回执按完成顺序尽快持久化；但完成顺序不是模型历史顺序。

### 5.3 封口

所有 call 都有确定结果，或取消/恢复生成确定结果后，提交 `ToolBatchSealed`。真实历史中按 callIds 顺序追加 result envelopes。

`ToolExecutionCompleted` 是事实层回执，不直接进入模型历史；`ToolBatchSealed` 是唯一模型历史 result 追加点。真实历史追加 result envelope，不追加完成回执本身。

结果内容只存一次：`ToolExecutionCompleted` 与历史 envelope 引用同一 result blob/hash。

### 5.4 采样准入

```
CanSample = runStillValid
  && noUnresolvedDeliveryUnknown
  && noOpenToolBatchForCurrentTurn
  && mailboxHasSelectedContiguousPrefix
  && noBlockingRecovery
  && noActiveDestructiveControl
```

用户插话只进入 mailbox，不解除工具屏障。

### 5.4.1 DeliveryUnknown × ToolOutcomeUnknown

两者是不同未知域：

- `DeliveryUnknown`：模型请求是否投递未知；
- `ToolOutcomeUnknown`：工具外部副作用是否发生未知。

二者都阻塞常规采样，但解除条件不同，禁止互相替代裁决。

- 工具批次 terminal 不推出 `CanSample`；`CanSample` 是合取条件。
- DeliveryUnknown 期间可以继续持久化工具回执，但禁止自动重发请求，也禁止为了继续而自动把未知工具标记为成功/失败。
- 默认用户裁决顺序：先 `ResolveDeliveryUnknown`，再裁决 `ToolOutcomeUnknown`；若工具结果影响是否重试模型请求，UI 必须串联展示。
- `CancelRun` 若发生在请求可能已发之后，产生 `CancelledUnknown`；同时工具批次按取消规则封口。两者都未决时不开放新常规采样。
- safeCut 同时存在 DeliveryUnknown 覆盖输入和 open batch 时，取更保守边界。

不变量：

- `INV-X1`：存在未裁决 DeliveryUnknown/CancelledUnknown 时，禁止任何常规采样，无论工具批次是否已封口。
- `INV-X2`：工具批次 terminal 不推出 CanSample。
- `INV-X3`：恢复流程不得为了解除一个未知而自动制造另一个未知。

### 5.5 稳定 aborted result

```ts
abortedResultId = uuidv5(TOOL_RESULT_NAMESPACE,
  batchId + ":" + callId + ":aborted")
abortedPayload = "aborted"
```

附加原因只进审计元数据。禁止随机 ID、`Date.now()`、恢复时重新生成。

### 5.6 ToolOutcomeUnknown

非幂等/未知副作用工具崩溃后进入 `ToolOutcomeUnknown`：

- 默认禁止自动重跑；
- UI 显示工具执行结果未知；
- 用户可查看 intent、人工核对、标记成功/失败、放弃；
- 标记行为产生新的宿主裁决事实，不改写原始 intent/回执。

### 5.7 投影纪律

投影只校验和降级处理遗留/损坏历史，**禁止重排真实历史修复工具对**。

正常路径真实历史本身必须是“assistant calls 全部先落定，再按 call 序落 results，随后才物化用户插话”；单工具时简写为 `C -> T -> U`。不能先允许交错再靠投影整理。

## 6. 压缩

### 6.1 安全前缀

压缩只替换 `safeCut` 之前的前缀。safeCut 必须：

- 之前外部输入为 proven 或显式 legacy_assumed；
- 不切工具对、媒体原子区间、采样/物化/提交事务；
- 位于当前 replacement 覆盖边界之后；
- 不因普通插话推进 inputRevision 而失效；
- 不跨越 open tool batch；
- 不跨越 DeliveryUnknown；
- 不跨越未闭合 journal 事务。

suffix 是 safeCut 之后真实历史原序，投影时派生，不由 manifest 冻结 `pendingRange`。

### 6.2 ReplacementManifest

manifest 至少保存：

`replacementId/generation/baseHistoryVersion/baseAppendSeq/baseChainHash/coveredThrough/prefixRefs/summaryBlob/workingMemorySnapshot/retainedRefs/sampledThrough/protocolEpoch/metrics/reason`。

逻辑完整，物理共享：不变前缀、保留项、尾部工具输出按引用复用；大内容 blob 化；禁止反复全量复制。

### 6.3 连续压缩

基于当前已安装 replacement + 后继事实构造下一代；禁止摘要的摘要。

WorkingMemory 的稳定 ID、证据引用和未决事项必须继承。

压缩事务只写 manifest，真实历史由 append 事务拥有。

### 6.4 安装语义

保留现有探索中“先持久化成功再换窗、失败回滚 previous”的好语义，但把它升级为：

- manifest 事务提交后才成为当前投影；
- Committed 优先于 Installed 缓存；
- 安装失败不修改真实历史；
- 普通 append 不使候选失效；
- 破坏性动作推进 epoch 并作废旧候选。

## 7. WorkingMemory

### 7.1 家族

`objective、hardConstraints、decisions、findings、openQuestions、failedAttempts、artifacts、modifiedFiles、verification、remainingSteps、evidence、acceptedInputs、superseded`。

每条有稳定 ID、来源、版本、状态、来源证据和必要的替代关系。

### 7.2 权限

模型只提交 `WorkingMemoryDelta`；宿主 reconcile 后产生完整快照。

硬约束、授权、验证通过、完成状态只能由用户原始事件或宿主回执产生，模型不能自报。

工具成功不等于验证通过。

### 7.3 支持性

证据拆成：

- `provenanceValid`：quote/hash/source 是否真实；
- `supportStatus(supported|contradicted|insufficient|unknown)`：是否支持结论。

真实 quote/hash 只证明来源真实，不证明结论。

`supportStatus` 也属于宿主权威字段：

- 模型只能提交证据或提议 `unknown/insufficient/contradicted`；
- `supported` 只能由宿主结构化事件、确定性验证器、受限规则引擎或人审产生；
- 通用自然语言 claim 默认不得自动 `supported`；
- `verified = provenanceValid && supportStatus == supported && supportAuthority != model`。

硬约束必须保留例外和条件；截断导致语义不完整时不得作为可执行约束。

### 7.4 生命周期

Evidence 有 `available|omitted|erased|missing` 状态、sourceVersion、branchId、rollbackEpoch。

- `available -> omitted`：先提交降级裁决；
- `available -> erased`：只能由隐私擦除协议触发；
- `available -> missing`：进入只读恢复，不得伪装成 omitted。

GC/截断/隐私删除必须计算所有根和级联失效；audit JSONL 不是权威证据源。

availability 是 supportStatus 与 verification 的前置约束：

| availability | 允许的 supportStatus | verification |
|---|---|---|
| available | supported/contradicted/insufficient/unknown | 可 passed，但需 support=supported |
| omitted | insufficient/unknown | 不得 passed；保留 locator/originalHash 时只能显示“曾有来源，当前不可见” |
| erased | unknown，或 contradicted（仅当存在独立反证） | 不得 passed |
| missing | unknown | 不得 passed，且触发只读恢复 |

- `supportStatus=supported` 必须蕴含 `provenanceValid=true` 且 `availability=available`；否则是状态机错误。
- `available -> omitted/erased/missing` 的事务必须同事务降级所有依赖 claim、verification、artifact；不得只改 evidence 状态。
- omitted 证据不得渲染成可执行硬约束或已验证结论。
- WorkingMemory 投影必须把 availability 作为渲染输入，UI 和模型上下文都不得省略。

不变量：

- `INV-X7`：supported ⇒ provenanceValid ∧ available。
- `INV-X8`：verification=passed ⇒ 所有必需 evidence available ∧ support=supported。
- `INV-X9`：availability 降级与 claim/verification 降级同事务。

### 7.5 文件变化与验证

Verification 绑定 `subjectHash/scopeHash/checkKind/toolCallId/exitCode/authority`。

文件 hash 变化后，宿主必须把相关验证改为 `stale/unknown` 并重开 work。

### 7.6 rollback/edit/branch

rollback/edit/regenerate/branch 必须同事务失效或重定位 WorkingState。

旧 branch 的 evidence/verification 只能审计，不能在当前 branch 复活。

## 8. 并发与事务

- 每会话同步无 await reducer；I/O 是 reducer 外 effect，完成只能投递命令。
- 每会话单写者 JournalSequencer；事务帧连续，序号/哈希由线性化点分配。
- 完成命令在同步 reducer 重新校验 `conversationId/runId/executionId/runGeneration/inputRevision/resetVersion`。
- 破坏性动作同事务推进 revision、失效旧 execution、取消回调、隔离旧 mailbox。
- 压缩候选锁外准备、单租约提交；普通 append 不使候选失效，破坏性动作才作废。
- 队列满时背压，禁止丢帧、禁止调用方自行写日志。

## 9. Journal 提交协议

详细格式见 `research/17`。主线裁决如下。

### 9.1 唯一提交条件

所有事务必须“数据帧 + 独立 CommitMarker”。数据帧永不自提交。

CommitMarker：

- 占独立 seq；
- 参与自身及后继 chainHash；
- 精确绑定 `recordSeqs/payloadHash/chainAnchor/txnId`；
- 完整通过结构、CRC、链、txnId、recordSeqs、payloadHash、chainAnchor 校验才算提交。

短事务也必须显式 CommitMarker。

### 9.2 前缀提交与坏尾

- 已提交事务是 sequencer 分配顺序的连续前缀；
- 扫描遇到第一个坏帧、坏 CommitMarker 或 seq/chain 不连续即停止；
- 后续字节只隔离，禁止跳过坏帧寻找后面的提交帧；
- 坏尾先截断/隔离，再允许新 append；
- 恢复动作本身不伪造业务事实。

### 9.3 同段事务

数据帧与 CommitMarker 必须同段。事务放不下当前段剩余空间时，整事务滚动到新段，禁止跨段事务。

### 9.4 CommitUnknown

短写、部分写后异常、fsync/close/目录同步错误、锁丢失都可能留下“已提交但未确认”的事务。

一律进入 `CommitUnknown`：

- 只靠日志裁决；
- 禁止复用 txnId 重试；
- 禁止直接回滚 live；
- 停止新 seq、停止发请求、停止 GC/截断；
- 相关事务及其引用对象进入运行根，恢复裁决前不得删除。

### 9.5 帧与 canonicalization

Journal payload 使用 `GCJ-1` 受限 canonical JSON：

- 只允许安全整数；
- 用户原文不做 NFC/NFKC、不 trim、不改换行；
- 未知字段/未知 schema 默认拒绝；
- CRC-32/ISO-HDLC 只用于损坏检测，不是安全认证；
- `u64` 值必须 `<= 2^53-1`。

**GCJ-1 只用于 Journal，不用于最终发射指纹。**

### 9.6 段与 writer

- 段头绑定 `journalId/segmentId/baseSeq/baseAnchor/writerEpoch`；
- 跨段锚点是上一段最后一个有效帧 chainHash；
- 正确性基线是单应用进程、单 Ability、每会话单 writer；
- 平台没有可靠文件锁和原子文件语义时，多进程写必须禁用，其他实例只读。

## 10. 持久根闭合

详细协议见 `research/14`。主线裁决如下。

### 10.1 三类根

认证根、语义根、运行根共同决定对象是否可删。

根不是“当前快照直接引用的对象”，而是从有保留理由的权威根出发，沿强引用边求得的传递闭包。

### 10.2 RetentionManifest

普通 GC 的删除授权只能来自已提交 `RetentionManifest`：

- 必须在 sequencer 的无交错屏障上生成；
- 绑定 `journalId/journalGeneration/baseSeq/baseChainHash/rootPolicy/closureHash`；
- 必须是 closure 屏障链头 `H` 的逻辑直接后继事务；
- 先提交并 fsync，后删除；
- 只授权明确列出的 `retired*`；
- 未列出对象默认保留。

`baseSeq/baseChainHash` 取 seal 时的实际前驱。closure 扫描与 seal 必须在同一同步 reducer 屏障内；若扫描期间已有新事务入队，清单作废并重新扫描，禁止混用“扫描时链头”和“提交时链头”。

“直接后继”是相对于 closure 计算屏障 `H` 的逻辑后继，不要求物理上没有任何事务插入：

- sequencer 提供 `sealRetentionBarrier()`：在同一同步 reducer 段内冻结根集合、计算 closure、构造清单并入队；其他事务只能排在清单之后。
- 审计回执、EraseManifest、普通 append 可以在清单前提交；它们推进 H，清单基于新 H 重算。
- 若屏障后事务改变根集合或引用，清单作废并重算。
- 清单提交后，审计回执若引用已退役对象，必须只引用仍在闭包内的对象；否则先重建清单。

代次规则：

- `RetentionManifest` 绑定 `journalGeneration`；代次切换后旧清单只作审计，不授权新代次删除。
- 新代次 baseline 必须包含新 `RetentionManifest` 或显式继承可验证 closure；否则新代次只读，禁止 GC/截断。
- 擦除完成后，旧代次对象按 EraseManifest 删除，不按普通 RetentionManifest 删除；两者授权域不混用。

不变量：

- `INV-X10`：RetentionManifest 的 closure 屏障内根集合不变；屏障后事务若改根，清单作废重算。
- `INV-X12`：RetentionManifest 绑定 journalGeneration；跨代次不授权删除。

### 10.3 快照

快照必须绑定：

`journalId/appliedSeq/appliedChainHash/stateHash/retentionManifestId/closureRootHash`。

`appliedSeq` 必须是 CommitMarker 的 seq，且链锚点命中保留集合。

自洽 stateHash 不能证明对应 appliedSeq；缺链锚点时不得作为回放起点。

### 10.4 语义闭包

复用 RetentionManifest 分页 Merkle closure。快照只存 `retentionManifestId + closureRootHash`，不内联全量引用。

缺 closure page 或根哈希不符：禁止截断、禁止作为回放根。

### 10.5 默认保留根

- 每活跃分支最近 1 个满足连续性证明的可回退 checkpoint；
- 当前分支分叉点；
- branch 默认保留到用户删除；
- 超预算只提示或只读，不静默删除。

### 10.6 证据与审计

- 默认审计 `strong`：未持久投影事实是强根；
- `best_effort` 必须显式配置、持久化审计缺口区间、UI 明示；
- 审计水位只能由已持久化投影回执推进；
- 审计 JSONL 不是权威证据源。

### 10.7 Blob

默认仅会话内物理去重；跨会话去重默认关闭。

跨会话去重开启后才需要全局租约和跨会话根闭包，且必须用户显式选择。

### 10.8 隐私擦除

隐私擦除不是追加 `SessionDeleted`。

选择性擦除：

- 建立净化后的新日志代次；
- 原子切换；
- 清理全部派生副本；
- 防复活 tombstone。

默认隐私域是整个 conversation，不是当前 branch。擦除必须覆盖所有 branch、checkpoint、snapshot、audit、search index、UI cache。若用户选择单 branch 擦除，必须明示其他 branch 仍保留，且不得宣称会话级擦除。

擦除意图本身是审计策略变更事务：将范围内审计承诺转为 `erased_tombstone` 并记录不可恢复证明；范围外强审计根保持不变。

擦除与强审计的组合裁决：

- `EraseManifest` 必须同时声明 `auditPolicyAfterErase`。
- 选择性擦除时，被擦除范围对应的审计承诺转为 `erased_tombstone`；未擦除范围的强审计根保持不变。
- 擦除 prepared 提交后，旧代次审计投影可以停止；但必须在 EraseManifest 中记录 `auditGap{fromSeq,toSeq,reason:'privacy_erase',eraseId}`，且 UI 明示。
- 若产品要求“擦除后仍完整审计”，必须先完成审计投影并验证，再进入擦除；否则进入只读，不能静默删。
- 完整会话擦除：审计随会话一起删除，只保留最小 tombstone；不存在“会话没了但审计强根还在”的状态。

不变量：

- `INV-X11`：隐私擦除必须显式裁决审计承诺；不得在强审计默认下静默留下缺口。

完整会话擦除：

- 删除全部代次；
- 清理审计/缓存/索引；
- 保留最小防复活墓碑。

默认文案只承诺“应用命名空间内已知副本已删除，已阻止应用内旧副本复活”，不承诺取证级安全擦除。

### 10.9 配额与只读

空间不足、扫描预算耗尽、引用闭包无法证明时：

- 停止 GC/截断；
- 保留恢复根；
- 进入只读/存储压力；
- 不得静默裁证据、截日志或伪造擦除成功。

## 11. DeliveryUnknown 与回滚分支

详细协议见 `research/16`。

### 11.1 SamplingIntent

发送前必须持久化 `SamplingIntent`，至少包含：

`requestId/attemptId/runId/executionId/inputIds/coverage/projectionFingerprint/usageRequestFingerprint/reasoningBindingPrefixHashes/provider/model/protocol/idempotencyCapability`。

只构造请求、没有开始发送，不进入 DeliveryUnknown；这种请求可以安全重发。

开始发送后、响应未记录且进程崩溃，恢复为 `DeliveryUnknown`。

### 11.2 DeliveryUnknown 裁决

- 默认禁止自动重发；
- UI 提供“可能重复的重试 / 放弃投递 / 外部证据确认”；
- 晚到响应按 run/execution/request 归属裁决；
- 同一 requestId 响应重复记录必须幂等；
- `DeliveryUnknown` 不推进 sampledThrough。

rollback/edit/branch 本身不得清除 DeliveryUnknown。必须通过独立 `ResolveDeliveryUnknown` 控制命令裁决；rollback 可以改变可见历史，但外部投递事实仍保留。UI 必须同时展示“当前 branch 已回退”和“旧请求投递未知”。

### 11.3 幂等能力矩阵

只有 provider 明确支持且实测通过，才允许同幂等键安全重试。

无幂等键、未知/兼容端点默认不可信。探测结果版本化、带过期时间；探测请求本身入账。

### 11.4 Rollback

rollback 必须在真实用户轮次边界计算，再同事务裁决：

- replacement；
- mailbox；
- WorkingState；
- verification；
- artifact；
- protocol binding；
- visibleHistoryThrough；
- tombstone/branch lineage。

禁止只存 `numTurns` 后在展示顺序删最后 N 条。

### 11.5 Edit / Regenerate / Branch

edit/regenerate 是 rollback + 新 branch，不是原地改消息。

- branch 只共享 forkPoint 前不可变事实；
- 跨分支引用必须显式导入并重验；
- 旧 branch 保留审计，不进入新 branch 当前投影；
- 旧 verification/artifact 不进入新 branch。

### 11.6 外部副作用

不回滚外部文件/命令/网络副作用。UI 必须明确提示：

“本次回滚只影响会话上下文，已经执行的文件、命令和网络副作用不会自动撤销。”

## 12. 最终发射对象与协议绑定

详细协议见 `research/18`。

### 12.1 三层对象

```
HistoryProjection -> ProtocolDraft -> FinalEmission
```

指纹只能来自 `FinalEmission`。transport 只能发送 `FinalEmission` 的最终字节，不能重新序列化。

### 12.2 FinalEmission 必须已完成

- extraBody 合并及受保护字段裁决；
- system/instructions/base instructions 最终位置；
- Anthropic 同角色合并、tool_result 提升；
- Completions assistant/tool/tool_calls 展开；
- Responses reasoning item、function_call、function_call_output、include、text.format、store、reasoning effort；
- 工具 schema、web_search、图片形态；
- 实际字段集合、顺序和序列化。

### 12.3 两种哈希

- `emissionWireHash = SHA256(实际 HTTP body 字节)`；
- `emissionSemanticHash = SHA256(JCS(最终发射对象))`。

reasoning 绑定使用 wire hash；usage 可比性使用 semantic hash。禁止互换。

### 12.4 双指纹

- `usageRequestFingerprint`：基于 `emissionSemanticHash` 与请求 shape；
- `reasoningBindingPrefixHash`：基于实际发射 wire 前缀。

每条 assistant 保存自己的 `ReasoningBinding`。后续追加消息不使旧绑定失效；压缩替换前缀、切换协议/endpoint/provider 时按能力矩阵裁决，默认 `unbound`。

每种绑定还必须声明：

```ts
bindingGranularity: 'wire' | 'semantic' | 'provider_defined'
```

默认 `wire`。只有 provider 明确/实测支持时才使用 `semantic` 或 `provider_defined`；每种粒度保存对应 hash、版本和探测证据。

### 12.5 extraBody

固定顺序：

```
ProtocolDraft
  -> applyRuntimeFields
  -> applyExtraBody(policy)
  -> enforceProtectedInvariants
  -> validateProtocolShape
  -> finalizeCanonicalEmission
  -> computeFingerprints
```

默认白名单 + 受保护字段。默认禁止覆盖：

`model/stream/messages/input/instructions/system/tools/tool_choice/parallel_tool_calls/thinking/reasoning/reasoning_effort/output_config/include/store/response_format/text/max_tokens/max_output_tokens`。

invalid JSON 默认请求失败，不得静默当空。

### 12.6 三协议要点

- Completions：tool result 紧随对应 tool_call；`reasoning_content` 按 provider 能力矩阵；缺必填显式失败/降级。
- Responses：reasoning item 紧邻 assistant；`store:false` 的 encrypted include 按 endpoint class；非 OpenAI provider 默认清除不兼容 encrypted function args。
- Anthropic：thinking 在 assistant 首位；同角色合并保持工具对；tool_result 提升为 user block；官方端点拒绝无签名历史 thinking。

### 12.7 callId

callId 是事实 ID，跨协议保持稳定。

provider 原始 ID 优先；宿主生成时使用固定 namespace UUIDv5。跨协议如需映射，使用稳定确定性映射，禁止随机兜底。

## 13. 预算与成本

三本账：上下文、计费、价值。

每次请求尝试记录：

`requestId/attemptId/requestKind/provider/model/protocol/shape/usage/cache/cost/duration`。

失败、重试、后台摘要都入账。估算与 provider_reported 分列。

WorkingMemory 渲染计入预算，稳定锚点与易变状态分区，避免每次验证变化污染前缀。

不可裁 family 超预算时有限步进入 degraded/blocked；净收益非正有明确策略。

## 14. 迁移

详细方案见 `research/19`。顺序不可交换：

1. **S0 冻结与观测**：写路径收口到 facade；
2. **S1 收敛双循环**：唯一单轮实现；
3. **S2 JournalSequencer + CommitMarker**：事实提交点；
4. **S3 mailbox + PrepareSampling**：投递事实；
5. **S4 工具批次屏障**：真实历史顺序；
6. **S5 ReplacementManifest**：压缩替换；
7. **S6 WorkingMemory + 三账**：宿主权威状态；
8. **S7 DeliveryUnknown/rollback/branch/legacy baseline**：破坏性动作与旧档基线。

不中断业务的手段：

- 每会话存储代次；
- `legacy | shadow | v3` 会话级开关；
- 影子投影对拍；
- 切换点必须空闲且已提交；
- v3 切换后旧档只读；
- 禁止新旧语义混跑；
- 回退不得双写、不得伪造事实。

shadow 对拍只证明保守子集等价：无故障、无并发工具、无 pending directive、无中断/重试、无 rollback/branch、无协议切换。DeliveryUnknown、工具屏障、pending directive、崩溃恢复、rollback/branch 必须由状态机和故障注入独立证明，不能由“对拍一致”替代。

目标 worktree 的迁移起点必须基于 `research/19` 的重取证，而不是主工作区：

- `executeWorkLoop` 3421、`executeWorkLoopDriver` 3925、`runDriverStep` 4159；
- 已有 `RunOwnership{serial, signal, convId}`，是进程内 execution 令牌资产；缺 `journalSeq/inputRevision/rollbackEpoch/projectionEpoch` 和跨重启语义；
- 压缩已有“双确认持久化后才换窗、失败回滚 previous、校验 stillOwns”的雏形，但 `flushConversations` 不是事务回执；
- checkpoint 已是 v2：128 位四通道指纹、六节结构契约、`summaryRaw`、metrics、超长不截断；但仍不是 WorkingMemory/manifest，无投递水位、证据闭包和分支语义；
- `SteerQueue` 只合并紧邻重复 `/compact`，仍是内存 FIFO；
- 目标 `test/guncat-harness` 已有 `setup.mjs`、`test-core.mjs`、`test-storage-review.mjs`，可直接编译真实 `.ets` 私有方法并做故障注入。

迁移资产应保留并映射：RunOwnership → 持久执行版本；摘要契约 → 模型 delta/宿主校验范式；双确认安装 → manifest 提交语义；现有 harness → 系统级验证载体。

## 15. 验证

详细矩阵见 `research/19`。六类必须全部成立：

1. 状态机模型检查：并发、旧候选、插话、工具、取消、回滚、恢复；
2. 持久化断点故障注入：写、fsync、rename、段滚动、GC、快照、擦除；
3. 确定性模型桩：摘要、幻觉、超长、协议切换；
4. 长程仿真：240+ 步、至少 10 次压缩、插话、切换、重启；
5. 反事实成本：不压缩/六节/WorkingState/预算化 WorkingState；
6. 负对照：真引用错结论、截断例外、证据悬空、回滚复活、全量保留作弊。

“连续 10 次压缩”必须同时检验存在性、状态正确性、支持正确性、经济性；负对照必须能失败。

### 15.1 成本验证

三账细化：

- 上下文账：最终发射 shape、真实 body 长度、provider usage 校准；
- 计费账：按 attempt 记录主请求、摘要、重试、子代理、标题、补救请求；价格派生带 `priceVersion`；
- 价值账：只统计通过硬门槛的能力产出，如 verifiedGoalAtoms、supportedCitations、validNextActions、verificationPassed。

估算校准：

- 按 `provider × model × protocol × requestKind × languageBucket × contextSizeBand` 分桶；
- 只用当前请求之前的样本，禁止未来真值泄漏；
- 缺 usage、中断、重试、协议切换、前缀改写样本不进普通比例更新；
- 预算安全看低估尾部与 `budgetMissRate`，不只看平均误差。

反事实净收益：

```
NetCompactionValue =
  后续输入节省 + 缓存收益
  - 摘要调用成本 - 重建/恢复成本 - 信息损失惩罚
```

必须比较 `no_compaction / deterministic_prune / faithful_summary / lossy_summary / working_memory_budgeted`。未做反事实前，不得宣称压缩一定省钱。

240+ 步长程验证必须覆盖大工具输出、连续有损摘要、多次重启、协议切换、rollback 后续跑、accepted-but-unmaterialized 硬约束，并报告 P50/P95/P99、最大回撤、预算漏判率。

Journal 向量必须 Node/ArkTS 同源，且 chainHash 覆盖完整 64B header、生产 genesis 禁全零、CommitMarker payloadHash 按长度前缀编码。

当前 `research/gen_17_vectors.js` 与 `17-journal-vectors.json` 已修正并通过独立 Node 校验，V0 最小 16 case 通过；旧 `gen_vectors.js` 和 `gen_17_vectors.js.superseded` 只保留研究价值，不得实现。

V0 通过只证明基础帧编码一致；多记录事务、group commit、段滚动、坏帧后完整提交帧、同 seq 分叉、非法 UTF-16/数字、CommitUnknown、快照锚点、RetentionManifest 直接后继等 V1 扩展向量全部双端一致前，禁止进入真实文件 IO 接线。

## 16. 已否决且不得复活的方案

- `pending = seq > sampledThrough`；
- `pending -> suffix` 固定重排；
- 冻结 `pendingRange` 并在安装时自动扩展；
- 所有生产者共享一个物化 FIFO；
- 单帧自提交；
- `InputSampled` 由摘要/恢复/失败推进；
- 只存六节摘要；
- 真实 quote 等于支持结论；
- 只靠 appliedSeq/stateHash 判断快照；
- 只记录 numTurns 的 rollback；
- 在最终发射对象之前计算协议指纹；
- 随机 callId 兜底进入可恢复投影；
- 跨协议默认沿用签名/加密 reasoning；
- 工具结果按完成顺序进入模型历史；
- 投影重排真实历史修复工具对；
- 隐私擦除只追加 SessionDeleted；
- 跨会话 blob 去重默认开启。

## 17. 当前仍需关闭的设计/实测问题

1. 各 provider 的 reasoning/encrypted content 可移植性必须实测；
2. provider 幂等能力矩阵必须实测；
3. JCS/GCJ-1 在 ArkTS 上的性能与一致性需要基准；
4. 大请求每次全量 canonicalize 的成本需要流式/分块缓存方案；
5. WorkingMemory 支持性判定中宿主规则、验证器、模型提议、人审的精确边界；
6. 预算净收益真实小样本校准和反事实实验；
7. 移动端 fsync/扫描/隐私代次成本；
8. 现有双循环迁移的真实业务不中断验证。
9. `research/20` 提出的 `INV-X1..X12` 已回写本文，但仍需第二轮独立复审确认没有引入新矛盾。

这些是进入实现前必须继续关闭的问题，不是可以边实现边猜的细节。

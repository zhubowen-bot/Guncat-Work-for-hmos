# 设计 18：连贯 v4 目标架构（历史合并稿，已被 design/13 取代）

时间：2026-12-30 UTC
状态：用户明确要求当前阶段只做调研、设计、审查；本文不授权实现。
定位：保留一次并行收敛尝试。其双循环取证和部分结构有参考价值，但工具批次物理顺序等条款与主线裁决冲突。
边界：不改仓库；不修改预算常量；不进入编码。
取代关系：`design/13-coherent-v4-architecture.md` 是当前唯一主线候选；本文仅供参考，不得实现。冲突时一律以 design/13 + research/20 的修订为准。

## 0. v4 相对 v3 的六处实质变化

1. **统一事实入口，不统一物化队列**：所有命令先经每会话 `JournalSequencer` 定序持久化；用户/上下文输入进 mailbox，工具结果进真实历史，控制命令接受即裁决。（13）
2. **工具批次屏障**：call 先持久化；完成回执逐项尽快提交；批次封口按模型 call 顺序入史；批次未 terminal 前禁止常规采样。屏障是逻辑采样屏障，不是持久化事务屏障。（15、14）
3. **DeliveryUnknown 与双水位**：可能已发未决请求默认不自动重发；`sampledThrough` 只增不减，与可变可见历史水位分离；rollback/edit/regenerate/branch 共享裁决模型。（16）
4. **Journal v2 提交协议**：唯一提交条件是完整且精确匹配的独立 CommitMarker；删除单帧自提交；CommitMarker 占 seq、参与链；坏帧即停；坏尾先隔离再 append；同事务同段。（17）
5. **持久根闭包与 RetentionManifest**：认证根 + 语义根 + 运行根求强引用传递闭包；普通 GC 唯一删除授权是作为 `H` 直接后继事务提交的 RetentionManifest；快照只存 `manifestId + closureRootHash`；隐私擦除走净化新代次。（14）
6. **双循环收敛是迁移前置条件**：先冻结并收敛到单一驱动入口，再接入内核；禁止长期双内核、禁止用双读对照替代最终删除。（19）

## 1. 目标、优先级与非目标

目标是移动端长期工作记忆基础设施：数百步、数小时、多次压缩、进程重启、用户插话、模型/协议切换后，仍能恢复同一工作的目标、硬约束、决策、证据、产物、剩余步骤；同时解释 token、调用、费用、保留和丢弃。

三条优先级：

1. **正确性优先于兼容**：旧版本兼容不是设计目标；保留必要读取能力只能为业务不中断，不能反过来限制新架构。
2. **事实优先于投影**：真实历史是唯一因果事实；UI、审计 JSONL、预算、会话列表均为物化投影。
3. **证明优先于跑通**：不变量、状态转移、失败路径、故障注入、对抗测试优先于主流程可用。

非目标：更长的六节摘要；保留旧数据结构以减少 diff；把主流程跑通当正确性证明；跨进程 exactly-once 投递；当前阶段直接编码。

## 2. 八层结构

1. **接入层**：`AcceptInput`、工具回执、系统事件、控制命令；只接受与排队，不压缩。
2. **事实层**：每会话分段追加日志；记录 accepted/materialized/sampled/response/tool/compaction/rollback/protocol switch。
3. **工作状态层**：宿主权威 `WorkingMemory`，模型只提交 delta。
4. **窗口投影层**：真实历史 + 安全前缀 replacement -> RequestPlan -> 协议最终发射对象。
5. **预算层**：上下文账、计费账、价值账；统一口径、真实 usage 校准。
6. **事务层**：同步 reducer + 异步 effect + 每会话单写者 JournalSequencer + CommitMarker。
7. **保留层**：持久根闭包、RetentionManifest、GC/截断/隐私擦除。
8. **审计层**：事件即事实，能重建因果、成本、保留/丢弃、恢复一致性。

UI、AgentLoop、协议适配器只能通过内核命令和只读投影访问上下文。

## 3. 真实历史与输入仲裁

### 3.1 规范条目

`HistoryItemEnvelope` 是真实历史条目：`id/kind/role/content/metadata`。metadata 至少包含 `historySequence、sourceMessageId、acceptedInputId、contentHash、sourceVersion、branchId、rollbackEpoch、delivery、protocolBinding、toolPair`。

真实历史只追加。编辑、删除、重生成、回滚以新事实改变可见投影，审计事实保留。

### 3.2 三个序号严格分离

| 序号 | 回答的问题 | 分配者 |
|---|---|---|
| `ingressSeq` | 内核先接受了哪个事实 | JournalSequencer |
| `mailboxSequence` | 可能进入模型的外部输入谁先谁后 | mailbox |
| `historySequence` | 真实模型历史谁在谁前 | PrepareSampling / 工具封口 |

三者不得互相推导，不得互相替代。

### 3.3 统一事实入口，分逻辑流

所有命令先形成 `IngressEnvelope`，经每会话单一 `JournalSequencer` 定序并持久化；进入日志后按类型分流：

- `InputAccepted`：用户/developer/system_context/external_context 输入；进入 mailbox，等待 `PrepareSampling` 物化。
- `ToolResultRecorded`：工具完成回执；进入真实历史，但按批次封口规则组织顺序。
- `ControlAccepted`：`/compact`、取消、回滚、编辑、重生成、批准、切模型、切协议；接受即裁决，不进入模型历史。
- `HostFactRecorded`：网络/权限/文件观察/预算告警等宿主状态；只更新宿主状态或 WorkingMemory，不伪装用户消息。

**不采用**“所有生产者共享一个持久 FIFO 再按 acceptanceSeq 统一物化”：它会拆散工具对、把控制命令变成模型输入、引入队头阻塞，且不减少持久化成本。

### 3.4 外部输入与 mailbox

```ts
InputAccepted {
  inputId, clientMessageId, mailboxSequence,
  kind: 'user' | 'developer' | 'system_context' | 'external_context',
  contentRef, contentHash, inputRevision, acceptedAt,
  directiveProjection?: DirectiveProjection
}
```

- 同一 `clientMessageId` 重试必须返回原 inputId，不能生成第二份正文。
- `InputAccepted` 持久化成功才算 UI accepted。
- mailbox 状态：`accepted -> materialized -> sampled/cancelled/orphaned`。
- 普通用户输入不推进 `inputRevision`；只有破坏性动作推进。

### 3.5 PrepareSampling 是唯一模型输入物化点

```ts
SamplingPlan {
  planId, runId, executionId,
  inputIds: string[],            // 本次确实要发射的连续前缀
  materializedThrough: u64,
  historyBaseAppendSeq: u64,
  historyBaseChainHash: string,
  requestKind: 'normal'
}
```

前置条件见 §6.5。事务提交 `InputMaterialized + HistoryAppended` 后，才能生成最终 RequestPlan。若某条输入因预算/模态/策略不能发射，则它及其后的输入都不能物化；可以只选择较短连续前缀。

### 3.6 投影不变量

真实历史顺序就是模型可见因果顺序。禁止按 `historySequence > sampledThrough` 分类后重排 pending/suffix；禁止投影通过重排修复因果。遗留/损坏历史中的交错只能拒绝或进入降级修复。

## 4. 投递证明与 DeliveryUnknown

### 4.1 投递证明

`sampledThrough` 只由成功的常规模型响应推进。请求记录实际覆盖集合；标量水位只能推进到连续已覆盖前缀，禁止跨洞。摘要请求、恢复、失败、取消均不推进。

### 4.2 双水位

```ts
DeliveryWatermark {
  sampledThrough: u64          // 只由成功常规响应推进，永不回退
  visibleHistoryThrough: u64   // 当前 branch 可见历史边界，可被 rollback/branch 改写
}
```

rollback 后旧输入曾经被模型看过是历史事实；但它可以从当前工作上下文移除。`sampledThrough` 回退会导致已送达输入被再次物化。

### 4.3 DeliveryUnknown 状态机

```text
Prepared -> IntentCommitted -> Sending -> AwaitingResult
                                  |-> ResponseCommitted
                                  |-> FailedBeforeSend
                                  |-> DeliveryUnknown
                                  |-> CancelledUnknown
```

- `FailedBeforeSend`：明确在发送前失败，允许自动重试同一请求，不推进水位。
- `DeliveryUnknown` / `CancelledUnknown`：请求可能已发出，禁止自动重发。
- 收到晚到响应按 run/execution/request/branch 归属裁决；旧 run 默认只进审计。
- 同一 requestId 响应重复记录必须幂等。

发送前必须已提交 `SamplingIntent`，包含 `coverage/projectionHash/usageRequestFingerprint/reasoningBindingPrefixHash/finalEmissionHash/provider/model/protocol/endpointClass/idempotencyCapability`。

### 4.4 恢复交互

恢复后必须明确展示“上次请求结果未知”：provider/model、覆盖输入数、token 估算、时间，并提供：

- `retry_with_new_attempt`（必须记录用户知情可能重复）；
- `retry_with_same_idempotency_key`（仅能力矩阵明确支持时）；
- `abandon_delivery`（输入保留但不得再次自动发送）；
- `mark_manually_confirmed`（必须有外部证据）。

默认焦点不是“立即重发”。

### 4.5 幂等能力矩阵

不假设 provider 支持幂等键。对 OpenAI/Anthropic/DeepSeek/兼容端点分别实测；未知/兼容端点默认不可信，进入 DeliveryUnknown。

### 4.6 与压缩的关系

DeliveryUnknown 不推进 sampledThrough；safeCut 不跨过 delivery unknown 输入，除非用户明确选择“保留原文、标记未送达”的确定性策略。重试成功只推进新请求实际覆盖且连续的前缀；原 unknown 覆盖集合不能被跨洞确认。

## 5. 工具批次屏障

### 5.1 逻辑模型

一次常规模型响应包含 0..N 个 tool call。包含 call 时，响应事务创建 `ToolBatchCreated`，并持久化所有 call envelope：

```text
assistant message/reasoning -> call[0] -> call[1] -> ... -> call[N-1]
```

工具可以并发执行，但执行回执与模型历史分域。

### 5.2 三个阶段

1. **执行意图**：每个 call 开始执行前写 `ToolExecutionIntent`，带 `idempotency: read_only | idempotent_write | non_idempotent | unknown_side_effect`。
2. **完成事实**：`ToolExecutionCompleted` 按完成顺序尽快独立提交；结果只存一份，历史 envelope 引用同一 result blob/hash。
3. **批次封口**：所有 call 有确定结果后提交 `ToolBatchSealed`，真实历史按 callIds 顺序追加 result envelopes；此后采样屏障解除。

**屏障是采样/物化屏障，不是持久化事务屏障。** 已完成工具副作用必须逐项尽快提交，不能等全部完成再落盘。

### 5.3 历史顺序

固定为模型 call 顺序，而非完成顺序：

```text
call[0] -> result[0] -> call[1] -> result[1] -> ...
```

正常路径真实历史天然为 `C -> T -> U`，不靠投影整理。

### 5.4 崩溃裁决

| 断点 | 恢复裁决 |
|---|---|
| 响应/call 未提交 | 工具不得执行 |
| call 已提交、intent 未提交 | 默认生成 aborted result，不自动执行 |
| intent 已提交、无回执，read_only | 可按策略重跑，要求同一 inputHash |
| intent 已提交、无回执，non_idempotent/unknown | `ToolOutcomeUnknown`，禁止自动重跑 |
| 完成回执已提交、历史未封口 | 按 callIds 顺序补写历史 result，不重跑 |
| 批次已封口、下一次采样未发 | 真实历史完整，继续 |
| 取消命令已提交、部分结果到达 | 取消剩余；按 call 顺序封口；晚到只审计/幂等匹配 |
| 旧 execution 回执晚到 | fence 拒绝污染新 run |

### 5.5 稳定 aborted result

```ts
abortedResultId = uuidv5(TOOL_RESULT_NAMESPACE, batchId + ":" + callId + ":aborted")
abortedContent = "aborted"
```

禁止随机 ID、禁止依赖 `Date.now()`。

### 5.6 ToolOutcomeUnknown

与 DeliveryUnknown 对称：工具可能已产生外部副作用，不能假装成功也不能自动重跑。UI 显示未知，提供查看 intent、人工核对、标记成功/失败、放弃；标记行为产生新宿主裁决事实，不改写原始 intent/回执。

### 5.7 压缩边界

safeCut 不得跨越 open ToolBatch；不得把 call 放进 replacement 而 result 留在 suffix，反之亦然。已封口批次可整体压缩，摘要必须记录工具 outcome 和关键证据。

## 6. 压缩

### 6.1 安全前缀

压缩只替换 `safeCut` 之前的前缀。safeCut 必须：

- 之前外部输入为 proven 或显式 legacy_assumed；
- 不切工具对、媒体原子区间、采样/物化/提交事务；
- 不跨越 open ToolBatch；
- 位于当前 replacement 覆盖边界之后；
- 不因普通插话推进 inputRevision 而失效。

suffix 定义为 safeCut 之后真实历史原序，投影时派生，不由 manifest 冻结 pendingRange。

### 6.2 ReplacementManifest

manifest 保存 `replacementId/generation/baseHistoryVersion/baseAppendSeq/baseChainHash/coveredThrough/prefixRefs/summaryBlob/workingMemorySnapshot/retainedRefs/sampledThrough/protocolEpoch/metrics/reason`。

逻辑完整，物理共享：不变前缀、保留项、尾部工具输出按引用复用；大内容 blob 化；禁止反复全量复制。

### 6.3 连续压缩

基于当前已安装 replacement + 后继事实构造下一代；禁止摘要的摘要。WorkingMemory 的稳定 ID、证据引用和未决事项必须继承。压缩事务只写 manifest，真实历史由 append 事务拥有。

### 6.4 候选有效性

压缩候选锁外准备、单租约提交；普通 append 不使候选失效，破坏性动作才作废。安装时必须重新校验 `conversationId/runId/executionId/runGeneration/inputRevision/resetVersion`。

## 7. WorkingMemory

### 7.1 家族

`objective、hardConstraints、decisions、findings、openQuestions、failedAttempts、artifacts、modifiedFiles、verification、remainingSteps、evidence、acceptedInputs、superseded`。

每条有稳定 ID、来源、版本、状态、来源证据和必要的替代关系。

### 7.2 权限

模型只提交 `WorkingMemoryDelta`；宿主 reconcile 后产生完整快照。硬约束、授权、验证通过、完成状态只能由用户原始事件或宿主回执产生，模型不能自报。

### 7.3 支持性

证据校验拆成 `provenanceValid` 与 `supportStatus(supported|contradicted|insufficient|unknown)`。真实 quote/hash 只证明来源真实，不证明结论。

硬约束必须保留例外和条件；截断导致语义不完整时不得作为可执行约束。

### 7.4 accepted-but-unmaterialized 硬约束

通过 pending directive 投影持续可见，按 inputId 去重；只保存引用和必要约束投影，不复制正文，避免物化后重复。

### 7.5 生命周期

Evidence 有 `available|omitted|erased|missing` 状态、sourceVersion、branchId、rollbackEpoch。GC/截断/隐私删除必须计算所有根和级联失效；audit JSONL 不是权威证据源。

`available -> omitted` 必须先提交降级裁决；`missing` 触发只读恢复，不得伪装成 omitted。

rollback/edit/regenerate/branch 必须同事务失效或重定位 WorkingState、verification、artifact、evidence。

## 8. 并发与事务

- 每会话同步无 await reducer；I/O 是 reducer 外 effect，完成只能投递命令。
- 每会话单写者 JournalSequencer；事务帧连续，序号/哈希由线性化点分配。
- 完成命令在同步 reducer 重新校验 `conversationId/runId/executionId/runGeneration/inputRevision/resetVersion`。
- 破坏性动作同事务推进 revision、失效旧 execution、取消回调、隔离旧 mailbox。
- 同一会话同一时刻最多一个常规采样请求处于 Sent；不同会话可并行。

### 8.1 版本轴

```ts
VersionVector {
  journalSeq, historyVersion, inputRevision, projectionEpoch,
  rollbackEpoch, resetVersion, lineageId, branchId
}
```

普通 append/工具结果/成功响应只推进 `journalSeq/historyVersion`；物化推进 historyVersion；rollback/edit/delete/regenerate/branch 推进 inputRevision/rollbackEpoch/projectionEpoch；压缩安装推进 projectionEpoch；进程恢复推进 resetVersion。

## 9. Journal v2、持久化与恢复

### 9.1 唯一提交点

所有事务必须“数据帧 + 独立 CommitMarker”。CommitMarker 占 seq、参与链，精确绑定 `recordSeqs/payloadHash/chainAnchor`。数据帧与 CommitMarker 同段；事务放不下当前段剩余空间时整事务滚动，禁止跨段事务。

### 9.2 扫描与坏尾

扫描遇到第一个坏帧、坏 CommitMarker、seq/chain 不连续即停止；后续字节只隔离，禁止跳过坏帧寻找后面的提交帧。恢复后的第一次 append 前，必须把已提交末尾之后的尾部截断或改名隔离，并持久化隔离/保留清单。

### 9.3 写者状态

```text
Healthy -> Appending -> Syncing -> Healthy
    |          |           |
    |          +-----------+--> CommitUnknown -> Recovering -> Healthy
    +--> ReadOnly(原因)
```

短写、fsync/close/目录同步错误、锁丢失都可能留下“已提交但未确认”的事务；一律进入 `CommitUnknown`，只靠日志裁决，禁止复用 txnId 重试或直接回滚 live。`CommitUnknown` 期间停止分配新 seq、停止投影发请求、停止 GC/截断。

### 9.4 段与代次

段头绑定 `journalId/segmentId/baseSeq/baseAnchor/writerEpoch`。跨段锚点是上一段最后一个有效帧的 chainHash。隐私擦除引入 `journalGeneration` 与原子活跃代次指针；普通 append 不切换代次。

### 9.5 快照

快照绑定 `{journalId, appliedSeq, appliedChainHash, stateHash, retentionManifestId, closureRootHash}`。`appliedSeq` 必须是 CommitMarker 的 seq；`appliedChainHash` 必须命中保留链锚点集合。缺链锚点或 closure 根不符时不得作为回放/截断根。

### 9.6 恢复

恢复目标是应用当前合法代次中的全部已提交事务，而不是恢复崩溃前 Installed 缓存。Committed 优先于 Installed。

物理损坏回退旧 checkpoint 必须证明：baseAppendSeq/baseChainHash 匹配、suffix 连续、版本可导出、区间无 rollback/delete/reset、状态哈希一致；否则禁止回退。

坏尾先截断/隔离，再允许新 append；重复恢复 stateHash 相同。

### 9.7 上限（建议冻结值）

| 常量 | 值 | 语义 |
|---|---:|---|
| `MAX_RECORD_PAYLOAD_BYTES` | 256 KiB | 超出必须 blob 化 |
| `MAX_TXN_BYTES` | 1 MiB | 含帧头尾 |
| `MAX_TXN_RECORDS` | 256 | 超出拆成有业务屏障的多事务 |
| `SEGMENT_MAX_BYTES` | 8 MiB | 含段头 |
| `MAX_FRAMES_PER_SEGMENT` | 100,000 | 防异常 |
| `MAX_PENDING_TXNS` | 64 | 背压 |
| `MAX_PENDING_BYTES` | 8 MiB | 背压 |

### 9.8 平台能力待实测

ArkTS `fsync`、目录 fsync、OS 文件锁、原子创建/截断/rename 语义必须实测。若平台既没有 OS 文件锁，也不能证明原子创建/截断/rename，则多进程写必须禁用，只能单进程写、其他实例只读。

## 10. 持久根、RetentionManifest 与隐私

### 10.1 三层根

- **认证根**：当前 journalId/代次/活跃段、未合法截断的已提交事务、链头与保留锚点、CommitUnknown、坏尾隔离、当前有效 RetentionManifest、活跃 EraseManifest/tombstone。
- **语义根**：当前 replacement 完整强引用闭包；每个活跃分支最近 1 个可回退 checkpoint 和分叉点；branch 默认保留到用户删除；WorkingMemory/evidence/verification/artifact；未物化 mailbox；已物化未投递后缀；DeliveryUnknown；协议绑定/工具配对/resume；强审计模式下 `seq > appliedAuditSeq` 的事实；用户 pin；rollback/accepted tombstone。
- **运行根**：未完成 blob allocation/staging、正在写入/fsync 的事务、待裁决坏尾/隔离、正在执行的擦除代次、跨会话 GC 全局租约。

审计 JSONL、UI/search 投影、引用计数表永不作事实根。

### 10.2 强引用图

每个记录类型必须有确定性的 `extractRefs(record)`；未知字段、未知 record type、未知 schema version 一律使 GC 停止。引用带类型、目标、强度（strong/weak/audit_only）和版本。任一强引用目标缺失/hash 不符即 `DanglingStrongRef`，停止安装新快照/GC/截断，进入只读恢复。

### 10.3 RetentionManifest

普通 GC 的唯一删除授权。清单在 sequencer 无交错屏障上生成，绑定 `journalId/baseSeq/baseChainHash/rootPolicy/closureHash`，作为 `H` 的直接后继事务提交并 fsync，然后才能删除。

快照保存 `retentionManifestId + closureRootHash`，复用分页 Merkle closure，不内联全量引用。

清单提交后的新事务只能引用 `H` 时已可达对象或已登记新对象；删除器 unlink 前仍检查后继 ref delta。

### 10.4 段截断

只有当已提交快照覆盖段尾、链锚点连续、快照完整语义闭包已保留、新保留清单已提交，才能删除旧段。旧段含 evidence 原始正文而当前 WorkingState 仍引用时，要么保留旧段，要么先把 evidence 迁移到独立 blob/归档并提交新引用。

### 10.5 隐私擦除

选择性擦除必须建立净化后的新日志代次：旧代次提交 `EraseManifest(prepared)` -> 构造净化状态 -> 新代次 baseline 提交 -> fsync -> 原子切换活跃代次指针 -> 删除旧代次全部派生副本 -> 提交 `EraseCompleted`。

完整会话擦除删除全部代次、审计、UI/search、tmp/bak/quarantine/spill/附件缓存，保留最小防复活 tombstone。

默认只承诺“应用命名空间内已知副本已删除，已阻止应用内旧副本复活”；不承诺 Flash 取证级擦除。

### 10.6 默认策略与用户确认边界

默认：强审计；每活跃分支保留最近 1 个可回退 checkpoint 和分叉点；branch 保留到用户删除；仅同会话物理 blob 去重；工具批次为采样屏障；配额/扫描不足时停止 GC/截断并只读。

必须用户显式选择：弱审计、跨会话去重、取证级擦除文案、扩大擦除范围、删除 pin/默认 branch/最近 checkpoint、以存储压力把 available 证据降为 omitted。

## 11. Rollback / Edit / Regenerate / Branch

### 11.1 统一原则

HistoryFact 永不修改；所有变化都是新事实。Lineage/Branch 是可见性命名空间，不是另存一份完整历史。

### 11.2 Rollback

先在真实用户轮次边界计算 `firstRemovedTurnBoundary`，再对 replacement/working memory/protocol/delivery 做同事务投影裁决。

```ts
RollbackApplied {
  rollbackId, target, firstRemovedTurnId, firstRemovedHistorySequence,
  removedTurnIds[], removedInputIds[], baseAppendSeq, baseChainHash,
  resultingHistoryVersion, resultingProjectionEpoch,
  acceptedTombstones[],
  deliveryRuling { sampledThroughUnchanged, visibleHistoryThrough, reDeliveryForbidden },
  workingMemoryRuling { invalidatedFacts, invalidatedEvidence,
                        invalidatedArtifacts, invalidatedVerifications,
                        rebasedRemainingSteps },
  replacementRuling { survivingReplacementIds, invalidatedReplacementIds, newLineageId },
  protocolRuling { invalidatedBindingIds, newProjectionEpoch },
  externalSideEffects: 'not_rolled_back'
}
```

checkpoint 存活按覆盖区间判定，不按 `rollbackEpoch` 一刀切。

**不回滚外部副作用**：文件、命令、网络请求、已发送消息不自动撤销；UI 必须明示。

### 11.3 Edit / Regenerate / Branch

- Edit：目标真实轮次前创建新 branch，写新 `InputAccepted` 带 `supersedesInputId`；旧 evidence/verification 按 lineage 失效。
- Regenerate：保留目标 user turn，替换 assistant 及其后依赖轮次到旧 branch；新 branch 继承用户硬约束，不继承被替换回答的 findings/verification/artifacts。
- Branch：只共享 forkPoint 之前不可变事实；之后事实必须显式导入；继承 replacement 时重验 evidence availability 和 supportStatus；文件/工具副作用不自动分支。

### 11.4 Mailbox 裁决

rollback/edit/delete/regenerate 时，旧 inputRevision 的未物化条目标记 `orphaned`；UI 可见、不得采样、不得静默删除。用户可显式 `RequeueInput` 到新 branch。materialized 但未 sampled 的条目留在真实历史，当前 branch 可见性由 rollback 边界决定。sampled 条目不重复投递。

## 12. 协议投影

每个协议先构造最终发射对象，再计算指纹。发射对象已包含 extraBody 合并、Anthropic 同角色合并与 tool_result 提升、Completions system 位置、Responses instructions/reasoning item、实际字段顺序。

- `usageRequestFingerprint`：token 账可比性。
- `reasoningBindingPrefixHash`：签名/加密 reasoning 回传合法性。

每条 assistant 保存自己的发射前缀哈希。三协议 reasoning 不互译；跨协议/endpoint class 默认 unbound。工具 callId 来自稳定事实 ID，aborted 使用固定 namespace UUIDv5。

发射前校验：每个 call 恰好一个 result；每个 result 恰好一个 call；顺序一致；callId 集合相等；无跨 batch 交错；aborted ID/内容稳定。任何失败拒绝发射，不“尽量修一下再发”。

## 13. 预算与成本

三本账：上下文、计费、价值。每次请求尝试记录 requestId/attemptId/requestKind/provider/model/protocol/shape/usage/cache/cost/duration；失败、重试、后台摘要都入账。估算与 provider_reported 分列。

WorkingMemory 渲染计入预算，稳定锚点与易变状态分区，避免每次验证变化污染前缀。不可裁 family 超预算时有限步进入 degraded/blocked；净收益非正有明确策略。

详细设计见 `20-cost-validation-design.md`。

## 14. 双循环收敛

迁移前置条件：先冻结双循环并收敛到单一驱动入口，再接入内核。详细阶段、双读对照与删除条件见 `19-dual-loop-convergence.md`。

核心裁决：

1. `WORK_USE_DRIVER_LOOP` 不再作为长期双实现开关；只允许短期迁移开关，必须有删除条件。
2. 旧 `executeWorkLoop` 与 driver 版共享同一状态所有权（`conv.messages` + 单个 `LoopMessage[]` live window + 全局 streaming/run 状态）；先统一状态所有权，再谈内核。
3. `WorkLoopSimulator` 只作测试 oracle，不是第二内核；必须与唯一驱动的决策序列等价。
4. 禁止长期双内核；双读对照必须有差异分类、退出阈值和最终删除条件。

## 15. 迁移

旧数据不能全设 pending。迁移写 `LegacyDeliveryBaselined{throughSequence, confidence:legacy_assumed, ruleVersion}`，不伪造 InputSampled。末尾不完整 turn/空工具结果/明显中断尾部才 pending。

断网超预算只对 assumed 前缀确定性降级，保留最后 N 个完整 turn 和 pending 尾部，记录 legacy_degraded；首次网络请求不是唯一水位推进机会。

迁移阶段见 `19-dual-loop-convergence.md`。

## 16. 验证与反证

七类验证：

1. 状态机模型检查：并发、旧候选、插话、工具、取消、回滚、恢复。
2. 持久化断点故障注入：写、fsync、rename、段滚动、GC、快照、擦除。
3. 确定性模型桩：摘要、幻觉、超长、协议切换。
4. 长程仿真：240+ 步、多次压缩、插话、切换、重启。
5. 反事实成本：不压缩/六节/WorkingState/预算化 WorkingState。
6. 负对照：真引用错结论、截断例外、证据悬空、回滚复活、全量保留作弊。
7. 双循环差分：同一输入轨迹下唯一驱动与 simulator 决策序列等价。

“连续 10 次压缩”必须同时检验存在性、状态正确性、支持正确性、经济性；负对照必须能失败。

## 17. 已证实 / 设计选择 / 待实测

### 17.1 已证实（源码取证）

- 双循环并存且共享状态所有权；`WORK_USE_DRIVER_LOOP=true` 当前走 driver 版。
- 代码中不存在 sampledThrough/InputAccepted/InputMaterialized/DeliveryUnknown/CommitMarker/journal。
- `StorageManager` 无 fsync、无目录 fsync；`flushConversations` 不是事务回执。
- `SessionLogService` 是 fire-and-forget JSONL，不能作事实源。
- `ContextCheckpointLogic.project` 是“消息 ID + count + 32bit FNV 指纹定位覆盖点 + suffixStartIndex”，不是 WorkingMemory。
- `generateMessageId` 使用时间戳 + Math.random；工具 callId 来自模型响应；无稳定 namespace UUIDv5。
- regenerate 是 UI 数组 splice + 追加“重新回答”用户消息。

### 17.2 设计选择

统一事实入口分逻辑流；工具批次采样屏障；DeliveryUnknown 默认不自动重发；CommitMarker 唯一提交；RetentionManifest 唯一删除授权；净化新代次擦除；双循环先收敛再接入内核。

### 17.3 待实测

- provider 幂等能力矩阵（OpenAI/Anthropic/DeepSeek/兼容端点）。
- ArkTS fsync/目录 fsync/OS 文件锁/原子 rename/截断语义。
- 真实存储扫描成本、合并 fsync 窗口对延迟/耗电影响。
- 缓存前缀稳定性与反事实净收益。
- 大工具结果直接入史 vs 先 spill 再引用的成本差。
- 跨协议 reasoning 绑定的 provider 实际校验行为。

## 18. 当前仍需关闭的设计问题

1. WorkingMemory 支持性判定中，宿主规则、验证器、模型提议、人审的精确边界。
2. 预算净收益的真实小样本校准和反事实实验方案（20 已给框架，待实测）。
3. 空闲发送是否在 `AcceptInput` 事务内同时物化，还是统一等 `PrepareSampling`。
4. `coveredThrough` 与 active replacement 的摘要覆盖范围如何精确映射到逻辑窗口索引。
5. 工具幂等分类的逐工具清单。

## 19. 本轮已否决且不得复活的方案

- `pending = seq > sampledThrough`；`pending -> suffix` 固定重排；冻结 `pendingRange` 自动扩展。
- 单帧自提交；`InputSampled` 由摘要/恢复/失败推进；只存六节摘要；真实 quote 等于支持结论。
- 只靠 appliedSeq/stateHash 判断快照；只记录 numTurns 的 rollback；最终发射对象之前计算协议指纹；随机 callId 兜底。
- 所有生产者共享一个持久 FIFO 统一物化。
- 工具批次作为持久化事务屏障（等全部完成才提交结果）。
- 工具结果按完成顺序进入真实历史。
- 审计 JSONL/UI/search/引用计数表作事实根；先删后补 availability。
- 追加 `SessionDeleted` 冒充隐私擦除。
- 长期双内核或无限期双读对照。

# 13 — 输入仲裁：统一事实入口，不统一模型物化队列

时间：2026-12-30 UTC
性质：只读设计裁决；不修改仓库、不实现、不构建。
对象：`design/11`、`design/12`、`research/10` 与当前 Guncat `SteerQueue`、工具执行、压缩入口。

补充取证：Codex `TurnInput` 明确区分 `UserInput`、`FunctionCallOutput`、`ResponseItem`、`InterAgentCommunication`；`UserInputMetadata.acceptance_order` 独立于历史顺序；`run_hooks_and_record_input_entries` 对工具输出使用独立持久化屏障；`compact_pending_input` 只保护未采样邮件并把摘要插到其前面。它们共同证明“同一入口”不等于“同一种物化语义”。

## 1. 结论

**不采用“所有生产者共享一个持久 FIFO，再按 acceptanceSeq 统一物化”。**

采用：**所有外部进入内核的命令先经过同一个每会话 `JournalSequencer` 定序并持久化；进入日志之后，按事实类型使用不同的逻辑流和物化规则。**

```text
用户/系统/工具/控制命令
          │
          ▼
  每会话单一事实入口（ingressSeq）
          │
          ├─ InputAccepted       → mailbox，等待 PrepareSampling
          ├─ ToolExecutionCompleted → 只进事实层回执；ToolBatchSealed 后按 call 序生成真实历史 result
          ├─ ControlAccepted     → 控制状态机，不进入模型历史
          └─ HostFactRecorded    → 宿主事实/工作记忆，不冒充用户消息
```

这样做不是保留多套互相竞争的队列，而是承认三件事：

1. **持久化顺序**必须全序；
2. **模型历史顺序**必须是因果顺序，不是所有事件的到达顺序；
3. **控制命令**可以改变状态，但不等于要发给模型看的内容。

因此，`ingressSeq` 只回答“内核先接受了哪个事实”，`mailboxSequence` 只回答“外部输入之间谁先谁后”，`historySequence` 只回答“真实模型历史中谁在谁前”。三者不得互相替代。

## 2. 为什么单一 FIFO 会失败

### 2.1 工具对被拆散

合法交错：

1. assistant 发出工具调用 `C`，进入真实历史；
2. 工具开始执行；
3. 用户插话 `U` 被持久化；
4. 工具结果 `T` 到达。

若统一按 acceptanceSeq 物化，结果是 `C -> U -> T`。这不仅让 U 看起来插入了工具事务，还会使 Anthropic/Completions/Responses 的 tool_use/tool_result 配对失效。

统一 FIFO 若允许“T 跳过 U 先物化”，则已经不再是 FIFO，而是带优先级的因果调度器；其真实规则必须另行定义。

### 2.2 控制命令被错误地当成模型输入

`/compact`、取消、回滚、切换模型、批准工具，都是命令。把它们放进模型输入 FIFO 会产生三个错误语义：

- 命令被摘要或投递证明覆盖，仿佛模型已经“读过命令”；
- 命令排队等待采样时，用户以为已经生效，实际没有；
- 取消命令排在长工具结果之后，无法及时中断。

控制命令应当**接受即裁决**，其结果可以影响下一次采样，但命令本身不进入真实历史，除非用户明确要求保留一条可见审计说明。

### 2.3 队头阻塞

统一物化连续前缀时，一个超大工具结果、媒体对象或损坏的 accepted 输入会阻塞其后所有用户消息。移动端尤其明显：用户已经点了“停止”或补充了关键约束，却因为前面的大对象无法进入请求而继续等待。

分逻辑流后，控制命令仍可立即执行；用户输入可以按预算裁剪或明确阻塞，工具结果可以独立 spill，不互相拖死。

### 2.4 持久化成本没有因为统一 FIFO 而消失

把所有内容都塞进一个 mailbox 并不等于少写一次。工具结果必须先保存，用户输入也必须先保存；统一队列只是把 `InputAccepted` 改名为通用 envelope。真正昂贵的是内容复制、fsync 次数和全量投影，而不是记录类型数量。

所以正确优化是：**内容只存一次、事务批量提交、按会话单写者合并 fsync**，而不是让所有事件共享一种生命周期。

## 3. 最终记录模型

### 3.1 入口信封

所有命令先形成 `IngressEnvelope`：

```ts
IngressEnvelope {
  ingressId: string
  conversationId: string
  producer: 'user' | 'tool' | 'system' | 'control' | 'recovery'
  producerId: string
  idempotencyKey: string
  ingressSeq: u64             // JournalSequencer 分配；只用于审计和恢复
  acceptedAt: number
  payloadRef: ContentRef
  payloadHash: string
  schemaVersion: number
}
```

`ingressSeq` 不直接决定模型历史顺序。它只保证同一日志中所有事实有一个可重放的全序。

### 3.2 外部输入

```ts
InputAccepted {
  inputId: string
  clientMessageId: string
  mailboxSequence: u64
  kind: 'user' | 'developer' | 'system_context' | 'external_context'
  contentRef: ContentRef
  contentHash: string
  inputRevision: u64
  acceptedAt: number
  directiveProjection?: DirectiveProjection
}
```

- `mailboxSequence` 只在“可能进入模型真实历史的用户/上下文输入”之间分配。
- 工具结果、控制命令、宿主回执不占用该序列。
- `InputAccepted` 持久化成功才算 UI 的 accepted。
- 同一 `clientMessageId` 重试必须返回原 inputId，不能生成第二份正文。

### 3.3 工具结果

```ts
ToolResultRecorded {
  toolResultId: string
  pairId: string
  callId: string
  runId: string
  executionId: string
  hostOutcome: 'ok' | 'error' | 'timeout' | 'cancelled' | 'schema_error'
  resultRef: ContentRef
  resultHash: string
  causalAnchor: HistorySequence   // 对应 tool_call 所在位置
  acceptedAt: number
}
```

工具结果写入真实历史的规则：

1. `PrepareSampling` 在当前 turn 存在未决工具调用时必须阻塞，因此正常路径不会出现 `C(call) -> U(materialized) -> T(result)`；
2. 工具结果按完成事实顺序追加到真实历史尾部；同一 assistant 的多个工具可按各自完成顺序记录，投影时按 call 顺序组织；
3. 若 call 已被编辑/回滚移除，迟到结果只留审计事实，不进入当前真实历史投影；
4. 对遗留/损坏历史中已经交错的 call/result，投影只能拒绝或进入降级修复，**不得通过重排真实历史来伪造工具对**。

因此，正常路径的真实历史顺序本身就是 `C -> T -> U`，协议发射不需要再“修顺序”。这比“先允许交错、再由投影整理”更强，也更容易验证。

### 3.4 控制命令

```ts
ControlAccepted {
  controlId: string
  kind: 'compact' | 'cancel' | 'rollback' | 'edit' | 'regenerate' |
        'approve' | 'switch_model' | 'switch_protocol' | 'delete'
  targetVersion: VersionVector
  requestedBy: 'user' | 'host' | 'policy'
  payloadRef?: ContentRef
}

ControlResolved {
  controlId: string
  outcome: 'applied' | 'rejected' | 'superseded' | 'needs_confirmation'
  resultingVersion: VersionVector
  reason: string
}
```

控制命令接受后立即进入同步 reducer 裁决；不等待 `PrepareSampling`。`/compact` 可以在任务运行中接受，选择当前安全前缀开始准备；普通 append 不使候选失效，破坏性命令才推进 epoch 并作废候选。

### 3.5 系统注入

系统注入分两类，不能混为一谈：

- **模型上下文输入**：如工作区说明、技能内容、外部上下文，进入 `InputAccepted`，有 mailboxSequence，等待物化；
- **宿主状态**：如网络变化、权限变化、文件观察、预算告警，写 `HostFactRecorded`，只更新宿主状态或 WorkingMemory，不伪装成用户消息。

## 4. 物化规则

### 4.0 安全采样屏障

`PrepareSampling` 的前置条件包含：`currentTurnUnresolvedToolCalls == 0`。用户插话只进入 mailbox，不解除该屏障；只有工具结果、超时、取消或稳定的 aborted result 全部落定后，才能物化下一批用户输入。用户若要求立即打断，必须走控制命令取消工具并生成中断结果。

### 4.1 唯一模型输入物化点

`PrepareSampling` 只物化 mailbox 中的连续前缀，但不是简单“全部 accepted 都发”。它必须先产生一个明确计划：

```ts
SamplingPlan {
  planId: string
  runId: string
  executionId: string
  inputIds: string[]          // 本次确实要发射的连续前缀
  materializedThrough: u64
  historyBaseAppendSeq: u64
  historyBaseChainHash: string
  requestKind: 'normal'
}
```

事务提交 `InputMaterialized + HistoryAppended` 后，才能生成最终 RequestPlan。若某条输入因预算/模态/策略不能发射，则它及其后的输入都不能物化，避免“物化了却没发”的虚假状态；但可以只选择一个较短连续前缀。

### 4.2 工具结果不等待 mailbox

工具结果到达后直接进入真实历史，不等待前面用户输入物化。这样形成：

```text
A(tool_call) -> T(tool_result) -> U(user)
```

这是**执行事实顺序**：模型先请求工具，工具完成，随后用户插话才进入下一次采样。它与用户何时点击发送无关，但用户 UI 仍按 acceptanceSeq 展示，不跳位。

若产品要求“用户插话应打断工具”，那必须走 `CancelRun/InterruptTool`，并生成明确的中断结果；不能靠把 U 插到 C/T 中间来表达。

### 4.3 统一提交不等于统一 fsync

每会话 `JournalSequencer` 可以把同一时刻的多个已接受命令组成一个物理事务批次，但批次内记录类型不同：

- 各自保留独立 commit 语义；
- 一个命令失败不能部分提交另一个命令；
- CommitMarker 只认领本事务 recordSeqs；
- 单写者合并 write/fsync，降低移动端成本。

## 5. 体验裁决

### 5.1 发送延迟

用户点击发送后，UI 在 `InputAccepted` 提交后显示 accepted；不需要等模型请求，也不需要等工具结果。若当前有常规采样在途，UI 明确显示“已接受，等待下一次发送”；若处于 DeliveryUnknown，显示“上次请求结果未知，需确认后重试”。

### 5.2 插话语义

默认策略是“不打断当前工具/请求，下一次采样生效”。若用户选择立即打断，系统必须：

1. 持久化控制命令；
2. 取消当前 run/execution；
3. 为未完成工具生成稳定 aborted result；
4. 将旧 run 的未物化 mailbox 条目标为 orphaned；
5. 由用户决定是否把孤儿输入带入新 run。

### 5.3 为什么不让工具结果进 mailbox 再物化

工具结果进入 mailbox 会引入一个无收益的“accepted 但未物化”窗口，并要求压缩、GC、回滚、投递证明都处理工具结果的 pending 状态。工具结果本来就是宿主已经发生的事实，直接记录更简单，也更符合 Codex 的 `ResponseItem`/工具输出事实流。

## 6. 崩溃恢复

| 断点 | 恢复裁决 |
|---|---|
| 用户命令已到，InputAccepted 未提交 | 未接受；客户端用同一 clientMessageId 重试 |
| InputAccepted 已提交，未物化 | mailbox 保留；不进真实历史；约束投影仍可生效 |
| 物化事务提交，请求未发 | 真实历史保留；下一次请求发送；不推进 sampledThrough |
| 工具结果事务提交 | 真实历史保留；恢复后不重复执行工具 |
| 工具结果数据帧完整但无 CommitMarker | 不生效；工具是否实际执行由宿主回执另行裁决 |
| 控制命令已提交未裁决 | 按日志顺序重放裁决，保证同一结果 |
| 控制命令已裁决未投影 | 投影重建，不重复执行副作用 |

## 7. 与 v3 的直接修订

- `design/11 §2.2` 的“用户/系统输入进入 mailbox”保留，但补充：不是所有系统事件都属于 mailbox。
- `design/11 §2.3` 的“工具调用/结果直接追加真实历史”保留，并补上投影原子区间规则。
- `design/12 §3.2` 的“mailbox 条目状态”只适用于外部模型输入，不扩展到工具结果和控制命令。
- `design/12 §12.1` 关闭：选择“统一事实入口 + 分逻辑流”，不是统一 FIFO。
- `design/12` 的 `PrepareSampling` 需增加 `SamplingPlan`，明确只物化本次确实发射的连续前缀。

## 8. 不变量

1. `INV-I1`：每个外部命令先持久化，再产生可见状态；UI accepted 不早于提交。
2. `INV-I2`：ingressSeq、mailboxSequence、historySequence 语义分离，禁止互相推导。
3. `INV-I3`：控制命令不进入模型真实历史，不被摘要“确认”。
4. `INV-I4`：工具结果不因 mailbox 前缀阻塞而延迟；工具对在最终协议发射对象中合法。
5. `INV-I5`：真实历史只按事实提交序追加；投影不得通过重排修复因果。
6. `INV-I6`：普通用户输入不推进 inputRevision；只有破坏性动作推进。
7. `INV-I7`：同一 inputId 的正文只存一份；WorkingMemory/摘要/历史只引用。
8. `INV-I8`：恢复不重复执行工具、不重复物化输入、不重复裁决控制命令。
9. `INV-I9`：存在未决工具调用时禁止 `PrepareSampling`；正常真实历史不得出现 call/result 被用户输入拆开。
10. `INV-I10`：工具结果有独立持久化屏障，不能因同批用户输入的持久化策略而降级。

## 9. 必测反例

- `C -> U accepted -> T`：最终发射对象工具对完整，真实历史顺序可解释，UI 不跳位。
- 工具执行期间连续 20 条插话：mailbox 顺序稳定，T 不被阻塞。
- `/compact` 与工具结果同时到达：控制命令和事实各自原子提交，压缩不吞插话。
- 工具结果提交后进程崩溃：恢复不重跑工具，结果只出现一次。
- 用户输入物化后、请求前崩溃：恢复不重复物化，下一次请求包含一次。
- 控制命令数据帧完整但无 CommitMarker：不得生效。
- 统一 FIFO 方案作为负对照：必须能观察到工具对拆散或队头阻塞。

## 10. 待实测而非待拍脑袋

- 每会话合并 fsync 的批量窗口对发送延迟和耗电的实际影响；
- 大工具结果直接写真实历史与先 spill 再引用之间的成本差；
- 控制命令与普通事实共用 JournalSequencer 时的队列优先级，确保取消不被大批量写入饿死。

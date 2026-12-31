# 14 — DeliveryUnknown、回滚、编辑、重生成与分支的统一裁决

时间：2026-12-30 UTC
性质：源码取证 + 架构设计；不修改仓库、不实现、不构建。

对象：`design/11`、`design/12`、Guncat 当前发送/停止/编辑/重生成/删除路径，以及 Codex 的 rollout 重建、历史回滚和输入接受机制。

## 1. 结论

DeliveryUnknown、rollback、edit、regenerate、branch 不是四个独立功能，而是同一个问题的四个切面：**已经发生过的事实不能被改写，但当前可见历史、投递证明、工作状态和协议绑定必须一起裁决。**

统一采用：

1. `HistoryFact` 永不修改；所有变化都是新事实。
2. `Lineage/Branch` 是可见性的命名空间，不是另存一份完整历史。
3. `DeliveryUnknown` 只表示“请求可能已发出，结果不可证明”，不是失败，也不是成功。
4. `Rollback` 先在真实用户轮次边界上计算，再对 replacement/working memory/protocol/delivery 做同事务投影裁决；不回滚外部文件副作用。
5. `Edit/Regenerate` 是 rollback + 新分支/新输入，不是原地替换消息。
6. `sampledThrough` 只增不减，不因 rollback 改写；历史可见水位与投递事实水位分离。

## 2. 直接源码取证

### 2.1 Codex 的 rollback 不是“删除最后 N 条展示消息”

`core/src/session/rollout_reconstruction.rs` 的反向重放会识别真实用户轮次边界、turn segment、checkpoint、rollback marker：

- `ThreadRolledBack` 累加 `pending_rollback_turns`（约 372-378 行）；
- 每个 segment 依据真实 `UserMessage` 或 instruction boundary 标记 `counts_as_user_turn`（约 417-423、500-506 行）；
- `finalize_active_segment` 消耗 rollback 计数（约 133-140 行）；
- 选择带完整 replacement history 的 checkpoint 后，只重放其 suffix（约 564-579 行）；
- suffix 中遇到 rollback，才调用 `history.drop_last_n_user_turns(...)`（约 642-646 行）。

`core/src/context_manager/history.rs:1214` 的 `drop_last_n_user_turns` 同时处理：

- 真实用户消息边界；
- pre-turn context；
- review history；
- retained context/verified answers；
- 同 acceptance boundary 的 assistant/function call 附属项；
- model-switch 等上下文片段。

因此，rollback 的本质是“**真实轮次边界 + 附属状态裁决**”，不是 UI 删除。

### 2.2 Codex 的投递/接受顺序也是分域的

`core/src/session/input_queue.rs` 的 `TurnInput::UserInput` 带 `UserInputMetadata.acceptance_order`；工具输出是另一种 `TurnInput::FunctionCallOutput`。

`take_eligible()` 只在采样点把 mailbox 交给当前 turn；`mail_deferred`、turn-local pending input、active turn 归属分别维护。

这证明：**用户接受顺序、真实历史顺序、投递状态不能用一个序号替代。**

### 2.3 Guncat 当前没有这些裁决

现状取证已经确认：

- `steerWork()` 先改内存队列和 `conv.messages`，再 fire-and-forget 持久化；
- `executeWorkLoopDriver()` 启动会清 `workSteerQueue`；
- `StorageManager.flushConversations()` 不是事务回执；
- 编辑/重生成/删除以 UI `Message[]` 改写为主，缺少真实历史边界、投递水位、协议绑定和 WorkingMemory 的同事务裁决；
- `dropThinkingSignatures()` 只能整批清协议状态，不能表达哪些历史仍可见、哪些 reasoning 仍绑定。

## 3. 统一版本轴

### 3.1 必需轴

```ts
VersionVector {
  journalSeq: u64              // 全局事实顺序
  historyVersion: u64           // 真实历史投影版本
  inputRevision: u64           // 破坏性输入/历史边界版本
  projectionEpoch: u64         // 协议/前缀绑定版本
  rollbackEpoch: u64           // 回滚/分支版本
  resetVersion: u64            // 进程/恢复代次
  lineageId: string
  branchId: string
}
```

语义：

- 普通 append、工具结果、成功响应：只推进 `journalSeq/historyVersion`；
- 物化 mailbox：推进 historyVersion，不推进 inputRevision；
- rollback/edit/delete/regenerate/branch：推进 inputRevision、rollbackEpoch、projectionEpoch；
- 每次压缩安装：推进 projectionEpoch；
- 进程恢复：推进 resetVersion；
- 跨分支：branchId 改变，显式导入前不共享“当前事实”。

### 3.2 两条水位

```ts
DeliveryWatermark {
  sampledThrough: u64          // 只由成功常规响应推进，永不回退
  visibleHistoryThrough: u64   // 当前 branch 可见历史边界，可被 rollback/branch 改写
}
```

为什么必须分开：

- rollback 后，旧输入曾经被模型看过，这是不可撤销的历史事实；
- 但它可以从当前工作上下文中移除；
- 如果把 sampledThrough 回退，系统可能把已经送达的输入再次物化，制造重复投递；
- 如果只保留一个水位，就无法同时表达“曾投递”和“当前不可见”。

## 4. DeliveryUnknown

### 4.1 触发条件

请求已经进入“可能产生外部副作用”的区间，但响应事实未提交：

```text
SamplingIntent 已提交
  -> 请求开始发送 / 已发送
  -> 未收到完整可记录响应
  -> 进程崩溃、网络断开、取消、解析失败、响应不完整
```

注意：**只构造了请求、没有开始发送**不应进入 DeliveryUnknown；这种请求可以安全重发。

### 4.2 必须先持久化的 SamplingIntent

```ts
SamplingIntent {
  requestId: string
  attemptId: string
  runId: string
  executionId: string
  requestKind: 'normal'
  inputIds: string[]
  materializedThrough: u64
  coverage: SamplingCoverage
  projectionHash: string
  usageRequestFingerprint: string
  reasoningBindingPrefixHash: string
  finalEmissionHash: string
  provider: string
  model: string
  protocol: string
  endpointClass: string
  idempotencyKey?: string
  idempotencyCapability: 'provider_supported' | 'unknown' | 'unsupported'
  sendStartedAt?: number
}
```

`SamplingIntent` 与 `InputMaterialized` 可以同事务，也可以先 intent 后发送；但**发送前必须已经提交**。

### 4.3 状态机

```text
Prepared -> IntentCommitted -> Sending -> AwaitingResult
                                  |-> ResponseCommitted (成功)
                                  |-> FailedBeforeSend (未发)
                                  |-> DeliveryUnknown (可能已发)
                                  |-> CancelledUnknown (取消时可能已发)
```

规则：

- `FailedBeforeSend`：明确在发送前失败，允许自动重试同一请求，仍不推进水位；
- `DeliveryUnknown`：禁止自动重发；
- `CancelledUnknown`：用户取消时如果请求可能已发出，也按 DeliveryUnknown 处理，不得静默重发；
- 收到晚到响应时，必须按 run/execution/request 归属裁决；旧 run 的响应默认只进审计，不污染新 run；
- 同一 requestId 的响应重复记录必须幂等。

### 4.4 恢复 UI

恢复后必须展示一个明确状态，而不是让用户猜：

```text
上次请求结果未知
- 可能已经发送到 <provider/model>
- 覆盖 <N> 条输入 / <token 估算>
- 时间 <sendStartedAt>
- [安全重试：可能重复发送]
- [放弃本次投递并保留输入]
- [查看请求覆盖范围]
```

默认焦点不应放在“立即重发”，而应放在解释和选择。

### 4.5 用户选择

```ts
ResolveDeliveryUnknown {
  requestId: string
  resolution:
    | { kind: 'retry_with_new_attempt'; riskAccepted: true }
    | { kind: 'retry_with_same_idempotency_key' }
    | { kind: 'abandon_delivery'; keepInput: true }
    | { kind: 'mark_manually_confirmed'; evidence: string }
}
```

裁决：

- `retry_with_new_attempt`：生成新 requestId/attemptId；原请求保持 unknown；新请求仍可能重复，必须记录用户知情；
- `retry_with_same_idempotency_key`：只有 provider 能力矩阵明确支持且 key 语义可验证时可用；
- `abandon_delivery`：输入留在真实历史/待处理区，但不得再次自动发送；用户可以手动重新发送；
- `mark_manually_confirmed`：只用于用户有外部证据（例如服务端后台）时，必须记录来源，不能由内核推断。

### 4.6 幂等能力矩阵

不能假设所有 provider 都支持幂等键。

| 能力 | 判定 | 恢复策略 |
|---|---|---|
| 显式幂等键 + 可查询 | 文档/实测确认 key 生效且可查 | 同 key 重试或查询 |
| 显式幂等键 + 不可查询 | 文档/实测确认 key 去重 | 同 key 重试，结果仍需记录 |
| 无幂等键，但有 responseId 查询 | 文档/实测确认 | 先查询，再决定 |
| 无幂等键，仅请求 ID | 请求 ID 不能防重复 | DeliveryUnknown，不自动重试 |
| 未知/兼容端点 | 默认不可信 | DeliveryUnknown，不自动重试 |

对 OpenAI/Anthropic/DeepSeek/兼容端点都要分别实测；不能从“OpenAI 风格 API”推断幂等能力。

### 4.7 与 sampledThrough 的关系

- `DeliveryUnknown` 不推进 sampledThrough；
- `retry` 成功后，只推进新请求实际覆盖且连续的前缀；
- 原 unknown 请求的覆盖集合不能被新请求顺带“跨洞确认”；
- 若用户放弃投递，这些输入仍是真实历史，但状态是 `delivery_unknown/abandoned`，不能被 compaction 伪装成“模型已知”；
- 压缩 safeCut 不应跨过 delivery unknown 的输入，除非用户明确选择“保留原文、标记未送达”的确定性策略。

## 5. Rollback 的精确算法

### 5.1 输入

```ts
RollbackCommand {
  rollbackId: string
  target: { kind: 'last_user_turns'; count: number }
       | { kind: 'before_turn'; turnId: string }
       | { kind: 'before_input'; inputId: string }
  base: VersionVector
  reason: string
  requestedBy: 'user' | 'host'
}
```

### 5.2 计算边界

必须先在真实历史上计算 `firstRemovedTurnBoundary`：

1. 只数真实用户轮次，不数 synthetic context、tool result、assistant commentary；
2. 轮次边界包含该用户输入、随后 assistant/tool 交互、同轮附属上下文；
3. accepted-but-unmaterialized 输入没有真实轮次边界，由 mailbox 单独裁决；
4. 已经进入 replacement 的轮次，必须通过 manifest 的真实边界定位，不能按展示顺序倒数。

### 5.3 事务内容

```ts
RollbackApplied {
  rollbackId
  target
  firstRemovedTurnId
  firstRemovedHistorySequence
  removedTurnIds[]
  removedInputIds[]
  baseAppendSeq
  baseChainHash
  resultingHistoryVersion
  resultingProjectionEpoch
  acceptedTombstones[]
  deliveryRuling {
    sampledThroughUnchanged: u64
    visibleHistoryThrough: u64
    reDeliveryForbidden: inputId[]
  }
  workingMemoryRuling {
    invalidatedFacts[]
    invalidatedEvidence[]
    invalidatedArtifacts[]
    invalidatedVerifications[]
    rebasedRemainingSteps[]
  }
  replacementRuling {
    survivingReplacementIds[]
    invalidatedReplacementIds[]
    newLineageId
  }
  protocolRuling {
    invalidatedBindingIds[]
    newProjectionEpoch
  }
  externalSideEffects: 'not_rolled_back'
}
```

### 5.4 Checkpoint 存活规则

不是按 `rollbackEpoch` 一刀切，而是按覆盖区间：

- replacement 完全位于被移除边界之前：可以存活；
- replacement 跨越边界：不能直接沿用，必须重建或标记不可投影；
- replacement 完全位于被移除区间：从当前分支失活，但审计保留；
- replacement 在边界之后：对当前分支不可见。

### 5.5 不回滚外部副作用

Rollback 只裁决“工作记忆和模型可见上下文”，**不回滚文件系统、已执行命令、网络请求、已发送消息**。

UI 必须明确：

```text
已回滚对话上下文；已执行的文件/命令副作用不会自动撤销。
如需撤销文件变更，请基于 modifiedFiles 生成新的显式操作。
```

否则用户会把“上下文回滚”误解成“世界回滚”。

## 6. Edit / Regenerate / Branch

### 6.1 Edit

编辑用户消息等价于：

1. 在目标真实轮次前创建新 branch；
2. 旧 branch 保留审计，不进入新 branch 当前投影；
3. 写入用户新版本 `InputAccepted`，带 `supersedesInputId`；
4. 旧版本 evidence/verification/working memory 按 lineage 失效；
5. 新 run 在新 branch 采样。

禁止原地修改 `Message.content` 后继续使用旧投递证明和协议绑定。

### 6.2 Regenerate

重新生成 assistant 不等于删除用户输入：

1. 保留目标 user turn；
2. 将目标 assistant 及其后依赖轮次放到旧 branch；
3. 新 branch 从同一用户输入开始重新采样；
4. 新 branch 继承用户硬约束，但不继承被替换回答的 findings/verification/artifacts；
5. 旧回答保留审计，不进入新 branch 模型上下文。

### 6.3 Branch

```ts
BranchCreated {
  branchId
  parentBranchId
  forkPoint: { journalSeq, historySequence, inputRevision }
  inheritedReplacementId?: string
  inheritedWorkingMemory?: 'revalidated' | 'minimal'
  reason
}
```

规则：

- branch 只共享 forkPoint 之前的不可变事实；
- forkPoint 之后的事实必须显式导入；
- 继承 replacement 时必须重验 evidence availability 和 supportStatus；
- 文件/工具副作用不自动分支；WorkingMemory 中的 modifiedFiles/verification 默认按“当前工作区共享现实”重新验证。

## 7. Mailbox 在破坏性动作中的裁决

```ts
MailboxEntry.state = accepted | materialized | sampled | cancelled | orphaned
```

- rollback/edit/delete/regenerate 时，旧 inputRevision 的未物化条目标记 `orphaned`；
- orphaned 条目 UI 可见、不得采样、不得静默删除；
- 用户可选择“带到新 branch”，必须写新 `InputAccepted` 或显式 `RequeueInput`；
- materialized 但未 sampled 的条目仍留在真实历史，当前 branch 是否可见由 rollback 边界决定；
- sampled 条目不重复投递；如用户想再次发送，创建新 inputId。

## 8. 崩溃矩阵

| 断点 | 恢复裁决 |
|---|---|
| SamplingIntent 写完、发送前崩溃 | 可安全重发；不进入 DeliveryUnknown |
| 发送开始后、响应前崩溃 | DeliveryUnknown；禁止自动重发 |
| 响应已收到、事务未提交 | 不知道是否可安全重放；按 unknown；若响应完整可落盘则优先记录 |
| 响应事务已提交、ack 丢失 | 恢复响应和水位；幂等补 ack |
| Rollback 命令已提交、执行未完成 | 按命令重放裁决；同一 rollbackId 幂等 |
| Rollback 边界算出、事务未提交 | 无效；重新计算，不产生部分失效 |
| Branch 创建已提交、新输入未接受 | 空分支保留；UI 可继续或删除 |
| Edit 新输入已接受、旧 branch 未隐藏 | 按 branch 事实恢复；旧 branch 只审计 |
| 旧 execution 响应晚到 | 按 run/execution/branch 归属裁决；默认不污染新 branch |

## 9. 必测反例

1. 请求 R 在途，U accepted，A 晚到；真实历史顺序和投递水位必须同时正确，不得把 A 变成 U 的回答。
2. 请求已发、响应未知；崩溃恢复后不得自动重发。
3. 用户选择重试；新 attempt 和旧 unknown 都可审计，覆盖集合不跨洞。
4. rollback 落在 replacement 内；真实用户轮次和附属状态正确，working memory 不复活。
5. rollback 后旧 sampled input 不重投；新输入使用新 inputId。
6. edit 硬约束后，旧 quote/version 不再支持当前 claim。
7. regenerate 后，旧 verification/artifact 不进入新 branch。
8. branch A/B 同 sourceItemId 不同后续；evidence/verification 不串线。
9. 旧 run 响应在新 run 后晚到；不得修改新 branch。
10. rollback 后用户看到“文件副作用未回滚”的明确说明。

## 10. 当前裁决

- `design/12` 中“rollback 记录真实用户轮次边界”保留，但必须升级为 `RollbackApplied` 的完整事务对象。
- `design/11` 的“取消使 activeRequest 失效”需要细化：未发请求可以安全失效；可能已发请求进入 DeliveryUnknown/CancelledUnknown。
- 旧 checkpoint 的 `rollbackEpoch` 只能用于快速筛选，不能单独决定存活。
- 这部分设计已具备实现级状态机雏形，但仍缺真实 provider 幂等能力实测和 UI 文案/交互确认。

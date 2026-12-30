# 15 — 工具批次屏障：真实历史、并发执行与采样准入

时间：2026-12-30 UTC
性质：源码取证 + 架构裁决；不修改仓库、不实现、不构建。

对象：Codex `session/turn.rs`、`stream_events_utils.rs`、`context_manager/normalize.rs`，Guncat 三协议构建器与当前工具执行路径。

## 1. 结论

**工具配对必须由真实历史的写入协议保证，不能由投影重排补救。**

采用“工具批次屏障”：

1. 一次模型响应里的所有 tool call 先作为不可变事实持久化；
2. 工具可以并发执行，但执行回执与模型历史分域；
3. 工具结果按 assistant 的 call 顺序进入真实历史；
4. 当前工具批次全部有确定结果后，才允许 `PrepareSampling` 物化 mailbox 并发起下一次常规采样；
5. 取消、超时、进程恢复都生成稳定结果，不能留下“有 call 无 result”；
6. 投影层只校验和降级处理遗留/损坏历史，不重排真实历史。

这条屏障是 v3 的必要修订，不是实现细节。

## 2. Codex 源码取证

### 2.1 调用先持久化，执行后置

`stream_events_utils.rs:360-420` 中，模型产出 tool call 后：

- `record_completed_response_item(...)` 先记录完整响应项；
- 然后才创建 `ToolCallRuntime::handle_tool_call(...)` future；
- `output.needs_follow_up = true`；
- 取消/邮箱抢占可以在 dispatch 前生成 aborted output。

这说明“模型已请求工具”是独立事实，工具是否执行是后续事实。

### 2.2 FuturesOrdered 保持调用顺序

`session/turn.rs:3392` 创建 `FuturesOrdered`；`3744-3745` 按模型输出顺序放入工具 future。

`FuturesOrdered` 让工具并发执行，但按加入顺序产出结果，而不是按完成先后产出。这样即使第二个工具先完成，历史仍按 call 顺序。

### 2.3 排空后才进入下一步

`session/turn.rs:4217-4232`：只要 `in_flight` 或 `completed_tools` 非空，就调用 `drain_in_flight(...)`；`3223-3240` 对每个结果执行 `record_step_items(...)`。

采样循环随后才判断 `has_pending_input` 和 `needs_follow_up`，决定是否继续下一次模型请求。

### 2.4 归一化只是安全兜底

`context_manager/normalize.rs:93-166` 会为缺失 output 的 call 合成稳定 ID 的 `aborted`，`208-236` 会移除孤儿 output。

这是恢复/分支遗留数据保护，不是正常历史允许任意交错的理由。正常写入路径已经通过上述屏障避免了拆对。

## 3. 为什么不能靠投影重排

若真实历史是：

```
A(tool_call C) -> U(user) -> T(tool_result)
```

投影层可以“看起来”修成 `C -> T -> U`，但会产生四个不可接受后果：

1. 投影结果不再等于真实提交顺序，审计和恢复需要额外解释；
2. 不同协议/不同压缩代次可能采用不同重排规则；
3. U 与 T 的真实先后在 summary/suffix/rollback 中反复漂移；
4. 模型可能把 U 当成工具执行前的条件，而实际上 U 是工具执行后才被接受。

正确方案是让正常路径永远不产生这种真实历史。

## 4. 工具批次模型

### 4.1 批次创建

一次常规模型响应可以包含 0..N 个 tool call。包含 call 时，响应事务创建：

```ts
ToolBatchCreated {
  batchId: string
  responseId: string
  runId: string
  executionId: string
  callIds: string[]          // 模型输出顺序，不可变
  assistantHistorySequence: u64
  state: 'open'
  createdAt: number
}
```

同一事务或紧随事务持久化所有 call envelope。顺序固定为：

```
assistant message/reasoning -> call[0] -> call[1] -> ... -> call[N-1]
```

### 4.2 执行意图

每个 call 在开始执行前写：

```ts
ToolExecutionIntent {
  batchId: string
  callId: string
  toolKind: string
  idempotency: 'read_only' | 'idempotent_write' | 'non_idempotent' | 'unknown_side_effect'
  inputHash: string
  startedAt: number
}
```

这个 intent 决定崩溃后能否安全重试：

| 工具类别 | 例子 | 崩溃后默认裁决 |
|---|---|---|
| read_only | read_file、search、list | 可重新执行，要求同一 inputHash |
| idempotent_write | 写同一目标同一内容的受控工具 | 校验目标状态后重试 |
| non_idempotent | 追加、发送消息、支付、外部提交 | 禁止自动重试，进入 ToolOutcomeUnknown |
| unknown_side_effect | 任意 shell、脚本、第三方工具 | 禁止自动重试，进入 ToolOutcomeUnknown |

### 4.3 完成事实

工具可以并发完成，完成回执按完成顺序持久化，但它们不是模型历史顺序：

```ts
ToolExecutionCompleted {
  batchId: string
  callId: string
  executionId: string
  hostOutcome: 'ok' | 'error' | 'timeout' | 'cancelled' | 'schema_error'
  resultRef: ContentRef
  resultHash: string
  completedAt: number
}
```

这样即使第 3 个工具最先完成，也不会把结果先塞进模型历史；同时回执已经 durable，崩溃后不必重复执行。

### 4.4 批次封口

当所有 call 都有确定结果，或取消/恢复流程为缺失 call 生成确定结果后，提交：

```ts
ToolBatchSealed {
  batchId: string
  callIds: string[]                 // 原顺序
  resultIds: string[]               // 与 callIds 一一对应
  resultHistorySequences: u64[]      // 按 callIds 顺序
  missingCallIds: string[]           // 必须为空，除非对应 aborted result
  sealedAt: number
}
```

真实历史中按 callIds 顺序追加 result envelopes。此后 `ToolBatch` 进入 `sealed`，`PrepareSampling` 的工具屏障才解除。

**结果内容只存一次**：`ToolExecutionCompleted` 与历史 envelope 引用同一 result blob/hash，不复制正文。

## 5. 采样准入规则

`PrepareSampling` 必须同时满足：

```ts
CanSample = runStillValid
  && noUnresolvedDeliveryUnknown
  && noOpenToolBatchForCurrentTurn
  && mailboxHasSelectedContiguousPrefix
  && noBlockingRecovery
  && noActiveDestructiveControl
```

其中：

- `noOpenToolBatchForCurrentTurn` 是硬条件；
- 用户插话只进入 mailbox，不解除工具屏障；
- `/compact` 可在工具执行期间准备候选，但 safeCut 不得跨越 open batch，安装也必须在当前协议安全边界；
- 控制命令（取消、回滚、切换模型）可以立即裁决，但裁决本身不等于发起常规采样。

## 6. 并发工具与顺序

### 6.1 执行顺序

- 可并发执行，按工具安全和资源策略限制并发数；
- 文件写、shell 等有副作用工具需要资源锁/串行策略，不能只看模型给出的并行声明；
- 执行顺序不等于历史顺序。

### 6.2 历史顺序

真实历史固定为“全部 call 先持久化，封口时再按 call 顺序追加 result”：

```
assistant -> call[0] -> call[1] -> ... -> call[N-1]
          -> result[0] -> result[1] -> ... -> result[N-1]
```

`C0 -> R0 -> C1 -> R1` 只能作为逻辑配对视图，不能作为真实历史物理顺序；否则会要求把 result 插入已经持久化的后续 call 之前，违反只追加。

无论 Completions/Responses/Anthropic，最终发射对象都组织成 assistant 的全部 calls 后跟全部 results，并满足对应协议配对规则。这个协议原子区间展开不是投影重排。

### 6.3 为什么不用完成顺序

完成顺序会受到网络、机器负载、超时影响；恢复后不可稳定重放，跨协议切换时也难以保持前缀稳定。call 顺序是模型输出事实，稳定且可审计。

## 7. 取消与中断

### 7.1 用户插话

默认不取消工具，只写 mailbox。UI 显示“已接受，将在本轮工具完成后发送”。

### 7.2 立即停止

控制命令 `CancelRun`：

1. 持久化取消命令；
2. 失效当前 run/execution；
3. 取消尚未开始的 call；
4. 对运行中的 call 发送取消信号；
5. 等待或裁决每个 call 的最终状态；
6. 为所有未完成 call 生成稳定 `aborted/cancelled` result；
7. 封口批次；
8. 旧 mailbox 条目标记 orphaned 或等待用户裁决；
9. 禁止旧 execution 的晚到结果进入新 run。

### 7.3 稳定 aborted result

```ts
abortedResultId = uuidv5(TOOL_RESULT_NAMESPACE, batchId + ":" + callId + ":aborted")
abortedContent = "aborted"  // 协议 payload 固定；附加原因放审计元数据
```

不能使用随机 ID，不能依赖 `Date.now()`；同一 batch/call 在恢复、重试、投影中必须得到同一 ID。

## 8. 崩溃恢复

| 断点 | 恢复裁决 |
|---|---|
| 响应/call 未提交 | 工具不得执行 |
| call 已提交、执行 intent 未提交 | 默认生成 aborted result，不自动执行 |
| intent 已提交、无完成回执，工具 read_only | 可按策略重跑；否则 aborted |
| intent 已提交、无完成回执，工具 non_idempotent/unknown | ToolOutcomeUnknown；禁止自动重跑，要求用户/宿主核对 |
| 完成回执已提交、历史 result 未封口 | 按 callIds 顺序补写历史 result，不重跑工具 |
| 批次已封口、下一次采样未发 | 真实历史完整；下一次采样继续 |
| 取消命令已提交、部分结果到达 | 取消剩余 call；按 call 顺序封口；晚到结果只作审计或幂等匹配 |
| 进程崩溃后旧 execution 回执到达 | resetVersion/execution fence 拒绝污染新 run |

### 8.1 ToolOutcomeUnknown

与模型 DeliveryUnknown 对称：

- 工具可能已经产生外部副作用；
- 系统不能假装它成功，也不能安全地自动重跑；
- UI 必须显示“工具执行结果未知”，提供查看 intent、人工核对、标记成功/失败、放弃；
- 标记行为必须产生新的宿主裁决事实，不改写原始 intent/回执。

## 9. 压缩与工具批次

safeCut 必须满足：

- 不跨越 open ToolBatch；
- 不把 call 放进 replacement 而 result 留在 suffix；
- 不把 result 放进 replacement 而 call 留在 suffix；
- 若批次已封口，可以整体压缩，摘要必须记录工具 outcome 和关键证据；
- 若工具结果被 spill，manifest 必须引用 result blob；
- accepted mailbox 不进入批次，压缩不吞插话。

## 10. 协议发射

### 10.1 Completions

assistant 带 `tool_calls[]`，随后每个 call 对应 `role:'tool'` 消息；`tool_call_id` 稳定。

### 10.2 Responses

reasoning item -> assistant output -> function_call[] -> function_call_output[]；call_id 稳定。

### 10.3 Anthropic

assistant content 为 thinking/text/tool_use[]；紧随 user content 中的 tool_result[]；合并相邻同角色时必须保持工具对顺序。

### 10.4 发射前校验

最终发射对象必须通过：

- 每个 call 恰好一个 result；
- 每个 result 恰好一个 call；
- result 顺序与 call 顺序一致；
- callId 集合完全相等；
- 不存在跨 batch 的交错；
- aborted result 的 ID 和内容稳定。

任何失败都应拒绝发射，而不是“尽量修一下再发”。

## 11. 不变量

1. `INV-T1`：tool call 在工具执行前持久化。
2. `INV-T2`：open batch 存在时，常规采样和 mailbox 物化被阻塞。
3. `INV-T3`：真实历史中同一 batch 先完整持久化 assistant + calls[]，封口后按 call 顺序追加 results[]，不被用户输入拆开；`C0,R0,C1,R1` 只是逻辑配对视图。
4. `INV-T4`：执行完成顺序与历史顺序解耦；回执不重复、结果只存一份。
5. `INV-T5`：每个 call 最终恰有一个 result；取消/恢复使用稳定 ID。
6. `INV-T6`：已提交完成回执的工具，恢复不重复执行。
7. `INV-T7`：non-idempotent/unknown 工具没有完成回执时不得自动重跑。
8. `INV-T8`：safeCut 不跨越 call/result 原子区间。
9. `INV-T9`：投影不重排真实历史；遗留交错只能降级或拒绝。
10. `INV-T10`：控制命令不被工具屏障阻塞，但常规采样被阻塞。

## 12. 必测反例

1. `C0,C1` 并发，C1 先完成；真实历史仍为 `assistant -> C0 -> C1 -> R0 -> R1`，完成顺序只影响事实回执。
2. 工具执行期间连续 20 条用户插话；mailbox 全保留，采样屏障不解，结果先封口。
3. 工具执行期间 `/compact`；候选不跨 open batch，插话不丢。
4. C1 完成后崩溃、C0 未完成；恢复不重跑 C1，C0 按安全类别裁决。
5. read_only 工具执行中崩溃；重跑使用同一 inputHash，且只产生一个历史 result。
6. shell 工具执行中崩溃；进入 ToolOutcomeUnknown，不自动重跑。
7. 取消时部分 call 已完成、部分未开始；结果完整、顺序稳定、ID 跨恢复一致。
8. 旧 execution 的工具结果晚到；不得写入新 run。
9. 遗留历史出现 `call -> user -> result`；投影拒绝或降级，不静默重排。
10. 三协议分别验证最终发射对象：无孤儿 call/result，Anthropic 合并不拆对。

## 13. 对 v3 的直接修订

- `design/12 §3.4` 增加“工具批次屏障是真实历史顺序的一部分”。
- `design/12 §3.3` 的“结果直接记录真实历史”改为“完成回执立即可持久化，历史 result 在批次封口时按 call 顺序写入”。
- `research/13` 中“工具结果按完成事实顺序进入历史”改为按 call 顺序；完成顺序只用于审计。
- 投影层“原子区间整理”降级为遗留/损坏数据兜底，不是正常路径。
- `PrepareSampling` 前置条件增加 `noOpenToolBatchForCurrentTurn`。

## 14. 当前成熟度判断

这部分已经达到可实现的状态机层级：批次创建、执行意图、完成回执、封口、采样准入、取消、恢复、协议校验和反例都已闭合。剩余必须实测的是各工具的幂等分类和移动端并发/耗电策略，而不是继续争论是否靠投影修复。

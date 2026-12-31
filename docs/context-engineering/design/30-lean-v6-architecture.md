# 设计 30 — Lean v6 架构：以 Codex 四层为骨架的移动端工作记忆内核

> **[SUPERSEDED BY design/31 — 2026-12-31]** 本文为 v6 方向稿；独立红队 `research/43-v6-adversarial-review.md` 发现 6 个 P0（投影顺序/后缀/fork/向量构造/CAS/恢复水位）与 13 个 P1。精确规范见 `design/31-lean-v6-precise-architecture.md`；本文保留作方向与反例来源。

时间：2026-12-31 UTC（Round 9）
状态：**新的主线候选**（待独立反例攻击与用户确认；不授权写代码/开工）。`design/22-29`（v5）自本文起降级为“被收敛的候选实现参考/反例资料”，其存储裁决中“每会话 RDB + 事务提交 + 单写者”可继续复用，其余规则体系由本文替代。
依据：`research/41-readiness-audit.md`、`research/42-codex-core-deep-read-and-v6-direction.md`、本机 Codex 源码（HEAD `260a94b`）、`research/30`（最新 main 对照）、`research/29`（RDB 证据）。

---

## 0. 一句话

**把运行上下文收敛为：不可变转录（Transcript）+ 精确替换检查点（ReplacementCheckpoint）+ 宿主有界保留事实（RetainedContext）+ 最小输入/副作用意图围栏；恢复直接安装检查点的精确替换向量，而不是在运行时让模型重写/校验一个巨型工作记忆对象。**

---

## 1. 与 v5 的核心差别（为什么推翻 v5 规则体系）

| v5（22-29） | v6 |
| --- | --- |
| 11 类 model-authored WorkingState atoms + 复杂 validator + host atom 退役 + 容量子配额 | **宿主所有、有界的 RetainedContext**（Codex 式）；模型只产生摘要文本与可选显式 working-note 工具写入；无巨型 JSON 校验器 |
| manifests 存 working_state 快照，恢复时重新渲染 handoff packet | **Checkpoint 存精确 `replacement_history`（item 引用向量）**、summary item、retained_context 快照；安装/恢复直接装配该向量 |
| branch_items 复制式分叉表、多轴 branch/epoch/manifest 继承 | 不可变转录 + **分支 = (parent, fork_cut_item)**；前缀共享、按 lineage 解析，无复制 |
| 庞大命令集（20+）与 mailbox/投递/工具/压缩多套子状态机 | 核心命令约 10 个；输入队列 acceptance_order + sampled_through；单个 outbound-intent 表与最小工具状态 |
| 固定比例预算（state 0.50/summary 0.12/...）与容量停机 | **provider usage / token_info 为主，compaction 后精确重算窗口 token**；本地估算仅发送前保守兜底；少量简单阈值 |
| 补丁式修订 27/28/29 | 本文一份自洽规格，不设“以最新修订为准” |

---

## 2. 分层所有权

```
App / Chat UI（只读视图 + 命令）
        │
        ▼
ContextKernel（独立模块；每会话单 actor）
  ├─ TranscriptStore：不可变 items + metadata（history_sequence, source, turn, retention）
  ├─ CheckpointManager：exact replacement_history + retained_context + summary；安装 CAS、latest-only 恢复
  ├─ InputQueue：accepted → materialized → sampled；acceptance_order；pending mail 顺序
  ├─ RetainedContextStore：host-owned bounded facts（用户约束/问答/已确认产物/笔记等）
  ├─ OutboundIntent：模型请求 armed/unknown 与工具执行意图（最小副作用围栏）
  ├─ BudgetLedger：usage/token 状态、重算、成本/压缩指标
  ├─ Recovery：latest checkpoint 选择、失败命令、工具/请求未知裁决
  └─ Audit：事件与检查点/尝试/metrics（只读投影）
        │  committer/事务（每会话 RDB，单写者 actor + txn ledger）
        ▼
Agent Orchestrator（原 AgentLoop/driver 收敛为唯一实现）
  ├─ 执行模型请求、工具、流式响应；结果作为命令回投
  └─ 协议适配器：Transcript 投影 → ProtocolDraft → FinalEmission
```

规则：
- UI/Orchestrator/适配器不拥有历史、checkpoint、预算、队列；只通过 Kernel 命令与只读视图操作。
- **唯一权威**：每会话 RDB（`ctx_<convId>.db`，静态证据见 research/29）；original transcript 行不可变；checkpoint/retained/attempt/tool intent 持久化在 RDB 事务中。对话展示由 Transcript 投影，不再以 JSON 会话存档作为第二权威（迁移期旧档只读导入）。
- 运行环境：单应用进程、主 Ability 单 Context、每会话 store 单 writer actor（`writer_epoch` fencing）；多 Ability/进程写必须禁用/经 IPC。

---

## 3. 数据模型（最小表集）

每会话 store（没有 branch_items 复制表，没有 WorkingState atom/manifest 网）：

1. `meta(key,value)`：schema_version, writer_epoch, next_history_seq, next_input_seq, active_branch_id, run_generation 等。
2. `threads(branch_id PK, parent_branch_id, fork_cut_item_id, fork_reason, created_at, closed_at)`：分支/线程不可变拓扑；active 分支由 `meta.active_branch_id`/conversation_state 指向。
3. `items(item_id PK, thread_id, history_sequence INTEGER, kind, role, payload_ref, meta_json, turn_id, source, created_at, immutable)`：
   - 不可变 canonical item：user message、assistant message/reasoning、function_call、function_call_output、compaction_summary、interrupted_turn_marker、host context item。
   - **history_sequence 按 thread-local append 单调分配**并唯一（UNIQUE(thread_id, history_sequence)）；不重排、不复用。
   - `meta_json`：protocol 绑定（reasoning/encrypted/extra）、工具调用身份、source item ids、retention 标记、tool call ordinal、causal refs。带外 metadata 永不可见模型（沿用 Codex `CodexHarnessMetadata` 思想）。
   - 大文本/完整工具输出：full payload 始终保留在 transcript（payload row/blob 外置，行内 256KiB 上限）；live 截断只发生在投影，不改 transcript（Codex 的 rollout/full payload 原则）。
4. `checkpoints(checkpoint_id PK, thread_id, seq, base_generation, covered_through_sequence, replacement_item_ids_json, summary_item_id, external_before_seq?, retained_snapshot_id, model, provider, protocol, window_id, before_estimated_tokens, after_estimated_tokens, usage_json, cost_micros, price_version, duration_ms, created_at)`：
   - **replacement_item_ids_json = 精确替换向量**（有序 item 引用；summary 是其中的一个 item）。恢复时直接按该向量装配模型可见历史，不重新生成/重新校验摘要。
   - `retained_snapshot_id` → `retained_snapshots`（或 retained 以 JSON 存于 checkpoint；见下）。
   - **latest-only 规则**：分支当前 checkpoint 指针为最新已安装 checkpoint；若最新 checkpoint 不完整（缺 replacement vector/窗口信息）→ 全量回放转录，**绝不回退旧 checkpoint**。
   - 安装事务 CAS：`UPDATE active_state SET current_checkpoint_id=?, generation=generation+1 WHERE thread_id=? AND generation=? AND current_checkpoint_id IS ? AND head_sequence>=covered_through_sequence`；0 行=stale 拒绝。
   - 旧 checkpoint 保留作审计；不直接删除（GC/擦除策略单独条款）。
5. `inputs(input_id PK, client_message_id UNIQUE, kind, payload_ref, state(accepted|materialized|sampled|cancelled), acceptance_order, materialized_item_id, history_sequence, created_at)`：
   - 输入接受即落库（accepted）；物化时在同一事务写 item + 更新 input（materialized + item_id + history_sequence）；**sampled_through 只在常规成功响应事务中推进**（见 §5），压缩/失败/取消/恢复不推进。
   - pending 输入的插入位置跟随 Codex 规则：摘要插在第一条 `history_sequence >= first_pending_mail` 的保留项之前；pending 与后续输入保持在 summary 之后；不丢、不重复。
   - `client_message_id` 幂等；输入正文只存一份 payload。
6. `retained_facts(fact_id PK, thread_id, family, text, source_item_id, source_event_id?, quote_start?, quote_len?, authority(host|model_note|user_quote), status(active|superseded|retired), acceptance_order, bytes, created_at, superseded_by?)` 与 `retained_snapshots`（或 checkpoint JSON 存 id 列表+内容）：
   - family 精简集合（v6）：`user_constraints`（verbatim 用户原话/系统宿主确认的约束）、`verified_answers`（宿主验证的用户 Q/A）、`verified_facts`（host 从工具回执/验证器/文件观察确认）、`working_notes`（模型通过显式笔记工具提交、仅作模型声明，带 source refs）、`assistant_commitments`（可选，Codex 式 bounded assistant message retention）、`artifact_hints`（宿主从工具回执导出的文件/产物事实）。
   - 有界：每 family 最多 8 条 / 64KiB、单条 ≤16KiB（沿用 Codex RetainedContext 工程常数，可版本化）；按 acceptance_order 驱逐，驱逐置 `incomplete=true`（存于 snapshot），**绝不静默假装完整**；用户约束与助手内容独立预算，助手/笔记驱逐不能挤掉用户约束。
   - `user_constraints` 与 `verified_*` 宿主建立；模型不能修改/删除这些 host facts（模型可通过显式工具提交 working_notes，host 校验来源 quote 存在后存储，authority=model_note；模型可 supersede 自己的旧 note）。"incomplete" 是事实：投影/摘要/UI 必须显示。
   - 约束超预算：按优先级保留最新/关键用户约束，驱逐标 incomplete；UI 提示；不静默声称完整。若产品要求绝不丢约束，则在 InputQueue/UI 层提示用户新建会话或提高上限（不做 v5 式多级容量子配额）。
7. `outbound_attempts(attempt_id PK, request_id, kind(turn|compaction), thread_id, run_id, state(prepared|armed|finished|failed_pre_send|failed_response|unknown|abandoned|cancelled_pre_send|cancelled_unknown), base_generation, covered_through_sequence, materialized_input_ids_json, provider, model, protocol, emission_wire_hash, emission_semantic_hash, prompt_estimate_tokens, arm_meta_json, response_item_id, usage_json, error_class, created_at, finished_at)`：
   - **最小副作用围栏**：`prepared` 落库（覆盖输入、投影 hash、模型/协议绑定）→ `armed` 提交后才允许发送 → 成功 `finished` 落 assistant item、usage、sampled_through；发送后无响应/崩溃 → `unknown`（或取消后 `cancelled_unknown`），**不自动重发**，需用户显式 `Resolve`；`failed_pre_send` 仅传输层明确未发出。
   - 这是 Guncat 对移动端外部副作用的最小增强（Codex 本身没有 DeliveryUnknown 表，依赖进程内状态与 provider 语义）；保留但只保留这一张表/一组状态。
   - 压缩请求复用同一表（kind=compaction）；compaction 的 unknown 不阻塞普通采样（仅审计债务）。
8. `tool_calls(batch_id, call_id PK..., thread_id, turn_id, ordinal, tool_name, args_payload_id, intent(read_only|idempotent_write|non_idempotent|unknown_side_effect), state(pending|executing|completed|aborted|unknown), result_payload_id, full_result_payload_id, result_status, resolved_by, created_txn, finished_at)`：
   - 最小工具围栏：assistant 响应事务写入全部 calls（ordinal=模型输出顺序）；`executing` 提交后才执行；完成回执只更新行；**所有 call terminal（completed/aborted）后，在同一事务按 ordinal 顺序追加 `function_call_output` items**（目录/取消原因文本；投影补缺失用确定性 `\"aborted\"` + deterministic id，区别于真实取消结果；与 Codex 一致）；
   - 崩溃：pending → aborted(not_started)，executing read_only → aborted(readonly_interrupted)，executing 其他 → unknown；unknown 阻塞常规采样直到用户 ResolveToolOutcome；读取模型投影只按 ordinal/已封口结果，不在投影重排正常历史。
   - 大工具输出：live 可见项截断（head/tail + 标记 + full 引用），full payload external 保留；不丢完整转录。
9. `usage_records` 或 attempts 内 usage/cost：每次模型调用（turn/compaction/重试/失败/unknown）记录 provider/model/protocol、真实 usage prompt/completion/cached/reasoning、成本（price_version）、duration、估算 prompt tokens、压缩前后 tokens；可由 outbound_attempts 承载；单独 `compaction_metrics` 可并入 checkpoint 行/审计事件。
10. `events(seq PK, txn_id, type, payload_json, created_at)` + `txn_ledger(commit_seq PK, txn_id UNIQUE, payload_hash, actor_epoch, result_json, created_at)`：提交/审计/幂等；txn_ledger 仅存小信封（≤4KiB），CommitUnknown 重开先恢复再按账本裁决，不重放外部 effects。
11. `payloads(payload_id PK, kind, storage(inline|external), text/blob/external_path, content_hash, size_bytes, preview, created_at)` + `payload_refs(payload_id, owner_table, owner_key, kind)`：行内目标 ≤256KiB；完整内容永久根，GC 仅清无引用孤儿；每会话独立 RDB 加密 key（HUKS/Asset，销毁密钥=整会话 crypto-erasure），真实擦除用删除会话 store 全部文件+墓碑；v1 不提供 availability 降级（缺外部文件→只读错误）。
12. `recovery_runs(id, actor_epoch, actions_json, pre_digest, post_digest, created_at, finished_at)`：启动/恢复审计（幂等）。

> 表数约 10 张，核心状态轴远少于 v5；无 WorkingState/manifests/compactions_jobs/子配额/容量停机等网。

---

## 4. 转录与分支（无复制）

- Transcript 是 per-thread 不可变 items 序列（`history_sequence` 连续单调）；**没有 branch_items 复制表**。
- 分支/线程：`threads(branch_id, parent_branch_id, fork_cut_item_id/seq, fork_reason)`。有效历史解析：沿 parent 链到 fork_cut 前缀（共享 item rows）+ 本 thread seq>fork_cut 的 items；fork 不复制/不改写旧 thread。
- 有效分支投影：`effectiveItems(thread)` = 祖先前缀 + 本 thread 后缀，按 history_sequence 排序；旧 thread 保留完整审计。rollback/edit/regenerate/branch = 创建新 thread（fork_cut 在合法 user-turn 边界），旧 thread 保留；无 rollback marker 需求（新模型直接选择新 thread/前缀），仅 legacy 导入回放可模拟 Codex `ThreadRolledBack`。
- 合法切点：按解析后的 user turn 边界（user message 项起始；不切断工具 call/output 对）；不完整 turn 在 fork 副本写 `interrupted_turn_marker` + turn cancelled 事实（Codex `InterruptedTurnHistoryMarker` 思路）。
- **无 branch_master/manifest 继承复杂性**：checkpoint 属于其安装的 thread；新 fork thread 的初始有效历史是精确前缀（无 checkpoint 或可继承 fork_cut 之前的 checkpoint 仅当其 replacement 向量完全落在前缀内——v1 简化：fork 新 thread 从完整前缀重新开始，旧的 checkpoint 只读审计；若前缀过大，首次采样本着窗口阈值触发新压缩）。
- 大型历史下前缀解析用 item sequence ranges 存 thread_segments(parent, start,end) 避免递归多表 join；v1 可由 effectiveItems 缓存/索引。

---

## 5. 输入队列、模型请求与投递

### 5.1 输入
- `AcceptInput(clientMessageId, kind, payload)`：client_message_id 幂等；落 payload + input accepted；`acceptance_order=meta.next_input_seq++`。
- 准备采样（PrepareSampling）：
  - 若存在阻塞（未裁决 turn unknown、open/unknown 工具、running compaction 或 armed attempt），拒绝/阻塞；
  - 若窗口 token 预估触发压缩（> auto-compact threshold）或 manual/force_compact：先创建 compaction attempt（若 running job 不存在），不物化输入（pending 仍留队列，后续压缩后物化），返回 SummaryRequest 规格（见 §6）；
  - 否则在**同一事务**把全部 pending accepted 输入物化为 user message items（按 acceptance_order），更新 inputs materialized+history_sequence；创建 turn outbound_attempt `prepared`，记录覆盖到当前有效 head sequence、model/profile、估算 tokens；返回 `RequestPlan`（projection + pending 无遗漏）。
  - 不允许“物化但不发送”：prepared 后必须进入 arm 或失败/取消；崩溃恢复将 prepared→failed_pre_send，输入仍在 transcript（下轮重新采样）。
- 每次 Prepare **必须物化全部 pending accepted 输入**（要么全物化，要么阻塞不发送）；不跳过、不丢约束（INV-I1）。
- pending mail 插入规则：若压缩在 pending 输入前发生，压缩 summary item 插入位置在 pending mail 之前（按 history_sequence 比较）；恢复/安装同规则（见 §6）。

### 5.2 armed、发送与响应
- `ArmAttempt`：校验 `prepared`、thread 仍 active、当前 checkpoint/有效 head 与 prepared 时一致、run 归属；写 `armed` + emission hashes + 实际估算/字节；提交成功后才发送网络请求（事务提交是副作用门，单写者 actor + 事务账本）。
- 成功响应（`CompleteAttempt`）：在一个事务里：写 assistant message/reasoning item + function calls（若有）到 transcript（新 history_sequence）；更新 attempt `finished` + usage/cost/duration；**推进 `sampled_through_sequence` 到 attempt.covered_through_sequence**（只到请求实际覆盖的连续前缀；常规成功响应才推进）；若有 tool calls，创建 tool_calls rows（pending）；若无 calls，run 结束。effects：StartToolCalls/SamplingAvailable/RunCompleted 只在首次 committed transition 派发。
- `FailAttempt`：pre_send（传输层明确未发出）→ failed_pre_send；服务端错误响应 → failed_response（context overflow 设 force_compact）；armed 后未知/崩溃 → unknown（阻塞新采样直到 ResolveDeliveryUnknown：abandon 或 retry_consent 新 attempt）；无自动重发；重复响应/迟到响应写审计不追加 history/不推进 sampled。
- 流式取消：CancelRun 将 prepared→cancelled_pre_send、armed→cancelled_unknown；正在执行的工具按 §5.4；迟到响应只审计；已写 transcript 的部分不删。
- 迟到/旧 execution 回调由 thread/run/attempt id + `writer_epoch`/actorEpoch 拒绝（或只写审计）。

### 5.3 sampled_through 与 token
- `sampled_through_sequence` 是 thread/effective-history 投影水位（脚本等价 Codex 带外 metadata）：只有常规成功响应覆盖的连续前缀可推进；压缩/恢复/失败/取消/tool output 不推进；pending 输入在 summary 后的顺序由 history_sequence 决定。
- **token 窗口**：优先使用 provider 返回 usage 更新 token_info（`last_token_usage`、`model_context_window` 等）；发送前估算仅作保守门；压缩安装后立即用 **replacement_history 的精确内容**估算/重算窗口 token（Codex `recompute_token_usage` 思想）；auto-compact 阈值可按模型配置（`auto_compact_token_limit` 比例 + 输出预留），少量明确配置，不做 v5 多子配额。

### 5.4 工具
- 工具调用在 assistant 响应同一事务写入 `tool_calls`（ordinal 顺序，intent）。
- `BeginToolExecution` 将 pending→executing（提交后才启动工具）；完成回执 `RecordToolResult` 更新行（幂等 resultHash 同→replayed，不同→冲突审计）；**全部 calls terminal 后同事务按 ordinal 追加 `function_call_output` items**（封口）；未裁决 unknown 时保持 open 阻塞采样，不伪装成功/失败。
- 取消/回滚/崩溃映射同 v5 最小表：pending→aborted(not_started)，executing read_only→aborted(readonly_interrupted)，其他 executing→unknown；完成保留；全 terminal 自动封口；aborted 结果文本带原因（`aborted:user_cancelled` 等），投影补缺失（如 legacy）才用确定性 `\"aborted\"` + deterministic id。
- 输出大小：live 投影截断（head/tail + 标记 + full 引用）；full payload 始终 external 保留；截断阈值由 options/模型窗口控制（简单 `min(8000, 0.15*window)` 等）并记录；不影响 transcript 完整。
- 历史顺序保持 `assistant(all calls)` → 封口后 results[] 按 ordinal；不在投影重排正常历史。

---

## 6. 压缩与检查点（无 WorkingState validator）

### 6.1 触发与摘要
- 触发：常规请求前窗口预估 > auto_compact threshold；provider 上下文超限响应（force_compact）；用户在运行中 `/compact`（设置 manual flag，在下一次安全准备点执行；不等待任务结束）；空闲手动 `/compact` 也可执行。
- 安全条件：无 open batch、无未裁决 unknown、无未完成 armed attempt（或压缩在 attempt 结束后）；当前 thread 有效。
- 摘要请求走同一 outbound_attempt 机制（kind=compaction：prepared→armed→finished/failed/unknown；serde 小状态）；压缩模型可配置（默认主模型；记录 model/provider/usage/cost/duration）。
- 摘要输出：**自由文本**（可带简单长度/截断策略，按 token 预算约束，不做结构化 JSON 校验）；prompt 可参考 Codex 摘要 prompt 的四项意图（用户目标/已做/保留/下一步），但不再要求模型输出 WorkingState atoms。
- 输入给摘要模型：由当前有效历史（或上次 checkpoint 后的 suffix）+ host RetainedContext 快照 + pending 输入摘要/指示构成；禁止摘要的摘要：新摘要基于上一次 checkpoint 之后的原始 items + RetainedContext；若上次 checkpoint 后 items 超摘要窗口 → 分块/分段顺序更新摘要文本（或多次压缩安装），不要求模型结构化。
- 摘要请求输入预算只做简单窗口检查（prompt estimate + maxOutput ≤ summaryWindow）；超限时缩小覆盖范围（选更早安全切点）或分段；无 v5 的复杂 maxAtoms/userQuoteCap/子配额。

### 6.2 构建 replacement_history（精确向量）
安装时由宿主确定性地构造（Codex `build_compaction_replacement_history` 思路）：
```
replacement = [ summary_item (新 transcript item，id 新分配；kind=compaction_summary) ]
            + pending_mail_items（保留的未采样 pending 输入；summary 插在第一条 pending 之后？见下）
            + 其他 host context items（按既定顺序）
```
**pending 插入规则（沿用 Codex compact_pending_input.rs）**：
- `first_pending_seq = 第一个 history_sequence > sampled_through 的 Agent/pending mail 输入`（或其他保留的 input item）；
- `insert_summary` 将 summary_item 放在第一条 `history_sequence >= first_pending_seq` 的保留项**之前**；无 pending 则 summary 位于替换历史开头/末尾按规则；pending 及其后调用者输入保持在 summary 之后，不重复、不丢。
- 替换向量 = summary item + 保留的 host retained user/notes items（如需投影内联）+ 被压缩前缀中 retained 的 item 引用（Codex retained_context 决定哪些 user/assistant message 保留；我们的 RetainedContext 记录的 u**ser_constraints/verified facts/notes** 渲染为 host context items 或保留原 item 引用）+ pending items +（若保留最近后缀 items，如工具批完成后未压缩的部分）。
- **检查点必须存**: `replacement_item_ids_json`、`covered_through_sequence`、`base_generation`、`sampled_through_sequence`（携带不推进）、`retained_snapshot`、`summary_item_id`、`model/provider/protocol/window` 元数据。安装后模型可见历史 = checkpoint replacement vector + 该 thread 后续新增 items（按 history_sequence）；**直接装配，不重新校验/渲染 WorkingState**。
- 普通 append 只增加 transcript item；不使 prefix candidate 失效（若候选后台生成可按 Codex generation/prefix 绑定；v6 第一版压缩在 actor 安全点同步执行，候选不并发更简单；若实现后台候选，必须绑定 base_generation/base_head/prefix 并在安装 CAS 校验）。

### 6.3 安装事务与失败路径
- 安装（单事务）：
  1. 校验 attempt armed/finished、thread active、base_generation==当前 generation、base_head≥covered_through_sequence、当前 checkpoint==base_checkpoint（CAS）；否则 stale/rejected（记录审计，不安装）。
  2. 写入 summary item（如尚未写）+ host context items 到 transcript；更新 inputs/retained snapshot（eviction/incomplete flags）。
  3. 插入 checkpoint 行（replacement vector 等 + metrics: before/after tokens、usage/cost/duration、model、covered range、retained/evicted items、incomplete 标志、reason）；更新 active checkpoint pointer/generation+CAS。
  4. 更新 attempt finished；审计 events。
- 失败（传输/校验/prompt 超窗/取消/过期）：旧 checkpoint/retained/transcript 完全不变；旧指针保留；失败记录（attempt/events/job metrics）；不静默回退旧摘要；压缩失败可重试/阻塞 UI 明示；无自动假降级。
- **latest-only 恢复**：启动/重开读取 active checkpoint（thread 当前指针）→校验完整性（replacement ids 存在、summary item 存在、base/窗口信息、retained snapshot）→若无效/缺失，回放整个有效 thread 转录（应用 fork 前缀/rollback markers），**不得退回旧 checkpoint**。
- 恢复重建：有效历史 = checkpoint replacement vector + 后续 transcript items（by history_sequence，排除被 fork/rollback 丢弃）；pending mail 顺序保持；sampled_through 恢复；token 重算（replacement 内容 + 后缀 + base instructions）。

---

## 7. RetainedContext（宿主有界工作记忆）

- 目的：在不信任模型重写 JSON 的前提下，保留跨压缩所需的“目标、约束、已验证事实、可靠引用、产物、下一步”等。
- **宿主所有**（模型只能通过显式工具提交 working_notes / supersede 自己之前的 note；不能修改/删除 host facts/user constraints）：
  1. `user_constraints`：用户消息中明确约束/目标的 verbatim 片段或完整用户消息（host 在输入接受时记录；可按标记/规则/显式 pin 选中；有界，驱逐置 incomplete）。
  2. `verified_answers`：宿主捕获的原始问题 + 用户回答（Codex RetainedContext 式；never inferred permission）。
  3. `verified_facts`：宿主从工具回执/验证器/文件观察确认的事实（如 test exit=0 + command/hash、文件修改路径+hash、artifact path），带 source item/event id 与结构化 predicate；支持 supersede 旧事实（新测试失败→旧 pass 标 stale）。
  4. `working_notes`：模型通过显式 `save_note` 工具提交的决策/发现/失败尝试/剩余步骤/下一步，带 `refs: [{itemId, quote}]`（host 校验 item 存在 + quote 精确子串，quote 长度≤480；不校验语义真值；authority=`model_note`，默认 unverified）。
  5. `artifact_hints`：宿主从工具回执（write/edit 等）导出的文件路径/变更摘要（若无结构化工具回执，模型可在 note 里记录，标注 model_note）。
  6. `assistant_commitments`（可选）：Codex 式保留的助手承诺/确认消息，独立预算。
- **有界与诚实**：每家族最多 8 条/64KiB、单条 ≤16KiB（常数版本化）；按 acceptance_order 驱逐最旧，置 `incomplete=true`；用户约束与 assistant/notes 独立预算；UI/摘要/恢复都必须显示 incomplete 状态；不静默声称完整。若用户约束超出上限：明确提示/不再声称完整；产品若要求绝不丢约束，则提高上限或新建会话（不做 v5 多级容量子配额）。
- **Working notes 工具（agent 主动记忆）**：这是 v6 对“决策/发现/失败尝试/下一步跨压缩不丢”的关键工程改进——不靠压缩模型每次重新生成结构化大 JSON，而由 agent 在关键点显式写入/更新小笔记；宿主校验引用并持久化；压缩时只按预算渲染这些 notes + host facts，不要求模型重写。模型也可通过普通工具调用 `update_plan` 等记录计划（若 Guncat 有/新增），视为 host facts 或 notes。
- **保留用户原话**：playback/retained 中用户原始消息以 item 引用或 verbatim 段落保留；约束消息按 `user_constraints` 处理，不截断到语义残缺仍标可执行；incomplete 明示。
- **证据与引用**：notes/facts 的 refs 指向不可变 transcript item（已有 host 校验 quote）；transcript items 永久保留（GC 不删历史；只有显式隐私擦除删整个会话）。无 availability 降级网；外部 payload 缺失 → 只读错误（PROJECTION_UNAVAILABLE）。

---

## 8. 预算、成本、缓存（简化）

- **真实 usage 优先**：provider 返回的 prompt/completion/cached/reasoning tokens 更新 token_info（按 provider/model/protocol 维度记录；缺失时标 unknown 不写 0）；`model_context_window` 来自模型配置/返回值。
- 发送前：只有一条保守硬门 `estimatedPromptTokens + maxOutputTokens + safetyTokens <= contextWindowTokens`；本地估算 `est_v1`（CJK/ASCII/符号简单函数 + safety 10%）只用于门控，不宣称精确。
- 压缩触发：预估 prompt tokens > auto_compact threshold（默认有效窗口 × autoCompactRatio，如 0.85/0.90）或 provider context 超限/手动。
- 压缩后：用 **replacement_history 精确内容**重算 context token（base instructions + items + tools schemas；Codex `recompute_token_usage` 思路）；记录 before/after 估算与实际 provider usage；无需 v5 的多级子配额/容量停机。
- 成本账：每次 attempt 记录 provider/model/protocol、usage、cost_micros、price_version、duration、kind（turn/compaction/retry/failure/unknown）；压缩 checkpoint 存模型/usage/cost/duration/覆盖范围/retained/evicted/incomplete/before/after tokens；审计可回答用户列出的全部问题。
- 缓存友好：系统提示词/工具 schema 稳定；transcript append-only；检查点替换只在压缩时发生；summary/retained 只随 checkpoint 安装变化；记录 prefix fingerprint 与 provider cached tokens 用于验证（不虚构节省）。
- 工具输出：live 截断有界（`min(8000, 0.15*window)` 等），完整 full payload 外置永久保留（transcript 不丢）；pending 输入计入预算。
- 成本实验在实现前用数据规划：反事实策略（no compaction / simple truncation / faithful summary / retained+summary v6 / v5-like）待未来合法验证阶段再做；当前只记设计指标，不宣称节省。

---

## 9. 恢复、事务、崩溃一致性

- 每会话 RDB（WAL+FULL 默认，单写者 actor，createTransaction IMMEDIATE）；`txn_ledger` 记每事务（txn_id, payload_hash, actor_epoch, result_json≤4KiB）与 `events`。
- 单写者 actor：FIFO 队列，纯同步 reducer + SQL ops + 事务 commit；只有 commit 成功才应用视图/回执/派发 effects；效果失败作为新命令回来；重放/幂等返回 effects=[]；每个 effect `effectId=txnId:idx`。
- CommitUnknown：冻结→丢弃句柄→重开→抢新 `writer_epoch`→RecoverStore→再查 txn_ledger 回答是否已提交；**不从 ledger 重放外部 effects**（INV-C6）；结果对象用 postDigest（受影响状态摘要）判定是否被恢复改写→相同返回原结果，不同→INVALIDATED/REQUIRES_NEW_RUN。
- RecoverStore（启动/句柄重开/后台恢复）：
  - outbound_attempts：prepared→failed_pre_send；armed→delivery_unknown/cancelled_unknown（kind=compaction 不阻塞普通采样）；不自动重发。
  - tool_calls：pending→aborted(not_started)，executing read_only→aborted(readonly_interrupted)，其他 executing→unknown；全 terminal 的 open batch 自动按 ordinal 追加 outputs（封口）；unknown 保留阻塞。
  - 任何 running compaction attempt：prepared→cancelled_pre_send/failed_pre_send，armed→unknown；不自动安装，旧 checkpoint 不动。
  - active_run 清空；writer_epoch 递增；恢复动作/前后 digest 写 recovery_runs+events；第二次无新故障不写动作（幂等）。
- 损坏/配额：allowRebuild=false；完整性/结构校验失败→只读+保留现场+显式备份恢复；不自动删库重建。WAL 接近 512MB/写错误→storage_pressure/只读，不静默裁证据。软配额/压缩存储策略后续（v6 明确：v1 不自动删 transcript/审计，超限显式提示/只读）。
- 隐私擦除：每会话独立加密 store + 每会话密钥（HUKS/Asset）；catalog 墓碑 deleting→关闭 actor→销毁密钥→删除 DB/WAL/SHM/备份/spill/派生副本→erased；崩溃续作；文案诚实（应用命名空间已知副本删除/密钥销毁，不宣称取证级）。scope=conversation。

---

## 10. 回滚、编辑、重生成、分支

- 所有破坏性动作创建一个新 thread `(parent=当前, fork_cut=合法 item seq, reason)`；旧 thread/items 保留只读；active branch 指针切换；run/attempt 全部作废（prepared→cancelled_pre_send、armed→cancelled_unknown；工具按 §5.4；新 thread 的未知 blocker 仍阻断新采样直到 Resolve）。
- 合法切点：按 user turn 边界（user message 项前）或完整工具批次之后/assistant final 之后；禁止悬空 calls；不完整 turn 新 thread 写 `interrupted_turn_marker`（与 Codex fork_interrupted turn 一致），不作为用户消息。
- 新 thread 第一版不继承旧 checkpoint（从完整前缀开始，首次压缩重建 retained/checkpoint）；旧 checkpoint 留作审计。这简化了 v5 的 cross-branch manifest/parent/WorkingState 继承不变量；代价是 fork 后可能多一次压缩，可由 `fork_copy_checkpoint_if_replacement_within_prefix` 作为后续优化（需独立测试）。
- 外部副作用不回滚（文件/命令/网络已发生）；UI 明确提示。
- 正常运行时保持 `assistant(calls)→calls→seal 后 outputs(ordinal)`；无投影重排修复正常历史。

---

## 11. 最小不变量（v6 第一批，后续由反例补齐）

- INV-T1 Transcript items 不可变；`(thread_id, history_sequence)` 唯一连续（给定有效路径）；无 item 删除（除整会话擦除）。
- INV-T2 Fork 仅创建新 thread 前缀共享；不复制/不改写旧 thread；合法 fork 切点不产生悬空 tool calls；每个 thread 的有效历史可唯一解析。
- INV-T3 Checkpoint 只由校验通过的安装事务写入；replacement vector item ids 全部存在、属于有效历史前缀/新增 summary/host items；covered_through_sequence ≤ base head；base_generation/current checkpoint CAS 失败→stale 不安装。
- INV-T4 模型可见历史 = active checkpoint replacement vector + 后续有效 transcript items（按 history_sequence）；不存在“运行时重新渲染隐藏状态”；检查点损坏/不完整 → 全量回放，不回退旧 checkpoint。
- INV-I1 每次 turn Prepare 要么物化全部 pending accepted 输入，要么阻塞不发送；input 最多 materialize 一次；pending 输入永远在 summary 之后、不因压缩消失。
- INV-I2 sampled_through 只由常规成功响应推进（连续前缀），压缩/失败/取消/恢复/tool output 不推进。
- INV-A1 只有 armed 的请求才能发送；armed 后无明确结果→unknown；未知不自动重发，仅 Resolve 后可新 attempt；旧 attempt/回调不追加历史。
- INV-A2 任何 replayed/幂等/审计返回 effects=[]；effects 只在首次 committed transition 派发；CommitUnknown 先恢复、不从 ledger 重放 effects。
- INV-TC1 工具 outputs 只在全部 calls terminal 后按 ordinal 追加；重复回执同 hash 幂等；unknown 不伪装成功/失败；执行 intent 提交后才执行。
- INV-RC1 Retained facts 宿主所有、按族有界、驱逐置 incomplete；user_constraints/verified_* 模型不可修改；notes 可追溯 source refs；无静默完整宣称。
- INV-B1 每次模型调用入账（usage/cost/model/duration）；压缩安装重算 replacement_history token；预算门发送前与 Arm 双重校验；无固定字符硬切摘要。
- INV-R1 启动/重开先 epoch+RecoverStore；恢复动作幂等、审计可解释；不安装未安装 checkpoint、不自动重发/执行。
- INV-G1 删除/擦除仅有审计授权；transcript 永久根；payload_refs 闭包；缺引用只读。

---

## 12. 相对 v5 删除了什么（防止复杂度回流）

- 删除 11 类 WorkingState model-atom 输出契约、citation/supportStatus 校验器、E_* 校验器族、atom 退役/容量子配额/compact_blocked/capacity_blocked 网；
- 删除 manifests/working_states 表与 handoff packet 重渲染；checkpoint 存精确 replacement vector；
- 删除 branch_items 复制表与 v5 的跨 branch manifest/WorkingState 继承规则；
- 删除多级预算子配额（stateAlloc/summaryAlloc/retainedAlloc/userQuoteCap/hostCap/modelCap/maxAtoms/quoteDisplayChars 等）作为架构核心；只保留 provider usage/token 重算 + 简单发送门/阈值 + RetainedContext 工程上限（8/64KB/16KB）；
- 删除大量战斗式命令/状态（仅保留 §3 各表描述的最小命令）；不保留 v5 的 22-29 补丁修订体系。
- 保留的 Guncat 增强：每会话 RDB 事务/epoch/txn_ledger/postDigest；最小 outbound-attempt unknown + 工具 unknown/批次封口；RetainedContext 扩展（host verified facts + 显式 working notes 工具）；每会话加密擦除；这些按最小形式实现并用反例证明，不能再膨胀。

---

## 13. 仍需证明/研究（先证明再谈开工）

1. v6 反例攻击：压缩安装与 pending 输入顺序、latest-only 恢复、fork rollback、工具 unknown、outbound unknown、postDigest、retained eviction/incomplete、token 重算、并发/取消/旧回调交错、崩溃断点。
2. Codex 源码继续深读补齐：turn 请求构造与工具批处理/取消、local/remote summary prompt 与 replacement_history 构建、retained_context 准入/渲染、revert/thread 生命周期、token usage/context_window/auto-compact 阈值、rollout pagination；把每条对照写成证据。
3. 可验证的验收（代码前设计）：状态机模型/故障注入/长程仿真/三协议 golden/成本反事实/真机探针；需要用户许可后才能创建任何验证模型代码（之前的 host-model 已被叫停，不再擅自开工）。
4. 只有 v6 通过独立红队 +（用户允许的）可执行验证后，才向用户申请开工生产实现。

当前自评：v6 是更简洁、贴近 Codex 真实核心、可解释的候选方向；仍未经过反例攻击和可执行验证，**不具备开工自信**。

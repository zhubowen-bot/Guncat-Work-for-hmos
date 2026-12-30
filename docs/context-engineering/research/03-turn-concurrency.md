# Codex turn/step 生命周期、压缩调度、并发与恢复机制调研

> 范围：只读分析 `C:\Users\a1519\Documents\GitHub\codex\codex-rs` 当前工作树（commit `260a94b360`）。
> 目标：为移动端 agent 设计 "Codex-grade" 的上下文子系统（抗中断、抗重启、可切换模型/协议）提供可照搬的工程事实。
> 引用格式：`crate 内相对路径:行号`。未特别说明时路径相对 `core/src/`。

---

## 0. 一句话心智模型

Codex 把一次用户请求拆成 **Turn（任务/回合）→ Step（每次采样请求）→ Sampling Attempt（含重试）**，并把"上下文压缩"设计成一个独立的、可投机（speculative）的后台任务：它先对 `ContextManager` 做一份带 `history_version` 代际（generation）的快照，在锁外跑模型摘要，最后在 **session state 锁内**用 `CompactionPrefix {generation, len, auth_owner}` 做 CAS 式校验，只有"历史没被改写、账号没切换、窗口前缀语义没变"时才原子替换；否则丢弃候选，按调用方意图回退前台压缩或直接跳过。

源码里的压缩触发阶段枚举在 `analytics/src/facts.rs:483`：`StandaloneTurn / PreTurn / MidTurn / PostTurn`。

---

## 1. Turn / Step 生命周期与压缩触发点

### 1.1 对象层次

| 概念 | 结构 | 文件 |
|---|---|---|
| Turn 上下文 | `TurnContext`（`sub_id`、`history_sequence_at_start`、`initial_settings`、`next_step_settings: ArcSwap`、`extension_data` 等） | `session/turn_context.rs:382` |
| Step 上下文 | `StepContext`（一次 sampling request 的不可变设置快照：`settings`、`turn_cancellation`、`preempt`、`sampled_through_sequence`、`tool_router`、`mcp` 等） | `session/step_context.rs:35` |
| 运行中任务 | `RunningTask`（持有 `pending_input: TurnInputQueue`、取消令牌、`turn_context`、`AbortOnDropHandle`） | `state/active_turn.rs:199` |
| 活动 turn 槽位 | `ActiveTurn.phase = Preparing / Running / Finishing` | `state/active_turn.rs:28` |
| 会话状态 | `SessionState`（`history: ContextManager`、`previous_turn_settings`、`async_compaction`、`history_reset` 等） | `state/session.rs:90` 附近 |
| 历史 | `ContextManager`，带 `history_version: u64`（压缩/回滚才递增） | `context_manager/history.rs:154`、`291` |

关键所有权设计：

- `TurnContext` 是 **一次执行** 的身份。恢复/复用同一个 `sub_id` 时使用新的 `extension_data`，`same_execution()` 用 `Arc::ptr_eq(extension_data)` 判断是否同一执行，因此"延迟回调不能操作复用同 ID 的新 turn"：`session/turn_context.rs:471`。
- `StepContext` 是 **一次 sampling attempt** 的不可变视图，注释明确"Request-scoped state that may change between model sampling requests"：`session/step_context.rs:34`。
- `TurnContext::next_step_settings: ArcSwap<ResolvedStepSettings>` 允许 turn 内设置更新，而下一次 `capture_step_context` 才原子地读出（`session/turn_context.rs:419`、`session/mod.rs:4970` 附近）。

### 1.2 Turn 主循环

入口 `run_turn`：`session/turn.rs:281`。主干：

1. 计算 `auto_compaction_enabled = sess.allows_auto_compaction()`；`auto_summarization_enabled = auto_compaction_enabled && !TokenBudget`（`session/turn.rs:307`）。
2. 预留 `pending_tokens`（只算本轮用户文本，避免附件/历史被摘要）：`session/turn.rs:314`。
3. **Pre-turn 压缩**：在用户输入记录前执行 `run_pre_sampling_compact`，包在 `preserve_initial_input_during(...)` 中；失败也要把 input 记进历史再报错（`session/turn.rs:333` 起的错误分支）。
4. 建立第一个 step：`capture_step_context_with_required_mcp_servers`（`session/turn.rs:426`），然后 `record_step_context` 发布初始上下文（世界状态/AGENTS.md 等）（`session/turn.rs:453`）。
5. 跑 session-start hooks、guardian admission、用户输入 hook + 持久化记录（`session/turn.rs:465-500`）。
6. 构建 skills/plugins 注入，`set_previous_turn_settings(...)` 记录本轮模型、`comp_hash` 等（`session/turn.rs:536`）。
7. **第一次后台压缩投机启动**（PreTurn phase）：`async_compaction::maybe_start(...)`（`session/turn.rs:558`）。
8. 进入采样循环 `loop { ... }`（`session/turn.rs:610` 附近）。每轮 step：
   - 取 pending input：`can_drain_pending_input && work_budget.can_receive_turn_input` 时 `take_for_sampling`（`session/turn.rs:614`、`session/input_queue.rs:580`）。
   - guardian mail 合并/admission，可能触发 `admit_guardian_input` 内部的 `run_auto_compact`（MidTurn）（`session/turn.rs:628`）。
   - 跑 UserPromptSubmit hook、记录输入、按需 capture 新 step、记录世界状态、`SamplingInput::capture`（`session/turn.rs:770` 附近）。
   - `run_sampling_request` 采样（`session/turn.rs:777`）。
   - 根据 `needs_follow_up / has_pending_input / resume_prompt` 计算 `should_roll_over`，决定：**MidTurn 同步压缩**（`session/turn.rs:929-970`），或 post-turn 收尾。
9. **Post-turn 压缩**：无后续工作时，若 `model_post_turn_compact_threshold_percent > 0` 且无待采样输入且未取消，则按 `turn_end_compaction_threshold_reached` 或 ready candidate 触发 PostTurn 压缩（`session/turn.rs:1058-1105`）。
10. 收尾：`TurnCompletionHooks`（Stop hook → after-agent hook → finish）保证同一 accepted response 的 hook 顺序，即使预算在之间耗尽（`session/turn.rs:1259`）。

### 1.3 压缩触发点全表

| 阶段 | 触发条件 | 代码 |
|---|---|---|
| PreTurn | 新用户输入前；先跑 previous-model inline compact；然后根据 `pending_tokens` 与 `token_status` 决定 `BeforeInput/Foreground/Skip` | `session/turn.rs:1760`（`run_pre_sampling_compact`） |
| PreTurn（模型切换） | `comp_hash` 变化，或切到更小上下文窗口模型（ModelDownshift） | `session/turn.rs:1828`（`maybe_run_previous_model_inline_compact`） |
| PreTurn（guardian） | `GuardianInput::Dedicated` finalize 遇到 `ContextWindowExceeded`，且 `auto_summarization_enabled` | `session/turn.rs:226`（`admit_guardian_input`） |
| MidTurn（guardian） | 同上，phase 为 MidTurn | `session/turn.rs:628` |
| MidTurn（常规） | 采样后 `needs_follow_up && (token_limit_reached || background candidate ready || new_context 请求)` | `session/turn.rs:929` |
| MidTurn（guardian 上下文超限恢复） | `ContextWindowExceeded` 且 `ExhaustedReviewBudget` 存在，且每 model step 只重试一次（`guardian_budget_compacted`） | `session/turn.rs:1130` |
| PostTurn | `model_post_turn_compact_threshold_percent > 0`，无 pending input，未取消 | `session/turn.rs:1058` |
| Manual | `/compact`：`compact()` 先 abort 当前任务，再起 `CompactTask` 独立 turn | `session/handlers.rs:372`、`tasks/compact.rs:23` |
| TokenBudget 模式 | 不摘要，直接 `run_inline_auto_compact_task` 重置窗口 | `session/turn.rs:1956` |

`run_auto_compact` 是统一分发器（`session/turn.rs:1922`）：

1. `inline_compaction_allowed` 检查预算（`session/rollout_budget.rs:80`）。
2. PreTurn + guardian 时 `should_compact_guardian_input` 才放行（`session/turn.rs:1936`）。
3. 构建 `world_state`（`new_window: true`）、`begin_compaction()` 计时、`codex.compaction` trace span。
4. TokenBudget → 本地重置；否则按 provider `RemoteCompactionSupport` 选 `V2`（远端）或 `Unsupported`（本地 `compact.rs`）。

---

## 2. 并发 / 所有权：锁、代际、取消、stale 拒绝、后台压缩

### 2.1 锁与原子性

核心原则是"**锁只保护注册和提交，准备和网络在锁外**".

1. `Session.state: tokio::Mutex<SessionState>`：历史、异步压缩状态、窗口、previous settings 都在里面。所有对历史的变更都经过它。
2. `Session.active_turn: tokio::Mutex<Option<ActiveTurn>>`：admission、pending input、finish/abort 都经它。
3. `Session.input_queue.publication: Semaphore(1)` + `lock_active_with(other)`：避免"持 active_turn 再等 state"造成的死锁/饥饿。实现是 `try_lock` 失败就先只拿 other 再循环（`session/input_queue.rs:224`）。
4. `thread_settings_persistence: Semaphore`：设置持久化与 compaction checkpoint 互斥；`replace_compacted_history` 先拿这个 permit，再拿 state 锁（`session/thread_settings.rs:240`、`session/mod.rs:5610` 附近）。
5. `initial_context_publication` permit：初始上下文只允许一个发布者，其他发布者看到 `reference_context_item` 后退出（`session/mod.rs:6405` 附近，`try_publish_initial_context`）。
6. `history_version` 是单调递增的 generation：**普通 append 不变，压缩/回滚才 +1**（`context_manager/history.rs:1028`、`1146`）。这是所有 stale 检查的基础。

### 2.2 后台压缩状态机

`AsyncCompactionState`（`session/async_compaction.rs:29`）：

```rust
last_attempt: Option<CompactionAttempt>   // (history_version, model_slug, compaction_hash, auth_owner)
result:       Option<oneshot::Receiver<Box<BackgroundCompactionCandidate>>>
tasks:        TaskTracker
shutdown_cancellation: CancellationToken
```

启动 `maybe_start`（`session/async_compaction.rs:61`）的前置条件：

- `enabled()`：Feature::AsyncCompaction + auto compaction + 非 root-only 子 agent + 非 TokenBudget + provider 支持 RemoteCompaction V2（`session/async_compaction.rs:46`）。
- PreTurn 必须已有 `turn_state`（让前台先建立后端 model pin）（`:72`）。
- work budget 未耗尽、`!token_limit_reached`、PostTurn 不能已经到 turn-end 阈值（`:76`）。
- `active_context_tokens * 100 >= context_window * async_compaction_threshold_percent`（`:82`）。
- 锁内检查：`turn_cancellation`/`shutting_down` 未取消、`last_attempt != 当前 attempt`、history 非空、model_client 的 auth_owner 与传入一致（`:101`）。
- 在 **state 锁内** `capture_background_input(...)` 构造快照、`tasks.token()` 注册、`last_attempt` 更新、`result` 放入 oneshot receiver；然后释放锁，准备在锁外做 normalize/attribution，最后 `tasks.spawn(...)`（`:109-160`）。

消费：

- `take_ready`（`:163`）：只取当前 ready 的候选，且要求 `candidate.prefix.generation == state.history.history_version()`；否则返回 None。注意它**不 await**，pending 的 receiver 放回 state。
- `wait_for_pending`（`:184`）：安装路径使用；校验 `last_attempt` 的 history_version/model/comp_hash/auth_owner 与当前一致才等结果。
- `shutdown`（`:218`）：置空 result、close task tracker、cancel `shutdown_cancellation`、等待任务（把已完成 usage 记账排空）。

### 2.3 Stale candidate 拒绝（核心）

`PrefixCompactionInstallation::assemble_replacement`（`session/compaction_replacement.rs:42`）在 **调用方持有 session state 锁** 的前提下做 CAS：

```rust
if state.history.history_version() != self.prefix.generation
    || state.history.annotated_items().len() < self.prefix.len
    || auth_owner != self.prefix.auth_owner {
    return None;
}
```

此外还校验 `window_prefix_ids` 对应的 world state section 与旧 baseline 语义一致；否则不能把新 prefix 和 live suffix 拼接（同文件 :61）。通过后：

- `suffix = &current[self.prefix.len..]` 原样保留；
- 丢弃 suffix 中的 Reasoning；
- 按 `async_compaction_framing()` 给 suffix 加前后 developer 指令；
- 合并 initial context（如果 suffix 含真实用户/agent 消息就 append，否则插到最后真实用户/summary 前）；
- 清理 `reset_world_state_sections`、`TopLevelToolsState::prune_withdrawals`；
- `state.advance_auto_compact_window()` 打开新窗口。

调用方 `Session::replace_compacted_history`（`session/mod.rs:5581`）在 state 锁内完成 replacement 组装、序列/ID 分配、goal edits 保留、checkpoint 采样、写入 `CompactedItem` 和 `WorldState` rollout records。

外层 `run_compaction`（`compact_remote_v2_installation.rs:20`）决定 fallback 语义：

- 先用 candidate 安装；成功后若仍 `token_limit_reached` 或 `BeforeInput` 的 pending 输入仍超限，则**再试一次前台压缩**（`started_item` 已被 candidate 消费，所以新 item；`:68`）。
- candidate 安装失败：`fallback == Skip` 直接 `Ok(false)`；否则跑前台。
- 前台失败时如果 `should_retry_with_current_model(...)` 为真（模型/协议切换导致旧模型不可用），则换 replacement step（当前模型）重试，并记录 `codex.compaction.model_fallback` 指标（`compact_remote_v2_installation.rs:155-215`、`compact_model_fallback.rs:10`）。
- candidate 的 model/comp_hash 与当前 step 不一致直接拒（`compact_remote_v2_installation.rs:109`）。

测试锚点：`compact_remote_v2_installation_tests.rs:58`（`prepared_prefix_rejection_respects_caller_intent`）验证 stale generation/account/window-prefix 被拒后，`Skip` 不发请求、不改历史/窗口，`Foreground` 走新请求并安装 `fresh-summary`，且 stale analytics 不泄漏。

### 2.4 取消与中断

- `StepContext` 有两个 token：`turn_cancellation`（turn 级）和 `preempt`（本次 sampling request 可被新用户输入抢占）（`session/step_context.rs:49-53`）。
- `watch_user_input`（`session/input_queue.rs:622`）：每个 sampling request 注册一个 `Weak<CancellationToken>` 到 `TurnInputQueue.preempt`；有 pending user input 则立即 cancel；drop handle 即停止监听。
- `enqueue_and_notify`（`session/input_queue.rs:478`）：只有 `TurnInput::UserInput` 才真正 `preempt.cancel()`；mailbox-only 不会打断采样。
- `preserve_initial_input_during`（`session/turn.rs:184`）：PreTurn/记录 step context 前可能阻塞（如 host roster 读取），先把 input park 到 `TurnContext.extension_data` 的 `PendingInitialInput`，并持有 active_turn 锁；挂起/取消后清理路径能取回输入；恢复后只有"赢家"记录输入。
- `run_turn` 里多处 `or_cancel(&cancellation_token)`：MCP 依赖解析、step capture。
- `maybe_start` 里后台压缩不因 turn 取消而中断已运行任务；`shutdown_cancellation` 只由 session shutdown 触发（`session/async_compaction.rs:61` 注释与 `:218`）。
- `CompactionPrefix.auth_owner`：账号切换后旧候选必失效（`session/mod.rs:544`）。

### 2.5 "stale execution" 防线

- `ActiveTurn::task_for/task_for_mut` 用 `turn_context.same_execution` 过滤（`state/active_turn.rs:152-159`）。
- `has_input_for_sampling` / `take_for_sampling` 都先拿 active_turn 锁，再 `task_for(_mut)`；找不到或不是同 execution → `CodexErr::TurnAborted`（`session/input_queue.rs:564`、`580`）。
- `turn_state_for` 同理（`session/input_queue.rs:553`）。
- `start_reserved_task` 用 `Arc::ptr_eq(turn_state, reservation)` 防止旧 reservation 注入到新任务（`tasks/mod.rs:254`）。
- `thread_settings::update` 在 active turn 锁下清理 `last_started_turn_id`，避免 settings 更新后旧 continuation 仍被接受（`session/thread_settings.rs:175`）。
- 测试：`turn_input_tests.rs:171`（stale execution 不能关同 ID 的新 turn）、`:204`（不能消费新 input）、`:237`（approval 归属）。

---

## 3. Pending user input：如何跨压缩保留

### 3.1 队列结构

`TurnInput`（`session/input_queue.rs:63`）：

- `UserInput { content, client_id, metadata }`（metadata 含 `acceptance_order`、`extension_data`、`response_item_uuid`、realtime handoff id 等）；
- `FunctionCallOutput`（带 `kind`、`is_steer`）；
- `ResponseItem`（注入项；序列化时拒绝带 metadata 的 annotated item，避免跨边界泄漏，`:118`）；
- `InterAgentCommunication`（agent mail）。

`InputQueueEntry` = `input + additional_context + is_initial_submission`（`:94`）。
`TurnInputQueue`（`:186`）属于 `RunningTask.pending_input`，并保存 `queued_steer`、`mail_deferred`、`preempt: Weak<CancellationToken>`。

### 3.2 采样时如何"拿走"

- `take_for_sampling`（`session/input_queue.rs:580`）：active_turn 锁内，`take_eligible`（`:502`）先看 `mail_deferred`（true 就返回空），再把 mailbox 里的 `drain_mailbox_input_items()` 与本 turn pending 合并。`multi_agent_v2.disable_native_tools` 时插入 `PendingInputInFlight` 标记，表示"这批已经归 sampler，handoff 不能再从队列捞回"。
- `has_input_for_sampling`（`:564`）：只有当前 worker 能规划 follow-up；它尊重 `mail_deferred`。
- `has_pending_user_input`（`:612`）：只看 `UserInput`。
- `clear_pending`（`:445`）：任务停止时清理 waiters；未读 agent 结果放回 mailbox 队首。
- 主循环的 `can_drain_pending_input` 初始为 `input.is_empty()`（保证初始输入先被采样），采样成功后置 true；MidTurn compaction 后按 continuation 是否被 preempt、是否有 steer 决定（`session/turn.rs:486`、`834`、`974`）。

### 3.3 跨压缩保留 pending mail 的关键机制

`compact_pending_input.rs`（全文件仅 43 行，非常关键）：

- `pending_mail_sequence(history)`：找 `sampled_through` 之后第一个 `AgentMessage` 的 `history_sequence`（`:12`）。含义：**压缩只能安全地替换已采样前缀，未投递的 agent mail 必须留在 summary 之后。**
- `is_retained_pending_mail(envelope, first)`：未采样、sequence >= first、且 token <= `MAX_RETAINED_AGENT_MESSAGE_TOKENS (10_000)` 的 AgentMessage 才保留（`:21`）。
- `insert_summary(retained, summary, pending_sequence)`：把 summary 插到第一个 pending mail **之前**，保持 "summary → pending mail → 后续输入" 的顺序（`:31`）。

本地压缩 `compact.rs:436-464`：从**最终 compactor input** 计算 pending sequence，清掉新历史里重复保留的 pending mail，按 sequence 排序，再插 summary。

Remote V2 `compact_remote_v2.rs:603-629`：`select_retained_items` 的谓词把 pending mail 纳入保留集；`active.retain(...)` 去重；`insert_summary` 定位。

Prefix 压缩 `compaction_replacement.rs:70-105`：不依赖 summary 定位，而是保留 `prefix.len` 之后的 **整个活 suffix**，再按需加 framing。因此后台压缩期间新进入的 mail/用户输入天然保留。它还用 `TopLevelToolsState::prune_withdrawals` 和 `reset_world_state_sections` 保证工具/世界状态在 suffix 语义下正确。

### 3.4 初始用户输入跨"pre-turn 可能阻塞"

`PendingInitialInput` 机制（见 2.4）保证即使 pre-turn compaction/roster 读取被中断，input 也能在 `TurnContext` 上被 cleanup 取回，且只由一个赢家记录。

---

## 4. 模型 / 协议切换与 prefix 兼容

### 4.1 `comp_hash` 是 compaction 兼容性协议

- `PreviousTurnSettings { model, cyber_access_program, comp_hash, realtime_active }` 在每轮记录（`session/turn.rs:536`），并随 `TurnContextItem` / `CompactionResumeMetadata` 持久化（`history/src/compaction_resume_metadata.rs:62`）。
- `comp_hash_changed(previous, current)`：**只有两边都 Some 且不等**才触发（缺 hash 不触发）（`session/turn.rs:1818`）。
- `maybe_run_previous_model_inline_compact`（`session/turn.rs:1828`）：
  - 用 `turn_context.with_model(previous_model, ...)` 重建 previous model 的 turn context，并**恢复 previous 的 `cyber_access_program`**（避免新 program + 旧模型的组合被服务端拒绝，`:1851`）；
  - comp_hash 变化 → `CompactionReason::CompHashChanged`；
  - 或模型切换且新窗口更小、active tokens 超新限制 → `CompactionReason::ModelDownshift`（`:1878`）；
  - 用 previous model 做 compaction step、当前 model 做 replacement step（`:1895-1912`）。
- `CompactionPrefix` 校验中 candidate 的 `model_info.slug/comp_hash` 必须与当前 step 一致（`compact_remote_v2_installation.rs:109`），`auth_owner` 必须一致（`compaction_replacement.rs:50`）。
- `compact_model_fallback.rs:10`（`should_retry_with_current_model`）：前一次 compaction 失败时，只有非终态、非中断、非策略拒绝、且前后 model/cyber program 不同、且当前 provider 是 OpenAI（codex backend/api key）才用当前模型重试。fallback 还 `set_last_known_step_context(replacement_step_context)`（installation :172），并测试 `interrupting_compaction_fallback_retains_last_known_step_context`（`session/tests.rs:12273`）。
- `reviewer_compaction_hash`（installation :339）：legacy guardian 模式下记录 reviewer 的 comp_hash，保证 previous-model compaction 与继续 turn 的 reviewer 兼容。

### 4.2 协议切换 / 增量工具

- `StepContext::incremental_tools_feature`（`session/step_context.rs:109`）：根据 `use_responses_lite`、Bedrock、Vertex 选择 `IncrementalTools / IncrementalToolsLegacy / None`；`incremental_tools_enabled` 决定新窗口是否把工具声明写进历史。
- Compaction prompt 的 `base_instructions` 在 `tools_in_history` 时置空（`compact_remote_v2_attempt.rs:98`、`capture_background_input` :371），避免重复。
- `CompactionPrefix` 的 `window_prefix_ids` 校验防止"旧 prefix 的短路径映射被新 prefix 改变含义"（`compaction_replacement.rs:60`）。
- `build_v2_compacted_history` 的 retained items 通过 `should_retain_client_item` / `retain_across_windows` metadata 决定窗口间保留什么（`compact_remote_v2.rs:660`）。
- `ThreadHistoryMode`（Legacy/Paginated）影响 replay 边界与 fork 清理（`agent/history.rs:49`）。

### 4.3 世界状态 / prefix 重建

- `replace_compacted_history` 安装后持久化：`CompactedItem`（含 `replacement_history`、`window_number/ids`、`compaction_response_id`、`latest_token_usage_record`、`resume_metadata`）、`WorldStateItem::full`、`TurnContextItem`、当前 `ThreadSettingsApplied` 事件（`session/mod.rs:5770` 附近）。
- `CompactionResumeMetadata` 明确记录"companion records 表达不了"的恢复信息：`next_item_ordinal`、`rejected_audio_file_ids`、`observation_clock_floor_ms`、`multi_agent_version`、`last_started_turn_id`、`turn_attribution`、`previous_turn_settings`（`history/src/compaction_resume_metadata.rs:20`）。

---

## 5. 持久化 / Rollout replay / 恢复

### 5.1 写入顺序

`Session::replace_compacted_history`（`session/mod.rs:5581`）：

1. 给替换历史里缺少 `history_sequence` 的新上下文项分配 prefix IDs，给缺 ID 的 item 分配 response item id（`:5675`）。
2. Complete 替换时保留"压缩输入快照之后被接受、且未出现在 replacement 中"的 goal edits（`:5680`）。
3. `state.history.checkpoint_sampling(&mut items)`：把 sampling checkpoint 写进 metadata（`:5710`）。
4. `state.replace_annotated_history(..., HistoryReplacement::Compaction { reviewer_compaction_hash })`；`history_version += 1`；`reasoning_effort_pin = UseFirstRequest`；设置 world_state_baseline（`:5715`）。
5. 组装 `CompactedItem` + `CompactionResumeMetadata`（`:5720`）。
6. 锁外：必要时 emit started，持久化 `[Compacted, WorldState, TurnContext, ThreadSettingsApplied]`，并 `queue_pending_session_start_source(Compact)`（`:5770-5790`）。

`persist_rollout_items`（`session/mod.rs:6162`）是统一落盘口；`record_step_context`/`try_publish_initial_context` 也通过 `publish_step_context` 写 companion records。

### 5.2 Replay 算法

`ContextManager::reconstruct_rollout`（`session/rollout_reconstruction.rs:226`）：

1. 先扫全部 rollout，收集 `rejected_audio_file_ids`（跨 compaction 保留，`:242`）。
2. 选最新可用 compaction checkpoint：`select_input_compaction`（`:66`）要求 `replacement_history.is_some()` 且 `window_number.is_some()`，且（有 `resume_metadata` 或 Paginated 模式）；只用最新 compaction，因为它可能改变历史/窗口（`:60-90`）。
3. 从 checkpoint 的 suffix 开始**反向扫描**回合分段（`ActiveReplaySegment`），处理：
   - `TurnStarted` 是段边界；`TurnComplete/TurnAborted` 只接受兼容 turn id；
   - `UserMessage` 标记 user turn；`TurnContext` 恢复 `PreviousTurnSettings` 和 reference context baseline；
   - `ThreadRolledBack` 用 `pending_rollback_turns` 反向跳过最新 N 个 user-turn 段（`:130`）；
   - compaction 将 `reference_context_item` 置 `Cleared`（除非同段已有更新 baseline），并选最新 surviving `history_checkpoint`（`:420`）。
4. 反向扫完后，选中最新 surviving 段的 previous settings/reference/window/attribution；resume_metadata 兜底（`:550`）。
5. 用 `history_checkpoint.replacement_history` 直接 `replace_annotated`（`:570`），再正向 replay suffix：`ResponseItem`、`InterAgentCommunication`、`RealtimeItem`（带 saved tail 去重）、`RetainedContext`、`ThreadRolledBack`（`drop_last_n_user_turns`）、旧式无 replacement 的 compaction 用 `build_compacted_history` 重建（`:590-680`）。
6. 世界状态按时间顺序 replay：compaction 清 baseline，full snapshot 替换，merge patch 应用（`:690`）。
7. 输出 `RolloutReconstruction`（含 history、previous settings、reference context、window ids、attribution、rejected audio、world state baseline）。

`apply_rollout_reconstruction`（`session/mod.rs:2200`）把这些装回 `SessionState`，并额外：

- 重建 `restored_turn_routing`（按 turn attribution 找同 turn 的 `TurnContextItem`）；
- 图片/音频 replay 准备、reviewer comp hash 解析；
- `state.replace_annotated_history(..., HistoryReplacement::Reset)`、`restored_through_sequence`；
- 恢复 previous settings、auto compact window、world_state_baseline（并 invalidate `command_sessions`）；
- BodyAfterPrefix 模式下重算 prefill tokens。

测试：`rollout_reconstruction_tests.rs`（1942 行，大量边界用例）、`compaction_replay_tests.rs:184`（live compaction vs replay 一致）、`:206`（replacement verbatim）、`session/tests.rs:6174`（resume metadata/companion records 持久化）。

### 5.3 重启后 continuation

- `CompactionResumeMetadata.last_started_turn_id` / `turn_attribution` 让冷启动后能识别"最后运行的 turn"并允许 continuation（见 `thread_settings::update` 对 `last_started_turn_id` 的清理逻辑，`session/thread_settings.rs:175`）。
- `PreviousTurnSettings` 是跨 resume 的模型/协议兼容依据；`record_initial_history_resumed_*` 系列测试验证哪些情况下 hydration、哪些不 hydration（`rollout_reconstruction_tests.rs:537-610`）。

---

## 6. 失败语义与测试

### 6.1 前置/后置条件汇总

**PreTurn 压缩**
- 前置：input 未记录；`preserve_initial_input_during` 保证 input 可恢复；`pending_tokens` 只算用户文本；`run_pre_sampling_compact` 先 previous-model compact。
- 后置：成功才继续正常记录；失败也先把 input 记录到 history，再决定 `TurnAborted`（中断类错误直接返回）、guardian budget 耗尽标记、ToolCollision 直接返回、其他错误发 `Error` 事件并 `Ok(None)`（`session/turn.rs:333-390`）。

**MidTurn 压缩**
- 前置：`should_roll_over`（token limit 或 candidate ready 或 `new_context` 请求）；candidate 只在 `needs_follow_up` 时被 `take_ready`。
- 后置：`Ok(true) && needs_follow_up` → `continue` 继续采样；`Ok(false/true)` → 落入正常 follow-up/结束逻辑；`Err` → 中断直接返回，否则发 lifecycle error 并 `Ok(None)`（`session/turn.rs:946-1020`）。
- 关键不变量：压缩失败不丢已完成的 assistant answer；PostTurn 压缩失败时，若已完成 answer 则保留 answer（`session/turn.rs:1090` 附近：interrupted + `SamplingInterrupt` 时 `return Ok(last_agent_message)`；usage limit 发 lifecycle error 但不抹掉 answer；其他 warn 保留 completed turn）。

**后台压缩**
- 启动失败/不满足条件：静默 return，不设 last_attempt 或保留原 attempt。
- 后台 request 失败：只 debug log，不发送 result；前台 `take_ready` 拿不到，`wait_for_pending` 的 receiver 关闭返回 None；有 fallback 时前台补做。
- 取消：turn 取消不取消已启动的后台请求；session shutdown 才 cancel + await（`async_compaction.rs:61` 注释、`:218`）。
- `last_attempt` 去重：相同 (history_version, model, comp_hash, auth_owner) 不重复启动（`:101`）。
- 测试：`async_compaction_tests.rs:21`（取消后不再 launch；已 launch 的仍完成；auto/manual 两种 trigger 都能消费 ready 结果）。

**安装**
- `replace_compacted_history` 返回 bool；false 表示 stale，调用方决定 fallback。
- `run_remote_compact_task_inner`：`Ok(false)` 且无中断 → 发 completed item 并返回 false；被 `SamplingInterrupt` 抢占 → 转 `TurnAborted`（`compact_remote_v2.rs:263-298`）。
- pre-compact hook Stopped → `TurnAborted`；post-compact hook Stopped → `TurnAborted`；usage limit 错误保留 answer；非 PostTurn 错误会发 `Error` 事件（PreTurn 除外，由 run_turn 在保住 prompt 后报）。

### 6.2 相关测试地图

| 主题 | 测试 | 位置 |
|---|---|---|
| 后台压缩取消/保留/重试 | `cancelled_turn_skips_launch_but_preserves_existing_work` | `session/async_compaction_tests.rs:21` |
| root-only 资格 | `root_only_controls_child_eligibility` | `session/async_compaction_tests.rs:229` |
| stale prefix 三类变化 × fallback | `prepared_prefix_rejection_respects_caller_intent` | `compact_remote_v2_installation_tests.rs:58` |
| 本地压缩重试保留 instructions/tool metadata | `local_compaction_retries_preserve_instructions_and_tool_metadata` | `compact_tests.rs:30` |
| replay 与 live compaction 一致 | `reconstruct_history_matches_live_compactions` / `...uses_replacement_history_verbatim` | `session/compaction_replay_tests.rs:184,206` |
| 模型切换 / comp_hash | `turn_context_with_model_updates_model_fields` | `session/tests.rs:4669` |
| 模型 downshift 走 incoming turn gate | `file_image_model_downshift_uses_the_incoming_turn_gate` | `session/turn_tests.rs:463` |
| previous-model fallback 保留 step | `remote_compaction_v2_retains_only_the_selected_step` / `interrupting_compaction_fallback_retains_last_known_step_context` | `session/tests.rs:12120,12273` |
| 持久化 resume metadata | `compaction_persists_resume_metadata_and_companion_records` | `session/tests.rs:6174` |
| stale execution 防线 | `stale_execution_cannot_close_a_reused_turn_id` / `...consume_replacement_input` / `stale_execution_approvals...` | `session/turn_input_tests.rs:171,204,237` |
| steer 只抢占 listening request | `a_steer_only_preempts_a_listening_request` | `session/turn_input_tests.rs:137` |
| mailbox 延迟/重开 | `steered_input_reopens_mailbox_delivery_for_current_turn` / `stale_defer_mailbox_delivery_does_not_override_steered_input` | `session/tests.rs:13040,13089` |
| resume/rollback/legacy compaction 边界 | `rollout_reconstruction_tests.rs` 全套 | `session/rollout_reconstruction_tests.rs` |

---

## 6A. Worker 收尾状态机、中断与"晚到输入"

### 6A.1 Worker 主循环

Session::run_task（tasks/worker.rs:30）在 task.run 结束后进入一个循环：

1. 若 Ok(Some(output))、未取消、may_continue_sampling（无 terminal_error 且预算未耗尽）、SamplingInterrupt 未请求、且 has_input_for_sampling == Ok(true)，则直接进入 RegularTask::sample 再跑一段，不经过 on_task_finished；
2. 否则先 flush rollout（保证 terminal event 前 transcript 已持久化；失败只发 Warning，注释说明会继续重试），再由 on_task_finished 决定是否关闭 turn；若它返回 Some(McpStartupRequirements)，说明有晚到 steer 赢了收尾竞态，worker 继续采样（tasks/worker.rs:76）。

on_task_finished（tasks/mod.rs:667）是"最后一个采样 step"与"turn 关闭"之间的竞态裁决点：

- 先把 task_result 分类：Ok(output)、Err(TurnAborted) → abort，其他错误记 task_error；
- can_continue = regular_output.is_some() && may_continue_sampling()；
- 在 active_turn 锁内：sampling_interrupted 读 active_turn.sampling_interrupt；若 can_continue && !sampling_interrupted && task.pending_input.has_follow_up()，直接返回 requirements 让 worker 继续采样（这是"晚到 steer 重开同一 turn"的关键，tasks/mod.rs:697）；
- 否则 active_turn.finish() 原子地把 phase 从 Running 切到 Finishing，取走 pending_input、outcome_handoff、slot_released；
- 取 turn_context.take_initial_input()（park 住的初始输入），把 pending_input 与 initial_input 一起跑 run_hooks_and_record_input_entries（保证中断时输入也落盘，tasks/mod.rs:734）；
- 若是 deferred mail，标记 mark_deferred_mail_for_wake；若 sampling_interrupted 或自动预算停止，写 interrupted turn marker 到历史并 flush 后再发 terminal event（tasks/mod.rs:754）。

### 6A.2 SamplingInterrupt：item 边界软中断

SamplingInterrupt（session/sampling_interrupt.rs:14）是"停工具但保留采样 item / 允许安装 summary"的软中断：

- 只有 register 时 active turn 与 turn 匹配且工具 token 未取消才登记；否则 TurnAborted（:26）。
- unregister 返回 true 表示有 stop pending：有请求则保留 sampling_interrupt 给 finalizer，无请求则清掉并返回 false；compact_remote_v2.rs:266 用它在压缩安装后决定是否把结果改成 TurnAborted。
- request（:77）在 active_turn 锁内：若存在采样中断槽，则取消 tools 和 mcp_elicitation_cancellation，必要时再中断 code-mode cells；否则退化为硬中断 interrupt_task。
- 启用条件：MultiAgentVersion::V3，或 v2 runtime + interrupt_at_item_boundary + 有 parent（session/sampling_interrupt.rs:26）。

### 6A.3 硬中断与 park 输入

- abort_all_tasks(reason) → abort_claimed → finish_abort（tasks/mod.rs:604、1083）。
- finish_abort 先 cancel task token、中断 code-mode cells，然后 tokio::join!(interrupt, publication)，避免 publication 占着 writer 导致任务无法排空工具结果；最后 settle_cancelled（tasks/mod.rs:1095）。
- settle_cancelled（tasks/mod.rs:1226）给 worker INTERRUPTION_GRACE = 100ms（tasks/mod.rs:87）优雅退出，超时 abort；然后 task.pending_input.record_parked_input(...)。
- record_parked_input（session/turn_recording.rs:48）：如果 turn_context.take_initial_input() 还有没记录的初始 prompt，就和 self.take() 的 pending 批次一起记录；中断原因 TurnAbortReason::Interrupted 用 Recording::Interrupted，其余用 Live(Standard)。这样中断不会丢 prompt。
- record_agent_mail（session/turn_recording.rs:79）：停止后把本地 ResponseItem 中的 AgentMessage 记为已投递，native 邮件则可退回 mailbox。

### 6A.4 与压缩的交互

- run_remote_compact_task_inner 在安装后调用 SamplingInterrupt::unregister（compact_remote_v2.rs:266）：若中途被软中断，把 Ok 转成 Err(TurnAborted)，从而走 on_task_finished 的中断收尾；这保证"压缩安装"与"中断"不会同时宣称完成。
- run_turn 的 PostTurn 压缩错误分支（session/turn.rs:1090）在 ends_turn_as_interrupted 且 SamplingInterrupt::is_requested_for 时返回 Ok(last_agent_message)：answer 已产出则照常交付，中断态阻止后续 follow-up。

## 6B. 关键状态机与前置/后置条件（精确版）

### 6B.1 Turn 相位

ActiveTurn.phase（state/active_turn.rs:28）：

- Preparing { turn_id, pending_input }：try_bind 只能绑定一次；start_reserved_task 用 Arc::ptr_eq(turn_state, reservation) 防旧 reservation 注入；install 转 Running（state/active_turn.rs:105,119）。
- Running(RunningTask)：唯一持有 pending input、取消 token、turn context、执行 permit；task_for/task_for_mut 按 same_execution 过滤。
- Finishing { admission, recorded }：finish() 保留 admission 到 terminal event；recorded token 让等历史的 writer 在最后批次记录后继续（state/active_turn.rs:133）。

### 6B.2 后台压缩状态

AsyncCompactionState（session/async_compaction.rs:29）：

- Idle：result=None, last_attempt=None/旧。
- Running：maybe_start 锁内写入 last_attempt、注册 tasks.token()、放 result=Some(rx)；锁外准备 input，spawn 后 drop launch token。
- Ready：take_ready try_recv 成功且 candidate.prefix.generation == history_version 才交出；否则结果丢弃。
- Stale/Failed：generation/model/comp_hash/auth 不符或请求失败 → 结果丢弃；前台用 fallback。
- Shutdown：shutdown 置空 result、close tracker、cancel、await；保证 usage 计费排空。

### 6B.3 安装（CAS）状态

PrefixCompactionInstallation::assemble_replacement（session/compaction_replacement.rs:42）前置：

1. 调用方持有 SessionState 锁；
2. history_version == prefix.generation；
3. annotated_items().len() >= prefix.len；
4. auth_owner == prefix.auth_owner；
5. window_prefix_ids 每个 section 的新 baseline 与旧 baseline 一致（或旧 baseline 不存在）。

后置：生成 CompactedHistoryReplacement，推进 auto-compact window，返回给 replace_compacted_history；任一前置失败返回 None 且不修改任何状态。

### 6B.4 压缩触发的前置/后置

| 触发 | 前置 | 成功后置 | 失败/跳过语义 |
|---|---|---|---|
| PreTurn 普通 | input 未记录；preserve_initial_input_during 已 park；pending_tokens 已算 | 继续记录 input、step context、hooks | 先记录 input 再报错；中断类直接返回；其他发 Error + Ok(None)（session/turn.rs:333） |
| PreTurn previous-model | 有 PreviousTurnSettings；comp_hash 变或 downshift 条件满足 | 旧模型 summary，新模型 replacement | 不满足直接 Ok(false)（session/turn.rs:1828） |
| MidTurn rollover | should_roll_over：token limit / candidate ready / new_context 请求 | Ok(true)&&needs_follow_up → continue | Ok(false) 继续正常路径；Err 发 lifecycle error 并结束（session/turn.rs:929） |
| PostTurn | 阈值开启、无 pending input、未取消 | 完成收尾 | interrupted+软中断→返回已生成 answer；usage limit 发 lifecycle error；其他 warn 保留 turn（session/turn.rs:1058） |
| Manual /compact | 校验 settings、abort 旧任务、StandaloneCompaction marker | CompactTask 独立 turn | 校验失败发 warning/error 且不中断当前 turn（session/handlers.rs:372） |

## 6C. 补充测试证据（中断/恢复/交错）

| 主题 | 测试 | 位置 |
|---|---|---|
| 软中断后重开 mailbox | steered_input_reopens_mailbox_delivery_for_current_turn | session/tests.rs:13040 |
| 过期 defer 不覆盖新 steer | stale_defer_mailbox_delivery_does_not_override_steered_input | session/tests.rs:13089 |
| 任务收尾时 leftover pending user input 的 lifecycle | task_finish_emits_turn_item_lifecycle_for_leftover_pending_user_input | session/tests.rs:12625 |
| 取消等待 startup prewarm 的 turn | interrupting_regular_turn_waiting_on_startup_prewarm_emits_turn_aborted | session/tests.rs:863 |
| extension interrupt 存活 | extension_interrupt_emits_thread_idle / extension_interrupt_survives_the_calling_runtime | session/tests.rs:12367,12398 |
| recovery 拒绝 active turn 的注入与 settings 应用 | recovery_rejects_active_turn_without_injecting_or_applying_settings | session/turn_input_tests.rs:472 |

## 6D. 对"重启后 pending input"的精确结论

- 已记录的输入通过 rollout ResponseItem / Compacted.replacement_history 恢复，不靠内存队列。
- 未记录的初始输入只保证"本进程内中断/挂起可恢复"：park 在 TurnContext.extension_data，由 take_initial_input 在 on_task_finished / record_parked_input 取回。进程真正被杀时，未持久化的输入无法恢复，这是当前实现的边界。
- 跨重启继续 turn 依赖 CompactionResumeMetadata.last_started_turn_id + turn_attribution + companion TurnContextItem，而不是依赖 active turn 状态；thread_settings::update 会在无活跃任务时清掉 last_started_turn_id，从而让 settings 变更后旧 continuation 失效（session/thread_settings.rs:175）。


## 7. 给移动端上下文子系统的可迁移设计清单

1. **三层状态**：Turn 级身份（execution id，可用 Arc ptr）/ Step 级不可变快照 / Attempt 级取消 token。stale 回调一律按 execution 身份过滤，不按 turn id 字符串。
2. **单一 history generation**：所有普通 append 保持 generation；只有压缩/回滚递增。所有投机任务都带 generation + length + account owner 三元 CAS。
3. **后台压缩状态**：`last_attempt` 去重 + `oneshot` 结果槽 + `TaskTracker` + 独立 `shutdown_cancellation`；取消 turn 不杀后台压缩，关进程才杀。
4. **压缩安装原子化**：在同一个 state 锁内做校验、suffix 拼接、ID 分配、窗口推进、checkpoint 组装；锁外只做 rollout IO。
5. **pending input 的双保险**：`PendingInitialInput`（启动阶段阻塞）+ `TurnInputQueue`（运行中 steer/mailbox）+ `pending_mail_sequence/insert_summary`（压缩时保持未投递 mail 在 summary 之后）+ `mail_deferred`（结束 turn 后邮件留到下一 turn）。
6. **模型/协议兼容**：持久化 `PreviousTurnSettings`（model + comp_hash + cyber_access_program）；comp_hash 变化用旧模型做摘要、新模型接管替换；candidate 校验 model/comp_hash/auth_owner；必要时 fallback 到当前模型并记录指标。
7. **恢复**：checkpoint 里放 `replacement_history` + `resume_metadata`（previous settings、last started turn、window ids、rejected inputs、observation clock floor）；replay 反向扫 turn 边界 + 正向套 suffix，且只信任最新完整 compaction。
8. **失败语义**：`CompactionFallback::{Skip, Foreground, BeforeInput}` 明确调用方意图；压缩失败不丢已完成 answer；前台 fallback 只试一次；stale candidate 不泄漏 analytics。

---

## 8. 我们重点读过的文件

- `core/src/session/turn.rs`（4135 行）：turn 主循环、所有压缩触发点。
- `core/src/session/turn_context.rs`（1677 行）：`TurnContext`、`PendingInitialInput`、`with_model`。
- `core/src/session/step_context.rs`（159 行）：`StepContext` 不可变采样视图。
- `core/src/session/input_queue.rs`（969 行）：pending input、mailbox、preempt、执行身份校验。
- `core/src/session/submission.rs`（77 行）：`SubmissionOp` 队列元数据。
- `core/src/session/async_compaction.rs`（225 行）：后台压缩投机状态机。
- `core/src/session/session.rs`（2384 行）：`Session` 结构/构造（实际方法多分布在 `session/mod.rs`）。
- `core/src/session/rollout_reconstruction.rs`（726 行）：rollout 反向分段 + 正向 replay。
- `core/src/session/thread_settings.rs`（277 行）：settings 持久化锁、continuation 失效。
- `core/src/compact_remote_v2_installation.rs`（351 行）：candidate 安装、fallback、模型 fallback。
- `core/src/compact_remote_v2_attempt.rs`（446 行）：前台/后台 attempt 构造、prefix 快照。
- `core/src/compact_model_fallback.rs`（75 行）：何时改用当前模型重试。
- `core/src/compact_pending_input.rs`（43 行）：pending mail 保留与 summary 定位。
- `core/src/agent/control.rs` / `core/src/agent/history.rs`：agent 输入路由、fork history 清理。
- 辅助：`core/src/session/mod.rs`（压缩安装/重建应用）、`core/src/session/compaction_replacement.rs`（prefix CAS）、`core/src/context_manager/history.rs`（history_version）、`core/src/compact_remote_v2.rs`（V2 流程）、`core/src/compact.rs`（本地压缩）、`core/src/tasks/*`（任务注册/中断）、`core/src/state/*`（ActiveTurn/SessionState）、`history/src/compaction_resume_metadata.rs`（resume metadata）。


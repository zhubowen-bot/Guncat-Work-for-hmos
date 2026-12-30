# 44 — Codex Turn / 工具批次 / Revert / 窗口与 RetainedContext 源码取证

时间：2026-12-31 UTC
取证根：`C:/Users/a1519/Documents/GitHub/codex/codex-rs`，`git rev-parse --short HEAD = 260a94b360`。
范围：只读源码；本文件是本轮唯一写入。未构建、未提交、未修改 Codex 或 Guncat 其他文件。
标注：
- **【源码】** 指本机 checkout 中可直接引用的实现、注释或常量，均给 `文件:行号`。
- **【推断】** 指由源码结构推出的工程判断，不代表 Codex 作者明示意图。
- 本机 HEAD 不等于最新 main；本文不做“最新 main 已核验”声明。

---

## 0. 结论速览（先看这 12 条）

1. **【源码】** 每步模型请求的 `input` 来自 `ContextManager` 的 history 快照（`sampled` 历史），先 `for_prompt_annotated`（normalize + 媒体投影 + 丢弃 metadata），再加 `top_level_instructions` 与 `tool_router.model_visible_specs()` 组成 `Prompt`；`base_instructions` 与 `tools` 不在 history 列表内，而是在发送时并入 Responses 请求（`core/src/session/turn.rs:2077-2111,2141-2333`；`core/src/client_common.rs:24-57`；`core/src/client.rs:1411-1479,1552-1560`）。
2. **【源码】** 世界状态（world state）的模型可见部分在每步作为普通 `ResponseItem` 上下文项先写入 history；状态快照另存为 `RolloutItem::WorldState`（full/patch），不进 `Prompt` 的独立字段（`core/src/session/mod.rs:6327-6366,6423-6488`；`core/src/context_manager/history.rs:727-783`）。
3. **【源码】** 工具调用在流事件 `OutputItemDone` 时**立即**写入 history/rollout，然后并发派发；工具结果不随完成事件逐个写，而是等响应流结束后按 `FuturesOrdered` 的入队顺序批量 `drain_in_flight` 写入（`core/src/stream_events_utils.rs:362-416`；`core/src/session/turn.rs:3392,3744-3746,4217-4235,3223-3247`）。`parallel_execution` 只是同一 step 内的读写并发门，**不负责顺序**（`core/src/tools/parallel.rs:53-61,347-359`；`core/src/tools/router.rs:292-296`）。
4. **【源码】** 真实取消/中断产生的 abort output 文本是 `"aborted before dispatch"`，或 `"aborted by user after {secs:.1}s"`（`exec_command` 特例为 `"Wall time: {secs:.1} seconds\naborted by user"`），并带真实 `call_id`、由宿主在记录时分配新 `fco`/`ctco` ID；投影补齐缺失 output 的 `"aborted"` 是 `normalize_history` 在**prompt 副本**上插入的确定性 UUIDv5 synthetic output，不写 rollout（`core/src/tools/context.rs:438-493`；`core/src/tools/parallel.rs:542-559`；`core/src/context_manager/normalize.rs:93-188`；`core/src/session/mod.rs:4415-4469`；`core/src/session/turn.rs:2195-2200,4249`）。
5. **【源码】** 工具输出截断是 **live history 记录时截断**：`record_item_with_metadata` 克隆后对 `processed` 做截断再 push；rollout 持久化使用的是未被改写的 `items` 原 envelope，因此完整 payload 在 rollout。截断预算来自模型配置 `ModelInfo.truncation_policy`（默认 `Bytes(10_000)`）× 1.2 序列化 allowance，并把 token 预算写入 `history_truncation_token_limit` 供 replay 复用；不是按 context window 比例现算（`core/src/context_manager/history.rs:806-833,902-951`；`core/src/session/mod.rs:4553-4567,4732-4745`；`core/src/session/mod.rs:4415-4444`；`protocol/src/openai_models.rs:384-404,1371`；`utils/output-truncation/src/lib.rs:48-52`）。
6. **【源码】** `retained_context` 的 main 用途是 **guardian/reviewer、worker root authorization/handoff 的宿主证据**，不是主模型 compaction 后的长期工作记忆，也不直接渲染进主模型请求；其模块注释明确说渲染是 consumer 的事（`history/src/retained_context.rs:1-4`；`core/src/guardian/prompt.rs:183-190,238-250`；`core/src/agent/control/user_authorization.rs:43-245`；`guardian-context/src/preparation/mod.rs:41-59`）。主模型 compaction 保留的是另一套：`build_compacted_history` + `retained_client_items`/`ActiveInputContext` + 最近用户消息 20k token 预算。
7. **【源码】** `RetainedContext` 只有 `accepted_file_audio`、`verified_answers`、`user_messages`、`assistant_messages`、`message_retention`、`sender_deliveries`；没有 `verified_facts/working_notes/artifact_hints/user_constraints` 等 v6 家族（`history/src/retained_context.rs:225-253`）。
8. **【源码】** `MAX_FAMILY_RECORDS=8 / MAX_RECORD_BYTES=16_384 / MAX_FAMILY_BYTES=65_536` 只是默认/Fixed 上限；启用 `MessageRetention`（Elastic）时 user/assistant 的条数上限变成 `usize::MAX`，单条字节上限来自配置，且 `sender_deliveries` 是 8 条 × `MAX_FAMILY_BYTES*8` 字节、没有 incomplete 标志（`history/src/retained_context.rs:32-34,380-404,435-443`）。
9. **【源码】** 本地 compaction 的实际 pending 顺序是：**保留下来的 seq < pending 首项的项（含 active context）→ summary → pending mail（seq ≥ first）→ 其后保留项**；无 pending 时 summary 追加在保留项末尾。即 `insert_summary` 把 summary 插在第一条 `history_sequence >= pending_sequence` 的保留项**之前**，**不是之后**；summary 也不是总在列表开头（`core/src/compact_pending_input.rs:31-49`；`core/src/compact.rs:428-465,768-888`；测试 `core/tests/suite/compact.rs:1094-1171`，`core/src/compact_remote_v2.rs:1101-1163`）。
10. **【源码】** 当前 HEAD 的 `thread/revert` 只支持 paginated thread：停止/排空旧 runtime，由 thread-store 新建一个不可变 rollout 文件（通过 `history_base` 引用保留前缀），然后对 SQLite `rollout_path` 做 CAS 切换，旧 rollout 保留，reload 后 thread id 不变；不是“新建 thread”，也不是回滚外部副作用（`app-server/src/request_processors/thread_processor.rs:2458-2668,2671-2810`；`thread-store/src/local/revert_thread.rs:15-155`）。
11. **【源码检索事实】** 在 HEAD 全仓 `.rs` 中未发现 `EventMsg::ThreadRolledBack` 的运行时生产点；它只出现在协议枚举、回放/迁移（`thread-store/src/local/rollout_migration`）、fork 边界处理和测试中（`core/src/session/rollout_reconstruction.rs:373-378,642-647`；`core/src/thread_rollout_truncation.rs:48-77,244-260`）。因此设计文档里的 rollback 不能笼统写成“Codex 运行时新 thread 或 marker”；当前运行时路径是 `thread/revert` 截断同一线程指针，marker 是 legacy 回放语义。
12. **【源码】** `sampled_through_sequence` 的推进条件是“常规请求**记录到模型输出**”，不是整个响应 `response.completed` 成功：任一 `OutputItemDone` 被 `record_completed_response_item` 写入时即带 `step_context.sampled_through_sequence = history.input_sequence()`；compaction 的 `checkpoint_sampling` 只携带该值、不推进（`core/src/session/turn.rs:2255-2265`；`core/src/stream_events_utils.rs:80-124`；`core/src/context_manager/sampling.rs:42-50`；`history/src/lib.rs:95-102`）。design/30 INV-I2 的“只在常规成功响应事务中推进”比 Codex 更严格，是有意的 Guncat 强化，而不是 Codex 现状。

---

## 1. Turn 请求构造与上下文装配

### 1.1 输入材料与职责边界

**【源码】** `Prompt` 的模型输入形状是：
- `input: Vec<ResponseItem>`：对话历史项（含上下文项、工具 call/output）；
- `tools: Arc<[ToolSpec]>`：本请求工具定义（空时表示工具已在 history 中）；
- `parallel_tool_calls: bool`；
- `base_instructions: BaseInstructions`；
- `output_schema`、`output_schema_strict`、`prompt_cache_ttl` 等；
- `saved_program` / `retry_route` 明确不进入模型上下文/trace replay。
见 `core/src/client_common.rs:24-57`。

**【源码】** 请求装配分三段：
1. `run_sampling_request` 从 session 状态锁内 `SamplingInput::capture` 复制 `ContextManager` 快照（`core/src/session/turn.rs:2113-2129,2188-2192`）。
2. 对快照 `for_prompt_annotated(modalities, image_store)`：执行 `normalize_history`（补齐缺失 call output、移除 orphan output、按模态剥离不支持媒体）、替换不可解析媒体文件、投影 file audio，最后丢掉 envelope metadata 转成 `Vec<ResponseItem>`（`core/src/context_manager/history.rs:953-985,1440-1459`；`core/src/session/turn.rs:2195-2200,2246-2249`）。
3. `build_prompt(prompt_input, step_context, top_level_instructions)` 与 `top_level_instructions`：
   - 非“incremental window”模式：`top_level_instructions = get_prompt_base_instructions()`，把 base instructions 与工具声明放顶层；
   - incremental tools 模式：`top_level_instructions = None`，instructions/tools 由 history 中的 `AdditionalTools`/上下文项携带，`Prompt.tools` 仅保留 WebSearch 等 hosted tools；
   - `parallel_tool_calls` 恒 `true`（实际发送时 Responses lite 会被强制 false）。
   见 `core/src/session/turn.rs:2077-2111`；`core/src/session/mod.rs:1941-1979,1950-1959`；`core/src/client.rs:1448-1469,1470-1479,1552-1560`。

**【源码】** 发送侧 `build_responses_request_base`：
- 先复制 `Prompt.input`，按模型能力过滤/去重 `ConfigurationUpdate`（只改请求副本，不改持久历史）；
- 工具：普通 Responses 走顶层 `tools`；Responses lite 把工具放进 `ResponseItem::AdditionalTools { role: "developer" }` 前缀；
- `base_instructions.text` 非空时转成 `BaseInstructionsFragment` 并 `prefix.push`，最后 `input.splice(0..0, prefix)` 插到所有输入之前；
- 非 OpenAI provider 会清除 metadata/encrypted content， OpenAI 保留 encrypted content。
见 `core/src/client.rs:1411-1560`。

**【源码】** `base_instructions` 的来源是 session state 的 `session_configuration.base_instructions`；`get_prompt_base_instructions` 可能仅在满足条件时从渲染副本去掉 update_plan 指令，不改变 persisted/fork 继承值（`core/src/session/mod.rs:1941-1979`）。

### 1.2 world state 与开发者/系统上下文的进入点

**【源码】** 每步开始前 `record_step_context`：
- 无 `reference_context_item` 时先 `try_publish_initial_context`：调用 `build_initial_context_with_world_state` 生成初始上下文与 snapshot，写 baseline，并 `publish_step_context`；
- 否则按当前 step 构建 world state，`history.render_step_world_state` 生成差异 fragments，替换 baseline，`publish_step_context`；
- `publish_step_context` 把 `context_items` 通过 `record_conversation_items` 追加进 history/rollout，再单独持久化 `RolloutItem::WorldState`（full 或 patch），最后持久化 `TurnContext` 与 settings 事件。
见 `core/src/session/mod.rs:6327-6366,6423-6488`；渲染细节 `core/src/context_manager/history.rs:727-783`。

**【源码】** 因此 **world state 的模型可见文本是 history 中普通的 `ResponseItem`**（developer/user contextual fragment 或独立 output），而 baseline snapshot 是带外状态；模型请求的 `Prompt.input` 已经是这些项在 history 中的位置。`world_state` 不会在每次请求时临时拼到 `Prompt` 字段里。`build_prompt` 只接收 `Prompt.input` + base instructions + tools。

### 1.3 响应流事件如何成为 ResponseItem

**【源码】** 流事件由 `ResponseEvent` 驱动；核心路径：
- `ResponseEvent::OutputItemDone(ResponseItem)` 在 `try_run_sampling_request` 中进入 `handle_output_item_done`（`core/src/session/turn.rs:3609-3746`）。
- 若 `tool_router.build_tool_call(&item)` 返回 `Ok(Some(call))`（`FunctionCall`/client `CustomToolCall`/client `ToolSearchCall`）：先把原 `ResponseItem`（call）`record_completed_response_item` 写入；再生成 `tool_future`，非取消时 `ToolCallRuntime::handle_tool_call`，取消时 `aborted_before_dispatch`；设置 `needs_follow_up=true`（`core/src/stream_events_utils.rs:362-416`；`core/src/tools/router.rs:302-392`）。
- 若是非工具 item（`Message`/`Reasoning`/`WebSearchCall`）：`handle_non_tool_response_item` → `parse_turn_item` + `finalize_turn_item`，发射 UI turn item；再 `record_completed_response_item_with_finalized_facts` 写入 history/rollout；`last_agent_message` 从 assistant message 文本提取（`core/src/stream_events_utils.rs:418-463,504-558`）。
- `build_tool_call` 返回 `Err(RespondToModel/FailedBeforeExecution/Blocked)`：记录 call 原项，再把即时错误作为 `FunctionCallOutput` 写 history（`id=None`，`call_id=""` 的 `ResponseInputItem` 转换路径），并设 `needs_follow_up=true`（`core/src/stream_events_utils.rs:464-494,603-614`）。
- 返回 `Fatal`：直接向上返回 `CodexErr::Fatal`，不写普通 output（`core/src/stream_events_utils.rs:495-498`）。
- `record_completed_response_item` 构造 `CodexHarnessMetadata { sampled_through_sequence: step_context.sampled_through_sequence, ... }`，assistant message 可加 `content_format`，然后 `record_annotated_conversation_items`（`core/src/stream_events_utils.rs:80-124`）。

**【推断】** 所以 assistant message / reasoning / function_call 都是“流事件完成时”成为 history item；function_call_output 是工具 future 完成后由 `drain_in_flight` 调用 `record_step_items` 成为 history item。二者不是同一个提交点。

### 1.4 取消、中断、Drain 与 aborted marker

**【源码】** 取消分层：
1. **流级 Interrupt/Drain**：`ResponseStream.interrupt: oneshot::Sender<ResponseInterrupt>`；`ResponseInterrupt::Drain` 是“优雅排空，不等 interrupt ack”，`Cancel { deadline }` 是“跳过未派发工作，到 cleanup deadline 退役 transport，未派发工作无 completion 事件”（`codex-api/src/common.rs:566-585`）。当 mailbox preemption / 流错误且是 responses-lite 时，turn 发送 `Drain`（`core/src/session/turn.rs:3513,3770-3779`）；最终若 `tool_cancellation` 已取消且未完成，发送 `Cancel`（`core/src/session/turn.rs:4197-4202`）。
2. **turn/task 级取消**：`Op::Interrupt` 在 handler 中调用 `interrupt_task(active)` → `claim_abort` → `finish_abort`；`finish_abort` 取消 `task.cancellation_token`、等待 `settle_cancelled`（`INTERRUPTION_GRACE` 超时后 abort task），并在 interrupted 时写中断 marker、flush rollout（`core/src/session/handlers.rs:845-847,163-165`；`core/src/tasks/mod.rs:585-602,1015-1035,1083-1154,1226-1253`）。
3. **SamplingInterrupt（子 agent/worker 专属）**：仅当 `MultiAgentVersion::V3` 或配置 `interrupt_at_item_boundary` 且为 v2 子线程时启用；不直接杀整个 task，而是 `interrupt.tools.cancel()`，使采样中途在 item 边界停止、保留已采样 item/可安装 summary；`SamplingInterrupt::request` 在 request 的 `SamplingInterrupt` 存在时软取消，否则回退 `interrupt_task` hard abort（`core/src/session/sampling_interrupt.rs:25-119`；`core/src/session/turn.rs:3333-3385,3475-3488,4194-4202`）。
4. **mailbox preemption / steer**：`should_preempt_sampling_for_mail` 触发后，`draining_for_mailbox=true`；已到 OutputItemDone 的 call 仍写 history，但 tool cancellation token 被取消，使其走 `aborted_before_dispatch`（`core/src/session/turn.rs:3699-3703,3753-3788`）。
5. **hard cancel 后工具处理**：若 tool task 看到 cancellation 且 handler 未自行发布 terminal outcome，会 abort 该 dispatch task 并生成 `ToolAbort::User(secs)`；若已取消但已有 `Ok(output)` 且无 terminal outcome，也会改为 `Aborted(User)` 并生成 stopped_response（`core/src/tools/parallel.rs:433-489`）。

**【源码】** “aborted output”有两种截然不同的生成面：
- **真实运行态**：`ToolCallRuntime::stopped_response` 生成 `AbortedToolOutput`：
  - BeforeDispatch：`"aborted before dispatch"`；
  - User：`"aborted by user after {secs:.1}s"`；`exec_command` 特例：`"Wall time: {secs:.1} seconds\naborted by user"`；
  - 转成 `FunctionCallOutput`/`CustomToolCallOutput`（`ToolSearch` 特例为空成果），`call_id` 保留；在记录进 history 时由 `prepare_history_media` → `assign_missing_response_item_id` 分配新 ID（`fco`/`ctco` 等前缀），不是 deterministic synthetic ID（`core/src/tools/parallel.rs:542-559`；`core/src/tools/context.rs:438-493`；`core/src/tools/registry.rs:326-349`；`core/src/session/mod.rs:4415-4469,709-718`）。
- **仅投影补齐**：`ensure_call_outputs_present` 对缺少 output 的 call 插入 `FunctionCallOutput { output: from_text("aborted") }`（custom 同理），ID 用 `synthetic_output_id`（稳定 UUIDv5 namespace + `fco:<source id>`）；它只在 `for_prompt_annotated` 的 history 快照副本 `/normalize_history` 上发生，不写回 live state，也不持久 rollout（`core/src/context_manager/normalize.rs:93-188,208-230`；`core/src/context_manager/history.rs:953-985,1440-1459`）。测试验证 synthetic output 不会重排/改变真实历史（`core/src/context_manager/history_tests.rs:3385`）。

**【源码】** 中断 marker 并非总会写：`InterruptedTurnHistoryMarker::from_config_and_version` 当 `agent_interrupt_message_enabled=false` 时是 `Disabled`；v2 runtime 用 `Developer`，否则 `ContextualUser`；文本来自 `TurnAborted::INTERRUPTED_GUIDANCE` 或 neutral developer 版本（`core/src/tasks/mod.rs:98-143`；`core/src/tasks/mod.rs:1055-1074`）。

---

## 2. 工具批次、执行与顺序

### 2.1 Runtime 与并发门

**【源码】** `ToolCallRuntime` 字段只有 session、step_context、turn diff tracker、`parallel_execution: Arc<RwLock<()>>`、可选 timing；一个 `run_sampling_request` 在循环外创建一次 runtime（`core/src/tools/parallel.rs:53-61,108-126`；`core/src/session/turn.rs:2159-2163`）。

**【源码】** `handle_tool_call_with_source`：
- 先检查/预留 invocation，记 `performed_tool_calls` 的直调元数据（`executed_tool_calls.record_tool_call`）；
- `supports_parallel = router.tool_supports_parallel(&call)`；默认是 registry 的 `supports_parallel_tool_calls(...).unwrap_or(false)`；
- 真正 dispatch 放到 `tokio::spawn` 的任务里；在任务中先等 readiness，再按 `supports_parallel` 取 `lock.read()`（并行）或 `lock.write()`（独占），再做 `router.dispatch_tool_call_with_state`（`core/src/tools/parallel.rs:190-429`；`core/src/tools/router.rs:292-296`）。
- `parallel_execution` 是 **scheduling 并发门**：多个并行工具共享 read lock；任一新派发的非并行工具需 write lock 等待它们完成。它不保证输出写入顺序。

**【源码】** Router 只是 plan/registry 分派器：`tool_supports_parallel` 查 registry；`build_tool_call` 把 FunctionCall/CustomToolCall/client ToolSearchCall 解析为 `ToolCall`（含 namespace 回退、native call 保留），其余返回 None（`core/src/tools/router.rs:292-392`）；`dispatch_tool_call_with_state` 转调 registry/handler（`core/src/tools/router.rs:419-470` 起）。

### 2.2 顺序保证到底在哪一层

**【源码】** 顺序保证在 `try_run_sampling_request` 里，不在 `parallel.rs`：
- 使用 `let mut in_flight = FuturesOrdered::new()`（`core/src/session/turn.rs:3392`）。
- `OutputItemDone` 中每个 tool future 以流到达顺序 `in_flight.push_back(tool)`（`core/src/session/turn.rs:3744-3746`）。
- `tokio::select!` 在 `stopping_tools`（即 SamplingInterrupt 取消）时才提前 `in_flight.next()` 收集结果；正常情况下响应流消费完后统一 `drain_in_flight(&mut outputs, ...)`（`core/src/session/turn.rs:3475-3488,4217-4235`）。
- 注意 future 对应的 dispatch `tokio::spawn` 在 `OutputItemDone` 就启动，所以工具可在响应流尚未结束时并行执行（`core/src/tools/parallel.rs:325-431`；测试 `shell_tools_start_before_response_completed_when_stream_delayed`，`core/tests/suite/tool_parallelism.rs:266`）。
- `drain_in_flight` 按 `FuturesOrdered` 产出顺序 `record_step_items(step_context, vec![envelope], ...)`（`core/src/session/turn.rs:3223-3247`）。`FuturesOrdered` 产出顺序 = `push_back` 顺序（调用顺序）；因此即使工具完成乱序，outputs 仍按 call 顺序写 history。
- 结果在同一个 `record_prepared_items` 调用中每次只写一个 envelope；没有“整批一个事务”。【推断】这是 Codex 的 append-only 语义，不是密封 batch 提交。

**【源码】** 集成测试 `tool_results_grouped` 明确断言请求中顺序为：
`function_call call-1, call-2, call-3`，随后 `function_call_output call-1, call-2, call-3`，即使 shell 完成时间不同（`core/tests/suite/tool_parallelism.rs:207-263`）。

### 2.3 tool call 记录与完成记录何时写 rollout

**【源码】** 时序如下（均为普通 append 到 rollout JSONL，非事务提交）：
| 时点 | 动作 | 证据 |
| --- | --- | --- |
| Stream `OutputItemDone(call)` | `handle_output_item_done` 先 `record_completed_response_item(&item)`，即把 call item 写入 live history 并 `persist_rollout_items` | `core/src/stream_events_utils.rs:362-382`；`core/src/session/mod.rs:4502-4518,4671-4745` |
| 同时 | dispatch task `tokio::spawn` 开始执行；可在流结束前完成 | `core/src/tools/parallel.rs:325-431` |
| 响应流结束后 | `drain_in_flight` 按 FuturesOrdered 顺序对每个 `ResponseItemEnvelope` 调 `record_step_items` | `core/src/session/turn.rs:3223-3247,4217-4235` |
| 每个 output 记录时 | `record_prepared_conversation_items` → `record_prepared_items` → live history push + `persist_rollout_items(&[RolloutItem::ResponseItem])` | `core/src/session/mod.rs:4520-4538,4544-4758` |
| 取消/中断 | 若 task 能完成 drain，aborted output 作为普通 output 记录；若被强制 teardown 或 rollout 缺失，live history 仅在下一次 prompt normalize 时补 `"aborted"` | `core/src/tasks/mod.rs:1226-1253`；`core/src/context_manager/normalize.rs:93-173` |

**【源码】** 没有单独的 `tool_calls` 表/“executing”持久状态；call 和 output 都是 `ResponseItem`。`executed_tool_calls` 记录的是附加到 item metadata 的直调/嵌套调用证据（`core/src/tools/executed_tool_calls.rs:1-76,657-820`；`core/src/session/mod.rs` 持久化 rollout items），不是独立执行状态机。

### 2.4 截断：live 截断 vs rollout 完整，阈值来源

**【源码】** 关键区分：
- `ContextManager::record_annotated_items` 注释原文：“Tool output truncation applies only to live history, preserving full rollout payloads.”（`core/src/context_manager/history.rs:806-833`）。
- 实现上 `record_item_with_metadata` 复制 `item` 到 `processed`，对 `processed.item` 的 `FunctionCallOutput`/`CustomToolCallOutput` 调 `truncate_function_output_payload`，再把 `processed` 推入 `self.items`；传入的 `envelope` 原始 `item` 不改写（`core/src/context_manager/history.rs:902-951`）。
- `record_prepared_items` 在调用 `history.record_annotated_items(&mut items, policy)` 之前，只给 tool output envelopes 写 metadata `history_truncation_token_limit`；随后持久化 rollout 用的是 `items.into_iter().map(RolloutItem::ResponseItem)`，即未改写的原 envelope（complete payload）（`core/src/session/mod.rs:4544-4567,4671-4677,4732-4745`）。
- 截断阈值来源：`policy = model_info.truncation_policy.into()`（`core/src/session/mod.rs:4553-4556`）；`ModelInfo` 默认 `TruncationPolicyConfig::bytes(10_000)`（`protocol/src/openai_models.rs:1371`），类型 `{mode,limit}`（`protocol/src/openai_models.rs:384-404`）。对 tool output，实际 live 截断用 `with_serialization_allowance(policy)`，即 `policy * 1.2`（`utils/output-truncation/src/lib.rs:48-52`；`core/src/context_manager/history.rs:916-925`），并保存 `with_serialization_allowance(policy).token_budget()` 到 metadata：`history_truncation_token_limit: Option<usize>` 在回放时复用（`core/src/session/mod.rs:4557-4567`；`core/src/context_manager/history.rs:920-925`；`history/src/lib.rs:174-181`）。
- `TruncationPolicy::Tokens(n)` 用 token-plan 截断；`Bytes(n)` 用 middle chars；token 模式会插 `"Warning: truncated output (original token count: ...)\nTotal output lines: ...\n\n"` 头（`utils/output-truncation/src/lib.rs:54-97`；`protocol/src/protocol.rs:3966-4014`）。
- 回放/恢复时 `replay_annotated_item` 再次走 `record_item_with_metadata`，按 metadata 中保存的 token 上限重截断 live history（`core/src/context_manager/history.rs:880-900`；`core/src/session/rollout_reconstruction.rs:219,613-615`）。

**【源码】** 工具自身还可能有 producer-side 限制（如 `fallback_token_limit_override`、audio budget），`AnyToolResult::into_response` 会把上限放进 metadata（`core/src/tools/registry.rs:326-349`）。这是与 history-level truncation 叠加的第二层，不是 window ratio。

**【推断】** 因此 design/30 写的 `min(8000, 0.15*window)` 不是 Codex 的实现；Codex 是“模型目录固定截断策略 + 20% 序列化 allowance + 保存 token budget 供 replay”。Guncat 若采用窗口比例公式，应标为移动端适配增强。

---

## 3. rollout、恢复、回退与 fork

### 3.1 检查点选择与结构

**【源码】** `CompactedItem` 持久字段：
`message`、`replacement_history: Option<Vec<ResponseItemEnvelope>>`、`guardian_history`、`retained_context`、`mcp_resource_origins`、`window_number`、`first_window_id`、`previous_window_id`、`window_id`、`compaction_response_id`、`latest_token_usage_record`、`resume_metadata`（`history/src/lib.rs:631-652`）。

**【源码】** `select_input_compaction(rollout_items, history_mode)`：
- 从后向前找**最新一条** `RolloutItem::Compacted`；
- 若最新缺少 `replacement_history`、`window_number`，或（非 `ThreadHistoryMode::Paginated` 时）缺少 `resume_metadata` → 返回 `None`，不得改用更旧 compaction；
- 否则返回该 checkpoint 与其 `suffix = rollout_items[index+1..]`。
见 `core/src/session/rollout_reconstruction.rs:62-93`。

**【源码】** 写检查点时 `replace_compacted_history` 在同一 state lock 内：
- 给 missing item IDs 赋值，保留 goal edits（complete replacement 时把新增/未覆盖 goal items 追加）；
- `state.history.checkpoint_sampling(&mut items)`：给缺 sequence 的 item 分配 sequence，并把第一项 metadata 的 `sampled_through_sequence` 设为当前 progress（**携带不推进**）；
- `replacement_history = items.clone()`；
- `replace_annotated_history(items, reference_context_item, HistoryReplacement::Compaction)` → `replace_compacted`（不清空 retained_context，不重置 `sampling`；`history_version += 1`；`world_state_baseline=None`）；
- 组装 `CompactedItem` 并持久化 rollout 顺序：`Compacted(Box<CompactedItem>)`, `WorldState(full baseline)`, `TurnContext(reference_context_item)`, `ThreadSettingsApplied`（`core/src/session/mod.rs:5620-5748,5767-5774`；`core/src/state/session.rs:231-259`；`core/src/context_manager/sampling.rs:42-50`；`core/src/context_manager/history.rs:1153-1195`）。

**【推断】** 与 design/30 的“CAS + 单事务 checkpoint/pointer”不同：Codex 是先改 live state、再 best-effort append rollout，多个 rollout record 不是一个真正的持久事务；Codex 依赖单 session writer 与顺序锁而不是 RDB CAS。

### 3.2 `reconstruct_rollout` 的两遍回放

**【源码】** 返回结构 `RolloutReconstruction` 包含：
`history`、`rejected_audio_file_ids`、`retained_context`、`guardian_history`、`last_started_turn_id`、`previous_turn_settings`、`reference_context_item`、`turn_attribution`、`world_state_baseline`、`window_number/first_window_id/previous_window_id/window_id`（`core/src/session/rollout_reconstruction.rs:12-29`）。

**【源码】** 第一遍（逆序）目的：重建 turn 段、rollback 数、world-state replay 顺序、最新 history checkpoint/window、settings 基线、reference context、turn attribution。
- 初始化：`has_legacy_compaction_without_window_number` 决定 initial_window 是否取 `SessionMeta.context_window`；`input_checkpoint = select_input_compaction(...)`；`replay_items` 仅扫描 checkpoint 之后的 suffix（或全部）；`history_checkpoint = input_checkpoint`；`window` 来自 checkpoint 的 window 字段（`core/src/session/rollout_reconstruction.rs:258-282`）。
- 逆序扫 suffix：
  - `TurnStarted`：关闭当前 `ActiveReplaySegment`，调用 `finalize_active_segment`；
  - `TurnComplete`/`TurnAborted`/`TurnContext`/`UserMessage`/`InterAgentCommunication`/`ResponseItem`：累积段内 turn_id、是否算 user turn（`is_instruction_turn_boundary`）、previous settings、reference context、attribution；
  - `Compacted`：放入当前段 `world_state_replay`，设置段的 window；若段尚未有 reference context 则置 `Cleared`；若段尚未有 history_checkpoint 且 `replacement_history.is_some()` 则记录该 checkpoint 为段内候选；
  - `ThreadRolledBack { num_turns }`：`pending_rollback_turns += num_turns`；在 `finalize_active_segment` 中，遇到含 user turn 的段且 `pending_rollback_turns>0` 时整段丢弃并减一（`core/src/session/rollout_reconstruction.rs:126-188,342-519`）。
- `finalize_active_segment`：若 survive，则提交段内 world_state 到 replay 列表；`history_checkpoint/window/previous_turn_settings/reference_context_item` 只在尚未设置时采用最新存活段；`has_context_baseline` 只认真实 user turn 或带 full WorldState 的段（`core/src/session/rollout_reconstruction.rs:145-188`）。
- 尾部处理：`TurnStarted` 边界后残留的 active segment 也要 finalize；`resume_metadata` 的 previous settings 只在没有存活基线时兜底；若没有任何 window 字段，`fallback_window_number = rollout 中 Compacted 总数`（`core/src/session/rollout_reconstruction.rs:522-561,703-724`）。

**【源码】** 第二遍（正向构建 history）：
- 若有 `history_checkpoint` 且其 `replacement_history` 存在：`history.replace_annotated(items.clone())`（清空 items/envelope retained 后安装），随后 `history.restore_review_context(checkpoint.retained_context, checkpoint.guardian_history, None)` 恢复 checkpoint 的 RetainedContext 与 guardian 检查点；**该 checkpoint 的 retained_context 是独立快照，不是重新渲染/校验**（`core/src/session/rollout_reconstruction.rs:563-576`；`core/src/context_manager/history.rs:1130-1150`；`core/src/history` 相关见 `core/src/session/mod.rs:2283-2315`）。
- `rollout_suffix` 从 checkpoint 之后开始，逐项处理：
  - `RealtimeItem`：会话结束/hangup carryover input 若不在已重建 history 中，`replay_annotated_item`；
  - `RetainedContext(event)`：`history.record_retained_context(event)`（checkpoint 快照之后的新事件）；
  - `ResponseItem(envelope)`：`history.replay_annotated_item(envelope, truncation_policy)`（保留原 ID/sequence/metadata，live 副本按策略截断）；
  - `InterAgentCommunication`：转 model input 后 `record_items`；
  - `Compacted`：若 `replacement_history.is_none()`（legacy）则用 `build_compacted_history(&history, &compacted.message)` 重建并复制 retained context；若 `Some` 则忽略（已由 checkpoint 或 rollback 段处理）；
  - `EventMsg::ThreadRolledBack`：`history.drop_last_n_user_turns(num_turns)`（`core/src/session/rollout_reconstruction.rs:577-656`）。
- 最后 `world_state_replay` 按时间正向回放：`Compacted` → `world_state_baseline=None`；`WorldState { full: true }` → 替换 baseline；其余 patch → 有 baseline 时 `apply_merge_patch`，无 baseline 则 warn 忽略（`core/src/session/rollout_reconstruction.rs:670-701`）。
- 返回 `history.into_annotated_items()`、retained context、guardian checkpoint、window 等（`core/src/session/rollout_reconstruction.rs:709-724`）。

**【源码】** 启动时 `apply_rollout_reconstruction`：
- 得到 reconstruction 后做媒体准备、file audio resolve、reviewer hash、安装 state：`replace_annotated_history(Reset)` 安装重建历史，`restored_through_sequence = input_sequence()`，恢复 retained/rejected audio/review context/last turn/turn attribution、world_state baseline（使 `command_sessions` section 失效）、window 元数据、previous settings；
- 当 scope 为 `BodyAfterPrefix` 时用 `estimate_token_count_with_base_instructions` 重算 prefix tokens 并设 estimated prefill；
- 见 `core/src/session/mod.rs:2208-2342`。

### 3.3 `ThreadRolledBack` 回放语义

**【源码】** `drop_last_n_user_turns(num_turns)`：
- 找出 history 中的 instruction turn 边界（`user_message_positions`：普通 user message 与结构化 assistant inter-agent instruction；summary/contextual 等按实现排除）；
- `num_turns==0` no-op；没有 user turn 则 no-op；`num_turns` 超过 user turn 数则从第一个 instruction turn 前切掉，保留其前的前缀；
- 切点按 `RetainedInputSource::acceptance_order` 修正：若切点有 local acceptance order，则把 `>= boundary` 的 assistant message/function call 也排除，避免“同一 turn 内 steer 之后的 assistant 输出提前记录”残留；
- 删除后调用 `retained_context.rollback(turn_ids, first_removed_message_id, source)`：有 acceptance boundary（或能从 first_removed_message_id 找到 user message key）时按 `RetainedContextOrder` 保留 `< boundary` 的 sender_deliveries/verified_answers/user/assistant；否则按 turn_ids 删除并置 incomplete（`core/src/context_manager/history.rs:1198-1321`；`history/src/retained_context.rs:804-854`）。
- 仅当 rollout 中同时有 `ThreadRolledBack` 时，`reconstruct` 正向后半段会调用它；fork 前缀计算也用 `ThreadRolledBack` 修正 user positions（`core/src/session/rollout_reconstruction.rs:642-647`；`core/src/thread_rollout_truncation.rs:40-77`）。

### 3.4 fork 的 user-turn 边界与 interrupted marker

**【源码】** 存在两条 fork 路径：

**(a) legacy / 非 paginated（core `fork_history_from_snapshot`）**
- `ForkSnapshot::TruncateBeforeNthUserMessage(n)`：`fork_prefix_len(source, n)` 取 `user_message_positions_in_rollout`（逐项解析 `ResponseItem::Message` 并经 `event_mapping::parse_turn_item` 判为 `TurnItem::UserMessage`；同时应用 `ThreadRolledBack` 截断位置）中的第 n 个位置；若越界则取 `unfinished_turn(source).start_index`；都没有则取整个 rollout 长度；结果 0 → `InitialHistory::New`，否则截断为 `Forked`（`core/src/thread_manager.rs:3660-3689`；`core/src/thread_rollout_truncation.rs:40-86`）。
- `ForkSnapshot::Interrupted`：若 history 非空，找 `unfinished_turn`；存在时 `turn.close(&mut items, marker)`：先写可选 marker（`interrupted_turn_history_marker(marker, None)`），再写 `EventMsg::TurnAborted { reason: Interrupted }`；`unfinished_turn` 通过 `ThreadHistoryBuilder` 的 active turn 判断，legacy fallback 用最后一个 user message 位置且之后没有 `TurnComplete/TurnAborted`（`core/src/thread_rollout_truncation.rs:88-153`；`core/src/thread_manager.rs:3677-3687`）。
- 因此 fork 副本的 interrupted marker 取决于配置：`Disabled` 时只有 `TurnAborted`，不写 marker（`core/src/tasks/mod.rs:98-143`）。

**(b) paginated（app-server `thread/fork` → thread-store `prepare_fork`）**
- `ThreadForkParams` 的 `last_turn_id` → `ForkBoundary::ThroughTurn(turn_id)`；`before_turn_id` → `ForkBoundary::BeforeTurn(turn_id)`；都无 → `Latest`（`app-server/src/request_processors/thread_processor.rs:5834-5865`）。
- `history_base_at_boundary` 用 thread-store 物化的 turn 投影：`ThroughTurn` 要求 turn 非 `inProgress`，取该 turn `rollout_end_ordinal + 1` 和 end byte offset；`BeforeTurn` 取该 turn 起始 ordinal/byte offset；`Latest` 取 latest position；然后 `history_base` 记录实际前缀（`thread-store/src/local/paginated_fork.rs:119-207`；`thread-store/src/types.rs:230-237`）。
- 即使走 prepared fork，`fork_prepared_thread` 仍以 `ForkSnapshot::Interrupted` 进入 `fork_thread_with_initial_history`，所以 unfinished turn 仍可能被 `close` 写 marker + TurnAborted（`core/src/thread_manager.rs:2134-2163`；`app-server/src/request_processors/thread_processor.rs:6104-6124`）。
- 非 paginated app-server fork 在 `last_turn_id/before_turn_id` 时用 `truncate_rollout_after_turn_id` / `truncate_rollout_before_turn_id` 按 `TurnStarted` 定位截断，再走 `ForkSnapshot::Interrupted`（`app-server/src/request_processors/thread_processor.rs:6021-6037,6112-6124`；`core/src/thread_rollout_truncation.rs:155-264`）。

**【推断】** design/30 把 fork 统一写成“按解析后的 user turn 边界”只对 legacy core 路径成立；paginated 路径已经是按 turn ID + 持久化 turn ordinal 边界，和 Guncat 以 RDB thread/sequence 为根的方案更接近，但 evidence 要写清两套机制。

### 3.5 `thread/revert` 实际事务、指针切换、旧文件与副作用

**【源码】** app-server `thread_revert_response` 顺序：
1. 校验 thread 存在、直接输入允许、非 ephemeral、`history_mode == Paginated`，否则 `invalid_request`（`app-server/src/request_processors/thread_processor.rs:2458-2482`）。
2. 订阅/确保 conversation listener；`wait_for_thread_shutdown(&thread)` 等旧 runtime 停止；等待 `shutdown_drain`（10s 超时）确保已接受设置和 interrupted turn 都已持久化；捕获 config/settings/client MCP runtime snapshot（`app-server/src/request_processors/thread_processor.rs:2491-2557`）。
3. 计算待退休 unread receipt（只读 DB 侧），然后 `thread_manager.remove_thread(&thread_id)` 从 runtime 移除；取消该 thread 的 outgoing requests（`app-server/src/request_processors/thread_processor.rs:2559-2620`）。
4. 调用 `thread_store.revert_thread(RevertThreadParams { thread_id, before_turn_id, multi_agent_version })`；若 revert 成功且此前有 unread receipt 且仍在被 revert 的 suffix 中（`first_unread_turn` 在 `before_turn_id` 之后），更新 read state 为 Read（乐观并发 revision）（`app-server/src/request_processors/thread_processor.rs:2622-2657`）。
5. `reload_paginated_thread`：从 store 读回截断后的 history，`resume_thread_with_history`（同一 thread id），恢复 settings，重写 settings 检查点，发送 `ThreadSettingsUpdated`（如有），启动 replacement listener；`revert_result?` 后再返回响应（`app-server/src/request_processors/thread_processor.rs:2658-2810`）。

**【源码】** thread-store `revert`：
- 注释原文：“Revert an unloaded paginated thread by creating a new immutable rollout file. Old rollouts stay intact. The new file references the retained prefix, and the only mutable cutover is the existing SQLite rollout-path pointer for the thread.”（`thread-store/src/local/revert_thread.rs:15-18`）。
- 获取 lifecycle/writer locks，确无 live recorder，acquire writer lock；读当前 rollout path 与 source meta；校验 paginated；解析 lineage；必要时 `materialize_rollout_for_reference` 让被引用旧文件可读；每个 segment materialize 到 sqlite；调用 `paginated_fork::history_base_at_boundary(thread_id, ForkBoundary::BeforeTurn(before_turn_id))` 计算 history_base（`thread-store/src/local/revert_thread.rs:28-115`）。
- 用 `source_meta` 创建新的 rollout recorder，新 `rollout_id = ThreadId::new()`，传入 `history_base`、forked_from ordinal 截断；persist 新文件；关闭 recorder；然后 `state_db.replace_rollout_path_if_current(thread_id, expected_sqlite_path, replacement_path)` 做 SQLite CAS；若 CAS 失败删除刚写的新文件并返回 Conflict（`thread-store/src/local/revert_thread.rs:117-155`）。
- 旧 rollout 文件不删除；history_base 引用保留前缀；只有 SQLite 的 rollout_path 映射被切换。失败 CAS 只清理新文件，不动旧指针（`thread-store/src/local/revert_thread.rs:139-154`）。

**【源码/推断】** 该过程完全不撤销已发生的工具/命令/文件等外部副作用；revert 只改会话历史。设计 30 说“外部副作用不回滚（文件/命令/网络已发生）；UI 明确提示”与此一致，但 `thread/revert` 保留的是**同一 thread id + 新文件指针**，不是新建 thread。

**【源码】** 兼容性：revert 仅 paginated；测试 `revert_keeps_thread_id_and_hides_suffix_across_repeated_reverts`、`revert_preserves_legacy_scope_and_resolved_multi_agent_version`（`thread-store/src/local/revert_thread_tests.rs:31,219`）；`app-server/src/request_processors/thread_listener_shutdown_tests.rs:686` 验证 revert 先 settle interrupts 再替换 runtime。

---

## 4. 窗口、成本、遥测

### 4.1 `context_window.rs` 的阈值、scope 与 pending input policy

**【源码】** `ContextWindowTokenStatus` 字段与含义（`core/src/session/context_window.rs:30-51`）：
- `active_context_tokens`：完整 active context 用量，独立于 auto-compact scope；
- `auto_compact_scope_tokens`：按当前 scope 计入 `model_auto_compact_token_limit` 的 token；
- `auto_compact_scope_limit` / `full_context_window_limit` / `base_window_tokens_remaining`；
- `auto_compact_window_prefill_tokens`；
- `full_context_window_limit_reached`、`token_limit_reached`、`turn_end_compaction_threshold_reached`；
- `pending_input_policy` 三态。

**【源码】** 计算（`core/src/session/context_window.rs:109-207`）：
- `active_context_tokens = history.total_token_usage_for_compaction(...)`；
  - `total_token_usage_for_compaction` = `token_info.last_token_usage.total_tokens + estimated_tokens_since_last_usage`，若 `last_usage_includes_reasoning != Some(true)` 再加非 last reasoning 项估计（`core/src/context_manager/history.rs:1398-1438`）。
- scope（由 config `model_auto_compact_token_limit_scope` 决定；enum 默认 `Total`，定义 `protocol/src/config_types.rs:61-67`）：
  - `Total`：scope tokens = active；scope limit = `model_info.auto_compact_token_limit()`；prefill = None；
  - `BodyAfterPrefix`：取 `auto_compact_window_snapshot().prefill_input_tokens`（没有则 baseline = active），scope tokens = `active - baseline`；scope limit = `config.model_auto_compact_token_limit.or_else(|| model_info.auto_compact_token_limit())`；prefill = `window.prefill_input_tokens`。
- `full_context_window_limit = resolved_context_window * effective_context_window_percent / 100`（默认 95；`protocol/src/openai_models.rs:616-625,1377,410-412`）。
- `base_window_tokens_remaining = min(remaining(scope_limit, scope_tokens), remaining(full_limit, active))`（各 saturating 到 ≥0，忽略 None）。
- fallback buffer：`token_budget.fallback_buffer_tokens()` 只有当配置了 `auto_compact_fallback_prompt` 才非 0（`core/src/config/mod.rs:1480-1486`），`buffered_auto_compact_limit = scope_limit + buffer`。
- `full_context_window_limit_reached = active >= full_limit`；
- `token_limit_reached = (scope_tokens >= buffered_auto_compact_limit) || full_context_window_limit_reached`。
- `turn_end_compaction_threshold_reached = post_turn_percent > 0 && (token_limit_reached || active*100 >= full_limit*post_turn_percent)`（当 `model_post_turn_compact_threshold_percent` 非 0）。

**【源码】** auto-compact 基础阈值 `ModelInfo::auto_compact_token_limit()`：
```rust
context_limit = resolved_context_window * 9 / 10;
config_limit = self.auto_compact_token_limit;
context_limit.map_or(config_limit, |limit| config_limit.map_or(limit, |l| min(l, limit)))
```
即**默认 90% 原始 context window，可被配置的 auto_compact_token_limit 压低但不会抬高**（`protocol/src/openai_models.rs:627-638`）；这和 `full_context_window_limit`（默认 95%）是两条独立上限。

**【源码】** pending input policy（`core/src/session/context_window.rs:53-72,178-195`）：
- `can_compact_for_input = !history.annotated_items().is_empty() && !items_since_last_usage().any(|item| developer Message || proposed_plan FunctionCallOutput)`。也就是说：已有历史、且自上次 usage 之后没有新注入 developer 指令或 `proposed_plan` 输出时，才允许把 incoming pending input tokens 计入触发。
- `input_reaches_limit(tokens, already_compacted)`：
  - `full_window_reached`：`active + tokens >= full_limit`；
  - `Ignore` → false；
  - `FullWindowOnly` → `full_window_reached`；
  - `FullWindowAndScope { buffered_limit }` → `full_window_reached || (!skip_scope && scope_tokens + tokens >= buffered_limit)`，其中 `skip_scope = already_compacted && scope_limit.is_some_and(|limit| tokens >= limit)`（“第二次 summary 不能压缩 pending 文本本身”）。
- 三态映射：`(false, _) => Ignore`；`(true, None) => FullWindowOnly`；`(true, Some(buffered_limit)) => FullWindowAndScope`。`input_scope_limit = buffered_auto_compact_limit`。

**【源码】** pre-sampling compaction 的 pending input 处理（`core/src/session/turn.rs:307-347,1760-1813`）：
- `auto_summarization_enabled = allows_auto_compaction && !Feature::TokenBudget`；`pending_tokens` 只从 incoming `user_input_items` 的文本字节数估算，不计附件（TODO 注释也说明未计 world-state/reinjection）；
- 先 `preserve_initial_input_during(... run_pre_sampling_compact ...)`，即压缩发生在 incoming input 记录进 history **之前**；失败时仍把 input 记录进 history（`turn.rs:347-357`）；
- `run_pre_sampling_compact` 先尝试 `maybe_run_previous_model_inline_compact`（comp_hash 变化/模型下移），再计算 token status；如果 `pending_tokens > 0 && input_reaches_limit(pending_tokens, compacted)` 且 `UserPromptSubmit` hook 不是 Sync，则 fallback = `BeforeInput(pending_tokens)`；否则若 `token_limit_reached` fallback=Foreground；否则 Skip；有 candidate 或 fallback != Skip 才跑 `run_auto_compact`；
- `run_pre_sampling_compact` 在 `run_turn` 中先于 `run_hooks_and_record_input_entries`（记录输入）执行；因此正常 user input 不是 Codex 的 `pending_mail` 特例。

**【源码】** `auto_compact_window_estimated_prefill` 的维护：
- 状态 `AutoCompactWindow.prefill_input_tokens: Option<ServerObserved|Estimated>`；`ensure_server_observed_prefill_from_usage` 在首次 server usage 时记录 `usage.input_tokens`（只设置一次，若已是 ServerObserved 不覆盖）；`set_estimated_prefill` 仅在非 ServerObserved 时写估算值（`core/src/state/auto_compact_window.rs:22-127`）。
- `record_token_usage_info` 在 `Sampling` 且 scope 为 `BodyAfterPrefix` 时调用 `ensure_auto_compact_window_server_prefill_from_usage(token_usage)`（`core/src/session/mod.rs:6633-6661`）。
- resume/recompute 时 `set_auto_compact_window_estimated_prefill_for_scope` 仅在 `BodyAfterPrefix` 写 prefill（`core/src/session/mod.rs:2328-2359,6749-6753`）。

### 4.2 `recompute_token_usage` 与 TokenCount 事件

**【源码】** `Session::recompute_token_usage`（compaction 安装后调用，`core/src/compact.rs:494`）：
1. `history = clone_history()`；`base_instructions = get_base_instructions()`；
2. `estimated_total_tokens = history.estimate_token_count_with_base_instructions(&base_instructions)`，None 则 return；
3. 设置 `TokenUsageInfo.last_token_usage` 为全 0 除 `total_tokens = estimated_total_tokens.max(0)`；`model_context_window = turn_context.model_context_window()`（若非 None）；`last_usage_includes_reasoning = Some(true)`；
4. `history.set_token_info_with_boundary(Some(info), history.raw_items().len())`，标记估算覆盖到当前 item 数；
5. 仅在 `BodyAfterPrefix` 设 `auto_compact_window_estimated_prefill = estimated_total_tokens`；
6. `send_token_count_event(turn_context)`。
见 `core/src/session/mod.rs:6712-6755,6786-6793`；估算实现 `core/src/context_manager/history.rs:1073-1108`。

**【源码】** `estimate_token_count_with_base_instructions`：
- 若 history 已含 recorded instructions（`AdditionalTools` 或 `BaseInstructionsFragment` 项），base 计 0；否则对 `base_instructions.text` 用 `approx_token_count`；
- items 之和用 `estimate_item_token_count_with_audio`；
- 是近似的字节启发式，非 tokenizer 精确计数（`core/src/context_manager/history.rs:1073-1108`）。

**【源码】** `TokenCount` 事件发送点：`send_token_count_event` 构建 `EventMsg::TokenCount { info, rate_limits }`；在 `record_token_usage_info` 成功、`recompute_token_usage`、`update_rate_limits`、`set_total_tokens_full` 时触发（`core/src/session/mod.rs:6786-6793,6757-6764,6795-6801`）；`try_run_sampling_request` 中在 `Completed` 设置 `should_emit_token_count = true`，在函数收尾（工具 drain 之后）统一发送（`core/src/session/turn.rs:4019,4237-4243`）。

**【源码】** `estimate_token_count` 的 base instructions 取 `render_model_instructions(model_info)`（临时计算），而 `recompute_token_usage` 用 session 的 `get_base_instructions()`；测试区分这两者（`core/src/session/tests.rs:3405`、`3450`）。

### 4.3 summary prompt 与 local compaction replacement

**【源码】** `SUMMARIZATION_PROMPT` 来源 `prompts/templates/compact/prompt.md`（`prompts/src/compact.rs:1`）；正文要求生成 handoff summary，包含四项（`prompts/templates/compact/prompt.md:1-9`）：
1. Current progress and key decisions made；
2. Important context, constraints, or user preferences；
3. What remains to be done (clear next steps)；
4. Any critical data, examples, or references needed to continue。
并说 “Be concise, structured, and focused on helping the next LLM seamlessly continue the work.”
`SUMMARY_PREFIX` 是 `Another language model started ... Here is the summary produced by the other language model...`（`prompts/templates/compact/summary_prefix.md:1-2`）；本地 summary 用 `format!("{SUMMARY_PREFIX}\n{summary_suffix}")`（`core/src/compact.rs:426`）。配置 `compact_prompt` 可覆盖默认 prompt（`core/src/compact.rs:274-285`；测试 `manual_compact_uses_custom_prompt`，`core/tests/suite/compact.rs:1011`）。

**【源码】** local compaction 流程（`core/src/compact.rs:257-500`）：
- 克隆当前 history，追加一个 user 角色 `RenderedFragment`（kind `compaction.prompt`，metadata harness）作为 summarization prompt；`record_items` 只写 live clone，不落 rollout（`compact.rs:274-292`）。
- compactor 请求的 `Prompt.input` = 该 history 的 `for_prompt_annotated` 输出；`base_instructions` 若 history 中已有 `BaseInstructionsFragment` 则空（避免重复），否则 `fallback_instructions`；`Prompt.tools` 为空（`compact.rs:311-350`）。
- 若 compactor 返回 `ContextWindowExceeded` 且 `turn_input_len>1`：`history.remove_first_item()` 后重试（从最旧项删，保前缀 cache，保留近期消息）；只剩 1 项仍超限则 `set_total_tokens_full` 并返回 Err（`compact.rs:386-398`）。
- compactor 成功后：`history_snapshot = sess.clone_history()`；`summary_suffix` 在 PostTurn phase 取 compactor 响应最后 assistant message，否则取 history snapshot 最后 assistant message；`summary_text = SUMMARY_PREFIX + suffix`（`compact.rs:414-426`）。
- `build_compacted_history(&history_snapshot, &summary_text)`：
  1. `retained_client_items(items, ..., ResponseItemEnvelope::is_always_retained, window_features=None)` 选 explicit pinned items（`retain_across_windows=false` 不选）；
  2. 从最新 user message 向前，最多 `COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`（`compact.rs:73`）：若消息 token 能放下且全为 InputText 则保留内容，否则只保留截断文本（`truncate_annotated_text`），若超限且带 metadata 则 `mark_retained_sources_incomplete`；`remaining` 依次扣减；
  3. `active.retain(items, &mut selected)` 把当前 active input context（world-state 的 input sections 对应原始完整 envelope）插回原位置；
  4. selected 按原位置排序后，**在末尾 push `CompactionSummary` user message**（`build_compacted_history_with_limit`，`compact.rs:768-888`）。
- pending mail 逻辑（`compact.rs:435-465`）：
  - 用**最终 compactor input** `history.annotated_items()` 计算 `pending_sequence = pending_mail_sequence(...)`；
  - 若有 pending：`summary = new_history.pop()`；`retain` 去掉 new_history 中任何 `is_retained_pending_mail(item, first)`（client 显式保留的旧 pending mail 也去掉，防重复）；再把最终 history 中满足 `is_retained_pending_mail` 的 pending mail 追加；`sort_by_key(history_sequence)`；`truncate_retained_messages_for_remote_compaction(..., COMPACT_USER_MESSAGE_MAX_TOKENS, ...)`；最后 `insert_summary(new_history, summary, pending_sequence)`。
- `insert_summary`：`position = retained.iter().position(|env| env.history_sequence >= first)`，否则 `retained.len()`；`retained.insert(position, summary)`（`core/src/compact_pending_input.rs:31-49`）。
- 然后 `advance_auto_compact_window()`、`assemble_initial_context` 生成新的 world state/prefix/context；`assemble_compaction_history` 把 `prefix` 放到最前，把 context 用 `insert_initial_context_before_last_real_user_or_summary` 插入（优先 last real user/agent/retained tool output 前；否则 summary 前；否则最后 compaction item 前；都没有则 append）（`compact.rs:466-473,694-753`）。
- 最后 `sess.replace_compacted_history(...)` + `recompute_token_usage`（`compact.rs:478-495`）。

**【源码】** `build_compacted_history` 之后实际 `new_history` 顺序（有 pending）：
`[retained items with seq < first_pending] + [summary] + [pending mail items & retained items with seq >= first_pending]`（按 seq 排序）；再经 `assemble_compaction_history` 变成 `[prefix] + ...`，初始 context 插到最后一个 real user/agent/retained tool output 之前。
对应 remote v2：`build_v2_compacted_history` 先选 retained items（含 `is_retained_pending_mail`）+ ActiveInputContext，然后 `insert_summary(retained, checkpoint, pending_sequence)`；测试断言 `[old, context, new, heartbeat, checkpoint, mail]`（`core/src/compact_remote_v2.rs:584-631,1101-1163`）。

### 4.4 Token budget 逻辑（关键）

**【源码】** `core/src/session/token_budget.rs` 不是 token 计数器，而是 TokenBudget feature 的 **提醒/fallback prompt 与模型默认值解析**：
- `apply_experimental_context`：仅对 ChatGPT Plus/Pro/ProLite/ProMax、支持 experimental context 的 provider/model、启用了 `ContextManagement` 和 `TokenBudget` feature 时，才激活 `token_budget` 并置 `use_history_notes_extension=true`（`core/src/session/token_budget.rs:15-57`）。
- `resolve_token_budget`：模型 `model_messages.token_budget` 可提供 `reminder_threshold_tokens`、模板、guidance、`auto_compact_fallback_prompt`、`auto_compact_fallback_buffer_tokens`；用户显式配置优先；invalid model defaults 被忽略并 warn（`core/src/session/token_budget.rs:84-135`）。
- `maybe_record`：仅 `Feature::TokenBudget` 开启且 `base_window_tokens_remaining` 存在时：
  - `remaining <= reminder_threshold_tokens` 时 `claim_token_budget_reminder()`（每 window 只一次）并记录 `TokenBudgetReminder`；
  - `allow_auto_compact_fallback && remaining == 0` 且有 fallback prompt 时 `claim_auto_compact_fallback()`（每 window 一次）并记录 `AutoCompactFallbackPrompt`（`core/src/session/token_budget.rs:172-235`；状态在 `core/src/state/auto_compact_window.rs:82-88`）。
- **TokenBudget 模式下 auto summarization 被禁用**：`auto_summarization_enabled = auto_compaction_enabled && !Feature::TokenBudget`（`core/src/session/turn.rs:307-309`）；`run_auto_compact` 在 TokenBudget 启用时走 `crate::compact_token_budget::run_inline_auto_compact_task`，即**跳过模型/服务器 summary，直接安装新 context window**（`core/src/session/turn.rs:1953-1970`；`core/src/compact_token_budget.rs:16-40,42-76`）。
- `config/token_budget_startup.rs` 只负责把“用户配置的 token-budget 偏好”与“本次 session 启动时的 experimental/model-owned 激活”分开：`prepare_token_budget_for_startup` 先还原上次快照的 feature/token_budget，再保存当前快照，供子线程先恢复偏好再应用自己模型的默认值（`core/src/config/token_budget_startup.rs:1-36`）。

**【推断】** 设计 30 把 `token_budget` 当作普通的本地压缩/预算逻辑；在 Codex HEAD 它更像一个可选的“token reset + reminder/fallback prompt”路径，与 summary compaction 互斥。Guncat 若要简化，应只保留 provider usage + 阈值；不要照搬 TokenBudget 的提醒机制作为核心。

---

## 5. RetainedContext 的准入、渲染与 v6 启示

### 5.1 它是什么、不是什么

**【源码】** 模块注释：`"Bounded host-owned facts outside the model's compaction contract. Checkpoints and live recording use the same admission rules; rendering is a consumer concern."`（`history/src/retained_context.rs:1-4`）。

**【源码】** 结构字段（`history/src/retained_context.rs:225-253`）：
- `accepted_file_audio: Option<Arc<AcceptedFileAudio>>`；
- `verified_answers: VecDeque<Ordered<VerifiedAnswer>>` + `verified_answers_incomplete`；
- `user_messages: VecDeque<Ordered<RetainedUserMessage>>` + `user_messages_incomplete`（旧 checkpoint 缺该字段时 serde default `true`，`missing_message_history` 返回 true，lines 236-239,255-257）；
- `assistant_messages: VecDeque<Ordered<RetainedUserMessage>>`（独立预算，注释 “so it cannot evict user restrictions”），`assistant_messages_incomplete`；
- `message_retention: Option<MessageRetention>`（记录策略归属）；
- `next_order: u64`；
- `sender_deliveries: VecDeque<Ordered<SenderUserMessages>>`（同 local input order，支持回滚撤销后到的 steer）。

**【源码】** `RetainedContextEvent` 只有三种 host event：`AcceptedFileAudio`、`VerifiedAnswer`、`DeliveredAssistantMessage`（`history/src/retained_context.rs:168-191`）。它不接收模型任意生成的 `working_notes/verified_facts`；模型无法通过该结构写事实。

**【源码】** `VerifiedAnswer` 是 `turn_id/call_id/questions[{question,answer}]`；`RetainedUserMessage` 有 `turn_id/message_id/text/complete/origin/phase`；`AcceptedFileAudio` 有 `turn_id/model/provider/file_ids`（`history/src/retained_context.rs:36-67,152-160`）。

### 5.2 准入 API、驱逐、incomplete

**【源码】** 记录入口：
- `record(&event)` / `record_and_capture(&mut event, context_ids)`：`event.bound(...)` 先限制单条；`AcceptedFileAudio` 若超预算或相同则忽略；`VerifiedAnswer` 以 `(turn_id, call_id)` 去重，内容变化则替换后重新 push；`DeliveredAssistantMessage` 去重后走 `record_assistant_message_with_revision`（`history/src/retained_context.rs:648-715`）。
- `record_user_message(message, RetainedInputSource, context_ids) -> Option<RetainedSource>`：`message.bound(user_record_bytes)`；对 heartbeat 指令按 `automation_id` 比较最新版本、相同指令不新增；`verified_answers_incomplete |= inherited`（fork 省略父答案）；按 `message_id` 去重/替换；order 用显式 acceptance_order 或 `next_order`；inherited 用独立 inherited 序；push 后 `bound_user_family`，返回 host source（`history/src/retained_context.rs:554-625`）。
- `record_assistant_message` / `record_assistant_message_with_revision`：`bound(assistant_record_bytes)`；本地无 sequencing source 返回 None 留给 legacy transcript；按 message_id 去重/替换；空 complete 消息不保留；push 后 `bound_assistant_family`；返回 source（`history/src/retained_assistant_messages.rs:34-104`）。
- `record_sender_user_messages(metadata)`：从 envelope metadata 取 `sender_user_messages`，按 `receiver_message_id` 去重，`bound()`，按 `metadata.user_input_order` 记录 order，push 后 `bound_sender_deliveries`（`history/src/retained_context.rs:450-473`）。

**【源码】** 驱逐实现 `bound_family_with_limit`（`history/src/retained_context.rs:259-295`）：
- 先 `items.make_contiguous().sort_by_key(Ordered::key)`（inherited 前缀序在前；local 按 order；因此按接受顺序而非写入完成顺序）；
- `count_evicted = len - max_records`；`*incomplete |= count_evicted != 0`；`items.drain(..count_evicted)`（驱逐最旧）；
- 若序列化 JSON 字节 > `max_bytes`，从最新向旧累计 JSON 字节（含 bracket/separator），保留能放下的最新后缀，其余 drain，置 incomplete。

**【源码】** 上限特例：
- `bound_family` 默认 `MAX_FAMILY_RECORDS=8`, `MAX_FAMILY_BYTES=65_536`；
- `bound_assistant_family` / `bound_user_family`：有 `message_retention`（Elastic）时 `max_records = usize::MAX`；否则 8；族字节仍是 65_536；
- `user_record_bytes()` 取 `retention.policy.user_record_bytes` 否则 `MAX_RECORD_BYTES=16_384`；`assistant_record_bytes()` 取 `elastic_assistant_record_bytes` 否则 16_384（`history/src/retained_context.rs:347-404`）；
- `bound_sender_deliveries`：8 条，字节上限 `MAX_FAMILY_BYTES * MAX_FAMILY_RECORDS`（524_288），incomplete 传 `&mut false`，**没有 incomplete 标志**（`history/src/retained_context.rs:435-443`）；
- 单条超限：`RetainedUserMessage::bound` 若正文或 JSON > max_record_bytes，把 `text` 清空、`complete=false`，截断 `turn_id/message_id` 到 1024 字节边界；`VerifiedAnswer` 超限时清空 `questions`（`verified_answers_complete` 因此为 false），截断 ID；`AcceptedFileAudio` 超限则直接 omitted（`history/src/retained_context.rs:297-335,492-506`）。

**【源码】** 完整性查询：
- `verified_answers_complete() = !verified_answers_incomplete && all(questions non-empty)`；
- `user_messages_complete() = !user_messages_incomplete && all(message.complete)`；`has_missing_user_messages() = user_messages_incomplete`；
- `has_omitted_assistant_messages() = assistant_messages_incomplete || any(!complete)`；注释强调 false 也不能证明 legacy capture 完整（`history/src/retained_context.rs:492-517`；`history/src/retained_assistant_messages.rs:13-22`）。

**【源码】** restore 语义（`history/src/retained_context.rs:733-797`）：
- 以 checkpoint 的 `RetainedContext` 为基（None 时新建并置 `user_messages_incomplete=true`）；
- 重新 bound 每个 record 与族，重新计算 `next_order`（包含 local records、sender deliveries、surviving items 的 `user_input_order`）；
- 对 surviving items metadata 补录 `record_sender_user_messages`；
- `restore` 不信任 checkpoint 未重验的字节上限。

**【源码】** rollback 语义：
- 有 acceptance boundary（或 first removed message id 可映射 order）时按 `Ordered::key() < boundary` 保留 sender_deliveries/verified_answers/user_messages/assistant_messages（inherited/local 序都按 key 比较）；
- 否则按 turn_ids 删除对应记录；`user_messages_incomplete` 在有 removed message id 或仍有 user message 命中 turn 时置 true；inherited 的 verified answers/sender deliveries 在没有边界时也被移除；支持 `retain_answers` legacy 路径（`history/src/retained_context.rs:799-854`）。

### 5.3 谁渲染它、哪些是 host-only

**【源码】** `RetainedContext` 不在主模型请求组装 `Prompt.input` 的渲染路径中；`ContextManager::for_prompt_annotated`/`build_prompt`/`build_responses_request_base` 均不引用它。它的消费者是：
- **guardian 审阅/同步 review**：`guardian/prompt.rs` 取 `history.retained_context()`，经 `budgeting.retained_message_view` 投影，再交给 `collect_guardian_context` 的 `GuardianReviewHistory` / `codex_guardian_context::collect_verified_answer_candidates` 等（`core/src/guardian/prompt.rs:183-190,238-250,292-349`）；
- **worker root authorization/handoff**：`user_authorization.rs::guardian_root_candidates` 用 `ReconciledRetainedContext::new(Some(&retained_view), legacy_user_messages)` 生成 root 候选；把 `RetainedContextEntry::{UserMessage,VerifiedAnswer}` 映射为 `RootMessageCandidate`，assistant 单独走 retained_assistant_candidates；同时计算 `missing_root_instructions`、`missing_assistant_context`、`missing_verified_answers`（`core/src/agent/control/user_authorization.rs:43-245`）；
- `guardian-context/src/preparation/root.rs:322-401` 做 root candidates 的选择/截断/预算；`preparation/mod.rs:41-59` 根据 Fixed/Elastic 决定使用 `fixed_message_view()` 还是原 context；
- `agent/control/sender_context.rs` 通过 `sender_user_messages` 处理 sender 上下文（`core/src/agent/control/sender_context.rs:82,138`；`history/src/retained_context.rs:445-473`）；
- `RetainedSource` 记录原消息身份/revision/complete，用于 reviewer 侧确认“哪些原文真的被交付/是否被截断”；`guardian_sources` 等在 envelope metadata 中 host-only（`history/src/retained_source.rs:1-88`；`history/src/lib.rs:129-151`）。

**【源码】** `MessageRetention`/`GuardianRetentionPolicy` 决定是否保留原 assistant/user 消息及字节限制；`retained_context` 的 `message_retention` 随 checkpoint 持久化，restore 时保留当前 policy（`history/src/retained_context.rs:193-223,733-739`）。

### 5.4 对 v6 的启示（【推断】）

- **不要把 Codex 的 `RetainedContext` 当作“主模型工作记忆”照搬**。它服务于 reviewer/authorization 的原文证据：回答“用户到底授权了什么、助手实际承诺过什么、哪些证据被截断/丢失”。主模型 compaction 的保留由 `build_compacted_history`/`build_v2_compacted_history` 的明确选择规则完成（最近 20k tokens user messages + pinned client items + ActiveInputContext + pending mail）。
- 如果 Guncat 想要 v6 的 `user_constraints/verified_facts/working_notes/artifact_hints` 成为**模型可见**的长期记忆，那是一个新的 host-owned 投影/工具层，需要在 checkpoint replacement history 中渲染成普通 context items 或 item 引用；不能声称“Codex RetainedContext 已这样做”。
- 可以借鉴的只有真正存在的工程原则：（a）宿主所有、事件仅宿主产生；（b）按 acceptance order 排序而非写入完成顺序；（c）条数/字节硬限制 + 驱逐置 honest incomplete；（d）assistant 与 user 独立预算，防 assistant 驱逐 user 约束；（e）单条超限宁可清空并标 incomplete，不保留半截却宣称完整；（f）compaction 不使 retained facts 过期，rollback 才按 instruction boundary 删除；（g）source/revision/complete 是 host-only 元数据，不进模型 prompt。
- 但要注意 Codex 的 incomplete 是**分族**的，不是全局一个 bool；若 v6 只有一个 `incomplete`，会丢失“哪个族缺失”的信息。建议至少 per-family incomplete（user/assistant/verified answers/sender deliveries 各一），并明确 legacy/无 checkpoint 时的保守默认。
- Guncat 若没有 guardian/reviewer 这种 host consumer，`RetainedContext` 的很多字段（accepted_file_audio、sender_deliveries、message_retention、guardian_history）与移动端核心无关；应删除而不是原样保留。

---

## 6. 对 design/30 的对照结论

### 6.1 与 Codex 源码一致的设计

| design/30 条目 | Codex 证据 | 结论 |
| --- | --- | --- |
| 四层骨架：Transcript + exact replacement Checkpoint + host Retained + 最小输入/副作用围栏 | `history/src/lib.rs:68-102,631-652`；`compact.rs:94-125,428-497`；`rollout_reconstruction.rs:62-93,563-576` | 一致（围栏部分是 Guncat 增加） |
| `history_sequence` 单调追加、带外 metadata 不可见模型 | `history/src/lib.rs:95-102`；`context_manager/sampling.rs:7-23` | 一致 |
| 检查点存精确 `replacement_history` + summary + exposed metadata，latest-only，不完整则全量回放 | `history/src/lib.rs:631-652`；`rollout_reconstruction.rs:62-93,565-576` | 一致；但 Codex 是“最新 `Compacted` 项”而非独立 pointer |
| 保留完整 rollout payload，live 只截断 | `history.rs:806-833,902-951`；`session/mod.rs:4671-4677,4732-4745` | 一致（Codex 是 live 记录时截断，rollout 原样；不是每步投影才截） |
| 压缩后 `recompute_token_usage` | `session/mod.rs:6712-6755`；`compact.rs:494` | 一致 |
| 工具结果按调用顺序写历史，而非完成顺序 | `FuturesOrdered` `turn.rs:3392,3744-3746,3223-3247`；测试 `tool_results_grouped` | 一致；但 `parallel.rs` 的锁不是排序层 |
| 真实 aborted output 与投影补 `"aborted"` 区分 | `tools/context.rs:438-493`；`tools/parallel.rs:542-559`；`normalize.rs:93-188` | 一致；design/30 的“真实取消原因文本”方向正确 |
| 用户轮次边界 fork + 未完成 turn 写 marker | `thread_rollout_truncation.rs:40-153`；`thread_manager.rs:3660-3689` | 部分一致（非 paginated 路径）；paginated 用 turn ID 边界 |
| revert 新 rollout 文件 + SQLite 指针 CAS + 旧文件保留 | `thread-store/local/revert_thread.rs:15-155` | 一致；但保持同一 thread id；仅 paginated |
| 外部副作用不回滚 | revert 只改 rollout 指针 | 一致（【推断】实现面） |
| 摘要自由文本、不做结构化 JSON/WorkingState validator；`SUMMARIZATION_PROMPT` 四项意图 | `prompts/templates/compact/prompt.md:1-9`；`compact.rs:274-285` | 一致，且 Codex prompt 比六节/11 类简单得多 |

### 6.2 误读或过度简化（必须在 v6 文本里纠正）

1. **`RetainedContext` 被误当成主模型工作记忆。**
   Codex `RetainedContext` 不进入主模型 compaction 渲染；主模型保留靠 `build_compacted_history`（保留 user message + pinned + ActiveInputContext + pending mail）与 summary。v6 若需要模型可见的 facts/notes，必须明确是 Guncat 新增投影层，不是“沿用 Codex RetainedContext”。
2. **家族与上限被简化成统一常数。**
   Codex 无 `user_constraints/verified_facts/working_notes/artifact_hints`；“8 条/64KiB/16KiB”只是默认/Fixed 语义；Elastic 下 user/assistant 条数上限为无限、单条上限来自配置；`sender_deliveries` 无 incomplete；`accepted_file_audio` 超限直接丢弃。v6 的表若直接写“每 family 最多 8 条/64KiB、单条 ≤16KiB、驱逐置 incomplete”，对 `sender_deliveries` 和 Elastic 情形不成立。
3. **`incomplete` 语义被单一化。**
   Codex 有 `verified_answers_incomplete`、`user_messages_incomplete`、`assistant_messages_incomplete` 三个独立标记，且 `verified_answers_complete` 还检查问题非空、`assistant` 还检查每条 complete。v6 若只存一个全局 incomplete，无法表达“哪一族丢了”。
4. **pending summary 插入方向写反/含混。**
   design/30 §6.2 文字有“summary 插在第一条 pending 之后？见下”，但源码是**摘要插在第一条 `seq >= first_pending` 的保留项之前**，即 pending mail 在 summary **之后**。且 summary 不是总在 replacement 开头：若没有 pending，summary 在保留项末尾；若有 pending，保留的 pre-pending 项（如 active context）也在 summary 之前。正确顺序：
   `保留的 pre-pending 项（按 seq） → summary → pending mail 及后续保留项（按 seq）`；无 pending 则 `保留项 → summary`。见 `compact_pending_input.rs:31-49`、`compact.rs:428-465`、测试 `local_compaction_orders_active_context_before_pending_mail`（`core/tests/suite/compact.rs:1094-1171`）和 `active_context_stays_between_repeated_user_ids_and_before_pending_mail`（`core/src/compact_remote_v2.rs:1101-1163`）。
5. **“pending 输入”范围被泛化。**
   Codex 的特殊 pending 规则只针对 `ResponseItem::AgentMessage`，且 `history_sequence > sampled_through`、token ≤ `MAX_RETAINED_AGENT_MESSAGE_TOKENS=10_000`（`compact_pending_input.rs:10-29`）。普通 user/steer 输入走 `take_for_sampling` + `run_hooks_and_record_input_entries` 并在采样前写入 history/新 turn input（`turn.rs:602-622,698 起`）；pre-sampling compaction 用 incoming text bytes 作为 `pending_tokens` 但只影响是否在 input 前压缩（`turn.rs:318-345,1760-1813`）。超过 10k token 的 AgentMessage 不会被 `is_retained_pending_mail` 保留（可能只进入 summary 或丢失于 replacement）。
6. **`sampled_through` 推进条件写得更严格。**
   design/30 INV-I2 “只由常规成功响应事务推进”；Codex 在 `OutputItemDone` 记录任何常规模型输出时就带 `sampled_through_sequence`，并不等 `response.completed`。compaction 不推进（`checkpoint_sampling` 只是携带），失败/取消如果已有模型输出项已写则已推进；失败若没有任何输出项则不推进（`turn.rs:2255-2265`；`stream_events_utils.rs:80-124`；`sampling.rs:42-50`）。Guncat 若选择“整响应成功才推进”是合理强化，但不要引用 Codex 作为依据。
7. **auto-compact 阈值写成简单的 window×ratio。**
   Codex：`auto_compact_token_limit = min(config limit, context_window*0.9)`（`openai_models.rs:627-638`）；另有 `full_context_window_limit = context_window*effective_context_window_percent/100`（默认 95%）；`token_limit_reached` 还加 fallback buffer；`BodyAfterPrefix` 要减 prefill baseline（server usage 优先，估算兜底）；pending input 还有 `can_compact_for_input` 排除 developer/proposed_plan 刚注入的情形。不是“默认有效窗口×0.85/0.90”一条公式。
8. **工具批次被描述成 Codex 有完整 batch/tool_calls 事务。**
   Codex 没有 `tool_batches/tool_calls` 持久表，没有“全部 terminal 后同事务封口”，也没有 `pending→aborted(not_started)` / `executing read_only→aborted(readonly_interrupted)` / 其他 `unknown` 的持久状态分类。Codex 行为是：call 立即 append；并发执行；流结束后按顺序 drain append；取消通过 CancellationToken 让 handler abort（或 `finishes_on_cancellation` 自行发布 terminal outcome），生成真实 abort output。design/30 的这些状态是**移动端 Guncat 增强**，应标为新增而非“与 Codex 一致”。
9. **“实际 abort 文本/ID”要写具体值。**
   真实 abort 是 `"aborted before dispatch"` / `"aborted by user after {secs:.1}s"` / exec_command 特例；真实 output ID 是记录时新分配的 host ID，并非 deterministic。只有 prompt normalize 补齐才写 `"aborted"` + deterministic UUIDv5 ID，且不持久化。不能把两者都写成 `"aborted"`。
10. **工具截断阈值是模型目录固定值 + 20% allowance，不是 min(8000, 0.15*window)。**
    Codex 默认 `Bytes(10_000)`，live 应用时 ×1.2 并保存 token budget 供 replay（`openai_models.rs:1371`；`output-truncation/lib.rs:48-52`；`session/mod.rs:4557-4567`；`history.rs:920-925`）。Guncat 的比例公式如果保留，应作为移动端选择，而不是 Codex evidence。
11. **rollback/edit/branch 全写成“新建 thread”与 `thread/revert` 不符。**
    Codex `thread/revert` 保持同一 thread id、创建新 immutable rollout 文件并 CAS 切换 SQLite `rollout_path`，旧文件保留；只支持 paginated。只有 fork 才新建 thread。若 Guncat 选择所有破坏性操作都新建 thread，这是可行的简化设计，但需注明不是 Codex revert 的原样。
12. **fork 的 user-turn 边界与 interrupted marker 写得太绝对。**
    legacy core 路径按第 n 个 user message 边界；paginated 路径按 `ThroughTurn/BeforeTurn` 的 turn ID + rollout ordinal；marker 受 `agent_interrupt_message_enabled` 与 runtime version 控制，可为 `Disabled`；`ForkSnapshot::Interrupted` 对无 unfinished turn 的 history 不会写 marker。v6 要写清自己的边界定义和 marker 触发条件。
13. **`ThreadRolledBack` 不是当前主运行时机制。**
    本 HEAD 未发现 runtime 生产点；它主要存在于回放/迁移/fork 前缀计算。design/30 把 rollback 设为 legacy 回放兼容是合理方向；不要把 `ThreadRolledBack` 当当前运行时主路径。
14. **检查点安装不是 Codex 的 CAS/事务。**
    Codex 先锁内改 live state，再 `persist_rollout_items` append 多个 record；没有 `base_generation/current_checkpoint_id` CAS，没有 `txn_ledger`，没有跨表事务。v6 的 RDB 事务 + CAS 是 Guncat 必需增强。
15. **“summary_item id 新分配 / retained_context 快照”在 Codex 有细节差异。**
    Codex 本地 summary 是 `CompactionSummary` 上下文 user message（`context/compaction_summary.rs:6-40`；`compact.rs:883-885`），remote v2 是 `ResponseItem::Compaction/ContextCompaction` 加密 checkpoint（`compact_remote_v2.rs:584-631`）。本地 summary 初始无 id，安装时 `replace_compacted_history` 统一给缺 id 的 items 分配 id（`session/mod.rs:5679-5692`）；不是“宿主在构建 replacement 时单独给 summary 分配新 id”。

### 6.3 Guncat 必需增强（最小形式建议，【推断】）

| 项 | Codex 是否有 | Guncat 最小增强 |
| --- | --- | --- |
| 单写者 RDB 事务 / checkpoint 安装 CAS / `txn_ledger` / `postDigest` | 无（rollout append + 单 session actor + 进程内锁） | 保留；但只保留安装检查点所需的最小事务，不做 v5 的 manifests/WorkingState 网 |
| 每会话加密与擦除 | 无（Codex 本地明文 rollout/JSONL） | 保留为平台必需，与上下文正确性解耦 |
| `outbound_attempts` prepared/armed/unknown | 无（provider 请求由进程内 stream 管理，崩溃即丢） | 保留一张表/最小状态机；只追踪模型请求与压缩请求的发送意图，不自动重发；unknown 需用户显式 Resolve |
| 工具执行 unknown / 批次封口 | 无（只有真实 abort、缺失 output 的 prompt 合成） | 若移动端工具可能有不可重放副作用，保留最小 `tool_calls` + intent + unknown/open batch；不要把所有只读工具都做成大状态机；只读工具可按 Codex 式直接取消即可 |
| 模型可见长期工作记忆 | Codex Retained 仅 host reviewer 证据；主模型保留靠 compacted history 选择 | 若要约束/facts/notes 跨压缩保留，新增独立 host-owned 投影 + 可选 note 工具；保持自由文本 summary；不要 11 类原子/validator；per-family incomplete；引用原始 transcript item |
| fork/rollback | fork 新 thread；revert 同 thread 新 rollout 指针；legacy ThreadRolledBack 回放 | RDB 下可选“新 thread = (parent, fork_cut)”共享前缀，简单且可审计；若产品希望 revert 保持同 thread UI，可改为同 thread head pointer CAS（类似 Codex revert），但必须明确旧前缀/旧文件保留与外部副作用不回滚 |
| token/预算 | provider usage + last usage + estimated since last usage + compacted-inclusive recompute；固定 truncation policy | 保留 `usage-based window + 估算兜底 + compaction 后精确 replacement 重算`；阈值用 1–2 个明确常数；不要 TokenBudget 的 reminder/fallback 复杂分支，除非有独立需求 |
| aborted 真实/合成 | 真实文本 + 新 ID；合成 `"aborted"` + 确定性 ID、仅 prompt | 保留两套区分；移动端 unknown 工具不要伪装成 aborted；aborted 原因文本可保留 `aborted:user_cancelled` 等，但 synthetic fallback 文本必须保持独立且不写 transcript |

**一句话对照结论：** design/30 的骨架方向（精确 replacement checkpoint + latest-only 回放 + 宿主证据 + 最小意图围栏）与 Codex 核心一致；但把 Codex 的 `RetainedContext`、工具批次状态机、sampled_through 条件、截断阈值、auto-compact 公式、revert 语义写成了比源码更强/更具体的“Codex 事实”。v6 文档应把这些区分成“Codex 源码事实 / Guncat 必需增强 / 本案选择”，并修正 pending summary 的最终顺序为“pre-pending retained items → summary → pending mail”。

---

## 7. 可借鉴的测试方式与关键用例

### 7.1 RetainedContext / 授权证据

- `core/src/session/retained_context_tests.rs`：
  - `guardian_retains_an_accepted_answer_when_the_tool_is_cancelled`（:31）
  - `shutdown_retains_an_admitted_delivery_until_persistence_finishes`（:91）
  - `confirmed_delivery_reserves_order_and_persists_before_a_fast_user_reply`（:152，带 `busy` 参数）
- `history/src/retained_context_tests.rs`：
  - `retained_evidence_preserves_order_through_recovery_checkpoint_and_rollback`（:101）
  - `accepted_audio_checkpoint_discards_oversized_and_rolled_back_evidence`（:43）
  - `assistant_record_limit_applies_on_capture_and_restore`（:161）
  - `retained_families_enforce_storage_limits_without_changing_snapshots`（:224）
  - `recovered_excerpts_obey_record_and_family_limits`（:386）
  - `legacy_checkpoints_mark_user_messages_incomplete`（:412）
  - `restored_input_order_accounts_for_surviving_local_sources`（:439）
  - `accepted_order_survives_delayed_recording_and_checkpoint_replay`（:479）
  - `adopted_instructions_preserve_local_order_and_rollback_scope`（:585）
  - `large_elastic_sender_snapshots_survive_checkpoint_and_rollback`（:9）
- `core/src/session/rollout_reconstruction_tests.rs`：
  - `recorded_questions_share_queued_input_order_across_resume`（:39）
  - `sender_context_follows_its_delivery_through_checkpoint_and_rollback`（:139）

### 7.2 pending mail / summary 顺序

- `core/tests/suite/compact.rs:1094` `local_compaction_orders_active_context_before_pending_mail`：断言请求输入顺序为 `old question, <page>, new question, <heartbeat>, summary, Message Type: FINAL_ANSWER..., continue`，证明 summary 在 pending mail 之前且 active context 在 summary 之前。
- `core/src/compact_remote_v2.rs:1101` `active_context_stays_between_repeated_user_ids_and_before_pending_mail`：断言 `[old, context, new, heartbeat, checkpoint, mail]`，并覆盖重复 user id 的 active context 保留。
- `core/tests/suite/compact.rs:6583` `pending_prompt_preserves_injected_instructions`
- `core/tests/suite/pending_input.rs:87` `idle_response_items_include_pending_mailbox_in_first_request`
- `core/tests/suite/pending_input_persistence.rs:390` `hosted_suspension_preserves_pending_agent_mail_once`
- `core/tests/suite/compact.rs:5407` `manual_compact_twice_preserves_latest_user_messages`
- `core/tests/suite/compact.rs:5965` `snapshot_request_shape_mid_turn_continuation_compaction`
- `core/tests/suite/compact.rs:6627` `snapshot_request_shape_pre_turn_compaction_including_incoming_user_message`

### 7.3 本地压缩构造与 token 预算

- `core/src/compact_tests.rs`：
  - `local_compaction_retries_preserve_instructions_and_tool_metadata`（:30）
  - `extension_window_prefix_precedes_retained_turns_and_is_not_repeated`（:280）
  - `build_token_limited_compacted_history_truncates_overlong_user_messages`（:558）
  - `local_compaction_keeps_an_ordinary_user_beside_a_pinned_user`（:662）
  - `build_token_limited_compacted_history_appends_summary_message`（:683）
  - `assemble_compaction_history_keeps_prefix_first_and_summary_last`（:774）
  - `assemble_compaction_history_keeps_compaction_last`（:892）
- `core/tests/suite/compact.rs`：
  - `auto_compact_clamps_config_limit_to_context_window`（:6083）
  - `auto_compact_body_after_prefix_ignores_starting_window_prefix`（:6143）
  - `auto_compact_body_after_prefix_counts_growth_after_compaction`（:6213）
  - `auto_compact_body_after_prefix_still_caps_at_context_window`（:6316）
  - `auto_compact_accounts_for_encrypted_reasoning`（:6385）
  - `auto_compact_accounts_for_unreported_reasoning`（:6490）
  - `auto_compact_persists_rollout_entries`（:5103）
  - `terminal_compaction_failure_preserves_usage_and_history`（:1611）
  - `failed_compaction_preserves_history_after_restart`（:1758）
  - `manual_compact_records_durable_and_local_token_usage`（:2009）
  - `auto_compact_emits_context_compaction_items`（:2939）
- `core/src/session/tests.rs`：
  - `recompute_token_usage_uses_session_base_instructions`（:3405）
  - `recompute_token_usage_updates_model_context_window`（:3450）
- `core/src/state/auto_compact_window.rs` tests：`tracks_prefill_and_window_boundaries`（:134）

### 7.4 工具顺序、取消与 truncation

- `core/tests/suite/tool_parallelism.rs`：
  - `native_v2_tool_calls_with_the_same_id_run_in_parallel`（:53）
  - `shell_tools_run_in_parallel`（:90）
  - `mixed_parallel_tools_run_in_parallel`（:142）
  - `tool_results_grouped`（:207；核心顺序用例）
  - `shell_tools_start_before_response_completed_when_stream_delayed`（:266）
- `core/tests/suite/abort_lifecycle.rs`：`abort_lifecycle_finishes_before_terminal_event`（:62；参数化 interrupt/conditional interrupt/hosted sleep/shutdown）
- `core/src/tools/parallel.rs` tests：`tool_path_invalidation_respects_trust_and_namespace`（:694）、`cancellation_before_dispatch_admission_logs_dispatch_only_timing`（:844）、`completed_and_budget_stopped_tools_report_their_own_lifecycle`（:1084）
- `core/src/tools/parallel_observation_tests.rs:20` `cancelled_dispatch_reports_zero_handler_work_even_without_tracing`
- `core/src/tools/registry_tests.rs:1565` 验证 `... seconds\naborted by user` 文本
- `core/tests/suite/agent_mailbox.rs:183` 断言被 mailbox 抢占的 tool output 为 `"aborted before dispatch"`
- `core/tests/suite/network_approval_completion.rs:1057` 断言取消 output 以 `"aborted by user"` 结尾
- `core/src/context_manager/history_tests.rs`：
  - `normalize_adds_missing_output_for_function_call_inserts_output`（:3324）
  - `normalize_adds_missing_output_for_custom_tool_call`（:3070，带 inherited 参数）
  - `normalize_adds_missing_output_for_tool_search_call`（:3437）
  - `for_prompt_assigns_stable_id_to_synthetic_output_without_reordering_history`（:3385）
  - `record_items_truncates_function_call_output_content`（:2866）
  - `record_items_truncates_custom_tool_call_output_content`（:2910）
- `core/src/session/tests.rs:2866` `annotated_history_uses_explicit_model_without_a_step`（参数化 plain/annotated/已有 tool budget/byte policy allowance 期望预算）

### 7.5 Rollout 重建、rollback、fork、revert

- `core/src/session/rollout_reconstruction_tests.rs`：
  - `projected_tool_completions_reconstruct_the_same_context`（:393）
  - `reconstruct_history_rollback_keeps_history_and_metadata_in_sync_for_completed_turns`（:621）
  - `reconstruct_history_rollback_keeps_history_and_metadata_in_sync_for_incomplete_turn`（:732）
  - `reconstruct_history_rollback_skips_non_user_turns_for_history_and_metadata`（:784）
  - `reconstruct_history_rollback_counts_inter_agent_assistant_turns`（:848）
  - `reconstruct_history_rollback_clears_history_and_metadata_when_exceeding_user_turns`（:907）
  - `reconstruct_history_restores_initial_window_from_session_meta`（:1047）
  - `reconstruct_history_prefers_compacted_window_over_session_meta`（:1077）
  - `reconstruct_history_replays_world_state_from_latest_compaction_window`（:1129）
  - `bounded_replay_matches_full_replay_after_empty_turn_compactions`（:1182）
  - `paginated_compaction_does_not_restore_missing_companions_from_older_history`（:1340）
  - `completed_turn_suffix_after_compaction_overrides_resume_metadata`（:1492）
  - `reconstruct_history_legacy_compaction_without_replacement_history_does_not_inject_current_initial_context`（:1627）
  - `reconstruct_history_legacy_compaction_without_replacement_history_clears_later_reference_context_item`（:1692）
- `core/src/thread_rollout_truncation_tests.rs`：
  - `truncates_rollout_after_terminal_canonical_turn_id`（:80）
  - `truncates_rollout_before_terminal_canonical_turn_id`（:100）
  - `truncates_rollout_from_start_before_nth_user_only`（:241）
  - `truncates_rollout_from_start_applies_thread_rollback_markers`（:292）
  - `truncate_rollout_before_turn_id_rejects_rolled_back_turn`（:139）
  - `truncate_rollout_after_turn_id_rejects_in_progress_turn`（:227）
- `core/tests/suite/fork_thread.rs`：
  - `fork_thread_twice_drops_to_first_message`（:177）
  - `prepared_fork_passes_boundary_turn_to_store`（:107）
  - `fork_thread_restores_history_selection_and_preserves_explicit_clear`（:316）
  - `copied_paginated_fork_persists_inherited_history`（:395）
- `thread-store/src/local/revert_thread_tests.rs`：
  - `revert_keeps_thread_id_and_hides_suffix_across_repeated_reverts`（:31）
  - `revert_preserves_legacy_scope_and_resolved_multi_agent_version`（:219）
- `app-server/src/request_processors/thread_listener_shutdown_tests.rs:686` `revert_settles_interrupts_before_replacing_a_runtime`
- `core/src/session/rollout_reconstruction_tests.rs` 末尾还有 `hangup_input_replays_once_and_does_not_create_a_rollback_boundary`（:2009）

### 7.6 可借鉴的测试构造手法

**【源码/推断】**
- **“投影 vs 全量”对照**：`projected_tool_completions_reconstruct_the_same_context` 用 projection 构造与 full rollout 两份输入，断言 `reconstruct_history_from_rollout` 结果相同，适合验证“live 截断/rollout 完整/恢复等价”。
- **请求快照 golden**：大量 `snapshot_request_shape_*` 用例用 mock server 捕获实际发出的 `input`/instructions，断言模型可见顺序、工具 schema、压缩前后内容；适合 v6 的 replacement_history 安装后“下一次请求精确形状”。
- **meta 同步断言**：rollback 测试同时断言 history 和 resume metadata（previous settings、reference context、window、turn attribution）；适合验证 rollback 后“有效历史与带外指针一起回退”。
- **带外 metadata 传播**：`annotated_history_uses_explicit_model_without_a_step` 参数化 metadata 保留/不保留、已有 tool budget、byte policy 的 allowance，适合验证截断预算持久化与 replay 复用。
- **策略参数化**：`AbortOperation`/`ContinueThread`/`BaselineTurnInput`/`RetentionPolicy` 这类 `test_case` 枚举把复杂分支拆成小矩阵；v6 可把“取消点（pre-dispatch/handler/after-output/forced teardown）× 工具类型 × 是否有 pending mail”做成同样的矩阵。
- **顺序可观察性**：tool_parallelism 让多个 shell 并发但断言下一次请求 input 中 call/output 顺序；pending mail compact 测试断言请求 text 顺序。适合对 v6 的“history_sequence 排序 / summary 位置 / 输出 ordinal”做黑盒验证。

---

## 8. 未核验项与边界

- 本机 HEAD `260a94b360` 未与最新 main 对比；`codex-rs` 的部分模型行为（如特定 provider 的 remote compaction v2 协议）没有逐一读 provider 实现。
- `CompactUserMessage` 的 `build_compacted_history` 选择与 `retained_client_items` 的 `RETAINED_MESSAGE_TOKEN_BUDGET = 64_000` 只做了关键路径阅读；`select_retained_items` 的图片/media 预算细节未逐行展开。
- `thread/revert` 的 `replace_rollout_path_if_current` 内部 SQL 语句未展开；只能确认接口语义（CAS，失败清理新文件）及调用方行为。
- 未发现 `ThreadRolledBack` 运行时生产点是基于全仓 `.rs` 文本搜索；不排除某个 feature-gated/远程路径以动态方式产生，但未在源码中见到。
- `thread/revert` 仅支持 paginated；非 paginated 线程使用 legacy fork/truncate 逻辑，不等同于 revert。
- 所有“Guncat 应……”建议均为【推断】，不是 Codex 源码事实；实现前仍需红队与用户确认。


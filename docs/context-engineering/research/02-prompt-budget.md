# Codex 上下文内核与 Token 预算：源码级调研报告

> 源码根：`C:\Users\a1519\Documents\GitHub\codex\codex-rs`（只读）。行号为调研时工作树行号。
> 目标读者：为 HarmonyOS ArkTS Agent 设计 Codex 级上下文内核（Guncat）的工程实现。

---

## 0. 一句话结论

Codex 的上下文内核不是"拼一个 prompt 字符串"，而是 **带外元数据的有序 `ResponseItem` 历史 + 可增量 diff 的 world-state section 模型 + 服务端 usage 为锚、本地字节启发式补齐的 token 账本 + 以"保留 newest suffix"为核心的不变量驱动压缩**。

---

## 1. 模型可见 Prompt 的装配链路

### 1.1 最终请求形态

`Prompt` 是 provider 无关的请求载体，字段：`input: Vec<ResponseItem>`、`tools`、`parallel_tool_calls`、`base_instructions`、`output_schema`、`prompt_cache_ttl` 等。见 `core/src/client_common.rs:27-56`（`Prompt` 定义），`76-81`（`get_formatted_input_for_request` 仅克隆 input 并按模型能力归一化 image detail）。

真正发给 Responses API 前，`client.rs` 在 **input 头部拼接 prefix**：

- `core/src/client.rs:1439-1479`：构造 `request_ids`（稳定 ID 分配器），按顺序把 `AdditionalTools`（Responses Lite）和 `BaseInstructionsFragment` 插入 `input[0..0]`。
- `core/src/client.rs:1470-1477`：base instructions 用 `BaseInstructionsFragment` 渲染成 role=`developer`、content kind=`model.base_instructions` 的消息，且 ID 由**内容哈希**生成（`request_ids.id_by_content("msg", base_instructions.text.as_bytes())`）。
- `core/src/client.rs:1480-1483`：非 responses-lite 时清除每个 item 的 content-level attribution metadata（仅 RLite 支持）。
- `core/src/client.rs:1564-1567`：`prompt_cache_key` 与 `prompt_cache_options`（TTL）随请求发送。

因此模型可见顺序是：**`[工具声明, base instructions] + 历史 items`**；base instructions 不是 history 里的普通消息，而是每次请求按当前 model 重新渲染、稳定 ID 的 prefix。

### 1.2 History 与 envelope

`ContextManager`（`core/src/context_manager/history.rs`）保存 `Vec<ResponseItemEnvelope>`。`ResponseItemEnvelope` 除 `ResponseItem` 外，携带 `CodexHarnessMetadata`（采样序号、保留标记、音频转写、截断预算等）。所有"模型不可见但必须跨压缩/恢复保留"的信息都在 envelope metadata 里，不进入模型上下文。

`for_prompt_annotated`（`history.rs:970-987`）是模型可见投影的统一出口：
1. `normalize_history(input_modalities)`；
2. `replace_unresolvable_media_files`；
3. `project_file_audio_for_prompt`；
4. 返回带 metadata 的 envelopes。

`normalize_history`（`history.rs:1444-1464`）强制三条不变量：
- 每个 function/custom/search call 必须有 output；缺失时合成 `"aborted"` output；
- 每个 output 必须有对应 call（命名 external tool output 例外），否则删除；
- 按模型输入模态剥离不支持的 image/audio，替换为文本占位。

### 1.3 Base instructions

- `core/src/context/base_instructions.rs:10-34`：`BaseInstructionsFragment`，`KIND = "model.base_instructions"`，role=`developer`，无 marker；`text_from_item` 只识别带 harness 分类的专用 base item，包含显式空 base。
- `core/src/context_manager/history.rs:1084-1107`：`estimate_token_count_with_base_instructions` 避免重复计数：若历史已有 `AdditionalTools` 或已记录 base instructions item，则 base 计 0，否则按 `approx_token_count(base.text)` 计入。
- 增量工具窗口（incremental-tools）会走"base 在 history 中"路径：`compact_remote_v2_attempt.rs:102-110` 当 `tools_in_history` 时把发给 compactor 的 base instructions 设为空串，因为声明已由 history 携带。

### 1.4 World state：可 diff 的上下文 section

核心抽象在 `core/src/context/world_state/mod.rs`：

- `WorldStateUpdate { placement: Placement, content }`，`Placement ∈ {Prefix, Standalone, Mergeable}`（`mod.rs:94-107`）。
- `Prefix`：初始上下文最前面单独 item；`Standalone`：独立 item，不与其他 fragment 合并；`Mergeable`：同角色连续 fragment 可合并进一条消息。
- 每个 section 实现 `WorldStateSection` trait（`mod.rs:417-476`）：稳定 `ID`、`Snapshot`（不可为 null）、`render_diff(previous, retained) -> (Option<Snapshot>, Vec<WorldStateUpdate>)`，以及 legacy/retained fragment 匹配器。
- `render_full`（`mod.rs:1043-1048`）从 `Absent` 渲染全量；`render_history_diff`（`mod.rs:1050-1096`）优先用持久化 snapshot，缺失时回退扫描 retained history 中的旧 fragment。
- `WorldStateSnapshot` 用 RFC 7386 JSON merge patch 推进（`mod.rs:743-778`），null 表示删除；`DEFERRED_VALUES` 是私有恢复数据，不进入 comparison state（`mod.rs:690-696`）。
- `DeferredWorldState`（`mod.rs:533-626`）：`AdditionalContextGetter` feature 开启时，未列出的 section 可被移出 prompt，只保留 key 索引，模型需要时再通过工具取回完整值。

装配： 
- `Session::assemble_initial_context`（`core/src/session/mod.rs:5889-6160`）是初始/压缩后上下文的总装器：聚合 developer sections、contextual user sections、standalone items、token budget context；对 `ModelSwitchInstructions` 插入 developer 最前；对 `MULTI_AGENT_MODE` 延迟到 usage hint 后；对 managed developer instructions 单独成条；最后把 `prefix` 与普通 items 分开并打 `turn_id`。
- `merge_world_state_updates`（`core/src/context_manager/updates.rs:20-47`）：只在 `Mergeable` 且同 role 时合并；遇到显式 `ResponseItem` 或 `Standalone` 先 flush，保证不跨显式 item 移动上下文。

### 1.5 稳态每步如何只追加 diff

- `record_step_world_state_if_changed`（`core/src/session/mod.rs:4761-4784`）每步渲染 world state，若 `render_step_world_state` 产生非空 updates，就 `record_conversation_items` 追加到 history 尾部，再把新 snapshot 设为 baseline 并持久化 `WorldStateItem`（full 或 merge patch）。
- `render_step_world_state`（`history.rs:748-761`）对 baseline 做 history diff，并 `retain_input_context(previous)` 保留当前输入上下文。
- `record_step_context`（`session/mod.rs:6327-6366`）首次发布走 `try_publish_initial_context`（`6371-6414`）：抢 `initial_context_publication` permit，只有赢家追加 prefix/初始上下文，避免并发重复。

### 1.6 Pending / unsampled input 的顺序

- 采样进度由 `SamplingProgress` 管（`core/src/context_manager/sampling.rs`）：`history_sequence` 单调分配，`sampled_through_sequence` 表示"正常推理已送达"，compaction/replay **不**推进它。
- `compact_pending_input.rs`：
  - `pending_mail_sequence`（`11-20`）：找第一个 `history_sequence > sampled_through` 的 `AgentMessage`。
  - `is_retained_pending_mail`（`22-31`）：保留未采样 agent mail，且单条 `<= MAX_RETAINED_AGENT_MESSAGE_TOKENS = 10_000`（`compact_pending_input.rs:10`）。
  - `insert_summary`（`33-43`）：summary 插入到 pending mail 之前，从而顺序为 **summary → pending/unsampled input → 后续 caller input**。
- `is_retained_tool_output`（`core/src/compact_retained_tool_outputs.rs:5-16`）：独立保留的工具输出需 `retain_across_windows.unwrap_or(client_authored)` 且 `call_id=None, name=Some(_)` 的 `FunctionCallOutput`。

---

## 2. 前缀稳定与缓存友好设计

### 2.1 三个层次的稳定 ID

1. **请求级 prefix ID（内容寻址）**：`client.rs:1440` 的 `request_ids.id_by_content(prefix, bytes)`。相同 base instructions / tools 内容得到相同 ID，改一个字节才换 ID。
2. **历史 item ID**：`Session::assign_missing_response_item_id`（`session/mod.rs:700-718` 一带）只给缺失 ID 的 item 分配，已持久化 ID 不变；fresh context 只给"本次新渲染、无 `history_sequence`"的 item 分配 prefix ID（`session/mod.rs:5680-5690`）。
3. **合成 output 的确定性 UUID**：`core/src/context_manager/normalize.rs:16` 固定 `SYNTHETIC_OUTPUT_ID_NAMESPACE`，`synthetic_output_id`（`177-190`）用 `Uuid::new_v5(namespace, "{prefix}:{source_item_id}")`。注释明确：normalize 可能反复执行但不持久化，namespace 与格式必须跨重试/恢复稳定，否则 prompt cache 失效。

### 2.2 Prompt cache key

- `PromptCacheKey` 策略（`core/src/client.rs:879-912`）：`SessionDerived`（默认，按 session/thread 派生）、`Custom`、`Omit`；provider 不支持时可不发。
- `prompt_cache_ttl` 从 turn context 透传到 `Prompt`（`client_common.rs:46`），请求时转成 `PromptCacheOptions`（`client.rs:1565-1567`）。
- WebSocket continuation 的缓存由 `ModelClientSession` 持有，turn 作用域复用（`turn.rs:600` 注释）； compaction 重试遇到 audio retry 会 `discard_websocket_continuation("audio_retry")`（`compact_remote_v2_attempt.rs:326-328`），避免错误前缀污染。

### 2.3 World state 的缓存友好

- `WorldStateHash`（`world_state/mod.rs:478-517`）：对 fragment 的 role + 文本做 SHA1；文本 hash 前 `replace("\r\n", "\n")` 归一化；非文本 content 用长度前缀 + JSON bytes；并带版本标签 `codex-world-state-fragment-v1/v2`。用途是稳定指纹/去重。
- Section 增量 diff 让未变化 section 不产生新消息；`WorldStateSnapshot::merge_patch_from` 只写变化键。
- `Placement::Mergeable` 把同 role 相邻 fragment 合并，减少 item 数和边界扰动。

### 2.4 对 Guncat 的硬约束

- **不要每轮重建整段 system/context 字符串再替换**：一旦前缀字节变化，后续全部 cache miss。必须像 Codex 一样把稳定内容（base/tools/世界状态）做成前缀，变化内容追加在后。
- **所有合成/派生 item 的 ID 必须可复现**：用内容哈希或固定 namespace UUIDv5；不要在 normalize 阶段用随机 UUID。
- **压缩后重建上下文要尽量复用旧 prefix item**：`build_compaction_replacement_history`（`compact.rs:94-109`）的顺序是 `prefix + (retained history with context inserted before last real user/summary)`；prefix 由当前 world state 重新渲染，但角色/顺序稳定。

---

## 3. Token 估算：文本、图片、音频、工具输出

### 3.1 总原则

`history.rs:1073-1074` 注释：**coarse lower bound, not tokenizer-accurate**。估算单位是"模型可见字节"，再按 4 bytes/token 向上取整；transport ID、metadata、外层 JSON escaping 不计入。

入口：
- `estimate_item_token_count(item)` / `estimate_item_token_count_with_audio(item, durations)`（`history.rs:1572-1586`）→ `estimate_response_item_model_visible_bytes` → `approx_tokens_from_byte_count_i64`。
- `estimate_response_item_model_visible_bytes`（`history.rs:1611-1731`）按 `ResponseItem` 变体分项计算。

### 3.2 文本

`text_bytes(text) = text.len()`（`history.rs:1733-1735`），即 UTF-8 字节数。

### 3.3 图片

`estimate_image_reference_bytes`（`history.rs:1792-1810`）：
- inline 且非 original：固定 `RESIZED_IMAGE_BYTES_ESTIMATE = 7373` 字节（约 1844 tokens，`history.rs:1589-1590`）。
- inline + `detail=original`：解码 data URL，读真实宽高，按 32px patch 计算 `ceil(w/32)*ceil(h/32)`，上限 `ORIGINAL_IMAGE_MAX_PATCHES = 10_000`（`history.rs:1591-1600, 1749-1779`），再 `approx_bytes_for_tokens(patches)`。带 32 项 LRU 缓存，key 为图片 URL SHA1（`1601-1609, 1750-1758`）。
- file image + original：有 `prepared_file_image_dimensions` 时按真实尺寸；否则按最大 10,000 patches；非 original 固定 7373 字节。
- 图片生成结果 `ImageGenerationCall` 非空 result 也按 7373 字节（`history.rs:1709-1717`）。

### 3.4 音频

`estimate_audio_reference_bytes`（`history.rs:1812-1821`）：
- inline：`codex_utils_audio::estimate_inline_audio_context_tokens(audio_url)`；
- file：`FileAudioDurations::tokens(file_id)`；
- 再转成 bytes（`approx_bytes_for_tokens`）统一入账。

工具输出里的音频由 `estimate_tool_audio_tokens` 参与截断（`history.rs:920-925`）。

### 3.5 工具调用/输出

`estimate_response_item_model_visible_bytes`（`history.rs:1672-1703`）：
- `FunctionCall`/`CustomToolCall`：`name + namespace(默认 `DEFAULT_FUNCTION_NAMESPACE`) + arguments/input` 字节。
- `FunctionCallOutput`：`estimate_function_output_bytes(body) + call_id + name + namespace`；body 为纯文本则直接字节，为 content items 则 text/image/audio/encrypted 分项。
- `AdditionalTools`/`ToolSearchCall`/`ToolSearchOutput`/`LocalShellCall`/`WebSearchCall`：按序列化 JSON 字节（`json_content_bytes`，`1737-1742`）。
- `AgentMessage`：author + recipient + 文本；加密内容按 `encrypted_len * 9 / 16`（`1557-1559`）。
- `Reasoning` 只在有 `encrypted_content` 时按 `estimate_reasoning_length` 计；明文 reasoning 计 0（不重放）。
- `Compaction`/`ContextCompaction` 按 `estimate_compaction_content_length(encrypted_len)`；空加密计 0。

### 3.6 账本如何把"服务端真值"和"本地估算"拼起来

`ContextManager::total_token_usage_for_compaction(use_file_image_dimensions)`（`history.rs:1402-1420`）：

```
last_tokens = token_info.last_token_usage.total_tokens   (最近一次 response.completed 的服务端 usage)
unreported = estimated_tokens_since_last_usage(...)        (boundary 之后新增 items 的本地估算)
if last_usage_includes_reasoning == true: last_tokens + unreported
else: last_tokens + non_last_reasoning_tokens + unreported
```

- `estimated_tokens_since_last_usage`（`history.rs:1422-1440`）只估算 `last_server_reported_usage_item_count` 之后的 items；若启用 `FileImageTokenAccounting`，传 `prepared_file_image_dimensions` 精确估 file image。
- `update_token_info`（`history.rs:1323-1349`）收到服务端 usage 后，把 boundary 设为"本次覆盖的 item 数"，后续只补增量，避免整段历史重复估算。
- `set_token_info_with_boundary`（`history.rs:706-713`）安装压缩后重算的 usage。
- `recompute_token_usage`（`core/src/session/mod.rs:6712-6747`）压缩后重算：有 base instructions 时用 `estimate_token_count_with_base_instructions`，否则只算 items；随后 `set_token_info_with_boundary(info, raw_items().len())`。
- `set_token_usage_full(context_window)`（`history.rs:786-792`）用于把账本顶到窗口上限（如恢复/特殊场景）。

### 3.7 工具输出截断（per-item）

- 录制时：`record_item_with_metadata`（`history.rs:902-947`）对 `FunctionCallOutput`/`CustomToolCallOutput`，若 metadata 未标记 `tool_audio_budget_applied`，则用 `with_serialization_allowance(policy)` 调 `truncate_function_output_payload(output, policy, estimate_tool_audio_tokens)`。即**序列化余量**要加回预算。
- `history_truncation_token_limit`（metadata）是 per-tool 覆盖：`history.rs:920-924`；`tools/context.rs:233`、`tools/registry.rs:334-345`、`tools/code_mode/delegate.rs:476-581` 会在工具结果预算/音频预算已由 producer 处理时写入该字段。
- `with_serialization_allowance` 和 `truncate_function_output_payload` 定义在 `codex_utils_output_truncation` crate（建议 Guncat 单独实现等价物：文本按 token 截断并保留序列化开销）。

---

## 4. 预算与阈值全表

### 4.1 模型/窗口级

| 名称 | 来源/默认值 | 语义 |
|---|---|---|
| `resolved_context_window` | `ModelInfo.context_window.or(max_context_window)`，`protocol/src/openai_models.rs:616-618` | 模型原始窗口 |
| `effective_context_window_percent` | 默认 **95**，`openai_models.rs:410-412, 512-513` | 有效窗口比例 |
| `usable_context_window` | `resolved * percent / 100`，`openai_models.rs:621-625` | 推理可用窗口 |
| `auto_compact_token_limit()` | `min(config_limit, resolved*9/10)`；无 config 时取 90%，`openai_models.rs:627-636` | 自动压缩 token 阈值 |
| `full_context_window_limit` | `resolved * effective_percent / 100`，`core/src/session/context_window.rs:147-149` | 硬上限（与 auto-compact scope 无关） |

### 4.2 Auto-compact scope

`core/src/session/context_window.rs:120-145`：
- `AutoCompactTokenLimitScope::Total`：scope tokens = 全 active context；scope limit = `model_info.auto_compact_token_limit()`。
- `BodyAfterPrefix`：scope tokens = `active_context_tokens - window.prefill_input_tokens`；scope limit = `config.model_auto_compact_token_limit.or(model_info.auto_compact_token_limit())`；baseline 缺失时用整个 active。

### 4.3 Fallback buffer

`context_window.rs:153-165`：
- `auto_compact_fallback_buffer_tokens = token_budget.fallback_buffer_tokens()`，无 token budget 时为 0。
- `buffered_auto_compact_limit = scope_limit + fallback_buffer`（饱和加）。
- `token_limit_reached = scope_tokens >= buffered_limit || full_window_reached`。
- `base_window_tokens_remaining = min(scope_limit - scope_tokens, full_limit - active_tokens)`，用于 token-budget reminder。
- 只有配置了 fallback prompt 才保留 buffer（`token_budget.as_ref().map_or(0, ...)`）。

### 4.4 Post-turn 阈值

`context_window.rs:167-178`：`turn_end_compaction_threshold_reached = post_turn_percent > 0 && (token_limit_reached || active_tokens*100 >= full_limit*post_turn_percent)`。
`model_post_turn_compact_threshold_percent` 默认 0（禁用），校验 0..=100（`config/mod.rs:3691-3695, 5006-5008`）。

### 4.5 Async 后台压缩阈值

`core/src/session/async_compaction.rs:76-91`：
- `enabled`：feature `AsyncCompaction` + 允许自动压缩 + （root-only 时排除非 root）+ 未开 `TokenBudget` + provider `RemoteCompactionSupport::V2`。
- 启动条件：`!token_limit_reached`、非（post-turn 且 turn_end 阈值已达）、`active_context_tokens * 100 >= resolved_context_window * async_compaction_threshold_percent`。**注意分母是 full resolved window，不是 usable/effective 窗口**（`async_compaction.rs:83-88`）。默认 **65%**（`DEFAULT_ASYNC_COMPACTION_THRESHOLD_PERCENT`，`config/mod.rs:262`），合法 1..=100。
- 还有 `work_budget().is_exhausted()` 保护；PreTurn 必须已有 `turn_state`（backend model pin）才启动（`async_compaction.rs:71-74`）。

### 4.6 Pending input 预留

`run_turn`（`core/src/session/turn.rs:317-330`）：只对**文本**估算 `pending_tokens = approx_tokens_from_byte_count(sum(text.len()))`；不准备附件、不加入待摘要历史。TokenBudget 模式为 0（reset 丢弃历史）。

`ContextWindowTokenStatus::input_reaches_limit`（`context_window.rs:54-81`）：
- `full_window_reached = active + tokens >= full_limit`
- policy：
  - `Ignore`：false；
  - `FullWindowOnly`：只看 full；
  - `FullWindowAndScope { buffered_limit }`：`full_reached || (!skip_scope && scope_tokens + tokens >= buffered_limit)`。
- `skip_scope = already_compacted && tokens >= scope_limit`：二次压缩无法让超大 pending 文本变小。
- `can_compact_for_input`（`context_window.rs:181-197`）：history 非空且自上次 usage 以来没有 developer message / `proposed_plan` output。避免 prompt 估算把"本轮刚注入的指令"提前 summarize 掉。

`run_pre_sampling_compact`（`turn.rs:1774-1803`）：pending 文本会触发 `CompactionFallback::BeforeInput(pending_tokens)`；`token_limit_reached` 触发 `Foreground`；否则 `Skip`。有 async candidate 时即使 fallback Skip 也跑。

### 4.7 Compaction 请求本身的预算

- `RETAINED_MESSAGE_TOKEN_BUDGET = 64_000`（`compact_remote_v2.rs:101`）：V2 压缩后保留的实时历史预算。
- `COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`（`compact.rs:73`）：本地压缩用户消息预算。
- `MAX_RETAINED_AGENT_MESSAGE_TOKENS = 10_000`（`compact_pending_input.rs:10`）：单条未采样 agent mail 上限。
- compactor 输入前会先 `trim_function_call_history_to_fit_context_window`（`compact_remote_v2_attempt.rs:112-119`，背景路径用 `model_info.usable_context_window()` 在 `capture_background_input` `391-397`），即截断 function 输出以塞进窗口。

### 4.8 Token budget 子系统（实验特性）

`core/src/session/token_budget.rs`：
- `resolve_token_budget`（`84-136`）：模型默认 `ModelTokenBudgetConfig` 与用户配置合并；`use_model_defaults=false` 时只用用户配置；`use_history_notes_extension && harness_v1` 时强制 `context_window_as_tool_output=true`；非法模型默认回退用户配置。
- `maybe_record`（`172-238`）：
  - `base_window_tokens_remaining <= reminder_threshold_tokens` 且本窗口未提醒过 → 注入 `TokenBudgetReminder`（`{n_remaining}` 模板）。
  - `allow_auto_compact_fallback && remaining == 0` 且有 `auto_compact_fallback_prompt` 且本窗口未触发 → 注入 `AutoCompactFallbackPrompt`。
- 触发一次性由 `SessionState::claim_token_budget_reminder/claim_auto_compact_fallback` 保证（`state/session.rs:374-379`）。

---

## 5. 压缩：保留、重建、媒体

### 5.1 V2 远端压缩的请求构造

`core/src/compact_remote_v2_attempt.rs`：
- Foreground：克隆历史 → `trim_function_call_history_to_fit_context_window` → `for_prompt_annotated` → `executed_tool_calls.attach_to_compaction_prompt`（`95-151`）。
- `base_instructions`：若 `tools_in_history`（incremental tools 且 history 有 `AdditionalTools`），设为空串，否则 `sess.get_prompt_base_instructions()`（`102-110`）。
- 构造 `Prompt`（`220-241`）：`parallel_tool_calls: true`；tools 若在历史中则只带 web search spec；`output_schema` 除已知 legacy 压缩模型外保留 `final_output_json_schema` 以保 cached output-format prefix；`prompt_cache_ttl` 透传。
- 循环里每轮把 `ResponseItem::CompactionTrigger {}` push 到 input 尾部发请求；收到输出后 pop，trigger 不进 checkpoint（`270-335`）。
- `collect_compaction_output`（`compact_remote_v2.rs:437-582`）要求恰好一个 `ResponseItem::Compaction`；0 或多个都是 Fatal；流结束没有 `response.completed` 则报错。
- 音频被拒时可重试：`retry_compaction` / `project_compaction_audio`（`compact_remote_v2_attempt.rs:313-355`），并丢弃 WebSocket continuation。

### 5.2 保留选择算法 `select_retained_items`

`core/src/compact_remote_v2.rs:774-920`，核心不变量：**显式 pin 整条保留；其余按 newest-first 花预算；最后按原顺序输出**。

1. 第一遍：所有 `is_pinned && has_explicit_retention_pin && should_retain` 的 group 无条件保留。
2. 第二遍：从 newest 到 oldest，预算 `remaining=max_tokens`：
   - `charge_full_item = is_pinned || is_client_authored_developer_message`；这类 item 媒体也收费，且不能截断文本（走整条估算）。
   - `has_budgeted_image`（`CompactionImageBudget` 开启且有图）或 `has_file_audio` → 必须按媒体边界截断。
   - token 计费：
     - 有 tool_call group：`group.estimated_token_count(audio_durations)`；
     - 否则 `source_tokens + notice_tokens`；普通 item `source_tokens = content_tokens.max(1)`，notice 至少 1。
   - 放得下：整条保留并扣预算。
   - 放不下：
     - `is_retained_tool_output` 或 pinned 非消息结构化 item：**break**（结构化必须整条，且不回填更旧消息）。
     - 否则若 `remaining > notice_tokens`：对文本做截断；媒体边界时调 `media::truncate_message_to_token_budget`；截断后若仍超预算，再按差额二次截断；成功后 `remaining=0`。
     - 媒体边界截断失败则 `remaining=0`（**不回填更旧消息**，防空洞）。
3. `active.retain(&prompt_input, &mut selected)`：把当前活跃输入上下文从已选项中排除/按规则保留（`ActiveInputContext`）。

保留资格 `is_retained_for_remote_compaction_v2`（`compact_remote_v2.rs:669-718`）：
- `should_retain_client_item`：metadata `retain_across_windows` 显式优先；否则 feature `RetainClientDeveloperMessages`（client-authored developer）/ `RetainClientToolOutputs`（standalone tool output）。
- `AgentMessage`：保留非 descendant-progress、非 completion；guardian quoted reply 特殊保留；且 `<= 10_000` tokens。
- 普通 `Message`：仅 role=user 且能解析为 `UserMessage` 或 `HookPrompt`。

### 5.3 媒体保留与截断

`core/src/compact_remote_v2_media.rs`：
- `content_item_token_count`（`17-40`）：文本 `approx_token_count`；图片在 `RetainedImageBudget::Disabled` 时计 0，启用时按 `estimate_image_reference_bytes`；file audio 按时长 tokens；inline audio 计 0。
- `media_range`（`60-75`）：媒体与其相邻 harness 开/闭标签是一个原子区间。
- `trailing_media_start`（`46-58`）：从尾部找"媒体 + 标签"整体。
- `truncate_message_to_token_budget`（`78-131`）：**保留 newest suffix**。循环从尾部取：媒体区间必须整体放得下，否则 break；文本超预算则 `truncate_text(..., Tokens(remaining))` 后停止；最后 reverse 恢复原序。
- 保留后调用 `retain_referenced_audio_transcripts`，并按丢弃的 inline audio 数裁剪 `metadata.inline_audio_transcripts`（位置对齐），`mark_retained_sources_incomplete()`。

`compact_remote_v2_media_budget_tests.rs` 关键边界：
- 图片-only 边界原子性：图+1 token 可同时留图与最新消息；正好图 tokens 时图被丢，且不回填更旧文本（`image_only_boundary_is_atomic_and_does_not_backfill_older_messages`，`60-89`）。
- file audio 无论 image budget 是否启用都收费且原子（`103-167`）。
- 保留的 inline clip 对应 transcript 也必须保留（`169-238`）。
- file audio cutoff 后不回填更旧未收费媒体（`240-302`）。
- 旧媒体必须"开标签+媒体+闭标签"整体保留或整体丢弃（`304-367`）。
- 截断后 `content_item_kinds` 与 content 同步切片（`369-429`）。
- 文本-only / client developer 行为与旧路径一致（`432-472`）。

### 5.4 重建顺序

`build_v2_compacted_history`（`compact_remote_v2.rs:584-632`）：
1. `prompt_input` + metadata → envelopes；
2. 选 retained（含 pending mail）；
3. `active.retain`；
4. 统计 `retained_image_count`（用于 analytics）；
5. 构造 compaction checkpoint envelope（必要时标 `compaction_without_file_error_sources`）；
6. `insert_summary` 把 summary 放到 pending mail 之前。

`build_compaction_replacement_history`（`compact.rs:94-109`）→ `assemble_compaction_history`（`111-120`）：
- `insert_initial_context_before_last_real_user_or_summary(compacted_history, context)`：把普通 world-state context 插到"最后一条真实 user/summary"之前，保证模型先看到上下文再看到最新用户消息。
- `prefix` 放最前。

`insert_initial_context_before_last_real_user_or_summary` 的精确逻辑见 `compact.rs:704-753`（含对 summary、user/agent message、tool output 等边界处理）。

### 5.5 安装与 prefix 复用

`core/src/compact_remote_v2_installation.rs`：
- 有 background candidate 时走 `CompactedHistoryInstallation::Prefix`（`245-278`）：用 candidate 的 `prefix`（`generation/len/auth_owner`）和 `cutoff_world_state` 重建初始上下文；`PrefixCompactionInstallation` 在 `session/compaction_replacement.rs:20-117` 校验 prefix 仍匹配当前 history，不匹配则拒绝安装（返回 false）。
- 安装后若 `!status.token_limit_reached && !input_overflow` 返回；否则允许一次 foreground fallback（`48-73`）。
- `compaction_model_hash` / `reviewer_compaction_hash` 写入 checkpoint metadata（`installation.rs:305-309`），用于后续模型切换兼容性。
- 每次安装后 `recompute_token_usage`（`installation.rs:332`）。

### 5.6 本地/旧压缩路径

`core/src/compact.rs:171-498`：本地 summarizer 用 `SUMMARIZATION_PROMPT`/`SUMMARY_PREFIX`（`codex_prompts`），收集 user messages（单条最多 20k tokens），生成 summary 后同样走 `build_compaction_replacement_history`。`auto_summarization_enabled = auto_compaction_enabled && !Feature::TokenBudget`（`turn.rs:307-310`），TokenBudget 模式直接 reset 而非总结。

---

## 6. Usage 校准与成本遥测

### 6.1 服务端 usage 是主锚

- `record_observed_response_completed`（`core/src/session/mod.rs:6543-6685`）：把 `response.completed` 的 `TokenUsage` 写入 `state.history.update_token_info_from_usage(...)`，同时处理 `auto_compact_window` prefill、`TokenUsageInfo` 增量合并。
- `update_token_info`（`history.rs:1323-1349`）：`TokenUsageInfo::new_or_append` 合并历史累计，并 `set_token_info_with_boundary(..., covered_item_count)`。
- `last_usage_includes_reasoning` 决定是否额外补非最后 reasoning tokens（`history.rs:1411-1419`）。

### 6.2 压缩请求的 usage 也计费

`collect_compaction_output`（`compact_remote_v2.rs:437-582`）：
- Foreground completed：`record_observed_response_completed(...)`，随后 `record_rollout_budget_usage`。
- Background completed：只 `forward_guardian_usage`（不推进前台采样 usage），但仍 `record_rollout_budget_usage`。
- Incomplete：foreground 走 `record_incomplete_response_usage` + `send_token_count_event`；background 走 `forward_guardian_usage` + `record_rollout_budget_usage`。
- 安装后 analytics：`compaction_summary_tokens = output_tokens`、`cached_input_tokens`、`cache_write_input_tokens`、`retained_image_count`（`compact_remote_v2_installation.rs:321-330`）。

### 6.3 Prompt cache 命中观测

`TokenUsage` 带 `cached_input_tokens` / `cache_write_input_tokens`；`session/mod.rs:6731-6732` 附近有显式记录点；`client_tests.rs` 有针对 cache 字段的断言。建议 Guncat 把"命中率 = cached_input_tokens / input_tokens"作为核心指标。

### 6.4 其他遥测

- `CompactionAnalyticsDetails`（`compact.rs:515-521`）：`active_context_tokens_before`、`retained_image_count`、`compaction_summary_tokens`、`cached_input_tokens`、`cache_write_input_tokens`。
- `AdditionalContextKeyEvent`（`world_state/mod.rs:591-613`）：记录每个 key 是否被 defer、是否 listed、getter 开关、提交字节数。
- `turn.rs:887-900` 的 trace：active tokens、scope tokens/limit、scope 类型、window prefill、full limit/reached、token_limit_reached、是否有 pending input。
- `POST_SAMPLING_TOKEN_ESTIMATE_TARGET`（`turn.rs:133`）可输出本地估算 vs 服务端 usage，方便校准。

---

## 7. 关键测试入口（Guncat 可对照移植）

| 主题 | 测试文件 |
|---|---|
| 媒体预算/原子边界 | `core/src/compact_remote_v2_media_budget_tests.rs`（全文 472 行） |
| V2 保留/截断/顺序 | `core/src/compact_remote_v2.rs` tests：`active_context_stays_between_repeated_user_ids_and_before_pending_mail`（1101）、`build_v2_compacted_history_filters_to_installed_retention_shape`（1166）、`retained_history_truncation_keeps_newest_messages_first`（1410）、`retained_history_truncation_preserves_images_and_truncates_later_text_parts`（1446）、`retained_history_truncation_charges_image_only_messages`（1566）、`retained_history_truncation_drops_image_only_messages_after_budget_is_spent`（1594） |
| world state 合并 | `core/src/context_manager/updates_tests.rs`；`core/tests/suite/scenarios_world_state_prefix_tests.rs` |
| token budget | `core/tests/suite/token_budget.rs`（含 fallback buffer、模型默认、hook 生命周期） |
| 压缩远端 | `core/tests/suite/compact_remote.rs`、`compact_remote_trimming.rs`；`core/tests/suite/compact.rs`（scope、post-turn、model switch 等大量用例） |
| 归一化/稳定 ID | `core/src/context_manager/history_tests.rs:3385`（`for_prompt_assigns_stable_id_to_synthetic_output_without_reordering_history`） |
| 估算 | `history_tests.rs:2066`（base instructions 计入）、`2090`（只计一次） |
| 前缀缓存 | `core/tests/suite/snapshots/*world_state_prefix*`；`core/src/client_tests.rs` cache key 相关 |

---

## 8. Guncat 设计约束清单（可直接落地）

1. **数据模型**：历史条目 = `{item, metadata}` 双层；metadata 永不进 prompt，但必须持久化。至少包含：`history_sequence`、`sampled_through_sequence`、`client_authored`、`retain_across_windows`、`retained_source/incomplete`、`inline/file audio transcripts`、`history_truncation_token_limit`、`prepared_file_image_dimensions`。
2. **Prompt 装配**：固定前缀 `[tools, base_instructions]` + 历史；base/tools 用内容寻址 ID；变化内容只追加。禁止整串重建替换。
3. **World state**：实现 `Section{ID, Snapshot, render_diff}`；`Placement{Prefix, Standalone, Mergeable}`；snapshot 用 merge patch 持久化；角色变化/standalone/显式 item 处 flush 合并缓冲。
4. **Token 账本**：服务端 usage 存 `last_usage + boundary_item_count`；本地只估 boundary 后增量；`last_usage_includes_reasoning` 语义要复刻；压缩后必须重算并重置 boundary。
5. **估算口径**：4 bytes/token 向上取整；图片默认固定字节、original 按 32px patch（上限 10k）；音频按时长/内联专用估算；工具输出按 body + call_id/name/namespace；JSON 工具参数按序列化字节；reasoning 明文不计。
6. **预算**：同时维护 `active_context_tokens`、`scope_tokens`、`full_window_limit`、`base_window_remaining`；默认参数建议对齐：effective 95%、auto compact 90% 封顶、async 65%（full window）、fallback buffer 仅在有 fallback prompt 时启用、post-turn 默认关闭。
7. **Pending input**：文本 token 预留；`CanCompactForInput` 防止把刚注入的 developer 指令提前摘要；pending 顺序必须 `summary -> unsampled -> subsequent`；二次压缩遇到超大 pending 不重复触发 scope 判断。
8. **压缩保留**：显式 pin 整留；其余 newest-first；结构化 tool output 不截断、放不下就 break 且不回填；媒体原子区间；截断后 metadata/annotations 同步；保留 suffix，不保留 prefix。
9. **媒体**：`CompactionImageBudget` 可开关；关闭时图片 0 成本，开启时图片计入预算；file audio 永远计费且原子；inline audio 成本 0 但 transcript 位置必须对齐。
10. **缓存**：稳定 UUIDv5 合成 ID；压缩/重试不换 ID；prompt cache key session 派生；audio 重试等改前缀操作要丢弃 continuation。
11. **遥测**：记录 compaction 前后 token、summary tokens、cache read/write、retained image count、scope 类型、估算 vs 服务端口径差。
12. **测试先行**：至少移植第 7 节列出的边界用例，尤其是"图片原子不回填""newest-first""pending mail 顺序""合成 ID 稳定""base 只计一次""media labels 同步"。

---

## 9. 风险/待确认

- 本报告基于当前工作树，行号随上游变动；落地时应以对应 commit 为准。
- `approx_token_count`/`truncate_text`/`with_serialization_allowance` 的精确实现位于 `codex_utils_output_truncation`、`codex_utils_audio`，本次未逐行展开；Guncat 实现前建议补读这两个 crate。
- `guardian-context`、`history` crate 的 retained context/reconciliation 与压缩交互较深，本文只覆盖与 prompt/budget 直接相关部分。

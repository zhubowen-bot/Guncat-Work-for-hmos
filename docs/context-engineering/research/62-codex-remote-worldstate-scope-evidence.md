# 62 — Codex remote compaction / WorldState / rollout 分页 / legacy rollback / 多模态与截断源码取证（对 v7.4 §11.8 范围声明的判断）

时间：2026-12-31 UTC
取证根：`C:/Users/a1519/Documents/GitHub/codex/codex-rs`，`git rev-parse --short HEAD = 260a94b360`（只读本机 checkout；不宣称核验最新 main）。
对照规范：`docs/context-engineering/design/32-lean-v6-precise-architecture-v62.md`（v7.4）§0、§6、§5、§11.8（:14、:272、:257、:379）。
前序证据：`research/44-codex-turn-tools-revert-evidence.md`、`research/46-v6-corrections-from-codex44.md`、`research/63-guncat-context-callchain-evidence.md`；本文只补 remote/WorldState/pagination/legacy rollback/多模态与截断，不重复 44 的 turn/tool/revert 全量取证。
写入边界：本文件是本轮唯一写入；未改其他文件、未构建、未提交、未修改 Codex 或 Guncat 源码。

标注约定：
- **【源码】** 本机 checkout 中可直接引用的实现、注释、常量，均给 `文件:行号`。
- **【推断】** 由源码结构或 v7.4/Guncat 对照推出的工程判断，不代表 Codex 作者或 v7.4 作者明示意图。
- 行号均为本机 HEAD `260a94b360`；与旧报告/最新 main 可能漂移。

---

## 0. 结论速览（先看 12 条）

1. **【源码】Remote V2 不是“服务器直接返回 replacement history”。** 只有 provider capability 为 `RemoteCompactionSupport::V2`（默认 OpenAI 或 Azure Responses）才走 remote；请求在普通 Responses 输入末尾临时追加 `ResponseItem::CompactionTrigger {}`（仅请求控制，不持久），并携带 `request_kind="compaction"` 的 turn metadata；服务端在恰好一个 `ResponseItem::Compaction { encrypted_content }`（opaque）中返回压缩结果。客户端本地用 `build_v2_compacted_history` 把服务端 opaque checkpoint 与本地保留项（显式 pin、合格 user/agent message、pending mail、ActiveInputContext）+ 重渲染的 WorldState/initial context 拼成 replacement history，再经与本地压缩相同的 `replace_compacted_history` 安装（`model-provider/src/capabilities.rs:41-56`；`core/src/compact_remote_v2_attempt.rs:279-312,351`；`core/src/compact_remote_v2.rs:584-631`；`core/src/compact_remote_v2_installation.rs:231-305`）。
2. **【源码】Remote 的客户端校验是“结构性校验”，不能校验 opaque 内容。** 必须看到 `response.completed`，且所有 `OutputItemDone` 中恰好一个 `Compaction` item；缺一/多个/缺 completed 均失败不安装。候选安装前重验 model slug 与 `comp_hash` 一致；completed 后先记 usage，即使最终无 installable summary 也照计；安装失败可对候选回退一次前台请求或换当前模型，但不降级到本地摘要（`core/src/compact_remote_v2.rs:437-580`；`core/src/compact_remote_v2_installation.rs:30-92,111-113`；`model-provider/src/capabilities.rs:41-56`）。
3. **【源码】本地压缩与 remote 的核心差异是“摘要由谁产生以及 replacement 结构”。** 本地把 `SUMMARIZATION_PROMPT` 追加到 history 副本，取模型最后 assistant message 文本作 `SUMMARY_PREFIX + suffix`，构造 `CompactionSummary` user 消息；remote 用服务端 opaque `Compaction` item 当 checkpoint 本体。两者最终共用 `replace_compacted_history`，持久化顺序都是 `[Compacted(replacement_history=Some), WorldState(full), TurnContext, ThreadSettingsApplied]`，且都在安装前重渲染并注入 WorldState/initial context（`core/src/compact.rs:274-292,414-465,755-888`；`core/src/compact_remote_v2.rs:584-631`；`core/src/compact_remote_v2_installation.rs:231-305`；`core/src/session/mod.rs:5581-5774,5766-5774`）。
4. **【源码】WorldState 是“模型可见片段 + host 比较/恢复快照”的混合体。** 每个 step 构建 `WorldState` 分区（command_sessions、tools/instructions、model instructions、permissions/sandbox/approval、collaboration/persistent mode、AgentsMd/environment/date/subagents、apps/plugins/skills 指令、multi-agent、model catalog、turn budget、extension sections、additional-context 索引等）；`render_history_diff` 只把变化片段发成普通 `ResponseItem` 上下文项追加进 history/rollout，`WorldStateItem` full/merge-patch 另存 rollout。快照本身不在请求里；其中 `DEFERRED_VALUES` 仅 host 恢复用（`comparison_state` 明确排除），权限/sandbox/exec policy 的真实执行态在 `TurnContext`/exec policy，WorldState 只负责把规则说给模型（`core/src/session/world_state.rs:147-697`；`core/src/context/world_state/mod.rs:520-533,628-700,1050-1155`；`core/src/context_manager/history.rs:727-783`；`core/src/session/mod.rs:6327-6482`）。
5. **【源码】把 WorldState 排除出 v1 会丢：** ① 每步环境/权限/工具/指令/日期/skills 等的动态注入与变更 diff；② 压缩后重渲染并注入完整上下文、写 full baseline 的机制；③ 恢复/ fork 时已知上次已发送状态、`command_sessions` 失效处理；④ 增量工具/模型切换/协作模式/预算引导等。v7.4 目前只有 `items.kind='host_context'` 与 `inputs.kind='system_context'` 两个名字，未定义产出、合并、压缩/ fork 语义（v7.4:25,29；§3.4、§2 全文无 host_context 规则）。
6. **【源码】Guncat 移动端确实有同等最小需要，但不是 Codex 全套 WorldState。** Guncat 现有 `appendRuntimeSnapshotIfNeeded` 会把日期/工作区文件树/todo/自主目标/定时提醒作为 user 消息追加到历史末尾（仅变化时），项目指令（最高 24,000 字符）独立成 user 消息、只在内容变化时追加；skills 索引、动态工具目录、模式/tier/联网开关/子代理 toolOverride 决定每轮工具面（`entry/src/main/ets/viewmodel/ChatViewModel.ets:4515-4538`；`entry/src/main/ets/service/AgentLoopService.ts:1712-1739,1965-1998,2002-2021`；`entry/src/main/ets/common/PromptBuilder.ts:32-47`；`entry/src/main/ets/common/Constants.ts:268`；`entry/src/main/ets/service/AgentLoopService.ts:352-414`；`ChatViewModel.ets:4478-4484`）。若 v1 完全不处理这些，只能二选一：继续把易变状态塞进 user 消息（受压缩/丢弃/重复膨胀），或模型丢失当前环境/项目约定——两者都破坏“内核是唯一权威”。
7. **【源码】Codex rollout reconstruction 不要求全量读取。** 对 paginated rollout，`load_latest_model_context` 反向扫描各 lineage segment，遇到最新一条 `Compacted` 且同时具备 `replacement_history` 与 `window_number` 即停，只返回该 compaction + 更新 suffix；最新 compaction 缺任一字段则继续扫到开头（`requires_full_replay`）。legacy（非 paginated）才全量读 JSONL。`StoredModelContext` 注释说明可省字段，完整原始记录仅在展示/导出时需要（`core/src/session/rollout_reconstruction.rs:62-93,226-282`；`rollout/src/model_context.rs:19-78`；`thread-store/src/local/model_context.rs:40-120`；`thread-store/src/types.rs:203-225`）。
8. **【源码】Codex 的“分页”是两层：** ① UI/读侧 `list_turns/list_items/list_timeline` 基于 SQLite 投影 + opaque 游标 + `items_revision`，按 lineage segment 分页，不必整文件读；② fork/revert 用新不可变 rollout 文件 + `history_base` 引用前缀，旧文件保留，revert 只 CAS 切换 SQLite `rollout_path`（`thread-store/src/types.rs:548-735`；`thread-store/src/local/thread_history/page_segments.rs:21-64`；`segment_paging.rs:78-86`；`thread-store/src/local/paginated_fork.rs:18-110,119-207`；`thread-store/src/local/revert_thread.rs:15-18,85-155`）。v7.4 的 per-session RDB + checkpoint 指针 + suffix 对模型恢复不逊色（甚至无需反扫 JSONL）；丢的是 turn/timeline 投影、游标/修订号、跨 fork lineage 的扁平分页、turn 级状态元数据（v7.4 只有 items/checkpoints/events，无 turns 表与读模型；仅 §8 RDB 纪律提到“≤500 行分页”）。
9. **【源码】`ThreadRolledBack` 在当前 HEAD 是纯 legacy 回放标记，不是运行时回退路径。** 协议注释原文：“Legacy persisted marker for dropping the last N user turns. Retained for replay of existing rollouts; live rollback operations are unsupported.” 全仓 `.rs` 未发现生产该事件的运行时路径；它只被重建、fork 边界、迁移、协议历史投影、guardian/MCP 等消费者处理（`protocol/src/protocol.rs:1588-1591`；`core/src/session/rollout_reconstruction.rs:373-378,642-647`；`core/src/thread_rollout_truncation.rs:40-86,235-260`；`thread-store/src/local/rollout_migration/rollback_plan.rs:1-8,231-234`；`app-server-protocol/src/protocol/thread_history.rs:1493-1514`；`codex-mcp/src/resource_origin.rs:127`）。当前运行时回退是 `thread/revert`：同 thread id、新 immutable rollout（`history_base` 引用前缀）、CAS 换 `rollout_path`、重载 runtime；不改外部副作用。`thread/fork` 才是新 thread（`reserved_thread_id` + `forked_from_id=source`）（`app-server/src/request_processors/thread_processor.rs:2458-2490,2622-2671,6080-6095,6251`；`thread-store/src/local/revert_thread.rs:15-18,126-155`）。
10. **【源码】v7.4 的 ForkThread（新 thread + archived parent + derived checkpoint + facts 复制）不是 Codex revert 的同 thread 语义。** 它能实现“从某可见 item 分支重做”且保证旧分支只读审计，但同一对话身份被拆成新 thread id、旧 thread 永久 archived 且 v1 无 ActivateThread；如果产品要求“回退后仍在同一会话继续”，需要在 v7.4 与 UI 层做显式映射/裁决，不能宣称等价 Codex `thread/revert`（v7.4:65-99；对照上述 revert/fork 源码）。
11. **【源码】多模态与工具截断：** Codex 工具输出在 **live history 记录时** 按模型目录截断（`history_truncation_token_limit` 保存预算，重放再按同预算截），**rollout 持久化未截断的原 envelope**；remote 压缩请求前可把超窗 tool output **仅在摘要请求副本**改写为占位文本，live/rollout 不改；图片以内容块存在，prompt 归一化按 `input_modalities` 剥离/替换缺失，paginated rollout 可有 inline 或 owner-checked blob 引用并按源 hydration；remote 压缩有 retained image budget，local 压缩保留项默认禁 image budget；reasoning item 在 history/rollout 保留，非 OpenAI provider 清其它项 encrypted content 时对 `Reasoning`/`Compaction`/`ContextCompaction` 例外保留（`core/src/context_manager/history.rs:806-833,881-951,957-990,1444-1473`；`core/src/session/mod.rs:4544-4567,4671-4745`；`core/src/compact_remote_history.rs:19-20,112-169,171-184,226-231`；`core/src/client.rs:1470-1500`；`rollout/src/images.rs:1-12`；`thread-store/src/local/rollout_image_hydration.rs:17-28`；`core/src/compact_remote_v2.rs:96-101,584-631,775-840`；`core/src/compact.rs:768-840`）。
12. **【源码/推断】v7.4 的 `raw_tail`/`T_tail`/tool-tail 覆盖的是：** 工具输出 live 截断版本 + full payload 外置 + 全部 raw item 永不自动删 + 未回答工具块（含 reasoning）整体留尾部 + 摘要输入只用 live 截断版；**未覆盖**图片/附件（无 kind、无 payload 语义、无压缩重注入/预算）、推理签名/加密字段的 per-protocol 精确映射、以及“摘要输入窗口放不下时”的 Codex 式局部降级（v7.4 选择 `BLOCKED_SUMMARY_WINDOW`，是更严格但可能卡住真实长任务）。（v7.4:25,38,160-201,272；research/63 §6）。详见 §5、§6。

---

## 1. Remote compaction 源码取证

### 1.1 触发路径与 provider 能力

**【源码】只有 OpenAI/Azure Responses 默认启用 Remote V2：**
- `RemoteCompactionSupport` 枚举只有 `Unsupported` 与 `V2`；V2 注释“Send `compaction_trigger` items over the Responses endpoint”（`model-provider-info/src/capabilities.rs:30-38`）。
- `ProviderCapabilities::from_config`：`info.is_openai() || is_azure_responses_provider(...)` 时默认 `V2`，否则 `Unsupported`；可被 `ModelProviderInfo.capabilities.remote_compaction` 覆盖（`model-provider/src/capabilities.rs:41-56`）。
- 运行选择：`run_auto_compact` 的 `match turn_context.provider.capabilities().remote_compaction`：`V2 => run_inline_remote_auto_compact_task_v2`，`Unsupported => run_inline_auto_compact_task`（本地）（`core/src/session/turn.rs:1975-2010`）；手动 `/compact` 同样二选一（`core/src/tasks/compact.rs:62-76`）；后台异步压缩只在 V2 + feature 条件满足时启用（`core/src/session/async_compaction.rs:48-60`）。
- 压缩请求的 `responses_metadata` 把 `request_kind="compaction"` 以及 `compaction: {trigger, reason, implementation, phase, strategy}` 放进 turn metadata（`core/src/responses_metadata.rs:132-175,527-583`）；provider 侧同时用 `x-codex-beta-features` 声称 RemoteCompactionV2（`core/src/session/mod.rs:1638-1660`）。

### 1.2 谁产生 replacement history？是否通过服务器 opaque 内容/指令？

**结论：replacement history 由客户端本地拼装，但其中的“摘要/checkpoint 本体”是服务器返回的 opaque `ResponseItem::Compaction { encrypted_content }`；请求侧用 `CompactionTrigger` 控制项 + turn metadata 指令要求服务端产生它。**

**【源码】协议形状：**
- `ResponseItem::Compaction { id, encrypted_content: String, ... }`（serde alias `compaction_summary`）——只有密文，客户端无可读摘要字段（`protocol/src/models.rs:1407-1418`）。
- `ResponseItem::CompactionTrigger {}` 注释：“Compaction triggers are request controls, not durable response items.”（`protocol/src/models.rs:1420-1423`）；另有 `ContextCompaction { encrypted_content: Option<String> }` 用于 token-budget/上下文 compaction item 形状（`protocol/src/models.rs:1423-1433`）。

**【源码】请求构造：**
- `run_remote_compact_v2_attempt`（foreground）克隆当前 history，必要时先 `trim_function_call_history_to_fit_context_window`（见 1.4），`for_prompt_annotated` 投影，附加 tool-call 归属；组 `Prompt`：保留模型、工具（incremental tools 在 history 时只余 WebSearch）、`base_instructions`、`parallel_tool_calls=true`、`output_schema`（仅已知 legacy compaction 模型省略，其他保留 cached output-format 前缀）以及 cache TTL 等（`core/src/compact_remote_v2_attempt.rs:86-198,211-248`）。
- 每次尝试把 `ResponseItem::CompactionTrigger {}` push 到 `prompt.input` 末尾；失败重试前 `input.pop()` 去掉该 trigger；成功返回前从 `prompt_input` 再 `pop()`，注释“Exclude the request-only trigger from checkpoint history”（`core/src/compact_remote_v2_attempt.rs:279-280,301-312,350-351`）。
- `compaction_responses_metadata` / `_for_window` 把 `CodexResponsesRequestKind::Compaction(compaction_metadata)` 放进请求 metadata（`core/src/session/session.rs:802-847`；`core/src/responses_metadata.rs:189-200,527-583`）。
- 后台候选 `BackgroundCompactionInput` 缓存 input/metadata/window/base instructions，使用同一套 attempt 与 transport 逻辑（`core/src/compact_remote_v2_attempt.rs:55-74,398-440`；`core/src/session/async_compaction.rs:61+`）。

**【源码】响应收集与结构校验（`collect_compaction_output`，`core/src/compact_remote_v2.rs:437-580`）：**
- 逐 `SamplingEvent`：`OutputItemDone(item)` 计数 `output_item_count`；若 `matches!(item, ResponseItem::Compaction { .. })` 则 `compaction_count += 1` 并记住第一个；`Completed { response_id, token_usage, ... }` 记录 response id、usage，记录 `record_rollout_budget_usage`（即使 summary 最终不可安装也计费），然后 break（`core/src/compact_remote_v2.rs:499-557`）。
- 响应流错误：若是 `ResponseIncomplete`，后台/前台分别把不完整 usage 记到 guardian/`record_incomplete_response_usage`；随后返回 `Err`（`core/src/compact_remote_v2.rs:461-498`）。
- 缺 `response_id`（未收到 completed）→ `Err(Stream("remote compaction v2 stream closed before response.completed"))`（`core/src/compact_remote_v2.rs:561-566`）。
- `compaction_count != 1` → `Err(Fatal("remote compaction v2 expected exactly one compaction output item, got ..."))`（`core/src/compact_remote_v2.rs:568-576`）。
- **【源码】** 客户端没有对 `encrypted_content` 做解密、schema、非空或语义校验——只判断类型与个数；opaque 内容的有效性完全由服务端保证。

### 1.3 本地安装：replacement 拼装、WorldState、校验、失败与 usage

**【源码】`build_v2_compacted_history`（`core/src/compact_remote_v2.rs:584-631`）：**
- 把 `prompt_input` 与 metadata 配对成 `ResponseItemEnvelope`，算 `pending_sequence = pending_mail_sequence(&prompt_input)`。
- `select_retained_items` 收集应保留项：`is_retained_for_remote_compaction_v2` 或 pending mail；`ResponseItemEnvelope::is_always_retained` 作为 pinned 判定；总预算 `RETAINED_MESSAGE_TOKEN_BUDGET = 64_000`（`core/src/compact_remote_v2.rs:101,600-615`）。
- `is_retained_for_remote_compaction_v2`：先 `should_retain_client_item`（显式 `retain_across_windows`、feature 下的 client developer message / retained tool output）；`AgentMessage` 保留非 descendant-progress/非 FINAL_ANSWER（或 quoted guardian reply），单条 ≤ `MAX_RETAINED_AGENT_MESSAGE_TOKENS`；普通 `Message` 只保留 role=user 且 `parse_turn_item` 为 `UserMessage` 或 `HookPrompt`（`core/src/compact_remote_v2.rs:669-715`）。
- `active.retain(&prompt_input, &mut selected)` 把当前 ActiveInputContext 的原始完整 envelope 插回原位（`core/src/compact_remote_v2.rs:610-621`）。
- 把服务端 `compaction_output` 包成 `ResponseItemEnvelope` 作 checkpoint，必要时写 `compaction_without_file_error_sources` metadata；用 `insert_summary(retained, checkpoint, pending_sequence)` 把 checkpoint 插在第一条 `history_sequence >= first_pending` 的保留项之前（无 pending 则尾部）（`core/src/compact_remote_v2.rs:616-631`；`core/src/compact_pending_input.rs:31-49`）。
- 返回 `(retained, retained_image_count)`；`retained_images` 只做 analytics（`core/src/compact_remote_v2.rs:631-636`；`core/src/compact_remote_v2_installation.rs:231-243,315-318`）。

**【源码】安装主流程 `build_and_install_compaction`（`core/src/compact_remote_v2_installation.rs:98-337`）：**
- 候选校验：若 `candidate` 存在且 `candidate.model_info.slug != 当前 step model slug` 或 `comp_hash` 不同 → `Ok(false)` 拒绝安装（:111-113）。
- 取 `attempt`（候选或前院调用）后，调用 `build_v2_compacted_history(...)`，feature `CompactionImageBudget` 决定 `RetainedImageBudget::Enabled/Disabled`（:231-243）。
- 全量安装路径（无 prefix）：`build_compaction_replacement_history(sess, replacement_step_context, world_state, compacted_history)` → 重渲染当前 `WorldState`，`split_prefix_updates` 分出 prefix 与 context，`assemble_compaction_history` 把 context 插到最后一个 real user/agent/retained tool output 前（否则 summary/compaction item 前/追加），prefix 放最前；然后 `advance_auto_compact_window()` 取 window ids，`replace_compacted_history(new_history, turn_context_item, world_state_baseline, rejected_audio_file_ids, CompactedHistoryMetadata{...})`（:280-305；`core/src/compact.rs:94-126,700-753`）。
- 候选 prefix 路径：`sess.replace_compacted_history(..., CompactedHistoryInstallation::Prefix(PrefixCompactionInstallation{...}))`；若返回 false 则回退 foreground 重试一次（`run_compaction` :18-92；:244-278）。
- `reviewer_compaction_hash` 用于 guardian 复用父压缩时绑定 reviewer 模型 hash（:244,339-357）。
- 安装成功后若 trace 开启，记录输入/替换历史到 compaction trace；随后 `recompute_token_usage`（:315-337）。

**【源码】`replace_compacted_history`（`core/src/session/mod.rs:5581-5774`）——这是本地与 remote 共用安装原语：**
- 给 replacement 中最后一条 `Compaction`/`ContextCompaction` item 标 `compaction_model_hash`（:5596-5618）。
- 等 settings persistence lock；在 state lock 内组装 replacement（Complete 路径：`retain_input_context(previous)`；Prefix 路径：`assemble_replacement` 校验/拼装，失败 return false；AudioBudget 路径：校验 `same_audio_input`）（:5619-5680）。
- 给新渲染项 `assign_prefix_ids`，给全部项 `assign_missing_response_item_id`（:5681-5691）。
- `complete_replacement` 时把输入快照之后被接受的新 goal edits 追加到 replacement 末尾（:5692-5706）。
- `state.history.checkpoint_sampling(&mut items)`：给缺 sequence 项分配序号，并把第一项 metadata 的 `sampled_through_sequence` 设为当前值（携带不推进）；`replacement_history = items.clone()`；扩展 rejected audio ids；`replace_annotated_history(..., HistoryReplacement::Compaction)`；重置 reasoning effort pin；设置 world state baseline（:5707-5732）。
- 组装 `CompactedItem`：`message`（remote 为空串，本地为摘要文本）、`replacement_history: Some(snapshot)`、`guardian_history`、`retained_context`、`mcp_resource_origins`、`window_number/window_id/previous_window_id`、`compaction_response_id`、`latest_token_usage_record`、`resume_metadata`（:5733-5747）。
- **持久化顺序：** `[RolloutItem::Compacted(Box(compacted_item)), RolloutItem::WorldState(WorldStateItem::full(world_state_baseline.into_object())), RolloutItem::TurnContext(reference_context_item), RolloutItem::EventMsg(thread_settings::applied_event(...))]` → `persist_rollout_items(&rollout_items)`（:5765-5774）。
- **【源码/推断】** `replace_compacted_history` 先改 live state，再 best-effort append rollout，不是跨 record 的真事务；依赖 session state lock 与 writer 顺序。`Prefix` 路径若校验失败 return false（不装），`Complete` 路径无返回 false 分支。这与 v7.4 单事务 + CAS + postDigest 是明确差异（也见 research/46 第 10 条）。

**【源码】失败/降级路径：**
- `run_compaction`：候选 `build_and_install` 返回 `true` 且当前 token 状态不超限/不超 incoming input 预算 → 直接成功；候选安装成功但仍超预算/BeforeInput 超限 → 允许一次新的 foreground；候选拒绝（false）且 `fallback=Skip` → 返回 false；否则转 foreground。foreground 出错时若 `should_retry_with_current_model` 允许，用 `replacement_step_context` 的当前模型再试一次，记录 model fallback；最终错误向上返回（`core/src/compact_remote_v2_installation.rs:18-92,157-207`）。
- `run_remote_compact_task_inner`：hooks（PreCompact/PostCompact）、开始/结束 UI item、`SamplingInterrupt` 软中断检查（中断则结果改 `TurnAborted`，不宣称成功）、`finish_compaction`、非中断失败的 error event（`core/src/compact_remote_v2.rs:183-300`）。
- 响应错误重试由 `handle_response_stream_error` + `ResponsesStreamRetryState` 处理（`core/src/compact_remote_v2.rs:404-431`）。
- **【源码】** 没有“remote 失败自动改用本地摘要”的路径：provider 声明 V2 时只走 remote V2；`Unsupported` 才走 local（`core/src/session/turn.rs:1975-2010`；`core/src/tasks/compact.rs:62-76`）。

### 1.4 与本地 compact 的差异

| 维度 | 本地（`core/src/compact.rs`） | Remote V2（`compact_remote_v2*.rs`） |
|---|---|---|
| 摘要产生者 | 客户端把 `SUMMARIZATION_PROMPT`（或配置 `compact_prompt`）追加到 history 副本，请求 compactor，取 assistant 文本作摘要（:274-292,414-426） | 服务端根据 `CompactionTrigger` + metadata 返回恰好一个 opaque `ResponseItem::Compaction`（`compact_remote_v2_attempt.rs:279-280`；`compact_remote_v2.rs:568-576`） |
| 摘要在 replacement 中的形态 | `CompactionSummary` contextual user message（`SUMMARY_PREFIX + text`），user 角色，在保留项末尾/`insert_summary` 位置（`compact.rs:426,755-888`；`compact_pending_input.rs:31-49`） | `ResponseItem::Compaction { encrypted_content }` envelope（opaque），由 `insert_summary` 插入保留项/pending 之间（`compact_remote_v2.rs:616-631`） |
| 保留预算 | 显式 pin 整条保留；用户消息从新到旧 `COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`，文本型可保留、否则截断；ActiveInputContext 保留（`compact.rs:73,768-840`） | pin 整条保留；carryover newest-first `RETAINED_MESSAGE_TOKEN_BUDGET = 64_000`；user/agent message 按谓词；ActiveInputContext 保留（`compact_remote_v2.rs:101,584-631,669-715,775-840`） |
| 图片预算 | `retained_client_items` 以 `RetainedImageBudget::Disabled` 调用（`compact_remote_v2.rs:640-650`；`compact.rs:768-780`） | feature `CompactionImageBudget` 时可 `Enabled`，按媒体边界扣预算（`compact_remote_v2_installation.rs:236-242`；`compact_remote_v2.rs:775-840`） |
| 请求形状 | compactor `Prompt.tools` 为空/默认；`Prompt.input` 含摘要 prompt 追加项；`base_instructions` 避免重复；`response` 取输出文本（`compact.rs:311-350`） | 保留主请求工具、base instructions、output schema、cache TTL、tool call attribution、audio 投影等，目标复用缓存前缀（`compact_remote_v2_attempt.rs:138-248`） |
| 超窗处理 | 摘要请求 `ContextWindowExceeded` 时从 history 克隆头部 `remove_first_item()` 重试（会静默改变摘要输入），只剩一项仍超则 `set_total_tokens_full` 并返回错误（`compact.rs:386-398`） | 摘要请求前 `trim_function_call_history_to_fit_context_window` 在**请求副本**上从最新项向前把超窗的 tool output 改写为 `CONTEXT_WINDOW_TRUNCATED_OUTPUT_MESSAGE` 占位（不改 live/rollout）；音频/文件拒收有专门重试投影（`compact_remote_v2_attempt.rs:112-127,256-333`；`compact_remote_history.rs:19-20,112-169,171-184,226-231`） |
| 输出校验 | 取最后 assistant message；PostTurn 阶段空摘要报错；其他阶段 `unwrap_or_default()`（前缀仍使文本非空）（`compact.rs:414-426`） | 必须 completed + 恰好一个 `Compaction` item；opaque 内容无法校验（`compact_remote_v2.rs:561-576`） |
| 安装原语 | 相同 `replace_compacted_history`（`compact.rs:478-495`；`session/mod.rs:5581-5774`） | 同上（`compact_remote_v2_installation.rs:254-305`） |
| 失败后 | 不安装；错误/中断由 task 上报；无自动本地→remote 切换 | 不安装；候选可一次前台/换模型重试；无自动 remote→local 降级 |
| usage | compactor attempt 正常计 usage；`recompute_token_usage` 用本地估算覆盖 token info（`compact.rs:494`；research/44 §4.2） | completed 即记 usage/预算/guardian，即使最终不安装；incomplete 响应也记 incomplete usage（`compact_remote_v2.rs:461-557`） |

### 1.5 可借鉴的 host 校验（对 v7.4）

**【源码/推断】可直接借鉴或已覆盖：**
1. **结果完整性校验**：completed 必须出现；预期结果恰好一个；缺/多直接失败且不碰状态（`compact_remote_v2.rs:561-576`）。v7.4 对本地摘要已有非空 + 估算 ≤ summary_max_output_tokens；可再补“响应结构完整（有 response id / 非截断终止）”检查。
2. **安装前重验候选绑定**：model slug/`comp_hash` 与当前 step 不符则拒绝安装（`compact_remote_v2_installation.rs:111-113`）。v7.4 已有 Arm/安装 base_generation/base_checkpoint/base_head/summaryProfile 重验（v7.4:139,191），更严格。
3. **usage 记账先于安装判定**：completed 即记 usage；安装失败/校验失败仍保留响应与 usage（`compact_remote_v2.rs:531-557`；`compact_remote_v2_installation.rs:315-319`）。**v7.4 需确认**：compaction attempt 收到完整响应但 `RecordCompactionResult` 校验失败/STALE/rejected 时，provider usage 是否仍写 `usage_records`？v7.4 §3.3 只在成功路径明确写 usage_records，`FailAttempt` 的 usage 为可选参数，“不安装”未说明必须落 usage；这是可补的记账缺口（见 §6）。
4. **只做一次受控回退**：候选拒绝→一次 foreground；换模型→一次；不无限重试（`compact_remote_v2_installation.rs:18-92,157-207`）。v7.4 已有压缩失败不自动无限重试、compactions_in_run 上限；一致。
5. **保留替换快照用于恢复，而非重放时重渲染**：Codex 把 `replacement_history: Some(...)`、`retained_context`、`world_state_baseline` 一起存 `CompactedItem`；恢复直接安装 checkpoint 的 replacement 向量并恢复快照（`session/mod.rs:5707-5774`；`rollout_reconstruction.rs:563-576`）。v7.4 checkpoint 存 replacement_item_ids + memory_snapshot + installed_through，恢复 latest-only 不回退旧 checkpoint，方向一致；但 Codex 还保存 `retained_context`（host 授权证据）与 `guardian_history` 快照，v7.4 v1 不建模 guardian/保留证据时需明确不移植。
6. **不得学的点**：本地压缩超窗时静默从头部删摘要输入（`compact.rs:386-398`）；remote 安装先改 live 再 best-effort 写 rollout（`session/mod.rs:5765-5774`）。v7.4 选择 `BLOCKED_SUMMARY_WINDOW` 与单事务/CAS 是更严格的方向；但需为真实长任务给出可用的 summaryWindow/摘要模型配置或受控的摘要输入裁剪策略（见 §6 阻塞项）。
7. **remote 特有的 opaque 绑定**：如果未来 Guncat 要接 provider-side opaque compression，至少要存 opaque item kind、provider/model/protocol 绑定、禁止跨协议/模型复用、在非支持 provider 上剥离或报错（当前 Codex 非 OpenAI 仍把 `Reasoning`/`Compaction`/`ContextCompaction` 的 encrypted content 保留原样发送，`client.rs:1482-1500`；这是 OpenAI 生态假设，不应照搬到多协议移动端）。【推断】

---

## 2. WorldState 源码取证

### 2.1 来源与组成（`build_world_state_for_step`，`core/src/session/world_state.rs:147-697`）

**【源码】** step 开始时按 `TurnContext` / `StepContext` / config / MCP / extensions 构建一个 `WorldState`，每个分区实现 `WorldStateSection`，按顺序 `add_section`：

| 分区（ID/类型） | 来源 | 模型可见 | 行号 |
|---|---|---|---|
| `CommandSessionsState` (`command_sessions`) | 本 runtime unified_exec 的活跃/退出命令会话快照，最多 16；feature 开关控制，关闭时清空 | 是（变化才追加；resume 时失效，见 2.4） | `session/world_state.rs:249-263`；`context/world_state/command_sessions.rs:1-25` |
| `TopLevelToolsState`（增量工具声明） | incremental tools 模式下 tool router/model messages；直连 namespace 更新基于 baseline/raw items | 是 | `session/world_state.rs:268-299` |
| `ModelInstructionsState`（model instructions / model switch） | `render_model_instructions(model_info)`、当前/上一模型 | 是 | `:301-305`（`ModelInstructionsState` 见 `:185-245`） |
| `TokenBudgetContext` / `ContextWindowGuidanceState` | token budget 窗口 ID、guidance message | 是 | `:306-324` |
| `RealtimeState` | realtime active / mode instructions | 是 | `:325-340` |
| `AgentsMdState`（AGENTS.md） | `step_context.loaded_agents_md` | 是 | `:341` |
| `PermissionsState` / `CompactPermissionsState` | permission profile、approval policy、exec policy 允许前缀、cwd、sandbox paths；压缩权限模式下仅新增 approved prefixes | 是（模型看到指令与新增前缀；实际执行策略在 host） | `:342-424`；`context/world_state/permissions.rs:1-20,40-120`；`compact_permissions.rs:1-74` |
| `CollaborationModeState` | active collaboration mode + 模型 messages | 是 | `:425-432` |
| `PersistentModeState` | persistent execution feature、instructions、async message tool 可用性 | 是 | `:433-461` |
| `EnvironmentsState`（环境/日期/子代理名册） | turn ctx 环境、cwd/sandbox/network/date、multi-agent 版本、host roster reader | 是 | `:462-508` |
| `EnvironmentsInstructionsState` | deferred executor 开关 | 是 | `:509-512` |
| `AppsInstructionsState` / `PluginsInstructionsState` | MCP/apps/plugins 可用性与模型指令 | 是 | `:513-558` |
| `ToolsState`（延迟工具 namespace） | deferred tool namespaces，按 NamesOnly/WithDescriptions 格式 | 是 | `:559-577` |
| extension 世界状态贡献 | `services.extensions.context_contributors()` 逐 contributor 的 `contribute_world_state`（输入含 thread/turn/model/environments/metrics/stores/previous_world_state） | 由 contributor 决定（片段进入 history） | `:579-599` |
| `MultiAgentModeState` / `MultiAgentUsageHintState` | 多代理模式与用量提示 | 是 | `:600-621` |
| `ModelCatalogChange` / `ModelCatalogState` | 模型目录变更、可用模型列表（swarm/model override 场景） | 是 | `:622-650` |
| `ManagedDeveloperInstructionsState` | requirements 的 additional developer instructions | 是 | `:651-673` |
| `PersistentTurnBudgetState` | 持久 turn 预算/截止时间 | 是 | `:674-695` |
| `DeferredWorldStateKeys` / `DeferredWorldState` | AdditionalContext getter 的延迟键索引与值 | 模型仅见索引/按需取回；值本身 host 存储 | `:539-605,696-697,883-982` |

**【源码】** `WorldState` 结构：`host_roster_reader`（host 名册读取闭包）、有序 `sections: IndexMap<&'static str, Box<dyn ErasedWorldStateSection>>`、`with_input`、`deferred`、`input_step` 等（`core/src/context/world_state/mod.rs:520-533`）。分区 trait 要求每个 section 提供 `ID`、`Snapshot`、`render_diff(previous) -> (Option<Snapshot>, Vec<WorldStateUpdate>)`，并可声明 `can_defer`、`should_persist`、`matches_legacy_fragment/matches_retained_fragment` 等（`mod.rs:417-470`）。
**【源码】** `WorldStateUpdate` 有 `Placement::{Prefix, Standalone, Mergeable}`；`split_prefix_updates` 把 `Prefix` 单独拿出来放最前，其余按 `Placement` 合并成消息；`merge_world_state_updates` 把连续同 role 的 mergeable fragment 合并成一条 message，Standalone/Item 切开（`mod.rs:95-160,175-190`；`core/src/context_manager/updates.rs:25-55`）。

### 2.2 更新/合并语义

**【源码】**
- 每步渲染入口：`ContextManager::render_step_world_state`（HistoryDiff）→ `world_state.render_history_diff(baseline, raw_items)`；在无 stored snapshot 的旧/遗留历史中会按 fragment matcher 从 retained history 找对应旧片段决定 diff 状态（`PreviousSectionState::{Absent,Unknown,Known}`）（`core/src/context_manager/history.rs:744-759`；`core/src/context/world_state/mod.rs:399-416,1050-1096`）。
- `render_history_diff` 以 `world_state_baseline` 为 previous；每个 section 返回的 snapshot 存在则覆盖/写入新 snapshot，返回的空 snapshot 保留 stored 值；`scope == FullContext` 时跳过 `!include_in_full_context()` 的 section，并跳过 token-budget window section（`mod.rs:1098-1155`）。
- 首次无 `reference_context_item` 时 `try_publish_initial_context` 走 `build_initial_context_with_world_state` → `render_full_with_host_roster()`（FullContext，所有可 full 的 section 都按 `Absent` 重渲染），发布 baseline + `WorldStateItem::full(snapshot)`（`core/src/session/mod.rs:6370-6415`；`mod.rs:991-998`；`history.rs:761-771`）。
- 有 reference 后每步 `record_step_context` 走 HistoryDiff；若只有 snapshot 变化无 context item 且 diff 为空，`publish_step_context` 直接 return（不重复写 TurnContext；`only_world_state_changed` 时若有 world_state_item 仍单独写 WorldState rollout）（`session/mod.rs:6327-6366,6423-6482`）。
- `WorldStateItem` 形状：`full: bool` + `state: Map<String,Value>`；full 建立新 baseline，patch 更新当前 baseline（`protocol/src/protocol.rs:3811-3826`；`history.rs:761-771`）。
- 生成 patch：`world_state_item` 无 previous 时 full；有 previous 时 `snapshot.merge_patch_from(previous)`，按 RFC 7386 风格：先输出旧 key 的 null 删除，再递归对象/数组/标量差异（`history.rs:761-771`；`world_state/mod.rs:743-762,1163-1220`）。
- 应用 patch：`apply_merge_patch`：null 删除 key；对象递归；非对象 target 先替换成空对象；数组整体替换；`remove_null_object_fields` 清对象 null 字段（`mod.rs:763-779,1150-1220`）。
- **Deferred（AdditionalContext getter）语义：** `WorldState::input_state` 把提交的 additional context 按模型 `injected_additional_context_keys`/feature 决定 eager 或 deferred；deferred 值存 `turn.extension_data` 的 `DeferredWorldState`（step/input 两层），模型只见 `DeferredWorldStateKeys::Update` 索引（`AdditionalContextEntry { value: {"keys":[...]}, kind: Untrusted }`）；`defer_unlisted` 把未列出的 can_defer section 整段值移入 `deferred.step`（`mod.rs:539-605,883-982`）。`snapshot.record_deferred_values` 把本 turn 已提交的 input deferred 值以 `deferred_world_state_values` 存进 snapshot；`restore_deferred_values` 在 turn 恢复时从 snapshot 放回 `turn.extension_data`（同 thread/turn 才恢复）；`comparison_state` 明确把该 key 排除在给 extensions/guardian fork 的比较状态之外（`mod.rs:623-699`）。**【推断】** 即：同一 `WorldState` 快照混合了“模型可见分区的比较值（hash/结构化状态）”和“host 恢复用的私有值（deferred input）”。

### 2.3 持久化与恢复

**【源码】**
- 每次 step：`record_step_context` 先 `set_world_state_baseline(snapshot)`（state lock 内），再 `publish_step_context` 把 context items 通过 `record_conversation_items` 写 history/rollout（`ResponseItem` + metadata），然后 `persist_rollout_items(&[RolloutItem::WorldState(world_state_item)])`，若 context items 非空还会写 `TurnContext`，首次/settings 变化追加 `ThreadSettingsApplied`（`core/src/session/mod.rs:6327-6366,6423-6482`）。
- `record_input_world_state`（提交的 additional context）：渲染 input world state → items 写入 rollout（`record_annotated_conversation_items`，FunctionCallOutput 标 `additional_context_tool_output`）→ `commit_world_state(snapshot, patch)` 设置 baseline 并写 `WorldState` rollout（`core/src/session/world_state.rs:70-106`；`session/mod.rs:4788-4801`）。
- 压缩安装：remote/local 路径都重渲染 world state 并生成新的 `world_state_baseline`，`replace_compacted_history` 设置 baseline 并写 `RolloutItem::WorldState(WorldStateItem::full(...))` 在 `Compacted` 之后（`compact_remote_v2_installation.rs:244-305`；`compact.rs:466-478`；`session/mod.rs:5707-5774`）。
- 恢复：`reconstruct_rollout` 收集 world-state 相关 rollout items（`Compacted`、`WorldState`）到 `world_state_replay`，按时间正序重放：`Compacted` 清空 baseline；`WorldState{full:true}` 替换 baseline；patch 有 baseline 则 `apply_merge_patch`，无 baseline 则 warn 忽略（`core/src/session/rollout_reconstruction.rs:670-701`；`ActiveReplaySegment.world_state_replay` 见 `:110-120,345-355,452-455`）。
- 启动/恢复应用：`apply_rollout_reconstruction` 中若得到 `world_state_baseline`，先 `invalidate_section("command_sessions")`（旧 runtime 句柄不可信）再 `state.history.set_world_state_baseline(world_state)`（`core/src/session/mod.rs:2311-2315`）。
- fork 相关：fork 读取 history/context 时使用 fork 边界截断后的 model context（见 §3）；`world_state` 是 message/history 的一部分随前缀写入子 thread 的初始 history（`thread-store/src/local/paginated_fork.rs:97-110`；`app-server thread_processor.rs:5834-5865`）。

### 2.4 模型可见性 vs 仅 host 控制/授权

**【源码】进入模型请求/历史的：**
- 每个 section `render_diff` 产出的 `WorldStateUpdate` 经 `merge_world_state_updates` 转成普通 `ResponseItem`（message 或 item），经 `record_conversation_items` / `record_annotated_conversation_items` 写入 history/rollout；模型请求 `Prompt.input` 直接包含这些 item（`history.rs:727-759`；`session/mod.rs:6327-6482`；`session/world_state.rs:70-106`；对照 research/44 §1.2 的 `Prompt` 装配结论）。
- 包括但不限于：工具清单/增量声明、模型切换提示、AGENTS.md/项目指令、环境（cwd/shell/date/network/subagent 名册）、权限与 sandbox/approval 说明、协作/持久执行模式、MCP/apps/plugins/skills 指令、多代理模式、模型目录、turn 预算提示、命令会话快照、extension 贡献片段、additional context 索引/值（eager 时）。

**【源码】不进模型请求、仅 host 持有/控制/恢复的：**
- `WorldState` 内存对象与 `WorldStateSnapshot` 本身（hash/比较值/approved prefixes/deferred values）不是 `Prompt` 字段，也不作为 `ResponseItem` 发送；只经上面渲染产物影响模型（`core/src/context/world_state/mod.rs:628-700`；`history.rs:727-783`）。
- `DEFERRED_VALUES`（host 恢复用提交值）排除在 `comparison_state` 之外；给 extensions/guardian fork 的只有比较状态（`mod.rs:659-699`）。
- 权限/sandbox/approval 的**真实执行**：`build_world_state_for_step` 读取 `permission_profile_for_environments`、`approval_policy`、`exec_policy` 等只是拿来渲染 `PermissionDescription` 给模型看；执行约束来自 `TurnContext`/tool runtime/exec policy，不在 WorldState 快照里（`session/world_state.rs:342-420`；`permissions.rs:40-120`）。
- host 侧 agent 名册由 `AgentSessionReader` 读取后仅用于渲染到环境片段（`session/world_state.rs:108-128,169-249,462-508`）。
- 审阅/授权证据是另一套 host-only `RetainedContext`（模块注释“Sparse, model-invisible updates. Only the host may produce these records.”；`history/src/retained_context.rs:1-4,168-191`），不属 WorldState，也不进主模型请求（research/44 §5；research/46 第 1 条）。

### 2.5 v7.4 排除 WorldState 会丢什么

**【源码/推断】按能力列：**
1. **环境/工作区状态：** cwd、shell、sandbox/approval policy、network、日期、子代理名册、AGENTS.md、apps/plugins/skills 指令的首次全量注入与后续 diff；v7.4 只有静态 system/tools 估算和 Memory Facts，没有模型可见的环境动态通道（`session/world_state.rs:341-577`）。Guncat 对应的是日期/文件树/todo/goal/schedule/项目指令（见 2.6）。
2. **权限/授权说明：** Codex 把当前 permission profile/approval policy/exec policy 允许前缀渲染给模型，模型才不会尝试被禁止的操作；v7.4 的 pinned_constraint 是用户显式 pin 的事实，不是系统策略状态（`permissions.rs:1-20`；`session/world_state.rs:342-424`；v7.4:234-235）。Guncat 目前权限边界是静态工作区描述（`PromptBuilder.ts:32-39`），但若未来有审批/联网/设备权限变更，v1 无承载。
3. **工具/模型状态：** 增量工具声明、工具 namespace 描述、模型切换/instructions 更新、model catalog；v7.4 仅 `profile.toolRegistryHash` 绑定 attempt，并明确工具/系统提示不在 transcript（v7.4:257,272）；如果工具清单在会话中变化，历史里的旧调用/说明与新 tools 不一致，v7.4 只能整体换 profile 并让 cache 失效，没有“把变化告诉模型”的机制。
4. **命令会话/长任务状态：** 后台/持久 shell 句柄与运行状态；v7.4 的工具状态机是持久 batch（`tool_calls`），但没有模型可见的“当前仍持有/可轮询的命令会话”快照。Guncat 当前每次 shell 调用后台进程随调用回收（`PromptBuilder.ts:82` 工具说明），所以此项当前不适用，但属于未来能力。
5. **协作/模式/多代理/预算引导：** collaboration mode、persistent mode、multi-agent mode、usage hint、persistent turn budget、token-budget/context-window guidance；v7.4 的 mode/system 由 profile/调用方选择，没有“同 thread 内模式/预算变更以上下文片段告知模型并保留到压缩后”的机制。
6. **压缩/恢复后的上下文重建：** Codex 压缩时重渲染 full world state 并注入 replacement history、写 full baseline；恢复时用 baseline 决定下次 diff，runtime 句柄状态失效重建。v7.4 的 replacement 向量只有 M_new/R_user/S_new/raw_tail；如果环境/项目指令被切进 prefix 且不属于 pinned 源，可能被摘要掉或整段丢失；恢复只恢复 checkpoint 向量，没有环境 baseline。
7. **Additional context getter/延迟输入：** 模型只看到 key 索引、按需读取；v7.4 有 `system_context` input 类型但没有 getter/deferred 模型，若直接把大上下文塞进 system_context 会占 window/触发压缩。此项可延后。

### 2.6 Guncat 移动端是否有同等需要？

**【源码】Guncat 现有已存在的“世界状态”本质：**
- **运行时快照（user 消息、只变化时追加）：** `appendRuntimeSnapshotIfNeeded` 每次模型循环前读取工作区文件树、`.todo.json`、goal、schedule、项目指令；项目指令不同则 `messages.push(user(projectInstructions))`；快照不同则 `messages.push(user(snapshot))`（`entry/src/main/ets/viewmodel/ChatViewModel.ets:4515-4538`；`LoopDecisions.ts:6-8`）。`buildRuntimeSnapshot` 文本包含“本消息为最新状态快照，取代此前所有运行时上下文快照”、今天日期、工作区文件树、todo、自主目标、定时提醒（`AgentLoopService.ts:1965-1998`）。运行时快照明确不进 system prompt，以保持 system prompt 静态/cache（`:1703-1709`）。
- **项目指令（user 消息）：** 独立于快照消息，仅当正文/来源变化时追加（`ChatViewModel.ets:4522-4532`）；载入策略对齐 AGENTS.md：同一目录最高优先级、超过 `WORK_INSTRUCTION_MAX_CHARS = 24000` 截断并标注来源/截断/“不是权限”（`Constants.ts:268`；`ProjectInstructions.ts:1-50`；`WorkFileService.ts:612-642`）。
- **技能/工具面：** work 模式系统提示含 `WorkSkillService.promptSectionWithMode(...)` + 静态工具目录 + 动态缺失工具目录，且整个 prompt 进程内缓存（只要 skills/工具不变）；interactive 模式按 tier 组装、工具面按 tier/白名单裁剪（`AgentLoopService.ts:1712-1739,1760-1774`；`PromptBuilder.ts:104-111,330-360,379-451`）。每轮实际工具定义由 `toolDefsForMode(mode, webSearchEnabled, tier)` 或 `toolOverride` 决定（`AgentLoopService.ts:352-414`；`ChatViewModel.ets:4478-4484`）；`ToolRegistry` 还按 permissions/子代理裁剪工具（`ToolRegistry.ts:279-281`）。
- **无 Codex 式可变的 approval/permission profile 状态：** 现有边界是固定工作区沙箱与提示词约束（`PromptBuilder.ts:32-39`；`HarnessTools.ts:714-731`），未发现按 turn 变化的 permission profile 渲染；`ToolRegistry` 的 permissions 是 host 侧工具可用性过滤（`ToolRegistry.ts:2-3,279-281`）。【源码检索事实 + 推断】

**【推断】需要程度：**
- **同等需要（最低限）：** 需要一个 host 控制的“环境/运行时上下文”通道，至少覆盖 Guncat 已经在用的 ① 日期/工作区文件树/todo/goal/schedule 的 latest-wins 快照，② 项目指令（独立、只在变化时重发、24k 截断），③ skills/工具清单变化（若可能在会话中变化）。否则 v7.4 内核接管后：要么这些信息在新 transcript 中没有位置（模型不知道当前文件树/todo/项目约定）；要么业务继续在 kernel 之外往 `messages` 里塞 user 消息（破坏唯一权威/快照语义），且压缩会按 R_user 规则把 runtime snapshot/项目指令当普通用户消息摘要或丢掉，最新快照可能消失。
- **不必照搬：** Codex 的 permissions/exec policy 分区、command sessions、multi-agent/model catalog、extension 贡献、merge-patch snapshot、deferred additional context getter 等，对当前 Guncat 是过度设计，可延后。建议 v1 用最小 `host_context`（或显式 system_context 规则）：结构化快照项 + 比较基线（可只存 last snapshot hash/text 或由 items 推导）+ 压缩时重渲染最新值 + fork 时重置/重渲染；**但不能像 §11.8 那样只说“WorldState 不纳入 v1”而完全不定语义**，因为现有应用行为已依赖它（见 §6 阻塞项 A）。

---

## 3. rollout pagination / rollout reconstruction 的边界

### 3.1 Codex 是否要求全量 rollout 读取重建？

**不是。Codex 分三种读取目的：**

**【源码】① 模型恢复/重建（paginated）：有界反向扫描**
- `load_latest_model_context` 文档：paginated JSONL 用 reverse scan；停在最新一条同时有 `replacement_history` 与 `window_number` 的 `CompactedItem`，返回该 compaction + 更新 suffix；若最新 compaction 缺任一字段，则扫到 rollout 开头。压缩 segment 先解码再按原 JSONL offset 定位；legacy 非 paginated 走完整 history 路径（`thread-store/src/local/model_context.rs:40-66`）。
- `ModelContextScan::push`：`requires_full_replay` 一旦遇到不可作边界的 compaction（缺 replacement_history 或 window_number）就置 true 并继续到开头；只有同时具备二者才 `Complete`；`finish` 反转成时间序（`rollout/src/model_context.rs:19-78`）。
- `select_input_compaction`（core 重建侧）：从后向前找最新 `Compacted`；若其 `replacement_history` 缺、`window_number` 缺，或（非 Paginated 时）`resume_metadata` 缺 → 返回 None，不得改用更旧 compaction，于是 `replay_items = rollout_items` 全量回放（`core/src/session/rollout_reconstruction.rs:62-93,258-282`）。**注意：模型重建仍是一条“从最新往前的可恢复后缀”，不是任意分页；但只要有完整新的 compaction，就不需读旧 prefix。**
- `load_for_fork`：在 `history_base` 处截断 lineage 后对截断后的 lineage 做有限反扫；若 session meta 缺 multi_agent_version，则反向扫描到最新携带 version 的 context 即停，不保留完整回放（`thread-store/src/local/model_context.rs:143-169`）。
- 解析时 `parse_model_context_item` 会去掉重建不需要的字段（如 `CommandExecution.aggregated_output`、MCP result/arguments），完整记录用于展示/导出；`StoredModelContext` 注释明确“Stores may omit earlier records and fields that reconstruction doesn't need. Read the original history when you need complete persisted records.”（`rollout/src/model_context.rs:81-105`；`thread-store/src/types.rs:218-225`）。

**【源码】② UI/历史读取（paginated）：SQLite 投影 + 游标分页，无需拉整条 rollout**
- `ListTurnsParams { cursor, page_size, sort_direction, items_view }` → `TurnPage { turns, items_revision, next_cursor, backwards_cursor }`；`ThreadHistoryHead` 给出最新 turn/item 的反向 cursor 与 `items_revision`；`ListItemsParams` 支持 `item_ids/turn_id/position(Cursor|ItemAnchor)/page_size/sort_direction/sort_key(ordinal)/update ordinal boundary` → `ItemPage`；`ListTimelineParams` → `TimelinePage`（`thread-store/src/types.rs:548-735`）。
- 读路径：`list_turns` 先 `prepare_paginated_read`、`validate_page_size`，用 `LineageWalk::for_history_page` 沿 lineage 走 segment，`page_turn_rows` 用 SQL 分页查询，直到拼满 page_size 或 segment 用尽，并处理 newer segment 的 shadowing turn；`page_item_rows` 同；`read_history_head_from_segments` 只取每段 max ordinal（`thread-store/src/local/thread_history/read.rs:128-169`；`segment_paging.rs:107-160,169-270`；`page_segments.rs:21-64`）。
- 游标含 `requested_thread_id`、`rollout_ordinal`、`include_anchor`、`CursorScope::{Turns, ItemsByCreatedAtOrdinal, ItemsByUpdatedAtOrdinal}`，即游标绑定 thread 与排序作用域；读侧基于 SQLite 已物化的 turn/item 投影（`thread_history/read.rs:36-55,107-124`）。

**【源码】③ 完整原始记录**：legacy 非 paginated 加载走 `load_history_items(path)` 读全文件；免费/展示/导出及 legacy 无 replacement_history compaction 需要原始记录（`thread-store/src/local/model_context.rs:80-90`；`rollout/src/model_context.rs:81-105`）。

### 3.2 fork / revert 的前缀引用（不必复制历史）

**【源码】**
- Paginated fork：`prepare_fork` 解析 source lineage，`history_base_at_boundary(store, thread_id, boundary, lineage)` 按 `ForkBoundary::{Latest, ThroughTurn(id), BeforeTurn(id)}` 计算位置；`PreparedFork` 带 `history_base` 与 `model_context`（`thread-store/src/local/paginated_fork.rs:18-110,119-207`）。新 thread 的 recorder 创建时 `with_history_base(history_base)`、`with_rollout_id(rollout_id)`，子 rollout 只引用保留前缀，不复制（`thread-store/src/local/paginated_fork.rs`；`revert_thread.rs:126-145,193-198`）。
- Revert：`RevertThreadParams { thread_id, before_turn_id, multi_agent_version }`；`thread_processor` 只接受 Paginated（`app-server/.../thread_processor.rs:2458-2485`），等旧 runtime shutdown/drain、记录 unread receipt、移除 thread、取消 outgoing；`thread_store.revert_thread` 创建新 immutable rollout 文件（`history_base = history_base_at_boundary(BeforeTurn)`，`rollout_id = ThreadId::new()`），persist/shutdown 后 `state_db.replace_rollout_path_if_current(thread_id, expected_path, replacement_path)` CAS；失败删新文件返回 `Conflict`；成功后 reload 同 thread id（`app-server/.../thread_processor.rs:2559-2671`；`thread-store/src/local/revert_thread.rs:15-18,85-155`）。
- **【源码/推断】** Codex 的 lineage 让“一个逻辑 thread 的历史”分布在多个只读 rollout 文件；历史页读取要沿 lineage 拼 segment，跨 fork/revert 后仍能按 thread 读完整历史。旧文件永不重写；唯一可变是 SQLite 指针。

### 3.3 v7.4 的 per-session RDB + items/checkpoints 与之相比丢失什么

**【源码】v7.4 已有的等价/更强面：**
- 模型可见历史由 `checkpoints.replacement_item_ids_json`（数组顺序）+ suffix（`history_sequence > installed_through_sequence` 且不在向量）直接得出；无 checkpoint/最新 checkpoint 损坏才 `pathRawItems(install_artifact=false && !excluded)`（v7.4:57-63）。恢复只需指针 + 行查询，不需要反向扫 JSONL 或重放旧 raw prefix；checkpoint 损坏不回退旧 checkpoint（与 Codex `select_input_compaction`“不得改用更旧 compaction”一致）。**【推断】** 就模型恢复的读放大/确定性而言，v7.4 至少不弱于 Codex paginated 反扫。
- raw items 永久保留、`install_artifact` 加 `item_delivery` 过滤，保留原始审计；fork 通过派生 checkpoint 引用祖先 items（不物理复制 raw）+ T2 自有新 items，T1 archived 只读（v7.4:25-33,54-62,74-99）。

**【源码/推断】丢失或未定义的部分：**
1. **turn / timeline 级读模型与状态元数据：** Codex 有物化 `thread_turns`/`thread_items` 投影、`StoredThreadItem`（turn_id、item_id、status、created_at_ms、started/completed、payload）与 turn 状态/错误/时长；v7.4 只有 `items`（含 `turn_id`/`created_at`，但无 started/completed/status/error/duration、无 projected ThreadItem 快照）与无 turn 表的 `events`。UI 要做“按 turn 分页/展开、失败轮次样式、耗时”需从 items/events 再推导或补表（v7.4 §1 无 turns 表；§8 仅“≤500 行分页”的 SQLite 纪律）。
2. **游标/修订号/反向分页：** Codex 游标绑定 thread + scope + ordinal，分页结果带 `items_revision`；`ThreadHistoryHead` 给最新 cursor；跨 segment 处理 shadowing/继承可见性。v7.4 未定义对外读 API、cursor 格式、`items_revision`/并发写时读一致性；`visibleHistory` 是压缩/投影用的单线程公式，不是分页读模型。
3. **跨 fork lineage 的扁平历史页：** v7.4 读旧分支只能是 `pathRawItems(T)` 沿 parent 链逐 edge 拼接（v7.4:54-55），没有持久化的 flattened path/view，也没有“子 thread 的页面自动包含继承前缀”的公开读模型；长 fork 链/大前缀的读性能与分页边界需自证。Codex 用 lineage + SQLite 物化/分页处理。
4. **“原始记录”与“重建省略字段”的分离：** Codex 可以原始记录完整（事件/显示），重建时只读有界后缀且可省字段（`rollout/src/model_context.rs:1-4,81-105`）；v7.4 的 items 同时是模型历史与唯一原始记录，且 function_call_output 可见正文是 live 截断版（full 在 external payload）；UI 展示/导出完整工具输出需要 join full payload，且没有 Codex 式的 display-only 投影。
5. **跨会话/全局检索：** Codex 有 global state DB + thread metadata 索引（`thread-store` 上层）；v7.4 是 per-session 加密 RDB，跨会话列表/搜索只能在 `ctx_catalog.db`/各库汇总，设计未展开（v7.4 §1 只有每会话表）。

**【推断】** 如果 Guncat 的 UI 只需要“按当前 active thread 从旧到新分页展示 items”，v7.4 加一个 `(thread, history_sequence)` keyset 查询 + 明确 `visibleHistory` 分页语义即可补上，不必照搬 Codex 的 JSONL lineage；但若产品要求“像 Codex 一样同 thread 跨 revert 连续历史页/同 thread id 回退”，则 §4 的 fork/revert 语义需要先调整。**这是范围声明里“rollout pagination 排除”的合理边界：排除 Codex 文件级 paginated rollout 实现可以，排除“读侧分页/游标设计”不可以。**

---

## 4. legacy `ThreadRolledBack` / revert 迁移路径

### 4.1 `ThreadRolledBack` 的真实语义与出现位置

**【源码】**
- 协议注释：“Legacy persisted marker for dropping the last N user turns. Retained for replay of existing rollouts; live rollback operations are unsupported.”（`protocol/src/protocol.rs:1588-1591`）。
- 回放正序：遇到 `EventMsg::ThreadRolledBack` → `history.drop_last_n_user_turns(rollback.num_turns)`（`core/src/session/rollout_reconstruction.rs:642-647`）。
- `drop_last_n_user_turns`（`core/src/context_manager/history.rs:1214-1321`）：
  - `num_turns==0` no-op；找 history 的 instruction turn 边界 `user_positions`（普通 user message 与结构化 inter-agent instruction 等）；无 user turn 时 no-op；
  - 切点 = 从尾部倒数第 N 个 user turn 位置；N 超过现有 user turns 则从第一个 instruction turn 前切（保留其前的前缀）；
  - `trim_pre_turn_context_updates` 把紧贴切点的 pre-turn context update 一并裁掉；若切点落有 `acceptance_order`，把 `>= boundary` 的 assistant message / function call 也排除（避免同一 turn 内 steer 后提前记录的输出残留）；
  - 联动 `retained_context.rollback(...)`（按 acceptance boundary 或 turn ids 撤授权证据，否则置 incomplete）；review_history 同步 `truncate_before`；移除首 turn 时对 `developer` 中 ModelSwitch/PersistentMode 等需重建的片段做清理（`:1235-1285,1287-1320`）。
- 逆序扫描：`ThreadRolledBack { num_turns }` 累加 `pending_rollback_turns`；`finalize_active_segment` 遇到含 user turn 的段且 pending>0 时整段丢弃并减一（被 rollback 掉的段不参与 history checkpoint/window/settings/world-state 恢复）（`core/src/session/rollout_reconstruction.rs:126-188,373-378`）。
- fork/truncation：`user_message_positions_in_rollout` 在扫描时对 `ThreadRolledBack` 做 `truncate(len-num_turns)`，使 user positions 按 post-rollback 历史计算（`core/src/thread_rollout_truncation.rs:40-77`）；`truncate_rollout_before_turn_id` 若 cut 之后有 rollback marker，会重算 canonical turns 检查 `before_turn_id` 是否仍存在（`:235-260`）。
- 迁移：`rollout_migration` 把 legacy rollout 转成 paginated canonical 格式时，`rollback_plan` 专门处理 legacy rollback：“Legacy rollback removes logical instruction turns, not a physical suffix of the rollout file”，逐条给 SQLite 可见性归属并联动 retained context/checkpoint/window；若 canonical writer 遇到没有 rollback plan 的 marker 直接报错 `"rollback marker reached canonical writer without a rollback plan"`（`thread-store/src/local/rollout_migration/rollback_plan.rs:1-8,481+`；`canonicalizer.rs:141-145`；`rollback_replay.rs:57-59`）。
- 其他消费者：app-server 协议历史投影 `handle_thread_rollback` 按 turn 列表截断（`app-server-protocol/src/protocol/thread_history.rs:1493-1514`）；app-server bespoke 事件忽略它（`app-server/src/bespoke_event_handling.rs:1300`）；MCP resource_origin 跟踪 rollback（`codex-mcp/src/resource_origin.rs:127`）；guardian evidence 处理它（`ext/guardian-v3/src/evidence.rs:361`）。
- **【源码检索事实】** 全仓 `.rs` 中未发现构造/发送 `EventMsg::ThreadRolledBack` 的运行时生产点（仅协议枚举、测试、回放/迁移/投影/handler 消费；对照 research/44 第 11 条与 research/46 第 7 条）。

### 4.2 当前运行时回退与 fork 的差异

| 操作 | thread id | 历史存储 | 旧历史 | 副作用 |
|---|---|---|---|---|
| legacy `ThreadRolledBack` | 同 thread（回放语义） | 标记留在旧 rollout；重建/fork/迁移时逻辑裁剪 | 物理保留；标记被重放/迁移消耗 | 无回滚 |
| 当前 `thread/revert` | **同 thread id** | 新建 immutable rollout 文件，`history_base` 引用保留前缀，`before_turn_id` 为排除起点；CAS 切换 SQLite `rollout_path` | 旧 rollout 文件保留不删；失败 CAS 只删新文件返回 Conflict | 不撤销文件/命令/网络等外部副作用（`session/mod.rs` 注释/revert 代码；research/44 §3.5） |
| `thread/fork` | **新 thread id**（`reserved_thread_id`；`forked_from_id=source_thread_id`） | 子 thread 新 rollout；paginated 时 `prepare_fork` + `history_base` 引用前缀；prepared fork 仍走 `ForkSnapshot::Interrupted` 可能写 interrupted marker/TurnAborted | 原 thread 保留 | 无回滚 |
| Guncat v7.4 `ForkThread` | 新 thread id T2；旧 T1 archived 只读 | 同一 RDB：T2 自身 items 从 C+1 起；派生 checkpoint 引用父/祖先 items；M_T2/S 新 item，facts 复制为新行 | T1/T0 审计保留；无 ActivateThread 写回旧分支 | 不撤销外部副作用（v7.4 未重复声明但应与 Codex 一致，需明示） |

**【源码】** revert 的 reload：`reload_paginated_thread` 从 store 读回截断后的 history、`resume_thread_with_history`（同一 thread id）、恢复 settings、重写 settings checkpoint、发 `ThreadSettingsUpdated`、启动 replacement listener；`thread/revert` 要求 Paginated 且非 ephemeral（`app-server/.../thread_processor.rs:2458-2490,2658-2810`）。

### 4.3 哪些必须支持、哪些可从 v1 排除且不破坏长程正确性

**【推断】**
- **必须支持（v7.4 已覆盖）：** 新路径的回退/分支等价能力——以可见 item 为边界创建新 branch，旧分支只读审计、禁止 in-flight 工具/attempt、facts 按前缀过滤复制并记 incomplete、外部副作用不回滚的 UI 说明；安全边界（`active_run_id IS NULL`、无 open/prepared/armed/unknown）避免“回退后迟到结果污染新分支”。这些是 v7.4 ForkThread（v7.4:65-99）的职责，也是长程正确性的关键。
- **可从 v1 排除：** legacy `ThreadRolledBack` **导入/回放**，前提是 v1 明确“不导入 Codex 旧 rollout、不迁移带 rollback marker 的旧文件”。对全新 RDB/全新会话，不会产生该 marker；排除不破坏新历史正确性。排除仅限“导入”，不能宣称“Codex 当前回退就是 marker”（当前运行时是 `thread/revert`）。
- **若 v1 需要导入旧 Guncat 对话 JSON：** 旧 Guncat 没有 ThreadRolledBack marker，只有 UI 消息/旧 ContextCheckpoint/retained requirements（research/63 §2-4）；可按普通历史迁移为 items（或只作只读展示），不需要 legacy rollback 语义；但旧 compaction summary/retained 不应伪装成 v7.4 的 replacement checkpoint，需一次性明确映射。
- **若未来要导入 Codex rollout：** 必须实现的不只是“丢最后 N 条记录”，而是 turn 边界规则（contextual developer/user、paired ResponseItem+UserMessage、inter-agent、compaction replacement）、与 compaction 的交错、`retained_context` 回滚、`acceptance_order` 修正、fork 边界重算、迁移 canonical 化；否则回放会保留已被回滚的 turn，属静默错误。结论：**把 legacy import 列为 v1 非目标可以，但必须写明“若导入旧 Codex rollout 则须先另立范围”，否则未来会变成兼容性陷阱。**

### 4.4 v7.4 同 thread 新 rollout/CAS vs fork 新 thread 的差异

**【源码/推断】**
- Codex `thread/revert` 保持同 thread id，因此客户端的 thread 订阅/未读状态/设置/后续继续都在同一对象上；历史前缀通过新 immutable rollout + `history_base` 引用，旧文件保留；回退后仍是同一个 thread 的“当前后缀被截短”视图（`app-server/.../thread_processor.rs:2622-2671`；`thread-store/src/local/revert_thread.rs:15-18,85-155`）。它是“截断当前 thread 历史”的操作，不是分支。
- Codex `thread/fork` 是新 thread id + `forked_from_id`，用于平行分支；`thread/revert` 不可当成分支保留旧后缀（旧文件在磁盘但逻辑 thread 只指新 rollout；要保留旧后缀继续只能 fork 原 thread 或依赖外部文件）。
- v7.4 `ForkThread` 同时承担“编辑/重生成/从工具尾分支”和某种程度上的“回退重做”：新 thread T2（新 id），T1 archived 只读；旧分支保留可读但不激活。它没有 Codex 同 thread 的物理 CAS/新 rollout 文件（单 RDB 单会话内不存在 per-thread rollout 文件），也没有 `thread/revert` 那种“同一 thread 截短并继续”的语义；如果 UI 以 `conversation_state.active_thread_id` 为当前会话，效果上可近似“回退并切换”，但**旧线程不可再写**（v7.4 明确 v1 不提供 ActivateThread）。重复回退会在 RDB 留下链式 archived thread 与派生 checkpoint，需明确列表/展示与存储清理策略（v7.4 §8 清理只清旧 checkpoint/facts，不删 archived thread raw items）。
- **【推断】范围判断：** v7.4 的 fork 新 thread 方案对“长程正确性”没有天然缺陷（items 不可变、安全边界、facts 复制过滤、旧分支只读），但它改变了产品语义；这需要用户/产品裁决，而不是用范围声明一句话带过。若产品要求“回退后同一会话身份/同 thread 继续”，需补同 thread 截断方案（等价 Codex revert/新 rollout 指针或 RDB 内新 checkpoint/新 thread 指针 + 会话 id 映射），否则 §11 应明确“v1 的回退=新 thread 分支，旧分支不可恢复写”。

---

## 5. 多模态 / 推理 / 工具输出截断：live vs rollout，及 v7.4 覆盖度

### 5.1 工具输出：live 截断 vs rollout 完整 vs replay vs 压缩

**【源码】**
- 记录进 live history 时截断：`ContextManager::record_annotated_items` 注释原文“Tool output truncation applies only to live history, preserving full rollout payloads.”；`record_item_with_metadata` 克隆 envelope，对 `FunctionCallOutput`/`CustomToolCallOutput` 的 `output` 调用 `truncate_function_output_payload`，用 `with_serialization_allowance(policy)`（policy×1.2）或 metadata 已有 `history_truncation_token_limit` 作为 token 预算，再 push 到 `self.items`（`core/src/context_manager/history.rs:806-833,902-951`；`utils/output-truncation/src/lib.rs:48-52`）。
- 写入 rollout 的是原 envelope：`record_prepared_items` 先把 tool output envelope 写入 `history_truncation_token_limit = with_serialization_allowance(policy).token_budget()` 的 metadata，然后 `history.record_annotated_items(&mut items, policy)` 只改 live 副本；随后 `items.into_iter().map(RolloutItem::ResponseItem)` 持久化**未截断原 payload**；truncation policy 来自 `model_info.truncation_policy`（默认 `TruncationPolicyConfig::bytes(10_000)`）（`core/src/session/mod.rs:4544-4567,4671-4677,4735`；`protocol/src/openai_models.rs:384-404,1371`）。
- replay 重新截断：`replay_annotated_item` 走 `record_item_with_metadata`，看到 metadata 的 `history_truncation_token_limit` 则按该 token 上限重截，保证恢复后的 live 与原始 live 截断一致，而 rollout 原 payload 仍完整（`core/src/context_manager/history.rs:881-900,916-925`；`core/src/session/rollout_reconstruction.rs:616-618`）。
- 摘要/压缩请求：local 用 live history 的 `for_prompt_annotated`（已截断版）；remote 在请求前 `trim_function_call_history_to_fit_context_window`：估算 history+base instructions 超 `context_window` 时，从最新项向前，对非 client-retained 的 `FunctionCallOutput/CustomToolCallOutput/ToolSearchOutput` 把 body 改为 `CONTEXT_WINDOW_TRUNCATED_OUTPUT_MESSAGE = "Output exceeded the available model context and was truncated"`（ToolSearchOutput 清空 tools），只改 `history` 克隆/压缩请求副本，不改 live/rollout（`core/src/compact_remote_history.rs:19-20,112-169,171-184,226-231`；`core/src/compact_remote_v2_attempt.rs:112-127`；后台 `capture_background_input` 同用 `:398-420`）。
- **【源码】** 因此 Codex 的契约是：**模型始终看到（截断后的）live 输出；rollout 原记录永不因 live 截断而丢失；恢复按保存的预算重建同样的 live 截断版；压缩输入不发送完整巨大输出。**

### 5.2 推理（reasoning）

**【源码】**
- `Reasoning` 是 `ResponseItem` 变体，作为普通 item 写入 live history 与 rollout（`stream_events_utils` 路径见 research/44 §1.3；`ResponseItem::Reasoning` 被 `client.rs` 特殊处理）。
- 请求投影：OpenAI 请求带 `include: ["reasoning.encrypted_content", ...]`；非 OpenAI provider 的通用清理会清 `encrypted_content`、内部 metadata、`encrypted_function_args`，但**显式例外保留 `ResponseItem::Reasoning` / `Compaction` / `ContextCompaction` 的 encrypted content**（`core/src/client.rs:1470-1500`）。**【推断】** 这是为了跨请求回传推理密文/opaque checkpoint；对多协议 Guncat 不可盲目照搬，必须按 provider/protocol 能力决定是否回传/剥离（v7.4 `projectVisible` 已有“剥离不兼容绑定”的方向但尚无 reasoning 字段细则，research/63 §6.2）。
- 压缩时 reasoning 不属保留谓词（`is_retained_for_remote_compaction_v2` 只保留 client items/agent message/user message；`retained_client_items` 同）；local `build_compacted_history_with_limit` 只挑 retained client items、user messages、ActiveInputContext、summary，不保留普通 reasoning。因此普通 reasoning 在压缩后被丢弃，除非它作为 `retain_across_windows` 等 pinned 项、在 ActiveInputContext 中，或作为 `raw_tail`/`T_tail` 的一部分保留在末尾（与 research/44 保留项语义一致；`compact_remote_v2.rs:669-715`；`compact.rs:768-888`）。**【推断】** v7.4 的 T_tail 包含 reasoning、raw_tail 原样保留、prefix 中旧 reasoning 不进 replacement，与 Codex 的“压缩后普通 reasoning 不保留、尾部未回答工具块保留”方向一致。

### 5.3 图片/音频（多模态）

**【源码】**
- 图片作为消息/工具输出的内容块存在于 live history 与 prompt；`for_prompt_annotated` 先 `normalize_history(input_modalities)`：补齐缺失 call output、移除 orphan output、`strip_unsupported_media(input_modalities, items)` 按模型输入模态剥离不支持的图片/音频；`replace_unresolvable_media_files` 把不可用文件图片换成占位文本；`project_file_audio_for_prompt` 投影被拒绝的 file audio（`core/src/context_manager/history.rs:957-990,1444-1473`；`core/src/context_manager/normalize.rs:93-188,261+`；`core/src/context_manager/media_availability.rs:19+`；`image_preparation.rs` 常量 `image content omitted...`）。
- 图片预处理：`image_preparation.rs` 有 model/replay 两种模式；对图片尺寸/失败/low detail/remote URL 等有固定占位文本；prepared image 可上传 AttachmentStore，并在 history 中附 `ImageResizeNotice`（`core/src/image_preparation.rs:48-70,90+`；`compact_remote_history.rs` 的 `is_attached_notice` 与 ImageResizeNotice 关联 `:89-108`）。
- rollout：图片可以 inline data URL 或 private blob reference 存盘（`RolloutImageMode::{Inline, BlobReferences}`；`RolloutImage` 支持 data URL/bare base64/引用格式；`ThreadPersistenceMetadata.rollout_image_mode`）；paginated replay 时 `hydrate_history_images` 按源 rollout 的 owner 从 DB 恢复图片，不可用则用 `UnavailableRolloutImages` 替换成缺失占位（`rollout/src/recorder.rs:95-105`；`rollout/src/images.rs:1-12`；`thread-store/src/types.rs:68-74`；`thread-store/src/local/rollout_image_hydration.rs:17-28`；`rollout/src/image_fields.rs:1-30`；`thread-store/src/local/model_context.rs:172-186`）。
- 压缩时图片保留：remote `build_v2_compacted_history` 使用 `RetainedImageBudget::Enabled`（feature 开启时），`select_retained_items` 计 retained image count、媒体边界截断、单组图片/文件音频分别计费；显式 pinned/client-authored developer message 用完整 item 计费且禁用 image budget；installer 把 `retained_images` 记入 analytics（`compact_remote_v2_installation.rs:231-243,315-318`；`compact_remote_v2.rs:775-840`；`compact_remote_v2_media.rs:1-40`）。local `build_compacted_history_with_limit` 调 `retained_client_items`（默认 `RetainedImageBudget::Disabled`），旧 user message 只有全为 `InputText` 才整条保留，否则只保留文本部分（丢图/音频）（`compact.rs:768-840`；`compact_remote_v2.rs:640-650`）。
- **【源码】结论：** Codex 的图片不是“截断文本”，而是 **按模态投影/占位 + 压缩媒体预算 + rollout owner-checked 恢复**；工具输出里的图片与文本一样受保留/预算逻辑影响（`retained_input_image_count` 同时统计 Message 与 FunctionCallOutput content 中的 InputImage，`compact_remote_v2.rs:717-737`）。

### 5.4 v7.4 的 raw_tail/工具尾覆盖了什么、缺什么

**【源码】v7.4 已覆盖：**
- 工具输出 live 截断版本入 `function_call_output` item payload，完整输出存 `meta_json.full_payload_id` external payload；raw items/全量 payload 永不自动删；摘要输入用 live 截断版（v7.4:25-26,272,337,366）。
- `T_tail` = 最后一个含 tool calls 的 assistant 响应块（含 reasoning/assistant/function_call 到该批全部 outputs），其后无 assistant_message 时整体不可拆分、原位置留在 raw_tail；`raw_tail` 按 E 原投影顺序保留 cut 之后所有 items（含 pending/T_tail/普通 raw），不重排（v7.4:160-201）。
- 摘要前缀不含 `T_tail`/pending，摘要输入不含 raw_tail（v7.4:165-187）；pinned 源在 raw_tail 时 M_new 用指针行避免重复原文（v7.4:179）。
- replacement 向量顺序 `[M_new] + R_user + [S_new] + raw_tail`，旧 reasoning/工具输出在 prefix 中自然不进新向量（除 R_user 保留的 user 原文/旧 summary 文本进摘要输入）（v7.4:184-187）。
- 因此 **“工具尾/raw_tail 不被摘要吞掉、live 截断版随压缩保留、完整输出外置”** 已覆盖；在普通工具输出场景，与 Codex 的 live/rollout 分离语义目标一致（差异是 Codex rollout 保留原 envelope 并靠 metadata 重截，v7.4 直接存 live 截断版 + external full，且 DB 中可见文本即规范）。

**【源码/推断】v7.4 未覆盖或需补：**
1. **图片/附件的完整语义：** `items.kind` 无 image/attachment 类；`payloads` 虽有 `blob_body` 但无图片项生命周期/模态投影/不可用占位/压缩重注入预算/跨协议回退规则。Guncat 现有 `view_image` 工具会返回图片附件（`WorkFileService.ts:42-52,1655-1737,2688-2690`），`LoopMessage` 有 `imageDataUrl/imageFileId/imageUrl/imageBytes/imageMime/imageName`，用户消息图片只对最近 3 条重注入（research/63 §0、§6.1）；若 v1 不建模，需**显式降级/禁用**并告知能力边界，否则长程图片任务（pdf_to_images→view_image）会断。
2. **reasoning 签名/加密字段的协议映射：** v7.4 只有 `projectVisible` 抽象剥离“不兼容 reasoning/encrypted/signature/extra”并记录 `droppedBindingIds`（v7.4:257）；没有各协议（DeepSeek reasoning_content、Anthropic thinkingSignature/redactedThinking、Responses reasoningItems）的保存/回传/剥离细则与测试。research/63 §6.2 已指出当前 Guncat 重建一律 `discardBoundReasoningState()`。
3. **摘要输入超窗策略：** Codex remote 用 compaction-only tool output 占位重写来容纳；v7.4 选择 `BLOCKED_SUMMARY_WINDOW`（最小前缀仍放不进 summaryWindow，v7.4:126,176）。这是更严格、可预测的设计，但 Guncat 长任务里大量工具输出可能让摘要前缀装不下；需要明确默认 `summaryContextWindowTokens`/摘要模型，或补一条“仅摘要输入可见的受控 tool output 降级”（不得改 transcript），并验证不出现真实任务无法压缩。**【推断】属阻塞/至少高优先设计项。**
4. **`payloads` 对多模态的缺省：** 当前 `payloads` 的 `kind`/`text_body`/`blob_body`/`content_hash` 未规定 image 与 encrypted reasoning 的区分；若把图片塞 blob 但无 item kind/投影规则，`projectVisible`、摘要估计、外部文件 GC 均无依据。
5. **工具输出截断策略差异：** v7.4 `toolOutputInlineBudgetTokens` 默认 `min(8000, floor(0.10*hardWindow))`（v7.4:272），Codex 是模型目录 `truncation_policy` 默认 10,000 bytes×1.2 + token limit replay；v7.4 是移动端可配置增强，需标注非 Codex 同款（v7.4 已标为 profile 配置；无冲突）。**[推断] 需在验证中实测该预算对代码/文档/表格任务是否足够。**

---

## 6. 结论：v7.4 §11.8 范围声明是否合理？必须补/可延后/阻塞项

### 6.1 对四项排除的判断

1. **remote opaque compaction 排除出 v1：合理。**
   - 理由：Codex 只在 OpenAI/Azure Responses 默认声明 V2；Guncat 是多 provider/多协议移动端，opaque checkpoint 不可本地解析、不能跨模型/协议复用、与 v7.4 “Memory Facts/model-agnostic summary”目标冲突。v7.4 的本地摘要 + checkpoint 文本完全可覆盖同等能力。
   - 条件：在 §11.8 不只写“remote opaque compaction 不纳入”，还应写“v1 不接受服务器 opaque checkpoint item；所有跨模型/多协议压缩结果必须是本地可读 summary 文本；若未来接 provider-side compaction，需新增 opaque item kind、provider/model/protocol 能力绑定、禁止跨协议复用、结构校验与恢复回退规则”。同时可借鉴 Codex 的 structural validation + usage-before-install（§1.5）。
2. **WorldState 排除出 v1：仅“完整 Codex WorldState 引擎”可延后；不能连最小 host 上下文通道一起排除。**
   - 理由：Codex 的 WorldState 不是可选装饰，它承担环境/权限/工具/指令的首次注入、变更 diff、压缩后重渲染、恢复 baseline。v7.4 目前对 `host_context`/`system_context` 没有规则；而 Guncat 现有 `appendRuntimeSnapshotIfNeeded`/project instructions 已经把同类状态当作 user 消息写进历史（Guncat 源码见 §2.6）。完全不处理会导致现有功能回退、或压缩后当前文件树/todo/项目约定丢失/重复膨胀，直接触碰“内核唯一权威”。
   - 建议：v1 定义“最小 host context”：① 一个只读 host 生成的文本快照项（日期/工作区文件树/todo/goal/schedule）与项目指令项的明确 kind/source/authority；② latest-wins 更新规则（仅变化时新增/或替换指针），明确是否进 transcript、是否参与摘要；③ 压缩安装时由 host 重渲染最新快照并放在 raw_tail 后/向量合适位置（或明确作为 raw item 保留），确保压缩后仍可见；④ fork 时按当前工作区重新渲染进 T2 而不是复制旧 T1 快照；⑤ 估算与预算上限，防止文件树膨胀；⑥ 明确这些 host 文本不是用户/模型事实，不进 Memory Facts/pinned（除非用户显式 pin 真实用户消息/问答），也不被模型改写。**“Codex 权限/exec policy/command sessions/tool namespace/merge-patch 快照”可延后。**
3. **rollout pagination 排除出 v1：作为“Codex 文件级 paginated rollout/lineage 实现”合理；但“读侧分页/游标/可见历史”不能排除。**
   - 理由：v7.4 per-session RDB + checkpoint 指针 + items suffix 恢复模型历史无需全量 rollout 重放；比 Codex JSONL lineage 更简单。但 UI 需要按 thread/时间顺序分页读取（文件树/todo 快照本身也是用户消息，历史会很长）；v7.4 只定义了内部 `visibleHistory` 公式和 SQLite 分页纪律，没有对外 cursor、items_revision、跨 fork 祖先链的可见页，也没有 turn 汇总/状态。建议补一个最小的按 `(thread, history_sequence)` keyset 分页读模型（含是否展开祖先路径、可见旧分支的规则、cursor 失效/修订号），并明确不需要 Codex 的 `history_base`/rollout 文件。
4. **legacy `ThreadRolledBack` 导入排除出 v1：合理，但必须写成“非目标 + 前置条件”。**
   - 理由：当前 HEAD 无运行时生产点，只是旧 rollout 回放/迁移/投影语义；全新 RDB 会话不会产生。v1 用 ForkThread 安全边界 + 旧分支 archived 只读已能满足长程正确性（不回退外部副作用、禁止 in-flight 污染）。必须明确：v1 不导入 Codex 旧 rollout；若未来导入，必须先实现 turn-boundary 语义（不是物理尾删）、compaction 交错、retained context 回滚、fork 边界修正与迁移计划；否则会静默保留已回滚内容。旧 Guncat 会话 JSON 没有该 marker，迁移不影响此判断。

### 6.2 会阻塞开工/集成前必须补的项

> 这些不是“v1 范围声明”能替代的；未闭合前不应把 v7.4 当作可开工的完整实现规格（与 research/63 §6/§7 一致）。

- **B1（阻塞，产品+设计）：fork/revert 产品语义。** 明确 v7.4 的 ForkThread（新 thread id、旧 T1 永久 archived、无 ActivateThread 写回）是否满足产品对“编辑用户消息/回退/重生成”的交互与同一会话身份要求；若不满足，需补同 thread 回退方案（Codex `thread/revert` 同 thread 新 rollout/CAS 或等价 RDB 指针切换）。同时把“外部副作用不回滚”写成强制 UI 提示。（§4.4）
- **B2（阻塞，集成设计）：最小 host context/WorldState-lite。** 定义 Guncat 现有运行时快照（日期/文件树/todo/goal/schedule）、项目指令（24k 截断/来源/非权限）、skills/工具清单变化的 item 化或等效通道，及压缩/恢复/fork 语义与预算；否则现有行为丢失或内核外写 messages。（§2.6、§6.1.2）
- **B3（阻塞，设计+验证）：多模态/附件与 reasoning 绑定。** 要么在 v7.5 补 image/attachment item kind、存储、projectVisible 模态投影、缺失占位、压缩媒体预算/重注入、跨协议规则；要么在 v1 明确“无图片输入/无 view_image 附件”，并同步 UI/工具面限制（否则当前 Guncat `view_image`/附件功能直接不可用）。reasoning 签名/加密字段需按协议给出保存/回传/剥离规则与测试（不能只留一句 `projectVisible` 通用剥离）。（§5.2-5.4；research/63 §6.1-6.2）
- **B4（阻塞/至少高优先，验证）：摘要输入超窗与 usage 记账闭环。** 给出 `summaryContextWindowTokens`/摘要模型默认值、真实 240+ 步长任务（大量工具输出）摘要能否 fit 的估算/实测；决定是否允许“仅摘要输入可见的受控 tool output 占位”（仿 Codex `trim_function_call_history_to_fit_context_window`），否则 v7.4 只能 `BLOCKED_SUMMARY_WINDOW`，长任务可能卡死。另确认 compaction 完整响应但安装校验失败/STALE/rejected 时 provider usage 仍写 `usage_records`（Codex 在 completed 即记账）。（§1.5、§5.4）
- **B5（阻塞 UI 接入，可先定简单版）：读侧分页与旧数据/旧 rollout 边界声明。** 明确 UI 历史分页 API（按 thread/sequence 或 turn）、跨 fork 祖先路径的可见性/游标稳定性、旧 Guncat JSON 迁移映射；在 §11.8 明写“v1 不导入 Codex legacy rollout / 不承诺 `ThreadRolledBack` 回放”。（§3.3、§4.3）

### 6.3 可延后项（不阻塞 v1 长程正确性）

- **D1** Codex 全套 WorldState 分区/快照引擎：permission profile/approval policy/exec policy 指令、command sessions、incremental tools/top-level tools、collaboration/persistent/multi-agent/model catalog、extension contributors、deferred additional-context getter、merge-patch 快照（如果 B2 的最小 host context 用了独立简化实现，这些都可后置）。
- **D2** remote opaque compaction（仅在接入 OpenAI/Azure Responses 或类似 provider-side compaction 时另立范围；届时再补 opaque item/绑定校验/跨模型禁用）。
- **D3** legacy `ThreadRolledBack` 导入/迁移（仅在导入旧 Codex rollout 时；当前运行时与全新 Guncat store 无此 marker）。
- **D4** Codex 式 paginated JSONL rollout / `history_base` / `rollout_path` CAS 的文件级存储与 lineage 实现（v7.4 RDB 指针/派生 checkpoint 足以；只需 B5 的读侧分页）。
- **D5** Codex 的 64k carryover 保留策略、图片预算 feature、guardian/RetainedContext 授权证据、模型目录/审批扩展、command-session 状态等专属能力；v1 可按 Guncat 需求另立。

### 6.4 不做“通过证书”

以上是源码取证与范围判断，不是对 v7.4 的通过证书。结论是：**§11.8 的四项排除中，remote opaque compaction、文件级 rollout pagination、legacy ThreadRolledBack 导入可合理排除/延后（各有明确条件）；WorldState 只能排除“Codex 全套引擎”，不能排除最小 host 运行时上下文通道。** 在 B1-B5 未闭合、§11 产品裁决/真机探针/验证尚未执行前，仍不具备把 v7.4 直接移交开工的条件。本文仅提供证据输入，供主线合并为 v7.x/裁决清单与下一轮红队复核。

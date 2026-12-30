# 69 — Codex 摘要 prompt/契约与压缩测试清单源码取证

时间：2026-12-31 UTC（Round 25）
范围：只读本机 Codex `C:/Users/a1519/Documents/GitHub/codex/codex-rs`（HEAD `260a94b360`）；不写代码、不构建、不提交代码。
目的：v7.11 被 red-team 68 判定技术性 P0/P1=0，但主线自查发现 v7 的“摘要结构合法”没有定义（v7 只说自由文本 summary + 固定前缀）。本文取证 Codex 实际摘要 prompt、输出前缀与压缩测试体系，作为 v7.12 摘要契约与 design/33 测试矩阵的依据，并区分“Codex 同款”与“Guncat 增强”。

## 1. Codex 摘要 prompt 与输出（源码）

- `prompts/src/compact.rs`：`SUMMARIZATION_PROMPT = include_str!("../templates/compact/prompt.md")`；`SUMMARY_PREFIX = include_str!("../templates/compact/summary_prefix.md")`。
- `prompts/templates/compact/prompt.md` 全文是**简洁的自由文本四要求**：
  > “You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM that will resume the task.
  > Include:
  > - Current progress and key decisions made
  > - Important context, constraints, or user preferences
  > - What remains to be done (clear next steps)
  > - Any critical data, examples, or references needed to continue
  > Be concise, structured, and focused on helping the next LLM seamlessly continue the work.”
- `prompts/templates/compact/summary_prefix.md`：固定包装语（“Another language model started to solve this problem… Use this to build on the work… Here is the summary produced by the other language model…”），在 `core/src/compact.rs:426` 以 `format!("{SUMMARY_PREFIX}\n{summary_suffix}")` 拼到摘要正文前；`compact.rs:71-72` re-export；`compact.rs:676 is_summary_message` 用前缀识别汇总消息。
- **结论**：Codex 的摘要契约是**自由文本 + 固定包装前缀**，没有 Guncat 的六节结构或机器可验证 section 语法；语义完整性主要靠 prompt 约束 + 模型能力 + 工具状态本身（rollout/工作区）恢复，**不是** host-side 强校验的结构化工作状态。v7.11 说“摘要结构合法”无定义是真实缺口：要么像 Codex 一样明确“无结构校验、模型自由文本、只校验 complete/finishReason/token 上限与安装”，要么设计 Guncat 增强的结构化契约并定义校验器。v7.12 采用后者（显式标注为 Guncat 增强，不是 Codex 同款）。
- `core/src/compact.rs:281` 允许 `config.compaction_prompt` 覆盖默认 `SUMMARIZATION_PROMPT`（用户配置/自定义 prompt；测试 `manual_compact_uses_custom_prompt`）；摘要请求带 `compaction.prompt` 内容类型；`compact_tests.rs:29 local_compaction_retries_preserve_instructions_and_tool_metadata` 测试重试保留 instructions/tool metadata。
- 摘要输出的 `CompactionSummary` 文本在安装时包成 `<user>` 消息（`SUMMARY_PREFIX` + 摘要）放入替换历史；与 Guncat v7 的 `S_new` 条目/固定前缀 `[Guncat compaction summary v6]` 类似但文本不同。

## 2. 摘要/压缩相关测试清单（Codex，可作 design/33 补充）

### 2.1 `core/src/compact_tests.rs`（单元/纯逻辑）
- `local_compaction_retries_preserve_instructions_and_tool_metadata`（:29）
- `extension_window_prefix_precedes_retained_turns_and_is_not_repeated`（:279）
- `content_items_to_text_joins_non_empty_segments`（:328）
- `content_items_to_text_ignores_image_only_content`（:351）——摘要文本组装忽略纯图片内容（与 v7 摘要只发 attachment manifest、不发图片 bytes 方向一致）
- `collect_user_messages_extracts_user_text_only`（:365）/`collect_annotated_user_messages`（:410）——只取用户文本（对齐 v7 R_user 只选 user_message；附件另成组）
- `collect_user_messages_filters_session_prefix_entries`（:477）/`filters_legacy_warnings`（:528）
- `build_token_limited_compacted_history_truncates_overlong_user_messages`（:558）——Codex 会按 token 预算截断过长用户消息；**v7 明确“用户原话永不截断，单条超硬窗 BLOCKED_CONTEXT_CAPACITY（或 INPUT_TOO_LARGE）”是更严格选择，必须作为差异测试/产品确认，不能默认照搬截断**
- `local_compaction_keeps_an_ordinary_user_beside_a_pinned_user`（:661）
- `build_token_limited_compacted_history_appends_summary_message`（:682）
- `build_compacted_history_preserves_user_message_passthrough_metadata`（:705）
- `assemble_compaction_history_keeps_prefix_first_and_summary_last`（:773）/`keeps_compaction_last`（:891）
### 2.2 `core/tests/suite/compact.rs`（集成/端到端）
- `summarize_context_three_requests_and_instructions`（:539）——三请求流程与 instructions
- `manual_pre_compact_block_decision_does_not_block_compaction`（:804）
- `compact_hooks_respect_matchers_and_post_runs_after_compaction`（:870）
- `guardian_rejected_compaction_leaves_the_active_turn_running`（:931）
- `manual_compact_uses_custom_prompt`（:1011）
- `local_compaction_orders_active_context_before_pending_mail`（:1094）——active context 在 pending mail 前（与 Guncat v7 前缀压缩 pending 留在 raw_tail 的位置不同；v7 用 T_tail/raw_tail 原序；需在测试中明确）
- `additional_context_survives_compaction(remote, getter)`（:1178）
- `terminal_compaction_failure_preserves_usage_and_history`（:1611）
- `failed_compaction_preserves_history_after_restart`（:1758）
- `foreground_compaction_only_installs_and_bills_after_its_post_hook`（:1867）——hook 后才安装/计费，v7 无 pre/post-compaction hook（可延后范围，但需明确）
- `manual_compact_records_durable_and_local_token_usage`（:2009）
- `manual_compact_emits_context_compaction_items`（:2114）
- `multiple_auto_compact_per_task_runs_after_token_limit_hit`（:2229）
- `auto_compact_runs_after_token_limit_hit`（:2763）
- `auto_compact_runs_after_resume_when_token_usage_is_over_limit`（:3103）
- `pre_sampling_compact_runs_on_switch_to_smaller_context_model`（:3189）
- `pre_sampling_compact_runs_when_comp_hash_changes`（:3292）
- `pre_sampling_compact_runs_after_resume_and_switch_to_smaller_model`（:4722）
- `pre_sampling_compact_replays_only_recoverable_errors`（:3886）
- `interrupt_during_pre_turn_compaction_network_wait_preserves_prompt`（:4261）
- `auto_compact_persists_rollout_entries`（:5103）
- `manual_compact_twice_preserves_latest_user_messages`（:5407）——连续两次压缩保留最新 user 消息（v7 的 R_user/raw_tail 测试必须覆盖）
- `paginated_compaction_cold_resume_from_bounded_suffix`（:5757）
- `auto_compact_accounts_for_encrypted_reasoning(continuation)`（:6385）/`auto_compact_accounts_for_unreported_reasoning`（:6490）——推理/加密 reasoning 计入 token/恢复（v7 reasoning binding/预算需对应）
- `large_first_input_has_no_history_to_compact`（:6556）
- `pending_prompt_preserves_injected_instructions`（:6583）
- `manual_compaction_refreshes_global_instructions_for_next_turn`（:6989）
- `mid_turn_compaction_uses_refreshed_global_instructions`（:7068）
- `remote_v2_compaction_refreshes_instructions_and_preserves_them_on_cold_resume`（:7140）
- 模型切换/压缩 hash 失败回退：`pre_sampling_compact_falls_back_*`/`keeps_unknown_previous_model_for_api_key_auth_and_custom_provider`/`skips_when_either_comp_hash_is_missing` 等（:3381-4974）
### 2.3 `core/tests/suite/compact_resume_fork.rs`
- `compact_resume_and_fork_preserve_model_history_view`（:196）
- `compact_resume_after_second_compaction_preserves_history`（:351）
- 覆盖压缩→resume→fork 后模型历史视图一致；对应 v7 的 latest-only 恢复/fork 派生 checkpoint 端到端测试。

## 3. 对 v7 设计与验证的意义（事实 vs 推断）

1. **【源码事实】Codex 没有结构化摘要 validator**，只有四要点自由文本 prompt + 固定 SUMMARY_PREFIX；摘要失败/重启保持历史与 usage 是测试重点（`terminal_compaction_failure_preserves_usage_and_history`、`failed_compaction_preserves_history_after_restart`）。
2. **【设计推断】Guncat 若要做“摘要保留完整工作状态/可靠引用/失败不是静默降级”，必须自己定义 Guncat 增强的摘要契约与校验器**（并清楚标注不是 Codex 同款）；否则 v7.11 的“摘要结构合法”是悬空条款，且 `working_notes` model-only 路径无法保证决策/失败/文件/验证结果保留。
3. **【必须补入 design/33 的测试】**（Codex 已有但 v7 原矩阵缺/弱）：
   - 压缩失败/重启后历史与 usage 保持一致（含 STALE/容量/契约失败）；
   - 连续两次压缩/第二次压缩保留最新用户消息与 fork/resume 后视图一致；
   - 切更小窗口模型/恢复后触发压缩、压缩模型/hash 切换失败回退（v7 `summaryProfile`/`profile_hash` 测试）；
   - 压缩中中断/网络等待保留 prompt（v7 Cancel/FailAttempt unknown 对应）；
   - 多轮自动压缩 limit/`compactions_in_run` 边界；
   - 加密/未报告 reasoning token 预算（v7 reasoning binding + windowEstimate）；
   - global instructions/project context 在压缩/切模型/恢复后刷新（v7 hostContext snapshots 每次请求渲染的最新快照测试）；
   - `manual_compact_twice_preserves_latest_user_messages`（v7 R_user/raw_tail 连续压缩）。
4. **差异需明确/用户确认**：
   - Codex `build_token_limited_compacted_history_truncates_overlong_user_messages` 会截断超长用户消息；v7 选择“不截断、单条超硬窗拒绝”→更严格但小窗口下可能拒绝任务，需产品确认或提供摘要压缩用户原文的受控降级（不静默）。
   - Codex `foreground_compaction_only_installs_and_bills_after_its_post_hook`：v7 无 pre/post-compaction hook；v1 不做 hooks（可延后）。
   - Codex active context 放在 pending mail 前；v7 用 prefix/raw_tail/pending 保护，位置规则已在 §3.4 定义（T/P 原序），测试应固定行为不照搬 Codex 位置。

## 4. 与 v7.11 的关系

- v7.11 没有定义摘要结构/校验器；`RecordCompactionResult` 的“摘要结构合法”无法实现（§3.3/§4.8/§6/design33 多处引用）。
- v7.12 将新增 §3.6 `SummaryContract`（Guncat 增强）：固定格式、必需 sections、引用/路径/证据校验、失败/重试/usage/response_hash/幂等规则、与 R_user/pinned/M Facts 的优先级、与 plan/token 预算、与 audit/checkpoint 字段的关系；并同步 `RecordCompactionResult`、schema（summary_format/sections/raw）、§9 audit、design33 测试矩阵与 §11 产品确认项。
- 本文件不是通过证书；v7.12 摘要契约本身仍需红队反例与执行验证。

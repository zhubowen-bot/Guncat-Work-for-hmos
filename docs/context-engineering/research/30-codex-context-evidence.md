# 30 — Codex 上下文子系统源码核验与 RDB 型 v5 迁移结论

日期：2026-12-31（Asia/Tokyo）
取证对象：`openai/codex` 最新公开 `main`，commit **`cfbdbdcc4a6308425c91e70d30fca332f1bdd530`**（2026-12-28，取自 `https://github.com/openai/codex/commits/main.atom`）。
辅助对照：本机只读 checkout `C:/Users/a1519/Documents/GitHub/codex`，HEAD **`260a94b3609ae191c34b30b38e1132f6b4a22937`**（2026-12-22）。该本机树用于核对历史报告的行号来源与做全树关键词检索，**不作为最新 main 的证据**。

证据标记：

- **【源码】**：在最新 main 的指定文件与行号直接读到。
- **【文档】**：只来自仓库既有研究/设计稿或 Codex 自带的 README / 注释说明，不能替代源码。
- **【推断】**：从已确认事实推导出的工程结论，不是 Codex 的显式设计声明。

本文只新建此文件；未运行构建、测试或 git 提交。

最新 main 原文 URL 模板：

`https://github.com/openai/codex/blob/<commit>/codex-rs/<path>#Lx-Ly`

下文路径均相对 `codex-rs/`，行号均指上述 commit。为节省篇幅，正文只用 `path:line`，附录给出完整可核验链接（均含上述 commit）。

---

## 0. 结论先行

1. **Codex 不是“一个 history 数组”，而是四层对象**：模型可见的 `Vec<ResponseItemEnvelope>`（`ContextManager.items`）、带外元数据、持久化日志流 `RolloutItem`、以及压缩检查点 `CompactedItem`。后者的 `replacement_history` 保存精确替换向量，冷恢复时**原样装回**，不是重新跑摘要。
2. **“只认最新有效 checkpoint”这个说法不准确**。重建只查找**最新一个** `CompactedItem`；若它缺少 `replacement_history`、`window_number` 或（非分页模式）`resume_metadata`，则**全量回放**，绝不退回更旧 checkpoint。模型层的 `CompactionCheckpoint::latest` 也取最新，即使 malformed/unusable 也不回退旧 checkpoint。
3. **压缩是“替换 + 检查点 + 后续 append”**，不是追加一条摘要。后台候选绑定 `history_version + model_slug + comp_hash + auth_owner`；普通 append **不增加** `history_version`，后台替换保留 `prefix.len` 之后的活 suffix，所以普通 append 不使 prefix 候选失效；但安装仍须校验 generation、当前长度 `>= prefix.len`、auth、模型/hash 和 world-state prefix 语义。
4. **普通 append 不进 token/交付证明**：`history_sequence` 标识输入，`sampled_through_sequence` 只有在常规推理响应被记账覆盖时才前进；压缩/回放/失败/取消都不推进它。pending agent mail 与 scope 内新输入被保留在 summary 之后。
5. **待处理输入、steer、历史是三段式**：`TurnInputQueue` 先在内存中排队，steer 只入队并抢占当前采样；输入经 hooks 和持久化记录后才成为模型历史。另有 app-server 层 SQLite `queued_items` 保存线程级排队提交，但它不是运行中 `TurnInputQueue`。
6. **工具调用先入历史，结果按调用顺序追加**：模型响应里每个 call 在 `OutputItemDone` 当场记录；并行工具用 `FuturesOrdered` 收集，响应流结束后才把结果写入历史，因此正常路径是 `calls[0..N]` 后 `results[0..N]`，结果顺序是**调用顺序**而非完成顺序。运行时取消生成带原因文本的正常 tool output；`"aborted"` + 确定性 UUIDv5 只用于投影时补齐缺失 output。
7. **Codex 没有 v4 式的通用 Journal/Merkle/ToolExecutionIntent/DeliveryUnknown 机制**。它依赖：每线程 writer 锁 + 追加式 JSONL（普通 flush 只写页缓存，只有 realtime 同步路径才 `sync_data`）、SQLite 元数据/可重建的 paginated 投影、内存中的顺序屏障、以及恢复时确定性 replay。活跃线程的回滚不受支持；`ThreadRolledBack` 只做历史回放；`thread/revert` 是“关闭线程→新建不可变 rollout→CAS 切换 SQLite 指针”，且明确**不回滚本地文件**。
8. **移动端 SQLite 可以直接吸收其语义，而不必复制其基础设施**：用表保存 item/envelope 元数据、请求覆盖、pending 输入、tool call/result、checkpoint；用单事务和条件 UPDATE 实现“接受/物化/采样/安装/回滚”；SQLite 自带 WAL/回滚日志与原子提交，不需要自建 CommitMarker、链哈希或 Merkle 闭包。需要额外保证的是 provider 幂等/外部副作用未知这类 Codex 本身也不解决的问题，不能冒充 Codex 机制。

---

## 1. canonical history / rollout / model-visible context / checkpoint

### 1.1 数据结构与职责分层

| 层 | 类型与位置 | 保存什么 | 是否模型可见 |
|---|---|---|---|
| 模型可见历史 | `ContextManager.items: Arc<Vec<ResponseItemEnvelope>>`，`core/src/context_manager/history.rs:130-181` | 有序 Responses API items；COW 快照 | 是 |
| 带外元数据 | `ResponseItemEnvelope.item` + `CodexHarnessMetadata`，`history/src/lib.rs:68-83, 97-102, 215` | `history_sequence`、`sampled_through_sequence`、`retain_across_windows`、`compaction_model_hash`、音频/图片/保留来源等 | 否；持久化时与 `item` 分开保存 |
| 持久化日志 | `RolloutItem`，`history/src/lib.rs:476-501` | `SessionMeta`、`ResponseItem(envelope)`、`InterAgentCommunication`、`Compacted(Box<CompactedItem>)`、`TurnContext`、`TokenUsageRecord`、`WorldState`、`RetainedContext`、`EventMsg`、`RealtimeItem` 等 | 只有其中 `ResponseItem` 在投影后可见 |
| rollout trace 事件包装 | `RolloutLine`，`history/src/lib.rs:726-732` | `timestamp`、`ordinal` 与扁平化 `RolloutItem` | 否 |
| 压缩检查点 | `CompactedItem`，`history/src/lib.rs:647-667`；`CompactionResumeMetadata`，`history/src/compaction_resume_metadata.rs:20-44` | `message`、`replacement_history`、`retained_context`、`guardian_history`、window ids、`compaction_response_id`、`latest_token_usage_record`、`resume_metadata` | `replacement_history` 是新的模型窗口；记录本身不是一条普通聊天消息 |

补充：

- `CodexHarnessMetadata.sampled_through_sequence` 的注释直接写明：常规请求收到模型输出时才覆盖到该序列；压缩会携带它但不推进；永远不进模型。`history/src/lib.rs:97-104`【源码】
- `CompactionResumeMetadata` 保存 companion records 表达不了的恢复值：token ordinal、拒绝的音频 ID、环境授权、动态工具目录、observation clock floor、multi-agent version、`last_started_turn_id`、turn attribution、previous turn settings。`history/src/compaction_resume_metadata.rs:15-44`【源码】
- 模型级“加密压缩检查点”是另一种对象：`ResponseItem::Compaction` / `ContextCompaction`，其可用性要求有 id 且非空 `encrypted_content`；`CompactionCheckpoint::latest` 从 `ResponseItemEnvelope` 反向找最新一个，**即使不可用也返回它**，避免消费者跌回旧 grant。`history/src/compaction_checkpoint.rs:1-2, 15-56`【源码】
- `ContextManager` 同时拥有 `history_version`、`reset_version`、`user_message_revision`、`guardian_review_context_revision` 四个不同轴；`history_version` 只在重写时递增，`reset_version` 只在破坏性 reset/promotion 时更新。`core/src/context_manager/history.rs:153-160, 1130-1150, 1187-1193`【源码】

### 1.2 持久化与冷恢复

**写入路径**

- `Session::replace_compacted_history` 构造一个 `CompactedItem`：`replacement_history = Some(replacement_history)` 取自安装前在同一把 state 锁内克隆的 `items`；同时保存 `retained_context`、window ids、response id、最新 token usage record、完整 `resume_metadata`。`core/src/session/mod.rs:5831-5865`【源码】
- 随后一次性提交 4 条 rollout item：`[Compacted, WorldState(full), TurnContext, ThreadSettingsApplied]`。`core/src/session/mod.rs:5883-5891`【源码】
- `persist_rollout_items` 调用 `LiveThread::append_items`；失败只 log 并返回 `false`。`core/src/session/mod.rs:6279-6313`【源码】`append_items` 在每线程 live writer 锁下为 item 盖 ordinal，写入 recorder，并 `flush`；分页模式下再把 durable suffix 物化到 SQLite 投影。`thread-store/src/local/live_writer.rs:540-592`【源码】
- 但 `replace_compacted_history` 在调用 `persist_rollout_items` 后**没有检查其返回值**，最后无条件 `true`。`core/src/session/mod.rs:5891-5896`【源码】
- **重要边界**：live `state.history` 在 `persist_rollout_items` 之前已经通过 `replace_annotated_history` 替换。`core/src/session/mod.rs:5833-5842, 5868-5891`【源码】所以 Codex 不是“checkpoint 落盘成功后才切换 live”；持久化失败时旧 rollout 仍可回放，但当前进程的 live history 已经变化。design/13 §6.4 所说“先持久化成功再换窗、失败回滚 previous”**不是当前 Codex 行为**；若 v5 要更强保证，应由 SQLite 事务提供，而不是声称照搬 Codex。

**最新 main 的双存储事实**

- Legacy 模式：canonical rollout 是 JSONL；thread metadata、队列等可在 SQLite。`state/migrations/0001_threads.sql:1-17` 保存 thread 元数据与 `rollout_path`；`thread-store/src/queue_store.rs:13-30` 通过 state SQLite 提供线程级排队用户提交。
- Paginated 模式：新增可重建的 `thread_history_1.sqlite` 投影（`thread_turns`、`thread_items`、`thread_history_projection_state` 等，`state/thread_history_migrations/0001_thread_history.sql:1-38`；`state/thread_history_migrations/0011_thread_items_revision.sql:1-11` 增加 items revision）。
- `live_writer.rs` 的注释明确：SQLite 是 rebuildable view，绝不能领先于 canonical history；先完成 rollout flush，再物化 durable suffix。`thread-store/src/local/live_writer.rs:564-588`【源码】

【推断】因此“Codex 用 SQLite 线程存储”只对了一半：最新 main 有 SQLite 元数据、队列和分页 UI 投影，但**模型历史的权威源仍是 per-thread rollout JSONL**。Guncat 若用单一 RDB 作为权威源，会比 Codex 更简单，不应复制“JSONL 权威 + SQLite 从属投影”的双真相复杂度，除非明确需要离线文件导出。

**重建算法**

- `select_input_compaction` 反向找最新的 `RolloutItem::Compacted`；如果它没有 `replacement_history`、没有 `window_number`，或没有 `resume_metadata` 且模式不是 `Paginated`，返回 `None`，调用方回放**全部** rollout items。注释明确：更新的压缩可能已经改变历史/窗口状态，旧压缩不能替代它。`core/src/session/rollout_reconstruction.rs:62-93`【源码】
- 只有选中的 checkpoint 及其 `index+1..` suffix 进入反向扫描；反向扫描把 `TurnStarted`、`Compacted`、`TurnContext`、`ThreadRolledBack` 等归属到仍存活的 turn segment，被 rollback 掉的 segment 不进入状态恢复。`core/src/session/rollout_reconstruction.rs:275-282, 283-548`【源码】
- 若存活 checkpoint 有 `replacement_history`，先 `replace_annotated(items.clone())` 并恢复 review context；然后按正序 replay suffix 中的 `ResponseItem`、`RealtimeItem`、`RetainedContext`、`InterAgentCommunication`，遇到 `ThreadRolledBack` 调 `drop_last_n_user_turns`，遇到无 replacement 的 legacy `Compacted` 才用 `compact::build_compacted_history` 重建。`core/src/session/rollout_reconstruction.rs:563-656`【源码】
- WorldState 记录按时间正序重放：`Compacted` 清 baseline，full 替换，patch 合并；缺 full 的 patch 告警并忽略。`core/src/session/rollout_reconstruction.rs:670-708`【源码】

**对“只认最新有效 checkpoint”的准确回答**：

- `CompactedItem` 重建：取**最新一个**；不完整 → 全量回放，不退回旧 checkpoint。【源码】
- 模型级 `CompactionCheckpoint`：取**最新一个**；malformed/unusable 也返回，以阻止回退旧 grant。【源码】
- 不是“在多个 checkpoint 中找最新可用者”。两者都只有“最新”，没有“latest usable fallback”。

### 1.3 模型可见投影与持久化分离

- `for_prompt_annotated` 在 COW history 克隆上跑 `normalize_history`，再处理不可解析媒体、音频；normalize 三条不变量：缺失 call output 补 `"aborted"`；孤儿 output 删除；按输入模态剥离不支持媒体。`core/src/context_manager/history.rs:953-987, 1440-1459`【源码】
- 补齐缺失 output 时，文本为 `"aborted"`，ID 由源 call item ID 和固定 namespace 的 UUIDv5 生成；注释明确这是 prompt-only，不持久化，namespace/格式必须稳定以保 prompt cache。`core/src/context_manager/normalize.rs:19-20, 121-138, 175-188`【源码】
- 因此 `"aborted"` 合成不是运行时 abort 事实；它只是模型输入投影的修复层。

---

## 2. 压缩：触发、候选、安装、摘要保真与预算

### 2.1 触发条件

最新 main 的触发集中如下：

| 阶段/原因 | 条件与入口 | 证据 |
|---|---|---|
| PreTurn | `run_pre_sampling_compact` 先试 previous-model inline compact；计算 pending 文本 token；`pending_tokens` 使 `input_reaches_limit` 且同步 UserPromptSubmit hook 不可能拦截时给 `BeforeInput`，`token_limit_reached` 给 `Foreground`，否则 `Skip`；有 ready candidate 时即使 `Skip` 也跑。入口在 `run_turn` 记录输入之前。 | `core/src/session/turn.rs:1817-1870`；`core/src/session/turn.rs:338-345` |
| 模型切换 / 降窗 | 只有前后两个 turn 都声明了 `comp_hash` 且不同才触发 `CompHashChanged`；否则当切到更小窗口且当前 active tokens 达到新模型限制/窗口时触发 `ModelDownshift`；摘要用 previous model，replacement 用当前 model。 | `core/src/session/turn.rs:1873-1970` |
| MidTurn | 采样后 `should_roll_over = reset_requested || (auto_compaction_enabled && needs_follow_up && (token_limit_reached || candidate.is_some()))`；`token_limit_reached` 或 reset 时 foreground，否则 candidate 可 Skip fallback。 | `core/src/session/turn.rs:977-1017` |
| PostTurn | 仅 `auto_summarization_enabled`、`model_post_turn_compact_threshold_percent > 0`、无待采样输入、未取消；`turn_end_compaction_threshold_reached` 或 ready candidate 时触发。 | `core/src/session/turn.rs:1114-1169`；`core/src/session/context_window.rs:170-176` |
| Manual `/compact` | `run_remote_compact_task` 作为独立任务/standalone turn 发起，`CompactionTrigger::Manual`、`UserRequested`。 | `core/src/compact_remote_v2.rs:156-179` |
| Guardian 上下文超限 | 仅在 reviewer 预算耗尽且启用 auto summarization 时做 foreground compaction；每 model step 至多一次。 | `core/src/session/turn.rs:1177-1207` |
| TokenBudget reset | feature `TokenBudget` 下不做摘要，直接 `run_compact_token_budget` 重置窗口。 | `core/src/session/turn.rs:2010-2029` |
| 后台投机 | `async_compaction::maybe_start`：feature `AsyncCompaction` + 允许自动压缩 + 非被 root-only 排除 + 非 TokenBudget + provider 支持 `RemoteCompactionSupport::V2`；且 work budget 未耗尽、未达 token 限制、PostTurn 未提前达阈值、active tokens 达到 full resolved window 的 `async_compaction_threshold_percent`（历史报告 03 记为默认 65%；本次未逐行复核最新默认常量）。PreTurn 还需已有 backend turn_state。 | `core/src/session/async_compaction.rs:48-91` |

### 2.2 候选生成绑定与安装条件

- 后台 `CompactionAttempt { history_version, model_slug, compaction_hash, auth_owner }`；在 state 锁内捕获 `ContextManager.clone()`、base instructions、当前 window，登记 `last_attempt` 和 `oneshot` receiver，再释放锁做准备与请求。`core/src/session/async_compaction.rs:24-31, 94-160`【源码】
- 同一 attempt 不会重复启动（`last_attempt == Some(&attempt)`）；`take_ready` 只接受 `candidate.prefix.generation == state.history.history_version()`；`wait_for_pending` 还核对 history_version、model slug、comp_hash、auth_owner。`core/src/session/async_compaction.rs:103-111, 163-206`【源码】
- 安装时 `build_and_install_compaction` 校验候选 model slug 与 comp_hash 必须等于当前 step；否则拒绝。`core/src/compact_remote_v2_installation.rs:108-113`【源码】
- `PrefixCompactionInstallation::assemble_replacement` 在 state 锁内再次检查 `history_version == prefix.generation`、当前 annotated items 长度 `>= prefix.len`、`auth_owner == prefix.auth_owner`，并检查 window prefix ids 语义；通过后取 `current[prefix.len..]` 作为 suffix，而不是丢弃它。`core/src/session/compaction_replacement.rs:22-33, 52-54, 69-75`【源码】
- **普通 append 不增加 `history_version`**：`replace_annotated` / `replace_compacted` 才递增；append 路径没有递增。`record_item_with_metadata` 只 push；`core/src/context_manager/history.rs:902-950, 1130-1150, 1153-1195`【源码】
- **但追加也改变内容**：音频预算安装路径不改变 `history_version`，因此用 `same_audio_input` 同时比较 `history_version`、`Arc::ptr_eq(items)`、`Arc::ptr_eq(file_audio_durations)`；普通 append 使 Arc 指针变化，候选被拒。`core/src/context_manager/history.rs:1053-1059`【源码】
- 【推断】所以“普通 append 不使候选失效”只对 **prefix compaction** 成立，因为它把 `prefix.len` 之后的所有现行 suffix 原样拼回；对“基于完整快照并替换全部历史”的音频/complete 路径，普通 append 正是冲突，必须拒绝。v5 用 `version + base_seq` 区分两类情况即可，不要用一个 generation 包打天下。

**失败、取消、晚到**

- `CompactionFallback::{Foreground, BeforeInput(i64), Skip}`：候选安装失败时，`Skip` 直接返回 false；`Foreground`/`BeforeInput` 再尝试前台压缩。候选安装成功但当前 token 仍超限（或 BeforeInput 的文本仍超限），还允许一次新的 foreground fallback。`core/src/compact_remote_v2_installation.rs:16-93`【源码】
- 候选请求失败通常只是 `debug!` 丢弃，oneshot 发送失败/关闭；晚到结果不会被安装。`core/src/session/async_compaction.rs:140-158, 171-181`【源码】
- 前台 previous-model 压缩失败时，只有非终态、非中断、非策略拒绝等可重试条件才用当前模型重试，并记录 `codex.compaction.model_fallback`。`core/src/compact_remote_v2_installation.rs:163-208`；`core/src/compact_model_fallback.rs:10-35`【源码】
- 前台压缩受 turn cancellation / sampling interrupt 约束；后台压缩用独立 `shutdown_cancellation`，turn 取消不会杀掉已运行的 session-owned 任务，只有 session shutdown 才取消并等待 usage 排空。`core/src/session/async_compaction.rs:61-67, 218-228`【源码】
- `SamplingInterrupt` 在压缩安装后仍保持注册到收尾；若期间收到软中断，压缩结果被改成 `TurnAborted`，避免同时宣称安装成功与中断完成。`core/src/compact_remote_v2.rs:247-274`【源码】
- PreCompact hook `Stopped` 或 PostCompact hook `Stopped` 都返回 `TurnAborted` 并记录 Interrupted。`core/src/compact_remote_v2.rs:210-223, 256-269`【源码】

### 2.3 摘要提示词与保真

**两条完全不同的压缩路径**

1. **Remote V2**：不是用本地摘要 prompt 生成文本；它在模型输入末尾临时追加 `ResponseItem::CompactionTrigger {}`，请服务端返回恰好一个 `ResponseItem::Compaction`（opaque encrypted checkpoint）。`core/src/compact_remote_v2_attempt.rs:280-282, 352-360`；输出计数校验在 `core/src/compact_remote_v2.rs:561-575`【源码】
   - 请求仍保留模型、工具、base instructions、tool call attribution、reasoning/service tier、prompt cache TTL 和 output schema（对已知 legacy 模型例外），目标是复用缓存前缀。`core/src/compact_remote_v2_attempt.rs:201-248, 282-302`【源码】
   - 安装时 `build_v2_compacted_history` 保留显式 pin、符合资格的 user/agent messages、pending unsampled mail；把 checkpoint 插进保留项，且 `insert_summary` 放在 pending mail 前。`core/src/compact_remote_v2.rs:583-629`【源码】
2. **Local / legacy**：发送 `SUMMARIZATION_PROMPT`，收集 assistant 输出作为 summary，套上 `SUMMARY_PREFIX`，生成 replacement history。`core/src/compact.rs:255-340, 415-500`；prompt 源在 `prompts/templates/compact/prompt.md:1-10`，前缀在 `prompts/templates/compact/summary_prefix.md:1`【源码】

**Prompt 实际只有四条要求**：

- current progress and key decisions；
- important context/constraints/user preferences；
- remaining work / clear next steps；
- critical data/examples/references。

`prompts/templates/compact/prompt.md:1-10`【源码】没有六节固定标题、没有“逐字引用证据”、没有 host verifier 的 schema 要求；`summary_prefix.md:1` 只告诉接手模型“另一模型给过摘要，且你有工具状态”。系统上，prompt 只是索引；保真主要来自：

- `replacement_history` / host `RetainedContext` / pending mail 顺序；
- `retained_source`、`complete=false` 之类的缺失标记；
- 原 rollout 仍保留（legacy），或 replay suffix/rollback 元数据；
- 对 user/agent 消息的 host pin 与预算截断。

【推断】把 Codex 的保真说成“提示词要求严格”与源码不符；v4 设计 13 引入六节/证据校验若旨在补模型摘要的弱点，是 Guncat 自己的产品增强，不是 Codex 的既有能力。

### 2.4 Token 预算：窗口、自动压缩、输出预留、token 信息

- 模型窗口：`resolved_context_window = context_window.or(max_context_window)`；`effective_context_window_percent` 默认 **95**；`usable_context_window = resolved * percent / 100`。`protocol/src/openai_models.rs:498-513, 615-625`【源码】
- 该 95% 的注释明确说：这是“reserving headroom for system prompts, tool overhead, and model output”之后的输入可用预算。`protocol/src/openai_models.rs:510-513`【源码】
- 自动压缩阈值：`auto_compact_token_limit = min(config_limit, resolved * 9/10)`；无 config 时为 90%。`protocol/src/openai_models.rs:627-638`【源码】
- **没有看到一个按 `max_output_tokens` 单独计算的输出预留字段/公式**。Codex 用 95% 有效窗口粗预留 headroom，再用 90% 自动压缩阈值提前触发；另有可选的 TokenBudget 功能提供 `fallback_buffer_tokens` 与 reminder/fallback prompt，但不是普通 Responses 自动压缩的必需路径。`core/src/session/context_window.rs:142-176`；`core/src/session/context_window.rs:156-162`【源码】`Anthropic max_tokens` 式显式输出扣减不能声称来自 Codex。
- 触发判定：`active_context_tokens` 来自 `history.total_token_usage_for_compaction`；scope 为 `Total` 或 `BodyAfterPrefix`；`token_limit_reached = scope_tokens >= scope_limit + fallback_buffer || full_window_reached`。`core/src/session/context_window.rs:114-176`【源码】
- `total_token_usage_for_compaction = last_token_usage.total_tokens + estimates_after_last_usage (+ non-last reasoning tokens if needed)`；服务端 usage 覆盖边界是 `last_server_reported_usage_item_count`；压缩后重算并设边界。`core/src/context_manager/history.rs:1323-1348, 1398-1438`【源码】
- 估算只是粗略下界（注释明确 coarse lower bound，不是 tokenizer-accurate）；文本按 byte/4 向上取整；图片/音频/工具输出有分项估算。`core/src/context_manager/history.rs:1073-1074`；`core/src/context_manager/history.rs:1402-1438`【源码】
- 压缩后的保留预算：`RETAINED_MESSAGE_TOKEN_BUDGET = 64_000`（remote V2 保留消息/carryover 预算；显式 pin 先整条保留，不占后续 newest-first 预算）；`COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`（本地保留 user 消息）；`MAX_RETAINED_AGENT_MESSAGE_TOKENS = 10_000`（待处理 agent mail 单条）。`core/src/compact_remote_v2.rs:100, 772-790`；`core/src/compact.rs:71`；`core/src/compact_pending_input.rs:10`【源码】
- `unified_exec` 单次默认展示输出上限：`DEFAULT_MAX_OUTPUT_TOKENS = 10_000`；实际取 `max_output_tokens.unwrap_or(10_000)`。`core/src/unified_exec/mod.rs:76, 254-256`【源码】

**Pending 文本预留**：PreTurn 只统计本轮纯文本输入 `bytes -> approx_tokens_from_byte_count`；注释说明不准备附件、不加入待摘要历史，且 TODO 尚未计 pending world-state 变化与 reinjection。`core/src/session/turn.rs:335-345`【源码】

---

## 3. 待处理输入 / steer / 取消

### 3.1 队列与三段式状态

- `TurnInput` 变体：`UserInput`、`FunctionCallOutput { is_steer }`、`ResponseItem`、`InterAgentCommunication`。`core/src/session/input_queue.rs:65-87`【源码】带 metadata 的 annotated item 禁止跨输入序列化边界，避免宿主元数据泄漏。`core/src/session/input_queue.rs:121-150`【源码】
- `TurnInputQueue` 在 `ActiveTurn` 的 `Preparing`/`Running` 阶段持有；字段包括 `items`、`queued_steer`、`notified_activity`、`mail_deferred`、`preempt: Weak<CancellationToken>`。`core/src/state/active_turn.rs:22-45`；`core/src/session/input_queue.rs:188-199`【源码】
- app-server 另有 `QueueStore` / SQLite `queued_items`（id、thread_id、payload_json、queue_order、时间）保存**线程级排队用户提交**；本地 app server 在存在 state DB 时接入 `QueuedItemService`。`state/queue_migrations/0001_queued_items.sql:1-11`；`thread-store/src/queue_store.rs:13-30`；`app-server/src/message_processor.rs:383-412`【源码】
- 不要把这两个队列混为一谈：前者是已接受、等待启动后续 turn 的线程级排队提交；后者是当前已运行 turn 的 input queue。active turn 的 `TurnInputQueue` 建在内存中，重启由已记录历史/persisted queue 恢复，而不是靠恢复旧内存对象。【推断，基于类型与调用路径】

### 3.2 接受、排队、何时进入历史

- 输入提交先做决定（start / steer / reject），**收到 RPC 回复只证明决定已作出**，不等待 user-prompt hooks、内存 model context、rollout 持久化或 sampling。`core/src/session/turn_input.rs:1-14`【源码】
- 空闲/无 active turn：`TurnOffer::start` 创建 turn 上下文与 `initial_input`，随后 `spawn_agent_turn`；`TurnInputMode::StartOrSteer` 与 `Steer { expected_turn_id }` 走 `start_or_steer`。`core/src/session/turn_input.rs:317-462, 598-709`【源码】
- 运行中 regular turn：`admit_offer` 锁 active turn，`check_steer` 校验 expected turn id、turn 类型、空输入、输出 schema；在锁内 `commit_steer` 把输入、metadata、realtime handoff、user-steer hold 一起发布到 queue，然后才释放锁并应用持久 settings。`core/src/session/turn_input.rs:553-596, 1106-1281`【源码】
- `commit_steer` 仅 `enqueue_and_notify`，没有直接把 steer 文本写入历史；`enqueue_and_notify` 只有在新增项含 `TurnInput::UserInput` 时才 `preempt.cancel()`，其他输入不会抢占普通采样。`core/src/session/input_queue.rs:482-504`；`core/src/session/turn_input.rs:1214-1281`【源码】
- 何时真正进历史：turn 采样前的 `run_hooks_and_record_input_entries` 先把 UserPromptSubmit hooks 跑完，再记录输入；`turn_recording.rs` 文件头说明按交付顺序在 hooks 后记录。Steer 文本只有在后续采样轮被取到并经过这条记录路径后，才成为 `ResponseItem`。`core/src/session/turn.rs:502-515`；`core/src/session/turn_recording.rs:1-2, 108`【源码】
- 未成为常规历史的开启输入/剩余 pending 输入在 turn 结束或中断时由 `run_hooks_and_record_input_entries` / `record_parked_input` 再记录；中断原因 `Interrupted` 时使用 `Recording::Interrupted`。`core/src/tasks/mod.rs:719-746`；`core/src/session/turn_recording.rs:44-70`【源码】
- `sampled_through_sequence` 由 `SamplingProgress` 写入 envelope metadata；`record()` 会把当前 watermark 带到新 item；`checkpoint()` 只把当前 watermark 写到 replacement 首项；`sampled_through()` 取所有 metadata 最大值。compaction/replay 不推进。`core/src/context_manager/sampling.rs:13-23, 42-50, 66-76`【源码】
- 因此判断 pending 不能靠数组尾部或“请求已发”；必须以“覆盖到哪个 history_sequence 的常规响应被成功记账”为准。【源码 + 推断】

### 3.3 Steer 与运行中 turn 的关系

- `watch_user_input` 把当前采样 request 的 preempt token 弱引用注册到 active turn；若 queue 原有用户输入则立即 cancel；drop handle 停止监听。`core/src/session/input_queue.rs:630-648`【源码】
- steer 可抢占采样并作为后续输入通过 follow-up 进入同一 turn；但 `/review`、`/compact` 被 `NonSteerableTurnKind` 明确拒绝，`check_steer` 返回 `ActiveTurnNotSteerable`。`protocol/src/protocol.rs:2083-2090, 2137-2141`；`core/src/session/turn_input.rs:569-581`【源码】
- 只允许用户输入 steer；非用户输入只有 `InterAgentCommunication` 或 standalone function-call output 可启动/steer；带 `expected_turn_id` 的非用户输入直接拒绝。`core/src/session/turn_input.rs:666-709`【源码】
- turn 正在收尾但尚未关闭时，`try_finish_turn` 若发现 `can_continue && !sampling_interrupted && running.pending_input.has_follow_up()`，会让 worker 继续采样，不关闭 turn；否则才 finish，随后把 pending + initial 输入一起记录。`core/src/tasks/mod.rs:665-746`【源码】
- 语义上：**steer 抢占的是当前采样请求，不取消 turn；`Interrupt` 取消 turn；仅用户输入会触发 steer preempt 监听，普通采样完成与 turn 完成是两回事。**【源码 + 推断】

### 3.4 Interrupt / 取消

- 最新 `Op` 的取消相关变体：`Interrupt`（abort current task，但不终止后台 terminal processes，回 `TurnAborted`）、`InterruptAgent`（遵守 configured sampling boundary）、`InterruptIfNoPendingInput { turn_id, reply }`（仅当该 turn 没有排队输入时中断；不追加 synthetic `<turn_aborted>`）、`CleanBackgroundTerminals`。`protocol/src/protocol.rs:703-722`【源码】
- **没有 `Op::Cancel`**。本次在最新 `protocol.rs` 中未找到该变体。`Op::CancelPatchApproval` 只取消 approval，不是 turn 取消。`protocol/src/protocol.rs:703-722`；`core/src/session/handlers.rs:1071`【源码】
- Responses/客户端传输层有 `ResponseInterrupt::Drain` 与 `ResponseInterrupt::Cancel { deadline }`：分别用于保留响应后继续、或流未完成时通知服务端取消并带 1s deadline。`core/src/session/turn.rs:3500-3515, 4242-4246`【源码】
- `SamplingInterrupt::request` 是软边界中断（`StopWorker` / `InterruptAgent` 路径）；若没有可中断的登记则退化为硬 `interrupt_task`。`core/src/session/handlers.rs:845-870`【源码】本次未逐行展开该文件，硬/软边界细节见历史报告 03；最新 main 仍保留相同 `SamplingInterrupt` 注册/卸载与 compaction 交互。`core/src/compact_remote_v2.rs:247-274`【源码】
- 硬中断：`finish_abort` 取消 task token、在启用 `CodeModeInterrupt` 时中断 active cells、并发等待 publication；随后 `settle_cancelled` 给 worker `INTERRUPTION_GRACE`（历史报告记为 100ms）优雅退出，超时 abort，并 `record_parked_input` 记录未被 worker 留下的开局输入。`core/src/tasks/mod.rs:1090-1122, 1236-1267`【源码】
- 【推断】Codex 的取消是 turn-scoped：丢弃当前 worker/流、取消工具；已记录历史保留，缺结果时只能靠投影合成 `"aborted"`。它没有持久化“发送前意图”或“外部副作用未知”的裁决对象。

---

## 4. 工具调用、批次顺序、abort、并发与结果大小

### 4.1 正常顺序

- 模型 tool call 在 `OutputItemDone` 回调里立刻 `record_completed_response_item` 写入历史，然后才把实际调度的工具 future 放入队列；`parallel_tool_calls` 模型请求恒为 true（传输格式可能例外）。`core/src/stream_events_utils.rs:361-414`；`core/src/session/turn.rs:2154`【源码】
- 采样循环用 `FuturesOrdered::new()` 持有 in-flight tool futures；每个 tool result 的 future 按 call 的调出顺序 `push_back`，`drain_in_flight` 只在响应流结束（或受中断处理）时逐个 `record_step_items`。`core/src/session/turn.rs:3439, 3790, 3271-3295, 4262-4279`【源码】
- `parallel.rs` 的注释也写明：“The sampling loop collects results in order only after its stream ends.” `core/src/tools/parallel.rs:413-418`【源码】
- 所以正常路径的模型历史顺序是：响应期间先追加 assistant/call[0..N]；最后按 call 被 push 的顺序追加 result[0..N]。**结果不是按完成时间追加**。`turn.rs` 的 `completed_tools.chain(in_flight)` 组合用于中断时先把已就绪结果与剩余有序 future 接起来，但两者仍按既定 call 顺序交付。`core/src/session/turn.rs:4262-4279`【源码】
- 流式/非流式响应模式由 `ResponseProcessMode` 控制；`AfterCompleteResponse` 模式下工具调度前会检查排队用户输入与 preempt，避免在待处理 steer 前面执行。`core/src/stream_events_utils.rs:395-411`【源码】

### 4.2 并发工具与互斥

- 每个工具注册表项声明 `supports_parallel_tool_calls`；支持并行的 call 取 `parallel_execution` RwLock 的 read guard，不支持的取 write guard；所以并行工具可并发，非并行/独占工具会与该 turn 其他工具串行。`core/src/tools/parallel.rs:347-359`【源码】
- `handle_tool_call` 默认创建子 cancellation token；取消时：
  - 在 handler 尚未开始或 dispatch 被取消前，产出 `AbortedToolOutput { message: "aborted before dispatch" }` 或 `AbortedToolOutput::by_user`（exec_command 特殊格式带 Wall time）。`core/src/tools/parallel.rs:542-559`；`core/src/tools/context.rs:453-474`【源码】
  - 运行中 handler 若响应取消，则 `notify_tool_aborted` 并把 abort 原因编码为正常 `FunctionCallOutput`，不是特殊错误 envelope。`core/src/tools/parallel.rs:439-488`【源码】
- 特别地，如果 `OutputItemDone` 收到 call 时 `dispatch` 条件不满足（例如 buffered request 被 steer 抢先），直接返回 `aborted_before_dispatch` 的 ready future，不执行 handler。`core/src/stream_events_utils.rs:383-393`【源码】
- `"aborted"` + 确定性 UUIDv5 的另一个来源是 `normalize::ensure_call_outputs_present`：用于保存历史里缺失 output 的 call（例如 fork/恢复留下未完成 call），且只在 projection 补，不写入持久历史。`core/src/context_manager/normalize.rs:93-173, 181-188`【源码】
- 【推断】v4 §5.5 的“稳定 aborted result = UUIDv5 + `"aborted"`，原因只进审计”只对应投影补齐这一条路径；把它当作所有运行时 abort 的统一事实会与 Codex 不符（运行时 abort 是带时间/原因文本的普通 output）。

### 4.3 没有 Codex 证据的批次持久化概念

- 本次在本地完整树（commit `260a94b`）全树检索 `ToolBatchSealed`、`ToolExecutionIntent`、`ToolOutcomeUnknown`、`DeliveryUnknown`、`SamplingIntent`、`Merkle`、`RetentionManifest`、`CommitMarker`、`chainHash`，未发现对应实现/术语；在最新 main 的关键路径（tool、turn、history、rollout、compaction、protocol）也未读到这些对象。【源码检索；不是对上游每个未来文件的穷尽证明】
- Codex 的“批次”是**内存中的 FuturesOrdered + 流收束时的 drain**，不是持久化的 BatchIntent/BatchSeal ledger。工具调用在响应流到达时已逐条入历史；如果进程在工具执行中死亡，恢复只能看到 call 而看不到真实结果，projection 补 `"aborted"`。Codex **不保存每个工具的副作用意图，也不区分“未执行/已执行结果未知/已执行成功”**。【推断，依据上述写入顺序与缺少对应持久化类型】
- 因此 v4 要求的“非幂等工具崩溃后 ToolOutcomeUnknown、禁止自动重跑”是比 Codex 更强的产品级保证；如果 Guncat 确实需要，应在 RDB 中另建 `tool_execution_intent`/`tool_outcome` 表并接受额外 UI 语义，而不是宣称复用了 Codex 的批次屏障。

### 4.4 结果大小：截断，不是通用 spill-to-file

- 工具输出在录制进 `ContextManager` 时，对 `FunctionCallOutput` / `CustomToolCallOutput` 调用 `truncate_function_output_payload`；覆盖历史时优先用 `metadata.history_truncation_token_limit`（包含工具序列化 allowance），否则默认 `TruncationPolicy` 加 20% serialization allowance。`core/src/context_manager/history.rs:916-925`；`utils/output-truncation/src/lib.rs:48-52, 181-196`【源码】
- 截断文本会带 `Warning: truncated output (original token count: ...)\nTotal output lines: ...\n\n` 头部；MCP 大型结果转为有界预览并保留错误状态、资源链接等（`truncate_mcp_tool_result`）。`utils/output-truncation/src/lib.rs:54-79, 99-178`【源码】
- `unified_exec` 以 `DEFAULT_MAX_OUTPUT_TOKENS=10_000` 作为默认单次展示输出预算，同时把原始输出保留在进程 buffer/result 中供后续 `write_stdin` 轮询；这不是把全部原始文本 spill 到独立文件供模型读取的机制，而是长会话/分段读取工具语义。`core/src/unified_exec/mod.rs:76, 254-256`；`core/src/tools/context.rs:501-518, 634-680`【源码】
- 本次全树检索未发现通用“把被截断 tool output 写入 sidecar 文件并把路径交给模型”的实现；`rollout` 层的图片外置是 image blob 存储，不是文本输出 spill。`rollout/src/images.rs`（见附录）【源码 + 推断】
- 压缩保留侧另有 64k 总预算、逐条 newest-first、显式 pin 整条保留、结构化 tool output 不截断且放不下就停、媒体原子边界；这是压缩时的保留策略，不是普通工具结果落盘的替代。`core/src/compact_remote_v2.rs:772-920`【源码】

---

## 5. Fork / rollback / revert / branch、副作用与持久化

### 5.1 Fork

- `ThreadForkParams` 支持 `last_turn_id`（包含该 turn，之后省略；被引用 turn 不能 in-progress）、`before_turn_id`（排除该 turn 及之后）、`path`、模型/权限/环境等覆盖；二者不可同时给。`app-server-protocol/src/protocol/v2/thread.rs:625-690`【源码】
- `thread_fork_inner` 解析 `ThroughTurn / BeforeTurn / Latest` 为 `ForkBoundary`，分页线程调用 `thread_store.prepare_fork`，legacy 线程走前缀截取；fork 是**新 thread**，旧 thread 保留。`app-server/src/request_processors/thread_processor.rs:5645-5710, 5804-5855`【源码】
- 历史 fork 的截断以实际 user turn 边界/`TurnStarted` 为准；legacy `truncate_rollout_after_turn_id` / `truncate_rollout_before_turn_id` 要求 persisted canonical turn，in-progress 的 `last_turn_id` 被拒。`core/src/thread_rollout_truncation.rs:155-264`【源码】
- 子代理 full-history fork 可复用 parent 的 prompt prefix、context baseline；默认过滤 reasoning/call/output 等，只保留允许继承的 context（`keep_forked_rollout_item`）。`core/src/agent/history.rs:251-303`；`core/src/agent/history.rs:49-126`【源码】
- 分页模式下历史可引用不可变祖先 range（`history_base`），避免每次全量复制；legacy/fork 也可生成新的 rollout 副本。`thread-store/src/local/paginated_fork.rs`；`thread-store/src/local/revert_thread.rs:124-137`【源码】

### 5.2 Rollback 与 revert 的真实边界

- `drop_last_n_user_turns` 的最新文档注释明确：**仅用于回放历史 rollback marker**（“Used only to replay historical rollback markers when reconstructing a saved rollout”）。`core/src/context_manager/history.rs:1198-1214`【源码】
- `EventMsg::ThreadRolledBack` 的协议注释明确：**“Retained for replay of existing rollouts; live rollback operations are unsupported.”** `protocol/src/protocol.rs:1588-1591`【源码】
- 最新 app-server 的 `thread/revert`：
  - 只支持非 ephemeral 且 `ThreadHistoryMode::Paginated` 的线程；否则 `invalid_request`。`app-server/src/request_processors/thread_processor.rs:2461-2484`【源码】
  - 参数是 `before_turn_id`，排除该 turn 及所有更晚 turn；先等待/关闭旧运行时并 drain listener，再创建 replacement rollout。`app-server-protocol/src/protocol/v2/thread.rs:1412-1424`；`app-server/src/request_processors/thread_processor.rs:2494-2560, 2609-2633`【源码】
  - `revert_thread` 在 per-thread 生命周期/写锁下创建**新的不可变 rollout 文件**（`history_base` 指向保留 prefix），旧 rollout 保留；最后用 `replace_rollout_path_if_current` 做 SQLite rollout-path 指针 CAS；若线程已变化则删除新文件并返回 Conflict。`thread-store/src/local/revert_thread.rs:15-18, 34-37, 117-155`【源码】
  - 重载线程并保留 runtime settings；不修改本地文件。协议注释直接写明：**“This only changes persisted conversation history. It does not revert local file changes.”** `app-server-protocol/src/protocol/v2/thread.rs:1415-1417`【源码】
- 【推断】Codex 的“回滚”是**持久化历史分支替换/重新指向**，不是原地删除旧记录；旧记录通过旧 rollout/旧 thread 保留。活跃 turn 中不允许随意回滚；必须先关掉 active runtime。v4 把“rollback”作为运行中控制命令并同时裁决 WorkingState/artifact/verification，是超出 Codex 的独立设计。

### 5.3 Branch

- Codex 没有“同 thread 内多 live branch + 分支命名空间”的一等对象；分支操作是 `fork`（新线程/新 rollout 或共享不可变祖先 range）和 `revert`（把当前线程指向保留 prefix 的新 rollout）。`app-server-protocol/.../thread.rs:625-690, 1412-1424`；`revert_thread.rs:15-18`【源码】
- 旧 branch 的 rollout 不被新 branch 改写；新 branch 若要回退/重放，通过 `history_base`/前缀截断读取不可变事实。没有看到 Codex 做跨 branch 的证据合并、跨 branch 引用闭包或 branch-scoped `sampledThrough` 标量。`thread-store/src/local/paginated_fork.rs`；`history` 结构【源码 + 推断】

### 5.4 外部副作用

- Codex 明确文档化：revert“只改变持久化会话历史，不回滚本地文件变化”。`app-server-protocol/src/protocol/v2/thread.rs:1415-1417`【源码】命令、文件、网络等已发生的副作用不在会话回滚能力内；Codex 没有补偿事务或自动撤销机制的证据。
- 工具调用一旦已执行就留下其实际结果；rollback/fork 只选择哪些历史记录构成可见上下文/新线程，不改变外部世界。对 Guncat 的 UI 必须显式声明这一点；v4 §11.6 的提示与 Codex 边界一致，但它额外提出的 `ToolExecutionIntent`/`ToolOutcomeUnknown` 并非 Codex 既有能力。【推断】

### 5.5 持久化实现与 durability 的真实程度

- Legacy rollout JSONL 写入 `RolloutRecorder`：`append`/`flush` 最终 `write_pending_once` 写 item 后只做 `file.flush().await`（userspace/Tokio flush）；`flush()` 只有在 `realtime_sync_pending` 为真时才 `file.sync_data().await`，且 `#[cfg(unix)]` 才额外打开目录 `sync_all()`。`rollout/src/recorder.rs:2042-2060, 2151-2195`【源码】
- 因此普通 rollout append 的“flush”不能等同于强掉电 durability；它依赖 OS 页缓存 + 同进程 writer lock + append/replay 纠错，只有 realtime 同步路径明确做 fsync/目录同步。历史报告/设计稿如果把它当成“每批已 fsync”就过强。【源码 + 推断】
- 写入失败时，recorder 保留 `pending_items` 队列，重开文件并重试；写成功才 pop。`rollout/src/recorder.rs:2070-2095, 2173-2194`【源码】`LiveThread` 注释说：不确定的 flush 保留已入队的 model-facing seal，重试确认该批而不重新 append。`thread-store/src/local/live_writer.rs:263-264`【源码】
- SQLite 配置：非 NFS 使用 WAL、NFS 强制 DELETE；writable pool `synchronous(Normal)`，带 busy timeout。`state/src/sqlite.rs:333-354, 601-614, 660-670`【源码】这是桌面 SQLite 栈的进程/文件系统假设，不是 ArkTS relationalStore 可逐项照搬的实现。【推断】
- 合并 checkpoint + settings 的持久化锁：`replace_compacted_history` 先取 `thread_settings::acquire_persistence_lock`，避免并发 settings 更新越过 checkpoint。`core/src/session/mod.rs:5722-5724`【源码】

---

## 6. 遥测 / 事件 / rollout trace：记录什么，能否解释成本

### 6.1 两种不同东西

1. **产品遥测 analytics**：`CompactionAnalyticsAttempt::begin/track` 发送 `CodexCompactionEvent`，包含 thread/turn、trigger、reason、implementation、phase、strategy、status、error kind/http、before/after active context tokens、retained_image_count、summary tokens、cached input/cache write tokens、started/completed/duration。`core/src/compact.rs:512-598`；`analytics/src/facts.rs:505-527`【源码】
2. **本地诊断 rollout trace**：不是上传遥测。README 明说 Codex 不会上传，只有设置 `CODEX_ROLLOUT_TRACE_ROOT` 才写本地 bundle；bundle 含 prompts、responses、tool I/O、terminal output、paths，按敏感数据对待。`rollout-trace/README.md:3-8`【源码/文档】它用 raw event log + payload refs，再离线 reduce 成语义图；“observe first, interpret later”。`rollout-trace/README.md:10-26, 38-80, 208-250`【文档】

### 6.2 Trace 可解释的事实

- `InferenceCall`：thread/turn/execution、model、provider、Responses `response_id`、upstream request id、请求/响应 item ID 列表、该响应启动的 tool calls、`TokenUsage`、原始请求/响应 payload 引用、PreparedPrompt payload 引用。`rollout-trace/src/model/conversation.rs:171-200`【源码】
- `TokenUsage` 字段含 `input_tokens`、`cached_input_tokens`、`cache_write_input_tokens`、`output_tokens`、`reasoning_output_tokens`。`rollout-trace/src/model/conversation.rs:202-211`【源码】
- `ExecutionWindow` 有 started/ended unix ms 与 raw event seq/status；README 说 wall-clock timestamps 用于展示与 latency，sequence 才是因果顺序。`rollout-trace/src/model/session.rs:78-87`；`rollout-trace/README.md`（latency/seq 段落）【源码/文档】因此 trace 可算 inference/compaction 的墙钟耗时，但 latency 是推导值而不是单一字段。
- `Compaction` 记录安装时间、marker item id、上游 `compaction_requests`、替换前 `input_item_ids`、替换后 `replacement_item_ids`。`rollout-trace/src/model/runtime.rs:80-97`【源码】`CompactionRequest` 记录每次尝试的 model/provider/execution/raw request/response payload。`rollout-trace/src/model/runtime.rs:99-112`【源码】
- `CompactionCheckpointTracePayload { input_history, replacement_history }` 保存压缩前后的完整 item 向量，专门区分“压缩选了哪些 live history”与“以后 prompt 会带什么”。`rollout-trace/src/compaction.rs:77-85`；`rollout-trace/README.md`（inference/compaction 说明）【源码/文档】
- 【推断】因此 trace 能回答：哪次模型请求、用了哪个 model/provider、发送了哪些 item/前缀、服务端 usage 与 cache 命中、哪个工具/终端/子代理调用参与了、压缩请求尝试了哪些、最终替换前后 item 集合是什么。它**不直接给出**“压缩后的精确 tokenizer token 数”；需用 payload 重建估算或看 product analytics 的 `active_context_tokens_after`/`compaction_summary_tokens`。

### 6.3 缓存友好前缀

- 请求前构造 `request_ids`，prefix 中 `AdditionalTools` 与 base instructions 用内容哈希生成稳定 ID；base instructions 还要按当前模型渲染。`core/src/client.rs:1439-1479`【源码】
- `PromptCacheKey` 策略：`SessionDerived`（默认）/ `Custom` / `Omit`；`prompt_cache_ttl` 透传到请求体 `prompt_cache_options`。`core/src/client.rs:879-892, 1564-1567`【源码】
- 合成 output ID 使用固定 namespace UUIDv5，同样内容/源 call 得同样 ID；normalize 明确要求跨重试/恢复稳定。`core/src/context_manager/normalize.rs:19-20, 175-188`【源码】
- 模型客户端维护 WebSocket continuation 与 `previous_response_id`；压缩重试遇到音频 retry 会 `discard_websocket_continuation("audio_retry")`，避免错误前缀继续命中。`core/src/compact_remote_v2_attempt.rs:315-333`【源码】
- remote V2 compaction 尽量保留 output schema/cache TTL/tool declarations 等以稳定 cached prefix；base instructions 在工具已在 history 时置空，避免重复。`core/src/compact_remote_v2_attempt.rs:97-110, 201-248`【源码】
- 【推断】可迁移的只有“稳定前缀内容/ID、显式 cache key/TTL、改前缀时丢 continuation”的纪律；HarmonyOS 上的具体 provider 是否支持这些 header/continuation 必须逐协议实测，不能从 Codex 代码直接推出。

---

## 7. 对 Guncat 移动端 + SQLite 事务内核的启示

### 7.1 可直接同构表达（RDB 表 / 事务 / CAS）

| Codex 机制 | RDB v5 的直接映射（建议，不是源码既有 schema） | 事务/CAS 要点 |
|---|---|---|
| `ResponseItemEnvelope`（item + host metadata） | `history_items(thread_id, seq, turn_id, item_id, item_json, metadata_json, ...)`，`UNIQUE(thread_id, seq)` | model projection 只读 `item_json`；metadata 永不发送；每个 item 的 `history_sequence` 可作唯一 seq |
| `ContextManager.items` 的 COW 快照 | 事务内投影查询/物化视图；不要跨 await 持锁 | 同一 thread 单写者 actor；事务内取一致前缀 |
| `RolloutItem` 的日志流 | 同一 SQLite 的 `history_items` + 少量 `thread_events`（如 turn started/completed、token usage、world-state、retained facts），按 seq 排序 | 不再需要 JSONL + 投影双写；事务提交即权威记录 |
| `CompactedItem` 检查点 | `compaction_checkpoints(id, thread_id, generation, base_seq, base_len, model_hash, comp_hash, auth_owner, replacement_json/blob_ref, message, window..., resume_json, created_at)`；`threads.active_checkpoint_id` | 安装时 `UPDATE threads SET active_checkpoint_id=?, history_generation=history_generation+1,... WHERE id=? AND history_generation=? AND head_seq=?`；受 0/1 行影响判定 stale |
| `history_version` / `reset_version` | 单调整数列；另存 `append_seq`/`head_seq`；必要时重置 epoch 列 | 普通 append 只推进 append_seq，不改 rewrite generation；破坏性 reset/revert 才推进 epoch 并作废旧候选 |
| `history_sequence` + `sampled_through_sequence` | `history_items.seq` + `sampled_watermark`（thread_id, through_seq, response_id, updated_at），或请求覆盖表 `request_coverage(request_id, through_seq)` | 仅有**常规响应**成功覆盖的事务可推进 watermark；compaction/replay/failure/cancel 不推进；响应与 usage 同事务写入 |
| `TurnInputQueue` + persisted `queued_items` | `pending_inputs(id, thread_id, accepted_seq, payload_json, state[queued|materialized|aborted], turn_id, ...)`，`UNIQUE(thread_id, accepted_seq)` | 接受输入一个事务写入并 ack；物化时同一事务把 payload 写入 `history_items`、更新状态与 request coverage，避免“UI 已显示但历史未落” |
| pending mail 在 summary 后 | 压缩替换记录显式按 `seq` 拼接：summary 插在第一条 `seq > sampled_watermark` 的 pending 项之前；未采样项作为普通 items 保留 | 用 seq 比较，不用数组位置；避免摘要把未投递输入“确认掉” |
| 工具 call/result 顺序 | `tool_calls(call_id PK, thread_id, seq, ...)`；`tool_results(call_id UNIQUE, result_json, completion_seq, status)`；模型历史读取按 call 的 seq 排结果 | 调用信封在响应事件事务中写入；结果按 call 顺序在同一批事务提交；唯一键防止重复 result；`FuturesOrdered` 的排序语义可由 call 的 seq 直接表达 |
| abort 结果 | result 行状态 `aborted` 并存实际 `message`（如 `aborted before dispatch` / `aborted by user after ...`）；缺失 output 的投影补 `"aborted"` 与确定性 UUIDv5 | 不要把投影合成与真实取消混为一条事实；UI 可区分“未执行”“执行后被取消”“结果未知” |
| 结果大小 | `result_json` 存有界截断版本；必要时 `blobs(id UNIQUE, sha256, bytes)` 外置原始媒体/大对象；metadata 存原 token/字节与截断策略 | 在 RDB 中原子写 blob + 引用；引用与 blob 同事务；默认不做跨会话全局去重 |
| fork / revert | `threads` 新行 + `history_base`/fork 关系表；或 `history_items` 复制或共享只读祖先 range 的显式引用表 | fork 在一个事务建立新 thread 与可见前缀；revert 用 `before_turn_id` 计算 cut，新建快照/rollout 指针并用 revision CAS 切换；旧行/旧快照默认保留 |
| usage/成本遥测 | `usage_records(request_id, thread_id, turn_id, model, provider, input_tokens, cached_input_tokens, cache_write_input_tokens, output_tokens, reasoning_output_tokens, started_at, completed_at, status, ...)`；`compaction_events` 单表 | 服务端 usage 为锚，本地估算只补边界后的增量；compaction summary tokens / cache tokens / duration 单独记账；不要用估算伪装精确 tokenizer |
| 轨迹/调试 | 可选 `trace_events(seq, kind, payload)` + `trace_blobs`；与权威 history 分表，可旁路关闭 | 如果做 trace，采用 Codex 的 raw→reduce 分离；trace 不是权威事实源，也不默认上传 |

**一个最小安装事务（示意）**

```sql
-- 锁外构造好 candidate 后，在单个 BEGIN IMMEDIATE 事务内：
UPDATE threads
SET active_checkpoint_id = :new_checkpoint_id,
    history_generation = history_generation + 1,
    head_seq = :new_head_seq
WHERE id = :thread_id
  AND history_generation = :captured_generation
  AND active_checkpoint_id = :captured_base_checkpoint
  AND :captured_prefix_still_present = 1;
-- 0 行 → stale candidate，回滚/丢弃；1 行 → 同事务插入 compaction_checkpoints、
-- 物化 suffix 引用、更新 sampled watermark、写 usage/analytics outbox。
COMMIT;
```

关键点：

- 候选准备（网络摘要/调用）必须在事务外；只有短小元数据/引用写入在事务内。
- 用 `captured_generation + base_seq + current head` 做 CAS；普通 append 推进 `head_seq` 但仍允许 prefix 候选把 `base_seq..head_seq` 的 suffix 拼回，等价于 Codex 的 `prefix.len` 切片。若候选是完整快照替换（音频/全量），要求 `head_seq == base_seq`，否则拒绝。
- 同样的“先事务写入、后 ack/投影”取代 Codex 中“live history 先替换、后 persist”的窗口。对 Guncat 来说这是**利用 SQLite 的改进**，不是照搬。

### 7.2 不能在 HarmonyOS 直接移植的 Codex 桌面/服务端假设

| Codex 依赖 | 不能机械移植的原因 | Guncat 应取什么 |
|---|---|---|
| Tokio task、oneshot、CancellationToken、AbortOnDropHandle、mpsc / foreground-background ownership | HarmonyOS ArkTS 没有对应 runtime 语义与 Rust 生命周期；移动进程切后台/被杀时后台压缩无法保证完成 | 用会话内异步任务/状态行表达 `preparing/running/ready/discarded`；安装只在 UI/主执行线程的短事务中进行；进程重启把未完成候选视为作废，不自动承诺后台续跑 |
| `Arc::ptr_eq` / COW pointer identity（`same_audio_input`） | 无法在 SQLite/ArkTS 直接复用；对象复制即失去指针身份 | 用 `generation + base_seq + content_hash`（必要时对受影响前缀做哈希）表达“精确快照未变”；不要依赖对象引用相等 |
| 每线程文件 writer lock、JSONL append、Unix `sync_data`/目录 `sync_all` | 移动端单进程可用 relationalStore ACID；文件 fsync 成本/行为不同；多进程 JSONL 写入不是必需 | 以 SQLite 事务作为事实提交边界；大 blob 与元数据同事务或通过受控存储 API；不要自建文件日志+fsync 协议，除非有明确导出/跨进程需求 |
| OpenAI Responses 能力：`previous_response_id`、WebSocket continuation、server-side V2 opaque compaction、`comp_hash`、`auth_owner` | 只有 provider/endpoint 支持且实测通过才有意义；不同模型/协议不能共用 opaque checkpoint | 把 `provider/model/protocol capability` 作为候选校验字段；不支持 server-side compaction 的 provider 只走本地摘要或显式禁用；continuation/provider cache 只能优化，不可作为正确性前提 |
| 桌面进程可长期运行、单会话独占线程、后台任务跨 turn 存活 | 移动端内存/后台限制更强；被杀后无法保存未落盘的 in-memory queue | 接受输入先落 `pending_inputs`；任何“正在压缩/正在工具执行”的状态在恢复时由事务事实判定，而不是假定后台任务仍在 |
| SQLite `synchronous(NORMAL)+WAL`、NFS/DELETE 策略、多连接 busy_timeout | HarmonyOS relationalStore 的 WAL/同步/文件系统语义不同 | 依赖 relationalStore 的 ACID 与事务串行化即可；如有掉电/强一致要求，应在鸿蒙侧做故障注入并调整同步策略，而不是声称照抄 Codex 配置 |
| 模型级 `ResponseItem::Compaction` opaque checkpoint 的加密内容 | 依赖服务端解密/语义与模型兼容；客户端不能解析其内容做本地 working memory | Guncat 本地摘要/状态不能从 opaque checkpoint 抽取内部事实；需要独立 host WorkingMemory/证据表，或只对支持该协议的 provider 做“不透明继承” |
| Codex 的 Guardian/realtime/audio/file-image 专用状态机 | 产品特定安全审查、实时语音、文件音频生命周期 | 只抽取通用模式：带外元数据、显式缺失标记、来源顺序、replacement 保留；不要照搬这些子系统 |

### 7.3 v4 过度设计：Codex 本身不需要什么

以下判断的前提是“以 Codex 当前实现的正确性目标为基准”；如果 Guncat 要提供**比 Codex 更强的移动端保证**（如跨崩溃 exactly-once、工具副作用审计、隐私擦除证明），这些机制可能有独立产品理由，但必须如实标为 Guncat 新增，不能写成 Codex 已验证设计。

1. **自建 Journal + 独立 CommitMarker + chainHash/前缀链校验**：Codex 的 SQLite 事务、JSONL append/flush、每线程 writer lock、确定性 replay 已足够其当前目标；它没有自定义链哈希账本。v4 `research/17` 的全套 GCJ-1 帧/CommitMarker/链锚点对 RDB 是重复实现 SQLite 的原子提交/恢复能力。RDB 可直接用 `BEGIN IMMEDIATE` + 行级 CAS + 事务内写边界；只有在多写者或不可信本地日志时才值得做链校验，而 Codex/单进程移动端不属于这类场景。
2. **Merkle closure / RetentionManifest / 三类强引用根**：Codex 没有 Merkle 或 RetentionManifest 术语/实现；rollout 通过旧 thread/rollout 文件保留，GC 以线程/资源所有权与显式删除处理。SQLite 可用外键、引用计数/引用表、`ON DELETE` 与事务删除；如果只做会话内 blob 去重（Codex 默认也不鼓励跨会话去重），无需分页 Merkle + closure barrier。
3. **把 `ReplacementManifest` 当作独立事实，并要求真实历史自身重排**：Codex 的 checkpoint 直接保存 `replacement_history` 克隆，真实历史仍由 append/rollback 重放；简单 RDB 只需 `compaction_checkpoints + replacement item ids/JSON` 与 `active_checkpoint` 指针，不必另造一套 manifest 与历史并存的双重投影真相。
4. **`DeliveryUnknown` / `SamplingIntent` 全局强制**：Codex 没有持久化的发送前 intent 表或跨 provider 的 delivery-unknown 裁决；它在有响应 ID/重试逻辑的 Responses 协议里工作，外部投递 ambiguity 依靠 provider 语义/重试与用户层处理。把该机制作为所有 provider 的默认前置条件，会显著增加状态机与 UI；应仅对“不具备幂等键且确实要求自动重试”的 provider/操作启用，并先用故障注入证明收益。
5. **为每个工具写 `ToolExecutionIntent`、`ToolBatchSealed`、`ToolOutcomeUnknown`**：Codex 在内存 `FuturesOrdered` 中保序，崩溃时让模型投影补 `"aborted"`，不持久化每个工具的执行意图或副作用未知状态。RDB v5 若要 Codex 级语义，只需 call/result 行 + call 顺序 + 事务原子写 + 可选 result status；若要“未知副作用禁止重跑”，应作为一个独立、可关闭的产品能力，并用真实工具测试而非泛化到全部调用。
6. **per-branch `sampledThrough` 命名空间 + 全局 `reDeliveryForbidden` 按 inputId**：Codex 的投递证明是当前 history 内的 `sampled_through_sequence` 元数据，经 replay/替换重建；fork 创建新 thread，revert 创建新历史，不存在同 thread 多 live branch 的全局重投规则。若 v5 采用“fork=新 thread、revert=新可见历史”，用 thread/branch_id 范围即可，不必为每个分支实现一套单调覆盖数组与跨分支规则。
7. **模型可自由改写的 WorkingMemory + 每 delta 证据校验**：Codex 的 `RetainedContext` 是 host-owned bounded facts，模型摘要只是交接文本；Codex 没有让模型写结构化 working memory delta 再校验的机制。v4 若需要，是 Guncat 的增强层，应与模型可见 replacement 分开存表；不要把全部上下文正确性押在模型摘要/delta 上。
8. **把 `ToolCall` 物理历史定义为必须在正常路径交错/重排后由 projection 修复**：Codex 正常路径本就先 call 再 result（`FuturesOrdered`）；v5 应在写入时保证 call 顺序与 result 顺序，不需要先允许交错再靠复杂投影修复。投影只做遗留/损坏数据的降级修复。

### 7.4 推荐的 v5 重点（不是完整实现方案）

1. **一个权威库**：`history_items` + `threads` + `compaction_checkpoints` + `pending_inputs` + `usage_records` 同库；避免 JSONL/SQLite 双真相。
2. **两类身份**：`seq`（append 序）与 `generation`（重写代次）；候选校验同时绑定 generation、base_seq、模型/provider capability；普通 append 只推进 seq，prefix 候选允许 suffix 追加，全量替换候选要求 head_seq(base_seq)。
3. **投递证明与历史分离**：watermark 只在常规响应成功事务内推进；summary/tool result 不推进；pending 输入在物化事务中写真实 item，未采样项不进摘要覆盖范围。
4. **工具批次用 SQL 约束表达**：`tool_calls.call_id` 与 `tool_results.call_id` 唯一、result 按 call seq 排序投影；取消写带原因的真实 result；成功响应后才关闭 turn。不要先写“批次已开”再依赖投影。
5. **压缩安装一个事务**：验证候选 → 写 checkpoint + suffix 保留/引用 + 更新 active checkpoint/generation + 更新 usage/watermark；0 行受影响即 stale。网络摘要/请求全部在事务外。
6. **fork/revert 以 thread 为单位**：fork 新 thread + 前缀选择；revert 关旧运行后在同一事务切换 active history/版本；旧数据保留审计；UI 明示外部副作用不回滚。
7. **只移植被证明有收益的增强**：若产品需要工具副作用未知/隐私擦除/跨崩溃无重复投递，逐项写成独立表与故障注入测试；不要以“Codex 也这样”作为理由。

---

## 8. 历史研究文档中与源码不符或未证实之处

以下按文件列出**实质性问题**（不是文字/行号小漂移）。判定基准是最新 main `cfbdbdcc`；对只说 260a94 的 03 另注。

### 8.1 `01-history-state.md`

1. **line/commit 取证口径不一致**：开头称“Line numbers refer to working tree read on 2026-12-30”，但本机 checkout HEAD 是 `260a94b360...`（2026-12-22），最新 main 为 `cfbdbdcc...`（2026-12-28）。其大量行号（如 `history.rs`、`session/mod.rs`、`turn.rs`、`compact.rs`）已与最新 main 偏移；不能把它当 12-30 main 的逐行证据。需统一 pin commit。
2. **“rollout 从不重写 / rollback is an event, not a rewrite”过度泛化**：对 legacy `ThreadRolledBack` 回放成立；但最新 `ThreadRolledBack` 明确“仅保留用于回放，live rollback unsupported”（`protocol.rs:1588-1591`），且 app-server `thread/revert` 会创建新 rollout 并 CAS 替换 SQLite rollout_path（`revert_thread.rs:15-18, 124-155`）。原文把它描述为当前通用回滚机制，需改为“历史 marker 回放语义 + paginated revert 的新 rollout/指针切换语义”。
3. **“persist after lock; if persistence fails, old rollout remains replayable”遗漏了 live/disk 非原子性**：`replace_compacted_history` 先替换 live state，再 `persist_rollout_items` 并忽略它的 bool，最后无条件返回 true（`session/mod.rs:5833-5842, 5883-5896`）。所以失败时旧 rollout 可回放，但当前进程已经切到新 live history；这不是“安装失败回滚 live”。design/13 §6.4 的“先持久化成功再换窗、失败回滚 previous”不是 Codex 当前实现。
4. **遗漏 paginated SQLite 投影**：原文将 rollout JSONL 作为唯一持久化历史。最新 main 另有 `ThreadHistoryMode::Paginated` 与可重建 `thread_history_1.sqlite`（`state/thread_history_migrations/0001_thread_history.sql`、`live_writer.rs:564-588`），以及 SQLite `queued_items` 线程级队列（`state/queue_migrations/0001_queued_items.sql`）。“Codex 只有 rollout JSONL”不完全；准确说法是 canonical JSONL + SQLite 元数据/可重建投影。
5. **“只认最新有效 checkpoint”措辞需纠正**：01 的多处正文其实更接近“最新一个；不完整则全量 replay”，但应明确写：没有 latest-usable fallback；最新 malformed checkpoint 也不会退回旧 checkpoint（`compaction_checkpoint.rs:1-2, 15-56`；`rollout_reconstruction.rs:62-93`）。
6. **“普通 append 不 bump version 所以 generation 不够，需要 pointer identity”正确但不完整**：还必须是 **prefix 候选才允许 append 后继续安装**；complete/audio 快照对 append 是冲突。v5 应区分 prefix 与 complete 两种候选，不要笼统说“普通 append 不使候选失效”。（01 自己已提到音频例外，03 的 CAS 三元组和 v4 §6.4 容易把它压平成通用规则。）

### 8.2 `02-prompt-budget.md`

1. **行号已漂移**：例如 `compact_remote_v2.rs` 保留选择代码在最新为 772-920（原文 774 附近；差异小但其他如 `turn.rs` pending 预算在最新 335-345 而非 317-330；`context_window.rs` 行号也偏移）。需以最新 commit 重取。
2. **没有显式 output reserve 公式**：原文列了 95% effective window 与 90% auto-compact，但没有明确“Codex 不按 max_output_tokens 单独预留”；读者容易沿用 Anthropic 式 `context - max_tokens` 假设。源码只有 95% headroom 注释（`openai_models.rs:510-513`）与 90% 阈值，fallback buffer 只在 TokenBudget。应补充这一点。
3. **“compaction summary prompt”容易被误读为所有压缩路径**：只有 local/legacy 用四 bullet `SUMMARIZATION_PROMPT`；Remote V2 是服务端 opaque `Compaction`（`CompactionTrigger` 请求、输出必须恰好一个 `Compaction`）。原文 §5.1 已写到 V2，但若引用“摘要提示词/摘要保真”应区分两路径，不能把四 bullet prompt 当作 V2 的约束。
4. **保留/媒体描述基本可见，但注意“旧摘要/new summary”不是唯一保真手段**：pending mail、explicit pins、retained host facts 与 checkpoint 才是主要；文档正文已提到，但建议避免“prompt 保真”式归因。
5. **文末有重复段落/编号（§6 重复出现）**属于文档质量，不是源码事实错误。

### 8.3 `03-turn-concurrency.md`

1. 该文一开始明确 pin `260a94b360`，所以对那个 commit 的多数机制与源码吻合；但**不是最新 main 的逐行证据**，行号/部分路径需重取。最新加了很多新结构（回复型输入 admission、`InterruptIfNoPendingInput`、paginated SQLite、`thread/revert`、durable queue）。
2. **“普通 append 不使候选失效”应加条件**：仅 prefix compaction；complete/audio snapshot 会被 append 拒绝（见 01/本节 2.2）。
3. **“pending input 重启后完全不可恢复”只对 active turn 内存 queue 成立**：最新有 app-server SQLite `queued_items` / `QueueStore` 保存线程级排队用户提交（`state/queue_migrations/0001_queued_items.sql`, `thread-store/src/queue_store.rs`, `app-server/src/message_processor.rs:383-412`）。已进入 active turn 的未记录输入仍只在内存 park；但这不等于所有用户排队输入都不可持久化。原文 §6D 结论需限定。
4. **`Op::Interrupt / Cancel`**：最新没有 `Op::Cancel`；`InterruptIfNoPendingInput` 是重要新变体。若把“Cancel”当成核心 Op，应纠正为 provider `ResponseInterrupt::Cancel` / `Drain` 或 `CleanBackgroundTerminals`。
5. **手动 `/compact` 与恢复路径**：最新 `run_remote_compact_task` 仍为 standalone manual；但 compaction install/persistence 的非事务边界（live 先切、persist 后做且不检查）需纳入“何时算安装成功”的判断；不要照原稿推导成“持久化先于 live 切换”。

### 8.4 `04-persistence-crash.md`

1. 这是 **Guncat 现实现审计**，不是 Codex 源码证据；其新内核建议（自建 Journal/CommitMarker、fsync 目录、快照）不能反过来当作 Codex 设计。本文不将其条款视为 Codex 已验证方案。
2. 其建议的“每事务 fsync/目录同步”强于 Codex 普通 rollout 的实际行为：Codex 普通 `RolloutRecorder.flush` 只做 file.flush，不 `sync_data`；只有 realtime 同步路径才 fsync（`rollout/src/recorder.rs:2042-2060`）。如果目标是 Codex parity，不必自建这一层；如果目标是 Guncat 移动端抗掉电，则应独立论证。

### 8.5 `08-working-memory-patterns.md`

1. 对 Codex prompt 的结论（四项、无六节/证据引用要求）**得到最新源码确认**（`prompts/templates/compact/prompt.md`）。不要引用为“Codex prompt 要求六节”。
2. `RetainedContext` 的 family 上限/不可见/持久化概括与最新源码一致（`history/src/retained_context.rs:1-2, 32-34, 225-253`）；但“Codex 会防止 WorkingMemory 退化”的推荐应标为 Guncat 推断/增强，不是 Codex 已实现能力。
3. 原文引用的若干 `compact.rs` 行号（如 `768-874`、`875-887`）基于旧工作树；最新 main 行号/路径已变化（`compact.rs` 现为 800+ 行且顶部已有 local prompt 引用）。事实大体仍在，但应重新 pin commit。
4. **不要从 Codex 推出“Rollback 可撤销所有会话内工作状态”**：Codex retained facts 确有 rollback 处理（按 instruction/source/acceptance），但外部文件/命令副作用不回滚；WorkingMemory/证据链是 Guncat 自建能力。

### 8.6 `09-cost-validation-model.md`

1. 主要是 Guncat 当下面向成本/能力验证的建模与仿真建议，**不是 Codex 源码取证**；不应把其中的阈值/账本 schema 当作 Codex 已实现事实。
2. 可保留其与 Codex 一致的方向：服务端 usage 锚定、缓存命中单列、摘要净成本计账、不要用结构齐全冒充语义正确；但须明确 Codex 的 `cached_input_tokens`/`cache_write_input_tokens` 是 provider usage 字段，不能要求所有 provider 都提供。

### 8.7 `design/13-coherent-v4-architecture.md`

1. §6.4 “先持久化成功再换窗、失败回滚 previous”不是最新 Codex 行为；Codex 是锁内改 live + 之后 persist checkpoint，且忽略 persist 返回（见 1.2）。如果 v5 要强一致，就让 SQLite 安装事务来做，并明确这是比 Codex 更强的保证。
2. §4/§5 的 `DeliveryUnknown` / `ToolOutcomeUnknown` / `DirectiveDelivery` / `ToolBatchSealed` / `SamplingIntent` 在 Codex 本地完整树与最新关键路径均未发现实现；它们是 Guncat 为了防止自己选择的投递/工具语义风险而新增的机制，不是“Codex 同款”。
3. §5.5 “稳定 aborted result = UUIDv5 + `"aborted"`”只对应 `normalize::ensure_call_outputs_present` 的投影补齐；运行时 abort 使用带原因文本的普通 output（`AbortedToolOutput`）。不要把两者合并成同一事实层。
4. §8/§9/§10 的自建 Journal/CommitMarker/chainHash/Merkle closure 是 SQLite ACID 的替代实现；Codex 没有这些机制。对单一 SQLite 权威库的移动端内核，它们属于不必要复杂度（除非另有跨进程/不可信存储/可证明擦除等硬需求）。
5. §4.1/§11 的 `sampledThrough` per-branch 标量、跨分支禁止重投与 `reDeliveryForbidden` 不是 Codex 的直接结构：Codex 是当前 history metadata 的 `sampled_through_sequence`；fork 新线程、revert 新历史，不存在同 thread 多活 branch 的命名空间。若要支持多 branch，v5 应显式设 branch/thread 维度并承担其验证，而不是假称 Codex 原语。
6. §10 的 RetentionManifest/Merkle 与 §11 的 DeliveryUnknown 把“Codex 没解决的问题”与“Codex 已证明的机制”混在一起；建议报告把两类分开：A 类 Codex 可核验（replacement、latest-only、watermark、call 顺序、cache 稳定 ID、host facts、revert 边界）；B 类 Guncat 自选增强（DeliveryUnknown、ToolOutcomeUnknown、Merkle、WorkingMemory verifier、隐私擦除代次）。

### 8.8 其他具体小项

- `08`/`02` 引用 `COMPACT_USER_MESSAGE_MAX_TOKENS` 在 `compact.rs:73`；最新 main 是 `core/src/compact.rs:71`。行号漂移，不是值错误。
- `01` 引用 `core/src/session/turn.rs` 多处行号（如 pre-sampling 1760、post-turn 1058）在最新 main 移到 1817、1114 等；不要直接沿用。
- 历史材料反复使用“Codex 当前”但实际取自 260a94b（12-22）；而 01 又标 12-30。报告应把“commit + 读取日期”作为每张证据表的第一列。

---

## 附录 A：可核验 URL 与关键文件

基线 commit：`cfbdbdcc4a6308425c91e70d30fca332f1bdd530`

- Commit 时间线：<https://github.com/openai/codex/commits/main.atom>
- 仓库树（可按 commit 浏览）：<https://github.com/openai/codex/tree/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs>

**核心历史/协议**

- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/history/src/lib.rs#L68-L104>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/history/src/lib.rs#L476-L501>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/history/src/lib.rs#L647-L731>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/history/src/compaction_checkpoint.rs#L1-L57>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/history/src/compaction_resume_metadata.rs#L15-L69>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/context_manager/history.rs#L130-L181>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/context_manager/history.rs#L902-L950>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/context_manager/history.rs#L1130-L1196>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/context_manager/sampling.rs#L1-L76>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/context_manager/normalize.rs#L1-L188>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/rollout_reconstruction.rs#L62-L93>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/rollout_reconstruction.rs#L224-L724>

**压缩、预算、输入、工具**

- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/turn.rs#L1817-L2035>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/async_compaction.rs#L24-L229>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/compaction_replacement.rs#L22-L75>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact_remote_v2.rs#L583-L870>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact_remote_v2_installation.rs#L16-L330>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact_remote_v2_attempt.rs#L97-L360>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact_pending_input.rs#L1-L49>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/prompts/templates/compact/prompt.md>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/prompts/templates/compact/summary_prefix.md>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/protocol/src/openai_models.rs#L498-L638>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/context_window.rs#L31-L207>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/turn_input.rs#L553-L709>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/turn_input.rs#L1106-L1281>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/input_queue.rs#L65-L199>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/input_queue.rs#L482-L648>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/stream_events_utils.rs#L353-L496>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/tools/parallel.rs#L347-L359>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/tools/parallel.rs#L400-L559>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/utils/output-truncation/src/lib.rs#L48-L196>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/unified_exec/mod.rs#L76-L256>

**持久化、fork/revert、telemetry**

- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/mod.rs#L5690-L5910>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/session/mod.rs#L6279-L6313>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/thread-store/src/local/live_writer.rs#L540-L592>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/rollout/src/recorder.rs#L2042-L2195>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/state/thread_history_migrations/0001_thread_history.sql>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/state/queue_migrations/0001_queued_items.sql>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/thread-store/src/local/revert_thread.rs#L15-L156>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/app-server-protocol/src/protocol/v2/thread.rs#L625-L661>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/app-server-protocol/src/protocol/v2/thread.rs#L1412-L1424>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/app-server/src/request_processors/thread_processor.rs#L2461-L2645>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/app-server/src/request_processors/thread_processor.rs#L5837-L5855>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/thread_rollout_truncation.rs#L155-L264>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/rollout-trace/README.md>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/rollout-trace/src/model/conversation.rs#L171-L211>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/rollout-trace/src/model/runtime.rs#L80-L112>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/compact.rs#L512-L598>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/analytics/src/facts.rs#L505-L527>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/client.rs#L879-L892>
- <https://github.com/openai/codex/blob/cfbdbdcc4a6308425c91e70d30fca332f1bdd530/codex-rs/core/src/client.rs#L1439-L1479>

## 附录 B：限制与未做项

- 采用 GitHub `raw.githubusercontent.com` 直接读取公开文件；GitHub REST API 未认证请求遇到 403 rate limit，所以 commit 取自公开 Atom feed，文件内容用 raw URL 核验。
- 未下载/构建完整仓库，未运行 Rust 测试；所有结论为静态源码核验 + 文档对照，未进行运行时复现。
- 未穷尽上游所有 crates/未来文件；对“未发现 v4 术语”的结论，限定为本地完整 checkout 260a94b 全树检索 + 最新 main 关键路径读取。
- “移动端可直接同构”的表结构/CAS 为工程推断，不是 Codex 源码声明；HarmonyOS relationalStore 的具体事务、WAL、同步与后台限制需另行用设备/系统版本验证，不应以本文代替实测。
- 历史报告 05/07/10-29 等不在本次核验范围；本报告只核对任务指定的 01/02/03/04/08/09 与 design/13。

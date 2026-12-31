# 42 — Codex 核心源码直接深读与 v6 精简架构方向

时间：2026-12-31 UTC（Round 8，停手后重审）
取证根：本机 Codex checkout `C:/Users/a1519/Documents/GitHub/codex`，HEAD `260a94b360`（2026-12-22）。本文件由主线直接阅读源码得到，不作为最新 main 的逐行证据（最新 main 已有子代理 `research/30` 核验）。
定位：用户叫停开工后的架构反思；不写代码、不做生产实现许可。

## 1. 直接源码取证（主线本人读取）

### 1.1 四层分离与带外元数据
- `codex-rs/history/src/lib.rs:83-104`：`CodexHarnessMetadata` 与 `ResponseItem` 分离持久化；`history_sequence` 是 thread-local append sequence，`sampled_through_sequence` 是“最高被常规请求覆盖并记录模型输出的输入序号”，压缩携带但不推进，永不可见模型。
- `codex-rs/core/src/context_manager/history.rs:154-156, 1028, 1146-1191`：`ContextManager` 维护 `history_version`、`reset_version`、`user_message_revision`、`guardian_review_context_revision` 多轴版本；`replace_annotated`（整体替换）与 `replace_compacted`（压缩安装）才 `history_version += 1`；`replace_annotated` 同时推进 `reset_version`。普通 `record_items`（`:796-834`）是 append，不递增 history_version。
- `record_annotated_items` 中的注释（`:808-834`）：**tool output truncation applies only to live history, preserving full rollout payloads**——实时模型历史做截断，持久 rollout 保留完整内容；截断是 live projection 行为而非删除日志。

### 1.2 压缩检查点与重建
- `codex-rs/history/src/lib.rs:632-667`：`CompactedItem { message, replacement_history: Option<Vec<ResponseItemEnvelope>>, guardian_history, retained_context, window_number, first_window_id, previous_window_id, window_id, compaction_response_id, latest_token_usage_record, resume_metadata }`。检查点保存**精确的替换向量**，冷恢复直接装回；不是“让模型再读摘要猜历史”。
- `codex-rs/core/src/session/rollout_reconstruction.rs:68-97`：`select_input_compaction` 只选择**最新一个** `Compacted`；若该最新检查点缺 `replacement_history`、`window_number` 或（非分页）缺 `resume_metadata` → 返回 None，**全量回放**，绝不退回更旧检查点（与 research/30 一致）。
- 同文件 `:100-190`：replay 以 `ActiveReplaySegment` 分段处理 turn、turn_completed、user-turn 计数、world_state replay、history checkpoint、window、rollback（`pending_rollback_turns` 按真实 user turn 消耗）。恢复并非简单 `latest checkpoint + 原样后缀`，还重构 turn 边界、settings baseline、reference context item、world-state baseline、window 元数据。
- `codex-rs/core/src/thread_rollout_truncation.rs:45-83`：fork 前缀按解析后的 `TurnItem::UserMessage` 边界定位（`user_message_positions_in_rollout` 应用 `ThreadRolledBack` 后的有效历史）；`fork_prefix_len` 取第 n 个用户消息位置，不存在则取未完成 turn 起点或全量；`close` 在 fork 副本写入 `InterruptedTurnHistoryMarker` + `TurnAborted` 事件。

### 1.3 压缩与 pending 输入
- `codex-rs/core/src/compact_pending_input.rs:1-49`：
  - 模块注释：delivery 只由常规推理 checkpoint 证明，compactor 输出永不证明投递；
  - `pending_mail_sequence`：取 history_sequence > sampled_through 的第一条 `AgentMessage`；
  - `is_retained_pending_mail`：AgentMessage 且 sequence ≥ first 且 token ≤ `MAX_RETAINED_AGENT_MESSAGE_TOKENS=10_000`；
  - `insert_summary`：把 summary 插到第一条 sequence ≥ pending_first 的保留项之前；无 pending 则追加末尾。即**摘要插在未采样 pending mail 之前，pending mail 与其后输入保持在 summary 之后**。
- `codex-rs/core/src/compact.rs:73`：`COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`；`:430-471`：以 final compactor input 计算 pending_sequence；把新历史中的 pending mail 去掉，再按 history_sequence 重排回保留项；`:478-497`：`replace_compacted_history(new_history, ..., CompactedHistoryMetadata{...}, ...)` 后 `recompute_token_usage`；`:74` 附近有 `SUMMARIZATION_PROMPT` 引用。说明 Codex 的摘要契约比我们 v4/v5 的六节/11 类 WorkingState 简单得多，核心是保持精确替换向量 + pending 排序 + 强制 token 重算。

### 1.4 RetainedContext：Codex 真正的“长期工作记忆”增强
- `codex-rs/history/src/retained_context.rs:1-37`：模块注释：“Bounded host-owned facts outside the model's compaction contract. Checkpoints and live recording use the same admission rules; rendering is a consumer concern.” 常量 `MAX_FAMILY_RECORDS=8`、`MAX_RECORD_BYTES=16_384`、`MAX_FAMILY_BYTES=65_536`。
- `:228-270`：`RetainedContext` 实际字段：`accepted_file_audio`、`verified_answers(VecDeque<VerifiedAnswer>)` + `verified_answers_incomplete`、`user_messages(VecDeque<RetainedUserMessage>)` + `user_messages_incomplete`、`assistant_messages(VecDeque<RetainedUserMessage>)`（独立预算，注释：“Assistant context has a separate budget so it cannot evict user restrictions”）、`message_retention`、`assistant_messages_incomplete`、`next_order`、`sender_deliveries`。注释：“Bounded snapshot of retained families, persisted with the parent compaction checkpoint. Facts live until their instruction boundary is rolled back; compaction does not expire them.”
- `:250-300`：`bound_family_with_limit` 按 acceptance order 排序，超限从最旧驱逐并置 `incomplete=true`；再按 JSON 字节预算从最新拟合后缀驱逐，同样置 incomplete。`RetainedUserMessage::bound` 处理单条记录大小上限。
- 关键差异：Codex 的 retained facts 是**宿主所有、有界、按接受顺序、honest incomplete 标志**，不是让模型维护 11 类原子 + 引用/supportStatus + 复杂 validator。`VerifiedQuestionAnswer` 明确“never an inferred permission”，只保存原始问题与宿主验证的用户回答。

### 1.5 输入队列与工具执行（本机 checkout 片段）
- `codex-rs/core/src/session/input_queue.rs:1-120`：`TurnInput` 区分 `UserInput`、`FunctionCallOutput`、`ResponseItem`、`InterAgentCommunication`；`UserInputMetadata.acceptance_order` 随排队输入传递；`InputQueueEntry` 带 `is_initial_submission`；队列与附加 context 分离。说明“输入队列”不只是总 mailbox，而是带 kind/acceptance/completion metadata 的结构，承载 steer 与 function outputs。
- `codex-rs/core/src/tools/parallel.rs:1-120`：`ToolCallRuntime` 带 `parallel_execution: Arc<RwLock<()>>`、tool timing/state、`ToolCallOutcome`、`AbortedToolOutput`、`ToolDispatchError::{Call, Aborted(BeforeDispatch|User)}`；工具执行有并发门与取消/中断区分。结合子代理核验的 `FuturesOrdered` 收集，结果按调用顺序而非完成顺序写历史。

## 2. 对照 v5：为什么 v5 不够“工程最优”

| 维度 | Codex 实际 | 我们 v5 | 评价 |
| --- | --- | --- | --- |
| 模型可见历史 | ResponseItemEnvelope 列表 + 带外 metadata | items/branch_items + 多表 + meta_json | 结构相近，但 v5 多 branch 复制/fork 表与版本轴更重 |
| 压缩检查点 | 精确 `replacement_history` 向量 + retained_context + window/resume metadata | manifests + working_states 快照 + validator + pending 保留 | 我们的检查点没有存精确替换历史向量，而是运行时重新渲染 WorkingState/retained；依赖校验器与固定模板，恢复路径更复杂 |
| 长期工作记忆 | 宿主所有 bounded RetainedContext（user/assistant messages、verified answers、sender deliveries；8 条/64KB/16KB；incomplete 标志） | 11 类 model-authored atoms + 引用/支持性校验 + host atom 退役 + 容量子配额 | v5 明显过度设计；把正确性押在模型 JSON 输出与上百校验规则上，未证明收益 |
| token/预算 | 服务端 usage + token_info 更新；live 截断、rollout 保留全文；Compaction 后 recompute_token_usage；COMPACT_USER_MESSAGE_MAX_TOKENS/Retained 上限是明确工程常数 | est_v1 + 多比例子配额 + 容量停机，全部未校准 | v5 参数堆叠、未实证；Codex 更简单且以真实 usage/窗口重算为中心 |
| 输入/投递 | 输入队列 acceptance_order；pending mail 按 history_sequence 插在 summary 之后；delivery 只由常规请求证明 | mailbox + PrepareSampling 物化 + DeliveryUnknown/工具未知 + postDigest | v5 语义正确性目标更强，但把简单队列/水位扩成巨大状态机；需保留的只是最小能力和可证明子集 |
| 工具批次 | ToolCallRuntime 并行门 + FuturesOrdered + aborted 原因；投影只补缺失 output | tool_batches/tool_calls/pending/executing/unknown + intent + sealed 规则 | v5 更严格（移动端副作用未知有价值），但状态/命令/约束过重；应压到最小 |
| 回滚/fork | rollout 前缀截断按解析后的 user turn 边界；未完成 turn 注入中断 marker；revert 新 rollout + SQLite pointer CAS | RollbackTo 单事务创建新 branch、复制 branch_items、继承 manifest 等 | Codex 更简单；v5 分支/版本/manifest 继承边界复杂，容易引入长期 bug |
| 持久化 | 每线程 rollout JSONL（canonical） + SQLite 投影/元数据 | 每会话 RDB 作唯一权威 + 自建事件表/txn_ledger | RDB 是合理平台选择，但 schema/命令数量过多；Codex 的“轻量日志流 + 可重建投影”值得借鉴 |

**核心批评**：v5 把“Codex 没做的增强”做成了巨型规则系统；同时缺少 Codex 真正的核心优雅——精确 replacement_history、bounded host-owned retained facts、少而清晰的状态轴与输入顺序。v5 规格越来越像补丁集合而不是设计；这不是最优工程设计。

## 3. 整改方向：v6 精简核心（不写代码，仅架构方向）

1. **直接以 Codex 四层为骨架，存储做适配而非另起炉灶**：
   - 每会话一条持久 canonical 记录流（RDB 表或 append log + 表；优先 RDB 事务下把“事件流 + 可重建投影”分开）；
   - 历史项 `ResponseItem` 等价的 canonical item + 带外 metadata（history_sequence、sampled_through_sequence、source、retention）；
   - 检查点存**精确 replacement_history（item 引用向量）**、summary 文本、retained_context 快照、base_version/generation、模型/协议/窗口元数据；恢复直接从最新有效检查点安装替换向量 + 后缀，不在运行时重新“渲染 WorkingState”猜回历史；
   - 回滚/分支/revert 只作用于 canonical 记录与版本边界，投影可重建。
2. **用 host-owned bounded RetainedContext 取代 11-family model-authored WorkingState**：
   - 家族精简为用户约束/用户消息（verbatim）、宿主验证事实/问答、助手承诺、待处理输入、证据引用（host 从原始事件建立，不在每次压缩让模型重写）；
   - 按接受顺序/时间窗，每族固定上限与字节上限，超限驱逐并置 `incomplete` 标志；不可裁用户约束走独立预算，预算不足显式 `blocked` 或 UI 提示，不静默丢失；
   - 模型摘要保持自由文本（或受约束文本），不承担结构化工作记忆正确性；需要保留的“决策/发现/下一步”优先由宿主 facts + 精确来源项 + pending 输入/后缀承载，必要时接受“incomplete”而非虚假完整。
   - 这样 token 成本和正确性都可用更简单不变量证明：保留事实 bounded、来源可验证、驱逐有审计、incomplete 显式。
3. **输入投递最小化**：
   - 输入队列保留 Codex 式 `TurnInput` kind + acceptance_order + started/delivered 状态；
   - `sampled_through_sequence` 只由常规成功请求推进；pending 输入插在 summary 之后（复用 Codex 的规则）；
   - `DeliveryUnknown` 仅在“已 armed 发送意图、无响应”保留一个最小意图行/状态；工具未知副作用只保留最小执行意图 + terminal 判定；不再扩展为 11 类 WorkingMemory 与大量命令。
4. **预算以真实 usage + 简单估算为主**：
   - 以 provider token usage / token_info 重算窗口；本地估算只做发送前保守兜底；压缩后立刻用精确 replacement_history 估算/重算窗口 tokens；
   - 去掉未经验证的子配额/容量停机网，换成少量明确预算上限 + 显式 blocked/incomplete；用真实数据反事实后再加策略。
5. **删除/合并冗余维度**：
   - 去掉 branch_items 复制式表，改用 Codex 式 lineage/rollout 前缀 + 重建投影（或最小 branch 元数据）；
   - 去掉 multi-generation manifest/working_state 原子 validator 网，检查点存 replacement_history 引用向量 + retained_context + summary；
   - 只保留 RDB 事务目录所需最小表：threads、items/rollout、checkpoints、inputs、retained_context、tool_batches/calls（最小）、attempts（最小意图）、usage、payloads。
6. **验证前不写实现**：先用独立红队攻击 v6 精简架构；再用用户认可的小型宿主可执行模型（如果用户允许）证明状态机/故障注入/长程；仍不写生产 ArkTS。

## 4. 下一步研究清单（不开工）

1. 继续直接读 Codex：`turn.rs` 的模型请求构造/工具批处理/stream 取消；`compact.rs` 的 local/remote summary prompt 与 replacement history 构建；`retained_context.rs` 的 admission/rendering；`session/rollout_reconstruction.rs` 后半；`turn_input_queue`/`state/active_turn.rs`；`thread/revert` 全路径；`token_usage`/`context_window`。
2. 把 Codex 的这些机制映射到 Guncat 的 HarmonyOS/ArkTS/RDB 约束，列出“不可机械移植”的桌面假设和替代；去掉我们自创的复杂度，保留最少增强。
3. 形成 v6 单一、自洽、可实现的架构草案；逐条标出恒/不变量与失败边界；用反例攻击它。
4. 只有当 v6 明显更简洁、每个增强都有必要性证明、且验证计划明确时，再评估是否具备开工自信并向用户汇报确认。

## 5. 现状与自评

- 当前仍未具备开工自信；v5 规格不再视为开工许可，保留作为研究资料与反例来源。
- 本轮无代码改动；host model 已删除；工作树纯文档。

# 设计 31 — Lean v6 精确架构（v6.1）：关闭 research/43 的 P0 与开工阻塞 P1

> **[SUPERSEDED BY design/32 — 2026-12-31]** 红队 `research/47-v6-precise-adversarial-review.md` 发现 5 个 P0（工具输出压缩/NO_WORK、异步压缩两阶段、CAS/schema 不一致、items 不可变与交付状态共享、fork 路径/记忆/在飞）与 12 个 P1；现行规范为 `design/32-lean-v6-precise-architecture-v62.md`，本文保留作演进与反例资料。

时间：2026-12-31 UTC（Round 12）
状态：**主线候选精确规范**。取代 `design/30`（方向稿）与 `design/22-29`（v5 规则体系）。仍不授权写代码/开工；需继续反例复审、产品裁决与用户许可。
依据：`research/43-v6-adversarial-review.md`（P0×6/P1×13）、`research/44-codex-turn-tools-revert-evidence.md`、`research/45-v6-self-attack-notes.md`、`research/46-v6-corrections-from-codex44.md`、Codex 源码 HEAD `260a94b`、RDB 证据 `research/29`。
规范效力：本文与 design/22-30 冲突处以本文为准；未在本文件重述的细节不得自动沿用 v5 的 WorkingState/validator/子配额体系。

---

## 0. 一句话与范围

**不可变转录（Transcript）+ 精确 ReplacementCheckpoint + 成员显式的线程投影 + 宿主所有内存事实（Guncat Memory Facts，非 Codex RetainedContext）+ 最小副作用围栏。** Codex 对齐部分是四层分离/精确替换/输入队列/工具顺序/latest-only；其余为 Guncat 增强，明确标注、逐项最小化。

Codex 源码对照纠正（本版必须遵守）：
- Codex `RetainedContext` 是 **model-invisible** 的审阅/授权证据，不是主模型工作记忆；v6 的 Memory Facts 是 Guncat 自创增强。
- Codex replacement：保留 pinned client items（64k budget）+ 最近 user 消息（20k budget）+ active context，summary 追加末尾；若存在指定 pending mail 则把 summary 插在第一条 pending 保留项之前（`compact_pending_input.rs`）。v6 的通用 pending 规则只用于“已物化未采样 user 输入”，不是泛化所有输入；普通输入走输入队列。
- Codex 无持久 tool batch/unknown/CAS/txn_ledger；这些是 Guncat 移动端增强，不进“Codex 同款”措辞。
- `sampled_through_sequence`：Codex 在输出项记录时携带；Guncat 采用更严格“完整成功响应才推进”并明示为增强。
- per-session RDB 事务/加密擦除/设备探针沿用 design/21 + research/29。

---

## 1. 数据模型（每会话 RDB；精确表集）

> 所有表 `created_txn/created_at` 审计列；金额/时间审计。单行文本/JSON 建议 ≤256KiB，大文本 external（见 §10）。

1. `meta(key TEXT PK, value TEXT)`：schema_version, writer_epoch, next_input_seq, next_payload_seq, recover_attempt_seq 等**全局**键。**不得放 thread 级状态**。
2. `conversation_state(id INTEGER PK CHECK(id=1), active_thread_id TEXT NOT NULL, active_run_id TEXT, run_generation INTEGER, status TEXT CHECK(status IN('active','storage_pressure','readonly')), state_version INTEGER, updated_at INTEGER)`。
3. `threads(thread_id TEXT PK, parent_thread_id TEXT, fork_cut_sequence INTEGER, fork_cut_item_id TEXT, fork_reason TEXT, created_at INTEGER, closed_at INTEGER)`。根 thread：parent null, fork_cut 0。
4. `thread_state(thread_id TEXT PK, base_sequence INTEGER NOT NULL, head_sequence INTEGER NOT NULL, next_history_sequence INTEGER NOT NULL, sampled_through_sequence INTEGER NOT NULL, generation INTEGER NOT NULL, current_checkpoint_id TEXT, status TEXT CHECK(status IN('active','archived','closed')), created_txn, created_at, updated_at)`。
   - `base_sequence` = fork_cut_sequence；本 thread 自有 items 的 history_sequence 从 `fork_cut_sequence + 1` 连续分配（`next_history_sequence`）；`head_sequence` = 本 thread 已分配最大 history_sequence（含安装新增 item）。
   - `generation`：每次 checkpoint 安装/重写/破坏性投影变更 +1；`sampled_through_sequence`：单调水位（见 §4.1/§4.5）。
5. `items(item_id TEXT PK, owner_thread_id TEXT NOT NULL, history_sequence INTEGER NOT NULL, kind TEXT NOT NULL CHECK(kind IN('user_message','assistant_message','reasoning','function_call','function_call_output','compaction_summary','memory_context','interrupted_turn_marker','host_context')), role TEXT, payload_ref TEXT, meta_json TEXT NOT NULL, source TEXT NOT NULL CHECK(source IN('user','assistant','tool','install','host','legacy')), turn_id TEXT, created_txn, created_at, UNIQUE(owner_thread_id, history_sequence)`。
   - 不可变；`payload_ref` 指向 payloads（文本/完整结果）；`meta_json` 包含 `protocol`（模型/协议/推理绑定/签名/extra）、`source_input_id`、`source_item_ids`、`delivery_state`（pending|sampled|excluded|legacy）、`install_artifact`（boolean，总结/内存上下文由 checkpoint 安装创建）、`refs`、`truncated/incomplete` 等；不可用于模型业务排序（排序见 §3）。
   - `install_artifact=true` 的 `compaction_summary`/`memory_context` items：属于某 checkpoint 的模型投影材料，**不参与 fork raw 展开**（见 §3.3）；普通 raw items（user/assistant/function/reasoning）是原始证据根。
   - 大 tool 输出：`function_call_output` item 的 payload_ref 指向 **live 可见（截断）文本** payload；`meta_json.full_payload_id` 指向完整 external payload（永久根）；transcript 不丢完整内容。
6. `checkpoints(checkpoint_id TEXT PK, thread_id TEXT, seq INTEGER NOT NULL, parent_checkpoint_id TEXT, base_generation INTEGER NOT NULL, base_head_sequence INTEGER NOT NULL, installed_through_sequence INTEGER NOT NULL, replacement_item_ids_json TEXT NOT NULL, summary_item_id TEXT NOT NULL, memory_snapshot_json TEXT NOT NULL, covered_from_sequence INTEGER, covered_through_sequence INTEGER, model TEXT, provider TEXT, protocol TEXT, window_id TEXT, before_estimated_tokens INTEGER, after_estimated_tokens INTEGER, summary_max_output_tokens INTEGER, usage_json TEXT, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, attempt_id TEXT, created_txn, created_at, UNIQUE(thread_id, seq))`。
   - `replacement_item_ids_json`：**有序 item id 数组 = 模型可见前缀的唯一权威顺序**。
   - `base_head_sequence`：安装前该 thread 有效历史的最大 raw history_sequence（压缩扫描的原始 head）。
   - `installed_through_sequence`：安装事务内该 thread 最终 `head_sequence`（包含安装新建 summary/memory_context items；必须 ≥ base_head_sequence）。
   - **后缀定义**：有效历史中、`replacement_item_ids_json` 之后的部分 = 该 thread 自有 raw items 中 `history_sequence > installed_through_sequence` 且未包含在向量内的全部 items（按 history_sequence 升序）；祖先 items 不会出现在后缀（其 seq ≤ fork_cut_sequence ≤ installed_through_sequence）。
   - `memory_snapshot_json`（≤16KiB）：`{fact_ids:[...], evicted_fact_ids:[...], incomplete:{family:boolean}, total_memory_tokens, reason}`（不含正文；正文在 retained_facts）。
   - `seq` 全局每 thread 自增。
7. `inputs(input_id TEXT PK, client_message_id TEXT NOT NULL, kind TEXT CHECK(kind IN('user','system_context')), payload_ref TEXT NOT NULL, state TEXT CHECK(state IN('accepted','materialized','sampled','cancelled','excluded')), acceptance_order INTEGER NOT NULL, materialized_item_id TEXT, history_sequence INTEGER, delivery_excluded INTEGER NOT NULL DEFAULT 0, created_txn, created_at, UNIQUE(client_message_id), UNIQUE(acceptance_order))`。
8. `retained_facts(fact_id TEXT PK, thread_id TEXT NOT NULL, family TEXT NOT NULL CHECK(family IN('pinned_constraint','user_directive','verified_answer','verified_fact','working_note','artifact_hint','assistant_commitment')), text TEXT NOT NULL, refs_json TEXT, authority TEXT CHECK(authority IN('user_quote','host','model_note')), status TEXT CHECK(status IN('active','superseded','retired','excluded')), acceptance_order INTEGER NOT NULL, supersedes_fact_id TEXT, source_item_id TEXT, source_event_id TEXT, bytes INTEGER NOT NULL, created_txn, created_at)`（追加式：修改状态/取代一律新增行或追加 `fact_events` 事件，不原地改写事实正文）。
   - **pinned_constraint**：仅由用户显式 pin 命令/宿主确认创建，永不驱逐/不被模型修改；超总预算时阻塞（§7）。
   - `user_directive`：用户消息原文（可由宿主按显式 pin 或策略选择；普通用户消息的保留按 §6.3 recent user budget，不放入 retained facts 全量）。
   - `verified_answer`：宿主捕获的 request_user_input 原始 Q/A（若 Guncat 有该工具；否则空）。
   - `verified_fact`：host 从工具回执/验证器/文件观察生成（结构化 predicate + source_event_id/item id）。
   - `working_note`：模型通过显式工具 `save_note(note_kind,text,refs)` 提交（host 校验 item 存在与 quote 精确子串≤480；authority=model_note；可 supersede 自己的旧 note）。
   - `artifact_hint`：host 从结构化工具回执导出的文件/产物路径+hash；无结构化回执时不自动生成（模型可放 working_note）。
   - `assistant_commitment`：可选，宿主保留的助手明确承诺（verbatim 且 bounded）。
9. `outbound_attempts(attempt_id TEXT PK, request_id TEXT NOT NULL UNIQUE, kind TEXT CHECK(kind IN('turn','compaction')), thread_id TEXT NOT NULL, run_id TEXT, state TEXT CHECK(state IN('prepared','armed','finished','failed_pre_send','failed_response','unknown','abandoned','cancelled_pre_send','cancelled_unknown')), base_generation INTEGER, base_head_sequence INTEGER, materialized_input_ids_json TEXT, provider TEXT, model TEXT, protocol TEXT, window_estimate_tokens INTEGER, emission_wire_hash TEXT, emission_semantic_hash TEXT, arm_meta_json TEXT, response_item_id TEXT, response_hash TEXT, response_payload_id TEXT, usage_json TEXT, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, error_class TEXT, error_code TEXT, error_message TEXT, resolution TEXT, created_txn, created_at, armed_at INTEGER, finished_at INTEGER)`。
10. `tool_batches(batch_id TEXT PK, thread_id TEXT NOT NULL, attempt_id TEXT NOT NULL, run_id TEXT, assistant_item_id TEXT NOT NULL, state TEXT CHECK(state IN('open','sealed')), call_count INTEGER NOT NULL, created_txn, created_at, sealed_txn, sealed_at INTEGER)`。
11. `tool_calls(batch_id TEXT NOT NULL, call_id TEXT NOT NULL, ordinal INTEGER NOT NULL, thread_id TEXT NOT NULL, tool_name TEXT NOT NULL, args_payload_id TEXT NOT NULL, intent TEXT CHECK(intent IN('read_only','idempotent_write','non_idempotent','unknown_side_effect')), state TEXT CHECK(state IN('pending','executing','completed','aborted','unknown')), result_payload_id TEXT, full_result_payload_id TEXT, result_meta_json TEXT, result_hash TEXT, result_status TEXT, resolved_by TEXT CHECK(resolved_by IN('host','user')), created_txn, created_at, started_txn, started_at INTEGER, finished_txn, finished_at INTEGER, PRIMARY KEY(batch_id, call_id), UNIQUE(batch_id, ordinal), UNIQUE(call_id))`。
12. `payloads(payload_id TEXT PK, kind TEXT, storage TEXT CHECK(storage IN('inline','external')), text_body TEXT, blob_body BLOB, external_path TEXT, content_hash TEXT, size_bytes INTEGER, preview TEXT, file_state TEXT CHECK(file_state IN('referenced','pending_delete','deleted')) DEFAULT 'referenced', created_txn, created_at)`。
13. `payload_refs(payload_id TEXT, owner_table TEXT, owner_key TEXT, kind TEXT, PRIMARY KEY(payload_id, owner_table, owner_key, kind))`（所有引用同事务登记；GC 闭包依据）。
14. `txn_ledger(commit_seq INTEGER PK AUTOINCREMENT, txn_id TEXT UNIQUE NOT NULL, command_type TEXT, payload_hash TEXT NOT NULL, actor_epoch INTEGER, result_json TEXT NOT NULL, created_at INTEGER)`（result_json 小信封 ≤4KiB：`{ok,code,ids,counts,resultDigest?,postDigest?}`；大对象返回由 committed 行重建，非原样缓存，见 §9）。
15. `events(seq INTEGER PK AUTOINCREMENT, txn_id TEXT, type TEXT, payload_json TEXT, created_at INTEGER)`（payload_json ≤16KiB，超出写 payload 引用/截断标记）。
16. `recovery_runs(id TEXT PK, actor_epoch INTEGER, started_txn, actions_json TEXT, pre_digest TEXT, post_digest TEXT, created_at INTEGER, finished_at INTEGER, actions_count INTEGER)`。
17. `usage_records(attempt_id TEXT PK, thread_id TEXT, kind TEXT, provider TEXT, model TEXT, protocol TEXT, usage_prompt INTEGER, usage_completion INTEGER, usage_cached INTEGER, usage_reasoning INTEGER, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, window_estimate_tokens INTEGER, estimate_version TEXT, usage_source TEXT CHECK(usage_source IN('provider','estimated','unknown')), created_at INTEGER)`（与 outbound_attempts 1:1；真实 usage 缺失写 null + source unknown，不写 0）。

不设 `branch_items`、`working_states`、`manifests`、`compaction_jobs`、`payload_allocation` 等 v5 表。payload 外置文件先写后引用：写入成功后才提交引用；孤儿文件由 GC/启动扫描（记录在 blob/payload 状态 + 目录扫描，见 §10）。

---

## 2. 身份、序列与线程路径（关闭 P0-5/P2-1）

- `items.item_id` 全局 UUID 风格稳定 ID；`(owner_thread_id, history_sequence)` 唯一。`history_sequence` 是 **thread-local append 序号**，不用于跨 thread 排序；有效投影排序见 §3。
- 根 thread：`base_sequence=0`, `next_history_sequence=1`, `head_sequence=0`。
- fork 新 thread T2 from T1 at fork_cut_sequence C（合法边界 item seq）：`threads(T2,parent=T1,fork_cut=C)`；`thread_state(T2, base_sequence=C, head_sequence=C, next_history_sequence=C+1, sampled_through_sequence=继承前缀中已采样输入的最大序/或0, generation=0, current_checkpoint_id=NULL/或继承 checkpoint(§3.3), status=active)`。T2 自有新 items 从 C+1 连续分配；T1 可继续在自己 namespace 分配序号（T1/T2 可有相同 seq 不同 item，但不在同一条 lineage 路径中；任何查询必须带 thread_id/lineage 范围）。
- **有效历史定义** `visibleHistory(thread T)`（模型可见投影的权威公式）：
  - 若 `thread_state.current_checkpoint_id` C 存在（且校验通过）：
    `visible = C.replacement_item_ids_json` 按数组顺序解析出的 items（过滤 `delivery_excluded=true` 的 item） **+** `suffixItems`：本 thread 有效 raw items（沿 lineage 路径属于 T 的 items，`owner_thread_id` 在其 lineage 上且 seq 在该段范围）中 `history_sequence > C.installed_through_sequence`、未出现在 `replacement_item_ids_json`、且未 `delivery_excluded` 的 items，按 history_sequence 升序。
  - 若无 checkpoint：`visible = effectiveRawItems(T)`（沿 lineage 路径取 items，排除 `install_artifact=true` 且未被 checkpoint 引用的项？无 checkpoint 的 fork raw 展开规则见 §3.3），按路径顺序/seq 升序。
- `sampled_through_sequence`（thread_state）是**只增水位**，定义为有效历史中已成功交付的连续 raw 序列的最大值（仅审计/待处理辅助）；pending 判定优先使用 per-item `delivery_state`（§4.1）；恢复时 `sampled_through_sequence = max(thread_state.sampled_through_sequence, checkpoint.carried, 有效 items 中已采样输入的最大 seq)`，绝不因 checkpoint 快照回退（关闭 P0-6）。`CompleteAttempt` 成功事务更新 thread_state 与 item/input delivery_state 于同一事务。
- **fork 前缀语义（关闭 P0-3）**：
  - 若 T1 有合法 checkpoint C 且 `fork_cut_sequence >= C.installed_through_sequence`：T2 **继承 checkpoint 向量 + T1 在 `(C.installed_through_sequence, C.fork_cut]` 的有效 raw items**：在 fork 事务中为 T2 创建 `inherited_checkpoint`（新 checkpoint_id，thread_id=T2，replacement_item_ids = C.replacement_vector + 这些 raw item ids（按 seq），installed_through_sequence=fork_cut_sequence，base_head_sequence=fork_cut_sequence，parent_checkpoint_id=C.id，memory_snapshot 从 C 的快照过滤掉 source item 在 fork 后的 facts/notes，标 incomplete 若被过滤）；T2 后续新 items seq>fork_cut，作为后缀。
  - 若 `fork_cut_sequence < C.installed_through_sequence`（切点落在已压缩前缀内/安装产物范围内）：T2 使用 **raw 展开**：`visible = effectiveRawItems(T1) 中 history_sequence ≤ fork_cut_sequence 且 install_artifact=false 的 items`（ancestor raw items 属于各祖先 thread，按其 seq 范围），无 checkpoint；T2 新 items seq 从 fork_cut+1 起。这是“重新展开原始历史”，不包含旧 summary/host 渲染，不双份。
  - 若 T1 无 checkpoint：直接 raw 展开（同第二条，排除 install_artifact 项）。
  - 合法 fork 边界：按有效历史解析后的 user message item/完整工具批次末尾/assistant final boundary；切点落在 assistant calls 与 outputs 之间非法（`fork_cut` 取 boundary item 的 seq；不能只取 numTurns）。不完整 turn 在 fork T2 的副本中按 Codex fork 规则追加 `interrupted_turn_marker`（新 item，source=host，install_artifact=false）。
  - **fork 后 Memory Facts 过滤**：pinned_constraint 若 source_item_id 不在 T2 有效前缀内且无法重新定位 → 保留为事实但标注 `incomplete:source_out_of_prefix`（不静默删除）；working_notes/verified_facts/artifact_hints/answers 只保留 source item 在 T2 前缀内或 source_event 仍有效的行；其余从新 T2 snapshot 的 fact_ids 排除并记 `evicted_fork`；T2 新 snapshot 标 per-family incomplete 若发生排除。不继承旧 checkpoint 的 memory_snapshot 摘要标志而是按过滤结果重建。
- `meta.next_payload_seq` 等全局计数仅由 actor 单写者分配；`thread_state.next_history_sequence` 由事务内 CAS 递增。

---

## 3. 模型可见投影与 Checkpoint（关闭 P0-1/P0-2/P0-4）

### 3.1 投影顺序（INV-CP1/CP2）
- **模型可见项顺序 = `checkpoint.replacement_item_ids_json` 数组顺序（位置权威）+ suffix raw items（seq > installed_through_sequence，按 seq 升序，排除 excluded）**。`history_sequence` 永不用于对整个 visibleHistory 再排序。
- 没有 checkpoint 时 = effectiveRawItems 顺序（沿 lineage 的 seq 升序）。
- 恢复/每次 Prepare/协议适配器必须调用同一 `resolveVisibleHistory(thread)`；任何投影必须先取 active checkpoint 向量再取 suffix。

### 3.2 压缩输入与 replacement 构造（唯一算法 `buildReplacement`）
触发点：安全边界（无 open batch/unknown、无 prepared/armed、无 running attempt；消息/工具批全部 terminal；active thread）。
输入：`E = resolveVisibleHistory(thread)`（含旧 summary/memory context 项）、当前 `memoryFactsSnapshot`、当前 model/profile/window。
1. **摘要输入**：`E` 中全部内容（previous summary item 文本作为历史一部分 + 原始/保留项按投影顺序） + host facts 渲染 + pending 指示；允许并必须延续旧 summary 文本 → 新 summary 为“旧 summary + 新 suffix”的更新（**不再声称禁止摘要的摘要**；但必须包含上一 checkpoint 之后新增的原始 items，不能只看旧 summary）。若 `E` 超摘要模型窗口：按投影顺序分段（段边界不拆 tool 对/不拆连续项组；中间摘要文本存 `outbound_attempts` 的中间文本或 checkpoint staging payload，记录每段 usage/cost，最终只有最后一个 summary 安装为 checkpoint；任一段失败不安装）。
2. 计算 `Tnew = next_history_sequence` 起始；创建新 summary item `S_new`（kind=compaction_summary, source=install, install_artifact=true, id 新, 文本=新摘要，history_sequence 最终追加）与 memory context item(s) `M_new`（kind=memory_context, source=install, install_artifact=true，文本=确定性渲染的当前 memory facts 快照；可多个但固定顺序；新 item 先暂存于构造列表，安装事务中 append 并取 seq）。
3. **保留集合 R**（来自 E 的非吸收项）：
   - 排除所有旧 `install_artifact=true` items（旧 summary、旧 memory_context）以及 `delivery_excluded` items；
   - `pinned/client` items：`retained_facts` 中 `pinned_constraint`/explicit pinned items 若存在对应原始 user item → 保留其原文 item 引用（或由 host_context 渲染；v1 统一用 pinned 的 memory context 渲染，不再单独保留 user item，避免重复；但最近 user messages 保留原文）。
   - **最近普通 user 消息**：从 E 的 user_message items 中按投影顺序从新→旧选择，跳过 `delivery_state='pending'`（留待 pending 集）与 install_artifact；预算 `recentUserBudget = min(20_000, floor(0.15*(contextWindow-maxOutput-safety)))` tokens；每条若整条估算 ≤ remaining 整条保留；若 newest 单条 > remaining，头尾截断至 remaining 并标 `truncated=true/incomplete`（记录 original tokens/kept tokens）；否则跳过老项；结果按原顺序升序进入 R。
   - **Memory Facts 渲染 M_new**：pinned_constraint（永不可裁，若超过 hard 预算 → 压缩安装失败 `BLOCKED_MEMORY_CAPACITY`）、verified_answer/verified_fact/working_note/artifact_hint/assistant_commitment 按 family 优先级 + 旧→新接受顺序（或新→旧保留）渲染进 memory_context 文本；预算见 §7；被 Evict 的注记 `incomplete` 写入 memory_snapshot_json；M_new 放在 R 中（位置：R 的 user 消息之前或之后固定——选 **M_new 最前**，随后最近 user 消息 R_user，保持固定可缓存）。
   - `pendingMaterialized` P：E 中 `kind='user_message'` 且 `meta.delivery_state='pending'` 的 items（已物化未采样、未 excluded），全部保留，按原顺序升序；**它们不进入摘要覆盖**（或仍作为摘要输入但必须原样保留在 summary 之后）；最终向量位于 summary 之后。
   - `accepted 未物化 inputs`（队列中无 item）：**不进 R/向量**；保留在 inputs 表，checkpoint 安装后的下一次 Prepare 将它们物化为新 items（seq > installed_through）→ 自然位于 summary/向量之后，不丢。这就是 Codex pending mail 规则在 Guncat 的准确对应（只针对已物化 user_message；未物化走队列）。
4. **向量顺序（唯一）**：
   ```
   replacement_ids = [M_new payload item ids...] + R_user_ids (original ascending order) + [S_new item id] + P_pending_ids (original ascending order)
   ```
   （无 pending 时 S_new 位于尾部；有 pending 时 S_new 在 pending 之前；这对应 Codex summary 末尾/pending 前插及我们 memory 上下文在前的确定性组合，**取代 design/30 的 `[summary]+pending+...` 写在最前**）
   - 所有 ids 去重（按 item_id，首次出现保留）；旧 summary/旧 memory_context 不在 replacement_ids 中（它们只保留在 transcript/旧 checkpoint 审计）。
5. **安装前预算与收敛**（关闭 P1-4/P1-6/P1-7）：
   - 计算 `projectedTokens = estimatePromptTokens(current base instructions + tool schemas + projection of replacement_ids + current model/protocol overhead)`（估算字段与版本记录；真实 usage 另存，不混用）。
   - `hardWindow = contextWindowTokens - maxOutputTokens - safetyTokens`（safety 默认 max(1024, 10% contextWindow)）。
   - 若 projectedTokens > hardWindow：依次收缩可驱逐项：先 recent user 消息（从最老开始丢弃/截短并置 incomplete），再 memory 非 pinned facts（按 family 优先级驱逐并置 incomplete），再缩短 summary？summary 超过 summaryMaxOutput 则绝不截断，返回重试/失败；若仍超 hardWindow（pinned constraints/system/tools/pending 单独超）→ **不安装**，返回 `BLOCKED_MEMORY_CAPACITY`/`BLOCKED_CONTEXT_CAPACITY`（原因/最小不可裁项/建议），旧状态不变。**不允许安装一个自身超窗的 checkpoint。**
6. **安装事务（关闭 P0-5/P0-6）**：
   - 预条件（在 actor reduce 内）：
     - attempt state='armed'（或 compaction attempt 已 finished? 成功安装前提 Request response 已 armed）；thread T active；`thread_state.generation == attempt.base_generation`；`thread_state.current_checkpoint_id IS attempt.base_checkpoint_id`；`meta.active_thread_id = T`；运行归属/ownership。
     - `base_head_sequence == thread_state.head_sequence`（安装前最后 raw head；本 actor 在 armed 后不会允许同 thread 新增其他 items；所有其他命令不会插入，但 CAS 仍防）。
   - 事务 ops：
     1. CAS locks: `UPDATE thread_state SET generation=generation+1 WHERE thread_id=? AND generation=? AND current_checkpoint_id IS ? AND status='active'`（changes==1；同时 `UPDATE conversation_state ... WHERE id=1 AND active_thread_id=?` 或先校验）。
     2. 追加新 items（M_new/S_new）到 items 表（assign seq from thread_state.next_history_sequence; update next_history_sequence/head_sequence by count）。M_new 是 render 时创建的 item（payload inline 文本）；S_new 同理。
     3. append `inputs` materialized updates? 已物化的 pending 未改（保持 delivery_state pending）；accepted 未物化不动。
     4. 写 `memory_snapshot_json` 到 checkpoints 行 + `replacement_item_ids_json`（含新 M/S ids）、`installed_through_sequence = new head_sequence`、`base_head_sequence = 旧 head_sequence`、`covered_through_sequence`（记录压缩窗口覆盖的 raw seq 范围）、`model/provider/protocol/window_id`、`before/after estimated tokens`、summary attempt usage/cost/duration、`parent_checkpoint_id = 旧 current_checkpoint_id`、`attempt_id`。
     5. `UPDATE thread_state SET current_checkpoint_id=? WHERE thread_id=? AND generation=?`（CAS；changes==1 否则 rollback）；`UPDATE outbound_attempts SET state='finished', response_item_id=?, usage/cost..., finished_at=? WHERE id=? AND state='armed'`。
     6. 写 compaction_metrics（见 §8）到 checkpoint 列/events；更新 `thread_state.sampled_through_sequence = max(current,值)`（继承，不推进）；thread_state.generation++。
   - 失败/过期：任何 CAS changes==0 → rollback，attempt→rejected，审计 stale（不安装，不改变旧 checkpoint）。
7. **连续压缩**：下一次压缩 `E = 旧 checkpoint replacement_ids 解析 + suffix`；旧 summary 文本参与摘要输入；旧 `install_artifact` 项被排除于新 R；pending 集只取仍 `delivery_state='pending'` 的 user items（不会因旧向量含它而重复——按 item_id 去重且从 E 中识别后放入 P 一次）；旧 M 渲染被新 M_new 替换；旧 summary 不进入新向量只进入摘要文本；所有新 items 分配新 seq；`installed_through_sequence = new head`；suffix 再次按 > installed_through 取 → 无重复、无丢失。需测试 C1→普通 U→C2 连续压缩与恢复恢复两次。
8. **latest-only 恢复**：启动/重开先读 `thread_state.current_checkpoint_id`（只取 active thread 的当前指针）；若 checkpoint 行缺失/字段不完整/replacement ids 任一 item 缺失或 payload元数据缺失/窗口信息缺失 → **全量 raw 回放**（`visibleHistory` no checkpoint = effectiveRawItems(thread) 排除 install_artifact=false? 对于当前 thread 有旧 checkpoint 但损坏，回放 raw path items 排除 install_artifact=true，且应用 fork 前缀规则）；**绝不退回旧 checkpoint**。恢复后 `visibleHistory` 与 checkpoint 安装时一致；sampled 取 max（§2）。

---

## 4. 输入、请求、投递与投递排除（关闭 P1-9、P0-6）

### 4.1 输入状态
- `AcceptInput(clientMessageId, kind, payload_ref)` → inputs state=accepted, acceptance_order=next_input_seq++；`client_message_id` 幂等（同正文返回原 input；不同内容冲突）。
- `CancelInput(input_id)`：仅 accepted→cancelled；已 materialized 不可撤回（通过 fork/edit 或 ExcludeInput）。
- `PrepareSampling` 物化全部 accepted pending 输入：按 acceptance_order，逐条创建 `user_message` item（history_sequence 从 thread_state.next_history_sequence++，source=user，meta={inputId, sourceKind, delivery_state:'pending'}）；input→materialized + history_sequence/item_id。**同一事务**。不物化部分前缀；若存在不可物化原因（如超窗）→ 不建 attempt/返回阻塞。
- **`delivery_state`（per item/input）**：pending（已物化未成功采样）→ sampled（常规成功响应覆盖，事务内批量置 sampled + input state sampled）；excluded（DeliveryUnknown abandon 的该 attempt 新物化输入、或显式 ExcludeInput）；cancelled。excluded items 从 `visibleHistory` 投影中过滤（`resolveVisibleHistory` 统一过滤），但保留 transcript/审计；不再发模型、不进摘要。
- `CompleteAttempt` 成功：事务内记录 response items；**将该 attempt 覆盖到的所有 `delivery_state='pending'` user items 置 sampled**（并更新 inputs）；`thread_state.sampled_through_sequence = max(current, 最大 sampled input history_sequence)`（单调）；attempt→finished、usage 入账。失败/取消/unknown/压缩不改变 pending/sampled（压缩不推进）。
- `ResolveDeliveryUnknown(attemptId, action)`：
  - `retry_consent`：attempt→abandoned(resolution=retry_consented)；不生成新 item、不修改 input；orchestrator 可开新 attempt（新 request_id）覆盖当前有效历史（同 pending items 再次发送需用户明确 consent；记录）。
  - `abandon`：attempt→abandoned；该 attempt 中**首次物化且仍 pending** 的 inputs/items 置 delivery_excluded + state excluded（不再投影；支付审计）；若 input 已在更早 attempt sampled，则无需排除（保持 sampled）。
  - 旧响应迟到只审计，不改变历史/水位；迟到不管 attempt 已终态。
- **`sampled_through_sequence` 单调/恢复**：checkpoint 安装不降低（max）；恢复取 max(thread_state, checkpoint.carried, 有效 item delivery_state='sampled' 最大 seq)；pending 判定使用 per-item delivery_state，不依赖单标量跨洞（关闭 P1-9）。`covered_through_sequence` 是压缩覆盖范围元数据，与 sampled 不同名不同义。

### 4.2 Run 与 PrepareSampling 决策树（简版但完整）
- `BeginRun(runId)`：要求 conversation status active、active_run_id null、无未裁决 turn unknown（prepared/armed/unknown/cancelled_unknown）、无 tool unknown/open batch、无 running compaction attempt；有可做工作（pending accepted 输入、或 `visibleHistory` 尾项是 user_message/function_call_output）；设置 active_run_id/run_generation+1（CAS）。
- `PrepareSampling(options)`（安全边界；若存在 active armed/prepared/unknown/open batch/running compaction → 返回对应 blocking 结果，不写状态）：
  1. 取 `E=visibleHistory(thread)`；计算 `windowEstimate`（当前模型/profile/tool schemas + 当前投影 + pending accepted 输入估算；估算方法见 §8）。 
  2. 若存在 manual request flag、或 `windowEstimate > autoCompactThreshold`（`min(configLimit, contextWindow*autoCompactRatio)`，默认 autoCompactRatio=0.9，另留 output/safety 硬门）或 force_compact：
     - 若当前处于 `post-install grace`（刚安装 checkpoint 且 `estimate <= hardWindow`）：允许常规发送一次，不立即再压（记录 grace attempt id）；发送成功后用真实 usage 校准；失败 context overflow 才置 force_compact。
     - 否则执行一次压缩：安全边界 + 摘要模型输入预算（`summaryInputEstimate + summaryMaxOutput <= summaryWindow`；超则缩分段/缩小覆盖范围或分段摘要）；安装见 §3.2。每次 Prepare 最多触发一次压缩安装；若安装后 `windowEstimate > hardWindow` 或连续压缩次数 ≥ `maxCompactionsPerTurn`（默认2）仍超阈值且不可再缩 → 返回 `BLOCKED_CONTEXT_CAPACITY`（含不可裁内容/建议，后续需用户调整/新会话），不循环；若 summary 模型失败 → attempt failed、旧 checkpoint 不变、返回错误/可重试（不自动无限重试；`compaction_fail_count`? 用 per-turn attempt 上限防成本，具体见下）。
     - 压缩 attempt 自身：prepared→armed→armed; 失败 pre_send/response/unknown 按 outbound 状态；armed unknown 不阻塞普通采样（仅记录/审计，kind=compaction）；同一时刻至多一个 running compaction attempt（禁止并发压缩）。
  3. 不压缩（或压缩安装后重新评估可发送）：若 active_run 存在且（E 尾为 user_message/function_call_output 或有 pending accepted 输入）：把全部 pending accepted 输入物化为 user_message items（同 §4.1，事务内）；创建 turn attempt `prepared`（记录 base_generation/base_head_sequence、覆盖的 visibleHistory item ids/pending input ids、materialized_input_ids、model/profile/window estimate、request_digest）；同一事务更新 thread_state.head/next_seq；返回 RequestPlan（由 committed 行重建）。
     - 若 active_run 存在但无可做工作（尾 assistant final 且无 pending）→ NO_WORK（orchestrator 结束 run）。
     - 若 active_run null 且 compact_requested null → NO_WORK。
  4. 预算硬门：`windowEstimate + maxOutput + safety <= contextWindow`；不满足 → BLOCKED_CONTEXT_CAPACITY（若压缩后仍不满足）/先压缩（若尚未尝试）。
- `ArmAttempt`：prepared→armed 的 CAS（thread active/generation/current_checkpoint/head_sequence 与 prepared 时一致、active_run 匹配）；写 arm_meta（emission hashes、实际估算/字节、promptVersion/摘要信息）；commit 后 effects SendRequest 仅首次。预算硬门用实际估算再验，超则拒绝 arm（保持 prepared → FailAttempt(pre_send)）。
- `CompleteAttempt`/`FailAttempt`：prepared 的 pre_send 允许→failed_pre_send（不发）；armed→response/unknown/complete；重复/迟到/旧 epoch 只审计；effects 只在首次 committed transition；CommitUnknown 处理见 §9。
- `CancelRun`：处理 prepared turn attempt（→cancelled_pre_send）、armed（→cancelled_unknown）、running compaction attempt（→cancelled_pre_send/cancelled_unknown kind=compaction, 不阻塞普通采样）、open tool calls（见 §5）；清 active_run；不删除已接受/已物化输入（prepared 未发的输入保持 pending）；不改变 sampled/历史。
- 无自动重发：armed 后未知/取消未知必须 `ResolveDeliveryUnknown`；abandon 排除该 attempt 首次物化仍在 pending 的输入（§4.1）；重试用新 attempt/新 requestId（retry_consent 明示可能重复）。

---

## 5. 工具批次/输出/unknown（关闭 P1-8，最小精确规则）

- assistant 响应事务：写 assistant item（含全部 function_call items 或一个含 toolCalls 的 assistant envelope；按 Codex item 形态：assistant 输出项含 function_call items 顺序）+ 若含 calls：创建 `tool_batches(open, call_count=N)` + N 个 `tool_calls(pending, ordinal=0..N-1, call_id, name, args_payload_id, intent)`；intent 缺省 `unknown_side_effect`，仅显式只读白名单 `read_only`，白名单版本化/工具升级重分类；`UNIQUE(call_id)` host 生成时用 `batchId + ':' + ordinal` 或 provider 原 ID（校验全局唯一，冲突拒绝）。
- `BeginToolExecution(batchId, callIds)`：pending→executing（cas），commit 后 orchestrator 才启动工具；每调用只执行一次；重复/已执行拒绝。
- `RecordToolResult(batchId, callId, {resultPayload/fullPayload, resultHash, isError, meta})`：幂等最先（call 已 completed/aborted 且 hash 同→replayed effects=[]；不同→审计冲突）；batch open & call executing → state=completed + result_payload_id/full_result_payload_id/result_hash/result_status（'completed'|'error'）; 若所有 calls 均 terminal(completed|aborted) → **封口**同事务：按 ordinal 顺序追加 `function_call_output` items 到 thread（新 history_sequence，每个 item meta={batchId,callId,ordinal,status,resultStatus,resolvedBy}），payload 引用结果 payload；标记 batch sealed；effects SamplingAvailable（若 active run）。
- `ResolveToolOutcome(batchId, callId, {outcome:'success'|'failure'|'abandoned', note, evidence?})`：pre call.state='unknown'；success/failure → state completed，result payload 文本由宿主/用户确认注记（`user_resolved: success|failure` + note，authority user）并 finish；abandoned → state aborted，结果文本 `aborted:user_abandoned`（确定性 id）；resolved_by='user'；若全 terminal 自动封口。幂等键 (batchId,callId,outcome,resultHash)；冲突审计。
- **确定性 aborted 结果**：对某 call 未执行/取消/恢复需合成结果时：
  - 结果文本由固定原因码映射：`aborted:not_started`, `aborted:user_cancelled`, `aborted:readonly_interrupted`, `aborted:user_abandoned`, `aborted:recovered`；payload_id/item_id = 由 `sha256("v6-aborted:"+batchId+":"+callId+":"+reasonCode+":"+schemaVersion)` 派生的稳定 ID（不随机/不时间）；同一 call 在任何路径（seal/recovery）生成同一 id，写入前检查已存在（禁止重复 output）。投影补齐缺失 output（legacy）用另行确定性合成 `"aborted"`（不写 transcript）。
  - seal 只在同一事务内按 ordinal 追加；无 open batch 无 unknown 才可采样。
- 取消/崩溃映射：
  - CancelRun / RecoverStore：tool_calls pending→aborted(reason=not_started/user_cancelled)；executing 且 intent='read_only'→aborted(readonly_interrupted)；executing 其他→unknown（用户需 ResolveToolOutcome；文案明示“可能未执行/可能已产生副作用”）；completed 保持；unknown 保留；若全部 terminal（无 pending/executing/unknown）→封口；有 unknown → batch open，阻塞常规采样。
- **CanSample（单一合取谓词，所有 Prepare/BeginRun/压缩安全检查引用）**：
  `conversation.status=='active' AND active_thread 有效 AND 无 kind='turn' 且 state in (prepared,armed,unknown,cancelled_unknown) 的 outbound_attempt AND 无 state='running' 的 compaction attempt AND 无 open tool_batch/batch with nonterminal calls（pending/executing/unknown） AND 无 unresolved tool_calls unknown AND active_run 归属匹配（对采样）`。
  - `delivery unknown (turn)`、`cancelled_unknown (turn)`、`tool unknown` 必须全部被 Resolve 后才可采样；Resolve 一个不清其他；compaction unknown 不阻塞普通采样。
- **payload external**：写入顺序：先写外置文件（唯一内容地址路径，写后 fsync 若可用）→ DB 事务写 payload 行 + payload_refs + item/tool_calls 引用；若崩溃在任何点：提交前孤儿文件 → 启动/GC 扫描 external 目录中未被 payloads/file_state 引用的文件并记录 pending_delete（仅清理确定未被引用的孤儿；不删已引用）；提交后文件缺失 → 只读 PROJECTION_UNAVAILABLE。`payload_refs` 维护：每次 insert/update 引用 payload 同事务插入 ref 行；owner 删除/替换时同事务删 refs；GC 只删无 ref 的 payload；`file_state` 承担 external 文件生命周期（referenced→pending_delete→deleted，unlink 提交后执行，失败重试）。

---

## 6. Memory Facts（Guncat 自创，不是 Codex RetainedContext）

- 目标：保留跨压缩的“用户目标/硬约束/已验证事实/决策/失败尝试/下一步/产物”；宿主所有，不依赖模型重写 JSON。
- 存储：`retained_facts` 追加式行 + `memory_snapshot_json`（checkpoint 内的 fact id/evict/incomplete 摘要）。`pinned_constraint` 永不驱逐；`verified_fact/verified_answer/artifact_hint` 由宿主从结构化事件/工具回执/用户 Q&A 准入；`working_note` 由模型显式工具 `save_note({family:'decision|finding|failed_attempt|open_question|next_step|blocker', text, refs:[{itemId,quote}], supersedes_fact_id?})` 提交：host 校验 item 存在、quote 精确子串（≤480 UTF-16 code units）、长度上限，存为 authority=model_note；模型不能改/删 host/user facts，只能 supersede 自己的 note；`verified_fact` 由 host 事件驱动，旧验证被新事实 supersede（新行）。
- **准入/优先级**：`pinned_constraint`（explicit pin 命令/用户确认）> `verified_fact` > `verified_answer` > `user_directive`/`working_note` > `artifact_hint`/`assistant_commitment`；按 acceptance_order 记录。
- **预算**（全部以渲染后估算 token 计）：
  - `pinned constraint` 不可裁；若其渲染 + system/tool + pending 已超过 `hardWindow` 或专用 `hardConstraintBudget = min(0.35*effectiveWindow, 32000)` → 安装/采样返回 `BLOCKED_MEMORY_CAPACITY`（列出不可裁项，要求用户删除/缩短/新会话）；**绝不静默驱逐/截断**。
  - 其余 memory facts 聚合 `memoryBudget = min(0.15*effectiveWindow, 12000)` tokens（不是 6×64KiB 独立无上界）；超预算按优先级+最旧接受顺序驱逐（pinned 永不驱逐），每个被驱逐 fact id 进入 checkpoint `evicted_fact_ids` + family `incomplete=true`。
  - `working_note` 单条 ≤2KiB（超过拒绝工具调用并返回错误）；`verified_fact` 单条 ≤4KiB；`pinned_constraint` 不限单条但受 hard 总预算；`user_directive` 单条≤16KiB（超限要求用户 pin/分段或正文保存在 transcript、facts 中只存 excerpt+完整 item ref）。
  - 渲染 M_new 文本固定格式（family 标题 + 每条 `[factId][authority|status] text refs`），完整 quote 保留在 refs JSON，渲染 quote 前60 code unit；token 计入 §3.2 聚合投影预算。
- **旧 Memory Context 更新**：每次 checkpoint 安装创建新的 M_new；旧 M/旧 summary 作为 install_artifact 不出现在新向量；旧 facts 仍按 `retained_facts` 活跃行（或已被 superseded）在新 snapshot 中重新选择；不在新向量内重复。
- **working_notes 可靠性边界（诚实）**：`save_note` 是模型主动调用；系统 prompt/工具说明强制要求关键决策/失败/下一步写入，但 v6 不宣称模型必然调用；验证阶段必须包含“模型桩不写 note”的 240+ 步 oracle；若该 oracle 失败，需要补充 orchestrator 在每个 turn 边界自动抽取/写入机制（或接入现有 plan/tool 状态），否则不能声称“决策/失败/下一步不丢”。此项未关闭前不得宣称满足语义完整。

---

## 7. 跨模型/协议/工具集切换（关闭 P1-10）

- **动态部分不固化进 transcript/checkpoint**：base instructions/system prompt、tool schemas、协议适配器包装、extraBody、model/provider/endpoint 参数属于请求配置，不属于历史 items；每次 Prepare 由当前配置 + `visibleHistory` 生成 `ProtocolDraft→FinalEmission`，指纹/usage 按本次配置记录。
- **历史中协议绑定**：assistant/reasoning items 的 `meta_json.protocol` 记录生成时 provider/model/protocol/reasoningBinding（granularity wire/semantic/provider_defined + hash）。投影到新模型/协议/endpoint 时：默认丢弃不可移植的 encrypted/signature/extra 字段并把该 assistant reasoning 标 `unbound`；只有能力矩阵明确且实测支持才保留；tool call IDs 在协议间映射采用稳定确定性映射（provider 原 ID 优先；缺失宿主生成稳定 UUIDv5/确定性哈希），tool_result 配对按 item 身份；跨协议不兼容项从投影去除但不改 transcript（保留审计），并在 attempt 记录 `unbound/droppedBindingIds`。
- **checkpoint 复用**：checkpoint 的 summary/memory/recent-user/pending 文本是模型无关的，可直接用于新模型/协议；不需要因切换而作废 manifest（v6 无 WorkingState 绑定）；但：
  - 切换后第一次 Prepare 用新 profile 重新计算 `windowEstimate` 与阈值；若 estimate 超硬窗且不可压缩 → 触发新压缩（新摘要模型/新窗口）或 `BLOCKED_CONTEXT_CAPACITY`；旧 checkpoint 不修改，新压缩产生新 checkpoint。
  - 若切换时存在 open batch/armed attempt/unknown → 不允许切换采样（CanSample/准备阻塞）；可完成/取消/Resolve 后再切换。工具集变更不使已记录 tool_calls/history 失效；但未完成的 old tool_calls（若有）按工具名无法恢复执行——在崩溃恢复时未知非只读→unknown（不自动重跑；工具列表变更需用户确认重跑）。
  - 缓存前缀：切换后 prefix cache 失效；attempt 记录 `projectionFingerprint`（当前 profile+config+visible prefix hash）；不得沿用旧 cache 节省声明。
- **token/usage 分层**：见 §8。

---

## 8. Token / Usage / 成本 / 审计读模型（关闭 P1-6/P1-7/P1-13）

- 三个量分开存储，不互相覆盖：
  1. `providerUsage`（`usage_records`/attempt）：provider 返回的真实 prompt/completion/cached/reasoning tokens 与 cost；缺失写 null + usage_source='unknown'，不写 0。
  2. `windowEstimate`（attempt/checkpoint）：本地估算器 `est_v1`（CJK 1 token/码点，ASCII 0.25，其他0.5；外部 sizeBytes 上界 `ceil(size/2)+8`）对**本次实际投影**（base instructions + tool schemas + 协议包装估算 + visible items 的 live 截断投影 + memory context）的估算；记录 estimatorVersion、各 section breakdown、是否用了截断投影；估算不是真实 usage。
  3. `token_info`/阈值：auto-compact 决策使用 `windowEstimate`（发送前）与最近一次 `providerUsage`（若样本）校准的保守系数；提供 `calibration`（按 provider×model×protocol×requestKind 分桶，样本≥8；仅低估上调*1.03，高估不下调），无样本退回保守估算 + safetyTokens 默认 `max(1024, floor(0.10*contextWindow))`。绝不把估算写进 provider usage 字段；`recompute` 只更新 windowEstimate，不改 usage。
- **阈值与收敛**：
  - `hardWindow = contextWindow - maxOutputTokens - safetyTokens`；`autoCompactThreshold = min(config_auto_compact_limit ?? floor(contextWindow*autoCompactRatio), hardWindow)`（默认 ratio=0.90；小窗口下不低于最大输出+安全余量；参数按模型配置记录）。
  - `PrepareSampling` 决策树见 §4.2：触发压缩 → 安装后重算 windowEstimate；若 `≤ hardWindow` 但 `> threshold` 允许 **post-install grace 一次常规发送**（记录 grace attempt；成功响应后用 providerUsage 校准并更新阈值状态；失败 context overflow 才置 force_compact）；若 `> hardWindow` 或 grace 后仍连续超阈值且已无新 raw 内容可压/不可裁项超窗 → `BLOCKED_CONTEXT_CAPACITY`（明确不可裁项/建议），不循环。
  - 每次 run `maxCompactionsPerTurn = 2`（配置）；超过仍未收敛 → `BLOCKED_CONTEXT_CAPACITY`（不自动继续烧摘要调用）。压缩摘要请求失败按 outbound 状态记录；不无限自动重试（每 manual/force 的显式重试由 orchestration/用户控制；失败/unknown 均有审计）。
  - `force_compact`（provider 返回 context overflow）：只可在 CanSample 安全点执行压缩；若压缩不可解决（tool schema/不可裁 pinned/system/pending 超窗）→ 明确错误 `CONTEXT_CAPACITY_IRREDUCIBLE`，不循环重试；可提示用户减少工具/新会话；force flag 在成功安装或显式取消时清。
- **审计读模型**：每次压缩 checkpoint 存储/可查询：`attempt_id/checkpoint_id/thread_id`、`before/after_estimated_tokens`、`model/provider/protocol`、`provider_usage(usage_json, source)`、`cost_micros/price_version`（价格表 `price_book(price_version PK, currency, input_per_million, cached_input_per_million, output_per_million, updated_at)`；无价格表时 cost=null，不伪造）、`duration_ms`、`covered_from/to`、`replacement_item_ids`、`retained item ids`、`dropped/evicted ids & reasons`（可查询 compression_audit 明细：`events` type='compaction_installed' 含 `retained_item_ids, dropped_item_ids, evicted_fact_ids, incomplete_families`；payloads/events ≤16KiB，超限引用 payload）、`incomplete` 标志、`parent_checkpoint_id`、`base_generation/base_head/installed_through`、`attempt state/error`。另每次 `usage_records` 一行（含失败/unknown/摘要/重试）；每次 recovery `recovery_runs`（pre/post digest、actions、actor_epoch、finished_at）。
  - “恢复一致性”定义：recovery_runs.pre_digest/post_digest（stateDigest v1 规范字段）对比 + 重启后 `visibleHistory`/active checkpoint/sampled/delivery_excluded 与恢复前 committed view 相同（除恢复保守裁决的 attempts/tools）；可查询 `recovery_audit`。
  - 事件类型清单（至少）：input_accepted/materialized/cancelled/excluded、run_started/cancelled、attempt_prepared/armed/finished/failed/unknown/resolved、tool_batch_opened/calls_started/result_recorded/batch_sealed/tool_resolved、compaction_started/installed/failed/rejected、checkpoint_installed、fork_applied、recovery_sweep、gc_run、writer_epoch_claimed、commit_unknown_resolved。所有 events 同事务有 txn_ledger 行。

---

## 9. 事务、CommitUnknown、恢复、epoch（关闭 P1-11、细化 v6 精简）

- 单写者 actor（每会话 RDB）：命令信封 `{txnId, actorEpoch, type, payload}`；actor 先校验 actorEpoch == meta.writer_epoch 且命令 payload 的持久 ID 由 txnId 确定性派生（同重试同 ID）。事务内先 `querySql` 查 txn_ledger（读完立即 close）：命中同 payload_hash → rollback + 返回 `replayed:true, effects:[]`（小信封 + 从 committed 行重建等效结果）；不同 hash → rollback + 独立审计 txn + TXN_CONFLICT。业务幂等（clientMessageId、responseHash、tool resultHash、Resolve）最先检查，同键同内容返回 replayed effects=[] 不写 ledger/state_version，不同→冲突审计。
- **CommitUnknown 协议（唯一）**：
  1. commit 抛错/连接异常 → 冻结 actor、不派发 effects、置 uncertain。
  2. 关闭/重开 store（不先做业务查询/recovery）；读 `txn_ledger WHERE txn_id`：
     - 存在同 hash → 该事务已提交；
     - 不存在 → 未提交；
     - 读取失败/DB 损坏 → 只读错误，停止。
  3. **再执行 RecoverStore**（恢复本身幂等；若 RecoverStore 提交结果未知，重开查其内部 txnId/再执行一次，直到确定或只读；recovery 只对非终态做保守裁决，第二次动作集空）。
  4. 对已提交事务：比较 `postDigest`（提交时按受影响行集合算 canonical digest）与恢复后当前同定义 digest；相同 → 返回原业务结果（小信封/从 committed 行重建），effects=[]；不同（恢复改写了 attempt/tools/active_run/batch 等）→ 返回 `{committed:true,recovered:true,invalidated:true,outcome:'RECOVERED_INVALIDATED'|'RECOVERED_REQUIRES_NEW_RUN', effects:[]}`；不重放 effects、不重建陈旧 RequestPlan/计划。
     - 对未提交事务：返回失败（未生效），effects=[]；调用方以相同 txnId 重试或按恢复后视图决定。
  5. 不重放任何 ledger effects（INV-C6）；effects 只首次 committed transition 派发，effectId=txnId:idx；orchestrator 对 SendRequest/StartToolCalls 再按 attempt/execution 做进程内 at-most-once 守卫。
- **ledger result 大小**：result_json 仅小信封（code、ids、counts、resultDigest≤4KiB）；大结果（RequestPlan/Replacement 等）不缓存在 ledger，重放/恢复时由 committed 行按同一确定性函数重建；若重建不可能/状态已变更 → 返回 ids/摘要，调用方不得假设原字节相同；契约明确写入文档与测试。
- **epoch/lease/fencing**：`meta.writer_epoch` 在每次 store 打开/恢复/句柄重开时递增（init=0；claim 事务写新 epoch）；`txn_ledger.actor_epoch` 记录；`outbound_attempts`/`tool_calls` 加 `created_epoch`（可选）与 attempt id/state 校验；所有命令/回调信封带 actorEpoch 校验；旧进程/旧 epoch 命令返回 STALE_EPOCH（不写业务行）。多 Ability/进程通过“单实例 StoreRegistry + 单 writer actor + 禁止其他 writer 打开 active store（启动/lease CAS）”；后台冻结前请求短时任务；冻结后重启走 RecoverStore。`thread_state.generation/active run/head` 等 CAS 校验写事务 changes==1，否则 rollback。
- **命令集（最小，全由 actor 序列化）**：AcceptInput、CancelInput、BeginRun、PrepareSampling、ArmAttempt、CompleteAttempt、FailAttempt、CancelRun、ResolveDeliveryUnknown、BeginToolExecution、RecordToolResult、ResolveToolOutcome、RequestCompaction、RecordCompactionResult（摘要 attempt 成功/失败/取消/过期；与安装事务合一）、ForkThread（rollback/edit/regenerate/branch 统一）、SaveNote/PinConstraint（Memory Facts 准入/用户 pin）、ExcludeInput、RunGc/MarkFileDeleted（可选维护）、RecoverStore（内部）、InitStore/ClaimEpoch（内部）。无 v5 的 20+ 状态矩阵。
- **RecoverStore 动作**（单事务幂等）：turn/compaction prepared→failed_pre_send/cancelled_pre_send；armed→unknown（compaction unknown 不阻塞）；tool pending→aborted(not_started)，executing read_only→aborted(readonly_interrupted)，其他→unknown；全 terminal open batch 封口（ordinal）；active_run 清空；不安装 checkpoint、不推进 sampled、不改 accepted 输入；写 recovery_runs（actions_json≤16KiB、pre/post digest、actor_epoch）与 events；无动作不写新行。
- **恢复 latest-only**：见 §3.2/§2；损坏/缺字段→raw 回放（排除 install_artifact 项、沿 lineage），不回退旧 checkpoint；`visibleHistory`/sampled/excluded 与恢复前保存 committed 状态一致（除 recovery 裁决）；token windowEstimate 重算。
- **stateDigest v1** 定义（recovery/ledger postDigest 用）：canonicalJson 的 `{conversation_state, threads?, thread_state, items 元数据摘要（id,seq,owner,kind,delivery_state,install_artifact,注意不含正文）, checkpoints 元数据/当前id, inputs, outbound_attempts{id,state,response_hash}, tool_batches, tool_calls{state,result_hash,result_status}, retained_facts{id,status}, payload 计数}` 的 sha256；版本号写入 digest 字符串/表；测试固定向量（后续阶段）。

---

## 10. 存储预算、RDB 平台边界、GC/擦除（关闭 P1-12）

- **每会话 RDB 预算**：`storageBudgetBytes`（可配置；默认按设备可用空间/产品设定，需与用户/真机确认）：计 DB+WAL+SHM+external payloads+备份+temp；`softLimit=0.8*budget`, `hardLimit=budget`。启动/GC/每次大写入后（异步/actor外测量）记录 `storageUsage(db_bytes, wal_bytes, ext_bytes)` 到 meta/event；超过 softLimit → `storage_pressure`（告警/限制新 external full payload：仅保留有界 excerpt + 明确截断标记，完整内容不再外置? 用户需完整证据，故改为拒绝/要求用户导出清理？设计：超过 softLimit 禁止开始新的超大 external 写入并给出明确错误；不静默删证据）；超过 hardLimit → 只读/阻塞并 UI 提示导出/删除会话。
- **WAL/读取纪律**：WAL 默认 512MB 上限（host 可调 512MB..2GB；ArkTS 无配置字段）；每事务短写、禁止事务内读外部/网络/大 OCR；所有读 `querySql` 通过短只读查询（≤500 行分页 keyset，ResultSet 立即 close），不跨 await 持有；压缩/安装事务行数与字节上限（例如插入 items ≤200、单事务 payload 文本 ≤512KB；超出拆成多事务 staging 状态并受 CAS/幂等保护）——需要实现前用真实数据确定阈值。
- **VACUUM 不可用 / secure_delete 不保证**；GC 只删无 payload_refs 的 payload（孤儿/未引用 staging）并写 gc_run；transcript items/旧 checkpoint 不自动删（用户证据根）；旧 checkpoint 可在明确 retention policy/导出后退役（后续版本，本版默认保留）。单行文本 ≤256KiB（远低于 2MB 读失败边界）；完整大内容 external 文件，不存 DB 行。
- **真实擦除**：每会话独立加密 RDB（每会话 key，HUKS/Asset 托管/自定义 CryptoParam；真机验证），`ctx_catalog.db` 墓碑 deleting→关闭 actor→销毁 key→删除 DB/WAL/SHM/备份/external 文件/派生副本→erased；启动续作；不宣称取证级安全擦除。
- **平台开工前必须真机探测**（research/29 T 清单）：WAL-reset bug 修复状态/设备 SQLite 版本、commit 返回后进程强杀/掉电数据保留、14800024/14800048/14800047/14800011、2MB/8MB 字符串边界、DDL-in-tx/PRAGMA user_version、每会话加密/key 销毁、句柄失效恢复、5000 行查询/ResultSet、性能 P50/P95/P99。未通过前不得声称 HarmonyOS 可靠。

---

## 11. 不变量（v6.1 冻结版，第一批）

- INV-P1 `visibleHistory(T)` = `current_checkpoint.replacement_item_ids`（数组顺序，过滤 excluded） + suffix（`history_sequence > installed_through_sequence` 且不在向量、按 seq 升序、过滤 excluded）；无 checkpoint 时 effectiveRawItems（沿 lineage，排除 install_artifact 在 raw fork 展开规则下）。history_sequence 不整体排序。
- INV-P2 Checkpoint 安装 CAS：thread_state.generation/current_checkpoint_id/active thread 一致、armed/归属、base_head=安装前 head；安装后 `installed_through_sequence = 新 head_sequence ≥ base_head_sequence`；changes==1。
- INV-P3 连续压缩/恢复不重复：旧 summary/旧 memory_context/旧 pending 不出现在新 replacement 两次；suffix 不重取向量内 item（包括 seq>covered 的新建 S/M/P）。
- INV-P4 只有一个权威 `sampled_through_sequence`（thread_state，单调 max）且 pending 判定按 per-item delivery_state；checkpoint 只携带不覆盖；恢复不会回退。
- INV-P5 fork：切点在 `>= checkpoint.installed_through` 继承向量+前缀 suffix（derived checkpoint）；切点更早 raw-expand 排除 install_artifact；新 thread seq 从 fork_cut+1 连续；合法边界不拆 calls/results；Memory Facts 过滤/incomplete 记录。
- INV-I1 每次 Prepare 要么物化全部 accepted pending 输入，要么不发送；一个 input 最多物化一次；pending 输入在 summary/向量之后且不因压缩丢失；excluded 不入投影。
- INV-I2 pending 输入在 summary 后：replacement 顺序固定 `[M_new] + retained_recent_user + [S_new] + pending_materialized`；accepted 未物化在安装后新 item 追加（seq > installed_through）。
- INV-A1 只有 armed 才能发送；armed 后无明确结果→unknown/cancelled_unknown，不自动重发；Resolve 后才新 attempt；resolved abandon 排除该 attempt 首次物化 pending 输入；late response 只审计。
- INV-A2 任何 replayed/幂等/审计返回 effects=[]；effects 仅首次 committed transition；CommitUnknown 先重开查账本→RecoverStore→postDigest 判定，不重放 effects。
- INV-TC1 工具 calls 写入在助手响应事务；executing 提交后才执行；结果只在全部 terminal 后按 ordinal 封口追加 output items；重复同 hash 幂等；unknown 不伪装；aborted 稳定 ID 算法；ResolveToolOutcome 状态全定义。
- INV-M1 Memory Facts：pinned_constraint 永不驱逐，超 hard budget → BLOCKED_MEMORY_CAPACITY 而非截断/静默；其余 facts 聚合 token 预算驱逐记 evicted/incomplete；verified_*/pinned 模型不可改；working_note 可追溯 refs；旧 memory context 被新 M 替换不重复；working_notes 未调用时的语义保留仍需 oracle（未关闭）。
- INV-B1 windowEstimate 与 providerUsage 分离；每次调用（turn/compaction/失败/unknown/重试）入账 usage_records；阈值/硬门用 windowEstimate，providerUsage 校准（低估上调*1.03，无样本保守 safety 10%）；压缩安装后重算 windowEstimate；不声称“精确 token”。
- INV-C1 压缩收敛：安装前检查 replacement 投影 ≤ hardWindow；安装后超硬窗/连续超阈值且不可压缩/超过 maxCompactionsPerTurn → BLOCKED_CONTEXT_CAPACITY（不循环）；force_compact 失败有明确不可修复错误。
- INV-R1 启动/重开先 epoch+RecoverStore（幂等）；latest-only checkpoint 无效→全量 raw 回放（不回退旧）；恢复不安装 checkpoint/不推进 sampled/不自动重发/不执行工具。
- INV-S1 跨模型/协议/工具切换：base/system/tool schemas 动态不入 transcript；旧协议绑定按能力丢弃/未绑定记录；同一切换后按新 profile 重算窗口/必要时新压缩；cache prefix 失效记录。
- INV-G1 transcript/旧 checkpoint/被引用 payload 是证据根不自动删；GC 只删无 payload_refs 引用对象并写 gc_run；external 写入先于 DB 引用；缺失只读；每会话加密擦除按 catalog 流程。

---

## 12. 未关闭/需用户裁决（仍阻塞开工）

1. **硬约束产品裁决**：本稿默认 pinned_constraint 需用户显式 pin/确认，pinned 永不驱逐且超预算阻塞；普通用户消息只按 recent budget 保留。若用户要求所有用户消息中的硬约束自动不丢，需要产品规则/UI（pin/自动抽取）与预算策略明确——需用户裁决。
2. **Memory Facts working_notes 可靠性**：模型不调用 `save_note` 的 240+ 步 oracle 未跑；若失败需补 orchestrator 侧自动 note/plan 机制。
3. **Guncat 特有能力映射**：`verified_fact`/`artifact_hint` 需要现有工具（file/write/exec/verification）结构化回执或宿主 hook；当前 Guncat 是否提供必须实查（repo-forensics 32 仅给部分）；无结构化回执时这些 family 为空，不能假设。
4. **Token 阈值/参数与 windowEstimate 校准**：0.9 ratio、safety 10%、summaryMaxOutput、recentUser 20k、memory budgets 等仍需真实 provider usage 数据/设备窗口配置验证；没有实测前不能声称控制成本。
5. **RDB 真机探针**：WAL-reset bug/commit 强杀掉电/2MB/512MB/2s/加密擦除/DDL-in-tx/句柄失效/性能 P95 需真机；通过前不得开工生产实现。
6. **Codex 对齐剩余**：WorldState、active context、pinned client items、provider model catalog truncation/token limit、remote opaque compaction、rollout pagination/fork/revert 完整细节仍需按 research/44 的测试线索映射；v6 第一版可以不做 remote/WorldState，必须明示不在范围并确保不破坏用户要求。
7. **v6 自身验证**：必须再做独立红队反例（针对本 design/31），覆盖 P0-1..6 反例的五元组（5/45/51 等）、连续 C1→U→C2 压缩/恢复、fork after checkpoint/inside checkpoint、abandon 排除、工具取消/unknown 组合、模型协议切换、存储/窗口压力；当前还没有通过的验证证据。
8. 当前仍**不具备开工自信**，不写代码，不创建任何代码目录；下一步继续红队/产品裁决/真机探针/用户确认。

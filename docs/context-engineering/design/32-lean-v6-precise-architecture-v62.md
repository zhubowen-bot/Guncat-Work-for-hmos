# 设计 32 — Lean v6.3 精确架构（合并 design/31 + 47/48 号反例关闭）

时间：2026-12-31 UTC（Round 14）
状态：**现行主线候选精确规范（v6.3）**。取代 `design/31`、`design/30` 作为 v6 主线；`design/22-29`（v5）保留为反例/历史资料。仍不授权写代码/开工；需红队复核、产品裁决与用户许可。
依据：`research/43/47/48` 红队审查、`research/44/45/46`、Codex HEAD `260a94b`、research/29 RDB 证据。**48 号 P0-32-1..5 与 P1-32-1..10 的修订已并入本文各节（标 [v6.3]）。**

规范效力：本文与之前所有 design 文档冲突处以本文为准；v6 未重述的细节不得自动沿用 v5 WorkingState/validator/配额体系。

---

## 0. 核心与 Codex 对齐声明

- **核心**：不可变 Transcript + 精确 ReplacementCheckpoint（显式 replacement_item_ids）+ 逐 edge 线程路径/派生 checkpoint + 宿主所有 Memory Facts（Guncat 自创，不是 Codex RetainedContext）+ 最小 outbound/tool 意图围栏 + 每会话 RDB 事务。
- Codex 对齐事实（research/44）：`RetainedContext` 是 model-invisible 审阅/授权证据；replacement 由 pinned/recent user/context + summary（末尾或 pending 前）构成；工具顺序由 FuturesOrdered；`thread/revert` 同 thread 新 rollout + 路径 CAS；live 截断、rollout 全量保留；auto-compact 阈值 `min(config limit, contextWindow*0.9)`，硬上限 95%+buffer；`recompute_token_usage` 是 4B/token 启发式非 provider 精确值。
- Guncat 增强（明确标注，非 Codex 同款）：per-session 加密 RDB/事务/epoch/txn_ledger/postDigest；最小 outbound unknown/resolve；持久 tool batch/unknown/Resolve；Memory Facts（pinned/notes/verified）；fork 安全边界只读归档；每个 thread 独立交付状态。

---

## 1. 表集与字段（最终冻结版）

1. `meta(key PK,value)`：schema_version, writer_epoch, next_input_seq, next_payload_seq, recover_attempt_seq, storage_usage_json 等**全局**键。
2. `conversation_state(id=1, active_thread_id TEXT, active_run_id TEXT, run_generation INTEGER, status TEXT('active','readonly'), storage_pressure INTEGER DEFAULT 0, compact_requested INTEGER, force_compact INTEGER, compactions_in_run INTEGER, state_version INTEGER, updated_at INTEGER)`。[v6.3] storage_pressure 为独立标志（softLimit 告警态仍 status='active' 允许小写入/压缩/采样，仅禁止新超大 external 写入）；status='readonly' 仅 hardLimit/损坏。
3. `threads(thread_id PK, parent_thread_id, fork_cut_sequence INTEGER, fork_cut_item_id TEXT, fork_reason TEXT, created_at INTEGER, closed_at INTEGER)`。
4. `thread_state(thread_id PK, base_sequence INTEGER, head_sequence INTEGER, next_history_sequence INTEGER, sampled_through_sequence INTEGER, generation INTEGER, current_checkpoint_id TEXT, status TEXT('active','archived'), grace_remaining INTEGER DEFAULT 0, created_txn, created_at, updated_at)`。
5. `items(item_id PK, owner_thread_id TEXT, history_sequence INTEGER, kind TEXT('user_message','assistant_message','reasoning','function_call','function_call_output','compaction_summary','memory_context','interrupted_turn_marker','host_context'), role TEXT, payload_ref TEXT, meta_json TEXT, source TEXT('user','assistant','tool','install','host','legacy'), install_artifact INTEGER DEFAULT 0, turn_id TEXT, created_txn, created_at, UNIQUE(owner_thread_id, history_sequence))`。
   - **items 永不可变**（无 UPDATE；仅整会话擦除可删）。meta_json 含 protocol/reasoningBinding、refs、toolCallUid/providerCallId、full_payload_id、inputId 等；**不含 delivery_state**。
6. `item_delivery(thread_id TEXT, item_id TEXT, state TEXT CHECK(state IN('pending','sampled','excluded')), updated_txn, updated_at, PRIMARY KEY(thread_id,item_id))`。
   - 只对 user_message 输入（有 inputId 的 item）建行，初始 'pending'；只按 **当前 thread** 生效；`visibleHistory` 过滤 state='excluded'。items 本体不动。
7. `inputs(input_id PK, client_message_id TEXT UNIQUE, kind TEXT('user','system_context'), payload_ref TEXT, state TEXT('accepted','materialized','cancelled'), acceptance_order INTEGER UNIQUE, materialized_thread_id TEXT, materialized_item_id TEXT, history_sequence INTEGER, created_txn, created_at)`。
   - 物化后 state 不随交付改变；交付状态在 item_delivery（按 thread）。`CancelInput` 仅 accepted→cancelled；`ExcludeInput` 仅当前 active thread 的已物化 user item（item_delivery pending→excluded），审计保留。
8. `checkpoints(checkpoint_id PK, thread_id, seq INTEGER, parent_checkpoint_id, base_generation INTEGER, base_head_sequence INTEGER, installed_through_sequence INTEGER, replacement_item_ids_json TEXT, summary_item_id TEXT NULL, memory_snapshot_json TEXT, covered_from_sequence INTEGER, covered_through_sequence INTEGER, model TEXT, provider TEXT, protocol TEXT, window_id TEXT, before_estimated_tokens INTEGER, after_estimated_tokens INTEGER, summary_max_output_tokens INTEGER, carried_sampled_through_sequence INTEGER, usage_json TEXT, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, attempt_id TEXT, created_txn, created_at, UNIQUE(thread_id, seq))`。
9. `retained_facts(fact_id PK, owner_thread_id TEXT, family TEXT CHECK(family IN('pinned_constraint','verified_answer','verified_fact','working_note','artifact_hint','assistant_commitment')), note_kind TEXT, text TEXT NOT NULL, refs_json TEXT, authority TEXT CHECK(authority IN('user_quote','host','model_note')), acceptance_order INTEGER, source_item_id TEXT NOT NULL, source_event_id TEXT, copied_from_fact_id TEXT, bytes INTEGER, created_txn, created_at)`（**正文不可变**；取代/退役/排除通过 `fact_events`；**所有 fact 必须有 source_item_id（pinned 为被 pin 的 user item；save_note 的输入参数也要求 source_item_id）**）[v6.3: 删除 user_directive family，普通用户消息由 R_user 保留]。
   - `fact_events(fact_event_id PK, fact_id, owner_thread_id, event_type TEXT('superseded','retired','excluded','copied'), related_fact_id TEXT, reason TEXT, created_txn, created_at)`；**active 派生唯一规则**：无 `retired`/`excluded` 事件且不存在其他 fact 的 `superseded` 事件以 `related_fact_id=fact_id` 指向它；`copied` 事件仅作来源审计、不参与 active 派生。
10. `outbound_attempts(attempt_id PK, request_id TEXT UNIQUE, kind TEXT('turn','compaction'), thread_id TEXT, run_id TEXT, state TEXT CHECK(state IN('prepared','armed','finished','failed_pre_send','failed_response','failed_validation','rejected','delivery_unknown','abandoned','cancelled_pre_send','cancelled_unknown')), base_generation INTEGER, base_checkpoint_id TEXT, base_head_sequence INTEGER, covered_visible_item_ids_json TEXT, covered_input_ids_json TEXT, materialized_input_ids_json TEXT, request_digest TEXT, profile_hash TEXT, projection_fingerprint TEXT, profile_json TEXT, plan_json TEXT, provider TEXT, model TEXT, protocol TEXT, window_estimate_tokens INTEGER, emission_wire_hash TEXT, emission_semantic_hash TEXT, arm_meta_json TEXT, response_item_id TEXT, response_hash TEXT, response_payload_id TEXT, usage_json TEXT, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, error_class TEXT, error_code TEXT, error_message TEXT, resolution TEXT, created_txn, created_at, armed_at INTEGER, finished_at INTEGER)`。[v6.3] 状态统一用 `delivery_unknown`（无通用 'unknown'）；新增 profile_hash/projection_fingerprint/plan_json 列。
11. `tool_batches(batch_id PK, thread_id, attempt_id, run_id, assistant_item_id, state TEXT('open','sealed'), call_count INTEGER, created_txn, created_at, sealed_txn, sealed_at INTEGER)`。
12. `tool_calls(call_uid TEXT PK, batch_id TEXT, provider_call_id TEXT, ordinal INTEGER, thread_id TEXT, tool_name TEXT, args_payload_id TEXT, intent TEXT('read_only','idempotent_write','non_idempotent','unknown_side_effect'), state TEXT('pending','executing','completed','aborted','unknown'), abort_reason TEXT, result_payload_id TEXT, full_result_payload_id TEXT, result_meta_json TEXT, result_hash TEXT, result_status TEXT, resolved_by TEXT('host','user'), created_txn, created_at, started_txn, started_at INTEGER, finished_txn, finished_at INTEGER, UNIQUE(batch_id, ordinal), UNIQUE(batch_id, provider_call_id))`。
   - `call_uid = batch_id + ':' + ordinal`（宿主稳定内部键）；provider 原 ID 只存 provider_call_id（同 batch 内可重复则拒绝或以 ordinal 映射，不跨 batch 全局唯一）；协议投影用 batch 的 assistant item meta 映射到 provider_call_id。
13. `payloads(payload_id PK, kind, storage TEXT('inline','external'), text_body TEXT, blob_body BLOB, external_path TEXT, content_hash TEXT, size_bytes INTEGER, preview TEXT, file_state TEXT('referenced','pending_delete','deleted') DEFAULT 'referenced', created_txn, created_at)`。
14. `payload_refs(payload_id, owner_table, owner_key, kind, PRIMARY KEY(payload_id,owner_table,owner_key,kind))`。
15. `txn_ledger(commit_seq INTEGER PK AUTOINCREMENT, txn_id TEXT UNIQUE, command_type TEXT, payload_hash TEXT, actor_epoch INTEGER, result_json TEXT NOT NULL, created_at INTEGER)`（result_json ≤4KiB 小信封）。
16. `events(seq INTEGER PK AUTOINCREMENT, txn_id TEXT, type TEXT, payload_json TEXT NOT NULL, payload_ref TEXT, created_at INTEGER)`（payload_json ≤16KiB；超出写 payload_ref 并在 payload_json 记截断）。
17. `recovery_runs(id PK, txn_id TEXT, actor_epoch INTEGER, started_txn TEXT, actions_json TEXT, pre_digest TEXT, post_digest TEXT, created_at INTEGER, finished_at INTEGER, actions_count INTEGER)`。
18. `usage_records(attempt_id PK, thread_id, kind, provider, model, protocol, usage_prompt INTEGER, usage_completion INTEGER, usage_cached INTEGER, usage_reasoning INTEGER, cost_micros INTEGER, price_version TEXT, duration_ms INTEGER, window_estimate_tokens INTEGER, estimate_version TEXT, usage_source TEXT('provider','estimated','unknown'), created_at INTEGER)`。
19. `price_book(price_version PK, currency TEXT, input_per_million INTEGER, cached_input_per_million INTEGER, output_per_million INTEGER, reasoning_per_million INTEGER, updated_at INTEGER)`（价格单位 micros/1M tokens；无价格记录 cost=null）。
20. `fact_events` 如表 9；`item_delivery` 如表 6。

---

## 2. 线程路径、序列与 visibleHistory（关闭 P0-31-3/4/5）

### 2.1 序列
- items.item_id 全局；`(owner_thread_id, history_sequence)` 唯一；根 thread base_sequence=0、next_history_sequence=1、head_sequence=0。
- fork 新 thread T2 from T1 at fork_cut_sequence C：T2.base_sequence=C, next_history_sequence=C+1, head_sequence=C（若 fork 时在 T2 创建派生 M item 则 head/next 更新为 C+1/C+2，见 §2.4）；T2 自有 items seq 从 base+1 连续分配。父 T1 在 fork 后状态='archived'（只读，禁止任何新 item/attempt/tool 写入）；旧分支仅作只读审计（v1 不提供 ActivateThread 切回旧分支写）。
- 有效 raw 路径 `pathRawItems(T, cut)`（cut 可省略=当前 leaf head）：沿 parent 链从根到 T；对路径上每个祖先 A 与它的子节点 N（fork_cut_sequence=C_N）或叶子 cut：取 A 自有 items 中 `history_sequence > A.base_sequence AND history_sequence <= C_N`（叶子用 cut）；按路径分段顺序连接（段内 seq 升序）。**父 T0 的 seq>C_N 的 items 永不出现在子路径**（T0 6..10 对 T1 cut5 不包含）。

### 2.2 visibleHistory(T) 唯一公式
- 若有 current_checkpoint C（校验完整）：
  `visible = C.replacement_item_ids_json 解析出的 items（按数组顺序；过滤 item_delivery(thread_id=T, item_id).state='excluded'）`
  `+ suffix = pathRawItems(T) 中 history_sequence > C.installed_through_sequence 且 item_id 不在 replacement_item_ids、且 item_delivery(T).state != 'excluded' 的 items（按路径顺序/seq 升序）`。
- 无 checkpoint（根 thread 首次压缩前）：`visible = pathRawItems(T)` 中过滤 `install_artifact=false` 且 item_delivery(T).state != 'excluded' 的 items（按路径顺序）。latest-only 恢复若最新 checkpoint 不完整/损坏：**不回退旧 checkpoint**，改为 `pathRawItems(T)` 同样过滤 `install_artifact=false` 与非 excluded（旧 summary/M 不回放）并记录 recovery event；fork 派生 checkpoint 不完整时也按此规则。
- **投影顺序永远为数组顺序 + suffix，绝不按 history_sequence 重排 replacement 内项**。
- `sampled_through_sequence`：thread_state 单调水位；恢复取 `max(thread_state.sampled_through_sequence, checkpoint.carried_sampled_through_sequence, pathRawItems(T) 中 item_delivery(T).state='sampled' 的 user item 最大 history_sequence)`；安装 checkpoint 只携带当前值，不降低；CompleteAttempt/Resolve 同事务更新。Pending 判定一律用 `item_delivery(T,item_id).state='pending'`（不靠标量跨洞）。

### 2.3 合法 fork 边界与命令 [v6.3]
- `ForkThread({from_thread_id, boundary:{kind:'before_item'|'after_item', item_id}, reason})`：只允许当前 active thread；前置必须 **安全边界**：`active_run_id IS NULL`；无 kind='turn' 非终态 attempt（prepared/armed/delivery_unknown/cancelled_unknown）；无 tool_batches open / tool_calls pending/executing/unknown；无 kind='compaction' state IN('prepared','armed')；否则返回 `BLOCKED_FORK_IN_FLIGHT`（用户先 CancelRun/Resolve）。
- 边界校验（item 必须在当前 visibleHistory 中且 `install_artifact=false`）：
  - `before_item` 仅允许目标为 **user_message**（编辑该用户消息：前缀不含目标 U）；
  - `after_item` 仅允许目标为：**user_message**（重生成/继续：前缀含目标 U，随后生成新 assistant）、**assistant_message 且无 toolCalls（final）**、**完整工具批最后一个 function_call_output**（前缀含完整批次）；禁止 after assistant 含 calls、禁止 after 中间 tool output、禁止切在 calls 与 outputs 之间。
  - 目标 item 在 E 中的前缀 `prefix = E 中 before 目标之前 / after 目标本身及之前`。
- 事务：设置 T1 archived/closed_at；插入 T2 threads/thread_state（§2.4 明确 base/head/next/sampled/generation）；复制 prefix 中 user items 的 item_delivery 到 T2（pending/sampled/excluded 按 T1，T2 独立后续更新）；复制/重建 Memory Facts（§2.5）；创建 T2 派生 checkpoint（§2.4）；切换 conversation_state.active_thread_id=T2, active_run_id=NULL, run_generation+1, compactions_in_run=0, force_compact=0, compact_requested=0, state_version++；CAS changes==1。
- 事务失败/并发/旧 epoch 全回滚；旧 T1 不变。旧 T1 archived 只读（v1 不支持 ActivateThread 写回旧分支）。**未物化 accepted inputs 不属于任何 thread，留在输入队列，在 T2 active 后下次 Prepare 物化到 T2**。

### 2.4 Fork 前缀语义与派生 checkpoint（v6.3 唯一算法）
令 E=visibleHistory(T1)，prefix = E 中按 `boundary` 切出的模型可见前缀项（不含目标或含目标）。
- **路径判定**：若 prefix 包含 T1 当前 checkpoint 的**全部 replacement 向量项**（按 E 前部的向量顺序）→ **继承路径**；否则（目标在向量内部或前缀未覆盖完整向量）→ **raw 展开路径**。
- **继承路径**：
  - `raw_suffix_prefix` = prefix 中位于向量之后的 T1 suffix raw items（`history_sequence > T1.checkpoint.installed_through_sequence`，按 seq 升序）。
  - `fork_cut_sequence C` = 若 raw_suffix_prefix 非空取其中最大 raw seq；否则取 T1.checkpoint.installed_through_sequence。T2 `parent_thread_id = T1`，`fork_cut_item_id` = prefix 最后一个原始 item id（无则 NULL）。
  - 新建 `M_T2` memory_context item：owner T2，seq = C+1，文本=由 T2 过滤后 Memory Facts 渲染（§2.5）；**M_T2 放在 replacement 向量最前**。
  - 派生 checkpoint：`replacement_item_ids = [M_T2 id] + parent.replacement_ids.filter(item != excluded && kind != 'memory_context') + raw_suffix_prefix ids`（去掉旧 memory_context；保留旧 summary 在其原向量位置；去重）；`summary_item_id = parent.summary_item_id`（可空）；`installed_through_sequence = M_T2.seq`（=C+1）；`base_head_sequence = C`；`base_generation=0`；`parent_checkpoint_id=T1.current_checkpoint_id`；`summary_item_id` 可空。
  - T2 thread_state：`base_sequence=C`, `head_sequence=M_T2.seq`, `next_history_sequence=M_T2.seq+1`, `sampled_through_sequence=max(0, item_delivery(T2).state='sampled' 的 user item 最大 history_sequence)`，`generation=0`, `current_checkpoint_id=derived cp`, `grace_remaining=0`。派生 checkpoint 行同时写 `carried_sampled_through_sequence=T2.sampled_through_sequence`、`base_generation=0`、`covered_raw_item_ids_json=[]`（无摘要覆盖）。
- **raw 展开路径**：
  - 取 prefix 中最后一个非 install_artifact 的 raw item `lastRaw`。若 prefix 无 raw item：`C=0`, `parent_thread_id=NULL`（或根空 thread）, `raw_prefix_items=[]`；否则 `O=owner_thread_id(lastRaw)`, `s=lastRaw.history_sequence`, `C=s`（after_item 含目标）或 `C=s`（before_item 时 lastRaw 已是目标前一项，故同样取 lastRaw.seq）；`parent_thread_id=O`（**父指向 prefix 末尾 item 的所属 thread，而非固定 T1**，避免祖先过取）；`fork_cut_item_id=lastRaw.item_id`。
  - `raw_prefix_items = pathRawItems(O, C).filter(install_artifact == false && item_delivery(T1,item).state != 'excluded')`（沿 O 的祖先路径到 C，只保留非 install_artifact、非 excluded 的项）。
  - 新建 `M_T2`（owner T2, seq=C+1）；派生 checkpoint：`replacement_item_ids = [M_T2 id] + raw_prefix_items ids`；`summary_item_id = NULL`；`installed_through_sequence=M_T2.seq`；`base_head_sequence=C`；`memory_snapshot`=T2 facts。
  - T2 thread_state：`base_sequence=C`, `head_sequence=M_T2.seq`, `next_history_sequence=M_T2.seq+1`, `sampled_through_sequence=max(0, item_delivery(T2).state='sampled' 的 user item 最大 history_sequence)`，`generation=0`, `current_checkpoint_id=derived cp`, `grace_remaining=0`；派生 checkpoint 写 `carried_sampled_through_sequence=T2.sampled_through_sequence`、`base_generation=0`、`covered_raw_item_ids_json=[]`。
- **注意**：**M_T2 永远放在向量最前**（与正常压缩 `[M_new]+...` 一致），向量尾部保持 prefix 原尾项（user/assistant final/function_call_output），因此 `hasWork` 判定（尾 user_message / unansweredToolCycle）对 regenerate（after user）和工具尾 fork 都成立，不会 NO_WORK。raw 展开路径中 T2 parent=lastRaw owner，解决“目标为祖先 item 时用 T1 leaf cut 过取 T0 seq>target”的反例。
- `item_delivery` 复制：对 prefix（继承向量 + raw_suffix_prefix / raw_prefix_items）中所有 user items，复制 T1 的 item_delivery 行到 T2（pending/sampled/excluded；T1 无行则按 item 来源默认 sampled，仅对新物化 user item 有 pending）；T2 后续独立更新。

### 2.5 Fork 后的 Memory Facts 重建（关闭 P0-31-5.3-5.6）
- 事实版本化/所有权：`retained_facts.owner_thread_id`；fork 不共享行。T2 从 T1 当前 active facts 中筛选并**复制**为 T2 新 fact 行（新 fact_id，`copied_from_fact_id` 原 id；content 不变；追加 fact_events('copied', related_fact_id=原 id)）；T1 旧行保留只读。**所有 fact 必须有 source_item_id**（pinned=被 pin user item；working_note source_item_id 由 save_note 参数提供且必须是当前 visible item；verified_fact/answer/artifact_hint 的 source_item_id 必须是 tool/assistant/user item）。
- 筛选条件（全部都必须满足，否则不复制且记入 `fork_excluded_facts` 审计/不完整标志）：
  1. fact 的 `source_item_id` 必须存在且该 item 属于 T2 的可见前缀（派生 checkpoint 向量/raw_prefix_items）且不是 install_artifact；无合法 source_item 的事实不复制（记为 excluded，不完整）。
  2. 对 `working_note/verified_fact/verified_answer`：refs 中所有引用 item 必须在 prefix（或者 source_item 在 prefix 且 refs 也都在 prefix）；任何 ref 在 prefix 之外→不复制。
  3. 对 `pinned_constraint`：source item 不在 prefix → **不复制**（绝不把被丢弃未来分支的约束带入 T2）；`incomplete.user_constraints=true` 并审计 excluded。fork 会重新渲染 M_T2，使用 T2 复制后的 facts（不再使用旧 M_C）。`user_directive` family 已删除（[v6.3]），普通用户消息由 R_user 保留。
  4. verified_fact 的 source_item_id 必须属于 T1 的 prefix（不是仅 source_event 有效）；事件 append-only 不算“有效”。
- T2 当前 facts 复制后渲染 M_T2（new item）；memory_snapshot 记录 T2 fact ids + fork_excluded_facts + incomplete flags（cap 64）。
- T1 的旧 fact 行/旧 checkpoint 保留审计；T1 归档只读。

---

## 3. 压缩两阶段状态机与 replacement 构造（关闭 P0-31-1/2与 P1-31-12）

### 3.1 PrepareSampling 返回值（唯一两阶段）
`PrepareSampling({profile})` 在 actor 队列中提交一个事务，返回以下之一（均为 `{status, ...}`；大对象仅小信封+从 committed 行重建）：
1. `BLOCKED{code}`：不写业务状态。可能 code：`BLOCKED_UNRESOLVED_TURN_ATTEMPT`（kind=turn state in prepared/armed/delivery_unknown/cancelled_unknown）、`BLOCKED_OPEN_TOOL_WORK`、`BLOCKED_COMPACTION_IN_FLIGHT`（kind=compaction state in prepared/armed）、`BLOCKED_CONTEXT_CAPACITY`、`BLOCKED_MEMORY_CAPACITY`、`BLOCKED_SUMMARY_WINDOW`、`STORAGE_PRESSURE`。
2. `COMPACTION_REQUEST{attemptId, promptSpec}`：needsCompact 且允许创建：**先计算前缀压缩计划 `plan={cutIndex, prefixItemIds, retainedPrefixUserItemIds, tailItemIds, summaryWindow, summaryMaxOutputTokens, promptVersion, memorySnapshotPrecheck}`**（§3.4 算法：选最大合法前缀使摘要 prompt 输入+输出 ≤ summaryWindow；**不再要求整个 E 一次塞进摘要窗口**）；若不存在任何可压缩前缀（最小前缀+memory facts+prompt+输出仍超 summaryWindow，或无可压缩 raw 项）→ BLOCKED_SUMMARY_WINDOW（不创建 attempt）。本事务创建 outbound_attempt(kind='compaction', state='prepared', thread_id=T, base_generation=thread_state.generation, base_checkpoint_id=thread_state.current_checkpoint_id, base_head_sequence=thread_state.head_sequence, request_digest=sha256(canonicalJson(request_spec)), profile_hash, projection_fingerprint, profile_json=summaryProfile, **plan_json=plan**) + `conversation_state.compactions_in_run += 1`（仅 active_run 存在时）+ state_version++（flags 保留）；**不安装**；不物化 pending 输入。promptSpec 由 committed 行+plan 重建（前缀 items 文本、memory facts 渲染、summary profile、promptVersion）。摘要模型窗口 `summaryWindow = profile.summaryContextWindowTokens`（必填，默认=contextWindowTokens）；`summaryMaxOutputTokens = min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))`；plan 校验 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`。
3. `TURN_PLAN{attemptId, ...}`：无需压缩或获 grace：**同一事务**物化全部 accepted pending 输入（items + item_delivery pending + input materialized）、创建 outbound_attempt(kind='turn', state='prepared', thread_id=T, run_id=active_run_id, base_generation/current_checkpoint/head_sequence = 物化后, covered_visible_item_ids_json = 物化后 visible item ids 全部, covered_input_ids_json = 所有本次请求覆盖的 pending input ids（包括 previously materialized pending 和本次新物化）, materialized_input_ids_json = 本次新物化 ids, request_digest, profile_json=主模型 profile, window_estimate_tokens)；更新 thread_state head/next_seq（CAS state_version/generation 等）；返回 plan。物化与 prepared 原子。
4. `NO_WORK{}`：无工作；不写状态；若 active_run 非空，orchestrator 调用 `EndRun`。

### 3.2 决策树（唯一）
前置/阻塞（任何 Prepare 先检查）：`status active`；若存在 kind=turn state in(prepared,armed,delivery_unknown,cancelled_unknown)→BLOCKED_UNRESOLVED_TURN_ATTEMPT；若 tool batch open 或 tool_calls state in(pending,executing,unknown)→BLOCKED_OPEN_TOOL_WORK；若 kind=compaction state in(prepared,armed)→BLOCKED_COMPACTION_IN_FLIGHT；若 compaction kind delivery_unknown/cancelled_unknown 不阻塞（可新压缩；可任意时 ResolveDeliveryUnknown→abandoned）。
- 取 E=visibleHistory(active thread)；profile 精确字段：`{provider, model, protocol, endpointClass, toolRegistryHash, contextWindowTokens, maxOutputTokens, safetyTokens, autoCompactRatio, autoCompactLimit, summaryContextWindowTokens, summaryModel, summaryProvider, summaryMaxOutputTokens, systemPromptTokens, toolSchemaTokens, promptVersion, estimatorVersion}`；`safety = safetyTokens ?? max(1024, floor(0.05*contextWindowTokens))`；`hardWindow = max(1, contextWindowTokens - maxOutputTokens - safety)`；`threshold = min(autoCompactLimit ?? floor(hardWindow * (autoCompactRatio ?? 0.80)), hardWindow)`（**基于 hardWindow 比例**，默认 ratio<1 时 threshold<hardWindow 恒成立，grace 区一定存在；若用户配置 limit≥hard 则 threshold=hard 无 grace）。示例（safety=5%）：32k/maxOut4k: hard26.4k, threshold21.12k；32k/maxOut8k: hard22.4k, threshold17.92k；128k/8k: hard113.6k, threshold90.88k；1M/8k: hard942k, threshold753.6k。
- **digest 唯一公式**：`profile_hash = sha256Hex(canonicalJson(profile))`；`projection_fingerprint = sha256Hex(canonicalJson({threadId, visibleItemIds, memoryFactIds, profile_hash}))`；`request_digest = sha256Hex(canonicalJson({profile_hash, threadId, baseGeneration, baseCheckpointId, baseHeadSequence, visibleItemIds: covered_visible_item_ids_json, coveredInputIds: covered_input_ids_json, planHash: plan_json ? sha256Hex(canonicalJson(plan_json)) : null, promptVersion, estimatorVersion}))`。ArmAttempt 用当前 profile + committed 视图重算这三个值，必须分别等于 attempt.profile_hash / projection_fingerprint / request_digest（否则 STALE_PLAN）；不存在第二套公式。`plan_json` 对 turn attempt 为 NULL。
- `windowEstimate = estimateProjection(E, currentPendingAcceptedInputs, profile)`（§5 估算规则）。
- `needsCompact = compact_requested==1 OR force_compact==1 OR (active_run!=null AND windowEstimate > threshold)`；若 active_run==null 且 compact_requested==0 → NO_WORK。
- 若 needsCompact：
  - 若 `force_compact==0 && compact_requested==0 && windowEstimate <= hardWindow && windowEstimate > threshold && thread_state.grace_remaining>0`：消费 grace（`thread_state.grace_remaining=0` 同事务）→ 走 TURN_PLAN（若 active_run 存在；若 no work → EndRun）。
  - 否则若 `active_run!=null AND conversation_state.compactions_in_run >= maxCompactionsPerRun`（默认2）→ BLOCKED_CONTEXT_CAPACITY（不创建 attempt；保留 flags）。`compactions_in_run` 仅统计**有 active_run 时**创建的 compaction attempt；idle manual compaction（active_run null）不增加/不检查该计数，但仍受阻塞/摘要窗口/失败限制。
  - 否则：计算前缀压缩 plan（§3.4 算法：最大合法前缀使摘要 prompt+输出 ≤ summaryWindow；保证不把 pending/T_tail 纳入摘要；若连最小前缀也放不进 → BLOCKED_SUMMARY_WINDOW）；预检替换后 projectedTokens 是否 ≤ hardWindow（若不可裁项超 → BLOCKED_CONTEXT_CAPACITY/BLOCKED_MEMORY_CAPACITY）；通过则创建 compaction attempt prepared（含 plan_json/request_digest/profile_hash/projection_fingerprint）+ compactions_in_run++（active_run 存在时）；返回 COMPACTION_REQUEST。
- 若不 needsCompact（或 grace 放行）：
  - 若 active_run==null（且 compact_requested==0，因 compact_requested==1 已走 needsCompact 分支）：返回 NO_WORK。
  - 工作判定（显式，不依赖 E 尾项 alone）：`hasWork = pendingAcceptedInputs.length>0 OR visibleTailIsUserMessage(E) OR unansweredToolCycleExists(E)`。`unansweredToolCycleExists(E)` = 在 E 中最后一个含 tool calls 的 assistant 响应之后，**不存在任何后续 assistant_message（非 calls 的 final 或新 calls）**（无论其后是否夹有 pending/失败物化的 user_message；因此 tool batch sealed → 用户输入物化但请求 failed_response 的情况仍判定有未回答工具批）。若 !hasWork → NO_WORK（orchestrator EndRun）。
  - 若 windowEstimate > hardWindow（且未走压缩）→ BLOCKED_CONTEXT_CAPACITY。
  - 物化全部 pending accepted 输入（item + item_delivery pending + input materialized）; create turn attempt prepared（covered_visible_item_ids = E + 新物化 items 的 ids；covered_input_ids = 所有 pending input ids（含之前 pending）；materialized_input_ids = 新物化）; CAS thread_state head/next_seq + state_version；返回 TURN_PLAN。
- 手动 `/compact` 在任务运行中：`RequestCompaction(manual)` 只置 `conversation_state.compact_requested=1`（不要求 active_run null；若存在 armed/prepared turn attempt，只排队不打断）；下一次 Prepare 在安全边界触发压缩，不等待任务结束。
- 压缩成功安装后：`thread_state.grace_remaining=1`，清 `conversation_state.compact_requested=0, force_compact=0`；`compactions_in_run` 保留到 run 结束/BeginRun 重置 0。
- 压缩失败（FailAttempt/RecordCompactionResult 失败）：attempt terminal；不自动无限重试；`force_compact/manual` 保留供用户/orchestrator 决定是否重试；若 active_run 内 compactions_in_run 已耗尽且仍超窗→后续 Prepare 返回 BLOCKED_CONTEXT_CAPACITY。非自动重试（orchestrator 不自动再 Prepare 直至用户重试/Resolve；失败事件记录）。

### 3.3 ArmAttempt / CompleteAttempt / FailAttempt / RecordCompactionResult
- `ArmAttempt(attemptId, armInfo{wireHash, semanticHash, actualEstimatedPromptTokens, actualBodyBytes, requestDigest})`：
  - pre: attempt state='prepared'；thread active 且是 conversation_state.active_thread_id；attempt.base_generation==thread_state.generation；attempt.base_checkpoint_id IS current_checkpoint_id；attempt.base_head_sequence==thread_state.head_sequence；`requestDigest` 与 attempt.request_digest 及当前 (profile_hash, visible projection hash, covered ids) 一致（配置/投影变更后 Arm 拒绝）；预算硬门 `actual + maxOutput + safety <= contextWindow`（按 attempt.kind 的 profile；compaction 用 summary profile/window）。若已 armed 同 hash→replayed effects=[]；否则 `NOT_PREPARED`/`ARM_BUDGET_EXCEEDED`/`STALE_PLAN`（保持 prepared，orchestrator 调 FailAttempt(pre_send)/重 Prepare）。
  - 只有首次 committed prepared→armed 的 effects 含 SendRequest；Arm 后发送 FinalEmission（turn）或 summary prompt（compaction）字节。
- `CompleteAttempt(attemptId, response{text, reasoning(optional), toolCalls[], usage, durationMs, responseId(optional), responseHash})`：**仅 kind='turn'**（compaction 调用应得 INVALID_KIND）。
  - 幂等最先：completed 且 response_hash 相同→replayed effects=[]；不同→冲突审计。
  - 非 armed → 审计 late_response（不改历史）。
  - armed 且归属/thread/generation/current_checkpoint/head/active_run 匹配（与 Arm 时一致）：
    - 写 assistant message/reasoning/tool calls（按 schema kinds；call_uid=batch:ordinal; provider_call_id 存 meta）到 thread（新 history_sequence），若含 calls 创建 tool_batches(open)+tool_calls(pending, ordinals)；若不含 calls → 清 `conversation_state.active_run_id`（run_completed）。
    - 更新 attempt→finished + response item id/hash/payload/usage/cost/duration；usage_records 写入（provider usage 或 unknown 标记）；item_delivery：把 attempt.covered_input_ids_json 中仍为 pending 的当前 thread item 批量置 sampled；thread_state.sampled_through_sequence=max(old, max sampled input item seq)；thread_state.head_sequence/next_history_sequence 更新（CAS）；conversation_state.state_version++。
    - effects 首次：若 batch open → StartToolCalls；若 run completed → RunCompleted；否则 SamplingAvailable。
  - 任何 CommitUnknown 走 §8；迟到/旧 epoch/旧 generation 审计不写。
- `FailAttempt(attemptId, {failureClass:'pre_send'|'response'|'unknown', errorClass, errorCode(可选), errorMessage(可选), usage(可选), durationMs(可选), contextOverflow(可选)})`（turn/compaction 通用，响应前/传输层）：
  - 幂等签名 (attemptId,failureClass,errorClass,errorCode,contextOverflow) 最先；同→replayed effects=[]；终态不同→审计。
  - pre_send：prepared/armed→failed_pre_send；response/unknown 需 armed（prepared→NOT_ARMED）。failed_pre_send/failed_response 的 turn 失败清 active_run_id；`unknown`→state='delivery_unknown'（turn 阻塞采样，**不清 active_run_id**，保留 run 等 Resolve 后继续；compaction delivery_unknown 不阻塞常规采样）；响应错误 contextOverflow 置 `conversation_state.force_compact=1`；不推进 sampled、不删 items。
  - compaction 失败：不安装；attempt terminal；compactions_in_run 已计；flags 保留（见 §3.2 失败收敛）。
- `RecordCompactionResult(attemptId, {responseText, responseHash, usage, durationMs, responseId(可选)})`：**仅 kind='compaction'**，唯一安装/落库命令（替代 RecordCompactionOutput）：
  - 幂等最先：attempt state in (finished, failed_validation, rejected) 且 response_hash 相同→replayed effects=[]；不同→冲突审计。
  - pre: attempt state='armed'；thread active 且 ==active_thread_id；base_generation/current_checkpoint/head 与 attempt 匹配（否则事务内 attempt→rejected，event compaction_rejected，返回 STALE；
  - 校验 responseText 非空，估算 ≤ summary_max_output_tokens（否则 attempt→failed_validation，event，返回 INVALID；不安装）。
  - 在**同一事务**内执行 §3.4 的 replacement 构造与安装；成功则 checkpoint/hash/items/attempt finished/usage_records/thread_state CAS/grace_remaining=1/清 flags/events 全部一次提交。返回 `{status:'INSTALLED', checkpointId}`；失败容量/预算则 attempt→failed_validation(error_class='capacity'/'memory_capacity')，不安装。
  - CommitUnknown 走 §7；recovery 中 armed compaction → delivery_unknown（不安装），由用户/后续重试；prepared compaction → failed_pre_send 不安装。

### 3.4 `buildReplacement`（v6.3 前缀压缩唯一算法，含工具尾/输入保序）

输入：T active、`E=visibleHistory(T)`、当前 active Memory Facts、摘要文本 `summaryText`（来自 RecordCompactionResult，基于 Prepare 的 plan 生成）、profile、plan（cutIndex/prefix/tail 预计算）。

1. **受保护尾部**（不可进入摘要前缀）：
   - `T_tail` = `unansweredToolCycleBlock(E)`：找到 E 中最后一个含 tool calls 的 assistant 响应块（从该响应的 reasoning/assistant/function_call 项开始，到该批全部 function_call_output 项结束；中间若含其他项则取连续块），若其后**不存在任何 assistant_message** → 取该整块为 T_tail；否则为空。**判定看是否还有 assistant 响应，而不是 E 尾是否 outputs**（修复“封口后物化用户 U 且请求失败”反例）；T_tail 内必须包含 reasoning（若有）。T_tail 不可拆分，整体保留在向量原位置（通过 raw_tail 保序）。
   - `P_pending_items` = E 中所有 `item_delivery(T,item).state='pending'` 的 user_message items（按投影顺序）；全部必须保留原始 item（不进入摘要覆盖）。
   - `earliestProtectedIndex` = E 中最小的 T_tail 起始 index 或 P_pending_items 首个 index（若无则 = len(E)）。
2. **可选 cutIndex 集合**：`cutIndex ∈ [1..earliestProtectedIndex]` 且是**合法前缀边界**：
   - 不切开任何 assistant calls 与其 outputs 对（遍历 E：累计未闭合 calls，仅在其为 0 时允许 cut）；
   - 不切在 T_tail/P_pending 内（由上限保证）；
   - prefix `E[0..cutIndex)` 必须至少包含 1 个非 install_artifact 的 raw item；
   - **禁止把 T_tail 或 pending 纳入 prefix**（earliestProtectedIndex 限制）；prefix 开头可包含旧 summary/memory_context（旧 memory_context 不进入新向量、旧 summary 文本进入摘要输入）。
3. **摘要输入预算与选 cut**：
   - 摘要模型输入文本 = `renderSummaryPrompt(prefixItems E[0..cutIndex), memoryFactsSnapshot, profile, promptVersion)`；其中 prefix 包含旧 summary item 文本作为 previous summary，旧 memory_context 以当前 facts 快照替代（不作为前缀正文重复）；T_tail/P_pending 不在摘要输入（它们原样保留，不需要被摘要；如需给摘要模型工作上下文，可在 prompt 中注明“未回答工具输出与 pending 输入保持原样在上下文末尾”，不要求摘要它们）。
   - `summaryPromptEstimate = estimateTokens(promptText)`；要求 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`（summaryWindow=profile.summaryContextWindowTokens，默认 contextWindowTokens；summaryMaxOutputTokens=min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))；必须 ≤ summaryWindow 剩余）。
   - 在候选 cutIndex 中取**最大**满足预算者（压缩更多）；若没有（即使最小前缀也放不进）→ 不创建 compaction attempt，Prepare 返回 `BLOCKED_SUMMARY_WINDOW`（建议换更大摘要窗口/主模型或缩短 memory facts；不回退到固定字符硬切）。若 `earliestProtectedIndex==1` 或无可压缩 raw 项 → 无压缩收益；若当前 windowEstimate≤hardWindow 返回 TURN_PLAN（如有 grace）或 BLOCKED_CONTEXT_CAPACITY 并提示不可裁项（needsCompact 已触发说明不能靠跳过压缩继续）；否则直接 BLOCKED_CONTEXT_CAPACITY，不创建 attempt。
   - `plan_json` 记录 `{cutIndex, prefixItemIds, tailItemIds, earliestProtectedIndex, summaryWindow, summaryMaxOutputTokens, promptVersion, estimatorVersion, memoryFactIds}`，写入 outbound_attempt（Prepare）。
4. **R_user（来自 prefix 的保留用户消息）**：从 `E[0..cutIndex)` 选择 raw `user_message` items（非 install_artifact、非 pending/excluded、source_item_id 不被 active pinned_constraint 引用），按投影顺序从新→旧，预算 `recentUserBudget = min(20000, floor(0.15*hardWindow))` tokens；**用户原话永不截断**：整条估算 ≤ remaining 才保留原 item 引用并扣减；放不下的老消息跳过并记 dropped/incomplete；最新一条若整条 > recentUserBudget 但仍 ≤ hardWindow：完整保留原 item 引用并扣减（标记 recent_user_over_budget，不截断）；若最新一条单独 > hardWindow → 安装/Prepare 返回 `BLOCKED_CONTEXT_CAPACITY`。结果按原顺序升序。
5. **M_new**：当前 active Memory Facts 过滤/驱逐后确定性渲染（§4）；新 item kind=memory_context, source=install, install_artifact=true；若 pinned_tokens > hardConstraintBudget 或 pinned+system+tools+tail 超 hardWindow → 安装失败 BLOCKED_MEMORY_CAPACITY（不写 checkpoint）。**M_new 永远放在向量最前**。
6. **S_new**：新 item kind=compaction_summary, source=install, install_artifact=true，文本=`FIXED_SUMMARY_PREFIX + summaryText`（固定前缀 `[Guncat compaction summary v6]\n`），不硬截断；item id 新。
7. **raw_tail** = `E[cutIndex..len(E))` 的全部 items（原投影顺序；过滤 item_delivery excluded；包含所有 pending/T_tail 以及 cut 之后的普通 raw）。**cutIndex 必须 ≥ 最后一个旧 install_artifact item 的 index+1**（旧 summary/memory_context 必在 prefix 内，不得留在 raw_tail）；若 earliestProtectedIndex 小于该值（例如 pending/T_tail 紧邻开头向量）则没有可压缩前缀 → 不创建 attempt；按预算返回 BLOCKED_SUMMARY_WINDOW 或 BLOCKED_CONTEXT_CAPACITY。raw_tail 按原序保留，不重排 T_tail 与 pending。
   - raw_tail 中原样保留 item ids（包括 pending user items、T_tail 的 calls/outputs 与位于其后的 user items；保持时间顺序，不会把 P 排到 T_tail 前）。
   - 确定 `plan` 在 Prepare 时按上述规则计算并锁定；`RecordCompactionResult` 安装时重新校验 current visible E 与 plan 的 `prefixItemIds/tailItemIds` 一致（期间禁止 PinConstraint/SaveNote/ExcludeInput 修改——见 §4/§7 互斥），否则 STALE。
8. **replacement_item_ids 顺序（唯一）**：
   `[M_new id] + R_user ids（prefix 中被保留的用户原文，原投影顺序） + [S_new id] + raw_tail item ids（原投影顺序）`
   - 去重（item_id 第一次出现保留）；excluded 不进入；旧 summary/旧 memory_context 不进入向量。
   - 摘要模型输入包含旧 summary 文本（prefix 内）+ prefix raw items + memory facts 渲染；**不包含 raw_tail**（T_tail/P_pending 原样保留；摘要 prompt 说明它们保持在后文）；若用户希望 summary 覆盖更多，cutIndex 已取最大可容纳 prefix（合并更多旧内容）。
9. **预算/收敛（安装前）**：
   - 计算 `projectedTokens = estimateProjection(vector + 当前 accepted 未物化 pending inputs 的估算文本)`（这些输入下一次 Prepare 必物化到后缀，安装预检必须包含以保证安装后可发送；它们不进入 vector/摘要输入）；要求 `projectedTokens <= hardWindow`；若超：先收缩 R_user（丢最老，incomplete），再驱逐非 pinned memory facts（按 §4 优先级/最旧，incomplete），仍超 → 不安装（attempt→failed_validation error_class='capacity'，不改变旧 checkpoint；旧向量保留）。pinned+system+tools+raw_tail 本身超 hardWindow 时在 Prepare 计划阶段已 `BLOCKED_MEMORY_CAPACITY`/`BLOCKED_CONTEXT_CAPACITY`（不会消耗摘要模型调用）。
10. **安装事务（单次 CAS）**：
    - 预条件：attempt kind='compaction' state='armed'；thread 为 active_thread 且 status='active'；`attempt.base_generation==thread_state.generation`、`attempt.base_checkpoint_id IS thread_state.current_checkpoint_id`、`attempt.base_head_sequence==thread_state.head_sequence`；plan 与当前 E 的 prefix/tail item ids 完全一致（否则 attempt→rejected，返回 STALE；不安装）。
    - 追加 M_new/S_new items（seq=thread_state.next_history_sequence、next+1；head_sequence=oldHead+2; next_history_sequence=oldHead+3；新 item id 由 txnId 确定性派生或明确 id 生成），items.meta install_artifact=true；写 payloads/refs。
    - 插入 checkpoint 行：`replacement_item_ids_json = vector`；`installed_through_sequence = newHead`（= oldHead+2）；`base_head_sequence = oldHead_sequence`；`covered_raw_item_ids_json` = prefix raw item ids（被摘要/替换）；`dropped_item_ids` = prefix 中未被 M/R_user/raw_tail 保留的 raw items（含旧 summary/memory_context；用于审计）；`retained_item_ids` = vector 中 raw/install items（R_user+raw_tail+新 M/S）；`carried_sampled_through_sequence=thread_state.sampled_through_sequence`；usage/cost/duration 等。
    - 写 usage_records（摘要 attempt）；更新 attempt state='finished'、response fields/usage/cost/duration；events checkpoint_installed（payload 含 plan/prefix/tail/retained/dropped/facts evicted/incomplete/before-after estimate/model/provider/usage/cost）。
    - **唯一一次 thread_state CAS**：`UPDATE thread_state SET current_checkpoint_id=:cp, generation=generation+1, head_sequence=:newHead, next_history_sequence=:newNext, grace_remaining=1, updated_at=:now WHERE thread_id=:T AND generation=:baseGen AND current_checkpoint_id IS :baseCp AND head_sequence=:baseHead AND status='active'`（changes==1）。
    - `UPDATE conversation_state SET compact_requested=0, force_compact=0, state_version=state_version+1, updated_at=:now WHERE id=1 AND active_thread_id=:T AND state_version=:prev`（changes==1）。
    - `UPDATE outbound_attempts SET state='finished', ... WHERE attempt_id=:ID AND state='armed'`（changes==1）。
11. **旧 checkpoint/安装项清理**：不自动删当前+8 旧 checkpoint（§8）；旧 install_artifact items 仅当旧 checkpoint 清理且无引用时删除；新向量不含旧 M/S。


---

## 3.5 输入/取消/DeliveryUnknown/Run 命令（v6.3 补齐，关闭 P0-32-1）

- **AcceptInput({clientMessageId, kind:'user'|'system_context', payload})**：`client_message_id` 幂等最先（已存在同 contentHash→replayed effects=[] 返回原 input_id；不同→CLIENT_MESSAGE_CONFLICT 审计）；payload inline ≤256KiB 或 external 先写文件后引用；pre `conversation_state.status='active'`（storage_pressure 警告态仍可接受小输入；hardLimit/readonly 拒绝 STORAGE_PRESSURE）；insert payload + `inputs(input_id, client_message_id, kind, payload_ref, state='accepted', acceptance_order=meta.next_input_seq++, materialized_thread_id/item_id/history_sequence NULL)`；event input_accepted；不要求 active_run 存在（运行中可接受排队）。返回 `{inputId, acceptanceOrder}`。
- **CancelInput({inputId})**：pre input.state='accepted' → state='cancelled'（event input_cancelled）；已 materialized → 返回 ALREADY_MATERIALIZED（改用 ExcludeInput）；已 cancelled/sampled → 幂等/错误；不删除 payload/审计。
- **ExcludeInput({inputId})**：pre input.state='materialized'，`materialized_thread_id == conversation_state.active_thread_id`，该 item_delivery(active_thread,item_id).state == 'pending'（sampled 不可排除，excluded→replayed），且不存在 kind='turn' state IN('prepared','armed') 的 attempt 覆盖该 item，且不存在 kind='compaction' state IN('prepared','armed')；`item_delivery.state='excluded'`，event input_excluded；input.state 不变（materialized，交付状态由 item_delivery 展示）；不删 item。返回 `{excluded:true}`。
- **ResolveDeliveryUnknown({attemptId, action:'abandon'|'retry_consent', note(可选)})**：
  - 幂等最先：attempt 已 abandoned 且 resolution==action → replayed effects=[]；已 abandoned 不同 action → 独立审计 + ALREADY_RESOLVED。
  - pre：attempt.kind='turn' 且 state IN('delivery_unknown','cancelled_unknown')（或 kind='compaction' 且 state IN('delivery_unknown','cancelled_unknown')：允许 → abandoned，仅审计，不影响 inputs）。
  - `abandon`：若 kind='turn'，对 `attempt.covered_input_ids_json` 中每个 input 的 materialized item（在当前 attempt.thread_id 且 item_delivery(thread,item).state=='pending'）置 `item_delivery.state='excluded'`（event input_excluded）；已 sampled 的保持 sampled；旧 attempt 已终态后不回退；attempt→state='abandoned', resolution='abandoned', finished_at=now；event delivery_unknown_resolved；**不删 items/inputs**。
  - `retry_consent`：attempt→abandoned, resolution='retry_consented'；不修改任何 item_delivery/input（保持 pending；新 attempt 可重发同一历史，用户已显式同意可能重复）；不自动发新 attempt；orchestrator 可在 active_run 存在时 Prepare 或 BeginRun 后 Prepare；event。
  - effects：UI_AttemptResolved；安全 SamplingAvailable 可由 deriveSafeEffects 派生。
- **CancelRun({reason})**：
  - pre：`active_run_id IS NOT NULL` 或存在 kind=turn state IN('prepared','armed')（或存在 kind=compaction state IN('prepared','armed')）；否则 no-op 返回 NO_ACTIVE_RUN（不写状态）。
  - 事务：
    1. turn attempts state prepared→cancelled_pre_send；armed→cancelled_unknown（阻塞直到 ResolveDeliveryUnknown；error_class='cancelled'）。
    2. compaction attempts state prepared→cancelled_pre_send；armed→cancelled_unknown（non-blocking；error_class='cancelled'）。
    3. 所有 open tool_batches（active thread）：tool_calls pending→aborted(abort_reason='user_cancelled')；executing且intent='read_only'→aborted(abort_reason='readonly_interrupted')；executing其他→unknown；completed 保持；若全部 calls terminal（无 pending/executing/unknown）→同事务按 ordinal 封口（追加 function_call_output items，写 batch sealed）；有 unknown 保持 open（阻塞采样直到 ResolveToolOutcome）。
    4. `conversation_state SET active_run_id=NULL, compact_requested=0, force_compact=0, state_version++ WHERE id=1 AND state_version=:prev`（changes==1）；不修改 item_delivery（prepared 未发的已物化输入仍 pending，下次 run 物化/重发；已发 armed 的输入在 Resolve 时裁决）。
    5. extracts/attempts：compactions_in_run 保留到下次 BeginRun 重置；events run_cancelled + summary of unknown attempts/calls。
  - effects UI/deriveSafeEffects。
- **RequestCompaction({mode:'manual'|'retry'})**：pre `status='active'`；mode='manual'：`conversation_state.compact_requested=1`（可在 armed/prepared turn 期间排队，不打断；下次 Prepare 在安全边界执行；存在 kind=compaction prepared/armed 时返回 BLOCKED_COMPACTION_IN_FLIGHT）；mode='retry'：要求无 kind=compaction prepared/armed，重置 `compactions_in_run=0` 并设 `compact_requested=1`（不清 force_compact，由 Prepare 触发压缩后安装时清）；事件 compaction_requested。
- **BeginRun({runId})**：pre conversation.status='active'、active_run_id IS NULL、无 kind=turn state IN(prepared,armed,delivery_unknown,cancelled_unknown)、无 kind=compaction state IN(prepared,armed)、无 open tool batch/tool_calls pending/executing/unknown；有工作（pending accepted inputs 或 visibleHistory 有 user_message/unansweredToolCycle 或 compact_requested=1/force_compact=1）；设置 active_run_id=runId, run_generation+1, compactions_in_run=0；`compact_requested`/`force_compact` 保持（由安装/处理清零）；state_version++。
- **EndRun({reason})**：pre active_run_id IS NOT NULL；无 kind=turn state IN(prepared,armed)；无 open tool batch（pending/executing/unknown）；清 active_run_id=NULL；event run_ended；state_version++。（用于 Prepare NO_WORK / 用户结束；正常无 tools 的 CompleteAttempt 已自动清 active_run，不需要再调。）
- **ArmAttempt / CompleteAttempt / FailAttempt / RecordCompactionResult** 如 §3.3；FailAttempt `failureClass='unknown'` 设置 state='delivery_unknown'（所有 kind）；`'response'` 收到服务端错误→failed_response；prepared 只允许 pre_send→failed_pre_send。turn 的 FailAttempt：failed_pre_send/failed_response 清 active_run_id；turn delivery_unknown **不清 active_run_id**（保留 run 供 Resolve 后继续；CanSample 阻塞直到 Resolve）。compaction 任何失败不改变 active_run_id。RecoverStore 不清 active_run_id（见 §7）。

---

## 4. Memory Facts（Guncat 自创，关闭 P1-31-7/8 部分）

- 表 `retained_facts` + `fact_events`（§1）；正文不可变；active facts 派生规则：无 `retired`/`excluded` 事件且不存在其他 fact 的 `superseded` 事件以 `related_fact_id=fact_id` 指向它；`copied` 事件仅为来源审计、不影响 active。模型通过工具 `save_note({sourceItemId, note_kind:'decision'|'finding'|'failed_attempt'|'open_question'|'next_step'|'blocker', text, refs:[{itemId,quote}], supersedesFactId(可选)})`：host 校验 sourceItemId 是当前 active thread 的 visible 非 install_artifact item、每个 ref item 存在且 quote 精确子串（≤480 UTF-16 code units）、text≤2KiB、refs 1..3；插入 `family='working_note', note_kind, authority='model_note', source_item_id=sourceItemId` 新行；supersedes 只能指向 owner_thread 同 thread 且 authority='model_note' 的旧 fact；追加 fact_events('superseded', fact_id=old, related_fact_id=new)。模型不能修改/删除 pinned/verified_*；只能 supersede 自己的 note。**禁止并发改动**：若存在 kind='compaction' state IN('prepared','armed')，SaveNote/PinConstraint/ExcludeInput 返回 `BLOCKED_COMPACTION_IN_FLIGHT`（不做修改），避免安装期可见/facts 变化。
- Host facts：`pinned_constraint` 由 `PinConstraint({inputId, quote(可选)})` 命令创建（用户确认/显式 pin；必须指向当前 active thread 中该 input 物化的 user_message item；text=quote 若给出否则整条原文；quote 必须精确子串）；同一 owner_thread+source_item_id+text 不重复 pin（幂等）；owner_thread 的 active pinned_constraint 已达 32 条时拒绝新 pin（`BLOCKED_MEMORY_CAPACITY`，不静默驱逐），永不驱逐；存在 prepared/armed compaction 时拒绝 `BLOCKED_COMPACTION_IN_FLIGHT`。`verified_answer` 由宿主捕获 request_user_input 类工具 Q/A（source_item_id=tool result/user item）；`verified_fact` 由宿主从结构化工具回执/验证器/文件观察事件创建（必须 source_item_id 指向 tool_result item + predicate 结构化）；`artifact_hint` 由宿主结构化工具回执创建（source_item_id=tool result item，paths/hash）；`assistant_commitment` 可选（Codex 式保留的 assistant 确认消息，source_item_id=assistant item，与其他非 pinned families 共用 §4 的 8/64/memoryBudget 预算，不设独立预算）。若 Guncat 当前工具无结构化回执，则 verified_fact/artifact_hint 不自动产生（如实记录）。
- **预算与记录数上限**：pinned_constraint 总渲染 token 无 evict；若 `pinnedTokens + systemPromptTokens + toolSchemaTokens + pending/T_tail tokens > hardWindow` 或 `pinnedTokens > hardConstraintBudget = min(floor(0.35*hardWindow), 32000)` → 压缩安装/Prepare 返回 `BLOCKED_MEMORY_CAPACITY`（不静默驱逐/截断；UI 提示用户删减/取消 pin/新会话）。
  其他 Memory Facts（verified_answer/verified_fact/working_note/artifact_hint/assistant_commitment）：每 family 最多 8 条 active（pinned_constraint 单独：最多 32 条且受 token 预算），总计 active facts ≤64；每族/总超限按优先级 + 最旧 acceptance_order 驱逐（不驱逐 pinned），追加 fact_events('retired')，snapshot 记 `evicted_fact_ids`（最多 64）与 `incomplete_families`；`memory_snapshot_json` 必须 ≤16KiB（fact ids ≤64 + evicted ≤64 保证），否则按最旧 evicted 丢弃列表明细（明细写 event payload 引用）。聚合 memory token budget（除 pinned 外）= `min(floor(0.15*hardWindow), 12000)`，渲染 M_new 的 token 必须 ≤此 + pinnedTokens；超出按优先级/最旧驱逐并置 incomplete。`recentUserBudget` 独立 20k/15%（§3.4）。旧 facts/fact_events 不自动删（随 thread 归档；存储预算计入，整会话擦除时删）。
- 重复避免：R_user 跳过 source_item_id 被 active pinned_constraint fact 引用的 user item；M_new 已渲染 verbatim pinned 文本，避免同一原文两份。
- **fork**：facts 按 §2.5 复制到 T2 新行（新 fact_id + copied_from_fact_id + event）；T1 归档只读；T2 snapshot 引用 T2 fact ids；source item 不在 prefix 的事实不复制并记 fork_excluded_facts/incomplete。
- **working_notes 可靠性（未关闭）**：无模型强制调用；系统 prompt 要求模型在决策/失败/下一步时调用 save_note；v6 需 240+ 步“不写 note 的模型桩” oracle；若失败需 host 侧自动抽取/plan 机制。当前不宣称语义完整已证明。

---

## 5. Token/估算/阈值与 Run 生命周期（关闭 P1-31-1/5/6）

- **三层量分离**：
  1. `providerUsage`（usage_records）：provider 真实 prompt/completion/cached/reasoning；缺失 null+usage_source='unknown'；成本按 `price_book`（price_version；无价目 cost=null；微美元/1M tokens，round）。
  2. `windowEstimate`：`est_v1` 本地估算，输入 = base instructions 估算 + tool schemas 估算 + 协议 wrapper 估算（profile 提供/固定 overhead）+ **协议投影纯函数 `projectVisible(E, profile)` 后的 items 文本（live 截断版）** + pending accepted inputs 估算；记录 estimatorVersion、breakdown（system/tools/handoff/retained/suffix/pending/overhead）；不写 provider usage 字段；`recompute` 只写 windowEstimate。
  3. 阈值：`safetyTokens = max(1024, floor(0.05*contextWindow))`（options 可覆盖）；`hardWindow = contextWindow - maxOutputTokens - safetyTokens`；`autoCompactRatio=0.80` 默认；`threshold = min(options.autoCompactLimit ?? floor(hardWindow*autoCompactRatio), hardWindow)`（**基于 hardWindow**，默认 threshold<hardWindow，小窗口（含 maxOut 8k）也有 grace 区：32k/maxOut8k/safety1.6k → hard22.4k, threshold17.92k）；示例见 §3.2。
- **grace：** `thread_state.grace_remaining`（0/1）；安装 checkpoint 后置 1；当 `threshold < windowEstimate <= hardWindow` 且非 manual/force 且 grace_remaining>0 时允许一次 TURN_PLAN（并把 grace_remaining 置 0）；否则 needsCompact。重启后 grace_remaining 持久，语义一致（若重启前未使用，仍一次）。
- **run 生命周期 [v6.3]**：
  - `BeginRun(runId)`：pre conversation active，active_run_id IS NULL，无 kind=turn state IN(prepared,armed,delivery_unknown,cancelled_unknown)，无 kind=compaction state IN(prepared,armed)，无 open tool batch/tool_calls pending/executing/unknown；有工作（pending accepted inputs 或 `visibleHistory` 含 user_message 或 `unansweredToolCycleExists(E)`）；设置 active_run_id=runId, run_generation+1, compactions_in_run=0, state_version++。
  - `CompleteAttempt` turn 无 tool calls → 同事务清 active_run_id=NULL、event run_completed；有 calls 保持 active_run。
  - `FailAttempt` turn：failed_pre_send/failed_response 清 active_run_id；**delivery_unknown 不清 active_run_id**（等 Resolve 后可继续或 EndRun）；`CancelRun` 清 active_run_id；`EndRun` 命令清 active_run_id（用于 NO_WORK/编排收尾）；**`RecoverStore` 不清 active_run_id**（[v6.3]；它不结束仍在继续的 run，只在无工作/显式 EndRun 或失败终态时由命令清）。
  - `CanSample` 合取谓词：conversation.status='active' ∧ active thread status='active' ∧ 无 kind='turn' state in(prepared,armed,delivery_unknown,cancelled_unknown) 的 attempt ∧ 无 kind='compaction' state in(prepared,armed) 的 attempt ∧ 无 tool_batch open / tool_calls state in(pending,executing,unknown)。（compaction delivery_unknown/cancelled_unknown 不阻塞采样；archived thread 只读，不作为 CanSample 对象）。
- **跨模型/协议/工具集切换**：
  - Profile 在每次 Prepare/Arm 输入；digest 严格按 §3.2 唯一公式（profile_hash = sha256(canonicalJson(profile))；projection_fingerprint = sha256(canonicalJson({threadId, visibleItemIds, memoryFactIds, profile_hash}))；request_digest = sha256(canonicalJson({profile_hash, threadId, baseGeneration, baseCheckpointId, baseHeadSequence, visibleItemIds, coveredInputIds, planHash, promptVersion, estimatorVersion}))）；三者存 attempt 列；Arm 按当前 profile/committed 视图重算并要求等于 attempt 值，否则 `STALE_PLAN`（保持 prepared，orchestrator FailAttempt(pre_send) 重 Prepare）。
  - `projectVisible(E, profile)` 纯函数：对每个 item 的 meta.protocol 绑定检查当前 profile 生态（provider/model/protocol/endpointClass/toolRegistryHash）；不兼容的 reasoning/encrypted/signature/extra 字段从投影拷贝中剥离并记录 `unbound/droppedBindingIds`；items 本体/visibleHistory/sampled 不变；tool call 的 provider_call_id 对当前协议通过 attempt 的 mapping（call_uid→provider_call_id）生成；windowEstimate、最终投影、摘要输入（摘要输入也使用 protocol-neutral 文本投影，剥离不兼容项）统一调用同一 `projectVisible`。切换后 cache prefix 失效，记录 projectionFingerprint；不沿用旧 cache 节省。存在 prepared attempt 且 profile 变化：Arm STALE_PLAN；存在 armed attempt：禁止设置切换（UI/命令层拒绝直到 attempt 结束或 Cancel→Resolve）；已完成 checkpoint 复用文本内容，但按新 profile 重算估算/投影。
  - 切换时若存在 prepared attempt：Arm 会 STALE_PLAN；若 armed：不允许更改配置直到当前 attempt 结束/取消/unknown 处理（UI 阻止或取消重来）。压缩安装后新 checkpoint 的 summary/memory 是文本，模型无关；但协议过滤仍应用于投影/估算。
- **force_compact / overflow**：provider 返回 context overflow → FailAttempt(response, contextOverflow=true) 置 conversation_state.force_compact=1；下次 Prepare 触发压缩（无视 grace）；若压缩安装后仍无法 ≤ hardWindow（安装前已拒绝）或压缩失败且 compactions_in_run 耗尽 → BLOCKED_CONTEXT_CAPACITY（UI 明示不可裁项/建议）；不自动循环。压缩摘要请求也遵守 summaryWindow 输入检查（超 → BLOCKED_SUMMARY_WINDOW，不发送）。

---

## 6. 工具状态机（v6.2 精确，关闭 P1-31-3）

- `tool_calls` 用 `call_uid=batch_id+':'+ordinal`（PK）；provider_call_id 存列（同 batch 内唯一，不跨 batch 全局唯一）；assistant item meta 存 `[ {callUid, providerCallId, name, argsPayloadId, intent} ]`；协议投影把 call_uid 映射为 provider_call_id 供 function_call_output 关联。intent 缺省 unknown_side_effect，read_only 仅白名单；工具定义版本 hash 存入 profile。
- `BeginToolExecution(batchId, callUids)`: batch open；选中的 call state pending→executing（CAS）；提交后才启动执行（orchestrator 可分批）；重复/已终止拒绝。
- `RecordToolResult(batchId, callUid, {visiblePayload/fullPayload/hash/isError/meta})`: 幂等最先（call 已 completed/aborted 且 result_hash 相同→replayed effects=[]；不同→冲突审计；unknown 状态迟到结果：写事件+payload，不改 state，返回 LATE_RESULT，用户 Resolve 可引用）；要求 batch open & call executing；写 state=completed + result_payload_id/full_result_payload_id/result_hash/result_status('completed'|'error')；若全部 calls 均 terminal(completed/aborted) → **封口同事务**：按 ordinal 追加 function_call_output items（seq=thread_state.next_history_sequence 递增；item meta={batchId, callUid, providerCallId, ordinal, status, resultStatus, resolvedBy, full_payload_id}; payload=visible result）并写 tool_batch sealed；`effects:[SamplingAvailable]`（若 active_run 仍存在）。
- `ResolveToolOutcome(batchId, callUid, {outcome:'success'|'failure'|'abandoned', note(可选), evidence(可选)})`：幂等键(batchId,callUid,outcome,hash(resultText)) 最先；pre call state='unknown'；success/failure→state completed（result payload 文本=`user_resolved: <outcome>`+note，authority=user；result_status='unknown_resolved_success'/'unknown_resolved_failure'）；abandoned→state aborted，abort_reason='user_abandoned'，result_status='unknown_resolved_abandoned'；resolved_by='user'；all terminal → 封口（append output items ordinal）；effects SamplingAvailable。
- **aborted 稳定 ID/文本**：`abort_reason` 在让 call 进入 aborted 的事务中持久化（not_started/user_cancelled/readonly_interrupted/user_abandoned/recovered/legacy_missing）。封口时结果 payload：`result_payload_id = 'pl_' + sha256Hex('v6-aborted:'+batchId+':'+callUid+':'+abort_reason+':'+schemaVersion).slice(0,32)`；item_id = `'it_' + sha256Hex('v6-aborted-item:'+batchId+':'+callUid+':'+abort_reason+':'+schemaVersion).slice(0,32)`；text 按 reason 固定映射（`aborted:not_started` 等）；同一 batch/call/reason 在任何路径（CancelRun/RecoverStore/ResolveToolOutcome）生成完全相同 id；封口前检查 tool_calls.result_payload_id 是否已有，避免重复 item。legacy 投影补齐的 `"aborted"` 只读合成，不写 transcript，不占 item id。
- **取消/恢复映射**：CancelRun / RecoverStore：pending→aborted(not_started 或 user_cancelled 取决于命令), executing read_only→aborted(readonly_interrupted), executing 其他→unknown，completed 保持；all terminal（无 pending/executing/unknown）→封口；有 unknown → open，阻塞采样。Rollback/fork 前置禁止 in-flight 工具（§2.3），所以不再有 rollback 期间工具映射复杂性。
- **full payload 外置**：先写 external 文件（唯一内容寻址路径）后 DB 事务引用；`payloads.file_state`：referenced→pending_delete（提交后 unlink 成功）→deleted；启动/GC 扫描 external 目录中无 payload 行引用的孤儿文件（受存储预算，记录 gc/log）；已引用文件缺失 → `PROJECTION_UNAVAILABLE` 只读（不静默）。
- **call/live 截断**：`function_call_output` item payload 存 live 截断版（头尾 + 截断标记 + full payload id + 原大小），完整输出在 `meta_json.full_payload_id` 指向 external payload（永久根直到会话擦除/归档策略）。截断阈值来自 profile 的可配置 `toolOutputInlineBudgetTokens`（默认 min(8000, floor(0.10*hardWindow))，按模型目录/options 可调；不从字符硬切摘要）。摘要模型输入中也用同一 live 截断版（不发送完整巨大输出，除非工具输出本身是小）。

---

## 7. CommitUnknown / 恢复 / effects 重驱动（关闭 P1-31-4，P1-11）

- 单写者 actor、命令信封 `{txnId, actorEpoch, type, payload}`；每个事务：ledger 查重（querySql 读完立即 close）→业务幂等最先→reduce→SQL ops→insert txn_ledger（result_json 小信封 code/ids/counts/resultDigest/postDigest）→events→commit。
- **effects 契约**：effects 只在首次 committed transition 派发（effectId=txnId:idx）；重放/幂等/审计 effects=[]。**但已提交未派发的效果必须可由 committed 状态幂等派生**：`deriveSafeEffects(view)` 至少包括：
  - active_thread 变化 → `UI_ActiveThreadChanged{threadId}`；
  - active_run 结束/删除（run_completed/run_ended）→ `UI_RunStateChanged`/`SamplingAvailable`（若 run 仍 active 且有可采样工作）；
  - tool_batch open + 该 batch 的 attempt 已 `finished` 且 calls 全部 pending 且没有 `executed_txn` → 这表示 CompleteAttempt 提交成功但 StartToolCalls 未派发；安全策略：**CommitUnknown/恢复路径不自动启动工具**，由 RecoverStore 将 pending→aborted(not_started) 并封口（模型收到 aborted 输出后可决定重试）；同进程正常提交仍正常派发 StartToolCalls（一次）。
  - 已封口 batch 且 active_run 仍存在 → `SamplingAvailable`；
  - checkpoint installed → `UI_CheckpointUpdated`。
  - orchestrator 在每次 submit 返回（含 recovered/effects=[]）后必须调用 `kernel.deriveSafeEffects({postRecovery:boolean})` 并处理安全 UI/Sampling 效果：正常提交已有首次 effects 不再重复派发；CommitUnknown/RecoverStore 路径（postRecovery=true）只派生 UI_ActiveThreadChanged / UI_RunStateChanged / SamplingAvailable（当 active_run 存在且 CanSample 且 hasWork）/ UI_CheckpointUpdated，**从不派生 StartToolCalls/SendRequest**；RecoverStore 已将 pending calls→aborted 并封口，所以不会丢工具调用（模型收到 aborted 输出后可决定重新调用）。外部发送/工具执行只由首次 committed effects 或用户操作触发，不从 ledger 重放。
- **CommitUnknown 唯一顺序**：
  1. commit 异常/连接错误/句柄失效→冻结 actor、uncertain、不派发 effects。
  2. 丢弃句柄、重开 store（不先业务查询/recovery）；用 read-only query 查 `txn_ledger WHERE txn_id`：存在同 hash→committed；不存在→uncommitted；读失败→readonly。
  3. 执行 RecoverStore（见下）；若 RecoverStore 提交异常，重新查其内部 `txn_id='internal:recover:<epoch>:<seq>'`（recovery_runs 有该列），如已提交则不重复；否则以新 attempt/seq 幂等重试 RecoverStore（恢复动作保守幂等），直到提交或只读。
  4. 若原 txn committed：取 stored postDigest（小信封内）与当前 `digestView(view)` 比较；相同→返回原结果小信封/从 committed 行重建等价结果 + `effects:[]`（orchestrator 调 deriveSafeEffects）；不同→返回 `{committed:true,recovered:true,invalidated:true,outcome:'RECOVERED_INVALIDATED'|'RECOVERED_REQUIRES_NEW_RUN',effects:[]}`；不重建陈旧 RequestPlan/计划，不重放 effects。
  5. 若 uncommitted：返回 `{ok:false,code:'COMMIT_FAILED',effects:[]}`；调用方可用同一 txnId 重试（ledger 不存在）或按恢复后视图决定。
- **RecoverStore（单事务幂等，内部命令，txnId=internal:recover:<epoch>:<meta.recover_attempt_seq++>）**：
  - outbound_attempts：kind='turn' state='prepared'→failed_pre_send；state='armed'→delivery_unknown（error_class='recovered_armed'）；kind='compaction' prepared→failed_pre_send（error_class='recovered_prepared'），armed→delivery_unknown（error_class='recovered_summary_unknown'）；failed_validation/rejected 不动。**不清 conversation_state.active_run_id**（[v6.3]：turn delivery_unknown 阻塞 CanSample 直到 Resolve；prepared/failed 仍可 Prepare 重试或由 orchestrator EndRun；无关 AcceptInput 的 CommitUnknown 不会结束活跃 run）。
  - tool_calls：pending→aborted(abort_reason='not_started')；executing read_only→aborted('readonly_interrupted')；executing 其他→unknown；completed 不动；对所有 open batch，若全 calls terminal（completed/aborted）→同事务封口（追加 outputs 按 ordinal）；有 unknown 保持 open 阻塞。
  - thread_state：generation/current_checkpoint 不变；grace/compactions 保留；sampled 不降低；active_run 保持不变（见上）；有动作时写 events/recovery_runs（txn_id, actor_epoch, actions_json≤16KiB, pre/post digest, started/finished, actions_count）；无动作时不写 recovery_runs 行与 recovery_sweep event（幂等二次启动无新行）。
  - 不安装 checkpoint、不自动重发请求/执行工具、不修改 accepted/pending inputs。
- **epoch/fencing**：`meta.writer_epoch` 初始 0；每次 actor 打开/恢复/句柄重开执行 `claim` 事务递增并写 txn_ledger（actor_epoch=新值）。所有外部命令/回执必须随当前 epoch（kernel 提供 getEpoch；命令 actorEpoch≠当前→`STALE_EPOCH`，不写业务行）。`writer_epoch` 变化后旧排队命令需重取 epoch 再提交（STALE 是安全拒绝，不是错误）。单实例 lease：StoreRegistry 保证每会话 store 单 actor；启动时若检测到另一个 writer（lease row 元数据；v1 通过进程单例+单 Ability；真机多 Ability 需 lease/CAS 探测，列为真机探针项）。
- **`stateDigest`（v6.3 唯一算法，替代 design/31 §9 丢失定义）**：
  `stateDigest(view) = sha256Hex(canonicalJson({version:'v6_state_digest_1',
    conversation_state:{active_thread_id,active_run_id,run_generation,status,storage_pressure,compact_requested,force_compact,compactions_in_run,state_version},
    threads_state: 按 thread_id 排序 [{thread_id,status,base_sequence,head_sequence,next_history_sequence,sampled_through_sequence,generation,current_checkpoint_id,grace_remaining}],
    checkpoints: 按 checkpoint_id 排序 [{checkpoint_id,thread_id,seq,parent_checkpoint_id,base_generation,base_head_sequence,installed_through_sequence,replacement_item_ids_json,summary_item_id,memory_snapshot_json,carried_sampled_through_sequence}],
    inputs: 按 input_id 排序 [{input_id,state,materialized_thread_id,materialized_item_id,history_sequence}],
    item_delivery: 按(thread_id,item_id)排序 [{thread_id,item_id,state}],
    outbound_attempts: 按 attempt_id 排序 [{attempt_id,kind,state,response_hash,response_payload_id,resolution,covered_input_ids_json,plan_json}],
    tool_batches: 按 batch_id 排序 [{batch_id,state}],
    tool_calls: 按 call_uid 排序 [{call_uid,state,result_hash,result_status,abort_reason,resolved_by}],
    retained_facts: 按 fact_id 排序 [{fact_id,owner_thread_id,family,note_kind,source_item_id,copied_from_fact_id}],
    fact_events: 按 fact_event_id 排序 [{fact_event_id,fact_id,owner_thread_id,event_type,related_fact_id}],
    items_meta: 按 item_id 排序 [{item_id,owner_thread_id,history_sequence,kind,source,install_artifact}]})`
  （不含 payload 文本；items meta 列表可由 items 表元数据查询/内存视图维护；若大历史可只保留 item_id/kind/seq/thread/install_artifact；所有排序按固定键升序；`digestView(view)` 与事务内 postDigest 使用同一字段集合；recovery_runs.pre_digest/post_digest 与 ledger result_json.postDigest 均用此函数；测试固定向量后续补）。
- commit unknown/invalidated 比较：`stored.postDigest === digestView(current view)` → 返回原结果；否则 INVALIDATED；`recovery_runs.pre_digest` 在 RecoverStore 前、`post_digest` 在恢复事务后计算。
- **epoch/fencing**：`meta.writer_epoch` 初始 0；每次 actor 打开/恢复/句柄重开执行 `claim` 事务递增并写 txn_ledger（actor_epoch=新值）。所有外部命令/回执必须随当前 epoch（kernel 提供 getEpoch；命令 actorEpoch≠当前→`STALE_EPOCH`，不写业务行）。`writer_epoch` 变化后旧排队命令需重取 epoch 再提交（STALE 是安全拒绝，不是错误）。单实例 lease：StoreRegistry 保证每会话 store 单 actor；启动时若检测到另一个 writer（lease row 元数据；v1 通过进程单例+单 Ability；真机多 Ability 需 lease/CAS 探测，列为真机探针项）。

---

## 8. 存储预算、清理/擦除、真机探针（关闭 P1-31-10 部分）

- 每会话 `storageBudgetBytes`（可配置；默认 256MiB，需产品/设备确认）：计 DB+WAL+SHM+external payloads+备份+temp；`softLimit=0.80*budget`、`hardLimit=budget`。adapter 在 open/每次大写入前读取文件大小（cache 到 meta.storage_usage_json，留 5MB 安全余量）。
- **策略（写死，无问号）**：
  - 达到 softLimit：`conversation_state.storage_pressure=1`（status 仍 'active'；env/UI 告警）；允许常规采样/压缩/小写入/读取/导出/清理；只**禁止新的超大 external full payload 写入**（工具执行前检查预估；若工具结果随后仍超，保存行内 live 截断版 + 设置 `fullPayloadOmittedByStorage=true` + 明确审计/UI 告警，任务可继续但不声称完整证据）。**不禁止压缩**（压缩可减少上下文；若压缩写入后估算超 soft/hard 再按预算判断是否拒绝/只读）。
  - 达到 hardLimit：`conversation_state.status='readonly'`，拒绝所有新写事务（`STORAGE_PRESSURE` 错误），提示用户导出/删除旧会话/提高预算；不静默删证据/不自动重建。
  - 应急出口：用户显式 `CleanupOldCheckpoints`/`ExportConversation`（后续 UI）只保留当前与最近 8 个 full checkpoint：对更老 checkpoint 行删除前，先写 event `checkpoint_pruned`（保留原 checkpoint 摘要/parent id 链/audit metrics）；删除旧 checkpoint 行时把仍存活的子 checkpoint 的 `parent_checkpoint_id` 置 NULL（事件保留原链路），并仅删除**只被已删旧 checkpoint 的 replacement vector 引用**且无任何当前/保留 checkpoint、payload_refs、raw items 引用的 install_artifact items（summary/memory_context）及其 payload（payload_refs 闭包检查）；**绝不删除 raw transcript items/full payloads**（永久根直到整会话擦除/用户显式导出后归档）；写 gc_run 审计。当前 checkpoint 向量引用绝不删除。
- **240+ 步模型**：元数据/行数预算：items 小（典型 ≤1KB 元数据+文本；大文本 external），checkpoint 行（memory_snapshot ≤16KiB + ids）；典型 240 步（约每步 3 items、每次压缩 2 items、每次工具 full 50KB）≈ DB/WAL/索引 <20MB + external 12–30MB，低于默认 256MiB；极端 1MB/工具 ×240 = 240MB → 触发 softLimit 告警/策略；hardLimit 只读。此模型在验证阶段用真实配置复核。
- **RDB 平台纪律**：WAL 默认上限 512MB（host 可调；设备无配置字段）；WAL 自动 checkpoint 100 页；所有读短事务/≤500行分页/ResultSet 立即 close；单事务写入行数/字节上限（建议 items ≤200、inline payload 总量 ≤512KB；超出拆 staging 事务+CAS，v1 压缩安装常规 ≤ 数十 items+2 new items；summary 单段由 §3.2 限制）；execute 白名单（SELECT 用 querySql；VACUUM 不可用）；无外键依赖；单行文本 ≤256KiB；完整外置文件。
- **每会话加密擦除**：每会话独立加密 RDB（自定义 key，HUKS/Asset 托管，真机验证）；`ctx_catalog.db` 墓碑 deleting→关闭 actor→销毁 key→删除 DB/WAL/SHM/备份/external 文件/派生副本→erased；崩溃续作；不宣称取证级安全擦除。
- **真机探针开工前必须通过**（research/29 T 清单）：设备 SQLite 版本/WAL-reset bug 修复状态；commit 返回后强杀/掉电持久性；未提交回滚；14800024/14800048/14800047/14800011；2MB/8MB 字符串边界；DDL-in-tx/user_version；每会话自定义加密/key 销毁；句柄失效恢复；5000 行/ResultSet；性能 P50/P95/P99；后台冻结/多 Ability。未通过不得开工生产实现。

---

## 9. 压缩审计读模型（关闭 P1-31-11/13 残留）

- 表集补充：`price_book`（§1.19）；`events.payload_ref`（§1.16）；`recovery_runs.txn_id`（§1.17）；`fact_events`（§1.9）。
- 每次压缩 checkpoint 行 + `event 'checkpoint_installed'` payload（≤16KiB；超限 payload_ref）至少记录：`checkpoint_id, attempt_id, thread_id, parent_checkpoint_id, base_generation, base_head_sequence, installed_through_sequence, covered_from/to, replacement_item_ids 摘要/计数（全量 ids 可从 checkpoint/replacement 查询）, retained_item_ids(在向量内), dropped_item_ids(被压缩未保留的 raw item ids，计数+引用), evicted_fact_ids, incomplete_families, before/after_estimated_tokens, estimator_version, model/provider/protocol, usage_json（provider 真实 usage 或 null）, cost_micros, price_version, duration_ms, summary_max_output_tokens, recovery关联`。
- `usage_records` 每 attempt 一行（turn/compaction/失败/重试/unknown）；`price_book` 用于 cost；无价目 cost NULL + 说明；provider usage 缺失 usage_source='unknown' 不伪造。
- 审计查询可回答：压缩前后大小/节省（估算 before-after + 真实 usage）、保留与丢弃 item/fact、模型/provider/协议、摘要尝试耗时/usage/cost、安装的 checkpoint id/installed_through/parent、恢复前后 digest（recovery_runs）、每次调用成本。恢复一致性定义：recovery_runs pre/post digest + 重启后 visibleHistory/active checkpoint/sampled/delivery 状态与 committed 恢复前一致（除恢复保守裁决的 attempt/tool 状态）。价格/usage 来源与事件类型清单见 §1/§9。

---

## 10. 不变量（v6.3 冻结候选）

- INV-P1 visibleHistory 公式：checkpoint.replacement_item_ids（数组顺序，过滤 item_delivery excluded）+ suffix（path seq > installed_through 且不在向量、非 excluded、按 seq）；无 checkpoint=pathRawItems（fork 总有派生 checkpoint）。history_sequence 不整体排序。
- INV-P2 路径：`pathRawItems(T,cut)` 逐 edge 取段（祖先对子只贡献 `(A.base_sequence, C_child]`）；T 自有从 base+1 连续；fork 父 archived 只读；fork 前置安全边界（无 in-flight）。
- INV-P3 Checkpoint 安装：单次 CAS `thread_state generation=baseGen AND current_checkpoint_id IS baseCp AND head=baseHead` → generation+1/current_checkpoint=new/head=newHead/nextHistory=newNext/grace=1 changes==1；同时 `conversation_state active_thread=T` CAS；不双增；新 M/S items seq 追加且 installed_through=newHead；base_head_sequence=旧 head。
- INV-P4 suffix 不重复向量项（含新建 M/S/P/T），旧 S/M 不重复；连续压缩/恢复后向量+后缀无重复；Restoring latest-only（无效→pathRawItems 排除 install_artifact，不回退旧 checkpoint）。
- INV-P5 fork：boundary 基于 visible item（before/after 语义明确，不可切 calls/outputs）；继承路径 pruned vector + M_T2，raw 展开路径 raw items + M_T2；M_T2 总是新 item 且为派生 checkpoint 一部分；facts 按前缀过滤复制（source item/refs 必须在前缀，pinned/verified 越界不复制并记 incomplete）；T1 archived 只读。
- INV-M1 Memory Facts：pinned_constraint 永不驱逐，`pinnedTokens>hardConstraintBudget` 或 pinned+system+tools+pending+T_tail>hardWindow → BLOCKED_MEMORY_CAPACITY；其余每族 ≤8/total≤64/聚合 memoryBudget token，超出按 acceptance order 驱逐并写 fact_events('retired')/evicted/incomplete；snapshot ≤16KiB；模型不能改 host facts，只能 save_note 自己 note + supersede；所有 fact 必须有 source_item_id；存在 prepared/armed compaction 时 SaveNote/PinConstraint/ExcludeInput 返回 BLOCKED_COMPACTION_IN_FLIGHT；R_user 只跳过 source_item_id 被 active pinned_constraint 引用的 user item（无 user_directive family）。
- INV-C1 压缩两阶段：Prepare 只创建 compaction attempt prepared 并返回 COMPACTION_REQUEST；Arm 后 RecordCompactionResult 单事务安装；CompleteAttempt 只对 turn；compaction unknown 不阻塞常规采样；CanSample/阻塞对 prepared/armed compaction 生效。
- INV-C2 工具输出保留/工作判定：`T_tail` = 最后一个含 tool calls 的 assistant 响应块（含 calls/reasoning+该批全部 outputs），当且仅当其后没有任何 assistant_message 时成立；整个块不可拆分，按原投影顺序留在 raw_tail 中（绝不进摘要前缀）；`hasWork` = pendingAcceptedInputs>0 ∨ E 中存在 pending user_message ∨ unansweredToolCycleExists(E)；安装后若 E 尾仍是未回答的工具输出，Prepare 必须产生 TURN_PLAN 而不是 NO_WORK。
- INV-C3 压缩收敛：safety=max(1024,floor(0.05*contextWindow))；hardWindow=contextWindow−maxOutputTokens−safety；threshold=min(autoCompactLimit ?? floor(hardWindow*0.80), hardWindow)（默认严格 threshold<hardWindow）；安装前 projectedTokens≤hardWindow（超则缩 R_user/驱逐可驱逐 facts/失败）；安装后 grace_remaining=1 允许一次 threshold<estimate≤hardWindow 的发送；compactions_in_run≥2/压缩不可解决/超窗 → BLOCKED_CONTEXT_CAPACITY（UI 明示），不自动死循环。
- INV-I1 输入/交付：items 不可变；item_delivery 按(thread,item)独立；Prepare 要么全量物化 pending accepted 输入要么不发送；input 物化一次；covered_input_ids=本次请求覆盖的所有 pending（含之前 pending）；sampled 只在成功 turn attempt 更新并按 per-item 置 sampled；abandon 排除 covered_input_ids 中所有仍 pending 的 item（不仅首次物化）；retry_consent 新 attempt；cancel_pre_send 输入保持 pending。
- INV-A1 run：CompleteAttempt 无 calls→同事务清 active_run；FailAttempt failed_pre_send/failed_response→清，turn delivery_unknown→不清（等 Resolve/EndRun）；CancelRun/EndRun 清；RecoverStore **不清** active_run（turn delivery_unknown 由 CanSample 阻塞）；BeginRun 需 active_run null 与无阻塞；effects 只在首次 committed transition 派发；replay/审计 effects=[]；deriveSafeEffects(postRecovery) 从 committed 状态派生 UI/Sampling 安全效果，正常提交不重复派发，CommitUnknown/恢复不自动启动工具/发送。
- INV-TC1 工具：call_uid=batch:ordinal PK；provider_call_id 仅 batch 内唯一；intent 缺省 unknown_side_effect；BeginToolExecution 提交后才执行；result 幂等 hash；unknown 仅 ResolveToolOutcome；abort_reason 持久化；aborted payload/item id 由 batch/call/reason/schemaVersion 稳定派生，同 call 任何路径同 id；封口全部 terminal 后按 ordinal 追加 outputs；unknown+delivery unknown 全由 CanSample 合取阻断；迟到 result 审计不改 state。
- INV-R1 CommitUnknown 顺序：冻结→重开→查 ledger→RecoverStore→（已提交）postDigest 比较→相同返回等价结果/effects=[]+deriveSafeEffects；不同 INVALIDATED；uncommitted 返回 COMMIT_FAILED；RecoverStore 幂等并在恢复中封口全 terminal batch、不自动发送/执行/安装；恢复动作/前后 digest 写 recovery_runs；第二次无动作不重复写。
- INV-S1 切换：profile/request_digest 绑定 attempt，配置变化使 Arm STALE_PLAN；projectVisible 是 profile 的纯函数（剥离不兼容协议字段并记录）；windowEstimate/摘要输入/投影统一用该函数；切换缓存前缀失效；旧 checkpoint summary/memory 文本模型无关可复用，超窗则按新 profile 压缩或 BLOCKED_CONTEXT_CAPACITY。
- INV-B1 token/usage：providerUsage/windowEstimate 分离；usage_records 全调用入账；cost 由 price_book 或无价目 NULL；windowEstimate 用 est_v1 且记录 breakdown/版本；不声称精确 token。
- INV-G1 存储/擦除：预算默认 256MiB；softLimit 仅置 storage_pressure=1（status 仍 active）并禁止新的超大 external full payload 写入（行内截断版+显式 fullPayloadOmittedByStorage 审计），仍允许压缩/采样/小写入；hardLimit→status='readonly' 拒绝新写；不静默删证据；旧 checkpoint 可显式 CleanupOldCheckpoints（保留当前+最近 8 个 full，parent 悬空置 NULL 并写 checkpoint_pruned；仅删除仅被旧 checkpoint 引用且无 payload_refs 的 install_artifact items；写 gc_run）且 raw items/full payloads 永不自动删；会话加密擦除 catalog 流程；真机探针未过不开工。

---

## 11. 仍未关闭/需用户裁决（阻塞开工）

1. 硬约束产品策略：pinned_constraint 必须用户显式 pin/确认（UI/命令）才受保护；普通用户消息中的硬约束不被自动识别保留。若要求自动化，需要额外产品规则/UI/提取器——需你裁决。
2. working_notes 未被模型调用的 240+ 步语义 oracle 未跑；若失败需 host 自动抽取/plan 机制。
3. verified_fact/artifact_hint 依赖 Guncat 现有工具结构化回执/宿主 hook，尚未实查；无回执时这些 family 为空。
4. token 校准（provider usage 样本、安全余量、autoCompactRatio=0.80/safety 5%/recent 20k/内存预算）无真实数据；成本控制未证实。
5. RDB 真机探针（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95）未通过。
6. design/32 尚未红队复核；v6 仍需独立反例攻击与（用户许可后的）可执行验证。
7. 存储预算默认 256MiB/soft/hard 策略、旧 checkpoint 保留 8 个/显式清理、硬上限只读/告警需要用户/产品确认。
8. WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 导入未纳入 v1（明确范围声明）；若要求必须映射，需另立范围。

# 49 — Lean v6.3（design/32 @`2ff5bd7`）独立红队复审：48 号关闭度与新反例

时间：2026-12-31 UTC（Round 16）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（v6.3，HEAD `2ff5bd7`，revision `70ec9bd7...`，362 行）
依据：`research/48`（本人上一轮）、`research/44/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.3 是真实的大幅收敛——48 号 **P0-32-1（命令节）、P0-32-2（T_tail/前缀保护/原序 raw_tail）、P0-32-4（最大合法前缀 + 摘要窗口预算）、P0-32-5（stateDigest 定义）** 已按核心修正；**P0-31-1/2/3/4/5 与 48 的 P1-32-1..9 多数已关闭**（P1-32-3/P1-32-6 的 fork 主体、P1-32-5 的 soft 策略、P1-32-8 的 request_digest 也基本修好）。**但仍有 2 条 P0 与 7 条 P1**：P0-49-1（fork 的 T2 `thread_state` 缺 `status='active'`，raw 路径还缺 `current_checkpoint_id`）与 P0-49-2（无可用前缀时把 `TURN_PLAN`/`BLOCKED_*` 混写，且 manual/force/no-grace 下 flags 无法清除 → 永久阻塞）。此外 compaction 的 `covered_*`/digest、`stateDigest` 的 postDigest 时点/新 item/threads 字段、checkpoint 缺列/`gc_runs`、readonly 策略等 P1 仍需修订。**仍阻塞开工**，不建议现在写代码。

---

## 0. 48 号 P0/P1 关闭度速览

| 48 项 | v6.3 处理 | 判定 |
|---|---|---|
| P0-32-1 输入/取消/Resolve 缺失 | §3.5 补齐 AcceptInput/CancelInput/ExcludeInput/ResolveDeliveryUnknown/CancelRun/RequestCompaction/BeginRun/EndRun；`delivery_unknown` 入枚举；abandon 覆盖 covered_input_ids；turn delivery_unknown 不清 active_run、RecoverStore 不清、CancelRun 清 | **关闭** |
| P0-32-2 T_tail 尾部/顺序/reasoning | §3.4 T_tail = 最后一个含 calls 的 assistant 块（从 reasoning/assistant/function_call 到全部 outputs），且其后无任何 assistant_message；`earliestProtectedIndex` 保护 T/P；raw_tail 按原序；`unansweredToolCycleExists` 不再要求尾项 | **关闭**（仍见 P2 边界） |
| P0-32-3 fork M_T2 末尾/raw 祖先过取 | §2.4 M_T2 **永远最前**；raw 路径 `parent_thread_id=lastRaw owner`、`C=lastRaw.seq`、`pathRawItems(O,C)`；before/after 边界；父 archived | **核心关闭**；但 T2 thread_state 缺 status/current（raw）→ **P0-49-1** |
| P0-32-4 单段摘要窗口死锁 | §3.4 最大合法前缀使 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`；cutIndex 可取最大前缀；T/P 不计入摘要 | **关闭**；无可用前缀的返回语义 → **P0-49-2** |
| P0-32-5 stateDigest 缺失 | §7 给出 stateDigest v6.3 字段集合 | **定义已补**；postDigest 时点/遗漏字段见 P1-49-2 |
| P1-31-1 Run 生命周期 | CompleteAttempt 无 calls 清；FailAttempt failed_pre_send/failed_response 清；delivery_unknown 不清；RecoverStore 不清；CancelRun/EndRun 清；CanSample 统一 | **关闭** |
| P1-31-2 Abandon 覆盖全部 covered | §3.5 ResolveDeliveryUnknown abandon：对 `attempt.covered_input_ids_json` 中全部仍 pending 的 item_delivery→excluded；不删；retry_consent；不再仅首次物化 | **关闭** |
| P1-31-3 abort_reason/ID/call_id | `abort_reason` 列；sha256 稳定 ID；call_uid=batch:ordinal；provider_call_id 仅 batch 内唯一；迟到结果审计 | **关闭**（v6.2 已有） |
| P1-31-4 已提交未派发 effects | deriveSafeEffects(postRecovery)；RecoverStore 封口 pending tools，不自动启动；不清 active_run；postRecovery 只派生 UI/Sampling | **关闭**（P2：RecoverStore 与正常路径模式区分需测试） |
| P1-31-5 阈值/grace | `threshold = min(limit ?? floor(hardWindow*0.80), hardWindow)`；hardWindow = ctx - maxOut - safety；小窗口也严格小于（limit 未≥hard 时）；grace_remaining；compactions_in_run | **关闭**（P2：limit≥hard 时无 grace，已明示） |
| P1-31-6 跨模型/协议 | 唯一 digest 公式；profile_hash/projection_fingerprint/request_digest；Arm 重算；projectVisible 纯函数；prepared→STALE；armed 禁改 | **大部分关闭**；compaction 的 covered 字段/digest 见 P1-49-1 |
| P1-31-7 Memory Facts | source_item_id NOT NULL；save_note sourceItemId；user_directive 删除；fact_events active 派生；pinned 32/家族 8/total 64；snapshot 16KiB；R_user 跳过 pinned 源 | **基本关闭**；raw_tail pinned 重复/pinned>32 见 P1-49-5 |
| P1-31-8 §11 未关闭项 | 仍列于 §11.1-5/7 | **未关闭** |
| P1-31-9 Fork in-flight/父 archived | T1 archived；ForkThread 安全前置；active_run null | **关闭** |
| P1-31-10 存储 | 256MiB、soft/hard、storage_pressure 独立 flag、Cleanup parent 置 NULL、payload_refs 闭包、不动 raw | **大部分关闭**；readonly 执行/cleanup 例外见 P1-49-4 |
| P1-31-11 schema/审计 | price_book/events.payload_ref/recovery_runs.txn_id/fact_events/checkpoint 字段 | **大部分关闭**；checkpoint 缺列/gc_runs 见 P1-49-3 |
| P1-31-12 摘要分段/命令边界 | 改为最大前缀（单段）；RecordCompactionResult 唯一安装 | **基本关闭**；无前缀语义见 P0-49-2 |

---

## 1. 剩余 P0（阻塞；必须先修订）

### P0-49-1 ForkThread 的 T2 `thread_state` 缺 `status='active'`（两条路径）且 raw 路径缺 `current_checkpoint_id` → T2 不能采样 / M_T2 不可见

- **前置状态**：`thread_state(thread_id PK, base_sequence, head_sequence, next_history_sequence, sampled_through_sequence, generation, current_checkpoint_id, status TEXT('active','archived'), grace_remaining DEFAULT 0, ...)`（§1 第 4 条）**没有 status/current 默认值**；§2.3 第 70 行 Fork 事务写“插入 T2 threads/thread_state（§2.4 明确 base/head/next/sampled/generation）”；§2.4：
  - 继承路径第 81 行：`base_sequence=C, head_sequence=M_T2.seq, next_history_sequence=M_T2.seq+1, sampled_through_sequence=..., generation=0, current_checkpoint_id=derived cp, grace_remaining=0` —— **无 `status='active'`**；
  - raw 展开路径第 86 行：`base_sequence=C, head_sequence=M_T2.seq, next_history_sequence=M_T2.seq+1, sampled_through_sequence=..., generation=0` —— **无 `status='active'`、无 `current_checkpoint_id=derived cp`**。
- **触发**：用户对 T1 执行任何 `ForkThread`（编辑/重生成/分支/工具尾 fork），随后 `BeginRun/PrepareSampling/ArmAttempt`；或 raw 展开路径首次 `visibleHistory(T2)`。
- **问题**：
  1. **T2 status 为 NULL**：`thread_state.status` 无默认；`CanSample`（第 246 行）要求“current active_thread status='active'”；`ArmAttempt`（第 132 行）“thread active”；`ForkThread` 后 `conversation_state.active_thread_id=T2`，但其 `thread_state.status` 未写 → `CanSample=false`、Arm 拒绝/无法采样。两条 fork 路径都中招（继承路径也不写 status）。**T2 创建成功但无法进入采样**。
  2. **raw 路径 current 为 NULL，且 M_T2 的 `install_artifact`/`source` 在 §2.4 未写**：§2.4 第 79/85 行只说“新建 M_T2 memory_context item”，不像 M_new（§3.4 第 172 行）那样明示 `source=install, install_artifact=true`；`items` 表 `install_artifact` 默认 0、`source` 无默认。若实现按意图置 `install_artifact=true`，则 `visibleHistory(T2)` 无 current checkpoint → `pathRawItems(T2)` 过滤 `install_artifact=false` → **M_T2 被过滤掉**，raw-expand fork（编辑/分支落在已压缩前缀内、祖先目标等）既看不到 Memory Facts `M_T2`，派生 checkpoint 也未被使用；若按默认 `install_artifact=false`，则无 checkpoint 的 raw 路径会把 M_T2 当普通 raw 项包含，派生 checkpoint/installed_through 形同虚设，后续压缩/再 fork 会把旧 memory context 作为 raw 保留，破坏“旧 M 不进新向量”。两条实现都错，且 `head/next/installed_through` 与可见解析不一致。
  3. `M_T2` 新 item 的 seq 是 `C+1`，`installed_through=M_T2.seq`；但 `current_checkpoint_id` 未指向派生 checkpoint 时，`suffix` 规则（`history_sequence > installed_through`）也不生效；T2 的 `head/next` 与可见历史解析断裂。
- **必须修订**：在 §2.4 两条路径与 §2.3 Fork 事务中**显式写入** `thread_state`：`status='active'`、`current_checkpoint_id=derived_checkpoint_id`（raw 路径必须）、`grace_remaining=0`、`generation=0`、`base_sequence/head/next/sampled`（已有）并给出完整 INSERT 字段；同时把 `M_T2` 的 `source='install', install_artifact=true` 写死（与 M_new 一致），并补测试：继承 fork 与 raw fork 各自 `BeginRun→Prepare→Arm→CompleteAttempt` 成功，且 raw T2 `visibleHistory` 首项为 M_T2、包含 facts、旧 M 不在 raw 路径/后缀；`ForkThread` 返回后 `CanSample` 为真。另建议给 `thread_state.status` 默认 `'active'` 仅作兜底，但不能代替显式写。

### P0-49-2 无可用前缀时 `TURN_PLAN` / `BLOCKED_*` 语义混写，且 manual/force/no-grace 下 flags 无法清除 → 永久阻塞

- **前置状态**：E 无任何可压缩前缀（`earliestProtectedIndex < lastInstallIndex+1`、prefix 无 raw、或 `earliestProtectedIndex==1`）；例如 E = `[M_old, S_old, T_tail, ...]` 或 `[M_T2, P_pending, ...]`；`windowEstimate <= hardWindow`；可能 `compact_requested=1`（manual）或 `force_compact=1` 或 auto 但 `grace_remaining=0`。
- **触发**：`PrepareSampling` 的 needsCompact 分支（§3.2 第 116-120 行、§3.4 第 169 行与第 174 行）。
- **问题**：
  1. **返回语义不唯一**：第 169 行写“若 earliestProtectedIndex==1 或无可压缩 raw 项 → 无压缩收益；若当前 windowEstimate≤hardWindow **返回 TURN_PLAN（如有 grace）或 BLOCKED_CONTEXT_CAPACITY** 并提示不可裁项（needsCompact 已触发说明不能靠跳过压缩继续）；否则直接 BLOCKED_CONTEXT_CAPACITY”；第 174 行又写“不创建 attempt；按预算返回 **BLOCKED_SUMMARY_WINDOW 或 BLOCKED_CONTEXT_CAPACITY**”。同一条件有四个候选结果；实现者无法确定 manual/force/no-grace/auto-grace 各走哪条。
  2. **manual 空闲无法清 flag**：`RequestCompaction({mode:'manual'})`（第 216 行）只要 status active 就设 `compact_requested=1`，**不要求 active_run 存在**；若 E 无前缀，Prepare 走上面分支返回 BLOCKED（无 grace，且 `compact_requested=1` 不被任何安装/清 flag 路径清掉）；`CancelRun` 前置（第 208 行）要求 `active_run_id IS NOT NULL` 或存在 prepared/armed turn/compaction —— 空闲 manual 都无 → 返回 `NO_ACTIVE_RUN`，**无法清 `compact_requested`**；`RequestCompaction retry` 只重置 compactions 并仍置 flag。于是下一次 Prepare 仍 needsCompact（manual），仍无前缀 → 永久 BLOCKED，直到用户新建会话。
  3. **force 空闲同样**：contextOverflow 的 `FailAttempt(response)` 清 active_run（第 144 行）并置 `force_compact=1`（第 144/251 行）；active_run null，无 attempt；Prepare 无前缀 → BLOCKED；`CancelRun` 因 active_run null/prepared/armed 无 → NO_ACTIVE_RUN；`force_compact` 也无处清（只有安装成功清）。若 E 无前缀但 windowEstimate≤hard（估算低估或只保留受保护尾），任务永久阻塞。
  4. **auto + grace 已用**：安装后 grace=1；一次 TURN_PLAN 失败_response 后 grace=0、active_run 清（FailAttempt failed_response）；E 若仍无前缀且 `windowEstimate>threshold`、≤hard：第 118 行 grace 条件不成立；第 169 行按“无 grace”走 BLOCKED；`CancelRun` 无 active_run/attempt；后续 BeginRun（新 run）Prepare 仍无前缀 → 永久 BLOCKED，尽管估算在 hardWindow 内。
  5. 即使不关心 flags，**在窗口内可安全发送时却返回 BLOCKED_CONTEXT_CAPACITY** 违反“不循环/可继续”的目标；用户会看到“不可裁项”但实际是不可压缩前缀（保护尾/pending/旧 install artifact），不是容量不可裁。
- **必须修订**：给出**唯一真值表**：
  - 若 `windowEstimate > hardWindow`：`BLOCKED_CONTEXT_CAPACITY`（不可裁项/原因；可保留 force? 用户/新会话处置）。
  - 若 `windowEstimate <= hardWindow`：
    - 若 `force_compact==1`（provider overflow 已证实际超窗）且无前缀/不可再缩：`CONTEXT_CAPACITY_IRREDUCIBLE`（明确不可修复），不清 force 或提供显式 cancel；不建议无限重试。
    - 否则（auto threshold/manual/no-grace）：**TURN_PLAN（安全发送一次）**，并清 `manual/force` flag（或 MANUAL_NO_OP/`COMPACTION_UNAVAILABLE` 但不阻塞、清 flag）。manual 应是“尝试压缩；无收益则正常发送/清 flag”，不是 BLOCKED。
    - `BLOCKED_SUMMARY_WINDOW` 只保留给“存在候选前缀但最小前缀+memory+prompt+输出 > summaryWindow”这一种情况；无前缀不得报 SUMMARY_WINDOW。
  - 增加 `ClearCompactionRequest` 或让 `CancelRun`/`RequestCompaction({mode:'cancel'})` 在无 run/attempt 时也能清 `compact_requested/force_compact`；`Prepare` 在无前缀/无收益时同事务清 manual flag。
  - 补“E=[M_old,S_old,T_tail] + manual”“E=[M_T2,P] + auto grace0”“force 无前缀”“无前缀但 ≤hard”测试，断言不永久 BLOCKED。
- 备注：该 P0 与 48 的 P0-32-4 不同——后者是“摘要输入窗口超限”，v6.3 用最大前缀解决了；本条是“**没有前缀可压 / 受保护项占满**”时把“安全可发送”错当成“不可容量”并留下 flag。

---

## 2. 剩余 P1（开工前必须处理或明确接受）

### P1-49-1 compaction 的 `covered_visible/covered_input` 未设、`request_digest` 两套写法、profile 归属未定 → Arm 可能恒 STALE

- §3.1 第 107 行创建 compaction attempt 时列了 `base_generation/base_checkpoint_id/base_head_sequence/request_digest/profile_hash/projection_fingerprint/profile_json=summaryProfile/plan_json`，**没有设 `covered_visible_item_ids_json`、`covered_input_ids_json`**；§3.2 第 114 行唯一 digest 公式却用 `visibleItemIds: covered_visible_item_ids_json, coveredInputIds: covered_input_ids_json, planHash, ...`；`profile_hash = sha256(canonicalJson(profile))` 未说 compaction 用 **summaryProfile** 还是主 profile；`projection_fingerprint = {threadId, visibleItemIds, memoryFactIds, profile_hash}` 也未说 compaction 的 `visibleItemIds` 是 E、plan.prefixItemIds 还是 plan.tail。
- 第 132 行 Arm 要求 `requestDigest` 与 `attempt.request_digest` 及当前 `(profile_hash, visible projection hash, covered ids)` 一致；若 Prepare 存 null、Arm 按 E/prefix 重算，**compaction 每次 Arm 可能 STALE_PLAN**；若 Arm 也按 null，则“当前投影 hash/covered ids”形同虚设，无法绑定摘要前缀。
- 第 107 行仍写 `request_digest=sha256(canonicalJson(request_spec))`，`request_spec` 全文未定义；与第 114 行公式并存。
- **修订**：明确 compaction attempt：`profile = summaryProfile`、`profile_hash=sha256(summaryProfile)`、`covered_visible_item_ids_json = plan.prefixItemIds`（或 E，但要与 projection_fingerprint/plan 一致）、`covered_input_ids_json=[]`、`projection_fingerprint` 用 summaryProfile + prefix/E；`planHash=sha256(canonicalJson(plan_json))`；统一套 §3.2 唯一公式；Arm 对 compaction 用 summaryProfile+plan 重算并校验；补 Prepare→Arm→RecordCompactionResult 正常/切换 profile/plan 变 STALE 测试。

### P1-49-2 `stateDigest` 的 `postDigest` 时点/新 item/字段遗漏仍未闭合

- **时点/新 item（lead 问题 6）**：§7 第 270 行顺序是“ledger 查重→幂等→reduce→SQL ops→insert txn_ledger（含 postDigest）→events→commit”；actor 视图按 design/21 R-04 是“commit 成功后才应用 nextViewDelta”。因此**在插入 ledger 时 `view` 仍是旧 committed 视图**；若 `postDigest` 用该 view 算，则**安装事务新建的 M_new/S_new、checkpoint 行、工具封口新增的 function_call_output items、RecoverStore 封口 outputs** 都不在 `postDigest` 中（items_meta 只有旧 items）。CommitUnknown 已提交后再比较 `digestView(current)`（已含新 items/checkpoint）→ **必然 INVALIDATED**，或无法识别 committed 安装；与“相同→返回原结果”的目标冲突。文档没有明确 `postDigest` 必须由 **post-ops 逻辑状态（base view + 本事务 deltas / 事务内 SQL 查询）** 计算；`stateDigest` 本身包含 `items_meta`，新的安装 item id 由 txnId 派生，**若先确定 id、在 SQL ops 后按 post-ops 状态算，则新 M/S/checkpoint 应纳入**；但这必须明写并测试。
- **`items_meta` 新 item**：定义上 `items_meta: 按 item_id 排序 [{item_id,owner_thread_id,history_sequence,kind,source,install_artifact}]` 覆盖全部 items；**若 post-ops 计算，M_new/S_new/RecoverStore outputs 都在**；若 pre-ops/committed-only 则不在。当前歧义即上述 P1。
- **`threads` 行缺失**：`threads_state` 只含 `thread_state` 字段；`threads.parent_thread_id/fork_cut_sequence/fork_cut_item_id/closed_at` 不在 digest。`visibleHistory` 的行解析依赖 parent/fork_cut；ForkThread 的 T2 与 T1 若只差 parent（同 thread_id/base），digest 无法区分；恢复/审计不能证明 lineage 一致。补 `threads` 元数据。
- **其他字段遗漏**：
  - `checkpoints` 未含 `model/provider/protocol/window_id`、`covered_from/to`、usage/cost/attempt_id；虽然 recovery 不改，但窗口/投影与“恢复后 view 一致”依赖 model/profile；至少 `window_id/model/provider/protocol` 应纳入或明示不可变审计。
  - `retained_facts` 未含 `text, refs_json, authority, acceptance_order, bytes`；M_new 渲染依赖文本/refs/authority，eviction 依赖 acceptance_order；事实正文不可变，但新 copied fact 的 `text`/refs 同 id 由复制；若将来更新/损坏/审计，digest 不能证明；且 `fact_events` active 状态依赖 related，已含；建议纳入 text hash/authority/acceptance_order（至少 hash）。
  - `payloads.file_state/external_path/content_hash`、`payload_refs` 未含；CleanupOldCheckpoints/RunGc/清理会改这些且 external 文件在提交后 unlink；CommitUnknown/恢复一致性（availability）无法由 digest 比较；至少 `payload file_state/external_path` 或计数/哈希需纳入（或明示 GC 不走 CommitUnknown 比较）。
  - `outbound_attempts` 未含 `covered_visible_item_ids_json`、`profile_hash/projection_fingerprint/base_*`、`thread_id/run_id`；`tool_calls` 未含 `result_payload_id/full_result_payload_id`；items_meta 未含 `payload_ref/meta_json`（item id 稳定但视图内容与 protocol 绑定未入 digest）。这些多为不可变/恢复不改，但“stateDigest”声称支撑恢复一致性与 CommitUnknown，至少要明示哪些列不可变、哪些不参与比较，并把 recovery/GC 会改的列纳入。
- **修订**：写死 `postDigest = stateDigest(postOpsLogicalState)`（在 SQL ops 之后、ledger insert 之前；含新 items/checkpoint）并给固定向量测试；补 `threads`、payloads/file_state、checkpoint window/model、fact text hash/authority/acceptance_order、attempt covered_visible 等（或明确排除理由）；测试：安装事务 commit unknown 后同 digest；ComputeAttempt/RecordToolResult/RecoverStore 封口/安装/ForkThread/Cleanup 各一例；stateDigest O(N items) 性能预算。

### P1-49-3 checkpoint 缺审计列；`gc_runs` 表不存在

- §3.4 第 186 行写“插入 checkpoint 行：`covered_raw_item_ids_json` = prefix raw item ids；`dropped_item_ids` = ...；`retained_item_ids` = ...”；但 §1 第 8 条 `checkpoints` schema（第 31 行）**没有这三列**（只有 covered_from_sequence/covered_through_sequence、replacement_item_ids_json、memory_snapshot_json 等）。若写入会 SQL 失败/字段丢弃；若只放 events，必须改第 186 行。`stateDigest` 也未含这些。
- §8 第 315 行、INV-G1 第 349 行“写 gc_run 审计”；§1 表集**没有 `gc_runs`**（design/21 曾有）；events 清单也无 `gc_run` 类型（有 events 未列）；要么新增 `gc_runs` 表，要么明确写 `events(type='gc_run')` 并给 payload 字段。
- `covered_from_sequence/covered_through_sequence` 在 §1 存在但 §3.4 未填；审计 §9 读模型要，需定义取值（prefix raw seq 范围？）。
- 修订：加列或改落点；补 `gc_runs`（或 events 契约）；覆盖审计字段。

### P1-49-4 `status='readonly'` 的“拒绝所有新写”没有执行面，清理出口与只读冲突

- §8 第 314 行：`hardLimit` → `status='readonly'`，拒绝所有新写事务（`STORAGE_PRESSURE`）；但命令前置（§3.5）只有 `AcceptInput` 检查 `status='active'`；`CancelRun`/`CancelInput`/`ExcludeInput`/`ResolveDeliveryUnknown`/`EndRun`/`FailAttempt`/`RecordToolResult`/`ResolveToolOutcome`/`SaveNote`/`PinConstraint`/`BeginToolExecution`/`RequestCompaction`/`CleanupOldCheckpoints` 等**未检查 status**，也不清楚 committer 是否统一拒绝。`state_version`/claims 等写事务呢？
- **清理出口自相矛盾**：hardLimit 时用户需要 `CleanupOldCheckpoints`（删旧 checkpoint/install artifacts）或删除会话；但它是写事务，按“拒绝所有新写”被拒 → 无法通过清理降回；`CleanupOldCheckpoints` 是唯一能减 DB 内 checkpoint 的路径。至少要把 `CleanupOldCheckpoints`/`ExportConversation`（只读）/擦除/恢复列为 `readonly` 允许的维护写，并在 actor/committer 层显式列出允许/拒绝命令。
- `storage_pressure` flag 在 Cleanup 降到 soft 以下后由谁清 0 未写（否则永远只禁大 external；需清理/周期测量）。
- `AcceptInput` 在 storage_pressure 仍可“小输入”；“小”无字节上限（inline ≤256KiB？external 算不算超大？）需明确。
- 修订：把“写命令状态矩阵”写进 §7/§8：readonly 时允许 Cleanup/Erase/Export（读）/Recovery 的 txn；拒绝业务 writes；`storage_pressure` 重测清 0；AcceptInput 在压阈值下的上限。

### P1-49-5 `raw_tail` 中 pinned 源项与 `M_new` 重复；pinned 第 33 条/assistant 独立预算未闭合

- §3.4 第 171 行 `R_user` 跳过“source_item_id 被 active pinned_constraint 引用”的 user item；但该跳过**只作用于 prefix 的 R_user**。`raw_tail`（第 174 行）原样保留所有 items；若 pinned 源 user item 位于 raw_tail（例如：最新的 pinned user 消息因 summary 窗口 cut 落在其后；或 pinned 的 pending user item；或 T_tail/P 保护使 cut 早于该 pinned 消息），则 **`M_new` 渲染 pinned 原文 + raw_tail 原 user item 两份**；若 pinned 的源是 pending item（可见但未采样），M 含 pinned 全文且 P 原样保留，同样重复。反之 `M_new` 可能为 raw_tail 中的 pinned 文本增加 token，压缩收益被抵消。
- 修订：渲染 `M_new` 时按 `pinned_constraint.source_item_id` 是否在 `raw_tail` 决定：若原文将由 raw_tail 保留，M 中只放 `[factId][pinned]` 引用/指针或跳过该 pinned 文本；或把 pinned 源从 raw_tail 排除（不可，raw_tail 原序）→ 前者。补“pinned 最新 user / pinned pending / cut 在 pinned 前”测试。
- **pinned >32**：第 228 行只写“pinned 单独最多 32 条且受 token 预算”；第 33 条 `PinConstraint` 应返回 `BLOCKED_MEMORY_CAPACITY`/拒绝（同 owner+source+text 幂等）还是 evict？未写。
- **assistant_commitment** 第 226 行称“独立预算”，但第 228 行将其与其他 facts 共用每族 8/total 64/memoryBudget；需真正独立预算或删“独立”。
- 旧 facts/fact_events 仍不自动删（第 228 行）；长程 supersede/retire 的旧行不计 memoryBudget、但计入存储预算且使 `retained_facts` 无界；至少定期 compact 旧事件/行或计入 240+ 模型。

### P1-49-6 `AcceptInput` 在 compaction prepared/armed 期间可写入，但不在 plan/摘要/安装预算预检中

- §3.5 第 225 行只阻塞 `SaveNote/PinConstraint/ExcludeInput`（及 §3.5 ExcludeInput 的 prepared/armed）；**`AcceptInput` 在 compaction prepared/armed 时仍可接受**（`AcceptInput` 只要求 status active）。新 accepted 输入无 item、不在 E/plan/摘要输入；§3.4 第 182 行安装 `projectedTokens` 用“当前 accepted 未物化 pending inputs”估算，因此**可以**在安装时把新输入计入并因超 hard 失败（`failed_validation`），也可能安装成功后下一 Prepare 物化它们导致 `windowEstimate > hardWindow` 被 `BLOCKED_CONTEXT_CAPACITY`。
- 风险：摘要请求可能耗时数秒；用户在期间发送大输入 → 安装 capacity 失败/压了 compactions_in_run；或安装后立即 blocked；没有“保留/排队/拒绝”的清晰语义。至少：
  - 在 `AcceptInput` 中检查存在 prepared/armed compaction 时按队列/大小限制或允许但文档承诺安装前 recheck（line 182 已做 current accepted；需在 plan 说明并测试）。
  - 失败时 flags/counters 与用户提示；“new accepted during compaction”用例。
- 亦可接受为 v1 限制（用户输入等压缩结束再接受），但需明示。

### P1-49-7 §11 仍未关闭的产品/证据门禁（与 48 相同；仍阻塞）

- §11.1 硬约束产品裁决（pin vs 自动识别）；§11.2 240+ 步不写 note oracle；§11.3 verified_fact/artifact_hint 的 Guncat 工具回执实查；§11.4 token 校准/真实 provider usage/成本未证实；§11.5 RDB 真机探针（WAL-reset/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）未通过；§11.7 存储 256MiB/soft-hard/清理 8 个/只读策略需用户；§11.8 WorldState/remote/legacy 未纳入 v1。
- 这些不是代码审查能关闭；design/32 诚实列为阻塞。**即使 P0/P1 全改完，仍需用户裁决 + 真机/真实数据证据才可谈开工。**

---

## 3. 残余 P2（记录）

- `Prepare` 的 `plan` 字段： §3.1 第 107 行 `memorySnapshotPrecheck`/`retainedPrefixUserItemIds` 与 §3.4 第 170 行 `memoryFactIds` 名称/集合不一致；`request_spec` 未定义（P1-49-1 一并修）。
- `stateDigest` O(N items) 每事务成本；大历史只保留 id/kind/seq 的选项需固定规则（否则两实现 digest 不同）。
- `stateDigest` 未含 `checkpoints.covered_from/to`、`attempt.covered_visible`、`tool_calls.result_payload_id`、`items.payload_ref/meta_json`、`retained_facts.text/refs/authority/acceptance_order`、`threads.parent/fork_cut/closed_at`、`payloads.file_state/payload_refs`（部分列在 P1-49-2；其余至少说明排除理由）。
- `outbound_attempts` 状态 `delivery_unknown` 统一后，CanSample/Fork 前置/Recover 都对齐；P2：`FailAttempt` compaction `unknown` 与 `ResolveDeliveryUnknown` compaction 的 flags；`CancelRun` 对 `delivery_unknown` 且 active_run null（pre 不过）是否需要清 flag/异常。
- `BeginRun` 工作判定“visibleHistory 含 user_message”过宽（旧 user 可让空 run 启动后 NO_WORK/EndRun）；无害但写清；`EndRun` 未检查 compaction prepared/armed；可清 active_run 让压缩在无 run 下完成，明确允许/拒绝。
- `CleanupOldCheckpoints`：旧 checkpoint 行删除后 `checkpoint_pruned` 保留 parent 链；`checkpoints.parent_checkpoint_id` 置 NULL 会修改当前/保留行，是否影响 `stateDigest`/审计/不可变承诺；`summary_item_id` 被旧/新 checkpoint 共用时删除条件；`gc_runs` 缺失（P1-49-3）。
- `storage_pressure` 在 Cleanup 后不清 0（P1-49-4）；`AcceptInput` 在 soft 的“小输入”无上限；`fullPayloadOmittedByStorage` 的记录/审计字段未入 §1 items.meta 明确。
- `assistant_commitment` 独立预算（P1-49-5）；旧 facts/fact_events 无 GC；`memory_snapshot` 接近 16KiB 的 JSON 实测。
- `writer_epoch` 每次打开/重开递增导致旧排队命令 STALE（需重取）；单实例 lease/多 Ability 仍“待实现前定”；`claim` 事务自身 CommitUnknown 的递归；`InitStore`/`ClaimEpoch` 未在 §1 表格外定义。
- `price_book` 币种/计价取整/缓存写入/reasoning 计费；`events.payload_ref` 形状；`usage_records.cost` 与 checkpoint cost 一致；`recovery_runs.actions_json` 超 16KiB。
- `T2` raw 路径 `grace_remaining` 未写（默认 0）、`threads.parent` 等；`T2` `sampled_through` 按“prefix sampled”但 raw re-expand 的默认 sampled 处理需测试。
- `T_tail` 边界：assistant 响应仅 `function_call` 无 assistant_message 的协议形态；`unansweredToolCycleExists` 与 INV-C2 的“E 中存在 pending user_message”/第 123 行“visibleTailIsUserMessage”措辞不一致（若 pending 不在尾且无 T_tail 的极端）；`cutIndex` 边界对 assistant reasoning 单独切断的模型语义（是否允许）需明确。
- `R_user`/raw_tail 在 `pinned` 源的重复（P1-49-5）；`M_new` 含 `working_note` 与原文不重复（notes 非 verbatim）；`pinned` 源在 raw_tail 的 token 膨胀。
- `storage_pressure`/`readonly` 的 `status` 变更与 `stateDigest` 中 `storage_pressure` 已含；`Cleanup`/`Erase` 写事务在 readonly 的例外未列。
- `RecordCompactionResult` `plan` 校验 prefix/tail ids 但未校验 `plan.summaryWindow/summaryMaxOutputTokens` 与当前 summaryProfile 一致（profile 变更在 armed 时“UI 禁止”但无 SQL）；`AcceptInput` 变化；补测试。
- `ArmAttempt` 对 compaction `actualEstimatedPromptTokens` 的计算基础（prefix vs E）与 `window_estimate_tokens` 未明；预算硬门用 summary profile。
- `T2` raw 路径 `thread_state.current_checkpoint_id` 缺（P0-49-1）；`status` 缺（P0-49-1）；继承路径 status 缺（P0-49-1）。

---

## 4. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** 48 的 5 条 P0 中 4 条核心关闭（P0-32-3 主路径关闭但 T2 初始化未闭合），48 的阻塞 P1 多数关闭；但 **P0-49-1（fork T2 status/current）与 P0-49-2（无前缀/manual/force flags 永久阻塞）** 是确定的常见路径错误/卡死，必须先修；另 P1-49-1（compaction digest）、P1-49-2（stateDigest 时点/新 item/threads/payloads）、P1-49-3（缺列/gc_runs）、P1-49-4（readonly 执行/清理）、P1-49-5（pinned 重复/上限）、P1-49-6（AcceptInput 并发）也应在规格冻结前关闭。**不能把“48 P0 已闭合”当成开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P0-49-1** 两 fork 路径写 `thread_state.status='active'`（继承+raw）、raw 写 `current_checkpoint_id=derived cp`；补 fork→BeginRun→Prepare→Arm→Complete 与 raw `visibleHistory` 首项 M_T2 测试。
2. **P0-49-2** 无可用前缀的真值表：≤hard 时 TURN_PLAN/清 manual/force；>hard 时 BLOCKED_CONTEXT_CAPACITY；force 不可修复单独错误；提供清 flag 命令/路径；删“TURN_PLAN 或 BLOCKED”混写与“SUMMARY_WINDOW 或 CAPACITY”混写。
3. **P1-49-1** compaction attempt 设 covered_visible/covered_input/`summaryProfile` 哈希；唯一 request_digest 公式；Arm/Install 一致；测试。
4. **P1-49-2** `postDigest` 在 SQL ops 后、ledger insert 前由 post-ops 逻辑状态计算，包含新 M/S/checkpoint/output items；补 threads/payloads/checkpoint window/fact text/attempt covered 等或明示排除；固定向量测试。
5. **P1-49-3** checkpoint 加 covered_raw/dropped/retained 列或改 events 落点；补 `gc_runs` 表/events 契约。
6. **P1-49-4** readonly 写命令矩阵与 Cleanup/Erase 例外；storage_pressure 清 0；AcceptInput soft 上限。
7. **P1-49-5** raw_tail pinned 重复避免；pinned 33 行为；assistant_commitment 独立预算或删；旧 facts/fact_events 预算/清理。
8. **P1-49-6** AcceptInput 在 compaction prepared/armed 的语义（排队/拒绝/安装 recheck），补测试。
9. **§11 未关闭项（用户/证据）**：见下。

### 必须用户裁决/真实证据项

- **§11.1 硬约束产品策略**：只保护显式 pin，还是自动抽取所有用户消息中的硬约束？前者用户可能仍认为“硬约束丢了”；后者需要规则/UI/提取器与预算。需用户拍板。
- **§11.7 存储策略**：默认 256MiB、soft/hard、旧 checkpoint 保留 8 个、hardLimit 只读（以及本文件的 Cleanup/只读例外）需用户/产品确认；用户是否接受“超出硬上限后只读/任务终止”？
- **§11.2 working_notes**：模型不调用 `save_note` 的 240+ 步 oracle 未跑；若失败需 host 侧机制。不能宣称“决策/失败/下一步不丢”。
- **§11.3 verified_fact/artifact_hint**：Guncat 工具是否有结构化回执/宿主 hook；没有时这些 family 为空，不能当作已具备。
- **§11.4 token/成本**：provider usage 样本、0.80/5%、recent 20k、memory 预算、summaryWindow 默认值均无真实数据；不能宣称成本已控制。
- **§11.5 RDB 真机探针**：WAL-reset/强杀掉电/2MB/512MB/2s/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability 未通过前不得开工生产实现。
- **§11.8 范围**：WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 导入未纳入 v1；需用户确认可接受。

### 可延后/验证阶段

- 残余 P2 的字段/审计/性能细节（stateDigest 字段补齐、Cleanup parent/审计、writer_epoch/lease、price_book 取整、events payload_ref、T2 raw grace、T_tail 协议形态、summary/staging 等）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针仍应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化。
- 若 P0-49-2 选择“无前缀且 ≤hard 时 TURN_PLAN”，则 `BLOCKED_SUMMARY_WINDOW` 语义收窄；若选择容量停止，需产品同意。

---

## 5. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.3 362 行并对照 48/44/47；Codex 采用 HEAD `260a94b360` 与 research/44，不核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.3 的公正判断：48 的多数核心修正确实落地（命令节、T_tail/前缀保护/原序 raw_tail、M_T2 置首、单次 CAS、abandon 全覆盖、stateDigest 定义、0.80/5% 阈值、Memory source/events、Cleanup parent/refs、soft 独立 flag）；本文件指出的是剩余 2 P0 + 7 P1，不是否定整个方向。**先修 P0-49-1/2 与 P1-49-1/2，再谈独立验证/开工。**

# 设计 28 — v5 规格修订 B：关闭复核 35 的 P0-N1 与残余 P1

时间：2026-12-31 UTC（Round 4）
性质：**规范性修订**。覆盖 `design/22-27` 中与本文冲突的文字；与 `design/27` 同为唯一规范，冲突时以本文为准。对应 `research/35-recheck-33-closure.md`。
状态：实现前规格；复核由 `research/36-recheck-35-closure.md` 跟踪。
**修订 C 覆盖声明**：`design/29-v5-spec-amendments-c.md` 覆盖本文 §2（预算 v3：handoff 自动夹取、去 inputReserve、userQuoteCap/hostCap/modelCap 0.40/0.15/0.45、working_states 四列容量、capacity 独立计数/停机）、§3（quoteDisplayChars=60、perAtom=264、maxAtoms=10、maxHost=5）、§4（字段修正 workingStates.payload_id / retained_item_seqs 解析）、§7（recover txnId 唯一、ledger 不变量）、§9（仅被恢复改写的对象 INVALIDATED；RecordCompactionOutput 终态返回原结果）。冲突处以 design/29 为准。

---

## 0. 关闭清单

- 新 P0-N1（继承 user_quote atom 回显）→ §1。
- P1-N1（user_quote 容量/stateAlloc/summaryMaxOutput 冲突）→ §2。
- P1-N2（maxAtoms/最坏 refs 预算）→ §3。
- P1-N3（estimateProjectionUpperBound 字段级公式）→ §4。
- P1-15（预加载键集/继承 refs 复核/不交错）→ §5。
- P1-12（CommittedView payloadRefs / request/arm meta 结构）→ §6。
- P1-22（内部 txnId/actor_epoch/不变量 #16）→ §7。
- P1-30/P1-N5（所有 job 终态 metrics；recovered_prepared 不增 fail_count）→ §8。
- P1-N4（CommitUnknown 的 Prepare 被恢复作废后的返回）→ §9。
- P1-27/P1-17 漂移、P2 漂移 → §10。

---

## 1. P0-N1：模型输出中的 authority 回显规则（唯一）

- **模型输出中每个 atom 的 `authority` 必须写 `"model"`**（对所有继承的 user_quote/model 和新 atom 一致；模型不得输出 `"user_quote"`/`"host"`；host atoms 不输出）。
- 校验器对**继承 atom** 的不可变比较字段为 `{family, text, refs}`（不含 authority；`status/supersedes/retire` 另按规则）；继承 atom 的最终 `authority` 由宿主**保持 base.authority**（base 是 user_quote → 最终仍 user_quote；base 是 model → 最终 model），不因模型写 "model" 而降级。`supportStatus/provenanceValid` 同样由宿主按 base/规则重建。
- 新 atom：模型写 `authority:"model"`；宿主按 `family ∈ {objective, hardConstraints}` 且 text 与 user_message 的精确 quote 完全相等（且 sourceKind='user'）→ 升级 `user_quote`、supportStatus='supported'；否则保持 model/unknown；新 atom 在 objective/hardConstraints 且不满足 exact quote → E_CONSTRAINT_NOT_QUOTE。
- `retire` 只作用于 base 中 authority='model' 的 atom（base authority 为准）；user_quote 不可 retire/supersede/改状态。
- Prompt 明确写：**每个 atom 必须包含 "authority":"model"（回显继承 user_quote 时也写 model，宿主会自动保留其 user_quote 权威）；不要输出 supportStatus/provenanceValid/host atoms**。
- 测试向量：第 1 次压缩产生 user_quote hardConstraint → 第 2 次模型回显 `authority:"model"`、family/text/refs 相同 → 校验通过且最终快照该 atom authority 仍 user_quote；若改 family/text/refs → E_IMMUTABLE_CHANGED；若模型写 user_quote/host → E_MODEL_FORBIDDEN_FIELD/E_HOST_ATOM_FORBIDDEN。

---

## 2. P1-N1：预算分配 v2（不可退役 base 不被挤压）

> **已由 design/29 §2 修订 C 覆盖**：本节旧公式（inputReserve、userQuoteCap 0.40/0.20/0.40、handoff≤handoffDefault、base 硬阻塞含 total/host、E_OPTIONS）作废。执行以 design/29 §2/§4 为准：handoffDefault/handoffMax 自动夹取；子配额 0.40/0.15/0.45；只硬阻塞不可退役 base（user_quote>cap 或 user_quote+min(host,hostCap)>stateAlloc）；working_states 四列；capacity 独立计数/停机。

### 2.1 归一化（Prepare 冻结到 job.options_json）

```
effectiveWindow = max(1, contextWindow - maxOutput - safetyTokens)
safetyTokens 默认 = max(1024, floor(0.10 * contextWindow))
threshold = floor(effectiveWindow * autoCompactRatio)           // 默认 0.85
handoffTokenBudget 默认 = min(floor(0.30 * effectiveWindow), 12000)  // options 可覆盖，须 ≥ 1024
require: systemPromptTokens + toolSchemaTokens + handoffTokenBudget + 256 <= threshold  else E_OPTIONS

stateAlloc    = floor(0.50 * handoffTokenBudget)
summaryAlloc  = floor(0.12 * handoffTokenBudget)
retainedAlloc = floor(0.25 * handoffTokenBudget)
templateMargin= handoff - stateAlloc - summaryAlloc - retainedAlloc

// stateAlloc 内三类 atom 子配额（不可退役 base 有独立容量）
userQuoteCap = floor(0.40 * stateAlloc)
hostCap      = floor(0.20 * stateAlloc)
modelCap     = stateAlloc - userQuoteCap - hostCap    // 0.40 * stateAlloc
```

- **摘要模型输出上限**：`summaryMaxOutputTokens` 由 options/摘要模型配置给出（默认 `min(summaryContextWindowTokens - inputReserve, summaryModelMaxOutputTokens, 16384)`，其中 summaryContextWindow 缺省主窗口、summaryModelMaxOutputTokens 缺省 16384）。若实际可用摘要输出上限 `availSummaryOut` 小于 `2*stateAlloc + summaryAlloc + 1024` → **返回 E_OPTIONS（不改状态、不建 job、不降级不可退役 base 的 stateAlloc）**。禁止为迁就小输出模型而把 stateAlloc 下调到 base 不可退役部分之下。
- 若 options 明确覆盖 `stateAlloc/summaryAlloc/retainedAlloc/handoff`，必须满足 `stateAlloc+summaryAlloc+retainedAlloc ≤ handoff`、`availSummaryOut ≥ 2*stateAlloc+summaryAlloc+1024`；否则 E_OPTIONS。
- `summaryTokenBudget = summaryAlloc`；`stateTokenBudget = stateAlloc`。

### 2.2 子配额与容量失败（非计次阻塞）

- 校验器：`user_quote atoms 渲染 token ≤ userQuoteCap`、`host atoms 渲染 token ≤ hostCap`、`model atoms 渲染 token ≤ modelCap`、总 state 渲染 ≤ stateAlloc；任一超 → `E_STATE_CAPACITY` / E_OVER_BUDGET。
- **不可退役 base 容量**：在 Prepare 创建 job 前，actor 由 base WorkingState（若存在）计算 `baseUserQuoteTokens`、`baseHostTokens`（按 packet 渲染规则估算；只算 user_quote/host atoms，不含可退役 model 与非必要 refs）；若 `baseUserQuoteTokens > userQuoteCap` 或 `baseHostTokens > hostCap` 或 `baseIrreducible > stateAlloc` → **Prepare 只读返回 `BLOCKED_STATE_CAPACITY`（不建 job、不写 ledger、不计 compact_fail_count、不置 compact_blocked）**；UI 明示需要提高 handoff/窗口、减少/归档约束，或后续显式产品命令移除约束（本版不提供自动移除）。这使 base 容量永不通过“模型重试失败两次”变成永久 compact_blocked。
- **模型候选超容量/超预算**（新增 atom 导致超子配额/`E_OVER_BUDGET`/`E_TOO_LARGE`）：job→failed(error_class='capacity')，attempt→failed_validation；**不递增 compact_fail_count**，保留 compact_requested/force_compact，返回 `CAPACITY_REJECTED{reasons}`；下次 Prepare 可重试（模型/提示改进）。若连续容量失败，UI 可取消；不计入传输失败 blocked。容量失败与真实模型错误（E_JSON/E_REF_*/E_ILLEGAL_* 等）区分：**容量类错误 = {E_OVER_BUDGET, E_STATE_CAPACITY, E_TOO_LARGE}**；其余校验错误按失败计数递增（≥compact_max_attempts → compact_blocked）。
- `maxUserQuoteAtoms` 取消固定上限（删除“8 段”限制）；user_quote 原子数量/分片只受 `userQuoteCap` 与 `maxQuoteChars=480` 约束；长用户消息可拆任意多段连续 verbatim quote；模型/提示必须在预算内表达；base user_quote 超容量走 §2.2 确定性阻塞而非静默截断。`maxAtomTextTokens=120` 仅约束 authority='model' 的 atom text；`maxUserQuoteTokens` 上限 = min(480, userQuoteCap)（单个 user_quote atom text/quote 长度仍受 maxQuoteChars=480；若 userQuoteCap<单个约束所需 → base 容量失败 BLOCKED_STATE_CAPACITY 或候选 E_STATE_CAPACITY）。
- `maxHostAtomsPerFamily` 默认 3，`maxHostAtomsTotal` 默认 6（由 hostCap 推导：`perHostAtomBudget≈200`，clamp(floor(hostCap/200),2,12)），host 退役规则不变；host 超 cap 时新 host facts 按新→旧截断并记 `retiredHostAtoms`（不导致候选失败）。

---

## 3. P1-N2：atom/ref 预算按最坏渲染推导

> **已由 design/29 §3 修订 C 覆盖**：quoteDisplayChars=60（CJK 最坏 60 tokens/ref）；perModelAtomBudget=120+2*60+24=264；modelCap=0.45*stateAlloc → maxAtoms=floor(modelCap/264)（默认10）；host perAtom=164、hostCap=0.15*stateAlloc → maxHostTotal=5/perFamily=2；stateJson+summary+512≤summaryMaxOutputTokens。本文旧 60/9/6 等数值作废。

- WorkingState 在 **handoff packet 渲染** 中的 ref quote 仅显示前 `quoteDisplayChars=120` UTF-16 code units（超出加省略号与 quoteHash 短标识；完整 quote 仍保存在 WorkingState JSON 结构/payload 中）；结构 JSON 用于 stateHash/输出校验。
- 预算度量两个量：
  - `stateRenderTokens = estimateTokens(renderWorkingState(finalSnapshot))`（每 atom 行 + 显示截断的 refs + 固定标签）≤ 子配额与 stateAlloc。
  - `stateJsonTokens = estimateTokens(canonicalJson(finalSnapshot))`；validator 同时要求 `stateJsonTokens + summaryTokens + 512 ≤ summaryMaxOutputTokens`，否则 E_TOO_LARGE（模型可缩短 quote/减少 refs；不静默截断）。
- `maxAtoms` 推导（仅 model atoms，默认来自 modelCap）：`perModelAtomBudget = maxAtomTextTokens(120) + maxRefsPerAtom(2)*(ceil(quoteDisplayChars/2)=60) + overhead(24) ≈ 264`；`maxAtoms = clamp(floor(modelCap / 264), 2, 32)`（stateAlloc=6000 → modelCap=2400 → 9）。`maxRefsPerAtom` 默认 2（options 可降不可升超过最坏预算推导）；`maxHostAtoms*` 见 §2；user_quote 不计入 maxAtoms（受 userQuoteCap）。
- 旧默认 160/6/`约18` 全部作废；设计/24 文本按本节同步。

---

## 4. P1-N3：`estimateProjectionUpperBound` 字段级公式

```
U(textSizeBytes) = ceil(textSizeBytes / 2) + 8      // 文本 est_v1 最坏 0.5 token/byte + 8 结构开销
estimateProjectionUpperBound(view, branch, manifest, pendingInputs, options):
  total = options.systemPromptTokens + options.toolSchemaTokens + 256 /*全局模板/协议余量*/
  if manifest exists:
     // working_state/summary payload 是 inline JSON；用其 UTF-8 sizeBytes 的上界保守估计“渲染 packet”上界
     total += U(payloadMeta(manifest.working_state_id).sizeBytes)
     total += U(payloadMeta(manifest.summary_payload_id).sizeBytes)
     for r in manifest.retainedRefs: total += U(payloadMeta(itemPayload(r)).sizeBytes) + 8
     total += 256   // packet 标签/标题/结构
  covered = manifest ? manifest.covered_through_seq : 0
  for item in branch_items with seq > covered:
     total += U(payloadMeta(item.payload_id).sizeBytes) + 8
  for input in pendingInputs:
     total += U(payloadMeta(input.payload_id).sizeBytes) + 8
  return ceil(total)
```

- 说明：WorkingState/summary payload 的 JSON sizeBytes 上界用于准备阶段估算（可能比渲染 packet 大，触发压缩更早/更保守，可接受）；安装后下一次 Prepare 使用新 manifest payload 的真实 sizeBytes 计算。所有 item 文本（inline/external）用统一 U 上界；图片/二进制不在文本上下文估算范围（v1 若存在图片附件则按 provider 固定估算并另行记录，不在此公式）。
- 所有使用该上界的地方：PrepareSampling 的 estimate/threshold 判定、chooseSafeCut 输入预算（替换 24 §4.1 的公式）、base 不可退役容量估算（用与渲染一致的规则近似，允许保守上界）。`safetyTokens` 已另计入 threshold/window 硬门。

---

## 5. P1-15：预加载键集与继承 refs（唯一）

- **继承 atom 的 refs 不重新验证 quote 文本**：RecordCompactionOutput 只校验 (a) ref.itemId 存在于本 branch 前缀（seq ≤ forkSeq 或本 branch 项），(b) 该 item 的 payload 元数据存在且 storage 可解析（external 文件若已知存在？不预读旧文件；若 payload 行缺失/外部标记缺失 → E_REF_MISSING；已安装引用缺失由 PROJECTION_UNAVAILABLE 只读覆盖）；不要求读取 covered_from 之前的 item 文本。base snapshot stateHash 校验仅需 base working_state payload 文本。
- **新 atom 的 refs**：必须读取文本做精确 quote 校验；新 refs 仅允许指向本次范围 `[covered_from, safeCut]` items。
- **预加载键集**（事务前短只读分页读取、复制纯对象；每页≤500、ResultSet 立即 close）：
  1. base manifest 的 working_state payload 文本 + summary payload 文本；
  2. 本 job `safeCut` 范围 (`covered_from..safeCut`) 的全部 item payload 文本（inline 从 DB 行，external 从文件）；
  3. 全部 seq ≤ safeCut 的 user_message payload 文本（retained 选择使用；可 keyset 分页流式估算，不要求一次性全入内存；若总量超资源上限 4MiB 文本 → BLOCKED_BUDGET）；
  4. host 派生所需 sealed tool_batches/tool_calls/result 元数据（已在 CommittedView，无需读文本；host atom quote 生成需要的 result item 文本已包含在 (2) 若在本范围，或若引用更早 item 则不生成新 host atom）。
- **actor 不交错**：单 actor 一次处理一个命令；预加载在写事务前完成，期间其他命令排队等待（不做交错 reducer/commit）；因此不存在“预加载到写事务之间其他提交”的问题；预加载资源上限超限 → BLOCKED_BUDGET（只读返回，不写 ledger）。effect-gating 命令的延迟由预加载上限（4MiB/分页）约束，记录预加载耗时/字节到 attempt.arm_meta/审计。

---

## 6. P1-12：payloadRefs 视图与 meta 引用结构

- `CommittedView` 新增 `payloadRefs: Map<payloadId, Array<{ownerTable, ownerKey, kind}>>`（由 payload_refs 表加载；GC 用此计算闭包；不变量测试用此找 dangling/未登记引用）。
- `attempts.request_meta_json` / `arm_meta_json` 内的 payload 引用必须使用结构化字段 `payloadRefs: [{payloadId, kind}]`（kind ∈ request/response/reasoning/args/result/full_result/summary/state/candidate/raw_output/other）；reducer 对 attempt 的 INSERT/UPDATE 在同事务登记/更新 `payload_refs(owner_table='attempts', owner_key=attemptId, kind)`。禁止在 meta JSON 中藏匿未登记的 `*PayloadId` 字段；不变量测试递归扫描 meta_json 中任何 `*PayloadId`/`payload_id` 键，必须能在 payload_refs 找到对应行（否则测试失败）。
- `compaction_jobs.candidate_payload_id` / raw output、`items.meta_json`（reasoningPayloadId/toolCalls[].argsPayloadId/fullResultPayloadId）等同样维护 refs；GC 闭包只基于 `payload_refs`。

---

## 7. P1-22：内部事务 txnId 与 actor_epoch 定义

> **修订 C 收口**：recover txnId 唯一 `internal:recover:<epoch>:<seq>`（seq 来自 meta.recover_attempt_seq 递增，事务回滚 seq 不变）；所有 ledger 行 `actor_epoch <= meta.writer_epoch`；init(0)/claim(新 epoch)/recover(当前) 如本文所述。

- **init 事务**：`txnId = 'internal:init:1:<conversationId 派生>'`，`actor_epoch = 0`；初始化写 `meta.writer_epoch='0'`、`meta.schema_version='1'`、根 branch/conversation_state，写 `txn_ledger`（command_type='init', actor_epoch=0）+ event；`PRAGMA user_version=1`。
- 打开/恢复时的 **claim 事务**：先读当前 `writer_epoch=E`，在一个事务内 `UPDATE meta writer_epoch=E+1`；`txnId='internal:claim:'+ (E+1)`（确定性），`actor_epoch=E+1`，写 ledger/event。此后的业务/恢复命令 actor_epoch=E+1。
- **recover 事务**：`txnId='internal:recover:'+epoch`（同 epoch 若崩溃重试同 txnId？恢复事务若未提交，下次重试同 epoch 同 txnId 可以；若已提交，第二次 sweep actions 空不写行）或 `internal:recover:<epoch>:<attempt_count>`；规范：每次 RecoverStore 尝试使用 `internal:recover:<epoch>:<seq>`，seq 从 meta.recover_attempt_seq 递增；若事务提交失败回滚，seq 未变，重试同 txnId 幂等。actor_epoch=epoch。
- 不变量 #16 修订：**存在的主流 ledger 行 actor_epoch ≤ 当前 meta.writer_epoch；当前命令信封 actorEpoch == meta.writer_epoch；历史行保留其当时 epoch，不要求等于当前值**。init 行 actor_epoch=0；claim 行=新 epoch；recover/业务行=当前 epoch。branches.epoch 仍为不可变常量 1（仅 schema 兼容）。

---

## 8. P1-30 / P1-N5：所有 job 终态 metrics 与恢复 prepared 不计次

- **所有 compaction_jobs 终态**（installed、failed、cancelled、stale）必须在同一事务写入 `metrics_json`：`{before:{projectedPromptTokens, breakdown, coveredFromSeq, coveredThroughSeq, newRangeItemCounts}, after:{...或 null 若未安装}, savedEstimatedTokens (仅 installed; pending 单列不计入), retained:[...]或null, droppedRetainedCandidates, summarizedItemCount, workingState:{...}或null, summaryModel, usage, costMicros, durationMs, retryCount: job.fail_count_before, installed:bool, errorClass, reason, manifestId?}`；失败/取消/恢复的 after 与 saved 不伪造（null 或 unchanged 标注）；每次失败 attempt 的 usage 仍在 attempt 行，job.metrics 汇总最后一次/累计尝试（若多次 attempt 不在同一 job；本版一 job 一 attempt，retry 是新 job）。
- 具体命令补齐写入：
  - `FailAttempt`（compaction）→ job state='failed', error_class, metrics_json（before+error+installed=false+retryCount），finished。
  - `CancelRun`/`CancelCompaction` 取消 running job → job state='cancelled', metrics_json（before+reason='cancelled', installed=false），finished。
  - `RecordCompactionOutput` invalid/stale/installed → 已写 metrics。
  - `RecoverStore` job → 写 metrics（error_class='recovered_prepared'/'recovered_summary_unknown'/'recovered'）。
- **RecoverStore 的 prepared（未发送）compaction**：attempt→cancelled_pre_send（或 failed_pre_send error_class='recovered_prepared'）；job→failed error_class='recovered_prepared'；**不递增 `CS.compact_fail_count`、不置 compact_blocked**（从未发送，不是模型/传输失败）；保留 compact_requested/force_compact 以便下次重试。compaction `armed`→delivery_unknown（job failed error_class='recovered_summary_unknown'；是否计次：按传输失败计次，达到上限置 compact_blocked；flags 保留）。turn prepared→failed_pre_send 不涉及 fail_count；turn armed→delivery_unknown 阻塞。
- 容量类错误（§2.2）job→failed error_class='capacity'，**不递增 fail_count**；metrics 写 errorClass。
- `FailAttempt` for compaction unknown/response pre_send：pre_send（prepared/armed）→ failed_pre_send，job failed error_class='transport_pre_send'，fail_count++? 若 prepared 的 pre_send 是构造/预算失败（非发送），不计次？区分：`failureClass='pre_send'` 且旧 state='prepared' → 不计次（job failed error_class='arm_pre_send'）；旧 state='armed' 的 pre_send 计次。为简化：`arm_failed`/`prepared` 不计次，`armed` 失败计次。写入规范。

---

## 9. P1-N4：CommitUnknown 后结果重建的作废规则

> **已由 design/29 §5 修订 C 覆盖**：以 `postDigest = sha256(canonicalJson(affectedStateAfter))` 判定；digest 相同返回原结果（含 RecordCompactionOutput installed/failed_validation/stale），不同（被 RecoverStore 改写，包括 active_run_id/call states）→ INVALIDATED。旧“简单规则（attempt 非 prepared/armed 一律 INVALIDATED）”作废。

- CommitUnknown → 重开→claim epoch→RecoverStore→查 txn_ledger。若 txn 已提交但其业务对象被本次恢复作废（attempt 因 recovery 变为 failed_pre_send/cancelled_pre_send/delivery_unknown/rejected；job 变为 failed/cancelled/stale；batch/call 变为 aborted/unknown/sealed），**不得从陈旧 attempt/job 重建 REQUEST_PLAN/SummaryPromptSpec**；返回 `{committed:true, recovered:true, invalidated:true, outcome:'RECOVERED_REQUIRES_NEW_RUN'|'RECOVERED_INVALIDATED', effects:[]}`；orchestrator 重新评估：如需继续，新 BeginRun/Prepare 生成新 attempt/job（prepared 未发送则安全重建；armed 已转 delivery_unknown 必须用户 Resolve）。
- 只有恢复后业务状态仍有效且未终态的对象（如 AcceptInput 已提交但未涉及执行；已 installed 的 manifest 仍有效；仍在 running 且 attempt 仍 prepared/armed 的 job——但 recover 会把 running job 都失败，故通常无）才允许按 §1.4 重建只读结果。简单规则：PrepareSampling/RecordCompactionOutput 的 txn 若其 attempt 在恢复后不在 prepared/armed，禁止重建计划；返回 INVALIDATED。

---

## 10. 漂移修正（P1-27/P1-17 与 P2）

- design/24 §2.3 旧句“输出缺 host id→E_BASE_ATOM_DROPPED”删除；host atoms 不输出（design/28 §1）。
- design/23 §4.8 ResolveDeliveryUnknown：幂等最先（attempt 已 abandoned 且 resolution 相同 → replayed, effects=[]；不同 → 独立审计 txn + ALREADY_RESOLVED）；不再拼接 error_message，note 只写 event。
- design/24 数值同步：§3.2 step2 默认 maxAtomTextTokens=120、maxRefsPerAtom=2（非 160/6）；§3.1 raw 输出上限采用 design/28 §2（summaryMaxOutput 由 options 归一化，不再写 min(4096,...)）；§4.3 quote 渲染明确按 design/28 §3（显示前 120 UTF-16 code unit + 省略标记，完整 quote 存结构 JSON）；§5.1 触发比较统一 `>`；§6 metrics before/after 计入 pending 但 saved 不计 pending（单列 pendingInputsTokens），去掉问号；§8 未决项更新。
- design/25：阈值比较统一 `>`；删除校准 TODO 句式，指向 cal_v1；§7 缺省 summary 模型回退主模型并写 summaryProfile。
- design/22 §8.2 问号删除；§5.3 手动清 flag 条件明确 `active_run IS NULL`；§6.1/§11/§12.3 以 design/27/28 为准；§12.3 tool budget 按 `min(8000,0.15*effectiveWindow)` 且 full 一律 external。
- design/27 与 DDL 对齐：`compaction_jobs.options_json` 无 DEFAULT '{}'（Prepare 必须写完整值）；`prompt_version/prompt_hash` Prepare 写入（NOT NULL；非空）；`gc_runs.state` 枚举 `in_progress|committed`（默认 in_progress 或由命令显式写）；prompt 明确每 atom 必须含 `"authority":"model"`（§1）。
- design/23 §4.1 AcceptInput 输入不传 `inputId?`（id 由 txnId 派生），删除 inputId 可选参数；`inputs.client_message_id` 幂等返回复用既有 inputId。
- `tailKeepTokens` 从 options 删除（死参数）；`stateDigest`/manifest 版本等按 design/27 §5.5。

---

## 11. 新增回归向量（宿主模型必须包含）

1. user_quote 继承：第 1 次压缩产生 user_quote → 第 2 次模型回显 authority=model 成功且最终 authority 仍 user_quote；错误回显/缺 refs 拒绝。
2. 长约束容量：handoff=12000、summaryMaxOutput=4096 → options E_OPTIONS（不建 job、不改状态）；可用输出足够下 300-token 约束连续 3 次压缩保留；base user_quote 超 userQuoteCap → Prepare 返回 BLOCKED_STATE_CAPACITY（不写 ledger、不计次、不设 compact_blocked）；模型候选超容量 → job failed(error_class='capacity') 且 compact_fail_count 不变。
3. 最坏 atom 预算：stateAlloc=6000 下 maxAtoms=9（modelCap 2400/264）；每 atom text 120 + 2 refs×120显示 + overhead 渲染 ≤264；构造 9 atoms 占满、加 1 atom 拒绝；quote 显示截断但完整 quote 存 JSON 且 stateJsonTokens+summary≤summaryMaxOutput。
4. `estimateProjectionUpperBound` 字段级单测：manifest 有/无、external/inline、pending、retained、suffix；与真实渲染 token 比较始终 ≥（随机 fuzz 1000 例）。
5. 预加载：继承 atom ref 指向 covered_from 之前 item（external 不读）→ 不报 E_REF_MISSING；新 atom ref 指向该范围外 → E_REF_ITEM_INVALID；base working_state/summary 文本缺失 → 只读错误。
6. payloadRefs：request_meta/arm_meta 内 payloadRefs 登记；sealed batch args/reasoning/full result 均被 GC 根保护；删除孤儿后无 dangling；meta 内未登记 *PayloadId 被不变量测试发现。
7. 内部 txn：init actor_epoch=0、claim epoch=1、recover/业务=当前；不变量允许历史 ≤ 当前；重复 claim 新 epoch 递增。
8. job metrics：故障/取消/恢复/容量失败/迟到/stale/installed 全部终态有 metrics 必填字段；recovered_prepared 不计 fail_count。
9. CommitUnknown 已提交 Prepare 被恢复作废 → 返回 INVALIDATED/RECOVERED_REQUIRES_NEW_RUN，不新建/重建 request plan；重新 BeginRun→Prepare 新 attempt。
10. 设计漂移检查脚本（可选）：搜索关键数值/字符串不一致（160/6、0.65/0.7、≥ threshold、summary_delivery_unknown）必须为空。

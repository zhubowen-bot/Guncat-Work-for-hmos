# 设计 29 — v5 规格修订 C：关闭复核 37 的 P1-A..H

时间：2026-12-31 UTC（Round 5）
性质：**规范性修订（最高优先）**。覆盖 design/22-28 中冲突文字。对应 `research/37-recheck-35-closure.md`。
状态：实现前规格；清完可进入宿主可执行模型。

---

## 1. P1-A：options 校验拆分为 Turn 与 Compaction，两套规则

- **Turn 采样（不压缩）**：不做 handoff-fit 校验。Prepare 只做：
  - `effectiveWindow = contextWindow - maxOutput - safetyTokens`；`threshold = floor(effectiveWindow * autoCompactRatio)`；
  - `estimate = estimateProjectionUpperBound(...)`（§5）；只有 `estimate > threshold`（或 force_compact）且 active_run 非空才进入 needsCompact；否则普通 turn 物化+建 attempt 不要求 handoff 预算适配。
  - 发送硬门在 Arm：`actualEstimatedPromptTokens + maxOutput + safetyTokens <= contextWindow`。
  - `systemPromptTokens/toolSchemaTokens` 过大导致 estimate>threshold 且无法压缩 → 正常返回 BLOCKED_BUDGET（不是 E_OPTIONS）。
- **Compaction（needsCompact 且将建 job）**：才做 compaction options 归一化与 E_OPTIONS 校验（§2）。`compact_blocked`/`capacity_blocked` 判定在进入 compaction 分支前。
- 因此小窗口/大 tool schema 的普通采样不会因 handoff 推导被 E_OPTIONS 误伤。

---

## 2. 预算 v3（P1-D/P1-N1）

### 2.1 Compaction options 归一化（仅在 needsCompact 分支）

```
effectiveWindow = max(1, contextWindow - maxOutput - safetyTokens); safetyTokens 默认 max(1024, floor(0.10*contextWindow))
threshold = floor(effectiveWindow * autoCompactRatio)   // 默认 0.85
// 摘要模型输出可用上限（不再引用未定义的 inputReserve）
summaryModelMaxOutput = options.summaryModelMaxOutputTokens ?? 16384
summaryContextWindow = options.summaryContextWindowTokens ?? contextWindow
availSummaryOut = options.summaryMaxOutputTokens ?? min(summaryModelMaxOutput, floor(0.50 * summaryContextWindow), 32768)
require availSummaryOut <= min(summaryModelMaxOutput, floor(0.50*summaryContextWindow), 32768)
// handoff 可配置范围：允许 options 在 [1024, handoffMax] 内提高
handoffMax = min(floor(0.45*effectiveWindow), 24000,
                 floor((availSummaryOut - 1024) / 1.12),
                 threshold - systemPromptTokens - toolSchemaTokens - 256)
handoffDefault = min(floor(0.30*effectiveWindow), 12000, handoffMax)
if handoffMax < 1024 -> E_OPTIONS_COMPACTION (只影响压缩分支，不阻塞 turn)
handoff = options.handoffTokenBudget ?? handoffDefault
require 1024 <= handoff <= handoffMax
// 向下取整后复验：若 2*stateAlloc+summaryAlloc+1024 > availSummaryOut 或 system+tools+handoff+256 > threshold，
// 则 handoff-- 直到满足；若 <1024 -> E_OPTIONS_COMPACTION
stateAlloc = floor(0.50 * handoff); summaryAlloc = floor(0.12 * handoff); retainedAlloc = floor(0.25 * handoff)
templateMargin = handoff - stateAlloc - summaryAlloc - retainedAlloc
userQuoteCap = floor(0.40 * stateAlloc); hostCap = floor(0.15 * stateAlloc); modelCap = stateAlloc - userQuoteCap - hostCap
summaryMaxOutputTokens = availSummaryOut
require 2*stateAlloc + summaryAlloc + 1024 <= summaryMaxOutputTokens
require systemPromptTokens + toolSchemaTokens + handoff + 256 <= threshold
```

- 产品容量明文：默认 handoff≤12000、stateAlloc≤6000 下 `userQuoteCap`≤2400 tokens；options 可把 handoff 提高到 handoffMax（1M 窗口/32k 摘要输出时最大 stateAlloc=12000→userQuoteCap=4800；小窗口/小输出模型时 handoffMax 较小）。永久 user_quote 约束总量超过 `userQuoteCap` 时，Prepare 返回确定性 `BLOCKED_STATE_CAPACITY`（不建 job/不写 ledger/不计次/不置 compact_blocked），UI 明确提示“提高 handoff（在 handoffMax 内）/换更大窗口或输出模型/回滚归档会话”；v1 不自动移除用户约束。此上限是显式产品约束（非隐藏死锁）。
- 摘要模型小输出（如 4096）：`handoffDefault` 自动夹到 `(4096-1024)/1.12=2742`，对应 stateAlloc=1371、summaryMaxOutput=4096，无需 E_OPTIONS 开局失败；若用户显式传过大 handoff 才 E_OPTIONS_COMPACTION。
- `summaryMaxOutputTokens` 与 chooseSafeCut 无循环依赖：它只由摘要模型/上下文/16384 上限决定；chooseSafeCut 用 `promptInputEstimate + summaryMaxOutputTokens <= summaryContextWindowTokens` 求可行 cut。

### 2.2 容量检查的可实现路径（P1-B）

- `working_states` 新增列（安装时由 validator 计算并写入；§4.13 step1 INSERT 必须显式写四列，不得依赖 DEFAULT 0）：`user_quote_tokens`、`host_tokens`、`model_tokens`、`total_tokens`（均为 packet 渲染口径的 token）。
- Prepare 的 base 容量检查只读 base manifest → working_states 行的这四列（无需 payload 文本、无需预加载）：
  - **只硬阻塞不可退役 base**：若 `user_quote_tokens > userQuoteCap` 或 `user_quote_tokens + min(host_tokens, hostCap) > stateAlloc` → 只读返回 `BLOCKED_STATE_CAPACITY`（不建 job、不写 ledger、不计任何 fail_count、不置 blocked；保留 flags）。`host_tokens > hostCap` 由宿主退役、`model_tokens > modelCap` 由模型 retire 在 validator 处理，不在此硬阻塞（避免换小 handoff 时 model/host 可退役却被永久阻塞）。
  - 否则正常建 job；base 四列用于 baseSnapshot 渲染估算/审计。
- 若 base manifest 指向的 working_states 行缺失 → 只读 PROJECTION_UNAVAILABLE 错误（不继续压缩）。

### 2.3 容量失败独立计数与自动停机（P1-C）

- `conversation_state` 新增列：`capacity_fail_count INTEGER NOT NULL DEFAULT 0`、`capacity_blocked INTEGER NOT NULL DEFAULT 0`（CHECK 0/1）。
- 候选容量类错误 `{E_OVER_BUDGET,E_STATE_CAPACITY,E_TOO_LARGE}` → job failed error_class='capacity'、attempt failed_validation、metrics 记录；`capacity_fail_count = job.capacity_fail_before + 1`（job 在 Prepare 时记录 capacity_fail_before）；若 `>= meta.capacity_max_attempts`（默认 2，options 可设 1..5）→ `capacity_blocked=1`；**不递增 compact_fail_count、不置 compact_blocked**；保留 compact_requested/force_compact；返回 `CAPACITY_REJECTED`。
- **Prepare 在 `capacity_blocked=1` 时**（needsCompact 分支）返回只读 `BLOCKED_CAPACITY_RETRY_NEEDED`（不建 job、不写 ledger），不自动重试。
- **`RequestCompaction {mode:'retry'}`** 清 `compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0` 并设 compact_requested=1（需要无 running job/无 prepared/armed compaction attempt）。`RollbackTo` 清全部 flags/counts。
- **orchestrator 规则**：收到 `CAPACITY_REJECTED` 或 `BLOCKED_CAPACITY_RETRY_NEEDED` 不得自动再调用 Prepare 建新 job；必须等待用户显式 RetryCompaction/修改 options（handoff/模型）或取消。收到 `P1-C` 成本可审计。
- 运行成功安装 manifest → `capacity_fail_count=0, capacity_blocked=0`（capacity 计数清空）；transport/validation 失败只动 compact_fail_count。

### 2.4 长约束完整性（P1-D）

- 保留“不强制覆盖整条消息”的诚实边界，但加强 prompt 与 UI：prompt 要求“a long user message that states hard constraints should be split into consecutive verbatim user_quote atoms covering all constraint sentences; if budget cannot fit, output no partial hardConstraint silently—report in findings and keep the original message retained if possible”。validator 无法判定语义完整性（如实记录，不声称自动保证）；`retained` 优先整条保留被 user_quote 引用的最新用户消息，放不下时截断但显式标记。硬约束总量超容量走 §2.2 确定性阻塞而不是静默截断。

---

## 3. P1-E：refs 最坏预算（quote 显示 60 code unit）

- `quoteDisplayChars = 60`（handoff packet 渲染只显示 quote 前 60 UTF-16 code units + 省略/短 hash；完整 quote ≤480 仍存 WorkingState JSON 结构）。
- 最坏 ref 渲染 tokens = 60（CJK 1 token/code unit）→ `perModelAtomBudget = maxAtomTextTokens(120) + maxRefsPerAtom(2)*60 + overhead(24) = 264`；`maxAtoms = clamp(floor(modelCap / 264), 2, 32)`；stateAlloc=6000 → modelCap=2700 → maxAtoms=10。
- host：`maxHostAtomTextTokens=80`、`maxHostRefsPerAtom=1` → `perHostAtomBudget = 80+60+24 = 164`；`maxHostAtomsTotal = clamp(floor(hostCap/164), 2, 12)`（hostCap=900 → 5）；`maxHostAtomsPerFamily = max(1, floor(maxHostAtomsTotal/2))`（→2）。
- `maxRefsPerAtom` 默认 2（options 只能降低）；`stateJsonTokens + summaryTokens + 512 <= summaryMaxOutputTokens` 仍为独立硬门（完整 quote≤480 chars 最坏 CJK 480 tokens/ref，模型需缩短 quote/减少 refs 或受 E_TOO_LARGE 不计次容量路径）；prompt 明确说明：引用显示截断 60 显示、完整 quote 计入输出 JSON 预算，长引用应尽量短或由 user_quote 专门保存。

---

## 4. P1-F：`estimateProjectionUpperBound` 修正字段

以 design/28 §4 公式为准，修正两处解析：
- `manifest.working_state_id` 是 `working_states.id`；取文本/尺寸必须 `workingStates.get(manifest.working_state_id).payload_id` → `payloadMeta(payload_id).sizeBytes`。若行缺失 → 返回 0 并置 projectionMissing 标志（实际 Prepare 走 PROJECTION_UNAVAILABLE 只读错误，不静默低估）。
- `manifest.retained_item_seqs_json` 是数组对象 `{seq,itemId,truncated,keptTokens,originalTokens}`（或 seq）；解析：`branchItems[branchId]` 的 seq → itemId → `items[itemId].payload_id` → payloadMeta → U(sizeBytes)；若 seq/item 不存在 → 同上只读错误。
- 其余字段：suffix items seq>covered 的 item payload；pending 输入 payload；`systemPromptTokens + toolSchemaTokens + 256` 全局余量；每项 +8 开销；`U(bytes)=ceil(bytes/2)+8`。
- 所有 uses（Prepare estimate、chooseSafeCut 输入预算、base 容量估算的保守上界）统一调用该函数；24 §5.1 旧 `estimateProjection` 描述作废。

---

## 5. P1-G：CommitUnknown 作废判定（只限被恢复改写的对象）

- 每个 committed txn 的 `txn_ledger.result_json` 小信封记录 `{ok, code, ids..., postDigest}`；`postDigest = sha256Hex(canonicalJson(affectedStateAfter))`，按命令类型冻结 `affected_digest_v1`：至少含 `{state_version, active_run_id, run_generation}`；attempt 命令含 attempt(id,state,wire_hash,response_hash,response_payload_id,resolution)；job 命令含 job(id,state,candidate_payload_id,error_class)+manifest(id,seq,covered_through_seq,working_state_id)；batch/call 命令含 batch(id,state)+本事务触达 calls 的 {batchId,callId:state,result_hash}；input/rollback 含对应行关键状态。
- CommitUnknown → 重开→claim epoch→RecoverStore→查 ledger；用同一 `affected_digest_v1` 从恢复后视图重算 `currentDigest`：
  - **完全相同** → 返回该业务结果（可从 committed 行确定性重建大对象；例如 AcceptInput 仍 accepted；RecordCompactionOutput installed/failed_validation/rejected(stale) 终态 RecoverStore 不改写 → 返回 installed/reasons/stale 原结果，不误报 INVALIDATED）；effects=[]。
  - **不同（被恢复改写）** → 返回 `{committed:true,recovered:true,invalidated:true,outcome:'RECOVERED_REQUIRES_NEW_RUN'|'RECOVERED_INVALIDATED',effects:[]}`；不重建陈旧 REQUEST_PLAN/SummaryPromptSpec；orchestrator 依据恢复后视图决定是否新 BeginRun/Prepare/Resolve。例：BeginRun 提交后恢复清 active_run_id → digest 不同→INVALIDATED（不得当 run 仍 active）；BeginToolExecution 提交后恢复把 call 置 aborted/unknown（batch 仍 open）→ callStates 不同→INVALIDATED（不得执行已判 unknown 工具）；Prepare/SendArmed 变 failed_pre_send/delivery_unknown → INVALIDATED。
- 回归向量：BeginRun CommitUnknown→INVALIDATED 且不视为 active；BeginToolExecution CommitUnknown→call 已 aborted/unknown、INVALIDATED 且不执行工具；RecordCompactionOutput installed/failed_validation/stale CommitUnknown→返回原终态结果。

---

## 6. P1-H：跨文件漂移清理清单（本轮一并修）

- design/24：
  - §3.3 错误码表加入 `E_STATE_CAPACITY`、`E_OPTIONS_COMPACTION`、`E_TOO_LARGE` 已含。
  - §3.4 prompt：明确每个 atom 必须含 `"authority":"model"`（回显 user_quote 也写 model）；不要输出 supportStatus/provenanceValid/verified/host atoms；limits 样例更新为 maxAtoms 10、maxRefsPerAtom 2、maxAtomTextTokens 120、maxUserQuoteTokens 480、maxHostAtomsPerFamily 2、maxHostAtomsTotal 5、quoteDisplayChars 60。
  - §2.3 删旧句“输出中缺 host id→E_BASE_ATOM_DROPPED”。
  - §4.1/§4.2 预算改用 design/29 §2/§4（删除 tailKeepTokens 旧句与 design/27 旧公式）；继承 refs 统一 ≤safeCut/共享前缀（旧文件若 external 不预读）。
  - §4.3 明确 quote 渲染 60 code unit + 省略/短 hash，完整 quote 存结构 JSON（删除问句）。
  - §5.1 更新为 design/29 §2/§4 公式；`estimateTokens` 按 Unicode code point；删除旧 `estimateProjection` 段落改用 `estimateProjectionUpperBound`；外部上界引用 U。
  - §6 before/after：pending 单列 `pendingInputsTokens`，saved 只比较 manifest 覆盖部分（不含 pending）；删除问号。
  - §8 未决项 3/4 删除/更新（maxAtoms 已冻结、summary 默认已冻结）。
- design/23：`meta` 新增 `recover_attempt_seq`、`capacity_max_attempts`；`conversation_state` 增 capacity_fail_count/capacity_blocked；`working_states` 增 user_quote_tokens/host_tokens/model_tokens/total_tokens 列；`gc_runs.state` 枚举 in_progress|committed；§5.1 init writer_epoch=0（claim 后=1）；§6#16 改为历史 ledger actor_epoch ≤ 当前 meta.writer_epoch、当前信封 == 当前；§4.4 更新为 design/29 §1-§2 规则（不再引旧 design/27 estimateTokens）；§4.13 引 design/29 §2-§4；§1.3/§1.4 内部 txn 定义按 design/28 §7（唯一 recover txnId `internal:recover:<epoch>:<seq>`）。
- design/22：§8.2 删除“不阻塞常规采样？”问号（明确不阻塞）；§5.3 手动清 flag 条件 `active_run IS NULL`；§6.1/§11/§12.3 按 27/28/29 更新（FailAttempt prepared pre_send、arm_meta、CommitUnknown 先恢复、spill 缺失只读、tool budget 公式）。
- design/25：§1 `>` threshold、request_meta 加 payloadRefs 字段、删除 TODO 句式、§7#4 标记已冻结（design/29 §2.1）。
- design/28 自身：§7 recover txnId 唯一 `internal:recover:<epoch>:<seq>`（seq 来自 meta.recover_attempt_seq 递增；事务回滚 seq 不变），ledger 不变量“所有 ledger 行 actor_epoch ≤ 当前 meta.writer_epoch”；§2.1 删除 inputReserve 引用（由 29 覆盖）；§2.2 引用 working_states 四列（29 §2.2）。

---

## 7. 漂移检索脚本（实现时必须跑；本轮人工/ grep 已跑）

搜索 design/22-28 + design/24/25 中以下旧串必须为空（除历史说明/标注作废语境）：
`summary_delivery_unknown`、`maxAtoms:160`、`maxRefsPerAtom.*6`、`maxHostAtomsPerFamily=6`、`maxHostAtomsTotal=12`、`0.65`、`0.7`（旧 state budget）、`≥ threshold`、`含 pending 输入?`、`前80`、`design/27 §3.3 为准`、`estimateProjection(`（旧函数名）、`maxSummaryTokens`、`inputReserve`（除说明已删除）。

## 8. 新增宿主模型回归（Round 5 之后）

1. P1-A：context=8192/maxOut=2048/safety=1024, system 1500+tools 1200 → 普通 turn Prepare 成功（不 E_OPTIONS）；handoff fit 仅在 needsCompact 时检查。
2. P1-B：working_states 四列写入；Prepare base 容量检查不读文本；base 超 cap → BLOCKED_STATE_CAPACITY 不写 ledger/不计次/不 blocked。
3. P1-C：连续 2 次容量失败 → capacity_blocked=1，Prepare 返回 BLOCKED_CAPACITY_RETRY_NEEDED；RetryCompaction 清计数后成功；orchestrator 不自动重试。
4. P1-D：handoff 默认夹取小输出模型（4096 → 2742）；userQuoteCap/容量阻塞 UI 路径。
5. P1-E：CJK ref 最坏 60 tokens；maxAtoms 10（stateAlloc6000）；10 atoms 满 +1 拒绝不超 modelCap；host maxHostTotal 5。
6. P1-F：estimateProjectionUpperBound 用 workingStates.payload_id 与 retained_item_seqs 解析；fuzz ≥ 实际渲染 token。
7. P1-G：RecordCompactionOutput committed installed/failed_validation/stale 经 CommitUnknown 重建返回原结果；Prepare 被恢复改状态 → INVALIDATED。
8. P1-H：漂移 grep 空；prompt/limits/错误码同步。

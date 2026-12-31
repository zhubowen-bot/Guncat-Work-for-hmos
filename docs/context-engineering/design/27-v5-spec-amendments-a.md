# 设计 27 — v5 规格修订 A：关闭 research/33 的 P0 与冻结前 P1

时间：2026-12-31 UTC（Round 3）
性质：**规范性修订**。自本文件起，`design/22-26` 中与本文冲突的文字以本文为准；本文件不取代它们的其余内容，而是给出唯一规范。对应 `research/33-adversarial-v5-schema-review.md` 的 P0/P1。
状态：实现前规格；关闭复核见 `research/34-review-33-disposition.md`。仍未授权写 ArkTS 内核。

---

## 0. 效力与关闭范围

- 关闭：P0-1、P0-2、P0-3、P0-4、P0-5。
- 关闭（规范文字/DDL）：P1-1..P1-22、P1-23..P1-36 中被本文明确处理者；P2 多数登记为延后但冻结接口/措辞者见 §8。
- 任何实现/测试以本文 + design/22-26 为准；冲突时以本文为准。行号漂移不影响语义。

---

## 1. 命令信封、幂等与 effects（P0-1、P1-6/7/16/17/22/36）

### 1.1 命令信封（全部命令统一）

```
CommandEnvelope {
  txnId: string,        // 调用方/actor 生成，重试必须复用同一 txnId
  actorEpoch: number,   // 当前 writer epoch；actor 在进入 reduce 前校验 == meta.writer_epoch
  type: CommandType,
  payload: object       // 调用方输入；不含 actor 注入字段
}
```

- **Epoch fencing**：actor 对**每个**命令（含 UI/BeginRun/AcceptInput/Cancel/Rollback/回调型）比较 `actorEpoch == meta.writer_epoch`；不等返回 `STALE_EPOCH`（不写业务行；可写独立审计事务，effects=[]）。内部启动命令（init/claim/recover）由 actor 自己用当前 epoch 构造。
- **持久 ID 派生**：所有 reducer 生成的持久 id 必须是 txnId 的确定性函数：`id(prefix,index) = prefix + '_' + sha256Hex(txnId + ':' + prefix + ':' + index).slice(0,24)`；`attemptId/requestId/itemId/branchId/jobId/manifestId/batchId/workingStateId/recoveryId/gcRunId` 均如此。`nowMs` 仅审计，不参与 ID/排序/hash。重试同 txnId → 同 ID（actor 不引入随机数/时钟）。
- **payload_hash**：`sha256Hex(canonicalJson({type, payload}))`；**排除 txnId、actorEpoch、nowMs、派生 id**。重试同 txnId 必须携带相同 type/payload；不同 payload → `TXN_CONFLICT`。

### 1.2 事务执行与幂等检查顺序（Actor）

1. 打开 `createTransaction(IMMEDIATE)`；在事务内用 `tx.querySql` 查 `txn_ledger WHERE txn_id=?`（立即读完并 close ResultSet）。
   - 命中且 payload_hash 相同 → `rollback()`（**不写任何行、不递增 state_version、不写 events**），返回 `{result: storedResult, replayed:true, effects:[]}`；对 `PrepareSampling`/`RecordCompactionJob` 等需要返回大对象的命令，storedResult 只保存小信封（见 1.4），actor 从 committed view/job/attempt 行**确定性重建**返回对象（不新建 attempt）。
   - 命中且 hash 不同 → rollback；以**独立审计事务**（`txnId='audit:'+oldTxnId+':'+new txnId` 派生；写 txn_ledger+event；effects=[]）记录冲突并将 store 置只读/告警内存态；返回 `TXN_CONFLICT`。
2. 未命中 → 纯同步 reduce（基于 committed view + actorCtx）：
   - **业务幂等检查必须最先做**（在状态前置/阻塞检查之前）：命中同业务键同内容 → 返回 `{result: existing, replayed:true, effects:[]}`，**不写 txn_ledger/events、不递增 state_version、不写业务行**；同业务键不同内容 → 返回 CONFLICT（见 1.3），业务事务 rollback；是否写独立审计事务由 policy 决定（冲突审计 txn，effects=[]）。
3. 通过检查：执行 sqlOps + INSERT txn_ledger（commit_seq 自增）+ events + `conversation_state.state_version++` CAS；`commit()`。
4. Committed → 应用视图、返回 `{result, replayed:false, effects}`；effects 每条 `{effectId: txnId + ':' + idx, ...}`，dispatcher 在进程内按 effectId 去重（崩溃/重开内存去重丢失不重放；外部效果的 at-most-once 靠意图+recovery+发送守卫）。
5. Commit 异常/未知 → 见 §2（先恢复 sweep，绝不从 ledger 重放 effects）。
6. `state_version` 只在真正写业务状态且新增 ledger 的提交中递增；只读返回（NO_WORK/BLOCKED_*）、幂等重放、冲突拒绝不递增。

### 1.3 幂等键与比较域（回执/业务键）

| 命令 | 业务幂等键 | 命中行为 |
| --- | --- | --- |
| AcceptInput | `(clientMessageId)` | 同 payload_hash → 返回原 inputId（replayed）；不同 → CLIENT_MESSAGE_CONFLICT（独立审计 txn） |
| CompleteAttempt | `(attemptId, responseHash)` | attempt completed 且 response_hash 相同 → 返回原结果（replayed,effects=[]）；不同 → RESPONSE_CONFLICT（审计 txn）；attempt 非 armed 且非 completed → late_response 审计 txn，返回 LATE_RESPONSE（effects=[]） |
| FailAttempt | `(attemptId, failureClass, errorClass, errorCode, contextOverflow)` | attempt 已终态且签名相同 → replayed；不同签名 → LATE/CONFLICT 审计 txn，不改状态 |
| RecordToolResult | `(batchId, callId, resultHash)` | call 已 completed/aborted（**即使 batch 已 sealed**）且 result_hash 相同 → replayed；不同 → RESULT_CONFLICT 审计 txn；否则 batch 必须 open 且 call executing |
| ResolveToolOutcome | `(batchId, callId, outcome, resultHash)` | call 已 resolved_by=user 且同 outcome/resultHash → replayed；不同 → ALREADY_RESOLVED 审计 txn |
| ResolveDeliveryUnknown | `(attemptId, action)` | attempt abandoned 且 resolution 相同 → replayed；已 abandoned 但不同 resolution → ALREADY_RESOLVED（审计 txn） |
| RecordCompactionOutput | `(attemptId, responseHash)`，responseHash 必须 = sha256Hex(rawOutputPayload 的文本/字节)（命令强制提供；缺失/不符 → INVALID） | attempt 已 completed 且同 hash、或 failed_validation 且同 hash、或 rejected/stale 且记录同 hash → 返回该次结果（replayed）；**幂等检查在 job.state 检查之前**；不同 → CONFLICT 审计 |
| RecordCompactionJob 相关 | 同 txnId 重放 | 按 1.2 只读返回 |
| SendArmed | 无业务幂等键（每 attempt 仅一次 prepared→armed）；同 txnId 重放按 1.2；新 txnId 对已 armed 同 hash → **replayed 返回，effects=[]**（仅首次 committed transition 派发 SendRequest）；已 armed 不同 hash → ARMED_CONFLICT 审计 |

- **所有冲突/迟到/非法回执的审计写入必须在业务事务 rollback 之后另开独立审计事务**（写 txn_ledger + events；不递增 state_version；不改业务表；effects=[]）；不得“同事务写 event 再 rollback”。
- 每次业务状态真正改变的提交才产生 effects；**任何 replayed/幂等/审计返回 effects=[]**。`SendRequest` 只在首次 committed 的 `prepared→armed` transition 的 effects 中；`StartToolCalls` 只在首次 committed 的 CompleteAttempt（含 calls）的 effects 中。负对照测试必须断言发送/启动计数=1。

### 1.4 txn_ledger.result_json 与重建

- `result_json` 只存**小信封**（≤4KiB）：`{ok, code, attemptId?, jobId?, branchId?, inputId?, manifestId?, replayedStatus?, counts...}`；不得存 HistoryProjection/SummaryPromptSpec/完整 packet/items。
- `PrepareSampling` 的结果重建：从 `txn_ledger` 记录的 `attemptId`/`jobId` 读取 committed attempt/job/branch/manifest，按 `design/24` 渲染 `HistoryProjection` 或 `SummaryPromptSpec`（纯函数、同 committed view）；不新建 attempt/job、不写行。
- `events.payload_json` 与 `validation_json` 单条上限 16KiB（超出将原因/明细截断到 16KiB 并注明 truncated；业务原始 payload 另存 payload 表/引用，不把大文本塞 event）。`txn_ledger.result_json` 同样 ≤4KiB（超出只存 code+ids）。

---

## 2. CommitUnknown 与恢复顺序（P0-2、P1-23、P1-31）

任何 `commit()` 抛错/超时/句柄失效/14800014/14800015/14800011/14800024/14800048：

1. 冻结 actor 队列与所有新写/发送/工具/GC；置内存 `uncertain`（不派发任何 effects）。
2. 丢弃疑似连接/句柄；重新打开 store；抢占新 `writer_epoch`（递增并提交，写 claim 审计）；**立即执行 RecoverStore**（§4.17）——在任何业务查询/发送/工具之前。
3. 现在用 `txn_ledger` 只回答“该 txnId 是否已提交（存在同 payload_hash 即 committed；有 hash 冲突→只读告警）”，并重新加载/应用恢复后的 committed view；返回调用方 `{committed:bool, recovered:true, effects:[]}`。
4. **禁止从 txn_ledger 重放任何外部 effects**（新增 INV-C6）。调用方/orchestrator 依据恢复后的 committed 状态决定后续：
   - SendArmed 若已提交：RecoverStore 已把 armed→delivery_unknown；不发送；等待用户 Resolve。
   - CompleteAttempt 若已提交：RecoverStore 看到 open batch 的 pending calls→aborted→automatic seal；不启动工具。
   - BeginToolExecution 若已提交：executing calls 已按只读→aborted/非只读→unknown；不执行工具。
   - Prepare/RecordCompactionOutput 等只改状态：以恢复后状态为准，按 §1.4 重建结果给调用方。
5. 若 store 无法打开/完整性检查失败/校验器发现不变量破坏 → `storage_error/readonly`，不自动删库重建。

**prepared 未发送的安全重建链（P1-23）**：经 RecoverStore 或 `CancelRun`/`FailAttempt(pre_send)` 后，prepared→failed_pre_send/cancelled_pre_send，active_run=null，已物化输入仍在 head/user_message；新 `BeginRun`（hasWork 满足）→ 新 `PrepareSampling`（若 pending 输入再一并物化）→ 新 attemptId/requestId（同 head/投影语义，旧 attempt 永不复用）→ `SendArmed` → 发送；`delivered_seq` 不变。新 Prepare 会按 INV-M1 合并期间新到的 accepted 输入。

**恢复不被 CHECK/约束中断**：attempts 合法状态集合固定为 design/23 DDL 的 11 个值（`prepared, armed, completed, failed_pre_send, failed_response, delivery_unknown, cancelled_pre_send, cancelled_unknown, abandoned, failed_validation, rejected`）；**不存在 `summary_delivery_unknown`**；compaction unknown 一律 `delivery_unknown`/`cancelled_unknown` + `kind='compaction'` + error_class 区分。RecoverStore 的每一步只写合法枚举。

---

## 3. WorkingState 活性、权威与预算（P0-3、P0-4、P0-5、P1-10/14/15/26/27/28/34/35）

### 3.1 权威与生命周期

- **非宿主 atom**（authority ∈ {user_quote, model}）：模型输出 `atoms` 必须包含所有未被 `retire` 的 base 非宿主 atom（逐字不可变字段一致）；`retire: [{id, reason}]` 仅可退役 base 中 `authority='model'` 的 atom（不能退役 user_quote）；退役 id 与 reason 记录在 manifest metrics `retiredModelAtoms`，不进入新快照预算。未列出的 base 非宿主 atom 缺失 → E_BASE_ATOM_DROPPED。状态转换（resolved/superseded）同前，user_quote 不可改状态/退役/被 supersede。
- **宿主 atom**（authority='host'）：由宿主拥有，**模型不得输出/修改/删除**（模型输出若出现 authority='host' 或 id 以 `host:` 开头 → E_HOST_ATOM_FORBIDDEN）。校验器自动继承 base host atoms，合并本次新派生 host atoms，并运行**宿主侧确定性退役/取代规则**：
  - 每个 family 的 host atom 上限 `maxHostAtomsPerFamily`（默认 6）与总上限 `maxHostAtomsTotal`（默认 12），由 stateAlloc 推导（见 3.3）；按 `sourceItemSeq` 新→旧保留，超出者退役（记录 `retiredHostAtoms: [{id,reason}]` 于 manifest metrics）；
  - 同 subject 的新 verification host atom 取代旧 host atom（旧标 superseded 或退役，记审计）；
  - 模型不能拒绝 host 退役；宿主退役是安装校验/合并的一部分，不要求模型回显。
- **hardConstraints/objective 权威**：只允许 `user_quote`（text===某 user_message 精确子串 quote，宿主升级）或 `host` 派生。新 atom 在 hardConstraints/objective 非 exact user quote → E_CONSTRAINT_NOT_QUOTE；模型提议放 findings/decisions。**不存在 model-authority 的 hardConstraints**（删除先前“继承 model-authority hardConstraints”例外；若旧数据存在，v1 视为不合法并被拒绝或迁移为 findings——首版不存在旧数据）。objective/hardConstraints 可拆成多条逐字 user_quote atom（同一输入、多段连续 quote）。
- **长度限制分离（P0-4）**：`maxAtomTextTokens`（默认 120）仅约束 `authority='model'` 新 atom 的 text；`user_quote` atom 的 text 与 quote 长度受 `maxUserQuoteTokens`（默认 480，独立）与 `maxQuoteChars`（默认 480 UTF-16 code unit）约束，不受 maxAtomTextTokens 限制。长用户约束（如 300 tokens）可作为一条 user_quote atom（≤480 tokens）进入 hardConstraints 并在快照中永远保留；超过 480 字符/480 tokens 的用户消息可拆为多条连续 verbatim user_quote atom（每段 ≤ 限制；校验只要求每段是精确子串；不要求覆盖全文）。`retained` 选择优先包含被 user_quote 引用的用户消息（若放得下则整条不截断；放不下则该消息的精确约束仍由 WorkingState atom 原文保存，retained 可跳过/截断并显式记录）。
- **availability（P1-10）**：v5 第一版**不做 WorkingState availability 降级/退役**。所有被任何已安装 manifest（working_state/summary/retained）引用的 payload 是永久根，GC 永不删除；若 external 文件缺失/行缺失 → `PROJECTION_UNAVAILABLE` 只读恢复（不静默降级、不尝试继续压缩），因此不存在“继承 atom 引用失效锁死校验”的候选问题。design/22 §9.2 的 availability 降级/INV-W3 降级条款在 v1 降级为：availability 仅在投影读校验时判定，missing → 只读错误；待未来实现真降级时再引入独立表与事务。`verifications` 仍只由 host 产生，可被 host 新事实取代/退役。

### 3.2 模型输出契约（唯一版本，取代 22 §8.2 的旧简述）

```json
{
  "schemaVersion": 1,
  "atoms": [ /* 非宿主 atom：所有未 retire 的继承 user_quote/model atom 原样 + 新增 model/user_quote 候选 */ ],
  "retire": [ {"id": "a_old", "reason": "resolved and superseded by ..."} ],
  "summary": "可选，≤ summaryTokenBudget 的模型交接叙述"
}
```

- 顶层只允许 `schemaVersion, atoms, retire, summary`；其余字段（含 supportStatus/provenanceValid/provenance/verified/availability/createdVersion/updatedVersion/sourceEventId/authority='host'）一律 E_MODEL_FORBIDDEN_FIELD/E_UNKNOWN_FIELD。
- `atoms` 中 `authority` 必须为 `"model"`（模型提交值）；宿主按 3.1 对 objective/hardConstraints 升级为 user_quote。model atom 的 `supportStatus` 由宿主设 `unknown`、`provenanceValid` 由宿主算。
- `refs` 校验、quote 精确子串、UTF-16 规则见 3.5。
- 校验后的最终快照（WorkingState）= 校验后的非宿主 atoms（排除 retire） + 宿主合并/退役后的 host atoms；宿主写入 `branchId/createdByJobId/baseStateId/version/hostFactsVersion` 与每个 atom 的 `supportStatus/provenanceValid/createdVersion/updatedVersion`，再计算 stateHash。

### 3.3 预算联动与活性（P0-3、P0-5）

在 `PrepareSampling` 归一化 options 时一次性推导并**写入 job.options_json**（validator 只读 job.options_json，不信任调用方重传）：

```
effectiveWindow = max(1, contextWindowTokens - maxOutputTokens - safetyTokens)
safetyTokens 默认 = max(1024, floor(0.10 * contextWindowTokens))  // options 可覆盖，≥0
threshold = floor(effectiveWindow * autoCompactRatio)             // 默认 0.85
handoffTokenBudget 默认 = min(floor(0.30 * effectiveWindow), 12000)
// 校验：systemPromptTokens + toolSchemaTokens + handoffTokenBudget + 256 <= threshold，且 handoff ≥ 1024；
// 否则 E_OPTIONS（不改状态/不压缩，UI 提示配置）。
stateAlloc     = floor(0.50 * handoffTokenBudget)
summaryAlloc   = floor(0.12 * handoffTokenBudget)
retainedAlloc  = floor(0.25 * handoffTokenBudget)
templateMargin = handoffTokenBudget - stateAlloc - summaryAlloc - retainedAlloc   // ~13%
```

- `stateTokenBudget = stateAlloc`（**统一 0.50**，删除 0.65/0.7 两版）；`summaryTokenBudget = summaryAlloc`（不再 min 400 独立截断；由预算推导，可用 options 覆盖但总和 ≤ handoff）。
- `maxAtomTextTokens` 默认 120（仅 model atom）；`maxUserQuoteTokens` 默认 min(480, max(160, floor(stateAlloc*0.20)))? 固定默认 480（若 stateAlloc < 480 则 E_OPTIONS 由 options 调小）；`maxQuoteChars` 480；`maxRefsPerAtom` 3；`maxAtoms` 默认 `clamp(floor(stateAlloc / (maxAtomTextTokens + maxRefsPerAtom*80 + 24)), 6, 48)`（80 tokens/ref 渲染预算近似）；`maxUserQuoteAtoms` 默认 8（宿主可直接从 user message 拆段生成，不依赖模型输出？——v1 仍由模型输出 quote 段，但上限独立，不挤占 model atoms 的 per-atom 预算：user_quote atoms 渲染预算按实际 text 计入 state 实际大小，state 总预算仍是硬门）。
- `maxHostAtomsPerFamily` 默认 6，`maxHostAtomsTotal` 默认 12；host atoms 渲染计入 stateAlloc 实际大小。
- `summaryMaxOutputTokens` 默认 = clamp(ceil(stateAlloc*2.0) + summaryAlloc + 1024, 4096, 16384)，同时必须 ≤ summaryModel 的 maxOutput 与 `summaryContextWindowTokens - (chooseSafeCut 允许的输入预算)`；若推导值超过摘要模型上限 → E_OPTIONS（或按 available output 调低 stateAlloc 后重算，规范：在 options 归一化阶段用 summaryMaxOutput 反推 stateAlloc 上限：`stateAlloc <= floor((summaryMaxOutputTokens - summaryAlloc - 1024)/2.0)`，取二者较小值；并记录）。
- **`chooseSafeCut` 输入预算**：`promptInputEstimate + summaryMaxOutputTokens ≤ summaryContextWindowTokens`；promptInputEstimate 用**保守上界**：baseState 渲染/序列化估算 + 新范围每个 item 的 token 上界 `estimatePayloadUpperBound(meta) = ceil(sizeBytes/2)+8`（文本 UTF-8 字节数证明：est_v1 最坏 0.5 token/字节，故上界成立；inline/external 均用此上界，Prepare 无需读文本）。若 baseState 缺失（首次压缩）按 0；若选不到 fit → NO_CUT_FIT/BLOCKED_BUDGET。
- **校验顺序与 retained 预算重算**（P0-5）：
  1. 校验 atoms/retire/summary、合并 host atoms/退役；
  2. 计算渲染后的 `stateRenderTokens = estimateTokens(renderWorkingState(finalSnapshot))`，必须 ≤ stateAlloc，否则 E_OVER_BUDGET；`summaryTokens = estimateTokens(summaryText)` ≤ summaryAlloc，否则 E_OVER_BUDGET；同时 raw candidate 估算 ≤ summaryMaxOutputTokens，否则 E_TOO_LARGE；
  3. 计算模板标签/固定开销 `templateTokens = estimateTokens(renderPacketTemplateEmpty)`（实测渲染空 packet 的标签）≤ templateMargin；
  4. `retainedRemaining = handoffTokenBudget - stateRenderTokens - summaryTokens - templateTokens`（≥0，否则 E_OVER_BUDGET）；**用 retainedRemaining 作为预算** 运行 `selectRetainedSeqs(view, branch, safeCut, finalSnapshot, retainedRemaining)`（需求/引用中的 user_quote 优先；最新优先；整条不截断优先；最新单条超预算时头尾保留+显式 truncated 标记；被 user_quote 引用的消息若整条放不下则跳过/截断但 atom 仍保原文；`retainedAlloc` 只是上界，`min(retainedAlloc, retainedRemaining)` 作预算——剩余 >retainedAlloc 也不会超出总 handoff，因为最终 gate 会校验实际）。
  5. 渲染最终 packet；`estimateTokens(packetText) ≤ handoffTokenBudget`（最终 gate）；超限 → E_OVER_BUDGET（理论上分配构造已避免；作为断言）。
- **活性保证**：默认参数下，stateAlloc 与 maxAtoms/summaryMaxOutput 联动（§3.3 公式），host/model atoms 有退役/retire 路径，因此长会话不因 atom 只增不减必然失败；长用户硬约束由独立 `maxUserQuoteTokens` + user_quote 永久保留（不可 retire/supersede）保证。测试向量见 research/33 §7 第 3/4/5 项。

### 3.4 继承与不变量修订（P1-11、P1-24）

- Rollback 继承 manifest（covered_through_seq ≤ forkSeq）合法：新 branch.current_manifest_id 可指向祖先/父 branch 的 manifest；`manifests.branch_id` 表示 origin，不要求等于 current branch。`manifests.parent_manifest_id` 与 `working_states.parent_state_id` 可指向祖先 branch 的行；in 新 branch 安装时 version = parent.version+1（`UNIQUE(branch_id,version)` 仅保证新 branch 行唯一）。INV-K3 改为：parent 链沿 lineage（同 lineage_id 的祖先/父 branch）且 covered 严格递增；不要求 parent 在同一 branch_id。
- 继承快照的 atoms/refs（含 user_quote/verifications）仅在其 refs 指向 `fork_seq` 以内共享前缀 item 时保持有效（item identity 与内容一致）；fork 之后的事实/attempt/tool batch/evidence 不继承；旧 branch 的 attempts/tool batches 只作审计，不参与新 branch 投递证明。修改 22 §14.2“旧证据/verification 只作审计”措辞为“不继承 forkSeq 之后的证据/verification；共享前缀内的引用随快照保留”。
- **archived branch 受控可变**：archived branch 只允许由 seal/ResolveToolOutcome/RecoverStore 追加属于其 open tool batch 的 tool_result（及其确定性 aborted 结果）；其它命令（Prepare/CompleteAttempt/Append）禁止作用于 archived branch；前缀 1..fork_seq 不可变；head_seq/version 可因封口增长；UI/缓存须订阅 seal 事件；GC 根按当前 head 取。design/22 §14.2“只读归档”措辞按此改写（除封闭 open batch 外不可写）。

### 3.5 UTF-16 / 引用 / 预加载（P1-15、P1-34）

- 所有字符串长度/offset 以 **UTF-16 code unit** 为单位；`offset` 为 `payload text.indexOf(quote)` 的 code unit 偏移（首个匹配，精确子串）。
- 输入文本必须为 well-formed UTF-16（拒绝 lone surrogate：`E_SCHEMA`）；JSON.parse 后比较；`quoteHash = sha256Hex(utf8(quote))`。
- `estimateTokens` 按 Unicode code point（`for (const ch of text)`）遍历；代理对算一个码点（emoji 属“其他符号”0.5/码点，其 UTF-8 4 字节→ sizeBytes 上界仍保守）。
- prompt 中注明“quote 必须从解码后的 text 字段逐字复制，不得复制 JSON 转义形式”。
- **validator 预加载**：RecordCompactionOutput 的 reducer 进入前，actor 在**短只读事务/分页 keyset**中读取并复制为纯对象：当前 range 全部 item payload 文本（inline 从 DB 行、external 从文件；键集合 = base manifest working_state/summary payload + `safeCut` 范围 item payload 文本 + 全部 seq≤safeCut 的 user_message 文本 + host 派生所需 sealed tool batch/call 元数据）；ResultSet 每页≤500/立即 close；预加载期间 actor 不交错命令（单 actor 串行，其他命令排队，effect-gating 写仍优先于大预加载排队），预加载耗时/字节写审计；超资源上限（默认 4MiB 文本，可由 options 覆盖）→ BLOCKED_BUDGET（不部分校验）。所有 inline 文本也从同一快照读取；缺失 external → E_REF_MISSING（但 v1 对已安装引用缺失走 PROJECTION_UNAVAILABLE 只读路径，不尝试新压缩）。
- `estimateTokens` 只覆盖内核文本，不覆盖协议 wire（JSON 转义/同角色合并/tool schema 序列化）；wire 差异由 safetyTokens + Arm 实际估算兜底。

---

## 4. PrepareSampling 归一化与压缩状态机（P1-1/2/3/4/5/8/9/19/25）

### 4.1 PrepareSampling 伪代码（唯一规范）

```
pre: status active; no running compaction job; no pending/armed/unknown turn attempt  // 阻塞谓词
     HasUnresolvedTurnDelivery := exists(kind='turn', state IN ('prepared','armed','delivery_unknown','cancelled_unknown'))
     NoOpenWork := exists(tool_batches.state='open') OR exists(tool_calls.state IN ('pending','executing','unknown'))
     require !HasUnresolvedTurnDelivery(blockers: prepared/armed/delivery_unknown/cancelled_unknown) && !NoOpenWork

if compact_blocked == 1: return BLOCKED_COMPACTION_FAILED (readonly return, no ledger)

normalize options -> limits/budgets/profiles (E_OPTIONS if invalid; record meta.compaction_max_attempts)
estimate = estimateProjectionUpperBound(view, branch, manifest, pendingInputs, options) // 使用 sizeBytes 上界
threshold = floor(effectiveWindow * autoCompactRatio)
needsCompact = (compact_requested==1) OR (active_run!=null AND (force_compact==1 OR estimate > threshold))

if needsCompact:
   safeCut = chooseSafeCut(...)   // 使用上界输入预算
   if safeCut exists:
       create job(options_json=normalized limits/profile/prompt_version/prompt_hash, base..., covered..., attempt prepared)
       return COMPACTION_REQUIRED (small ledger result + rebuild prompt/projection)
   else:
       if compact_requested==1 AND active_run==null AND force_compact==0 AND estimate <= threshold:
            clear compact_requested (write txn + event compaction_noop); return NO_WORK
       return BLOCKED_BUDGET  // keep flags; no ledger/state_version change (readonly return)
else:
   if active_run==null:
       if compact_requested==1: clear flag (write txn + event); return NO_WORK  // only reachable if estimate<=threshold
       return NO_WORK (readonly)
   if no work (head not user_message/tool_result AND pending empty): return NO_WORK (readonly)
   materialize ALL pending inputs + append + create turn attempt prepared (request_meta_json = modelProfile/budgets/estimate...)
   return REQUEST_PLAN (ledger result small = attemptId; projection rebuilt)
```

- 触发比较统一用 `>`（`estimate > threshold`）；等于阈值不触发自动压缩（manual/force 除外）。
- `compact_blocked=1` 时 manual RequestCompaction 返回 BLOCKED_COMPACTION_FAILED（需显式 `mode='retry'`；retry pre：无 running job、无 prepared/armed compaction attempt → 清 blocked/fail_count/设 compact_requested）。running job 期间 retry 拒绝。
- 阻塞谓词统一：`HasUnresolvedTurnDelivery = turn attempt state in (prepared, armed, delivery_unknown, cancelled_unknown)`；BeginRun/Prepare/不变量 #6 全部引用它。**compaction kind 的 delivery_unknown/cancelled_unknown 不阻塞**（仅审计债务，可随时 Resolve；不阻止新 compaction job）。
- `chooseSafeCut` / `selectRetained` 文本读取：Prepare 只用元数据上界（无需读文本）；实际 Validate 预加载见 3.5；arm 前 orchestrator 构造 summary prompt 后实测估算，超摘要窗口 → `FailAttempt(failureClass='pre_send', attemptId)`（见 4.2）。

### 4.2 FailAttempt 放宽与压缩 arm 前失败

- `FailAttempt` pre：
  - `failureClass='pre_send'`：允许 `state IN ('prepared','armed')`（prepared 原本未发送，确定未发）→ failed_pre_send；对 turn 清 active_run；对 compaction：job→failed、fail_count++/blocked 规则、**保留 compact_requested/force_compact**（可由下次 Prepare 重试，不是取消用户请求）。
  - `failureClass='response'/'unknown'`：要求 `state='armed'`。
  - 幂等签名见 §1.3；重复/冲突走审计 txn。
- Arm 预算硬门：按 attempt.kind 选择 modelProfile：turn 用 request_meta_json.modelProfile；compaction 用 request_meta_json.summaryProfile（Prepare 写入）与 summaryContextWindowTokens/summaryMaxOutputTokens。`actualEstimatedPromptTokens + maxOutput + safety <= window` 不满足 → 拒绝 `ARM_BUDGET_EXCEEDED`，attempt 保持 prepared；orchestrator 调 `FailAttempt(pre_send)`（或重新 Prepare/压缩）而不是发送。
- **RecordCompactionOutput 失败/成功同一事务**：pre 先做幂等检查（§1.3）→ 再校验 `job.state='running' && job.attempt_id=attemptId && attempt.kind='compaction'`；attempt 必须 armed（prepared → NOT_ARMED 审计；terminal → LATE_RESPONSE 审计）；base CAS、validator、安装/失败写入全部在同一写事务内完成（纯同步校验；预加载在事务前，见 3.5）。`candidate` 只由 reducer 解析 `rawOutputPayload`（允许剥离一层 ```json 围栏，记录 normalization）；命令不得传已解析 candidateJson 代替 raw。
- 所有终态（installed/failed_validation/stale/late）统一保存 raw output payload（受大小上限/GC）并写 attempt.response_payload_id/response_hash；stale 路径更新 attempt=rejected + job=stale + response 字段；失败路径 job.metrics_json 记录 before/after/retryCount/失败原因/installed=false。
- `compaction_jobs` 新增列：`options_json TEXT NOT NULL`（归一化 limits/budgets/summary profile/promptVersion/promptHash/policyVersion）、`metrics_json TEXT`（Prepare 写 before，终态补齐；含 before/after estimates（同一投影范围；pending 单列且不计入 saved 分子）、retained/dropped、retryCount=job.fail_count_before、summary model/usage/cost/duration、installed）、`prompt_version TEXT NOT NULL`, `prompt_hash TEXT NOT NULL`；`attempt_id UNIQUE`。
- `attempts` 新增列：`arm_meta_json TEXT`（Arm 写入，含 promptVersion/promptHash/actualEstimatedPromptTokens/actualBodyBytes/prefixFingerprint/usageExtra）；`request_meta_json` 保持 Prepare 写入的 modelProfile/budgets/safeCut/coverage；**Arm SQL 只更新 arm_meta_json，绝不覆盖 request_meta_json**。
- **Compaction unknown 不阻塞**：`CancelCompaction`/`FailAttempt`/恢复将 compaction armed → cancelled_unknown/delivery_unknown（kind=compaction），job 终态 failed/cancelled；Prepare/BeginRun 只被 kind='turn' 的 unknown 阻塞。ResolveDeliveryUnknown 可任何时刻处理；不影响新 job。

### 4.3 CancelRun / CancelCompaction / RequestCompaction 规范

- `CancelRun` pre：`active_run != null OR exists(turn attempt state IN (prepared,armed)) OR exists(compaction_jobs.state='running')`；处理：turn prepared/armed、任何 running compaction job（job→cancelled，其 attempt prepared→cancelled_pre_send/armed→cancelled_unknown）、所有 open tool batch 的 pending/executing 映射；清 active_run、compact_requested、force_compact；**不动 compact_blocked/fail_count**。若 active_run 非空要求清后 active_run=null；CAS 含 `active_run_id IS NULL OR active_run_id=:attempt.run_id`（或按 pre 分支断言）。
- `CancelCompaction {jobId}`：仅取消该 running job（同样 attempt→cancelled_*，job→cancelled），清 compact_requested/force_compact（若该 job 由 manual/overflow 触发）；不清 compact_blocked/fail_count。
- `RollbackTo`：在单事务内取消活跃 run/任何 running job/open tool batch（等价 CancelRun 语义）+ 归档旧 branch + 创建新 branch（row-by-row 复制 `branch_items` 1..forkSeq，逐条 INSERT；用同一事务 `querySql SELECT COUNT(*) FROM branch_items WHERE branch_id=newId` 校验 == forkSeq）+ 继承 manifest + 清 compact flags/blocked/fail_count + run_generation++。合法 fork 边界不变。归档 branch 例外见 3.4。

---

## 5. GC/审计/初始化/SQL 修订（P1-12/13/20/21/24/29/30/P2 关键）

### 5.1 显式 payload 引用表（P1-12）

新增 DDL：
```sql
CREATE TABLE payload_refs (
  payload_id TEXT NOT NULL,
  owner_table TEXT NOT NULL,   -- items|inputs|tool_calls|attempts|compaction_jobs|manifests|working_states|payloads
  owner_key TEXT NOT NULL,     -- row id / composite key 字符串
  kind TEXT NOT NULL,          -- payload|reasoning|args|result|full_result|summary|state|candidate|raw_output|preview|external
  PRIMARY KEY (payload_id, owner_table, owner_key, kind)
);
CREATE INDEX idx_payload_refs_owner ON payload_refs(owner_table, owner_key);
```
- 任何写入/更新引用 payload 的业务行必须在**同一事务**插入对应 payload_refs 行；任何删除/替换 owner 行（仅 GC/擦除/显式更新）同事务删除 refs。reducer 负责生成；不变量测试扫描所有 `*_payload_id` 列与 meta_json 内 payload 引用（reasoningPayloadId、toolCalls[].argsPayloadId、toolResult.fullResultPayloadId）必须能找到 payload_refs 行，杜绝漏根。
- GC 根集合：所有未退役 owner 行引用的 payload 及其 refs；working_states/manifests/items/jobs/attempts 按 retention class 决定 owner 是否保留。v1：所有历史 items、manifests/working_states、attempts（含失败/未知）、tool_calls（含 sealed batch args/full result）、accepted/materialized inputs、running/terminal jobs 审计对象默认保留；可回收 = refs 为零的 payload（orphan candidates/cancelled input 未物化等）与 policy 明确退役的 temporary；不得删除任何有 refs 的 payload。
- `gc_runs` 写入前先算最终集合（先校验后写）；不变量/测试断言无 dangling refs；删除 payload 后 `payload_refs` 对应行已空；blob_files pending_delete→deleted。

### 5.2 保留策略与 512MB（P1-13）

- v5 第一版显式策略：**历史/审计行不自动删除**；GC 只清孤儿/临时 payload 与 explicit policy。会话 DB 与 WAL 设可配置软上限 `quotaBytes`（默认 e.g. 256MB/session，由 registry/options 记录；测试可调小）；`RunGc` 报告 DB+WAL+SHM+blob+backups 字节；超过软上限或 WAL error 14800047 → 进入 `storage_pressure`（由 `EnterStoragePressure`/`ClearStoragePressure` 内部命令设置/清除 status，写 events；status='storage_pressure' 时 AcceptInput/Prepare 返回 STORAGE_PRESSURE，Cancel/Rollback/Resolve/GC/导出仍允许）。不静默裁证据。归档/导出后退役路径为后续版本（本版明确“不自动删历史；超限阻塞并提示导出/新会话”），真机需验证 512MB WAL/数据库尺寸。
- `status` 转移：active ↔ storage_pressure（内部命令）；readonly 由 actor 内存/storage_error 处理（DB 损坏时不一定可写 status；UI 从错误态显示）；`uncertain` 仅内存态不入枚举。

### 5.3 初始化幂等与 SQL 细节（P1-20/21/P2-7/9/11）

- 打开 store：读 `PRAGMA user_version` 与 `sqlite_master` 表集合（querySql count）：
  - 无任何表且 user_version=0 → 初始化：逐条 `execute` 每个 `CREATE TABLE IF NOT EXISTS`/`CREATE INDEX IF NOT EXISTS`（单条 DDL 不支持多语句），种子 meta/根 branch/conversation_state（INSERT 前检查 meta 为空），写 init txn_ledger+event，`execute('PRAGMA user_version = 1')`，commit。若平台 DDL-in-tx 不可用（T16 失败）→ 两阶段：逐条 DDL 各自提交后写 seed+user_version；崩溃留下的半初始化由下方三态处理。
  - 表全部存在且 user_version∈{0,1}：若 user_version=0 且 seed 完整 → 补写 user_version=1 + meta schema_version；若 seed 为空 → seed；若 seed 半损坏 → 只读 `SCHEMA_PARTIAL`。
  - 表部分存在/user_version>1/表集合不齐 → 只读错误（不 CREATE、不重建、不修复）。
  - `meta.schema_version` 与 `PRAGMA user_version` 不一致 → 只读 `SCHEMA_MISMATCH`；启动以 user_version 为主。
- `execute('INSERT ...')` 返回 rowid/-1 不作 changes；CAS 用 UPDATE/DELETE 返回 changes；批量/逐条 INSERT 的行数用同事务 `querySql SELECT COUNT(*)`（读完 close）或逐条 `execute` 后由不变量校验；`IN (...)` 分块 ≤200 且空列表跳过；`MarkBlobDeleted` 逐条/分块；`payload_refs` 维护后 GC 删除逐条参数化。
- 事务内一致性读用 `tx.querySql`，在 commit 前读完并 close；事务外 store.querySql 不参与 CAS。
- `txn_ledger` 幂等查询在事务内 `querySql`（§1.2）；`CommittedView` 不缓存 ledger 明细（只缓存 lastCommitSeq/state_version），重开从 DB 读。
- 所有 events 行同事务有 ledger 行（init/claim/recover/audit txn 均写 ledger）；冲突审计 txn 也有 ledger。
- `inputs.accepted_seq` 加 UNIQUE；`attempts.response_id` 加唯一索引/防重投（见 DDL 增补）；`manifests.covered_through_seq CHECK >=1`。

### 5.4 DDL 增补（对 design/23 的精确追加）

```sql
ALTER TABLE attempts ADD COLUMN arm_meta_json TEXT;           -- Arm 元数据，不覆盖 request_meta_json
ALTER TABLE compaction_jobs ADD COLUMN options_json TEXT NOT NULL DEFAULT '{}'; -- Prepare 固化 limits/budgets/profile/prompt
ALTER TABLE compaction_jobs ADD COLUMN metrics_json TEXT;      -- 所有终态记录 before/after/retryCount/usage/cost/installed/reason
ALTER TABLE compaction_jobs ADD COLUMN prompt_version TEXT;
ALTER TABLE compaction_jobs ADD COLUMN prompt_hash TEXT;
CREATE UNIQUE INDEX idx_jobs_attempt_unique ON compaction_jobs(attempt_id);
ALTER TABLE recovery_runs ADD COLUMN finished_at INTEGER;
ALTER TABLE recovery_runs ADD COLUMN actor_epoch INTEGER;
ALTER TABLE gc_runs ADD COLUMN state TEXT NOT NULL DEFAULT 'completed';
ALTER TABLE gc_runs ADD COLUMN completed_at INTEGER;
ALTER TABLE manifests ...  -- covered_through_seq CHECK (>=1)（新库 DDL 直接写；旧库迁移需重建表或仅应用校验）
ALTER TABLE inputs ... UNIQUE(accepted_seq)
CREATE UNIQUE INDEX idx_attempts_response_unique ON attempts(response_id) WHERE response_id IS NOT NULL;
CREATE INDEX idx_attempts_job ON attempts(job_id);
CREATE TABLE payload_refs (...); -- 见 5.1
-- 所有 DDL 逐条 execute；迁移以新 schema_version=2 处理（v5 尚未部署，直接新库 DDL 可合并）
```
（v5 从未部署 → 实现时把上述列直接并入新库 DDL，不真正执行 ALTER；ALTER 仅作当前文档差异说明。）

### 5.5 其他冻结措辞

- `inputs.kind` 枚举：`'user' | 'system_context'`；物化 item.meta_json 的 `sourceKind` = input.kind（`user_quote` 升级只接受 sourceKind='user' 且 item.kind=user_message）。
- `tool_result` meta：`status=call.state (completed|aborted)` + `resolvedBy`；不存在 `user_confirmed` 状态。
- `branches.epoch`：v5 中为不可变常量 1（保留列但 fencing 由 writer_epoch + 命令 actorEpoch 负责；rollback 新 branch 新行 epoch=1）。
- `run_generation`：仅展示/审计，归属由 active_run_id + attemptId/runId 校验；attempts 增加 `run_generation` 可选列可不加；BeginRun 每次新 runId。
- `status` 见 5.2。
- `recovery_runs.actions_json` schema：`[{kind:'attempt'|'tool_call'|'job'|'batch', id, before, after, reason}]`，上限 16KiB（超出摘要计数）；actions=[] 时不写 recovery_runs（二次启动空 sweep 不产生行；仅写 event 也无）。
- `stateDigest` 规范公开（design/23 §5.3 的 stateDigest()）：`sha256Hex(canonicalJson({state_version, activeBranch, branches:{id:{head_seq,version,state,current_manifest_id,delivered_seq}}, attempts:{id:{state,kind,response_hash}}, inputs:{id:state}, jobs:{id:state}, batches:{id:state,calls:{callId:state}}, manifests:{id:{seq,branch_id,covered_through_seq,working_state_id}}, payloadCount, lastCommitSeq}))`；payload 文本不参与，仅元数据/状态；版本 `state_digest_v1`。
- `attempts.provider/model`: compaction attempt 使用 summaryModel/summaryProvider；缺省回退主模型（Prepare 归一化时确定并写入 summaryProfile，不得为 null）。summaryContextWindowTokens 缺省=contextWindowTokens；summaryMaxOutputTokens 由 §3.3 推导。
- 工具内联预算：`toolInlineTokenBudget = min(8000, floor(0.15 * effectiveWindow))`；超预算截断 head/tail（各半，留出截断标记估算）+ full payload 一律 external（不进内联行）；截断标记字数计入预算。
- `RetryCompaction`：`RequestCompaction {mode:'manual'|'retry'}`；manual 在 blocked 时返回 BLOCKED_COMPACTION_FAILED；retry 需无 running job/无 prepared/armed compaction attempt。
- `FailAttempt` 对 turn prepared 也允许 pre_send（见 4.2）；对 compaction 同。
- `SendArmed`/`CompleteAttempt`/`RecordToolResult`/`FailAttempt`/`RecordCompactionOutput`/`Resolve*` 命令全部带 `actorEpoch` 信封并校验（§1.1）。

---

## 6. 待复核 / 延后事项

- 本文件关闭 research/33 的 P0-1..5 与 P1 中列入 §1-§5 的项；复核由 `research/34-review-33-disposition.md` 对照 33 的 finding 逐条验证；未关闭项（P2 中明确延后者：摘要算法向量、分页实现细节、prompt/estimator版本常量表、pricing 分项、catalog owner 与备份恢复入口、truncated预览等）登记在 §7，不阻塞宿主模型第一版，但实现时必须保留接口/测试占位。
- 宿主模型第一版必须实现的测试向量：research/33 §7 的 14 条 + 本文新增：重复 SendArmed/CompleteAttempt/RecordToolResult/RecordCompactionOutput 幂等 effects=[]；CommitUnknown 注入恢复不重放 effects；40 atoms/host 退役/long constraint/maxAtoms 联动；PrepareSampling 决策表全分支；CancelRun 空闲 job；archived branch 封口；继承 manifest 新 branch 压缩；GC payload_refs 闭包；初始化三态崩溃注入；external 上界 fuzz。

## 7. 登记延后（P2 中非阻塞）

B3 prompt/estimator/policy 版本常量与哈希来源（实现时定义 `versions.ts` 并在 manifest.metrics 记录 packetVersion/estimatorVersion/policyVersion/promptVersion）；P2-3 错误码去重（E_REF_EMPTY 归入 E_SCHEMA/E_REF_EMPTY 由空 refs 触发；E_MODEL_FORBIDDEN_FIELD 优先于 E_UNKNOWN_FIELD 对已知禁止字段）；`retained` 截断“最小阈值”删除，仅“最新单条超预算→头尾截断，否则跳过”；pricing/cached 口径与真机实测；catalog 单写者归属：`ctx_catalog.db` 由 StoreRegistry 全局单 actor/串行队列写（与每会话 actor 分开，SQLite 写锁串行；跨会话并发只影响 catalog 元数据小事务）；备份/恢复入口后续；事件/账本大 JSON 截断实现细节与测试；`stateDigest` 算法向量；ResultSet 分页参数（≤500/页）；summary prompt 分块不做（顺序 jobs 已解决）；tool_result meta 等已冻结。

# 33 — v5 规格对抗审查（design/21-24 × RDB 平台证据）

时间：2026-12-31 UTC
审查者：独立对抗审查子代理（`v5-spec-attack`）
审查对象（快照见各 finding 行号；审查期间 design/22-24 仍在被主线修订，行号会漂移，以章节号为准）：
- `design/21-storage-route-decision.md`
- `design/22-coherent-v5-architecture.md`（673 行快照）
- `design/23-relational-schema-and-commands.md`（814 行快照）
- `design/24-working-state-compaction-projection.md`（389 行快照）
- `research/29-rdb-platform-evidence.md`（RDB 限制）、`research/31-adversarial-v4-rdb.md`（R-INV 表）

审查方法：把 22 的不变量逐条代入 23 的命令转移/SQL、24 的校验与预算公式，构造最小反例；对 SQL 语句逐条核对 research/29 的 `execute` 白名单、返回值语义、2MB/变量数/分页/DDL-in-tx 限制；对每处“文字要求”与 DDL 列逐一对照。

**结论先行：当前快照不能直接冻结进入宿主可执行模型。** 有 5 个 P0（两个外部副作用重复/矛盾、两个压缩活性死锁、一个硬约束不可表达），另有约 25 个 P1 必须落成规范文字/DDL 修订。多数 P1 不是“实现细节”，而是两条命令规格给出互相矛盾的结果或某条不变量按字面永远无法成立。

严重级定义：
- **P0**：可导致重复外部副作用、数据/证据丢失，或核心目标（数百步、多次压缩、硬约束不丢）在默认配置下必然失败；宿主模型即使“照做”也会违反顶层不变量。
- **P1**：状态机结果不确定/不可达/死锁、不变量与转移或 DDL 冲突、SQL 在目标 RDB 上不可执行或无法按设计断言、审计列缺失；冻结前必须给出唯一规范文字。
- **P2**：歧义、命名/公式不一致、可延后的边界与测试补充。

---

## 1. P0（必须修复后才可进入宿主模型）

### P0-1 幂等重放仍会派发外部 effects：SendArmed 同 hash 重复、txnId 重放、CompleteAttempt/RecordToolResult 重复都可能重发请求或重复启动工具

**反例**：orchestrator 已提交 `SendArmed(attemptId, H)`，但收到回执前超时，于是用**同一 txnId**（或新 txnId、同 hash）重提。23 §1.2 step 1 对同 txnId 返回 `result_json`“不执行”；23 §4.5 对 `state='armed'` 且同 hash 返回“幂等返回”。但 22 §2.1 写“成功(Committed) → …派发 effects”，23 §4.5 后置写 `effects: SendRequest(attempt)`。没有任何规则说“重放/幂等返回时 effects 为空”。若调度器按“Committed 就派发 effects”实现，同一 armed 请求被 HTTP 发送两次；若 provider 非幂等，直接违反 R-INV-11、INV-D2（“armed 后不自动重发”）。
同类：重复 `CompleteAttempt`（同 responseHash）幂等返回若重放 `StartToolCalls(batchId)`，工具被启动两次（非幂等副作用）；重复 `RecordToolResult`（封口那一条）若重放 `SamplingAvailable` 尚可，但若重放 seal 相关 effect 或 UI 重入会二次推进；重复 `ResolveDeliveryUnknown(retry_consent)` 可能再驱动 BeginRun。

**证据/位置**：22 §2.1 L87-89、§2.2、§4.2；23 §1.2 L38-44、§4.5 L504-509、§4.6 L515-522、§4.11 L580-586。

**最小修订**：
1. 在 22 §2.1 / 23 §1.2 增加硬规则：**每个已提交 txn 的 effects 至多派发一次；任何幂等返回（txn_ledger 重放、业务键幂等、状态同 hash 幂等）一律 `effects: []` 且带 `replayed:true`**。effects 元素带 `effectId = txnId:index`，dispatcher 去重。
2. `SendArmed` 同 hash 重放明确“不派发 SendRequest”；`SendRequest` 的派发谓词再断言 `attempt.state=='armed'` 且 `attempt.arm_txn == 当前 txn`（或只在首次 committed 的 transition 中派发）。
3. 负对照：重复 SendArmed 同 hash → HTTP 发送计数仍为 1；重复 CompleteAttempt 同 hash → 工具启动计数仍为 1。

### P0-2 CommitUnknown 的“派发 effects”与“重开即恢复 sweep”互相矛盾（可能对已判 unknown 的 attempt 发送，或在工具已 aborted 后启动工具）

**反例 A**：`SendArmed` 的 `commit()` 抛错但实际已落盘。22 §2.2 step 2：重开→查 `txn_ledger` 存在→“按已提交处理…派发该命令对应的确定性 effects”。而 22 §11 step 6 / 23 §5.2 规定：14800014/14800015/14800011/写锁/连接异常→冻结→丢弃句柄→重开→抢占新 writer_epoch→**执行与启动相同的恢复 sweep**（armed→delivery_unknown）。`RecoverStore` 先提交，attempt 已变 `delivery_unknown`；此时按 §2.2 还要派发 `SendRequest`，等于对一个已判 DeliveryUnknown 的请求发送——违反 INV-D2/R-INV-11。若不派发，则与 §2.2 文字相反，且“重放 effect”没有可执行定义。
**反例 B**：`CompleteAttempt` 已提交但 commit 抛错；sweep 见 batch open 且 calls pending→aborted→自动封口（23 §4.17 step 3-4）；§2.2 再按“派发 effects”调用 `StartToolCalls(batchId)`，工具在已 aborted 的调用上启动，或“启动后结果又作废”。`BeginToolExecution` 的 commit unknown 同理：若恢复 sweep 先把 executing 判 unknown，重放 effect 会去执行工具。
**反例 C**：in-process（无句柄丢失、不重开）的 commit 异常 vs 句柄失效重开走的是两条路径，同一命令结果不同。

**证据/位置**：22 §2.2 L102-110、§11 L426-438；23 §5.2 L700-702、§4.17 L669-679。

**最小修订**（二选一，必须写入 22/23）：
- **方案 A（推荐，fail-closed）**：任何 CommitUnknown 都先重开+抢 epoch+执行 RecoverStore；`txn_ledger` 只用于裁决“是否已提交/视图是否需重载/是否返回成功”，**禁止从账本重放任何外部 effects**。此后是否发送/启动由“恢复后的 committed 状态”决定：turn attempt 在本次恢复中已被判 `delivery_unknown` → 永不自动发送；工具 calls 已被判 aborted/unknown → 永不自动启动；`retry_consent` 才允许新 attempt。orchestrator 收到“已提交但已恢复”的结果后按恢复后视图重新决策。
- **方案 B（不推荐）**：区分“仅 commit 回执丢失且未重开（无 sweep）”，此时允许重放“可重放 effects”（仅 SendRequest 且 attempt 仍 armed、无更晚 epoch）；一旦发生任何重开/epoch 递增，一律走方案 A。必须显式给出判定条件与代码骨架。
- 新增不变量：**INV-C6**“CommitUnknown 裁决后的 effects 只能来自恢复后的 committed 状态，不能来自 txn_ledger 重放”。

### P0-3 WorkingState 原子集合与预算/输出上限互相锁死：长会话中压缩必然进入永久 `compact_blocked`

**反例**：默认 `summaryMaxOutputTokens = min(4096, summaryContextWindow − 输入估算)`（24 §3.1 L142），`handoffTokenBudget = min(0.30·effective, 12000)`，`stateTokenBudget = 0.7·handoff ≈ 8400`（24 §3.2 L172；§5.1 又写 0.65，见 P1-14），而 `maxAtoms=160`、`maxAtomTextTokens=160`（24 §3.2 L151-152）。160×160=25,600 tokens 的 atom 文本远超 4096 输出上限与 8400 state 预算。设 base 已有 40 个继承 atom，平均 120 tokens（含 refs 会更高）：模型必须**逐字回显全部继承 atom**（24 §3.2 step 3），候选 JSON 至少 4800 tokens > 4096 → `E_TOO_LARGE`；即使输出上限放宽，state 也超 `stateTokenBudget` → `E_OVER_BUDGET`。
同时 24 §2.3/§3.2 规定 **host atom 也不得被删除/改写**，且“active→superseded 仅 authority=model”——host atom 没有合法退出路径。240 步会话里每个失败工具结果都生成一个 `failedAttempts` host atom（24 §2.3 规则 1）、每次结构化验证一个 `verifications` host atom；它们只增不减。最终 base atoms 数 > maxAtoms → 任何含新 host atom 的候选都超 `maxAtoms`；模型又不得删 base atom → 每次校验失败 → `fail_count` 到 2 → `compact_blocked=1`，此后 Prepare 恒返回 `BLOCKED_COMPACTION_FAILED`（用户 `RetryCompaction` 后同样失败）。**这直接否定 22 §0.1 目标 1 与 §18 验证 4（240+ 步、≥10 次压缩）。**

**证据/位置**：24 §2.2 L98-99、§2.3 L104-113、§3.1 L140-143、§3.2 L151-158、L172；22 §8.2 L338-348、§11；23 §4.13 L628-631。

**最小修订**：
1. **host atom 生命周期**：允许宿主在安装时以带审计的 `supersededBy` 把旧 host atom 标为 superseded（新 host atom 取代，不必模型参与）；`failedAttempts`/`verifications` 默认只保留**最近 K 个**或按状态窗口滚动（K 从 state 预算推导，记录被退役的 id 与理由）。模型仍不得改 host atom；这是宿主侧规则。
2. **model atom 生命周期**：定义确定性 prune 规则（如 `resolved`/`stale` 且超过 N 次安装后可被宿主移出快照并记审计，或允许模型输出 `drop` 列表带理由）；否则“只增不减”的 base 集合必然先撞 `maxAtoms` 再撞输出上限。
3. **预算联动推导**：`maxAtoms`、`maxAtomTextTokens`、`maxRefsPerAtom`、`summaryMaxOutputTokens`、`stateTokenBudget` 不可各自独立取默认值；必须以一条公式同时满足：
   `maxAtoms × (maxAtomTextTokens + maxRefsPerAtom×quoteTokens + overhead) ≤ stateTokenBudget < summaryMaxOutputTokens`。
   例：4096 输出、overhead+refs 后每 atom 预算 ~200 tokens → maxAtoms 默认应 ≤ 16-20，或把候选输出上限提高到 12k-16k 与 stateTokenBudget 匹配（由摘要模型 maxOutput 决定）。示例 `limits` 里 160 atoms 与 4096 输出不可同时成立。
4. 负对照加入：base atoms 达 `maxAtoms-1` 时新增 host atom 仍能安装；240 步长程第 10 次压缩成功。

### P0-4 长用户硬约束无法进入 WorkingState（160 token 文本上限 + 480 字符 quote 上限 + `E_CONSTRAINT_NOT_QUOTE` 三重夹击）

**反例**：用户一条 300 字（约 300 tokens）的硬约束消息（"不要改动 X、Y、Z，且必须保留 A/B/C 的接口签名…"）。要在 WorkingState 的 `hardConstraints` 里保存它，规则 24 §3.2 step 5 要求 `text === quote` 且引用 `user_message` 的**精确子串**；`maxQuoteChars=480` 允许 300 字，但 `maxAtomTextTokens=160` → `E_ATOM_TEXT_TOO_LONG`。若把 text 改成摘要式（非逐字）→ `E_CONSTRAINT_NOT_QUOTE`。若模型把它放 `findings`/`decisions` → `authority='model'`，下一轮 compaction 它可以被 supersede，且 22 §9.1 要求硬约束权威只能来自用户原文/宿主规则。唯一残留依赖 `retained` 选择（24 §4.2）：该消息可能被截断（标记 truncated）或被 dropped（若预算不足），且 `retained` 每次重新按预算选择（不保证长期保留）。多次压缩后这条硬约束可能既不在 atom 也不在 retained（只剩完整历史里的原文，模型看不到）。这违反 22 §0.1 目标 1（"硬约束…不丢失"）与 INV-K5 的意图。

**证据/位置**：24 §3.2 step 2 L152、step 5 L165-167、§4.2 L220-229、§8.3 L385；22 §9.1 L383、§8.3。

**最小修订**（产品/规范裁决，必须冻结其一）：
- **A（推荐）**：把 `hardConstraints` 的 `user_quote` 原子与 `maxAtomTextTokens` 解耦——允许 `maxUserQuoteTokens`（如 480 字符≈480 tokens）且其不占模型生成额度（host 从用户原文切分生成）；或允许一个约束拆成多条连续 quote 原子（同一 `sourceInputId` + 顺序），校验器支持。
- **B**：对“用户标记/系统判定为硬约束”的消息在 retained 选择中**永不截断**，并给独立 pinned 预算（从 suffix/窗口预留，不参与 handoff 0.3 公式），或预算不足时直接 BLOCKED_BUDGET 而不是截断/丢弃。
- 无论选哪个，补负对照：>160 tokens 用户硬约束经 3 次压缩后仍以完整原文出现在 packet/retained，且不属于可被模型 supersede 的 model atom。

### P0-5 默认预算分配互相超支且 retained 选择看不到 state/summary 实际大小 → 合法候选在默认配置下确定性 `E_OVER_BUDGET`

**反例**：`effectiveWindow=100000`（如 128k 窗口）。`handoff=min(0.30×100000,12000)=12000`；`stateTokenBudget=0.7×12000=8400`（或 0.65→7800）；`summaryTokenBudget=min(0.2×12000,400)=400`；`retainedTokenBudget=min(0.2×100000,6000)=6000`（24 §4.2 L223）。`state` 用到 7800 + `retained` 选中 6000 + summary 400 + packet 模板/标签/refs 空开 ≈ 14200 > 12000 → **final gate**（24 §3.2 step 7 L173：“渲染 packet 估算 ≤ handoffTokenBudget，否则 E_OVER_BUDGET”）必然失败。注意 retained 选择（§4.2）只按 `retainedTokenBudget` 贪心，**不读取 state/summary 最终大小**；于是“校验器任何一步都未超各自预算，却整体超 handoff”的固定失败示例；模型只能靠猜来压缩 state/summary（但 summary 400 已是下限，state 至少含 base），多次重试后失败计数→`compact_blocked`。24 §5.1 L310 自己承认“之和可能略超 handoff 预算；final gate 为准”——这不是“略超”的边角，是默认参数下的常态（0.7+0.2+0.25=1.15；若用 0.65 也 1.10，再加模板）。

**证据/位置**：24 §3.2 L172-173、§4.2 L223、§5.1 L308-310；23 §4.13 校验失败路径。

**最小修订**：
1. 统一且可加总的分配：`handoff = stateAlloc + summaryAlloc + retainedAlloc + packetTemplateMargin + refsMargin`，例如 `stateAlloc=0.50·handoff`、`summaryAlloc=0.15·handoff`、`retainedAlloc=0.25·handoff`、余 10% 给模板/refs；`retained` 预算 = `retainedAlloc`，若 state+summary 实际没用满也不自动膨胀（或明确膨胀规则但仍在 handoff 内）。
2. 选择顺序：先定 state+summary（候选校验已给出最终大小），**再**用 `handoff − state实际 − summary实际 − 模板实测` 作为 retained 预算重新选 retained，渲染后 final gate；或者选择 retained 时用 state/summary 的上界（stateAlloc+summaryAlloc）预留。
3. 若 final gate 失败，按 24 的“重试时告知模型”无法解决 host 侧 retained 超支；应把失败归为不可重试的配置错误或自动重算 retained，而不是消耗 `fail_count`。
4. 单测：默认参数 + state 触及 stateTokenBudget 时仍能安装；retained 预算不得独立于 handoff。

---

## 2. P1（冻结前必须给出唯一规范文字或 DDL 修订）

### P1-1 PrepareSampling 分支条件文字仍自相矛盾（空闲手动压缩、无 safeCut、budget 判定）

- 23 §4.4 L487-488：`若 safeCut≤covered`：“若 `compact_requested=1`（空闲手动）且 estimate ≤ threshold **或 force=0**：清 `compact_requested` 并返回 `NO_WORK`…若预算仍超（estimate > threshold）→ 返回 `BLOCKED_BUDGET`”。**按运算符优先级**：`force=0` 时无论 estimate 是否超阈值都满足“或”分支 → 清 flag+NO_WORK；而下一句又说 estimate>threshold→BLOCKED_BUDGET。22 §5.3 step 2 L219 说“若无可压缩的新前缀但 estimate 仍超阈值 → BLOCKED_BUDGET”。反例：空闲、用户 `/compact`（compact_requested=1）、force=0、无新前缀、estimate 因 pending 输入或系统提示超阈值 → 23 字面返回 NO_WORK 并清掉手动请求，22 要求 BLOCKED_BUDGET。分支 2 L489 的 `compact_requested=1 且（estimate ≤ threshold 或 force_compact=0）→ 清 flag 后 NO_WORK；否则 NO_WORK` 同样吞掉预算超限情形。
- 24 §5.1 L307：触发条件写 `估算 ≥ threshold`；22 §5.3 L218、23 §4.4 L478 写 `> threshold`。等于阈值时是否压缩在两文档相反。
- **最小修订**：给 PrepareSampling 写归一化伪代码（先算 estimate/threshold/safeCut，再按 `(compact_requested|force_compact|estimate>threshold)` 的布尔与 idle/manual 表决定）；把 “无 safeCut 时”：manual 且 estimate≤threshold（或 force=0 且预算不超）→清 flag/NO_WORK；预算超 → BLOCKED_BUDGET（不清 flag 或按产品规则）；统一用 `>`（或 `≥`）并同步 24。

### P1-2 CancelRun 与“运行中 compaction job”的 pre 不一致（空闲手动压缩无法被 CancelRun 取消）

23 §4.9 pre L550-551：`CS.active_run_id IS NOT NULL` 或存在 prepared/armed turn attempt，否则 `NO_ACTIVE_RUN`。而空闲手动 `/compact` 创建的 job 运行时 `active_run=NULL` 且无 turn attempt → CancelRun pre 失败；step 3 L556 却写“运行中 compaction job（如有，且其 job 属于当前 run 的自动压缩；**或任何 running job**）：job→cancelled…”。两处“或任何 running job”与 pre 不可同时成立。23 §3.4 L433 还写 `running→cancelled（CancelCompaction / CancelRun? / rollback）`（问号未决）；22 §8.2 的取消段只提 `CancelCompaction`。
**最小修订**：明确唯一规范：要么 CancelRun pre 加“存在 running compaction job”，要么删去 step 3 的“任何 running job”并声明空闲手动压缩只能 `CancelCompaction`；同步 22 §8.2 与 23 §3.4 去掉问号。

### P1-3 compaction attempt 的 `cancelled_unknown`/`delivery_unknown` 是否阻塞采样、由谁/何时裁决，始终未冻结

22 §8.2 L351：“armed→cancelled_unknown（kind=compaction，**不阻塞常规采样？需记录；见 §8.4**）”；22 §11 L432：`summary_delivery_unknown`（job failed；不阻塞常规采样）；23 §4.4 pre 只写“无 turn attempt 非终态/无 running compaction job”；23 §4.8 说 kind 任意（compaction unknown 也要显式裁决）；23 §4.17 compaction armed→`delivery_unknown`。反例：`CancelCompaction` 后 armed summary→`cancelled_unknown`；新 turn 采样是否允许？若允许，该 unknown 永久悬空（Resolve 非必须）；若不允许，则 22 的“不阻塞”不成立。另外 `FailAttempt(compaction, unknown)` 后 job failed，attempt `delivery_unknown`，此时 Prepare 再创建新 compaction job，会同时存在一个旧 `delivery_unknown` compaction attempt——需明确允许。
**最小修订**：定义“blocking attempt 集合 = kind='turn' AND state IN (delivery_unknown,cancelled_unknown)”；显式声明 compaction 的 unknown 永不阻塞 Prepare/BeginRun，只是审计债务，可在任何时刻 ResolveDeliveryUnknown（或设计启动时自动 abandoned）；把 22 §8.2 的问号删掉；同步 §3.1/§4.4/§4.8/§4.17/§6 不变量 #6 的措辞。

### P1-4 `summary_delivery_unknown` 不是合法状态（会使恢复 sweep 违反 CHECK 约束整体回滚）

22 §8.2 L337、§11 L432 两次要求 compaction armed 无响应记 `summary_delivery_unknown`；但 23 §2 DDL `attempts.state` CHECK 列表（L175-179）没有该值；23 §4.17 L671 自己的映射是 `delivery_unknown`。若实现按 22 文字写入新状态：SQLite CHECK 失败（14800032）→ 整个 RecoverStore 事务回滚 → 启动恢复永远失败、store 无法进入可用态（且这是每次启动都触发的 P0 级不可恢复循环）。
**最小修订**：以 23 为准，删去 22 的 `summary_delivery_unknown` 名称，统一 `kind='compaction', state='delivery_unknown'`，用 error_class（`recovered_summary_unknown`/`summary_unknown`）+ job 状态区分；或把新状态加入 CHECK 并补齐所有命令/不变量/恢复分支。二选一，不能保留两种名字。

### P1-5 Prepare/BeginRun 的阻塞条件没有显式枚举 `delivery_unknown/cancelled_unknown`，与“非终态”定义冲突（INV-D1 可被漏实现）

22 §5.3 pre 明确列“无未裁决的 turn delivery_unknown/cancelled_unknown”（L210）。23 §4.4 pre L480 只写“无 turn attempt 非终态；无 open batch/unknown call；无 running compaction job”；而 23 §6 不变量 #6 L741 把 turn 非终态定义为“（prepared/armed）至多一个”。若实现按 §6 的“非终态=prepared/armed”，`delivery_unknown` 的 turn 不阻止 Prepare → 发送新请求，直接违反 INV-D1/INV-A1 的意图。BeginRun L468 枚举了四态（正确），但 Prepare 没有。
**最小修订**：抽出共享谓词 `HasUnresolvedTurnDelivery(CS, attempts) = exists(kind='turn', state IN ('prepared','armed','delivery_unknown','cancelled_unknown'))` 与 `CanSample`（INV-D1 + INV-T1 + 无 running job）并让 Prepare/BeginRun/§6 不变量都引用同一文字；§6 的“非终态”改为“阻塞态”枚举。

### P1-6 冻结前必须先定义幂等重放的读/写语义与去重算法（CommittedView 没有 txn_ledger）

23 §1.2 step 1 要求“若 txnId 已在 txn_ledger…返回已记录 result_json（不执行）”；但 §5.3 的 `CommittedView`（L707-725）没有 txn_ledger 条目，且没有说明该查询发生在：写事务外的 actor 读？写事务内 `querySql`（research/29 §7.1 推荐：事务内先查后写，命中则 rollback 返回）？还是内存 map？如果放在写事务外，多写者/重开后被破坏；如果放事务内，则“先执行 reduce 再查”会多写？此外**幂等返回是只读应答还是也要写 txn_ledger/state_version++/events？**（22 §2.1“每个写事务写一行”；23 §4“所有事务末尾都更新 state_version”。）业务键幂等（AcceptInput 同 clientMessageId、CompleteAttempt 同 responseHash、RecordToolResult 同 hash）走的是新 txnId 的新事务：是否写 txn_ledger/events/state_version？现在未定义，导致“每次重试都写一行账本” vs “完全不写”两种实现。
**最小修订**：
- 明确算法：actor 取命令后 `BEGIN IMMEDIATE`；`SELECT payload_hash,result_json FROM txn_ledger WHERE txn_id=?`（querySql，ResultSet 立即 close）；存在且同 hash → `rollback()`（结束只读写事务，不写任何行）并返回缓存结果 + `replayed`；不同 hash → rollback+TXN_CONFLICT+只读。或明确用常驻 ledger 摘要索引（但必须处理重开加载）。
- 明确业务键幂等：返回 `replayed`，**不写 txn_ledger/events，不递增 state_version**（或若要留审计，写独立 `events(type='idempotent_replay')` 但 `effects=[]` 且不重复业务行）；建议前者并加测试。
- `state_version`：仅真正改变状态的提交递增；只读/幂等返回不递增（否则 CAS 的“版本”语义被读操作污染，且 duplicate 会改变 prev 期望）。

### P1-7 `REQUEST_PLAN`/`SummaryPromptSpec` 作为 `txn_ledger.result_json` 的体积与重放契约未定义

`txn_ledger.result_json TEXT NOT NULL`（23 L77）。`PrepareSampling` 返回 `REQUEST_PLAN{attemptId, projection: HistoryProjection, options}`，其中 projection 含 handoff packet 文本（可达 12k tokens ≈ 40KB）与全部 suffix 引用；`SummaryPromptSpec` 含被覆盖范围原始 items 文本（可接近 summary 窗口，几十 KB）。若把整个结果写入 result_json：每个 Prepare 都多存一份投影（WAL/DB 膨胀，且每命令事务变大，触碰 2s 写超时/2MB 行）；若只存摘要：txnId 重放（CommitUnknown/客户端重试）无法返回完整 REQUEST_PLAN，可能被实现为“重试再创建第二个 attempt”（违反 INV-A1/幂等）。
**最小修订**：`txn_ledger.result_json` 只存**小型信封**（`{ok, status, attemptId, jobId, ...ids, counts, code}`），并明确 `PrepareSampling` 的重放返回：从 `attemptId` 的已提交行+当前 committed view **重新投影**（确定性、不新建 attempt、不写行）；`SummaryPromptSpec` 同理从 job/attempt 重建（其 items 范围固定）。`HistoryProjection`/spec 不进账本；如确实需要，存 `result_payload_id` 引用外部/行内 payload（遵守 256KiB）。加测试：commit unknown 后重放 Prepare 不产生第二个 attempt。

### P1-8 `SendArmed` 的 `request_meta_json=COALESCE(?, request_meta_json)` 覆盖 Prepare 写入的字段（safeCut/estimator/modelProfile 丢失）

23 §4.4 在 Prepare 写入 `request_meta_json:{estimatorVersion, modelProfile:{contextWindowTokens,maxOutputTokens,safetyTokens,autoCompactRatio}, estimatedPromptTokens, sectionBreakdown, thresholdTokens, pendingCount}`（turn）或 `{safeCut, covered, estimator...}`（compaction）；23 §4.5 Arm 的 SQL `request_meta_json=COALESCE(?, request_meta_json)` 用调用方的 `requestMeta` **整块替换**。而 §4.5 的预算硬门又依赖 `attempt.request_meta_json` 里的 `modelProfile`（“若 options 未带，使用 attempt.request_meta_json 中记录的 modelProfile”）。orchestrator 在 Arm 时必然要传 requestMeta（记录 breakdown、promptVersion/promptHash，§4.13 注），若它不逐字合并，就会把 modelProfile 与 safeCut 冲掉：硬门无法计算（当作未带→拒绝或跳过），validator 的 safeCut/limits 也丢失。
**最小修订**：把 Prepare 元数据与 Arm 元数据**分列**（`attempts.prepare_meta_json` + `attempts.arm_meta_json`，or `request_meta_json` 明确合并且 Arm SQL 只更新白名单键，不存在覆盖），或规定 Arm 的 requestMeta 必须由内核以 merge(old, new) 方式写入且禁止覆盖 `modelProfile/safeCut/covered/thresholdTokens/estimatorVersion`。另：Arm 输入可选 `requestId?` 与 attempt.request_id NOT NULL UNIQUE 的关系未定义→删掉或校验相等。

### P1-9 Arm 预算硬门对 compaction 用了主模型窗口？且 compaction 无“arm 前失败”合法路径

- §4.5 硬门：`actualEstimatedPromptTokens + maxOutputTokens + safetyTokens <= contextWindowTokens`；对 `kind='compaction'`，attempt.provider/model 是 `summaryModel/summaryProvider`，其窗口是 `summaryContextWindowTokens`、输出是 `summaryMaxOutputTokens`，门该用哪组？若用主窗口允许 summary 请求超过摘要模型窗口→ provider 报错→`FailAttempt(response)`→fail_count；应在 Arm 就按 kind 选参数（且 summary 输入预算是 24 §3.4 L196 的 `promptText + summaryMaxOutputTokens ≤ summaryContextWindowTokens`）。`actualEstimatedPromptTokens` 由 orchestrator 自报，不是内核可验证量——若估算器逻辑有 bug/被绕过，这道门不能称“硬”；内核只能要求同一 `estimatorVersion` 并记录，或由内核用 sizeBytes 上界独立复算。
- **compaction arm 前的失败无路径**：orchestrator 在构造摘要 prompt 后发现实际文本超出摘要窗口（safeCut 用了 sizeBytes 上界，或 WorkingState/保留文本实际比 Prepare 估算大，或摘要模型配置变了）。此时 attempt 仍 `prepared`：`FailAttempt` pre 要求 `state='armed'`（23 §4.7 L533 明确返回 NOT_ARMED）；`CancelCompaction` 会把 job→cancelled 并**清 compact_requested/force_compact**（丢用户的手动请求/溢出重试意图，且不增 fail_count 所以可无限循环）；`RecordCompactionOutput` 对 prepared 返回 NOT_ARMED。job 永远 running → Prepare pre 被“无 running job”挡死，会话卡死，直到用户手动 CancelCompaction。
**最小修订**：新增命令 `FailCompactionPreSend(jobId, reason)`（pre: job running, attempt prepared → attempt cancelled_pre_send/failed_pre_send, job failed, fail_count++/blocked 规则, **保留** compact_requested/force_compact），或把 `FailAttempt(pre_send)` 的 pre 放宽为 prepared 且未发送（prepared 本来就未 armed，可证明未发）。Arm 硬门按 kind 取参数并明确“自报上限”性质。

### P1-10 继承 atom 的 ref 可用性失效会锁死 WorkingState（无合法候选），且 `availability` 级联没有 v5 载体

**反例**：manifest M 的 WorkingState 有 model atom A，ref 指向 item X 的 external payload（或 host/user atom 引用 X）；X 的外部文件丢失（research/29 §8 第 12/23 条、22 §12.3 “spill 缺失→证据 unavailable”）。下一次压缩：A 是 base atom 必须逐字回显（family/text/authority/refs canonical 相同，§3.2 step 3→否则 `E_IMMUTABLE_CHANGED`）；refs 可用性复核→`E_REF_MISSING`（step 4）；不能省略 A→`E_BASE_ATOM_DROPPED`；改 refs→`E_IMMUTABLE_CHANGED`。**没有任何候选能通过校验** → 两次失败→`compact_blocked` 永久阻塞；而 22 §9.2 L392 承诺 availability `available|omitted|erased|missing` 与“降级同事务级联原子/验证状态”（INV-W3），但 23 schema 没有任何 availability/evidence 列或表，WorkingState 快照是不可变 payload JSON，无“降级写入”路径。
**最小修订**（必须选一条并写成规范）：
- 宿主在 validator 之前/之交由确定性 `demoteUnavailableAtoms(baseState, payloadAvailability)` 把引用了缺失 payload 的继承 atom 标为 `status='stale'`/`supportStatus='unknown'`/`availability='missing'`（host 侧变更，不要求模型回显原 refs；模型输出只回显宿主给出的 demoted 版本；保存 old→new 审计与 reason），依赖的 `verifications` 原子同步降级；OR
- 明确 v5 **不存在** availability 降级：任何被已安装 WorkingState 引用的 payload 都是永久根（GC 不删），外部 spill 丢失属于 `storage_error/read-only`（PROJECTION_UNAVAILABLE），不尝试继续压缩。后者需删改 22 §9.2/INV-W3 的文字，否则不变量空转。
另外：host 撤销/覆盖旧 host atom（如上次 verification passed、这次 failed）没有合法机制（active→superseded 仅 model authority）→与 P0-3 一起补 host 侧 supersede。

### P1-11 继承 manifest/WorkingState 跨 branch 与现有不变量、22 §14.2 直接冲突

- 22 §14.2 L522、§4.2 L177：rollback 新 branch `b2` 可继承旧 branch 的 manifest（covered ≤ forkSeq）。23 §4.10 step 2 同。新 branch 的 `manifests.branch_id` 是旧 branch，`working_states.branch_id` 是旧 branch；下一次压缩在新 branch 创建 `working_states` 时 `parent_state_id = base manifest.working_state_id`（旧 branch 的行），`manifest.parent_manifest_id = job.base_manifest_id`（旧 branch 的 manifest）。
- 23 §6 不变量 #11 L746：“manifest 的 retained…属于引用 branch 前缀；当前 branch current_manifest 的 covered ≤ head；若 current_manifest 继承自祖先，则 covered ≤ fork_seq”（这里承认继承），但 #12 L747 却写“parent_state_id 指向前一版本（**同 branch 祖先状态**）”；22 INV-K3 L589 写“parent 链**同 branch** 且版本连续”。→ 按字面，rollback 后的第一次压缩安装必违反 #12/INV-K3（parent 在旧 branch）。
- 22 §14.2 L526：“**跨 branch 引用/证据不自动继承；WorkingState 继承仅限覆盖 ≤forkSeq 的 manifest 快照；旧 branch 的证据/verification 只作审计，不在新 branch 复活**”。但继承 WorkingState 就意味着继承其 `verifications`/`user_quote`/`host` 原子与 refs（指向共享前缀 item，这些 item 在新 branch 前缀中确实存在）。“不自动继承证据/verification”与“继承快照（包含它们）”矛盾；实现者无法判断继承的 verifications 是否要在新 branch 重新验证/失效。
**最小修订**：明确“继承快照的 atoms/refs/verification 仅在其 refs 指向 `fork_seq` 以内共享前缀 item 时保持有效（按 item identity 判定）；超出 forkSeq 的历史/attempt/tool batch/evidence 不继承；parent manifest/working_state 可指向祖先 branch，不变量 #12/INV-K3 改为允许 `ancestor branch` 且版本沿 lineage 连续”；修 22 §14.2 的“只作审计”措辞（改为“不继承 forkSeq 之后的事实”）。

### P1-12 GC 根集合漏掉 JSON 列内的 payload 引用（会删掉仍被引用的工具参数/推理/完整结果）

23 §4.15 L647-650 的显式根只看：branch_items→items→`items.payload_id`；manifests→working_state_id/summary/retained；working_states→payload；running job；attempts 的 response payload；accepted inputs；tool_calls（open batch 全部；sealed batch 只提 `full_result_payload_id`）。但下列引用列/JSON 路径不在根集合中：
- `items.meta_json` 内：`assistant_message.meta.reasoningPayloadId`、`assistant_message.meta.toolCalls[].argsPayloadId`、`tool_result.meta.fullResultPayloadId`；
- `tool_calls.args_payload_id`（sealed batch 的 args 没有任何根——`tool_result` item 只引用 result payload；sealed batch 的 args 只被 `tool_calls` 行引用）；
- `attempts` 的 `request_meta_json` 可能含 payload 引用；`compaction_jobs.candidate_payload_id`（终态 job 后在根里吗？只列 running）；
- `working_states.created_by_job_id` 的候选/失败 job raw payload。
**反例**：某 sealed batch 的 `args_payload_id`（大参数 JSON）在 GC 候选集中（`payloads` 无任何按列扫描命中）→ 删除；下次协议投影从 `assistant_message.meta.toolCalls[].argsPayloadId` 读取参数（或审计检索）→ 缺失。`reasoningPayloadId` 同理：投影可能因 reasoning binding 需要它，删除后缺证据但 22 §9.2 却应降级/只读。
**最小修订**：不要用“列举已知列”的闭包；增加显式引用表 `payload_refs(from_table, from_row_key, payload_id, kind)`（同事务维护）或至少把上述每一条写入根清单并有“每个 `*_payload_id`/`*_json` 引用列必须可枚举检查”的不变量测试（宿主模型扫描所有 payload 引用做 closure，找不到引用路径即测试失败）。另：`candidate_payload_id` 终态非 installed 的 raw/candidate 审计保留策略需明示（否则要么泄漏要么被删）。

### P1-13 GC/审计默认“全部保留”使 GC 基本无效，与 512MB 配额和“长期数百步”目标冲突

23 §4.15 L646：“attempts…默认**保守保留全部 attempt 引用的 payload**”；L650 tool_calls sealed full_result 仍保留；items 全部保留（历史永不删）；manifests/working_states 旧的全部保留。可回收只剩：cancelled input 的 payload、孤儿/临时 payload、未被引用候选。研究/29：无 auto_vacuum、VACUUM 不可用、DB 文件只增不减；WAL 默认上限 512MB（DB 本身配额还另算）。一个 240 步、每步有 8k-token 可见工具输出（≈24-32KB）+ 大 full payload（外置，但 payload 行+preview+meta 仍在）+ 响应 + events 的会话：`payloads` 行保留所有 attempt 响应、所有 item 文本、所有 sealed full_result 引用，DB 行与 `txn_ledger`/`events`/`attempts`/`tool_calls` 行全量增长，**没有任何删除/归档/压缩策略**；到 512MB 只读/阻塞。22 §13.1 把“审计保留”列为根但未给保留期；23 没有 `events`/`txn_ledger` 的 retention 或“导出后退役”流程。
**最小修订**：定义 retention 类与阈值（如：工具 full payload/大 user input 在 N 天或导出 digest 后可退役；txn_ledger/events 以周/千条为单位归档到导出文件后删除并保留 digest；attempts 审计窗口）；明确 512MB 是“失败线”、给出会话级软上限与触发 `storage_pressure` 前的主动归档导出路径；或明确声明 v5 第一版不支持无限长会话、给出硬上限与产品文案。宿主模型需有长程字节预算与压力测试（22 §12.1/§18）。

### P1-14 预算公式与触发条件在不同文档不一致（0.7 vs 0.65；≥ vs >；handoff/summary 上限推导）

- 24 §3.2 L172：`stateTokenBudget` 默认 = `handoffTokenBudget * 0.7`；24 §5.1 L310：`stateTokenBudget = floor(handoffTokenBudget * 0.65)`。两处直接矛盾（差额 600 tokens 在 12000 handoff 上会改变合法 state 大小）。
- 24 §5.1 L307 `估算 ≥ threshold` vs 22 §5.3 L218 / 23 §4.4 L478 `> threshold`（上面 P1-1 已列，这里独立记）。
- `handoffTokenBudget` 可在 options 覆盖为任意值（§5.1 L299），但没有与 `effectiveWindow/threshold/systemPromptTokens/toolSchemaTokens` 的关系校验/夹取：反例 `contextWindowTokens=8192, maxOutput=2048, safety=512 → effective=5632, threshold=0.85×5632=4787`；orchestrator 传 `handoffTokenBudget=6000`（不知情或旧配置）→ packet 可到 6000 > threshold/effective；Arm 硬门随后拒 `ARM_BUDGET_EXCEEDED`（若算上 system 更糟）→ 压缩“成功安装但请求发不出”的循环；更极端 `systemPromptTokens+toolSchemaTokens > threshold` → 任何压缩后 estimate 仍 > threshold 且无新前缀 → 永久 `BLOCKED_BUDGET`。
**最小修订**：归一化 `options` 时校验并在 reducer 内夹取/拒绝：`effectiveWindow=max(1, contextWindow−maxOutput−safety)`、`threshold=floor(effectiveWindow×autoCompactRatio)`；要求 `system+toolSchemas+handoff+messageOverhead+reserve ≤ threshold ≤ effectiveWindow`，不满足直接 `options` 错误（不是压缩失败）；`state/summary/retained` 预算由 handoff 推导并记录到 attempt，且 validator 只信记录值。

### P1-15 `chooseSafeCut`/保留选择需要读取 item 文本，但 Prepare 是同步 reducer 且不能读外部文件；预加载集合与一致性未定义

24 §4.1 L213 要求用 `baseState + items(covered+1..c)` 渲染 prompt 后估算 token；24 §5.1 L315 的“external 用 sizeBytes 估算”只针对 `estimateProjection`（最终投影预算），没有覆盖 `chooseSafeCut` 的摘要输入预算。反例：safeCut 候选范围含 100KB external 工具输出（visible inline 可能 8k tokens，但 full 不会进 prompt；若 item payload 本身是 external——user input >256KiB 或模型输出 >256KiB）→ Prepare 内无法读取实际文本，只能同样用 sizeBytes 上界估算；但设计没有写“safeCut 预算对 external item 使用 `estimateExternalPayloadTokens`”，若实现直接按项数字/预览估算可能低估，选到装不进摘要窗口的 c；随后 orchestrator 构造 prompt 超窗→无 arm 前失败路径（P1-9）。
此外 validator 需要：`baseState`（manifest working_state payload 文本）、本范围所有 item 的文本（精确 quote 校验 + truth 对比）、所有 ≤ safeCut 的 user_message 文本（retained 选择/截断/估算）、`summary` 与 `hostFacts`。23 §1.3 的 `PreloadedText` 只说“需要引用**外部** payload 文本时 adapter 预加载”；`CommittedView.items` 不含内联文本（§5.3 明说“不含大文本”）。→ **所有 inline item/state 文本也必须预加载**，且预加载发生在事务外（异步读），与 R-INV-05“多表一致读在单个短读事务/单快照”以及“等待 commit 期间新命令排队”的关系未定义：若预加载在 actor 轮次内 await 大范围读取，会阻塞 effect-gating 命令（CancelRun/RecordToolResult）并可能占读连接/ResultSet；若在 actor 外预加载，则读后到写事务之间可能有其他提交（单写者 actor 不被打断的前提要写清）。
**最小修订**：
1. 把 `chooseSafeCut` 的摘要输入预算改为与 `estimateProjection` 相同的**纯元数据上界**公式（inline 文本用 `estimateTokens` 需预加载？inline 文本在 DB 行内但 reducer 无文本——**inline 文本也必须预加载或从 sizeBytes 上界**；对 inline 大小的上界同样可用 `ceil(sizeUTF8/2)+8`，因为 est_v1 最坏 0.5 token/byte（ASCII 符号）。给出严格证明），并规定“arm 前 orchestrator 必须实测/复算 summary prompt 上界，超窗不入队”。
2. 明确规定 RecordCompactionOutput 的预加载键集合（`attempt.request_meta_json.safeCut` 范围 item payload 文本 + 全部 ≤safeCut 的 user_message payload 文本 + base manifest working_state/summary payload 文本 + host 派生所需 sealed batch/call 元数据），由 actor 在**一个短读事务/只读快照**中批量读取（keyset 分页、ResultSet finally close），复制为纯对象，然后才进入写事务；预加载期间 actor 不交错处理其他命令，并记预加载耗时/字节；超预算（如 > 2–4MB 文本）则 `BLOCKED_BUDGET/资源超限` 而不是部分校验。

### P1-16 `RecordToolResult` 对已封口 batch 的幂等重放与 §3.3 冲突；冲突审计“写 event + 回滚”不可同时成立

- 23 §4.11 pre L587：“batch open；call 存在；若 call.state ∈ {completed, aborted}: result_hash == resultHash → 幂等返回；…否则 NOT_EXECUTING”。而 §3.3 L427 写“封口后…拒绝对 sealed batch 的 BeginToolExecution/RecordToolResult（**除幂等返回**）”；§3.2 L419 也写 completed/aborted 重复 RecordToolResult 同 hash 幂等。**矛盾**：封口后 batch 是 sealed，按 pre 的“batch open”先行失败，幂等返回不可达。反例：最后一个工具回执提交后立即封口；网络重试把同一 RecordToolResult 再来一次（新 txnId）→ 应幂等返回，但按 §4.11 会报错（或 `NOT_EXECUTING` 之外的状态错）。**最小修订**：幂等检查（按 (batchId,callId)+resultHash 查已终态）放在 batch-open 检查之前；sealed batch 同 hash 幂等返回空 effects；不同 hash 写独立审计事务。
- 多处写“写审计 event，回滚业务写/不覆盖，返回 conflict”：`RESULT_CONFLICT`（L587）、`RESPONSE_CONFLICT`、`OWNERSHIP_LOST`（L521）、`TXN_CONFLICT`。**同一事务里写 event 再 rollback 会把 event 一起回滚**。要么冲突只读返回无审计；要么先 rollback 业务事务，再以独立审计事务写 event+ledger（需要第二个事务，不得跨事务半业务写）。**最小修订**：统一写“冲突 = 业务事务 rollback（无业务行）；如 policy 要求审计，则另起一个只写 events/txn_ledger 的审计事务，且其 effects=[]”；并在 22 §2.1 的线性化说明中明确单命令可产生“审计事务”。

### P1-17 重复 `FailAttempt` / 重复 `ResolveToolOutcome` / 重复 `ResolveDeliveryUnknown` / 重复 `RecordCompactionOutput` 的幂等键未定义

- `FailAttempt`：“若已终态：同错误幂等/冲突”——“同错误”按哪些字段比较？errorClass+errorCode? failureClass? 相同 failureClass 但不同 errorCode 是冲突还是幂等？没有规范，也无法从 DDL 唯一约束兜底。反例：先收到 pre_send 失败（failed_pre_send），随后又收到同 attempt 的 unknown 通知（状态已非 armed）→ 按 pre“已终态非 armed→审计事件返回”，不改状态（保守对，OK）；但 duplicate pre_send（同 errorCode）是否幂等返回？不同 errorCode 是否应升级为冲突/审计？
- `ResolveToolOutcome`：call 已 resolved（completed/aborted, resolved_by='user'）后再来同 outcome → pre `call.state='unknown'` 失败；不同 outcome → 也失败。没有幂等键（resultHash? outcome?）；客户端重试会得到错误而非幂等返回。
- `RecordCompactionOutput`：已完成 job 后同 responseHash 幂等（但 input 的 responseId/responseHash 可选！若重复调用不带 hash → 无法判定）；`failed_validation` 同 hash 幂等（failed_validation 写入了 response_hash 吗？L629 写 `response_hash=?` 但输入 optional）；`STALE` 路径是否幂等/是否已写 response_hash 未说。**最小修订**：给每个“回执类”命令规定幂等键及比较范围：`FailAttempt` = (attemptId, failureClass, errorClass, errorCode, contextOverflow)；`ResolveToolOutcome` = (batchId, callId, outcome, resultHash)；`RecordCompactionOutput` 强制 `responseHash = sha256Hex(rawOutput bytes)`（orchestrator 或 reducer 计算），幂等 = (jobId, attemptId, responseHash)；未带 hash 直接 E_SCHEMA/INVALID。记录在 attempt.error/response 字段以支持比较。

### P1-18 回执/命令携带 writer epoch 的落点缺失；`attempts`/`tool_calls` 无 execution epoch 列，旧 execution 的“普通命令”无法被 fence

22 §1 L71 / §11 L438 / 23 §1.4 L59：“所有回调必须携带并匹配当前 epoch”；“旧 epoch 的迟到回调被拒绝”。但 23 所有命令输入（AcceptInput/CancelRun/BeginRun/RequestCompaction/ResolveToolOutcome/P1 等）都没有 `actorEpoch` 字段，pre 也没有 epoch 校验；只有 `txn_ledger.actor_epoch` 事后记录，attempts 只有 `branch_epoch`（且 `branches.epoch` 从未在任何命令递增，是常量 1，无法承担 fencing）。反例：句柄失效重开后 writer_epoch 1→2；旧 orchestration/UI 队列里排着的 `AcceptInput`（新 clientMessageId）、`CancelRun`、`RequestCompaction` 仍会成功写入，甚至在恢复 sweep 之后重新 `BeginRun` 并进入新执行——不是“只审计”。另外 `AcceptInput` 在 armed 在途时到来是合法的（输入入 mailbox），所以不能只靠状态判断新旧。
**最小修订**：命令信封统一 `{txnId, actorEpoch, payload}`；actor/Committer 在进入 reduce 前比较 `actorEpoch==meta.writer_epoch`，不等则拒绝（`STALE_EPOCH`，不写业务行，可写审计）；`attempts` 增 `arm_epoch`/`created_epoch`，`tool_calls` 增 `exec_epoch`（在 BeginToolExecution 时写入），`RecordToolResult`/`CompleteAttempt`/`FailAttempt` 校验 epoch 与列与当前 epoch 三者一致；明确哪些命令必须带 epoch（全部回调型），哪些内部命令用自己的 epoch。`branches.epoch` 要么定义递增点（如 RollbackTo 后若复用 branch？不会复用）要么从 DDL/检查中删除，避免“看似有 fencing 实际常量”的误读。

### P1-19 `RecordCompactionOutput` 校验所需的 limits/options 未持久化在 job/attempt；`compaction_jobs` 缺 prompt/policy/metrics 审计列

23 §4.13 输入 `{jobId, attemptId, rawOutputPayload, candidateJson?, usage, duration, responseId?, responseHash?}`，validator 签名（24 §3.2 L148）含 `limits(options)`；但 job 行创建时只存 `covered_from/through, tail..., fail_count_before`，**没有 options/limits/promptVersion/summaryContextWindowTokens/summaryMaxOutputTokens**；attempt.request_meta 又被 Arm 覆盖风险（P1-8），且 arm 的 requestMeta 是 orchestrator 提供、内核未存其实际值到 job。若 RecordCompactionOutput 再传 options，不同调用可改变校验标准（同一候选一次过、一次不过）；若从 meta 读，meta 只有 `compaction_max_attempts`。`validation_json` 存校验结果但 `compaction_jobs` 无 `metrics_json`/`before_json`/`after_json`/`prompt_version`/`prompt_hash` 列（INV-K6 要求**所有**压缩任务记录前后估算、保留/丢弃、模型、usage、cost、耗时、是否安装；transmission-failed job 没有 manifest.metrics_json，也没有 validation_json，只剩 events.payload_json）。`attempts` 同样没有 `prompt_version/prompt_hash` 列（24 §1.1 说放 request_meta_json，可接受但需明确 Arm 合并规则与不可覆盖）。
**最小修订**（DDL/规范）：
- `compaction_jobs` 增 `options_json`（至少 limits/budgets/summary model/window/maxOutput/promptVersion/promptHash 固化）或 `policy_json`，在 Prepare 创建 job 时写入；validator 只从 job 读 limits；另增 `metrics_json`（before/after/retained/dropped/usage/cost/duration/installed/reason，失败也写）；`retained_seqs_json` 在失败时为 null、安装在同事务填。
- `attempts` 明确 `arm_meta_json` 与 `prepare_meta_json` 分列（见 P1-8）。
- `recovery_runs` 增 `finished_at`、`actor_epoch`（启动/重开审计需知道用哪个 epoch 做的 sweep）；`gc_runs` 增 `completed_at`/`status`；`manifests` 增 `base_commit_seq`/`prefix_hash`（22 §8.2 承诺“前缀 item 身份/内容 hash 与安全屏障状态未变”，23 只校验 head/epoch/manifest；append-only+head 相等可推导前缀相同，但若 GC/擦除/外部篡改改变 payload 行，prefix hash 是唯一能发现的手段——或显式删去 22 的承诺并说明依赖 head 相等+不可变表）。
- `tool_calls.call_id`：22 §3 表写“call_id 唯一”；DDL 只有 PK(batch_id, call_id) 批内唯一。协议组包用 `callId` 关联 `tool_result`，跨 batch 的 callId 若相同（虽宿主生成建议 `batchId:ordinal`）不变量 #9/投影配对可能歧义。至少写明“callId 仅批内唯一；协议层 callId 必须全局唯一由宿主生成规则保证，DDL 加 UNIQUE(call_id) 或不加但禁止跨批重复”，并加入检查（当前 23 §4.6 只校验“callId 批内唯一”）。

### P1-20 `RollbackTo` 的 `INSERT ... SELECT` 无法用 `execute` 返回的 changes 校验 rowcount；单条 `execute` 不支持多语句；需要显式实现方式

- 23 §4.10 step 4：“`INSERT INTO branch_items(branch_id,seq,item_id) SELECT newBranchId, seq, item_id FROM branch_items WHERE branch_id=B.id AND seq<=forkSeq`（host: verify rowcount==forkSeq）”。research/29 D06：`execute(INSERT)` 返回 `LastInsertRowId()` 或 -1，**不是 changes**；INSERT…SELECT 的 rowid 无用，无法据此验证插入行数。且事务对象 `execute` 是否接受 INSERT…SELECT 需要真机验证（白名单按 SQL 首关键字，理论接受，但 `HandleDifferentSqlTypes` 按 INSERT 返回 rowid）。
**最小修订**：host 用同一事务内 `querySql('SELECT COUNT(*) FROM branch_items WHERE branch_id=?')`（或 `SELECT seq,item_id...` 后逐条插入并校验）验证 `count==forkSeq`；或写“插入后以 PK/CHECK 兜底 + 下一条 invariant check 校验 1..head 连续”。同时明确 23 §2 的 DDL 是逐条 `execute`（`execute` 不支持多语句，一个 `execute` 只能一条 DDL；§5.1 的“单事务创建全部 DDL”需写成逐语句循环 + 每语句 await）。已验证：Node `node:sqlite` 下 INSERT…SELECT 可用（宿主模型），HarmonyOS RDB 需 T 探针。

### P1-21 初始化事务的崩溃安全依赖未验证的“DDL + PRAGMA user_version 同事务”，且未处理“表已存在但 user_version=0”的中间态

23 §5.1 step 3：user_version=0→单事务创建全部 DDL+meta+根 branch+CS+ledger/event+`PRAGMA user_version=1`；commit；失败回滚（“DDL 事务性由平台/文档保证；**真机验证**”）。research/29 §6.1/§8 第 17 条：DDL 触发 `HandleSchemaDDL`→写 `.db-compare`、`RestartConns`（清理读/事务连接并重建），**事务内 DDL 与 RestartConns 交互未验证（T16）**；更保守的做法是启动后关闭重开。若真机上事务内 DDL 不原子（或 PRAGMA 不随事务回滚、或 RestartConns 打断事务），可能留下“部分表已建 + user_version=0”或“表全建 + user_version=0”的库；下次启动 user_version=0 再执行 `CREATE TABLE` 会报“table already exists”→ 初始化永久失败（每次启动），只能只读/手工修复。且 `PRAGMA user_version` 是持久写，若不在 DDL 同一事务则两次提交间崩溃 → 同样半初始化。
**最小修订**：
- 初始化必须**幂等/可续作**：`CREATE TABLE IF NOT EXISTS` + 索引 `IF NOT EXISTS` + 仅在 `meta`/根 branch 不存在时 seed；最后写 `schema_version` 与 `user_version`；或先检测 `sqlite_master` 中是否存在完整表集合，按“全无/全有/部分损坏（→只读报错，不重建）”三态分支。
- 把 “user_version 与 DDL 同事务” 降级为“宿主模型已验证；真机 T16 前不得假设”，并给出 T16 失败时的 fallback（先建表分步提交，user_version 作为最后一步；半初始化检测）。
- `schema_version`（meta）与 `PRAGMA user_version` 双写的一致性：写入同一事务，启动以 user_version 为主，若不一致→只读/`SCHEMA_MISMATCH`（当前只写“保持一致”，未定义检测与优先级）。

### P1-22 `txn_ledger` 没有 `payload_hash` 的 canonical JSON 规则落点差异；`committed view` 无 ledger；`state_version` 初值与 init 的 actor_epoch

23 §1.2 L40：`payload_hash = sha256Hex(canonicalJson(commandPayload))`，但“`txnId`、新实体 id、当前时间由 actor 注入；reducer 为纯函数”——**actor 注入的字段是否在 payload_hash 内？** 若同一逻辑命令重试时 actor 生成的新实体 id/时钟不同，canonical payload 就不同 → 同 txnId 不同 hash 被误判 `TXN_CONFLICT`（进入只读）；若不含，两个不同逻辑命令可能同 hash 同 txnId？txnId 唯一已防。必须冻结：payload_hash 覆盖调用方输入 + reducer 生成的确定性结果；排除 actor 注入的 ids/now（即调用方必须自己在新 txnId 时传新 id，重试同 txnId 传相同输入）。另：init/claim/recover 内部命令的 `txnId` 与 `actor_epoch`（init 时 writer_epoch 尚未递增，用 0 还是 1？）未定义；`meta.writer_epoch` 初值→step 5 递增的顺序与 init 事件 ledger 的 actor_epoch 需要明确（如 init 用 0，claim 用 1，RecoverStore 用 1）。
**最小修订**：定义 `payload_hash` 的精确字段集合（caller 输入含 txnId 无关；ids/now 由 actor 注入但不进 hash，或在重试时复用）；内部命令 `txnId = 'internal:init:1' / 'claim:epoch:N' / 'recover:epoch:N'`（稳定、可幂等，毕竟重开后再跑 claim 用新 txnId 也可以因为 epoch 单调）；统一 `actor_epoch` 取值。

### P1-23 重放/回执路径的 `effects` 与 `result` 在 22 §15 错误矩阵、§2.2、§4.6、§4.7 之间不一致（与 P0-1/2 配套的规范口径）

22 §15 L535 “请求 pre_send 失败 | failed_pre_send | 已物化输入保留 | 不变 | 新 run 重试”；23 §4.7 的 FailAttempt 对 premained 未发送的 recovery prepared 是 `failed_pre_send`；22 §6.1 的 prepared 未发送可安全重建。**“prepared 未发送的安全重发路径是否可达”**：可达，但只能通过 `RecoverStore`（prepared→failed_pre_send、active_run=null）→ 新 `BeginRun` → 新 `PrepareSampling`（当前 head 是已物化的 user_message；pending 为空也会创建 attempt）→ 新 attemptId/requestId 覆盖同一 head → Arm → 发送。**但规范没有任何一句写出这条链**：22 §6.1 只说“prepared 可安全重建发送”；23 §4.7 对 prepared 返 NOT_ARMED；BeginRun 要求 head∈{user_message,tool_result} 或有 pending；如果崩溃前用户文字已被物化且 head 是 user_message，满足；但若 Prepare 当时物化的 pending 多于一且 head 是 user_message，满足。**需要明确**：(a) 旧的 failed_pre_send attempt 的 requestId 不复用、不重新 Arm；(b) 新 Prepare 的 request 内容与旧请求相同（同一 head + 同一 projection），但 requestMeta/requestId 新；(c) `delivered_seq` 不变；(d) orchestrator 如何知道该重建（从 attempt 状态+head 推导）；(e) 若 rebuild 期间又来了新 accepted 输入，新 Prepare 会把它们一并物化（INV-M1 正确）。另外：`FailAttempt(unknown)` 后 `active_run=null`，22 §6.1 说“run 失败/挂起（active_run=null）”；BeginRun pre 被 delivery_unknown turn 挡住 → 只能 Resolve 后 BeginRun。自洽。
**最小修订**：在 22 §6.1/§15 增加“prepared 未发送的安全重发路径”一段伪代码与前置；把“arm 前失败（pre_send）不得对 prepared attempt 调 FailAttempt”与 P1-9 的 compaction 分支统一。

### P1-24 取消/回滚与工具批次：`CancelRun` 封口归档 branch 的语义、`unknown` 的归属与“旧 branch 只读归档”冲突（已知风险但未冻结）

- 23 §4.11 L596 明确：batch 的 branch 可能是 archived（旧 branch 上未决批次），封口时**仍追加到 archived branch 的历史并更新其 head_seq/version**；23 §9 遗留风险 5 也承认“当前允许；需复核 UI/审计语义”。但 23 §3.5 L494“branch：… 原 active 在 RollbackTo 中变 archived（terminal）”；22 §14.2 L522“旧 branch state=archived”；22 §14.1/§14.2 多次“旧 branch 只读归档”。→ “archived 是否可追加历史”自相矛盾。反例：forkSeq=2 回滚（head 5 的旧 branch 上有 open batch 在 seq 4-5 的 calls 中，executing 非只读→unknown），随后用户在 UI 裁决 unknown success → 封口向 archived branch 追加结果 (seq 6..)，其 head_seq 6、version++、旧 branch 历史改变，且 `manifests`/`branch_items` 不变量 parent 前缀检查仍成立但“归档只读”被破坏；UI 若把 archived 当不可变缓存会漏刷新；GC 根集合要包含更新后的 archived head。
**最小修订**：明确规则（推荐：**允许但受控**）——archived branch 仅允许由 seal/ResolveToolOutcome 追加属于其 open batch 的 `tool_result`（以及恢复 sweep 的 aborted 结果），其他命令（CompleteAttempt/Prepare/Append）永远禁止；archived branch 的 `version/head_seq` 可变但前缀 1..fork_seq 不可变；不变量 #4 fork 前缀检查只看 ≤fork_seq；UI/缓存必须订阅 archived branch 的 seal 事件；GC 根按当前 head 取。并修改 §3.5 的“terminal”措辞。

### P1-25 Compaction 运行中 `Force`/`RequestCompaction`/`AcceptInput` 的接受规则与“压缩进行中阻塞新采样”的交互

22 §8.1 L325：“手动 /compact 在请求进行中接受，等当前响应/工具批次封闭后的下一个安全点执行”；23 §4.12 L606-608：manual 设置 `compact_requested=1`（active run 有/无均可；若当前有 prepared/armed turn attempt 仍接受）。但 Prepare 在 `compact_blocked=1` 时直接 BLOCKED 不写状态（23 §4.4 L480）；手动 `/compact` 若在 compact_blocked=1 时提交，`RequestCompaction` 没有 pre 检查/清 blocked；Prepare 仍 BLOCKED → 用户以为已请求，实际永远不执行，除非另调 `RetryCompaction`。另外 `RequestCompaction(retry)` 可在 running job 时执行（pre 只要求 status active）→ 清 `compact_fail_count` 与 `compact_blocked`，而 running job 的 `fail_count_before` 是旧值；等它失败时 `CS.compact_fail_count=job.fail_count_before+1` 会把刚清零的计数写成 1（max=2 时永远到不了 2，或与用户清零冲突）。
**最小修订**：`RequestCompaction`：manual 在 `compact_blocked=1` 时明确返回 `BLOCKED_COMPACTION_FAILED`（或等价于 retry 需显式）；`retry` 增加 pre “无 running job 且无 prepared/armed compaction attempt”；`RequestCompaction` 的 result/event 包含设置后的 flags；补一个“running job 期间请求 retry”的负测试（拒绝）。

### P1-26 模型输出契约在 22 与 24 不一致（`{state, summary, citations...}` vs `{schemaVersion, summary, atoms}`），`hostFacts` prompt 指示与校验规则冲突

22 §8.2 L337 写“摘要输出契约（详见 design/24）：严格 JSON {state, summary, citations...}”；24 §3.1 的实际顶层是 `schemaVersion`, `summary`, `atoms`（refs 里面）。22 §8.2/§9 也从未提 `atoms`；实现者按 22 会拒绝合法输出。24 §3.4 prompt 的 `hostFacts` 说“模型必须保留/不可矛盾”，但 §3.1/§3.2 允许 host atoms 不出现在模型输出（宿主合并）与“必须逐字回显 host atom（E_BASE_ATOM_DROPPED）”两版文字（见 P0-3/P1-28）。`atoms` 是“完整新快照含所有继承 atom + host”，模型必须回显 host atom 又被告知 host 不可改 —— 需要唯一明确：建议 **宿主合并 host atoms，模型不必也不应输出 host atom**；base 非-host atom 必须回显；prompt 明确“hostFacts 仅供参考，不要输出 host atom id”。同步 22 §8.2 的 output contract。
**最小修订**：22 §8.2 直接引用 24 §3.1 的 schema 文本（删掉 `{state, summary, citations}` 简述）；24 §3.1/§3.2/§3.4 统一 host atom 回显规则。

### P1-27 `E_BASE_ATOM_DROPPED` 对 host atom 的豁免前后矛盾（审查时修订仍在打架）

24 §3.1 L140：“host atoms 可不出现在模型输出，校验器将宿主派生 atom 合并（若模型未包含 base host atom，视为由宿主合并，不算 dropped）”；24 §3.2 step 3 L155：“base atoms（所有 family，含 host/user_quote/model）：每个 base id 必须出现在输出中；缺失→E_BASE_ATOM_DROPPED（模型可在输出中逐字复制 host atom；不得改动其字段/状态）”；step 6 L170：“base 中已有 host/user_quote atom 已在步骤 3/4 校验必须存在且不可变（缺失→E_BASE_ATOM_DROPPED）”。同一文档对同一情形给出相反答案。再叠上 24 §2.3 L112“新 host atom 追加…模型不可删除/改写 host atom：输出中缺 id→E_BASE_ATOM_DROPPED；字段改变→E_HOST_ATOM_CHANGED”。模型只有一个选择则必错其一。
**最小修订**：二选一并全文统一（建议：**host atoms 由宿主在合并阶段自动继承并校验不可变（模型缺省=合法，模型若输出则必须逐字匹配；若缺失不报 E_BASE_ATOM_DROPPED）；user_quote/model atoms 必须回显**），同步 §2.3、§3.1、§3.2 step 3/6、§3.4 prompt、§7 负对照第 3 条（“缺少 base hardConstraint”→E_BASE_ATOM_DROPPED 只针对 user_quote/model）。

### P1-28 新 atom 在 `hardConstraints/objective` 的 `authority=model` 不可达，但 22 声称“模型只能提议”且 24 允许“继承 model-authority hardConstraints”

24 §3.2 step 5 L165-168：新 atom family∈{objective,hardConstraints}，非 text===quote → `E_CONSTRAINT_NOT_QUOTE`；text===quote 则宿主升级 `user_quote`。故**新建的 model-authority 硬约束/目标 atom 永远不存在**；但 L165 又说“继承的 model-authority hardConstraints 仍按模型陈述显示”（说明某版本允许过）；22 §9.1 L383：“`input/hardConstraints` 的权威来源只能是用户原始事件或宿主规则；**模型只能提议**”——“提议”落在何处？若被拒绝则没有提议；若落 findings 则不是 hardConstraints。22 §9.4 INV-W2 又说所有 model atom 须带 refs。另外 `objective` 作为“任务目标”通常由模型综合多条用户消息，逐字要求它等于某个 quote 会迫使目标只能抄用户原句（或只能放 model atom 在 findings/decisions）。需产品裁决：模型是否可以在 hardConstraints/objective 放带引用的 `model` atom（显示为未验证提议）？若可以，删去 E_CONSTRAINT_NOT_QUOTE 对这两族的强制升级或改为“允许 model atom 但 status=proposed/支持性 unknown”；若不可以，删除“继承的 model-authority hardConstraints”与 22“模型只能提议”的措辞，并说明长约束的 P0-4 方案。
**最小修订**：冻结 2 族规则（推荐：`hardConstraints` 只允许 `user_quote`（逐字，可拆分为多条，见 P0-4）与 `host`；模型提议放 `decisions`/`findings`，并明确 `objective` 同样只能逐字或 host 派生；删掉“继承 model-authority hardConstraints”或只读兼容并标注 deprecated）。

### P1-29 `recovery_runs`/`gc_runs`/`blob_files` 等审计列与文字不一致（核对结果）

- 23 §4.17 与 DDL 对 `recovery_runs` 的列：`id, started_txn, actions_json, pre_digest, post_digest, created_at`，文字要求写相同字段；**当前快照没有“finished_txn”用于 recovery_runs**（`finished_txn` 只出现在 `tool_calls` DDL L309 与 §4.17 L674 的 tool calls 描述；若审查任务清单里的“recovery_runs 缺 finished_txn”来自旧稿，现已消失，但 `recovery_runs` 仍缺 `finished_at` 与 `actor_epoch`）。22 §11 L435 要求 recovery_runs 记“动作清单、涉及的 attempt/call/job、决策理由、恢复前后状态摘要 hash”——没有字段存“理由/涉及的 attempt 列表”除非全塞 actions_json（可以，但要明确 JSON schema 与大小上限）。
- `gc_runs`（L329-340）无 `completed_at`/`state`；`blob_files` 无 `size_bytes`/`content_hash`（payloads 有，join 可得，但 unlink 重试/审计要求独立记录时缺）；`payloads` 无 `truncated/full_payload_id` 列（仅 meta 内，GC 需解析 JSON）。
- `attempts.response_id` 无唯一约束（R-INV-12 说 `(request_id, attempt_id)/response_id` 唯一）；只在 `request_id` 上 UNIQUE。若 provider 对同一 response 重投不同 attempt 无法由 DB 隔离（reducer 可查）；至少加索引/显式说明“responseId 幂等由 reducer 跨 attempt 检查（`response_id` 唯一索引或查询）”。
- `inputs.accepted_seq` 无 UNIQUE（不变量 #5 说唯一递增；meta.next_input_seq 分配 + 单写者保证，但 DB 不兜底）；`branches.epoch` 默认 1 且无命令更新（死字段）；`conversation_state.run_generation` 从未被任何 pre 校验（仅展示）；`tool_batches.attempt_id/assistant_item_id` 无唯一约束（一个 assistant 一个 batch 由 reducer 保证）；`manifests.covered_through_seq CHECK >=0` 与不变量“≥1”不一致（DDL 允许 0，虽安装必 ≥1）；`compaction_jobs.covered_from_seq CHECK >=1` 与无 manifest（covered=0）时 from=1 一致。
**最小修订**：列增补：`recovery_runs.finished_at/actor_epoch/reason_json`；`gc_runs.completed_at/state`；`blob_files.size_bytes`（可选）；`attempts.response_id` 加 UNIQUE 或 `CREATE UNIQUE INDEX ... WHERE response_id IS NOT NULL`（否则多 attempt 同 response 冲突；需确认 provider 是否复用 responseId 跨请求——若复用则不能唯一，需改用 (provider,response_id) 或仅 reducer 查）。`inputs(accepted_seq)` UNIQUE。`manifests.covered_through_seq CHECK (>=1)` 或说明 0 仅用于空（实际不会）。同步不变量 #5/#15。

### P1-30 Metrics/审计必答项缺可查询字段：`compaction_jobs` 无 metrics、`events` 无大小上限、`manifests.metrics_json` 的 before/after 定义含 pending 不明

22 §16 L551-557 要求“压缩：前后 token/字符估算与实际 usage、节省、覆盖项、保留项、丢弃/降级项及原因、摘要模型/provider、耗时、费用、manifest/job id、校验结果”；24 §6 给出 metrics_json 样例。但：
- `compaction_jobs.validation_json` 只在校验失败时写、`manifests.metrics_json` 只在 installed 时写；**传输失败/取消/陈旧 job 无任何 metrics 列**（events 里有但无结构查询）。INV-K6 要求“所有压缩任务”记录前后估算/保留丢弃/是否安装——需要 `compaction_jobs.metrics_json`（Prepare 时可写 before、失败时补齐）或明确以 events 为唯一审计且给 event payload schema 与查询索引。
- `manifests.metrics_json.before` 是否含 pending 输入（24 §6 L356 写“含 pending 输入? 记录”——带问号！），`after` 的同一范围定义不清；saved 的差值可能把 pending 当压缩收益（fake savings 风险，负对照 #14 只覆盖“无新项”）。
- `events.payload_json` 无 64KB/256KB 上限（research/29 §5.2 建议事件行 ≤64KB、硬 ≤256KB）；`RecordCompactionOutput` 的 validation_json 可能含 32 条错误路径/大片段；`txn_ledger.result_json` 同（P1-7）。需要在 reducer 出口统一裁剪（超限写 payload+ref 或截断原因文本）并测试。
- `retryCount`（metrics 样例 L349）无来源字段：job 只有 `fail_count_before`；安装时的 metrics 应写 `retryCount=job.fail_count_before` 并记录本次是否重置过（RollbackTo/RetryCompaction 清零过），否则审计误解。
**最小修订**：列/字段补齐；`before/after` 固定为“同一视图（active branch + 当前 manifest + 同样的 pending 集合）安装前后估算”，pending 输入计入 breakdown 但不计入 saved 的分子（或单列 `pendingInputsTokens` 且 saved 仅比较 manifest 覆盖部分）；给 `events/txn_ledger/validation_json` 设大小上限；metrics 加 `retryCount/failCountBefore/pendingInputsTokens`。

### P1-31 `RecordCompactionOutput` 的事务边界与“校验 pure 函数/预加载/写事务”的顺序未定义，失败路径可能丢审计或半写

23 §4.13 把 `validateCompactionCandidate`（需要 `preloadedText`、`candidateJson`、`hostAtoms` 由 view 计算）放在“校验 base（事务内？）”之后、“校验失败/通过事务内…”之前；但 validator 是纯同步函数，而 **base CAS 检查与安装 UPDATE 必须在同一事务**；若先做纯校验（可能耗时数十 ms）再开事务，期间命令队列被 actor 占用（可接受，单写者），但 base 检查必须在写事务内重做（设计已在安装 SQL 里 CAS，但 stale 判定在事务内）。问题：**STALE 路径是否也写 `rawOutput` payload？**“raw output payload 可保留审计”是可选的，则弃置的输出不留任何审计（INV-K6 要求失败原因/是否安装，但 raw candidate 可丢？）；校验失败 INSERT raw payload；late_response“insert payload 可选”——同一事件三类路径对 raw payload 的处理不一致。`RecordCompactionOutput` 的 `candidateJson` 与 `rawOutputPayload` 关系：validator 用 candidateText=rawOutput 还是 candidateJson？若 orchestrator 可传解码后 candidateJson，校验绕过了 raw 字节/大小（E_TOO_LARGE 按 raw 估算 vs candidateJson 重新序列化）→ 契约不明。
**最小修订**：定义规范：`RecordCompactionOutput` 只接受 `rawOutputPayload`（candidate 由 reducer 按 24 §3.1 剥离 fence 后解析；禁止调用方预解析的 candidateJson 或仅作为一致性断言 sha256(canonical(candidateJson))==hash）；raw payload 在所有终态（installed/failed_validation/stale/late）统一保留（受大小上限/GC 策略）并写 `attempt.response_payload_id`；base CAS 与校验在同一写事务（纯校验在事务内执行，事务内不 await）；stale 路径也更新 attempt.response_hash/response_payload_id 与 job.error_class，使幂等可判定。

### P1-34 `model` KG/WorkingState 的 `quote` 约束与 prompt 输入 JSON 的“可复制性”风险、offset 单位

24 §1.1：quote 校验 UTF-16 码元序列；`maxQuoteChars=480`（UTF-16 码元）；offset 由宿主回填但**单位未定义**（UTF-16 code unit 还是 Unicode code point？）；`estimateTokens` 写“遍历 UTF-16 码点”（code point vs code unit：代理对 emoji 是 2 个 code unit/1 个 code point，影响 token 计数）。prompt 输入为 JSON 文本：`newItems[].text` 在 JSON 中被转义（换行 `\n`、引号 `\"`、U+2028 等）；模型从 JSON 解码后的字符串复制 quote 没问题，但若模型复制**转义前**/转义后的形式或对未配对代理/控制字符处理不同（JSON.parse 对 lone surrogate 的规则、ArkTS/Node 差异），精确子串校验会以难以诊断的方式失败；且 `quoteHash` 按 UTF-8 编码计算需定义对 lone surrogate 的编码策略（Replacement? WTF-8?）。**最小修订**：明确所有长度/offset 用 UTF-16 code unit；quote 比较在 JSON.parse 后的 JS 字符串上；`quoteHash = sha256Hex(utf8(quote))`，对 lone surrogate 定义 `E_SCHEMA` 拒绝（输入禁止非法代理）；`estimateTokens` 改为按 code point 遍历或明确按 code unit 的计费（两者 token 结果需同一）；prompt 输入另给 `text` 的 base64?（过度）；至少在 prompt 里说明“quote 必须从解码后的 text 逐字复制，不要复制 JSON 转义”。

### P1-35 `estimateExternalPayloadTokens = ceil(sizeBytes/2)+8` 的证明前提与 `sizeBytes` 定义；校准公式未冻结（第一版可否依赖）

24 §5.1 L312-315 现在写 `ceil(sizeBytes/2)+8` 并说“UTF-8 最坏每字节 ≤1 token，/2 保守”。按 est_v1 规则（CJK 1/码点；ASCII 字母数字空白 4 码点=1；其他符号 0.5/码点）：最坏是 ASCII 单字节符号 0.5 token/byte（也高于 CJK 1/3、ASCII 字母 1/4、2-byte 符号 0.25、4-byte emoji 0.125），故 `ceil(bytes/2)+8` 确为上界——**前提是 `sizeBytes` 为 UTF-8 字节数且 payload 是文本**（外部二进制不可能进 prompt；但 `PreparedPayload` 的 external 可能是 blob，例如 reasoning encrypted？）；`+8` 覆盖 message overhead(+4) 与标签开销。需把证明与前提写入规范（若 est_v1 参数改了，此上界失效）。
- 校准 policy（L318）仍带“? / design/25 冻结”：`ratio>1 用 ratio*1.05，若<1 用 1.0?`——第一版若不校准，则用未校准估算+est_v1 最坏上界即可保守；但 `threshold` 的误判率（budget_lie 负对照）需定义；Arm 的 `actualEstimatedPromptTokens` 若仍用未校准值与内部阈值/窗口比较：对 ASCII 文本 est_v1 4 字节/token 而真实 BPE 常约 4 字符/token 接近；CJK est_v1 1 token/char 与多数 tokenizer ~0.6–1 token/char 偏保守；但 code/JSON 的 BPE 可能 > est_v1（如随机 hex/symbol 串真实 token 更碎）。`safetyTokens` 默认未定义！如果 orchestrator 传 0，est_v1 低估真实 token 会导致 provider 上下文超限（force_compact 兜底，但损失一次调用）。
**最小修订**：冻结校准 v1（或明确“第一版不校准，必须 safetyTokens ≥ 10% effectiveWindow 且 provider 超限走 force_compact”），给出 `safetyTokens` 默认推导；把 `estimateExternal` 的前提/证明写入；Arm 预算门用同一 estimator 版本并记录。

### P1-36 `compaction_jobs`/`attempts` 的 `attempt_id`/`job_id` 唯一性与 `RecordCompactionOutput` 的 attempt-job 归属、并发重复输出

`compaction_jobs.attempt_id TEXT NOT NULL` 无 UNIQUE（一个 attempt 被两个 job 引用？只有 Create job 时新建 attempt；reducer 可保证，但 DB 无兜底）；`attempts.job_id` 无索引/唯一。`RecordCompactionOutput(jobId, attemptId)` 校验 `job.attempt_id=attemptId` 与 `job.state=running`；若重复首次输出（同 hash）在 job installed 之后到达：pre 先 `job.state='running'` 检查还是先 idempotent completed 检查？文字顺序是 pre 先 job running then 幂等 bullet（“若 attempt 已 completed 且同 hash → 幂等返回”）——**按顺序读，job installed 后 pre 就失败**，幂等不可达（同 P1-16 类）。反例：安装成功后网络重试 RecordCompactionOutput 同 hash → 返回 JOB_TERMINAL 而非幂等成功，orchestrator 可能误以为失败而重试/告警。
**最小修订**：把 completed/failed_validation 同 hash 的幂等检查放在 job running pre 之前（按 attemptId+responseHash 查 attempt，即使 job 终态也返回原结果）；`compaction_jobs.attempt_id` 加 UNIQUE；`RecordCompactionOutput` 幂等必须带 responseHash（P1-17）。

---

## 3. P2（可延后到宿主模型/后续轮次，但应记入待办或修正文字）

- **P2-1** `retained` 截断条件 L225 的“或 remaining 仍 ≥ 最小阈值”与“不是最新一条且放不下→跳过”冲突；“最小阈值”未定义。
- **P2-2** `tailKeepTokens` 在 23 options/24 说明中出现，但算法只用“最后一个 user_message 的 U−1”，从未使用 `tailKeepTokens`（死参数/文档不一致）。
- **P2-3** 错误码表里有未触发的 `E_REF_EMPTY`（step 2 说 refs 1..maxRefs，空 refs 应是 E_SCHEMA 还是 E_REF_EMPTY？）；`E_UNKNOWN_FIELD` 与 `E_MODEL_FORBIDDEN_FIELD` 并列但未给出选择规则；`supersedes`“只能引用 base ids 且最多…”省略号未填；`E_IMMUTABLE_CHANGED` vs `E_HOST_ATOM_CHANGED` 重叠。
- **P2-4** `maxQuoteChars`/480、`maxReasonChars`/400 在 validator 文字中硬编码，但 options 可覆盖 `maxQuoteChars`/`maxAtomTextTokens`；需每次从 `limits` 取并记录；示例 limits 的 summaryTokenBudget=400/state=3000/handoff=4500 与公式（0.2×4500=900 cap 400 可以；0.7×4500=3150≠3000；0.65×4500=2925≈3000）仍不一致。
- **P2-5** `tool_result` item meta 的 `status` 在 22 §4.1 L162 为 `completed|aborted|user_confirmed`，23 seal 用 `call.state`（completed/aborted）+`resolvedBy`；`user_confirmed` 不在 tool_calls.state CHECK 中。统一 22 文字（resolvedBy=user + status=completed/aborted）。
- **P2-6** 23 §0 硬约束 digraph：`txn_ledger.commit_seq INTEGER PRIMARY KEY AUTOINCREMENT` 与 `events.seq AUTOINCREMENT` 在 SQLite 会隐式建 `sqlite_sequence` 表（DDL 事务内行为/迁移时保留该表；不构成风险但需知）；`AUTOINCREMENT` 不是必需（`INTEGER PRIMARY KEY` 已单调，除非要求永不复用——落盘行不会复用，回滚的 seq 会复用但无外部可见影响）。可保留。
- **P2-7** SQLite `IN (...)` 参数上限（旧默认 999；新 32766；OH 定制版本未知）：`RunGc` 的 `DELETE FROM payloads WHERE id IN (...)`、`MarkBlobDeleted paths IN (...)` 必须分块（如每 200 个）或逐条；空 IN 列表 `IN ()` 在部分 SQLite 报错（research/29 14800021 提到“空 IN 值”）——加 `if (ids.length===0) skip`；`DELETE FROM ... WHERE id IN (SELECT ...)` 若用子查询需确认 execute 接受（首关键字 DELETE 应可，但 `NOT EXISTS` 被 22 §13.1 禁止作为删除授权——可用显式闭包计算后 ID 集合/threshold 参数化）。
- **P2-8** `UPDATE ... SET delivered_seq=MAX(delivered_seq, ?)` 依赖 SQLite 标量 `MAX(a,b)`（两参数）；正确。`current_manifest_id IS ?`/`IS ?` 参数为 NULL 的比较（`IS` 是 null-safe）需在宿主与真机测试；`conversation_state` 的 CAS 用 `state_version=:prev` 需在视图里维护（已）；`IS` 与 `=` 混用注意：`B.current_manifest_id == attempt.manifest_id` 在 reducer 伪代码用 `==` null-safe（JS 不行，`null==null` true，`undefined` 问题——统一用 `===` 且显式 null）。
- **P2-9** `SELECT` 在事务内：23 §7 Txn 接口有 `querySql`（事务对象支持），但 §0 只说“execute 不含 SELECT（用 querySql）”；应在 §1.2 明确“事务内一致性读用 `tx.querySql`；事务外的 store.querySql 不参与 CAS 判定”，并明确 `querySql` 结果必须在 commit 前读完+close（research/29 §8 第 30 条：commit 关闭 tx 创建的 ResultSet，先读完再 commit）。
- **P2-10** `ResultSet` 泄漏/5000 行分页：加载 CommittedView“全量加载”与“长任务 items 可达数千”在 23 §5.3 L728 承认；`querySql` 分页 keyset（非 OFFSET）、每页 ≤500 行、每页 close；`quick_check` 可能耗时（T15）；`VACUUM` 不可用意味着 DB 不收缩，配额应计 DB+WAL+SHM+blob+backups+temp（22 §13.1 有，需在 startup/quota 命令落 SQL 指标）。
- **P2-11** `events.txn_id` 与 `txn_ledger` 关联：不变量 #15“events.txn_id 均存在于 ledger”对 late_response/conflict 审计事务成立（若 ledger 行同事务写）；对 init（有 txn_ledger/event 但无命令）成立需 init 写 ledger；对“只写 event 不写 ledger”的任何路径（如 22 提到的 UI 事件）禁止——统一“所有 events 行所属 txn 必须有 ledger 行（含内部命令/审计事务）”。
- **P2-12** `RecoverStore` 的 `recovery_runs.actions_json` 大小与结构未定义（job/attempt/call 列表，长会话可大）；规定 schema（每 action `{kind,id,before,after,reason}`）与上限/外置；`pre_digest/post_digest` 的计算范围（哪些表/是否含 payload 文本/metadata）未定义——需要可复现的 `stateDigest()` 规范（23 §5.3 有函数名，无算法）。
- **P2-13** `stateDigest()`/`stateHash`/`prefixFingerprint`/`closure_digest` 四种摘要的输入、序列化（canonicalJson 规则）、版本化与测试向量未定义；Node/ArkTS 同源需要向量（22 §18 提及）。
- **P2-14** `estimateTokens` 的 `messageOverhead` 与 packet 的标签/XML 模板/JSON 转义未计入 `estimateProjection`（只加每消息 +4）；`handoffTokenBudget` 的 final gate 用 `estimateTokens(packetText)` 应包含模板标签（在 packetText 内，会算）；suffix 的协议层 tool_result 展开/同角色合并/JSON 转义开销未计入（Arm 的 actual 估算或 safety 兜底）；至少在 24 §5.1 明示“估算对象是内核文本，不是协议 wire；协议开销由 safetyTokens/actualEstimated 兜底”。
- **P2-15** `working_states` 的 `version` 继承：rollback 继承 manifest M（working_state version v），新 branch 第一次压缩 version=v+1、UNIQUE(branch_id,version) 不冲突；若新 branch 没有继承（covered>forkSeq）则 version=1；同一 branch 的两个状态链？一个 branch 只能 lineage 一条链（每次压缩 parent=当前 manifest state）；但 rollback 出一个 branch 又从旧 manifest 继承，可能生成两个 version 相同/不同表项，仍不冲突。`working_states.branch_id` 与 parent 的 branch 不同要允许（P1-11）。
- **P2-16** `manifests.seq` 全局唯一 vs `next_manifest_seq` 在 meta（安装时分配）；rollback 继承旧 manifest（旧 seq）；新 branch 第一次安装分配新 seq；跨会话唯一？每 store 独立 → fine。`manifests.compaction_job_id UNIQUE`；installed job 的 candidate_payload_id=workingStatePayloadId（名字误导，应为 state payload id；P2 命名）。
- **P2-17** `BeginRun` 的 `run_generation` 仅展示，未用于任何归属检查（CompleteAttempt 只比 `run_id`）；建议把 generation 写入 attempts 或删除；`BeginRun` 无幂等（同 runId 第二次在 active 为空后可再次 BeginRun 新 generation，旧回调按 attemptId/state 拒绝即可）；`run_generation` 单调但无上限（INTEGER）。
- **P2-18** `RollbackTo` 的 `forkSeq==0` 也要求 `B.head_seq≥0`；新 branch `version=0` 但存在于 DB（不变量“version≥0”）；`epoch=1`；继承 manifest 时新 branch 的 `current_manifest_id` 指向旧 branch 的 manifest（`manifests.branch_id != current branch`），`RecordCompactionOutput` 的 base `M.branch_id` 与 `B.id` 不同——如果校验器按 `manifests.branch_id == B.id` 会误判 stale；需明确按 `B.current_manifest_id` 取、不校验 branch_id 相等（见 P1-11）。
- **P2-19** `CancelRun` 的 `UPDATE conversation_state` 不再按 active_run_id 匹配（新版 L557），只按 state_version；若 pre 由“存在 prepared turn attempt”而非 active_run 满足，且 active_run 属于另一个 run（理论不可达），会清错 run；加断言 `active_run_id IS NULL OR active_run_id=:attempt.run_id`。
- **P2-20** `RetryCompaction`/`RequestCompaction(manual)` 都设 compact_requested=1；`CancelCompaction` 清 force/requested 但不清 `compact_blocked`；`RollbackTo` 清 blocked/fail_count；`Prepare` 的 `compact_requested` 清 NO_WORK 写事务（event）vs `BLOCKED_COMPACTION_FAILED` 不写状态——明确哪些命令是只读返回（不写 ledger/state_version）。
- **P2-21** `policyVersion`/`estimatorVersion`/`promptVersion`/`packetVersion` 的常量表与哈希（promptHash 由模板文本 sha256）未定义来源；`promptHash` 应覆盖 system 指令+input JSON schema 模板，不只是最终 promptText（或明确 promptText 含全部）；manifest 要记录 `packetVersion`/`estimatorVersion`（metrics 有，但 `manifests` 列无，只在 JSON）。
- **P2-22** 22 §13.2 隐私擦除与 23 §4.18：`conversation_tombstones.state` 仅 deleting/erased；`scope` 有 'branch' 但 23 只实现 conversation；`eraseEpoch` 与备份恢复校验未在开启流程体现（22 §13.2 L496 说旧备份恢复前校验墓碑/eraseEpoch；23 §5.1 只查 tombstone 拒绝打开，无备份恢复/导入入口）；`ctx_catalog.db` 初始化 DDL 未在 §5.1 打开流程出现（只“从 catalog 查”，谁建表？），`catalog_meta` 无 schema_version/迁移；多会话打开/擦除并发与 catalog 写入的 actor 归属未定义（catalog 是共享库，谁做单写者？）。P2/P1 边缘：至少补 catalog 的 writer owner/事务边界（否则多会话并发写 catalog 撞 14800024）。
- **P2-23** `AcceptInput` 的 `kind` 无枚举（inputs.kind、items 只有 user_message），`sourceKind` 在 item meta 但输入表无 sourceKind 列（可由 payload/kind 推断？inputs.kind 可以是 'user'|'system'？）。`items.meta.sourceKind` 在 §3.2 校验（user_quote 升级仅当 item.kind=user_message 且 meta.sourceKind='user'），但 23 §4.4 物化写 `meta={v:1,inputId,sourceKind}`——sourceKind 来自哪里？inputs 表没有 sourceKind 列或字段；若 AcceptInput 的 kind 就是 sourceKind，需明确命名（`kind` 允许值）。缺了 user_quote 升级条件永远依赖假字段的风险。
- **P2-24** `Ready` 状态：`conversation_state.status` 有 `storage_pressure`/`readonly`，但没有任何命令定义进入/退出这些状态的转移（配额/损坏时谁写？`storage_error` 只读态可能根本无法写 status，因为 DB 损坏；对 `uncertain` 也无 status 枚举）。“uncertain”是 actor 内存态非持久枚举；补明状态由谁设置/是否持久（若持久需 ENUM 增加；若内存需恢复时重算）。`status='storage_pressure'` 下 AcceptInput/Prepare 等的 pre 只说 status='active' → 全部拒绝，但没命令设置/清除压力态。
- **P2-25** `attempts.provider/model/protocol` 在 Prepare 从 options 写入；摘要 attempt 用 summaryModel；若 `summaryModel/summaryProvider` 未提供，compaction attempt 的 provider/model 为 null？回退主模型规则未定义（24 §3.4 “默认与主模型窗口同/专用摘要模型配置”含糊）；Arm 门/预算/审计需要确定 model。
- **P2-26** `pricing` 字段在 SamplingOptions 但 attempts 无 currency/cached 计价分项（usage_cached 有，cost 单一 micros）；`cost_micros` 来源（provider 或本地 price×usage）与 `price_version` 写入规则未定义；第一版可延后（22 三本账要求 B2 每次调用入账）。
- **P2-27** `events` 与 `txn_ledger` 的 `created_at` 用 `nowMs`（墙钟），只作审计（§1.1 说明不参与排序）——OK，但 `duration_ms`/`armed_at` 的时钟来源（单调 vs 墙钟，后台冻结）未定义，审计对比可信任度；提到即可。
- **P2-28** `recovery_runs` 的“第二次启动 sweep 应为空”验证：当前 RecoverStore 无动作时仍可选写 recovery_runs[actions=[]]（L679），那么第二次启动会多一行空 recovery_run——“sweep 为空”是指 actions 为空还是无新行？测试需明确（建议无动作则完全不写，或写但测试断言 actions==[]`）。
- **P2-29** `Delivered` 语义：`branch.delivered_seq` 永远不覆盖最后 assistant 项（22/23 已声明），但 UI“delivered”（24 §4 多项）只看 delivered_seq 会显示最后回复未送达；且 `invariant #7 精确等于 max(attempt.head_seq)` 在“有 failed_pre_send/unknown 后重试”下仍成立；需 UI/投递证明链按 input 的 materialized_seq ≤ max completed head 推导，写清“delivered”指输入被后续请求覆盖，不含最后响应本身；否则 UI 文案误导。
- **P2-30** `compaction_blocked` 的命名/复位体：`RetryCompaction` 清 blocked 也清 fail_count，`RollbackTo` 清；`CancelCompaction` 不清 blocked（保留历史失败计数直到 retry）——一致；但 `RequestCompaction(manual)` 在 blocked 时未处理（P1-25）。
- **P2-31** 23 §4.17 L675“`UPDATE conversation_state SET active_run_id=NULL, compact_requested=compact_requested, force_compact=force_compact WHERE id=1`（保持 flags；失败计数已在 job failure 中更新…这里需在 job 失败步骤统一更新 CS）”——文字仍带“这里需…统一更新”的待办语气；应改为确定性语句（job 失败步骤中更新 fail_count/blocked；step 5 仅清 active_run）。
- **P2-32** 22 §12.3 工具裁剪：`toolInlineTokenBudget` 默认 8k tokens 可能大于小窗口的 threshold/effectiveWindow（8k 窗口下 effective ~5k）→ 单个结果就超预算；应令 `toolInlineTokenBudget = min(选项, floor(0.15·effectiveWindow))` 或至少纳入 options 校验；head/tail 分半预算未计截断标记本身；`full payload 走 external` 但 `<256KiB` 的 full 可能 inline 导致双份大行，规则只说“full payload 走 external spill（size 可 >256KiB…）”，`full_result_payload_id` inline 是否允许需明确（建议凡有 full 一律 external，避免两行近 256KiB）。
- **P2-33** 22 §13.1 与 23 §4.15 GC 的“先 INSERT gc_runs 再校验引用、若仍被引用从 deleted_json 移除”的次序问题：要么先校验后 INSERT，要么 INSERT 时 deleted_json 已是最终集合；同时待删对象标记 `DELETING` 状态在 23 的 `payloads` DDL 中不存在（22 §13.1 描述对象状态机 ACTIVE→RETIRED→DELETING→DELETED，但 23 payloads 无 state 列、blob_files 只有 referenced/pending_delete/deleted 三态），两文档对象状态机不一致。P2 但需在冻结前对齐（至少说明 payloads 行直接删除、无 DELETING 列；blob_files 状态机承担外部文件部分）。
- **P2-34** 22 §13.1 “GC 记录每个被删对象（payload id/hash/size/kind/引用）” vs 23 `gc_runs.deleted_json` 自由 JSON；定义 deleted_json schema 与大小上限（大批量删除可能很大，建议写 `args`/payload 引用或分块 gc_runs）。
- **P2-35** `MarkBlobDeleted` 的 `paths[]` 无上限/IN 分块（同 P2-7）；path 为相对路径（23 §1.1 `<filesDir>/context_spill/...`），但 `blob_files.path` 存相对/绝对未定（建议相对会话目录，避免路径泄露/移动）；`UnlinkBlobs` effect 的路径来自 adapter，需校验不允许越出 spill 目录（安全）。

---

## 4. 必须修复后才可进入宿主可执行模型的清单（冻结前）

按最小修订项列出（对应 finding）：

1. **effects 幂等/一次派发规则**（P0-1、P1-6、P1-16、P1-17）：txn_ledger 重放/业务键幂等/状态同 hash 幂等一律 `effects=[]`；`SendRequest` 仅首次 committed 的 armed transition 派发；`StartToolCalls` 仅 CompleteAttempt 首次提交派发；冲突审计独立事务；幂等检查顺序在各命令 pre 最前。
2. **CommitUnknown 与恢复 sweep 的唯一顺序**（P0-2、P1-23）：任何重开先抢 epoch+RecoverStore；禁止从账本重放 effects；prepared 未发送的安全重发链写成伪代码（新 BeginRun→新 Prepare→新 attempt→Arm）。
3. **WorkingState 活性**（P0-3、P0-4、P0-5、P1-10、P1-14）：host/model atom 生命周期与 prune；`maxAtoms×atomBudget ≤ stateTokenBudget < summaryMaxOutputTokens` 联动；handoff 内 state/summary/retained/模板可加总分配；retained 预算在 state/summary 定后重算；长用户硬约束的 verbatim pinned 机制；availability 降级或只读二选一。
4. **PrepareSampling 归一化决策表**（P1-1、P1-14、P1-25）：idle/manual/force/safeCut/estimate 的布尔表；`>` vs `≥` 统一；`compact_blocked` 下 manual/retry 行为；options 校验夹取。
5. **compaction 状态/审计/失败路径**（P1-2、P1-3、P1-4、P1-8、P1-9、P1-19、P1-30、P1-31）：删 `summary_delivery_unknown` 或补枚举；非阻塞规则；CancelRun 与 CancelCompaction 职责；arm 前失败命令；Arm merge/分列；job 固化 limits/prompt/policy+metrics；RecordCompactionOutput 幂等前置+responseHash 必填；validator 预加载/事务边界。
6. **继承与不变量**（P1-11、P1-24、P1-27、P1-28、P1-29）：继承 manifest/state 跨 branch 的 parent 不变量修订；archived branch 可受控追加；host atom 回显规则唯一；hardConstraints/objective 权威规则唯一；审计列/唯一约束补齐。
7. **GC 闭包完整性/保留策略**（P1-12、P1-13、P2-33）：显式 payload refs 或全列枚举测试；retention/归档/512MB 预算；payloads 状态机与 22 对齐。
8. **SQL/RDB 落地**（P1-20、P1-21、P1-22、P2-7、P2-8、P2-9）：初始化幂等/三态；INSERT…SELECT 行数校验方式；DDL 逐条；payload_hash 字段集合；内部命令 epoch/txnId；IN 分块/空集防护；`querySql` 事务内读规则。
9. **epoch fencing 落点**（P1-18、P2-17、P2-19）：命令信封 actorEpoch + attempts/tool_calls epoch 列 + 所有回调 pre；删除或定义 `branches.epoch`/run_generation。
10. **预算/估算与窗口**（P1-15、P1-32、P1-35、P2-14）：safeCut 预算用元数据上界；Arm 按 kind 取窗口/输出；safetyTokens 默认；外部估算前提与证明；协议 wire 开销说明。
11. **注入/编码细节**（P1-34、P1-26、P2-5、P2-23）：UTF-16 code unit 统一、lone surrogate 拒绝、offset 单位；22/24 输出契约统一；tool_result meta 枚举；inputs.sourceKind 列或 kind 枚举。

## 5. 可延后（不阻塞宿主模型第一版，但需登记）

- P2-1..P2-6（retained 条件/死参数/错误码/limits 记录/22 meta 措辞/AUTOINCREMENT 说明）
- P2-10、P2-12、P2-13（分页/摘要算法/状态 digest 规范与向量；宿主模型可以先用简单版本，但需冻结接口）
- P2-15..P2-18、P2-21（命名、版本字段、seq 语义）
- P2-22（catalog owner/擦除备份恢复入口；隐私擦除实现后置，但 catalog 初始化与单写者必须在打开流程写明，否则多会话实现必撞锁——建议列为 P1 边界）
- P2-24..P2-32（status 转移、summary 模型回退、pricing、时钟、空 recovery 行、delivered 文案、blocked 复位、RecoverStore 待办语气、工具预算小窗口）
- P2-33..P2-35（GC 审计 JSON schema、path 相对/安全；冻结前至少统一 payloads 对象状态机措辞）

## 6. 已核对/攻击后未成立的疑点（避免主线重复劳动）

- **safeCut 合法性 vs 继承 manifest**：旧 manifest 的 covered 在旧 history 上是合法 cut；rollback 新 branch 前缀 item id 完全相同、seq 对应一致，故 `covered ≤ forkSeq` 的继承 manifest 的 covered 在新 branch 上仍是合法 cut；`chooseSafeCut` 要求新 cut > covered 且合法 → 自洽（只要不变量 #11 的跨 branch 继承例外修好，P1-11）。
- **rollback 继承 WorkingState 的 refs**：refs 指向共享前缀 item，在新 branch 前缀中 item id/内容相同；`covered ≤ forkSeq` 保证 refs 均在共享前缀 → 可用（但 availability 缺失与“evidence 不继承”措辞需按 P1-10/P1-11 修）。
- **`INSERT ... SELECT` 在 Node/SQLite 可用**（research/29 列 INSERT 白名单；宿主模型可直接用）；**partial unique index（`WHERE state='running'`）、CHECK、`AUTOINCREMENT`、`IS` 参数 null-safe 比较、标量 `MAX(a,b)`** 在 SQLite 3.50.4 宿主可用，设计也未见依赖 RETURNING / ON CONFLICT REPLACE / 外键 cascade / VACUUM / SELECT-in-execute；仅需在目标设备版本做能力探针（尤其 partial index 与 DDL-in-tx）。
- **`txn_ledger` 先查后写**在单写者+同事务 SELECT 下可行（research/29 §7.1 已给骨架），前提按 P1-6 写清事务内检查与 rollback。
- **`delivered_seq` 只由成功 turn attempt 推进且等于 max(head_seq)**：无命令在别处修改它；归档 branch 晚封口不改它；新 branch=0；与不变量 #7 一致（除 UI 文案 P2-29）。
- **Prepare 物化 + attempt prepared 原子、prepared→failed_pre_send 保留已物化输入**：一致；安全重发链需补规范（P1-23）。
- **工具批次 `assistant(calls) → sealed 后按 ordinal 追加 results`、Cancel/Rollback/Recovery 的 pending/executing/unknown 映射**：三处（22 §7.3、23 §3.2、§4.9/§4.17）语义一致；唯一执行的例外是 archived branch 封口需在 P1-24 明确。
- **`ROC` 安装 CAS 的字段（branch epoch/head/current_manifest）**：在单写者下 head 相等 + items 不可变足以推导前缀相同；22 原先要求的前缀 hash 在 23 未落表——要么按 P1-19 加 prefix_hash，要么删 22 承诺；非功能错误但需对齐。
- **compaction stale 的 base CAS 在单写者下基本不可达**（job 运行期无合法 history append：无 turn attempt、无 open batch；唯一能改 B 的是 rollback，而 rollback 先 Cancel 掉 job）→ 保留为防御性检查 OK，但不能作为“不可达就不测”的理由；需负对照强制注入（模拟视图分叉/外部篡改）触发 stale 路径一次。
- **`recovery_runs` 当前 DDL 没有 finished_txn**（任务清单中的这一句在快照中不成立；finished_txn 只属于 tool_calls；recovery_runs 实际缺的是 finished_at/actor_epoch，已记 P1-29）。
- **`CancelRun` step 4 不再用 `active_run_id=:runId`**（新版改为只按 state_version；旧快照的 null-runId 0 行 bug 已在文档修订中消失）；仍需 P2-19 的归属断言。
- **`summaryMaxOutputTokens` 在 24 新版已定义**为 `min(4096, summaryContextWindowTokens − 预算输入估算)` 且受 provider max output 约束（旧快照未定义的问题已消失）；但与 stateTokenBudget/maxAtoms 的联动仍不成立（P0-3）。

---

## 7. 复现/宿主模型最小测试向量建议（供 design/25 或模型测试直接用）

1. 同一 `SendArmed` txnId 重放 + 同 attempt 新 txnId 同 hash 重放：HTTP send 计数 = 1；attempt.state 保持 armed。
2. CommitUnknown 注入（commit 落盘后抛错）：重开→epoch +1→RecoverStore：SendArmed 的 attempt 必须 delivery_unknown 且无 SendRequest；CompleteAttempt 的 tool calls 必须 aborted 且无 StartToolCalls；txn_ledger 有行、视图一致。
3. 40 个继承 atom（含 host atoms）→ 新 host atom 安装成功（默认 limits 修正后）；160 atoms 时第 2 次压缩不得永久 blocked。
4. 300-token 用户硬约束连续 3 次压缩后仍以完整 verbatim 出现在 packet/retained（P0-4 方案落地后）。
5. 默认 effective=100000 参数下，state 接近 stateTokenBudget 的候选校验通过（P0-5 修正后）。
6. idle + compact_requested=1 + force=0 + estimate>threshold + safeCut 不存在 → 期望 BLOCKED_BUDGET（不是 NO_WORK）。
7. `CancelRun` on idle manual compaction job：按冻结后的规则（允许取消或返回 NO_ACTIVE_RUN 只允许 CancelCompaction）。
8. 封口后再重放同一 RecordToolResult 同 hash → 幂等成功（非 NOT_EXECUTING）。
9. `RollbackTo` 继承 manifest 后在新 branch 压缩安装：invariant 全过（含 parent 跨 branch 例外）。
10. GC 前 sealed batch 的 args/reasoning payload 仍在（闭包测试）；GC 后无 dangling payload 引用（全表扫描）。
11. 初始化崩溃注入（DDL 提交前/表已建但 user_version=0/PRAGMA 后）：重启按三态收敛，不出现 create-table-exists 永久失败。
12. 超限输入 external 用 sizeBytes 上界：`estimateExternal=ceil(bytes/2)+8` 与真实 est_v1 一致（随机字节/emoji/ASCII 符号/控制字符 fuzz）；并验证 Arm 硬门在 summary 模型窗口下按 kind 取值。
13. 16KB+ 候选输出/40 atoms → `E_TOO_LARGE`/`E_OVER_BUDGET` 的可诊断反馈与不消耗 fail_count（或按冻结规则）。
14. 同一 provider `responseId` 重投到两个不同 attempt：按 P1-29 的唯一性策略验证拒绝/审计。

---

*本审查是独立对抗审查，不修改任何设计/代码；上述行号基于 2026-12-31 审查期间文件快照（design/22 673 行、design/23 814 行、design/24 389 行），主线仍在编辑中，若与最新文本不符请以章节语义为准并在修订时复核对应 finding 是否已关闭。*

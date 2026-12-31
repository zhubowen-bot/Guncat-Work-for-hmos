# 37 — research/35 关闭复核（Round 4 修订 B）

时间：2026-12-31 UTC
复核者：独立对抗审查子代理（`v5-spec-attack`）
复核对象：`design/28-v5-spec-amendments-b.md`（182 行）、`research/36-review-35-disposition.md`，以及同步后的 `design/22`（674 行）、`design/23`（826 行）、`design/24`（374 行）、`design/25`（185 行）。
口径：`design/28 §0/§4` 声明覆盖 22-27 的冲突文字。本复核分两层：**规范层**（28+已改的 24 step1-7/23 命令 SQL 是否解决了 35 的 finding）与**实现层**（24/22/23/25 是否真正同步；旧句是否会误导宿主模型实现者）。

## 0. 结论

**没有新 P0；P0-N1 已关闭。** 但 **P1 未全部关闭：4 个 P1残余 partial（P1-N1/N2/N3/N4）+ 3 个新/暴露的 P1（N6 全局 E_OPTIONS 误伤普通采样、N7 Prepare 容量检查拿不到 base 状态文本、N8 容量失败无限重试成本）+ 一组"§10 声称已同步但实际未改"的漂移（P1 机械清理，其中 24 §3.4/§4.1/§5.1 直接决定 prompt/预算实现）**。因此：**P0 clean；不建议在清掉 P1-N1/2/3/4/N6/N7 与 24/22/23/25 旧句之前冻结宿主模型实现**；核心状态机/effects/恢复/改 tool 等已关闭项可并行开工。

| 项 | 判定 | 一句话 |
| --- | --- | --- |
| P0-N1 user_quote 回显 | **closed** | 28 §1 + 24 §3.1 L126/§3.2 step3 L141/step5：模型所有 atom 写 `authority:"model"`；继承不可变比较 `{family,text,refs}`（不含 authority）；宿主保留 base.authority；prompt 需补充（24 §3.4 旧句仍缺，P2 漂移）。 |
| P1-N1 预算/容量 | **partial** | 永久 blocked 循环已改为 `BLOCKED_STATE_CAPACITY`/容量错误不计次；残余：①默认 userQuoteCap=0.4×stateAlloc（handoff=12000→2400 tokens）是硬上限且 v1 无移除路径，长约束稍多即确定性阻塞压缩；②summary 模型 maxOutput<`2*stateAlloc+summaryAlloc+1024`(=14464) 时默认 options 直接 `E_OPTIONS`，未自动下调 handoff；③`summaryMaxOutputTokens` 默认公式里的 `inputReserve` 未定义且与 chooseSafeCut 循环依赖；④容量失败不计次但每次仍真实调用摘要模型 → 无限重试成本（见 N8）。 |
| P1-N2 maxAtoms/refs | **partial** | 显示截断 120 code unit、stateRender/stateJson 双门、264/atom 公式、maxRefs=2 已写入；但 `perModelAtomBudget` 按 `ceil(120/2)=60 tokens/ref` 计，**est_v1 对 CJK 是 1 token/code unit → 120 CJK 字符 ref=120 tokens，refs 被低估 2×**：per atom 实为 120+2×120+24≈384，maxAtoms=9 可致 ~3456 > modelCap 2400；另 stateJson 含完整 480 字符 quote 未纳入 maxAtoms（仅 E_TOO_LARGE 非计次兜底）。 |
| P1-N3 estimateProjectionUpperBound | **partial** | §4 给了逐项公式，但两处字段不存在/错位：`payloadMeta(manifest.working_state_id)`——working_state_id 是 `working_states.id` 而非 payload id，须 `workingStates.get(...).payload_id`；`manifest.retainedRefs` 不是 manifests 列（实际是 `retained_item_seqs_json` 数组，需经 branch_items→items→payload_id 解析）。24 §5.1 仍旧 `estimateProjection` 版本。 |
| P1-N4 CommitUnknown 作废 | **partial** | Prepare/SendArmed 作废规则已写（28 §9）；但“简单规则”把 `RecordCompactionOutput` 也按“attempt 恢复后不在 prepared/armed → INVALIDATED”处理：已 committed 的 installed（attempt completed）或 failed_validation/stale 结果都是**有效终态且 RecoverStore 不会改它们**，却被该句判为 INVALIDATED，与同段“已 installed 的 manifest 仍有效…重建只读结果”矛盾。 |
| P1-N5 recovered_prepared 不计次 | **closed** | 28 §8 + 23 §4.7 L559/§4.17 L684/L687：prepared 的 pre_send 与 recovered_prepared 不计次、不 blocked、保留 flags；armed 传输/unknown/recovered_summary_unknown 计次；全部 job 终态写 metrics。 |
| P1-15 预加载/继承 refs | **closed** | 28 §5 + 24 step4 L144：继承 refs 只查 itemId/seq/payload 元数据，不重读不重验 quote；新 refs 精确校验；预加载键集明确；actor 串行不交错；4MiB→BLOCKED_BUDGET。残余 P2：28 §5 “external 文件若已知存在？”问句；继承 ref 判定“seq ≤ forkSeq 或本 branch 项”宜统一为 ≤safeCut/共享前缀。 |
| P1-12 payloadRefs 视图 | **closed** | 28 §6 + 23 §5.3 L745 `payloadRefs`；request/arm meta 结构化 `payloadRefs:[{payloadId,kind}]`；不变量递归扫描 `*PayloadId`。残余 P2：25 §1 request_meta 样例未同步 payloadRefs 字段。 |
| P1-22 内部 txn/epoch | **closed（规范）** | 28 §7 定义 init(epoch=0)/claim(newEpoch)/recover(epoch,seq)；#16 改为历史≤当前。残余 P2 漂移：23 §5.1 L711 仍“初始化 writer_epoch=1”；23 §6#16 L774 仍旧句；23 §2.1 L372-376 无 `recover_attempt_seq` 键；28 §7 recover 句带两套 txnId 方案与“主流 ledger”笔误。 |
| P1-30 job 全终态 metrics | **closed** | 28 §8 + 23 §4.7 L559、§4.9 L576、§4.13 L648/654、§4.14 L663、§4.17 L684 均补 metrics_json；容量/取消/恢复/传输/安装/迟到/stale 全覆盖；27 §4.2 旧列表被 28 覆盖（P2 漂移）。 |
| P1-27 旧句 | **partial（漂移）** | 23 §4.8 已同步幂等；但 24 §2.3 同时存在 L108“不再有缺 host id→E_BASE_ATOM_DROPPED”与 **L116 仍旧句“输出中缺 id → E_BASE_ATOM_DROPPED”**（同文件自相矛盾，P2 但需删）。 |
| P1-17 / 23 §4.8 | **closed** | 23 §4.8 L567 已幂等最先 + 不拼 error_message。 |

---

## 1. 仍需修（按建议优先级）

### P1-A（新）全局 `E_OPTIONS` 门会误伤普通 turn 采样
28 §2.1 L44：`require systemPromptTokens + toolSchemaTokens + handoffTokenBudget + 256 <= threshold else E_OPTIONS`，写在“Prepare 归一化（Prepare 冻结到 job.options_json）”里，**没有限定仅在 needsCompact/创建 compaction job 时**。`threshold=(context−maxOutput−safety)*0.85`，`handoff` 默认 min(0.3*effective,12000)。
**反例**：context=8192、maxOutput=2048、safety=1024 → effective=5120、threshold=4352、handoff=min(1536,12000)=1536；system=1500、tools=1200 → 1500+1200+1536+256=4492>4352 → E_OPTIONS。但实际普通 turn：system+tools=2700 + history 1000 + output 2048 + safety 1024 = 6772 ≤ 8192，完全可发。按现文字该配置**任何 Prepare 都返回 E_OPTIONS，连不压缩的采样也做不了**。
**修**：把 handoff-fit 校验移到“needsCompact 且 safeCut 存在、将要建 job”分支（或对 turn 只做 `estimate ≤ threshold` 与 Arm 硬门）；E_OPTIONS 只针对压缩配置；Turn 与 compaction 的 options 校验分开写。

### P1-B（新）Prepare 的 base 容量检查需要 base WorkingState 文本，同步 reducer 拿不到
28 §2.2 L64：“在 Prepare 创建 job 前，actor 由 base WorkingState（若存在）计算 `baseUserQuoteTokens`、`baseHostTokens`（按 packet 渲染规则估算…）”。但 23 §5.3 CommittedView 的 `workingStates: Map<id,WorkingStateRow>` 只有 payload_id/state_hash（无解析后 snapshot/文本）；Prepare 无预加载步骤（23 §1.3 的 PreloadedText 仅写 RecordCompactionOutput 等校验）；reducer 纯同步不能读 payload。**结论**：该容量检查按现规范不可实现。
**修**（二选一）：(a) Prepare 入口也在短只读事务预加载 base working_state payload 文本（路径同 28 §5；inline 单行）；或 (b) 安装 WorkingState 时把 `userQuoteRenderTokens/hostRenderTokens/modelRenderTokens/totalRenderTokens` 存入 `working_states` 新列（或 manifest.metrics_json 结构化）供 Prepare 直接读。推荐 (b) 更快且可审计。

### P1-C（新）容量失败不计次 → 无限重试成本
28 §2.2 L65：容量类错误 {E_OVER_BUDGET,E_STATE_CAPACITY,E_TOO_LARGE} → job failed(error_class='capacity')、不递增 compact_fail_count、保留 flags、返回 CAPACITY_REJECTED，“下次 Prepare 可重试…若连续容量失败，UI 可取消”。**反例**：模型多次输出超容量候选（或 `E_TOO_LARGE` 因 stateJson 超 summaryMaxOutput），每次 Prepare 都建新 job + prepared attempt，orchestrator 每次真的调用摘要模型（计费），无 fail_count 上限也无自动停机，只能用户手动取消；长程/成本目标被破坏。
**修**：另设容量连续失败计数（如 `capacity_fail_count`，与 transport/validation 的 `compact_fail_count` 分开），达 N（默认 2–3）后返回确定性 `CAPACITY_BLOCKED` 并要求改 options/prompt（或 orchestrator 见 `CAPACITY_REJECTED` 自动停止重试直到 options/模型变化）；至少 orchestrator 规范写“收到 capacity 不自动再 Prepare”。

### P1-D（残余 N1）容量上限与默认配置
- **userQuoteCap 硬天花板**：默认 handoff 上限 12000 → stateAlloc 6000 → userQuoteCap=2400 tokens；summaryMaxOutput 默认 cap 16384 又限 handoff ≤ ~13714 → userQuoteCap ≤ ~2743（除非 options 显式把 summaryMaxOutputTokens 提到 >16384 且摘要模型确支持）。`user_quote` 不可退役/supersede，v1 不提供移除；**超过 ~2400–2743 tokens 的用户硬约束后 Prepare 永久 `BLOCKED_STATE_CAPACITY`**（确定、不计次，但压缩与后续采样永久阻塞，UI 只能提示提高 handoff/窗口或归档）。目标“数百步硬约束不丢”对约束较多任务不成立。这是产品容量决策而非隐藏死锁，但需在冻结时明确接受或提高默认（如 stateAlloc 内 userQuoteCap 0.5–0.6、handoff 上限与 summaryMaxOutput 联动解除 16384 硬帽），并提供显式移除/归档路径。
- **默认 summary 输出不足**：上下文/handoff 默认按窗口推导，但 `summaryMaxOutputTokens` 依赖摘要模型真实 maxOutput。若摘要模型 maxOutput=4096/8192 而 options 未下调 handoff → E_OPTIONS（不是自动推导）。默认参数应**自动夹取**：`handoffDefault = min(0.30*effective, 12000, floor((availSummaryOut−1024)/1.12))`（并保持 ≥1024，否则 E_OPTIONS），或至少明确规定 orchestrator 必须按摘要模型输出预算计算并传入 handoff；否则“常见 8k 摘要模型 + 默认窗口”开局即 E_OPTIONS。
- **`summaryMaxOutputTokens` 默认公式的 `inputReserve` 未定义**（28 §2.1 L57：`min(summaryContextWindowTokens - inputReserve, summaryModelMaxOutputTokens, 16384)`）：inputReserve 应是 chooseSafeCut 选定的输入估算，而 chooseSafeCut 的可行域又依赖 `summaryMaxOutputTokens` → 循环。建议直接定义为 `min(summaryModelMaxOutputTokens, 16384)`（输出上限），chooseSafeCut 再用 `promptInputEstimate + summaryMaxOutputTokens ≤ summaryContextWindowTokens` 求可行 cut；不要用未定义的 inputReserve。
- **Long constraint 完整性**：拆分“不要求覆盖全文”+ 模型可只引用部分段，validator 不会发现大约束被截半；至少加“对 base/新 user 消息若作为 user_quote 引用则必须覆盖该消息中用户声明的约束段”的校验或产品明示。

### P1-E（残余 N2）refs CJK 预算低估
28 §3 L77：`perModelAtomBudget = 120 + maxRefsPerAtom(2)*(ceil(quoteDisplayChars/2)=60) + 24 ≈ 264`，`maxAtoms=floor(modelCap/264)`=9（modelCap 2400）。但 est_v1 对 CJK/全角每 code point 1 token；`quoteDisplayChars=120` UTF-16 code unit → 120 个 CJK 字符 = **120 tokens/ref**，2 refs=240 tokens，不是 120。故最坏 per atom = 120(text)+240(refs)+24+标签 ≈384；9 个即 ~3456 > modelCap 2400。模型按 prompt 公布的 maxAtoms/maxRefs/quote 上限填满 → E_STATE_CAPACITY（不计次，但会触发 P1-C 的重试成本）。
**修**：`refDisplayTokenBudget = 120`（或按 `estimateTokens` 对 120 code unit 文本的最坏上界；最坏就是 120）→ perModelAtomBudget=120+2×120+24=384，maxAtoms=floor(modelCap/384)=6（stateAlloc6000）；同时 `stateJsonTokens` 的预算也要把每 ref 完整 quote≤480 chars（CJK 480 tokens）纳入上限说明，或在 prompt 限制“满 480 字符的 quote 最多 N 条”，否则“field limits 可同时满足”不成立。

### P1-F（残余 N3）estimateProjectionUpperBound 公式两个字段错误
28 §4 L90 `payloadMeta(manifest.working_state_id).sizeBytes`：manifests.working_state_id → working_states.id；应 `payloadMeta(workingStates.get(manifest.working_state_id).payload_id).sizeBytes`（或 manifests 直接存 working_state_payload_id）。L92 `manifest.retainedRefs`：不存在该列/字段；应为 `retained_item_seqs_json` 中的 `{seq,itemId}` → `branchItems[branch][seq]` → `items[itemId].payload_id` → `payloadMeta(...).sizeBytes`。按字面实现会取到 undefined/0（低估、少算 state/retained）或断言失败。另 24 §5.1 仍旧 `estimateProjection` 描述（P1 漂移，见下）。

### P1-G（残余 N4）CommitUnknown“简单规则”误伤 RecordCompactionOutput 有效终态
28 §9 L153-154：先写“已 installed 的 manifest 仍有效…才允许重建只读结果”，再写“简单规则：PrepareSampling/RecordCompactionOutput 的 txn 若其 attempt 恢复后不在 prepared/armed，禁止重建计划；返回 INVALIDATED”。**RecordCompactionOutput committed 后**：installed → attempt=completed、job=installed；failed_validation → attempt=failed_validation、job=failed；stale → attempt=rejected、job=stale；RecoverStore 只动 prepared/armed/running，**这些终态不会被恢复改变**。按“简单规则”因 attempt 非 prepared/armed 一律 INVALIDATED，orchestrator 会误以为安装/失败结果作废（实际 installed manifest 已生效），并可能再触发冗余压缩。
**修**：把作废规则限定为“**被 RecoverStore 改变了状态的** txn 对象”：PrepareSampling（prepared→failed_pre_send/cancelled_pre_send）、SendArmed（armed→delivery_unknown）、完成但 batch/call 被改的 CompleteAttempt 等；RecordCompactionOutput 的 installed/failed_validation/stale 均为终态且未被恢复改写 → 从 attempt/job 行重建原终态结果（含 reasons/installed）。仅当尝试/任务在恢复后状态与该 txn 写入后的预期不一致时才 INVALIDATED。

### P1-H（漂移，必须清）24/22/23/25 与 28 不一致的旧句清单（§10 声称已改但实际仍在）
- **design/24**：
  - §3.4 L167 prompt 仍“不输出支持性/权威字段”，未写“每个 atom 必须含 authority:"model"”（28 §1/§10 要求）；L175 limits 样例仍 `maxAtoms:18, maxRefsPerAtom:3, maxHostAtomsPerFamily:6, maxHostAtomsTotal:12`（28：9/2/3/6）→ prompt 若照此生成，模型按错上限输出。
  - §3.3 L162 错误码表缺 `E_STATE_CAPACITY`（28/23 已用）。
  - §4.1 仍写“摘要输入预算校核（design/27 §3.3…）`estimatePayloadUpperBound`”，未换 28 §4 的 `estimateProjectionUpperBound`；`tailKeepTokens` 旧句仍在（28 §10 删除）。
  - §4.2 仍引 design/27；§4.3 L258 仍带“quote 前80 chars?/完整 quote 会耗 token?”等未决问句（28：显示前 120 code unit + 省略/短 hash；完整存 JSON）。
  - §5.1 L295 仍“以 design/27 §3.3 为准”；L301 仍旧 `estimateProjection`（未替换为 28 §4 上界公式）；L296 仍“遍历 UTF-16 码点”（应 code point）。
  - §6 L342 仍“`before`…（含 pending 输入? 记录）”，未写 pending 单列不计 saved（28 §8）。
  - §8 L368-373 未决点 3（160×160）与 4（summary 默认待冻结）过期。
  - §2.3 L116 旧 host 缺 id→E_BASE_ATOM_DROPPED 与 L108 矛盾（见 P1-27）。
- **design/23**：§5.1 L711 仍“初始化 writer_epoch=1”（28 §7：init=0，claim 后=1）；§6#16 L774 仍旧“actor_epoch 与 meta.writer_epoch 一致”；§2.1 无 `recover_attempt_seq`；§4.4 L506/516 仍引 design/27 与旧 `estimateTokens`，未写 E_OPTIONS/BLOCKED_STATE_CAPACITY/子配额；§4.13 L647 仍“design/27 §3 冻结规则”（应 28 §2-4）。
- **design/22**：§8.2 L353 仍带“不阻塞常规采样？需记录；见 §8.4”；§5.3 L220 手动无新内容清 flag 未限 `active_run IS NULL`（28 §2/27 §4.1 要求）；§6.1/§11/§12.3 未同步 27/28（挡住 FailAttempt(prepared)、arm_meta、commit-error 重开、spill 缺失只读）。
- **design/25**：§1 L44 仍 `>= thresholdTokens`（27/28 统一 `>`）；§2.1 L68 仍“设计：…?…**将此规则补入 design/23**”TODO；§7#4 仍“summary 默认推导需冻结”（28 §2.1 已冻结）；§1 request_meta 样例无 `payloadRefs` 结构化字段（28 §6）。
- **28 自身**：§7 recover 句“或 `internal:recover:<epoch>:<attempt_count>`；规范：…`<epoch>:<seq>`”两方案并存；“存在的主流 ledger 行”应为“所有 ledger 行”；§2.1 `inputReserve` 未定义；§2.2 `baseIrreducible` 未定义。

---

## 2. 关闭情况总表（相对 35）

- P0-N1 — **closed**
- P1-N1 — **partial**（P1-D）
- P1-N2 — **partial**（P1-E）
- P1-N3 — **partial**（P1-F）
- P1-N4 — **partial**（P1-G）
- P1-N5 — **closed**
- P1-15 — **closed**（残余 P2）
- P1-12 — **closed**（残余 P2）
- P1-22 — **closed（规范）**（残余 P2 漂移）
- P1-30 — **closed**（残余 P2 漂移）
- P1-27 — **partial（24 L116 旧句仍在）**
- P1-17/23 §4.8 — **closed**
- 新 P1：P1-A（全局 E_OPTIONS 误伤 turn）、P1-B（Prepare 基态容量缺少文本输入）、P1-C（容量失败无限重试成本）、P1-H（跨文件漂移簇）

## 3. 是否还有阻塞宿主模型第一版的 P0/P1

- **P0：无。** P0-N1 关闭；P0-1/2/5 上轮已关闭；P0-3/4 的原始活性问题已由子配额+确定性阻塞+容量不计次消除（残余为产品容量上限，不是死循环）。
- **P1：有，且应修完再冻结实现。** 必须修：**P1-A（否则小窗口/大 tool schema 连普通采样都 E_OPTIONS）、P1-B（否则 Prepare 容量检查不可实现）、P1-F（否则 estimateProjectionUpperBound 取错字段）、P1-E（否则按 prompt 上限输出即超 modelCap）、P1-G（否则已安装结果被误报 INVALIDATED）、P1-D（默认配置 E_OPTIONS/约束容量上限至少要有自动推导或产品明文）、P1-C（否则成本无限）**。P1-H 是机械同步（但 24 §3.4/§4.1/§5.1 的旧值会直接导致 prompt 与预算实现错误，应作为 P1 清理）。

## 4. 建议的 Round 5（最小、机械）

1. 28 §2：把 handoff-fit/E_OPTIONS 限定在 needsCompact；定义 `summaryMaxOutputTokens`（去掉 inputReserve 循环）；默认自动夹 handoff；`userQuoteCap` 默认/上限与产品裁决（至少明确 2400 tokens 上限与 UI 路径）；容量失败加独立计数/自动停机。
2. 28 §6/§2.2：Prepare 的 base 容量读取给可实现路径（建议 working_states 存 render tokens 或 Prepare 预加载 base state 文本）。
3. 28 §3：refs 最坏 token 改 120/ref（或渲染截断到 60 code unit），重算 maxAtoms；把 stateJson 完整 quote 约束写进 prompt/limits。
4. 28 §4：修 `working_state_id`→`payload_id`、`retainedRefs`→`retained_item_seqs_json` 解析；24 §5.1 同步。
5. 28 §9：作废规则限定“被恢复改写的对象”；RecordCompactionOutput 终态重建。
6. 一次性同步 24 §3.3/§3.4/§4.1/§4.2/§4.3/§5.1/§6/§8、22 §5.3/§6.1/§8.2/§11/§12.3、23 §2.1/§4.4/§5.1/§6#16、25 §1/§2.1/§7，并跑漂移检索（160/6、18、maxHost 6/12、0.65/0.7、≥ threshold、含 pending 输入?、summary_delivery_unknown、design/27 §3.3 预算、旧 estimateProjection）必须为空。
7. 宿主模型新增回归：P1-A 小窗口 turn 成功；P1-B base 容量检查；P1-C 连续容量失败停机；P1-E CJK refs 9→maxAtoms 修正；P1-G installed 结果经 CommitUnknown 返回 installed；P1-H 漂移脚本。

---

*复核基于 2026-12-31 上述行号快照；28 为最高优先规范，故 24/22/23/25 的旧句在规范上被覆盖，但实现者按旧文件写 prompt/validator 仍会出错，故列为必须同步的 P1-P1-H。*

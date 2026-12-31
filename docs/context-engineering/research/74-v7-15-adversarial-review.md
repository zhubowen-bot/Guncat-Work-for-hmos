# 74 — Lean v7.15（design/32 @`68f6793`）独立红队复审：73 号闭合度与残余反例

时间：2026-12-31 UTC（Round 35）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `68f6793`，正文 v7.15，658 行）；`design/33-validation-system-design.md`（270 行，§9h/§9i）；`research/73-v7-14-adversarial-review.md` 已归档；README 更新。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.15 对 73 的修订主体落地：`COMPACTION_REQUEST` 恢复为 1..2..3..4；§3.2/§3.4 输出上限唯一、plan_json 字段补全（activeFactIds/memoryFactIds/evictedPlannedFactIds/minSummaryOutputTokens/requiredPinnedRefTokens/summaryCorrection*/factAlias*/summaryCorrectionOmitted）；`effectiveSummaryMaxOutput`/旧公式清除；纯 marker 合法行/未知 bracket 全局拒；`taskCompleteLine` 去 bullet 正确识别；factAliasMap 改为全 lineage 图并过滤 `plan.memoryFactIds`；plan `activeFactIds` 与 `memoryFactIds` 分离、安装 citedFactIds 禁驱逐/finalRenderedFacts 退休；§4.8/§11 同步也部分处理。**但仍有 3 条技术性 P1**：`meaningfulText`/`taskComplete` 仍可被短占位组合与“task complete 加尾注”绕过；§3.4 step9/M_new/checkpoint 仍保留旧 facts 驱逐语义（可驱逐 cited fact）；prompt 规格仍写“每个 active fact”，与 `allowedFactIds=plan.memoryFactIds` 冲突（evictedPlanned facts 会被展示后被 validator 拒）。**P0=0；技术性 P1=3；门禁 P1=1；仍阻塞开工。** 本文件不是通过证书。

---

## 0. 73 号 P1 闭合度

| 73 项 | v7.15 处理 | 判定 |
|---|---|---|
| P1-73-1 COMPACTION_REQUEST/plan 构造 | §3.1 111/112/113 行恢复 1 `BLOCKED`、2 `COMPACTION_REQUEST`、3 `TURN_PLAN`、4 `NO_WORK`；plan/attempt/profile_hash/projection/request_digest/compactions_in_run/promptSpec 重建写回；摘要宏 bullet 删除 | **关闭**（与 §3.4 字段一致）；step④ hint-null 分支 P2 |
| P1-73-2 单一输出公式/plan 字段 | §3.4 180 行改唯一公式；182 行 plan_json 唯一字段补全；§3.2/§3.6/Record/198 用 plan 值；effective 别名清除；9000/1M→8192、200→BLOCKED、32k→4800、planHash 覆盖 | **关闭**（§4.8 旧名/旧枚举 P2；`summaryPromptEstimate` 只算 actual prompt 一次） |
| P1-73-3 纯 marker 被误拒 | 283 行 section 规则：references/findings/artifacts 纯合法 marker 行合法；constraints 纯 pinned marker 合法；decisions/failures 需 meaningful；taskComplete realEvidence（纯 `[item]/[fact]/[artifact]/[file]` 算，纯 `[unverified]` 不算） | **关闭**；`decisions/failures` 纯 marker 仍不允许（设计意图）；constraints 无 pin 纯 `[unverified]` 仍合法（语义空）；P2 |
| P1-73-4 近空/占位/taskComplete | `[foobar]` 全局 invalid；`- none observed.` 非 canonical；`test/abcd/1234/ok/okok` 拒；`taskCompleteLine` 去 bullet 后比较 `task complete`；none 混合/变体归一化 | **部分关闭**：所列简单样例已拒；`a b`/`none x`/`test foo`/`whatever` 及 `- task complete because done` 仍通过 → **P1-74-1** |
| P1-73-5 factAlias 多跳/身份/作用域 | 307–314 行全 lineage 图（所有 retained facts/所有 copied_from 行、所有 superseded 事件）；old ∈ memoryFactIds→identity；BFS 目标仅 plan.memoryFactIds；0/多→null；>256 truncated；aliasText/hash/tokens；validator 只收 memoryFactIds | **关闭**；prompt 315 行仍写“每个 active fact” → **P1-74-3**；Cleanup/fact_prune 与 lineage 行保留、alias 截断行为 P2 |
| P1-73-6 plan facts active/memory/evicted/cited | 111/182 行 activeFactIds（全部 active 冻结）vs memoryFactIds（预算内渲染子集）vs evictedPlannedFactIds；Record STALE active==activeFactIds；331–333 行 cited 禁驱逐、finalRenderedFacts、退休 events；allowed=memoryFactIds | **核心关闭**；§3.4 step9/M_new/checkpoint 仍旧语义、prompt 315 未改 → **P1-74-2/3**；owner 作用域/§4 356 时点 P2 |

---

## 1. 技术性 P1（3 条）

### P1-74-1 `meaningfulText`/`taskComplete` 仍可被短占位组合与“task complete 加尾注”绕过；近空 goal/next_steps 仍可安装

- **事实**（277–288 行）：`meaningfulText(line)` 去掉 bullet/合法 marker/首尾空白/标点后，要求字母≥2 且满足①空白/CJK 分隔 token≥2（每个含字母或数字，且**不全为**占位词），或②CJK≥4，或③字母≥8；**只整行**属于占位集合才 false。`taskCompleteLine` 仅去 bullet/尾随空白/尾随 `.` 后**精确等于 `task complete`** 才算；否则 next_steps 按 `meaningfulSection` 通过。`taskCompleteLine` 才触发 d/f/a 真实证据要求。
- **反例 A（2 token 占位+单字）**：
  ```
  [SECTION goal]
  none x
  [SECTION constraints]
  - none observed
  [SECTION decisions]
  - none observed
  [SECTION findings]
  - none observed
  [SECTION artifacts]
  - none observed
  [SECTION failures_and_open_issues]
  - none observed
  [SECTION next_steps]
  ok y
  [SECTION references]
  - none observed
  ```
  `none x`：整行不在占位集合（归一化后不是 `none observed` 等整句）；token `none`、`x`：各含字母，`x` 非占位词，不全为占位词；字母数 5≥2 → **meaningful=true**。`ok y` 同理（3 字母、2 token、非全占位）。goal/next_steps 通过；其余唯一 canonical none；无 pin；无 item/fact/path；大小通过 → **安装**。`a b`（2 字母、2 token）、`test foo`（4+3 字母；`test` 占位、`foo` 不是，非全占位 → 满足①）、`12 ab`（2 字母、token `12`/`ab`，非全占位）、`none observed x`（3 token，非全占位）同样通过。`none x`/`a b` 没有实际目标/下一步。
- **反例 B（8 字母单 filler）**：`goal: whatever`（8 字母）、`next_steps: complete`（8 字母）；单 token 但条件③（字母≥8）成立；二者均非占位集合；其余全 none → **通过**。`continue`/`finished`/`whatever`/`complete` 均可；`test`/`abcd`/`ok`/`okok` 被拒，但只需换一个 8 字母空词。
- **反例 C（taskComplete 加尾注）**：`next_steps: - task complete because done`（或 `- task complete (done)`、`- task complete; done`、`- task complete!`）不是 `taskCompleteLine`（去 tail `.` 后 != `task complete`）；`meaningfulText` 为真（多 token、字母足够、非全占位）→ next_steps 按 **meaningfulSection** 通过；282 行 d/f/a 要求只在 next_steps=taskCompleteLine 时触发，故不触发。`goal: whatever` / `goal: a b`；constraints/decisions/findings/artifacts/failures/references 全 `- none observed` → **通过**，尽管 next_steps 明示任务完成。`- Task complete because...` 同（taskCompleteLine lowercase 后整句不等）。
- **反例 D（task-complete + 弱 decisions）**：即使 `- task complete` 被正确识别，`decisions: test foo`（非全占位，2 token，meaningful=true）满足 284 行“decisions meaningfulSection”；`findings/artifacts` 均 none；goal `whatever` → **通过**。仅纯 `[unverified]`/纯 none/纯数字被排除，`test foo` 未排除。
- **修**：
  1. `meaningfulText`：整句占位集合外，要求 **每个 token** 不为占位词（`none` + 任意单字应拒）；每 token 至少 2 个字母（或允许词表/停用词之外的词）；或提高条件①为“≥2 个非占位 token 且每个 ≥3 字母 / 总字母≥6”；条件③要求多 token 或允许词表之外（单 `whatever`/`complete` 不应算 goal）；`none x`/`test foo`/`a b`/`12 ab`/`whatever` 纳入负向用例。
  2. taskComplete：任何 next_steps **以 `task complete` 开头**（忽略大小写/尾随标点后）应视为“宣称完成”→触发 d/f/a 真实证据要求；或禁止 `- task complete` 后附加文本（`- task complete` 必须整行精确；其他写法按 `task_complete_statement` 拦截）；`decision` 的“实质”不能仅靠 `test foo`/`whatever`；`task complete because done` 用例加入。
  3. 若产品认为这些短串只能由 Oracle 判语义，应在 §3.6.1/§11.17 明确“结构门只排除明确占位，任意 2-token/8 字母自由文本都放行”，不能再称“近空已闭合”。

### P1-74-2 §3.4 step9/M_new/checkpoint 仍是旧 facts 驱逐语义：若按 §3.4 实现可驱逐 cited fact 并装入 S_new 悬挂引用；§3.6.3 的 cited 保护/finalRenderedFacts/错误码未同步

- **事实**：
  - §3.4 194 行（安装前容量预检）仍写：若 `projectedTokens > hardWindow`，“先收缩 R_user（丢最老组），再**驱逐非 pinned memory facts**（按 §4 优先级/最旧，incomplete），仍超 → 不安装（attempt→failed_validation error_class='capacity'；若因新 accepted 输入导致，error_code='new_input_capacity'…）”。**没有 citedFactIds 禁驱逐、没有 `evictedPlannedFactIds`/`plan.memoryFactIds` 区分、没有 `finalRenderedFacts`、没有 `summary_fact_evicted`**。
  - §3.6.3 330–333 行（v7.15）：安装预检 `citedFactIds ⊆ plan.memoryFactIds`；**禁止驱逐任何 citedFactIds**（即使非 pinned）；只可驱逐 `plan.memoryFactIds \ citedFactIds` 的未引用非 pinned facts；驱逐未引用后仍超 → 不安装，error_code `capacity|new_input_capacity|summary_fact_evicted`；安装成功 `finalRenderedFacts = plan.memoryFactIds \ 本次额外驱逐`，对 `plan.activeFactIds \ finalRenderedFacts` 写 `fact_events('retired')`，M_new 渲染 finalRenderedFacts。
  - §3.4 184 行 M_new 仍写“当前 active Memory Facts 过滤/驱逐后确定性渲染”，未指向 `finalRenderedFacts`/`plan.memoryFactIds`；§3.4 198 行 checkpoint 插入只写 `summary_max_output_tokens`/summary 字段，**未写 `memory_snapshot_json`、`evicted_fact_ids`、本轮 `evictedPlannedFactIds`/额外驱逐/retired fact_events**；§3.4 199 行 `checkpoint_installed` 只泛称 facts evicted/incomplete。
- **反例 A（cited 被 §3.4 驱逐）**：plan.activeFactIds={f1,f2}（均非 pinned），plan.memoryFactIds={f1,f2}；模型输出 findings `[fact:f1]` → citedFactIds={f1}。摘要期间用户 AcceptInput 大 pending；安装预检 projectedTokens>hardWindow。按 §3.6.3 332：f1 不可驱逐；可驱逐未引用 f2；若仍超→失败，不得安装。按 §3.4 194：按 §4 优先级/最旧“驱逐非 pinned memory facts”，若 f1 较旧/优先级低，**可驱逐 f1**，随后安装成功；M_new 无 f1，S_new 仍含 `[fact:f1]`，summary 引用悬挂（f1 被 retired；fact 行仍在但非 active，主模型不可见）；M_new 渲染与引用不一致。两处都是“安装前容量预检”规范，行为相反。
- **反例 B（错误码/审计）**：同一容量场景，§3.4 194 只给 `new_input_capacity`/`capacity`（且 `error_class='capacity'`）；§3.6.3 332 给 `capacity|new_input_capacity|summary_fact_evicted`；实现按 §3.4 永远不会返回 `summary_fact_evicted`，按 §3.6.3 则可能返回；审计/测试不可确定。§3.4 194 也没有 `evictedPlannedFactIds` 退休/额外驱逐的说明；若安装成功，§3.4 198/199 未落 `fact_events('retired')`/`evicted_fact_ids`/`memory_snapshot_json`，但 §3.6.3 333 要求；checkpoint 的 `memory_snapshot_json` 若不更新为 finalRenderedFacts，后续 `fact_prune`（594 行依据 memory_snapshot 引用）与审计会错。
- **反例 C（pinned 超预算/新 pending）**：§3.4 194 末句“pinned+system+tools+raw_tail 超 hardWindow 在 Prepare 已 BLOCKED；不会消耗调用”；但 pending 可在 prepared/armed 期间到达（210 行），安装时 pinned+system+tools+raw_tail+pending 超 hard；§3.6.3 332 会驱逐未引用 facts 后仍超→失败；§3.4 194 未提 cited 保护；同样冲突。
- **修**：把 §3.4 194 替换为**引用 §3.6.3 330–333 的唯一算法**（或直接在此重述）；M_new（184 行）改为 `finalRenderedFacts = plan.memoryFactIds \ 本次额外容量驱逐`；安装 198/199 行显式写 `memory_snapshot_json`（finalRenderedFacts + evictedPlanned + 额外驱逐 + `evicted_fact_ids`/incomplete）、`fact_events('retired')`（含 owner_thread_id、reason='memory_budget'|'capacity'），并统一 error_code 语义（`summary_fact_evicted` 仅当“cited 导致不可驱逐/仍超”还是“驱逐未引用后仍超”，需唯一表）；补“cited 在 §3.4/§3.6.3 两条路径”的反例测试。

### P1-74-3 prompt 规格仍要求列出“每个 active fact”，与 `allowedFactIds=plan.memoryFactIds`/promptSpec“仅 plan.memoryFactIds”冲突；evictedPlanned facts 会被展示后被 validator 拒

- **事实**：
  - §3.6.2 315 行：`prompt` 必须给每个 prefix item 锚点、**“每个 active fact `[fact:<id>]`”**及 pinned source、旧 summary 原文、factAlias table。
  - §3.1 111 行 promptSpec：“`[fact:<id>]` active facts 列表（**仅 plan.memoryFactIds** 且含 pinned source）”；304 行 `allowedFactIds = plan.memoryFactIds`；331 行“prompt 仅展示 plan.memoryFactIds”；182 行 `activeFactIds`（全部 active）与 `memoryFactIds`（渲染子集）分离，`evictedPlannedFactIds = active \ memory`。
- **反例**：当前 active facts f1..f8；按 §4 memoryBudget 选 `memoryFactIds={f1..f6}`，`evictedPlannedFactIds={f7,f8}`。若 prompt 渲染遵循 315 行（“每个 active fact”），prompt 会列出 `[fact:f7]`/`[fact:f8]`；模型在 findings/constraints 合理引用 f7/f8 → Step7 `allowedFactIds=plan.memoryFactIds={f1..f6}` → `unresolved_fact_ref` 拒绝；重试仍因 prompt 显示而可能重复。若 prompt 渲染遵循 111/331 行（仅 memory），则 315 行被违反；实现者面对两条规范无法同时满足。`promptSpec` 的 `memoryFactsSnapshot` 参数也未说明只含 memoryFactIds。
- **额外**：§3.4 184 M_new“当前 active Memory Facts”与 `plan.memoryFactIds`/`finalRenderedFacts` 不绑定；`activeFactIds` 中 evictedPlanned 只用于 STALE，不应进入没有 `[fact]` 列表的 prompt；§3.4 step9 旧条款再放大该不一致（P1-74-2）。
- **修**：315 行改为“每个 `plan.memoryFactIds` fact 的 `[fact:]` 锚点（含 pinned）、每个 pinned source、旧 summary 原文、alias 表；`plan.evictedPlannedFactIds` 不列、不展示正文（仅 alias NONE/旧 summary 省略提示）”；`renderSummaryPrompt` 的 `memoryFactsSnapshot` 明确定义为按 `plan.memoryFactIds` 排序的 facts；§3.4 184/194 同步；补“f7 已 evictedPlanned、prompt 不含、模型不应引用、若引用→unresolved”用例。

---

## 2. 主要残余 P2（影响正确性/契约一致性才列）

1. **activeFactIds/memoryFactIds owner 作用域未明**（P2-74-1）：111/182 行“全部 active fact ids”未写 `owner_thread_id = attempt.thread_id`。按 33 行 active 规则（无 owner 过滤），fork 链 T1 f1、T2 f2、T3 f3 都“active”；若把全部 active 行纳入 plan，T3 会重复包含祖先行、memoryFactIds/M_new 可能渲染旧 facts，factAlias 目标过滤也失效。factAlias 图明确 lineage 全行（307 行），但 activeFactIds/memoryFactIds 应只含当前线程 active。补 owner 过滤与 fork 用例；`factAlias` 的 lineage 行保留不受影响。
2. **§4 memoryBudget 驱逐时机**（P2-74-2）：§4 356 行“超出按优先级/最旧驱逐，追加 fact_events('retired')，snapshot 记 evicted_fact_ids”未区分 Prepare 计划选择 vs 安装成功；v7.15 111/182/333 行说 evictedPlanned 仅安装成功退休。若 §4 在 Prepare 就退休，active 集变，Record STALE（active==plan.activeFactIds）或失败后 facts 丢失；若只到安装退休，需在 §4 明写“compaction plan 期间延迟至安装成功”。同步 `evicted_fact_ids`/incomplete/`memory_snapshot_json`。
3. **§4.8 旧文案**（P2-74-3）：487 行仍 `responseText≤summary_max_output_tokens` 且“否则 error_code='incomplete_response'|'invalid_finish'|'too_long'|'tool_calls_in_summary'”漏 `summary_contract_invalid:<firstCode>`；`too_long`（est_v1>plan.max）在 validator 前、`too_large` 只字节（§3.3/§3.6 已对）——§4.8 需同步；`summary_fact_evicted` 与 `capacity`/`new_input_capacity` 的选择条件未唯一（§3.6.3 332 三码并列）。
4. **hint 细节**（P2-74-4）：339 行按 `(created_txn DESC, attempt_id DESC)` 取最新——created_txn 是事务 id 文本，不是时间；应明确用 rowid/created_at 或保证单调 txn_id 序，否则最新失败可能取错。`summaryCorrectionOmitted` 已入 plan（182 行）且只在窗口省略时为 true；无失败尝试时 false；省略原因审计可；`summaryCorrectionTokens` 已含 actualPrompt，不再加（正确）。`factAliasTruncated` >256 的 prompt 指引已写；无 >256 测试。
5. **factAlias 全 lineage 图与 Cleanup/fact_prune**（P2-74-5）：307 行图节点=所有 lineage retained_facts、边只从 `copied_from_fact_id` 行和 superseded 事件建；若 CleanupOldCheckpoints 594 行 fact_prune 删除非 active 祖先中间行（不被保留 checkpoint 快照引用），`copied_from` 边会丢失；`fact_events('copied', related_fact_id=原 id)` 本可作稳定边但未用。需保护 alias 所需 ancestor 行到 checkpoint 生命周期，或从 copied 事件建边；否则 alias 可在 Cleanup 后变 null/STALE（Prepare 与 Arm/Record 间）。补“Prepare→Cleanup(fact_prune)→Arm/Record”用例。
6. **COMPACTION_REQUEST step④/⑤ 分支**（P2-74-6）：hint=null 且存在候选前缀但全部装不下 summaryWindow 时，111 行④只写 hint 非 null 的省略分支，⑤“若无候选且无 hint 仍无前缀→真值表”语义含混；§3.2 129/§3.4 181 仍应 BLOCKED_SUMMARY_WINDOW。明确 hint=null 无 fit 的返回；避免误走真值表/TURN_PLAN。另 `step④` 有 hint 时按含 hint 的最大 cut、不会为更大 cut 放弃 hint（确定性但需产品确认取舍）。
7. **提示/任务规则残余**（P2-74-7）：`meaningfulText` 的“空白/CJK 分隔 token≥2”未定义 CJK 是否按字切分；若逐字，`目标`（2 CJK）可能满足①而绕过② CJK≥4；条件③任意 8 字母单 filler（`whatever`/`complete`）通过（P1-74-1 同源）；`taskCompleteLine` 仅 `.` 尾标点，`- task complete!`/`task complete done` 归 meaningful；`noneLikeLine` 的占位集合是否含 test/ok 等需与 meaningful 的集合统一；`constraints` 无 pin 时唯一 `[unverified]` 行因 marker 合法而通过（语义空，但可接受/Oracle）；`decisions/failures` 纯 marker 被拒（设计意图）需产品确认。
8. **§9/§11/design33/README 同步与旧 P2**（P2-74-8）：
   - §9 594/605 行、ReadAudit 479 行已更新 summary 字段/validation/raw refs（**审计读模型关闭**）；§8 594 行已加 checkpoint payload_refs 删除（**raw 生命周期更新**）；attempt refs 永久（直到 session erase）——256MiB 预算/保留期限仍属用户裁决。
   - §11.6 646 行仍写“v7.12 摘要契约尚未红队复核”；§11.8 仍“v7.13 修订”；§11.16 657 行仍“v7.14 §3.6”（未列 2-token/8 字母/“task complete 加尾注”/32 pin/active scope）。README v7.15 待更新 74。
   - §3.6 238 行仍标“v7.14 唯一规范”（正文已 v7.15）；§3.6.3 328 行引用不存在的 §3.6.4；§3.4 198 行“（effective 值）”措辞残留；§4 353 行只列 SaveNote/PinConstraint/ExcludeInput 的 BLOCKED，而 304 行称“所有 host fact 写入”也 blocked，无对应命令/入口（verified_*/assistant_commitment）明确；`fact_events('retired', owner_thread, ...)` 字段名应为 owner_thread_id。
   - §4.7 476 行 raw 仍残留 `默认过滤 excluded?` 问号/重复句；§4.8 487 旧名；design33 §9f 旧 `lastSummaryValidationErrors`/“plan/items 不变”与 §9h/§9i 冲突；§9i 缺 `a b`/`none x`/`test foo`/`whatever`/`task complete because done`/decisions=`test foo`、§3.4 cited 驱逐、§3.4 356 退休时点、prompt315、owner 作用域、Cleanup alias 图用例。
   - 32k 示例 §9i 4800（按 32000）vs `contextWindowTokens=32768` 时 floor(0.15×32768)=4915；示例需标口径；`summaryMaxOutputTokens` 用 `contextWindowTokens`（主 profile）而 summaryWindow 用 `summaryContextWindowTokens`，summary 模型更小窗口时由窗口校验兜底；`maxOutputTokens` 0/负/NaN 校验未列。
9. **`memory_snapshot_json`/审计**（P2-74-9）：198 行未列 `memory_snapshot_json` 写入；新 `finalRenderedFacts`/`evictedPlannedFactIds`/额外驱逐/`retired`/`evicted_fact_ids`/incomplete 应进入 checkpoint memory_snapshot（fact_prune 594 依赖）；`checkpoint_installed` 605 行只泛“facts evicted/incomplete”；`evictedPlannedFactIds` 的退休事件未在 audit 字段单列；补。
10. **`factAlias`/`meaningful` 小项**：`factAliasTruncated` >256 仅 flag，未列 aliases 的 old 是否还可能被旧 summary 文本提及—prompt 说不可继续引用；模型看到旧 summary 原文仍含旧 id，需完全省略；加测试；`factAlias` target memoryFactIds 可能被 extra capacity 驱逐但未 cited—不影响 S_new（无引用）但 alias table 仍显示 target；无 dangling；OK。

---

## 3. §11 门禁与必须用户裁决

- **门禁 P1（P1-74-4，§11 未关闭）**：
  - 既有 §11.1–15：硬约束 pin 策略/`unknown_resolved_success` 不可 pin；240+ 不写 working_note Oracle；verified_answer/verified_fact/artifact_hint 无结构化回执；真实 token/成本校准；RDB 真机探针（WAL-reset/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB soft/hard/保留 8/只读；stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需许可建代码）；v1 范围（server opaque/rollout/legacy/Fork-only）；多模态默认/旧图 marker/`view_image`/三协议 part/摘要 manifest；Host channels 24k/刷新/边界/前置缓存代价；摘要窗口 B4（严格 BLOCKED vs condense_tool_outputs）；UI 分页/旧 JSON 迁移；Fork/revert；`system_context` 迁移；`UpdateHostContext` 预检/外部 payload 失败清理。
  - **§11.16** SummaryContract 产品确认（v7.15）：`meaningfulText` 2-token/8 字母/`task complete` 加尾注；纯 marker/纯 unverified 的 section 合法性；`512+requiredPinnedRefTokens`/32 pinned；hint 省略/来源；fact alias 多跳/截断；activeFactIds/memoryFactIds/evicted/cited；raw 审计保留。
  - **§11.17** 语义真实性仍需 Oracle；结构/引用校验不能替代 240+ no-note Oracle；P1-74-1 的规则修补也不等于语义完整。
  - **§11.6/§11.8/§11.16/design33/README** 本轮后更新；未执行验证/未开工不变。

- **必须用户裁决**：
  - “实质”判定：是否接受 2 个短 token（`a b`/`none x`/`test foo`）与 8 字母 filler（`whatever`/`complete`）为 goal；是否把 `- task complete` 后附加说明一律视为完成声明；`decisions: test foo` 是否算任务完成证据；若只用 Oracle 判语义，需明确结构门不再宣称近空闭合。
  - 纯 marker/证据节与 taskComplete 的真实依据：纯 `[item]/[fact]/[file]/[artifact]` 算真实；纯 `[unverified]` 不算；`decisions/failures` 纯 marker 是否允许；`constraints` 无 pin 时 `[unverified]` 是否可接受。
  - facts：`activeFactIds`/`memoryFactIds` 是否 owner=当前 thread；§4 memoryBudget 的 evictedPlanned 是否延迟到安装成功退休；citedFactIds 保护 vs 容量失败错误码；§3.4 step9 与 §3.6.3 统一；`memory_snapshot_json` 内容。
  - `factAlias` 全 lineage 图所需的祖先行在 Cleanup/fact_prune 中是否保护（或改用 copied 事件）；>256 截断策略；aliasTarget 是否只 memoryFactIds（已是）。
  - hint `(created_txn DESC, attempt_id DESC)` 排序是否可靠；`hint=null` 且候选全超窗固定 BLOCKED；`summaryCorrectionOmitted` 审计是否足够。
  - raw 审计保留：attempt refs 永久到 session erase、checkpoint refs 删除；256MiB 预算下是否接受永久 raw。
  - 既有 §11 门禁同 73（硬约束/AskUser、240+ Oracle、verified_* 回执、token/成本、RDB、存储、stateDigest 验证许可、§11.8 范围、多模态/Host/推理/读分页/usage/spill、摘要窗口 B4、UI 迁移、Fork/revert）。

---

## 4. 结论

- **P0：0**。
- **技术性 P1：3 条**：
  1. **P1-74-1**：`meaningfulText` 仍放行 `a b`、`none x`、`test foo`、`12 ab`、`none observed x`、`whatever`/`complete`；`taskCompleteLine` 只认精确 `- task complete`，`- task complete because done` 等落入 meaningfulSection，跳过 d/f/a 真实证据要求；`decisions: test foo` 可充当 taskComplete 实质。
  2. **P1-74-2**：§3.4 194 行仍按旧规则“驱逐非 pinned facts”（无 cited 保护/active/memory/evictedPlanned/finalRenderedFacts；错误码仅 capacity/new_input_capacity），与 §3.6.3 330–333 行冲突；按 §3.4 实现可在容量预检驱逐被 summary 引用的非 pinned fact 并安装，S_new 引用悬挂；§3.4 184 M_new/198 checkpoint 也没写 finalRendered/retired/memory_snapshot。
  3. **P1-74-3**：§3.6.2 315 行仍要求 prompt 列“每个 active fact”，但 111/304/331 行限制仅 `plan.memoryFactIds`；evictedPlannedFactIds 会被 prompt 展示，模型引用后被 validator `unresolved_fact_ref` 拒；promptSpec/memoryFactsSnapshot 未明确只含 memoryFactIds。
- **门禁 P1：1 条（P1-74-4）**：§11（含 §11.16/17）未过；§11.6/§11.8/§11.16 与 design33 §9f/README 尚未同步到 v7.15/74。
- **是否仍阻塞开工：是。** v7.15 已关闭 73 的 P1-73-1/2/3/5 并推进 P1-73-6 核心，但 P1-74-1（近空/taskComplete 绕过）、P1-74-2（§3.4 旧 facts 驱逐可产悬挂）、P1-74-3（prompt active vs memory 冲突）仍须修并同步 §3.4/§3.6.2/§3.6.3/§4.8/§11/design33；§11 门禁与用户裁决未过。**本文件不是通过证书，不建议现在开工。**

# 73 — Lean v7.14（design/32 @`6e89cfc`）独立红队复审：72 号闭合度与残余反例

时间：2026-12-31 UTC（Round 34）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `6e89cfc`，正文 v7.14，644 行）；`design/33-validation-system-design.md`（260 行，§9g/§9h）；`research/72-v7-13-adversarial-review.md` 已归档；README 更新。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.14 对 72 的修订有实质落地：`- none observed.` 非 canonical、step6 非 none 豁免、`taskCompleteLine` 的意图、单一 `summaryMaxOutputTokens(plan)` 公式、动态 `512 + requiredPinnedRefTokens` 下限、hint 来源/确定性省略、factAliasMap、facts 写入阻塞、安装禁止驱逐 citedFactIds、`too_long`/`too_large` 顺序、raw refs 生命周期、§9 ReadAudit 字段、superseded 事件方向等都已写入。**但仍有 6 条技术性 P1**，其中最严重的是 **§3.2 把 `COMPACTION_REQUEST` 整个返回项替换成摘要宏 bullet，压缩成功路径/plan 构造/attempt 创建/plan 字段从返回清单中消失**；其次 §3.4 180–182 仍是旧公式/旧 plan_json 字段，与 §3.2/§3.6 矛盾；实质内容判定既误拒纯 marker 证据/引用，又放行 4 位数字/短词和 `- task complete` 绕过；factAliasMap 多跳/身份/线程作用域未闭合；plan.memoryFactIds/projectedMemFactIds 与 active sets 存在定义冲突。**P0=0；技术性 P1=6；门禁 P1=1；仍阻塞开工。** 本文件不是通过证书。

---

## 0. 72 号 P1 闭合度

| 72 项 | v7.14 处理 | 判定 |
|---|---|---|
| P1-72-1 近空/占位 | 275 行 noneLine 变体 + canonical 仅 `- none observed`；278/316 行 none 豁免 marker；280–283 行 goal/next_steps/混合规则 | **部分关闭**：`- none observed.`/混合 none 被拒；但纯 marker 证据/引用被 substantive 误拒，4 字符数字/短词和 `- task complete` 仍可绕过 → **P1-73-3/4** |
| P1-72-2 输出上限统一 | 111/292 行唯一公式；198 行 checkpoint 用 plan 值；160 行用 plan 值；effective 别名删除；§4.8 452 行旧名仍在 | **部分关闭**：§3.2/§3.6/checkpoint 统一；但 **§3.4 180–182 仍是旧公式/旧 plan 字段** → **P1-73-2**；§4.8 旧文案 P2 |
| P1-72-3 hint | 326–328 行来源查询/确定性省略/实际 prompt estimate/plan 字段/`retryOfAttemptId`；render 签名加参数；design33 9h 更新 | **机制基本关闭**：来源/省略/预算单调已定；但 plan_json 旧 schema 不含这些字段、§3.4 旧公式 → **P1-73-2**；hash “或”、截断/创建顺序 P2 |
| P1-72-4 旧 fact 映射 | 303 行 factAliasMap；339 行 supersede 方向修正（fact_id=new/related=old）；prompt alias 表；validator 只收 active | **方向修正与映射框架落地**；多跳/active 祖先/身份/作用域/目标限制仍有矛盾 → **P1-73-5** |
| P1-72-5 动态下限 | 111/293 行 `512 + requiredPinnedRefTokens`；287 行 id ≤64；32 pinned 长 id 场景；plan 下限拒绝 | **关闭**（公式/检查）；plan 字段未入 schema → P1-73-2；32k/4800 vs 4915 小 P2 |
| P1-72-6 facts 冻结/驱逐 | 301 行 prepared/armed 禁 fact 写入；160 行 active set == plan.memoryFactIds；320–322 行 citedFactIds 禁驱逐/容量失败；R_user 缩组独立 | **主体落地**；但 `projectedMemFactIds` 未定义、active set 与 projected/M_new 预算冲突 → **P1-73-6** |

---

## 1. 技术性 P1（6 条）

### P1-73-1 §3.2 的 `COMPACTION_REQUEST` 返回项被删除；压缩 Prepare 成功路径/plan 构造/attempt 创建/返回契约从唯一清单消失

- **事实**：§3.2 的 `PrepareSampling` 返回清单现在依次是（109–113 行）：
  1. `BLOCKED{code}`（110 行）；
  - “摘要宏/输出上下界（唯一，v7.14）”（111 行，**无编号，不是返回类型**）；
  3. `TURN_PLAN{attemptId, ...}`（112 行）；
  4. `NO_WORK{}`（113 行）。
  **2. `COMPACTION_REQUEST{attemptId, promptSpec}` 整条被替换删除**：原项中的 `plan={...}` 字段列表、`needsCompact` 决策、`outbound_attempt(kind='compaction', state='prepared', ...)` 的 `base_*`/`covered_*`/`profile_json`/`profile_hash`/`projection_fingerprint`/`plan_json`/`request_digest` 写入、`compactions_in_run += 1`、`state_version++`、不安装/不物化 pending、`promptSpec` 重建、summaryWindow 等全部不在返回清单中。
- **矛盾/影响**：§3.2 130 行仍写“通过则创建 compaction attempt prepared（含 plan_json、按 §3.2 唯一公式计算的 request_digest/profile_hash/projection_fingerprint/covered ids）+ compactions_in_run++（仅 active_run 存在时）；返回 COMPACTION_REQUEST”；INV-C1（607 行）仍写“Prepare 只创建 compaction attempt prepared 并返回 COMPACTION_REQUEST”。但返回枚举中没有该状态，编号 1→3 断开；实现者若按返回清单写，compaction 没有成功返回/attempt 创建；若按 130 行补，必须自行发明 plan 对象和 attempt 行字段，与 §3.4 182 的旧 plan 字段冲突。另 111 行的摘要宏 bullet 目前是孤立规则，没有挂到任何 `COMPACTION_REQUEST` 下。
- **修**：恢复 `2. COMPACTION_REQUEST{attemptId, promptSpec}`，把所有 plan/attempt 创建细节放回；把摘要宏/输出上下界/`factAlias`/`summaryCorrection` 作为其子项；确保返回清单 1/2/3/4 连续；同步 INV-C1、§3.4、§3.6。另补“Prepare 返回 COMPACTION_REQUEST 后 Arm 前不得新事实/plan 变化”的测试。

### P1-73-2 §3.4 仍是旧公式/旧 `plan_json` 唯一条目：单变量未落实、新增 hint/alias/下限/冻结字段全不在 plan_json，且 8192 硬上限可被绕过

- **事实**：
  - §3.2 111/§3.6 292 行：唯一 `summaryMaxOutputTokens(plan) = min(profile ??8192, floor(0.15*contextWindowTokens), 8192)`，且 `>= minSummaryOutputTokens`（512+requiredPinnedRefTokens）。
  - **§3.4 180 行仍写**：`summaryPromptEstimate = estimateTokens(promptText)`；要求 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`（`summaryMaxOutputTokens=min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))`；**无 8192 硬上限、无 512/minSummary 下限、无 hint/alias 计入**）；181 行仍按旧式选 cut。
  - **§3.4 182 行“plan_json 唯一字段”仍是旧 10 字段**：`{cutIndex, prefixItemIds, retainedPrefixUserItemIds, tailItemIds, summaryWindow, summaryMaxOutputTokens, promptVersion, estimatorVersion, summaryContractVersion, memoryFactIds}`。缺少：`summaryCorrection`/`summaryCorrectionHash`/`summaryCorrectionTokens`/`retryOfAttemptId`（328 行称 plan_json 记录）、`factAliasHash`/`factAliasTokens`（305/328 行）、`factAliasTruncated`（303 行）、`requiredPinnedRefTokens`（111 行称 plan 记录）、`minSummaryOutputTokens`（推导/记录）、`projectedMemFactIds`（301 行）。`summaryPromptEstimate` 本身也不在 plan_json。
  - §3.3 Arm 142 行仍用未限定的 `summaryMaxOutputTokens`；Record 160 行用 `plan.summaryMaxOutputTokens`；checkpoint 198 行用 plan 值；§4.8 473 行仍写 `≤summary_max_output_tokens` 且失败“否则”枚举漏 `summary_contract_invalid:<firstCode>`。
  - 326 行 `summaryCorrectionHash=sha256Hex(UTF8(canonicalJson({summaryCorrection})) 或 UTF8 text)` 是二选一，而 planHash/request_digest、Arm/Record 重建依赖唯一 hash。
- **反例 A（硬上限穿过）**：`summaryProfile.summaryMaxOutputTokens=9000`、1M 窗口、profile.summaryContextWindowTokens=1M。§3.2/§3.6 唯一值=min(9000,150000,8192)=8192；但若 Prepare/cut 按 §3.4 180 的旧公式，`plan.summaryMaxOutputTokens=min(9000,150000)=9000`，plan 预算 `prompt+9000≤1M` 通过；checkpoint 198 记 9000；Record 160 用 `plan.summaryMaxOutputTokens`=9000，因此 est_v1=8500 的输出**通过**（8500≤9000，字节可能 ≤256KiB），违反 §3.6 “绝对硬上限 8192”。`summaryMaxOutputTokens=131072` 时更极端。
- **反例 B（下限/配置）**：`summaryMaxOutputTokens=200`、1M 窗口；按 §3.2/§3.6 min=512 → `summary_output_below_contract_min`；按 §3.4 旧式 `200` 可创建，plan 记 200；若 `minSummaryOutputTokens` 不检查则发 200 上限请求。`summaryMaxOutputTokens=131072` 时 §3.4 记 131072，§3.6 记 8192，Audit/stateDigest 两值。
- **反例 C（planHash/提示覆盖）**：旧 plan 字段不含 `summaryCorrection*`/`factAlias*`；两次 Prepare（第一次失败、第二次有 hint 或 alias 变化）若按 182 行“唯一字段”序列化，plan_json 相同 → planHash/request_digest 相同，但实际 prompt 不同；Arm/Record 声称“重算 hash 不符→STALE”无法检测；若按 328 行另行添加字段，则与 182 行“唯一字段”直接冲突。`requiredPinnedRefTokens`/`projectedMemFactIds` 不在 plan 中，也无法做固定下限/active set 比较。
- **修**：把 180/181 行替换为 §3.6 唯一公式（含 8192 上限、minSummary 下限、hint/alias 计入的实际 `summaryPromptEstimate`）；把 182 行扩展为完整 `plan_json` schema，纳入上面所有字段（`requiredPinnedRefTokens`、`minSummaryOutputTokens`（若作为字段）、`projectedMemFactIds`/`memoryFactIds`、`factAliasTruncated` 等）；`summaryCorrectionHash` 定为唯一公式（canonicalJson 对象或 UTF8 text 二选一）；`Arm/Record/§4.8/198` 全部统一 plan 值；删旧公式/旧名；补 A/B/C 用例。**在修复前 §3.2/§3.6 关于“唯一公式”的声明不成立。**

### P1-73-3 `substantive` 要求被套到所有行的证据/引用节：纯 marker 合法行（`[item]`/`[fact]`/`[artifact]`/`[file]`/`[unverified]`）被误拒，references/constraints 尤其无法按模板正常输出

- **事实**：277 行 `substantive(line)` “先移除本行所有合法 marker 与 bullet/标点；剩余文本含至少 4 个 Unicode 字母/数字/CJK…”。283 行：`constraints/decisions/findings/artifacts/failures_and_open_issues/references` 允许唯一 canonical none，**或所有非空内容行均 substantive**。278 行：findings/artifacts/references 的**非 none 行**每行必须含允许 marker。即非 none 行既要含 marker，又要移除 marker 后还剩 ≥4 个字母/数字。
- **反例 A（references）**：规范模板 269 行说 references“每条非 none 行含 `[item]/[fact]/[artifact]/[file]/[unverified]`”。模型最自然的合法输出：
  ```
  [SECTION references]
  - [item:it_123...]
  - [fact:f_abc...]
  - [artifact:src/app.ets]
  ```
  每行移除 bullet/标点/合法 marker 后剩余空串 → `substantive=false`；findings/artifacts/references 有 marker 但 `substantiveSection=false`（每行均非 substantive）→ 283 行判 `empty_section`/`placeholder_not_allowed`。**references 纯引用列表全部被拒**；除非每行额外加 ≥4 个与引用无关的字母/数字。
- **反例 B（findings/artifacts 纯证据）**：`findings: - [item:it_1]`、`artifacts: - [artifact:src/a.ts]`、`findings: - [unverified]` 都是模板 257/260 行允许的“每条须含 marker”形式，均因移除 marker 后无剩余而被拒。`- [file:src/a.ts]` 同理。`[unverified]` 单独行在任务完成规则中可不算实质，但作为 references/findings 的证据行被 section 规则全局判非 substantive，属于另一处矛盾。
- **反例 C（constraints + pinned）**：active pinned 存在时 284 行要求 constraints 不得为 none、每个 pin 必须出现 `[fact:<id>]`/`[item:<source>]`；模型输出：
  ```
  [SECTION constraints]
  - [fact:f_pin1]
  - [fact:f_pin2]
  ```
  满足 284 的逐 pin 引用，但每行移除 marker 后为空 → 全部 non-substantive → 283 行拒绝。若用 `- [fact:f_pin1] must` 之类每条补 4 字母才过；模板 251 行只说“每条必须用 marker 引用”，并未要求额外正文。
- **反例 D（taskComplete）**：282 行要求 task complete 时 decisions/findings/artifacts 至少一个 substantiveSection；但若 findings 只有 `- [item:it_1]`（合法的实质证据），substantiveSection=false；若 decisions 只有 `- [fact:f_1]` 同样；模型只能加 4 字母正文。设计可能有意排除“纯 unverified”，但当前 `substantive` 也排除纯 `[item]`/纯 `[fact]`/纯路径 marker，而 282 行只点名纯 `[unverified]` 不算，说明处理不一致。
- **修**：把“节非空/合法证据”与“goal/next_steps 实质叙述”分开：
  - 新增 `evidenceLine`：含至少一个允许 marker（findings/artifacts/references），或 constraints 中满足 pinned 的 marker；该节可全为 evidenceLine 或全部 substantive（可混 evidence+实质）；canonical none 仍只能唯一。
  - references 允许纯 marker 列表；findings/artifacts 允许纯 marker 行；constraints 允许纯 pinned 引用行；`sectionValid = 唯一 canonical none ∨ 所有非空行 ∈ (substantive ∪ evidenceLine)`，且至少一行有效。
  - taskComplete 的 d/f/a “实质”可规定为 substantiveSection（纯 `[unverified]` 不算；纯 active `[item]/[fact]` 证据算不算由产品裁决，至少应与 277/282 一致）。
  - 失败时 firstCode 区分 `empty_section` 与 `placeholder_not_allowed`；补 references 纯 marker、findings 纯 marker、artifacts 纯路径、constraints 纯 pinned 引用、taskComplete 纯证据用例。

### P1-73-4 近空组合仍可通过（4 位数字/短词/未知 bracket/占位变体），`taskCompleteLine` 的“去 bullet 后等于带 bullet 字符串”使 task-complete 实质要求可被绕过

- **事实**：277 行 `substantive` 只要移除合法 marker/bullet/标点后含至少 4 个 `\p{L}|\p{N}` 且不全部为 noneLine 占位词即真。276 行 `taskCompleteLine`: “去前导 bullet/尾随空白与 trailing `.` 后精确等于 `- task complete`（大小写敏感）”。281–282 行：next_steps 必须 substantiveSection 或唯一 canonical taskCompleteLine；若 next_steps=taskCompleteLine，则 decisions/findings/artifacts 至少一个 substantiveSection。
- **反例 A（4 位数字/短词）**：
  ```
  [SECTION goal]
  1234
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
  test
  [SECTION references]
  - none observed
  ```
  `1234` 含 4 个 `\p{N}`、`test` 含 4 个 `\p{L}`，均不是 noneLine 占位词 → goal/next_steps substantive；其余节唯一 canonical none；无 pinned；无 item/fact/path；无 token/bytes 超限 → **通过**。goal 只有数字，next_steps 只有“test”，无实际目标/下一步。`goal: abcd`、`next_steps: okok`、`goal: 0000`、`goal: [unverified] 1234`（移除 marker 后 4 数字）同理。
- **反例 B（未知 bracket）**：`goal: [foobar]`。`[foobar]` 不是合法 marker（无 `:`，不匹配 `[item:]/[fact:]/[file:]/[artifact:]/[unverified]`），290 行只把“未知 `[xxx:` 形式”判 invalid_ref_syntax；`[foobar]` 不触发。`substantive` 移除合法 marker/标点后若括号作为标点移除剩 `foobar`，6 个字母且非占位 → goal 通过。`goal: [1234]` 同理。若括号不视为标点，则剩 `[foobar]` 仍含 6 字母 → 通过；无论哪种，非空目标被未知 bracket 文本绕过。
- **反例 C（占位变体）**：`goal: none  observed`（双空格）或 `goal: none-observed`。noneLine 275 行只做“去 bullet/前导空白/尾随标点后 lower 精确匹配 `none observed|...`”；双空格不匹配单空格短语，连字符形式也不匹配；substantive 移除 bullet/标点后若保留原空白/连字符，剩余字符串为 `none  observed`/`noneobserved`，不全等于占位词列表项 → 可能被判 substantive。设计未规定 substantive 步骤的空格/连字符归一化及占位词按“词”还是按“整句”判断，故 `none  observed`、`none-observed` 是实际的模糊绕过点。
- **反例 D（taskCompleteLine 字面 bug）**：按 276 行“去前导 bullet/尾随空白与 trailing `.` 后精确等于 `- task complete`”：
  - 输入 `- task complete`；去前导 bullet `- ` 后为 `task complete`；与 `- task complete` 不等 → `taskCompleteLine=false`。
  - 于是 next_steps 不走 281 行“唯一 canonical taskCompleteLine”或 282 行 d/f/a 要求；整行 `- task complete` 在 277 行 `substantive` 下是 11 个字母、非占位 → 判为 substantive；`goal: test` + 其余全部 `- none observed` 的摘要**通过**，尽管 next_steps 声称任务完成却没有任何 d/f/a 实质。若实现者按意图忽略“去 bullet”而直接比较 `- task complete`，则不走此反例，但与字面 276 冲突；两种都需统一。
- **反例 E（taskComplete 下 4 位数字）**：即使 taskCompleteLine 被正确识别，`next_steps: - task complete`、`goal: 1234`、`decisions: 1234`（4 个数字，非 none → substantive）、findings/artifacts 均 none → 282 行“至少一个 substantive”满足；通过。`decisions: [unverified]` 被排除为不实质，但 `decisions: 1234` 不被排除。
- **修**：① 把“实质”至少要求含 ≥1 个 `\p{L}`（非纯数字/纯符号）且非 noneLine 词/短语（对空白/连字符/标点做统一 normalization 后匹配整句与词表；禁止仅 `[unknown]` 或未知括号包裹的 4 字符）；② 明确 `substantive` 的标点/空白/连字符归一化与“未知 bracket”处理（建议非合法 `[...]` 触发 `invalid_ref_syntax`，或在 substantive 前剥离全部括号并对纯括号内容判非实质）；③ 修正 `taskCompleteLine`：统一为“trim 后匹配 `^- task complete\.?$`”或“去前导 bullet/前导空白与尾随空白/句点后等于 `task complete`”，二选一，并使 `canonical` 定义一致；④ 近空 4 字符短词（`test`/`okok`）仍属语义不可判，但至少拒绝纯数字/未知 bracket/占位变体；将这部分残余风险交给 Oracle 明确规定；⑤ 补 A–E 用例。

### P1-73-5 `factAliasMap` 构造仍含未决问题：多跳祖先边、跨线程“active”作用域、仍 active 旧 fact 的身份、alias 目标是否必须在 `plan.memoryFactIds`

- **事实**：303 行：解析 previous summary 的所有 `[fact:<old>]`（最多 256，超出 `factAliasTruncated=true`）；对每个 old “解析到当前 active fact”，建立旧→新边：① `copied_from_fact_id`：“**active fact A.copy_from=B ⇒ B→A**；沿链可得多跳（T3 active.copied_from=T2→T1...），**从旧沿反向？** 构造从旧到当前：边 B→A”；② `fact_events(event_type='superseded', fact_id=new, related_fact_id=old) ⇒ old→new`；③ “沿边可达的**当前 active fact**（无 retired/excluded 且未被 newer superseded 指向）为解析目标；若唯一→old→A；无/多个→old→null”。305 行 alias 表计入 prompt/plan；304 行 prompt 渲染 old→A 或 retired/ambiguous。
- **反例 A（多跳 fork，边定义不覆盖中间祖先）**：T1 有 f1；T1→T2 复制 f2（copied_from=f1）；T2 未压缩；T2→T3 复制 f3（copied_from=f2）；旧 summary S1 仍在 T3 向量并引用 `[fact:f1]`。若按 303 ① 只对“当前 active fact A”建边：T3 current active 是 f3，唯一 `f3.copy_from=f2` ⇒ 边 f2→f3；f2 不是 T3 current active（属于 T2），**没有 f1→f2 边** → f1 不可达 f3 → old→null（错误地让模型省略/`[unverified]`）。若把所有祖先 fact 行都视为 active（line 33 的 active 规则无 thread 过滤，f1/f2/f3 均无 retired/excluded/superseded 指向，故三者都能算“active”）并补 f1→f2 边，则沿边可达的 active fact 可能含 f1、f2、f3 → “多个”→old→null（仍失败），除非额外限定“当前线程 owner_thread=T3 的 active”或“所在路径末端 active”。303 行未写该限定且留下“从旧沿反向？”问号；多跳场景无法唯一确定。
- **反例 B（旧 fact 仍 active 的身份）**：当前线程 T3 的 previous summary S 引用 `[fact:f3]`，f3 仍 active（未被 supersede）。对 old=f3 没有 copied/superseded 边；303 ③ “沿边可达的当前 active fact”若不含零长度自反路径 → old→null，prompt 告诉模型 `retired/ambiguous; omit or [unverified]`，但 f3 实际在 `allowedFactIds` 且可合法引用；若含自反路径，应 old→f3 但未写。模型按 prompt 省略会丢证据；按 validator 保持 f3 又违反 prompt 提示，契约自相矛盾。
- **反例 C（alias 目标落在 plan 允许集外）**：303 行的目标只是“当前 active fact”，没有要求 `A ∈ plan.memoryFactIds`（301 行 allowedFactIds）。若 plan 因冻结/投影只包含部分 active facts（见 P1-73-6），alias 表可能指示模型使用一个不在 allowedFactIds 的 current active id → validator 按 301 行 `unresolved_fact_ref` 拒绝；若 plan.memoryFactIds=全部 active，则另与 `projectedMemFactIds` 冲突。两个定义未对齐。
- **反例 D（截断）**：old summary 含 >256 个唯一 old fact ids（256KiB summary 可容纳），`factAliasTruncated=true`；303 行只设 flag，未定义超出的 old 是否全映射 null、是否仍在 alias 表、prompt 如何指示；模型看到旧 summary 中无 alias 项的 `[fact:old]` 只能猜测省略/`[unverified]`；`factAliasTruncated` 也不在 182 行 plan_json 字段（P1-73-2）。同一 alias 表在 plan/Arm/Record 重建时若截断策略不定，hash/STALE 不定。
- **反例 E（fork 后 supersede/fork 后再 fork）**：方向修正后边 old→new（fact_id=new, related=old）正确；但 alias 构造若只遍历 current active fact，T2 的 superseded old f2 不 current active，其 `f2→f3` superseded 边是否纳入不明；要得到 f1→f2→f3→f4（fork 后 supersede）必须遍历所有 retained facts/events，而非只 active 行；规则只写 active A 的 copied_from 和 event，缺少遍历数据集范围。
- **修**：定义完整 alias 算法：
  - 顶点 = 当前线程沿 lineage 可访问的全部 fact 行（或明确受限集合）；边 = 所有 `copied_from`（A.copy=B ⇒ B→A，**A 可为非 current active 的祖先行**）+ 所有 superseded（fact_id=new→related=old）；目标顶点 = `owner_thread_id == current thread` 且按 33 行 active 且 **∈ plan.memoryFactIds** 的 fact；若 old 本身为该目标，old→old（身份）；取旧到目标的唯一可达顶点；若多个/无→null；按 owner 作用域而非“所有线程 active”。
  - 明确 `oldSummary` 中的 old id 若不在图内→null；`>256` 截断策略、`factAliasTruncated` 渲染/是否阻断（建议超过上限时拒绝/要求减少或标 incomplete）；alias 文本 canonical 格式/hash/tokens/目标过滤；plan schema 纳入（P1-73-2）。
  - 补 T1→T2→T3 多跳（无压缩）、fork 后 supersede、仍 active old、alias 目标不在 plan、>256 截断（至少明确行为）用例。

### P1-73-6 `plan.memoryFactIds` / `plan.projectedMemFactIds` / active fact ids / M_new 实际渲染未定义一致：可能永远 STALE，或 allowed 引用被 M_new 内存预算排除，或 cited 保护与 memoryBudget 冲突

- **事实**：
  - §3.6.2 301 行：`allowedFactIds = plan.memoryFactIds（Prepare 冻结，= plan.projectedMemFactIds）`；prepared/armed 期间禁止 fact 写入；Record 校验前重查 **active fact ids 集必须等于 plan.memoryFactIds，否则 STALE**。
  - 182 行 plan_json 唯一字段只有 `memoryFactIds`，**没有 `projectedMemFactIds`**；`projectedMemFactIds` 全文只有 301 行一处；118 行 projection_fingerprint/`memoryFactIds` 使用 plan.memoryFactIds。
  - §3.4 184 行 M_new 是“当前 active Memory Facts 过滤/驱逐后确定性渲染”；342 行聚合 memoryBudget（除 pinned）= `min(floor(0.15*hardWindow),12000)`；M_new token 超出时按优先级/最旧驱逐并 `incomplete`。
  - 320–322 行：安装容量预检把 `summaryText` 中所有 `[fact:<id>]` 解析为 `citedFactIds`；任何 cited 不得驱逐（即使非 pinned）；只允许驱逐未引用的非 pinned facts；驱逐未引用后仍超→失败；成功后 M_new 必须包含全部 citedFactIds。
- **反例 A（projected 子集 → 必然 STALE）**：32k 窗口/hard 22.4k，memoryBudget=min(3360,12000)=3360；当前 active 有 8 条非 pinned working_note 各 ~600 tokens（4800），M_new 按 342 行必须先过滤/驱逐至 ≤3360（只能保留约 6 条）。若 `plan.memoryFactIds` 是 301 行等号右侧的 `projectedMemFactIds`（M_new 实际可渲染的 6 条），而 active fact ids 集（8 条）在 prepared/armed 期间因事实写入被禁止而不变 → Record 160/320 行比较 `8 == 6` 失败 → **每次压缩都 STALE**。Prepare 若在 plan 阶段就把 2 条 fact retire 并写 `fact_events`，需明确允许 Prepare 写 fact 状态（当前 plan 阶段无此规定，且 line 301 只说 Prepare 冻结）。
- **反例 B（memoryFactIds=全 8 → allowed 包含不渲染 facts / 引用冲突）**：若 plan.memoryFactIds=all 8 active（为满足 active 集相等）而 `projectedMemFactIds`=6/M_new 只渲染 6，则 301 行 `allowedFactIds=8`、306 行 prompt 要列“每个 active fact”（8），validator 允许 8；模型引用被 M_new 预算排除的 2 条之一 → validator 通过；安装 321 行 citedFactIds 禁驱逐 + 322 行 M_new 必须包含全部 cited → M_new 必须纳入该 fact，突破 memoryBudget 3360（8 条=4800）；若改由内存预算驱除该 cited，则违反 320/322 “任何 cited 不得驱逐”；两规则冲突。
- **反例 C（alias 目标/策略）**：见 P1-73-5 反例 C；alias 以“current active”为目标但 allowedFactIds=plan.memoryFactIds，若 plan 是 projected 子集，alias 会指向允许集外 id。
- **反例 D（`projectedMemFactIds` 名不副实）**：若 Prepare 阶段就按 130 行“预检替换后 projectedTokens…驱逐非 pinned facts 后重算 plan”，被驱逐 facts 是否已落 `fact_events('retired')`？若未落，active 集仍含它们，Record STALE；若已落，它们不再 active，则 `projectedMemFactIds` 就是 active 集本身，与名字/“冻结”语义混淆。且被 Prepare 驱逐的 facts 是永久退休还是仅投影省略？之后普通请求的 M_new 呢？未定义。
- **修**：在 §3.2/§3.4/§3.6 一次性定义：
  - `plan.memoryFactIds` 的唯一语义（建议：**Prepare 时实际 active 且将渲染进 M_new 的 facts 的精确集合**；不渲染的非 pinned facts 必须在同一 Prepare 事务按 §4 显式 retire 并写 `fact_events`，或另设非 active 投影状态；不能既 active 又不渲染）。
  - `projectedMemFactIds` 要么删除，要么定义为 `memoryFactIds` 的别名并进 plan_json（182 行）。
  - allowedFactIds=plan.memoryFactIds；prompt 只列该集合；aliases 目标限制在该集合；Record STALE 用 active ids（应等于该集合）比较；M_new 安装必须精确渲染该集合；安装容量驱逐只能驱逐未引用且允许驱逐的非 pinned facts，但 M_new 的 memoryBudget 必须已在 Prepare 的 plan 集合中满足；若新 pending 导致需超预算/驱逐 cited，失败 `summary_fact_evicted` 而非偷偷超预算。
  - 明确 `memoryBudget` 与 `hardWindow` 两套预算的先后/交互；补 8 notes/600 token、memoryBudget 约束、Prepare 驱逐、pending 并发用例。

---

## 2. 主要残余 P2（影响正确性/契约一致性才列）

1. **hint 细节**（P2-73-1）：326 行 `summaryCorrectionHash=sha256Hex(UTF8(canonicalJson({summaryCorrection})) 或 UTF8 text)` 二选一未定（planHash/报 STALE 依赖）；取“最新”按 `created_txn/rowid` 未定义顺序（created_txn 非时间序，建议 AUTOINCREMENT/created_at+attempt_id）；hint 因窗口放不下被省略时 `retryOfAttemptId=null` 与“无失败”不可区分，是否应审计 `hintOmittedForWindow`；`factAliasHash` 的 canonical 文本格式/截断未定；`factAliasTruncated` 行为未定（P1-73-5）；`summaryCorrectionTokens` 已由 estimate 包含，不再重复计入（已正确），但 `requiredPinnedRefTokens`/`factAliasTokens` 仅 plan 字段缺失（P1-73-2）。
2. **§4.8/错误码旧文案与符号**（P2-73-2）：473 行仍写 `responseText≤summary_max_output_tokens`（非 `plan.summaryMaxOutputTokens`）且“否则 error_code='incomplete_response'|'invalid_finish'|'too_long'|'tool_calls_in_summary'”漏 `summary_contract_invalid:<firstCode>`（§3.3 160 已含）；`too_long` 现在在 validator 前且不归 summary_contract_invalid（符合），`too_large` 只 bytes（符合）；§4.8 保留旧枚举需同步；`summary_fact_evicted` 的语义（“cited 不得驱逐导致容量失败” vs 实际“未引用驱逐后仍超”）名字易误读；`compaction_summary_invalid` 是否记录 capacity/fact_evicted 失败也需 event 类型明确。
3. **§8 Cleanup 未更新 checkpoint-owned payload_refs 删除**（P2-73-3）：325 行说“旧 checkpoint 被 Cleanup 删除时删除该 checkpoint 的 payload_refs(owner='checkpoints') 行”；但 §8 580 行/INV-G1 621 行仍只删 install_artifact item 的 payload_refs，未写 checkpoint-owner 删除；attempt refs 永久（325 行），因此 raw 审计仍保；但 stale checkpoint ref 行不会被清、`payload_refs` 表增长，与 §3.6.3 声明不一致。补 §8/INV-G1 规则与清理事务动作；session erase 时 attempt/checkpoint refs 一并随 DB 擦除；`summary_sections_json` inline ≤ limit（已写）。
4. **§9/§11/design33 同步与测试缺口**（P2-73-4）：
   - §9 591 行、§4.7 465 行已更新 checkpoint_installed/ReadAuditCompaction 字段（**读取模型关闭**）；但 §11.6 632 行仍写“v7.12 摘要契约尚未红队复核”，§11.8 634 行仍“v7.13 修订”；§11.16 643 行已改 v7.14 但未列 4-char/32 pin/min/hint/alias 产品细节。
   - §4.7 462 行 raw 仍有 `默认过滤 excluded?` 问号/重复句；§3.6.3 319 行引用不存在的 §3.6.4（应为 §3.6.3）；§3.4 198 行“summary_max_output_tokens=plan…（effective 值）”在 effective 别名已删除后措辞残留；§3.2 111 行称 `minSummaryOutputTokens` 但 182 行 plan 未列。
   - design33 §9f 222 行仍写旧 `lastSummaryValidationErrors`/“plan/items 不变”，与 §9h 新 hint 语义冲突；§9h 缺纯 marker references/constraints、`1234`/`test`/`[foobar]`/`none  observed`、`taskCompleteLine` 字面 bug、factAlias 多跳祖先/active 身份/目标集、plan fields 冲突、COMPACTION_REQUEST 恢复、§3.4 旧公式等用例。
   - README 更新 v7.14 待复核（本轮后应更新 73）；research/70 仍未进契约（§11.16 仅可选），v7.14 无冲突/无误引用。
5. **副作用/语义边界**（P2-73-5）：275 行 noneLine 的 trailing 标点仅 `.;:,`；全角 `。；：，`/`!` 等由 substantive 的“标点”定义决定，规范未列；占位词按整句 vs 词、空白/连字符归一化未定（`none  observed`、`none-observed`），与 P1-73-4 同源；`[foobar]` 未知 bracket 不视为 invalid_ref_syntax；`[unverified]` 单独行在 references/findings/artifacts 中的合法性随 P1-73-3 修法确定；`substantive` 的 bullet 仅 `-`/`*`，`+`/编号列表未见处理（`1.` 前缀？）需定。
6. **大小/估算细节**（P2-73-6）：295 行 bytes 上限用 `256KiB - len(FIXED_SUMMARY_PREFIX bytes)`（正确保证 inline S_new）；8192 tokens 仍不数学保证 ≤bytes，由字节检查事后兜底（会消耗一次调用；已诚实）；`summaryMaxOutputTokens` 公式用 `contextWindowTokens` 而 summaryWindow 用 `summaryContextWindowTokens`：若 summaryProfile 的 `contextWindowTokens` 与 `summaryContextWindowTokens` 不同（summary 模型窗口更小），0.15×main window 可能偏大，但随后 prompt+maxOut≤summaryWindow 会兜底；32k 示例 §9h 4800 对应 32000，若 contextWindowTokens=32768 则 floor(0.15×32768)=4915，示例口径需统一；`summary_sections_json` 字符串长度/转义后大小按字节检查已写；`maxOutputTokens=0/负/NaN` 配置校验未列。

---

## 3. §11 门禁与必须用户裁决

- **门禁 P1（P1-73-7，§11 未关闭）**：
  - 既有 §11.1–15：硬约束 pin 策略（`unknown_resolved_success` 不可 pin、普通消息不自动识别）；240+ 不写 working_note 的语义 Oracle；verified_answer/verified_fact/artifact_hint 无结构化回执（AskUser 仅文本、v1 默认不自动产生）；真实 token/成本校准；RDB 真机探针（WAL-reset/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB soft/hard/保留 8/只读；stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需用户许可建代码）；v1 范围（server opaque/rollout/legacy/Fork-only）；多模态默认/旧图 marker/`view_image`/三协议 part/摘要 manifest；Host channels 24k/刷新/边界/前置缓存代价；摘要窗口 B4（严格 BLOCKED vs condense_tool_outputs）；UI 分页/旧 JSON 迁移；Fork/revert；`system_context` 废弃迁移；`UpdateHostContext` 预检/外部 payload 写入失败清理。
  - **§11.16** SummaryContract 产品确认（v7.14）：八节+实质/占位规则（4 字符/数字/未知 bracket/占位变体、纯 marker 证据是否有效、taskComplete 判定）；`512+requiredPinnedRefTokens` / 32 pinned 输出下限；hint 省略/来源；fact alias 映射/截断；citedFactIds 禁驱逐/内存预算；raw 审计保留。
  - **§11.17** 语义真实性仍需 Oracle；结构/引用校验不证明语义完整；P1-73-3/4 的规则修补不能替代 240+ no-note Oracle。
  - **§11.6/§11.8/README/design33** 本轮后更新；本轮不改变“未执行验证/未开工”。

- **必须用户裁决**：
  - 纯 marker 证据/引用（references 全为 `[item]/[fact]/[file]/[artifact]`、findings/artifacts 纯证据、constraints 纯 pinned 引用）是否合法及 taskComplete 是否计数；若要求每条再有 4 字符正文，等于拒绝常见合法输出，需产品确认。
  - “实质内容”最小判定：4 字符是否包含纯数字/短词/未知 bracket/占位变体；建议至少 1 个字母/CJK、规范化占位词表、未知 bracket→invalid；是否接受 `test`/`1234` 类无法判语义的残余（仅 Oracle 语义门）。
  - taskComplete 语义：`- task complete` 识别/规范化；任务完成时 d/f/a 至少一个实质的证据门槛；纯 `[item]/[fact]` 证据是否算实质；完成陈述是否需另加依据。
  - `plan.memoryFactIds` 语义：是否为全部 active；未渲染的非 pinned facts 在 Prepare 是否 retire（写 fact_events）；`projectedMemFactIds` 保留/删除；memoryBudget 与 cited 保护的冲突取舍（超预算失败 vs 晋升 cited 保留）。
  - fact alias 多跳/身份/作用域/目标过滤与 >256 截断策略；`old→null` 省略/`[unverified]` 是否可接受；`factAliasTruncated` 是否应阻断重试/归档。
  - raw 审计保留：outbound_attempts/checkpoint refs 永久（直到 session erase）是否符合 256MiB 预算；旧 checkpoint 的 raw 是否随 checkpoint 清理或保持审计永久；`summary_fact_evicted` 错误码命名/行为。
  - hint hash 规范（canonicalJson 对象 vs UTF8 text）；`summaryCorrectionTokens`/`factAliasTokens` 是否需独立重算；同一 base 多次失败/成功周期后 hint 是否应清。
  - 其余既有 §11 门禁（硬约束/AskUser、240+ Oracle、verified_* 回执、token/成本、RDB 真机、存储、stateDigest 验证许可、§11.8 范围、多模态/Host/推理/读分页/usage/spill、摘要窗口 B4、UI 迁移、Fork/revert）同 72。

---

## 4. 结论

- **P0：0**。
- **技术性 P1：6 条**：
  1. **P1-73-1**：§3.2 `COMPACTION_REQUEST`/plan 构造/attempt 创建/返回项被删除，返回清单 1→3、plan 创建细节消失（§3.2 130/INV-C1 仍引用）。
  2. **P1-73-2**：§3.4 180–182 仍是旧输出公式/旧 plan_json 字段，与 §3.2/§3.6 单变量/新字段（hint/alias/requiredPinned/projectedMemFactIds/retryOf）冲突；8192 硬上限可被 §3.4 旧公式/plan 值绕过（profile 9000/131072 例）。
  3. **P1-73-3**：`substantive` 移除合法 marker 后要求 ≥4 字符，又被套到 constraint/findings/artifacts/references 所有行 → 纯 marker 证据/引用/纯 pinned 引用被误拒，references 纯引用列表全被拒，与模板/实际合法输出冲突。
  4. **P1-73-4**：近空 4 位数字/短词/未知 `[foobar]`/`none  observed`/`none-observed` 仍可通过；276 行 taskCompleteLine “去 bullet 后等于 `- task complete`”字面无法匹配，task-complete 的 d/f/a 实质要求可绕过；taskComplete + decisions=`1234` 也通过。
  5. **P1-73-5**：factAliasMap 只对 active A 建 copied 边且留有“从旧沿反向？”；多跳 fork 经非当前 active 祖先、跨线程 active 多目标、仍 active 旧 fact 身份、alias 目标未限 plan.memoryFactIds、>256 截断策略均未唯一确定。
  6. **P1-73-6**：`plan.memoryFactIds = plan.projectedMemFactIds`（301 行）未在 plan_json 定义；若 projected 子集则 active set == plan.memoryFactIds 必 STALE；若 memoryFactIds=全部 active，则 allowed/prompt 包含未渲染 facts，citedFactIds 保护又强制 M_new 纳入，与 memoryBudget 3360（8×600=4800）冲突；未渲染 facts 的 retire/省略语义未定。
- **门禁 P1：1 条（P1-73-7）**：§11（含 §11.16/17）未过；§11.6/§11.8/design33 §9f 尚未同步到 v7.14/73。
- **是否仍阻塞开工：是。** v7.14 实际修掉了 72 的多项（none 直接变体、step6 豁免、动态 min、hint 来源/省略、factAlias 框架、superseded 方向、facts 写入阻塞、cited 保护、too_long/too_large、raw 生命周期、§9 审计），但 §3.2/§3.4 的 plan 契约破坏、纯 marker 误拒、4 字符绕过、taskComplete 字面 bug、alias 多跳/身份、facts 投影/active 冲突都是规格冻结前必须修的硬问题；§11 门禁与用户裁决未过。**本文件不是通过证书，不建议现在开工。**

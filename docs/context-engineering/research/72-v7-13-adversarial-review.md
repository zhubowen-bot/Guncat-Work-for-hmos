# 72 — Lean v7.13（design/32 @`d71ba2f`）独立红队复审：71 号修订闭合度与新反例

时间：2026-12-31 UTC（Round 33）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `d71ba2f`，正文 v7.13，623 行）；`design/33-validation-system-design.md`（251 行，§9g）；`research/71-v7-12-adversarial-review.md` 已归档；README 更新。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.13 对 71 的修订有实质落地：全空 none 的直接组合被拒、goal 不允许 none、next_steps 不允许 none、`allowedItemIds` 加入 tail/旧 summary item/pinned source、`missing_pinned_ref` 规则写入、路径 relpath 语法与 256KiB 硬校验、`effectiveSummaryMaxOutput` 512 下限与 8192 硬上限、错误码 `summary_contract_invalid:<firstCode>` 进入 §3.3、STALE 优先、失败 attempt 的 raw payload_refs、成功 checkpoint 的 raw refs、fork 继承复制三列并写 refs、raw 路径三列 NULL、`§9` 旧 state_version 文案、§3.4 step9 重复段、§4.7 raw 问号开头等都已处理。**但仍有 6 条技术性 P1**（近空 goal/next_steps 仍可通过；输出上限/plan/checkpoint 字段未统一；hint 流程三套公式与 plan/签名/省略策略不一致；旧 fact id 的 superseded/多跳 fork 映射缺失；512 常量不足以覆盖 32 个 pinned 的必引用输出；allowedFactIds/evicted facts 与校验、安装、prompt 时点不一致），**另有 §11 门禁 P1**。**P0=0；技术性 P1=6；门禁 P1=1；仍阻塞开工。** 本文件不是通过证书。

---

## 0. 71 号 P1 闭合度

| 71 项 | v7.13 处理 | 判定 |
|---|---|---|
| P1-71-1 raw payload 闭包 | 失败写 `payload_refs(owner='outbound_attempts', kind='response_payload')`（305 行）；成功写 `checkpoints/summary_raw`、S_new `items/summary`（306/198 行）；fork 继承写 T2 checkpoint refs（84/310 行） | **正常路径关闭**；生命周期/校验成功但容量失败/validator step9 无 owner 等残余 → P2-72-1 |
| P1-71-2 全空摘要 | goal/next_steps none/task complete 被 274/295 行禁止；next_steps=task complete 要求 d/f/a 至少一个非 none | **未完全关闭**：近空/占位变体仍通过，且 step6 与 none 白名单矛盾 → **P1-72-1** |
| P1-71-3 旧 summary 引用 | `allowedItemIds` 加 previousSummaryItemMarkerIds（282 行）；旧 fact 必须改写到 active id（283 行）；fork 单跳 copied_from 映射写入（283 行） | **item 引用关闭**；旧 fact 的 superseded/多跳 fork 映射缺失 → **P1-72-4**；eviction 时点 → **P1-72-6** |
| P1-71-4 pinned raw_tail | `allowedItemIds` 含 active pinned source（282 行）；prompt 必须列 pinned source（284 行）；constraints 缺任一 pin→`missing_pinned_ref`（286/298 行） | **关闭**；validator 签名无显式 pinned 列表、bare marker 语义 → P2-72-4 |
| P1-71-5 min output | 定义 `effectiveSummaryMaxOutput`（111/280 行）≥512；§3.6 检查；bytes ≤256KiB | **部分关闭**：512 常量不随 pinned 数/ID 长度变化 → **P1-72-5**；§3.4/§3.2 129/Arm/checkpoint 仍用旧极限 → **P1-72-2** |
| P1-71-6 hint | 307 行加 `summaryCorrection*`/retryOf、render 必须含 hint、planHash 覆盖；design33 更新 | **未关闭**：plan_json/render 签名/预算/省略策略三套写法 → **P1-72-3** |
| P1-71-7 256KiB/外置 | 280 行：raw/summaryText/sections_json ≤256KiB；超限 `too_large`，不外置；8192 硬上限 | **基本关闭**（正常 token 范围）；8192 token 不数学保证 bytes、S_new 外置边界/too_large 顺序 → P2-72-2/5 |
| P1-71-8 错误码 | §3.3 160 行失败枚举含 `summary_contract_invalid:<firstCode>`；STALE 优先 | **§3.3 关闭**；§4.8 452 行残留旧“否则”枚举/`summary_max_output_tokens`；too_long vs too_large → P2-72-2 |
| P1-71-9 fork 三列 | 继承复制三列+payload_refs；raw 路径三列 NULL（84/89/310 行）；§3.4 step10 写三列/refs（198 行） | **关闭**（字段/refs/stateDigest）；checkpoint-owner refs 生命周期 → P2-72-1 |
| P1-71-10 路径/行语法 | 276–279 行：id/relpath 语法、marker、CRLF/trim/空行、256KiB；findings/artifacts/references marker 清单对齐 | **主体关闭**；step6 与 none 白名单冲突（P1-72-1/ P2-72-3）；校验在规范化前/后、fence 范围、preamble 未定义 → P2-72-3 |

---

## 1. 技术性 P1（6 条）

### P1-72-1 goal/next_steps 的“实质内容”仍可被近空/变体占位绕过；step6 又与 none 白名单直接冲突

- **事实**：274 行：“goal 绝不允许 none/task complete；next_steps 仅允许 `- task complete` 或实质内容，不允许 none；若 next_steps=`- task complete`，则 decisions/findings/artifacts 至少一个必须为实质内容（非 none）；否则至少 goal + next_steps 实质即可，其他可为 none。”但 §3.6.2 295 行 `placeholder_not_allowed` 只按字面检查 goal/next_steps 为 none/task complete、或 next_steps=task complete 时 d/f/a“均非实质”；**没有定义“实质”**，也没有对 goal/next_steps 的占位变体清单、最小词数/语义检查。297 行 `missing_evidence_marker` 又写“findings/artifacts/references 任一行不含允许 marker”——未写“非 none 行”。
- **反例 A（不触发 task-complete 约束）**：
  ```
  [SECTION goal]
  - none observed.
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
  - none observed.
  [SECTION references]
  - none observed
  ```
  `goal/next_steps` 行尾有句点，**不等于**精确 `- none observed`，也不等于 `- task complete`；295 行的 none/task-complete 判断不触发；next_steps 不是 task complete，故 d/f/a 非 none 要求不适用；其余节 none 被 3.6.1/274 允许；findings/artifacts/references 按 intended none 豁免则无证据 marker 检查；无 item/fact/pin；大小通过。结果：**goal 与 next_steps 均无实际内容，仍通过**。
- **反例 B（单 marker/点号/短横）**：`goal: [unverified]`、`next_steps: .` 或 `-`、各节 none。`[unverified]` 是 278 行允许的字面量；goal/next_steps 不在 step6 的证据要求内；step5 只校验 file/artifact 路径和 item/fact 引用；step4 只剩字面 none/task complete；通过。`-`、`...`、`N/A`、`none observed`（无短横）同理。
- **反例 C（task complete 仍可近空）**：`next_steps: - task complete`；`decisions: [unverified]`（非 none，无 marker 要求；或 `decisions: -`），findings/artifacts/none；`goal: [unverified]`。295 行“d/f/a 至少一个非实质(non-none)”只看到 decisions 非 none；没有证据/内容实质检查；通过。即使 goal 只写一个字符也通过。
- **反例 D（step6 照字面）**：任何合法的 findings/artifacts/references `- none observed` 节，其唯一行不含 `[item]/[fact]/[file]/[artifact]/[unverified]`；297 行按字面 → `missing_evidence_marker` 拒绝。这与 274 行“其他可为 none”和 3.6.1 模板直接冲突。**若实现按 intended 豁免 none，则反例 A/B/C 通过；若按 297 字面，则正常“无 findings”的合法摘要被拒**——两种实现至少一种错误。
- **修**：给出可执行的 `substantive(section, lines)` 谓词（非空白、非已知占位变体、非空 bullet、非仅 `[unverified]`/纯标点；goal/next_steps 至少含一个非 marker 的实质词/短语；task-complete 时 d/f/a 的“实质”按同一谓词）；把占位变体（`none observed` 任意尾标点/多空格/大小写、`-`、`.`、`...`、`N/A`、`TBD`、空 bullet 等）列入 `placeholder_not_allowed`；297 行改为“findings/artifacts/references 的**非 none 行**”；补 A/B/C/D 的负向用例。

### P1-72-2 `effectiveSummaryMaxOutput`/`summaryMaxOutputTokens` 在 §3.2/§3.4/§3.3/§4.8 与 checkpoint 字段中仍是多套值

- **事实**：
  - §3.2 111 行：`effectiveSummaryMaxOutput = min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens), 8192)`，必须 ≥512；plan 校验用 `effectiveSummaryMaxOutput`。但同段 plan 对象仍写 `summaryMaxOutputTokens`，**无 effective 字段**；§3.2 129 行仍按 `summaryPromptEstimate+summaryMaxOutputTokens` 选 cut。
  - §3.4 180 行仍是旧式 `summaryMaxOutputTokens = min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))`（无 8192 硬上限、无 512 下限、无 effective），181 行仍按旧式选 cut；182 行“plan_json 唯一字段”仍是旧字段（无 effective/hint）。
  - §3.3 Arm 142 行仍用 `summaryMaxOutputTokens` 与 committed plan/promptSpec 估算；§3.3 Record 160 与 §3.6 280 行用 `effectiveSummaryMaxOutput`；§4.8 452 行又写 `≤summary_max_output_tokens`。
  - §3.4 198 行 checkpoint 的 `summary_max_output_tokens` 写“=`summaryProfile`+estimatorVersion”（按 profile 原始配置，而非 effective）；stateDigest/审计读取该列。
- **反例 A（上限）**：`summaryProfile.summaryMaxOutputTokens=131072`、contextWindow=1M、summaryWindow=1M。§3.2/§3.6 的 effective=8192；§3.4 的旧公式=131072；§3.4 按 `prompt+131072≤1M` 选 cut，§3.2 按 `prompt+8192≤1M` 选 cut：同一状态可得两个不同 prefix/cut、两个 planHash/request_digest。Arm 按旧式 131072 检查，Record 按 8192 校验，checkpoint 记录 131072；审计/测试无法判断实际输出上限是哪个。
- **反例 B（下限）**：`summaryMaxOutputTokens=200`、1M 窗口。§3.2 111/§3.6 280 因 effective=200<512 返回 `BLOCKED_SUMMARY_WINDOW{summary_max_output_below_contract_min}`；§3.4 180/181 旧式不检查 512，`prompt+200≤1M` 可创建 attempt；Arm 142 可放行；随后 Record 以 effective 200（或按 §3.4 记录 `summary_max_output_tokens=200`）工作。同一配置 Prepare 可以 BLOCK 也可以创建。
- **反例 C（记录值）**：`summaryMaxOutputTokens=8192`、窗口 32k：effective=4800（0.15×32768）；old=4800；checkpoint 198 写 summaryProfile 原值 8192，与 effective 4800 不同；审计“summary_max_output_tokens”与实际输出 limit 不符；Record 用 4800，`summary_max_output_tokens`=8192。
- **修**：把 `effectiveSummaryMaxOutput` 定义为唯一值并在 plan 中命名为 `summaryMaxOutputTokens`（或新增字段、删旧字段），同步 §3.2 129、§3.4 180–182、§3.3 Arm 142、Record 160、§4.8 452、checkpoint 198（`summary_max_output_tokens=effectiveSummaryMaxOutput`）、stateDigest/审计；旧公式/旧值从规范中删除；补 A/B/C 三个配置用例。

### P1-72-3 hint 流程仍未闭合：plan_json/render 签名/promptSpec 未更新，预算有三套写法（含重复计数），省 hint 与 BLOCKED 二选一非确定

- **事实**：
  - 307 行：Prepare 生成 `summaryCorrection`（≤512 tokens，hash/canonical），**纳入 plan_json**：`summaryCorrectionHash`, `summaryCorrectionTokens`, `retryOfAttemptId`；`renderSummaryPrompt(...)` 必须包含 hint 文本或 plan `summaryCorrection:null`；`summaryPromptEstimate` 包含 hint tokens；`request_digest` 经 planHash 覆盖；若 hint 导致超窗，“**可省略 hint（plan.summaryCorrection=null）或返回 BLOCKED_SUMMARY_WINDOW**”。
  - 但 §3.4 179 行 `renderSummaryPrompt` 签名仍是 `(prefixItems, memoryFactsSnapshot, profile, promptVersion, summaryContractVersion)`，**无 hint 参数**；§3.4 182 行“plan_json 唯一字段”不含 `summaryCorrectionHash/Tokens/retryOfAttemptId/summaryCorrection`；§3.2 111 行 plan 对象也不含；promptSpec 重建（111/179 行）只列 prefix items/facts/profile/promptVersion，无 hint/firstCode 来源。plan 只存 hash/tokens/retryOfAttemptId，未定义如何从 committed 数据恢复 hint 文本（retryOfAttemptId→attempt.error_code 可恢复 firstCode？未写）。
  - 预算三套：§3.2 111 行 `summaryPromptEstimate(含 hint) + effectiveSummaryMaxOutput ≤ summaryWindow`；§3.6.1 280 行 `summaryPromptEstimate + effectiveSummaryMaxOutput + hintTokens ≤ summaryWindow`；§3.6.3 307 行“summaryPromptEstimate 包含 hint tokens”；§3.4 180 行（旧）完全不含 hint。字段名还有 `hintTokens`（280 行）与 `summaryCorrectionTokens`（307 行）。
  - 307 行“可省略 hint 或返回 BLOCKED_SUMMARY_WINDOW”是同一输入两种允许行为；省略时 plan/planHash 是否与无 hint 时相同、attempt 是否创建、summaryCorrection:null 的字段取舍未定。
  - “本 thread 最近一次失败为 failed_validation(prefix) 且与当前 plan 同 base/plan 类”未定义选择：最近一次**failed_validation attempt** 还是最近一次 attempt/失败事件？跨成功压缩周期、跨 generation/base_checkpoint、多次失败、turn attempt 穿插时如何取；`retryOfAttemptId` 指向谁。
- **反例（紧窗口）**：summaryWindow=10000，base prompt 9000 tokens，hint 300 tokens，effective=512。§3.2 111（estimate 含 hint=9300）：9300+512=9812≤10000 → 通过；§3.6.1 280 若 summaryPromptEstimate 已含 hint（9300）再加 hintTokens：9300+512+300=10112>10000 → BLOCK，若 estimate 不含 hint（9000）：9000+512+300=9812 → 通过；§3.4 180 old：9000+512=9512 → 通过。三处得出 pass/block 不同结果；若 pass，plan_json 按 §3.4 不含 hint/hash，request_digest 不覆盖 hint，实际 prompt 却含 hint（1290 tokens?）超预算或 WYSIWYG 不一致；若按 §3.6.3 把 hash 进 plan，planHash 改变但 §3.4 182 旧计划字段/§3.2 111 plan 对象没有声明。
- **反例（选择）**：compaction attempt A（base checkpoint C1）因 unresolved_fact_ref failed_validation；随后某次成功安装 C2；下一次压缩 cycle（base C2）Prepare 若“最近一次失败”按 thread 全部 failed_validation 取到 A，会附加过时的 C1 提示；若“同 base/plan 类”要求 base_checkpoint 相等，则 A 不应取；规则没有定义选择查询与“成功安装后清除/忽略旧 hint”。同一 thread 两次失败（A 先 firstCode X，B 后 firstCode Y）若取错，纠正文本也会错。
- **修**：把 hint 作为正式参数/字段：`renderSummaryPrompt(..., summaryCorrection?)`；plan 增加 `summaryCorrection`（文本或 null）/`summaryCorrectionHash`/`summaryCorrectionTokens`/`retryOfAttemptId`，同步 §3.2/§3.4 plan_json 唯一字段与 planHash；promptSpec 明确由 plan+retryOfAttemptId 的 attempt.error_code 重建；`summaryPromptEstimate` 明确是否含 hint，**只加一次**；删除三种公式中两种；省 hint vs BLOCKED 二选一定死（建议：能省则省并确保无 hint 的 digest 一致，或一律 BLOCKED，不得两可）；定义最近失败选择（同 thread、kind=compaction、state=failed_validation、error_code 前缀、base_generation/base_checkpoint/base_head 与当前计划一致、`attempt_id` 最新；成功安装后自然无同 base 的失败）；补紧窗口/多次失败/跨周期用例。

### P1-72-4 旧 summary 中的 fact 引用在 superseded（退休）与多跳 fork 下没有可用的“新 id 映射”，prompt 不足以让模型正确重写

- **事实**：283 行：`allowedFactIds` 只含 M_new 实际渲染的 active fact ids；retired/superseded fact id 不在 allowed；旧 summary 中的旧 fact 引用“必须由模型改写/删除”，prompt 提供 active facts 列表 + `copied_from_fact_id` 映射，T2 fork 后指向新 fact_id。95 行：fork 复制 facts 生成新 fact_id，`copied_from_fact_id` 原 id。318 行：supersede 只追加 `fact_events('superseded', fact_id=old, related_fact_id=new)`，新 fact 的 `copied_from_fact_id` 为空。
- **反例 A（superseded）**：summary S1 的 findings 引用 `[fact:f1]`；之后模型 `save_note` 创建 f2 并 `supersedesFactId=f1`（fact_events superseded f1→f2；f1 非 active，f2 active）。下一次压缩 prompt 展示 S1 原文（含 `[fact:f1]`）；active facts 列表只有 f2；`copied_from_fact_id` 映射无 f1→f2（f2 是 supersede，不是 copy）；若 f2 文案已改写，模型无法从 active 列表知道 f2 是 f1 的继任者，也没有 superseded 关系渲染承诺。模型保留 f1→`unresolved_fact_ref`；若要“改写为新 id”，prompt 没给；只能删掉或 `[unverified]`，丢失证据。
- **反例 B（多跳 fork）**：T1 有 S1 引用 `[fact:f1]`；Fork T1→T2（继承向量保留 S1），facts 复制 f1→f2（`copied_from=f1`）；T2 未压缩；Fork T2→T3（继承向量仍保留 S1），facts 复制 f2→f3（`copied_from=f2`）。T3 active facts 只有 f3；`copied_from` 映射只有 `f2→f3`；旧 summary S1 引用的 f1 在 T3 无直接映射（prompt 不会列 f2 是 f1 的复制，除非额外渲染祖先链）。模型照 S1 写 `[fact:f1]`→拒绝；写 `[fact:f2]`→f2 不在 allowedFactIds（T3 active）→拒绝；唯一合法 f3，但 prompt 未告诉模型 f1 与 f3 的关系。
- **反例 C（旧 summary 改动）**：即使模型知道应改，prompt 要求“重写为新 id 或省略/按 [unverified] 处理”；对 superseded/多跳，没有映射，只能靠猜测或丢信息；重试提示只含 firstCode（P1-72-3），不会提供 f1→f3 对应；可多次失败。
- **修**：Prepare/Record 从 committed facts/fact_events/fork 祖先链构造 `previousSummaryFactRewriteMap`：对旧 summary 中出现的每个 `[fact:old]`，若其当前 active 后继为 new（同 thread supersede 链、fork copied 链的传递闭包），prompt 显示 `[fact:old] → use [fact:new]`；若无 active 后继，显示“stale, omit or [unverified]”；`allowedFactIds` 仍只 active，但模型能确定改写；将各历史 fact id 的映射纳入 plan/prompt/审计；补 supersede、连续两次 fork、退休无后继、旧 summary 同时含 item/fact 的用例。另：design33 9g “`[fact:old]` 在 retired/fork 改号后必须解析到新 active id”应与 283 行“旧 id 不在 allowed、必须模型改写”统一措辞，明确是模型输出改写而非 validator 自动解析。

### P1-72-5 `SUMMARY_CONTRACT_MIN_OUTPUT_TOKENS=512` 是常量，未覆盖 32 个 pinned 必须逐条引用时的最小合法输出

- **事实**：280 行固定 `SUMMARY_CONTRACT_MIN_OUTPUT_TOKENS=512`，只要求 `effectiveSummaryMaxOutput >=512`，并把输出估算>effective 判 `too_large`。286 行：constraints **必须逐条引用每个 active pinned_constraint**，缺任一项→`missing_pinned_ref`；pinned 最多 32 条（321 行）；276 行 `[fact:<id>]`/`[item:<id>]` 的 id 可长达 128 字符。plan 没有从 pinned 数量/ID 长度计算最小输出。
- **反例**：32 条 active pinned_constraint，fact ids 是 128 字符合法 ID（`^[A-Za-z0-9][A-Za-z0-9:_-]{0,127}$`，如随机字母数字；或 source item 128 字符）。仅 constraints 就需 32 个 `[fact:<id>]` 或 `[item:<source>]` marker；32×128 字符的 ID 共 4096 ASCII 字节，按通常 BPE（3–4 字符/token）即 >1000 tokens；即使取极乐观 8 bytes/token 也仅 ID 就 512 tokens，尚未计 `[fact:]`/`[item:]` 包装、BEGIN/END、8 个 header、goal/next_steps 的实质内容、其他节的 none 行。模型在 provider max output=512 时必截断，或输出 >512 被 Record `too_large`/`too_long`；每次重试同配置，Prepare 却因 effective=512≥512 且 prompt+512≤summaryWindow 放行，不会提前 `BLOCKED_SUMMARY_WINDOW`。即使实际 fact ID 较短（如 35 字符），32×~12 token=384 加上头/尾/标题/实质行也逼近或超过 512；没有证明余量。
- **影响**：P1-71-5 的“输出下限”从“未定义”变成了“一个不随必需引用变化的常量”，对多 pinned 场景仍是不可满足的配置；生成调用/重试被浪费，最终尽 `compactions_in_run`。且 constraint 校验要求每条 pinned，模型不能合法省略引用以适配 512。
- **修**：Prepare 计算 `minContractOutputTokens = estimateTokens(BEGIN+END + 8 headers + 最小 goal/next_steps 实质行 + 8×最小 none 或实际必需行 + Σ pinned 最小引用 token（按实际 fact/source id 长度，含 marker/wrapper） + 安全余量)`；若 `effectiveSummaryMaxOutput < minContractOutputTokens`，在创建 attempt 前 `BLOCKED_SUMMARY_WINDOW{reason:'summary_max_output_below_contract_min'}`；或把 pinned 引用/输出上限做成 product-level 受限（如 32 pins 时提升 token 上限/精简 ID），但须显式；测 32 pinned 长 id/短 id 与窗口边界。

### P1-72-6 `allowedFactIds`（M_new 实际渲染）/prompt 的 renderedFacts/plan.memoryFactIds/安装容量驱逐的时点与集合未冻结：可在校验后驱逐 fact，或拒绝 prompt 中合法的 fact

- **事实**：283 行 `allowedFactIds = M_new 实际渲染的 active fact ids（含 pinned；被容量预检驱逐的非 pinned 事实不得被引用）`；§3.3 160 行 step2 先做契约校验；§3.3 161 行 step3 才执行 §3.4 安装（其中 194 行安装前 `estimateProjection` 超硬窗时“先收缩 R_user…再驱逐非 pinned memory facts”）。§3.4 step 5/184 行 M_new 按当前 active facts 过滤/驱逐后渲染；179 行 prompt 用 `memoryFactsSnapshot`；§3.2 111 行 plan 有 `memoryFactIds`。四个集合（allowedFactIds、renderedFacts、memoryFactsSnapshot、plan.memoryFactIds、最终 M_new facts）**未定义相等/冻结规则**。210 行明确 **compaction prepared/armed 期间允许 AcceptInput**，新输入保持 accepted、不进入当前 E/摘要，但 194 行安装 precheck 会按当前 pending 重算 projectedTokens 并驱逐 facts；新 pending 可在摘要模型调用期间到达。
- **反例 A（校验后驱逐，装入悬挂引用）**：当前 active facts f1..f8；压缩摘要 prompt 显示全部 `[fact:f*]`，模型在 findings 写 `[fact:f8]`；Record step2 校验时按当时 M_new/active 集，`f8 ∈ allowedFactIds`，通过。摘要生成期间（或 Arm 后）用户 AcceptInput 一条大 pending（compaction 期间允许；不进入当前 E/plan/摘要）；install step9 `estimateProjection` 含 pending 后 > hardWindow，按 194 行驱逐非 pinned f8（并可能收缩 R_user），仍能安装；最终 M_new 实际渲染不含 f8；S_new 已通过校验并带 `[fact:f8]`，但 f8 不在 M_new；`allowedFactIds` 规则“被容量预检驱逐的非 pinned 事实不得被引用”被违反。若 validator 只读 prompt 时 facts，则 f8 当时确实 active；若 validator 预读未来驱逐结果，则与 prompt 不一致。
- **反例 B（事后集合拒绝 prompt 合法引用）**：同样 pending 在 Prepare 后到达；Prepare 时 prompt 的 `memoryFactsSnapshot` 含 f8，plan.memoryFactIds 含 f8；Record 时若按“当前/最终内存预算将驱逐 f8”的 allowedFactIds 校验，则模型依据 prompt 写 `[fact:f8]` 被 `unresolved_fact_ref` 拒绝；prompt 从未告知 f8 会被淘汰；重试提示只说 unresolved_fact_ref；用户/编排需要放弃 pending 或重 Prepare。此路径至少是稳定拒绝/多轮失败。
- **反例 C（集合不一致）**：若 §3.4 Prepare 已按 130 行预检缩 R_user/驱逐 facts 后生成 plan.memoryFactIds，但 prompt 179 用全体 `memoryFactsSnapshot`（未同步 plan 缩后集合），或 160 行 validator 的 `renderedFacts` 与 `M_new actual` 不同：模型看到/被允许的 facts 与 M_new 不一致；安装后 S_new 引用不在 M_new 的 fact。
- **修**：把“本次摘要可引用 facts”在 **Prepare/plan 时冻结**为 `plan.memoryFactIds`（=allowedFactIds=renderedFacts=prompt facts），M_new 安装时必须精确渲染该集合；安装前容量收缩只允许丢弃 R_user/old facts **不在 plan.memoryFactIds**；若 step9 在 plan 之外必须驱逐 plan 已冻结 fact（因新 pending），返回 `new_input_capacity`/失败并让新 Prepare 重选（不安装一个引用被删 fact 的 summary）；明确 `renderedFacts` 参数=plan.memoryFactIds 的 facts；补“摘要/pending 并发、step9 驱逐、重 Prepare”用例。

---

## 2. 主要残余 P2（影响正确性/契约一致性才列）

1. **raw payload refs 生命周期与容量/校验成功边界**（P2-72-1）：
   - 306 行成功只写 `payload_refs(owner='checkpoints')`（无 outbound_attempts ref）；305 行验证失败写 `owner='outbound_attempts'`；而 300 行 validator success “并写 payload_refs”未指定 owner/时点。若 summary 校验成功但安装 step3 因容量失败（160 行容量分支只写 response_hash/usage/event），raw response payload 是谁的 owner、是否需要 outbound_attempts ref 未定；若 validator 已写 checkpoints ref 又无 checkpoint，将产生悬空 owner。
   - 校验成功但 plan STALE 已在验证前返回（160 行先 STALE），raw 不存；正常。
   - `payload_refs(owner='checkpoints')` 在 CleanupOldCheckpoints 删除旧 checkpoint 行时**没有删除规则**（559 行只删 install_artifact items 的 payload_refs；checkpoint 列不在其列）。若保留，raw 永不回收；若删除，旧 checkpoint 的 raw 审计随后可 GC；须明确 raw 是永久审计根还是随 checkpoint 清理，并给 ref 删除/保留规则；fork 派生 cp 的 refs 同样。
   - attempt 列/ref 永久保留（attempt 不删）→失败 raw 永久占 storage；是否接受/审计保留策略。
   - 结论：71-1 正常路径（成功/失败/继承 fork）确实写入；但 owner 生命周期与 capacity-after-validation 路径仍有规格空洞，需补。
2. **错误码/顺序残余**（P2-72-2）：
   - 160 行在 validator 之前先做 `responseText 估算≤effectiveSummaryMaxOutput`，超则 `too_long`；而 §3.6.2 step8（299 行）把“输出估算>effectiveSummaryMaxOutput”归 `too_large`→`summary_contract_invalid:too_large`。同一超 token 响应经 Record 会得到 `too_long`（非 summary_contract_invalid，不触发 hint），validator 直调会得到 too_large；299 的 estimate 分支在 Record 路径不可达/双码。建议 token 超限→too_long，bytes/JSON 超限→too_large，并删 299 estimate 子句或调整 precheck。
   - §4.8 452 行仍写 `≤summary_max_output_tokens`（非 effective）且“否则 error_code='incomplete_response'|'invalid_finish'|'too_long'|'tool_calls_in_summary'”漏 `summary_contract_invalid:<firstCode>`；§3.3 已含，二者需统一。
   - §3.6.2 291 行“返回第一个 errorCode（全部 reasons 另存 event/audit）”：未定义是短路还是继续收集全部 reasons；`reasons` 元素 schema/顺序、`error_message` 摘要、失败 replay 如何重建完整 `reasons`（attempt 只存 firstCode/摘要，event 需按 attempt 查）未定义；STALE 失败是否写 raw response_payload_id 也未写。
3. **校验器输入签名/规范化/行语法残余**（P2-72-3）：
   - 291 行 `validateSummary` 参数无 `activePinnedConstraints`/pinned source 列表；需从 `renderedFacts` 推导或补充参数；`allowedItemIds` 用 plan.prefix/tail，而参数另有 `coveredPrefixItems/allowedTailItems`，二者若不同以谁为准未写。`missing_pinned_ref` 必须逐个核对 active pin 的 fact/source；一个 `[item:<source>]` 可同时满足同一 source 的多个 pin（若视为合法则说明；若不应则需 pin id 对应）。
   - 校验在 `rawText` 上还是在 279 行规范化后文本上未写：`[SECTION goal]   ` 尾空白/CRLF（244 行要求行尾 LF、273 行精确无空白、279 行 trim trailing/CRLF→LF）在 raw 检查会被判非精确 header，规范化后通过；同一输出两种结论。应先规范化再格式校验（或明确 raw 必须 LF 并拒绝 CRLF），并说明 `rawRef` 仍存原文。
   - 287 行“fenced code 包裹（``` 起始/结束 invalid）”与 293 行“包裹整体”是否只拒整体包裹，还是任何节内 fenced code（如 findings 引命令行代码块）不清；`markers 外不得有文本`不覆盖 BEGIN 与首个 header 之间/最后节与 END 之间的多余文本（是否计入 section/忽略未定义）；未知 marker（`[foo:x]`、`[unverified:x]`）、`[file: ]`（单空格 relpath 长度 1 合法？）、`[file:</etc>]`、marker 内含 `[` 等边界未规定；`decisions` 等非证据节可含非法 marker 是否检查未明。
   - 279 行规范化会改正文（CRLF、尾空白、多空行折叠），需说明 `summaryText`/`summary_sections_json` 基于规范化文本，且 `summary_sections_json` 各 section 值的提取（是否含尾随空行、如何切上下界）未定义；它进 stateDigest（532 行）导致 golden 不确定。
   - `[file:]`/`[artifact:]` 与 artifact 节允许的 marker 清单在 257/260/269 行与 step6 是否完全一致；`[fact]` 在 artifacts 节不被列（可接受）但若出现是否算证据/非法未明。
4. **§9/审计与旧文案未闭合**（P2-72-4）：
   - 311 行声称 §9 审计读模型已加入 summary_format/contractVersion/sections/raw/validation errors/raw response hash；但 §9 570 行仍只有旧 `checkpoint_installed` 字段清单，没有 summary 字段/验证事件/raw hash；199 行 checkpoint_installed 事件 payload 列表也未加；430 行 `ReadAuditCompaction` 无返回 schema。审计读模型实际上只能靠 checkpoint 行（且派生 cp 字段已修）；validation errors/replay reasons 无查询契约。
   - §11.6（611 行）仍写“v7.12 摘要契约尚未红队复核”，未更新到 v7.13/72；§11.16（622 行）仍称“v7.12 §3.6”；§11.8 已 v7.13；§4.7 441 行 raw 仍残留 `默认过滤 excluded?` 问号/重复句；§3.4 194 重复段已删（关闭）；§9 state_version 已改 thread_version（关闭）。
   - design33 §9g 仍缺：goal `-`/`[unverified]`/`none observed.` 近空与近空 task-complete；superseded/多跳 fork fact 映射；32 pinned 长 ID 的 512 下限；hint 三公式/省略 vs BLOCKED/最近失败选择；raw payload 在 checkpoint prune/capacity-after-validation 的 refs；too_long vs too_large；`- none observed` 与 step6 的冲突；路径/规范化顺序。§9g“`[fact:old]` …必须解析到新 active id”需明确是模型改写而非 validator 自动映射。
   - §11.16 产品确认需加入：512 min/32 pins、hint 纠正策略、旧 fact 重写/丢弃、raw 审计保留期限。
5. **S_new/8192 与 bytes 的保证**（P2-72-5）：
   - 280 行称 8192 硬上限“保证 raw/sections/S_new 各 ≤256KiB”；token 上限不等于 bytes 上限（长 ID/罕见 token/高字节 token 可 >256KiB），只能靠随后 bytes 硬校验 `too_large` 兜底；这会在模型调用后才失败、可能反复重试，plan 未做 worst-case bytes 预算。建议 plan/estimate 用最坏 bytes/token 或保留硬校验并标“可能事后失败”。
   - 同段“S_new payload ≤256KiB（prefix+summaryText 计入；若因前缀导致超限…按 external payload 存储仍允许”自相矛盾：S_new 到底是硬 ≤256KiB 还是可 external？external 需 payload_refs/闭包（有）；请明确阈值与条件。raw/summaryText/sections 硬 ≤256KiB 已写，S_new prefix 边界需补。
   - `summary_sections_json` 的 canonical JSON 是否包含 `contractVersion` 字段/固定键序与 `summaryText` 的具体提取；若 sections 值含/不含尾换行，stateDigest 值不同（P2-72-3）。
6. **compactions_in_run/idle、hint 选择与 §11 剩余**（P2-72-6）：
   - 308 行 idle manual 不计但“受用户/调用限制”无具体上限；无 `BLOCKED_SUMMARY_CONTRACT` 问号已删（关闭）；`RequestCompaction(retry)` 重置计数；hint 仅一般性 firstCode 模板（≤512）不说明具体违规 id/section（帮助有限）；两次失败取“最近一次”语义见 P1-72-3。
   - research/70 仍未进契约（§11.16 仅作可选），v7.13 未误引用为已采纳；无新契约冲突，仍按 71 的评论：可选现场派生 execution_digest、需另行裁决/预算/审计/Oracle，不能替代语义门。
   - 其余既有 §11 门禁未动（硬约束/AskUser、240+ no-note Oracle、verified_* 回执、token 校准、RDB 真机、256MiB/soft-hard、stateDigest 验证许可、§11.8 范围、多模态/Host/推理/读分页/usage/spill/摘要窗口 B4/UI 迁移）。

---

## 3. 结论与是否阻塞

- **P0：0**。
- **技术性 P1：6 条**：
  1. **P1-72-1**：goal/next_steps 的实质判定可被 `- none observed.`、`[unverified]`、`-`、点号等近空内容绕过；task-complete 的“至少一个实质”只按非 none；step6 又按字面要求 findings/artifacts/references 每行含 marker，与 none 白名单矛盾。
  2. **P1-72-2**：`effectiveSummaryMaxOutput`（8192 硬上限/512 下限）与 §3.2 129、§3.4 180–182、§3.3 Arm 142、§4.8 452、checkpoint `summary_max_output_tokens`（198 行）不一致；同一配置可得到不同 cut/limit/记录值，甚至 BLOCK 与可创建并存。
  3. **P1-72-3**：hint 未进入 §3.2 plan 对象/§3.4 “plan_json 唯一字段”/`renderSummaryPrompt` 签名/promptSpec 重建；预算有含 hint、再加 hintTokens、不含 hint 三套，重复计数/超窗；省 hint 与 BLOCKED 二选一非确定；最近失败选择未定义。
  4. **P1-72-4**：旧 summary 的 `[fact:old]` 在 supersede 与多跳 fork（T1→T2→T3 仍保留旧 summary）下没有 old→current active id 的映射；prompt 只有 active facts+单跳 copied_from，模型无法按要求改写；保留旧 id 必被 `unresolved_fact_ref` 拒。
  5. **P1-72-5**：`SUMMARY_CONTRACT_MIN_OUTPUT_TOKENS=512` 是常量，不是从 pinned 数量/ID 长度计算的最小输出；32 个 pinned、128 字符合法 ID 时约束节最小输出已远超 512，plan 仍放行，模型必截断或违反 missing_pinned_ref。
  6. **P1-72-6**：`allowedFactIds`（M_new 实际渲染）与 prompt/renderedFacts/plan.memoryFactIds 未冻结一致；校验在安装容量驱逐前，install step9 可在 pending 到达后驱逐已引用 fact，装入 S_new 的悬挂 fact 引用；若反向预读驱逐则拒绝 prompt 中合法 fact。pending 在 prepared/armed 期间明确允许接受。
- **门禁 P1：1 条（P1-72-7）**：§11 未过（§11.1–15 既有门禁；§11.16 SummaryContract 产品确认——含 512/32 pins、hint 策略、旧 fact 改写/丢弃、raw 审计保留；§11.17 语义真实性仍需 Oracle）。§11.6/§11.16 尚未更新到 71/72 状态。
- **是否仍阻塞开工：是。** v7.13 实质关闭了 71 的多条（空摘要直通、pinned raw_tail、路径语法、256KiB 硬校验、fork 三列、错误码、raw refs 正常路径），但上述 6 条技术 P1 会造成**近空摘要被接受、同一配置不同 cut/上限、带 hint 的请求超预算、旧 fact 合法内容无法续写、32 pinned 必失败、安装后 fact 引用悬挂**；必须先修并同步 §3.2/§3.3/§3.4/§3.6/§4.8/§9/§11 与 design33 §9g，§11 门禁与用户裁决更未过。**本文件不是通过证书，不建议现在开工。**

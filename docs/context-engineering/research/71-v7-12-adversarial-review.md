# 71 — Lean v7.12（design/32 @`0159376`）独立红队复审：SummaryContract `guncat_handoff_v1` 反例与残余

时间：2026-12-31 UTC（Round 32）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `0159376`，正文 v7.12，609 行；含 v7.11 P2 清理 `93ef153`）；`design/33-validation-system-design.md`（241 行）；`research/69-codex-summary-contract-and-tests-evidence.md`（95 行）；`research/70-execution-ledger-proposal.md`（54 行）；`research/68-v7-10-adversarial-review.md` 已归档；`README.md` 更新。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.11 的 P2 清理（`CompleteAttempt`/`FailAttempt` 终态幂等先于 observations、`RecordCompactionResult` 首步唯一顺序、`ObserveUsage` 的 `ignored_partial` 落库/UNIQUE、`sealToolBatch` 唯一入口、`sha256` 必需、`usage_observations` 表）基本落实；v7.12 新增 §3.6 是**真实的新契约而非口号**——固定八节、BEGIN/END、`[item]/[fact]` 存在性、findings/artifacts 证据语法、失败不安装、重试计入、checkpoint 三列、stateDigest v5、§11.16/17 的诚实声明都有；research/69 的“Codex 无结构校验”取证准确，v7.12 明确标注 Guncat 增强、不冒称 Codex 同款；research/70 与 v7.12 无契约冲突。**但 §3.6 引入 10 条技术性 P1**（校验器空壳可通过、旧 summary 引用、pinned raw_tail、输出预算上下界、重试提示、raw payload GC、错误码契约、fork 派生字段、路径语法），**另有 §11 门禁 P1**。**P0=0；技术性 P1=10；门禁 P1=1；仍阻塞开工。** 本文件不是通过证书。

---

## 0. v7.11 P2 与 68 状态的核验

| 项 | v7.12 现状 | 判定 |
|---|---|---|
| CompleteAttempt/FailAttempt 幂等先于 observations | 144 行“幂等最先…replayed（不应用新 observations/usage）”；151 行 Fail 签名含 `responseHash?`，152 行幂等签名；144 行仍保留 146 行“非 armed…若 response 带 usage”的旧措辞（被 144 行全局规则覆盖） | **主体关闭**；重复措辞 P2 |
| RecordCompactionResult 首步/终态/迟到 | 157–159 行唯一顺序；同 hash replayed 不应用新 observations；不同 hash 冲突审计+入账；prepared/delivery_unknown 仅审计+usage；armed 才进 step2 | **主体关闭**；prepared 迟到不写 response_hash、失败重放完整 reasons 未定义（P2） |
| ObserveUsage `ignored_partial`/UNIQUE | 43 行表已加 `ignored_partial INTEGER DEFAULT 0`、`UNIQUE(attempt_id, raw_usage_hash)`；155 行 partial-after-final 只追加审计不覆盖 final、readonly 策略 | **关闭**；`observation_count` 仅 final++ 的旧句仍在（P2） |
| sealToolBatch 唯一入口 | 478–479 行四处调用、completed 消费 staging、aborted/unknown 不消费、payload_refs 迁移/保留、幂等 no-op；476 行旧 RecordToolResult 封口段是子集描述 | **关闭**；476/479 有重复描述（P2） |
| sha256 必需 | 474 行/表 46 `sha256 TEXT NOT NULL`，缺失 `INVALID_ATTACHMENT` | **关闭** |
| `usage_observations` 表 | 43 行表定义与 155/437 一致；observation_count 规则 | **关闭**；旧句待清（P2） |
| §11.6/§11.8 | 597 行仍写“v7.12 摘要契约尚未红队复核”；599 行仍“v7.10 修订” | 本轮后更新（P2） |

---

## 1. 技术性 P1（10 条）

### P1-71-1 `summary_raw_payload_id`/失败 raw 响应未进 `payload_refs`/Cleanup 闭包，raw 审计可被 GC 删除

- **事实**：checkpoints 新列 `summary_raw_payload_id`（31 行）；§3.6.1 273 行“raw response 完整…存 payload `summary_raw_payload_id`”；§3.6.3 292 行失败也“持久化…raw response payload”。但全文 `payload_refs` 的写入只有：items（attachment/S_new 等）、`host_context_snapshots`、`tool_attachment_staging`（383/474/479/545 行）；**没有 `owner_table='checkpoints'` 或 `'outbound_attempts'` 的写入**。§8 545 行 Cleanup 的闭包判据是“`file_state='referenced'` 且不再被任何 item/payload_refs 引用”；checkpoint 列与 attempt 列**都不在判据中**。失败时无 checkpoint，raw 响应只能落 `attempt.response_payload_id`（34 行）或事件 `rawRef` 字符串，同样不在 payload_refs。
- **反例 1（安装后）**：压缩成功，checkpoint C 写 `summary_raw_payload_id=R`，S_new 用另一 payload S；`payload_refs` 只有 S（items）等，没有 R。执行 `CleanupOldCheckpoints`（任一旧 checkpoint 清理）：R 是 `referenced` 且无 item/payload_refs 引用。若 Cleanup 对全库候选扫描，**即使 C 是当前保留 checkpoint，R 也会被选为 pending_delete**；若仅从被删 item 的 payload 派生候选，则 C 变旧后被删时 R 同样变成无引用并被后续清理。`ResumeGc` 后 R 为 deleted/正文 tombstone，`ReadAuditCompaction`/checkpoint 的 rawRef 变 `MISSING_PAYLOAD`。因 `file_state` 不纳入 stateDigest（522 行），不会触发 INVALIDATED，也无从恢复。
- **反例 2（校验失败）**：`summary_contract_invalid` 无 checkpoint；raw 响应存 `attempt.response_payload_id`，`events(compaction_summary_invalid).rawRef` 只是事件字段；Cleanup 后无法审计原始输出；design33 9f 只测“可从 payload store 读取”，未测 Cleanup/ResumeGc 后仍可读。
- **修**：安装同事务写 `payload_refs(R, owner_table='checkpoints', owner_key=checkpoint_id, kind='summary_raw')`；失败同事务写 `payload_refs(response_payload_id, owner_table='outbound_attempts', owner_key=attempt_id, kind='response_raw')`（或明确 attempt 列纳入 Cleanup 闭包）；checkpoint/attempt 清理时删除对应映射；把该闭包写入 §8/§7、INV-G1 与 stateDigest 测试；事件 rawRef 指向同样受保护的 payload。

### P1-71-2 显式空规则可让“全空摘要”通过校验并安装，goal/decisions 可全部丢失

- **事实**：272 行要求每节内容非空；§3.6.1 各节模板中 **goal 没有 `- none observed` 选项**（247–248 行），constraints/decisions/findings/artifacts/failures/references 有；next_steps 只有 `- task complete`。但 §3.6.2 第 4 条（282 行）写“仅允许 `- none observed`（或 next_steps 的 `- task complete` 及理由）作为 section 唯一内容”，**未按 section 限定**；第 3 条只要求“至少 1 行非空内容”。第 286 行对 active pinned 只要求 prompt、校验器明确不做语义强制。
- **反例**：模型输出
  `goal: - none observed`、`constraints: - none observed`、`decisions: - none observed`、`findings: - none observed`、`artifacts: - none observed`、`failures_and_open_issues: - none observed`、`next_steps: - task complete`、`references: - none observed`。
  每节恰有一行非空内容，顺序/标记齐全，findings/artifacts 是 none 故豁免证据 marker，无引用→无 unresolved_ref；按 282 行 validator 返回 ok 并**安装**。goal/decisions/findings/曾做决策全部没有进入 S_new，旧历史又被压缩；Oracle 尚未跑，结构门本身放行。即使 active pinned_constraint 存在，`constraints: none observed` 也通过。
- **修**：建立**每节允许值表**：goal 不允许 none（缺失即 invalid）；constraints 有 active pinned 时不允许 none；decisions/findings/artifacts/failures/references 允许；next_steps 仅任务确已完成时允许 `- task complete` 且必须带理由/完成依据（校验器至少 prompt+`task complete` 仅用于显式完成态，或纳入 Oracle）。在 3.6.1 与 3.6.2 统一同一表；design33 增加全 none/空 goal/pinned 存在仍 none 的负向用例。

### P1-71-3 旧 summary 的 `[item]`/`[fact]` 引用会稳定触发 `unresolved_ref`：被压缩项、已退休事实、fork 改号事实

- **事实**：179/192 行 `renderSummaryPrompt` 把旧 summary（previous summary 文本+其 item id）作为 prefix 输入展示；185–191 行新向量只含 `[M_new]+R_user+[S_new]+raw_tail`（旧 summary/旧 memory_context 不入新向量；旧 S 只在本次摘要 prefix 输入中出现）。§3.6.2 284 行：`[item]` 必须在 `coveredPrefixItems`（“本次 plan 的 prefix items 或旧 summary item id”），`[fact]` 必须在本次 `renderedFacts`（active facts）。§2.5 95 行 fork 复制 facts 生成**新 fact_id**（`copied_from_fact_id` 原 id），旧 summary 文本不重写。
- **反例 A（compressed-away item）**：第一次压缩把 `U1/A1` 压成 S1，S1 的 findings 写 `[item:it_U1]`。第二次压缩的 prefix 必须包含 S1（cutIndex ≥ 最后 install_artifact+1，190 行旧 S 在 prefix），但 U1 已不在当前 visibleHistory；`renderSummaryPrompt` 把 S1 原文（含 `[item:it_U1]`）给模型。模型保留旧引用（合理续写）→ `it_U1 ∉ coveredPrefixItems`（该集合只有当前 prefix 的 M_old/S1/R_user/suffix 等，没有 U1）→ `summary_contract_invalid:unresolved_ref`；重试仍会诱导保留引用，可能连续失败。
- **反例 B（退休 fact）**：第一次 summary 引用 active `[fact:f1]`；随后 `save_note` supersede 或 `retire`（fact_events），第二次压缩时 f1 不在 active renderedFacts，但旧 summary 文本仍含 `[fact:f1]`；模型沿用→拒绝。
- **反例 C（fork 改号，最稳定）**：T1 压缩生成 S1 `[fact:f1]`；Fork 继承路径把 S1 留在向量（84 行），并把 facts 复制为 T2 新 fact_id `f1'`（95 行）。T2 第一次压缩 prefix 含 S1，renderedFacts 只有 f1'；模型照旧 summary 写 `[fact:f1]`→ `f1 ∉ renderedFacts`→拒绝。校验器允许“旧 summary item id”（S1），**没有**允许旧 summary 内引用的 item/fact id。
- **修**：明确旧 summary 引用的语义与渲染：要么渲染旧 summary 时把其 item/fact 引用标成 `[history-item:…]` 之类审计标记并明确“新 summary 不得引用/需重新验证”；要么校验器对“旧 summary 文本中出现过的 item/fact id”建立独立的历史 allowlist（只作审计溯源、不计当前可用证据），同时提示模型重新给出有效路径或当前 id；fork 复制 facts 时同步重映射旧 summary 内的 `[fact:old]`（或明确允许 `copied_from_fact_id` 历史 id）；补“连续两次压缩保留旧引用”“fork 后压缩”“退休事实”用例。

### P1-71-4 pinned 源在 raw_tail 时，prompt 要求 `[item:<sourceItemId>]`，校验器必拒

- **事实**：251 行 constraints 模板明确“引用 pinned 用 `[fact:<factId>]` 或 `[item:<sourceItemId>]`”；284 行校验器只接受 `coveredPrefixItems`/旧 summary item id。INV-M1 571 行承认“若 pinned 源在 raw_tail，M_new 只渲染指针行不复写原文”；192 行摘要输入不含 raw_tail。即 pinned 源 item 在 raw_tail 时，既不在 prefix，也不在 coveredPrefixItems。
- **反例**：用户把最近一条 user_message 中的约束 pin 为 pinned_constraint；该用户消息位于 cut 之后的 raw_tail（或 P_pending 保留组，但 cut 不进入 prefix）。摘要模型在 constraints 按 prompt 写 `[item:it_U_recent]`（或引用 ask_user_question 的 function_call_output item）。`it_U_recent ∉ coveredPrefixItems`（它只在 raw_tail）→ `unresolved_ref`。模型只能用 `[fact:<factId>]` 才可能过；prompt 却给了两个选项。重试提示只能告诉它 unresolved_ref，不能告诉它这个选项在该实例根本非法。
- **修**：校验器 item allowlist 增加“当前 active pinned_constraint 的 source_item_id 集合”（仅 pinned 事实的 source item，来源可审计），或 prompt 删除 `[item:source]` 选项、只要求 `[fact]`；若 source 在 raw_tail 而模型看不到原文，只允许 `[fact]` 更自洽。同步 §3.6.1/§3.6.2/§4/INV-M1 与测试（pinned 源在 prefix vs raw_tail 两例）。

### P1-71-5 `summaryMaxOutputTokens` 的最小八节输出未计算/未强制；配置过小会计划通过后必然截断失败

- **事实**：111/180 行 `summaryMaxOutputTokens = min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))`，plan 只校验 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`；274 行声称“`summaryMaxOutputTokens` 必须覆盖该格式+八个 sections 的最小输出”，但**没有最小 token 公式、profile 下界、plan 拒绝分支**；§3.2 129 行唯一 `BLOCKED_SUMMARY_WINDOW` 是“最小前缀+输出仍放不进 summaryWindow”，不是“输出配额过小”。117 行 profile 字段也无最小值约束。
- **反例**：32k 窗口、summaryWindow=32768，profile.summaryMaxOutputTokens=64（或 128），summaryPromptEstimate=8000；8000+64≤32768，存在合法前缀→plan 成功、创建/发送 attempt。输出上限 64 tokens 内不可能容纳 8 个 `[SECTION …]` 头 + 8 个非空内容（即使全 `- none observed` 也需 BEGIN/END+头部+8 行，约 >90 tokens；正常 findings/路径更多）。模型被 provider 以 `finishReason='length'` 截断→`invalid_finish`（或内容不完整）失败；每次重试仍同配置，烧 `compactions_in_run`/调用，最终 `BLOCKED_CONTEXT_CAPACITY`。§3.6.1 274 行说“配置过小属于 BLOCKED_SUMMARY_WINDOW/校验失败”，但 Prepare 阶段没有任何判断会返回 `BLOCKED_SUMMARY_WINDOW`；校验失败要等一次真实调用后。
- **修**：定义 `minContractOutputTokens = estimateTokens(BEGIN + 8×header + 8×最小合法内容行 + END + 最坏 marker/路径余量)`（用固定 estimator 及安全余量）；plan/Prepare 在创建 attempt 前检查 `summaryMaxOutputTokens >= minContractOutputTokens`，否则 `BLOCKED_SUMMARY_WINDOW`（或 profile 校验错误），不创建 attempt；profile 文档写最小值；测 8k 窗口、32k 窗口、`summaryMaxOutputTokens`=64/128/256、模型 max output 小于 summaryMaxOutputTokens 的情况。

### P1-71-6 `lastSummaryValidationErrors` 不在 `renderSummaryPrompt` 签名/plan/估算/request_digest 内，重试提示会破坏预算与 WYSIWYG

- **事实**：179 行签名 `renderSummaryPrompt(prefixItems, memoryFactsSnapshot, profile, promptVersion, summaryContractVersion)` 无错误提示参数；180 行 `summaryPromptEstimate = estimateTokens(promptText)`；182 行 `plan_json` 固定字段无提示长度/哈希；118 行 `request_digest` 含 profile_hash、host fingerprint、base/head、visible/covered ids、`planHash`、promptVersion、estimatorVersion，**不含实际 prompt 字节/错误提示**。但 294 行说下一次 `renderSummaryPrompt`“可附带上一次失败的原因 `lastSummaryValidationErrors` 作为纠正提示”；design33 9f 测试还写“`lastSummaryValidationErrors` 出现在重试 prompt 但 plan/items 不变”。
- **反例**：summaryWindow=10000，plan 的 `summaryPromptEstimate=9700`、`summaryMaxOutputTokens=256`（9976≤10000 通过）；第一次 attempt 因 `unresolved_ref` 失败，event 记下 reasons。第二次 Prepare：若按 294 行把 ~300 tokens 的提示附在 prompt 尾部，实际 prompt=10000 tokens，+summaryMaxOutputTokens=10256>summaryWindow；plan 估算未含提示（现行字段/签名无法含），Arm 若按实际 prompt 重算会 `ARM_BUDGET_EXCEEDED`，若按旧估算则真实请求超窗。若把提示放进 `promptSpec` 而不更新 planHash/request_digest，则第一次和第二次 attempt 的 request_digest 完全相同（base/profile/prefix/planHash 相同），但实际 wire prompt 不同；审计/重放无法区分，也不满足“新 attempt/新 request_digest”的 294 行陈述。若不给提示，则“可附带”无实现落点（函数没有入参）。
- **修**：把 `lastSummaryValidationErrors` 作为 `renderSummaryPrompt` 显式参数，并在 plan 增加 `lastValidationHintHash`/`lastValidationHintTokens`（或 `promptTextHash`）；选择 cutIndex 时把提示 token 计入 `summaryPromptEstimate`；request_digest/planHash 包含其哈希（或提升 promptVersion/摘要 prompt 版本）；限制提示格式/长度、只取 committed attempts/events 最近一次；明确“plan 的 prefix items/retained 不改，但 plan 元数据/哈希可变”；补 tight-window 重试用例。

### P1-71-7 `summary_sections_json` 只受 256KiB 软声明约束，无外部列；大窗口/大输出配置会超单行 256KiB

- **事实**：273 行“`summary_sections_json` 存解析结果…整体≤256KiB 或用 payload 外置”；但 31 行 schema 只有 `summary_sections_json TEXT`，**没有 `summary_sections_payload_id`/外置列**；547 行“单行文本 ≤256KiB；完整外置文件”；§3.6.3 297 行 stateDigest checkpoints 包含 `summary_sections_json` 全文。111 行 `summaryMaxOutputTokens` 上界是 `min(profile.summaryMaxOutputTokens ?? 8192, floor(0.15*contextWindowTokens))`，**没有字节/256KiB 上界**；plan 只按 tokens 校验 summaryWindow。
- **反例**：1M contextWindow（或 512k），`summaryProfile.summaryMaxOutputTokens=131072`；`summaryMaxOutputTokens=min(131072, floor(0.15*1,000,000)=150000)=131072`；压缩触发时 prompt 753k tokens，753k+131k=884k≤1M，plan 通过。模型输出 120k tokens（中文/代码约 3 bytes/token ≈360KB；纯紧凑英文 2 bytes/token 也 ≈240KB，加 JSON 键名/转义后超限）；`summary_sections_json` 作为 inline TEXT 写入 checkpoint 超单行 256KiB 上限（547 行）：安装 SQL 失败/“容量”错误，或截断/外置无字段可落；`S_new`（§3.4 185/197 行）也没说明超 256KiB 时如何转 external payload。`stateDigest` canonicalJson 含整个 sections，单行/计算量进一步放大。3.6.1 的“或 payload 外置”无 schema/引用/闭包实现。
- **修**：给 `summaryMaxOutputTokens` 增加字节上界（如由 256KiB 减 JSON/键名/转义余量反推 token cap）或 `summaryMaxBytes`，plan 在发送前检查；若保留“外置”，新增 `summary_sections_payload_id`（或 ref）列、payload_refs 闭包/GC、stateDigest 定义和读模型；同时定义 S_new payload 超 256KiB 时的 external 规则；测大窗口大 `summaryMaxOutputTokens`、256KiB 边界、JSON 转义后大小。

### P1-71-8 `RecordCompactionResult` 失败 error_code/§4.8 仍是旧枚举，与 §3.6.3 的 `summary_contract_invalid:<reason>` 直接冲突

- **事实**：160 行先写“校验失败 error_code='summary_contract_invalid:<reason>'”，同句失败分支却列 `error_code='incomplete_response'|'invalid_finish'|'too_long'|'tool_calls_in_summary'|'reasoning_unbound'|'payload_unavailable'`，**不含 summary_contract_invalid**；§4.8 438 行仍写 Compaction 额外要求“摘要结构合法（§3.4 前置校验）”，失败 error_code 只列 `incomplete_response|invalid_finish|too_long|tool_calls_in_summary`（既不引 §3.6，也无 summary_contract_invalid）。
- **反例/影响**：实现者按 160 行失败分支的“|”枚举写 `failed_validation.error_code`，校验器失败只能落成上述之一或临时新增未列值；与 292/§3.6.3 要求的 `summary_contract_invalid:<first reason>` 不一致，`ReadAuditCompaction`/design33 9f 断言/重试提示读取失败。测试若同时按 292 与 160 写会互相矛盾；这是唯一安装命令的核心错误契约，不是措辞。
- **修**：160/438 行的枚举加入 `summary_contract_invalid:<reason>`，438 行改为 §3.6 校验并引用 292；统一一份 error_code 表（incomplete/invalid_finish/too_long/tool_calls/reasoning_unbound/payload_unavailable/summary_contract_invalid/STALE/容量）；明确校验失败必为 `failed_validation`（非 rejected）、`error_class` 取值、返回 `INVALID{errorCode,reasons}`、event 类型；补测试。

### P1-71-9 fork 派生 checkpoint 的新三列未定义；stateDigest v5 对同一 fork 可有两种合法结果

- **事实**：31 行 checkpoints 新列无默认值/NULL 语义说明；518 行 stateDigest v5 **包含** `summary_format, summary_sections_json, summary_raw_payload_id`。§2.4 继承路径 84–85 行只写 `summary_item_id = parent.summary_item_id`（旧 summary 留在向量），并枚举派生 cp 的 base_generation/parent/covered/…/attempt_id，**未写新三列**；raw 路径 89–90 行 `summary_item_id = NULL`，同样未写三列；§3.4 安装步骤 198 行也不含三列，199 行 `checkpoint_installed` event 字段列表也不含 summary 信息。§3.6.3 297 行只说“§1 已列”。
- **反例**：T1 有已安装 summary S1 与 checkpoint C1（summary_format='guncat_handoff_v1'、sections、raw_payload_id=R1）。Fork T1→T2 走继承路径：派生 cp C2 的 `summary_item_id=S1`、向量含 S1；实现 A 把 C2 三列设为 NULL（列 nullable、无规则要求复制）；实现 B 从 C1 复制三列（并让 C2 指向 R1）。两者 `stateDigest` 的 C2 行不同，同一 fork 事务的 postDigest/golden 不一致；实现 A 使 T2 的 checkpoint 在 §9 读模型中无 summary_format/contract/sections/raw 审计（尽管向量有 S1），实现 B 若复制 R1 又缺 `payload_refs(owner='checkpoints')` 保护（P1-71-1）。raw 展开路径则明确 C2 无 summary，但三列也应显式为 NULL/空，否则任意。另 `summary_sections_json` 在继承路径是否复制会影响 stateDigest 大小与 audit。§11.16/§11.17 均未裁决 fork 复制语义。
- **修**：在 §2.4 两种派生 cp 行明确：继承路径复制/不复制三列及 `payload_refs` 处理；raw 路径 `summary_item_id=NULL` 且三列显式 NULL（或 `summary_format=NULL` + audit 说明）；stateDigest v5 测试向量加 fork 继承/raw 两例；§3.4 安装步骤 198/199 与 §9 读模型补三列/事件；§4.7 `ReadCheckpointsPage`/`ReadAuditCompaction` 的派生 cp 展示规则写明。

### P1-71-10 校验器对 artifacts/references 的“工作区相对路径/行格式”没有可执行语法；evidence 规则自相矛盾/不可判定

- **事实**：260 行 artifacts 要求“每行给出 workspace 相对路径或 `[item:<id>]` 或 `- none observed`”（3.6.2 285 行又多出 `[unverified]`，3.6.1 未列）；285 行只写“每行必须含 workspace 相对路径（不含绝对路径/`..`；长度≤512）或 `[item]` 或 `[unverified]`”，**未定义路径 token 的语法/边界**（是否必须有 `/`、后缀、是否允许空格/反斜杠/盘符/URL、每行可含几个路径、长度按 token 还是行、`Makefile`/`README` 这类无斜杠合法文件名）。287 行 references 只写“同样只允许上述 markers/路径格式”，没有行语法（可否带说明文字、多个 marker、裸路径）。findings 的 `[file:<path>]` 无相对性/`..`/≤512 约束；`[file:/etc/passwd]` 满足 findings marker。
- **反例**：`artifacts` 行 `- fixed the parser`：若“任何非空白 token 可当相对路径”，`parser` 合法→通过；若要求 `/` 或扩展名，则该行非法；两条都是对 285 行的合理实现。`- Makefile` 若要求 `/` 则合法文件名被拒；`- C:\tmp\x.txt`/`- file:///...`/`- ../x`/`- src/a b.ts` 的判定不清。`references` 行 `- [item:it_1] user asked for X` 是否“只允许 markers/路径格式”而应拒绝？`- src/a.ts (modified)` 可否？`artifacts` 的 `[unverified]` 在 260 行被漏列，模型按 260 行写会被 285 行额外接受或反之。findings `[file:/etc/passwd]` 与 artifacts 的 `[file:../x]` 处理不同。
- **修**：给出明确 EBNF/正则与示例：一行可包含一个或多个显式 `[file:<relpath>]`/裸 `path=<relpath>`（推荐统一显式 marker）；定义合法 relpath（无盘符/前导 `/`/`..` 段、分隔符、长度、空格转义）；对 findings/artifacts/references 的全部路径统一应用；明确是否允许额外说明文字；对齐 3.6.1/3.6.2 的 `[unverified]` 清单；补路径边界与模型合法输出用例（Makefile、空格、反斜杠、多个路径）。

---

## 2. 主要残余 P2（不单独改变 P1 结论，但应在冻结/验证前清）

1. **§9 审计读模型未更新**：§3.6.3 297 行声称 §9 记录 summary_format/contractVersion/raw ref/sections/validation errors/attempt raw response hash，但 §9（553–560 行）的 `checkpoint_installed` 字段清单仍是旧表（556 行），没有 summary 字段/验证事件/raw hash；`ReadAuditCompaction`（430 行）无响应 schema；`compaction_summary_validated/invalid` 的字段只在 297 行一句话。审计只能读 checkpoint 列（派生 cp 见 P1-71-9），validation errors 与失败 raw hash 无法从 §9 契约重建。修：§9 字段清单、ReadAudit 返回 schema、`checkpoint_installed` 事件扩展（或明确读 checkpoint 行）。
2. **S_new 公式两版**：§3.4 185 行 `FIXED_SUMMARY_PREFIX + summaryText`（且 185 行定义 `FIXED_SUMMARY_PREFIX='[Guncat compaction summary v6]\n'` 已带换行）；§3.6.1 273 行 `FIXED_SUMMARY_PREFIX + "\n" + summaryText` → 安装正文相差一个空行。两条公式导致 `S_new` payload hash/stateDigest golden 不一致；与 `summaryText` trim/首尾空白/CRLF 规则一起统一。另 §3.6.1 模板（251/254/257/260/263/266/269 行）在代码块内容行尾有字面 `>`；若原文照抄进 prompt，模型可能输出尾随 `>`；清理。
3. **规范化/sections JSON 非确定性**：273/288 行只写“trim/保留原文/固定换行”，未定义 section 文本提取是否去除与下一个 header 之间的尾随空行、是否规范 CRLF→LF、是否保留列表缩进；`summary_sections_json` 纳入 stateDigest（518 行），不同实现的 `{goal:...}` 尾随换行/换行符不同→digest 不稳定。修：给出规范形式（LF、无首尾空行、节内容间固定分隔），并加 golden。
4. **`summary_contract_invalid:<reason>` 的 reason 词表/结构未定义**：只命名 `unresolved_ref`（284 行）与示例 `summary_contract_invalid:unresolved_ref`；缺/多 marker、顺序、缺节、空节、fenced code、findings 无证据、artifacts 非法路径、pinned 引用等用什么 reason 不明；`reasons` 数组元素是枚举还是字符串；`errorCode` 与 `<first reason>` 的关系；失败 replayed 时如何重建完整 `reasons`（attempt 只存 error_code 首因，event 才有人类原因，但重放读哪行未定）。修：枚举 reason + 优先级（多个错误时 first reason 的确定顺序），event/attempt/audit schema。
5. **重试/计数文案含未定义决议**：294 行“`BLOCKED_SUMMARY_CONTRACT`? 定义：…”仍带问号；§3.2 128 行明确 **idle manual 不计数**（compactions_in_run 只在 active_run 时递增），故 294 行“校验失败尝试计入 compactions_in_run”对 idle manual 不成立；`RequestCompaction(retry)` 重置计数（542 行 readonly 还拒绝 manual/retry），重试边界仅由 orchestrator 语义“不自动无限重试”约束，无硬次数/预算公式；无 active_run 时失败后按哪条规则阻止无限循环未定义。修：定义 per-thread/manual retry 上限或明确用户每次显式重试可无限（并写审计）；删问号。
6. **RecordCompactionResult 分支顺序/失败落点**：160 行 contract/plan 顺序是 complete→finish→toolCalls→长度→SummaryContract→plan/prefix/tail STALE；即 plan 已 STALE 且 summary 也有语法错时返回 `summary_contract_invalid` 而非 `STALE`（两者非互斥；若先判 STALE 可省校验但会掩盖模型结构错误）；prepared 迟到响应只写 late 事件，不写 `response_hash`（158/160 行），而 §4.8 438 行“任何 response-received 失败分支必须持久化 response_hash”是否覆盖 prepared 迟到不明；失败 raw payload 的归属/存储列未写（P1-71-1）；`error_code='new_input_capacity' 可选`与容量分支返回码的组合不完整。修：明确 mutually exclusive 判定表与优先级，失败也写 response_hash/response_payload_id。
7. **pinned/语义红线只靠 prompt + M 顺序**：286 行自承校验器不强制 active pinned 的引用/不覆盖；`constraints: none observed` 在有 pinned 时也能过（P1-71-2）；summary 可直接写“已删除 X”与 pinned 相反而仍过；M_new 在向量首位是 prose 优先级，不是校验。`[item]` 指向被压缩掉的 prefix item（296 行自承主模型打不开）仍可作 findings 的唯一证据，validator 只查语法；渲染 prompt 要求“同时给精确原文引用或路径”，但校验器未要求同时给可读路径；Oracle 可用性门（design33/§11.17）必须覆盖，且系统不得宣传“可靠精确引用”已结构保证。
8. **facts 在安装期被驱逐后，summary 的 `[fact]` 可失配**：校验用本次 `renderedFacts`（active at summary），但 §3.4 194 行安装预检容量时“驱逐非 pinned memory facts（按优先级/最旧，incomplete）”；模型引用的 active fact 可能在安装时被 retire/驱逐，S_new 指向 M_new 中不存在的 fact（行仍在但非 active/不可见）。与 296 行“压缩掉 item 仅审计”类似，需明确 summary 对 facts 的引用只对校验时点有效/安装后再检查或 Oracle 覆盖。
9. **research/70 提案评论**：见 §3；另有 `summary_format` 列 nullable/无 CHECK、新库无旧数据（design33 只测旧 checkpoint 不出现）、`summary_sections_json` “每个≤输出 token 上限”无意义、`file-refs-unverified` 审计标记无落点等小项。
10. **design33 9f 测试缺口/冲突**：未列全空 none、goal 空、旧 summary item/fact、fork 改号 fact、pinned 源 raw_tail、lastSummaryValidationErrors 紧窗口预算/planHash、raw payload Cleanup/ResumeGc、fork 派生三列、大输出 >256KiB、错误码枚举、§9 读模型、路径语法；`summary_raw_payload 可从 payload store 读取` 未含 Cleanup 后；`lastSummaryValidationErrors 出现在重试 prompt 但 plan/items 不变` 与 P1-71-6 的“plan 元数据/digest 必须变化”需区分（items 不变；plan hash 可变）。
11. **旧 P2 残留**：§11.6（597 行）仍“待红队复核 71”、§11.8 仍“v7.10 修订”；§9 559 行“所有分页键集游标绑定 state_version”与 §4.7 424 行 thread_version 矛盾；§4.7 427 行 raw 字段仍有问号/重复句；§3.4 194 行容量段重复两遍；§3.4 step9/§8 的“单行文本 ≤256KiB”未覆盖 sections 见 P1-71-7。

---

## 3. research/69 与 research/70 的独立评论

### 3.1 research/69（Codex 取证）

- 已读全文：Codex `prompts/src/compact.rs` 使用 `SUMMARIZATION_PROMPT` 四要点自由文本 + `SUMMARY_PREFIX`，`core/src/compact.rs:426` 以 `format!("{SUMMARY_PREFIX}\n{summary_suffix}")` 包装，支持 `compaction_prompt` 覆盖（`manual_compact_uses_custom_prompt`）；**没有 Guncat 八节结构或 host-side 结构校验器**。该取证支持“v7.11 的摘要结构合法无定义”是真的，v7.12 不再声称 Codex 同款，这点诚实。
- Codex 的 `build_token_limited_compacted_history_truncates_overlong_user_messages` 与 v7“不截断用户原文、单条超硬窗拒绝”是差异，research/69 §2/§4 已列；§11.16/§11 需用户确认，不能默认照搬。Codex `local_compaction_orders_active_context_before_pending_mail` 与 v7 T_tail/P_pending 原序不同，research/69 已指出；测试应按 v7 规则。
- v7.12 §3.6 的“反 Codex 自由文本”增强了结构，但 240+ 不写 note 的语义 Oracle 仍无法由结构校验替代（§11.17 已说对）；research/69 也承认摘要语义靠 prompt+模型，不能当保证。

### 3.2 research/70（execution_digest 提案，非契约）

- 与 v7.12 **无冲突**：它是 host-owned、由 committed `tool_calls/result_meta_json/items` 派生的 M_new 固定节提议；不改变 SummaryContract 的模型输出/校验器，也不依赖 save_note，作为 `§11.2` 的工作记忆兜底有针对性。
- 建议采纳路径应是 proposal §2.1/2.4 的“**现场派生、不建表**”：在安装事务/预检内从 committed 工具表查询，确定性排序/截断、`incomplete` 标记，写入 M_new payload；无新表/GC/stateDigest 表字段，最不易与工具表漂移。若落表，则要另加 payload_refs/GC/stateDigest/清理，成本更高。
- 尚不能替代 SummaryContract 或 Oracle：它只能自动保失败/aborted 调用与（有 adapter `targetPaths/verificationOutcome` 时）产物/验证；**决策理由、发现、下一步仍不能自动保证**（proposal §2.4 诚实）；`targetPaths/verificationOutcome` 现有 Guncat 工具没有，v1 只能是 null/`incomplete`；args_summary 含敏感参数需产品/隐私确认。
- 若用户采纳，需在 v7.13 单独设计：`execution_digest` 的预算（占用 M_new 的 memoryBudget 还是独立小预算；是否进 profile_hash）、与 pinned 优先级、固定渲染 grammar、checkpoint audit 字段（新增列会动 stateDigest 版本）、fork/恢复/Fact 驱逐、design33 240+ no-note Oracle 与失败/产物测试；**当前未进契约，不能作为开工依据**。
- 结论：research/70 是可以后续评估的补充，不是 v7.12 的 P1 修复；v7.12 仍必须自己 Closed P1-71-1..10；不要以它替代 §11.17 Oracle。

---

## 4. §11 门禁与必须用户裁决项（含新增 §11.16/17）

- **门禁 P1（P1-71-11，§11 未关闭）**：
  - §11.1 硬约束策略（显式 pin vs 自动识别；`unknown_resolved_success` 不可 pin）；§11.2 240+ 不写 working_note 的语义 Oracle；§11.3 verified_fact/artifact_hint/AskUser 结构化回执缺失；§11.4 真实 token/成本校准；§11.5 RDB 真机探针（WAL-reset/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95，当前设备）；§11.7 256MiB soft/hard/只读/保留 8；§11.9 stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需许可建代码）；§11.8 范围（server opaque 不纳入、rollout/legacy 不导入、Fork-only）。
  - **§11.10–15**：多模态默认/旧图 marker/`view_image`/三协议 part/摘要 manifest；Host channels/24k/刷新/边界；摘要输入窗口 B4 策略（严格 BLOCKED vs condense_tool_outputs）；UI 分页/旧 JSON 迁移；Fork/revert 语义；`AcceptInput(system_context)` 废弃迁移；`hostLatestBlock` 前置缓存代价/三协议 wire golden。
  - **新增 §11.16**：SummaryContract 产品确认（八节、显式 none 规则、引用 marker、失败重试/计次、是否接受比 Codex 更严格；是否要 §11.2 host execution 证据兜底 research/70）。
  - **新增 §11.17**：摘要语义真实性不能由语法证明；`[item]/[fact]` 存在性只防悬空；Oracle（design33 §6.2/6.3，尤其 240+ 不写 note）仍是开工前真门控。
  - **§11.6**：本轮后应更新为“v7.12 经红队 71 复核：P0=0；技术性 P1=10（SummaryContract 契约/引用/预算/GC/错误码/fork/路径语法）；§11 门禁未过；未执行验证/未开工”。

- **必须用户裁决**：
  - **SummaryContract 产品语义**：goal 是否绝不允许 none（P1-71-2 建议）；各节显式 none 白名单；pinned 存在时是否强制引用（是否接受仅 prompt/M 优先）；next_steps 的 `task complete` 判定；`[unverified]` 是否允许于 artifacts/references；cite 压缩掉项是否只作审计（还是要求可读路径）；失败重试是否自动/手动/次数；是否接受 `summary_contract_invalid` 造成的额外调用成本；research/70 execution_digest 是否采纳。
  - **预算/大小**：summaryMaxOutputTokens 默认/下界/上限；超出 256KiB 时是拒绝（`BLOCKED_SUMMARY_WINDOW`）还是外部化 sections；summary 窗口/输出上限与主模型 1M 窗口的取舍。
  - **旧 summary/fork 引用**：旧 summary 历史引用是允许审计-only、重映射、还是要求模型重写；fork 是否复制 summary_format/sections/raw；fork 是否重渲染当前工作区与 facts 映射。
  - **多模态/Host/推理/读/usage/spill**：同 68 号已列（`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens`/旧图 marker/`view_image` 三协议/摘要 manifest；host channels 24k/刷新/前置缓存代价；Anthropic requiresOpaqueOnToolReplay/BLOCKED；ReadPayload 加密 external/分页；usage styling/RecordCompaction prepared/delivery response_hash；`.spill` 与 full 双计；硬约束/成本/存储/stateDigest 验证许可/§11.8 范围）。
  - **Codex 差异**：research/69 的超长 user 截断、active context/pending 顺序、hooks 差异；v7 不截断的选择是否接受。

---

## 5. 结论

- **P0：0**。
- **技术性 P1：10 条（P1-71-1..10）**：raw summary payload GC；全空摘要通过校验；旧 summary 引用/退休/fork 改号 fact；pinned raw_tail 引用矛盾；min output 未强制；重试 hint 预算/哈希；sections 256KiB/外置缺口；RecordCompaction error_code 旧枚举；fork 派生新三列/stateDigest；路径/行 grammar 不可判定。
- **门禁 P1：1 条（P1-71-11）**：§11（含 §11.16/17）未过。
- **是否仍阻塞开工：是。** v7.11 的 P2 清理与 v7.12 的 §3.6 方向本身有价值（Codex 取证诚实、八节/引用/失败不安装/审计骨架/§11.16/17 声明都对），但新摘要契约目前**既可能拒绝合法的旧引用，也可能放行全空摘要**，并存在 raw 审计 GC、预算上下界、错误码和 fork 字段的规格缺口；这些必须在规格冻结前修，§11 门禁与用户裁决更未关闭。**本文件不是通过证书，不建议现在开工。**

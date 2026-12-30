# 设计 25 — 统一预算账、计费/价值账、估算校准与成本验证

时间：2026-12-31 UTC（Round 2）
状态：实现前规格候选（成本与验证部分）。依据 `design/22` §12-§13、`design/23/24`、`research/29`、`research/30`、`design/20-cost-validation-design.md`（历史设计，取其原则）。
不授权写 ArkTS 内核；本文件与 design/26（验证矩阵）共同定义“成本可控”可证明的条件。

---

## 0. 原则

1. **统一口径**：上下文装配、工具输出裁剪、确定性裁剪、压缩摘要、持久化大小与模型调用共享一个 token 估算/报告体系；不按固定字符硬切。
2. **真实 usage 优先**：provider 返回的 prompt/completion/cached tokens 是计费与校准锚；本地估算只用于发送前预算与缺 usage 时的保守兜底。估算与报告字段永不混写。
3. **不虚构节省**：压缩“节省”只能是同一估算器下的前后估算差 + 明确标示；真实成本用 attempt usage/cost 记录；净收益必须扣除摘要调用成本/重建成本/信息损失。
4. **可审计**：每次模型调用（turn/compaction/重试/失败/unknown）都入账；失败也记录已知 usage/估算；无法得知的标 unknown，不填 0 伪装。
5. **可演进**：estimatorVersion/priceVersion/policyVersion/promptVersion 全部随记录持久化；新版本可并存比较，不改写旧事实。

---

## 1. 上下文账（Context Ledger）

每次 turn/compaction attempt 的 `attempts.request_meta_json` 记录：

```json
{
  "estimatorVersion": "est_v1",
  "modelProfile": {"provider":"...", "model":"...", "protocol":"...", "contextWindowTokens":1000000, "maxOutputTokens":32000, "safetyTokens":8000, "autoCompactRatio":0.85},
  "estimatedPromptTokens": 48231,
  "breakdown": {
    "system": 1500, "toolSchemas": 900, "handoff": 3000,
    "retained": 1800, "suffix": 39000, "pendingInputs": 600, "messageOverhead": 1431
  },
  "prefixFingerprint": "<sha256 of projection prefix>",
  "semanticHash": "<from SendArmed>",
  "wireHash": "<from SendArmed>",
  "requestShape": "turn|compaction",
  "providerShape": {"protocol":"responses", "toolsCount":12, "hasImages":false, "extraBodyKeys":[]},
  "thresholdTokens": 816000,
  "calibrationBucket": {"key":"...", "ratio":1.03, "samples":42, "version":"cal_v1"}
}
```

- 分段估算来自 `design/24` 的 `estimateProjection` + 系统提示/工具 schema 估算（orchestrator 传入 `systemPromptTokens/toolSchemaTokens`；其估算同样用 `est_v1` 或外部给定并记录）。
- `pendingInputs` 计入本次请求预算；不存在“未计入就发送”。
- 发送前预算门：`estimatedPromptTokens + maxOutputTokens + safetyTokens <= contextWindowTokens`（硬门，不满足则不发送/先压缩/阻塞）；以及自动压缩阈值 `estimatedPromptTokens >= thresholdTokens` 触发压缩（见 design/24）。
- `estimatedPromptTokens` 不含 `maxOutputTokens`；`estimatedCompletionTokens` 预算上限为 `maxOutputTokens`，实际由 provider usage 记录。
- Provider 报告 usage 写入 attempts：`usage_prompt, usage_completion, usage_cached, usage_reasoning`（列名见 design/23）；缓存写入 tokens 若 provider 有则放 request_meta_json.usageExtra 或后续 schema 扩展（v1 不强制）。
- 上下文中每类内容占多少：breakdown + manifest metrics（前后）回答；压缩节省 = `before.projectedPromptTokens - after.projectedPromptTokens` 仅在相同 estimator/model profile 下比较，记 `savedEstimatedTokens`，不写“真实省了 X 元”。

---

## 2. Token 估算 v1（`est_v1`）与校准

### 2.1 `est_v1` 纯函数

```
estimateTokens(text):
  tokens = 4  // per-message overhead (only for message-level use; section helpers add their own overhead)
  for each Unicode code point cp in text:
    if isCJKOrFullwidth(cp): tokens += 1
    else if isASCIIAlnumOrSpace(cp): tokens += 0.25
    else: tokens += 0.5
  return ceil(tokens)
```

- `isCJKOrFullwidth`: Unicode blocks CJK Unified Ideographs (4E00–9FFF, 3400–4DBF, extensions), Hiragana/Katakana (3040–30FF), Hangul syllables (AC00–D7AF), fullwidth forms (FF00–FFEF), CJK punctuation (3000–303F). 具体区间表版本化在 `est_v1.ts` 中并测试。
- 序列化/结构 overhead：渲染消息每条 +4；JSON 结构（packet 标签、字段）按实际渲染文本估算；不使用启发式“角色 token”。
- 估算单位：整数 tokens；所有预算比较用向上取整的保守值；`chars` 仅作辅助统计，不用于决策。
- 文本外部 payload：Prepare 同步路径用 `estimateExternalPayloadTokens(meta)=ceil(sizeBytes/2)+8`（保守），实际发送时若读取文本（base64/图片另计）由 orchestrator 在 Arm 前重新估算并记录 `actualBodyBytes`；**若实际估算 > contextWindow 硬门，Arm 前必须阻断并触发 force_compact/错误，不得发送**。设计：orchestrator 在构造 FinalEmission 后调用 `kernel.checkBudgetForEmission`? 为保持 reducer 同步，ArmAttempt 命令携带 `actualEstimatedPromptTokens` 与 `actualBodyBytes`，SendArmed reducer 校验 `actual + maxOutput + safety <= contextWindow` 且 `actual <= projectionEstimateUpperBound`? 至少校验硬门；若超出 → 拒绝 `ARM_BUDGET_EXCEEDED`（attempt 保持 prepared，可重新 Prepare/压缩）。**将此规则补入 design/23 的 SendArmed 前置与命令参数：`actualEstimatedPromptTokens`、`actualBodyBytes`。**
- 复杂性：对长文本 O(n) 遍历，按需分块；Node/ArkTS 同源测试向量（ASCII/CJK/emoji/组合字符/超长）。

### 2.2 校准锚点（`cal_v1`）

- 数据源：`attempts` 中 `kind='turn'` 且 `state='completed'`、`usage_prompt IS NOT NULL`、`request_meta_json.estimatedPromptTokens` 存在且 `provider/model/protocol/requestShape` 与 bucket 匹配的记录；`compaction` attempt 单独 bucket（摘要输入结构不同）。
- Bucket key：`provider|model|protocol|requestShape|contextSizeBand`，其中 contextSizeBand 按估算 prompt tokens：`<16k`, `16k-64k`, `64k-256k`, `256k-1M`, `>=1M`。
- 每个 bucket 保存（可即时从 attempts 计算，无需新表；为性能可缓存但以 attempts 推导为准）：
  `ratio_i / actualEstimate_i = usage_prompt / estimatedPromptTokens`（仅当两者 >0）。
- 启用条件：样本数 ≥ `MIN_SAMPLES=8`，且取最近 `WINDOW=64` 条（按 commit_seq 新→旧）；取**中位数** ratio（抗异常）或截尾均值（20% trim）；clamp 到 [0.5, 2.0]；`calibrationVersion='cal_v1'`。
- 使用：
  - 若 ratio > 1（低估）：`calibrated = ceil(estimated * ratio * 1.03)`（再留 3% 安全余量）。
  - 若 ratio ≤ 1（高估）：预算安全优先，仍使用 `estimated`（不向下校准，避免预算漏判）。
  - 记录 bucket key、ratio、samples、version 在 request_meta_json.calibrationBucket；无 bucket 则版本 `none`。
- 异常样本排除：取消/失败/重试（usage 可能不具可比性）不进 bucket；协议/模型/语义请求 shape 不同不进同一 bucket；缺 usage 不进；压缩与 turn 分桶。
- 默认 `safetyTokens = max(1024, floor(0.10 * contextWindowTokens))`（options 可覆盖≥0）；所有发送前硬门与 Arm 硬门使用 `safetyTokens`。Arm 硬门与 Prepare 预算使用同一 `estimatorVersion`；Arm 用 `actualEstimatedPromptTokens` 重新校验窗口（design/27 §3.3/§4.2）。
- 预算安全指标：`budgetMissRate = count(completed response where usage_prompt > estimatedPromptTokens * 1.0? or actual prompt > threshold) / count`；更准确：`overBudgetRate = 实际 usage_prompt > 发送前估算` 的比例与低估尾部 P95；目标由 design/26 门槛定义（初始：校准后 overBudgetRate < 10%，且没有“实际 prompt 超过 contextWindow 导致 provider 硬拒绝”的漏判；漏判=0 是硬要求，靠 safetyTokens 与强制 provider 超限压缩兜底）。
- `est_v1` 与校准的阈值/公式全部版本化；修改 estimator 需新版本并保留旧向量。

---

## 3. 计费账（Billing Ledger）

- 粒度：每次模型调用尝试（turn/compaction）一行 `attempts`（含失败/unknown attempt，若调用已发出）。未发出（prepared→cancelled_pre_send/failed_pre_send）不入费（usage=0/成本=0，或 null 标未计费）。
- 字段（已含于 design/23 attempts 或后续扩展）：`provider/model/protocol, kind, state, usage_prompt, usage_completion, usage_cached, usage_reasoning, cost_micros, price_version, duration_ms, created_at, finished_at, provider_request_id?`。
  - `usage_cached` 指命中缓存的输入 token（provider 口径）；若 provider 同时报告 cache write tokens 而无列，放 `request_meta_json.usageExtra`（不丢事实）。
- 缺失 usage（失败但已发出/unknown/取消）→ usage 字段 NULL + request_meta_json.usageStatus='unknown'，成本标 `cost_micros=NULL` 或 `costStatus='estimated'`；不得写 0 并声称免费。
- 失败/重试/unknown/摘要均在 attempts（compaction 用 job_id 关联）；摘要调用用量写在 compaction attempt 行；job.metrics_json 汇总 before/after/retryCount/usage/cost/duration/installed/reason（design/27 §4.2）。
- 成本计算（`cost_micros` = 微美元/百万分之一货币单位；货币由 priceVersion 指定）：
  - 输入未缓存 tokens = usage_prompt - usage_cached（若 cached 字段义不同由 adapter 归一化）；缓存读取 tokens 按 cached 价；输出 tokens 按 output 价；reasoning tokens 若包含在 completion 内不重复计费（由 provider 口径说明写入 priceVersion 文档）。
  - `cost_micros = round((uncachedInput * inputPrice + cachedInput * cachedPrice + output * outputPrice) / 1e6)`（价格单位为 micros per 1M tokens? 统一：`priceInputMicrosPerMillionTokens`，公式 `round(tokens * price / 1e6)`）。
  - 价格表由 orchestrator 传入 `pricing {version, currency, inputPerMillion, cachedInputPerMillion?, outputPerMillion}`；记录 priceVersion；价格更新不修改旧 attempts。
  - 若 provider 返回实际账单金额，另存 `billed_micros`（后续 schema 迁移）；v1 只有估算成本时字段名/标注必须为 `cost_micros` + `cost_basis='list_price_estimate'` in request_meta。
- 失败/重试/unknown 都占 attempts 行（同 attempt id 状态更新；新 attempt id 新行）；摘要调用（kind compaction）同样入账；重试的 turn（新 attempt）逐行记录；重试链可通过 job_id/branch/created 关联。
- 聚合：SQL 按 provider/model/protocol/kind/日期/会话聚合；每个 attempt 的 usage/cost/duration 可审计。UI 诊断展示估算 vs 实际差异、unknown 占比、重试与摘要开销占比。

---

## 4. 价值账（Value Ledger，第一版为可审计计数/影子指标）

目标：避免“压缩次数/省 token”冒充价值；只统计通过硬门槛的能力产出，不靠模型自报。
第一版从 committed 表可确定计算（存指标表或按需聚合；若需持久化指标，后续加 `value_records` 表，版本化）：
- `verifiedEvidenceCount`：WorkingState 中 provenanceValid=true 的引用数（不是语义正确数）；
- `supportedAtomCount`：authority ∈ {host,user_quote} 且 supportStatus=supported 的 atom 数；
- `unverifiedModelAtomCount`：authority=model 的 atom 数（显示不确定性成本）；
- `hostVerifiedClaimCount`：host 派生验证 atom 中 supportStatus=supported 的数量；
- `failedAttemptsRetainedCount`：failedAttempts family 中 active 的条目数（保留失败尝试的能力）；
- `openQuestionsCount`、`remainingStepsCount`；
- `verificationPassedCount`：仅来自 host 结构化验证事实（tool_call.result_meta.verification.passed=true 且 subjectHash 当前未变化）；
- 任务成功率代理（仿真中）：goal atom 保留/被正确引用、硬约束未丢、下一步有效等由明确规则/人工评估的测试 oracle 判定，不写成运行时伪造的“价值”。
约束：价值账不驱动任何安全/正确性决策；只用于成本-能力曲线报告与反事实实验。

---

## 5. 压缩净收益与反事实实验

### 5.1 公式

```
NetCompactionValue =
  savedFutureInputTokens * priceIn + cacheSavings
  - summaryCost (usage/cost across attempts + failed retry costs)
  - rebuildCost (post-compaction extra repair/re-read tokens, 仿真中记账)
  - informationLossPenalty (能力 oracle 判定：丢目标/约束/决策/证据/步骤导致的任务失败或额外轮次)
```

- `savedFutureInputTokens`：在相同后续任务步数前提下，压缩策略相对 no_compaction 的累计输入 token 差（用同估算器+真实 provider usage（若有）双轨记录）；包含缓存因素单列：`cacheSavings` 基于 provider cached tokens 价格差，缺失 cached 字段时标 unknown 不估算为收益。
- 单位：token 与 cost_micros 分列；价格版本固定；绝不把估算 token 当实际账单。
- 策略矩阵（必须实现为可跑的模拟配置）：
  1. `no_compaction`（仅在窗口超限时报错/停止，作为基线）；
  2. `deterministic_prune`（无模型摘要：至少保留硬约束原文 + 最近轮次 + 宿主 facts；用于对比）；
  3. `faithful_summary`（六节/自然语言摘要，不清结构化状态；历史对照）；
  4. `lossy_summary`（故意有损摘要/截断，作为负对照）；
  5. `working_state_budgeted`（v5：WorkingState + 摘要 + retained + suffix，统一预算）。
- 评估场景（design/26 冻结）：
  - 短任务（<10 步，不触发压缩）作为 no-op 基准；
  - 中任务 60 步多次压缩；
  - 长任务 240+ 步、≥10 次压缩、多次重启、大工具输出、用户在模型执行中插话、取消/重试/回滚续跑、模型/协议切换；
  - 每场景重复 N 次（确定性模型桩种子不同）取 P50/P95/P99；
  - 能力 oracle：任务结束时检查目标/硬约束/决策/证据引用（精确 quote）/产物路径/下一步是否仍可从模型可见上下文与 WorkingState 恢复；负对照（错误摘要/截断约束）必须导致 oracle 失败。
- 指标输出：每场景/策略的累计 prompt tokens（估算 + provider usage if real）、cached tokens、输出 tokens、摘要 tokens/cost、请求次数、重试次数、最大单请求 token、预算漏判率（overBudgetRate）、压缩次数、平均压缩后窗口、信息保留 oracle 通过率、失败恢复次数与代价、缓存前缀稳定率（prefixFingerprint 连续相同请求占比）、P50/P95/P99 延迟与成本。
- 长任务中必须报告“最大回撤”（相对 no_compaction 的累计能力指标下降/成本回撤）；未跑反事实前，不宣称压缩一定省钱/提升能力。

### 5.2 成本可见性查询（审计回答映射）

| 问题 | 事实来源 |
| --- | --- |
| 压缩前多大/后多大 | manifest.metrics_json.before/after（估算 breakdown）；attempts.request_meta_json 对应 |
| 省了多少 | metrics.savedEstimatedTokens + 估算器/版本；真实 provider usage 另行对照 |
| 保留/丢弃了什么 | coveredFromSeq..coveredThroughSeq + retained_item_seqs_json + counts；完整历史 items 仍在 |
| 用了哪个模型/耗时/调用/费用 | 所有 compaction attempts（kind=compaction，job_id）provider/model/usage/cost/duration；失败/重试逐行 |
| 安装哪个检查点 | manifest id/job id/branch/seq + events |
| 重启恢复是否一致 | recovery_runs（actions、pre/post digest、时间）；startup second-run empty sweep |
| 每次调用花费 | attempts 行；`cost_micros` + priceVersion + usage 字段；未知 usage 明示 |

---

## 6. 预算/成本实现硬规则

- **B1**：发送前硬门 `estimatedPromptTokens + maxOutputTokens + safetyTokens <= contextWindowTokens`；Arm 时用实际发射估算再校验，超限拒绝发送（不发送后靠 provider 报错）。
- **B2**：工具输出/大文本入库前有界（design/24 §5.2）；无界输出不得进入历史项/上下文。
- **B3**：`pendingInputs` 永远计入预算；预算不够 → 压缩/阻塞，不丢输入（INV-M1）。
- **B4**：摘要调用在摘要模型上下文预算内（chooseSafeCut 约束）；超预算缩小范围/多次顺序 job 或阻塞，不截断输入。
- **B5**：每次调用（含失败/unknown/摘要/重试）写 attempts 行；usage 未知标 unknown，不写 0。
- **B6**：任何“节省/净收益”声明必须带 estimatorVersion/priceVersion/估算或实际标记；反事实实验未运行不得声称省钱。
- **B7**：校准只用过去样本（按 commit_seq 早于当前 attempt）；禁止用当前请求的 usage 回改当前预算决定（防泄漏/循环）。
- **B8**：模型/协议切换后新 bucket 无样本时退回保守估算 + safetyTokens；不继承旧 bucket ratio。

---

## 7. 待关闭问题

1. 真实 provider usage/cache 字段口径差异（Responses/Anthropic/Completions 各自 cached tokens 定义）需实测并版本化 adapter 归一化。
2. `est_v1` 系数需真实模型样本校准；初始可只作保守预算，design/26 的反事实用同一估算器保证可比。
3. 价值账当前指标偏结构；任务成功率 oracle 需在仿真中写明确规则（design/26）。
4. 摘要模型与主模型窗口不同时默认预算推导（summaryContextWindowTokens/summaryMaxOutputTokens 缺省）需冻结默认值与 UI 可配置范围。
5. 成本字段扩展（billed_micros/cache_write_tokens/provider_request_id）需 schema 迁移策略；迁移前放 request_meta_json.usageExtra。
6. 性能/存储开销：每 attempt 记录完整 breakdown 与小 JSON 对 WAL/尺寸影响需真机基准。

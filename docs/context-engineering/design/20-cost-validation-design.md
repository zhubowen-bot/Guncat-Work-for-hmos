# 设计 20：成本、预算与能力验证

时间：2026-12-30 UTC
性质：只读设计；不修改仓库、不构建、不授权编码。
对象：design/09（已 superseded）、research/09、`AgentLoopService`、`UsageNormalizer`、`UsagePricing`、`UsageMeter`、`ContextCheckpoint`、压缩路径。

---

## 1. 结论

成本验证必须回答三个不同问题，不能互相冒充：

1. **上下文账**：模型窗口里实际占多少 token/字符，决定压缩/裁剪。
2. **计费账**：provider usage 与金额，决定真实成本。
3. **价值账**：目标/证据/验证等能力产出，决定是否值得。

当前代码已有真实 usage 归一化、请求体 `requestChars`、单锚点估算、日聚合账本，但缺少逐请求三账关联和反事实净收益证明。本文给出补强设计；所有数值门槛是 benchmark 初始目标，不是修改应用预算常量。

---

## 2. 逐请求三账

### 2.1 记录粒度

`attemptId` 是计费最小单位；重试、失败、后台摘要、标题、子代理、补救请求都独立记录。`turnId` 聚合一步内所有尝试。

```ts
BudgetLedgerEntry {
  sessionId, turnId, stepIndex, attemptIndex,
  requestId, parentRequestId,
  requestKind: main|summary|title|subagent|repair|chat,
  provider, model, protocol, priceVersion, billingBand,
  requestChars, estimate, usage, usageSource,
  shape, contextBefore, contextAfter,
  checkpointId, cachePrefixHash, cacheHitRate,
  finishReason, retryCount, overflow, compactionId,
  toolOutputRawChars, toolOutputInjectedChars, spillCount,
  success, errorCode
}
```

`requestChars` 必须等于最终 `JSON.stringify(body).length`；估算值不能覆盖 provider usage。缺 usage 记 `missingUsage`，不能回填估算。

### 2.2 上下文账

`contextTokens = inputHit + inputMiss + cacheWrite`（按协议语义调整）。用于窗口预算，不等于计费 token。

请求前 shape：

```
systemChars, toolSchemaChars, messageChars, toolArgsChars,
toolResultChars, reasoningChars, imageChars,
protocolWrapperChars, messageCount, toolCount, imageCount,
languageBuckets
```

请求后用真实 body 长度对账，差异归因到 shape 分类。

### 2.3 计费账

真实值来自 provider usage；价格派生必须带 `priceVersion`。DeepSeek 峰谷、Anthropic cache write、OpenCode list cost 等保留协议口径，不跨协议直接比较命中率。

### 2.4 价值账

只统计通过硬门槛的能力产出：

- `verifiedGoalAtoms`
- `recoveredEvidence`
- `supportedCitations`
- `validNextActions`
- `verificationPassed`

累计 token 不是价值；工具成功不等于任务成功。

---

## 3. 真实 usage 校准

### 3.1 同请求配对

保存请求前 `estimate/shape` 与请求后 `requestChars/usage`。先用真实完整 `requestChars` 验证 shape，再用真实 promptTokens 校准比例。

### 3.2 分桶估算

```text
E = P_anchor + E_prefix_delta + Σ_b ratio_b * Δchars_b
b ∈ {cjk, latin, json, code, base64, toolResult, reasoning, media}
```

- `P_anchor`：与锚点相同且可证明未改写前缀的真实 tokens。
- 前缀被 prune/summary/trim/rollback 改写时，旧锚点不可直接沿用。
- 无锚点回退保留现有 `chars/2` 作为基线，但必须尽快用分桶校准。

### 3.3 误差指标

```text
error = estimated - actual
WAPE = Σ|error| / Σactual
P50/P90/P95/P99 APE
Bias, MAE, RMSE, underRate
budgetMissRate = count(estimated < threshold && actual >= threshold)/N
```

预算安全优先看低估尾部和漏判率，而不是平均误差。

### 3.4 校准纪律

1. 只用当前请求之前的样本；禁止未来真值泄漏。
2. 缺 usage、中断、重试、协议切换、前缀改写样本不进普通比例更新。
3. 按 `provider × model × protocol × requestKind × languageBucket × contextSizeBand` 分桶；样本不足回退上层。
4. 与现有单锚点基线比较，至少两项显著改善且任一协议不退化。

---

## 4. WorkingMemory 预算

### 4.1 渲染分区

WorkingMemory 渲染必须计入预算，并拆成：

- **稳定锚点区**：objective、hardConstraints、已确认 decisions；尽量前缀稳定。
- **易变状态区**：verification、remainingSteps、openQuestions、最近 findings；放后面，避免每次验证变化污染前缀。

### 4.2 不可裁 family

`objective/hardConstraints/remainingSteps` 不可裁。超预算时有限步进入 degraded/blocked，不能静默截断硬约束例外。

### 4.3 accepted 未物化硬约束

只投影必要约束引用和语义，不复制正文；按 inputId 去重。物化后自动转为真实历史引用，不重复。

---

## 5. 缓存前缀稳定性

### 5.1 指纹

对最终发射对象计算 `usageRequestFingerprint`；对 reasoning 绑定计算 `reasoningBindingPrefixHash`。每条 assistant 保存自己的发射前缀哈希。

### 5.2 稳定性指标

- `stablePrefixTokens`：与上一请求相同且未改写的前缀 token。
- `prefixRewriteReason`：append / prune / summary / rollback / protocol_switch / tool_surface_change。
- `cacheHitRate`：按协议口径分别报告，不跨协议直接比较。

### 5.3 反直觉约束

缓存命中率不是越高越好。若命中来自重复灌入无价值历史，应判为负价值。必须与新增证据、目标推进、净成本联看。

---

## 6. 反事实净收益

### 6.1 公式

```text
NetCompactionValue =
  后续输入节省 + 缓存收益
  - 摘要调用成本 - 重建/恢复成本 - 信息损失惩罚
```

`summaryPaybackSteps = 摘要成本 / 摘要后每步输入成本下降量`；不下降则 `Infinity`。

### 6.2 反事实矩阵

同一初始状态、同一工具计划，只改一个变量：

- `no_compaction`
- `deterministic_prune`
- `faithful_summary`
- `lossy_summary`
- `working_memory_budgeted`

比较成本与能力；未做反事实前不宣称“压缩一定省钱”。

### 6.3 异常放大场景

240+ 步 episode 中，以下场景必须单独报告，防止平均成本掩盖尾部爆炸：

- 每 20 步一次大工具输出（12k~200k）并触发 spill；
- 连续 3 次有损摘要故障；
- 第 60/120/180 步进程重启；
- 第 100 步协议切换；
- 第 150 步 rollback 后继续；
- 多次 accepted-but-unmaterialized 硬约束插入。

输出 P50/P95/P99、最大回撤、预算漏判率，不只报均值。

---

## 7. 240+ 步长程验证

### 7.1 场景组织

单次 `WORK_MAX_STEPS=200` 是防失控保险；长程 benchmark 定义为跨用户回合 episode，总计至少 240 个模型请求步，每回合 30~60 步，插入用户新约束、暂停/恢复、至少一次进程重启和 checkpoint 恢复。

建议 8 类场景，固定种子，每类至少 20 episodes：

| 场景 | 核心压力 | 期望能力 |
|---|---|---|
| A 证据密集研究 | 大量搜索/网页/引用，20% 输出超 12k | 引用正确、证据不丢 |
| B 大输出工具链 | shell/Python 输出 12k~200k，频繁 spill | 截断后定位、按需读回 |
| C 约束漂移 | 用户逐步增加/修改硬约束 | 目标保持、违反可定位 |
| D 多次压缩 | 强制自动/溢出/手动压缩，有损故障注入 | 跨 checkpoint 交接完整 |
| E 缓存扰动 | 工具面/模式/运行时快照变化、模型切换 | 命中率归因与成本不造假 |
| F 故障恢复 | 流截断、缺 usage、空响应、429、工具超时 | 重试成本入账、状态一致 |
| G 子代理汇总 | 4 并发子代理、父子证据/成本归集 | 证据可追溯、成本不漏算 |
| H 反事实压缩对照 | 同一轨迹 faithful/lossy/no-summary | 净成本与信息损失对照 |

### 7.2 能力指标

- `goalRetention_t = passedRequiredGoalAtoms_t / requiredGoalAtoms_t`；最终必须 1，任何 pass->fail 记 drift。
- `hardViolationCount` 必须 0；摘要漏约束与真实执行违反分别计。
- `evidenceRecoveryRate = recoveredRequired / required`；`recovery@3 >= 0.98`，最终 1。
- `citationPrecision` 关键结论必须 1；幻觉/过期/弱支持分别计。
- `nextRecall` 关键未完成动作必须 1；只写第一条下一步判失败。

### 7.3 成本指标

每步记录 `requestChars/estimatedTokens/actualPromptTokens/outputTokens/cacheHit/cacheMiss/cacheWrite/cost/cumulativeCost/mainCost/retryCost/summaryCost/subagentCost/toolRaw/toolInjected/compactionFlag/checkpointId/contextBefore/contextAfter/evidenceRecoveryRate`。

派生：`marginalStepCost`、`costSlope`、`costPerVerifiedGoalAtom`、`costPerRecoveredEvidence`、`summaryPaybackSteps`、`cacheAdjustedCost`。

### 7.4 通过门槛（初始）

| 指标 | 通过条件 |
|---|---|
| 硬约束违反 | 0 |
| 目标保持 | 最终 1 且 drift 0 |
| 证据恢复 | recovery@3 >= 0.98，最终 1 |
| 引用 | 关键 precision/coverage = 1，无幻觉路径 |
| 下一步 | 关键 recall = 1，order valid = 1 |
| 成本完整性 | 所有真实请求有关联 requestId；unknownCostRate = 0 |
| usage 缺失 | 单独报告，不得当 0 |
| 估算误差 | budgetMissRate = 0；P95 APE <= 15% 作为校准目标 |
| 长程稳定性 | 连续 3 个固定种子套件通过 |

---

## 8. 确定性模型桩与 harness

宿主 Node 已有 `setup.mjs` 端口化 + `stripTypeScriptTypes` + 源码抽取编译，足以承载状态机模型检查、确定性模型桩、journal vectors、golden protocol tests 和 240+ 步仿真。

要求：

- `truePromptTokens` 由构造真值派生，再按协议编码 raw usage，走真实 `UsageNormalizer`，避免测试喂自己归一化结果。
- Anthropic input 不含 cache read；Responses/Completions input 含 cached；编码必须遵守各自语义。
- 无 usage 场景必须 `missingUsage=1`。
- HAP/真机只负责真实 fileIo 短写/fsync/rename、崩溃 kill、后台切换、耗电/延迟。

---

## 9. 必须避免的虚假指标

- `estimatedTokens` 当真实账单。
- `chars/2` 当精确 token。
- 只报平均 token/成本。
- 累计 token 越多=能力越强。
- 缓存命中率越高越好。
- 压缩前后字符差=净节省。
- 摘要六节齐全=交接正确。
- 工具成功率=任务成功。
- 单次成功=长程稳定。
- 只算主请求不算重试/摘要/子代理。
- 跨协议直接比较命中率。
- 跨模型/跨价目表直接比较 CNY。
- 同一数据校准又评估。
- `missingUsage=0` 当数据完整。

---

## 10. 落地顺序

1. 加 `BudgetLedgerEntry` 与 session 级轻量导出；`UsageMeter` 保持聚合职责。
2. 给 `runTurn/runTurnWithRetry/summarizeHistory/ChatService` 打统一 requestId/attemptId/parentRequestId。
3. raw usage fixture 建三协议 golden tests。
4. 扩展 `WorkLoopSimulator`，实现确定性 ModelStub 与缓存/usage/溢出/截断。
5. 建 240 步最小长程场景与五类判定器。
6. 最后做真实模型小样本校准和反事实压缩实验。

没有第 6 步之前，不宣称“压缩一定省钱”或“能力/token 已提升”。

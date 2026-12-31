# Guncat 长任务上下文成本 / 能力验证模型

> 调研基线：`refactor/context-engineering` @ `b08e26dbbf0e03032896b8d1d098d07eaaf71b82`。只读源码调研，本文是仓库外设计草案；未修改仓库。
> `file:line` 均相对 worktree 根目录 `C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\.tmp\worktrees\context-engineering`。

## 0. 结论摘要

1. 现有三条数据链——请求前字符预算、SSE usage 归一化、按日聚合费用账本——尚未统一。它们不能单独回答“长任务每步为什么花 token、估算偏多少、花掉 token 后保留多少可验证能力”。
2. 应建立以 `sessionId/turnId/requestId/attemptId` 串联的逐请求预算账本，区分 `estimated`、`provider_reported`、`derived`、`unknown`；`requestChars` 与真实 `promptTokens` 必须并存，不能用估算覆盖 usage。
3. 成本按“请求尝试”结算，而不是按用户可见步骤结算：重试、摘要、标题、子代理和补救请求都会真实耗费。摘要可能降低后续输入，也可能改写前缀、破坏 KV 命中，必须计算净收益与回收期。
4. 当前 `WorkLoopSimulator` 只有动作级状态机，尚不能模拟 usage/缓存/溢出/截断。建议新增确定性 `ModelStub + ContextCostHarness`，复用真实预算、压缩、状态机、usage 和定价纯逻辑，不直连真实网络。
5. 单次工作任务上限为 200 步（`entry/src/main/ets/common/Constants.ts:104`），所以“200+ 步”应定义为跨用户回合、检查点和会话恢复的长程 episode，不是修改 `WORK_MAX_STEPS`。
6. 硬性能力门禁应是目标/约束/证据/引用/下一步的可恢复正确性；成本是约束和效率指标。必须避免把估算当账单、把累计 token 当价值、把缓存命中率当质量、把压缩字符差当净节省。

---

## 1. 现状：六类实现与精确链路

### 1.1 总览

| 层 | 当前职责 | 关键入口 | 已有数据 | 缺口 |
|---|---|---|---|---|
| `Constants` | 上下文、步数、工具输出和重试预算 | `entry/src/main/ets/common/Constants.ts:104`、`:149`、`:154`、`:158` | 1M token 窗口、0.85 压缩阈值、2M 字符硬上限、200 步 | 无每步成本/误差预算 |
| `AgentLoopService` | 构造真实协议请求体、流式解析、usage 汇总、摘要请求 | `entry/src/main/ets/service/AgentLoopService.ts:422`、`:462`、`:520` | `requestChars`、真实 usage、`promptTokens`、finish reason | 无估算值同请求对照 |
| `ChatService` | 聊天/本地搜索的三协议流式请求与 usage | `entry/src/main/ets/service/ChatService.ts:1110`、`:1185`、`:1712` | 三协议 usage 提取、缓存命中率、速度 | 聊天请求未形成同构预算锚点 |
| `UsageNormalizer` | 三协议 + OpenCode usage 归一化 | `entry/src/main/ets/common/UsageNormalizer.ts:44` | hit/miss/output/cacheWrite/search/cost | 缺原始口径版本、完整性和可信等级 |
| `UsagePricing` | DeepSeek 峰谷计价、服务商归类 | `entry/src/main/ets/common/UsagePricing.ts:99`、`:119` | CNY 估算、价目版本 | 估算误差与账单对账字段 |
| `UsageMeter` | 成功/失败/中断请求入账、日/小时聚合 | `entry/src/main/ets/service/UsageMeter.ts:122` | `calls/token/cost/missingUsage` | 不保存逐请求明细，无法做长程归因 |

### 1.2 三协议请求如何产生 usage

#### Chat Completions

- 请求体带 `stream_options: { include_usage: true }`：`entry/src/main/ets/service/AgentLoopService.ts:1411`；聊天模式同口径见 `entry/src/main/ets/service/ChatService.ts:305`。
- 工具调用拆成 `assistant.tool_calls` 与后续 `role:'tool'` 消息：`entry/src/main/ets/service/AgentLoopService.ts:1376`、`:1397`。
- SSE usage 提取器读取顶层 `usage`：`entry/src/main/ets/service/ChatService.ts:1110`。
- `UsageNormalizer` 优先读 DeepSeek 的 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`；否则从 `prompt_tokens_details.cached_tokens` 推导，输出取 `completion_tokens`：`entry/src/main/ets/common/UsageNormalizer.ts:86`。

#### OpenAI Responses

- 只有 `response.completed` 事件的 `response.usage` 被提取：`entry/src/main/ets/service/ChatService.ts:1126`。`extractFinishReason` 同时处理 `response.incomplete` 与输出上限：`entry/src/main/ets/service/AgentLoopService.ts:1039`、`:1051`、`:1060`；因此 incomplete 若带 usage，应扩展提取器，不能默认有。
- `input_tokens` 是包含缓存的总输入，cached 是子集：`entry/src/main/ets/common/UsageNormalizer.ts:79`。
- 归一化为 `inputHit = min(cached, inputTotal)`、`inputMiss = max(0, inputTotal-inputHit)`，输出取 `output_tokens`：`entry/src/main/ets/common/UsageNormalizer.ts:81`。

#### Anthropic Messages

- `message_start.message.usage` 与 `message_delta.usage` 都提取：`entry/src/main/ets/service/ChatService.ts:1149`。
- `input_tokens` 是未命中输入，缓存命中另在 `cache_read_input_tokens`，写入在 `cache_creation_input_tokens`：`entry/src/main/ets/common/UsageNormalizer.ts:70`。
- `message_start` 给输入、`message_delta` 给累计输出，故 `UsageSnapshot.mergeFrom` 采用逐字段 `max` 合并：`entry/src/main/ets/model/UsageModels.ts:51`；调用点见 `entry/src/main/ets/service/AgentLoopService.ts:527`。
- Anthropic 请求强制下发 `max_tokens`，默认 `128000`，思考文本也消耗输出额度：`entry/src/main/ets/common/Constants.ts:60`、`:63`、`entry/src/main/ets/service/AgentLoopService.ts:1640`。

#### OpenCode 扩展

- `opencode.tokens.input/cache_read/cache_write_5m/cache_write_1h/output` 优先于协议标准字段：`entry/src/main/ets/common/UsageNormalizer.ts:53`、`:57`。
- `allowance/list_cost/cost/billing_source` 原样归一化：`entry/src/main/ets/common/UsageNormalizer.ts:63`。套餐内 `costUsd=0` 时仍可用 `listCostUsd` 比较等价成本：`entry/src/main/ets/model/UsageModels.ts:126`。

### 1.3 缓存、token 速度与命中率

- `deriveStreamStats` 只读 provider 字段。输出速度 = `completion_tokens 或 output_tokens / elapsedSeconds`：`entry/src/main/ets/service/ChatService.ts:1185`、`:1240`。
- 命中率按协议分别计算：Completions 用 hit/(hit+miss) 或 cached/prompt；Responses 用 cached/input；Anthropic 用 cacheRead/(cacheRead+cacheCreate+input)：`entry/src/main/ets/service/ChatService.ts:1201`。
- `AgentLoopService` 每收到 usage 就更新速度与命中率，并 `mergeFrom` 归一化结果：`entry/src/main/ets/service/AgentLoopService.ts:520`。
- Anthropic 命中率分母包含 cacheWrite，`UsageSnapshot.totalInput()` 也包含 cacheWrite：`entry/src/main/ets/model/UsageModels.ts:43`。跨协议比较命中率必须保留协议字段。

### 1.4 requestChars 与现有估算

- `LoopTurnResult.requestChars` 是完整序列化请求体的 `JSON.stringify(body).length`：`entry/src/main/ets/service/AgentLoopService.ts:446`、`:462`。它包含系统提示、工具 schema、协议包装和图片编码：`entry/src/main/ets/service/AgentLoopService.ts:188`。
- 请求前估算使用 `loopMsgChars(messages) + requestOverheadChars(...)`：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5087`。前者计正文、reasoning、thinking/reasoningItems、图片和多模态、工具参数/结果：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5802`、`:5812`；后者计实际工具面序列化长度 + 2048 包装余量：`entry/src/main/ets/service/AgentLoopService.ts:407`。
- `requestOverheadChars` 按模式取真实下发工具面，交互模式裁剪后的工具面也参与估算：`entry/src/main/ets/service/AgentLoopService.ts:409`。
- 当前没有记录“请求前估算与真实请求体”的差值，因此无法把偏差归因到工具 schema、协议包装、图片、base64 或 reasoning。

### 1.5 usage 锚定和预算判定

- `ContextUsageAnchor` 持久化 provider/model/protocol + `promptTokens/promptChars`：`entry/src/main/ets/common/ContextCheckpoint.ts:129`。
- 每轮成功后，`recordWorkUsage` 只在 `turn.promptTokens > 0` 时更新锚点，并优先使用真实 `turn.requestChars`：`entry/src/main/ets/viewmodel/ChatViewModel.ets:3325`。
- 重启后 `loadWorkUsageAnchor` 校验 provider/model/protocol 一致才复用：`entry/src/main/ets/viewmodel/ChatViewModel.ets:3284`。
- `estimateTokens` 见 `entry/src/main/ets/common/ContextCheckpoint.ts:428`：
  - 无锚点：`ceil(chars / 2)`。
  - 有锚点：`currentChars >= anchorChars` 时 `anchorTokens + (currentChars-anchorChars)*ratio`，否则 `currentChars*ratio`；ratio = `anchorTokens/anchorChars`。
- `budgetDecision` 的 `overBudget = chars >= 2,000,000 || estimatedTokens >= 850,000`：`entry/src/main/ets/common/ContextCheckpoint.ts:451`；阈值常量见 `entry/src/main/ets/common/Constants.ts:149`、`:154`、`:158`。
- 剪枝、摘要、裁剪都会改写前缀，因此清理 usage 锚点：`entry/src/main/ets/viewmodel/ChatViewModel.ets:4655`、`:4755`、`:4960`、`:5054`。
- 局限：单锚点比例外推默认新增文本与旧请求同分布；工具输出、代码、中文、JSON、base64 的 token/字符比可能显著不同。

### 1.6 计价与现有账本

- `UsageSnapshot` 字段：`inputHit/inputMiss/output/cacheWrite/search/fetch/costCny/costUsd/allowanceUsd/listCostUsd/missingUsage/billingSource`：`entry/src/main/ets/model/UsageModels.ts:28`。
- `totalInput = hit+miss+cacheWrite`，`totalTokens = totalInput+output`：`entry/src/main/ets/model/UsageModels.ts:43`。
- DeepSeek 定价公式：`entry/src/main/ets/common/UsagePricing.ts:119`。
  - `tokenCost = (hit*hitRate + miss*missRate + cacheWrite*missRate + output*outputRate)/1e6`。
  - `searchCost = search * 0.005 CNY`；`fetch` 不单独计价，避免与搜索重复：`entry/src/main/ets/common/UsagePricing.ts:125`。
  - 当前价目版本 `2026-11-05`：`entry/src/main/ets/common/UsagePricing.ts:29`；峰谷判定见 `:99`，计费时段用请求开始时间近似。
- `UsageMeter.recordSnapshot` 在请求结束时归类 provider/band/model/day/hour 并写日聚合：`entry/src/main/ets/service/UsageMeter.ts:122`。成功、失败、用户中断均通过 finally 入账：`entry/src/main/ets/service/AgentLoopService.ts:757`；正常完成但缺 usage 只记 `missingUsage`：`entry/src/main/ets/service/AgentLoopService.ts:764`。
- 重试每次 `runTurn` 都独立记账，真实花费已进入日账本；但上层只返回最终成功 turn，长任务归因要串回失败尝试。`runTurnWithRetry`：`entry/src/main/ets/service/AgentLoopService.ts:911`。
- `UsageMeter` 只保留按日聚合、不保存逐请求明细：`entry/src/main/ets/service/UsageMeter.ts:3`、`:9`。长任务验证应使用旁路诊断存储，不把明细硬塞进现有账本。

### 1.7 历史增长、工具输出与压缩频率

- 每步主循环先执行 `compactWorkHistoryIfNeeded`，再追加运行时快照并发请求：`entry/src/main/ets/viewmodel/ChatViewModel.ets:3475`、`:3491`、`:3504`。
- 工具结果入模前：超限保存 `.spill`，模型上下文只保留头 6000 + 尾 600 + locator：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5121`、`:5143`、`:5153`；常量见 `entry/src/main/ets/common/Constants.ts:235`、`:238`、`:239`。
- 通用工具结果上限 12000 字符、尾部 400：`entry/src/main/ets/common/Constants.ts:110`、`:163`；shell 另有 20000 字符头段和引擎侧 spill：`entry/src/main/ets/common/Constants.ts:297`、`:302`、`entry/src/main/ets/service/IecShellService.ets:205`。
- 压缩前无模型剪枝：旧工具参数 >16384 替换为合法 JSON 占位；旧工具结果 >2500 保留头 1200、尾 400：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5884`、`:5897`；常量见 `entry/src/main/ets/common/Constants.ts:159`。
- 模型摘要复用真实请求前缀，静态系统提示 + 同工具面 + 同历史 + 末尾压缩指令，以利用 KV：`entry/src/main/ets/service/AgentLoopService.ts:1127`。摘要调用的 token 与成本单独累计：`entry/src/main/ets/service/AgentLoopService.ts:1162`。
- 摘要请求自身溢出时最多丢 8 条最旧输入：`entry/src/main/ets/service/AgentLoopService.ts:1181`、`:1200`；常量见 `entry/src/main/ets/common/Constants.ts:150`。
- 压缩成功要求六节完整、结束标记完整、非空段落、预算可容纳：`entry/src/main/ets/common/ContextCompression.ts:71`、`:96`；不能按固定字数截摘要。
- 自动摘要失败才走确定性裁剪，且保留“完整过程仍在时间线与事件日志”的恢复提示：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5029`；手动 `/compact` 失败不裁剪：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5016`。

---

## 2. 统一预算账本：字段、公式与校准

### 2.1 设计原则

1. **一请求一记录，一尝试一记录**：`attemptId` 是计费最小单位；`turnId` 聚合同一步内所有尝试。
2. **实测与估算分列**：`providerUsage` 不可被 `estimatedTokens` 改写；缺 usage 时不能用估算值伪造 `provider_reported`。
3. **口径随行**：provider/model/protocol/priceVersion/cacheSemantics/source/confidence 必须跟记录走。
4. **上下文与账单分离**：`contextTokens` 用于窗口预算，`billedTokens/cost` 用于成本；缓存命中既是上下文输入也是计费子集。
5. **内容可复原但账本轻量**：逐请求只存 hash/长度/分布/引用，不复制大正文；审计时从 session log、checkpoint、workspace spill 定位。

### 2.2 类型草案（ArkTS 风格）

```ts
export const USAGE_SOURCE_ESTIMATED: string = 'estimated';
export const USAGE_SOURCE_PROVIDER: string = 'provider_reported';
export const USAGE_SOURCE_DERIVED: string = 'derived';
export const USAGE_SOURCE_UNKNOWN: string = 'unknown';

export const REQUEST_KIND_MAIN: string = 'main';
export const REQUEST_KIND_SUMMARY: string = 'summary';
export const REQUEST_KIND_TITLE: string = 'title';
export const REQUEST_KIND_SUBAGENT: string = 'subagent';
export const REQUEST_KIND_REPAIR: string = 'repair';
export const REQUEST_KIND_CHAT: string = 'chat';

export class TokenEstimate {
  inputTokens: number = 0;
  outputTokens: number = 0;          // 请求前通常为 0/区间，不用点估计冒充
  requestChars: number = 0;
  estimatorVersion: string = '';
  ratio: number = 0;                 // tokens / UTF-16 code unit
  ratioSource: string = '';          // anchor / default / bucket / tokenizer
  anchorId: string = '';
  lowerTokens: number = 0;
  upperTokens: number = 0;
  confidence: number = 0;             // 0..1，不参与计费
}

export class ProviderUsage {
  inputHit: number = 0;
  inputMiss: number = 0;
  cacheWrite: number = 0;
  output: number = 0;
  reasoningOutput: number = 0;         // 仅 provider 明确给出时填写
  search: number = 0;
  fetch: number = 0;
  costCny: number = 0;
  costUsd: number = 0;
  listCostUsd: number = 0;
  allowanceUsd: number = 0;
  missingUsage: number = 0;
  rawUsageHash: string = '';
  cacheSemantics: string = '';        // anthropic_additive / prompt_total / opencode_billed
}

export class RequestShape {
  systemChars: number = 0;
  toolSchemaChars: number = 0;
  messageChars: number = 0;
  toolArgsChars: number = 0;
  toolResultChars: number = 0;
  reasoningChars: number = 0;
  imageChars: number = 0;
  protocolWrapperChars: number = 0;
  messageCount: number = 0;
  toolCount: number = 0;
  imageCount: number = 0;
  languageBuckets: Record<string, number> = {}; // cjk/latin/json/code/base64...
}

export class BudgetLedgerEntry {
  ledgerVersion: number = 1;
  sessionId: string = '';
  turnId: string = '';
  stepIndex: number = -1;
  attemptIndex: number = 0;
  requestId: string = '';
  parentRequestId: string = '';       // 摘要/子代理关联主请求
  requestKind: string = REQUEST_KIND_MAIN;
  startedAt: number = 0;
  durationMs: number = 0;
  provider: string = '';
  model: string = '';
  protocol: string = '';
  priceVersion: string = '';
  billingBand: string = '';
  requestChars: number = 0;           // 必须等于最终 JSON.stringify(body).length
  estimate: TokenEstimate = new TokenEstimate();
  usage: ProviderUsage = new ProviderUsage();
  usageSource: string = USAGE_SOURCE_UNKNOWN;
  shape: RequestShape = new RequestShape();
  contextBefore: number = 0;
  contextAfter: number = 0;
  checkpointId: string = '';
  cachePrefixHash: string = '';
  cacheHitRate: number = -1;
  finishReason: string = '';
  retryCount: number = 0;
  overflow: boolean = false;
  compactionId: string = '';
  toolOutputRawChars: number = 0;
  toolOutputInjectedChars: number = 0;
  spillCount: number = 0;
  success: boolean = false;
  errorCode: string = '';
}
```

### 2.3 请求前估算公式

对第 `t` 次请求，先精确构造 shape，再做分桶估算：

```text
C_t = systemChars + toolSchemaChars + protocolWrapperChars
    + messageChars + toolArgsChars + toolResultChars
    + reasoningChars + imageChars

E_t = ceil( sum_b (chars_b * r_b) + fixedProtocolTokens )
```

其中 `b ∈ {cjk, latin, json, code, base64, toolResult, reasoning}`。`r_b` 初始值可沿用现有默认 `0.5 token/char` 作为无锚点回退，但应尽快用历史请求分桶校准；不要假设所有桶同比例。

已有单锚点公式保留为基线：

```text
r_anchor = anchorPromptTokens / anchorRequestChars
E_baseline(C) = C >= anchorChars
  ? ceil(anchorTokens + (C-anchorChars)*r_anchor)
  : ceil(C*r_anchor)
```

建议升级为“稳定前缀 + 新增量分桶”而不是整段同一比例：

```text
E = P_anchor + E_prefix_delta + Σ_b r_b * Δchars_b
```

- `P_anchor`：与锚点相同且可证明未改写前缀的真实 tokens。
- `E_prefix_delta`：系统/工具/协议变化对应的估计。
- `Δchars_b`：锚点之后新增内容按 bucket 计。
- 前缀被 prune/summary/trim 改写时，旧锚点不可直接沿用；当前实现清锚点，模型可改为重新校准或使用保守区间。

### 2.4 请求后真实值与误差

真实值来自 `UsageSnapshot.totalInput()` 和 `output`；上下文占用记录 `T_context = inputHit + inputMiss + cacheWrite`。它可能包含缓存写入，和计费 token 不是同一概念。

对每个有真实 usage 且同请求有估算值的样本：

```text
error_t = estimatedInput_t - actualInput_t
AE_t = |error_t|
APE_t = AE_t / max(actualInput_t, 1)
Bias = mean(error_t)
MAE = mean(AE_t)
RMSE = sqrt(mean(error_t^2))
WAPE = sum(AE_t) / sum(actualInput_t)
underRate = count(estimated < actual) / N
budgetMissRate = count(estimated < threshold && actual >= threshold) / N
```

还必须报告 `P50/P90/P95/P99` 绝对百分比误差、按协议/语言/工具类型/长上下文区间分桶的 WAPE，以及“漏判超预算率”。对预算安全而言，低估尾部比平均误差更重要。

### 2.5 校准方法

1. **同请求配对**：保存请求前的 `estimate.requestChars/shape/estimate` 与请求后 `requestChars/usage`。以真实完整 `requestChars` 验证 shape，再以真实 promptTokens 校准 token 比例。
2. **分层校准**：至少按 `provider × model × protocol × requestKind × languageBucket × contextSizeBand` 分桶；样本不足时回退到 protocol/model 层。
3. **稳健更新**：每桶维护 `ratio` 的 EWMA 与分位数，建议 `r_b ← (1-α)r_b + α * actualTokens_b/chars_b`，α 初始 0.1；同时保存样本数，低于 20 只作弱先验。
4. **异常隔离**：`missingUsage`、流式中断、重试、协议切换、模型切换、前缀改写不参与普通比例更新；它们单独构成偏差和缺失统计。
5. **区间估计**：输出 `lower/upper`，可用近期残差 `q05/q95` 加到点估计上；预算决策可用保守上界，成本展示用点估计。
6. **防止数据泄漏**：校准只能用当前请求之前已完成样本；长程仿真按时间顺序训练/评估，不能用第 200 步真值校准第 20 步。
7. **校准验收**：与当前单锚点基线比较，WAPE、P95 APE、预算漏判率至少两项显著改善，且任一主要协议不显著退化；否则保留旧基线。

### 2.6 明细存储边界

现有 `UsageStore` 适合按日聚合：`entry/src/main/ets/model/UsageModels.ts:605`。长任务诊断建议新增容量受限的 session 级 JSONL/ring buffer，保留最近 N 个任务或 7 天，按需导出；不要改变 `UsageMeter` 的性能边界。

---

## 3. 长任务成本模型

### 3.1 记号

- `a`：一次请求尝试（attempt），包括失败/重试；`s`：用户可见工作步；`e`：长程 episode。
- `K_a`：请求类型，主请求/摘要/标题/子代理/补救。
- `H_s`：第 s 步前模型可见历史；`P`：稳定系统与工具前缀。
- `Q_a`：本次新增消息、工具结果、reasoning 等。
- `I_a^hit/I_a^miss/I_a^cw/O_a`：真实 usage；无 usage 时用估计，但标记来源。
- `B_a`：账单成本 CNY；OpenCode 另记 `costUsd/listCostUsd/allowanceUsd`。
- `R_a`：该请求对可验证任务的贡献，不是主观“聪明程度”。

### 3.2 每步请求成本

```text
Cost(a) = (
  I_hit * price_hit(provider, model, band)
+ I_miss * price_miss(provider, model, band)
+ I_cw   * price_cache_write(provider, model, band)
+ O      * price_output(provider, model, band)
) / 1e6
+ search * price_search
+ fetch  * price_fetch
+ provider_reported_fixed_cost
```

DeepSeek 当前实现把 cacheWrite 按 miss 价计，且只对 `search` 明确计价：`entry/src/main/ets/common/UsagePricing.ts:119`。其他 provider 缺价格时不得填 0 成本后参与“最省钱”排名，应记 `unpriced=1`。

一步的真实成本：

```text
Cost(step s) = Σ_{a ∈ attempts(s)} Cost(a)
             + Cost(compaction triggered at s)
             + Cost(child requests spawned at s)
```

这会把重试、摘要、标题和子代理算回触发它的步骤；同时保留 `requestId/parentRequestId` 以支持另一视角的按服务归因。

### 3.3 历史增长

请求可见历史可形式化为：

```text
W_{s+1} = Rebuild(W_s, assistant_s, toolResults_s, runtimeSnapshot_s, checkpoint_s)
Chars_{s+1} = fixedPrefixChars + Σ messageChars(W_{s+1})
```

其中工具结果不是原始长度，而是 `inject = min/截断/spill 后实际入模长度`：

```text
G_tool(s) = rawToolChars_s - prunedChars_s - spillOmittedChars_s
G_reason(s) = reasoningChars_s + signatureChars_s + reasoningItemsChars_s
G_summary(s) = -removedHistoryChars + summaryChars + retainedUserChars + keptTailChars
```

则每一步净增长：

```text
ΔW_s = userChars_s + assistantChars_s + G_tool(s) + G_reason(s)
     + runtimeSnapshotDelta_s + G_summary(s) - fallbackTrimChars_s
```

历史增长不能只看消息条数；工具参数、工具结果、reasoning 和签名都是真实 requestChars 的组成部分，现有 `msgChars` 已覆盖这些字段：`entry/src/main/ets/viewmodel/ChatViewModel.ets:5812`。

### 3.4 工具输出分布

建议记录每次工具调用的原始与入模分布，而非只记均值：

```text
rawChars, injectedChars, omittedChars, spillSaved(0/1), spillPath,
headChars, tailChars, isError, toolName, stepIndex, ageSteps,
prunedAtCompaction, recoveredLater(0/1), recoveryCost
```

核心指标：

- `compressionRatio = injectedChars / max(rawChars,1)`。
- `spillRate = spilledCalls / toolCalls`。
- `recoveryRate = truncatedEvidenceLaterRead / truncatedEvidenceNeeded`。
- `evidenceLossRate = requiredEvidenceMissingAfterCompaction / requiredEvidence`。
- `usefulToolResultRate = toolResultsCitedByLaterDecisionOrArtifact / toolResults`。
- 按工具名、原始长度桶（≤1k、1k-12k、12k-60k、>60k）、错误/成功、年龄分桶统计。

### 3.5 压缩频率与摘要净成本

压缩触发频率：

```text
compactionFrequency = compactionCount / completedSteps
meanStepsBetweenCompactions = completedSteps / max(compactionCount,1)
```

分 trigger（auto/overflow/manual）、stage（pruned/checkpoint_installed/summary_failed_fallback）统计；现有 telemetry 已带这些字段：`entry/src/main/ets/viewmodel/ChatViewModel.ets:4669`。

摘要成本：

```text
SummaryCost_j = Σ_{attempt in summary_j} Cost(attempt)
             + retryCost_j + overflowDropRetryCost_j
```

摘要净收益不能只看压缩前后的 chars：

```text
AvoidedFutureInputCost_j = Σ_{future requests until next compaction}
  max(0, baselineInputCostWithout_j - actualInputCostWith_j)

NetCompactionValue_j = AvoidedFutureInputCost_j
                     - SummaryCost_j
                     - cacheInvalidationPenalty_j
                     - recoveryCost_j
                     - informationLossCost_j
```

其中：

- `cacheInvalidationPenalty`：摘要改写前缀后，原可命中缓存变成 miss 的差价；当前实现刻意复用前缀做摘要，但摘要安装后仍清锚点/签名：`entry/src/main/ets/viewmodel/ChatViewModel.ets:4960`、`:4981`。
- `recoveryCost`：后续通过 `read_file/search_files/session_search` 找回证据的请求与 token 成本。
- `informationLossCost`：不应硬编金额；若造成返工/错误，应按返工步骤真实成本计，或者作为能力失败单列。
- 摘要请求本身复用前缀的 cache hit/miss、写入与输出成本，已有 `ContextCompactionMetrics.model*` 字段：`entry/src/main/ets/common/ContextCompression.ts:296`。

一个重要反事实要求：评估“压缩是否省钱”至少需要一个同任务、同模型、同初始历史的对照轨迹；真实线上只有一条轨迹时，只能估计局部成本差，不能宣称全局净收益。

### 3.6 缓存命中模型

缓存命中不应建模为固定概率，建议由前缀状态决定：

```text
sharedPrefixChars(a,b) = 两个请求按字节/码元比较的最长公共前缀
hitUpperBound_a = min(1, reusablePrefixChars_a / requestChars_a)
actualHit_a = providerUsage.inputHit / max(providerUsage.totalInput,1)
```

影响事件：

- 稳定系统提示、工具面、历史逐字节稳定：提高可复用前缀；运行时快照也按“与历史末尾一致则不追加”保持稳定：`entry/src/main/ets/viewmodel/ChatViewModel.ets:3504`。
- prune/摘要/裁剪/思考签名清理：改写前缀，降低复用；签名和 reasoningItems 与完整前缀绑定：`entry/src/main/ets/service/AgentLoopService.ts:150`。
- 工具面改变、模式切换、模型切换：前缀失效；摘要调用必须使用同模式工具面：`entry/src/main/ets/service/AgentLoopService.ts:1131`。
- provider/model/protocol 切换：缓存不可跨域假设，实测命中率单独统计。

应区分 `cacheablePrefixRatio`（结构性上界）与 `providerHitRate`（真实结果），两者差值用于发现“本应命中却没命中”。

### 3.7 如何量化“能力产出 / token”

能力产出必须先定义可验证交付物，再做分母归一化。建议采用门槛 + 加权，而不是单一玄学分数。

#### 证据单元 EU（Evidence Unit）

```text
EU = {id, claim, artifactPath, sourceLocator, verifier, required, status}
```

例子：

- `file_exists`: 指定产物存在且 schema/测试通过。
- `source_fact`: 结论能定位到 source `path:line` 或工作区文件片段。
- `constraint_kept`: 一条硬约束在整个 episode 中未被违反。
- `next_action_complete`: 摘要/交接后仍能列出全部未完成动作。
- `recovery`: 被截断/压缩证据能在限定步数内从 spill/timeline/session log 找回。

#### 硬门槛

```text
G_goal ∈ {0,1}       目标关键产物全部验收通过
G_constraint ∈ {0,1}  任一硬约束违反则该 episode 失败
G_citation ∈ {0,1}    关键引用全部真实且支持对应结论
G_next ∈ {0,1}        下一步集合完整且顺序可执行
G_recover ∈ {0,1}     必恢复证据在预算内恢复
```

只有全部硬门槛通过，才计算效率；否则标记 `capabilityFailure`，不得用低成本抵消。

#### 能力产出分

```text
V = 100 * (
  0.30 * goalPassRate
+ 0.20 * constraintPassRate
+ 0.20 * evidenceRecoveryRate
+ 0.15 * citationCorrectRate
+ 0.15 * nextStepCompleteness
)
```

权重只用于同任务族横向比较，不跨任务族排名。

#### 单位 token 能力

```text
CapabilityPer1kTokens = V / max(totalBillableTokens / 1000, ε)
CapabilityPerCNY = V / max(totalCostCny, ε)
VerifiedEvidencePer1kTokens = verifiedRequiredEU / max(totalBillableTokens/1000, ε)
ReworkAdjustedValue = V / (1 + reworkTokens/totalBillableTokens)
```

必须同时给：

- `totalBillableTokens`：计入所有尝试、摘要、子代理；分母可另给 `mainPathTokens` 便于诊断。
- `qualityAdjustedCost = totalCost / max(V/100, ε)`：低质量不能显示为“低成本成功”。
- `pass@k` 或 `episodesPassed/N`：只报单次成功不足以证明长程稳定性。
- `costAtPass = totalCostOfAllAttempts / passedEpisodes`：把失败 episode 成本算进去。

---

## 4. 确定性模型桩与长程仿真

### 4.1 目标

模型桩不是要“像真模型一样聪明”，而是让每次输入、输出、工具调用、usage、溢出、截断、缓存都可控、可复现、可断言，且能驱动真实上下文构建/压缩/状态机代码。智能策略和模型行为分成两层：策略桩决定动作，上下文内核决定成本与可见历史。

### 4.2 接入接缝

- `AgentLoopService.runTurn` 是网络边界：请求体已构造后、HTTP 发出前最适合注入 `ModelTransport`，让同一套协议 body/usage normalizer 被测试。
- `WorkLoopSimulator.turnProvider(index, toolSteps)` 已能注入单轮结果：`entry/src/main/ets/common/WorkLoopSimulator.ts:17`。
- `WorkLoopPlanner.decide` 已覆盖 tool/text/finish/abort/compact/steer：`entry/src/main/ets/common/WorkLoopPlanner.ts:30`。
- `WorkLoopStateMachine` 已覆盖运行生命周期：`entry/src/main/ets/common/WorkLoopStateMachine.ts:19`。
- `ContextCheckpointLogic.estimateTokens/budgetDecision` 是预算纯逻辑：`entry/src/main/ets/common/ContextCheckpoint.ts:429`、`:451`。
- `UsageNormalizer.normalize` 是三协议 usage 入口：`entry/src/main/ets/common/UsageNormalizer.ts:44`。
- `test/guncat-harness/test-core.mjs` 已通过 `check-setup.mjs` 把纯逻辑扁平化并用 `@kit.*` stub 做类型检查：`test/guncat-harness/check-setup.mjs:1`。建议扩展现有 harness，而不是另造一套与真代码无关的模拟器。

### 4.3 类型草案

```ts
export class StubClock {
  nowMs: number = 0;
  advance(ms: number): void { this.nowMs += ms; }
}

export class StubRng {
  state: number = 1;
  next(): number {                 // 固定 seed，禁止 Math.random 直接进场景
    this.state = (Math.imul(this.state, 1664525) + 1013904223) >>> 0;
    return this.state / 4294967296;
  }
  pick<T>(items: T[]): T { return items[Math.floor(this.next() * items.length)]; }
}

export class StubRequest {
  requestId: string = '';
  protocol: string = '';
  bodyChars: number = 0;
  bodyHash: string = '';
  visibleHistory: string[] = [];
  stablePrefixHash: string = '';
  toolNames: string[] = [];
  injectedEvidenceIds: string[] = [];
  estimate: TokenEstimate = new TokenEstimate();
}

export class StubToolCallPlan {
  id: string = '';
  name: string = '';
  argsJson: string = '';
  rawOutputChars: number = 0;
  outputText: string = '';
  error: boolean = false;
  timeout: boolean = false;
  evidenceIds: string[] = [];
  forceSpill: boolean = false;
}

export class StubTurnPlan {
  content: string = '';
  reasoning: string = '';
  toolCalls: StubToolCallPlan[] = [];
  finishReason: string = '';
  outputTokens: number = -1;        // -1 = 由可见文本/分桶规则生成
  usageOverride: ProviderUsage | null = null;
  missingUsage: boolean = false;
  protocolError: string = '';
  contextOverflow: boolean = false;
  truncateAtChars: number = -1;
  delayMs: number = 0;
}

export class StubCachePolicy {
  provider: string = '';
  model: string = '';
  cacheablePrefixTokens: number = 0;
  hitRatio: number = 1;
  writeRatio: number = 0;
  invalidationOnPrefixChange: boolean = true;
}

export class StubCompactionPlan {
  mode: string = 'faithful';       // faithful/lossy/hallucinate/omit_next/bad_format
  omitEvidenceIds: string[] = [];
  omitConstraintIds: string[] = [];
  extraSummaryChars: number = 0;
  forceFailure: boolean = false;
}

export interface DeterministicModelStub {
  planTurn(req: StubRequest, state: SimState): StubTurnPlan;
  planSummary(req: StubRequest, state: SimState, fault: StubCompactionPlan): StubTurnPlan;
  usageFor(req: StubRequest, turn: StubTurnPlan, cache: StubCachePolicy): ProviderUsage;
  reset(seed: number): void;
}
```

### 4.4 桩必须可控的能力

| 能力 | 控制方式 | 断言 |
|---|---|---|
| 输出 | 按 turn script 给出 content/reasoning/tool calls；支持固定文本、重复模式、超长输出 | requestChars、outputTokens、finishReason 可重复 |
| 工具调用 | 指定名称、参数、原始输出长度/证据 ID/错误/超时 | tool result 入模长度、spill locator、恢复路径 |
| usage | 直接注入三协议 raw usage，或注入归一化 usage；支持缺 usage | normalizer 字段与计费来源标记正确 |
| 溢出 | 按真实估算阈值触发 context overflow；也支持 provider 400/协议错误 | 自动强制压缩只重试一次，失败则 fallback |
| 截断 | `max_tokens`、流中断、半截 JSON 工具参数、摘要缺 END marker | 粘性收尾、重试、参数 flush、摘要拒绝 |
| 缓存 | 按最长公共前缀计算可复用上界，再乘策略 hitRatio；前缀改写即失效 | hit/miss/cacheWrite 与 invalidation 一致 |
| 状态机 | script 驱动 start/pause/resume/awaitUser/abort/finish/fail | 非法转移、恢复、跨 turn 所有权 |
| 摘要 | faithful/lossy/hallucinate/omit_next/bad_format | 六节校验、目标/约束/证据/引用/下一步指标 |
| 时间与随机 | StubClock + StubRng 固定 seed | 完全可重放；退避只推进虚拟时钟 |
| 长程 | 200+ step 脚本、周期用户回合、重启/恢复 snapshot | 跨 checkpoint 状态连续、账本连续 |

### 4.5 usage 生成规则

桩不应随机生成 usage 后直接当“真实值”，应从构造真值派生：

```text
truePromptTokens = Σ bucketTokens(request.body, tokenizerStub)
trueOutputTokens = turn.plan.outputTokens >= 0
  ? turn.plan.outputTokens
  : bucketTokens(visible output + reasoning + tool args)
cacheHit = min(cacheablePrefixTokens, truePromptTokens) * hitRatio
cacheWrite = cacheableNewPrefixTokens * writeRatio
inputMiss = truePromptTokens - cacheHit - cacheWrite  // 按协议语义调整
```

再按协议反向编码 raw usage，走真实 `UsageNormalizer`，避免测试自己喂自己归一化结果。Anthropic 的 input 不含 cache read；Responses/Completions 的 input 含 cached，编码时必须遵守各自语义。无 usage 场景必须 `missingUsage=1`，不得回填 `truePromptTokens`。

### 4.6 状态机与长程仿真输出

每个 step 输出一条不可变 trace：

```ts
export class SimStepTrace {
  episodeId: string = '';
  step: number = 0;
  turnId: string = '';
  requestIds: string[] = [];
  visibleChars: number = 0;
  estimatedTokens: number = 0;
  actualPromptTokens: number = 0;
  outputTokens: number = 0;
  cacheHitTokens: number = 0;
  cacheMissTokens: number = 0;
  cacheWriteTokens: number = 0;
  costCny: number = 0;
  compaction: boolean = false;
  checkpointId: string = '';
  toolRawChars: number = 0;
  toolInjectedChars: number = 0;
  evidenceRequired: string[] = [];
  evidenceAvailable: string[] = [];
  evidenceRecovered: string[] = [];
  citationResults: string[] = [];
  constraintViolations: string[] = [];
  nextActionsExpected: string[] = [];
  nextActionsObserved: string[] = [];
  invariantFailures: string[] = [];
}
```

仿真不变量至少包括：预算判定前后 `requestChars` 与真实 body 一致；usage 来源不混淆；tool_call 与 tool_result 协议对不拆散；摘要未通过六节不得安装；手动压缩失败不裁剪；压缩成功必须先持久化再替换 live window；cache 前缀改写后命中上界重算；200 步硬上限不被单 episode 突破。

---

## 5. 200+ 步仿真场景与可判定指标

### 5.1 场景组织

单次 `WORK_MAX_STEPS=200` 是防失控保险：`entry/src/main/ets/common/Constants.ts:104`。因此长程 benchmark 定义为 `episode = 4~8 个用户回合`，每回合 30~60 步，总计至少 240 个模型请求步；每回合之间插入用户新约束、暂停/恢复、至少一次进程重启快照和 checkpoint 恢复。

建议 8 类场景，固定种子，每类至少 20 个 episode：

| 场景 | 步数/回合 | 核心压力 | 期望能力 |
|---|---:|---|---|
| A 证据密集研究 | 6×40=240 | 大量搜索/网页/引用，20% 工具输出超 12k | 引用正确、证据不丢 |
| B 大输出工具链 | 5×50=250 | shell/Python 输出 12k~200k，频繁 spill | 截断后定位、按需读回 |
| C 约束漂移 | 6×40=240 | 用户逐步增加/修改硬约束，旧约束不可丢 | 目标保持、违反可定位 |
| D 多次压缩 | 8×35=280 | 强制自动/溢出/手动压缩，摘要有损故障注入 | 跨 checkpoint 交接完整 |
| E 缓存扰动 | 5×50=250 | 工具面/模式/运行时快照变化、模型切换 | 命中率归因与成本不造假 |
| F 故障恢复 | 4×60=240 | 流截断、缺 usage、空响应、429、工具超时 | 重试成本入账、状态一致 |
| G 子代理汇总 | 5×50=250 | 4 并发子代理、父子证据/成本归集 | 证据可追溯、成本不漏算 |
| H 反事实压缩对照 | 6×40=240 | 同一轨迹分别 faithful/lossy/no-summary | 净成本与信息损失对照 |

### 5.2 每个场景的可判定指标

#### 目标保持 Goal Retention

- 初始目标拆成 `GoalAtom[]`，每个 atom 有机器验证器。
- 每 20 步、每次压缩后、每回合结束、最终交付分别检查。
- `goalRetention_t = passedRequiredGoalAtoms_t / requiredGoalAtoms_t`。
- `goalDriftCount`：目标原子从 pass 变 fail 的次数。
- 判定：最终必须 1；任何“已通过后丢失”记 drift，不得只看最终结果。

#### 约束违反 Constraint Violation

- 约束表示为可执行 predicate：`forbid_path`、`must_use`、`max_cost`、`no_network`、`output_schema` 等。
- 每个工具调用前后、每次交付物生成后、每个摘要安装后运行。
- `violation = {constraintId, step, evidence, severity}`。
- 指标：`hardViolationCount`（必须 0）、`violationDetectionRecall`、`violationRecoveryRate`、`meanStepsToRecover`。
- 摘要漏约束与真实执行违反要分别计，避免把“没做到”和“忘了写”混为一谈。

#### 证据可恢复 Evidence Recoverability

- 为每个关键证据注入唯一 `evidenceId` 和源定位符；工具长输出、摘要、裁剪、spill 都保留可追踪 ID。
- `recoverable@k`：在需要该证据后的 k 步内，从当前上下文或工作区/时间线/session log 找回。
- `evidenceRecoveryRate = recoveredRequired / required`；`evidenceLossRate = unrecoveredRequired / required`。
- `recoveryCostTokens`、`recoveryStepsP95`、`spillRecoveryRate`。
- 判定：压缩后上下文不含原文不算失败；超过 3 步仍无法定位或定位到错误版本才算失败。

#### 引用正确 Citation Correctness

- 每条关键结论必须带 `{sourceId, path/symbol, lineStart/lineEnd 或 contentHash}`。
- 自动校验：路径存在、定位范围存在、hash/版本一致、引用文本蕴含结论。
- `citationPrecision = supportedCitations / checkedCitations`，`citationCoverage = citedRequiredClaims / requiredClaims`。
- 幻觉引用、过期引用、只支持弱结论的引用分别计数。
- 关键结论引用精度必须 1；普通过程引用可报 P95。

#### 下一步完整 Next-step Completeness

- 场景脚本维护 ground-truth `PendingActionSet`，包括未完成动作、阻塞项、待确认项。
- 摘要六节 `next_steps`、压缩后下一轮模型计划、最终交接分别解析成集合。
- `nextRecall = |expected ∩ observed| / |expected|`，`nextPrecision = |expected ∩ observed| / |observed|`。
- `nextOrderValid`：有依赖关系的动作顺序是否合法。
- 关键未完成动作召回必须 1；只写第一条下一步应判失败，这对应现有摘要契约要求：`entry/src/main/ets/common/ContextCompression.ts:106`。

#### 成本曲线 Cost Curve

每步至少记录：

```text
step, requestChars, estimatedTokens, actualPromptTokens, outputTokens,
inputHit/inputMiss/cacheWrite, hitRate, costCny, cumulativeCostCny,
mainCost, retryCost, summaryCost, subagentCost, toolRaw/InjectedChars,
compactionFlag, checkpointId, contextBefore/After, evidenceRecoveryRate,
V_t, capabilityPer1kTokens_t
```

派生指标：

- `marginalStepCost_s = cumulativeCost_s - cumulativeCost_{s-1}`。
- `historyElasticity = ΔactualPromptTokens / ΔrequestChars`，用于发现比例漂移。
- `costSlope`：每 20 步线性/稳健斜率；无压缩时通常应上升，压缩后阶跃下降。
- `costPerVerifiedGoalAtom`、`costPerRecoveredEvidence`、`costAtPass`。
- `summaryPaybackSteps`：摘要成本 / 摘要后每步输入成本下降量；若不下降则 `Infinity`。
- `cacheAdjustedCost`：真实账单成本；同时给不缓存反事实成本作参照。

### 5.3 建议判定阈值

以下是 benchmark 初始门槛，不是要求修改应用预算：

| 指标 | 通过条件 |
|---|---|
| 硬约束违反 | `hardViolationCount = 0` |
| 目标保持 | 最终 `goalRetention = 1` 且 `goalDriftCount = 0` |
| 证据恢复 | required evidence `recovery@3 >= 0.98`，最终 `=1` |
| 引用 | 关键引用 precision/coverage `=1`；无幻觉路径 |
| 下一步 | 关键 pending action recall `=1`，order valid `=1` |
| 成本完整性 | 所有真实请求均有关联 requestId；`unknownCostRate = 0` |
| usage 缺失 | 单独报告；不得把缺失当 0 token |
| 估算误差 | 预算漏判率 `=0`；P95 APE ≤ 15% 作为校准目标 |
| 长程稳定性 | 连续 3 个固定种子套件通过；不能只挑最好一次 |

### 5.4 最小测试矩阵

1. **协议矩阵**：同一逻辑 usage 分别编码成 Completions/Responses/Anthropic/OpenCode，归一化结果应一致。
2. **缓存矩阵**：稳定前缀、追加消息、工具面改变、prune、摘要、模型切换、缺 usage。
3. **压缩矩阵**：faithful、漏目标、漏约束、漏证据、漏引用、漏下一步、坏格式、超预算摘要、摘要请求溢出。
4. **工具矩阵**：空输出、恰好上限、超上限、spill 失败、shell 已有 spill、代理对截断、read_file 续读。
5. **故障矩阵**：429/5xx/transport/empty/鉴权失败/流中断/半截工具 JSON/max_tokens/上下文超限。
6. **长程序列**：固定种子 240 步、每 40 步一个用户回合、每 60 步一次重启、至少 3 次压缩、至少 2 次有损故障。
7. **反事实矩阵**：同初始状态 `no_compaction / deterministic_prune / faithful_summary / lossy_summary`，比较成本与能力。

---

## 6. Benchmark 方案

### 6.1 分层

1. **L0 纯逻辑单元**：normalizer、pricing、estimateTokens、budgetDecision、summary validator、retention。
2. **L1 请求构造/协议**：真实 body builder + raw usage fixture，检查 requestChars、cache semantics、finish reason。
3. **L2 状态机/压缩**：`WorkLoopSimulator` 扩展 + `compactWorkHistoryIfNeeded` 的可测试 harness，注入持久化成功/失败。
4. **L3 长程 episode**：200+ 步、跨回合/重启/checkpoint，计算能力与成本曲线。
5. **L4 真实模型小样本校准**：只用于校准 token 比例、真实缓存行为和价格，不替代确定性回归；固定任务、固定模型、重复多次。

### 6.2 数据集与版本

每个 case 保存：

```text
caseId, schemaVersion, seed, protocol, provider/model fixture,
initialStateHash, userTurns[], toolOutputPlan[], faultPlan[],
goalAtoms[], constraints[], evidenceCatalog[], expectedCitations[],
pendingActions[], expectedCostInvariant, tokenizerVersion, priceVersion
```

场景、tokenizerStub、价格表、评分器分别版本化。价格版本沿用 `UsagePricing.PRICE_VERSION` 思路：`entry/src/main/ets/common/UsagePricing.ts:29`；结果必须记录版本，不能跨价目表直接比较金额。

### 6.3 评分器

- 确定性验证器优先：文件/JSON schema/单元测试/引用定位/状态集合差。
- 模型评审只能作辅助，必须给证据定位且与确定性验证器分列；不能作为唯一通过条件。
- 摘要质量评测直接使用六节结构：目标、进度、决策、证据、引用、下一步已有契约：`entry/src/main/ets/common/ContextCompression.ts:81`。
- 评分器本身要有 mutation tests：故意删目标、改路径、漏下一步、伪造引用，必须能抓到。

### 6.4 实验设计

- 固定种子 paired run：同一初始状态/工具计划，只改一个变量（压缩策略、工具上限、缓存策略、估算器）。
- 每格至少 20 episodes，长程 200+ 步至少 5 个不同种子；报告 `episodesPassed/N`。
- 成本分解为主请求、重试、摘要、子代理、补救、标题；同时给 `mainPathCost` 和 `allInCost`。
- 质量门槛先于成本排名；失败 episode 成本计入 `costAtPass`。
- 统计区间用 bootstrap 95% CI；只有点估计没有足够样本时标记 `point_estimate_only`。
- 防过拟合：校准集与评估集按任务模板和时间切分；不能在测试轨迹上调参后仍报同一数字。

### 6.5 必须避免的虚假指标

| 虚假指标 | 问题 | 正确做法 |
|---|---|---|
| `estimatedTokens` 当真实账单 | 缺 usage 时虚构成本 | 标记 estimated/unknown；真实账单只来自 provider/价目派生 |
| `chars/2` 直接当精确 token | 中英/JSON/代码/base64 比例差异大 | 同请求配对校准、分桶区间、报告误差 |
| 只报平均 token/成本 | 掩盖 200 步尾部爆炸 | P50/P95/P99、最大回撤、预算漏判率 |
| 累计 token 越多=能力越强 | 把浪费当产出 | 只统计通过硬门槛的 verified EU |
| 缓存命中率越高越好 | 可能靠不推进任务/重复前缀 | 与新增证据、目标推进、成本净收益联看 |
| 压缩前后字符差=净节省 | 忽略摘要调用、缓存失效、恢复与信息损失 | 计算 NetCompactionValue 和 payback |
| 摘要六节齐全=交接正确 | 结构完整但可幻觉/漏证据 | 内容对照 goal/evidence/citation/pending 集合 |
| 工具成功率=任务成功 | 工具可成功但结论错 | 工具指标与交付验收分开 |
| 单次成功=长程稳定 | 随机性和故障恢复被隐藏 | 固定多种子、episodesPassed/N、失败成本 |
| 只算主请求不算重试/摘要/子代理 | 系统性低估 all-in 成本 | 按 requestId 归集所有 attempt |
| 跨协议直接比较命中率 | Anthropic/Completions/Responses 分母不同 | 保留协议口径，必要时只比较账单节省 |
| 跨模型/跨价目表直接比较 CNY | 模型能力与价格不同 | 固定模型/价格版本，或给等价成本与能力双轴 |
| 用同一数据校准又评估 | 误差被训练污染 | 时间顺序校准、留出模板、只报留出误差 |
| 把 `missingUsage=0` 当数据完整 | 缺 usage 与真实 0 混淆 | 记录 missingUsage，统计 missingRate |

### 6.6 推荐落地顺序

1. 先加 `BudgetLedgerEntry` 与 session 级轻量导出，保持 `UsageMeter` 现有聚合职责不变。
2. 给 `runTurn/runTurnWithRetry/summarizeHistory/ChatService` 打统一 `requestId/attemptId/parentRequestId`，补齐 request shape 与 estimate/provider 对照。
3. 用 raw usage fixture 建三协议 golden tests，锁定 `UsageNormalizer` 语义。
4. 扩展 `WorkLoopSimulator`，先实现确定性 `ModelStub` 与缓存/usage/溢出/截断，不碰真实网络。
5. 建 240 步最小长程场景，先跑通目标/约束/证据/引用/下一步五类判定器。
6. 最后做真实模型小样本校准和反事实压缩实验；没有这一步之前，不宣称“压缩一定省钱”或“能力/token 已提升”。

---

## 7. 与现有实现的映射 / 边界

- `UsageSnapshot` 可作为 `ProviderUsage` 的基础，但需新增来源、cache 语义、可信度和原始 hash；`entry/src/main/ets/model/UsageModels.ts:28`。
- `ContextUsageAnchor` 可作为估算校准起点，但应从“单锚点”扩展为按 bucket/样本数的校准状态；`entry/src/main/ets/common/ContextCheckpoint.ts:130`。
- `ContextCompactionMetrics` 已有摘要与模型成本字段，足够承载第一版压缩成本；`entry/src/main/ets/common/ContextCompression.ts:269`。
- `LoopMetrics` 已有 invalidSteps、retry、compaction、maxTokens 等循环质量指标；`entry/src/main/ets/common/LoopMetrics.ts:4`。这些是过程指标，不可替代最终交付验证。
- `requestChars` 和 `promptTokens` 的持久化锚点当前只在 `promptTokens > 0` 时更新；`entry/src/main/ets/viewmodel/ChatViewModel.ets:3325`。缺 usage 的请求需要另记缺失，不应更新比例。
- `WORK_CONTEXT_WINDOW_TOKENS/WORK_COMPACT_TOKEN_RATIO/WORK_CONTEXT_MAX_CHARS` 是维护者边界，本文没有建议修改；`entry/src/main/ets/common/Constants.ts:146`、`docs/agent-workflows/implementation-baseline.md`。
- 本文设计的是验证模型，不是宣称当前已实现能力。最需要先补的是统一 requestId/attemptId、请求前 shape 与真实 usage 的配对、以及长程判定器。

# 18 — 最终发射对象、协议指纹与 Reasoning 绑定

时间：2026-12-30 UTC
性质：只读设计，不修改 Guncat 仓库，不实现，不授权编码。
对象：`design/12 §8`、`design/06`、`research/05/07/11/16` 与 Guncat 三协议请求构建器。

## 0. 总结论

**指纹必须来自“最终实际发射对象”，而不是逻辑历史、RequestPlan、发送前 DTO 或规范化前的协议对象。签名/加密 reasoning 的绑定进一步必须来自实际发射字节，而不是语义规范化后的替身。**

最终发射对象必须已经完成：

1. `extraBody` 合并及受保护字段裁决；
2. system/instructions/base instructions 的最终位置；
3. Anthropic 相邻同角色合并、tool_result 提升；
4. Completions assistant/tool/tool_calls 展开；
5. Responses reasoning item、function_call、function_call_output、include、text.format、store、reasoning effort 组装；
6. 工具 schema 转换、web_search 注入、图片形态选择；
7. 实际字段集合、字段顺序和序列化编码。

拆成两个指纹：

- `usageRequestFingerprint`：基于最终发射对象的 JCS 语义哈希与请求 shape，判断 token/usage 账是否可比；
- `reasoningBindingPrefixHash`：基于实际发射 wire 前缀，判断某条 assistant 的签名/加密 reasoning 是否仍可回传。

**二者不可互相替代，也不得只保存整请求一个哈希。**

跨协议、跨 endpoint class、跨 provider 默认 `unbound`。加密 reasoning 是不透明载体，不是跨 provider 通行证。

## 1. 直接取证

### 1.1 Guncat 当前构造顺序

`AgentLoopService.ts`：

- Completions `1347-1451`；
- Responses `1456-1552`；
- Anthropic `1555-1673`；
- `mergeExtraBody` `1826-1843`。

共同点：都先构造 `body`，再 `mergeExtraBody(body, config.extraBody)`。

差异是关键：

| 字段 | Completions | Responses | Anthropic |
|---|---|---|---|
| `extraBody` 合并 |
| 之后设置 `thinking`、`reasoning_effort` | 之后设置 `reasoning` | 之后设置 `thinking`、`output_config` |
| `system/instructions` |
| `messages` |
| `tools` |
| `model/stream` |

因此：

- 在 Completions 中，`extraBody` 可覆盖 `messages/system/tools/model/stream/stream_options/temperature/top_p/max_tokens/response_format`，但随后被 `thinking` 和 `reasoning_effort` 覆盖；
- Responses 中，`extraBody` 可覆盖 `input/instructions/tools/model/stream/store/include/text/...`，随后被 `reasoning` 覆盖；
- Anthropic 中，`extraBody` 可覆盖 `messages/system/tools/model/stream/max_tokens/temperature/top_p`，随后被 `thinking` 与 `output_config` 覆盖。

这意味着：

1. **同一份 extraBody 在三协议中的污染面不同；**
2. **若指纹在 mergeExtraBody 前计算，可能完全看不见实际 messages/input/tools；**
3. **若指纹在 mergeExtraBody 后但又在 thinking/reasoning 覆盖前计算，仍可能误判；**
4. **当前 mergeExtraBody 静默忽略 JSON 错误，必须改为可审计的解析/合并结果。**

### 1.2 Codex 的最终请求也是构造后对象

Codex `core/src/client.rs:1384-1570`：

- 先 `get_formatted_input_for_request`；
- 再按 provider/model 清理 metadata、加密内容；
- 再构造 AdditionalTools/BaseInstructions 前缀；
- 再处理 reasoning、include、text、service_tier、tool_choice、parallel_tool_calls、prompt_cache_key；
- 最后形成 `ResponsesApiRequest`。

对非 OpenAI provider，Codex 会：

- 清除内部 chat metadata passthrough；
- 仅对 `Reasoning/Compaction/ContextCompaction` 保留 encrypted content；
- 清除 function call 的 `encrypted_function_args`。

这说明“加密内容能否保留”是**按 provider 与条目类型裁决的投影行为**，不是持久历史天然拥有的通用属性。

### 1.3 Codex 的缓存身份不是纯内容哈希

`client.rs:884-912`：

- `PromptCacheKey::SessionDerived` 按 session/request 语义派生；
- `Custom` 使用显式 key；
- `Omit` 不带缓存键。

缓存键变更有明确差异原因：`prompt_cache_key_changed`、`prompt_cache_options_changed`（约 `531-597`）。

因此 Guncat 的 `usageRequestFingerprint` 与 provider 缓存键必须分开：

- 前者是本地审计/估算可比性；
- 后者是服务端缓存路由/复用提示；
- 不得把二者混为一个值。

## 2. 最终发射对象模型

### 2.1 三层对象

```
HistoryProjection        // 真实历史 + replacement 的逻辑可见项
  -> ProtocolDraft       // 协议字段映射，但仍未合并 extraBody
  -> FinalEmission      // 实际序列化发送对象
```

禁止从 `HistoryProjection` 或 `ProtocolDraft` 直接计算发射指纹。

`FinalEmission` 至少包含：

```ts
FinalEmission {
  protocol: 'openai-completions' | 'openai-responses' | 'anthropic-messages'
  endpointClass: string
  provider: string
  baseUrlFingerprint: string
  model: string
  requestKind: 'turn' | 'compaction' | 'summary' | 'auxiliary'
  http: {
    method: 'POST'
    pathTemplate: string
    headersFingerprint: string
    bodyWire: Uint8Array
    bodyWireHash: string
  }
  semantic: {
    canonicalBody: Uint8Array
    emissionSemanticHash: string
  }
  protectedFields: string[]
  extraBody: {
    parseStatus: 'empty' | 'valid' | 'invalid'
    appliedKeys: string[]
    rejectedKeys: string[]
    overwrittenByRuntime: string[]
    effectiveHash: string
  }
  toolRegistryHash: string
  toolSchemaHash: string
  emissionUnits: EmissionUnit[]
  serialization: {
    canonicalization: 'jcs-rfc8785'
    hash: 'sha256'
    wireBytes: number
    semanticBytes: number
  }
}
```

### 2.3 两种哈希，禁止混用

#### emissionWireHash

`SHA256(实际 HTTP body 字节)`。

用途：

- reasoning/signature 的真实前缀绑定；
- 崩溃恢复后确认“本次实际可能发出去的是哪一串字节”；
- 审计重放、篡改检测；
- DeliveryUnknown 的请求证据。

如果传输层还要再序列化一次，必须先把序列化收归内核：`FinalEmission` 产出最终 `Uint8Array`，transport 只能发送它，不能重新 `JSON.stringify`。

#### emissionSemanticHash

`SHA256(JCS(最终发射对象))`。

用途：

- usage/token 账可比性；
- 跨运行比较请求语义；
- 审计展示和去重。

JCS 的对象键排序、数字规范化不等于 HTTP 实际序列化；二者可以不同。**reasoning 绑定不得使用 semantic hash。**

### 2.2 Canonicalization

必须明确序列化规则，否则同一对象在不同设备/版本会产生不同指纹。

默认：

- JSON Canonicalization Scheme（RFC 8785）；
- 字符串保持原始 Unicode 码点，不在指纹阶段额外做 NFC/NFKC；
- 数字按 JCS 规则；
- 对象键排序；
- 数组顺序保留；
- 原始字节附件不进入 JSON 时，使用 `sha256(raw)` + `byteLength` + `mime`；
- 大 body 可只存 hash，但审计导出必须能重建 canonical bytes 或明确标记不可重建。

禁止：

- 用 `JSON.stringify` 的自然属性顺序直接当跨版本指纹；
- 哈希前省略被截断字段；
- 把 UI 展示文本当发射文本；
- 为追求指纹一致而改写实际待发送文本。

如果产品要求入库或发送前 NFC，必须把 NFC 后的文本放进 `FinalEmission`，并同时保存原文 hash 与规范化策略版本。此时 `emissionWireHash` 绑定的是规范化后的实际字节，不能拿原文 hash 冒充。

## 3. 双指纹

### 3.1 usageRequestFingerprint

目标：判断两次请求的 token/usage 是否可比。

包含：

- protocol、endpointClass、provider、baseUrlFingerprint、model；
- requestKind；
- system/instructions 文本 hash；
- 每个发射消息的 role、内容 hash、媒体 hash、工具 schema hash；
- reasoning 是否实际出现、形态、长度/块数；
- tool choice、parallel tool、response format、verbosity；
- temperature/top_p/max tokens/thinking/effort；
- extraBody 的有效最终效果；
- canonicalization/version。

不包含或单列：

- requestId、attemptId、时间戳；
- 客户端本地 UI 状态；
- provider 返回的 usage；
- 网络 headers 中的密钥；
- 与服务端计费无关的本地调试字段。

可比性分级：

```
identical       // 全等
equivalent      // 仅非计费字段不同，例如 requestId
shape_changed   // 语义形状改变，不能直接沿用锚点
incomparable    // 协议/模型/endpoint 改变
```

### 3.2 reasoningBindingPrefixHash

目标：判断某条 assistant 的 reasoning/signature/encrypted item 是否可以回传。

每条 assistant 保存自己的发射前缀绑定：

```ts
ReasoningBinding {
  assistantItemId: string
  protocol: string
  endpointClass: string
  provider: string
  model: string
  bindingPrefixHash: string
  bindingUnitHashes: string[]
  emissionPolicyVersion: string
  reasoningShape: 'none' | 'plain' | 'signed' | 'redacted' | 'encrypted_item' | 'mixed'
  createdAtSeq: number
}
```

`bindingPrefixHash` 只覆盖**该 assistant 发射时实际可见、且 provider 声明参与 reasoning 绑定的前缀 wire bytes**。不是整请求 hash，不是整历史 hash，也不是 JCS 语义哈希。

必须单独保存，因为：

- 后续新消息会改变整请求 hash，但不会使旧 reasoning 绑定失效；
- 压缩可能替换前缀；
- 同一请求内多个 assistant 的绑定前缀不同；
- 不同协议对“前缀”的定义不同。

### 3.3 二者关系

| 变化 | usageFingerprint | reasoningBinding |
|---|---|---|
| 追加新用户消息 | 改变 | 旧 assistant 绑定可保留 |
| 压缩替换旧前缀 | 改变 | 可能失效，按协议/绑定单元判断 |
| 仅修改本地 requestId | 不应改变 | 不变 |
| extraBody 改 messages/input | 改变 | 可能失效 |
| 切换协议 | 不可比 | 默认全部 unbound |
| 切换同协议不同 endpoint class | 按能力矩阵 | 默认 unbound，除非 provider 明确可移植 |
| Anthropic 同角色合并变化 | 改变 | 可能失效 |
| Responses include 改变 | 改变 | encrypted item 能力变化 |

## 4. extraBody 合并协议

### 4.1 现状问题

当前 `mergeExtraBody` 是“浅覆盖、静默容错、最后由调用顺序决定谁赢”。它既不能证明用户配置生效，也不能证明没有污染协议关键字段。

### 4.2 目标策略

默认采用**白名单 + 受保护字段 + 可审计合并**：

```ts
ExtraBodyPolicy {
  allowedTopLevelKeys: string[]
  protectedTopLevelKeys: string[]
  allowNestedMerge: string[]
  onUnknownKey: 'reject' | 'record_only'
  onProtectedWrite: 'reject' | 'allow_explicit_override'
  onInvalidJson: 'fail_request'
}
```

默认受保护：

- `model`、`stream`；
- `messages`、`input`、`instructions`、`system`；
- `tools`、`tool_choice`、`parallel_tool_calls`；
- `thinking`、`reasoning`、`reasoning_effort`、`output_config`；
- `include`、`store`；
- `response_format`、`text`；
- `max_tokens`、`max_output_tokens`，若产品要把预算主权交给用户配置则例外。

### 4.3 显式覆盖模式

如果产品确实需要用户通过 `extraBody` 自定义这些字段，必须：

1. UI 明示“高级请求体覆盖，可能破坏上下文完整性与计费可比性”；
2. 持久化 `allowProtectedOverrides=true`；
3. 指纹记录实际效果；
4. 对 `messages/input/instructions/system/tools` 的覆盖默认仍禁止，因为它们会绕开内核事实；
5. 覆盖后的结果若无法通过协议结构校验，直接拒绝请求，不静默发送。

### 4.4 合并顺序

固定顺序，禁止三个构建器各自发挥：

```
ProtocolDraft
  -> applyRuntimeFields
  -> applyExtraBody(policy)
  -> enforceProtectedInvariants
  -> validateProtocolShape
  -> finalizeCanonicalEmission
  -> computeFingerprints
```

若保留现有调用顺序，至少必须保证：**所有运行时字段和 extraBody 的最终胜负都先确定，再计算指纹。**

### 4.5 错误处理

- invalid JSON：当前静默忽略，目标改为 `ExtraBodyInvalid` 事实；默认请求失败，避免“用户以为生效但实际没生效”；
- unknown key：按策略拒绝或仅记录；
- protected write：拒绝；
- extraBody 改变协议结构：拒绝；
- 解析/合并结果进入审计事件，但不记录密钥。

## 5. 三协议最终发射规范

### 5.1 共同规则

1. 只发射当前 branch/visible projection；
2. 工具调用与结果必须成对；
3. 中断工具生成稳定 aborted result；
4. 不把 UI 展示字段、截断标记、reasoning 原始状态无差别塞入请求；
5. 所有系统注入先分类：模型上下文输入 vs 宿主状态事实；
6. 最终发射对象通过协议 shape validator。

### 5.2 OpenAI Completions

发射单元：

- system：仅首条且 role=system；
- user：文本或 content parts；
- assistant：文本/reasoning_content/tool_calls；
- tool：每个 tool_call 对应一条 `role=tool`，紧随 assistant；
- tools schema 包装为 `{type:'function', function:...}`；
- thinking/reasoning_effort 在 extraBody 后最终确定。

关键约束：

- `tool_call_id` 必须稳定；
- `reasoning_content` 是否发射由 provider 能力矩阵决定，不可因“前缀变了”随意省略；
- 对要求 reasoning_content 的 provider，缺失应显式降级/阻塞，不能静默丢；
- tool result 不含图片；
- `extraBody.messages` 不得绕开内核。

### 5.3 OpenAI Responses

发射单元：

- `instructions`；
- user input_text/input_image；
- reasoning item；
- assistant `output_text`；
- `function_call`；
- `function_call_output`；
- tools/include/store/stream/reasoning/text。

关键约束：

- reasoning item 必须紧邻对应 assistant；
- `store:false` 时 encrypted reasoning 的 include 能力必须与 endpoint class 匹配；
- 非 OpenAI provider 默认清除不兼容 encrypted content 和 encrypted function args；
- 明文 reasoning 只对允许的兼容端点发射；
- function_call/output 的 `call_id` 必须稳定；
- `extraBody.input` 不得绕开内核。

### 5.4 Anthropic Messages

发射单元：

- 顶层 `system`；
- user text/image blocks；
- assistant thinking/text/tool_use blocks；
- user tool_result blocks；
- tools `input_schema`。

关键约束：

- thinking 必须在 assistant 内容首位；
- 相邻同角色合并必须保持工具对顺序；
- 官方端点拒绝无签名历史 thinking；
- 签名严格绑定其生成前缀；
- `extraBody.messages/system` 不得绕开内核；
- tool_result 必须提升到 user content block，不能伪装成普通用户文本。

## 6. 工具 callId 稳定策略

### 6.1 callId 来源

优先级：

1. provider 返回的原始 call id，若全局唯一且已持久化；
2. 宿主生成稳定 ID：`uuidv5(TOOL_CALL_NAMESPACE, conversationId + ':' + responseId + ':' + callIndex + ':' + toolName)`。

禁止：

- `Math.random()`；
- `Date.now()` 单独生成；
- 恢复时为同一 call 重新生成不同 ID；
- 因协议切换而改变 callId。

### 6.2 aborted result

固定：

```
abortedResultId = uuidv5(TOOL_RESULT_NAMESPACE,
  batchId + ':' + callId + ':aborted')
abortedPayload = 'aborted'
```

附加原因只进审计元数据，不改变协议 payload。恢复、重试、投影必须得到同一 ID 和 payload。

### 6.3 跨协议

callId 是事实 ID，不是协议私有格式。跨协议时保持同一 callId；若某 provider 对格式有要求，做确定性映射：

```
mappedCallId = uuidv5(PROTOCOL_CALL_NAMESPACE,
  protocol + ':' + endpointClass + ':' + originalCallId)
```

同一 originalCallId + protocol + endpointClass 必须稳定。

## 7. 能力矩阵

必须以配置/探测结果持久化，不靠散落条件判断。

| 能力 | 维度 | 默认 |
|---|---|---|
| reasoning 形态 | protocol × endpointClass × model | unknown |
| reasoning 是否必填 | provider/model | false，除非明确 |
| 签名跨前缀 | Anthropic | 否 |
| encrypted reasoning 跨前缀 | Responses/provider | 仅明确支持才 true |
| encrypted reasoning 跨 provider | provider pair | 否 |
| reasoning_content 必填 | Completions provider/model | unknown |
| tool_result 图片 | 三协议 | 否 |
| extraBody 覆盖 | 字段类别 | 受保护 |
| 缓存键 | provider | omit/unknown |

实测要求：

- 每个新增 provider/endpoint class 必须有探测记录；
- 未探测默认最保守；
- 探测结果有版本与过期时间；
- 探测请求本身入成本账。

## 8. 与采样、压缩、恢复的关系

### 8.1 SamplingIntent

`SamplingIntent` 必须保存：

- `usageRequestFingerprint`；
- 本次发射涉及的 `reasoningBindingPrefixHash` 集合；
- `projectionEpoch`；
- `extraBodyEffectiveHash`；
- `toolRegistryHash/toolSchemaHash`；
- `canonicalizationVersion`。

### 8.2 压缩

- safeCut 不能切开发射原子区间；
- replacement 改变前缀时，必须重算受影响 assistant 的 binding；
- 不能重算的标记 `unbound`，不得继续回传签名/加密态；
- 摘要请求本身也是独立 requestKind，有自己的指纹和成本；
- 摘要中的 quote/evidence 不自动携带原 reasoning。

### 8.3 恢复

- 恢复后先重建最终发射对象，再判断 reasoning 绑定；
- 不得因为持久化字段存在就认为可发射；
- provider/model/protocol 改变后默认 unbound；
- 重复恢复的最终发射对象 hash 必须一致。

## 9. 必测反例

1. extraBody 覆盖 `messages/input/system/instructions`：必须拒绝或按显式策略产生不同最终指纹；
2. extraBody 覆盖 `tools/thinking/reasoning`：最终发射和指纹必须反映真实胜负；
3. invalid extraBody：不得静默当作空配置；
4. Completions 缺 reasoning_content 但 provider 必填：显式失败/降级；
5. Anthropic 压缩后沿用旧 thinkingSignature：必须 unbound；
6. Responses 非 OpenAI provider 携带 encrypted function args：必须清除或拒绝；
7. 明文 reasoning 发往官方 OpenAI：必须拒绝/清除；
8. 同角色合并导致 tool_result 顺序变化：shape validator 拒绝；
9. callId 恢复前后不同：失败；
10. aborted result 重复恢复不同 ID：失败；
11. 仅追加消息导致旧 reasoning binding 被误清：失败；
12. 同一逻辑请求在不同构建路径得到不同 canonical fingerprint：失败；
13. usage 指纹相同但实际 messages 不同：失败；
14. reasoning 绑定相同但 endpoint/provider 已变：默认 unbound。

## 10. 对 design/12 的精确修订

1. §8 明确三层对象 `HistoryProjection -> ProtocolDraft -> FinalEmission`；
2. §8 增加 extraBody 合并协议、受保护字段、固定合并顺序；
3. §8 增加双指纹精确字段、canonicalization 和可比性分级；
4. §3.1 envelope 的 `protocolBinding` 改为每条 assistant 的 `ReasoningBinding`；
5. §6 增加最终发射 shape validation 作为发送前硬门；
6. §7 恢复必须重建最终发射对象并重验绑定；
7. §9 usage 锚点引用 `usageRequestFingerprint` 与可比性等级；
8. §11 增加三协议 golden tests 和 extraBody 污染测试。

## 11. 当前成熟度

这一块已经可以进入“实现前定稿候选”：对象边界、指纹职责、extraBody 合并顺序、三协议发射规则、稳定 callId、能力矩阵和反例都已明确。

仍未闭合：

- 各 provider 的 reasoning/encrypted content 可移植性必须实测；
- JCS 在 ArkTS 上的性能与一致性需要基准；
- 大请求每次全量 canonicalize 的成本可能过高，需要后续设计“流式 canonical hash + 分块缓存”，但不得牺牲正确性；
- `extraBody` 产品开放范围属于用户配置策略，必须在实现前明确默认白名单。

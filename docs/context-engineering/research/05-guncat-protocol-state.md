# Guncat 三协议请求与推理状态审计

时间：2026-12-30 UTC
性质：只读取证。范围覆盖 AgentLoopService 三协议请求构建、思考状态持久化、模型/协议切换、压缩与裁剪对协议状态的现有处理。

## 1. 核心结论

Guncat 当前不是“协议无关历史 + 协议投影”，而是 **LoopMessage 同时携带三套协议私有状态，再由三个构建器按当前配置挑字段**。

直接后果：

1. 历史里的 `reasoning / thinkingSignature / redactedThinking / reasoningItems` 对 Completions、Responses、Anthropic 同时存在，但只有一种形态对当前协议合法。
2. 前缀是否改变与签名是否有效没有绑定模型；只能靠 `discardBoundReasoningState()` 整批清空，无法证明“哪些条目仍可安全回传”。
3. 压缩、裁剪、模型切换、协议切换都可能改变前缀；当前实现不记录 `requestFingerprint`、不记录绑定发生时的协议与前缀，只能保守丢弃。
4. 工具调用与结果虽然在 LoopMessage 上是同一批对象，但三协议构建器分别拆成 `assistant(tool_calls)+tool`、`function_call+function_call_output`、`tool_use+tool_result`，**没有统一的配对不变量和投影校验**，中断/迁移时可能产生孤儿。

## 2. 现状结构

### 2.1 LoopMessage 同时承载三协议状态

`entry/src/main/ets/service/AgentLoopService.ts:59-156`

- `reasoning`：Completions 的 `reasoning_content`，也是 Anthropic `thinking` 文本来源。
- `thinkingSignature`：Anthropic 服务端签名。
- `redactedThinking`：Anthropic 加密思考。
- `reasoningItems`：Responses 原始 reasoning output item JSON 数组。
- `reasoningFromHistory`：仅用于 Anthropic 官方端点过滤“历史且无签名”的 thinking 块。

这些字段同时属于真实历史、请求投影、压缩保留对象。`discardBoundReasoningState()`（150-166）一次性清三种协议状态，并置 `reasoningFromHistory=true`。

### 2.2 三协议构建器行为矩阵

| 语义 | Completions | Responses | Anthropic |
|---|---|---|---|
| system | 首条 `role=system` | `instructions`，历史 system 跳过 | `system`，历史 system 跳过 |
| 文本 user | `content: string` | `content: string` | 相邻同角色合并文本 |
| 图片 user | `file` / `image_url` | `input_image` file_id/url | `image` file/url/base64 |
| assistant 文本 | `content` | `output_text` | `text` block |
| 思考回传 | `reasoning_content` 无条件回传 | `responsesReasoningItems()` 决定原始/明文 item | `anthropicThinkingBlocks()` 决定是否带签名 |
| 工具调用 | assistant `tool_calls[]` | `function_call` items | `tool_use` blocks |
| 工具结果 | `role=tool` | `function_call_output` | `tool_result` blocks |
| 工具 schema | `function` 包装 | 扁平 function | `input_schema` |
| 思考开关 | `thinking.type` + `reasoning_effort` | `reasoning.effort` + `include=encrypted` | `thinking.type` + `output_config.effort` |

### 2.3 关键隐含约束

- Completions：注释明确“历史 assistant 的 reasoning_content 一律回传：带 tools 时 DeepSeek 硬要求，缺了 400”（1392-1395）。
- Responses：`store:false`，必须靠 `include=reasoning.encrypted_content` 才能跨轮回传思考（1523-1525）；reasoning item 必须紧邻 assistant（1487）。
- Anthropic：thinking block 必须在 assistant 内容首位（1613-1615）；官方端点拒绝无签名历史 thinking（1618-1620）。
- 三协议都把工具调用与结果放在同一 assistant 循环消息上再拆开，说明**配对是逻辑约束，不是数组位置天然保证**。

## 3. 现有切换与失效语义

### 3.1 模型/协议切换

`ApiConfig` 只保存 provider/baseUrl/model 等当前配置；`LLMProtocol.pick()` 在每次请求时根据 provider 现算协议（AgentLoopService.ts:428-444）。切换后：

- `usage` 锚点按 provider/model/protocol 失效；
- `reasoning` 等字段仍原样留存在历史；
- 没有记录“生成该 reasoning 的协议/baseUrl/model/前缀”，只能靠后续构建器的当前规则决定是否发出。

### 3.2 压缩/裁剪

现有 `dropThinkingSignatures()` 在以下场景整批调用：

- 自动 prune 修改工具结果后；
- 压缩成功替换窗口后；
- 自动路径 fallback 裁剪后；
- 摘要请求因溢出丢弃最旧输入后。

这是**正确但过度保守**的策略：它防止旧签名因前缀变化而非法，但把所有仍可安全复用的协议状态一起删掉，且不记录哪些状态为什么失效。更严重的是，它不能覆盖手动路径中“修补中断工具”这类同样改变前缀的操作，除非调用方记得。

### 3.3 持久化

`Message.toJson()` 原样保存 `reasoning / thinkingSignature / redactedThinking / reasoningItems`（Message.ts:109-111）。`StorageManager.capReasoning` 只截 `reasoning` 文本，`thinkingSignature` 等不受限。

因此：

- 进程重启能恢复协议私有字段；
- 但恢复后不校验这些字段是否仍绑定当前前缀；
- 压缩替换 live 窗口时丢掉签名后，完整 UI 历史是否同步持久化取决于时序，存在“UI 历史仍带旧协议状态、模型窗口已清理”的分叉。

## 4. 对内核设计的硬要求

1. `ProtocolBinding` 必须成为 envelope 的元数据，而不是散落在 `LoopMessage` 的可变字段里。
2. 每条 assistant 条目必须记录：生成协议、provider、baseUrl 指纹、model、请求前缀哈希、reasoning 形态、工具配对状态。
3. `Projection` 必须按当前 `ProtocolBinding` 输出字段；非法字段不是“清空”，而是不可见投影，原始事实仍保留。
4. 前缀变化必须产生 `projectionEpoch`；只有与当前 epoch 兼容的绑定才能回传。兼容规则按协议定义：
   - Completions：文本 reasoning 不依赖签名，但 DeepSeek 工具场景要求存在，不能因前缀变化随意省略；
   - Responses：加密 reasoning item 是前缀无关的不透明载体，保留原 item 即可；明文 reasoning 受前缀约束；
   - Anthropic：签名严格绑定完整前缀，epoch 变化即失效。
5. 工具调用/结果必须在 envelope 层建模为原子配对，投影时统一校验；中断时补 `aborted` 结果，孤儿结果丢弃。
6. 协议切换是显式事件：`ProtocolSwitched {from,to,invalidatedBindings,projectionEpoch}`，不能由构建器静默决定。

## 5. 待验证的开放问题

- Responses 的 `reasoningItems` 中 `encrypted_content` 是否确实可跨前缀回传；官方文档与实测需补证。
- Completions 的 `reasoning_content` 在不同 provider 的必填范围，是否需要按 provider 能力矩阵控制。
- Anthropic 官方对“压缩后新前缀 + 新签名”的重放边界：是否只要求同一消息前缀不变，还是允许后续续写。
- 多模态 file_id 在协议/provider 切换后的可复用性。

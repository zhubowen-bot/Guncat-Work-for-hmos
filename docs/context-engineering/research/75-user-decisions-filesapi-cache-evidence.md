# 75 — 用户裁决（2026-12-31）与 Files API / 运行时快照缓存友好实现取证

时间：2026-12-31 UTC（用户醒后裁决）
性质：裁决记录 + 只读源码证据；替代 v7.12–v7.15 摘要契约及 §4.5.1/§4.6 中被用户否决的设计。不改应用代码。
关联：`design/34-v8-decision-aligned-architecture.md`（新主线）；`design/32` 标 superseded。

## 1. 用户明确裁决（原话要点 → 设计效力）

| 议题 | 用户裁决 | 对设计/实现的效力 |
|---|---|---|
| 硬约束 | 只保用户明确“钉住”的约束和回答 | 保留显式 `PinConstraint`（普通 user_message / ask_user_question function_call_output）；**不做自动抽取**、不自动 pin 普通用户消息。 |
| 工作记忆 | 靠模型自觉写笔记 + 摘要 | **否决 research/70 execution_digest/execution_ledger 方案**；不做 host 自动执行证据台账；保留 `save_note`/`working_note` 可选写入与摘要；宿主义务只有 pinned/原始转录/摘要/审计，不能宣称自动保底决策/失败/文件。 |
| 摘要 | 像 Codex 那样自由文本，只做基本检查；“不要框死模型，越先进的模型你框死了只会限制能力发挥” | **废弃 v7.12–v7.15 SummaryContract `guncat_handoff_v1` 八节/标记/引用校验/alias/hint/512+8192 限制**；改为 Codex 式四要点自由文本 prompt + 固定包装前缀；校验仅非空/complete/finishReason 正常/无工具调用/输出预算；不写内容结构校验。 |
| 图片 | 现有实现已用 Files API；质疑为什么上传 base64 占空间；Files API 下没必要管读图；只发最近 3 条用户消息会破坏缓存 | **废弃 recentImageUserTurns/旧图 marker/图片窗口裁剪**；按现有 Files API 链路设计：provider file_id 持久绑定、请求复用、不存 base64 副本；全量附件按历史原位置投影；绝不因“图旧”删除/替换导致前缀变化。 |
| 最新环境/项目说明位置 | 放最后追加；破坏上下缓存的方案不可接受 | **废弃 v7.6–v7.15 把 hostLatestBlock 放 baseContext 后的“正确性优先”方案**；恢复/保持现有 Guncat 做法：system prompt 静态；运行时快照/项目说明作为消息**仅内容变化时追加到历史末尾**；历史严格追加式，压缩是唯一改写操作。 |
| Fork/回退 | 只支持“另开新分支，旧分支封存只读” | v1 维持 ForkThread-only；旧 thread archived 只读；无 ActivateThread/同 thread revert；外部副作用不回滚。 |
| 存储 | 默认 256MB、软限提醒、硬限停写只读、保留当前+最近 8 个压缩点 | 保持；数值可配置。 |
| 小窗口 | 不存在小窗口模型，不支持小窗口；按原设计固定 1M 预算 | **固定 1,000,000 token 预算**；删除小窗口自适应/grace/动态 hardWindow/摘要窗口不足等分支；不支持 contextWindow < 1M 的模型；摘要走主窗口预算，不再设 512/8192 人工上下界。 |
| 验证工程 | 允许先建独立验证工程（不碰生产内核），连设备/模拟器做探测，拿真实用量样本校准 | 授权建立独立验证工程/设备探测/真实用量校准；**仍禁止写生产内核/改 `entry/src/main/ets/`**。 |

额外重要原则（用户强调）：**缓存（前缀稳定性/KV cache 命中）是核心工程，不是附带优化**；不得为了设计上的“正确性”牺牲缓存一致性。

## 2. 现有 Guncat 实现取证（只读，证明用户裁决与现状）

### 2.1 缓存友好设计已存在于当前代码（注释与行为）
`entry/src/main/ets/viewmodel/ChatViewModel.ets:3048-3053`：
> “缓存设计(对齐 DeepSeek Harness): 系统提示词静态不变; 日期/文件树/任务清单通过「运行时上下文」快照 user 消息追加到历史末尾且仅在内容变化时追加; 历史严格追加式增长(压缩是唯一改写历史的操作)。相邻两轮请求因此共享逐字节相同的前缀, 模型侧 KV 缓存可跨轮命中, 每轮只有真正新增的尾部需要重新计算。”

`appendRuntimeSnapshotIfNeeded`（`ChatViewModel.ets:4618-4640`）：
- 项目指令独立成消息、仅在正文/来源变化时追加（不塞进每次文件树变化的快照，避免 24KB 反复复制）；
- 运行时快照 `AgentLoopService.buildRuntimeSnapshot(tree,todo,goal,schedule)` 仅当与历史末尾最近快照不同（`LoopDecisions.shouldAppendSnapshot`）时追加历史末尾；
- 快照格式 `LoopMessage.user`，前缀 `AgentLoopService.RUNTIME_SNAPSHOT_PREFIX = '【运行时上下文】'`，正文声明“本消息为最新状态快照，取代此前所有运行时上下文快照；与旧快照冲突时以本条为准”。
→ v8 必须保留这一“末尾追加、严格追加式、压缩才改写”的核心，不再把 host block 动态插到系统前缀或请求尾部重渲染（两种都会破坏已有前缀）。

### 2.2 Files API / 附件发送策略现状
`ChatViewModel.ets:2102-2109`：
> - DeepSeek 官方端点的图片优先全部走 Files API, 后续轮次只引用 file_id；
> - 公网图片 URL 直接透传, 不下载也不上传；
> - 上传失败自动保留 dataUrl 走 base64 内联兜底；
> - 非 DeepSeek 端点维持原策略: 小图 base64, 大图尝试 Files API, Responses 文档走 Files API。

`prepareAttachmentFileIds`（`ChatViewModel.ets:2113-2185`）：
- 条件：fileId 已存在/已尝试上传/无 dataUrl 时跳过；`Attachment.fileUploadTried` 持久化标记，上传成功后 `fileId` 写回 Attachment；上传失败保留 dataUrl 并持久化 `fileUploadTried=true` 兜底，避免重启后再次改写历史块（注释：前缀缓存二次失效）。
- 文档（`type==='file'`）在 Responses 端点走 Files API；图片在支持 Files API 的端点全部上传（不只是大图），非 DeepSeek Anthropic 端点保持 base64 内联，其余端点仅 >4MB 尝试 Files API。
`AgentLoopService.prepareLoopImages`（`AgentLoopService.ts:294-350`）：
- 已有 `imageFileId` 或 URL → 直接引用，释放 imageBytes，不重复上传；
- 有 bytes 且支持 Files API → 上传一次，成功写回 `imageOrigin.fileId` 并清空 bytes/dataUrl；同一条 LoopMessage 后续工具轮复用 file_id；
- 上传失败/非支持端点 → 才编码 base64 data URL 内联兜底；同样避免每轮重复上传/改写。
`Attachment`（`entry/src/main/ets/model/Attachment.ts:1-42`）：
- 字段 name/parsedText/type/thumbnail/dataUrl/fileId/fileUploadTried；注释确认 `fileUploadTried` 持久化是为了旧会话不再重试上传/避免前缀缓存二次失效。
`releaseOldImagePayloads`（`ChatViewModel.ets:3105-3127`）：
- 仅在内存超过 12MB 软限后从最旧且保留缩略图的附件释放 dataUrl（保留 fileId/thumbnail），不是模型可见语义上的“最近 3 条”裁剪；设计新内核不应把 base64 持久化到大文本/JSON；二进制放文件存储，file_id 引用持久化。

### 2.3 图片相关但 v7 设计错误的点
- v7.5 §4.5.1 引入 `recentImageUserTurns=3`，将更早图片替换为 marker，并让 R_user 预算按旧图裁组；用户否决。
- v7.5 `attachment` 设计把图片 bytes 作为 external payload 存会话 store 并讨论 base64；用户指出已有 Files API，为什么还要存/上传 base64。v8 改为：
  * 附件本体 = 来源引用（workspace 文件/上传文件二进制由附件文件服务管理，不把 base64 text 写入 transcript/DB 大字段）；
  * 每个 `(attachment_item_id, endpoint_key)` 首请求前解析一次投影绑定：
    - provider 支持 Files API 且上传成功 → `file_id` 绑定（持久化，后续请求/重启/工具轮复用同一 file_id，不再读取/编码 bytes，不再上传）；
    - 公网 URL → URL 直传；
    - 不支持 Files API 或上传失败 → 固定 `base64_fallback` 模式（渲染时从二进制文件按需编码，字节确定、每次相同；不把 base64 存库；`fileUploadTried` 语义持久化，避免之后重试成功后改变表示破坏前缀）。
  * 绑定表 `attachment_file_bindings(attachment_item_id, endpoint_key, mode:'file_id'|'url'|'base64_fallback', file_id|url, content_hash, created_txn, immutable)`；绑定一经首次模型请求使用即不可更改；切 provider/endpoint 才允许新绑定（此时 cache 明确失效，记录）。
  * 全量可见附件按原 item 顺序投影；**无 recent-N 限制、无 marker 替换、无释放旧图**；图片 token 估算/预算仅用于成本，不决定丢弃。
  * tool image（view_image）同样走 attachment + binding；不插入 assistant calls 与 outputs 之间（投影按 §4.5 原子组，v8 保留原子组/工具附件 staging 修复）。

## 3. v8 设计生效方式

- 新主线：`design/34-v8-decision-aligned-architecture.md`。
- `design/32`（v7.15）标 **SUPERSEDED BY design/34 v8**；其 v7.12–v7.15 SummaryContract、§4.5.1 recentImageUserTurns/图片 marker、§4.6 hostLatestBlock 前置、动态小窗口阈值等全部被 v8 覆盖；其余 v7.11 核心不变量（在 v8 文件列明未被覆盖者）继续作为基线。
- research/70 execution_digest：**用户已否决，不实施**；research/71–74 的 SummaryContract 反例审查保留作历史/反例资料，不再修其规则（契约本身废弃）。
- design/33 验证体系：保留，但摘要契约测试/映射需按 v8 改写为自由文本基本校验 + 缓存前缀逐字节测试 + Files API 绑定测试；设备探测/真实 usage 校准按用户许可启动。

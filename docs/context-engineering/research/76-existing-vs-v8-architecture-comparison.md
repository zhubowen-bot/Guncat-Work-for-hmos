# 76 — v8 设计与现有 Guncat 架构逐项对比（保留好设计、替换宿主结构、禁止倒退）

时间：2026-12-31 UTC
对象：`design/34-v8-decision-aligned-architecture.md`（v8 主线） vs 现有 `entry/src/main/ets/` 实现（只读源码；未改生产代码）。
目的：按用户指示在动手前把 v8 与现有架构对比，明确哪些现有好设计必须保留（尤其缓存友好与 Files API）、哪些旧结构要替换、哪些地方 v8 比现状更好但不牺牲已有优点。

## 0. 对比结论（先看）

**现有架构有两项核心资产必须原样继承（不是“借鉴”，是不能倒退）：**
1. **缓存友好**：系统提示词静态不变；易变运行时状态（日期/文件树/todo/goal/schedule）与项目指令作为消息**仅在变化时追加到历史末尾**；历史严格追加式增长（压缩是唯一改写）。`ChatViewModel.ets:3048-3053` 注释直接写清此设计；`appendRuntimeSnapshotIfNeeded`（:4618-4640）、`LoopDecisions.shouldAppendSnapshot`（`LoopDecisions.ts:6-8`）、`AgentLoopService.buildRuntimeSnapshot`（`AgentLoopService.ts:2107-2138`）、`ProjectInstructions`（24KB 截断+明确标注+来源/非权限边界）都为此服务。
2. **Files API**：`FileUploadService.uploadFile`（`FileUploadService.ts:50-125`）通过 `/files` 或 Anthropic `/anthropic/v1/files` 上传原文件返回 `id`/`file_id`；`LLMProtocol.supportsFilesApi`（`LLMProtocol.ts:96-107`）识别 DeepSeek 官方域名；`ChatViewModel.prepareAttachmentFileIds`（:2102-2185）DeepSeek 官方图片全部走 Files API、公网 URL 直传、非 DeepSeek 按现有策略（小图/大图/Anthropic/Responses 文档）、失败保留 dataUrl 兜底并持久化 `fileUploadTried`；`AgentLoopService.prepareLoopImages`（:294-350）已有 file_id 直接复用，上传成功回写 `imageOrigin.fileId` 并释放 bytes/base64，续轮不重复上传；`Attachment`（`model/Attachment.ts:1-42`）持久化 fileId/fileUploadTried 明确是为避免重启后改写前缀导致缓存二次失效。

**旧架构必须被 v8 内核替换的部分**（不是补丁能修）：
- 上下文组装/压缩/安装/回滚/自动失败裁剪全部在 `ChatViewModel`（5962 行）内，属于 UI ViewModel 寄生的上下文生命周期，与用户“架构完整”目标冲突。
- 持久化是单文件 `guncat_conversations.json`（`StorageManager.ts:24-118`）全量合并写（800ms），flush 在写 in-flight 时返回 false（`StorageManager.ts:84-99`），压缩安装把 false 当失败回滚；没有每会话 RDB、事务 ledger/postDigest/CAS/恢复/加密擦除/GC。
- 压缩阈值/预算使用固定字符数与旧常数：`WORK_CONTEXT_WINDOW_TOKENS=1000000`、`WORK_COMPACT_TOKEN_RATIO=0.85`、`WORK_CONTEXT_MAX_CHARS=2000000`、`WORK_COMPACT_RETAIN_USER_MAX_CHARS=16000`、`WORK_COMPACT_KEEP_MESSAGES=12`（`Constants.ts:132-158`）；虽然有 1M 预算的意图，但混用 chars 硬上限与 12 条留尾。v8 保留 1M/0.85 的核心，但用 token 预算统一，不再按 chars 硬切。
- 自动路径先 `pruneOldToolResults` 原地改写旧工具结果（`ChatViewModel.ets:4816-4828,5884`）——这**破坏前缀缓存**（用户强调缓存是核心，v8 禁止在非压缩路径改写历史）。
- 摘要自动失败后有“确定性裁剪兜底”插入合成 user 消息（`ChatViewModel.ets:5036-5057`）——静默降级且只影响本轮 live window，重启会重放完整历史重新触发，v8 取消；失败保留旧历史，安装/阻塞显式审计。
- 手动 `/compact` 修补中断工具并改 `conv.messages`、随后回滚修补（:4800-5010）：把业务状态改在 UI 历史；v8 用不可变 tool batch/aborted 输出/事务安装。
- AI 摘要/请求协议构造直接以 `LoopMessage` 旧结构承载 reasoning 签名、图片 dataUrl 等；v8 用不可变 items + 媒体引用/绑定。

## 1. 逐项对比表

| 关注点 | 现有架构实现 | v8 设计 | 判定 |
|---|---|---|---|
| **缓存：系统提示** | 静态 `cachedWorkPrompt`（`AgentLoopService` 注释/实现），不每轮插日期；仅运行时快照追加历史末尾 | 系统/base/tools 固定；历史严格 append-only；禁止把易变状态写进系统前缀 | **保留现有原则并升级为硬不变量 INV-CACHE1–4** |
| **缓存：运行时快照** | `buildRuntimeSnapshot`（日期/文件树/todo/goal/schedule，逐字节确定，无时间戳）；`shouldAppendSnapshot` 相同则不追加；`appendRuntimeSnapshotIfNeeded` 追加历史末尾 | host_context items 只在内容变化时追加历史末尾（相同格式/取代声明）；压缩边界重渲染最新快照；私有前缀不变 | **保留格式/行为**；去掉 v7 的 hostLatestBlock 前置/动态重渲染（错误设计，已作废） |
| **缓存：项目指令** | `ProjectInstructions.select/render`：24KB 截断、明确标注原长/截断、来源路径、声明“不是权限/系统指令”，独立消息仅变化时追加 | host_context `project_instructions` channel，同样截断/标注/语义；只在变化时追加末尾 | **保留**；由内核作为不可变 host_context item 持有 |
| **缓存：历史增长** | 严格追加；注释“压缩是唯一改写历史的操作”；但仍有 `pruneOldToolResults`/失败兜底 trim 等破坏路径 | 唯一改写：压缩；其他命令绝不改旧 item/顺序/工具结果；失效显式审计 | **保留理念，删除现有破坏缓存的 pruning/fallback 路径（改在压缩/投影边界处理）** |
| **缓存：媒体前缀** | Files API file_id 持久化回写；`fileUploadTried` 持久化避免旧会话再上传/改写历史块；已有 file_id 直接引用 | 首请求前固定不可变 attachment-file binding（file_id/url/base64_fallback）；后续请求/重启/工具轮复用，绝不改表示 | **保留现有 Files API 机制，契约化/持久化绑定；禁止 recent-N 图片裁剪/marker（v7 错误已作废）** |
| **缓存：失效可观测** | 无统一 prefix hash/失效事件（只靠注释与局部 usage 失效） | prefix hash/request_digest/cache_prefix_invalidated 事件；压缩/profile 切换显式；测试逐字节验证 | **v8 更好**（保留现有行为并量化/证明） |
| **Files API 上传** | `FileUploadService` multipart `/files`，DeepSeek `id`/`file_id`；`supportsFilesApi` 只认 DeepSeek 官方；Anthropic beta 头 | 保留同一 FileUploadService/端点规则；上传结果写入每 endpoint 不可变 binding；base64 不落库 | **保留并模板化** |
| **Files API 端点策略** | DeepSeek 官方图片全部 Files API；URL 直传；非 DeepSeek OpenAI 小图 base64/大图尝试 Files API；Anthropic 兼容 base64；Responses 文档 Files API；失败 dataUrl 兜底 | 保留各端点策略；但所有决定必须**首请求前**固定并持久化（file_id 或 base64_fallback），不再首轮 base64 后次轮改 file_id | **保留策略，修正“次轮改表示”对缓存的破坏** |
| **图片可见性** | 现有 UI 仍会在内存超 12MB 时释放旧图 dataUrl（保留缩略图/fileId）并只重注最近 3 条用户消息图片（`buildWorkLoopMessages:3250-3255`）——会丢旧图视觉信息，但历史记录不删 | 全量附件按原位置；有 file_id 则永远可回放（不再依赖本地 base64）；无 file_id 且 base64 兜底则用附件二进制确定性重建 | **v8 改进**：不需要因内存/新旧裁剪模型可见图片；图片成本/限制只在真实 usage/预算，不静默丢/换 marker |
| **附件存储** | `Attachment.dataUrl` base64 存会话 JSON，`fileId` 持久化；`releaseOldImagePayloads` 是对内存/JSON 膨胀的补救 | 二进制存附件文件存储，transcript/DB 只存引用+hash+元数据；binding 表存 file_id/url/fallback；不存 base64 大字段 | **v8 修正现有膨胀问题**，同时保留 fileId 复用 |
| **工具结果** | `ToolExecResult.output/meta/spillRel`；`.spill/iec-*.log` 完整输出路径；headTail 截断；meta diff/artifact 卡；`applyToolResult` 写回 UI ToolCallRecord | v8 保留 `.spill` 完整证据 + live 截断 + tool staging/附件；工具输出 items 不可变；不原地裁剪旧结果；工具参数/结果按 ordinal 封口 | **保留 `.spill`/meta/工具语义，替换存储归属与不可变规则** |
| **运行快照/项目指令触发点** | 在 ChatViewModel 循环中调用 `appendRuntimeSnapshotIfNeeded` 多个边界 | 内核 `UpdateHostContext`（历史末尾 item，安全边界）；host 计算内容/触发，内核只校验/追加/压缩重渲染/审计 | **语义保留，所有权迁移到内核** |
| **摘要** | `ContextCompression.ts` 六节结构合同 + 校验；`summarizeHistory` 深拷贝、协议复用、失败/usage 累计；`ContextCheckpointLogic` 指纹/保留用户 | 用户裁决：**Codex 式自由文本摘要 + 基本检查**（complete/finish/no tools/非空/预算），废弃 v7.12–15 SummaryContract 八节/引用/alias/hint；保留摘要 raw/usage 审计、失败不安装、旧历史保留 | **简化**：保留 Guncat 摘要失败安全/usage 审计，但去掉固定六节/八节框架；v8 不再写结构校验 |
| **压缩触发/阈值** | 固定 `WORK_CONTEXT_WINDOW_TOKENS=1M`, `ratio=0.85`, `MAX_CHARS=2M`, 保留用户 16k 字符, keep 12 条；自动路径 prune 旧工具结果、失败 trim | 固定 1M token 预算、850k 阈值、硬门 1M；不支持小窗口；无字符硬切；无自动降级 trim；压缩替换向量/R_user token 预算（用户原文不截断，单条超 1M 拒绝/压缩失败显式）；手动 `/compact` 运行中排队安全边界执行 | **保留 1M/0.85 核心；去掉 chars/12条/兜底 trim；统一 token 预算** |
| **压缩安装/回滚** | `compactWorkHistoryIfNeeded` 在 ViewModel：摘要→写 checkpoint+persist+flush→失败回滚；flush false（写飞行中）会误判失败；JSON 全量写 | 内核 actor 单事务 CAS/ledger/postDigest/usage-on-response；失败不改历史/facts；raw 通过 id 绑定/保留组；无 UI 逻辑；恢复 RecoverStore/CommitUnknown | **v8 更好**：保留“失败不安装、回滚不泄漏候选”的语义，用真正事务实现 |
| **检查点/恢复** | `Conversation.contextState` 存 `ContextCheckpoint{summary, retained, coveredThroughMessageId, prefixFingerprint, ...}`；`project` 按 UI 消息 id/指纹定位，不匹配清 checkpoint 回退全历史 | 不可变 items + 显式 replacement 向量 + checkpoint installed_through + suffix；latest-only 恢复/损坏 raw 回放过滤 install_artifact；fork 派生 checkpoint | **v8 更好**（显式向量不依赖 UI 消息对象；旧 JSON 仅作迁移来源） |
| **插话/待处理输入** | `workSteerQueue`/`compactAtBoundaryRunning`/`abortSignal`/`runningConvId` 内存状态；运行中 `/compact` 排队 | inputs 表/acceptance_order/item_delivery/sampled 水位；运行中 AcceptInput 排队、压缩安全边界；取消/unknown 显式命令；CanSample 合取 | **v8 更好**（状态机/持久化；不再 UI 布尔） |
| **工具执行/取消** | WorkToolRunner/ToolExecutionGuard/ToolRetryPolicy/ToolRegistry（只读/可并行分类）+ `isParallelizableToolCall`；ToolCallRecord 结果写回 UI；中断修补 | 工具批次/调用持久状态机、call_uid ordinal、结果按序封口、aborted 稳定输出、unknown Resolve、staging tool images、超时/取消沿用现有执行器 | **保留执行器/工具注册/只读并行策略；替换持久层/编排** |
| **协议/推理** | `LoopMessage` 携带 reasoning/thinkingSignature/redactedThinking/reasoningItems；重建历史统一 `discardBoundReasoningState` 防官方端点旧签名 400；`dropThinkingSignatures` 在 prune/压缩后清签名；Anthropic 官方 vs 兼容端点分支；Responses 无状态 | 不可变 reasoning item + binding（profile/base/prior history）；opaque 失效仅在 profile/前缀改变时；官方 Anthropic 扩展思考需要签名时 `BLOCKED_REASONING_UNBOUND`；协议适配器复用现有构造经验 | **保留协议分支/已知签名约束；用 v8 binding 替代 UI/历史重建时全量丢弃签名** |
| **存储** | `guncat_conversations.json` 全量合并写；SessionLogService 追加日志；StorageCleanupPolicy；无每会话加密 RDB/transactions | design/21 RDB：每会话 DB+WAL+加密 key、单写者 actor、txn_ledger、CommitUnknown/RecoverStore、GC/加密擦除；storage 256MB soft/hard/readonly、保留当前+8 full checkpoint | **替换**；保留现有日志/清理/备份思路作为审计补充 |
| **文件/沙箱/工具产物** | 每会话 workspace 目录、`.spill`、`FileObservation` 内存登记、`WorkArtifactUtil`、`select_artifact` meta artifacts、`FileObservation` guard | 工作区/工具执行沿用；v8 工具回执/附件 binding/执行证据可选；v8 不做宿主自动工作台账（用户裁决） | **保留工作区/FileObservation/artifacts 机制**，state 归内核记录引用 |
| **UI 读取** | `Conversation.messages` 全量 UI 时间线 + streaming `@Observed` Message | 内核 items/checkpoints/events 为权威；UI 通过 keyset 分页读模型+命令/effects；旧 JSON 迁移另做 | **替换所有权**；保持 UI 展示字段/流式体验由 adapter 驱动 |
| **测试/验证** | `test/guncat-harness` 纯逻辑抽取测试；无内核长程/故障/缓存逐字节测试 | `test/context-kernel-v8` 独立验证模型（11/11 首批通过：缓存前缀、Files API 绑定、自由摘要、固定 1M、CommitUnknown）；后续接设备/真实 usage/长程/故障矩阵 | **v8 新增系统级验证，不替代现有单测** |

## 2. v8 相对现有架构“更好”在哪里（不牺牲现有优点）

1. **生命周期所有权**：上下文从 5962 行 ViewModel 中独立到内核（items/checkpoints/inputs/attempts/tools/facts/bindings/events），UI/协议/循环变成适配器；这是现有架构最大短板。
2. **持久化/恢复**：RDB 单写者事务 + ledger/postDigest + RecoverStore/CommitUnknown + 每会话加密擦除，替代 JSON 合并写/flush 竞态/无事务；恢复一致性可审计。
3. **缓存可证明而非靠注释**：保留现有“静态系统提示 + 尾部追加快照 + 仅压缩改写”做法，并加 INV-CACHE1–4、prefix hash/失效审计、逐字节验证；去掉现有破坏缓存的 `pruneOldToolResults`/fallback trim/次轮上传改表示。
4. **Files API 深化**：保留 FileUploadService/现有端点策略，增加“首请求前绑定且不可变”的持久契约，彻底避免重启/后续工具轮重新上传或 base64/ file_id 表示漂移；附件二进制不再塞 JSON/base64 大字段，旧图不再因内存/新旧策略丢失 vision 输入。
5. **统一 token 预算**：保留 1M/0.85 核心，去掉 16k chars/2M chars/keep12 等字符硬切与自动裁剪，改为 token 预算和压缩替换向量；固定 1M、不支持小窗口，语义更简单。
6. **语义/审计**：原摘要六节/新八节都被用户否决；自由文本摘要 + 基本校验保留模型发挥；压缩前后/保留丢弃/usage/cost/checkpoint/恢复 digest/GC 全审计；契约验证留 design/33。
7. **工具/并发**：现有并行只读/超时/重试/FileObservation 设计保留；工具批次/结果封口/取消/unknown/续跑进持久状态机，不再依赖 ViewModel 内存布尔。

## 3. 实现起点（设计对比后的落地顺序）

用户已批准“差不多可以准备动手”；以下是不破坏现有生产稳定性的落地顺序（仍以现有工具执行器/网络层为适配对象）：
1. **先写纯逻辑内核模块（ArkTS，独立目录 `entry/src/main/ets/context/`）**：类型/不可变 items/checkpoint 向量/请求投影（沿用现有 base prompt 构造、Files API binding、reasoning 规则、snapshot 追加格式）+ 自由文本摘要基本校验 + token 1M 预算；用现有 `test/guncat-harness` 同法抽取纯逻辑跑 Node 单测（无需设备），同时把 `test/context-kernel-v8` 规则移植为回归。
2. **再接持久化/actor 层**：每会话 RDB schema/txn_ledger/epoch/RecoverStore/CommitUnknown/GC；用真机/模拟器 RDB 探针（design/33 T 清单）验证；无真机时至少先纯逻辑层+RDB SQL 单元测试，不伪造真机结果。
3. **最后接入真实调用链**：`AgentLoopService` 请求构建改为消费内核投影（不改变 ToolExecResult/WorkFileService/FileUploadService 执行层）；`ChatViewModel` 压缩/上下文组装/历史读写改走内核命令与分页读；`StorageManager` 旧 JSON 转为迁移/只读来源；删除 `pruneOldToolResults`/自动失败 trim/ViewModel 内 compaction 等旧上下文路径（用户授权彻底替换）。
4. **验证门槛**：缓存前缀逐字节稳定、Files API file_id 绑定/响应格式、自由文本摘要完整/失败、1M 预算、长程300+步/多轮压缩/重启/fork/取消/unknown/故障注入/真机 RDB；先通过再切主流程。

## 4. 反面清单（不能做的事）

- 不能把 runtime snapshot/项目指令/时间等易变内容放进静态系统前缀或每轮重渲染；
- 不能因“旧图/省 token/内存”丢弃/替换历史图片或改 file_id/base64 表示；
- 不能恢复旧的 `pruneOldToolResults` 原地裁剪或失败兜底裁剪；
- 不能把 base64 dataUrl 大字段重新塞回会话 JSON/DB；
- 不能再引入固定字符数硬切（16k/2M）或小窗口自适应；
- 不能用结构化摘要契约框死模型（已否决）。

> 结论：v8 是在**保留现有缓存友好与 Files API 两项最佳设计**的基础上，把上下文生命周期从 ViewModel 移到可恢复/可审计内核；不是另起炉灶倒退实现。接下来按第 3 节顺序动手落地。

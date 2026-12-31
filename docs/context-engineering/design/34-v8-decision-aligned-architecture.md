# 设计 34 — v8 决策对齐架构：缓存前缀稳定为核心、Files API 媒体、自由文本摘要、固定 1M 预算

时间：2026-12-31 UTC（用户醒后裁决生效）
状态：**现行主线（v8 初稿已落地，见 design/35）**。取代 `design/32`（v7.15）；`design/32` 的 v7.12–v7.15 SummaryContract、§4.5.1 recentImageUserTurns/图片 marker、§4.6 hostLatestBlock 前置、小窗口动态阈值等被本设计覆盖（design/32 及历史文档保留不删，作反例/资料）。生产内核初稿位于 `entry/src/main/ets/context/` 并已接入 `ChatViewModel` 活跃驱动循环；独立验证工程在 `test/context-kernel-v8/`；真机/视觉验收留作后续阶段。
依据：`research/75-user-decisions-filesapi-cache-evidence.md`（用户裁决 + 现有实现取证）、`research/63`（现有调用链）、`research/75`（Files API/运行时快照缓存事实）、`design/21`（RDB 裁决）、`research/29`（RDB 证据）。
基线沿用：`design/32` v7.11 中未被本文件覆盖的核心——不可变 items、单写者 actor/RDB 事务/epoch/txn_ledger/CommitUnknown/stateDigest、checkpoints 显式 replacement 向量与 `installed_through_sequence`、latest-only 恢复/损坏 raw 回放（不含 install_artifact）、inputs/item_delivery、threads/thread_state/CAS、tool batch/call + 统一 `sealToolBatch` + staging/payload 闭包、Memory Facts（显式 pin/notes/events）、fork 原子组/派生 checkpoint、storage/GC/gc_runs/加密擦除、usage-on-response/ObserveUsage/usage_observations、读分页 §4.7（thread_version 含 delivery，ordinal 分页）。

---

## 0. 用户裁决总表（硬约束，优先级最高）

| 决策 | 裁决 |
|---|---|
| 缓存 | **前缀缓存命中必须稳定、不能破坏、必须可靠**——核心工程要求，不是优化项；v8 所有设计以它为先。 |
| 硬约束 | 只保用户明确“钉住”的约束和回答（显式 `PinConstraint`，含 ask_user_question 回答）；不自动抽取/不自动 pin 普通消息。 |
| 记忆 | 靠模型自觉 `save_note` + 摘要；**不做** host 自动执行证据台账/execution_digest（research/70 已否决）；不以结构校验冒充语义完整。 |
| 摘要 | Codex 式自由文本 + 小幅工作交接要点；只做基本校验（完整/结束原因正常/无工具调用/非空/输出预算）；不设章节/引用/alias/512/8192 等框；不限制先进模型能力。 |
| 图片/附件 | 沿用现有 Files API 链路：DeepSeek 官方全部 Files API、file_id 持久复用；URL 直传；不支持的端点/失败才 base64 兜底；**不存 base64 到 transcript/DB 大字段**；**不按“最近 3 条”丢弃/替换旧图**；全量附件保持原位置与字节稳定。 |
| 环境上下文 | 沿用现有做法：system prompt 静态；运行时快照/项目指令作为消息**只在内容变化时追加到历史末尾**；绝不每轮刷新系统前缀/插到历史前面/动态重渲染尾部。 |
| Fork | 仅 ForkThread：新分支、旧分支 archived 只读；无 ActivateThread/同 thread revert；外部副作用不回滚。 |
| 存储 | 默认 256MB；软限告警、硬限停写只读；保留当前+最近 8 个压缩点；raw/full 证据默认不自动删；数值可配置。 |
| 窗口 | **固定 1,000,000 token 预算**；不支持小窗口模型（contextWindow<1M 的模型拒绝使用，不做小窗口自适应/grace/摘要窗不足分支）。 |
| 验证 | 独立验证工程与生产初稿均已落地（见 design/35）；本轮无真机依赖；真机/模拟器与视觉验收留作后续阶段。 |

---

## 1. 缓存稳定性——第一等公民（核心工程契约）

> 现有 Guncat 已做到（`ChatViewModel.ets:3048-3053`）：“系统提示词静态不变；运行时快照作为 user 消息追加到历史末尾且仅在内容变化时追加；历史严格追加式增长（压缩是唯一改写历史的操作）……相邻两轮请求共享逐字节相同的前缀，KV 缓存可跨轮命中。” v8 必须把这条从“注释”升级为**可验证内核不变量**，不能再出现 v7.6–v7.15 的 host 前缀动态块、最近 3 图替换、剪裁历史等破坏缓存的设计。

### 1.1 唯一允许的请求组成（WYSIWYG，字节稳定）

```
RequestText(attempt) =
  baseContext(profile)             // 固定 system/固定 UI·mode 提示/tools schema；profile 不变则逐字节不变
  + visibleHistory(thread) projected under profile   // 仅 append 式增长：checkpoint 向量 + suffix
  + pending accepted inputs?          // Prepare 在同一事务全量物化进 suffix；不额外放末尾
```
- 没有“每请求动态 hostLatestBlock（前或后）”、没有“日期/时间/随机数/环境探测嵌入系统前缀”、没有“每轮重渲染当前工作区文件树插入中段”、没有“最近 N 图窗口 marker 替换”。
- `baseContext` 只依赖 `profile`（provider/model/protocol/mode/endpoint/baseUrl/toolRegistryHash 等显式字段）；profile 未变时 baseContext 逐字节一致（`composeBaseContext(profile)` 确定性；任何运行时易变数据不得混入）。
- 历史变化只有三种：
  1. **尾部追加**：新 user input item/附件、assistant/reasoning/tool calls、tool outputs/attachments、host_context 变化追加项——全部只在历史末尾 append；旧前缀字节不动。
  2. **压缩安装（唯一改写前缀的常规操作）**：原子替换为 checkpoint 向量+suffix；缓存在此处明确失效并记 event `cache_prefix_invalidated{reason:'compaction', checkpointId}`；这是预期成本，不做假装命中。
  3. **profile 改变（模型/协议/baseUrl/工具面/固定提示）**：老 prefix 失效并记录；切换前准备/在飞约束沿用 v7.11 §3.5/§5（prepared→STALE/重 Prepare；armed 禁止切换直到结束/取消）。
- **禁止**：原地修改/裁剪旧 tool result、修改旧 item 文本/顺序、重写历史消息（当前代码 `pruneOldToolResults` 类的确定性修剪只可作用于“尚未进入任何模型请求的新 item”或干脆删除该路径，压缩才改写）；禁止“上传后把历史中 base64 改成 file_id”（必须首请求前绑定并持久化，见 §2）；禁止把易变 host 状态重渲染到请求前/尾部。
- **reasoning/opaque 绑定**：沿用 v7.11 §4.5.2 的“profile/base/prior history 不变即可复用”原则；host_context 作为历史 item 参与 prior history，若其变化只在尾部追加，旧 assistant 前缀不变→旧 opaque 不受影响；opaque 失效仅发生在压缩/换 profile/前缀改写时，按协议处理（官方 Anthropic requiresOpaqueOnToolReplay 时 `BLOCKED_REASONING_UNBOUND`，不偷偷剥离继续）。
- **可验证不变量**：
  - `INV-CACHE1`（前缀逐字节稳定）：同一 thread、同一 profile、无压缩/无 profile 切换时，对连续两次 Prepare/发送请求的规范化请求字节，第 N+1 次请求的前 `|RequestN_prefix before appended tail|` 字节必须与第 N 次请求所生成/发送前缀逐字节相同；只允许在末尾追加新 blocks（新 user/assistant/tool/host_context 项）。测试用规范化请求哈希做逐字节比较。
  - `INV-CACHE2`（无隐藏改写）：任何非压缩命令（AcceptInput/RecordToolResult/BeginToolExecution/sealToolBatch/UpdateHostContext/CompleteAttempt/Fork 新线程除外等）不得修改已存在的 visibleHistory（除 checkpoint 向量已含旧项？append-only）；append-only 项不改旧 item payload/meta/顺序；文件绑定不得在首请求后改变。
  - `INV-CACHE3`（缓存失效显式）：只有压缩安装、profile 改变、fork 新 thread（新上下文）、损坏恢复/GC 缺失等才可使 prefix 失效；每次失效必须写 audit event（reason/oldPrefixHash/newPrefixHash/checkpointId/profile哈希），不得静默改变请求字节。
  - `INV-CACHE4`（冷重启/恢复稳定）：重启/RecoverStore/Crash 恢复后，同一 committed 状态构建的请求前缀哈希必须等于恢复前/安装 checkpoint 记录的 prefix hash；file_id/attachment 绑定/Usage 锚点/序列化规范（键序/空白）必须确定。

### 1.2 运行时快照/项目指令的追加位置与时机（保留现有做法）

- 每个 channel（runtime_snapshot/project_instructions/skills_manifest/environment_notes/app_system_context）：
  - 生成内容与历史中**最近一条同 channel 快照**比较；未变→不追加；变了→在历史末尾追加一条 `host_context` item（role='context'，投影为 user 角色带明确标识的消息，如 `【运行时上下文】...本消息为最新状态快照，取代此前所有运行时上下文快照`；保持现有模型语义，不伪装成用户指令）。
  - 只允许在上一个请求完成后/下个请求前追加；**禁止在 assistant calls 与 outputs 之间插入**（工具批未封口时 host 变化等到封口后再追加）；追加改变 thread head，使旧 prepared attempt 的 base_head CAS 失效（STALE/重 Prepare）。
  - 运行时 snapshot 只依赖 host 传入内容/hash；写入后不可变；历史前缀不动；缓存只在新追加尾部计算。
- **压缩时**：旧 host_context items 不交给摘要模型复述（summary prompt 排除）；安装 replacement 时生成新的 `H_new` 聚合项（最新每 channel 快照，kind='host_context', source='install', install_artifact=true），置于向量中 M_new 之后、R_user 之前；`raw_tail'` 去掉所有旧 host_context items（记 dropped）；这是压缩改写前缀的一部分，缓存已按 §1.1 显式失效。
- **fork**：复制 active thread 每 channel 最新快照为 T2 新快照行，并生成 `H_T2` 聚合项（kind='host_context', source='host', install_artifact=false）放入派生 checkpoint 向量（M_T2 后），这样损坏 raw 回放也保留它；T1 不变。
- **损坏/无 checkpoint raw 回放**：只消费真实 raw host_context items（T2 H_T2 为非 install），不合成伪 item；最新 raw host_context 总能反映最新快照（每次变化均有 raw item）；若有快照只在 H_new(install) 中但对应 raw host item 仍存在，raw 回放会包含最新 raw host item；无需 H_replay。
- **请求预算**：host_context items 作为 visibleHistory 普通 item 每项计入 estimatedTokens（属于 history/host breakdown），不另设动态 hostLatestBlock 加总；固定 1M 预算下正常容纳。

### 1.3 序列化/传输确定性与缓存边界

- 请求协议投影对每个 item 是确定纯函数（键序固定、无随机 id/时间戳；provider_call_id 映射由 attempt 固定；base64 兜底从二进制确定性生成）；`projectVisible(E, profile)` 无副作用的 request 构建在缓存比较与真实发送间逐字节一致。
- `request_digest`/prefixHash：记录每次请求的 `prefix_hash = sha256(canonicalJson(由确定性序列化器输出的完整请求字节/结构))`、`request_digest`（已有公式）、`cache_prefix_id`（可基于 prefix_hash）；Compaction/profile 改变时写 audit `cache_prefix_invalidated` 及 old/new hash；UI/遥测可量化命中/失效原因，禁止把估算当真实缓存命中。
- provider file_id 绑定（§2）在首请求前解析并持久化；**一旦某 endpoint 的附件绑定被请求使用，永不改变**；切换 endpoint 新建绑定并记录 prefix 失效（模型/协议切换本来失效）。
- 前缀缓存不以牺牲正确性方式“省略”内容；不把可变 host 前缀放到请求前；不做每请求摘要/系统重写；不自作聪明重排历史“优化缓存”。

---

## 2. 图片/附件/Files API（替换 design/32 §4.5.1 的图片策略）

### 2.1 附件 item 与来源（不存 base64 大字段）
- `attachment` item 保持不可变、原子组（v7.11 §4.5.1 的父 user_message/tool_output、`effectiveDelivery`、`userTurnGroup/toolOutputGroup/toolBatchGroup`、cut/fork 不切开、`sealToolBatch`+`tool_attachment_staging` 等继续沿用）。
- 来源二进制（上传文件/工作区图片/tool image bytes）存**附件文件存储**（每会话附件目录/工作区文件/external file；不把 base64 文本写进 items/payloads/DB 大字段）。`attachment` meta 仅存 `{parentKind,parentItemId,ordinal,name,mime,byteLength,sha256,source:'upload'|'workspace'|'tool_image',workspaceRelPath?,sourceFileRef?}`；不存 `dataUrl` 大字符串。
- 新增持久映射表 `attachment_file_bindings(attachment_item_id, endpoint_key, mode:'file_id'|'url'|'base64_fallback', file_id TEXT NULL, url TEXT NULL, content_hash TEXT, immutable INTEGER=1, created_txn, created_at, PRIMARY KEY(attachment_item_id,endpoint_key))`；当前实现 `endpoint_key = sha256(canonicalJson({provider,baseUrl,protocol,endpointClass,accountScope}))`，`accountScope` 是 API key 的不可逆短哈希（`ContextProfileFactory.build` 生成，原始 key 不落库），因此同 provider/baseUrl/protocol 但不同账号不会复用 file_id（`ContextProfile.accountScope` / `ContextProjection.endpointKey/profileHash`）。绑定写一次不可改；切 endpoint/账号新绑定=前缀变更并审计失效。

### 2.2 首请求前绑定（每 endpoint 一次，之后绝不改变）
- 在 Prepare/Arm 生成请求前，由 host 附件服务对请求将包含的每个 attachment 解析绑定（异步上传可在 Prepare 前完成，`RegisterAttachmentBinding` 命令写入绑定；新建绑定会改变投影/摘要/request_digest，必须在 Prepare 或 Arm 前完成并计入 profile/request 计算；Arm 时绑定缺失/变化→STALE_PLAN/等待绑定后重 Prepare）。
- 策略严格对齐现有 `prepareAttachmentFileIds`/`prepareLoopImages`/`FileUploadService`（**不得倒退为全量 base64 直传**）：
  * **DeepSeek 官方端点**（`LLMProtocol.supportsFilesApi(baseUrl)`：`deepseek.com`/`*.deepseek.com`）：图片优先全部上传 Files API（POST `{baseUrl}/files` 或 Anthropic 兼容 `/anthropic/v1/files`，返回 `id`/`file_id`），首请求前绑定 `mode='file_id', file_id=...`；后续请求/工具轮/重启直接引用 file_id，**不再读取/编码/上传 bytes**。
  * 公网图片 URL：绑定 `mode='url', url=...`，直传不下载不上传。
  * **非 DeepSeek OpenAI 兼容端点**：现有策略为小图（≤4MB）base64 内联、大图（>4MB）尝试 Files API、失败回退 base64；v8 保留该端点策略，但**在首请求前把结果固定为不可变绑定**（成功 file_id 或失败 base64_fallback），以后不重试/不改表示。DeepSeek 以外 Anthropic 兼容端点保持 base64 内联（按现实现不尝试 Files API）；Responses 文档走 Files API。旧实现中“首轮 base64、后续轮上传改 file_id”的做法必须收敛为“首请求前决定并持久化绑定”，避免前缀变化。
  * 任何上传失败/无 Files API 的端点 → 固定 `mode='base64_fallback'`；渲染时从附件二进制文件读取并确定性编码为 base64（同一文件每次字节相同，不存 base64 文本到 DB/transcript）；绑定 immutable，不因后续重试成功而改变。
  * `Attachment.fileUploadTried` 的现有持久化语义保留为绑定表的一部分（failed 也持久，避免重启后再次上传/改写前缀）。
- 具体 provider 分支以现有实现为准（`ChatViewModel.ets:2102-2185`、`AgentLoopService.ts:294-350`）；v8 要求把“绑定在首请求前固定并持久化”作为内核契约，禁止现有“次轮上传后改写历史/前缀”的做法。

### 2.3 投影与缓存
- 所有可见附件（不论新旧）按 `visibleHistory` 原位置投影：user 附件与父 user message 组成同一 user turn 内容 parts（file_id / URL / base64 fallback）；tool image 附件跟随父 tool output 组（协议允许的 tool_result image block 或紧随 outputs 的 user tool-image 块），不插入 assistant calls 与 outputs 之间。
- **无 `recentImageUserTurns`、无数量/新旧裁剪、无 marker 替换**；model 能看到全部历史图片引用，token 计入 windowEstimate/预算/真实 usage；附件不因成本被丢弃，除非完整压缩摘要替换（压缩时用户组附件随 R_user 保组，tool 输出附件随 raw_tail 保留；摘要输入给 attachment manifest 文本，不重编码 base64；若摘要模型需要图片能力另行产品设计）。
- 附件文件/绑定表计入 storage 预算；binding 不改变 item/transcript；清理规则：attachment item 属于 raw transcript/保留组，其文件不自动删；fork 复制 attachments/bindings（新 thread endpoint up；payload 共享），T2 首次请求复用已有同 endpoint 绑定避免重新上传/前缀变化。

---

## 3. 摘要：Codex 式自由文本（废弃 SummaryContract）

- **删除** design/32 v7.12–v7.15 的 §3.6 `guncat_handoff_v1` 八节/标记/引用/alias/hint/512+8192/事实驱逐 cited 保护等整套结构校验；checkpoint 删除 `summary_format/summary_sections_json`；`summary_raw_payload_id` 仅保留为审计原始响应可选引用；`summary_raw` 审计不参与结构验证；stateDigest 移除 summary_format/sections 字段（版本简化）。
- **Summary prompt**（Guncat 版，自由文本，不框死模型）：对齐 Codex `prompts/templates/compact/prompt.md` 四要点并适配 Guncat 工作记忆，例如：
  > “You are performing a CONTEXT CHECKPOINT COMPACTION. Create a handoff summary for another LLM that will resume the task. Include: Current progress and key decisions made; Important context, constraints, or user preferences; What remains to be done (clear next steps); Any critical data, examples, or references needed to continue (exact file paths, outputs, failed attempts, verification status, open questions). Be concise, structured, and focused on helping the next LLM seamlessly continue the work.”
  * 不强制章节/JSON/marker/引用 ID 语法；模型可按最合适文本组织；不做词表/近空/八节校验。
- **唯一基本校验**（host）：
  1. response `complete=true` 且 finishReason 归一化后为正常结束（stop/end_turn 等；`length/max_tokens` 截断不安装）；无 toolCalls；
  2. `responseText` trim 后非空；
  3. 估算摘要输出 tokens ≤ 允许输出预算（固定 1M 窗口下按实际 provider maxOut/配置，无 512/8192 人工帽；`summaryPromptEstimate + summaryMaxOutputTokens <= 1M`，正常均满足；仅真正超预算→BLOCKED_CONTEXT_CAPACITY/summary window，不设小窗口分支）；
  4. 安装后替换投影估算 ≤ 1M 预算；超预算时先按既有 §3.4 预算顺序（缩 R_user/驱逐可驱逐非 pinned facts，pinned 绝不驱逐；失败不安装；无 summary 结构相关引用悬挂问题，因为无引用校验）。
- **失败/重试/usage/幂等**：沿用 v7.11 §3.3/§4.8：失败不安装，保留旧 checkpoint/历史/facts；写 response_hash、raw response audit、usage（含失败/STALE/迟到）；同 hash 幂等；重试新 attempt 计入 compactions_in_run；无自动循环；不自动做结构纠正 hint（用户要求不框死模型；重试走新 Prepare 同 free prompt）。
- summary item 仍为 `compaction_summary`，文本 = 固定前缀 `[Guncat compaction summary v6]\n` + free summary text（不截断）；summary 只是交接文本，pinned 原文在 M_new 首位优先；摘要是否保留工作状态由验证 Oracle（240+ no-note）评估，不以结构校验宣称语义完整。

---

## 4. 固定 1M 预算（替换动态窗口/小窗口分支）

- 常量：`CONTEXT_BUDGET_TOKENS = 1,000,000`；`AUTO_COMPACT_THRESHOLD_TOKENS = floor(0.85 * 1,000,000) = 850,000`（沿用现有 `WORK_COMPACT_TOKEN_RATIO=0.85` 的 1M 设计；可按产品统一配置但不按模型小窗口自适应）；请求硬上限 = 1,000,000；超过即必须压缩/阻塞 `BLOCKED_CONTEXT_CAPACITY`，绝不超过预算发送。
- `model.contextWindowTokens` 必须 ≥ 1,000,000；若 <1M 则该模型不支持工作模式/内核（直接拒绝，不做 grace/hardWindow/summaryWindow 小窗口适配）；`summaryWindow=1M`。
- 估算/真实 usage：保留 v7.11 `providerUsage`（provider 真实 usage）与 `windowEstimate`（本地保守估算+breakdown），阈值判断 850k、硬门 1M；`usage-on-response`、`ObserveUsage`、`usage_observations` 继续保留（对成本审计有益，无用户否决）；删除 grace_remaining/0.8 hardWindow/动态 hardConstraintBudget 百分比等小窗口衍生规则？→ 简化：pinned 预算沿用 `hardConstraintBudget=min(0.35*1M,32000)` 与 memoryBudget `min(0.15*1M,12000)`（固定常数）；无小窗口例子。
- 摘要请求预算固定 1M；摘要 prompt+输出按 provider max out/配置，无 512/8192 人工限制；不再有 `BLOCKED_SUMMARY_WINDOW` 小窗口死锁（仅若实际请求 >1M 才按容量阻塞，提示调小工具输出/等）。

---

## 5. 其余沿用/裁决落地

- **硬约束/记忆**：`PinConstraint` 显式 pin 普通 user_message 或 ask_user_question 输出；`save_note` 模型自愿（同前，保留基本引用长度校验）；不做自动抽取/execution ledger；`retained_facts` 体系/预算/fork 过滤沿用 v7.11（但删除 summary-cited 驱逐特殊规则——自由文本无结构化引用校验；M_new 驱逐按既有 facts 优先级，pinned 永不驱逐；摘要是自由文本不参与事实引用完整性承诺）。
- **Fork-only**、**存储配额/GC**：当前实现为默认 256MB、90% 软警告、100% hard_readonly；hard 只读阻断新 turn/input/import/fork，但允许压缩生命周期、恢复、在途工具封口、`complete_turn`、unpin、profile 同步等维护命令（见 `ContextStorage.ts`、`ContextActor.isAllowedAtHardLimit`）。保留**每个线程的 current checkpoint**，再用最近 checkpoint 补足到 8 个。原始 item 归档为 append-only `archived_items`（不自动删）；显式 purge 可清空/保留最新 N 并按会话 GC 未被活跃/剩余归档引用的附件文件。当前配额按单会话计算，全 App 跨会话汇总为后续工作。去掉 SummaryContract 相关 checkpoint 字段/payload_refs。
- **stateDigest**：基于 v7.11 的 `v7_state_digest_4`（含 tool_attachment_staging / host snapshots? host snapshots 表仍在，items 含 host_context；无需 summary_format/sections；附件 binding 表是否进 digest？binding 决定投影请求字节但不改业务 view？为恢复一致性/请求一致，把 `attachment_file_bindings` 纳入 stateDigest（attachment_item_id,endpoint_key,mode,file_id,url,content_hash）以保恢复后请求一致；版本 `v7_state_digest_6`）。host_context_snapshots 表保留权威+最新用于压缩/fork；items host_context 真实存在。
- **读分页** §4.7 thread_version 需包含 item_delivery、attachment bindings? Thread version for UI items not bindings; keep item_delivery; read attachments with bindings summary as needed.
- **schema 变更清单（相对 v7.11 基线）**：
  * 删除 checkpoints.summary_format/summary_sections_json/summary_raw_payload_id（或仅保留可选 raw payload ref audit? 为最小化，删除三列；raw response 审计在 outbound_attempts/events/payload 已有）；
  * 新增 `attachment_file_bindings` 表；`items.kind='attachment'` 保持、meta 不含 dataUrl/base64（仅 source 引用/hash/name/mime）；
  * inputs/materialized_attachment_ids_json、attachment items、tool_attachment_staging、sealToolBatch 沿用；
  * host_context items 重新启用（kind host_context, source='host'/'install', role='context'），host_context_snapshots 表保留；删除 `host_context_fingerprint` / hostContextView 参数（不再在请求前插 hostLatestBlock；host items 属于 visibleHistory/windowEstimate/request_digest 的 visible item ids）；reasoning binding 去掉 hostContextFingerprint，仅 profileHash/baseContextHash/priorProjectionHash（prior blocks 含 host items）。
- **§4.5.1/§4.6 全部以本文件 §2/§1.2 为准**；v7.15 的 SummaryContract 全部废弃（mark superseded）。

---

## 6. 验证工程（已获用户许可，不碰生产内核）

- 授权：可在独立目录（不修改 `entry/src/main/ets/`，不构建生产内核）建立验证工程/确定性模型桩/状态机/故障注入/长程仿真；可连接设备/模拟器执行 research/29 T 清单；可获取/使用真实 provider usage 样本做校准（不伪造）。
- v8 首批验证优先级（缓存第一）：
  1. **逐字节前缀缓存测试**：同一 profile 连续多轮 + 工具调用循环 + 运行时快照变化追加 + 文件绑定复用 + 重启恢复 → 第 N+1 请求前缀与第 N 次生成/发送前缀逐字节一致，仅尾部新增；任何非压缩命令改写历史应被测试抓出；压缩/profile 切换显式失效 audit。
  2. **Files API 绑定**：file_id 首请求前持久化；后续请求/工具轮/重启复制 file_id、不读取 bytes/不编码 base64/不上传；上传失败固定 base64 fallback 且后续字节稳定；切换 endpoint 新绑定+失效事件；无 recent-N 图片丢弃/替换；tool image 原子组。
  3. **自由文本摘要**：无结构限制；仅基本校验（complete/finish/空/toolcalls/budget）；失败不安装/usage/response_hash；连续压缩/长程（含 240+ 不写 note）Oracle 评估摘要实际保留质量。
  4. 固定 1M 预算/阈值 850k/不超硬门；大窗口/长历史压力；provider usage 校准/成本反事实。
  5. 故障注入/CommitUnknown/并发/存储/真机 RDB T 清单（design/33 保留，删除 SummaryContract 专属测试/映射，替换为 v8）。
- design/33 的 SummaryContract/§9g–i 测试已过时，按本文件改写；design/32 v7.12–15 保留作历史反例。

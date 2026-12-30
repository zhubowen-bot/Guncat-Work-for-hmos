# 66 — Lean v7.8（design/32 @`d387cb8`）独立红队复审：65 号关闭度与残余

时间：2026-12-31 UTC（Round 29）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `d387cb8`，正文 v7.8，527 行）；`design/33-validation-system-design.md`（212 行）；`research/65-v7-7-adversarial-review.md` 已归档。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.8 对 65 的修订大部分已真实落地——**旧 §4.5.2 整节已删、grep 无 `prefixProjectionHash`/`currentBindingPrefixHash`/“calls 可用”原文**（但 INV-RC1 仍残留等价旧句，见 P1-66-1）；§2.3/§3.4/§6 的原子组、cutIndex、`P_pending` 组、`RecordToolResult attachments`/封口 tool 附件/aborted-unknown/幂等都补了；host block 改为 `baseContext → hostLatestBlock → visibleHistory`；§3.1/§3.2/§5/INV-C1 指纹含 host；`projectVisible(E,profile,hostContextView)`/hostContextFingerprint/windowEstimate/projectedTokens 有定义；`BLOCKED_REASONING_UNBOUND` 进 §3.1/§3.2/§4.5.2 并有 Prepare/Arm/Record 语义；`thread_version` 加 `delivery_hash`；`ObserveUsage` 命令与 `usageObservations?[]` 入口加入；`RecordCompactionResult` 幂等/迟到最先、完整响应字段/失败写 response_hash、STALE/容量失败规则重写；`spill` 进入 §8 Refresh 公式；host snapshot payload_refs/Cleanup 闭包、`INV-S1` 新字段等也已补。**d387cb8 后仍有 5 条技术性 P1 + 1 条 §11 门禁 P1**，详见下。

**P0：0。技术性 P1：5 条（P1-66-1..5）；门禁 P1：1 条（P1-66-6）。仍阻塞开工。本文件不是通过证书。**

---

## 0. 65 号关闭度

| 65 项 | v7.8 处理 | 判定 |
|---|---|---|
| P1-65-1 旧 §4.5.2 残留 | 旧 §4.5.2 第 286–294 节已删除；grep 无 `prefixProjectionHash`/`currentBindingPrefixHash`/“工具调用可用”；但 **INV-RC1 第 501 行仍保留旧句**（“profile_hash+当前前缀投影哈希…”“T_tail … 剥离并审计”） | **主体关闭**；INV-RC1 残留→P1-66-1 |
| P1-65-2 组规则未入 §2.3/§3.4 | §2.3 已写整组 before/after、attachment 不可为目标、`INVALID_FORK_BOUNDARY`；§3.4 已写 userTurnGroup/toolOutputGroup/toolBatchGroup 边界、不得切 U/A 或 output/attachment、`P_pending` 含附件组 | **关闭**；§2.4 注/raw_tail 旧字串为 P2 |
| P1-65-3 RecordToolResult §6 | §6 已加 `attachments` 参数、封口紧随每个 output 创建 parentKind=tool_output attachment、幂等不重复、aborted/unknown 不建、result_meta_json.attachment_ids、T_tail/tool 组、soft/hard 省略 marker | **主体关闭**；但 staging（封口前持久化）与 soft/hard 规则带 `?`/双 meta key→P1-66-5；sha256?/逾时等 P2 |
| P1-65-4 compaction fingerprint 漏 host | §3.1 已含 `host_context_fingerprint`；INV-C1 已含；request_digest 也含 | **关闭**；compaction summary 含 host fingerprint 但请求不含 host 的语义 P2 |
| P1-65-5 host block 尾部与旧 reasoning | §4.6.2 改为 `baseContext → hostLatestBlock → visibleHistory`；§4.5.2 `priorProjectionHash` 的 blocks 明确“hostLatestBlock 规范块 + 可见历史”，host 在历史前；旧/新位置一致；host 更新使旧 opaque 失效（保守且与位置一致） | **关闭**（需 host 变化/旧前缀/多轮测试） |
| P1-65-6 host token 未入预算链路 | §3.2/§4.6.2/§5 已加 `projectVisible(E,profile,hostContextView)`、hostContextFingerprint、windowEstimate/projectedTokens/安装预检/Arm；host block 不截断 | **主体关闭**；但 `blocks` 与 `estimateProjection`/§5 的加总存在重复计数/定义矛盾→P1-66-3 |
| P1-65-7 BLOCKED_REASONING_UNBOUND 未入契约 | §3.1 code 已加；§3.2 windowEstimate 处理；§4.5.2 三命令；§3.4 step9 failed_validation reasoning_unbound | **主体关闭**；Arm 返回/UpdateHost pre/Fork pre/Record error_code 仍缺→P1-66-4 |
| P1-65-8 host snapshot payload 不在闭包 | UpdateHostContext 同事务写 `payload_refs(owner_table='host_context_snapshots')`；fork 写；INV-HC1/Cleanup 闭包包含 host snapshots | **关闭** |
| P1-65-9 thread_version 漏 item_delivery | 加入 `delivery_hash=sha256(canonicalJson([{thread_id,item_id,state}] sorted))`；Exclude/abandon 后版本变 | **关闭** |
| P1-65-10 usage_observations 无写入入口 | 新增 `ObserveUsage` 命令（§3.3）与 Complete/Record/Fail 的 `usageObservations?[]`；partial→final、cost、冲突、幂等规则 | **主体关闭**；但 **CompleteAttempt 声明 `usageObservations` 却正文没有应用**→P1-66-2；ObserveUsage 细节 P2 |
| P1-65-11 RecordCompaction 幂等顺序/旧 usage 句 | step1 幂等/迟到最先；旧“attempt_id 一行/不覆盖”句已删；step2 完整校验；失败/容量持久化 response_hash/usage；step1 有 prepared/delivery_unknown 分支 | **关闭**；usageObservations 先于终态 replay、prepared/delivery unknown response_hash、reasoning error_code 为 P2 |
| P1-65-12 spill 公式漏 .spill | §8 `usageBytes = DB+WAL+SHM+external+备份+temp+每会话工作区 .spill 文件`；§4.5.4 一致 | **关闭**；external full 与 `.spill` 双份双计为 P2 |
| P1-65-13 host fingerprint 截断/渲染 | host 文本即最终 payload 原文；内核不截断/不 compactForm；content_hash=sha256(payload bytes)；fingerprint=channel/seq/content_hash；hostLatestBlock 固定 label/seq/hash | **关闭**（重启/预算/截断标记由 host payload 承载） |
| P1-65-14 §11 门禁 | 仍未关闭（§11.10–15 等） | **仍开放**→P1-66-6 |

---

## 1. 技术性 P1（5 条）

### P1-66-1 INV-RC1 第 501 行仍保留旧版“profile_hash + 当前前缀投影哈希”绑定句与“opaque 失效只按规则剥离并审计”，与新四 hash/BLOCKED 规则冲突

**位置**：INV-RC1 第 501 行；新 §4.5.2 第 267–284 行；§3.3/§3.4/§4.6.2。

- 第 501 行先写“binding 四项 = profileHash/baseContextHash/hostContextFingerprint/priorProjectionHash…当 requiresOpaque…返回 BLOCKED_REASONING_UNBOUND…不得仅剥 opaque 后继续发送声称可用”，随后同一 bullet **原样保留旧 v7.7 句**：
  “reasoning item 的 opaque…仅在 **profile_hash+当前前缀投影哈希** 与记录 binding 完全一致时回传；否则丢弃 opaque…只按 reasoningReplayPolicy 回传文本；禁止回传失效签名/加密思考；T_tail 中 calls/outputs 与纯文本 reasoning 保留顺序，**opaque 失效只按规则剥离并审计**。”
- 旧句只有两项比较（不是四项），且对 requiresOpaqueOnToolReplay=true 明确说“失效只按规则剥离并审计”，与新规则“BLOCKED/不得仅剥继续”相反。实现者按 INV-RC1 后半句会错误剥离/继续；按新句会 BLOCKED。旧 §4.5.2 节已删但这项不变量未清理。
- **必改**：删除 INV-RC1 中“profile_hash+当前前缀投影哈希…只按规则剥离并审计”的旧句，只保留四 hash + BLOCKED + 不得仅剥继续；同步 grep `当前前缀投影哈希`/`剥离并审计`/`calls 可用` 确认全文无旧式；给不变量加“唯一绑定公式”检查。

### P1-66-2 CompleteAttempt 声明 `usageObservations?:[]`，但正文没有应用该批观察；仅处理单个 response.usage，导致流式观察批丢失/与 §4.8 “等价批处理入口”不符

**位置**：§3.3 第 143–150 行；§4.8 第 367 行；ObserveUsage 第 155 行；FailAttempt 第 151/153 行；RecordCompactionResult 第 157 行。

- CompleteAttempt 签名（143）带 `usageObservations?:[]`；§4.8（367）明确“CompleteAttempt/RecordCompactionResult/FailAttempt 的 `usageObservations?[]` 是等价批处理入口”；ObserveUsage（155）再次说“CompleteAttempt/RecordCompactionResult/FailAttempt 的 usageObservations?[] 可携带同一批观察，按序应用”。
- 但 CompleteAttempt 正文：
  - 第 144 幂等；
  - 第 145 非 armed/迟到只写“**若 response 带 usage** → 写 usage_observations + 汇总 usage_records”，**未提 `usageObservations`**；
  - 第 146–149 armed 成功只写“usage_records 写入（provider usage 或 unknown 标记）”，**未按 `usageObservations` 调 ObserveUsage/应用批观察**；
  - 第 150 迟到/旧 epoch 只写“写 usage_observations/usage_records”，仍无 `usageObservations` 应用；
  - `complete=false`（第 143）走 fail/late audit + usage，也无批观察应用。
- **反例**：流式 Anthropic 在 `message_start`/`message_delta` 收集到 partial 观察，最终把 `usageObservations=[partial, final]` 随 `CompleteAttempt` 传入（按 §4.8 合法）；实现按 §3.3 只读 `response.usage`（final 的 usage）写一条/汇总，**partial 观察全部被忽略**；若 final 的 usage 缺失/字段不全（如只 completion、缺 input），也无法从 partial 补齐；`usage_observations` 的流式记录缺失、incomplete 标记错；若实现只调 ObserveUsage 而未把 final 观察写满，成本/审计不对。`FailAttempt` 只写“**若 failureClass='response' 且带 usage**”才走 ObserveUsage/usageObservations，若 failureClass response 只有 `usageObservations` 无 `usage` 字段也会漏。
- **必改**：在 CompleteAttempt（以及 FailAttempt 的所有相关分支、complete=false、非 armed/迟到、armed 成功）明确：`usageObservations` 先/同事务按序调用 ObserveUsage（幂等 rawUsageHash）；幂等 completed 同 hash 时是否仍应用新 observations（应仅幂等/不重复）；`response.usage` 与 observations final 的优先级/一致校验；与 `RecordCompactionResult` 第 157 行“先按 usageObservations 走 ObserveUsage 再查终态”对齐；`FailAttempt` 条件改为“response failure 收到 provider usage 或 usageObservations，缺失 usage 也写 unknown”。补 CompleteAttempt with observations（partial+final）/无 usage/迟到/重复 hash/complete=false 测试。

### P1-66-3 `projectVisible(...).blocks` 与 `estimateProjection`/§5 windowEstimate 的 base/system/synthetic/tools/host 加总关系不一致，存在重复计数（或遗漏）

**位置**：§4.6.2 第 324/328 行（请求组成 `baseContext → hostLatestBlock → visibleHistory`；`projectVisible -> blocks`；`windowEstimate = estimateProjection(projectVisible(...).blocks) + pending`；`estimateProjection` 计算 base/system/synthetic/tools/host/handoff/suffix/pending）；§3.2 第 118 行（`windowEstimate = estimateProjection(blocks, currentPendingAcceptedInputs, profile)`，breakdown 含 base/system/synthetic/tools/host/...）；§5 第 380 行（windowEstimate 输入 = base instructions + synthetic + tools + wrapper + **`projectVisible(...).blocks`** + pending）。

- v7.8 把 `projectVisible` 返回 `blocks`，且 §4.6.2 把请求组成写成 `baseContext + hostLatestBlock + visibleHistory`；`windowEstimate = estimateProjection(projectVisible(...).blocks) + pending`，同时又说 `estimateProjection` 会计算 base/system/synthetic/tools/host/...；§3.2 同式；§5 又把 base instructions/synthetic/tool schemas/wrapper 与 `projectVisible.blocks` 并列作为输入。
- **矛盾/重复**：
  - 若 `blocks` 是完整请求块（含 baseContext/system/tools/host/visible，按 §4.6.2 请求组成），则 `estimateProjection` 再加 base/system/synthetic/tools/host、§5 再加 base/synthetic/tools/wrapper → **base/system/tools/host 双重（三度）计数**，`windowEstimate` 虚高、threshold 提前触发、Arm 预算两次计算不一致；
  - 若 `blocks` 只含 visibleHistory（不含 base/host），则 `projectVisible` 返回的 `hostContextFingerprint`/host block 是否在 blocks 中不明，§4.6.2 “blocks”与请求组成不符，`windowEstimate` 通过 estimate 的 host 补偿但 `projectedTokens`（§3.4 step9 只取 blocks tokens + pending）不含 host，host 在安装预检漏计；
  - §3.2 `estimateProjection(blocks, currentPending…, profile)` 与 §4.6.2 `estimateProjection(blocks) + pending` 是否由 estimateProjection 内含 pending 的语义不一致；`estimatedTokensBreakdown`（projectVisible 返回）与 windowEstimate breakdown 谁为准/是否会重复累加未定义。
- **反例**：base+tools 约 6k tokens、host 3k、visible 15k、pending 1k、hard 28k。若按 §5 把 base+tools 与 `blocks`（若 blocks 含 base/host/visible 25k）相加 → 34k > hard → 误报 BLOCKED/提前压缩；若按 §4.6.2 `estimateProjection(blocks)` 又加 base/host → 34k；若实现者把 blocks 当纯 visible 15k，则 §4.6.2 estimate 加 base6+host3 → 24k（+pending=25k）正确，但 §3.4 step9 `blocks` 15k+pending1=16k **漏 base/host** → 安装预检通过，实际请求 24k+…超 hard；两条实现路径产生不同结论。
- **必改**：明确定义 `projectVisible(...).blocks` 的精确内容（建议仅 visibleHistory+host block，或完整请求块），`estimateProjection` 只对**未包含在 blocks 的固定前缀**（base/system/synthetic/tools/wrapper）和 pending 加一次；重写 §3.2/§4.6.2/§5/§3.4 step9 为同一公式（列出字段命名、是否含 host/base/pending、breakdown 来源）；补 base+tools+host+visible+pending 的数值对账测试、windowEstimate=最终请求 actual 估算（无重复/遗漏）golden。

### P1-66-4 `BLOCKED_REASONING_UNBOUND` 仍未进入 ArmAttempt 返回/RecordCompactionResult error_code/UpdateHost·Fork 预检，且 `PROJECTION_UNAVAILABLE` 不在 §3.1 BLOCKED code 枚举

**位置**：§4.5.2 第 279–282 行；§3.1 第 109 行；§3.2 第 118 行；§3.3 Arm 第 141 行、Record 第 157–159 行；§3.4 第 192 行；§4.6.1 第 316 行；§3.5 UpdateHostContext；§2.3 Fork 前置。

- §4.5.2 规定：
  - `projectVisible` 返回 `BLOCKED_REASONING_UNBOUND`；
  - `Prepare/Fork/UpdateHost` 预检命中→返回 `BLOCKED_REASONING_UNBOUND`；
  - `Arm` 重算命中→返回 `BLOCKED_REASONING_UNBOUND`（attempt 保持 prepared）；
  - `RecordCompactionResult` armed 完整响应安装预检命中→attempt→failed_validation(error_code='reasoning_unbound')，返回 `BLOCKED_REASONING_UNBOUND`。
- 但实际命令契约：
  - §3.3 `ArmAttempt` 第 141 行返回只列 `NOT_PREPARED/ARM_BUDGET_EXCEEDED/STALE_PLAN`，无 `BLOCKED_REASONING_UNBOUND`；Arm 前 pre 也没写如何用 hostContextView/项目 blocking 判断（虽然 §4.5.2 有总述）。
  - §3.3 `RecordCompactionResult` 第 158 行失败 error_code 只列 `incomplete_response|invalid_finish|too_long|tool_calls_in_summary`；第 159 行成功返回 `{status:'INSTALLED'}`；**没有 `reasoning_unbound`/`payload_unavailable`，也没有返回 `BLOCKED_REASONING_UNBOUND`**（仅 §3.4 step 9 说 attempt→failed_validation reasoning_unbound；命令层未映射）。
  - §4.6.1 `UpdateHostContext` 第 316 行 pre 只查 active/no turn/compaction/open tool，**没有 `projectVisible` 或 reasoning 预检**；§3.5 同样无；§4.5.2 却要求 UpdateHost 预检命中返回 BLOCKED。更新 host 恰是会让旧 reasoning prefix 失效的操作，若 UpdateHost 不检查，接受后 session 直到下一次 Prepare 才 BLOCKED；当前契约不一致。
  - §2.3 Fork 前置只写 `estimateProjection(projectVisible(...))` 超 hard 返回 `BLOCKED_CONTEXT_CAPACITY`（第 73 行），没有 `BLOCKED_REASONING_UNBOUND` 分支/返回码。
  - §3.1 BLOCKED code 枚举（109）有 `BLOCKED_REASONING_UNBOUND`，**没有 `PROJECTION_UNAVAILABLE`**；§3.2 第 118 行和 §3.4 第 192 行都会让 `projectVisible` 返回 `PROJECTION_UNAVAILABLE` 并转 `BLOCKED{code}`/failed_validation，code 未入 §3.1 列表。
- **反例**：官方 Anthropic + requiresOpaqueOnToolReplay=true，T_tail 有 tool_use，用户在 tool batch sealed 后调用 `UpdateHostContext(runtime_snapshot 变化)`：按 §4.5.2 应在 UpdateHost 预检 BLOCKED；按 §4.6.1 它只查 attempt/tool 状态就接受 snapshot（host fingerprint 变）；下次 Prepare 才 BLOCKED，期间 host 状态已变/旧 reasoning 已失效；若 `RecordCompactionResult` 安装预检命中 reasoning_unbound，step 2 的返回/error_code 列表没有该码，实现者只能走 INVALID/STALE 或抛未知，和 §4.5.2 的 BLOCKED 返回值不一致；Arm 命中时返回码表里无 BLOCKED，orchestrator 不知如何处理。
- **必改**：把 `BLOCKED_REASONING_UNBOUND` 写入 §3.3 Arm 返回码/pre；Record step2 error_code 加 `reasoning_unbound`/`payload_unavailable`，step3/返回加 BLOCKED_REASONING_UNBOUND；UpdateHostContext pre/§3.5 加 reasoning 预检（否则 §4.5.2 的承诺删掉或同步）；Fork 前置加 blocked 分支；§3.1 BLOCKED code 加 `PROJECTION_UNAVAILABLE`；统一 §3.4 step9/§3.3 的 error_code 名称；补 UpdateHost 改变导致 BLOCKED、Arm 命中、Record 命中、Prepare 命中、Fork 命中测试。

### P1-66-5 `RecordToolResult` 的 tool attachments 在全部 calls terminal 封口前没有持久化 staging 契约（崩溃/恢复/跨 call 丢失）；soft/hard 省略规则仍带问号且 `fullPayloadOmittedByStorage`/`attachmentOmittedByStorage` 两个 flag 混用

**位置**：§4.5.1 第 256 行；§6 第 400 行；§8 第 462/463 行；INV-TC1/INV-MM1；§3.4 第 168 行 T_tail。

- §6 第 400 行规定 `RecordToolResult(... attachments)` 在 `call` executing 时写 state=completed，但 attachment items 只在**全部 calls terminal 后封口同事务**创建，parentItemId=output item id；attachments 的 `bytes/fullPayload` 去哪、`attachment ids` 何时生成/持久化、`ordinal/mime/sha/source/大小` 存在哪个列/表，**未定义**。`tool_calls.result_meta_json.attachment_ids` 是封口时写，未说明在单个 call 完成时把 attachments 暂存到 `result_meta_json` 或 staging 表。
- **反例**：batch 两个 call：call1 返回 `view_image` image，`RecordToolResult(call1, attachments=[image])` 成功，call1 完成；call2 仍 executing。此时尚未封口，若只把 attachments 作为本次命令参数处理而未持久化：
  - 进程崩溃/重开 → `RecoverStore` 将 call2 置 unknown/aborted；若全 terminal 后封口 call1，它会读取不到 call1 的 attachments → **call1 工具图片丢失**；
  - 或 RecordToolResult 重试同 hash → 幂等 replayed，但 staging 未发生/不清楚是否保留； 
  - 多 call 的 attachments 交错/重复/大小顺序只在封口时确定，`T_tail` 要含每个 output 后的 tool image；没有 staging 就无法保证封口重放/恢复后附件与 output 顺序一致。
- **soft/hard 规则仍非规范**：第 400 行原文“soft 下 external 禁止→工具图片写入被拒/降级为 marker only 且 meta 记 `fullPayloadOmittedByStorage`? v7.8 规则：hard/readonly 或 soft 禁 external 时，工具图片附件不写 external bytes，改为在 result_meta 记录 `attachmentOmittedByStorage` 并在封口输出中产生文本 marker（不写 attachment item）…”——**问号未删**、`fullPayloadOmittedByStorage`（full result 字段）与 `attachmentOmittedByStorage`（附件字段）两套 key 并存；soft 时到底是“拒绝"还是"marker only"、metadata 写哪个、marker 文本/是否入 output payload、call.result_status/是否算 completed、是否仍允许 tool 图像 part、硬/软/只读三态行为未统一。§8 readonly RecordToolResult 只允许 inline live result，**tool image 附件（external）在 readonly 如何省略**也未明确（marker?）。
- **必改**：定义 staging：`RecordToolResult` 同事务持久化 attachments 的暂存（如 result_meta_json 内 attachment specs/payload ids、或新表）并生成稳定 attachment ids；封口只将已持久化 staging 转成 items；Crash/RecoverStore 封口可重建；幂等重放不重建/不丢；删除未封口 batch 的 staging 规则；soft/hard/readonly 唯一策略与唯一 meta key（`attachmentOmittedByStorage`、marker 文本、是否保留 output 文本、审计/UI）；`attachments` 的 sha256/大小验证；补 call1 完成+call2失败/崩溃/重放/封口、soft/hard marker、readonly 测试。

### P1-66-6 §11 门禁未关闭（承 65/64；含 §11.10–15）

- 硬约束 pin vs 自动（`unknown_resolved_success` 不可 pin）；240+ 步不写 working_note oracle；token/成本真实校准；RDB 真机探针（WAL-reset/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB/soft-hard/保留 8/只读；WorldState/remote/legacy 范围；stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需许可建代码）。
- §11.10–15：多模态默认/recentImageUserTurns/imageTokenEstimate/三协议 part/摘要 manifest/旧图 marker/工具图片支持或禁用; Host channels/刷新/24k 截断/compactForm/边界；摘要降级 A/B；UI 分页迁移；Fork/revert；`AcceptInput(system_context)` 废弃后的迁移；host block 前置改变缓存前缀（设计接受，但产品/性能需确认）。
- §11.6 现“v7.8 待 66”；本轮后更新“v7.7 已 65 复核（13 技术 P1）；v7.8 已 66 复核（5 技术 P1 + 门禁）；下一版待 67；仍明确未开工”。

---

## 2. 残余 P2

1. **P2-66-1 `R_user` 图片排名 off-by-one 仍在**：§4.5.1 第 262 行“最终向量中位于其后的 user_message 数 + 已选较新 R_user 用户数”=0 表最新；若“排名 ≤ N”是 1-based 应加 1；`recentImageUserTurns=3` 时可能把第 4 近图算入。需给公式/示例。
2. **P2-66-2 `visibleHistory` 顶部公式仍用旧 item_delivery**：§2.2 第 59–61 行及 §3.4 raw_tail 第 185 行“过滤 item_delivery excluded”未改成 effectiveDelivery，仅靠后置“统一用 effectiveDelivery”句；实现按字面会过滤 user/tool 附件或 host？请直接改写。
3. **P2-66-3 §2.4 注仍写旧“hasWork（尾 user_message / unansweredToolCycle）”**（第 90 行），未含附件尾随组；§2.4 raw_prefix/继承路径 `item != excluded` 也可同步 effectiveDelivery。
4. **P2-66-4 §3.4 step 9 段落重复**：“要求 projectedTokens<=hardWindow；若超…”连续出现两遍（第 192 行），删除重复并同步 `PROJECTION_UNAVAILABLE`/`BLOCKED_REASONING_UNBOUND` 在 `projectedTokens` 预检的失败码/attempt 状态。
5. **P2-66-5 host block 与 compaction summary**：§3.2/§4.6.2 的 request_digest/projection_fingerprint 含 host_context_fingerprint，但摘要请求不含 hostLatestBlock（§4.6.3）；compaction attempt 的 `request_digest` 与摘要实际请求不一致（host 变化虽被阻断）；明确 compaction digest 是否含 host。
6. **P2-66-6 `RecordCompactionResult` 细节**：
   - step1 先按 `usageObservations` 入账、再查终态 same hash replay；重放同 hash 时若携带新/不同 partial observation 可能先写 usage，违背“replayed 不重复 usage/事件”；建议幂等判定先于 observations。
   - `state='prepared'` 迟到响应只写 late_response（幂等）+usage，未规定持久化 `response_hash`/response_id/是否影响后续同 hash 重放；`delivery_unknown`/`cancelled_unknown` 同 response_hash 先被 step1 终态分支返回原结果，与后句“只审计+usage、不改终态”可能冲突；需明确。
   - step2 error_code 缺 `reasoning_unbound`/`payload_unavailable`；返回类型缺 BLOCKED_REASONING_UNBOUND（见 P1-66-4）。
7. **P2-66-7 `ObserveUsage` 细节**：`usage_observations` 仅 UNIQUE(attempt_id,seq)，无 UNIQUE(attempt_id, raw_usage_hash)；幂等靠命令实现需 DB 约束/审计；`observation_count` 仅在 final ++ 是否应为总观察数；`seq` 给定/自动/冲突；`isFinal=false` 在 final 后到达是否拒绝；`responseHash?` 对 partial 冲突如何判定；`usage_records` 的 final 缺失字段用 partial 补齐的“最近”选择（seq 乱序）；`ObserveUsage` 在 readonly/corruption 下是否允许（usage 审计）。
8. **P2-66-8 `CompleteAttempt` 其它**：非 armed 仍“若 response 带 usage”→缺 usage 时 unknown 未写；armed 写 usage_records 但未处理 `usageObservations`（P1-66-2）；`complete=false` 走 fail/迟到审计未定义 attempt 终态/error_code/response_hash；旧 epoch 迟到写 usage 的 attempt 状态/response_hash；FailAttempt `usageObservations` 条件仍“带 usage/provider 响应错误”。
9. **P2-66-9 `RecordToolResult` 其它**：`attachments` 的 `sha256?` 可选时如何验证；mime 白名单；bytes/fullPayload 两者同时/都无；soft/hard/readonly 唯一 flag（P1-66-5）；tool image 输出 marker 是否消耗 token/进 T_tail；`result_meta_json` 更新时点；`tool_calls.result_meta_json.attachment_ids` 在封口后写是否幂等。
10. **P2-66-10 `Read` 细节**：`ReadTimelinePage` `beforeGroupOrdinal` 与“最新 group=0 递增”的方向（更早组 ordinal 更大还是 before 指向）；`ReadItemsPage(raw)` 仍写“不含 install_artifact? raw 视图返回全部 raw items…”的问号；`ReadHostContext` “除非分页参数”但未列分页参数；`ReadPayload` 对加密 external（每会话加密 payload 目录）`offsetBytes` 是密文还是明文、UTF-8 边界如何跨密文块；`ReadCheckpointsPage/ReadEventsPage` cursor/version 语义；archived T1 thread_version 稳定但 host snapshots 可被 T1? T1 archived host UpdateHost blocked? UpdateHostContext pre `active thread` only? 需明确 T1 不可更新。
11. **P2-66-11 `host` 细节**：`hostContextFingerprint` 绑定内容 hash+label/seq/hash 前缀（label 固定；payload raw）；`UpdateHostContext` `text|null/payloadRef|null` 的清空/删除语义；`host_context_snapshots` payload_refs 已写；fork 复制最新 T1 snapshots（research/62 建议当前工作区重渲染）未变；host block 前置使 host 更新时缓存前缀全部失效（设计接受，性能/产品需确认）；host snapshot 旧行保留/清理/审计；host `system_suffix` 追加到 base system 文本的方式是否改变 `baseContextHash`（应只由 hostFingerprint 反映，不重复）。
12. **P2-66-12 design/§11 文档**：`design/33` 已更新 v7.8 并新增 host 前置/旧 §4.5.2/组原子/预算/thread_version/ObserveUsage/RecordCompaction/`.spill` 回归；但未覆盖本轮 P1-66 新反例（windowEstimate blocks 重复、CompleteAttempt usageObservations、RecordToolResult staging、Arm/UpdateHost BLOCKED、INV-RC1 旧句）；§11.8 仍写“v7.6 重写”且 §11.8(e)/§11.11 重复；§11.6/§11.10 状态待更新；`design33` 仍是未建代码的验证设计。
13. **P2-66-13 spill 双份**：external full payload 与 `.spill` 同内容两份同时计入 `usageBytes`（external payload 256MiB + workspace .spill 再计），`freed_bytes` 只计 internal external；需明确接受双计或避免双写；`.spill` 清理由 workspace/用户，无 kernel 审计/告警；共享 workspace 归属/多会话。
14. **P2-66-14 §11.8 scope/other**：remote opaque/rollout/legacy/WorldState 范围仍诚实；`§11.8(a)` 结构校验字段已加（complete/finishReason/toolCalls/长度）；**但 `RecordCompactionResult` step2 的 `reasoning_unbound`/`payload_unavailable`/`PROJECTION_UNAVAILABLE` 失败码与返回未列**；§11.8 未提 host prefix 对旧推理/缓存影响；`research/62` fork re-render 尚未纳入。

---

## 3. §11.8 / design 33 / research 62-63

- **§11.8 范围重写仍诚实**：remote opaque 排除；文件级 rollout 不照搬、ordinal 读分页；legacy 有条件排除；WorldState 全套延后/最小 host 纳入；只 ForkThread。与 research/62 一致，未发现“可开工”的夸大。
- **design/33** 已更新目标 v7.8，新增 v7.8 回归：旧 §4.5.2 grep、host 前置/四项 binding、组原子、host 预算、thread_version、ObserveUsage、RecordCompaction 完整校验、`.spill`；方向正确；但需追加 P1-66-1..5 反例（INV-RC1 旧句、CompleteAttempt usageObservations、windowEstimate blocks 重复、Arm/UpdateHost BLOCKED、RecordToolResult staging）。它仍是**验证设计（未建代码）**，不是通过证据。
- **research/62**：host fork 重渲染当前工作区的建议仍未完全采纳（v7.8 仍复制 T1 latest snapshots；host 可在 T2 更新）——P2。
- **research/63**：`view_image`/tool image 已写进 §4.5.1/§6 主契约，但 staging/soft-hard 语义（P1-66-5）未闭合；签名绑定新公式已写，但 INV-RC1 旧句残留（P1-66-1）。

---

## 4. 必须用户裁决 / 真实证据

- 多模态：`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens` 默认；旧图 marker 诚实策略；是否提供模型 payload 读取工具；`view_image` 支持（must 修 staging/soft-hard）或 v1 禁用；三协议 tool image part；摘要 manifest；`ephemeral/originalPath` 安全；tool image 附件在 soft/hard/readonly 的唯一省略策略。
- Host Context：channels/刷新/24k 截断（host 负责）与“不得静默截断”的关系；host block 前置的缓存代价 vs tail 的旧推理问题（已选前置，需确认）；fork 是否按当前工作区重渲染而非复制 T1 snapshots；host snapshot 旧行/清理/审计；`UpdateHostContext` 变更导致 requiresOpaque BLOCKED 的处理；`AcceptInput(system_context)` 废弃后的迁移；host block 在 Responses `developer_prefix` / Completions·Anthropic `system_suffix` 的最终 wire golden。
- 推理：Anthropic official 扩展思考+tool_use 的 requiresOpaqueOnToolReplay/BLOCKED 体验；三协议文本/密文回放；host 前置导致 host 更新使全部旧 opaque 失效（用户改 profile/新会话）；`thinkingEnabled`/`reasoningReplayPolicy` 默认；INV-RC1 唯一四 binding 清理。
- 读分页：`beforeGroupOrdinal` 方向；raw 视图 install artifacts 是否返回；ReadHostContext 分页；ReadPayload 加密 external 字节/UTF-8；archived T1 host/version 行为。
- usage：CompleteAttempt `usageObservations` 批观察语义（P1-66-2）；ObserveUsage DB 幂等/seq/partial-final/成本重算；RecordCompactionResult usageObservations 与终态 replay 顺序；prepared/delivery_unknown response_hash；完整响应 finishReason 归一化；非 armed/迟到/无 usage unknown；容量失败原子性。
- spill：external full + `.spill` 双份双计预算是否接受/避免双写；hardLimit/只读下新写；workspace 清理恢复；共享 workspace 归属。
- 既有：硬约束 pin vs 自动（`unknown_resolved_success` 不可 pin）；working_notes 240+ oracle；token/成本真实校准；RDB 真机探针（当前设备未连接）；存储 256MiB/soft-hard/保留8/只读；stateDigest 固定向量/O(N)/ArkTS 验证代码许可；§11.8 范围/Fork-only/摘要降级 A/B/§11.10–15。

---

## 5. 结论

- **P0：0**。
- **技术性 P1：5 条（P1-66-1..5）**：INV-RC1 旧句残留；CompleteAttempt `usageObservations` 未应用；`blocks`/estimateProjection/§5 重复计数；`BLOCKED_REASONING_UNBOUND` 缺 Arm/Record error_code/UpdateHost·Fork 预检/`PROJECTION_UNAVAILABLE` 枚举；RecordToolResult tool attachments 无持久化 staging + soft/hard 规则带 `?`/双 flag。
- **门禁 P1：1 条（P1-66-6）**：§11 门禁未过（含 §11.10–15）。
- **是否仍阻塞开工：是。** 65 的 8 条 P1 已真修，但上述 5 条技术 P1 仍需在规格冻结前修（P1-66-1/2/3/5 有具体实现/计数/崩溃反例；P1-66-4 命令契约缺漏），§11 门禁与用户裁决未过。**本文件不是通过证书，不建议现在开工。**

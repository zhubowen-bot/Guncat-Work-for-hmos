# 67 — Lean v7.9（design/32 @`a8fdf40`）独立红队复审：66 号关闭度与残余

时间：2026-12-31 UTC（Round 30）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `a8fdf40`，正文 v7.9，539 行）；`design/33-validation-system-design.md`（220 行）；`research/66-v7-8-adversarial-review.md` 已归档；`README.md` 相关更新。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.9 对 66 号 5 条技术 P1 的修订主体有效——**INV-RC1 已删除旧两项/“剥离后工具可用”句**（全文 grep 无 `prefixProjectionHash`/`当前前缀投影哈希`/“工具调用可用”旧句）；**CompleteAttempt/FailAttempt 已显式先应用 `usageObservations?[]` + 单 usage 汇总**；**单一估算模型已落地**（`projectVisible` 只返回 `historyBlocks`；`composeBaseContext`/`renderHostLatestBlock` 分开；`estimateProjection(E,profile,hostContextView,pending)` 是唯一总估算；§3.2/§4.6.2/§5/§3.4/§2.3 同步；摘要走独立文本投影）；**BLOCKED_REASONING_UNBOUND/PROJECTION_UNAVAILABLE 已进 §3.1、§3.2、Arm/Record、UpdateHostContext(profile)/ForkThread(profile) 预检与失败分支**；**RecordToolResult 新增 `tool_attachment_staging` 表、非封口持久化 staging、封口消费、soft/hard/readonly 统一 marker 与 `attachmentOmittedByStorage`、去掉问号/双 flag**。

**但仍有 2 条技术性 P1（均属 staging 的闭环缺口）+ 1 条 §11 门禁 P1**：
1. **P1-67-1** `tool_attachment_staging` 暂存 payload **未写 `payload_refs`、Cleanup 的引用闭包也不含 staging 表**：batch 未封口期间运行 CleanupOldCheckpoints，会把这些 external payload 当无引用→pending_delete/ResumeGc 删除；之后封口建 attachment 时 payload 已 MISSING；且该持久表未进 stateDigest/明确排除。
2. **P1-67-2** **`CancelRun` 与 `ResolveToolOutcome` 的封口路径没有消费 staging**：§6 只明确 `RecordToolResult` 封口与 `RecoverStore` 消费；`CancelRun` 事务第 3 步仍只“封口（追加 function_call_output items）”，`ResolveToolOutcome` 仍只“封口（append output items ordinal）”。已完成的 call 带 tool image staging、其他 call 被取消/unknown 后经 CancelRun/Resolve 封口时，attachment item 不会创建，tool 图片丢失；§6 第 412 行“CancelRun/RecoverStore 共用逻辑”与 §3.5 CancelRun 正文不一致，Resolve 完全未提。

**P0：0。技术性 P1：2 条（P1-67-1/2）；门禁 P1：1 条（P1-67-3）。仍阻塞开工。本文件不是通过证书。**

---

## 0. 66 号关闭度

| 66 项 | v7.9 处理 | 判定 |
|---|---|---|
| P1-66-1 INV-RC1 旧句 | INV-RC1 改为“v7.9 唯一”：四 binding（profile/baseContext/hostContextFingerprint/priorProjectionHash）、Arm 存 requestPrefixProjectionHash、CompleteAttempt 写入、BLOCKED、不得仅剥继续；grep 无 `prefixProjectionHash`/`当前前缀投影哈希`/“工具调用可用”；旧 §4.5.2 已无 | **关闭**（仅普通非 requiresOpaque 的“剥离并审计”仍为规则 2 的正常描述） |
| P1-66-2 Complete/Fail 未应用 usageObservations | CompleteAttempt 144 行“先按 usageObservations?[]（seq 序）走 ObserveUsage…再处理单 usage”；非 armed/迟到/旧 epoch、complete=false、armed 都覆盖；FailAttempt 152 行“先应用 usageObservations?[]…+单 usage 汇总，无论后续分支（含 pre_send 无 usage、unknown、response 错误）…完全无 usage 时 unknown”。RecordCompactionResult 157 行仍先按 usageObservations | **关闭**；观察应用先于幂等判断的次序为 P2（见 P2-67-?） |
| P1-66-3 blocks/estimate 重复计数 | §4.6.2 330–332：`projectVisible` 返回 `historyBlocks`（只历史，不含 base/host）；`composeBaseContext`→baseBlocks；`renderHostLatestBlock`→host block；`estimateProjection(E,profile,hostContextView,pending)` 唯一总估算=baseBlocks+hostBlock+historyBlocks+pending 各一次；§3.2 119、§5 384、§3.4 193、§2.3 74 均改调 `estimateProjection`；§4.6.2 明确不存在 `estimateProjection(blocks)+pending`/并列 base+blocks；摘要输入独立 protocol-neutral 文本投影 | **关闭**（Arm actual 的具体调用点/compaction summary 语义见 P2） |
| P1-66-4 BLOCKED 契约缺漏 | §3.1 110 行 BLOCKED code 加 `BLOCKED_REASONING_UNBOUND` 与 `PROJECTION_UNAVAILABLE`；§3.2 119 行 `windowEstimate` 返回 blocked 即 Prepare 返回 `BLOCKED{code}`；§3.3 Arm 142 行返回加 `BLOCKED_REASONING_UNBOUND`/`PROJECTION_UNAVAILABLE`（attempt 保持 prepared 不发）；Record 159 行 error_code 加 `reasoning_unbound`/`payload_unavailable` 且返回 BLOCKED；UpdateHostContext(`profile`)/ForkThread(`profile`) 预检加新 hostView/profile 投影，blocked 时拒绝且不写状态（§4.6.1 317/§3.5 229/§2.3 74） | **关闭**；UpdateHostContext 预检写 payload 前/失败回滚细节为 P2 |
| P1-66-5 RecordToolResult staging/soft-hard | §1 第 23 表 `tool_attachment_staging(staging_id PK, batch_id, call_uid, ordinal, mime,name,sha256,byte_length,payload_ref,source,consumed_txn,... UNIQUE(batch_id,call_uid,ordinal))`；§6 406–412：非封口时也持久化 staging（payload 内容寻址写入）；封口读取 completed calls staging 按 call/attachment ordinal 建 attachment items 并写 consumed_txn；aborted/unknown 不消费；RecoverStore 439 行消费；soft=1/hard/readonly 不写 bytes/staging/item，仅 output 文本确定性 marker + `attachmentOmittedByStorage=true`；`fullPayloadOmittedByStorage` 仅文本 full；无问号/双 flag；幂等重复不重复写 staging/payload/items | **主体关闭**；**staging payload 的 payload_refs/Cleanup 闭包缺失→P1-67-1；CancelRun/ResolveToolOutcome 封口未消费 staging→P1-67-2**；stateDigest 未含 staging→P2 |
| P1-66-6 §11 门禁 | 仍未关闭（§11.10–15 等） | **仍开放**→P1-67-3 |

---

## 1. 技术性 P1

### P1-67-1 `tool_attachment_staging` 的 payload 未写 `payload_refs`，Cleanup/ResumeGc 引用闭包也不含 staging 表；未封口期间 Cleanup 会删除 staging 的 external payload，封口后 attachment 指向 MISSING_PAYLOAD

**位置**：§1 第 23 表 `tool_attachment_staging`（46 行）；§6 RecordToolResult 408 行（写 staging、external payload；无 payload_refs/staging 闭包）；§8 Cleanup 477 行（只选取 `file_state='referenced'` 且无 item/payload_refs 引用的 payload 行）；§6 410 行封口读取 staging；§7 RecoverStore；§4.6.1 UpdateHostContext 的 payload_refs 模式可对照。

- v7.9 新建 `tool_attachment_staging`，字段 `payload_ref` 指向外部 payload；RecordToolResult **允许时**“每个 attachment 先写 content-addressed external payload…并同事务写 staging 行”；**没有**像 UpdateHostContext（owner_table='host_context_snapshots'）或 fork（payload_refs）那样写 `payload_refs`，§8 Cleanup 的引用闭包只检查 item/payload_refs，**不含 `tool_attachment_staging` 表**。
- **反例**：
  1. batch 有两个 call：call1 返回 `view_image` 图（normal storage），`RecordToolResult(call1, attachments=[image])` 同事务写 external payload P、staging S(payload_ref=P)，call1 completed；call2 仍 executing（batch open，未封口；**无 attachment item**，故 P 仅被 staging S 引用；无 payload_refs 行）。
  2. 在 call2 完成前，用户/存储压力触发 `CleanupOldCheckpoints`（或 storage readonly 下的 Cleanup）：P `file_state='referenced'`、无 item/payload_refs 引用 → 被选入 `removed_payload_ids`→pending_delete；ResumeGc 删除 P（或 inline 清体）。
  3. call2 完成/取消 → 封口读取 S，创建 attachment item(payload_ref=P)；P 已 deleted/MISSING_PAYLOAD，模型/读取无法取得 tool image；`gc_runs` 已删证据；封口看似成功但附件缺失。即使 staging 表是“business state”，Cleanup 的闭包仍会误删。若 P 在 batch 未封口期间未进 payload_refs，还可能出现 staging→payload 悬空审计。
- 另：`tool_attachment_staging` 作为 v7.9 新持久业务表，**未出现在状态机/`stateDigest` 字段或排除清单**（当前 stateDigest 只含 items/tool_calls/…；未列 staging）；若 staging 行/consumed_txn 的状态变化不与 call 状态变化同事务/可被比较，digest 不等价性未定义（至少需明确 audit 或纳入 digest）。**P2/P1 关联**。
- **必改**：RecordToolResult 写 external payload 时同事务写 `payload_refs(payload_id, owner_table='tool_attachment_staging', owner_key=staging_id, kind='tool_image')`；或 Cleanup 引用闭包显式包含 `tool_attachment_staging`（`payload_ref` 作为引用）；封口消费 staging → attachment item 后在同事务将 payload_refs owner 迁到 item（或保留 staging 审计引用直到清理），确保 staging payload 永不进 pending_delete；明确 staging 的 GC/孤儿清理（aborted/unknown 未消费）规则；决定 staging 是否进 stateDigest 或列入 audit-only 排除；补“未封口期间 Cleanup→ResumeGc→封口→读取附件”的 external/inline 反例测试、正常无 Cleanup 封口、aborted/unknown staging 清理测试。

### P1-67-2 `CancelRun` 与 `ResolveToolOutcome` 的封口路径没有消费 `tool_attachment_staging`：已 completed 带 tool image 的 call 在这些封口路径丢附件

**位置**：§6 410–413 行（RecordToolResult 封口消费 staging；CancelRun/RecoverStore 共用；ResolveToolOutcome 旧句只追加 output）；§3.5 CancelRun 219–227 行（第 3 步只“全部 calls terminal→按 ordinal 封口（追加 function_call_output items，写 batch sealed）”）；§3.3 ResolveToolOutcome 413 行（all terminal→“封口（append output items ordinal）”）；§7 RecoverStore 439 行（已消费 staging）；§1 第 23 表。

- **反例 A（CancelRun 封口）**：batch call1 已完成并 `RecordToolResult` 带 tool image（staging S1/P1，未封口，call2 executing/pending）；用户 `CancelRun`：call1 completed 保持，call2 pending→aborted(user_cancelled)；全部 terminal → 按 §3.5 CancelRun 第 3 步“同事务按 ordinal 封口（追加 function_call_output items，写 batch sealed）”。**该步骤没有读/消费 staging 建 attachment item**；call1 的 tool image 不进入 transcript（仅 staging 行残留）；封口后不能再由 RecordToolResult 触发（batch sealed），附件永久丢失。§6 第 412 行却声称“CancelRun/RecoverStore 封口时…消费 staging、共用同一逻辑”；§3.5 命令正文未采用该逻辑，两处冲突。
- **反例 B（ResolveToolOutcome 封口）**：batch call1 已完成带 staging S1，call2 执行中→unknown（崩溃/恢复）；之后 `ResolveToolOutcome(call2, outcome='success'/'abandoned')`：call2 变 completed/aborted，全部 terminal → Resolve“封口（append output items ordinal）”。**Resolve 句无 staging 消费**，§6 第 412 行只列 CancelRun/RecoverStore、**完全未提 Resolve**；call1 的 tool image 不建 attachment item。Resolve 路径（user 解决 unknown 后封口）是常见路径，不是边角。
- **反例 C（CancelRun→有 unknown 保持 open）**：CancelRun 后 call2 仍 unknown（未封口）；之后 ResolveToolOutcome 使 call2 terminal → 同上 Resolve 封口丢 call1 staging。
- **反例 D（RecoverStore 后仍 unknown）**：RecoverStore 只消费 completed calls 的 staging；若 batch 有 unknown 保持 open，完成 calls 的 output/attachments 未封口；后续 Resolve 封口时 call1 completed staging 同样需消费；Resolve 缺失→丢。RecoverStore 封口时若 all terminal 则消费（已写）；若仍有 unknown 等 Resolve，Resolve 必须消费。
- **必改**：定义唯一 `sealToolBatch(batchId, txn)` 共用逻辑：对 completed calls 按 ordinal 追加 function_call_outputs 并消费其 staging→attachments（parent output id、ordinal，写 consumed_txn）；aborted/unknown 不建附件；RecordToolResult（all terminal）、**CancelRun**（all terminal 或之后）、**ResolveToolOutcome**（all terminal）、**RecoverStore**（all terminal）全部调用同一逻辑；未封口保持 staging；同步 §3.5 CancelRun 第 3 步、§3.3 ResolveToolOutcome、§7 RecoverStore、§6 第 412 行（加 Resolve）；补 CancelRun、Resolve success/failure/abandoned、Cancel→Resolve、RecoverStore→Resolve、多 completed calls 顺序/幂等/重复封口测试（attachment item 恰一次、staging consumed_txn、不重复）。

### P1-67-3 §11 门禁未关闭（承 66/65；含 §11.10–15）

- 硬约束 pin vs 自动（ordinary user_message/AskUser、`unknown_resolved_success` 不可 pin）；240+ 步不写 working_note 语义 oracle；token/成本真实校准；RDB 真机探针（WAL-reset/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB/soft-hard/保留 8/只读；WorldState/remote/legacy 范围；stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需用户许可后建验证代码）。
- §11.10–15：多模态默认/recentImageUserTurns/imageTokenEstimate/toolOutputInlineBudgetTokens、旧图 marker 诚实策略、`view_image`/tool image 支持（须先修 staging 闭环）、三协议 tool image part、摘要 manifest、ephemeral/originalPath 安全；Host channels/刷新/24k 截断/compactForm/边界、host block 前置 vs 缓存前缀代价；摘要降级 A/B；UI 分页迁移；Fork/revert；`AcceptInput(system_context)` 废弃迁移。
- §11.6 现“v7.9 待 67”；本轮后应更新“v7.8 已 66 复核（5 技术 P1）；v7.9 已 67 复核（2 技术 P1 + §11 门禁）；待下一版”；仍明确未开工。

---

## 2. 残余 P2

1. **P2-67-1 `CompleteAttempt`/`FailAttempt`/`RecordCompactionResult` 先应用 `usageObservations` 再判幂等**：CompleteAttempt 144 行“先按 usageObservations 入账”与 145 行“幂等最先…completed 同 hash→replayed effects=[]”次序冲突；FailAttempt 152 行先应用 observations、153 行幂等签名最先；RecordCompactionResult 157 行先按 usageObservations 走 ObserveUsage、再查终态 same hash→replayed“不重复 usage/事件”。同 response_hash 重试若携带新的/不同的 observation（raw hash 不同），会先落 usage/observation 再返回 replay，违背“replayed 不重复 usage/事件”；应幂等判定先于 observations，或明确只对 new observations 幂等合并例外。
2. **P2-67-2 `ObserveUsage` 细节**：`usage_observations` 仅 UNIQUE(attempt_id,seq)，无 UNIQUE(attempt_id,raw_usage_hash)；幂等靠命令逻辑需 DB 约束/审计；`observation_count` 只在 final ++ 而非总观察数；`seq` 自动/指定/冲突；`isFinal=false` 在 final 后到达/部分乱序；`responseHash?` partial 冲突；`usage_records` final 缺字段用“最近 partial”补齐的选择（seq 乱序/多 partial）；`ObserveUsage` 在 readonly/corruption 下是否允许（usage 审计）。
3. **P2-67-3 `RecordCompactionResult` 迟到/非 armed 细节**：state='prepared' 收到响应只 late_response+usage，未规定持久化 `response_hash`/response_id，后续同 hash 重放/幂等无法判；`delivery_unknown`/`cancelled_unknown` 同 response_hash 先被终态分支返回原结果，与后句“只审计+usage、不改终态”可能冲突；step2 验证前是否已检查 thread active/base/head/summaryProfile（现 step2 列 plan/prefix/tail；§3.4 step10 有）；`complete=false` 后 attempt 状态/error_code/response_hash，capacity failure 的 usage/response_hash 原子性。
4. **P2-67-4 `RecordToolResult` staging 其它**：`tool_attachment_staging` 未进 stateDigest/明确 audit-only 排除（P1-67-1）；未消费的 aborted/unknown staging 行/已写 external payload 清理/审计规则；`attachments` 签名 `sha256?` 可选 vs “sha256 校验必需”；`kind:'file'` 在 staging source 仅 'tool_image' 的语义；`attachments` 多附件 ordinal 顺序/重复；`result_meta_json` 更新时点；`tool_calls.result_meta_json.attachment_ids` 封口后幂等写；Storage `soft=1` 条件仍写“仅当 storage 策略允许（status active、storage_pressure=0；或 soft 下本规则明确禁止 external…）”措辞可再简洁（已无问号）。
5. **P2-67-5 `estimateProjection` 调用点/Arm**：§3.3 Arm 142 行仍以 `actualEstimatedPromptTokens` 为主、compaction `prefix+memory facts+prompt`；未明确 Arm 必须调用 `estimateProjection(E,profile,hostContextView, pending)`（§4.6.2 说 Arm actual 用同一 estimate）；compaction summary 请求不含 host block，但 `request_digest`/`projection_fingerprint` 含 host_context_fingerprint；`Arm` compaction actual 是否应不含 host、`requestDigest` 是否应含 host 需列公式。`projectVisible` 返回 `projectionReport` 是否已含 hostContext 段（§4.6.2 要 projection_report_json 记 host）? `estimateProjection` 组装/合并规则需明确。
6. **P2-67-6 `UpdateHostContext`/`ForkThread` 预检**：`UpdateHostContext` 要带 profile；预检 `estimateProjection(E,profile,newHostView,accepted)` 通过后，才写 external payload/snapshot/state；若写 external 后 DB 事务失败/拒绝，external 文件/临时 payload 的清理/孤儿规则；预检用 acceptedPending 与实际 newHostView 的 materialization；`ForkThread` 预检 uses T2 hostView copied snapshots; good; `UpdateHostContext` 阻塞于 requiresOpaque/projection timeout 的 UX/产品需说明。
7. **P2-67-7 host/summary/cache**：host block 前置使 host 更新时历史前缀缓存全失效（设计接受，成本需验证）；`hostContextFingerprint` 绑定 content hash+label；`host_context_snapshots` payload_refs/Cleanup 已修；fork 复制 T1 latest snapshots（research/62 建议当前工作区重渲染）未变；`host` payload/旧快照清理/共享 workspace。
8. **P2-67-8 读/旧 P2 延续**：`R_user` rank +1 已修；`effectiveDelivery` 顶部/raw_tail 旧 `item_delivery` 文字仍在（§2.2 59–61、§3.4 185）只靠后置“统一用 effectiveDelivery”；§2.4 注仍写旧“尾 user_message/unansweredToolCycle”；§3.4 step9 段落重复仍在（192 行两遍）；`ReadTimelinePage beforeGroupOrdinal` 方向；`ReadItemsPage(raw)` 的“不含 install_artifact?”问号；`ReadHostContext` 分页参数；`ReadPayload` 加密 external 的 offsetBytes/明文/UTF-8/byte-seek；`spill` external full+.spill 双份双计；`design33` v7.9 回归未含 P1-67 staging GC/CancelRun/Resolve；§11.8 仍写“v7.6 重写”、§11.8(e)/§11.11 重复；§11.6/§11.10 更新；research/62 fork re-render。
9. **P2-67-9 `RecordToolResult` staging 与 `CancelRun`/`Resolve` 的 UI/权限**：tool image omitted marker 是否 token/可见结果；staging 表 row 审计/UI；hard/readonly marker 文本；`attachmentOmittedByStorage` 与 full payload marker 的区分已明确但 `fullPayloadOmittedByStorage` 字段位置/JSON 结构可补。

---

## 3. §11.8 / design 33 / research 62-63

- **§11.8 范围重写仍大体诚实**：remote opaque 排除；文件级 rollout 不照搬+ordinal 分页；legacy 有条件排除；WorldState 全套延后/最小 host 纳入；仅 ForkThread；与 research/62 一致；结构校验字段（complete/finishReason/toolCalls/长度）与 usageObservations/ObserveUsage 已写。无“可开工”夸大。
- **design/33** 已更新 v7.9，新增“单实例绑定/INV-RC1 旧句、Complete/Fail usageObservations、单一估算、BLOCKED 全入口、RecordToolResult staging/soft-hard”回归；方向正确，**但未覆盖 P1-67-1/2（staging payload_refs/Cleanup、CancelRun/Resolve 封口消费 staging）**；仍是验证设计（未建代码），不是证据。
- **research/62** fork 重渲染当前工作区未采纳（P2）；**research/63** view_image/tool image 路径已写 §6，但 staging GC/封口完整性仍未闭合（P1-67-1/2）；签名/INV-RC1 旧句已清。

---

## 4. 必须用户裁决 / 真实证据

- 多模态：`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens` 默认；旧图 marker 诚实策略；是否提供模型 payload 读取工具；`view_image` 支持（须先修 staging）。三协议 tool image part、摘要 manifest、ephemeral/originalPath 安全、soft/hard/readonly marker 策略。
- Host Context：channels/刷新/24k 截断；host block 前置（缓存前缀全失效）vs tail 的取舍（已选前置）；fork 是否重渲染当前工作区；host snapshot 旧行/清理；UpdateHostContext 预检拒绝后的 UX/产品确认；AcceptInput(system_context) 废弃迁移；三协议 wire golden。
- 推理：Anthropic official 扩展思考+tool_use 的 requiresOpaqueOnToolReplay/BLOCKED 体验；三协议文本/密文回放；host 更新使全部旧 opaque 失效的处理；thinkingEnabled/reasoningReplayPolicy 默认。
- 读分页：`beforeGroupOrdinal` 方向、raw install flags、ReadHostContext 分页、ReadPayload 加密 external 字节/UTF-8、archived T1 host/version。
- usage：`CompleteAttempt`/`FailAttempt` 观察与幂等先后；ObserveUsage DB 幂等/seq/partial-final/成本重算；RecordCompaction prepared/delivery_unknown response_hash；finishReason 归一化；非 armed/迟到/无 usage unknown；容量失败原子性；`RecordToolResult` staging 的 `payload_refs`/Cleanup 与 cancel/resolve 封口（P1）。
- spill：external full + `.spill` 双份双计预算；hardLimit/只读下新写；workspace 清理恢复。
- 既有：硬约束 pin vs 自动；working_notes oracle；token/成本校准；RDB 真机探针（当前无连接设备）；存储 256MiB/soft-hard/保留8/只读；stateDigest 固定向量/O(N)/ArkTS 验证代码许可；§11.8 范围/Fork-only/摘要降级 A/B/§11.10–15。

---

## 5. 结论

- **P0：0**。
- **技术性 P1：2 条（P1-67-1/2）**：staging payload 未入 payload_refs/Cleanup 闭包（staging 期间被 GC，封口 MISSING）；CancelRun/ResolveToolOutcome 封口不消费 staging（tool image 丢失）。两者都是 P1-66-5 staging 的闭环缺口。
- **门禁 P1：1 条（P1-67-3）**：§11 门禁未过（含 §11.10–15）。
- **是否仍阻塞开工：是。** 66 的 5 条技术 P1 已主体关闭（P1-67-1/2 是 staging 实现的剩余缺口，须在规格冻结前修）；§11 门禁与用户裁决未过。**本文件不是通过证书，不建议现在开工。**

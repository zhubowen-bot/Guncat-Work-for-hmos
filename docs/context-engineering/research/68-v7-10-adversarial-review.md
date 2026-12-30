# 68 — Lean v7.10（design/32 @`a8f447b`）独立红队复审：67 号关闭度与残余

时间：2026-12-31 UTC（Round 31）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `a8f447b`，正文 v7.10，541 行）；`design/33-validation-system-design.md`（227 行）；`research/67-v7-9-adversarial-review.md` 已归档。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.10 对 67 号的 2 条技术 P1 已按核心修正——**P1-67-1 关闭**：RecordToolResult 在写 `tool_attachment_staging` 的同事务写 `payload_refs(owner_table='tool_attachment_staging')`，staging 表与 payload_refs 纳入 Cleanup/ResumeGc 闭包；`stateDigest` 新增 `tool_attachment_staging`（含 consumed 布尔）并升 `v7_state_digest_4`；**P1-67-2 关闭**：新增唯一 `sealToolBatch(batchId,txnId)`，RecordToolResult 最后回执、CancelRun、ResolveToolOutcome、RecoverStore 四处均调用，完成 completed calls 的 staging 消费→attachment items、aborted/unknown 不消费、payload_refs 迁移、幂等 no-op。P2 多数同步：CompleteAttempt/FailAttempt/RecordCompactionResult 终态同 `response_hash` replay 先于 observations；`usage_observations UNIQUE(attempt_id, raw_usage_hash)`；ObserveUsage partial-after-final 忽略/readonly 策略；Arm 显式 `estimateProjection`；stateDigest v4/§11.6 状态；design33 v7.10 回归。

**未发现新的非门禁技术 P0/P1（P0=0，技术性 P1=0）。仍阻塞开工的唯一 P1 为 §11 门禁（P1-68-1）**；另有一批 P2（见 §2），不改变“仍阻塞”的结论。本文件不是通过证书。

---

## 0. 67 号 P1/P2 关闭度

| 67 项 | v7.10 处理 | 判定 |
|---|---|---|
| P1-67-1 staging payload_refs/Cleanup 闭包/stateDigest | §6 408：RecordToolResult 写 staging 同事务写 `payload_refs(payload_ref, owner_table='tool_attachment_staging', owner_key=staging_id, kind='tool_image')`；`sealToolBatch` 为 attachment items 写 `payload_refs(owner_table='items', owner_key=attachment_item_id, kind='attachment')`，staging 行/payload_refs 保留审计；§4.6/§8 Cleanup 按 payload_refs 闭包；§7 stateDigest 新增 `tool_attachment_staging` 按 staging_id 排序、含 `{...consumed_txn IS NOT NULL as consumed}`，版本 `v7_state_digest_4`；sha256 必须由 host 计算否则 INVALID_ATTACHMENT | **关闭**；staging 未消费审计清理/废弃 staging 为 P2 |
| P1-67-2 CancelRun/Resolve 封口不消费 staging | §6 新增唯一 `sealToolBatch(batchId,txnId)`：RecordToolResult/CancelRun/ResolveToolOutcome/RecoverStore 全 terminal 时均调用；按 call ordinal 追加 outputs，对 completed call 读取 staging 按 ordinal 建 attachment items（parent output、payload_refs('items')、consumed_txn）、aborted/unknown 不消费、batch sealed、幂等 no-op；§3.5 CancelRun 第 3 步、§3.3 ResolveToolOutcome、§7 RecoverStore 均已改调 `sealToolBatch` | **关闭**；§6 旧句“CancelRun/RecoverStore”为 P2 文字残留 |
| P2 终态幂等先于 observations | CompleteAttempt 144 行“只对已终态且同 response_hash→replayed，不应用新 observations/usage；否则 apply observations”；FailAttempt 152 行同；RecordCompactionResult 157 行先查终态同/异 hash，再处理未终态 observations；`ObserveUsage` unique raw hash | **主体关闭**；FailAttempt 签名无 responseHash、Record step1 旧分支重复为 P2 |
| P2 ObserveUsage UNIQUE/partial-after-final/readonly | `usage_observations` 加 `UNIQUE(attempt_id, raw_usage_hash)`；partial-after-final 忽略并审计（标 ignoredPartial=true）；storage readonly 允许 ObserveUsage、corruption/other 拒绝；final cost 重算一次 | **主体关闭**；`ignoredPartial` 无处落库/`observation_count` 为 P2 |
| P2 Arm 显式估算/compaction summary | Arm 142 行：turn 必须 `estimateProjection(covered E, profile, currentHostContextView, [])`；compaction 用 committed plan/promptSpec 的 prefix+memory facts+prompt 独立估算（不含 host）；blocked 先返回 BLOCKED | **关闭**；compaction summary 与 host fingerprint digest 关系为 P2 |
| P2 stateDigest 版本/title/§11.6 | v7_state_digest_4；§7/INV-R1/标题 v7.10；§11.6 写明 v7.9 已 67 复核、v7.10 待 68 | **关闭**；本轮后 §11.6 更新为 68 已复核 |
| P1-67-3 §11 门禁 | 仍未关闭（§11.10–15 等） | **仍开放**→P1-68-1 |

---

## 1. 门禁 P1（唯一剩余 P1）

### P1-68-1 §11 用户/证据门禁仍未关闭（承 67/66/65）

- 硬约束产品策略：普通用户消息/AskUser 显式 pin vs 自动识别（`unknown_resolved_success` 不可 pin）；240+ 步不写 working_note 语义 oracle；token/成本真实校准（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）；RDB 真机探针（WAL-reset/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB/soft-hard/旧 checkpoint 保留 8/硬上限只读与告警；WorldState/remote opaque/rollout/legacy 范围；stateDigest 固定向量/O(N)/持久化/store 真机/ArkTS 可执行验证（需用户许可后建验证代码）。
- §11.10–15 新增/持续项：多模态默认（`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens`）、旧图诚实 marker、`view_image`/tool image 支持（staging 已闭环，仍需 golden/真实工具）、三协议图片/文件/tool image part、摘要 attachment manifest、`ephemeral/originalPath` 安全、soft/hard/readonly 工具图片省略策略；Host channels/刷新/24k 截断/compactForm/边界、host block 前置（缓存前缀全失效）vs tail、fork 复制 T1 快照 vs 按当前工作区重渲染；摘要输入降级 A/B（§11.13）；UI 分页迁移（§11.14）；Fork/revert 语义（§11.11）；host 与 synthetic 归类（§11.15）；`AcceptInput(system_context)` 废弃迁移。
- §11.6 现“v7.9 已 67 复核发现 2 条 staging 闭环技术 P1（payload_refs 闭包、CancelRun/Resolve 封口消费）；v7.10 已修订…待红队复核 68”；本轮后应更新“v7.10 已 68 复核：0 P0，0 非门禁技术 P1，§11 门禁未过；仍需用户裁决与可执行验证；未开工”。

---

## 2. 残余 P2

1. **P2-68-1 幂等分支文本重复/签名缺口**：
   - CompleteAttempt 144 行新“幂等最先…终态同 hash→replayed/否则应用 observations”之后，145 行仍保留旧“幂等最先：completed 且 response_hash 相同→replayed；不同→冲突审计”；旧句只覆盖 completed，新句覆盖终态；建议删旧句/统一。
   - FailAttempt 152 行称“相同 failure 签名/response_hash 已终态→replayed”，但 153 行幂等签名 `(attemptId,failureClass,errorClass,errorCode,contextOverflow)` **没有 response_hash**（FailAttempt 输入也无 responseHash）；“response_hash”比较无字段可依；若两次失败同 error 但不同 provider 响应，后一次按签名 replay、不记 usage/observation。需明确 fail 的 response_hash 从 `usageObservations[]` 取还是增加字段，或删“response_hash”措辞。
   - RecordCompactionResult 157 行首段已先按终态同/异 hash 处理，之后又保留“再处理未终态：先按 usageObservations…再查 state：若已终态 same→replayed、diff→…、prepared→…、delivery_unknown→…”的**重复分支**；同一终态逻辑两套（目前终态被首段提前 return，但文本冗余/易漂移）；建议合并成唯一“终态查 hash（先）→非终态 observations→state 分支”。
   - 这些是 P2 文本/字段一致性，不改变功能结论。
2. **P2-68-2 `ObserveUsage` `ignoredPartial` 无落库字段/计数口径**：
   - ObserveUsage 写“partial 在已有 final 后到达→不覆盖 final，仅追加 observation 审计并**标 ignoredPartial=true**”，但 `usage_observations` 表字段只有 `source,...is_final,provider_response_id,raw_usage_hash,created_at`，**没有 ignored_partial 列**；需增列/放 raw_usage_hash 之外的审计（如 event 或 `ignored_partial INTEGER`），否则“标 ignoredPartial”不可持久化/审计。
   - `observation_count` 只在 final 分支++；partial 观察是否计数未写（通常 observation_count 应为该 attempt 的 observation 总数）；`seq` 自动/给定冲突、partial-after-final 后 `usage_records` 是否保持 final 的 `incomplete_usage` 等建议明确。
3. **P2-68-3 `RecordCompactionResult` 迟到/非 armed 响应 + response_hash**：
   - state='prepared' 收到迟到响应“记录 late_response 幂等事件 + usage 入账，不改变 prepared”，**未规定持久化 response_hash/response_id**（也不改变 attempt state），后续同 hash 重放/审计无法识别；`delivery_unknown`/`cancelled_unknown` 同 hash 先被首段终态分支返回原结果，与后句“只审计+usage、不改终态”可能冲突。需明确迟到 response_hash 存放（events 或空列）与幂等键。
   - `RecordCompactionResult` step2 完整校验前是否重验 thread active/base generation/current checkpoint/head/summaryProfile 字段（§3.4 step10 有；step2 只列 plan/prefix/tail）；容量失败（install precheck）与 response_hash/usage 的原子性边界（同事务/先 usage 小事务）建议列明。
4. **P2-68-4 `sealToolBatch` 旧句/未消费 staging**：
   - §6 第 412 行仍写“工具在 **CancelRun/RecoverStore** 封口时…共用逻辑（§7）”，未列 ResolveToolOutcome；后文新 `sealToolBatch` 已列四个（Record/Cancel/Resolve/RecoverStore）；建议删/改旧句。
   - `tool_attachment_staging` 行/`payload_refs` 在 seal 后保留审计；payload_refs staging 重新保留，故工具图片 payload 永久受保护（与 raw attachments 永久根一致）——storage 成本需明确接受；aborted/unknown 不消费 staging“若有则不消费，审计/清理记录”：staging 在现有流程只有 completed calls 才写，aborted/unknown 不会有；若有历史/异常 staging，`Cleanup`/`P2` 清理未定义。
   - `tool_attachment_staging.payload_ref` 命名 vs `payload_refs.payload_id`；`sealToolBatch` 建 attachment item 写 `payload_refs(owner_table='items')` 时 staging refs 未删除（审计保留）；stateDigest 含 staging `consumed` bool 但 payload_refs staging 保留；建议明细/审计读模型覆盖。
5. **P2-68-5 `RecordToolResult` 小项**：
   - 签名 `attachments?:[{..., sha256?}]` 仍把 sha256 标可选，而正文“sha256 校验必需、缺失→INVALID_ATTACHMENT”；把签名改 `sha256` 必填或写明可选由 host 计算。
   - RecordToolResult 的 `payload_refs` staging 写、封口 `sealToolBatch` payload_refs items 写已对齐；但 §6 line 410 旧详细封口段仍存在（未提 sealToolBatch），与后文统一 `sealToolBatch` 两段并行；建议仅保留一处并指向唯一函数。
6. **P2-68-6 `R_user`/effectiveDelivery 旧文字**：§4.5.1 R_user 排名 +1 已修；§2.2 顶部 visibleHistory 已改用 effectiveDelivery（v7.10 已改），但 **§3.4 raw_tail 第 185 行仍写“过滤 item_delivery excluded”**；§2.4 注/§3.4 其他旧 `item_delivery` 句可同步；§3.4 step9 段落仍重复两遍（“要求 projectedTokens<=hardWindow…若超…”重复），清理。
7. **P2-68-7 `Arm`/compaction summary**：Arm turn 已显式 `estimateProjection(covered E, profile, currentHostContextView, [])`；compaction `actualEstimatedPromptTokens` 仍是 `plan/promptSpec` prefix+memory+prompt 独立估算（合理，summary 不含 hostLatestBlock），但 `request_digest`/`projection_fingerprint` 对 compaction 仍含 `host_context_fingerprint`；host 更新阻断 prepared（UpdateHost pre）+ 二重防线，故不会 STALE，但 compaction attempt 的 digest 与摘要实际请求（不含 host）不一致；建议明确 compaction digest 是否应排除 host 或文档说明“仅二重防护”。
8. **P2-68-8 Host/UpdateHost 细节**：`UpdateHostContext` 预检用 `estimateProjection(E,profile,newHostView,accepted)`/`projectVisible`；若预检失败在任何 snapshot/event/state 写入前（已写），但命令需先为 external payload 写文件/payload？预检若在写 external 前，blocked 无需写；若先写 payload 后预检失败则 orphan——建议明确预检在写任何 payload/文件之前；`UpdateHost` 强制带 profile 的新签名迁移；host block 前置使 host 更新时历史缓存前缀全部失效（§4.6.2 接受，成本需真机/性能验证）；`UpdateHostContext` 不可在 requiresOpaque 旧 reasoning + 新 host 变化时成功（预检 BLOCKED），用户改 profile/new session，需产品接受；fork 仍复制 T1 最新 snapshots（research/62 建议当前工作区重渲染）为 P2；`hostContextFingerprint` 绑定 content hash+label，已关闭 P1-65-13。
9. **P2-68-9 `ObserveUsage` 其余**：`usage_observations` UNIQUE(attempt,raw_usage_hash) 已加；`ignoredPartial` 字段缺（P2-68-2）；final cost 重算一次；`usage_records` 的 final 缺字段用最近 partial 补齐、“最近”按 seq 还是到达顺序、partial-after-final 忽略后 observation_count/审计；readonly policy 已写（storage readonly 允许小审计写，corruption/other 拒绝）；`usage_records` `usage_source='provider_error'` 等。
10. **P2-68-10 读/旧 P2 延续**：`ReadTimelinePage` `beforeGroupOrdinal` 与“最新 group=0 递增”的方向；`ReadItemsPage(raw)` 的“不含 install_artifact?”问号；`ReadHostContext`“除非分页参数”未列参数；`ReadPayload` 加密 external 的 `offsetBytes`（密文/明文）、UTF-8、byte-seek；`spill` external full+.spill 同内容双份双计预算；`stateDigest` 固定向量/O(N)；`§11.8` 仍称“v7.6 重写”、§11.8(e)/§11.11 重复；§11.6/§11.10 本轮后更新；research/62 fork 重渲染未采纳；`design33` 仍为验证设计（未建代码），未覆盖 P2-68-1..9。
11. **P2-68-11 `RecordCompactionResult` 幂等/失败细节**：终态同 hash replay 不应用新 observations/usage（符合 P2 修复）；终态不同 hash 应用 observations/usage；`prepared`/`delivery_unknown` 迟到 response_hash 持久化未定；`complete=false`/invalid finish/too long/toolCalls 分支 attempt→failed_validation + response_hash + usage 已写；容量失败“failed_validation error_class capacity + response_hash/usage/event”；`usageObservations` 先/后终态 replay 以首段为准，旧重复段建议删。
12. **P2-68-12 文档/版本**：`INV-HC1` 仍标 v7.8、`INV-SP1` 标 v7.7、`INV-MM1` v7.7、`INV-RC1` v7.9（内容已）等版本标签可选统一；`§11.8` 仍“v7.6 重写”下标/§11.8(e)与§11.11重复；`§11.6` 待 68 更新；`design/33` 已加 v7.10 回归（staging 保护/sealToolBatch 多路径/幂等先于 observations/stateDigest staging），方向正确，仍未执行。

---

## 3. §11.8 / design 33 / research 62-63

- **§11.8 范围重写仍诚实**：remote opaque 排除；文件级 rollout 不照搬+ordinal/thread_version 读分页；legacy 有条件排除；WorldState 全套延后/最小 host 纳入；仅 ForkThread；与 research/62 一致；结构校验（complete/finishReason/toolCalls/长度）、usage-on-response/ObserveUsage、host snapshot 前置、staging/sealToolBatch 等已补。无“可开工”夸大。
- **design/33** 已更新 v7.10，并加“staging 保护/`sealToolBatch` 多路径/幂等先于 observations/stateDigest staging”回归；方向正确；仍未建代码/未执行，不能作为执行证据；需在未来补 P2-68-1..12 的测试。
- **research/62** fork 重渲染当前工作区建议仍未采纳（P2）；**research/63** view_image/tool image 已写 §4.5.1/§6，staging GC/seal 已闭合（p1 清除）；签名/INV-RC1 旧句已清。

---

## 4. 必须用户裁决 / 真实证据

- 多模态：`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens` 默认；旧图 marker 诚实策略；是否提供模型 payload 读取工具；`view_image` tool image 支持（staging/GC 已闭环，仍需三协议 golden/真实工具样本）或 v1 禁用；三协议 tool image part；摘要 attachment manifest；`ephemeral/originalPath` 安全；soft/hard/readonly marker 产品确认。
- Host Context：channels/刷新/24k 截断；host block 前置（缓存前缀全失效）vs tail（旧推理前缀）的取舍；fork 是否按当前工作区重渲染而非复制 T1 snapshots；host snapshot 旧行/清理；UpdateHostContext 预检失败 UX；`AcceptInput(system_context)` 废弃迁移；Responses `developer_prefix`/Completions·Anthropic `system_suffix` wire golden。
- 推理：Anthropic official 扩展思考+tool_use requiresOpaqueOnToolReplay/BLOCKED 体验；三协议文本/密文回放；host 更新使全部旧 opaque 失效的处理；thinkingEnabled/reasoningReplayPolicy 默认。
- 读分页：beforeGroupOrdinal 方向、raw install flags、ReadHostContext 分页、ReadPayload 加密 external 字节/UTF-8、archived T1 host/version。
- usage：FailAttempt response_hash 字段/幂等；ObserveUsage ignoredPartial 字段/observation_count/seq/partial-after-final；RecordCompaction prepared/delivery_unknown response_hash；finishReason 归一化；非 armed/迟到/无 usage unknown；容量失败原子性。
- spill：external full + `.spill` 双份双计预算是否接受/避免双写；hardLimit/只读新写；workspace 清理恢复。
- 既有：硬约束 pin vs 自动；working_notes oracle；token/成本校准；RDB 真机探针（当前无连接设备）；存储 256MiB/soft-hard/保留8/只读；stateDigest 固定向量/O(N)/ArkTS 验证代码许可；§11.8 范围/Fork-only/摘要降级 A/B/§11.10–15。

---

## 5. 结论

- **P0：0**。
- **技术性 P1：0**（P1-67-1/2 已关闭；本轮未发现新的非门禁技术 P1）。
- **门禁 P1：1 条（P1-68-1）**：§11 用户/证据门禁（含 §11.10–15）未过。
- **是否仍阻塞开工：是**，但阻塞源已从“技术性 P1 多条”收敛为**仅 §11 门禁与用户裁决 + 残余 P2**；这不等于通过——§11 的执行验证/真机 RDB/真实 token 校准/工具回执/产品裁决未闭合，且 P2 仍有需要清理/确认项。**本文件不是通过证书，不建议现在开工。**

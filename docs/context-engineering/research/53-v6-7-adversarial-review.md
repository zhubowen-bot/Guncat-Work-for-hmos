# 53 — Lean v6.7（design/32 @`bf86c86`）独立红队复审：52 号关闭度与残留反例

时间：2026-12-31 UTC（Round 20）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `bf86c86`，revision `5a2b3fac...`，378 行，正文 v6.7）
依据：`research/52`（本人上一轮）、`research/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.7 对 52 号的核心修订有效——**P1-52-1 的主体已关闭**：§7 第 297 行把 external GC 从 RecoverStore 单事务剥离为独立 `ResumeGc` + `internal:gc` 小事务；`stateDigest` 的 payloads 只含 `{payload_id,kind,storage,content_hash,size_bytes}`（明确排除 file_state/external_path）；`Cleanup` 的首次 effects 含 `GCExternalPayloads`，`deriveSafeEffects` 在正常/postRecovery 路径均可补发（corruption/other 禁）；`gc_runs.freed_bytes` 由 GC 小事务累加；`recovery_runs` 不再记 GC。**P2 的 ForkThread 预算预检、tombstone reason refs 哈希化/≤8KiB、M_new/M_T2 指针去 item id、readonly_cause CHECK、版本标签/§11.6 状态**也已处理。**但仍有 2 条 P1（均属 P1-52-1 的残留文本/矩阵）+ §11 门禁（P1-53-3）**：**§8 第 331 行 Cleanup 段仍是旧文本，与 §7/stateDigest 在“删除 payload vs pending_delete”“RecoverStore 重试 vs 仅 ResumeGc”“file_state 入 digest vs 排除”三处直接矛盾**；**`ResumeGc` 未列入 §8 storage readonly 的允许命令矩阵**（§7 说 storage readonly 允许）。P0 为 0；**仍阻塞开工**（P1-53-1/2 需修，§11 未过）。本文件不是通过证书。

---

## 0. 52 号 P1/P2 关闭度

| 52 项 | v6.7 处理 | 判定 |
|---|---|---|
| P1-52-1 external GC 与 RecoverStore 单事务/digest | §7 第 297 行：RecoverStore 单事务、不 unlink/不改 payload；外部删除仅由 `ResumeGc({payloadIds?})`（orchestrator/`GCExternalPayloads` effect）执行；per-payload unlink/ENOENT→小事务 `file_state='deleted'`+event+`gc_runs.freed_bytes`+=file size，`internal:gc` ledger，CommitUnknown 重查/重试；`readonly_cause='storage'` 允许、corruption/other 禁止；§7 stateDigest payloads 仅 `{payload_id,kind,storage,content_hash,size_bytes}`，排除 file_state/external_path；RecoverStore 不 GC；recovery_runs 不记 GC；deriveSafeEffects 正常/postRecovery 均可 GCExternalPayloads（corruption/other 禁） | **主体关闭**；但 §8 Cleanup 段未同步 → P1-53-1；ResumeGc 未入 §8 矩阵 → P1-53-2 |
| P1-52-2 §11 | §11.6 更新为“v6.6 已 52 复核（0 P0，2 P1）；v6.7 修订待红队复核 53”；§11.1-5/7/8 未关闭 | **未关闭** → P1-53-3 |
| P2-52-8 ForkThread 预算 | §2.3 第 71 行前置：计算 T2 派生向量 + M_T2 投影估算 + system/tools/pending accepted ≤ hardWindow，否则 BLOCKED_CONTEXT_CAPACITY 且不修改任何状态 | **关闭** |
| P2-52-10 tombstone reason | §8 第 331 行：reason=canonicalJson({text_sha256,refs:[{itemId,quoteSha256}],authority,bytes,retired_reason})（≤8KiB，refs 哈希） | **关闭** |
| P2-52-7 M_new/M_T2 指针不含 item id | §3.4 第 179 行 M_new 与 §2.5 第 98 行 M_T2 指针均为“原文见上下文保留的该 user 消息（不重复全文）”，无 source item id | **关闭** |
| P2-52-6 readonly_cause CHECK | §1 第 22 行 `CHECK(status='readonly' OR readonly_cause IS NULL)`（active => cause NULL）；未强制 readonly => cause 非 NULL | **基本关闭**（反向 CHECK 见 P2-53-1） |
| P2-52-5 §11.6 状态 | 更新为 v6.6 已 52、v6.7 待 53 | 按轮次正常（P2-53-4） |
| P2-52-1 GC 小事务问号/CommitUnknown | §7 第 297 行重写：已 committed 不重复；未 committed 可同 txnId 重试（unlink 幂等、UPDATE 条件 pending_delete；已被别路径改 deleted 则幂等成功） | **关闭** |
| P2-52-2 other 只读与 GC | §7 第 297 行“readonly_cause NOT IN('corruption','other')”；§8 第 329 行 corruption/other 拒绝 ResumeGc/写 | **关闭** |
| P2-52-3 维护性 file_state 与 digest | §7 第 297 行/stateDigest 第 310 行排除 file_state/external_path；`gc_runs.freed_bytes` 不在 digest | **关闭（§7/§10）**；§8 旧句残留 → P1-53-1 |
| P2-52-4 性能 | 未变；O(N) 每 commit/恢复 | 记录（P2-53-2） |
| P2-52-11 freed_bytes | §7 第 297 行：Cleanup 初始 freed_bytes=0；ResumeGc 按实际文件 size += | 基本（ENOENT/内联口径见 P2-53-3） |
| P2-52-12 正常 GC effect 丢失 | §7 第 285 行正常/恢复均可补发 GCExternalPayloads；Cleanup 首次 effects 含 | **关闭** |
| P2-52-13 recovery actions | RecoverStore 不再记 GC；actions 不含 GC；≤16KiB | **关闭** |
| P2-52-14 external_path 入 digest | 已排除 | **关闭** |
| P2-52-15 retained ids | 未变 | 记录（P2-53-5） |
| P2-52-16 scope/audit | 未变 | 记录 |

---

## 1. 剩余 P1

### P1-53-1 §8 第 331 行 Cleanup 段未同步 §7/stateDigest：三处直接矛盾（payload 删除 vs pending_delete、RecoverStore 重试、file_state 入 digest）

- **前置状态**：§7 第 297 行已定：Cleanup **只把待删 payload 标记 `file_state='pending_delete'`**、`gc_runs.freed_bytes` 初始 0；真正 external 删除只由 `ResumeGc` 做（unlink/ENOENT→小事务 `file_state='deleted'`）；RecoverStore **不执行 unlink/不改 payload 行**；`stateDigest` payloads **排除 file_state/external_path**。但 §8 第 331 行仍是 v6.6/old 文本：
  - “仅删除……的 install_artifact items（summary/memory_context）**及其 payload**（payload_refs 闭包检查……）”——与“Cleanup 把选定 payload 的 `file_state='pending_delete'`（不删除行）”矛盾；若 payload 行随 Cleanup 删除，§7 的 `ResumeGc` 已无 pending_delete 行可 UPDATE，`GCExternalPayloads{payloadIds}` 指向不存在的 payload；若行保留待 GC，则“删除其 payload”不成立。
  - “失败/崩溃→保持 pending_delete；**下次 open/RecoverStore/GC 幂等重试**”——§7 明确 RecoverStore 不做 unlink/不改 payload 行，重试只由 `ResumeGc`（deriveSafeEffects/GCExternalPayloads）执行；§8 仍承诺 RecoverStore 重试。
  - “**`file_state` 已纳入 stateDigest，GC 结果事件不改变 digest 的语义等同性判定（file_state 改变会改变 digest，属真实状态变更）**”——与 §7 第 297 行/§10 第 310 行“排除 file_state/external_path，GC 小事务不改业务 digest”直接相反。
- **触发**：任何 Cleanup（删除旧 checkpoint 的 install_artifact items）或 GC；实现者按 §8 会删除 payload 行/期待 RecoverStore 重试/把 file_state 纳入 digest，与 §7 的 ResumeGc/internal:gc 方案冲突。
- **问题**：
  1. **清理目标自相矛盾**：旧 install_artifact 的 M/S payload 通常是 inline（§3.4 M_new/S_new inline），`Cleanup` 删除 item 后其 payload 若立即删除，则无 pending_delete/无法走 ResumeGc；若外部 full payload 永不删（§8 同段），**Cleanup 到底给哪些 external payload 打 pending_delete、`removed_payload_ids` 包含什么、`gc_runs.freed_bytes` 统计哪部分，未定义**。external GC 可能没有真实目标，或目标与删除语义冲突。
  2. **RecoverStore 重试承诺与 §7 矛盾**：按 §8，CommitUnknown/崩溃后 RecoverStore 应重试 unlink；按 §7 RecoverStore 单事务不 unlink；实际只靠 actor 启动/orchestrator deriveSafeEffects 的 GCExternalPayloads；若两者都没触发，pending_delete 永远留在 §8 方案。
  3. **stateDigest 语义相反**：§8 说 file_state 改变会改变 digest → 回到 P1-52-1 的“无关已提交事务 INVALIDATED”；§7/§10 刚排除它。两处文字必有一处错。
- **必须修订**：用同一口径重写 §8 第 331 行 Cleanup 段：
  - 只删除旧 install_artifact **items**；其 payload 若 inline 可随 item/payload_refs 删除（并计 freed_bytes）；若 external 则只标 `file_state='pending_delete'`、纳入 `removed_payload_ids`/`GCExternalPayloads`，不删行；明确哪些 payload 是 external、`removed_payload_ids` 只含 pending_delete 的外部 payload、`freed_bytes` 初始 0 后续由 ResumeGc 累加（inline 删除可即时计入或分开列）。
  - 删除“RecoverStore 重试”表述，改为“仅 `ResumeGc`（deriveSafeEffects/GCExternalPayloads/启动 GC）重试”；或若要让 RecoverStore 重试，则改 §7 并回到多事务方案（与 P1-52-1 决策一致）。
  - 删除“file_state 已纳入 stateDigest/改变 digest”，改为 §7/§10 的排除口径；文件可用性由 GC/读取检查与 gc_runs/events 审计。
  - 明确 full payload 永不自动删与 external GC 目标的关系（哪些可 pending_delete）。
- 备注：本项是 §8 第 331 行旧段未随 v6.7 更新；核心修正已在 §7/§10，故为 P1 文本/目标不一致，不是新架构回归。

### P1-53-2 `ResumeGc` 未列入 §8 storage readonly 允许命令矩阵，与 §7“storage readonly 允许 ResumeGc”矛盾

- **前置状态**：§7 第 297 行明确：“`readonly_cause='storage'` 允许 `ResumeGc`（释放空间）；`readonly_cause='corruption'|'other'` 禁止 `ResumeGc`/unlink”。§8 第 327-328 行：“所有命令前置/committer 统一检查 status”；**storage readonly 允许的维护/控制面/恢复写**清单为：`CleanupOldCheckpoints`、`EraseConversation`、`RecoverStore`/`ClaimEpoch`/`txn_ledger`、`CancelRun`、`EndRun`、`FailAttempt`、`ResolveDeliveryUnknown`、`ResolveToolOutcome`、`CancelInput`、`ExcludeInput`、`ClearCompactionRequest`、`RecordToolResult`——**没有 `ResumeGc`**（也没有 `GCExternalPayloads`）。§8 第 329 行 corruption/other 拒绝清单只列 Export/Erase/Reset/查询，**也未提 ResumeGc**。
- **触发**：会话因 hardLimit 进入 `status='readonly'`（storage 只读）；`CleanupOldCheckpoints` 已把 payload 标 pending_delete；`GCExternalPayloads`/`ResumeGc` 需要执行以释放外部文件，使 usage<soft 恢复 active（§8 第 329 行 Cleanup 成功后必须重测）。
- **问题**：§8 的“所有命令统一检查 status”+允许清单不含 `ResumeGc`，实现者会拒绝它 → **storage readonly 下无法 unlink/置 deleted、无法释放空间**，与 §7 第 297 行“storage readonly 允许 ResumeGc（释放空间）”及 Cleanup 后恢复 active 的目标冲突；若将 `ResumeGc` 当内部命令豁免，又未在 §8 说明。`storage_pressure`/active 下可运行；仅 storage readonly 边界矛盾。
- **修订**：把 `ResumeGc`（及 `GCExternalPayloads` 维护删除）加入 §8 storage readonly 允许清单（并明确它只能由 `pending_delete` 驱动、不新建业务行、不计业务增长）；corruption/other 仍拒绝；§8 第 329 行 corruption/other 拒绝清单可加“ResumeGc”（或明确不在允许集）；与 §7 第 297 行保持一致。

### P1-53-3 §11 未关闭的产品/证据门禁（同 48-52）

- §11.1 硬约束产品策略；§11.2 240+ 步不写 note oracle；§11.3 Guncat verified_fact/artifact_hint 工具回执实查；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围；§11.6 仍写“v6.7 修订待红队复核 53”（本文件后需更新）。
- **仍未关闭**；即使 P1-53-1/2 修完，仍需用户裁决 + 真机/真实数据证据才可谈开工。design 自列阻塞，本文件同意。

---

## 2. 残余 P2

- **P2-53-1 `readonly_cause` 反向 CHECK**：§1 第 22 行只有 `CHECK(status='readonly' OR readonly_cause IS NULL)`（active 时 cause 必 NULL），未约束 `status='readonly' => readonly_cause IS NOT NULL`；legacy/异常路径可有 readonly+cause NULL，Refresh 规则“仅 status active 或 cause='storage'”会不自动更新（安全但状态语义模糊）；补反向 CHECK 或明确 NULL 表示只读不可自动恢复。
- **P2-53-2 `stateDigest` 性能/O(N)/固定向量**：仍未测；payloads 已瘦身；每 commit/恢复遍历 items/payloads/refs/facts/attempts/tool_calls；240+ 步 P95 预算；测试固定向量。
- **P2-53-3 `gc_runs.freed_bytes` 口径**：Cleanup 初始 0；ResumeGc 按实际文件 size +=；ENOENT（文件已不存在）时 size 取原 `payloads.size_bytes` 还是 0？inline payload 删除是否计 freed_bytes？多批 GC/GC 小事务 CommitUnknown 重试时是否重复累加（按 ledger 防重）？需写清；`gc_runs` 审计“实际释放”与“承诺释放”。
- **P2-53-4 §11.6 状态**：本 53 后更新为“v6.7 已 53 复核（0 P0，3 P1?）/待修”；当前仍待 53。
- **P2-53-5 `retained_item_ids_json` 语义**：压缩安装=`vector 全部 ids`；fork=`vector 中 raw ids`（不含 M_T2/旧 summary）；审计读模型需说明；不影响行为。
- **P2-53-6 `M_new`/`M_T2` 指针定位**：已去掉 item id；模型凭“原文见上下文保留的该 user 消息”寻找后文原文；若原文在 raw_tail 末尾、有多条相似 user 消息，定位可能歧义；可选在指针写可见序号/位置或保留原文+去重（现设计按 token 省）；需实测。
- **P2-53-7 `ForkThread` 预算预检的估算对象**：§2.3 第 71 行“T2 派生向量 + M_T2 的投影估算 + system/tools/pending accepted 输入”需说明是否含 `T_tail`/raw_suffix/raw_prefix 全量、是否用 `projectVisible`/`estimateProjection` 同一函数；pending accepted 未物化，估 token 来源；若估算偏差，T2 仍可能首次 Prepare BLOCKED；与主预算口径对齐。
- **P2-53-8 `fact_pruned` reason JSON**：refs 用 `{itemId,quoteSha256}` 哈希、≤8KiB；`reason` 列无 DB CHECK，需写入时强制；`fact_events` 与 `gc_runs` 的 tombstone 一致性；`quoteSha256` 与 `fact_events.reason` 审计可复算否。
- **P2-53-9 `Cleanup` 的 `GCExternalPayloads` 首次 effects 与正常 derive 的幂等/顺序**：Cleanup 正常提交首次 effects 派发 GCExternalPayloads；orchestrator 每次 submit 后 deriveSafeEffects 正常路径也可补发；两处都派生不应重复 unlink（ResumeGc 幂等/ledger）；需 at-most-once/幂等说明；若 Cleanup 失败/未提交，不应派发 GCExternalPayloads；若 pending_delete 已存在，正常 derive 会清理——是否只在 Cleanup 后？§7 第 285 行“正常或 postRecovery 路径补发 GCExternalPayloads（仅当存在 pending_delete 且 readonly_cause 非 corruption/other）”，任何 submit 后都可能触发；与“Cleanup 首次 effects”双路径；幂等可接受但需测试。
- **P2-53-10 `ResumeGc` 命令契约**：`{payloadIds?}` 可选/默认扫描全部 pending_delete；是否受 `active_run`/`compaction prepared`/`storage_pressure`/`readonly` 限制；`ResumeGc` 是否写 txn_ledger/events（internal:gc 小事务是 per payload；批次事件 `payload_gc_batch`）；`payloadIds` 不存在/非 pending 的处理；`gc_runs.freed_bytes` 更新事务；与 `deriveSafeEffects` 的 effectId at-most-once。
- **P2-53-11 `Payload`/`Cleanup` 删除与 `payload_refs`**：若 Cleanup 删除 install_artifact items 及 inline payload 行，payload_refs 同事务删；external pending_delete 行保留；full payload 永不删；`removed_payload_ids` 是否含 inline？`gc_runs` counts；precise。
- **P2-53-12 `stateDigest` `payloads` 排除 file_state 后**，文件“可用性/缺失只读”不进 business digest；恢复一致性定义（§9）只看 digest + visible/sampled/delivery；`PROJECTION_UNAVAILABLE` 只读并非 digest；需审计确认。
- **P2-53-13 `P1-50/51` 其它审计/scope**：price_book/events payload/gc_runs 细列、WorldState/remote/legacy、recovery_runs actions、stateDigest O(N) 等；记录。
- **P2-53-14 `T2`/`M_T2` 指针 `source` 在 raw_tail/pending**：`M_T2` 过滤 source 在 T2 prefix；指针；okay；T2 `memory_snapshot`/facts cap 64；no.
- **P2-53-15 `stateDigest` `checkpoints` 未含 `covered_from/to`?** **现在 included**; good.
- **P2-53-16 `Cleanup` `freed_bytes` in `gc_runs` initial 0 then updates after GC; `gc_runs` row committed before final freed_bytes; audit final; okay.

---

## 3. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** P1-52-1 主体已在 §7/stateDigest 修正；但 **P1-53-1（§8 Cleanup 旧段三处矛盾）** 与 **P1-53-2（ResumeGc 未入 storage readonly 允许矩阵）** 是直接文本/命令矩阵缺口，必须在规格冻结前修；**P1-53-3 §11 用户/证据门禁仍未过**。P0 为 0，**不能把“P0 已 0”当开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P1-53-1** 重写 §8 第 331 行 Cleanup 段：只删除旧 install_artifact **items**；明确 inline payload 可随删/计 freed_bytes、external payload 只 mark `pending_delete`（`removed_payload_ids`/`GCExternalPayloads`）不删行；删除“RecoverStore 重试”（改仅 ResumeGc/启动 GC）；删除“file_state 入 stateDigest”旧句，统一 §7/§10 排除口径；明确 full payload 永不删与 external GC 目标。测试 Cleanup→pending_delete→AcceptInput CommitUnknown→原 AcceptInput 仍 committed；Cleanup 自身 CommitUnknown；GC 小事务 CommitUnknown/ENOENT/unlink 失败；freed_bytes 一致。
2. **P1-53-2** 将 `ResumeGc`（及 GCExternalPayloads 维护删除）加入 §8 storage readonly 允许清单；corruption/other 明确禁止；与 §7 第 297 行一致。
3. **P1-53-3 §11** 未关闭门禁：
   - 硬约束产品策略（pin vs 自动识别）需用户裁决；
   - working_notes 不写 note 的 240+ 步 oracle；
   - Guncat verified_fact/artifact_hint 工具回执实查；
   - token/成本真实校准（0.80/5%、recent 20k、memory 预算、summaryWindow 默认）；
   - RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability）；
   - 存储 256MiB/soft-hard/旧 checkpoint 保留 8/只读/清理策略；
   - WorldState/remote/legacy 是否纳入 v1。
4. **P2 建议随规格修**：readonly 反向 CHECK（P2-53-1）；stateDigest 固定向量/性能（P2-53-2）；freed_bytes ENOENT/内联口径（P2-53-3）；§11.6 状态（P2-53-4）；M_new/M_T2 指针定位（P2-53-6）；ForkThread 预算估算对象（P2-53-7）；fact_pruned reason 强制/复算（P2-53-8）；Cleanup first effect/正常 derive 幂等（P2-53-9）；ResumeGc 命令契约（P2-53-10）；payload_refs/inline 删除（P2-53-11）；stateDigest 排除 file_state 与恢复一致性（P2-53-12）。

### 必须用户裁决/真实证据项（同 §11）

- 硬约束：显式 pin 保护 vs 自动抽取所有硬约束；若自动需规则/UI/提取器+预算。
- 存储：256MiB 默认、soft/hard、旧 checkpoint 保留 8、hardLimit 只读、Cleanup 例外、corruption 只读；用户是否接受。
- working_notes 语义保证（oracle 失败则 host 自动抽取/plan）。
- verified_fact/artifact_hint 依赖的工具回执能力。
- token/成本真实 provider 数据与反事实。
- RDB 真机探针通过前不得开工生产实现。
- WorldState/remote/legacy 范围确认。

### 可延后/验证阶段

- 残余 P2（GC 统计/账本、ResumeGc 契约、Fork 预算口径、M_new 指针定位、fact_pruned 审计、stateDigest 固定向量/性能、审计/price_book 细节、版本状态更新等）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 4. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.7 378 行并对照 52/51/50/49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.7 的公正判断：52 的 P1-52-1 主体已修（RecoverStore 单事务/ResumeGc/internal:gc/stateDigest 排除 file_state/正常与恢复 GCExternalPayloads/freed_bytes），P2 几乎全部处理；剩余 **P0 0、P1 3（§8 Cleanup 旧段三处矛盾、ResumeGc 未入矩阵、§11 门禁）**，前两条是文本/矩阵闭合问题，修完后再进入独立验证/用户裁决；**§11 未过前仍不得开工**。

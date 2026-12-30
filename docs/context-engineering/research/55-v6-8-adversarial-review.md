# 55 — Lean v6.8（design/32 @`ebc1fbc`）独立红队复审：53 号关闭度与残余

时间：2026-12-31 UTC（Round 21）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `ebc1fbc`，正文 v6.8，378 行）；`research/54-guncat-tool-receipts-evidence.md`（44 行，Guncat 工具回执实查）。
依据：`research/53`（本人上一轮）、`research/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查引自 research/54（未独立重读 `entry/` 源码，按该文件证据采信）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.8 对 53 号的修订大体落地——**P1-53-2 已关闭**（§8 storage readonly 允许清单加入 `ResumeGc`/`RefreshStorageStatus`，corruption/other 拒绝清单加入 `ResumeGc/unlink`）；**P1-53-1 主体已按 §7 重写**（payload 行保留，inline 正文 tombstone、`content_hash/size_bytes` 不变；`removed_payload_ids` 只标 `file_state='pending_delete'`；`freed_bytes=0` 初始、ResumeGc 只累加实际 unlink external 字节；RecoverStore 不重试 unlink；`file_state/external_path` 不纳入 stateDigest；`MISSING_PAYLOAD`）。P2 的 readonly 双向 CHECK、24 字符锚点、ForkThread 预算同源、retained_item_ids 统一、fact_pruned reason≤8KiB code 检查、§11.3 引用 research/54 多数已处理。**但仍有：**
- **P1-55-1（P1-53-1 残留）**：§8 第 331 行同一长句开头仍写“仅删除……install_artifact items **及其 payload**”，紧接着 (a) 又写“**只删除 item 行与其 payload_refs 映射；对应 payload 行不随 Cleanup 删除**”——同一段内“删除 payload”与“payload 行保留→pending_delete”**直接矛盾**；修 P1-53-1 时漏删旧短语。
- **P1-55-2**：§11.3 只更新了 `verified_fact/artifact_hint`，**未覆盖 `verified_answer`**；research/54 第 43 行明确“`verified_answer` 来自 request_user_input 类工具……现有工具是否存在尚未核实；若不存在，则同样为空”，而 §4/§11.3 仍按 request_user_input 宿主捕获描述；没有 Guncat 工具存在证据。需在 §11.3/§4 明示 verified_answer 同样默认空/待核实。
- **P1-55-3**：§11 其余门禁（硬约束、240+ oracle、token/成本、RDB 真机、存储策略、WorldState/remote/legacy）仍未关闭。
- **P0 为 0**；**仍阻塞开工**（P1-55-1 文本闭合、P1-55-2 诚实性/证据、§11 门禁）。本文件不是通过证书。

---

## 0. 53 号 P1/P2 关闭度

| 53 项 | v6.8 处理 | 判定 |
|---|---|---|
| P1-53-1 §8 Cleanup 旧段三处矛盾 | §8 第 331 行重写 external 删除协议（v6.8 按 §7）：删除 item 行+payload_refs 映射，payload 行保留（inline 正文 tombstone、content_hash/size 不变）；对无引用 payload 行集 `removed_payload_ids` 只设 `pending_delete`，不 unlink；`gc_runs(committed, freed_bytes=0)`；ResumeGc 唯一处理 unlink/ENOENT→deleted+event+freed_bytes 累加实际 external 字节；RecoverStore 不执行/不重试；`file_state/external_path` 不纳入 stateDigest；`MISSING_PAYLOAD`；旧“RecoverStore 重试”/“file_state 入 digest”句已删 | **主体关闭**；但同句开头残留“及其 payload”旧短语 → **P1-55-1** |
| P1-53-2 ResumeGc 未入 storage readonly 矩阵 | §8 第 327 行 storage readonly 允许清单加入 `ResumeGc`（仅 pending_delete 维护）与 `RefreshStorageStatus`（内部）；§8 第 329 行 corruption/other 拒绝清单加 `ResumeGc/unlink` | **关闭** |
| P1-53-3 §11 | §11.6 更新为“v6.7 已 53 复核（0 P0，3 P1）；v6.8 修订待红队复核 54”（轮次编号错，应为 55）；§11.1-5/7/8 未关闭；§11.3 引用 research/54 | **未关闭** → P1-55-2/P1-55-3 |
| P2-53-1 readonly 反向 CHECK | §1 第 22 行改为 `CHECK((status='active' AND readonly_cause IS NULL) OR (status='readonly' AND readonly_cause IS NOT NULL))` 双向 | **关闭** |
| P2-53-2 stateDigest 性能/固定向量 | 未变；O(N) 每 commit/恢复 | 记录（P2-55-1） |
| P2-53-3 freed_bytes 口径 | §8 第 331 行：`freed_bytes=0` 初始；ResumeGc 只累加实际 unlink external 字节；ENOENT 0；inline 不计（storage usage 测量体现） | **关闭**（边界见 P2-55-2） |
| P2-53-4 §11.6 状态 | 仍写“v6.8 修订待红队复核 **54**”（research/54 是 Guncat 回执实查，不是 review；下一轮是 55） | **未改对** → P2-55-3 |
| P2-53-5 retained_item_ids 统一 | §2.4 两处、§3.4 第 193 行统一为“replacement 向量全部 item ids（含 M/S/旧 summary 保留项/raw_tail；fork 派生为派生向量全部 item ids）” | **关闭** |
| P2-53-6 指针定位 | M_new/M_T2 改为“以 source text 首 24 个 UTF-16 code units 开头锚点”；不含 item id | **基本关闭**（歧义见 P2-55-4） |
| P2-53-7 ForkThread 预算估算 | §2.3 第 71 行：与 §3.2/§5 相同的 `estimateProjection(projectVisible(T2 派生向量, profile), system/tools, 当前 accepted 未物化输入)`，含 M_T2、raw_tail 中 T_tail/pending、raw_suffix_prefix；≤hardWindow 否则 BLOCKED 不建 T2 | **关闭** |
| P2-53-8 fact_pruned reason | §8 第 331 行：代码强制 reason≤8KiB，超限拒绝清理该 fact 并审计；refs 用 `{itemId,quoteSha256}` 哈希；`fact_events` reason JSON | **关闭**（审计复算见 P2-55-5） |
| P2-53-9 Cleanup 首次 effects/正常 derive 幂等 | §7 第 285 行正常与 postRecovery 均可补发 GCExternalPayloads（pending_delete 且非 corruption/other）；§7 第 297 行 ResumeGc 幂等/ledger | **关闭**（双路径测试见 P2-55-6） |
| P2-53-10 ResumeGc 契约 | §7 第 297 行给出 payloadIds?、unlink/ENOENT/failed、小事务 ledger/CommitUnknown、corruption/other 禁、storage readonly 允许；§8 矩阵加入 | **基本关闭**（批次审计/缺省见 P2-55-7） |
| P2-53-11 payload 删除/refs | §8 第 331 行 (a) 只删 item 行/payload_refs，payload 行保留（inline tombstone）；(b) 无引用 payload 行 pending_delete；`gc_runs.removed_payload_ids` | **基本关闭**；残留“及其 payload” → P1-55-1 |
| P2-53-12 文件可用性不进 digest | §7 第 297 行/§8 第 331 行明确 file_state/external_path 不纳入 stateDigest；缺失 `MISSING_PAYLOAD`；审计 | **基本关闭**（错误码不统一见 P2-55-8） |
| P2-53-13/14/15 | 未变（scope/audit/stateDigest 固定向量） | 记录（P2） |
| P2-53-16/§11.3 | §11.3 引用 research/54，如实说明无通用 verified_fact/artifact_hint 回执、FileObservation 进程内；v1 不自动产生；但漏 verified_answer | **部分关闭** → P1-55-2/P2-55-9 |

---

## 1. 剩余 P1

### P1-55-1 §8 Cleanup 同句仍残留“及其 payload”旧短语，与紧接 (a)“payload 行不随 Cleanup 删除”直接矛盾

- **前置状态**：§8 第 331 行（v6.8）第一部分仍写：“……仅删除**只被已删旧 checkpoint 的 replacement vector 引用、且无任何当前/保留 checkpoint、payload_refs、raw items 引用**的 install_artifact items（summary/memory_context）**及其 payload**（payload_refs 闭包检查；summary_item_id 仍被保留 checkpoint 引用则保留）；**绝不删除 raw transcript items/full payloads**……”；紧接 external 删除协议 (a) 写：“若删除 install_artifact item，则**只删除 item 行与其 payload_refs 映射；对应 payload 行不随 Cleanup 删除**（inline 正文 tombstone 保留 row，content_hash/size 不变）；(b) 对不再被任何 item/payload_refs 引用的 payload 行集 `removed_payload_ids`，只把其 `file_state='pending_delete'`，不 unlink；…”。
- **触发**：实现 CleanupOldCheckpoints / 审计清理范围 / 复核 P1-53-1。
- **问题**：
  1. 同一段内“删除 items **及其 payload**”与“**payload 行不随 Cleanup 删除**、只置 pending_delete”相反。若按前半句删除 payload 行，(b) 的 `removed_payload_ids`/pending_delete/ResumeGc 无行可指向；若按 (a)/(b) 保留 payload 行，前半句“及其 payload”不成立。§7 第 297 行与 §8 (a)/(b) 已是保留→pending_delete 口径，前半句是遗漏未删。
  2. `removed_payload_ids` 的定义也被前半句污染：它应是“无 refs 的 payload 行集”而非“已删除 payload”；`gc_runs.removed_payload_ids` 审计可能被理解为“已删 row”。
- **必须修订**：删除 §8 第 331 行“install_artifact items（summary/memory_context）**及其 payload**”中的“及其 payload”（改为“install_artifact items……；其无引用 payload 行按 external 删除协议 (b) 置 pending_delete，不删行”）；明确 `removed_payload_ids` 指 pending_delete 的 payload 行集，不是已删 row；保留 inline tombstone 与 content_hash/size 不变；确认 Cleanup 不删除任何 payload 行（只删 item 行/refs 与 tombstone inline body）；补“Cleanup old M/S inline→payload 行仍在、file_state pending_delete、text_body tombstone、content_hash 不变；ResumeGc→deleted；refs 已删”的测试。修完后再检查 §8 是否还有“payload 删除”旧词。

### P1-55-2 §11.3 只澄清 verified_fact/artifact_hint，未覆盖 verified_answer；verified_answer 仍按 request_user_input 宿主捕获描述，Guncat 工具存在性未核实

- **前置状态**：`research/54`（Guncat 实查）结论：`ToolExecResult` 仅 ok/output/image*/meta/timeout/cancelled/schemaError/spillRel；meta 仅 edit diff（WorkFileService.ts:1415/2204）与 select_artifact artifacts（:1937）；插件 meta 透传；AgentLoop 仅复制 meta；无通用 verified_fact/artifact_hint 回执契约；FileObservation 进程内 Map。**第 43 行**明确：“`verified_answer` 来自 request_user_input 类工具 Q/A 的宿主捕获，现有工具是否存在此类工具尚未在本文核实；若不存在，则同样为空。”
- **v6.8 §11.3**：只写“verified_fact/artifact_hint 依赖 Guncat 现有工具结构化回执/宿主 hook：已实查（research/54）……无通用 verified_fact/artifact_hint 回执契约，FileObservation 是进程内登记非持久证据；因此 v1 中 verified_fact/artifact_hint 默认不自动产生……”；**未提 verified_answer**。§4 Host facts 仍写“`verified_answer` 由宿主捕获 request_user_input 类工具 Q/A（source_item_id=tool result/user item）”；未标“Guncat 是否有此类工具未核实、无则空”。
- **问题**：
  1. `verified_answer` 与 `verified_fact/artifact_hint` 同属“宿主验证源”，若 Guncat 无 request_user_input 类工具（research/54 明确尚未核实），v1 的 verified_answer 家族同样为空；§11.3 的“Default 不自动产生”只覆 two families，**读者可能误以为 verified_answer 有现成源**；与 research/54 的诚实结论不一致。§4 的“由宿主捕获 request_user_input 类工具 Q/A”若无可执行工具/格式，是未证假设。
  2. `verified_answer` 的 source_item_id 可为 tool result/user item；无对应工具时不会产生；需与 `verified_fact/artifact_hint` 一并列入“默认空/待核实”；若产品需要，可在 Guncat 增加 request_user_input 工具或用户显式确认（属于应用代码/产品裁决，非本架构可自证）。
- **必须修订**：§11.3 增补：“`verified_answer` 依赖 request_user_input 类工具；Guncat 现有工具是否存在该类工具及 Q/A 回执契约尚未核实（research/54 §仍未做）；无则 v1 同样为空，不得展示为已具备。”§4 的 `verified_answer` 说明同步加条件；§11.3 的“working_note + pinned + R_user 承担语义”保持，但明确 verified_answer/verified_fact/artifact_hint 三者在 v1 默认无自动源。
- **补充（诚实性）**：§11.3 对 verified_fact/artifact_hint 的实查结论本身**诚实**，未把 edit diff/select_artifact meta 当作通用回执，也明确 FileObservation 非持久证据；`research/54` 对 `FileObservation`/`meta` 的结论与 §11.3 一致。**不构成过度声明**；问题只在漏 verified_answer。

### P1-55-3 §11 其余门禁仍未关闭（同 48-53）

- §11.1 硬约束产品策略（显式 pin vs 自动抽取）；§11.2 240+ 步不写 note oracle；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围；§11.6 轮次编号错（待 54→应 55）。
- 仍未关闭；即使 P1-55-1/2 修完，仍需用户裁决 + 真机/真实数据证据 + 独立可执行验证才可谈开工。

---

## 2. 残余 P2

- **P2-55-1 stateDigest O(N)/固定向量/性能**：每 commit/恢复遍历 items/payloads/refs/facts/attempts/tool_calls；240+ 步 P95 预算；固定向量/跨实现 canonical 测试仍未做（§7 只注记）。
- **P2-55-2 `gc_runs.freed_bytes` 边界**：ResumeGc 累加“实际 unlink external 字节”；ENOENT 0；inline 不计；若 payload row 为 external 但 external_path 空/文件缺失、或同一 payload 多 GC 重试，freed_bytes 是否只加一次（依赖 ledger/UPDATE changes）；`gc_runs` 行初始 0 后更新，审计最终值；inline tombstone 的 size 不计 freed；需测试/明示。
- **P2-55-3 §11.6 轮次编号**：写“v6.8 修订待红队复核 **54**”；research/54 是 Guncat 工具回执实查，非 review；下一轮是 55（本文件）。应改为“v6.8 待 55 复核；54 为 Guncat 回执证据”。本轮 55 后更新为“v6.8 已 55 复核（0 P0，2 P1?）/待修”。
- **P2-55-4 24 字符锚点歧义**：M_new/M_T2 指针用 source text 首 24 个 UTF-16 code units 作锚；若多条 user 消息共享相同 24 字符前缀（如“请继续按照之前的计划……”）、或 source <24、或首 24 跨代理对（UTF-16 code units 不等于码点），模型/用户匹配可能歧义；需实测，或加可见序号/长度/逐字特征（仍不含 item id）。
- **P2-55-5 fact_pruned reason 复算/大小**：reason 存 `text_sha256, refs:[{itemId,quoteSha256}], authority, bytes, retired_reason`；`refs[].itemId` 是 item id（模型不可见，但审计算法可查 items）；`quoteSha256` 需用同一 UTF-8/UTF-16 规范化复算；`fact_events.reason` 仅代码强制 ≤8KiB（无 DB CHECK）；`gc_runs.removed_fact_ids` 与 tombstone 对应；需审计查询/固定向量。
- **P2-55-6 Cleanup 首次 effects 与正常 deriveSafeEffects 双路径**：Cleanup 正常提交首次 effects 派发 `GCExternalPayloads`；orchestrator 每次 submit 后正常路径 derive 也会补发；幂等/at-most-once/effectId 需明确；若 Cleanup 事务回滚/CommitUnknown 未提交，不得派发；若 postRecovery 正常 SFX 已派发，derive 不应重复 unlink（ResumeGc 幂等可兜底，但 event/ledger 重复需防）。
- **P2-55-7 ResumeGc 命令契约/批次审计**：`ResumeGc({payloadIds?})` 未在 §3.5/§8 命令清单正文定义其 pre/返回/受 active_run/compaction/tool 限制；`payloadIds` 缺省扫描全部 pending_delete；每 payload `internal:gc` 小事务；批次 `payload_gc_batch` 事件 ≤16KiB/payload_ref；`gc_runs.freed_bytes` 更新事务；`payload_gc_result`/`resume` 事件类型；`payloadIds` 不存在/非 pending 的幂等；`GCExternalPayloads` effect payloadIds 与 ResumeGc 缺省的关系。
- **P2-55-8 `MISSING_PAYLOAD` vs `PROJECTION_UNAVAILABLE`**：§8 第 331 行新写“引用读取遇缺失返回 `MISSING_PAYLOAD` 并审计”；§6 第 271 行仍“已引用文件缺失 → `PROJECTION_UNAVAILABLE` 只读”；§9/§10 旧术语未统一；统一错误码与只读语义（二者可能同义/不同层级）。
- **P2-55-9 `verified_answer` 在 §4/§11.3 的表述**（见 P1-55-2）；`research/54` 的 `request_user_input` 未核实应上浮到 §11.1/§11.3，避免把 `verified_answer` 当既有源。
- **P2-55-10 `inline pending_delete` 处理**：Cleanup 将 inline payload 行（storage='inline'，无 external_path）的正文 tombstone 并（b）对无引用 payload 行集置 pending_delete；ResumeGc 对 inline pending_delete 应如何（无文件可 unlink；ENOENT/直接 deleted？freed_bytes 0）；若 inline 不应 pending_delete，则 (b) 只应针对 storage='external'；需明确。
- **P2-55-11 external GC 真实目标**：§8 同段“旧 checkpoint 清理的 M/S 多为 inline（仅清正文/tombstone），full transcript payload 永不删”；M/S inline 居多，external 无引用 payload 何来？external GC 可能只对少数 external M/S；需说明哪些 external payload 可进入 pending_delete/removed_payload_ids，避免协议空转；`GCExternalPayloads` 在无 external 目标时为空。
- **P2-55-12 stateDigest 排除 file_state/external_path 的恢复一致性**：可用性/缺失 `MISSING_PAYLOAD` 不进 business digest；§9 恢复一致性定义只看 digest+visible/sampled/delivery；外部文件缺失时只读/审计，需在恢复一致性/审计定义中显式说明“availability 不在 digest，靠读检查/event 审计”；MISSING_PAYLOAD 与只读恢复路径。
- **P2-55-13 `readonly_cause` 双向 CHECK**已加（§1 第 22 行）；storage readonly→`ResumeGc` allowed；corruption/other 禁 unlink；`RefreshStorageStatus` 内部 allowed；好。**P2**：`ResumeGc` 在 `status='active'`/`storage_pressure` 下是否需 pre？`GCExternalPayloads` 正常路径；`ResumeGc` 在 `readonly_cause='other'` 禁；`storage readonly` allowed；uniform。
- **P2-55-14 `retained_item_ids_json` / `checkpoints` 审计**：已统一为 replacement 向量全部 ids；fork derived 向量全部；`covered_raw_item_ids_json`/dropped 仍仅 raw；`checkpoint` 审计读模型需说明 M/S/旧 summary/raw_tail 都算 retained；`gc_runs`；P2。
- **P2-55-15 `stateDigest` fixed-vector/跨实现 canonical**：canonicalJson 键排序/数组排序/数字/字符串转义/`meta_json` 解析后 canonical 需固定测试向量；`meta_hash` 对 meta_json 的规范化、`refs_hash`、`payload.content_hash` 外部文件算法；P2。
- **P2-55-16 §11.6 状态 / 范围/审计遗留**：§11.8 WorldState/remote/legacy；§9 price_book/recovery/events/gc_runs 细列；P2。
- **P2-55-17 `Cleanup` `payload_refs` 映射删除与 `summary_item_id` 保留**：如果 summary item 仍被保留 checkpoint 引用，item/payload 不删；`payload_refs` 保留；`removed_payload_ids` 不含；已在 §8 写；测试。
- **P2-55-18 `GCExternalPayloads` 在 postRecovery 对 corruption/other**：§7 第 285/297 行禁止；§8 第 329 行 corruption/other 只允许 Export/Erase/Reset；一致；`other` 的 `ResumeGc` 禁止；good.
- **P2-55-19 `fact_pruned` reason JSON `refs` itemId may be deleted item?** 非 active facts; source item/refs may still raw; audit; okay.
- **P2-55-20 `stateDigest` `fact_events` reason JSON could be large; ≤8KiB code; `fact_events` no size CHECK; P2-55-5.

---

## 3. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** t53 的 P1-53-2 已关闭；P1-53-1 主体已按 §7 重写，但 **P1-55-1**（§8 同句残留“及其 payload”与 (a) 直接矛盾）仍需删旧短语；**P1-55-2**（§11.3 漏 verified_answer / request_user_input 未核实）需补诚实结论；**P1-55-3**（§11 其余门禁）未过。**P0 为 0，但不能把“P0 已 0”当开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P1-55-1** 删除 §8 第 331 行“install_artifact items **及其 payload**”中的“及其 payload”，统一为“只删 item 行+payload_refs 映射；payload 行保留（inline 正文 tombstone）；无引用 payload 行→pending_delete；ResumeGc 唯一 unlink”；明确 `removed_payload_ids` 是 pending_delete 行集；补 Cleanup inline/external/resume 测试；全文查残留“删 payload/RecoverStore 重试/file_state 入 digest”旧词。
2. **P1-55-2** §11.3/§4 增加 verified_answer 的 Guncat 实查结论（request_user_input 类工具是否存在尚未核实；无则 v1 同样为空；不得展示为已具备）；把 research/54 第 43 行上浮到 §11.1/§11.3；`working_note+pinned+R_user` 承担 v1 语义，但 verified_answer/verified_fact/artifact_hint 三者默认无自动源。
3. **P1-55-3 §11** 未关闭门禁：
   - 硬约束产品策略（pin vs 自动识别）需用户裁决；
   - working_notes 不写 note 的 240+ 步 oracle；
   - token/成本真实校准（0.80/5%、recent 20k、memory 预算、summaryWindow 默认）；
   - RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability）；
   - 存储 256MiB/soft-hard/旧 checkpoint 保留 8/只读/清理策略；
   - WorldState/remote/legacy 是否纳入 v1；
   - `verified_answer` 工具/回执能力（同上）。
4. **P2 建议随规格修**：§11.6 轮次 54→55（P2-55-3）；MISSING_PAYLOAD/PROJECTION_UNAVAILABLE 统一（P2-55-8）；inline pending_delete 处理（P2-55-10）；external GC 真实目标/空转（P2-55-11）；24 字符锚点歧义（P2-55-4）；fact_pruned 复算/≤8KiB（P2-55-5）；Cleanup/derive 双路径幂等（P2-55-6）；ResumeGc 契约/批次审计（P2-55-7）；stateDigest 固定向量/性能（P2-55-1/15）；freed_bytes 边界（P2-55-2）。

### 必须用户裁决/真实证据项（同 §11）

- 硬约束：显式 pin 保护 vs 自动抽取所有硬约束；若自动需规则/UI/提取器+预算。
- 存储：256MiB 默认、soft/hard、旧 checkpoint 保留 8、hardLimit 只读、Cleanup 例外、corruption 只读；用户是否接受。
- working_notes 语义保证（oracle 失败则 host 自动抽取/plan）。
- verified_answer / verified_fact / artifact_hint 的 Guncat 工具回执能力与是否改造工具层（research/54 明确未做）。
- token/成本真实 provider 数据与反事实。
- RDB 真机探针通过前不得开工生产实现。
- WorldState/remote/legacy 范围确认。

### 可延后/验证阶段

- 残余 P2（GC 统计/账本、ResumeGc 契约、M_new/M_T2 锚点、fact_pruned 审计、stateDigest 固定向量/性能、audit/price_book 细节、版本状态更新等）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 4. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.8 378 行、research/54 44 行，并对照 53/52/51/50/49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- Guncat 工具回执证据按 research/54 采信（未独立重读 `entry/` 源码）；其结论“无通用 verified_fact/artifact_hint 回执、FileObservation 进程内、request_user_input 未核实”与 §11.3 对 verified_fact/artifact_hint 的表述一致。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.8 的公正判断：53 的 P1-53-2 已关闭；P1-53-1 主体已按 §7 重写（payload 行保留→pending_delete、inline tombstone、ResumeGc/ledger/freed_bytes/RecoverStore 不重试、file_state/external_path 排除 digest、MISSING_PAYLOAD）；P2 多数已处理（双向 CHECK、24 字符锚、Fork 预算同源、retained ids 统一、fact_pruned ≤8KiB、availability 不进 digest、§11.3 引用 54）。剩余 **P0 0、P1 3（残留“及其 payload”旧短语、verified_answer 实查缺口、§11 门禁）** 与 P2；**P1-55-1/2 修完、§11 门禁与用户裁决通过前仍不得开工**。

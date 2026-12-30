# 60 — Lean v7.2（design/32 @`e5dc61e`）独立红队复审：58 号关闭度与新反例

时间：2026-12-31 UTC（Round 25）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `e5dc61e`，正文 v7.2，379 行）；`research/59-v7-evidence-matrix.md`（81 行）；`research/54-guncat-tool-receipts-evidence.md`、`README.md` 相关更新。
依据：`research/58`（本人上一轮）、`research/57/56/55/54/53/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查按 research/54（未独立重读 `entry/` 源码）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.2 对 58 号的 P1-58-1 修订有效——**三反例闭合**：§8 Cleanup 仅选 `file_state='referenced'` 且无任何 item/payload_refs 引用的行，转 pending_delete 并首次写 `gc_run_id`；绝不重选 pending_delete/deleted，deleted 永不回退，`removed_payload_ids` 只含本次转换行；`payloads CHECK(file_state='referenced' OR gc_run_id IS NOT NULL)`；§7/§1/INV-G1 明确 `gc_run_id` 维护属性不纳入 stateDigest；ResumeGc 返回 `skippedDeleted`、跨 gc_runs 按 `gc_run_id` 归集。**但引入 1 条新 P1（P1-60-1）**：§7 第 297 行把 external 的 `freed_bytes` 改为 `freedSize = payload.size_bytes`（不依赖 stat；ENOENT/CommitUnknown 重试仍计入一次），而 §8 第 331 行仍写“只累加**实际 unlink 的 external 文件字节**（**ENOENT 0**；inline 不计）”——同一 `freed_bytes` 两套口径；且 `size_bytes` 是行记录的 content 尺寸，不必然等于磁盘 external 文件的实际大小，ENOENT 计数也与“实际释放”矛盾。另有 **P1-60-2（§11 门禁仍未过）**。**P0 为 0；仍阻塞开工。** 本文件不是通过证书。

---

## 0. 58 号 P1/P2 关闭度

| 58 项 | v7.2 处理 | 判定 |
|---|---|---|
| P1-58-1 Cleanup 重选 pending/deleted | §8 第 331 行 (b) 改为仅选本次 `file_state='referenced'` 且无任何 item/payload_refs 引用者→pending_delete；写本次 `gc_run_id`（仅一次、不覆盖）；绝不重选 pending_delete/deleted，deleted 永不回退；`removed_payload_ids` 只含本次 referenced→pending 行；§1 第 38 行 `CHECK(file_state='referenced' OR gc_run_id IS NOT NULL)`；§7/§1/INV-G1 声明 gc_run_id 不进 stateDigest | **三反例闭合**（Cleanup→ResumeGc→Cleanup；Cleanup→Cleanup→ResumeGc；部分成功→Cleanup→重试原 effect） |
| P1-58-2 §11 门禁 | §11.1 补 AskUser pin 与 `unknown_resolved_success` 不可 pin；§11.3 补同一句；§11.6 改为“v7.1 已 58 复核（0 P0，2 P1）；v7.2 待 60”；§11.9 保留未验证声明；其余门禁（oracle/token/RDB/存储/范围）未关闭 | **仍开放**→P1-60-2 |
| P2 ResumeGc skippedDeleted | §7 返回 `{deleted,enoent,failed,inlineMarked,skippedDeleted}`，`skippedDeleted` 已 deleted 幂等跳过数 | **关闭** |
| P2 gc_run_id CHECK | `payloads` 表 `CHECK(file_state='referenced' OR gc_run_id IS NOT NULL)` | **基本关闭**；`referenced`+非 NULL 未禁止、`file_state` 可 NULL 等细节见 P2 |
| P2 stateDigest 排除 gc_run_id | §1/§7 payloads 字段/INV-G1 前句/README 均声明排除；§7 第 310 行 payloads 对象明确排除 `gc_run_id` | **核心关闭**；§7 第 297/317 行、§8 第 331 行、INV-G1 末句仍只写 file_state/external_path（P2） |
| P2 INV-R1/§11.6/research 54 | INV-R1 仍写 stateDigest **v7.1**（§7 v7.2）；§11.6 当前 60；research/54 标题已改 v6.8+；§11.1/11.3 补 unknown_resolved_success | INV-R1 未同步（P2）；其余多数关闭 |
| P2 research/59 | 新增证据矩阵：明确“不是通过证书/当前无开工自信”；但对象仍 v7.1、58 行“待回”、轮次 11、未含 v7.2/60；hdc 输出/测试目录口径见 P2 | 诚实性总体成立；**版本/表格滞后**（P2） |

---

## 1. 剩余 P1

### P1-60-1 `freed_bytes` 在 §7 与 §8 有两套口径：`payload.size_bytes`（含 ENOENT/重试）vs“实际 unlink 文件字节（ENOENT 0）”；且行 size_bytes 不一定等于磁盘文件大小

**位置**：§7 第 297 行；§8 第 331 行；§1 第 38 行；§10 INV-G1 第 365 行（“gc_runs.freed_bytes 与实际一致”测试）。

- **§7 现行**：“更新 `gc_runs SET freed_bytes=freed_bytes+freedSize`，其中 external payload 的 `freedSize = payload.size_bytes`（**按行 size_bytes 计入一次，不依赖 stat；ENOENT/重试时仍在首次 pending→deleted 转变计入一次，避免 CommitUnknown 后重试少计**）；inline payload freedSize=0。每次 ResumeGc 成功转移恰好加一次（`WHERE file_state='pending_delete'` changes==1 后才加）。”
- **§8 现行**：“成功/ENOENT→`file_state='deleted'`+event payload_gc_result+gc_runs.freed_bytes 只累加**实际 unlink 的 external 文件字节**（**ENOENT 0**；inline 不计 freed_bytes，由 storage usage 测量体现）。”
- **§10 测试要求**：“gc_runs.freed_bytes 与实际一致”。
- **矛盾 1（公式）**：同一 external payload 成功删除，§7 记 `size_bytes`，§8 记“实际 unlink 的文件字节”；若 external 文件带容器/头/加密/压缩/对齐，或行 `size_bytes` 是内容长度而文件大小为另一值，两者不等；`freed_bytes` 不可能同时“按 size_bytes”且“实际 unlink 字节”。
- **矛盾 2（ENOENT）**：对已经缺失（ENOENT）的 payload，§7 因“重试也计入一次”会加 `size_bytes`；§8 明确 ENOENT 加 0。同一事件按两条规范得到不同 `freed_bytes`。
- **矛盾 3（CommitUnknown 重试）**：这是 §7 改 size_bytes 的动机——unlink 成功但小事务未提交，重试时文件不存在（ENOENT），若按 §8 实际 unlink 字节加 0，会漏计；若按 §7 在 ENOENT 也加 `size_bytes`，则**一开始就缺失的 ENOENT** 也被计为“释放”。仅靠 `file_state` 转移无法区分“本次/上次 GC 已删”与“本来就缺”；需要持久标记（如在 unlink 前/同一 txn 记录 `freed_bytes` 或 `freed_accounted`、或把首次释放记入 ledger/event）或明确接受“账面 size_bytes”语义（并统一 §8）。
- **额外问题**：`size_bytes` 列未声明是“external 文件实际字节”还是“payload 内容字节”；`payloads.content_hash` 覆盖内容；external 文件大小可能不等；若无 `stat`/记录实际文件大小，`freed_bytes` 只能作为账面估算，不能宣称“与实际一致”。`size_bytes` 还可 NULL（列无 NOT NULL），external 时 `freedSize` 可能 NULL。
- **必改（统一口径，选一）**：
  - **A（账面口径，推荐）**：明确 `freed_bytes` 是“首次 pending→deleted 转移时按 `payload.size_bytes` 计入的账面释放字节”，不是磁盘实际 unlink 字节；把 §8 “实际 unlink 的 external 文件字节 / ENOENT 0”改为与 §7 一致（ENOENT/重试同样按 size_bytes 计一次；inline 0）；明确 `size_bytes` 对 external 必须等于该文件预期占用字节（若不同则存 external_file_size 或用实际 stat 的值）；把 §10 “与实际一致”改为“与转移账面口径一致”，并另用 storage usage 实测校验压缩率差异；说明初始 ENOENT 也计 size_bytes 的审计含义（或仅在 ledger 证明本 GC 曾 unlink 成功时计）。
  - **B（实际口径）**：unlink 前读取文件实际 size（或事务外 stat 并写入 txn ledger/事件），在 `pending→deleted` 小事务记入 `freed_bytes`；CommitUnknown 重试通过 ledger 中已记录/已 committed 的大小计入，不依赖 ENOENT 时再 stat；初始 ENOENT 不计；inline 0；同步 §7/§8/INV-G1。需要一个持久的中介（txn_ledger 该 txn 的 payload/bytes、或 payload 新 `freed_bytes` 标记）保证 unlink 成功而事务未提交时不丢/不重。
  - 无论 A/B，都要把 §7、§8、INV-G1、§10 测试措辞统一，并定义 `size_bytes` 与 external 文件大小的关系。
- **测试**：external 文件真实 size ≠ payload.size_bytes；初始 ENOENT；unlink 成功 + 小事务 CommitUnknown（实际未提交）重试；unlink 成功 + 已提交；unlink 失败；inline；partial 失败后重试；跨多个 gc_runs；提交后 `freed_bytes` 与所选口径一致。当前“ENOENT 0 + 实际字节”与“size_bytes + ENOENT 计一次”二选一未定，测试无法通过。

### P1-60-2 §11 其余门禁仍未关闭（承 P1-58-2）

- **硬约束产品策略**：显式 pin（普通 user_message、AskUser function_call_output）vs 自动识别；`unknown_resolved_success` 的 AskUser 答复不可 pin 是保守策略，需产品确认是否接受（§11.1 已如实写入）。
- **240+ 步不写 working_note 语义 oracle** 未跑；若失败需 host 自动抽取/plan；§11.2。
- **token/成本真实校准**（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）无真实数据；§11.4。
- **RDB 真机探针**（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95）未通过；§11.5。
- **存储策略**：256MiB/soft-hard、旧 checkpoint 保留 8、硬上限只读/告警、损坏只读需产品确认；§11.7。
- **WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack`** 范围未裁决；§11.8。
- **§11.9 诚实声明**：stateDigest 固定测试向量、O(N) 性能基准、持久化/store 真机/ArkTS 可执行验证尚未做；需用户许可后建验证代码。保留，不能据此认为已实现/已通过。
- **Guncat 回执/verified_answer**：无通用结构化回执；AskUser 答案仅 output 文本/AskUserBridge 内存；verified_* 默认空；自动 verified_answer 需工具改造（未授权）；§11.1/§11.3 已说明。
- **§11.6 状态**：已写“v7.1 已 58 复核（0 P0，2 P1）；v7.2 待红队复核 60”；60 完成后应更新为已复核，保持“仍未开工”。

---

## 2. 残余 P2

1. **P2-60-1 stateDigest 排除 gc_run_id 的文字未全量同步**：§1 第 38 行、§7 第 310 行 payloads 对象/INV-G1 前句已排除；但 §7 第 297 行仍写“因 `file_state/external_path` 不在 stateDigest 中”、§7 第 317 行排除清单、§8 第 331 行末句、INV-G1 末句仍只写 `file_state/external_path`，漏 `gc_run_id`。若实现者按汇总句把 gc_run_id 纳入 payloads digest，Cleanup 首次写 gc_run_id 会改变 digest（GC/Cleanup 使无关事务 INVALIDATED）。建议全文统一为 `file_state/external_path/gc_run_id`。
2. **P2-60-2 INV-R1 版本标签滞后**：第 362 行仍写“同一 stateDigest **v7.1**”，§7 第 311 行已“v7.2 唯一算法”；需改为 v7.2（或明确 hash 字段/版本未变，避免取错）。
3. **P2-60-3 research/59 版本与红队表滞后**：整份矩阵对象写 v7.1；第 23 行 research/58 仍“待回/待复核”；“经 11 轮红队反例修订”未含 58/60；README 称“43→58 P0 收敛”但表内 58 待回；且 committed 与 v7.2 同一提交。应更新为 v7.2 对象，补 58（0 P0，2 P1，v7.2 修订）与 60（0 P0，2 P1，待 v7.3/下一轮），并补 P1-60-1。
4. **P2-60-4 research/59 “已证：设计反例闭合”措辞**：v7.2 仍有 P1-60-1，故“已证：设计反例闭合”只能限定为“截至 v7.1 的已修项”；应把“已证”限定到版本/范围，避免与最新 HEAD 不一致。总体上该矩阵明确“没有开工自信/不是通过证书”，未夸大 readiness，这一点是诚实的。
5. **P2-60-5 research/59 hdc 证据不可复现**：本会话 `command -v hdc` 为空（`hdc: command not found`），无法独立复验“hdc.exe 存在且 `hdc list targets` 返回 `[Empty]`”；矩阵也未附 hdc 绝对路径/原始输出。建议补“路径+命令+完整输出+时间”；这并不与 §11.5“真机探针未通过”冲突，未连接设备/无 RDB 实测的结论仍成立，但不能把无 PATH 复验当成已证。
6. **P2-60-6 research/59 “未创建任何测试/验证代码目录”需限定范围**：`test/context-kernel-v5` 确实不存在（`ls` 已确认），但仓库仍有既有 `test/*-harness`（ai-review/docx/guncat/pptx/skills/usage/xlsx 等，非 v7 内核验证）。建议改为“未为 v6/v7 上下文内核创建任何验证代码/测试目录；既有 harness 与本案无关”，避免绝对表述。
7. **P2-60-7 research/59 笔误/元数据**：第 37 行“ask_user prime 保留路径”应为 pin；第 1/5 行对象仍 v7.1、表 58 待回；README 59 条目也写 v7.1；建议与 v7.2 统一。
8. **P2-60-8 `payloads` CHECK 只做单向**：`CHECK(file_state='referenced' OR gc_run_id IS NOT NULL)` 允许 `referenced` 携带非 NULL gc_run_id，且 `file_state` 无 NOT NULL/值集合约束；未强制 `gc_run_id` 指向已存在 gc_runs（无 FK）；建议 `file_state` NOT NULL、`referenced ⇒ gc_run_id IS NULL`（或说明允许）、pending/deleted ⇒ 非 NULL+有效 run。
9. **P2-60-9 `gc_runs` 审计事件与 freed 累计**：`events('gc_run')` 在 Cleanup 写 `freed_bytes=初始0`；之后 ResumeGc 用小事务更新 `gc_runs.freed_bytes`，未见更新 `gc_run` 事件或另发聚合事件（只有 payload_gc_result/payload_gc_batch）。读模型若回放 events 会看到 0；建议明确审计以 `gc_runs` 行终值为准或补一条终值事件。
10. **P2-60-10 `size_bytes` 语义/空值**：P1-60-1 修时明确 external 的 size_bytes 是内容字节还是文件字节；列加 NOT NULL 或 external 必填；若用 I/O 实际 size 需说明加密/容器开销。
11. **P2-60-11 §11.3 校验描述仍简写**：§11.1 已写 `tool_name/result_status='completed'`、`unknown_resolved_success` 不可 pin；§11.3 只写“tool_name/output 前缀/精确 quote”，未提 callUid join、result_status、`INVALID_PIN_SOURCE`/`PIN_QUOTE_NOT_FOUND`、可见截断 quote；建议对齐 §4。
12. **P2-60-12 其余延续**：24 字符 UTF-16 锚点不唯一时的模型定位；`fact_pruned` reason≤8KiB 无 DB CHECK、quoteSha256 复算；Cleanup 首次 effects 与 deriveSafeEffects 双路径 at-most-once；orphan external 扫描命令/审计；retained ids/审计遗留；§11.1/§11.3 的 AskUser/unknown_resolved_success 产品确认未完成。

---

## 3. 必须用户裁决 / 真实证据

- 硬约束产品策略：普通用户消息与 AskUser 答复必须显式 pin/确认 vs 自动识别；是否接受 `unknown_resolved_success` AskUser 答复不可 pin。
- 是否改造 AskUser/HarnessTools 以自动生成 `verified_answer` 的结构化回执/来源关联；`verified_fact/artifact_hint` 是否改造工具层。
- 存储 256MiB/softLimit/hardLimit、旧 checkpoint 保留 8/显式清理、hardLimit 只读/告警、损坏只读；Cleanup 范围；GC freed_bytes 采用账面 size_bytes 还是实际磁盘字节（P1-60-1 口径二选一，建议账面口径并统一规范）。
- working_notes 未被模型调用时的 240+ 步语义保证/oracle。
- token/成本真实校准（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）。
- RDB 真机探针/持久化/加密擦除/句柄失效/P95（hdc/设备证据需可复现）。
- WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 是否纳入 v1。
- stateDigest 固定向量/O(N)/ArkTS 可执行验证（需用户许可后建验证代码）。

---

## 4. 结论

- **P0：0**。
- **P1：2** — P1-60-1（`freed_bytes` §7 `size_bytes`/ENOENT 计一次 vs §8 实际字节/ENOENT 0 的两套口径，及 size_bytes 与磁盘文件大小不一致）、P1-60-2（§11 用户/证据门禁未过）。
- **是否仍阻塞开工：是。** P1-58-1 已闭合；但 P1-60-1 是 v7.2 新引入的 `freed_bytes` 规范矛盾（审计字段/测试目标无法同时满足），须在规格冻结前统一；§11 门禁与用户裁决未过前不得开工。本文件不是通过证书。
- **对 v7.2 的公正判断**：58 的 Cleanup 三反例、gc_run_id 首次归属、deleted 幂等、CHECK、skippedDeleted 已真实修正，P2 多数处理；`research/59` 在“无开工自信/非通过证书/执行验证缺失/真机未跑”上诚实，但版本与红队表滞后，且“已证设计反例闭合”被新 P1 打破。**先修 P1-60-1，再更新 §11 门禁/证据矩阵并进入用户裁决与独立验证；本文件不是开工许可。**

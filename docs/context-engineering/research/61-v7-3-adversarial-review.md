# 61 — Lean v7.3（design/32 @`9cfae0a`）独立红队复审：60 号关闭度与残余

时间：2026-12-31 UTC（Round 26）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `9cfae0a`，正文 v7.3，379 行）；`research/59-v7-evidence-matrix.md`（83 行，v7.3 更新）；`research/54`、`README.md` 相关更新。
依据：`research/60`（本人上一轮）、`research/58/57/56/55/54/53/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查按 research/54（未独立重读 `entry/` 源码）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.3 对 60 号的 P1-60-1 修订有效——**freed_bytes 已统一为账面口径**：`payloads.size_bytes` 定义明确（inline=正文 bytes；external=写入后实际文件字节数，含封装/加密/压缩/对齐，写入方 stat 记录，NOT NULL）；§7 第 297 行与 §8 第 331 行一致：首次 `pending_delete→deleted` 按 `size_bytes` 计入一次，ENOENT/CommitUnknown 重试同口径，inline 计 0；`WHERE file_state='pending_delete' changes==1` 后才累加；`payloads` CHECK 改为 `(referenced AND gc_run_id IS NULL) OR (pending_delete/deleted AND gc_run_id IS NOT NULL)`，`file_state` NOT NULL；§7 明确 `gc_runs` 行终值为准、初始 `events('gc_run')` freed_bytes=0 不作为终值。**未发现新的非门禁 P0/P1**（P0=0）；**仅剩 P1-61-1：§11 用户/证据门禁仍未关闭**（承 P1-60-2）。尚有 P2：`gc_run_id` 排除文字在 §7 第 297/317 行、§8 第 331 行、INV-G1 末句仍只写 `file_state/external_path`；`research/59` 正文多处仍写 v7.1；README 的 research/59 条目仍写 v7.1/43→58；§10 测试“与实际一致”措辞与账面口径需再对齐。**仍阻塞开工**（§11 门禁与用户裁决未过；无新的技术性 P1）。本文件不是通过证书。

---

## 0. 60 号 P1/P2 关闭度

| 60 项 | v7.3 处理 | 判定 |
|---|---|---|
| P1-60-1 freed_bytes 两套口径/size_bytes vs 实际/ENOENT | §1 第 38 行 `size_bytes INTEGER NOT NULL` + 定义（inline 正文；external=写入后实际文件字节数含封装/加密/压缩/对齐，写入方 stat 记录）；§7/§8 统一为**账面口径**：首次 `pending_delete→deleted` 按 `size_bytes` 计入一次，ENOENT/CommitUnknown 重试同口径，inline 0；`WHERE file_state='pending_delete' changes==1` 才加；§7 注明 `gc_runs` 行终值为准、初始 `events('gc_run')` freed_bytes=0 不作为终值 | **关闭**（§7/§8 主文一致）；§10 测试措辞/§7 末仍有“与实际一致”→P2 |
| P1-60-2 §11 门禁 | §11.1/§11.3 补 AskUser pin、`unknown_resolved_success` 不可 pin、callUid/result_status/双源/错误码；§11.6 改为“v7.2 已 60 复核（0 P0，2 P1）；v7.3 待 61”；§11.9 保留未验证声明；oracle/token/RDB/存储/范围仍未关闭 | **仍开放**→P1-61-1 |
| P2 payloads CHECK | `size_bytes NOT NULL`、`file_state NOT NULL DEFAULT 'referenced'`；CHECK `(referenced AND gc_run_id IS NULL) OR (pending_delete/deleted AND gc_run_id IS NOT NULL)` | **关闭**（单向放宽/无 FK 细节见 P2） |
| P2 stateDigest 排除 gc_run_id | §1 第 38 行、§7 第 310 行 payloads 对象、INV-G1 前句含 gc_run_id；§7 第 297/317 行、§8 第 331 行末句、INV-G1 末句仍只写 `file_state/external_path` | **核心关闭，文字未全量同步**→P2-61-1 |
| P2 INV-R1 版本 | 第 362 行改为“同一 stateDigest **v7.3**”；§7 标题 v7.3 | **关闭** |
| P2 §11.3 校验/错误码 | §11.3 补 callUid join tool_calls/tool_name/result_status='completed'/output 前缀/精确 quote/`INVALID_PIN_SOURCE`/`PIN_QUOTE_NOT_FOUND`；§11.1 同步 | **关闭**（§11.3 仍可补 result_status 的完整枚举，见 P2） |
| P2 research/59 | 头部/对象 v7.3；红队表补 58（0 P0，2 P1）与 60（0 P0，2 P1），61 待回；“13 轮”42-60 计数正确；hdc 绝对路径+`[Empty]`；既有 `test/*-harness` 澄清 | **头部/表已更新**；正文多处 v7.1→P2-61-2；已独立复验 hdc 路径与 `[Empty]` |
| P2 §11 编号/§11.6 | §11 为 1..9；§11.6 已更新到 v7.2/60、v7.3 待 61；61 后需再更新 | 编号关闭；§11.6 本轮后更新（P2-61-6） |

---

## 1. 剩余 P1

### P1-61-1 §11 用户/证据门禁仍未关闭（承 P1-60-2；唯一剩余 P1，属门禁非技术矛盾）

- **硬约束产品策略**：pinned_constraint 必须用户显式 pin/确认；普通 user_message 与 AskUser function_call_output 均支持；`unknown_resolved_success` 事后 Resolve 的 AskUser 回复不可 pin 是保守策略，需产品确认是否接受；自动识别普通消息硬约束/自动 verified_answer 需规则/UI/抽取器/工具回执改造（§11.1）。
- **240+ 步不写 working_note 语义 oracle 未跑**；若失败需 host 自动抽取/plan（§11.2）。
- **token/成本真实校准**（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）无真实数据（§11.4）。
- **RDB 真机探针**（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95）未通过（§11.5）。
- **存储策略**（默认 256MiB、soft 80%/hard 100%、旧 checkpoint 保留 8/显式清理、hardLimit 只读/告警、损坏只读）需产品确认（§11.7）。
- **WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack`** 未纳入 v1，需范围裁决（§11.8）。
- **§11.9 诚实声明**：stateDigest 固定测试向量、O(N) 性能基准、持久化/store 真机/ArkTS 可执行验证尚未做；需用户许可后建验证代码。保留，不能据此认为已实现/已通过。
- **Guncat 工具回执/verified_answer**：无通用结构化回执；AskUser 答案仅 output 文本/AskUserBridge 内存；verified_* 默认空；自动 verified_answer 需工具改造（未授权）；§11.1/§11.3 已如实说明。
- **§11.6 状态**：现写“v7.2 已 60 复核（0 P0，2 P1）；v7.3 待红队复核 61”。61 完成后应更新为“v7.3 已 61 复核（0 P0，1 P1〔仅 §11 门禁〕）；下一版待 62/…”；并保持未开工。

---

## 2. 残余 P2

1. **P2-61-1 `gc_run_id` 排除说明仍未全量同步**：§1 第 38 行、§7 第 310 行 payloads 对象、INV-G1 前句都明确排除 `gc_run_id`；但 §7 第 297 行仍写“因 `file_state/external_path` 不在 stateDigest 中”、同句“payloads 列表……明确排除 `file_state`/`external_path`”，§7 第 317 行排除清单与 §8 第 331 行末句、INV-G1 末句仍只写 `file_state/external_path`。虽然 payloads 对象字段表可推出排除 gc_run_id，但规范多处汇总句遗漏，易被实现者理解成“只排除 file_state/external_path 而包含 gc_run_id”（则 Cleanup 写 gc_run_id 会改 digest）。建议全部统一为 `file_state/external_path/gc_run_id`。
2. **P2-61-2 research/59 正文版本仍为 v7.1**：头部/对象、红队表已 v7.3/13 轮/58+60/61 待回；但 2.1（第 32 行“v7.1 定义”）、2.2（第 38 行）、2.3（第 46 行“v7.1 §10/stateDigest v7.1”）、2.4（第 51 行）、2.5（第 56 行）、2.7（第 65 行）、结论（第 83 行“v7.1 是……真实进展”）仍写 v7.1。应统一为 v7.3（或注明“v7.1 基线，v7.3 增量见 §…”），并更新 stateDigest 口径。
3. **P2-61-3 README 的 research/59 条目滞后**：仍写“v7.1 开工前证据矩阵…红队循环 43→58 P0 收敛 6→0”，未含 58/60/61、未写 v7.3；同时 README 已有 research/60 条目，但 59 行未同步。应更新 59 行到 v7.3/13 轮/58+60/61 状态，并在 61 完成后补 research/61 条目。
4. **P2-61-4 research/59 “已证：设计反例闭合”的时态/范围**：第 47 行“已证：设计反例闭合（13 轮红队文字审查）；截至 60 号指出并修复两套口径（freed_bytes v7.3 统一）；v7.3 待 61 复核”。在 61 未回前把“设计反例闭合”列为已证，且 v7.3 仍有上述 P2 文本遗留；建议改为“截至 v7.2 已修项排除 60 号两 P1；v7.3 的 freed 账面口径已修，待 61；已知残余 P2 …”，避免“已证闭合”被读成无遗留。
5. **P2-61-5 §10/§7 末测试措辞“与实际一致”与账面口径不完全一致**：§7 第 297 行末仍要求“gc_runs.freed_bytes 与实际一致”；现口径是 size_bytes 账面（外部文件写入时实际字节）且初始 ENOENT 也按 size_bytes 计入一次（并非本次实际释放磁盘）；应改为“gc_runs.freed_bytes 与所选账面口径（首次 pending→deleted 的 external size_bytes，ENOENT/重试同计一次，inline 0）一致；storage usage 由 RefreshStorageStatus 实测”，并把 ENOENT-first-time 的审计含义写明（账面释放而非本次磁盘实际释放）。
6. **P2-61-6 §11.6 本轮后更新**：现“v7.3 待红队复核 61”；61 结果出来后改为“v7.3 已 61 复核（0 P0，1 P1〔§11 门禁〕）；下一版待 62/…”，不要留“待 61”。
7. **P2-61-7 research/59 尚未纳入 61 结果**：表 61 行仍“待回/待复核”；本轮 61 完成后应补 61（P0=0，P1=§11 门禁，P2 清理/文档同步），并在 §1 收敛记录中注明“v7.3 无新非门禁 P1，仍有 §11 门禁”。
8. **P2-61-8 `payloads` CHECK 仍非完整外键/值域约束**：CHECK 已禁止 referenced+非 NULL、要求 pending/deleted 有 gc_run_id；但 `gc_run_id` 无 FK 指向 gc_runs、无合法 run 存在校验；`file_state` 有值域 CHECK 但无 `gc_run_id` 格式/非空串约束；若 gc_run_id 指向不存在的 run，ResumeGc 的 `UPDATE gc_runs ... WHERE gc_run_id=payload.gc_run_id` 更新 0 行、freed_bytes 丢失且无审计。建议在 Cleanup 同事务保证有效 run；ResumeGc 检不到 run 时写审计/失败而非静默。
9. **P2-61-9 其余 P2 延续**：`size_bytes` 对 inline `blob_body` 是否按同一“正文 bytes”定义；`gc_run_id` 变更与 stateDigest 跨设备/格式一致性；`events('gc_run')` 初始 0（§7 已注明读模型以行终值为准，但 §9 读模型可补一句）；`EraseConversation`/catalog 删除路径对 `payloads` CHECK 的满足方式（若逐行标 deleted 需 gc_run_id）；`gc_runs.freed_bytes` 与实际磁盘释放/加密开销的审计口径；`skippedDeleted` 返回在 effect 层的传播；`INVALID_PIN_SOURCE`/`PIN_QUOTE_NOT_FOUND`/`INVALID_GC_TARGET` 未集中入错误码表；`fact_pruned` 8KiB/quoteSha256 复算；Cleanup 首次 effects 与 deriveSafeEffects 双路径 at-most-once；24 字符锚点定位歧义；§11.1/§11.3 产品确认项。

---

## 3. research/59 证据矩阵核查（含本轮可复验项）

- **已独立复验**：
  - `command -v hdc` 为空（`hdc: command not found`），与矩阵“不在 PATH”一致。
  - 绝对路径 `C:/Program Files/Huawei/DevEco Studio/sdk/default/openharmony/toolchains/hdc.exe` **存在**（本会话 `ls -l` 确认）；直接执行 `hdc.exe list targets` 输出 **`[Empty]`**，与矩阵第 52 行一致。
  - `test/context-kernel-v5` 不存在；仓库既有 `test/ai-review-harness`、`test/docx-harness`、`test/guncat-harness`、`test/pptx-harness`、`test/skills-harness`、`test/usage-harness`、`test/xlsx-harness`；矩阵第 62 行已明确“未为 v6/v7 内核创建验证代码；既有 harness 不在本轮范围”，**澄清准确**。
  - `design/30/31` 的 SUPERSEDED 标记已复核（两者均标注被后续 design 取代）。
- **诚实性总体成立**：矩阵明确“不是通过证书”“目前不具备开工自信”“P0=0 不等于执行证明”；执行验证 0 行、无真机 RDB 探针、无真实 token/成本、无 240+ 不写 note oracle、产品裁决未做；未发现“可开工”的夸大。hdc 空 target 是 **已可复现证据**，且不是“不审计”的借口（规格/反例审查已做）。
- **需更新的不准确处（P2，不影响其“无开工自信”结论）**：正文多处仍写 v7.1、stateDigest v7.1（见 P2-61-2）；README 59 行仍 v7.1/43→58（P2-61-3）；表 61 待回（P2-61-7）；“已证设计反例闭合”时态（P2-61-4）；“13 轮”与实际 13 个已回报告一致（43/47/48/49/50/51/52/53/55/56/57/58/60），61 未回，**计数准确**；方向性“v7.1 是把方向……”结论应改 v7.3。
- **结论**：research/59 的“不宣称自信/证据缺口”部分**可信且没有夸大**；主要是版本/条目同步与“已证”措辞需收紧。hdc 证据现已充分（路径+命令+输出）。

---

## 4. 必须用户裁决 / 真实证据

- 硬约束产品策略：普通用户消息与 AskUser 答复必须显式 pin/确认 vs 自动识别；是否接受 `unknown_resolved_success` 的 AskUser 答复不可 pin。
- 是否改造 AskUser/HarnessTools 以自动生成 `verified_answer` 的结构化回执/来源关联；`verified_fact/artifact_hint` 是否改造工具层。
- 存储 256MiB/softLimit/hardLimit、旧 checkpoint 保留 8/显式清理、hardLimit 只读/告警、损坏只读；GC freed_bytes 账面口径（已统一为 size_bytes，是否接受 ENOENT/重试同计一次、账面≠本次实际磁盘释放）。
- working_notes 未被模型调用时的 240+ 步语义保证/oracle。
- token/成本真实校准（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）。
- RDB 真机探针/持久化/加密擦除/句柄失效/P95（当前无连接设备，`hdc list targets [Empty]`；需设备/模拟器与许可）。
- WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 是否纳入 v1。
- stateDigest 固定向量/O(N)/ArkTS 可执行验证（需用户许可后建验证代码）。

---

## 5. 结论

- **P0：0**。
- **P1：1** — P1-61-1（§11 用户/证据门禁未过；属门禁，不是新的技术性规格矛盾）。**无新的非门禁 P0/P1**；P1-60-1 已关闭。
- **是否仍阻塞开工：是**，但阻塞源已收敛为 §11 门禁（执行验证、真机 RDB、真实 token/成本、240+ oracle、工具回执、产品裁决）与残余 P2 同步；不是当前规格的新技术 P1。
- **对 v7.3 的公正判断**：freed_bytes 已统一账面口径（§7/§8 一致）、payloads NOT NULL+CHECK、size_bytes 定义、INV-R1 v7.3、§11.3 Pin 错误码/§11.1 产品确认项、research/59 头部/表/hdc/test 澄清均真实落地；剩余 P2 集中在 gc_run_id 排除文字未全量同步、research/59 正文/README 滞后、§10 测试措辞与若干审计细节。**先做 P2 文字同步并更新 §11.6/59/61 条目；§11 门禁与用户裁决通过前仍不得开工。本文件不是通过证书。**

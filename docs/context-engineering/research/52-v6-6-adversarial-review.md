# 52 — Lean v6.6（design/32 @`b840321`）独立红队复审：51 号关闭度与新反例

时间：2026-12-31 UTC（Round 19）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `b840321`，revision `7c349230...`，378 行，正文 v6.6）
依据：`research/51`（本人上一轮）、`research/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.6 对 51 号的修订已落地——**P1-51-1 关闭**（§5 第 251 行 BeginRun hasWork 已改为与 §3.2/§3.5/INV-C2/INV-A1 同一 v6.6 公式；after assistant final/before user 拒绝、after user sampled 允许）；**P1-51-2 核心关闭**（§7 第 297 行 external GC 幂等重试、RecoverStore 扫描 pending_delete、deriveSafeEffects(postRecovery) 的 GCExternalPayloads、Cleanup effects、internal:gc 小事务 ledger/CommitUnknown、corruption 禁 unlink）；P2 的 M_new 可读指针/pinnedTokens 口径、版本标签、fact_pruned reason JSON、corruption 只读矩阵、stateDigest（closed_at 去、readonly_cause 含）、§11.6 状态等基本处理。**但仍有 1 条 P1：external GC 与 §7 的“RecoverStore 单事务幂等”/postDigest 冲突——RecoverStore 在任意 CommitUnknown 恢复时都会扫描 pending_delete 并改 `payloads.file_state`，而 file_state 在 stateDigest 中，导致无关的已提交事务返回 `RECOVERED_INVALIDATED`，且 RecoverStore 不再是单事务。** 另有 **P1-52-2（§11 用户/证据门禁仍未过）** 与若干 P2。**P0 为 0；但仍阻塞开工**（P1-52-1 须在规格冻结前修；§11 未过）。本文件不是通过证书。

---

## 0. 51 号 P1/P2 关闭度

| 51 项 | v6.6 处理 | 判定 |
|---|---|---|
| P1-51-1 §5 BeginRun 旧 hasWork | §5 第 251 行改为与 §3.2 第 130 行、§3.5 第 225 行、INV-C2 第 357 行、INV-A1 第 360 行同一 v6.6 公式（pendingAccepted>0 ∨ visibleTailIsUserMessage(E)（不论 pending/sampled） ∨ E 中 pending user_message ∨ unansweredToolCycleExists(E)）；明确 after assistant final/before user 拒绝、after user sampled 可 BeginRun | **关闭**（grep 所有 hasWork 引用一致） |
| P1-51-2 external GC 重试 | §7 第 297 行：pending_delete 由 Cleanup 或 RecoverStore 处理；unlink/ENOENT 成功→小事务 `file_state='deleted'` + event，txn_id=`internal:gc:<epoch>:<seq>:<payloadId>` 记 ledger、CommitUnknown 重开查账本/重试；Cleanup 首次 effects 含 `GCExternalPayloads`；deriveSafeEffects(postRecovery) 可派生 GCExternalPayloads（corruption 禁止）；RecoverStore 记录 unlinked/ENOENT/failed 计数；corruption 禁 unlink | **核心关闭**；与 RecoverStore 单事务/postDigest 的矛盾 → **P1-52-1** |
| P1-51-3 §11 | 仍列 §11.1-5/7/8；第 376 行“v6.5 已 51 复核（0 P0，3 P1）；v6.6 修订待 52” | **未关闭** → P1-52-2 |
| P2-51-1 M_new 指针可读性/pinnedTokens | §3.4 第 179 行 M_new 改为 `[factId][pinned] 原文见上下文保留的该 user 消息（source item <source_item_id>；不重复全文）`；`pinnedTokens` 按 M_new 实际渲染（指针行按指针文本计，verbatim 按全文，raw_tail 原文另计 suffix） | **关闭** |
| P2-51-2 版本标签 | 标题/状态/§1/§7/§10 均 v6.6；§11.6 仍提 v6.5 已复核/ v6.6 待 52（按轮次正常） | **关闭**（52 后应更新 §11.6） |
| P2-51-3 fact_pruned tombstone | §8 第 331 行：`fact_events(event_type='fact_pruned')` 的 `reason`=canonicalJson({text_sha256,refs_json,authority,bytes,retired_reason})；事实行删除前写 | **关闭**（reason JSON 可审；无单独列） |
| P2-51-4/5 corruption 矩阵/RecoverStore | §8 第 329 行：corruption/other 仅允许 Export（读）/Erase/Reset/Restore/只读查询，拒绝所有业务/控制面写（含 Clear/Cancel/Fail/Resolve*/Cancel/Exclude/Cleanup/RecordToolResult/RecoverStore）；storage readonly 走 §8 第 328 行允许清单；corruption 禁 unlink | **关闭**（`RecoverStore` 不再在 corruption 写；但 external GC 与 RecoverStore 关系见 P1-52-1） |
| P2-51-6 GC 小事务 ledger | §7 第 297 行定义 internal:gc 小事务、txn_ledger、CommitUnknown 重开查账本、已存在按 committed、不存在且文件已不存在则重试 | **基本关闭**；措辞仍含“若 file_state 仍 pending_delete 因后续？” → P2-52-1 |
| P2-51-7 M_T2 verbatim 分支可达性 | §2.5 第 98 行明确“因 T2 facts 过滤已保证 source 必在 T2 可见前缀，实际总走指针分支；verbatim 仅防御性保留” | **关闭** |
| P2-51-8 pinnedTokens 口径 | §3.4 第 179 行明确按 M_new 实际渲染文本计（指针/verbatim）；raw_tail 原文另计 | **关闭** |
| P2-51-9 stateDigest closed_at | threads 不含 closed_at（第 304 行）；closed 由 thread_state.status 表示；`readonly_cause` 入 digest（第 303 行） | **关闭** |
| P2-51-10 compactions_in_run 顺序 | §3.2 第 120-125 行：无候选前缀先处理（120-124），有候选才查 compactions_in_run（125） | **关闭** |
| P2-51-11 retained_item_ids 语义 | `retained_item_ids_json=vector 全部 item ids`（第 193 行）；fork 向量 raw ids；审计语义 | **关闭/记录** |
| P2-51-12 stateDigest 性能 | 仍 O(N) 每 commit/恢复；注记测试固定向量与 perf（第 318 行） | 记录（P2-52-4） |
| P2-51-13 §11.6 状态 | 第 376 行“v6.5 已 51 复核（0 P0，3 P1）；v6.6 修订待红队复核 52” | 待 52 后更新（P2-52-5） |
| P2-51-14/15 scope/audit | 仍 §11.8 范围 + §9 审计细节 | 记录（P2） |
| P2-51-16 CHECK active=>cause NULL | 未加 CHECK；Refresh 会清 | 记录（P2-52-6） |

---

## 1. 剩余 P1

### P1-52-1 external GC 与 §7“RecoverStore 单事务幂等”/postDigest 冲突：任意 CommitUnknown 恢复都会改 `payloads.file_state`，无关已提交事务被判 `RECOVERED_INVALIDATED`

- **前置状态**：某次 `CleanupOldCheckpoints` 已提交并留下 `file_state='pending_delete'` 的 payload（外部 unlink 失败/崩溃/GC effect 未派发）；此后任意业务命令（如 `AcceptInput`/`BeginRun`/`CompleteAttempt`）已提交但 commit 返回 CommitUnknown。
- **触发**：§7 CommitUnknown 步骤 3 执行 `RecoverStore`；§7 第 297 行规定“`file_state='pending_delete'` 的条目由 ... **RecoverStore** 执行：unlink/ENOENT→小事务 `UPDATE payloads SET file_state='deleted'` + event”；§7 第 285 行 `deriveSafeEffects(postRecovery=true)` 也派生 `GCExternalPayloads`；`stateDigest` 第 310 行包含 `payloads.file_state`。
- **问题**：
  1. **无关命令被 invalidation**：原提交事务（AcceptInput/BeginRun 等）的 stored `postDigest` 记录 `file_state='pending_delete'`；RecoverStore 的 GC 小事务把它改为 `'deleted'`；§7 第 290 步比较 stored postDigest 与当前 `digestView` → 不同 → 返回 `{committed:true,recovered:true,invalidated:true,...}`。**AcceptInput/BeginRun 实际已提交且没有失效**，却因一个无关的维护清理被报 INVALIDATED；客户端可能不应用原结果/重试。若原事务本身就是 Cleanup，倒可解释为“GC 完成”；但对任意命令都发生。必须在比较中排除维护性 file_state 变化，或只在原命令为 Cleanup/GC 时执行清理，或给 result 加 `recovered_maintenance` 而非 invalidated。
  2. **RecoverStore 不再是“单事务幂等”**：§7 第 292 行明确 `RecoverStore（单事务幂等，内部命令）`；第 297 行又说 RecoverStore 对每个 payload 执行 unlink + 小事务 `internal:gc`；`recovery_runs.pre_digest/post_digest`（第 295 行）是 RecoverStore 事务前后；**GC 小事务在 post_digest 之后/之外**，导致 `recovery_runs.post_digest` 与当前 view 不一致；`CommitUnknown` 第 290 步比较时用的是 GC 后的 current view，而 recovery 自己的 post_digest 记录的是 GC 前；`RecoverStore` 的“单事务/幂等二次不写行”语义被破坏。
  3. **`deriveSafeEffects(postRecovery=true)` 与 RecoverStore 重复/顺序**：RecoverStore 已 unlink 并置 deleted；derive 又派生 `GCExternalPayloads`（幂等空操作，可接受）；但若 RecoverStore 因 corruption 跳过、derive 也禁止，OK；若 RecoverStore 只做部分、derive 继续；两处都要遵守 `readonly_cause`；需明确“RecoverStore 内不 unlink，只由 deriveSafeEffects 执行 GC”，或反之，否则两套执行器/两套 ledger/两套失败处理。
  4. **GC 小事务 CommitUnknown 的措辞**：第 297 行“已存在则按 committed 处理（**若 file_state 仍 pending_delete 因后续？只重试幂等**）”含未决问号；若 ledger 存在但行仍 pending_delete（例如 committed 后又被什么改回/未更新？理论上事务原子，不应），语义未定。`internal:gc` 小事务的 postDigest/CommitUnknown/恢复未完全对齐 §7 主协议（它是否走 RecoverStore 递归？是否受 `readonly_cause`/`corruption` 限制？）。
- **必须修订（二选一）**：
  - (A) **RecoverStore 内部不执行外部 unlink/GC 小事务**，保持单事务；RecoverStore 只做 attempt/tool/thread/seal + `recovery_runs`；external GC 由 `deriveSafeEffects(postRecovery=true)` 的 `GCExternalPayloads`（或独立 `ResumeGc` 命令）执行，每个 payload 用小事务/`internal:gc` ledger；CommitUnknown 的 postDigest 比较只对原业务事务，**不把维护性 file_state 变化算作原事务 INVALIDATED**（或在 postDigest 比较前先执行/排除 `payloads.file_state` 中的 pending_delete→deleted 维护变化）；`recovery_runs.post_digest` 不含 GC 结果，或明确 recursive recovery。
  - (B) 保留 RecoverStore 内 GC，但把 `RecoverStore` 定义为“一个逻辑恢复流程 = 多个事务（主恢复事务 + internal:gc 小事务）”，更新 §7 第 292/295 行、`recovery_runs` 的 pre/post 定义、`CommitUnknown` 比较字段（排除维护性 file_state 变化或仅在原事务 Cleanup 时 invalidated）；明确 corruption/other 禁止。
  - 补测试：Cleanup 留下 pending_delete→后续 AcceptInput CommitUnknown→原 AcceptInput 返回原 committed（不被 GC 判 INVALIDATED）；Cleanup 自身 CommitUnknown→GC 后返回结果/INVALIDATED 期望；unlink 失败/ENOENT/小事务 CommitUnknown/RecoverStore 崩溃；corruption 不 unlink；`recovery_runs.post_digest` 与 current 一致。
- 备注：此项是 v6.6 新引入的 **技术性矛盾**（不是 P0 数据损坏），但会使 CommitUnknown 结果语义和 RecoverStore 幂等契约不可解释；P1。

### P1-52-2 §11 未关闭的产品/证据门禁（同 48/49/50/51）

- §11.1 硬约束产品策略；§11.2 240+ 步不写 note oracle；§11.3 Guncat verified_fact/artifact_hint 工具回执实查；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围；§11.6 待 52 复核（本文件）。
- **仍未关闭**；即使 P1-52-1 修完，仍需用户裁决 + 真机/真实数据证据才可谈开工。design 自列为阻塞，本文件同意。

---

## 2. 残余 P2

- **P2-52-1 GC 小事务 CommitUnknown 问号**：§7 第 297 行“已存在则按 committed 处理（若 file_state 仍 pending_delete 因后续？只重试幂等）”——“因后续？”未决；明确 ledger 存在但行仍 pending_delete 时的处理（理论上不应；若发生，以 ledger 为准、重试 UPDATE pending_delete→deleted 幂等）。
- **P2-52-2 `readonly_cause='other'` 与 GC**：§7 第 297 行只说“corruption readonly 禁止 unlink”；§8 第 329 行 corruption/other 均拒绝 RecoverStore/写；`other` 下是否禁止 GC/derive 删除需与 §8 对齐；建议 external GC 仅 `readonly_cause=IS NULL OR 'storage'`（或 `status='active'`/storage readonly）执行。
- **P2-52-3 `stateDigest` 维护性 `file_state` 变化**：即使采用 (A)，`stateDigest` 含 `payloads.file_state` 使 pending_delete→deleted 改变 digest；`CommitUnknown` 原事务比较需排除该维护变化（或原事务 Cleanup 才计）；`gc_runs`/`events` 不参与；`payload` 正文/content_hash 不变；定义清楚。
- **P2-52-4 `stateDigest` 性能/O(N)**：每 commit/恢复对所有 items/payloads/facts/payload_refs 计算；240+ 步 P95 未测；固定向量待补。
- **P2-52-5 §11.6 状态**：本 52 后应更新为“v6.6 已红队 52 复核（0 P0，1 P1?）/待修”；当前仍“v6.6 待 52”。
- **P2-52-6 `conversation_state` CHECK：status='active' => readonly_cause IS NULL** 未加；`readonly_cause` 在 active 时由 Refresh 清，但异常路径可能遗留。
- **P2-52-7 `M_new` 指针行 `source item <id>`**：已中文可读；但模型仍看不到 `item_id`，只能凭“原文见上下文保留的该 user 消息”找原文；建议用可见序号/位置描述（或保留 verbatim + raw_tail 去重）；M_T2 同。`pinnedTokens` 口径已修（指针/原文）。
- **P2-52-8 `M_T2`/fork 预算**：`M_T2` 指针/verbatim 渲染、T2 facts 复制后，ForkThread 未预检 T2 向量 `projectedTokens ≤ hardWindow`；若父向量+M_T2 超窗，T2 首次 `Prepare` 才 `BLOCKED_CONTEXT_CAPACITY`/触发压缩；Fork 前预检或明确可接受。
- **P2-52-9 `T2`/`M_T2` 指针分支简化**：§2.5 第 98 行已说实际总走指针；verbatim 仅防御；M_T2 `pinnedTokens` 预算未单列（T2 安装/Prepare 检查）。
- **P2-52-10 `fact_pruned` reason JSON**：内容 {text_sha256,refs_json,authority,bytes,retired_reason}；`refs_json` 可能较长，`fact_events.reason` 无上限，可能接近 16KiB/2MB；需长度上限/外置；审计查询需解析 JSON；`stateDigest` 含 `reason`（整 JSON）；固定格式/测试。
- **P2-52-11 `gc_runs`/`events('gc_run')`**：`gc_runs` 有 removed_payload_ids/freed_bytes；GCExternalPayloads 小事务只改 payloads/file_state + event，是否写 gc_runs/removed_payload_ids 一致；`gc_runs` 已 committed，GC 后 `freed_bytes` 可能不更新（清理时未真正删文件）；需定义统计口径（承诺 freed vs 实际 freed）。
- **P2-52-12 `CleanupOldCheckpoints` 的 `GCExternalPayloads` 首次 effects**：若 Cleanup 在正常提交后 effect 派发失败（非 CommitUnknown），`deriveSafeEffects(postRecovery=false)` 是否派生 GCExternalPayloads？当前第 285 行 postRecovery=true 才列；正常失败/重试路径需明确（Cleanup 首次 effects 含，但 effect 丢失后如何重试；startup/RecoverStore 的 pending_delete 扫描可兜底；若 RecoverStore 不清单事务则需定义）。
- **P2-52-13 `recovery_runs.actions_json ≤16KiB`**：GC actions（unlinked/ENOENT/failed payload ids）多时超限；需计数/摘要或 payload_ref；`actions_count`；审计。
- **P2-52-14 `stateDigest` `payloads.external_path`**：跨设备/重开路径稳定；若 external 路径含会话随机名，需固定；不含正文（content_hash）；P2。
- **P2-52-15 `P2-51-11 retained_item_ids_json`**：fork 向量“raw ids”不含 M_T2/旧 summary；压缩安装 `retained=vector全部 ids`；两处语义不一致；审计读模型需说明。
- **P2-52-16 `P2-51-14/15` scope/audit**：WorldState/remote/legacy 仍 §11.8；price_book/recovery_runs/events 大小、gc_runs 细列、状态标签/§11.6 更新等；`stateDigest` 固定向量/性能待验证。
- **P2-52-17 `Cleanup`/`GC` 与 `readonly_cause='storage'`**：`Cleanup` allowed；GC unlink allowed；`RecordToolResult` inline only；`RecoverStore` writer；好；`Cleanup` 后 `RefreshStorageStatus` 若仍≥hard readonly；继续清理；好。
- **P2-52-18 `T2` `M_T2` `memory_snapshot`/fact pruning**: dedupe; good.
- **P2-52-19 `§11.6` "v6.6 修订待 52"**; update.

---

## 3. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** 50/51 的 P0/P1 已关闭（P0 0；P1-51-1/2 已修）；但 v6.6 新引入 **P1-52-1（external GC 与 RecoverStore 单事务/postDigest/无关命令 INVALIDATED）**，且 **P1-52-2（§11 产品/证据门禁）** 仍未关闭。**不能把“P0 已 0”当开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P1-52-1** 明确 external GC 的执行器/事务边界：RecoverStore 保持单事务（GC 由 deriveSafeEffects/显式 ResumeGc），或把 RecoverStore 定义成多事务恢复流程并更新 `recovery_runs.post_digest`/`CommitUnknown` 比较；**无关已提交命令不因维护性 file_state 变化被判 INVALIDATED**；清理 §7 第 297 行问号；补 Cleanup→AcceptInput CommitUnknown、Cleanup 自身 CommitUnknown、ENOENT/unlink 失败/小事务 CommitUnknown/corruption 测试。
2. **P1-52-2 §11** 未关闭门禁：
   - 硬约束产品策略（pin vs 自动识别）需用户裁决；
   - working_notes 不写 note 的 240+ 步 oracle；
   - Guncat verified_fact/artifact_hint 工具回执实查；
   - token/成本真实校准（0.80/5%、recent 20k、memory 预算、summaryWindow 默认）；
   - RDB 真机探针（WAL-reset/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability）；
   - 存储 256MiB/soft-hard/旧 checkpoint 保留 8/只读/清理策略；
   - WorldState/remote/legacy 是否纳入 v1。
3. **P2 建议随规格修**：GC 小事务问号/`other` 只读/维护性 file_state 与 digest（P2-52-1/2/3）；M_new 指针定位/序号（P2-52-7）；M_T2 fork 预算（P2-52-8）；fact_pruned reason 长度/解析（P2-52-10）；freed_bytes 统计（P2-52-11）；正常/恢复 GC effect 重试（P2-52-12）；recovery actions≤16KiB（P2-52-13）；§11.6 状态（P2-52-5）；CHECK active→cause（P2-52-6）；stateDigest 固定向量/性能（P2-52-4）。

### 必须用户裁决/真实证据项（同 §11）

- 硬约束：显式 pin 保护 vs 自动抽取所有硬约束；若自动需规则/UI/提取器+预算。
- 存储：256MiB 默认、soft/hard、旧 checkpoint 保留 8、hardLimit 只读、Cleanup 例外、corruption 只读；用户是否接受。
- working_notes 语义保证（oracle 失败则 host 自动抽取/plan）。
- verified_fact/artifact_hint 依赖的工具回执能力。
- token/成本真实 provider 数据与反事实。
- RDB 真机探针通过前不得开工生产实现。
- WorldState/remote/legacy 范围确认。

### 可延后/验证阶段

- 残余 P2（GC 问号/统计、M_T2 预算、fact_pruned reason 大小、recovery actions、stateDigest 固定向量/性能、审计/price_book 细节、版本状态更新等）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 4. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.6 378 行并对照 51/50/49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.6 的公正判断：51 的 P1-51-1 已真实修正（五处 hasWork 一致）；P1-51-2 核心协议（RecoverStore/deriveSafeEffects/Cleanup effects/小事务 ledger/corruption 禁删）已补齐；P2 多数已处理。剩余 **P0 0、P1 2（P1-52-1 GC/RecoverStore 单事务/digest、P1-52-2 §11）**；P1-52-1 是技术性闭合缺口，修完后进入 §11 用户/证据门禁与独立验证；**§11 未过前仍不得开工**。

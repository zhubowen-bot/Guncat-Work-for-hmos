# 51 — Lean v6.5（design/32 @`771be0a`）独立红队复审：50 号关闭度与新反例

时间：2026-12-31 UTC（Round 18）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `771be0a`，revision `b048edea...`，377 行，正文标题/状态 v6.5）
依据：`research/50`（本人上一轮）、`research/48/49/47/44`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.5 对 50 号的修订质量高——**P0-50-1（三处 hasWork 公式、after_item user sampled 重生成）已闭合**；**P1-50-1（M_T2 复用 pinned 指针规则）与 P1-50-2（readonly_cause + Refresh 只对 storage/active 自动恢复 + corruption 命令矩阵）已闭合**；P2 的标题/状态 v6.5、stateDigest threads 去 closed_at、fact_pruned 入枚举、ClearCompactionRequest 问号、无候选前缀优先于 compactions_in_run、Cleanup external pending_delete→deleted 协议、stateDigest readonly_cause 等也基本处理。**但仍有 3 条 P1：§5 第 251 行 `BeginRun` 仍保留旧 hasWork 公式（与 §3.2/§3.5/INV 冲突，会为 after assistant final/before user 启动空 run）；Cleanup external GC 的“RecoverStore/GC 幂等重试”未落进 §7 RecoverStore/deriveSafeEffects（CommitUnknown 后 pending_delete 文件可能不重试）；§11 用户/证据门禁仍未关闭。** 没有新的 P0。**仍阻塞开工**，因为 P1-51-1/2 是规格矛盾/清理链缺口，且 §11 未过；本文件不是通过证书。

---

## 0. 50 号 P0/P1/P2 关闭度

| 50 项 | v6.5 处理 | 判定 |
|---|---|---|
| P0-50-1 hasWork 去尾 user | §3.2 第 130 行、§3.5 第 225 行、INV-C2 第 356 行统一为 `pendingAccepted>0 OR visibleTailIsUserMessage(E)（尾 user 不论 pending/sampled） OR E 中 pending user_message OR unansweredToolCycleExists(E)`；§2.4 第 88 行“after user regenerate 成功”一致 | **关闭**；但 §5 第 251 行仍是旧式 → P1-51-1 |
| P1-50-1 M_T2 pinned 指针 | §2.5 第 98 行：M_T2 与 M_new 复用同一 pinned 去重规则；source 在 T2 visible raw/向量（raw_suffix_prefix/raw_prefix_items/parent vector 保留项/pending raw_tail）→指针行，否则 verbatim；补三例 | **关闭**；M_new 指针文本仍 `see item <id>` → P2-51-1 |
| P1-50-2 Refresh 清 corruption readonly | `conversation_state.readonly_cause('storage'|'corruption'|'other')`；§8 第 327-328 行：storage 只读/active 才自动更新；corruption/other 不清；corruption 下 Cleanup/SaveNote 等改库拒绝，仅 Export/Erase/Recover/Resolve 控制面；stateDigest 含 readonly_cause | **关闭**；corruption 下 Recover/control 边界与 §3.5 细节见 P2 |
| P1-50-3 §11 门禁 | 仍列 §11.1-5/7 | **未关闭** → P1-51-3 |
| P2 标题/状态 | 标题/状态 v6.5；但 §1 第 19 行“v6.4 冻结候选”、§7 第 298 行“v6.4 唯一算法”未同步 | 部分（P2-51-2） |
| P2 stateDigest closed_at | threads 去 closed_at（第 303 行）；closed 由 thread_state.status 表示；exclusion 一致 | **关闭** |
| P2 fact_pruned 枚举 | `fact_events.event_type` 增 `fact_pruned`（第 33 行）；§8 写 tombstone+gcruns | **关闭**（字段承载见 P2-51-3） |
| P2 ClearCompactionRequest 问号 | 第 206 行改为“任意状态（含 idle；readonly 允许）…”，无问号 | **关闭** |
| P2 真值表顺序 | §3.2 第 120-125 行：先枚举无候选前缀（第 121-124 行），有候选才检查 `compactions_in_run>=2`（第 125 行） | **关闭** |
| P2 Cleanup external GC | §8 第 330 行：pending_delete→commit 后 actor GC effect→deleted；失败/崩溃保持，宣称“下次 open/RecoverStore/GC 幂等重试”；stateDigest 含 file_state | **部分关闭**：§7 RecoverStore/deriveSafeEffects 未包含 GC 重试 → P1-51-2 |
| P2 M_new 指针可读性 | M_T2 第 98 行改善为“原文见上下文保留的该 user 消息…”；M_new 第 179 行仍 `see item <source_item_id>` 并称模型可经 item 引用读原文 | **部分**（P2-51-1） |

---

## 1. 剩余 P1

### P1-51-1 §5 第 251 行 `BeginRun` 仍用旧 hasWork（“visibleHistory 含 user_message”）→ 与 §3.2/§3.5/INV 冲突，会为 after assistant final/before user 启动空 run

- **前置状态**：v6.5 已把 §3.2 第 130 行、§3.5 第 225 行、INV-C2 第 356 行统一为 `pendingAccepted>0 OR visibleTailIsUserMessage(E) OR E 中 pending user_message OR unansweredToolCycleExists(E)`；INV-A1 第 359 行也写“BeginRun 的 hasWork 与 §3.2 同式”。但 **§5 第 251 行 run 生命周期**仍写：“`BeginRun`…有工作（pending accepted inputs 或 **`visibleHistory` 含 user_message** 或 `unansweredToolCycleExists(E)`）；设置 active_run…”。
- **触发**：`ForkThread({boundary:{kind:'after_item', item_id:A}})`（A=assistant final）或 `before_item user_message`（编辑）后 T2 的 E 含旧 user_message、尾为 assistant final（无 pending、无 T_tail）；或任何普通已答完对话调用 BeginRun。
- **问题**：
  1. 按 §5 第 251 行，**E 只要历史里有 user_message 就 hasWork=true** → `BeginRun` 会成功设置 active_run；但随后 `PrepareSampling` 按 §3.2 第 130 行正确判定 hasWork=false → `NO_WORK`；orchestrator 再调 `EndRun`。**产生空 run/无意义 UI 状态与审计**，与 §3.5 第 225 行“BeginRun 必须 hasWork=true（新式）”的拒绝行为相反。实现者若只照 §5 写 BeginRun，会接受 §3.5/INV 明确拒绝的调用。
  2. 与 lead 所列“三处 hasWork”口径不一致：实际是 **四处**（§3.2、§3.5、INV-C2 已改；§5 run 生命周期未改），加上 INV-A1“同式”的引用形成直接矛盾。
  3. 反向风险：若实现者以 §5 为权威、把 §3.2 也按旧式（含旧 user）实现，则 after_item assistant final/before_item user 会通过 BeginRun→Prepare？§3.2 旧式 hasWork 为真，Prepare 会为“已答完的对话”创建新 turn attempt、把 assistant final 之后的旧 user 重发给模型 → 多生成一轮（不是重生成），直接违背“after assistant final 分支不自动继续”的设计。当前 §3.2 是新式，故暂不触发，但文本矛盾必须消除。
- **必须修订**：§5 第 251 行（以及 §5 中任何 BeginRun 描述）改为与 §3.2/§3.5/INV 完全同式，并明确 `after_item assistant final`/`before_item user`（无 pending/T_tail/flags）**必须返回 no-work/BeginRun 拒绝**；把 §3.2/§3.5/§5/INV-C2/INV-A1 五处做一次文本一致性检查；补“after assistant final→BeginRun 拒绝”“before user→BeginRun 拒绝”“after user sampled→BeginRun 成功”三测试。修完后 §5 第 251 行可引用“同一 v6.5 公式”而非重写。

### P1-51-2 Cleanup external GC 的“下次 open/RecoverStore/GC 幂等重试”未落进 §7 RecoverStore/deriveSafeEffects

- **前置状态**：`CleanupOldCheckpoints` 事务把选定 payload 设 `file_state='pending_delete'`、写 `gc_runs(committed, removed_payload_ids)`；commit 后由 **actor GC effect** 删除 external 文件：成功→小事务 `file_state='deleted'`+event；失败/崩溃→保持 pending_delete；§8 第 330 行明确说“**下次 open/RecoverStore/GC 幂等重试**（文件不存在视为已删除）”。但 §7 RecoverStore 动作（第 292-296 行）只处理 attempts/tool_calls/thread_state/recovery，不含 external GC 重试；§7 `deriveSafeEffects`（第 279-285 行）与 postRecovery 派生列表也不含 GC/unlink；§7 effect 清单无 `DeleteExternalFiles/GC`。`CleanupOldCheckpoints` 也未列 effects。
- **触发**：`CleanupOldCheckpoints` 的 CommitUnknown/提交后进程崩溃/GC effect 派发失败/外部 unlink 失败；`pending_delete` payload 行与 external 文件留下；下次 `open`/`RecoverStore` 未重试（或仅靠 actor 自创 GC，未在 spec）。
- **问题**：
  1. `CommitUnknown` 已提交时，§7 第 288 步查 ledger→committed；RecoverStore 无 GC 动作；`deriveSafeEffects` 只派生 UI/Sampling/Checkpoint，**不派生 unlink**；原 Cleanup 的首次 effects（若含 unlink）因 commit 异常未派发；**文件不删、`file_state` 停在 pending_delete**；`gc_runs.removed_payload_ids` 已承诺清理但未完成；`file_state` 变化到 `deleted` 的“小事务”永远不发生。下次 `CleanupOldCheckpoints` 或许会重扫，但 §7 说 RecoverStore 重试并未实现。
  2. `deriveSafeEffects` 的“安全派生”原则（已提交未派发效果可幂等派生）未覆盖 external 文件删除这一**外部副作用**；既不自动重放，也无 `ResumeGc`/`open` 扫描清单。若把它归为“不可重放外部 effect”，就要明确：`pending_delete` 只在下一次 `CleanupOldCheckpoints`/显式 GC 命令重试，不能写“RecoverStore 重试”；否则需要把 `DeletePendingExternalFiles` 列入 RecoverStore 的保守幂等动作（文件不存在视为 deleted；删除成功再小事务置 deleted）。
  3. `stateDigest` 含 `payloads.file_state`；`pending_delete`→`deleted` 是真实状态变更，会改变 digest；若 GC 小事务本身 CommitUnknown，其 postDigest 与恢复后 deleted 状态要一致；当前未定义该小事务的恢复/ledger。
  4. **`Cleanup` 在 corruption readonly 下** line 327 允许、line 328 拒绝；`RecoverStore` 在 corruption 下允许；需明确“corruption 下不执行 GC 删除”的优先级（避免边恢复边删文件），当前未写。
- **必须修订**：
  - 二选一并写死：(A) 在 §7 RecoverStore 动作中增加 `external_gc_retry`：对 `file_state='pending_delete'` 的 payload，若 `external_path` 存在则 unlink，不存在视为成功；小事务置 `file_state='deleted'`+event（该小事务也走 ledger/postDigest/Recover）；`deriveSafeEffects(postRecovery=true)` 不自动 unlink，只允许 `RecoverStore` 的确定性重试（或仅由 `open` 启动 GC 命令）；或 (B) 删除“RecoverStore 重试”的承诺，明确 GC 仅由显式 `CleanupOldCheckpoints`/`RunGc` 重试，pending_delete 保留直到下一次显式清理，并更新 §7/§8/INV。
  - 修 §7 effect 清单/`deriveSafeEffects`、`CleanupOldCheckpoints` 的 effects、GC 小事务的 CommitUnknown 规则；补“Cleanup CommitUnknown 已提交→重启→pending_delete 文件存在/缺失→deleted”“unlink 失败→重试”测试；corruption 下不得 unlink。

### P1-51-3 §11 仍未关闭的产品/证据门禁（与 48/49/50 相同）

- §11.1 硬约束产品策略（显式 pin vs 自动识别）；§11.2 240+ 步不写 note oracle；§11.3 Guncat verified_fact/artifact_hint 工具回执实查；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围；§11.6 本文件之外仍需独立反例与可执行验证。
- 这些仍未关闭；**即使 P1-51-1/2 修完，仍需用户裁决 + 真机/真实数据证据才可谈开工。** design 自己列为阻塞，本文件同意。

---

## 2. 残余 P2

- **P2-51-1 `M_new` pinned 指针可读性**：§3.4 第 179 行仍用 `[factId][pinned] see item <source_item_id>`，并称“模型仍可从指针经 item 引用读到精确原文”。但 transcript item 的 `item_id` 是带外 metadata（§1 第 26 行 meta 不可见；模型 prompt 只看到内容），模型看不到 id 索引；若 pinned 源在 raw_tail，原文确实在上下文尾部，模型或可凭文本匹配，但“see item <id>”本身无法定位。M_T2 第 98 行已改成“原文见上下文保留的该 user 消息（source item <id>；不重复全文）”，比 M_new 更可读；建议 M_new 同样写“原文见后文保留的该 user 消息”并明确其位置/引用格式，或干脆保留 pinned 原文并去掉 raw_tail 原项（后者违背 raw_tail 原序）。至少统一 M_new/M_T2 文本，并验证模型可识别。
- **P2-51-2 版本标注残留**：标题/状态已 v6.5，但 §1 第 19 行“（v6.4 冻结候选）”、§7 第 298 行“（v6.4 唯一算法）”、§2.4 标题“[v6.3]”等标注未同步；非行为问题，但归档/引用易误读。建议统一为 v6.5 或“当前版本”。
- **P2-51-3 `fact_pruned` tombstone 字段承载**：`fact_events` 枚举已加 `fact_pruned`（第 33 行），但 §8 第 330 行要求 tombstone 含 `fact_id,text_sha256,refs_json,authority,reason`；`fact_events` 列只有 `fact_event_id,fact_id,owner_thread_id,event_type,related_fact_id,reason,created_txn,created_at`（无 text_sha256/refs_json/authority 列）。要么把这三个字段放进 `reason` JSON / 新列，要么写 `events(type='fact_pruned',payload=...)`；当前落点未定，审计无法取回 tombstone 的 text hash/refs/authority。补列或明确 JSON schema。
- **P2-51-4 corruption readonly 下的命令矩阵细节**：§8 第 327 行通用 readonly 允许 `CleanupOldCheckpoints/CancelRun/EndRun/FailAttempt/ClearCompactionRequest/RecordToolResult/ResolveToolOutcome/...`；第 328 行又说 corruption 下 CleanupOldCheckpoints/SaveNote 等改库命令拒绝，只允许 Export（读）/Erase/Recover/Resolve 等“不破坏现场的控制面或显式恢复命令”。**CancelRun/EndRun/FailAttempt/ClearCompactionRequest/CancelInput/ExcludeInput/RecordToolResult/ResolveToolOutcome** 在 corruption 下哪些允许未逐一列；`RecoverStore` 在 corruption 下允许写恢复动作（attempts/tools/events）是否“不破坏现场”需说明；`EraseConversation` 在 corruption 下是否允许（销毁 key/删库）也需明确。建议给 `readonly_cause` × 命令的二维矩阵。
- **P2-51-5 `RecoverStore` 与 corruption**：§8 允许 corruption 下 RecoverStore；RecoverStore 会写 attempts/tool/items（封口 outputs）/recovery_runs；若 corruption 只读是“不自动写”，则 RecoverStore 是否应仅在 storage readonly 下写、corruption 下只读扫描/报告？至少写清；否则与“损坏只读保现场”有张力。
- **P2-51-6 `Cleanup` 的 GC 小事务 `file_state='deleted'`**：§8 说“成功→小事务 `file_state='deleted'`+event”，该小事务未走 `txn_ledger`/postDigest/Recover 规则（P1-51-2）；且 `stateDigest` 含 file_state，`Cleanup` 的 stored postDigest 是 pending_delete，GC 后 deleted 是另一状态；需定义小事务的 ledger/恢复/是否影响 `CommitUnknown` 原结果（原结果已返回；后续 GC 事务独立）。P2/P1。
- **P2-51-7 `M_T2` 指针与 T2 facts 过滤**：§2.5 第 98 行说 source 在 T2 visible raw/向量（含 parent vector 保留项）→指针，否则 verbatim；但 T2 facts 过滤第 93 行已要求 source 在 T2 prefix（raw_prefix/派生向量）且非 install_artifact，**pinned 被复制者必在 prefix，而 T2 派生向量保留 prefix 全部 raw 项（除旧 M/旧 summary）**，所以实际 M_T2 对所有 pinned 都走指针、verbatim 分支几乎不可达（只有 source 不在 prefix 被 fork 排除 → fact 不复制，无条目；source install artifact → 不复制）；请核对“verbatim 分支”是否还有真实语义（可能用于 source 在 prefix 但被旧 M 过滤/compressed？T2 向量是 parent vector + raw_suffix，prefix 内 raw 都保留；raw 路径 raw_prefix 保留；确实）——若无可达场景，简化规则并说明，避免实现分歧；另 `M_T2` 指针的 `source_item_id` 在模型不可见情况下同上 P2-51-1。
- **P2-51-8 `M_new`/`M_T2` 指针与 `pinnedTokens` 预算**：指针行仍占 token，`pinnedTokens` 预算按渲染后；原 pinned 源在 raw_tail 的 token 计入 raw_tail 投影；两者合计可能超 hardWindow；安装 §3.4 预检覆盖；需确认 `pinnedTokens` 计算是否用指针文本（而非 verbatim），否则会误判 `BLOCKED_MEMORY_CAPACITY`。当前文本未说 `pinnedTokens` 是渲染前还是渲染后。
- **P2-51-9 `stateDigest` `threads` 去 closed_at 后**，`threads.closed_at` 仍存在但不参与；`ForkThread` 的 closed_at 失效/审计用；无行为影响。`stateDigest` 仍含 `payloads.external_path`（路径字符串；跨 re-open 稳定需确认）；`items_meta.payload_ref`；`meta_hash` 的 canonical 化；`payloads.content_hash` 的外部文件内容在 unlink 前/后不变；测试固定向量。`threads` parent/fork 已含。
- **P2-51-10 `compactions_in_run` 与无候选优先序已修**；但 `compactions_in_run>=2` 仍有 active_run/有候选时 BLOCKED；`CancelRun`/`BeginRun` 重置；`ClearCompactionRequest` 不清计数；`RequestCompaction retry` 清 0；行为一致；仅记录。
- **P2-51-11 `T2`/`M_T2` `retained_item_ids_json=vector中raw ids`**：M_T2/旧 summary 不在 raw ids；审计“retained”是否应含 install artifact M/S；`checkpoint` 审计字段语义；不阻塞。
- **P2-51-12 `stateDigest` 性能/O(N)**：240+ 步每 commit/恢复算 O(N) items/payloads/facts; 已注记测试；需预算（P95）。
- **P2-51-13 `§11.6 design/32 尚未红队复核`**：本轮即复核；该条应在下一版更新为“已得 51 号结果/仍待可执行验证”；不是规范 bug。
- **P2-51-14 `RetainedContext`/`ActiveInputContext`/WorldState 等 Codex 其余映射**：仍 §11.8/§12.6 范围；v1 不做需用户确认。
- **P2-51-15 `price_book`/`recovery_runs.actions_json`/`events payload` 大小、`gc_runs` 细列、`stateDigest` 排除清单与新增 `fact_pruned` 字段**：审计细节，未过实现验证。
- **P2-51-16 `Readonly` `RefreshStorageStatus` 在 active 且 `readonly_cause` 非空时**：正常不变量；若遗留脏值，Refresh 会清 NULL；建议 CHECK `status='active' => readonly_cause IS NULL`。
- **P2-51-17 `§3.2` 第 124 行 no-candidate TURN_PLAN 与 `hasWork=false`**：`active_run` 存在但无工作→清 flag/NO_WORK；若 `active_run==null` manual→NO_WORK clear；与 P1-51-1 §5 冲突时需统一。
- **P2-51-18 `T_tail`/`hasWork` 极端**：`visibleTailIsUserMessage` 需在 excluded 过滤后的 E 上判定；`after_item assistant final`/`before_item user` 无 pending/T_tail；已写；测试。

---

## 3. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** 50 的 P0-50-1、P1-50-1/2 已关闭；v6.5 未引入新的 P0。但 **P1-51-1（§5 BeginRun 旧 hasWork 与 §3.2/§3.5/INV 矛盾）** 是核心命令的文本/行为不一致，**P1-51-2（Cleanup external GC 的 RecoverStore/GC 重试未落 §7/deriveSafeEffects）** 是清理/恢复链缺口；**P1-51-3 §11 用户/证据门禁仍未过**。**不能把“50 P0 已关闭”当成开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P1-51-1** 修 §5 第 251 行 BeginRun hasWork 为 v6.5 同式；统一 §3.2/§3.5/§5/INV-C2/INV-A1；测 after assistant final/before user（拒绝）与 after user sampled（成功）。
2. **P1-51-2** 把 Cleanup external GC 重试纳入 §7 RecoverStore/deriveSafeEffects/effect 清单（或删“RecoverStore 重试”承诺并明确只由显式 Cleanup/RunGc 重试）；定义 GC 小事务 ledger/CommitUnknown/corruption 下不删；补 pending_delete 文件存在/缺失/unlink 失败测试。
3. **P1-51-3 §11** 未关闭门禁：
   - 硬约束产品策略（pin vs 自动识别）需用户裁决；
   - working_notes 不写 note 的 240+ 步 oracle；
   - Guncat verified_fact/artifact_hint 工具回执实查；
   - token/成本真实校准（0.80/5%、recent 20k、memory 预算、summaryWindow 默认）；
   - RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/2s/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability）；
   - 存储 256MiB/soft-hard/旧 checkpoint 保留 8/只读/清理策略；
   - WorldState/remote/legacy 是否纳入 v1。
4. **P2 建议随规格修**：M_new 指针文本统一为可读（P2-51-1）；版本标注 v6.4→v6.5（P2-51-2）；fact_pruned tombstone 字段承载（P2-51-3）；corruption×命令二维矩阵与 RecoverStore 行为（P2-51-4/5）；GC 小事务 ledger（P2-51-6）；M_T2 verbatim 分支可达性/规则简化（P2-51-7）；pinnedTokens 指针/原文预算（P2-51-8）；stateDigest 固定向量/性能（P2-51-9/12）。

### 必须用户裁决/真实证据项（同 §11）

- 硬约束：显式 pin 保护 vs 自动抽取所有硬约束；若自动需规则/UI/提取器+预算。
- 存储：256MiB 默认、soft/hard、旧 checkpoint 保留 8、hardLimit 只读、Cleanup 例外、corruption 只读；用户是否接受。
- working_notes 语义保证（oracle 失败则 host 自动抽取/plan）。
- verified_fact/artifact_hint 依赖的工具回执能力。
- token/成本真实 provider 数据与反事实。
- RDB 真机探针通过前不得开工生产实现。
- WorldState/remote/legacy 范围确认。

### 可延后/验证阶段

- 残余 P2（版本标注、fact_pruned 字段、corruption 矩阵、GC 小事务、M_T2 verbatim 分支、pinnedTokens 预算、stateDigest 固定向量/性能、audit/price_book 细节）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 4. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.5 377 行并对照 50/49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.5 的公正判断：50 的 P0-50-1、P1-50-1/2 与多数 P2 已真实修正（hasWork 三处、M_T2 pinned 指针、readonly_cause/Refresh、stateDigest closed_at/fact_pruned、ClearCompactionRequest、无候选优先序、Cleanup external 协议）；剩余 **P0 0、P1 3**（§5 BeginRun 旧式、Cleanup GC 重试未落 §7、§11 门禁），其中前两条是文本/链路闭合问题，修完后再进入独立验证/用户裁决；**§11 未过前仍不得开工**。

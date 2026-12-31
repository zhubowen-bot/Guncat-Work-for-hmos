# 50 — Lean v6.4（design/32 @`32fae2f`）独立红队复审：49 号关闭度与新反例

时间：2026-12-31 UTC（Round 17）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `32fae2f`，revision `d65e6f94...`，377 行；提交称 v6.4，正文标题/状态仍写 v6.3）
依据：`research/49`（本人上一轮）、`research/48/47/44`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.4 对 49 的关单质量较高——**P0-49-1（fork T2 完整 INSERT/status/current/M_T2 source+install_artifact、raw 向量首项 M_T2）与 P0-49-2（无前缀真值表、ClearCompactionRequest、idle manual、TURN_PLAN 无 grace、compaction_unavailable）均已按反例修正**；**P1-49-1（compaction digest/covered/profile）、P1-49-2（postDigest 时点、stateDigest 字段扩展）、P1-49-3（checkpoint 列/gc_runs）、P1-49-4（readonly 命令矩阵/RefreshStorageStatus）、P1-49-5（raw_tail pinned 指针/33rd pin/assistant 共用预算/旧 facts prune）、P1-49-6（AcceptInput 并发与安装重算）** 也基本关闭。**但 v6.4 新引入 1 条 P0 回归：`hasWork` 改为只认 pending user + unanswered tool cycle 后，ForkThread `after_item user_message`（重生成/继续）在用户消息已 sampled 的正常情况下既过不了 BeginRun 也过不了 Prepare，regenerate 永久 NO_WORK。** 另有 **P1-50-1**（fork 的 `M_T2` 未应用 pinned 指针去重）、**P1-50-2**（`RefreshStorageStatus` 可把损坏只读清回 active）、**P1-50-3**（§11 未关闭门禁）。**仍阻塞开工**，不建议现在写代码；本文件不是通过证书。

---

## 0. 49 号 P0/P1 关闭度

| 49 项 | v6.4 处理 | 判定 |
|---|---|---|
| P0-49-1 fork T2 thread_state/M_T2 | §2.4 两条路径完整 INSERT：`status='active'`、`current_checkpoint_id=derivedCpId`、base/head/next/sampled/generation/grace；`M_T2` 明示 `kind='memory_context', source='install', install_artifact=true, role=NULL`，向量最前；raw visible 走 checkpoint 首项 M_T2；T2 threads 行完整 | **关闭** |
| P0-49-2 无前缀/flags | §3.2 第 118-130 行唯一真值表：>hard→BLOCKED；≤hard 且 force→IRREDUCIBLE_FORCE；否则安全 TURN_PLAN（无需 grace）/idle manual NO_WORK{compaction_unavailable}，清 compact_requested/grace；`ClearCompactionRequest`；`BLOCKED_SUMMARY_WINDOW` 仅候选前缀最小超窗 | **关闭**（残余见 P2） |
| P1-49-1 compaction digest | §3.1 设 `covered_visible=plan.prefixItemIds`、`covered_input='[]'`、`profile=summaryProfile`、`profile_hash=sha256(summaryProfile)`、`projection_fingerprint={threadId,prefix,memoryFactIds,profile_hash}`、planHash、request_digest 用唯一公式；Arm 按 kind 重算；Install 校验 summaryProfile 字段/plan ids | **关闭** |
| P1-49-2 stateDigest | §7 第 298-317 行：postDigest 明确 SQL ops 后、ledger insert 前按 post-ops 状态计算，含新 M/S/checkpoint/outputs；stateDigest v2 加 threads/payloads/payload_refs/items_meta(meta_hash)/checkpoints 全部审计列/attempts covered/tool_calls result/facts text_sha+refs；排除清单 | **关闭**（残余 P2：threads.closed_at 等） |
| P1-49-3 checkpoint 列/gc_runs | `checkpoints` 加 covered_raw_item_ids/dropped/retained；写入一致；`gc_runs` 表 21 + events('gc_run') | **关闭** |
| P1-49-4 readonly 矩阵 | §8 统一 status 检查、允许/拒绝命令清单、Cleanup/Erase/控制面/行内 RecordToolResult 例外；RefreshStorageStatus；soft AcceptInput ≤64KiB | **关闭核心**；损坏只读被 Refresh 清 active → P1-50-2 |
| P1-49-5 raw_tail pinned | M_new 对 source 在 raw_tail 的 pinned 只渲染指针行；33rd pin 拒绝；assistant_commitment 共用 8/64/memoryBudget；fact_prune tombstone | **关闭核心**；fork M_T2 未应用 → P1-50-1 |
| P1-49-6 AcceptInput 并发 | §3.5 AcceptInput 在 compaction prepared/armed 可接受但保持 accepted/不进入 E/plan；安装 §3.4 step 9 按当前 accepted 重算 projectedTokens，超则 failed_validation error_code='new_input_capacity'，旧 checkpoint/facts/flags 不变，event；用户可 CancelInput/重试 | **关闭** |
| P1-49-7 §11 未关闭项 | 仍列于 §11.1-5/7 | **未关闭** |

---

## 1. 剩余 P0（阻塞）

### P0-50-1 `hasWork` 去掉“尾部 user_message”三处 → ForkThread `after_item user_message`（重生成/继续）在用户消息已 sampled 时永久 NO_WORK

- **前置状态**：T1 正常对话，user message U 已成功发送/已 `item_delivery sampled`，随后 assistant 回答 A；用户选择 `ForkThread({boundary:{kind:'after_item', item_id:U}})` 做重生成/继续（§2.3 第 69 行明确允许“after user_message：前缀含目标 U，随后生成新 assistant”）。T2 的 `item_delivery` 按 §2.4 第 89 行复制 T1 行 → T2 的 U 是 **sampled**；T2 flags 全部清零（§2.3 第 71 行 `force_compact=0, compact_requested=0`），`active_run_id=NULL`。
- **触发**：`BeginRun({runId})`（§3.5 第 225 行）或 `PrepareSampling`（§3.2 第 129-130 行）。
- **问题**：
  1. v6.4 的三处工作判定都改成只认 **pending** 的 user_message：§3.2 第 130 行 `hasWork = pendingAcceptedInputs.length>0 OR E 中存在 item_delivery(T).state='pending' 的 user_message OR unansweredToolCycleExists(E)`；§3.5 第 225 行 `BeginRun` 同式；INV-C2 第 356 行同式。**T2 的 E 尾是 U，但 U 是 `sampled`，不是 pending；无 pendingAccepted、无 unanswered tool cycle、无 flags → hasWork=false**。
  2. `BeginRun` 前置要求 hasWork=true 或 flags=1；T2 都不满足 → **BeginRun 不启动 run**（或返回 NO_WORK）。即使直接调 `PrepareSampling`：`active_run_id==null` 且 `compact_requested==0` → 第 129 行直接 `NO_WORK`；若已有 active_run（例如某些入口允许），第 130 行也 false，仍 NO_WORK。**“after_item user 重生成”这一被 §2.3 明确支持、§2.4 第 88 行还专门声称“hasWork 判定（尾 user_message / unansweredToolCycle）对 regenerate（after user）都成立，不会 NO_WORK”的分支，实际永远不能产生 TURN_PLAN**——`M_T2` 放在最前、尾部保留 U 的设计完全正确，但判定公式不认 sampled 尾 user。
  3. 这不是只在“失败后 pending”的边缘：**正常成功对话里的 U 就是 sampled**，所以重生成（最常见的分支操作）必然命中；而 `after_item user_message` 恰是 §2.3 用来表达重生成的唯一合法边界。**P0 回归**，不是 P2 边界。
- **必须修订**：三处统一为 `hasWork = pendingAcceptedInputs.length>0 OR visibleTailIsUserMessage(E) OR (E 中存在 item_delivery(T).state='pending' 的 user_message) OR unansweredToolCycleExists(E)`，其中 `visibleTailIsUserMessage(E)` = E 最后一项（过滤 excluded 后）是 `kind='user_message'`（**不论 delivery 是 pending 还是 sampled**）；`BeginRun` 第 225 行与 INV-C2/INV-A1 同步。仅当 E 尾是 **assistant final**（已答完）或 T_tail 不存在时才 NO_WORK，不能因“有旧 user_message”放行，也不能因“尾 user 已 sampled”拒绝。
  - 补测试：T1 正常 U sampled→`fork after_item U`→T2 `BeginRun` 必须成功、`Prepare` 返回 `TURN_PLAN`、`covered_visible` 含 U、模型回答后可继续；raw 与继承两条 fork 路径都测；再测 `after_item assistant final` 仍 NO_WORK、`after_item tool output` T_tail 仍 TURN_PLAN、`before_item user`（编辑）仍 NO_WORK 等新用户输入。
  - 注意：§2.4 第 88 行的“注：hasWork 对 regenerate（after user）成立”当前是**假的**；修完后需把该句改成真实条件。

---

## 2. 剩余 P1

### P1-50-1 Fork 的 `M_T2` 没有应用 pinned 指针去重：T2 同时看到 M_T2 全文与 raw 源 item

- **前置状态**：T1 的 active `pinned_constraint` 源 user item U 位于 T2 的保留前缀 items 中——例如 `after_item U`（U 在 raw_suffix_prefix/raw_prefix，向量尾部保留 U）、或 pinned 源是 pending user（在 parent vector 的 P 中）、或 pin 的源 item 在 prefix 内被 parent vector 保留。§3.4 第 179 行只对 **M_new（正常压缩）** 定义了“source 在 raw_tail → 指针行，否则 verbatim”；§2.4 第 80/86 行 `M_T2` 只说“文本=由 T2 过滤后 Memory Facts 渲染（§2.5）”，§2.5 没有 pinned 指针规则、`M_T2` 总是 verbatim。
- **触发**：T2 fork 后首次投影/首次 TURN_PLAN；`M_T2` 与保留的 U（或 P）同时可见。
- **问题**：模型看到 M_T2 中的 pinned 全文 + raw_tail/parent vector 中的原 U 两份；既重复 token，也违背 §4 第 237 行/§3.4 第 179 行“pending/excluded/raw_tail 不产生第二份 pinned 全文”的承诺。`fork after_item U` 是 P0-50-1 修好后最常见的 pinned 场景，必然出现。
- **修订**：`M_T2` 渲染与 M_new 使用同一 pinned 规则：对每条 active pinned_constraint，若其 `source_item_id` 属于 T2 prefix 中**会被向量/raw 原样保留**的 item（`raw_suffix_prefix`/`raw_prefix_items`/parent vector 中非被删的 raw item，排除仅 prefix 被摘要掉的项），则 M_T2 只渲染 `[factId][pinned] see item <source_item_id>`；否则 verbatim。补 pinned 的 `after_item U`、pinned pending、cloud prefix 被摘要三类测试；token 预算按实际渲染。

### P1-50-2 `RefreshStorageStatus` 会把“数据库损坏/错误导致的只读”清回 active

- **前置状态**：`conversation_state.status` 只有 `'active'|'readonly'`，无 `readonly_cause`/`storage_readonly` 字段；`status='readonly'` 有两个来源：§8 hardLimit，或 design/21 R-INV-28 的 14800011/损坏/打开失败/只读错误。§8 第 328 行 `RefreshStorageStatus` 规则只看 usage：`usage<soft → status='active', storage_pressure=0`。
- **触发**：损坏只读后进程重开/Cleanup/Prepare 前调用 RefreshStorageStatus（internal，可在 readonly 运行并写 conversation_state），`usageBytes` 因未增长/清理后 <soft；或只读原因并非预算。
- **问题**：Refresh 会把 `status='readonly'` 改成 `active`，清除“损坏只读、保现场、禁止自动写”的状态；随后 Prepare/AcceptInput 等业务写被放行，可能对损坏库继续写/覆盖恢复现场，违反 §8/R-INV-28 的“损坏只读保留现场，仅用户显式重置/备份恢复”。`CleanupOldCheckpoints` 在损坏只读下也可能被允许（§8 允许维护写），Refresh 后更可能误恢复。`status readonly` 与 `storage_pressure` 无原因区分，无法判断能否自动恢复。
- **修订**：`conversation_state` 增 `readonly_cause TEXT('storage'|'corruption'|'other')` 或 `storage_readonly INTEGER`；`RefreshStorageStatus` 只在 `readonly_cause='storage'` 时按 usage 切换 active/readonly；`corruption` 只读只能由显式 Reset/Restore 清除；`CleanupOldCheckpoints` 是否允许在 corruption readonly 下执行要明确（建议只允许 Export/Erase/显式 Reset，不允许自动清理）；补“损坏只读→Refresh→仍 readonly”测试。

### P1-50-3 §11 仍未关闭的产品/证据门禁（与 48/49 相同）

- §11.1 硬约束产品策略（pin vs 自动识别）；§11.2 240+ 步不写 note 的 oracle；§11.3 verified_fact/artifact_hint 的 Guncat 工具回执实查；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围。
- 这些仍未关闭（design 自己也列阻塞）；**即使 P0-50-1 与上述 P1 全修完，仍需用户裁决 + 真机/真实数据证据才可谈开工。**

---

## 3. 残余 P2（记录）

- **标题/状态未改 v6.4**：正文第 1 行仍“Lean v6.3 精确架构”、第 4 行仍“状态（v6.3）”，与提交 `32fae2f` 的 v6.4 声明不一致；仅元数据，但会让后续引用/归档混乱。
- **`stateDigest` 包含 `threads.closed_at`（第 303 行）与排除清单“所有 created_at/…时间戳排除”（第 316 行）不一致**：`closed_at` 是时间戳、ForkThread 写 `now`；它不在排除列表，却被纳入 digest。等价状态在不同时间 fork 会得到不同 digest（对同一事务 CommitUnknown 比较无害，但“canonical state”不纯）。要么排除 closed_at（closed 由 thread_state.status 表达），要么明确纳入理由。
- **`fact_pruned` 不在 `fact_events.event_type` 枚举**（§1.9 只有 superseded/retired/excluded/copied）；§8 第 330 行“写 tombstone 事件 `fact_pruned` + gc_runs”未说写 `events` 还是 `fact_events`。若写 fact_events 会 CHECK 失败；若写 events 需给 `events.type='fact_pruned'` payload 字段与审计查询。补枚举或明确落 events。
- **`ClearCompactionRequest` 第 206 行仍有未决问号**：“任意状态（含 idle/readonly 的只读？允许控制面）”——§8 已允许 readonly 控制面，应删“只读？”改成“含 idle/readonly，允许控制面且仅写 flags/state_version”；现文本自问自答。
- **`compactions_in_run>=2` 的 no-prefix 交叉**：§3.2 第 120 行 step 2 在 no-prefix 真值表之前；若 active_run 存在、`compactions_in_run=2`、E 无前缀但 `windowEstimate≤hard`，返回 `BLOCKED_CONTEXT_CAPACITY`（不创建 attempt），即使本可安全 TURN_PLAN；flags 保留，`CancelRun`/`EndRun` 后 `BeginRun` 重置计数才恢复。不是永久卡死，但状态机应为“无前缀 ≤hard 的安全发送”优先于 compactions 计数，或至少写清该优先序/理由。
- **Cleanup/GC 的 external unlink 与 `file_state`/effects**：§8 第 330 行删除旧 payload 行/引用，§6 第 271 行 `referenced→pending_delete（提交后 unlink）→deleted`；`CleanupOldCheckpoints`/GC 未列 effects，`deriveSafeEffects` 无 GC/unlink；`CommitUnknown` 已提交后外部 unlink 未确认时仅靠启动/GC 孤儿扫描（只清无 payload 行引用的文件；pending_delete 行若未删则不算孤儿）。`stateDigest` 含 `payloads.file_state`，若 unlink 后 `deleted` 是在另一事务更新，Digest 会变；若不同步更新则残留 pending_delete。补“Cleanup CommitUnknown + 外部 unlink 失败/重试 + 重启孤儿扫描 + file_state/digest”的明确状态机。
- **`stateDigest` 中 `threads.closed_at`**（上）与 `items_meta` 的 `meta_hash`/`payload_ref` 已补；`payloads.external_path` 纳入 digest 是路径字符串；跨设备/重开路径不变才一致，需固定。
- **`M_T2` 未应用 pinned 指针**（P1-50-1）；`M_T2` 的 `pinnedTokens` 预算/`raw_tail` 关系未说明。
- **`T2` `threads`/`thread_state` 的 `created_txn`/`created_at`** 与 `closed_at`；`T2` `grace_remaining=0` 已写；`T2` raw `parent` 等已写。
- **`P0-49-2` 残余**：§3.2 第 125 行“若 active_run 存在但后续 hasWork=false，清 flag 并 NO_WORK{compaction_unavailable}”与 `TURN_PLAN` 同分支下；`EndRun` 是否要调；`ClearCompactionRequest` 在 `compactions_in_run` 计数前不重置；`ClearCompactionRequest` 的 readonly 控制面。
- **`hasWork` 的 `visibleTailIsUserMessage` 已删除**（P0-50-1）；`INV-C2` 也被改成 pending-only；`BeginRun` 第 225 行；三者需同步修。
- **`BeginRun` line 225 “hasWork=true”** 与 §3.2 第 130 行目前同式（pending-only）；修 P0-50-1 时三处一起。
- **`P1-49-4` 残余**：`RefreshStorageStatus` 只按 usage（P1-50-2）；`storage_pressure` 从 1 清 0 的时机已写；`RecordToolResult` 在 readonly 可以写行内结果/items，可能增加字节，Refresh 仍 readonly；`BeginToolExecution` 在 readonly 拒绝，但已有的 executing 可 Record；pending 工具可 CancelRun 清；需写“过期/未 Begin 的 pending 工具在 readonly 只能 CancelRun 封口”。
- **`P1-49-1` 残余**：`RecordCompactionResult` 只校验 plan ids 与 summaryProfile 摘要字段，不重新校验 `profile_hash/projection_fingerprint/request_digest`（Arm 已校验；install 的 CAS 用 base_generation/checkpoint/head）；`AcceptInput` 新 accepted 可能影响 `projectedTokens` 但不在 plan；`plan` 的 `summaryWindow` 与 profile；补最终校验或理由。
- **`P1-49-5` 残余**：M_new 指针行 `[factId][pinned] see item <source_item_id>` 的“可读”假设模型能按 item id 取原文——转录 items 在 prompt 中并无 item id 索引给模型（meta 不可见）；模型看到 `see item <id>` 但不知道哪条对应。若只写指针，模型可能无法定位原文；应写“原文在上下文第 N 条/以引用标记”或直接保留 pinned 原文并在 raw_tail 去重（但 raw_tail 原序）。**P2/P1**：指针的可读性/引用格式未验证；`M_new` 指针行可能变成不可用信息。
- **`P1-49-5` `fact_prune`/`fact_events`**：active facts 永不删；non-active + 不被任何保留 checkpoint memory_snapshot 引用；`fact_events` 保留 superseded/retired；删除 fact 行后 `fact_events` 仍引用；`stateDigest` includes; `gc_runs`; okay.
- **`stateDigest` `items_meta` `meta_hash`** 与 `items.meta_json` 的 canonical 化：`meta_hash=sha256(canonicalJson(meta_json解析后对象))` 需与 items 写入的 canonical key order 稳定；`refs_json` 顺序；测试。
- **`stateDigest` O(N) 每 commit**；240+ 步性能；已说要测。
- **`stateDigest` `payloads` 只含 content_hash/size/external_path/file_state，不含 `preview`/`kind` 等；`kind` 含；`preview` 审计；no view? preview may be in UI; P2.
- **`T_tail`/`hasWork` 的 `unansweredToolCycleExists` 与 `E 中 pending user`**：`unansweredToolCycleExists` 只看最后一个 calls 块后无 assistant_message；若 T_tail 后有 pending user（P0-32-2 反例）现在 T_tail 仍存在；hasWork pending user 也 true；P0-50-1 修 tail 后 no conflict.
- **`BeginRun` hasWork pending-only**; P0-50-1.
- **`ForkThread` `after_item user` U **sampled**; item_delivery copy sampled; need hasWork tail fix; P0-50-1.
- **`stateDigest` `threads.closed_at`**.
- **`M_T2` pointer** P1-50-1.
- **`Refresh`** P1-50-2.
- **`title`**.

---

## 4. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** 49 的 P0-49-1/2、P1-49-1..6 基本关闭，这是实质进步；但 **P0-50-1（hasWork 去掉尾 user，导致 fork after_item user 的 regenerate 在 sampled 用户上永久 NO_WORK）** 是 v6.4 新引入的常见路径回归，必须先修。**P1-50-1（M_T2 pinned 重复）与 P1-50-2（损坏只读被 Refresh 清掉）** 应在规格冻结前关闭；P1-50-3（§11）仍未关闭。**不能把“49 P0 已关闭”当成开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P0-50-1** 三处 hasWork 加回 `visibleTailIsUserMessage(E)`（尾 user 不论 pending/sampled）+ 保留 pending-anywhere + unansweredToolCycle；同步 §3.2/§3.5/INV-C2/INV-A1；补 T1 正常 U sampled→after_item U→T2 BeginRun/Prepare 测试；修正 §2.4 第 88 行“hasWork 对 regenerate 成立”的假陈述。
2. **P1-50-1** fork `M_T2` 应用 pinned 指针规则（或等价的去重），补 pinned after_item U/pending/prefix 三例。
3. **P1-50-2** 增 `readonly_cause`/`storage_readonly`；RefreshStorageStatus 只对 storage 只读自动恢复；corruption 只读仅显式 Reset/Restore；测试。
4. **P1-50-3 §11** 未关闭门禁（见下）。
5. **P2 但建议随规格修**：`fact_pruned` 事件落点/枚举、`stateDigest` closed_at 一致性、`ClearCompactionRequest` 问号、`compactions_in_run` 与 no-prefix 优先序、Cleanup external unlink/file_state 效果链、`M_T2` 指针可读性、标题 v6.4。

### 必须用户裁决/真实证据项

- **硬约束产品策略**：只保护显式 pin，还是自动抽取所有用户消息中的硬约束？前者用户可能仍认为“硬约束丢了”；后者需要规则/UI/提取器+预算。需用户裁决。
- **存储策略**：默认 256MiB、soft/hard、旧 checkpoint 保留 8、hardLimit 只读/清理例外、损坏只读策略需用户/产品确认；用户是否接受硬上限后只读/任务终止。
- **working_notes**：模型不写 note 的 240+ 步 oracle 未跑；失败需 host 自动抽取/plan 机制；不能宣称决策/失败/下一步不丢。
- **verified_fact/artifact_hint**：Guncat 工具结构化回执/宿主 hook 未实查；无则 family 为空。
- **token/成本**：provider usage 样本、0.80/5%、recent 20k、memory 预算、summaryWindow 默认均无真实数据；不能宣称成本已控。
- **RDB 真机探针**：WAL-reset/强杀掉电/2MB/512MB/2s/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability 未通过前不得开工。
- **范围**：WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 未纳入 v1；需用户接受。

### 可延后/验证阶段

- 残余 P2（title、closed_at、fact_pruned、ClearCompactionRequest 问号、compactions 优先序、Cleanup unlink/file_state、M_T2 指针可读性、stateDigest 性能/元数据细节）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针仍应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 5. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.4 377 行并对照 49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.4 的公正判断：49 的 P0/P1 多数确实已修（fork 完整 INSERT、无前缀真值表、compaction digest、postDigest 时点、stateDigest 字段、checkpoint 列/gc_runs、readonly 矩阵、raw_tail 指针、AcceptInput 并发、旧 facts prune），方向更接近可冻结；剩余 P0-50-1 是 v6.4 自己引入的 hasWork 回归，P1-50-1/2 是补丁边界。**先修 P0-50-1 与 P1-50-1/2，再谈独立验证/开工。**

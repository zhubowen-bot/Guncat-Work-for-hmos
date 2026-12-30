# 47 — Lean v6.1（design/31）独立红队复审：P0/P1 是否真正关闭与新增反例

时间：2026-12-31 UTC（Round 13）
审查对象：`design/31-lean-v6-precise-architecture.md`（revision `a9cefe7d...`，290 行）
依据：`research/43-v6-adversarial-review.md`（本人上一轮）、`research/44-codex-turn-tools-revert-evidence.md`、`research/45`、`research/46`、`design/21`、`research/29`、`research/31`；Codex 源码 HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。本文件只新建此一个文件，不改其他文件、不构建、不提交。

**结论先行**：design/31 是实质性修订——43 的 P0-1、P0-2、P0-4 核心已按反例改写，Codex 对照错误（RetainedContext、pending、summary 位置、20k 最近用户消息）基本纠正，P0-6 的 max 规则也写对了。但**仍有 5 条 P0 与 12 条 P1**，其中几条是 design/31 新引入、比 43 更接近“必然错误”的反例：**工具输出封口后压缩会让 run 进入 NO_WORK 并丢掉精确 tool 结果；压缩两阶段流程无法按 §4.2 同步实现；安装事务 generation 被设计成加两次；`items` 宣称不可变却原地改 `delivery_state`，且输入/投递状态跨 fork 共享；fork 的 lineage 路径与记忆继承仍未闭合**。因此**仍阻塞开工**，建议出 design/32 修订后再做独立验证，不要现在写代码。

---

## 0. 与 43 号 P0/P1 的总对照

| 43 号项 | design/31 处理 | 判定 |
|---|---|---|
| P0-1 顺序二律背反 | §2/§3.1：vector 数组顺序 + suffix；history_sequence 不再整体排序；INV-P1 | **关闭（语义）** |
| P0-2 suffix 边界/重复 | `installed_through_sequence`、`base_head_sequence`；suffix = seq > installed_through 且不在 vector；INV-P3 | **关闭（语义）** |
| P0-3 压缩后 fork 污染 | §2：fork_cut ≥ installed_through 继承向量；否则 raw 展开排除 install_artifact | **部分关闭**：路径/seq 命名空间、cut 半开半闭、记忆继承、在飞 fork 仍有 P0-31-5 |
| P0-4 向量无唯一算法 | §3.2 `buildReplacement`：M_new + R_user + S_new + P；旧 S/M 排除；摘要顺序改为末尾/ pending 前；连续压缩去重 | **核心关闭**；残留 pinned/recent 重复、旧 M、summary 分段（P1） |
| P0-5 表/CAS 缺失 | `thread_state`、`conversation_state`、`checkpoints` 字段、安装 CAS | **部分关闭**：见 P0-31-3（generation 双增、base_checkpoint_id/carried 缺失等） |
| P0-6 sampled 回退 | max(thread, checkpoint.carried, items) + per-item delivery_state | **语义关闭**；`checkpoint.carried` 无列、items 不可变矛盾见 P0-31-3/4 |
| P1-1 Codex 对照失实 | §0 明示 RetainedContext model-invisible、改名 Guncat Memory Facts、纠正 pending/summary/20k | **关闭** |
| P1-2 硬约束可丢 | `pinned_constraint` 永不驱逐 + `BLOCKED_MEMORY_CAPACITY`；§12.1 产品裁决未决 | **部分关闭**（仍然阻塞，见 P1-31-8） |
| P1-3 working_notes 不可靠 | §6 末尾、§12.2 明示未关闭、需要 240+ 步 oracle | **未关闭**（诚实列为阻塞） |
| P1-4 retained 聚合超窗 | memoryBudget 12k、pinned hard 32k、install 前 projectedTokens 检查 | **设计层基本关闭**；残留记录数无上限/16KiB snapshot，见 P1-31-7 |
| P1-5 最近用户消息/pins | recentUserBudget 20k/15%、pinned 经 M_new 渲染 | **关闭**（重复问题见 P1-31-7） |
| P1-6 token 真实值/工具 schema | 三层分离、est_v1、calibration；§12.4 无实测 | **设计层改善，证据未关闭** |
| P1-7 auto-compact 收敛 | threshold/hard/grace/maxCompactionsPerTurn/BLOCKED | **部分关闭**：threshold 恒等于 hardWindow、grace 默认不可达、计数器无字段（P1-31-5） |
| P1-8 工具状态机 | batches/calls、Resolve、稳定 aborted ID、CanSample、payload | **大部分关闭**；abort reason 不持久、call_id 全局唯一冲突（P1-31-3） |
| P1-9 排除/不再重发 | delivery_state excluded、input excluded、abandon 排除 | **部分关闭**：abandon 只排除“该 attempt 首次物化”的 pending，旧 pending 仍会重发（P1-31-2） |
| P1-10 跨模型/协议 | §7 动态配置不入历史、协议绑定丢弃/unbound、checkpoint 复用、缓存 | **设计层大部分关闭**；prepared 切换/Arm 校验/协议投影与 visibleHistory 边界残留（P1-31-6） |
| P1-11 CommitUnknown | 先查 ledger 再 RecoverStore；postDigest；ledger≤4KiB；重建契约；epoch | **大部分关闭**；已提交但未派发 effects 的恢复/重驱动未定义（P1-31-4） |
| P1-12 存储/平台 | §10 预算、WAL 纪律、GC、擦除、真机清单 | **部分关闭**：含未决问号句、默认预算未定、硬上限即只读、旧 checkpoint 默认保留、真机未测（P1-31-10） |
| P1-13 审计可回答 | usage_records、price_book、compression_installed、recovery 定义 | **大部分关闭**；price_book 不在表集、events 引用、save_note family CHECK 等（P1-31-11） |

---

## 1. 剩余 P0 反例（阻塞；必须先修订）

### P0-31-1 工具输出封口之后压缩：精确 tool 输出被压掉，run 在安装后变成 NO_WORK

- **前置状态**：T1 正常工具回合；assistant 响应含 tool calls（assistant 项 seq=k），工具全部完成/取消，封口事务按 ordinal 追加 `function_call_output`（seq=k+1..k+m）；`active_run_id` 仍为 R；`E=visibleHistory` 尾项是 `function_call_output`，`windowEstimate > threshold`（或用户运行中触发 `/compact`）。
- **触发**：`PrepareSampling` 进入 §4.2 第 2 步压缩；安装 C1（`replacement = [M_new] + R_user + [S_new] + P`）。
- **问题**：
  1. §3.2 的保留集合 R **只包含** pinned/client、最近 user 消息、Memory Facts；P 只取 `kind='user_message'` 的 pending。**`function_call_output` 既不在 R 也不在 P**，其 seq ≤ base_head ≤ installed_through，不在 suffix；因此安装后它**完全不在模型可见历史**（只进入摘要模型的输入，成为自由文本摘要的一部分）。
  2. 安装后 `E` 尾项是 `S_new`（无 pending 时；有 pending 时尾项是 user message），不是 `user_message`/`function_call_output`；如无 pending accepted 输入，§4.2 第 3 步的条件为假 → 返回 `NO_WORK`，“orchestrator 结束 run”。**模型从未被请求对工具结果作答，run 直接结束**；若 orchestrator 强行继续，模型也只看到摘要而非原始工具结果（文件内容、测试报错、精确行号可能丢失）。
  3. 这与用户“精确引用/产物/证据跨压缩不丢”的要求冲突；Codex 在 compaction 中用 `ActiveInputContext`/`retained_client_items` 保留 active tool outputs（见 research/44 §0 第 6 条、§6.2 第 2 条及 `is_retained_tool_output` 事实；design/31 §12.6 也承认 pinned client items/ActiveInputContext 尚未映射）。
- **必须修订**：二选一并写死：
  - (a) 禁止在“工具批已封口但 active_run 尚未对 outputs 发起下一请求”时压缩：`PrepareSampling` 必须先完成该次工具结果后的模型请求，下一次 Prepare 才允许压缩；或
  - (b) 保留未回答工具批的 `function_call_output` 原文（按 ordinal 进入向量/pending 语义的专用集合，位置在 assistant calls 之后；并定义其与 S_new 的位置关系），且 work 判定改为 `active_run` 的“未回答工具批/待模型响应”标志，不能仅靠 E 的尾项类型。
  - 另加测试：工具封口后窗口超阈值→Prepare→安装→下一次 Prepare 必须仍产生 TurnPlan（不是 NO_WORK），且模型可见 `function_call_output` 与原始 payload 一致。

### P0-31-2 压缩是异步的，但 §4.2 把“压缩 + 安装”写成 Prepare 同步完成；CanSample 引用不存在的 `running` 状态

- **前置状态**：窗口超阈值；`PrepareSampling` 是 actor 内命令；摘要是外部模型调用（`outbound_attempts kind='compaction'`），需要网络往返；`outbound_attempts.state` 仅有 prepared/armed/finished/failed_pre_send/failed_response/unknown/abandoned/cancelled_pre_send/cancelled_unknown。
- **触发**：自动阈值/manual `/compact` 进入 §4.2 第 2 步。
- **问题**：
  1. §4.2 第 2 步写“否则**执行一次压缩**……安装见 §3.2”“每次 Prepare 最多触发一次压缩安装”；摘要文本在 Prepare 时还不存在，actor/事务内不能 await 网络或模型（design/21 R-03/R-05 与 research/29 §3.2）。Prepare 最多能**创建并返回一个压缩请求**，安装只能由另一个命令（`RecordCompactionResult`）在模型响应后完成；`RequestCompaction`/`RecordCompactionResult` 虽在 §9 命令清单，但 §4.2 没有两阶段接口、返回值（SummaryRequest/TurnPlan/NO_WORK/BLOCKED）和再入流程。
  2. `CanSample`（§5 第 178 行）、`BeginRun`（148）、`PrepareSampling`（149）、`CancelRun`（161）都检查/转换“state='running' 的 compaction attempt”。**schema 无 running 状态**；若按字面实现，armed/prepared 压缩不会被任何谓词阻塞，可能同时出现压缩请求与常规 turn（甚至两个压缩）；若本意是“非终态压缩”，必须写 `state IN ('prepared','armed')`（unknown 按 §4.2 不阻塞普通采样、但同刻至多一个压缩 attempt 仍要定义）。
  3. `post-install grace`、`maxCompactionsPerTurn`、`compaction_fail_count` 均无持久字段/表（`thread_state`/`conversation_state`/checkpoint/attempt 均无）；“记录 grace attempt id”记在哪里未写；“每次 run 最多 2 次压缩”如何跨重启/跨 Prepare 计算未写；§4.2 第 153 行还保留 `compaction_fail_count`? 问号。
  4. `RecordCompactionResult` 与 `CompleteAttempt` 对 kind='compaction' 谁负责写 finished/usage/安装未区分；§3.2 安装前提写 `attempt.state='armed'`，但括号又写“或 compaction attempt 已 finished? 成功安装前提 Request response 已 armed”，仍是未决句。
- **必须修订**：写出 Prepare 的两阶段状态机：`PrepareSampling` 返回 `SummaryRequestPlan`（含新 compaction attempt id、request_digest、promptVersion）→ orchestrator `ArmAttempt` → 发送 → `RecordCompactionResult` 在**单一事务**内完成摘要落库 + 安装 + attempt→finished + usage/cost + 审计；压缩失败走 FailAttempt；Prepare 不“安装”。`CanSample` 改为 `无 kind='compaction' 且 state IN ('prepared','armed') 的 outbound_attempt`；明确 compaction unknown 不阻塞；给 `post_install_grace`/`max_compactions_per_run` 定义存储位置或从 attempts/events 可推导的规则；删掉问号句。

### P0-31-3 安装 CAS 与核心 schema 仍不自洽：generation 被加两次、`base_checkpoint_id`/`carried` 无列

- **前置状态**：§3.2 第 6 步安装事务；`thread_state.generation` 语义（§1 第 4 条）是“每次 checkpoint 安装/重写/破坏性投影变更 +1”；§3.2 第 1 步与第 6 步分别写 `generation=generation+1` 与 `thread_state.generation++`；§3.2 第 5 步 `UPDATE thread_state SET current_checkpoint_id=? WHERE thread_id=? AND generation=?` 没有说明用的是哪个 generation。
- **触发**：任何一次压缩安装；下一次 `ArmAttempt`/压缩；恢复。
- **问题**：
  1. **generation 加两次**：第 1 步 CAS `generation=generation+1`（匹配旧 generation、changes==1），第 5 步还要按 generation 更新指针，第 6 步又 `generation++`。按字面，安装后 generation 至少 +2，违反“每次安装 +1”；第 5 步 WHERE 的 generation 值不确定（旧值会失败，新值则要指定 +1 后值），第 6 步再 +1 后 `attempt.base_generation`/下一 attempt 对不上。CAS 只能有一个明确的 generation 转移。
  2. **缺失字段**：§3.2 第 118 行要求 `thread_state.current_checkpoint_id IS attempt.base_checkpoint_id`，但 `outbound_attempts` 表（§1 第 9 条）**没有 `base_checkpoint_id`**；只有 base_generation/base_head_sequence。`base_generation` 在单写者 actor 内也无法替代 base checkpoint（旧 checkpoint 审计仍在，需要知道 prepared 针对哪一个）。
  3. **`checkpoint.carried` 不存在**：§2 第 76 行、§4.1 第 145 行、INV-P4 都写恢复取 `max(thread_state.sampled, checkpoint.carried, items)`，但 `checkpoints` 表（§1 第 6 条）**没有 carried/sampled_through_sequence 列**（design/30 有，31 删了字段却保留公式）。要么加列，要么删掉该项并声明只从 thread_state + items 取。
  4. **`meta.active_thread_id` 与 `conversation_state.active_thread_id` 漂移**：§1 第 1 条明确 `meta` 不得放 thread 级状态；§3.2 第 118 行却写 `meta.active_thread_id = T`，实际字段在 `conversation_state`（§1 第 2 条）。安装/恢复代码不知道查哪张表。
  5. **覆盖集合字段缺失**：§4.2 第 155 行要求 prepared 记录“覆盖的 visibleHistory item ids/pending input ids、materialized_input_ids、request_digest”，`outbound_attempts` 只有 `materialized_input_ids_json`，没有 covered visible ids / covered input ids / request_digest（`arm_meta_json` 是 Arm 之后才写）。`CompleteAttempt`（§4.1 第 140 行）又要把“该 attempt 覆盖到的所有 pending user items”置 sampled，仅靠 materialized_input_ids 无法覆盖“上一次失败已物化、本次重发未新物化”的 pending items（见 P1-31-2）。
- **必须修订**：定义一次事务内的唯一 CAS 顺序（例如先 `UPDATE thread_state SET generation=generation+1, current_checkpoint_id=?, ... WHERE generation=base_generation AND current_checkpoint_id IS base_checkpoint_id AND status='active' AND head_sequence=base_head`，changes==1；或先锁后写再统一 +1），不再分别 +1/+1；在 `outbound_attempts` 增 `base_checkpoint_id`、`covered_visible_item_ids_json`/`covered_input_ids_json`、`request_digest`（或明确都进 arm_meta 且在 Arm 写入）；`checkpoints` 增 `carried_sampled_through_sequence` 或删引用；统一 active_thread_id 的位置；删掉 `attempt state='armed'（或 ... finished?）` 的歧义。

### P0-31-4 `items` 宣称不可变却被原地改 `delivery_state`；`inputs`/交付状态跨 fork 共享，父分支继续即互相污染

- **前置状态**：`items` 第 33 行“不可变”，但 `meta_json` 第 34 行含 `delivery_state (pending|sampled|excluded|legacy)`；§4.1 第 138-140 行在 Prepare/CompleteAttempt 中把 pending → sampled，第 143 行 abandon/ExcludeInput 把 pending → excluded；`inputs` 表（§1 第 7 条）无 `thread_id`/`owner_thread_id`，有 `state` 和 `delivery_excluded`，`materialized_item_id` 指向共享 item；§2 第 71 行明确 T1 在 fork 后“可继续在自己 namespace 分配序号”。
- **触发**：T1 fork T2 时切点前缀中包含一个已物化未采样 user item P；T2 首个请求成功/或 T2 排除 P；同时 T1 继续写入；或仅 T1 恢复。
- **问题**：
  1. **不可变性与更新矛盾**：`items.meta_json` 是 items 表列；要置 `delivery_state='sampled'/'excluded'` 只能 UPDATE 它，违反“items 不可变”和证据根；或者只改 `inputs.state`，但 `visibleHistory`（第 74/100/139 行）按 item 的 delivery 状态过滤，两处会不一致。必须选：把 delivery/exclusion 做成独立 per-thread 表（引用 item id，item 本体不动），或明确 item 的 meta 可变并改掉不可变承诺（但会破坏审计/stateDigest 语义）。
  2. **跨 fork 共享**：T2 的 inherited checkpoint 向量与 raw 前缀包含 T1 的 item P（共享行）。T2 的 `CompleteAttempt` 把 P 置 sampled，T1 的同一 item 也变 sampled；T2 的 `ResolveDeliveryUnknown abandon`/`ExcludeInput` 把 P 置 excluded，T1 的投影同样不再包含 P。`inputs` 行是全局的（无 thread 归属），T2 的 input state/sampled 也改写 T1。`thread_state.sampled_through` 是 per-thread，但 pending/excluded 判定是 per-item 共享，二者不一致。
  3. 若产品意图是“fork 后父 thread 永远只读/归档”，必须写明 `ForkThread` 把父 `thread_state.status` 置 archived/closed、禁止其再写，并删掉第 71 行“T1 可继续分配序号”；否则就必须 per-thread delivery/input 状态（或 fork 时复制 delivery 元数据，item 仍不可变）。
  4. `items` 的 `delivery_state='legacy'` 与 inputs 的 state 无对应；`ExcludeInput` 只改 item 还是同时改 input 未写；`delivery_excluded` 字段在 inputs 与 item meta 两处重复。
- **必须修订**：定义唯一权威的交付状态模型（建议 `delivery(thread_id, item_id, state, excluded, ...)` 或 `thread_item_state`；inputs 增 `owner_thread_id`；items 保持不可变），`visibleHistory`/sampled/abandon/Exclude 都按 `(thread, item)` 读写；fork 明确父 thread 只读（并加 status 转换）或 per-thread delivery 复制；补“T2 采样 P 后 T1 再读 / T2 排除 P 后 T1 再读 / 父分支继续写”三组测试。

### P0-31-5 fork 仍未闭合：lineage seq 重叠路径、cut 边界、记忆继承/泄漏、在飞 fork

- **前置状态**：T0 根 thread items seq 1..10（含 user/assistant/tool）；在 seq=5 fork T1（T1 base=5, next=6；T1 自有 items t1_6..t1_8）；T0 的旧 items 6..10 仍存在；T2 再从 T1 的 cut=7 fork；或 T1 有 checkpoint C installed_through=8，fork_cut=9；或用户在 T1 仍在执行工具/armed turn 时 ForkThread。
- **触发**：`ForkThread`（edit/regenerate/branch/rollback）；之后 `resolveVisibleHistory`、raw 展开、继承 checkpoint 向量、Memory Facts 过滤、恢复。
- **问题**：
  1. **lineage 路径公式未定义，且 §2 第 41 行陈述错误**：第 41 行说“祖先 items 不会出现在后缀（其 seq ≤ fork_cut_sequence ≤ installed_through_sequence）”。但 T0 在 T1 fork 前已有 seq 6..10，它们属于 T2 的祖先、seq > T1.fork_cut=5；T1 继续写后 T1 的 seq>5 items 也是 T2 的祖先。若 suffix/raw 展开只按“owner_thread_id 在 lineage 上且 seq 范围”，会取到 T0 的 6..7 或 T0 的 9..10（与 T1 的同 seq item 混淆）。正确路径必须是逐 edge 的段：T0 对 T1 只贡献 seq≤5，T1 对 T2 贡献 (5,7]，T2 自身贡献 >7。当前 §2 第 74 行“owner_thread_id 在其 lineage 上且 seq 在该段范围”、第 79 行“ancestor raw items 属于各祖先 thread，按其 seq 范围”没有给出这个逐 edge 范围；`threads` 只存 parent/fork_cut，无 `thread_segments`（§12.6 承认未映射）。
  2. **cut 半开/半闭未定义**：第 78/79 行前缀为 `(installed_through, fork_cut]` / `seq ≤ fork_cut`（inclusive），`T2` 自己从 `fork_cut+1` 开始。若 UI 对“编辑/重新生成 user message U（seq=C）”传入 `fork_cut=U.seq`，T2 前缀仍包含旧 U，新 U' 追加为 C+1 → 模型同时看到旧 U 与新 U，编辑没有替换；若 UI 传入前一项 seq 才能排除 U。命令签名/边界语义未写（"user message item / 完整工具批次末尾 / assistant final boundary" 到底指最后包含项还是切点前项）。
  3. **fork 记忆继承不一致**：继承路径按 §2 第 78 行只从 C 的旧 snapshot 过滤；C 之后、fork_cut 之前 T1 新增的 facts/notes，其 source items 虽在 T2 前缀 raw 内，但不在 C 的旧 `M_C` 渲染里。若 T2 用 C snapshot，这些工作记忆丢失；若改用 T1 当前 facts，T2 snapshot 有它们而继承向量仍只含旧 `M_C`（模型看不到）→ snapshot 与投影不一致。旧 `M_C` 也不能反映 post-C facts（T2 新增 note 直到下次压缩才进入模型）。
  4. **raw 展开路径没有记忆来源**：`fork_cut < installed_through` 时 T2 无 checkpoint；§2 第 82 行只说“fork 后 Memory Facts 过滤”，未说 raw 展开的 T2 从哪个 snapshot 重建（T1 当前 facts？C snapshot？）以及是否渲染 M；结果可能是 pinned/working_notes 全部丢失，或把切点后 future 的 facts 带进来。
  5. **越界 pinned/verified 泄漏**：第 82 行写 `pinned_constraint` 若 source 不在 T2 前缀内“保留为事实但标注 incomplete:source_out_of_prefix”；这会把用户在 **被丢弃的未来分支**（例如编辑点之后第 18 条消息）才提出的硬约束注入 T2（尤其 raw 展开路径若从 T1 当前 facts 重建）。`verified_facts/answers` 又写“source item 在前缀内**或 source_event 仍有效**”——events 是 append-only、不会失效，因此只要 fork 的候选集合来自 T1 当前 facts（继承路径若按此实现、raw 展开必然如此），future 分支的验证事实也会保留。这直接违反“回滚/编辑后不应看到未来分支的约束/事实”。
  6. **facts 行共享**：`retained_facts` 以 `thread_id` 归属 T1；T2 的 snapshot 若引用 T1 fact ids，T1 继续写入/supersede 会改变 T2 看到的事实状态，反之亦然；T2 新增 note 又是 T2 行；没有“fork 时版本化/复制”的规则。
  7. **在飞 fork**：`ForkThread` 只列命令，没有前置条件（是否存在 armed/prepared turn、open tool batch、running compaction、active_run）、也没有把旧 thread 的 attempt→cancelled_unknown、工具按 §5 映射、`active_run` 清空/新 run 的处理。若允许在 armed/tool executing 时 fork，旧 attempt 仍是全局 `CanSample` 的 blocker，新 thread 无法采样；旧工具完成还会封口写旧 thread；若不允许，必须明确阻塞。旧 design/30 §10 有“run/attempt 全部作废”，31 丢了。
- **必须修订**：写 `effectivePathItems(T, fork_cut)` 的逐 edge 公式并加测试向量（T0 6..10 vs T1 6..8、T2 cut 7）；定义 fork_cut 半开/半闭及 edit/regenerate 的调用映射；定义 fork 时的记忆重建（从 T1 当前 facts 还是 C snapshot；是否重渲染 M；源码前缀过滤；future 事实/事件按 cut 过滤；事实版本化/复制）；越界 pinned/verified 必须排除（或只有 `pin` 事件本身在 cut 前才保留）；`ForkThread` 写完整前置/状态转移（阻塞或取消旧 run/attempt/tools + active_run 清理 + 父 thread status）。否则 P0-3 只是“看起来修了”。

---

## 2. 剩余 P1 反例（开工前必须处理或明确接受）

### P1-31-1 Run 生命周期没有结束路径：`active_run_id` 只有 CancelRun/RecoverStore 清空

- **前置状态**：一轮正常对话，`CompleteAttempt` 成功且无 tool calls（或最后一个 tool batch 封口后下一轮 assistant final），`active_run_id` 仍为 R；`BeginRun`（第 148 行）要求 `active_run_id IS NULL`；`CancelRun`（第 161 行）清 active_run；`RecoverStore`（第 244 行）清；`CompleteAttempt`（第 140/160 行）和 §4.2 第 156 行“NO_WORK（orchestrator 结束 run）”没有清 active_run 的 SQL/命令。
- **触发**：用户发下一条消息 → `BeginRun` 返回 active_run 非空；或 orchestrator 调 Prepare 得到某个状态。
- **问题**：没有 `EndRun`/`RunCompleted` 命令，events 清单（第 224 行）也只有 `run_started/cancelled`；`active_run_id` 永久占用直到 Cancel/Recover。若 orchestrator 不调用 BeginRun 而直接 Prepare（active_run 存在且 pending accepted 输入 → 会继续建 attempt），则 `BeginRun` 的“新 run”语义、`maxCompactionsPerTurn 每次 run`、`run_generation` 全部失真，且 CancelRun 的 cancelled 语义混乱。两种实现都会与规格冲突，需明确“CompleteAttempt 无 calls 时自动清 active_run + 发 RunCompleted”或提供 `EndRun` 命令/字段。
- **必须修订**：在 `CompleteAttempt` 最后一个 assistant final（无 pending tool batch）同事务清 `active_run_id`/写 run_completed；或新增 `EndRun`；定义 `NO_WORK` 后 orchestrator 的调用；补“普通两轮对话/工具后 final/取消”测试。

### P1-31-2 Abandon 排除范围过窄：只排除“该 attempt 首次物化”的 pending，旧 pending 仍会重发

- **前置状态**：U1（seq11）在 A1 中物化，A1 armed 后服务端 5xx → `failed_response`（无输出，U1 仍 pending）；A2 复用 U1（未新物化，或还物化 U2）；A2 armed 后响应丢失 → unknown；用户对 A2 选择 `abandon`。
- **触发**：§4.1 第 143 行“该 attempt 中**首次物化**且仍 pending 的 inputs/items 置 delivery_excluded”；U1 的首次物化在 A1，不在 A2，故不排除；下一次 Prepare 仍把 U1 作为 pending 覆盖/发送。
- **问题**：A2 可能已被服务端接收并处理（用户选择 abandon 正是因为不想让它再发生）；U1 被再次发给模型——重复指令/二次副作用面。A2 若同时含 U2，只排除 U2，U1 仍重发。`retry_consent` 还会再次覆盖 U1；`materialized_input_ids_json` 若只记本次新物化，也无法区分“本次覆盖的 pending 集合”。
- **必须修订**：abandon 排除 **该 attempt 在 Prepare/Arm 时覆盖的全部 pending input/output ids**（`covered_input_ids_json`，见 P0-31-3），而不是“首次物化”；若 input 已在更早 attempt sampled 才保持 sampled；`ExcludeInput` 与 abandon 的 item/input 状态在同一事务；补 A1 fail→A2 unknown→abandon 用例。

### P1-31-3 工具 aborted 的 `reasonCode` 未持久化 → 稳定 ID 公式无法跨路径复现；`call_id UNIQUE` 对 provider 原 ID 有冲突风险

- **前置状态**：batch 含 C1（pending）与 C2（executing、非只读）；`CancelRun` 事务把 C1→aborted(user_cancelled)，C2→unknown；因非全 terminal 不封口；崩溃/重开；用户 `ResolveToolOutcome(C2, abandoned)`；全 terminal 后封口，需要为 C1 生成 output。`tool_calls` 列（§1 第 11 条）无 `abort_reason`/`reason_code` 列。
- **触发**：在 C1 已 aborted 但未封口的窗口崩溃/取消；或 `ResolveToolOutcome` 的 abandoned 与恢复的 `recovered` 交错。
- **问题**：§5 第 173 行 `payload_id/item_id = sha256("v6-aborted:"+batchId+":"+callId+":"+reasonCode+":"+schemaVersion)`，reasonCode 决定 ID 与文本；但 C1 的 `user_cancelled` 没有落库，恢复时只能重新推断（`recovered`/`not_started`），ID/文本与原本会生成的不同；“同一 call 在任何路径生成同一 id”不成立。`ResolveToolOutcome` 的 `user_abandoned` 同理。另 `tool_calls` 有 `UNIQUE(call_id)`，第 168 行允许用 provider 原 ID；多模型/网关可能复用 `call_0`/`tool_0`，第二个 batch 即冲突拒绝（无法保存响应）。`RecordToolResult` 对 `unknown`（恢复后迟到真实结果）只接受 executing；规则未写（应审计/保留证据后由 Resolve 裁决）。
- **必须修订**：`tool_calls` 增 `abort_reason`（或在状态转换时生成并持久化结果 payload/item id），确定性 ID 的输入可从 DB 复现；或 ID 不含 reason（只 hash batch/call/schemaVersion，文本另存）；`call_id` 内部键始终用 `batchId+':'+ordinal`，provider 原 ID 放 `result_meta_json.provider_call_id`，不参与全局唯一；补部分 terminal→崩溃→封口测试、provider 重复 call id 测试、unknown 后迟到 result 测试。

### P1-31-4 已提交但未派发 effects：CommitUnknown 返回 effects=[]，工具/采样/运行结束可能永不启动

- **前置状态**：`CompleteAttempt` 事务已提交（assistant 项 + tool_calls pending + attempt finished），commit 返回错误；actor 冻结前未派发 `StartToolCalls`/`SamplingAvailable`；或 `RecordToolResult` 已提交并封口 batch（`seal` 同事务），`SamplingAvailable` 未派发；或 `ForkThread` 已提交 active_thread 变更，UI 切换 effect 未派发。§9 第 231-238 行：重开查 ledger→已提交→RecoverStore→postDigest 相同→返回原结果、**effects=[]**。
- **触发**：上述任一命令 CommitUnknown。
- **问题**：effects 只在“首次 committed transition 后”派发；此时提交已发生但效果从未派发，而恢复返回 `effects=[]` 且“不重放任何 ledger effects”。`RecoverStore` 会把已提交 `CompleteAttempt` 产生的 pending tool_calls 当作崩溃遗留 `pending→aborted(not_started)` 并封口（因为 BeginToolExecution 的 effect 未派发）——安全，但 committed turn 的工具从未执行；若 `RecordToolResult` 已提交封口，RecoverStore 无动作，postDigest 相同 → 返回 replayed/effects=[]，orchestrator 若不再驱动 `PrepareSampling`，run 停住；`ForkThread` 已提交则 UI 未收到切换 effect。`postDigest` 相同路径没有任何“从 committed 行重建可派生效果”的规则（如：batch open/calls pending → StartToolCalls；batch sealed 且 run active → SamplingAvailable；assistant final 无 batch → RunCompleted；active_thread 变化 → UI refresh），也没有 `effect_dispatched`/at-most-once 账本。
- **必须修订**：定义“提交成功但未派发”的 effect 恢复/重驱动契约：effects 可由 committed 状态幂等派生（effectId 稳定）并受 at-most-once 守卫；或 orchestrator 在收到 `committed:true,effects=[]` 后必须调用确定的 `ResumeEffectsFromState` 并覆盖所有 kind；区分“已派发”与“未派发”（attempt/batch 的 started_txn/arm 等可推导）；补 `CompleteAttempt`（含/不含 tools）、`RecordToolResult`、`ForkThread` 的 CommitUnknown 故障注入。

### P1-31-5 `autoCompactThreshold` 在默认参数下恒等于 `hardWindow`，post-install grace 默认不可达；计数器/失败计数无字段

- **前置状态**：`safetyTokens = max(1024, floor(0.10*contextWindow))`，`maxOutputTokens > 0`；`autoCompactRatio=0.90`；`autoCompactThreshold = min(config_auto_compact_limit ?? floor(contextWindow*0.9), hardWindow)`；`hardWindow = contextWindow - maxOutputTokens - safetyTokens`。
- **触发**：默认配置的 32k/128k/1M 窗口；§4.2 第 152/153、§8 第 219 行的“≤ hardWindow 但 > threshold → post-install grace”。
- **问题**：
  - 数学上：`safety ≥ 0.1*window`（window≤10240 时 =1024 ≥0.1*window；更大时 =0.1*window），`maxOutput>0`，故 `hardWindow = window - maxOutput - safety < 0.9*window`；于是 `autoCompactThreshold = min(0.9*window, hardWindow) = hardWindow`。**默认情况下 threshold 恒等于 hardWindow**，“> threshold 但 ≤ hardWindow”为空集，`post-install grace` 永远不会触发；0.90 ratio 也不起触发作用（实际触发点变成 `window - maxOutput - safety`，1M 窗口在 safety=100k、maxOutput=8k 时约 0.892M）。只有 `config_auto_compact_limit < hardWindow` 时才可能出现独立阈值。要么按本意定义阈值（例如不以 hardWindow 取 min，或 safety 只在硬门加），要么承认 threshold=hard 并删除/解释 grace 分支。
  - `post-install grace`、`maxCompactionsPerTurn`（默认 2）、`compaction_fail_count` 没有持久字段（`thread_state` 无）；“记录 grace attempt id”记在哪未写；`maxCompactionsPerTurn` 是 per run，§4.2 写“每次 run 默认 2”，但 `run_generation`/active_run 生命周期（P1-31-1）未闭合；`§4.2 第 153` 仍带 `compaction_fail_count`? 问号。
- **必须修订**：给出可达的阈值/硬门公式与示例数值（32k/128k/1M）；若保留 grace，加 state（如 `thread_state.last_install_generation`/`grace_attempt_id`）并明确只一次；删 `compaction_fail_count?` 或用 run 级字段；明确 `maxCompactionsPerTurn` 是 each Prepare、each run、each user turn 还是 each turn attempt；补“压缩后仍 >threshold 但 ≤hardWindow”“连续两次仍超阈值”“重启后 grace 是否仍在”测试。

### P1-31-6 跨模型/协议切换残留：prepared→切换→Arm 的配置绑定；协议过滤后的投影未进入 `visibleHistory`/估算

- **前置状态**：模型 A 下 `PrepareSampling` 生成 `prepared` attempt，`RequestPlan`/FinalEmission 已按 A 生成；用户/设置随后切换到模型 B/协议 P2（§7 只阻塞 open batch/armed/unknown，未含 prepared）；`ArmAttempt` 校验 thread/generation/checkpoint/head/active_run，未校验 provider/model/protocol/profile/toolRegistry/requestDigest；或 A 的 checkpoint 向量含 encrypted reasoning，B 下 §7 从投影丢弃这些项并标 unbound。
- **触发**：切换后 Arm 或首次 Prepare。
- **问题**：`prepared` 的 emission hash/估算/模型绑定来自 A，Arm 可能发送 A 的 FinalEmission 或按 B 重建但未重哈希；`Prepare` 的 `request_digest` 未在 Arm 重新核对；切换模型后的 `visibleHistory` 仍包含 B 会丢弃的项，`windowEstimate` 若按“实际投影”减他们则与 `visibleHistory` 的 covered/sampled 不一致；summary 输入是否也丢弃这些项未写；`base instructions/tool schemas` 动态虽不入历史，但请求装配/估算/指纹绑定缺 `profile/requestKind` 校验。Codex 的 `reference_context_item`/world state baseline/resume metadata 重绑（research/44 §1.2/§6.1）v6 未建模（§12.6）。
- **必须修订**：`ArmAttempt` 校验 `attempt.model/provider/protocol/profile/toolRegistryHash/requestDigest` 与当前配置一致，否则必须先 `FailAttempt(pre_send)`/重新 Prepare；`PrepareSampling` 对 `prepared` 状态与配置变更定义作废；定义“协议过滤后的模型可见项”与 `visibleHistory`/sampled 的关系（建议协议投影是 `visibleHistory` 的纯函数；估算用同一纯函数）；明确 summary 模型的协议过滤；补 A→B 切换在 prepared/armed/finished 三种时点、含 encrypted reasoning/tool calls 的测试。

### P1-31-7 Memory Facts 记录数无上限、`memory_snapshot_json≤16KiB` 可能溢出；pinned/recent/user_directive 重复；facts 行跨 fork 共享

- **前置状态**：§6 取消了 8 条/族的上限，仅用 token 预算（pinned hard=min(0.35*effectiveWindow,32000)，其余 memoryBudget=min(0.15*effectiveWindow,12000)）；`working_note` 单条 ≤2KiB、`verified_fact` ≤4KiB、`user_directive` ≤16KiB，但没有记录数上限；`memory_snapshot_json = {fact_ids, evicted_fact_ids, incomplete, total_memory_tokens, reason}` 声明 ≤16KiB；`M_new` 每条含 `[factId][authority|status] text refs`。
- **触发**：模型写大量短 note（如一千条 1–2 token 笔记）/多次 pin；或 pinned 约束与 recent user 消息重叠；或连续 supersede 产生大量旧行。
- **问题**：
  1. 12k/32k token 预算内可以容纳上千条超短 fact；单个 `factId` 36 字符 + JSON 引号/逗号，`fact_ids`+`evicted_fact_ids` 轻松 >16KiB；`memory_snapshot_json ≤16KiB` 被违反，checkpoint 行写不下/被截断规则缺失。`retained_facts` 追加式：每次 supersede 新行、旧行保留，行数无界，DB 体积增长（属 P1-31-10 的存储预算）。
  2. `pinned_constraint` 若 source 是被 recent user 选中的同一条 user message，会同时渲染在 `M_new` 与 `R_user`（§3.2 第 102 行只跳过 pending/install_artifact，没有跳过 pinned/source of user_directive）；`user_directive` 与 recent user 同样重复；既浪费 context 预算，也可能让同一约束出现两次（文本细微差异时更糟）。
  3. `retained_facts.thread_id` 单属 T1；T2 的 `memory_snapshot` 若引用 T1 fact id，T1 继续写/ supersede 会改变 T2 视图；§2 第 82 行没有版本化/复制规则。
  4. `save_note` 的 `family:'decision|finding|failed_attempt|open_question|next_step|blocker'`（第 187 行）与 `retained_facts.family` CHECK（第 45 行：只允许 `working_note`，无这些值）**不一致**；若直接插入会被 CHECK 拒绝，若映射为 working_note 则 `note_kind` 没有列保存。`retained_facts.status` 更新与“追加式：修改状态一律新增行或追加 `fact_events` 事件”（第 45 行）——表集没有 `fact_events`；`fact_id PK` 也不允许“新增行改状态”。`verified_fact` supersede 同样未定义。
- **必须修订**：加 per-family 记录数上限（如 8 或按 bytes）并在 `memory_snapshot` 写超限策略；给 `memory_snapshot` 设真正字节上限并在超限时写 payload/分片或显式拒绝；`R_user` 跳过被 pinned/user_directive 引用的 source item（或 M 不重复原文）；明确 facts 的版本化/ fork 复制；统一 `save_note` 的 note_kind 与 `retained_facts.family`，补 `fact_events` 或明确状态更新规则；补 1000 短 note/重叠 pinned/重复 supersede 测试。

### P1-31-8 43 号仍明确未关闭的产品/证据项（§12.1-4）：硬约束、working_notes、verified facts、token 校准

- **前置状态**：§12 自己列“未关闭/需用户裁决（仍阻塞开工）”。
- **问题**：
  1. **硬约束**：只保护“用户显式 pin/确认”的 `pinned_constraint`；普通用户消息里的硬约束仍不自动保留（§12.1）。若用户要求“所有用户消息中的硬约束自动不丢”，当前设计不满足；需产品裁决/UI/extraction。且 pinned 仍可能跨 fork future 泄漏（P0-31-5）。
  2. **working_notes**：模型不调用 `save_note` 的 240+ 步 oracle 未跑；失败则需 orchestrator 自动抽取/plan 机制（§12.2）。当前无法宣称“决策/失败/下一步不丢”。
  3. **verified_fact/artifact_hint**：依赖 Guncat 现有工具的结构化回执/宿主 hook，是否具备未实查（§12.3）；没有时这些 family 为空，Memory Facts 只有 pinned/notes。
  4. **token/阈值/成本**：est_v1、0.9 ratio、safety 10%、summaryMaxOutput、recentUser 20k、memory budgets 均未用真实 provider usage/设备窗口校准（§12.4）；“成本有效控制”仍不能宣称。
- **必须修订/证据**：先取得用户对硬约束/预算的产品裁决；跑 240+ 步不写 note 的 oracle；实查 Guncat 工具回执能力；用真实 provider usage 校准并做反事实。这些不是“实现期再说”的细节，是开工前用户要求与门禁（design/31 §12 也承认）。

### P1-31-9 ForkThread 事务边界与旧 thread 生命周期：在飞 attempt/tool/active_run 未定义；父 thread 继续写与命令集矛盾

- **前置状态**：T1 有 active_run、armed turn attempt 或 executing tool batch（非只读）；用户执行 `ForkThread`；或 T1 无 checkpoint，fork 后想在 T1 继续；`conversation_state.active_thread_id` 只能一个；命令清单（第 243 行）无 `ActivateThread`/`EndRun`；§2 第 71 行却说 T1 可继续。
- **触发**：ForkThread 的并发时点；T1 继续；恢复。
- **问题**：`ForkThread` 未规定是否允许在 armed/tool executing/compaction armed 时执行；若允许，旧 attempt 仍是全局 `CanSample` 的 blocker（`CanSample` 不按 thread 过滤），旧工具完成还会写 T1 的 items/batch；`active_run_id` 若不清，T2 的 BeginRun 被占；若不允许，应阻塞并给错误。`threads.closed_at`/`thread_state.status` 没有 ForkThread 的转换；旧 thread 仍 active，与“active_thread”一致性、`CanSample` 的“active_thread 有效”关系未定义。无 ActivateThread 命令，T1 所谓“继续”不可执行（或需要切换 active_thread，未列）。
- **必须修订**：给 `ForkThread` 前置条件与状态转移：要么仅允许安全边界（无 armed/prepared/tool open/unknown/compaction），要么先取消旧 run/attempt、按 §5 映射工具、清 active_run；明确旧 thread 置 archived/closed 或只读；若支持 T1/T2 继续，加 `ActivateThread`（及 active_run 隔离）或删掉第 71 行；CanSample 按 active_thread + conversation-level unknown 的适用范围写清；补在飞 fork 测试。

### P1-31-10 存储预算仍有未决问号句、默认值未定、硬上限=只读；旧 checkpoint 默认保留；真机探针仍未做

- **前置状态**：§10 第 252 行“超过 softLimit → storage_pressure（告警/限制新 external full payload：仅保留有界 excerpt + 明确截断标记，完整内容不再外置? 用户需完整证据，故改为拒绝/要求用户导出清理？设计：超过 softLimit 禁止开始新的超大 external 写入并给出明确错误；不静默删证据）”——原文自带两个问号；`storageBudgetBytes` 默认“按设备可用空间/产品设定，需与用户/真机确认”；`hardLimit` → 只读/阻塞；第 254 行旧 checkpoint 默认保留、transcript/旧 checkpoint 不自动删；`storageUsage` 异步/actor 外测量；第 256 行真机探针全未通过。
- **触发**：240+ 步 / 大工具输出 / 多次压缩 / 多次 fork；设备 WAL 512MB / 2MB 行 / 2s 等待 / WAL-reset bug。
- **问题**：预算默认值、测量时点与预留保护空间未定；异步测量滞后，可能已写入超大 external/已越过 hardLimit；“超 softLimit 拒绝新 external”会使工具输出完整内容不再保存（与 G1 的 full payload 证据根/用户“精确证据”冲突），而“只保留 excerpt”又与完整内容要求冲突——两条未决；hardLimit 只读会终止长任务，用户是否接受未裁决；旧 checkpoint 保留 + transcript 永久 + full payload 永久 + 每次压缩 memory/snapshot ≈ 单调增长，无上限计算；“每会话 DB 只增不减”的 research/29 结论没有对应 240+ 步字节模型。真机探针仍未做（§12.5），WAL-reset/掉电保留/加密擦除不能从 design 文本推出。
- **必须修订**：删问号、二选一写死“存储压力时拒绝新写入/清理哪种可回收旧物（旧 checkpoint/旧 payload/审计）”，并保留“完整证据”或明确降级；给默认 storageBudget 与 per-session 240+ 步字节/行数预算；同步预留/异步测量修正；明确 hardLimit 只读是否被用户接受；列出 T02/T03/T15 等探针通过标准，未过不得开工。

### P1-31-11 Schema/审计残留（不阻塞但会让实现漂移）

- `price_book` 只在 §8 第 222 行出现，不在 §1 表集/DDL；`currency`/价格单位/四舍五入/缓存写入/reasoning 计价未定。
- `events.payload_json ≤16KiB`，“超限引用 payload”（第 222 行）但 `events` 无 `payload_ref` 列；`recovery_runs.actions_json ≤16KiB` 无超限规则；`recovery_runs` 无 `txn_id`，§9 第 237 行“查其内部 txnId”无处可查。
- `save_note` 的 `family` 值 vs `retained_facts.family` CHECK（见 P1-31-7）；`fact_events` 表不存在。
- `conversation_state.state_version`、`run_generation` 与 `thread_state.generation` 的用途/CAS 关系未写；`threads.closed_at` 未用。
- `meta.writer_epoch` 在每次 store 打开/恢复/句柄重开时递增（第 242 行）：外部客户端/排队的命令信封 `actorEpoch` 在重开后全部变成旧 epoch 被 `STALE_EPOCH` 拒绝；需要 actor 内重新签发/客户端重取，或仅在 claim/恢复时递增。单实例 lease 的 CAS 表/字段未定义（只有“启动/lease CAS”文字）。
- `CompactionResult`/`PrepareSampling` 的 `request_digest`、`projectionFingerprint`、`emission` 哈希未落列（仅 `arm_meta_json` 描述）；`base_checkpoint_id`/covered ids 见 P0-31-3。
- **必须修订**：把上述字段/表加入 §1/§9，或删掉引用；audit 读模型需能 join `price_book`/events/payload；补 DDL 级审查。

### P1-31-12 摘要分段/中间文本、`RecordCompactionResult` 与 `CompleteAttempt` 的边界仍含糊

- **前置状态**：`E` 超过摘要模型窗口；§3.2 第 97 行“中间摘要文本存 outbound_attempts 的中间文本或 checkpoint staging payload”；`outbound_attempts` 无“中间文本”列（只有 response_item_id/response_payload_id/arm_meta_json），`payloads` 无 staging/中间 summary kind；无 staging checkpoint 表；§6.1 仍写“分块/分段顺序更新摘要文本（或多次压缩安装）”。
- **问题**：多段摘要的中文文本放哪、以什么 id/顺序恢复、每段 usage/cost 如何与最终 checkpoint 关联、崩在半途是否重做、是否每段都产生可审计 attempt，均未定义；`RecordCompactionResult`（§9 命令清单）与 `CompleteAttempt` 在 kind=compaction 时谁写 finished/usage/install 未说；`install_artifact=false?`（第 129 行 literal）与 `compaction_fail_count?`（第 153 行）仍是未决问号。
- **必须修订**：定义 `compaction_stages`/staging payload 结构或明确单次摘要（不分段）为 v1 范围；统一 `RecordCompactionResult` 为唯一安装/落库命令；删问号句；补超窗摘要模型、分段失败、崩溃重启用例。

---

## 3. 是否仍阻塞开工 / 清单

**是，仍阻塞。** design/31 把 P0 从 6 条降到“3 条核心算法关闭 + 3 条部分”，但新引入/暴露 5 条 P0 与 12 条 P1；其中 P0-31-1/2/3/4 是“照文字实现会必然出错或无法实现”的问题，P0-31-5 是跨分支记忆/路径正确性问题。**不是“通过证书”。**

### 阻塞开工（规格冻结/用户许可前必须处理）

1. **P0-31-1** 工具输出封口后压缩导致精确 tool 输出丢失 + NO_WORK；必须改压缩触发/保留/工作判定。
2. **P0-31-2** 异步压缩两阶段、`CanSample`/`BeginRun` 的 `running` 状态、grace/计数状态；必须写 Prepare/RecordCompactionResult 状态机。
3. **P0-31-3** generation 双增、`base_checkpoint_id`/`carried`/covered ids 缺列、`active_thread_id` 位置；必须给出可执行 CAS 与 schema。
4. **P0-31-4** items 不可变 vs mutable delivery_state、inputs 无 thread_id/共享前缀状态；必须选独立 per-thread 交付表或明确父分支冻结。
5. **P0-31-5** fork 的 lineage 路径/seq 重叠、cut 半开半闭、记忆旧 M/越界 pinned/verified、raw 展开快照、fact 行共享、在飞 fork；必须重写 fork 章节并给 T0/T1/T2 向量测试。
6. **P1-31-1** Run 结束/active_run 清理与 `BeginRun` 冲突；否则普通两轮对话即可卡死（可升 P0）。
7. **P1-31-2** abandon 只排除 first-materialized pending；旧 pending 会重发。
8. **P1-31-3** abort reason 不持久导致稳定 ID 不可复现；provider call_id 全局唯一冲突。
9. **P1-31-4** 已提交未派发 effects 的 re-drive；否则工具/采样/切换挂起。
10. **P1-31-5** autoCompactThreshold 恒等于 hardWindow/grace 不可达/计数无字段；必须给收敛公式与状态。
11. **P1-31-6** 切换模型/协议时 prepared→Arm 的绑定与协议过滤后的投影/估算。
12. **P1-31-7** Memory Facts 记录数上限/16KiB snapshot/重复/pinned 源/ note family CHECK/追加式状态。
13. **P1-31-8** 用户产品裁决 + 240+ 步 oracle + Guncat 工具回执实查 + 真实 token 校准（§12.1-4）。
14. **P1-31-9** ForkThread 在飞/父 thread 状态/ActivateThread；与 P0-31-5 一并。
15. **P1-31-10** 存储预算问号句/默认值/完整证据策略/旧 checkpoint 保留/240+ 步字节预算 + 真机探针（§12.5）。

### 可延后（规格冻结后/验证阶段，但仍必须在验证阶段处理）

- P1-31-11 里的 `price_book` 表清单、events 引用格式、`recovery_runs.txn_id`、writer_epoch 重开细节（其中 actorEpoch/lease 应在写生产 CAS 前定）。
- P1-31-12 的分段摘要 staging（v1 可明确只做单次摘要；则作为范围声明，不算闭合）。
- §12.6 的 WorldState、remote opaque compaction、rollout pagination/fork/revert 完整映射（v1 可明确不做，不能破坏用户要求）。
- 长程 240+ 步仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（是开工后/验证阶段门禁，不是可永久跳过；其中平台探针仍应在写生产实现前做）。
- 旧 checkpoint 退役/导出、payload GC 优化、授权/审阅用 Codex RetainedContext、UI/Resolve 文案、legacy 导入。

---

## 4. 边界

- 只新增本文件；未改其他文件、未构建、未提交。`design/31` 的完整 290 行与 44/45/46/43 已读；Codex 以 `260a94b360` 源码与 research/44 的取证为准，未重启最新 main 核对。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 现有工具结构化回执（§12.3）、用户对硬约束/只读存储的产品裁决。以上未验证前不能由本文字审查代替；本文件不是开工许可，也不否定 design/31 的方向价值。
- 若只保留一句给主线：**先修 P0-31-1（工具输出/NO_WORK）与 P0-31-2（异步压缩两阶段）；再把 P0-31-3/4 的 schema 与状态归属钉死；最后重写 fork（P0-31-5）。否则即便 P0-1/P0-2 的顺序公式修好了，真实长程工具任务仍会在第一次“工具封口后压缩”或第一次 fork/跨线程采样时出错。**

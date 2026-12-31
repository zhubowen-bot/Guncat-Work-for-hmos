# 59 — v7.4 开工前证据矩阵（六条/七条标准逐条自证，诚实版）

时间：2026-12-31 UTC（Round 22）
状态：**只读/设计阶段**；工作树无任何应用/验证代码改动，未构建、未开工。
对象：`design/32-lean-v6-precise-architecture-v62.md`（v7.4，现行主线候选；`design/30/31` 已标 superseded；`design/22-29` 保留为 v5 反例资料）。
本文件不是通过证书；它把“已经有什么证据、还没有什么证据、为什么现在不能开工”逐条摊开。

## 1. 红队反例循环的收敛记录（设计层，不等于执行证明）

| 红队报告 | 对象 | P0 数 | 关键未关闭/新发现 | 后续修订 |
|---|---|---|---|---|
| research/43 | design/30 | 6 | 投影顺序/后缀/fork/向量/CAS/恢复水位 | design/31 |
| research/47 | design/31 | 5 | 工具尾/NO_WORK、异步压缩、CAS/schema、items 不可变、fork | design/32 v6.2 |
| research/48 | design/32 v6.2 | 5 | 命令缺失、T_tail/顺序、fork M 位置/过取、单段摘要死锁、stateDigest | v6.3 |
| research/49 | design/32 v6.3 | 2 | fork T2 初始化、无前缀真值表/flags 死锁 | v6.4 |
| research/50 | design/32 v6.4 | 1 | after_item user sampled→hasWork 假→NO_WORK | v6.5 |
| research/51 | design/32 v6.5 | 0 | 3 P1：§5 BeginRun 旧式、GC 未落 §7、§11 门禁 | v6.6 |
| research/52 | design/32 v6.6 | 0 | 2 P1：GC 与 RecoverStore 单事务/digest 冲突、§11 门禁 | v6.7 |
| research/53 | design/32 v6.7 | 0 | 3 P1：§8 Cleanup 旧文本、ResumeGc 不在 readonly 矩阵、§11 门禁 | v6.8 |
| research/55 | design/32 v6.8 | 0 | 3 P1：§8 残留“及其 payload”、verified_answer 未覆盖、§11 门禁 | v6.9 |
| research/56 | design/32 v6.9 | 0 | 3 P1：AskAnswer 无宿主保留路径、INV-G1 残留、§11 门禁 | v7.0 |
| research/57 | design/32 v7.0 | 0 | 3 P1：M_T2 pin 未覆盖 AskUser 源、ResumeGc 已 deleted 破坏重试幂等、§11 门禁 | v7.4 |
| research/58 | design/32 v7.4 | 0 | 2 P1：Cleanup 重选 pending_delete/deleted 破坏幂等与 freed 归集、§11 门禁 | v7.2 |
| research/60 | design/32 v7.2 | 0 | 2 P1：freed_bytes §7/§8 两套口径（size_bytes vs 实际 unlink）、§11 门禁 | v7.3 |
| research/61 | design/32 v7.3 | 0 | 1 P1（仅 §11 门禁；无新的非门禁技术性 P0/P1）；多 P2 文字同步 | v7.4（P2 sync） |

说明：P0 从 6→5→5→2→1→0 后保持 0（截至 research/60），这是真实收敛，但**所有轮次都是文字规格/反例审查，不是可执行测试/真机证明**；按用户规则，子代理“通过”不可作为开工自信来源，本矩阵也不把 0 P0 当成通过证书。

## 2. 逐条标准证据矩阵

### 2.1 架构完整
- v7.4 定义了独立内核数据所有权：不可变 `items` + `item_delivery(thread_id,item_id)` + `threads/thread_state` + 显式 `checkpoints.replacement_item_ids_json` + `inputs` + `outbound_attempts(kind=turn|compaction)` + `tool_batches/tool_calls` + `retained_facts/fact_events` + `txn_ledger/events/recovery_runs/usage_records/price_book/gc_runs`；UI/协议/循环仅通过命令/effects/读模型驱动（§1、§3、§7、§9）。
- 压缩、所有权、预算、持久化状态不在页面 ViewModel 或单次网络调用里（设计上独立；实现尚未写）。
- 已证：规格自洽性经 14 轮红队反例修订（43/47/48/49/50/51/52/53/55/56/57/58/60/61 共 14 轮）；报告在 `research/`。
- 未证：任何 ArkTS/RDB 实现、与现有 `AgentLoopService/ChatViewModel/StorageManager` 真实调用链接入、进程模型/线程/Ability 生命周期。

### 2.2 语义完整
- v7.4 定义：Memory Facts（pinned_constraint / verified_answer / verified_fact / working_note / artifact_hint / assistant_commitment，v1 仅 pinned + working_note 实际可用；verified_* 默认不自动产生，因 Guncat 无通用回执——research/54）；`PinConstraint` 支持普通 user_message 与 `ask_user_question` 的 function_call_output 两种宿主可验证来源；`save_note(sourceItemId,note_kind,text,refs,supersede)`；`R_user` 保留最近用户原文；`raw_tail` 原序保留 pending/T_tail；`M_new/M_T2` pinned 指针去重；fork 按前缀过滤/复制 facts 且 `incomplete` 明示。
- 已证：反例闭合（如 after_item user regenerate、AskUser 答复显式 pin 路径、raw_tail pinned 重复、M_T2 指针等）——均指文字规格在红队反例下修订，不等于执行验证。
- 未证（硬缺口）：
  1. `working_notes` 仍依赖模型主动调用 `save_note`；**无 note 的长程 240+ 步 oracle 未执行**，不能声称“决策/失败尝试/下一步不丢”。
  2. 自动 `verified_answer/verified_fact/artifact_hint` 为空；现有 AskUser 答复只能通过用户显式 pin 或转成摘要/普通输出，未见自动宿主捕获持久回执。
  3. 硬约束自动识别未解决：普通用户消息中的硬约束只有在用户显式 pin 时才永不驱逐；否则仅按 R_user 预算/摘要保留。需用户产品裁决。

### 2.3 正确性可证明
- v7.4 §10 不变量：INV-P1..P5、M1、C1..C3、I1、A1、TC1、R1、S1、B1、G1；每个命令/状态转移有前置/后置、CAS、回滚/恢复语义；§3.2 决策树唯一真值表；§7 CommitUnknown 顺序、stateDigest v7.4 唯一字段/canonical/post-ops 时点。
- 已证：设计反例闭合（13 轮红队文字审查）；截至 61 号确认：P0=0；非门禁 P1=0；仅剩 §11 门禁 P1 与 P2 同步（v7.4）。
- 未证：没有可执行状态机/模型桩/固定 digest 向量/随机故障注入来证明不变量在时间与交错下成立；stateDigest 固定向量、O(N) 性能、事务 SQL/RDB 行为均未跑。

### 2.4 容错达到生产级
- v7.4 设计：每会话独立加密 RDB；单写者 actor + writer_epoch fencing；txn_ledger 小信封/幂等查账；CommitUnknown 重开→ledger→RecoverStore→postDigest 比较；RecoverStore 单事务（attempt/tool/seal/thread；不清 active_run）；ResumeGc 独立小事务 + internal:gc ledger；Readonly cause 区分 storage/corruption/other；每会话加密擦除 catalog 流程；RDB 平台约束基于 research/29（WAL 512MB 上限、100 页 checkpoint、2s busy、2MB 单行、execute 白名单、WAL-reset bug 3.7–3.51.2 修复于 3.51.3、HDD 强杀/掉电未实测等）。
- 已证：设计反例闭合（fork/GC/恢复/只读/损坏只读/GC 与 digest 等）；**真机环境证据**：`command -v hdc` → `hdc: command not found`（不在 PATH）；绝对路径 `C:/Program Files/Huawei/DevEco Studio/sdk/default/openharmony/toolchains/hdc.exe` 存在，`.../hdc.exe list targets` 输出 `[Empty]`（无连接真机/模拟器）；RDB 真机探针未跑（不是以无真机为由跳过审计：规格/源码证据/反例审查已做）。
- 未证：真机 SQLite/WAL 行为、commit 返回后强杀/掉电持久性、2MB/8MB 边界、DDL-in-tx/user_version、每会话自定义加密/key 销毁、句柄失效恢复、5000 行/ResultSet、P95 性能、后台冻结/多 Ability。**这些是开工前必须通过的真机探针（research/29 T 清单），目前未通过。**

### 2.5 成本与能力曲线可控
- v7.4 设计：`providerUsage`（真实 usage/cost/price_book）与 `windowEstimate`（est_v1 本地估算+breakdown）分离；`profile_hash/projection_fingerprint/request_digest` 唯一公式；`safety=max(1024,5%)`、`hardWindow=context-maxOut-safety`、`threshold=min(limit ?? floor(0.8*hardWindow), hardWindow)`；grace_remaining 一次；compactions_in_run≤2；R_user 20k/15% 预算；Memory 预算（pinned hardConstraintBudget≤min(35% hardWindow,32k)，其他 memoryBudget≤min(15% hardWindow,12k)、每族8/总64、snapshot≤16KiB）；工具结果 live 截断、rollout/full payload 保留、summaryWindow 前缀压缩避免单段死锁；每次压缩审计 before/after estimate、真实 usage、cost、duration、retained/dropped/evicted/incomplete。
- 已证：设计有统一预算账本/可追溯字段/阈值真值表；有“不声称省成本”的诚实口径（均文字规格，未实测）。
- 未证：无真实 provider usage 样本校准 0.8/5%/20k/12k/32k 与 estimator 偏差；无长程 240+ 步真实仿真对比 token/能力曲线；无成本反事实数据；`recompute` 类估算是否能预测 provider 真实 token 未知。

### 2.6 验证达到系统级
- 设计规格中已列测试目标（按节）：Fork after user/tool/ancestor、连续压缩、T_tail/工具封口后压缩、abandon/retry、CommitUnknown 各事务、GC 幂等、corruption readonly、profile 切换、小窗口阈值、Memory 预算/驱逐/pin、stateDigest 固定向量等。
- 未证/未做：按用户叫停要求，**未为 v6/v7 内核创建任何验证代码目录**（之前 `test/context-kernel-v5/` 已删除；仓库既有 `test/*-harness` 不在本轮新增/修改范围）；没有确定性模型桩、无状态机测试、无故障注入、无长程压缩仿真、无并发交错、无真机 RDB/加密擦除/性能基准。这是最大阻塞项（生产能力未被执行验证）。

### 2.7 可观测与可演进
- v7.4 设计：事件/审计读模型 §9，含压缩前后/保留丢弃/evicted/incomplete/model/provider/protocol/usage/cost/duration/checkpoint/attempt/recovery/digest；`gc_runs/events/recovery_runs/usage_records/price_book/fact_events`；命令/协议/持久化版本化字段（schema_version、profile/estimatorVersion、summary prefix 固定串、legacy 范围声明）。
- 已证：字段/读模型设计经过多轮反例补充；未证：无源码实现/查询/SQL 迁移/事件回放验证。
- 未证：实际重建一次压缩因果链、恢复前后 digest 对比、成本聚合查询、版本演进迁移测试。

## 3. 当前开工阻塞清单（按用户要求，不宣称有自信）

A. **执行验证缺失（最高优先）**：项目被用户明确要求先证明再开工；而证明需要可执行验证（状态机/模型桩/故障注入/长程仿真/RDB 真机探针），当前 0 行验证代码/0 真机结果。需要用户明确许可后才能创建验证代码目录（非生产内核）。
B. **产品裁决缺失**：
  1. 硬约束只保护显式 pin（含 AskUser 答复显式 pin），还是自动识别普通用户消息中的硬约束？auto 需要规则/UI/抽取器与预算。
  2. 存储策略：256MiB 默认、soft 80%/hard 100%、hardLimit 只读、旧 checkpoint 保留 8、Cleanup 例外、corruption/other 只读——是否接受？
  3. `working_notes` 仅靠模型主动调用，是否接受？若不接受，需 host 侧强制抽取/plan 机制（会增加复杂度/调用）。
  4. verified_answer/verified_fact/artifact_hint 是否改造 Guncat 工具/AskUser 产出结构化回执？（应用代码改动，未授权）
  5. v1 范围：WorldState/remote opaque compaction/rollout pagination/legacy ThreadRolledBack 导入不纳入——确认可接受？
C. **真实数据/真机证据缺失**：provider usage/tokenizer 校准、RDB 真机 T 清单（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95、多 Ability/lease）。本机当前无连接设备（hdc list targets 为空），不是“不验证的借口”，而是需先获准建验证工程/连接设备/或用可用模拟器执行。
D. **所有红队轮次为文字审查**：即使 P0=0，子代理通过不构成开工自信；仍需用户在 v7.x 规格 + 证据矩阵上裁决范围/产品策略，并允许可执行验证。

## 4. 结论（诚实）

**目前不具备开工自信**。v7.4 是把方向从“规则堆叠 v5”收敛到“可编码精确规格”的真实进展，也在多轮红队反例下把 P0 收敛到 0；但按用户六条标准，执行验证、真机 RDB、真实 token/成本、240+ 不写 note oracle、工具回执和产品裁决均未闭合。下一步应（在用户许可下）建立**只读/验证工程**（状态机模型、固定 digest 向量、故障注入、三协议 golden、长程仿真、真机 T 探针），而不是先写生产内核；同时等待用户对上述 A/B 项拍板。本轮不写应用代码、不建验证代码目录、不开工。

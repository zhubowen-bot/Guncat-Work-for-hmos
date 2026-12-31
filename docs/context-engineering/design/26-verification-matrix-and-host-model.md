# 设计 26 — 系统级验证矩阵、宿主模型与验收门槛（v5 实现规格第三部）

时间：2026-12-31 UTC（Round 2）
状态：实现前规格候选。依据 `design/22-25`、`research/29`（真机 T01-T30）、`research/31`（R-INV 反例）、`research/32`（harness 能力）。
本文件定义“什么算证明过”，不授权写应用内核；未通过本矩阵前不进入 `entry/src/main/ets/` 内核实现。

---

## 0. 验证分层与边界

| 层 | 运行环境 | 证明什么 | 不能证明什么 |
| --- | --- | --- | --- |
| L0 向量/单测 | Node（纯函数） | SHA-256/canonical JSON/est_v1/safeCut/retained/validator/渲染/DDL 语法 | 系统行为 |
| L1 状态机模型 | Node + 真实 `node:sqlite`（WAL+FULL）实现 StoreAdapter，与 ArkTS 内核同源的纯 reducer | 所有命令转移、不变量、并发交错、重复/取消/回滚/恢复 | HarmonyOS RDB 真实语义 |
| L2 故障注入 | L1 的故障适配器/子进程崩溃 | 每个 SQL/commit 断点、CommitUnknown、重复恢复、磁盘满/约束失败、缺文件 | 真实设备文件系统/掉电 |
| L3 长程/反事实仿真 | L1 + 确定性模型桩/时钟/ID + 成本模型 | 240+ 步、≥10 次压缩、插话/切换/重启下状态与成本曲线 | 真实 LLM 推理质量/真实费用 |
| L4 协议 golden | Node；后续 ArkTS 同源 | 三协议 FinalEmission 字节/哈希/工具对/packet 注入/extraBody 保护/reasoning binding | provider 真实兼容性 |
| L5 ArkTS 编译/构建/真机 | DevEco/hvigor/真机 | RDB 行为、性能、加密/擦除、后台冻结、provider 实测 | 超出测试范围 |

原则：
- 宿主 L1-L4 全部通过是进入 ArkTS 内核实现的前置；L5 失败项不得声称“已完成”，但也不得因无真机跳过 L1-L4。
- 纯 reducer/校验器/投影/预算/哈希/ID/状态机以 ArkTS 兼容子集编写；Node 通过 `stripTypeScriptTypes` 或等价同源加载器运行同一源码。Node 只提供 StoreAdapter（node:sqlite）、模型桩、故障注入器、时钟/ID/RNG。
- 测试必须能失败：每个负对照都有一个“故意引入错误 → 测试必须失败”的 mutation 用例集合。

---

## 1. L0 向量与单测

1. `sha256Hex` 标准向量（空串、ASCII、CJK、emoji、超长 1MB、代理对）；`canonicalJson` 键排序/转义/数值安全；与 Node crypto 结果一致。
2. `est_v1` 固定文本表（短/长/CJK/ASCII/混合/emoji/控制字符）期望 token；估算单调性、`external` 估算函数；预算边界 `estimated + maxOutput + safety <= window`。
3. `chooseSafeCut` 表驱动用例：空历史/单 user/assistant final/工具批 sealed/open/desiredCut 合法/不合法/摘要输入预算刚好/超一 token/NO_CUT_FIT；结果必须合法边界且 > covered。
4. `selectRetainedSeqs`：最新优先、预算塞满、单条超预算截断标记、跳过旧条计数、顺序升序、确定性。
5. `validateCompactionCandidate` 正例/全部 E_* 负例各至少 1；继承 atom 不可变；host atom 不可变/合并；authority 升级；refs exact quote 边界（空白/换行/Unicode 组合字符/代理对不归一化）；quote 480 限制；错误列表上限 32。
6. `renderHandoffPacket` 固定快照 → 字节级 golden；模板版本变更必须换 packet_v2 并保留旧向量。
7. 密码/键管理接口（mock）：store key 获取/不存在/销毁后重开失败；catalog 墓碑逻辑（host 层）。
8. SQL 文本与参数化：确保没有字符串拼接用户内容；表/列名固定常量；DDL 在 Node SQLite 可执行；RDB `execute` 白名单兼容检查（只允许 INSERT/UPDATE/DELETE/CREATE/DROP/ALTER/PRAGMA 等）。

---

## 2. L1 状态机模型检查

### 2.1 驱动

- `Kernel`：单 actor（同步 reducer）+ `StoreAdapter` 接口（design/23 §7）；`ModelStub` 返回确定响应；`ClockStub`/`SeededIds`。
- 每个命令事务前后运行 `checkInvariants(view, db)`（design/23 §6 全表）；任何违反立即失败并输出反例最小序列（命令、前置状态、SQL、view diff）。
- 参考 oracle（与主实现独立编写，防止同错）：
  - 输入投递 oracle：每个 accepted input 最终状态（materialized 一次或 cancelled；存在成功 attempt 覆盖其 seq 则 delivered 证明；永不丢失）；
  - 工具顺序 oracle：从事件/命令流独立重放真实历史顺序，必须 `assistant(with calls) → tool_result(ordinal 0..N-1)`；结果内容只一次；
  - 压缩 oracle：从 manifest 链独立计算投影覆盖范围/保留项/WorkingState 引用有效性；验证 installed 覆盖严格递增且不越界；
  - 成本 oracle：从 attempts 独立聚合 usage/cost，等于内核报告。

### 2.2 随机命令序列生成

- 已知合法命令的生成器（按状态/阻塞条件权重）；每个种子 N 命令；覆盖：
  - AcceptInput（普通/巨大/重复 clientMessageId/已 materialized 后 cancel）；
  - BeginRun/PrepareSampling/可能 CompactionRequired → SendArmed summary → RecordCompactionOutput（stub 好/坏候选）；
  - SendArmed/CompleteAttempt/FailAttempt(pre_send/response/unknown)/CancelRun/ResolveDeliveryUnknown；
  - BeginToolExecution/RecordToolResult/ResolveToolOutcome/CancelRun/RollbackTo；
  - RequestCompaction（manual/retry）/CancelCompaction/RetryCompaction；
  - 重复命令同 txnId/同 responseHash/同 resultHash；旧 txnId 换 payloadHash（冲突拒绝并进只读）；
  - GC/MarkBlobDeleted/RecoverStore。
- 不变量属性在每个命令后检查；阻塞状态（存在 pending 输入但空转）不允许：若可采样则生成器应推进，测试超时/死锁检测。
- 交错测试使用“命令在任意 await 边界插入”：通过故障/调度 hook 在 Prepare→发送、发送→响应、响应→工具、工具完成→封口、压缩请求→候选返回等边界插入 Cancel/Rollback/新输入/切换模型。

### 2.3 必须的确定性场景（每个都是回归用例）

1. 正常多步：input→Prepare→Arm→Complete(no tools)→run end；再 input→...→tools→seal→Prepare→final。
2. 并行工具乱序完成：结果按 call ordinal 封口；完成回执重复/不同 hash。
3. 用户插话：在 prepared/armed/响应中/工具 open/工具完成/封口/压缩运行中/压缩安装后到达，最终必须在正确位置物化为 user_message 或保持 pending，不丢。
4. 取消竞态：prepared cancel、armed cancel→unknown→late response、cancel 与结果回执同时、cancel 后 tool 回执晚到（audit only）。
5. 回滚：fork 到各合法边界/非法边界拒绝；活动 run 取消；工具 open 封口到归档 branch；继承 manifest 条件；回滚后未决 unknown 仍阻塞；回滚后 pending 输入保留并在新 branch 物化。
6. 压缩：自动阈值触发/手动运行中/force_compact；校验失败重试→blocked→retry；候选生成期间 AcceptInput（不被覆盖）；候选过期（rollback 后返回）stale；连续压缩 3 次（无摘要的摘要）；超长输出；无效 JSON；模型切换后预算再评估。
7. 恢复：每个状态组合的崩溃点；armed→unknown、prepared→failed_pre_send；executing read-only→aborted / others→unknown；open batch 全 terminal 自动封口；重复 RecoverStore 幂等；恢复后 receipts/迟到响应只审计。
8. 重复/幂等：同 txnId 重复所有命令；不同 hash 冲突；重复 Complete/RecordToolResult/RecordCompactionOutput；重复 Resolve。
9. 多会话隔离：两个会话各自 store、各自 actor、相同 clientMessageId/txnId 互不影响；打开 A 不影响 B；切换后恢复。
10. GC：根闭包/候选运行根/未决 unknown/open batch/accepted 输入保护；删除不可达 payload 写 gc_run；被引用对象不删；外部文件 pending_delete→deleted；崩溃在 unlink 前后重试；孤儿文件清理；删除后引用校验失败即测失败。
11. 隐私擦除流程（host/catalog mock）：deleting 状态下崩溃续作；密钥销毁后重开失败；墓碑阻止恢复旧备份；未验证加密能力时禁止宣称完成。

---

## 3. L2 故障注入与崩溃恢复

### 3.1 注入点（每个写事务）

- 每条 `sqlOps` 执行前/后抛错；事务 rollback；commit 前崩溃；commit 已执行但 API 返回错误/超时（模拟 CommitUnknown）；commit 后、内存视图应用前崩溃；effect 派发前/后崩溃；`txn_ledger` 写入后其他行之前/之后；INSERT/UPDATE 约束失败；CAS 0 行；SQLITE_BUSY/FULL；磁盘满（payload/blob 写失败）；external 文件写成功后事务失败（孤儿）；external 文件被删除后读取。
- 恢复中途崩溃（RecoverStore 事务内 rollback；writer_epoch 递增后崩溃再启动）。
- 测试框架：每个故障点 = 一个子进程 kill 或 adapter hook 抛错；随后重开 DB 运行 RecoverStore 并运行 `checkInvariants`；验证：无半提交、无数据损坏、已提交事实保留（宿主 SQLite 语义范围）、未提交不生效、不自动重发/执行、恢复幂等（第二次 RecoverStore actions 为空且 digest 不变）。
- CommitUnknown 裁决测试：提交真实成功后注入返回错误 → actor 冻结→重开→按 txn_ledger payloadHash 找到→视作已提交→不重复执行业务命令；构造 ledger 缺失/不一致/损坏场景→只读告警，不覆盖、不重建。
- 故障后继续运行若干命令，再崩溃/恢复，重复 5 次；数据与不变量一致。

### 3.2 外部一致性

- 模拟工具副作用：stub 记录“调用次数”；断言：executing intent commit 前不调用；crash 后 unknown 不自动重调；Resolve 后只由明确命令继续；late result 不改历史。
- 模拟模型请求：stub transport 记录“发送次数”；断言：未 armed 不发送；armed 后 crash 恢复 unknown 且不自动重发；retry_consent 必须由用户命令触发新 attempt。
- 数据库与外部文件两存储：blob 先写后引用；事务失败孤儿不被引用且可清理；引用后文件丢失触发只读/证据缺失而非静默缺失。

---

## 4. L3 长程仿真与反事实成本

### 4.1 确定性模型桩

`ModelStub` 行为可配置（按种子/脚本）：
- normal：根据上下文生成简短 assistant/工具调用（可解析）；
- tool-heavy：多次并行/串行工具，大输出（>8k tokens，临界/超 256KiB）；
- hallucination：摘要输出真引用错结论、错误硬约束；
- invalidOutput：非法 JSON/缺字段/超长/模型自报 supported/删 base atom/引用不存在 quote；
- contradictory：与 WorkingState 矛盾的叙述；
- slow/fail：超时/HTTP 错误/上下文超限错误/Connection reset（unknown）；
- protocolSwitch：每 K 步切换 provider/model/protocol；
- userInterrupt：在特定命令边界注入 AcceptInput。
所有随机性由种子控制；token/usage 由 stub 根据请求估算/固定表返回，并可注入 usage 偏差（高估/低估）测试校准/安全余量。

### 4.2 场景

1. `short_no_compact`：<10 步不触发压缩，作为 no-op 基准。
2. `medium_60`：60 步、≥3 次压缩、2 次重启、1 次取消/重试。
3. `long_240_plus`：≥240 步（超过旧 WORK_MAX_STEPS=200）、≥10 次压缩、≥3 次重启、大工具输出、≥5 次插话、模型/协议切换、1 次回滚后续跑、1 次 unknown 裁决。验证目标/硬约束/决策/引用/产物/下一步 oracle。
4. `compaction_failure_storm`：连续摘要失败/无效输出→blocked→retry；验证历史/旧 manifest 不变、成本入账、不丢输入。
5. `tool_unknown_recovery`：工具 unknown 阻塞→用户裁决→封口→继续；错误/重复回执。
6. `delivery_unknown_rollback`：armed 后 unknown→回滚新 branch→仍阻塞→resolve retry/abandon→继续；验证旧 branch/新 branch 隔离。
7. `privacy_erase`：host 擦除流程（mock 加密 key）；验证 deleting 续作/墓碑/其他会话不受影响。
8. `gc_stress`：大量 payload/候选运行根/未决 unknown/归档 branch，GC 后不变量与接管/导出。
9. `budget_edge`：极大 user 输入（external payload）、极大工具输出、小窗口模型（触发多次顺序压缩）、摘要输入预算刚好超/不超。

### 4.3 反事实成本（design/25 §5）

- 对场景 2/3 跑 5 策略：no_compaction（超限时停止/报错）、deterministic_prune、faithful_summary、lossy_summary、working_state_budgeted；至少 5 个种子；输出每策略指标表。
- 能力 oracle（与成本独立）：
  - 结束时读取模型可见上下文 + WorkingState，验证：当前目标（用户原文/引用）、所有硬约束（原文/ref）、关键决策及原因引用、至少 N 个关键发现/证据（精确 quote 匹配）、产物路径、剩余步骤、下一步依赖、失败尝试被保留/正确 supersede；
  - oracle 使用已知注入的真值（测试生成时已知的目标/约束/发现），不看模型自报；
  - lossy_summary/错误候选必须使 oracle 失败（负对照）。
- 成本报告：prompt tokens（估算 + stub usage 双轨）、completion、cached、摘要调用次数/成本、总请求数、重试、压缩次数、压缩后平均/最大窗口、P50/P95/P99、budget miss rate、overBudgetRate、缓存前缀稳定率（连续请求 prefixFingerprint 相同占比）、信息保留 oracle 通过率、每任务净收益（design/25 公式）。
- 初始门槛（在真机/真实 provider 数据前作为宿主仿真门槛，可复审调整）：
  - 所有不变量 0 违反；所有负对照按预期失败；
  - long_240 在 ≥3 种子下 oracle 通过率 100%（working_state_budgeted）；lossy_summary oracle 显著失败（证明测试不是橡皮图章）；
  - working_state_budgeted 的累计 prompt tokens 显著低于 no_compaction（比如 ≥30% 节省，同时 oracle 不降）；摘要开销计入后净收益为正；若为负，记录并调整策略，不得宣称省钱；
  - overBudgetRate = 0（provider 硬超限次数 0）；预算漏判/超窗拒绝 0；
  - 缓存前缀稳定率高于 faithful_summary（若无缓存，该指标记 N/A，不虚构）。

---

## 5. L4 协议 golden（与内核解耦）

- 使用 `HistoryProjection` 固定样例（无 manifest/有 manifest/retained 截断/工具批/多协议切换）→ 三协议 `FinalEmission`：
  - 确定性字节序列（固定时间/无随机 ID）与 golden 文件比较；`emissionWireHash`/`emissionSemanticHash` 固定；
  - packet 作为合成 user 消息插入位置、同角色合并、Anthropic tool_result 提升、Completions tool 对顺序、Responses reasoning item 邻接与 store:false/encrypted 字段缺省；
  - extraBody 白名单/受保护字段；非法 JSON 失败；callId 稳定映射；
  - reasoning binding：同协议/同前缀保留；跨协议/模型/压缩后默认 unbound 或按能力矩阵。
- 负对照：suffix 中要求工具对完整；若历史损坏悬空 calls → 投影报错/降级而不是重排正常历史；packet 被遗漏 → 测试失败。
- 这些测试不依赖 RDB；可与 L1 分开但共享投影纯函数源码。

---

## 6. L5 ArkTS/构建/真机门槛（不声称已完成）

1. `tools/build-check.ps1` 构建 HAP 通过；无新增权限需求检查；ArkTS 类型检查（现有 harness tsc 日志）。
2. RDB 适配器在目标 API 24/26 设备执行 `research/29` T01-T30 中与正确性相关项：进程强杀/掉电 commit 保留、未提交回滚、错误码映射、2s busy、4 事务对象、WAL 512MB/100 页、单行 2MB/8MB 字符串、foreign_keys/secure_delete、PRAGMA user_version+DDL-in-tx、备份/恢复/rekey、每会话加密 key 销毁、句柄回收恢复、SQLite 版本/WAL-reset bug 修复状态。
3. 性能基准：commit P50/P95/P99、每命令事务开销、240 步长任务端到端时长/耗电近似、WAL/DB 尺寸增长、ResultSet 泄漏检查；不达标时不得用关闭 synchronous/无限 WAL 掩盖。
4. 真实 provider 探测（非用户强制但需真实端点）：cached tokens 口径、context overflow 错误、幂等/重试安全、reasoning 跨协议可移植；无实测前默认保守策略。
5. 应用集成不中断验证：旧档只读/迁移幂等、UI 历史与内核投影一致、/compact 运行中可用、取消/重启行为。

---

## 7. 验收门槛（进入内核实现前的“已完成”定义）

必须同时满足：
1. design/22-26 通过至少两轮独立对抗复审，P0 问题清零或明确写入未解决并阻断相应实现；本文与设计间无未解释矛盾。
2. L0 向量与负对照全部通过；L1 随机序列 + 全部确定性场景通过；L2 每个断点故障注入/CommitUnknown/重复恢复通过；L3 长程/反事实产出真实日志与指标并达标（含负对照失败证据）；L4 三协议 golden 通过；所有测试可重复（固定种子/环境记录）。
3. 测试覆盖与不变量映射表（每条 INV-* 至少一个正例+一个反例测试）完整；mutation 抽查能杀死故意错误实现。
4. 性能/成本报告诚实标注“宿主模拟”与“真机待测”；不宣称 Codex 同级已完成，只报告可证明的宿主证据与剩余真机风险。
5. 具备可审计的测试产物：测试日志/JSON 指标/失败复现命令/种子，随 commit 保存（不依赖聊天记录）。

未满足任一条 → 继续设计/宿主模型迭代，不改 `entry/src/main/ets/` 内核。

---

## 8. 下一步实施顺序（宿主模型）

1. 按 design/23/24/25 冻结纯函数模块：`hash.ts`, `canonicalJson.ts`, `ids.ts`, `estimator.ts`, `safeCut.ts`, `workingState.ts`, `projection.ts`, `compactionValidator.ts`, `sql.ts`（SQL 文本生成常量）, `reduce/*.ts`（命令 reducer）。
2. Node 宿主：`node:sqlite` StoreAdapter + `mem` 故障 hook；`Kernel` actor/queue/txn_ledger/CommitUnknown 流程；`ModelStub`/`ClockStub`/`SeedIds`。
3. L0/L1 测试先跑；失败驱动修订设计/实现（把反例固化为回归）。
4. L2/L3/L4 补齐；产出报告与证据文件，提交工作树。
5. 通过门槛后再进入 ArkTS RDB 适配器与真实调用链接线（design/22 §19 迁移阶段）。

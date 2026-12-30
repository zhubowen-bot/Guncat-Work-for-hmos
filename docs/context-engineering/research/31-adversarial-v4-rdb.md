# 31 — 对抗审查：把 v4 上下文内核的权威存储从自建 Journal 改为 HarmonyOS RDB/SQLite 事务内核

时间：2026-12-30 UTC  
性质：独立对抗设计审查；只读研究与新建本文件，不改实现、不构建、不提交。  
审查对象：`design/13-coherent-v4-architecture.md`（下称 v4）及 `research/14–18、20、25、27`；  
被审查候选：用 HarmonyOS `relationalStore`（RDB，SQLite 内核）的 ACID 事务、WAL、唯一约束、查询与备份，整体替换 v4 的权威事实存储（数据帧 + 独立 CommitMarker + 链 + 段 + Merkle closure + 自写坏尾恢复）。  
证据提示：下文 RDB 平台事实来自官方文档摘要与开发者问答/技术贴（检索于 2026-12-30），标注为 A/B/C；未在目标真机上复验的部分不得当作已证实的持久性证明。

---

## 0. 结论先行

**总体裁决：可行但有条件（Conditionally Feasible）。** RDB/SQLite 可以删掉 v4 的**物理提交协议**（帧格式、CommitMarker、链、段滚动、坏尾扫描、Merkle 日志闭包页、自写 fsync 目录项证明），但不能删掉 v4 的**逻辑协议**（单写者定序、先落盘再产生外部副作用、投递未知、工具批次屏障、按 branch 的投递水位、WorkingMemory 支持性/可用性联动、保留授权、隐私语义、最终发射对象）。

上述逻辑协议在 v4 中多数不是“为了自建 Journal 才存在的补丁”，而是**任何存储引擎都必须满足的业务不变量**。RDB 只把“原子地写多行”和“按 txnId 查提交结果”变得便宜；它不会自动提供：effect 前的提交屏障、幂等重试、branch 隔离、根闭包、加密钥销毁、anti-rebuild、单写者语义、长读事务抑制、工具结果大对象外置。相反，RDB 的 `allowRebuild`、SQL `DELETE`、外键 cascade、单库单写连接、WAL 回收、加密为“每库一把密钥”、备份与迁移会引入 v4 里没有的**整库丢失/假擦除/全局阻塞**风险。

若下列先决条件 C1–C12 不能全部成立，则**不可行**，应保留 v4 Journal（或整库换方案），禁止“RDB 与 Journal 双权威双写”（v4 §14 已拒绝双写/混语义）。若只完成 C1–C12 的一部分，不得宣称达到 v4 等价正确性。

### 0.1 先决条件（缺一即退回）

- **C1 单写者 actor + 租约隔离**：每个权威 RDB 只有唯一写者（应用级 writer actor / TaskPool 单任务），不依赖 `beginTransaction` 跨线程/跨进程；多 Ability/多进程只能经 IPC 把命令交给写者，或持租约只读；写者用持久化 lease + fencing epoch 认证。
- **C2 提交前无副作用**：UI accepted、发送模型请求、开始工具执行、安装 manifest、切换当前投影，均以“commit 结果已确认 Committed”为前置；`SamplingIntent` 之外必须有提交的 `SendArmed` 边界；回执前只能显示 pending。
- **C3 事务账本 + CAS**：每次写事务带 `txnId/payloadHash`，与业务行同事务写 `txn_ledger`；错误/超时/句柄失效一律按 `CommitUnknown` 查账本裁决，不盲重试；依赖状态用 SQL 条件/版本列 CAS，影响行数为 0 即拒绝。
- **C4 损坏不重建**：权威库 `allowRebuild=false`；14800011 等损坏进入只读并保留现场；备份恢复显式、可审计、恢复后对账；按会话/隐私域拆库以限制单库损坏的爆炸半径。
- **C5 大对象外置 + 短读**：工具结果/媒体/大文本不塞 RDB 单行（官方警示单条严格小于 2MB），外置 content-addressed blob；blob 先 durable 再被引用；所有 ResultSet 在 finally 关闭，不跨 await 持有；分页读取。
- **C6 根闭包与保留授权**：删除只能来自已提交 `RetentionManifest`（含根集合、闭包、显式 retired 集）；对象 ledger 状态机防“退役后又被引用”；外键 cascade / `INSERT OR REPLACE` / `NOT EXISTS` 扫描不是删除授权。
- **C7 关系模型不变量**：branch/lineage/epoch 显式入键；rollback、availability 降级、support 撤销必须在同一事务内级联；事实与裁决追加式保存，不原地 UPDATE 掉历史。
- **C8 加密与真实擦除**：权威库 `encrypt:true` + HUKS/Asset 托管密钥；明确 RDB 加密是**每 store**而非每会话/每行；选择性会话擦除用每会话库密钥或每域密钥的 crypto-erasure，诚实文案；覆盖 WAL/SHM/备份。
- **C9 冻结/杀进程恢复**：每次 actor 启动或从后台恢复，重建 RdbStore 句柄、抢占 lease 新 epoch、作废旧 execution，并把 `SendArmed`/工具 intent 无回执按未知裁决；禁止恢复时自动发送/执行。
- **C10 配额与只读**：配额计入 DB+WAL+SHM+blob+备份；WAL 膨胀/14800047/长读阻塞 checkpoint 视为存储压力→只读；不靠关闭 synchronous 或无限调大 WAL 掩盖泄漏；保留恢复根。
- **C11 演进**：显式 schema/app 版本，未知更高版本只读；迁移幂等、有备份、有校验、不开自动 rebuild；禁止新旧语义混跑。
- **C12 成本实测**：目标真机测 commit P50/P95/P99、WAL 增长、事务大小、240+ 步/10 次压缩/多次重启下的预算；未测不得宣称“每状态转移一事务”可接受。

### 0.2 最小数据模型要求（不是完整 schema，是反例成立的必要骨架）

1. `txn_ledger(txn_id PK, kind, payload_hash, commit_seq UNIQUE, actor_epoch, created_at)`；与所有业务效果同一 SQLite 事务插入。**提交成功**可被同库重开后的账本查询证明；`txn_id` 存在但 `payload_hash` 不同 = 冲突，进入只读/告警。绝不以“回调没回来”当作失败。
2. **追加式事实表**（`input_accepted`、`history_envelope`、`sampling_attempt`、`tool_call`、`tool_intent`、`tool_completed`、`tool_batch_sealed`、`delivery_coverage`、`replacement_manifest`、`rollback_applied`、`evidence`、`claim`、`support_verdict`、`retention_manifest`、`erase_manifest`、`audit_gap` 等）带 `commit_seq`、`branch_id/lineage_id` 或全局 ID；当前状态表是由事实派生的投影，在同一事务里同步更新并带 `state_version`，不是唯一历史。
3. **外部效果表**：`sampling_attempt(request_id, attempt_id, state, armed_commit_seq, ...)`，状态至少 `intent_committed → send_armed → response_committed | failed_before_send | delivery_unknown | cancelled_unknown`；`tool_call` 同样区分 `call_committed → intent_committed → running → completed_received → history_result_appended`。
4. **对象 ledger**：`object(id, kind, state ACTIVE|RETIRED|DELETING|DELETED, commit_seq)`；新引用只能指向 `ACTIVE` 对象，删除器对 `RETIRED→DELETING` 做 CAS 后再 unlink 外置 blob；`blob_alloc(alloc_id, state, expires)` 是运行根。
5. **写事务不能跨外呼**：网络/工具/文件 unlink/大 JSON 序列化都在 SQL 事务外；事务只做短小 SQL 与确定性 reducer 结果落库。大事务要拆分或转为“先短读算闭包，再 CAS 写清单”，不得让压缩/GC 长时间占用唯一写连接。

### 0.3 推荐形态：同步 reducer 不再是“独立于提交的乐观状态机”

v4 的“每会话同步无 await reducer + reducer 外 I/O + 异步 commit 后再 apply”在 RDB 下必须收紧为**单写者 actor 闭环**：

```text
writer actor loop:
  batch = 队列中最多 N 条命令（可合并，受字节/时间上限）
  working = cloneCommittedState()                 // 只含已确认提交状态
  for cmd in batch:                               // 全部同步，无 await
      assert cmd.preconditions(working)
      working' = reduce(working, cmd)
  begin SQLite txn (createTransaction/单写连接)
      assert CAS(state_version, epochs, branch, run, input_revision...)
      apply all row effects + insert txn_ledger rows (分配 commit_seq)
      commit (await)                              // 同步 reducer 之后才等待
  if Committed:
      publish working' 为 committed snapshot；回执调用方；才调度外部 effect
  if Failed (确定未提交):
      丢弃 working'；不产生任何外部副作用；调用方得到确定失败/可重试语义
  if Unknown:
      冻结新写、新发送、新工具、GC；查 txn_ledger 或只读等待人工
```

“等待 commit 期间新命令到来”的正确做法不是把命令先应用到 live 状态，而是**排队**；队列满则背压。若业务要求低延迟，可把多条独立命令合批成一个 SQLite 事务（R-INV-04），但绝不能把“尚未提交的回执”当 accepted，也不能让后续命令的 reducer 依据未提交的 `working` 决定不可逆动作。v4 中“线性化点是 SealedTxn 入队”的表述，在 RDB 下改为：**线性化点是 reducer 在写者 actor 批次内完成裁决并进入同一提交事务；提交结果是外部可见/副作用的唯一依据**。

### 0.4 RDB 平台事实底稿（决定风险边界）

| 编号 | 事实 | 证据等级 | 对设计/反例的意义 |
|---|---|---|---|
| P1 | `beginTransaction` 不支持多进程或多线程；`createTransaction` 对象间隔离，但当前 RDB 同一时刻只支持一个写事务，已有未释放写事务时创建 IMMEDIATE/EXCLUSIVE 返回 14800024 | A/B（官方 RdbStore/Transaction 文档、华为问答） | 不能把“DB 线程安全”当作可跨线程共享事务；必须单写者 actor/租约；事务对象不可跨 await/任务传递 |
| P2 | 官方 FAQ 与社区实测口径：约 4 读连接 + 1 写连接；并发写等待超时约 2 秒报 14800048（也可能 14800024/14800025）；长事务占住唯一写连接 | B | 单库里一个会话的长压缩/GC/导入事务会阻塞另一个会话的 send-armed/tool 回执提交，系统性放大未知窗口 |
| P3 | 单条数据记录须严格小于 2MB；大 TEXT 读取可抛 14800012；ResultSet 用完须 close，否则 fd/内存泄漏 | A/B（RdbStore 文档、华为博客） | 工具结果/大正文不能直接存行；v4 的 256KiB payload/blob 化纪律必须保留为行阈值，且行上限更硬 |
| P4 | 长时间打开读事务或未关闭 ResultSet 会阻止 WAL 回收；WAL 超过默认上限报 14800047 | A/B（官方 FAQ、社区） | 查询泄漏与“边读边等模型”会使全库写失败；WAL 必须计入配额，读必须短命分页 |
| P5 | getRdbStore 报 14800011 表示数据库损坏；有备份用备份恢复，无备份只能删除重建；`allowRebuild:true` 会在损坏时自动删库重建；自动备份仅系统应用，三方应用需手动 backup/restore | A/B（官方备份恢复指南、华为问答） | 权威内存绝不能开 allowRebuild；单库损坏=全库不可用，需拆库/备份/只读保留现场 |
| P6 | RDB 支持 StoreConfig `encrypt:true` + `CryptoParam`（AES-256-GCM/CBC、KDF、HMAC、页大小）；官方提醒不要把 key 硬编码 | A（官方 RdbStore 文档） | 加密是每 store 配置，不是每行/每会话；密钥丢失=全库不可读；需 HUKS/Asset 托管与密钥版本 |
| P7 | RdbStore 句柄随进程/Ability 回收失效；后台被回收后再用旧引用会抛 14800014/14800015/14800011；同进程同配置多次 getRdbStore 返回同一对象 | B | 后台冻结/被杀后必须重建句柄、重新恢复；不能依赖跨进程/跨 Ability 的 RdbStore 缓存或“进程常驻” |
| P8 | RDB 默认 WAL、FULL 同步（社区口径，需真机复验）；`synchronous=OFF/NORMAL` 不应为性能打开 | B/C | 提交=一次 WAL 同步，逐事件一事务的延迟/耗电必须实测；提交错误语义与电源故障需真机注入验证 |
| P9 | HarmonyOS 文件接口有 fsync/fdatasync，但未找到显式目录 fsync；SQLite 自身如何在其上实现 WAL/目录持久性尚未在目标设备证明 | v4 research/27 | 不能仅凭“用了 SQLite”宣称 D3 断电安全；需要真机断电/杀进程证据 |
| P10 | RDB/SQLite 不提供网络或文件副产品的事务性；blob 文件、WAL、备份、临时文件均独立于 SQL 事务 | A（SQLite/RDB 通用语义）+ 设计推导 | 双存储原子性只能靠“先 blob durable + DB 引用 + 运行根/ledger”；删除只能靠 manifest + ledger + 外部回收 |

> 注：P1–P9 的外部网页只作为风险取证与测试项来源，不是实现依据。落地前必须在目标 API 版本/真机把 C4/C8/C10/C12 的对应项做成可复现实验；不得从社区口径推断更宽能力。

---

## 1. 场景反例与硬规则

每条反例统一按：**前置状态序列 → 触发 → v4 旧协议结果 → RDB 裸方案（不补规则）会错在哪 → 必须硬规则**。P0 = 会造成数据丢失、重复外部副作用、错误可见状态或隐私/审计失效；P1 = 会在长程/并发/移动端条件下放大为 P0 或使成本/可用性不可接受。

### 1.1 同步 reducer × 异步 RDB 事务

#### R-1.1 [P0] 在 commit 回执前让外部世界看见/发送
- **前置**：`InputAccepted`/`SamplingIntent`/`ToolExecutionIntent` 已被 reducer 决定，写者把它送进异步 DB 事务。
- **触发**：事务尚未返回提交结果时，UI 显示 accepted 或模型请求已发出/工具已启动；此时事务失败、回滚或进程被杀。
- **v4 旧协议**：数据帧+CommitMarker 必须完整成为持久前缀后才允许 `Committed` 回执；在线路径只在回执后 apply；请求发送前 `SamplingIntent` 必须已提交（`research/17 §6.3、§11.2`；`design/13 §11.1`）。v4 的协议结果：未提交的输入不显示 accepted、不数组历史、不发请求、不启动工具。
- **RDB 裸方案**：把 `await store.commit()` 当成普通异步调用，先乐观更新内存/UI 或先发 HTTP/先执行 shell；commit 失败/被杀后，世界已经发生副作用，DB 却没有记录。
- **硬规则**：`R-INV-01`（durable-before-effect）；`R-INV-02` 的 commit 回执门；`R-INV-03` 只从 committed snapshot 取投影。UI 在 `committed` 前只能显示“待确认”；在 commit 回执前禁止启动任何可能产生外部副作用的动作。

#### R-1.2 [P0] commit 报错但实际已提交（CommitUnknown）：盲重试制造重复
- **前置**：写事务已经执行 `COMMIT`（或已把 WAL 刷到持久层），RDB 包装层返回错误（如连接失效、超时、句柄被回收、锁定/磁盘/关闭错误），或进程在 commit 返回前死掉。
- **触发**：调用方把异常当“未提交”，用新 `txnId` 重跑同一业务命令（例如重新接受输入、再次发请求、再次执行非幂等工具、再次生成摘要安装）。
- **v4 旧协议**：写/fsync 错误一律进入 `CommitUnknown`：只靠日志恢复裁决；禁止复用 `txnId` 重试；禁止直接回滚 live；停止新 seq、发送、GC/截断；`research/17 §11.3` 扫描出合法 CommitMarker 则补 apply，无则 Aborted；裁决前相关对象为运行根。v4 结果：不会重复提交；用户最多等待恢复裁决。
- **RDB 裸方案**：没有自写日志扫描替代物，于是凭异常做“失败→重试”。但 SQLite 事务是原子的，重开库后要么全有要么全无；错误本身不能证明“未提交”。若重试使用新 `txnId` 而无全局幂等键，已提交的第一次与第二次会同时存在（重复输入、重复计费、重复工具副作用）；若复用旧 `txnId` 但内容不同，账本冲突被忽略会静默覆盖。
- **硬规则**：`R-INV-02`（txn_ledger + 冻结 + 不盲重试）；`R-INV-03` 的 CAS；业务层唯一约束（`request_id`、`call_id`、`input_id`、`replacement_id` 等）与同一事务写账本。**注意**：仅靠“再查一下这行在不在”不够——必须由账本行（与效果同事务）证明；若 RDB 自身因 `allowRebuild` 重建导致账本消失，则无法裁决，必须 `allowRebuild=false`（`R-INV-28`）。

#### R-1.3 [P0] 回执丢失/回调乱序 + 内存缓存与 DB 提交视图不一致
- **前置**：事务 A 在实际 DB 已提交，但 ack 回调延迟、丢失，或 A、B 的 completion 回调乱序到达；另一个只读缓存/UI 投影仍是旧状态。
- **触发**：reducer 用旧缓存接受 rollback/cancel/新采样；或按回调到达顺序 apply，导致 B 先于 A 成为可见状态；或崩溃后启动时没有回放/查询 DB 就用内存缓存。
- **v4 旧协议**：`Committed` 优先于 `Installed` 缓存；恢复从日志/快照重建 committed 状态；UI 顺序按 `txnOrder/commitSeq`，不按回执到达顺序（`design/13 §6.4`，`research/17 §8.2`）。v4 结果：乱序回调不改变事实顺序；缓存只作派生。
- **RDB 裸方案**：把 `RdbStore` 查询结果/页面内存状态当权威；按 `await` 返回顺序改当前状态；a 成功但 ack 丢失后重新打开页面看不到已提交事实，用户重试导致重复；或回调乱序让 rollback 覆盖较新的采样意图。
- **硬规则**：`R-INV-03`（唯一权威是 committed 行 + `commit_seq`；每事务的 `state_version` 单调；apply/投影按 `commit_seq` 排序；启动必须从 DB 重建，不以缓存为起点）；`R-INV-02`（未知时先读账本再决定）；`R-INV-06`（多表读在一致快照内）。

#### R-1.4 [P0] 等 commit 期间新命令进入：用未提交状态做破坏性裁决
- **前置**：采样请求 S 的 `SamplingIntent` 已进入写者队列/事务在途；随后用户发出 `Rollback`（或 `CancelRun`、模型切换、`/compact` 安装），另一次 commit 尚未返回。
- **触发**：reducer 在 S 提交结果未知时，依据“S 可能已发”或“S 尚未存在”的乐观缓存直接执行 rollback/新采样；或把两条命令拆成两个并行事务（一个写 intent、一个写 rollback），顺序由线程调度决定。
- **v4 旧协议**：每会话同步单写者 sequencer 给事务定序；完成命令在同步 reducer 重新校验 `conversationId/runId/executionId/runGeneration/inputRevision/resetVersion`；破坏性动作同事务推进 revision、失效旧 execution、取消回调、隔离旧 mailbox。v4 结果：两条命令有唯一线性化顺序；若 rollback 先提交，S 的 intent 事务被作废、不发；若 S 先提交，rollback 看到已提交 S 但不清除其 `DeliveryUnknown`。
- **RDB 裸方案**：把 `beginTransaction`/commit 的 Promise 与 reducer 并发；S 已发但 rollback 先写入并清掉内存中的 S；或 rollback 已提交但 S 的旧事务晚到提交，把已回滚 branch 的 intent 插回当前视图；或两个线程各自 `beginTransaction` 触发 14800024/14800048。
- **硬规则**：`R-INV-01` 与 `R-INV-03`；**不跨 await 做 reducer 决策**：写者 actor 一次只处理一个已提交状态（或一个原子合批）；依赖状态的条件用 SQL CAS（`WHERE rollback_epoch=:base AND input_revision=:base ...`，影响行数 0 即回滚整个事务）；外部发送只能在 S 的 `send_armed` 提交后调用；若 rollback 先提交，S 在 send 前的 CAS 失败必须**不发送**。`R-INV-26` 的 actor/lease 约束。

#### R-1.5 [P0] 长事务/唯一写连接让关键回执提交被阻塞，放大未知窗口
- **前置**：一次后台压缩安装、GC closure 计算、迁移或大结果写入开启长 SQLite 事务并执行重计算（await 模型摘要、遍历大结果、写大量 blob 引用）；同时工具完成/模型响应/SendArmed 排队。
- **触发**：工具执行完成 -> 回执事务在队列后等待数秒；期间进程被杀。或另一个会话/Ability 的写请求 2 秒等不到写连接，报 14800048/14800024，被误当业务失败重试。
- **v4 旧协议**：压缩候选锁外准备、单租约提交；普通 append 不因候选生成阻塞；sequencer 队列满背压而不丢帧；`MAX_TXN_BYTES` 1MiB 限制单事务；恢复状态机明确 CommitUnknown 期间停止新写。v4 结果：大压缩不在 sequencer 写关键路径上长时间占锁（候选在锁外准备），工具回执可独立尽快提交。
- **RDB 裸方案**：在唯一写连接上跑长事务或 async 任务；长读/长写把 14800048 暴露给上层，重试逻辑又重复写；工具回执丢失窗口从毫秒扩大到秒级，TouOutcomeUnknown 概率大增。
- **硬规则**：`R-INV-04`（大事务拆分；关键 effect-gating 写优先；禁止在 SQL 事务内 await 模型/工具/网络/文件删除）；`R-INV-06`；`R-INV-26`（并发写报错按“未裁决/重开读状态后重试”而非业务失败）；`R-INV-16`（大结果 blob 外置避免长写）。若单库多会话共享导致阻塞不可接受，必须拆库（见 R-7.4）。

#### R-1.6 [P1] reducer 的纯同步假设被打破：事务 API 本身跨线程/异步
- **前置**：开发者把 `beginTransaction()` 放在 reducer 入口，后面 `await` 很多查询/序列化/网络；或把 `Transaction` 对象存进全局供其他 Task 使用。
- **触发**：另一线程写入同一 RDB、或异步期间被系统冻结、或事务对象被跨任务调用；14800024/14800048/14800014；或非事务连接写入落在事务之外，出现“部分成功”。
- **v4 旧协议**：reducer 保证无 await；I/O effect 只接收不可变 SealedTxn，不能修改字节或补序号；单 writer。
- **RDB 裸方案**：把“启动事务”当同步锁；`await` 期间其他代码直接 `store.insert`（自动提交）绕过事务，产生不可回滚的部分状态；恢复时查不到统一账本。
- **硬规则**：`R-INV-26`（所有 SQL 访问经 writer actor；事务对象创建后只在本任务、只做短 SQL、提交前不 await 非 SQL 工作；读连接禁止写；任何 `getRdbStore`/`RdbStore` 不跨任务/进程共享）；`R-INV-01`。事务对象租借要像数据库连接一样受严格 RAII 管理，异常路径必须 rollback/close。

### 1.2 压缩候选生成、新输入、工具结果、取消、模型切换与安装 CAS

#### R-2.1 [P0] 旧候选晚到覆盖新替换 / 回滚后的历史
- **前置**：候选 C 在 base `H=100`、branch A 上生成；生成期间用户 rollback 到 50（`rollbackEpoch+1`），或已有较新 replacement R2 安装，或用户继续 append 到 120。
- **触发**：C 的摘要模型晚返回；安装代码执行 `INSERT OR REPLACE INTO current_manifest(...)`（或只校验“前缀行还在 DB”）。
- **v4 旧协议**：manifest 安装绑定 `baseHistoryVersion/baseAppendSeq/baseChainHash/coveredThrough`；破坏性动作推进 epoch 并作废旧候选；旧候选 `baseChainHash` 与当前链头不匹配即拒绝；保留“Committed 优先于 Installed”。v4 结果：rollback 后旧候选作废；旧候选不能只凭“前缀文本还在审计日志里”复活已移除内容。
- **RDB 裸方案**：SQLite 里被 rollback 的旧行可能还在库中供审计，`coveredThrough` 仅按历史行存在性校验会误判“前缀仍有效”；晚到 C 安装成当前 manifest，投影把已回滚内容重新作为摘要展示，甚至覆盖 R2 的 WorkingMemory 快照。`INSERT OR REPLACE` 还会删旧行并可能触发 cascade（`R-INV-25`）。
- **硬规则**：`R-INV-07`（候选以单一 committed 视图生成并绑定 base 元组）；`R-INV-08`（安装事务 CAS：branch/lineage、`projectionEpoch`、`rollbackEpoch`、`inputRevision`、当前 replacement generation、covered 前缀的内容 hash/identity、无阻断屏障；任一不符 → 拒绝/重算；禁止 REPLACE 当前 manifest）；`R-INV-09`（已安装前缀不可原地修改）。

#### R-2.2 [P0] 生成期间新 accepted 硬约束 / 未物化输入被旧 WorkingMemory 快照吞掉
- **前置**：候选 C 捕获 base=100 的 WorkingMemory；生成期间用户发来硬约束 U（inputId=u1，accepted 但未物化），或 pending directive 存在。C 的 WorkingMemory 快照不含 U。
- **触发**：C 安装成功，当前投影使用 manifest 内的 WM 快照作为全部工作状态；suffix 不含 u1（未物化），且 `pendingDirectives` 没有从 mailbox 当前状态重新注入。
- **v4 旧协议**：`design/13 §4.2`：accepted-but-unmaterialized 的事实必须进入 WorkingMemory 的 `acceptedInputs/pendingDirectives`；每次 request projection 必须带 pending directive 或显式阻塞；预算不足禁止安装把硬约束排除在外的 replacement。v4 结果：U 即使未物化也不会丢；压缩不吞插话。
- **RDB 裸方案**：把“压缩的 WM 快照”当唯一工作状态，或安装时只校验历史前缀未变（普通 append 不失效）却忘了 pending 输入；U 不在摘要里也不在 suffix，模型永远看不到硬约束。
- **硬规则**：`R-INV-08` 的一部分：安装事务必须把“截至安装时仍 accepted 且未被覆盖的输入/指令”显式并入 candidate 的 WM 快照或当前投影的独立 `pending_directive` 表，并校验预算与硬约束闭包；否则拒绝安装并重算。投影必须按 `inputId` 对 manifest 与 live mailbox 去重合并，不能只信 manifest。`R-INV-20` 的 accepted 运行根。

#### R-2.3 [P0/P1] 候选生成读取跨多个查询/长读事务：拿到撕裂快照或阻塞 WAL 回收
- **前置**：候选需要读 history、mailbox、WorkingMemory、replacement、budget、tool batch 多个表。
- **触发**：分多次 `query()` 读取，两次之间工具完成/rollback/append 提交；或为了“一致性”把读事务一直开到摘要模型返回。
- **v4 旧协议**：zoned safeCut 在 sequencer 同步屏障取 committed 状态，候选构造使用该不可变边界；扫描/生成期间普通 append 不使候选失效，破坏性动作才作废（`design/13 §6/§8`）。v4 结果：候选输入一致且不长期占写者；最终安装仍以 CAS 兜底。
- **RDB 裸方案**：(a) 不用读事务/快照，拼出不存在的混合前缀（例如 history 在 rollback 前、WM 在 rollback 后）；(b) 用单个超长读事务保一致，导致 WAL 不能 checkpoint、WAL 膨胀报 14800047，全库写失败/耗电。
- **硬规则**：`R-INV-05`（多表读要么在一条短读事务/单 SQL 快照完成并复制出纯对象后立刻 close，要么按 `base_commit_seq` 读版本化行；绝不跨模型/工具 await 持有读事务或 ResultSet；分页 keyset，不 OFFSET 大偏移）；`R-INV-07`（候选的 base 元组与快照 hash 固化）。

#### R-2.4 [P1] 模型/协议/tool schema 切换后安装旧候选，reasoning/预算语义错位
- **前置**：候选 C 使用模型 M1、协议 P1、工具 registry T1 生成；生成期间用户在 UI 切换 M2/P2（或 provider/endpoint/base URL）。
- **触发**：C 安装，摘要/WorkingMemory 按 M1/P1 的 token/协议形状或 reasoning 绑定生成，投影按 M2/P2 组装；或摘要内引用的 reasoning 绑定/encrypted 内容被错误携带；或预算按旧模型口径。
- **v4 旧协议**：破坏性动作推进 `projectionEpoch` 并作废旧候选；压缩替换前缀后重算受影响 assistant 的 `ReasoningBinding`，不能重算则 `unbound`；协议/endpoint 变化默认 `unbound`；`design/13 §6.4、§12.4`。v4 结果：旧候选失效或必须显式重绑定/降级，不把旧 reasoning 当新协议可用。
- **RDB 裸方案**：manifest 只记历史版本；模型切换只改一个 `settings` 行，不推进压缩 epoch；旧候选照常安装，且沿用旧 reasoning/签名（安全/兼容风险）。
- **硬规则**：`R-INV-07/08` 的 guard 必须包含 `model/provider/protocol/endpointClass/toolRegistryHash/canonicalizationVersion` 与摘要模型标识；任何相关变化使候选失效或进入需重算/重绑定分支；协议/endpoint 变化默认 `unbound`（v4 §12.4 保留）。

#### R-2.5 [P1] 候选覆盖前缀被 GC/擦除/回滚原地修改或删除
- **前置**：C 的 `coveredThrough=100` 固化；生成期间 GC 把某段历史行按“当前 manifest 未引用”回收，或隐私擦除重写 evidence 行，或 rollback 把 80-100 行标为旧 branch。
- **触发**：安装 C 后投影找不到 `prefixRefs`；或摘要引用已 erased 的 evidence 仍显示 supported；或 suffix 从 100 开始而真实历史 80-100 已回滚。
- **v4 旧协议**：manifest 仅写 manifest，真实历史 append 事务独立；safeCut 不跨越 open batch/DeliveryUnknown/提交事务；GC 清单保护所有 root（含候选生成中的安全前缀若为运行根）；`design/13 §6.1、§10`。v4 结果：活跃候选的前缀引用在生成/安装期间是运行根，不可被 GC；安装用前缀引用校验，不一致则拒绝。
- **RDB 裸方案**：候选生成没有登记运行根，GC 只按当前表引用，删掉候选依赖的 blob/历史行；安装失败时又回退到旧 manifest（已被删）→ 数据丢失。
- **硬规则**：`R-INV-07/09`（候选期间以 lease/operational root 固定 `base_commit_seq` 与前缀 blob；安装事务再校验 prefix 身份/hash）；`R-INV-17/18`（候选生成中的前缀、WM 快照、blob 属于运行根，GC 的 manifest 必须把它们算入或拒绝并发 GC；候选作废后才释放）；`R-INV-21`（GC 失败/预算耗尽不得牺牲恢复根）。

### 1.3 DeliveryUnknown：Intent 落盘、发送、崩溃、晚到/重复响应、rollback

#### R-3.1 [P0] RDB 提交成功但“发送前”崩溃：永不重发？必须用 SendArmed 切分
- **前置**：`SamplingIntent`（含 requestId/attemptId/coverage/projection hash）与 `InputMaterialized` 已在事务 T1 提交成功；进程准备发送但尚未调用网络接口。
- **触发**：崩溃/被系统冻结后被杀。恢复时看到 T1 committed，但没有任何“已开始发送”的记录。系统如何区分“还没发”和“已经发但响应前崩溃”？
- **v4 旧协议**：`design/13 §11.1` 说“只构造请求、没有开始发送，不进入 DeliveryUnknown；这种请求可以安全重发；开始发送后、响应未记录且进程崩溃，恢复为 DeliveryUnknown”。但 v4 只在 `SamplingIntent` 里有 `sendStartedAt?`，且明确“发送前必须已提交”；**如果 `sendStartedAt` 是发送后才写的单独事务，崩溃窗口在“已发”与“无记录”之间；如果先写“已开始”再发，则崩溃在“已写已开始”与“实际未发”之间。** 所以 v4 原文也没有给出可观测的原子判据；任何实现按“没看到 sendStartedAt 就重发”都有重复投递风险，按“看到 intent 就算 unknown”则会把大量未发请求误判。
- **RDB 裸方案**：把 T1 的 commit 成功当作“发送已经开始”，或只在网络请求返回后写结果；崩溃后从 `Intent` 行推断“没记录响应=可能发了=unknown”，导致**发前崩溃也永不重发、用户被永久阻塞**；或更危险地，认为 `armed` 为空就自动重发，而实际在 arm 后、写记录前已发。
- **硬规则**：`R-INV-11`（**Sent-armed 边界**）：在 T1 提交后、调用任何网络发送接口前，必须再提交一个 `SendArmed{attemptId, armedCommitSeq, emissionHash}` 事务（可与 T1 是否合并取决于协议，但必须在发起 send 前已 durable）；发送前检查 commit 成功。定义三种恢复：
  1. 无 `SendArmed` 提交 → 请求**从未被授权发出**，可安全重建并发送（新 attempt 或同 attempt 重试，不推进水位）；
  2. 有 `SendArmed` 但无响应/失败前证据 → **一律 `DeliveryUnknown`**，禁止自动重发；包括“armed 后进程在真正 send 前就死了”的情况——本地无法证明未发；
  3. `FailedBeforeSend` 只有在严格早于任何可能产生远端副作用的调用（例如本地预检/DNS 前参数错误）且已提交该事实时才成立。
  - 结论：**RDB 提交成功但发送前崩溃，若已经 committed `SendArmed`，本地无法与“已发”区分，必须按 DeliveryUnknown 保守处理、不得自动重发；只有未 armed 才能安全重发。** 要缩小这个假 unknown，只能依赖 provider 的幂等键/可查询能力或外部证据（`R-INV-12`），不能靠猜。
- **补充**：`SamplingIntent` 必须记录 `finalEmissionHash/projectionHash/usageRequestFingerprint` 与实际发送字节绑定；`SendArmed` 后若最终字节与 Intent 不符，不得发送（R-INV-31 的最终发射指纹保留）。

#### R-3.2 [P0] 先发送后补 Intent：崩溃留下无主请求
- **前置**：为了降低延迟，先调用模型/工具再异步写 `SamplingIntent`/`ToolExecutionIntent`；或把 intent 与发送放在同一 `await` 链里但未等 commit 回执。
- **触发**：请求已发出（可能已计费/已执行外部副作用），进程在 intent 事务提交前被杀；或 intent 事务 commit 报错被当作失败后重发。
- **v4 旧协议**：发送前必须已持久化 `SamplingIntent`；工具执行前必须持久化 `ToolExecutionIntent`；Intent 未提交不得发送/执行。v4 结果：崩溃只留下“未发”的可能性，恢复可安全重发（未 armed）或按 unknown（已 armed）。
- **RDB 裸方案**：DB 写慢（WAL/FULL/写连接排队）被当成可以异步后补；崩溃后 intent 缺失，恢复认为从未发送、自动重发，造成重复扣费/重复工具副作用，且无任何审计可解释。
- **硬规则**：`R-INV-01`、`R-INV-11`、`R-INV-14`；任何降低延迟的方案只能是“同事务/合批提交 intent 与 arm”，或“不产生外部副作用的预构造”，不能是“先做再记”。

#### R-3.3 [P0] 晚到响应/重复响应/旧 execution 响应污染新 branch 或重复推进水位
- **前置**：请求 R1 已发送并进入 `DeliveryUnknown`；用户 rollback 到旧轮次或切换到新 branch；旧请求的响应延迟到达；也可能同一响应被回调重放两次。
- **触发**：恢复/回调直接用 `INSERT` 写入 assistant 响应，更新当前 `sampled_through = sampled_through + 1`；或忽略 unique 冲突后重试/覆盖。
- **v4 旧协议**：`InputSampled` 带 `responseId/executionId/branchId/lineageId/projectionEpoch/usageRequestFingerprint`；旧 branch 响应不得推进新 branch；同一 requestId 响应重复记录必须幂等；`DeliveryUnknown` 不推进 sampledThrough；rollback 不改变任何 branch 的 sampledThrough；`design/13 §4.3、§11.2`。v4 结果：旧响应只按 run/execution/request 归属裁决（审计/旧 branch），新 branch 水位不被污染；重复响应无第二次效果。
- **RDB 裸方案**：`INSERT OR REPLACE` 按 request_id 覆盖；或 `UPDATE branch SET sampled_through = sampled_through + ?` 让重复回调/重放二次推进；或只有全局 `current_branch`，旧响应直接挂到当前视图；旧 execution 的响应把新 run 的回答变成旧 run 的回答。
- **硬规则**：`R-INV-12`（`(request_id, attempt_id)` / `response_id` 唯一；同 ID 同 `payload_hash` 幂等返回既有结果；同 ID 不同 hash 冲突隔离不覆盖；仅当 request 归属分支/lineage 与 execution 仍匹配时影响当前投影，否则只写审计；status 条件 CAS）；`R-INV-13`（水位由 committed coverage 行按连续前缀计算，`sampledThrough` 单调、每 branch 独立；禁止无幂等 `+=`）；`R-INV-24`（每行显式 branch/lineage）。

#### R-3.4 [P0] rollback 清除 DeliveryUnknown，或 rollback 与发送在途并发
- **前置**：R1 `SendArmed` 已提交、响应未到（可能已发）；用户 rollback；若 rollback 的查询按 `current_branch` 过滤未决请求，就“看”不到旧 branch 的 unknown；或 rollback 代码把旧 branch 行批量删除/标 inactive 并顺手清 unknown。
- **触发**：rollback 后立刻开新常规采样；旧请求的响应/副作用晚到；或 rollback 事务先删除了 intent 行，导致无法记录旧请求的 billing/审计。
- **v4 旧协议**：rollback 不得清除 `DeliveryUnknown`；必须独立 `ResolveDeliveryUnknown`；UI 同时展示“branch 已回退”和“旧请求投递未知”；`INV-X1` 存在未裁决 DeliveryUnknown/CancelledUnknown 时禁止任何常规采样，无论 tool batch 是否 sealed；`design/13 §5.4.1、§11.2`。v4 结果：unknown 仍阻塞采样，直到用户裁决/证据确认。
- **RDB 裸方案**：rollback 把旧 branch 的 `sampling_attempt` 设 hidden/deleted，CanSample 只查 `WHERE branch_id=current AND unresolved=1` → 返回可采样；重复请求/重复扣费。或者 rollback 与发送的 SQL 事务并行，顺序不定。
- **硬规则**：`R-INV-12`（未决 unknown 的阻塞查询不做 branch 过滤，或在 rollback 事务里显式保留为 conversation-level blocker）；`R-INV-23`（rollback 同事务保留/重定位投递事实，绝不清 unknown；只更新可见性）；`R-INV-04/03`（写者 actor 序列化 rollback 与 `SendArmed`：rollback 先提交则尚未 armed 的 sampling 事务 CAS 失败而不发；armed 先提交则 rollback 后 unknown 仍在）。`ResolveDeliveryUnknown` 本身是独立事务，旧 unknown 保留审计。

#### R-3.5 [P1] 重试 attempt 的覆盖集合与旧 unknown 交叉，水位“跨洞确认”
- **前置**：R1 覆盖输入 [1..10] 进入 unknown；用户选择 `retry_with_new_attempt`（R2 也覆盖 [1..10]）；或 `retry_with_same_idempotency_key`；R2 成功返回 usage，但 R1 的实际投递结果未知。
- **触发**：代码把 R2 的成功直接写入 `sampledThrough=10`，或把 R1、R2 的 coverage 并集直接推进水位，未区分两个 attempt；若 R1 实际已投递，模型/计费出现双份；`retry_with_same_idempotency_key` 在能力未证实时就调用。
- **v4 旧协议**：覆盖集合不得跨洞确认；原 unknown 保留审计；幂等能力矩阵只有 provider 明确支持且实测通过才允许同幂等键重试；`different attempt` 新 requestId/attemptId；`design/13 §11.3`，`research/16 §4.5–4.7`。v4 结果：重试成功只推进新 attempt 实际覆盖且连续前缀；旧 unknown 不因新成功被抹掉。
- **RDB 裸方案**：coverage 表没有 `(attempt_id, input_id)` 唯一键，或直接 `UPDATE` 一个全局水位标量；新成功把旧 unknown 的输入一并标 delivered，审计丢失；幂等键探测结果未版本化/未入账。
- **硬规则**：`R-INV-12/13`（coverage 以 attempt/response 为源追加；按 branch 的连续已覆盖前缀计算；unknown attempt 保留；同幂等键重试必须记录已版本化探测证据并把探测请求入账）；`R-INV-25`（不可覆盖审计事实）。

### 1.4 工具批次：执行意图、完成回执、封口、未知副作用、大结果、WAL/游标

#### R-4.1 [P0] 工具在 intent 提交前启动：崩溃后重复非幂等副作用
- **前置**：模型响应含 `C0(shell: rm/push)`、`C1`；assistant + calls 已提交；代码准备执行 C0，intent 事务在途（或放入队列等待长事务提交）。
- **触发**：工具已启动并产生外部副作用，进程被杀；恢复没看到 intent，按“call 已提交、intent 未提交”规则直接生成 aborted result，用户/后续流程重跑 C0；或把 intent 提交失败当 retry 重跑。
- **v4 旧协议**：每个 call 执行前写并提交 `ToolExecutionIntent`，含 `idempotency`（read_only/idempotent_write/non_idempotent/unknown_side_effect）与 inputHash；intent 已提交但无完成回执时，non_idempotent/unknown 进入 `ToolOutcomeUnknown` 禁止自动重跑（`research/15 §4.2、§8`）。v4 结果：不会误以为没执行；用户可见“结果未知”。
- **RDB 裸方案**：`intent` 与工具启动之间只有内存顺序、无 commit 门；崩溃窗口产生“外面已执行、库里没记录”的副作用。或长写事务阻塞 intent commit，工具执行器等不及先跑。
- **硬规则**：`R-INV-01`、`R-INV-14`（calls 先提交；intent 必须 committed 后才允许启动对应工具；intent commit 未知时禁止启动；按 intent 的幂等类别决定恢复；non_idempotent/unknown 无 receipt → `ToolOutcomeUnknown`，绝不自动重跑；read_only 可按策略同 inputHash 重跑但只产生一个历史 result）。`R-INV-04`（关键 intent 写不被压缩/GC 大事务无限阻塞）。

#### R-4.2 [P0] 完成顺序变成历史顺序；结果先于调用；重复/冲突回执
- **前置**：同一 batch 中 C0、C1 并发，C1 先完成；两个完成回执几乎同时到达；或重复 callback 重放；或 C1 的结果先于 calls 行落库。
- **触发**：把 `ToolExecutionCompleted` 直接 `INSERT INTO history_envelope` 并让查询按 `rowid/id/autoincrement` 排序；或并发事务同时写 result；或恢复时缺少 0..k-1 的 result 却先插入后序 result。
- **v4 旧协议**：完成回执尽快持久化但**不直接进入模型历史**；真实历史固定 `assistant -> call[0..n-1] -> result[0..n-1]`；result 只在封口时按 `callIds/callIndex` 追加；`ToolExecutionCompleted` 与历史 envelope 引用同一 result blob/hash；`research/15 §4.3–4.4、§6`。v4 结果：C1 先完成不改变历史顺序；崩溃恢复补齐/封口不重跑已完成工具。
- **RDB 裸方案**：`rowid` 按插入顺序，得到 `assistant -> C0 -> C1 -> R1 -> R0` 或 `C0,R0,C1,R1` 物理交错；用户插话插进调用/结果之间；同一完成回执重复插入造成两个 result；SQLite 唯一约束缺失或 `INSERT OR REPLACE` 覆盖；调用行未先提交导致悬空 result。
- **硬规则**：`R-INV-15`（`tool_call` 先于任何 result；完成回执表可乱序插入但 `UNIQUE(batch_id, call_id)`；历史 result 仅在封口事务按 `call_index` 顺序插入并分配显式 `history_seq`；查询按 `history_seq`/call_index，禁止依赖 rowid/autoincrement 表达模型历史顺序；重复回执同 hash 幂等，不同 hash 冲突隔离；封口要求每个 call 有 terminal（成功/失败/aborted 稳定 ID））；`R-INV-21`（稳定 aborted result ID 用 UUIDv5，不随机/不 Date.now）；`R-INV-25`（append-only，不用 REPLACE）。

#### R-4.3 [P0] 大工具结果 >2MB 单行限制 / WAL 膨胀 / ResultSet 泄漏
- **前置**：shell/搜索/网页抓取返回 5MB 文本或二进制；直接 `INSERT INTO tool_result(content TEXT)`；UI 或恢复流程 `getString` 读取并持有 ResultSet 等模型处理。
- **触发**：写入/读取 2.4MB 单行记录抛 14800012（记录须严格 <2MB）；多个 1MB 结果让 WAL/DB 膨胀；未 close 的 ResultSet 或长读事务阻止 WAL checkpoint，累计写报 14800047；进程被杀导致 db 文件/内存压力。
- **v4 旧协议**：`research/17 §8.4`：`MAX_RECORD_PAYLOAD_BYTES=256KiB`，超出必须 blob 化，禁止巨型 JSON 帧；`MAX_TXN_BYTES=1MiB`；结果内容只存一次，`ToolExecutionCompleted` 与历史 envelope 引用同一 result blob/hash；`research/14 §6.1` 要求 blob 先 durable、再提交引用。v4 结果：大结果不进入日志帧；事务/内存有界；崩溃只留下无引用 blob（可 GC），不会行坏或全库 WAL 爆炸。
- **RDB 裸方案**：把 RDB 当文件系统存大文本/二进制；若行失败就把工具标成功但内容缺失，或改存截断文本而声称完整；读取时泄漏 ResultSet 把写路径拖死。
- **硬规则**：`R-INV-16`（行内正文阈值远小于 2MB；工具结果/媒体/大文本写外置 content-addressed blob，行只存 ref/hash/size/短 preview；blob 先 fsync/rename + 运行根登记，再提交引用；引用后 blob 缺失→只读，不伪装成 omitted；二进制用文件而非 hex 塞 SQL）；`R-INV-05`（ResultSet finally close；分页读取；绝不跨 await 持有）；`R-INV-21`（WAL/DB 计入配额；14800047→关闭读游标、进入存储压力/只读，不单靠调大 WAL 上限）。`research/14` 的 blob 提交顺序与 session 级去重默认策略保留。

#### R-4.4 [P1] 完成回执被大事务/长读阻塞，扩大到 ToolOutcomeUnknown
- **前置**：后台压缩安装/GC 长写；同时某个 `non_idempotent` 工具已完成返回；回执写入排队，进程被杀或冻结。
- **触发**：恢复时 intent 已有、完成回执未提交；按 `ToolOutcomeUnknown` 处理（虽然工具其实成功），之后只能人工核对；更糟的是实现误把“intent 已有、无回执”当 read_only 重跑，造成重复副作用。
- **v4 旧协议**：完成结果必须各自尽快独立提交，不能等整批到齐；已提交完成回执的工具恢复不重复执行；`research/14 §12.2` 明确拒绝把批次全部结果塞进一个持久事务；“结果尽快提交”是 v4 核心。v4 结果：回执窗口小，且不会因压缩而被长锁。
- **RDB 裸方案**：`createTransaction` 单写连接被压缩/GC/import 占住；回执排在队列后；2s busy 超时后调用方放弃或重试（重复执行工具）；长事务期间被杀丢回执。
- **硬规则**：`R-INV-04`（effect-gating 的回执/意图优先；压缩/GC/迁移拆短事务；禁止在事务内跑模型/遍历大表；若闭包/安装需长时间，用“短读算 base + CAS 短写提交”）；`R-INV-14`（回执丢失按 intent 类别处理，非幂等不得自动重跑）；`R-INV-26`（busy/超时不是业务失败，不得触发重执行）。

#### R-4.5 [P1] 批次封口不完整/取消/恢复与晚到回执
- **前置**：C0 完成、C1 被取消；取消命令已提交；C1 晚到结果；或崩溃时只完成部分 intent。
- **触发**：封口时用 `missingCallIds` 非空但无 result；或取消后晚到完成回执被丢弃；或恢复重封口产生第二份 seal；或投影把 `C0 -> 用户插话 -> C1` 留给 UI 自行整理（v4 禁止投影重排真实历史修复）。
- **v4 旧协议**：取消不删除已提交结果；缺失 call 用稳定 `aborted` result 补齐再 seal；恢复发现未 seal 先补已提交结果，再为缺失 call 写 interrupted 结果，再 seal；`ToolBatchSealed` 必须最后提交；open batch 阻塞采样；`INV-X1/X2`；`research/15 §7–9`。v4 结果：每个 call 恰有一个结果、顺序稳定、ID 跨恢复一致；terminal 不等于可采样（还有 unknown 域）。
- **RDB 裸方案**：seal 行插入了但缺 result；`INSERT OR IGNORE` 吞掉冲突不校验 hash；晚到回执 `UPDATE result SET outcome=...` 改写已封口事实；seal 先插入，result 后补；`CanSample` 只查 `batch.state='sealed'` 而忘 `DeliveryUnknown`（除非用 v4 的合取 `INV-X1`）。
- **硬规则**：`R-INV-15`（seal 与全部 result 同事务或严格先后受 CAS 约束；seal 唯一 `batch_id`；结果 append-only，晚到只作审计/幂等匹配；恢复幂等）；`R-INV-12`（`INV-X1` 合取条件在查询中同时检查 DeliveryUnknown 与 open batch；`INV-X2` terminal 不推出 CanSample）；`R-INV-23`（取消/rollback 与 seal 在同一 writer 顺序下裁决，旧 execution 回执被 fence 拒绝）。

### 1.5 持久根、GC、配额、隐私擦除、备份

#### R-5.1 [P0] 用 FK cascade / `NOT EXISTS` / `INSERT OR REPLACE` 做 GC，删掉仍有根的共享对象
- **前置**：历史行、WorkingState 条目、旧 checkpoint/replacement、audit 投影、mailbox accepted 输入都引用同一 evidence/blob；可以回退的 branch 或 pending DeliveryUnknown 仍需要它。
- **触发**：GC 执行 `DELETE FROM history WHERE ...` 并依赖 `ON DELETE CASCADE` 删 evidence/blob；或 `DELETE FROM blobs WHERE id NOT IN (SELECT blob_id FROM current_projection)`；或安装新 manifest 用 `REPLACE` 替换旧行，触发级联删除。
- **v4 旧协议**：根不是“当前快照直接引用”；认证根/语义根/运行根求传递闭包；`RetentionManifest` 是删除授权唯一来源，必须与闭包不相交并显式列 `retired*`；未列出默认保留；外键/引用计数表不是根（`research/14 §1.6、§3、§4`）；`research/17 §14`。v4 结果：任何仍有旧 branch/checkpoint/audit/unknown 引用的对象不会被删；GC 失败就停。
- **RDB 裸方案**：外键只表达表间“存在性”，不表达“可由哪些根到达”；`CASCADE` 甚至把仍被其他根强引用的 evidence/claim 一起删掉；`NOT EXISTS current_projection` 忽略旧 checkpoint、branch、审计滞后、pending unknown；`REPLACE` 删除冲突行并 cascade，是静默数据丢失。
- **硬规则**：`R-INV-17`（从权威根集合求闭包；当前快照/表引用不是根；只用显式 retired 集授权；闭包 ⊥ retired；删除器 CAS 并复核引用；外键仅用于真正 owned 的子行并对共享/证据引用使用 `RESTRICT`；禁止 REPLACE 不可变行）；`R-INV-18`（未决 unknown/open batch/accepted/运行根保留）；`R-INV-21`（闭包不完/预算耗尽→不删，只读/存储压力）。

#### R-5.2 [P0] 把 SQL DELETE / VACUUM 当隐私擦除，忽略 WAL/SHM/空闲页/备份/密钥
- **前置**：用户要求删除整段会话或选择性擦除一段证据；RDB 为默认 `encrypt:false`，或仅有整库一把密钥；库内 WAL、SHM、手动 backup、临时文件/日志可能含原文。
- **触发**：执行 `DELETE FROM ... WHERE conv=...` + `VACUUM`，UI 宣称“已彻底删除”；或启用整库 `encrypt:true` 后只删某会话行并销毁记录，但同一密钥仍保护其他数据、旧 WAL/备份仍可恢复。
- **v4 旧协议**：选择性擦除建立不含原文的新日志代次、原子切换、清理全部派生副本、防复活 tombstone；默认隐私域是整个 conversation；`design/13 §10.8` 明确：Flash 上 unlink/覆写不等于取证级擦除；只有每隐私域独立数据密钥并把“销毁密钥+删除密文”作为完成条件才能升级承诺；“当前默认文案只能是应用命名空间内已知副本已删除……”。v4 结果：不会因为 SQL 删行就宣称擦除；会处理旧代次/备份/派生副本并诚实报告。
- **RDB 裸方案**：SQL DELETE 只释放页；VACUUM 可能重写主库但 WAL 仍在或备份未删；RDB 加密是每 store，整库 key 销毁会连其他会话一起不可读，无法当选择性擦除；`allowRebuild`/备份还原可能复活；只删一张表却留下 claim/quote/摘要/检索/审计副本。
- **硬规则**：`R-INV-20`（SQL DELETE 不是擦除；擦除必须先提交 `EraseManifest`/审计策略变更与 availability 级联；选择性擦除用**每会话/每隐私域独立密钥**（每会话加密 DB 或外置加密 blob）做 crypto-erasure，或构造净化新库并切换后删除旧 DB 全套文件；同时处理 WAL/SHM/备份/temp/cache/审计；整库 key 只用于整库销毁；诚实分级文案，不承诺取证级擦除除非密钥销毁已实现并验证）；`R-INV-17/18`（擦除期间相关对象是运行根，不能复活）；`R-INV-22`（备份必须被列入擦除范围）。

#### R-5.3 [P0] 清单提交后、unlink 前的新引用：已退役对象被再次引用并随后删除
- **前置**：`RetentionManifest` 提交，列出 blob X 为 retired；删除器尚未执行（崩溃/队列延迟）；另一事务/另一个会话准备引用 X（例如存储路径复用、按 hash 复用已有文件）。
- **触发**：删除器在外部 unlink X；新引用已经写入某历史行，投影悬空；或删除器按旧清单删掉新恢复的材料。
- **v4 旧协议**：清单后的新事务只能引用“H 时已可达对象”或“已登记的新对象”；删除器 unlink 前检查后继 ref delta，发现新引用跳过；清单只授权明确 retired；崩溃按清单续删但已删对象不得重新成为根（`research/14 §4.3、§4.4`，`research/17 §14.2`）。v4 结果：新引用不指向退休对象；删除器会让步并记录。
- **RDB 裸方案**：只靠 `blob_ref` 行数或 hash 存在判断，删除前不 CAS；新引用插入不检查对象 state；清理完成后 hash 又被当成可复用对象登记。
- **硬规则**：`R-INV-17`（对象 ledger `ACTIVE/RETIRED/DELETING/DELETED`；新引用只能指向 ACTIVE；`RETIRED→DELETING` 在短事务内 CAS 复核无活动引用；外置 unlink 后才标 DELETED；对象 ID/hash 在删除后不可复用，引用 hash 需重新登记新对象）；`R-INV-23`（旧 branch 的恢复/回退目标若仍是根必须先撤销清单或重建闭包，不能引用退役对象）。

#### R-5.4 [P1] 闭包扫描与清单提交分处事务/长时间阻塞写
- **前置**：全量引用闭包需要遍历大量 history/WorkingMemory/audit 行；若先长读扫描再 CAS 写，期间工具回执/新 accepted 持续提交；若在单写事务里扫描，关键回执被阻塞。
- **触发**：清单使用扫描开始的 `H`，提交时实际头已到 H+k，会漏掉新 root；或 scan 取消后仍按旧 closure 删除；或大事务使 `SendArmed` 延迟数秒。
- **v4 旧协议**：`RetentionManifest` 必须绑定 `baseSeq/baseChainHash` 且是闭包屏障 H 的逻辑直接后继；屏障内根集合不变；屏障后事务改根则作废重算；扫描预算耗尽不删（`design/13 §10.2`，`research/14 §11`，`research/17 §14.1`）。v4 结果：不混用旧 H 的 closure 与新链头；不会为 GC 牺牲关键写入。
- **RDB 裸方案**：为“原子”把整个闭包扫描放进写事务，阻塞全库；或扫描读事务跨越更新事件；或 `base_commit_seq` 只做装饰，提交不复核。
- **硬规则**：`R-INV-05/17`（在**短读一致快照**上算 base H 的根集合/闭包，复制所需元数据后关闭；短写事务 CAS 断言 `current_commit_seq == H` 且根集合指纹未变，原子插入 manifest+retired 标记；否则重算；扫描超预算/无法证明→中止不删）；`R-INV-04`（大闭包不得占唯一写连接；可增量维护 delta 但必须由同一闭包定义校验）。

#### R-5.5 [P1] 配额压力下删恢复根、或忽略 WAL/备份占满
- **前置**：磁盘接近满；DB 主文件大小合理但 WAL 因长读/未 checkpoint 膨胀；或手动备份/临时文件占用；一次写/压缩需要空间。
- **触发**：写失败后代码先删“旧 branch/checkpoint/evidence”腾空间再重试；或把 WAL 上限调大/关闭同步；或 `VACUUM` 需要额外空间在满盘时失败并损坏状态。
- **v4 旧协议**：配额不足→停止 GC/截断、保留恢复根、只读/存储压力；不得静默裁证据/截日志/伪造擦除成功；恢复根优先于新写入（`design/13 §10.9`，`research/14 §10`）。v4 结果：宁可阻塞/只读，不牺牲可恢复性。
- **RDB 裸方案**：SQLite 写满回滚后误判数据损坏并 rebuild；或把 WAL 当作可随便丢的缓存；空间统计只看 DB 文件不看 WAL/SHM/blob/备份；VACUUM 在满盘时尝试，失败/挂起。
- **硬规则**：`R-INV-21`（配额=DB+WAL+SHM+blobs+backups+temp；预留保护空间；WAL 膨胀/14800047/长读先处理读游标并 checkpoint；不关 synchronous、不无限加 WAL；空间不足→只读/压缩前腾已授权 retired 而非删未退役根；不跑满盘 VACUUM）；`R-INV-18`（CommitUnknown/坏库/未决 unknown 期间禁 GC）。

#### R-5.6 [P1] 跨会话去重/共享 blob 与隐私擦除联动
- **前置**：默认应“仅会话内物理去重”；有人为了省空间开启跨会话 hash 共享；会话 A 删除/擦除，会话 B 仍引用同一 blob。
- **触发**：A 的擦除按 hash 直接 unlink 共享文件，B 的证据悬空；或 A 按 hash 只删自己的 ref 但 WAL/备份中仍有明文，B 仍能读取被擦内容；或全局 GC 扫描成本爆炸。
- **v4 旧协议**：跨会话物理去重默认关闭，开启需用户显式选择并引入全局租约/跨会话根闭包；单会话隐私擦除只移除自己的引用；若产品要求按内容全局擦除必须扩大范围并告知（`design/13 §10.7`，`research/14 §6.2`）。v4 结果：默认不跨会话共享；开启时有全局协议。
- **RDB 裸方案**：用一张全局 `blob(hash)` 表和引用计数默认去重，擦除/GC 没做全局根与密钥域隔离；以为 `DELETE blob WHERE refcount=0` 很安全，忽略 audit/备份/其他域。
- **硬规则**：`R-INV-20`（默认会话内去重；跨会话去重只可显式开启并纳入全局根闭包/租约/擦除域；per-conversation 加密时跨会话共享需密钥/租约模型）；`R-INV-17`。

### 1.6 分支、回滚、证据 availability / supportStatus 在关系模型中的失效

#### R-6.1 [P0] rollback 拆成多个事务/多步 await：崩溃留下半回滚
- **前置**：用户 rollback 到某个用户轮次；失效 replacement、mailbox、WorkingState、verification、artifact、protocol binding、visibleHistoryThrough、tombstone/lineage。
- **触发**：代码依次 `await` 更新多张表（或先删历史、再异步算 WM 失效、再更新 manifest）；中途被杀/冻结/某步违反约束失败；恢复按“部分完成”。
- **v4 旧协议**：rollback 必须在真实用户轮次边界计算，**同事务**裁决全部上述内容；禁止只存 numTurns 后展示顺序删 N 条；`rollback` 本身是完整事务对象；旧 branch 只能审计（`design/13 §11.4–11.5`，`research/16 §5`）。v4 结果：全有或全无；失败不产生部分失效。
- **RDB 裸方案**：多个自动提交 SQL 让半回滚永久化；或 `RdbStore` 的 `beginTransaction` 只包了部分写，其余异步路径漏掉；或 `ON DELETE CASCADE` 只删了历史行，WM 的 supported/verification 仍指向已删历史 → 投影把已回滚结论当有效。
- **硬规则**：`R-INV-23`（rollback 在一个 SQLite 事务内按显式用户轮次/turnId 边界更新所有受影响表、写 `rollback_applied`、CAS `rollbackEpoch/inputRevision/visibleHistoryThrough`；无 await 外呼；任一步失败整个事务回滚；commit 未知按 `R-INV-02` 裁决；旧 branch 数据保留作审计但不可进当前投影；不按 rowid/offset/numTurns 计算边界）；`R-INV-03`。

#### R-6.2 [P0] 分支隔离缺失：旧 branch 的 evidence/verification/响应/工具结果被新 branch 复活
- **前置**：branch A 有 verified artifact/evidence、旧请求、旧工具结果；用户 fork/branch 到 B 或 rollback 后继续。
- **触发**：查询用全局 `current_branch`/最新行/`ORDER BY id DESC LIMIT 1`；共享表没有 `branch_id` 条件；旧响应/工具回执落到 B；`support_status='supported'` 行直接复制到 B；新 branch 工具批次复用了旧 batchId/callId。
- **v4 旧协议**：branch 只共享 forkPoint 前不可变事实；旧 branch 的 evidence/verification 只能在当前 branch 审计，不能复活；跨分支引用必须显式导入并重验；`rollback`/`branch` 同事务失效/重定位 WorkingState；`INV-X4..X6`；`design/13 §7.6、§11.5`。v4 结果：B 看不到 A 的已失效 verification/artifact；旧投递事实不推进 B 水位；旧输入重发需新 inputId。
- **RDB 裸方案**：schema 没有稳定 lineage/branch 列，或表只存当前状态并在 fork 时 `INSERT INTO ... SELECT` 把 A 的 derived 表全量复制；`supported` 不带 `branchId/rollbackEpoch` 绑定；`sampled_through` 全局一行；晚到响应按 request 找不到 branch 就写当前。
- **硬规则**：`R-INV-24`（所有事实/交付/evidence/verification/artifact 带 `branch_id/lineage_id`；唯一键按语义加 namespace；跨 branch 仅显式导入并重验；查询禁止“最新一行”代替 branch 归属；旧 branch 事实只审计）；`R-INV-13`（branch 级投递状态）；`R-INV-12`（响应归属裁决）；`R-INV-23`（同事务失效/重定位）。

#### R-6.3 [P0] availability 降级只改 evidence 行，claim/verification 仍 supported/passed
- **前置**：证据 E（quote/hash 真实）支持 claim C，verification V=passed；用户隐私擦除或预算省略使 E 变为 `erased/omitted`；模型此时继续看到 `supported` + `passed`。
- **触发**：`UPDATE evidence SET availability='erased' WHERE id=?` 单独提交；或物理 `DELETE FROM evidence`，claim 的 FK 未做 RESTRICT/外键检查关闭（SQLite 默认可能未启用 FK，需核实），留下 dangling claim 或 `ON DELETE SET NULL` 使 evidence 为空却仍 supported；verification passed 不重算；投影只渲染 support 不渲染 availability。
- **v4 旧协议**：`INV-X7` supported ⇒ provenanceValid ∧ available；`INV-X8` verification=passed ⇒ 所有必需 evidence available ∧ support=supported；`INV-X9` availability 降级与 claim/verification/artifact 降级同事务；`available→missing` 进入只读、不能伪装 omitted；`erased` 允许 support 只 unknown（或有独立反证的 contradicted）；`design/13 §7.4`，`research/25 §5`。v4 结果：状态机不出现“已擦除但 supported/passed”；投影同时渲染 availability。
- **RDB 裸方案**：关系模型把 availability 放 evidence 表、support 放 claim 表，更新只落一张表；外键约束只保证行存在，不保证语义；SQLite `CHECK` 不能跨表子查询，所以 even CHECK 也抓不住 `supported` 指向 erased evidence；DELETE evidence 行更是丢失 tombstone/审计。
- **硬规则**：`R-INV-19`（availability 状态变更和所有依赖 claim/verification/artifact/valueLedger 的降级、`support_retracted` 追加在同一事务；`supported ⇒ available ∧ provenanceValid`、`verified ⇒ supported` 由写路径权威校验 + 投影读取时二次校验 + 周期恢复 verifier；不得物理删除 evidence 来代表 erased/omitted，保留 tombstone/最小行；`missing` 检测→只读，不映射 omitted；`available` 恢复只能重新取得并验证来源）；`R-INV-23`（rollback/branch 同事务级联）；`R-INV-25`（追加式裁决）。

#### R-6.4 [P1] 原地 UPDATE 覆盖 support 历史，误判后无法降级/审计
- **前置**：claim 先被错误判定 supported（规则缺陷/模型自报/假 quote），后来发现误判或规则熔断。
- **触发**：直接 `UPDATE claim SET support_status='unknown'` 覆盖原裁决；或 `INSERT OR REPLACE` 覆盖 support 行；审计只保留最新状态；价值账不回冲；其他依赖 claim 未降级。
- **v4 旧协议**：`supported` 是宿主权威；只追加事实，不原地改写旧裁决；误判必须 `SupportRetracted` + 级联 verification/work/artifact/valueLedger 冲正；规则缺陷 `RuleQuarantined` 批量降 unknown；旧裁决可审计但不再作为当前真值（`research/25 §5、§7、§8`）。v4 结果：可追溯、可级联、可防连续压缩把错误继续 carry。
- **RDB 裸方案**：关系模型追求“当前状态”而原地 UPDATE，丢失“曾经 supported”的审计与级联依据；`REPLACE` 删除旧行；旧 checkpoint/replacement 里的错误结论未失效；价值账虚增。
- **硬规则**：`R-INV-25`（事实与 support 裁决追加写；当前表可由最新裁决派生；修正必须新行/retraction + 同事务级联；禁止对不可变事实用 `REPLACE`/无审计 UPDATE；价值账冲正记录）；`R-INV-19`；`R-INV-07/08`（压缩继承 WM 时保留 SupportBinding 与证据可用性，不把 stale 当 supported）。

#### R-6.5 [P1] rollback 边界用 LIMIT/OFFSET/行数，遇到审计行/分支行就错位
- **前置**：历史表保留旧 branch 行、工具回执、alive/dead 行；用户 rollback 到“第 N 个用户轮次”。
- **触发**：`DELETE FROM history ORDER BY id DESC LIMIT N` 或 `OFFSET` 取最后 N 条；把同一用户轮次对应的 call/result/assistant 拆散；不同 branch 行混在结果中。
- **v4 旧协议**：rollback 必须在真实用户轮次边界计算，禁止只存 `numTurns`/展示顺序删最后 N 条；真实用户轮次与附属状态（工具对、媒体区间、replacement、WM、协议绑定、lineage）同事务裁决（`design/13 §11.4`，`research/16 §5.1–5.2`）。v4 结果：边界稳定，不切工具对/原子区间。
- **RDB 裸方案**：依赖 row order 的 SQL；工具 result/assistant 行也被计入偏移；旧的已回滚行/审计行影响 `LIMIT`；`OFFSET` 性能差且不稳定。
- **硬规则**：`R-INV-23`（按显式 `turn_id`/用户输入 ID 与 `history_seq` 的稳定边界，不按物理行数；只对当前 branch 可见性操作；边界计算与失效同事务）；`R-INV-24`。

### 1.7 多进程/多 Ability、后台冻结/杀进程、RDB 线程/事务约束

#### R-7.1 [P0] 两个 Ability/进程/线程各写同一 RDB：SQLite 线程安全被误当语义单写者
- **前置**：UIAbility 与后台任务/ExtensionAbility 或 TaskPool 同时写同一个 context DB；或者两个窗口实例各自调用 `getRdbStore`。
- **触发**：线程 A `beginTransaction/await` 长写，线程 B 直接 `insert/update`（自动提交或另开事务）→ 14800048/14800024，或 B 的写不在 A 事务中；若多进程，SQLite 文件锁只保证页级互斥，不保证应用级“单写者/先提交再发”。
- **v4 旧协议**：正确性基线是单应用进程、单 Ability、每会话单 writer；平台没有可靠多进程文件锁时禁用多进程写，其他实例只读；`writerEpoch`/租约保证旧写者失效（`design/13 §9.6`, `research/17 §9.4`）。v4 结果：不会出现两台 writer 各自分配 seq/发请求。
- **RDB 裸方案**：`relationalStore` 线程安全 = 连接可被多线程调用，不等于业务事务/线性化安全；`beginTransaction` 明确不支持多线程/多进程；`createTransaction` 也仅允许一个写事务（14800024）。两 writer 会重复 `SamplingIntent`、重复 seq/水位、交错 rollback/输入。
- **硬规则**：`R-INV-26`（每个权威 DB 一个 writer actor + 持久化 `writer_lease(owner, epoch, expires)`；进程启动/恢复 CAS 抢 lease 新 epoch；每个写事务校验 `actor_epoch`；非 lease owner 只读或通过 IPC 提交命令；不跨线程/进程共享事务对象或 RdbStore；写连接单任务；`beginTransaction` 不支持多线程/多进程，禁用跨线程使用）；`R-INV-03`（CAS 含 epoch）。

#### R-7.2 [P0] 后台冻结/被系统杀进程：旧句柄失效、未决 effect 状态丢失、恢复自动重发
- **前置**：前台请求 `SendArmed` 后应用进入后台并被冻结/回收；工具 `intent` 已提交但工具执行在外部；RdbStore 句柄随进程失效；可能在冻结期间网络响应到达/工具完成，但回调未执行。
- **触发**：重新拉起时沿用缓存的 RdbStore/全局单例（14800014/14800015）；把“没有收到 commit ack 的 pending”当未发生重试；把未决 `SendArmed` 当“没发”自动重发；旧 execution 的晚到响应写入新 run；不重新抢 lease 就继续写。
- **v4 旧协议**：恢复推进 `resetVersion`，重建状态；`SamplingIntent` 已提交且发送可能发生→`DeliveryUnknown`，禁止自动重发；`intent` 已提交无回执→非幂等 `ToolOutcomeUnknown`；旧 execution 结果被 fence 拒绝；UI 明确“结果未知”（`design/13 §5.4.1、§11`，`research/16 §8`，`research/15 §8`）。v4 结果：恢复后不猜、不自动重发/重跑；用户可见未决。
- **RDB 裸方案**：把进程存活当会话存活；句柄失效后重新 getRdbStore 并继续用旧内存状态；冻结结束后的 Promise 误以为 commit 未发生而重试；不检验 `actor_epoch`，旧进程刚恢复时与新进程同时写。
- **硬规则**：`R-INV-26/27`（每次启动与 resume 重建句柄、抢新 lease epoch、作废旧 execution、从 DB 重建 committed 状态；resume 扫描 `send_armed`/`intent` 无后续的 attempts，按 unknown/ToolOutcomeUnknown 处理，禁止自动重发/重跑）；`R-INV-11/12/14`；`R-INV-01`（UI 只展示 committed；pending 在崩溃后可丢，由客户端幂等重试/用户重新发送）。

#### R-7.3 [P1] 写连接竞争超时（14800024/14800048）被当成业务失败
- **前置**：同一 RDB 多会话/后台压缩/GC 与前台请求并发；某个写等约 2 秒超时。
- **触发**：把 `insert/commit` 超时抛给 UI 表示“发送失败”并自动重试发送/工具；或把未开始/未提交的写当已失败，但事务实际在队列中滚动；重复输入/重复计费；用户看到假失败。
- **v4 旧协议**：队列满背压，禁止丢帧；I/O 完成只投递命令，由 reducer 重新校验；CommitUnknown 之前不发请求；`design/13 §8`。v4 结果：背压/等待，不乱判失败。
- **RDB 裸方案**：没有队列/actor，直接 SQL 写；超时触发业务重试；没有 `txnId` 查询；错误分类混在一起（写锁超时=确定未提交；回执丢失=未知）。
- **硬规则**：`R-INV-02/03/26`（writer actor 有界队列与背压；锁超时/忙错误只允许在“尚未开始写字节/事务已回滚且确定”时按确定失败重试，且必须重新读 committed 状态再做 CAS；任何提交结果不明按 unknown 查账本；关键 effect-gating 写优先、短事务；不把 14800048/14800024 直接映射成业务重发）。

#### R-7.4 [P1] 所有会话共用一个 RDB：爆炸半径与阻塞面全局化
- **前置**：单库存所有 conversation/WorkingMemory/blob ref/audit；一个会话长压缩/GC/迁移/损坏/擦除会影响全部会话。
- **触发**：某会话 14800011 坏库→全部会话无法打开；单写连接被某会话导入/压缩占满→其他会话无法 send_armed/回执；整库密钥销毁→全部会话不可读（不能做选择性擦除）；单库 WAL 增长/备份巨大。
- **v4 旧协议**：每会话 Journal 代次；单会话坏尾/擦除/截断/GC 不影响其他会话；跨会话 blob 去重默认关闭。v4 结果：故障与成本按会话隔离。
- **RDB 裸方案**：一个 `context.db` 想省事；所有压力、写锁、损坏、迁移、加密 key 的爆炸半径变成全局；多会话并发写反复超时。
- **硬规则**：`R-INV-26/28/30`：默认**每会话一个权威 DB（或每隐私域一个）** + 独立 writer actor/lease；全局只保留可重建索引/目录（不参与权威事务）；跨 DB 禁止分布式事务，需要全局一致时用派生投影/最终一致，并接受 UI 分步；若坚持单库，必须证明单库损坏/迁移/长事务/密钥销毁的全局影响可接受并在 UI/恢复协议里明示（至少不能把单会话损坏当整库可删）。**需要真机证据**：可同时打开 DB 数量、句柄/内存开销、后台多会话 WAL 总增长。

### 1.8 Schema 演进、迁移、损坏 14800011 与 v4 保守恢复的冲突

#### R-8.1 [P0] `allowRebuild:true`：库损坏自动删库重建，静默清空全部上下文
- **前置**：权威 DB 某次打开/写入报 14800011（数据库损坏）；StoreConfig 为此前“稳定性”开了 `allowRebuild:true`。
- **触发**：RDB 自动删除并重建空库；应用启动成功、界面看似正常，但全部会话/WorkingMemory/证据/审计/未决意图消失；可能有未发送的 `SendArmed` 在工作区外部已执行，重建后自动重试造成重复副作用。
- **v4 旧协议**：物理损坏/坏帧/坏 CommitMarker 一律隔离/只读，保留已提交前缀与恢复根；缺引用即故障→只读；空间不足不得牺牲恢复根；`CommitUnknown` 只靠恢复裁决；没有“自动删日志重建”的权限。v4 结果：损坏不会静默变成空历史，用户/后续流程能看到故障并保留可导出证据。
- **RDB 裸方案**：把 `allowRebuild` 当兜底；重建后 DB 没有 txn ledger，任何“未决/未知”也无法恢复；`getRdbStore` 成功被当成恢复成功；备份缺失时无路可走。
- **硬规则**：`R-INV-28`（权威库 `allowRebuild=false`；14800011/任何打开或提交后的损坏信号→停止写入、保留 DB/WAL/SHM/备份文件、进入只读并显示恢复入口；只在用户显式“删除/重置会话”且已知晓丢失时才删库重建；重建后禁止自动恢复发送/工具；备份恢复按 R-INV-22）；`R-INV-21`（只读仍可导出/删除整会话/查看恢复报告）。per-conversation DB 限制爆炸半径。

#### R-8.2 [P0] 备份/恢复不是“无脑回滚”：复活已擦除、丢失已 armed 副作用、旧 writer 覆盖
- **前置**：RDB 手动 `backup("Backup.db")` 来自早期版本；之后用户擦除/rollback、有 `SendArmed`/工具 intent、写入新会话；现在主库损坏或用户选择恢复。
- **触发**：`restore` 覆盖当前库；恢复点之前的状态复活（已擦证据、已回滚文本、已删会话）；恢复点之后已发送请求/工具副作用没有记录→恢复后自动重发/重跑；旧 writer 正在写或旧 lease 仍有效；恢复后 schema 版本不匹配直接开。
- **v4 旧协议**：快照必须绑定 `appliedSeq/appliedChainHash/stateHash/retentionManifest/closure` 且在保留锚点集合；缺失闭包/锚点不匹配不得作为回放起点；恢复以 retained manifest 为准，不自动回退破坏性语义；隐私擦除的 tombstone 必须阻止旧副本复活；`design/13 §10.3–10.4、§10.8`。v4 结果：旧备份不会随手覆盖当前证据；擦除/未决投递有 tombstone/未知域保护；恢复后要校验锚点/闭包。
- **RDB 裸方案**：把 `backup/restore` 当普通文件复制；不记录备份的 commit 点/会话/密钥版本；恢复不 bump lease/epoch；不重算发送/工具意图；不校验擦除 tombstone。
- **硬规则**：`R-INV-22`（备份显式记录 `backup_commit_seq/state_hash/schema_version/key_id/created_at`，位于用户可控位置并加密/受保护；恢复仅由用户显式触发并显示会丢失/复活什么；恢复前确认唯一 writer lease，恢复后 bump actor_epoch、重建状态、对账所有 `SendArmed`/intent 与外部证据；恢复点之后的已知外部副作用按 unknown 处理，不得自动重发；擦除 tombstone/eraseEpoch 必须参与恢复校验，禁止复活已擦对象；不自动恢复旧备份。）；`R-INV-20`（备份属于擦除范围）；`R-INV-26/28`。

#### R-8.3 [P1] schema 迁移自动 up/down、非幂等、未知新版本反向破坏
- **前置**：v1 schema 有 `history` 表；新版本需要加 branch/lineage/`sampling_attempt`/support；RDB StoreConfig 用 `version` 触发迁移；旧版本 App 打开新库；迁移中途崩溃。
- **触发**：迁移脚本 `DROP TABLE/ALTER`、非事务 DDL、部分复制、默认值把旧 supported 证据标成 available、用 `INSERT OR REPLACE` 覆盖；未知新版本被旧 App 打开后重建表/丢弃列；迁移失败后 allowRebuild 删库。
- **v4 旧协议**：Journal schema 未知字段/未知 schema 默认拒绝；会话级存储代次 `legacy|shadow|v3`，切换点必须空闲且已提交，v3 切换后旧档只读；禁止新旧语义混跑；shadow 只证明保守子集；迁移顺序不可交换（`design/13 §14`，`research/19`）。v4 结果：不认识的格式拒绝/只读，不静默丢数据；迁移可审计、有 shadow 对拍；不混跑。
- **RDB 裸方案**：依赖 `onUpgrade` 自动执行且默认“升级了就是好”；SQLite 的 `ALTER`/DDL 事务语义与 `user_version` 处理不严谨；迁移前无加密备份；旧 App 打开新库直接 `CREATE TABLE IF NOT EXISTS` 不检查版本；数据回填把 `availability`/`support` 默认成 supported。
- **硬规则**：`R-INV-29`（显式 `schema_version`/`min_reader_version`；未知更高版本→只读、不删除/不降级；迁移必须从已验证备份开始、幂等、可重入、分步事务、每步校验、阶段日志；失败保留旧库并只读；迁移后运行不变量 verifier；旧 App 禁写新库；禁止 allowRebuild 兜底；会话级 shadow/对拍只用于保守子集，状态机/故障注入单独证明）；`R-INV-25`（旧 supported 不因默认值变真）。

#### R-8.4 [P1] 单库损坏/大库恢复吞噬所有会话；备份粒度成本
- **前置**：一个全局 DB 承载所有会话；14800011 或重建/恢复时一次性影响全部；备份是一个大文件，恢复只能整体回滚。
- **触发**：单会话坏页导致整库不可打开；只恢复整库备份丢失其他会话最新状态；大库备份每次全量拷贝，移动端存储/IO 成本高。
- **v4 旧协议**：每会话日志/代次；坏尾隔离;单会话擦除/截断;备份可按会话做；全局仅索引。
- **RDB 裸方案**：全局单库；备份无会话粒度；恢复必须回滚全部会话；长事务/锁也全局化。
- **硬规则**：`R-INV-28/30`（按会话/隐私域拆库；若因句柄/成本必须合库，必须提供每会话导出/恢复或增量备份路径，并在故障/恢复协议中明确整库回滚会回滚所有会话；实测打开句柄数与备份成本后才能定）。

### 1.9 安全：未加密、密钥、备份、WAL 残留、审计合规

#### R-9.1 [P0] 默认不加密/密钥明文/硬编码：RDB 与 WAL/备份全是明文
- **前置**：`StoreConfig { encrypt: false }`（默认），或 `encrypt:true` 但 `encryptionKey` 写死/放 Preferences/日志；DB 存用户原文、证据、工具输出、凭据。
- **触发**：设备丢失/root/调试 dump/备份外带；查 `db`、`-wal`、`-shm`、`customDir/Backup.db` 得到明文；密钥随代码泄露可解全部会话；密钥丢失（换机/恢复）则库不可读且无恢复方案。
- **v4 旧协议**：默认隐私域/派生副本要覆盖；安全擦除只有每隐私域密钥销毁才可宣称；默认文案仅应用命名空间删除；GCJ/日志无安全认证，不能被当安全边界（`design/13 §10.8`，`research/14 §9.6`）。v4 也有明文风险，但数据分散在每会话日志/ blob，可按域加密/销毁。
- **RDB 裸方案**：默认无加密；以为 `securityLevel:S3/S4` 等于加密（安全等级是文件访问/加密策略配置，不等于自动加密，需 `encrypt:true` 并验证）；密钥放同进程全局变量/代码；备份、WAL、日志未纳入密钥策略；`allowRebuild` 重建后锁屏态/密钥不可用时静默清空。
- **硬规则**：`R-INV-30`（权威库 `encrypt:true`；密钥由 HUKS/Asset 等系统密钥能力生成/托管，不硬编码、不落明文配置文件/日志；记录 `key_id/算法/参数版本`；密钥丢失/轮换/恢复有明确产品语义与备份；验证 WAL/SHM/备份在加密范围；最小化日志中的原文）；`R-INV-20`（全库 key 只支持整库销毁，不支持选择性擦除）。

#### R-9.2 [P0] 误把整库加密密钥销毁当选择性擦除，或误把 SQL 删除当 crypto erase
- **前置**：单 RDB 同时有会话 A、B，StoreConfig 整库加密；用户只擦 A；或只删 A 的行 + VACUUM，不销毁任何密钥。
- **触发**：销毁整库密钥→B 也丢失；或只删 A 行→A 的明文仍在 WAL/SHM/备份/自由页；用户看到“已安全擦除”。
- **v4 旧协议**：默认隐私域整个 conversation，但选择性擦除可只净化该会话；承诺级别取决于是否有 per-domain key；没有则只承诺“应用命名空间内已知副本已删除”。v4 不会把整库 key 销毁误报成 A 擦除。
- **RDB 裸方案**：RDB 加密是每 store 一把 key，没有 per-row/per-conversation 密钥 API；把整库 key 销毁当“同时解决 A/B”或把 VACUUM 当安全擦除。
- **硬规则**：`R-INV-20/30`（选择性擦除必须每会话加密 DB 或每会话/每域独立加密的 blob 字段密钥；加密不能只靠整库 key；删除后还需处理 WAL/备份/派生副本；整库 key 销毁只能用于整库/整 App 擦除；文案分级诚实，未实现 key 销毁不得宣称取证级）。

#### R-9.3 [P1] 审计合规：RDB 不自动提供防篡改/完整性链，触发器/约束可被绕过
- **前置**：v4 要求强审计默认、`auditGap`、`retention/appliedAuditSeq`、审计 JSONL 非权威；RDB 里审计行与业务行同库，应用可直接 UPDATE/DELETE，触发器可被禁用/迁移绕过；SQLite 文件可被改。
- **触发**：bug/迁移/管理员 SQL 删改审计行或 support 行；`allowRebuild`/损坏丢审计；把普通 `audit` 表当强根但从未校验；数据库页损坏后只有“事务回滚”保证，不保证外部审计完整性。
- **v4 旧协议**：审计水位只由已持久化投影回执推进；`best_effort` 要显式并记录缺口；审计 JSONL 不是证据/事实根；强审计根与擦除策略显式裁决；`INV-X11`；链/哈希可检测某些损坏（CRC 非认证）。v4 结果：不会把审计投影当权威；缺口可见。
- **RDB 裸方案**：以为事务 ACID = 审计不可篡改；没有 append-only 权限/签名/周期摘要；触发器做审计可漏；全库 rebuild 静默删审计；把 audit 表当 evidence 源。
- **硬规则**：`R-INV-30`（审计与事实分离或仅同事务追加；append-only 权限/无 UPDATE/DELETE 路径；若产品要求防篡改，保留定期 digest/签名检查点或外部追加审计，不宣称 SQLite/RDB 自带认证；审计水位只在投影持久化后推进；`auditGap` 在擦除/恢复/损坏时显式记录；所有 SQL 参数化、禁止拼接用户内容/工具输出做表名/列名/where 值；限制 raw SQL 到窄 API）；`R-INV-19/25`（support 不可被普通 UPDATE 绕过）。

### 1.10 成本：每状态转移一事务是否过重；合并提交与崩溃语义

#### R-10.1 [P1] 逐事件 COMMIT：WAL/FULL 下延迟与耗电不可接受，拖垮长程会话
- **前置**：240+ 步、多工具并发、流式 token/usage、UI 交互、10 次压缩；每次小状态变更都 `createTransaction` + `COMMIT`。
- **触发**：每次 commit 都做 WAL 同步（FULL）；单写连接串行；移动设备存储 fsync 延迟 P95 达数十-数百 ms；commit 期间用户新输入排队，日志/输入响应变慢；电池/GC 压力；一个会话的提交阻塞其他会话。
- **v4 旧协议**：用 group commit 把多个已封口事务共享一次 write/fsync，每个事务仍有独立 CommitMarker；`MAX_PENDING_TXNS`/字节背压；各事务独立回执；不在锁内做模型调用/大扫描。v4 结果：同步次数由调度批量摊薄，且每事务提交语义清晰；代价模型是可测的。
- **RDB 裸方案**：一个 reducer 动作一事务；不合并；或把压缩/WM/usage/流式增量都做成独立 commit；把 `commit()` 当廉价；不区分耐久等级。结果吞吐/延迟不达标，可能迫使实现关闭 synchronous 或丢事实（错误方向）。
- **硬规则**：`R-INV-04`（写者 actor 合批：把同一提交窗口内多个已裁决、无外部副作用间隔、all-or-none 可接受的命令合成一个 SQLite 事务；每逻辑事务在 batch 内仍有 `txn_id/payload_hash` 与账本行；效果-gating 事务优先/可插队；非关键派生/遥测用显式较弱持久性并记录 `durableLevel`，但不得降级 accepted/intent/receipt/rollback/erase 的提交语义）；`R-INV-21`（延迟/耗电/空间实测）；`R-INV-04` 的“全批 unknown”语义（提交结果不明时 batch 内所有 txn 都按 unknown 查账本，不挑一个确认）。

#### R-10.2 [P1] 为了省 commit 合并跨越屏障/外部副作用
- **前置**：把 SendArmed 与一批无关遥测/流式更新合并；或先发请求再合批提交 Intent；或把 rollback 与旧 append 合并在同一 all-or-none 事务里。
- **触发**：提交失败/unknown 时整批不可见，但请求已发/工具已跑；或 batch 成功但其中一条本该因 CAS 失败而拒绝（例如旧候选安装）却被批量写入；或 batch 内前一条失败影响后面必须独立生效的 accepted。
- **v4 旧协议**：`SealedTxn` 按 txnOrder 连续封口；group commit 共享 fsync 但每个事务独立 CommitMarker/独立有效；短写坏 B 时 A 可提交、B/C 不提交（若 A 的 marker 完整）；不把外部副作用前置到提交前。v4 结果：批内各事务独立可裁（前序完整才提交），外部副作用在回执之后。
- **RDB 裸方案**：SQLite 事务内一条 SQL 失败默认整事务回滚；如果用一个事务包跨依赖命令，任一步失败/约束冲突整批回滚，已经“应在前面生效”的 accepted 也丢；若把外部副作用夹在 batch 中，崩溃后面临全有/全无与已发生副作用的错配；`ON CONFLICT` 处理错误会把某个逻辑事务独立失败变成整批异常。
- **硬规则**：`R-INV-04`（batch 只合并**相互独立、可 all-or-none 接受**的 reducer 决定；有依赖的事务不能同批；任何外部副作用在 batch commit 成功之后才调度；批内 CAS 失败必须在 SQL 执行前用读完状态判定，避免“一半 SQL 已执行后才发现旧候选”；提交结果不明→批内全部 unknown，查账本；若某逻辑事务需独立成功，拆成单独 commit 或使用保存点并明确语义）；`R-INV-01/02/03`。

#### R-10.3 [P1] 成本不只看 commit：WAL/checkpoint/备份/GC/压缩全链路预算
- **前置**：长会话下 WAL 增长、checkpoint 在后台/提交时触发、blob 文件与 DB 分开、备份/导出、引用闭包、压缩摘要与 WM 表增长、候选读大 blob。
- **触发**：WAL 自动 checkpoint 在关键提交时造成长尾；`VACUUM` 重写大库；备份全量拷贝；GC 每步扫描全库；文档把“每状态一事务”当唯一成本项。
- **v4 旧协议**：`MAX_TXN_BYTES/records`、段 8MiB、队列字节上限、扫描预算、内容校验策略、快照/清单手柄预算、禁止把全引用拼巨型 JSON；有明确上界与背压。v4 结果：成本受控，超过预算会中止 GC/保持只读，不牺牲正确性。
- **RDB 裸方案**：只测 SQL commit 延迟；忽略 WAL checkpoint/VACUUM/全量备份/大 ResultSet；在 UI 线程做 `VACUUM`/全表查询；行存大 JSON 使每个页写放大；备份每次全库拷导致闪存写放大/寿命问题。
- **硬规则**：`R-INV-21/05/16/04`（全链路预算：commit 延迟、WAL 增长/checkpoint 长尾、DB/blob/备份大小、每操作行数/页数上限；数据库/工具结果 blob 外置；长程仿真报告 P50/P95/P99、最大回撤、预算漏判率；超预算/超时只能阻塞或只读，不能放宽容错；成本不达标时先拆库/批次/索引/外置，不得降低持久性等级）；`R-INV-30`（备份/加密成本也纳入）。

---

## 2. 硬规则编号汇总（R-INV-*）

| 编号 | 一句话硬规则 | 主要反例 |
|---|---|---|
| R-INV-01 | 任何外部可见状态/副作用（accepted、ack、发送、工具执行、manifest 安装、投影切换）必须在对应意图/事务 commit 结果确认 **Committed** 之后发生；pending 不是 accepted | R-1.1, R-1.4, R-3.2, R-4.1, R-7.2 |
| R-INV-02 | `CommitUnknown` 只能由同库 `txn_ledger`（txnId+payloadHash）或等价权威证据裁决；冻结新写/发送/工具/GC；禁止盲重试、复用 txnId 覆盖、按超时/UI 裁决；批内全部未知 | R-1.2, R-1.5, R-10.2 |
| R-INV-03 | 唯一权威是 committed 行 + 单调 `commit_seq`；每次写带 SQL CAS（state_version/epoch/branch/run/execution/input_revision/rollback_epoch）；影响行数为 0 即整个事务失败；投影/回调按 commit_seq，不按到达顺序 | R-1.3, R-1.4, R-7.3 |
| R-INV-04 | 写者 actor 合批仅限互相独立、可 all-or-none 接受的 reducer 决定；外部副作用在 commit 后调度；有依赖/需独立失败的事务拆分；禁止事务内 await 外呼/大扫描；effect-gating 写优先，大事务不阻塞关键回执 | R-1.5, R-4.4, R-2.3, R-10.1–10.3 |
| R-INV-05 | 多表一致读必须在单个短读事务/单 SQL 快照完成并复制对象后立刻关闭，或按 base_commit_seq 读版本化行；禁止跨 await/模型/工具持有读事务或 ResultSet；分页读取；读游标泄漏→WAL 压力 | R-2.3, R-4.3, R-5.4, R-10.3 |
| R-INV-06 | 外置 blob 与 DB 两存储的原子性靠：blob 先 durable + allocation 运行根/ledger；引用行只存 ref/hash/size 短 preview；行内记录远小于 2MB；引用后 blob 丢失→只读、不伪装 omitted | R-4.3, R-5.3 |
| R-INV-07 | 压缩候选从单一 committed 快照生成，绑定 `base_commit_seq/state_hash/branch/lineage/projectionEpoch/inputRevision/rollbackEpoch/safeCut/coveredThrough/prefixHash/WM hash/model/provider/protocol/toolRegistry`；生成期间前缀/blob 是运行根；不跨长读 | R-2.1–2.5 |
| R-INV-08 | manifest 安装是一个 CAS 事务：校验当前 branch/lineage、无可致失效的 epoch 变化、前缀 identity/hash、当前 replacement generation、安全边界（open batch/DeliveryUnknown/erase 等），并合并安装时仍 accepted 的硬约束/pending directive；不符即拒绝重算；不得 REPLACE 当前 manifest | R-2.1, R-2.2, R-2.4, R-2.5 |
| R-INV-09 | 已安装 replacement 的 covered 前缀不可原地改写；连续压缩链显式记录 parent/base；继承 WorkingMemory 稳定 ID/SupportBinding/证据可用性；禁止摘要的摘要；rollback/erase 后旧候选不得覆盖 | R-2.1, R-2.5, R-6.4 |
| R-INV-10 | safeCut/安装不跨 open tool batch、未决 DeliveryUnknown/CancelledUnknown、未提交/未知事务、原子区间；破坏性动作/模型协议切换作废旧候选或触发重绑定 | R-2.2, R-2.4, R-4.5 |
| R-INV-11 | 发送前必须提交 `SamplingIntent` + `SendArmed`；未 armed 可安全重建/重发；armed 后无响应/失败前证据（包括崩溃在真正 send 前）一律 `DeliveryUnknown`/`CancelledUnknown`，禁止自动重发；不能本地区分时保守从 unknown | R-3.1, R-3.2 |
| R-INV-12 | 响应/attempt 幂等与归属：唯一 `(request_id, attempt_id)`/`response_id`；同 ID 同 payloadHash 幂等，不同 hash 冲突隔离；仅当前/归属 branch & execution 可改投影，旧 branch 仅审计；未决 unknown 不清、不自动重试；rollback 只改变可见性，不清 unknown；只有 ResolveDeliveryUnknown 能改变 | R-3.3, R-3.4, R-3.5, R-4.5 |
| R-INV-13 | `sampledThrough` 按 branch 由 committed 成功响应 coverage 的连续前缀派生，单调只增、不因 rollback 回退、不跨洞；`visibleHistoryThrough` 独立；`reDeliveryForbidden` 按 inputId 全局；重试 attempt 不抹旧 unknown；禁止无幂等 `+=` | R-3.3, R-3.5, R-6.2 |
| R-INV-14 | 工具 calls 先提交；intent 先提交再执行；完成回执尽快独立提交；non_idempotent/unknown 无回执→`ToolOutcomeUnknown` 不自动重跑；read_only 同 inputHash 重跑仅产一个历史 result；回执/意图写不被大事务阻塞 | R-4.1, R-4.4, R-7.2 |
| R-INV-15 | 工具历史固定 assistant→calls→seal 时按 call_index 追加 results；结果行有显式 `history_seq`；`UNIQUE(batch,call)`；重复回执幂等、冲突隔离；seal 要求所有 call terminal（含稳定 UUIDv5 aborted）；seal 唯一且最后；open batch 阻塞采样；terminal 不推出 CanSample | R-4.2, R-4.5 |
| R-INV-16 | 大工具结果/媒体外置 content-addressed blob；行内 payload 阈值保守（建议 ≤256KiB，绝不允许接近 2MB 无余量）；禁止巨型 TEXT/BLOB/hex 塞行；WAL/DB 有界 | R-4.3, R-4.4, R-10.3 |
| R-INV-17 | 删除授权只来自已提交 `RetentionManifest`：从权威根集合求闭包、与 retired 互斥、只退休显式对象；对象 ledger 防再引用；外键 cascade/REPLACE/NOT EXISTS 不是授权；删除器 CAS 复核；清单先于 unlink；闭包不完/预算超→不删 | R-5.1, R-5.3–5.5 |
| R-INV-18 | 未决 `CommitUnknown` 事务、armed/DeliveryUnknown、open batch、accepted 未物化输入、活跃 erase、staged blob/alloc、审计滞后均为运行/语义根；裁决/提交前禁止 GC/截断/删除；恢复失败/缺引用→只读 | R-2.5, R-5.1, R-5.4, R-7.2 |
| R-INV-19 | availability 变更与所有依赖 claim/verification/artifact/valueLedger 的降级、SupportRetracted 同一事务；`supported⇒provenanceValid∧available`、`verified⇒supported`；不删 evidence 行代表 erased/omitted；`missing`→只读；写路径+投影+恢复 verifier 三层一致 | R-6.3, R-6.4 |
| R-INV-20 | 默认隐私域整个 conversation；SQL DELETE/VACUUM 不是擦除；选择性擦除必须每会话/每域密钥 crypto-erasure 或净化新库/新代次+删全部旧副本；覆盖 WAL/SHM/备份/temp/cache/审计/派生；防复活 tombstone；整库 key 只做整库擦除；文案诚实分级 | R-5.2, R-5.6, R-8.2, R-9.1–9.3 |
| R-INV-21 | 配额计入 DB+WAL+SHM+blobs+backups+temp；预留保护空间；WAL 膨胀/14800047/长读阻塞→先处理游标并 checkpoint，否则存储压力/只读；不关 synchronous、不无限加 WAL、不满盘 VACUUM；恢复根优先新写入；超预算只能阻塞/只读 | R-4.3, R-5.5, R-10.3 |
| R-INV-22 | 备份/恢复显式、可审计、记录 commit/state/schema/key；恢复仅用户触发且显示影响；恢复后抢 lease 新 epoch、重建、对账所有 armed/intent（恢复点后外部副作用按 unknown）；tombstone/eraseEpoch 防复活；禁止自动旧备份恢复；备份纳入加密与擦除 | R-5.6, R-8.2 |
| R-INV-23 | rollback 是单事务全有或全无：按显式用户轮次/ID 与 history_seq 边界（禁 numTurns/rowid/offset），CAS rollbackEpoch/inputRevision，同事务失效 replacement/mailbox/WorkingState/verification/artifact/protocol binding/visibleHistoryThrough/tombstone/lineage；不清 unknown、不改 sampledThrough；旧 branch 只审计；失败/未知按 R-INV-02 | R-3.4, R-6.1, R-6.2, R-6.5 |
| R-INV-24 | 所有事实/投递/evidence/verification/artifact 带 branch/lineage 归属；查询/唯一键按语义命名空间，禁止“最新一行”替代；旧 branch 不可复活/串线；跨 branch 显式导入并重验；旧 execution fence | R-3.3, R-4.5, R-6.2, R-6.5 |
| R-INV-25 | 事实与 support 裁决追加式；修正用新行/Retraction 并同事务级联；禁止对不可变事实 REPLACE/无审计 UPDATE；价值账可冲正；SQL 参数化/窄 raw-SQL | R-4.2, R-6.3, R-6.4, R-8.3, R-9.3 |
| R-INV-26 | 每个权威 DB 唯一 writer actor/lease+fencing epoch；不跨线程/进程共享事务/RdbStore；`beginTransaction` 不跨线程/进程；`createTransaction` 只一个写事务；锁/忙/句柄失效按重开读状态/背压/unknown，不映射成业务重发；启动/resume 重建句柄并执行恢复 | R-1.5, R-1.6, R-4.4, R-7.1–7.4, R-8.2 |
| R-INV-27 | 启动/恢复/resume：抢新 lease epoch、旧 execution 作废、从 DB 重建 committed 状态；armed 无响应→DeliveryUnknown，intent 无回执→按类别（read_only/非幂等 unknown）；禁止自动发送/执行 | R-7.2 |
| R-INV-28 | 权威库 `allowRebuild=false`；14800011/损坏→只读+保现场+显式用户重置/恢复；禁止自动删库重建；按会话/隐私域拆库限制爆炸半径；重建后不自动恢复外部副作用 | R-1.2, R-7.4, R-8.1, R-8.4 |
| R-INV-29 | 显式 schema_version/min_reader_version；未知更新版本只读；迁移从一开始有备份、幂等分步事务、校验、失败保留旧库；禁 destructive up/down/rebuild；旧 App 不写新库；禁止新旧语义混跑 | R-8.3 |
| R-INV-30 | 权威库 `encrypt:true` + HUKS/Asset 托管密钥、不硬编码/明文；记录 key_id/算法版本；覆盖 WAL/SHM/备份；密钥丢失/轮换/恢复有策略；审计若需防篡改另行 digest/签名，不把 RDB ACID 当认证 | R-8.4, R-9.1–9.3 |
| R-INV-31 | v4 最终发射不变：`HistoryProjection→ProtocolDraft→FinalEmission`，transport 只发 `FinalEmission` 字节；指纹只来自最终发射；`usageRequestFingerprint` 与 `reasoningBindingPrefixHash` 分域；压缩/协议/模型/恢复后重算或 unbound；SamplingIntent 绑定 emission hash | R-2.4, R-3.1, R-3.3 |

> 说明：R-INV-31 是 v4 保留条款的编号映射，不表示 RDB 新引入；R-INV-10 是压缩/采样屏障的汇合规则；编号在实现文档/模型检查/测试用例中必须可追踪，不得只写在本文。

---

## 3. v4 条款去留清单

### 3.1 必须保留（语义不变，仅落库方式改变）

| v4 条款 | 处置 | 理由 / 在 RDB 中的落点 |
|---|---|---|
| §3 三序列（ingress/mailbox/history）不得互推 | 保留 | `commit_seq` + `mailbox_seq` + `history_seq` 三列/三表各自生成；SQL 不打平 |
| §3.3 控制命令立即进入 reducer、不被 PrepareSampling 阻塞 | 保留（改“accepted 时机”） | 写者 actor 中控制命令可排在压缩候选/普通 append 之间立即裁决；但 UI accepted 仍是 commit 后（R-INV-01），控制命令不得在事务内等模型 |
| §4.1 accepted/materialized/sampled 状态与 `clientMessageId` 幂等 | 保留 | `input_accepted` 唯一 `client_message_id`；准备采样才 materialize；同 inputId 正文一份 |
| §4.2 accepted-but-unmaterialized、pending directive、DirectiveDelivery | 保留并加强 | 独立 `pending_directive`/`directive_delivery` 表；compaction 安装必须合入或拒绝（R-INV-08）；投影按 inputId 去重 |
| §4.3 sampledThrough 按 branch、只由成功常规响应推进；旧 branch 不推进新 branch；`INV-X4..X6` | 保留 | DB 中按 branch 的 coverage 行，不存全局标量；见 R-INV-13 |
| §4.4 visibleHistoryThrough 独立，rollback 不改 sampledThrough | 保留 | 两列/两概念分别存储；R-INV-13/23 |
| §5 工具批次屏障、执行意图、完成事实、封口、Call 顺序、稳定 aborted、`ToolOutcomeUnknown`、投影不重排 | 保留 | 统一由 `tool_call/tool_intent/tool_completed/tool_batch_sealed` 表承担；见 R-INV-14/15 |
| §5.4.1 DeliveryUnknown × ToolOutcomeUnknown 分域、`INV-X1..X3` | 保留 | `canSample` 在查询/schema 层作为合取条件；二者各有独立 resolve 命令；未知不清/不互代 |
| §6 压缩：safeCut、manifest、连续压缩、Committed 优先于 Installed、普通 append 不失效、破坏性推进 epoch、先持久化再换窗 | 保留 | 逻辑全部保留；manifest 字段替换为 RDB base 元组（R-INV-07/08）；不再冻结 pendingRange |
| §7 WorkingMemory 家族、模型只提 delta、宿主权威、supportStatus/availability 联动、文件变化重新验证、rollback/edit/branch 同事务 | 保留 | 关系表显式支持；同事务级联；见 R-INV-19/23/24 |
| §11.2–11.6 DeliveryUnknown 裁决、幂等能力矩阵、rollback 完整事务、edit/regenerate/branch、外部副作用不回滚 | 保留 | 增加 `SendArmed` 与每 attempt 唯一约束；rollback 单 SQLite 事务；文案保留 |
| §12 最终发射对象、两种哈希、双指纹、reasoning binding、extraBody、三协议、稳定 callId | 保留 | 与存储无关；SamplingIntent 绑定 emission hash；R-INV-31 |
| §13 预算与三账、真实 usage 校准、失败/重试入账 | 保留 | `budget_ledger` 追加式；commit 成本也入账 |
| §14 迁移顺序、每会话代次、`legacy|shadow|v3`、shadow 只证明保守子集、不混跑、不双写 | 保留（落点改为 DB 代次/schema 版本） | 见 R-INV-29；RDB 迁移不等于可以跳过状态机测试 |
| §15 六类验证矩阵、240+ 步、10 次压缩、负对照、反事实成本 | 保留并扩展 RDB 项 | 帧向量替换为 RDB 故障/并发/WAL/损坏/恢复向量；见 §5 |
| §16 已否决方案清单 | 保留并追加 | 追加 RDB 版否决项：allowRebuild、effect-before-commit、长事务跨 await、FK cascade 当 GC、SQL DELETE 当擦除、REPLACE 不可变事实、乐观 commit、DB+Journal 双权威 |

### 3.2 必须改写（语义保留，物理/事务机制替换）

| v4 条款 | 改写为 | 理由 |
|---|---|---|
| §2 事实层“每会话单写者 Journal，记录 …” | “每会话（或每 DB）单写者 actor + RDB 追加式事实表 + txn_ledger；`commit_seq` 定序” | RDB 没有 Journal 帧；单写者必须由 actor/lease 显式实现，不能靠“SQLite 线程安全” |
| §3.2 “所有事实先经同一 JournalSequencer 定序持久化” | “所有写命令进入同一 writer batch，在同一 SQLite 事务内与账本一起提交；顺序 = commit_seq” | 保留“统一持久化入口不等于统一生命周期”；定序者在 DB 内 |
| §6.2 manifest 字段 `baseHistoryVersion/baseAppendSeq/baseChainHash` | `baseCommitSeq/baseStateHash/basePrefixHash/prefixRefs` + model/protocol/toolRegistry 绑定 | 链哈希不存在；CAS 以 commit_seq + hash 代替 |
| §8 并发与事务（同步 reducer + I/O effect + 单写者 JournalSequencer） | 写者 actor 闭环（§0.3）；reducer 在 actor 事务前同步完成；提交后才 apply/调度外部 effect；命令排队/合批/背压 | v4 的“同步 reducer 不等提交就返回”在 RDB 下会制造未提交视图/外部副作用；必须改为单写者串行批提交（R-INV-01/03/04） |
| §9.1–9.3 帧 + CommitMarker + 同段事务 | 删除物理协议；SQLite 事务 + `txn_ledger` 行 = 唯一提交条件；`txn_ledger` 与效果同事务插入；提交回执以 commit 成功为准 | SQLite WAL 原子性替代帧+Marker；账本提供 CommitUnknown 查询依据（R-INV-02） |
| §9.2 前缀提交/坏尾截断/隔离 | 改为 DB 完整性/损坏协议：不允许应用层“跳过损坏行”；14800011/损坏→只读保留现场；WAL/备份恢复按 R-INV-28/22 | RDB 不提供“跳过坏页继续读”的安全语义；不能把 allowRebuild 当坏尾隔离 |
| §9.4 CommitUnknown 状态机 | 保留概念；触发/裁决改为：commit 报错/未知/句柄失效/批中任一逻辑事务未知 → 冻结；重开读 `txn_ledger` / `commit_seq`；账本命中且 hash 匹配→Committed；确定不存在→Aborted；不可读/损坏→只读；不提供 txnId 复用/覆盖 | SQLite 无物理日志扫描，账本行是提交证据；必须和所有效果同事务，不能事后补写 |
| §9.5 GCJ-1、CRC/链哈希 | 数据行不做 GCJ-1/CRC 帧；文本/字节按原样入 `TEXT/BLOB`（严格 UTF-8/字节校验）；最终发射指纹仍用 research/18 的 JCS/NFC 独立规则；若需审计完整性另加摘要链 | 数据库行不需要自写帧序列化；但**不能把 SQLite 当成自动规范化/认证**：指纹域仍需独立 canonicalization，用户原文不做 NFC/trim |
| §9.6 段与 writer | 删除段/段头/滚动；改为每 DB 持久化 `writer_lease` + fencing epoch；单应用进程/单 Ability 基线改为可证明的进程模型 + lease | P1/P7：RDB 句柄随进程/Ability 失效，多进程不能靠 SQLite 锁获得应用级单写者 |
| §10.1 认证根（活跃段/CommitMarker/链锚点/journalGeneration） | 认证根 = 已提交数据库事务集合 + `txn_ledger`/`commit_seq` 水位 + 当前 writer_lease、有效 Retention/EraseManifest、未决 recovery 记录；`journalGeneration` → `store_generation` | RDB 无链/段；根概念保留；用事务账本/水位证明提交边界 |
| §10.2 RetentionManifest “closure 屏障直接后继事务” | 语义保留、实现改写：manifest 事务基于 `base_commit_seq`（短读算闭包）并通过 CAS 验证提交时头仍等于 base；若不等重算；同事务写 manifest+retired 标记；不再需要“链头直接后继”物理约束 | RDB 没有 chain；单写者+同事务原子性替代逻辑直接后继；见 R-INV-17/18 |
| §10.3 快照 `appliedSeq/appliedChainHash/stateHash/retentionManifestId/closureRootHash` | 若 DB 自身为权威：不再需要“日志快照回放”；备份/导出记录 `backup_commit_seq/state_hash/schema/key`；恢复按 R-INV-22；备份不是回放根 | SQLite 事务/页层快照 + 同库权威状态；但跨文件备份/恢复有独立语义，不能沿用链锚点接受条件 |
| §10.4 分页 Merkle closure | 保留逻辑“根闭包 + closure hash/摘要”；物理从 Merkle pages 改为关系闭包表/物化闭包 + 周期校验摘要；禁止只靠 refcount 表 | 关系图可用递归 CTE/显式边表求闭包；仍需完整性校验与预算（R-INV-17/18），不能回到“引用计数表当根” |
| §10.7 Blob（默认会话内去重、大内容 blob 化） | 保留并加强：外置 blob + allocation ledger/运行根 + 先 durable 后引用；跨会话去重默认关闭；DB 行只 ref/hash/size | RDB 单行 2MB 与 WAL 限制使外置 blob 成为强制项（R-INV-06/16） |
| §10.8 隐私擦除（新日志代次/净化重放） | 语义保留；实现改为：每会话加密 DB/密钥 crypto-erasure，或净化新 DB 后原子切换并删除旧 DB 全套文件；处理 WAL/SHM/备份；审计策略变更；防复活 tombstone | RDB 无日志代次；SQL DELETE≠擦除；加密为每 store；见 R-INV-20 |
| §10.9 配额/只读 | 保留并扩展：DB+WAL+SHM+blobs+backups+temp 全计入；WAL/长读/checkpoint 是配额故障；VACUUM 需空间；只读仍可导出/删会话 | P4/P5/P8；RDB 特有 WAL/游标/备份路径 |
| §11.1 SamplingIntent | 增加 `send_armed` 提交点、`emissionHash`/`protocol binding` 绑定；无 armed 不等于已发；armed 后一律 unknown 无响应 | 见 R-3.1；v4 的可观测判据缺口需补 |
| §11.4 Rollback | 同事务、按 turnId/history_seq 边界、完整失效集、CAS epoch；不清 unknown、不改 sampledThrough | 见 R-INV-23；SQL 多表更新必须单事务 |
| §14 迁移 | 每会话存储代次改为 DB/schema 代次；迁移显式版本、备份、幂等、只读兜底；v3 切换后旧档只读；不双写 | 见 R-INV-29；RDB onUpgrade/allowRebuild 不能替代协议 |
| `INV-X10`（manifest closure 屏障内根不变） | 改为“闭包计算读快照 H 后的 manifest 写事务 CAS `current_commit_seq==H` 且根指纹不变，否则重算；不得混用旧 H 与新头” | 没有链头直接后继事务；以 commit_seq 屏障替代 |
| `INV-X12`（RetentionManifest 绑定 journalGeneration） | 改为绑定 `store_generation`/schema generation/eraseEpoch；跨代不授权删除 | RDB 对应 DB 代次/擦除代次 |

### 3.3 可删除（仅 RDB 物理提交层，不是业务语义）

- 数据帧 + 独立 CommitMarker 的双阶段写、Data Frame 自校验、payloadHash 的长度前缀编码校验。
- chainAnchor/chainHash/prevChainHash 链、跨段锚点、段头 `baseSeq/baseAnchor/writerEpoch`、同段事务、段滚动协议、坏尾截断/隔离帧级恢复、`MAX_FRAMES_PER_SEGMENT`。
- CRC-32 帧完整性、GCJ-1 作为 Journal 存储编码（**保留** research/18 的最终发射 canonicalization 与内容 hash/ID 规则）；`u64 <= 2^53-1` 若仍用 JSON 内容 hash 可保留，但 DB 整数/文本按 SQLite 类型与显式范围校验。
- `MAX_TXN_BYTES=1MiB`、`MAX_TXN_RECORDS=256` 的帧打包限制（改为 DB 事务/行/批大小预算；大结果 blob 阈值保留）；`SEGMENT_MAX_BYTES`、`MAX_QUARANTINED_BYTES`。
- group commit 的“连续 chainAnchor/独立 CommitMarker”物理规则（改为 SQLite 单事务合批 + 每逻辑事务账本行；batches 语义见 R-INV-04）；“所有 txn 共用批次前锚点”类反例不再适用。
- 快照 `appliedChainHash ∈ retained chainAnchors`、`appliedSeq 必为 CommitMarker seq` 等帧链接受条件（若 DB 自身权威，快照回放不再是恢复路径；备份恢复按 R-INV-22）。
- “Merkle closure pages 作为日志段截断/回放根”的物理实现（保留逻辑闭包摘要/验证）；跨进程文件锁禁用写者（改 lease 后仍要求单 writer）。
- v4 §6.1 safeCut “不跨越未闭合 journal 事务”改为“不跨越未确认提交/CommitUnknown 事务”；物理“同段/帧”删除。

### 3.4 哪些机制 RDB 反而更危险（v4 有、RDB 裸用会坏）

| # | 危险机制 | v4 旧协议如何挡住 | RDB 裸方案为何更危险 | 必须补充 |
|---|---|---|---|---|
| D1 | `allowRebuild` 自动重建 | 坏尾隔离/只读、保留前缀与恢复根 | 损坏时静默清空整库，账本/未决意图/审计全失；重建后自动重试外部副作用 | R-INV-28：权威库禁 rebuild；只读+备份恢复 |
| D2 | SQL DELETE/VACUUM 当擦除 | 新日志代次净化、派生副本/tombstone、诚实文案 | WAL/SHM/空闲页/备份仍含明文；整库 key 不能选择性擦；SQL 删除看似干净 | R-INV-20：per-conversation key crypto-erase/净化新库；删除≠擦除 |
| D3 | 长读/未关 ResultSet | 有界句柄/段、日志扫描/截断预算 | WAL 不能 checkpoint→14800047 让全库写失败；游标泄漏/长查询拖垮存储 | R-INV-05/21：短读分页、finally close、WAL 配额/只读 |
| D4 | 唯一写连接 + 单库 | 每会话独立 sequencer，压缩锁外准备，帧事务有界 | 压缩/GC/迁移占写连接，SendArmed/工具回执排队秒级；多会话 14800048；未知窗口扩大 | R-INV-04/26：actor、短事务、关键写优先、拆库 |
| D5 | 单行 2MB 限制/WAL 页放大 | 256KiB payload、blob 外置、事务字节上限 | 大工具结果/媒体 TEXT 写读失败 14800012；每页写放大；WAL 爆 | R-INV-06/16：大对象强制外置 blob |
| D6 | 异步 `beginTransaction/createTransaction` 跨 await/线程 | 同步无 await reducer + 不可变 SealedTxn | `await` 期间其他写绕过事务、跨线程报错、部分成功；事务对象跨任务误用 | R-INV-26/04：actor 专属短事务，不跨 await/任务 |
| D7 | 默认不加密；每 store 单 key | 默认隐私域/派生副本/密钥销毁承诺边界 | DB/WAL/SHM/备份默认明文；整库 key 无法选择性擦；硬编码/丢失 | R-INV-30/20：encrypt+HUKS/Asset，per-conversation key，覆盖 WAL/备份 |
| D8 | 外键 cascade / `REPLACE` / `NOT EXISTS` | 根闭包与显式 retired 授权；引用计数不是根 | FK/REPLACE 会删掉仍被旧 checkpoint/audit/unknown 根引用的共享对象；cascade 静默丢失 | R-INV-17/25：显式 closure/manifest + object ledger；共享对象 RESTRICT |
| D9 | 回执丢失/commit 错误语义 | CommitUnknown 日志裁决、禁止复用/回滚 live | 异步 API 错误被当“失败”→盲重试；无账本无法区分子事务是否提交；回调乱序污染缓存 | R-INV-02/03：txn ledger + CAS + 按 commit_seq |
| D10 | 多进程/多 Ability 靠 SQLite 锁 | 单进程单 Ability 单 writer 基线；无锁禁多进程写 | SQLite 只页锁、`beginTransaction` 明确不支持跨线程/进程；两 writer 重复发请求/水位；后台回收句柄失效 | R-INV-26/27：持久 lease+fencing，IPC，启动/resume 恢复 |
| D11 | 备份/迁移/恢复被当普通文件操作 | 快照绑定链锚点/闭包/代次；迁移顺序/不混跑；tombstone 防复活 | restore 可复活已擦/已回滚内容、丢失 armed/intents；onUpgrade 破坏性/不可重入；旧 App 开新库 | R-INV-22/29：显式备份元数据、恢复对账、迁移只读兜底 |
| D12 | 单库故障半径 | 每会话 Journal/代次；坏尾隔离 | 14800011 一损俱损全部会话；整库恢复回滚所有会话；整库 key 销毁全部不可读 | R-INV-28/30 + §1.7 R-7.4：按会话/隐私域拆库，或明示/实测接受全局风险 |

---

## 4. 总裁决与证据门槛

### 4.1 最终裁决

**可行但有条件。** 更精确地说：

1. **RDB 替换的是物理提交与恢复层**（帧/CommitMarker/链/段/坏尾/Merkle 日志页/自写目录持久性），这部分删除是合理的、可降低证明面，前提是 C4/C8/C10/C12 的真机证据齐全。
2. **RDB 不能替换 v4 的逻辑协议**：Accepted/Materialized/Sampled 分离、pending directive、工具批次屏障、DeliveryUnknown/ToolOutcomeUnknown 分域、branch 命名空间投递水位、WorkingMemory availability/support、压缩候选 CAS、最终发射指纹与 reasoning 绑定、保留授权/隐私策略，全部要保留并落到 schema/事务/CAS/约束/投影/恢复中（§2 R-INV + §3 去留表）。
3. **“单写者同步 reducer + 异步 RDB”必须重写为写者 actor 闭环**：reducer 不能在未提交状态上做不可逆裁决，也不能在 commit 前产生外部副作用；命令排队或合批，提交结果确认后才 apply/ack/send/execute；CommitUnknown 由 `txn_ledger` 查账本，不盲重试（R-INV-01–04、R-INV-26）。
4. **不允许 DB + Journal 双权威双写**：若 RDB 证据门槛不过，整体留在 v4 Journal；若部分过，不得混用两个权威（会把确定性问题变成分布式事务问题）。
5. **v4 §16 已否决方案全部继续生效**；另追加 RDB 否决项：
   - 权威库 `allowRebuild:true` 或损坏自动重建；
   - 在 commit 确认前发请求/跑工具/显示 accepted；
   - 用 `beginTransaction`/`RdbStore` 跨线程/跨 await 持有事务；依赖 SQLite 页锁替代单写者；
   - 外键 cascade/`NOT EXISTS`/`INSERT OR REPLACE` 作为 GC/更新授权；
   - SQL DELETE/VACUUM 宣称隐私擦除；
   - 默认不加密、硬编码 key、备份不处理；
   - 把 RDB 默认 WAL/FULL、线程安全、外键约束当作正确性证明；
   - 单库承载全部会话且无每会话恢复/加密/隔离设计，却宣称可选择性擦除或单会话故障隔离。

### 4.2 进入实现前必须拿到的证据（未满足 → 不进入内核）

| 编号 | 需要证据 | 对应风险/反例 | 通过标准（建议） |
|---|---|---|---|
| E1 | 目标 API/真机 `createTransaction`/`commit` SQLite 持久性、错误语义、电源故障/杀进程注入；WAL+FULL 默认行为 | R-1.2, P8/P9 | 断电/杀进程后账本裁决 100% 正确；提交错误分类为 committed/not committed/unknown；不依赖文件复制快照 |
| E2 | `allowRebuild=false` + 14800011 行为；手动备份/恢复 API、加密备份、WAL/SHM 是否进入备份、自定义备份路径 | R-8.1, R-8.2, P5 | 能稳定拒绝重建、保留现场；备份恢复可验证/可对账；有自动/手动测试 |
| E3 | 单条 2MB 上限/14800012 实际边界；大 TEXT/BLOB 与外部文件阈值；UTF-8/二进制/ResultSet | R-4.3, P3 | 行 payload 预算（≤256KiB 建议）全路径强制；工具结果外置；负向测试失败可见 |
| E4 | WAL 默认上限、checkpoint 行为、14800047、长读/ResultSet 泄漏、`VACUUM`/空间回收、配额统计 | R-4.3, R-5.5, P4 | 游标必关、长读测试不阻塞写；WAL 增长可监测；满盘进入只读而非删根 |
| E5 | 单库连接模型（4 读+1 写/2s 超时口径）、`createTransaction` 单写事务、14800024/14800048、多线程/多进程/多 Ability/后台回收句柄 | R-7.1–7.4, P1/P2/P7 | 单 actor 下无锁超时；多 Ability/进程只走 IPC/lease；恢复测试通过 |
| E6 | 加密：`encrypt:true` 后 WAL/SHM/备份/临时文件是否加密；密钥由 HUKS/Asset 托管/轮换/丢失；每 store key 的隔离边界 | R-9.1/9.2, P6 | 静态文件无明文；per-conversation key 可选；备份可恢复且不泄密 |
| E7 | 擦除：SQL DELETE/VACUUM 后静态残留取证；每会话加密 DB 或每域密钥的 crypto-erasure；备份/云备份/缓存覆盖；`VACUUM`/`secure_delete`/checkpoint 能力 | R-5.2, R-9.2 | 明文残留可复现并被协议覆盖；文案与实现能力匹配；无“DELETE 即擦除” |
| E8 | schema 迁移：onUpgrade/version 行为、失败/中断/未知新版本、旧 App 打开、回滚、迁移事务性；备份先于迁移 | R-8.3 | 迁移可重入、失败只读、旧 App 拒绝写；shadow/对拍范围明确 |
| E9 | 性能/成本：240+ 步、10 次压缩、并发工具、多次重启；commit P50/P95/P99、WAL 增长、电池/闪存写、事务大小、DB 打开数/内存 | R-10.1–10.3, R-7.4 | 合批/拆库/外置后达标；不靠关 synchronous/无限 WAL；成本账入三账 |
| E10 | 进程模型：UIAbility/ExtensionAbility/WorkScheduler/后台任务的真实进程/线程与冻结/回收模式；RDB 句柄生命周期 | R-7.1/7.2, P7 | 每个可能写者都被 actor/lease 覆盖；冻结/恢复测试不自动重发 |
| E11 | SQL 能力：`CHECK`/部分唯一索引/`FOREIGN KEYS` 默认与显式开启/触发器/STRICT 表/事务保存点；参数化查询/raw SQL 边界 | R-6.3, R-9.3 | 语义不变量有写路径+约束+verifier；不依赖未证实默认（FK 可能默认关） |
| E12 | 备份范围：应用数据备份框架/系统备份是否包含 RDB/WAL/自定义备份；自动备份仅系统应用；恢复时密钥/binary | R-5.2, R-8.2, P5 | 明确哪些副本存在、如何删除/加密/恢复；擦除覆盖全部 |

### 4.3 最小验收测试（把反例变成可失败用例）

1. **故障注入**：在 SendArmed 提交前/后、Intent 提交前/后、commit 返回前/后、ack 丢失、rollback 中、GC unlink 前杀进程/断电；恢复后查账本，断言无重复发送/工具副作用、无未记录 accepted、unknown 状态正确。
2. **组合状态机**：DeliveryUnknown × open batch × rollback × compaction install × 新 accepted × model switch × 工具完成；穷举/模型检查输出无 `CanSample` 违反、无旧 branch 复活、无水位跨洞。
3. **关系闭包/GC**：多 root（旧 checkpoint、旧 branch、audit、pending unknown、accepted 输入）+ 共享 blob；执行 GC 前后快照，断言闭包内对象永不删；cascade/REPLACE 负对照必须失败。
4. **support/availability**：擦除/省略/丢失证据三路径，断言同事务级联、投影不出现 supported/passed 的不可用证据；负对照（真 quote 错结论、截断例外）仍须失败。
5. **大结果/WAL**：2MB+ 工具结果、连续 1000 次 commit、未关 ResultSet 负对照；断言外置 blob、无 14800012/14800047、WAL 有界或进入只读。
6. **损坏/迁移/备份恢复**：14800011 注入（allowRebuild false）、迁移中断、旧备份恢复（含擦除后/armed 后）；断言只读/显式恢复/无复活。
7. **多写者/冻结**：两个 Ability/进程/线程同时写、后台冻结与回收、旧句柄复活；断言 lease fencing 拒绝旧 epoch，不出现双 SendArmed/双水位。
8. **成本**：240+ 步/10 压缩/多次重启的 P50/P95/P99、WAL/DB/blob 大小、commit 次数、电量估算；与 v4 Journal 方案及反事实压缩基线对照。

---

## 5. 对主线的精炼回报（给 lead）

- **总体**：RDB 方案“可行但有条件”，不是无条件替代；有条件删物理 Journal 协议，逻辑 v4 必须全保留；若 C1–C12 不齐则不可行，且禁止 DB+Journal 双权威。
- **最高优先级 P0 组合反例**：
  1. `R-1.1/R-1.2`：commit 前发送/工具/显示 accepted；commit 报错但已提交后盲重试 → 重复输入/重复扣费/重复 shell 副作用。必须 durable-before-effect + `txn_ledger` 查账本（R-INV-01/02/03）。
  2. `R-3.1`：Intent committed 后“发送前”崩溃无法本地区分是否已发；必须在发送前提交 `SendArmed`；armed 后无响应（包括真正 send 前死掉）一律 `DeliveryUnknown` 永不自动重发；未 armed 才可安全重发。RDB 不能消掉此边界（R-INV-11）。
  3. `R-2.1/R-2.2`：旧压缩候选晚到覆盖 rollback/新 manifest，或旧 WorkingMemory 快照吞掉生成期间的新硬约束。安装必须 CAS base 元组 + 合入 pending directive 或拒绝（R-INV-07/08）。
  4. `R-4.1/R-4.2`：工具在 intent commit 前启动造成重复副作用；完成回执按插入顺序落成历史顺序/结果先于调用/重复结果。Intent commit 后再执行、完成与历史分表、封口按 call_index 显式 history_seq（R-INV-14/15）。
  5. `R-5.1/R-5.2/R-8.1`：FK cascade/`NOT EXISTS`/REPLACE 当 GC 删根；SQL DELETE/VACUUM 当擦除（WAL/备份/密钥）；`allowRebuild:true` 损坏自动清空整库。显式 closure+manifest+object ledger；per-conversation key crypto-erase；权威库 allowRebuild=false、只读保留现场（R-INV-17/20/28）。
  6. `R-6.1/R-6.2/R-6.3`：rollback 分多事务半失效；branch 无命名空间旧 evidence/响应污染新 branch；只改 evidence availability 留下 supported/passed。单事务完整失效+CAS、每行 branch/lineage、同事务级联（R-INV-19/23/24）。
  7. `R-7.1/R-7.2`：多 Ability/线程各写 RDB，`beginTransaction` 跨线程/长 await；冻结/杀进程旧句柄失效后自动重发。唯一 writer actor + 持久 lease/fencing epoch；启动/resume 重建句柄、对账 unknown（R-INV-26/27）。
  8. `R-4.3/R-4.4`：>2MB 单行失败、ResultSet 泄漏/WAL 14800047、长压缩事务阻塞回执。大结果外置 blob；短读分页、finally close；关键写不被大事务阻塞（R-INV-05/06/16/21）。
- **v4 去留一句话**：保留 §3–§7、§11–§13 全部逻辑不变量与 §14–§15 迁移/验证纪律；改写 §8/§9 的 Journal 物理提交为写者 actor+RDB 事务+txn_ledger+CAS；删除帧/CommitMarker/链/段/坏尾/Merkle 日志页/GCJ-1 存储编码；`INV-X10/X12` 改写为 commit_seq 屏障与 store_generation。RDB 更危险清单见 §3.4 D1–D12。
- **证据门槛**：E1–E12；在目标真机上未验证前不得进入应用内核。最优先实验：E1 commit 错误/断电、E2 allowRebuild/14800011/备份、E5 多线程/多进程/冻结、E6/E7 加密与擦除静态残留、E9 240 步成本。

---

## 附：外部平台资料（检索摘要，非实现依据）

- [HarmonyOS RdbStore 接口文档（beginTransaction/加密参数/2MB 限制）](https://developer.huawei.com/consumer/en/doc/harmonyos-references/arkts-apis-data-relationalstore-rdbstore)
- [HarmonyOS Transaction 接口文档（createTransaction、一次仅一个写事务、14800024）](https://developer.huawei.com/consumer/en/doc/doccenter-references/api/arkts-apis-data-relationalstore-transaction?docScope=all)
- [华为开发者问答：关系数据库无法使用事务（beginTransaction 不支持多线程/多进程）](https://developer.huawei.com/consumer/cn/forum/topic/0203170590878323822)
- [华为开发者问答：RDB 通过 getRdbStore 报 14800011（损坏/备份/重建）](https://developer.huawei.com/consumer/cn/forum/topic/0204192989112756588)
- [华为开发者问答：RDB 多线程写入偶发失败/串行化与唯一写连接](https://developer.huawei.com.cn/consumer/cn/forum/topic/0204231969455413851)
- [华为开发者问答：RDB 在 HarmonyOS NEXT 事务多线程锁等待/14800048](https://developer.huawei.com.cn/consumer/cn/forum/topic/0204233047935319284)
- [华为开发者问答：RDB 大量批量插入事务过大/分批事务与 WAL 调优/14800047](https://developer.huawei.com/consumer/cn/forum/topic/0207229452627355022)
- [RDB 查出来是空、写完读不到、开库报 14800011：结果集游标、事务边界与加密参数六个卡点](https://developer.huawei.com/consumer/cn/blog/topic/03233424403816358)
- [Database Backup and Restore（手动/自动备份与 allowRebuild）](https://developer.huawei.com/consumer/en/doc/harmonyos-guides-V13/data-backup-and-restore-V13)
- [What should I do if the size of the WAL file in the RDB is abnormal（14800047）](https://developer.huawei.com/consumer/en/doc/doccenter-dev-faq/faqs-local-database-management-34?docScope=all)
- [Stage 模型下 UIAbility 后台被回收/RdbStore 句柄异常 14800014/14800015](https://developer.huawei.com/consumer/cn/forum/topic/0204232219589875968)
- [RDB 加密配置与 CryptoParam 示例（官方 RdbStore 文档）](https://developer.huawei.com/consumer/en/doc/doccenter-references/api/arkts-apis-data-relationalstore-rdbstore?docScope=all)

本地必读/引用材料：

- `.tmp/worktrees/context-engineering/docs/context-engineering/design/13-coherent-v4-architecture.md`
- `research/14-persistence-root-closure.md`、`15-tool-sampling-barrier.md`、`16-delivery-unknown-rollback-branch.md`、`17-journal-format-commit-protocol.md`、`18-final-emission-protocol-binding.md`、`20-adversarial-v4-review.md`、`25-working-memory-support-verifier.md`、`27-stage-conclusion-handoff.md`

> 本文件只做了独立对抗设计与证据梳理，没有修改 v4 主线或实现；v4 的最终取舍、是否升级为 v5 架构、以及 E1–E12 的实测立项，由主线/用户裁决。

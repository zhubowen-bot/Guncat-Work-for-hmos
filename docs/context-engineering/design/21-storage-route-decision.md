# 设计 21 — 存储路线裁决：以 HarmonyOS RDB/SQLite 为唯一权威事务内核

时间：2026-12-31 UTC
性质：架构裁决记录（Round 1）。本文件只做路线裁决，不授权直接编码应用内核；后续 v5 架构必须据此重写存储、事务、恢复与保留章节。
状态：**存储路线裁决（v8 已落地；恢复/副作用细则以 design/35 与 `ContextActor`/`ContextKernel` 为准）**。本节 3.2 关于恢复期 effect 的旧表述已按 v8 安全协议修正。
被取代：`design/13-coherent-v4-architecture.md` §9（自建 Journal 帧格式/CommitMarker/段/链）与 §10（Merkle closure/RetentionManifest 作为普通 GC 唯一授权）在本文生效后作废；§3-§8、§11-§13 的逻辑裁决在通过 v5 复审前继续有效。`design/13` 正文保留，稍后加 superseded 标记并指向本文。

---

## 0. 裁决

**采用 HarmonyOS `@ohos.data.relationalStore`（RDB，底层 SQLite，默认 WAL + FULL）作为上下文内核的唯一权威事务存储，并采用“每会话一个独立 store（`ctx_<conversationId>.db`）+ 每会话独立 writer actor/提交器”的隔离单元。放弃自建二进制帧日志（数据帧 + CommitMarker + CRC + 链哈希 + 段滚动 + Merkle closure）作为提交协议。**

隔离单元的理由（来自 `research/31` 的 R-INV-20/28/30 与 D12）：单库损坏会一损俱损全部会话；整库加密 key 无法选择性擦除单个会话；单写连接上一个会话的大事务会阻塞其他会话的关键回执。每会话 store 使故障、配额、加密/擦除与写入阻塞的爆炸半径限制在一个会话内。**会话目录/擦除墓碑**放在独立的小型 `ctx_catalog.db`（只存 conversationId、schema/版本、擦除状态与不可恢复摘要，不存对话内容）；同一会话在任一进程中只允许一个 writer actor；跨会话不共享上下文行或加密 key。

裁决不是“RDB 等于完全可证明”，而是：自建 Journal 把提交协议、持久性证明、坏尾恢复、GC 授权闭包全部压在应用代码上，而平台仍缺少目录 fsync 等关键原语；RDB 由系统提供 SQLite 事务、WAL/FULL 默认落盘、崩溃回滚、唯一约束与查询裁决，能把证明面缩小到“事务语义 + 命令幂等 + 状态机不变量”，同时用单写者串行提交器弥补 JS 异步与数据库事务之间的缝隙。后者仍需系统级模型验证与真机实测，但可证明边界远清晰于自建帧格式。

**保留的逻辑资产**：v4 的三序列、工具批次屏障、DeliveryUnknown、Rollback/Branch、ReplacementManifest、WorkingMemory 权威边界、最终发射双哈希、三本账与验收矩阵。它们与存储载体正交。

**作废的机制**：Journal 帧/CRC/CommitMarker/chainHash/segment/writerEpoch/GCJ-1 规范；`CommitUnknown` 靠 journal 裁决；`RetentionManifest + closureHash + Merkle page` 作为普通 GC 删除授权；`journalGeneration` 跨代次授权；同步 reducer 直接写 journal sequencer 的模型（改为“串行提交器 + 纯同步归约 + RDB 事务”）。

---

## 1. 为什么推翻自建 Journal

### 1.1 v4 自建 Journal 的证明负担

v4 §9/§10 要求应用自己证明：

- 每个事务的帧序列 + 独立 CommitMarker + CRC + 完整 64B header 链哈希；
- 段滚动、同段事务、跨段锚点、writerEpoch；
- 坏帧即停、坏尾隔离后才能 append；
- 短写/部分写/fsync 失败后的 CommitUnknown 裁决，禁止复用 txnId；
- 传递闭包、分页 Merkle closure、RetentionManifest 直接后继、代次规则、隐私擦除新代次；
- V0 16 case 之后还有 V1 几十个双端同源向量，未完成前禁止真实文件 IO 接线。

这些工作的目的，是用应用代码在普通文件之上重新实现一个数据库的提交与空间管理协议。上一阶段自己的取证已确认：HarmonyOS SDK 提供 `fsync/fdatasync`，但没有找到显式目录 fsync；文件同步不能证明新目录项或 rename 覆盖已持久。也就是说，自建 Journal 最关键的持久性前提在平台层就无法闭合，只能靠“先截断再 append”等保守策略和真机假设。

### 1.2 RDB 提供的已声明能力（证据）

| 结论 | 证据等级 | 来源 |
| --- | --- | --- |
| RDB 底层使用 SQLite，支持事务、索引、视图、触发器、外键、参数化查询 | 官方文档明示 | OpenHarmony 官方文档《通过关系型数据库实现数据持久化 (ArkTS)》<https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/database/data-persistence-by-rdb-store.md> |
| 系统默认日志方式 WAL，默认落盘方式 FULL | 官方文档明示 | 同上 |
| 常驻 4 读连接 + 1 写连接；同一时间只能有一个写操作；无可用写连接时等待 | 官方文档明示 | 同上 |
| ArkTS 侧基本类型 number/string/二进制/boolean；建议单条数据不超过 2M，超出可能插入成功读取失败 | 官方文档明示 | 同上 |
| 没有显式 flush API；“数据插入即保存在持久化文件” | 官方文档明示 | 同上 |
| `createTransaction(options?: TransactionOptions)` 返回事务对象，支持 DEFERRED/IMMEDIATE/EXCLUSIVE；`transaction.execute/insert/update/delete/querySql` + `commit/rollback`；目标 SDK API 14+ | SDK 类型定义 + 官方文档 | `C:/Program Files/Huawei/DevEco Studio/sdk/default/openharmony/ets/api/@ohos.data.relationalStore.d.ts`；官方开发步骤示例 |
| 同一 RdbStore 同时只支持一个写事务；有未释放写事务时创建 IMMEDIATE/EXCLUSIVE 事务返回 14800024 | SDK 注释 | 同上，`createTransaction` 注释 |
| 旧 `beginTransaction()/commit()/rollBack()` 为同步式包装；新事务对象为异步 API | SDK 类型定义 | 同上 |
| 数据库加密（store 级 `encrypt`/`cryptoParam`/`rekeyEx`）、`backup/restore`、`isReadOnly`、`allowRebuild`、`customDir`、`rootDir` | SDK 类型定义 | 同上 |
| WAL 文件超限错误 14800047；数据库损坏 14800011 等错误码 | SDK 注释 | 同上 |

补充证据（`research/29-rdb-platform-evidence.md`，OpenHarmony `distributeddatamgr_relational_store` master 源码 + SDK + 官方文档）：

| 结论 | 证据等级 | 来源 |
| --- | --- | --- |
| 连接池：4 读 + 1 写；写等待/事务等待默认超时 2s（`sqlite3_busy_timeout(2000)`、writeTimeout/transactionTimeout 2s、readTimeout 1s）；同时最多 4 个事务对象 | 源码明示 + SDK | `research/29` §2-§4 |
| WAL 自动 checkpoint 100 页（page_size 4096）；WAL 默认上限 512MB（native 可调 [512MB, 2GB-1]，ArkTS StoreConfig 无字段）；WAL warning 256MB / start checkpoint 20MB | 源码明示 | `research/29` |
| `execute()` 白名单仅 DDL/INSERT/UPDATE/DELETE/REPLACE 映射/PRAGMA；SELECT 用 querySql；BEGIN/COMMIT/ROLLBACK 由事务对象管理；VACUUM 不在白名单 | SDK + 源码/官方文档 | `research/29` §7 |
| `execute` 返回值：INSERT=rowid 或 -1、UPDATE/DELETE=changes、单列 PRAGMA=值；可据此做 CAS（changes==1） | SDK + 源码 | `research/29` |
| **外键默认 OFF 且每连接配置，OpenHarmony Configure 未见开启 `PRAGMA foreign_keys`；事务内切换 no-op → 设计不得依赖外键** | SQLite 官方 + 源码 | `research/29` §7 |
| `PRAGMA user_version` 可读写；官方示例在单事务内 DDL + `PRAGMA user_version = N` 后 commit；`quick_check/integrity_check` 可启动探针 | SDK + 官方文档 | `research/29` |
| `secure_delete` 默认通常 off、OpenHarmony 未配置；VACUUM 不在 execute 白名单 → SQL DELETE 不能宣称擦除 | 源码 + SQLite 官方 | `research/29` |
| **SQLite WAL-reset bug 存在于 3.7.0–3.51.2，3.51.3 修复**（3.44.6/3.50.7 回移）；条件为同库 ≥2 连接并发写/checkpoint，概率低但可损坏；OpenHarmony 定制 SQLite 版本/修复状态未证实 | SQLite 官方 wal.html | `research/29` §5；真机 T02 必测 |
| HarmonyOS RDB 默认 WAL+FULL、无 flush API 是官方明示；**commit 返回后进程被杀/掉电是否保留在 HarmonyOS 上未实测** | 官方文档 + SQLite 机制强推断 | `research/29` §5；禁止宣称已证明 |

### 1.3 宿主 SQLite 真实探针（已执行）

脚本：`evidence/lab/rdb_host_crash_probe.mjs` + `run_rdb_host_crash_probe.sh`
结果：`evidence/lab/rdb_host_crash_probe.result.txt`
环境：Node v25.2.1 内置 `node:sqlite`（SQLite 3.50.4），宿主机文件系统；`PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL`。

结果：

| 探针 | 结果 |
| --- | --- |
| 事务中（BEGIN IMMEDIATE 后插入，未 COMMIT）被 SIGKILL | 重开数据库：行不存在，`PRAGMA integrity_check = ok`，journal_mode = wal |
| COMMIT 返回后、进程仍驻留时被 SIGKILL | 重开数据库：行存在（v=2），integrity ok |
| 两连接陈旧版本 CAS `UPDATE ... WHERE id=? AND version=?` | 第一个 changes=1；陈旧版本 changes=0，当前版本=1 |
| 写事务持有期间第二连接 `BEGIN IMMEDIATE` | 立即报 SQLite 错误（默认无等待） |

证据等级：**宿主 SQLite 语义已验证**；HarmonyOS RDB 的进程强杀/后台冻结/跨 API 行为仍需真机验证，不能把宿主结果直接宣称成设备结果。

---

## 2. 候选方案比较

| 维度 | A 自建帧日志（v4） | B RDB 事务内核（本文） | C 文件日志 + RDB 索引混合 |
| --- | --- | --- | --- |
| 原子提交 | 自己实现帧 + CommitMarker + fsync/截断协议；无目录 fsync 证据 | SQLite 事务，WAL/FULL 默认；平台文档声明无 flush API 且写入即持久化语义 | 两套权威之间需要桥接，原子性跨文件不可能 |
| 崩溃恢复 | 自研坏尾/坏帧/CommitUnknown/段锚点 | SQLite 自动前滚/回滚；应用只做命令级幂等与状态恢复 | 双写不一致风险 |
| 查询与裁决 | 全量扫描日志重建 | SQL 索引/唯一约束/事务内查询 | 复杂 |
| 保留/GC | Merkle closure + RetentionManifest 直接后继 + 代次 | 引用表/SQL 事务内 mark-sweep，写 gc_run 审计 | 日志段截断仍需自研 |
| 体积/性能 | 全量 JSON 序列化 + 多份快照 | 行级更新、索引、BLOB；受 2M/行与 WAL 上限约束 | 不确定 |
| 证明面 | 巨大（编码/哈希/文件系统/竞态） | 中（事务协议 + 归约正确性 + 平台实测） | 最大 |
| 结论 | 淘汰 | **采用** | 淘汰（拒绝双权威） |

---

## 3. RDB 内核的提交协议（替代 v4 §9）

### 3.1 单写者串行提交器（Committer）

每个数据库只有一个提交队列（单进程、单 Ability、单实例）。所有修改上下文状态的操作都是命令，统一进入队列：

```
submit(command)
  -> FIFO queue
  -> 同步 pure reduce(committedView, command) -> TransitionResult {
         rowOps: SqlOp[],         // 本事务内全部 SQL
         events: EventDraft[],    // 审计事件（同事务写入 events/commands）
         nextViewDelta: ...,      // 仅提交成功后应用
         effects: Effect[]        // 仅提交成功后派发（网络、工具、UI）
       }
  -> createTransaction({transactionType: IMMEDIATE})
  -> 依次执行 rowOps（全部参数化 SQL，使用事务对象）
  -> commit()
  -> 成功：应用 nextViewDelta；dispatch effects
  -> 失败：rollback；不应用内存、不派发 effects；向调用方返回明确失败
```

硬规则：

- **R-01** 归约必须在队列轮到时基于已提交视图同步完成，禁止在归约里读取异步外部状态。
- **R-02** 一个命令只对应一个 RDB 事务（除非命令显式分批且每批独立幂等；第一版不采用分批）。
- **R-03** 事务内禁止外部 I/O、网络、工具执行、长计算、等待用户；只允许参数化 SQL 与小幅 JSON 序列化。事务保持短。
- **R-04** 提交成功前，内存不可见新状态；UI/模型请求/工具执行只能看到已提交视图。
- **R-05** 任何产生外部副作用的执行（发送模型请求、启动工具）都只能在对应意图事务提交成功之后派发。派生失败不回滚已提交状态，而是走对应失败转移命令。
- **R-06** 每次成功提交在 `commands` 与 `events` 中留下审计记录；命令携带唯一 `command_id`（主键），重复提交必须幂等返回原结果，不得重复执行。
- **R-07** 关键行更新使用 CAS 防御：`UPDATE ... WHERE id=? AND version=?`，断言 changes=1，否则回滚并按冲突处理（即使单写者也保留，防视图/数据库分叉）。
- **R-08** 队列深度有界；满时背压/拒绝并告知调用方，禁止丢命令或调用方绕过队列直写数据库。
- **R-09** 读路径走已提交内存视图或独立只读查询（RDB 读连接）；任何读到的结果不得反向修改权威状态。
- **R-10** 禁止 `allowRebuild=true`（异常时静默删库重建）；禁止应用代码设置 `synchronous=OFF/NORMAL`、关闭 WAL、或修改持久性参数。存储异常必须显式进入恢复/只读流程。

### 3.2 提交结果未知（替代 v4 CommitUnknown）

`commit()` 返回错误或连接异常时，事务可能已提交也可能未提交。处理协议：

1. 提交器立即冻结队列与所有新写命令，设置 store 状态 `uncertain`；不再派发该命令 effects。
2. 关闭/丢弃疑似连接，重新打开同一数据库（或重新查询）。
3. 用 `txn_ledger.txn_id` 主键查询（并校验 payloadHash）：存在即已提交，按提交成功返回已持久化结果/重建视图；**v8 恢复协议禁止重放或补派 `SendRequest`/`StartToolCalls` 等网络/工具外部副作用**，响应丢失时依据 ledger 对账已提交事实并保守封口，不自动重新发送；不存在即未提交，按失败处理；存在但 payloadHash 不同 → 冲突，进入只读/告警。当前实现见 `ContextActor.submit` 与 `ContextKernel.recoverOnOpen` / design/35。
4. 若数据库无法打开、完整性检查失败或查询本身失败：进入 `storage_error` 只读状态，UI 明示，禁止自动重试写事务、禁止清库重建；提供备份恢复/导出。
5. 恢复后重复启动不得再次执行同一命令；`txn_id` + payloadHash 幂等保证。

不变量 **R-INV-1**：任何命令要么整个事务生效且被 `commands` 记录，要么完全不生效；不存在半生效状态。
不变量 **R-INV-2**：`uncertain` 期间不得派发任何外部副作用或接受新写。

### 3.3 幂等与副作用边界

- 外部副作用只有两类：模型请求发送、工具执行/工具副作用。它们由提交成功后的 effects 触发，并各自先写意图（attempt armed / tool call executing）。
- 应用崩溃在意图提交后、副作用发生前，恢复按保守语义处理（可能发生 → unknown），这正是 fail-closed 成立的地方。
- 应用崩溃在副作用之后、结果提交前，同样 unknown；结果可事后人工/外部确认。

---

## 4. 权威状态表（初稿，v5 细化）

权威 store：`ctx_<conversationId>.db`，每个会话一个，使用主 Ability 的单一 Context 打开；`ctx_catalog.db` 仅存会话目录与擦除墓碑。数据库加密：`encrypt: true` + 应用托管的每会话密钥（HUKS/Asset 托管；`CryptoParam.encryptionKey`）；密钥随会话擦除而销毁（crypto-erasure，真机验证项）。单会话内部禁开 `allowRebuild`。

建议表（具体 DDL 与列在 v5/后续设计文档冻结）：

- `meta` / `PRAGMA user_version`：schema 版本、`writer_epoch`、`next_input_seq` 等。（**不依赖外键约束**；使用 UNIQUE/CHECK/PRIMARY KEY + 应用同事务引用校验；需要删除的对象不使用 cascade/REPLACE。）
- `txn_ledger`：每次写事务一行（`commit_seq` 自增 PK、`txn_id` 唯一、`command_type`、`payload_hash`、`actor_epoch`、结果摘要），与业务行同事务写入；CommitUnknown 时用它裁决。`events` 按 `txn_id` 关联审计。
- `conversation_state`：当前 branch、run generation、compactRequested、forceCompact、compactBlocked、status、state_version。
- `branches`：parent/forkSeq/headSeq/version/epoch/currentManifestId/deliveredSeq/state。
- `payloads`：有界内容（文本/二进制/外部 spill 路径），单行受 2M 约束；超限内容写工作区 spill 文件并只存引用 + 摘要。
- `items`：不可变历史项（user_message / assistant_message / tool_result 等），meta_json 保存工具调用、协议绑定、inputId/batchId/callId。
- `branch_items(branch_id, seq, item_id)`：branch 内连续历史；fork 时在事务内复制前缀链接；items 不可变可共享。
- `inputs`：mailbox（clientMessageId 唯一幂等，accepted/materialized/cancelled/orphaned）。
- `attempts`：每次模型调用（turn/summary/other），含 prepared/armed/...状态、projection 绑定、usage/cost/duration。
- `compaction_jobs`、`working_states`、`manifests`：压缩任务、宿主权威工作状态快照、替换清单。
- `tool_batches`、`tool_calls`：执行意图、完成回执、封口状态与结果引用。
- `txn_ledger`、`events`：事务账本、命令幂等与审计事实（替代原 `commands` 表名）。
- `recovery_runs`、`gc_runs`：恢复与丢弃审计。

写事务协议补充（R-INV-01/02/03/04/26）：

- 线性化点：writer actor（提交器）在事务前基于 committed snapshot 完成同步 reduce；**commit 回执确认成功**后才发布新视图、ack UI、派发外部副作用。等待 commit 期间到达的新命令排队，不得基于未提交状态做不可逆裁决。
- 每事务写入 `txn_ledger` 行（`txn_id`、payloadHash、`commit_seq`）；同库重开后的账本查询是 CommitUnknown 的唯一裁决依据。`txn_id` 存在但 payloadHash 不同 = 冲突，进入只读/告警。
- 事务只做短 SQL；禁止事务内 await 模型/工具/网络/文件删除/大扫描；大结果外置 blob；关键 effect-gating 写优先。
- actor 启动/恢复/从后台恢复时重建 RdbStore 句柄并抢占新 `writer_epoch`；旧 epoch 的迟回调被拒绝；`armed`/执行意图无回执按 unknown 裁决（见 v5 §11）。
- 权威会话库禁止 `allowRebuild`；14800011/损坏 → 只读、保留现场、显式备份恢复，不自动删库重建。
- `RdbStore`/`Transaction` 对象不跨线程/任务共享；所有 SQL 访问经 writer actor；`beginTransaction` 仅作兼容，不用于并发；`createTransaction(IMMEDIATE)` 只在 actor 内、短事务、异常路径必 rollback/close。

不变量 **R-INV-3**：`branch_items` 中每个 branch 的 seq 必须连续 `1..headSeq`；items 不可变，内容只存 payload 一处。
不变量 **R-INV-4**：manifest 只能引用本分支 `covered_through_seq ≤ headSeq` 的前缀；历史追加不改变已被覆盖的前缀，故 append 不使候选失效；破坏性动作只能创建新 branch 或推进 epoch，使旧候选失败。
不变量 **R-INV-5**：任何删除 payload/内容的事务必须在同事务内记录 `gc_runs` 审计并降级所有因此失去可用性的证据/声明；不可用证据不得支撑 `verification=passed`。

GC/删除协议补充（来自 `research/31` R-INV-06/16/17/18/21/25）：

- 行内 payload 阈值保守：文本/二进制单行目标 ≤256KiB（远低于官方 2MB 建议上限）；大文本/媒体外置 content-addressed spill 文件（先写 durable 再被 DB 引用；allocation 记录为运行根）。
- 不使用外键 cascade / `INSERT OR REPLACE` / `NOT EXISTS` 作为删除授权；对象状态 `ACTIVE/RETIRED/DELETING/DELETED` 与显式引用闭包计算（短期读快照 → 同事务写 gc_run/retire/deleted；外部文件 unlink 在提交后，失败由 `blob_files` 状态重试）。
- 运行/语义根包括：当前/归档 branch 历史项、manifest/WorkingState/证据引用、accepted 未物化输入、进行中 compaction job 的前缀与候选、armed/unknown attempts 与 open tool batch、recovery/审计保留项。闭包不完/预算耗尽 → 不删。
- 引用闭包通过受控 SQL 查询/显式引用边表计算并记录闭包摘要，禁止仅靠引用计数；预算/配额计入 DB+WAL+SHM+blob+备份。
- 隐私擦除：SQL DELETE/VACUUM 不是物理擦除。每会话独立加密 store；`EraseManifest` 先在 catalog 记 `deleting`（范围、策略、审计缺口/墓碑、数量摘要），关闭会话 actor，销毁每会话密钥，删除 DB/WAL/SHM/备份/spill/索引缓存，写 `erased` 墓碑；崩溃后启动续作删除（幂等）。整库 key 只用于整库擦除；不得宣称取证级擦除。

---

## 5. 旧协议的去留清单

| v4 条款/机制 | 裁决 | 说明 |
| --- | --- | --- |
| §3 三序列与事实分流 | 保留 | ingress/command seq、mailbox、history 分离仍成立；RDB `commands/events` 提供全序 |
| §4 mailbox / accepted 未物化硬约束 | 保留并简化 | 物化在 PrepareSampling 事务中完成；所有 pending accepted 输入要么在本次请求中物化，要么阻塞不发送；不再需要独立 DirectiveProjection 通道（v5 论证） |
| §4.3 branch sampledThrough | 保留语义，改由 `attempts` 覆盖证明推导 | 不再需要单独 sampledThrough 标量；`branch.deliveredSeq` + attempts 覆盖记录证明 |
| §5 工具批次屏障 | 保留 | 真实历史 assistant(calls) → seal 后按 call 序 results；执行回执只进事实层 |
| §5.4 CanSample | 保留并补 RDB 状态 | 无 open batch、无未裁决 unknown、无破坏性操作 |
| §6 压缩/ReplacementManifest | 保留并简化并发 | 候选改为同步/受控压缩任务，安装只写 manifest/working_state，不改真实历史 |
| §7 WorkingMemory | 保留核心边界 | 宿主权威、模型 delta、provenance 与 support 分离；见 v5 的 authority 分级 |
| §8 并发与事务 | 改写 | 同步 reducer + 异步 RDB 的串行提交器模型（本文 §3） |
| §9 Journal 提交协议 | **删除** | RDB 事务 + 幂等 + 审计表替代 |
| §9.4 CommitUnknown | **改写** | 本文 §3.2：冻结→重开→按 command_id 裁决 |
| §9.5 GCJ-1 | 删除 | 不再需要自建 canonical JSON 帧格式；业务 payload 用普通 JSON（仍禁止未知字段/安全整数由 schema 校验） |
| §9.6 段与 writer | 删除 | RDB 文件由系统管理；单 store 单写者 |
| §10 RetentionManifest/Merkle closure/代次 | **删除/改写** | SQL 引用 + 事务内 GC + `gc_runs`；隐私擦除用删除+安全擦除/密钥销毁方案（v5 审定） |
| §10.3 快照绑定 | 改写 | RDB 事务一致性替代日志链快照；备份/恢复由 RDB backup/restore + 校验处理 |
| §10.8 隐私擦除 | 保留要求，重做实现 | 见 v5；不得默认把“SQL DELETE”宣称成物理擦除 |
| §11 DeliveryUnknown/Rollback/Branch | 保留 | 逻辑协议保留，attempt/输入/分支表承载 |
| §12 最终发射 | 保留 | 与存储无关；双哈希、extraBody、三协议仍成立 |
| §13 三本账 | 保留并落到 attempts/ledger | 需记录每次调用的 usage/cost/cache/duration 与上下文分段 |
| §14 迁移 | 重写 | 新内核/旧 JSON/UI 的迁移方案在 v5 与后续迁移文档定义 |
| §15 验证 | 保留要求，改载体 | 宿主 Node SQLite 模型 + ArkTS harness + 真机补证 |
| §16 否决清单 | 保留除与 Journal 相关条款 | 禁止复活旧压缩/工具交错/摘要即事实等 |

---

## 6. 仍未证明 / 真机验证清单

1. HarmonyOS RDB 在进程被强杀（或后台冻结后被杀）时：COMMIT 返回后数据是否必然保留；未提交事务是否回滚；WAL 恢复是否透明；句柄随 Ability 回收后失效行为（14800014/14800015）与重开恢复。宿主 SQLite 结果不能替代。
2. `createTransaction` 的 IMMEDIATE/EXCLUSIVE 行为、错误码 14800024/14800015/14800048、2s busy 超时、最多 4 事务对象的具体表现。
3. 系统 RDB 的 `WAL` 默认 512MB 上限/100 页自动 checkpoint（错误 14800047）与本项目写入量/预留空间的匹配；ResultSet 泄漏是否会导致 WAL 膨胀；5000 行查询分页。
4. 单条 2MB 建议上限在实际 ArkTS API 的边界（插入成功读取失败阈值）；外部 spill 文件与 DB 引用的崩溃一致性方案。
5. `PRAGMA user_version`、`execute` 白名单、`createTransaction` 在目标 API 24/26 设备上的实际可用性与权限/安全级别要求；`foreign_keys`/`secure_delete` 默认值实测。
6. 每会话自定义 `CryptoParam.encryptionKey`（HUKS/Asset 托管）加密/备份/恢复/rekey/销毁密钥后的不可读性与物理残留；`VACUUM` 不可用下的擦除方案验证。
7. 单写事务持续时间、每命令一事务的吞吐/延迟与耗电基准。
8. 多 Ability/多进程写同一数据库的禁用是否可由运行时保证（当前设计假定单进程单会话 store 单 writer actor；需明确强制方式与违规检测；每会话 store 的 writer_epoch/lease 为持久 fencing）。
9. 每会话 RDB 加密（`encrypt:true` + `CryptoParam.encryptionKey`）与 HUKS/Asset 托管密钥、`rekey`/密钥丢失/擦除后不可读的真机行为；每会话 DB 数量/打开关闭/迁移成本。
10. SQLite WAL-reset bug 修复状态（设备 `sqlite_version()`/探针）；commit 返回后强杀/掉电是否保留；句柄回收 14800014/14800015 后的恢复。

---

## 7. 下一步（不授权跳步）

1. 已收到并并入 `research/29`（RDB 平台证据）、`research/31`（对抗反例）、`research/30`（Codex 核验）、`research/32`（Guncat 取证）；后续仅按新反例修订。
2. 写 `design/v5`：八层结构保留，存储/事务/恢复/保留章节按 RDB 重写；给出完整关系 schema、状态机转移表、不变量、恢复矩阵、预算与 WorkingMemory 协议、迁移步骤。
3. 对 v5 做独立对抗审查（至少两轮），重点攻击：单提交器与异步归约、DeliveryUnknown、工具 unknown、压缩安装与回滚、隐私擦除、GC 引用、2MB/WAL 限制、UI/循环集成。
4. 建宿主可执行模型（Node + 真实 SQLite）：实现 v5 归约/提交协议/恢复/压缩/工具/回滚，配确定性模型桩、故障注入、长程 240+ 步仿真、随机交错；Node 与 ArkTS 同源向量。模型不通过不写应用内核。
5. 架构自评达到 Codex 同级工程成熟度后，才进入 ArkTS 内核实现与真实调用链接线。

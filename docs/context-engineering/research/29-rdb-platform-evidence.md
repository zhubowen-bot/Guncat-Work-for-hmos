# 29 — HarmonyOS RDB/SQLite 作为长期上下文内核唯一权威事务存储：第一手证据评估

日期：2026-12-30 UTC
性质：独立只读调研 + 架构影响分析；不是实现授权，不是完成声明。
对象：Guncat Work 长期上下文内核 v4 自建 Journal 候选，对照 HarmonyOS `@ohos.data.relationalStore`（RDB，底层 SQLite）。
写入边界：本轮只新建本文件；未修改任何仓库代码或既有研究文档，未运行构建，未提交，未在真机上运行。
证据边界：本机 DevEco 默认 SDK 类型文件 + OpenHarmony 上游文档与 `distributeddatamgr_relational_store` master 源码 + Huawei 官方 FAQ/文档（网页检索摘要与镜像核对）+ SQLite 官方文档。HarmonyOS 设备上的闭源构建、API 级别、SQLite 编译选项与 `master` 不一定一致；凡未在真机执行过的运行时结论，本文一律标为“待真机验证/未证实”。

---

## 0. 结论先行

1. **RDB 可以作为 Guncat Work 长期上下文内核的“唯一权威事务存储”候选，但不是“零证明面”方案。** 它把自建帧日志最机械的证明面——帧编码、CRC/哈希链、段滚动、CommitMarker、坏尾扫描、短写/旧字节处理、跨表原子提交、坏尾后的前缀裁决——整体转移给 SQLite WAL + 单引擎事务；应用侧仍需证明 commandId 幂等、CAS、单写者排队、崩溃后裁决、快照/GC/擦除状态机，以及平台默认值、限制、超时与真机持久性。本文判定：**有条件可行**，条件见 §9.4 与 §10。
2. **官方明示的默认**：系统默认日志方式 WAL、默认落盘方式 FULL；常驻 4 个读连接（无空闲时可动态扩充）、1 个写连接，同一时间只支持一个写操作；**没有显式 flush 操作**，数据插入即保存在持久化文件（[D1]）。源码把这些量化为：`JOURNAL_MODE_WAL="WAL"`、`DEFAULE_SYNC_MODE="FULL"`、`page_size=4096`、`wal_autocheckpoint=100` 页、WAL 默认上限 `512MB`（[S1][S2][S4][S5]）。
3. **可配置性有限**：ArkTS `StoreConfig` 没有 `journalMode`/`syncMode`/`walLimitSize`/`busy_timeout`/超时字段；这些只存在于 native `RdbStoreConfig`。应用通过 `execute` 可以发出 `PRAGMA`（[SDK][S9][S11]），但 `PRAGMA` 是连接级（`journal_mode` 持久化除外），连接池有写连接、读连接、事务连接，不能把一次 `PRAGMA` 当全库配置；调 `synchronous`/`journal_mode`/`wal_checkpoint` 属于未获支持合同保障的用法，应禁止。
4. **事务模型**：旧 `beginTransaction()/commit()/rollBack()` 是同步 void API，官方明确“不允许嵌套事务，且不支持在多进程或多线程中使用”；API 14+ 的 `createTransaction(TransactionOptions)` 返回隔离的 `Transaction` 对象，默认 `DEFERRED`，支持 `DEFERRED/IMMEDIATE/EXCLUSIVE`，`commit()/rollback()` 为异步 Promise；一个 store 最多同时存在 **4 个事务对象**（源码 `MAX_TRANS=4`；超出返回 14800015）；同一时刻只允许一个写事务，冲突/未释放写事务时返回 **14800024**；写/事务连接获取等待超时约 **2 秒**，超时相关错误为 14800015 / 14800048。**异步 SQL 必须全部 await 完成后再 `commit()`，否则 SQL 可能丢失**（[SDK] L6501–6505；官方文档同句）。
5. **持久性**：SQLite WAL + `synchronous=FULL` 的机制是每次 commit 把完整事务追加到 WAL 并在返回前同步 WAL；`commit()` 返回成功是应用能拿到的唯一持久化完成信号；RDB 没有额外 flush/fsync API。**“commit() 已返回后进程被杀是否保留”是强推断（SQLite 机制 + OH 默认值），在 HarmonyOS 真机上未验证；“掉电后是否保留”完全未证实**（依赖 OS/文件系统/闪存真正执行 flush）。**commit 在途被杀/超时/异常返回时结果未知**，这一 CommitUnknown 证明面没有消失，只是裁决方式从“扫日志坏尾”变为“重开库后按 commandId 读权威表”。
6. **规模/资源硬边界**：单行建议/读取上限 2MB（超限可能插入成功、读取失败）；单字符串字段最大写入 8MB，超出截断；单次查询建议 ≤5000 条；未关闭的 ResultSet 会占用读连接并阻碍 WAL checkpoint，可能触发 WAL 超过 512MB 的 14800047；超过 4 个事务对象 14800015；写等待约 2 秒后 14800048/14800024/14800015；WAL 上限、事务数、超时均不可由 ArkTS 公开配置放宽。
7. **schema/完整性能力足够**：`PRAGMA user_version` 与 `RdbStore.version` 可用；官方指南示例直接在一个 `createTransaction` 中执行 `CREATE/ALTER TABLE` + `PRAGMA user_version = 3` 后提交；`execute` 支持 DDL/INSERT/UPDATE/DELETE（映射为 UPDATE）/REPLACE/PRAGMA，`INSERT` 返回 rowId 或 -1、`UPDATE/DELETE/REPLACE` 返回受影响行数（源码 [S9]）；`SELECT`/`ATTACH`/`BEGIN/COMMIT/ROLLBACK` 不允许走 `execute`（801）。`UNIQUE/NOT NULL/CHECK/PRIMARY KEY` 可作为可靠性约束；**外键默认关闭且是连接级、事务内切换无效**（SQLite 官方），OH 源码 `Configure` 未设置 `PRAGMA foreign_keys`（[S5]），不能把外键作为不变量保障。`PRAGMA quick_check`/`integrity_check` 可经 `execute`/`querySql` 作为启动健康检查，但只能检出一部分物理损坏，不等于认证/防篡改。
8. **能力判定**：commandId 幂等、expectedVersion CAS、事件日志表与物化状态表同事务、单写者队列、崩溃后从表重建、快照、GC 引用表均**可实现**；隐私擦除**不能靠 DELETE 证明**，只能用整库加密 + 应用自持密钥销毁（crypto-shredding，范围是整库）或应用层按对象/会话加密 + 密钥销毁；SQLite `secure_delete` 默认通常关闭、OH 未配置，`VACUUM` 不在 `execute` 白名单内；Flash 上 unlink/覆写不等于取证级擦除，与 v4 research/14 §9.6 的诚实边界一致。
9. **对 v4 自建 Journal 的影响**：可消除的是自定义帧/CRC/链/段/CommitMarker/坏尾恢复/跨表提交的存储格式证明；仍存在的是 CommitUnknown、外部副作用 exactly-once、投递未知、快照锚点与 GC/擦除逻辑证明、D3 持久性、平台 bug 与版本漂移、API 误用、资源上限、备份恢复与密钥生命周期。**建议不局部缝补 `design/13`，而是在真机门槛满足后按 v5 重新组织“RDB 事务内核 + 协议层 + 验证矩阵”；v4 Journal 保留为后备参考，不把帧格式带进 v5。**

---

## 1. 取证范围、证据等级与源清单

### 1.1 证据等级（本文表格统一使用）

| 标记 | 含义 | 可信边界 |
|---|---|---|
| `官文-HW` | Huawei 官方文档/FAQ 页面或其检索摘要 | SPA 页面直接抓取只返回“文档中心”，部分句子经官方文档镜像/检索摘要核对；已在对应行标注 |
| `官文-OH` | OpenHarmony 上游 `docs` 仓库原文（raw 直接抓取） | 与 HarmonyOS 商业版文档表述高度一致，但版本可能滞后/超前 |
| `SDK` | 本机 DevEco 默认 SDK 的 `.d.ts` 类型与注释 | 对本机 API 表面/错误码最权威；不含实现细节 |
| `源码` | OpenHarmony `distributeddatamgr_relational_store` master 源码 | 参考实现；HarmonyOS 设备闭源构建可能不同；master 可能含未来 API |
| `SQLite官文` | sqlite.org 官方文档 | SQLite 引擎语义；OH 使用定制 SQLite（`sqlite3sym`、`cksumvfs` 等），编译选项可能不同 |
| `论坛` | Huawei 开发者问答/社区回复 | 仅作旁证，不作唯一依据 |
| `推断` | 由上述证据推导的工程结论 | 未在真机验证 |
| `未证实` | 无第一手直接证据或必须真机实验 | 禁止在实现/发布中冒充已证明 |

### 1.2 源清单

**本地 SDK**
- `[SDK]` `C:/Program Files/Huawei/DevEco Studio/sdk/default/openharmony/ets/api/@ohos.data.relationalStore.d.ts`（7712 行；本地文件 mtime 2025-11-08）。

**OpenHarmony 上游官方文档（raw 抓取）**
- `[D1]` 通过关系型数据库实现数据持久化（ArkTS）：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/database/data-persistence-by-rdb-store.md`；Huawei 当前指南同文：`https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/data-persistence-by-rdb-store`
- `[D2]` 数据库备份与恢复：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/database/data-backup-and-restore.md`
- `[D3]` 数据库加密：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/database/data-encryption.md`
- `[D4]` ArkData 常见问题：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/database/data-faq.md`
- `[D5]` 关系型数据库错误码：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/reference/apis-arkdata/errorcode-data-rdb.md`
- `[D6]` Interface (RdbStore) API 参考：`https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/reference/apis-arkdata/arkts-apis-data-relationalStore-RdbStore.md`；Huawei 页面：`https://developer.huawei.com/consumer/cn/doc/harmonyos-references/arkts-apis-data-relationalstore-rdbstore`

**Huawei 官方 FAQ / 文档镜像 / 社区旁证**
- `[D7]` Huawei FAQ《RdbStore多线程安全注意事项》（14800048 原文）：`https://developer.huawei.com/consumer/cn/doc/doccenter-dev-faq/faqs-local-database-management-16`；归档版：`https://developer.huawei.com/consumer/cn/doc/harmonyos-faqs-V14/faqs-local-database-management-16-0000001944767882-V14`
- `[D8]` Huawei FAQ《插入数据之后，RDB数据库的wal文件体积异常》（14800047）：`https://developer.huawei.com/consumer/cn/doc/doccenter-dev-faq/faqs-local-database-management-34`
- `[D9]` Huawei 论坛《RDB 在多线程下写入偶发失败、数据丢失，是我用法不对还是需要自己做串行化？》（社区，旁证 2 秒写等待/不要跨线程开事务）：`https://developer.huawei.com/consumer/cn/forum/topic/0204231969455413851`
- `[D10]` Huawei 论坛《HarmonyOS NEXT 中 relationalStore 的事务在多线程下会锁等待吗？》（社区）：`https://developer.huawei.com/consumer/cn/forum/topic/0204233047935319284`
- `[D11]` 官方文档的 GitHub 镜像（用于核对官方句子：createTransaction “最多四个事务对象/超出 14800015/优先使用 createTransaction”、beginTrans “仅支持向量数据库”、beginTransaction “不允许嵌套事务”）：`https://github.com/arkui-x/docs/blob/188066703eaaf5c9448b787d21b0daf353edbd0e/zh-cn/application-dev/reference/apis/js-apis-data-relationalStore.md`；`https://github.com/actonzhuang/harmonyos_docs/blob/6a7bf0f2245c36bcd5d847503a9ec4c2f8295518/huawei_api/`；`https://github.com/chenqinggang001/ohos-application-dev/blob/b3844d6d7f64befde7cbf1041bd61ddc413fdc4e/reference/apis-arkdata/js-apis-data-relationalStore.md`

**OpenHarmony 源码（`master`，raw 抓取；路径前缀 `https://raw.githubusercontent.com/openharmony/distributeddatamgr_relational_store/master/`）**
- `[S1]` `frameworks/native/rdb/include/sqlite_global_config.h`（`GlobalExpr` 默认常量）
- `[S2]` `frameworks/native/rdb/src/sqlite_global_config.cpp`（`GetSyncMode/GetWalAutoCheckpoint/GetDefaultJournalMode`、`cksumvfs`、8MB soft heap）
- `[S3]` `interfaces/inner_api/rdb/include/rdb_store_config.h`（默认 readConSize=4、writeTimeout=2s、transactionTimeout=2s、readTimeout=1s、DB_DEFAULT_JOURNAL_MODE、CryptoParam 默认等）
- `[S4]` `frameworks/native/rdb/src/rdb_store_config.cpp`（WAL 默认/阈值、`SetWalLimitSize` 夹取、CryptoParam 校验）
- `[S5]` `frameworks/native/rdb/src/sqlite_connection.cpp`（`Configure`/`SetBusyTimeout`/`SetJournalMode`/`SetWalSyncMode`/`SetAutoCheckpoint`/`SetPersistWal`/`LimitWalSize`/`TryCheckPoint`/`CheckIntegrityOnOpen`）
- `[S6]` `frameworks/native/rdb/include/sqlite_connection.h`（`DEFAULT_BUSY_TIMEOUT_MS=2000`、`CHECKPOINT_TIME=500`、文件后缀表、SLAVE 限制等）
- `[S7]` `frameworks/native/rdb/src/connection_pool.cpp`（写连接 1、读连接初始化/扩展、事务池、2 秒等待、`HandleDataCorruption`、`Rekey`、restore 等）
- `[S8]` `frameworks/native/rdb/include/connection_pool.h`（`MAX_TRANS=4`、`TRANS_CLEAR_INTERVAL`、`CHECK_POINT_INTERVAL` 等）
- `[S9]` `frameworks/native/rdb/src/rdb_store_impl.cpp`（`HandleDifferentSqlTypes` 返回值、`BeginExecuteSql` 拒绝 BEGIN/COMMIT/ROLLBACK、`ExecuteSql`、`HandleSchemaDDL`、backup/restore 等；本轮抓取被截断于前 ~100KB，后续函数用局部引用/不逐行断言）
- `[S10]` `frameworks/native/rdb/include/rdb_store_impl.h`（`GetStatement(sql, read=false...)`、`CreateTransaction`、`BeginTrans`、`trxConnMap_` 等）
- `[S11]` `frameworks/native/rdb/include/sqlite_utils.h` + `src/sqlite_utils.cpp`（`SQL_TYPE_MAP`、`IsSupportSqlForExecute`、`IsSqlReadOnly`、`IsSpecial`）
- `[S12]` `interfaces/inner_api/rdb/include/rdb_errno.h`（`E_WAL_SIZE_OVER_LIMIT=E_BASE+0x2f`、`E_CON_OVER_LIMIT=E_BASE+0x30`、`E_DATABASE_BUSY` 等）
- `[S13]` `interfaces/inner_api/rdb/include/transaction.h`（`TransactionType`、Transaction 抽象接口）
- `[S14]` `frameworks/native/rdb/include/base_transaction.h`（旧 `BaseTransaction` 含 `BEGIN EXCLUSIVE`/`SAVEPOINT` 字符串，历史实现痕迹）
- `[S15]` `frameworks/native/rdb/src/transaction.cpp`（Transaction 基类默认返回 E_NOT_SUPPORT）
- 镜像仓库页：`https://github.com/openharmony/distributeddatamgr_relational_store`（gitee raw 会 302 到 `raw.giteeusercontent.com`，本轮用 GitHub raw）

**SQLite 官方**
- `[Q1]` Write-Ahead Logging：`https://www.sqlite.org/wal.html`
- `[Q2]` WAL-mode File Format：`https://www.sqlite.org/walformat.html`
- `[Q3]` Foreign Key Support：`https://www.sqlite.org/foreignkeys.html`
- `[Q4]` `sqlite3_changes()`：`https://www.sqlite.org/c3ref/changes.html`
- `[Q5]` VACUUM：`https://www.sqlite.org/lang_vacuum.html`
- `[Q6]` PRAGMA `secure_delete`（检索摘要核对原文）：`https://www.sqlite.org/pragma.html#pragma_secure_delete`

**本轮未能直接获取的原始页面（限制说明）**
- Huawei 文档站为 SPA，`web_fetch` 正文仅返回“文档中心”；Huawei 指南原文通过 OpenHarmony docs raw 同文核对，`[D7][D8][D11]` 及 `beginTrans 仅向量库`、`createTransaction 四事务上限` 等句子通过官方 FAQ/文档镜像与网页检索摘要核对，**未从 Huawei 页面 DOM 直接抓取**。
- OpenHarmony `rdb_store_impl.cpp` 较大，raw 抓取在 ~100KB 截断；`BeginTransaction/Commit/RollBack/CreateTransaction` 的函数体本轮未逐行读到，相关结论主要来自 SDK/官方文档/连接池源码与错误码常量，已标注。
- 没有真机/模拟器运行，没有执行任何 SQL 或故障注入。

---

## 2. 证据表

> 说明：下表把“结论/证据类型/来源”合并成一行一条；“推断”均由前文证据推出，不是平台承诺。错误码映射在 native `E_*` 与 JS `BusinessError.code` 之间不是简单相加（例如 native `E_SQLITE_ERROR` 不是公开 14800021），因此只对已文档化/常量可对齐的码做断言，其余标“待实测”。

### 2.1 默认日志、落盘与持久性

| ID | 结论 | 证据类型 | 来源 |
|---|---|---|---|
| A01 | 系统默认日志方式为 WAL，默认落盘方式为 FULL；数据库常驻 4 个读连接、1 个写连接；同一时间只支持一个写操作 | 官文-OH / 官文-HW | [D1]“约束限制”；Huawei 指南同文 |
| A02 | **没有显式 flush 操作实现持久化；数据插入即保存在持久化文件** | 官文-OH | [D1] 开发步骤 2 的说明 |
| A03 | 源码默认：`JOURNAL_MODE_WAL="WAL"`、`DEFAULE_SYNC_MODE="FULL"`、`DB_PAGE_SIZE=4096`、`WAL_AUTO_CHECKPOINT=100`（页） | 源码 | [S1] `GlobalExpr`；[S2] `GetSyncMode/GetWalAutoCheckpoint/GetDefaultJournalMode` |
| A04 | WAL 大小默认上限 `DB_WAL_DEFAULT_SIZE=0x20000000`（512MB）；`DB_WAL_WARNING_SIZE=256MB`；`DB_WAL_SIZE_LIMIT_MIN=20MB`；最大 `0x7FFFFFFF`（2GB-1）。`RdbStoreConfig` 构造时 `walLimitSize_=512MB`、`checkpointSize_=256MB`、`startCheckpointSize_=20MB` | 源码 | [S1]；[S4] 构造函数、`SetWalLimitSize` |
| A05 | `SetWalLimitSize` 把小于 512MB 的入参夹到 512MB、大于 2GB-1 的夹到 2GB-1；即 native 下可调范围实际上是 [512MB, 2GB-1] | 源码 | [S4] `SetWalLimitSize` |
| A06 | ArkTS `StoreConfig` **没有** `journalMode`/`syncMode`/`walLimitSize`/超时/checkpoint 字段；公开配置字段为 name、securityLevel、encrypt、dataGroupId、customDir、rootDir、autoCleanDirtyData、allowRebuild、vector、isReadOnly、pluginLibs、cryptoParam、tokenizer、persist、enableSemanticIndex 等 | SDK | [SDK] L283–511（`StoreConfig`） |
| A07 | 打开连接时 `Configure` 顺序：注册默认函数 → `SetBusyTimeout(DEFAULT_BUSY_TIMEOUT_MS=2000)` → `SetPersistWal` → `SetPageSize` → `SetEncrypt` → `SetJournalMode` → `SetWalFile`（把 `user_version` 写入 WAL）→ `SetAutoCheckpoint`（`wal_autocheckpoint=100`）→ 自定义函数/扩展 | 源码 | [S5] `Configure`；[S6] `DEFAULT_BUSY_TIMEOUT_MS=2000` |
| A08 | `SetJournalMode`：若当前 `PRAGMA journal_mode` 与配置相同则直接返回；不同则执行 `PRAGMA journal_mode=<配置值>`；配置为 WAL 时调用 `SetWalSyncMode(config.GetSyncMode())`，为空则用 `GetSyncMode()="FULL"`，执行 `PRAGMA synchronous=FULL`；只读库/内存库跳过 | 源码 | [S5] `SetJournalMode/SetWalSyncMode` |
| A09 | `SetPersistWal` 对主库 `sqlite3_file_control(SQLITE_FCNTL_PERSIST_WAL)=1`；即使最后连接关闭，WAL/SHM 也可能保留 | 源码 + SQLite官文 | [S5] `SetPersistWal`；[Q1] §3.3/§4；[Q2] §1.5 |
| A10 | WAL 文件上限检查 `LimitWalSize`：若 WAL 文件大小 > `config_.GetWalLimitSize()` 返回 `E_WAL_SIZE_OVER_LIMIT`（对应 14800047）；`Slave` 另有 2GB-1 限制 | 源码 | [S5] `LimitWalSize`；[S6] `SLAVE_WAL_SIZE_LIMIT` |
| A11 | 14800047 含义：**WAL 文件大小超过默认上限（512MB）**；常见原因：开启读事务/结果集未关闭时不断增删改；处理：关闭所有结果集或事务 | 官文-OH + SDK | [D5] 14800047；[D8]；[SDK] 多处 `@throws 14800047` |
| A12 | `TryCheckPoint`：WAL 大小 ≤ `startCheckpointSize` 直接返回；`!timeout` 且小于 `checkpointSize` 返回 `E_INNER_WARNING`；否则临时把 busy timeout 设为 500ms 并执行 `sqlite3_wal_checkpoint_v2(..., TRUNCATE, ...)`，然后恢复 2000ms | 源码 | [S5] `TryCheckPoint`；[S6] `CHECKPOINT_TIME=500` |
| A13 | SQLite WAL 语义：commit 是向 WAL 追加特殊提交记录；`synchronous=FULL` 时每次提交同步 WAL；`synchronous=NORMAL` 时不保证掉电持久性；checkpoint 将 WAL 页写回主库并同步；恢复扫描 WAL 每帧校验 checksum，遇到第一个无效 checksum 停止，`mxFrame` 取最后一个有效 commit frame | SQLite官文 | [Q1] §2/§2.2/§2.3；[Q2] §3 Recovery |
| A14 | SQLite 官方披露 **WAL-reset bug**：3.7.0（2010-07-21）至 3.51.2（2026-01-09）可能存在，3.51.3（2026-03-13）修复并有 3.44.6/3.50.7 回移；触发条件：WAL 模式、同一文件有两个及以上连接（不同线程或进程）并且同时尝试 write/checkpoint；后果可致数据库损坏。官方称发生概率极低 | SQLite官文 | [Q1] §11（页面更新 2026-08-25） |
| A15 | OH 使用定制 SQLite 构建痕迹：`sqlite_connection.cpp` include `sqlite3sym.h`、`sqlite3.h`、`relational_store_sqlite_ext.h`；`SqliteGlobalConfig` 调用 `sqlite3_config(SQLITE_CONFIG_MULTITHREAD)`、`sqlite3_soft_heap_limit(8MB)`、`sqlite3_register_cksumvfs(0)` | 源码 | [S2] 构造函数；[S5] 头部 include |
| A16 | 设备上 SQLite 实际版本、是否包含 WAL-reset bug 修复、编译时是否启用 `SQLITE_SECURE_DELETE`/`SQLITE_DEFAULT_FOREIGN_KEYS`、`cksumvfs` 具体行为：**未证实** | 未证实 | 无真机/编译配置证据 |

### 2.2 事务、连接池、并发与错误码

| ID | 结论 | 证据类型 | 来源 |
|---|---|---|---|
| B01 | 写连接固定 1 个：`writers_.Initialize(create, 1, config.GetWriteTime(), true, needWriter)`（注释 `write connect count is 1`）；读连接初始化 `maxReader_ = config.GetReadConSize()`（默认 4），初始化数量 >64 直接 `E_ARGS_READ_CON_OVERLOAD`；`GetMaxReaders` 仅在磁盘 + WAL 时返回 readConSize，否则 0（读走写连接） | 源码 | [S7] `Init/GetMaxReaders`；[S3] `readConSize_ = 4` |
| B02 | 当前官方指南表述：常驻 4 个读连接，**读连接会动态扩充**，无可用读连接时会创建新读连接；写连接不会动态扩充，无可用写连接时等待释放；同一时间只支持一个写操作 | 官文-OH | [D1]“约束限制” |
| B03 | 默认连接获取超时：`writeTimeout_=2s`、`transactionTimeout_=2s`、`readTimeout_=1s`；可在 native `RdbStoreConfig` 设为 1–300s，但 ArkTS 不可配 | 源码 | [S3] 字段与 `SetWriteTime/SetTransactionTime/SetReadTime` |
| B04 | 每个连接配置 `sqlite3_busy_timeout(2000)`；checkpoint 临时 500ms。SQLite busy handler 等待与连接池等待是两层不同的 2 秒 | 源码 + 推断 | [S5] `SetBusyTimeout/TryCheckPoint`；[S6] |
| B05 | `MAX_TRANS=4`；`CreateTransConn(limited=true)` 在 `transCount_ >= MAX_TRANS` 时返回 `E_DATABASE_BUSY`；超过 4 个事务对象返回 **14800015**（官方文档句） | 源码 + 官文镜像 | [S8] `MAX_TRANS=4`；[S7] `CreateTransConn`；[D11] createTransaction 段落 |
| B06 | `TransactionType`：`DEFERRED=0`（创建时自动提交禁用、不立即开始事务，首次读/写才真正开始）；`IMMEDIATE=1`（创建即开始写事务；若存在未提交写事务，创建失败返回 14800024）；`EXCLUSIVE=2`（WAL 模式下与 IMMEDIATE 相同；其他日志模式下阻止其他连接读）；`TransactionOptions.transactionType` 默认 `DEFERRED` | SDK | [SDK] L1664–1714 |
| B07 | `createTransaction(options?)` 返回 `Transaction`；**一个 RDB store 同一时间只支持一个写事务**：若当前存在未释放的写事务，创建 IMMEDIATE/EXCLUSIVE 返回 14800024；DEFERRED 创建时可能成功，但首次写操作可能返回 14800024；IMMEDIATE/EXCLUSIVE 创建后或 DEFERRED 升级为写事务后，RdbStore 上的写操作也返回 14800024；并发事务多/写事务长时 14800024 频率上升，建议缩短事务或重试 | SDK | [SDK] L6466–6482 |
| B08 | 官方文档：`createTransaction` 与 `beginTransaction` 的区别是返回事务对象、不同事务对象之间隔离；用事务对象的增删改**无法被 `on('dataChange')` 数据变更通知监听到**；一个 store 最多同时存在四个事务对象，超出返回 14800015；**优先使用 createTransaction，不再推荐 beginTransaction** | 官文镜像 | [D11] createTransaction 段落（Huawei/OpenHarmony 文档镜像） |
| B09 | 旧 API `beginTransaction(): void`（API 9+，同步）、`commit(): void`、`rollBack(): void`；**不允许嵌套事务，且不支持在多进程或多线程中使用** | SDK + 官文镜像 | [SDK] L5316–5351、L5395–5409、L5450–5467；[D11]/官方文档镜像 beginTransaction/commit/rollBack 段落 |
| B10 | 旧 API 的同步 `commit()`/`rollBack()` 与 `beginTrans(): Promise<number>` + `commit(txId)`/`rollback(txId)`（API 12）不是一套；官方文档称 `beginTrans`“仅支持向量数据库使用”，且“三套接口不能混用”（论坛建议） | SDK + 官文镜像 + 论坛 | [SDK] L5352–5409、L5439、L5497；[D11] beginTrans 段落；[D9] 社区回复 |
| B11 | `Transaction` 接口：`commit(): Promise<void>`；**使用异步 API 执行 SQL 时，必须确保异步 API 执行完成后再调用 commit()，否则 SQL 操作可能丢失**；commit 后事务对象及其创建的 ResultSet 被关闭；`rollback()` 后事务对象及其 ResultSet 被关闭 | SDK | [SDK] L6501–6540 |
| B12 | 事务对象上的 `execute/executeSync` 与 store 上的 `execute` 相同限制：不支持 query、attach、database transaction 操作；不支持分号分隔多语句；不支持以注释开头的语句；`executeSync` 表达式/运算符不能超过 1000；返回 `ValueType` | SDK | [SDK] L7315–7406 |
| B13 | `execute` 在 RdbStore 与 Transaction 上的类型限制（源码）：仅 `DDL/INSERT/UPDATE/PRAGMA` 可通过 `IsSupportSqlForExecute`；`SQL_TYPE_MAP` 把 `DEL/REP` 映射为 `STATEMENT_UPDATE`，把 `BEG/SAV` 映射为 BEGIN、`COM/END` 映射为 COMMIT、`ROL` 为 ROLLBACK；`SEL` 为 SELECT、`ATT/DET` 为 ATTACH/DETACH、`PRA` 为 PRAGMA、`CRE/ALT/DRO` 为 DDL | 源码 | [S11] `SQL_TYPE_MAP`、`IsSupportSqlForExecute`；[S9] `RdbStoreImpl::Execute` |
| B14 | `executeSql` 路径 `BeginExecuteSql` 对 `IsSpecial`（BEGIN/COMMIT/ROLLBACK）直接返回 `E_NOT_SUPPORT`（801）；`execute` 路径对不允许的类型返回 `E_NOT_SUPPORT_THE_SQL`（801/不支持该 SQL） | 源码 + SDK | [S9] `BeginExecuteSql`；[S11] `IsSpecial/IsSupportSqlForExecute`；[SDK] L5228、L7340、L7386 |
| B15 | `execute`/`executeSql` 返回：`INSERT` → `Changes()>0 ? LastInsertRowId() : -1`；`UPDATE`（含 DELETE、REPLACE）→ `Changes()` 受影响行数；单列 `PRAGMA` → 第一列值；`DDL` → 无值；`PRAGMA` 列数 >1 时返回不支持 | 源码 | [S9] `HandleDifferentSqlTypes` |
| B16 | `execute` 的错误码含 801（attach/begin/commit/rollback 等不支持）、14800047（WAL 超限）、14800021/23/24/25/26/27/28/29/30/31/32/33 等；`executeSql` 错误码含 14800000、801、14800011、14800014、14800015、14800047 等，但无返回值 | SDK | [SDK] L5117–5252；L7315–7406 |
| B17 | 错误码 14800024 = SQLite: The database file is locked；常见原因：同一应用两个进程（如 UIAbility 与 DataShareExtensionAbility）同时打开同一数据库做增删改，或同 group 不同应用进程；SQLite `SQLITE_BUSY`；处理：避免进程并发、等待重试 | 官文-OH + SDK | [D5] 14800024；[SDK] |
| B18 | 错误码 14800015 = The database does not respond（部分 SDK 文案为 The database is busy）；可能原因：有读/写/attach/detach 操作正在执行，无法在默认 2s 内执行当前操作；处理：重试；attach/detach 可加 waitTime | 官文-OH + SDK | [D5] 14800015；[SDK] L6392、L1697?（createTransaction throws） |
| B19 | 错误码 14800048 = 写连接等待超过 2 秒、空闲连接数已用尽：Huawei FAQ 原文“RDB 开库后有 4 个读连接，支持多线程读；由于只有 1 个写连接，每次只允许一个线程对数据库进行修改。当多线程尝试获取写连接时，只有一个线程可以获取到，未释放时，其他线程只能等待，超时 2s 将会报错 14800048，即空闲连接数已用尽”。源码常量 `E_CON_OVER_LIMIT = E_BASE + 0x30`；由 `E_WAL_SIZE_OVER_LIMIT = E_BASE+0x2f = 14800047` 得 `E_BASE=14800000`，故 `E_CON_OVER_LIMIT=14800048`。**该码未出现在本地 SDK `.d.ts`、OpenHarmony `errorcode-data-rdb.md` 与 `14800047` 同级的公开错误码列表中** | 官文-HW + 源码 + 推断 | [D7]；[D8]；[S12] `E_WAL_SIZE_OVER_LIMIT/E_CON_OVER_LIMIT`；[SDK] 无 14800048 |
| B20 | 错误码 14800011 = 数据库文件异常（损坏）；可能原因：文件接口直接操作数据库、fd 误用/double close、内存越界写、文件拷贝/下载中断不完整、db 与 wal 不属于同一数据库；处理：排查 fdsan/日志，删库或备份恢复 | 官文-OH | [D5] 14800011；[D4] 14800011 排查段落 |
| B21 | 错误码 14800014 = 目标实例已关闭（RdbStore/ResultSet 已 close，或 Transaction 已 commit/rollback）；14800000 = 内部错误（含多进程冻结持锁、读连接写库、根密钥生成失败等）；14800017 = StoreConfig 关键配置改变；14800010 = 数据库路径不合法；14800020 = 密钥损坏/丢失 | 官文-OH + SDK | [D5] 各错误码；[D4] 14800000 排查段落；[SDK] |
| B22 | `getRdbStore()` 当前不支持多线程并发操作（SDK 在 callback 与 promise 两处注释均明示）；`StoreConfig.name`：同一进程内创建两个同名数据库被禁止，否则设备-设备同步、端云同步、静默访问、密钥备份等功能可能异常 | SDK | [SDK] L285–287、L7408–7425、L7453–7470 |
| B23 | `dataGroupId` 沙箱中的加密 RDB 不支持多进程访问；加密数据库的多进程/后台冻结持锁会导致其他进程开库失败（14800000）；进程冻结时锁一直持有到解冻；建议退后台时不要操作数据库/申请短时任务/长时任务 | SDK + 官文-OH | [SDK] L321–337、L327–329；[D4] 14800000 排查步骤 |
| B24 | 旧 API `rollBack()` 在没有活动事务时返回 14800000，消息含 “No transaction in session for rollback”（OpenHarmony 源码仓测试用例 `RdbErrMsg14800000.test.ets`） | 源码测试 | `https://gitcode.com/openharmony/distributeddatamgr_relational_store/blob/0cab7b5026a6f56bf5ac6f8614023e12aacef63d/test/ets/relational_store/entry/src/main/ets/test/RdbErrMsg14800000.test.ets`（检索摘要） |
| B25 | 旧 `BaseTransaction` 源码含 `BEGIN EXCLUSIVE`、`SAVEPOINT`、`ROLLBACK TO` 字符串与事务栈；但公开文档明确 beginTransaction 不允许嵌套。源码历史痕迹不能作为可嵌套/可 savepoint 的契约依据 | 源码 + 推断 | [S14]；[S7] `transactionStack_/GetTransactionStack`；[D11] beginTransaction 段落 |
| B26 | 事务连接池 2 秒等待：`AcquireTransaction()` 用 `transactionUsed_` mutex + `wait_for(2s)`，超时返回 `E_DATABASE_BUSY`；`Container::Acquire` 默认使用各自 `timeout_`（write/trans 2s、read 1s）超时返回 `E_DATABASE_BUSY`；这些是获取连接/pool 的等待，**不是事务执行时长硬上限** | 源码 | [S7] `AcquireTransaction/Container::Acquire`；[S3] 超时字段注释 |

### 2.3 数据规模、配置、加密、备份与迁移

| ID | 结论 | 证据类型 | 来源 |
|---|---|---|---|
| C01 | 单条数据：官方指南“**建议一条数据不要超过 2M。超出该大小，插入成功，读取失败**”；SDK Transaction.insert 注释：“由于共享内存限制，单个数据记录不能超过 2MB，否则 query/querySql 取得 ResultSet 后 getValue/getString 等无法取到，可能失败或抛异常”；“单条字符串字段最大支持写入 8MB，超出截断只保留前 8MB，建议 Blob” | 官文-OH + SDK | [D1] 约束限制；[D4] 14800012 排查（`ResetStatement.*over 2MB`）；[SDK] L6541–6552 及 insert 各重载 |
| C02 | 大数据量查询建议：单次查询数据量不超过 5000 条；在 TaskPool 中查询；拼接 SQL 尽量简洁；合理分批次；批量写可参考 batchInsert/批处理指南 | 官文-OH | [D1] 开头“大数据量场景” |
| C03 | ResultSet 必须及时 `close()` 释放内存；ResultSet 未关闭会占用读连接/读事务，持续写入时阻碍 WAL 回收，可导致 WAL 超上限 14800047；ResultSet 未关闭可能导致 FD 或内存泄漏（SDK LiteResultSet 注释） | 官文-OH + 官文-HW + SDK | [D1] 开发步骤说明；[D8]；[SDK] L3763–3771、L4887–4907（TaskPool/冻结提示） |
| C04 | `allowRebuild` 默认 **false**；true 时异常情况下删除 RDB 并创建空库（“You need to create tables and restore data”）；`RebuildType.REBUILT=1` 空库；`REPAIRED=2` 目前仅 vector store 支持；`store.rebuilt` 可读 | SDK + 官文-OH + 源码 | [SDK] L394–408、L1633–1656、L3814–3820；[D2]“关系型数据库异常重建”；[S7] `HandleDataCorruption` |
| C05 | `allowRebuild` 行为：源码 `HandleDataCorruption` 先尝试 `Connection::Repair`（成功 REPAIRED），否则若 `allowRebuild` 为 true 则 `Connection::Delete(storeConfig)` + 重建（REBUILT 空库），否则返回 `E_SQLITE_CORRUPT`（14800011）；文档说明异常前未配置或 false 时，需改成 true 再开库会触发自动删库 | 源码 + 官文-OH | [S7]；[D2] |
| C06 | `isReadOnly` 默认 false；true 时写操作返回错误码 **801**；`rootDir`（API 18）打开的数据库为只读，写入触发 801；*不存在的路径/无读权限返回 14800010* | SDK | [SDK] L427–442、L358–373 |
| C07 | `customDir`：路径最大长度 **128 字节**，超过导致打开失败；API 11 起数据库位于 `context.databaseDir + "/rdb/" + customDir`；API 18 若同时配置 `rootDir`，路径为 `rootDir + "/" + customDir + "/" + name`；无效路径返回 14800010 | SDK | [SDK] L338–357、L358–373 |
| C08 | `persist`（API 18）默认 true；false 为内存数据库，不支持加密、备份、恢复、跨进程访问、分布式能力，securityLevel 被忽略；内存库无 WAL/文件恢复 | SDK | [SDK] L487–500 |
| C09 | `encrypt` 默认 false；数据库创建后不能直接修改 encrypt；改加密状态用 `rekeyEx`（API 22）；`rekey`（API 20）更换密钥；不配 `cryptoParam` 时由数据库生成并保存密钥，`.pub_key` 在“配置 encrypt=true 且未配置 cryptoParam”时存在；配置自定义 `cryptoParam`（含 `encryptionKey`）时由开发者提供密钥，数据库中不保存该密钥；文档示例提醒用后清零 | 官文-OH + SDK + 数据FAQ | [SDK] L306–320、L6404–6464；[D3]；[D4] 文件说明；[SDK] L454–470 |
| C10 | `CryptoParam` 默认：encryptAlgo=AES_256_GCM（可 AES_256_CBC/PLAIN_TEXT）、hmacAlgo=SHA256、kdfAlgo=KDF_SHA256（可选 SHA1/SHA512）、cryptoPageSize=1024（1024–65536 的 2 的幂）、iterNum 默认 0（文档默认 10000）；`IsValid` 校验 | 源码 + 官文-OH | [S3] `CryptoParam`；[S4] `CryptoParam::IsValid`；[D3] |
| C11 | 加密库/备份/恢复注意：`RdbSecurityManager::KeyFiles` 与 `ChangeKeyFile` 管理 key 文件；`RdbStoreConfig::IsEncrypt()` 在 encrypt 状态或自定义 key 非空时为 true；无 `cryptoParam` 的默认密钥派生依赖 HUKS 根密钥；根密钥失败/密钥损坏会导致开库失败（14800000/14800020/14800011） | 源码 + 官文-OH | [S4] `IsEncrypt/GenerateEncryptedKey`；[D4] 14800000、14800011 |
| C12 | `Rekey`：`ConnPool::Rekey` 先 `AcquireAll` 等 2s 拿写连接与读连接，再 `CloseAllConnections()`，调用 `connection->Rekey`，重置 key 后 `Init()` 重建连接池；失败恢复旧 key 并重建；**整库 rekey 期间所有连接被关闭** | 源码 | [S7] `Rekey` |
| C13 | `backup(destName)`/`restore(srcName)` API 存在（异步/Promise）；备份默认在 store 同路径或指定绝对路径（目录必须存在、不会自动创建；目标不能等于源）；restore 需要先关闭所有 ResultSet；`allowRebuild=true` 场景下异常后可先自动删库重建，再 `restore('Backup.db')` | 官文-OH + SDK | [D2]；[SDK] L5498–5619、L641–...（backup/restore）；[D6] |
| C14 | 源码 backup：`ATTACH ? AS backup KEY ?` → `PRAGMA backup.journal_mode=WAL` → `SELECT export_database('backup')` → detach；备份文件写入前会清理同名 `-wal/-shm` 与旧 tmp；临时文件 `.tmp` 回滚旧备份 | 源码 | [S9] `Backup/InnerBackup/CreateBackupBindArgs`；[S5] 头部 GlobalExpr |
| C15 | 源码 restore：`ValidateAndPruneDb` 要求备份通过 `integrity_check` 且**备份旁不存在 `-wal`**；`TryRestoreByRename` 复制到 `newPath + ".arkData_restore.tmp"`，对当前库 `TryCheckPoint(true)`，关闭所有连接、`Connection::Rename` 替换；失败则 `RestoreByCopy`；重启连接池；`CleanRestoreTempFile` 在下次打开时清理 `.arkData_restore.tmp` | 源码 | [S7] `RestoreMasterDb/TryRestoreByRename/RestoreByCopy/CleanRestoreTempFile` |
| C16 | `RdbStore.version`（API 10）设置/获取数据库版本，值为大于 0 整数；读写 version 会占用数据库连接，避免频繁操作；官方示例在一个事务里执行 `CREATE/ALTER TABLE` 与 `PRAGMA user_version = 3` 后 `commit()`；`PRAGMA user_version` 默认 0；源码 `SetWalFile` 在打开时把 `user_version` 写入 WAL（`SetWalFile` 对 writer 执行 `PRAGMA user_version=?`） | SDK + 官文-OH + 源码 | [SDK] L3790–3813；[D1] 开发步骤 1；[S5] `SetWalFile`；[S1] `PRAGMA_VERSION` |
| C17 | 源码 `HandleSchemaDDL`：执行 DDL 后读取 `PRAGMA schema_version`，若比记录的新，更新 `vSchema_`、写 `.db-compare` 文件（所有 DDL 语句），必要重设 knowledge schema，然后 `pool->RestartConns()`（清理读连接与事务连接并重建） | 源码（截断文件中读到） | [S9] `HandleSchemaDDL`；[S4] `WriteSqlToFile` |
| C18 | `executeSql` 在本地 SDK 中仍存在（API 9/10，callback 与 Promise），**未标 `@deprecated`**；官方文档开头建议优先使用 `execute` 完成初始化；`executeSql` 返回 `void`，不能拿受影响行数/rowid | SDK + 官文-OH + 源码 | [SDK] L5117–5218；[D6] 开头说明；[S9] `ExecuteSql` |
| C19 | `RdbStore.execute(sql, args)` 与 `execute(sql, txId, args)`（API 12）并存；`execute(sql, txId, args)` 的文档称 `txId` 由 beginTrans 获得或为 0（0 时默认独立事务执行）；`beginTrans/commit(txId)/rollback(txId)` 属 txId 系列；官方文档称 beginTrans 仅向量库使用；**不建议在 v5 主路径使用** | SDK + 官文镜像 | [SDK] L5253–5288、L5352–5497；[D11] |
| C20 | 数据库文件集合：`.db`、`.db-wal`、`.db-shm`（仅 WAL 模式）、`.key_lock`、`.pub_key`（仅 encrypt=true 且未配 cryptoParam）、`.db-dwr`（文件头信息）、`.db-compare`（保存所有 DDL 语句）；移动数据库要同时移动 `-wal`/`-shm`；应用卸载会清理相关文件 | 官文-OH | [D4]“关系型数据库不同文件说明”；[D1]“说明” |
| C21 | RdbStore 建表/初始化还支持 FTS/分词器（`tokenizer`、`pluginLibs`、`ICU_TOKENIZER`）、`securityLevel` S1–S4、`dataGroupId`、HA/分布式等；这些不属于本文内核必需能力，v5 应保持默认/关闭以避免额外后台与权限面 | SDK + 源码 | [SDK]；[S2]/[S7] 相关代码 |

### 2.4 SQLite 语义、约束与完整性

| ID | 结论 | 证据类型 | 来源 |
|---|---|---|---|
| D01 | 官方指南称 RDB 支持 SQLite 的“事务、索引、视图、触发器、外键、参数化查询和预编译 SQL 语句” | 官文-OH | [D1]“运作机制” |
| D02 | **SQLite 外键默认关闭**（向后兼容），必须按连接通过 `PRAGMA foreign_keys=ON` 开启；事务中切换无效果（不报错、也不生效）；编译时可 `SQLITE_DEFAULT_FOREIGN_KEYS` 改变默认，但通常不是；OH `sqlite_connection.cpp` 的 `Configure`（[S5]）**未见 `PRAGMA foreign_keys` 设置** | SQLite官文 + 源码 + 推断 | [Q3] §2；[S5] `Configure`（全函数已读，无 foreign_keys） |
| D03 | 因此：外键即使不是完全不可用，也存在“默认是否开启未知、只在某连接开启、事务内不能补开、读/事务/写连接可能不一致”的风险；**不得用外键作为 kernel 不变量保障**。`UNIQUE/NOT NULL/CHECK/PRIMARY KEY` 由 SQLite 语句级/提交级强制执行，错误映射 14800032（约束冲突） | 推断 + SQLite官文 + 官文-OH | [D1]/[D5] 14800032；[Q3]；[SDK]；建议真机实测 `PRAGMA foreign_keys` |
| D04 | `sqlite3_changes()` 返回最近一次 INSERT/UPDATE/DELETE 直接修改的行数；**不计**触发器、外键动作、REPLACE 约束解决带来的辅助变化；CREATE TABLE AS SELECT 不计；其他 SQL 不改变返回值 | SQLite官文 | [Q4] |
| D05 | 与 RDB 返回值的对应：`UPDATE/DELETE/REPLACE` 经 `execute` 返回 `Changes()`；v4 的 CAS 可以用 `UPDATE ... WHERE version=?` 的返回值判断（1=成功，0=版本冲突）；但触发器/外键级联不会增加 changes，设计时需知道计数只覆盖直接目标行 | 源码 + SQLite官文 | [S9] `HandleDifferentSqlTypes`；[Q4] |
| D06 | `DELETE` 与 `UPDATE` 一样被 `SQL_TYPE_MAP` 归为 `STATEMENT_UPDATE`；`INSERT ... ON CONFLICT DO NOTHING` 被 `Changes()==0` 时 `execute` 返回 -1（`INSERT` 分支 `Changes()>0 ? LastInsertRowId() : -1`）；`REPLACE` 归为 UPDATE，返回 changes 而非 rowid；`WITHOUT ROWID` 表的 `LastInsertRowId()` 语义本轮未实测，建议不依赖 INSERT 返回值作为插入成功唯一证据，而在同一事务内 `SELECT` 判定 | 源码 + 推断 | [S11]/[S9]；[S12] 无 |
| D07 | SQLite 删除内容默认**不会**物理擦除，只是把空间标记为可复用（可被取证恢复）；`VACUUM` 可重建文件清理已删内容（需要约 2 倍空间、不能有打开事务/未 finalize 语句）；另有 `PRAGMA secure_delete=ON`；`secure_delete` 默认由编译期 `SQLITE_SECURE_DELETE` 决定，通常为 off | SQLite官文 | [Q5] §2；[Q6] |
| D08 | OH 源码 `Configure` 未见 `PRAGMA secure_delete`、`PRAGMA auto_vacuum`；`VACUUM` 不在 `IsSupportSqlForExecute` 白名单（DDL/INSERT/UPDATE/PRAGMA），走 `execute('VACUUM')` 会返回不支持该 SQL（801/`E_NOT_SUPPORT_THE_SQL`）；`executeSql('VACUUM')` 是否可行未实测 | 源码 + 推断 | [S11]；[S5] `Configure`；[S9] |
| D09 | 未开启 `auto_vacuum` 时，大量删除后数据库文件不会自动缩小；`auto_vacuum` 需在建库时配置（未通过 StoreConfig 暴露）；WAL 的自动 checkpoint 只负责把 WAL 写回主库并复用 WAL，不等于文件收缩 | SQLite官文 + 推断 | [Q5]；[S1]/[S5] 无 auto_vacuum 设置 |
| D10 | 完整性检查：SQLite `PRAGMA quick_check` / `integrity_check` 可检测部分物理一致性/损坏；OH 默认不自动做（`IntegrityCheck` 默认 `NONE`，源码 `CheckIntegrityOnOpen` 按配置 1=quick/2=full 执行，仅 writer；`RdbStoreConfig.checkType_ = IntegrityCheck::NONE`）；官方 RDB 指南把 14800011 交给备份恢复/重建处理 | 源码 + 官文-OH + 推断 | [S5] `CheckIntegrityOnOpen/INTEGRITIES`；[S3] `IntegrityCheck` 默认；[D1]/[D2] |
| D11 | `execute('PRAGMA journal_mode')`/`synchronous`/`wal_autocheckpoint`/`page_size`/`foreign_keys`/`secure_delete`/`busy_timeout`/`quick_check` 这类单列 PRAGMA 从源码返回值路径看会返回第一列值（可作启动时“实际生效值”探针）；但 `execute` 默认走 writer 连接（`GetStatement(sql, read=false)`），读/事务连接上的 per-connection PRAGMA 可能不同；`PRAGMA journal_mode` 本身是持久化到库文件的，`synchronous`/`foreign_keys`/`secure_delete`/`busy_timeout` 是连接级的 | 源码 + SQLite官文 + 推断 | [S9] `HandleDifferentSqlTypes`、`GetStatement(..., read=false, ...)`；[S10]；[Q1]/[Q3]/[Q6]；**待真机验证** |

---

## 3. 事务模型（问题 2）

### 3.1 三代事务 API 对照

| 代次 | API | 同步/异步 | 语义与约束 | 证据 |
|---|---|---|---|---|
| 第 1 代（API 9+） | `store.beginTransaction(): void`；`store.commit(): void`；`store.rollBack(): void`（注意拼写 rollBack 大写 B） | 同步 void | 事务绑定 RdbStore；**不允许嵌套；不支持多进程或多线程**；期间 store 上其它 `execute/insert/update/delete/query` 属于该事务；commit/rollBack 结束事务；源码连接池有单事务槽 `transactionUsed_` + 2s 等待；`BaseTransaction` 栈是历史实现痕迹，不得依赖 savepoint 嵌套 | [SDK] L5316–5351、L5395–5409、L5450–5467；[D11]；[S7] `AcquireTransaction`；[S14] |
| 第 2 代（API 12，txId） | `store.beginTrans(): Promise<number>`；`store.execute(sql, txId, args)`（或相关带 txId 接口）；`store.commit(txId): Promise<void>`；`store.rollback(txId): Promise<void>` | Promise | 返回 txId；不同 txId 可隔离事务；**官方文档（镜像）称“仅支持向量数据库使用”**，且本地 SDK 的 `beginTrans` 仍抛 801 等通用错误；本轮未在真机确认普通 RDB 上的可用性；**不要与第 1/3 代混用** | [SDK] L5352–5497、L5253–5288；[D11] beginTrans；[D9] 论坛“三套接口不能混用” |
| 第 3 代（API 14+，推荐） | `store.createTransaction(options?: TransactionOptions): Promise<Transaction>`；`Transaction` 上 `execute/executeSync/querySql/...`；`commit(): Promise<void>`；`rollback(): Promise<void>` | Promise | 每次创建返回独立事务对象，不同事务对象之间隔离；默认 `DEFERRED`，可 `IMMEDIATE/EXCLUSIVE`；**同一 store 同一时间只支持一个写事务**；写事务未释放时创建 IMMEDIATE/EXCLUSIVE 或 store 写操作返回 14800024；DEFERRED 首次写时也可能 14800024；最多同时 4 个事务对象，超过 14800015；commit/rollback 关闭事务对象和它创建的 ResultSet；commit 前必须 await 完所有异步 SQL；事务对象的增删改不触发 `on('dataChange')`；官方建议优先 createTransaction | [SDK] L6384–6403、L6466–6540、L1664–1714、L7315–7406；[D11]；[S8] `MAX_TRANS=4` |

**关键差别（工程语义）**
- 旧 `beginTransaction` 是“store 级全局事务开关”：任何线程/任务对同一个 store 的写入都会落入这个事务或撞锁，所以官方直接禁止跨线程/嵌套。`createTransaction` 是“事务对象专职连接”：只有 `Transaction` 上的方法属于该事务；同时其他 store 写操作会撞 14800024，直到提交/回滚。**因此 v5 应只使用 `createTransaction`，写入完全收口到一个逻辑写者。**
- 旧 API 是同步 void，无法 await 内部 SQL；调用方若在 `beginTransaction` 后发起未 await 的 store 异步写入就 `commit`，同样可能丢失操作。`createTransaction` 的 `commit()` Promise 明确要求先完成异步 SQL。
- txId 系列与事务对象系列的“并发模型”未由文档完整定义；本轮只确认 API 存在及“仅向量库”的官方旧说明。把它作为兼容路径研究可以，**不作为 v5 主路径**。

### 3.2 单写连接、多读连接与并发限制

- **写**：固定 1 条写连接（[S7]）。同一时间只能有一个写操作。`IMMEDIATE` 在创建事务对象时就取得写事务锁，把冲突暴露在事务开头；`DEFERRED` 在第一次写时才升级，冲突可能发生在事务中间（要回滚并重做）；`EXCLUSIVE` 在 WAL 下与 `IMMEDIATE` 等价（[SDK] L1664–1694）。
- **读**：常驻 4 条读连接，可在无空闲时动态扩展（[D1]）；WAL 下读不阻塞写、写不阻塞读；单条 `SELECT` 或多语句读事务看到一致快照（SQLite WAL：每个读者有固定 end mark；[Q1] §2.2）。读连接是有限资源；`querySql` 返回的 ResultSet 必须 close；事务对象 commit/rollback 会关闭其创建的 ResultSet，但 store 级 `querySql` 的 ResultSet 仍需手动关闭。
- **事务对象上限**：4 个并发事务对象；超过 14800015。读事务也占名额；不要用多个 DEFERRED 事务做“长读”；长期持有事务对象既占名额又可能阻碍 checkpoint/WAL 回收。
- **线程/进程**：
  - `getRdbStore()` 本身不支持多线程并发（[SDK] L7425/L7470）→ 在唯一 owner 上下文初始化一次。
  - 同一进程不允许创建两个同名数据库（[SDK] L285–287）→ 不要用“两个同名 RdbStore”做读写分离。
  - 多进程访问：官方 FAQ/错误码明确警示；加密 `dataGroupId` 库不支持多进程；进程冻结会持锁导致其他进程开库 14800000/失败 → kernel 只允许单进程、单 RdbStore owner。
  - Worker 线程有独立上下文；不要把主线程创建的 store 直接传入 Worker（[D9]/[D10] 社区；SDK 未承诺跨 Worker 共享）。TaskPool 中调用 RDB 的官方建议存在（[D1] 查询建议），但 `getRdbStore` 初始化、事务开启、store 实例跨线程使用仍有风险，需真机测。
- **等待超时不是执行时长限制**：write/trans/read 的 2s/2s/1s 是获取连接/连接池等待（[S3] 字段注释、[S7]）；没有“事务超过 2s 被强制回滚”的公开规则。但写等待 2s 会让别的写方报 14800015/14800048/14800024；如果事务内有长计算/网络 await，会长期占住唯一写事务甚至连接，引发其他写方超时。官方 FAQ 直接建议“多线程环境中不要在任何线程开启事务”（针对旧 beginTransaction/整个 DB 的事务影响）。
- **行动规则**：一个单写者 actor（串行队列）独占 RDB 写入；读走 store 的 `querySql` 或短 DEFERRED 事务；所有 DB 调用（含 getRdbStore、DDL、备份/恢复、rekey）经同一 actor 或显式停写栅栏；禁止跨线程开旧事务。

### 3.3 异步 SQL 与 commit 的顺序（硬要求）

SDK 原文（`Transaction.commit`，[SDK] L6501–6505）：

> "When using asynchronous APIs to execute SQL statements, ensure that **commit()** is called after the asynchronous API execution is completed. Otherwise, the SQL operations may be lost. After **commit()** is called, the transaction object and the created **ResultSet** object will be closed."

工程规则：
1. 事务对象内每条 `execute/executeSync/querySql/insert/update/delete` 都必须 `await`（同步 API 也建议按同序执行），全部完成后再 `await tx.commit()`。
2. 不要在事务中进行网络请求、长时间计算、等待用户输入、跨线程回调；先把要写的数据准备好，事务只包 DB 写。
3. `commit()` 返回后事务对象与它创建的 ResultSet 已关闭，再用会 14800014；`rollback()` 同理。
4. 异常处理：任何 SQL 抛错后应尝试 `await tx.rollback()`（rollback 自身也可能失败/对象已关闭，需捕获并记录）；不要把“commit 抛错”当作“事务未提交”，进入 CommitUnknown 裁决（见 §4.3、§7.1）。
5. 事务内查询使用 `tx.querySql(...)`，不用 `tx.execute('SELECT ...')`（不支持）；ResultSet 在 `finally` 中 close。需要一致读多表时用同一个读事务或一条 JOIN 查询；不用 store 级查询混入写事务的判断。

**推荐写事务骨架**

```ts
async function runWrite<T>(work: (tx: relationalStore.Transaction) => Promise<T>): Promise<T> {
  const tx = await store.createTransaction({ transactionType: relationalStore.TransactionType.IMMEDIATE });
  try {
    const result = await work(tx);          // 内部所有 SQL 均已 await
    await tx.commit();                       // 唯一提交点
    return result;
  } catch (e) {
    try { await tx.rollback(); } catch (_) { /* 已关闭/已提交/未知：记录并走恢复裁决 */ }
    throw e;
  }
}
```

（`IMMEDIATE` 的收益：事务开始即暴露 14800024，避免在事务中段才发现锁冲突；代价是必须尽快完成。若高并发写很多，仍应由单写者队列串行执行，不依赖 SQLite/OH 内部等待。）

### 3.4 错误码速查（本内核相关）

| 错误码 | 公开含义 | 典型触发（证据） | kernel 对策 |
|---|---|---|---|
| 801 | Capability not supported | `execute`/`executeSql` 发出 BEGIN/COMMIT/ROLLBACK/ATTACH 等；写只读库；不支持 SQL（[SDK]/[S9]/[S11]） | 禁止用 SQL 发事务控制；禁止只读库写入；白名单校验 SQL |
| 14800000 | Inner error | 内部状态/空指针/IO/IPC；多进程冻结持锁；读连接写；根密钥生成失败；旧 API rollBack 无事务（`No transaction in session`）；[D5][D4][B24] | 视为不可自动恢复的故障；记录日志/进入只读；不要盲目重试写 |
| 14800010 | 数据库路径不合法 | 路径超 128 字节/rootDir 无权限/路径非法（[D5][SDK]） | 启动期校验配置；fail closed |
| 14800011 | 数据库文件异常/损坏 | 文件接口误操作、fd 误用、内存越界、拷贝不完整、db 与 wal 不匹配、密钥不匹配（[D5][D4]） | **allowRebuild=false**，停止写入，快速检查 + 备份恢复；不能当普通重试错误 |
| 14800014 | 目标实例已关闭 | ResultSet/Transaction 已 close/commit/rollback 后再用（[D5]） | 生命周期管理；事务后不复用对象 |
| 14800015 | 数据库无响应/忙 | 有读写/attach/detach 超过默认 2s；createTransaction 在并发高/事务满/锁冲突时抛出；4 个事务对象超限（[D5][SDK][B05][B08]） | 退避重试；缩短事务；单写者队列；最多 4 个对象；把 14800015 当短暂冲突 |
| 14800017 | StoreConfig 关键配置已更改 | area/securityLevel/读写权限等变化（[D5]） | 配置版本固定；升级走显式迁移/新库 |
| 14800020 | 密钥损坏/丢失 | HUKS 根密钥/密钥文件异常（[D5]） | 不可绕过；走恢复/密钥重建流程 |
| 14800021 | SQLite 通用错误 | 表/列不存在、SQL 语法、触发器 RETURN、空 IN 值等（[D5][D4]） | SQL 参数化与静态校验；迁移/契约测试 |
| 14800024 | 数据库文件已锁定 | 同进程已有写事务（Transaction doc）；两进程同时增删改；SQLITE_BUSY（[SDK][D5]） | 单写者；IMMEDIATE 提前暴露；短事务；重试 |
| 14800025 | 表被锁定 | 多进程/锁竞争/事务中交错写（[D5]） | 同上 |
| 14800028 | 磁盘 I/O 错误 | 文件不存在/只读/空间不足/损坏（[D5]） | 空间配额与只读降级；保留证据 |
| 14800029 | 数据库已满 | 数据过大/磁盘不足（[D5]） | 容量预算、GC、备份清理；只读降级 |
| 14800032 | 约束冲突 | UNIQUE/CHECK/NOT NULL/外键等（[D5]） | 作为业务幂等/CAS 的正常分支处理，但注意事务可能已失效需 rollback |
| 14800047 | WAL 超过默认上限（512MB） | 长读事务/未关 ResultSet + 持续写入（[D5][D8][A04][A11][A12]） | 关闭 ResultSet、缩短读事务、控制批量写；不要把调大 WAL 当常规修复；触发后停止写入并恢复 |
| 14800048 | 写连接等待 2s、空闲连接用尽 | 多线程/多任务同时抢唯一写连接；连接池等待超时（[D7][S12]） | 单写者队列；写操作不在 UI 线程 etc；作为短暂冲突退避重试；**SDK 错误码表未列，需真机确认 JS 层实际码** |

---

## 4. 持久性边界（问题 1）

### 4.1 默认值与“是否可以配置”

| 项 | 平台默认（证据） | ArkTS 应用可配置？ | 运行时 `PRAGMA`？ | 结论 |
|---|---|---|---|---|
| `journal_mode` | WAL（[D1][S1]；`SetJournalMode` 按配置设置，默认配置 WAL [S3][S4]） | 否；`StoreConfig` 无字段（[SDK]） | `execute('PRAGMA journal_mode=...')` 源码上可发 PRAGMA（[S9][S11]），但会把库切出 WAL/影响连接池假设；且重开时 `SetJournalMode` 会按配置拉回 WAL（[S5]） | **默认 WAL；不支持应用配置；禁止运行时改** |
| `synchronous` | FULL（[S1][S2]；`SetWalSyncMode` 用 FULL [S5]） | 否；`StoreConfig` 无字段 | `PRAGMA synchronous=...` 是连接级；仅在 writer 上执行，读/事务连接仍 FULL（若未改），且不持久化；合法但会破坏持久性保证 | **默认 FULL；不支持应用配置；禁止运行时改** |
| `wal_autocheckpoint` | 100 页（[S1][S2][S5]）；SQLite 上游默认 1000 页，OH 显式改为 100 页 | 否 | `PRAGMA wal_autocheckpoint=...` 是连接级；只作用于执行它的连接 | **默认 100 页；禁止当作应用调优项** |
| `page_size` | 4096（[S1]/[S3]）；WAL 模式下后续不能改页大小（SQLite 文档） | 否 | `PRAGMA page_size` 建库前才有效；运行期无效/危险 | 固定默认 |
| `busy_timeout` | 2000ms（[S6]；每连接 `sqlite3_busy_timeout` [S5]） | 否；StoreConfig 无超时字段 | 可发 PRAGMA，但仅当前连接；连接池/事务连接不一致 | 保持默认；用应用层重试/队列，不靠改 busy_timeout |
| WAL 上限 | 512MB（[S1]/[S4]；错误码文档 [D5]）；native 可设 [512MB, 2GB-1]，Apply 无入口 | 否（[SDK] 无字段） | 无公开 PRAGMA；`SetWalLimitSize` 是 native 配置 | **512MB 硬边界；不允许靠“调大 WAL”掩盖未释放 ResultSet/长读** |
| WAL 持久化 | `PERSIST_WAL=1`（[S5]）；-wal/-shm 在最后连接关闭后可能保留（[Q1][Q2]） | 否 | 无 | `.db` 不是完整状态；备份/移动必须带齐或走 backup API |
| `foreign_keys` | SQLite 默认 OFF（[Q3]）；OH Configure 无设置（[S5]）；设备实际编译默认未知 | 否 | `PRAGMA foreign_keys=ON` 每连接，事务内 no-op（[Q3]） | **不得依赖外键**；需要时真机确认编译默认并逐连接启用（不推荐） |
| `secure_delete` | SQLite 默认由 `SQLITE_SECURE_DELETE` 决定、通常 off（[Q6]）；OH Configure 无设置（[S5]） | 否 | `PRAGMA secure_delete=ON` 每连接；只影响该连接后续删除、且不覆盖 WAL/备份/历史副本 | **不得把 DELETE 当擦除** |
| `auto_vacuum` | 默认不启用（SQLite 文档 [Q5]）；OH 未设置（[S5]） | 否 | 仅建库/特定条件下，且需 VACUUM；OH 未暴露 | 文件不自动收缩；空间管理要预算 |
| 显式 flush/fsync | **无**（[D1] A02）；`commit()`/`close()` 是仅有的完成信号 | 不适用 | 不适用 | 没有额外 flush API；不能拿 `close` 当“已 fsync” |
| 目录 fsync / 原子 rename | 平台不向应用暴露 RDB 内部目录同步；恢复/备份/重建里的 rename 无应用可控 fsync | 否 | 否 | 新建库/备份/恢复/删库的目录项持久性 **D3 未证实** |

**为什么 `PRAGMA` 不能当配置入口（推断，依据源码）**
- `execute` 源码 `GetStatement(sql, read=false, ...)` 走非读（writer）连接；而 `querySql` 等只读请求走读者连接；事务对象走各自事务连接（`trxConnMap_`，[S10]）。`Configure` 在每个连接打开时按配置设置 `synchronous=FULL`、`journal_mode=WAL`、`wal_autocheckpoint=100`、`busy_timeout=2000`，但之后在 writer 上发一次 `PRAGMA synchronous=NORMAL` **不会同步到已存在/之后新建的读连接与事务连接**（新连接仍由 Configure 设 FULL），形成同一库不同连接持久性/行为不一致。
- `PRAGMA foreign_keys`/`secure_delete`/`busy_timeout`/`wal_autocheckpoint` 均为连接级；`journal_mode` 虽持久化，但切出 WAL 会改变并发/恢复模型，且下次 `SetJournalMode` 会拉回；`PRAGMA wal_checkpoint(...)` 返回多列，`HandleDifferentSqlTypes` 对 `PRAGMA` 列数 >1 返回不支持（[S9]），因此大概率无法经 `execute` 手动 checkpoint（未实测）。
- 结论：**把 `execute('PRAGMA ...')` 当作只读探针（启动时记录实际值）可以；当作调优/持久性配置不可以。** 默认值可被应用误改，属于必须禁止的 API 误用面；代码审查/封装应拒绝含 `PRAGMA` 键名与 `BEGIN/COMMIT/ROLLBACK/ATTACH/VACUUM` 的任意 SQL（除受控的 `user_version`/健康检查）。

### 4.2 commit 到持久化的机制（证据链）

1. **写入**：事务中的 DML/DDL 在 SQLite 页缓存中修改；提交时把脏页追加到 `-wal`，追加一个“commit frame”（帧头数据库大小字段非 0 的帧）表示事务尾部并结束（[Q1] §2、[Q2] §3）。
2. **同步**：`synchronous=FULL` 时，SQLite 在每次事务 commit 返回前对 WAL 做同步（[Q1] §2.3：“Writers sync the WAL on every transaction commit if PRAGMA synchronous is set to FULL”）；`NORMAL` 下不保证掉电持久性。
3. **返回**：`commit()` Promise resolve 时，按 SQLite 语义，提交记录已写入并同步 WAL（假设 OS/文件系统/闪存诚实执行 flush）；尚未 checkpoint 到主 `.db` 也没关系，`-wal` 是持久状态的一部分。
4. **恢复**：下一个打开者运行 WAL recovery：扫描 WAL 帧、校验每帧 checksum、遇到第一个无效 checksum 停止，`mxFrame` 取最后一个有效 commit frame；据此恢复已提交事务，物理尾部坏帧/未提交尾部不会被采纳（[Q2] §3；[Q1] §2.2）。
5. **checkpoint**：把 WAL 帧写回主库；checkpoint 自身先同步 WAL 再同步主库，然后可 reset WAL（[Q1] §2.3）。长读事务/未关闭 ResultSet 会阻止 checkpoint 越过读标记；WAL 可能持续增长，超过 512MB 触发 14800047（[Q1] §6；[D5]；OH 的实现 [S5] `LimitWalSize`）。
6. **OH 包装层**：`Configure` 设 WAL/FULL/auto-checkpoint/persist-WAL/busy_timeout；`TryCheckPoint` 在特定条件下调用 `sqlite3_wal_checkpoint_v2(TRUNCATE)`；`SetWalFile` 把 `user_version` 写入 WAL；**没有额外 flush API**（[D1][S5]）。OH 没有改变 SQLite 的“commit 返回前同步 WAL”原则，也没有提供比 SQLite 更强的持久性证明。

### 4.3 崩溃/断电持久性边界（必须分级表述）

| 场景 | 应有裁决 / 可证程度 | 证据类型 | 工程要求 |
|---|---|---|---|
| S1. `commit()` resolve 成功后，进程被系统杀/用户强停/`kill -9` | **强推断：已提交数据在重新打开后存在**（WAL+FULL 每次 commit 同步 WAL；`PERSIST_WAL` 保留 WAL）。**HarmonyOS 真机未证实** | SQLite官文 + OH 默认 + 源码；未证实（设备） | 列为真机必测 T01/T02；在通过前不得对外宣称“进程被杀必保留”为已证明 |
| S2. `commit()` resolve 成功后，设备瞬间断电/硬重启 | **未证实**。SQLite FULL 的设计目标是在 OS/FS/硬件正确执行 flush 时保证持久；实际 HarmonyOS 设备/文件系统/闪存行为未知；RDB 无 flush 可调 | SQLite官文 + 未证实 | 不得宣称 D3/掉电持久；可测量真机断电测试（若测试条件允许）；至少把“系统 kill/应用被杀”与“掉电”分开标注 |
| S3. `commit()` 在途被杀；Promise reject/超时；JS 引擎异常；系统冻结 | **结果未知（CommitUnknown）**。事务可能已落 WAL 并返回成功、也可能未提交；SQLite 恢复会自行决定完整提交帧是否存在 | 推断（SQLite WAL 恢复 + 异步 API） | 不得假设回滚/提交；重开库后按 commandId 查询权威表裁决；外部副作用另按协议处理；记录 unknown 状态 |
| S4. 未提交事务期间崩溃 | **推断：回滚/丢弃**；WAL 无 commit frame 的尾部不被恢复采纳（[Q2] §3）；SQLite 自动回滚未提交事务 | SQLite官文 + 推断 | 事务内不要混入“先发外部请求后依靠回滚撤销”的语义；外部副作用不能由 DB 回滚 |
| S5. checkpoint 中崩溃/断电 | **推断：已提交事务仍在 WAL 或主库；SQLite 恢复保证不丢已提交帧**；但 checkpoint 部分完成后的主库/ WAL 状态依赖 SQLite 正确性与存储 flush；WAL-reset bug（3.7.0–3.51.2）是真实平台风险 | SQLite官文（[Q1] §2.3/§11；[Q2]） | 不手动删 `-wal`/`-shm`；不绕过 WAL；真机报文 `sqlite_version()` 并评估是否含修复；多连接并发 checkpoint 压力测试 |
| S6. 事务提交成功但尚未 checkpoint，应用被卸载/清理数据 | 卸载会清理数据库及临时文件（[D1]）；不做持久保证 | 官文-OH | 不在支持范围内；升级/备份策略要在应用层做 |
| S7. 首次建库/首建 `.db`/`-wal`/`.pub_key`、备份、restore rename、deleteRdbStore 的目录项持久性 | **未证实 D3**：RDB 没有暴露目录 fsync/rename 控制；源码 restore/backup 用 rename/copy 但无应用可控目录同步；与 v4 文件持久根同一缺口 | 源码 + 推断 | 不宣称“新建库在掉电后必存在/恢复”；启动时校验库存在、完整性、备份；允许重建+恢复路径 |
| S8. 数据库损坏（14800011） | SQLite 完整性检查/打开可能检测到部分损坏；损坏后数据不一定可恢复；`allowRebuild=false` 时开库/操作失败而非静默重建 | 官文-OH + 源码 | **禁止 `allowRebuild=true`**（会删库并建空库）；启动做 quick_check/完整性探针；保留备份并做 restore 演练；损坏时 fail closed/只读 |
| S9. 应用退后台被冻结时持有事务/写锁 | 进程冻结会持续持锁；其他进程开库/操作失败或 14800000；解冻后恢复；本进程可能在事务中段被冻结 | 官文-OH（[D4]） | 不在后台时操作 DB；关键写事务前申请短时任务/加快事务；写事务短且不 await 网络；单进程 |
| S10. 多进程同时访问同一个库 | 官方不建议；加密 dataGroup 库不支持多进程；会出现 14800024/14800000/冻结持锁 | 官文-OH + SDK | 单进程单 owner；通过应用层 IPC 把写集中到一个进程 |
| S11. 备份后旧库损坏，执行 restore | restore 需要关闭所有 ResultSet、备份文件通过 integrity_check 且无 `-wal`，源码用临时文件+rename/copy 替换并重开池；**中途崩溃/断电后的状态未证实** | 源码 + 官文-OH + 未证实 | 真机注入 backup/restore 中断（T20）；保留 restore 前备份；失败后校验完整性并重试/只读 |
| S12. 加密数据库 rekey/rekeyEx 中断 | 源码 `Rekey` 先拿全部连接、关连接、改 key、重建池；失败回退旧 key；中途崩溃后的 key 文件/db 状态 **未证实** | 源码 + 未证实 | 备份后再 rekey；真机故障注入；启动时以 `rekey` 后能否正常打开为准 |

**持久性总结（可用于答复）**
- 官方只明示“默认 WAL + FULL、无 flush API、数据插入即保存在持久化文件”。这**不等于**“平台承诺断电后不丢”。
- 按 SQLite 机制，`commit()` 成功返回在 FULL 下是“WAL 已同步”的强语义；因此 v5 可以把 **`commit()` resolve** 作为数据库事务的应用层线性化点候选，但必须同时承认：
  1. 真机进程杀/掉电未验证；
  2. Commit 在途/异常返回时结果未知；
  3. 目录项/新建文件/备份恢复/密钥轮换的持久性未证实；
  4. 外部副作用永远不在 DB 事务内。
- 因此 v5 的 durableLevel 标注必须保留：**RDB 只承诺“由平台在 commit 返回时给出的持久性等级”，应用不能凭空升级为 D3/掉电级**；在真机实验通过前写“DB commit 返回（设备 kill 待验证）/真机掉电未验证”。

---

## 5. 数据规模与限制（问题 3）

### 5.1 硬边界与建议值

| 项 | 数值/语义 | 证据 | 设计影响 |
|---|---|---|---|
| 单行大小 | **建议 ≤2MB**；超 2MB “插入成功、读取失败”；SDK 说单条记录不能超过 2MB，否则 get 失败/抛异常；与 8MB 字符串规则并存 | 官文 [D1]；SDK L6541–6552；[D4] 14800012 | **不要把 2MB 当可用预算**：单行/单值远小于 2MB；大对象（工具输出、文件、摘要原文）只存小引用或分块 BLOB；块大小建议 128KB–512KB（工程建议，非平台值）并实测 |
| 单字符串字段 | 最大写入 8MB，超出截断仅保留前 8MB；>8MB 建议 Blob | SDK | **截断是静默的**：不能存 8MB 以上字符串并假定完整；敏感数据/JSON 必须校验长度；Blob 仍受 2MB 行读限制（待真机确认 Blob 行语义） |
| 单次查询 | 建议 ≤5000 条；在 TaskPool 查询；SQL 简洁；分批 | 官文 [D1] | 列表/重建/完整性扫描必须分页（keyset/rowid 分页，避免 OFFSET 大偏移）；每次查询后立即处理并 close ResultSet；不要一次查全会话历史 |
| ResultSet | 必须 close；未关闭占读连接/可能泄漏 FD/内存；阻碍 checkpoint，导致 WAL 膨胀/14800047 | 官文 [D1][D8]；SDK | 封装 `queryAll` 在 `finally` 中 close；禁止把 ResultSet 跨 await/长生命周期持有；事务 commit/rollback 只自动关闭该事务创建的 ResultSet |
| WAL 上限 | 默认 512MB；错误 14800047；长读事务/未关 ResultSet 时持续写是最常见原因；不可在 ArkTS 调大 | [D5][D8][S1][S4] | 把“无长读事务、ResultSet 即用即关、批量写≤N 行/事务”作为硬规则；监控/压测 WAL 高水位；14800047 发生时停止写入、关闭/回滚所有读与事务、必要时重开库；**不要删 -wal/-shm** |
| auto-checkpoint | 100 页（约 400KB）触发；另有 20MB start / 256MB warning 的 TryCheckPoint 逻辑 | [S1][S5] | 高频 checkpoint 可能让偶发 commit 变慢（SQLite 文档：触发 checkpoint 的 commit 较慢）；WAL 小不等于没有提交延迟抖动；需真机测 commit P99（T05/T24） |
| 写事务并发 | 1 个写事务；4 个事务对象（含读事务）；写/事务连接等待 2s；busy_timeout 2s | [S8][S3][S7] | 单写者队列；事务短；读事务短；不要在事务内 await 网络/长计算；不要开 5 个事务对象 |
| 长事务风险 | 占唯一写连接/写事务；其他写方 2s 后 14800024/14800048/14800015；WAL 无法 reset/checkpoint 可能受阻；事务对象占 4 个名额之 1；崩溃时整事务丢；后台冻结时持锁 | 推断（结合 [B01]–[B26]、[Q1] §6） | 事务粒度 ≤ 一次业务事件 + 必要的物化更新；大导入分批 200–1000 行（论坛经验，非平台硬值）；事务内无网络/无文件扫描；每个 commit 是持久点，不是每条 SQL |
| 数据库文件 | 删除不自动收缩；无 auto_vacuum/VACUUM 公开入口；长期运行文件只增不减（自由页复用） | 推断 [Q5]、[S11] | 配额管理：按会话/对象上限、GC、必要时备份+重建新库（应用级 compaction，需要切库/恢复流程，不能在线 VACUUM） |
| 备份/恢复 | backup 生成一致快照（由引擎执行，文档未给并发写保证）；restore 需关闭所有 ResultSet、备份校验、无 -wal；可能占额外空间与全库停顿 | 源码 [S7]、官文 [D2] | 备份窗口停写或严格 quiesce；备份后做完整性校验；恢复演练（T20）；备份文件与当前库同加密 key 的生命周期管理 |
| 加密 | 有性能开销（页加解密/HMAC/KDF）；rekey 停全部连接；`cryptoParam` 每库一份；加密不改变上述所有限制 | 官文 [D3]、源码 [S4][S7] | 选默认/自定义参数前做性能基准；密钥放 HUKS/安全存储，不落普通文件；rekey 只在维护窗口做 |
| 内存/SQLite 限制 | `sqlite3_soft_heap_limit(8MB)`；`SQLITE_MAX_COLUMN=2000`（源码 `GlobalExpr`）；SQLite 有变量数/表达式深度/复合 SELECT 等限制（[D4] 14800021 排查提及） | 源码 [S1]；官文 [D4] | 单表列数不要接近 2000；动态 SQL 参数数量分块；IN 列表分块；复杂查询拆开；在数据模型上避免宽表 |
| 数据库名/路径 | 同进程同名库禁止；`customDir` ≤128 字节；WAL 持久化；路径非法 14800010 | SDK [A06][C07] | kernel 使用专用名称 + 短 `customDir`；启动校验路径；不与旧版 DB 共用 name |

### 5.2 建议的工程预算（Guncat v5 内部草案，不是平台承诺）

- 事件行：JSON 载荷目标 ≤ 64KB；硬校验 ≤ 256KB；超出写 Blob 分块表（块 ≤ 256KB，单行远小于 2MB）；加密后长度同样校验。
- 工具结果/文件/原始引用：不整段进 DB；存内容寻址 Blob（分块）或外部文件 + 小块元数据；摘要文本进事件；完整原文按需读。
- 单次查询：≤500 行（保守，远低于 5000 建议）；重建/GC/导出使用 keyset 分页 + 短读事务，轮转批次；避免长时间持有读事务。
- 写事务：最多 1 事件 + 1 状态 CAS + 1 命令记录 + 若干引用/索引更新；典型 < 50–100ms；目标 P99 < 250ms（待真机测）；任何事务不得包含网络/文件/等待。
- WAL 高水位：观察 20MB/64MB/128MB 档；超过设计阈值就暂停大批量写，让后台 checkpoint 追上（不要调用未支持的 checkpoint PRAGMA）；WAL 上限 512MB 是失败线，不是工作线。
- 事务对象：写入仅 1 个；读事务并发 ≤2–3（保守，上限 4 且与写事务共享名额）；读事务只包一次查询/小批量。
- 备份：每日/升级前/隐私擦除前/高风险操作前；保留 N 份（按产品策略）；备份与主库同 key 时密钥销毁必须涵盖备份。

---

## 6. schema 迁移与完整性检查能力（问题 4）

### 6.1 能力清单

| 能力 | 是否可用 | 证据与说明 |
|---|---|---|
| `PRAGMA user_version` | 可用 | 官方示例在事务内读/写 `PRAGMA user_version`（[D1]）；`RdbStore.version` 属性映射该版本（[SDK] L3790–3813，API 10+）；`execute('PRAGMA user_version')` 返回 number（源码单列 PRAGMA 返回值 [S9]）；源码 `SetWalFile` 打开时把 `user_version` 写入 WAL，保证在 WAL 未 checkpoint 时也能读到版本（[S5]） |
| `ALTER TABLE` / `CREATE TABLE` / `DROP` / 索引 | 可用（DDL） | `execute` 白名单含 DDL（[S11]）；官方迁移示例直接 `CREATE/ALTER`（[D1]）；**注意**：DDL 触发 `HandleSchemaDDL` 检查 `PRAGMA schema_version`，若变化会写 `.db-compare` 并 `RestartConns`（清理读/事务连接并重建，[S9]）；DDL 必须在无并发事务/单写者停机或启动期执行 |
| 事务内 DDL | 官方示例支持 | [D1] 示例把建表/改表/降列/`PRAGMA user_version` 放在一个 `createTransaction` 中，成功后 commit；但源码的 `RestartConns` 与事务内 DDL 的交互（事务连接被清理？）本轮未在真机验证 → **T16 必测**；更保守做法：启动期短暂独占，先在一个事务内完成 DDL+user_version 提交，然后关闭并重开 RDB，再启动读写 |
| `execute` 对所有 DDL/DML 的返回 | 可用 | `UPDATE/DELETE/REPLACE`→changes；`INSERT`→rowid 或 -1；DDL/PRAGMA→按列数（[S9]）；`execute` 不支持 SELECT/多语句/前导注释（[SDK][S11]） |
| `executeSql` | 可用但不推荐 | 返回 void；无返回值/受影响行数/rowid；BEGIN/COMMIT/ROLLBACK 被拒 801；本地 SDK 未标 deprecated，但官方文档建议优先 `execute`（[SDK][D6][S9]）；v5 只用 `execute` + `querySql` |
| `querySql` 查询 | 可用 | 返回 ResultSet；必须 close；可 `SELECT`/PRAGMA 只读？PRAGMA 作为查询的可行性未实测（T03 探针用 `execute` 即可） |
| 约束：UNIQUE / NOT NULL / CHECK / PRIMARY KEY | 可用（推荐） | SQLite 原生约束；违反抛 14800032（[D5]）；这些约束在每条 DML 及提交时强制，不依赖 PRAGMA；用于 commandId PRIMARY KEY、事件 (agg_id, seq) 主键、CAS 依赖 version 字段 |
| 外键 | **不能依赖** | SQLite 默认 OFF、按连接、事务内 no-op（[Q3]）；OH Configure 未设置（[S5]）；设备编译默认未知；阻碍/级联动作还会影响 changes 计数（[Q4]）。用应用层同事务校验 + 引用表 + GC 扫描替代 |
| 触发器 | 官方称支持，但限制多 | [D1] 称支持触发器；[D4] 14800021 排查提到“触发器语句中不要存在 `RETURN` 关键字”；触发器造成的辅助改动不计入 `changes()`（[Q4]）；回调/异常/DDL 交互复杂。v5 不建议用触发器做核心不变量/审计/擦除，必要时仅作辅助并测试 |
| `PRAGMA quick_check` / `integrity_check` | 可用（建议启动时做 quick_check） | 源码 `CheckIntegrityOnOpen` 按配置执行 `PRAGMA quick_check` 或 `PRAGMA integrity_check`（[S5]）；默认 `IntegrityCheck::NONE`（不自动做）；`execute` 对单列 PRAGMA 返回值（[S9]）：`execute('PRAGMA quick_check')` 期望返回 `"ok"`；损坏时 `integrity_check` 可能返回多行错误，建议用 `querySql` 或捕获 14800011 后由恢复流程处理（**待真机 T03/T15**） |
| `PRAGMA integrity_check` 是否能发现逻辑篡改 | 不能作为认证 | SQLite 完整性检查是物理/结构一致性检查，不是防篡改 MAC；拥有 SQL 写权限的应用/攻击者可以改行并保持 B-tree 自洽。若 v4 需要审计不可伪造/防篡改，必须保留应用层哈希/MAC/链（或至少在导出/审计层校验）；RDB 只提供 ACID 与访问边界 | 
| `busy_timeout` | 2000ms 默认，应用不可整体配置 | [S6]；每连接 PRAGMA 只影响当前连接；写/事务连接等待 2s 后 14800015/14800048/14800024；用应用层退避重试 |
| `PRAGMA journal_mode` / `synchronous` 查询 | 可做启动探针 | 单列 PRAGMA 返回值（[S9]）；默认应为 `wal` / `2`（FULL）；但要记录在 writer 连接上读到的值；若与预期不符，立刻停止并告警（可能被运行期 PRAGMA/配置改变） |
| 数据库版本与 schema 迁移的原子性 | 设计上可做到 | 在同一个写事务内：检查 `user_version`、逐版本执行 DDL、写 `PRAGMA user_version=N`、其他迁移数据；commit 全有或全无；失败 rollback；迁移前先备份（backup 或已验证的副本）；迁移后 quick_check + 重开验证；**升级逻辑多时拆成多个独立串行事务**（官方指南建议 [D1]） |

### 6.2 推荐迁移流程（v5）

```
启动（单 owner 上下文，先不接业务流量）
1. getRdbStore（config: allowRebuild=false, isReadOnly=false, customDir=...）
2. 记录启动探针：PRAGMA journal_mode / synchronous / page_size / wal_autocheckpoint / foreign_keys / secure_delete / user_version / SELECT sqlite_version()
3. 记录 store.rebuilt（必须 NONE；若 REBUILT → 不信任，走恢复/初始化流程）
4. 备份前健康检查：PRAGMA quick_check == 'ok'（失败 → 14800011 恢复流程）
5. 读 user_version；如果 == 0（新库）→ 初始化 schema 到 CURRENT，并写 user_version=CURRENT（一个事务）
6. 如果 < CURRENT：
   - 先创建经过验证的备份（backup 到新文件名；校验备份完整性）
   - 在一个 IMMEDIATE 事务中依次执行各版本 DDL + 数据回填 + PRAGMA user_version=N（失败 rollback）
   - commit 后关闭/重开 store（规避 DDL 触发的连接池重建/缓存状态不确定性；真机 T16 可决定是否需要）
   - 重开后再执行 quick_check + user_version + 关键表计数/不变量检查
7. 如果 > CURRENT（降级）：不自动改库；只读/拒绝启动，要求用户升级或走显式降级导出恢复
8. 加载/重校验快照、事件-状态一致性、commandId/CAS 完整性；启动单写者队列
```

说明：`HandleSchemaDDL` 的 `.db-compare` 会把所有 DDL 明文追加到 `<db>-compare`（[D4][S9]）——迁移语句中的表名/列名会留下明文元数据文件；隐私/擦除范围要把 `.db-compare` 算进去。

### 6.3 完整性检查策略

- **启动时**：`PRAGMA quick_check`（快）→ 若异常，停止写入；可选在后台/维护窗口做完整 `PRAGMA integrity_check`（可能较慢，尤其大库/大 BLOB；真机测耗时 T15）。源码默认不自动检查；应用的检查成本需预算。
- **每次打开**：SQLite 会在打开时自动做 WAL 恢复（不是应用级 integrity_check）；14800011 仅在损坏/密钥问题时出现。不要把“能 open 成功”当已通过完整校验。
- **提交后逻辑校验**：事件序号连续性、state.version 与 events 最大 seq、commandId 唯一性、引用完整性、快照头一致；这些是应用 SQL 不变量检查，可抽样或周期全量（在只读事务中跑，避免阻塞写）。
- **损坏处理**：allowRebuild=false，绝不静默重建；停止写入→保留现场（必要时备份损坏文件只读）→从最近已验证备份 restore（先关闭所有 ResultSet、停写、校验备份无 -wal）→验证后再恢复服务；若备份也失败，进入只读/显式数据救援，不得以空库继续冒充恢复。

---

## 7. 逐项可行性与实现方案（问题 5）

> 以下均为“应用层协议如何落在 RDB 表/事务上”的设计草图，不是已实现/已验证代码。

### 7.1 commandId 幂等 — **可行**

**做法（推荐）**：单写事务内先查后写，不依赖 INSERT 返回值。

```sql
CREATE TABLE commands (
  command_id TEXT PRIMARY KEY,
  request_hash TEXT NOT NULL,     -- 规范化后请求的 SHA-256，防同 key 不同内容
  result_json TEXT NOT NULL,
  committed_at INTEGER NOT NULL
);
CREATE TABLE events (
  agg_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  command_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (agg_id, seq)
);
CREATE TABLE aggregates (
  agg_id TEXT PRIMARY KEY,
  version INTEGER NOT NULL,
  state_json TEXT NOT NULL,
  last_event_seq INTEGER NOT NULL
);
```

流程（`IMMEDIATE` 事务）：
1. `SELECT request_hash, result_json FROM commands WHERE command_id=?`（`tx.querySql`，ResultSet close）。
2. 若存在：若 `request_hash` 与本次不一致 → rollback，报 IdempotencyConflict；否则 rollback（只读结束）并返回已存 `result_json`。因为单写者，不存在并发插入竞态；`PRIMARY KEY` 仍兜底。
3. 若不存在：CAS 更新 `aggregates`（见 7.2）；插入 `events`；插入 `commands`；`commit()`。
4. 成功返回结果。若 commit 结果未知（抛错/超时/进程被杀后重启）：重新打开/读取 `commands`：
   - 存在且 hash 相同 → 已提交，返回存储结果（幂等重放）。
   - 不存在 → 视为未提交；可以安全重试（同一 commandId）；但外部副作用（见 §9）不能由本表撤销。
   - 存在但 hash 不同 → 数据异常/密钥碰撞/调用方复用 ID，拒绝并告警。

**证据支撑**：`changes()` 与 `execute` 返回值语义（[S9][Q4]）；`PRIMARY KEY`/UNIQUE 约束（SQLite/14800032）；WAL 事务原子性（[Q1][Q2]）。**注意**：`execute(INSERT)` 对 `ON CONFLICT DO NOTHING` 返回 -1（`Changes()==0`）是源码行为，但不是唯一路径；`WITHOUT ROWID` 表的 LastInsertRowId 语义未验证，不建议依赖。若需要以“INSERT 返回值”作为唯一判据，必须真机验证 T09。

### 7.2 expectedVersion CAS — **可行**

```sql
UPDATE aggregates
SET version = version + 1, state_json = ?, last_event_seq = ?
WHERE agg_id = ? AND version = ?;
```

- `execute` 返回 `Changes()`（[S9]）：`=== 1` → CAS 成功；`=== 0` → 版本冲突（读当前版本，按协议拒绝或重试）；>1 不应出现（主键保证 agg_id 唯一）。
- 必须与 commandId 记录、事件插入在同一事务内；CAS 失败 → rollback，不记录 commandId、不插入事件。
- 若在事务外先读 version 再更新，会有竞态；必须 `WHERE version=?` 原子判定，不能只靠先读。
- 如果用 `store.update(values, predicates)` 也可返回受影响行数（SDK 文档），但要构造 predicates；raw SQL + execute 更直接、字段/条件可控。
- 陷阱：`changes()` 只统计直接修改的行，不含触发器/外键辅助变化（[Q4]）；不要用 `REPLACE`/`INSERT OR REPLACE` 改状态行，否则会绕过 CAS/变成 UPDATE 返回 changes 语义；不要依赖 `ON CONFLICT REPLACE` 隐藏冲突。

### 7.3 事件日志表与物化状态表同事务提交 — **可行**

- 一个 `Transaction`（`IMMEDIATE`）里：事件插入 + 状态 CAS/更新 + 命令记录 + 引用表更新，`await tx.commit()` 一次提交；SQLite 保证全成/全败；读者看不到半状态（单条 SELECT 看到一致快照；多语句需读事务）。
- 事件序号：`agg_id + seq` 主键；`seq = last_event_seq + 1` 由 CAS 的 WHERE/更新结果保证单调；插入冲突（同一 seq）会 14800032 → 事务回滚，防止分叉。
- 不把 `commandId` 存成多份；命令表与事件表用相同 command_id 关联；可加 `CHECK(length(...)...)` 作上限保护（但 CHECK 表达式/大小限制需测试；2MB 行限制优先靠应用校验）。
- 如果一次业务操作跨多个聚合，所有更新放同一事务或使用 saga/补偿；SQLite 事务不跨外部副作用。

### 7.4 单写者队列 — **可行且必要**

- RDB 只有 1 条写连接，但**内部等待只有 2s 且有超时错误**（14800048/14800015/14800024），不是“无限排队”；多线程/多任务直接抢写会偶发失败。
- v5：进程内唯一 `RdbActor` 串行执行所有 RDB 调用（或写队列 + 专用线程/TaskPool 任务）；`getRdbStore` 在 actor 内初始化；所有写/DDL/backup/restore/rekey/读事务都经 actor 排队；普通 `querySql` 读可短时间并发，但也要控制 ResultSet/读事务数。
- 不要跨线程传 `RdbStore`（社区/FAQ 风险）；不要在 Worker 重新 getRdbStore 同名库（同进程同名禁止）；多进程不开放。
- 队列背压：限制待写命令数/字节；合并小事件为批？**不要为吞吐把不相关业务事件合并成一个超大事务**；可按同一会话/同一聚合批次；每事务控制行数/字节；失败只回滚该批并让调用方按 commandId 重试。
- 单写者也是 v4 linearization point 的落点：commandId 查重 + CAS + 事件/状态/命令同事务；外部投递/发送仍在 DB 提交之后由协议层处理（见 §9）。

### 7.5 崩溃后从数据库重建 — **可行（在数据库未损坏前提下）**

- 重新打开 RDB 时，SQLite 自动做 WAL 恢复：已提交事务保留，未提交丢弃（[Q2] §3）；不需要自写扫描器。
- 启动重建：
  1. 打开库（`allowRebuild=false`），检查 `store.rebuilt` 必须 NONE。
  2. `PRAGMA quick_check`（必要时完整性检查）；`PRAGMA user_version` 校验 schema 版本。
  3. 在只读事务/单条查询中校验不变量：对每个聚合 `last_event_seq == MAX(events.seq)` 且 `state_json` 与事件回放一致（全量或抽样/增量）；命令表引用的事件存在；快照头指向的 snapshot 存在；引用表/根/墓碑一致。
  4. 若状态不可信：不要基于损坏状态继续写；从已验证快照/备份恢复，或读事件全量重放到临时表（同一 DB 的临时/影子表，单写事务原子替换；或新建库/恢复备份）。
  5. 若 14800011/损坏：fail closed，走备份恢复/重建新库；不要 `allowRebuild=true`。
- 重建的证明面从“帧 CRC/CommitMarker 解析正确”变成“SQL 事件回放/不变量检查正确”；必须写不变量测试与坏库/缺表/快照缺失/事件断号等负例。

### 7.6 快照 — **有条件可行**

- **读快照**：`store.createTransaction({transactionType: DEFERRED})` 开启读事务；首次读后固定 WAL end mark，事务内多条查询看到一致状态（[Q1] §2.2）；必须短且 close；不能跨网络 await 持有。单条 `SELECT` 也有一致快照，但多语句业务判断要显式读事务。
- **应用快照（推荐把快照作为数据行存 DB）**：在同一个写事务内插入不可变 `snapshots` 行（含 snapshot_id、applied_version、applied_seq、state_hash、payload/引用）并 UPSERT `snapshot_heads(agg_id→snapshot_id)`；事务提交即原子切换。读者以一条 JOIN/单条查询读取 head+row，得到一致视图。
- **锚点/版本**：v4 的 `{journalId, appliedSeq, appliedChainHash, stateHash}` 可映射为 `{schema_version, agg_id, applied_version, applied_seq, state_hash, snapshot_id}`；由于 DB 是唯一权威，不再需要“appliedChainHash 属于保留锚点集合”来证明快照与日志同一链——但必须有 `state_hash`/内容校验与应用级不变量，防止应用 bug 写入错配快照（v4 P0-2 的“appliedSeq=150 但状态在 100”问题在 RDB 里仍可能由应用 bug 产生，只是可用同一事务/版本读避免；恢复时仍要 verify）。
- **整库备份**：`store.backup(destName)` 是引擎级快照/备份，用于灾备、升级前、擦除前；备份不能替代逻辑快照（备份包含全部会话/密钥，恢复是整库回退）；备份与并发写的一致度/中断安全性需真机测（T19/T20）。
- **跨文件/跨库快照**：若引用外部 Blob 文件，DB 行 + 外部文件不共享事务；需要“先写临时文件/内容寻址文件→提交 DB 引用→清理无引用文件”的顺序与崩溃后对账；这与 v4 的 blob GC 问题相同，RDB 只解决元数据原子性。

### 7.7 GC 引用表 — **可行，但逻辑证明仍在应用**

- 表：`objects(id PK, kind, hash, bytes, external_path?, state, created_at, deleted_at)`、`refs(from_id, to_id, kind, PK(from_id,to_id,kind))`、`roots(root_id PK, object_id)`、`snapshot_heads`、`retention_manifest(gen PK, state, snapshot_id, created_at)`、`tombstones`。
- 在同一读事务/单条查询中计算可达集（`WITH RECURSIVE` 或应用迭代）；候选集 = 全对象 − 可达 − 固定根（审计/墓碑/运行根）；把候选清单写入 manifest（`manifest_items`）并提升 `retention_manifest.gen`，与 DB 行删除同一事务提交（若只删 DB 行）；外部文件在 DB 提交后删除，删除幂等（不存在的文件视为成功），之后写 `gc_completed` 或下次重跑收敛。
- 崩溃场景：manifest 已提交但外部文件未删 → 重跑删除；文件已删但完成标记未写 → 重跑（幂等）；manifest 后、删除前崩溃 → 读 manifest 继续；未提交 manifest 的任何候选不得删除。
- 不依赖外键/级联；用 `NOT EXISTS (SELECT 1 FROM refs ...)` 和周期 orphan 扫描；对 refs 建索引；分批删除小事务，避免大事务/WAL 峰值/2s 写超时。
- 证明：由于没有独立 Merkle/链，必须用测试证明 SQL 可达性/闭包算法正确（含边、根、墓碑、跨 branch）；可在 DB 中保存 closure 摘要用于审计，但不是 RDB 自动化保证。
- 若保留 v4 的“Merkle/链锚点”用于跨系统审计，则它们是应用层附加证明，不与 RDB 冲突；但不应再作为坏尾恢复机制。

### 7.8 隐私擦除 — **不可仅靠 RDB；有条件可行（加密钥销毁）**

**事实**：
- `DELETE`/`UPDATE` 只释放/改写逻辑行，SQLite 默认不擦除旧内容；`secure_delete` 默认通常关闭（[Q6]）；OH Configure 未设置（[S5]）；`VACUUM` 不在 `execute` 白名单（[S11]），即使能走其他路径也需要 2x 空间/无打开事务，且只处理主库文件；WAL/旧快照/备份/`.db-compare`（DDL 明文）/日志仍可能保留内容（[D4][Q5][Q1]）。
- WAL 中旧页会保留到 checkpoint 覆盖/重置；带 `PERSIST_WAL` 时 `-wal` 甚至长期存在；备份文件保留旧版本；`backup()` 会把库导出为独立备份（加密库的备份用同 key）。
- 官方加密支持：`encrypt=true` + 不配 `cryptoParam` 时由系统生成并保存 `.pub_key`；配 `cryptoParam.encryptionKey` 时开发者提供密钥，数据库不保存该密钥；`rekeyEx`（API 22）可调整加密属性/换 key；`rekey`（API 20）换 key（[D3][D4][SDK]）。

**v5 可采用的三种路径**：

| 路径 | 擦除粒度 | 前提 | 证据/风险 | 诚实声明 |
|---|---|---|---|---|
| A. 整库加密 + 应用自持密钥销毁 | 整个 DB（一个隐私域=整库，或把不同隐私域拆成多个加密 DB） | 使用 `cryptoParam.encryptionKey`；密钥不落普通文件、由 HUKS/安全存储托管；擦除时销毁密钥 + 删除库/ WAL/备份/临时文件 | 官方加密/自定义 key/rekey 存在（[D3][SDK][S4]）；**密钥销毁是否能在 HUKS 中保证不可恢复、备份/ WAL 是否用同密钥加密、系统备份/云备份副本是否清除：未证实** | “应用命名空间内已知密文副本已删除，密钥已销毁，旧副本不可解密”；**不宣称取证级擦除**（Flash 物理层） |
| B. 按会话/隐私域独立加密 DB | 单会话/单域 | 每 DB 独立 `cryptoParam` 密钥；删除该 DB 全部文件 + 销毁该 key；会话索引/指针需在应用层维护 | 多库管理、同名限制、备份/指针/目录项持久性、打开连接数、性能；RDB 没有“切换权威库指针”的原子原语（指针在 FS/另一个库） | 同 A，但只覆盖被删库；需写跨库一致性协议与灾备 |
| C. 应用层按对象/会话加密敏感载荷 + 密钥销毁（DB 存密文/引用/元数据） | 行/对象/会话 | 应用自管分域密钥（HUKS）；DB 里存密文 Blob/引用和最小元数据；删除/key 销毁 + tombstone | 密钥生命周期、加密开销、密钥丢失=不可读、备份副本密文仍在但不可解；RDB 只存密文 | 对敏感内容可实现较细粒度 crypto-shredding；非敏感元数据仍可按 A/B 策略；同样不承诺 Flash 物理擦除 |

**不建议**：
- 仅在单库中 `DELETE` 敏感行后声称“已擦除”——WAL/备份/自由页/`.db-compare`/日志可能残留；`secure_delete`/`VACUUM` 未获 RDB 公开契约支持，且即便启用也只影响当前连接/主库文件。
- 把加密 DB 的 `.pub_key` 当成“可销毁的密钥”同时保留自动生成的根密钥/keystore 备份：自动 key 由系统管理，不一定随删库销毁。
- 删除 `.db-wal`/`.db-shm` 来“清理”敏感数据——会破坏 WAL 记录/一致性，正确做法是停写、关闭所有连接/结果集、备份恢复或整体删库/轮换密钥。

**RDB 特有擦除范围清单（必须纳入）**：`.db`、`.db-wal`、`.db-shm`、`.pub_key`（若自动 key）、`.key_lock`、`.db-dwr`、`.db-compare`（DDL 明文）、同目录备份文件（`backup()` 目标）、`.arkData_restore.tmp` 等临时文件、应用日志/SQL 审计/错误日志（`SqlAnonymous` 仅把非关键字截断，不等于不会泄露；[S5] 相关日志）、HUKS 中的 key/备份、系统应用数据备份/迁移副本、导出文件/缓存/模型上下文/工具 spill 文件。v4 的“整个 conversation”擦除域在 RDB 里必须显式映射到这些对象。

**建议的 v5 擦除协议骨架**（与 v4 research/14 §9 对齐，但存储换成 DB+密钥）：
1. 确定擦除域（默认整 conversation）与依赖闭包（claims/quotes/summaries/checkpoints/snapshots/branch/audit/UI/search/cache）。
2. 停写（单写者栅栏），记录 `erase_intent`（事务内 tombstone + revoked 状态），提交（审计策略变更）。
3. 若擦除域=整库且产品接受：销毁应用自持 key（HUKS delete）+ 删除/覆盖所有库文件与备份；重新创建新加密库/新 key；原子切换应用层“当前库引用”（需处理目录项持久性；或用独立安全存储中的 active-generation 标记，测试）。
4. 若域<整库且仍需强擦除：用路径 C 重加密/销毁该域 key，或导出净化后的新库 + 新 key，再切换；不要在旧库中仅 DELETE。
5. 清理派生副本与日志；写 `erase_completed`（新库/新代次）；重启后验证旧域不可读、不复活。
6. 报告等级：默认“应用命名空间内已删除/不可解密”，取证级仅在密钥销毁与物理副本清理可证明时另议（与 v4 §9.6 一致）。

---

## 8. 陷阱清单（按风险排序）

1. **`allowRebuild=true` 会在损坏时自动删库并建空库**（[D2][S7]），对权威内核是不可接受的静默丢数据。保持 false；`rebuilt` 非 NONE 即视为数据丢失事件，走恢复；不要在异常后“改成 true 再开库”自动重建。
2. **异步 SQL 未完成就 commit()** → SQL 可能丢失（[SDK] L6501–6505）；事务内每条 SQL 必须 await，commit 前不得并发未决操作。
3. **旧 `beginTransaction` 不允许嵌套/多线程/多进程**；与 `Transaction` 对象/`txId` 系列混用语义不明。只使用 `createTransaction`，单写者。
4. **事务对象超过 4 个 → 14800015**；长读/长写事务占名额并可能致 14800024/14800015/14800048。读事务也要短；用完立即 commit/rollback。
5. **写事务未结束期间，store 上的其他写操作也返回 14800024**（[SDK] L6472–6478）；事务对象外不要穿插 store 写；不要并发两个写事务。
6. **写等待只有约 2 秒**（连接池/ busy_timeout）；多线程/多任务抢唯一写会 14800048/14800015/14800024；RDB 不是无限排队；应用层必须单写者队列 + 退避重试。
7. **`getRdbStore()` 不支持多线程并发**；同一进程同名库创建两次被禁止；不要在 Worker/任务间随手 getRdbStore/传 store；初始化一次，由 owner 持有。
8. **多进程访问/后台冻结持锁**：官方明确风险（14800024/14800000）；加密 dataGroup 库不支持多进程；进程退后台可能被冻结；不要在后台做 DB 写；事务内不要 await 网络/长计算。
9. **ResultSet 不 close** 会占读连接/泄漏 FD/内存，阻碍 checkpoint → WAL 膨胀 → 14800047；`finally` 必 close；不要跨 await 持有；store 级查询手动 close，事务对象 commit/rollback 才会自动 close 其创建的 ResultSet。
10. **WAL 512MB 默认上限**，不可通过 ArkTS 配置放宽；长读事务/未关 ResultSet + 持续写入是典型诱因；不要用“调大 WAL”或手动删 `-wal` 掩盖；14800047 后停写、清理读事务、恢复/重开；监控 WAL 文件大小。
11. **`PERSIST_WAL` 使 `-wal`/`-shm` 可能保留**；只复制 `.db` 会丢已提交事务或损坏库（[Q1]/[Q2]）；移动/备份用 `backup()`/`restore()`，不要文件拷贝单 `.db`。
12. **单行 2MB / 字符串 8MB 截断**：超 2MB 可能“插入成功、读取失败”；>8MB 字符串静默截断；不要依赖插入成功当可读；分块 Blob + 应用校验长度；Blob 行语义/上限真机验证。
13. **`execute`/`executeSql` 不支持多语句、前导注释、`BEGIN/COMMIT/ROLLBACK/ATTACH`（801）**；不要用 SQL 字符串模拟事务；用 `Transaction` 对象；`execute` 不支持 `SELECT`；查询用 `querySql`；`executeSql` 无返回值，不能拿 changes/rowid。
14. **`execute('PRAGMA ...')` 是连接级/危险**：`journal_mode` 持久化且重开可能被拉回；`synchronous/foreign_keys/secure_delete/busy_timeout/wal_autocheckpoint` 只影响执行它的连接（通常 writer），读/事务连接不同；不要当配置接口；把 SQL 白名单限制为受控语句，拒绝任意 `PRAGMA`/`VACUUM`/`ATTACH`/事务控制关键字。
15. **外键不可依赖**（默认关、按连接、事务内 no-op、OH 未设置）；用 `UNIQUE/NOT NULL/CHECK/PRIMARY KEY` + 同事务应用校验 + 引用表/orphan 扫描；若真机启用 FK，注意触发器/级联不计入 changes，且 DDL/连接差异。
16. **`changes()` 口径**：只计直接修改行；触发器、外键动作、ON CONFLICT REPLACE 的辅助变化不计；`DELETE` 与 `REPLACE` 走 `STATEMENT_UPDATE` 返回 changes；`INSERT ... ON CONFLICT DO NOTHING` 可能是 -1；CAS 按 `WHERE version=?` 的 `Changes()` 判 1/0（源码 [S9]+[Q4]）；真机测 T09。
17. **DDL 触发 `HandleSchemaDDL`**：检测 `schema_version` 变化并写 `.db-compare`、`RestartConns`（清读/事务连接重建）；迁移/DDL 在启动期独占执行，不在业务事务中混 DDL；官方示例的“事务内 DDL”与 pool 重启交互必须真机验证（T16）；`.db-compare` 含 DDL 明文，纳入隐私范围。
18. **事务内不要做外部副作用**：DB 回滚不能撤销已发请求/已写外部文件/工具调用；工具/投递的 DeliveryUnknown、send-armed 等仍需 v4 协议处理；RDB 只解决“事实表原子写入”。
19. **commit 抛错/超时/进程被杀≠回滚**：进入 CommitUnknown；重开/重读 commandId 裁决；不要用新 commandId 重试同一外部动作，不要直接回滚 live 状态；commit 成功回执丢失也要靠重读命令表识别“已提交”。
20. **备份/恢复不是无懈可击**：restore 需关闭所有 ResultSet、备份须 integrity_check 且无 `-wal`；restore 用 copy/rename + 清 tmp，崩溃窗口/目录项持久性未证实；`backup()` 可能受并发/空间/锁影响；不要在写事务中发 backup/restore；停写栅栏；演练恢复（T19/T20）。
21. **加密密钥生命周期**：默认生成 key 存 `.pub_key`、根密钥在 HUKS；自定义 key 不落 `.pub_key` 但应用必须可靠保管（丢失=14800011/不可读）；rekey 会关闭全部连接、失败恢复旧 key；备份与主库共用密钥；销毁 key 必须覆盖所有副本/备份；不要把“加密”当“已擦除”；加密不消除 2MB/WAL/5000 行等限制。
22. **`DELETE`/`UPDATE` 不擦除物理内容；`secure_delete` 默认 off、OH 未配置；`VACUUM` 不在 execute 白名单**；无公开 auto_vacuum；DB 文件不会自动缩小；不要声称取证级擦除；v5 隐私擦除用整库加密 + key 销毁或应用层分域加密 + key 销毁，并按 v4 §9.6 限制文案。
23. **`isReadOnly`/`rootDir` 的只读库**：写返回 801；只读 WAL 库需要 `-wal`/`-shm` 可读/可创建或 immutable（SQLite 文档 [Q1] §5）；只读开库/加密 key 配置变化可能 14800017/14800010；不要假设只读副本零写权限一定能打开；实测 T22。
24. **`customDir` 路径 ≤128 字节**；无效/无权限 14800010；rootDir API 18 路径语义不同；库名同名冲突；启动期校验。
25. **SQLite 版本/WAL-reset bug**：OH 定制 SQLite，设备版本未知；3.7.0–3.51.2 在多连接并发 checkpoint 下存在极低概率损坏；不要假设已是 3.51.3+；查 `sqlite_version()`、单连接/单写者设计、真实多连接压力测试 T23；把平台 bug/回归列入持续风险，而非设计时假设不存在。
26. **错误码不在 SDK 列表**：14800048 只在 Huawei FAQ + 源码常量；JS 层映射到哪个 `BusinessError.code` 可能随版本不同；`14800015`/`14800024`/`14800048` 的精确触发需真机记录；对未知错误码不要当成功/忽略。
27. **`RdbStore.version` 读写占用连接**；频繁读版本会加剧连接竞争；只在启动/迁移/提交后必要时机读；版本更新与 DDL 放同一迁移事务。
28. **`getRdbStore` 首次打开/建库/加密 key 初始化**可能慢且有异步 AfterOpen；不要在 UI 线程同步调用；`getRdbStoreSync` 会阻塞线程；初始化放 owner；多线程并发 getRdbStore 未支持。
29. **`backup` 目标目录必须存在**、不能与源同名；备份文件、`-wal`/`-shm` 由内部清理；不要手动移动备份中的 `-wal`；恢复前确保备份无 `-wal`（源码校验会拒绝）。
30. **事务内查询/结果集生命周期**：`tx.commit()`/`rollback()` 会关闭该 tx 创建的 ResultSet；commit 前未处理完读取可能丢数据/抛 14800014；先读完/close 再 commit。
31. **`executeSync`/`querySqlSync` 同步阻塞**：在 UI 线程调用会卡顿/冻结；文档建议 TaskPool 查询；kernel 用异步 API + owner 线程。
32. **审计/日志泄露**：SQL 日志匿名化不完全（`SqlAnonymous` 仅部分遮掩）、`.db-compare` 存 DDL、错误日志可能含路径/表名/值；隐私擦除/日志保留策略要覆盖；不要把敏感原文直接拼进 SQL 字符串/异常。

---

## 9. 对 v4 自建 Journal 的影响（问题 7）

### 9.1 v4 Journal 的证明面（回顾 17 号冻结条款）

`research/17-journal-format-commit-protocol.md §0` 的 12 条核心：唯一提交条件为完整 CommitMarker 通过结构/CRC/链/txnId/recordSeqs/payloadHash/chainAnchor 校验；CommitMarker 是普通帧且占 seq；已提交事务是前缀；数据帧与 CommitMarker 同段、不跨段事务；坏帧/坏提交/seq 断点即停止扫描，后续字节隔离、禁止跳过；短写/部分写/fsync 错误/锁丢失进入 CommitUnknown 只靠日志裁决；恢复后先封尾/隔离再追加；段头绑定 journalId/segmentId/baseSeq/baseAnchor/writerEpoch；快照绑定 `{journalId, appliedSeq, appliedChainHash, stateHash}` 且锚点命中保留集合；保留清单/根闭合先于删除；单写者 JournalSequencer；Node/ArkTS 共用向量。故障矩阵 38 项、不变量 INV-J1..J8、INV-R1..R6 等。

### 9.2 可消除/转移的证明面

| v4 自建 Journal 证明面 | RDB/SQLite 对应机制 | 证据 | 结论 |
|---|---|---|---|
| 自定义帧字节布局、GCJ-1 帧级 canonical JSON、CRC32 变体、header/payload CRC、哈希链、段头/段尾、CommitMarker 编码与校验、`txnId/recordSeqs/payloadHash/chainAnchor` 反例 | SQLite WAL 帧格式 + 每帧 checksum 链 + commit frame（帧头数据库大小非 0）；恢复逐帧校验、首个无效 checksum 停止、取最后有效 commit frame | [Q1] §2/§2.3；[Q2] §1.2/§3；OH 默认 WAL/FULL [A01–A08] | **可消除**：不再需要自写帧格式/CRC/链/CommitMarker 及其向量。改为信任/验证平台 SQLite 版本与真机行为；不再维护跨 Node/ArkTS 帧解码一致性（除非保留导出格式） |
| 数据帧与 CommitMarker 同段、跨段事务禁止、短写/部分写/旧字节覆盖/段滚动/封存/坏尾隔离 | SQLite WAL 事务原子提交（完整 commit frame 才是提交）；WAL 恢复自行处理坏尾；主库/ WAL 由引擎维护 | [Q1][Q2] | **可消除**（由平台接管）；仍保留平台 bug/WAL-reset 风险与真机测试 |
| 重复恢复同一日志得到同一 stateHash（INV-J6）、单一恢复算法 | 单 SQLite 引擎 + 单 WAL 文件恢复算法；应用只看已提交表状态 | [Q2] §3 | **可消除**（在 DB 未损坏且版本一致前提下）；应用仍需校验逻辑不变量/事件回放幂等 |
| 跨表原子提交（数据帧 + CommitMarker） | SQLite 单事务多表原子提交 | [Q1] §2；SQLite 事务语义 | **可消除**：事件/命令/状态/引用/快照/清单可在同一事务提交；不再需要“事务帧连续 + CommitMarker 同段” |
| 快照必须绑定 appliedChainHash 且命中保留锚点（INV-R1）以防“seq=150 状态=100” | 若快照与 head/状态存同一 DB 且同一事务写入，则原子切换；应用保存 applied_version/applied_seq/state_hash 并校验 | [SDK] 事务原子性；推断 | **部分消除**：不再需要链锚点来连接日志与快照；但 `state_hash`、版本校验、应用 bug 防护仍需保留；外部快照/备份仍需自证 |
| RetentionManifest 先于删除、根闭合、直接后继、GC 不可删可达对象 | DB 事务可原子写入 manifest 与删除 DB 行；SQL/WITH RECURSIVE 计算闭包；引用表/roots/tombstones | 推断 + SQLite 事务 | **逻辑证明仍在应用**：RDB 提供原子性，不提供“闭包算法正确/清单协议正确”的证明；外部文件删除仍跨系统；Merkle 可不再作恢复机制，但 SQL 闭包必须测试/模型检查 |
| 单写者 JournalSequencer 分配 seq/链/帧字节/封尾 | SQLite 单写事务 + 单写者队列；seq 由表主键/`last_event_seq+1` 分配；无需链字节 | [S7][S8][SDK] 单写事务；推断 | **部分消除**：无需分配帧/链字节/封尾；仍需应用单写者队列、事务边界、序号单调与 event 顺序 |
| 隐私擦除的“代次切换 + 旧段删除 + 根迁移”（v4 §9） | 整库加密 + key 销毁；或应用层分域加密；DB 无代次切换原语 | [D3][SDK][S5]；推断 | **不消除**：代次/密钥/副本/目录持久性仍是应用协议；RDB 让“删除表行/提交清单”原子，但无法证明物理擦除/密钥销毁/系统备份 |
| Node/ArkTS 帧向量双端一致、跨端 canonicalization 对拍 | 不再有自定义帧；若保留逻辑导出/哈希，仍需 canonicalization 对拍 | 推断 | **可消除**帧向量；若保留内容寻址/audit hash，仍需独立序列化测试 |

### 9.3 仍然存在的证明面（RDB 不能替代）

| 仍存在 | 为什么 | 必须放在哪里 |
|---|---|---|
| **CommitUnknown**（commit 在途/异常/进程被杀） | 任何持久化系统都有“提交结果未知”窗口；RDB 不会告诉你“commit 是否生效”，只能重开读表裁决 | 应用命令状态机（commandId 表 + 重读裁决 + 幂等重试）；恢复后先裁决再继续写/GC |
| **外部副作用 exactly-once / DeliveryUnknown / send-armed** | DB 事务不能包含网络/模型调用/工具执行；超时/响应丢失/重发仍是协议问题（v4 research/15/16 等） | v4 协议层（SamplingIntent、DeliveryUnknown、Tool Batch Barrier、不自动重发、tombstone） |
| **D3/掉电与目录项持久性** | 设备 FS/闪存/flush 行为、RDB 内部 rename/目录同步、首次建库/备份恢复/删库、密钥轮换均无第一手设备证明；无 flush API | 待真机验证 + durableLevel 分级；不做超出证据的承诺 |
| **平台 bug/版本漂移** | SQLite WAL-reset bug、OH 定制 SQLite、设备版本/编译选项未知；RDB 连接池/超时/最大事务/5000 行/2MB 等外壳限制 | 版本探针 + 单写者/少连接 + 故障注入 + 升级回归；维护风险清单 |
| **API 误用** | await/commit 顺序、事务对象 4 上限、旧 API 禁跨线程/嵌套、ResultSet 泄漏、PRAGMA 篡改、allowRebuild、同名库、多进程/后台冻结等（§8 32 条） | 封装 API（仅暴露安全子集 + 自动 rollback/close）、静态检查/代码评审、真机负例测试 |
| **SQL/事件/状态逻辑正确性** | RDB 保证数据库事务，不保证应用不变量（事件-状态一致性、CAS 语义、事件序号、commandId hash 绑定、GC 闭包、快照正确、迁移正确） | 应用 schema/约束 + 不变量检查 + 模型/属性测试（SQL 实现作为被测对象） |
| **快照扩展/一致性** | 读事务快照短；跨库/外部 Blob/备份快照需应用协议；快照头与内容校验 | 应用事务与校验；备份恢复演练 |
| **隐私擦除/密钥管理** | SQLite 不擦除旧页/WAL/备份；secure_delete/VACUUM 未获支持；整库加密只给整库粒度的 crypto-shredding；HUKS 密钥销毁/系统备份/云备份/WAL 加密未证实 | 应用密钥体系 + 擦除状态机 + 诚实文案；真实擦除测试 |
| **审计/防篡改** | SQLite integrity_check 不等于认证；DB 内数据可被拥有写权限的进程/应用改；加密不阻止内部合法读写者篡改 | 若需要，保留应用层哈希/MAC/链/外部锚定；或明确不承诺防内部篡改 |
| **备份/恢复可靠性与空间** | 备份一致性/并发写/中断、restore 中途崩溃、备份与主库同 key、空间 2x、文件不收缩 | 应用停写栅栏、验证、演练、配额；待真机故障注入 |
| **长程性能/资源** | commit P99（100 页 auto-checkpoint）、2MB 行、5000 行、批量写、WAL checkpoint、启动 integrity 检查、加密开销、单写者吞吐/背压 | 基准测试与预算；必要时调整批量/分块/读并发（不能改平台默认） |
| **v4 语义全部** | 真实历史顺序、accepted/materialized 互斥、rollback/branch、tool batch、support/currentness/provenance、证据可用性、审计水位、RetentionManifest 语义等 | 不在 DB 替换范围内；需要映射到表/事务与测试，保留 v4 的正确语义（只是去掉其物理帧日志实现） |

### 9.4 净判断与 v5 建议

**净判断**：
- 相对 v4 自建 Journal，RDB 把**存储格式与崩溃恢复的机械证明面**显著缩小：自定义帧/CRC/链/段/CommitMarker/坏尾扫描/跨段/损坏尾部旧字节等不再需要；跨表原子提交由成熟 SQLite 承担；事件/状态/命令/快照/引用表可用 SQL 查询与约束实现；恢复从“写/验证扫描器”变成“打开库 + 校验不变量”。
- 但 RDB **没有消除**：CommitUnknown、外部副作用/投递未知、D3 持久性、平台 bug/版本、API 误用、资源上限、备份恢复、逻辑闭包/快照/擦除、审计、性能与测试。证明负担从“帧格式+恢复算法”转移到“SQL/事务协议 + 平台契约 + 真实设备实验”。
- 因此 RDB 足以作为 v5 的**唯一权威事务存储**，前提是：**数据库是唯一提交权威**（无第二套文件日志权威；外部 Blob 仅内容寻址引用并受清单管理；密钥在外部但只影响可解密性，不成为第二事实权威），并接受 §10 的真机门槛。它不是“无证明系统”，也不能直接宣称已证明 D3 或取证擦除。

**建议的 v5 架构轮廓（只作为下一阶段设计输入，本轮不批准实现）**：
1. **存储**：一个加密 RDB（`allowRebuild=false`、专用 `customDir`、短名、`isReadOnly=false`；备份/恢复/只读副本策略另定）；应用自持 256-bit key（`cryptoParam.encryptionKey`，HUKS 保管；备份与主库同 key 的处置写清）。
2. **表**：`meta`（schema_version/user_version、约定常量、代次）、`commands`、`events`、`aggregates`（或各领域物化表）、`snapshots`+`snapshot_heads`、`objects/refs/roots`、`retention_manifest`/`manifest_items`、`tombstones`、`delivery_state`/`tool_state`/`mailbox`（把 v4 事实映射为行；hydrate/投影内存态）。
3. **写入协议**：单 `RdbActor` 串行；每业务命令一个 `IMMEDIATE` 事务：查 commandId → CAS → 插事件/更新物化 → 写命令结果 → commit；全部 await；异常 rollback；commit 未知 → commitUnknown 裁决；外部请求在 DB 提交后由协议层发送（v4 SamplingIntent/DeliveryUnknown 语义不变）。
4. **读取/投影**：内存态从 DB 重建（启动全量或增量 + 校验）；读取走短读事务/单查询；不把 ResultSet 作为状态；快照/投影派生可丢弃重建。
5. **恢复**：启动 open → `rebuilt==NONE` → `quick_check` → 版本/约束/不变量 → 事件重放/快照校验 → 修复/只读/备份恢复；**不**自动重建空库；损坏时 fail closed + 备份 restore 演练。
6. **保留/擦除**：manifest 先行；外部 Blob 幂等删除/对账；擦除走密钥销毁/应用层分域加密；声明等级按证据。
7. **验证**：SQL 不变量 + commandId/CAS 属性测试 + 真实设备故障注入（T01–T30）+ WAL/长事务/2MB/结果集/超时/备份恢复/删除重建/密钥轮换/版本探针；在真机门槛通过前不进入应用内核实现。

**关于 `design/13`**：与 `research/27` 的结论一致，不建议在旧 v4 架构上局部缝补；应把 13 标为 superseded（或明确保留为历史），按 v5 重写内核对存储的依赖、事务边界、恢复/保留/擦除与验证矩阵。v4 research/17 的 `gen_17_vectors.js`/`17-journal-vectors.json` 仍可作为后备 Journal 方案的参考，不再作为 v5 主门槛。

**如果 RDB 真机门槛失败/平台不足**：保留 v4 Journal 作为 fallback；但根据本轮，最小失败条件包括：commit 返回后进程被杀丢数据、14800047/14800048 在单写者短事务下仍不可控、DDL/备份/恢复/rekey 不可靠、WAL-reset bug 无法规避、2MB/5000 行约束无法满足业务载荷、设备版本/厂商差异不可控。此时应回到自定义 Journal（或混合：Journal 主 + RDB 索引），而不是降低证明标准。

---

## 10. 待真机验证清单（问题 6）

> 以下各项在无真机结论前只能写“待真机验证/未证实”，不得在实现说明/发布文案/架构结论中冒充已证明。建议用 API 级别/设备型号/构建号记录每条结果，并保存 `sqlite_version()`、PRAGMA 探针、错误码、日志与复现脚本。

### 10.1 运行时探针（每次启动/每个测试设备记录）

| 编号 | 要验证的断言 | 方法 | 通过标准 / 说明 |
|---|---|---|---|
| T01 | 设备实际默认：`PRAGMA journal_mode=wal`、`synchronous=2`(FULL)、`page_size=4096`、`wal_autocheckpoint=100`、`busy_timeout=2000` | 打开库后经 `execute` 读取单列 PRAGMA（writer 连接）并打印；另在事务对象上读 `PRAGMA synchronous`/`journal_mode` 对比 | 与源码默认一致；记录 API 级别/设备差异；不一致则视为阻塞项 |
| T02 | `SELECT sqlite_version()`（`querySql` + close）与 WAL-reset bug 修复状态 | 记录版本；对照 SQLite 3.51.3/回移说明；向厂商确认或在多连接 checkpoint 压力/损坏测试下观察 | 版本/回移明确；否则把多连接并发 checkpoint 列为高风险，坚持单写者/少连接 |
| T03 | `PRAGMA foreign_keys`、`secure_delete`、`auto_vacuum` 的实际值/编译默认 | `execute` 单列 PRAGMA；读 `sqlite_master`/文档 | 记录 0/1；决定是否完全禁用 FK、是否完全不能依赖 secure_delete；外键不变量仍由应用保证 |
| T04 | `getRdbStore`/`execute`/`executeSql`/`createTransaction`/backup/restore 的耗时与线程约束（UI 线程 vs TaskPool/Worker） | 基准与日志；getRdbStore 并发调用测试 | 明确 owner 线程/超时；不阻塞 UI；记录 P50/P99 |
| T05 | 默认 auto-checkpoint（100 页）对 commit 延迟的影响 | 连续小事务写入，统计 commit 延迟分布与 WAL 文件大小 | 获取 P99/偶发尖峰；设计事务预算/批处理；若尖峰不可接受，评估更大批量而非改平台 PRAGMA |
| T06 | 事务对象第 4/5 个的行为与错误码；4 个是否包含读事务/是否按 store 计数 | 同时创建 5 个 `createTransaction`（空/读/写混合）；捕获 `BusinessError.code/message` | 第 5 个应失败；确认实际错误码 14800015（非 14800048/14800024）与释放后恢复 |
| T07 | 旧 `beginTransaction` 嵌套、跨线程、与 `createTransaction` 混用的行为/错误码 | 负例脚本（不用于生产） | 记录实际错误/死锁/超时；确认生产封装禁用这些路径 |
| T08 | 14800048 的精确触发与 JS 错误码 | 多任务并发写（不排队）饱和写连接；捕获错误码/消息/耗时 | 确认等待约 2s 后 `code===14800048` 或实际映射；记录 14800015/14800024 的竞争条件 |
| T09 | `execute` 返回值语义：UPDATE/DELETE 受影响行数、INSERT rowid/-1、`ON CONFLICT DO NOTHING`、`REPLACE`、UPDATE 同值、事务内/外 | 单表 CAS 测试 + 触发器/带 FK 表对比；断言 `affected===1/0` | CAS 判据可靠；确认 `Changes()` 口径；确定 commandId 查重是否改用 SELECT 路径 |
| T10 | 2MB 行 / 8MB 字符串：不同大小插入与读取；Blob 行上限 | 逐步增大 TEXT/BLOB（1MB、2MB、4MB、8MB、9MB），插入后读回校验字节；捕获 14800012/14800021/14800031/14800047 等 | 找到实际可读写上限/截断点；确定块大小与硬校验；验证超限时写是否成功（不能当安全） |
| T11 | 单次查询 5000 行/大结果集、ResultSet 未关闭对 WAL/连接的影响 | 查询大批量；故意不 close 再写；观察 WAL 文件大小与 14800047 | 确认泄漏/阻塞行为；验证封装在 finally close；确定分页大小（建议 500–2000 实测） |
| T12 | 未关闭 ResultSet/长读事务 + 持续写 → 14800047 的实际阈值与恢复 | 制造 WAL 增长至 >512MB（或较小规模先观察 20MB/256MB 阈值）；捕获错误、检查库可继续使用/重开恢复 | 确认阈值 512MB、报错时机、停写/关闭结果集后能否恢复、是否需重开；确认不可调大 WAL |
| T13 | 事务/写等待 2s：并发写超时、busy_timeout 与 14800024/14800015/14800048/14800000 | 两个并发写（含事务中 sleep/长计算/网络 await）；记录错误码与时间 | 确认 2s 行为、哪些错误在何时出现；验证单写者队列消除错误 |
| T14 | 后台冻结/应用退后台持有事务、进程杀死后重新打开 | 申请冻结/退后台/强制停止/`kill -9`；重启后检查行、WAL、恢复时间 | 记录冻结持锁/失败；验证恢复（见 §10.2）；设计退后台禁令/短时任务 |
| T15 | 完整性探针：`PRAGMA quick_check`/`integrity_check` 经 `execute`/`querySql` 的行为与耗时；14800011 触发 | 健康库/人为损坏库（备份后截断/改字节）；记录返回值/错误/耗时 | 确认启动探针可行/耗时；确认损坏时走 fail-closed + 备份恢复；确认 allowRebuild=false 不会自动清库 |
| T16 | 迁移：DDL + `PRAGMA user_version` 在 `createTransaction` 中提交；pool RestartConns 的影响；迁移中断 | 新建空库、从旧版本升级（含 ALTER/CREATE INDEX/回填）、事务内失败 rollback、迁移中 kill；重开后检查 user_version/schema/数据 | 确认 DDL 事务原子性、连接池重建行为、迁移幂等/可恢复；若不稳定，改为“关闭后单连接迁移+重开”流程 |
| T17 | `PRAGMA` 运行期篡改：`synchronous=NORMAL/OFF`、`journal_mode=DELETE` 对写/读/事务连接与重开的影响 | 负例：execute 改 writer PRAGMA，检查其他连接/重开后的值；写性能/断电模拟（若可） | 确认不能作为调优；验证封装拒绝 PRAGMA；确认重开恢复默认（journal_mode 拉回 WAL、synchronous FULL） |
| T18 | 加密/密钥：`encrypt=true` 默认 `.pub_key` 生成；自定义 key 不落 `.pub_key`；错误 key 错误码；备份/恢复加密库；WAL 是否密文 | 检查沙箱文件与字节；正确/错误 key 打开；backup/restore；rekey/rekeyEx；重启 | 确认密钥归属/文件、`.pub_key` 行为、错误 14800011/14800020、备份可用同 key 打开、WAL 不泄明文；确认自定义 key 丢失不可读 |
| T19 | 备份/恢复：并发写时 backup、restore 关闭 ResultSet/停写、备份校验、重开连接池、临时文件清理 | 备份→修改→restore；在写事务/ResultSet 未关时 restore（负例）；多次恢复；检查 `.arkData_restore.tmp` | 确认 backup 结果一致性（如何验证）、restore 成功/失败行为、需要停写/关闭结果集；记录耗时/空间 |
| T20 | 备份/恢复中断：backup 中途 kill、restore 中途 kill、断电模拟、tmp 残留 | 故障注入；重启后打开/校验/恢复；保留日志 | 确定 restore 原子性/失败恢复路径；若无法保证，设计备份代次/重试/只读与用户提示 |
| T21 | `allowRebuild=true` 的破坏性验证 + `allowRebuild=false` 损坏行为 | 损坏库分别以 false/true 打开；观察是否删库/错误码/`rebuilt` | 确认 true 会空库（禁止用于权威库）；false 返回 14800011；记录恢复步骤 |
| T22 | `isReadOnly=true`/`rootDir` 只读库：写→801；WAL 只读在有无 `-wal/-shm` 下能否打开；加密只读 key | 分别测试；观察错误码/文件创建 | 确认只读副本可行性；若只读 WAL 需写权限则改用正常库+显式只读约束/备份打开策略 |
| T23 | 多进程/多 Worker：两个进程同库、加密 dataGroup 多进程、Worker 使用主线程 store、getRdbStore 并发 | 负例/压力；捕获 14800024/14800000/14800048；检查数据一致性 | 确认单进程/单 owner 为必须；如果必须多进程，评估 IPC 而非共享 DB |
| T24 | 真实掉电/硬重启（若测试条件可控）：commit 返回后断电、checkpoint 中断电、WAL 恢复 | 测试工装/可重复断电方案；或至少厂商认证/实验数据 | **在拿到数据前，掉电持久性保持“未证实”**；记录 WAL/主库恢复结果 |
| T25 | 进程被杀（SIGKILL/强停）T01 变体：commit resolve 后立刻 kill、commit 前后 kill、mount 只读等 | 自动化 kill 循环（成百上千次），重启校验 commandId/事件/状态 | 得到“commit 返回后进程被杀”的实测保留率与恢复时间；作为 v5 入门门槛 |
| T26 | `rekey/rekeyEx` 中断与密钥销毁 | 备份；执行 rekey 中途 kill；重启打开；销毁自定义 key 后打开/读取；检查备份是否仍可解密 | 确认 rekey 崩溃安全性/回退；确认自定义 key 销毁 = 库/备份不可读（crypto-shredding 成立范围） |
| T27 | 隐私擦除：DELETE 后自由页/WAL/备份/`.db-compare` 残留检查；`PRAGMA secure_delete`/`VACUUM` 可用性 | 写入唯一标记字符串→DELETE→检查 `.db`/`-wal`/备份二进制；尝试 `execute('PRAGMA secure_delete=ON')`、`execute('VACUUM')`、`executeSql('VACUUM')` | 验证“DELETE 不擦除”；确认 secure_delete/VACUUM 的可用性/限制；确定用 key 销毁路径 |
| T28 | 物理文件/目录持久性：首次建库后立刻掉电、备份 rename/restore rename 后掉电、deleteRdbStore 后掉电 | 若可做断电；否则至少记录 RDB 内部无公开目录 fsync；在恢复/启动逻辑里验证缺失文件处理 | 未证实前不宣称 D3；设计启动校验/重建/备份恢复；记录 `.db`/`-wal`/`.pub_key` 缺失行为 |
| T29 | 大库/大数据性能：事件/状态大小、BLOB 分块、5000 行查询、GC、压缩/摘要读、启动 event 重放、index 效果 | 真实规模基准（例如 10k/100k/1M 事件，多会话） | 确定分页/块大小/批量事务/索引/GC 预算；验证不触发 2MB/WAL 墙；记录 P50/P99、内存、电量 |
| T30 | 设备/API 覆盖：不同 API 级别、机型/芯片、系统版本（含 `execute`/`createTransaction`/`rekeyEx`/`rootDir` 可用性差异） | 矩阵回归；记录 SDK/设备差异 | 明确最低支持 API 级别；新 API（rootDir/rekeyEx/persist）不向下兼容；降级策略 |

### 10.2 在真机结果出来前禁止写入实现/发布断言的句子

- “commit 返回后即使进程被杀/掉电数据也不会丢”——**只能写**：按 SQLite WAL+FULL 机制与 OH 默认值，`commit` 返回应表示 WAL 已同步；设备进程杀/掉电实测待补（T24/T25）。
- “RDB 已证明 14800048 会在 2 秒后出现”——只能写：Huawei 官方 FAQ 与源码连接池显示 2 秒等待/连接耗尽；**精确错误码映射与触发条件待真机 T08/T13**。
- “超过 4 个事务对象一定返回 14800015”——官方文档+源码支持；**实际错误码/计数边界待 T06**。
- “默认外键开启/可依赖”“默认 secure_delete 开启”“VACUUM 可擦除”“WAL 只有 512MB 上限所以安全”——均**未证实/不支持**，不得写进实现承诺。
- “删除数据库文件/密钥销毁已在所有副本上完成取证级擦除”——最多写“应用命名空间内已知副本已删除/密钥已销毁”；物理擦除/系统备份/云备份/Flash 层**未证实**。
- “SQLite WAL-reset bug 不存在于设备”——在 T02 之前完全未知。
- “备份/恢复中断后可自动恢复一致状态”——在 T20 之前未知；目前源码仅显示 tmp/rename/copy 与启动清理，需实测。
- “RDB 连接池 4 读 1 写可视为无限制读并发/多线程安全”——官方 FAQ 对多线程/并发有明确警示；必须单写者/单 owner；TaskPool 只建议查询且需测试。

---

## 11. 本轮边界、未做项与后续

- **已做**：阅读本地 SDK `@ohos.data.relationalStore.d.ts`、OpenHarmony 数据持久化/备份恢复/加密/FAQ/错误码/RdbStore API 文档、`distributeddatamgr_relational_store` master 的 `sqlite_global_config`、`rdb_store_config`、`sqlite_connection`、`connection_pool`、`rdb_store_impl`（部分）、`sqlite_utils`、`rdb_errno`、`transaction`/`base_transaction` 等；核对 SQLite 官方 WAL/WAL 格式/外键/changes/VACUUM/secure_delete 文档；对照 v4 research/17/14/21/27 的证明面与诚实边界；只用 `write` 新建本文件。
- **未做**：未在真机/模拟器执行任何命令；未验证 HarmonyOS 商业版与 OpenHarmony master 的差异；未逐行读取 `rdb_store_impl.cpp` 全部（抓取截断）；未定位 native `E_*` 到 JS `BusinessError.code` 的完整映射表；未验证 WAL-reset bug 修复状态、HUKS key 销毁语义、备份/恢复/加密/擦除的真机崩溃行为；未改任何代码/设计/既有文档；未构建、未提交。
- **后续固定入口**：
  1. 评审本证据表；把 §10 的 T01–T30 变成可执行真机测试计划与验收门槛（特别是 T01/T02/T06/T08/T10/T12/T13/T20/T24/T25/T27）。
  2. 以此为前提起草 v5：schema + 不变量 + 事务边界 + 单写者 actor + commandId/CAS + 快照/GC/擦除协议 + 恢复流程；同时保留 v4 协议语义（投递、工具批、rollback/branch、support/currentness、保留根）并与 RDB 表映射。
  3. 在 v5 通过模型/属性测试与真机门槛前，不进入应用内核实现；若 RDB 在关键门槛失败，回到 v4 Journal fallback 并保留其帧协议与向量。
- **文档状态**：本文件为只读取证/设计输入；不把 `design/13` 的任何条款或者 `research/17` 的 Journal 格式视为已被本文件替代；替代决定由主线在评审后作出并同步 superseded 标记。 

---

## 附录 A：最强第一手原句摘录（便于直接引用）

> A1（官文-OH [D1] 约束限制）：“系统默认日志方式是 WAL（Write Ahead Log）模式，系统默认落盘方式是 FULL 模式。数据库中常驻有 4 个读连接和 1 个写连接。读连接会动态扩充，无可用读连接时，会创建新的读连接执行读操作。写连接不会动态扩充，无可用写连接时，会等待连接释放后执行写操作。为保证数据的准确性，数据库同一时间只能支持一个写操作。”
>
> A2（官文-OH [D1] 说明）：“关系型数据库没有显式的 flush 操作实现持久化，数据插入即保存在持久化文件。”
>
> A3（官文-OH [D1] 约束限制）：“为保证插入并读取数据成功，建议一条数据不要超过 2M。超出该大小，插入成功，读取失败。”
>
> A4（官文-OH [D5] 14800047）：“WAL 文件大小超过默认上限（512MB）。可能原因：在开启读事务或者结果集未关闭的情况下，不断执行增删改操作，导致 WAL 文件大小超过默认上限。”
>
> A5（Huawei FAQ [D7]）：“RDB 开库后有 4 个读连接，支持多线程读；由于只有 1 个写连接，每次只允许一个线程对数据库进行修改。当多线程尝试获取写连接时，只有一个线程可以获取到，未释放时，其他线程只能等待，超时 2s 将会报错 14800048，即空闲连接数已用尽。”
>
> A6（SDK [SDK] L6501–6505）：“When using asynchronous APIs to execute SQL statements, ensure that commit() is called after the asynchronous API execution is completed. Otherwise, the SQL operations may be lost. After commit() is called, the transaction object and the created ResultSet object will be closed.”
>
> A7（官方文档镜像 [D11] createTransaction）：“一个 store 最多支持同时存在四个事务对象，超过后会返回 14800015 错误码……优先使用 createTransaction，不再推荐使用 beginTransaction。”
>
> A8（官方文档镜像 [D11] beginTransaction）：“此接口不允许嵌套事务，且不支持在多进程或多线程中使用。”
>
> A9（SDK [SDK] L6466–6482）：“Currently, an RDB store supports only one write transaction at a time. If the current RdbStore has a write transaction that is not released, creating an IMMEDIATE or EXCLUSIVE transaction object will return error 14800024. If a DEFERRED transaction object is created, error 14800024 may be returned when it is used to invoke a write operation for the first time. After a write transaction is created using IMMEDIATE or EXCLUSIVE, or a DEFERRED transaction is upgraded to a write transaction, write operations in the RdbStore will also return error 14800024.”
>
> A10（源码 [S1] `GlobalExpr`）：“DB_PAGE_SIZE = 4096；WAL_AUTO_CHECKPOINT = 100；DB_WAL_DEFAULT_SIZE = 0x20000000（512M）；DEFAULE_SYNC_MODE = "FULL"；JOURNAL_MODE_WAL = "WAL"。”
>
> A11（源码 [S5] `SetJournalMode`/`SetWalSyncMode`/`SetAutoCheckpoint`）：“PRAGMA synchronous=<targetValue>（默认 FULL）；PRAGMA wal_autocheckpoint=<targetValue>（默认 100）；`SetPersistWal` 设置 SQLITE_FCNTL_PERSIST_WAL。”
>
> A12（源码 [S9] `HandleDifferentSqlTypes`）：“`STATEMENT_INSERT`: `Changes() > 0 ? LastInsertRowId() : -1`；`STATEMENT_UPDATE`: `Changes()`；单列 `STATEMENT_PRAGMA`: `GetColumn(0)`。”
>
> A13（SQLite [Q1] §11）：“WAL-reset bug: likely present in SQLite 3.7.0 through 3.51.2; fixed in 3.51.3 (2026-03-13); affects WAL-mode databases with two or more connections open on the same file in separate threads or processes attempting to write or checkpoint at the same instant.”
>
> A14（SQLite [Q1] §2.3）：“Writers sync the WAL on every transaction commit if PRAGMA synchronous is set to FULL but omit this sync if PRAGMA synchronous is set to NORMAL.”
>
> A15（SQLite [Q2] §3）：“Recovery works by doing a single pass over the WAL, from beginning to end. The checksums are verified on each frame of the WAL as it is read. The scan stops at the end of the file or at the first invalid checksum. The mxFrame field is set to the index of the last valid commit frame in WAL.”
>
> A16（SQLite [Q3] §2）：“Foreign key constraints are disabled by default (for backwards compatibility), so must be enabled separately for each database connection... It is not possible to enable or disable foreign key constraints in the middle of a multi-statement transaction (when SQLite is not in autocommit mode).”
>
> A17（SQLite [Q5]）：“When content is deleted from an SQLite database, the content is not usually erased but rather the space used to hold the content is marked as being available for reuse. This can allow deleted content to be recovered by a hacker or by forensic analysis. Running VACUUM will clean the database of all traces of deleted content...”
>
> A18（SQLite [Q6] 摘要）：“The default setting for secure_delete is determined by the SQLITE_SECURE_DELETE compile-time option and is normally off.”

---

## 附录 B：v4 自建 Journal 条款 → RDB 映射速查

| 17 号条款/不变量 | RDB 对应 | 是否仍需应用实现/验证 |
|---|---|---|
| 条款 1 唯一提交条件 = 完整 CommitMarker 通过七项校验 | SQLite WAL commit frame + 每帧 checksum + 恢复取最后有效 commit frame | 不再自写；需验证设备 SQLite 版本/行为、WAL-reset bug；提交后以表状态为准 |
| 条款 2 CommitMarker 普通帧占 seq/参与链 | SQLite commit frame 由引擎维护 | 不再自写；无应用可见 seq/链 |
| 条款 3 已提交事务为提交序列前缀/无洞 | SQLite 事务原子提交 + 应用 event seq 主键 | 事件序号连续/无洞是应用不变量，需校验 |
| 条款 4 数据帧与 CommitMarker 同段/不跨段事务 | SQLite 事务原子性（WAL commit frame） | 不再有段/跨段问题；仍需事务边界与事件表检查 |
| 条款 5 坏帧即停/隔离/禁止跳过 | SQLite WAL recovery 校验 checksum/停首个无效 | 平台负责；应用需处理 14800011/备份恢复与 WAL-reset 风险 |
| 条款 6 短写/部分写/fsync 错误 → CommitUnknown 只靠日志裁决 | 仍存在 CommitUnknown；通过重开读命令表裁决 | **仍需应用实现**（commands + 重读裁决 + 不覆盖旧值） |
| 条款 7 恢复后先封尾/隔离再追加 | WAL 由 SQLite 恢复/自动回滚未提交尾部 | 应用无需封尾；但损坏时不可在未校验库上继续写 |
| 条款 8 段头绑定 journalId/segmentId/baseSeq/baseAnchor/writerEpoch | DB 文件 + schema/user_version + snapshot/metadata 表 | **需应用定义**（schema_version、snapshot/agg 元数据）；不再有段头/链锚点 |
| 条款 9 快照绑定 appliedChainHash 且命中锚点集合 | 同 DB 同事务写快照+head；state_hash 应用校验 | 部分仍需应用：快照版本/seq/state_hash、校验、防应用 bug；链锚点不再必需 |
| 条款 10 保留根闭合、清单先于删除、语义闭包 | DB 事务可原子写清单/删除行；SQL 闭包/引用表 | **仍需应用协议**：根集合、闭包算法、外部 Blob 删除、崩溃重跑、tombstone |
| 条款 11 唯一 JournalSequencer 分配 seq/链/帧字节 | 单写者 RdbActor + 单写事务 + 应用 event seq 分配 | **仍需应用**：单写者、事务边界、seq 单调；无需帧/链字节分配 |
| 条款 12 Node/ArkTS 共用向量/坏帧/跨段/短写等 | 若保留逻辑导出/哈希，仍需 canonicalization；帧向量不再需要 | 帧向量可废；SQL 不变量/事务/失败注入测试成为新向量；跨端逻辑导出测试按 v5 需求定 |
| INV-J1..J8 / INV-R1..R6 | 多数帧/链/段不变量由 SQLite 承担；根/快照/GC/擦除不变量仍需应用 | 把不变量改写为 SQL/事务断言；用属性测试/模型检查验证应用协议（DB 作为环境） |

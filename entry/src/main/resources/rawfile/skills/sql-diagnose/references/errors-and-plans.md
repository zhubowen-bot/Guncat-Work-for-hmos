# 报错定位、执行计划与性能排查

配合 `SKILL.md` 使用。本文按 MySQL / PostgreSQL / SQLite / Spark SQL / Hive 列出常见报错与第一处检查，说明如何阅读各引擎执行计划，以及“性能症状 → 只读验证 → 候选修法”对照。方言语义差异（引号、日期、类型、聚合、元数据查询）见 `references/dialects-and-pitfalls.md`。错误码与文本随版本略有差异，以实际消息为准。

## 1. 报错定位速查（错误码/关键词 → 第一处检查）


> 错误码与文本随版本略有差异；优先按原文关键词定位并复现最小语句。

### MySQL

| 错误 | 常见根因 | 先查什么 |
|---|---|---|
| 1064 `You have an error in your SQL syntax ... near` | 保留字未加反引号、缺逗号/括号、引号不配对、用了当前版本不支持的语法（5.7 用 CTE/窗口） | `near` 后 token 的前后一个词；`SELECT VERSION()`；保留字列表 |
| 1054 `Unknown column` | 列不在该表/别名、拼写/下划线、别名遮蔽、子查询作用域、引号把列当字符串 | `DESCRIBE t`；检查别名前缀与子查询可引用层 |
| 1146 `Table ... doesn't exist` | 库名错、表名大小写（`lower_case_table_names`）、别名误用、schema 未选 | `SHOW FULL TABLES`；`SELECT @@lower_case_table_names` |
| 1055 `Expression #N ... not in GROUP BY` | 非聚合列不在 GROUP BY / 非函数依赖 | 补维度或聚合；不要用 `ANY_VALUE` 掩盖口径问题 |
| 1111 `Invalid use of group function` | 在 WHERE 里用聚合 | 改 HAVING 或子查询 |
| 1292 `Truncated incorrect ... value` / 1366 `Incorrect string value` | 非法日期/数字字符串；字符集不支持（如 emoji 写入 utf8mb3）；反斜杠转义 | 查 `@@sql_mode`、列字符集、样本值 |
| 1140 `In aggregated query without GROUP BY` | 混合聚合列与非聚合列且无 GROUP BY | 补 GROUP BY 或聚合 |
| 1048 `Column ... cannot be null` / 1364 `Field ... doesn't have a default value` | 写入缺必填字段/严格模式 | 仅用于读查询改写/变更建议；不执行写操作 |
| 1045/1044 认证/权限 | 账号或库权限 | 交用户/运维核对，不猜口令 |

### PostgreSQL

| 错误 | 常见根因 | 先查什么 |
|---|---|---|
| 42601 `syntax error at or near` | 反引号/双引号/`LIMIT a,b`/MySQL 函数或语法；保留字 | token 前一个词；把 MySQL 特有写法替换为 PG（`LIMIT n OFFSET m`、`TO_CHAR`、`::`） |
| 42703 `column ... does not exist` | 大小写折叠（未加引号 `OrderId`→`orderid`）、列别名/作用域、表别名 | `information_schema.columns`；确认建表时是否加引号 |
| 42P01 `relation ... does not exist` | 缺 schema 前缀、search_path、表名大小写 | `SELECT current_schemas(false)`；`dt`/`pg_tables` |
| 42883 `operator does not exist` / `function ... does not exist` | 类型不匹配（`varchar = integer`、`date + integer`）、参数个数、把 MySQL 函数名搬来（`DATE_FORMAT`→`TO_CHAR`、`IFNULL`→`COALESCE`、`GROUP_CONCAT`→`STRING_AGG`） | 查 `pg_proc` 或文档；显式 `CAST`；核对函数参数顺序 |
| 42803 `column ... must appear in the GROUP BY clause` | 非聚合列未分组 | 同 MySQL 1055 |
| 21000 `more than one row returned by a subquery` | 标量子查询返回多行 | 加 `LIMIT 1` 前先确认是否应聚合/去重；用 `EXISTS`/join |
| 22012 `division by zero` | 分母为 0 | `NULLIF(den,0)` |
| 22P02 `invalid input syntax for type` / 22007 `invalid input syntax for type timestamp` | 字符串格式不符（`2024/01/01`）、空串转数字/日期 | 抽样非法值；`NULLIF(trim(x), '')` 后再 cast |

### SQLite

| 错误/现象 | 常见根因 | 先查什么 |
|---|---|---|
| `no such column: x` | 列名/别名的引号、作用域；`SELECT` 别名在同层 `WHERE` 不可用 | `PRAGMA table_info`；改用子查询/重复表达式 |
| `no such table: t` | 数据库文件/附加库（`ATTACH`）、表名拼写 | `SELECT name FROM sqlite_master WHERE type='table'` |
| `no such function: date_format` | 把 MySQL/Spark 函数搬到 SQLite | 用 `strftime`/`date`/`datetime`/`julianday`；或在 `run_python` 里注册自定义函数（仅本地复现） |
| `near "...": syntax error` | SQLite 不支持该语法（如 `FULL OUTER JOIN` 需 3.39+、`ILIKE`、`QUALIFY` 视版本） | `SELECT sqlite_version()`；最小 `SELECT` 复现 |
| `misuse of aggregate: count()` | 聚合写在 WHERE / 嵌套聚合 | 移 HAVING / 子查询 |
| `ambiguous column name: id` | 多表 join 同名列未限定 | 加表别名前缀；`USING` 需谨慎 |
| 能跑但分组结果随机 | SQLite 允许非聚合列不写进 GROUP BY | 显式列出分组列或用聚合；不要把 SQLite 的宽松当其他库行为 |

### Spark SQL

| 错误/现象 | 常见根因 | 先查什么 |
|---|---|---|
| `ParseException` / `mismatched input ... expecting` | 语法/关键字/函数名拼写、括号、反引号；把 Hive/MySQL 写法混入 | 看 `line X:Y` 位置；用最小 `SELECT` 验证；确认 Spark 版本 |
| `AnalysisException: cannot resolve 'col' given input columns`（`UNRESOLVED_COLUMN`） | 列不存在、别名/作用域、大小写、`SELECT *` 展开变化、struct 字段访问写法 | `DESCRIBE TABLE`；`SELECT * FROM (...) LIMIT 1` 看实际列；检查 join 后重名列 |
| `TABLE_OR_VIEW_NOT_FOUND` / `cannot resolve ... table` | 库名/临时视图/`USE` 上下文、表名大小写、数据源未挂载 | `SHOW TABLES IN db`；`SHOW COLUMNS` |
| `UNRESOLVED_ROUTINE` / `No such function` | 函数名/版本不支持（如旧版没有某函数）、Hive 函数未在 Spark 注册 | 查目标版本函数列表；`SHOW FUNCTIONS LIKE '*x*'` |
| `DATATYPE_MISMATCH` / `cannot resolve ... due to data type mismatch` | 参数类型不符（`date_format` 收到非日期、`sum` 字符串、`concat` 数值）、隐式转换不成立 | `DESCRIBE`；显式 `CAST`；检查源字段是 string 还是 timestamp |
| `GROUP_BY` / `MISSING_AGGREGATION` | 非聚合列不在 GROUP BY | 补维度或聚合；`spark.sql.groupByAliases` 等配置可能影响别名解析 |
| `AMBIGUOUS_REFERENCE` | join 后同名列未限定 | 给两表起别名并显式限定 |
| `DIVIDE_BY_ZERO` / `CAST_OVERFLOW` / `ArithmeticException` | ANSI 模式开启时除零/溢出/非法转换抛错；关闭时可能返回 NULL | 查 `spark.sql.ansi.enabled`；用 `NULLIF`/`TRY_CAST`/显式范围校验 |
| `SparkUpgradeException`（读取旧日期文件） | Spark 3 日历切换/旧时间戳格式 | 查迁移文档与配置 `spark.sql.legacy.*`（由平台决定，不随意改全局配置） |

### Hive

| 错误/现象 | 常见根因 | 先查什么 |
|---|---|---|
| `ParseException line X:Y ...` | 语法/保留字/反引号/函数不支持 | 出错行列 token；确认 Hive 版本与执行引擎（MR/Tez/Spark） |
| `SemanticException [Error 10001] ... Table not found` | 库名、`USE`、表名、临时表作用域 | `SHOW TABLES IN db`；`DESCRIBE db.t` |
| `SemanticException [Error 10004] Invalid table alias or column reference` | 别名/列名作用域、join 重名、大小写/下划线 | `DESCRIBE`；限定别名；核对 join ON |
| `SemanticException [Error 10025] Expression not in GROUP BY key` | 非聚合列未进 GROUP BY | 补维度/聚合；别名在 GROUP BY 中的支持随版本 |
| `SemanticException ... Invalid function` / 函数不存在 | Hive 内置函数名差异（日期/字符串/JSON）；UDF 未注册 | `SHOW FUNCTIONS`；确认 Hive 版本；Spark 函数未必在 Hive 可用 |
| 任务成功但结果异常/全 NULL | 日期格式串写错（`%Y`）、隐式转换失败、分区未命中（分区裁剪后 0 行）、`LEFT JOIN` 过滤写错位置 | 先 `SELECT` 小样本/目标分区计数；核对 `SHOW PARTITIONS` |

## 2. 执行计划怎么读（只看关键节点与量级）


**通用方法**：先找“扫描/读取”节点（读了多少表/分区/行）→ 再看“数据交换/排序/聚合/连接”节点（是否 Shuffle、广播、溢出、回表）→ 对比估算行数与实际行数（若有）→ 找最大代价节点，而不是背术语。

### MySQL

- `EXPLAIN SELECT ...`；8.0.18+ 可 `EXPLAIN ANALYZE SELECT ...`（只对 SELECT 使用，会实际执行）。`EXPLAIN FORMAT=JSON` 看成本/过滤与 used_columns。
- 关键列：`type`（`const/eq_ref/ref/range/index/ALL`，`ALL` 全表、`index` 全索引扫描需关注）、`key`（实际用的索引；NULL=未用）、`rows`（估算扫描行数，不是返回行数）、`filtered`、`Extra`：`Using filesort`（额外排序，注意 `ORDER BY` 无索引/方向混用）、`Using temporary`（分组/去重/排序临时表）、`Using index`（覆盖索引）、`Using index condition`（ICP）、`Using join buffer`、`Not exists`。
- 注意 `rows` 是估算；统计信息不准/函数包裹列/implicit cast 会让估算与真实差很多，需 `EXPLAIN ANALYZE` 或抽样对账。

### PostgreSQL

- `EXPLAIN (ANALYZE, BUFFERS) SELECT ...`（只对 SELECT；`ANALYZE` 会执行）；`FORMAT JSON` 便于程序分析；`ANALYZE` 表统计由 DBA 评估执行。
- 节点：`Seq Scan`（顺序全表扫描，看 `Rows Removed by Filter` 是否大量过滤）、`Index Scan` / `Index Only Scan`（看 Heap Fetches）、`Bitmap Heap Scan` + `Bitmap Index Scan`、`Nested Loop` / `Hash Join` / `Merge Join`（小表 Nest Loop 正常，大表 Nest Loop 行数估算错会爆炸）、`Sort`（`Sort Method: external merge Disk` 表示落盘，关注 `work_mem`）、`HashAggregate` / `GroupAggregate`、`Gather`/`Gather Merge`（并行）、`Materialize`、`SubPlan`/`InitPlan`（相关子查询逐行执行）。
- 计划里 `(cost=... rows=... width=...)` 是估算；`ANALYZE` 输出 `actual time=... rows=... loops=...`，`loops` 大于 1 时总代价要乘 loops；看 `Buffers: shared hit/read`、`Planning Time` 与 `Execution Time`。

### SQLite

- `EXPLAIN QUERY PLAN SELECT ...`：`SCAN t` = 全表扫描；`SEARCH t USING INDEX idx (col=?)` = 走索引定位；`SEARCH t USING COVERING INDEX` = 覆盖索引；`USE TEMP B-TREE FOR ORDER BY / GROUP BY` = 临时排序/分组；`SCAN t USING COVERING INDEX` 仍可能是全索引扫描；`SUBQUERY`/`CORRELATED SCALAR SUBQUERY` 注意相关子查询逐行执行。
- `EXPLAIN SELECT ...` 输出的是虚拟机指令（非计划摘要），一般用 `EXPLAIN QUERY PLAN`。

### Spark SQL

- `EXPLAIN [EXTENDED|FORMATTED] SELECT ...`；PySpark `df.explain(True)`；不触发作业。计划看物理计划（`== Physical Plan ==`）；AQE 开启时可能看到 `AdaptiveSparkPlan isFinalPlan=false`，需实际执行后（`df.explain` 运行后/`EXPLAIN ANALYZE` 视版本）看 final plan 或用 `spark.sql.adaptive.enabled` 现状判断。
- 关键节点/指标：`Scan parquet/json ... [PartitionFilters, PushedFilters]`（分区裁剪/谓词下推是否生效）、`Exchange hashpartitioning(...)` / `Exchange RoundRobinPartitioning`（Shuffle，代价高；BroadcastExchange 或 `BroadcastHashJoin` 表示广播小表）、`SortMergeJoin`（大表连接常为 Shuffle + Sort）、`ShuffledHashJoin`、`BroadcastNestedLoopJoin`/`CartesianProduct`（警惕笛卡尔积/非等值连接）、`HashAggregate` / `SortAggregate` / `ObjectHashAggregate`（高基数/`COUNT DISTINCT`）、`Sort`（全局排序/窗口）、`Window`、`Generate explode`、`ColumnarToRow`/`WholeStageCodegen`。
- 表扫描/Exchange 节点有 `number of output rows`、`shuffle read/write size`、`spill size` 等指标（计划底部/Spark UI 更完整）；小文件多表现为大量小 task/Scan 多次；倾斜表现为个别 task 的 Shuffle Read 远大于中位数。

### Hive

- `EXPLAIN [EXTENDED] SELECT ...`：看 `Stage-*` 数量（每个 Stage 可能有 Map/Reduce 边界）、`Map Operator Tree`/`Reduce Operator Tree`；`TableScan`（`alias`、过滤条件、`Statistics` 行数可能是旧统计）、`Filter Operator`、`Select Operator`、`Group By Operator`、`Reduce Output Operator`（Shuffle/Reduce Sink）、`Join Operator` / `Map Join Operator`（小表广播，非 Shuffle）、`Fetch Operator`。
- 执行引擎可能是 MR/Tez/Spark（`hive.execution.engine`），计划形态不同；Hive 的统计信息常不准，勿只看估算行数。

## 3. 性能症状 → 先查什么 → 候选修法


| 症状（计划线索） | 可能原因 | 只读验证 | 候选修法（最小改动） |
|---|---|---|---|
| 全表/全分区扫描（MySQL `type=ALL`；PG `Seq Scan`；Spark Scan 无 `PartitionFilters`；SQLite `SCAN`） | 缺索引/分区条件；分区列包函数/隐式转换；`LIKE '%x'`；`OR` 跨列；选择度低 | `EXPLAIN` 对比加入过滤/改写后的扫描量与分区；抽样区分度 | 谓词 sargable 化；分区/索引列对齐类型；必要时建议索引（DDL 不自行执行） |
| 行数估算与真实差很多（PG `actual rows` vs `rows`；MySQL `EXPLAIN ANALYZE`） | 统计信息过期、数据倾斜、列相关性 | `EXPLAIN ANALYZE`/抽样统计；`pg_stats`（有权限） | 由 DBA 评估 `ANALYZE`/直方图；改写避免依赖错误估算的 Nest Loop，或拆分查询 |
| 中间行数爆炸（Join 前/后差异巨大） | 多对多、先 join 后过滤、`Explode`/展开后再聚合、重复扫描 | 分段计数：各表行数、join 后行数、业务键 distinct；检查 right key 唯一性 | 先按 grain 过滤/预聚合，再 join；去重；用 `EXISTS` 代替展开 |
| Shuffle/Exchange 量大（Spark `Exchange`、`SortMergeJoin`；Hive `Reduce Output Operator`；MySQL `Using temporary/filesort`；PG `Sort ... Disk`） | 大表 join 未广播、分组基数高、全局排序、`DISTINCT`、窗口大分区、临时表落盘 | 计划中 Exchange/Sort 规模与 task 分布；`spark.sql.shuffle.partitions`/数据量；`work_mem` | 先聚合/过滤缩小；小表广播（确认阈值与表大小）；减少全局排序；必要时调整并行度/内存（DBA/平台）；不盲目加 hint |
| 数据倾斜（少数 task 特别慢、Shuffle Read 不均） | 热 key、NULL/默认值聚集、连接键分布不均 | `GROUP BY key ORDER BY COUNT(*) DESC LIMIT 20`；Spark UI task 分位 | 空键单独处理/加盐打散/两阶段聚合（需与业务确认语义）；开启 AQE 倾斜处理（版本支持时）；调参属平台决策 |
| 高基数聚合/去重（`COUNT(DISTINCT)`、`ObjectHashAggregate`、大 `GROUP BY`） | 精确去重内存大、维度过多 | 计划中聚合节点/溢出；近似 vs 精确需求 | 预聚合、分阶段去重、近似基数（HyperLogLog，需业务接受误差）；避免窗口替代分组 |
| 小文件多/任务数异常（Spark/Hive Scan 次数多、启动慢） | 分区过多、每分区文件碎；动态分区写入 | `SHOW PARTITIONS`、文件数/大小分布 | 写入合并/调整分区粒度/动态分区参数（由数据平台决策）；读取侧优先分区裁剪 |
| UDF/行式计算慢（Spark `BatchEvalPython`/`MapElements`；Hive 自定义 UDF） | 逐行 Python/外部调用、无法向量化 | 计划节点与耗时占比；对照去掉 UDF 的版本 | 改用内置函数/向量化/批量处理；减少 Python 往返 |

> 性能改动须回到 `SKILL.md` 第 6 步验证**结果集一致**；索引/参数/配置/DDL 变更只给建议与影响评估，由 DBA/平台执行，不自行改生产。

# 方言陷阱与口径排查

配合 `SKILL.md` 使用。本文覆盖引号与大小写、日期时间、字符串与 NULL、类型/除法、聚合窗口与 LIMIT 方言、元数据只读查询、只读验证 SQL 模板、本地 SQLite 最小复现与易混淆点。报错定位、执行计划读法与性能对照见 `references/errors-and-plans.md`。行为以目标引擎的实际版本为准，拿不准时用最小复现或 `EXPLAIN` 验证。

## 1. 引号、标识符与大小写


| 主题 | MySQL | PostgreSQL | SQLite | Spark SQL / Hive |
|---|---|---|---|---|
| 标识符引用 | 反引号 `` `col` ``；`ANSI_QUOTES` 开启后双引号也可 | 双引号 `"Col"`；未加引号折叠为小写 | 双引号、反引号、方括号均可 | 反引号 `` `col` `` |
| 字符串字面量 | 单引号或双引号；默认反斜杠转义（`NO_BACKSLASH_ESCAPES` 可关） | 仅单引号（`$$...$$` 也可）；双引号是标识符 | 单引号；`'` 转义 | 单引号（推荐）；反斜杠转义视配置 |
| 大小写 | 列/别名不敏感；表名是否敏感取决于 `lower_case_table_names`（Linux 常敏感、Windows/macOS 常不敏感） | 未加引号标识符折叠为小写；`"Order"` 与 `order` 不同；字符串/数据大小写敏感 | 标识符不敏感；数据大小写敏感；`LIKE` 对 ASCII 默认不敏感 | 标识符不敏感；字符串比较通常敏感（视 collation） |
| 保留字当列名 | 用反引号包住，如 `` `order` ``、`` `rank` ``、`` `desc` `` | 用双引号包住；未加引号会报语法错 | 用双引号包住 | 用反引号包住 |

- 跨引擎迁移必查：MySQL 的 `` `status` `` → PG 变 `"status"`；PG 未加引号建的表/列默认小写，`SELECT OrderId` 会被折叠成 `orderid` 而报 `column "orderid" does not exist`。
- MySQL 字符串里的 `\` 会被当转义（`LIKE '%\_%'` 易错），PG 标准字符串不转义反斜杠（要 `ESCAPE` 或 `E'...'`）；正则/路径/JSON 字面量迁移时逐条核对。

## 2. 日期与时间（迁移与口径错误第一大来源）


| 需求 | MySQL | PostgreSQL | SQLite | Spark SQL | Hive |
|---|---|---|---|---|---|
| 当前时间 | `NOW()` / `CURRENT_TIMESTAMP`（会话时区） | `NOW()` / `CURRENT_TIMESTAMP` | `datetime('now')`（UTC） | `current_timestamp()` | `current_timestamp()` / `unix_timestamp()` |
| 格式化 | `DATE_FORMAT(ts,'%Y-%m-%d')` | `TO_CHAR(ts,'YYYY-MM-DD')` | `strftime('%Y-%m-%d', ts)` | `date_format(ts,'yyyy-MM-dd')` | `date_format(ts,'yyyy-MM-dd')` |
| 字符串转日期 | `STR_TO_DATE(s,'%Y-%m-%d')` / `CAST(s AS DATE)` | `CAST(s AS DATE)` / `TO_DATE(s,'YYYY-MM-DD')` | `date(s)` | `to_date(s)` / `to_date(s,'yyyy-MM-dd')` | `to_date(s)` / `CAST(s AS DATE)` |
| 加减 N 天 | `DATE_ADD(d, INTERVAL 7 DAY)` / `DATE_SUB` | `d + INTERVAL '7 days'`（date/timestamp） | `date(d,'+7 days')` / `datetime(d,'-7 days')` | `date_add(d, 7)` / `date_sub(d, 7)` | `date_add(d, 7)` / `date_sub(d, 7)` |
| 相差天数 | `DATEDIFF(end,start)`（仅日期部分）；精确用 `TIMESTAMPDIFF(DAY,start,end)` | `end::date - start::date`（整数天）；`EXTRACT(EPOCH FROM end-start)/86400` | `julianday(end)-julianday(start)`（可能带小数） | `datediff(end,start)`（日期部分） | `datediff(end,start)`（日期部分） |
| 截断到月/周 | `DATE_FORMAT(ts,'%Y-%m-01')` | `DATE_TRUNC('month', ts)` / `date_trunc('week', ts)`（周一） | 无内置；`strftime('%Y-%m-01', ts)` 或 `date(ts,'weekday 0','-6 days')` 等需自测 | `date_trunc('month', ts)`；`trunc(d,'MM')` | `trunc(d,'MM')`；`date_trunc('month', ts)`（版本差异需测） |
| Unix 时间戳 | `FROM_UNIXTIME(sec)` / `UNIX_TIMESTAMP(ts)`（秒） | `to_timestamp(sec)` / `EXTRACT(EPOCH FROM ts)`（可能带小数） | `datetime(sec,'unixepoch')` / `strftime('%s', ts)` | `from_unixtime(sec)` / `unix_timestamp(ts)`（秒；毫秒要 `/1000`） | `from_unixtime(sec)` / `unix_timestamp(ts)`（秒） |
| 时区转换 | `CONVERT_TZ(ts,'+00:00','+08:00')`（时区表需加载） | `ts AT TIME ZONE 'UTC'` / `AT TIME ZONE 'Asia/Shanghai'`（注意 `timestamp` vs `timestamptz`） | `datetime(ts,'localtime')` / `utc` 修饰符，无完整 tz 库 | `from_utc_timestamp(ts,'Asia/Shanghai')`（依赖会话 `spark.sql.session.timeZone`） | `from_utc_timestamp` / `to_utc_timestamp`（依赖会话时区） |
| 周几/周起始 | `DAYOFWEEK`（1=周日）、`WEEKDAY`（0=周一） | `EXTRACT(DOW)`（0=周日）、`ISODOW`（1=周一） | `strftime('%w',ts)`（0=周日） | `dayofweek`（1=周日）、`weekofyear`（ISO 周） | `dayofweek`（1=周日）、`weekofyear` |

- **格式串不是通用语言**：MySQL/SQLite 是 `%Y-%m-%d`，Spark/Hive 是 Java 风格 `yyyy-MM-dd`，PG 是 `YYYY-MM-DD`。把 `date_format(ts,'%Y-%m-%d')` 搬到 Spark 会返回 `%Y-%m-%d` 字面量或 null 而非报错——最隐蔽的一类“能跑但不对”。
- **字符串比较日期**：`YYYY-MM-DD` 字典序与时间序一致；带时区偏移或 `YYYY/MM/DD` 则不一致。混合类型比较（timestamp 列 vs 字符串）触发隐式转换，可能丢精度/丢分区裁剪/报错。
- **区间**：`dt BETWEEN '2024-01-01' AND '2024-01-31'` 若 `dt` 是 timestamp，会漏掉 1 月 31 日 00:00:00 之后；统一 `dt >= '2024-01-01 00:00:00' AND dt < '2024-02-01 00:00:00'`。
- **分区列被函数包裹**：`WHERE date_format(dt,'%Y-%m') = '2024-01'` 或 `WHERE CAST(dt AS DATE) = ...` 常使分区裁剪/索引失效；用区间条件或额外预计算列。
- **调度日期 vs 当前时间**：补数/重跑用调度业务日期参数，不用 `CURRENT_DATE`；否则重跑历史分区时口径漂移。
- **Spark/Hive 兼容**：`spark.sql.ansi.enabled`（3.x 默认 false，4.x 默认 true，以实际配置为准）影响除零/溢出/非法转换是返回 NULL 还是报错；`hive` 兼容日期/时间格式解析见 `SparkUpgradeException`（旧版本 Julian/Gregorian 日历切换）。

## 3. 字符串、NULL 与比较


| 需求 | 行为差异（陷阱） |
|---|---|
| 拼接 | MySQL `CONCAT(a,b)`：任一 NULL → NULL；`CONCAT_WS` 跳过 NULL。PG `a || b`：NULL 传播；`CONCAT(a,b)` 忽略 NULL。SQLite `||`：NULL 传播。Spark `concat`：任一 NULL → NULL；`concat_ws` 跳过 NULL。Hive 同 Spark。 |
| 空串 vs NULL | Oracle 系空串=NULL，但 MySQL/PG/SQLite/Spark/Hive 中 `''` 与 `NULL` 不同；`col = ''` 不匹配 NULL；`COUNT(col)` 只数非 NULL，空串算非 NULL。 |
| `!=`/`NOT IN` 与 NULL | `col != 'x'` 对 NULL 行结果为 UNKNOWN → 被过滤；`NOT IN (子查询含 NULL)` 结果为空。用 `col IS DISTINCT FROM 'x'`（PG/Spark）或 `(col IS NULL OR col <> 'x')`；子查询加 `WHERE k IS NOT NULL`，或改 `NOT EXISTS`。 |
| 模糊匹配 | `LIKE`：MySQL 默认不区分大小写（受 collation 影响）；PG 的 `LIKE` 区分大小写，需 `ILIKE`；SQLite 对 ASCII 不区分大小写；Spark/Hive 通常区分大小写（受 collation 影响）。`LIKE '%x%'` 无法走普通 B-tree 索引。 |
| 正则 | MySQL `REGEXP`/`RLIKE`；PG `~`/`~*`；SQLite 默认无内置 `REGEXP`（需注册函数）；Spark `RLIKE`/`REGEXP`/`regexp_like`；Hive `RLIKE`/`REGEXP`。语法（POSIX vs Java）不同，迁移需逐条测。 |
| 截取/长度/大小写 | `SUBSTRING(s,1,3)` 大多数引擎 1-based；SQLite `substr`；`LENGTH` 在 MySQL 是字节数、`CHAR_LENGTH` 是字符数；PG `length` 字符数；Spark/Hive `length` 字符数、`char_length` 同义；`UPPER/LOWER` 受 locale 影响。 |
| 聚合拼接 | MySQL/SQLite `GROUP_CONCAT`；PG `STRING_AGG(col, ',' ORDER BY ...)`；Spark/Hive `collect_list`/`collect_set` + `concat_ws`；`GROUP_CONCAT` 超长截断（MySQL `group_concat_max_len`）。 |
| NULL 排序 | 各引擎默认 NULL 位置不同（MySQL/SQLite ASC 常在前，PG ASC 默认 `NULLS LAST`）；显式 `ORDER BY col NULLS FIRST/LAST`（引擎支持时；MySQL 可用 `ORDER BY col IS NULL, col`）。 |

## 4. 类型转换、除法与精度


- **整数除法**：MySQL `5/2 = 2.5000`（`/` 返回 DECIMAL/DOUBLE，`DIV` 才是整除）；PG `5/2 = 2`（整数相除截断）；SQLite `5/2 = 2`；Spark/Hive `/` 返回 DOUBLE（`5/2=2.5`），整除用 `div` 或 `CAST`。比率分母/分子是整数时，先 `CAST(x AS DECIMAL(18,4))` 或 `x * 1.0`，别靠运气。
- **除零**：MySQL 返回 NULL（默认）；PG 报 `division by zero`（22012）；SQLite 返回 NULL；Spark 非 ANSI 返回 NULL、ANSI 抛 `DIVIDE_BY_ZERO`/ArithmeticException；Hive 通常返回 NULL。用 `NULLIF(denominator, 0)` 显式保护。
- **隐式转换**：MySQL 字符串列与数字比较会把字符串转数字（`phone = 138...` 全表扫描且可能误匹配）；PG 对 `varchar = integer` 直接报 `operator does not exist: character varying = integer`（42883），必须显式 `CAST`；SQLite 类型亲和会做宽松转换；Spark/Hive 会隐式转但可能返回 NULL 或截断。连接键两边类型必须显式对齐。
- **显式 CAST**：PG 可用 `col::numeric(18,2)`；MySQL `CAST(col AS DECIMAL(18,2))`（不支持 `::` 语法）；SQLite `CAST(x AS REAL/INTEGER/TEXT)`；Spark/Hive `CAST(x AS DECIMAL(18,2))`；Spark 还有 `TRY_CAST`（失败返回 NULL）。
- **浮点与金额**：金额/费率用 `DECIMAL` 并显式精度，避免 `FLOAT/DOUBLE` 直接等值比较或累加误差；`ROUND` 只改显示不改底层精度；各引擎 `ROUND` 半入规则/负数行为需测。
- **Boolean/枚举**：PG 有原生 `boolean`（`true/false`，不能与整数直接比较）；MySQL/SQLite 用 `TINYINT/0/1`；Spark/Hive `boolean` 与 `INT` 转换需显式。

## 5. 聚合、窗口、LIMIT 与语法差异


- **GROUP BY 严格度**：MySQL 5.7+ 默认 `ONLY_FULL_GROUP_BY`：SELECT 非聚合列必须出现在 GROUP BY 或函数依赖于键，否则 1055；PG 报 42803；Spark 报 `GROUP_BY`/`MISSING_AGGREGATION`；Hive 严格模式亦拒绝；**SQLite 允许**（返回每组任意一行），同一 SQL 在 SQLite 上“能跑但结果随机”，不能作为其他引擎行为参照。
- **HAVING/WHERE**：聚合条件放 `HAVING`；`WHERE COUNT(*) > 1` 报错（MySQL 1111 / SQLite misuse of aggregate / Spark/PG 解析或分组错误）。窗口函数不能直接写在 `WHERE`/`HAVING`，需子查询/CTE 后再 `WHERE`（MySQL、SQLite 无 `QUALIFY`；Spark 3.4+ 支持 `QUALIFY`，Hive 视版本；不确认就用子查询）。
- **LIMIT 方言**：MySQL `LIMIT n`、`LIMIT offset, n`、`LIMIT n OFFSET m`；PG/SQLite `LIMIT n OFFSET m`；Spark `LIMIT n`、`LIMIT n OFFSET m`（较新版本支持独立 `OFFSET`，以实际为准）；Hive `LIMIT n`（无 OFFSET 子句）；SQL Server 的 `TOP` 不适用。分页无 `ORDER BY` 时结果顺序不确定。
- **窗口**：`ROW_NUMBER() OVER (PARTITION BY ... ORDER BY ...)`；默认帧在有 `ORDER BY` 时为 `RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`，并列值会一起累计（`SUM() OVER (ORDER BY dt)` 并非累计到当前行）；累计/移动平均显式写 `ROWS BETWEEN ...`；`ROW_NUMBER` 必须给稳定 tie-break，否则并列顺序不定。
- **集合**：`UNION` 去重（可能排序、开销大）；`UNION ALL` 保留重复；列数/类型按位置对齐；`INTERSECT/EXCEPT` 各引擎去重行为与 NULL 处理不同（Spark 3.0+ 支持 `EXCEPT ALL`/`INTERSECT ALL` 视版本）。
- **CTE/递归**：MySQL 8.0+、PG、SQLite 3.8.3+、Spark 3.x、Hive 3.x 支持 `WITH`；MySQL 5.7 不支持 CTE/窗口函数（需子查询或升级）。
- **MySQL 无 FULL OUTER JOIN**（用 `LEFT JOIN UNION ALL ... RIGHT JOIN ... WHERE ... IS NULL` 模拟）；PG/SQLite(3.39+)/Spark/Hive 支持。
- **函数名速查**：`IFNULL`（MySQL/SQLite/Spark/Hive）≠ `ISNULL`（仅部分引擎）；PG 用 `COALESCE`；`NVL`（Hive/Spark）；`IF` 非通用（PG 用 `CASE`）；`DATE_FORMAT` 不平移；`GROUP_CONCAT` 非通用；`NVL2` 非通用。不确定就先查目标引擎函数列表或最小 `SELECT func(...)` 验证。

## 6. 元数据只读查询


| 引擎 | 表/列/索引/分区 | 环境信息 |
|---|---|---|
| MySQL | `SHOW FULL TABLES FROM db LIKE '%x%';` `SHOW CREATE TABLE db.t;` `DESCRIBE db.t;` `SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, CHARACTER_SET_NAME, COLLATION_NAME, COLUMN_COMMENT FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='db' AND TABLE_NAME='t' ORDER BY ORDINAL_POSITION;` 索引 `information_schema.STATISTICS`；分区 `information_schema.PARTITIONS` | `SELECT VERSION(), @@sql_mode, @@time_zone, @@system_time_zone, @@lower_case_table_names;` |
| PostgreSQL | `\d+ schema.table`（psql 元命令，非 SQL）；SQL：`SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns WHERE table_schema='public' AND table_name='t' ORDER BY ordinal_position;` 索引 `SELECT indexdef FROM pg_indexes WHERE tablename='t';` 分区 `pg_partitioned_table`/`pg_inherits` | `SELECT version(); SHOW timezone; SELECT current_schemas(false);` |
| SQLite | `PRAGMA table_info('t');` `PRAGMA index_list('t');` `PRAGMA index_info('idx');` `PRAGMA foreign_key_list('t');` `SELECT type, name, sql FROM sqlite_master WHERE name='t';` | `SELECT sqlite_version(); PRAGMA compile_options;` |
| Spark SQL | `DESCRIBE TABLE db.t;` / `DESCRIBE EXTENDED`；`SHOW COLUMNS FROM db.t;`；`SHOW PARTITIONS db.t;`；`SHOW TBLPROPERTIES db.t;`；`SHOW CREATE TABLE db.t;` | `SELECT version(); SELECT current_timestamp();` `SET spark.sql.session.timeZone;` `SET spark.sql.ansi.enabled;`（`SET -v` 看全部） |
| Hive | `DESCRIBE FORMATTED db.t;`；`SHOW PARTITIONS db.t;`；`SHOW CREATE TABLE db.t;`；`SHOW TBLPROPERTIES db.t;` | `SHOW CONF ...`? 用 `SET hive.execution.engine;` `SET hive.exec.dynamic.partition.mode;` 等按需；`SELECT version();`（以实际为准） |

> 元数据查询同样遵守只读与权限；无权限时让用户/运维提供 DDL 或 `information_schema` 结果，不绕过权限。

## 7. 只读验证 SQL 模板（把 `{...}` 换成实际表/列）


```sql
-- 1) 粒度/重复：业务键是否唯一；把 grain 键放全
SELECT {biz_key1}, {biz_key2}, COUNT(*) AS c
FROM {grain_table}
WHERE {scope_condition}
GROUP BY {biz_key1}, {biz_key2}
HAVING COUNT(*) > 1
LIMIT 20;

-- 2) join 放大定位：分别数左表、右表 key 去重与重复
SELECT COUNT(*) AS rows_total, COUNT(DISTINCT {biz_key}) AS keys_distinct FROM {left_table} WHERE {scope};
SELECT {join_key}, COUNT(*) AS c FROM {right_table} WHERE {scope} GROUP BY {join_key} HAVING COUNT(*) > 1 LIMIT 20;

-- 3) 对账：明细 sum vs 聚合 sum；修复前后行数与金额逐项比
SELECT SUM({amount}) AS amt, COUNT(*) AS rows_total FROM {detail_table} WHERE {scope};
SELECT SUM({amount}) AS amt, COUNT(*) AS rows_total FROM ({fixed_query}) q;

-- 4) 时间边界：左闭右开；核对首尾样本与空窗
SELECT MIN({time_col}) AS min_t, MAX({time_col}) AS max_t, COUNT(*) AS c
FROM {table}
WHERE {time_col} >= {start} AND {time_col} < {end};

-- 5) NULL/分布：确认过滤是否误排 NULL、枚举映射是否完整
SELECT {status_col}, COUNT(*) AS c, COUNT({optional_col}) AS non_null_c FROM {table} WHERE {scope} GROUP BY {status_col};
```

- 行数/金额断言写进对账：`修复后行数 == 修复前行数`（除非修复目标就是行数）、`修复后 sum == 人工样例/对账表`；差异逐项列出原因。

## 8. 本地 SQLite 最小复现（仅 SQLite 语义）


本环境没有 MySQL/PG/Spark/Hive 实例时，可用 `run_python` + 标准库 `sqlite3` 复现**语法结构、粒度放大、去重、NULL、时间边界**等与方言关系较小的逻辑；结论对目标引擎仍需目标环境验证（尤其除零、整数除法、日期函数、GROUP BY 严格度）。

```python
import sqlite3
con = sqlite3.connect(":memory:")
con.executescript("""
  CREATE TABLE orders(id INTEGER PRIMARY KEY, user_id INTEGER, amount_cents INTEGER);
  CREATE TABLE items(order_id INTEGER, sku TEXT, qty INTEGER, price_cents INTEGER);
  INSERT INTO orders VALUES (1, 10, 1000), (2, 10, 2000);
  INSERT INTO items VALUES (1, 'A', 1, 500), (1, 'B', 2, 250), (2, 'A', 1, 2000);
""")
# 错误示例：orders 与 items 1:N 直接 join 后 SUM(orders.amount_cents) 被放大；对账：
q = "SELECT o.id, SUM(o.amount_cents) AS amt, SUM(i.qty * i.price_cents) AS items_amt FROM orders o JOIN items i ON i.order_id = o.id GROUP BY o.id"
print(con.execute(q).fetchall())  # 订单 1 的 amt 被重复计为 2 倍 → 改为先聚合 items 再 join 或按 grain 聚合
```

## 9. 易混淆点速查


- `COUNT(*)`/`COUNT(1)` 数行（含 NULL）；`COUNT(col)` 只数 `col IS NOT NULL`；`SUM`/`AVG` 忽略 NULL；`AVG` 的分母是非 NULL 行数。
- `WHERE` 在聚合前过滤行；`HAVING` 在聚合后过滤组；窗口函数在 `WHERE`/`HAVING` 之后计算，想过滤窗口结果要子查询/`QUALIFY`。
- `LEFT JOIN` 右表条件放 `ON`（保留左表未匹配行）vs 放 `WHERE`（过滤掉未匹配行 → 等值内连接）；右表的 `IS NULL` 判断也在 `ON` 或外层小心处理。
- `DISTINCT` 去重整行；多列 `COUNT(DISTINCT a,b)` 各引擎支持/语义不同（MySQL 支持多列，PG 需 `COUNT(DISTINCT (a,b))` 或拼接，Spark 支持多列）；`COUNT(DISTINCT a)` 与 `COUNT(DISTINCT CONCAT(a,b))` 的 NULL 处理不同。
- `ROW_NUMBER` 每行不同序号；`RANK` 并列跳号；`DENSE_RANK` 并列不跳号；`SUM(...) OVER (ORDER BY dt)` 默认 RANGE 累计，重复 dt 会合并；显式 `ROWS` 才按行累计。
- `ORDER BY` 中 NULL 位置与字符串/数字隐式排序不同（字符串 `'10' < '2'`；MySQL 字符串转数字排序时 `'2' > '10'` 可能出乎意料）；排序/分页要加稳定 tie-break。
- 时间戳 `BIGINT` 毫秒 vs 秒差 1000 倍；`FROM_UNIXTIME(unix_timestamp(ts))` 往返可能改变时区/精度；`DATE_FORMAT`/`strftime`/`date_format` 的格式串别混用。
- `UNION ALL` 后不去重；先 `UNION ALL` 再聚合 vs 每支先聚合再 `UNION ALL`：是否重复计数取决于两支是否有重叠口径（如退款/取消/跨渠道）。

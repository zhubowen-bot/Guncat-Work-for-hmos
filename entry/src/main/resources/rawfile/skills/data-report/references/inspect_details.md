# INSPECT 详细说明

## Step 1 — INSPECT

<code>python3 .skills/data-report/scripts/xlsx_reader.py &lt;file&gt; --inspect [--sheet 名称] [--encoding gbk] [--output inspect.json]</code>

返回 JSON 字段：

| 字段 | 用途 |
|---|---|
| ok / format / file_name / file_size_bytes / encoding | 输入元信息；CSV 编码自动尝试 utf-8-sig→utf-8→gb18030 |
| sheet_dims[{name, rows, cols, header_row, data_rows, merged_count}] | 各 sheet 真实行列数、表头行（1 基）、数据行、合并区数；多 sheet 必看 |
| column_info{sheet: [{name, index, dtype, non_null, null_count, null_rate, unique_in_sample, sample_values, numeric_parse_rate?, min?, max?}]} | 列画像；dtype ∈ number/date/text/empty；最多采样前 20000 行 |
| data_traps[{type, severity, sheet, column?, message, suggested_read_code?, cells?, rows?}] | 数据陷阱清单；按 suggested_read_code 读取或处理 |
| previews{sheet: {header_row, header, head[5], tail[2], data_row_count}} | 表头与头尾真实行（单元格最长 60 字符） |
| profile_scope{sheet: {sampled, rows_profiled, rows_total}} | sampled=true 表示列画像只基于前 20000 行，全量统计用 xlsx_analyze.py |
| load_spec{sheet, header_row_1_based, skip_rows, columns, exclude_summary_rows, note} | 当前读取规格；自写 pandas 脚本按此对齐 |
| next_action{recommend_validate_columns, reason, then} | 列名含空格/中英混排/括号时建议先跑 --validate-columns |
| human_summary | 一句话摘要 |

### 陷阱类型与处理

| type | 严重度 | 含义 | 处理 / suggested_read_code |
|---|---|---|---|
| title_rows | medium | 表头前有标题/说明行（已在 header_row 之前跳过） | 读取时 skiprows=header_row；不要用第一行当表头 |
| merged_header | high | 表头区存在合并单元格（多级/跨列表头） | 按 merge range 只传播锚点值到该范围，再用 '_' 拼唯一列名 |
| merged_cells | medium | 数据区合并（纵向合并日期/分类/人员） | 按 merge range 填充 [min_row..max_row]×[min_col..max_col] 并保留原始行号；不要无边界 ffill |
| duplicate_header | high | 重名列（已命名为 name_2/name_3） | 按重命名后的唯一列名引用并核对口径；pandas 需自行处理重复列 |
| blank_header | medium | 空表头（已命名 列N） | 对照 previews 原始行确认是错位/合并导致还是真无名列 |
| percent_string | medium | 百分比字符串（'15%'） | strip '%' 后转 float / 100；xlsx_analyze 已自动按小数解析 |
| numeric_text | medium | 带千分位/货币/万/亿的数值文本 | 去逗号/货币符号后转数值；万×1e4、亿×1e8；xlsx_analyze 已自动换算 |
| date_string | low | 日期字符串（'2024-01-15'、'2024-01'） | 转日期类型；xlsx_analyze 自动解析为 date（月粒度取当月 1 日） |
| date_serial | high | 日期列是 Excel 序列号（45000 类） | <code>pd.to_datetime(s, unit='D', origin='1899-12-30')</code> 或 to_datetime；xlsx_analyze 对 20000–80000 的序列号自动换算 |
| mixed_types | medium | 列内数值与文本混杂 | 按数值聚合时非数值变空值，须统计并披露被转为空值的条数 |
| formula_error_cells | high | #DIV/0!/#VALUE!/#REF!/#N/A 等错误值 | 定位并修复/剔除，记录 n_excluded；不要 fillna(0) 掩盖；合计偏低往往来自这里 |
| formula_cache_missing | high | 公式单元格无缓存值（从未在表格软件中重算保存） | data_only 读会是空；从明细 sheet 用聚合公式重算，或先打开保存生成缓存 |
| summary_rows | high | 数据区含合计/总计/小计/Total 类汇总行 | 聚合前剔除首列匹配 ^(合计|总计|小计|总和|共计|Total|Subtotal|Sum|平均|均值|Average|Avg) 的行；xlsx_analyze 已自动剔除并在 profile.summary_rows_excluded 记录 |
| vba_macro | low | .xlsm 含 VBA 宏 | 脚本不执行宏；只读值/公式；宏计算结果缺失时先另存重算 |
| empty_sheet | high | sheet 为空 | 跳过或确认是否漏数据 |

### 纯文本数据降级

仅当确认无可数值化语义时才降级为分类分布：① 所有列 dtype=text/empty、无 number/date 列；② 内容是描述文本/状态枚举/类别标签；③ 对每列尝试数值解析成功率 &lt;50%（xlsx_analyze 的列类型判定已实现，role=text_only）。降级后报告应显式声明“数据无数值列，已降级为分类构成分析”，并只做计数/占比/频次，不做趋势与均值。注意不要误伤：'1,234.56'、'15%'、'8.5万'、日期字符串等可以清洗后聚合，不属于降级；xlsx_analyze 会把它们解析为 number/date。

### 多 sheet 决策

- INSPECT 的 sheet_dims 列出多于一个 sheet 时，先判断每个 sheet 的角色：数据明细 / 汇总 / 配置参数 / 字段字典 / 说明。xlsx_analyze 会把名称含“说明/配置/参数/字典/口径/readme/meta/目录/字段定义/备注”的 sheet 或空表标为 config/empty 并跳过自动发现（skipped 中说明原因）。
- 一个 sheet 明细 + 一个 sheet 汇总：用明细 groupby 汇总重算，与汇总 sheet 的缓存值对比（可能缺失/公式错）；不要把两者相加。
- 多 sheet 同 schema：可合并后分析，但必须在数据说明写明合并了哪些 sheet 及口径是否一致；默认 xlsx_analyze 逐 sheet 独立分析（raw_stats/aggregates 按 sheet 分键）。
- 列名相同但口径不同（含税/不含税、元/万元）：分别计算并在 KPI 标签注明口径，不混用。

### Step 0 退出模板（非表格输入）

- .xls：“检测到旧版 .xls 二进制格式，本技能只解析 .xlsx/.xlsm/.csv/.tsv；请用 Excel/WPS 另存为 .xlsx 后重试。也可以先另存为 CSV。”
- PDF/DOCX/图片：“这份文件不是表格文件；请先用文档/PDF 解析工具提取表格并保存为 xlsx/csv，或提供原始表格。”
- 数据库/压缩包：“请先导出/解压为 csv 或 xlsx 再分析。”
- 用户消息里夹带的聊天记录/邮件/口述数字：不要假装读过；不作为数据源，除非用户明示“这是数据，请直接用”；引用时标明“用户提供”。
- 损坏/加密 xlsx：明确说明无法打开（可能加密/损坏/非真正 xlsx），建议另存或去密码；不编造数据、不硬解。

---
name: data-report
description: >-
  当用户明确要交付一份可离线打开的 HTML 数据分析报告（给老板/客户/团队看，含 KPI、内联 SVG 图表、洞察与数据表）时使用：输入 xlsx/xlsm/csv/tsv，先体检再做事实分析并渲染报告。
  只需结论/经营复盘而不生成 HTML 报告时用 data-analysis；不用于编辑 Excel 本体、数据库 SQL 或 PDF/图片取数。
metadata:
  guncat:
    title: 数据分析报告（HTML）
    category: data
    interactive: false
    resources:
      references/inspect_details.md: 格式护栏、INSPECT 字段、数据陷阱与读取降级规则
      references/analysis_details.md: 报告结构、spot check 门控、数字单源、13 类 finding 与洞察写法
      references/chart-and-report.md: report_spec.json 字段、离线 SVG 图表规范与 HTML 报告版式
      references/validate_details.md: 校验 8 项、离线渲染就绪检查与常见失败的单点修复
      references/cookbook_pandas.md: 设备内 pandas/scipy 深度分析模板与 JSON 安全写出
      references/common_fixes.md: 常见错误的最小修复清单
      scripts/xlsx_reader.py: 读取 xlsx/xlsm/csv/tsv 并输出列画像、预览与数据陷阱（--inspect / --validate-columns）
      scripts/xlsx_analyze.py: 事实摘录器：raw_stats 对账锚点、聚合事实与 13 类 findings
      scripts/html_report.py: 生成离线自包含 HTML 报告（内联 CSS/SVG/JSON）并校验（--validate-html）
      scripts/browser_check.py: 无浏览器环境的离线渲染就绪静态检查（结构、SVG 文本边界、可访问性）
---
# data-report：表格 → 离线自包含 HTML 数据分析报告

从 xlsx / xlsm / csv / tsv 生成**双击即可离线打开**的单文件 HTML 报告：一句话结论、3-6 个 KPI 卡片、内联 SVG 图表、可追溯的数字表、洞察与下一步、数据说明。报告零外网依赖（无 CDN、无外链字体、无外部脚本）、零 JavaScript 运行时（纯 HTML+CSS+内联 SVG+内联 JSON 数据），在设备与桌面都能打开、打印为 PDF 也可读。

**适用范围**：表格数据分析与报告展示。不适用：编辑/清洗 Excel 本体（用 xlsx 技能）；PDF/DOCX/图片/数据库/压缩包/API 返回（先用对应工具落盘为表格）；没有数据输入只有分析诉求（先让用户提供表格或明确可用的数据源）；仅需在对话里回答一个数的查数（可用 data-analysis）。

## 运行环境与脚本入口

- 设备内原生 CPython 3.12 已内置 **pandas / numpy / scipy / openpyxl / matplotlib**，可以在 <code>run_python</code> 里写 pandas/scipy 做深度分析或核查；本技能 4 个脚本只用**标准库 + openpyxl**（xlsx/xlsm 读取），不依赖 pandas，因此本机与设备都能直接运行。**禁止**让用户安装依赖或使用任何在线表格/云服务/MCP。
- 首次使用：<code>extract_skill_assets("data-report")</code> → 工作区 <code>.skills/data-report/</code>，之后在 <code>shell</code> 中 <code>python3 .skills/data-report/scripts/&lt;脚本&gt;.py ...</code>。路径都用工作区相对路径；先 <code>--help</code> 看参数。
- 所有脚本 UTF-8 JSON 输出、不联网、不写工作区外、不打印巨量内容；出错返回可读的 <code>error</code>/<code>error_class</code> 与退出码（1=输入不可读/不支持的格式，2=参数错误）。

| 阶段 | 命令 | 作用 |
|---|---|---|
| Step 0 格式护栏 | 见下 | 只接收 .xlsx/.xlsm/.csv/.tsv |
| Step 1 INSPECT 必跑 | <code>python3 .skills/data-report/scripts/xlsx_reader.py data.xlsx --inspect --output inspect.json</code> | 输出 sheet_dims / column_info / data_traps（每条带 suggested_read_code）/ previews / load_spec / next_action |
| 列名校验（INSPECT 建议时） | <code>python3 .skills/data-report/scripts/xlsx_reader.py data.xlsx --validate-columns 销售额 区域 日期</code> | 校验列名存在性并给相近列名，避免 KeyError 循环 |
| Step 2 分析锚点 | <code>python3 .skills/data-report/scripts/xlsx_analyze.py data.xlsx --output analysis.json</code> | raw_stats（spot check 锚点）+ 13 类 findings + aggregates（图表事实）+ data_traps + sampling |
| Step 2 可选参数 | <code>--sheet 名称</code> / <code>--profile-only</code> / <code>--head N</code> / <code>--encoding gbk</code> | 单 sheet / 只要画像 / 只分析前 N 行（报告须注明采样） / CSV 编码 |
| Step 3 生成报告 | <code>python3 .skills/data-report/scripts/html_report.py build analysis.json --output outputs/report.html --spec report_spec.json --force</code> | 生成离线自包含 HTML；不传 --spec 时自动生成初稿（KPI/趋势线/条形图/事实型发现） |
| Step 4 校验 | <code>python3 .skills/data-report/scripts/html_report.py --validate-html outputs/report.html</code> | 8 项静态校验（HTML 基础/离线自包含/内联数据/占位符/SVG/图表绑定/dom id/结构），失败退出码 1 |
| Step 5 渲染就绪 | <code>python3 .skills/data-report/scripts/browser_check.py outputs/report.html</code> | 离线静态“渲染就绪”：内容量、SVG 文本越界、a11y、标签配对、打印样式、外部依赖扫描 |
| 交付 | write_file/产物 + <code>select_artifacts(["outputs/report.html", ...])</code> | 同时可交付 analysis.json/inspect.json 便于复核；在回复中说明关键数字与数据限制 |

## 四条硬规则（违反 = 报告不可信，必须重做）

1. **Step 1 INSPECT 必跑**：直接 <code>pd.read_excel</code> 或裸读 CSV 会撞合并表头/标题行/百分比串/重复列名/公式缓存缺失/汇总行重复计入。必须先跑 INSPECT，按 <code>data_traps[].suggested_read_code</code> 与 <code>load_spec</code> 读取；自定义 pandas 脚本的表头行/列名必须与 INSPECT 对齐。
2. **Step 2 spot check 必过**：写 HTML 前，用第二套独立路径（pandas 重算或直接回读源单元格）核对将写入报告的关键数字，**先对账总聚合（sum/total/GMV/总额/订单量）**，再抽查均值、中位数、Top N；偏差 ≥0.1% 或口径不一致 → 以源表重算为准并查明原因，在数据说明中披露。**每个图表的 series/values 至少确认一个非零数据点存在**；空系列不得写入。
3. **数字单源**：HTML 与最终回复中同一指标必须来自同一处计算结果——<code>analysis.json</code> 的 raw_stats/aggregates 或你自己定义的 <code>kpis</code> dict；reports 的图表数据、KPI 卡片、数字表、摘要与回复不得各自重算或手填。正式报告用 <code>report_spec.json</code> 的 kpis/charts/summary 显式引用同一组值；自动初稿只作为核对起点。
4. **Step 3 VALIDATE + Step 5 检查必跑**：跳过 = 可能交付白图/占位符残留/图表绑定错/标签截断/外部依赖。校验失败按 <code>errors</code> 单点修，不重写整张 HTML；<code>chart_binding</code>、<code>svg</code>、<code>placeholders</code>、<code>self_contained</code> 有错必须修到通过。

## 主流程

<pre>Step 0 格式护栏 → Step 1 INSPECT → Step 2 分析与 spot check → Step 2.5 撰写 report_spec.json（洞察三段）→ Step 3 生成 → Step 4 VALIDATE → Step 5 browser_check → 交付</pre>

### Step 0 · 格式护栏

- 接受：.xlsx / .xlsm（只读单元格值/公式，不执行 VBA 宏）/ .csv / .tsv。
- .xls 旧二进制：告知用户在 Excel/WPS 另存为 .xlsx（本技能不解析）；脚本会返回 <code>reader_error</code> 明确提示。
- PDF / DOCX / PPTX / 图片 / TXT：退出本技能；用 parse_document/pdf 工具或对应技能先取数并落盘成表格。
- .db/.sqlite/.zip/.rar：让用户导出/解压为 csv/xlsx 后再来；不要用 sqlite3/zipfile 等强行解析其它输入。
- 加密/损坏 xlsx：明确告知无法读取、建议另存或去密码；不要编造数据。用户没给数据时不能假装有数据；用户明示“造测试数据”时，报告必须标注“模拟数据”。

### Step 1 · INSPECT（必做）

<code>xlsx_reader.py &lt;file&gt; --inspect</code> 返回：
- <code>sheet_dims</code>：各 sheet 行列数、header_row（1 基）、data_rows、merged_count；多 sheet 全部列出。
- <code>column_info</code>：列名、dtype（number/date/text/empty）、非空数、缺失率、样本值、数值列 min/max、numeric_parse_rate。
- <code>data_traps</code>：title_rows / merged_header / merged_cells / duplicate_header / blank_header / percent_string / numeric_text / date_string / date_serial / mixed_types / formula_error_cells / formula_cache_missing / summary_rows / vba_macro / empty_sheet。每条含 severity（high/medium/low）、message、必要时 cells/rows 与 <code>suggested_read_code</code>。
- <code>previews</code>：表头 + 头 5 行 + 尾 2 行；<code>load_spec</code>：header_row_1_based、skip_rows、columns（去重后真实列名）、exclude_summary_rows；<code>next_action.recommend_validate_columns</code>。
- <code>profile_scope</code>：rows_total / rows_profiled / sampled（列画像最多采样前 20000 行；大表须看 sampled 标记）。
- 合并表头/多级表头：按 merge range 把左上角锚点只传播到该合并范围，不要无边界 <code>ffill</code>；多行表头用 '_' 拼接为唯一列名。
- 汇总行：脚本已把首列匹配“合计/总计/小计/Total/Subtotal/Sum/平均”的行列入 trap 并在 <code>xlsx_analyze.py</code> 中自动从明细聚合剔除（<code>summary_rows_excluded</code> 记录行号与标签），并把汇总值留作回验。若你的业务表用别的汇总标签（如“集团合计”“Grand Total”），自写脚本时需自行剔除并在数据说明披露。
- 陷阱清单与处理详见 <code>references/inspect_details.md</code>。

### Step 2 · 分析

1. 先跑 <code>xlsx_analyze.py &lt;file&gt; --output analysis.json</code> 得到 raw_stats 锚点与 findings；必要时用 pandas/scipy（设备内置）做更深的检验（见 <code>references/cookbook_pandas.md</code>），但报告数字必须回到同一数据源与口径。
2. **spot check 门控**（写 HTML 前必过）：
   <pre>import json, pandas as pd
   anchor = json.load(open("analysis.json", encoding="utf-8"))
   df = pd.read_excel("data.xlsx", skiprows=anchor["load_spec"]["skip_rows"])
   total = df["销售额"].sum()   # 注意：pandas 需自行剔除汇总行；analysis.raw_stats 已剔除
   ref = anchor["raw_stats"]["销售明细"]["销售额"]["sum"]
   print(f"[SPOT CHECK] 总销售额 pandas={total:,.2f} vs raw_stats={ref:,.2f}")
   </pre>
   偏差 &lt; 0.1% 通过；不一致时以独立重算为准并查明差异原因（重复表头、百分比/万/亿单位、合并表头、汇总行、公式错误值）。**总聚合优先**：raw_stats 字段错位往往均值/中位数恰好对而 sum 错。
3. 读 <code>analysis.raw_stats / aggregates / findings / data_traps</code>，结合业务语义筛选 3-6 个 KPI、2-4 张图、3-5 条洞察。findings 的 <code>text</code> 是纯事实陈述（如“偏度=2.3”“Top1 占 34%”），**不能直接当洞察**；自动初稿只列事实，正式交付必须用 <code>--spec</code> 将其改写成“数字事实 / 原因或待验证解释 / 该做什么”三段。
4. **洞察三段**（每条尽量齐全）：
   - 数字事实：具体值 + 基准/对比 + 口径（例：“2024-05 销售额 44,731.88 元，环比 +67.6%，为 8 个月最高”）；
   - 原因/解释：有证据写证据（离群订单、维度贡献、口径变更）；无证据写“待验证：可能来自…，需核对…”；**不得把相关当因果，不得编造外部原因**；
   - 该做什么：具体对象 + 动作 + 验证指标/时点（例：“核对 5 月大额订单明细；确认无误后再解释趋势，否则在图注标注并做敏感性分析”）。
   禁止套话：“表现不错/表现良好/建议加强管理/建议优化/有待提升/有待进一步分析/整体呈上升趋势/差异明显”——替换为数字、对比基准和具体动作。
5. **禁用模板拼 HTML**：本流程不让你手拼 ECharts/JS（离线环境 CDN 不可靠且校验难）；统一通过 <code>html_report.py build --spec</code> 生成。若你确实需要自定义 HTML，必须保持零外部资源、内联数据可解析、SVG 可访问，并同样通过 <code>--validate-html</code> 与 <code>browser_check.py</code>。
6. 多 sheet：<code>--sheet</code> 只看一个；不指定则全部分析。说明/配置 sheet 标记为 config/empty 并跳过自动发现；多 sheet 同 schema 可合并时在 spec 中统一口径并写明；不同口径（含税/不含税）分别列 KPI 标签，不混算。

### Step 2.5 · 撰写 report_spec.json（正式交付必需）

<code>html_report.py build</code> 可自动生成初稿，但自动模式**只输出数据事实**（页面上有“自动初稿”提示，browser_check 会警告）。正式报告请提供 spec（字段与示例见 <code>references/chart-and-report.md</code>）：

<pre>{
  "title": "2024 年销售经营分析", "subtitle": "数据源：sales.xlsx · 口径：全部有效订单，剔除合计行",
  "summary": "一句话结论（≤60 字，核心数字+判断）",
  "kpis": [{"label": "销售额合计", "value": "26.95 万元", "note": "2024-01~2024-08 · n=240", "delta": "+67.6%", "delta_label": "5月环比"}],
  "charts": [
    {"type": "line", "title": "销售额月度趋势", "subtitle": "按月求和 · 口径：…", "x": ["2024-01", "..."], "series": [{"name": "销售额", "values": [42542.95, "..."]}]},
    {"type": "bar", "title": "各区域销售额", "subtitle": "按销售额求和，从高到低", "categories": ["华东", "..."], "values": [107623.17, "..."], "category_label": "区域"}
  ],
  "insights": [{"title": "5 月尖峰需先复核", "level": "事实", "fact": "…数字事实…", "cause": "待验证：…", "action": "核对 5 月大额订单明细…"}],
  "next_steps": ["…"], "notes": ["…"]
}</pre>

- kpis 值可以是数字或已格式化字符串；数字须来自 spot check 后的同一计算源。图表的 x/categories/values/series 数据必须非空、长度匹配、全部为有限数（无 NaN/Infinity）；类别长度建议 ≤20，超长由脚本截断展示并在数据表给全名。
- charts 支持 <code>line</code>（多系列、缺测点用 null 断开）、<code>bar</code>（横向条形，支持负值；建议 Top 12 内）、<code>histogram</code>（values + bins 3-20）。不传 charts 时由 aggregates 自动取趋势+2 张分类图。
- insights 是正式报告的核心；缺 cause/action 时 build 会给出 warning，browser_check 不会把它当硬失败，但交付前应补全或明确标“待验证/仅描述”。
- 任何图表/结论依赖的数值必须能在 analysis.json/复核脚本里找到同值；spec 里不得写死未经核对的手算数字。

### Step 3 · 生成与 Step 4/5 · 校验

1. <code>python3 .skills/data-report/scripts/html_report.py build analysis.json --output outputs/report.html --spec report_spec.json --force</code>
   - 默认拒绝覆盖已有文件；重跑加 <code>--force</code>。输出 JSON：ok、output、size_kb、checks、warnings、errors。
   - 生成器同时执行一次 <code>validate_html</code>，ok=false 时退出码 1，按 errors 修 spec/analysis/模板（不要交付失败产物）。
2. <code>python3 .skills/data-report/scripts/html_report.py --validate-html outputs/report.html</code>（可单独复验；<code>--strict</code> 把 warnings 当失败）。
3. <code>python3 .skills/data-report/scripts/browser_check.py outputs/report.html</code>：离线“渲染就绪”静态检查——内容量（≥3 KPI、≥1 图、≥1 洞察、有结论/数据说明）、SVG 文本估算边界、a11y（role/aria-label/title/desc/数据表数量）、HTML 标签配对、@media print、禁止外部依赖片段。**注意：这不是真实浏览器渲染截图**；交付前仍应尽量用设备/桌面打开查看（无浏览器时以静态检查 + SVG 文本/图元检查为准）。
4. 校验失败按 errors 单点修：常见原因与修法见 <code>references/validate_details.md</code> 与 <code>references/common_fixes.md</code>。不要为绕过校验而删掉数据表/隐藏缺失值/改标签。

## 交付（assistant_message）

- 全中文，面向读者，不泄露内部术语（<code>raw_stats</code>、<code>kpis['x']</code>、<code>data_traps</code>、<code>spot check</code>、<code>fstring</code> 等）。
- 每个数字必须能在本次 transcript 的脚本输出或复核 print 中找到同值；HTML 顶部 KPI、图表数据表、正文摘要与本回复同一指标取值一致（允许千分位/小数位格式差异，不容忍数值差异）。
- 必须说明：报告文件路径；一句话结论与 3-5 个核心 KPI；2-3 条关键洞察；数据说明（源文件、行数、时间范围、采样模式 if any、已处理的数据陷阱及其影响）；自动初稿/模拟数据/未验证项等限制。
- 可附 <code>select_artifacts(["outputs/report.html"])</code>（以及 analysis.json 供复核）让用户直接打开/下载。
- 报告未真实生成并校验通过前，不得声称“已完成/已生成报告”。

## 常见错误 → 最小修复

| 现象 | 根因 | 修复 |
|---|---|---|
| KPI 与源表对不上 | 没按 INSPECT 表头行/列名读取；汇总行被计入；百分比/万/亿单位未处理；合并表头错位 | 按 <code>load_spec</code> 读；剔除 summary_rows；确认 parse 规则（15%→0.15、1.2万→12000）；重跑 analysis 对齐 |
| 多 sheet 只读了第一个 | 默认 read_excel 只读首 sheet | 看 sheet_dims；用 --sheet 逐个或让脚本全部分析，spec 里标清口径 |
| 洞察像流水账 | 把 finding text 直接抄进 insights | 按 fact/cause/action 重写；无原因证据写“待验证”；每条加具体动作/验证方式 |
| 报告无图表/图表被跳过 | 数据无数值列或 spec 图表 series/values 为空 | 看 build warnings；补数据或改 histogram/bar；纯文本表会自动出“记录数构成”条形图 |
| 校验报 chart_binding | 卡片 id 与 SVG data-chart、内联 charts 不一致；series 为空/长度不匹配 | 单点修 spec 数据或使用生成器；不要手改 HTML 只改一半 |
| 校验报 placeholders | 文本里出现 <code>__XXX__</code>、<code>{var}</code>、<code>None</code>、<code>NaN</code> | 用“—”或空；确保注入文案不含模板花括号；重新生成 |
| 校验报 self_contained | 外链脚本/字体/图片/CDN | 删除外链，使用内联 SVG 与系统字体栈；生成器产物天然满足 |
| 校验报 svg / svg_text_fit | SVG 不是合法 XML、缺 title/desc/role、文本估算越界 | 用生成器；必要时缩短标题/标签或减少图表类别数 |
| 大文件卡住/内存 | 全量读取超大表 | 用 <code>--head N</code> 采样并在报告注明“分析前 N 行/总行数”；或先拆分；>200MB 脚本会直接拒绝并提示 |
| 用户问的原因超出数据 | 数据只有结果字段 | 数字事实 + 明确“无法从现有数据判断原因 + 需补 X 字段/实验”；不自编原因或收益承诺 |

## 参考文件导航

| 文件 | 内容 |
|---|---|
| <code>references/inspect_details.md</code> | 格式护栏、INSPECT 字段、数据陷阱与处理、纯文本降级、退出模板 |
| <code>references/analysis_details.md</code> | 报告结构、xlsx_analyze 13 类 finding 语义与触发、spot check、数字单源、洞察写法、多 sheet、大数据、JSON 安全 |
| <code>references/chart-and-report.md</code> | report_spec.json 完整字段、line/bar/histogram 数据结构、SVG 图表规范与校验点、HTML 版式与可访问性 |
| <code>references/validate_details.md</code> | 8 项静态校验 + browser_check 各项、失败单点修复、交付话术 |
| <code>references/cookbook_pandas.md</code> | 设备内 pandas/scipy 模板：贡献度、AB 检验、分群、归因、时间序列、JSON 安全写出 |
| <code>references/common_fixes.md</code> | 常见错误最小修复清单 |

与 data-analysis 的分工：本技能负责“把表格做成可信、可读、可离线打开的 HTML 报告”；若任务核心是对账/规则判定/实验显著性/多产物四层对账/财务勾稽，先按 data-analysis 的决策门完成计算与证据审计（可把它的 raw_stats/analysis_toolkit 结果作为本报告的数字来源）。

# studio-api · Excel 工作簿 API 速查

> 模块：guncat_office.xlsx（随包；run_python / shell 的 python3 可直接 import）。以 XlsxWriter 生成原生可编辑 .xlsx，openpyxl 回读校验，Pillow 近似渲染预览。坐标（row/col）从 1 起（1=第 A 列/第 1 行）；具体参数以 help(Workbook)、help(Workbook.sheet)、help(Sheet.xxx) 为准，本页给常用用法。

## 1. 导入、主题、初始化

```python
from guncat_office import Workbook, get_theme, Theme
theme = get_theme("editorial-ivory")   # 同 PPT 的 13 套主题
wb = Workbook(title="2026 Q1 经营复盘", theme=theme, author="经营分析组", meta=None)
ws = wb.sheet("经营总览", tab_color=theme.c("accent"), gridlines=False, zoom=100,
              right_to_left=False, hidden=False)
```

主题 token：bg/surface/surface2/ink/muted/faint/line/accent/accent2/accent3/positive/negative/warning 等；theme.c("accent") 取色；get_theme(...).with_(palette={...}) 覆写。默认新 sheet 隐藏网格线、白/纸底、主题字体；主题色贯穿标题带、表头、图表、KPI。主题族见 PPT art-direction.md（editorial-ivory、midnight-cinema、swiss-paper、botanical-archive、signal-blue、terracotta-studio、black-gold、rose-editorial、academic-paper、neon-studio、oceanic-depths、kraft-journal、nordic-fog）。

## 2. Sheet 标题、区块与文本

```python
ws.title("Q1 经营总览", subtitle="收入与利润双增，续费率承压", tag="2026 · Q1", accent=None)
ws.section(row, col, "核心指标", accent=None)         # 区块小标题（加粗/强调色/可选细线）
ws.note(row, col, "口径：收入为含税确认收入；续费率为 90 天滚动。", ...)
ws.write_cell(row, col, value, format="text|money|int|percent|number|date|... 或自定义格式",
              bold=False, color=None, fill=None, align=None, wrap=False, border=None, ...)
ws.formula(cell, formula, value=None, format=None, bold=None, ...)
# 例：ws.formula("F6", "=C6+D6", value=3860000, format="¥#,##0")
# cell 可为 "F6" 或 (row, col)；value 为缓存值（可省略，引擎会尝试求值）。
ws.merge("A1:F1", value="标题", format=None)          # 合并单元格（范围字符串或 row/col 范围）
ws.callout(row, col, title, text, tone="accent", width_cols=3)  # 看板洞察/行动框
```
- 标题带：title() 会在顶部生成大标题/副标题/标签（可能合并单元格/填充/下划线/品牌条）；一个 sheet 只写一次；与正文/表头保持留白。
- 坐标以实际实现为准：通常 row/col 为 1-based 整数；范围用 A1 字符串（"A1:F1"）。
- 文本/说明不大于正文；来源/口径放 note 或表尾 source 行；必要处使用批注（comments）。

## 3. KPI 卡片（看板）

```python
ws.kpis([
    {"label": "营业收入", "value": 12800000, "format": "¥#,##0",
     "delta": "+18.2%", "tone": "positive", "hint": "同比"},
    {"label": "毛利率", "value": 0.624, "format": "0.0%",
     "delta": "+1.8pp", "tone": "positive", "hint": "环比"},
    {"label": "续费率", "value": 0.812, "format": "0.0%",
     "delta": "−3.4pp", "tone": "negative", "hint": "同比"},
], row=4, col=1, width_cols=2, gap=1, fill=None, accent=None)
```
- 每个 KPI 卡片占 width_cols 列（默认 3）、固定 4 行（label/value/delta/hint），之间隔 gap 列；3 张一行用默认宽（10 栏布局）；**4 张一行用 width_cols=2**；可 2×2。height_rows 为兼容参数（接受但固定 4 行）。value 为大字号主视觉，label 小字，delta/hint 第三层；tone 用 positive/negative/warning/neutral/accent。
- 值传原始数值 + format，不要传已格式化字符串（除非实现要求）；金额、百分比、计数各有格式；卡片不铺满主色，通常浅底/纸底 + 细边/留白 + 一个强调数字/符号。
- 卡片后可跟一句口径/说明（note/source），KPI 必须来自可追溯公式/数据；不要造假指标。

## 4. 表格：主题化 + 公式 + 条件格式 + 验证

```python
info = ws.table(
    row=4, col=1,
    headers=["月份", "渠道", "新签收入", "增购收入", "收入合计", "同比"],
    rows=[["2026-01", "直营", 2100000, 1760000, None, 0.142],
          ["2026-01", "渠道", 860000, 740000, None, 0.087]],
    col_formats=["text", "text", "¥#,##0", "¥#,##0", "¥#,##0", "0.0%"],
    col_widths=[12, 12, 16, 16, 16, 12],
    col_align=["left", "left", "right", "right", "right", "right"],
    total_rows=True,              # 追加一行“合计”：SUM/AVERAGE 等公式 + 自动求值缓存
    autofilter=True, freeze=True,
    zebra=False,
    header_fill=None, header_color=None,
    conditional=[{"column": "收入合计", "kind": "data_bar"},
                 {"column": "同比", "kind": "color_scale"}],
    validations=[{"column": "渠道", "type": "list", "values": ["直营", "渠道", "线上"]}],
    comments={"收入合计": "计算公式：新签收入 + 增购收入"},
    table_name="tbl_revenue",
)
```
- rows 中的值可为数字/字符串/公式（以 "=" 开头）/None；以 "=" 开头的字符串自动按公式处理并自动求值缓存（如 "=C6+D6"）；也可传 {"formula": "=...", "cached": ...} 或 {"value": ...}。不会替你推断“收入合计”该怎么写——公式列请在 rows 中写公式字符串。
- **合计行**：`total_rows=True` 自动追加“合计”行（数值列 SUM、百分比/倍数列跳过，公式真实 + 缓存）；`total_rows={"label":"小计","style":"subtotal","agg":{"收入":"sum"}}` 可定制；也可以 `total_rows=[{"label":"合计"}]`；`total_rows=[-1]` / `[int]` 是把 rows 中对应 0-based 数据行**改成合计样式**，不是追加行！`totals=` 是别名。
- **条件格式**：`conditional` 传 list/dict 规格，如 `[{"column":"收入合计","kind":"data_bar"},{"column":"同比","kind":"color_scale"}]`（column 可为表头名/列索引/列字母，或带 range）；状态/逾期用 cell/formula 规则；不要整表彩色底纹。
- **数据验证**：`validations` 传规格列表，如 `[{"column":"渠道","type":"list","values":["直营","渠道","线上"]}]`；列可为表头/索引/range。
- 批注 comments 支持 {列键: 文本}（挂表头）或显式 cell 列表。
- 冻结/筛选：长明细冻结表头+标识列，筛选范围连续；合计行不纳入筛选。表外不要留隐形空格/空列。
- 数值列右对齐、文本左对齐；表头不换行/不截断；长中文列宽按内容估算；行高按需。

## 5. 原生图表

```python
ws.chart("column", row=16, col=2, width_px=640, height_px=320,
         categories=["1月", "2月", "3月"],
         series=[{"name": "收入(万元)", "values": [386, 420, 474]}],
         title="收入逐月上升", subtitle="单位：万元",
         stacked=False, show_values=True, value_format="#,##0",
         legend=False, accent=None, ...)
# kind 支持 column / bar / line / area / pie / doughnut（及可能的 combo/hbar，以实际为准）
```
- 用 XlsxWriter 原生图表（可编辑，绑定数据范围）；主题风格化：去除杂乱网格/边框/3D，主题色系列，文字用主题字体，数据标签清晰，图例按需；多系列颜色协调；饼/环 ≤5 类。图题写结论/指标+单位；必要时图下加 note/source。
- 数据范围应与表格/假设联动（优先从实际单元格范围绑定；若实现支持 data_range，请用它而不是复制静态数组）。
- 图表不遮挡数据/标题；放在表右侧或下方留白处；宽度适配页面/打印宽度；打印时检查边界。

## 6. 图片、条件格式、验证、打印与冻结

```python
ws.image("assets/logo.png", row=1, col=10, x_scale=0.5, y_scale=0.5, ...)
ws.conditional("F6:F11", kind="data_bar", ...)      # 也可由 table(conditional=...) 设
ws.validation("B6:B100", ["直营", "渠道", "线上"], prompt="请选择渠道", ...)
ws.freeze("A6")                                      # 冻结到单元格（示例以实际为准）
ws.autofilter("A5:F11")
ws.column_widths({1: 14, 2: 12, ...})               # 或逐列
ws.print_setup(orientation="landscape"|"portrait", paper="A4", fit_width=1, fit_height=None,
               print_area="A1:H40", repeat_rows="1:5", header=None, footer=None,
               margins=None, center_horizontally=True, footer_note=True)
```
- 打印只在需要打印/PDF/表单时设置；A4 纵向版心约 81 字符宽、横向约 119；宽表用横向/缩放到 1 页宽；字号≥10pt；页脚是否带 AI生成 小字由应用设置「AI生成标识」决定（默认关闭；开启时不要删）。设置打印区域与重复表头，避免一页只印两列。
- 冻结窗格锚点=实际表头下一行 + 左侧标识列右侧一格；不要冻结空白区。隐藏网格线靠 sheet(gridlines=False) 或 set；不要用白色单元格做假隐藏网格。
- 图片（logo/图表图片）不遮挡关键数据；优先原生图表而非图片；图片位置/大小可控。

## 7. 构建、预览、检查

```python
res = wb.build("wb/report.xlsx", preview_dir="wb/preview", qa=True, contact_sheet=True)
# 输出：report.xlsx；preview/sheet-XX.png…；preview/contact-sheet.png；xlsx_qa_report.md/.json
# 返回 dict：xlsx, sheets, previews, contact_sheet, qa_md, qa_json, warnings 等（以实际键为准）
from guncat_office.xlsx import inspect_xlsx
info = inspect_xlsx("wb/report.xlsx")   # zip/openpyxl 回读：sheet/维度/公式+缓存/合并/图表/CF/验证/批注/打印/AIGC
```
- AI 生成标识由应用设置「AI生成标识」统一控制（默认关闭）：不要手动传 aigc=True/False，也不要自行添加或删除标识。开关打开时打印页脚写“AI生成”，docProps/custom.xml 写 AIGC 属性，屏幕上表格数据保持原样；关闭时产物不带任何显式或隐式标识。
- QA 报告：sheet 数/空表/公式数/错误值/公式语法引用/缓存覆盖/未验证函数/循环引用/百分比尺度/列宽截断风险/合并重叠/图表数据/条件格式/验证/AIGC 等；阻断必须清零，警告修或说明。
- 预览为同一数据的近似渲染（列宽/行高/合并/填充/字体/数字格式/图表模拟），用于版式检查；真实 Excel/WPS 的字体度量、行高/cache/重算可能不同。不要声称已在 Excel 打开；若实际打开过再写。
- 修改：改 build 脚本重跑；旧 read_xlsx/edit_xlsx 不支持 guncat_office 产物（只认旧内嵌 Workbook JSON）；外部文件先读取内容/结构再重建，或说明最小补丁边界。

## 8. 常见问题

- **公式显示为文本/没有值**：Excel 公式字符串必须以 "=" 开头，并写入公式单元格（write_formula），不是普通字符串；缓存 value 可选；数据格式要与值类型匹配（百分比存 0.624 不是 62.4）。
- **百分比显示 6240%**：值存了百分数而不是小数；统一 0–1 小数 + "0.0%" 格式；或 0–100 数值 + `0.0"%"`（全簿一致，推荐前者）。
- **年月变成数字/日期错**：年份用文本或 "0" 格式；月份用 "yyyy-mm" 文本/日期按场景；标识符（订单号/手机号）必须文本格式，避免科学计数/丢前导零。
- **列宽出现 #### / 预览截断**：增加列宽/缩短表头/减少小数位/改换行与行高；QA 会估算提示；不要缩字号到 8pt。
- **图表空白/标签挤**：检查 categories/series 长度一致、数值非空；减少类别/小数位；改横向/堆叠；不要用默认 3D/图例堆叠。
- **预览与实际不符**：预览是近似；以 Excel/WPS 为准；在交付说明写清未实际打开/重算的项目。
- **想改旧工具产物**：旧 read_xlsx → edit_xlsx 可处理旧版 Workbook JSON；guncat_office 工作簿请改脚本重跑。

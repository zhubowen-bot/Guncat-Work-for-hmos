# HTML 报告与离线 SVG 图表规范

## 为什么不用 ECharts CDN

设备与离线环境无法保证访问任何外网 CDN（npmmirror / bootcdn / jsdelivr / unpkg 均不可依赖），浏览器渲染本身也不可用；引入外部 JS 只会让报告在离线时白图或报错。本技能改为**生成期渲染**：Python 直接产出内联 SVG 图表 + 内联 CSS + 内联 JSON 数据，HTML 不需要任何 JavaScript 即可显示完整报告；双击打开、离线转发、打印 PDF 都可用。不要在本技能的产物里引用 ECharts/Chart.js/Plotly 或任何 CDN；<code>--validate-html</code> 的 <code>self_contained</code> 会拒绝外部脚本/样式/图片资源。

## report_spec.json 完整字段

| 字段 | 必填 | 说明 |
|---|---|---|
| title | 否 | 报告标题；缺省为“数据文件名 · 数据分析报告” |
| subtitle | 否 | 副标题，写数据源/范围/口径/采样；缺省自动写文件名、sheet、sampling.mode |
| summary | 否 | 一句话结论（建议 ≤60 字，构建时 >80 字给 warning）；缺省自动生成中性事实摘要 |
| kpis | 否 | 3-6 项：<code>{label, value, note?, delta?, delta_label?, small?}</code>；value 可为数字或格式化字符串；delta 以 +/− 开头会渲染为涨/跌徽标；缺省自动取记录数、主度量合计/均值、时间范围、Top 维度、次要度量、数据质量提示 |
| charts | 否 | 图表数组；缺省自动取趋势线 + 分类条形图（≤3 张）；显式传 <code>[]</code> 可不要图（不建议） |
| insights | 否 | 洞察数组：<code>{title?, level?, fact, cause?, action?, evidence?}</code>；正式交付必填。不传时为自动初稿（仅数据事实，带 auto-note 提示） |
| next_steps | 否 | 字符串数组；缺省由 data_traps 映射出处理动作 + 复核提示 |
| notes | 否 | 额外数据说明字符串数组；与自动生成的口径/SHA-256/陷阱说明一起渲染 |

构建器对 spec 的 warnings：insights 任一条缺 fact、或只有 fact 缺 cause/action（无证据可写“待验证：…”）；summary >80 字。warnings 不阻塞生成，但正式交付应清零（或明确接受）。

## 图表数据结构

### line（折线趋势）

<pre>{"type": "line", "title": "销售额月度趋势", "subtitle": "按月求和 · 口径：全部有效订单，剔除合计行 · 期间 2024-01~2024-08",
 "x": ["2024-01", "2024-02", "..."],
 "series": [{"name": "销售额", "values": [42542.95, 32800.2, null, "..."]}],
 "x_label": "月份", "unit": "元"}</pre>
- x 与每个 series.values 长度必须一致；缺测用 <code>null</code>，折线在 null 处断开（不跨缺口连线）；至少一个非 null 值。
- 多系列最多渲染前 4 条；颜色 + 标记形状（circle/square/diamond/triangle）+ 线型（实线/虚线）冗余编码；图例在顶部。
- 纵轴按数据范围留白（非零基线时保留上下文；全为正且低值接近 0 时会贴近 0），横轴标签最多约 10 个（自动抽稀，首尾对齐不出界）；点数 ≤8 且单系列时直接标数值。
- 每个数据点带 SVG <code>&lt;title&gt;</code> 悬浮提示（浏览器打开时悬停可见）；下方 <code>&lt;details&gt;</code> 数据表列出全部点值。

### bar（横向条形，分类对比/构成）

<pre>{"type": "bar", "title": "各区域销售额", "subtitle": "按销售额求和，从高到低 · 口径：… · 仅展示前 10 组",
 "categories": ["华东", "华北", "华南", "西南"], "values": [107623.17, 75320.85, 59890.4, 26680.78],
 "category_label": "区域", "unit": "元"}</pre>
- categories 与 values 等长且非空；最多渲染前 20 项（建议 spec 先取 Top 10–12）；零基线，支持负值（负值向左延伸，零轴定位）。
- 类别名在左侧（最多显示 8 字，超出用“…”；完整名称在 <code>&lt;title&gt;</code> 与数据表中）；数值标在条形末端。
- 适合：按值的分类对比（横向避免长标签旋转）、构成/集中度、排名；类别超过 12 个时在 subtitle 写“仅展示前 N 组”。

### histogram（分布）

<pre>{"type": "histogram", "title": "单笔销售额分布", "subtitle": "10 个等宽分箱 · n=240", "values": [100, 200, 300], "bins": 10, "x_label": "销售额（元）"}</pre>
- values 为原始数值数组（非空，有效值 ≥2）；bins 取 3–20，默认 10；等宽分箱、左闭右开（最后箱含上界）；纵轴为频数，从 0 开始；柱顶标计数（bins≤12 时）；下方数据表列出区间与频数（由同一 values/bins 复算）。
- 用于没有分类维度或想展示长尾/离群时的分布概览；分箱边界须在 subtitle 或图注说明。

## 自动初稿（不传 spec 时）

- KPI：数据记录（已剔除汇总行数）、主度量合计/均值（比率类用均值）、时间范围、Top 维度（值/占比）、次度量合计、数据质量提示；不足 3 个时补字段数/自动发现数。
- 图：月度（跨度>120 天）或日度折线（主度量；比率类按均值）+ 主维度条形图 + 第二维度条形图（最多 3 张）；纯文本表用“记录数构成”条形图；无可用数值/维度时不出图并给 warning。
- 洞察：按 TYPE_ORDER（trend→growth_rate→spike→outlier→concentration→comparison→correlation→distribution→data_quality→percentile→cross_dimension→periodicity→composition）各取最高优先级 1 条，最多 5 条，只写 fact + level=事实。页面顶部有“自动初稿：仅数据事实摘录…”提示，browser_check 会给 warning。
- 正式交付必须写 spec.insights（fact/cause/action），由分析者把事实转成业务判断与行动；不得把自动初稿当最终分析质量。

## 版式与可访问性

- 报告结构：Hero（标题/副标题/数据源/生成时间/报告 ID）→ 一句话结论 → KPI 卡片 → 图表 → 洞察与行动建议 → 关键数字表 → 下一步建议 → 数据说明与质量（含数据陷阱逐条处理提示）→ 页脚（离线自包含声明）→ 内联 JSON 数据块。
- 视觉：深蓝渐变 Hero、白卡片、单一蓝色强调（#2563eb）+ 青/琥珀/红辅助；条形首项蓝色其余中性灰；数值等宽对齐；响应式单列；<code>@media print</code> 隐藏数据表 details、避免卡片跨页断裂。
- 字体：系统字体栈（system-ui, PingFang SC, Microsoft YaHei, Noto Sans SC, Source Han Sans SC…），不加载外链字体；SVG 文本同样使用字体栈。
- 可访问性：每个 SVG <code>role="img"</code>、<code>aria-label</code>、<code>&lt;title&gt;</code>、<code>&lt;desc&gt;</code>；颜色不是唯一编码（线型/标记/直接标注）；每张图附 <code>&lt;details&gt;</code> 图表数据表；关键数字表含口径与来源；正文表格有 thead/tbody；页面 lang=zh-CN。
- 打印：柱状图零基线、字体与背景使用浅色；打印时背景色保真（print-color-adjust）。
- 生成时间用本地时区；报告 ID 为数据源+图表数据哈希前 10 位，便于核对报告版本；内联 JSON 记录 source_sha256（源文件可读时）。

## 生成器校验联动

- 生成后立即执行 <code>validate_html</code>；<code>chart_binding</code> 校验 卡片 data-chart-id == SVG data-chart == 内联 JSON charts[].id，且每张图的 x/series、categories/values、histogram values 非空、有限、长度一致。
- <code>svg</code> 校验每个 SVG 可被 XML 解析、有 data-chart/role/title/desc/viewBox、含可绘制图元、文本坐标合法；<code>browser_check</code> 另做文本越界估算（CJK 字宽≈字号，ASCII≈0.56×字号）与标签配对。
- 图表被跳过（数据为空/类型未知）时 build 给 warning，最终可能 <code>no charts</code>；若 <code>charts</code> 数据写错，修 spec 数据而不是改生成器/校验器。

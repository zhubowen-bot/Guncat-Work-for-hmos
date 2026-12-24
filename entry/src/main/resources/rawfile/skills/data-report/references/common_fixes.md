# 常见错误最小修复

| 现象 | 根因 | 最小修复 |
|---|---|---|
| 多 sheet 只分析了第一个 | 默认只读首 sheet，或未经 INSPECT 判断 sheet 角色 | 看 <code>sheet_dims</code>；用 <code>xlsx_analyze.py --sheet</code> 逐个分析或全量分析；config/说明 sheet 在 skipped 中说明 |
| KPI 对不上源表 | 没按 INSPECT 读取：标题行当表头、汇总行计入、百分比/万/亿未换算、合并表头错位、公式错误值被忽略 | 按 <code>suggested_read_code</code>/<code>load_spec</code> 读取；剔除 summary_rows；确认 15%→0.15、1.2万→12000；用独立 pandas/openpyxl 重算并定位差异 |
| raw_stats 与 pandas 重算不一致 | raw_stats 对百分比/单位/重复列的通用解析与业务口径不同，或 pandas 未剔除汇总行 | 以正确的业务口径重算为准；在数据说明披露差异原因；必要时只用 raw_stats 做行数/量级交叉验证 |
| 报告读起来像流水账/没洞察 | 把 finding.text 直接抄进 insights；或只写“表现不错” | 按 fact/cause/action 三段重写；用具体值+基准+比较；无证据写“待验证：需要补 X 字段/实验”；每条给对象+动作+验证方式 |
| HTML 里洞察下方没有 cause/action | spec 没写或只给 fact | 补全 spec.insights 的 cause/action（或明确写“待验证/仅描述”）；重新 build |
| 图表为空/被跳过/校验报 chart_binding | spec 的 x/series、categories/values、histogram values 为空或长度不匹配；类型拼错 | 修 spec 数据：补齐、对齐长度、类型用 line/bar/histogram；空数据改 histogram 或删除该图后重新生成 |
| 图表标签被截断（browser_check 报 svg_text_fit） | 类别名/图例/标题过长或系列过多 | 类别显示 ≤8 字、最多 12 类别/4 系列；把完整名称放 subtitle/数据表；缩短标题 |
| 报告数值出现 NaN/None/undefined | 计算里的空值/非有限数直接进 kpi/spec 字符串 | 数值先清洗/填充说明；显示缺失用“—”；<code>allow_nan=False</code> 写 spec；重新生成 |
| 自动初稿被当成最终报告 | 没写 report_spec.json | 写 spec（标题/结论/KPI/洞察三段/下一步），带 <code>--spec</code> 重新 build；browser_check 不再报自动初稿 warning |
| 想用 ECharts/在线图表库 | 旧习惯 | 本技能离线自包含：用内置 SVG 图表；不在 HTML 中引 CDN；<code>self_contained</code> 会拒绝外链 |
| 文件 >200MB / 很慢 | 全量读入 | 拆分或导抽样 CSV；<code>--head N</code> 采样并在报告/回复注明“前 N 行 / 总 M 行”；或先 <code>--profile-only</code> |
| 纯文本表没有数值列 | 无法做数值分析 | xlsx_analyze 自动 role=text_only：做计数/构成条形图与重复行检查，报告声明“已降级为分类构成分析” |
| 报告生成报文件已存在 | 生成器默认不覆盖 | 重新生成加 <code>--force</code>；确认输出路径在工作区 |
| CSV 乱码 | 编码不对 | <code>--encoding gbk</code>（或 utf-8-sig）；脚本默认自动尝试 utf-8-sig→utf-8→gb18030 |
| 校验失败想重写整张 HTML | 错误通常是单点（一个 id、一个空 series、一处占位符） | 只修报错对应的 spec 数据/字段并重新生成；不要手改 HTML 的 <code>data-chart</code>/SVG/JSON 中的单一位置 |

## 交付前 6 问

1. INSPECT 跑过吗？load_spec 与表格读取对齐了吗？
2. 总聚合 spot check 过了吗（偏差 <0.1%）？每个图表数据点有非空值吗？
3. 每个数字能追到同一计算源吗？HTML KPI/图表数据表/正文/回复四处一致吗？
4. 洞察每条有数字事实 + 原因/待验证解释 + 具体行动吗？有无套话？
5. <code>html_report.py --validate-html</code> 与 <code>browser_check.py</code> 都 ok 了吗？自动初稿 warning 清了吗？
6. 交付回复含路径、核心数字、关键发现、数据说明与限制（采样/模拟数据/无法判断项）吗？

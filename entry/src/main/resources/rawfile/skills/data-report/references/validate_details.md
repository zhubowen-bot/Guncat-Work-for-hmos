# 校验与渲染就绪检查

## html_report.py --validate-html

<code>python3 .skills/data-report/scripts/html_report.py --validate-html outputs/report.html [--strict] [--output check.json]</code>

输出 JSON：ok、file、file_size_kb、validation{checks, errors, warnings}、human_summary；ok=false 退出码 1。8 项检查：

| check | 检查内容 | 失败时怎么修 |
|---|---|---|
| html | 以 &lt;!DOCTYPE html&gt; 开头、含 &lt;/html&gt;、UTF-8 charset、非空 title、&lt;main&gt; | 用生成器重新生成；手写 HTML 补齐骨架 |
| self_contained | 不得有外部 script/link/img/iframe/source/video/audio/embed/object 的 http(s) 或 // 引用；CSS url()/@import 不得引用外网；外链 a href 只给 warning | 删除 CDN/外链字体/外链图片；使用内联 SVG 与系统字体；重新生成 |
| inline_data | 必须存在 <code>&lt;script type="application/json" id="report-data"&gt;</code>，JSON 可解析、不含裸 NaN/Infinity、所有层为有限数 | 不要让 NaN/Inf 进 spec 数据；修正手改的 JSON；重新生成 |
| placeholders | 全文不得残留 <code>__XXX__</code>、美元花括号模板表达式、双花括号占位、可见文本 <code>{var}</code>、<code>None</code>、<code>NaN</code>/<code>Infinity</code>/<code>undefined</code> | 占位值用“—”；文案不要带模板花括号；重新生成 |
| svg | 每个内联 SVG 是合法 XML；有 data-chart、role="img"、合法 viewBox、非空 title/desc、空 text 节点、坐标属性为有限数字、非背景图元 ≥2 | 用生成器；缩短标题/类别数；不要手改 SVG |
| chart_binding | 卡片 data-chart-id 集合 == SVG data-chart 集合 == 内联 charts[].id 集合；卡片 id 不重复；line 的 x/series 非空、values 长度一致且非全空；bar 的 categories/values 非空等长；histogram 有效值 ≥2；类型 ∈ line/bar/histogram | 按报错 id 修 spec 对应图表数据；不要保留空图表占位 |
| dom_ids | 页面所有 id 唯一 | 不要手写重复 id；重新生成 |
| structure | summary/kpis/charts/insights/notes 五大区块齐全 | 用生成器；手写时补齐 |

<code>--strict</code> 会把 warnings 也计入 errors（如无图表、外链 a、自动初稿提示、结构缺失提示、文本越界 warning）。正式交付建议清掉可消除的 warning（自动初稿→补 spec insights；无图表→补数据或 histogram）。

## browser_check.py（离线渲染就绪静态检查）

<code>python3 .skills/data-report/scripts/browser_check.py outputs/report.html [--strict] [--output check.json]</code>

替代无头浏览器：设备无 GUI/浏览器/Playwright，本脚本不启动浏览器、不联网，基于 HTML/SVG 结构做可复现检查。输出：ok、mode="offline-static"、checks、issues、warnings、stats{charts, svgs, kpis, data_tables}、human_summary、notice。

| check | 内容 | 修复 |
|---|---|---|
| （继承 validate_html 全部 8 项） | 同上 | 同上 |
| content_sections | KPI 卡片 ≥3、图表卡片 ≥1、洞察条目 ≥1；无自动初稿提示（自动初稿给 warning） | 补 KPI/图/洞察；正式交付写 spec.insights |
| svg_text_fit | 估算每个 SVG &lt;text&gt; 的左右边界（CJK≈字号、ASCII≈0.56×字号、大写≈0.68×字号）与上下边界是否超出 viewBox；越界 >12px 记 issue，3–12px 记 warning | 缩短标题/图例/类别名；减少单图系列数/类别数（条形图最多 20 项、显示 8 字）；重新生成 |
| a11y_chart_tables | 每个 SVG 有 role="img" 与 aria-label；图表数据表 <code>&lt;details class="data-table"&gt;</code> 数量 ≥ 图表数 | 用生成器；手写时补数据表 |
| tag_balance | HTMLParser 检查开始/结束标签配对（允许 li/p/td/tr 等隐式关闭；html/body 未闭合报错） | 修手写 HTML 的未闭合标签；重新生成 |
| render_ready | 有 @media print、每个图表卡片有 figcaption、有关键数字表 &lt;table&gt;；不含外部 script src、外部 stylesheet、echarts.init、CDN 域名片段 | 用生成器；删除外部依赖片段 |

**局限**：不是真实浏览器截图/像素级渲染；不能检测字体回退后的实际换行、CSS 兼容性、SVG 渲染器差异。交付前尽可能在设备或桌面实际打开 HTML 目检一两次；无法目检时，静态检查通过可视为可交付的必要条件而非充分条件，并在交付说明里诚实标注已用静态检查。

## 常见失败与单点修复

| 错误片段 | 根因 | 修复 |
|---|---|---|
| <code>chart_binding: 图表卡片与 SVG 绑定不一致</code> / <code>内联数据 charts 与 SVG 绑定不一致</code> | data-chart-id、data-chart、charts[].id 不一致，或图表被渲染跳过 | 重新运行 build（生成器保证一致）；若手改 HTML，三处同步改 id |
| <code>chart_binding: series ... 的 data 为空</code> / <code>series 长度 N 与 x 长度 M 不一致</code> | spec 图表数据缺失或 x/values 写错 | 补齐/对齐 spec 数据；空数据改 histogram 或删该图；重新生成 |
| <code>placeholders: 可见文本出现 None</code> / <code>NaN</code> | spec 字符串或数值中带 None/NaN | 用数值计算前的清洗（coalesce）；文本缺失用“—”；NaN 不进 spec |
| <code>svg: 第 N 个 SVG 不是合法 XML</code> | 手改了 SVG 或标签未闭合 | 用生成器；不要手拼 SVG |
| <code>svg_text_fit: 文本超出 viewBox 超过 12px</code> | 长标题/长类别/系列过多 | 缩短图表标题/副标题、类别名（≤8 字）、最多 4 系列/12 类别；重新生成 |
| <code>self_contained: &lt;script&gt; 引用外部资源</code> | 模板里加了 CDN 或外链库 | 删除；本报告不需要任何 JS 库 |
| <code>file_too_large</code> | >200MB | 拆分或先抽样导出 CSV 再 --head |
| 校验器报错但 HTML 打不开 | 文件写入不完整/路径错 | 重新运行 build 并确认 --output 路径在工作区；不要手动截断 |

## 交付话术（assistant_message）

- 全中文、面向读者，不出现内部术语（raw_stats、kpis['x']、data_traps、spot check、fstring、chart_binding 等）。
- 必含：报告文件路径；一句话结论；3-5 个核心 KPI（与报告 KPI 卡片/数字表同值）；2-3 条关键洞察（事实+解释/待验证+行动）；数据说明（源文件、分析行数、时间范围、采样 if any、已处理的数据陷阱及影响）；限制（自动初稿/模拟数据/无法判断项/未验证项）。
- 示例：
  “报告已生成：outputs/report.html（离线可打开，纯内联图表与数据）。
  核心数字：2024 年 1-8 月销售额合计 26.95 万元；华东区占 39.9% 排名第一；订单量 2,248 单；毛利率均值 26.9%。
  关键发现：① 5 月销售额环比 +67.6%，且检测到离群值 4,796.23 元，需先核对大额订单/录入；② 品类高度集中，家电占 34.0%；③ …
  数据说明：已剔除合计行，按 2 级表头读取；原始数值中的“万元”、千分位与百分比已统一换算；金额为含税口径。
  下一步：核对 5 月尖峰对应订单与业务事件；补充渠道/成本字段后复核贡献。”
- 自检（内部）：回复中每个数字能在本次脚本输出/复核 print 中找到同值；grep 不到 = 重做；HTML 顶部、图表数据表、正文、回复四处同值。

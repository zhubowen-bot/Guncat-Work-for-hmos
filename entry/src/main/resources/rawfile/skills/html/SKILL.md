---
name: html
description: >-
  当用户要设计制作可直接在浏览器打开的单文件 HTML 页面、高端落地页、数据看板、信息图、交互原型或轻量网页工具时使用。覆盖视觉方向与信息架构、手写 HTML/CSS/JS、离线静态自检与浏览器验收清单；不处理前后端工程、数据库、账号系统、部署发布，也不假装能做浏览器截图验收。
metadata:
  guncat:
    title: 单页 HTML 设计
    category: design
    interactive: false
    resources:
      references/frontend-design.md: 视觉方向两遍法、字体/色彩/版式、防 AI slop 校准与设计写作
      references/landing-page.md: 高端落地页的 hero 模式、叙事结构、动效纪律、色彩约束、性能红线与检查表
      references/visual-techniques.md: 动效/滚动叙事/Canvas/WebGL/排印/材质/地图/音频/公式及各自 slop 红线
      references/3d-design.md: 3D 与 WebGL 的取舍、材质、光照、色彩管理、运镜、首帧降级与性能预算
      references/chart-atlas.md: 图表选型、扩展图表、红线、离线实现、数据叙事、看板排版与图表无障碍
      scripts/check_html.py: 离线静态自检（自包含/资源/无障碍/动效/僵尸按钮/内联 JS 语法，python3 ... --help）
      scripts/contrast_check.py: WCAG 2.x 对比度实测（正常文字/大字/UI 图形；批量 --pair）
      assets/starter-landing.html: 高端落地页起手模板（排版主导 hero、字重试排交互、响应式、reduced-motion；已过静态自检）
      assets/starter-dashboard.html: 数据看板起手模板（内联数据、手写 SVG 柱图、同源月度表、筛选与打印；已过静态自检）
---

# 单页 HTML 设计（落地页 / 看板 / 信息图 / 交互原型）

交付一个**可直接双击打开的单文件 HTML**：先定视觉方向与信息架构 → 手写 HTML/CSS/JS → 离线静态自检 → 交付并由用户在浏览器验收。产物是页面本身，不是源码讲解。

## 环境事实与边界（先读，别假装）

- **无浏览器自动化/截图/渲染验收、无生图/生视频、无外部安装**。可用的执行能力是 `shell`（mksh/toybox，含 `python3`、通常有 `node`）、`run_python`（CPython 3.12 + 常用库）、`write_file`/`edit`/`read_file`、联网搜索（服务端优先，`local_web_search`兜底）、`web_fetch`、`download_file`、`view_image`。**不要声称跑过浏览器、截过图或「已验证渲染效果」。**
- **无在线发布/托管**：只交付本地文件与路径，不承诺公网链接；不写发布、部署、CDN 上传流程。
- **单文件自包含**：一个 `.html` 到手即用。CSS 在 `<style>`、JS 在 `<script>`（普通脚本，不用 `type="module"`、不用 React/Vue/JSX/构建工具）；多视图用页内 hash 路由或区块切换。允许同目录相对 `assets/` 放图片/字体/视频等素材，但HTML本身不引外链 CSS/JS/字体/图片；**不依赖外部 CDN**。
- **数据必须真实可追溯**：用户给了源数据，每个数字从源数据算出（`run_python` 可算），图表/表格/文案一致；没有源数据时用示例数据要明示「示例数据」；不编造客户/评价/统计/奖项/价格。
- **适用范围**：官网/落地页/活动页、数据看板/可视化报告/信息图/长图、交互原型/高保真 UI 稿、轻量网页工具（计算器、对比器、随机分组、白板等）、SVG/Canvas 页、网页小游戏/3D 展示。**不做**：后端/数据库/账号登录/多人实时协作/支付/部署发布/数据持久化服务；要真实收集表单或登录的，说明边界并只做前端原型（演示提交明确标注未发送）。
- **素材来源**：① 用户提供的图片/Logo/内容优先，不擅改（需要透明底/裁切时保留原件备份）；② 联网搜索下载真实素材到 `assets/`，先 `view_image`核对内容/清晰度/水印/授权；③ 无合适素材时用排版/数据/几何/CSS/SVG/Canvas 构图，不拿低质占位图或手搓低多边形顶替真实人物/产品/场景。**不把过期外链、图床 URL 或 base64 塞满 HTML**；大图压到合理尺寸再放 `assets/`。
- **修改既有产物**：先读文件再改；大改前把当前版本复制到任务目录的 `_backup/`（如 `_backup/index-v1.html`，不随产物交付）。小改（文案/颜色/单 bug）直接改，不重推视觉方向。文件丢了如实说，不凭记忆重造。

## 工作流

### Step 0 — 建任务目录与素材清点

在工作区建语义化目录（如 `kiln-landing/`、`q3-dashboard/`），页面放其中，素材放 `assets/`（字体 `assets/fonts/`，视频 `assets/media/`）。迭代原任务进原目录，不另起。先列清：页面类型、受众、核心信息、必须包含的模块/规格、可用素材与数据、用户指定的品牌规范。信息不足以定方向时最多问 2–3 个关键问题；能推出方向就自己决定并在回复里说明假设。

### Step 1 — 定视觉方向与信息架构（写代码前）

按 `references/frontend-design.md` 的「两遍法」做一份简短设计计划：

1. **媒介**：先认这是什么——真网页（落地页/官网）还是信息图/看板/报告/原型/小工具？别默认套「顶部导航 + hero + 三卡片 + footer」的网页壳；看板/信息图/长图有各自的版式惯例。
2. **色彩**：4–6 个命名 hex + 角色（底/面/文字/强调/线/语义）；有品牌或既有 UI 就对齐它；从零起步从题材立方向；扩色用 oklch 派生；用 `scripts/contrast_check.py` 确认正文/按钮组合。
3. **字体**：1–2 个家族与角色、字号层级；**默认用系统字体栈（含 CJK 回退）**，有本地字体文件才 `@font-face` 相对路径；不把 Google Fonts 等外部 CDN 当唯一来源。
4. **版式**：一句话概念 + ASCII 线框；首屏/焦点区的签名元素；对齐、容器、密度、响应式折叠。
5. **原则与验收**：2–3 条只属于这个 brief 的取舍；硬性规格清单。
6. **对照 brief 复核**：若计划像「任何同类页面都能用」的默认组合（白底+紫蓝渐变+Inter+圆角卡片），改掉至少两处再开工。用户点名要某种长相/参考时以用户为准。

需要「像某品牌气质」时：可用 `design-system` 技能检索/生成 `DESIGN.md` 并按其 token 落地；本技能不重复内置品牌资产。只提取规则，不复制品牌 Logo/专有字体/原站素材。

### Step 2 — 手写 HTML（分批写，先骨架后细节）

- 先写结构与 `<style>` token/版式，再写交互脚本；单次写入长文件控制在 ~10k token 内，分批后向用户简短同步进度。可直接从模板起步改造：
  - `assets/starter-landing.html`：排版主导 hero、可变字重试排滑杆、样张切换、移动导航、复制邮箱/表单演示反馈、滚动揭示渐进增强、完整 reduced-motion 与响应式。
  - `assets/starter-dashboard.html`：同一数据源渲染手写 SVG 柱图 + 月度表、KPI、渠道构成条、渠道筛选、指标/时间范围切换、打印样式。
  - 使用模板前先 `extract_skill_assets('html')`，模板在 `.skills/html/assets/`；复制到任务目录后替换品牌名、文案、色板、数据，不要原样交付虚构品牌。
- **写代码硬规则**：
  - 语义 HTML5：`<header>`/`<nav>`/`<main>`/`<section>`/`<footer>`；单 `h1`、标题层级不跳级；每个区块有可读标题/aria-labelledby。
  - 响应式：`<meta name="viewport" content="width=device-width, initial-scale=1">`；移动优先或同等认真；用 `clamp()`、Grid/Flex、`min-width: 0`、`max-width: 100%`；在 360–430 / 768 / 1280–1440 宽度都不横向溢出（表格/代码块放进可滚动容器）；大字号不可原样压手机。
  - 动效：CSS 优先；每页 1–2 个锚点（如 hero 入场 + 一段揭示），微交互 ≤ 200ms、入场 ≤ 900ms；只动画 `transform`/`opacity`；内容默认可见（JS 渐进增强）；**必须**写 `@media (prefers-reduced-motion: reduce)` 呈现终态，JS 侧检测到 reduce 时不隐藏/不观察。
  - 交互：所有控件真实可用（切换/筛选/滑杆/展开/复制/表单反馈）；「视觉上像能点的」必须有 handler 或真实跳转——**禁止僵尸按钮**（`<button>` 无绑定、`<a href="#"`/`javascript:void(0)` 无行为、`<div onclick>` 不可聚焦）；宁愿去掉按钮。原生 `<button>`/`<a>`/`<input>` 优先；自定义控件补 `role`/`aria-*`/键盘；焦点可见 `:focus-visible`（不要 `outline: none` 无替代）；触控目标 ≥ 44×44px。
  - 表单：每个字段有 `<label for>` 或 aria-label；错误就地提示且颜色+文字双编码；无后端时拦截 submit 给明确反馈并标注演示边界（不假装发送成功）；不自动播放音频；聚光灯/视差/音乐可视化等 slop 默认不用。
  - 数据：内联进 JS（`file://` 下 `fetch`/XHR 读本地文件会被拒）；同源数据渲染所有视图；单位/口径/时间范围/来源/示例声明清楚。
  - 图标：内联 SVG（统一 `viewBox`/线宽/风格），不用 emoji 充当图标或装饰；配 `aria-hidden="true"`（装饰）或可读 label；favicon 内联 SVG data URI。
  - 性能：无外链阻塞资源；图片写 `width`/`height` 或 `aspect-ratio`，首屏主图 `fetchpriority="high"` 不懒加载，其余 `loading="lazy"`；内联 CSS+JS 克制；大列表分页/按需渲染；`will-change` 用完清；不用 `document.write`/`eval`；不用无限 `setInterval`。
  - 图片/视频：用 `object-fit: cover` 前确认主体不被裁掉；视频静音/不自动循环干扰、提供暂停/替代；无外链媒体 URL。
- 复杂主题按需读参考：高端落地页 → `landing-page.md`；动效/排印/材质/声音/地图/公式 → `visual-techniques.md`；图表/看板 → `chart-atlas.md`；3D → `3d-design.md`；视觉方向/防 slop/文案 → `frontend-design.md`。

### Step 3 — 离线自检（必跑，交付前一次、改动后再一次）

先 `extract_skill_assets('html')`（一次即可），再：

```bash
# 在工作区根目录运行（.skills/ 由 extract_skill_assets('html') 解压得到）：
python3 .skills/html/scripts/check_html.py <任务目录>/index.html --strict
# 对比度（正文/按钮/图表标签等所有文字组合）：
python3 .skills/html/scripts/contrast_check.py --pair "正文=#191713,#f3eee3" --pair "强调=#a83a1b,#f3eee3"
# 需要程序读结果：加 --json；跳过 JS 语法检查：--no-js-check
```

`check_html.py` 是**静态**检查，覆盖：doctype/lang/title/viewport/favicon；外链 CSS/JS、`@import`、远程 CSS url；相对资源是否存在；绝对路径；`img alt`/宽高；空/占位链接；重复 id；页内锚点；表单 label；重复/缺失标题；`<main>`；emoji；`target="_blank"` rel；疑似僵尸按钮；`prefers-reduced-motion`、`:focus-visible`、`@media`；CSS 花括号；内联 JS 用本机 `node`（`vm.Script` 仅编译、不执行、不落盘；无 node 则警告跳过）；`fetch/XHR`、外部 URL、`document.write`、`eval`；超大 base64/内联体积。退出码 0 通过 / 1 未通过（--strict 下警告也失败）/ 2 不可读。

**它代替不了浏览器验收**，以下必须由用户目检或明确列为未验证：真实渲染、字体加载与回退、动画观感/性能、键盘 Tab 顺序与焦点环、触控、移动端真机、颜色在真实屏幕上的观感、交互逻辑边界情况。静态通过后如实写「静态自检通过，渲染与交互待浏览器确认」，请用户打开文件验收。不要只凭静态通过就说「完美」「已测试所有浏览器」。

### Step 4 — 交付

- 用 `write_file` 写出最终 HTML（及必要 `assets/`）；如需交付说明可写一个简短 `README.md`（可选），但最终回复必须简短（**不超过约 300 字 / 8 行**）：产物路径、怎么打开、页面是什么/关键特性、示例数据或演示边界、未验证项。不要贴源码、不要长篇设计阐述。
- 明确告知依赖：纯单文件直接双击；若引用了同目录 `assets/`，提醒用户把 HTML 与 assets 一起保留/移动。若用了本地 HTTP 服务（仅当页面确需 fetch 数据/模块时；默认不设计成需要服务），说明启动方式与必要性。
- 交付后若用户要改：读原文件后直接改；大改先备份到 `_backup/`；改完重跑 `check_html.py` 与相关对比度；回复仍简短。
- 有 `select_artifacts(paths)` 时用于登记最终交付文件（只登记 .html 与必要 assets，不登记 `_backup/`）。

## 页面类型速查（先认媒介）

| 类型 | 核心 | 重点读 |
|---|---|---|
| 高端落地页 / 产品发布页 / 品牌展示 | 首屏 5 秒说清「是什么、为谁、为什么、下一步」；1 个主 CTA；叙事递进；签名元素 + 克制动效 | `landing-page.md` + `frontend-design.md` |
| 数据看板 / 经营复盘 / 监控页 | KPI 定方向→趋势→构成/渠道→明细→行动；图表同源数据；标题写结论；口径/来源/更新时间齐全；窄屏重排 | `chart-atlas.md` + `starter-dashboard.html` |
| 信息图 / 长图 / 可视化报告 | 一条阅读路径；大数字/对比/分解/注释；画幅与导出清晰度；不把看板竖排当信息图 | `chart-atlas.md` §6、`frontend-design.md` |
| 可交互原型 / 高保真 UI 稿 | 真实状态与切换；页面内多视图 hash/视图切换；所有入口真实；原型数据标注 | 本文件 + `visual-techniques.md` §3 |
| 轻工具（计算器/对比/分组/待办等） | 输入→计算→结果→重置/复制；边界校验、空态、错误态、键盘；数据不持久化要说明 | 本文件 + 原生 JS 状态管理 |
| 动画/3D/Canvas 场景/小游戏 | 先判是否值得；首帧、降级、性能预算、暂停/减少动效；音频必须手势触发 | `visual-techniques.md` + `3d-design.md` |

## 视觉与内容硬规则（最容易翻车处）

- **防 AI slop**：默认避开「白底/奶油底 + 紫蓝渐变 + Inter + 全站圆角卡片 + 同阴影 + 全大写 eyebrow + 每个区块淡入」的组合；不堆毛玻璃/发光描边/粒子网/无限漂浮/鼠标光晕/emoji；每个 brief 至少两处选择是这份内容特有的。spend boldness on one signature element（见 `frontend-design.md` §4）。
- **不乱编内容**：不编造数据、客户 Logo、用户评价、奖项、统计、「10x 提效」；示例数据明确标注；文案主动语态、具体、无空泛口号（「赋能未来」「重新定义」）；CTA 写清动作与结果；同一动作全程同名。
- **时间演进用时间轴**（不是 bullet 列表/纯段落）：grid 三列（时间/轴/内容），圆点用真元素放中列 `justify-self:center`、轴线用 calc 推，保证节点与轴 0px 对齐、文字不压线。
- **表格显式列宽**：多列表格 `table-layout: fixed` + 每列宽度合计 100%（`<colgroup>` 或 th 宽度）；数字右对齐、`tabular-nums`；窄屏放横向滚动容器；别让长中文被挤成一字一行。
- **卡片数量**：4 张排 2×2 或 1×4，别留 3+1；等权卡片不要 5+ 张排成 3+2；禁止大面积无信息留白、单侧堆积、上重下空/下重上轻（特殊构图除外）。
- **禁止僵尸按钮/占位链接**：见 Step 2；每个 hover/点击都有反馈或跳转；示例按钮如果只演示，明确 toast「演示」。
- **对比度实测**：正文 ≥ 4.5:1；大字（≥24px 常规/≥18.66px 粗体）与 UI 图形 ≥ 3:1；浅灰不能做正文/表单提示；颜色不是唯一编码（涨跌/状态配箭头+文字，见看板模板）。用 `contrast_check.py` 实测而非凭感觉。
- **无外部强依赖**：默认零外网请求；不引 Google Fonts/CDN 字体；不引用外链图片/脚本/样式；需要第三方库时先问是否真的必要，仅接受本地 vendored 文件或（用户明确允许联网时）固定版本 + 失败降级；`ECharts` 等默认主题/色轮必须重写。

## 参考文件导航

| 文件 | 何时读 |
|---|---|
| `references/frontend-design.md` | 每次开工前：视觉方向两遍法、色彩/字体/版式、防 slop 清单、设计中的写作、评审清单 |
| `references/landing-page.md` | 做落地页/官网/活动页/发布页：hero 五种模式、叙事结构、动效纪律、色彩约束、内容模块、移动端与性能、检查表 |
| `references/visual-techniques.md` | 做 hero 动效、滚动叙事、可交互解释、Canvas/WebGL、进阶排印、材质纹理、地图、音频、音画同步、公式时 |
| `references/3d-design.md` | 只要页面里出现 3D/WebGL：是否值得、材质、光照、色彩管理、运镜、反 3D slop、首帧/降级/性能预算 |
| `references/chart-atlas.md` | 只要出现图表/看板/信息图：选型表、扩展图、红线、手写 SVG/库选型、数据叙事、看板排版、图表无障碍清单 |
| `scripts/check_html.py` | 每次交付前/改动后静态自检；`--help` 看参数 |
| `scripts/contrast_check.py` | 设计色板后、写 CSS 前/后验证所有文字与背景组合；支持 `--large`/`--ui`/`--json` |
| `assets/starter-landing.html` | 需要高端落地页骨架时复制改造；学习 hero 编排/滑杆交互/渐进增强/reduced-motion 写法 |
| `assets/starter-dashboard.html` | 需要数据看板骨架时复制改造；学习手写 SVG 图表/同源数据表/筛选/打印样式 |

## 交付前自检清单

- [ ] 方向：一句话能说清视觉方向与签名元素；不是万能模板；符合用户品牌/硬性规格。
- [ ] 内容：文案具体、无占位/无编造；数据可追溯；示例数据已标注；CTA 与结果一致。
- [ ] 结构：单 h1、标题顺序、landmark、lang、title、viewport、favicon；无重复 id；锚点有效。
- [ ] 响应式：360 / 390 / 768 / 1440 宽不横向溢出、不重叠、不失衡；触控 ≥ 44px；表格/图表窄屏可读。
- [ ] 交互：按钮/链接/筛选/展开/滑杆/表单都有真实行为；键盘可达、focus-visible；无僵尸按钮；音频不自动播放。
- [ ] 动效：1–2 锚点、时长克制、只动 transform/opacity、内容默认可见、reduced-motion 终态完整。
- [ ] 无障碍：对比度实测；颜色非唯一编码；图片 alt；表单 label；SVG 装饰 aria-hidden/信息图有说明。
- [ ] 离线：`python3 .skills/html/scripts/check_html.py <file> --strict` 通过（记录 ERROR/WARN 清零或解释）；无外链强依赖、无缺失资源。
- [ ] 浏览器验收：已明确告知用户需在浏览器目检桌面/手机/键盘/reduced-motion；未验证项如实列出。
- [ ] 回复：简短 ≤ 约 300 字/8 行，含路径、打开方式、示例/边界/未验证项；不贴大段源码。

## 常见故障排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `check_html.py` 报 missing-asset | 相对路径写错、文件名大小写、素材未下载到 assets、HTML 与 assets 分开放 | 核对目录与实际文件名；统一用相对 HTML 的路径；保留 assets 同目录 |
| 报 external-resource / remote-css-url | 引了外链 CSS/JS/字体/图片、`@import`、CSS url(http) | 改为内联或下载到 assets；删外部依赖；字体用系统栈 |
| 报 js-syntax | 字符串引号/模板拼接/语法错误（`node --check` 可定位） | 按 node 报错修正；避免复杂模板拼接，分函数写 |
| 报僵尸按钮/占位链接 | 按钮无绑定、`href="#"` | 给真实 id/handler/跳转，或改成非交互文本；动态生成的 id 需在脚本中出现 |
| 真机/浏览器里文字溢出、错位 | 固定宽高/绝对定位/长词/表格列宽未设 | 流式网格、clamp、min-width:0、overflow-wrap、横向滚动容器；重测 360px |
| 字体/图标/图片 404 或离线裂图 | 外部 URL、路径大小写、base64 误用 | 本地 assets + 相对路径；图标内联 SVG；图片写 alt/尺寸 |
| 用户说页面「像模板/AI 味重」 | 默认色板/字体/卡片/动效惯性 | 回 `frontend-design.md` 两遍法，换 ≥2 个维度；收掉多余装饰；把大胆集中到一个签名元素 |
| 动画卡顿/白屏 | 库过大、动画属性多、内容藏在动画后、首屏大图未优化 | 原生 CSS/JS；transform/opacity；内容默认可见；图片压缩/尺寸；移除不必要库 |

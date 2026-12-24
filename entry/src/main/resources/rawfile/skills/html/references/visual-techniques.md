# 视觉技法：动效、Canvas/WebGL、排印、材质、地图、音频与公式

视觉方向由 `frontend-design.md` 决定；本文只回答「方向定了，怎么落地、哪里会翻车」。所有技法默认**原生、离线、可降级**：单文件 HTML 优先用 CSS/原生 JS/SVG/Canvas 实现；外部库不是首选，更不是唯一路径。

> 库使用总则：只有原生实现明显不划算（复杂 3D、力导向、图论布局、专业音频合成）才考虑库，并满足至少一条：① 用户提供了本地库文件，放 `assets/vendor/` 用相对路径引入；② 运行时确认可联网，且固定版本 + 完整性校验 + 加载失败时页面核心内容仍可用并给出静态替代。**禁止**把外部 CDN 作为页面成立的前提、禁止随机镜像/不明来源脚本、禁止为小动效引入整包框架。本环境默认离线，交付默认零外部请求。

## 1. 动效

**一个页面最多 1–2 个动效锚点**（如 hero 入场 + 一段滚动揭示），其余保持静止或至多 200ms hover。不要给每个元素都套 fade-in-up。

选型（从轻到重）：

- **CSS transition / keyframes + IntersectionObserver**：任何页面的默认，零依赖。内容默认可见；JS 可用时再启用位移揭示（渐进增强），避免 JS 失败导致白屏。
- **View Transitions API**：多视图/hash 路由切换的原生过渡（`document.startViewTransition()`），不支持时退化为直接切换；不要依赖它承载信息。
- **Web Animations API**：`element.animate()` 精确控制播放/暂停/反转/进度。
- **GSAP + ScrollTrigger**、**anime.js**、**Lottie**：仅当需要时间线/pin/scrub/复杂 stagger/SVG draw/AE 导出动画，且能以本地文件引入；单页静态内容一般用不上。

编排：

- 入场总时长 ≤ 900ms；缓动 `cubic-bezier(0.22, 1, 0.36, 1)` 或 expo.out；stagger 步长 40–80ms，> 100ms 拖沓。
- 动效要有信息/状态意义：接近、展开、对准、完成、选中、分离——不是让若干 transform 各自永动。匀速自转/无限漂浮是「没有状态」的默认值。
- 页面首次打开 1 秒内核心信息应可见；不把 H1/CTA 藏到 1.5s 后才出现；关键内容不依赖动画结束才可读。
- **`prefers-reduced-motion: reduce` 时**：动画/过渡/视差/自动播放全部关闭，直接呈现终态；`animation-duration: .001ms` + JS 侧跳过观察器/不启隐藏状态；不能把内容留在 `opacity: 0`。
- 只动画 `transform`/`opacity`（必要时 `filter`）；不动画 layout 属性；`will-change` 仅动画期间使用并清理；不在后台标签页持续 rAF。

slop 红线：全站 `data-aos="fade-up"`；hero 飘粒子；数字从 0 滚动（除非页面就在讲一次增长）；企业/数据内容用弹跳/翻牌；typewriter 打字机（除非主题是终端/写作/AI）；1 秒以上的加载动画挡在内容前；每个 hover 都放大旋转。

## 2. 滚动叙事（scrollytelling）

滚动本身是叙事节奏时用：长文数据报道、教学解释、按步骤揭开推演。

- **CSS 原生**：`position: sticky` 固定主图，文字流从旁边过；`IntersectionObserver` 切步；CSS `scroll-timeline`/`view-timeline` 只作渐进增强（Chrome/Edge 115+），不支持时页面正常阅读。
- **轻库**：Scrollama（4KB）适合段落进入/离开触发；GSAP ScrollTrigger 适合 pin、scrub 数值、复杂时间线。需要本地文件引入；不为了 scrub 引入 100KB+。
- 编排：一屏一个论点；主图 pin 住时文字列每步只改一个变量；数据切换用 250–450ms 插值，不硬切；末态必须能独立成立；移动端与 reduced-motion 退化为顺序图文（不要强行 sticky）。
- 不劫持滚轮、不横向锁屏、不无限 pin；滚动条可见；提供跳到底部/章节的可达方式；键盘/读屏用户能按 DOM 顺序读到全部内容。

## 3. 可交互解释（explorable explanation）

读者拖滑块/换参数/点图例，立刻看到结果变化。适合教学、论文概念、产品原理、数据工具。

- 用原生 `<input type="range">`/`<input type="number">`/`<select>`/`<button>`，不自造滑块；原生控件键盘可达、有语义；加 `<label>` 与 `aria-label`、`output`。
- 每次变化 ≤ 16ms 内给出反馈；高频输入用 `requestAnimationFrame` throttle；同步图表/数值/说明文字（同一个状态源）。
- 双向绑定：拉滑块图变，点图上某点/切换样例时控件也回填。
- 一次只给 1–2 个参数；默认值要能直接展示核心结论；提供重置/预设样例。
- 无 JS 或阅读器模式下保留静态默认结果与数据说明（可放 `<noscript>`与表格）。

## 4. Canvas / WebGL / 生成式

签名元素本身是视觉/交互瞬间、纯 CSS/SVG 撑不起来时用。**具象画面（人物/产品/场景）走真实图片**；抽象、氛围、可交互 demo 才走 Canvas/WebGL；数据可视化除非第三轴真的承载变量，否则 2D。

- **原生 Canvas 2D**：波纹、噪点、时钟、小游戏、100 行内的粒子/几何/图表；体积最小，优先。
- **原生 WebGL / shader**：明确要做后处理、噪声材质、生成式图形时；超出简单场景改 three.js 等库。
- **three.js**（约 150KB+）：3D 场景/光影/材质；用 `OrbitControls` 让用户拖动比自动旋转更有记忆点（细节见 `3d-design.md`）。
- **p5.js**：生成艺术、Perlin 噪声、流场；**matter.js**：2D 物理、可拖拽实验；**PixiJS**：大量 2D 精灵。
- 性能：像素比上限 2（移动端更低）；限制粒子数/绘制调用；离屏 canvas 缓存静态层；页面不可见（`visibilitychange`）时暂停 rAF；resize 去抖；只在必要时重绘。
- 降级：`<canvas>` 挂载失败或 reduced-motion 时渲染一帧静态图/提供 SVG 或文字替代；不要让空白 canvas 成为唯一内容；给 `role="img"` + `aria-label` 或旁路文字说明。首屏 canvas 在 load 前至少画出首帧；首屏外再懒加载。
- 红线：粒子网背景（点线连接）、无意义旋转 3D 球、全屏鼠标跟随光晕、彩虹色板、为炫技的滚动旋转；这些是「生成感」高频来源。

## 5. 进阶排印

- **Variable fonts**：`font-variation-settings: "wght" 850, "wdth" 60`（注意与 `font-weight` 的优先级/回退；用 `@supports (font-variation-settings: normal)` 包裹）；本地字体才可靠；只有一个静态字重时用 `font-weight`。
- **`background-clip: text` + 渐变/图片**：`color: transparent; -webkit-background-clip: text; background-clip: text;`；用于一个词的 hero 大标题或一个数字，通篇滥用即 slop；必须提供足够对比度（渐变文字容易低于 4.5:1，优先只用于大字/装饰）。
- **描边字**：`-webkit-text-stroke: 1.5px var(--ink); color: transparent`；做超大背景字/标本，配 `aria-hidden="true"`，不用于需要阅读的正文。
- **SVG `<textPath>`**：字沿曲线/圆形路径，徽章/圆形标语；SVG 内文字在窄屏缩放要测；路径文本不用于长正文。
- **SVG filter**：`feTurbulence` + `feDisplacementMap` 做有机噪点/扭曲；控制强度和范围，避免影响文字可读性；注意不同浏览器渲染差异；不拿滤镜做长文正文。
- **`writing-mode: vertical-rl`**：中文/日文竖排、编辑设计；容器定高、标点与拉丁混排要手测；不适合大段移动端正文。
- **OpenType features**：`font-feature-settings: "tnum"`（表格/价格/统计必开）、`"onum"`（旧式数字）、`"ss01"`、`"dlig"`；仅在字体支持时生效——不要依赖它承载语义。
- **`text-wrap: balance`**（标题）/ `pretty`（段落）；`hyphens: auto` + `lang` 用于英文窄栏；中文用 `word-break: normal`/`overflow-wrap: anywhere` 防长串溢出。
- 红线：全站一个默认无衬线撑所有层级；展示字用俗套衬线 + 陶土色（除非 brief 就是这方向且做得有辨识度）；所有小标题全大写 + 大字距；数据表不开 tnum；标题手写 `<br>` 导致移动端断行难看（用 balance/语义断行 + 移动端覆盖）。

## 6. 材质/纹理层

扁平白底 + 卡片 + 圆角是 AI 设计的舒适区；加一层与题材相符的材质拉开距离，但**纹理服务内容**，不是滤镜大礼包。

- **Grain/噪点**：SVG `feTurbulence` 生成 `data:image/svg+xml` 或 CSS 背景 + `mix-blend-mode: overlay`，`opacity: .03–.08`，`pointer-events: none`；注意别盖在需要清晰阅读的小字上（用 `z-index: -1` 或只铺背景层）。
- **Duotone**：图片 + `filter: grayscale(1) contrast(1.1)`，再以品牌色 `mix-blend-mode: multiply`/`screen` 叠层；或 SVG `feColorMatrix`。适合编辑/文化/活动视觉。
- **Halftone/网点**：CSS `radial-gradient` 圆点阵列 + `background-size`，或 SVG 滤镜；复古印刷/漫画/报纸调性；不要铺满正文背景。
- **纸/网格/点阵底纹**：`repeating-linear-gradient` / `radial-gradient` 一行 CSS 出方格纸、点阵、绘图纸；极低对比（≤ 4% 墨色）。
- **`mask-image`**：用渐变/图片裁形；注意 Safari 的 `-webkit-mask-image`；遮罩边缘不要切掉文字。
- **`mix-blend-mode` / `backdrop-filter`**：叠色/透背景模糊；毛玻璃已是 slop 高发区，除非品牌/内容需要（如摄影上叠导航），默认不用。
- **`conic-gradient`**：圆盘、饼状装饰、高光；数据比例的圆环优先 SVG/真实图表，不要用 conic 装饰冒充数据。
- 红线：玻璃拟态卡片 + 发光描边 + neumorphism 凸起 + 通篇紫蓝渐变 + 鼠标光晕跟随——这些一起出现时几乎必是 AI 模板。

## 7. 地图 / 地理可视化

「发生在哪里」的叙事：迁徙、贸易、气候、物流、门店分布、历史路线。先判断：读者要**读取位置/密度**（信息型）还是只需要**地理氛围**（装饰型）。

- **信息型**：交互地图用 Leaflet（约 40KB）或 MapLibre GL（矢量瓦片/3D，约 200KB+）；静态/少量数据用 D3-geo + 本地 GeoJSON/TopoJSON 自己投点/填色；> 1 万点用 Deck.gl 或聚合；点少时直接用内联 SVG + 简化 GeoJSON 最轻。
- **瓦片与网络**：本环境离线优先——能用内联 SVG/本地 GeoJSON 就不要在线瓦片；必须在线时用 OpenStreetMap 标准瓦片（写 `© OpenStreetMap contributors`）或 CartoDB Positron/Dark Matter（数据可视化底图），并保证瓦片失败时地图容器有底色/本地 fallback（列表/表格）。不要把需要私有 key 的地图服务或以营销为导向的默认底图当数据底图。
- **投影**：全球专题图不用 Mercator（高纬面积严重失真），用 Robinson/Natural Earth/Winkel Tripel；区域地图 Mercator/Albers 均可；等距/工程图才用正交/等距。
- **颜色**：choropleth 用感知均匀色板（viridis/cividis/magma）或单色深浅；发散数据用 RdBu 类双色；**禁 rainbow/jet**；地图本身去饱和，让数据层成为焦点；分级断点按分位数/自然断点，不随意等距。
- 红线：世界地图 Mercator 当全球广告；满屏默认蓝色 marker 大头针；3D 倾斜/旋转只为炫技；无 attribution；地区边界与名称错误（务必核对数据源与用词）。

## 8. Web Audio / 声音

仅当题材本身与声音相关（乐器、音乐、声学、播客、可听化教学、氛围沉浸）时才加入；多数页面不需要声音。加一段可 hover/点击试听的短音可以成为记忆点，但必须用户手势触发。

- **原生 Web Audio**：`AudioContext` + `OscillatorNode`/`GainNode`/`AnalyserNode`，单音/简单音效/频谱几十行即可；**Tone.js**（约 180KB）做音乐、节奏、采样器与音序；**Howler.js**（约 10KB）只播已有音频文件；**Meyda** 做音频特征提取。
- 音频文件放 `assets/`，格式 mp3/ogg/opus 至少一种通用格式，给 `<audio controls>`或自绘按钮；解码失败提示替代。
- **交互硬线**：必须用户手势后播放（`AudioContext.resume()`/`play()` 在 click/tap 中）；禁止加载即自动播放；右上角或播放器内明显静音/暂停入口（`role="switch"`/`aria-pressed`、键盘可达）；默认音量 0.3–0.5；单音 attack/release ≥ 5ms 防爆音；移动端默认不加音频；离开页面/切后台停止。
- iOS 侧边静音键会静音程序化音频：播放 500ms 后用 `AnalyserNode` 采样检测全 0，若是 iOS 在播放器旁给一行灰色小字提示（不用弹窗/大警告/emoji），并保留视觉替代。
- 红线：音频驱动的屏保/跳舞背景；每个 hover 都发音；找不到 mute；自动播放；用 `setTimeout` 排音效（与音频时钟不同源，必漂）。

## 9. 动画 + 声音协同（仅音频主题）

带旁白的分幕、可交互乐器 hero、节奏叙事：视觉与声音必须共享一条时间线。

- **主时钟用 `audioContext.currentTime`**（硬件时钟，不漂移）；每帧 rAF 读音频时间反推动画状态；不要用视觉时间 seek 音频。
- 三种模式选一种：音频驱动动画（旁白/音乐/频谱 → 视觉分幕）；动画驱动音频（语义关键点触发音效，不是每个 hover）；共享时间线（Tone.Transport + 动画时间轴同 BPM 派生，不用 setTimeout 排音效）。
- 首次交互门槛：显式「点击开始/开启声音」入口；点击前可静音播放视觉；点击后 resume。
- reduced-motion 时视觉与声音双通道都停（或降级为可读的静态分幕 + 无自动声音）；mute 状态存 `localStorage` 可选；淡出用 gain 线性斜坡不硬切。
- 红线：音画偏差 ≥ 200ms（专业门槛 40ms）；音乐可视化屏保；找不到不看即走的 mute。

## 10. 数学 / 公式排版

物理、工程、经济、金融、统计、机器学习、化学式：不用截图代替公式，不用 Unicode 上标硬拼复杂公式。

- 简单公式（一两个、无复杂分式）可用 HTML/CSS（`<sup>`/`<sub>`、`<var>`）或内联 SVG；复杂公式用 **KaTeX**（~60KB，静态渲染、覆盖 99% 常见公式）或 MathJax（化学 mhchem、复杂交换图/张量）；库必须本地可用；无库时降级为清晰的文本/LaTeX 源码 + 说明，不假装渲染成功。
- 排版：inline 公式 baseline 对齐；展示公式居中或按栏对齐、被引用的公式带编号；变量斜体、常量/单位正体（`\mathrm{d}x`）；多行推导用 `aligned` 对齐等号；公式与图/正文符号一致（不要一处 `\alpha` 一处 `a`）。
- 长公式允许横向滚动（包在可滚动容器）或拆行，不撑破移动端；`aria-label` 或旁路文本给出公式含义；读屏用户不能只拿到一串乱码。
- 红线：公式截图；Unicode 伪装复杂公式；公式字体与正文割裂；KaTeX 默认 1em 在正文偏大（可用 .95em）。

## 11. 无障碍与性能底线（全部技法适用）

- **动效**：`prefers-reduced-motion: reduce` 时禁用所有位移/循环/自动播放，内容直接可读；配合音频时音频也停自动播放。
- **焦点**：`:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }`；不要 `outline: none` 又不给替代；焦点环与背景 ≥ 3:1；自定义控件（tabs/accordion/modal/dropdown）用原生元素优先，否则补 `role`/`aria-*`/键盘（Tab、Enter/Space、Esc、方向键）。
- **对比度**：正文 ≥ 4.5:1（`scripts/contrast_check.py` 实测）；大字/图形 ≥ 3:1；placeholder 不是 label；禁用态仍要能辨认。
- **触控与响应式**：可点目标 ≥ 44×44px；hover-only 的信息在触屏和键盘上也可达；360px 不横向溢出。
- **语义**：`lang`、`<main>`、标题层级顺序、`alt`、表单 label、`aria-live` 只用于需要播报的状态（不要整页 live）。
- **性能**：首屏关键 CSS 内联；无外链阻塞资源；图片写尺寸、首屏图不懒加载；JS 内联体积克制；长列表/大量 DOM 用分页/按需渲染；`will-change` 不滥用；后台标签页暂停 rAF/定时器；`content-visibility: auto` 可用于长页下方区块（测一下滚动锚点）。
- **离线**：`file://` 下不能 `fetch` 本地 JSON/CSV（CORS 拒绝）；固定数据内联进 JS 或由用户通过 `<input type="file">`选择读取；外部字体/图片/脚本/瓦片全部按「离线会失效」设计 fallback。

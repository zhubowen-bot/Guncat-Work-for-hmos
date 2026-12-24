---
name: scientific-visualization
description: >-
  当用户要用 Matplotlib 绘制论文、报告或投稿用的出版级科学图表，或需要选图型、多面板排版、误差与缺失数据表达、色板与色盲可访问性检查、期刊尺寸与导出规划、图像元数据校验时使用。
  覆盖 PNG/PDF/SVG/TIFF 导出、中文标签与可复现 provenance；不用于交互式网页图表、Excel 业务看板或数据报告排版。
metadata:
  guncat:
    title: 科研图表与出版级可视化
    category: data
    interactive: false
    resources:
      references/publication_guidelines.md: 科学诚信、欺骗性编码、不确定性/缺失、无障碍、排版与输出审查原则
      references/color_palettes.md: 色板语义、Okabe-Ito/Tol 精确色值、WCAG 对比度与灰度筛查、冗余编码、色彩管理
      references/journal_requirements.md: 2026-07-23 访问的 Nature/Science/Cell/PLOS/Elsevier/IEEE/BMC/ACS 期刊图件快照与适用边界
      references/matplotlib_examples.md: 本环境可运行的 Matplotlib 模式（中文样式、误差、缺失、对数轴、热图、多面板、保存与检查）
      references/sources.md: 官方来源 URL、版本与环境快照
      scripts/_common.py: 公共安全助手（输入/输出路径校验、原子写入、JSON 输出、数值参数）
      scripts/style_presets.py: 样式/色板预设（--list/--show/--write/--font-status），自动注册中文字体
      scripts/palette_audit.py: 色板 WCAG sRGB 对比度与 CIE L* 灰度分离启发式审计
      scripts/figure_export.py: 显式原子导出 PNG/PDF/SVG/EPS/TIFF 等，带保存设置、provenance 与 manifest
      scripts/image_metadata.py: 检查 PNG/TIFF/JPEG/SVG/PDF/EPS 的尺寸、DPI、alpha、字体嵌入等元数据并筛查约束
      scripts/export_plan.py: 按有日期的期刊档案生成导出计划，并可选筛查已导出文件
      scripts/style_preview.py: 生成多面板风格预览（中文标签、色板审计、PNG/SVG/PDF）
      assets/color_palettes.py: 可导入色板值（Okabe-Ito/Wong、Paul Tol 系列、连续/发散 colormap 候选、荧光/DNA 配色）
      assets/publisher_profiles.json: 有日期、机器可读的出版社规划快照（不是合规规则）
      assets/publication.mplstyle: 通用印刷起点样式（中文字体栈 + Okabe-Ito 5 色）
      assets/nature.mplstyle: Nature 旗舰刊视觉起点样式（不构成合规预设）
      assets/presentation.mplstyle: 投影/海报大字号起点样式
---
# scientific-visualization：出版级 Matplotlib 科学图表

先保证**科学意义不被图形扭曲**，再谈美观。把“通用原则”和“有日期的出版社规则”分开；保留原始数据与变换记录；用冗余编码承载颜色；交付前检查**实际导出的文件**而不是相信绘图默认值。

## 本环境与边界

- 设备内原生 CPython 3.12 已内置 **matplotlib 3.9.2 / numpy / Pillow / pypdf**，**没有 seaborn / plotly / kaleido / 交互式 GUI**；本技能全部脚本与示例只用 Matplotlib + 标准库 + Pillow/pypdf，不联网、不执行外部 CLI。主机（Python 3.13 + matplotlib 3.10.8 + Pillow 12.1 + pypdf 6.15）已实测导出 PNG/PDF/SVG。**不要写 seaborn/plotly 代码**；需要统计式误差带/回归/注释时用 numpy/scipy（设备内置）自行计算后交给 Matplotlib。
- 中文默认可用：首次进入样式时 <code>style_presets.ensure_cjk_font()</code> 自动注册 **Source Han Sans SC（思源黑体）**——优先设备运行时 <code>guncat_fonts</code>（Python 启动时已在 stdlib/fonts 注册），其次环境变量 <code>GUNCAT_CJK_FONT</code>、仓库 <code>entry/src/main/resources/rawfile/python/fonts/SourceHanSansSC-Regular.otf</code>、系统 CJK 字体（Noto Sans CJK/微软雅黑/黑体/苹方/文泉驿）。<code>style_presets.py --font-status</code> 可查看注册状态；<code>font.sans-serif</code> 已内置中文优先字体栈；<code>axes.unicode_minus=False</code> 避免负号缺字。西文/符号自动回退 Arial/DejaVu Sans。
- 适用：论文/报告/海报用的静态科学图（折线、散点、柱、箱线、热图、多面板、误差带、缺失数据、图像拼版与导出前审查）。不适用：交互式网页图表；业务 KPI 报告（→ data-report）；Excel 图表（→ xlsx）；SVG 图标/插画（→ svg）。

## 不可协商的护栏

- **绝不为了图形好看而修改、隐藏、编造或选择性增强数据**。保留原始表/图像、排除记录、缺失值编码、分析代码、归一化、分箱、平滑、图像调整和随机种子。
- **不臆造期刊要求**。先确定目标期刊、文章类型、图件类型与投稿阶段，再核对**当前官方页面**（可联网搜索：服务端优先，本机 <code>local_web_search</code> 兜底；用 <code>web_fetch</code> 打开官方指南）。内置 publisher_profiles 是 2026-07-23 的规划快照，仅用于计划与机械筛查，不是投稿合规判定。
- 不宣称“色板/DPI/格式/自动报告让图变得可访问或符合期刊要求”。不静默连接缺失观测、不压制不利数据点、不把上采样当作增加细节、不通过调轴/双轴夸大结论。
- 交互与静态产物分开；交互 hover 不能替代标签、alt 文本、键盘可访问、数据表或静态回退（本环境只产出静态图）。
- 图像类：仅做整图一致的亮度/对比/色彩调整并披露；不选择性擦除/克隆/增强；保留背景与非特异信号；拼接/裁剪/省略泳道需标注；保留原图与处理步骤；不调用生成式 AI 修改科研图像数据。

## 工作流

### 1. 定义证据与目的地

记录：受众与媒介（manuscript/web/slide/poster/supplement）；确切期刊、文章类型、投稿阶段、最终宽度；变量语义、单位、样本/重复结构、缺失/删失编码；估计量与不确定性定义；变换（过滤、聚合、归一化、平滑、分箱、图像处理）；源数据路径/标识与输出溯源。要求未知时先出**通用临时图**并标明“出版社选择待核验”。

### 2. 选择诚实的编码

优先使用共同尺度上的位置编码。写代码前检查：

- **柱/面积**通常包含零基线（长度/面积从基线量起）；若用非零参考点，明确标出且不暗示绝对量级。**点/线**可用非零轴限，但要给足上下文、披露截断，不为了放大微小差异而选轴限。
- **不确定性**：命名 SD / SE / 95% CI / 百分位区间 / bootstrap CI / 后验区间；给出 n 与重复单位；不要机械加误差棒；显著性星号不是不确定性，若加必须报告检验与多重比较处理。
- **原始观测**：可行时展示原始点，jitter 不能让类别/数值变得含糊。**缺失**：区分缺失、零、低于检测限、删失、排除；用断点（NaN 断开）或明确插值/模型样式，不静默跨缺口连线。
- **面积/体积**：面积表示量级时按面积缩放而不是半径/直径；避免装饰性 3D 与透视变形。
- **对数轴**：标注底数与变换；声明 0/负值处理策略，不静默丢弃；等距代表比值而非差值；零附近有符号数据考虑 <code>SymLogNorm</code>/对称对数轴并披露线性区；围绕有意义中心的不等范围用 <code>TwoSlopeNorm</code>。
- **分箱/平滑**：记录边界、闭开约定、带宽/窗口、方法与敏感性；不制造观测点之间的“已观测”假象。**归一化**：写公式与参考（人均、占基线百分比、z-score、library-size、min-max）；比较面板用同一归一化与色限（除非明确说明差异）。发散色图只在中心有科学含义时用，并配正确 norm 与单位色条。
- **双 y 轴**：优先对齐面板或归一化/共同单位显示；确需双轴时说明共享 x 域的合理性、分别直接标注轴与系列、不要只靠同色对应、轴限不要为了制造相关性而调、提供底层数据。

### 3. 把可访问性设计进去

- 颜色 + 标记形状 / 线型 / 填充纹理 / 直接标注 / 面板分隔，至少一个非颜色线索。
- 按数据语义选色板：定性（无序类别）、顺序（有序量级，单调感知亮度）、发散（有意义中点）、循环（周期变量）。避免彩虹色图当通用有序尺度。
- 审计前景/背景对比：WCAG 2.2 对 Web 内容是规范参考（普通文本 4.5:1、大文本 3:1、理解所需的图形对象 3:1、颜色不是唯一手段），但它是 Web 标准而非期刊印刷规范；适用性看渲染场景。灰度查看/CIE L* 分离只是启发式，不是完整色觉或印刷测试。
- 缺失与越界值使用显式颜色（<code>cmap.with_extremes(bad=..., under=..., over=...)</code>）并在图例/色条标注；别让缺失变默认最低端颜色。
- Web 交付另配：简洁 alt（图型、变量、主要模式、重要例外）、复杂图长描述/邻近叙述、可访问的数据表/下载、键盘可操作交互、静态回退。

### 4. 用受限样式实现（Matplotlib OO API）

<pre>import matplotlib.pyplot as plt
from style_presets import style_context

with style_context("default", palette_name="okabe_ito_on_white"):
    fig, ax = plt.subplots(figsize=(89 / 25.4, 60 / 25.4), layout="constrained")
    ax.plot(x, y, marker="o", linestyle="-", label="观测值")
    ax.set(xlabel="时间（小时）", ylabel="响应（单位）")
    ax.legend()
    report = export_figure(fig, "outputs/figure1", formats=["pdf", "png"], dpi=300,
                           bbox_inches=None, provenance={...}, write_manifest=True)
    plt.close(fig)
</pre>

- **中文字体在绘制/保存时解析**：整张图的创建、绘制与 <code>export_figure</code> 都应在同一个 <code>with style_context(...)</code> 块内（或先调用 <code>apply_publication_style(...)</code> 设置全局样式）；否则保存时字体回退为 DejaVu Sans，中文变方块。脚本示例见 <code>scripts/style_preview.py</code> 与 <code>figure_export.py --demo</code>。
- <code>layout="constrained"</code> 支持色条、嵌套 GridSpec、subfigures、subplot_mosaic；**不要**再调用 <code>tight_layout()</code>（会关闭 constrained layout）。精确物理尺寸时不要用 <code>bbox_inches="tight"</code>，除非故意改变页面尺寸。
- 样式预设只是视觉起点：<code>default</code>、<code>nature</code>、<code>science</code>、<code>cell</code>、<code>minimal</code>、<code>presentation</code>；色板见 <code>palette_audit.py --list-palettes</code>（okabe_ito_on_white 五色对比度适合白底；okabe_ito/wong/tol_bright/tol_high_contrast/tol_vibrant/tol_muted/tol_medium_contrast 等）。<code>tol_pale/tol_dark</code> 仅用于文本背景/前景，不用于多系列线条/地图。
- 需要 <code>plt.style.use</code> 或导入 <code>assets/*.mplstyle</code> 时，中文字体需先经 <code>ensure_cjk_font()</code> 注册（设备上导入 matplotlib 时 guncat_fonts 已做）；mplstyle 已内置中文字体栈。mplstyle 十六进制颜色不带 #（# 是注释）。
- 常用：<code>TwoSlopeNorm</code>、<code>CenteredNorm</code>、<code>LogNorm</code>、<code>SymLogNorm</code>、<code>BoundaryNorm</code>；<code>mpl.colormaps["RdBu_r"].with_extremes(bad="#777777")</code>；<code>fig.colorbar(image, ax=ax, label="变化（单位）")</code>；面板标签 <code>ax.text(-0.12, 1.06, "A", transform=ax.transAxes, fontweight="bold", va="top")</code>。
- 密集散点可 <code>rasterized=True</code> 以控制 PDF/SVG 体积，DPR 仍控制嵌入栅格；文本/坐标轴保持矢量。可运行模板见 <code>references/matplotlib_examples.md</code>。

### 5. 显式导出并记录溯源

优先用 <code>figure_export.export_figure</code>（脚本/库均可）：

<pre>from figure_export import export_figure
report = export_figure(
    fig, "outputs/figure1", formats=["pdf", "png"], dpi=600,
    bbox_inches=None,                    # 保留图页面物理尺寸
    provenance={"raw_data": "data/source.csv", "transformations": ["预声明 QC 过滤", "组均值"],
                "uncertainty": "95% bootstrap CI; seed 20260723", "missing_data": "retained as gaps"},
    write_manifest=True,
)
</pre>

- 导出器：拒绝隐式覆盖（<code>overwrite=False</code> 默认）、同目录临时文件原子替换、保留页面尺寸、DPR 传给矢量后端以控制嵌入栅格、TIFF 用 LZW、可选 PDF/PS Type 42 字体；支持 pdf/svg/eps/ps/png/tiff/jpeg/webp（jpg/tif 别名）。
- 字体可编辑性：PDF/PS Type 42 嵌入 TrueType 字体；<code>svg.fonttype="none"</code> 保留可编辑/可搜索文本但不嵌入字体（外观取决于查看器字体）；<code>svg.fonttype="path"</code> 保留字形外观但丢失可编辑/可搜索文本。默认 <code>font_mode="truetype"</code>；若目标期刊要求转曲/不可编辑用 <code>paths</code>；若当前 rc 已设好字体用 <code>current</code>。
- 默认使用不透明显式背景（白色）；除非确实需要透明，否则 <code>transparent=True</code> 可能与未知背景混合改变对比度。需要精确像素：<code>pixels = final width (inches) × target ppi</code>；仅改 DPI 元数据不会增加细节；上采样不是分辨率。JPEG 是有损格式，不适合线稿/文字；TIFF/PNG 无损。SVG 独立于分辨率（嵌入栅格除外）。
- 导出器不验证科学内容或期刊接收；manifest 只是你提供的溯源，不能确认其完整性。

### 6. 检查、比较与复核

1. <code>python3 .skills/scientific-visualization/scripts/image_metadata.py outputs/figure1.pdf</code>：页面尺寸、DPI/有效 DPI、模式、alpha、ICC、压缩、首页 PDF 字体资源（仅首页，不检查矢量容器里每个嵌入栅格）。
2. <code>python3 .skills/scientific-visualization/scripts/image_metadata.py outputs/figure1.png --format png --mode RGBA --min-dpi 300 --target-width-mm 89 --alpha-policy allow</code>：有效 DPI 按最终宽度换算；检查失败项。
3. <code>python3 .skills/scientific-visualization/scripts/palette_audit.py --palette okabe_ito_on_white --background FFFFFF --role graphical</code>：对比度审查与灰度 ΔL* 启发式；<code>--fail-on background|grayscale|any</code> 可让审查项变为退出码 1。
4. <code>python3 .skills/scientific-visualization/scripts/export_plan.py --publisher nature --figure-type combination --width single --phase final [--input outputs/figure1.pdf]</code>：按快照生成导出计划；加 <code>--input</code> 机械筛查格式/有效 DPI/宽度/高度/大小/颜色模式/透明；结论不是合规。
5. 在最终尺寸的论文/网页/投影语境下**目视查看导出文件**（<code>view_image</code> 或设备打开）：字体、嵌入栅格、裁切、图例、比例尺、图像完整性、图注、alt 文本、源数据；按 <code>references/publication_guidelines.md</code> 的最终科学审查清单逐条过。**重新检查目标期刊当前官方页面**后再上传/提交。

## 脚本速查（先 <code>extract_skill_assets("scientific-visualization")</code> → <code>.skills/scientific-visualization/scripts/</code>，不确定先 <code>--help</code>）

| 命令 | 用途 |
|---|---|
| <code>python3 .skills/scientific-visualization/scripts/style_presets.py --list</code> | 列出样式与色板（含精确色值） |
| <code>... style_presets.py --show nature --palette okabe_ito_on_white</code> | 输出某样式 rcParams JSON（不导入 matplotlib） |
| <code>... style_presets.py --write default assets/my.mplstyle</code> | 写出可解析 mplstyle（默认拒绝覆盖，<code>--force</code> 覆盖） |
| <code>... style_presets.py --font-status</code> | 检测中文字体注册状态（registered/family/path/method/missing_glyph_risk） |
| <code>... palette_audit.py --palette okabe_ito_on_white --background FFFFFF --role graphical</code> | 色板对比度 + 灰度审查（<code>--color HEX</code> 可重复自定义；<code>--list-palettes</code>） |
| <code>... figure_export.py --demo outputs/figure1 --formats png,pdf,svg --manifest</code> | 确定性冒烟：中文标签 sin/cos 图，导出多格式并写 manifest；<code>--style</code>/<code>--palette</code>/<code>--dpi</code>/<code>--font-mode</code>/<code>--force</code> |
| <code>... export_plan.py --list</code> | 列出有日期的出版社档案与来源（nature/science/cell/plos/elsevier/ieee/bmc/acs） |
| <code>... export_plan.py --publisher plos --figure-type combination --width text-column --phase post-provisional-accept</code> | 生成导出计划（含 formats/raster_dpi/颜色/大小限制/来源 URL/notes） |
| <code>... export_plan.py ... --input outputs/figure1.tiff</code> | 对已导出文件按计划筛查；fail 退出码 1 |
| <code>... image_metadata.py outputs/figure1.png --format png --mode RGBA --min-dpi 300 --target-width-mm 89 --alpha-policy forbid</code> | 栅格元数据检查与约束筛查；支持 SVG/PDF/EPS/PS；<code>--output</code> 写 JSON |
| <code>... style_preview.py --output outputs/style-preview --style default --palette okabe_ito_on_white --formats png,svg --manifest</code> | 生成 2×2 多面板风格预览（中文标签、含缺失灰格与原始点+中位数） |

所有脚本：确定性、不联网、限制输入大小（200MB）、拒绝符号链接输入/目标、默认拒绝覆盖已有输出（<code>--force</code> 显式覆盖）、输出 UTF-8 JSON、错误退出码 2 并给可读消息。导入库用法：把 <code>.skills/scientific-visualization/scripts</code> 加入 <code>sys.path</code> 后 <code>from style_presets import style_context</code> / <code>from figure_export import export_figure</code> / <code>from palette_audit import audit_palette</code> / <code>from image_metadata import inspect_file, screen_metadata</code> / <code>from export_plan import build_plan, validate_against_plan</code>；<code>assets/color_palettes.py</code> 可用 <code>importlib.util.spec_from_file_location</code> 加载（或 <code>sys.path</code> 加入 assets 后 <code>from color_palettes import OKABE_ITO_ON_WHITE, TOL_BRIGHT, PALETTES, get_palette</code>）。

## 期刊尺寸与导出策略

- 先用 <code>export_plan.py --publisher ... --figure-type ... --width ... --phase ...</code> 得到规划快照，注明 profile 访问日期与 scope；核对目标期刊当前官方说明后，把 <code>--figure-type</code>/<code>--width</code>/<code>--phase</code> 对齐实际要求。
- 常用宽度（mm，快照）：Nature 89/120–136/183；Science 57/121/184；Cell 85/114/174；PLOS 66.8–190.5（text-column 132）；Elsevier 90/140/190；IEEE 88.9/182；BMC 85/170。**不要把 Nature 旗舰规则套到 Nature Communications/Scientific Reports 等**；不要把 Elsevier 通用默认当所有子刊硬限；Science 初始稿与修回稿规则不同。
- 导出后：<code>image_metadata.py</code> 检查实际文件 → <code>export_plan.py --input</code> 机械筛查（若适用）→ 目视/图注/源数据/alt 审查 → 上传前再核对一次官方页面。
- 常见非普遍规则：“JPEG 从不被接受”“所有线稿必须 1000/1200 dpi”“所有期刊要求灰度兼容”“所有图必须 RGB”“所有图都要误差棒/显著性星号”“DPI/宽度匹配=合规”——都不是跨出版社定律，按实际期刊/阶段核对（详见 <code>references/journal_requirements.md</code>）。

## 最终审查清单

- [ ] 原始数据/图像与变换代码保留；排除、分箱、归一化、随机种子记录在案。
- [ ] 缺失/删失/越界值显式；未被静默连线、填零或当作最低颜色。
- [ ] 基线、轴限、对数/对称对数轴、截断、面积/体积/颜色归一化诚实且已披露。
- [ ] 颜色冗余（标记/线型/纹理/直接标注）；在最终尺寸与背景下审查过对比度/灰度。
- [ ] 误差棒/带命名了区间类型并给出 n 与重复单位；没有把显著性星号当不确定性。
- [ ] Web/交互交付有 alt/长描述/数据表/静态回退（本环境只出静态图时，在交付说明给 alt 文本与底层数据路径）。
- [ ] 导出后检查了物理尺寸、像素/有效 DPI、格式、字体嵌入/可编辑性、透明度、文件大小；PNG/PDF/SVG（需要时 TIFF）实际生成并打开查看。
- [ ] 中文字体正常显示（无 Glyph missing 警告/方块）；标题、坐标轴、图例、色条标签含单位。
- [ ] 目标期刊/文章类型/阶段已按当前官方页面核对；没有把快照或自动检查表述为“合规/可访问性认证”。
- [ ] 图注/alt 文本与图一致，说明了 n、误差定义、缺失处理、缩写与重要例外。

## 参考文件导航

- <code>references/publication_guidelines.md</code>：证据分层、科学诚信、避免视觉欺骗（基线/不确定性/缺失/面积/对数/分箱/归一化/双轴/图像通道）、编码与无障碍、排版、矢量/栅格输出、最终审查。
- <code>references/color_palettes.md</code>：色板按数据语义选择、Okabe-Ito/Wong 与 Paul Tol 精确取值与最大类别数、ColorBrewer、感知均匀连续色图、WCAG 对比与灰度启发式、冗余编码、缺失/越界颜色、色彩管理、审查清单。
- <code>references/journal_requirements.md</code>：Nature/Science/Cell/PLOS/Elsevier/IEEE/BMC/ACS 有日期的官方页面快照、适用范围、常见非普遍规则、投稿阶段工作流。
- <code>references/matplotlib_examples.md</code>：可直接在本环境运行的 Matplotlib 模板（中文样式、原始点+均值±SEM、缺口、对数轴、TwoSlopeNorm 热图、多面板、选择性栅格化、导出与元数据检查、常见图型如箱线/直方/误差带）。
- <code>references/sources.md</code>：官方 URL、访问日期、环境版本与参考依据（WCAG、ColorBrewer、Paul Tol、Wong、Matplotlib 文档、出版社页面）。

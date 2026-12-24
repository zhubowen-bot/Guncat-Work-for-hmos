# 来源、版本与环境快照

本技能参考并改写自 doubao/scientific-visualization（K-Dense Scientific Agent Skills 风格），按 Guncat 设备能力做了删减与适配：**只保留 Matplotlib + Pillow + pypdf + 标准库**，移除 seaborn/plotly/kaleido 依赖与 uv 安装命令，新增中文字体自动注册、可运行中文示例与离线 CLI 实测。资料访问日期：2026-07-23（另有标注除外）；提交前请核对最新官方页面。

## 环境快照（实测）

| 组件 | 设备（随包 CPython 3.12） | 主机实测（本仓库开发机） | 用途 |
|---|---|---|---|
| matplotlib | 3.9.2 | 3.10.8 | 绘图与 PDF/PNG/SVG/TIFF 导出 |
| numpy | 内置 | 2.4.1 | 数值计算 |
| Pillow | 内置 | 12.1.0 | PNG/TIFF/JPEG/WebP 元数据与保存（TIFF LZW） |
| pypdf | 内置 | 6.15.0 | PDF 页面尺寸与首页字体资源检查 |
| 中文字体 | Source Han Sans SC（`rawfile/python/fonts/SourceHanSansSC-Regular.otf`，经 `guncat_fonts` 注册） | 系统 CJK 字体（本机实测注册 Noto Sans SC/微软雅黑） | 默认中文标签；`style_presets.ensure_cjk_font()` 自动查找 |
| seaborn / plotly / kaleido | 无 | 无 | 不需要；脚本与示例不引用 |

本机实测命令与结果（2026-12-24）：
- `figure_export.py --demo ... --formats png,pdf,svg --manifest` → 退出 0；PNG 1050×750（300 dpi，约 88.9mm 宽）；PDF 88.9×63.5mm、首页字体 1 个且已嵌入；SVG 含中文文本节点；stderr 0 行（无缺字警告）。
- `style_preview.py --output ... --style default --palette okabe_ito_on_white --formats png,svg --manifest` → 退出 0，无 Glyph missing 警告。
- `image_metadata.py` 对 PNG/PDF/SVG 检查通过；`palette_audit.py --palette okabe_ito_on_white` 背景对比审查 0 项、灰度启发式 4/10 对需 review；`export_plan.py --publisher nature --figure-type combination --width single --phase final` 输出 89mm/PDF/EPS/AI/PS；对导出 PDF `--input` 筛查 fail=0。

## Matplotlib

- [MPL-SAVE] `matplotlib.figure.Figure.savefig` 文档 — 格式推断、dpi、metadata、bbox_inches、transparent、Pillow kwargs：https://matplotlib.org/stable/api/_as_gen/matplotlib.figure.Figure.savefig.html
- [MPL-STYLE] Customizing Matplotlib with style sheets and rcParams（rc_context、mplstyle、pdf/ps/svg fonttype）：https://matplotlib.org/stable/users/explain/customizing.html
- [MPL-LAYOUT] Constrained layout guide（`layout="constrained"`、colorbars、subfigures、与 tight_layout 冲突）：https://matplotlib.org/stable/users/explain/axes/constrainedlayout_guide.html
- [MPL-GRIDSPEC] `matplotlib.gridspec`：https://matplotlib.org/stable/api/gridspec_api.html
- [MPL-NORM] Colormap normalization（Normalize、LogNorm、CenteredNorm、SymLogNorm、PowerNorm、BoundaryNorm、TwoSlopeNorm）：https://matplotlib.org/stable/users/explain/colors/colormapnorms.html
- [MPL-CMAP] Choosing colormaps（数据类别与感知亮度）：https://matplotlib.org/stable/users/explain/colors/colormaps.html
- [MPL-BACKENDS] Backends（交互式 vs 硬拷贝渲染器）：https://matplotlib.org/stable/users/explain/figure/backends.html
- [MPL-TEXT] Text properties and layout（font.family、font.sans-serif 回退、fonttype）：https://matplotlib.org/stable/users/explain/text/text_properties.html

## 无障碍与颜色

- [WCAG22] Web Content Accessibility Guidelines (WCAG) 2.2（W3C Recommendation；SC 1.1.1、1.4.1、1.4.3、1.4.5、1.4.11）：https://www.w3.org/TR/WCAG22/
- [WCAG-NONTEXT] Understanding SC 1.4.11: Non-text Contrast（图表/图形示例；非规范性解释）：https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html
- [WCAG-COLOR] Understanding SC 1.4.1: Use of Color：https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html
- [COLORBREWER] ColorBrewer 2.0（Cynthia Brewer 等；色盲/打印/复印过滤与分类数）：https://colorbrewer2.org/
- [TOL] Paul Tol, “Colour Schemes”（SRON/EPS/TN/09-002, issue 3.2, 2021-08-18）：https://sronpersonalpages.nl/~pault/data/colourschemes.pdf
- [TOL-HOME] Paul Tol’s Notes（2026-07 迁移后的正式站点）：https://sronpersonalpages.nl/~pault/
- [WONG] Bang Wong, “Color blindness”, Nature Methods 8, 441 (2011)：https://www.nature.com/articles/nmeth.1618
- 说明：WCAG 对比公式对 sRGB 值精确；是否适用取决于着色对象与场景（Web 内容规范，不是期刊印刷标准）。`palette_audit.py` 的 CIE L* 灰度 ΔL*≥10 是筛选启发式，不是标准，也不模拟所有色觉缺陷/打印/观看条件。

## 期刊/出版社官方页面（访问日期 2026-07-23）

- [NATURE-FINAL] `Nature` final submission：https://www.nature.com/nature/for-authors/final-submission
- [NATURE-FIG] `Nature` research figure specifications：https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications
- [SCIENCE-INITIAL] `Science` instructions for preparing the initial manuscript：https://www.science.org/content/page/instructions-preparing-initial-manuscript
- [SCIENCE-REVISED] `Science` instructions for preparing the revised manuscript：https://www.science.org/content/page/instructions-preparing-revised-manuscript
- [CELL-FIG] Cell Press figure guidelines：https://www.cell.com/information-for-authors/figure-guidelines
- [PLOS-FIG] PLOS Computational Biology figures：https://journals.plos.org/ploscompbiol/s/figures
- [ELSEVIER-FORMAT] Elsevier artwork formats checklist：https://www.elsevier.com/about/policies-and-standards/author/artwork-and-media-instructions/artwork-formats-checklist
- [ELSEVIER-SIZE] Elsevier artwork sizing：https://www.elsevier.com/about/policies-and-standards/author/artwork-and-media-instructions/artwork-sizing
- [IEEE-SIZE] IEEE Resolution and Size（页面修改 2025-02-25）：https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/create-graphics-for-your-article/resolution-and-size/
- [BMC-BIOINFO] BMC Bioinformatics preparing your manuscript：https://bmcbioinformatics.biomedcentral.com/submission-guidelines/preparing-your-manuscript
- [ACS-GRAPHICS] ACS Preparing Manuscript Graphics：https://pubs.acs.org/page/4authors/submission/graphics_prep.html

以上规则为有日期的规划快照（机器可读子集见 `assets/publisher_profiles.json`），不构成合规证明；期刊、文章类型、图件类型与投稿阶段的变化以当前官方页面为准。

## 工具库

- [PIL-PYPI] Pillow：https://pypi.org/project/Pillow/
- [PYPDF-PYPI] pypdf：https://pypi.org/project/pypdf/
- [MPL-PYPI] matplotlib：https://pypi.org/project/matplotlib/

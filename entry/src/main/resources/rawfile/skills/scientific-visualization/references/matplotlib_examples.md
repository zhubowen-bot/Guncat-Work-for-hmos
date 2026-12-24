# Matplotlib 可运行示例（Guncat 环境）

本文件所有示例只用 Matplotlib + numpy（设备内置；无 seaborn/plotly）。脚本目录先加入 `sys.path`：`extract_skill_assets("scientific-visualization")` 后，在工作区 `run_python` 中：

```python
import sys
sys.path.insert(0, ".skills/scientific-visualization/scripts")
import matplotlib
matplotlib.use("Agg")  # 无 GUI 环境
import matplotlib.pyplot as plt
from style_presets import style_context, ensure_cjk_font
from figure_export import export_figure
```

## 1. 受限样式 + 精确物理尺寸 + 中文

```python
import numpy as np

with style_context("default", palette_name="okabe_ito_on_white"):
    fig, ax = plt.subplots(figsize=(89 / 25.4, 60 / 25.4), layout="constrained")  # 89mm 单栏
    x = np.linspace(0, 6, 31)
    ax.plot(x, np.sin(x), marker="o", linestyle="-", markevery=5, label="观测值")
    ax.plot(x, np.cos(x), marker="s", linestyle="--", markevery=5, label="对照值")
    ax.axhline(0, color="0.4", linewidth=0.7)
    ax.set(xlabel="时间（小时）", ylabel="响应（任意单位）")
    ax.legend(ncols=2)
    report = export_figure(fig, "outputs/figure1", formats=["pdf", "png"], dpi=600,
                           bbox_inches=None, provenance={"raw_data": "synthetic", "transformations": ["none"]},
                           write_manifest=True)
    plt.close(fig)
```
- **必须在 `with style_context(...)` 内完成绘制与 `export_figure`**：中文字体族在保存时解析，退出上下文再保存会回退 DejaVu Sans → 方块。若必须先建图后保存，改用 `apply_publication_style(...)` 设置全局样式。
- `layout="constrained"` 后不要再 `tight_layout()`。要精确 89mm 页面就不要 `bbox_inches="tight"`。
- 需要 `plt.style.use`/`assets/*.mplstyle` 时，先 `ensure_cjk_font()` 注册字体（设备上 `import matplotlib` 时 guncat_fonts 已做）。

## 2. 原始观测 + 均值 ± SEM（明确误差定义）

```python
rng = np.random.default_rng(20260723)
groups = {"对照组": rng.normal(0.0, 1.0, 24), "处理组": rng.normal(0.7, 1.1, 24)}

with style_context("default", palette_name="okabe_ito_on_white"):
    fig, ax = plt.subplots(figsize=(3.5, 2.8), layout="constrained")
    for pos, (label, values) in enumerate(groups.items()):
        jitter = rng.uniform(-0.08, 0.08, len(values))
        ax.scatter(pos + jitter, values, alpha=0.65, label=label, s=18)
        mean = values.mean()
        sem = values.std(ddof=1) / np.sqrt(len(values))
        ax.errorbar(pos, mean, yerr=sem, color="black", capsize=3, linewidth=1.2)
    ax.set(xticks=range(len(groups)), xticklabels=list(groups), ylabel="响应（单位）")
    export_figure(fig, "outputs/group_mean", formats=["png", "svg"], dpi=300, bbox_inches=None)
```
- 图注写清“点 = 单个独立观测（n=24/组）；误差棒 = 均值 ± 1 SEM”；若观测不独立（技术重复/聚类/配对），改用匹配设计的误差与区间（配对差值、混合模型/聚类稳健 SE）。
- 无 seaborn 的 `errorbar=("ci", 95)` 等价写法：用 numpy 做 bootstrap（固定种子）算 2.5/97.5 百分位，再 `ax.fill_between(x, lo, hi, alpha=0.2)` 或 `errorbar(yerr=[mean-lo, hi-mean])`。

## 3. 缺失数据：缺口不连线

```python
time = np.arange(8)
signal = np.array([1.0, 1.4, np.nan, np.nan, 2.1, 2.0, 2.4, 2.7])
with style_context("default"):
    fig, ax = plt.subplots(figsize=(3.5, 2.5), layout="constrained")
    ax.plot(time, signal, marker="o", label="观测值")          # NaN 自动断开
    ax.scatter([2, 3], [0.9, 0.9], marker="x", color="0.35", label="缺失")
    ax.set(xlabel="时间（天）", ylabel="信号（单位）")
    ax.legend()
```
- 若必须展示模型估计的缺失段：单独画模型曲线 + 区间并标注“模型估计，非观测”，不把模型点伪装成观测。
- 零、低于检测限、删失、排除要分别编码并在图例/图注说明，不要一律 NaN 或 0。

## 4. 对数轴与零/负值策略

```python
conc = np.array([0.1, 1.0, 10.0, 100.0])
response = np.array([0.4, 0.9, 2.1, 4.3])
with style_context("default"):
    fig, ax = plt.subplots(layout="constrained")
    ax.plot(conc, response, marker="o")
    ax.set_xscale("log", base=10)
    ax.set(xlabel="浓度（µM，log10 轴）", ylabel="响应（单位）")
```
- 对数轴要求正数：零/负值不能静默丢弃。声明测量域策略（如“低于定量下限 0.1 µM 的样本以左向箭头标出，不参与对数回归”）或改用对称对数轴/线性轴。有符号数据跨越多个量级用 `SymLogNorm`/`symlog` 并写明线性区阈值。

## 5. 中心化热图 + 缺失灰格 + 单位色条

```python
import matplotlib as mpl
values = np.array([[-2.0, -0.5, 0.1], [-1.1, np.nan, 1.8], [-0.2, 0.7, 3.0]])
with style_context("default"):
    fig, ax = plt.subplots(figsize=(3.3, 2.6), layout="constrained")
    norm = mpl.colors.TwoSlopeNorm(vmin=-2, vcenter=0, vmax=3)
    cmap = mpl.colormaps["RdBu_r"].with_extremes(bad="#777777", under="#222222", over="#FDE725")
    image = ax.imshow(values, norm=norm, cmap=cmap, interpolation="nearest", aspect="auto")
    cb = fig.colorbar(image, ax=ax)
    cb.set_label("相对基线变化（单位）")
    ax.set(xlabel="样本", ylabel="特征", title="灰色 = 缺失")
    export_figure(fig, "outputs/heatmap", formats=["png", "svg"], dpi=300)
```
- 归一化必须匹配科学含义：`TwoSlopeNorm`（围绕有意义中心两侧不同斜率）、`CenteredNorm`（对称中心）、`LogNorm`（严格为正的量级）、`BoundaryNorm`（有意义的分类）、`Normalize`（线性）；不要用 `TwoSlopeNorm` 只为让图配色“居中”。
- `interpolation="nearest"` 保留像素/格点真实边界；平滑插值会制造不存在的中间值（如确需插值须声明）。比较面板使用相同 vmin/vmax 与色图，除非明确披露差异。

## 6. 多面板（constrained + subfigures + 共享轴 + 面板标签）

```python
with style_context("default"):
    fig = plt.figure(figsize=(7.0, 4.0), layout="constrained")
    subs = fig.subfigures(1, 2, width_ratios=[2, 1])
    left = subs[0].subplots(2, 1, sharex=True)
    right = subs[1].subplots()
    for label, ax in zip("ABC", [*left, right]):
        ax.text(-0.12, 1.05, label, transform=ax.transAxes, fontweight="bold", va="top", fontsize=10)
        ax.plot([0, 1, 2], [1, 3, 2], marker="o")
    export_figure(fig, "outputs/panels", formats=["pdf", "png"], dpi=600)
```
- 面板标签统一位置（如左上外侧）、字号一致、加粗直立小写/大写按期刊要求；共享同一量纲的比较面板用相同 y 限；不同量纲用对齐面板或明确拆开，不靠双轴硬叠。
- `GridSpec`/`subgridspec`/`subplot_mosaic` 均与 constrained layout 兼容。

## 7. 选择性栅格化（控体积不牺牲文字）

```python
fig, ax = plt.subplots(layout="constrained")
ax.scatter(rng.normal(size=20000), rng.normal(size=20000), s=2, alpha=0.25, rasterized=True)
ax.set(xlabel="预测变量（单位）", ylabel="结局（单位）")
with style_context("default"):
    export_figure(fig, "outputs/dense", formats=["pdf", "png"], dpi=600,
                  provenance={"raw_data": "dense.csv", "transformations": ["none"], "uncertainty": "none displayed", "missing_data": "none"})
```
- DPI 同时作用于 PNG 与 PDF 里的栅格化 artist；坐标轴/文字仍是矢量。`rasterized=True` 只在 PDF/SVG/EPS 等矢量后端有意义，PNG 输出无影响。

## 8. 其他常用图型（按问题选图，不炫技）

| 目的 | 图型 | 要点 |
|---|---|---|
| 分布比较 | 箱线 + 原始点 / 小提琴 + 点 / 直方图（共享 bins） | 箱体说明中位数/四分位；小提琴密度估计需要足够样本；n 小（<10）时点图+中位数更诚实 |
| 时间序列不确定性 | 折线 + `fill_between(x, lo, hi, alpha=.2)` 或 `errorbar` | 说明区间类型（bootstrap/CI/SD）、n、种子；缺测断开 |
| 分类效应量 | 点估计 + 95% CI（forest 风格） | 参考线（0 或 1）必须标出；x 轴可为 log（OR/HR） |
| 配对数据 | 连线图（前后连线，细灰线+均值粗线） | 展示个体变化而非只画两根柱；标注配对单位 n |
| 残差/诊断 | 残差 vs 拟合 + 零线；QQ 图 | 不要把诊断图当结果图堆进主文；放补充材料 |

```python
# 箱线 + 原始点示例
with style_context("default", palette_name="okabe_ito_on_white"):
    fig, ax = plt.subplots(figsize=(3.4, 2.8), layout="constrained")
    data = [rng.normal(0, 1, 30), rng.normal(0.6, 1.2, 28), rng.normal(-0.3, 0.8, 32)]
    bp = ax.boxplot(data, widths=0.5, patch_artist=True, showfliers=False,
                    medianprops={"color": "black"}, whiskerprops={"color": "0.3"}, capprops={"color": "0.3"})
    for patch, color in zip(bp["boxes"], ["#0072B2", "#D55E00", "#009E73"]):
        patch.set_facecolor(color); patch.set_alpha(0.35); patch.set_edgecolor("black")
    for i, values in enumerate(data, 1):
        ax.scatter(i + rng.uniform(-0.08, 0.08, len(values)), values, s=12, color="#0f172a", alpha=0.55, zorder=3)
    ax.set(xticks=[1, 2, 3], xticklabels=["对照", "低剂量", "高剂量"], ylabel="响应（单位）")
    export_figure(fig, "outputs/box", formats=["png", "svg"], dpi=300)
```

## 9. 导出后检查（命令行）

```bash
S=.skills/scientific-visualization/scripts
python3 $S/image_metadata.py outputs/figure1.png --format png --mode RGBA --min-dpi 300 --target-width-mm 89 --alpha-policy forbid
python3 $S/image_metadata.py outputs/figure1.pdf
python3 $S/image_metadata.py outputs/figure1.svg
python3 $S/palette_audit.py --palette okabe_ito_on_white --background FFFFFF --role graphical
python3 $S/export_plan.py --publisher nature --figure-type combination --width single --phase final --input outputs/figure1.pdf
```
- PNG 的 `--target-width-mm` 用最终排版宽度计算**有效 DPI**；仅改元数据 DPI 不增加细节。`--alpha-policy forbid` 要求不透明（投稿常需白底）；`allow` 不限制。
- PDF 检查只覆盖第一页字体资源；不能证明嵌入栅格的有效 DPI，也不替代目视检查。
- `export_plan --input` 对矢量容器只判断格式/页面宽度/高度/大小等可读属性，raster_dpi 对矢量返回 unknown，不臆测嵌入栅格。

## 10. 字体与透明检查

- Matplotlib 默认 PDF/PS 用 Type 3、SVG 文字转路径；本技能预设用 PDF/PS Type 42（嵌入 TrueType）与 `svg.fonttype="none"`（文字保留为文本）。用 `image_metadata.py outputs/figure.pdf` 查看字体资源/是否嵌入；SVG 文本不嵌入字体，外观取决于查看器字体——便携优先时用 `font_mode="paths"`（或 `svg.fonttype="path"`）并保留可编辑源文件。
- 含中文的 OTF/CFF 字体若不支持 Type 42，导出可能失败或回退；可先试默认 `truetype`，失败时用 `font_mode="paths"` 或换 TrueType 字体（本环境默认已验证可导出 PNG/PDF/SVG）。
- 默认白色不透明背景；`transparent=True` 会让 axes/fig patch 透明，与未知背景混合会改变对比度，除非投稿要求透明否则不要用。透明栅格用 `image_metadata.py --alpha-policy forbid/require` 检查。
- 打印色彩：sRGB 工作流；保留科研栅格的 ICC；需要 CMYK 时按期刊/印刷流程在转换后检查对比度与可读性，不改原始强度数据仅为配色。

## 11. 常见错误

| 现象 | 原因 | 修复 |
|---|---|---|
| 中文显示为方块/缺字警告 | 保存时不在 style_context 内，或未注册 CJK 字体 | 绘制+导出都包在 `with style_context(...)`；或先 `apply_publication_style(...)`；`style_presets.py --font-status` 检查 |
| 保存后页面尺寸变了 | `bbox_inches="tight"` 或全局 `savefig.bbox` | 不要 tight；export_figure 默认 `bbox_inches=None` 并在导出时覆盖全局 savefig.bbox |
| 导出报 refusing to overwrite | 目标已存在 | 传 `overwrite=True` / CLI `--force`，或换文件名 |
| PDF 里文字不能编辑/搜索 | `font_mode="paths"` 或 `svg.fonttype="path"` | 需要可编辑时用 `font_mode="truetype"`（PDF/PS Type 42），SVG 用默认 none；检查是否支持该字体格式 |
| PNG 有效 DPI 不合格 | 像素不足或宽度过大 | 调整 figsize/DPI（像素 = 最终宽 inches × 目标 ppi）；不要靠上采样或仅改 DPI 标签 |
| 色板审查报 review | 浅色（黄/浅蓝）在白底对比不足，或灰度 ΔL* 小 | 对白底线条用 `okabe_ito_on_white`/`tol_high_contrast`；增加 marker/线型/直接标注；浅色仅用于填充/背景并加深描边 |
| 图例/标签被裁切 | constrained 未启用、bbox tight 被强制、长标签 | `layout="constrained"`；缩短标签或换行；导出后目视 `view_image` 检查 |
| 误差棒含义不清 | 未写 SD/SE/CI、未给 n | 图注明确误差定义、n、重复单位、种子；正文方法一致 |
| 导出 PDF 异常大 | 大量原始散点矢量或高清嵌入位图 | 对密集散点 `rasterized=True`（DPI 控质量）；压缩嵌入位图；不要盲目提高 DPI |

# 出版图件原则（Publication Figure Principles）

原则复核日期 2026-07-23。这些是通用科学传播原则，不是出版社硬性要求；有日期的规则见 `journal_requirements.md`，来源见 `sources.md`。

> Guncat 环境适配：本技能只使用 Matplotlib（设备 matplotlib 3.9.2 + numpy + Pillow + pypdf，无 seaborn/plotly/交互式 GUI）。下文保留通用原则；示例与脚本均以 Matplotlib 实现。

## Preserve evidence before styling

Keep three layers separate:

1. **Raw/source data**: immutable originals, acquisition metadata, exclusions, and missing-value codes.
2. **Transformation record**: executable code or a machine-readable log of filtering, normalization, aggregation, statistical estimation, image processing, and random seeds.
3. **Presentation output**: the figure and an export manifest recording dimensions, format, package versions, and source references.

Do not overwrite raw images or tabular data. Keep native-resolution images. Upsampling changes pixel count, not information; PLOS, Science, Nature, Cell Press, Elsevier, and IEEE explicitly warn against treating it as improved quality [PLOS-FIG] [SCIENCE-REVISED] [NATURE-FINAL] [CELL-FIG] [ELSEVIER-SIZE] [IEEE-SIZE].

For experimental/observational images:

- Apply necessary brightness, contrast, and color adjustments consistently to the whole image unless a disclosed scientific method requires otherwise.
- Never selectively erase, obscure, clone, or enhance features.
- Preserve background and nonspecific signal.
- Mark and explain splices, omitted lanes, composites, or stitched fields.
- Retain originals and the exact processing steps. Some publishers request originals during review or production [CELL-FIG] [PLOS-FIG].

The bundled exporter can write a provenance manifest, but it cannot confirm that supplied provenance is complete.

## Avoid visual deception

### Baselines and context

- **Bars and filled areas encode length/area from a baseline**: normally show the zero baseline. If a nonzero reference is scientifically meaningful, make that reference explicit and avoid implying absolute magnitude.
- **Points and lines encode position**: a nonzero axis limit can be valid, but show enough context, disclose breaks, and avoid choosing limits solely to magnify a small effect.
- Use common limits for panels intended for direct comparison. If limits differ, make the difference unmistakable.
- Do not extend axes far beyond observed data merely to suppress visible variation; Science explicitly advises that scales not extend beyond plotted data [SCIENCE-INITIAL].

### Uncertainty and raw observations

- Do not add error bars mechanically. Show uncertainty when an estimate is displayed, and show spread when the distribution is the question.
- Name the interval precisely: SD, SE, percentile interval, parametric CI, bootstrap CI, posterior interval, or another definition.
- State sample size, unit of replication, estimator, interval level, and dependence/repeated-measure handling.
- Use deterministic seeds for bootstrap displays. 本环境无 seaborn：在 numpy/scipy 里计算好均值与区间（如 bootstrap 设 `np.random.default_rng(20260723)`），再用 `ax.errorbar` / `ax.fill_between` 绘制；没有随机种子的 bootstrap 结果不可复现。
- Show raw observations when feasible. Do not jitter points so far that their category or value becomes ambiguous.
- Significance stars are not uncertainty. Add them only for a reported analysis, identify the test and multiplicity handling, and provide exact values where practical.

### Missing, excluded, and censored data

- Keep missing values distinct from zero, below-detection-limit values, and excluded observations.
- Do not silently connect across missing time points. Use a gap, explicit interpolation style, or a model curve whose status is stated.
- Give missing values a dedicated legend entry or neutral `bad` colormap color.
- Record exclusions and their rationale outside the plotting code as well as in the caption/methods.

### Area, volume, and 3D encodings

- Prefer position on a common scale.
- If area represents magnitude, scale **area**, not radius. If volume represents magnitude, scale volume, not diameter.
- Avoid perspective 3D bars, pies, and surfaces for simple comparisons; occlusion and perspective distort values.
- If a true 3D scientific structure is necessary, add orthogonal views, scale/orientation cues, and accessible alternatives.

### Logarithms and other transforms

- Label the transformed scale and base. Say whether values, axes, or model outputs were transformed.
- A logarithmic axis requires a declared policy for zero and negative values; never silently discard them.
- Interpret equal distances as ratios, not additive differences.
- For signed data around zero, consider `SymLogNorm`/a symmetric log axis with a disclosed linear region; for unequal ranges around a meaningful center, consider `TwoSlopeNorm` [MPL-NORM].
- Power-law or arbitrary transforms need strong justification and conspicuous disclosure. Matplotlib itself notes that viewers are less familiar with power normalization [MPL-NORM].

### Binning, smoothing, and aggregation

- Record bin edges, inclusion convention, bandwidth/window, smoothing method, and whether choices were made before seeing the result.
- Show sensitivity to reasonable bin or bandwidth choices when conclusions depend on them.
- Do not use interpolation or smoothing to imply observations between measured points.
- Preserve and, where practical, expose underlying observations.

### Normalization and color limits

- State the formula and reference: per-capita, percent of baseline, z-score axis, library-size factor, min-max range, or other transformation.
- Fit normalization parameters on the appropriate data partition; avoid information leakage.
- Use the same normalization and color limits across directly compared panels unless the difference is explicit.
- A diverging map needs a scientifically meaningful center. `Normalize`, `LogNorm`, `CenteredNorm`, `SymLogNorm`, `TwoSlopeNorm`, and `BoundaryNorm` encode different assumptions [MPL-NORM].
- Always label colorbars with units and transformed scale.

### Dual axes

Prefer aligned panels or normalized/common-unit displays. Dual y-axes can make unrelated series appear correlated because each range can be tuned independently. If unavoidable:

- justify the shared x-domain and distinct units;
- label each axis and series directly;
- avoid matching colors as the only association cue;
- choose limits independently of the desired visual relationship;
- provide the underlying data.

### Image contrast and channels

- Inspect histograms and clipped-pixel counts before and after adjustment.
- Apply comparable processing to images being compared.
- State channel assignment, lookup table, projection, denoising, deconvolution, thresholding, and contrast limits.
- Use scale bars based on calibration, not magnification text.
- Do not rely on red/green channel identity alone; use accessible channel combinations, outlines, labels, or separate grayscale panels.

## Encoding and color

Match the palette to data:

- **Qualitative** for unordered categories; do not imply order.
- **Sequential** for ordered magnitude.
- **Diverging** only when a meaningful midpoint exists.
- **Cyclic** for periodic variables such as direction or phase.

Use hue consistently across a manuscript. Avoid rainbow maps for ordered data unless there is a documented scientific reason and the map has been evaluated for perceptual artifacts. Paul Tol explains why ordinary rainbow schemes create false transitions and fail for some color-vision conditions [TOL].

Color is not a sufficient encoding:

- combine it with marker shape, line style, hatching, direct labels, or panel separation;
- audit contrast against the actual background;
- inspect grayscale, but do not treat grayscale conversion as a complete color-vision simulation;
- keep legends ordered like the data or direct-label series.

See `color_palettes.md` and run `scripts/palette_audit.py`.

## Accessibility

WCAG 2.2 is a web-content standard, not a journal-print specification. It provides useful targets for figures delivered on the web [WCAG22]:

- SC 1.4.1 (Level A): color is not the only visual means of conveying information.
- SC 1.4.3 (Level AA): normal text has at least 4.5:1 contrast; large text has at least 3:1, with stated exceptions.
- SC 1.4.11 (Level AA): graphical objects required to understand content have at least 3:1 contrast against adjacent colors, with an essential-presentation exception.
- SC 1.1.1 (Level A): non-text content has an equivalent text alternative.
- SC 1.4.5 (Level AA): use actual text rather than images of text when the technology can provide it, subject to exceptions.

For web/interactive figures also provide:

- a concise alt text naming chart type, variables, main pattern, and important exception;
- a long description or nearby narrative for complex figures;
- the underlying data in an accessible table/download;
- keyboard-operable interactions, visible focus, and non-hover access to values;
- a static fallback that preserves the scientific message.

Passing a palette ratio audit does not prove WCAG conformance; applicability depends on rendered context and alternatives.

## Layout, typography, and annotation

- Design at final physical size. Judge labels, symbols, and line weights at that size.
- Use one legible font family and a restrained size hierarchy.
- Include units in axis/colorbar labels. Define abbreviations.
- Keep panel labels consistent and outside dense data regions.
- Use layout engines intentionally: `layout="constrained"` handles nested grids and colorbars; calling `tight_layout()` disables constrained layout [MPL-LAYOUT].
- Check all labels and legends after export. `bbox_inches="tight"` can alter physical page dimensions, so do not use it when exact page width is required [MPL-SAVE].
- Keep decorative ink subordinate to data, uncertainty, and annotations. Gridlines can help value lookup when light and sparse; removing them is not a universal rule.

## Static, vector, raster, and interactive output

### Vector

PDF/SVG/EPS are useful for text and line art, but a vector container may include rasterized artists. DPI still controls those raster elements [MPL-SAVE]. Dense scatter plots can be selectively rasterized to control file size while preserving vector text/axes.

For Matplotlib:

```python
import matplotlib as mpl

mpl.rcParams["pdf.fonttype"] = 42
mpl.rcParams["ps.fonttype"] = 42
mpl.rcParams["svg.fonttype"] = "none"
```

PDF/PS Type 42 embeds TrueType fonts. `svg.fonttype="none"` leaves text as text and therefore depends on font availability; `svg.fonttype="path"` trades editability/searchability for appearance portability [MPL-STYLE]. Inspect the delivered file rather than assuming font behavior.

### Raster

Required pixel width is:

```text
pixels = final width (inches) × target pixels per inch
```

Embedded DPI metadata alone does not add detail. TIFF/PNG are lossless choices; JPEG can be accepted by some publishers for photographs but is a poor choice for line art or text because it is lossy. Preserve original bit depth and color profile when scientifically important.

Transparency can reveal an unintended background or change apparent contrast. Matplotlib's `transparent=True` makes axes patches transparent and, unless explicitly overridden, the figure patch too [MPL-SAVE]. Prefer an explicit opaque background for submission unless the destination requires transparency.

### 交互式图表（本环境不提供）

设备无 GUI/浏览器、无 plotly/kaleido，不能导出交互 HTML；如用户需要交互式图，应改用其他工具或在桌面环境另行生成。本技能交付静态图 + 图注/alt + 底层数据表作为可访问替代。

## Final scientific review

- [ ] Raw data and native images are preserved.
- [ ] Transformations, exclusions, normalization, bins, and random seeds are recorded.
- [ ] Missing/censored values are explicit.
- [ ] Baselines, limits, log scales, and breaks are scientifically justified.
- [ ] Uncertainty and sample size are defined.
- [ ] Area/volume and color normalization encode magnitude correctly.
- [ ] Color is redundant; foreground/background contrast was reviewed.
- [ ] Alt text/long description and underlying data are available for web delivery.
- [ ] Physical size, raster pixels, fonts, transparency, and file format were inspected after export.
- [ ] The current target-journal instructions were checked for the correct submission phase.

# studio-api · Word 文档 API 速查

> 模块：guncat_office.docx（随包，run_python / shell 的 python3 可直接 import）。生成真实可编辑 .docx（python-docx + lxml OOXML），并输出近似分页预览 PNG 与 QA 报告。所有方法可链式/逐调用；具体参数以 help(Doc)、help(Doc.xxx) 为准，本页给最常用用法。

## 1. 导入、主题、文档初始化

```python
from guncat_office import Doc, get_theme, Theme
doc = Doc(title="文档标题", subtitle="副标题", theme="editorial-ivory" | Theme,
          author="作者/机构", meta=["部门", "2026 · 03"], page="A4" | "Letter",
          margins=(2.2, 2.0, 2.0, 2.0),  # 上、右、下、左 cm（以实际签名为准）
          header_text="页眉短标题", footer_text="页脚文字",
          header_right=None, brand=None, line_spacing=1.55, space_after_pt=7.0,
          first_indent_chars=2.0, h1_page_break=True, even_odd_headers=False)
```

主题预设同 PPT（editorial-ivory、midnight-cinema、swiss-paper、botanical-archive、signal-blue、terracotta-studio、black-gold、rose-editorial、academic-paper、neon-studio、oceanic-depths、kraft-journal、nordic-fog）。用 get_theme("...").with_(palette={"accent": "#..."}) 微调；theme.c("accent") 取色。默认主题字体：衬线标题 + 无衬线正文 + 拉丁字体；可在主题/文档参数里覆写。

- **版式与白标**：`line_spacing` / `space_after_pt` / `first_indent_chars` 控制正文默认排版（传 0 可取消首行缩进；段落方法仍可逐段覆盖）；非法范围会自动收敛：`line_spacing` 下限 1.0，`space_after_pt` / `first_indent_chars` 下限 0，段落级 `line_spacing` / `space_before_pt` / `space_after_pt` / `first_indent_pt` 同样收敛（`line_spacing` 下限 1.0，其余下限 0）；`h1_page_break=False` 让 H1 默认不分页；`brand="自定义"` 统一页眉右侧/封面署名/文档属性，`brand=""` 清除引擎署名（也可单独用 `cover_brand` / `brand_doc` / `header_right`）；`keywords`、`comments`、`last_modified_by` 覆盖文档属性；`even_odd_headers=True` 配合 `even_header_text` / `even_header_right` / `even_footer_text` 设置偶数页页眉页脚。`theme.with_(cover_style="centered", art=False)` 可把封面默认样式/装饰存入主题。

## 2. 封面、目录与章节

```python
doc.cover(kicker="RESEARCH REPORT · 2026", title="体验，成为新的增长基础设施",
          subtitle="来自 12 个行业、1,280 份问卷与 46 场深访的观察",
          meta=["Guncat Research", "2026 · 03"], image=None, style="editorial",
          accent=None)
# style: editorial / dark / minimal / report / photo / centered / poster；
# 可选 brand（"" 隐藏）、art=False 关闭装饰或 rings|waves|dots|grid|diagonal、title_size / subtitle_size /
# kicker_size / meta_columns；image 传工作区真实图片路径，具体以 help(Doc.cover) 为准。

doc.toc(title="目录", levels="1-3", static=False)
doc.h1("一、体验为何成为增长基础设施", kicker="CHAPTER 01", number=None, page_break=True)
doc.h2("三个正在发生的迁移")
doc.h3("从满意度到经营结果")
doc.h1("执行摘要", kicker="EXECUTIVE SUMMARY", page_break=False)  # 摘要页可不强制分页
```
- h1 默认前分页（全局 `h1_page_break=False` 可改默认，单章可传 page_break=False）；章节编号可手写在标题里或用 number；与目录/页眉约定一致。
- 标题使用 Word 内置 Heading 样式并设 outlineLvl，TOC 域才能抓到；TOC 域 updateFields=true，打开时可能需要更新域。static=True 生成静态目录（无域，页码/条目按实现）。
- 目录、H1/H2 的层级和编号要对应；不要跳级（H1→H3）。

## 3. 正文与结构块

```python
doc.lead("1–2 句导语，点明本章主张。")          # 导语：稍大字号/强调色
doc.p("正文段落。支持轻量行内标记：**粗体**、*斜体*、==高亮/强调==、`行内代码`、[链接文字](https://...)。")
doc.p("长段自动换行与中文避头尾；首行缩进/段间距由主题决定。")
doc.quote("客户不会记住你说过什么，只会记住与你打交道时那一刻的感受。", author="研究团队 · 2026")
doc.callout("核心判断", "未来三年的体验竞争，不在单个触点做加法，而在数据、决策与组织之间建立反馈闭环。", tone="accent")
# tone: accent / info / warn / success；可带 icon（若实现支持）
doc.checklist(["完成用户访谈 46 场", "清洗并标注 1,280 份问卷", "与业务口径对齐"])
doc.steps([("发现", "统一数据口径与体验指标"), ("诊断", "定位三个关键断点"), ("行动", "建立跨团队闭环")])
doc.timeline([("Q1", "完成基线评估"), ("Q2", "试点两个场景"), ("Q3", "规模化推广")])
doc.divider()
doc.page_break()
doc.spacer(12)
doc.code("def hello():\n    print('你好')", lang="python")
doc.references(["作者（年份）。标题。来源/URL。", "…"], title="参考资料")
```
- 行内标记在 p/lead/callout/quote 等文本中可用（以实际解析器为准）；支持中文弯引号与数字。
- 不要每段都 lead/callout；非文字块按信息关系选择（见 typography-and-layout.md）。
- references 用编号/悬挂缩进或列表；来源必须真实可追溯；网页链接可点击。

## 4. 统计卡、表格、图表、图片

### stats（关键数字卡）
```python
doc.stats([
    {"label": "体验领先组留存率", "value": "92%", "delta": "+18pp", "hint": "较落后组", "tone": "positive"},
    {"label": "愿为体验支付溢价", "value": "64%", "hint": "较去年 +11pp"},
    {"label": "AI 已进入体验全链路", "value": "71%", "hint": "试点或规模化应用"},
], columns=3, caption=None, note=None)
```
- value 为大字主角；label 小标签；delta/hint 副说明；tone 可用 positive/negative/neutral/accent 或按实现。columns 2–4（窄版心用 2）。一般 3 个一组，数据多就拆行/删。注：键名以 help(Doc.stats) 为准，常见为 label/value/hint/delta/tone。

### table（高设计表格）
```python
doc.table(
    ["维度", "落后组", "领先组", "差距"],
    [["首响时长", "18.4 小时", "2.1 小时", "−89%"],
     ["一次解决率", "61%", "84%", "+23pp"],
     ["NPS", "22", "58", "+36"]],
    widths=[0.34, 0.22, 0.22, 0.22],   # 列宽比例（和约 1）
    align=["left", "right", "right", "right"],
    caption="表 1 · 体验能力对比（示例数据）",
    note="来源：Guncat Research 2026 调研，n=1,280。示例数据请替换为真实来源。",
    zebra=False, font_size=9.5, header_fill=None, variant="grid", ...
)
```
- 自动生成原生 Word 表格；`variant` 可选 grid / three-line（三线表）/ lines / striped / minimal；可设列宽权重、对齐、表头填充/字号、首列加粗、斑马纹；表头跨页重复、行不拆；单元格可传 dict 做 colspan/rowspan/bold/color/fill/align。
- 主题派生配色可覆盖：`accent`、`border_color`、`row_fill`、`alt_fill`、`text_color`（支持主题 token 或色值）；`padding` 控制单元格内边距（cm，数字 / `[x,y]` / `{x,y,header_y}`）；`line_spacing` 控制表内行距。默认不传时保持既有主题样式。
- 第一列通常为标签列左对齐；数值列右对齐；不要所有列居中；小数位全表一致；表题在表上、来源在下；空值/缺失需检查（缺失≠0，写 “—”或“未披露”并说明口径）。

### chart（高 DPI 图表嵌入）
```python
doc.chart("bar", ["2022", "2023", "2024", "2025", "2026"],
          [{"name": "体验投资占营收比", "values": [1.2, 1.8, 2.6, 3.4, 4.1]}],
          title="体验投资持续上升", caption="图 1 · 体验投资占营收比（%）",
          width_cm=15.6, height_cm=7.6, value_format="{:.1f}%", note="来源：…")
# kind 支持 bar / hbar / line / area / donut / pie；stacked（柱堆叠）/ highlight/unit 等可选；
# 生成 2x 或 300dpi PNG 嵌入，不依赖 matplotlib；配色与字体随主题。
```
- 图题写结论/指标+单位；图注在图下；来源/样本 n 写 note 或正文；系列名/数值标签清晰；数据真实；饼/环类别 ≤5 个。
- 也可以把外部真实图片/自绘高分辨率图表插入 doc.image(path, width_cm=..., caption="图 …")；不要让图超版心。

### image（原生图片）
```python
doc.image("assets/photo.jpg", width_cm=15.5, caption="图 2 · 现场调研",
          note="来源/授权：…", border=False, radius=0, shadow=False, align="center")
```
- 宽度默认版心宽或给定 cm；按原比例显示；PNG/JPG 真实路径；人像/产品不拉伸；大图先压缩（≤1600px 宽通常足够）；图注“图 N · …”与正文引用一致；图片缺失会阻断。
- 可选圆角/细边框/浅阴影（按引擎支持）；不要全篇大圆角+阴影；无真实图片时可用高质量图表/图示/材质，不要硬插低质假图。

## 5. 构建、预览、检查

`doc.watermark("内部资料", color="#C94B2E", opacity=0.08, angle=-45, size=60)` 可加正文页水印（封面不显示，预览同步绘制）；不调用则无水印。文档属性默认按 `brand` 写入；`author` 存在时 `last_modified_by` 默认跟随作者，也可显式覆盖。产出的 `docProps` 不再带空白缩略图，`app.xml` 会回填页数/字数统计。

```python
res = doc.build("doc/report.docx", preview_dir="doc/preview", qa=True, contact_sheet=True)
# 输出：report.docx；preview/page-01.png…；preview/contact-sheet.png；docx_qa_report.md/.json
# 返回 dict 实际键：docx, previews, contact_sheet, pages, page_map, toc_entries, assets, warnings, hints,
# fields, aigc, theme, title, size_bytes, qa_md, qa_json, qa, errors, ok
# 回读结论看 res["ok"] / res["qa"] / res["fields"] / res["aigc"]；inspect_docx(path) 用于独立结构回读
# （不带构建上下文时，期望对照项会提示未提供预期；正式交付以 res 的 QA 为准）
```
- AI 生成标识由应用设置「AI生成标识」统一控制（默认关闭）：不要手动传 aigc=True/False，也不要自行添加或删除标识。开关打开时页脚/正文末尾写“AI生成”，docProps/custom.xml 写 AIGC 属性（不要删除）；关闭时产物不带任何显式或隐式标识。封面是否显示页脚遵循引擎默认。
- QA 报告：标题层级、空文本、占位词、表格/图片缺失、图表数据、域/页眉页脚、AIGC、近似预览页数等；阻断必须清零。
- 预览 PNG 是近似分页渲染（Pillow），用于版式自检；真实 Word/WPS 的字体度量、分页与目录域更新可能不同。交付时说明；不要声称已在 Word 打开验证，除非真实做过。
- 修改文档：改构建脚本重跑；旧 read_docx/edit_docx 不支持 guncat_office 产物的版式无损编辑（只认旧内嵌 Doc JSON）；外来 docx 编辑另走读取内容→重建或说明限制。

## 6. 主题微调与视觉一致性

```python
theme = get_theme("editorial-ivory").with_(
    palette={"accent": "#B23A48", "ink": "#1F1B17", "bg": "#F7F2E8"},
    fonts={"display": "Noto Serif CJK SC", "body": "Microsoft YaHei"})
doc = Doc(title="…", theme=theme)
# 页内强调可用 theme.c("accent") / theme.c("muted") / theme.c("positive")；多数块级方法自动取主题色。
```
色彩/字体层级/图表色应来自同一主题；不要混用默认 Office 蓝或随意 hex；不要在正文用高饱和强调色大面积铺。

## 7. 常见问题

- **中文变方块**：使用主题字体（Noto Serif CJK SC / Microsoft YaHei / SimSun / HarmonyOS Sans SC）；若预览 host 缺字体，core.resolve_font 会回退到本地可用 CJK 字体；真实 Word 以目标设备字体为准。
- **目录看起来为空/页码不对**：TOC 是域，需在 Word/WPS 中“更新目录/更新域”；预览里可能是占位；交付说明提醒；可设 static=True 生成静态条目（页码可能不精确）。
- **预览页数与 Word 不同**：预览是近似流式分页；以真实 Word 为准。可通过减少大段连续长文/控制图片尺寸/预留图表空间来稳定版式。
- **表格列宽/溢出**：列宽和需 ≤1；长文本列给足宽度或缩短文案；不要依赖 7pt 硬塞；必要时拆表或改图文。
- **图片不显示**：路径必须是工作区真实文件；先 list_files 确认；大图/动图取首帧；无图不要编造路径。
- **想改旧版工具生成的文件**：read_docx → edit_docx 可处理旧版内嵌 Doc JSON；guncat_office 文档请改构建脚本重跑。

---
name: docx
description: 制作/修改/美化 Word 文档(.docx)时加载：Office Studio v4，用 Python 文档 API（随包 guncat_office.docx）生成原生可编辑的高端 Word——主题排版、封面、目录域、分节页眉页脚、统计卡、三线表、图表、引语、提示框、图片题注、中文排版、近似预览与 QA。正式交付默认走此路径；write_docx/read_docx/edit_docx 仅为旧版 Doc JSON 基础工具。不用于党政公文（gongwen）或期刊/学位论文模板排版（journal-format）。
metadata:
  guncat:
    title: Word 文档制作与编辑
    category: office
    interactive: true
    resources:
      reference/studio-api.md: "Doc API、主题、块级方法、构建/预览/QA 与完整示例"
      reference/typography-and-layout.md: "中文排版、字体/色彩/网格、封面、表格、图表、图片与反模板化规范"
      reference/playbooks.md: "报告/白皮书/方案/备忘录/公文/简历/学术等文体的结构与设计选择"
      reference/qa-and-delivery.md: "回读校验、域/分页限制、预览验收与交付边界"
---

# Word 工坊 · Office Studio v4

> **交互模式提示**：交互模式没有 `run_python` / `shell` / `extract_skill_assets`。若在交互模式被加载且用户只要求导出 Word 文件，直接走“简化导出”路径（write_docx；美术/结构参考可照读），不要求 Office Studio 构建、预览与 QA；工作模式才走下述 Python 构建流程。

你的产出标准是 **咨询报告 / 品牌白皮书 / 专业方案级 Word**：打开就像被设计过，而不是 Markdown 套个壳。
正式 Word 一律用 **Python 文档 API**（随包 guncat_office.docx）：它生成真实的 Word 样式、域、分节与原生对象，同时输出分页预览 PNG 与 QA 报告，让你在设备里就能看、能改、能验收。

> 本文件是工作流与硬规则；API、排版、文体与验收见 reference，按需加载，不要一次全读。

## 1. 开工顺序

1. **加载本技能**：尚未加载时先 `load_skill("docx")`；仅在上下文压缩导致正文丢失时重新加载。
2. **读需求**：文档类型（报告/白皮书/方案/备忘录/合同/公文/简历/学术…）、读者与决策、篇幅、风格、素材/数据、硬约束。信息已足够就直接做；只有关键项缺失/冲突才 ask_user_question 一次问清（最多 1 次）。
3. **按需读 reference**：
   - 写代码前：`reference/studio-api.md`（Doc API、主题、块级方法、完整示例，必读）
   - 设计/中文排版/表格图表时：`reference/typography-and-layout.md`
   - 选文体结构与叙事时：`reference/playbooks.md`
   - 验收/交付/编辑时：`reference/qa-and-delivery.md`
4. **定文体与视觉方案**：选主题/封面风格/版心/标题层级/图表语言；写 `doc/outline.md`（章节、每节核心结论、图表/表格/引语位置、来源）。不要先写代码再想结构。
5. **准备素材与数据**：读用户附件/数据；真实图片放工作区；图表由文档脚本生成高 DPI PNG；所有数字/来源可追溯，不编造。
6. **写构建脚本** `doc/build_doc.py`：用 `Doc` 块级 API 逐节写；运行构建。
7. **看预览、迭代**：先看 `preview/contact-sheet.png` 的页面节奏，再 `view_image` 看封面、目录、重点数据页、表格页与尾页；修到 QA 无阻断、版式精良。
8. **交付**：`select_artifacts(paths=["…/report.docx"])`（用户明确要 PDF/预览时另选）；最终总结写清文件、页数/结构、视觉要点、验证边界与待确认假设。

## 2. 最小可运行示例

```python
# doc/build_doc.py — 用 run_python（timeout_ms=180000）或 shell: python3 doc/build_doc.py 执行
from guncat_office import Doc, get_theme

doc = Doc(title="2026 客户体验趋势报告", subtitle="从触点管理到体验经营", theme="editorial-ivory",
          author="Guncat Research", header_text="GUNCAT RESEARCH · 2026", footer_text="2026 客户体验趋势报告")

doc.cover(kicker="RESEARCH REPORT · 2026", title="体验，成为新的增长基础设施",
          subtitle="来自 12 个行业、1,280 份问卷与 46 场深访的观察",
          meta=["Guncat Research", "2026 · 03"], style="editorial")

doc.toc()
doc.h1("执行摘要", kicker="EXECUTIVE SUMMARY", page_break=False)
doc.lead("客户体验已经从“服务部门的 KPI”变成“CEO 议题”：它同时影响留存、溢价与口碑。")
doc.stats([
    {"label": "体验领先组留存率", "value": "92%", "hint": "较落后组高 18pp"},
    {"label": "愿意为体验支付溢价", "value": "64%", "hint": "较去年 +11pp"},
    {"label": "AI 已进入体验全链路", "value": "71%", "hint": "试点或规模化应用"},
], columns=3)
doc.callout("核心判断", "未来三年的体验竞争，不在单个触点做加法，而在数据、决策与组织之间建立反馈闭环。", tone="accent")
doc.h2("三个正在发生的迁移")
doc.p("第一，体验指标从满意度转向经营结果；第二，AI 从辅助工具变成一线决策的一部分；第三，品牌承诺与交付体验之间的差距正在被客户实时感知。")
doc.p("本报告将围绕这三个迁移展开，并给出可落地的行动框架。")

doc.h1("一、体验为何成为增长基础设施")
doc.p("样本显示，体验领先企业在三个维度上同时拉开差距：响应速度、问题一次解决率、与客户共创的能力。")
doc.table(
    ["维度", "落后组", "领先组", "差距"],
    [["首响时长", "18.4 小时", "2.1 小时", "−89%"],
     ["一次解决率", "61%", "84%", "+23pp"],
     ["NPS", "22", "58", "+36"]],
    caption="表 1 · 体验能力对比（示例数据）", note="来源：Guncat Research 2026 客户体验调研，n=1,280。",
    widths=[0.34, 0.22, 0.22, 0.22], variant="three-line")
doc.chart("bar", ["2022", "2023", "2024", "2025", "2026"],
          [{"name": "体验投资占营收比", "values": [1.2, 1.8, 2.6, 3.4, 4.1]}],
          title="体验投资持续上升", caption="图 1 · 体验投资占营收比（%）", width_cm=15.6, height_cm=7.6)
doc.quote("客户不会记住你说过什么，只会记住与你打交道时，那一刻的感受。", author="研究团队")
doc.references(["Guncat Research（2026）。客户体验趋势调研。示例引用，实际交付替换为真实来源。"])

doc.build("doc/report.docx", preview_dir="doc/preview")
```

上面的内容用于示范 API；真实文档按用户材料与文体重写，**不要照抄版式与示例数据**。

## 3. 质量底线（违反即返工）

- **先有论证，再有章节**：报告/方案用“结论先行”组织（执行摘要给判断与依据；每章标题写结论/主题，不是“相关情况”）；正文有明确主张、证据、限制、下一步。不要写成资料摘抄或空话扩写。
- **像出版物，不像聊天记录**：必须做完整设计：封面（强构图，非默认标题页）、目录、章节编号/kicker、lead 导语、分层标题、正文节奏、表格/图表/统计卡/提示框/引语/图片题注、页眉页脚与页码、尾页/参考来源。不要只靠标题+段落+一张表。
- **非文字元素服务于理解**：一页里至少有一个结构性视觉（统计卡、图表、表格、提示框、引语、图片/图示），但不为配额硬塞。每类元素只表达它最擅长的关系；数据、图表、表格、图注、来源互相一致。
- **中文排版纪律**：正文 10.5–12pt（默认 11–11.5pt）、行距 1.45–1.7；标题 22–30pt/16–20pt/13–15pt 分层；正文首行缩进 2 字符或段间距体系（二选一，全稿统一）；左对齐/两端对齐不出现夸张字间距；中文弯引号；中英/数字混排有自然间距；不出现方块字、叠字、孤立标点、标题压正文。字体角色用主题（衬线标题 + 无衬线正文 / 学术宋体等）。
- **版心与节奏**：A4 默认；页边距 2.0–2.4cm（或公文/学术规范覆盖）；封面、目录、正文、附录层次分明；H1 前分页（可按文体调整）；标题不落页底（keep_with_next）；表格跨页重复表头；图表居中且不超版心；图片按比例、不变形、不裁掉信息；来源/注释小字不抢正文。
- **反模板味**：不用默认 Word 蓝色标题+普通表格；不做“每节一张相同卡片”；不用 emoji 当图标/项目符号；不堆装饰横线；封面不要只有居中标题+日期；表格不要灰底黑框一刀切；每个文体选择适合它的设计语言（见 typography-and-layout.md / playbooks.md）。
- **内容卫生**：不编造数据/引用/案例；示例/示意/预测明确标注；数字单位/期间/口径一致；“待补充/TODO/xxx/lorem”等占位在最终稿为零；目录与标题、图表编号与题注对应；用户指定事项逐条核对。
- **字体与兼容性**：word 只写字体名，不内嵌；中文字体用目标平台常见名（宋体/黑体/微软雅黑/思源宋体/思源黑体等），交付时说明字体替换可能；预览用设备可用字体近似渲染。
- **按需扩宽而不丢默认效果**：`Doc` 支持正文 `line_spacing` / `space_after_pt` / `first_indent_chars`、`h1_page_break` 默认值、白标 `brand`（`""` 清除引擎署名与文档属性痕迹）、封面 7 种骨架（`editorial` / `dark` / `minimal` / `report` / `photo` / `centered` / `poster`）与 `art` 装饰开关/母题、表格 `accent` / `border_color` / `row_fill` / `alt_fill` / `text_color` / `padding` / `line_spacing`、`even_odd_headers` 奇偶页眉页脚、`watermark()` 文字水印。不传新参数时保持原有效果；默认值不满意时优先调参数，不要删掉原有效果。

## 4. 关于目录、域与预览

- `toc()` 写入真实 TOC 域并设置打开时更新域；在 Word/WPS 打开时可能需要“更新目录”确认；**不要宣称目录页码已在设备上更新**。交付说明提醒用户更新域；若用户要无域静态目录，可传 static=True（由实现按标题生成，页码精度受限）。
- 页眉页脚/页码用真实域（PAGE/NUMPAGES）；封面不显示页眉页脚（titlePg/独立节）；正文页码从 1 重新开始。
- 预览是从 Doc IR 用 Pillow 做的**近似分页渲染**，用于看构图、层级、表格/图片/颜色与断行风险；真实 Word/WPS 的字体度量与分页可能略有不同。交付时必须说明“已做结构与近似预览校验，最终以 Word/WPS 打开为准”，若真实打开过再写实测。
- 范围边界：不内嵌字体；不生成真实 Word 批注/修订/宏/内容控件；不提供原生脚注/尾注、多栏与按节横向、外部复杂 docx 的保真编辑；旧 `write_docx/read_docx/edit_docx` 仅用于旧 Doc JSON/简单文档，正式交付用 guncat_office。遇必须用旧编辑器的场景，说明会丢失版式或改走“读内容→重建”的方案。

## 5. 构建后验收

1. 重新运行脚本无异常；看 `preview/contact-sheet.png` 全稿页数/明暗/元素节奏，再看封面、目录、含图/表/图的页、尾页的全尺寸 PNG。
2. 打开 `docx_qa_report.md`：阻断项清零（空文档/占位词/空表/零宽图/缺失图片/标题跳级/域缺失等）；警告修或说明。
3. 回读：`res["qa"]` / `res["fields"]` / `res["aigc"]` / `res["ok"]` 是构建回读结论；也可用 `python-docx` 独立核对段落/标题/表格/图片/域/AIGC。确认 TOC/页眉页脚/页码域存在。
4. 核对内容：关键数字、表格行列、图表数据与来源/口径；检查示例/示意是否标注。
5. 交付前 `select_artifacts(paths=[...])`；最终总结按“文件 + 结构/页数 + 设计要点 + 验证与限制 + 待确认项”写，简洁不贴代码。

## 6. Reference 导航

| 需求 | 加载 |
|---|---|
| Doc API、块级方法、主题、封面/目录/表格/图表/构建/QA 字段、完整示例 | `load_skill("docx", "reference/studio-api.md")` |
| 中文排版、字体/色彩/网格、封面、表格、图表、图片、反模板化 | `load_skill("docx", "reference/typography-and-layout.md")` |
| 报告/白皮书/方案/备忘录/合同/公文/简历/学术等文体结构与设计选择 | `load_skill("docx", "reference/playbooks.md")` |
| 验收清单、报告模板、域/分页限制、交付/编辑/排障 | `load_skill("docx", "reference/qa-and-delivery.md")` |

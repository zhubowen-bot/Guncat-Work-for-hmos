# 角色路由、模板抽取与规则 JSON 契约

本文件用于：写 `rules.json`、判断格式来源优先级、审阅/修正 `role_map.json`、理解模板样式抽取、直接格式清理、摘要标签加粗与中文元数据行修复。

## 1. 统一中间桥：style_spec → role_map → 应用

所有格式来源（原生模板、显式规则、PDF 文本规则、空白承载）都先生成同一份角色样式规格（`style_spec.json`，仅模板/规则/回退参与，目标旧样式不参与），再把目标非空段落分类为角色（`role_map.json`），最后按角色安装样式并绑定 `w:pStyle`。目标自带样式名不被信任；前缀 `--style-spec-in`/`--role-map-in` 可复用人工审阅过的中间文件。

角色样式 ID 固定（模板与规则路线相同）：

| 角色 | 样式 ID | 角色 | 样式 ID |
|---|---|---|---|
| `title` | `1title` | `references_heading` | `12referencesheading` |
| `author` | `2author` | `reference_item` | `13referenceitem` |
| `affiliation` | `3affiliation` | `equation` | `14equation` |
| `abstract` | `4abstract` | `english_title` | `15englishtitle` |
| `keywords` | `5keywords` | `english_author` | `16englishauthor` |
| `heading1` | `6heading1` | `english_affiliation` | `17englishaffiliation` |
| `heading2` | `7heading2` | `english_abstract` | `18englishabstract` |
| `heading3` | `8heading3` | `english_keywords` | `19englishkeywords` |
| `body` | `9body` | `metadata` | `20metadata` |
| `figure_caption` | `10figurecaption` | `citation_format` | `21citationformat` |
| `table_caption` | `11tablecaption` | | |

## 2. 目标段落角色分类（实际行为）

引擎遍历 `word/document.xml` 正文顶层段落（表格单元格内段落不参与角色绑定/清理），按文本与位置启发式分类：

- 空段落跳过；显示公式段落优先判为 `equation`（OMML 检测，见 `equations-tables-sections.md`）。
- 进入“参考文献”区（识别 `参考文献`/`References`）后，后续非噪声段落默认 `reference_item`。
- 摘要/关键词标签：`摘要：`、`关键词：`、`Abstract:`、`Keywords:`、`Key words:`、`[Abstract]`、`【摘要】` 等及其大写/冒号/无冒号变体先于标题/正文判断。
- 元数据：`中图分类号`/`文献标志码`/`文章编号` 开头 → `metadata`；`引用格式` 开头 → `citation_format`（其后带 `[J]` 等文献类型的续行也归 `citation_format`）。
- 英文前置区（模板中出现“英文题名、作者、单位、摘要、关键词参考下面模式”且目标含对应块时）依次识别 `english_title/english_author/english_affiliation/english_abstract/english_keywords`。
- 标题：`1 引言`→`heading1`；`1.1 研究背景`→`heading2`；`1.1.1 …`→`heading3`；短句且像标题（无句末标点、短语式）→`heading1`。过长、含谓语动词/句末标点的句子保持 `body`。
- 题注：`图N`/`表N`/`Fig. N`/`Figure N`/`Table N`/`Tab. N` 开头在作者/单位启发式**之前**判定，避免“Figure 1: …”被误判为作者行；`图1 …`/`表1 …` 同样有效。
- 作者/单位：前若干段里的姓名行（含逗号/上标数字/分隔符、少量拉丁词且首字母大写）→`author`；含大学/学院/研究所/Institute/University/Laboratory 等 →`affiliation`；邮箱联系行、第一作者/作者简介相关短行也按作者/单位处理。
- 首页标题：英文较长短语（4–20 词、无冒号/句末标点/机构词）→`english_title`；中文首段短行→`title`。
- 其余→`body`。
- 前置区后处理会纠正明显位置错误（例如作者与摘要之间的短行从 heading1 修正为 affiliation、紧邻摘要前的作者行修正为 author），并在 `role_map` 记录 `refine_reason`。

**分类不稳定时不要硬交**：运行后查看 `role_map.json` 的 `paragraphs`（每项含 `index/role/style_id/text/original_style_id`）。修正流程：
1. `--style-spec-out work/.../style_spec.json --role-map-out work/.../role_map.json` 先跑一次（输出可丢弃或另存）。 
2. 编辑 `role_map.json`：每个可见非空段落都要保留一项（`index` 必须与可见段落顺序连续），只改需要改的 `role` 为合法角色名（引擎会解析到对应角色样式；跨语言角色缺失时回退到 `body`）。
3. `--style-spec-in … --role-map-in …` 成对重跑；锁定模式缺段落会报错，多出不存在索引也会报错。若还想改角色样式（如某角色字体），编辑 `style_spec.json` 对应 `roles.<role>` 的 `pPr_xml/rPr_xml/style_xml` 后再锁定；不要改 `style_id` 或 `source_style_chain` 的一致性。

## 3. 模板证据抽取（原生 .docx/.dotx）

- **角色来源**：按样式语义识别（`Title/Author/Authors/AuthorName/Affiliation/Abstract/Keywords/KeyWord/Heading 1-3/Head1-3/Caption/FigureCaption/TableCaption/ReferencesHeading/ReferenceItem/Bibliography/BodyText/Para/Equation/DisplayFormula` 等）；优先“模板中实际用到该样式的第一个段落”，其次从段落内容检测；样式沿 `basedOn` 链展平继承（`Normal` → 角色），去掉 `link/basedOn/next` 等不稳定链接。模板里没有被任何段落使用的规范样式也可作为来源。
- **文字规则优先于模板 XML**：模板正文若含显式说明（如“正文五号宋体”“摘要：楷体小5号”“一级标题四号黑体居中”“固定值20磅”“1.5倍行距”“首行缩进2字符”“悬挂缩进2字符”“Times New Roman”等），解析为该角色的规则字段并覆盖模板 XML 对应属性；仅补其未声明属性。
- **干净原生模板**：样式 XML 自带有效段落格式时按模板继承，不用整角色回退覆盖。引擎的“样式自带格式可信”判断会考虑角色样式的 `pPr`（即使角色样例文本以“摘要：”/“关键词：”开头）；样板文本里若真实写着格式说明但仍被判定为指令，则只信任被规则明确锁定的属性，其余用中文/英文回退补全（`granular_fallback_applied.docx_text_rule_property_completion`）。
- **模板提示色/主题色**：摘要、关键词、元数据、引用格式、参考文献、正文等角色的常见提示色（FF0000/FF6600/0000FF/0070C0/00B0F0 等）会被清理，避免模板说明红字/蓝字变成正式样式；模板标题的彩色主题字体会被规范化；若模板确实要求彩色标题，用 `rules.json` 显式 `color` 覆盖。
- **模板支持文件**：模板路线复制 `settings.xml`、`fontTable.xml`、`theme/theme1.xml`；页眉页脚与页面设置也来自模板。规则路线不复制，保留目标支持文件，避免把模板默认值带入。

## 4. 证据优先级（锁定）

- **原生模板路线**：`用户 rules.json > 模板正文显式文字规则 > 模板代表段落直接格式 > 模板样式 XML > 仅对显式文字规则缺失/默认属性的粒度回退`。
- **文本规则路线**（无模板、纯规则、PDF 文本规则、空白承载）：`用户 rules.json > 提取文本规则 > 回退样式库（仅补未声明属性）`。回退变体由语言与 `fallback_columns` 选择 `zh_single/zh_double/en_single/en_double`。语言推断顺序：规则中中文字体/语言线索 → 目标正文是否含中文 → 英文。`--body-cols` 或 `_meta.fallback_columns` 可指定 1/2。
- **属性通道独立**：规则只锁它写出的通道。例：`正文宋体五号` 只锁 `eastAsia=宋体` 与 `size=21`；Latin 字体、行距、缩进、对齐、段前段后可由回退补齐；若规则同时写 `align/line_spacing/fonts`，这些通道都以规则为准。回退永不覆盖已声明通道（引擎对平铺用户规则自动标记为 explicit 用户规则，不要求写 `source/confidence`）。
- **回退不是特定期刊标准**：它是内置的通用中文学位/期刊与英文学术基线，仅用于文本规则路线或缺失属性；不要把回退结果描述成“完全符合某期刊”。

## 5. rules.json 契约

`--rules-json` 接受两种外形：
1. `{"roles": {role: rule, ...}, "_meta": {...}}`（推荐；`_meta` 供元数据/后处理，不进入角色）；
2. 顶层直接是 `{role: rule, ...}`。

每条 rule 可用字段（模型可写，引擎会归一化；未列出的别写，写了未知角色会进 `rules_schema_diagnostics.invalid_roles` 并告警）：

| 字段 | 取值/说明 |
|---|---|
| `size` / `font_size` / `fontSize` | Word **半磅**：10.5pt→`"21"`，12pt→`"24"`，16pt→`"32"`，9pt→`"18"` |
| `fonts` / `font` | `{"eastAsia":"宋体","ascii":"Times New Roman","hAnsi":"Times New Roman","cs":"…"}`；`font` 字符串会同时设 ascii/hAnsi/eastAsia |
| `bold` / `italic` | `true/false` |
| `color` | 十六进制 RGB，如 `"000000"`（引擎会转大写） |
| `align` / `alignment` | `left`、`center`、`right`、`both`（两端对齐） |
| `line_spacing` / `lineSpacing` / `spacing` | 语义值：`"single"`→240 auto、`"1.5"`→360 auto、`"double"`→480 auto、`"20pt"`→400、`"18磅"`→360；或 `{"line":"360","lineRule":"auto","before":"0","after":"120"}`；固定值用 `lineRule:"exact"` |
| `indent` / `indentation` / `paragraph.indentation` | `{"firstLine":"420"}`（首行缩进2字符@10.5pt≈420 twips）、`{"left":"420","hanging":"420"}`（悬挂缩进）、`left/right` 等；也接受 `firstLineChars/hangingChars/leftChars` |
| `paragraph` | 可嵌套 `spacing/indent/alignment/line_spacing` 等摘要字段 |
| OOXML-summary 形状 | `{"summary":{"pPr":{"spacing":{"line":"480"},"ind":{...},"jc":{"val":"both"}},"rPr":{"sz":{"val":"24"},"rFonts":{...},"b":true}}}` 等，引擎归一化为平铺字段；`normalized_fields` 记入诊断 |
| `source` / `confidence` | 可选。平铺用户规则即使不写也会被标记为 `user_rules/explicit`；PDF 文本规则自带 `pdf_text_rules/medium` |

示例（中文规则，已实测输出）：

```json
{
  "roles": {
    "title": {"size": "32", "fonts": {"eastAsia": "黑体", "ascii": "Times New Roman", "hAnsi": "Times New Roman"}, "bold": true, "align": "center"},
    "body": {"size": "21", "fonts": {"eastAsia": "宋体", "ascii": "Times New Roman", "hAnsi": "Times New Roman"}, "align": "both", "line_spacing": "1.5"},
    "heading1": {"size": "24", "fonts": {"eastAsia": "黑体"}, "bold": true, "align": "left"}
  }
}
```

该例输出：`9body` 为宋体/Times New Roman 21 半磅、line=360 auto、firstLine=420、both；`1title` 为黑体/Times New Roman 32、粗体、居中、line=360 before=240 after=120（回退补未声明的行距/段距）；`6heading1` 为黑体 24、粗体、左对齐、line=360 before=240 after=120。`Normal` 与 `docDefaults` 同步正文基线（line=360、firstLine=420、both），未绑定/类正文段落不会回落到目标旧的单倍行距。

`_meta` 常用键：`source_type`（如 `text_rules`）、`fallback_columns`（1/2）、`fallback_language`（`zh`/`en`）、`postprocess_operations`（仅显式要求时的结构操作，见 `explicit-postprocess-qa.md`）。PDF 生成的 rules JSON 由 `extract_pdf_format.py` 写入 `_meta.source_type=text_rules`、`fallback_columns`、`source_column_detection`。

**校验诊断**：`qa_report.format_source.rules_schema_diagnostics` 列出 `valid_roles/invalid_roles/normalized_fields/warnings`；若某角色无任何可识别字段会告警而不是悄悄消失，看到告警先修规则。`format_source.visual_only_rule_sanitized` 会记录弱来源下被丢弃的纯视觉字段。上游也支持“规则文本/字体”被错误提取时的手工修正；本技能只从用户文字/PDF 明确格式句提取，不做视觉推断。

## 6. 模板文字规则的边界

- 只把“明确说格式”的句子当规则，例如“正文五号宋体”“摘要：楷体小5号”“图题小五号宋体居中”“表题小五号黑体”“一级标题四号黑体居中”“固定值20磅”“1.5倍行距”“首行缩进2字符”“悬挂缩进2字符”“英文 Times New Roman”。
- 普通指导语（“点击在线查询分类号”“请在此处输入标题”“分号隔开”）不是格式规则；被判定为模板说明/占位的角色样例段落，其直接格式不可信：只保留规则明确锁定的属性，其余按语言用回退补齐。
- 模板正文完全无文字规则时终端提示 `no template prose/user text rules detected; role styles will fall back to template XML`，此时干净模板仍用模板样式；若某角色样例被识别为指令文本且样式无有效段落格式，才会用回退补全该角色（`granular_fallback_applied`）。
- 不要为了让某角色用回退而删掉模板样式；也不要为了让模板文字规则生效而手改模板文档内容（目标模板原件不应被修改）。

## 7. 直接格式清理、摘要标签与元数据行

- 角色绑定后默认清理直接段格式/字符格式（列表见 `preservation-rules.md` §3），使角色样式真正生效；`--keep-direct-formatting` 关闭时输出可能残留旧字体/颜色/行距并触发风险。
- 角色绑定后引擎立即做一次**格式一致性 QA**：核对段落 `pStyle` 与 `role_map`、已安装角色样式与 `style_spec`；对确定性错绑/覆盖做自动修复并记 `format_conformance_qa`（`ok`、`style_repairs`、`paragraph_repairs`）。若 `ok=false` 且存在未解决项，会进风险项 `format_conformance_unresolved`，不要当成功交付。
- **摘要/关键词标签加粗**：仅在文本规则路线（含 PDF 规则、空白承载）下启用：按 `摘要`/`关键词`/`Abstract`/`Keywords` 等标签前缀，将标签 run 设粗体、其后内容显式非粗体（必要时拆分 run）；模板路线不改标签加粗，沿用模板角色样式/模板文字规则。
- **中文元数据制表位**：任何路线，只要目标含 `中图分类号`+`文献标志码`（同段或相邻两段），规范为一个左对齐段：`中图分类号：…<tab>文献标志码：…`，右制表位位置 = 页面宽度 − 左/右边距（正文边界），并迁移可能的段落级 `sectPr`；检测同段重复空格并替换为 tab。该段不再两端对齐；统计写入 `metadata_tab_layout`。

## 8. 命名匹配路线（`--style-mode name`）

仅当用户明确知道目标与模板的 `w:name` 样式一一对应、且目标样式名规范时使用：按名称复制模板样式到目标并绑定；不生成角色样式，不运行角色映射/一致性修复。默认一律 `--style-mode role`；不要用名称匹配去“猜”风格。

## 9. 中间文件导读（内部用）

- `style_spec.json`：`version`、`priority`、`_meta`（source_type、fallback_language、fallback_columns、evidence_priority、notes）、`roles[role]`（`style_id/display_name/type/based_on/next`、`font`/`paragraph` 摘要、`pPr_xml/rPr_xml/style_xml` 权威 XML、`text_rule`、`source_route/source_style_id/source_style_chain`、`granular_fallback_applied`、`source_paragraph_format_trusted`、`template_hint_colors_removed` 等）。
- `role_map.json`：`paragraphs[]`（index/role/style_id/original_style_id/text/source/refine_reason/heading_numbering_conflict_resolved 等）与 `assigned` 计数。
- 这两个文件只用于审计/复用，**不是交付物**。

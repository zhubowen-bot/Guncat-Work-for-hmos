---
name: journal-format
description: >-
  当用户要求把学术论文、学位论文或会议论文的 .docx 按期刊模板、作者指南或明确格式规则排版修复时使用。
  直接编辑 OpenXML 包，保留正文、公式、图片、OLE、表格与关系，输出新 DOCX 并做结构 QA；
  不用于写作、润色、翻译、降重、补引用、内容改写，也不做无依据的视觉仿排。
metadata:
  guncat:
    title: 学术论文 DOCX 排版与修复
    category: academic
    interactive: false
    resources:
      references/preservation-rules.md: 保留边界、不可变不变量、禁止重建与 Word 目检责任
      references/style-routing.md: 角色识别、模板抽取、rules.json 契约、证据优先级与直接格式清理
      references/equations-tables-sections.md: 公式制表位、三线表、分节/页面/页眉页脚、水印与宽对象适配
      references/references-numbering-superscripts.md: 参考文献编号修复、上标映射与标题自动编号冲突
      references/explicit-postprocess-qa.md: 显式后处理操作、QA 审计字段、风险项到交付说明的映射
      scripts/format_docx.py: OpenXML 排版引擎（模板/显式规则/PDF 文本规则 → 新 DOCX + QA）
      scripts/qa_audit.py: 只读结构 QA 审计（页面/样式/表格/图片/字段/标题/包）
      scripts/explicit_postprocess.py: 显式后处理（题注/正文引用标记/参考文献前缀/图表后移）
      scripts/extract_pdf_format.py: 从 PDF 提取显式文本格式规则与回退栏数（pypdf 优先）
      assets/fallback_ooxml_spec.json: 中英文单双栏 OOXML 回退样式库（文本规则路线未声明属性的补全来源）
---

# 学术论文 DOCX 排版与修复（journal-format）

直接编辑目标 `.docx` 的 OpenXML 包完成期刊/学位论文格式排版，不经 `python-docx` 重建文档。正文、OMML 公式、图片、OLE/MathType 对象、表格、脚注/字段与关系留在原处；输出是新 DOCX，原文默认不覆盖。

## 1. 适用与硬边界

**适用**：用户明确要求把一份真实的 `.docx` 论文按另一份原生 `.docx/.dotx` 期刊模板、明确文字/JSON 格式规则，或期刊作者指南 PDF 中的显式文字规则排版/修复。

**不适用**：论文写作、润色、降重、翻译、摘要/结论重写、文献检索、补引用、验证引用、改数据或图表内容、绘制图形。这些不是排版能力，不能顺手做。

按以下顺序做边界检查，失败就停下来问，不要先读文件或跑脚本：

1. **复合请求硬停止（最高优先级）**：同一请求只要同时包含论文 DOCX 排版和任何非排版诉求（写作/润色/翻译/降重/补文献/查 DOI/验证引用/扩写摘要/改数据/重画图表等），整单暂停。只回复一句澄清，点名非排版诉求，并给出二选一：`A. 只做 DOCX 格式排版：按已提供的目标文档、内容和参考文献原样排版。` / `B. 这是复合任务：先拆分并处理非排版部分，之后再进入排版。` 用户明确选 A（或明确忽略其它诉求只排版）之前，不读文件、不跑脚本、不改文档。用户选 B 时，本技能不负责非排版部分。
2. **目标文档必须是用户提供的真实 `.docx`**。缺失、或只有 `.doc`/`.dot`/`.pdf`/图片/网页时，不转换、不伪造，请用户提供 `.docx`（旧 `.doc` 请其先在 Word/WPS 另存为 `.docx`）。
3. **必须同时有格式来源**，三选一：原生 `.docx/.dotx` 模板；用户明确写出的格式要求（文本或 rules JSON）；可提取显式文字规则的 PDF 作者指南。三者都没有就停：请用户上传模板或给出具体规则（字体、字号、行距、缩进、对齐、页面、页眉页脚等），不要按“常见期刊格式”臆造。
4. **看不到版式就不猜**：截图、网页、样刊扫描版只能作为用户明确文字要求的补充线索；没有文字规则时，不得从视觉观感反推字号、字体、对齐、缩进、页边距或分栏。用户只给截图且无规则文本 → 请其提供模板或逐项写出规则。
5. **不承诺视觉渲染验收**：本环境没有 Word/LibreOffice/GUI/浏览器，也不做自动渲染或前后渲染对比。脚本只做 OpenXML 结构 QA；分页、缩进观感、三线表粗细、公式基线、图片与 OLE 占位、上标位置必须由用户在本机 Microsoft Word/WPS 打开目检。不要声称已看过渲染结果或“视觉一致”。
6. **只输出新文件**：`-o` 不得等于目标或模板；目标原件保持不变。交付物只有最终 `.docx`，`style_spec.json`、`role_map.json`、`qa_report.json`、`format_report.json` 等中间 JSON 仅内部审计，除非用户明说不要默认外发。

## 2. 路由决策

先按用户给的材料选定唯一主路线；所有路线最终都走同一个角色样式 + OpenXML 编辑引擎：

| 用户材料 | 路线 | 命令要点 |
|---|---|---|
| 目标 `.docx` + 原生 `.docx/.dotx` 模板 | 模板路线 | `-t template.docx -i paper.docx -o out.docx` |
| 目标 `.docx` + 用户明确格式规则（文本/JSON） | 显式规则路线 | 把规则整理为 `rules.json`，`-i paper.docx -o out.docx --rules-json rules.json`（无模板时引擎自动用内置空白承载包，页面/样式来自规则+回退） |
| 目标 `.docx` + 模板 + 部分明确规则 | 模板路线 + 用户规则覆盖 | `-t template.docx -i paper.docx -o out.docx --rules-json rules.json`；用户规则的属性优先于模板文字/XML |
| 目标 `.docx` + 作者指南/投稿须知 PDF | PDF 文本规则路线 | 先 `extract_pdf_format.py guide.pdf --out-json evidence.json --rules-json pdf_rules.json [--body-cols 2]`，再 `-i paper.docx -o out.docx --rules-json pdf_rules.json` |
| 只给网页作者指南 | 文字规则路线 | 用 `web_fetch` 读取可访问的文字说明，把其中明确的格式条款人工/脚本整理成 `rules.json`；不复制网页版式，不猜未写明的属性。没有可用文字且无模板 → 停止询问 |
| 只有目标 `.docx`，无模板也无规则 | 停止 | 请用户上传模板或写出格式要求 |

规则：模板路线的证据优先级是 `用户规则 > 模板正文显式文字规则 > 模板代表段落直接格式 > 模板样式 XML > 文本规则路线的回退`；文本规则路线（含 PDF 文本规则、纯 rules）是 `用户规则 > 提取文本规则 > 回退样式库（未声明属性）`。显式文字/JSON 规则声明的属性永远优先于回退，不得被回退覆盖。

PDF 作者指南只作**文字规则**来源：`extract_pdf_format.py` 用 `pypdf` 提取可选中文本并解析角色句式（如 `Body text: Times New Roman 12 pt, single line spacing, justified.`），输出 `pdf_rules.json`。PyMuPDF 仅在可用时辅助栏数几何推断；不可用时回退单栏，双栏排版请显式加 `--body-cols 2`。PDF 不提供 `styles.xml`、样式继承、编号定义、表格边框、公式制表位等，不能伪装成 Word 模板。

## 3. 核心工作流

1. **释放脚本**：`extract_skill_assets("journal-format")`，工作区得到 `.skills/journal-format/`。之后都在工作区根目录用 `shell` 运行 `python3 -B .skills/journal-format/scripts/...`（或 `run_python` 等价调用）。
2. **确认输出位置与审计位置**：例如 `work/journal-format/out.docx`、`work/journal-format/qa/`；目标文件不可被覆盖。
3. **编辑前先读保留规则**：`references/preservation-rules.md`。任何情况下都不许改用 `python-docx` 从零重建论文。
4. **整理/确认格式来源**：
   - 模板路线：确认模板是真实 `.docx/.dotx` 且包含目标期刊的样式/页面/页眉页脚。模板正文若含“正文五号宋体”这类显式说明，引擎会优先读取；若模板只是指令示例且无可靠段落格式，则用文字规则锁定的属性 + 回退补全其余属性。
   - 显式规则：按 `references/style-routing.md` 写 `rules.json`；只写用户确实给出的属性，不补想象。字号用 Word 半磅值（10.5pt→`21`，12pt→`24`），行距写 `1.5`/`single`/`double` 或 `{line,lineRule}`，引擎会归一化为整数 twip；描述性文本由你映射为字段，不确定的项不要写。
   - PDF：先跑 `extract_pdf_format.py`，检查 `pdf_rules.json` 的 `roles` 是否合理；未识别出任何显式规则时不要硬跑模板路线，按标准回退+风险提示处理或请用户补充规则。
5. **可选预检**：`qa_audit.py template.docx`、`qa_audit.py paper.docx` 记录基线（段落/表格/图片/公式/OLE/节数/字段数），后续用来比对保留性。
6. **涉及特殊面时先读对应参考**：页面/分节/页眉页脚/表格/公式/分栏 → `references/equations-tables-sections.md`；编号/上标/引用 → `references/references-numbering-superscripts.md`；题注/引用标记改写/图表移动到参考文献后 → 只有用户或来源文字明确要求时才读 `references/explicit-postprocess-qa.md`，绝不因为模板看起来如此就开启后处理。
7. **运行排版引擎**（在 workspace 根目录，输出新文件；建议同时落盘内部审计）：

```bash
python3 -B .skills/journal-format/scripts/format_docx.py \
  -t work/journal-format/template.docx \
  -i work/journal-format/paper.docx \
  -o work/journal-format/paper_formatted.docx \
  --role-map-out work/journal-format/qa/role_map.json \
  --style-spec-out work/journal-format/qa/style_spec.json \
  --qa-report-out work/journal-format/qa/qa_report.json \
  --format-report-out work/journal-format/qa/format_report.json
```

   - 只有显式规则时去掉 `-t`，改为 `--rules-json work/journal-format/rules.json`；引擎内部合成空白承载包，采用文本规则路线（标准回退页面、不迁移页眉页脚/支持文件）。
   - 可选参数：`--no-page`（不套页面）、`--no-header`（不套页眉页脚）、`--no-style`（不套角色样式/不清直接格式）、`--no-support`（不复制 settings/fontTable/theme）、`--keep-direct-formatting`（保留目标段落/字符直接格式，会与目标样式冲突，慎用）、`--style-mode name`（仅当已知目标与模板 `w:name` 完全对应；默认 `role`）、`--allow-table-width-override`（允许模板表宽覆盖目标表宽，默认保留目标表宽）、`--body-cols 1|2`（文本规则回退/混栏模板的正文栏数）、`--overwrite`（允许覆盖已存在的输出）。
8. **读运行摘要与 QA，不要只看退出码**：
   - 终端会打印角色绑定计数、格式一致性修复、参考文献编号修复、公式制表位应用、表格三线表/宽对象适配、上标统计、元数据制表位、`Final structural QA summary` 与“需本机 Word 目检”的提示。
   - 读 `qa_report.json` 的 `format_conformance_qa.ok`、`final_audit.summary`、`final_audit.tables.issues`、`final_audit.images.issues`、`final_audit.headings.issues`、`visual_verification`；读 `format_report.json` 的 `risk_items`，把真实风险转成对用户说的“需要特别确认”。
   - 角色映射由内容启发式决定。打开 `role_map.json` 检查每个可见段落：标题/作者/单位/摘要/关键词/各级标题/正文/图题/表题/公式/参考文献/元数据是否符合预期；发现误判时不要硬交付。可先 `--style-spec-out style_spec.json --role-map-out role_map.json`，修正 `role_map.json` 中各段 `role`（每个非空正文段落都要有条目，索引连续），再用 `--style-spec-in style_spec.json --role-map-in role_map.json` 锁定重跑（`--role-map-in` 必须与 `--style-spec-in` 成对使用）。
9. **显式后处理（仅当明确要求）**：用户或来源文字明确要求“正文引用 [1] 改 (1) 且斜体”“参考文献前缀改 1.”“图题统一 Fig. N:”“表格/图片块放到参考文献后”等，才写 `postprocess_ops.json`（`{"enabled": true, "operations": [...]}`）并追加 `--explicit-postprocess-json work/journal-format/postprocess_ops.json --explicit-postprocess-report-out work/journal-format/qa/postprocess_report.json`；也可把 `postprocess_operations` 写进 `rules.json` 的 `_meta`，引擎自动生成并执行后处理。只看风格排版时禁用。后处理失败或 `preservation_issues` 非空 → 不交付，修正操作范围或回退到只排版版本。
10. **最终结构 QA**：`python3 -B .skills/journal-format/scripts/qa_audit.py work/journal-format/paper_formatted.docx --out-json work/journal-format/qa/final_audit.json`；与 `target` 基线比对表格/图片/OLE/嵌入对象/字段/段落数，确认 zip 可读、`word/media/*` 与 `word/embeddings/*` 字节未变、关系 ID 全在、公式 OMML 文本序列未变。脚本已内嵌 `final_audit`，独立运行用于复核。
11. **交付**：`select_artifacts(["work/journal-format/paper_formatted.docx"])`，按第 6 节写简短用户说明；中间 JSON 不链接、不作为交付物。

## 4. 角色与样式（速查）

引擎把目标非空段落按内容映射到角色并绑定生成的角色样式（样式 ID 固定为 `1title`、`2author`、`3affiliation`、`4abstract`、`5keywords`、`6heading1`、`7heading2`、`8heading3`、`9body`、`10figurecaption`、`11tablecaption`、`12referencesheading`、`13referenceitem`、`14equation`、`15englishtitle`、`16englishauthor`、`17englishaffiliation`、`18englishabstract`、`19englishkeywords`、`20metadata`、`21citationformat`）。

- 显示公式/OMML 段落优先识别为 `equation`，不会被当正文或普通图片段。
- 图题/表题匹配 `图N`/`表N`/`Fig. N`/`Figure N`/`Table N` 等前缀，优先于作者/单位启发式；英文论文前 8 段内的 `Figure 1:`/`Table 1:` 也按题注处理。
- 摘要/关键词标签支持 `摘要：`、`关键词：`、`Abstract:`、`Keywords:`、`Key words:` 等变体；英文前置区（标题/作者/单位/摘要/关键词）映射到 `english_*` 角色，其样式未在模板定义时回退到对应中文字号/字体规则或回退库。
- 模板角色识别基于 `w:styleId`/`w:name` 语义（Title/Author/Affiliation/Abstract/Keywords/Heading 1/2/3/FigureCaption/TableCaption/ReferencesHeading/ReferenceItem/BodyText 等），不信任目标文档自带的样式名。目标文档原有直接格式（字体/字号/颜色/加粗/缩进/行距/对齐等）默认清理，让角色样式生效；`w:vertAlign` 上标、公式、图形、OLE 等结构属性不在清理列表。
- 模板正文若出现“正文宋体五号”“一级标题四号黑体居中”“摘要：楷体小5号”等显式说明，会作为模板文字规则优先于模板 XML；其中未声明的属性才由回退补全。干净的原生模板（样式 XML 自带有效段落格式）直接继承模板样式，不被回退覆盖。

角色映射细则、规则 JSON 字段、模板文字规则、直接格式清理与人工锁定流程见 `references/style-routing.md`。

## 5. 关键规则与脚本

### 5.1 `scripts/format_docx.py`

必填 `-i TARGET -o OUTPUT`；`-t TEMPLATE` 仅模板路线给，纯规则路线省略并由引擎合成空白承载包。输出必须是不等于目标/模板的新路径；已存在需 `--overwrite`。支持 `--format-source-type {docx_template,native_docx_template,text_rules,plain_text_rules,blank_carrier_template}`（省略时：有模板→`docx_template`，无模板→`text_rules`）。`--rules-json` 接受 `{"roles": {...}}` 或顶层角色映射；`_meta` 可带 `source_type`、`fallback_columns`、`fallback_language`、`postprocess_operations`。

审计/复用输出（全部可选，默认不生成）：`--style-spec-out/in`、`--role-map-out/in`、`--superscript-map-out/in`、`--equation-layout-map-out/in`、`--table-format-map-out/in`、`--reference-numbering-map-out/in`、`--format-report-out`、`--qa-report-out`、`--explicit-postprocess-report-out`。中间文件不要当交付物。

### 5.2 `scripts/qa_audit.py`

`python3 -B .skills/journal-format/scripts/qa_audit.py FILE.docx [--out-json report.json]`，只读。输出 `sections`（页面/页边距/栏/页眉页脚引用）、`formatting`（段落样式分布、直接格式计数与样例）、`tables`（行列/网格/表宽/边框/三线表问题）、`images`（drawing 种类/关系/锚/固定行距风险/背景水印）、`fields`（PAGE/TOC/REF 等）、`headings`（层级跳变/编号问题）、`package`（部件数与 media/embeddings/charts/rels 计数）与 `summary`。

### 5.3 `scripts/extract_pdf_format.py`

`python3 -B .skills/journal-format/scripts/extract_pdf_format.py guide.pdf --out-json evidence.json --rules-json pdf_rules.json [--max-pages 8] [--body-cols 2]`。`pypdf` 提取可选中文本（首选，环境内置）；PyMuPDF 仅在可用时补充几何/栏数；`pdf_rules.json` 只写入显式文本规则与 `_meta.source_type=text_rules`、`fallback_columns`、可选 `postprocess_operations`，不含视觉字体/间距推断。扫描版无文本层 → 明确告知无法提取，请用户给文字规则或 `.docx` 模板。

### 5.4 `scripts/explicit_postprocess.py`

`python3 -B .skills/journal-format/scripts/explicit_postprocess.py IN.docx OUT.docx --ops-json ops.json [--report-out report.json]`；通常经 `format_docx.py --explicit-postprocess-json` 调用。支持 `move_tables_after_references`、`move_figures_after_references`、`normalize_body_citations`、`normalize_reference_prefixes`、`normalize_figure_captions`、`normalize_table_captions`；仅显式要求时启用，详见 `references/explicit-postprocess-qa.md`。

### 5.5 回退样式库

`assets/fallback_ooxml_spec.json` 提供 `zh_single`/`zh_double`/`en_single`/`en_double` 四种变体的角色 `pPr_xml/rPr_xml`、`Normal`/`docDefaults`、三线表边框、公式段落基线、分节与题注策略。只在文本规则路线、模板缺角色或模板文字规则锁定属性后补全缺失属性时使用；干净原生模板不整角色套回退。`--body-cols 2` 时中文/英文双栏回退会保持前置部分单栏、正文起双栏（插入连续分节）；分节位置不确定时保持单栏并提示。

## 6. 交付与用户沟通

最终回复保持简短，先给结论再给必要确认项：

1. 用一句话说明排版完成与输出文件（模板路线/规则路线不必展开内部机制）。
2. `需要特别确认`（仅列真实风险，来自 `format_report.risk_items` 与 QA）：例如非 `.docx` 来源（PDF/纯规则）使用标准回退、PDF 栏数未自动识别或分栏变化、参考文献编号被新增/重排（请核对顺序与编号）、正文引用上标未按模板改写（如模板无证据则原样保留）、公式制表位用计算回退、三线表用回退边框、表格/图片/OLE/浮动对象/页眉页脚水印/分节位置、域（页码/TOC/SEQ）打开 Word 后需刷新（F9 或打印预览）、仍有直接格式未清等。
3. `易出错提示`：始终提醒用户在本机 Microsoft Word/WPS 打开输出，目检分页、页边距、页眉页脚、字体字号、行距缩进、图表、公式与 OLE 显示、上标和参考文献编号；本环境不渲染，不能替代人工目检。
4. 若格式来源不是原生 `.docx` 模板，说明容器证据较弱、文字规则已按其声明优先应用，建议下次给 `.docx` 模板或更完整的规则文本。
5. 不列出中间 JSON、不堆砌“成功套用了哪些样式”。最后以文件链接/交付物收尾，并可加一句“如仍有个别位置不对，请指出段落，我可以继续调整。”

## 7. 验收清单（交付前逐项）

- [ ] 目标是真实 `.docx`；模板（若有）是原生 `.docx/.dotx`；输出为新文件，原目标未被修改。
- [ ] 目标文本未丢失：`w:t` 文本内容除参考文献前缀、中文元数据行空格改制表位、摘要/关键词标签加粗拆分、显式后处理外全部保留；OMML `m:t` 序列、OLE、图片、表格单元格文本计数与目标一致。
- [ ] `word/media/*`、`word/embeddings/*` 字节与目标一致；目标关系 ID/外链/超链接仍在；输出 zip `testzip()` 为空且含 `word/document.xml`。
- [ ] 页面/页眉页脚：模板路线核对 `sections` 页宽高、页边距、页眉页脚文本与 PAGE 字段来自模板且旧水印/旧页眉已替换；规则路线核对回退页面与未迁移旧页眉页脚（符合预期并提示）。
- [ ] 角色：`role_map.json` 无标题/作者/摘要/题注/公式/参考文献明显误判；关键角色段落 `pStyle` 为对应角色样式；正文等直接格式已清（上标/公式/tab 等结构保留）。
- [ ] 样式：模板路线核对关键角色字体、字号、行距、缩进、对齐与模板一致（抽象/关键词不被回退误覆盖）；规则路线核对用户声明的属性全部生效、未声明属性来自回退，`Normal`/`docDefaults` 与正文规则一致。
- [ ] 公式：OMML 原样保留；编号公式段落有中心/右制表位，位置按当前节/栏宽计算；未把公式内容改写。
- [ ] 表格：行列/合并/文本/宽度保留；题注样式正确；三线表边框写在单元格级（首行顶线、表头下线、末行底线、无竖线/内格线；多行表头有层级分隔线）并已在风险项提示目检。
- [ ] 参考文献：只对 `reference_item` 段落补/改编号；正文引用标记不被误改（除非显式后处理）；上标仅在模板/规则有证据时应用，作者单位上标不丢。
- [ ] 显式后处理（若启用）：`ok=true`、`preservation_issues=[]`、操作计数与用户要求一致；未启用时不得出现题注/引用标记改写。
- [ ] `qa_report.format_conformance_qa.ok=true`，`visual_verification.required=true`；未把内部 JSON 当交付物；最终回复包含本机 Word 目检提醒。

## 8. 参考文件导航

| 文件 | 何时读 |
|---|---|
| `references/preservation-rules.md` | 每次编辑/重打包前必读；核对不变式、保护边界、禁止项、失败回退 |
| `references/style-routing.md` | 写 `rules.json`、判断来源优先级、审阅 `role_map`、处理模板文字规则/样式来源/直接格式清理/人工锁定 |
| `references/equations-tables-sections.md` | 目标含公式/OMML/OLE、表格、分节、分栏、页眉页脚、水印、宽图宽表时 |
| `references/references-numbering-superscripts.md` | 处理参考文献编号、正文引用上标、作者/单位上标、标题自动编号冲突时 |
| `references/explicit-postprocess-qa.md` | 仅在用户/来源文字明确要求改题注/引用标记/参考文献前缀/图表位置时；以及解读 QA 报告、审计字段、输出风险项与交付话术时 |

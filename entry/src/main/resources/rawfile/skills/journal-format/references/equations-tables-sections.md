# 公式、表格、分节与页眉页脚

当目标含显示公式/OMML、OLE/MathType、表格、分节/分栏、页眉页脚、水印、宽图宽表时读本文件。所有操作均在目标 OpenXML 上原位进行；本环境无渲染器，视觉结果由用户在本机 Word/WPS 目检。

## 1. 公式与 OLE/MathType

- **识别**：显示公式段落归 `equation` 角色（`14equation` 样式），优先于正文/作者/题注。识别覆盖 OMML（`m:oMathPara`/`m:oMath`）及公式型段落特征；普通文本里手打的“E=mc²”不会被识别为公式。
- **保留**：`m:oMath`、`m:oMathPara`、`m:r`、`m:t`、`m:sSup` 等公式 XML 原样保留；公式内容不被改写、不被重排成文本。OLE/MathType（`w:object`/`o:OLEObject`/`v:shape`/`v:imagedata`/`word/embeddings/*`）原样保留；预览图不是普通插画，**不参与**“图移到参考文献后”等操作。
- **编号与制表位**：
  - 模板有公式制表位证据时按模板（`equation_layout_map.json` 可复用/审计）。
  - 无模板证据（或文本规则/空白承载路线）时按编号公式段落所在节/栏的正文宽度计算回退：中心制表位 = 正文宽度 / 2，右制表位 = 正文宽度（twips），写到该段 `w:pPr/w:tabs`（`center` + `right`），并在公式前/编号前补 `w:r/w:tab`，使编号右对齐、公式居中；不触碰 `m:*` 内容。双栏章节用**栏宽**而不是页宽；超宽/多节时按各段所在节分别计算。
  - 实测样例：A4、左右边距 2.5cm/2.3cm → 正文宽 9185 twips，公式段 tabs 为 center=4592、right=9185；同一目标用 `--body-cols 2` 走双栏回退时，正文栏宽 4609 twips，tabs 为 center=2304、right=4609。
  - 公式段原有直接制表位在直接格式清理时会被清掉，再由本步骤按证据/回退重建；普通正文段落的制表位不保留。无编号公式也会套用样式/保持居中，不强行加编号。
  - 行内公式（`m:oMath` 与其他文本同段）仅计数/保留，不按显示公式重排。
- **高内联内容行距**：含 OMML/OLE/`w:drawing`/`w:pict`/`w:object` 的段落若有效行距是 `lineRule="exact"`（直接或来自角色样式），会写直接段间距覆盖为 `lineRule="auto"`，避免公式/对象被裁切；普通文本段不改。QA 的 `images.issues` 会列残留 `fixed_line_spacing_high_inline_content`。

## 2. 表格格式

- **证据**：模板含可用表体 XML 时按模板抽取表体格式（`table_format_map.json` 可复用/审计）；模板无表、只有占位表、或文本规则路线/空白承载路线时，使用对应语言/栏数的内置**三线表回退**（并记风险 `table_three_line_fallback`）。
- **三线表写法**（回退/模板证据不足时）：同时写表级 `w:tblBorders` 与**逐单元格** `w:tcBorders`，避免某些 Word/WPS 版本忽略表级边框：
  - 首行：顶线粗（`single, sz=12`，约 1.5pt），表头下线细（`single, sz=8`，约 1pt）；
  - 末行：底线粗（`sz=12`）；
  - 左/右/内部竖线/内部横线：`val="none"`；表级 `tblBorders` 同样 top/bottom 为粗线、其余 none。
  - 多行表头：按合并拓扑、跨列表头、短标签行、首个数据样行等启发式推断表头行数，在最终表头行下画表头下线（`sz=8`），并在多行表头层级间画细水平分隔线（`sz=6`）；不是简单“永远第一行”。无表头/复杂合并表的表头推断可能不准确，需目检。
  - 单元格垂直对齐设为居中、适度单元格边距（回退值）；不改单元格文字、公式、图片、合并关系与行列数。
- **宽度**：默认保留目标 `tblW`/`tblLayout`（风险 `table_width_preserved`），仅当模板有明确宽度或加 `--allow-table-width-override` 时允许模板覆盖。目标表宽为 auto/缺失时可能渲染不一致，QA 会报 `auto_or_missing_table_width`；若目标单元格宽度与 `tblGrid` 不一致会报 `cell_width_grid_mismatch`——这些是目标自带几何问题，建议在风险项中说明或让用户确认表宽。
- **多栏正文区宽对象适配**：正文节为双栏/多栏时，引擎把超出栏宽的内联/浮动图形按比例缩到栏内（保留纵横比与媒体字节），把超宽表格整体收窄到栏宽内（保留行列/合并/文本/单元格内容；按比例改表宽与网格/单元格宽）。报告 `Fitted wide objects to multicolumn column width` 及风险项；这类缩放只保证结构上不溢出栏边界，实际显示仍需 Word 目检。
- **合并/跨页/重复表头**：不重写 `w:tblHeader`、`w:cantSplit`、`w:vMerge`/`w:gridSpan` 等拓扑（除非模板表体格式映射明确包含对应行属性），保留原样。表题段落（`表1 …`）按 `table_caption` 角色样式，不参与表体边框修改。
- **图题**同理按 `figure_caption` 样式；图片段落本身属于正文流（通常 `9body` 或保留段），图片 media 字节不变。

## 3. 页面、分节与分栏

- **模板路线**：从模板 `sectPr` 提取页面尺寸（`pgSz`）、页边距（`pgMar`，含 header/footer/gutter）、栏（`cols`）、页眉页脚距离等，按位置映射到目标节（包括段落级 `pPr/sectPr` 表示的中间分节），套到目标**每一个**节；节数/版式与模板不一致时按模板最后一节或位置规则处理并记 `section_structure` 报告。模板混栏（前置单栏、正文双栏）按模板的分节结构与栏数复刻到目标。
- **文本规则/空白承载路线**（`--format-source-type text_rules` 等）：不读目标/载体页边距，页面来自内置回退变体：`zh_single`/`en_single`（单节单栏）或 `zh_double`/`en_double`（前置单栏 + 连续分节 + 正文双栏）。双栏时必须能在目标正文起点定位才插入连续节符（如标题/作者/摘要/关键词之后、正文首个标题/正文段之前）；目标结构不明确则保持单栏并在风险项/输出中警告，不把整篇（含标题作者）硬套双栏。`--body-cols 1|2` 或 `_meta.fallback_columns` 可强制。
- **分栏切换风险**：单栏↔双栏/混栏迁移可能改变图片、表格、浮动对象、公式、题注、分页与对象锚定；属高风险操作。用户明确要求或模板明确如此才做，并必须在“需要特别确认”中提示用户目检分节位置与宽对象。
- **页面/节成功判据**：`qa_report.final_audit.sections` 中每节 `pgSz/pgMar/cols/headers/footers` 符合路线预期；节数：模板路线按模板节结构，规则单栏=1，规则双栏=2（前置单栏 + 正文 `cols.num=2`）。

## 4. 页眉页脚与字段

- **模板路线**：`get_header_footer_map` 读取模板的 `header*.xml/footer*.xml` 及关系，复制模板页眉页脚部件到目标包并重建关系（按 default/first/even 等类型）；删除目标原有旧页眉/页脚引用（旧页眉页脚部件可能仍留在包内但不被引用），把模板引用写到目标每个节。模板页脚中的 `PAGE`/`NUMPAGES` 等域保留，输出可显示页码域；域可能需要用户在 Word 中刷新（F9/打印预览），风险项 `word_fields_need_refresh`。
- **规则路线**：不迁移模板页眉页脚（没有模板页眉页脚可迁）；目标的旧页眉/页脚引用与字段保留，不覆盖用户自带页码。此时不要声称“页眉页脚已按期刊设置”；若用户要求页眉页脚，请其提供 `.docx` 模板或明确文字规则后人工处理。
- **水印清理**：任何路线在套页面/页眉页脚前扫描目标 `header*.xml/footer*.xml`：仅删除纯图形段落中 behind-text 或大尺寸锚定背景图片（典型“样张/示例/Preprint”水印）；保留文本、页码/域、tab/break、正常图片。统计写入 `header_footer_watermark_cleanup`，风险项提示目检。模板提供的水印不会被移除。
- **字段 QA**：`final_audit.fields` 统计 `PAGE/NUMPAGES/TOC/REF/PAGEREF/SEQ` 等 `fldSimple`/`instrText`；`update_sensitive_field_counts` 会进风险项 `word_fields_need_refresh`。在用户说明里提醒：打开 Word 后如页码/TOC/交叉引用未更新，Ctrl+A→F9 或打印预览刷新。
- **页眉页脚图片/锚**：不得把页眉页脚正常 logo/刊名图片当成水印误删；若不确定，保留并在风险项提示。页眉页脚文本若需改字体样式，目前不做逐 run 重排，仅保留模板页眉页脚原样。

## 5. 支持文件与设置

- 模板路线复制模板 `word/settings.xml`、`word/fontTable.xml`、`word/theme/theme1.xml`；目标原有兼容设置（如 `w:compat`）会被模板设置替换。若用户要求保留目标特定设置，使用 `--no-support`。
- 规则路线保留目标上述支持文件不变（实测目标 settings/fontTable/theme 字节一致）；空白承载包仅用于读取/样式生成，其默认支持文件不写入目标。
- 不安装字体、不改系统字体、不嵌入字体；字体回退/缺失由用户 Word 环境决定。

## 6. 验收与风险项对应

- 公式：OMML `m:t` 序列与计数未变；编号公式段落样式为 `14equation` 且有正确节/栏制表位；OLE 对象所在段落不被当普通图/正文改写，行距不被固定值裁切。
- 表格：行列/合并/文本保留；三线表边框在单元格级正确（首行顶线、表头下线、末行底线、无竖线）；表宽保留（或按显式要求覆盖）；几何问题为 0 或已列风险。
- 页面：各节 `pgSz/pgMar/cols` 正确；页眉页脚来自模板（模板路线）且旧页眉文字不再引用；页码域存在；水印清理统计按实际记录。
- 分栏：双栏回退节结构正确；宽图/宽表已适配栏宽或有提示；分栏风险写入“需要特别确认”。
- 风险项关键词：`equation_layout_computed_fallback`、`table_three_line_fallback`、`table_width_preserved`、`table_count_mismatch`、`final_table_geometry_issues`、`header_footer_watermark_cleanup`（stats）、`header_footer_watermark_residue`、`floating_images_present`、`fixed_line_spacing_high_inline_content`、`word_fields_need_refresh`、`section_structure`（report 字段）。

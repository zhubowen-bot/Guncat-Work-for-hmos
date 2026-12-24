# 保留规则、边界与已知限制

编辑或重打包任何 DOCX 之前先读本文件。journal-format 的承诺是：**在目标包上做最小、可审计的格式改动，正文与学术对象不丢、不被重建**。任何会破坏这一点的需求都应拒绝或改用显式审阅流程，而不是硬改。

## 1. 引擎怎么改包（白名单）

`format_docx.py` 把目标 DOCX 解包到临时目录，只编辑必要的 XML 部件，再以目标原有部件为底重新打 zip：
- 原目标部件（正文、样式、编号、页眉页脚、媒体、嵌入对象、关系、自定义 XML、脚注/尾注、文档属性等）全部先原样保留；模板路线只替换/新增白名单内的部件，文本规则路线不复制模板支持文件。
- 目标 `word/document.xml`：
  - 给非空正文段落写 `w:pStyle`（角色样式 `1title`…`21citationformat`）；清理段落级/字符级直接格式（见 §3）。
  - 参考文献 `reference_item` 段落按模板/回退模式补、改可见编号前缀（只改前缀，不改条目正文）。
  - 文本规则路线/空白承载路线对摘要、关键词段的首标签做 run 级加粗、内容显式非加粗。
  - 中文 `中图分类号` + `文献标志码` 元数据行规范为一个左对齐段 + 右制表位（必要时合并相邻两段并迁移段落级 `sectPr`）。
  - 编号公式段落写中心/右制表位与 tab run；不碰 `m:oMath`/`m:oMathPara` 内容。
  - `--body-cols 2` 的文本规则回退在正文起点插入连续分节符，使前置部分单栏、正文双栏。
  - 仅显式要求时运行显式后处理（题注前缀/正文引用标记/参考文献前缀/图表块后移），见 `explicit-postprocess-qa.md`。
- `word/styles.xml`：安装/更新角色样式与空白承载路线的 `Normal`/`docDefaults`；模板路线保留模板样式并加角色样式。
- `word/numbering.xml`：仅当角色样式带 Word 自动编号（`w:numPr`）时，把模板对应 `num`/`abstractNum` 定义复制到目标并重映射新 ID。
- `word/header*.xml`/`footer*.xml` 与关系：仅模板路线把模板页眉页脚及引用迁移到目标（按 default/first/even 类型）；规则路线不迁移模板页眉页脚。
- `word/settings.xml`、`word/fontTable.xml`、`word/theme/theme1.xml`：仅模板路线复制；规则/空白承载路线保留目标自己的支持文件。
- 所有 `.rels` 重新序列化时保持默认包关系命名空间 `http://schemas.openxmlformats.org/package/2006/relationships`，不产生 `ns0:Relationships`。
- 表体三线表边框/单元格垂直对齐、多栏正文区超宽表格/图形适配、公式制表位、高内联内容固定行距保护，见 `equations-tables-sections.md`。

任何不在上述范围的改写都不应发生。不要用 `python-docx` 的 `Document.save()` 对输出再存一次，也不要用 Word/WPS/LibreOffice 重新保存来“修正”输出——那会重建 XML 并可能改变 OMML、OLE、域、锚与编号。

## 2. 不可变内容与应验证的不变量

必须保持（除非用户显式要求显式后处理，且仅限该操作允许的文本前缀/标记）：

| 对象 | 期望 | 验证方式 |
|---|---|---|
| 正文文本 | 所有原 `w:t` 文本节点仍在；文本规则路线仅参考文献条目前缀可能新增，题注/引用仅在显式后处理时变化 | 解包对比 `w:t` 序列；输出多出的非空节点应只来自 [n] 编号、加粗拆分或显式操作 |
| OMML 公式 | `m:t` 文本序列、`m:oMath`/`m:oMathPara` 计数与结构不变 | 对比 `m:t` 列表与计数；公式段落可新增 `w:pPr` 制表位与 `w:r/w:tab`，不得动 `m:*` |
| 图片/图形 | `word/media/*` 字节不变；`w:drawing`/`w:pict` 计数不降（多栏宽对象适配可能改尺寸/缩放，不改 payload 与关系） | 媒体文件 SHA-256；`final_audit.summary.drawing_count` 对比基线 |
| OLE/嵌入对象 | `word/embeddings/*` 字节不变；`w:object`/`o:OLEObject` 保留；MathType 预览图不移动、不当作普通图 | 嵌入文件 SHA-256；`embedding_count`；原始 XML 中 `OLEObject` 计数 |
| 表格结构 | 行列数、合并拓扑、单元格文本、公式/图片负载不变；表宽默认保留（除非 `--allow-table-width-override` 或双栏正文区适配缩放/收窄） | `final_audit.tables` 行/列/grid；单元格文本；目标 `tblW` 对比 |
| 关系 | 目标文档关系 ID/Type/Target 全部保留；外链（hyperlink）`TargetMode="External"` 不改；页眉页脚引用按路线替换 | 解析所有 `.rels` 对比目标集合；目标关系 ID 不应丢失 |
| 字段 | `PAGE/PAGEREF/REF/SEQ/TOC` 等域代码保留；模板页脚 PAGE 域可用 | `final_audit.fields.field_count`；XML 中 `fldSimple`/`instrText` |
| 分节/页面 | 节数符合路线预期（模板分节按位置映射；规则双栏=前置单栏+正文双栏两节） | `final_audit.sections` 的 `pgSz/pgMar/cols/headers/footers` |
| 包完整性 | zip 可读、`testzip() is None`、含 `word/document.xml`、无 0 字节关键部件 | 解包/重打包校验 + `qa_audit.py` |

脚本会在终端打印 `Final structural QA summary` 并写 `qa_report.final_audit` 与 `qa_report.target_before_audit`；`format_report.risk_items` 会在对象/字段计数下降（`qa_object_count_drop`）、固定行距风险、表格几何问题时给出对应条目。**计数下降或文本丢失不得用“应该没事”掩盖**：不得交付，先定位修复或回退。

## 3. 直接格式清理与保护

默认 `clean_direct=True`（`--keep-direct-formatting` 可关闭，但输出更可能与目标旧格式冲突，并出现 `final_direct_run_formatting_remaining` 风险）：
- 清理的段落级标签：`jc`、`spacing`、`ind`、`rPr`、`contextualSpacing`、`keepNext`、`keepLines`、`widowControl`、`outlineLvl`、`tabs`、`textAlignment` 等。其中公式/元数据段的 `tabs` 由后续专门步骤重建。
- 清理的字符级标签：`rFonts`、`sz`、`szCs`、`b`、`bCs`、`i`、`iCs`、`color`、`highlight`、`shd`、`u`、`smallCaps`、`caps`、`strike`、`dstrike`、`kern`、`spacing`、`position`、`fitText`、`em`、`lang`。
- **不清理** `w:vertAlign`（上标）、`w:rPr` 中不在列表的结构属性、`w:drawing`/`w:pict`/`w:object`/`w:fldChar`/`w:footnoteReference` 等 run 内容。上标随后由上标映射按证据保留/重施（见 `references-numbering-superscripts.md`）；在模板没有正文引用上标证据时，正文引用标记原样保留。
- 目标原有的标题样式/主题色/加粗/大字号会被替换成角色样式，因此原文档视觉上会显著变化；这是排版目的，不是内容变化。

## 4. 特殊保护

### 4.1 高内联内容与固定行距

段落含 `w:drawing`、`w:pict`、`w:object`/OLE/MathType 或 `m:oMath`/`m:oMathPara` 时，若其有效段落行距（直接 pPr 或绑定角色样式）为 `w:lineRule="exact"`，引擎会在该段直接写 `w:spacing w:lineRule="auto"` 覆盖，避免高图/公式/对象被固定行距裁切。普通纯文本段不改；已在 QA 的 `images.issues` 中检查 `fixed_line_spacing_high_inline_content`。即使如此，图片/公式/OLE 的垂直占位仍要用户在本机 Word 目检。

### 4.2 页眉页脚水印清理

在套页面/页眉页脚之前，引擎扫描目标 `word/header*.xml`/`footer*.xml`，仅移除**纯图片且为 behind-text 或大尺寸锚定背景**的段落（`remove_header_footer_background_watermarks`）；保留含可见文字、页码域、制表/换行、正文图片或正常页眉页脚内容的段落。统计写入 `header_footer_watermark_cleanup` 并在风险项提示目检。若水印是文字/形状组合或普通图片，可能不会被移除：不要手动删正文图片；在交付说明里提示用户检查。

### 4.3 无渲染环境与目检责任

本环境没有 Microsoft Word、LibreOffice、GUI、浏览器、PDF 光栅化器或自动渲染对比：
- 已移除上游的 LibreOffice 兼容性 QA、渲染对比、PNG diff 与旧 Word 转换路径；
- 所有视觉/分页结论只能由用户在本机 Word/WPS 打开输出后确认；
- `qa_report.visual_verification.required` 恒为 `true`、`automated_render_qa=false`；`format_report.risk_items` 始终包含 `local_word_visual_check_required`；
- 不要编造“已渲染/已目检/与模板像素一致/页数正确”。

## 5. 输入边界与拒绝项

- **目标**：必须是真实 `.docx`。扩展名不是 `.docx`、或不是 zip、或缺少 `word/document.xml`、或 zip 损坏 → 报错退出（返回码 1/2），不产生输出。
- **模板**：必须 `.docx`/`.dotx` 且为有效 OOXML 包；`.doc`/`.dot` 旧二进制格式直接拒绝并提示先在 Word/WPS 导出为 `.docx`。PDF、网页、图片不能当模板传 `-t`；PDF 只能走 `extract_pdf_format.py` 文本规则路线。
- **目标与输出**：`-o` 不得等于 `-i` 或 `-t`（返回码 2）；输出已存在默认拒绝，需 `--overwrite`；原目标字节在运行前后必须相同。
- **复合请求**：写作/润色/降重/翻译/补引用/验证引用/改数据/重画图表等与排版同单出现 → 先 A/B 澄清，不读文件不跑脚本（见 SKILL 第 1 节）。
- **无格式来源**：既无模板也无明确规则/可提取 PDF 文字规则 → 停止询问，不按常见期刊惯例编造字号/行距/页边距。
- **不伪造**：不得在规则里加入用户没有提供的期刊要求；不得声称支持某期刊所有细节；回退样式是通用学术基线，不是特定期刊标准。

## 6. 失败与回退

- 排版出错（模板/目标损坏、规则无法解析、显式后处理失败等）时脚本抛错返回 1；目标原件始终未写，输出可能不存在或为未完成文件——**不得把失败产物交付**，先看 stderr 错误信息修正输入/参数后重试到新路径。
- 显式后处理失败或 `preservation_issues` 非空：不交付该输出；修正 ops（缩小范围/关闭某操作）或交付未做后处理的版本并说明未执行。
- QA 显示风险但非致命（如 `auto_or_missing_table_width`、`word_fields_need_refresh`、`final_direct_run_formatting_remaining` 来自上标/标签加粗等预期直接格式）：在交付说明的“需要特别确认”中如实列出，不隐瞒、不夸大为成功。
- 若角色映射明显错误（如题注被当作者、公式被当正文），优先用 `--style-spec-out` + `--role-map-out` 审阅修正并锁定重跑；若启发式无法稳定覆盖用户文档版式，明确告知局限并请用户指出段落角色，不要声称通用智能识别。

## 7. 已知限制（诚实覆盖范围）

1. **无自动渲染**：无法验证最终分页、表格跨页、图片环绕、公式基线、OLE 显示、页眉页脚边距；只能结构 QA + 用户 Word 目检。
2. **角色映射是内容启发式**：中英文常见标题/作者/单位/摘要/关键词/图题/表题/编号公式/参考文献/元数据可识别；非典型版式（双语嵌套、奇特题注、无编号参考文献、长标题异常折行、前置区自定义结构）可能误判，需要人工 role_map 锁定。
3. **模板文字规则是启发式**：能解析常见“正文五号宋体/摘要小五楷体/一级标题四号黑体居中/固定值20磅/1.5倍行距/首行缩进2字符/悬挂缩进2字符”等；不保证覆盖所有自然语言表述；模板正文含说明性文字时可能触发回退补全（可能导致个别角色使用回退而非模板样式）。
4. **PDF 文本规则**：仅解析明确句子级规则；版式复杂、跨行断句、扫描无文本层时可能漏提；PyMuPDF 不可用时栏数默认 1（双栏需 `--body-cols 2`）；不提供 Word 级样式/表格/公式/编号定义。
5. **三线表**：模板表证据弱或缺失时使用内置回退三线表；对无表头、多行复杂合并表头的推断有限，可能表头分隔线位置需目检；只改边框/单元格垂直对齐/边距，不重写单元格内容。
6. **公式**：对 OMML 显示公式的制表位布局有效；不解析/不重排 MathType 二进制 OLE 内部布局；无模板公式证据时制表位用按栏宽计算的回退。普通文本里手打的公式式样不会被识别为公式。
7. **分栏迁移**：单栏↔双栏切换时图片/表格/浮动对象/公式/题注/分页/对象锚定可能无法自适应；引擎仅对正文双栏中的超宽表/图做受限适配并在报告提示目检。
8. **不支持**：旧 `.doc/.dot` 转换、LibreOffice/Word 自动化渲染、OCR、网页抓取排版、模板下载、飞书/钉钉等云端文档、脚注/尾注/批注/文本框/SmartArt 的逐角色样式重排（这些内容会被保留，但不保证被格式化）；不修改公式/OLE/图片内容或参考文献条目文字。
9. **包级限制**：加密或损坏的 DOCX 无法处理；极少数含数字签名的包重打包后签名失效（需用户知悉）；内容控件/自定义 XML 原样保留但未重排。

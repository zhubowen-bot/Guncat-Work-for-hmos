# 显式后处理、QA 报告与交付说明

本文件两部分：A. 只读用户/来源文字明确要求的后处理操作；B. 解读 `qa_report.json`/`format_report.json`、把风险转成用户可执行的交付说明。只做风格排版时不要启用任何后处理操作。

## A. 显式后处理（opt-in）

### A1. 何时启用

仅当满足以下之一：
- 用户明确要求改正文引用标记、参考文献前缀风格、题注前缀/首句加粗、把表格/图片块移到参考文献后等；
- 提取出的 PDF/规则文字明确规定这些操作（如“Tables and figures should be placed after the references.”“Citation numbers should be italicized in parentheses.”“References numbered sequentially.”“Figure legends begin with Fig. 1:”）；
- 用户提供已审阅的 `postprocess_ops.json`。

**禁止**：仅因模板样例看起来引用是 `(1)` 斜体、题注是 `Fig. 1:`、图表在文末就启用；风格示例≠内容改写指令。不确定是否要改时先问用户。

### A2. 运行方式

推荐把操作写到 `work/journal-format/ops.json`，在排版命令追加：
`--explicit-postprocess-json work/journal-format/ops.json --explicit-postprocess-report-out work/journal-format/qa/postprocess_report.json`
（内部在第一次成功重打包后执行，然后再做最终 QA；`qa_report.explicit_postprocess` 记录结果）。也可把 `postprocess_operations` 数组放到 `rules.json` 的 `_meta`（或顶层），引擎自动生成临时 ops 并执行（`auto_generated_from_rules_json=true`）。独立运行：`python3 -B .skills/journal-format/scripts/explicit_postprocess.py IN.docx OUT.docx --ops-json ops.json --report-out post.json`。

JSON 结构（`enabled` 必须为 true；否则不改文档并告警）：
```json
{
  "enabled": true,
  "operations": [
    {"type": "normalize_body_citations", "to": "parentheses", "italic": true},
    {"type": "normalize_reference_prefixes", "style": "round", "renumber": false, "add_missing": false},
    {"type": "normalize_figure_captions", "prefix": "Fig.", "separator": ":", "first_sentence_bold": true},
    {"type": "normalize_table_captions", "prefix": "Table", "separator": ":", "first_sentence_bold": true}
  ]
}
```

### A3. 支持的六种操作

1. **`normalize_body_citations`**：把正文引用标记（如 `[1]`）改成 `to` 指定的形式（`parentheses`→`(1)`；其他目标形式按引擎内置映射），可选 `italic:true`、`bold:true`、`superscript:true`。只改正文、跳过参考文献区、题注、复杂域段、图形、公式、OLE 段；保留周围文本。实测：正文“效率[1]…错误率[2]” → 文本“效率(1)…错误率(2)”，仅 `(1)`/`(2)` run 设斜体，正文其余 run 不变；参考文献列表不受影响。
2. **`normalize_reference_prefixes`**：只改参考文献区（`参考文献`/`References` 之后）的条目编号前缀，`style`：`round/parentheses`→`(1)`、`square/brackets`→`[1]`、`plain/bare`→`1`、`plain_dot/dot`→`1.`、`plain_chinese_dot`→`1．`、`plain_parenthesis`→`1)`。`renumber:true` 仅在用户明确要求重排/顺序编号时用；`add_missing:true` 仅在明确要求补缺失编号时用。正文引用不被本操作触碰。实测：排版后列表 `[1]`/`[2]` → `(1)`/`(2)`，条目正文未变。
3. **`normalize_figure_captions`**：把图题前缀（`Figure 1`/`Fig. 1`/`图1` 等）规范为 `prefix` + `separator`（如 `Fig.` + `:` → `Fig. 1: …`）；`first_sentence_bold:true` 时只把首句（到首个句末标点/冒号后的标题短句边界）加粗，其余 run 显式不加粗。实测：`图1 系统总体框架示意图` → `Fig. 1: 系统总体框架示意图`，`Fig.` 加粗、后续非粗体。
4. **`normalize_table_captions`**：同上用于表题，`prefix` 如 `Table`、`Tab.`；实测 `表1 不同方法的排版效果对比` → `Table 1: 不同方法的排版效果对比`，首句加粗（整段一句时整段加粗）。
5. **`move_tables_after_references`**：把参考文献标题之前的表格块移到文末参考文献之后；`include_caption:true` 时把明确相邻的表题一起移动。遇到含 `sectPr` 的块或不确定相邻关系时跳过并告警；不改单元格内容/合并/关系。
6. **`move_figures_after_references`**：只移动参考文献前、**独立**且带明确相邻图题的图片块（`w:drawing`/`w:pict` 段 + 紧邻图题；`include_caption` 默认可连题注一起移动/按参数）。跳过：OLE/MathType/OMML/公式预览（即使有 `w:pict`）、无题注图、正文散文+锚定图的混合段、含 `sectPr`/域/书签/脚注等复杂段。MathType 预览图绝不会被当普通图移动。

### A4. 保存性与报告

- 每轮操作前后对正文做保留性签名：段落数、表格数、drawing/pict 数、OLE/MathType/OMML 数；移动类操作还比较段落文本多重集。差异写 `preservation_issues` 并加告警 `explicit postprocess preservation audit found possible content loss`。
- `postprocess_report.json` 含 `enabled`、`operations[]`（`operation/display_name/target_scope` 与 `changed_paragraphs/changed_markers/changed/added/moved_groups/skipped/skipped_complex/warnings` 等）、`warnings[]`、`preservation_issues[]`；经引擎调用时还有 `ok/ops_json/report_out`。引擎终端打印 `Postprocess results:` 摘要。
- `preservation_issues` 非空或 `ok=false` → 不得交付该版本；缩小操作范围/关闭后处理或交付未后处理版本并说明未执行。
- 后处理仅在已请求的操作上生效；未请求时 `qa_report.explicit_postprocess` 不存在或 disabled，输出不应出现任何标记/题注/顺序变化。

## B. QA 报告与风险解读

### B1. 输出文件（内部审计，默认不外发）

- `qa_report.json`：
  - `template_audit` / `target_before_audit`：排版前模板/目标的结构审计（与 `qa_audit.py` 同结构）。
  - `format_source`：`type`、`evidence_priority`、`rules_schema_diagnostics`、`fallback_columns`/`fallback_column_resolution`、`fallback_materialized`、`spacing_value_normalization`、`non_docx_text_only_route` 等。
  - `format_conformance_qa`：`ok`、`style_repairs`、`paragraph_repairs`、`after` 等；确定性错绑/直接格式覆盖应已自动修复；`ok=false` 的未解决项会进风险项。
  - `explicit_postprocess`（如启用）：见 A4。
  - `final_audit`：与 `qa_audit.py` 输出同结构（sections/formatting/tables/images/fields/headings/package/summary）。
  - `visual_verification`：恒为 `{required: true, automated_render_qa: false, engine: "local_microsoft_word_or_wps", reason, items_to_check}`；本环境不渲染。
- `format_report.json`：`risk_items[]`（`type/role/message` + 证据字段）、`fallback_roles`、`cross_language_roles`、`superscript`、`numbering`、`reference_numbering`、`equation_layout`、`table_format`、`section_structure`、`high_inline_content_line_spacing`、`abstract_keyword_label_bold`、`metadata_tab_layout`、`header_footer_watermark_cleanup`、`format_conformance`、`role_counts`、`qa` 等。用 `risk_items` 决定“需要特别确认”，不要整份 JSON 丢给用户。
- `style_spec.json`/`role_map.json`/`superscript_map.json`/`equation_layout_map.json`/`table_format_map.json`/`reference_numbering_map.json`：审计/复用用；除非用户明确要求，不链接、不粘贴、不作为交付物。

### B2. `qa_audit.py` 独立复核

`python3 -B .skills/journal-format/scripts/qa_audit.py work/.../out.docx --out-json work/.../qa/final_audit.json`（只读）。关键检查：
- `sections[]`：`page_size`、`margins`、`columns`、`headers/footers` 引用；对照模板/回退预期。
- `formatting`：`styles_by_paragraph_count`、`direct_run_formatting_runs`、`direct_paragraph_formatting_paragraphs`、`examples`、`numbered_paragraphs`。
- `tables`：`table_count`、`issue_count`、`issues[]`（如 `auto_or_missing_table_width`、`cell_width_grid_mismatch`、三线表边框缺失/多余竖线/表头分隔线缺失等）、每表 rows/grid/tblW/borders。
- `images`：`drawing_count`、`kind_counts`（inline/anchor）、`issues[]`、`examples[]`（part/kind/rid/target/尺寸）；检查 `fixed_line_spacing_high_inline_content`、`header_footer_background_images_present`。
- `fields`：`field_count`、`field_type_counts`、`update_sensitive_field_counts`、`issues`。
- `headings`：`heading_count`、`heading_counts_by_level`、`issues`。
- `package`：`part_count`、`key_parts`、`object_counts`（headers/footers/media/embeddings/charts/diagrams/rels/customXml）、`relationship_types`。
- `summary`：`section_count/paragraph_count/table_count/table_issue_count/drawing_count/floating_image_count/field_count/update_sensitive_field_count/heading_count/heading_issue_count/media_count/embedding_count` 与直接格式计数。
- 对照保留性：`final.summary.table_count/media_count/embedding_count/drawing_count` 不低于 `target_before_audit.summary` 对应值；`media/embeddings` 字节与目标一致；`w:t` 除编号前缀外不丢；`m:t` 序列一致；目标关系 ID 全在。

### B3. 常见风险项 → 交付说明

| 风险 type（示例） | 含义 | “需要特别确认”怎么写 |
|---|---|---|
| `local_word_visual_check_required` | 本环境无渲染 | 始终：请在本机 Microsoft Word/WPS 打开总检查版面（分页、字体字号、行距缩进、页眉页脚、表格、公式与图、上标） |
| `non_docx_standard_fallback` / `style_source` / `paragraph_format_trust` / `role_style_body_fallback` | 规则/PDF 来源较弱，部分或全部属性来自标准回退 | 说明格式来自文字规则+通用学术回退，未声明的属性（如页面、部分字号/行距）采用标准值，请逐项核对或下次给 .docx 模板 |
| `reference_list_numbering_repair` | 参考文献编号被补/重排 | 请核对列表编号与顺序同正文引用一致 |
| `reference_citation_superscript` | 模板无正文引用上标证据，标记原样保留 | 正文引用标记未改写，请确认是否需要上标/括号等；如需要请明确说明 |
| `equation_layout_computed_fallback` | 公式制表位按栏宽计算而非模板证据 | 请目检编号公式是否居中、编号是否右对齐（尤其双栏） |
| `table_three_line_fallback` / `table_count_mismatch` / `table_width_preserved` | 三线表用回退/模板表证据弱/表宽保留 | 请目检三线表粗细、表头下线/多行分隔线、表宽是否合适 |
| `final_table_geometry_issues` | 表格几何/边框 QA 有问题 | 列出具体问题（表宽 auto、网格/单元格宽不一致、边框缺失等），请目检或让用户确认表宽 |
| `final_direct_run_formatting_remaining` / `final_direct_paragraph_formatting_remaining` | 仍有直接格式：常见为保留的上标 run、摘要标签加粗 run、公式 tab、元数据 tab、显式后处理 run | 若来自上标/标签/公式/元数据/后处理，属预期；提示目检对应位置即可，不要盲目说“格式未清干净” |
| `word_fields_need_refresh` | PAGE/TOC/REF/SEQ 等域可能需刷新 | 打开 Word 后 Ctrl+A→F9 或打印预览刷新页码/目录/交叉引用 |
| `metadata_tab_layout_repair` | 中图分类号/文献标志码已改为 tab 对齐 | 请目检该行左右对齐与制表位 |
| `floating_images_present` / `fixed_line_spacing_high_inline_content` / `header_footer_watermark_residue` | 浮动图/固定行距裁切风险/页眉页脚疑似背景图 | 请目检对应位置；浮动对象可能随 Word 版本偏移 |
| `heading_hierarchy_or_numbering_issue` / `heading_manual_number_auto_number_conflict_resolved` | 标题层级/编号冲突 | 请目检标题编号、层级与目录 |
| `qa_object_count_drop` | 对象/媒体/表格计数较目标下降 | 严重：先查保留性，不交付，修复后再交 |
| `format_conformance_unresolved` / `rules_json_schema_warning` | 样式一致性未修复/规则字段未识别 | 先修规则/角色/样式，或明确告知用户该属性未生效并请补充规则 |
| `explicit_postprocess` 相关 warning/preservation_issues | 后处理跳过复杂对象或发现内容差异 | 必须列明跳过的操作/对象请用户确认；preservation_issues 非空不交付 |

### B4. 交付前最后核对

- [ ] 退出码 0，stderr 无 Traceback；输出是新文件，目标字节未变（可记录前后 SHA-256）。
- [ ] zip `testzip()` 通过；`word/document.xml` 存在；`package.object_counts.media/embeddings` 与目标一致且字节一致。
- [ ] `final_audit.summary` 的 table/drawing/embedding/field 计数符合目标+路线预期；`images.issues`、`tables.issues`、`headings.issues` 已读，非空项已转成确认说明或修正。
- [ ] `format_conformance_qa.ok=true`；`visual_verification.required=true`。
- [ ] 最终回复简短：完成 + 交付文件；`需要特别确认`（真实风险）；`易出错提示`（本机 Word 目检）；必要时说明非原生模板来源；不列中间 JSON。

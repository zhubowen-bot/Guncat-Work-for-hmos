# 参考文献编号与上标

处理参考文献列表编号、正文引用上标、作者/单位上标及标题自动编号冲突时读本文件。所有动作只针对角色映射后的目标段落；目标正文内容与公式不被改写。

## 1. 参考文献列表编号

### 1.1 证据

- **模板路线**：`extract_reference_numbering_map(template)` 检查模板参考文献段（`reference_item` 相关样式）的可见前缀模式或 Word 自动编号（`w:numPr`）：
  - 可见文本模式：`bracket` → `[1] `；`fullwidth_bracket` → `［1］ `；`paren` → `1) `；`dot` → `1. `；`fullwidth_dot` → `1．`；`ideographic_comma` → `1、`。返回 `mode: "visible_text"`、`pattern`、示例与计数。
  - 自动编号模式：模板参考样式带 `w:numPr/w:numId` → 记录 `word_auto_enabled`；安装样式时把模板 `numbering.xml` 中对应 `num/abstractNum` 复制进目标并重映射新 ID；`reference_item` 保留样式级 `numPr`，不再加可见前缀（`word_auto_preserved`）。若目标标题样式有自动编号且目标标题已手写编号，引擎为该段使用无编号镜像样式，避免出现双编号，报告 `heading_manual_number_auto_number_conflict_resolved`。
  - 模板没有可用证据时：`enabled: false`，风险项 `reference_numbering` 会提示“未发明编号”；不自动补号。
- **文本规则路线（无模板/PDF 文本规则/空白承载）**：默认回退编号为可见文本 `[1]`、`[2]`…（`fallback_reference_numbering_map()`）；`rules.json` 的 `_meta` 若带参考编号相关键（如 `reference_numbering`/`postprocess_operations` 中的编号要求）可由 `reference_numbering_map_from_rules_metadata` 读取；否则用标准回退。风险项 `reference_list_numbering_repair` 会提示用户核对顺序。

### 1.2 应用规则（只作用于 `reference_item`）

遍历 `role_map` 中角色为 `reference_item` 的段落，按可见顺序编号 `next_number = 1, 2, …`：
1. 段落已有可识别前缀（`[1]`/`(1)`/`1.`/`1．`/`1、`/`［1］` 等）：
   - 编号与当前模式都匹配期望 → `already_numbered += 1`，不动文本；
   - 编号或模式不符 → 只替换开头前缀为期望模式/顺序（`renumbered`），不修改参考文献条目正文。
2. 段落无前缀：
   - 文本看起来像无编号参考文献条目（`looks_like_numberless_reference_item`，如含文献类型标识 `[J]/[M]/[C]/[D]/[EB/OL]`、作者+年份+期刊/出版社等特征）→ 在段首插入期望编号前缀（`added`），只加前缀；
   - 不可靠/疑似非条目（如过短、纯 URL、异常行）→ 不编号（`skipped_uncertain`），在统计中报告，不猜测。
3. 段落上若有直接 `w:numPr` 自动编号，先清除再由可见前缀接管（`paragraph_numPr_removed`）；模板 Word 自动编号模式除外。

**边界**：不编号正文引用、标题、公式、题注、URL/DOI 续行或参考文献区外任何段落；不编造/删除/改序参考文献条目内容；不修复条目内部字段分隔符。正文引用标记（如“效率[1]”）不属于此步骤，除非用户显式要求改标记（见 `explicit-postprocess-qa.md`）。

### 1.3 输出与核对

- 终端打印：`Reference numbering repair: added=…, renumbered=…, already_numbered=…, paragraph_numPr_removed=…, skipped_uncertain=…`。
- `qa_report.format_report.reference_numbering` / `qa_report.reference_numbering` 记录 `map_enabled/pattern/stats`；模板/目标差异可能触发 `reference_list_numbering_repair`、`reference_list_numbering_added` 类风险。
- 任何 `added > 0` 或 `renumbered > 0` 或 `skipped_uncertain > 0`：交付说明必须写“参考文献编号已按模板/标准补全/调整，请核对条目顺序与编号是否与正文引用对应”。若模板未给编号证据则不补号，并提示用户确认。

## 2. 上标（作者/单位标注与正文引用）

### 2.1 证据抽取（模板路线）

`extract_superscript_map(template)` 扫描模板正文中 run 级 `w:vertAlign w:val="superscript"` 的文本标记：
- 作者段中的 `^\d{1,2}` 或 `* † ‡ §` 标记 → `author_markers`；
- 单位段中的同类标记 → `affiliation_markers`；
- 正文中形如上标引用标记（`[1]`、`(1)`、`^1` 等）→ `body_citation_markers`。
- 输出 `superscript_map.json`（`--superscript-map-out` 可保存，`--superscript-map-in` 可复用）：`enabled`、`categories.author_affiliation/reference_citation`、`patterns`、`counts`、`examples`。文本规则路线默认空映射（`enabled=false`），不臆造上标规则。

### 2.2 应用规则（仅当映射启用）

- 对角色为 `author/english_author/affiliation/english_affiliation` 的目标段：先清除原有 run 上标，再只按模板的 `author_markers`/`affiliation_markers` 重新施加：匹配“紧邻中文/拉丁文字之后、后接分隔符/空白/结尾”的 1–2 位数字或 `*†‡§` 标记。单独的标记 run（如 `"张三" + "1"(上标) + "，李四" + "2"(上标)`）与合并在文本 run 中的标记都可处理：引擎会检查相邻 run 的上下文，只把安全位置的小标记改为上标，绝不让整段作者/单位或普通数字变成上标。
- 正文角色 `body`：仅当模板存在 `body_citation_markers` 证据时，才按模板模式把对应标记（如 `[1]`/`(1)`）改为上标；否则正文引用标记**原样保留**（不删除、不改格式），统计 `reference_citations_preserved` 并在风险项 `reference_citation_superscript` 提示“模板无正文引用上标证据，引用标记未被改写，请目检/确认”。
- 清除/重施只针对作者/单位段的上标；图片、公式、OLE、脚注引用、域结果不被触碰。
- 实测：模板作者行“张三¹，李四²”（分 run 上标）→ 上标映射 `author_markers=["1","2"]`；目标作者为同样分 run 上标时，修复后 `cleared=2, applied=2`，输出 run “1”“2”仍为 `vertAlign=superscript`；目标作者原为普通文本“张三1，李四2”时同样会被上标化（如与数字上下文安全）。没有任何证据时目标已有上标保持原样；`cleared=0/applied=0` 或映射空则跳过。

### 2.3 相关风险与交付说明

- 作者/单位上标若被模板模式重排：提示用户核对作者与单位对应序号（尤其多作者、共同一作、通讯作者符号）。
- `reference_citation_superscript`：正文引用未被改写（无模板证据）→ “正文引用标记按原样保留，请确认是否需要上标/其他格式；如需改写请明确说明”。
- 上标会增加直接 run 格式计数（`final_direct_run_formatting_remaining`），属预期；不要为了清零而删除上标。
- 正文引用改 `(1)` 斜体、上标或参考文献前缀改圆括号等**内容/标记改写**不属常规上标步骤，只能走显式后处理（`explicit-postprocess-qa.md`），且不得从模板视觉示例推断。

## 3. 标题自动编号冲突

- 当模板角色标题样式（`heading1/2/3` 等）含 Word 自动编号（`w:numPr`），而目标某标题段落文本已带手写编号（如“1 引言”“2.1 方法”）时：引擎为该段绑定同角色的**无编号镜像样式**（保留相同字体段落格式但去掉编号），保留手写前缀，避免“1 1 引言”；模板自动编号用于无手写前缀的其他标题。
- 该处理写入 `role_map.paragraphs[].heading_numbering_conflict_resolved=true` 与风险项 `heading_manual_number_auto_number_conflict_resolved`；输出后请让用户目检多级标题编号与 TOC 是否正常（本环境无法刷新/预览 TOC）。
- 模板无自动编号时不做此处理，手写标题编号原样保留；不要擅自重排标题编号或改标题文字。

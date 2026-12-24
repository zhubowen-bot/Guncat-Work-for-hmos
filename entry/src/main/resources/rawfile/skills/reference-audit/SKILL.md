---
name: reference-audit
description: >-
  系统审计论文、学位论文或参考文献清单的引用质量：离线解析 BibTeX/JSON/JSONL 校验题录、DOI、字段完整性与重复冲突，联网核验文献身份与版本，再检查文内—文后对应、引用角色与主张支持度，输出可操作的引用审计报告。适用于投稿前自查、错引/过度推断/二手转引排查；不用于论文代写、综述撰写或单纯润色。
metadata:
  guncat:
    title: 参考文献审计
    category: academic
    interactive: false
    resources:
      references/audit-rules.md: 八条审计原则、七阶段流程、引用角色表、风险分级、主张—证据判定词表、常见错引类型与专家陷阱
      references/metadata-verification.md: 记录契约与验证状态、字段/DOI/作者规范化、重复冲突规则、联网核验 URL 与匹配门、核对结果格式、render/cite-check 边界
      assets/report-template.md: 学术引用审查书 Markdown 模板（执行摘要、优先行动、核心发现、题录问题、结构观察、证据边界）
      assets/reference-record.schema.json: 规范化记录 JSON Schema（脚本 verify 的字段契约）
      assets/sample-references.jsonl: 中英文示例记录，用于离线演示与回归
      scripts/reference_audit.py: 离线解析/规范化/校验/去重/冲突/核对草稿合并/引用草稿/文内文后对应工具
---

# Reference Audit：论文引用审计

> 一套面向科研论文、学位论文、投稿稿件的引用审查方法：**先确认文献身份和题录，再看文内与文后是否闭合，最后回到正文判断被引文献是否真正支持作者写出的主张。**
> 两条底线：**引用真实 ≠ 引用正确；流程完成 ≠ 通过审计。** 报告只陈述证据支持范围内的结论。

---

## 1. 何时使用 / 不适用

**适用**：用户给出论文（PDF/Word/Markdown/LaTeX）或参考文献清单（.bib/.json/.jsonl/文后列表），要求"检查参考文献""审引用""查虚假文献/错引/过度推断/二手转引""文内文后对应""引用是否支持观点""投稿前引用自查""整篇引用审计报告"；也适用于学位论文、综述、研究报告的引用质量审查。

**不适用**：围绕开放主题重做文献综述；只精读/总结某篇论文；代写论文正文；只做语言润色、参考文献格式排版（GB/T、APA 排版交给样式工具/排版技能）；没有具体论文或清单的泛学术问答。**拒绝**：为了"看起来没问题"而编造核验记录、伪造来源或把未核验写成已核实。

**范围变体**（按用户材料裁剪并在报告声明）：

- 只有参考文献清单（无正文）→ 只做题录、去重、冲突、版本与来源审计，**不做**主张支持度判断。
- 只要求检查文内—文后对应 → 用 `cite-check` + 人工复核，输出对应表与问题清单即可，不必展开全部语义审计。
- 用户点名若干章节/文献/风险 → 优先深审这些，其余做全量轻量扫描（题录+结构）。

---

## 2. 工具链与分工

| 工具 | 用途 | 限制 |
|---|---|---|
| `scripts/reference_audit.py`（离线，标准库） | `normalize` 规范化；`verify` 题录体检/去重/冲突；`lookup-plan` 生成核对草稿与查询 URL；`apply-lookup` 合并人工核验结果并标记状态；`cite-check` 文内—文后对应；`render` DRAFT ONLY 引用草稿 | 不联网、不判断真实性/语义支持/引用角色/严重度；`exact` 只代表 DOI/题录匹配 |
| `web_fetch` + 联网搜索（服务端优先，本机 `local_web_search` 兜底） | 查 Crossref/DataCite/OpenAlex/PubMed/arXiv/出版商官方页面，获取题录原文、版本、撤稿状态 | 需要用户授权公开题录联网；不绕过登录/付费墙/验证码；搜索摘要/候选只是线索 |
| `parse_document` / `search_pdf` / `pdf_to_images` / `view_image` / `read_file` / `read_docx` / `glob` / `grep` | 读取稿件、附录、参考文献、来源 PDF/网页内容 | 扫描件/复杂表格需转图或按页核对 |
| `write_file` / `edit` / `run_python` / `shell` / `select_artifacts` | 写报告与工作文件；需要时用 Python 辅助解析；交付物登记 | 正式 Word/Excel 走 `docx`/`xlsx` 技能 + `guncat_office` |

**判断分工**：`[脚本]` 给结构事实与底账；`[你]` 决定角色、证据深度、主张—证据判定与问题定级；`[人工/作者]` 确认未发表材料授权、受限来源、题录冲突取舍。**任何脚本 `ok` 都不能写成"引用通过审计"。**

---

## 3. 审计工作流（七阶段）

先加载 `references/audit-rules.md`（原则、角色、风险、判定词表）与 `references/metadata-verification.md`（字段、状态、URL、匹配门）。下面是操作顺序。

### 阶段 0｜范围、材料与授权

- 清点材料：稿件版本、附录/补充材料、参考文献文件；确认用户关注点与交付形态（Markdown；是否要 Word/台账）。
- 明确范围与限制：全文审计 / 仅题录 / 仅对应关系 / 专项；只有清单时声明不做语义判断。
- **联网授权**：只发送公开题名/作者/年份/DOI；未发表、保密或用户要求离线的内容不发送；不索要 API key、不依赖任何凭据。
- 工具：`extract_skill_assets("reference-audit")` 释放脚本到 `.skills/reference-audit/`，后续用 `shell` / `run_python` 运行 `python3 .skills/reference-audit/scripts/reference_audit.py ...`。

### 阶段 1｜读懂论文论证

通读题目、摘要、引言、方法、实验/结果、讨论、结论（至少精读与引用相关的部分）。产出内部底稿：核心 claim 清单（结论、数字、因果/机制、"首次/唯一"、范围声明）；哪些是作者自己的实验结果；哪些论证依赖外部文献；哪些引用位于摘要/贡献/结论等高杠杆位置；各章引用密度与来源类型印象。**不要一上来逐条搜文献**；先有论证地图，才分得清"作者的实验结果"与"需要引文证明的外部主张"。

### 阶段 2｜建立全量引用地图

- 跑脚本打底（LaTeX keyed / Pandoc / 编号制）：

  ```bash
  python3 .skills/reference-audit/scripts/reference_audit.py cite-check --manuscript paper.tex --bibliography refs.bib --output cite-map.json
  python3 .skills/reference-audit/scripts/reference_audit.py cite-check --manuscript paper.md --output cite-map.json
  ```

  核对 `undefined`（文内引用无文后条目）、`uncited`（文后条目未被引用）、`duplicate_keys`；编号制检查错位/重复；脚本不覆盖的自定义宏、Word/EndNote 域、脚注编号、作者—年份制需人工核对。
- 人工通读正文、脚注、表格、图注、附录中的引用：一句话多引（组合引用）、同一文献多处不同角色、同名同年歧义、引用位置与主张是否对应、参考文献顺序（按 venue 要求）。
- 建工作台账（Markdown/JSON，字段：引用 ID、文内位置、文献、角色、风险等级、证据深度、核验状态、判定、备注）；高频引用同一来源可复用证据。
- 结构问题（未定义/未使用/重复）是确定性发现，先记录；但不要让它挤占核心发现的篇幅。

### 阶段 3｜离线规范化 + 题录体检 + 联网核验

1. **离线规范化与体检（必做）**：

   ```bash
   python3 .skills/reference-audit/scripts/reference_audit.py normalize --input refs.bib --output refs.normalized.jsonl
   python3 .skills/reference-audit/scripts/reference_audit.py verify --input refs.normalized.jsonl --output verify-before.json
   ```

   支持 BibTeX/JSON/JSONL（JSON 数组、单条、包含 `references/items/records` 的对象、JSONL）；规范化 DOI、作者、年份、页码、语言、类型；`verify` 检查 schema、按类型必填字段、DOI 格式、`duplicate_id/doi/title`、`near_duplicate`、已记录冲突与 `needs_review`；退出码 2 表示有需处理项（**不代表文献虚假**）。可先跑内置样例熟悉输出：`--input .skills/reference-audit/assets/sample-references.jsonl`。

2. **生成核对草稿并按风险联网核验**（用户授权后）：

   ```bash
   python3 .skills/reference-audit/scripts/reference_audit.py lookup-plan --input refs.normalized.jsonl --output lookup-plan.json
   ```

   `lookup-plan.json` 列出每条待核验记录的 `queries`：有 DOI → Crossref（或 DataCite）精确题录 + `https://doi.org/<DOI>` 官方落地页；无 DOI → Crossref 标题+作者检索、OpenAlex（数据集/预印本加 DataCite）；并附 `lookup_results_format`。用 `web_fetch` / 联网搜索逐条查询：

   - 已有 DOI：直接 `web_fetch https://api.crossref.org/works/<DOI>` 或 `https://api.datacite.org/dois/<DOI>` 取公开 JSON；再打开 doi.org/出版商页面核对版本、勘误、撤稿。
   - 无 DOI：按标题+第一作者查 Crossref/OpenAlex，回官方页面/PubMed/arXiv/期刊官网确认；保留少量候选，人工按匹配门判断，不把首条或高相似度当结论。
   - 中文文献：优先期刊官网/CNKI/万方公开页或 DOI；需登录/付费则止步，标"未能联网核验（中文库需机构访问）"，建议作者补 DOI 或结构化导出；不把聚合页当权威证据。
   - **如实保存**：把每条结果写入 `lookup-results.json`（`id/provider/locator/retrieved_at/status/candidates`；字段与示例见 `references/metadata-verification.md` 第 3.4 节）。`not_found` / `request_failed` 也照实记录，不编造候选；不把搜索摘要、AI 摘要或模型记忆当题录来源。

3. **合并核验结果**：

   ```bash
   python3 .skills/reference-audit/scripts/reference_audit.py apply-lookup --input refs.normalized.jsonl --lookup lookup-results.json --output refs.verified.jsonl
   python3 .skills/reference-audit/scripts/reference_audit.py verify --input refs.verified.jsonl --output verify-after.json
   ```

   脚本只补空字段、保留原值；冲突入 `conflicts` 并标 `conflict`；按匹配门给出 `exact / corroborated / conflict / unresolved`（语义与匹配门见 `references/metadata-verification.md` 第 1、3.5 节）。**`exact` 仅当 DOI 经 Crossref/DataCite 精确匹配且题名一致、无冲突；其他来源的成功匹配为 `corroborated`。字段缺失单独记在 `missing_fields`，不改变身份核验状态；`partial` 仅表示已有部分来源证据但未达匹配门。** 人工复核所有 `conflict`、`no_match`（看 `lookup_candidates`）、`partial`、`unresolved`；关键条目回官方页面/原文确认。

4. **版本、勘误与撤稿**：对关键引用查出版商页面 / Crossref `update-to` / 撤稿与表达关切声明；区分预印本、会议版、期刊版、最终版；未检查的不写"无撤稿"，写"在本次核查范围内未见相关声明"。

5. **结论边界**：DOI 不存在 ≠ 虚假（可能无 DOI、图书、中文期刊）；DOI 可解析 ≠ 引用正确；404/付费墙 ≠ 虚假；没查到 ≠ 不存在。保持 `unresolved` 并在报告写"未能核验/需人工确认"。

### 阶段 4｜判断引用角色与风险等级

- **角色**（详见 `references/audit-rules.md` 第四节）：背景事实/领域共识；具体数字/结果/比较；因果/作用机制；研究空白/优先性/"首次"；已有方法/模型/技术路线；基线/指标/软件/数据集；一致/不同/相反；仅提及相关工作；与作者自身结果同句；定义/术语/标准；数据集/软件/网页来源。
- **风险等级**：**高（Tier A）**——摘要/贡献/结论中的引用；精确数字/比例/性能/统计；因果或机制；"首次/唯一/证明/显著优于/普遍/一定"；范围扩展；直接引语；多篇组合支撑复杂句；可能影响归属/优先性。**中（Tier B）**——方法/模型介绍、基线/指标/软件/数据集标识、一致/不同、重要背景。**低（Tier C）**——成熟定义、常识背景、仅提及工作；仍查题录与明显错配。
- **作者自己的实验结果不需要被引文献证明**：带基线引用的实验句，检查引用是否准确标识基线/方法/数据集/协议，以及作者是否借引文把自身局部结果推广到更大范围；不要误报"缺少引用支持"。
- 把角色与风险回填台账；Tier A 必做原文级取证，Tier B 至少元数据+摘要（必要时正文），Tier C 可批量轻量核对。升级信号：用户点名、摘要/结论、强词、数字、二手来源、候选不唯一。

### 阶段 5｜按风险获取证据并记录

- **证据层级**：题录/官方元数据（身份、版本、撤稿）→ 摘要（主题/方向粗筛）→ 正文相关章节/图表/实验设置（数字、条件、样本、方向、范围）→ 补充材料/数据/代码 → 二手来源（只做线索，关键回到原始研究）。
- **升级规则**：摘要只能说明主题相关；需核对精确数字/样本/条件/范围；涉及因果/机制/优先性/直接引语；版本间可能不同；组合引用归因不清；该判断将成重要发现——任一满足即读正文/补充材料。
- **定向获取，及时停止**：围绕当前问题找最小充分证据；足以确认支持或明显冲突后停止扩展；同一来源多处引用复用；不为"穷尽"无限检索。无法访问时说明限制与复核方向，不绕过付费墙/登录/验证码/版权。
- **记录证据日志**：`{ref_id, provider, locator/URL, version/date, section/table/page, short quote, accessed_at, evidence_level, verdict}`；报告中的链接/引文/数字只来自这份日志，不凭记忆补写。

### 阶段 6｜主张—证据实质比较

逐条高风险引用执行（细则与词表见 `references/audit-rules.md` 第六、七节）：

1. **拆句**：把复合句拆成可分别核查的主张（每个数字、因果、比较、"首次"、范围各自核）；组合引用逐篇判断各自支持哪一部分。
2. **比较清单**：研究对象/任务；方法与实验条件；样本/数据/量表/版本；结论方向；数字/单位/区间/统计；因果 vs 相关；强度词是否被增强；范围是否扩大；直接证据 vs 二手转述；是否只支持句子一部分；版本/撤稿；归因是否安全。
3. **给出判定**（固定词表）：**充分支持 / 基本支持但需补充条件或缩小范围 / 仅支持部分主张 / 主题相关但不足 / 与来源明显冲突 / 证据不足暂不能判断**。每条判定附来源证据位置与短引文；推测/未核验明确标注。
4. **给可执行修改**：收窄措辞、补限定条件、改因果为相关、更换/补引原始来源（给完整题录）、拆分组合引用、修正数字/年份/版本、删除无法支持的引用；区分"改文字即可"与"需补证据才能成立"。

### 阶段 7｜归并问题、定级与交付

- 归并同根因问题（如 5 条 DOI 错配合并为一个发现并列表）；按影响 + 确定性定级：**高（P0，影响核心论证/归属/学术规范/关键数据）→ 中（P1，部分支持/范围扩大/版本不当/重要题录错）→ 低（P2，格式或次要题录）→ 待核实（证据不足，写入边界，不写成已确认错误）**。
- 读取 `assets/report-template.md` 撰写专业审查书（Markdown），结构：执行摘要 → 投稿前优先行动 → 核心发现（位置/原文/引用角色/专家判断/来源实际表明/为什么重要/建议修改/核验来源）→ 题录、版本与来源问题表 → 引用结构观察 → 已确认可靠的代表性引用（可选）→ 总体修改建议 → 审查范围与证据边界。**不要机械填充空章节；不展示内部检索日志或大量正常项。**
- 可选交付：题录核验台账（CSV/JSON 或加载 `xlsx` 技能用 `guncat_office` 生成），报告正文引用同源数据；Word 版加载 `docx` 技能用 `run_python`/`shell` + `guncat_office` 生成，内容以 Markdown 定稿为准，回读核对无截断/乱码；引用草稿（仅当用户要草稿）：

  ```bash
  python3 .skills/reference-audit/scripts/reference_audit.py render --input refs.verified.jsonl --style apa-article-draft --output references.draft.md
  ```

  `render` 只产期刊条目 DRAFT ONLY 预览（带 `DRAFT ONLY` 注释，非 GB/T/APA/MLA 完整实现；非 article 或未核实/缺字段会退出 2 并列出），最终样式须用权威样式引擎/按期刊要求核对。
- 交付前 `select_artifacts([...])` 并向用户汇报：总体结论、最重要发现（3–5 条）、文件路径、未核验项与限制。写入失败时保留完整 Markdown 并说明原因，不虚构路径或回执。

---

## 4. 硬性规则（违反任意一条即返工）

1. **不编造**：不凭记忆编造题录、DOI、原文内容、来源链接、访问日期或核验结果；不把搜索摘要/AI 摘要/第三方转述当原始证据；不虚构"已核实"。
2. **不把未查清写成没问题或确定错误**：来源不可访问、未授权、未联网、找不到 → 写"未能核验/待核实"并给复核方向；有确凿证据才下错引/虚假结论。
3. **不越过授权与访问边界**：未发表/保密材料不擅自联网；不绕过付费墙、登录、验证码或版权限制；不索要或写入 API key/凭据。
4. **主张—证据比较必须基于实际读到的来源**：摘要只能筛主题；数字/因果/机制/"首次"/范围/直接引语须读原文相关位置（或明确标注未能核验）；来源必须指向与稿件主张对应的版本。
5. **报告每条重要发现要有**：稿件位置 + 稿件原文 + 专家判断 + 来源实际表明（含证据位置/链接）+ 为什么重要 + 可执行修改建议 + 核验来源；区分"已确认问题"与"待核实"。
6. **不把流程完成写成通过审计**：不写"全部引用真实/准确/无风险"；只写本次核查范围内结论；报告含审计范围与证据边界。
7. **不为完整感造工作量**：把精力给影响论证的真实问题；不批量生成无实质判断的"正常项/建议复核"；题录小问题与实质错引分开。
8. **作者结果与自己归因**：不要求被引文献证明作者自己的实验数字；不把作者结果误报为"缺引用"；也不让作者借基线引文夸大自身结论范围。
9. **规范引用与隐私**：引用格式按用户指定标准或目标期刊要求；未指定时不以细微格式差异夸大问题；不泄露未发表稿件/个人信息到无关服务。
10. **可复现的底账**：保留输入、规范化/核验结果、lookup 草稿、cite-check 报告或证据日志，报告结论可追溯到脚本输出或来源链接。

---

## 5. 输出契约与验收

**主交付**：`<论文短名>-reference-audit.md`（中文报告，结构按 `assets/report-template.md`；英文论文/用户指定英文时可用英文对应章节）。

**验收清单**：

- [ ] 报告含：审查结论（克制、明确）、执行摘要、优先行动、核心发现（结构化）、题录/版本/来源问题、引用结构观察（有内容才写）、总体修改建议、审查范围与证据边界。
- [ ] 文内—文后对应已检查（脚本 + 人工补查）；无对应条目/未使用条目/重复已列；脚本不覆盖的格式已说明。
- [ ] 题录检查覆盖全部条目（脚本 `verify`），关键条目已联网核验或明确标注未核验；`exact` 记录有 DOI 匹配证据；`conflict` 已人工复核；未解决项进入待核实清单而非错误结论。
- [ ] 每处高风险引用有角色判断与主张—证据判定（固定词表）；作者自身结果、组合引用、因果/范围/版本/二手转引等陷阱已专项排查。
- [ ] 没有编造题录/引文/链接/日期；外部链接真实且注明访问日期或"未能访问"；没有把搜索摘要当原文证据。
- [ ] 没有"通过审计"或绝对化无风险表述；待核实项与证据边界清楚；未越过授权/付费墙/隐私边界。
- [ ] 报告与（如交付的）Word/台账内容同源、无截断/乱码/坏链；`select_artifacts` 已调用；最终回复给结论摘要 + 文件路径 + 关键限制。

---

## 6. 参考文件导航

- `references/audit-rules.md`：**全程核心**。八条原则；七阶段流程细节；引用角色分类表；风险优先级矩阵；常见错引类型（过度推断/范围扩大/因果升级/二手转引/版本错配/组合归因/错引/虚假难核验等）；主张—证据判定词表与示例；专家陷阱；工作底稿与停止条件。
- `references/metadata-verification.md`：**阶段 3 与脚本使用必读**。记录契约与六种验证状态；DOI/作者/年份/页码/语言规范化；重复/冲突规则；授权与来源优先级；Crossref/DataCite/OpenAlex/PubMed/arXiv/官方页面 URL 模板；`lookup-results.json` 格式与匹配门；版本/撤稿/中文文献/数据集核验；`render` 与 `cite-check` 的边界。
- `assets/report-template.md`：报告模板与各节写作要求。
- `assets/reference-record.schema.json`：规范化记录 JSON Schema（与脚本 `schema_issues` 等价的字段契约）。
- `assets/sample-references.jsonl`：中英文样例记录（未核验演示数据，不代表真实引用审计结论）。
- `scripts/reference_audit.py`：`normalize / verify / lookup-plan / apply-lookup / render / cite-check` 六个子命令；每个子命令可 `--help` 查看参数；标准库实现、不联网。

---

## 7. 快速口诀

- **先读论证，再看引用；先辨角色，再查支持；证据深度服从问题。**
- **题录：先离线规范化体检，再按风险联网核验；DOI 能解析 ≠ 引用正确；没查到 ≠ 不存在。**
- **语义：主题相关 ≠ 支持；摘要只筛主题；高风险主张回原文；组合引用拆开看；作者结果不交给引文证明；强措辞要强证据。**
- **结论：已确认与待核实分开；报告给修改出路；流程完成不写通过审计。**

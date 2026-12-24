# Metadata Verification：题录规范、状态契约与联网核验操作手册

供 `reference-audit` 在阶段 3（核验身份与题录）、脚本使用与核对草稿环节加载。本文件规定"字段怎么规范化、什么算核实、怎么用 web_fetch/联网搜索查、冲突怎么处理"；语义支持审计规则见 `references/audit-rules.md`。

---

## 一、记录契约与验证状态

规范化记录字段（JSON Schema 见 `assets/reference-record.schema.json`）：

```json
{
  "id": "stable-local-id",
  "type": "article",
  "title": "...",
  "authors": [{"family": "...", "given": "...", "raw": "..."}],
  "year": 2024,
  "venue": "...",
  "volume": null,
  "issue": null,
  "pages": null,
  "doi": null,
  "url": null,
  "language": "zh",
  "source_evidence": [],
  "verification": "unresolved",
  "missing_fields": [],
  "conflicts": [],
  "warnings": []
}
```

**类型**：`article / book / thesis / conference / report / web / dataset / preprint / standard`；BibTeX 常见类型自动映射（`inproceedings→conference`、`phdthesis/mastersthesis→thesis`、`techreport→report`、`misc/online→web`、`unpublished→preprint` 等）；未知类型保留原值并由 `verify` 报 schema 错误。

**必填字段（按类型）**：

| 类型 | 必填（缺失即进 `missing_fields`） | 建议/备注 |
|---|---|---|
| article | title, authors, year, venue | 缺 DOI 时也列入 `missing_fields`（提醒补充，不代表虚假） |
| conference | title, authors, year, venue | 缺 DOI 同样提示 |
| book | title, authors, year | 出版社可放 `venue`；ISBN 可放额外字段 |
| thesis | title, authors, year | 学校放 `venue`；缺 DOI 提示 |
| report | title, year | 机构/报告号可放 `venue`/`url`；缺 DOI 提示 |
| web | title, url | 补访问日期与站点名（额外字段） |
| dataset | title, year | 版本/仓库/许可放 `url`/额外字段；缺 DOI 提示 |
| preprint | title, authors, year | arXiv/DOI 放 `doi`/`url`；缺 DOI 提示 |
| standard | title, year | 标准号放 `venue`/`url` |

**验证状态（`verification`）语义**：

| 状态 | 含义 | 如何产生 | 审计含义 |
|---|---|---|---|
| `exact` | DOI 已由 Crossref/DataCite 精确解析，且 DOI 与题名一致、无冲突 | 仅 `apply-lookup` 在 DOI 匹配 + provider 为 crossref/datacite + 无冲突时 | 身份可视为已核实；缺失字段仍由 `missing_fields` 单独提示；仍需做语义支持审计 |
| `corroborated` | 无 DOI 记录由题名+作者+年份匹配到候选，或 DOI 由非 Crossref/DataCite 来源确认，且有可追溯 provider 证据、无冲突 | `apply-lookup` 匹配门通过 | 已有较强题录证据；如为关键引用，回官方页面复核；缺字段由 `missing_fields` 单独提示 |
| `partial` | 已有部分来源证据但未达 exact/corroborated 的匹配门（如人工只核了部分字段、仅有题录线索） | 输入显式标注且带 `source_evidence`；或人工判定 | 不能作为"已完成引用"交付；列待补清单 |
| `conflict` | 用户值与权威来源冲突（年份/作者/题名/载体/卷期页/DOI 等），必须人工确认 | `apply-lookup` 合并时发现冲突，或输入已有 `conflicts` | 报告为需作者修正/确认；不要自动覆盖原值 |
| `unresolved` | 没有可接受的证据（未核验、未匹配、未找到、请求失败、仅离线规范化） | 默认；`apply-lookup` 无匹配；降级 | 不得在报告里写成"已核实/真实" |
| `rejected` | 经核实为误引、错误记录或不适用来源（人工判定） | 人工修改记录并说明 | 报告说明原因与替代建议 |

**硬规则**：

- **离线模式永不升级**：`normalize` 默认 `unresolved`；输入若自称 `exact/corroborated/partial` 但无 `source_evidence`，自动降级为 `unresolved` 并记 `unverified_claim_downgraded` 警告；`verify` 报 `unverified_verification`。
- 已有 `conflicts` 的记录，状态强制为 `conflict`。
- 已有值冲突时**保留原值**，把候选值写入 `conflicts`，状态 `conflict`；不静默覆盖用户题录。
- `source_evidence` 每条至少含 `provider` 与 `locator`（实际查询 URL 或官方记录），可选 `retrieved_at`、`match_score`；不使用模型记忆或搜索摘要直接填字段。
- 不能确定时保持 `unresolved`（已有部分证据为 `partial`），并在报告写"未能核验"；`missing_fields` 与 `verification` 是两个维度：缺 DOI/缺卷期不推翻已完成的身份核验，但要在报告列出待补项。

---

## 二、规范化规则（脚本行为与需人工注意点）

### 2.1 DOI 规范化与校验

- 去除前缀 `doi:`、`https://doi.org/`、`http://dx.doi.org/`、`https://dx.doi.org/`；去空白/不可见空格；去两端尖括号/引号/括号与尾部标点（. , ; : 等）；转小写。
- 合法格式：`^10\.\d{4,9}/\S+$`（大小写不敏感）作为**格式**校验，不验证是否存在。
- BibTeX 中 `doi = {https://doi.org/10.xxxx/yyy}`、JSON 中 `DOI` 或 `doi` 均识别；无效格式（如 `not-a-doi`）记 `invalid_doi: ...` 警告、`doi` 置空，`verify` 报 `invalid_doi` 与 `missing_fields`。
- DOI 可解析只证明能跳到落地页，不代表与题录/引用语境匹配；`exact` 要求 DOI 解析结果题名一致。
- 中文期刊/图书/学位论文常无 DOI：不得因此判虚假；无 DOI 时走题名/官方来源核验并标 `corroborated` 或保留 `unresolved`。

### 2.2 类型、年份、作者、语言

- **年份**：接受整数或含 4 位年份的字符串（如 `"2021"`、`"2021-05"`）；`date-parts` 类结构可人工提取；范围 1500–2199。缺失保持 `null`，**不用当前年份/记忆补**；BibTeX `year = {in press}` 解析为 `null`。
- **作者**：对象 `family/given/raw` 或字符串；BibTeX `{Last, First and Last2, First2}` 按逗号拆 `family/given` 并保留 `raw`；无逗号中文姓名只保留 `raw`，**不自动拼音化**；不从邮箱、标题、上下文推断作者；`raw` 始终保留用于追溯。
- **语言**：显式 `language` 优先（`zh-cn/zh-hans/chinese/中文→zh`，`en-us/english→en`）；缺失时按题名/载体是否含 CJK 判 `zh`，否则 `unknown`；无法识别记 `other` 并警告。中文姓名不转拼音；英文作者不拆 infer。
- **题名**：HTML 实体反转义、空白压缩、去首尾标点；**保留原始大小写与内容**（不要改写成规范标题/翻译）。相似度比较时才做小写去标点归一化。
- **页码**：BibTeX `583--589` / en-dash / em-dash 规范为 `583-589` 单连字符形式；`article-number` 可作 `pages` 候选。比较时忽略空格与连字符数量差异。
- **BibTeX 解析**：支持嵌套花括号与双引号值；不执行宏/TeX 命令；`@string`、`crossref` 字段、自定义宏不解析（由人工核对 `original` 字段）。保留 `original` 与 `bibtex_entry_type` 便于追溯；`type = {...}` 字段不覆盖条目类型。
- **JSON/JSONL**：接受 JSON 数组、单条对象、`{"references"/"items"/"records": [...]}`、JSONL；每行需为合法 JSON；非 UTF-8 输入报错。

### 2.3 重复与冲突检测（`verify`）

`verify` 对规范化文件或 .bib 输出：

- `schema`：缺必填键、枚举非法、类型错误（对非 .bib 输入先按原始 JSON 校验，不自动修复）；
- `invalid_doi`、`unknown_language`、`unverified_verification`；
- `missing_fields`、`needs_review`（`unresolved/partial/conflict/rejected` 或缺字段）；
- `recorded_conflict`（`conflicts` 非空）；
- `duplicate_id`、`duplicate_doi`（同一 DOI 出现多次）、`duplicate_title`（题名归一化相同，长度 ≥6）、`near_duplicate`（题名相似度 ≥0.90 且作者重叠/年份相容；无作者时要求 ≥0.96）。
- 报告输出 `summary.by_issue`、`verification` 分布、`duplicate_doi_groups`、`duplicate_title_groups`、`near_duplicate_pairs` 与 `failures`。退出码 2 表示有失败项；**不表示文献虚假**，只表示需要处理/核验。

**去重注意**：同一条文献的不同版本（预印本 vs 正式版）题名相近但 DOI 不同——不要直接合并，按版本判断引用哪个；同 DOI 不同格式重复可合并保留信息最全的一条；近似重复只提示，不自动合并。

---

## 三、联网核验：授权、来源与操作路径

### 3.1 授权与隐私

- 联网前确认用户已授权核验公开文献题录。只发送必要字段（题名、作者、年份、DOI）；未发表、保密、受合同保护或用户明确要求离线的材料，**不发送**到公开服务，保持离线并在报告声明。
- 不索要、不写入、不依赖任何 API key / 机构凭据；只用公开页面/公开 API（Crossref/DataCite/OpenAlex/PubMed/arXiv/出版商页面），通过项目提供的 `web_fetch` 与联网搜索（服务端优先，本机 `local_web_search` 兜底）访问。
- 不绕过登录、验证码、付费墙、版权限制；付费/机构资源仅基于用户提供的合法材料或摘要/元数据。

### 3.2 来源优先级

1. 出版商、期刊、会议、机构官方页面（正式版、卷期页、勘误/撤稿声明）；
2. Crossref（DOI 注册元数据）、DataCite（数据集/预印本/机构仓库 DOI）、PubMed/PMC、arXiv、ACL Anthology、OpenReview、CVF、PMLR、USENIX 等权威平台；
3. 作者/机构公开的合法版本（个人主页、机构库）；
4. 其他可靠学术索引（OpenAlex、DBLP、Semantic Scholar 等）作为线索；
5. 搜索引擎/聚合站/GScholar 仅用于发现来源；不把摘要片段或第三方转述当原始证据；重要判断回到官方记录或原文。

### 3.3 URL 模板（`lookup-plan` 自动生成）

| 情形 | 查询 | URL |
|---|---|---|
| 已有 DOI（article/book 等） | Crossref 精确题录 | `https://api.crossref.org/works/<urlencoded DOI>` |
| 已有 DOI（dataset/preprint） | DataCite 精确题录 | `https://api.datacite.org/dois/<urlencoded DOI>` |
| 已有 DOI | DOI 解析/官方落地页（看版本/勘误/撤稿） | `https://doi.org/<DOI>` |
| 无 DOI、有题名 | Crossref 标题+作者检索 | `https://api.crossref.org/works?query.title=<title>&rows=3&query.author=<first author>` |
| 无 DOI、dataset/preprint | DataCite 标题检索 | `https://api.datacite.org/dois?query=titles.title:"<title>"&page[size]=3` |
| 补充候选 | OpenAlex 标题检索 | `https://api.openalex.org/works?search=<title>&per-page=3` |
| 医学/生命科学 | PubMed 检索 | `https://pubmed.ncbi.nlm.nih.gov/?term=<title+author>` |
| 预印本 | arXiv 检索/abs | `https://arxiv.org/search/?query=<title>&searchtype=all` / `https://arxiv.org/abs/<id>` |
| 撤稿/勘误 | 出版商页面 + Crossref `update-to` 字段；必要时 Retraction Watch 数据库/新闻声明 | 以官方撤稿声明为准 |

具体命令流程：

```bash
# 1) 离线规范化、体检（必做）
python3 .skills/reference-audit/scripts/reference_audit.py normalize --input refs.bib --output refs.normalized.jsonl
python3 .skills/reference-audit/scripts/reference_audit.py verify --input refs.normalized.jsonl --output verify-before.json

# 2) 生成核对草稿（待核验/缺字段/有冲突的记录）
python3 .skills/reference-audit/scripts/reference_audit.py lookup-plan --input refs.normalized.jsonl --output lookup-plan.json

# 3) 用 web_fetch / 联网搜索按 lookup-plan.json 的 queries 查公开来源，
#    把每条结果手工整理进 lookup-results.json（格式见 lookup-plan.json 的 lookup_results_format）

# 4) 合并核验结果（默认只补空字段；冲突保留原值并记入 conflicts）
python3 .skills/reference-audit/scripts/reference_audit.py apply-lookup --input refs.normalized.jsonl --lookup lookup-results.json --output refs.verified.jsonl

# 5) 复查剩余问题（退出码 2 表示仍有需核验/修正项，不是"文献虚假"）
python3 .skills/reference-audit/scripts/reference_audit.py verify --input refs.verified.jsonl --output verify-after.json
```

### 3.4 `lookup-results.json` 填写规范

```json
{
  "items": [
    {
      "id": "ref-0001",
      "provider": "crossref",
      "locator": "https://api.crossref.org/works/10.1038/s41586-021-03819-2",
      "retrieved_at": "2026-12-24",
      "status": "ok",
      "candidates": [
        {
          "title": "Highly accurate protein structure prediction with AlphaFold",
          "authors": [{"family": "Jumper", "given": "John"}, {"family": "Evans", "given": "Richard"}],
          "year": 2021,
          "venue": "Nature",
          "volume": "596",
          "issue": "7873",
          "pages": "583-589",
          "doi": "10.1038/s41586-021-03819-2",
          "url": "https://doi.org/10.1038/s41586-021-03819-2",
          "type": "article"
        }
      ]
    }
  ]
}
```

- **id** 必须与规范化记录一致；**provider** 用实际来源（`crossref / datacite / openalex / pubmed / arxiv / publisher / other`）——只有 `crossref` / `datacite` 的 DOI 精确匹配才可判 `exact`；出版商官方页面等记 `publisher`，匹配成功后为 `corroborated`。
- **locator** 填实际查询的 URL 或官方记录 URL；**retrieved_at** 填访问日期（YYYY-MM-DD）；**status**：`ok / not_found / request_failed`。
- **candidates**：只保留标题/作者/年份/载体匹配的少量候选（通常 1–3 条）；多候选时脚本按 DOI 匹配优先、再按 `title*0.7+author*0.2+year*0.1` 排序评估，不匹配的进入 `lookup_candidates` 供人工复核。
- 候选是从 web_fetch 返回的 JSON/页面中人工/脚本摘取的**公开题录**，不是模型记忆或摘要；不确定/无法解析的字段留空或省略，不要猜测填满。
- `not_found` / `request_failed` 也如实记录，脚本保留 `unresolved` 并记警告；不要为"让结果好看"编造候选或把未查清写成 exact。
- 同一 `id` 只写一条 item；并发的多次查询（Crossref 失败后换 OpenAlex）合并候选时，以最可信来源的候选为主，可加 `provider` 字段到候选。

### 3.5 身份匹配门与脚本合并逻辑

`apply-lookup` 对每条记录：

1. **有 DOI 且候选 DOI 相同** → DOI 匹配。若题名相似度 ≥0.88（或一方题名缺失）→ 接受合并；最终 `exact`（provider 为 crossref/datacite 且无冲突）或 `corroborated`（其他 provider）。若题名差异大 → 记 `title` 冲突（`doi_match_but_title_mismatch`），状态 `conflict`，不填入其他字段。
2. **原记录有 DOI、候选 DOI 不同** → 仅当题名相似度 ≥0.90、作者相容、年份相容时接受，记 `doi` 冲突（保留原 DOI，填入其他空字段），状态 `conflict`；否则拒绝候选。
3. **原记录无 DOI** → 要求题名相似度 ≥0.90 + 作者相容（双方有作者时相似度 ≥0.5；一方无作者则放行）+ 年份相容（双方有年份时差 ≤1）。接受后：有冲突 → `conflict`；否则 `corroborated`（即使仍有字段缺失，缺失记入 `missing_fields` 由 `verify` 单独提示，不降级）。
4. 其他候选拒绝；全部不匹配 → 状态不变（`unresolved`），记 `lookup_no_acceptable_match` 并保留 top-3 `lookup_candidates` 供人工复核。没有 lookup item 的记录 → 保持原状态，记 `lookup_missing`，计入 `pending`。

**字段合并规则**：只补空字段；已有非空值且新值不一致时保留原值并追加 `conflicts`（字段、existing、incoming、provider）；作者比较按姓名词集合相似度 ≥0.75，题名比较按归一化相似度 ≥0.96，页码忽略连字符/空格差异，年份严格相等；venue/volume/issue/url 忽略大小写与首尾标点。合并后重新计算 `missing_fields` 状态。

> 注意：题名相似度在 0.90–0.96 之间的候选可通过身份门补空字段，但会因题名未达 0.96 被记为 `title` 冲突并把状态标为 `conflict`（如副标题差异、版本改题名），需人工确认是否同一文献；宁可人工看一眼，不要静默合并。

**人工复核项**：`conflict` 必须逐条回权威页面确认（可能是用户题录错，也可能是候选错/版本不同）；`no_match` 查看 `lookup_candidates` 是否题目拼写差异、作者译名、年份在线/正式差异；`missing_fields` 列出缺字段让作者补或再查官方页面（缺 DOI 不等于虚假，如中文期刊无 DOI 可保留缺失说明）；`partial`/`unresolved` 在报告注明"未完全核验/未找到"。

### 3.6 具体核验要点

- **DOI 核验**：对已有 DOI 直接查 Crossref/DataCite 精确题录并打开 doi.org；核对返回题名与稿件题名（相似度/人工判断）、作者、年份、卷期页；若 DOI 命中但题名不同 → 可能是引错 DOI 或版本不同 → conflict/人工确认。
- **无 DOI 核验**：用标题+第一作者查 Crossref/OpenAlex，再回官方页面/PubMed/arXiv；保留 2–3 候选，按"题名高度相似 + 作者至少一人匹配 + 年份差 ≤1 + 载体匹配"确定；不把首个候选/相似度高直接当结论。仍不确定 → unresolved，记录候选供作者确认。
- **中文文献**：优先 CNKI/万方/维普官方检索页（用 `web_fetch` 尝试公开页面；需登录/付费则止步）、期刊官网、DOI（若有）；无 DOI 且官方记录不可访问 → 标"未能联网核验（中文数据库需机构访问）"，给作者补 DOI/CNKI 导出或人工核对建议；**不因查不到就判虚假**，也不把百度学术/聚合页当权威证据。
- **正式版 vs 预印本**：查 DOI/官方页面版本记录；核对作者、年份、卷期页、结果是否有差异；报告写明引用的是哪个版本、是否应改引正式版；若关键数字在版本间不同，按论文所依据版本判断并提示。
- **撤稿/勘误/表达关切**：对关键引用（尤其医学、材料、高影响力结论）检查出版商页面的 Retraction/Erratum/Expression of Concern、Crossref `update-to` 关系、Retraction Watch 记录；发现撤稿仍被当作有效依据 → 高风险发现（说明撤稿日期、声明链接、建议替换/删除并说明）。**未检查**的不要写"无撤稿"；写作"在本次核查范围内未见撤稿/勘误声明"。
- **数据集/软件/网页**：核验官方仓库/机构页面、版本号/commit/发布日期、许可证、访问日期、链接可用性；引镜像/博客/第三方教程的，建议改引官方来源并注版本。失效链接给官方替代路径或建议注明访问日期。

---

## 四、`render` 引用草稿的边界

- 支持 `gbt-article-draft` / `apa-article-draft` / `mla-article-draft` 三种**期刊条目**预览；每次输出文件首行带 `DRAFT ONLY` 注释；**不是** GB/T 7714、APA、MLA 的完整实现（不处理全部文献类型、作者中文/西文细则、et al 阈值、版式、悬挂缩进等）。
- 仅当记录为 `article` 且 `verification` 为 `exact/corroborated` 且无 `missing_fields` 时脚本退出 0；否则退出 2，并在 `needs_review_ids`/`unsupported_type_ids` 中列出；非期刊类型输出 `[需样式引擎]` 提示。
- 最终合规书目必须用权威样式引擎或按目标期刊/机构要求人工核对；先完成核验再渲染，草稿不能替代题录与语义审计。会议、学位论文、数据集、软件、网页等条目一律不作为内置草稿输出。

---

## 五、`cite-check` 的边界与人工补查

- 支持三种模式：**latex**（`\cite/\citep/\citet/\autocite/\parencite/\textcite/\footcite/\nocite` 等，可选参数，跳过 `%` 注释；参考文献可来自 .bib 或稿件内 `\bibitem{key}`）；**pandoc**（`[@key]`，参考文献来自 .bib/.json/.jsonl 的 id）；**numeric**（`[1]`、`[2,3]`、`[1–3]`；跳过 Markdown 链接 `[1](url)`、图片、行内代码、代码块；References/参考文献 小节之后不再计为文内引用；定义编号来自 .bib/.json 顺序 1..N 或文内编号列表）。
- 输出：`cited`（每键/编号的次数与行号）、`defined`、`undefined`（文内引用无条目）、`uncited`（条目未被引用；`\nocite{*}` 时全部视为已引）、`duplicate_keys`、`issues`；退出码 2 表示存在对应问题（不必然代表学术错误，如"进一步阅读"条目可按 venue 规则处理）。
- **不覆盖**：自定义 LaTeX 宏/上标引用、Word 域/EndNote/Zotero 域、脚注自动编号、作者—年份文内引用与文后列表的自动匹配、跨文件 `\input`/`\include` 稿件（需先合并源文件或分别检查）、表格内复杂合并单元格。上述情形用人工核对，必要时用 `read_file`/`parse_document` 提取文内引用与文后列表后自制对照表。
- 脚本给出结构事实；`uncited` 是否需删、`undefined` 是漏列还是笔误，要结合论文与 venue 规则判断并在报告中说明。

---

## 六、操作清单（阶段 3 速查）

- [ ] 先跑 `normalize` + `verify`；记录初始 `by_issue` / 重复组 / 缺失字段。
- [ ] 联网授权确认；未授权或保密材料保持离线并声明。
- [ ] 跑 `lookup-plan`；按风险优先（Tier A > B > C）用 `web_fetch`/联网搜索查公开来源，填 `lookup-results.json`（真实 locator/retrieved_at/status；不编造）。
- [ ] `apply-lookup`；人工复核所有 `conflict`、`no_match`、`partial`、`unresolved` 与 `missing_fields`；关键条目回官方页面/原文确认。
- [ ] 核对版本/勘误/撤稿状态（尤其关键引用）；记录访问日期与证据位置。
- [ ] 重跑 `verify`；把仍未解决项写进报告"证据边界 / 待核验清单"，不写成已确认错误。
- [ ] 需要时跑 `cite-check`；自定义/Word/作者—年份引用人工补查。
- [ ] 记住：exact/corroborated 只说明**题录/身份**已核实；正文是否被正确引用、是否支持主张，由阶段 4–6 的语义审计判断。

# outline 与 results 的 JSON 契约及校验器

本文件是 `scripts/validate_outline.py` 的配套规范：先看「字段速查」，写 JSON 时照抄键名；交付前按「常见报错 → 修复」处理。脚本是确定性的，不联网、不写文件；它查结构、覆盖、引用链与证据纪律，**不判断内容真假**——语义真实性仍由检索核验与人工复核负责。

## 1. 文件布局

```text
research_outline/<topic-slug>/
├── outline.json            # 题目、范围、items、fields、execution
├── results/
│   ├── <item-id>.json      # 每个 item 一个结果文件（文件名建议=item_id）
│   └── ...
└── report.md               # 最终报告（format=docx/html 时对应扩展名）
```

- 所有路径默认相对当前任务工作目录；脚本拒绝绝对路径与含 `..` 的路径；输出不写工作区外。
- `results/*.json` 中每个文件必须带 `item_id`；文件名与 id 不一致时以文件内 id 为准并给 warning 提示。每个 outline item 恰好一个结果文件（多文件重复 id 会报错）。

## 2. outline.json 字段速查

| 键 | 必填 | 类型/约束 | 说明 |
|---|---|---|---|
| `schema_version` | 是 | 固定 `"1.0"` | 结构版本 |
| `topic` | 是 | 非空字符串 | 研究主题（可用中文） |
| `research_question` | 是 | 非空字符串 | 要回答的可判断问题，不是“调研一下 X” |
| `as_of` | 是 | `YYYY-MM-DD` | 研究基准日（判断“最新/当前”的锚点） |
| `scope` | 是 | 对象 | 必填 `geography`、`time_window`；可选 `audience`、`language`、`notes` |
| `output` | 是 | 对象 | `format` ∈ markdown/docx/html；`path` 工作区相对路径 |
| `items` | 是 | 非空数组 | 每个对象：`id`（小写字母数字连字符，≤48，唯一）、`name`（非空）、可选 `category`/`description`/`must_cover`(bool) |
| `fields` | 是 | 非空数组 | 每个字段：`name`（snake_case，≤48，唯一）、`label`、`category`、`description` 均非空；`required` bool（可选，默认 false）；`detail_level` ∈ brief/standard/detailed |
| `execution` | 是 | 对象 | `output_dir` 相对路径（默认 results）；`batch_size`、`items_per_agent` 为 ≥1 整数（默认 2、1） |

- 顶层未知键以 `_` 开头（如 `_note`）会被忽略；其他未知键给 warning。不要写 `fields` 以外的字段定义（旧版的 fields.yaml / field_categories 已废弃）。
- 至少设 2-4 个 `required: true` 字段；没有必填字段会有 warning。field 的 `label`/`category` 用于报告目录与表格分组，可中文。
- `items` 名称重复会 warning；确实指同一对象时合并，确为不同对象时改名区分。

## 3. results/<item_id>.json 字段速查

顶层键（除 `_meta` 等 `_` 开头键外，未知键 warning）：

| 键 | 必填 | 说明 |
|---|---|---|
| `schema_version` | 是 | `"1.0"` |
| `item_id` | 是 | 必须是 outline.items 的 id，且在结果目录唯一 |
| `title` | 是 | 展示名；与 outline item.name 不同会 warning |
| `researched_at` | 是 | 实际完成检索日期 `YYYY-MM-DD` |
| `fields` | 是 | 对象：每个 outline 字段 key → 字段记录；缺少 required 字段报错 |
| `uncertain` | 是 | 字符串数组：值无法核实/存在实质分歧的字段名；无则 `[]` |
| `sources` | 是 | 非空数组：进入证据链的来源（见下表） |
| `claims` | 是 | 非空数组：关键结论/主张（至少 1 条；建议 3-6 条） |
| `conflicts` | 否 | 数组；有冲突时必须写；无冲突写 `[]` |
| `counter_evidence` | 否 | 数组；反证/限定证据；为空会 warning（确无则写 `[]` 并在 gaps 解释） |
| `gaps` | 否 | 非空字符串数组；无缺口写 `["无重大缺口"]`，为空会 warning |

### 3.1 字段记录 `fields.<field_name>`

```json
{"value": "按席位计费：Team 版 199 元/席位/月（年付 8 折）。", "confidence": "high", "source_ids": ["S2"]}
```

- `value`：非空字符串/数字/非空数组；如果字段名在 `uncertain` 中，允许空值、`null` 或 `""`。未列入 `uncertain` 却为空或包含 `[不确定]` → 报错。
- `confidence`：非空字段必填，`high`（≥2 独立来源或官方一手原文明确）/ `medium`（单一可靠来源或口径需推断）/ `low`（仅有间接、估算或弱来源；通常同时列入 uncertain）。
- `source_ids`：非空字段必须是非空数组，且只引用 S/A/B 级来源；引用不存在的 id、C/D 级来源均报错。若字段在 `uncertain` 中，可以给 `[]` 或省略。
- 允许附加 `notes`（说明口径/换算）；其他属性 warning。额外字段（大纲未定义）会 warning，建议回 outline 登记。

### 3.2 来源对象 `sources[]`

| 键 | 必填 | 约束 |
|---|---|---|
| `id` | 是 | `^[A-Za-z][A-Za-z0-9_-]{0,31}$`，文件内唯一；建议 S1、S2… |
| `title` | 是 | 页面/文件/报告标题 |
| `publisher` | 否 | 机构/作者；建议写，便于判断利益相关方 |
| `source_type` | 是 | official / primary_data / academic / authoritative_media / industry_media / professional_blog / community / ai_suspected |
| `grade` | 是 | S / A / B / C / D（定义见 source-grading-and-timeliness.md；ai_suspected 必须为 D） |
| `url` | 二选一 | http(s) 链接；与 `local_path` 至少填一个 |
| `local_path` | 二选一 | 工作区内相对路径（用户上传/下载后文件） |
| `published_at` | 建议 | `YYYY`/`YYYY-MM`/`YYYY-MM-DD`；S/A 级缺失会 warning（时效敏感项必填） |
| `accessed_at` | 是 | 实际打开原文/访问日期 `YYYY-MM-DD` |
| `locator` | 是 | 定位锚点：章节标题/页码/表名/8-20 字原文可搜索短语；不得编造页码 |
| `quote` | 是 | 从原文逐字摘录的句子（不改写、不拼接、不翻译后冒充原文）；≥6 字符 |
| `notes` | 否 | 仅摘要/未读全文、翻译/口径说明、利益相关方提示等 |

- C/D 级可以登记为“已发现但降级的线索”，但不得出现在任何 `source_ids` 中；一旦登记会 warning 提醒。AI 嫌疑内容（D）建议不进 sources，只留排除记录于报告方法/局限。
- 同一来源不同主张若引文不同，可登记为同一 id（quote 取最关键的一段并在 locator 注明），或分别建 S 条目；不要重复登记同一 URL 的同一段引文。

### 3.3 主张 `claims[]`

```json
{"id": "C1", "claim": "4.2 版本于 2026-11-18 发布，新增跨文件重构与测试闭环。", "source_ids": ["S1"], "confidence": "high", "verified": "VERIFIED", "evidence_type": "官方发布记录"}
```

- 必填：`claim` 非空；`source_ids` 非空且只引 S/A/B；`confidence` high/medium/low；`verified` ∈ VERIFIED / MINOR / MAJOR / UNVERIFIABLE。
- 可选：`id`（唯一）、`evidence_type`（官方发布记录/一手数据/第三方测评/专家判断/媒体转述/作者观察/预测等）、`notes`。
- 语义约定：VERIFIED=已打开原文且引述一致；MINOR=细节措辞有微小出入但不影响主张；MAJOR=影响主张，必须修正或删除后才能入正文；UNVERIFIABLE=无法独立核验，不得进核心结论，只能作“待验证信息”。校验器只检查枚举，真实性靠核验。

### 3.4 冲突 `conflicts[]`、反证 `counter_evidence[]`、缺口 `gaps[]`

```json
"conflicts": [
  {"topic": "私有化部署价格", "positions": [
      {"view": "官方只说按年报价", "source_ids": ["S2"]},
      {"view": "第三方称实施费另计", "source_ids": ["S3"]}],
   "resolution": "两者不矛盾，均表明无公开标价；报告不估算总价。"}
],
"counter_evidence": [
  {"claim": "私有化项目常另计实施费，SaaS 标价不能直接外推。", "source_ids": ["S2", "S3"], "impact": "限定“更便宜”的结论：仅 SaaS 标价可比。"}
],
"gaps": ["未公开私有化报价；未获取按收入/客户数计的市场份额。"]
```

- `conflicts` 每条必须 ≥2 个 `positions`（各含 `view` 与 S/A/B 级 `source_ids`）和 `resolution`；若确实是口径差异而可调和，在 resolution 说明；无法判断写“证据不足”。
- `counter_evidence` 每条含 `claim`、`source_ids`、`impact`（对主结论的限定或推翻作用；确无则 `[]`，并在 gaps 写“已检索反方未找到”）。
- `gaps` 写具体缺口（缺什么、为何重要、如何补）；不要用“资料有限”泛泛带过。

## 4. 校验器 CLI 与输出

```bash
# 先释放技能资源（只需一次）
# extract_skill_assets("deep-research") → .skills/deep-research/

python3 .skills/deep-research/scripts/validate_outline.py --help
python3 .skills/deep-research/scripts/validate_outline.py outline --outline research_outline/ai-coding/outline.json
python3 .skills/deep-research/scripts/validate_outline.py results --outline research_outline/ai-coding/outline.json --results-dir research_outline/ai-coding/results
# 中途检查：缺 item 结果仅 warning；交付前去掉该参数
python3 .skills/deep-research/scripts/validate_outline.py results --outline ... --results-dir ... --allow-missing-items
# 严格模式：warning 也算失败（样例自检/CI 推荐）
python3 .skills/deep-research/scripts/validate_outline.py results --outline ... --results-dir ... --strict --json
```

- 退出码：**0** 通过（`--strict` 时无 warning 才通过）；**1** 校验失败；**2** 输入不可读或 JSON 语法错误。`--json` 时 stdout 只有 JSON：`{command, valid, strict, errors:[{path,message}], warnings:[...], summary:{...}}`，适合程序读取；stderr 仅致命错误。
- 默认输出中文摘要与逐条 `[错误] path: message` / `[警告] path: message`；Windows 下也强制 UTF-8 输出。
- `outline` 查：schema_version、topic、research_question、as_of、scope、output、items（id 唯一/格式/name）、fields（唯一/key 格式/描述/required/detail_level）、execution 数值与路径安全。
- `results` 先跑大纲校验；大纲有错时不再查结果。查：item_id 对应与唯一、必填字段覆盖、uncertain 合法性、value/confidence/source_ids、来源字段与等级、引文/锚点/日期、claims/conflicts/counter_evidence/gaps、C/D 级引用、孤儿结果、缺失 item、未知键等。

## 5. 常见报错 → 修复

| 校验信息（path: message） | 修复 |
|---|---|
| `outline.schema_version: 必须为 '1.0'` | 补 `"schema_version": "1.0"`；不要自造版本 |
| `outline.items[1].id: id 与 items[0] 重复` | 合并同一对象或改用唯一 slug；同步文件名 |
| `outline.fields[2].name: 字段 key 必须匹配 …` | 字段 key 改英文 snake_case（如 `market_share`）；中文放 `label` |
| `fields.pricing: 缺少必填字段` | 在结果里补 `pricing` 记录；若确实查不到，仍要写记录、置 `uncertain:["pricing"]` 并在 gaps 说明（必填字段不能省） |
| `fields.pricing: value 为空；若确实无法核实…` | 补值，或把字段名加入 `uncertain` 并填 gaps；不要用 “暂无” 糊弄 |
| `fields.pricing.source_ids: 引用了 C/D 级来源 'S4'` | 回源找 S/A/B 级原文替换；找不到则把字段列为 uncertain 并降级结论，不要保留 C/D 支撑 |
| `sources[2].quote: 缺少 quote…` | `web_fetch` 打开原文，复制逐字引文与定位锚点；只有摘要就换官方原文或删除该来源 |
| `sources[1].accessed_at: 必须为 YYYY-MM-DD` | 填实际访问日期；不要填发布日期 |
| `claims: claims 必须是非空数组…` | 至少写 1 条关键主张并标 confidence/verified；建议每个核心结论一条 |
| `counter_evidence: …为空` | 补反证/限定证据；确无则写 `[]` 并在 gaps 解释“已检索反方未找到” |
| `gaps: …为空` | 写真实缺口，或 `["无重大缺口"]` |
| `残项：缺少调研结果文件：<id>.json` | 完成该 item 或删除 outline item（改范围须告知用户）；中途用 `--allow-missing-items` |
| `item_id 不在 outline.items 中（孤儿结果）` | 改 item_id 或把 item 补进 outline；不要留无主文件 |
| `未定义的字段（将被忽略）` | 拼写错误就改；重要补充就登记进 outline.fields 并同步报告 |

## 6. 样例与最小自测

技能自带虚构样例 `assets/sample/`（outline.json + results/ 两个结果；产品/机构/数字/URL 均为演示虚构，不得当真实资料引用）。释放后可运行：

```bash
cd .skills/deep-research/assets/sample
python3 ../../scripts/validate_outline.py outline --outline outline.json --strict
python3 ../../scripts/validate_outline.py results --outline outline.json --results-dir results --strict
```

两条命令都应输出 `[通过]` 且错误 0、警告 0。正式任务里把样例路径换成你的任务目录即可。
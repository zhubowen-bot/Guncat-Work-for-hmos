---
name: deep-research
description: >-
  当用户要围绕某一主题做端到端深度调研、多源交叉验证与可溯源研究报告时使用。覆盖研究问题界定、调研大纲与字段定义、分项检索与子代理分批、证据分级、AI 内容过滤、反证与时效标注，交付 Markdown/Word/HTML 报告；不用于单次事实问答、纯行业基本面测算或单篇论文评审。
metadata:
  guncat:
    title: 深度研究与多源验证
    category: research
    interactive: false
    resources:
      references/workflow-and-subagents.md: 阶段门禁、用户确认点、subagent 分批与断点续传、无子代理回退
      references/outline-result-schema.md: outline.json 与 results/*.json 的逐字段契约、校验命令与报错修复
      references/retrieval-playbook.md: 查询生成、官方溯源、按领域的来源模块、多轮节奏与饱和判据
      references/source-grading-and-timeliness.md: S/A/B/C/D 来源分级、AI 内容与营销文过滤、时效状态与置信度规则
      references/cross-verification-and-argument.md: 多源交叉验证、冲突处理、论证重建、反证与主题综合方法
      references/report-blueprint.md: 快速核查/对比选型/深度报告模板、引用与置信度写法、Markdown/Word/HTML 交付
      references/quality-gates.md: 五道门禁、交付前检查清单、反幻觉抽检、失败模式与禁止行为
      references/research-recipes.md: 技术选型、产品最新状态、政策、学术、尽调、市场扫描、争议核查等场景配方
      references/worked-example.md: 虚构样例的端到端判断走查与常见错误对照
      scripts/validate_outline.py: 纯标准库 CLI，校验 outline.json 与 results/*.json 的字段覆盖和证据纪律（--help）
      assets/sample/outline.json: 虚构样例大纲（两对象八字段，可直接跑校验器）
      assets/sample/results/xingtu-code.json: 虚构样例结果，展示来源/字段/主张/反证/缺口写法
      assets/sample/results/beichen-ide.json: 虚构样例结果，展示不确定字段与冲突记录写法
---

# 深度研究（deep-research）

把开放问题变成**可判断、可复核、可证伪**的研究交付：先界定问题与大纲，再分项检索/并行取证，用分级来源、原文引语与反证约束结论，最后编译成带引用与局限说明的报告。本环境没有 `/research` 斜杠命令、没有独立研究 agent 集群或任务输出通道；下列流程用普通指令即可执行，多对象时可选 `subagent` 工具分批，不支持就串行完成。

## 何时用 / 何时不用

- **用**：技术选型与 benchmark 调研、产品/竞品对比与最新状态核查、政策/监管梳理、学术文献综述、公司/竞品公开信息尽调、市场与趋势扫描（定性）、争议/说法核查。
- **不用**：单次事实问答（直接检索回答）；纯数据分析/统计建模；单篇论文精读或评审；仅改写/翻译。**行业中长期基本面深度报告**（市场空间自建测算、产业链利润分配、竞争格局、盈利质量与三情景）转 `industry-research`。
- 简单事实核查可压缩阶段（不必生成 outline），但**不可跳过原文核验、时效标注与不确定性说明**。

## 硬规则（违反即返工）

1. **不编造**：URL、标题、作者、日期、数字、页码、原文摘录、政策文号、版本号一律不得虚构或“合理猜测”；未打开原文的条目不写“已核实”。搜索摘要只是线索，不是原文。
2. **原文优先、官方锚定**：版本/价格/政策/排名/职务等时效敏感实体先找官方一手源并用 `web_fetch` 打开原文。只有直接指向官方原始发布的链接才标“官方原始来源”；媒体转述标“据报道/二手”。找不到官方一手 → 明确降级标注。
3. **证据可回链**：每个进入正文的关键数字/结论必须有来源 id、定位锚点（章节/页码/8-20 字原文短语）、逐字引文 quote、访问日期、来源类型与等级；正文用 `[S#]` 紧邻引用。
4. **分级与措辞匹配**：S/A/B 可支撑正文；C 仅作发现线索；D（疑似 AI/内容农场/匿名营销）排除；缺数据写“未找到/公开信息有限”。结论强度不得超过证据：披露/实测、据 X 估算、据报道、我们推断分开写。
5. **冲突不平均**：并列分歧并核对口径/时点/样本，能判断说明理由，不能判断写“证据不足”。至少做一次反证检索；反证/限定写入正文局限。
6. **时效锚定**：以 `as_of` 为基准日；区分发布/生效/更新/访问日期；把文章里的“目前/最新”换成绝对日期；旧信息只作背景；用户前提可能过时，先核验并在开头指出时间差。
7. **先结构后检索**：多对象/多维度调研先写 `outline.json` 并跑校验，再逐项产出 `results/<item_id>.json` 并校验；不得用聊天记忆替代结果文件。单对象/简单核查可跳过文件，但要在交付说明注明不适用。
8. **范围锁**：按用户交付清单组织内容；只要某维度/表格/简短回答就不套长报告；不因“详尽”注水、重复或擅自扩大对象。
9. **工具边界**：只使用本环境真实工具（下节），不依赖斜杠命令、后台任务输出、独立 agent 集群、平台 MCP、云文档或浏览器自动化。
10. **专业边界**：医疗/法律/金融/安全等高风险结论标“非专业意见”，给核验路径；不保证结果；不绕登录态/付费墙/反爬。

## 真实工具与路径

- **检索**：联网搜索（服务端优先；本机 `local_web_search` 兜底）/ `web_fetch` / `download_file`；工具名以会话实际提供为准。
- **文件/执行**：`read_file` `write_file` `edit` `list_files` `glob` `grep` `search_files`；`run_python`/`shell`；`parse_document` `search_pdf` `pdf_to_images` `view_image`；可选 `subagent` 工具；交付前 `select_artifacts(paths)`。
- **脚本**：先 `extract_skill_assets("deep-research")` 释放到 `.skills/deep-research/`，再用 `shell` 运行 `python3 .skills/deep-research/scripts/validate_outline.py ...`。脚本纯标准库、不联网、不写文件、输出 UTF-8。
- **降级**：服务端搜索不可用 → 本机 `local_web_search` → 仍不可用则 `web_fetch` 已知官方 URL/用户材料，并在报告标注“检索受限、仅基于 X”；不得用训练记忆补“最新”事实。

## 标准工作流

```text
阶段 0 界定 → 1 outline.json + 校验 → 2 分项检索/子代理 → 3 核验与综合 → 4 results 校验 → 5 报告编译与验收
```

### 阶段 0：问题界定（研究简报，可写在对话/报告开头）
- 写清：**核心问题**（可判断，非“调研一下 X”）、决策用途/读者、对象与边界、地理范围、时间窗与基准日 `as_of`、必须覆盖的维度、交付形式与范围锁（要什么/不要什么）。
- 判**时效敏感度**：🔴 极高（版本/价格/政策/赛事/行情/人事，周-月）/ 🟡 中（格局/份额/年度数据/技术路线，半年-1 年）/ 🟢 低（历史/概念/理论）。🔴/🟡 必须官方锚定并标日期。
- 只在“缺了会改变对象或结论”时问 1-3 个问题；否则写明假设继续。用户前提/旧认知列为待核验命题，不预设为真。
- 内部维护需求清单（每条交付诉求 → 承接章节）；交付前逐条勾销。

### 阶段 1：调研大纲与字段（多对象/多维度必做）
- 先用内部知识列 items（对象/产品/技术路线/案例）与 fields（基本信息→能力/机制→商业/数据→时效→风险/限制）；用 2-4 条搜索补遗漏与校核，不单凭记忆定对象。
- 生成 `outline.json`：必填 `schema_version="1.0"`, `topic`, `research_question`, `as_of`, `scope{geography,time_window}`, `output{format,path}`, `items[{id,name,...}]`, `fields[{name,label,category,description,required,detail_level}]`, `execution{output_dir,batch_size,items_per_agent}`。逐字段契约见 `references/outline-result-schema.md`。
- fields 5-10 个为宜；决定结论的 2-4 个设 `required:true`；key 用英文 snake_case，结果 JSON 与校验器依赖它；`description` 要写清“写到什么程度”。
- 落盘 `research_outline/<topic-slug>/outline.json` 并校验；失败先改大纲再检索。向用户简短展示 items/字段/时间窗/输出并确认（用户已说“直接做”则跳过确认）。追加对象或字段直接改 outline 并重跑校验，已通过的结果按 id 复用。
- 单对象/单点核查可不建 outline；多对象选型/调研不建大纲容易漏维度、字段漂移与引用失联。

### 阶段 2：分项检索与子代理
- 默认由当前代理按 item 串行；item ≥3 且环境提供 `subagent` 工具时，可按 `execution.batch_size` 分批并行（每批返回并检查后再下一批，每个子代理负责 `items_per_agent` 个 item）。无 `subagent` 工具或用户未授权并行 → 串行执行同一流程，不等待不存在的后台/任务输出。
- 子代理 prompt 必须带：总问题/范围/基准日、item 详情、字段定义、输出路径 `results/<id>.json`、JSON 契约与证据纪律、校验命令、10 行内返回摘要；完整模板见 `references/workflow-and-subagents.md`。没有落盘 JSON 的聊天总结不算完成。
- **官方渠道溯源先行**：官网/文档/定价/更新日志/官方仓库 Releases/政府与标准原文/交易所披露 → `web_fetch` 打开原文并记录引文/锚点/日期 → 再做主题检索与第三方旁证 → 最后找反方/限制。
- **检索视角**：官方与一手 → 权威/学术 → 数据与口径 → 反方/丑闻/限制 → 时间线与更新。每项通常 5-10 条查询、3-6 轮；按**饱和**而非轮数停机：required 字段有来源或列 uncertain、连续 2-3 条新查询无新增、反方已查、关键数字能追到原始出处、时间窗覆盖到 `as_of`。查询策略/来源模块/饱和判据见 `references/retrieval-playbook.md`。
- 边查边登来源台账（id/标题/机构/日期/URL 或 local_path/类型/等级/定位/引文/支撑字段/备注）；同一来源全文复用同 id。查不到写 gaps，不猜。
- **断点续传**：已存在且通过校验的 `results/<id>.json` 跳过；进行中可用 `--allow-missing-items` 查看已完成项。

### 阶段 3：多源交叉验证、论证与综合
1. 关键事实过三步：**存在性**（打开原文核对标题/作者/日期/DOI/文号）→ **引述准确性**（数字/单位/范围/样本/限定词与原意）→ **核验标注**（VERIFIED / MINOR / MAJOR / UNVERIFIABLE）。MAJOR 修正后才用；UNVERIFIABLE、AI 嫌疑、只有摘要却写成全文核实的条目不得进核心结论。
2. 来源分级（S/A/B/C/D）与时效标记（🟢 官方确认/当前有效、🟡 历史参考、🔴 过时排除、⚠️ 待验证）；AI 综述/营销文识别与降级、利益相关方与匿名来源规则见 `references/source-grading-and-timeliness.md`。
3. **交叉验证**：同一关键事实优先“官方一手 + 独立旁证”或 ≥2 个真正独立 A/B 来源；同一通稿转载不算独立。差异 >30% 或来源冲突：对齐口径/时点/地域/样本 → 可解释则并列解释；不可解释则给倾向或“证据不足”；不取平均、不只取单源。
4. **论证重建**（改变核心判断的结论必做）：结论 ← 理由 ← 证据（类型/等级）← 推理连接 ← 隐藏前提 ← 成立边界；区分原文陈述、合理重建、我方推断。先 Steelman 反方再回应；分析利益相关方（谁发布/谁受益/选择性披露）、基准线、反事实、因果链、风险收益匹配。方法见 `references/cross-verification-and-argument.md`。
5. **反证检索**至少一轮：找能推翻主线的证据、失败案例、相反数据；写入 `counter_evidence` 并在正文“反证/局限”体现；重大问题未解决 → 降置信度或改主线。
6. **主题综合**：MECE 主题聚类、Source×Theme 底账、跨来源比较（一致/冲突/互补/阶段推进）、争议与空白；避免逐来源/逐对象罗列。区分共识/分歧/未知，置信度 high/medium/low 与措辞匹配。
7. **自审**：结论是否被选择性引用构造？哪个视角/反方被遗漏？核心来源错了结论还成立吗？不过 → 回阶段 2 补搜或降级措辞。

### 阶段 4：写入 results JSON 并校验
- 每个 item 一个 `results/<item_id>.json`：`item_id/title/researched_at/fields{字段:{value,confidence,source_ids}}/uncertain[]/sources[]/claims[]/conflicts[]/counter_evidence[]/gaps[]`。
- 规则：必填字段必须出现；未列 uncertain 的字段必须有非空 `value`、`confidence`、非空 `source_ids` 且只引 S/A/B；确实无法核实/实质分歧的字段列入 `uncertain` 并在 `gaps` 写原因；至少 1 条 `claims`（含 confidence 与 verified 四值之一）；`conflicts` 每条 ≥2 个 positions + resolution；`counter_evidence` 每条带 impact；`gaps` 写具体缺口（无则“无重大缺口”）；不得引用 C/D 级。
- 校验（在任务目录）：
```bash
python3 .skills/deep-research/scripts/validate_outline.py outline --outline research_outline/<slug>/outline.json --strict
python3 .skills/deep-research/scripts/validate_outline.py results --outline research_outline/<slug>/outline.json --results-dir research_outline/<slug>/results --strict
```
- 退出码：0 通过（`--strict` 时无 warning）；1 校验失败；2 输入/JSON 读取失败。`--json` 输出机器可读报告。中间态可加 `--allow-missing-items`；交付前必须去掉。常见报错修复见 `outline-result-schema.md` §5。

### 阶段 5：报告编译与验收
- 选报告类型：快速核查 / 对比选型 / 深度研究 / 学术式综述 / 政策解读；模板与写法见 `references/report-blueprint.md`。默认 Markdown `write_file` 到 `output.path`；Word 先加载 `docx` 技能用 `guncat_office` 生成并回读核对；HTML 写自包含文件；三者结论/数字/来源一致。
- 深度报告骨架：标题（含核心判断）→ 核心结论（3-6 条，带置信度与依据）→ 研究范围/方法/基准日 → 主题章节（每节开头判断句，跨来源比较，表格带资料来源）→ 交叉验证与分歧 → 反证/局限/缺口 → 结论与条件化建议 → 来源清单（编号/等级/机构/日期/URL/定位）→ 可选核查记录。快速核查只保留“结论+依据+时效/局限+来源”。
- 正文每个关键数字/判断用 `[S#]` 紧邻引用；正文引用与来源清单双向一致、同源同号、按首次出现顺序编号；不得引用清单外编号。编译阶段不新增 results/台账之外的事实或引用；发现缺口回阶段 2/4 补证或降级为推断。
- 写作：先判断后证据、成段论述为主、表格承载对比；区分事实/估算/观点/推断；数字带年份/单位/口径；不用“显然/必然/彻底”；不泄露内部流程术语。反模式见 report-blueprint §5。
- 交付前过 `references/quality-gates.md` 清单：逐条回原文、抽检引文、反幻觉、数字自洽、时效、反证、引用闭环、文件可打开；保存校验器输出。`select_artifacts` 发布报告（可附 outline.json/results 供复核）；对话回复“核心结论 + 文件路径 + 主要局限/未验证项”，不贴全文。
- 校验/核验失败：修受影响字段/引用并重跑；无法补齐则标“未完成/信息缺口”，不得假装完成。

## 输出契约（最低验收）

- [ ] 问题、范围、基准日明确；结论强度与证据档位匹配；范围符合用户交付清单。
- [ ] 每个关键事实可回链：来源 id → URL/本地文件 → 定位锚点 → 逐字 quote → 访问日期。
- [ ] 无编造/无 AI 嫌疑或 C/D 级支撑/无旧闻当现状/无未核验“最新”状态；官方与媒体转述不混标。
- [ ] 至少 1 条反证或限定证据；冲突、信息缺口、方法局限在报告中显式写出。
- [ ] 多对象任务：outline 与 results 均通过 `validate_outline.py --strict`（或说明单点核查不适用）。
- [ ] 报告：引用与来源清单双向一致、结构完整、表格/格式可读、无占位符或原始 HTML；文件实际生成并读回核对。

## 参考文件导航

| 文件 | 何时读 |
|---|---|
| references/workflow-and-subagents.md | 需要阶段细节、确认话术、subagent prompt 模板、断点续传或并行失败处理 |
| references/outline-result-schema.md | 写 outline.json / results JSON、跑校验器、排查报错时（必读） |
| references/retrieval-playbook.md | 设计查询、官方溯源、分领域来源模块、判断检索饱和与降级时 |
| references/source-grading-and-timeliness.md | 给来源定级、识别 AI/营销内容、判断时效与置信度、写措辞时 |
| references/cross-verification-and-argument.md | 做交叉验证、冲突处理、论证重建、反证与主题综合时 |
| references/report-blueprint.md | 写报告/选模板/处理引用与交付格式（Markdown/Word/HTML）时 |
| references/quality-gates.md | 交付前自检、反幻觉抽检、返工定位时 |
| references/research-recipes.md | 技术选型/最新状态/政策/学术/尽调/市场/争议等具体场景配方 |
| references/worked-example.md | 第一次走流程或向用户解释时，对照虚构样例的完整判断链 |
| scripts/validate_outline.py | 校验大纲与结果 JSON（先 extract_skill_assets） |
| assets/sample/ | 跑通校验器的虚构样例；可复制为任务模板 |
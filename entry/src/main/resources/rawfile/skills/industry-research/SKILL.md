---
name: industry-research
description: >-
  当用户要求对某行业或赛道做中长期基本面深度研究，覆盖市场空间测算、产业链利润分配、竞争格局、政策与技术驱动、景气周期与商业化路径时使用。输出有判断主线、数据分级、引用纪律与可复核测算的报告；不用于个股、行情或单份财报解读。
metadata:
  guncat:
    title: 行业深度研究
    category: research
    interactive: false
    resources:
      references/task-router.md: 快速/完整模式选择、适用边界、研究对象与结构类型判定、基准年
      references/data-grading-and-citation.md: 三级数据分级、各维度合格来源、措辞表、[n] 引用与来源台账、缺证据处理
      references/analysis-framework.md: 规模/利润池/格局/驱动/周期/政策/盈利/预期差/证伪等分析镜头与公式
      references/industry-structure-playbooks.md: 产业链型/网络型/资产负债型/单店模型型的必查项、盈利模型与误判
      references/insight-spine.md: 判断主线七格表、三情景、子命题与 T 信号设计及虚构样例
      references/report-blueprint.md: 九章骨架、六批分片、各板块写法、引用/口径规范、免责声明原文与自检清单
      references/market-models.md: CAGR、TAM/SAM/SOM、利润池、CR/HHI、单位经济、杜邦与情景公式及算例
      references/report-pipeline-guide.md: 装配/重排/校验/测算脚本的命令、行为、退出码、报错修复与样例自测
      scripts/report_pipeline_common.py: 管线共享常量与纯函数库（固定章节、免责声明、引用解析）（--help）
      scripts/renumber_references.py: 按正文首现顺序重排 [n] 与参考文献、规范相邻多引（--help）
      scripts/assemble_report.py: 拼接六分片为 output/report.md 并自动重排引用（--help）
      scripts/validate_report.py: 分片/阶段/整篇校验：九章、回扣主线、引用闭环、占位符、免责声明（--help）
      scripts/market_math.py: 可复核测算 CLI：CAGR、量价市场、三情景、CR/HHI、利润池、单位经济、ROE 杜邦（--help）
      assets/report-template.md: 可直接填写的九章报告骨架（含免责声明原文；占位符不得残留在交付物）
      assets/sample/parts/01-executive-summary.md: 虚构样例分片 1：主标题与核心观点（共识 vs 非共识）
      assets/sample/parts/02-industry-definition-scale.md: 虚构样例分片 2：定义、规模对照与自算、情景、历史坐标
      assets/sample/parts/03-structure-competition.md: 虚构样例分片 3：产业链、利润池剪刀差、格局与终局
      assets/sample/parts/04-drivers-constraints.md: 虚构样例分片 4：五维矩阵、技术路线、政策梳理
      assets/sample/parts/05-trends-opportunities.md: 虚构样例分片 5：趋势、T 信号清单、预期差与三情景
      assets/sample/parts/06-commercialization-risk-refs.md: 虚构样例分片 6：盈利质量、落地路径、风险、结语、来源与免责声明
      assets/sample/output/report.md: 样例经装配脚本生成的完整报告，可直接跑校验与重排检查
---

# 行业深度研究（industry-research）

面向**行业/赛道中长期基本面**的专业研究报告：先判断未来 3-5 年最关键的变化、核心矛盾与利润池流向，再围绕可验证的主线组织规模测算、产业链利润分配、竞争格局、政策/技术/周期驱动、盈利质量与商业化路径，交付**有判断、有数据分级、有引用纪律、可复核计算**的报告。本环境的真实路径是：联网检索官方/一手来源 → 本地文件沉淀来源台账与分片 → 纯 Python 脚本装配/重排/计算/校验 → Markdown（可选 Word/HTML）交付；不依赖付费终端、平台专用取数或在线文档上传。

## 模式选择（先判断，别一律写长报告）

- **快速模式（默认）**：行业泛问、单一维度、要求简短、只给行业名且未要求完整报告 → 只围绕问题给结论、2-4 条关键依据、数据来源与不确定性；不套九章模板、不生成 parts/output、不读完整报告类参考。用户只要求保存回答时，保存当前内容即可，不扩写。
- **完整模式**：用户明确要“完整/全面/深度行业研究报告/中长期基本面研究”，或要求覆盖规模测算+产业链利润+格局+驱动+盈利+商业化路径的综合报告 → 执行下方工作流、六批分片、脚本与校验。
- **聚焦问题**：完整报告里用户强调的焦点（市场空间、竞争格局、政策影响、技术路线、出海、预期差等）作为报告内部重点章节，不把完整报告缩成只答焦点；若用户只要该焦点，按快速模式回答。
- 只给行业名默认快速模式；不要反问“要简单还是完整”拖延（除非缺少会改变研究对象的事实）。

## 硬规则（违反即返工）

1. **无来源数字不入正文**：每个数字都要能在文末参考文献或来源说明中追溯；每个关键判断说清依据来自官方一手、法定披露、协会/机构统计、券商估算、媒体还是本研究测算。绝不凭印象、常识或模糊出处补数字。
2. **数据三级与措辞匹配**：一级（官方政策/统计原文、年报/招股书/公告等法定披露、用户授权原始数据）可写“显示/披露/规定”；二级（协会/第三方机构/券商估算、权威媒体原创）必须显名归因并写“据 X 测算/据报道”；三级（聚合站/自媒体/论坛/营销稿/AI 综述）只作线索、不得入正文。结论强度不得超过证据档位。
3. **政策与硬事实必须官方一手**：政策/法规/标准/补贴/准入必须回官方原文并定位条款（发文机关、文号、发布/生效日期）；公司硬数字以法定披露为准（公司自述标“公司称”）；聚合站/媒体转述只作线索。
4. **判断主线先行且可证伪**：写正文前先完成判断主线底稿（一句话判断、七格表、三情景结果、各章子命题与 T 信号）；每个核心判断都要能回答“什么信号会推翻它”。没有主线就写报告 → 资料汇编，返工。
5. **事实支撑判断，不替代判断**：结论先行、章节开头亮明判断，成段论证“论点—数据—含义”；每处尽量给数字/量化测算/对比，再点这对决策意味着什么；列表只用于风险、参考文献、T 信号、情景等真正并列项。
6. **冲突不平均、缺数据不补造**：多源差异 >30% 并列解释口径，不取平均；口径/时点不可比时分开呈现并限定结论；查不到写“公开信息有限/缺口”，并写缺什么、为何重要、如何核验；缺数据本身是分析结论。反方/反证至少检索并回应。
7. **时效锚定**：用当前日期确定基准日与预测窗口（当前年 +5，用户指定则从用户）；规模/政策/融资/技术/价格以检索与打开原文为准（记忆可能过期）；数据基期与发布日分开；预测/情景标年份与假设；历史信息不作当前事实。
8. **口径先行**：报告开头/相关章节写清主体、地区、币种、金额单位、含税/不含税、自然年/财年、销量/收入/出货/装机口径；同一指标在摘要/正文/表格/情景中一致；“同比”与“百分点(pct)”、“归母”与“合计”、“毛利”与“净利”不混用。
9. **可复核测算**：自建测算标“本研究测算”，写清输入来源、公式与假设；可用 `scripts/market_math.py` 复算并把输出与正文对上；正文与脚本结果不一致不上交。关键假设给敏感性/三情景，不只给单点。
10. **引用纪律**：正文用 `[n]` 紧邻数据/判断；同一来源全文同号；最终按首现顺序连续 1..N；文末参考文献每条以 `[n] ` 开头、给来源/日期/真实 URL 或文件线索，与正文双向一致；无来源清单的“据业内”不入正文。
11. **合规与边界**：只取公开、合法可访问内容，不绕登录/付费墙/验证码/反爬；不编造或泄露非公开信息；高风险领域加非专业意见提示；行业报告不是个股买卖建议。报告必须保留免责声明原文（完整模式），不可删改。
12. **不泄露内部机制**：报告正文不出现 “本技能/子代理/校验器/outline/parts” 等工程词、不出现“结构类型：…/本板块要证明的子命题：…”标签、不出现旧平台名或旧工具名。

## 真实工具与路径

- **检索**：联网搜索（服务端优先；本机 `local_web_search` 兜底）/ `web_fetch` / `download_file`；工具名以会话实际提供为准。打开原文优先于搜索摘要。
- **读取**：`read_file` `parse_document` `search_pdf` `pdf_to_images` `view_image` `read_xlsx`；用户提供的 Excel/CSV/PDF/文本是重要来源（注明出处/口径/时点），用 `run_python` 解析。
- **写入/执行**：`write_file` `edit` `list_files` `glob` `grep`；`run_python`/`shell`；交付前 `select_artifacts(paths)`。
- **脚本**：先 `extract_skill_assets("industry-research")` 释放到 `.skills/industry-research/`，再用 `shell` 运行 `python3 .skills/industry-research/scripts/…py`。全部纯标准库、不联网、不写工作区外、UTF-8 输出、有 `--help`。
- **无专用金融终端/平台接口**：不假设有 Wind/Choice/彭博或平台取数工具；公开检索能打开的数据按底层来源分级；用户提供的数据库导出注明“用户提供”与取数通道；取不到就列缺口，绝不编造“已查询某库/某终端”。
- **降级**：搜索不可用 → 重试换关键词 → 本机兜底 → `web_fetch` 已知官方 URL/用户材料；仍不可用则在报告标注检索受限、只基于已有来源，不把记忆当最新数据。

## 标准工作流（完整模式）

```text
阶段 0 模式/路由 → 1 定锚与判断前置 → 2 检索取证与来源台账 → 3 判断主线底稿 → 4 可复核测算 → 5 六批分片写作 → 6 装配/重排/校验 → 7 交付与抽查
```

### 阶段 0：模式与路由
读 `references/task-router.md`：确认快速/完整/聚焦；判断是否真为行业中长期基本面（个股/行情/单份财报/事件点评转相应任务或技能）；明确研究对象（整体行业/某环节/技术路线/周期位置/政策主题）与行业结构主类型（产业链型/网络型/资产负债型/单店模型型，见 playbooks）；记录用户焦点与决策意图（投资/入局/战略/学习）。

### 阶段 1：定锚与检索准备
- 用 `shell` 的 `date +%Y-%m-%d` 取当前日期 → 确定 `as_of`（基准日）、`base_year`（当前年）、预测窗口（当前年+5，或用户指定），写入报告封面/方法说明。承认训练知识可能过期。
- 明确范围：地区/币种/单位、细分边界、时间窗；用户已有模板/口径/年份优先。
- 先读 `references/data-grading-and-citation.md` 与 `references/industry-structure-playbooks.md`；准备来源台账（工作底稿，如 `work/source_ledger.md`，列：编号/标题机构/日期/URL或文件/取数通道/级别/角色/原文数字单位口径/支撑章节/访问日）。台账不进入报告正文，可按需附复核材料。

### 阶段 2：检索取证（按覆盖度停机，不按轮数）
按五大板块所需维度成组检索、同步推进（不逐条串行干等）：
1. **定义/规模/历史**：官方统计、协会统计、第三方机构、券商原文；至少 2 个独立来源对照规模；历史 2-3 轮周期锚点。
2. **产业链/利润池/格局**：各环节上市公司年报分业务收入与毛利率、招股书、协会/研报成本拆解；CR3/CR5 口径与年份；代表公司法定披露。
3. **驱动/制约**：需求数据、技术路线资料（论文/白皮书/公司披露）、政策原文（部委/监管/标准/地方细则）、成本价格、竞争动态。
4. **趋势/信号/预期差**：政策前瞻、招标/价格/产能/库存/续约等可观测数据、券商一致预期与反方观点。
5. **盈利/商业化**：样本公司 3 年营收/毛利率/净利率/ROE/经营现金流/资本开支/应收存货；单位经济/成本结构所需价格与成本拆分；融资/并购公告（如适用）。
- 查询策略：官方文件名/文号/`site:gov.cn`；公司全称+「年报/招股说明书/公告/投资者关系」；机构名+「报告/白皮书/测算」；英文关键词（海外/学术/技术路线）；反方词（「价格战/产能过剩/退坡/减值/质疑/风险」）。
- 优先级：官方政策原文与统计 → 公司法定披露 → 协会/第三方/券商原文 → 权威媒体原创 → 社区/聚合站只作线索；每发现一个数字，回原文核对数值、单位、口径、日期，并登记台账。
- 覆盖判据：五大板块的决策关键数据都有可溯源来源或明确列缺口；政策事实有官方原文；关键判断有至少两类独立证据/反证；新增查询不再带来新事实即可停。**缺数据/取不到就列缺口**，不为凑数编造或继续堆低质来源；某通道不可用只对受影响板块降级并标注，不假装完成。

### 阶段 3：判断主线底稿（写正文前必做）
按 `references/insight-spine.md` 在对话/工作底稿完成：
- **一句话主线**（可验证、可推翻，不是“空间大、长期看好”）；
- **七格表**：决策问题 / 市场共识 / 非共识判断 / 核心数据（3-5 个带单位、年份、口径、来源的锚点）/ 因果链 / 利润池与价值迁移 / 验证与证伪信号（T1、T2…含阈值/方向/观察窗口）；
- **三情景速览**（乐观/中性/悲观：先写结果——规模/利润方向/结论含义——再写假设）；
- **各章子命题**（每章领一个，不重复）。
- 证据推翻判断时先改底稿再动笔；反证/重大缺口要降置信度或改主线，不能只放在风险提示敷衍。

### 阶段 4：可复核测算
- 用 `scripts/market_math.py` 复算并记录：CAGR、量×价 TAM/SAM、三情景、CR/HHI、利润池与剪刀差、单位经济与盈亏平衡、ROE 杜邦；公式/算例/口径见 `references/market-models.md`。
- 示例（释放后）：
```bash
python3 .skills/industry-research/scripts/market_math.py cagr --start 420 --end 961 --years 5 --json
python3 .skills/industry-research/scripts/market_math.py scenarios --base 420 --years 5 --rates "乐观=25%,中性=18%,悲观=8%"
python3 .skills/industry-research/scripts/market_math.py profit-pool --segment "上游材料:revenue=120,gm=45%" --segment "中游集成:revenue=400,gm=18%" --segment "下游运维:revenue=200,gm=35%"
python3 .skills/industry-research/scripts/market_math.py dupont --net-profit 8 --revenue 100 --assets 150 --equity 50
```
- 输入值必须来自台账/用户文件/明确假设；命令中的数字仅为演示示例，正式任务替换为真实输入。报告写“本研究测算”+公式+假设；脚本只保证算术正确，不替代来源核验。

### 阶段 5：六批分片写作
- 写作前读 `references/report-blueprint.md`（各章展开重点、写法、引用/口径规范、免责声明原文）；可按 `assets/report-template.md` 起稿，但必须删尽占位符与提示语。
- 在任务目录写六个固定分片（按顺序写完整再进入下一批）：
  `parts/01-executive-summary.md`（H1+核心观点：判断、核心数据、共识 vs 非共识、主线论证链）→ `02-industry-definition-scale.md`（一、1.1–1.4+回扣主线）→ `03-structure-competition.md`（二、2.1–2.7+回扣主线）→ `04-drivers-constraints.md`（三、3.1–3.3+回扣主线）→ `05-trends-opportunities.md`（四、4.1–4.7+回扣主线）→ `06-commercialization-risk-refs.md`（五、5.1–5.6+回扣主线 + 风险提示 + 结语 + 参考文献 + 免责声明原文）。
- 每章开头用亮明判断的主题句；每章末尾 `### 回扣主线` 2-3 句（总结本章→印证/强化/限定主线→联动 T 信号）；4.4 用 T1/T2… 清单表（指标/来源/窗口/阈值/触发后含义），4.7 三情景必须给结果并挂 T 信号，风险提示逐条挂 T 信号；正文 [n] 紧邻数字/判断；表格写“资料来源”；不出现内部标签/工程词。
- 写作阶段引用可先用台账临时编号，但同一来源全文同号、参考文献行首列出；最终由脚本重排。正文每个关键数字/判断必须在来源台账中有对应记录；编译时发现缺证据 → 回阶段 2 补证或降级/列缺口，不新增无源数字。

### 阶段 6：装配、重排、校验（交付闸门）
先释放脚本（一次）：
```bash
# extract_skill_assets("industry-research")
python3 .skills/industry-research/scripts/assemble_report.py --parts-dir parts --output output/report.md
python3 .skills/industry-research/scripts/renumber_references.py --file output/report.md --check
python3 .skills/industry-research/scripts/validate_report.py --stage stage --parts-dir parts --strict
python3 .skills/industry-research/scripts/validate_report.py --stage final --file output/report.md --strict
```
- 装配按文件名升序拼接并默认自动重排引用；引用不一致时脚本保留原文并警告，由 final 校验拦截。详细行为/退出码/报错修复见 `references/report-pipeline-guide.md`。
- 校验不通过：按 errors 的 path/line 修受影响分片/引用/免责声明，重新装配并重跑；**不得**改校验器、删检查项或手改 output 绕过（手改 output 会被下次装配覆盖）。校验通过后保存命令与摘要作为交付证据。
- 快速模式不生成 parts/output，也不跑完整校验；在交付说明标“快速模式，未生成完整报告产物”。

### 阶段 7：交付与抽查
- 默认交付 `output/report.md`（Markdown）；用户要 Word → 加载 `docx` 技能用 `guncat_office` 生成 .docx 并回读核对；要 HTML → `write_file` 写自包含 HTML；三者结论/数字/引用一致（详见 report-blueprint §5）。
- 交付前对照 `references/report-blueprint.md` §6 自检清单逐条确认：核心证据回原文核验、复算关键测算、数据分级/引用闭环、T 信号与风险联动、时效、免责声明原文、文件可读。`select_artifacts([...])` 发布报告。
- 对话回复：核心结论摘要（5-8 行，含置信度/条件）+ 报告路径 + 主要局限/缺口/未验证项；不贴全文，不宣称未执行的核验或数据源。

## 输出契约（完整模式最低验收）

- [ ] 唯一 H1 主标题含「——」核心判断；固定 9 个 H2 按要求顺序；五大板块各一个 `### 回扣主线` 且为章末最后一节；无额外 H2。
- [ ] 摘要有共识 vs 非共识、核心数字、主线论证链、验证信号；4.4 有 T1/T2… 信号表；4.7 三情景有结果并挂信号；风险逐条联动；正文无内部标签。
- [ ] 至少 1 个 Markdown 表格；核心判断/数字有来源 [n]；正文引用首现顺序 1..N 连续、与参考文献双向一致；参考文献行首 [n] 且给真实 URL/文件线索。
- [ ] 数据分级措辞正确：政策/法定披露官方一手；二级显名；三级不进正文；无编造/无占位符/无原始 HTML/平台旧词；免责声明原文完整。
- [ ] 自建测算写公式/输入/假设并标“本研究测算”；关键假设有三情景/敏感性；ROE、现金流、利润池等关键计算可复算且与正文一致。
- [ ] `assemble_report.py` 成功；`validate_report.py --stage stage --strict` 与 `--stage final --strict` 通过；`renumber_references.py --check` 退出 0。
- [ ] 文件已读回/打开核对；`select_artifacts` 已发布；对话给结论+路径+局限。

## 参考文件导航

| 文件 | 何时读 |
|---|---|
| references/task-router.md | 开工第一步：模式、适用边界、对象/结构类型、焦点与基准年 |
| references/data-grading-and-citation.md | 取数与写正文前（必读）：分级、合格来源、措辞、引用、缺口 |
| references/industry-structure-playbooks.md | 判定行业结构后：对应分支的必查项/盈利模型/误判 |
| references/analysis-framework.md | 设计章节论证与判断时：规模、利润池、格局、周期、政策、盈利、预期差、证伪 |
| references/insight-spine.md | 检索完成写正文前：七格表、三情景、子命题、T 信号 |
| references/market-models.md | 做任何测算/情景/杜邦/集中度时；用 market_math.py 前后 |
| references/report-blueprint.md | 写作与交付前（完整模式必读）：骨架、六批、各章写法、格式、免责声明、自检 |
| references/report-pipeline-guide.md | 运行脚本、看报错/退出码、修校验失败、样例自测时 |
| scripts/market_math.py | 可复核计算（--help 看全部子命令） |
| scripts/assemble_report.py / renumber_references.py / validate_report.py | 装配、引用重排与校验（--help） |
| assets/report-template.md | 起稿骨架（复制后删尽占位符/提示语） |
| assets/sample/ | 虚构样例六分片与已装配报告，可跑脚本自测；不得当作真实数据 |
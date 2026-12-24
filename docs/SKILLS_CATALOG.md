# 技能目录（自动生成）

> 本文件由 `python3 tooling/skills.py build` 从 `entry/src/main/resources/rawfile/skills/<id>/SKILL.md` 的 frontmatter 与资源清单生成，**不要手改**。
> 架构与编写规范见 [Skills v2 架构](architecture/skills.md)；新增/修改技能后运行 `check --strict` 与 `build`。

当前共 **47** 支技能、**386** 个随包资源，SKILL.md 正文合计 **457,684** 字符。

| 类别 | 数量 | 代表能力 |
| --- | ---: | --- |
| 办公文档（`office`） | 5 | Word 文档制作与编辑、公文写作与格式审查、PDF 处理与生成、PPT 制作与编辑、Excel 表格制作与编辑 |
| 数据与可视化（`data`） | 3 | 数据分析与经营复盘、数据分析报告（HTML）、科研图表与出版级可视化 |
| 研究与情报（`research`） | 6 | 深度研究与多源验证、实验设计与统计分析、行业深度研究、大模型评测与选型分析、问卷设计与用户研究、研究谱系演进图 |
| 学术（`academic`） | 7 | 学术论文写作与改写、学术论文 DOCX 排版与修复、论文速读与精读、审稿意见回复（Rebuttal）、学术论文评审、参考文献审计、学术立项书与基金申请 |
| 法律合规（`legal`） | 6 | 中国商事合同审查、劳动合同审查与生成、法律案例分析与企业法律意见书、营销素材合规审查、专利申请文件撰写、法律与专业文书翻译 |
| 内容与营销（`writing`） | 5 | 内容改写与多平台分发、去 AI 味与可读性改写、公众号长文写作（卡兹克风格）、首席营销策划官 · 营销方案、社媒内容创作与运营 |
| 设计与前端（`design`） | 3 | 品牌设计系统 DESIGN.md、单页 HTML 设计、SVG 矢量绘图（生图） |
| 商业与职场（`business`） | 4 | 商业计划书与商业测算、财务分析与估值建模、产品经理与产品决策、简历优化与面试准备 |
| 工程与 AI（`engineering`） | 7 | 代码诊断与修复、性能诊断与优化、提示词工程、代码评审（缺陷优先）、安全威胁评审（STRIDE）、SQL 诊断与最小修复、单元测试工程 |
| 元技能（`meta`） | 1 | 技能创作与评测 |

## 办公文档（office）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`docx`](../entry/src/main/resources/rawfile/skills/docx/SKILL.md) | Word 文档制作与编辑 | 制作/修改/美化 Word 文档(.docx)时加载：Office Studio v4，用 Python 文档 API（随包 guncat_office.docx）生成原生可编辑的高端 Word——主题排版、封面、目录域、分节页眉页脚、统计卡、三线表、图表、引语、提示框、图片题注、中文排版、近似预览与 QA。正式交付默认走此路径；write_docx/read_docx/edit_docx 仅为旧版 Doc JSON 基础工具。不用于党政公文（gongwen）或期刊/学位论文模板排版（journal-format）。 | 4 | 6712 |
| [`gongwen`](../entry/src/main/resources/rawfile/skills/gongwen/SKILL.md) | 公文写作与格式审查 | 当用户要起草、改写、润色、校核中文党政机关公文或事务文书（通知、请示、报告、函、纪要、方案、讲话稿等）， 或要求按 GB/T 9704-2012 审查版式、套用模板生成或转换规范 DOCX 时使用。覆盖文种与行文方向判断、 模板优先套写、版式规范、格式审查与 DOCX 生成；不用于学术论文、纯文学写作或仅做视觉设计的排版。 | 15（脚本 6） | 12052 |
| [`pdf`](../entry/src/main/resources/rawfile/skills/pdf/SKILL.md) | PDF 处理与生成 | 处理 PDF 时使用：读取/搜索/扫描件阅读、逐页提取校验，以及合并、拆分、抽取、旋转、水印、元数据、表单、Markdown 转 PDF。 读取优先内置解析与视觉；确定性加工用随包 pypdf/reportlab 脚本并校验；不用于绕过加密或伪造扫描件。 | 4（脚本 2） | 2891 |
| [`ppt`](../entry/src/main/resources/rawfile/skills/ppt/SKILL.md) | PPT 制作与编辑 | 制作/修改/美化演示文稿(.pptx)时加载：Office Studio v4，用 Python 场景图 API（随包 guncat_office）生成原生可编辑、电影感的高端 PPT，支持自由构图、矢量图表/图标、原生动画、Morph、自动播放与动态 GIF；含预览与 QA 流程。正式交付默认走此路径；write_pptx/read_ppt/edit_ppt 仅为旧版 Deck JSON 基础工具。 | 4 | 7807 |
| [`xlsx`](../entry/src/main/resources/rawfile/skills/xlsx/SKILL.md) | Excel 表格制作与编辑 | 制作/修改/美化 Excel 工作簿(.xlsx)时加载：Office Studio v4，用 Python 工作簿 API（随包 guncat_office.xlsx）生成原生可编辑、设计级 Excel——主题化标题/KPI 看板、原生图表、条件格式、数据验证、公式与缓存、财务模型、打印设置、近似预览与 QA。正式交付默认走此路径；write_xlsx/read_xlsx/edit_xlsx 仅为旧版 Workbook JSON 基础工具。 | 4 | 7182 |

## 数据与可视化（data）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`data-analysis`](../entry/src/main/resources/rawfile/skills/data-analysis/SKILL.md) | 数据分析与经营复盘 | 当用户要分析 Excel/CSV/业务数据、核对口径与数据质量、定位指标异动原因，或做漏斗/留存/实验/财务勾稽/投放复盘时使用。 覆盖确定性计算、证据门禁、可复核结论与交付对账；不用于仅做格式美化、图表美化或单纯生成 HTML 报告。 | 14（脚本 8） | 11634 |
| [`data-report`](../entry/src/main/resources/rawfile/skills/data-report/SKILL.md) | 数据分析报告（HTML） | 当用户明确要交付一份可离线打开的 HTML 数据分析报告（给老板/客户/团队看，含 KPI、内联 SVG 图表、洞察与数据表）时使用：输入 xlsx/xlsm/csv/tsv，先体检再做事实分析并渲染报告。 只需结论/经营复盘而不生成 HTML 报告时用 data-analysis；不用于编辑 Excel 本体、数据库 SQL 或 PDF/图片取数。 | 10（脚本 4） | 12714 |
| [`scientific-visualization`](../entry/src/main/resources/rawfile/skills/scientific-visualization/SKILL.md) | 科研图表与出版级可视化 | 当用户要用 Matplotlib 绘制论文、报告或投稿用的出版级科学图表，或需要选图型、多面板排版、误差与缺失数据表达、色板与色盲可访问性检查、期刊尺寸与导出规划、图像元数据校验时使用。 覆盖 PNG/PDF/SVG/TIFF 导出、中文标签与可复现 provenance；不用于交互式网页图表、Excel 业务看板或数据报告排版。 | 17（脚本 8） | 13535 |

## 研究与情报（research）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`deep-research`](../entry/src/main/resources/rawfile/skills/deep-research/SKILL.md) | 深度研究与多源验证 | 当用户要围绕某一主题做端到端深度调研、多源交叉验证与可溯源研究报告时使用。覆盖研究问题界定、调研大纲与字段定义、分项检索与子代理分批、证据分级、AI 内容过滤、反证与时效标注，交付 Markdown/Word/HTML 报告；不用于单次事实问答、纯行业基本面测算或单篇论文评审。 | 13（脚本 1） | 9193 |
| [`experiment-data-analysis`](../entry/src/main/resources/rawfile/skills/experiment-data-analysis/SKILL.md) | 实验设计与统计分析 | 当用户有社科/行为实验数据（CSV/XLSX）并要做信度、操纵检验、被试间/被试内/混合 ANOVA、简单效应、被调节的中介与 APA 风格结果报告时使用。覆盖设计诊断、变量映射、假设检查、numpy/scipy 复算与可复核的 JSON/Markdown 报告；不用于纯问卷测量模型、CFA/SEM、多层或交叉随机效应、质性研究或元分析。 | 9（脚本 1） | 12444 |
| [`industry-research`](../entry/src/main/resources/rawfile/skills/industry-research/SKILL.md) | 行业深度研究 | 当用户要求对某行业或赛道做中长期基本面深度研究，覆盖市场空间测算、产业链利润分配、竞争格局、政策与技术驱动、景气周期与商业化路径时使用。输出有判断主线、数据分级、引用纪律与可复核测算的报告；不用于个股、行情或单份财报解读。 | 21（脚本 5） | 10648 |
| [`llm-eval`](../entry/src/main/resources/rawfile/skills/llm-eval/SKILL.md) | 大模型评测与选型分析 | 对比/评估/选型大模型时加载——"XX相当于什么模型""XX与YY谁强""推荐哪个模型"、benchmark分数解读、模型推荐：信源分级（Tier 1-6）与引用前检查门、版本时间戳校验与跨版本比较禁令、代际确认与知识库对标约束、能力维度拆解（代码能力主权重）、对标类问题强制自检清单。 | 4 | 12326 |
| [`questionnaire`](../entry/src/main/resources/rawfile/skills/questionnaire/SKILL.md) | 问卷设计与用户研究 | 用户研究一站式助手，覆盖：①问卷设计（试填优化，交付 Markdown/Word）；②访谈提纲（题量、追问轮次/方向/触发条件）；③开放题原声打标（标签体系+批量标注）；④定量问卷分析（识别题型、清洗、关键发现/画像/原声引用）。触发词：设计问卷、满意度调研、NPS、访谈提纲、深访、开放题打标、VOC 分析、问卷分析。 | 4 | 3030 |
| [`research-lineage-map`](../entry/src/main/resources/rawfile/skills/research-lineage-map/SKILL.md) | 研究谱系演进图 | 当用户想梳理某个研究主题、技术路线、模型家族或论文脉络的演进历史，询问“X 是怎么一步步发展来的”“A 解决了前人的什么问题”“画一棵家族树/谱系图/发展路线图”时使用。产出带 Mermaid 演进图、关键节点明细表与阶段叙事的 Markdown；坚持“问题→解决”叙事、年份硬约束与联网核实，不用于单篇论文精读、开放主题综述代写或文献管理。 | 3（脚本 1） | 9779 |

## 学术（academic）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`academic-writing`](../entry/src/main/resources/rawfile/skills/academic-writing/SKILL.md) | 学术论文写作与改写 | 把综述/散文/笔记/报告/讲义/对话/博客等非论文文体改写为规范学术论文，或论文扩写/润色/重构时加载：源文体诊断、八项改写参数（论文类型/改写模式/扩充策略/学术深度/字数策略/引用格式/语言风格/输出粒度）、分文体改写策略与质量自检清单。 | 0 | 11344 |
| [`journal-format`](../entry/src/main/resources/rawfile/skills/journal-format/SKILL.md) | 学术论文 DOCX 排版与修复 | 当用户要求把学术论文、学位论文或会议论文的 .docx 按期刊模板、作者指南或明确格式规则排版修复时使用。 直接编辑 OpenXML 包，保留正文、公式、图片、OLE、表格与关系，输出新 DOCX 并做结构 QA； 不用于写作、润色、翻译、降重、补引用、内容改写，也不做无依据的视觉仿排。 | 10（脚本 4） | 12839 |
| [`paper-reader`](../entry/src/main/resources/rawfile/skills/paper-reader/SKILL.md) | 论文速读与精读 | 当用户要精读或速读论文（PDF、DOCX、粘贴文本或 arXiv 链接），想抓核心贡献、追问方法/实验细节、核对“第几页提到 X”、把论文与自己研究方向关联，或对比 2–10 篇论文时使用。三档深度（裸读/引导/精读）+ 页码级 Provenance 防幻觉 + 结构化 HTML/Markdown 报告；不做论文检索、翻译、扫描件 OCR、代写或文献管理。 | 16（脚本 5） | 15966 |
| [`paper-rebuttal`](../entry/src/main/resources/rawfile/skills/paper-rebuttal/SKILL.md) | 审稿意见回复（Rebuttal） | 以论文作者身份完成审稿 rebuttal 全流程：读取审稿意见与 PDF/LaTeX/DOCX/Markdown 论文，按 A/B/C/D 判定处置，实际修改论文源文件并维护可追溯修改日志，产出 point-by-point 的 rebuttal 或 response letter。适用于会议 rebuttal、期刊 major/minor revision、response to reviewers；不用于伪造审稿意见或代写论文。 | 4（脚本 1） | 11261 |
| [`paper-reviewer`](../entry/src/main/resources/rawfile/skills/paper-reviewer/SKILL.md) | 学术论文评审 | 以领域专家视角系统评审学术论文：自动识别学科与贡献类型，从新颖性、严谨性、清晰度、影响力、可复现性五维度做证据化审查，输出 OpenReview 风格的 Summary、Strengths、Weaknesses、Questions、Score 与 Confidence。适用于审稿、投稿前自查与模拟评审；不用于论文代写、润色或单纯摘要。 | 3（脚本 1） | 10304 |
| [`reference-audit`](../entry/src/main/resources/rawfile/skills/reference-audit/SKILL.md) | 参考文献审计 | 系统审计论文、学位论文或参考文献清单的引用质量：离线解析 BibTeX/JSON/JSONL 校验题录、DOI、字段完整性与重复冲突，联网核验文献身份与版本，再检查文内—文后对应、引用角色与主张支持度，输出可操作的引用审计报告。适用于投稿前自查、错引/过度推断/二手转引排查；不用于论文代写、综述撰写或单纯润色。 | 6（脚本 1） | 11119 |
| [`research-proposal`](../entry/src/main/resources/rawfile/skills/research-proposal/SKILL.md) | 学术立项书与基金申请 | 用于国自然、国社科等基金申请、开题报告、博士后/人才计划、研究计划书等学术提案的撰写、审查和优化；当用户需要基于已有研究成果形成立项书、区分事实与 AI 建议、检查任务书一致性、补强论证逻辑时使用。 | 7 | 5833 |

## 法律合规（legal）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`contract-review`](../entry/src/main/resources/rawfile/skills/contract-review/SKILL.md) | 中国商事合同审查 | 当用户要求审查、审核或修改一份中国商事合同（采购、服务、租赁、开发、授权、合作等）时使用。 覆盖 docx/pdf 合同解析、条款切分、金额/期限/引用/主体核验、分方向风险识别、原文定位、修改建议与谈判优先级，并输出 Markdown/Word 审查报告与可选批注版；不替代执业律师正式法律意见。 | 5（脚本 2） | 9461 |
| [`labor-contract`](../entry/src/main/resources/rawfile/skills/labor-contract/SKILL.md) | 劳动合同审查与生成 | 当用户需要审查或修订中国大陆劳动合同（风险识别、条款定位、批注/报告、谈判边界），或起草固定期限、无固定期限、以完成一定工作任务为期限的劳动合同及岗位强化版 DOCX 时使用。 合并“审查”与“生成”两个工作流，脚本产出 Word/Markdown/批注版/合同 DOCX；不适用于劳务、实习、外包协议或正式法律意见。 | 6（脚本 3） | 11927 |
| [`law`](../entry/src/main/resources/rawfile/skills/law/SKILL.md) | 法律案例分析与企业法律意见书 | 分析企业法律案例/纠纷并输出结构化法律意见书时加载，尤其国企国资监管、股权转让、合同纠纷、合规与责任认定：合同解释五法、法理分析工具箱、六条深度推理链、法律时效性铁律与法律意见书模板。 | 1 | 13426 |
| [`marketing-material-review`](../entry/src/main/resources/rawfile/skills/marketing-material-review/SKILL.md) | 营销素材合规审查 | 营销素材审核。当用户上传待审核的广告宣传语、营销海报、社交媒体推广文案、直播话术等营销素材时，从虚假宣传、夸大宣传、绝对化用语、比较广告、引证数据真实准确性、价格违规、有奖营销、知识产权、风险行业违规宣传（如金融、医疗、三品一械、教育等特殊监管行业）、数据对外披露、不当承诺或表达等维度开展全面审查与风险扫描，对违规点归类、逐条分析判断并直接给出修改建议。当用户提到"营销素材审核""广告文案合规审查""宣传语合规""看看这段宣传/文案有没有问题""海报/直播话术审核""广告法审查""促销价格合规""有奖活动规则审查"，或直接粘贴/上传营销宣传内容要求把关时，请优先使用本技能。 | 0 | 5848 |
| [`patent-drafting`](../entry/src/main/resources/rawfile/skills/patent-drafting/SKILL.md) | 专利申请文件撰写 | 当用户基于技术交底书撰写或修改中国发明、实用新型专利申请文件（权利要求书、说明书、摘要），或只审查已有权利要求时使用。 覆盖交底审计、必要特征判定、有据上位化、撰写红线、类型规则与 DOCX 编译；不用于纯检索、FTO/侵权分析、无效宣告或 OA 答复。 | 5（脚本 1） | 6664 |
| [`translation`](../entry/src/main/resources/rawfile/skills/translation/SKILL.md) | 法律与专业文书翻译 | 将中文法律文书翻译为英文或中英双语，执行术语审校与一致性检查，生成双语对照Word。触发：翻译法律文书、审校法律英译、起草英文版、制作双语Word、统一术语。不触发：纯中文文书起草、非法律文本翻译、英文合同起草（无中文原文）。 | 5 | 5824 |

## 内容与营销（writing）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`content-rewriter`](../entry/src/main/resources/rawfile/skills/content-rewriter/SKILL.md) | 内容改写与多平台分发 | 对已有母稿或素材做改写、扩写、缩写、风格迁移，或把同一份内容一次改写成公众号、小红书、微博、短视频、知乎等平台版本（一稿多发）。 用户说“换一种说法/扩写/压缩到 N 字/改成 XX 风格/一稿多发/多平台分发/跨平台改写/把这篇改成小红书版”时使用； 若只是去 AI 味/可读性润色而不改长度或平台，优先 humanizer。不用于无素材从零创作、翻译、纯排版、论文代写或实际发布排期。 | 11（脚本 2） | 11292 |
| [`humanizer`](../entry/src/main/resources/rawfile/skills/humanizer/SKILL.md) | 去 AI 味与可读性改写 | 当用户说某段中英文文本“AI 味太重”“太像机器写的”，需要去 AI 痕迹、拟人化改写或可读性编辑， 或只想检测风险模式时使用。覆盖内容、语言、风格、结构与中文特有套路，改写套话和机械节奏， 保留事实、数字、术语与原意；若需求是扩写/缩写、换风格或跨平台适配，用 content-rewriter。不用于翻译、纯语法纠错或从零创作。 | 4（脚本 1） | 7071 |
| [`khazix-writer`](../entry/src/main/resources/rawfile/skills/khazix-writer/SKILL.md) | 公众号长文写作（卡兹克风格） | 以“数字生命卡兹克”的长文方法论与文风写公众号级深度文章：选题 HKR 质检、调查实验/产品体验/现象解读/工具分享/方法论五类原型， 口语化节奏、扣主线、文化升维与四层自检。用户要按卡兹克风格写长文、写稿、续写或拿素材出稿时使用； 不用于小红书短帖、纯标题摘要，也不替用户编造亲历和情绪。 | 6（脚本 2） | 11582 |
| [`marketing-plan`](../entry/src/main/resources/rawfile/skills/marketing-plan/SKILL.md) | 首席营销策划官 · 营销方案 | 首席营销策划官：把模糊的业务诉求转成可执行的营销策划方案，覆盖品牌认知、新品上市、内容种草、活动战役、增长转化、客户经营、渠道动销与整合营销。 用户要“营销方案/活动策划/新品上市方案/推广计划/整合营销/预算分配与效果预估”时使用；不用于单条文案、海报、Slogan、口播稿或营销素材合规审查。 | 6（脚本 1） | 9926 |
| [`social-content`](../entry/src/main/resources/rawfile/skills/social-content/SKILL.md) | 社媒内容创作与运营 | 中文社媒内容创作与运营：从选题、品牌目标或零散素材出发，按平台创作可直接发布的小红书笔记、公众号文章、抖音/视频号口播、微博与B站文案，支持母稿多平台适配、钩子与标题、CTA、内容日历排期和互动诊断。 用户说“写一条小红书/公众号/抖音/微博内容、做一周内容排期、内容没互动怎么优化”时使用；已有成稿的改写润色或一稿多发找 content-rewriter；整体营销方案与预算投放找 marketing-plan。 | 6（脚本 1） | 9804 |

## 设计与前端（design）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`design-system`](../entry/src/main/resources/rawfile/skills/design-system/SKILL.md) | 品牌设计系统 DESIGN.md | 当用户要用某个品牌气质设计界面、需要生成或应用 DESIGN.md 设计规范、挑选或组合设计系统，或要从 68 个品牌参考中提取色彩、字体、间距、圆角、阴影与动效规则时使用。覆盖品牌检索、规范骨架生成、对比度校验与 HTML 落地；不照抄品牌 Logo、专有字体或整站素材，不安装外部依赖。 | 71（脚本 1） | 15630 |
| [`html`](../entry/src/main/resources/rawfile/skills/html/SKILL.md) | 单页 HTML 设计 | 当用户要设计制作可直接在浏览器打开的单文件 HTML 页面、高端落地页、数据看板、信息图、交互原型或轻量网页工具时使用。覆盖视觉方向与信息架构、手写 HTML/CSS/JS、离线静态自检与浏览器验收清单；不处理前后端工程、数据库、账号系统、部署发布，也不假装能做浏览器截图验收。 | 9（脚本 2） | 10591 |
| [`svg`](../entry/src/main/resources/rawfile/skills/svg/SKILL.md) | SVG 矢量绘图（生图） | 需要生成图片时加载——图标、徽标、示意图、流程图、架构图、信息图、插画、装饰图形，或任务要求"画图/生图/出图/配图"而工作区没有现成素材。加载后使用 SVG 绘制规范、预览迭代工作流与可直接套用的配方。 | 3 | 8302 |

## 商业与职场（business）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`business-plan`](../entry/src/main/resources/rawfile/skills/business-plan/SKILL.md) | 商业计划书与商业测算 | 当用户要为创业项目、新业务或融资/立项准备商业计划书（BP）、梳理商业模式与市场测算、编制 3 年财务预测与融资需求、更新 BP 章节或做路演前自检时使用。 覆盖证据分级、自上而下与自下而上 TAM/SAM/SOM、竞品矩阵、单位经济、营收/成本/现金流/融资缺口/敏感性复算与 Markdown/Word 交付；不用于上市公司财报分析、DCF/可比估值或纯市场调研。 | 7（脚本 1） | 10899 |
| [`financial-analysis`](../entry/src/main/resources/rawfile/skills/financial-analysis/SKILL.md) | 财务分析与估值建模 | 当用户要分析上市公司财报、年报/季报/招股书财务数据，或做财务比率、三表勾稽、现金流质量诊断、DCF/反向DCF/敏感性、可比估值与专业财报报告时使用。覆盖本地 PDF/Excel/文本或公开披露取数与脚本复算、图表、HTML/Markdown 报告；不用于行情盯盘、自动交易或仅解释术语。 | 22（脚本 5） | 11210 |
| [`product-manager`](../entry/src/main/resources/rawfile/skills/product-manager/SKILL.md) | 产品经理与产品决策 | 当用户要把产品想法、用户反馈、研究数据、已有方案或需求转化为有依据的产品判断、MVP、优先级、Roadmap、PRD、用户故事与验收标准、实验设计、方案评审或上线复盘时使用。 覆盖需求取舍、市场规模与竞品判断、RICE/加权排序、实验样本量与显著性复算及交付检查；不用于纯转写、翻译、排版或已定规格的纯技术实现。 | 9（脚本 2） | 12180 |
| [`resume-helper`](../entry/src/main/resources/rawfile/skills/resume-helper/SKILL.md) | 简历优化与面试准备 | 当用户要撰写、优化、排版中文或中英简历，或根据简历做面试准备、模拟面试时使用。覆盖 STAR 量化改写、 岗位关键词匹配、ATS 友好单栏结构与 Word 导出、弱经历处理、模拟题与行为面追问；不编造经历， 不用于求职信、薪资谈判或公司调研。 | 7（脚本 2） | 9786 |

## 工程与 AI（engineering）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`debugging`](../entry/src/main/resources/rawfile/skills/debugging/SKILL.md) | 代码诊断与修复 | 当已有代码出现报错、崩溃、错误结果、测试或构建失败、回归、环境差异或间歇故障，需要定位根因并在获授权时最小修复时使用。 流程为可复现→最小化→假设与证据→根因→最小补丁→回归验证；不用于新增需求、纯代码审查、无故障重构或没有故障证据的性能优化。 | 2 | 4618 |
| [`performance-engineering`](../entry/src/main/resources/rawfile/skills/performance-engineering/SKILL.md) | 性能诊断与优化 | 当用户要解释或优化可测量的性能指标（延迟、吞吐、CPU、内存、I/O、启动、扩展性），或要建立可重复基线、profile、压测与回归守卫时使用。流程为冻结 workload→基线→定位机制→单变量改动→复测→回归报告；不用于无指标的功能调试或纯代码评审。 | 6（脚本 1） | 10392 |
| [`prompt-engineering`](../entry/src/main/resources/rawfile/skills/prompt-engineering/SKILL.md) | 提示词工程 | 当用户要设计、重写、优化或诊断系统提示词、Agent 指令、工具描述、工作流提示、结构化输出约束或提示词评测集时使用。 覆盖清晰表达、上下文与示例、工具协议、防提示注入、评测迭代与有界改写；不用于打包技能目录（用 skill-creator）或普通文案润色。 | 6（脚本 1） | 7553 |
| [`review-agent`](../entry/src/main/resources/rawfile/skills/review-agent/SKILL.md) | 代码评审（缺陷优先） | 当用户或上游代理要求对某个代码变更做只读代码评审（未提交改动、分支/commit diff、PR 范围）时使用。 缺陷优先、证据闭合，只报本次变更新引入或放大的可执行问题，输出 P0–P3 发现与不确定项；不修改代码、不修复、不代替实现。 | 2 | 4990 |
| [`security-review`](../entry/src/main/resources/rawfile/skills/security-review/SKILL.md) | 安全威胁评审（STRIDE） | 当用户提供需求文档、技术设计、接口说明或架构方案，要求做安全评审、威胁建模（STRIDE/STR）、设计安全审查或隐私合规检查时使用。 从资产与信任边界出发做设计级威胁评审，输出带证据、风险定级、控制评估与可执行整改的结构化报告；不用于代码漏洞扫描、渗透测试、实际攻击或告警研判。 | 5（脚本 1） | 12389 |
| [`sql-diagnose`](../entry/src/main/resources/rawfile/skills/sql-diagnose/SKILL.md) | SQL 诊断与最小修复 | 当已有 SQL、执行日志、表结构/DDL 或模型文档出现方言/语法报错、字段映射、业务粒度（join 放大、去重、时间窗、单位、过滤）或性能问题时使用。 从第一处错误与执行环境出发，做最小复现→元数据核对→粒度检查→最小修复→只读验证；不用于无上下文的从零建模，不直接执行生产写操作或记录敏感数据。 | 2 | 6997 |
| [`test-engineering`](../entry/src/main/resources/rawfile/skills/test-engineering/SKILL.md) | 单元测试工程 | 当用户要为指定代码编写、补充或修复单元测试、做 TDD、为缺陷补回归测试或提升覆盖率时使用。流程为读代码与既有约定→定契约与反例→探针取证→扩展→实跑交付；不用于端到端/压力测试、只读代码评审或单纯定位已有故障。 | 5 | 9882 |

## 元技能（meta）

| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |
| --- | --- | --- | ---: | ---: |
| [`skill-creator`](../entry/src/main/resources/rawfile/skills/skill-creator/SKILL.md) | 技能创作与评测 | 当用户要新建、改造、精简或评测 Guncat 技能（SKILL.md、references、scripts、frontmatter、触发描述、评测集）时使用。 覆盖从需求澄清、初始化、写作、脚本实测到校验与迭代的完整闭环；不用于只写普通提示词、业务文档或应用代码。 | 3（脚本 2） | 8827 |

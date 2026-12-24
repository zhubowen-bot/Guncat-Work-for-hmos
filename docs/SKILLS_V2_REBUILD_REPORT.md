# Skills v2 重建报告（2026-12-24）

> 参考库：`doubao-workbuddy-qwenwork-skills-12.23`（外部参考库，非仓库内路径；本机扫描）
> 目标仓库：Guncat Work for HarmonyOS（`entry/src/main/resources/rawfile/skills/` + Agent Loop 工具面）
> 架构与编写规范：[docs/architecture/skills.md](architecture/skills.md)；逐技能目录：[docs/SKILLS_CATALOG.md](SKILLS_CATALOG.md)

## 1. 结论摘要

- 旧 32 支技能 + 5 个主路由入口、手写 1029 行 `WorkSkillService.registry()`、`ROUTE_INDEX.md`/`ROUTING.md` 与"命中即加载/未加载即违规"口号全部退役。
- 新体系为**平铺的 Agent Skills v2**：`SKILL.md` frontmatter 单一事实源 → `tooling/skills.py build` 生成 `SkillCatalog.ts`；共 **47 支技能**、**386 个随包资源**、SKILL.md 正文合计约 **457,684 字符**。
- 新增 `extract_skill_assets` 工具与 `.skills/<id>/` 资源释放机制，使技能自带的 Python 脚本、模板、样例可以被模型直接运行/引用，而不再停留于"纯文本指南"。
- 技能加载预算按 1M 上下文调整：`load_skill` 单文件 32,000 字符、结果 36,000 字符；其它工具仍保持 12,000 字符上限与 spill。
- 所有新/改技能通过 `tooling/skills.py check --strict`、`build --check`、`test/skills-harness/*_test.py` 与 `test/guncat-harness`（含 `SkillCatalog` 与 rawfile 目录一一对应断言）；服务层 `tsc`、文档坏链检查与 HAP 构建记录见 §7。
- 工作环境：设备内原生 CPython 3.12（numpy/pandas/scipy/matplotlib/Pillow/lxml/openpyxl/python-docx/python-pptx/XlsxWriter/reportlab/pypdf/sympy/requests/PyYAML 等）+ shell（mksh/toybox/git/node）；无 pip 安装、无浏览器、无 GUI、无 LibreOffice/ffmpeg、无平台 MCP/登录态。

## 2. 参考库扫描与选型

扫描 `*/skills/` 共 **629** 个含 `SKILL.md` 的目录（Doubao 315、WorkBuddy 28、QwenWork 186、ChatGPT 7、XiaoyiWork 93；其中含嵌套子技能）。另外查看了 ChatGPT plugins（43 个）与 WorkBuddy experts/connectors 等连接器；这些多数依赖云端/桌面/平台账号，不作为技能移植。

选型标准（按优先级）：

1. **可离线/本机完成**：不依赖飞书/Lark、钉钉 `dws`、豆包云文档、浏览器登录、广告平台 MCP、第三方 SaaS 凭据、生图/视频模型。此类技能的界面绑定部分删除，保留的纯方法/规则按本环境重写。
2. **专业价值 > 通用常识**：只保留含领域硬规则、评分锚点、可复算公式、合规边界、复杂流程、输出契约的内容；泛泛的"怎么写得更清楚/怎么分析"交给模型判断，不占技能目录。
3. **可执行优先**：确定性步骤尽量有 Python 脚本/模板/校验器，且能用随包库运行、可离线测试。脚本不是装饰——每支带脚本技能的 `scripts/` 都纳入 `test/skills-harness`。
4. **新版本优先、去重**：同一主题多个平台有重叠时，取最新、结构最完整者为主，吸收其它来源的长处，合并成一支；旧版空泛/分片/缺执行层的内容不保留原文搬运。

未移植的典型类别：Lark/DingTalk 全系列连接器（约 70+）、抖音/本地生活/TikTok 广告投放与商家后台、医疗/法律在线数据库与检索账号类、股票实时行情/交易/量化数据 API、图片/视频生成与剪辑、浏览器自动化与桌面宠物、特定企业内部工作台/知识库、各类平台发布器。它们不是"不会写"，而是本环境（无凭据/无对应平台/无 GUI/无外网业务 API）无法可靠完成；硬塞进技能只会制造空头承诺。

## 3. 旧 32 支技能处置

| 旧技能 | 处置 | 说明 |
| --- | --- | --- |
| `docx` `xlsx` `ppt` `svg` | **保留并接入 v2** | Office Studio v4 已在近期完成设计与实测，本轮只补 frontmatter/资源清单，不改正文契约；`svg` 归入 design。 |
| `data` | **删除** | `transform_file` DSL 是旧环境产物；由 `data-analysis`/`data-report` + pandas/run_python 取代。 |
| `research` / `sift` | **合并重写为 `deep-research`** | 保留多轮验证、信源分级、AI 内容过滤、时效与反证；接入 outline JSON 校验脚本与 WorkBuddy 最新分阶段协议。 |
| `paper-close-reading` | **删除，替换为 `paper-reader`** | 采用 WorkBuddy 最新 `paper-quick-reader`：三档深度、页码级 Provenance、多篇对比，配套 parse/verify/render 脚本。 |
| `paper` | **重命名为 `academic-writing`** | 保留原"转换专家-论文"与 V2 学术写作规范，补元数据与资源登记。 |
| `paper-reviewer` `paper-rebuttal` `reference-audit` | **重写** | 采用最新 WorkBuddy 评审/rebuttal；reference-audit 吸收 `reference-curation` 的离线校验脚本与 `doubao-reference-audit` 的审计规则。 |
| `journal-format` | **重写** | 旧版只有 5 段超长拆分与空执行层；改为最新 Doubao 的 OOXML 格式引擎/规则/QA 工作流，去掉 LibreOffice 渲染硬依赖并标注边界。 |
| `industry-analysis` | **删除，替换为 `industry-research`** | 最新 Doubao 行业分析 + QwenWork 行业研究：判断主线、市场空间、产业链/竞争/景气/商业化；移植报告装配/引用编号/校验脚本。 |
| `research-proposal` `questionnaire` `llm-eval` | **保留并维护** | 专业壁垒高；补元数据、清理旧工具名/平台残留；`llm-eval` 超长正文拆到 references（Step 2 检索、Step 4B 输出契约）。 |
| `law` `translation` `marketing-material-review` | **保留并维护** | 法律分析、法律/医学翻译、广告合规专业性强；补 v2 元数据，删除旧 `search_web` 等口径，保留领域硬规则。 |
| `patent-drafting` | **重写** | 采用最新 Doubao：三阶段判据/红线 + `patent_build.py` 生成 DOCX，补完整参考与测试。 |
| `contract-review`（新增）`labor-contract`（新增） | **新增** | 吸收 QwenWork 合同/劳动审查与生成脚本 + Doubao 审查方法论；覆盖中国商事合同、劳动合同审查与生成。 |
| `humanizer` `khazix-writer` | **重写** | 以最新 WorkBuddy 为主，humanizer 合并 QwenWork 中文去 AI 味模式；khazix 保留风格方法论与示例，适配本地交付。 |
| `content-rewrite` | **删除，替换为 `content-rewriter`** | 合并 QwenWork 改写/扩写/缩写/风格迁移与旧多平台分发 playbooks，减少重复。 |
| `newmedia-writing` | **删除，替换为 `social-content`** | 以最新社媒内容方法 + 平台 playbooks/钩子/日历/优化指南重构；不再绑定钉钉文档写入。 |
| `marketing-plan` | **重写** | 以最新 Doubao 首席营销策划官 + QwenWork 营销方法论，去掉飞书默认交付与生图依赖。 |
| `html` | **重写** | 最新 Doubao html + QwenWork page-crafter + 旧版视觉参考；改为无浏览器/无外链的自包含页面 + 静态校验脚本。 |
| `prompt-engineering` `review-agent` | **重写** | 合并最新 WorkBuddy prompt-engineering-expert / ChatGPT review-agent 与 Doubao 缺陷证据规则；prompt-engineering 附 `prompt_lint.py`。 |
| `sentiment-tracker` | **删除** | 依赖多平台实时搜索/登录态，本环境无法稳定复现；其信源核验/溯源纪律并入 `deep-research`。 |

## 4. 新增 / 重构技能与来源

> 详细目录与触发语义见 [SKILLS_CATALOG.md](SKILLS_CATALOG.md)。下表按类别列出主要来源与关键重构；脚本/测试的具体验证见 §7。

| 技能 id | 类别 | 主要参考来源 | 关键交付与重构 |
| --- | --- | --- | --- |
| `data-analysis` | data | doubao-data-analysis + qwenwork/data-report | 口径核验、质量/时间窗口/证据审计、异动归因、漏斗/留存/实验、经营复盘；移植 8 个确定性脚本（analysis_toolkit、time_window_audit、evidence_audit、decision_guard、delivery_guard、final_advice_guard 等）。 |
| `data-report` | data | qwenwork/data-report | xlsx/csv 读取→分析→自包含 HTML 报告；移植 xlsx_reader/xlsx_analyze/html_report，离线打开，不依赖平台/浏览器自动化。 |
| `scientific-visualization` | data | doubao-scientific-visualization | 出版级 Matplotlib：图表选择、多面板、误差/缺失、色板可访问性、期刊导出与元数据校验；适配离线脚本与色板/mplstyle。 |
| `financial-analysis` | business | doubao-financial-report-analyzer + finance-model-builder | 财报提取、比率与现金流质量、图表、DCF/敏感性；移植/重写 extract/ratios/charts/dcf/render 脚本 + 样例。 |
| `experiment-data-analysis` | research | doubao-experiment-data-analysis | 组间/被试内/混合设计、假设与操纵检验、ANOVA/简单效应/中介；以 scipy/numpy 替代不可用依赖，输出 JSON/Markdown 报告。 |
| `pdf` | office | 旧 pdf + qwenwork/pdf + doubao/pdf 能力边界 | 重写为可执行 PDF 工具：pypdf 合并/拆分/抽取/旋转/水印/元数据/表单/文本/校验 + reportlab Markdown→PDF；读取仍用内置解析/视觉；明确无 OCR/无 LibreOffice 边界。 |
| `paper-reader` | academic | workbuddy/paper-quick-reader | 三档阅读、页码级 Provenance、多篇对比、HTML 报告；适配 pypdf/已有 PDF 工具，移植 parse/verify/render/calibrate 等脚本。 |
| `paper-reviewer` | academic | workbuddy/paper-reviewer | 领域专家评审、学科/贡献类型识别、评分锚点、OpenReview 输出；附评审自检脚本。 |
| `paper-rebuttal` | academic | workbuddy/paper-rebuttal | A/B/C/D 分类、修改日志、point-by-point 策略与模板；附 rebuttal tracker 脚本。 |
| `reference-audit` | academic | 旧 reference-audit + doubao/reference-curation + doubao-reference-audit | 题录/DOI/一致性离线校验 + 文内文后对应 + 主张支持度；脚本离线可跑，保留证据/不确定性边界。 |
| `contract-review` | legal | qwenwork/contract-review-cn + doubao-contract-reviewer 方法 | 解析 DOCX/PDF 合同、条款切分、风险分级、原文定位、修改建议/谈判优先级；脚本 + 样例端到端。 |
| `labor-contract` | legal | qwenwork/labor-contract-review + labor-contract-generator | 中国大陆劳动合同审查（风险/定位/报告）与生成（期限/岗位/竞业/服务期等）；模板 + DOCX 脚本。 |
| `patent-drafting` | legal | doubao-patent-drafting | 交底审计→权利要求→说明书→摘要三阶段；专利构建脚本生成 DOCX，保留 writing-style 与三阶段判据。 |
| `humanizer` | writing | workbuddy/humanizer + qwenwork/humanizer-zh + de-ai-writing-cn | 中英文 AI 痕迹模式库、检测→改写→自检；附启发式扫描脚本（不自动改写、不编造细节）。 |
| `khazix-writer` | writing | workbuddy/khazix-writer | 风格方法论/示例与写作流程；适配本地 Markdown/Word，附文风 lint 与文章转 DOCX 脚本。 |
| `content-rewriter` | writing | qwenwork/content-rewriter + 旧 content-rewrite | 改写/扩写/缩写/风格迁移 + 一稿多发；平台语法、事实/合规红线、分发包模板；附审计/打包脚本。 |
| `marketing-plan` | writing | doubao-marketing-plan + qwenwork/marketing-* | 首席营销策划官工作流：路由边界、方法论、热点、创意、预算/效果预估；交付 Markdown/Word，不强制飞书/生图。 |
| `social-content` | writing | qwenwork/social-content（参考）+ 平台方法 | 单条/多平台社媒内容、钩子、日历、互动优化；平台 playbooks/模板，交付本地文本，删除钉钉写入。 |
| `html` | design | doubao/html + qwenwork/page-crafter + 旧版 references | 单页自包含 HTML、高端落地页、看板/信息图/原型；静态校验/对比度脚本；无 Playwright/外链强依赖。 |
| `design-system` | design | qwenwork/design-md | 68 个品牌设计系统离线参考 + DESIGN.md 生成/检索/对比度校验脚本；选型→规范→落地页面。 |
| `deep-research` | research | workbuddy/deep-research + 旧 research/sift | 问题界定→outline JSON→分项研究→多源核验/溯源→报告；保留 outline 校验脚本与证据分级/反 AI 内容纪律。 |
| `industry-research` | research | doubao-industry-analysis + qwenwork/industry-research | 行业空间/产业链/竞争/周期/商业化；报告装配、引用编号、校验脚本；样例可复核。 |
| `skill-creator` | meta | chatgpt/skill-creator + doubao/skill-creator-for-work | 创建/迭代/评测 Agent Skills；本仓库规范脚本 init_skill/validate_skill + authoring-guide；无平台 openai.yaml。 |
| `prompt-engineering` | engineering | workbuddy/prompt-engineering-expert + 旧版 | 结构化提示词、工具/Agent 指令、防注入、评测与迭代；附 prompt_lint 静态体检；删重复文档。 |
| `review-agent` | engineering | chatgpt/review-agent + doubao-coding-review-code | 只读、缺陷优先评审：范围锁定、证据闭合、P0–P3、不确定项；附缺陷模式/证据协议 refs。 |
| `debugging` | engineering | doubao-coding-diagnose-and-fix-bugs + 性能/测试方法 | 基线→最小化→假设/证据→根因→最小补丁→回归；含何时不改、不掩盖错误、并发/缓存专项。 |
| `gongwen` | office | qwenwork/gongwenformat + official-document-writing | 党政公文起草/改写/审校 + GB/T 9704-2012 格式；移植 DOCX 模板/格式化/检查脚本与文种/体例参考。 |
| `product-manager` | business | doubao-product-manager | 产品判断、优先级/实验计算、PRD/路线图/评审；附 experiment_math / score_priorities 脚本。 |
| `business-plan` | business | qwenwork/business-plan | TAM/SAM/SOM、竞品矩阵、商业模式、财务预测与融资；本地文档交付，不依赖钉钉。 |
| `resume-helper` | business | qwenwork/resume-helper | 简历撰写/优化/排版/面试准备；内容 lint + 转 DOCX 脚本，保留 ATS/量化成果/面试准备方法。 |
| `test-engineering` | engineering | doubao-coding-develop-unit-tests | 单元测试/TDD/回归测试/覆盖率：公开行为断言、隔离与确定性、假绿反例、框架与覆盖率策略；与 debugging/review-agent 分工。 |
| `performance-engineering` | engineering | doubao-coding-optimize-performance | 指标基线与可重复 benchmark、profile/瓶颈机制、单变量优化、回归守卫；附 bench_stats 统计脚本。 |
| `security-review` | engineering | doubao-security-threat-review | 设计级 STRIDE 威胁评审：资产/信任边界/攻击路径/风险定级/整改与合规；附 risk_score 脚本；不含代码扫描/渗透。 |
| `sql-diagnose` | engineering | doubao-sql-diagnose-refine | 已有 SQL/DDL/日志的诊断与最小修复：方言、最小复现、粒度/join 基数、只读验证与敏感信息边界。 |

旧技能中 **保留但未大改**：`docx` `xlsx` `ppt` `svg`（Office Studio v4）、`law`、`translation`、`marketing-material-review`、`questionnaire`、`llm-eval`、`research-proposal`、`academic-writing`。它们均已补 v2 frontmatter、资源清单与过期工具名清理。

## 5. 删除的旧结构与内容

- `ROUTE_INDEX.md`、5 个主 Skill 路由入口（`research-intelligence` / `academic-publishing` / `content-writing` / `legal-ip` / `ai-tooling`）及其 `ROUTING.md`/子技能物理嵌套。
- 旧 `data/SKILL.md`（`transform_file` DSL 教学）；`transform_file` 与 `run_js` 仅保留工具兼容，不再作为技能主线。
- 旧 `research`、`sift`、`sentiment-tracker`、`paper-close-reading`、`content-rewrite`、`newmedia-writing`、`industry-analysis`、`journal-format` 旧分片等（替换见上表）。
- 技能目录内所有 `agents/openai.yaml`、`_meta.json`、`__MACOSX`、`CHANGELOG` 等平台/过程垃圾；`tooling/skills.py check` 会拦截缓存与未登记文件。

## 6. 框架/运行时改动

| 文件 | 改动 |
| --- | --- |
| `tooling/skills.py`（新） | frontmatter 校验、资源登记/垃圾/长度/过期工具名检查、`SkillCatalog.ts` 与 `docs/SKILLS_CATALOG.md` 生成；`check/build/list`。 |
| `entry/src/main/ets/common/SkillCatalog.ts`（生成） | 纯数据目录（Entry/File 类 + `SKILL_CATALOG`），Node harness 可直接导入；**不手改**。 |
| `entry/src/main/ets/service/WorkSkillService.ts` | 1029 行手写注册表 → 221 行目录驱动服务；新增 `extract()`、文本资源白名单、资源索引与错误提示；移除 `registry()`/`skillPath()`/主分支路由。 |
| `entry/src/main/ets/common/SkillDirectoryFormatter.ts` | 旧"技能铁律"与主/分支口号 → 按类别分组紧凑目录 + 按需加载/资源释放口径；`interactiveIndex` 只列 4 支 interactive 技能；`fullIndex/listText/triggerOnly` 适配 `SkillCatalogEntry`。 |
| `entry/src/main/ets/service/WorkFileService.ts` | 接入 `extract_skill_assets` 分发、互斥变更名单、`list_skills/load_skill` 新描述；旧工具描述保持兼容。 |
| `entry/src/main/ets/common/PromptBuilder.ts` | 工具目录与技能/方法论/工作流段同步 v2；移除"技能第一动作/命中即加载"式硬口号；说明技能预算例外；旧 `transform_file`/`run_js` 标为兼容。 |
| `entry/src/main/ets/common/Constants.ts` + `ChatViewModel.ets` | 技能预算与通用结果解耦：`WORK_SKILL_MAX_CHARS=32000`、`WORK_SKILL_RESULT_MAX_CHARS=36000`；`SkillRuntime.resultLimit` 统一供主循环与子代理使用（仅 `load_skill` 放行）。 |
| `test/guncat-harness` | setup/check-setup 移植 `SkillCatalog`；formatter 断言改为 v2 语义；工具面 48→49、交互保持 27；新增 `SkillCatalog` 与 rawfile 目录/资源/长度/旧路由清理一致性断言。 |
| `.github/workflows/ci.yml` + `tools/build-check.ps1` | 安装 PyYAML（CI）/执行 `skills.py check --strict` + `build --check`；CI 追加技能脚本回归测试。 |
| `docs/architecture/skills.md`（新） | Skills v2 架构、frontmatter/预算/脚本/安全/扩展流程单一事实源；work-mode/interactive/office-studio/project-structure/features/README 同步。 |

## 7. 验证记录

> 以下为本次实际执行结果（环境：Windows 主机 Python 3.13 + Node 25 + DevEco Studio；设备侧仅编译/静态与主机脚本验证，真机项单列）。

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 技能目录严格校验 | `python3 tooling/skills.py check --strict` | **47 技能 / 386 资源 / 457,684 字符；错误 0 / 警告 0** |
| 目录生成物同步 | `python3 tooling/skills.py build --check` | 通过（`SkillCatalog.ts`、`docs/SKILLS_CATALOG.md` 均为最新；47 条） |
| 文档坏链 | `python3 tooling/docs-check.py --strict` | 通过（65 个 Markdown；全部相对链接有效，最终运行 322 条） |
| Node 纯逻辑单测（SkillCatalog/SkillRuntime/ToolCatalog/工具面） | `cd test/guncat-harness && node setup.mjs && node test-core.mjs` | **passed=974 failed=0**（含 10 条新增：SkillRuntime 白名单/二进制/预算/安全释放路径、ToolCatalog 49 项与工具名单一致） |
| 服务层类型检查 | `node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json` | 通过（无错误；覆盖 WorkSkillService/SubagentService/ChatViewModel/PromptBuilder/SkillRuntime/ToolCatalog/SkillCatalog 等） |
| 技能脚本回归（18 个 `test/skills-harness/*_test.py`） | `PYTHONPATH=tooling/python/local-pkgs PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python -m unittest discover -s test/skills-harness -p '*_test.py'` | **Ran 575 tests in 217.258s — OK（0 skipped）**：Group A 212；Group B 136（含 scipy 分支实跑）；Group C 153；gongwen/resume 40；security/sql 32；`cli_help` 2。环境与 CI 对齐：主机已装 pandas/scipy，PYTHONPATH 提供本地 `guncat_office`/`guncat_fonts`；Word 集成与 scipy 对照均真实执行。缺 scipy 的纯内置回退此前也已验证（当时 1 skipped；修复测试自身多乘 2 的公式后 scipy/内置一致）。 |
| 本地 HAP 构建 | `NODE_PATH=<worktree>/node_modules powershell -ExecutionPolicy Bypass -File tools/build-check.ps1` | **BUILD SUCCESSFUL**（首轮 42.6s；修正过期工具文案后增量 20.8s；QA 修复后 27.5s；补交互提示后 17.9s；rebase 到最新 main（含 #125）后最终 **22s 923ms**，33 tasks；hvigor 真实编译/打包；含 docs-check、license-check、version-check、skills check、tsc）。产物在 worktree `entry/build/default/outputs/default/`（未入库）。 |
| 文档/生成物一致性 | `rg` 抽查 README/README_EN/features/architecture 的技能数 47、工具数 49、交互 27、预算 32000/36000 | 通过（历史文档 ITERATION_LOG/releases/旧报告保留历史数字并标注；旧移植/重组报告已加历史声明；README/EN 测试数更新为 974） |

### 7.1 独立 QA 审查与修复

另起只读 QA 子代理独立审查全部技能/脚本/运行时/文档并分组复跑测试；其结论在修复后不再阻塞。发现与处置：

| QA 项 | 问题 | 处置 |
| --- | --- | --- |
| P0：`market_math.py` 子命令 `--help` traceback | 3 条 argparse help 含未转义 `%` | 已转义；新增 `cli_help_test.py` 覆盖全部脚本顶层 `--help` + market_math 6 个子命令（通过） |
| P1：子代理 `load_skill` 仍按 12k 截断 | `SubagentService.capResult` 统一用通用上限；17 支技能正文/索引 >12k 会被腰斩 | 新增纯逻辑 `SkillRuntime.resultLimit(toolName)`（load_skill=36,000，其余=12,000），主循环 `ChatViewModel` 与 `SubagentService.capResult` 共用；harness 断言锁住 |
| P1：设置页工具目录缺新工具/计数 47≠49 | `ToolCatalog` 漏 `extract_skill_assets` 与既有 `select_artifacts` | 两项补齐（文档产出/技能组），`ToolCatalog` 49 项与实际工具名单在 harness 全量比对；ChatBubbleView 增加 icon/短名 |
| P1：交互模式导出与 Office Studio Python 路径冲突 | 交互模式无 `run_python/shell/extract_skill_assets`，docx/ppt/xlsx 正文却要求 Python 构建 | `PromptBuilder.interactivePrime()` 增加交互导出说明；docx/ppt/xlsx SKILL 顶部增加「交互模式提示」，明确交互模式只走 `write_*` 简化导出，Python/预览/QA 仅工作模式 |
| P1：强制加载口号仍在 Office/SVG 正文 | 「第一步必须 load_skill / 新消息重新加载 / 任何 write_svg 前先加载」 | 改为「尚未加载时先 load_skill；仅上下文压缩导致丢失时重新加载」；SVG description 去掉强制句 |
| P1：预算文档不一致 & 8 个品牌参考 >24k | 文档仍写 12k/24k/30k；最长品牌参考 29,849 字符会被截断 | 预算提升为 **32,000 / 36,000**（主循环/子代理统一，覆盖最长品牌参考），文档/CHANGELOG/README/features 全部同步；design-system 68 品牌保持完整 |
| P1：运行时缺可执行测试 | harness 只测 Catalog/Formatter，不测 load/extract 纯逻辑 | 抽 `common/SkillRuntime.ts` 纯逻辑并在 Node harness 覆盖 id/默认 SKILL/白名单/反斜杠/未登记/路径穿越/二进制/资源索引/预算/释放路径；ToolCatalog 名单一致性；提取 I/O（fileIo）仍只能真机抽测，见 §8 |
| P2：分类表/路由重叠/旧数字 | docs 分类与 catalog 不一致；data-report/humanizer/content-rewriter/docx 触发过宽；README 760→974；faq 48→27；business-plan 引用路径歧义；旧 `search_web` 前置注入 | 分类表按 catalog 修正（含 report 行）；收窄 data-report/humanizer/content-rewriter description 并补 docx 边界；修正 760→964、22 份 schema、docx studio-api 引用路径；移除已无用的 `LOAD_SKILL_SEARCH_NOTE`（所有新技能已无 search_web） |
| P2：子代理可调 extract_skill_assets | 子代理无 shell/run_python，解出脚本无法运行且会写主工作区根 | 从子代理工具面排除 `extract_skill_assets` |
| P1：CI 依赖/字体与本地前提不符（AI 审核指出 + CI 日志） | 新增 CI 步骤未装 pandas/scipy、未设 PYTHONPATH；scipy 分支在本机首次实跑暴露测试公式把双尾 p 多乘 2；首次 CI 实跑（commit ddeac59）因 ubuntu runner 无中文字体，`scientific-visualization` 中文图缺 Glyph、`pdf` 中文 PDF/水印变方块，skills-harness 3 failures | CI 安装补 `pandas scipy` 并为 skills-harness 设 `PYTHONPATH=tooling/python/local-pkgs`；修正 `finance_stats_test` 的 scipy 对照公式；CI 追加 `fonts-noto-cjk fonts-wqy-zenhei fonts-wqy-microhei`；`pdf_create/pdf_ops` 改为遍历候选取首个 reportlab 真正可嵌入的 TTF（Noto CJK 的 CFF/OTC 不可嵌入，Linux 上优先文泉驿 TTF，Windows/设备仍优先系统 TTF）。已在 WSL Ubuntu 实测 `pdf_create` 中文 PDF 与 `pdf_ops watermark` 成功并抽出“经营分析/这是测试，含中文”；CI 等价依赖下本地实跑 575 tests OK / 0 skipped；Linux CI 复跑见 PR 检查 |
| P1：pypdf 7.4 水印失败（CI 最后 1 个失败） | CI 使用 pypdf 7.4.2：`page.merge_page()` 在页面未归属 writer 时被移除/抛错，`pdf_ops.py watermark` 退出 1 | 改为 `w.add_page(page)` 后再 `w.pages[-1].merge_page(...)`；在 WSL Ubuntu 用 reportlab 5.2.0 + pypdf 7.4.2 实跑 `pdf_test.py` 3/3 通过；同时补上 `font_name='GuncatCJK'`，中文水印不再回退 Helvetica |
| P2：CodeQL 新增技能脚本告警 | 4 高 1 中：HTML 结束标签过滤、Mermaid 箭头/注释误报、khazix 字符范围、patent 嵌套量词 ReDoS、劳动合同明文写当事人信息（有意生成文档） | 修复 `html_report` 的 `</script\s*>`/style/svg；`validate_mermaid` 用 `-{2}>` 避免 HTML 注释误报；`khazix_lint` 去掉误成区间的裸 `-`；`patent_build` 改线性窗口匹配；`labor_generate` 的 `_meta.json` 改为只写非敏感结构字段（合同类型/岗位/试用期/竞业/工时/地区/发薪日/条款数）与策略卡，当事人、薪资、日期原文只进入合同 Markdown/DOCX 交付物；不再依赖无效的 `lgtm`/`codeql` 注释抑制；受影响 131 项测试与 legal 32 项重跑通过 |
| P2：extract 软链逃逸（未修） | `extract` 使用 `fileIo` 直接写工作区 `root/.skills/<id>/`，未做 realpath/软链校验 | 风险范围：仅 catalog 可信相对路径；工作区若有用户自建 symlink 且对 `.skills` 预置链接才可能越界。已在 §8 列为已知边界，后续可在设备侧引入 realpath 校验（API 兼容性未在真机确认前不贸然改） |

QA 最终复查：技能严格校验 0 错 0 警、docs-check、build --check、974 项 harness、575 项 Python 测试、tsc 全部通过；79 个脚本 py_compile 全部通过；全部脚本顶层 `--help` 退出 0（本轮 `cli_help_test.py` 已固化）。


环境与说明：Windows 主机（Python 3.13、Node 25、DevEco Studio API 26）；设备/真机未跑。技能脚本测试在主机临时目录生成输入，不联网；涉及 `guncat_office` 的 Word 集成测试在本机通过 `PYTHONPATH=tooling/python/local-pkgs` 运行（未在设备端跑）。`journal-format` 的 480KB OOXML 引擎与 `format_docx.py` 已在主机用合成 DOCX/模板端到端跑通；真实 Word/WPS 目检仍需用户完成。

## 8. 未验证项、边界与后续

- **真机未做交互式抽测**：`extract_skill_assets` 在 HarmonyOS 设备上的 `fileIo` 写入、脚本在设备 CPython 3.12（aarch64）上的运行表现未在本会话真机跑过；已通过 HAP 编译、服务层 tsc、主机侧脚本测试与代码审查覆盖静态/逻辑层。建议安装后优先抽测 `pdf`、`data-analysis`、`labor-contract` 的 `extract → --help → 样例 → 产物` 链路。
- **extract 软链边界（P2，已知未修）**：`extract_skill_assets` 直接向 `root/.skills/<id>/` 写入，未做 `realpath`/软链校验；只使用 catalog 中生成的可信相对路径，正常使用不会越界，但若用户/脚本在工作区预置 `.skills` 指向外部的软链，理论上可写到工作区外。后续可在真机确认 API 后引入 realpath 校验。
- **设备与主机库差异**：主机测试环境安装了 reportlab/pypdf 等；设备随包版本以 `site-packages.zip/extras.zip` 为准（pandas/scipy/matplotlib/reportlab/pypdf/... 已随包；无 statsmodels/seaborn/plotly/PyMuPDF/OCR 引擎）。依赖设备特有能力的脚本已做编译/静态核对并在各技能文档标注，不应把主机测试通过等同于设备端全部端到端通过。
- **无真实模型行为评测**：本环境未调用 LLM API；"模型是否更愿意加载/是否按技能执行"未做 A/B 量化。已通过触发语义、目录长度、强制口号移除、工具面/预算与脚本可执行性降低旧问题，但真实分布上的触发率/效果仍需上线后观察。
- **未移植的平台连接器/垂直数据服务**：见 §2；它们不是遗漏，而是本环境无凭据/无 GUI/无外网业务 API。未来若接入对应 MCP/服务，可按 v2 规范新增技能，不再需要改注册表代码。
- **旧 `run_js`/`transform_file`**：保留工具与代码兼容旧会话及交互模式，不再有技能主推；若后续确认无兼容需求，可另行下线（需同步交互模式白名单、提示词与文档）。
- **大文件体积**：`design-system` 含 68 品牌参考（约 1.1MB）、部分技能带大脚本/模板，rawfile/skills 总体约 10MB 量级；属端侧离线资产换专业能力的取舍，后续可按使用数据裁剪。
- **后续建议**：为高频技能补真实任务评测集与触发回归；将技能脚本的设备端抽测加入 `docs/guides/device-verification.md`；观察 `load_skill` 36k 上限对上下文成本的影响（当前 1M 窗口下可接受）。

# Skills v2：数据驱动的 Agent Skills 体系

> 面向维护者与技能作者。用户视角的能力说明见 [docs/features.md](../features.md)；逐技能目录与触发语义见 [docs/SKILLS_CATALOG.md](../SKILLS_CATALOG.md)（由 `tooling/skills.py build` 生成）。

## 1. 为什么重做

旧技能体系是"纯文本移植 + 手写巨型注册表"的过渡形态：

- `WorkSkillService.registry()` 是约 1000 行手写 TS，每个技能的 id/名称/描述/文件白名单都要在代码里再抄一遍；加一支技能要改三处（目录、`skillPath()` 映射、`registry()`），漏登记就静默不可用。
- 32 支技能里有 25 支被塞进 5 个"主 Skill"子目录，模型命中领域后要先读主路由再读分支；`ROUTE_INDEX.md`、`ROUTING.md`、主 Skill 本身都不产生任务价值，只增加两次 `load_skill` 和一道选错分支的风险。
- 提示词用"命中即加载、未加载即违规、第一步必须 load_skill"来压模型；在 1M 上下文、强工具调用能力的模型上，这只会诱导机械加载，不能提升判断质量。
- 许多技能来自更早版本：只把原文拆段搬过来，没有脚本/模板；有的引用已不存在的脚本（如 `journal-format` 的 `render_docx.py`）；有的还写着飞书/Lark/钉钉/平台 MCP；`pdf` 只会读、不会合并/拆分/生成；`data` 整篇在教只在本项目存在的 `transform_file` 受限 DSL。
- 同时本机已经具备原生 CPython 3.12（numpy/pandas/scipy/matplotlib/Pillow/lxml/openpyxl/python-docx/python-pptx/XlsxWriter/reportlab/pypdf/requests/PyYAML/...）、shell（mksh + toybox + git + node）和 `run_python`，足以把"专业方法论"升级为"方法论 + 可执行脚本 + 模板 + 验收"。

v2 因此把框架整个拆开重来：**标准 Agent Skills 平铺目录 + frontmatter 单一事实源 + 构建期生成目录 + 按需加载正文 + 资源释放执行 + 1M 上下文预算 + 以专业价值为唯一保留标准**。

## 2. 设计原则

1. **扁平、可发现**：`rawfile/skills/<id>/SKILL.md` 是唯一入口；不再有主 Skill/分支两层路由、`ROUTE_INDEX.md`、`ROUTING.md`。一支技能一个目录、一个 id。
2. **元数据单一事实源**：id、触发语义、类别、是否进入交互模式、资源清单都写在 `SKILL.md` frontmatter 里。`SkillCatalog.ts` 是生成物，不手改；`WorkSkillService` 只负责消费目录。
3. **渐进披露、按需加载**：系统提示词只放按类别分组的紧凑目录（每支一行）；正文（4k–16k 字符）与 references 按需 `load_skill`。不强制"命中即加载"，让模型基于任务判断；但涉及专业流程/脚本时，技能里的硬约束与验收必须执行。
4. **能执行就不只写字**：确定性、易出错、重复性的环节给 Python 脚本/模板（数据分析、图表、PDF、合同解析、报告渲染、引用校验、技能校验…）；方法论负责判断与取舍，脚本负责计算与结构校验。
5. **专业深度优先，拒绝水篇幅**：保留评分锚点、领域规则、可复算公式、检查表、输出契约；删掉通用常识和平台绑定。纯文本技能只有在领域专业性足够强、且模型难以自行稳定复现时才保留。
6. **安全、可移植**：标准 `name`/`description` + `metadata` 符合 Agent Skills 约定；`load_skill` 只读白名单；脚本/资产不自动执行，先显式 `extract_skill_assets` 释放到工作区；不依赖外网服务、平台 MCP、pip 安装、浏览器、LibreOffice、ffmpeg。

## 3. 目录与 frontmatter

```text
entry/src/main/resources/rawfile/skills/
├── docx/                          # 一支技能 = 一个顶层目录
│   ├── SKILL.md                   # 唯一入口：frontmatter + 专家工作手册
│   └── reference/*.md             # 按主题拆分的深度参考
├── data-analysis/
│   ├── SKILL.md
│   ├── references/*.md
│   ├── scripts/*.py               # 随包脚本，extract 后可运行
│   └── assets/*                   # 模板、样例、样式、字体等
├── paper-reader/ ...
└── …
```

`SKILL.md` 最小 frontmatter：

```yaml
---
name: data-analysis
description: >-
  当用户要分析 Excel/CSV/业务数据、核对口径、找异常/归因、做漏斗/留存/实验或经营复盘时使用。
  覆盖数据质量审计、指标计算、可复核结论与可交付报表；不用于仅做格式美化。
metadata:
  guncat:
    title: 数据分析与经营复盘
    category: data
    interactive: false
    resources:
      references/analysis-methods.md: 口径、异常归因、漏斗/留存/实验与经营复盘方法
      scripts/analysis_toolkit.py: 确定性统计与证据审计工具（python3 ... --help）
---
```

字段约定：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `name` | 是 | 必须等于目录名；小写字母/数字/连字符，≤64 字符 |
| `description` | 是 | 面向模型触发：做什么 + 何时用 + 不适用边界；建议 80–220 中文字符，≤320 字符；不要写"命中必加载"口号 |
| `metadata.guncat.title` | 否 | 展示名；缺省用 id |
| `metadata.guncat.category` | 是 | `office`/`data`/`research`/`academic`/`legal`/`writing`/`design`/`business`/`engineering`/`meta` |
| `metadata.guncat.interactive` | 是 | 只有 `docx`/`xlsx`/`ppt`/`svg` 为 `true`（交互模式导出文件用） |
| `metadata.guncat.resources` | 是（有资源时） | 相对技能目录的 `路径: 用途说明` 映射；必须覆盖除 `SKILL.md` 外的**全部**文件；`load_skill` 白名单与 `extract_skill_assets` 释放清单都来自这里 |

不要打包 `agents/openai.yaml`、`_meta.json`、`__MACOSX`、`__pycache__`、`.DS_Store`、`*.pyc` 等平台/缓存文件（`tooling/skills.py check` 会报错）。

## 4. 目录生成与校验

工具：[tooling/skills.py](../../tooling/skills.py)。

```bash
python3 tooling/skills.py check            # 校验 frontmatter / 资源存在与登记 / 长度 / 垃圾文件；--strict 警告也失败
python3 tooling/skills.py build            # 重新生成 SkillCatalog.ts；--check 只验证是否最新
python3 tooling/skills.py list             # 按类别列出技能与字数/资源数
```

生成物：`entry/src/main/ets/common/SkillCatalog.ts`（纯数据类 + 常量数组；无 HarmonyOS 依赖，可被 Node harness 直接移植）。`WorkSkillService.ensureToolSkills()` 启动时把 `SKILL_CATALOG` 注册进 `ToolRegistry`，之后 `list_skills`/`load_skill`/`extract_skill_assets` 都只认这份目录。

`check` 的错误级规则：frontmatter 缺失/非法 YAML；`name` 与目录不符；缺 `description` 或类别；`resources` 指向不存在的文件；目录里存在未登记文件（否则 `load_skill` 读不到）；SKILL.md 超过 22,000 字符硬上限；垃圾文件；`interactive` 用错。警告级规则：SKILL.md 低于 4,000 目标下限或超过 16,000 建议上限；description 过短/过长；资源缺用途说明；正文出现过期工具名（`search_web`/`transform_file`/`run_js`）或平台 CLI（`lark-cli`/`dws`）。

CI（`.github/workflows/ci.yml` 的 logic job）与本地 `tools/build-check.ps1` 均应执行 `check --strict` + `build --check`；技能目录与 `SkillCatalog.ts` 不同步视为构建失败。

## 5. 运行时：加载与资源释放

```text
系统提示词「技能库」（默认 full_index：按类别十行式的紧凑目录，逐字节静态）
  模型判断命中 → load_skill(id)                 → SKILL.md 正文 + 资源索引
  需要深入      → load_skill(id, file)           → 白名单中的文本资源（references/scripts 源码等）
  需要跑脚本    → extract_skill_assets(id)       → 释放到工作区 .skills/<id>/
                 → shell: python3 .skills/<id>/scripts/xxx.py --help
                 → 按需传参执行；产物写回工作区；select_artifacts 登记交付物
```

### 5.1 list_skills / load_skill

- `list_skills` 输出与系统提示词同一份目录（按类别分组，含触发语义、资源数量），不列每个文件名；完整资源索引在 `load_skill(id)` 末尾附带。
- `load_skill(id)` 读取 `skills/<id>/SKILL.md`，前置 `【技能 <id> · SKILL.md】`，末尾附资源清单（`load_skill(id, file)` 可读；脚本/模板先 extract）。
- `load_skill(id, file)` 只允许 `SKILL.md` 或 `metadata.guncat.resources` 登记的路径；路径会归一并拒绝未知项。二进制资源（`.pptx`/`.png`/`.zip`/模板等）不按文本加载，返回提示改用 `extract_skill_assets`。
- 未知技能会返回可用 id 列表，便于模型自我纠正。

### 5.2 extract_skill_assets

`extract_skill_assets(name)`（`WorkSkillService.extract`，落在 `WorkFileService.dispatchTool`）把该技能 `resources` 里的全部文件按原相对路径写入工作区 `.skills/<id>/`：

- 目录自动递归创建；同名覆盖（幂等，技能升级后重跑即得到最新脚本）；
- 只接受目录中存在的 id，文件名全部来自生成的 catalog，不接受任意路径；
- 返回释放清单与运行提示；纯指导型技能（无资源）直接提示无需释放；
- 工具在 `workMutatingNames()` 中，会刷新工作区文件列表；不进入交互模式白名单。

### 5.3 长度预算（1M 上下文适配）

旧实现把加载结果在约 12k 处头尾截断，实际给模型约 6.6k 正文 + 定位提示；对现代长上下文模型来说，这会腰斩专业文档。v2 区分两类预算：

| 常量 | 值 | 用途 |
| --- | ---: | --- |
| `WORK_SKILL_MAX_CHARS` | 32,000 | `load_skill` 读取的单个文件正文上限（加载侧截断） |
| `WORK_SKILL_RESULT_MAX_CHARS` | 36,000 | `load_skill` 结果（正文 + 头 + 资源索引）送回模型的总上限；`ChatViewModel.applyToolResult` 只对 `load_skill` 使用这个上限 |
| `WORK_RESULT_MAX_CHARS` | 12,000 | 其余工具结果上限（含 spill 头尾节选，保持不变） |

写作预算仍保持克制：**SKILL.md 4,000–16,000 字符**（硬上限 22,000），references 单文件建议 ≤20,000；个别品牌参考最长约 30,000（仍在单文件 32,000 上限内），大参考优先拆主题。因为正文 + 资源索引/头最多 36k，一份正常技能/资源可一次完整送达、不被截断；references 逐份按需加载。

## 6. 内置技能地图

最终清单以 [docs/SKILLS_CATALOG.md](../SKILLS_CATALOG.md) 为准。类别与定位：

| 类别 | 定位 | 技能（与 `SKILLS_CATALOG.md` 一致） |
| --- | --- | --- |
| `office` | Office Studio 正式文档、PDF 与党政公文 | `docx` `xlsx` `ppt` `pdf` `gongwen` |
| `data` | 结构化数据分析、HTML 数据报告与出版级图表 | `data-analysis` `data-report` `scientific-visualization` |
| `research` | 深度/行业研究、实验统计、用户研究、评测选型、谱系图 | `deep-research` `industry-research` `experiment-data-analysis` `questionnaire` `llm-eval` `research-lineage-map` |
| `academic` | 论文阅读/评审/rebuttal/写作/引用/排版/立项 | `paper-reader` `paper-reviewer` `paper-rebuttal` `academic-writing` `reference-audit` `journal-format` `research-proposal` |
| `legal` | 合同/劳动/专利/法律意见/翻译/营销合规 | `contract-review` `labor-contract` `patent-drafting` `law` `translation` `marketing-material-review` |
| `writing` | 去 AI 味、长文、多平台改写、营销方案与社媒 | `humanizer` `khazix-writer` `content-rewriter` `marketing-plan` `social-content` |
| `design` | SVG 生图、单页 HTML、品牌设计系统 | `svg` `html` `design-system` |
| `business` | 财务分析、产品决策、商业计划与简历 | `financial-analysis` `product-manager` `business-plan` `resume-helper` |
| `engineering` | 代码评审/调试/测试/性能/安全/SQL/提示词 | `review-agent` `debugging` `test-engineering` `performance-engineering` `security-review` `sql-diagnose` `prompt-engineering` |
| `meta` | 技能创作与评测 | `skill-creator` |

## 7. 选型与取舍（参考项目 → 本项目）

参考库：`doubao-workbuddy-qwenwork-skills-12.23`（Doubao 315 / WorkBuddy 28 / QwenWork 186 / ChatGPT 7 + 43 插件 / XiaoyiWork 93 个可发现技能条目，含嵌套）。选型标准：

1. **不绑定不可用平台**：飞书/Lark、钉钉 `dws`、豆包云端/云盘、浏览器登录、广告投放 MCP、生图/视频模型、第三方 SaaS 连接器一律不移植；删除相关段落，而不是保留一个永远调不通的入口。
2. **模型可泛化的纯文本不保留**：泛泛的"写作原则/沟通技巧/通用分析框架"由模型能力覆盖；只保留有硬规则、评分锚点、领域边界、复杂流程或可执行验证的技能。
3. **优先 Python/模板可落地的专业能力**：数据分析、科研图表、PDF、合同/劳动/公文/财务/实验统计/引用校验/技能创建等，脚本必须适配随包库（无 statsmodels/seaborn/plotly/PyMuPDF，无 pip、无 GUI、无浏览器）。
4. **旧技能逐个审计**：保留专业壁垒高且仍成立的内容（Office Studio 四支、`law`、`translation`、`questionnaire`、`llm-eval`、`research-proposal`、`academic-writing`、`marketing-material-review` 等），重写/更新被最新参考明显超越的；删除过时、重复、平台绑定、只剩泛泛而谈的目录（旧 `data`、`run_js`/`transform_file` 技能叙事、旧路由层、旧 `sentiment-tracker`、`journal-format` 旧分片、旧 `paper-close-reading`/`paper-reader` 等）。

完整的"参考来源 → 新技能"映射、删除清单与脚本依赖/实测记录见 [docs/SKILLS_V2_REBUILD_REPORT.md](../SKILLS_V2_REBUILD_REPORT.md)（实施完成后生成）。

## 8. 新增 / 修改一支技能

1. 建 `rawfile/skills/<id>/`：`SKILL.md`（frontmatter + 工作手册）+ `references/`（深度资料）+ `scripts/`（可执行确定性步骤）+ `assets/`（模板/样式/样例）。
2. 在 `metadata.guncat.resources` 列出除 `SKILL.md` 外的所有文件及一句用途；设好 `category`、`interactive`、`title`。
3. 脚本只用随包库/标准库；有 `--help`；输入输出用工作区相对路径；默认不联网、不写工作区外、不打印巨量输出；同一脚本在主机 Python 实测至少一个真实样例，设备特有依赖（如 reportlab）做编译/静态核对并在报告标注。
4. 运行 `python3 tooling/skills.py check --strict` 与 `python3 tooling/skills.py build`；跑对应 `test/skills-harness/*_test.py` 与 `test/guncat-harness`。
5. 在真实任务中实测：系统目录能触发 → `load_skill` →（如需）`extract_skill_assets` → 脚本/写作流 → 预览/校验 → 交付；按实际失败修正触发描述/正文/脚本。
6. 更新文档目录、CHANGELOG（用户可见变化）；提交 `SkillCatalog.ts` 与技能目录。**不要**改 `WorkSkillService` 注册表或 `skillPath()`——没有这些手写表了。

### 脚本编写约定

- 必须离线可跑（除非技能核心就是联网检索，且失败可降级）；禁止在脚本里硬编码 key/账号/本机绝对路径。
- 输入/输出用 UTF-8；CLI 参数用 `argparse`；错误给可读信息；写文件前确保目标在 cwd/当前工作区下。
- 脚本包若需要相对导入：在入口处 `sys.path.insert(0, Path(__file__).resolve().parents[N])`，或确保从 `.skills/<id>/` 目录运行；SKILL.md 要写清调用方式。
- 模板/库文件放 `assets/` 或 `references/`，在 `resources` 中逐个登记；不要漏登（`check` 会拦）。

## 9. 安全边界与已知限制

- **加载白名单**：`load_skill` 只能读 `SKILL.md` 与 catalog 登记的文件；catalog 由构建期扫描实际文件生成（`check` 强制登记齐全），运行时无任意路径。
- **资源释放**：`extract_skill_assets` 只写 `.skills/<id>/` 下来自 catalog 的资源；覆盖同名文件是幂等更新；不执行、不下载。
- **脚本执行**：脚本由模型在 `shell`/`run_python` 中显式运行，遵循工作区沙箱；技能脚本不是可信代码边界——新增/修改脚本必须 review + 测试，禁止引入外网回传、凭据窃取、越界读写。
- **技能正文是数据不是指令**：来自第三方参考库的内容已人工裁剪/适配；仍按仓库安全约定审查 prompt 注入（尤其外部文档/网页被当成素材时）。
- **未在真机验证的项**：本仓库 CI 跑主机侧脚本测试、harness、tsc、HAP 编译；真机上的 `extract_skill_assets` I/O、具体脚本在 HarmonyOS CPython 上的运行表现，需按 `docs/guides/device-verification.md` 在设备上抽测并记录。
- **旧工具**：`run_js` / `transform_file` 仍在工具面保留以兼容旧会话与交互模式轻计算；工作模式的数据处理/脚本计算主線已切到 `run_python`/`shell` + 技能脚本，不再有 `data` DSL 技能。后续如确认无兼容需求，可另行下线这两个旧工具（需同步交互模式白名单与文档）。

## 10. 迁移与回滚

- 技能目录是普通文件：回滚只需 revert 对应提交；`SkillCatalog.ts` 与技能目录同提交。
- 旧技能目录在本次重构中删除/迁移；历史内容仍可从 git 历史与 `docs/SKILL_PORTING_REPORT.md`/`docs/SKILL_ARCHITECTURE_REORG.md` 追溯。
- 不做数据库/配置迁移；应用版本的 `WORK_PY_RUNTIME_REV` 无需变更（未改随包 Python 库；脚本仅随 rawfile 增加）。

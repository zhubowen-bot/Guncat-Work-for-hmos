---
name: skill-creator
description: >-
  当用户要新建、改造、精简或评测 Guncat 技能（SKILL.md、references、scripts、frontmatter、触发描述、评测集）时使用。
  覆盖从需求澄清、初始化、写作、脚本实测到校验与迭代的完整闭环；不用于只写普通提示词、业务文档或应用代码。
metadata:
  guncat:
    title: 技能创作与评测
    category: meta
    interactive: false
    resources:
      references/authoring-guide.md: 写作法、触发描述、渐进披露、反模式与评测迭代方法；写正文、调描述或做评测前读
      scripts/init_skill.py: 初始化符合 Guncat Skills v2 规范的技能目录并自检（python3 ... --help）
      scripts/validate_skill.py: 校验 frontmatter、资源清单、长度、禁用项、链接与脚本语法（python3 ... --help）
---

# Skill Creator（Guncat 技能创作）

技能是写给另一个 Agent 的**在岗手册**，不是百科、教程或 README。它的价值在于改变模型默认会做的决策：让该做的步骤不被跳过、该守的硬规则不被违反、该交付的形态稳定可验。

本技能教你在 Guncat Skills v2 下从零创建、改造、精简、评测一个技能。核心信条：**少而精、可执行、可验证、不过度指令**。

## 何时使用

- 新建技能（从需求/样例/旧技能出发，落到 `entry/src/main/resources/rawfile/skills/<id>/`）。
- 改造或精简已有技能：重写 SKILL.md、拆分 references、迁移脚本、修正 frontmatter/触发描述。
- 把一份方法论/旧平台技能重构为本环境可用的本地流程。
- 为技能设计评测集、做前向测试（forward test）、调优 description。
- 修复 `validate_skill.py` / `tooling/skills.py check` 报出的问题。

不适用：只写系统提示词、Agent 指令或工具描述 → 用 `prompt-engineering`；只需一次性完成当前任务 → 直接做，不必造技能；只改应用代码、业务文档或纯翻译 → 按对应任务处理。

边界：只改用户/上游授权目录；不顺手改共享代码、路由、生成物或其它技能目录；不 commit/push（除非明确授权）。不把一次个例、历史 bug 或个人偏好升级为普遍规则；不把审批/范围扩大到用户没要求的动作。

## 本仓库硬规范（违反即返工）

- 目录平铺：`skills/<id>/SKILL.md` 是唯一入口，可选 `references/`、`scripts/`、`assets/`。没有两层路由、ROUTING.md、ROUTE_INDEX.md。
- 不生成 `agents/openai.yaml`、`_meta.json`、README/CHANGELOG 等附属文档、zip/.skill 包或缓存垃圾；不要放示例占位文件。
- frontmatter 必须是可解析 YAML，字段固定：
  - `name`：等于目录 id，小写字母/数字/连字符，1–64 字符。
  - `description`：中文 1–2 句，建议 80–220 字符（硬范围 20–320）；写清「做什么 + 何时触发 + 边界」，不写“命中必加载/第一步必须”这类口号。
  - `metadata.guncat.category`：仅 `office data research academic legal writing design business engineering meta` 之一。
  - `metadata.guncat.interactive`：只有 `docx xlsx ppt svg` 可设 `true`，其余一律 `false`。
  - `metadata.guncat.resources`：列出 SKILL.md 之外**所有**文件（references/scripts/assets），每项一句中文用途；`load_skill` 只认这里登记的文件。不要列 SKILL.md 自身。
- 长度：SKILL.md 目标 **4,000–16,000 字符**，硬上限 22,000；单份 references 建议 ≤20,000 字符。超出先拆参考或删冗余，不要靠压缩标点凑数。
- 文本中文，命令/代码/字段/路径保持英文；不硬编码会过期的日期/价格/版本（必须提时注明时效与来源）。

### 本环境真实可用能力（写进技能前核对）

- 文件：`read_file` `write_file` `edit` `list_files` `glob` `grep` `search_files` `create_dir` `move_file` `delete_file`。
- 执行：`run_python(code, files?, timeout_ms?)`（原生 CPython，自带 numpy/pandas/scipy/matplotlib/Pillow/lxml/openpyxl/python-docx/python-pptx/XlsxWriter/reportlab/pypdf/sympy/requests/yaml/jinja2/bs4 等，不可 pip install）；`shell(command, cwd?, timeout_ms?, stdin?)`（mksh/toybox/git/node/python3/curl 等，无 make/gcc/ffmpeg/LibreOffice/浏览器/GUI）。
- 读取与产出：`parse_document` `search_pdf` `pdf_to_images` `view_image` `read_docx` `read_xlsx` `read_ppt`；Office 交付用 `guncat_office`（对应 docx/xlsx/ppt 技能）；HTML/SVG 用 `write_file`/`write_svg`；交付前 `select_artifacts(paths)`。
- 网络：联网搜索（服务端优先，本机 `local_web_search` 兜底）/ `web_fetch` / `download_file`。技能脚本默认不联网；需要联网时写清降级路径。
- 自带脚本：先 `extract_skill_assets("<id>")` 释放到 `.skills/<id>/`，再 `shell` 运行 `python3 .skills/<id>/scripts/xxx.py --help`。
- **本环境没有**：飞书/Lark/钉钉等平台 CLI 或云端 API、浏览器登录自动化、MCP 平台服务、生图模型、任意第三方 CLI、pip 安装、GUI。旧数据管道 DSL、旧 JS 沙箱与旧搜索工具名已废弃，不要写进技能；精确禁用清单见 `scripts/validate_skill.py` 的 `BANNED_TEXT_PATTERNS`。

## 核心原则：决定写什么、不写什么

1. **默认模型已经很强。** 只写它不会天然做对的：领域口径与硬规则、工具真实入口、易错边界、验收标准、失败模式。删掉“要准确/要全面/注意安全/先理解需求”这类空话；每段自问：删掉它会改变哪个决策？不改就删。
2. **匹配自由度与风险。** 开放任务（写作、分析、设计）给结果、判据、可选示例，允许多种做法；脆弱/可复算流程（格式转换、校验、计算、协议、权限）给脚本、固定命令、阈值和停止条件；中间地带给带参数的脚本或模板，不写死唯一路径。
3. **触发描述就是入口。** 选择技能时模型只能看到 name + description。写真实能力、具体触发场景、必要排除边界；不要 catch-all 抢相邻技能的活，不要把正文才需要知道的步骤塞进描述，也不要写强制口号。
4. **渐进披露。** SKILL.md 放共享主干、决策点与资源导航；模式/领域细节放 references 并按需读一份；确定性逻辑放 scripts（可执行而不必读源码）；输出模板放 assets。资源一层链接、各有“何时读”，不要在 SKILL 与参考之间重复同一段内容。
5. **少而精。** 没有明确用途就不建目录/文件；每个资源都必须从 SKILL 被引用并说明何时用。不为脚本而脚本：只有重复重写 ≥2 次、确定性重要或易错计算才值得脚本。
6. **保留用户意图与边界。** 不扩大任务范围或权限；不把“某次失败/某个偏好”变成普适铁律；不重复别处已强制的策略；引用其它技能/工具只在流程确实需要且环境真实可用时。
7. **防过度指令。** 绝对语气、固定步骤、窄参数只留给正确性、安全、权限或真正脆弱的流程。不要规定与结果无关的固定章节数/步骤数/措辞；不要把可选建议写成“必须”；不要为每个历史案例追加一条规则——优先窄修根因。

## 工作流

### 0. 判断改动规模

- 新技能：走完整流程（澄清 → 规划 → 初始化 → 写作 → 实测 → 校验 → 评测）。
- 窄更新（改一个命令/一段规则/修描述）：只读相关文件，做聚焦编辑与校验，不重建整套结构。
- 只评测/调触发：不改正文逻辑；建评测集、跑对照、按证据改 description 或定位条款。

### 1. 澄清（只问真正影响结果的）

若用户已说清，直接开始，不盘问。需要问时一次问最关键的 2–4 项：

- 目标用户/场景与 3 个真实请求：典型、边界、相似但**不应**触发。
- 期望交付物与位置、必须遵守的硬规则/失败代价高的地方。
- 可用输入、现有旧技能/模板/脚本、不能使用的能力。

### 2. 收集证据

读目标目录、旧技能、相邻技能（避免触发重叠与内容重复）、真实样例与失败记录；用 `grep` 找旧工具名与平台绑定；核对本环境是否真有某能力。需要查库/API/协议事实时联网搜索（服务端优先，本机 `local_web_search` 兜底）并 `web_fetch` 读原文，记录来源与日期；不凭记忆写命令。

### 3. 规划资源

对每个典型请求在脑中从零走一遍：哪一步会重复写代码 → `scripts/`；哪些规则/字段/口径/长流程模型记不住 → `references/`；哪些东西要复制/填写进交付物 → `assets/`。全部不需要就不建。为每份资源写一句“何时读/运行”。

### 4. 初始化（仅新技能）

先释放本技能脚本：

```bash
# 在已释放的 .skills/skill-creator/ 下
python3 .skills/skill-creator/scripts/init_skill.py <skill-id> --category <category> \
  --description "<做什么 + 何时触发 + 边界>" [--resources references,scripts,assets] [--path <skills根>]
```

- 默认输出到仓库 `entry/src/main/resources/rawfile/skills/`；`--path` 可指向临时目录做演练。
- 拒绝覆盖已有目录；已有技能直接编辑，不重新 init。
- 默认只生成 SKILL.md；`--resources` 才创建并登记占位文件（`references/domain-notes.md`、`scripts/helper.py`、`assets/template.md`），完成后替换或删除不需要的。

### 5. 写内容

先写脚本/参考/模板并实测，再写 SKILL.md（保证命令与行为一致）。SKILL.md 推荐顺序：

1. 一段定位：这个技能改变什么结果，不是什么。
2. 何时使用 / 不适用（边界与相似技能分流）。
3. 工作流：编号步骤 + 决策点 + 停止/降级条件。
4. 关键工具/脚本：真实可复制命令、输入输出、失败处理。
5. 输出契约与验收：必含字段/文件、自检清单、常见失败模式。
6. 参考文件导航：每份资源何时读、解决什么问题。

写法细则、模板、触发描述公式与反模式见 [authoring-guide.md](references/authoring-guide.md)；写正文或调 description 前读它，不必通读全部。

### 6. 校验与实测

```bash
# 自检（任何技能改动后；交付前加 --strict）
python3 .skills/skill-creator/scripts/validate_skill.py entry/src/main/resources/rawfile/skills/<id> --strict
# 仓库最终口径（若已就绪；不要手改生成物）
python3 tooling/skills.py check
```

- 校验覆盖：frontmatter/资源清单/未登记文件/长度/禁用工具名与平台依赖/Markdown 链接/资源是否在 SKILL 中提及/Python 语法。它不判断技能好坏，不能替代实测与评测。
- 脚本至少实测：`--help`、一个真实成功样例、一个可预期失败样例（错误输入/缺文件）；记录命令与输出摘要。优先用临时目录，产物不留在技能目录。
- 初始化脚本本身也要自测：在临时目录 init 一个新技能 → 校验通过（脚手架占位仅为警告）→ 补全后 `--strict` 通过 → 破坏用例被拦截。
- 生成物 `SkillCatalog.ts` 由 lead/授权者运行 `python3 tooling/skills.py build` 更新，本技能不手改。

### 7. 评测与迭代

触发/流程/复杂技能必须做行为评测；纯文案小改至少做静态核对。方法详见 [authoring-guide.md](references/authoring-guide.md) 的评测章节，要点：

- **测行为与产物，不测措辞。** 检查输出文件/字段/计算结果/工具调用顺序/边界处理/拒绝行为；不要用“输出里必须出现某标题/某句话”的 regex 代替行为断言。措辞匹配测试是反模式。
- **评测集小而狠**：正常 2–3、边界/异常 2–3、应拒绝或不应触发 1–2、脏输入/注入 1。每条含真实用户请求、最小原始输入、可观察通过判据；不泄露预期答案或修复方向。
- **触发评测**：正例（该加载）+ 易混负例（相似但应走别的技能/直接做）。描述调优以漏触发/误触发为信号，不靠堆关键词变成 catch-all。
- **独立前向测试**：把真实请求、技能路径与最小素材交给独立代理，不给答案/已知 bug/修复方向；在隔离临时工作区运行，审查实际产物而非自述。
- **迭代闭环**：归类失败（触发错/缺领域规则/流程歧义/工具不可用/过度约束/模型能力边界）→ 做最小修改（一句话、一个决策点、一个脚本参数、移一份参考）→ 重跑同一评测并保留记录。单例失败优先窄修，不堆普适规则；连续失败先确认任务是否本就不在该技能范围。
- **诚实度量**：小样本只作定性信号，不宣称统计显著或“效果提升 X%”；未实际运行的验证一律标“待验证/未执行”。

## 脚本与资源质量标准

- 脚本必须有 `--help`、用 `argparse`、输入输出默认工作区相对路径、UTF-8、可读错误 + 非零退出、不写工作区外、不依赖环境变量 key、不打印巨量内容；入口用 `if __name__ == '__main__':`；只用标准库或随包库；不访问网络（除非技能明确联网且可降级）。
- 脚本要在 SKILL.md 中给出真实入口：`extract_skill_assets("<id>")` → `python3 .skills/<id>/scripts/xxx.py ...`，并说明输入输出与失败行为。
- references 一主题一文件、自包含、带“何时读”；长文加目录或检索关键词；不要复制上游大段原文/百科/整本手册。每个文件建议 ≤20,000 字符。
- assets 是给交付物的素材/模板，不是给模型读的说明；在 resources 里登记并在 SKILL 中说明何时复制/填充。

## 常见反模式（写之前扫一眼）

| 反模式 | 为什么坏 | 改成 |
|---|---|---|
| 百科式背景/泛泛原则 | 占上下文，不改变决策 | 删；只留非显然规则与可执行步骤 |
| “必须/严禁”满篇或规定固定章节数 | 过度指令，误杀合法做法 | 只对脆弱/安全/权限硬规定；开放任务给结果与判据 |
| description 写“全能助手”或口号 | 误触发/不触发 | 具体任务对象 + 触发场景 + 排除边界 |
| 触发后正文再写“何时用”长清单 | 选择时看不到，加载后浪费 | 选择信息进 description，正文只留分流/边界 |
| SKILL 与 references 重复同一段 | 双维护、漂移 | 单点存放；SKILL 留结论与链接 |
| 为每个历史 bug 加一条铁律 | 规则膨胀、互相冲突 | 窄修根因；规则少而硬 |
| 旧平台绑定/虚构工具/旧工具名 | 运行必失败 | 按本环境真实能力重写；跑校验 |
| 脚本没实测/没 --help/依赖缺库 | 现场报错 | 实测成功+失败样例；纯标准库/随包库 |
| 未清理的脚手架占位、示例垃圾、README、缓存 | 噪音/校验失败 | 完成前清理；用 validate 拦截 |
| 用措辞匹配测试“技能有效” | 假验证 | 测真实行为、产物与边界 |
| 宣称“已优化/保证生效” | 无证据 | 只报实际执行；效果声明标待验证 |

## 交付前自检

- [ ] name == 目录名；description 80–220 字符、具体、有边界、与相邻技能区分；frontmatter 可被 PyYAML 解析。
- [ ] category/interactive 正确；resources 登记了所有非 SKILL 文件且每项有用途；没有未登记文件、平台垃圾、附属文档、zip/缓存。
- [ ] SKILL.md 4,000–16,000 字符；正文每条规则都能回答“改变哪个决策”；无重复、无空话、无过度指令；硬规则明确，开放处保留自由。
- [ ] 每个脚本真实跑过 `--help` + 成功 + 失败样例；命令可照抄运行；无 pip/网络/平台假设；错误可读。
- [ ] 每个参考/脚本/模板在 SKILL 中都有导航与“何时用”；Markdown 链接有效；references ≤20k。
- [ ] 工具名、路径、脚本入口与真实环境一致；无旧工具名/平台依赖；需要联网处写“联网搜索（服务端优先，本机 local_web_search 兜底）/ web_fetch”。
- [ ] 评测按行为/产物设计并实际跑过；未实测的效果不宣称；交付说明列出未验证项与风险。
- [ ] 只改授权目录，无临时文件/测试产物残留；未 commit/push（除非用户明确要求）。

## 输出契约（向用户/上游交付）

简洁报告：新建或修改的文件清单与作用；SKILL.md 字符数；脚本实测命令与输出摘要；`validate_skill.py`（及 `tooling/skills.py check`，若运行）结果；评测/前向测试证据（若做）；未验证项、风险与下一步建议。不夸大实际做过的验证。

## 参考与工具导航

- [authoring-guide.md](references/authoring-guide.md)：写作法、SKILL 结构模板、触发描述公式、渐进披露、反模式库、评测集与评分锚点、前向测试协议、迭代与交付模板。准备写 SKILL.md、调 description、设计评测时读对应章节。
- `scripts/init_skill.py`：初始化技能目录；`python3 .skills/skill-creator/scripts/init_skill.py --help`。仅新建时用；不覆盖已有目录。
- `scripts/validate_skill.py`：技能校验；`python3 .skills/skill-creator/scripts/validate_skill.py <技能目录|skills根> [--strict] [--json]`。每次改动后运行。

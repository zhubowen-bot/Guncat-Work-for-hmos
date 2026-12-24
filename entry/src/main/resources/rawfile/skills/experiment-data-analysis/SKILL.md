---
name: experiment-data-analysis
description: >-
  当用户有社科/行为实验数据（CSV/XLSX）并要做信度、操纵检验、被试间/被试内/混合 ANOVA、简单效应、被调节的中介与 APA 风格结果报告时使用。覆盖设计诊断、变量映射、假设检查、numpy/scipy 复算与可复核的 JSON/Markdown 报告；不用于纯问卷测量模型、CFA/SEM、多层或交叉随机效应、质性研究或元分析。
metadata:
  guncat:
    title: 实验设计与统计分析
    category: research
    interactive: false
    resources:
      references/methods-and-design.md: 7 类实验设计诊断、能力边界、隐私/缺失门禁、统计假设与失败降级
      references/analysis-playbook.md: ANOVA 决策树、简单效应/事后/效应量、操纵检验、APA 报告规范、中介解释与常见错误
      references/config-guide.md: config 全字段、CLI 五种模式、JSON/Markdown 输出契约、统计实现口径与已知限制
      scripts/exp_analysis.py: 实验分析主脚本（信度/操纵检验/ANOVA/简单效应/中介/ICC/RM/混合；--help）
      assets/sample/data.csv: 模拟 2×2 实验数据（N=100，含 3 处故意缺失，虚构仅作演示）
      assets/sample/config.json: 与样例数据配套的完整配置（2 因素、2 量表、3 个操纵检验、Model 8 中介）
      assets/sample/analysis_report.md: 样例数据端到端生成的 Markdown 报告（可仿写解释与结构）
      assets/sample/analysis_results.json: 样例数据的结构化结果 JSON（核对数字用）
      assets/sample/interaction_plot.png: 样例数据生成的交互作用图
---

# 实验数据分析（experiment-data-analysis）

面向社科/行为实验的**定量分析与可复核报告**：先诊断设计（被试间/被试内/混合/嵌套…），再做变量映射、缺失与假设检查、操纵检验、ANOVA 决策树与简单效应、被调节的中介，最后输出结构化 JSON、Markdown 报告与交互图。核心判断：**先设计、后统计；脚本只算数，解释靠研究者；没执行的模型绝不说成结果。**

## 能力边界（先声明，再执行）

| 场景 | 本技能能力 |
|---|---|
| **类型1 基础被试间**（1–4 因素，含 2×2、2×2×2、3 水平） | **主流程可执行**：配置校验、Cronbach's α、操纵检验、Type III ANOVA 决策树、简单效应/主效应/事后、交互图、PROCESS Model 4/8/12 中介（OLS + Bootstrap） |
| **类型2 嵌套**（班级/公司/医院聚类） | 有限 CLI `--icc`：ICC(1) 诊断 + 组间 F；**不拟合多层模型**（仅指导） |
| **类型3 刺激物抽样 / 类型6 交叉随机效应** | **仅方法指导或模板**：设计诊断、LMM/交叉随机效应要点；脚本不执行 |
| **类型4 单因素被试内** | 有限 CLI `--rm-anova`：重复测量 ANOVA + Mauchly/GG/HF + 配对事后（Holm） |
| **类型5 基础混合**（1 组间 × 1 被试内） | 有限 CLI `--mixed-anova`：split-plot ANOVA + 球形校正 + 交互显著后的简单效应 |
| **类型7 复杂机制（CFA/SEM、链式/并行多重中介）** | **仅方法指导或模板**；脚本不执行 |
| 不支持 | 多层/交叉 LMM、复杂重复测量、增长曲线、交叉滞后、贝叶斯/稳健模型、多重插补模型、纯问卷 EFA/CFA/SEM、质性/元分析/预测建模 |

不适用触发：纯数据清洗/描述统计/画图、普通回归/分类/聚类、纯问卷量表开发或通用 SEM、元分析/文本分析、质性访谈编码。遇到这些说明边界并给替代建议，不用本技能硬套 ANOVA。

## 硬规则（违反即返工）

1. **授权与隐私门禁先于读数据**：确认用户有权处理数据、用途一致；只读必要字段；移除直接标识符（姓名/手机/邮箱/证件/精确地址/设备 ID），被试 ID 用替代码；报告只给汇总统计，不粘贴个体原始行；输入/输出放工作区受控目录，不写工作区外，不把原始数据与绝对路径写入技能或公开目录。授权不明/未脱敏时暂停并说明，不分析。
2. **设计决定方法，不默认 ANOVA**：先确认分析单位、每被试参与一个还是多个条件、是否嵌套、是否抽样刺激物、是否对多 Topic 作答、变量角色（IV/DV/操纵检验/M/W/Z）。设计不明先补问或明确声明假设；有聚类/交叉随机效应时不得把普通 ANOVA 结果当有效推断，只能标注"仅指导/未执行"。
3. **不编造、不静默处理**：不虚构数据、p 值、统计量、样本或结果；缺字段/空单元/单元 n 过小/不收敛/有效 Bootstrap 不足时，如实报告"未估计/不可估计/有效次数"，不写成"不显著"或"通过"。缺失不插补：脚本用完整案例（listwise），须在报告中说明各分析 n 与排除数；缺失机制不明或比例高（≥20%）时先审计再决定，不静默删行/填补。
4. **脚本口径即报告口径**：方法部分必须写脚本实际做法——效应编码 Type III ANOVA、Brown–Forsythe Levene、两组方差不齐自动 Welch t、**Holm–Bonferroni 成对比较（不是 Tukey HSD）**、百分位 Bootstrap、GG/HF 校正、ICC(1) 为诊断、Tukey/Welch ANOVA/多层/SEM 未实现。不得把"仅指导"写成"已运行"。
5. **先假设检查，再解释**：独立性来自设计；交互显著时停止解释主效应/低阶交互，改做简单效应；边缘显著（.05≤p<.10）只作探索性并标注；3+ 水平显著必须事后比较；混合设计的组间×被试内交互是干预有效性的核心证据，交互不显著不得宣称干预有效；中介的间接效应只报 Bootstrap CI（不报 p），被调节的中介以 Index CI 不含 0 为判据。
6. **区分验证性/探索性与因果边界**：不因结果不显著而改主结局/删组/删题；操纵检验失败如实报告并讨论；相关/横断面/实验操纵均不能仅凭显著性证明因果；建议/局限必须具体（缺失、样本、测量、设计、未实现模型）。
7. **真实工具**：使用 `read_file`/`write_file`/`list_files`/`run_python`/`shell`/`select_artifacts` 等真实工具；脚本先 `extract_skill_assets("experiment-data-analysis")` 释放后用 `shell` 或 `run_python` 运行；不联网、不依赖 SPSS/平台/云端服务。需要从 PDF/Word 读取实验数据时用 `parse_document`/`read_docx`/`read_xlsx` 导出为 CSV/XLSX；`.sav` 不再支持，先请用户导出为 CSV/XLSX。

## 标准工作流（类型1 主流程）

### Step 0 设计诊断与授权门禁（写 2–5 行内部摘要）

按 [references/methods-and-design.md](references/methods-and-design.md) §1–2 的 7 问诊断：分析单位 → 被试内/间 → 嵌套？→ 刺激物抽样？→ 多 Topic 交叉？→ 变量角色与假设 → 潜变量？对照能力表决定走**脚本主流程 / 有限 CLI / 仅指导模板**。同时完成隐私与授权检查（§3）。设计不明确时先向用户确认关键点（例如"每个被试只做一个条件还是两个条件都做？"），不得默认。

### Step 1 数据准备与变量映射

- 用 `list_files`/`glob` 找数据文件；`read_xlsx`/`parse_document`/`read_file` 查看列名、编码、缺失与样本量；必要时用 `run_python`（pandas/openpyxl）或脚本把数据清洗为 **CSV/XLSX**（反向计分题先重编码；不要改动原始文件，另存工作副本）。
- 向用户确认或从数据字典核对：每列含义/类型/合法范围；自变量键名与原始列；0/1 编码方向（0=参照/控制，1=实验）；量表题项与反向题；操纵检验题、预期方向；M/W/Z/Y 列；主要结局与计划对比。**不要把示例列名当真实映射。**
- 数据建议：CSV UTF-8；一行一个分析单元；列名简洁；缺失用空值/`NA`（脚本把空、NA、N/A、null、—、- 等识别为缺失）；被试 ID 用替代码；所有变量值域合理。

### Step 2 释放脚本、写 config 并先 `--check-only`

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --help
```

配置以 [references/config-guide.md](references/config-guide.md) 与 `assets/sample/config.json` 为模板（**不是**直接把示例映射当真实映射）：

```json
{
  "data_file": "analysis_work/data.csv",
  "output_dir": "analysis_work/experiment_output",
  "factors": {
    "X1": {"label": "思考线索", "source_col": "思考线索", "levels": {"1": 0, "2": 1}, "level_labels": ["无思考线索", "有思考线索"]},
    "X2": {"label": "任务类型", "source_col": "任务类型", "levels": {"1": 0, "2": 1}, "level_labels": ["机械任务", "人类任务"]}
  },
  "scales": {"M_拟人化": ["拟人1", "拟人2", "拟人3"], "Y_满意度": ["满意1", "满意2", "满意3", "满意4"]},
  "manipulation_checks": [
    {"iv": "X1", "check_var": "思考过程感知", "label": "机器人呈现了思考过程", "type": "continuous", "expected_direction": "high"},
    {"iv": "X2", "check_var": "任务机械性", "label": "任务是机械工具性任务", "type": "continuous", "expected_direction": "low"},
    {"iv": "X1", "check_var": "线索颜色回忆", "label": "线索颜色识别正确性", "type": "categorical", "correct_values": {"0": "蓝色", "1": "橙色"}, "correct_threshold": 0.85}
  ],
  "dvs": {"M_拟人化": "拟人化感知", "Y_满意度": "AI满意度"},
  "mediation": {"X": "X1", "W": "X2", "Z": null, "M": "M_拟人化", "Y_cols": ["Y_满意度"], "Y_names": ["AI满意度"], "n_boot": 5000, "seed": 42}
}
```

- `data_file` 先按 cwd 相对路径解析，找不到回退到配置文件所在目录；`output_dir` 相对 cwd（默认 `experiment_output`）；命令行显式传 `--output-dir DIR` 时覆盖配置里的 `output_dir`。
- `factors` 1–4 个；`levels` 为原始值→分析编码（0/1）映射；不写则保留原值。`level_labels` 对应排序后的水平。
- `scales` 生成可用题项均值的量表得分并算 Cronbach's α；反向题须先重编码。
- 连续型操纵检验：单因素 2 水平 → t + 方向（必须写 `expected_direction`：high = 编码 1 组更高；low = 编码 0 组更高）；单因素 3+ 水平 → ANOVA + Holm；多因素 → 对每个检验题跑全因素 ANOVA（目标主效应精准命中 + 其它主效应不显著 + 交互不显著）。分类型 → 各组正确率 + 卡方（`correct_values` 按编码后水平写）。
- `mediation`：无 W/Z = Model 4；仅 W = Model 8；W+Z = Model 12；b 路径固定不调节；连续 W/Z 自动均值中心化（条件值 ±1 SD）；`n_boot` 默认 5000（正式报告建议 ≥5000），`seed` 默认 42。

先校验（不跑统计）：

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py analysis_work/config.json --check-only
```

检查输出：`n_rows`、编码后水平、dvs/scales 是否识别；报错时按提示修列名/映射/缺失。`--check-only` 通过只代表配置与列可用，**不代表统计假设或结果已验证**。

### Step 3 运行主流程并审查输出

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py analysis_work/config.json
```

默认在 `output_dir` 生成 `analysis_results.json`、`analysis_report.md` 与 `interaction_plot.png`（≥2 因素且 matplotlib/字体可用时）；若命令行给了 `--output-dir`，以覆盖后的目录为准，最终路径以 stdout JSON 的 `output_dir`/`results`/`report`/`plot` 字段为准，不要按配置旧值猜路径。运行后**必须读** `analysis_results.json` 的 `warnings`、`limitations`、`quality`、`manipulation_checks[].passed`、各 DV 的 `decision`、`mediation.outcomes[].index_of_moderated_mediation`，而不是只看退出码。若需可复现，在交付说明中记录命令、数据文件、config、numpy/scipy 版本、`n_boot` 与 seed。

### Step 4 有限 CLI（仅当设计匹配窄范围）

- **类型2 嵌套 ICC 诊断**（不是最终多层模型）：

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --icc analysis_work/data.csv --group 班级 --dv 成绩 --output-dir analysis_work/icc_out
```

- **类型4 单因素被试内（长格式：每被试每水平一行）**：

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --rm-anova analysis_work/rm_long.csv --subject 被试 --within 时间 --dv 满意度 --output-dir analysis_work/rm_out
```

- **类型5 单组间 × 单被试内混合（长格式）**：

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --mixed-anova analysis_work/mixed_long.csv --subject 被试 --within 时间 --between 组别 --dv 因变量 --output-dir analysis_work/mixed_out
```

- 三种模式把 Markdown 报告打印到 stdout；给 `--output-dir` 时另写结构化 JSON。**限制**：ICC 只是诊断；RM 仅单一被试内因素；混合仅一组间+一被试内、交互显著时才自动做简单效应；不完整被试整例排除并在报告给数量；球形违背用 GG 校正 p 为决策并给 HF；方差不齐时两组 t 自动 Welch，g>2 单因素仍经典 F（需谨慎）。超出范围 → 仅指导/模板。

### Step 5 结果审查与解释（不可跳过）

读 [references/analysis-playbook.md](references/analysis-playbook.md)，按以下顺序审查并写解释：

1. **数据质量**：样本量、各单元/条件 n、缺失比例、排除数、编码分布；检查异常值/录入错误（脚本不做离群点/残差诊断）。
2. **信度**：α、题项数、α 的完整案例 n；反向题是否已处理；α 过低说明。
3. **操纵检验**：逐条读 `passed`、方向与 issues；失败/交叉污染/交互显著要如实写并讨论对解释的影响；不得删题或只报通过项；分类型注意期望频数 <5 的卡方近似警告。
4. **ANOVA 决策树**：看 `decision.mode`——`simple_effects`（最高阶交互显著 → 只解释简单效应，不解释主效应/低阶交互）、`simple_effects_exploratory`（仅边缘交互，探索性并标注）、`main_effects`（无交互 → 主效应；3+ 水平显著读 Holm 成对比较）。核对 F/df/p/η²p 与均值方向；不显著写具体 p 值，不写 p=ns；不要把 p>.05 写成"无差异/证明无效"。
5. **方差齐性**：Levene p<.05 时经典 F 对异方差不稳健——报告须提示，并优先考虑稳健替代；两组比较/操纵检验已自动 Welch；脚本未实现 Welch ANOVA。
6. **中介**：核对 a/c′ 路径 B、SE、t、p、R²；Step 1 交互项；Step 2 Index 的 Bootstrap 95% CI 是否不含 0（**判决依据**）；Step 3 条件间接效应（二分类 W 取 0/1；连续 W 取 ±1 SD）。间接效应只报 CI 不报 p；Index CI 含 0 时不得宣称被调节的中介成立；b 路径固定、未标准化、观测数据因果有限，均须说明。
7. **效应量与方向**：ANOVA 报 η²p；t 报 Cohen's d；配对报 d_z；写清"谁高于谁/条件是什么"，简单效应用条件句，不把编码差方向写反。
8. **交互图**：解读前用 `view_image` 看一次（若可用）；图仅辅助，显著性以 ANOVA/简单效应为准。

### Step 6 撰写报告与交付

脚本生成的 `analysis_report.md` 是"统计输出底稿"，含数据概览、信度、操纵检验、描述统计与 ANOVA 表、决策树、简单效应/成对比较、中介三层表、交互图引用、局限与警告。交付前：

1. 对照 `analysis_results.json` 核对报告中的关键数字与 `passed/significant` 标记；独立复核至少 3 个统计量（如某主效应的 F 与 p、某简单效应 t、Index CI）。
2. 用你的文字写**结果解读与讨论**（可附在回复或另写 `interpretation.md`）：先给核心发现（按主要假设/主结局），再按决策树展开；标注验证性 vs 探索性；写清有效样本、缺失处理、假设诊断与校正、软件与版本、Bootstrap 次数/seed、未执行项；不夸大因果，不隐藏失败或不利结果。
3. 交付 `analysis_report.md`、`analysis_results.json`、交互图（如有）、config（可复核）与解读；用 `select_artifacts` 发布；最终中文回复 3–6 句总结核心结论、关键统计量（F/t/Index/CI）、风险与未验证项。不要贴个体原始行或绝对路径。

### Step 7 仅指导/模板类设计

类型2 最终 HLM、类型3 刺激物 LMM、类型6 交叉随机效应、类型7 CFA/SEM、复杂 RM/混合：读 [references/methods-and-design.md](references/methods-and-design.md) §7，输出设计诊断、模型规格/代码模板、报告检查点，并明确写：

> 当前能力仅提供方法指导或代码模板；未由本技能脚本执行，也未产生可验证的统计结果。

若用户坚持"直接跑完"，仍不伪造结果；解释能力缺口与可迁移的统计环境（如 R lme4/lavaan 或具备相应库的 Python 环境），说明本环境 statsmodels/pingouin 不可用且技能不执行这些模型。

## 脚本速查

| 模式 | 命令要点 | 产物 |
|---|---|---|
| 类型1 主流程 | `exp_analysis.py config.json [--no-plot] [--plot-lang auto\|zh\|en]` | `analysis_results.json`、`analysis_report.md`、`interaction_plot.png` |
| 配置校验 | `exp_analysis.py config.json --check-only` | stdout JSON 摘要（不跑统计） |
| 类型2 ICC | `--icc data --group COL --dv COL [--output-dir DIR]` | stdout Markdown + 可选 `icc_results.json`/`icc_report.md` |
| 类型4 RM | `--rm-anova DATA --subject COL --within COL --dv COL [--output-dir DIR]` | stdout Markdown + 可选 `rm_anova_*` |
| 类型5 混合 | `--mixed-anova DATA --subject COL --within COL --between COL --dv COL [--output-dir DIR]` | stdout Markdown + 可选 `mixed_anova_*` |

- 数据格式：CSV/TSV/XLSX；`.sav` 明确报错并提示转换。退出码：0 成功 / 1 配置输入错误 / 2 数据格式或依赖错误 / 3 统计执行错误。错误信息中文可读（stderr）。
- 依赖：**numpy 必需**；scipy 可用则用 `scipy.stats`，否则用内置正则化不完全 Beta/Gamma 精确尾概率（本地实测走内置路径；scipy 路径在设备可用时自动启用）；matplotlib 可选；不再依赖 statsmodels/pingouin/pyreadstat/pandas/SPSS。
- 示例（可直接对照学习输出）：`assets/sample/`——`data.csv`（虚构 2×2，N=100，故意含 3 处缺失）、`config.json`、`analysis_report.md`、`analysis_results.json`、`interaction_plot.png`。重跑方式见 [references/config-guide.md](references/config-guide.md) §7。

## 失败与降级

| 情况 | 处理 |
|---|---|
| 授权不明/未脱敏/含直接标识符 | 停止读取与执行；列风险与整改要求；不分析、不复制 |
| .sav 文件 | 说明不再支持；请用户导出 CSV/XLSX；不装 pyreadstat、不猜格式 |
| 列名/编码映射错误、映射后水平不足 | `--check-only` 先暴露；按报错修 config；不猜测映射 |
| 空单元、每格 n 过小、零方差 | 空单元报错并列组合；n<2 警告；不可估计项写"未估计"，不写成不显著；考虑合并水平（须有依据） |
| 缺失比例高/机制不明 | 输出质量审计、各分析 n 与排除数；说明 listwise 风险；建议多重插补/FIML/敏感性分析（未实现，标未执行） |
| 方差齐性/球形性违背 | 报告诊断；两组 t 自动 Welch；RM/混合用 GG 校正；多因素 Levene 显著仅警告并写入局限；给稳健方法建议 |
| 操纵检验失败 | 如实报告 `passed=false`、方向/污染问题；讨论对后续结果的影响；不删题、不掩饰 |
| 中介样本不足/Bootstrap 有效次数不足 | n<20 报错不执行；<50 警告；有效重抽样 <90% 警告、<2 次报错；不解释不稳定区间 |
| 复杂设计（嵌套/交叉/复杂 RM/CFA/SEM） | 仅方法指导/模板，明确声明未执行；不伪造模型结果 |
| 无 matplotlib/无中文字体 | 跳过交互图或图内用 ASCII 标签，报告注明；统计结果照常交付 |
| 结果与预期相反/不显著 | 如实报告；不 HARKing、不改主结局、不删异常值凑显著；在讨论中给可能原因与局限 |
| 运行报错 | 读 stderr 中文错误；用 `EXP_ANALYSIS_DEBUG=1` 取 traceback 调试；修数据/配置后重跑，不编造结果 |

## 交付验收清单

- [ ] 能力边界已声明：本次哪些是脚本主流程/有限 CLI/仅指导模板；未执行的模型与检验已列出。
- [ ] 数据授权/隐私门禁完成；报告无个体原始行、无绝对本地路径、无原始标识符；输入/输出在工作区受控目录。
- [ ] 方法部分写对脚本实际口径：Type III ANOVA（效应编码）、Brown–Forsythe Levene、方差不齐自动 Welch（两组）、**Holm 成对比较（非 Tukey）**、GG/HF 校正、百分位 Bootstrap、Holm 简单效应；没有把未实现的方法写进方法部分。
- [ ] 有效样本、缺失处理（listwise）、各单元 n、排除原因已报告；缺失 ≥20% 或关键 n 过小有说明。
- [ ] 信度（多题项）、操纵检验（含失败/污染）、方差齐性、球形性（如适用）、模型假设边界均已报告。
- [ ] ANOVA 解释符合决策树：交互显著不解释主效应/低阶交互；边缘显著标注探索性；主效应 3+ 水平有事后比较；报告 F/df/p/效应量/M(SD)/n。
- [ ] 中介：间接效应用 Bootstrap CI（不报 p）；被调节的中介以 Index CI 判定；条件间接效应与 b 路径/中心化/未标准化说明齐全；不把观测数据中介写成因果证明。
- [ ] 关键数字与 `analysis_results.json` 一致（抽查 ≥3 个）；未把不显著写成"无效应"，未把不可估计写成"不显著"，未隐藏不利结果。
- [ ] 交互图（如有）中文/标签/误差棒正常；报告结构完整、可读；局限性/未执行项/软件版本/seed 齐全。
- [ ] 交付物用 `select_artifacts` 发布，最终中文回复给核心发现、关键统计量与风险，不贴原始数据。

## 参考导航

- 7 类设计诊断、能力边界、隐私/缺失门禁、统计假设与降级 → [references/methods-and-design.md](references/methods-and-design.md)
- ANOVA 决策树、简单效应、效应量、操纵检验、APA 报告规范、中介解释、常见错误、写作模板 → [references/analysis-playbook.md](references/analysis-playbook.md)
- config 全字段、CLI 五种模式、输出结构、统计实现口径与已知限制、样例说明 → [references/config-guide.md](references/config-guide.md)
- 可直接仿写的样例 → `assets/sample/`（`analysis_report.md` 与 `analysis_results.json`）

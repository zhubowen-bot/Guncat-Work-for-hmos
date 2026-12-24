# 配置、CLI 与输出契约（exp_analysis.py v2）

本文件是脚本的操作手册：配置字段、五种调用方式、输出 JSON 结构、统计实现口径与已知限制。示例可直接运行：`assets/sample/config.json` + `assets/sample/data.csv`。

## 1. 运行环境与依赖

- Python 3.10+（设备为 CPython 3.12；开发机实测 3.13）。**必需 numpy**（随包）。
- **scipy 可选**：可用时 t/F/χ² 尾概率用 `scipy.stats`；不可用时自动改用脚本内置的正则化不完全 Beta/Gamma 函数（纯 `math`），不依赖 statsmodels / pingouin / pandas / pyreadstat / SPSS。
- 交互图用 **matplotlib**（Agg 后端，随包；缺失或失败只跳过图，不中断统计）。中文字体自动探测；找不到中文字体时图内标签退回 ASCII 变量名/水平编码（报告与 JSON 仍为中文）。
- 数据格式：`.csv / .tsv / .txt / .xlsx / .xlsm`。**不再支持 `.sav`（SPSS）**：会提示先导出为 CSV/XLSX。脚本不联网、不读环境变量 key、不写工作区外。
- 运行方式：先 `extract_skill_assets("experiment-data-analysis")` 释放到 `.skills/experiment-data-analysis/`，再用 `shell` 或 `run_python`：

```bash
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --help
cd <工作目录> && python3 .skills/experiment-data-analysis/scripts/exp_analysis.py config.json
```

路径规则：配置里的 `data_file` 先按当前工作目录（cwd）相对路径解析；找不到时回退到**配置文件所在目录**相对路径；`output_dir` 相对 cwd（默认 `experiment_output`），不存在会自动创建；命令行显式传 `--output-dir DIR` 时覆盖配置里的 `output_dir`（类型1 主流程与 ICC/RM/混合有限 CLI 均适用）。报告中数据文件名只显示相对路径或文件名，不泄露本地绝对路径。

## 2. 配置字段（类型1 主流程）

顶层字段：

| 字段 | 类型 | 必需 | 说明 |
|---|---|---|---|
| `data_file` | string | 是 | 数据文件路径（CSV/TSV/XLSX；见路径规则） |
| `output_dir` | string | 否 | 报告输出目录，默认 `experiment_output`（相对 cwd）；命令行 `--output-dir` 优先 |
| `factors` | object | 是 | 自变量定义，见下；1–4 个（>4 会报错，需简化模型） |
| `scales` | object | 否 | 量表题项：`{量表名: [题项列, ...]}`；自动生成均值列并计算 α |
| `manipulation_checks` | array | 否 | 操纵检验题，见下 |
| `dvs` | object | 是 | 因变量：`{列名或量表名: 显示名}`；每个 DV 各跑一次 ANOVA 决策树 |
| `mediation` | object | 否 | 中介/被调节中介（Model 4/8/12），见下 |

### 2.1 factors（自变量）

```json
"X1": {
  "label": "思考线索",
  "source_col": "思考线索",
  "levels": {"1": 0, "2": 1},
  "level_labels": ["无思考线索", "有思考线索"]
}
```

| 子字段 | 必需 | 说明 |
|---|---|---|
| `label` | 否 | 报告与图中显示名，默认用键名 |
| `source_col` | 否 | 数据中的原始列名（含中文/特殊字符时用）；默认同键名 |
| `levels` | 否 | 原始值→分析编码映射，如 `{"1":0,"2":1}`；0 = 参照/控制组，1 = 实验组。**建议显式写出**，映射外的值按缺失处理并警告；不写时保留原值（适合 3+ 水平数值编码或已是 0/1 的列） |
| `level_labels` | 否 | 与编码后水平**排序**一一对应的显示标签（2 水平即 [0 的标签, 1 的标签]）；缺省用水平值字符串 |

- 编码后水平按数值排序（无法转数值则按字符串）；每个因素至少 2 个有效水平，否则报错。
- 因素原名/键名建议用 `X1`、`X2` 这类不含 `×` 的短名（交互项名称用 × 连接）。
- factors 顺序即报告中的因素顺序：2 因素交互图以 X1 为横轴、X2 为线条；3 因素图以 X1 为横轴、X2 为线条、X3 为分面。

### 2.2 scales（量表）

```json
"scales": {
  "M_拟人化": ["拟人1", "拟人2", "拟人3"],
  "Y_满意度": ["满意1", "满意2", "满意3", "满意4"]
}
```

- 键为量表名（新增列）；值为题项列名数组。量表得分 = 该行**可用题项的均值**（全部缺失 → 缺失）。
- `Cronbach's α` 用题项完整案例（listwise）计算；n_items<2 或完整案例 <3 不计算并注明。α 的 n 与量表得分 n 可能不同，报告会显示。
- 反向计分题须在数据预处理阶段先重编码（脚本不自动识别）。已有均值列可直接作为 dvs/mediation 变量，不必写 scales。

### 2.3 manipulation_checks（操纵检验）

```json
{"iv": "X1", "check_var": "思考过程感知", "label": "机器人呈现了思考过程", "type": "continuous", "expected_direction": "high"}
```

| 子字段 | 说明 |
|---|---|
| `iv` | 对应的自变量键名（必须在 factors 中）；多因素设计下所有 factors 都进入全因素 ANOVA，`iv` 标记目标操纵 |
| `check_var` | 检验题列名（原始数据列） |
| `label` | 报告显示名；缺省用 `check_var` |
| `type` | `"continuous"`（默认）或 `"categorical"` |
| `expected_direction` | 仅单因素 2 水平连续型：`"high"` = 编码 1 组均值应更高；`"low"` = 编码 0 组更高；`null`/省略 = 只检验差异。**建议显式写出** |
| `correct_values` | categorical 必填：`{编码值字符串: 正确答案}`，如 `{"0":"蓝色","1":"橙色"}`（按编码后的水平匹配；键写 "0"/"1"） |
| `correct_threshold` | categorical 可选：正确率阈值，默认 0.80（严格可用 0.90） |

自动方法：单因素 2 水平 → Welch/Student t + 方向；单因素 3+ 水平 → 单因素 ANOVA +（显著时）Holm 成对；多因素 → 对检验题做全因素 ANOVA，判据"目标主效应显著 + 其它主效应不显著 + 交互不显著"；categorical → 各组正确率 + 列联表 χ²。每种结果都带 `passed`（未通过时为 false，原因在 issues/notes/direction_text 中）。

### 2.4 dvs（因变量）

`{"M_拟人化": "拟人化感知", "Y_满意度": "AI满意度"}`：键为数据列或 scales 中定义的量表名；值为报告显示名。每个 DV 独立跑 Levene → Type III ANOVA → 决策树 → 简单效应/主效应/事后 → 单元描述统计。脚本不做跨 DV 多重校正。

### 2.5 mediation（中介 / 被调节的中介）

```json
"mediation": {
  "X": "X1", "W": "X2", "Z": null, "M": "M_拟人化",
  "Y_cols": ["Y_满意度"], "Y_names": ["AI满意度"],
  "n_boot": 5000, "seed": 42
}
```

| 子字段 | 必需 | 说明 |
|---|---|---|
| `X` | 是 | 核心自变量（建议 0/1 编码的分类自变量；量表/连续变量也可，按连续预测变量处理） |
| `W` | 否 | 第一个调节变量；二分类（0/1）或连续列（自动均值中心化）；`null` 表示无 |
| `Z` | 否 | 第二个调节变量；同上 |
| `M` | 是 | 中介变量（量表名或数值列） |
| `Y_cols` | 是 | 因变量列名数组（可多个，各自独立模型；每个结局用其完整案例） |
| `Y_names` | 否 | 对应显示名；缺省同 Y_cols |
| `n_boot` | 否 | Bootstrap 次数，默认 5000；允许 50–50000（<1000 提示探索性；<5000 建议正式报告增加） |
| `seed` | 否 | 随机种子（`numpy.random.default_rng`），默认 42，可复现 |

模型：无 W 无 Z → Model 4；有 W 无 Z → Model 8；有 W 有 Z → Model 12。调节作用于 a 路径（X→M）与 c′ 路径（X→Y）；b 路径（M→Y）固定；不支持仅调 b 的模型。至少 20 个完整案例才执行（<50 给警告）；bootstrap 有效次数 <90% 给警告。

## 3. CLI 模式

```bash
# 类型1：完整分析（写 analysis_results.json、analysis_report.md、可选 interaction_plot.png）
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py config.json

# 只校验配置/数据列/编码，不执行任何统计
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py config.json --check-only

# 类型2：嵌套设计 ICC(1) 诊断（只诊断，不拟合多层模型）
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --icc data.csv --group 班级 --dv 成绩 [--output-dir out]

# 类型4：单因素被试内重复测量 ANOVA（长格式：每被试每水平一行）
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --rm-anova rm.csv --subject 被试 --within 时间 --dv 满意度 [--output-dir out]

# 类型5：单组间 × 单被试内混合 ANOVA（长格式）
python3 .skills/experiment-data-analysis/scripts/exp_analysis.py --mixed-anova mixed.csv --subject 被试 --within 时间 --between 组别 --dv 因变量 [--output-dir out]
```

- 有限 CLI（icc/rm/mixed）把 Markdown 报告打印到 stdout；给 `--output-dir DIR` 时另写 `icc_results.json`+`icc_report.md` / `rm_anova_*` / `mixed_anova_*`（JSON 为清洗后的结构化结果）。类型1 主流程也接受 `--output-dir DIR`：它优先于配置中的 `output_dir`，产物路径以 stdout JSON 的 `output_dir`/`results`/`report`/`plot` 为准。
- 类型1 支持 `--no-plot`、`--plot-lang auto|zh|en`；`--version` 显示版本。
- 退出码：`0` 成功；`1` 配置/输入错误（缺字段、映射后水平不足、文件不存在、变量校验失败等）；`2` 数据格式或依赖错误（.sav、无法读取、numpy 缺失等）；`3` 统计执行错误（空单元、奇异、样本不足、全部 DV 失败等）。错误信息输出到 stderr，中文可读；调试可用环境变量 `EXP_ANALYSIS_DEBUG=1` 打印 traceback（不影响正常结果）。

## 4. 输出结构

类型1 在最终生效的 `output_dir`（命令行 `--output-dir` 优先于配置）写：`analysis_results.json`、`analysis_report.md`、`interaction_plot.png`（≥2 因素且成功时）。

`analysis_results.json` 顶层：

| 键 | 内容 |
|---|---|
| `meta` | 工具/版本、生成时间、数据文件名（相对）、n_rows/n_columns、numpy/scipy 版本、`distribution_backend`、factors（levels/level_labels）、dvs、mediation 配置、alpha、plot_lang |
| `quality` | `n_rows`、`missing`（仅涉及的列：n_missing/pct）、`level_counts`、`warnings` |
| `reliability` | 每个量表：items、n_items、alpha、n_alpha、n_total、interpretation、note |
| `manipulation_checks` | 每个检验题的结果（method、groups/cells、t/F/p/cohen_d/η²p、direction_ok/direction_text、rows/chi2/df、effects/issues、passed） |
| `anova` | 每个 DV：n、n_excluded_missing、levene、anova.effects（term/order/ss/df/ms/F/p/eta_p/sig）、residual、r_squared、adj_r_squared、cells（各单元 label/n/mean/sd）、decision（mode、notes、exploratory、simple_effects、main_effects） |
| `mediation` | model、X/W/Z/M、n_boot_requested、seed、ci、notes、outcomes：[outcome、n、a_path、c_path、interactions、index_of_moderated_mediation、conditional_indirect_effects]；失败时 `{"error": ...}` |
| `artifacts` | 生成的文件（如 interaction_plot） |
| `warnings` / `limitations` | 运行警告与局限/未执行项（报告正文会列出） |

`decision.mode`：`simple_effects`（最高阶交互显著）/ `simple_effects_exploratory`（仅边缘显著交互，探索性）/ `main_effects`（无显著/边缘交互，解释主效应）。某 DV 失败时该 DV 下为 `{"dv","dv_name","error"}`，其它 DV 继续；全部失败才以退出码 3 结束。

**分布后端差异**：`meta.distribution_backend` 为 `scipy.stats` 或 `builtin_incomplete_beta_gamma`。两者在常规自由度下 p 值差异约 1e-8 量级；t/F/χ² 临界值在测试中与已知值比对。更换后端不会改变检验选择与判定阈值。

## 5. 脚本统计实现口径（写方法部分照此写）

- **被试间 ANOVA**：效应编码（sum-to-zero）全因子 OLS，Type III SS = 去掉该项列后 SSE 的减少量；F = (SS/df)/MSE_full；η²p = SS/(SS+SSE_full)；残差 df = n − 参数数。平衡设计下等价于经典 ANOVA；空单元报错；小单元（n<2）警告。
- **Levene**：Brown–Forsythe（组内中位数绝对偏差的 ANOVA）；两组方差齐性 p<.05 时 t 检验自动 Welch（Welch–Satterthwaite df）；多因素/单因素 ANOVA 不自动换 Welch（局限中说明）。
- **事后比较**：基于全模型（或对应模型）误差均方的成对比较；p_raw 来自 t(df_error)；p_adj 用 Holm–Bonferroni（step-down，控制族错误率）；CI 用 Bonferroni 校正临界值 t_{1−α/(2m), df}（m 为该族比较数）。**不用 Tukey HSD**（依赖 statsmodels/pingouin 的 studentized range，本项目不再引入）。
- **简单效应**：焦点因素 2 水平 → 独立样本 t（自动 Welch）+ Cohen's d（合并 SD，Hedges g 另给）+ 均值差 95% CI；3+ 水平 → 各条件单因素 ANOVA（组内误差均方）+ Holm 成对比较；同一焦点因素的多个条件主检验做 Holm 校正（p_adj），据此判断显著性并写入报告。
- **效应量**：η²p（ANOVA/简单效应 F）；Cohen's d = (M1−M2)/pooled SD；Hedges g 小样本校正；配对 d_z = M_diff / SD_diff；信度 α；中介 B/SE/t/p/R²/Index。
- **RM ANOVA**：完整被试宽矩阵；SS_within = n·Σ(level mean − grand)²；SS_error = SS_total − SS_subjects − SS_within；F = MS_within/MS_error；球形性用对比协方差 S = C·Cov(Y)·C′（C 为 Helmert 型正交对比矩阵）：W = det(S)/(tr(S)/p)^p，χ² = −[ν − (2p²+p+2)/(6p)]·ln W，ν = n−1，df = p(p+1)/2−1；ε_GG = tr(S)²/[p·tr(S²)]（截断于 [1/p,1]）；ε_HF = (n·p·ε−2)/[p·(n−1−p·ε)]；校正 p = F 尾概率(F, df1·ε, df2·ε)；p<.05 的球形违背时以 GG p 为决策；k=2 不检验。
- **混合 ANOVA**：split-plot 平方和分解（未加权组均值；被试均值离差在 k 个被试内水平上重复，故被试间两项乘 k）：SS_between = k·Σ n_j(M_j.−M)²；SS_subj(between) = k·ΣΣ(M_i.−M_j.)²；SS_within = N·Σ(M_.l−M)²；SS_between×within = Σ n_j Σ_l (M_jl−M_j.−M_.l+M)²；SS_error(within) = SS_total − 前四项；df：g−1、N−g、k−1、(g−1)(k−1)、(N−g)(k−1)；F_between = MS_between/MS_subj(between)（等价于对被试均值做单因素 ANOVA）；F_within = MS_within/MS_error(within)；F_between×within = MS_between×within/MS_error(within)；球形性用合并组内协方差（ν=N−g）；交互显著（校正后 p<.05）才自动做简单效应：组内=配对比较、组间=各水平两组 t（自动 Welch）或 g>2 单因素 ANOVA + Holm 成对，族内 Holm 校正；并报告校正后 p。极小平方和（< 1e-10·SS_total）按浮点残差归零。
- **ICC(1)**：ANOVA 估计量 (MSB − MSW)/(MSB + (m0 − 1)·MSW)，m0 = (N − Σn_j²/N)/(k−1)；组间 F 检验。
- **中介**：OLS（带截距；`numpy.linalg.lstsq` 用于 bootstrap，`_ols` 用正规方程逆）；a 模型预测项顺序 [X, W, Z, X×W, X×Z, W×Z, X×W×Z]（存在者）；c 模型再加 M；Bootstrap 为重抽样行（case resampling），每次重拟合两个模型，跳过秩不足/非有限解；Index = a_交互 × b；条件间接 = 条件 a × b；CI 为百分位 [2.5%, 97.5%]，Boot SE 为有效 bootstrap 分布的样本标准差（ddof=1）；b 路径不调节；连续 W/Z 中心化并取 ±1 SD。

## 6. 已知限制（必须向用户披露）

- 不插补；listwise 完整案例。不实现多重插补、FIML、IPW、EM。
- 多因素 ANOVA 的 Type III SS 在极端不平衡/空单元下不可靠或不可估计；不自动用 Welch ANOVA/稳健标准误/Bootstrap ANOVA；不自动检验残差正态/离群点/共线性/VIF。
- 不执行 Tukey HSD（已改 Holm 成对）、不执行 Dunnett/计划对比/置换检验/贝叶斯因子/等价性检验。
- 中介仅 Model 4/8/12、单 M、单个/两个调节、连续变量中心化但未标准化、未实现链条/并行多重中介、未实现 BCa、未实现调节 b 路径模型。bootstrap 组间差异/中介模型未包含协变量（可在数据预处理中残差化后自行说明）。
- 不拟合多层/混合效应模型（LMM/HLM）、交叉随机效应、刺激物随机效应、增长曲线、CFA/SEM；仅给方法指导。
- RM/混合只支持单因素被试内、至多一个组间因素；不平衡被试缺失超范围时不处理；未实现多元检验（Pillai）替代。
- 输出为 UTF-8；交互图 PNG 依赖 matplotlib 与字体；无中文字体时图内英文/编码，但控制台与报告仍中文。Windows 控制台下脚本已强制 UTF-8 输出。

## 7. 样例数据说明（`assets/sample/`）

`data.csv` 为**模拟的 2×2 被试间实验数据**（N=100，每格 25；X1 思考线索 无/有，X2 任务类型 机械/人类；虚构，非真实被试），并故意注入 3 个单元格缺失（拟人3 两处、满意4 一处）以演示缺失审计。结果：三个操纵检验通过；M_拟人化与 Y_满意度均出现显著的 X1×X2 交互（M：F(1,96)=11.75, p<.001, η²p=.109；Y：F(1,96)=6.42, p=.013, η²p=.063），决策树进入简单效应；Model 8 被调节的中介 Index=0.59, 95% CI [0.26, 0.94]。脚本对这些数字的复现见 `test/skills-harness/finance_stats_test.py`。`config.json` 为对应配置；`analysis_report.md / analysis_results.json / interaction_plot.png` 为运行产物样例（可重跑覆盖到 `experiment_output/`）：

```bash
cd entry/src/main/resources/rawfile/skills/experiment-data-analysis/assets/sample
python3 ../../scripts/exp_analysis.py config.json          # 输出到 ./experiment_output/
python3 ../../scripts/exp_analysis.py config.json --check-only
```

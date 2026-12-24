---
name: data-analysis
description: >-
  当用户要分析 Excel/CSV/业务数据、核对口径与数据质量、定位指标异动原因，或做漏斗/留存/实验/财务勾稽/投放复盘时使用。
  覆盖确定性计算、证据门禁、可复核结论与交付对账；不用于仅做格式美化、图表美化或单纯生成 HTML 报告。
metadata:
  guncat:
    title: 数据分析与经营复盘
    category: data
    interactive: false
    resources:
      references/data-quality.md: 读取范围、粒度、规则判定器、字段充分性三值逻辑、核心检查与经典陷阱
      references/analysis-methods.md: 定向筛选、异动归因、漏斗、留存、A/B 实验与决策转译方法
      references/financial-diagnostics.md: 财务报表勾稽门禁、现金流审计、融资与稀释估值的最小答案合同
      references/campaign-optimization.md: 投放/运营调参的四条硬停止线、证据表与决策检查用法
      references/excel-report-output.md: Excel/图表/报告/看板产出规范、唯一计算源与多产物对账
      references/guard-schemas.md: 时间窗审计、决策计划、交付合同、指标注册表的 JSON 字段与示例
      scripts/analysis_toolkit.py: 漏斗、两比例/均值/成对 McNemar 检验、SRM、MDE、多重比较校正
      scripts/time_window_audit.py: 直接读 CSV/XLSX 时间列，判定点事件/互不重叠/重叠/累计快照
      scripts/evidence_audit.py: 阈值规则聚合判定、集合交并、合计校验、逐键逐字段对账
      scripts/decision_guard.py: 建议计划门禁（配置证据、时间窗、目标损失、预测证据）
      scripts/final_advice_guard.py: 最终草稿与已通过计划的一致性检查
      scripts/delivery_guard.py: 交付合同检查（文件结构、条目边界、验收项、关键数字四层对账）
      scripts/final_facts.py: 多产物指标注册表校验并生成唯一数字摘要
      scripts/cashflow_audit.py: 现金流 XLSX 的活动小计、净额、期末现金恒等式机械审计
---
# 业务数据分析（data-analysis）

把附件变成**可复核的事实、边界清楚的判断、可执行的下一步**。分析深度服从用户问题：L1 定向查数/规则判定只给口径、结果与证据，不强行写增长故事；L2/L3 才做归因、实验、复盘与建议。本技能负责“算得对、说得住、能对账”；只做格式美化→用 xlsx；只做 HTML 报告→用 data-report；出版级科学绘图→用 scientific-visualization。

## 运行环境与脚本入口

- 设备内原生 CPython 3.12 已内置 **pandas / numpy / openpyxl / scipy / matplotlib**，可直接在 `run_python` 或 `shell` 中写 pandas/openpyxl 分析脚本；本技能的 8 个脚本只用标准库（cashflow 用 openpyxl），在任何环境都能跑。**禁止**再使用旧式数据管道 DSL 或任何平台专用 CLI；数据清洗、转换、统计一律用 `run_python`/技能脚本完成。
- 第一次使用脚本前：`extract_skill_assets("data-analysis")`，得到工作区 `.skills/data-analysis/`；之后在 `shell` 中运行 `python3 .skills/data-analysis/scripts/<脚本>.py ...`。不确定参数先 `--help`。
- 所有脚本：UTF-8 JSON 输出、工作区相对路径、不联网、不依赖环境变量 key；错误信息可读。脚本结果只是确定性证据，**关键命中仍需回查源记录/源单元格**。
- 读取附件：`read_xlsx`（快速 ×）、`parse_document`、或 `run_python` 里 `pandas.read_excel`/`openpyxl.load_workbook`。多 sheet 必须全部列出后判断哪些相关；不要默认只读第一张。

| 你要做什么 | 脚本与子命令 | 典型命令 |
|---|---|---|
| 判断“调整后/最近/突然”的时间窗能否做前后对比 | `time_window_audit.py` | `python3 .skills/data-analysis/scripts/time_window_audit.py data.xlsx --sheet 明细 --start-column 开始日期 --end-column 结束日期 --output audit.json` |
| 阈值/预算/重复类规则判定（总量阈值） | `evidence_audit.py rule-check` | `... evidence_audit.py rule-check --input a.csv b.csv --keys user,month --metric amount --op gt --threshold 50000` |
| 多个关键词集合的交集/并集，判断重叠 | `evidence_audit.py set-audit` | 先写 sets.json；`... set-audit --input data.csv --id id --spec sets.json` |
| 校验“合计 = 分项之和” | `evidence_audit.py reconcile` | `... reconcile --spec totals.json` |
| 交付表与源表逐键逐字段对账 | `evidence_audit.py record-reconcile` | `... record-reconcile --source src.csv --output art.csv --keys id --fields amount,status` |
| 漏斗转化率、流失量、瓶颈步骤 | `analysis_toolkit.py funnel` | `... analysis_toolkit.py funnel 曝光=10000 点击=3200 加购=890 下单=210` |
| 独立两组比例/均值/SRM/MDE | `analysis_toolkit.py ab_rate / ab_mean / srm / mde` | `... ab_rate --nA 1000 --xA 120 --nB 1000 --xB 135 --ratio 1:1` |
| 成对二元实验（精确 McNemar + 配对 Bootstrap） | `analysis_toolkit.py ab_paired_binary` | `... ab_paired_binary --both_correct 100 --treatment_only 20 --control_only 15 --both_wrong 10` |
| 多重比较校正（Holm 默认） | `analysis_toolkit.py p_adjust` | `... p_adjust --pvalues 0.012,0.034,0.2 --method holm` |
| 现金流 XLSX 勾稽审计 | `cashflow_audit.py` | `... cashflow_audit.py 现金流量表.xlsx --output audit.json --markdown-output anomalies.md` |
| 建议计划进入答案前自检 | `decision_guard.py` | `... decision_guard.py plan.json`（PASS 才可进入建议） |
| 最终草稿与通过的计划一致性 | `final_advice_guard.py` | `... final_advice_guard.py draft.md plan.json` |
| 交付文件/条目/验收项检查 | `delivery_guard.py` | `... delivery_guard.py --contract delivery_contract.json --request task_request.txt` |
| 多产物最终数字摘要 | `final_facts.py` | `... final_facts.py --registry metric_registry.json` |

## 七个强制决策门

命中即执行，不能只在答案末尾补一句 caveat。它们优先于领域方法。

1. **先冻结交付合同**：逐句扫描用户请求，把数量/范围/文件名/sheet 名/字段名/条目边界等字面约束登记进 `delivery_contract.json` 的 `acceptance_items`（quote 必须逐字来自用户原话，可用 `--request` 校验）。有文件交付时同时登记 `files`（结构期望）与 `claims`（关键数字四层：source_value / computed_value / artifact_value / summary_value）。交付前运行 `delivery_guard.py`；失败修源数据/计算/产物后重跑。
2. **变化任务先验时间窗再找断点**：出现“调整后、上线后、最近、突然、这几天”等，必须先对每个相关源表运行 `time_window_audit.py`，由脚本判定 `point_events / non_overlapping_periods / overlapping_periods / cumulative_snapshots / unknown`。只有点事件或互不重叠、样本充分的期间才能构造环比、前后对比、日均变化；重叠窗口或累计截至快照只能报告覆盖范围与静态结构，不得拆成独立单日、按开始/结束日相加或做动作前后归因。动作时间必须来自用户陈述、变更日志或配置记录，不能由对象名称/创建时间推定。原生粒度须由数据字典或完整周期结构证实，不能凭文件名/首尾日期/行数推定。
3. **缺字段就拆“确定与未知”**：复合条件缺少必要谓词字段时，用三值逻辑分别报告可证真命中、可证伪不命中、未知量及严格总数区间；不能把未知当 0，也不能给出唯一精确总数除非字段齐全且范围完整。代理字段/行为链只能另列“扩展口径”并写明替代规则，不得改名成用户原集合。只有规则/字典/显式状态字段定义资格时才能构造资格集合，未定义时默认用户范围内全部记录为全集。
4. **建议必须过目标与护栏检查**：写出主目标与成本/利润/合规/安全等护栏；削减、停投、否定、下架或大幅调价前，量化它对全部主目标的贡献（未知写 unknown），检查替代承接与净影响。实际配置未知→只给取数项、非数值条件式分支与定幅方法，不给绝对值/百分比调参；高影响动作降级为保留对照、分阶段、可回滚的小试。拟议动作先写 `plan.json` 过 `decision_guard.py`，成稿再过 `final_advice_guard.py`，并把通过检查的草稿全文作为最终回答（需缩短就先改草稿再重跑）。
5. **重大事实必须进入答案**：计算/核验中发现会改变主数字、口径、可信度、归因或行动的异常，建立“发现 → 原值 → 重算/证据 → 影响”台账并逐项披露。无关或仅候选的小问题留内部；候选多行组数不得替代最终违规数进入执行摘要。
6. **成对二元实验必须运行匹配判定器**：先按稳定配对键构造完整配对，审计标签枚举、缺失、重复、不一致对；每个主比较实际运行 `analysis_toolkit.py ab_paired_binary`，报告四格计数、两侧成功率、绝对/相对差、精确双侧 McNemar p、配对 Bootstrap 区间（含重复次数与种子）。同一决策族多个检验再运行 `p_adjust`（默认 Holm），正文同时给原始与校正后 p，决策用校正后结果。缺任一项不得声称显著、稳定、可复现或建议上线。
7. **多产物先建唯一计算源**：同一分析生成多个文件/sheet/正文摘要时，先定义稳定业务键、规范字段 ID、统一情景参数表和唯一计算结果表；所有产物从该表生成，禁止按行号拼接、重新手抄源表或各自独立计算。交付前按“权威源值 → 规范计算值 → 最终产物回读值 → 摘要值”逐键逐字段对账；把四层写入 `metric_registry.json`，运行 `final_facts.py` 生成唯一数字摘要——最终回复的关键数字只能逐项复制该输出，不得再凭记忆换算。源表已有同名指标时以源字段为主口径，并用 `claims.authority=source_field` + `source_lookup` 让脚本回读源文件；另算的辅助比率必须另起名称并写明分子分母。

**校验失败修复原则**：修源数据处理、计算或最终产物后重跑；证据不足时把对应结论降级为“无法判断/待补证”，不能改口径迁就校验，也不能删掉验收项绕过。领域引用里的“硬停止线/最低答案合同”优先级高于满足用户格式或精确度要求。

## 工作流

### 0. 路由：先读必要引用，再动数据

| 任务特征 | 必读 references |
|---|---|
| 重复/阈值/状态/字段充分性/表头/汇总行/埋点/SRM | `references/data-quality.md` |
| 定向筛选、指标异动归因、漏斗、留存、A/B 实验、决策转译 | `references/analysis-methods.md` |
| 利润表/资产负债表/现金流量表/融资/偿债/估值/从报表诊断资金成本毛利 | `references/financial-diagnostics.md`（先读后算；现金流 xlsx 必须跑 cashflow_audit.py） |
| 广告投放/搜索词/竞价/预算/否定/运营控制参数 | `references/campaign-optimization.md`（四条硬停止线） |
| Excel/图表/报告/看板/多产物对账 | `references/excel-report-output.md` |
| 要写 decision_guard / delivery_guard / final_facts / time_window 的 JSON | `references/guard-schemas.md` |

同时命中多个领域则全部读取；引用读取失败时继续按本文件最低门禁完成可做部分，并披露缺失影响。

### 1. 输入门：先确认“能判断什么”

- 在内部拆解验收项：对象、时间窗、业务键、指标、方向、边界、规则来源。建立逐附件读取回执：文件名/类型 → 成功或失败 → 实际读到的 sheet、页、时间范围或关键字段；失败或未读取的附件不得进入结论，并说明它影响哪些结论。
- 规则解释优先级固定：**用户明确规则 > 附件说明/数据字典 > 可观察字段和值 > 领域惯例 > 分析假设**。
- 先建字段台账：`field_id → 来源附件/sheet/列 → 类型 → 单位 → 期间 → 粒度 → 聚合规则 → 空值规则`；日期、人员、分类纵向合并时按 merge range 恢复左上角锚点值并保留原始行号，禁止无边界 `ffill` 或按 DataFrame 索引重建日期；读取口径冲突时以原始单元格/合并范围复核，不挑“更顺眼”的结果。
- 汇总行（合计/总计/小计/Total）不得与明细重复参与同一次聚合：有明细时把汇总值留作回验基准，无明细时才直接使用并标明无法下钻。
- 多附件/多 sheet 先判断血缘：原始记录、签批/汇总、导出/中间表之间先按稳定键、记录数、粒度、版本、时间范围、公式判断权威源；仅同粒度且确认互斥的分区可机械加总；重叠来源按稳定键去重或版本化；不同粒度分别报告覆盖数。

### 2. 质量门：粒度 → 判定器 → 字段充分性

1. **粒度**：一行代表什么（用户/事件/用户×天/订单）？用候选主键查多行，仅标为候选重复组；多行可能是合法拆分/事件/状态流水，不自动等于重复或违规。粒度未确认前任何聚合不可信。
2. **规则判定器**（先识别规则约束对象）：
   - 记录唯一性规则（每业务键只能一条）→ `COUNT(*) > 1` 判违规；
   - 总量阈值规则（每业务键指标总量 ≤/> T）→ 先按业务键 `SUM(metric)`，再比较阈值；拆多行但聚合未越界仍合规；
   - 生命周期/状态规则 → 按时间与显式状态证据闭合事件链，多行/相邻行不证明状态变化；
   - 两种解释都实质改变结论且证据无法排除时，并列两种结果、成立条件与待确认规则，不预设主次。
   非平凡、多文件、高风险或需批量复算的阈值任务用 `evidence_audit.py rule-check`，并回查源行证据。
3. **三值逻辑**：检查结论所需字段是否存在；缺字段的复合条件输出“确定命中/确定不命中/未知 + 总数区间”。零命中只有在必要字段齐全且读取范围完整时才可报告。
4. **核心检查**（按数据形态选做）：完整性（缺失率、按天/分段缺失趋势、哨兵值）、唯一性、有效性（类型/时间范围/枚举/数值范围）、一致性（跨字段、单位币种、冗余字段）、时效性（最新日期、末尾分区是否完整）、体量形态（按天行数断崖、维度占比突变）。严重度分 Critical/High/Medium/Low，只有影响本题口径/结论/可信度的异常才进答案。

### 3. 计算与判定

- **每个比率先写语义、分子、分母、统计粒度**，名称与真实分子分母一致；源表已有可直接使用的日均/单价/净额/汇总率时优先读直接字段，不得用总量除以猜测天数或另一套分子分母反推同名值。只有直接字段缺失且期间边界有证据时才反推，并标为派生口径。
- **指标异动归因**：先复现被质疑的数字并对齐口径 → 判定时间窗（门 2）→ 对齐动作与断点（动作来自用户/日志/配置，方向与时滞须合理；时间吻合只提高候选优先级）→ 选模式（趋势变化/尖刺事故/头部贡献者/口径对账）→ 有条件分解：
  - 加法指标：分段贡献率 = (本期_i − 基期_i) / (本期总 − 基期总)，全部分段贡献率之和应 ≈ 100%，否则分段不完备；
  - 率指标：先拆分子/分母变化；仅当分段完备、分母一致且能回算总变化时做 mix-shift：总率变化 = Σ(占比变化_i × 基期率_i) [结构效应] + Σ(本期占比_i × 率变化_i) [组内效应]；
  - 再排查埋点/发版/回填/去重口径变更；只有贡献已算且分段完整才称“主因”，否则给“候选原因 + 证据 + 待补数据”。
- **漏斗**：定口径（分析单位：用户/订单/会话/线索；转化窗口；是否严格顺序）→ 算逐步转化率与累计转化率 → 同时报告“转化率最低的步”和“绝对流失最大的步”（可能不同）→ 按渠道/平台/新老用户拆维度比较（绝对差+相对差）→ 看瓶颈步骤趋势。用 `analysis_toolkit.py funnel`。
- **留存/Cohort**：定义 cohort 依据、留存行为、严格日留存还是滚动留存；算三角矩阵，未到期不当流失；横读衰减曲线、竖读同期对比、对角读自然日异常；小 cohort 报规模，不做规模加权误导。
- **实验**：先识别设计（独立分流/成对/重复测量/聚类）。SRM 只适用于已知预期随机分流比例的设计；成对设计不做 SRM。独立两组率用 `ab_rate`、均值用 `ab_mean`、成对二元用 `ab_paired_binary`、不显著时用 `mde` 说明能排除多大效应。完整报告：绝对差、相对差、区间、p、样本量、主指标与护栏、多重比较；显著≠业务价值，不显著≠无效果；分段/小样本结果只用于产生假设。
- **财务**：涉及报表先做最低勾稽（明细→小计→净额/期末额），现金流 xlsx 必须跑 `cashflow_audit.py` 并把 `anomalies.md` 异常表原样纳入答案；毛利率/现金/融资/稀释等见 `references/financial-diagnostics.md` 的最小答案合同。
- **决策转译**：拿到数字后过规模（占大盘%）、动量（变好/变坏/加速）、集中度（定点可解 vs 广谱）、可行动性；最后落到做什么、如何验证、还缺什么数据。预期收益必须可追溯基数、已验证响应/可比证据、改善幅度依据与公式（多行动去重）；只有假设时只能写“若 X，则 Y”的敏感性情景，不得称为预计收益、潜力或承诺目标。

### 4. 决策与建议（L2/L3 或用户明确要建议时）

- 先写主目标与护栏，再枚举动作。每个动作记录：对象与身份是否已知、当前实际配置是否已知、动作类型/方向、幅度依据（实际配置/用户风险预算/平台最小步长/同对象历史响应/既有实验）、执行状态（verify/conditional/immediate）、触发条件、观察周期与回滚条件。
- 四条硬停止线（详见 `references/campaign-optimization.md`）：配置证据门、目标损失门、归因隔离门、预测证据门。削减重要贡献来源且主目标已受损时：量化贡献（未知=unknown）、给出净影响证据、替代承接验证前置（before_reduction）、条件式而非立即。
- 拟议动作写入 `plan.json` → `decision_guard.py` 返回 PASS；最终草稿写 Markdown → `final_advice_guard.py` 返回 PASS。校验日志不展示给用户，草稿全文作为最终回答。JSON 字段见 `references/guard-schemas.md`。
- 区分“直接阻断”（法律/安全/欺诈/用户明确禁止，需可追溯证据）与“建议动作”；对明确违规可直接阻断，不受保留贡献来源约束。

### 5. 产出与对账

**输出结构按任务深度选择**（详见 `references/excel-report-output.md`）：

- **L1 定向任务**：口径 → 主结果/最终计数 → 无法判断项（缺失字段）→ 延伸/代理口径（如有）→ 数据说明（源表、sheet、行、规则）。不强制图表、行动计划或收益测算。候选重复数/候选多行数只在用户问或口径差异会改变结论时单列，并明确不等于违规数。
- **L2/L3 分析/复盘**：结论（2-4 条，每条加粗开头直接回答）→ 关键数字表（现值、环比/同比、差距）→ 分析主体（按发现组织，每节一句 takeaway，图/表+解读）→ 数据说明（来源、口径、时间窗、质量异常及影响）→ 建议与验证（做什么、如何验证、缺什么数据）。证据不足项写“无法判断 + 缺失证据”，不省略。
- 正式文件：
  - Excel：说明/原始数据/计算/Dashboard 分职责；数字、百分比、日期存类型化数值；公式可审计（假设放独立单元格、同列公式一致）；冻结首行首列、列宽足够；交付前用 openpyxl 重新打开回读非空记录、公式、图表对象并对账；禁止把 `#REF!/#DIV/0!/#VALUE!/#N/A` 留在交付物中。
  - 图表：按表达目的选型（趋势→线、分类对比→柱、构成随时间→堆叠面积、部分-整体→堆叠柱/≤5 类饼、分布→直方图/箱线、关系→散点、cohort→热力、逐级流失→漏斗/阶梯、可加总增量→瀑布）；每图配一句“图说明是什么、文字说明意味着什么”；标题中性、副标题写口径；柱/面积从 0 基线，截断轴显式标注；默认禁用双轴；配色克制，正负值不依赖红绿。
  - 多产物：先建唯一计算结果表与参数表 → 生成产物 → 逐个重新打开回读（xlsx 读业务键/字段/公式缓存；docx 核对必答章节/关键数字/末尾；md/html 读回关键数字）→ 源表已有字段用 `source_lookup` 回读 → `metric_registry.json` + `final_facts.py` → 最终回复仅复制其输出数字。
  - `delivery_guard.py` 通过后再交付；验收项每条都要有最终文件证据。

### 6. 交付前自检

- [ ] 用户每个验收项都有“结论 + 证据”或“无法判断 + 缺失证据”；会改变数字/口径/可信度/行动的发现已逐项进入答案。
- [ ] 关键数字可追溯：源字段/可复算公式/显式情景假设；同一数字在摘要、正文、图表、表格、回复中一致。
- [ ] 分项之和 ≈ 合计；比率在 0-100%（或明确为倍数）；合计行未重复计入；合并单元格/错位/单位/期间已核对。
- [ ] 分类加总、分段贡献和、月/日聚合约 100% 或 100%；率指标已区分结构效应与组内效应；相关未写成因果，单一时间吻合未写成主因。
- [ ] 时间窗语义经过脚本审计；重叠/累计快照未用于环比或前后归因。
- [ ] 实验报告含设计、样本量、四格表/区间/p、多重比较与护栏；成对实验未误用独立两比例或 SRM。
- [ ] 建议经过目标/护栏反向检查与 predict 证据门；实际配置未知未给数值化调参；条件式动作未改成立即执行；草稿全文与通过 `final_advice_guard.py` 的版本一致。
- [ ] 多产物完成四层对账；`final_facts.py` 通过；最终数字摘要与产物、回复逐项一致。
- [ ] 有文件交付时 `delivery_guard.py` 通过；实际生成并回读产物，未以“计划生成/预览”代替完成。

## 参考文件导航

- `references/data-quality.md`：读前/读中/读后质量门、三值逻辑、严重度、经典陷阱（合计行、半张表、合并单元格、join 放大、幸存者偏差、不完整周期、分母漂移、平均的平均、时区、选择偏差、辛普森悖论）。
- `references/analysis-methods.md`：定向筛选、异动归因四模式与贡献/mix-shift 公式、漏斗、留存、A/B 实验细则（含成对二元实验最低合同）、决策转译。
- `references/financial-diagnostics.md`：财务勾稽最低门禁、现金流脚本、融资/稀释估值推导与最小答案合同。
- `references/campaign-optimization.md`：投放/运营调参的四条硬停止线、动作证据表、决策计划字段、最终草稿门。
- `references/excel-report-output.md`：工作簿工程、图表选型、报告/看板结构、唯一计算源与多产物对账、交付自检。
- `references/guard-schemas.md`：五个守卫/审计脚本的 JSON 字段表与可直接改用的示例。

脚本输出都是确定性证据；引用文件与主文件冲突时，以本文件的输入门、推理门、输出门为准。

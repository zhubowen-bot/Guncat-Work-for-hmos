# 财务假设、模型输入与读结果

用于填写/修改 `plan_assumptions.json`、运行 `business_plan_model.py`、核对输出、向投资人披露假设与失效条件。**模型输入是唯一事实源**；正文、表格与模型输出必须一致。模型输出是基准情景假设下的确定性测算，不是预测保证，也不构成投资、融资或估值建议。

## 1. 脚本与命令

先调用工具 `extract_skill_assets("business-plan")` 把脚本与示例假设释放到工作区 `.skills/business-plan/`，再运行：

```bash
python3 .skills/business-plan/scripts/business_plan_model.py --help
python3 .skills/business-plan/scripts/business_plan_model.py --input plan_assumptions.json --format json --output plan_model.json
python3 .skills/business-plan/scripts/business_plan_model.py --input plan_assumptions.json --format markdown --output plan_model.md
```

- 纯标准库、确定性、不联网、只读写本地工作区文件（按给定路径）；默认 JSON 打印到 stdout；`--format markdown` 输出可粘贴的表格版；`--output PATH` 写文件（父目录自动创建）；已存在需 `--force`；**输出不能与输入同路径**。输入支持 UTF-8（可带 BOM）。校验失败退出码 2，stderr 输出 `ERROR: 字段路径: 原因`，不产生输出文件。
- 示例输入：`assets/sample_assumptions.json`（虚构示例，**不是真实预测**）。建议先复制为 `plan_assumptions.json`，只改假设值；不要把示例数字直接写进真实 BP。
- 输入字段严格校验：出现未知字段会报错并列出允许字段（防拼写错误被静默忽略）；金额单位由 `meta.unit` 声明，脚本内不做币种/单位换算。

## 2. 输入字段（`plan_assumptions.json`）

顶层只允许：`meta`、`market`、`unit_economics`、`revenue`、`costs`、`working_capital`、`capex`、`da`、`tax_rate`、`starting_cash`、`minimum_cash`、`financing`、`sensitivity`。

### 2.1 meta（必填）

| 字段 | 类型/约束 | 说明 |
| --- | --- | --- |
| project | 非空字符串 | 项目/公司名 |
| currency | 非空字符串 | 如 CNY、USD；全模型同一币种 |
| unit | 非空字符串 | 金额单位，如 万元、百万元；所有金额字段同单位 |
| start_year | 整数 1900–2200 | 测算首年；后续年份 = start_year + i |
| years | 整数 3–5，默认 3 | 预测年数；未提供时记入 `defaults_applied`；所有按年列表长度须等于 years |
| as_of | 字符串，可选 | 输入基准日，如 2026-12-24；建议填写 |
| notes | 字符串，可选 | 数据版本/口径/免责说明；示例应写明虚构 |

### 2.2 unit_economics（必填）

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| arpu_annual | > 0 | 每客户每年收入（同 unit）；客户模式驱动收入，直接模式仅用于单位经济 |
| gross_margin | 0 < x < 1 | 毛利率；与 COGS、单位经济共用同一假设 |
| cac | > 0 | 单客获客成本（同 unit） |
| annual_churn_rate | 0 < x < 1 | 年客户流失率（logo churn），同时驱动客户数与 LTV |
| targets.ltv_to_cac_min | > 0，可选，默认 3.0 | 参考门槛，非行业法规；默认记入 `defaults_applied` |
| targets.cac_payback_months_max | > 0，可选，默认 18 | 参考门槛（月）；默认记入 `defaults_applied` |
| notes | 字符串，可选 | 口径说明（ARPU/COGS/CAC 含哪些） |

### 2.3 revenue（必填，二选一模式）

**客户驱动**（`mode: "customers"`）：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| starting_customers | ≥ 0 | 首年期初活跃客户数 |
| new_customers | 数字或长度=years 的列表，≥ 0 | 每年新增付费客户数；标量会展开到每一年 |
| notes | 可选 | 获客依据/渠道/验证动作 |

**直接收入**（`mode: "direct"`）：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| revenue_path | 数字或长度=years 的列表，≥ 0 | 直接给定各年营业收入（同 unit）；不测算客户数 |
| notes | 可选 | 收入依据 |

### 2.4 costs（必填）

`costs.opex` 为非空对象：键 = 费用科目名（如 `rd`、`sales_marketing`、`ga`，可中文），值 = 数字或长度=years 的列表，均 ≥ 0（同 unit）。各科目独立列出，总费用 = 各科目之和。至少一个科目；不要把所有费用合成一个“总费用”而失去结构。COGS 不在 opex 中，由 `gross_margin` 推出。

### 2.5 working_capital（可选，默认全 0）

| 字段 | 约束/默认 | 说明 |
| --- | --- | --- |
| receivable_days | ≥ 0，默认 0 | 应收天数（DSO）；应收 = 营业收入 × 天数 ÷ 365 |
| inventory_days | ≥ 0，默认 0 | 存货天数；存货 = 营业成本 × 天数 ÷ 365 |
| payable_days | ≥ 0，默认 0 | 应付天数；应付 = 营业成本 × 天数 ÷ 365 |
| starting_nwc | 有限数字，默认 0 | 首年期初净营运资本 |

默认值逐项记入 `defaults_applied`。ToB 账期/预收/库存会显著影响现金流；不要为简化而全部留 0 却不说明。模型不含递延收入/合同负债与预收款，年付/预收对现金的改善需在正文另作说明。

### 2.6 capex / da（可选，默认各年为 0）

- `capex`：数字或长度=years 列表，≥ 0（资本开支，同 unit）。
- `da`：数字或长度=years 列表，≥ 0（折旧与摊销，同 unit）。模型不滚动固定资产/累计折旧，仅按输入值扣减 EBIT 并在现金流中加回；若 da 与 capex 长期不匹配，需在正文说明资产/摊销政策。
- 未提供时记入 `defaults_applied`。

### 2.7 税与现金（必填）

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| tax_rate | 0 ≤ x ≤ 1 | 所得税率；以 EBIT 为基数，亏损无限期结转、无抵扣上限（简化） |
| starting_cash | ≥ 0 | 首年期初现金（同 unit） |
| minimum_cash | ≥ 0 | 最低现金安全垫；低于此值时按融资缺口补足 |

### 2.8 financing（可选）

`financing.planned_equity`：数字或长度=years 列表，≥ 0，默认全 0。表示计划/已确定的股权融资到账（同 unit）；未提供时默认 0 并记入 `defaults_applied`。模型不含债务、利息、可转债、补贴、政府补助、期权行权等其他融资现金流；这些若重要，需在正文单列或在模型外补充，不混入 `planned_equity` 而不说明。

### 2.9 sensitivity（可选）

| 字段 | 默认 | 含义 |
| --- | --- | --- |
| revenue | ±0.10（±10%） | 客户模式调 ARPU ×(1±d)；直接模式调 revenue_path ×(1±d) |
| gross_margin | ±0.05（±5.0pp） | 毛利率加减 5 个百分点 |
| opex | ±0.10（±10%） | 每个费用科目 ×(1±d) |
| new_customers | ±0.20（±20%） | 客户模式：每年新客数 ×(1±d)；直接模式不使用 |
| churn_pp | ±0.05（±5.0pp） | 客户模式：年流失率加减 5 个百分点；直接模式不使用 |

- 步长必须 > 0；若毛利率/流失率加减步长后超出 (0,1)，脚本报错并提示调小步长。未提供的记入 `defaults_applied`（直接模式下未使用的 new_customers/churn_pp 不记默认值）。
- 敏感性是**单变量**情景：每次只动一个驱动、其他假设不变；不是概率预测、不是乐观/悲观上下限。用于识别关键假设、失效边界和需要优先验证的变量。

### 2.10 market（可选）

结构见 `references/evidence-and-market.md` 第 2.4 节：`tolerance`（默认 0.20）、`tam`、`sam`、`som`（`share_of_sam` 和/或 `bottom_up`）、`bottom_up_sam`（可选）。每个块需要 `source`（非空）；`evidence` 取 `fact/estimate/assumption`（缺省为 `unspecified` 并在输出标“未标注”）。不提供 market 时不测算市场规模，markdown 会明确写“未提供 market 输入”。

## 3. 计算公式（确定性、可复算）

1. **客户与收入（customers）**：每年 `流失客户 = 期初客户 × 年流失率`；`期末 = 期初 − 流失 + 新客`；`平均活跃客户 =（期初 + 期末）÷ 2`；`营业收入 = 平均活跃客户 × ARPU`；下年期初 = 上年期末。该处理隐含新客与流失在年内均匀发生，不是逐月现金流模型。
2. **direct**：营业收入 = `revenue_path`。
3. **收入增长** `revenue_growth`：首年为 null；后续 =（本年 − 上年）÷ 上年（比率为小数：1.5667 表示 156.7%；上年为 0 时为 null）。
4. **毛利**：`COGS = 营业收入 ×（1 − 毛利率）`；`毛利 = 营业收入 − COGS`；毛利率序列 = 毛利 ÷ 营业收入（收入为 0 时为 null）。
5. **费用与利润**：`运营费用合计 = Σ 各 opex 科目`；`EBITDA = 毛利 − 运营费用合计`；`EBIT = EBITDA − 折旧摊销`。
6. **税与净利**：维护亏损结转余额 `loss_cf`（期初 0）。若 `EBIT > 0`：`抵扣额 = min(loss_cf, EBIT)`，`应税所得 = EBIT − 抵扣额`，`loss_cf −= 抵扣额`，`所得税 = 应税所得 × tax_rate`；否则 `应税所得 = 0`、`所得税 = 0`、`loss_cf += −EBIT`。`净利润 = EBIT − 所得税`。输出 `taxable_income`、`taxes`、`net_income`、`loss_carryforward_end`。
7. **营运资本**：`应收 = 营业收入 × receivable_days ÷ 365`；`存货 = COGS × inventory_days ÷ 365`；`应付 = COGS × payable_days ÷ 365`；`NWC = 应收 + 存货 − 应付`；`ΔNWC_t = NWC_t − NWC_{t−1}`（首年减 `starting_nwc`）。
8. **现金流**：`经营现金流 CFO = 净利润 + 折旧摊销 − ΔNWC`；`自由现金流 FCF = CFO − 资本开支`。（假设无其他非现金项目/非经营损益；实际经营中股权激励、减值、利息等需另行列示或调整。）
9. **现金与融资缺口**：`计划融资后现金 = 上期期末现金（首年 starting_cash）+ FCF + planned_equity`；若低于 `minimum_cash`，`当年融资缺口 = minimum_cash − 计划融资后现金`，`期末现金 = 计划融资后现金 + 当年融资缺口 = minimum_cash`；否则缺口 0，期末 = 计划融资后现金。下年期初 = 上期期末（含补足额）。
10. **汇总**：`累计融资缺口 = Σ 各年缺口`；`计划股权融资合计 = Σ planned_equity`；`外部融资总额（计划融资+缺口合计） = 计划股权融资合计 + 累计融资缺口`。`cash_before_planned_financing` 为加计划融资前现金（仍用上期补足后期末现金作期初）。
11. **单位经济**：见 `business-model-and-unit-economics.md` 第 3.1 节。`年单客毛利 = ARPU × 毛利率`；`平均生命周期 = 1 ÷ 年流失率`；`LTV = 年单客毛利 ÷ 年流失率`；`LTV/CAC = LTV ÷ CAC`；`回收期（月） = CAC ÷（年单客毛利 ÷ 12）`。
12. **敏感性**：按 2.9 改一个驱动后重新执行上述 1–11；输出四个指标：`final_year_revenue`（末年营业收入）、`final_year_ebitda`（末年 EBITDA）、`cumulative_fcf`（各年 FCF 之和）、`total_funding_gap`（累计融资缺口）；每行同时给 `scenario` 与 `delta_vs_base`。顺序固定为：revenue −/+、gross_margin −/+、opex −/+、new_customers −/+、churn −/+（后两项仅客户模式）。

**舍入**：输出 JSON 中浮点数统一保留 4 位小数（金额 0.0001 unit、比率 0.0001）；Markdown 金额显示 2 位小数、百分比 1 位小数，尾差由四舍五入造成。请以 JSON 值为准，不在正文手改造成不一致。

## 4. 输出结构（`plan_model.json`）

- `schema_version`、`meta`（含 as_of/notes）、`disclaimer`（必须保留到 BP）。
- `assumptions`：规范化后的全部输入（含默认值、market）——审计用。
- `defaults_applied`：本次运行时用到默认值的逐条说明；**非空时必须在 BP 的关键假设/附录中披露**；示例应尽量显式填全关键假设使其为空或仅剩参考门槛。
- `market`（null 或对象）：`tolerance`、`tam{value,total_market_value,segment_share,source,year,evidence,notes}`、`sam{value,geo_share,served_share,...}`、`som{value,method,share_of_sam,computed_share_of_sam,bottom_up,bottom_up_value,...}`、`bottom_up_sam`、`checks[]`（`check,title,primary,alternative,diff_pct,tolerance_pct,status,note`；末年收入检查含 `ratio`）。
- `unit_economics`：`inputs`、`targets`、`derived`、`checks[]`、`formula`、`note`。
- `forecast`：`years`、`customers`（customers 模式为数组 {begin,churned,new,end,average}，direct 为 null）、`revenue`、`revenue_growth`、`cogs`、`gross_profit`、`gross_margin_series`、`opex`、`total_opex`、`ebitda`、`ebitda_margin`、`da`、`ebit`、`taxable_income`、`taxes`、`net_income`、`loss_carryforward_end`、`receivables`、`inventory`、`payables`、`nwc`、`delta_nwc`、`cfo`、`capex`、`fcf`（各年列表与 years 对齐）。
- `financing`：`starting_cash`、`minimum_cash`、`planned_equity`、`planned_equity_total`、`cash_before_planned_financing`、`cash_after_planned_financing`、`funding_gap`、`ending_cash`、`cumulative_funding_gap`、`total_external_financing_required`。
- `sensitivity`：`steps`、`base`（四个指标）、`rows[]`（字段：`driver`、`label`、`delta`、`change`、`scenario`、`delta_vs_base`）。
- `warnings`：自动警示（市场 checks attention、末年收入 > SOM、单位经济未达参考门槛、融资缺口 > 0）；**为空不等于假设合理**，仍需人工复核。
- `method_notes`：公式、口径与限制说明；写 BP 的假设/口径章节时可直接引用其意，不要删掉限制只留结论。

## 5. 如何读结果、写进 BP

1. **先看模型校验与 warnings**：市场 checks（SAM/SOM 交叉、SOM≤SAM、末年收入 vs SOM）、单位经济 checks、融资缺口；逐个决定“解释、调整假设、补验证动作”。不能带着 attention 不解释就写“财务健康/市场空间充足”。
2. **业务量级自检**：末年收入与 SOM 不矛盾；新增客户数 × CAC 与销售市场费用量级是否自洽（模型不自动联动，需人工核对）；收入增长与产能/渠道/招聘计划匹配；毛利率/费用率变化能落到价格、交付成本或规模效应上，不写“效率提升”了事。
3. **现金流与融资缺口**：看 `fcf` 哪年转正、`ending_cash` 是否始终 ≥ `minimum_cash`、`cumulative_funding_gap` 与 `planned_equity_total`。把“需要补足的累计缺口”与“计划融资/本轮融资金额”对齐；资金用途（研发/销售/交付/营运资金/储备）按里程碑拆分，合计与融资额一致；若用户给定融资额与缺口差距大，指出并给调整建议（降费用/调节奏/增加融资/调整假设），不擅自改用户给定金额。
4. **单位经济**：LTV/CAC、回收期与参考门槛；异常健康或异常差先复核口径；CAC 与 opex 销售市场费用的口径关系写清，避免“LTV 好看但现金流永远为负”。
5. **敏感性**：找出让 EBITDA/FCF/融资缺口变化最大的 2–3 个驱动，写进“关键假设与风险/失效条件”：例如“收入低于基准 10% 或毛利率低 5pp 时，累计缺口从 X 增至 Y，需要提前融资或压缩费用”。不要只贴敏感性大表而无解读；也不要把单变量结果当概率或上下限。
6. **失效条件与验证动作**：每个关键假设写“当前值 → 依据/等级 → 何时失效 → 验证方式/负责人/时间点” → 与里程碑和融资用途挂钩。基准情景不是承诺；正文用“在……假设下”“若……则……”表述。
7. **情景分析（建议至少做基准+保守压力）**：复制假设文件，改上游驱动（收入增长、毛利率、CAC/费用、回款天数、融资节奏）重跑，保留每个情景的假设文件与输出；BP 正文用基准表，附录/敏感性章节给保守/进取情景与触发条件。不同情景之间标明“仅为假设情景，不是概率预测”。

## 6. 常见错误

- 把“收入增长”写成结果而不写驱动；增长率与市场 SOM、销售产能、招聘计划不匹配。
- 毛利率/费用率随规模改善无依据；漏 COGS 中的交付/云/实施/渠道成本。
- 漏营运资本、资本开支、税；把“累计净利”当“融资需求”；忽略最低现金与回款账期。
- 用计划融资补足缺口后又不说明缺口；资金用途与融资额不匹配；把“融资到账”当已实现事实。
- 手改正文/表格数字导致与 JSON 不一致；改了假设文件未重跑或未记录版本；把默认值（day=0、capex=0、da=0、targets）当已确认假设却不披露。
- 把 LTV/CAC 或末年利润当盈利保证；把单变量敏感性当概率；把示例/虚构数字写进真实 BP 不标“虚构”。
- 用本模型做利息/债务/税盾/估值/回报/完整三表勾稽——超出边界；应按 SKILL 第 5 节转 `financial-analysis` 或专业财务模型，并统一口径。

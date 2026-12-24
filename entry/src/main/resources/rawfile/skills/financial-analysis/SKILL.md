---
name: financial-analysis
description: >-
  当用户要分析上市公司财报、年报/季报/招股书财务数据，或做财务比率、三表勾稽、现金流质量诊断、DCF/反向DCF/敏感性、可比估值与专业财报报告时使用。覆盖本地 PDF/Excel/文本或公开披露取数与脚本复算、图表、HTML/Markdown 报告；不用于行情盯盘、自动交易或仅解释术语。
metadata:
  guncat:
    title: 财务分析与估值建模
    category: business
    interactive: false
    resources:
      references/financial-metrics.md: 指标公式、raw JSON 字段契约、口径与自动检查/风险信号阈值
      references/analysis-framework.md: 四维财报分析框架、归因写法、报告规范、误判纠正与交付自查
      references/valuation-modeling.md: 三表预测联动、DCF/反向DCF/WACC/终值、可比估值、LBO 与 dcf_model 输入契约
      scripts/extract_financials.py: 从文本/Markdown/CSV/XLSX/PDF 提取核心科目并统一单位（--help）
      scripts/calculate_ratios.py: 计算比率/同比/杜邦/勾稽/风险信号，输出报告模板字段（--help）
      scripts/generate_charts.py: 生成核心指标、盈利能力、资产结构三张 PNG 图表与 manifest（--help）
      scripts/dcf_model.py: DCF、WACC、终值、敏感性矩阵、反向 DCF 与情景估值计算器（--help）
      scripts/render_report.py: 合并 ratios、narrative、charts、valuation 渲染 HTML/Markdown 报告（--help）
      assets/report_template.html: 财务分析报告 HTML 模板（5 章 + 3 个附录，占位符 {{NAME}}）
      assets/report_template.md: 财务分析报告 Markdown 模板
      assets/sample/annual_report_excerpt.md: 虚构示例年报节选（万元口径，含两期对比），用于端到端演示
      assets/sample/dcf_input.json: 示例公司 DCF 假设输入（WACC、五年 FCFF、桥接、敏感性、情景）
      assets/sample/extracted.json: 示例提取结果（raw JSON，金额已换算为元）
      assets/sample/ratios.json: 示例比率与检查输出
      assets/sample/valuation.json: 示例 DCF 估值输出
      assets/sample/sample_narrative.json: 示例分析叙述 JSON（可仿写的字段与论证密度）
      assets/sample/sample_report.html: 示例端到端渲染的 HTML 报告（含图表、估值与附录）
      assets/sample/sample_report.md: 示例端到端渲染的 Markdown 报告
      assets/sample/charts/manifest.json: 示例图表清单（供 render_report.py 合并）
      assets/sample/charts/financial_overview.png: 示例核心财务指标对比图
      assets/sample/charts/profitability.png: 示例盈利能力与杠杆指标图
      assets/sample/charts/asset_structure.png: 示例负债与所有者权益结构图
---

# 财务分析（financial-analysis）

把原始财报/财务数据变成**可复算、可追溯、可证伪**的专业分析报告：抽数 → 比率与三表勾稽 → 现金流质量 → 图表 → 深度归因 → 可选估值建模 → HTML/Markdown 交付。适用于上市公司财报解读、信用/经营诊断、投研备忘与估值测算；不用于实时行情交易、审计鉴证、税务/法律意见或纯格式美化。

## 硬规则（违反即返工）

1. **不编造**：不得虚构数字、行业均值、同行倍数、市场份额、审计意见、管理层表述或数据来源。缺失字段写 `N/A` 或"未获取/未披露"；行业数据必须来自用户材料或可给出处与日期的公开披露。
2. **口径先行**：报告开头写清主体、报告期/截止日、币种、金额单位、合并/归母口径；同一指标在摘要、正文、表格、图表、估值中口径必须一致。"归母净利润"与"净利润合计"、"同比"与"百分点(pp)"不得混用。
3. **复算而不是目测**：所有比率、同比、变动、杜邦分解、勾稽差额、估值结果由脚本计算或由你写出可复算的公式；交付前核对脚本输出与正文数字一致。
4. **事实/推断/假设分离**：已披露事实附来源（文件/公告/页码/表名）；推断写"我们认为/可能因为"并给依据；假设与估算值显式标注，并给失效条件。
5. **结论先行 + 反面证据**：报告开头给核心判断，结尾给 2–4 条可观察跟踪指标；至少列 1 条可能推翻结论的反面证据或未解问题；自动检查通过 ≠ 无风险。
6. **工具边界**：只使用本环境真实工具（`read_file`/`parse_document`/`read_xlsx`/`search_pdf`、`run_python`/`shell`、联网搜索 `web_search`（服务端优先，本机 `local_web_search` 兜底）/`web_fetch`/`download_file`、`select_artifacts`）。技能脚本先 `extract_skill_assets("financial-analysis")` 释放到 `.skills/financial-analysis/`，再用 `shell` 或 `run_python` 运行；不依赖任何外部平台、在线表格、登录态或额外 CLI。
7. **脚本回退**：matplotlib 不可用时跳过图表并说明，报告仍须交付；PDF 无文本层/无法抽取时要求用户提供 Excel/文本或手工 raw JSON，不得靠猜测补齐。

## 标准工作流

### Step 0 明确任务契约（内部完成，必要时一句确认）

确认：分析对象与报告期（至少 3 年趋势时列出年份）、视角（投研/信用/经营诊断/估值）、输出形式（默认 HTML 报告；用户要 Excel/PPT 时转对应 `xlsx`/`ppt` 技能）、是否做估值与同业对比。用户给了模板/门槛/假设就沿用；非关键信息缺失用标注假设继续，只有会改变核心结论的缺口才追问。

### Step 1 获取并核对数据

- **用户文件优先**：`list_files`/`glob` 找财报、Excel、CSV、PDF；用 `parse_document`/`read_xlsx`/`read_file` 读取。先看审计意见、主要会计数据、分部收入、非经常性损益明细与 MD&A，再抽数。
- **公开披露**（需外部数据时）：用联网搜索找公司公告/交易所披露/年报原文，`web_fetch` 抓取正文或 PDF 后用 `parse_document` 读取；优先原始披露，聚合网站只作线索。记录来源标题、日期/链接与基准日；只用基准日前已公开信息。A 股/港股/美股、年报/半年报/季报均可，但不要假设存在某个行情/平台取数接口。
- 下载或生成的文件放工作区相对目录（如 `finance_input/`）；不写工作区外。

### Step 2 提取为 raw JSON

先释放脚本（只需一次）：

```bash
python3 .skills/financial-analysis/scripts/extract_financials.py --help
python3 .skills/financial-analysis/scripts/extract_financials.py finance_input/annual_report_excerpt.md --output finance_work/extracted.json
```

- 支持：`.md/.txt`（管道表 + 正文兜底）、`.csv/.tsv`（首行表头）、`.xlsx`（openpyxl，可用 `--sheet` 指定）、`.pdf`（pypdf 文本层）、`.json`（手工 raw 直接校验透传）。中文单位（元/千元/万元/百万元/亿元）会换算为元，记录在 `_meta`。
- 输出 canonical 字段：`revenue, cost_of_sales, net_profit, deducted_net_profit, total_assets, total_liabilities, equity, total_equity, operating_cash_flow, current_assets, current_liabilities, inventory, accounts_receivable, cash, short_term_debt, long_term_debt, ebit, interest_expense, selling_expense, admin_expense, rd_expense, capex, depreciation_amortization` 及对应的 `prev_*`。`net_profit` 优先归母，只有净利润合计时 `_meta.net_profit_basis="total"`，报告必须注明；`equity`=归母净资产，`total_equity`=所有者权益合计。
- **必须复核**：抽 3–5 个关键数字对照原文（营收、归母净利、经营现金流、总资产、总负债/权益）；看 `_meta.missing_fields/warnings/needs_review`。识别错误或正文兜底时，用 `--template` 生成模板手工修正 raw JSON——脚本不替你做判断，提取不是"可信"的同义词。

### Step 3 比率、勾稽与质量检查

```bash
python3 .skills/financial-analysis/scripts/calculate_ratios.py finance_work/extracted.json --output finance_work/ratios.json
```

- 输出 `ratios`（毛利率/净利率/扣非净利率/EBIT利润率/ROE 期末与平均/ROA、资产负债率、流动/速动比率、利息保障倍数、有息负债/权益、应收与存货周转率及天数、总资产周转率、费用率、净现比、OCF/营收、应计利润/平均总资产、资本开支/经营现金流、自由现金流、非经常性损益占比）、`growth`、`changes`、`dupont`、`formatted/ formatted_previous`、`checks`、`flags`、`summary`、`template_fields`。
- **先读 `checks` 与 `flags`**：`fail` 项必须追查（如资产负债表不平先查少数股东权益/单位/口径），未解决不得写结论；`warn` 与 medium/high flag 要进入正文或风险；`insufficient` 是"未检查"而非"通过"。阈值与信号是**非金融企业通用经验值**，金融/地产/公用事业/亏损成长企业须单独判断并说明；解释不了的异常如实列为待核实风险。
- 口径与公式细节、完整检查表、人工三表勾稽清单见 [references/financial-metrics.md](references/financial-metrics.md)。

### Step 4 生成图表（数据允许时）

```bash
python3 .skills/financial-analysis/scripts/generate_charts.py finance_work/extracted.json --ratios finance_work/ratios.json --output-dir finance_work/charts --manifest finance_work/charts/manifest.json
```

- 三张图：`financial_overview.png`（营收/归母净利/经营现金流，本期 vs 上期）、`profitability.png`（毛利率/净利率/ROE/资产负债率/净现比）、`asset_structure.png`（负债 vs 所有者权益环形图）。缺失数据的图进入 `manifest.skipped` 并给原因，不中断其他图。
- 自动探测中文字体；无中文字体时自动改用英文标签并在 manifest 记 warning。每张图生成后如可用 `view_image` 检查一次中文/布局，乱码或缺图要在交付说明中写明。

### Step 5 深度分析（核心增值，不可省略）

先读 [references/analysis-framework.md](references/analysis-framework.md) 与 [references/financial-metrics.md](references/financial-metrics.md) 的相关章节，再写叙述。每个结论遵循：**数据（含口径与变动）→ 驱动（可验证原因）→ 影响（对未来的含义/风险）**；逐项覆盖：

1. **盈利能力**：毛利率—费用率—净利率/ROE 三层拆解；收入增长来自量/价/结构（无数据则声明无法拆分）；ROE 杜邦判断是高利润率、高周转还是高杠杆驱动；非经常性损益占比 > 10–15% 时同时提示扣非增速与表观增速差距。
2. **偿债与风险**：资本结构（有息负债、期限、短债覆盖）→ 流动性（流动/速动/现金覆盖）→ 利息保障与现金流偿债；说明高杠杆成因（经营性负债 vs 有息负债）；提示未获取的表外/或有事项。
3. **营运效率**：应收/存货/总资产周转与增速匹配、账龄与减值线索、可能的保理/出表/渠道压货；数据缺失标注未分析。
4. **行业与竞争**：仅在有可信来源时给同业对比与排名；没有则明确"未获取同业数据，不做排名/相对估值"，不要用自造行业均值。可用公司自身趋势、产业链位置与公开行业增速对照。
5. **现金流与利润质量**：净现比多年趋势、经营现金流来源拆解、应计水平、资本开支与自由现金流、分红/回购与融资匹配、存贷双高等异常。
6. **风险与反证**：至少 1 条反面证据或未解问题；2–4 条跟踪指标（方向/阈值/时间点）；把失败检查与高/中风险信号逐条落到正文或风险清单。

### Step 6 估值/建模（仅当用户要求或明确需要价值判断时）

先读 [references/valuation-modeling.md](references/valuation-modeling.md)。默认方法：仅说"估值"→ DCF；提同行/倍数 → 可比估值；提收购/杠杆/退出/IRR → LBO；三表预测按"经营驱动 → 利润表 → 资产负债表 → 现金流量表"联动；银行/保险/券商不套通用 FCFF/EV/EBITDA。

1. 收齐基准日股价、稀释股数、现金、有息债务（含一年内到期、租赁负债）、少数股东权益、非经营资产；区分财报期末日/公告日/价格日。缺关键输入时给条件式结论/区间/临界值，并明确标注假设，不拒绝交付。
2. 准备 `dcf_input.json`（schema 与示例见参考文档/样例），运行：

```bash
python3 .skills/financial-analysis/scripts/dcf_model.py finance_work/dcf_input.json --output finance_work/valuation.json --md finance_work/valuation.md
```

- 输出 WACC 分项、逐年 FCFF/折现/PV、终值及占比、EV→股权价值→每股价值、敏感性矩阵、反向 DCF（隐含 g / WACC / 退出倍数）、情景估值与校验。WACC ≤ g 会报错，先修假设。
- **解读而非复读**：终值占比 > 75% 时提示高度敏感并引用敏感性区间；用反向 DCF 与现价对照（隐含 g 低于长期经济增速说明预期保守；隐含 WACC 高于自算值说明市场要求更高风险补偿）；给 2–4 个最敏感变量与可观察失效条件；做 DCF 隐含倍数与同行/历史的交叉印证；不机械平均不同方法。
- 可比估值按参考文档选样三层（核心/辅助/排除）、统一 LTM/NTM 与 EV 定义、中位数 + P25–P75、倍数×基本面二维敏感性、反推现价隐含预期；样本 < 3 家说明稳健性有限。模板的误区：不要用亏损公司 P/E、不要未调整非经常性损益、不要跨币种/财年不对齐直接比。
- 交付 Excel 用 `xlsx` 技能生成真实 .xlsx：输入区（蓝字）唯一录入、计算区用公式引用、检查区用公式算差额；交付前重算复核；本脚本结果可交叉核对。LBO/三表预测/DDM 等方法论与常见错误见参考文档 §2、§5。

### Step 7 撰写叙述、渲染与验收

写 `finance_work/narrative.json`（必需键：`PROFITABILITY_ANALYSIS`、`SOLVENCY_ANALYSIS`、`EFFICIENCY_ANALYSIS`、`CASHFLOW_ANALYSIS`、`OVERALL_ASSESSMENT`、`ADVANTAGES`（字符串数组）、`RISKS`；可选 `INDUSTRY_POSITION_ANALYSIS`、`VALUATION_ANALYSIS`；缺省时行业段明确写未做同业对比，估值段由 valuation 自动生成或明确"未执行估值"）。段落用 `\n\n` 分自然段，不要写 HTML（会被转义）。

```bash
python3 .skills/financial-analysis/scripts/render_report.py --ratios finance_work/ratios.json --narrative finance_work/narrative.json \
  --charts finance_work/charts/manifest.json --valuation finance_work/valuation.json \
  --out finance_work/report.html --md finance_work/report.md
```

- 渲染器校验必需叙述键、转义叙述文本、生成摘要表/指标附录/检查表/风险清单/估值表与敏感性矩阵，并保证无未替换 `{{占位符}}`（有则失败退出码 2）；省略 `--charts`/`--valuation` 时应正常生成（对应区块留空/写未执行）。
- 交付前复核：读生成的 HTML/Markdown 片段或用 `run_python` 检查标题/数字/图片路径存在；逐项过 [references/analysis-framework.md](references/analysis-framework.md) §5 自查清单，最后 `select_artifacts([".../report.html", ".../report.md", 图表, 估值 JSON]) `。
- 完整示例（虚构公司，可直接仿写）：`assets/sample/` 下 `annual_report_excerpt.md` → `extracted.json` → `ratios.json` → `charts/` → `dcf_input.json`/`valuation.json` → `sample_narrative.json` → `sample_report.html`/`sample_report.md`；重跑方式见参考文档与样例文件。

## 脚本速查

| 脚本 | 作用 | 常用参数 |
|---|---|---|
| `extract_financials.py` | 文本/表格/PDF/XLSX 抽数，统一单位 | `SOURCE --format auto --sheet NAME --output out.json`；`--template` 生成手工模板 |
| `calculate_ratios.py` | 比率/同比/杜邦/勾稽/信号/template_fields | `raw.json --output ratios.json`；raw 可声明 `amount_unit` |
| `generate_charts.py` | 三张 PNG + manifest | `raw.json --ratios ratios.json --output-dir charts --manifest charts/manifest.json --lang auto\|zh\|en` |
| `dcf_model.py` | DCF/敏感性/反向/情景 | `model.json --output valuation.json --md valuation.md` |
| `render_report.py` | 渲染 HTML/Markdown | `--ratios --narrative [--charts] [--valuation] --out report.html [--md report.md]` |

脚本均支持 `--help`、UTF-8 输出、工作区相对路径、可读中文错误；退出码：0 成功，2 输入/校验错误；图表脚本在无 matplotlib 时退出码 3 并提示可跳过。不要修改 `.skills/` 下的脚本，除非你确实在扩展技能；项目源码在技能目录内维护。

## 失败与降级

| 情况 | 处理 |
|---|---|
| PDF 无文本层/扫描件 | `parse_document` 尝试；仍失败则请用户提供 Excel/文本或手工整理 raw JSON；不猜数 |
| 抽数缺字段/明显错位 | 用 `--template` 手工填关键字段或修正 raw JSON；报告对应项 `N/A`，绝不用 0 或估计值顶替 |
| 资产负债表不平 | 先核对 `total_equity` 是否含少数股东权益、单位、合并范围与录入错误；未解决前不进入估值结论，报告列为 high 风险 |
| 单位/币种不明 | 默认元与 CNY 前必须先核对原文；`_meta.detected_unit_multiplier` 供复核；不确定就在报告标注假设 |
| matplotlib 不可用 | 跳过图表，manifest 为空或不传 `--charts`，报告仍可交付并在交付说明注明未出图 |
| 用户只给 PDF/截图且关键数据不可读 | 交付可确认部分 + 缺口清单 + 所需文件；不编造 |
| 估值关键输入缺失 | 给区间/情景/临界值（如"WACC ≤ X% 时每股价值高于现价"），列出假设与失效条件；仍须明确标注估计性质 |
| 用户要求买卖建议/收益承诺 | 只做分析与情景，不给个性化投资建议或收益承诺，注明不构成投资建议 |
| 无联网 / 搜索失败 | 使用用户文件；标注外部数据未获取，不用记忆中的旧数据冒充当前披露 |

## 交付验收（完成前逐项过）

- [ ] 报告含全部章节：核心摘要、盈利能力、偿债与风险、营运效率、行业与竞争位置、现金流与利润质量、估值与情景（或明确未执行）、结论与风险、附录（指标/检查/信号）与免责声明。
- [ ] 抽数抽查 ≥ 3 个关键数字与原文一致；单位换算正确；口径与来源写清；缺失项 N/A。
- [ ] `checks`/`flags` 已被阅读并反映到正文/风险；fail 已解释或追查；未把 insufficient 当通过。
- [ ] 摘要、正文、表格、图表、估值数字互相一致；同比/pp/百分比表述正确。
- [ ] 优势与风险各 2–5 条，均有数字或证据；至少 1 条反面证据/未解问题；2–4 条跟踪指标。
- [ ] 估值（若做）：WACC 分项与来源、WACC > g、终值占比与隐含倍数、敏感性矩阵、反向 DCF、情景与失效条件齐全；不机械平均、不重复计入同一风险。
- [ ] HTML/Markdown 无未替换占位符、无乱码、图片相对路径可打开；叙述未破坏模板结构；输出为 UTF-8。
- [ ] 最终用 `select_artifacts` 交付报告、图表（如有）、`ratios.json`/`valuation.json`（如需复核），并用 2–4 句中文总结核心结论、关键数字与风险；如实说明未验证项（如未做同业取数、未获取附注、未做完整三表勾稽）。

## 参考导航

- 指标口径、字段契约、检查阈值与三表勾稽清单 → [references/financial-metrics.md](references/financial-metrics.md)
- 分析框架、报告写法、误判纠正、自查清单 → [references/analysis-framework.md](references/analysis-framework.md)
- 三表预测、DCF/反向 DCF/WACC/终值、可比估值、LBO、脚本输入契约 → [references/valuation-modeling.md](references/valuation-modeling.md)
- 可仿写样例 → `assets/sample/`（报告 `sample_report.html` / `sample_report.md`）

# 分析详细说明

## 报告交付物结构（推荐）

- **一句话结论**：报告开头，≤60 字，核心数字+判断（不做因果推断时写“事实+待验证”）。
- **3-6 个 KPI**：值 + 口径/对照（环比、基线、期间、n）；每张卡片只表达一件事。
- **主体分析**：按发现组织（不按分析过程）；维度切分表 + 趋势图/构成图 + 异常标注；每图配一句“是什么 + 意味着什么”。
- **洞察**：每条三段——数字事实 / 原因或待验证解释 / 该做什么。
- **下一步与数据说明**：可执行验证动作；来源、行数、时间范围、采样、已处理的数据陷阱及影响、无法判断项。

## xlsx_analyze.py 输出结构

| 字段 | 用途 |
|---|---|
| profile[{sheet, role, rows, cols, columns[{name,kind,null_rate,nunique}], summary_rows_excluded}] | 每 sheet 角色（data/text_only/config/empty）、有效行数（已剔除汇总行）、列类型与缺失率 |
| raw_stats{sheet: {col: {...}}} | **spot check 锚点**：number → count/null_count/null_rate/sum/mean/median/std/min/max/p25/p75/p90/p99/nunique/skew；date → count/min_date/max_date/span_days/nunique；text → count/nunique/top_values；empty → count/null_rate |
| findings[{type, priority, sheet, columns, text, data}] | 纯事实发现，按 priority 降序；text 是中文事实陈述，不包含行动建议 |
| aggregates{sheet: {dimensions: {dim: {cardinality, counts[{name,count,share}], measures: {measure: {metric: sum|mean, groups[{name,value,n}]}}}}, time_series[{date_column, measure, granularity: month|day, aggregation, span_days, periods[{period,value}]}]}} | 报告图表的事实聚合；前 4 个维度、每维前 2 个度量；首个日期列×前 3 个度量 |
| data_traps[] | 同 xlsx_reader（含 title_rows/summary_rows 等） |
| skipped[] | 未参与自动发现的 sheet 及原因（config/empty/profile_only） |
| sampling{mode, rows_analyzed, rows_total, file_size_mb} | mode=full 或 head:N；报告必须披露采样 |
| analysis_types[] | 本次出现的 finding 类型 |

说明：xlsx_analyze 只用标准库+openpyxl 实现确定性统计，不依赖 pandas/scipy；它**不替你做业务判断**，也不做显著性检验（AB/检验用 data-analysis 的 analysis_toolkit.py 或设备内 scipy）。

## 13 类 finding 的语义与触发

| type | 含义（纯事实） | 触发条件 | data 关键字段 |
|---|---|---|---|
| outlier | IQR 离群值数量/占比/极端示例 | 数值列 ≥10 个有效值、IQR>0 且有值越界 | count, share, lower_fence, upper_fence, min, max, examples[{value, approx_row}], n |
| distribution | 分布偏度（均值/中位数/偏度） | ≥8 个值且 abs(skew)>1.5 | skew, mean, median, n |
| concentration | 维度集中度（Top1/Top3/覆盖 80% 所需组数） | 文本维度基数 3–50、度量求和、Top1≥50% 或 Top3≥80% | dimension, measure, metric, groups[{name,value,share}]（前 10）, top1_share, top3_share, groups_to_reach_80pct, group_count, total |
| composition | 维度构成（计数/占比） | 维度基数 2–8 | dimension, categories[{name,rows,share}], total_non_null, measure:null |
| comparison | 各维度均值差异 | 文本维度基数 2–10、比率/均价类度量（mean）或均值模式、最高/最低>2× | dimension, measure, metric, groups[{name,mean,n}], max_min_ratio, n |
| trend | 时间趋势（按日或按月聚合；前半/后半均值变化；斜率/R²；缺期数） | 日期列 + 数值度量，聚合后 ≥2 期；跨度>120 天按月，否则按日 | date_column, measure, granularity, aggregation, periods[{period,value}], first_half_mean, second_half_mean, change_pct, slope, r2, missing_periods |
| spike | 最大环比变化点（|变化|≥30%） | 日期列 + 度量，≥3 期 | period_from, period_to, prev_value, value, change_pct, direction, granularity |
| growth_rate | 最新月环比/同比（同比需 ≥13 个月） | 日期列 + 度量，月度 ≥2 期（同比需上年同月） | mom_pct, mom_from, mom_to, yoy_pct, yoy_from, latest_value, months |
| periodicity | 周内波动（CV>0.15） | 日期列 + 度量，≥5 个星期几有值、覆盖 ≥2 周 | cv, peak_weekday, trough_weekday, weekday_metric, weeks_covered, aggregation |
| correlation | Pearson |r|>0.7 的数值列对 | ≥2 个数值列、成对有效值 ≥8 | columns, r, n, reliability: high(≥30)/medium(≥15)/low |
| percentile | 长尾分位（p90、均值/中位数、Top10% 数值贡献） | 数值列 ≥20 个有效值、合计>0 | p90, p50, mean, mean_median_ratio, top10pct_sum_share, n |
| cross_dimension | 两维度交叉的最高格与最小格样本 | 两个文本维度基数 2–15、非空格 ≥4、首个度量 | dimensions, measure, metric, top_cell{d1,d2,value,n}, min_cell_n, cell_count, reliability |
| data_quality | 高缺失列（>10%）与完全重复行 | 任意列缺失率>10% 或存在重复行 | high_missing_columns[{column,null_rate,null_count,dtype}], duplicate_row_count, duplicate_group_count, total_rows |

触发条件不满足时不会出对应 finding；0 finding 是正常的（例如短表、纯文本表）。**不要为了凑类型而放宽阈值或制造结论**。比率类列（列名含 率/占比/比例/均价/平均/单价/rate/ratio/avg/price）按均值聚合，其余数值列按求和。日期列判定：表头含日期/时间/月份/date/time/month 等（排除 ID 类列）或 ≥60% 值可解析为日期；纯 4 位整数年份不当日期；20000–80000 的数值序列号在日期列下换算。

## spot check 门控（写 HTML 前必过）

1. 取 raw_stats 作锚点（已跑 xlsx_analyze）；用独立路径（pandas 重算或 openpyxl 直接回读）重算将写入 HTML 的 KPI。
2. **优先对账总聚合**（sum/total/GMV/总额/订单量），再对 Top N、行数、分组小计；比率类核对均值或分子分母。raw_stats 可能因特殊格式误判（重复列、单位未识别、非标准汇总行），以源表重算为准并查明原因。
3. 每个图表系列的 `values`/`series.data` 必须至少有一个非零/非空值；全空/全 None 不得写入（生成器会跳过并给 warning，spec 作者须补数据或改图型）。
4. 分类值筛选/硬编码类别前先核对 value_counts（如“退款” vs “已退款”）；结果为 0 不一定是错，但须确认值拼写与真实存在。
5. 差异 ≥0.1%：以重算值为准写入报告，并在数据说明/transcript 披露“脚本 raw_stats 显示 X、独立重算 Y，原因…”。

## 数字单源（硬性）

- HTML 中所有数字来自同一份 analysis.json / kpis dict / report_spec.json；最终回复中的数字逐项复制 KPI 卡片或关键数字表中的值。
- 禁止 HTML 不同位置独立计算同一指标、禁止回复里凭印象口算或改写单位、禁止模板写死未经核对的字面量。
- 生成器把 kpis、charts、raw_stats、findings、traps 全部写入内联 JSON（<code>&lt;script type="application/json" id="report-data"&gt;</code>）与可见数字表，校验器会核对图表数据与绑定；可据此 grep 同值。
- 多来源时先判断互斥/重叠/粒度；合计行不参与聚合；跨 sheet 合并不重复计数。

## 洞察写法

| 段 | 合格示例 | 禁止示例 |
|---|---|---|
| 数字事实 | “华东 2024-01~08 销售额 107,623.17 元，占全盘 39.9%，为 4 个区域第一” | “华东表现不错” |
| 原因/解释 | “家电品类占 34.0% 且华东家电 × 区域交叉格最高（61,298.66 元），与华东第一一致（事实）；具体驱动需订单级证据（待验证）” | “因为华东消费能力强” |
| 该做什么 | “优先保障华东家电库存；核对 5 月大额订单后决定是否剔除尖峰再定趋势目标” | “建议加强管理/持续关注” |

禁止套话（出现即改写）：表现不错/表现良好/表现突出、建议加强管理/建议优化/有待提升/建议关注 X、有待进一步分析/需要更多数据（应给当前可支持的初步结论 + 要验证需补的字段）、整体呈上升/下降趋势（缺幅度与时间段）、差异明显/差异显著（缺数值/统计量）。纯数字搬运（只有“X 列均值 3.2”没有 so-what）不合格；一条洞察堆 3 个以上数字而无解释不合格；相关性/单一异常点不得写成确定性因果或“主因”。数据说明必须区分“事实/推论/待验证假设”。

## 数据量与采样

- 默认全量分析；<code>--head N</code> 只用前 N 行数据做分析，<code>sampling.mode=head:N</code>、<code>rows_analyzed</code> 与 <code>rows_total</code> 同时输出。报告与回复必须注明“基于前 N 行/共 M 行”，不能把采样当全量。
- 文件 >200MB：脚本直接返回 <code>file_too_large</code> 与下一步建议（拆分 / 先导出抽样 CSV 再 --head / 先 profile-only）；不静默截断。
- 列画像最多采样前 20000 行（profile_scope.sampled）；raw_stats/findings 基于完整读入的数据行（--head 除外）；内存敏感时先 --head 或拆分。
- 大数据/多 sheet/纯文本等决策见 SKILL.md 的“多 sheet 决策”与降级说明。

## JSON 安全写出（自写脚本时必做）

<pre>import json, math
import numpy as np, pandas as pd
def _js(o):
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, np.floating): return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.bool_, bool)): return bool(o)
    if isinstance(o, pd.Timestamp): return o.isoformat()
    if hasattr(o, "tolist"): return o.tolist()
    return str(o)
json.dumps(payload, ensure_ascii=False, allow_nan=False, default=_js)
</pre>
NaN/Infinity 不是合法 JSON；写报告数据前替换为 null 或“—”。生成器内部会做递归 sanitize 并用 allow_nan=False 兜底。

## Python 脚本编写要点

- 写自定义分析脚本时，读表用 <code>xlsx_reader.load_table(path)</code> 可复用已识别的表头、去重列名与陷阱（返回 built sheets 含 headers、data_rows、traps）。
- 不要用 f-string/str.format 拼含 CSS/JS 花括号的整段 HTML；本流程由生成器负责模板，spec 只传数据。
- 编码：CSV 输出用 utf-8-sig；读 CSV 自动尝试 utf-8-sig→utf-8→gb18030；终端/文件统一 UTF-8。
- 运行脚本失败时先看 JSON 的 error_class/human_summary 与 stderr，不要盲目重试；输出目录用工作区相对路径。

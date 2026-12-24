# 守卫与审计脚本的 JSON 契约

本文件是 `decision_guard.py`、`final_advice_guard.py`、`delivery_guard.py`、`final_facts.py`、`time_window_audit.py`、`evidence_audit.py` 的输入/输出速查。脚本都在 `.skills/data-analysis/scripts/` 下（先 `extract_skill_assets("data-analysis")`）。所有路径默认相对**合同/计划 JSON 所在目录**（evidence_audit 的 --input 相对当前 cwd）。

## 0. 通用约定

- 退出码：0=通过/成功；1=校验 FAIL 或输入文件无法读取/解析；2=参数/输入错误（decision_guard、final_advice_guard、delivery_guard 的 JSON 不可读为 2）。
- 脚本只打印 JSON 或 PASS/FAIL 文本；不要把校验日志贴进用户答案。需要重跑时把结构化输入改到 PASS。
- 所有脚本不联网、不写工作区外；`--output` 只写指定路径。

## 1. time_window_audit.py

```bash
python3 .skills/data-analysis/scripts/time_window_audit.py <file.xlsx|file.csv> \
  --sheet 明细 --header-row 1 --start-column 开始日期 --end-column 结束日期 \
  --output audit.json
```
- 单日期列（点事件）只给 `--start-column`，省略 `--end-column`。
- 输出关键字段：`derived_type`（point_events / non_overlapping_periods / overlapping_periods / cumulative_snapshots）、`record_count`、`unique_interval_count`、`min_date`、`max_date`、`can_compare`、`intervals[{row,start,end}]`、`type_explanation`。
- `--max-records N` 限制输出明细（默认 5000，0 不限）；`decision_guard` 内部读取全量并自行判定，不受此限制。
- 判定规则：全部 start==end → 点事件；区间两两不重叠 → 互不重叠；有重叠且全部共享同一开始日或彼此嵌套 → 累计快照；其他重叠 → 重叠期间。

## 2. decision_guard.py 的 plan.json

顶层：`{"context": {...}, "actions": [...], "phase_bundle_reasons": {...}, "phase_bundle_attribution_limits": {...}}`。

### context 字段

| 字段 | 类型 | 说明 |
|---|---|---|
| change_analysis | bool，必填 | 是否涉及“调整后/上线后/最近/突然/断点”等变化分析 |
| time_fields_present | bool | change_analysis=true 时必填；业务记录是否存在开始/结束或时间字段 |
| time_window_type | 枚举 | point_events / non_overlapping_periods / overlapping_periods / cumulative_snapshots / unknown；change_analysis=true 且有 time_fields_present=true 时必须等于脚本复算结果 |
| time_source_audits | list | 每个相关源表一项：{source_path, sheet, header_row, start_column, end_column}；脚本会重新打开源文件审计；**必须覆盖全部相关记录，不得只审计单日行/方便归因的子集** |
| time_record_count | int | 必须等于脚本从上述源表审计到的记录总数 |
| actual_config_known | bool | 是否已从后台/明确配置记录取得当前控制参数 |
| actual_config_evidence | list/str | actual_config_known=true 时的配置证据 |
| post_change_data_available | bool | 是否有动作后的观测数据 |
| objective_impaired | bool | 当前主目标是否已受损 |
| primary_objectives | list[str] | objective_impaired=true 时，列出用户明确要求恢复的全部目标 |
| response_evidence_type | 枚举 | none / before_after_same_object / controlled_test / response_curve |
| response_evidence | list/str | response_evidence_type≠none 时必填，写清同一对象不同已知配置的前后数据/对照实验/响应曲线 |
| action_change_verified + action_change_evidence | bool + list/str | 使用 before_after_same_object 时必填；对象名称/创建时间/标签不能替代明确参数变更记录 |
| user_risk_budget_evidence / platform_step_evidence | list/str | 分别用于相对幅度的依据类型 |
| platform_mechanism_evidence | list/str | 若要在答案中把内部机制（质量分、算法权重、学习期等）写成原因，必须提供 |

### action 字段

必填：`name`、`action`、`change_family`、`phase`、`execution_status`（verify/conditional/immediate）、`impact_direction`（none/increase/decrease/remove）。

按实际填写：
- `object_identity_known`（bool）：削减/否定动作前须确认对象身份；
- `absolute_target`、`relative_change`（如 -0.2 表示 -20%）：实际配置未知时不得给数值化目标/幅度；`relative_change` 非 0 时必须同时有 `relative_basis_type`（actual_config / user_risk_budget / historical_response / platform_minimum_step / prior_experiment）与 `relative_basis_evidence`；historical_response/prior_experiment 还要求 response_evidence 为同对象前后/对照实验/响应曲线；
- `important_source`（bool）、`net_effect_evidence`：削减动作对受损主目标仍有贡献或贡献未知时为重要来源；
- `objective_contributions`：objective_impaired=true 时对每个 primary_objectives 的贡献，非负数或 `"unknown"`；未知或 >0 会自动按重要来源校验；
- `direct_block_exception`（none/legal/safety/fraud/user_prohibited）+ `direct_block_evidence`：仅明确违法/安全/欺诈/用户禁令可绕过保留贡献来源；
- `replacement_status`（not_needed/missing/verified）、`replacement_evidence_type`（none/observed_after_change/controlled_test）、`replacement_evidence`：替代承接验证；
- 重要来源的条件式削减：`replacement_gate_required=true`、`replacement_test_plan`、`replacement_test_timing="before_reduction"`、`trigger_condition`；
- `predicted_result` + `prediction_kind`（direct_arithmetic/behavioral_response）+ `prediction_basis_type`（response_curve/experiment/scenario_formula）+ `prediction_basis_evidence`：**response_evidence_type=none 时禁止填 predicted_result**；行为预测不能只用情景公式；
- 同一 `phase` 内 execution_status=immediate/conditional 的动作若 `change_family` 多于 1 类，必须同时给 `phase_bundle_reasons[phase]` 与 `phase_bundle_attribution_limits[phase]`（说明联合调整且不可单因归因），否则拆分成不同 phase。

### 通过示例（仅核验动作 + 时间窗审计）

```json
{
  "context": {
    "change_analysis": true, "time_fields_present": true,
    "time_window_type": "non_overlapping_periods",
    "time_source_audits": [{"source_path": "windows.xlsx", "sheet": "互不重叠", "header_row": 1, "start_column": "开始日期", "end_column": "结束日期"}],
    "time_record_count": 2,
    "actual_config_known": false, "post_change_data_available": false,
    "objective_impaired": false, "primary_objectives": [],
    "response_evidence_type": "none"
  },
  "actions": [
    {"name": "先核验当前配置与对象身份", "phase": "P0", "change_family": "verify", "action": "verify", "execution_status": "verify", "impact_direction": "none", "object_identity_known": true}
  ]
}
```

### 典型 FAIL

- `实际配置未知，只能立即核验，执行动作须降级为 conditional` → 把 execution_status 改 verify/conditional，或在取得配置证据后把 actual_config_known 置 true。
- `实际配置未知，不能给 absolute_target / numerical relative_change` → 删去数值，改为取数/核验步骤与条件式分支。
- `time_record_count 必须等于脚本从源表读取的记录数` / `context.time_window_type=... 与脚本判定 ... 不一致` → 按脚本输出修正，不能手改类型；若源表实际是重叠期间/累计快照，应改结论而不是改字段。
- `前后响应证据要求点事件或互不重叠期间` → 不能声称 before_after_same_object；降级为候选原因。
- `同时改变多类变量` → 拆 phase 或补充 bundle 理由与不可单因归因限制。
- `无响应证据时不得填写 predicted_result` → 改成历史分解或“若 X，则 Y”的敏感性情景（不写进 predicted_result）。

## 3. final_advice_guard.py

```bash
python3 .skills/data-analysis/scripts/final_advice_guard.py draft.md plan.json
```
读取已通过 decision_guard 的同一份 plan.json 与最终回答 Markdown，逐行检查：
- 实际配置未知：不得出现“竞价/预算/参数/配置/折扣/定价/库存偏高/偏低/不足”等断言（同句出现“未知/待核验/假设/可能”等可豁免）；不得出现带数字的控制动作（提价/降价/增加预算/设为/调整到/调至等，同句含不确定性词可豁免）。
- 无 `platform_mechanism_evidence`：不得把“质量分/内部权重/算法权重/平台权重/学习期/流量惩罚/账户权重/降权”等与“导致/因此/是因为/归因于”写成因果。
- 计划含条件式削减（execution_status=conditional 且 impact_direction∈{decrease,remove}）时：草稿出现削减类词（否定/删除/移除/停投/暂停/关停/削减/降价等）的章节不得标“立即/马上/当日/今天起”。
- response_evidence_type=none：不得出现带数字的未来目标/预测句（预计/预期/目标/恢复至/提升至/达到/控制在/维持/将在/承诺等）；`若/如果/假设/情景/敏感性` 开头的条件句可豁免。
PASS 后直接使用该草稿全文；改短/改标题都要重跑。

## 4. delivery_guard.py 的 delivery_contract.json

```bash
python3 .skills/data-analysis/scripts/delivery_guard.py --contract delivery_contract.json --request task_request.txt
```
- `--request` 为用户原始请求的 UTF-8 文本快照（或合同里写 `"request_file": "task_request.txt"`）。文件交付必须提供；每条 acceptance quote 必须能逐字（空白归一化后）在请求中找到。
- 顶层：`request_file`、`source_files[{path}]`、`files[]`、`item_lists[]`、`claims[]`、`acceptance_items[]`、`claims_required`（默认 true）。
- `files[]` 每项：`path`（相对合同目录，禁止越界）、`type`（默认按扩展名）、`exact_name`、`min_size_bytes`、`max_size_bytes`；
  - xlsx：`exact_sheet_names`（顺序+名称全等）、`required_sheet_names`、`min_charts`（统计 xl/charts/chart*.xml）、`sheets[{name, header_row, exact_headers, data_rows{exact|min|max}, require_formulas}]`；
  - docx：`required_text[]`、`min_tables`；
  - csv：`encoding`、`exact_headers`、`data_rows{exact|min|max}`；
  - pdf：仅校验 `%PDF-` 文件头；md/txt/html/json 等文本：`required_text[]`、`min_chars`、`max_chars`。
- `item_lists[]`：`{name, min_items, max_items, max_chars, required_fields[], items[{text, ...}]}`。
- `claims[]`：`{label, authority: source_field|derived, source_value, computed_value, artifact_value, summary_value, tolerance, formula?}`。
  - 数值层按 tolerance 比较（默认 0，需设合理容差如 0.01）；文本层去空白后全等；数值必须是有限数。
  - `authority=derived` 必须有 `formula`；以 computed_value 为锚点比较四层。`authority=source_field` 以 source_value 为锚点；
  - 可选 `source_lookup: {path, sheet, label, value_offset?}`（仅 xlsx/xlsm）：脚本在源表指定 sheet 找唯一等于 label 的单元格，读其右侧（value_offset 默认 [0,1]）单元格并换算为数值，要求与 source_value 一致。其他格式源表请登记可复算的 source_value 并在 evidence 里写来源。
- `acceptance_items[]`：`{quote, status:"pass", evidence}`；quote 必须是用户原话中的约束片段（不能编造或改写），evidence 写最终文件的回读证据（文件名/sheet/单元格/行数）。
- 本脚本**不做**推荐对象资格/建议区间重叠的领域校验（依赖具体业务对象，见 excel-report-output.md 的人工自查）。原上游针对特定选品案例的 target_scope/recommendations 字段未移植。

示例（节选）：
```json
{
  "source_files": [{"path": "source.xlsx"}],
  "files": [
    {"path": "out/report.xlsx", "type": "xlsx", "exact_name": "report.xlsx",
     "exact_sheet_names": ["Dashboard", "明细"],
     "sheets": [
       {"name": "Dashboard", "header_row": 1, "exact_headers": ["指标", "数值"], "data_rows": {"exact": 3}, "require_formulas": true},
       {"name": "明细", "header_row": 1, "exact_headers": ["业务键", "金额"], "data_rows": {"exact": 5}}
     ]},
    {"path": "out/summary.md", "type": "md", "required_text": ["总销售额 24,000"], "min_chars": 20}
  ],
  "claims": [
    {"label": "总销售额", "authority": "source_field", "source_value": 24000, "computed_value": 24000,
     "artifact_value": 24000, "summary_value": 24000, "tolerance": 0.01,
     "source_lookup": {"path": "source.xlsx", "sheet": "汇总", "label": "总销售额"}},
    {"label": "客单价", "authority": "derived", "formula": "总销售额 / 订单数", "source_value": 200,
     "computed_value": 200.0, "artifact_value": 200.0, "summary_value": 200, "tolerance": 0.01}
  ],
  "acceptance_items": [
    {"quote": "请输出 report.xlsx（含 Dashboard、明细 两个 sheet），文件名必须为 report.xlsx", "status": "pass", "evidence": "out/report.xlsx 已回读两个 sheet 与表头"},
    {"quote": "并给出一份 summary.md 摘要", "status": "pass", "evidence": "out/summary.md 存在且含关键数字"}
  ]
}
```

## 5. final_facts.py 的 metric_registry.json

```json
{
  "metrics": [{
    "metric_id": "sales", "label": "总销售额", "authority": "source_field",
    "source_value": 24000, "computed_value": 24000, "artifact_value": 24000, "value": 24000,
    "unit": "元", "period": "2024-01..2024-08",
    "source": "source.xlsx!汇总!B2", "artifact_source": "report.xlsx!Dashboard!B2（回读）", "tolerance": 0.01
  }, {
    "metric_id": "aov", "label": "客单价", "authority": "derived", "formula": "总销售额 / 订单数",
    "source_value": 200, "computed_value": 200.0, "artifact_value": 200.0, "value": 200.0,
    "unit": "元", "period": "2024-01..2024-08", "source": "派生", "artifact_source": "summary.md（回读）", "tolerance": 0.01
  }]
}
```
- 必填字段：`metric_id, label, authority, source_value, computed_value, artifact_value, value, unit, period, source, artifact_source`；derived 另需非空 `formula`；tolerance 默认 0。
- `--ids a,b` 只输出指定指标；`--format markdown|json`；`--output` 写文件。
- 失败（缺字段/重复 id/非有限数/跨层不一致/derived 缺 formula）退出码 2，不输出摘要。
- Markdown 输出列：指标 | 期间/范围 | 值 | 单位 | 权威来源 | 最终产物回读来源。最终回复的关键数字**只逐项复制该表**。

## 6. evidence_audit.py 的 spec 文件

- `rule-check`：`--input a.csv [b.csv ...] --keys user,month --metric amount --op gt --threshold 50000`；同表头多文件合并；按业务键聚合后比较 `sum(metric) op threshold`；输出 `row_count/group_count/candidate_group_count/violation_count/compliant_split_count/violations[].{key,aggregate,evidence[{source,row,value}]}`。候选多行数≠违规数。
- `set-audit`：spec = `{"sets": {"高额": [{"field":"amount","op":"gt","value":"100"}], "正常": [{"field":"status","op":"eq","value":"ok"}]}}`；op 支持 gt/ge/lt/le/eq/ne/contains/not_contains；输出 sets/intersections/union 的 size 与 ids（`--max-ids` 默认 500 截断）。
- `reconcile`：spec = `{"tolerance": 0.01, "claims": [{"name":"营收合计","reported":1300,"components":[1200,100]}]}`；reported 减去 sum(components) 超出容差即 FAIL，退出码 1。
- `record-reconcile`：`--source src.csv --output artifact.csv --keys id --fields amount,status [--tolerance 1e-6]`；输出 duplicate_keys、only_source、only_output、value_mismatches；数值按容差、文本去空白后全等；通过退出码 0，不一致 1，缺字段 2。

## 7. analysis_toolkit.py 子命令参数

| 子命令 | 参数 | 关键输出 |
|---|---|---|
| funnel | 位置参数 步骤=人数（≥2 步，逐步不增） | rows[{step,count,step_conv,cum_conv,loss,loss_share}], overall_conv, worst_step_by_rate, worst_step_by_loss |
| ab_rate | --nA --xA --nB --xB [--ratio 1:1] | rate_A/B, abs_diff, rel_lift, ci95_abs, z, p, significant, srm |
| ab_paired_binary | --both_correct --treatment_only --control_only --both_wrong [--bootstrap 10000 --seed 42 --alpha 0.05] | pairs, four_cell_counts, treatment_rate, control_rate, abs_diff, rel_lift, discordant_pairs, mcnemar_exact_two_sided_p, ci_abs_paired_bootstrap, bootstrap_repetitions, bootstrap_seed, raw_significant |
| ab_mean | --nA --meanA --stdA --nB --meanB --stdB | diff, rel_lift, ci95, z, p, significant |
| srm | --nA --nB [--ratio 1:1] | chi2, p, srm_violation（p<0.001） |
| mde | --n --base [--power 0.8] | abs_mde, rel_mde |
| p_adjust | --pvalues 0.01,0.02 --method holm 或 bonferroni [--alpha 0.05] | raw_pvalues, adjusted_pvalues, reject_adjusted, family_size, method |

小 p 值以科学计数（<1e-6）输出，避免四舍五入为 0.0 被误读。错误参数返回退出码 2 并在 stdout 输出 `{"ok": false, "error": "..."}`。

## 8. cashflow_audit.py

```bash
python3 .skills/data-analysis/scripts/cashflow_audit.py 现金流量表.xlsx --output audit.json --markdown-output anomalies.md
```
- 自动扫描所有含“项目/本期金额”表头的 sheet；检查流入小计、流出小计、活动净额、现金及现金等价物净增加额、期末现金余额；输出 `checks[]`（含 status PASS/FAIL、source_value、recomputed_value、difference、period、section、relation、row）、`anomalies[]`、`anomaly_count`、`anomaly_markdown`。
- 期间取 sheet 名或表头标签中的四位年份；无年份时 period 为空，异常表回退显示 sheet 名。`skipped_sheets` 列出无该表头的 sheet。
- 最终答案必须原样包含 `anomalies.md` 的逐期异常表（期间、活动、恒等式、源表值、重算值、差异）；异常口径见 financial-diagnostics.md。

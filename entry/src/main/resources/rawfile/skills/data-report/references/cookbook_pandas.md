# Cookbook · 设备内 pandas/scipy 深度分析模板

设备内原生 CPython 已内置 pandas / numpy / scipy / openpyxl，可在 <code>run_python</code> 中直接写脚本做更深的统计与检验。常用模板如下（列名用占位符替换）。脚本内置的 xlsx_analyze 已覆盖描述统计与 13 类事实发现；需要假设检验、分层对比、更复杂的归因时用本文件模板。**数字必须回到同一数据源与口径，并经过 spot check。**

## 1. 按 INSPECT 规格读表

<pre>import pandas as pd
spec = {"header_row_1_based": 2, "columns": ["订单编号", "日期", "区域", "渠道", "品类", "销售额", "订单量", "毛利率", "备注"]}
df = pd.read_excel("data.xlsx", sheet_name="销售明细", header=spec["header_row_1_based"] - 1)
df = df[~df["订单编号"].astype(str).str.match(r"^(合计|总计|小计|Total|Subtotal)", case=False, na=False)]
df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
df["销售额"] = pd.to_numeric(df["销售额"].astype(str).str.replace(",", "").str.replace("万", "e4").str.replace("元", ""), errors="coerce")
print(df.dtypes, len(df))
</pre>
- 标题行/多级表头/重复列名按 INSPECT 的 <code>suggested_read_code</code> 处理；汇总行剔除规则与 xlsx_analyze 保持一致。
- 多 sheet：<code>sheets = pd.read_excel(path, sheet_name=None, header=...)</code> 逐个看 role；不要默认只读第一个。

## 2. 贡献度与归因

<pre># 两期总量变化的分段贡献（仅当各分段完备且加总 ≈ 总变化时才可称贡献占比）
now = df[df["日期"].between("2024-05-01", "2024-05-31")].groupby("区域")["销售额"].sum()
prev = df[df["日期"].between("2024-04-01", "2024-04-30")].groupby("区域")["销售额"].sum()
delta = (now - prev).fillna(0)
contrib = delta / delta.sum()
print(pd.DataFrame({"prev": prev, "now": now, "delta": delta, "contrib": contrib}).sort_values("delta", ascending=False))
</pre>

<pre># 率指标的 mix-shift 分解（转化率 = 转化数/访问数；按渠道分组建模）
# 总率变化 = Σ(占比变化_i × 基期率_i) [结构效应] + Σ(本期占比_i × 率变化_i) [组内效应]
# 需先保证各渠道总和 = 总量、分母一致、覆盖完整；否则只报告各渠道变化不做加总分解
</pre>

## 3. 独立两组 AB 检验（scipy）

<pre>from scipy import stats
control = df[df["组别"] == "A"]["客单价"].dropna()
treatment = df[df["组别"] == "B"]["客单价"].dropna()
t, p = stats.ttest_ind(control, treatment, equal_var=False)  # Welch t 检验（小样本更稳）
diff = treatment.mean() - control.mean()
se = (treatment.var(ddof=1) / len(treatment) + control.var(ddof=1) / len(control)) ** 0.5
ci_low, ci_high = diff - 1.96 * se, diff + 1.96 * se
print(f"n=({len(control)},{len(treatment)}) diff={diff:.4f} 95%CI=[{ci_low:.4f},{ci_high:.4f}] t={t:.3f} p={p:.5f}")

# 比例指标：优先用 data-analysis 的 analysis_toolkit.py（纯标准库、确定性），或 scipy 卡方
table = [[150, 850], [180, 820]]  # [[A_conv, A_no], [B_conv, B_no]]
chi2, p, dof, expected = stats.chi2_contingency(table, correction=False)
</pre>
- 报告须含 p 值或 95% CI 至少一项，并说明设计（独立/成对/聚类）与多重比较处理；样本很小（任一组 n<30）时不强求 p，报绝对差+建议扩样本；成对二元用 McNemar（<code>analysis_toolkit.py ab_paired_binary</code> 或 statsmodels 若可用）。
- scipy 版本功能：chi2_contingency 默认 Yates 校正仅 2x2；如需与 analysis_toolkit 的 z 检验对齐，注意口径一致并在报告注明方法。

## 4. 分群/交叉/贡献定位

<pre>df["is_outlier"] = False
grp_mean = df.groupby("区域")["销售额"].transform("mean")
grp_std = df.groupby("区域")["销售额"].transform("std")
df["z"] = (df["销售额"] - grp_mean) / grp_std
# 分组小计校验：分组之和 == 总量（剔除汇总行后）
print(df["销售额"].sum(), df.groupby("区域")["销售额"].sum().sum())
# 交叉表均值与样本量
pivot_mean = df.pivot_table(values="销售额", index="区域", columns="品类", aggfunc="mean")
pivot_n = df.pivot_table(values="销售额", index="区域", columns="品类", aggfunc="count")
print(pivot_mean.round(2)); print(pivot_n)
</pre>

## 5. 时间序列与异常

<pre>monthly = df.set_index("日期")["销售额"].resample("MS").sum()
mom = monthly.pct_change() * 100
rolling_mean = monthly.rolling(3, min_periods=2).mean()
# 判定异常前先看业务事件/口径变更；不要仅凭一个尖峰就写原因
</pre>
- 尺度：日/周/月粒度按时间跨度选择；缺失期间补零还是留空须说明（<code>resample("MS").sum()</code> 会把无数据月补 0；若该月无业务日应留空，先 reindex 再说明）；报告口径“按月求和，缺失月份不补 0”。
- 趋势前后半比较/斜率/R² 可用 xlsx_analyze 的 trend finding 直接取（已含 periods/slope/r2/missing_periods）。

## 6. JSON 安全写出（最高频错误）

pandas/numpy 标量默认不可 JSON 序列化：

<pre>import json, math
import numpy as np, pandas as pd
def _js(o):
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, np.floating): return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, (np.bool_, bool)): return bool(o)
    if isinstance(o, pd.Timestamp): return o.isoformat()
    if hasattr(o, "tolist"): return o.tolist()
    return str(o)
json.dump(payload, open("spec.json", "w", encoding="utf-8"), ensure_ascii=False, allow_nan=False, default=_js)
</pre>
- 千分位格式 <code>f"{v:,}"</code> 只对数字用；字符串先转数值；None/NaN 显示为“—”不要 f-string 输出 nan。
- 写 CSV 用 <code>encoding="utf-8-sig"</code>；duckdb 不可用时统一走 pandas/openpyxl。

## 7. 给 report_spec.json 的准备

- KPI/图表/洞察数字先从上面的 DataFrame 结果算成 dict（如 <code>kpis = {...}</code>），print 留痕，再写入 spec；不要从不同聚合口径各抄一遍。
- 每个图表 series.values 至少 assert 一个非空值；assert 所有值有限（<code>math.isfinite</code> 或 <code>pd.notna</code>）。
- 用 <code>json.dumps(..., allow_nan=False)</code> 写 spec，避免 NaN 流入 HTML 校验失败。

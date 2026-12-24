#!/usr/bin/env python3
"""实验数据分析工具 v2（实验数据 → 信度 / 操纵检验 / ANOVA 决策树 / 简单效应 / 中介 / 报告）。

用法:
  python3 exp_analysis.py config.json                       # 类型1 基础组间设计：完整分析，输出 JSON + Markdown (+ 交互图)
  python3 exp_analysis.py config.json --check-only          # 只校验配置与数据列
  python3 exp_analysis.py --icc data.csv --group class --dv Y
  python3 exp_analysis.py --rm-anova data.csv --subject id --within time --dv Y
  python3 exp_analysis.py --mixed-anova data.csv --subject id --within time --between group --dv Y

能力边界（v2）:
  * 类型1 基础被试间设计（1–4 个因素，含 2×2、2×2×2、3 水平等）：完整主流程。
  * 有限 CLI：ICC(1) 诊断（不等于多层模型）、单因素被试内重复测量 ANOVA（含 Mauchly/GG/HF 校正）、
    单组间因素 × 单被试内因素的混合 ANOVA（含简单效应）。
  * 仅提供方法选择与模板（脚本不执行）：多层/HLM、交叉随机效应、刺激物抽样 LMM、复杂重复测量、CFA/SEM。
  * 不再支持 .sav（SPSS）；请先导出为 CSV / XLSX。配置里的 data_file/output_dir 默认相对工作区当前目录。

依赖:
  * 必需：numpy（随包）。scipy 可选：存在时用 scipy.stats 计算分布尾概率；不存在时用内置
    正则化不完全 Beta/Gamma 函数实现 t/F/χ² 精确尾概率（纯标准库 math，已用已知临界值校验）。
  * 不再依赖 statsmodels / pingouin / pyreadstat / pandas。
  * 交互图可选：matplotlib（缺失时跳过交互图，其余分析照常）。

统计口径与限制（详见 references/）:
  * 被试间 ANOVA：效应编码（sum-to-zero）全因子模型，Type III SS = 去掉该项列后的 SSE 减少量；
    平衡设计下等价于经典 ANOVA；单元样本量严重不平衡/空单元时可能降低稳健性，报告会给出 n。
  * 方差齐性：Brown-Forsythe（中位数中心化 Levene）检验；两组比较方差不齐时自动改用 Welch t。
  * 事后比较：不再使用 Tukey HSD（依赖 statsmodels/pingouin 的 studentized range），改用基于模型误差均方的
    Holm–Bonferroni 校正成对比较（更保守、在纯标准库环境也可复现），报告原始 p 与校正 p。
  * 简单效应：2 水平焦点因素用独立样本 t（自动 Welch）+ Cohen's d；3+ 水平用单因素 ANOVA + Holm 成对比较；
    同一焦点因素族内对 p 做 Holm 校正。
  * 中介/被调节中介：OLS + 百分位 Bootstrap（默认 5000 次，可设 seed 复现）；间接效应只报 Bootstrap CI，不报 p；
    Index of Moderated Mediation 以 CI 不含 0 为判据；连续调节变量先均值中心化，条件值为 ±1 SD。
  * 缺失数据：不插补。各分析采用该分析涉及的变量完整案例（listwise）；报告给出 n 与排除数，
    并在局限中说明完整案例分析的前提假设。
  * 退出码：0 成功；1 配置/输入错误；2 数据格式或依赖错误；3 统计执行错误。
"""
from __future__ import annotations

import argparse
import csv
import io
import itertools
import json
import math
import os
import random
import sys
import traceback
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

EXIT_OK = 0
EXIT_CONFIG_ERROR = 1
EXIT_DATA_FORMAT = 2
EXIT_STATS_ERROR = 3

SCRIPT_VERSION = "2.0.0"

try:
    import numpy as np
except ImportError as exc:  # pragma: no cover
    print("[exp_analysis] 错误: 需要 numpy（随包提供）。", file=sys.stderr)
    sys.exit(EXIT_DATA_FORMAT)

try:
    from scipy import stats as _sps  # type: ignore
    HAS_SCIPY = True
except Exception:  # pragma: no cover - 取决于运行环境
    _sps = None
    HAS_SCIPY = False

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as _plt
    import matplotlib.font_manager as _fm
    HAS_MPL = True
except Exception:  # pragma: no cover
    _plt = None
    _fm = None
    HAS_MPL = False


class ConfigError(Exception):
    """配置或输入错误（退出码 1）。"""


class DataFormatError(Exception):
    """数据格式/依赖错误（退出码 2）。"""


class StatsError(Exception):
    """统计执行错误（退出码 3）。"""


# ═══════════════════════════════════════════════════════════════════════════
# 一、分布函数：scipy 可用时用 scipy.stats；否则用纯标准库精确实现
# ═══════════════════════════════════════════════════════════════════════════
def _betacf(a, b, x):
    """连分式展开（Numerical Recipes betacf），用于正则化不完全 Beta 函数。"""
    MAXIT = 300
    EPS = 3e-14
    FPMIN = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def _betai(a, b, x):
    """正则化不完全 Beta 函数 I_x(a, b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _gammaincc(a, x):
    """正则化上不完全 Gamma 函数 Q(a, x)（级数/连分式），用于 χ² 尾概率。"""
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        ap = a
        summ = 1.0 / a
        delta = summ
        for _ in range(2000):
            ap += 1.0
            delta *= x / ap
            summ += delta
            if abs(delta) < abs(summ) * 1e-15:
                break
        return 1.0 - summ * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b = x + 1.0 - a
    c = 1e300
    d = 1.0 / b
    h = d
    for i in range(1, 2000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def t_sf_two(t, df):
    """双尾 t 检验 p 值 P(|T_df| >= |t|)。"""
    if df is None or df <= 0:
        return None
    if t is None or (isinstance(t, float) and math.isnan(t)):
        return None
    if math.isinf(t):
        return 0.0
    t = abs(float(t))
    if HAS_SCIPY:
        return float(2.0 * _sps.t.sf(t, df))
    x = df / (df + t * t)
    return float(_betai(df / 2.0, 0.5, x))


def f_sf(F, d1, d2):
    """F 分布上尾概率 P(F_{d1,d2} >= F)。"""
    if d1 is None or d2 is None or d1 <= 0 or d2 <= 0:
        return None
    F = float(F)
    if math.isnan(F):
        return None
    if math.isinf(F):
        return 0.0
    if F <= 0.0:
        return 1.0
    if HAS_SCIPY:
        return float(_sps.f.sf(F, d1, d2))
    x = d2 / (d2 + d1 * F)
    return float(_betai(d2 / 2.0, d1 / 2.0, x))


def chi2_sf(x, df):
    """χ² 分布上尾概率 P(χ²_df >= x)。"""
    if df is None or df <= 0:
        return None
    x = float(x)
    if x <= 0.0:
        return 1.0
    if HAS_SCIPY:
        return float(_sps.chi2.sf(x, df))
    return float(_gammaincc(df / 2.0, x / 2.0))


def t_cdf(t, df):
    return 1.0 - 0.5 * t_sf_two(t, df)


def t_crit(df, alpha=0.05):
    """双尾临界值 t_{1-alpha/2, df}（二分法，精度 1e-9）。"""
    if df is None or df <= 0:
        return None
    target = 1.0 - alpha / 2.0
    lo, hi = 0.0, 4.0
    while t_cdf(hi, df) < target and hi < 1e6:
        hi *= 2.0
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if t_cdf(mid, df) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def p_asterisks(p):
    if p is None:
        return ""
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    if p < 0.10:
        return "†"
    return ""


def format_p(p):
    if p is None:
        return "N/A"
    if p < 0.001:
        return "<.001"
    return f"{p:.3f}"


def format_p_eq(p):
    """用于 'p = .023' 形式。"""
    if p is None:
        return "p = N/A"
    if p < 0.001:
        return "p < .001"
    return f"p = {p:.3f}"


# ═══════════════════════════════════════════════════════════════════════════
# 二、基础统计与 OLS（numpy）
# ═══════════════════════════════════════════════════════════════════════════
def _arr(values):
    return np.asarray([float(v) for v in values], dtype=float)


def _mean(values):
    if values is None or len(values) == 0:
        return None
    return float(np.mean(_arr(values)))


def _sd(values, ddof=1):
    n = len(values)
    if n < 2 or n - ddof <= 0:
        return None
    return float(np.std(_arr(values), ddof=ddof))


def _sem(values):
    sd = _sd(values)
    if sd is None:
        return None
    return sd / math.sqrt(len(values))


def _median(values):
    if not values:
        return None
    return float(np.median(_arr(values)))


def descriptives(values):
    vals = [float(v) for v in values if v is not None]
    n = len(vals)
    d = {"n": n, "mean": _mean(vals), "sd": _sd(vals), "min": min(vals) if vals else None, "max": max(vals) if vals else None, "median": _median(vals)}
    d["sem"] = _sem(vals)
    return d


def auto_welch(a, b):
    """根据 Brown-Forsythe 方差齐性检验决定是否用 Welch t。返回 (welch: bool, levene dict 或 None)。"""
    a = [float(v) for v in a]
    b = [float(v) for v in b]
    if len(a) < 2 or len(b) < 2:
        return False, None
    lev = levene_bf([a, b])
    if lev is None:
        return False, None
    return (lev["p"] is not None and lev["p"] < 0.05), lev


def ttest_ind(a, b, welch=None):
    """两组独立样本 t 检验（默认自动判断 Welch；也可显式 welch=True/False）。返回 dict。"""
    a = [float(v) for v in a if v is not None]
    b = [float(v) for v in b if v is not None]
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        raise StatsError(f"独立样本 t 检验每组至少需要 2 个有效观测（当前 n1={n1}, n2={n2}）")
    m1, m2 = _mean(a), _mean(b)
    v1, v2 = _sd(a) ** 2, _sd(b) ** 2
    diff = m1 - m2
    lev = None
    if welch is None:
        welch, lev = auto_welch(a, b)
    if welch:
        se2 = v1 / n1 + v2 / n2
        df = (se2 ** 2) / (((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)) if se2 > 0 else n1 + n2 - 2
        method = "welch"
    else:
        sp2 = ((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2)
        se2 = sp2 * (1.0 / n1 + 1.0 / n2)
        df = n1 + n2 - 2
        method = "student"
    se = math.sqrt(se2) if se2 > 0 else 0.0
    if se == 0.0:
        t = 0.0 if diff == 0 else math.copysign(float("inf"), diff)
        p = 1.0 if diff == 0 else 0.0
    else:
        t = diff / se
        p = t_sf_two(t, df)
    pooled_sd = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    d = (diff / pooled_sd) if pooled_sd > 0 else None
    g = (d * (1.0 - 3.0 / (4.0 * (n1 + n2) - 9.0))) if d is not None and (4 * (n1 + n2) - 9) > 0 else None
    tc = t_crit(df, 0.05)
    ci_low = diff - tc * se if tc is not None and se > 0 else None
    ci_high = diff + tc * se if tc is not None and se > 0 else None
    return {
        "method": method, "welch": bool(welch), "n1": n1, "n2": n2, "m1": m1, "sd1": _sd(a), "m2": m2, "sd2": _sd(b),
        "mean_diff": diff, "se": se, "t": _safe_float(t), "df": _safe_float(df), "p": _safe_float(p),
        "ci_low": _safe_float(ci_low), "ci_high": _safe_float(ci_high), "cohen_d": _safe_float(d), "hedges_g": _safe_float(g),
        "levene": lev,
    }


def paired_ttest(a, b):
    """配对样本 t 检验（a、b 按同一被试对齐）。返回 diff = a - b 的检验结果与 dz。"""
    a = [float(v) for v in a]
    b = [float(v) for v in b]
    n = len(a)
    if n != len(b) or n < 2:
        raise StatsError(f"配对 t 检验至少需要 2 对有效观测（当前 {n}）")
    d = [x - y for x, y in zip(a, b)]
    md = _mean(d)
    sd = _sd(d)
    se = sd / math.sqrt(n) if sd is not None else 0.0
    if se == 0.0:
        t = 0.0 if md == 0 else math.copysign(float("inf"), md)
        p = 1.0 if md == 0 else 0.0
    else:
        t = md / se
        p = t_sf_two(t, n - 1)
    dz = (md / sd) if sd and sd > 0 else None
    tc = t_crit(n - 1, 0.05)
    return {
        "n_pairs": n, "mean_a": _mean(a), "sd_a": _sd(a), "mean_b": _mean(b), "sd_b": _sd(b),
        "mean_diff": md, "sd_diff": sd, "se": se, "t": _safe_float(t), "df": n - 1, "p": _safe_float(p),
        "cohen_dz": _safe_float(dz),
        "ci_low": _safe_float(md - tc * se) if tc is not None and se > 0 else None,
        "ci_high": _safe_float(md + tc * se) if tc is not None and se > 0 else None,
    }


def levene_bf(groups):
    """Brown-Forsythe 方差齐性检验（对 |x - 组中位数| 做单因素 ANOVA）。返回 F/p 或 None。"""
    cleaned = [[float(v) for v in g if v is not None] for g in groups]
    cleaned = [g for g in cleaned if len(g) >= 2]
    k = len(cleaned)
    if k < 2:
        return None
    z = [np.abs(_arr(g) - np.median(_arr(g))) for g in cleaned]
    N = sum(len(g) for g in z)
    if N <= k:
        return None
    grand = float(np.mean(np.concatenate(z)))
    ssb = sum(len(g) * (float(np.mean(g)) - grand) ** 2 for g in z)
    ssw = sum(float(np.sum((g - float(np.mean(g))) ** 2)) for g in z)
    df1, df2 = k - 1, N - k
    if ssw == 0.0:
        F = 0.0 if ssb == 0.0 else float("inf")
        p = 1.0 if ssb == 0.0 else 0.0
    else:
        F = (ssb / df1) / (ssw / df2)
        p = f_sf(F, df1, df2)
    return {"F": _safe_float(F), "df1": df1, "df2": df2, "p": _safe_float(p), "center": "median", "test": "Brown-Forsythe (Levene, center=median)"}


def oneway_anova(groups):
    """单因素 ANOVA（独立组）。返回 SS/MS/F/p/eta 平方。"""
    cleaned = [[float(v) for v in g if v is not None] for g in groups]
    cleaned = [g for g in cleaned if len(g) >= 1]
    k = len(cleaned)
    N = sum(len(g) for g in cleaned)
    if k < 2 or N <= k:
        raise StatsError(f"单因素方差分析需要至少 2 组且总样本量 > 组数（当前 k={k}, N={N}）")
    allv = np.concatenate([_arr(g) for g in cleaned])
    grand = float(np.mean(allv))
    ssb = float(sum(len(g) * (_mean(g) - grand) ** 2 for g in cleaned))
    ssw = float(sum(np.sum((_arr(g) - _mean(g)) ** 2) for g in cleaned))
    df1, df2 = k - 1, N - k
    msb, msw = ssb / df1, ssw / df2
    F = (msb / msw) if msw > 0 else (float("inf") if msb > 0 else 0.0)
    p = f_sf(F, df1, df2) if not math.isinf(F) else 0.0
    sst = ssb + ssw
    return {"ss_between": ssb, "ss_within": ssw, "ss_total": sst, "df1": df1, "df2": df2, "ms_between": msb, "ms_within": msw, "F": _safe_float(F), "p": _safe_float(p), "eta2": (ssb / sst) if sst > 0 else None, "eta_p": (ssb / (ssb + ssw)) if (ssb + ssw) > 0 else None}


def holm_adjust(pvals):
    """Holm–Bonferroni 校正；返回校正后 p 列表（与输入同序），保留 None。"""
    idx = [i for i, p in enumerate(pvals) if p is not None]
    m = len(idx)
    out = [None] * len(pvals)
    if m == 0:
        return out
    order = sorted(idx, key=lambda i: pvals[i])
    running = 0.0
    for rank, i in enumerate(order):
        adj = min(1.0, pvals[i] * (m - rank))
        running = max(running, adj)
        out[i] = running
    return out


def _until_holm(items, pkey="p_raw", outkey="p_adj"):
    """对 items 列表的 p_raw 做 Holm 校正并写入 p_adj。"""
    adj = holm_adjust([it.get(pkey) for it in items])
    for it, a in zip(items, adj):
        it[outkey] = a
    return items


def pairwise_posthoc(groups, labels, mse, df_error, alpha=0.05, adjust="holm"):
    """基于误差均方 MSE 的成对比较（Holm–Bonferroni 校正）。groups/labels 按组顺序。"""
    items = []
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            gi = [float(v) for v in groups[i] if v is not None]
            gj = [float(v) for v in groups[j] if v is not None]
            if len(gi) < 2 or len(gj) < 2:
                continue
            mi, mj = _mean(gi), _mean(gj)
            se = math.sqrt(mse * (1.0 / len(gi) + 1.0 / len(gj))) if mse > 0 else 0.0
            diff = mi - mj
            if se == 0:
                t = 0.0 if diff == 0 else math.copysign(float("inf"), diff)
                p = 1.0 if diff == 0 else 0.0
            else:
                t = diff / se
                p = t_sf_two(t, df_error)
            items.append({"a": labels[i], "b": labels[j], "mean_a": mi, "mean_b": mj, "diff": diff, "se": se, "t": _safe_float(t), "df": df_error, "p_raw": _safe_float(p)})
    adj = holm_adjust([it["p_raw"] for it in items])
    m = len(items)
    tc = t_crit(df_error, alpha / max(1, m)) if m > 0 else None
    for it, pa in zip(items, adj):
        it["p_adj"] = pa
        it["significant"] = bool(pa is not None and pa < alpha)
        if tc is not None:
            it["ci_low"] = _safe_float(it["diff"] - tc * it["se"])
            it["ci_high"] = _safe_float(it["diff"] + tc * it["se"])
        else:
            it["ci_low"] = it["ci_high"] = None
    return items


def _ols(y, X, names):
    """带截距（调用方负责）的 OLS；返回系数表与模型摘要。"""
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    n, p = X.shape
    if n <= p:
        raise StatsError(f"OLS 观测数不足以估计 {p} 个参数（n={n}）")
    rank = int(np.linalg.matrix_rank(X))
    if rank < p:
        raise StatsError(f"设计矩阵奇异（rank={rank} < 参数数 {p}）：可能存在空单元格、因素水平完全共线或某个协变量为常数")
    xtx = X.T @ X
    inv = np.linalg.inv(xtx)
    beta = inv @ (X.T @ y)
    resid = y - X @ beta
    sse = float(resid @ resid)
    df_resid = n - p
    mse = sse / df_resid
    cov = mse * inv
    se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    tvals = []
    pvals = []
    for b, s in zip(beta, se):
        if s == 0.0:
            if abs(b) < 1e-12:
                tvals.append(0.0)
                pvals.append(1.0)
            else:
                tvals.append(float("inf") * (1 if b > 0 else -1))
                pvals.append(0.0)
        else:
            tv = float(b / s)
            tvals.append(tv)
            pvals.append(t_sf_two(tv, df_resid))
    ybar = float(np.mean(y))
    sst = float(np.sum((y - ybar) ** 2))
    r2 = (1.0 - sse / sst) if sst > 0 else None
    adj_r2 = (1.0 - (1.0 - r2) * (n - 1) / df_resid) if r2 is not None else None
    df_model = p - 1
    if df_model > 0 and mse > 0:
        F = ((sst - sse) / df_model) / mse
        pF = f_sf(F, df_model, df_resid)
    elif df_model > 0 and mse == 0:
        F = float("inf") if (sst - sse) > 0 else 0.0
        pF = 0.0 if (sst - sse) > 0 else 1.0
    else:
        F = None
        pF = None
    coefs = []
    for name, b, s, tv, pv in zip(names, beta, se, tvals, pvals):
        coefs.append({"term": name, "B": _safe_float(float(b)), "SE": _safe_float(float(s)), "t": _safe_float(tv), "p": _safe_float(pv), "sig": p_asterisks(pv)})
    return {
        "n": n, "df_model": df_model, "df_resid": df_resid, "sse": sse, "mse": mse,
        "r_squared": _safe_float(r2), "adj_r_squared": _safe_float(adj_r2), "F": _safe_float(F), "p_F": _safe_float(pF),
        "coefficients": coefs, "_beta": [float(x) for x in beta], "_X": X,
    }


def _safe_float(v):
    """把 numpy/float 转 Python float；NaN/Inf → None（JSON 安全）。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _sanitize(obj):
    """递归清洗为 JSON 安全对象（numpy 类型、NaN/Inf → None）。"""
    if isinstance(obj, dict):
        return {str(k): _sanitize(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, (np.floating, np.integer)):
        obj = obj.item()
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return obj


# ═══════════════════════════════════════════════════════════════════════════
# 三、数据加载、编码、量表信度
# ═══════════════════════════════════════════════════════════════════════════
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", ".", "—", "-"}


def _coerce_cell(raw):
    if raw is None:
        return None
    if isinstance(raw, (int, float, np.integer, np.floating)):
        v = float(raw)
        if math.isnan(v):
            return None
        return int(v) if float(v).is_integer() and abs(v) < 1e15 else v
    s = str(raw).strip()
    if s.lower() in MISSING_TOKENS:
        return None
    s2 = s.replace(",", "")
    try:
        v = float(s2)
        if math.isnan(v):
            return None
        return int(v) if float(v).is_integer() and abs(v) < 1e15 else v
    except ValueError:
        return s


def _detect_csv_dialect(text):
    sample = text[:8192]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        first = sample.splitlines()[0] if sample.splitlines() else ""
        if "\t" in first:
            class _D:
                delimiter = "\t"
                quotechar = '"'
                doublequote = True
                skipinitialspace = True
                lineterminator = "\r\n"
                quoting = csv.QUOTE_MINIMAL
            return _D
        return csv.excel


def load_data(path):
    """加载 CSV/TSV/XLSX 为 (columns, rows[list[dict]])；.sav 不再支持。"""
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"数据文件不存在: {path}")
    ext = p.suffix.lower()
    if ext == ".sav":
        raise DataFormatError("不再支持 .sav（SPSS）文件：本脚本已去除 pyreadstat/SPSS 依赖。请先在 SPSS/R/pandas 中导出为 CSV 或 XLSX 后重试。")
    if ext in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise DataFormatError("读取 .xlsx 需要 openpyxl；未安装时请导出为 CSV。") from exc
        try:
            wb = load_workbook(str(p), read_only=True, data_only=True)
        except Exception as exc:
            raise DataFormatError(f"无法读取工作簿: {exc}") from exc
        ws = wb[wb.sheetnames[0]]
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        if not raw_rows:
            raise DataFormatError("Excel 工作表为空")
        headers = [str(h).strip() if h is not None else f"col{i+1}" for i, h in enumerate(raw_rows[0])]
        while headers and headers[-1].startswith("col") and all((len(r) <= len(headers) - 1 or r[len(headers) - 1] in (None, "")) for r in raw_rows[1:]):
            headers.pop()
        rows = []
        for r in raw_rows[1:]:
            vals = list(r[: len(headers)]) + [None] * max(0, len(headers) - len(r))
            if all(v is None or str(v).strip() == "" for v in vals):
                continue
            rows.append({h: _coerce_cell(v) for h, v in zip(headers, vals)})
        return headers, rows
    if ext not in (".csv", ".tsv", ".txt"):
        raise DataFormatError(f"不支持的数据格式: {ext}；支持 .csv/.tsv/.txt/.xlsx/.xlsm（.sav 请先转换）。")
    raw_bytes = p.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw_bytes.decode("utf-8", errors="replace")
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise DataFormatError("数据文件为空")
    dialect = _detect_csv_dialect(text)
    reader = csv.reader(io.StringIO(text), dialect)
    raw_rows = [r for r in reader if any(str(c).strip() for c in r)]
    if len(raw_rows) < 2:
        raise DataFormatError("数据文件至少需要表头行与 1 行数据")
    headers = [str(h).strip().lstrip("\ufeff") for h in raw_rows[0]]
    if any(h == "" for h in headers):
        raise DataFormatError(f"表头存在空列名: {headers}")
    seen = set()
    for h in headers:
        if h in seen:
            raise DataFormatError(f"表头存在重复列名: {h}")
        seen.add(h)
    rows = []
    for r in raw_rows[1:]:
        if len(r) > len(headers):
            extra = r[len(headers):]
            if any(str(c).strip() for c in extra):
                raise DataFormatError(f"数据行列数({len(r)})多于表头列数({len(headers)})：{r[:6]}")
        vals = list(r) + [""] * (len(headers) - len(r))
        rows.append({h: _coerce_cell(v) for h, v in zip(headers, vals[: len(headers)])})
    return headers, rows


def _sort_levels(levels):
    try:
        return sorted(levels, key=lambda x: float(x))
    except (TypeError, ValueError):
        return sorted(levels, key=lambda x: str(x))


def encode_factors(rows, factors_cfg):
    """按配置把因素编码为新列（写回 rows 副本），返回 (rows, factors_meta)。"""
    rows = [dict(r) for r in rows]
    meta = {}
    for name, info in factors_cfg.items():
        src = info.get("source_col") or name
        if src not in (rows[0].keys() if rows else []):
            raise ConfigError(f"自变量 {name}: 数据中找不到列 '{src}'")
        raw_vals = [r.get(src) for r in rows]
        mapping_cfg = info.get("levels")
        mapping = {}
        if mapping_cfg:
            for k, v in mapping_cfg.items():
                mapping[str(k).strip()] = v
                try:
                    fk = float(k)
                    if float(fk).is_integer():
                        mapping[str(int(fk))] = v
                    mapping[str(fk)] = v
                except (TypeError, ValueError):
                    pass
        mapped = []
        unmapped = 0
        for rv in raw_vals:
            if rv is None:
                mapped.append(None)
                continue
            if mapping:
                key = str(rv).strip()
                if key in mapping:
                    mapped.append(mapping[key])
                else:
                    try:
                        fk = float(rv)
                        if float(fk).is_integer() and str(int(fk)) in mapping:
                            mapped.append(mapping[str(int(fk))])
                        elif str(fk) in mapping:
                            mapped.append(mapping[str(fk)])
                        else:
                            mapped.append(None)
                            unmapped += 1
                    except (TypeError, ValueError):
                        mapped.append(None)
                        unmapped += 1
            else:
                mapped.append(rv)
        for r, v in zip(rows, mapped):
            r[name] = v
        levels = _sort_levels({v for v in mapped if v is not None})
        if len(levels) == 0:
            raise ConfigError(f"自变量 {name}: 编码后没有任何有效水平（检查 levels 映射与数据值）")
        if len(levels) < 2:
            raise ConfigError(f"自变量 {name}: 编码后仅剩 1 个水平（{levels}），无法做方差分析（检查 levels 映射是否正确）")
        if unmapped:
            info["_unmapped"] = unmapped
        ll = info.get("level_labels")
        if not ll or len(ll) != len(levels):
            ll = [str(lv) for lv in levels]
        meta[name] = {"label": info.get("label") or name, "source_col": src, "levels": levels, "level_labels": list(ll), "unmapped": unmapped}
    return rows, meta


def build_scales(rows, scales_cfg):
    """计算量表均值（可用题项的行均值），返回 (rows, reliability, warnings)。"""
    rows = [dict(r) for r in rows]
    rel = {}
    warnings = []
    for name, items in scales_cfg.items():
        missing_items = [it for it in items if it not in rows[0]]
        if missing_items:
            raise ConfigError(f"量表 {name}: 以下题项在数据中不存在: {missing_items}")
        for r in rows:
            vals = [float(r[it]) for it in items if r.get(it) is not None]
            r[name] = (sum(vals) / len(vals)) if vals else None
        complete = [[float(r[it]) for it in items] for r in rows if all(r.get(it) is not None for it in items)]
        alpha = None
        n_alpha = len(complete)
        note = None
        if len(items) >= 2 and n_alpha >= 3:
            mat = np.asarray(complete, dtype=float)
            item_vars = np.var(mat, axis=0, ddof=1)
            total_var = float(np.var(mat.sum(axis=1), ddof=1))
            k = len(items)
            if total_var > 0:
                alpha = float(k / (k - 1.0) * (1.0 - float(item_vars.sum()) / total_var))
            else:
                note = "总方差为 0，无法计算 alpha"
        elif len(items) < 2:
            note = "单题项，不计算 Cronbach's α"
        else:
            note = f"完整案例仅 {n_alpha} 个，不足以估计 alpha"
        if len(items) >= 2 and n_alpha < len(rows):
            warnings.append(f"量表 {name}: Cronbach's α 基于 {n_alpha}/{len(rows)} 个题项完整案例（listwise）；量表得分使用可用题项均值。")
        rel[name] = {"items": list(items), "n_items": len(items), "alpha": _safe_float(alpha), "n_alpha": n_alpha, "n_total": len(rows), "note": note, "interpretation": alpha_interpretation(alpha)}
    return rows, rel, warnings


def alpha_interpretation(alpha):
    if alpha is None:
        return "不适用"
    if alpha >= 0.9:
        return "优秀"
    if alpha >= 0.8:
        return "良好"
    if alpha >= 0.7:
        return "可接受"
    if alpha >= 0.6:
        return "偏低，需说明"
    return "不可接受"


def complete_mask(rows, cols):
    """返回所有指定列均非缺失的行索引。"""
    out = []
    for i, r in enumerate(rows):
        if all(r.get(c) is not None for c in cols):
            out.append(i)
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 四、被试间 ANOVA（Type III SS，效应编码）、简单效应与操纵检验
# ═══════════════════════════════════════════════════════════════════════════
def _level_label(meta, level):
    try:
        i = meta["levels"].index(level)
    except ValueError:
        return str(level)
    ll = meta.get("level_labels") or []
    return str(ll[i]) if i < len(ll) else str(level)


def _effect_code(values, levels):
    """效应编码（sum-to-zero）：k 水平 → k-1 列；第 k 个水平取 -1。"""
    k = len(levels)
    idx = {lv: i for i, lv in enumerate(levels)}
    out = np.zeros((len(values), k - 1), dtype=float)
    for r, v in enumerate(values):
        i = idx[v]
        if i < k - 1:
            out[r, i] = 1.0
        else:
            out[r, :] = -1.0
    return out


def _design_terms(values_by_factor, fnames):
    """构造全因子效应编码项：返回 [(combo_tuple, cols matrix)]（不含截距）。"""
    factor_cols = {f: _effect_code(values_by_factor[f], values_by_factor["_levels"][f]) for f in fnames}
    terms = []
    nf = len(fnames)
    for order in range(1, nf + 1):
        for combo in itertools.combinations(fnames, order):
            cols = np.ones((len(values_by_factor[fnames[0]]), 1), dtype=float)
            for f in combo:
                cols = cols * factor_cols[f]
            terms.append((combo, cols))
    return terms


def _factorial_anova_core(rows, dv_col, factors_meta, alpha=0.05):
    """对已通过完整案例筛选的行做全因子 Type III SS ANOVA。"""
    fnames = list(factors_meta.keys())
    n = len(rows)
    y = _arr([r[dv_col] for r in rows])
    values = {f: [r[f] for r in rows] for f in fnames}
    values["_levels"] = {f: factors_meta[f]["levels"] for f in fnames}
    empty = []
    for combo in itertools.product(*[factors_meta[f]["levels"] for f in fnames]):
        cnt = sum(1 for r in rows if all(r[f] == lv for f, lv in zip(fnames, combo)))
        if cnt == 0:
            empty.append("×".join(f"{f}={_level_label(factors_meta[f], lv)}" for f, lv in zip(fnames, combo)))
    if empty:
        raise StatsError("存在空单元格，无法估计全因素被试间 ANOVA（效应编码设计矩阵会奇异）：" + "；".join(empty[:8]) + (" 等" if len(empty) > 8 else "") + "。请合并水平、检查编码或改用可估计的模型。")
    terms = _design_terms(values, fnames)

    def _build(term_list):
        cols = [np.ones((n, 1), dtype=float)]
        names = ["Intercept"]
        for combo, mat in term_list:
            cols.append(mat)
            names.extend([f"{'×'.join(combo)}[c{j + 1}]" for j in range(mat.shape[1])])
        return np.column_stack(cols), names

    full_X, full_names = _build(terms)
    full = _ols(y, full_X, full_names)
    sse_full = full["sse"]
    df_resid = full["df_resid"]
    mse_full = full["mse"]
    sst = float(np.sum((y - float(np.mean(y))) ** 2))
    effects = []
    for idx, (combo, mat) in enumerate(terms):
        reduced_terms = [t for j, t in enumerate(terms) if j != idx]
        Xr, names_r = _build(reduced_terms)
        red = _ols(y, Xr, names_r)
        ss = red["sse"] - sse_full
        if ss < 0 and ss > -1e-7 * max(1.0, abs(sse_full)):
            ss = 0.0
        df = mat.shape[1]
        ms = ss / df
        F = (ms / mse_full) if mse_full > 0 else (float("inf") if ms > 0 else 0.0)
        p = f_sf(F, df, df_resid) if not math.isinf(F) else 0.0
        eta_p = ss / (ss + sse_full) if (ss + sse_full) > 0 else None
        effects.append({
            "term": "×".join(combo), "order": len(combo), "_combo": list(combo),
            "ss": _safe_float(ss), "df": df, "df_resid": df_resid, "ms": _safe_float(ms),
            "F": _safe_float(F), "p": _safe_float(p), "eta_p": _safe_float(eta_p), "sig": p_asterisks(p),
        })
    r2 = (1.0 - sse_full / sst) if sst > 0 else None
    adj = (1.0 - (1.0 - r2) * (n - 1) / df_resid) if r2 is not None and df_resid > 0 else None
    return {
        "n": n, "effects": effects,
        "residual": {"ss": _safe_float(sse_full), "df": df_resid, "ms": _safe_float(mse_full)},
        "ss_total": _safe_float(sst), "r_squared": _safe_float(r2), "adj_r_squared": _safe_float(adj),
        "df_model": full_X.shape[1] - 1, "df_resid": df_resid,
        "n_factors": len(fnames), "cell_warning": None,
    }


def _cells_summary(rows, dv_col, factors_meta, alpha=0.05):
    fnames = list(factors_meta.keys())
    cells = []
    for combo in itertools.product(*[factors_meta[f]["levels"] for f in fnames]):
        sub = [float(r[dv_col]) for r in rows if all(r[f] == lv for f, lv in zip(fnames, combo))]
        cells.append({
            "levels": {f: lv for f, lv in zip(fnames, combo)},
            "labels": {f: _level_label(factors_meta[f], lv) for f, lv in zip(fnames, combo)},
            "label": " × ".join(f"{_level_label(factors_meta[f], lv)}" for f, lv in zip(fnames, combo)),
            "n": len(sub), "mean": _mean(sub), "sd": _sd(sub),
        })
    return cells


def simple_effects(rows, dv_col, focal, other_factors, factors_meta, alpha=0.05):
    """简单效应：在 other_factors 的每个水平组合下检验 focal 的效应。

    2 水平焦点：独立样本 t（按 Levene 自动 Welch）+ Cohen's d + 95% CI；
    3+ 水平焦点：单因素 ANOVA + Holm 成对比较。
    同一焦点因素族内对主检验 p 做 Holm 校正。
    """
    focal_meta = factors_meta[focal]
    focal_levels = focal_meta["levels"]
    focal_labels = [_level_label(focal_meta, lv) for lv in focal_levels]
    combos = list(itertools.product(*[factors_meta[o]["levels"] for o in other_factors])) if other_factors else [()]
    out = []
    for combo in combos:
        sub = [r for r in rows if all(r[o] == v for o, v in zip(other_factors, combo))]
        cond_label = " × ".join(f"{factors_meta[o]['label']}={_level_label(factors_meta[o], v)}" for o, v in zip(other_factors, combo)) or "总体"
        groups = [[float(r[dv_col]) for r in sub if r[focal] == lv] for lv in focal_levels]
        ns = [len(g) for g in groups]
        base = {"focal": focal, "focal_label": focal_meta["label"], "condition": cond_label, "conditions": {o: v for o, v in zip(other_factors, combo)}, "condition_labels": {o: _level_label(factors_meta[o], v) for o, v in zip(other_factors, combo)}, "levels": focal_levels, "level_labels": focal_labels}
        if any(k < 2 for k in ns):
            out.append({**base, "test": "skipped", "reason": f"某些水平有效样本 < 2（n={dict(zip(focal_labels, ns))}），无法检验", "p_raw": None})
            continue
        groups_meta = [{"level": lv, "label": lab, "n": k, "mean": _mean(g), "sd": _sd(g)} for lv, lab, g, k in zip(focal_levels, focal_labels, groups, ns)]
        if len(focal_levels) == 2:
            tt = ttest_ind(groups[0], groups[1])
            out.append({
                **base, "test": "t", "groups": groups_meta, "t": tt["t"], "df": tt["df"], "p_raw": tt["p"],
                "mean_diff": tt["mean_diff"], "cohen_d": tt["cohen_d"], "hedges_g": tt["hedges_g"],
                "ci_low": tt["ci_low"], "ci_high": tt["ci_high"], "welch": tt["welch"],
            })
        else:
            aov = oneway_anova(groups)
            ph = pairwise_posthoc(groups, focal_labels, aov["ms_within"], aov["df2"], alpha=alpha)
            out.append({
                **base, "test": "F", "groups": groups_meta, "F": aov["F"], "df1": aov["df1"], "df2": aov["df2"],
                "p_raw": aov["p"], "eta_p": aov["eta_p"], "pairwise": ph,
            })
    adj = holm_adjust([it.get("p_raw") for it in out])
    for it, pa in zip(out, adj):
        it["p_adj"] = pa
        if pa is not None:
            it["significant"] = bool(pa < alpha)
            it["sig"] = p_asterisks(pa)
        else:
            it["significant"] = False
            it["sig"] = ""
    return out


def run_factorial_anova(rows_all, factors_meta, dv_col, dv_name="", alpha=0.05):
    """单个因变量的完整被试间分析：完整案例筛选 → Levene → Type III ANOVA → 决策树 → 简单效应/主效应/事后 → 单元描述统计。"""
    fnames = list(factors_meta.keys())
    needed = [dv_col] + fnames
    used_idx = complete_mask(rows_all, needed)
    n_excluded = len(rows_all) - len(used_idx)
    rows = [rows_all[i] for i in used_idx]
    n = len(rows)
    if n < 4:
        raise StatsError(f"因变量 {dv_col}: 完整案例仅 {n} 行，无法做方差分析（最少 4 行）")
    nf = len(fnames)
    if nf < 1:
        raise StatsError("至少需要 1 个自变量")
    if nf > 4:
        raise StatsError(f"被试间全因素方差分析最多支持 4 个自变量（当前 {nf} 个）")
    cells = _cells_summary(rows, dv_col, factors_meta)
    empty = [c["label"] for c in cells if c["n"] == 0]
    if empty:
        raise StatsError(f"因变量 {dv_name or dv_col}: 存在空单元格（{', '.join(empty[:6])}），无法估计全因素 Type III ANOVA；请合并水平或检查编码。")
    small_cells = [c["label"] for c in cells if c["n"] < 2]
    lev = None
    lev_groups = [[float(r[dv_col]) for r in rows if all(r[f] == lv for f, lv in zip(fnames, c["levels"].values()))] for c in cells if c["n"] >= 2]
    if len(lev_groups) >= 2:
        lev = levene_bf(lev_groups)
    core = _factorial_anova_core(rows, dv_col, factors_meta, alpha=alpha)
    effects = core["effects"]
    residual = core["residual"]
    df_resid = residual["df"]
    # ── 决策树 ──
    interactions = [e for e in effects if e["order"] >= 2]
    sig_inter = [e for e in interactions if e["p"] is not None and e["p"] < alpha]
    margin_inter = [e for e in interactions if e["p"] is not None and alpha <= e["p"] < 0.10]
    decision = {"alpha": alpha, "simple_effects": [], "main_effects": [], "skip_main_effects": False, "exploratory": False, "notes": []}
    if sig_inter:
        top_order = max(e["order"] for e in sig_inter)
        chosen = [e for e in sig_inter if e["order"] == top_order]
        decision["skip_main_effects"] = True
        decision["mode"] = "simple_effects"
        for e in chosen:
            decision["notes"].append(f"{e['term']} 交互显著（F({e['df']}, {df_resid}) = {e['F']:.3f}, {format_p_eq(e['p'])}），停止解释主效应与低阶交互，执行简单效应分析。")
        if any(e["order"] < top_order for e in sig_inter):
            decision["notes"].append("存在更低阶的显著交互，但其被更高阶显著交互涵盖，不单独解释。")
        for e in chosen:
            combo = e["_combo"]
            for focal in combo:
                others = [f for f in combo if f != focal]
                tests = simple_effects(rows, dv_col, focal, others, factors_meta, alpha=alpha)
                decision["simple_effects"].append({"interaction": e["term"], "focal": focal, "focal_label": factors_meta[focal]["label"], "others": others, "tests": tests})
    elif margin_inter:
        top_order = max(e["order"] for e in margin_inter)
        chosen = [e for e in margin_inter if e["order"] == top_order]
        decision["skip_main_effects"] = True
        decision["exploratory"] = True
        decision["mode"] = "simple_effects_exploratory"
        for e in chosen:
            decision["notes"].append(f"{e['term']} 交互边缘显著（p = {e['p']:.3f}），按探索性做简单效应分析并标注“边缘显著”，不解释主效应。")
        for e in chosen:
            combo = e["_combo"]
            for focal in combo:
                others = [f for f in combo if f != focal]
                tests = simple_effects(rows, dv_col, focal, others, factors_meta, alpha=alpha)
                decision["simple_effects"].append({"interaction": e["term"], "focal": focal, "focal_label": factors_meta[focal]["label"], "others": others, "tests": tests})
    else:
        decision["mode"] = "main_effects"
        decision["notes"].append("未发现显著的交互作用（含边缘），按主效应解释。")
        for f in fnames:
            e = next(x for x in effects if x["term"] == f)
            meta = factors_meta[f]
            levels = meta["levels"]
            labels = [_level_label(meta, lv) for lv in levels]
            groups = [[float(r[dv_col]) for r in rows if r[f] == lv] for lv in levels]
            lv_means = [{"level": lv, "label": lab, "n": len(g), "mean": _mean(g), "sd": _sd(g)} for lv, lab, g in zip(levels, labels, groups)]
            entry = {"factor": f, "label": meta["label"], "F": e["F"], "df1": e["df"], "df2": df_resid, "p": e["p"], "eta_p": e["eta_p"], "sig": e["sig"], "significant": bool(e["p"] is not None and e["p"] < alpha), "marginal": bool(e["p"] is not None and alpha <= e["p"] < 0.10), "level_means": lv_means, "posthoc": []}
            if entry["significant"]:
                if len(levels) == 2:
                    hi, lo = (lv_means[1], lv_means[0]) if (lv_means[1]["mean"] or 0) >= (lv_means[0]["mean"] or 0) else (lv_means[0], lv_means[1])
                    entry["direction"] = f"{hi['label']}(M={hi['mean']:.3f}) 高于 {lo['label']}(M={lo['mean']:.3f})"
                else:
                    ph = pairwise_posthoc(groups, labels, residual["ms"], df_resid, alpha=alpha)
                    entry["posthoc"] = ph
            decision["main_effects"].append(entry)
    return {
        "dv": dv_col, "dv_name": dv_name or dv_col, "factors": fnames, "n": n, "n_excluded_missing": n_excluded,
        "levene": lev,
        "anova": {"effects": [{k: v for k, v in e.items() if not k.startswith("_")} for e in effects], "residual": residual, "ss_total": core["ss_total"], "r_squared": core["r_squared"], "adj_r_squared": core["adj_r_squared"], "df_model": core["df_model"], "df_resid": df_resid},
        "cells": cells, "small_cells": small_cells, "cell_warning": (f"{len(small_cells)} 个单元格 n<2（{', '.join(small_cells[:4])}），相关检验稳定性差。" if small_cells else None),
        "decision": decision,
    }


# ──────────────────────── 操纵检验 ────────────────────────
def _mc_single(rows, factors_meta, chk, alpha=0.05):
    iv = chk["iv"]
    var = chk["check_var"]
    label = chk.get("label", var)
    meta = factors_meta[iv]
    levels = meta["levels"]
    labels = [_level_label(meta, lv) for lv in levels]
    sub = [r for r in rows if r.get(var) is not None and r.get(iv) is not None]
    groups = [[float(r[var]) for r in sub if r[iv] == lv] for lv in levels]
    ns = [len(g) for g in groups]
    base = {"type": "continuous", "iv": iv, "iv_label": meta["label"], "check_var": var, "label": label, "levels": levels, "level_labels": labels}
    if any(k < 2 for k in ns):
        return {**base, "method": "skipped", "passed": False, "reason": f"某组有效样本 < 2（n={ns}），无法检验", "alpha": alpha}
    groups_meta = [{"level": lv, "label": lab, "n": k, "mean": _mean(g), "sd": _sd(g)} for lv, lab, g, k in zip(levels, labels, groups, ns)]
    if len(levels) == 2:
        tt = ttest_ind(groups[0], groups[1])
        direction = chk.get("expected_direction")
        dir_ok = True
        dir_text = "未设定方向（仅检验差异）"
        if direction == "high":
            dir_ok = _mean(groups[1]) > _mean(groups[0])
            dir_text = f"{labels[1]} > {labels[0]}" if dir_ok else f"方向相反（{labels[1]} < {labels[0]}）"
        elif direction == "low":
            dir_ok = _mean(groups[0]) > _mean(groups[1])
            dir_text = f"{labels[0]} > {labels[1]}" if dir_ok else f"方向相反（{labels[0]} < {labels[1]}）"
        elif direction is None:
            dir_text = "未设定预期方向"
        passed = bool(tt["p"] is not None and tt["p"] < alpha and dir_ok)
        return {**base, "method": "t", "groups": groups_meta, "t": tt["t"], "df": tt["df"], "p": tt["p"], "cohen_d": tt["cohen_d"], "hedges_g": tt["hedges_g"], "mean_diff": tt["mean_diff"], "welch": tt["welch"], "levene": tt["levene"], "expected_direction": direction, "direction_ok": bool(dir_ok), "direction_text": dir_text, "passed": passed, "alpha": alpha}
    aov = oneway_anova(groups)
    ph = pairwise_posthoc(groups, labels, aov["ms_within"], aov["df2"], alpha=alpha) if aov["p"] is not None and aov["p"] < alpha else []
    passed = bool(aov["p"] is not None and aov["p"] < alpha)
    return {**base, "method": "oneway_anova", "groups": groups_meta, "F": aov["F"], "df1": aov["df1"], "df2": aov["df2"], "p": aov["p"], "eta_p": aov["eta_p"], "posthoc": ph, "passed": passed, "alpha": alpha}


def _mc_factorial(rows, factors_meta, chk, alpha=0.05):
    var = chk["check_var"]
    label = chk.get("label", var)
    target = chk["iv"]
    fnames = list(factors_meta.keys())
    used_idx = complete_mask(rows, [var] + fnames)
    sub = [rows[i] for i in used_idx]
    base = {"type": "continuous", "iv": target, "check_var": var, "label": label, "method": "factorial_anova", "n": len(sub), "n_excluded_missing": len(rows) - len(sub), "alpha": alpha}
    if len(sub) < 4:
        return {**base, "passed": False, "reason": "完整案例不足", "issues": ["有效样本不足"]}
    try:
        core = _factorial_anova_core(sub, var, factors_meta, alpha=alpha)
    except StatsError as exc:
        return {**base, "passed": False, "reason": str(exc), "issues": [str(exc)]}
    effects = []
    issues = []
    target_effect = None
    for e in core["effects"]:
        item = {k: v for k, v in e.items() if not k.startswith("_")}
        if e["term"] == target:
            target_effect = e
            item["judge"] = "目标操纵主效应" + ("显著" if (e["p"] is not None and e["p"] < alpha) else "不显著")
            if e["p"] is None or e["p"] >= alpha:
                issues.append(f"目标自变量 {target} 主效应不显著（p = {e['p']:.3f}）" if e["p"] is not None else f"目标自变量 {target} 主效应不可估计")
        elif e["order"] >= 2:
            bad = e["p"] is not None and e["p"] < alpha
            item["judge"] = "存在交互污染" if bad else "无交互污染"
            if bad:
                issues.append(f"{e['term']} 交互显著（p = {e['p']:.3f}），两个操纵可能相互依赖或“串味”")
        else:
            bad = e["p"] is not None and e["p"] < alpha
            item["judge"] = "交叉污染（其它操纵影响该检验题）" if bad else "无交叉污染"
            if bad:
                issues.append(f"{e['term']} 显著影响该检验题（p = {e['p']:.3f}），存在交叉污染")
        effects.append(item)
    cells = _cells_summary(sub, var, factors_meta)
    passed = len(issues) == 0 and target_effect is not None and target_effect["p"] is not None and target_effect["p"] < alpha
    return {**base, "passed": bool(passed), "effects": effects, "cells": cells, "issues": issues, "note": "三条判据：目标操纵主效应精准命中 + 其它操纵主效应不显著（无交叉污染）+ 交互不显著。"}


def _contingency_chi2(table):
    """R×C 列联表卡方检验（numpy），返回 chi2/df/p/expected 警告。"""
    arr = np.asarray(table, dtype=float)
    r, c = arr.shape
    total = float(arr.sum())
    if total <= 0 or r < 2 or c < 2:
        return {"chi2": 0.0, "df": 0, "p": 1.0, "note": "列联表退化，卡方检验不适用", "min_expected": None}
    row_sums = arr.sum(axis=1)
    col_sums = arr.sum(axis=0)
    expected = np.outer(row_sums, col_sums) / total
    keep_r = row_sums > 0
    keep_c = col_sums > 0
    arr2 = arr[keep_r][:, keep_c]
    exp2 = expected[keep_r][:, keep_c]
    r2, c2 = arr2.shape
    if r2 < 2 or c2 < 2:
        return {"chi2": 0.0, "df": 0, "p": 1.0, "note": "存在零行/零列，卡方检验不适用", "min_expected": float(exp2.min()) if exp2.size else None}
    chi2 = float(np.sum((arr2 - exp2) ** 2 / exp2))
    df = (r2 - 1) * (c2 - 1)
    p = chi2_sf(chi2, df)
    note = None
    min_exp = float(exp2.min())
    if min_exp < 5:
        note = f"最小期望频数 {min_exp:.2f} < 5，卡方近似可能不可靠；小样本建议报告精确检验或描述性正确率。"
    return {"chi2": _safe_float(chi2), "df": df, "p": _safe_float(p), "note": note, "min_expected": _safe_float(min_exp)}


def _mc_categorical(rows, factors_meta, chk, alpha=0.05):
    iv = chk["iv"]
    var = chk["check_var"]
    label = chk.get("label", var)
    meta = factors_meta[iv]
    levels = meta["levels"]
    labels = [_level_label(meta, lv) for lv in levels]
    correct_map = chk.get("correct_values") or {}
    threshold = float(chk.get("correct_threshold", 0.80))
    sub = [r for r in rows if r.get(var) is not None and r.get(iv) is not None]
    base = {"type": "categorical", "iv": iv, "iv_label": meta["label"], "check_var": var, "label": label, "threshold": threshold, "alpha": alpha}
    rows_out = []
    table = []
    for lv, lab in zip(levels, labels):
        vals = [r[var] for r in sub if r[iv] == lv]
        n_total = len(vals)
        key = None
        for cand in (str(lv), str(int(lv)) if isinstance(lv, (int, float)) and float(lv).is_integer() else None, lv):
            if cand is not None and cand in correct_map:
                key = cand
                break
            if cand is not None and str(cand) in {str(k) for k in correct_map}:
                key = next(k for k in correct_map if str(k) == str(cand))
                break
        correct_val = correct_map.get(key) if key is not None else None
        if correct_val is None:
            n_correct = 0
            note = "未配置该组正确答案，正确率记 0"
        else:
            n_correct = sum(1 for v in vals if str(v).strip() == str(correct_val).strip())
            note = None
        rate = (n_correct / n_total) if n_total > 0 else 0.0
        rows_out.append({"level": lv, "label": lab, "n_correct": n_correct, "n_total": n_total, "rate": _safe_float(rate), "passed": bool(rate >= threshold), "note": note})
        if n_total > 0:
            table.append([n_correct, n_total - n_correct])
    chi = _contingency_chi2(table) if table else {"chi2": None, "df": None, "p": None, "note": "无有效数据"}
    all_pass = all(r["passed"] for r in rows_out) and len(rows_out) > 0
    notes = []
    if chi.get("note"):
        notes.append(chi["note"])
    if chi.get("p") is not None and chi["p"] < alpha:
        notes.append("组间正确率差异显著：某些条件下识别正确率更低，需检查材料或操纵强度。")
    return {**base, "method": "chi_square", "rows": rows_out, "chi2": chi.get("chi2"), "df": chi.get("df"), "p": chi.get("p"), "min_expected": chi.get("min_expected"), "passed": bool(all_pass), "notes": notes}


def manipulation_checks(rows, factors_meta, checks, alpha=0.05):
    """全部操纵检验；根据设计自动选择 t / 单因素 ANOVA / 全因素 ANOVA / 卡方。"""
    out = []
    fnames = list(factors_meta.keys())
    for chk in checks:
        label = chk.get("label", chk.get("check_var", ""))
        iv = chk.get("iv")
        var = chk.get("check_var")
        if iv not in factors_meta:
            raise ConfigError(f"操纵检验「{label}」: iv '{iv}' 不是 factors 中定义的自变量（可用: {fnames}）")
        if var not in (rows[0].keys() if rows else []):
            raise ConfigError(f"操纵检验「{label}」: 数据中找不到 check_var '{var}'")
        typ = chk.get("type", "continuous")
        if typ == "categorical":
            out.append(_mc_categorical(rows, factors_meta, chk, alpha=alpha))
        elif len(fnames) == 1:
            out.append(_mc_single(rows, factors_meta, chk, alpha=alpha))
        else:
            out.append(_mc_factorial(rows, factors_meta, chk, alpha=alpha))
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 五、中介与被调节的中介（PROCESS Model 4 / 8 / 12 的 OLS + Bootstrap 实现）
# ═══════════════════════════════════════════════════════════════════════════
def _moderator_spec(rows_sel, col, factors_meta, notes):
    """返回 (centered_or_raw array, conditional_values, value_labels, is_binary)。连续变量做均值中心化。"""
    arr = np.asarray([float(v) for v in rows_sel], dtype=float)
    uniq = sorted(set(round(float(v), 10) for v in arr.tolist()))
    is_binary = set(uniq) <= {0.0, 1.0}
    if is_binary:
        vals = [0.0, 1.0]
        meta = factors_meta.get(col)
        labels = []
        for v in vals:
            if meta and v in meta["levels"]:
                labels.append(_level_label(meta, v))
            else:
                labels.append(str(int(v)))
        return arr, vals, labels, True
    mu = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    centered = arr - mu
    if sd <= 0:
        vals = [0.0, 0.0]
        labels = [f"{mu:.3f}", f"{mu:.3f}"]
    else:
        vals = [-sd, sd]
        labels = [f"{mu - sd:.3f} (M−SD)", f"{mu + sd:.3f} (M+SD)"]
    notes.append(f"调节变量 {col} 为连续变量，已均值中心化（M={mu:.3f}, SD={sd:.3f}）；简单斜率/条件间接效应在 ±1 SD 处评估。")
    return centered, vals, labels, False


def _boot_summary(boot_values):
    """Bootstrap 百分位区间与 Bootstrap SE（有效样本，ddof=1）。"""
    arr = np.asarray(boot_values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 2:
        return {"boot_se": None, "ci_low": None, "ci_high": None, "n_valid": int(len(arr))}
    se = float(np.std(arr, ddof=1))
    lo, hi = np.percentile(arr, [2.5, 97.5])
    return {"boot_se": _safe_float(se), "ci_low": _safe_float(float(lo)), "ci_high": _safe_float(float(hi)), "n_valid": int(len(arr))}


def mediated_moderation(rows, factors_meta, med_cfg, alpha=0.05):
    """PROCESS Model 4（无 W/Z）/ 8（W 调节 a 与 c'）/ 12（W、Z 调节 a 与 c'）。

    b 路径固定（M→Y 不受 W/Z 调节）；W/Z 调节 X→M（a 路径）与 X→Y（c' 路径）；
    Index of Moderated Mediation = a_交互 × b；间接效应用百分位 Bootstrap，不报 p 值。
    """
    X = med_cfg.get("X")
    M = med_cfg.get("M")
    W = med_cfg.get("W")
    Z = med_cfg.get("Z")
    Y_cols = list(med_cfg.get("Y_cols") or [])
    if not X or not M or not Y_cols:
        raise ConfigError("mediation 需要 X、M、Y_cols")
    Y_names = list(med_cfg.get("Y_names") or Y_cols)
    if len(Y_names) != len(Y_cols):
        Y_names = [str(y) for y in Y_cols]
    try:
        n_boot = int(med_cfg.get("n_boot", 5000))
        seed = int(med_cfg.get("seed", 42))
    except (TypeError, ValueError):
        raise ConfigError("mediation.n_boot / seed 必须是整数")
    if not (50 <= n_boot <= 50000):
        raise ConfigError("mediation.n_boot 需在 50–50000 之间（正式报告建议 ≥ 5000）")
    cols = set(rows[0].keys()) if rows else set()
    for name, val in (("X", X), ("M", M), ("W", W), ("Z", Z)):
        if val and val not in cols:
            raise ConfigError(f"mediation.{name} = '{val}' 在数据中不存在（量表名需在 scales 中定义；调节变量须为 0/1 编码或数值列）")
    for y in Y_cols:
        if y not in cols:
            raise ConfigError(f"mediation.Y_cols 中的 '{y}' 在数据中不存在")
    model = "Model 4" if not W and not Z else ("Model 8" if W and not Z else ("Model 12" if W and Z else "Model 8 (Z only)"))
    notes = []
    if n_boot < 1000:
        notes.append(f"n_boot={n_boot} 偏少，仅为探索性；正式报告建议 ≥ 5000 次。")
    if X not in factors_meta:
        notes.append(f"X={X} 不是 factors 中的分类自变量：按连续预测变量处理，a 系数解释为 X 每增加 1 单位的变化；如为量表分数建议先标准化。")
    for wname, wval in (("W", W), ("Z", Z)):
        if wval and wval not in factors_meta:
            notes.append(f"{wname}={wval} 不在 factors 中：作为连续调节变量处理（均值中心化）。")
    outcomes = []
    for yi, (y_col, y_name) in enumerate(zip(Y_cols, Y_names)):
        needed = [X, M, y_col] + ([W] if W else []) + ([Z] if Z else [])
        idx = complete_mask(rows, needed)
        n = len(idx)
        if n < 20:
            raise StatsError(f"中介分析（{y_name}）完整案例仅 {n} 个（至少需要 20 个才能稳定估计与 Bootstrap）；请检查缺失或缩减模型。")
        if n < 50:
            notes.append(f"中介结果（{y_name}）n={n} < 50，估计与区间稳定性有限，请谨慎解释。")
        try:
            xv = np.asarray([float(rows[i][X]) for i in idx], dtype=float)
            mv = np.asarray([float(rows[i][M]) for i in idx], dtype=float)
            yv = np.asarray([float(rows[i][y_col]) for i in idx], dtype=float)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"中介分析涉及的变量必须是数值（X/W/Z 为编码后的 0/1 或数值，M/Y 为量表或数值列）: {exc}")
        local_notes = []
        w_info = z_info = None
        if W:
            w_arr, w_vals, w_labels, w_bin = _moderator_spec([rows[i][W] for i in idx], W, factors_meta, local_notes)
            w_info = (w_arr, w_vals, w_labels, w_bin)
        if Z:
            z_arr, z_vals, z_labels, z_bin = _moderator_spec([rows[i][Z] for i in idx], Z, factors_meta, local_notes)
            z_info = (z_arr, z_vals, z_labels, z_bin)
        a_terms = [(X, xv)]
        if W:
            w_arr, w_vals, w_labels, w_bin = w_info
            a_terms.append((W, w_arr))
            a_terms.append((f"{X}×{W}", xv * w_arr))
        if Z:
            z_arr, z_vals, z_labels, z_bin = z_info
            a_terms.append((Z, z_arr))
            a_terms.append((f"{X}×{Z}", xv * z_arr))
        if W and Z:
            a_terms.append((f"{W}×{Z}", w_arr * z_arr))
            a_terms.append((f"{X}×{W}×{Z}", xv * w_arr * z_arr))
        c_terms = a_terms + [(M, mv)]
        Xa = np.column_stack([np.ones(n)] + [v for _, v in a_terms])
        Xc = np.column_stack([np.ones(n)] + [v for _, v in c_terms])
        names_a = ["Intercept"] + [t for t, _ in a_terms]
        names_c = ["Intercept"] + [t for t, _ in c_terms]
        fit_a = _ols(mv, Xa, names_a)
        fit_c = _ols(yv, Xc, names_c)
        a_index = {t: i + 1 for i, (t, _) in enumerate(a_terms)}
        c_index = {t: i + 1 for i, (t, _) in enumerate(c_terms)}
        rng = np.random.default_rng(seed + yi)
        p_a, p_c = Xa.shape[1], Xc.shape[1]
        boot_a, boot_c = [], []
        for _ in range(n_boot):
            bidx = rng.integers(0, n, n)
            Xab = Xa[bidx]
            Xcb = Xc[bidx]
            try:
                ba, _res, rank_a, _sv = np.linalg.lstsq(Xab, mv[bidx], rcond=None)
                bc, _res, rank_c, _sv = np.linalg.lstsq(Xcb, yv[bidx], rcond=None)
            except np.linalg.LinAlgError:
                continue
            if rank_a < p_a or rank_c < p_c or not (np.all(np.isfinite(ba)) and np.all(np.isfinite(bc))):
                continue
            boot_a.append(ba)
            boot_c.append(bc)
        n_ok = len(boot_a)
        if n_ok < 2:
            raise StatsError(f"中介 Bootstrap（{y_name}）无有效重抽样（成功 {n_ok}/{n_boot}）；样本过小或设计矩阵奇异。")
        boot_a = np.asarray(boot_a, dtype=float)
        boot_c = np.asarray(boot_c, dtype=float)
        if n_ok / n_boot < 0.9:
            local_notes.append(f"有效 Bootstrap 次数 {n_ok}/{n_boot}（<90%）：存在奇异重抽样，区间需谨慎。")
        b_point = fit_c["_beta"][c_index[M]]
        b_boot = boot_c[:, c_index[M]]

        def _coef_table(fit, names, kind):
            rows_c = []
            for nm, coef in zip(names, fit["coefficients"]):
                c2 = dict(coef)
                if nm == "Intercept":
                    c2["label"] = "常数"
                elif kind == "a":
                    c2["label"] = (f"a: {X}→{M}" if nm == X else nm.replace("×", " × "))
                else:
                    c2["label"] = (f"b: {M}→{y_name}" if nm == M else (f"c': {X}→{y_name}" if nm == X else nm.replace("×", " × ")))
                rows_c.append(c2)
            return rows_c

        a_coefs = _coef_table(fit_a, names_a, "a")
        c_coefs = _coef_table(fit_c, names_c, "c")
        a_model_out = {"r_squared": fit_a["r_squared"], "adj_r_squared": fit_a["adj_r_squared"], "F": fit_a["F"], "df_model": fit_a["df_model"], "df_resid": fit_a["df_resid"], "p_F": fit_a["p_F"], "coefficients": a_coefs}
        c_model_out = {"r_squared": fit_c["r_squared"], "adj_r_squared": fit_c["adj_r_squared"], "F": fit_c["F"], "df_model": fit_c["df_model"], "df_resid": fit_c["df_resid"], "p_F": fit_c["p_F"], "coefficients": c_coefs}
        interactions = []
        for t, beta_val in zip(names_a, fit_a["_beta"]):
            if "×" in t and t.startswith(X):
                p = next(cf["p"] for cf in fit_a["coefficients"] if cf["term"] == t)
                interactions.append({"term": t, "B": _safe_float(beta_val), "p": p, "sig": p_asterisks(p), "significant": bool(p is not None and p < alpha)})
        index_rows = []
        interaction_terms = [t for t, _ in a_terms if "×" in t and t.startswith(X)]
        for t in interaction_terms:
            j = a_index[t]
            point = float(fit_a["_beta"][j]) * b_point
            boot_idx = boot_a[:, j] * b_boot
            bs = _boot_summary(boot_idx)
            sig = bool(bs["ci_low"] is not None and bs["ci_high"] is not None and (bs["ci_low"] > 0 or bs["ci_high"] < 0))
            index_rows.append({"term": t, "index": _safe_float(point), "boot_se": bs["boot_se"], "ci_low": bs["ci_low"], "ci_high": bs["ci_high"], "n_valid": bs["n_valid"], "significant": sig})
        cond_rows = []
        if not W and not Z:
            point = float(fit_a["_beta"][a_index[X]]) * b_point
            boot_ind = boot_a[:, a_index[X]] * b_boot
            bs = _boot_summary(boot_ind)
            sig = bool(bs["ci_low"] is not None and bs["ci_high"] is not None and (bs["ci_low"] > 0 or bs["ci_high"] < 0))
            cond_rows.append({"outcome": y_name, "outcome_col": y_col, "condition": "总体（简单中介）", "a_conditional": _safe_float(fit_a["_beta"][a_index[X]]), "indirect": _safe_float(point), "boot_se": bs["boot_se"], "ci_low": bs["ci_low"], "ci_high": bs["ci_high"], "n_valid": bs["n_valid"], "significant": sig})
        else:
            w_vals = w_info[1] if W else [None]
            w_labels = w_info[2] if W else ["—"]
            z_vals = z_info[1] if Z else [None]
            z_labels = z_info[2] if Z else ["—"]
            for wi, wv in enumerate(w_vals):
                for zi, zv in enumerate(z_vals):
                    cond_a = float(fit_a["_beta"][a_index[X]])
                    cond_a_boot = boot_a[:, a_index[X]].copy()
                    parts = []
                    if W:
                        cond_a += float(fit_a["_beta"][a_index[f"{X}×{W}"]]) * wv
                        cond_a_boot = cond_a_boot + boot_a[:, a_index[f"{X}×{W}"]] * wv
                        parts.append(f"{W}={w_labels[wi]}")
                    if Z:
                        cond_a += float(fit_a["_beta"][a_index[f"{X}×{Z}"]]) * zv
                        cond_a_boot = cond_a_boot + boot_a[:, a_index[f"{X}×{Z}"]] * zv
                        parts.append(f"{Z}={z_labels[zi]}")
                    if W and Z:
                        cond_a += float(fit_a["_beta"][a_index[f"{X}×{W}×{Z}"]]) * wv * zv
                        cond_a_boot = cond_a_boot + boot_a[:, a_index[f"{X}×{W}×{Z}"]] * wv * zv
                    point = cond_a * b_point
                    boot_ind = cond_a_boot * b_boot
                    bs = _boot_summary(boot_ind)
                    sig = bool(bs["ci_low"] is not None and bs["ci_high"] is not None and (bs["ci_low"] > 0 or bs["ci_high"] < 0))
                    cond_rows.append({"outcome": y_name, "outcome_col": y_col, "condition": "，".join(parts), "a_conditional": _safe_float(cond_a), "indirect": _safe_float(point), "boot_se": bs["boot_se"], "ci_low": bs["ci_low"], "ci_high": bs["ci_high"], "n_valid": bs["n_valid"], "significant": sig})
        outcomes.append({
            "outcome": y_col, "outcome_name": y_name, "n": n, "n_excluded_missing": len(rows) - n,
            "a_path": a_model_out, "c_path": c_model_out,
            "interactions": interactions, "index_of_moderated_mediation": index_rows, "conditional_indirect_effects": cond_rows,
            "notes": local_notes,
        })
    return {
        "model": model, "X": X, "W": W, "Z": Z, "M": M, "Y_cols": Y_cols, "Y_names": Y_names,
        "n_boot_requested": n_boot, "seed": seed, "ci": "percentile 95%", "alpha": alpha,
        "notes": notes + ["间接效应只报告 Bootstrap 95% 百分位 CI，不报 p 值；Index CI 含 0 时不得宣称被调节的中介成立。", "b 路径（M→Y）默认不受 W/Z 调节；若理论假设 b 路径也被调节，需改用相应模型（脚本未实现 Model 7/14/15）。", "中介分析基于观测数据与模型设定，不能仅凭统计显著性证明因果机制。"],
        "outcomes": outcomes,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 六、ICC（嵌套设计诊断）、重复测量 ANOVA、混合 ANOVA
# ═══════════════════════════════════════════════════════════════════════════
def compute_icc(data_file, group_col, dv_col):
    """单向随机效应 ICC(1) 诊断（空模型方差成分近似）；不是多层模型，也不作为是否建模的唯一阈值。"""
    cols, rows = load_data(data_file)
    if group_col not in cols:
        raise ConfigError(f"分组变量 '{group_col}' 不在数据中。可用列: {cols[:20]}")
    if dv_col not in cols:
        raise ConfigError(f"因变量 '{dv_col}' 不在数据中。可用列: {cols[:20]}")
    sub = [(str(r[group_col]), float(r[dv_col])) for r in rows if r.get(group_col) is not None and r.get(dv_col) is not None]
    if len(sub) < 4:
        raise StatsError("ICC 需要至少 4 条有效观测")
    groups = {}
    for g, v in sub:
        groups.setdefault(g, []).append(v)
    sizes = {g: len(v) for g, v in groups.items()}
    k = len(sizes)
    N = sum(sizes.values())
    if k < 2:
        raise StatsError("ICC 诊断至少需要 2 个组")
    if N - k < 1:
        raise StatsError("组内自由度不足（N - k < 1），无法估计组内方差")
    grand = sum(v for vals in groups.values() for v in vals) / N
    ssb = sum(n * (_mean(vals) - grand) ** 2 for n, vals in ((len(groups[g]), groups[g]) for g in groups))
    ssw = sum(sum((x - _mean(groups[g])) ** 2 for x in groups[g]) for g in groups)
    dfb, dfw = k - 1, N - k
    msb, msw = ssb / dfb, ssw / dfw
    F = (msb / msw) if msw > 0 else (float("inf") if msb > 0 else 0.0)
    p = f_sf(F, dfb, dfw) if not math.isinf(F) else 0.0
    m0 = (N - sum(n * n for n in sizes.values()) / N) / (k - 1)
    denom = msb + (m0 - 1.0) * msw
    icc = ((msb - msw) / denom) if denom > 0 else None
    warns = []
    if m0 < 2.0:
        warns.append("平均组规模小于 2，组内方差估计不稳定。")
    if k < 10:
        warns.append(f"组数仅 {k} 个，方差成分估计不稳定；ICC 仅作诊断参考。")
    interp = ("ICC > .05：聚类依赖不可忽略；是否建模应首先依据设计（群体随机化/嵌套抽样），ICC 不是唯一判据。" if icc is not None and icc > 0.05 else ("ICC 较小（≤ .05）：仍建议报告 ICC，并由设计决定是否使用多层/稳健方法；不能仅凭 ICC 断定普通 ANOVA 可行。" if icc is not None else "无法估计 ICC。"))
    return {"mode": "icc", "dv": dv_col, "group": group_col, "n": N, "n_groups": k, "group_sizes": {"mean": N / k, "min": min(sizes.values()), "max": max(sizes.values())}, "nobs_per_group": sizes, "ms_between": _safe_float(msb), "ms_within": _safe_float(msw), "df_between": dfb, "df_within": dfw, "F": _safe_float(F), "p": _safe_float(p), "icc": _safe_float(icc), "m0": _safe_float(m0), "interpretation": interp, "notes": warns + ["ICC(1) 为空模型一次性方差成分近似；如需随机斜率、交叉随机效应、Satterthwaite/Kenward-Roger 自由度或稳健标准误，请使用支持多层模型的方法（脚本未实现）。"]}


def _orthonormal_contrasts(k):
    """k 水平 → (k-1)×k 正交对比矩阵（Helmert 型，行正交且单位长度）。"""
    rows = []
    for j in range(1, k):
        row = [1.0 if i < j else (-float(j) if i == j else 0.0) for i in range(k)]
        norm = math.sqrt(sum(x * x for x in row))
        rows.append([x / norm for x in row])
    return np.asarray(rows, dtype=float)


def _sphericity_from_cov(S_k, df_eff):
    """对 k×k 协方差矩阵做 Mauchly 球形检验 + Greenhouse-Geisser ε；df_eff = 协方差估计自由度（N-1 或 N-g）。"""
    k = S_k.shape[0]
    p = k - 1
    if p < 2:
        return {"applicable": False, "W": None, "chi2": None, "df": None, "p": None, "epsilon_gg": 1.0}
    C = _orthonormal_contrasts(k)
    S = C @ S_k @ C.T
    tr = float(np.trace(S))
    tr2 = float(np.trace(S @ S))
    if tr <= 0 or tr2 <= 0:
        return {"applicable": True, "W": 1.0 if tr2 == 0 else 0.0, "chi2": None, "df": p * (p + 1) // 2 - 1, "p": None, "epsilon_gg": 1.0, "note": "对比协方差退化，无法进行球形检验"}
    eps = (tr ** 2) / (p * tr2)
    eps = max(1.0 / p, min(1.0, float(eps)))
    det = float(np.linalg.det(S))
    df_sp = p * (p + 1) // 2 - 1
    if det <= 0:
        W = 0.0
        note = "对比协方差矩阵奇异（W=0），球形假设明显违背。"
    else:
        W = det / ((tr / p) ** p)
        W = max(0.0, min(1.0, W))
        note = None
    corr = df_eff - (2 * p * p + p + 2) / (6.0 * p)
    if W <= 0:
        chi2, pval = None, 0.0
    elif corr <= 0:
        chi2, pval = None, None
        note = (note + " " if note else "") + "样本量过小，无法做 Mauchly 卡方近似（Box 校正项 ≤ 0）。"
    else:
        chi2 = -corr * math.log(W)
        pval = chi2_sf(chi2, df_sp)
    return {"applicable": True, "W": _safe_float(W), "chi2": _safe_float(chi2), "df": df_sp, "p": _safe_float(pval), "epsilon_gg": _safe_float(eps), "note": note}


def _hf_epsilon(eps_gg, n_subjects, p):
    den = p * (n_subjects - 1 - p * eps_gg)
    if den <= 0:
        return 1.0
    eps = (n_subjects * p * eps_gg - 2.0) / den
    return max(1.0 / p, min(1.0, float(eps)))


def _long_matrix(rows, subject_col, within_col, dv_col, between_col=None):
    """长格式 → 宽矩阵；要求每个被试在 within 各水平各 1 条，不完整被试整例排除并报告。"""
    need = [subject_col, within_col, dv_col] + ([between_col] if between_col else [])
    for c in need:
        if not any(c in r for r in rows):
            raise ConfigError(f"数据中找不到列 '{c}'。可用列: {list(rows[0].keys())[:20] if rows else []}")
    records = {}
    skipped_missing = 0
    for r in rows:
        vals = [r.get(c) for c in need]
        if any(v is None for v in vals):
            skipped_missing += 1
            continue
        s = r[subject_col]
        w = r[within_col]
        records.setdefault(s, {})
        if w in records[s]:
            raise StatsError(f"被试 {s} 在 {within_col}={w} 上有重复记录；长格式要求每被试每水平一行。")
        rec = {"dv": float(r[dv_col])}
        if between_col:
            rec["between"] = r[between_col]
        records[s][w] = rec
    within_levels = _sort_levels({r[within_col] for r in rows if r.get(within_col) is not None})
    if len(within_levels) < 2:
        raise StatsError(f"被试内变量 {within_col} 至少需要 2 个水平（当前 {within_levels}）")
    if not records:
        raise StatsError("没有有效记录")
    between_levels = None
    if between_col:
        between_levels = _sort_levels({r[between_col] for r in rows if r.get(between_col) is not None})
        if len(between_levels) < 2:
            raise StatsError(f"组间变量 {between_col} 至少需要 2 个水平（当前 {between_levels}）")
    subjects = []
    excluded_incomplete = []
    Y_rows, groups = [], []
    for s in sorted(records.keys(), key=lambda x: str(x)):
        recs = records[s]
        ok = all(w in recs for w in within_levels)
        if not ok:
            excluded_incomplete.append(str(s))
            continue
        grp = None
        if between_col:
            grp_vals = {recs[w].get("between") for w in within_levels}
            if len(grp_vals) != 1:
                raise StatsError(f"被试 {s} 在不同测量时点的组间变量 {between_col} 不一致: {grp_vals}")
            grp = next(iter(grp_vals))
            if grp is None:
                excluded_incomplete.append(str(s))
                continue
            groups.append(grp)
        subjects.append(s)
        Y_rows.append([recs[w]["dv"] for w in within_levels])
    Y = np.asarray(Y_rows, dtype=float) if Y_rows else np.zeros((0, len(within_levels)))
    return {"Y": Y, "within_levels": within_levels, "between_levels": between_levels, "groups": groups, "n_subjects": len(subjects), "n_excluded_incomplete": len(excluded_incomplete), "n_skipped_missing": skipped_missing, "n_rows_raw": len(rows), "excluded_incomplete_ids": excluded_incomplete[:20]}


def repeated_measures_anova(data_file, subject_col, within_col, dv_col):
    """单因素被试内重复测量 ANOVA：Mauchly 球形检验 + GG/HF 校正 + 配对事后比较（Holm）。"""
    cols, rows = load_data(data_file)
    lm = _long_matrix(rows, subject_col, within_col, dv_col)
    Y = lm["Y"]
    n, k = Y.shape
    levels = lm["within_levels"]
    if n < 3:
        raise StatsError(f"重复测量 ANOVA 至少需要 3 名完整被试（当前 {n}）")
    if k < 2:
        raise StatsError("被试内因素至少需要 2 个水平")
    grand = float(Y.mean())
    subj_means = Y.mean(axis=1)
    level_means = Y.mean(axis=0)
    ss_total = float(np.sum((Y - grand) ** 2))
    ss_subjects = float(k * np.sum((subj_means - grand) ** 2))
    ss_within = float(n * np.sum((level_means - grand) ** 2))
    ss_error = ss_total - ss_subjects - ss_within
    if ss_error < 0 and ss_error > -1e-7 * max(1.0, abs(ss_total)):
        ss_error = 0.0
    df1, df2 = k - 1, (n - 1) * (k - 1)
    ms_within = ss_within / df1
    ms_error = ss_error / df2 if df2 > 0 else None
    F = (ms_within / ms_error) if ms_error and ms_error > 0 else (float("inf") if ms_within > 0 else 0.0)
    p_unc = f_sf(F, df1, df2) if not math.isinf(F) else 0.0
    eta_p = ss_within / (ss_within + ss_error) if (ss_within + ss_error) > 0 else None
    if k > 2:
        cov = np.cov(Y, rowvar=False, ddof=1)
        spher = _sphericity_from_cov(cov, n - 1)
        eps_hf = _hf_epsilon(spher.get("epsilon_gg", 1.0) or 1.0, n, k - 1)
        spher["epsilon_hf"] = _safe_float(eps_hf)
        if not spher.get("note"):
            spher["note"] = "球形假设成立（p ≥ .05），可按未校正结果报告。" if (spher.get("p") is not None and spher["p"] >= 0.05) else ("球形假设违背（p < .05），应报告 Greenhouse-Geisser 校正结果。" if spher.get("p") is not None else "球形检验不可用，建议报告 GG 校正或多元检验。")
    else:
        spher = {"applicable": False, "W": None, "chi2": None, "df": None, "p": None, "epsilon_gg": 1.0, "epsilon_hf": 1.0, "note": "仅 2 个水平，球形假设自动满足，无需校正。"}
    eps_gg = float(spher.get("epsilon_gg") or 1.0)
    eps_hf = float(spher.get("epsilon_hf") or 1.0)
    p_gg = f_sf(F, df1 * eps_gg, df2 * eps_gg) if not math.isinf(F) else 0.0
    p_hf = f_sf(F, df1 * eps_hf, df2 * eps_hf) if not math.isinf(F) else 0.0
    violated = bool(k > 2 and spher.get("p") is not None and spher["p"] < 0.05)
    if k == 2:
        correction = "none"
        p_decision = p_unc
    elif violated:
        correction = "greenhouse_geisser"
        p_decision = p_gg
    else:
        correction = "none"
        p_decision = p_unc
    pairwise = []
    if k > 2 and p_decision is not None and p_decision < 0.05:
        for i in range(k):
            for j in range(i + 1, k):
                pt = paired_ttest(Y[:, i].tolist(), Y[:, j].tolist())
                pairwise.append({"a": str(levels[i]), "b": str(levels[j]), "mean_a": _safe_float(pt["mean_a"]), "mean_b": _safe_float(pt["mean_b"]), "mean_diff": _safe_float(pt["mean_diff"]), "t": pt["t"], "df": pt["df"], "p_raw": pt["p"], "cohen_dz": pt["cohen_dz"], "ci_low": pt["ci_low"], "ci_high": pt["ci_high"]})
        _until_holm(pairwise)
        for it in pairwise:
            it["significant"] = bool(it.get("p_adj") is not None and it["p_adj"] < 0.05)
    desc = [{"level": lv, "label": str(lv), "n": n, "mean": _mean(Y[:, i].tolist()), "sd": _sd(Y[:, i].tolist())} for i, lv in enumerate(levels)]
    return {"mode": "rm_anova", "dv": dv_col, "subject": subject_col, "within": within_col, "within_levels": levels, "n_subjects": n, "n_excluded_incomplete": lm["n_excluded_incomplete"], "n_skipped_missing": lm["n_skipped_missing"], "n_rows_raw": lm["n_rows_raw"], "descriptives": desc, "anova": {"ss_within": _safe_float(ss_within), "df1": df1, "ms_within": _safe_float(ms_within), "ss_error": _safe_float(ss_error), "df2": df2, "ms_error": _safe_float(ms_error), "F": _safe_float(F), "p_uncorrected": _safe_float(p_unc), "eta_p": _safe_float(eta_p), "epsilon_gg": _safe_float(eps_gg), "p_gg": _safe_float(p_gg), "epsilon_hf": _safe_float(eps_hf), "p_hf": _safe_float(p_hf), "p_decision": _safe_float(p_decision), "correction_used": correction}, "sphericity": spher, "pairwise": pairwise, "notes": ["被试内因素 >2 水平时需检查球形性；违背时以 Greenhouse-Geisser 校正 p 为准（Huynh-Feldt 作为补充）。", "不完整被试（缺任一水平）整例排除；若缺失比例高或非随机，需改用能处理缺失的混合模型（本脚本未实现）。", "配对事后比较采用 Holm–Bonferroni 校正；效应量为 d_z（均值差 / 差值标准差）。"]}


def mixed_anova(data_file, subject_col, within_col, between_col, dv_col):
    """单组间因素 × 单被试内因素的混合 ANOVA（split-plot），含交互显著后的简单效应。"""
    cols, rows = load_data(data_file)
    lm = _long_matrix(rows, subject_col, within_col, dv_col, between_col=between_col)
    Y = lm["Y"]
    n_total, k = Y.shape
    w_levels = lm["within_levels"]
    b_levels = lm["between_levels"]
    groups_all = lm["groups"]
    if k < 2:
        raise StatsError("被试内因素至少需要 2 个水平")
    if lm["n_subjects"] < 3:
        raise StatsError(f"混合 ANOVA 至少需要 3 名完整被试（当前 {lm['n_subjects']}）")
    if not b_levels or len(b_levels) < 2:
        raise StatsError(f"组间变量 {between_col} 至少需要 2 个水平")
    g = len(b_levels)
    group_idx = {lv: [i for i, grp in enumerate(groups_all) if grp == lv] for lv in b_levels}
    group_n = {lv: len(ix) for lv, ix in group_idx.items()}
    if any(nj == 0 for nj in group_n.values()):
        raise StatsError(f"存在空组：{ {str(k): v for k, v in group_n.items()} }")
    grand = float(Y.mean())
    group_means = {lv: float(Y[ix].mean()) for lv, ix in group_idx.items()}
    level_means = Y.mean(axis=0)
    subj_means = Y.mean(axis=1)
    cell_means = {lv: Y[ix].mean(axis=0) for lv, ix in group_idx.items()}
    ss_total = float(np.sum((Y - grand) ** 2))
    # split-plot 的被试间部分：每个被试均值的离差在 k 个被试内水平上重复出现 → 乘 k
    ss_between = float(k * sum(group_n[lv] * (group_means[lv] - grand) ** 2 for lv in b_levels))
    ss_subj_between = float(k * sum(np.sum((subj_means[ix] - group_means[lv]) ** 2) for lv, ix in group_idx.items()))
    ss_within = float(n_total * np.sum((level_means - grand) ** 2))
    ss_bw = float(sum(group_n[lv] * np.sum((cell_means[lv] - group_means[lv] - level_means + grand) ** 2) for lv in b_levels))
    ss_error_within = ss_total - ss_between - ss_subj_between - ss_within - ss_bw
    # 浮点残差归零：避免无噪声/精确线性数据中 ~1e-30 的平方和被当成正效应而得到 F=inf、p=0
    _tol = 1e-10 * max(1.0, abs(ss_total))
    for _name, _val in (("ss_between", ss_between), ("ss_subj_between", ss_subj_between), ("ss_within", ss_within), ("ss_bw", ss_bw), ("ss_error_within", ss_error_within)):
        if abs(_val) < _tol:
            if _name == "ss_between":
                ss_between = 0.0
            elif _name == "ss_subj_between":
                ss_subj_between = 0.0
            elif _name == "ss_within":
                ss_within = 0.0
            elif _name == "ss_bw":
                ss_bw = 0.0
            else:
                ss_error_within = 0.0
    df_b, df_eb = g - 1, n_total - g
    df_w, df_bw, df_ew = k - 1, (g - 1) * (k - 1), (n_total - g) * (k - 1)
    ms_b, ms_eb = ss_between / df_b, ss_subj_between / df_eb
    ms_w, ms_bw, ms_ew = ss_within / df_w, ss_bw / df_bw if df_bw > 0 else None, ss_error_within / df_ew
    F_b = (ms_b / ms_eb) if ms_eb > 0 else (float("inf") if ms_b > 0 else 0.0)
    p_b = f_sf(F_b, df_b, df_eb) if not math.isinf(F_b) else 0.0
    F_w = (ms_w / ms_ew) if ms_ew > 0 else (float("inf") if ms_w > 0 else 0.0)
    p_w = f_sf(F_w, df_w, df_ew) if not math.isinf(F_w) else 0.0
    F_bw = (ms_bw / ms_ew) if (ms_bw is not None and ms_ew > 0) else (float("inf") if ms_bw and ms_bw > 0 else 0.0)
    p_bw = f_sf(F_bw, df_bw, df_ew) if (df_bw > 0 and not math.isinf(F_bw)) else 0.0
    eta_b = ss_between / (ss_between + ss_subj_between) if (ss_between + ss_subj_between) > 0 else None
    eta_w = ss_within / (ss_within + ss_error_within) if (ss_within + ss_error_within) > 0 else None
    eta_bw = ss_bw / (ss_bw + ss_error_within) if (ss_bw + ss_error_within) > 0 else None
    spher = {"applicable": False, "W": None, "chi2": None, "df": None, "p": None, "epsilon_gg": 1.0, "epsilon_hf": 1.0, "note": "仅 2 个被试内水平，球形假设自动满足。"}
    if k > 2:
        pooled = None
        for lv, ix in group_idx.items():
            if group_n[lv] < 2:
                continue
            cov_j = np.cov(Y[ix], rowvar=False, ddof=1) * (group_n[lv] - 1)
            pooled = cov_j if pooled is None else pooled + cov_j
        if pooled is not None and df_eb > 0:
            pooled = pooled / df_eb
            spher = _sphericity_from_cov(pooled, df_eb)
            spher["epsilon_hf"] = _safe_float(_hf_epsilon(spher.get("epsilon_gg", 1.0) or 1.0, n_total, k - 1))
            if not spher.get("note"):
                spher["note"] = "球形假设成立（p ≥ .05）" if (spher.get("p") is not None and spher["p"] >= 0.05) else ("球形假设违背（p < .05）：被试内与交互效应用 GG 校正 p。" if spher.get("p") is not None else "球形检验不可用，建议报告 GG 校正。")
        else:
            spher["note"] = "每组至少 2 人才可检验球形性；当前无法检验，建议报告 GG 校正。"
    eps_gg = float(spher.get("epsilon_gg") or 1.0)
    eps_hf = float(spher.get("epsilon_hf") or 1.0)
    p_w_gg = f_sf(F_w, df_w * eps_gg, df_ew * eps_gg) if not math.isinf(F_w) else 0.0
    p_bw_gg = f_sf(F_bw, df_bw * eps_gg, df_ew * eps_gg) if (df_bw > 0 and not math.isinf(F_bw)) else 0.0
    p_w_hf = f_sf(F_w, df_w * eps_hf, df_ew * eps_hf) if not math.isinf(F_w) else 0.0
    p_bw_hf = f_sf(F_bw, df_bw * eps_hf, df_ew * eps_hf) if (df_bw > 0 and not math.isinf(F_bw)) else 0.0
    violated = bool(k > 2 and spher.get("p") is not None and spher["p"] < 0.05)
    if k == 2:
        p_w_dec, p_bw_dec, correction = p_w, p_bw, "none"
    elif violated:
        p_w_dec, p_bw_dec, correction = p_w_gg, p_bw_gg, "greenhouse_geisser"
    else:
        p_w_dec, p_bw_dec, correction = p_w, p_bw, "none"
    simple = {"within_by_group": [], "between_by_level": [], "notes": []}
    interaction_sig = bool(p_bw_dec is not None and p_bw_dec < 0.05)
    if interaction_sig:
        within_tests = []
        for lv in b_levels:
            ix = group_idx[lv]
            for i in range(k):
                for j in range(i + 1, k):
                    pt = paired_ttest(Y[ix, i].tolist(), Y[ix, j].tolist())
                    within_tests.append({"group": str(lv), "group_n": group_n[lv], "a": str(w_levels[i]), "b": str(w_levels[j]), "mean_a": _safe_float(pt["mean_a"]), "mean_b": _safe_float(pt["mean_b"]), "mean_diff": _safe_float(pt["mean_diff"]), "t": pt["t"], "df": pt["df"], "p_raw": pt["p"], "cohen_dz": pt["cohen_dz"], "ci_low": pt["ci_low"], "ci_high": pt["ci_high"]})
        _until_holm(within_tests)
        for it in within_tests:
            it["significant"] = bool(it.get("p_adj") is not None and it["p_adj"] < 0.05)
        simple["within_by_group"] = within_tests
        between_tests = []
        for li, wl in enumerate(w_levels):
            cols_at = [Y[group_idx[lv], li].tolist() for lv in b_levels]
            if g == 2:
                tt = ttest_ind(cols_at[0], cols_at[1])
                between_tests.append({"within_level": str(wl), "test": "t", "groups": [{"level": str(lv), "n": group_n[lv], "mean": _mean(cols_at[gi]), "sd": _sd(cols_at[gi])} for gi, lv in enumerate(b_levels)], "t": tt["t"], "df": tt["df"], "p_raw": tt["p"], "cohen_d": tt["cohen_d"], "welch": tt["welch"], "mean_diff": tt["mean_diff"]})
            else:
                aov = oneway_anova(cols_at)
                ph = pairwise_posthoc(cols_at, [str(lv) for lv in b_levels], aov["ms_within"], aov["df2"], alpha=0.05)
                between_tests.append({"within_level": str(wl), "test": "F", "groups": [{"level": str(lv), "n": group_n[lv], "mean": _mean(cols_at[gi]), "sd": _sd(cols_at[gi])} for gi, lv in enumerate(b_levels)], "F": aov["F"], "df1": aov["df1"], "df2": aov["df2"], "p_raw": aov["p"], "eta_p": aov["eta_p"], "pairwise": ph})
        _until_holm(between_tests)
        for it in between_tests:
            it["significant"] = bool(it.get("p_adj") is not None and it["p_adj"] < 0.05)
        simple["between_by_level"] = between_tests
        simple["notes"].append("交互显著：核心证据是组间 × 被试内交互；简单效应为分解解释，需报告校正后 p 并说明族内校正范围（Holm）。")
    else:
        simple["notes"].append("交互不显著：不能据此宣称干预有效；被试内主效应可能反映成熟、练习或重测效应。未自动执行简单效应。")
    desc = []
    for lv in b_levels:
        ix = group_idx[lv]
        for li, wl in enumerate(w_levels):
            vals = Y[ix, li].tolist()
            desc.append({"between": lv, "within": wl, "n": len(vals), "mean": _mean(vals), "sd": _sd(vals)})
    cell_n = {str(lv): group_n[lv] for lv in b_levels}
    warnings = []
    if min(group_n.values()) < 5:
        warnings.append(f"最小单元格 n={min(group_n.values())}（<5），检验与区间稳定性有限。")
    if len(set(group_n.values())) > 1:
        warnings.append(f"组间样本量不等（{cell_n}）：采用未加权均值的经典 split-plot 平方和分解；极端不平衡时建议用回归/混合模型复核。")
    return {
        "mode": "mixed_anova", "dv": dv_col, "subject": subject_col, "within": within_col, "between": between_col,
        "within_levels": w_levels, "between_levels": b_levels, "n_subjects": n_total, "group_sizes": cell_n,
        "n_excluded_incomplete": lm["n_excluded_incomplete"], "n_skipped_missing": lm["n_skipped_missing"], "n_rows_raw": lm["n_rows_raw"],
        "effects": {
            "between": {"label": f"{between_col}", "ss": _safe_float(ss_between), "df1": df_b, "df2": df_eb, "ms": _safe_float(ms_b), "F": _safe_float(F_b), "p": _safe_float(p_b), "eta_p": _safe_float(eta_b), "sig": p_asterisks(p_b)},
            "within": {"label": f"{within_col}", "ss": _safe_float(ss_within), "df1": df_w, "df2": df_ew, "ms": _safe_float(ms_w), "F": _safe_float(F_w), "p_uncorrected": _safe_float(p_w), "p_gg": _safe_float(p_w_gg), "p_hf": _safe_float(p_w_hf), "p": _safe_float(p_w_dec), "eta_p": _safe_float(eta_w), "sig": p_asterisks(p_w_dec)},
            "interaction": {"label": f"{between_col} × {within_col}", "ss": _safe_float(ss_bw), "df1": df_bw, "df2": df_ew, "ms": _safe_float(ms_bw), "F": _safe_float(F_bw), "p_uncorrected": _safe_float(p_bw), "p_gg": _safe_float(p_bw_gg), "p_hf": _safe_float(p_bw_hf), "p": _safe_float(p_bw_dec), "eta_p": _safe_float(eta_bw), "sig": p_asterisks(p_bw_dec)},
            "error_between": {"ss": _safe_float(ss_subj_between), "df": df_eb, "ms": _safe_float(ms_eb)},
            "error_within": {"ss": _safe_float(ss_error_within), "df": df_ew, "ms": _safe_float(ms_ew)},
            "correction_used": correction, "interaction_significant": interaction_sig,
        },
        "sphericity": spher, "simple_effects": simple, "descriptives": desc, "warnings": warnings,
        "notes": ["混合 ANOVA 的交互效应是判断干预差异变化的核心指标，但其因果解释仍依赖随机化、基线均衡与测量质量。", "被试内因素 >2 水平时球形性同样适用于被试内与交互效应；违背时报告 GG 校正 p。", "不完整被试整例排除；若缺失非随机或比例高，需改用混合模型/多重插补（本脚本未实现）。", "交互不显著时，被试内主效应显著不能证明干预有效（可能为练习/成熟/重测效应）。"],
    }


# ═══════════════════════════════════════════════════════════════════════════
# 七、交互作用图（可选；matplotlib 缺失时跳过）
# ═══════════════════════════════════════════════════════════════════════════
def _setup_plot_font(lang="auto"):
    if not HAS_MPL:
        return None, False
    cands = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC", "Hiragino Sans GB", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "Source Han Sans SC", "Arial Unicode MS", "Heiti TC", "STHeiti"]
    available = {f.name for f in _fm.fontManager.ttflist}
    for nm in cands:
        if nm in available:
            _plt.rcParams["font.sans-serif"] = [nm, "DejaVu Sans", "sans-serif"]
            _plt.rcParams["font.family"] = "sans-serif"
            _plt.rcParams["axes.unicode_minus"] = False
            return nm, True
    _plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    _plt.rcParams["axes.unicode_minus"] = False
    return None, False


def plot_interactions(rows, factors_meta, dv_items, out_path, lang="auto"):
    """绘制交互作用图：2 因素 → 每个 DV 一幅 x×lines；3 因素 → 按第三因素分面。返回 (path 或 None, 说明 或 None)。"""
    if not HAS_MPL:
        return None, "matplotlib 不可用，未生成交互作用图（其余分析不受影响）。"
    fnames = list(factors_meta.keys())
    nf = len(fnames)
    if nf < 2:
        return None, "只有 1 个自变量，无交互作用图可绘制。"
    if nf > 3:
        return None, f"交互图仅支持 2–3 个因素（当前 {nf} 个），未绘图；可查看方差分析表与简单效应。"
    font, has_cjk = _setup_plot_font(lang)
    use_zh = (lang == "zh") or (lang == "auto" and has_cjk)
    if lang == "zh" and not has_cjk:
        use_zh = False
    colors = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed"]
    markers = ["o", "s", "^", "D", "v"]

    def fac_label(f):
        return factors_meta[f]["label"] if use_zh else f

    def lv_label(f, lv):
        meta = factors_meta[f]
        if use_zh:
            return _level_label(meta, lv)
        return str(lv)

    def _series(sub, x_f, g_f, dv):
        x_levels = factors_meta[x_f]["levels"]
        g_levels = factors_meta[g_f]["levels"]
        out = []
        for gl in g_levels:
            means, errs, ns = [], [], []
            for xl in x_levels:
                vals = [float(r[dv]) for r in sub if r[x_f] == xl and r[g_f] == gl]
                ns.append(len(vals))
                if len(vals) >= 2:
                    m = _mean(vals)
                    sem = _sem(vals)
                    means.append(m)
                    errs.append(1.96 * sem if sem is not None else 0.0)
                else:
                    means.append(_mean(vals) if vals else None)
                    errs.append(0.0)
            out.append((gl, means, errs, ns))
        return out

    dv_display = {}
    dvs = []
    for col, name in dv_items:
        dv_display[col] = name if use_zh else col
        dvs.append((col, dv_display[col]))

    def _draw(ax, sub, x_f, g_f, dv, title):
        x_levels = factors_meta[x_f]["levels"]
        series = _series(sub, x_f, g_f, dv)
        for si, (gl, means, errs, ns) in enumerate(series):
            xs = [i for i, m in enumerate(means) if m is not None]
            ys = [means[i] for i in xs]
            es = [errs[i] for i in xs]
            if xs:
                ax.errorbar(xs, ys, yerr=es, fmt=markers[si % len(markers)] + "-", color=colors[si % len(colors)], capsize=4, linewidth=2, markersize=7, label=lv_label(g_f, gl))
        ax.set_xticks(range(len(x_levels)))
        ax.set_xticklabels([lv_label(x_f, lv) for lv in x_levels], fontsize=9)
        ax.set_xlabel(fac_label(x_f), fontsize=10)
        ax.set_ylabel(dv_display.get(dv, dv), fontsize=10)
        if title:
            ax.set_title(title, fontsize=11, fontweight="bold")
        ax.legend(fontsize=8, title=fac_label(g_f), title_fontsize=8, frameon=False)
        ax.grid(axis="y", alpha=0.3)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    fig = None
    try:
        if nf == 2:
            fig, axes = _plt.subplots(1, len(dvs), figsize=(6.2 * len(dvs), 4.8), squeeze=False)
            for ci, (dv, nm) in enumerate(dvs):
                ax = axes[0][ci]
                _draw(ax, rows, fnames[0], fnames[1], dv, nm if use_zh else f"{dv}: {fnames[0]} × {fnames[1]}")
                ax.set_xlabel(fac_label(fnames[0]), fontsize=10)
                ax.set_ylabel(nm, fontsize=10)
        else:
            f3 = fnames[2]
            f3_levels = factors_meta[f3]["levels"]
            shown = f3_levels[:4]
            fig, axes = _plt.subplots(len(dvs), len(shown), figsize=(5.4 * len(shown), 4.2 * len(dvs)), squeeze=False)
            for ri, (dv, nm) in enumerate(dvs):
                for ci, lv in enumerate(shown):
                    sub = [r for r in rows if r[f3] == lv]
                    title = f"{nm} — {fac_label(f3)}={lv_label(f3, lv)}" if use_zh else f"{dv} — {f3}={lv}"
                    _draw(axes[ri][ci], sub, fnames[0], fnames[1], dv, title)
                    axes[ri][ci].set_ylabel(nm if use_zh else dv, fontsize=10)
        fig.suptitle("交互作用图（误差棒为 ±1.96 SE）" if use_zh else "Interaction plot (error bars: ±1.96 SE)", fontsize=12, fontweight="bold")
        fig.tight_layout(rect=[0, 0, 1, 0.96])
        fig.savefig(out_path, dpi=180, facecolor="white", bbox_inches="tight")
        _plt.close(fig)
        notes = []
        if not has_cjk and lang != "en":
            notes.append("未找到中文字体，图中标签改用变量名/水平编码（ASCII）。")
        if nf == 3 and len(factors_meta[fnames[2]]["levels"]) > 4:
            notes.append("第三因素水平超过 4 个，仅绘制前 4 个水平的分面。")
        return out_path, ("；".join(notes) if notes else None)
    except Exception as exc:
        try:
            if fig is not None:
                _plt.close(fig)
        except Exception:
            pass
        return None, f"交互图生成失败：{exc}"


# ═══════════════════════════════════════════════════════════════════════════
# 八、配置校验与分析主流程
# ═══════════════════════════════════════════════════════════════════════════
def validate_config(config):
    """校验顶层结构，返回错误字符串列表。"""
    errors = []
    if not isinstance(config, dict):
        return ["配置文件顶层必须是 JSON 对象"]
    for field in ("data_file", "factors", "dvs"):
        if field not in config or config.get(field) in (None, "", {}):
            errors.append(f"缺少必需字段: '{field}'")
    if errors:
        return errors
    if not isinstance(config["factors"], dict) or len(config["factors"]) == 0:
        errors.append("'factors' 必须为非空对象 {自变量名: 配置}")
    else:
        for fname, finfo in config["factors"].items():
            if not isinstance(finfo, dict):
                errors.append(f"factors.{fname} 必须为对象")
                continue
            if "levels" in finfo and finfo["levels"] is not None and not isinstance(finfo["levels"], dict):
                errors.append(f"factors.{fname}.levels 必须为 {{原始值: 编码值}} 对象")
            if "level_labels" in finfo and finfo["level_labels"] is not None and not isinstance(finfo["level_labels"], list):
                errors.append(f"factors.{fname}.level_labels 必须为数组")
    if not isinstance(config["dvs"], dict) or len(config["dvs"]) == 0:
        errors.append("'dvs' 必须为非空对象 {因变量列名: 显示名}")
    scales = config.get("scales", {})
    if scales and not isinstance(scales, dict):
        errors.append("'scales' 必须为对象 {量表名: [题项列名]}")
    elif isinstance(scales, dict):
        for sname, items in scales.items():
            if not isinstance(items, list) or not items:
                errors.append(f"scales.{sname} 必须为非空题项数组")
    for i, chk in enumerate(config.get("manipulation_checks", []) or []):
        if not isinstance(chk, dict):
            errors.append(f"manipulation_checks[{i}] 必须为对象")
            continue
        for f in ("iv", "check_var"):
            if not chk.get(f):
                errors.append(f"manipulation_checks[{i}] 缺少 '{f}'")
        typ = chk.get("type", "continuous")
        if typ not in ("continuous", "categorical"):
            errors.append(f"manipulation_checks[{i}].type 只能是 continuous 或 categorical")
        if typ == "categorical" and not isinstance(chk.get("correct_values"), dict):
            errors.append(f"manipulation_checks[{i}] 为 categorical 类型但缺少 correct_values 对象")
        if chk.get("expected_direction") not in (None, "high", "low"):
            errors.append(f"manipulation_checks[{i}].expected_direction 只能是 high / low / null")
    med = config.get("mediation")
    if med:
        if not isinstance(med, dict):
            errors.append("'mediation' 必须为对象")
        else:
            for f in ("X", "M", "Y_cols"):
                if not med.get(f):
                    errors.append(f"mediation 缺少 '{f}'")
            if "Y_cols" in med and not isinstance(med.get("Y_cols"), list):
                errors.append("mediation.Y_cols 必须为数组")
            if med.get("n_boot") is not None:
                try:
                    nb = int(med["n_boot"])
                    if not (50 <= nb <= 50000):
                        errors.append("mediation.n_boot 需在 50–50000 之间")
                except (TypeError, ValueError):
                    errors.append("mediation.n_boot 必须为整数")
    return errors


def _display_path(p):
    """报告/JSON 中展示的数据路径：工作区内用相对路径，否则仅保留文件名（避免泄露本地绝对路径）。"""
    try:
        rel = os.path.relpath(str(p), str(Path.cwd()))
        if not rel.startswith(".."):
            return rel.replace(os.sep, "/")
    except ValueError:
        pass
    return Path(p).name


def resolve_input_path(path_str, config_path=None):
    """data_file：先按 cwd 相对路径；不存在则回退到配置文件所在目录。"""
    p = Path(path_str)
    if p.is_absolute():
        return p
    cand = Path.cwd() / p
    if cand.exists():
        return cand
    if config_path is not None:
        alt = Path(config_path).resolve().parent / p
        if alt.exists():
            return alt
    return cand


def prepare_data(config, config_path=None):
    """加载数据、校验列、编码因素、构建量表。返回 (rows, factors_meta, reliability, warnings, data_path, columns)。"""
    data_path = resolve_input_path(config["data_file"], config_path)
    cols, rows = load_data(str(data_path))
    colset = set(cols)
    errors = []
    factors_cfg = config["factors"]
    for fname, finfo in factors_cfg.items():
        src = finfo.get("source_col") or fname
        if src not in colset:
            errors.append(f"自变量 {fname}: 数据中找不到列 '{src}'")
    scales = config.get("scales") or {}
    for sname, items in scales.items():
        miss = [it for it in items if it not in colset]
        if miss:
            errors.append(f"量表 {sname}: 以下题项在数据中不存在: {miss}")
    checks = config.get("manipulation_checks") or []
    for i, chk in enumerate(checks):
        var = chk.get("check_var")
        if var and var not in colset:
            errors.append(f"操纵检验[{i}] {chk.get('label', '')}: 数据中找不到列 '{var}'")
    available = colset | set(scales.keys()) | set(factors_cfg.keys())
    for dv_col in config["dvs"]:
        if dv_col not in available:
            errors.append(f"因变量 '{dv_col}' 在数据中不存在（也不是 scales 中定义的量表名）")
    med = config.get("mediation") or {}
    if med:
        for f in ("X", "W", "Z", "M"):
            val = med.get(f)
            if val and val not in available:
                errors.append(f"mediation.{f} = '{val}' 在数据/量表/自变量中不存在")
        for y in med.get("Y_cols", []) or []:
            if y not in available:
                errors.append(f"mediation.Y_cols 中的 '{y}' 在数据/量表/自变量中不存在")
    if errors:
        raise ConfigError("变量校验失败:\n  - " + "\n  - ".join(errors) + f"\n  数据中的列: {cols}")
    rows, factors_meta = encode_factors(rows, config["factors"])
    warnings = []
    for fname, meta in factors_meta.items():
        if meta.get("unmapped"):
            warnings.append(f"自变量 {fname}: 有 {meta['unmapped']} 行原始值不在 levels 映射中，已按缺失处理。")
    rel = {}
    if scales:
        rows, rel, rel_w = build_scales(rows, scales)
        warnings.extend(rel_w)
    return rows, factors_meta, rel, warnings, data_path, cols


def _audit_quality(rows, cols, config, factors_meta):
    """数据质量审计：缺失概况 + 编码提示（不自动插补/删除）。"""
    n = len(rows)
    used = set()
    for f, info in config["factors"].items():
        used.add(info.get("source_col") or f)
    for items in (config.get("scales") or {}).values():
        used.update(items)
    for chk in config.get("manipulation_checks") or []:
        used.add(chk.get("check_var"))
    used.update(config["dvs"].keys())
    med = config.get("mediation") or {}
    for f in ("X", "W", "Z", "M"):
        if med.get(f):
            used.add(med[f])
    for y in med.get("Y_cols", []) or []:
        used.add(y)
    missing = {}
    warnings = []
    for c in cols:
        if c not in used:
            continue
        nm = sum(1 for r in rows if r.get(c) is None)
        pct = nm / n if n else 0.0
        missing[c] = {"n_missing": nm, "pct": _safe_float(pct)}
        if pct >= 0.20 and nm > 0:
            warnings.append(f"列 {c} 缺失 {nm}/{n}（{pct * 100:.1f}% ≥ 20%）：完整案例分析可能产生较大样本损失与选择偏差，推断前须评估缺失机制。")
    for sname in (config.get("scales") or {}):
        nm = sum(1 for r in rows if r.get(sname) is None)
        if nm:
            missing[sname] = {"n_missing": nm, "pct": _safe_float(nm / n if n else 0.0)}
    level_counts = {}
    for f in factors_meta:
        counts = {str(lv): sum(1 for r in rows if r.get(f) == lv) for lv in factors_meta[f]["levels"]}
        level_counts[f] = counts
        if any(v == 0 for v in counts.values()):
            warnings.append(f"自变量 {f} 存在 0 观测的水平（{counts}）。")
        elif min(counts.values()) < 5:
            warnings.append(f"自变量 {f} 有水平样本量 < 5（{counts}），该水平的估计不稳定。")
    return {"n_rows": n, "n_columns": len(cols), "missing": missing, "level_counts": level_counts, "warnings": warnings}


def run_analysis(config, config_path=None, plot_lang="auto", no_plot=False, output_dir=None):
    """类型1 主流程：准备数据 → 信度 → 操纵检验 → 各 DV 的 ANOVA 决策树 → 中介 → 交互图 → 输出 JSON/MD。"""
    rows, factors_meta, rel, warnings, data_path, cols = prepare_data(config, config_path=config_path)
    n_rows = len(rows)
    # 显式 --output-dir 优先于配置里的 output_dir，避免命令行参数被静默忽略。
    if output_dir is not None:
        out_dir = Path(output_dir)
    else:
        out_dir = Path(config.get("output_dir") or "experiment_output")
    if not out_dir.is_absolute():
        out_dir = Path.cwd() / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    quality = _audit_quality(rows, cols, config, factors_meta)
    warnings.extend(quality["warnings"])
    med_cfg = config.get("mediation") or {}
    results = {
        "meta": {
            "tool": "exp_analysis.py", "version": SCRIPT_VERSION,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "data_file": _display_path(data_path), "n_rows": n_rows, "n_columns": len(cols),
            "numpy": np.__version__, "scipy": getattr(_sps, "__version__", None) if HAS_SCIPY else None,
            "distribution_backend": "scipy.stats" if HAS_SCIPY else "builtin_incomplete_beta_gamma",
            "factors": {f: {"label": m["label"], "levels": m["levels"], "level_labels": m["level_labels"], "source_col": m["source_col"]} for f, m in factors_meta.items()},
            "dvs": {k: v for k, v in config["dvs"].items()},
            "design": "between_subject_factorial",
            "alpha": 0.05, "plot_lang": plot_lang,
        },
        "quality": quality,
        "reliability": rel,
        "manipulation_checks": [],
        "anova": {},
        "mediation": None,
        "artifacts": [],
        "warnings": warnings,
        "limitations": [],
    }
    results["meta"]["mediation"] = {"configured": bool(med_cfg), "n_boot": med_cfg.get("n_boot", 5000) if med_cfg else None, "seed": med_cfg.get("seed", 42) if med_cfg else None, "X": med_cfg.get("X"), "W": med_cfg.get("W"), "Z": med_cfg.get("Z"), "M": med_cfg.get("M"), "Y_cols": med_cfg.get("Y_cols")}
    checks = config.get("manipulation_checks") or []
    if checks:
        try:
            results["manipulation_checks"] = manipulation_checks(rows, factors_meta, checks, alpha=0.05)
        except (ConfigError, StatsError) as exc:
            results["manipulation_checks"] = [{"error": str(exc), "label": "操纵检验"}]
            warnings.append(f"操纵检验执行失败：{exc}")
    for dv_col, dv_name in config["dvs"].items():
        try:
            results["anova"][dv_col] = run_factorial_anova(rows, factors_meta, dv_col, dv_name, alpha=0.05)
        except (StatsError, ConfigError, ValueError) as exc:
            results["anova"][dv_col] = {"dv": dv_col, "dv_name": dv_name, "error": str(exc)}
            warnings.append(f"方差分析（{dv_name}）未执行：{exc}")
    ok_dvs = [dv for dv in config["dvs"] if "error" not in results["anova"].get(dv, {})]
    if not ok_dvs:
        raise StatsError("所有因变量的方差分析均失败；请查看错误信息并检查设计/编码/样本量。")
    if med_cfg and med_cfg.get("M") and med_cfg.get("X"):
        try:
            results["mediation"] = mediated_moderation(rows, factors_meta, med_cfg, alpha=0.05)
        except ConfigError:
            raise
        except StatsError as exc:
            results["mediation"] = {"error": str(exc), "model": None}
            warnings.append(f"中介分析未执行：{exc}")
    if not no_plot and len(factors_meta) >= 2:
        plot_path = out_dir / "interaction_plot.png"
        try:
            dv_items = [(dv, config["dvs"][dv]) for dv in ok_dvs]
            path, note = plot_interactions(rows, factors_meta, dv_items, str(plot_path), lang=plot_lang)
            if path:
                results["artifacts"].append({"kind": "interaction_plot", "path": "interaction_plot.png"})
                if note:
                    warnings.append("交互图：" + note)
            else:
                results["plot_note"] = note
                if note:
                    warnings.append("交互图未生成：" + note)
        except Exception as exc:
            results["plot_note"] = f"交互图生成失败：{exc}"
            warnings.append(f"交互图未生成：{exc}")
    elif len(factors_meta) < 2:
        results["plot_note"] = "仅 1 个自变量，无交互图。"
    lims = []
    lims.append("缺失数据未插补：各分析使用对应变量的完整案例（listwise）；若缺失非随机或比例较高，估计可能存在选择偏差，需报告缺失机制与敏感性分析。")
    lims.append("方差分析的独立性与随机化假设来自研究设计；脚本不能检验随机化是否成功。")
    lims.append("本脚本对平衡/轻度不平衡的被试间设计使用效应编码 Type III SS；空单元或极端不平衡时不可估计，极端不平衡下 Type III 检验的稳健性有限，建议用回归或混合模型复核。")
    lims.append("事后比较采用基于模型误差均方的 Holm–Bonferroni 校正成对比较，替代依赖 statsmodels/pingouin 的 Tukey HSD；Holm 控制族错误率但通常比 Tukey 保守，原始 p 与校正 p 均已给出。")
    lims.append("中介分析为观测数据上的 OLS + 百分位 Bootstrap：不证明因果；b 路径未被调节；未实现 BCa 区间、多重中介、链式中介、稳健标准误或缺失数据模型。")
    lims.append("未实现/仅提供方法指导：多层模型（HLM）、交叉随机效应、刺激物抽样 LMM、复杂重复测量、CFA/SEM、Welch ANOVA/稳健标准误、贝叶斯或增长模型。")
    lims.append("ICC 与被试内/混合 ANOVA 仅通过各自的有限 CLI 模式执行，不纳入 config 主流程；相关结果须在报告中单独说明其假设与限制。")
    lims.append("分布尾概率后端：" + ("scipy.stats（版本 " + str(getattr(_sps, "__version__", "")) + "）" if HAS_SCIPY else "内置正则化不完全 Beta/Gamma 函数（不依赖 scipy/statsmodels/pingouin；已用已知临界值校验）") + "。")
    for dv, res in results["anova"].items():
        if isinstance(res, dict) and "error" in res:
            lims.append(f"因变量 {res.get('dv_name', dv)} 的方差分析未执行：{res['error']}")
        elif isinstance(res, dict):
            lev = res.get("levene")
            if lev and lev.get("p") is not None and lev["p"] < 0.05 and len(res.get("factors", [])) >= 1:
                lims.append(f"因变量 {res.get('dv_name', dv)}：Levene 方差齐性检验 p = {lev['p']:.3f} < .05，经典 ANOVA F 对异方差并不稳健；本脚本未实现 Welch ANOVA/稳健标准误，请谨慎解释并在必要时改用稳健方法（分组比较的操纵检验/简单效应中的两组 t 已自动改用 Welch）。")
            if res.get("cell_warning"):
                lims.append(f"因变量 {res.get('dv_name', dv)}：{res['cell_warning']}")
    if med_cfg and isinstance(results.get("mediation"), dict) and results["mediation"].get("error"):
        lims.append("中介分析未执行：" + results["mediation"]["error"])
    if results.get("plot_note"):
        lims.append("交互图：" + results["plot_note"])
    lims.append("数据隐私：报告仅含汇总统计，不含个体原始行；运行前应完成数据授权、脱敏与最小化，并妥善保管原始数据与输出目录。")
    results["limitations"] = lims
    results = _sanitize(results)
    json_path = out_dir / "analysis_results.json"
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    md = render_report_md(results)
    md_path = out_dir / "analysis_report.md"
    md_path.write_text(md, encoding="utf-8")
    paths = {"output_dir": str(out_dir), "json": str(json_path), "markdown": str(md_path), "plot": str(out_dir / "interaction_plot.png") if any(a.get("kind") == "interaction_plot" for a in results.get("artifacts", [])) else None}
    return {"results": results, "paths": paths}


# ═══════════════════════════════════════════════════════════════════════════
# 九、Markdown 报告渲染
# ═══════════════════════════════════════════════════════════════════════════
def f3(x, digits=3):
    if x is None:
        return "N/A"
    return f"{float(x):.{digits}f}"


def f1(x, digits=2):
    if x is None:
        return "N/A"
    return f"{float(x):.{digits}f}"


def _md_table(headers, rows):
    out = ["| " + " | ".join(str(h) for h in headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c).replace("|", "/").replace("\n", "<br>") if c is not None else "" for c in r) + " |")
    return "\n".join(out)


def render_mc_md(checks):
    lines = []
    for i, mc in enumerate(checks, 1):
        if "error" in mc:
            lines.append(f"### {i}. 操纵检验执行失败\n\n> {mc['error']}\n")
            continue
        title = mc.get("label", mc.get("check_var", ""))
        typ = mc.get("type")
        status = "通过" if mc.get("passed") else "未通过"
        lines.append(f"### {i}. {title}（{mc.get('iv_label', mc.get('iv', ''))}；{'分类型' if typ == 'categorical' else '连续型'}操纵检验）\n")
        if typ == "categorical":
            rows = [[r["label"], r["n_correct"], r["n_total"], f"{r['rate'] * 100:.1f}%", "达标" if r["passed"] else "未达标"] for r in mc.get("rows", [])]
            lines.append(_md_table(["组别", "正确 n", "总 n", "正确率", f"阈值 {mc.get('threshold', 0.8) * 100:.0f}%"], rows))
            lines.append("")
            lines.append(f"卡方检验：χ²({mc.get('df') if mc.get('df') is not None else 'N/A'}) = {f3(mc.get('chi2'))}，{format_p_eq(mc.get('p'))}。结论：**{status}**" + ("（各组正确率均达到阈值）" if mc.get("passed") else "（存在未达阈值组）") + "。")
            for note in mc.get("notes", []) or []:
                lines.append(f"- 注意：{note}")
            lines.append("- 正确率阈值是约定标准（常用 ≥ 80% 或更严格的 90%），不是统计显著性；操纵检验未通过时应如实报告并讨论对其后检验解释的影响，不得删除检验题。")
            lines.append("")
            continue
        method = mc.get("method")
        if method == "t":
            rows = [[g["label"], g["n"], f3(g["mean"]), f3(g["sd"])] for g in mc.get("groups", [])]
            lines.append(_md_table(["组别", "n", "M", "SD"], rows))
            lines.append("")
            welch_note = "（方差不齐，采用 Welch 校正）" if mc.get("welch") else "（方差齐性成立/未违背，采用 Student t）"
            lines.append(f"独立样本 t 检验：t({f1(mc.get('df'), 2)}) = {f3(mc.get('t'))}，{format_p_eq(mc.get('p'))}，Cohen's d = {f3(mc.get('cohen_d'))} {welch_note}。")
            lines.append(f"方向预期：{mc.get('direction_text', '—')}；方向符合：{'是' if mc.get('direction_ok') else '否'}。结论：**{status}**（标准：p < .05 且方向符合预期）。\n")
        elif method == "oneway_anova":
            rows = [[g["label"], g["n"], f3(g["mean"]), f3(g["sd"])] for g in mc.get("groups", [])]
            lines.append(_md_table(["组别", "n", "M", "SD"], rows))
            lines.append("")
            lines.append(f"单因素 ANOVA：F({mc.get('df1')}, {mc.get('df2')}) = {f3(mc.get('F'))}，{format_p_eq(mc.get('p'))}，η²p = {f3(mc.get('eta_p'))}。结论：**{status}**（整体 p < .05）。\n")
            ph = mc.get("posthoc") or []
            if ph:
                lines.append("**Holm–Bonferroni 校正成对比较**\n")
                lines.append(_md_table(["组 1", "组 2", "均值差", "p_raw", "p_adj", "显著"], [[p["a"], p["b"], f3(p["diff"]), f3(p["p_raw"]), f3(p["p_adj"]), "是" if p["significant"] else "否"] for p in ph]))
                lines.append("")
        elif method == "factorial_anova":
            lines.append(f"全因素 ANOVA（n = {mc.get('n')}，剔除缺失 {mc.get('n_excluded_missing', 0)} 行）；判据：目标操纵主效应显著 + 其它主效应不显著（无交叉污染）+ 交互不显著。\n")
            rows = [[e["term"], f3(e.get("F")), f3(e.get("df")), f3(e.get("p")), f3(e.get("eta_p")), e.get("judge", "")] for e in mc.get("effects", [])]
            lines.append(_md_table(["效应", "F", "df", "p", "η²p", "判断"], rows))
            lines.append("")
            if mc.get("cells"):
                rows = [[c["label"], c["n"], f3(c.get("mean")), f3(c.get("sd"))] for c in mc["cells"]]
                lines.append(_md_table(["单元", "n", "M", "SD"], rows))
                lines.append("")
            if mc.get("issues"):
                lines.append("**问题：** " + "；".join(mc["issues"]) + "\n")
                lines.append(f"结论：**{status}**。\n")
            else:
                lines.append("结论：**通过**（目标操纵主效应显著，无交叉污染，无显著交互）。\n")
            if mc.get("reason"):
                lines.append(f"> 说明：{mc['reason']}\n")
        else:
            lines.append(f"> 该方法当前未能执行：{mc.get('reason', '原因未知')}。结论：**未验证**（不得写成通过或不显著）。\n")
    return "\n".join(lines)


def _simple_effect_table(tests):
    lines = []
    for t in tests:
        if t.get("test") == "skipped":
            lines.append(f"- 条件「{t['condition']}」：{t.get('reason', '无法检验')}")
            continue
        grp_txt = "；".join(f"{g['label']} M={f3(g['mean'])}, SD={f3(g['sd'])}, n={g['n']}" for g in t.get("groups", []))
        adj = t.get("p_adj")
        sig_txt = "显著" if t.get("significant") else ("边缘显著" if adj is not None and adj < 0.10 else "不显著")
        if t.get("test") == "t":
            lines.append(f"**条件：{t['condition']}**（{grp_txt}）")
            lines.append("")
            lines.append(f"- 独立样本 t 检验（{'Welch' if t.get('welch') else 'Student'}）：t({f1(t.get('df'), 2)}) = {f3(t.get('t'))}，p_raw = {f3(t.get('p_raw'))}，Holm 校正 p_adj = {f3(adj)} {t.get('sig', '')}；均值差 = {f3(t.get('mean_diff'))}，95% CI [{f3(t.get('ci_low'))}, {f3(t.get('ci_high'))}]，Cohen's d = {f3(t.get('cohen_d'))}。→ {sig_txt}")
            lines.append("")
        else:
            lines.append(f"**条件：{t['condition']}**（{grp_txt}）")
            lines.append("")
            lines.append(f"- 单因素 ANOVA：F({t.get('df1')}, {f1(t.get('df2'), 2)}) = {f3(t.get('F'))}，p_raw = {f3(t.get('p_raw'))}，Holm 校正 p_adj = {f3(adj)} {t.get('sig', '')}，η²p = {f3(t.get('eta_p'))}。→ {sig_txt}")
            lines.append("")
            ph = t.get("pairwise") or []
            if ph:
                lines.append(_md_table(["对比", "均值差", "p_raw", "Holm p_adj", "95% CI(校正)", "显著"], [[f"{p['a']} vs {p['b']}", f3(p["diff"]), f3(p["p_raw"]), f3(p["p_adj"]), f"[{f3(p.get('ci_low'))}, {f3(p.get('ci_high'))}]", "是" if p["significant"] else "否"] for p in ph]))
                lines.append("")
    return "\n".join(lines)


def render_anova_md(res):
    lines = []
    if "error" in res:
        return f"### {res.get('dv_name', res.get('dv', ''))}\n\n> 方差分析未执行：{res['error']}\n"
    lines.append(f"### {res.get('dv_name', res.get('dv', ''))}\n")
    lines.append(f"- 分析样本：n = {res.get('n')}（因变量/自变量缺失而排除 {res.get('n_excluded_missing', 0)} 行；完整案例 listwise）。")
    lev = res.get("levene")
    if lev:
        lev_txt = "方差齐性假设成立" if (lev.get("p") is not None and lev["p"] >= 0.05) else "方差不齐：经典 F 对异方差不稳健，需谨慎解释（见局限性；两组简单效应/操纵检验已自动改用 Welch）"
        lines.append(f"- Brown–Forsythe 方差齐性检验（中位数中心化 Levene）：F({lev['df1']}, {lev['df2']}) = {f3(lev.get('F'))}，{format_p_eq(lev.get('p'))} → {lev_txt}。")
    else:
        lines.append("- 方差齐性检验：可用单元格不足，未执行。")
    if res.get("cell_warning"):
        lines.append(f"- ⚠️ {res['cell_warning']}")
    lines.append("")
    lines.append("#### 方差分析表（效应编码全因子模型，Type III SS）\n")
    rows = []
    for e in res["anova"]["effects"]:
        rows.append([e["term"], f3(e.get("ss")), f1(e.get("df"), 0), f3(e.get("ms")), f3(e.get("F")), f"{f3(e.get('p'))} {e.get('sig', '')}".strip(), f3(e.get("eta_p"))])
    rr = res["anova"]["residual"]
    rows.append(["残差（Residual）", f3(rr.get("ss")), f1(rr.get("df"), 0), f3(rr.get("ms")), "—", "—", "—"])
    lines.append(_md_table(["效应", "SS", "df", "MS", "F", "p", "η²p"], rows))
    lines.append("")
    lines.append(f"模型 R² = {f3(res['anova'].get('r_squared'), 4)}，调整 R² = {f3(res['anova'].get('adj_r_squared'), 4)}；显著性标记：† p < .10，* p < .05，** p < .01，*** p < .001。\n")
    dec = res["decision"]
    lines.append("#### 决策树执行\n")
    for n in dec.get("notes", []):
        lines.append(f"- {n}")
    lines.append("")
    if dec.get("simple_effects"):
        if dec.get("exploratory"):
            lines.append("> 交互为边缘显著（.05 ≤ p < .10），以下简单效应按探索性分析报告，须明确标注“边缘显著”，不得当作确证性结论。\n")
        for block in dec["simple_effects"]:
            lines.append(f"##### 简单效应：焦点 {block['focal_label']}（{block['focal']}），交互项 {block['interaction']}\n")
            lines.append(_simple_effect_table(block.get("tests", [])))
            lines.append("")
        lines.append("> 解释规则：在交互显著时不要回头解释主效应；简单效应 p 值已在焦点因素族内做 Holm 校正，2 水平焦点用独立样本 t（按 Levene 自动 Welch），3+ 水平焦点用单因素 ANOVA + 成对比较。\n")
    if dec.get("main_effects"):
        lines.append("##### 主效应与事后比较\n")
        for me in dec["main_effects"]:
            rows = [[g["label"], g["n"], f3(g.get("mean")), f3(g.get("sd"))] for g in me.get("level_means", [])]
            verdict = "显著" if me.get("significant") else ("边缘显著（探索性）" if me.get("marginal") else "不显著")
            lines.append(f"**{me['label']}（{me['factor']}）**：F({me['df1']}, {me['df2']}) = {f3(me.get('F'))}，{format_p_eq(me.get('p'))}，η²p = {f3(me.get('eta_p'))} → {verdict}。")
            lines.append("")
            lines.append(_md_table(["水平", "n", "M", "SD"], rows))
            lines.append("")
            if me.get("direction"):
                lines.append(f"- 方向：{me['direction']}。")
            if me.get("significant") and len(me.get("level_means", [])) == 2:
                lines.append("- 仅 2 个水平：直接比较均值，无需事后检验。")
            if me.get("posthoc"):
                lines.append("- **事后比较（Holm–Bonferroni 校正；基于模型误差均方）**")
                lines.append("")
                lines.append(_md_table(["组 1", "组 2", "均值差", "p_raw", "p_adj", "95% CI(校正)", "显著"], [[p["a"], p["b"], f3(p["diff"]), f3(p["p_raw"]), f3(p["p_adj"]), f"[{f3(p.get('ci_low'))}, {f3(p.get('ci_high'))}]", "是" if p["significant"] else "否"] for p in me["posthoc"]]))
                lines.append("")
            lines.append("")
    lines.append("#### 各单元均值与标准差\n")
    rows = []
    for c in res.get("cells", []):
        rows.append([c["label"], c["n"], f3(c.get("mean")), f3(c.get("sd"))])
    lines.append(_md_table(["单元（因素水平组合）", "n", "M", "SD"], rows))
    lines.append("")
    return "\n".join(lines)


def _coef_table_md(coefs):
    rows = []
    for c in coefs:
        rows.append([c.get("label", c.get("term")), c.get("term"), f3(c.get("B"), 4), f3(c.get("SE"), 4), f3(c.get("t"), 3), f"{format_p(c.get('p'))} {c.get('sig', '')}".strip()])
    return _md_table(["系数", "项", "B", "SE", "t", "p"], rows)


def render_mediation_md(med):
    lines = []
    if not med:
        return ""
    if isinstance(med, dict) and med.get("error"):
        lines.append("## 中介 / 被调节的中介分析\n")
        lines.append(f"> 中介分析未执行：{med['error']}\n")
        lines.append("> 不报告任何间接效应或 Index；请检查样本量、缺失与变量编码后重试，或改用其他方法。\n")
        return "\n".join(lines)
    lines.append("## 中介 / 被调节的中介分析\n")
    model = med.get("model", "")
    lines.append(f"- 模型：**PROCESS {model}**（X = {med.get('X')}，M = {med.get('M')}，W = {med.get('W') or '—'}，Z = {med.get('Z') or '—'}）")
    lines.append(f"- Bootstrap：要求 {med.get('n_boot_requested')} 次，seed = {med.get('seed')}，区间方法：{med.get('ci')} 百分位区间；b 路径（M→Y）不受 W/Z 调节。")
    for n in med.get("notes", []):
        lines.append(f"- 说明：{n}")
    lines.append("")
    for oi, out in enumerate(med.get("outcomes", []), 1):
        lines.append(f"### {oi}. 结局变量：{out.get('outcome_name')}（{out.get('outcome')}；n = {out.get('n')}，缺失排除 {out.get('n_excluded_missing')} 行）\n")
        a = out["a_path"]
        lines.append(f"#### a 路径模型（Outcome: {med.get('M')}）\n")
        lines.append(f"R² = {f3(a.get('r_squared'), 4)}，调整 R² = {f3(a.get('adj_r_squared'), 4)}，F({a.get('df_model')}, {a.get('df_resid')}) = {f3(a.get('F'))}，{format_p_eq(a.get('p_F'))}。\n")
        lines.append(_coef_table_md(a["coefficients"]))
        lines.append("")
        c = out["c_path"]
        lines.append(f"#### c′ 路径模型（Outcome: {out.get('outcome_name')}）\n")
        lines.append(f"R² = {f3(c.get('r_squared'), 4)}，调整 R² = {f3(c.get('adj_r_squared'), 4)}，F({c.get('df_model')}, {c.get('df_resid')}) = {f3(c.get('F'))}，{format_p_eq(c.get('p_F'))}。\n")
        lines.append(_coef_table_md(c["coefficients"]))
        lines.append("")
        inter = out.get("interactions") or []
        idx_rows = out.get("index_of_moderated_mediation") or []
        if inter:
            lines.append("#### Step 1：a 路径交互项检验\n")
            lines.append(_md_table(["交互项", "B", "p", "判断"], [[i["term"], f3(i.get("B"), 4), f"{f3(i.get('p'))} {i.get('sig', '')}".strip(), "显著" if i.get("significant") else ("边缘显著" if (i.get("p") is not None and i["p"] < 0.10) else "不显著")] for i in inter]))
            lines.append("")
            lines.append("#### Step 2：Index of Moderated Mediation（判决依据）\n")
            lines.append(_md_table(["指数", "Index", "Boot SE", "95% CI", "结论"], [[f"Index_{i['term']}", f3(i.get("index"), 4), f3(i.get("boot_se"), 4), f"[{f3(i.get('ci_low'), 4)}, {f3(i.get('ci_high'), 4)}]", "成立（CI 不含 0）" if i.get("significant") else "不成立（CI 含 0）"] for i in idx_rows]))
            lines.append("")
            lines.append("> 判据：Index 的 Bootstrap 95% CI 不含 0 才可宣称被调节的中介成立；个别条件间接效应显著但 Index 不显著时只能作为探索性发现。\n")
        lines.append("#### Step 3：条件间接效应\n")
        rows = []
        for r in out.get("conditional_indirect_effects", []):
            rows.append([r.get("condition", "总体"), f3(r.get("a_conditional"), 4), f3(r.get("indirect"), 4), f3(r.get("boot_se"), 4), f"[{f3(r.get('ci_low'), 4)}, {f3(r.get('ci_high'), 4)}]", "显著（CI 不含 0）" if r.get("significant") else "不显著"])
        lines.append(_md_table(["条件", "条件 a", "间接效应 a×b", "Boot SE", "95% CI", "判断"], rows))
        lines.append("")
        for n in out.get("notes", []) or []:
            lines.append(f"- 注意：{n}")
        lines.append("")
    lines.append("> 中介解释边界：间接效应显著不等于因果机制成立；需结合随机化、时序、理论排除混淆与替代解释。\n")
    return "\n".join(lines)


def render_report_md(results):
    meta = results["meta"]
    lines = []
    lines.append("# 实验数据分析报告\n")
    lines.append(f"> 数据文件：{Path(meta['data_file']).name} ｜ 原始记录数 N = {meta['n_rows']} ｜ 分析时间：{meta['generated_at']} ｜ 工具：{meta['tool']} v{meta['version']}")
    lines.append(f"> 分布后端：{meta.get('distribution_backend')}（scipy: {meta.get('scipy') or '未安装，已用内置精确实现'}；numpy {meta.get('numpy')}）")
    med_meta = meta.get("mediation") or {}
    if med_meta.get("configured"):
        lines.append(f"> Bootstrap：{med_meta.get('n_boot')} 次，seed = {med_meta.get('seed')}，百分位 95% CI")
    lines.append("")
    lines.append("> 本报告由脚本生成**统计输出与判定标记**；文字解释、因果表述与理论机制须由研究者结合实验设计复核。脚本只输出汇总结果，不包含个体原始行。\n")
    lines.append("## 0. 数据与设计概览\n")
    fac_rows = []
    for f, info in meta["factors"].items():
        lv = "；".join(f"{lv} = {lab}" for lv, lab in zip(info["levels"], info["level_labels"]))
        fac_rows.append([f, info["label"], info.get("source_col"), lv])
    lines.append(_md_table(["自变量", "显示名", "数据列", "水平（编码 = 标签）"], fac_rows))
    lines.append("")
    lines.append("- 因变量：" + "；".join(f"{k}（{v}）" for k, v in meta["dvs"].items()))
    lines.append(f"- 设计：被试间全因素设计（{len(meta['factors'])} 个自变量）；检验各因变量的 Type III ANOVA，并按“最高阶交互 → 低阶交互 → 主效应”决策树解释。")
    q = results.get("quality") or {}
    if q.get("missing"):
        miss_rows = [[c, v["n_missing"], f"{v['pct'] * 100:.1f}%"] for c, v in q["missing"].items() if v["n_missing"] > 0]
        if miss_rows:
            lines.append("- 缺失概况（仅列有缺失的变量）：")
            lines.append("")
            lines.append(_md_table(["变量", "缺失 n", "缺失比例"], miss_rows))
            lines.append("")
    lines.append("- 编码与样本：自变量按配置映射为数值编码（0/1 或原值）；完整案例筛选规则见各分析 n。")
    lines.append("")
    rel = results.get("reliability") or {}
    lines.append("## 一、信度分析\n")
    if rel:
        rows = [[name, r["n_items"], f3(r.get("alpha"), 3), r.get("interpretation", ""), f"{r.get('n_alpha')}/{r.get('n_total')}"] for name, r in rel.items()]
        lines.append(_md_table(["量表", "题项数", "Cronbach's α", "评价", "α 计算 n（完整题项）"], rows))
        lines.append("")
        lines.append("> 评价标准（启发式）：≥ .90 优秀；≥ .80 良好；≥ .70 可接受；≥ .60 偏低需说明；< .60 不可接受。反向计分题须在数据预处理阶段完成重编码（脚本不自动识别）；量表得分为可用题项均值。\n")
    else:
        lines.append("配置未定义 scales，未计算信度；若使用多题项量表，建议补充 scales 并报告 Cronbach's α。\n")
    checks = results.get("manipulation_checks") or []
    if checks:
        lines.append("## 二、操纵检验\n")
        lines.append(render_mc_md(checks))
        lines.append("")
    else:
        lines.append("## 二、操纵检验\n\n配置未定义 manipulation_checks，未执行操纵检验；如为实验操纵研究，建议补充直接操纵检验并报告。\n")
    lines.append("## 三、描述统计与方差分析\n")
    for res in results.get("anova", {}).values():
        lines.append(render_anova_md(res))
        lines.append("")
    med = results.get("mediation")
    if med:
        lines.append(render_mediation_md(med))
        lines.append("")
    art = [a for a in (results.get("artifacts") or []) if a.get("kind") == "interaction_plot"]
    if art:
        lines.append("## 交互作用图\n")
        lines.append("![交互作用图](interaction_plot.png)\n")
        lines.append("> 误差棒为均值 ± 1.96 SE（约 95% CI）；线条交叉提示可能存在交互，是否显著以方差分析表与简单效应为准。\n")
    elif results.get("plot_note"):
        lines.append("## 交互作用图\n\n" + f"> 未生成交互图：{results['plot_note']}\n")
    lines.append("## 局限性、假设与未执行项\n")
    for lim in results.get("limitations", []):
        lines.append(f"- {lim}")
    if results.get("warnings"):
        lines.append("")
        lines.append("## 运行警告\n")
        for w in results["warnings"]:
            lines.append(f"- {w}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("**报告规范提示：** 正文引用统计量时使用 APA 格式（如 F(1, 48) = 5.23, p = .026, η²p = .098；t(48) = 2.34, p = .023, d = 0.42；间接效应 = 0.20, 95% CI [0.05, 0.36]）；不显著写具体 p 值而非 p = ns；边缘显著（.05 ≤ p < .10）须标注为探索性。详见 references/analysis-playbook.md。")
    lines.append("")
    return "\n".join(lines)


# ──────────────────────── 有限 CLI 的 Markdown 渲染 ────────────────────────
def render_icc_md(res):
    lines = ["# ICC 诊断报告（嵌套设计，空模型近似）\n"]
    lines.append(f"- 因变量：{res['dv']}；分组/聚类变量：{res['group']}")
    lines.append(f"- 有效观测 N = {res['n']}，组数 k = {res['n_groups']}，组规模：平均 {f1(res['group_sizes']['mean'], 1)}（最小 {res['group_sizes']['min']}，最大 {res['group_sizes']['max']}）")
    lines.append(f"- 组间均方 MSB = {f3(res['ms_between'])}（df = {res['df_between']}）；组内均方 MSW = {f3(res['ms_within'])}（df = {res['df_within']}）")
    lines.append(f"- 组间差异检验：F({res['df_between']}, {res['df_within']}) = {f3(res['F'])}，{format_p_eq(res['p'])}")
    lines.append(f"- **ICC(1) = {f3(res['icc'], 4)}**（ANOVA 估计量，m0 = {f3(res.get('m0'), 3)}）")
    lines.append(f"- 解读：{res['interpretation']}\n")
    lines.append("## 方法与边界\n")
    for n in res.get("notes", []):
        lines.append(f"- {n}")
    lines.append("")
    lines.append("> 本输出只是空模型的一次性方差成分诊断，不是最终多层模型；不得仅凭 ICC ≤ .05 就认定普通 ANOVA 合适。聚类是否进入模型应由抽样/随机化设计决定；如需要多层模型、随机斜率、交叉随机效应或 Satterthwaite/Kenward–Roger 自由度，请使用相应软件/流程（本脚本未实现）。\n")
    return "\n".join(lines)


def render_rm_md(res):
    a = res["anova"]
    spher = res["sphericity"]
    lines = ["# 重复测量 ANOVA 报告（单因素被试内设计）\n"]
    lines.append(f"- 因变量：{res['dv']}；被试 ID：{res['subject']}；被试内因素：{res['within']}（水平：{', '.join(str(x) for x in res['within_levels'])}）")
    lines.append(f"- 完整被试 n = {res['n_subjects']}；不完整/整例排除 = {res['n_excluded_incomplete']}；因关键变量缺失跳过行 = {res['n_skipped_missing']}（原始行 {res['n_rows_raw']}）")
    lines.append("")
    lines.append("## 描述统计\n")
    lines.append(_md_table(["水平", "n", "M", "SD"], [[d["level"], d["n"], f3(d["mean"]), f3(d["sd"])] for d in res["descriptives"]]))
    lines.append("")
    lines.append("## 方差分析结果\n")
    lines.append(_md_table(["来源", "SS", "df", "MS", "F", "p", "η²p"], [
        ["被试内效应（" + res["within"] + "）", f3(a["ss_within"]), f1(a["df1"], 0), f3(a["ms_within"]), f3(a["F"]), f3(a["p_uncorrected"]), f3(a["eta_p"])],
        ["误差（被试内）", f3(a["ss_error"]), f1(a["df2"], 0), f3(a["ms_error"]), "—", "—", "—"],
    ]))
    lines.append("")
    lines.append("## 球形性检验与校正\n")
    if spher.get("applicable"):
        lines.append(f"- Mauchly 球形检验：W = {f3(spher.get('W'), 4)}，χ²({spher.get('df')}) = {f3(spher.get('chi2'))}，{format_p_eq(spher.get('p'))}。{spher.get('note') or ''}")
        lines.append(f"- Greenhouse–Geisser ε = {f3(a.get('epsilon_gg'), 3)}；校正后 F({f1(a['df1'] * a['epsilon_gg'], 2)}, {f1(a['df2'] * a['epsilon_gg'], 2)}) = {f3(a['F'])}，p_GG = {f3(a.get('p_gg'))}")
        lines.append(f"- Huynh–Feldt ε = {f3(a.get('epsilon_hf'), 3)}；校正后 p_HF = {f3(a.get('p_hf'))}")
        lines.append(f"- 决策：采用校正方式 = **{a.get('correction_used')}**，报告 p = {f3(a.get('p_decision'))}。")
    else:
        lines.append(f"- {spher.get('note', '2 个水平无需球形检验')}")
        lines.append(f"- 决策：采用未校正结果，F({a['df1']}, {a['df2']}) = {f3(a['F'])}，p = {f3(a.get('p_decision'))}。")
    lines.append("")
    pw = res.get("pairwise") or []
    if pw:
        lines.append("## 事后检验（配对 t + Holm–Bonferroni 校正）\n")
        lines.append(_md_table(["对比", "M差", "t", "df", "p_raw", "p_adj", "d_z", "显著"], [[f"{p['a']} vs {p['b']}", f3(p["mean_diff"]), f3(p["t"]), p["df"], f3(p["p_raw"]), f3(p["p_adj"]), f3(p["cohen_dz"]), "是" if p["significant"] else "否"] for p in pw]))
        lines.append("")
    else:
        lines.append("## 事后检验\n\n仅当采用 p < .05 的校正后结果且水平数 > 2 时执行成对比较；本次未执行或无需执行。\n")
    lines.append("## 说明与边界\n")
    for n in res.get("notes", []):
        lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


def render_mixed_md(res):
    e = res["effects"]
    spher = res["sphericity"]
    lines = ["# 混合设计 ANOVA 报告（组间 × 被试内）\n"]
    lines.append(f"- 因变量：{res['dv']}；被试 ID：{res['subject']}；组间因素：{res['between']}（{', '.join(str(x) for x in res['between_levels'])}，n = {res['group_sizes']}）；被试内因素：{res['within']}（{', '.join(str(x) for x in res['within_levels'])}）")
    lines.append(f"- 完整被试 N = {res['n_subjects']}；不完整/整例排除 = {res['n_excluded_incomplete']}；关键变量缺失跳过行 = {res['n_skipped_missing']}（原始行 {res['n_rows_raw']}）")
    lines.append("")
    lines.append("## 方差分析结果\n")
    lines.append(_md_table(["来源", "F", "df1", "df2", "p（决策/校正后）", "η²p", "备注"], [
        [f"组间：{res['between']}", f3(e["between"]["F"]), e["between"]["df1"], e["between"]["df2"], f3(e["between"]["p"]), f3(e["between"]["eta_p"]), "经典 split-plot 组间检验"],
        [f"被试内：{res['within']}", f3(e["within"]["F"]), e["within"]["df1"], f1(e["within"]["df2"], 0), f3(e["within"]["p"]), f3(e["within"]["eta_p"]), f"未校正 p = {f3(e['within'].get('p_uncorrected'))}；GG p = {f3(e['within'].get('p_gg'))}"],
        [f"交互：{e['interaction']['label']}", f3(e["interaction"]["F"]), e["interaction"]["df1"], f1(e["interaction"]["df2"], 0), f3(e["interaction"]["p"]), f3(e["interaction"]["eta_p"]), f"未校正 p = {f3(e['interaction'].get('p_uncorrected'))}；GG p = {f3(e['interaction'].get('p_gg'))}"],
    ]))
    lines.append("")
    lines.append(f"- 误差（组间/被试间）：SS = {f3(e['error_between']['ss'])}，df = {e['error_between']['df']}，MS = {f3(e['error_between']['ms'])}")
    lines.append(f"- 误差（被试内）：SS = {f3(e['error_within']['ss'])}，df = {e['error_within']['df']}，MS = {f3(e['error_within']['ms'])}")
    lines.append(f"- 校正方式：{e['correction_used']}；交互是否显著（α = .05）：{'是' if e['interaction_significant'] else '否'}")
    lines.append("")
    lines.append("## 球形性检验\n")
    if spher.get("applicable"):
        lines.append(f"- Mauchly 球形检验（合并组内协方差）：W = {f3(spher.get('W'), 4)}，χ²({spher.get('df')}) = {f3(spher.get('chi2'))}，{format_p_eq(spher.get('p'))}；ε_GG = {f3(spher.get('epsilon_gg'), 3)}，ε_HF = {f3(spher.get('epsilon_hf'), 3)}。{spher.get('note') or ''}")
    else:
        lines.append(f"- {spher.get('note', '')}")
    lines.append("")
    lines.append("## 简单效应与核心解释\n")
    for note in res["simple_effects"].get("notes", []):
        lines.append(f"- {note}")
    lines.append("")
    if e["interaction_significant"]:
        wt = res["simple_effects"].get("within_by_group") or []
        if wt:
            lines.append("### 各组的被试内简单效应（配对比较，族内 Holm 校正）\n")
            lines.append(_md_table(["组别", "对比", "M差", "t", "df", "p_raw", "p_adj(Holm)", "d_z", "显著"], [[t["group"], f"{t['a']} vs {t['b']}", f3(t["mean_diff"]), f3(t["t"]), t["df"], f3(t["p_raw"]), f3(t["p_adj"]), f3(t["cohen_dz"]), "是" if t["significant"] else "否"] for t in wt]))
            lines.append("")
        bt = res["simple_effects"].get("between_by_level") or []
        if bt:
            lines.append("### 各被试内水平上的组间简单效应（族内 Holm 校正）\n")
            rows = []
            for t in bt:
                grp = "；".join(f"{g['level']} M={f3(g['mean'])}, SD={f3(g['sd'])}, n={g['n']}" for g in t.get("groups", []))
                if t["test"] == "t":
                    stat = f"t({f1(t['df'], 2)}) = {f3(t['t'])}，d = {f3(t.get('cohen_d'))}" + ("（Welch）" if t.get("welch") else "")
                else:
                    stat = f"F({t['df1']}, {t['df2']}) = {f3(t['F'])}，η²p = {f3(t.get('eta_p'))}"
                rows.append([t["within_level"], grp, stat, f3(t["p_raw"]), f3(t.get("p_adj")), "是" if t.get("significant") else "否"])
                if t["test"] == "F" and t.get("pairwise"):
                    for p in t["pairwise"]:
                        rows.append([t["within_level"] + "（成对）", f"{p['a']} vs {p['b']}", f"均值差 {f3(p['diff'])}，Holm p = {f3(p['p_adj'])}", f3(p["p_raw"]), f3(p["p_adj"]), "是" if p["significant"] else "否"])
            lines.append(_md_table(["被试内水平", "各组 M(SD), n", "检验", "p_raw", "p_adj(Holm)", "显著"], rows))
            lines.append("")
    lines.append("## 各单元格均值与标准差\n")
    lines.append(_md_table(["组间", "被试内水平", "n", "M", "SD"], [[d["between"], d["within"], d["n"], f3(d["mean"]), f3(d["sd"])] for d in res["descriptives"]]))
    lines.append("")
    if res.get("warnings"):
        lines.append("## 警告\n")
        for w in res["warnings"]:
            lines.append(f"- {w}")
        lines.append("")
    lines.append("## 说明与边界\n")
    for n in res.get("notes", []):
        lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
# 十、CLI
# ═══════════════════════════════════════════════════════════════════════════
def _write_limited_outputs(result, md_text, output_dir, stem):
    if not output_dir:
        return None
    d = Path(output_dir)
    if not d.is_absolute():
        d = Path.cwd() / d
    d.mkdir(parents=True, exist_ok=True)
    jp = d / f"{stem}_results.json"
    mp = d / f"{stem}_report.md"
    jp.write_text(json.dumps(_sanitize(result), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    mp.write_text(md_text, encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp)}


def build_parser():
    parser = argparse.ArgumentParser(
        prog="exp_analysis.py",
        description="实验数据分析 v2：信度 / 操纵检验 / 被试间 ANOVA 决策树与简单效应 / 中介与有调节的中介 / 交互图 / ICC / 重复测量 / 混合 ANOVA。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 exp_analysis.py config.json                          # 类型1 完整分析（输出 JSON + Markdown + 交互图）\n"
            "  python3 exp_analysis.py config.json --check-only             # 只校验配置与变量列\n"
            "  python3 exp_analysis.py --icc data.csv --group class --dv Y  # 嵌套设计 ICC(1) 诊断\n"
            "  python3 exp_analysis.py --rm-anova data.csv --subject id --within time --dv Y\n"
            "  python3 exp_analysis.py --mixed-anova data.csv --subject id --within time --between group --dv Y\n"
            "  python3 exp_analysis.py --rm-anova data.csv --subject id --within time --dv Y --output-dir out\n"
            "  python3 exp_analysis.py config.json --output-dir out   # 类型1：覆盖配置的 output_dir\n"
            "\n"
            "输入数据：CSV / TSV / XLSX（不再支持 .sav，请先导出为 CSV/XLSX）。\n"
            "配置字段与语义见 references/config-guide.md；示例见 assets/sample/。\n"
            "退出码：0 成功；1 配置/输入错误；2 数据格式或依赖错误；3 统计执行错误。\n"
        ),
    )
    parser.add_argument("config", nargs="?", help="JSON 配置文件路径（类型1 主流程）")
    parser.add_argument("--check-only", action="store_true", help="只校验配置与数据列，不执行分析")
    parser.add_argument("--icc", metavar="DATA_FILE", help="ICC 模式：数据文件（CSV/TSV/XLSX）")
    parser.add_argument("--group", metavar="COL", help="ICC 模式：分组/聚类列名")
    parser.add_argument("--dv", metavar="COL", help="ICC / 重复测量 / 混合模式：因变量列名")
    parser.add_argument("--rm-anova", metavar="DATA_FILE", help="重复测量 ANOVA（单因素被试内，长格式）的数据文件")
    parser.add_argument("--mixed-anova", metavar="DATA_FILE", help="混合 ANOVA（单组间 × 单被试内，长格式）的数据文件")
    parser.add_argument("--subject", metavar="COL", help="重复测量/混合 ANOVA：被试 ID 列")
    parser.add_argument("--within", metavar="COL", help="重复测量/混合 ANOVA：被试内因素列")
    parser.add_argument("--between", metavar="COL", help="混合 ANOVA：组间因素列")
    parser.add_argument("--output-dir", metavar="DIR", help="可选：把 JSON 与 Markdown 报告写入该目录；类型1 模式下覆盖配置里的 output_dir，ICC/RM/混合模式写入各自结果文件")
    parser.add_argument("--no-plot", action="store_true", help="类型1 模式：不生成交互图")
    parser.add_argument("--plot-lang", default="auto", choices=["auto", "zh", "en"], help="交互图标签语言（auto：有中文字体用中文，否则 ASCII）")
    parser.add_argument("--version", action="version", version=f"exp_analysis.py {SCRIPT_VERSION}")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    def fail(exc):
        code = EXIT_STATS_ERROR
        if isinstance(exc, ConfigError):
            code = EXIT_CONFIG_ERROR
        elif isinstance(exc, DataFormatError):
            code = EXIT_DATA_FORMAT
        print(f"[exp_analysis] 错误: {exc}", file=sys.stderr)
        return code

    try:
        if args.icc:
            if not args.group or not args.dv:
                print("[exp_analysis] 错误: --icc 模式需要 --group 与 --dv。示例: exp_analysis.py --icc data.csv --group class --dv Y", file=sys.stderr)
                return EXIT_CONFIG_ERROR
            res = compute_icc(args.icc, args.group, args.dv)
            md = render_icc_md(res)
            files = _write_limited_outputs(res, md, args.output_dir, "icc")
            print(md)
            if files:
                print(f"\n结果已写入: {files['json']}；{files['markdown']}")
            return EXIT_OK
        if args.rm_anova:
            if not args.subject or not args.within or not args.dv:
                print("[exp_analysis] 错误: --rm-anova 模式需要 --subject、--within、--dv。", file=sys.stderr)
                return EXIT_CONFIG_ERROR
            res = repeated_measures_anova(args.rm_anova, args.subject, args.within, args.dv)
            md = render_rm_md(res)
            files = _write_limited_outputs(res, md, args.output_dir, "rm_anova")
            print(md)
            if files:
                print(f"\n结果已写入: {files['json']}；{files['markdown']}")
            return EXIT_OK
        if args.mixed_anova:
            if not args.subject or not args.within or not args.between or not args.dv:
                print("[exp_analysis] 错误: --mixed-anova 模式需要 --subject、--within、--between、--dv。", file=sys.stderr)
                return EXIT_CONFIG_ERROR
            res = mixed_anova(args.mixed_anova, args.subject, args.within, args.between, args.dv)
            md = render_mixed_md(res)
            files = _write_limited_outputs(res, md, args.output_dir, "mixed_anova")
            print(md)
            if files:
                print(f"\n结果已写入: {files['json']}；{files['markdown']}")
            return EXIT_OK
        if not args.config:
            parser.print_help()
            return EXIT_CONFIG_ERROR
        cfg_path = Path(args.config)
        if not cfg_path.is_file():
            print(f"[exp_analysis] 错误: 配置文件不存在: {args.config}", file=sys.stderr)
            return EXIT_CONFIG_ERROR
        try:
            config = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            print(f"[exp_analysis] 错误: 配置文件 JSON 解析失败: {exc}", file=sys.stderr)
            return EXIT_CONFIG_ERROR
        errors = validate_config(config)
        if errors:
            print("[exp_analysis] 配置校验失败:\n  - " + "\n  - ".join(errors), file=sys.stderr)
            return EXIT_CONFIG_ERROR
        if args.check_only:
            rows, factors_meta, rel, warnings, data_path, cols = prepare_data(config, config_path=str(cfg_path))
            summary = {"status": "ok", "mode": "check-only", "data_file": _display_path(data_path), "n_rows": len(rows), "n_columns": len(cols), "factors": {f: {"levels": m["levels"], "level_labels": m["level_labels"], "n_levels": len(m["levels"])} for f, m in factors_meta.items()}, "dvs": list(config["dvs"].keys()), "scales": list((config.get("scales") or {}).keys()), "manipulation_checks": len(config.get("manipulation_checks") or []), "mediation": bool(config.get("mediation")), "warnings": warnings, "note": "仅校验配置与变量列/编码；未执行任何统计检验。"}
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return EXIT_OK
        out = run_analysis(config, config_path=str(cfg_path), plot_lang=args.plot_lang, no_plot=args.no_plot, output_dir=args.output_dir)
        res = out["results"]
        summary = {
            "status": "ok", "mode": "analysis", "output_dir": out["paths"]["output_dir"], "report": out["paths"]["markdown"], "results": out["paths"]["json"], "plot": out["paths"]["plot"],
            "n_rows": res["meta"]["n_rows"], "dvs": {dv: ("error: " + r["error"] if "error" in r else {"n": r["n"], "decision": r["decision"].get("mode"), "cells": len(r["cells"])}) for dv, r in res["anova"].items()},
            "reliability": {k: v.get("alpha") for k, v in (res.get("reliability") or {}).items()},
            "manipulation_checks_passed": [bool(m.get("passed")) for m in res.get("manipulation_checks", []) if "error" not in m],
            "mediation": ("executed" if res.get("mediation") and not res["mediation"].get("error") else ("failed: " + res["mediation"]["error"] if res.get("mediation") and res["mediation"].get("error") else "not_configured")),
            "warnings": res.get("warnings", []),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return EXIT_OK
    except (ConfigError, DataFormatError, StatsError) as exc:
        return fail(exc)
    except Exception as exc:
        print(f"[exp_analysis] 未预期错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        if os.environ.get("EXP_ANALYSIS_DEBUG"):
            traceback.print_exc()
        return EXIT_STATS_ERROR


if __name__ == "__main__":
    sys.exit(main())

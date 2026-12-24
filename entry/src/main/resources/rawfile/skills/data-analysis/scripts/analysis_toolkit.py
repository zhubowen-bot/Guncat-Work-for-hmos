#!/usr/bin/env python3
"""data-analysis 配套计算工具（纯标准库，无 pandas/scipy 依赖）。

用途：提供漏斗、实验设计与多重比较的确定性计算，避免手推分母/单双尾/方差出错。
导入后也可直接调用同名函数（均返回 dict）。

子命令（运行 --help 查看各参数）：
  funnel            漏斗逐步/累计转化率、流失量、最大流失步
  ab_rate           独立两组两比例 z 检验（可选 SRM）
  ab_paired_binary  成对二元结果：精确 McNemar + 配对单位 Bootstrap 区间
  ab_mean           两均值 Welch z 近似检验
  srm               已知随机分流比时的样本比例失衡检查
  mde               当前样本量可检测的最小相对效应
  p_adjust          多重比较校正（holm / bonferroni）

示例：
  python3 analysis_toolkit.py funnel 曝光=10000 点击=3200 加购=890 下单=210
  python3 analysis_toolkit.py ab_rate --nA 1000 --xA 120 --nB 1000 --xB 135 --ratio 1:1
  python3 analysis_toolkit.py ab_paired_binary --both_correct 100 --treatment_only 20 --control_only 15 --both_wrong 10
  python3 analysis_toolkit.py p_adjust --pvalues 0.012,0.034,0.2 --method holm
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys

__all__ = [
    "funnel", "ab_rate", "ab_paired_binary", "ab_mean", "srm", "mde", "p_adjust",
]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

def _binomial(rng, n: int, p: float) -> int:
    """从二项分布 Binomial(n, p) 抽样；优先用 3.12+ 的 binomialvariate。"""
    if n <= 0 or p <= 0:
        return 0
    if p >= 1:
        return n
    method = getattr(rng, "binomialvariate", None)
    if method is not None:
        return int(method(n, p))
    return sum(1 for _ in range(n) if rng.random() < p)


def _format_p(value: float) -> float:
    """小 p 值保留有效数字（避免四舍五入成 0.0 被误读为精确为 0）。"""
    if value <= 0:
        return 0.0
    if value < 1e-6:
        return float(f"{value:.3e}")
    return round(value, 6)


def _norm_cdf(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _chi2_1df_p(x: float) -> float:
    """自由度 1 的卡方分布右尾 p 值。"""
    return math.erfc(math.sqrt(x / 2))


def _quantile(sorted_values, q: float) -> float:
    pos = (len(sorted_values) - 1) * q
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    if lo == hi:
        return sorted_values[lo]
    weight = pos - lo
    return sorted_values[lo] * (1 - weight) + sorted_values[hi] * weight


def _exact_binomial_two_sided(k: int, n: int) -> float:
    """H0: p=0.5 的双侧精确二项检验（与 scipy binomtest 定义一致）。"""
    if n == 0:
        return 1.0
    observed = math.comb(n, k) * 0.5 ** n
    return min(1.0, sum(
        math.comb(n, i) * 0.5 ** n
        for i in range(n + 1)
        if math.comb(n, i) * 0.5 ** n <= observed + 1e-15
    ))


def funnel(**steps):
    """漏斗：按传入顺序算逐步/累计转化率、流失量、占总流失比。

    输入: 步骤名=人数（保持顺序）。每一步人数必须非负，且不能大于上一步
    （漏斗步骤不允许回流；若数据确有增长，请改用环比表而不是漏斗）。
    """
    names = list(steps.keys())
    if len(names) < 2:
        raise ValueError("漏斗至少需要 2 个步骤，例如 曝光=10000 点击=3200")
    counts = []
    for name in names:
        try:
            value = float(steps[name])
        except (TypeError, ValueError):
            raise ValueError(f"步骤 {name!r} 的人数不是数字: {steps[name]!r}")
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"步骤 {name!r} 的人数必须是非负有限数")
        if counts and value > counts[-1]:
            raise ValueError(
                f"步骤 {name!r}={value:g} 大于上一步 {names[len(counts)-1]!r}={counts[-1]:g}；"
                "漏斗人数应逐步不增，确认是否步骤顺序错误或口径不同"
            )
        counts.append(value)
    if counts[0] <= 0:
        raise ValueError("漏斗首步人数必须大于 0（否则累计转化率无分母）")
    total_loss = counts[0] - counts[-1]
    rows = []
    for i, (n, c) in enumerate(zip(names, counts)):
        row = {
            "step": n,
            "count": int(round(c)),
            "step_conv": None if i == 0 else round(c / counts[i - 1], 4) if counts[i - 1] else None,
            "cum_conv": round(c / counts[0], 4),
            "loss": None if i == 0 else int(round(counts[i - 1] - c)),
            "loss_share": None if i == 0 or total_loss <= 0 else round((counts[i - 1] - c) / total_loss, 4),
        }
        rows.append(row)
    step_rows = [r for r in rows if r["step_conv"] is not None]
    loss_rows = [r for r in rows if r["loss"] is not None]
    worst_rate = min(step_rows, key=lambda r: r["step_conv"]) if step_rows else None
    worst_loss = max(loss_rows, key=lambda r: r["loss"]) if loss_rows else None
    return {
        "rows": rows,
        "overall_conv": round(counts[-1] / counts[0], 4),
        "worst_step_by_rate": worst_rate["step"] if worst_rate else None,
        "worst_step_by_loss": worst_loss["step"] if worst_loss else None,
        "note": "转化率最低的步和绝对流失最大的步可能不同，两个都要报；优化优先级 = 流失量 × 可改善空间",
    }


def _positive_int(value, name):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} 必须是数字: {value!r}")
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} 必须是非负有限数: {value!r}")
    return number


def srm(nA, nB, ratio="1:1"):
    """已知预期随机分流比例时的 Sample Ratio Mismatch 检查。"""
    nA, nB = _positive_int(nA, "nA"), _positive_int(nB, "nB")
    if nA + nB <= 0:
        raise ValueError("nA + nB 必须大于 0")
    try:
        a, b = (float(x) for x in str(ratio).split(":"))
    except ValueError:
        raise ValueError(f"ratio 必须形如 1:1 或 2:1: {ratio!r}")
    if a <= 0 or b <= 0:
        raise ValueError("ratio 的两部分必须大于 0")
    tot = nA + nB
    eA, eB = tot * a / (a + b), tot * b / (a + b)
    chi2 = (nA - eA) ** 2 / eA + (nB - eB) ** 2 / eB
    p = _chi2_1df_p(chi2)
    violation = p < 0.001
    return {
        "chi2": round(chi2, 3),
        "p": round(p, 6),
        "srm_violation": violation,
        "verdict": "分流比例明显偏离预期，先查分流与数据链路，不要直接解读效果" if violation
        else "未发现明显分流比例异常",
        "note": "SRM 仅适用于存在预期随机分流比例的独立分流设计；成对设计不适用",
    }


def ab_rate(nA, xA, nB, xB, ratio=None):
    """独立两组的两比例 z 检验（B 相对 A）；提供 ratio 时才计算 SRM。"""
    nA, xA, nB, xB = (
        _positive_int(nA, "nA"), _positive_int(xA, "xA"),
        _positive_int(nB, "nB"), _positive_int(xB, "xB"),
    )
    if nA <= 0 or nB <= 0:
        raise ValueError("nA 与 nB 必须大于 0")
    if xA > nA or xB > nB:
        raise ValueError("事件数 xA/xB 不能大于各自样本量 nA/nB")
    s = srm(nA, nB, ratio) if ratio not in (None, "", "none", "None") else None
    pA, pB = xA / nA, xB / nB
    pool = (xA + xB) / (nA + nB)
    se = math.sqrt(pool * (1 - pool) * (1 / nA + 1 / nB))
    z = (pB - pA) / se if se else 0.0
    p_two = 2 * (1 - _norm_cdf(abs(z)))
    se_d = math.sqrt(pA * (1 - pA) / nA + pB * (1 - pB) / nB)
    lo, hi = (pB - pA) - 1.96 * se_d, (pB - pA) + 1.96 * se_d
    return {
        "rate_A": round(pA, 5),
        "rate_B": round(pB, 5),
        "abs_diff": round(pB - pA, 5),
        "rel_lift": round((pB - pA) / pA, 4) if pA else None,
        "ci95_abs": [round(lo, 5), round(hi, 5)],
        "z": round(z, 3),
        "p": _format_p(p_two),
        "significant": p_two < 0.05 and not (lo <= 0 <= hi),
        "srm": s,
        "note": "仅用于独立两组；显著性需结合效应大小、区间和决策成本解释；多个检验须再运行 p_adjust",
    }


def ab_paired_binary(
    both_correct,
    treatment_only,
    control_only,
    both_wrong,
    bootstrap=10000,
    seed=42,
    alpha=0.05,
):
    """成对二元结果：精确 McNemar + 按配对单位 Bootstrap 差值区间。

    四格计数之和即有效配对数。Bootstrap 以配对单位为重抽样单位，
    通过二项分布分层抽样等价实现（与逐对 rng.choice 同分布，复杂度 O(bootstrap)）。
    """
    raw = {
        "both_correct": both_correct, "treatment_only": treatment_only,
        "control_only": control_only, "both_wrong": both_wrong,
    }
    counts = []
    for key, value in raw.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{key} 必须是整数: {value!r}")
        if not math.isfinite(number) or number != int(number) or number < 0:
            raise ValueError(f"{key} 必须是非负整数: {value!r}")
        counts.append(int(number))
    try:
        bootstrap = int(float(bootstrap))
        seed = int(float(seed))
        alpha = float(alpha)
    except (TypeError, ValueError):
        raise ValueError("bootstrap/seed/alpha 必须是数字")
    if sum(counts) == 0:
        raise ValueError("四格表计数总数必须大于 0")
    if bootstrap < 1000:
        raise ValueError("bootstrap 次数至少为 1000")
    if not (0 < alpha < 1):
        raise ValueError("alpha 必须在 (0, 1) 之间")
    both_correct, treatment_only, control_only, both_wrong = counts
    total = sum(counts)
    discordant = treatment_only + control_only
    treatment_rate = (both_correct + treatment_only) / total
    control_rate = (both_correct + control_only) / total
    diff = treatment_rate - control_rate
    p_exact = _exact_binomial_two_sided(min(treatment_only, control_only), discordant)

    p_treat = treatment_only / total
    p_ctrl = control_only / total
    rng = random.Random(seed)
    bootstrap_diffs = []
    for _ in range(bootstrap):
        t = _binomial(rng, total, p_treat)
        remaining = total - t
        p_ctrl_cond = p_ctrl / (1 - p_treat) if p_treat < 1 else 0.0
        c = _binomial(rng, remaining, p_ctrl_cond) if remaining else 0
        bootstrap_diffs.append((t - c) / total)
    bootstrap_diffs.sort()
    lo_q, hi_q = alpha / 2, 1 - alpha / 2
    return {
        "pairs": total,
        "four_cell_counts": {
            "both_correct": both_correct,
            "treatment_only": treatment_only,
            "control_only": control_only,
            "both_wrong": both_wrong,
        },
        "treatment_rate": round(treatment_rate, 5),
        "control_rate": round(control_rate, 5),
        "abs_diff": round(diff, 5),
        "rel_lift": round(diff / control_rate, 4) if control_rate else None,
        "discordant_pairs": discordant,
        "mcnemar_exact_two_sided_p": _format_p(p_exact),
        "ci_abs_paired_bootstrap": [
            round(_quantile(bootstrap_diffs, lo_q), 5),
            round(_quantile(bootstrap_diffs, hi_q), 5),
        ],
        "alpha": alpha,
        "bootstrap_repetitions": bootstrap,
        "bootstrap_seed": seed,
        "test_method": "exact_two_sided_mcnemar",
        "interval_method": "paired_unit_bootstrap_percentile",
        "raw_significant": p_exact < alpha,
        "note": "成对设计专用；不使用独立两比例检验或 SRM；同一决策族有多个检验时须把原始 p 值传给 p_adjust，最终结论用校正后 p 值",
    }


def p_adjust(pvalues, method="holm", alpha=0.05):
    """多重比较校正；pvalues 使用逗号分隔，或直接传列表。"""
    if isinstance(pvalues, str):
        raw = [float(item.strip()) for item in pvalues.split(",") if item.strip()]
    else:
        try:
            raw = [float(item) for item in pvalues]
        except TypeError:
            raise ValueError("pvalues 必须是逗号分隔字符串或数值列表")
    if not raw or any((not math.isfinite(value)) or value < 0 or value > 1 for value in raw):
        raise ValueError("pvalues 必须是 0 到 1 之间、以逗号分隔的数值")
    try:
        alpha = float(alpha)
    except (TypeError, ValueError):
        raise ValueError("alpha 必须是数字")
    if not (0 < alpha < 1):
        raise ValueError("alpha 必须在 (0, 1) 之间")
    method = str(method).lower()
    size = len(raw)
    if method == "bonferroni":
        adjusted = [min(1.0, value * size) for value in raw]
    elif method == "holm":
        order = sorted(range(size), key=raw.__getitem__)
        running = 0.0
        adjusted = [0.0] * size
        for rank, index in enumerate(order):
            candidate = min(1.0, raw[index] * (size - rank))
            running = max(running, candidate)
            adjusted[index] = running
    else:
        raise ValueError("method 仅支持 holm 或 bonferroni")
    return {
        "raw_pvalues": raw,
        "adjusted_pvalues": [round(value, 8) for value in adjusted],
        "reject_adjusted": [value < alpha for value in adjusted],
        "family_size": size,
        "method": method,
        "alpha": alpha,
        "note": "Holm 控制族错误率；族（同一决策包含哪些检验）须在分析前定义",
    }


def ab_mean(nA, meanA, stdA, nB, meanB, stdB):
    """两均值 Welch 检验（大样本正态近似）。重尾指标（收入）建议另做截尾均值对照。"""
    nA, meanA, stdA = float(nA), float(meanA), float(stdA)
    nB, meanB, stdB = float(nB), float(meanB), float(stdB)
    if nA <= 0 or nB <= 0:
        raise ValueError("nA 与 nB 必须大于 0")
    if stdA < 0 or stdB < 0:
        raise ValueError("标准差不能为负")
    if any(not math.isfinite(v) for v in (nA, nB, meanA, meanB, stdA, stdB)):
        raise ValueError("输入必须是有限数")
    se = math.sqrt(stdA ** 2 / nA + stdB ** 2 / nB)
    z = (meanB - meanA) / se if se else 0.0
    p_two = 2 * (1 - _norm_cdf(abs(z)))
    lo, hi = (meanB - meanA) - 1.96 * se, (meanB - meanA) + 1.96 * se
    return {
        "diff": round(meanB - meanA, 5),
        "rel_lift": round((meanB - meanA) / meanA, 4) if meanA else None,
        "ci95": [round(lo, 5), round(hi, 5)],
        "z": round(z, 3),
        "p": round(p_two, 5),
        "significant": p_two < 0.05 and not (lo <= 0 <= hi),
        "note": "大样本近似；小样本/重尾/聚类设计需换方法或补充稳健性分析",
    }


def mde(n, base, power=0.8, alpha=0.05):
    """当前每组样本量 n 下能检测到的最小相对效应（默认 80% 功效，双尾 5%）。
    不显著时用它回答“能排除多大的效应”。"""
    n, base = float(n), float(base)
    if n <= 0:
        raise ValueError("n 必须大于 0")
    if not (0 < base < 1):
        raise ValueError("base（基线比例）必须在 (0, 1) 之间")
    power = float(power)
    z_b = {0.8: 0.8416, 0.9: 1.2816}.get(power, 0.8416)
    se = math.sqrt(2 * base * (1 - base) / n)
    abs_mde = (1.96 + z_b) * se
    return {
        "abs_mde": round(abs_mde, 5),
        "rel_mde": round(abs_mde / base, 4),
        "power": power,
        "note": f"独立两组近似：当前样本量下，小于 {round(abs_mde / base * 100, 1)}% 的相对变化检测不出来；不显著不等于无效果",
    }


def _parse_kv(items):
    result = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"参数必须形如 名称=数值: {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"参数名不能为空: {item!r}")
        if key in result:
            raise ValueError(f"步骤名重复: {key!r}")
        result[key] = value.strip()
    return result


def build_parser():
    parser = argparse.ArgumentParser(
        prog="analysis_toolkit.py",
        description="漏斗与实验设计的确定性计算工具（纯标准库，输出 JSON）。",
        epilog="所有子命令都有独立参数；例如 python3 analysis_toolkit.py ab_rate --help",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("funnel", help="漏斗转化率、流失量与瓶颈步骤")
    p.add_argument("steps", nargs="+", metavar="步骤=人数", help="按顺序给出每一步人数，如 曝光=10000 点击=3200")

    p = sub.add_parser("ab_rate", help="独立两组两比例 z 检验（可选 SRM）")
    p.add_argument("--nA", required=True, help="A 组样本量")
    p.add_argument("--xA", required=True, help="A 组事件数")
    p.add_argument("--nB", required=True, help="B 组样本量")
    p.add_argument("--xB", required=True, help="B 组事件数")
    p.add_argument("--ratio", default=None, help="预期分流比，如 1:1；仅在独立随机分流时提供")

    p = sub.add_parser("ab_paired_binary", help="成对二元：精确 McNemar + 配对 Bootstrap 区间")
    p.add_argument("--both_correct", required=True)
    p.add_argument("--treatment_only", required=True, help="仅处理组正确/成功")
    p.add_argument("--control_only", required=True, help="仅对照组正确/成功")
    p.add_argument("--both_wrong", required=True)
    p.add_argument("--bootstrap", type=int, default=10000)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--alpha", type=float, default=0.05)

    p = sub.add_parser("ab_mean", help="两均值 Welch z 近似检验")
    p.add_argument("--nA", required=True)
    p.add_argument("--meanA", required=True)
    p.add_argument("--stdA", required=True)
    p.add_argument("--nB", required=True)
    p.add_argument("--meanB", required=True)
    p.add_argument("--stdB", required=True)

    p = sub.add_parser("srm", help="样本比例失衡检查（仅独立随机分流）")
    p.add_argument("--nA", required=True)
    p.add_argument("--nB", required=True)
    p.add_argument("--ratio", default="1:1")

    p = sub.add_parser("mde", help="当前样本量可检测的最小相对效应")
    p.add_argument("--n", required=True, help="每组样本量")
    p.add_argument("--base", required=True, help="基线比例，如 0.10")
    p.add_argument("--power", type=float, default=0.8)

    p = sub.add_parser("p_adjust", help="多重比较校正（holm / bonferroni）")
    p.add_argument("--pvalues", required=True, help="逗号分隔的原始 p 值，如 0.012,0.034")
    p.add_argument("--method", choices=("holm", "bonferroni"), default="holm")
    p.add_argument("--alpha", type=float, default=0.05)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "funnel":
            result = funnel(**_parse_kv(args.steps))
        elif args.command == "ab_rate":
            result = ab_rate(args.nA, args.xA, args.nB, args.xB, args.ratio)
        elif args.command == "ab_paired_binary":
            result = ab_paired_binary(
                args.both_correct, args.treatment_only, args.control_only, args.both_wrong,
                bootstrap=args.bootstrap, seed=args.seed, alpha=args.alpha,
            )
        elif args.command == "ab_mean":
            result = ab_mean(args.nA, args.meanA, args.stdA, args.nB, args.meanB, args.stdB)
        elif args.command == "srm":
            result = srm(args.nA, args.nB, args.ratio)
        elif args.command == "mde":
            result = mde(args.n, args.base, args.power)
        else:
            result = p_adjust(args.pvalues, args.method, args.alpha)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

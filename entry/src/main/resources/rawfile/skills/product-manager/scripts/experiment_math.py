#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产品实验测算 CLI：两独立比例实验的样本量估算与显著性检验（仅标准库）。

子命令：
  sample-size  给定基线、MDE、alpha、power、分流比例、检验方向，复算所需样本量。
  analyze      给定对照组/处理组的转化数与样本量，做两比例 z 检验并给出置信区间与 Fisher 精确检验参考值。

设计原则：所有统计参数必须显式提供，脚本不补默认值；输出为 JSON，可写文件或打印到 stdout。
仅做统计计算，不判断业务假设是否合理，也不替代实验设计。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

ZERO_VARIANCE_TOL = 1e-15
FISHER_MAX_MIN_GROUP = 500


class InputError(ValueError):
    """输入参数不合法，向用户输出可读错误。"""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def _finite(value: float, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise InputError(f"{name} 必须是有限数字")
    return float(value)


def _open_unit(value: float, name: str) -> float:
    value = _finite(value, name)
    if not 0.0 < value < 1.0:
        raise InputError(f"{name} 必须在 0 到 1 之间（不含端点），当前为 {value}")
    return value


def _emit(payload: dict, output: Path | None, force: bool) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output is None:
        sys.stdout.write(text)
        return
    if output.exists() and not force:
        raise InputError(f"输出文件已存在：{output}；如需覆盖请显式提供 --force")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# sample-size
# ---------------------------------------------------------------------------

def sample_size(args: argparse.Namespace) -> dict:
    if args.direction is None:
        raise InputError("sample-size 必须显式提供 --direction increase 或 --direction decrease")
    p1 = _open_unit(args.baseline, "baseline")
    alpha = _open_unit(args.alpha, "alpha")
    power = _open_unit(args.power, "power")
    treatment_share = _open_unit(args.allocation, "allocation")
    mde = _finite(args.mde, "mde")
    if mde <= 0:
        raise InputError("mde 必须是大于 0 的绝对比例差，例如 0.01 表示提升 1 个百分点")
    p2 = p1 + mde if args.direction == "increase" else p1 - mde
    if not 0.0 < p2 < 1.0:
        raise InputError(
            f"baseline ± mde 得到处理组比例 {p2:.6g}，超出 (0, 1)；请检查 baseline、mde 与 direction"
        )

    ratio = treatment_share / (1.0 - treatment_share)
    pooled = (p1 + ratio * p2) / (1.0 + ratio)
    alpha_tail = alpha / 2.0 if args.sides == "two" else alpha
    normal = NormalDist()
    z_alpha = normal.inv_cdf(1.0 - alpha_tail)
    z_power = normal.inv_cdf(power)
    null_variance_factor = pooled * (1.0 - pooled) * (1.0 + 1.0 / ratio)
    alt_variance_factor = p1 * (1.0 - p1) + p2 * (1.0 - p2) / ratio
    control_n_raw = (
        (z_alpha * math.sqrt(null_variance_factor) + z_power * math.sqrt(alt_variance_factor)) ** 2
    ) / (p2 - p1) ** 2
    control_n = math.ceil(control_n_raw)
    treatment_n = math.ceil(control_n * ratio)
    total_n = control_n + treatment_n

    warnings: list[str] = []
    if min(p1, p2, 1.0 - p1, 1.0 - p2) < 0.05:
        warnings.append("基线或 MDE 后的比例接近 0 或 1，正态近似样本量可能不准确，建议同时用精确方法或模拟校核。")
    if power < 0.8:
        warnings.append(f"power={power} 低于常用的 0.80，样本量对偶然波动更敏感；请确认这是有意的设计选择。")
    if alpha > 0.1:
        warnings.append(f"alpha={alpha} 高于常用的 0.05，假阳性风险较高；请确认这是有意的设计选择。")

    result: dict[str, object] = {
        "command": "sample-size",
        "method": "two_independent_proportions_normal_approximation",
        "baseline": p1,
        "treatment_rate_at_mde": round(p2, 10),
        "absolute_mde": mde,
        "alpha": alpha,
        "power": power,
        "sides": args.sides,
        "direction": args.direction,
        "treatment_allocation": treatment_share,
        "control_sample": control_n,
        "treatment_sample": treatment_n,
        "total_sample": total_n,
        "minimum_collection_days_from_traffic_only": None,
        "warnings": warnings,
        "note": "统计近似值（正态近似），不包含流量波动、污染、聚类、序贯检验、多重比较或损耗修正；样本量不等于实验周期，还需另判完整周期、周内效应与数据延迟。",
    }
    if args.daily_eligible_traffic is not None:
        traffic = _finite(args.daily_eligible_traffic, "daily-eligible-traffic")
        if traffic <= 0:
            raise InputError("daily-eligible-traffic 必须大于 0")
        result["minimum_collection_days_from_traffic_only"] = math.ceil(total_n / traffic)
        result["traffic_note"] = "最少收集天数仅按总样本量 ÷ 每日合格流量估算，不替代完整周期、周内效应、新旧用户结构与数据延迟判断。"
    return result


# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------

def _validate_group(name: str, conversions: int, n: int) -> None:
    if not isinstance(conversions, int) or isinstance(conversions, bool) or conversions < 0:
        raise InputError(f"{name} 转化数必须是非负整数")
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        raise InputError(f"{name} 样本量必须是正整数")
    if conversions > n:
        raise InputError(f"{name} 转化数（{conversions}）不能大于样本量（{n}）")


def _fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float | None:
    """Fisher 精确检验双侧 p 值：固定边际下，累加概率不大于观测表的表。

    a/b 为对照组转化/未转化，c/d 为处理组转化/未转化。使用整数组合数比较，避免浮点误差。
    """
    n1 = a + b
    n2 = c + d
    c1 = a + c
    c2 = b + d
    n = n1 + n2
    if n1 <= 0 or n2 <= 0 or n <= 0:
        return None
    lo = max(0, c1 - n2)
    hi = min(c1, n1)
    denominator = math.comb(n, n1)

    def numerator(x: int) -> int:
        return math.comb(c1, x) * math.comb(c2, n1 - x)

    observed = numerator(a)
    total = 0
    for x in range(lo, hi + 1):
        if numerator(x) <= observed:
            total += numerator(x)
    return min(1.0, total / denominator)


def analyze(args: argparse.Namespace) -> dict:
    _validate_group("control", args.control_conversions, args.control_n)
    _validate_group("treatment", args.treatment_conversions, args.treatment_n)
    alpha = _open_unit(args.alpha, "alpha")
    if args.sides == "one":
        if args.direction is None:
            raise InputError("单侧检验（--sides one）必须显式提供 --direction increase 或 --direction decrease")
    elif args.direction is not None:
        raise InputError("双侧检验（--sides two）不接受 --direction；如需方向性结论请改用 --sides one")

    n1 = args.control_n
    n2 = args.treatment_n
    x1 = args.control_conversions
    x2 = args.treatment_conversions
    p1 = x1 / n1
    p2 = x2 / n2
    diff = p2 - p1
    pooled = (x1 + x2) / (n1 + n2)
    se_pooled = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2))
    if se_pooled <= ZERO_VARIANCE_TOL:
        z_stat = 0.0
        p_value = 1.0
        zero_variance = True
    else:
        z_stat = diff / se_pooled
        zero_variance = False
        if args.sides == "two":
            p_value = math.erfc(abs(z_stat) / math.sqrt(2.0))
        elif args.direction == "increase":
            p_value = 0.5 * math.erfc(z_stat / math.sqrt(2.0))
        else:
            p_value = 0.5 * math.erfc(-z_stat / math.sqrt(2.0))
    p_value = min(1.0, max(0.0, p_value))

    se_unpooled = math.sqrt(p1 * (1.0 - p1) / n1 + p2 * (1.0 - p2) / n2)
    z_critical = NormalDist().inv_cdf(1.0 - alpha / 2.0)
    ci_lower = diff - z_critical * se_unpooled
    ci_upper = diff + z_critical * se_unpooled

    relative_lift = (diff / p1) if p1 > 0 else None
    significant = p_value < alpha

    expected_cells = {
        "control_success": n1 * pooled,
        "control_failure": n1 * (1.0 - pooled),
        "treatment_success": n2 * pooled,
        "treatment_failure": n2 * (1.0 - pooled),
    }
    min_expected = min(expected_cells.values())
    warnings: list[str] = []
    if zero_variance:
        warnings.append("两组都没有转化或全部转化，合并方差为 0，z 检验无法给出有意义的 p 值；结果按无差异处理，请改用精确检验或扩大样本。")
    elif min_expected < 5.0:
        warnings.append(
            f"原假设下的最小期望频数为 {min_expected:.2f}（<5），正态近似可能不准确；请优先参考 Fisher 精确检验 p 值，或扩大样本。"
        )
    if args.sides == "one":
        warnings.append("单侧检验只在预设方向上检验；若实际效应方向与预设相反，即使差异很大也不能据此宣称显著。")
    else:
        warnings.append("双侧检验的 p 值只回答“是否存在差异”，方向需结合绝对提升、置信区间与业务判断。")
    fisher_p = _fisher_exact_two_sided(x1, n1 - x1, x2, n2 - x2) if min(n1, n2) <= FISHER_MAX_MIN_GROUP else None

    side_label = "双侧" if args.sides == "two" else "单侧"
    if zero_variance:
        interpretation = "两组结果完全一致（全为 0 或全为 1），无法检验差异。"
    elif significant:
        direction_text = "处理组高于对照组" if diff > 0 else "处理组低于对照组"
        interpretation = f"在 alpha={alpha} 的{side_label}检验下差异显著（p={p_value:.4g}），{direction_text}；仍需结合置信区间、护栏指标和数据质量判断是否具有业务意义。"
    else:
        interpretation = f"在 alpha={alpha} 的{side_label}检验下差异不显著（p={p_value:.4g}）；不等于证明无效应，需看置信区间是否包含有业务意义的幅度，并避免把不显著当作“没有影响”。"

    result: dict[str, object] = {
        "command": "analyze",
        "method": "two_proportion_z_test",
        "alpha": alpha,
        "sides": args.sides,
        "direction": args.direction,
        "control": {"n": n1, "conversions": x1, "rate": p1},
        "treatment": {"n": n2, "conversions": x2, "rate": p2},
        "absolute_lift": diff,
        "relative_lift": relative_lift,
        "pooled_rate": pooled,
        "z_stat": z_stat,
        "p_value": p_value,
        "confidence_interval": {"level": 1.0 - alpha, "lower": ci_lower, "upper": ci_upper},
        "significant": significant,
        "decision": "significant" if significant else "not_significant",
        "interpretation": interpretation,
        "expected_cell_counts": expected_cells,
        "fisher_exact_p_two_sided": fisher_p,
        "fisher_note": "Fisher 精确检验为双侧 p 值，仅作小样本/稀疏单元格参考，不随 --sides 改变。" if fisher_p is not None else "最小一组样本量超过 500，未计算 Fisher 精确检验。",
        "warnings": warnings,
        "note": "两比例 z 检验假设两组独立、个体独立同分布；未校正多重比较、序贯查看或分层因素。置信区间为两组率差的两侧 (1-alpha) 区间（未合并方差）。p 值与显著性是统计判断，不等于业务收益或因果证明。",
    }
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="experiment_math.py",
        description="产品实验测算：两独立比例实验的样本量与显著性检验（仅标准库，输出 JSON）。",
        epilog="示例：python3 experiment_math.py sample-size --baseline 0.10 --mde 0.01 --alpha 0.05 --power 0.80 --allocation 0.50 --sides two --direction increase",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="{sample-size,analyze}")

    p_size = sub.add_parser(
        "sample-size",
        help="估算两独立比例实验所需样本量",
        description="用正态近似复算两独立比例实验所需样本量。所有统计参数必须显式提供，脚本不补默认值。",
    )
    p_size.add_argument("--baseline", required=True, type=float, help="对照组基线转化率，0 到 1，例如 0.10")
    p_size.add_argument("--mde", required=True, type=float, help="绝对最小可检测效应，例如 0.01 表示 1 个百分点")
    p_size.add_argument("--alpha", required=True, type=float, help="显著性水平，0 到 1，例如 0.05")
    p_size.add_argument("--power", required=True, type=float, help="统计把握度，0 到 1，例如 0.80")
    p_size.add_argument("--allocation", required=True, type=float, help="处理组样本占总样本比例，0 到 1，例如 0.50")
    p_size.add_argument("--sides", required=True, choices=("one", "two"), help="单侧或双侧检验")
    p_size.add_argument("--direction", required=True, choices=("increase", "decrease"), help="预期效应方向；决定 MDE 加在基线之上还是之下")
    p_size.add_argument("--daily-eligible-traffic", type=float, default=None, help="可选：每日可进入实验的合格流量，用于估算最短样本收集天数")
    p_size.add_argument("--output", type=Path, default=None, help="可选：写入 JSON 文件（默认打印到 stdout）")
    p_size.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")

    p_an = sub.add_parser(
        "analyze",
        help="对两组转化结果做显著性检验并给出置信区间",
        description="对对照组与处理组的转化数和样本量做两比例 z 检验，报告绝对/相对提升、p 值、率差置信区间与 Fisher 精确检验参考值。",
    )
    p_an.add_argument("--control-conversions", required=True, type=int, help="对照组转化数（非负整数）")
    p_an.add_argument("--control-n", required=True, type=int, help="对照组样本量（正整数）")
    p_an.add_argument("--treatment-conversions", required=True, type=int, help="处理组转化数（非负整数）")
    p_an.add_argument("--treatment-n", required=True, type=int, help="处理组样本量（正整数）")
    p_an.add_argument("--alpha", required=True, type=float, help="显著性水平，0 到 1，例如 0.05")
    p_an.add_argument("--sides", required=True, choices=("one", "two"), help="单侧或双侧检验")
    p_an.add_argument("--direction", choices=("increase", "decrease"), default=None, help="单侧检验必填：预期效应方向")
    p_an.add_argument("--output", type=Path, default=None, help="可选：写入 JSON 文件（默认打印到 stdout）")
    p_an.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "sample-size":
            result = sample_size(args)
        elif args.command == "analyze":
            result = analyze(args)
        else:  # pragma: no cover - argparse 已限制
            raise InputError(f"未知子命令：{args.command}")
        _emit(result, args.output, args.force)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: 读写文件失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

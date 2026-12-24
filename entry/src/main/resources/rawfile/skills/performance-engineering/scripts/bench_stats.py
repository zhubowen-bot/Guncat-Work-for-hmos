#!/usr/bin/env python3
"""bench_stats.py — 基准样本的描述统计、冷/热拆分与 A/B bootstrap 对比。

只做统计，不运行 benchmark。纯标准库（Python 3.9+），不访问网络；
输入为 JSON 文件（工作区相对路径或只读绝对路径），输出 Markdown 或 JSON。
--output 仅允许写入当前工作区内的相对路径。

输入（--input 单个 JSON）：
  * 裸数组 [1.2, 3.4, ...]                         → 单侧分布统计
  * 单侧对象 {"label": "...", "samples": [...], "warmup": 0} → 单侧分布统计
  * 对比对象 {"metric": "...", "unit": "ms", "direction": "lower",
              "threshold_pct": 5.0, "max_regression_pct": 0.0,
              "baseline": {...}, "candidate": {...}} → 对比 + verdict
或分别提供 --baseline FILE --candidate FILE（各自为数组或单侧对象）。

统计口径：
  * median = 中位数；p95 = R-7 线性插值（位置 (n-1)*0.95，与 numpy 默认一致）；
  * MAD = median(|x - median|)；mad_scaled = 1.4826 * MAD；mad_rel_pct = MAD/median*100；
  * cold = 全部原始样本；warm = 丢弃前 warmup 个样本后的稳态样本（对比用 warm）；
  * 改善 = 候选相对基线的改进量（正=更好）；百分比 = 改善/基线*100（基线>0 时有定义）；
  * 95% 区间 = 对两侧 warm 样本分别有放回重采样，取改善百分比的 2.5%/97.5% 分位
    （百分位 bootstrap，固定 seed 可复现；小样本仅作描述性参考）。

verdict（主指标=中位数）：
  improved            改善区间下界 > threshold_pct 且点估计 > threshold_pct
  regressed           退化区间下界（即 -改善区间上界）> max_regression_pct 且点估计退化超过预算
  inconclusive        区间未越过门槛/预算，或基线中位数<=0 等无法判定
  insufficient_samples 任一侧稳态样本 < 2（bootstrap 不可用）
  point_estimate_only  --bootstrap 0：仅描述统计与点估计，不声称改善/退化

退出码：0 正常；1 仅当 --fail-on-regression 且 verdict=regressed；2 参数/输入/IO 错误。
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

TOOL = "bench_stats.py"
VERSION = "1.0.0"
DIRECTIONS = ("lower", "higher")
DEFAULT_BOOTSTRAP = 2000
DEFAULT_SEED = 0
CONFIDENCE = 0.95
LOW_SAMPLE_THRESHOLD = 5
ROUND_DIGITS = 6


class DataError(ValueError):
    """输入/参数/IO 错误（退出码 2）。"""


# ---------------------------------------------------------------------------
# 统计函数
# ---------------------------------------------------------------------------

def percentile(sorted_values: Sequence[float], q: float) -> float:
    """R-7 线性插值分位数；sorted_values 必须已升序且非空，q∈[0,1]。"""
    if not sorted_values:
        raise ValueError("percentile 需要非空序列")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q 必须在 [0, 1] 内")
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_values[lo])
    frac = pos - lo
    return float(sorted_values[lo]) + (float(sorted_values[hi]) - float(sorted_values[lo])) * frac


def summarize(samples: Sequence[float]) -> dict[str, Any]:
    """单组样本的描述统计。"""
    if not samples:
        raise ValueError("summarize 需要非空样本")
    vals = sorted(float(x) for x in samples)
    n = len(vals)
    med = float(statistics.median(vals))
    abs_dev = [abs(x - med) for x in vals]
    mad = float(statistics.median(abs_dev))
    return {
        "n": n,
        "min": vals[0],
        "max": vals[-1],
        "mean": sum(vals) / n,
        "median": med,
        "p95": percentile(vals, 0.95),
        "mad": mad,
        "mad_scaled": mad * 1.4826,
        "mad_rel_pct": (mad / med * 100.0) if med > 0 else None,
    }


def _compare_values(base_value: float, cand_value: float, sign: float) -> dict[str, Any]:
    improvement = sign * (cand_value - base_value)
    return {
        "baseline": base_value,
        "candidate": cand_value,
        "delta": cand_value - base_value,
        "improvement": improvement,
        "improvement_pct": (improvement / base_value * 100.0) if base_value > 0 else None,
        "ci_pct": None,
    }


def _percentile_interval(values: Sequence[float]) -> Optional[dict[str, Any]]:
    if not values:
        return None
    ordered = sorted(values)
    alpha = (1.0 - CONFIDENCE) / 2.0
    return {
        "lower": percentile(ordered, alpha),
        "upper": percentile(ordered, 1.0 - alpha),
        "level": CONFIDENCE,
        "valid_resamples": len(ordered),
    }


def bootstrap_improvement(
    base_samples: Sequence[float],
    cand_samples: Sequence[float],
    direction: str,
    iterations: int,
    seed: int,
) -> dict[str, Any]:
    """对中位数与 p95 的改善百分比做百分位 bootstrap。

    返回 {"median": interval|None, "p95": interval|None, "resamples": int, "seed": int}。
    不修改输入；固定 seed 时结果完全可复现。
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"未知 direction: {direction!r}")
    if iterations < 1:
        raise ValueError("iterations 必须 >= 1")
    sign = 1.0 if direction == "higher" else -1.0
    rng = random.Random(seed)
    nb = len(base_samples)
    nc = len(cand_samples)
    if nb == 0 or nc == 0:
        raise ValueError("bootstrap 需要两侧非空样本")
    med_pcts: list[float] = []
    p95_pcts: list[float] = []
    for _ in range(iterations):
        b = [float(base_samples[rng.randrange(nb)]) for _ in range(nb)]
        c = [float(cand_samples[rng.randrange(nc)]) for _ in range(nc)]
        bmed = float(statistics.median(b))
        cmed = float(statistics.median(c))
        if bmed > 0:
            med_pcts.append(sign * (cmed - bmed) / bmed * 100.0)
        b95 = percentile(sorted(b), 0.95)
        c95 = percentile(sorted(c), 0.95)
        if b95 > 0:
            p95_pcts.append(sign * (c95 - b95) / b95 * 100.0)
    return {
        "median": _percentile_interval(med_pcts),
        "p95": _percentile_interval(p95_pcts),
        "resamples": iterations,
        "seed": seed,
        "valid_median_resamples": len(med_pcts),
        "valid_p95_resamples": len(p95_pcts),
    }


def analyze_side(label: str, samples: Sequence[float], warmup: int) -> dict[str, Any]:
    """冷（全部样本）/ 热（丢弃前 warmup 个）统计。"""
    vals = [float(x) for x in samples]
    return {
        "label": label,
        "n_total": len(vals),
        "warmup": warmup,
        "n_used": len(vals) - warmup,
        "cold": summarize(vals),
        "warm": summarize(vals[warmup:]),
    }


# ---------------------------------------------------------------------------
# 输入解析与校验
# ---------------------------------------------------------------------------

def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_nonneg_number(value: Any, name: str) -> float:
    if not _is_number(value) or float(value) < 0:
        raise DataError(f"{name} 必须是 >= 0 的有限数字，实际为 {value!r}")
    return float(value)


def _require_nonneg_int(value: Any, name: str) -> int:
    if not _is_int(value) or value < 0:
        raise DataError(f"{name} 必须是 >= 0 的整数，实际为 {value!r}")
    return int(value)


def parse_side(obj: Any, default_label: str, where: str, default_warmup: int) -> dict[str, Any]:
    """解析单侧：裸数组或 {"label","samples","warmup"}。"""
    if isinstance(obj, list):
        label = default_label
        samples_raw = obj
        warmup_raw: Any = default_warmup
    elif isinstance(obj, dict):
        if "samples" not in obj:
            raise DataError(f"{where} 缺少 samples 字段")
        samples_raw = obj["samples"]
        label_raw = obj.get("label", default_label)
        if label_raw is None:
            label_raw = default_label
        if not isinstance(label_raw, str) or not label_raw.strip():
            raise DataError(f"{where}.label 必须是非空字符串")
        label = label_raw.strip()
        warmup_raw = obj["warmup"] if obj.get("warmup") is not None else default_warmup
    else:
        raise DataError(f"{where} 必须是样本数组或含 samples 的对象")
    if not isinstance(samples_raw, list):
        raise DataError(f"{where}.samples 必须是数字数组")
    if not samples_raw:
        raise DataError(f"{where}.samples 为空，至少需要 1 个样本")
    samples: list[float] = []
    for i, raw in enumerate(samples_raw):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise DataError(f"{where}.samples[{i}] 必须是数字，实际为 {type(raw).__name__}: {raw!r}")
        value = float(raw)
        if not math.isfinite(value):
            raise DataError(f"{where}.samples[{i}] 必须是有限数字: {raw!r}")
        if value < 0:
            raise DataError(f"{where}.samples[{i}] 不能为负: {raw!r}")
        samples.append(value)
    warmup = _require_nonneg_int(warmup_raw, f"{where}.warmup")
    if warmup >= len(samples):
        raise DataError(f"{where}.warmup={warmup} 必须小于样本数 {len(samples)}（否则没有稳态样本）")
    return {"label": label, "samples": samples, "warmup": warmup}


def resolve_config(data: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    """CLI 非 None 参数覆盖数据对象字段；缺省值补齐并校验。"""
    metric = args.metric if args.metric is not None else data.get("metric", "metric")
    unit = args.unit if args.unit is not None else data.get("unit", "")
    direction = args.direction if args.direction is not None else data.get("direction", "lower")
    threshold = args.threshold_pct if args.threshold_pct is not None else data.get("threshold_pct", 0.0)
    max_reg = args.max_regression_pct if args.max_regression_pct is not None else data.get("max_regression_pct", 0.0)
    warmup = args.warmup if args.warmup is not None else data.get("warmup", 0)
    bootstrap = args.bootstrap if args.bootstrap is not None else data.get("bootstrap", DEFAULT_BOOTSTRAP)
    seed = args.seed if args.seed is not None else data.get("seed", DEFAULT_SEED)
    if not isinstance(metric, str) or not metric.strip():
        raise DataError("metric 必须是非空字符串")
    if not isinstance(unit, str):
        raise DataError("unit 必须是字符串")
    if direction not in DIRECTIONS:
        raise DataError(f"direction 必须是 {DIRECTIONS} 之一，实际为 {direction!r}")
    return {
        "metric": metric.strip(),
        "unit": unit.strip(),
        "direction": direction,
        "threshold_pct": _require_nonneg_number(threshold, "threshold_pct"),
        "max_regression_pct": _require_nonneg_number(max_reg, "max_regression_pct"),
        "warmup": _require_nonneg_int(warmup, "warmup"),
        "bootstrap": _require_nonneg_int(bootstrap, "bootstrap"),
        "seed": seed if _is_int(seed) else _raise_data("seed 必须是整数"),
    }


def _raise_data(message: str) -> Any:
    raise DataError(message)


# ---------------------------------------------------------------------------
# 报告构建
# ---------------------------------------------------------------------------

def _low_sample_note(side_analysis: dict[str, Any], role: str) -> Optional[str]:
    n_used = side_analysis["n_used"]
    if n_used < LOW_SAMPLE_THRESHOLD:
        return (
            f"{role} 稳态样本 n={n_used} < {LOW_SAMPLE_THRESHOLD}："
            "分位数与 bootstrap 区间不稳定，结论仅作描述性参考。"
        )
    return None


def _warmup_note(base: dict[str, Any], cand: dict[str, Any]) -> Optional[str]:
    if base["warmup"] == 0 and cand["warmup"] == 0:
        return None
    return (
        f"已剔除预热样本（baseline 前 {base['warmup']} 个、candidate 前 {cand['warmup']} 个）；"
        "cold 统计含全部原始样本，对比使用 warm 稳态统计。"
    )


def build_summary(cfg: dict[str, Any], side_obj: dict[str, Any]) -> tuple[dict[str, Any], str]:
    side = analyze_side(side_obj["label"], side_obj["samples"], side_obj["warmup"])
    notes: list[str] = []
    note = _low_sample_note(side, "side")
    if note:
        notes.append(note)
    if side["warmup"] > 0:
        notes.append(f"warmup={side['warmup']}：cold 含全部原始样本，warm 为剔除预热后的稳态统计。")
    report = {
        "tool": TOOL,
        "version": VERSION,
        "mode": "summary",
        "metric": cfg["metric"],
        "unit": cfg["unit"],
        "direction": cfg["direction"],
        "side": side,
        "notes": notes,
    }
    return report, "summary"


def build_comparison(
    cfg: dict[str, Any],
    base_obj: dict[str, Any],
    cand_obj: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    direction = cfg["direction"]
    sign = 1.0 if direction == "higher" else -1.0
    iterations = cfg["bootstrap"]
    threshold = cfg["threshold_pct"]
    max_reg = cfg["max_regression_pct"]
    base = analyze_side(base_obj["label"], base_obj["samples"], base_obj["warmup"])
    cand = analyze_side(cand_obj["label"], cand_obj["samples"], cand_obj["warmup"])
    base_warm = base_obj["samples"][base_obj["warmup"]:]
    cand_warm = cand_obj["samples"][cand_obj["warmup"]:]

    med = _compare_values(base["warm"]["median"], cand["warm"]["median"], sign)
    p95 = _compare_values(base["warm"]["p95"], cand["warm"]["p95"], sign)
    valid_median = 0
    valid_p95 = 0
    if iterations > 0 and len(base_warm) >= 2 and len(cand_warm) >= 2:
        boot = bootstrap_improvement(base_warm, cand_warm, direction, iterations, cfg["seed"])
        med["ci_pct"] = boot["median"]
        p95["ci_pct"] = boot["p95"]
        valid_median = boot["valid_median_resamples"]
        valid_p95 = boot["valid_p95_resamples"]

    # verdict：先看区间是否可用，再按改善/退化统一口径判定
    if iterations == 0:
        verdict = "point_estimate_only"
    elif len(base_warm) < 2 or len(cand_warm) < 2:
        verdict = "insufficient_samples"
    elif med["ci_pct"] is None or med["improvement_pct"] is None:
        verdict = "inconclusive"
    else:
        ci = med["ci_pct"]
        point = med["improvement_pct"]
        if ci["lower"] > threshold and point > threshold:
            verdict = "improved"
        elif ci["upper"] < -max_reg and point < -max_reg:
            verdict = "regressed"
        else:
            verdict = "inconclusive"

    notes: list[str] = []
    for role, side in (("baseline", base), ("candidate", cand)):
        note = _low_sample_note(side, role)
        if note:
            notes.append(note)
    wnote = _warmup_note(base, cand)
    if wnote:
        notes.append(wnote)
    if iterations == 0:
        notes.append("bootstrap 已关闭（--bootstrap 0 或输入 bootstrap=0）：仅输出点估计与分布，不判定 improved/regressed。")
    elif verdict == "insufficient_samples":
        notes.append("至少一侧稳态样本 < 2，无法做 bootstrap 区间（insufficient_samples）；请增加独立样本。")
    elif med["improvement_pct"] is None:
        notes.append("基线中位数 <= 0：改善百分比无定义，无法按百分比门槛判定；请检查指标或改用绝对差值。")
    elif valid_median < iterations:
        notes.append(
            f"部分 bootstrap 重采样因基线中位数为 0 被跳过（有效 {valid_median}/{iterations}）；区间仅基于有效重采样。"
        )
    if verdict == "improved" and threshold == 0.0:
        notes.append("门槛 threshold_pct=0：仅表示改善区间整体为正（弱证据）；如需宣称提升，请在采样前登记 > 0 的门槛。")
    if verdict == "inconclusive":
        notes.append("改善区间未越过门槛且退化未超过预算：当前样本/门槛不足以判定改善或退化（inconclusive）。")
    if verdict == "regressed":
        notes.append("candidate 退化超过允许预算（regressed）：未应用则拒绝，已应用则回退。")
    if verdict == "improved":
        notes.append("改善区间下界越过预登记门槛（improved）；结论仅覆盖本次 workload、环境与统计口径。")
    notes.append(
        "区间为百分位 bootstrap 的抽样波动（小样本/漂移时偏窄），不是外推保证；需结合原始样本、oracle 与 guards 解读。"
    )

    report = {
        "tool": TOOL,
        "version": VERSION,
        "mode": "compare",
        "metric": cfg["metric"],
        "unit": cfg["unit"],
        "direction": direction,
        "baseline": base,
        "candidate": cand,
        "comparison": {
            "primary": "median",
            "median": med,
            "p95": p95,
            "threshold_pct": threshold,
            "max_regression_pct": max_reg,
            "bootstrap": {
                "resamples": iterations,
                "seed": cfg["seed"],
                "confidence": CONFIDENCE,
                "method": "percentile bootstrap of improvement pct (p95 uses R-7 linear interpolation)",
                "valid_median_resamples": valid_median,
                "valid_p95_resamples": valid_p95,
            },
        },
        "verdict": verdict,
        "notes": notes,
    }
    return report, verdict


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def _round_floats(obj: Any, digits: int = ROUND_DIGITS) -> Any:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        value = round(obj, digits)
        return 0.0 if value == 0 else value
    if isinstance(obj, dict):
        return {k: _round_floats(v, digits) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_floats(v, digits) for v in obj]
    return obj


def _fmt_num(value: Optional[float], digits: int = 4) -> str:
    if value is None:
        return "—"
    x = float(value)
    if x == 0:
        return "0"
    if abs(x) >= 1e9 or abs(x) < 1e-4:
        return f"{x:.4e}"
    text = f"{x:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _fmt_signed(value: Optional[float], digits: int = 4) -> str:
    if value is None:
        return "—"
    text = _fmt_num(value, digits)
    return ("+" + text) if float(value) > 0 else text


def _fmt_pct(value: Optional[float]) -> str:
    if value is None:
        return "—"
    return f"{float(value):+.2f}%"


def _fmt_ci(ci: Optional[dict[str, Any]]) -> str:
    if not ci:
        return "—"
    return f"[{_fmt_pct(ci['lower'])}, {_fmt_pct(ci['upper'])}]"


def _direction_label(direction: str) -> str:
    return "越低越好" if direction == "lower" else "越高越好"


def _metric_label(metric: str, unit: str) -> str:
    return f"`{metric}`" + (f"（{unit}）" if unit else "")


def render_markdown(report: dict[str, Any]) -> str:
    if report["mode"] == "summary":
        return _render_summary_markdown(report)
    return _render_compare_markdown(report)


def _render_summary_markdown(report: dict[str, Any]) -> str:
    side = report["side"]
    lines: list[str] = []
    lines.append("# Benchmark 统计报告（单侧）")
    lines.append("")
    lines.append(f"- 指标：{_metric_label(report['metric'], report['unit'])}；方向：{report['direction']}（{_direction_label(report['direction'])}）")
    lines.append(f"- 标签：`{side['label']}`；原始样本 {side['n_total']}，预热剔除 {side['warmup']}，稳态 n={side['n_used']}")
    lines.append("")
    lines.append("| 口径 | n | median | p95 | MAD | MAD/median | min | max | mean |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for key, title in (("cold", "冷（全部样本）"), ("warm", "热（稳态）")):
        s = side[key]
        cells = [
            title,
            str(s["n"]),
            _fmt_num(s["median"]),
            _fmt_num(s["p95"]),
            _fmt_num(s["mad"]),
            "—" if s["mad_rel_pct"] is None else f"{s['mad_rel_pct']:.2f}%",
            _fmt_num(s["min"]),
            _fmt_num(s["max"]),
            _fmt_num(s["mean"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    if report["notes"]:
        lines.append("## 备注")
        lines.append("")
        for note in report["notes"]:
            lines.append(f"- {note}")
        lines.append("")
    return "\n".join(lines)


def _render_compare_markdown(report: dict[str, Any]) -> str:
    base = report["baseline"]
    cand = report["candidate"]
    comp = report["comparison"]
    med = comp["median"]
    p95 = comp["p95"]
    boot = comp["bootstrap"]
    threshold = comp["threshold_pct"]
    max_reg = comp["max_regression_pct"]
    verdict = report["verdict"]
    lines: list[str] = []
    lines.append("# Benchmark 统计报告")
    lines.append("")
    lines.append(
        f"- 指标：{_metric_label(report['metric'], report['unit'])}；方向：{report['direction']}"
        f"（{_direction_label(report['direction'])}）"
    )
    lines.append(
        f"- 基线：`{base['label']}`（n_total={base['n_total']}，warmup={base['warmup']}，稳态 n={base['n_used']}）"
    )
    lines.append(
        f"- 候选：`{cand['label']}`（n_total={cand['n_total']}，warmup={cand['warmup']}，稳态 n={cand['n_used']}）"
    )
    med_point = med["improvement_pct"]
    verdict_line = f"- 判定：**{verdict}**"
    if verdict == "improved" or verdict == "regressed":
        verdict_line += (
            f" — 中位数改善 {_fmt_pct(med_point)}，95% bootstrap CI {_fmt_ci(med['ci_pct'])}"
            f"（重采样 {boot['resamples']} 次，seed={boot['seed']}；改善门槛 >{threshold:.2f}%，退化预算 {max_reg:.2f}%）"
        )
    elif verdict == "inconclusive":
        verdict_line += (
            f" — 中位数改善 {_fmt_pct(med_point)}，95% bootstrap CI {_fmt_ci(med['ci_pct'])}"
            f"（门槛 >{threshold:.2f}%，退化预算 {max_reg:.2f}%）"
        )
    elif verdict == "insufficient_samples":
        verdict_line += " — 至少一侧稳态样本 < 2，无法做 bootstrap 区间；仅输出描述统计"
    elif verdict == "point_estimate_only":
        verdict_line += " — 未做 bootstrap 区间；仅输出描述统计与点估计"
    lines.append(verdict_line)
    lines.append("")
    lines.append("## 分布")
    lines.append("")
    lines.append("| 侧 | 口径 | n | median | p95 | MAD | MAD/median | min | max | mean |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for role, side in (("基线", base), ("候选", cand)):
        for key, title in (("cold", "冷（全部）"), ("warm", "热（稳态）")):
            s = side[key]
            cells = [
                f"{role} `{side['label']}`",
                title,
                str(s["n"]),
                _fmt_num(s["median"]),
                _fmt_num(s["p95"]),
                _fmt_num(s["mad"]),
                "—" if s["mad_rel_pct"] is None else f"{s['mad_rel_pct']:.2f}%",
                _fmt_num(s["min"]),
                _fmt_num(s["max"]),
                _fmt_num(s["mean"]),
            ]
            lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 对比（warm 稳态；正改善 = 更好）")
    lines.append("")
    lines.append("| 指标 | 基线 | 候选 | delta（候选-基线） | 改善 | 改善% | 95% bootstrap CI |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for title, m in (("median（主指标）", med), ("p95（辅助）", p95)):
        cells = [
            title,
            _fmt_num(m["baseline"]),
            _fmt_num(m["candidate"]),
            _fmt_signed(m["delta"]),
            _fmt_signed(m["improvement"]),
            _fmt_pct(m["improvement_pct"]),
            _fmt_ci(m["ci_pct"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("## 备注")
    lines.append("")
    for note in report["notes"]:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 文件 IO 与 CLI
# ---------------------------------------------------------------------------

def read_json(path_str: str) -> Any:
    path = Path(path_str)
    if not path.is_file():
        raise DataError(f"找不到输入文件: {path_str}")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise DataError(f"输入文件不是有效 UTF-8: {path_str}（{exc}）") from None
    except OSError as exc:
        raise DataError(f"读取输入文件失败: {path_str}（{exc}）") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataError(
            f"JSON 解析失败 {path_str}: 第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}"
        ) from None


def resolve_output(path_str: str) -> Path:
    """仅允许写入当前工作区内相对路径；拒绝绝对路径与 .. 越界。"""
    raw = Path(path_str)
    if raw.is_absolute() or raw.drive or raw.root:
        raise DataError("--output 必须是工作区内相对路径（拒绝绝对路径/盘符路径）")
    cwd = Path.cwd().resolve()
    target = (cwd / raw).resolve()
    try:
        target.relative_to(cwd)
    except ValueError:
        raise DataError("--output 不能指向工作区之外（禁止 .. 越界）") from None
    if target == cwd or target.is_dir():
        raise DataError("--output 需要指向工作区内的文件路径，而不是目录")
    return target


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=TOOL,
        description=(
            "基准样本统计与 A/B 对比（median/p95/MAD、冷热拆分、确定性 bootstrap 区间）。"
            "只做统计，不运行 benchmark；纯标准库、不访问网络。"
        ),
        epilog=(
            "示例：\n"
            "  python3 bench_stats.py --input bench.json --format markdown\n"
            "  python3 bench_stats.py --baseline base.json --candidate cand.json --direction lower "
            "--metric latency_ms --unit ms --threshold-pct 5 --warmup 3 --format json --output report.json\n"
            "  python3 bench_stats.py --input bench.json --max-regression-pct 3 --fail-on-regression\n"
            "verdict：improved / regressed / inconclusive / insufficient_samples / point_estimate_only。\n"
            "退出码：0 正常；1 仅 --fail-on-regression 且 verdict=regressed；2 参数/输入/IO 错误。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"{TOOL} {VERSION}")
    parser.add_argument("--input", help="单个 JSON 文件：样本数组、单侧对象或含 baseline/candidate 的对比对象")
    parser.add_argument("--baseline", help="基线侧 JSON（样本数组或单侧对象）；需与 --candidate 同用")
    parser.add_argument("--candidate", help="候选侧 JSON（样本数组或单侧对象）；需与 --baseline 同用")
    parser.add_argument("--metric", help="指标名（覆盖 JSON 的 metric；默认 metric）")
    parser.add_argument("--unit", help="指标单位（覆盖 JSON 的 unit）")
    parser.add_argument("--direction", choices=DIRECTIONS, help="lower=越低越好（默认）/ higher=越高越好；覆盖 JSON")
    parser.add_argument("--threshold-pct", type=float, help="采样前登记的改善门槛（%%，>=0；默认 0）；覆盖 JSON")
    parser.add_argument("--max-regression-pct", type=float, help="允许的退化预算（%%，>=0；默认 0）；覆盖 JSON")
    parser.add_argument("--warmup", type=int, help="默认丢弃的前置预热样本数（>=0；侧对象显式 warmup 优先）")
    parser.add_argument("--bootstrap", type=int, help=f"bootstrap 重采样次数（默认 {DEFAULT_BOOTSTRAP}；0 关闭区间）")
    parser.add_argument("--seed", type=int, help=f"bootstrap 随机种子（默认 {DEFAULT_SEED}）")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式（默认 markdown）")
    parser.add_argument("--output", help="写入文件（仅工作区内相对路径；缺省打印到 stdout）")
    parser.add_argument("--fail-on-regression", action="store_true", help="verdict=regressed 时退出码 1（用于 CI 守卫）")
    return parser


def run(args: argparse.Namespace) -> tuple[dict[str, Any], str]:
    if args.input and (args.baseline or args.candidate):
        raise DataError("--input 与 --baseline/--candidate 不能同时使用")
    if args.input:
        data = read_json(args.input)
        if isinstance(data, dict) and ("baseline" in data or "candidate" in data) and "samples" not in data:
            if "baseline" not in data or "candidate" not in data:
                raise DataError("对比对象必须同时包含 baseline 与 candidate")
            cfg = resolve_config(data, args)
            base_obj = parse_side(data["baseline"], "baseline", "baseline", cfg["warmup"])
            cand_obj = parse_side(data["candidate"], "candidate", "candidate", cfg["warmup"])
            return build_comparison(cfg, base_obj, cand_obj)
        cfg = resolve_config(data if isinstance(data, dict) else {}, args)
        side_obj = parse_side(data, "samples", "input", cfg["warmup"])
        return build_summary(cfg, side_obj)
    if args.baseline or args.candidate:
        if not (args.baseline and args.candidate):
            raise DataError("--baseline 与 --candidate 必须同时提供")
        base_raw = read_json(args.baseline)
        cand_raw = read_json(args.candidate)
        for role, raw in (("baseline", base_raw), ("candidate", cand_raw)):
            if isinstance(raw, dict) and ("baseline" in raw or "candidate" in raw) and "samples" not in raw:
                raise DataError(f"--{role} 文件是完整对比对象；请改用 --input 传入")
        cfg = resolve_config({}, args)
        base_obj = parse_side(base_raw, "baseline", "baseline", cfg["warmup"])
        cand_obj = parse_side(cand_raw, "candidate", "candidate", cfg["warmup"])
        return build_comparison(cfg, base_obj, cand_obj)
    raise DataError("缺少输入：请提供 --input，或同时提供 --baseline 与 --candidate")


def _ensure_utf8_stdio() -> None:
    """在非 UTF-8 终端（如 Windows GBK 管道）上也按 UTF-8 输出，避免上游解码失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report, verdict = run(args)
        if args.format == "json":
            text = json.dumps(_round_floats(report), ensure_ascii=False, indent=2) + "\n"
        else:
            text = render_markdown(report)
        if args.output:
            target = resolve_output(args.output)
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8", newline="\n")
            except OSError as exc:
                raise DataError(f"写入 --output 失败: {exc}") from None
            try:
                shown = target.relative_to(Path.cwd().resolve()).as_posix()
            except ValueError:
                shown = str(target)
            print(f"已写入 {shown}（{len(text.encode('utf-8'))} 字节）")
        else:
            sys.stdout.write(text)
        if args.fail_on_regression and verdict == "regressed":
            print("性能守卫：candidate 退化超过允许预算（verdict=regressed）。", file=sys.stderr)
            return 1
        return 0
    except DataError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""xlsx_analyze.py — 表格事实摘录器（纯标准库 + openpyxl）：raw_stats 对账锚点 + 13 类 findings。

它是“事实摘录器”，不替你写报告：KPI 选什么、图表怎么画、洞察怎么叙事由分析者决定。
输出 JSON：
  profile     每个 sheet 的行列数、角色、列类型与缺失率
  raw_stats   {sheet: {column: {sum, mean, median, std, p25, p75, p90, p99, ...}}}  ← spot check 锚点
  findings    13 类纯事实发现（outlier / distribution / concentration / composition /
              comparison / trend / spike / growth_rate / periodicity / correlation /
              percentile / cross_dimension / data_quality），每条含 text + data
  data_traps  复用 xlsx_reader 的陷阱清单
  sampling    {mode: full|head, rows_analyzed, rows_total, file_size_mb}

用法：
  python3 xlsx_analyze.py data.xlsx                # 全量分析并打印 JSON
  python3 xlsx_analyze.py data.csv --output analysis.json
  python3 xlsx_analyze.py big.xlsx --profile-only  # 只出画像与 raw_stats
  python3 xlsx_analyze.py big.csv --head 100000    # 只读前 N 行数据（sampling.mode=head）
  python3 xlsx_analyze.py data.xlsx --sheet 明细
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from xlsx_reader import (
    DATE_HEADER_RE, ID_HEADER_RE, RATE_HEADER_RE, ReaderError, _clean_text,
    _is_missing, _looks_like_date_text, excel_serial_to_date, load_table,
    parse_date, parse_number,
)

MAX_FILE_BYTES = 200 * 1024 * 1024
CONFIG_NAME_RE = re.compile(r"(说明|配置|参数|字典|口径|readme|meta|目录|字段定义|备注)", re.IGNORECASE)
SUMMARY_RE = re.compile(r"^(合计|总计|小计|总和|共计|total|grand\s*total|subtotal|sum|平均|均值|average|avg)\b", re.IGNORECASE)
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


# ----------------------------------------------------------------------------
# 统计工具
# ----------------------------------------------------------------------------

def _quantile(sorted_values, q):
    if not sorted_values:
        return None
    pos = (len(sorted_values) - 1) * q
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    if lo == hi:
        return sorted_values[lo]
    weight = pos - lo
    return sorted_values[lo] * (1 - weight) + sorted_values[hi] * weight


def _mean(values):
    return sum(values) / len(values) if values else None


def _std(values, ddof=1):
    n = len(values)
    if n - ddof <= 0:
        return None
    mean = sum(values) / n
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (n - ddof))


def _float(value, digits=6):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return None
        rounded = round(float(value), digits)
        return int(rounded) if rounded.is_integer() and abs(rounded) < 1e15 else rounded
    return value


def _pct(value, digits=1):
    return f"{value * 100:.{digits}f}%"


def _fmt_num(value):
    if value is None:
        return "—"
    if abs(value) >= 1000:
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{value:.4g}" if abs(value) < 1 else f"{value:.3f}".rstrip("0").rstrip(".")


def numeric_stats(values):
    clean = [float(v) for v in values if v is not None]
    n = len(clean)
    if n == 0:
        return {"count": 0, "null_count": len(values)}
    ordered = sorted(clean)
    mean = _mean(clean)
    m2 = sum((v - mean) ** 2 for v in clean) / n
    skew = None
    if m2 > 0:
        m3 = sum((v - mean) ** 3 for v in clean) / n
        skew = m3 / (m2 ** 1.5)
    return {
        "count": n,
        "null_count": len(values) - n,
        "sum": _float(sum(clean), 6),
        "mean": _float(mean, 6),
        "median": _float(_quantile(ordered, 0.5), 6),
        "std": _float(_std(clean), 6),
        "min": _float(ordered[0], 6),
        "max": _float(ordered[-1], 6),
        "p25": _float(_quantile(ordered, 0.25), 6),
        "p75": _float(_quantile(ordered, 0.75), 6),
        "p90": _float(_quantile(ordered, 0.90), 6),
        "p99": _float(_quantile(ordered, 0.99), 6),
        "nunique": len(set(clean)),
        "skew": _float(skew, 4),
    }


def _period_key(day: date, granularity: str) -> str:
    if granularity == "month":
        return f"{day.year:04d}-{day.month:02d}"
    if granularity == "week":
        iso = day.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    return day.isoformat()


def _period_sequence(keys: list[str], granularity: str) -> list[str]:
    if not keys:
        return []
    if granularity == "month":
        start = date.fromisoformat(keys[0] + "-01")
        end = date.fromisoformat(keys[-1] + "-01")
        out, cur = [], start
        while cur <= end:
            out.append(f"{cur.year:04d}-{cur.month:02d}")
            cur = date(cur.year + (1 if cur.month == 12 else 0), 1 if cur.month == 12 else cur.month + 1, 1)
        return out
    if granularity == "week":
        def monday(key):
            y, w = key.split("-W")
            return date.fromisocalendar(int(y), int(w), 1)
        start, end = monday(keys[0]), monday(keys[-1])
        out, cur = [], start
        while cur <= end:
            iso = cur.isocalendar()
            out.append(f"{iso[0]}-W{iso[1]:02d}")
            cur += timedelta(days=7)
        return out
    start, end = date.fromisoformat(keys[0]), date.fromisoformat(keys[-1])
    out, cur = [], start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


# ----------------------------------------------------------------------------
# 列解析
# ----------------------------------------------------------------------------

def _prepare(built: dict):
    """把 built sheet 转成列类型化数据，剔除明细中的汇总行。"""
    headers = built["headers"]
    summary_excluded = []
    records = []
    for offset, row in enumerate(built["data_rows"]):
        first = next((c for c in row if not _is_missing(c)), None)
        if isinstance(first, str) and SUMMARY_RE.match(first.strip()):
            summary_excluded.append({"row": built["header_row"] + 2 + offset, "label": first.strip()[:40]})
            continue
        records.append(row)
    columns = {}
    for c_idx, header in enumerate(headers):
        raw = [row[c_idx] if c_idx < len(row) else None for row in records]
        nonempty = [v for v in raw if not _is_missing(v)]
        is_id = bool(ID_HEADER_RE.search(header))
        date_header = bool(DATE_HEADER_RE.search(header)) and not is_id
        if not nonempty:
            kind = "empty"
        else:
            date_values = []
            for v in nonempty:
                if isinstance(v, (datetime, date)):
                    date_values.append(parse_date(v))
                elif isinstance(v, str):
                    date_values.append(parse_date(v))
                elif isinstance(v, (int, float)) and date_header and 20000 <= float(v) <= 80000:
                    date_values.append(excel_serial_to_date(v))
                else:
                    date_values.append(None)
            date_rate = sum(1 for v in date_values if v is not None) / len(nonempty)
            text_date_share = sum(1 for v in nonempty if isinstance(v, str) and _looks_like_date_text(v)) / len(nonempty)
            if not is_id and date_rate >= 0.6 and (date_header or text_date_share >= 0.6):
                kind = "date"
            elif not is_id:
                numeric = [parse_number(v) for v in nonempty if not isinstance(v, (datetime, date))]
                rate = sum(1 for v in numeric if v is not None) / len(nonempty)
                kind = "number" if rate >= 0.6 else "text"
            else:
                kind = "text"
        if kind == "number":
            typed = []
            for v in raw:
                if isinstance(v, (datetime, date)):
                    typed.append(None)
                else:
                    typed.append(parse_number(v))
        elif kind == "date":
            typed = []
            for v in raw:
                if isinstance(v, (datetime, date)):
                    typed.append(parse_date(v))
                elif isinstance(v, str):
                    typed.append(parse_date(v))
                elif isinstance(v, (int, float)) and 20000 <= float(v) <= 80000:
                    typed.append(excel_serial_to_date(v))
                else:
                    typed.append(None)
        elif kind == "text":
            typed = [None if _is_missing(v) else _clean_text(v) for v in raw]
        else:
            typed = [None] * len(raw)
        columns[header] = {"kind": kind, "raw": raw, "values": typed}
    return {"headers": headers, "records": records, "columns": columns, "summary_excluded": summary_excluded}


def _date_span_days(dates: list[date]) -> int:
    clean = [d for d in dates if d is not None]
    if not clean:
        return 0
    return (max(clean) - min(clean)).days


# ----------------------------------------------------------------------------
# 分析器
# ----------------------------------------------------------------------------

class Findings:
    def __init__(self, sheet: str):
        self.sheet = sheet
        self.items: list[dict] = []
        self._seen = set()

    def add(self, ftype: str, priority: int, columns: list[str], text: str, data: dict):
        key = (ftype, tuple(columns), text)
        if key in self._seen:
            return
        self._seen.add(key)
        self.items.append({
            "type": ftype, "priority": priority, "sheet": self.sheet,
            "columns": columns, "text": text, "data": data,
        })


def analyze_quality(f: Findings, prep: dict, sheet: str):
    headers = prep["headers"]
    records = prep["records"]
    n = len(records)
    high_missing = []
    for header in headers:
        col = prep["columns"][header]
        if col["kind"] == "empty":
            high_missing.append({"column": header, "null_rate": 1.0, "null_count": n, "dtype": "empty"})
            continue
        nulls = sum(1 for v in col["values"] if v is None)
        rate = nulls / n if n else 0.0
        if rate > 0.10:
            high_missing.append({"column": header, "null_rate": round(rate, 4), "null_count": nulls, "dtype": col["kind"]})
    row_keys = [tuple("" if _is_missing(c) else str(c).strip() for c in row) for row in records]
    counts = Counter(row_keys)
    duplicate_rows = sum(c - 1 for c in counts.values() if c > 1)
    duplicate_groups = sum(1 for c in counts.values() if c > 1)
    if high_missing or duplicate_rows:
        parts = []
        if high_missing:
            parts.append("高缺失列：" + "、".join(f"{h['column']}({_pct(h['null_rate'])})" for h in high_missing[:5]))
        if duplicate_rows:
            parts.append(f"完全重复行 {duplicate_rows} 行（{duplicate_groups} 组）")
        f.add(
            "data_quality", 4 if duplicate_rows or any(h["null_rate"] > 0.3 for h in high_missing) else 3,
            [h["column"] for h in high_missing],
            f"数据质量：{'；'.join(parts)}（总行数 {n}）",
            {"high_missing_columns": high_missing, "duplicate_row_count": duplicate_rows,
             "duplicate_group_count": duplicate_groups, "total_rows": n, "summary_rows_excluded": prep["summary_excluded"]},
        )


def analyze_measure(f: Findings, prep: dict, sheet: str, measure: str, total_rows: int):
    col = prep["columns"][measure]
    values = col["values"]
    clean_pairs = [(i, v) for i, v in enumerate(values) if v is not None]
    clean = [v for _, v in clean_pairs]
    n = len(clean)
    if n == 0:
        return
    if n >= 10:
        ordered = sorted(clean)
        q1, q3 = _quantile(ordered, 0.25), _quantile(ordered, 0.75)
        iqr = q3 - q1
        if iqr > 0:
            lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            outliers = [(i, v) for i, v in clean_pairs if v < lower or v > upper]
            if outliers:
                examples = sorted(outliers, key=lambda item: abs(item[1] - _quantile(ordered, 0.5)), reverse=True)[:3]
                f.add(
                    "outlier", 4 if len(outliers) / n <= 0.05 else 3, [measure],
                    f"「{measure}」有 {len(outliers)} 个 IQR 离群值（占 {_pct(len(outliers) / n)}，n={n}），"
                    f"正常围栏 [{_fmt_num(lower)}, {_fmt_num(upper)}]，极端值如 {', '.join(_fmt_num(v) for _, v in examples)}",
                    {"count": len(outliers), "share": round(len(outliers) / n, 4), "lower_fence": _float(lower),
                     "upper_fence": _float(upper), "min": _float(min(clean)), "max": _float(max(clean)),
                     "examples": [{"value": _float(v), "approx_row": i + 2} for i, v in examples], "n": n},
                )
    stats = numeric_stats(values)
    if n >= 8 and stats["skew"] is not None and abs(stats["skew"]) > 1.5:
        f.add(
            "distribution", 3, [measure],
            f"「{measure}」分布偏斜（skew={stats['skew']:+.2f}，n={n}）：均值 {_fmt_num(stats['mean'])}，中位数 {_fmt_num(stats['median'])}，"
            f"均值/中位数={stats['mean'] / stats['median']:.2f}×" if stats["median"] else f"「{measure}」分布偏斜（skew={stats['skew']:+.2f}，n={n}）",
            {"skew": stats["skew"], "mean": stats["mean"], "median": stats["median"], "n": n},
        )
    if n >= 20 and stats["sum"] not in (None, 0):
        ordered = sorted(clean, reverse=True)
        top_n = max(1, math.ceil(n * 0.1))
        top_share = sum(ordered[:top_n]) / stats["sum"] if stats["sum"] > 0 else None
        f.add(
            "percentile", 2, [measure],
            f"「{measure}」长尾结构（n={n}）：p90={_fmt_num(stats['p90'])}，p50={_fmt_num(stats['median'])}，"
            f"均值/中位数={_fmt_num(stats['mean'] / stats['median']) if stats['median'] else '—'}×"
            + (f"，Top 10% 数值贡献 {_pct(top_share)}" if top_share is not None else ""),
            {"p90": stats["p90"], "p50": stats["median"], "mean": stats["mean"],
             "mean_median_ratio": _float(stats["mean"] / stats["median"]) if stats["median"] else None,
             "top10pct_sum_share": _float(top_share), "n": n},
        )


def _aggregation_for(header: str) -> str:
    return "mean" if RATE_HEADER_RE.search(header) else "sum"


def analyze_dimensions(f: Findings, prep: dict, sheet: str, dims: list[str], measures: list[str]):
    records = prep["records"]
    n = len(records)
    for dim in dims[:4]:
        col = prep["columns"][dim]
        values = col["values"]
        counts = Counter(v for v in values if v is not None)
        card = len(counts)
        if card < 2:
            continue
        ordered = counts.most_common()
        if 2 <= card <= 8:
            total_non_null = sum(counts.values())
            cats = []
            for name, count in ordered:
                item = {"name": name, "rows": count, "share": round(count / total_non_null, 4)}
                cats.append(item)
            text = f"「{dim}」由 {card} 类构成：" + "、".join(f"{c['name']} {_pct(c['share'])}" for c in cats[:6]) + f"（非空 {total_non_null} 行）"
            data = {"dimension": dim, "categories": cats, "total_non_null": total_non_null, "measure": None}
            f.add("composition", 2, [dim], text, data)
        # 集中度 / 对比 需要度量
        for measure in measures[:2]:
            mcol = prep["columns"][measure]
            mvals = mcol["values"]
            agg = _aggregation_for(measure)
            groups = defaultdict(list)
            for d, m in zip(values, mvals):
                if d is None or m is None:
                    continue
                groups[d].append(m)
            if len(groups) < 2:
                continue
            if agg == "sum":
                summarized = {k: sum(vs) for k, vs in groups.items()}
            else:
                summarized = {k: sum(vs) / len(vs) for k, vs in groups.items()}
            ranked = sorted(summarized.items(), key=lambda kv: kv[1], reverse=True)
            if 3 <= card <= 50 and agg == "sum":
                total = sum(summarized.values())
                if total > 0:
                    top1 = ranked[0][1] / total
                    top3 = sum(v for _, v in ranked[:3]) / total
                    if top1 >= 0.5 or top3 >= 0.8:
                        cumulative, count80 = 0.0, 0
                        for _, v in ranked:
                            cumulative += v
                            count80 += 1
                            if cumulative / total >= 0.8:
                                break
                        top_groups = [{"name": k, "value": _float(v), "share": round(v / total, 4)} for k, v in ranked[:10]]
                        f.add(
                            "concentration", 4, [dim, measure],
                            f"按「{dim}」汇总「{measure}」高度集中：Top1「{ranked[0][0]}」占 {_pct(top1)}，Top3 合计占 {_pct(top3)}，"
                            f"前 {count80} 组覆盖 80%（共 {len(ranked)} 组，合计 {_fmt_num(total)}）",
                            {"dimension": dim, "measure": measure, "metric": "sum", "groups": top_groups,
                             "top1_share": round(top1, 4), "top3_share": round(top3, 4),
                             "groups_to_reach_80pct": count80, "group_count": len(ranked), "total": _float(total)},
                        )
            if 2 <= card <= 10 and agg == "mean":
                means = [v for _, v in ranked]
                if min(means) > 0 and max(means) / min(means) > 2:
                    groups_out = [{"name": k, "mean": _float(v), "n": len(groups[k])} for k, v in ranked]
                    f.add(
                        "comparison", 3, [dim, measure],
                        f"「{measure}」在各「{dim}」的均值差异：最高「{ranked[0][0]}」{_fmt_num(ranked[0][1])}，最低「{ranked[-1][0]}」{_fmt_num(ranked[-1][1])}，"
                        f"最高/最低={ranked[0][1] / ranked[-1][1]:.2f}×（n={sum(len(v) for v in groups.values())}）",
                        {"dimension": dim, "measure": measure, "metric": "mean", "groups": groups_out,
                         "max_min_ratio": _float(ranked[0][1] / ranked[-1][1]), "n": sum(len(v) for v in groups.values())},
                    )


def _series_by_date(prep: dict, date_col: str, measure: str, granularity: str):
    dvals = prep["columns"][date_col]["values"]
    mvals = prep["columns"][measure]["values"]
    agg = _aggregation_for(measure)
    buckets = defaultdict(list)
    for d, m in zip(dvals, mvals):
        if d is None or m is None:
            continue
        buckets[_period_key(d, granularity)].append(m)
    keys = sorted(buckets)
    values = [sum(buckets[k]) if agg == "sum" else sum(buckets[k]) / len(buckets[k]) for k in keys]
    return keys, values, agg


def analyze_time(f: Findings, prep: dict, sheet: str, date_col: str, measures: list[str]):
    dvals = prep["columns"][date_col]["values"]
    days = [d for d in dvals if d is not None]
    if len(days) < 2:
        return
    span = _date_span_days(days)
    granularity = "month" if span > 120 else "day"
    weeks_covered = len({(d.isocalendar()[0], d.isocalendar()[1]) for d in days})
    for measure in measures[:3]:
        keys, values, agg = _series_by_date(prep, date_col, measure, granularity)
        if len(keys) < 2:
            continue
        full = _period_sequence(keys, granularity)
        missing = max(0, len(full) - len(keys))
        half = len(values) // 2
        first_half = _mean(values[:half]) if half else None
        second_half = _mean(values[half:]) if len(values) - half else None
        change = None
        if first_half not in (None, 0) and second_half is not None:
            change = (second_half - first_half) / abs(first_half)
        slope = r2 = None
        if len(values) >= 3:
            xs = list(range(len(values)))
            mx, my = sum(xs) / len(xs), sum(values) / len(values)
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx > 0:
                slope = sum((x - mx) * (y - my) for x, y in zip(xs, values)) / sxx
                intercept = my - slope * mx
                ss_tot = sum((y - my) ** 2 for y in values)
                ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, values))
                r2 = 1 - ss_res / ss_tot if ss_tot > 0 else None
        periods = [{"period": k, "value": _float(v)} for k, v in zip(keys, values)]
        label = {"day": "日", "week": "周", "month": "月"}[granularity]
        metric_label = "求和" if agg == "sum" else "均值"
        change_text = f"，前半均值→后半均值 {change * 100:+.1f}%" if change is not None else ""
        r2_text = f"，斜率 {_fmt_num(slope)}/{label}，R²={r2:.2f}" if slope is not None and r2 is not None else ""
        f.add(
            "trend", 4 if change is not None and abs(change) >= 0.10 else 2, [date_col, measure],
            f"「{measure}」按{label}聚合（{metric_label}）共 {len(keys)} 期（{keys[0]}..{keys[-1]}，缺 {missing} 期）"
            f"{change_text}{r2_text}",
            {"date_column": date_col, "measure": measure, "granularity": granularity, "aggregation": agg,
             "periods": periods, "first_half_mean": _float(first_half), "second_half_mean": _float(second_half),
             "change_pct": _float(change * 100, 2) if change is not None else None,
             "slope": _float(slope), "r2": _float(r2, 4), "missing_periods": missing},
        )
        # 环比尖刺
        if len(values) >= 3:
            best = None
            for i in range(1, len(values)):
                prev = values[i - 1]
                if prev == 0:
                    continue
                ch = (values[i] - prev) / abs(prev)
                if best is None or abs(ch) > abs(best[2]):
                    best = (i, prev, ch)
            if best is not None and abs(best[2]) >= 0.3:
                i, prev, ch = best
                f.add(
                    "spike", 4, [date_col, measure],
                    f"「{measure}」在 {keys[i]} 环比变化 {ch * 100:+.1f}%（前值 {_fmt_num(prev)} → {_fmt_num(values[i])}，{label}粒度，{metric_label}）",
                    {"period_from": keys[i - 1], "period_to": keys[i], "prev_value": _float(prev),
                     "value": _float(values[i]), "change_pct": _float(ch * 100, 2),
                     "direction": "up" if ch > 0 else "down", "granularity": granularity},
                )
        # 月度增长率
        mkeys, mvalues, magg = _series_by_date(prep, date_col, measure, "month")
        if len(mkeys) >= 2:
            mom = None
            if mvalues[-2] != 0:
                mom = (mvalues[-1] - mvalues[-2]) / abs(mvalues[-2])
            yoy = None
            current = mkeys[-1]
            year, month = int(current[:4]), int(current[5:7])
            prev_key = f"{year - 1:04d}-{month:02d}"
            if prev_key in mkeys:
                prev_value = mvalues[mkeys.index(prev_key)]
                if prev_value != 0:
                    yoy = (mvalues[-1] - prev_value) / abs(prev_value)
            if mom is not None or yoy is not None:
                parts = []
                if mom is not None:
                    parts.append(f"环比 {mom * 100:+.2f}%（{mkeys[-2]}→{mkeys[-1]}）")
                if yoy is not None:
                    parts.append(f"同比 {yoy * 100:+.2f}%（{prev_key}→{mkeys[-1]}）")
                f.add(
                    "growth_rate", 3, [date_col, measure],
                    f"「{measure}」月度增长（{magg}）：" + "，".join(parts) + f"；最新月值 {_fmt_num(mvalues[-1])}",
                    {"mom_pct": _float(mom * 100, 2) if mom is not None else None,
                     "mom_from": mkeys[-2], "mom_to": mkeys[-1],
                     "yoy_pct": _float(yoy * 100, 2) if yoy is not None else None,
                     "yoy_from": prev_key if yoy is not None else None,
                     "latest_value": _float(mvalues[-1]), "months": len(mkeys)},
                )
        # 周内周期性
        mvals = prep["columns"][measure]["values"]
        weekday_values = defaultdict(list)
        for d, m in zip(dvals, mvals):
            if d is not None and m is not None:
                weekday_values[d.weekday()].append(m)
        if len(weekday_values) >= 5 and weeks_covered >= 2:
            day_means = {wd: (sum(vs) if agg == "sum" else sum(vs) / len(vs)) for wd, vs in weekday_values.items()}
            all_vals = list(day_means.values())
            mean_all = _mean(all_vals)
            if mean_all:
                cv = (_std(all_vals, ddof=0) or 0) / abs(mean_all)
                if cv > 0.15:
                    peak = max(day_means, key=day_means.get)
                    trough = min(day_means, key=day_means.get)
                    f.add(
                        "periodicity", 2, [date_col, measure],
                        f"「{measure}」存在周内波动：变异系数 CV={cv:.2f}，峰值 {WEEKDAYS[peak]}（{_fmt_num(day_means[peak])}），"
                        f"谷值 {WEEKDAYS[trough]}（{_fmt_num(day_means[trough])}），覆盖 {weeks_covered} 周",
                        {"cv": _float(cv, 4), "peak_weekday": WEEKDAYS[peak], "trough_weekday": WEEKDAYS[trough],
                         "weekday_metric": {WEEKDAYS[k]: _float(v) for k, v in sorted(day_means.items())},
                         "weeks_covered": weeks_covered, "aggregation": agg},
                    )


def analyze_correlation(f: Findings, prep: dict, sheet: str, measures: list[str]):
    for i, left in enumerate(measures):
        for right in measures[i + 1:]:
            xs_raw = prep["columns"][left]["values"]
            ys_raw = prep["columns"][right]["values"]
            pairs = [(x, y) for x, y in zip(xs_raw, ys_raw) if x is not None and y is not None]
            n = len(pairs)
            if n < 8:
                continue
            r = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
            if r is None or abs(r) <= 0.7:
                continue
            reliability = "high" if n >= 30 else ("medium" if n >= 15 else "low")
            direction = "正" if r > 0 else "负"
            f.add(
                "correlation", 3 if reliability != "low" else 2, [left, right],
                f"「{left}」与「{right}」{direction}相关 r={r:+.2f}（n={n}，可靠度 {reliability}）；相关不等于因果，需排除共同驱动与混淆",
                {"columns": [left, right], "r": _float(r, 4), "n": n, "reliability": reliability},
            )


def analyze_cross_dimension(f: Findings, prep: dict, sheet: str, dims: list[str], measures: list[str]):
    if len(dims) < 2 or not measures:
        return
    measure = measures[0]
    agg = _aggregation_for(measure)
    mvals = prep["columns"][measure]["values"]
    for i in range(min(len(dims), 4)):
        for j in range(i + 1, min(len(dims), 4)):
            a, b = dims[i], dims[j]
            avals, bvals = prep["columns"][a]["values"], prep["columns"][b]["values"]
            cells = defaultdict(list)
            for x, y, m in zip(avals, bvals, mvals):
                if x is None or y is None or m is None:
                    continue
                cells[(x, y)].append(m)
            if len(cells) < 4:
                continue
            summary = {k: (sum(vs) if agg == "sum" else sum(vs) / len(vs)) for k, vs in cells.items()}
            top_key, top_value = max(summary.items(), key=lambda kv: kv[1])
            min_count = min(len(vs) for vs in cells.values())
            reliability = "low" if min_count < 5 else ("medium" if min_count < 20 else "high")
            f.add(
                "cross_dimension", 2, [a, b, measure],
                f"「{a}」×「{b}」交叉（{measure} {agg}）：最高格「{top_key[0]} / {top_key[1]}」={_fmt_num(top_value)}，"
                f"共 {len(cells)} 个非空格，最小格样本 n={min_count}（可靠度 {reliability}）",
                {"dimensions": [a, b], "measure": measure, "metric": agg,
                 "top_cell": {"d1": top_key[0], "d2": top_key[1], "value": _float(top_value), "n": len(cells[top_key])},
                 "min_cell_n": min_count, "cell_count": len(cells), "reliability": reliability},
            )


def _build_aggregates(prep: dict, measures: list[str], dates: list[str], dims: list[str]) -> dict:
    """为报告图表提供事实聚合：前 4 个维度的计数/度量分组、首个日期列×前 3 个度量的时间序列。"""
    out: dict = {"dimensions": {}, "time_series": []}
    for dim in dims[:4]:
        values = prep["columns"][dim]["values"]
        counts = Counter(v for v in values if v is not None)
        total = sum(counts.values()) or 1
        entry = {
            "cardinality": len(counts),
            "counts": [{"name": k, "count": c, "share": round(c / total, 4)} for k, c in counts.most_common()],
            "measures": {},
        }
        for measure in measures[:2]:
            mvals = prep["columns"][measure]["values"]
            agg = _aggregation_for(measure)
            groups = defaultdict(list)
            for d, m in zip(values, mvals):
                if d is not None and m is not None:
                    groups[d].append(m)
            items = []
            for k, vs in groups.items():
                value = sum(vs) if agg == "sum" else sum(vs) / len(vs)
                items.append({"name": k, "value": _float(value), "n": len(vs)})
            items.sort(key=lambda item: item["value"] if item["value"] is not None else 0, reverse=True)
            entry["measures"][measure] = {"metric": agg, "groups": items}
        out["dimensions"][dim] = entry
    if dates and measures:
        dvals = prep["columns"][dates[0]]["values"]
        days = [d for d in dvals if d is not None]
        if len(days) >= 2:
            span = _date_span_days(days)
            granularity = "month" if span > 120 else "day"
            for measure in measures[:3]:
                keys, values, agg = _series_by_date(prep, dates[0], measure, granularity)
                if not keys:
                    continue
                out["time_series"].append({
                    "date_column": dates[0], "measure": measure,
                    "granularity": granularity, "aggregation": agg,
                    "span_days": span,
                    "periods": [{"period": k, "value": _float(v)} for k, v in zip(keys, values)],
                })
    return out


def analyze_sheet(built: dict, profile_only: bool = False) -> dict:
    sheet = built["name"]
    prep = _prepare(built)
    headers, records, columns = prep["headers"], prep["records"], prep["columns"]
    n = len(records)
    role = "data"
    if n == 0:
        role = "empty"
    elif CONFIG_NAME_RE.search(sheet):
        role = "config"
    elif not any(col["kind"] in ("number", "date") for col in columns.values()):
        role = "text_only"

    raw_stats = {}
    col_profile = []
    for header in headers:
        col = columns[header]
        values = col["values"]
        nulls = sum(1 for v in values if v is None)
        entry = {"kind": col["kind"], "count": n - nulls, "null_count": nulls,
                 "null_rate": round(nulls / n, 4) if n else 0.0}
        if col["kind"] == "number":
            entry.update(numeric_stats(values))
        elif col["kind"] == "date":
            clean = sorted(d for d in values if d is not None)
            entry.update({
                "nunique": len(set(clean)),
                "min_date": clean[0].isoformat() if clean else None,
                "max_date": clean[-1].isoformat() if clean else None,
                "span_days": (clean[-1] - clean[0]).days if clean else None,
            })
        else:
            clean = [v for v in values if v is not None]
            entry.update({"nunique": len(set(clean)), "top_values": [{"value": k, "count": c} for k, c in Counter(clean).most_common(5)]})
        raw_stats[header] = entry
        col_profile.append({"name": header, "kind": col["kind"], "null_rate": entry["null_rate"], "nunique": entry.get("nunique")})

    findings = Findings(sheet)
    if role != "empty":
        analyze_quality(findings, prep, sheet)
    skipped = []
    measures = [h for h in headers if columns[h]["kind"] == "number"]
    dates = [h for h in headers if columns[h]["kind"] == "date"]
    dims = []
    for h in headers:
        if columns[h]["kind"] != "text":
            continue
        clean = [v for v in columns[h]["values"] if v is not None]
        card = len(set(clean))
        if 2 <= card <= 50 and (n == 0 or card < max(2, n * 0.9) or n <= 10):
            dims.append(h)
    dims.sort(key=lambda h: len(set(v for v in columns[h]["values"] if v is not None)))
    aggregates = _build_aggregates(prep, measures, dates, dims) if role in ("data", "text_only") else {"dimensions": {}, "time_series": []}
    if profile_only:
        skipped.append({"sheet": sheet, "reason": "profile_only"})
    elif role in ("config", "empty"):
        skipped.append({"sheet": sheet, "reason": f"role={role}，不参与自动发现（不分析说明/配置/空表）"})
    else:
        if role == "text_only":
            if dims:
                analyze_dimensions(findings, prep, sheet, dims, [])
        else:
            for m in measures:
                analyze_measure(findings, prep, sheet, m, n)
            analyze_dimensions(findings, prep, sheet, dims, measures)
            if dates and measures:
                analyze_time(findings, prep, sheet, dates[0], measures)
            if len(measures) >= 2:
                analyze_correlation(findings, prep, sheet, measures[:8])
            analyze_cross_dimension(findings, prep, sheet, dims, measures)

    return {
        "sheet": sheet,
        "role": role,
        "rows": n,
        "cols": len(headers),
        "rows_total": len(built["rows"]),
        "raw_stats": raw_stats,
        "columns": col_profile,
        "findings": findings.items,
        "skipped": skipped,
        "summary_excluded": prep["summary_excluded"],
        "aggregates": aggregates,
    }


def analyze_file(path, sheet=None, encoding=None, profile_only=False, head=None) -> dict:
    path = Path(path)
    size_mb = path.stat().st_size / 1024 / 1024 if path.exists() else 0
    if path.exists() and path.stat().st_size > MAX_FILE_BYTES:
        return {
            "ok": False, "error_class": "file_too_large",
            "human_summary": f"文件 {size_mb:.1f} MB 超过 200 MB 自动分析上限",
            "next_action": [
                "拆分文件或先用表格工具导出一份抽样 CSV",
                "python3 xlsx_analyze.py big.csv --head 100000  # 只分析前 10 万行（sampling.mode=head）",
                "python3 xlsx_analyze.py big.csv --profile-only  # 只出画像与 raw_stats（仍会读取全量，较慢）",
            ],
        }
    table = load_table(path, sheet, encoding)
    sheets_out, raw_stats_all, profile_list, skipped, traps_all, aggregates_all = [], {}, [], [], [], {}
    total_rows = 0
    rows_analyzed = 0
    for built in table["sheets"]:
        total_rows += len(built["data_rows"])
        if head is not None:
            built = dict(built)
            built["data_rows"] = built["data_rows"][:head]
            built["traps"] = built["traps"]
        rows_analyzed += len(built["data_rows"])
        result = analyze_sheet(built, profile_only=profile_only)
        profile_list.append({
            "sheet": result["sheet"], "role": result["role"], "rows": result["rows"],
            "cols": result["cols"], "columns": result["columns"],
            "summary_rows_excluded": result["summary_excluded"],
        })
        raw_stats_all[result["sheet"]] = result["raw_stats"]
        aggregates_all[result["sheet"]] = result["aggregates"]
        sheets_out.extend(result["findings"])
        skipped.extend(result["skipped"])
        for trap in built["traps"]:
            item = dict(trap)
            item.setdefault("sheet", built["name"])
            traps_all.append(item)

    sheets_out.sort(key=lambda item: (-item["priority"], item["type"], item["sheet"]))
    types = sorted({item["type"] for item in sheets_out})
    return {
        "ok": True,
        "generated_by": "xlsx_analyze.py",
        "file": str(path.resolve()),
        "file_name": path.name,
        "format": table["suffix"].lstrip("."),
        "sheets_analyzed": [p["sheet"] for p in profile_list],
        "profile": profile_list,
        "raw_stats": raw_stats_all,
        "findings": sheets_out,
        "analysis_types": types,
        "data_traps": traps_all,
        "aggregates": aggregates_all,
        "skipped": skipped,
        "sampling": {
            "mode": "full" if head is None else f"head:{head}",
            "rows_analyzed": rows_analyzed,
            "rows_total": total_rows,
            "file_size_mb": round(size_mb, 2),
            "note": "采样/截断时必须在报告中注明实际分析行数；不得悄悄截断后当作全量",
        },
        "human_summary": f"分析了 {len(profile_list)} 个 sheet、{rows_analyzed} 行数据；{len(sheets_out)} 条事实发现（{', '.join(types) or '无'}）；{len(traps_all)} 条数据陷阱/提示",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xlsx_analyze.py",
        description="表格事实摘录：raw_stats（spot check 锚点）+ 13 类纯事实 findings + 数据陷阱。",
        epilog="示例: python3 xlsx_analyze.py data.xlsx --output analysis.json；python3 xlsx_analyze.py data.csv --head 100000",
    )
    parser.add_argument("file", help="输入表格：.xlsx/.xlsm/.csv/.tsv")
    parser.add_argument("--sheet", default=None, help="只分析指定 sheet")
    parser.add_argument("--encoding", default=None, help="CSV/TSV 编码（默认自动尝试）")
    parser.add_argument("--profile-only", action="store_true", help="只输出 profile 与 raw_stats，不做自动发现")
    parser.add_argument("--head", type=int, default=None, help="只分析前 N 行数据（sampling.mode=head，报告须注明）")
    parser.add_argument("--output", help="把 JSON 结果写入该文件（同时打印 human_summary）")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.head is not None and args.head <= 0:
            raise ReaderError("--head 必须是正整数")
        result = analyze_file(args.file, args.sheet, args.encoding, args.profile_only, args.head)
        code = 0 if result.get("ok") else 1
    except ReaderError as exc:
        result = {"ok": False, "error_class": "unsupported_or_unreadable_input", "error": str(exc), "human_summary": str(exc)}
        code = 1
    except Exception as exc:
        result = {"ok": False, "error_class": "analyze_error", "error": f"{type(exc).__name__}: {exc}", "human_summary": "分析失败，请先用 xlsx_reader.py --inspect 检查文件结构"}
        code = 1
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": result.get("ok", False), "output": str(out), "human_summary": result.get("human_summary", "")}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""规则阈值、集合交集与合计/逐键对账的确定性审计（纯标准库，输入为 CSV）。

子命令：
  rule-check       按业务键聚合度量后比较阈值（总量阈值规则）
  set-audit        多个集合的大小、交集、并集；重叠集合不得直接相加
  reconcile        校验“合计 = 各分项之和”，输出逐项差异
  record-reconcile 按稳定业务键逐字段比较两份 CSV（源表 vs 产物回读）

输出 JSON；发现违规/不一致时退出码 1，输入错误退出码 2，通过退出码 0。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import operator
import sys
from collections import defaultdict
from pathlib import Path


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

OPS = {
    "gt": operator.gt,
    "ge": operator.ge,
    "lt": operator.lt,
    "le": operator.le,
    "eq": operator.eq,
    "ne": operator.ne,
}
OP_TEXT = {"gt": ">", "ge": ">=", "lt": "<", "le": "<=", "eq": "==", "ne": "!="}


def emit(payload, code=0):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def number(value, field):
    try:
        result = float(str(value).replace(",", "").strip())
    except Exception:
        raise ValueError(f"{field} 不是数值: {value!r}")
    if not math.isfinite(result):
        raise ValueError(f"{field} 不是有限数: {value!r}")
    return result


def read_rows(paths):
    rows = []
    headers = None
    for path in paths:
        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                current = reader.fieldnames or []
                if not current:
                    raise ValueError(f"缺少表头: {path}")
                if headers is None:
                    headers = current
                elif current != headers:
                    raise ValueError(f"多文件表头不一致: {path}: {current} != {headers}")
                for row_no, row in enumerate(reader, 2):
                    row["_source"] = str(path)
                    row["_row"] = row_no
                    rows.append(row)
        except FileNotFoundError:
            raise ValueError(f"找不到输入文件: {path}")
    return headers or [], rows


def _clip(ids, limit):
    if limit is not None and len(ids) > limit:
        return ids[:limit], True
    return ids, False


def rule_check(args):
    headers, rows = read_rows(args.input)
    keys = [item.strip() for item in args.keys.split(",") if item.strip()]
    if not keys:
        emit({"ok": False, "errors": ["--keys 不能为空"]}, 2)
    required = keys + [args.metric]
    missing = [field for field in required if field not in headers]
    if missing:
        emit({"ok": False, "errors": [f"缺少字段: {missing}；实际表头: {headers}"]}, 2)

    groups = defaultdict(lambda: {"count": 0, "total": 0.0, "evidence": []})
    try:
        for row in rows:
            key = tuple(row[field] for field in keys)
            value = number(row[args.metric], args.metric)
            item = groups[key]
            item["count"] += 1
            item["total"] += value
            if len(item["evidence"]) < args.max_evidence:
                item["evidence"].append({"source": row["_source"], "row": row["_row"], "value": value})
    except ValueError as exc:
        emit({"ok": False, "errors": [str(exc)]}, 2)

    comparator = OPS[args.op]
    candidates, violations, compliant_splits = [], [], []
    for key, item in groups.items():
        result = {
            "key": dict(zip(keys, key)),
            "record_count": item["count"],
            "aggregate": round(item["total"], 10),
            "evidence": item["evidence"],
        }
        if item["count"] > 1:
            candidates.append(result)
        if comparator(item["total"], args.threshold):
            violations.append(result)
        elif item["count"] > 1:
            compliant_splits.append(result)

    emit({
        "ok": True,
        "mode": "aggregate_threshold",
        "rule": f"sum({args.metric}) {OP_TEXT[args.op]} {args.threshold}",
        "row_count": len(rows),
        "group_count": len(groups),
        "candidate_group_count": len(candidates),
        "violation_count": len(violations),
        "compliant_split_count": len(compliant_splits),
        "violations": violations,
        "compliant_splits": compliant_splits,
        "note": "候选多行组只用于内部核验；主结果只报告按规则聚合后的最终违规组及其源行证据",
    })


def match_condition(row, condition):
    field = condition["field"]
    op = condition["op"]
    expected = condition.get("value")
    if field not in row:
        raise ValueError(f"集合条件字段不存在: {field}")
    actual = row[field]
    if op in ("gt", "ge", "lt", "le"):
        return OPS[op](number(actual, field), number(expected, "value"))
    if op in ("eq", "ne"):
        return OPS[op](str(actual), str(expected))
    if op == "contains":
        return str(expected) in str(actual)
    if op == "not_contains":
        return str(expected) not in str(actual)
    raise ValueError(f"不支持的集合运算符: {op}")


def set_audit(args):
    headers, rows = read_rows(args.input)
    if args.id not in headers:
        emit({"ok": False, "errors": [f"缺少 id 字段: {args.id}"]}, 2)
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        definitions = spec["sets"]
        if not isinstance(definitions, dict):
            raise ValueError("spec.sets 必须是 {集合名: 条件或条件列表} 映射")
        sets = {}
        for name, conditions in definitions.items():
            if isinstance(conditions, dict):
                conditions = [conditions]
            sets[name] = {
                row[args.id]
                for row in rows
                if all(match_condition(row, condition) for condition in conditions)
            }
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        emit({"ok": False, "errors": [str(exc)]}, 2)

    limit = args.max_ids if args.max_ids > 0 else None
    intersections = {}
    names = sorted(sets)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            overlap = sets[left] & sets[right]
            ids, truncated = _clip(sorted(overlap), limit)
            intersections[f"{left}&{right}"] = {"size": len(overlap), "ids": ids, **({"ids_truncated": True} if truncated else {})}
    union = set().union(*sets.values()) if sets else set()
    union_ids, truncated = _clip(sorted(union), limit)
    set_items = {}
    for name, values in sets.items():
        ids, cut = _clip(sorted(values), limit)
        set_items[name] = {"size": len(values), "ids": ids, **({"ids_truncated": True} if cut else {})}
    emit({
        "ok": True,
        "row_count": len(rows),
        "sets": set_items,
        "intersections": intersections,
        "union": {"size": len(union), "ids": union_ids, **({"ids_truncated": True} if truncated else {})},
        "note": "重叠集合不得直接相加；交集/并集按 id 去重计算",
    })


def reconcile(args):
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        tolerance = float(args.tolerance if args.tolerance is not None else spec.get("tolerance", 1e-6))
        checks = []
        ok = True
        for claim in spec["claims"]:
            components = [number(value, "component") for value in claim["components"]]
            expected = number(claim["reported"], "reported")
            recomputed = sum(components)
            passed = abs(recomputed - expected) <= tolerance
            ok = ok and passed
            checks.append({
                "name": claim["name"],
                "reported": expected,
                "recomputed": round(recomputed, 10),
                "delta": round(expected - recomputed, 10),
                "pass": passed,
            })
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        emit({"ok": False, "errors": [str(exc)]}, 2)
    emit({"ok": ok, "tolerance": tolerance, "checks": checks}, 0 if ok else 1)


def _normalize(value):
    text = "" if value is None else str(value).strip()
    try:
        numeric = float(text.replace(",", ""))
        if math.isfinite(numeric):
            return ("number", numeric)
    except ValueError:
        pass
    return ("text", text)


def record_reconcile(args):
    """Compare two CSV extracts by stable business keys and selected fields."""
    source_headers, source_rows = read_rows([args.source])
    output_headers, output_rows = read_rows([args.output])
    keys = [item.strip() for item in args.keys.split(",") if item.strip()]
    fields = [item.strip() for item in args.fields.split(",") if item.strip()]
    if not keys or not fields:
        emit({"ok": False, "errors": ["--keys 与 --fields 不能为空"]}, 2)
    required = keys + fields
    missing = {
        "source": [field for field in required if field not in source_headers],
        "output": [field for field in required if field not in output_headers],
    }
    if any(missing.values()):
        emit({"ok": False, "errors": ["缺少字段"], "missing": missing}, 2)

    def index_rows(rows, label):
        indexed, duplicates = {}, []
        for row in rows:
            key = tuple(row[field] for field in keys)
            if key in indexed:
                duplicates.append({"key": dict(zip(keys, key)), "side": label, "row": row.get("_row")})
            else:
                indexed[key] = row
        return indexed, duplicates

    source_index, source_duplicates = index_rows(source_rows, "source")
    output_index, output_duplicates = index_rows(output_rows, "output")
    source_keys, output_keys = set(source_index), set(output_index)
    only_source = source_keys - output_keys
    only_output = output_keys - source_keys
    mismatches = []
    for key in sorted(source_keys & output_keys):
        for field in fields:
            source_kind, source_value = _normalize(source_index[key][field])
            output_kind, output_value = _normalize(output_index[key][field])
            if source_kind == output_kind == "number":
                passed = abs(source_value - output_value) <= args.tolerance
            else:
                passed = source_kind == output_kind and source_value == output_value
            if not passed:
                mismatches.append({
                    "key": dict(zip(keys, key)),
                    "field": field,
                    "source": source_index[key][field],
                    "output": output_index[key][field],
                })

    ok = not (source_duplicates or output_duplicates or only_source or only_output or mismatches)
    emit({
        "ok": ok,
        "source_rows": len(source_rows),
        "output_rows": len(output_rows),
        "duplicate_keys": source_duplicates + output_duplicates,
        "only_source": [dict(zip(keys, key)) for key in sorted(only_source)],
        "only_output": [dict(zip(keys, key)) for key in sorted(only_output)],
        "value_mismatches": mismatches,
        "tolerance": args.tolerance,
    }, 0 if ok else 1)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="evidence_audit.py",
        description="规则阈值、集合与合计/逐键对账的确定性审计（CSV 输入，输出 JSON）。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    rule = sub.add_parser("rule-check", help="按业务键聚合度量后比较阈值（总量阈值规则）")
    rule.add_argument("--input", nargs="+", required=True, help="一个或多个同表头 CSV")
    rule.add_argument("--keys", required=True, help="业务键字段，逗号分隔（复合键用 a,b）")
    rule.add_argument("--metric", required=True, help="被约束的度量字段（按业务键 SUM）")
    rule.add_argument("--op", choices=sorted(OPS), required=True, help="阈值比较符")
    rule.add_argument("--threshold", type=float, required=True)
    rule.add_argument("--max-evidence", type=int, default=50, help="每个分组最多保留的源行证据数")
    rule.set_defaults(func=rule_check)

    sets = sub.add_parser("set-audit", help="多个集合的大小、交集、并集")
    sets.add_argument("--input", nargs="+", required=True)
    sets.add_argument("--id", required=True, help="唯一记录 ID 字段")
    sets.add_argument("--spec", required=True, help="JSON: {\"sets\": {名称: {field,op,value} 或 [...]}}")
    sets.add_argument("--max-ids", type=int, default=500, help="每个集合/交集最多输出的 id 数（0 不限制）")
    sets.set_defaults(func=set_audit)

    totals = sub.add_parser("reconcile", help="合计 = 分项之和")
    totals.add_argument("--spec", required=True, help="JSON: {\"tolerance\": 0.01, \"claims\": [{name,reported,components}]}")
    totals.add_argument("--tolerance", type=float, default=None, help="覆盖 spec 中的容差")
    totals.set_defaults(func=reconcile)

    records = sub.add_parser("record-reconcile", help="按稳定业务键逐字段比较源表与产物 CSV")
    records.add_argument("--source", required=True)
    records.add_argument("--output", required=True)
    records.add_argument("--keys", required=True)
    records.add_argument("--fields", required=True)
    records.add_argument("--tolerance", type=float, default=1e-6)
    records.set_defaults(func=record_reconcile)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (OSError, ValueError) as exc:
        emit({"ok": False, "errors": [str(exc)]}, 2)


if __name__ == "__main__":
    main()

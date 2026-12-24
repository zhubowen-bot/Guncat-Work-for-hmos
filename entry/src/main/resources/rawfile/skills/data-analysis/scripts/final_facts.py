#!/usr/bin/env python3
"""校验多产物指标的四层一致性，并生成唯一允许复制的最终数字摘要。

四层：权威源值 -> 规范计算值 -> 最终产物回读值 -> 摘要值。
注册表 schema（metric_registry.json）：
{
  "metrics": [{
    "metric_id": "primary_metric",
    "label": "主指标",
    "authority": "source_field",        // source_field 或 derived
    "formula": "",                      // authority=derived 时必填且非空
    "source_value": 12345,              // 源表直接字段值；derived 时填与 computed 相同的规范值
    "computed_value": 12345,
    "artifact_value": 12345,            // 从最终文件重新打开回读的值
    "value": 12345,                     // 最终答案要引用的值
    "unit": "元",
    "period": "2024-01..2024-12",
    "source": "源表.xlsx!汇总!B2",
    "artifact_source": "report.xlsx!Dashboard!B4（回读）",
    "tolerance": 0
  }]
}

规则：
  - authority=source_field：以 source_value 为锚点，四层必须一致（数值按 tolerance，文本去空白后全等）。
  - authority=derived：以 computed_value 为锚点，四层必须一致，且必须写 formula。
  - 文本指标（如 Top 城市）同样逐层比较；数值必须是有限数。
  - 缺字段、重复 metric_id、非有限数、层间不一致都返回退出码 2，不输出摘要。
输出：Markdown 表格（默认）或 JSON；最终回复中的关键数字只能逐项复制该输出。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path


def fail(message):
    print(json.dumps({"ok": False, "error": message}, ensure_ascii=False, indent=2))
    raise SystemExit(2)


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def equal(left, right, tolerance):
    if finite_number(left) and finite_number(right):
        return abs(float(left) - float(right)) <= tolerance
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    return str(left).strip() == str(right).strip()


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

REQUIRED = (
    "metric_id", "label", "authority", "source_value", "computed_value",
    "artifact_value", "value", "unit", "period", "source", "artifact_source",
)


def validate_registry(payload):
    """返回 (metrics, errors)。"""
    errors = []
    if not isinstance(payload, dict):
        return [], ["注册表顶层必须是 JSON 对象"]
    metrics = payload.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        return [], ["metrics 必须是非空数组"]
    indexed = {}
    for index, metric in enumerate(metrics, 1):
        if not isinstance(metric, dict):
            errors.append(f"metrics[{index}] 必须是对象")
            continue
        missing = [field for field in REQUIRED if field not in metric]
        if missing:
            errors.append(f"metric {index} 缺少字段: {missing}")
            continue
        metric_id = str(metric["metric_id"]).strip()
        if not metric_id or metric_id in indexed:
            errors.append(f"metric_id 必须唯一且非空: {metric_id!r}")
            continue
        authority = metric["authority"]
        if authority not in ("source_field", "derived"):
            errors.append(f"{metric_id}: authority 必须是 source_field 或 derived")
            continue
        if authority == "derived" and not str(metric.get("formula", "")).strip():
            errors.append(f"{metric_id}: derived 指标必须填写 formula")
        tolerance = metric.get("tolerance", 0)
        if not finite_number(tolerance) or tolerance < 0:
            errors.append(f"{metric_id}: tolerance 必须是有限非负数")
            continue
        for field in ("label", "unit", "period", "source", "artifact_source"):
            if not str(metric[field]).strip():
                errors.append(f"{metric_id}: {field} 不能为空")
        layers = [
            ("source_value", metric["source_value"]),
            ("computed_value", metric["computed_value"]),
            ("artifact_value", metric["artifact_value"]),
            ("value", metric["value"]),
        ]
        bad_float = False
        for field, value in layers:
            if isinstance(value, float) and not math.isfinite(value):
                errors.append(f"{metric_id}: {field} 不是有限数")
                bad_float = True
        if bad_float:
            continue
        anchor_name = "source_value" if authority == "source_field" else "computed_value"
        anchor = metric[anchor_name]
        for field, value in layers:
            if not equal(anchor, value, float(tolerance)):
                errors.append(
                    f"{metric_id}: 跨层不一致（锚点 {anchor_name}={anchor!r}, {field}={value!r}, tolerance={tolerance}）"
                )
        indexed[metric_id] = metric
    return metrics, errors


def render_markdown(metrics):
    lines = [
        "| 指标 | 期间/范围 | 值 | 单位 | 权威来源 | 最终产物回读来源 |",
        "|---|---|---:|---|---|---|",
    ]
    for metric in metrics:
        value = metric["value"]
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        lines.append(
            f"| {metric['label']} | {metric['period']} | {value} | "
            f"{metric['unit']} | {metric['source']} | {metric['artifact_source']} |"
        )
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(
        description="校验多产物指标注册表（源值/计算值/产物回读值/摘要值一致），并生成唯一数字摘要。",
        epilog="示例: python3 final_facts.py --registry metric_registry.json [--ids 总销售额,转化率]",
    )
    parser.add_argument("--registry", required=True, help="metric_registry.json 路径")
    parser.add_argument("--ids", default="", help="只输出这些 metric_id（逗号分隔）；默认全部")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--output", help="可选：把摘要写入文件")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        payload = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"无法读取注册表: {exc}")
    metrics, errors = validate_registry(payload)
    if errors:
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 2
    indexed = {str(m["metric_id"]).strip(): m for m in metrics}
    ids = [item.strip() for item in args.ids.split(",") if item.strip()]
    unknown = [item for item in ids if item not in indexed]
    if unknown:
        print(json.dumps({"ok": False, "error": f"未知 metric_id: {unknown}"}, ensure_ascii=False, indent=2))
        return 2
    selected = [indexed[item] for item in ids] if ids else metrics
    if args.format == "json":
        text = json.dumps({"ok": True, "metrics": selected}, ensure_ascii=False, indent=2)
    else:
        text = render_markdown(selected)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""产品优先级复算 CLI：按完整输入复算 RICE、ICE 或加权评分，不补默认值。

读取 UTF-8 CSV（必需列 item；其他列由方法决定），输出带 score、rank 的排序结果。
支持 CSV / Markdown / JSON 三种输出；只做机械计算，不判断输入证据是否可靠。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

METHOD_COLUMNS = {
    "rice": ("item", "reach", "impact", "confidence", "effort"),
    "ice": ("item", "impact", "confidence", "ease"),
}
RESERVED_COLUMNS = ("score", "rank")
TIE_BREAK_NOTE = "同分按输入行顺序排列；微小分差不应被解读为强排序。"


class InputError(ValueError):
    """输入数据不合法，向用户输出可读错误。"""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def parse_number(raw: str | None, row_number: int, column: str) -> Decimal:
    try:
        value = Decimal((raw or "").strip())
    except (InvalidOperation, AttributeError):
        raise InputError(f"第 {row_number} 行的 {column} 不是有效数字：{raw!r}") from None
    if not value.is_finite():
        raise InputError(f"第 {row_number} 行的 {column} 必须是有限数字")
    return value


def parse_weights(raw: str | None) -> dict[str, Decimal]:
    if not raw:
        raise InputError("weighted 方法必须显式提供 --weights，例如 value=0.5,confidence=0.3,ease=0.2")
    weights: dict[str, Decimal] = {}
    for part in raw.split(","):
        if "=" not in part:
            raise InputError(f"权重格式错误：{part!r}；应为 字段=权重，多个用逗号分隔")
        name, value_raw = (piece.strip() for piece in part.split("=", 1))
        if not name:
            raise InputError(f"权重字段名不能为空：{part!r}")
        if name in ("item", *RESERVED_COLUMNS):
            raise InputError(f"权重字段不能使用保留列：{name!r}")
        if name in weights:
            raise InputError(f"权重字段重复：{name!r}")
        value = parse_number(value_raw, 0, f"weight:{name}")
        if value <= 0:
            raise InputError(f"权重必须大于 0：{name}={value}")
        weights[name] = value
    total = sum(weights.values(), Decimal("0"))
    if not math.isclose(float(total), 1.0, rel_tol=0.0, abs_tol=1e-9):
        raise InputError(f"权重之和必须等于 1，当前为 {total}")
    return weights


def validate_headers(fieldnames: list[str] | None, required: tuple[str, ...] | list[str]) -> None:
    if not fieldnames:
        raise InputError("CSV 缺少表头")
    if any(name is None for name in fieldnames):
        raise InputError("CSV 表头含空列名，请检查多余的逗号")
    normalized = [str(name).strip() for name in fieldnames]
    if len(set(normalized)) != len(normalized):
        duplicates = sorted({name for name in normalized if normalized.count(name) > 1})
        raise InputError("CSV 表头存在重复列名：" + "、".join(duplicates))
    missing = [name for name in required if name not in normalized]
    if missing:
        missing_text = ", ".join(missing)
        header_text = ", ".join(normalized)
        raise InputError(f"CSV 缺少必要列：{missing_text}（当前表头：{header_text}）")
    reserved = [name for name in RESERVED_COLUMNS if name in normalized]
    if reserved:
        raise InputError(f"输入 CSV 不得包含保留列：{', '.join(reserved)}；score 与 rank 由脚本计算")


def compute(method: str, row: dict[str, str], row_number: int, weights: dict[str, Decimal]) -> Decimal:
    if not (row.get("item") or "").strip():
        raise InputError(f"第 {row_number} 行 item 为空")

    if method == "rice":
        reach = parse_number(row.get("reach"), row_number, "reach")
        impact = parse_number(row.get("impact"), row_number, "impact")
        confidence = parse_number(row.get("confidence"), row_number, "confidence")
        effort = parse_number(row.get("effort"), row_number, "effort")
        if reach < 0 or impact < 0:
            raise InputError(f"第 {row_number} 行 reach 与 impact 不能为负")
        if not Decimal("0") <= confidence <= Decimal("1"):
            raise InputError(f"第 {row_number} 行 confidence 必须在 0 到 1 之间，不接受百分数写法（如 80% 应写 0.8）")
        if effort <= 0:
            raise InputError(f"第 {row_number} 行 effort 必须大于 0")
        return reach * impact * confidence / effort

    if method == "ice":
        impact = parse_number(row.get("impact"), row_number, "impact")
        confidence = parse_number(row.get("confidence"), row_number, "confidence")
        ease = parse_number(row.get("ease"), row_number, "ease")
        if impact < 0 or ease < 0:
            raise InputError(f"第 {row_number} 行 impact 与 ease 不能为负")
        if not Decimal("0") <= confidence <= Decimal("1"):
            raise InputError(f"第 {row_number} 行 confidence 必须在 0 到 1 之间，不接受百分数写法（如 80% 应写 0.8）")
        return impact * confidence * ease

    score = Decimal("0")
    for column, weight in weights.items():
        score += parse_number(row.get(column), row_number, column) * weight
    return score


def format_score(score: Decimal) -> str:
    text = format(score.normalize(), "f")
    return "0" if text in ("-0", "-0.0") else text


def md_escape(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def render_csv(fieldnames: list[str], ranked: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    for row in ranked:
        writer.writerow(row)
    return buffer.getvalue()


def render_markdown(method: str, columns: list[str], ranked: list[dict[str, str]]) -> str:
    label = {"rice": "RICE", "ice": "ICE", "weighted": "加权评分"}[method]
    lines = [f"# 优先级排序（{label}）", ""]
    header = ["排名", "事项", *columns, "得分"]
    lines.append("| " + " | ".join(md_escape(cell) for cell in header) + " |")
    lines.append("| " + " | ".join("---" for _ in header) + " |")
    for row in ranked:
        cells = [row["rank"], row["item"], *(row[c] for c in columns), row["score"]]
        lines.append("| " + " | ".join(md_escape(cell) for cell in cells) + " |")
    lines.append("")
    lines.append(f"> 说明：{TIE_BREAK_NOTE} 脚本只复算输入，不判断输入证据是否可靠，也不替代硬约束与依赖判断。")
    return "\n".join(lines) + "\n"


def render_json(method: str, columns: list[str], ranked: list[dict[str, str]], weights: dict[str, Decimal]) -> str:
    payload = {
        "method": method,
        "columns": columns,
        "weights": {name: float(value) for name, value in weights.items()} if weights else None,
        "tie_break": TIE_BREAK_NOTE,
        "rows": [{key: value for key, value in row.items()} for row in ranked],  # score 为十进制字符串，避免浮点误差
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="score_priorities.py",
        description="按完整输入复算产品优先级（RICE / ICE / 加权评分）；不补默认值，也不判断输入证据是否可靠。",
        epilog="示例：python3 score_priorities.py priorities.csv --method rice --format markdown",
    )
    parser.add_argument("csv_file", type=Path, help="输入 CSV（UTF-8，可带 BOM；必需列 item，其余列随方法而定）")
    parser.add_argument("--method", required=True, choices=("rice", "ice", "weighted"), help="评分方法")
    parser.add_argument("--weights", help="weighted 方法必填：字段=权重，逗号分隔，权重均为正且和为 1，例如 value=0.5,confidence=0.3,ease=0.2")
    parser.add_argument("--format", choices=("csv", "markdown", "json"), default="csv", help="输出格式（默认 csv）")
    parser.add_argument("--output", type=Path, help="输出文件；不提供时写到 stdout")
    parser.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件；不能覆盖输入文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    try:
        if not args.csv_file.is_file():
            raise InputError(f"输入 CSV 不存在：{args.csv_file}")
        if args.output:
            if args.output.resolve() == args.csv_file.resolve():
                raise InputError("输出文件不能与输入文件相同")
            if args.output.exists() and not args.force:
                raise InputError(f"输出文件已存在：{args.output}；如需覆盖请显式提供 --force")
        weights = parse_weights(args.weights) if args.method == "weighted" else {}
        if args.method != "weighted" and args.weights:
            raise InputError("--weights 只适用于 --method weighted；rice/ice 的公式已固定")
        with args.csv_file.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            required: tuple[str, ...] | list[str] = ("item", *weights.keys()) if args.method == "weighted" else METHOD_COLUMNS[args.method]
            validate_headers(reader.fieldnames, required)
            rows = list(reader)
        if not rows:
            raise InputError("CSV 没有数据行")
        fieldnames = [str(name).strip() for name in (reader.fieldnames or [])]
        # DictReader 以原始表头为 key；若表头含首尾空格，统一成去空格后的列名。
        cleaned_rows: list[dict[str, str]] = []
        for row_index, row in enumerate(rows, start=2):
            if None in row:
                raise InputError(f"第 {row_index} 行字段数多于表头，请检查多余的逗号或未加引号的逗号")
            if all(value is None or str(value).strip() == "" for value in row.values()):
                continue
            cleaned_rows.append({str(key).strip(): (value.strip() if isinstance(value, str) else value) for key, value in row.items()})
        if not cleaned_rows:
            raise InputError("CSV 没有有效数据行")

        scored: list[tuple[Decimal, int, dict[str, str]]] = []
        for index, row in enumerate(cleaned_rows, start=1):
            if not (row.get("item") or "").strip():
                raise InputError(f"第 {index + 1} 行 item 为空")
            score = compute(args.method, row, index + 1, weights)
            scored.append((score, index, row))
        scored.sort(key=lambda item: (-item[0], item[1]))

        ranked: list[dict[str, str]] = []
        for rank, (score, _index, row) in enumerate(scored, start=1):
            output_row = {key: (row.get(key) or "").strip() for key in fieldnames}
            output_row["score"] = format_score(score)
            output_row["rank"] = str(rank)
            ranked.append(output_row)
        input_columns = [name for name in fieldnames if name not in ("item", *RESERVED_COLUMNS)]

        if args.format == "csv":
            text = render_csv([*fieldnames, "score", "rank"], ranked)
        elif args.format == "markdown":
            text = render_markdown(args.method, input_columns, ranked)
        else:
            text = render_json(args.method, input_columns, ranked, weights)

        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (OSError, csv.Error) as exc:
        print(f"ERROR: 读写 CSV 失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

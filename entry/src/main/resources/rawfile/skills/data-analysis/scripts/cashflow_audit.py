#!/usr/bin/env python3
"""机械审计现金流量表 XLSX 中各活动小计、净额与现金期末额恒等式。

检查（按 sheet 扫描“项目/本期金额”表头，取各活动区块）：
  - 现金流入小计 == 所属流入各明细行之和
  - 现金流出小计 == 所属流出各明细行之和
  - 活动现金流量净额 == 流入小计(重算) - 流出小计(重算)
  - 现金及现金等价物净增加额 == 经营活动净额 + 投资活动净额 + 筹资活动净额（若存在）
  - 期末现金及现金等价物余额 == 期初余额 + 净增加额（若存在）

用 openpyxl 读取 .xlsx/.xlsm（设备与主机均内置）；失败项在 anomalies 中逐项列出。
用法: python3 cashflow_audit.py 现金流量表.xlsx --output audit.json --markdown-output anomalies.md
退出码 0=审计完成（有无异常看 anomaly_count），1=输入错误/无法审计。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

try:
    from openpyxl import load_workbook
except ImportError as exc:  # pragma: no cover
    print(f"FAIL: 需要 openpyxl: {exc}", file=sys.stderr)
    sys.exit(1)


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SECTION = re.compile(r"(经营|投资|筹资).{0,12}活动.*现金流量")
INFLOW = re.compile(r"现金流入小计|cash\s+inflow\s+subtotal", re.I)
OUTFLOW = re.compile(r"现金流出小计|cash\s+outflow\s+subtotal", re.I)
NET = re.compile(r"活动产生的现金流量净额|net\s+cash\s+flow", re.I)
TOTAL_NET = re.compile(r"现金及现金等价物净增加额|现金净增加额|net\s+increase\s+in\s+cash", re.I)
BEGIN_CASH = re.compile(r"期初现金及现金等价物余额|期初现金余额|cash\s+.*beginning", re.I)
END_CASH = re.compile(r"期末现金及现金等价物余额|期末现金余额|cash\s+.*end(?:ing)?\s+of\s+(?:the\s+)?period", re.I)
PERIOD = re.compile(r"(?:年度\s*[:：]?\s*)?(\d{4})")
HEADER_STOP = re.compile(r"^(项目|item|行次|附注|本期金额|上期金额|本年金额|上年金额|期末余额|期初余额)", re.I)


def _number(value: object) -> float:
    if value is None or (isinstance(value, str) and value.strip() in {"", "-", "—", "–"}):
        return 0.0
    if isinstance(value, bool):
        raise ValueError("布尔值不能作为金额")
    try:
        result = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无法解析金额 {value!r}") from exc
    if not math.isfinite(result):
        raise ValueError("金额不是有限数")
    return result


def _rows_from_sheet(ws) -> list[list[object]]:
    rows = []
    for row in ws.iter_rows(values_only=True):
        rows.append(list(row))
    while rows and not any(cell not in (None, "") for cell in rows[-1]):
        rows.pop()
    return rows


def _find_columns(rows: list[list[object]]) -> tuple[int, int]:
    for row in rows[:12]:
        labels = {str(value or "").strip(): idx for idx, value in enumerate(row)}
        label_col = next(
            (idx for text, idx in labels.items() if text in {"项目", "Item", "ITEM"}), None
        )
        value_col = next(
            (idx for text, idx in labels.items()
             if text in {"本期金额", "本期数", "本期发生额", "Current period", "Current Period"}),
            None,
        )
        if label_col is not None and value_col is not None:
            return label_col, value_col
    raise ValueError("找不到“项目/本期金额”表头")


def _period(rows: list[list[object]], sheet_title: str = "") -> str:
    """从 sheet 名或表头前几行的标签文字中提取年份（避免把金额数字误当年份）。"""
    texts = [str(sheet_title or "")]
    for row in rows[:8]:
        for value in row[:3]:
            if isinstance(value, str) and value.strip():
                texts.append(value.strip())
    for text in texts:
        match = re.search(r"((?:19|20)\d{2})\s*年?", text)
        if match:
            return match.group(1)
    return ""


def _cell(row, col):
    return row[col] if col < len(row) else None


def audit_cashflow(path: Path, tolerance: float = 0.01) -> dict:
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("cashflow_audit 仅直接支持 .xlsx/.xlsm")
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except Exception as exc:
        raise ValueError(f"无法打开工作簿: {exc}") from exc
    checks: list[dict] = []
    anomalies: list[dict] = []
    skipped: list[str] = []
    try:
        for ws in wb.worksheets:
            rows = _rows_from_sheet(ws)
            if not rows:
                continue
            try:
                label_col, value_col = _find_columns(rows)
            except ValueError:
                skipped.append(ws.title)
                continue
            period = _period(rows, ws.title)
            labels = [str(_cell(row, label_col) or "").strip() for row in rows]
            value = [row[value_col] if value_col < len(row) else None for row in rows]

            section_starts: list[tuple[int, str]] = []
            for idx, label in enumerate(labels):
                match = SECTION.search(label)
                if match and (("：" in label) or (":" in label) or label.startswith(("一、", "二、", "三、"))):
                    if not section_starts or section_starts[-1][0] != idx:
                        section_starts.append((idx, match.group(1)))

            section_net: dict[str, float] = {}
            for pos, (start, section) in enumerate(section_starts):
                end = section_starts[pos + 1][0] if pos + 1 < len(section_starts) else len(rows)
                inflow_idx = next((i for i in range(start + 1, end) if INFLOW.search(labels[i])), None)
                outflow_idx = next((i for i in range(start + 1, end) if OUTFLOW.search(labels[i])), None)
                net_idx = next((i for i in range(start + 1, end) if NET.search(labels[i])), None)

                inflow_value = None
                outflow_value = None
                if inflow_idx is not None:
                    components = [_number(value[i]) for i in range(start + 1, inflow_idx) if labels[i]]
                    recomputed = sum(components)
                    source = _number(value[inflow_idx])
                    check = _check(ws.title, period, section, "现金流入小计", inflow_idx + 1, source, recomputed, tolerance)
                    checks.append(check)
                    if check["status"] == "FAIL":
                        anomalies.append(check)
                    inflow_value = recomputed
                if outflow_idx is not None and inflow_idx is not None:
                    components = [_number(value[i]) for i in range(inflow_idx + 1, outflow_idx) if labels[i]]
                    recomputed = sum(components)
                    source = _number(value[outflow_idx])
                    check = _check(ws.title, period, section, "现金流出小计", outflow_idx + 1, source, recomputed, tolerance)
                    checks.append(check)
                    if check["status"] == "FAIL":
                        anomalies.append(check)
                    outflow_value = recomputed
                if net_idx is not None and inflow_value is not None and outflow_value is not None:
                    recomputed = inflow_value - outflow_value
                    source = _number(value[net_idx])
                    check = _check(ws.title, period, section, "活动现金流量净额", net_idx + 1, source, recomputed, tolerance)
                    checks.append(check)
                    if check["status"] == "FAIL":
                        anomalies.append(check)
                    section_net[section] = recomputed

            total_net_idx = next((i for i, label in enumerate(labels) if TOTAL_NET.search(label)), None)
            if total_net_idx is not None and len(section_net) >= 2:
                recomputed = sum(section_net.values())
                source = _number(value[total_net_idx])
                check = _check(ws.title, period, "全部活动", "现金及现金等价物净增加额", total_net_idx + 1, source, recomputed, tolerance)
                checks.append(check)
                if check["status"] == "FAIL":
                    anomalies.append(check)
            begin_idx = next((i for i, label in enumerate(labels) if BEGIN_CASH.search(label)), None)
            end_idx = next((i for i, label in enumerate(labels) if END_CASH.search(label)), None)
            if begin_idx is not None and end_idx is not None and total_net_idx is not None:
                recomputed = _number(value[begin_idx]) + _number(value[total_net_idx])
                source = _number(value[end_idx])
                check = _check(ws.title, period, "全部活动", "期末现金及现金等价物余额", end_idx + 1, source, recomputed, tolerance)
                checks.append(check)
                if check["status"] == "FAIL":
                    anomalies.append(check)
    finally:
        wb.close()

    return {
        "generated_by": "cashflow_audit.py",
        "source_path": str(path.resolve()),
        "checks": checks,
        "anomalies": anomalies,
        "check_count": len(checks),
        "anomaly_count": len(anomalies),
        "skipped_sheets": skipped,
        "anomaly_markdown": _anomaly_markdown(anomalies),
        "note": "异常须同时保留源表原值、按明细重算值、差异与本题采用口径；不得静默修正汇总行",
    }


def _format_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}"
    return f"{value:,.2f}"


def _anomaly_markdown(anomalies: list[dict]) -> str:
    lines = [
        "| 期间 | 活动 | 恒等式 | 源表值 | 重算值 | 差异 |",
        "|---|---|---|---:|---:|---:|",
    ]
    for item in anomalies:
        lines.append(
            "| {period} | {section} | {relation} | {source} | {recomputed} | {difference} |".format(
                period=item["period"] or item["sheet"],
                section=item["section"],
                relation=item["relation"],
                source=_format_number(item["source_value"]),
                recomputed=_format_number(item["recomputed_value"]),
                difference=_format_number(item["difference"]),
            )
        )
    return "\n".join(lines)


def _check(sheet, period, section, relation, row, source, recomputed, tolerance) -> dict:
    difference = recomputed - source
    return {
        "sheet": sheet,
        "period": period,
        "section": section,
        "relation": relation,
        "row": row,
        "source_value": source,
        "recomputed_value": recomputed,
        "difference": difference,
        "status": "PASS" if abs(difference) <= tolerance else "FAIL",
    }


def build_parser():
    parser = argparse.ArgumentParser(
        description="审计现金流量表 xlsx 的活动小计、净额、总净额与期末现金恒等式。",
        epilog="示例: python3 cashflow_audit.py 现金流量表.xlsx --output audit.json --markdown-output anomalies.md",
    )
    parser.add_argument("source", help="现金流量表 .xlsx/.xlsm")
    parser.add_argument("--output", help="JSON 审计结果输出路径")
    parser.add_argument("--markdown-output", help="异常表 Markdown 输出路径（最终答案须原样包含）")
    parser.add_argument("--tolerance", type=float, default=0.01, help="容差，默认 0.01")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = audit_cashflow(Path(args.source), args.tolerance)
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    if args.markdown_output:
        Path(args.markdown_output).write_text(result["anomaly_markdown"] + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

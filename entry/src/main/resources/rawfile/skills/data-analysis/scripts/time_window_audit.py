#!/usr/bin/env python3
"""直接读取源表时间列，判定时间区间语义（点事件 / 互不重叠 / 重叠 / 累计快照）。

审计结果来自源表逐行记录，而不是模型手抄的日期列表。仅依赖 Python 标准库。
支持 .xlsx / .xlsm / .csv。开始、结束列按表头名称指定；只给 --start-column 时视为单日点事件。

判定规则（对去重后的区间集合）：
  - 每个区间 start == end                         -> point_events（点事件）
  - 任意两区间不重叠                                 -> non_overlapping_periods（互不重叠期间）
  - 存在重叠，且所有区间共享同一开始日或彼此嵌套     -> cumulative_snapshots（累计截至快照）
  - 其他重叠                                        -> overlapping_periods（重叠期间）

只有 point_events 或 non_overlapping_periods 才能直接做环比、前后对比或日均变化；
overlapping_periods / cumulative_snapshots 只能报告各区间覆盖范围与静态结构。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
XLSX_SUFFIXES = {".xlsx", ".xlsm"}
SUPPORTED_SUFFIXES = XLSX_SUFFIXES | {".csv"}

TYPE_EXPLANATIONS = {
    "point_events": "每条记录是单日/单点事件；可按日聚合，构造环比、前后对比和日均变化。",
    "non_overlapping_periods": "各期间互不重叠；可按对应期间聚合比较，但须检查各期长度是否可比。",
    "overlapping_periods": "区间存在重叠；不得拆成独立单日、按开始/结束日相加或用于动作前后归因，只能报告覆盖范围与静态结构。",
    "cumulative_snapshots": "区间共享起点或彼此嵌套，属累计截至快照；不得拆成独立单日或按期间相加，只能报告覆盖范围与静态结构。",
    "unknown": "无法判定时间语义；只报告原始记录与区间，不构造环比或前后对比。",
}


def _column_number(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref.upper())
    if not letters:
        raise ValueError(f"非法单元格引用: {ref}")
    value = 0
    for char in letters.group(0):
        value = value * 26 + ord(char) - 64
    return value


def _xlsx_rows(path: Path, sheet_name: str) -> list[dict[int, object]]:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"无法打开工作簿（非有效 xlsx 或已加密）: {path.name}: {exc}") from exc
    with archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", NS):
                shared.append("".join(node.text or "" for node in item.findall(".//m:t", NS)))

        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels.findall("r:Relationship", REL_NS)
        }
        sheet_path = ""
        names = []
        for sheet in workbook.findall("m:sheets/m:sheet", NS):
            names.append(sheet.attrib.get("name", ""))
            if sheet.attrib.get("name") == sheet_name:
                target = targets.get(sheet.attrib.get(RID, ""), "")
                if not target:
                    raise ValueError(f"sheet {sheet_name!r} 缺少关系目标")
                target = target.lstrip("/")
                sheet_path = target if target.startswith("xl/") else "xl/" + target
                break
        if not sheet_path:
            raise ValueError(f"找不到 sheet={sheet_name!r}；可用 sheet: {names}")

        root = ET.fromstring(archive.read(sheet_path))
        rows: list[dict[int, object]] = []
        for row in root.findall(".//m:sheetData/m:row", NS):
            row_no = int(row.attrib.get("r") or len(rows) + 1)
            while len(rows) < row_no - 1:
                rows.append({})
            values: dict[int, object] = {}
            for cell in row.findall("m:c", NS):
                ref = cell.attrib.get("r", "")
                col = _column_number(ref)
                cell_type = cell.attrib.get("t", "")
                if cell_type == "inlineStr":
                    value: object = "".join(
                        node.text or "" for node in cell.findall(".//m:t", NS)
                    )
                else:
                    node = cell.find("m:v", NS)
                    raw = "" if node is None else node.text or ""
                    if cell_type == "s" and raw:
                        value = shared[int(raw)]
                    elif cell_type in {"str", "e"}:
                        value = raw
                    elif raw == "":
                        value = ""
                    else:
                        try:
                            value = float(raw)
                        except ValueError:
                            value = raw
                values[col] = value
            if len(rows) == row_no - 1:
                rows.append(values)
            else:
                rows[row_no - 1] = values
        return rows


def xlsx_sheet_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        return [
            sheet.attrib.get("name", "")
            for sheet in workbook.findall("m:sheets/m:sheet", NS)
        ]


def _csv_rows(path: Path) -> list[dict[int, object]]:
    last_error = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return [
                    {idx + 1: value for idx, value in enumerate(row)}
                    for row in csv.reader(handle)
                ]
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
    raise ValueError(f"CSV 编码无法识别（已尝试 utf-8/gb18030）: {last_error}")


def _as_date(value: object) -> date:
    if isinstance(value, bool):
        raise ValueError(f"无法解析日期: {value!r}")
    if isinstance(value, (int, float)):
        if not (1 <= float(value) <= 2958465):
            raise ValueError(f"日期序列号超出 Excel 范围: {value!r}")
        return date(1899, 12, 30) + timedelta(days=int(value))
    text = str(value or "").strip()
    if not text:
        raise ValueError("日期为空")
    for candidate in (text, text[:10], text[:7]):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日", "%Y年%m月", "%Y-%m"):
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            pass
    for pattern in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    raise ValueError(f"无法解析日期: {text!r}")


def derive_type(intervals: list[tuple[date, date]]) -> str:
    unique = sorted(set(intervals))
    if not unique:
        return "unknown"
    if all(start == end for start, end in unique):
        return "point_events"
    overlaps = any(
        max(left[0], right[0]) <= min(left[1], right[1])
        for idx, left in enumerate(unique)
        for right in unique[idx + 1 :]
    )
    if not overlaps:
        return "non_overlapping_periods"
    starts = {start for start, _ in unique}
    nested = all(
        (left[0] <= right[0] and left[1] >= right[1])
        or (right[0] <= left[0] and right[1] >= left[1])
        for idx, left in enumerate(unique)
        for right in unique[idx + 1 :]
    )
    if len(starts) == 1 or nested:
        return "cumulative_snapshots"
    return "overlapping_periods"


def audit_source(
    source: Path,
    sheet: str,
    header_row: int,
    start_column: str,
    end_column: str | None = None,
    *,
    max_records: int | None = 5000,
) -> dict:
    """读取 source 的时间列并返回审计字典；end_column 缺省时等同 start_column（点事件）。"""
    source = Path(source)
    end_column = end_column or start_column
    suffix = source.suffix.lower()
    if suffix in XLSX_SUFFIXES:
        rows = _xlsx_rows(source, sheet)
    elif suffix == ".csv":
        rows = _csv_rows(source)
    else:
        raise ValueError("time_window_audit 仅直接支持 .xlsx/.xlsm/.csv；旧格式先无损转换")
    if header_row < 1 or header_row > len(rows):
        raise ValueError(f"header_row={header_row} 超出有效范围（1..{len(rows)}）")

    header = {
        str(value).strip(): col
        for col, value in rows[header_row - 1].items()
        if str(value).strip()
    }
    if start_column not in header:
        raise ValueError(f"找不到时间列 {start_column!r}；实际表头={sorted(header)}")
    if end_column not in header:
        raise ValueError(f"找不到时间列 {end_column!r}；实际表头={sorted(header)}")
    start_col, end_col = header[start_column], header[end_column]

    evidence: list[dict] = []
    intervals: list[tuple[date, date]] = []
    for row_no, row in enumerate(rows[header_row:], start=header_row + 1):
        raw_start, raw_end = row.get(start_col, ""), row.get(end_col, "")
        if str(raw_start).strip() == "" and str(raw_end).strip() == "":
            continue
        try:
            start, end = _as_date(raw_start), _as_date(raw_end)
        except ValueError as exc:
            raise ValueError(f"第 {row_no} 行: {exc}") from exc
        if start > end:
            raise ValueError(f"第 {row_no} 行: start {start} 晚于 end {end}")
        intervals.append((start, end))
        evidence.append({"row": row_no, "start": start.isoformat(), "end": end.isoformat()})

    if not intervals:
        raise ValueError("指定时间列没有有效记录")
    derived = derive_type(intervals)
    is_point = all(start == end for start, end in intervals)
    result = {
        "generated_by": "time_window_audit.py",
        "source_path": str(source.resolve()),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "sheet": sheet if suffix in XLSX_SUFFIXES else None,
        "header_row": header_row,
        "start_column": start_column,
        "end_column": end_column,
        "single_column_mode": end_column == start_column,
        "record_count": len(intervals),
        "unique_interval_count": len(set(intervals)),
        "min_date": min(start for start, _ in intervals).isoformat(),
        "max_date": max(end for _, end in intervals).isoformat(),
        "derived_type": derived,
        "type_explanation": TYPE_EXPLANATIONS[derived],
        "can_compare": derived in {"point_events", "non_overlapping_periods"},
        "intervals": evidence if max_records is None else evidence[:max_records],
    }
    if max_records is not None and len(evidence) > max_records:
        result["intervals_truncated"] = True
        result["intervals_note"] = f"仅展示前 {max_records} 条；record_count 为全量计数"
    return result


def build_parser():
    parser = argparse.ArgumentParser(
        description="直接读取 CSV/XLSX 的时间列并判定区间语义（点事件/互不重叠/重叠/累计快照）。",
        epilog="示例: python3 time_window_audit.py data.xlsx --sheet 明细 --start-column 开始日期 --end-column 结束日期",
    )
    parser.add_argument("source", help="CSV/XLSX/XLSM 源文件路径")
    parser.add_argument("--sheet", default="Sheet1", help="xlsx sheet 名称（默认 Sheet1，仅 xlsx 使用）")
    parser.add_argument("--header-row", type=int, default=1, help="表头所在行号，1 起（默认 1）")
    parser.add_argument("--start-column", required=True, help="开始日期列的表头名；单日期列时即日期列")
    parser.add_argument("--end-column", default=None, help="结束日期列的表头名；省略时按单日点事件处理")
    parser.add_argument("--max-records", type=int, default=5000, help="输出 intervals 明细上限（默认 5000，0 表示不限制）")
    parser.add_argument("--output", help="可选：同时把 JSON 写入该文件")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = audit_source(
            Path(args.source), args.sheet, args.header_row,
            args.start_column, args.end_column,
            max_records=None if args.max_records == 0 else args.max_records,
        )
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

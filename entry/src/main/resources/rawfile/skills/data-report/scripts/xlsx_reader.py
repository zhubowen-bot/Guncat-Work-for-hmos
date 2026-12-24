#!/usr/bin/env python3
"""xlsx_reader.py — 读取与体检 xlsx/xlsm/csv/tsv（纯标准库 + openpyxl，不依赖 pandas）。

Step 1 必跑：
  python3 xlsx_reader.py data.xlsx --inspect
输出 JSON：sheet_dims / column_info / data_traps（每条带 suggested_read_code）/
previews / profile_scope / load_spec / next_action。

写完分析脚本首跑前可预校验列名：
  python3 xlsx_reader.py data.xlsx --validate-columns 销售额 区域 日期

其他：
  python3 xlsx_reader.py data.csv --inspect [--encoding gbk] [--sheet Sheet1]
  python3 xlsx_reader.py data.xlsx --sheet 明细 --inspect

支持的格式：.xlsx / .xlsm / .csv / .tsv。.xls 请先另存为 .xlsx；
PDF/DOCX/图片/数据库/压缩包不在本技能范围。数据始终只在本机读取，不联网。
"""
from __future__ import annotations

import argparse
import csv
import difflib
import json
import math
import re
import sys
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SUPPORTED_DATA_SUFFIXES = {".xlsx", ".xlsm", ".csv", ".tsv"}
XLSX_SUFFIXES = {".xlsx", ".xlsm"}
CSV_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030")
MAX_FILE_BYTES = 200 * 1024 * 1024
PROFILE_SAMPLE_ROWS = 20000
FORMULA_ERRORS = {"#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#NULL!", "#SPILL!", "#CALC!", "#GETTING_DATA"}
SUMMARY_RE = re.compile(r"^(合计|总计|小计|总和|共计|total|grand\s*total|subtotal|sum|平均|均值|average|avg)\b", re.IGNORECASE)
HEADER_MAX_LEN = 30
ID_HEADER_RE = re.compile(
    r"(^|[\s_\-/(])(id|编号|序号|单号|订单号|用户号|手机号?|电话|工号|sku|code|no\.?)(_|$|[\s)\-/])|编号|序号|单号|订单号|手机号|工号|身份证",
    re.IGNORECASE,
)
DATE_HEADER_RE = re.compile(r"(日期|时间|年月|月份|date|time|month|day|week|季度|quarter|周期|期间)", re.IGNORECASE)
RATE_HEADER_RE = re.compile(r"(率|占比|比例|均价|平均|单价|价格|rate|ratio|avg|mean|price|pct|percent)", re.IGNORECASE)


def _is_missing(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()


def _is_error_value(value) -> bool:
    return isinstance(value, str) and value.strip().upper() in FORMULA_ERRORS


def parse_number(value):
    """把数值/数值文本解析为 float；百分比转小数、万/亿转量级、去千分位与货币符号。失败返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (datetime, date)):
        return None
    text = str(value).strip()
    if not text or _is_error_value(text):
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    multiplier = 1.0
    if text.endswith(("万", "萬")):
        multiplier, text = 1e4, text[:-1].strip()
    elif text.endswith("亿"):
        multiplier, text = 1e8, text[:-1].strip()
    percent = text.endswith(("%", "％"))
    if percent:
        text = text[:-1].strip()
    text = text.replace(",", "").replace("，", "").replace(" ", "")
    text = re.sub(r"^[¥￥$€£]", "", text)
    text = text.replace("元", "")
    try:
        number = float(text) * multiplier
    except ValueError:
        return None
    if percent:
        number /= 100.0
    if negative:
        number = -number
    return number if math.isfinite(number) else None


def parse_date(value):
    """把日期/日期文本解析为 date；纯 4 位整数年份、ID 不当作日期。失败返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        # Excel 序列号仅对 1..2958465 且非 4 位整数年份谨慎处理；由调用方按日期列语义决定
        return None
    text = str(value).strip()
    if not text or _is_error_value(text):
        return None
    if re.fullmatch(r"(19|20)\d{2}", text):
        return None
    for fmt in (
        "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日", "%Y%m%d",
        "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M",
        "%Y-%m", "%Y/%m", "%Y年%m月", "%Y.%m", "%Y年%m月%d号",
    ):
        try:
            parsed = datetime.strptime(text[:19] if "%H" in fmt else text, fmt)
            return parsed.date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def excel_serial_to_date(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not (1 <= number <= 2958465):
        return None
    return date(1899, 12, 30) + timedelta(days=int(number))


def _looks_like_date_text(text: str) -> bool:
    return bool(re.match(r"^(19|20)\d{2}[-/.年]\d{1,2}", text.strip()))


class ReaderError(ValueError):
    """可读的输入错误。"""


def _open_error(path: Path, exc: Exception) -> ReaderError:
    suffix = path.suffix.lower()
    if suffix == ".xls":
        return ReaderError("检测到旧版 .xls 二进制格式，本技能不解析；请先在 Excel/WPS 中另存为 .xlsx 再上传")
    if isinstance(exc, zipfile.BadZipFile):
        return ReaderError("无法作为 xlsx 打开（可能已加密、损坏或并非真正的 xlsx）；请确认文件可在表格软件中打开并另存为 .xlsx")
    return ReaderError(f"无法打开 {path.name}: {exc}")


def _read_xlsx(path: Path) -> list[dict]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise ReaderError(f"需要 openpyxl 才能读取 xlsx（设备与主机 Python 均已内置）: {exc}") from exc
    try:
        wb_values = load_workbook(filename=str(path), data_only=True, read_only=False)
        wb_formulas = load_workbook(filename=str(path), data_only=False, read_only=False)
    except Exception as exc:
        raise _open_error(path, exc) from exc
    sheets: list[dict] = []
    has_vba = False
    try:
        with zipfile.ZipFile(path) as zf:
            has_vba = any(name.startswith("xl/vbaProject") for name in zf.namelist())
    except Exception:
        pass
    try:
        for ws, wsf in zip(wb_values.worksheets, wb_formulas.worksheets):
            rows: list[list] = []
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
            while rows and all(_is_missing(cell) for cell in rows[-1]):
                rows.pop()
            width = max((len(r) for r in rows), default=0)
            for r in rows:
                if len(r) < width:
                    r.extend([None] * (width - len(r)))
            merged = []
            try:
                for m in ws.merged_cells.ranges:
                    merged.append([m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1])
            except Exception:
                merged = []
            formula_cells: dict[tuple[int, int], str] = {}
            error_cells: list[list] = []
            cache_missing: list[list] = []
            for row in wsf.iter_rows():
                for cell in row:
                    raw = cell.value
                    if isinstance(raw, str) and raw.startswith("="):
                        key = (cell.row - 1, cell.column - 1)
                        formula_cells[key] = raw
                        cached = rows[key[0]][key[1]] if key[0] < len(rows) and key[1] < len(rows[key[0]]) else None
                        if _is_missing(cached):
                            cache_missing.append([key[0] + 1, cell.coordinate, raw])
                        elif _is_error_value(cached):
                            error_cells.append([key[0] + 1, cell.coordinate, str(cached)])
            for r_idx, row in enumerate(rows):
                for c_idx, val in enumerate(row):
                    if _is_error_value(val):
                        error_cells.append([r_idx + 1, f"{_col_letter(c_idx)}{r_idx + 1}", str(val)])
            sheets.append({
                "name": ws.title,
                "rows": rows,
                "merged": merged,
                "formula_cells": formula_cells,
                "error_cells": error_cells,
                "cache_missing": cache_missing,
                "has_vba": has_vba,
                "max_row": ws.max_row,
                "max_column": ws.max_column,
            })
    finally:
        try:
            wb_values.close()
            wb_formulas.close()
        except Exception:
            pass
    return sheets


def _col_letter(index: int) -> str:
    letters = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _read_delimited(path: Path, encoding: str | None = None) -> list[dict]:
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ReaderError(f"{path.name} 看起来不是文本 CSV/TSV（含二进制空字节）")
    chosen = None
    decoded = None
    encodings = [encoding] if encoding else list(CSV_ENCODINGS)
    for enc in encodings:
        try:
            decoded = raw.decode(enc)
            chosen = enc
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if decoded is None:
        raise ReaderError(f"无法解码 {path.name}（已尝试 {encodings}）；请用 --encoding 指定正确编码")
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    if path.suffix.lower() == ".csv":
        sample = "\n".join(decoded.splitlines()[:20])
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
    rows = [list(row) for row in csv.reader(decoded.splitlines(), delimiter=delimiter)]
    while rows and all(_is_missing(cell) for cell in rows[-1]):
        rows.pop()
    width = max((len(r) for r in rows), default=0)
    for r in rows:
        if len(r) < width:
            r.extend([""] * (width - len(r)))
    return [{
        "name": path.stem if path.suffix.lower() == ".tsv" else "Sheet1",
        "rows": rows,
        "merged": [],
        "formula_cells": {},
        "error_cells": [],
        "cache_missing": [],
        "has_vba": False,
        "max_row": len(rows),
        "max_column": width,
        "encoding": chosen,
        "delimiter": delimiter,
    }]


def _detect_header_row(rows: list[list]) -> int:
    """在前 10 行内寻找表头行：优先多列、文本为主、且下一行有数据的行。"""
    if not rows:
        return 0
    best_index, best_score = 0, -1e9
    for idx, row in enumerate(rows[:10]):
        cells = [_clean_text(c) for c in row if not _is_missing(c)]
        if not cells:
            continue
        if len(cells) == 1 and len(row) > 1 and idx < len(rows) - 1:
            # 单格很可能是跨列标题/说明，不优先当表头
            score = -2
        else:
            textish = sum(1 for c in cells if parse_number(c) is None and not _looks_like_date_text(c))
            next_count = 0
            if idx + 1 < len(rows):
                next_count = sum(1 for c in rows[idx + 1] if not _is_missing(c))
            score = min(len(cells), 8) + 2 * (textish / max(len(cells), 1)) + (1.5 if next_count >= max(1, len(cells) - 1) else 0) - idx * 0.6
            if any(isinstance(c, str) and len(c) > HEADER_MAX_LEN for c in row if not _is_missing(c)):
                score -= 1.0
        if score > best_score:
            best_index, best_score = idx, score
    return best_index


def _build_sheet(sheet: dict, sheet_name: str | None = None) -> dict:
    """为原始 sheet 建立 headers / header_row / merged / traps 等结构。"""
    rows = sheet["rows"]
    name = sheet_name or sheet["name"]
    traps: list[dict] = []
    header_row = _detect_header_row(rows)
    if not rows:
        return {
            "name": name, "rows": rows, "header_row": 0, "headers": [], "merged": sheet.get("merged", []),
            "traps": [{"type": "empty_sheet", "severity": "high", "message": f"sheet「{name}」为空"}],
            "formula_cells": {}, "error_cells": sheet.get("error_cells", []), "cache_missing": sheet.get("cache_missing", []),
            "encoding": sheet.get("encoding"),
        }
    raw_header = rows[header_row] if header_row < len(rows) else []
    raw_names = [_clean_text(c) if not _is_missing(c) else "" for c in raw_header]
    # 去掉尾部空表头
    while raw_names and raw_names[-1] == "":
        raw_names.pop()
    width = len(raw_names) if raw_names else max((len(r) for r in rows), default=0)
    # 去重并补齐空表头
    headers: list[str] = []
    seen: dict[str, int] = {}
    for i in range(width):
        base_name = raw_names[i] if i < len(raw_names) and raw_names[i] else f"列{i + 1}"
        if base_name in seen:
            seen[base_name] += 1
            headers.append(f"{base_name}_{seen[base_name]}")
        else:
            seen[base_name] = 1
            headers.append(base_name)

    if header_row > 0:
        traps.append({
            "type": "title_rows", "severity": "medium", "sheet": name,
            "message": f"表头前有 {header_row} 行标题/说明；已按第 {header_row + 1} 行作为表头，读取时跳过前 {header_row} 行",
            "suggested_read_code": f"header_row={header_row + 1}（0 基索引 {header_row}）；前 {header_row} 行不作为数据",
        })
    # 合并单元格
    merged = sheet.get("merged", [])
    if merged:
        header_merges = [m for m in merged if m[0] <= header_row <= m[2]]
        body_merges = [m for m in merged if m[2] > header_row]
        if header_merges:
            traps.append({
                "type": "merged_header", "severity": "high", "sheet": name,
                "message": f"表头区存在 {len(header_merges)} 处合并单元格（多级/跨列表头）；直接读取会把合并区右侧/下方当成空列名",
                "cells": [[m[0] + 1, _col_letter(m[1]) + str(m[0] + 1), _col_letter(m[2]) + str(m[2] + 1)] for m in header_merges[:8]],
                "suggested_read_code": "按 merge range 把左上角锚点值只传播到该合并范围（不要无边界 ffill），再把多行表头用 '_' 拼接为唯一列名",
            })
        if body_merges:
            traps.append({
                "type": "merged_cells", "severity": "medium", "sheet": name,
                "message": f"数据区存在 {len(body_merges)} 处合并单元格（常见于纵向合并的日期/分类/人员）；合并区仅首行有值",
                "cells": [[m[0] + 1, _col_letter(m[1]) + str(m[0] + 1), _col_letter(m[2]) + str(m[2] + 1)] for m in body_merges[:8]],
                "suggested_read_code": "按 merge range 把锚点值只填充到 [min_row..max_row]×[min_col..max_col]，保留原始行号；不要用无边界 ffill",
            })
    duplicates = sorted({n for n, c in seen.items() if c > 1})
    if duplicates:
        traps.append({
            "type": "duplicate_header", "severity": "high", "sheet": name,
            "message": f"存在重复列名: {duplicates}；已重命名为 _2/_3 后缀，引用时须确认口径",
            "suggested_read_code": "按重命名后的唯一列名读取（如 '销售额', '销售额_2'），并核对两列口径后再聚合",
        })
    if any(n.startswith("列") and n[1:].isdigit() for n in headers):
        traps.append({
            "type": "blank_header", "severity": "medium", "sheet": name,
            "message": "存在空表头列（已命名为 列N）；请查看原始行确认是数据列还是错位/合并导致",
            "suggested_read_code": "对照 previews 的原始表头行；若为合并表头，先合并锚点值再命名",
        })
    if sheet.get("has_vba"):
        traps.append({
            "type": "vba_macro", "severity": "low", "sheet": name,
            "message": ".xlsm 含 VBA 宏；本技能只读取单元格值/公式，不执行宏，宏计算结果可能缺失",
            "suggested_read_code": "在表格软件中打开并重算后另存，或确认缓存值完整；不要依赖宏逻辑",
        })
    if sheet.get("cache_missing"):
        cells = sheet["cache_missing"]
        traps.append({
            "type": "formula_cache_missing", "severity": "high", "sheet": name,
            "message": f"{len(cells)} 个公式单元格没有缓存值（文件从未在表格软件中重算保存），data_only 读取会是空值",
            "cells": [[c[0], c[1], c[2][:80]] for c in cells[:8]],
            "suggested_read_code": "不要直接依赖该公式列；从明细 sheet 用聚合公式重算，或先在表格软件中打开保存以生成缓存值",
        })
    if sheet.get("error_cells"):
        cells = sheet["error_cells"]
        traps.append({
            "type": "formula_error_cells", "severity": "high", "sheet": name,
            "message": f"{len(cells)} 个单元格为公式错误值（#DIV/0!/#VALUE!/#N/A 等）；聚合时会被静默忽略或转 NaN，导致偏低",
            "cells": [[c[0], c[1], c[2]] for c in cells[:8]],
            "suggested_read_code": "显式识别错误值并剔除/修复，记录 n_excluded，不要用 fillna(0) 掩盖",
        })
    return {
        "name": name, "rows": rows, "header_row": header_row, "headers": headers,
        "merged": merged, "traps": traps,
        "formula_cells": sheet.get("formula_cells", {}),
        "error_cells": sheet.get("error_cells", []),
        "cache_missing": sheet.get("cache_missing", []),
        "encoding": sheet.get("encoding"), "delimiter": sheet.get("delimiter"),
    }


def _data_rows(built: dict) -> list[list]:
    """数据行（表头之后），跳过全空行。"""
    rows = built["rows"]
    return [r for r in rows[built["header_row"] + 1:] if any(not _is_missing(c) for c in r)]


def _trailing_column_traps(built: dict, data: list[list], profile_rows: int) -> list[dict]:
    """按列内容识别百分比字符串、数字文本、日期文本、日期序列号、汇总行、混合类型。"""
    name = built["name"]
    headers = built["headers"]
    traps: list[dict] = []
    if not data:
        return traps
    sample = data[:profile_rows]
    for c_idx, header in enumerate(headers):
        values = [row[c_idx] for row in sample if c_idx < len(row) and not _is_missing(row[c_idx])]
        if not values:
            continue
        nonempty = len(values)
        strings = [v for v in values if isinstance(v, str)]
        pct = sum(1 for v in strings if v.strip().endswith(("%", "％")))
        if pct >= max(2, nonempty * 0.2):
            traps.append({
                "type": "percent_string", "severity": "medium", "sheet": name, "column": header,
                "message": f"列「{header}」有 {pct}/{nonempty} 个百分比字符串（如 '15%'）；直接求和会把 15% 当 15",
                "suggested_read_code": f"df['{header}'].astype(str).str.rstrip('%').replace('', np.nan).astype(float) / 100（或由 xlsx_analyze 自动按小数解析）",
            })
            continue
        numeric_like = [v for v in strings if parse_number(v) is not None]
        if strings and len(numeric_like) >= max(2, nonempty * 0.5) and not DATE_HEADER_RE.search(header) and not ID_HEADER_RE.search(header):
            examples = numeric_like[:3]
            traps.append({
                "type": "numeric_text", "severity": "medium", "sheet": name, "column": header,
                "message": f"列「{header}」是带格式的数值文本（如 {examples}），其中 {len(numeric_like)}/{nonempty} 可解析为数值",
                "suggested_read_code": f"pd.to_numeric(df['{header}'].str.replace(',', '').str.replace('¥', '').str.replace('%', ''), errors='coerce')；含万/亿需乘量级，含 % 需除以 100",
            })
            continue
        date_like = [v for v in strings if parse_date(v) is not None]
        if len(date_like) >= max(2, nonempty * 0.6) and (DATE_HEADER_RE.search(header) or sum(_looks_like_date_text(v) for v in date_like) >= max(2, len(date_like) * 0.6)):
            traps.append({
                "type": "date_string", "severity": "low", "sheet": name, "column": header,
                "message": f"列「{header}」是日期字符串（如 {date_like[:2]}），未解析前不能做时间趋势",
                "suggested_read_code": f"pd.to_datetime(df['{header}'], errors='coerce')",
            })
            continue
        if DATE_HEADER_RE.search(header) and not ID_HEADER_RE.search(header):
            numeric = [parse_number(v) for v in values]
            serials = [n for n in numeric if n is not None and 20000 <= n <= 80000]
            if len(serials) >= max(2, nonempty * 0.6):
                traps.append({
                    "type": "date_serial", "severity": "high", "sheet": name, "column": header,
                    "message": f"列「{header}」看起来是 Excel 日期序列号（如 {serials[:2]}），直接聚合会得到无意义大数",
                    "suggested_read_code": f"pd.to_datetime(df['{header}'], unit='D', origin='1899-12-30')（xlsx_analyze 会自动识别为日期）",
                })
                continue
        kinds = set()
        for v in values:
            if isinstance(v, bool):
                kinds.add("bool")
            elif isinstance(v, (int, float)):
                kinds.add("number")
            elif isinstance(v, (date, datetime)):
                kinds.add("date")
            else:
                kinds.add("number" if parse_number(v) is not None else "text")
        if "number" in kinds and "text" in kinds and len([v for v in values if isinstance(v, str) and parse_number(v) is None]) >= 2:
            traps.append({
                "type": "mixed_types", "severity": "medium", "sheet": name, "column": header,
                "message": f"列「{header}」同时含数值与非数值文本；按数值聚合时非数值会变空值",
                "suggested_read_code": f"df['{header}'] = pd.to_numeric(df['{header}'], errors='coerce')，并统计被转为空值的条数",
            })
    # 汇总行
    first_col = headers[0] if headers else "列1"
    summary_rows = []
    for offset, row in enumerate(data):
        first = next((c for c in row if not _is_missing(c)), None)
        if isinstance(first, str) and SUMMARY_RE.match(first.strip()):
            summary_rows.append({"row": built["header_row"] + 2 + offset, "label": first.strip()[:40]})
    if summary_rows:
        traps.append({
            "type": "summary_rows", "severity": "high", "sheet": name,
            "message": f"数据区含 {len(summary_rows)} 行合计/小计/总计类汇总行（如 {summary_rows[0]['label']!r}）；与明细一起 SUM 会重复计算",
            "rows": summary_rows[:10],
            "suggested_read_code": "聚合前剔除首列匹配 ^(合计|总计|小计|总和|Total|Subtotal|Sum) 的汇总行；把汇总值留作分项之和的回验基准",
        })
    return traps


def _column_profile(built: dict, data: list[list], limit: int) -> list[dict]:
    headers = built["headers"]
    sample = data[:limit]
    info = []
    for c_idx, header in enumerate(headers):
        values = [row[c_idx] for row in sample if c_idx < len(row) and not _is_missing(row[c_idx])]
        non_null = len(values)
        null_count = len(sample) - non_null
        numbers = [parse_number(v) for v in values if not isinstance(v, (date, datetime))]
        numeric_ok = sum(1 for n in numbers if n is not None)
        dates = [v for v in values if parse_date(v) is not None or isinstance(v, (date, datetime))]
        serials = [parse_number(v) for v in values if isinstance(v, (int, float)) and 1 <= float(v) <= 2958465]
        if non_null == 0:
            dtype = "empty"
        elif numeric_ok >= non_null * 0.6 and not ID_HEADER_RE.search(header):
            dtype = "number"
        elif (len(dates) >= non_null * 0.6 and (DATE_HEADER_RE.search(header) or sum(_looks_like_date_text(str(v)) for v in values) >= len(dates) * 0.5)) or (DATE_HEADER_RE.search(header) and len(serials) >= non_null * 0.6):
            dtype = "date"
        else:
            dtype = "text"
        distinct = []
        for v in values:
            text = str(v)[:40]
            if text not in distinct:
                distinct.append(text)
            if len(distinct) >= 5:
                break
        entry = {
            "name": header, "index": c_idx, "dtype": dtype,
            "non_null": non_null, "null_count": null_count,
            "null_rate": round(null_count / len(sample), 4) if sample else 0.0,
            "unique_in_sample": len({str(v) for v in values}),
            "sample_values": distinct,
        }
        if dtype == "number":
            clean = [n for n in numbers if n is not None]
            entry["numeric_parse_rate"] = round(numeric_ok / non_null, 4) if non_null else 0.0
            entry["min"] = min(clean) if clean else None
            entry["max"] = max(clean) if clean else None
        info.append(entry)
    return info


def _preview_rows(built: dict, n_head: int = 5, n_tail: int = 2) -> dict:
    rows = built["rows"]
    header_row = built["header_row"]
    def fmt(row):
        out = []
        for cell in row:
            if isinstance(cell, (datetime, date)):
                out.append(cell.isoformat()[:19])
            elif isinstance(cell, float):
                out.append(round(cell, 6))
            elif _is_missing(cell):
                out.append(None)
            else:
                text = str(cell)
                out.append(text[:60] + ("…" if len(text) > 60 else ""))
        return out
    data = _data_rows(built)
    return {
        "header_row": header_row + 1,
        "header": fmt(rows[header_row]) if header_row < len(rows) else [],
        "head": [fmt(r) for r in data[:n_head]],
        "tail": [fmt(r) for r in data[-n_tail:]] if len(data) > n_head else [],
        "data_row_count": len(data),
    }


def load_table(path, sheet: str | None = None, encoding: str | None = None) -> dict:
    """读取工作簿为已识别表头、列名与陷阱的结构（供 xlsx_analyze 与外部脚本复用）。"""
    path = Path(path)
    if not path.exists():
        raise ReaderError(f"找不到输入文件: {path}")
    if not path.is_file():
        raise ReaderError(f"输入不是文件: {path}")
    suffix = path.suffix.lower()
    if suffix == ".xls":
        raise ReaderError("检测到旧版 .xls 二进制格式，本技能不解析；请先在 Excel/WPS 中另存为 .xlsx 再分析")
    if suffix not in SUPPORTED_DATA_SUFFIXES:
        raise ReaderError(
            f"不支持的格式 {suffix or '(无扩展名)'}；本技能只接受 .xlsx/.xlsm/.csv/.tsv。"
            "PDF/DOCX/图片/数据库/压缩包请先用对应工具转换或另存"
        )
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ReaderError(f"文件 {size / 1024 / 1024:.1f} MB 超过 {MAX_FILE_BYTES // 1024 // 1024} MB 上限；请先拆分或抽样（见 references/analysis_details.md 大数据章节）")
    raw_sheets = _read_xlsx(path) if suffix in XLSX_SUFFIXES else _read_delimited(path, encoding)
    if sheet is not None:
        matched = [s for s in raw_sheets if s["name"] == sheet]
        if not matched:
            raise ReaderError(f"找不到 sheet {sheet!r}；可用: {[s['name'] for s in raw_sheets]}")
        raw_sheets = matched
    built_sheets = []
    for raw in raw_sheets:
        built = _build_sheet(raw)
        data = _data_rows(built)
        traps = list(built["traps"])
        traps.extend(_trailing_column_traps(built, data, PROFILE_SAMPLE_ROWS))
        built["traps"] = traps
        built["data_rows"] = data
        built_sheets.append(built)
    return {
        "path": str(path), "suffix": suffix, "size_bytes": size,
        "encoding": next((s.get("encoding") for s in raw_sheets if s.get("encoding")), None),
        "sheets": built_sheets,
    }


def inspect_file(path, sheet: str | None = None, encoding: str | None = None) -> dict:
    table = load_table(path, sheet, encoding)
    sheets_out = []
    traps_out = []
    column_info_all = {}
    previews = {}
    sheet_dims = []
    profile_scope = {}
    for built in table["sheets"]:
        name = built["name"]
        data = built["data_rows"]
        rows_total = len(built["rows"])
        header_row = built["header_row"]
        data_rows = len(data)
        cols = len(built["headers"])
        sheet_dims.append({"name": name, "rows": rows_total, "cols": cols, "header_row": header_row + 1, "data_rows": data_rows, "merged_count": len(built.get("merged", []))})
        profiled = min(data_rows, PROFILE_SAMPLE_ROWS)
        column_info_all[name] = _column_profile(built, data, PROFILE_SAMPLE_ROWS)
        previews[name] = _preview_rows(built)
        profile_scope[name] = {"sampled": data_rows > PROFILE_SAMPLE_ROWS, "rows_profiled": profiled, "rows_total": data_rows}
        for trap in built["traps"]:
            item = dict(trap)
            item.setdefault("sheet", name)
            traps_out.append(item)
    header_notes = []
    for name, cols in column_info_all.items():
        for col in cols:
            h = col["name"]
            if re.search(r"[A-Za-z0-9_\u4e00-\u9fff]", h) and (re.search(r"[（）()/\s\-]", h) or re.search(r"[A-Za-z]", h) and re.search(r"[\u4e00-\u9fff]", h)):
                header_notes.append(f"{name}.{h}")
    first = table["sheets"][0] if table["sheets"] else {"headers": [], "header_row": 0}
    return {
        "ok": True,
        "generated_by": "xlsx_reader.py",
        "file": str(Path(table["path"]).resolve()),
        "file_name": Path(table["path"]).name,
        "format": table["suffix"].lstrip("."),
        "file_size_bytes": table["size_bytes"],
        "encoding": table["encoding"],
        "sheets_analyzed": [s["name"] for s in table["sheets"]],
        "sheet_dims": sheet_dims,
        "column_info": column_info_all,
        "data_traps": traps_out,
        "previews": previews,
        "profile_scope": profile_scope,
        "load_spec": {
            "sheet": first["name"],
            "header_row_1_based": first["header_row"] + 1,
            "skip_rows": first["header_row"],
            "columns": first["headers"],
            "exclude_summary_rows": any(t["type"] == "summary_rows" for t in traps_out),
            "note": "xlsx_analyze.py 与 load_table() 已按此规格读取；自写 pandas 脚本请按 header_row / skiprows 对齐",
        },
        "next_action": {
            "recommend_validate_columns": bool(header_notes),
            "reason": f"列名含空格/括号/中英混排，先用 --validate-columns 校验: {header_notes[:6]}" if header_notes else None,
            "then": "运行 xlsx_analyze.py 获取 raw_stats（对账锚点）与 findings，再做 spot check 并写报告",
        },
        "human_summary": f"已读取 {len(sheet_dims)} 个 sheet；数据行 {[d['data_rows'] for d in sheet_dims]}；发现 {len(traps_out)} 条数据陷阱/提示",
    }


def validate_columns(path, requested: list[str], sheet: str | None = None, encoding: str | None = None) -> dict:
    table = load_table(path, sheet, encoding)
    built = table["sheets"][0]
    headers = built["headers"]
    matched, missing, fuzzy = {}, [], {}
    for req in requested:
        if req in headers:
            matched[req] = req
            continue
        normalized = re.sub(r"\s+", "", req)
        candidates = [h for h in headers if re.sub(r"\s+", "", h) == normalized]
        if len(candidates) == 1:
            matched[req] = candidates[0]
            continue
        close = difflib.get_close_matches(req, headers, n=3, cutoff=0.5)
        missing.append(req)
        fuzzy[req] = close
    return {
        "ok": not missing,
        "file": str(Path(path).resolve()),
        "sheet": built["name"],
        "requested": requested,
        "matched": matched,
        "missing": missing,
        "close_matches": fuzzy,
        "available_headers": headers,
        "human_summary": "全部列名可用" if not missing else f"有 {len(missing)} 个列名不存在，请改用 close_matches 中的真实列名: {fuzzy}",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xlsx_reader.py",
        description="读取与体检 xlsx/xlsm/csv/tsv：数据陷阱（合并表头/百分比串/重复列名/公式错误/汇总行等）+ 列画像 + 预览。",
        epilog="示例: python3 xlsx_reader.py data.xlsx --inspect；python3 xlsx_reader.py data.xlsx --validate-columns 销售额 区域",
    )
    parser.add_argument("file", help="输入表格：.xlsx/.xlsm/.csv/.tsv")
    parser.add_argument("--inspect", action="store_true", help="输出体检 JSON（默认模式）")
    parser.add_argument("--validate-columns", nargs="+", metavar="COL", help="校验这些列名是否存在于首个（或 --sheet 指定）sheet")
    parser.add_argument("--sheet", default=None, help="只处理指定 sheet")
    parser.add_argument("--encoding", default=None, help="CSV/TSV 编码（默认自动尝试 utf-8-sig/utf-8/gb18030）")
    parser.add_argument("--output", help="可选：把 JSON 写入文件")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.validate_columns:
            result = validate_columns(args.file, args.validate_columns, args.sheet, args.encoding)
        else:
            result = inspect_file(args.file, args.sheet, args.encoding)
        code = 0
    except ReaderError as exc:
        result = {"ok": False, "error_class": "unsupported_or_unreadable_input", "error": str(exc), "human_summary": str(exc)}
        code = 1
    except Exception as exc:  # 防御：给出可读错误而不是空栈
        result = {"ok": False, "error_class": "reader_error", "error": f"{type(exc).__name__}: {exc}", "human_summary": "读取失败，请检查文件是否完整或改用更小的样例"}
        code = 1
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())

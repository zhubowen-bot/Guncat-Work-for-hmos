#!/usr/bin/env python3
"""按用户显式交付约束检查最终产出文件与关键数字（纯标准库 + 本地文件）。

只登记用户真实提出的约束；不自行增加审美或格式要求。支持：
  - 必交文件存在、精确文件名、最小大小；
  - XLSX：精确/必需 sheet 名与顺序、精确表头、数据行数 bounds、是否含公式、图表数量；
  - DOCX：必需文本、最少表格数；
  - CSV：表头与数据行数；PDF：文件签名；文本类（md/txt/html/json）：必需文本与长度 bounds；
  - item_lists：条目数量 bounds、条目字段非空、单条最大长度；
  - claims：关键数字“权威源值 -> 规范计算值 -> 产物回读值 -> 摘要值”四层一致；
    authority=source_field 且提供 source_lookup 时，脚本从 xlsx 源表重新读取标签右侧/下方相邻单元格核对；
    authority=derived 必须写 formula；
  - acceptance_items：逐字引用用户约束，必须 status=pass 且有最终文件证据；
    提供 --request 或 request_file 时，校验每条 quote 能在用户原话中逐字找到。
不在本脚本中做推荐对象资格/决策区间冲突的领域校验（该部分依赖具体业务合同，改为在
references/excel-report-output.md 的交付自查中人工核对）。

用法: python3 delivery_guard.py --contract delivery_contract.json [--request task_request.txt]
合同 schema 见 references/guard-schemas.md。通过退出码 0，失败 1，合同 JSON 不可读 2。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
}


def norm(value):
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def fail(errors, code=1):
    print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
    raise SystemExit(code)


def _shared_strings(zf):
    try:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    return ["".join(node.itertext()) for node in root.findall("m:si", NS)]


def cell_position(reference):
    match = re.fullmatch(r"([A-Z]+)(\d+)", reference or "")
    if not match:
        raise ValueError(f"非法单元格引用: {reference}")
    col = 0
    for char in match.group(1):
        col = col * 26 + ord(char) - 64
    return int(match.group(2)) - 1, col - 1


def workbook_info(path):
    """读取 xlsx 的 sheet 值、公式位置与图表数量（不计算公式结果）。"""
    with zipfile.ZipFile(path) as zf:
        try:
            root = ET.fromstring(zf.read("xl/workbook.xml"))
            rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        except KeyError as exc:
            raise ValueError(f"不是有效的 xlsx 工作簿: {exc}")
        targets = {node.attrib["Id"]: node.attrib["Target"] for node in rels}
        strings = _shared_strings(zf)
        sheets = {}
        for sheet in root.find("m:sheets", NS):
            name = sheet.attrib["name"]
            target = targets.get(sheet.attrib[f"{{{NS['r']}}}id"], "")
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in zf.namelist():
                # 部分写入器把路径存为 ../worksheets/sheet1.xml 或绝对路径
                target = next((n for n in zf.namelist() if n.endswith(target.rsplit("/", 1)[-1]) and n.startswith("xl/")), target)
            xml = ET.fromstring(zf.read(target))
            rows, formulas, formula_cells, cells = [], [], {}, {}
            for row in xml.findall(".//m:sheetData/m:row", NS):
                row_cells = {}
                for cell in row.findall("m:c", NS):
                    kind = cell.attrib.get("t")
                    value_node = cell.find("m:v", NS)
                    inline = cell.find("m:is", NS)
                    formula = cell.find("m:f", NS)
                    if formula is not None:
                        formulas.append(cell.attrib.get("r", ""))
                    if inline is not None:
                        value = "".join(inline.itertext())
                    elif value_node is None:
                        value = ""
                    elif kind == "s":
                        try:
                            value = strings[int(value_node.text)]
                        except (ValueError, IndexError):
                            value = ""
                    else:
                        value = value_node.text or ""
                    row_index, col_index = cell_position(cell.attrib.get("r", ""))
                    if formula is not None:
                        formula_cells[(row_index, col_index)] = norm(formula.text)
                    row_cells[col_index] = norm(value)
                    cells[(row_index, col_index)] = norm(value)
                if row_cells:
                    values = [""] * (max(row_cells) + 1)
                    for col_index, value in row_cells.items():
                        values[col_index] = value
                else:
                    values = []
                rows.append(values)
            sheets[name] = {"rows": rows, "formulas": formulas, "formula_cells": formula_cells, "cells": cells}
        charts = sum(
            1 for name in zf.namelist()
            if name.startswith("xl/charts/chart") and name.endswith(".xml")
        )
    return {"sheets": sheets, "charts": charts}


def docx_info(path):
    with zipfile.ZipFile(path) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    text = "\n".join(
        norm("".join(node.itertext()))
        for node in root.findall(".//w:p", NS)
        if norm("".join(node.itertext()))
    )
    return {"text": text, "tables": len(root.findall(".//w:tbl", NS))}


def csv_info(path, encoding="utf-8-sig"):
    with path.open("r", encoding=encoding, newline="") as handle:
        rows = list(csv.reader(handle))
    rows = [row for row in rows if any(str(cell).strip() for cell in row)]
    if not rows:
        return {"headers": [], "data_rows": 0}
    return {"headers": [norm(cell) for cell in rows[0]], "data_rows": len(rows) - 1}


def source_lookup_value(base, lookup):
    """从 xlsx 源表按标签定位并读取相邻值（默认右侧一列）。"""
    path = base / str(lookup["path"])
    if path.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("source_lookup 仅支持 .xlsx/.xlsm，请在 claims 中登记可复算的 source_value")
    info = workbook_info(path)
    sheet_name = lookup.get("sheet")
    label = norm(lookup.get("label"))
    if not label:
        raise ValueError("source_lookup.label 不能为空")
    candidates = []
    for name, sheet in info["sheets"].items():
        if sheet_name and name != sheet_name:
            continue
        for position, value in sheet["cells"].items():
            if norm(value) == label:
                candidates.append((name, position))
    if len(candidates) != 1:
        raise ValueError(f"source_lookup 标签 {label!r} 命中 {len(candidates)} 个单元格（需恰好 1 个）")
    name, (row, col) = candidates[0]
    offset = lookup.get("value_offset", [0, 1])
    raw = info["sheets"][name]["cells"].get((row + int(offset[0]), col + int(offset[1])), "")
    if raw == "":
        raise ValueError(f"source_lookup 标签 {label!r} 相邻单元格为空")
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return raw


def _compare_layers(claim, errors, base):
    label = claim.get("label") or claim.get("metric_id") or "unnamed claim"
    tolerance = claim.get("tolerance", 0)
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(float(tolerance)) or tolerance < 0:
        errors.append(f"{label}: tolerance 必须是有限非负数")
        return
    tolerance = float(tolerance)
    layer_names = ("source_value", "computed_value", "artifact_value", "summary_value")
    values = [claim.get(key) for key in layer_names]
    missing = [name for name, value in zip(layer_names, values) if value is None]
    if missing:
        errors.append(f"{label}: 缺少四层值 {missing}")
        return
    authority = claim.get("authority", "source_field")
    if authority not in ("source_field", "derived"):
        errors.append(f"{label}: authority 必须是 source_field 或 derived")
        return
    if authority == "derived" and not norm(claim.get("formula", "")):
        errors.append(f"{label}: authority=derived 必须提供非空 formula")
        return

    def numbers_agree(a, b):
        if isinstance(a, bool) or isinstance(b, bool):
            return a is b
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(float(a) - float(b)) <= tolerance
        return norm(a) == norm(b)

    anchor_name = "source_value" if authority == "source_field" else "computed_value"
    anchor = claim[anchor_name]
    if authority == "source_field":
        lookup = claim.get("source_lookup")
        if lookup is not None:
            if not isinstance(lookup, dict):
                errors.append(f"{label}: source_lookup 必须是对象")
                return
            try:
                actual_source = source_lookup_value(base, lookup)
            except (OSError, KeyError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
                errors.append(f"{label}: source_lookup 失败: {exc}")
                return
            if not numbers_agree(actual_source, anchor):
                errors.append(f"{label}: 登记的 source_value={anchor!r} 与源表实际值 {actual_source!r} 不一致")
                return
            anchor = actual_source
    for name, value in zip(layer_names, values):
        if not numbers_agree(anchor, value):
            errors.append(f"{label}: 跨层不一致（锚点 {anchor_name}={anchor!r}, {name}={value!r}, tolerance={tolerance}）")
            return


def _check_file(base, spec, errors):
    rel = spec.get("path")
    if not norm(rel):
        errors.append("files[] 缺少 path")
        return
    path = (base / str(rel)).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        errors.append(f"{rel}: 文件路径必须位于合同所在目录之内")
        return
    if not path.is_file():
        errors.append(f"缺少必交文件: {rel}")
        return
    if "exact_name" in spec and path.name != spec["exact_name"]:
        errors.append(f"{rel}: 文件名必须为 {spec['exact_name']!r}，实际为 {path.name!r}")
    size = path.stat().st_size
    if "min_size_bytes" in spec and size < int(spec["min_size_bytes"]):
        errors.append(f"{rel}: 文件大小 {size} < 最小要求 {spec['min_size_bytes']} 字节")
    if "max_size_bytes" in spec and size > int(spec["max_size_bytes"]):
        errors.append(f"{rel}: 文件大小 {size} > 最大要求 {spec['max_size_bytes']} 字节")
    kind = str(spec.get("type") or path.suffix.lower().lstrip(".")).lower()
    try:
        if kind == "xlsx":
            info = workbook_info(path)
            names = list(info["sheets"])
            if "exact_sheet_names" in spec and names != spec["exact_sheet_names"]:
                errors.append(f"{rel}: sheet 顺序/名称不符: 期望 {spec['exact_sheet_names']}，实际 {names}")
            missing = [n for n in spec.get("required_sheet_names", []) if n not in names]
            if missing:
                errors.append(f"{rel}: 缺少 sheet {missing}")
            if info["charts"] < int(spec.get("min_charts", 0)):
                errors.append(f"{rel}: 图表数 {info['charts']} < {spec['min_charts']}")
            for sheet_spec in spec.get("sheets", []):
                name = sheet_spec.get("name")
                if name not in info["sheets"]:
                    errors.append(f"{rel}: 检查的 sheet {name!r} 不存在")
                    continue
                rows = info["sheets"][name]["rows"]
                header_row = int(sheet_spec.get("header_row", 1)) - 1
                headers = rows[header_row] if len(rows) > header_row else []
                if "exact_headers" in sheet_spec and [norm(x) for x in headers] != [norm(x) for x in sheet_spec["exact_headers"]]:
                    errors.append(f"{rel}!{name}: 表头不符: 期望 {sheet_spec['exact_headers']}，实际 {headers}")
                data_rows = max(0, len([r for r in rows[header_row + 1:] if any(norm(x) for x in r)]))
                limits = sheet_spec.get("data_rows", {}) or {}
                if "exact" in limits and data_rows != limits["exact"]:
                    errors.append(f"{rel}!{name}: 数据行数 {data_rows} != {limits['exact']}")
                if "min" in limits and data_rows < limits["min"]:
                    errors.append(f"{rel}!{name}: 数据行数 {data_rows} < {limits['min']}")
                if "max" in limits and data_rows > limits["max"]:
                    errors.append(f"{rel}!{name}: 数据行数 {data_rows} > {limits['max']}")
                if sheet_spec.get("require_formulas") and not info["sheets"][name]["formulas"]:
                    errors.append(f"{rel}!{name}: 要求含公式，但未发现公式单元格")
        elif kind == "docx":
            info = docx_info(path)
            for text in spec.get("required_text", []):
                if norm(text) not in norm(info["text"]):
                    errors.append(f"{rel}: 缺少必需文本 {text!r}")
            if info["tables"] < int(spec.get("min_tables", 0)):
                errors.append(f"{rel}: 表格数 {info['tables']} < {spec['min_tables']}")
        elif kind == "csv":
            info = csv_info(path, spec.get("encoding", "utf-8-sig"))
            if "exact_headers" in spec and info["headers"] != [norm(x) for x in spec["exact_headers"]]:
                errors.append(f"{rel}: CSV 表头不符: 期望 {spec['exact_headers']}，实际 {info['headers']}")
            limits = spec.get("data_rows", {}) or {}
            if "exact" in limits and info["data_rows"] != limits["exact"]:
                errors.append(f"{rel}: CSV 数据行数 {info['data_rows']} != {limits['exact']}")
            if "min" in limits and info["data_rows"] < limits["min"]:
                errors.append(f"{rel}: CSV 数据行数 {info['data_rows']} < {limits['min']}")
            if "max" in limits and info["data_rows"] > limits["max"]:
                errors.append(f"{rel}: CSV 数据行数 {info['data_rows']} > {limits['max']}")
        elif kind == "pdf":
            if path.read_bytes()[:5] != b"%PDF-":
                errors.append(f"{rel}: 不是有效 PDF（缺少 %PDF- 文件头）")
        else:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            for needle in spec.get("required_text", []):
                if norm(needle) not in norm(text):
                    errors.append(f"{rel}: 缺少必需文本 {needle!r}")
            chars = len(text)
            if "min_chars" in spec and chars < int(spec["min_chars"]):
                errors.append(f"{rel}: 字符数 {chars} < {spec['min_chars']}")
            if "max_chars" in spec and chars > int(spec["max_chars"]):
                errors.append(f"{rel}: 字符数 {chars} > {spec['max_chars']}")
    except (KeyError, ValueError, OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        errors.append(f"{rel}: 无法读取或格式异常: {exc}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="按交付合同检查最终文件、条目约束、关键数字四层一致与用户验收项覆盖。",
        epilog="示例: python3 delivery_guard.py --contract delivery_contract.json --request task_request.txt",
    )
    parser.add_argument("--contract", required=True, help="delivery_contract.json")
    parser.add_argument("--request", help="用户原始请求的 UTF-8 文本快照；校验 acceptance quote 逐字来自请求")
    args = parser.parse_args(argv)
    try:
        contract_path = Path(args.contract).resolve()
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail([f"无法读取合同: {exc}"], 2)
    if not isinstance(contract, dict):
        fail(["合同顶层必须是 JSON 对象"], 2)
    base = contract_path.parent
    errors = []

    request_text = ""
    request_path = args.request or contract.get("request_file")
    if request_path:
        rp = Path(request_path)
        if not rp.is_absolute():
            rp = base / rp if args.request is None else Path.cwd() / rp
        try:
            request_text = rp.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"用户请求快照不可读: {exc}")
    elif contract.get("files"):
        errors.append("文件交付需要 --request <用户原话.txt> 或合同 request_file，用于核对验收项逐字来源")

    for spec in contract.get("source_files", []) or []:
        rel = spec.get("path") if isinstance(spec, dict) else spec
        if not norm(rel):
            errors.append("source_files[] 缺少 path")
            continue
        if not (base / str(rel)).is_file():
            errors.append(f"source_files 登记的源文件不存在: {rel}")

    files = contract.get("files", []) or []
    for spec in files:
        if not isinstance(spec, dict):
            errors.append("files[] 每项必须是对象")
            continue
        _check_file(base, spec, errors)

    acceptance_items = contract.get("acceptance_items")
    if (files or contract.get("item_lists")) and not acceptance_items:
        errors.append("存在交付文件/条目时，acceptance_items 必须覆盖用户原话中的字面约束")
    normalized_request = norm(request_text)
    for index, item in enumerate(acceptance_items or [], 1):
        if not isinstance(item, dict):
            errors.append(f"acceptance item {index}: 必须是对象")
            continue
        quote = norm(item.get("quote", ""))
        if not quote:
            errors.append(f"acceptance item {index}: 缺少逐字用户原话 quote")
        elif request_text and quote not in normalized_request:
            errors.append(f"acceptance item {index}: quote 未在用户请求原话中逐字出现: {quote!r}")
        if item.get("status") != "pass":
            errors.append(f"acceptance item {index}: status 不是 pass")
        if not norm(item.get("evidence", "")):
            errors.append(f"acceptance item {index}: 缺少最终文件证据 evidence")

    for list_spec in contract.get("item_lists", []) or []:
        items = list_spec.get("items", [])
        count = len(items)
        name = list_spec.get("name", "items")
        if count < int(list_spec.get("min_items", 0)) or count > int(list_spec.get("max_items", 10 ** 9)):
            errors.append(f"{name}: 条目数 {count} 超出 bounds [{list_spec.get('min_items', 0)}, {list_spec.get('max_items', '∞')}]")
        for index, item in enumerate(items, 1):
            if not isinstance(item, dict):
                errors.append(f"{name} 第 {index} 条: 必须是对象")
                continue
            text = norm(item.get("text", ""))
            if len(text) > int(list_spec.get("max_chars", 10 ** 9)):
                errors.append(f"{name} 第 {index} 条: 文本超过 {list_spec['max_chars']} 字符")
            missing = [field for field in list_spec.get("required_fields", []) if not norm(item.get(field, ""))]
            if missing:
                errors.append(f"{name} 第 {index} 条: 缺少字段 {missing}")

    claims = contract.get("claims", []) or []
    if files and contract.get("claims_required", True) and not claims:
        errors.append("数据交付必须登记 claims（关键数字四层对账）；如确无数字请设 claims_required=false")
    for claim in claims:
        if not isinstance(claim, dict):
            errors.append("claims[] 每项必须是对象")
            continue
        _compare_layers(claim, errors, base)

    if errors:
        fail(errors, 1)
    print(json.dumps({
        "ok": True,
        "checked": {
            "files": len(files),
            "item_lists": len(contract.get("item_lists", []) or []),
            "claims": len(claims),
            "acceptance_items": len(acceptance_items or []),
        },
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

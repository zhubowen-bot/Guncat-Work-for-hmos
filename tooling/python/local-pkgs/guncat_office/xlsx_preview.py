# -*- coding: utf-8 -*-
"""xlsx_preview — 从 xlsx 引擎的同一份 IR 用 Pillow 渲染工作表近似预览。

重要说明：这是“设计稿级近似预览”，不是 Excel/WPS/LibreOffice 的渲染截图。
它按照与 XlsxWriter 写入时相同的列宽/行高/合并/填充/字体/数字格式/条件格式/图表数据
来绘制页面，用于快速目检版式、截断、配色与图表形态；实际 Office 打开效果仍以 Office 为准
（主机与设备均未安装 Office，QA 会如实列出未验证项）。

入口：render_workbook(wb, preview_dir, contact_sheet=True) -> dict
"""
from __future__ import annotations

import math
import os
import re
from datetime import date, datetime, time
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from PIL import Image, ImageDraw, ImageFont

try:  # 兼容包导入与直接运行
    from .core import (
        get_theme, normalize_color, mix, lighten, darken, readable_on, contrast_ratio, luminance,
        ensure_dir, make_contact_sheet, pil_font, line_width_pt, wrap_text, has_cjk, AIGC_LABEL,
    )
    from . import xlsx_formula as fx
except ImportError:  # pragma: no cover
    from guncat_office.core import (
        get_theme, normalize_color, mix, lighten, darken, readable_on, contrast_ratio, luminance,
        ensure_dir, make_contact_sheet, pil_font, line_width_pt, wrap_text, has_cjk, AIGC_LABEL,
    )
    from guncat_office import xlsx_formula as fx

PX_PER_PT = 96.0 / 72.0
DEFAULT_COL_WIDTH = 10.0
DEFAULT_ROW_HEIGHT = 18.0

PAPER_PX = {  # 96 dpi 下的纵向页面尺寸（宽, 高）
    "A4": (794, 1123),
    "A3": (1123, 1587),
    "A5": (559, 794),
    "LETTER": (816, 1056),
    "LEGAL": (816, 1344),
}


def _c(color: Any, fallback: str = "#000000") -> str:
    """把任意颜色值规范成 '#RRGGBB'，失败时返回 fallback。"""
    if color is None:
        return fallback
    try:
        return "#" + normalize_color(str(color))
    except Exception:
        return fallback


# ===========================================================================
# 一、Excel 数字/日期格式的近似显示（预览与 QA 截断检查共用）
# ===========================================================================
def _split_sections(code: str) -> list[str]:
    sections: list[str] = []
    cur: list[str] = []
    in_q = False
    depth = 0
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch == '"':
            if in_q and i + 1 < n and code[i + 1] == '"':
                cur.append('""')
                i += 2
                continue
            in_q = not in_q
            cur.append(ch)
        elif ch == "\\" and i + 1 < n:
            cur.append(ch)
            cur.append(code[i + 1])
            i += 2
            continue
        elif ch == "[" and not in_q:
            depth += 1
            cur.append(ch)
        elif ch == "]" and not in_q and depth > 0:
            depth -= 1
            cur.append(ch)
        elif ch == ";" and not in_q and depth == 0:
            sections.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    sections.append("".join(cur))
    return sections


def _section_tokens(section: str) -> list[tuple[str, str]]:
    """把一节格式展开成 (kind, text) token；kind: 'lit' 字面量 / 'raw' 未加引号控制字符。"""
    out: list[tuple[str, str]] = []
    i = 0
    n = len(section)
    while i < n:
        ch = section[i]
        if ch == "[":
            j = section.find("]", i)
            if j < 0:
                break
            content = section[i + 1:j]
            if content.startswith("$"):
                sym = content[1:].split("-")[0]
                if sym:
                    out.append(("lit", sym))
            i = j + 1
        elif ch == '"':
            j = i + 1
            lit: list[str] = []
            while j < n:
                if section[j] == '"':
                    if j + 1 < n and section[j + 1] == '"':
                        lit.append('"')
                        j += 2
                        continue
                    break
                lit.append(section[j])
                j += 1
            out.append(("lit", "".join(lit)))
            i = j + 1
        elif ch == "\\" and i + 1 < n:
            out.append(("lit", section[i + 1]))
            i += 2
        elif ch == "_" and i + 1 < n:
            out.append(("lit", " "))
            i += 2
        elif ch == "*" and i + 1 < n:
            i += 2
        else:
            out.append(("raw", ch))
            i += 1
    return out


def _parse_num_section(section: str) -> dict:
    tokens = _section_tokens(section)
    prefix: list[str] = []
    suffix: list[str] = []
    pat: list[str] = []
    state = "pre"
    pct = 0
    for kind, val in tokens:
        if state == "pre":
            if kind == "raw" and val in "0#?":
                state = "pat"
                pat.append(val)
            else:
                if kind == "raw" and val == "%":
                    pct += 1
                prefix.append(val)
        elif state == "pat":
            if kind == "raw" and val in "0#?.,":
                pat.append(val)
            else:
                state = "post"
                if kind == "raw" and val == "%":
                    pct += 1
                suffix.append(val)
        else:
            if kind == "raw" and val == "%":
                pct += 1
            suffix.append(val)
    pattern = "".join(pat)
    parsed: dict[str, Any] = {
        "prefix": "".join(prefix), "suffix": "".join(suffix), "pattern": pattern or None,
        "pct": pct, "scale": 0, "grouping": False, "min_int": 0, "decimals": 0,
        "frac_pat": "", "int_pat": "",
    }
    if not pattern:
        return parsed
    # 末尾的逗号是缩放符（每两个逗号除以 1000，如 #,##0.0,,"万" → 万元）
    clean = pattern
    scale = 0
    while clean.endswith(","):
        scale += 1
        clean = clean[:-1]
    if "." in clean:
        int_pat, frac_pat = clean.split(".", 1)
    else:
        int_pat, frac_pat = clean, ""
    parsed["scale"] = scale
    parsed["grouping"] = "," in int_pat
    parsed["min_int"] = sum(1 for c in int_pat if c == "0")
    parsed["decimals"] = sum(1 for c in frac_pat if c in "0#?")
    parsed["frac_pat"] = frac_pat
    parsed["int_pat"] = int_pat
    return parsed


def _format_num_section(absval: float, parsed: dict, negative: bool, auto_minus: bool) -> str:
    pattern = parsed.get("pattern")
    if not pattern:
        lit = parsed["prefix"] + parsed["suffix"]
        return ("-" + lit) if auto_minus else lit
    pct = int(parsed.get("pct") or 0)
    scale = int(parsed.get("scale") or 0)
    v = float(absval) * (100.0 ** pct) / (1000.0 ** scale)
    decimals = int(parsed.get("decimals") or 0)
    factor = 10.0 ** decimals
    rounded = math.floor(v * factor + 0.5 + 1e-12) / factor
    if rounded <= 0:
        rounded = 0.0
    text = f"{rounded:.{decimals}f}"
    if "." in text:
        int_text, frac_text = text.split(".", 1)
    else:
        int_text, frac_text = text, ""
    if int_text == "0" and int(parsed.get("min_int") or 0) == 0:
        int_text = ""
    if int(parsed.get("min_int") or 0) > len(int_text):
        int_text = int_text.rjust(int(parsed["min_int"]), "0")
    if parsed.get("grouping") and int_text:
        int_text = f"{int(int_text):,}"
    frac_out = ""
    if decimals > 0:
        frac_pat = parsed.get("frac_pat") or ""
        keep = decimals
        for idx in range(decimals - 1, -1, -1):
            pch = frac_pat[idx] if idx < len(frac_pat) else "0"
            if pch in "#?" and frac_text[idx] == "0":
                keep -= 1
            else:
                break
        frac_out = frac_text[:keep]
    num_text = int_text + ("." + frac_out if frac_out else "")
    if num_text == "":
        num_text = "0"
    sign = "-" if (negative and auto_minus and rounded != 0) else ""
    return sign + parsed["prefix"] + num_text + parsed["suffix"]


def _general_number(v: float | int) -> str:
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    fv = float(v)
    if not math.isfinite(fv):
        return str(fv)
    if abs(fv - round(fv)) < 1e-12:
        return str(int(round(fv)))
    return format(fv, ".10g")


def _format_date(value: Any, code: str) -> str:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day)
    elif isinstance(value, time):
        dt = datetime(2000, 1, 1, value.hour, value.minute, value.second)
    else:
        return str(value)
    if not code or code.strip().lower() == "general":
        if isinstance(value, datetime) or isinstance(value, time):
            return dt.strftime("%Y-%m-%d %H:%M")
        return dt.strftime("%Y-%m-%d")
    has_ampm = "am/pm" in code.lower()
    hour12 = dt.hour % 12 or 12
    # 词法
    toks: list[tuple[str, str]] = []
    i = 0
    n = len(code)
    while i < n:
        ch = code[i]
        if ch == '"':
            j = code.find('"', i + 1)
            if j < 0:
                j = n
            toks.append(("lit", code[i + 1:j]))
            i = j + 1
            continue
        if ch == "\\" and i + 1 < n:
            toks.append(("lit", code[i + 1]))
            i += 2
            continue
        if code[i:i + 5].lower() == "am/pm":
            toks.append(("ampm", code[i:i + 5]))
            i += 5
            continue
        low = code[i:].lower()
        matched = None
        for tok in ("yyyy", "mmmm", "dddd", "mmm", "ddd", "yy", "mm", "dd", "hh", "ss", "m", "d", "h", "s"):
            if low.startswith(tok):
                matched = tok
                break
        if matched:
            toks.append(("date", matched))
            i += len(matched)
        else:
            toks.append(("lit", ch))
            i += 1
    out: list[str] = []
    last_time = ""
    for idx, (kind, tok) in enumerate(toks):
        if kind == "lit":
            out.append(tok)
        elif kind == "ampm":
            out.append("PM" if dt.hour >= 12 else "AM")
        else:
            if tok in ("yyyy",):
                out.append(f"{dt.year:04d}")
            elif tok == "yy":
                out.append(f"{dt.year % 100:02d}")
            elif tok in ("mmmm", "mmm"):
                out.append(str(dt.month))
            elif tok == "mm":
                nxt = ""
                for k2, v2 in toks[idx + 1:]:
                    if k2 == "date":
                        nxt = v2
                        break
                    if k2 == "lit" and v2.strip() == "":
                        continue
                    break
                if last_time == "h" or nxt.startswith("s"):
                    out.append(f"{dt.minute:02d}")
                    last_time = "m"
                else:
                    out.append(f"{dt.month:02d}")
            elif tok == "m":
                nxt = ""
                for k2, v2 in toks[idx + 1:]:
                    if k2 == "date":
                        nxt = v2
                        break
                    if k2 == "lit" and v2.strip() == "":
                        continue
                    break
                if last_time == "h" or nxt.startswith("s"):
                    out.append(str(dt.minute))
                    last_time = "m"
                else:
                    out.append(str(dt.month))
            elif tok in ("dddd", "ddd"):
                out.append(str(dt.day))
            elif tok == "dd":
                out.append(f"{dt.day:02d}")
            elif tok == "d":
                out.append(str(dt.day))
            elif tok == "hh":
                out.append(f"{hour12 if has_ampm else dt.hour:02d}")
                last_time = "h"
            elif tok == "h":
                out.append(str(hour12 if has_ampm else dt.hour))
                last_time = "h"
            elif tok == "ss":
                out.append(f"{dt.second:02d}")
                last_time = "s"
            elif tok == "s":
                out.append(str(dt.second))
                last_time = "s"
    return "".join(out)


_DATE_CODE_RE = re.compile(r"(?:y{2,4}|d{1,4}|h{1,2}:|s{1,2})", re.I)


def _strip_format_noise(code: str) -> str:
    """去掉 [颜色/条件/货币] 与 "引号字面量"，用于判断格式是否为日期格式。"""
    s = re.sub(r'"([^"]|"")*"', "", code or "")
    s = re.sub(r"\[[^\]]*\]", "", s)
    return s


def format_display(value: Any, code: Optional[str] = None) -> str:
    """按 Excel 数字/日期格式近似显示单元格值（用于预览与列宽/截断估算）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (datetime, date, time)):
        return _format_date(value, code or "")
    if isinstance(value, str):
        if code:
            secs = _split_sections(code)
            if len(secs) >= 4:
                return secs[3]
        return value
    if not isinstance(value, (int, float)):
        return str(value)
    if not math.isfinite(float(value)):
        return str(value)
    if not code or code.strip().lower() in ("general", "@"):
        return _general_number(value)
    if _DATE_CODE_RE.search(_strip_format_noise(code)) and (isinstance(value, (int, float)) and abs(value) < 2958466):
        # 纯数字遇到日期格式：按 Excel 序列号近似（1899-12-30 起）
        try:
            from datetime import timedelta
            dt = datetime(1899, 12, 30) + timedelta(days=float(value))
            return _format_date(dt, code)
        except Exception:
            pass
    secs = _split_sections(code)
    parsed = [_parse_num_section(s) for s in secs]
    val = float(value)
    if val < 0:
        if len(parsed) >= 2:
            return _format_num_section(abs(val), parsed[1], True, False)
        return _format_num_section(abs(val), parsed[0], True, True)
    if val == 0 and len(parsed) >= 3:
        return _format_num_section(0.0, parsed[2], False, False)
    return _format_num_section(abs(val), parsed[0], False, False)


def is_percent_format(code: Optional[str]) -> bool:
    return bool(code) and "%" in str(code)


def estimate_text_px(text: str, family: str, size_pt: float, bold: bool = False) -> float:
    """近似测量文本在 96dpi 下的像素宽度。"""
    if not text:
        return 0.0
    try:
        return line_width_pt(text, family, size_pt, bold) * PX_PER_PT
    except Exception:
        return len(text) * size_pt * PX_PER_PT * 0.6


# ===========================================================================
# 二、条件格式的近似求值
# ===========================================================================
def _parse_local_range(rng: str) -> tuple[int, int, int, int]:
    """'B5:C9' / '$B$5:$C$9' -> (r1, c1, r2, c2) 0-based。"""
    s = str(rng).split("!")[-1].replace("$", "").strip()
    if ":" in s:
        a, b = s.split(":", 1)
        r1, c1 = fx.cell_to_rc(a)
        r2, c2 = fx.cell_to_rc(b)
        return min(r1, r2) - 1, min(c1, c2) - 1, max(r1, r2) - 1, max(c1, c2) - 1
    r, c = fx.cell_to_rc(s)
    return r - 1, c - 1, r - 1, c - 1


def cell_raw_value(cell: Any) -> Any:
    """预览/QA 使用的“可显示值”：公式取缓存值，普通单元格取原始值。"""
    if cell is None:
        return None
    if getattr(cell, "formula", None):
        return cell.cached
    return cell.value


def _sheet_value_provider(wb: Any):
    sheets = {s.name: s for s in wb.sheets}

    def provider(sheet_name: str, row: int, col: int) -> Any:
        sh = sheets.get(sheet_name)
        if sh is None:
            return None
        cell = sh.cells.get((row - 1, col - 1))
        return cell_raw_value(cell)

    return provider


def _numeric_values_in_rect(sheet: Any, r1: int, c1: int, r2: int, c2: int) -> list[float]:
    out: list[float] = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            v = cell_raw_value(sheet.cells.get((r, c)))
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append(float(v))
    return out


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    k = (len(sorted_vals) - 1) * max(0.0, min(1.0, pct / 100.0))
    lo = int(math.floor(k))
    hi = int(math.ceil(k))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def _cf_threshold(kind: str, val: Any, values: list[float], default: float) -> float:
    lo, hi = (min(values), max(values)) if values else (0.0, 1.0)
    kind = (kind or "min").lower()
    if kind == "min":
        return lo
    if kind == "max":
        return hi
    if kind in ("num", "number"):
        try:
            return float(val)
        except Exception:
            return default
    if kind == "percent":
        try:
            p = float(val)
        except Exception:
            p = default
        return lo + (hi - lo) * p / 100.0
    if kind == "percentile":
        try:
            p = float(val)
        except Exception:
            p = default
        return _percentile(sorted(values), p)
    return default


def _compare_cell(value: Any, criteria: str, v1: Any, v2: Any = None) -> bool:
    crit = str(criteria or "").strip().lower()
    op_map = {"greater than": ">", "less than": "<", "greater than or equal to": ">=",
              "less than or equal to": "<=", "equal to": "==", "not equal to": "!=",
              "=": "==", "<>": "!="}
    op = op_map.get(crit, crit)
    try:
        if isinstance(value, bool) or value is None:
            return False
        if not isinstance(value, (int, float)):
            try:
                if op in ("==", "!="):
                    return (str(value) == str(v1)) == (op == "==")
            except Exception:
                pass
            return False
        x = float(value)
        a = float(v1)
        if op in ("between", "not between"):
            b = float(v2)
            lo, hi = min(a, b), max(a, b)
            hit = lo <= x <= hi
            return hit if op == "between" else not hit
        if op in (">", "greater than"):
            return x > a
        if op in ("<", "less than"):
            return x < a
        if op in (">=",):
            return x >= a
        if op in ("<=",):
            return x <= a
        if op in ("==", "equal"):
            return abs(x - a) < 1e-9
        if op in ("!=", "<>"):
            return abs(x - a) >= 1e-9
    except Exception:
        return False
    return False


class _CFEngine:
    """对单个工作表的条件格式规则做近似求值（预览用）。"""

    def __init__(self, wb: Any, sheet: Any):
        self.wb = wb
        self.sheet = sheet
        self.rules: list[dict] = []
        self.provider = _sheet_value_provider(wb)
        for rule in getattr(sheet, "conditionals", []):
            rr = dict(rule)
            try:
                r1, c1, r2, c2 = _parse_local_range(rr["range"])
            except Exception:
                continue
            rr["_rect"] = (r1, c1, r2, c2)
            rr["_values"] = _numeric_values_in_rect(sheet, r1, c1, r2, c2)
            if rr.get("kind") == "formula":
                try:
                    rr["_ast"] = fx.parse_formula(rr.get("formula") or rr.get("options", {}).get("criteria", ""), sheet.name)
                except Exception:
                    rr["_ast"] = None
                rr["_shift"] = {}
            if rr.get("kind") in ("top", "bottom", "average", "duplicate", "unique"):
                vals = []
                for r in range(r1, r2 + 1):
                    for c in range(c1, c2 + 1):
                        vals.append(cell_raw_value(sheet.cells.get((r, c))))
                rr["_all_raw"] = vals
            self.rules.append(rr)
        self._cache: dict[tuple[int, int], list[dict]] = {}

    def effects(self, r: int, c: int) -> list[dict]:
        """返回该单元格上命中的规则效果列表（按规则顺序）。"""
        key = (r, c)
        if key in self._cache:
            return self._cache[key]
        out: list[dict] = []
        cell = self.sheet.cells.get((r, c))
        value = cell_raw_value(cell)
        for rule in self.rules:
            r1, c1, r2, c2 = rule["_rect"]
            if not (r1 <= r <= r2 and c1 <= c <= c2):
                continue
            kind = rule.get("kind")
            opts = rule.get("options", {})
            dxf = rule.get("dxf") or {}
            if kind == "data_bar":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    vals = rule.get("_values") or []
                    lo = min(vals) if vals else 0.0
                    hi = max(vals) if vals else 1.0
                    if opts.get("bar_axis_position") == "mid":
                        mid = (lo + hi) / 2.0
                        span = hi - mid
                    else:
                        mid = 0.0 if lo < 0 < hi else lo
                        span = max(abs(hi - mid), abs(mid - lo), 1e-9)
                    x = float(value)
                    if x >= mid:
                        start, end = mid, x
                        color = opts.get("bar_color") or "#C94B2E"
                    else:
                        start, end = x, mid
                        color = opts.get("bar_negative_color") or opts.get("bar_color") or "#B23A30"
                    out.append({"type": "data_bar", "start": (start - lo) / max(hi - lo, 1e-9),
                                "end": (end - lo) / max(hi - lo, 1e-9), "color": color,
                                "only": bool(opts.get("bar_only"))})
            elif kind == "color_scale":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    vals = rule.get("_values") or []
                    if vals:
                        cols = opts.get("colors") or [opts.get("min_color"), opts.get("mid_color"), opts.get("max_color")]
                        cols = [x for x in cols if x]
                        if len(cols) == 2:
                            lo = _cf_threshold(opts.get("min_type") or "min", opts.get("min_value"), vals, min(vals))
                            hi = _cf_threshold(opts.get("max_type") or "max", opts.get("max_value"), vals, max(vals))
                            t = 0.0 if hi == lo else (float(value) - lo) / (hi - lo)
                            t = max(0.0, min(1.0, t))
                            col = mix(cols[0], cols[1], t)
                        else:
                            lo = _cf_threshold(opts.get("min_type") or "min", opts.get("min_value"), vals, min(vals))
                            mid = _cf_threshold(opts.get("mid_type") or "percentile", opts.get("mid_value", 50), vals, _percentile(sorted(vals), 50))
                            hi = _cf_threshold(opts.get("max_type") or "max", opts.get("max_value"), vals, max(vals))
                            x = float(value)
                            if x <= mid:
                                t = 0.0 if mid == lo else (x - lo) / (mid - lo)
                                col = mix(cols[0], cols[1], max(0.0, min(1.0, t)))
                            else:
                                t = 0.0 if hi == mid else (x - mid) / (hi - mid)
                                col = mix(cols[1], cols[2], max(0.0, min(1.0, t)))
                        out.append({"type": "fill", "color": col})
            elif kind == "icon_set":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    vals = rule.get("_values") or []
                    if vals:
                        style = str(opts.get("icon_style") or "3_traffic_lights")
                        try:
                            n_icons = int(style[0])
                        except Exception:
                            n_icons = 3
                        lo, hi = min(vals), max(vals)
                        icons = opts.get("icons")
                        thresholds: list[float] = []
                        if icons:
                            for ic in icons[1:]:
                                thresholds.append(_cf_threshold(ic.get("type") or "percent", ic.get("value"), vals, 0))
                        else:
                            for k in range(1, n_icons):
                                thresholds.append(lo + (hi - lo) * (100.0 * k / n_icons) / 100.0)
                        tier = 0
                        for th in thresholds:
                            if float(value) >= th - 1e-12:
                                tier += 1
                        tier = max(0, min(n_icons - 1, tier))
                        idx = (n_icons - 1) - tier  # 0 = 最佳
                        if opts.get("reverse_icons"):
                            idx = n_icons - 1 - idx
                        out.append({"type": "icon", "style": style, "idx": idx, "n": n_icons,
                                    "only": bool(opts.get("icons_only"))})
            elif kind == "formula":
                ast = rule.get("_ast")
                if ast is not None:
                    dr, dc = r - r1, c - c1
                    key2 = (dr, dc)
                    if key2 not in rule["_shift"]:
                        try:
                            rule["_shift"][key2] = fx.shift_ast(ast, dr, dc)
                        except Exception:
                            rule["_shift"][key2] = None
                    shifted = rule["_shift"][key2]
                    if shifted is not None:
                        ctx = fx.EvalContext(self.provider, current_sheet=self.sheet.name, max_row_hint=200)
                        try:
                            res = fx.evaluate_ast(shifted, ctx)
                            if isinstance(res, list):
                                res = res[0] if res else None
                            hit = bool(res) if not isinstance(res, str) else res.upper() == "TRUE"
                        except Exception:
                            hit = False
                        if hit:
                            out.append({"type": "dxf", "dxf": dxf})
            elif kind == "cell":
                crit = opts.get("criteria") or "=="
                v1 = opts.get("value", opts.get("minimum"))
                v2 = opts.get("value2", opts.get("maximum"))
                if _compare_cell(value, crit, v1, v2):
                    out.append({"type": "dxf", "dxf": dxf})
            elif kind == "text":
                sval = "" if value is None else format_display(value, (cell.fmt or {}).get("num_format") if cell else None)
                sval_l = str(sval).lower()
                needle = str(opts.get("value") or "").lower()
                crit = str(opts.get("criteria") or "containing").lower()
                hit = False
                if crit in ("containing", "contains", "contains text"):
                    hit = needle in sval_l
                elif crit in ("not containing", "not contains"):
                    hit = needle not in sval_l
                elif crit in ("begins with", "starts with"):
                    hit = sval_l.startswith(needle)
                elif crit in ("ends with",):
                    hit = sval_l.endswith(needle)
                if hit and needle:
                    out.append({"type": "dxf", "dxf": dxf})
            elif kind in ("top", "bottom"):
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    n = int(opts.get("value") or 10)
                    nums = sorted([v for v in rule["_all_raw"] if isinstance(v, (int, float)) and not isinstance(v, bool)])
                    if kind == "top":
                        picked = nums[-n:] if n > 0 else []
                    else:
                        picked = nums[:n] if n > 0 else []
                    if float(value) in [float(x) for x in picked]:
                        out.append({"type": "dxf", "dxf": dxf})
            elif kind in ("duplicate", "unique"):
                raw = rule["_all_raw"]
                sval = cell_raw_value(cell)
                if sval is not None and sval != "":
                    cnt = sum(1 for x in raw if x == sval)
                    if (kind == "duplicate" and cnt > 1) or (kind == "unique" and cnt == 1):
                        out.append({"type": "dxf", "dxf": dxf})
            elif kind == "average":
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    vals = rule.get("_values") or []
                    if vals:
                        avg = sum(vals) / len(vals)
                        crit = str(opts.get("criteria") or "above").lower()
                        hit = (value > avg) if crit == "above" else ((value < avg) if crit == "below" else False)
                        if crit in ("above or equal", "above or equal to"):
                            hit = value >= avg
                        if crit in ("below or equal", "below or equal to"):
                            hit = value <= avg
                        if hit:
                            out.append({"type": "dxf", "dxf": dxf})
        self._cache[key] = out
        return out


# ===========================================================================
# 三、页面/单元格绘制基础
# ===========================================================================
def _col_px(width: float) -> float:
    """Excel 列宽（字符）→ 96dpi 像素。"""
    if not width or width <= 0:
        return 0.0
    return float(width) * 7.0 + 5.0


def _row_px(height_pt: float) -> float:
    return float(height_pt) * PX_PER_PT


def _fmt_bg(fmt: Optional[dict]) -> Optional[str]:
    if not fmt:
        return None
    v = fmt.get("bg_color")
    return _c(v) if v else None


def _border_spec(fmt: dict, side: str) -> tuple[float, str]:
    """返回 (线宽 base px, 颜色)。"""
    if not fmt:
        return 0.0, "#000000"
    style = fmt.get(side)
    if style is None:
        style = fmt.get("border", 0)
    try:
        style = int(style or 0)
    except Exception:
        style = 0
    if style <= 0:
        return 0.0, "#000000"
    color = fmt.get(side + "_color") or fmt.get("border_color") or "#000000"
    widths = {1: 1.0, 2: 2.0, 3: 1.0, 4: 1.0, 5: 3.0, 6: 1.5, 7: 0.8, 8: 1.2, 9: 1.2, 10: 1.2, 11: 1.0, 12: 1.0, 13: 1.0}
    return widths.get(style, 1.0), _c(color)


def _draw_borders(page: Image.Image, draw: ImageDraw.ImageDraw, rect: tuple[float, float, float, float], fmt: dict, s: float) -> None:
    x0, y0, x1, y1 = rect
    for side in ("top", "bottom", "left", "right"):
        w, color = _border_spec(fmt, side)
        if w <= 0:
            continue
        px = max(1.0, round(w * s * 0.9))
        if side == "top":
            draw.line([(x0, y0 + px / 2.0), (x1, y0 + px / 2.0)], fill=color, width=int(round(px)))
        elif side == "bottom":
            draw.line([(x0, y1 - px / 2.0), (x1, y1 - px / 2.0)], fill=color, width=int(round(px)))
        elif side == "left":
            draw.line([(x0 + px / 2.0, y0), (x0 + px / 2.0, y1)], fill=color, width=int(round(px)))
        else:
            draw.line([(x1 - px / 2.0, y0), (x1 - px / 2.0, y1)], fill=color, width=int(round(px)))


def _draw_icon(img: Image.Image, d: ImageDraw.ImageDraw, style: str, idx: int, n: int, x: float, y: float, size: float, theme: Any) -> None:
    """在 (x, y) 处画一个 size 大小的条件格式图标近似（idx 0 = 最佳）。"""
    palette_pos = _c(theme.c("positive"))
    palette_warn = _c(theme.c("warning"))
    palette_neg = _c(theme.c("negative"))

    def tone(i: int) -> str:
        if n <= 1:
            return _c(theme.c("muted"))
        t = i / (n - 1)
        if t <= 0.5:
            return mix(palette_pos, palette_warn, t * 2)
        return mix(palette_warn, palette_neg, (t - 0.5) * 2)

    color = tone(idx)
    cx, cy = x + size / 2.0, y + size / 2.0
    r = size * 0.42
    style_l = style.lower()
    if "arrow" in style_l:
        # 最差向下，最好向上；中间水平
        t = 0.0 if n <= 1 else idx / (n - 1)
        if t < 0.34:
            pts = [(cx, cy - r), (cx - r, cy + r * 0.7), (cx + r, cy + r * 0.7)]
        elif t < 0.67:
            pts = [(cx - r * 0.75, cy + r * 0.55), (cx - r * 0.75, cy - r * 0.55), (cx + r, cy)]
        else:
            pts = [(cx, cy + r), (cx - r, cy - r * 0.7), (cx + r, cy - r * 0.7)]
        d.polygon(pts, fill=color)
    elif "flag" in style_l:
        d.rectangle([cx - r * 0.75, cy - r, cx - r * 0.45, cy + r], fill=color)
        d.polygon([(cx - r * 0.45, cy - r), (cx + r, cy - r * 0.45), (cx - r * 0.45, cy + r * 0.05)], fill=color)
    elif "rating" in style_l or "star" in style_l or "quarter" in style_l:
        # 星/评分：用实心圆点数量近似等级
        filled = n - idx
        dot = size * 0.17
        gap = (size - dot * 1.0) / max(1, n)
        for i in range(n):
            px = x + gap * (i + 0.35)
            col = color if i < filled else _c(mix(theme.c("line"), theme.c("surface"), 0.35))
            d.ellipse([px, cy - dot, px + dot * 1.2, cy + dot], fill=col)
    elif "sign" in style_l:
        d.polygon([(cx - r, cy), (cx - r * 0.25, cy - r), (cx - r * 0.25, cy - r * 0.35), (cx + r, cy - r * 0.35),
                   (cx + r, cy + r * 0.35), (cx - r * 0.25, cy + r * 0.35), (cx - r * 0.25, cy + r)], fill=color)
    elif "symbol" in style_l:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
        if idx == 0:
            d.line([(cx - r * 0.45, cy), (cx - r * 0.1, cy + r * 0.35), (cx + r * 0.45, cy - r * 0.35)], fill="#FFFFFF", width=max(1, int(size * 0.12)))
        elif idx == n - 1:
            d.line([(cx - r * 0.35, cy - r * 0.35), (cx + r * 0.35, cy + r * 0.35)], fill="#FFFFFF", width=max(1, int(size * 0.12)))
            d.line([(cx + r * 0.35, cy - r * 0.35), (cx - r * 0.35, cy + r * 0.35)], fill="#FFFFFF", width=max(1, int(size * 0.12)))
    else:
        # 默认按红绿灯圆点
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)


def _text_block_layout(text: str, family: str, size_pt: float, bold: bool, wrap: bool,
                       avail_w_px: float, scale: float) -> list[str]:
    if not text:
        return []
    if not wrap:
        return text.split("\n") if "\n" in text else [text]
    max_w_pt = max(1.0, avail_w_px / max(1e-6, PX_PER_PT * scale))
    lines: list[str] = []
    for raw in str(text).split("\n"):
        lines.extend(wrap_text(raw, family, size_pt, bold, max_w_pt))
    return lines


def _draw_cell_text(page: Image.Image, rect: tuple[float, float, float, float], lines: list[str], font: Any,
                    size_pt: float, s: float, color: str, align: str, valign: str,
                    clip: tuple[float, float, float, float], pad_left: float, pad_right: float,
                    pad_top: float, pad_bottom: float, bold: bool = False, underline: bool = False) -> None:
    if not lines:
        return
    x0, y0, x1, y1 = rect
    cx0, cy0, cx1, cy1 = clip
    cw, chh = int(round(cx1 - cx0)), int(round(cy1 - cy0))
    if cw <= 1 or chh <= 1:
        return
    font_px = max(1, int(round(size_pt * PX_PER_PT * s)))
    line_h = font_px * 1.22
    block_h = line_h * len(lines)
    if valign == "top":
        ty = y0 + pad_top
    elif valign == "bottom":
        ty = y1 - pad_bottom - block_h
    else:
        ty = y0 + (y1 - y0 - block_h) / 2.0
    layer = Image.new("RGBA", (cw, chh), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    for i, line in enumerate(lines):
        if align == "center":
            tx = x0 + (x1 - x0) / 2.0
            anchor = "mt"
        elif align == "right":
            tx = x1 - pad_right
            anchor = "rt"
        else:
            tx = x0 + pad_left
            anchor = "lt"
        ly = ty + i * line_h + (line_h - font_px) / 2.0
        try:
            ld.text((tx - cx0, ly - cy0), line, font=font, fill=color, anchor=anchor)
        except Exception:
            ld.text((tx - cx0, ly - cy0), line, font=font, fill=color)
    page.paste(layer, (int(round(cx0)), int(round(cy0))), layer)


def _hex_alpha(hexcolor: str, alpha: int) -> tuple[int, int, int, int]:
    c = normalize_color(hexcolor)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), max(0, min(255, int(alpha)))

# ===========================================================================
# 四、原生图表的近似绘制（Pillow，2x 超采样）
# ===========================================================================
def chart_palette(theme: Any) -> list[str]:
    """主题化图表色序（xlsx.py 写入原生系列色与预览共用，保证色彩一致）。"""
    cols = [
        theme.c("accent"), theme.c("accent2"), theme.c("accent3"), theme.c("positive"),
        mix(theme.c("accent"), theme.c("accent2"), 0.5), theme.c("warning"), theme.c("negative"),
        mix(theme.c("accent2"), theme.c("accent3"), 0.5), theme.c("muted"),
    ]
    return ["#" + normalize_color(c) for c in cols]


def _nice_ticks(lo: float, hi: float, target: int = 5) -> tuple[float, float, list[float]]:
    lo, hi = float(lo), float(hi)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        lo, hi = 0.0, 1.0
    if hi <= lo:
        hi = lo + 1.0
    span = hi - lo
    raw = span / max(1, target)
    try:
        mag = 10 ** math.floor(math.log10(raw))
    except Exception:
        mag = 1.0
    norm = raw / mag
    if norm <= 1:
        step = 1 * mag
    elif norm <= 2:
        step = 2 * mag
    elif norm <= 2.5:
        step = 2.5 * mag
    elif norm <= 5:
        step = 5 * mag
    else:
        step = 10 * mag
    nlo = math.floor(lo / step + 1e-9) * step
    nhi = math.ceil(hi / step - 1e-9) * step
    ticks: list[float] = []
    i = 0
    while i < 40:
        x = nlo + i * step
        if x > nhi + step * 1e-6:
            break
        ticks.append(round(x, 10))
        i += 1
    if not ticks:
        ticks = [nlo, nhi]
    return float(nlo), float(nhi), ticks


def _axis_range(series: list[dict], stacked: bool, percent_stacked: bool) -> tuple[float, float, list[float]]:
    if percent_stacked:
        return _nice_ticks(0.0, 1.0, 4)
    if stacked:
        ncat = max([len(s["values"]) for s in series] or [0])
        pos = [0.0] * ncat
        neg = [0.0] * ncat
        for s in series:
            for i, v in enumerate(s["values"]):
                if v is None:
                    continue
                if v >= 0:
                    pos[i] += v
                else:
                    neg[i] += v
        lo, hi = min(neg + [0.0]), max(pos + [0.0])
    else:
        flat = [v for s in series for v in s["values"] if v is not None]
        if not flat:
            return _nice_ticks(0.0, 1.0, 4)
        lo, hi = min(flat), max(flat)
        lo = min(lo, 0.0)
        hi = max(hi, 0.0)
    if hi == lo:
        hi = lo + 1.0
    if hi > 0:
        hi *= 1.08
    if lo < 0:
        lo *= 1.08
    return _nice_ticks(lo, hi, 4)


def _chart_series(spec: dict, palette: list[str]) -> list[dict]:
    out: list[dict] = []
    for i, s in enumerate(spec.get("series") or []):
        vals: list[Optional[float]] = []
        raw_vals = s.get("values_raw") if s.get("values_raw") is not None else s.get("values")
        for v in (raw_vals or []):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                vals.append(float(v))
            else:
                vals.append(None)
        col = s.get("color") or palette[i % len(palette)]
        out.append({
            "name": str(s.get("name") or ("系列 %d" % (i + 1))),
            "values": vals,
            "color": _c(col),
            "type": str(s.get("type") or spec.get("kind") or "column"),
            "axis": str(s.get("axis") or "primary"),
        })
    return out


def _legend_row_layout(entries: list[tuple[str, str]], font: Any, max_width: float, sw: float, sw_gap: float, item_gap: float) -> list[list[tuple[str, str, float]]]:
    rows: list[list[tuple[str, str, float]]] = []
    cur: list[tuple[str, str, float]] = []
    cur_w = 0.0
    for label, color in entries:
        try:
            tw = font.getlength(label)
        except Exception:
            tw = len(label) * 8.0
        item_w = sw + sw_gap + tw
        if cur and cur_w + item_gap + item_w > max_width:
            rows.append(cur)
            cur = []
            cur_w = 0.0
        cur.append((label, color, item_w))
        cur_w += (item_gap if len(cur) > 1 else 0.0) + item_w
    if cur:
        rows.append(cur)
    return rows


def render_chart_image(spec: dict, theme: Any, s: float, palette: Optional[list[str]] = None) -> Image.Image:
    """把图表 IR 画成 RGBA 图像（尺寸 = width_px*s × height_px*s）。"""
    target_w = max(40, int(round(float(spec.get("width_px") or 480) * s)))
    target_h = max(30, int(round(float(spec.get("height_px") or 280) * s)))
    hf = 2
    u = s * hf
    W, H = target_w * hf, target_h * hf
    if palette is None:
        palette = chart_palette(theme)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    surface = _c(theme.c("surface"))
    ink = _c(theme.c("ink"))
    muted = _c(theme.c("muted"))
    line = _c(theme.c("line"))
    grid_color = _c(mix(theme.c("line"), theme.c("surface"), 0.45))
    body_family = theme.f("body")
    title_family = theme.f("display") or body_family
    title_color = _c(spec.get("title_color") or theme.c("ink"))
    subtitle_color = _c(spec.get("subtitle_color") or _c(mix(theme.c("ink"), theme.c("surface"), 0.42)))
    # 卡片背景（轻微圆角；原生图表为纯色填充）
    radius = max(2, int(round(min(10 * u, W / 10, H / 10))))
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=radius, fill=surface,
                        outline=_c(mix(theme.c("line"), theme.c("surface"), 0.45)), width=max(1, int(round(0.8 * u))))
    pad = 16 * u
    title_size = float(spec.get("title_size") or 13.5)
    body_size = float(spec.get("font_size") or 9.5)
    title = spec.get("title") or ""
    subtitle = spec.get("subtitle") or ""
    cursor = 13 * u
    tfont = _font(title_family, title_size, u, True)
    sfont = _font(body_family, max(8.0, title_size * 0.68), u, False)
    if title:
        try:
            d.text((pad, cursor), title, font=tfont, fill=title_color, anchor="lt")
        except Exception:
            d.text((pad, cursor), title, fill=title_color)
        cursor += title_size * PX_PER_PT * u * 1.28
    if subtitle:
        try:
            d.text((pad, cursor), subtitle, font=sfont, fill=subtitle_color, anchor="lt")
        except Exception:
            d.text((pad, cursor), subtitle, fill=subtitle_color)
        cursor += max(8.0, title_size * 0.68) * PX_PER_PT * u * 1.42
    text_top = cursor + (4 * u if (title or subtitle) else 0.0)

    kind = str(spec.get("kind") or "column").lower()
    series_all = _chart_series(spec, palette)
    cats = [str(c) for c in (spec.get("categories") or [])]
    ncat = max([len(cats)] + [len(s["values"]) for s in series_all] + [0])
    if len(cats) < ncat:
        cats = cats + [""] * (ncat - len(cats))
    for s_ in series_all:
        if len(s_["values"]) < ncat:
            s_["values"] = s_["values"] + [None] * (ncat - len(s_["values"]))
    stacked = bool(spec.get("stacked"))
    pct_stack = bool(spec.get("percent_stacked"))
    is_pie = kind in ("pie", "doughnut")
    total_negative = any(v is not None and v < 0 for s_ in series_all for v in s_["values"])
    if total_negative and kind in ("column", "bar") and not spec.get("allow_negative_bars"):
        stacked = stacked
    # 饼图点位色
    point_colors: list[str] = []
    if is_pie:
        cols = spec.get("point_colors") or spec.get("colors")
        if cols:
            point_colors = [_c(c) for c in cols]
        else:
            point_colors = [_c(c) for c in (palette * 3)[:max(1, ncat)]]
        while len(point_colors) < max(1, ncat):
            point_colors.append(_c(palette[len(point_colors) % len(palette)]))
    if is_pie:
        entries = [(cats[i] if i < len(cats) else "", point_colors[i % len(point_colors)]) for i in range(ncat)]
    else:
        entries = [(s_["name"], s_["color"]) for s_ in series_all]
    legend_on = bool(spec.get("legend", True)) and bool(entries) and spec.get("legend_position", "bottom") != "none"
    legend_pos = str(spec.get("legend_position") or "bottom").lower()
    if legend_pos not in ("bottom", "top", "right", "none"):
        legend_pos = "bottom"
    lsize = max(8.0, body_size - 0.5)
    lfont = _font(body_family, lsize, u, False)
    sw = 9 * u
    sw_gap = 6 * u
    item_gap = 18 * u
    lline_h = lsize * PX_PER_PT * u * 1.75
    legend_rows: list[list[tuple[str, str, float]]] = []
    legend_h = 0.0
    legend_w = 0.0
    if legend_on:
        if legend_pos in ("bottom", "top"):
            legend_rows = _legend_row_layout(entries, lfont, W - 2 * pad, sw, sw_gap, item_gap)
            legend_h = len(legend_rows) * lline_h + 4 * u
        else:
            legend_rows = [[(lab, col, sw + sw_gap + (lfont.getlength(lab) if hasattr(lfont, "getlength") else len(lab) * 8.0))] for lab, col in entries]
            legend_w = max(r[0][2] for r in legend_rows) + 12 * u
            legend_h = len(legend_rows) * lline_h

    plot_left = pad
    plot_right = W - pad
    plot_top = text_top
    plot_bottom = H - pad
    legend_area_top = 0.0
    legend_area_left = 0.0
    if legend_on:
        if legend_pos == "bottom":
            plot_bottom -= legend_h
            legend_area_top = plot_bottom + 4 * u
        elif legend_pos == "top":
            legend_area_top = plot_top
            plot_top += legend_h + 4 * u
        else:
            plot_right -= legend_w + 8 * u
            legend_area_left = plot_right + 8 * u

    def _draw_legend() -> None:
        if not legend_on:
            return
        if legend_pos in ("bottom", "top"):
            y = legend_area_top
            for row in legend_rows:
                total_w = sum(it[2] for it in row) + item_gap * (len(row) - 1)
                x = max(pad, (W - total_w) / 2.0)
                for label, color, item_w in row:
                    d.rounded_rectangle([x, y + (lline_h - sw * 0.72) / 2.0, x + sw, y + (lline_h + sw * 0.72) / 2.0],
                                        radius=max(1, int(round(2 * u))), fill=color)
                    try:
                        d.text((x + sw + sw_gap, y + lline_h / 2.0), label, font=lfont, fill=muted, anchor="lm")
                    except Exception:
                        d.text((x + sw + sw_gap, y), label, font=lfont, fill=muted)
                    x += item_w + item_gap
                y += lline_h
        else:
            y = plot_top
            for row in legend_rows:
                label, color, item_w = row[0]
                d.rounded_rectangle([legend_area_left, y + (lline_h - sw * 0.72) / 2.0, legend_area_left + sw, y + (lline_h + sw * 0.72) / 2.0],
                                    radius=max(1, int(round(2 * u))), fill=color)
                try:
                    d.text((legend_area_left + sw + sw_gap, y + lline_h / 2.0), label, font=lfont, fill=muted, anchor="lm")
                except Exception:
                    d.text((legend_area_left + sw + sw_gap, y), label, font=lfont, fill=muted)
                y += lline_h

    # ---------------- 饼图 / 环图 ----------------
    if is_pie:
        pw = max(10.0, plot_right - plot_left)
        ph = max(10.0, plot_bottom - plot_top)
        cx, cy = plot_left + pw / 2.0, plot_top + ph / 2.0
        vals = series_all[0]["values"] if series_all else [None] * ncat
        total = sum(v for v in vals if v is not None and v > 0)
        show_pct = spec.get("show_percentage")
        if show_pct is None:
            show_pct = True
        show_val = bool(spec.get("show_values", True)) and not show_pct
        show_cat = bool(spec.get("show_category", False))
        pct_fmt = spec.get("percentage_format") or "0.0%"
        num_fmt = spec.get("num_format") or "#,##0"
        labels_needed = show_pct or show_val or show_cat
        label_size = max(8.0, body_size - 1.0)
        labfont = _font(body_family, label_size, u, False)
        max_label_w = 0.0
        if labels_needed:
            for i, v in enumerate(vals):
                if v is None or v <= 0:
                    continue
                pieces = []
                if show_cat and i < len(cats):
                    pieces.append(cats[i])
                if show_pct:
                    pieces.append(format_display(v / total if total else 0.0, pct_fmt))
                if show_val:
                    pieces.append(format_display(v, num_fmt))
                try:
                    max_label_w = max(max_label_w, labfont.getlength(" ".join(pieces)))
                except Exception:
                    pass
        side_room = max_label_w + 14 * u if labels_needed else 0.0
        rad = max(8.0, min((pw - 2 * side_room) / 2.0, (ph - 8 * u) / 2.0) * 0.94)
        if rad < 6 * u:
            rad = max(6 * u, min(pw, ph) * 0.30)
        if total <= 0:
            try:
                d.text((cx, cy), "暂无数据", font=_font(body_family, body_size, u, False), fill=muted, anchor="mm")
            except Exception:
                pass
            _draw_legend()
        else:
            angle = -90.0
            slices: list[tuple[float, float, float, str, int]] = []
            for i, v in enumerate(vals):
                if v is None or v <= 0:
                    continue
                sweep = v / total * 360.0
                start, end = angle, angle + sweep
                col = point_colors[i % len(point_colors)]
                d.pieslice([cx - rad, cy - rad, cx + rad, cy + rad], start=start, end=end if sweep < 359.999 else start + 359.999,
                           fill=col, outline=surface, width=max(2, int(round(2.0 * u))))
                slices.append((start, end, v, col, i))
                angle = end
            if kind == "doughnut":
                hs = float(spec.get("hole_size") or 58.0)
                hs = max(10.0, min(90.0, hs))
                hr = rad * hs / 100.0
                d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=surface)
            if labels_needed:
                for start, end, v, col, i in slices:
                    mid = math.radians((start + end) / 2.0)
                    cosv, sinv = math.cos(mid), math.sin(mid)
                    lr = rad + 12 * u
                    tx = cx + cosv * lr
                    ty = cy + sinv * lr
                    pieces = []
                    if show_cat and i < len(cats):
                        pieces.append(cats[i])
                    if show_pct:
                        pieces.append(format_display(v / total if total else 0.0, pct_fmt))
                    if show_val:
                        pieces.append(format_display(v, num_fmt))
                    label = " ".join(pieces)
                    try:
                        tw = labfont.getlength(label)
                        th = label_size * PX_PER_PT * u
                    except Exception:
                        tw, th = len(label) * 8 * u, 12 * u
                    lx = tx if cosv >= 0 else tx - tw
                    ly = ty - th / 2.0
                    lx = max(pad, min(W - pad - tw, lx))
                    ly = max(plot_top, min(plot_bottom - th, ly))
                    try:
                        d.text((lx, ly), label, font=labfont, fill=ink, anchor="lt")
                    except Exception:
                        d.text((lx, ly), label, font=labfont, fill=ink)
            _draw_legend()
        try:
            img = img.resize((target_w, target_h), Image.LANCZOS)
        except Exception:
            pass
        return img

    # ---------------- 直角坐标系图表 ----------------
    base_kind = kind
    if base_kind == "combo":
        prim = [s_ for s_ in series_all if s_["axis"] != "secondary"]
        sec = [s_ for s_ in series_all if s_["axis"] == "secondary"]
        if not prim and sec:
            prim, sec = sec, []
        base_kind = prim[0]["type"] if prim else "column"
    else:
        prim = [s_ for s_ in series_all if s_["axis"] != "secondary"]
        sec = [s_ for s_ in series_all if s_["axis"] == "secondary"]
    horizontal = base_kind == "bar"
    stacked_eff = stacked or pct_stack
    num_fmt = spec.get("num_format") or "#,##0"
    sec_fmt = spec.get("secondary_num_format") or num_fmt
    p_fmt = num_fmt if ("%" in num_fmt or not pct_stack) else "0%"
    sec_has_stack = stacked_eff and any(str(x["type"]).lower() in ("column", "bar", "area") for x in sec)
    sec_pct_stack = pct_stack and any(str(x["type"]).lower() in ("column", "bar", "area") for x in sec)
    s_fmt = sec_fmt if ("%" in sec_fmt or not sec_pct_stack) else "0%"

    def _axis_range_for(group: list[dict], stacked_flag: bool, pct_flag: bool) -> tuple[float, float, list[float]]:
        stackable = ("column", "bar", "area")
        st = [x for x in group if str(x["type"]).lower() in stackable]
        rest = [x for x in group if str(x["type"]).lower() not in stackable]
        if stacked_flag and st:
            lo_, hi_, ticks_ = _axis_range(st, True, pct_flag)
            if rest:
                lo2, hi2, _t2 = _axis_range(rest, False, False)
                if lo2 < lo_ or hi2 > hi_:
                    return _nice_ticks(min(lo_, lo2), max(hi_, hi2), 4)
            return lo_, hi_, ticks_
        return _axis_range(group, False, False)

    p_lo, p_hi, p_ticks = _axis_range(prim, stacked_eff, pct_stack)
    if sec:
        s_lo, s_hi, s_ticks = _axis_range_for(sec, sec_has_stack, sec_pct_stack)
    else:
        s_lo, s_hi, s_ticks = 0.0, 1.0, []
    axis_size = max(7.5, body_size - 1.0)
    axfont = _font(body_family, axis_size, u, False)
    cat_size = max(7.5, body_size - 1.0)
    catfont = _font(body_family, cat_size, u, True)
    lab_size = max(7.5, body_size - 1.0)
    labfont = _font(body_family, lab_size, u, False)
    zfont = _font(body_family, lab_size, u, True)
    # 轴刻度文本
    plabels = [format_display(t, p_fmt) for t in p_ticks]
    slabels = [format_display(t, s_fmt) for t in s_ticks] if sec else []

    def _tw(font: Any, text: str) -> float:
        try:
            return float(font.getlength(text))
        except Exception:
            return len(text) * 8.0 * u

    def _series_fmt(sec_axis: bool, kind_: str) -> str:
        base_fmt = sec_fmt if sec_axis else num_fmt
        if pct_stack and kind_ in ("column", "bar", "area"):
            return base_fmt if "%" in base_fmt else "0%"
        return base_fmt

    def _bar_label_texts(s_: dict) -> list[str]:
        kind_ = str(s_["type"] or base_kind).lower()
        if kind_ not in ("column", "bar", "line", "area"):
            kind_ = base_kind
        if kind_ != "bar":
            return []
        sec_axis = s_["axis"] == "secondary"
        lab_fmt = _series_fmt(sec_axis, kind_)
        group: list[dict] = []
        if pct_stack:
            axis_group = sec if sec_axis else prim
            group = [s2 for s2 in axis_group if str(s2["type"] or "").lower() == "bar"] or axis_group
        labels: list[str] = []
        for i, value in enumerate(s_["values"]):
            if value is None:
                continue
            label_value = value
            if group:
                denom = sum(abs(x) for x in [s3["values"][i] for s3 in group] if x is not None) or 1.0
                label_value = value / denom
            labels.append(format_display(label_value, lab_fmt))
        return labels

    # 布局：先量出坐标轴占位
    plot_h_guess = max(10.0, plot_bottom - plot_top)
    plot_w_guess = max(10.0, plot_right - plot_left)
    top_h = 0.0
    if horizontal:
        slot_h = plot_h_guess / max(1, ncat)
        cat_lines_max = 1
        left_w = max([_tw(catfont, c) for c in cats] + [0.0]) + 12 * u
        bottom_h = axis_size * PX_PER_PT * u * 1.5 + 8 * u
        if sec:
            top_h = axis_size * PX_PER_PT * u * 1.5 + 8 * u
    else:
        slot_w = plot_w_guess / max(1, ncat)
        cat_lines_max = 1
        left_w = max([_tw(axfont, t) for t in plabels] + [0.0]) + 12 * u
        bottom_h = axis_size * PX_PER_PT * u * 1.5 + 8 * u
        # 类别标签行高：按 slot_w 折行（最多 2 行）
        for c in cats:
            lines = wrap_text(c, body_family, cat_size, False, max(6.0, (slot_w * 0.92) / (PX_PER_PT * u)), 0.0) if c else [""]
            if len(lines) > cat_lines_max:
                cat_lines_max = min(2, len(lines))
        bottom_h += (cat_lines_max - 1) * cat_size * PX_PER_PT * u * 1.35
    right_w = (max([_tw(axfont, t) for t in slabels] + [0.0]) + 12 * u) if (sec and not horizontal) else 0.0
    if horizontal and spec.get("show_values", True):
        # 横向条形的数值标签画在条形末端右侧，预留所有主轴 / 次轴条形系列的标签宽度避免贴边裁切
        bar_labels = [label for s_ in series_all for label in _bar_label_texts(s_)]
        if bar_labels:
            lab_w = max(_tw(labfont, label) for label in bar_labels) + 10 * u
            right_w = max(right_w, lab_w)
    pl = plot_left + left_w
    pr = plot_right - right_w
    pt = plot_top + top_h
    pb = plot_bottom - bottom_h
    if pr - pl < 10 * u or pb - pt < 10 * u:
        _draw_legend()
        try:
            img = img.resize((target_w, target_h), Image.LANCZOS)
        except Exception:
            pass
        return img

    def py(v: float) -> float:
        return pt + (p_hi - v) / (p_hi - p_lo) * (pb - pt)

    def px_(v: float) -> float:
        return pl + (v - p_lo) / (p_hi - p_lo) * (pr - pl)

    def sy(v: float) -> float:
        return pt + (s_hi - v) / (s_hi - s_lo) * (pb - pt)

    def sx(v: float) -> float:
        return pl + (v - s_lo) / (s_hi - s_lo) * (pr - pl)

    grid_w = max(1, int(round(0.65 * u)))
    axis_w = max(1, int(round(0.9 * u)))
    # 网格与刻度
    if not horizontal:
        for t in p_ticks:
            yy = py(t)
            if spec.get("grid", True):
                d.line([(pl, yy), (pr, yy)], fill=grid_color, width=grid_w)
            try:
                d.text((pl - 7 * u, yy), format_display(t, p_fmt), font=axfont, fill=muted, anchor="rm")
            except Exception:
                pass
        d.line([(pl, pb), (pr, pb)], fill=line, width=axis_w)
        if sec:
            for t in s_ticks:
                yy = sy(t)
                try:
                    d.text((pr + 7 * u, yy), format_display(t, s_fmt), font=axfont, fill=muted, anchor="lm")
                except Exception:
                    pass
    else:
        for t in p_ticks:
            xx = px_(t)
            if spec.get("grid", True):
                d.line([(xx, pt), (xx, pb)], fill=grid_color, width=grid_w)
            try:
                d.text((xx, pb + 8 * u), format_display(t, p_fmt), font=axfont, fill=muted, anchor="mt")
            except Exception:
                pass
        d.line([(pl, pt), (pl, pb)], fill=line, width=axis_w)
        if sec:
            for t in s_ticks:
                xx = sx(t)
                try:
                    d.text((xx, pt - 8 * u), format_display(t, s_fmt), font=axfont, fill=muted, anchor="mb")
                except Exception:
                    pass
    slot_w = (pr - pl) / max(1, ncat)
    slot_h = (pb - pt) / max(1, ncat)
    # 类别标签
    if horizontal:
        for i, c in enumerate(cats):
            # Excel 横向条形图默认第一项在最下方
            yy = pt + (ncat - 1 - i + 0.5) * slot_h
            try:
                d.text((pl - 8 * u, yy), c, font=catfont, fill=muted, anchor="rm")
            except Exception:
                pass
    else:
        for i, c in enumerate(cats):
            xx = pl + (i + 0.5) * slot_w
            if not c:
                continue
            lines = wrap_text(c, body_family, cat_size, False, max(6.0, (slot_w * 0.92) / (PX_PER_PT * u)), 0.0)
            if len(lines) > 2:
                lines = lines[:2]
            for li, line in enumerate(lines):
                try:
                    d.text((xx, pb + 7 * u + li * cat_size * PX_PER_PT * u * 1.35), line, font=catfont, fill=muted, anchor="mt")
                except Exception:
                    pass

    def _readable_text(bg: str) -> str:
        try:
            return "#" + normalize_color(readable_on(normalize_color(bg), normalize_color(ink), "FFFFFF"))
        except Exception:
            return "#FFFFFF"

    def _draw_data_label(x: float, y: float, text: str, anchor: str, color: str = ink, bold: bool = False) -> None:
        if not text:
            return
        fnt = zfont if bold else labfont
        try:
            d.text((x, y), text, font=fnt, fill=color, anchor=anchor)
        except Exception:
            pass

    zero_y = py(0.0) if p_lo <= 0.0 <= p_hi else (pb if p_hi <= 0 else pt)
    zero_x = px_(0.0) if p_lo <= 0.0 <= p_hi else (pl if p_hi <= 0 else pr)
    zero_y2 = sy(0.0) if s_lo <= 0.0 <= s_hi else (pb if s_hi <= 0 else pt)
    zero_x2 = sx(0.0) if s_lo <= 0.0 <= s_hi else (pl if s_hi <= 0 else pr)

    def _draw_point_series(s_: dict, axis_vals: tuple[float, float, float], kind_: str, draw_labels: bool = True) -> None:
        color = s_["color"]
        vals = s_["values"]
        lo_, hi_, _t = axis_vals
        sec_axis = s_["axis"] == "secondary"
        axis_group = sec if sec_axis else prim
        ymap = sy if sec_axis else py
        xmap = sx if sec_axis else px_
        zy = zero_y2 if sec_axis else zero_y
        zx = zero_x2 if sec_axis else zero_x
        lab_fmt = _series_fmt(sec_axis, kind_)

        def _stack_group(preferred: tuple[str, ...]) -> list[dict]:
            grp = [s2 for s2 in axis_group if str(s2["type"] or "").lower() in preferred]
            return grp or axis_group

        def _pct_denom(group: list[dict], i: int) -> float:
            return sum(abs(x) for x in [s3["values"][i] for s3 in group] if x is not None) or 1.0

        if kind_ == "line":
            pts: list[tuple[float, float]] = []
            for i, v in enumerate(vals):
                if v is None:
                    if len(pts) >= 2:
                        d.line(pts, fill=color, width=max(2, int(round(2.25 * PX_PER_PT * u))), joint="curve")
                    pts = []
                    continue
                xx = pl + (i + 0.5) * slot_w
                yy = ymap(v)
                pts.append((xx, yy))
            if len(pts) >= 2:
                d.line(pts, fill=color, width=max(2, int(round(2.25 * PX_PER_PT * u))), joint="curve")
            mr = max(2.0, 2.7 * u)
            ow = max(1, int(round(0.8 * u)))
            for i, v in enumerate(vals):
                if v is None:
                    continue
                xx = pl + (i + 0.5) * slot_w
                yy = ymap(v)
                d.ellipse([xx - mr, yy - mr, xx + mr, yy + mr], fill=surface, outline=color, width=ow)
                if draw_labels and show_values:
                    _draw_data_label(xx, yy - mr - 4 * u, format_display(v, lab_fmt), "mb")
        elif kind_ == "area":
            # 累积值
            if stacked_eff:
                group = _stack_group(("area", "column", "bar"))
                order = [k for k, s2 in enumerate(group) if s2 is s_ or s2["name"] == s_["name"]]
                idx_in = order[0] if order else 0
                lower = [0.0] * ncat
                upper = [0.0] * ncat
                denoms = [_pct_denom(group, i) for i in range(ncat)] if pct_stack else [1.0] * ncat
                for k in range(idx_in + 1):
                    sk = group[k]
                    for i in range(ncat):
                        v = sk["values"][i]
                        if v is None:
                            continue
                        vv = (v / denoms[i]) if pct_stack else v
                        if k == idx_in:
                            upper[i] = lower[i] + vv
                        else:
                            lower[i] += vv
                pts_u = [(pl + (i + 0.5) * slot_w, ymap(upper[i])) for i in range(ncat)]
                pts_l = [(pl + (i + 0.5) * slot_w, ymap(lower[i])) for i in range(ncat)]
                poly = pts_u + list(reversed(pts_l))
                fill_c = color
                if len(poly) >= 3:
                    d.polygon(poly, fill=fill_c)
                if len(pts_u) >= 2:
                    d.line(pts_u, fill=color, width=max(2, int(round(1.75 * PX_PER_PT * u))), joint="curve")
                if draw_labels and show_values:
                    for i in range(ncat):
                        v = s_["values"][i]
                        if v is None:
                            continue
                        lv = (v / denoms[i]) if pct_stack else v
                        _draw_data_label(pl + (i + 0.5) * slot_w, ymap(upper[i]) - 4 * u, format_display(lv, lab_fmt), "mb")
            else:
                pts = [(pl + (i + 0.5) * slot_w, ymap(v)) for i, v in enumerate(vals) if v is not None]
                if len(pts) >= 1:
                    poly = [(pts[0][0], zy)] + pts + [(pts[-1][0], zy)]
                    fill_c = _c(mix(color, surface, 0.30))
                    d.polygon(poly, fill=fill_c)
                if len(pts) >= 2:
                    d.line(pts, fill=color, width=max(2, int(round(2.1 * PX_PER_PT * u))), joint="curve")
                if draw_labels and show_values:
                    for i, v in enumerate(vals):
                        if v is None:
                            continue
                        _draw_data_label(pl + (i + 0.5) * slot_w, ymap(v) - 4 * u, format_display(v, lab_fmt), "mb")
        elif kind_ == "bar":
            if stacked_eff:
                group = _stack_group(("bar",))
                order = [k for k, s2 in enumerate(group) if s2 is s_ or s2["name"] == s_["name"]]
                idx_in = order[0] if order else 0
                bw = slot_h * 0.56
                for i, v in enumerate(vals):
                    if v is None:
                        continue
                    denom = _pct_denom(group, i) if pct_stack else 1.0
                    vv = (v / denom) if pct_stack else v
                    lower = 0.0
                    for k in range(idx_in):
                        xk = group[k]["values"][i]
                        if xk is not None:
                            lower += (xk / denom) if pct_stack else xk
                    upper = lower + vv
                    yy = pt + (ncat - 1 - i + 0.5) * slot_h
                    x0_, x1_ = xmap(lower), xmap(upper)
                    d.rectangle([min(x0_, x1_), yy - bw / 2.0, max(x0_, x1_), yy + bw / 2.0], fill=color)
                    if draw_labels and show_values:
                        lab = format_display(vv if pct_stack else v, lab_fmt)
                        if vv >= 0:
                            _draw_data_label(max(x0_, x1_) + 5 * u, yy, lab, "lm")
                        else:
                            _draw_data_label(min(x0_, x1_) - 5 * u, yy, lab, "rm")
            else:
                # 分组横向条形：同一类别槽内按系列顺序上下排列
                bar_series = [s2 for s2 in series_all if (str(s2["type"] or "bar").lower() == "bar")]
                nbar = max(1, len(bar_series))
                try:
                    bi = [k for k, s2 in enumerate(bar_series) if s2 is s_ or s2["name"] == s_["name"]][0]
                except Exception:
                    bi = 0
                group_h = slot_h * 0.64
                bh = group_h / nbar
                inner_gap = bh * 0.12
                for i, v in enumerate(vals):
                    if v is None:
                        continue
                    yy = pt + (ncat - 1 - i + 0.5) * slot_h - group_h / 2.0 + bi * bh + inner_gap / 2.0
                    if v >= 0:
                        x0_, x1_ = zx, xmap(v)
                    else:
                        x0_, x1_ = xmap(v), zx
                    d.rectangle([min(x0_, x1_), yy, max(x0_, x1_), yy + bh - inner_gap], fill=color)
                    if draw_labels and show_values:
                        lab = format_display(v, lab_fmt)
                        if v >= 0:
                            _draw_data_label(max(x0_, x1_) + 5 * u, yy + (bh - inner_gap) / 2.0, lab, "lm")
                        else:
                            _draw_data_label(min(x0_, x1_) - 5 * u, yy + (bh - inner_gap) / 2.0, lab, "rm")
        else:  # column
            if stacked_eff or pct_stack:
                group = _stack_group(("column",))
                bw = slot_w * 0.56
                order = [k for k, s2 in enumerate(group) if s2 is s_ or s2["name"] == s_["name"]]
                idx_in = order[0] if order else 0
                for i, v in enumerate(vals):
                    if v is None:
                        continue
                    denom = _pct_denom(group, i) if pct_stack else 1.0
                    vv = (v / denom) if pct_stack else v
                    lower = 0.0
                    for k in range(idx_in):
                        xk = group[k]["values"][i]
                        if xk is not None:
                            vk = (xk / denom) if pct_stack else xk
                            lower += vk
                    upper = lower + vv
                    xx = pl + (i + 0.5) * slot_w
                    y_a, y_b = ymap(lower), ymap(upper)
                    top_, bot_ = min(y_a, y_b), max(y_a, y_b)
                    d.rectangle([xx - bw / 2.0, top_, xx + bw / 2.0, bot_], fill=color)
                    if draw_labels and show_values:
                        lab = format_display(vv if pct_stack else v, lab_fmt)
                        tw = _tw(labfont, lab)
                        if (bot_ - top_) > lab_size * PX_PER_PT * u * 1.35 and tw < bw * 0.95:
                            _draw_data_label(xx, (top_ + bot_) / 2.0, lab, "mm", _readable_text(color))
                        elif (bot_ - top_) > 4 * u:
                            _draw_data_label(xx, top_ - 3 * u, lab, "mb", ink)
            else:
                # 同轴的一组柱状系列
                bar_series = [s2 for s2 in series_all if (s2["type"] or "column") in ("column",)]
                nbar = max(1, len(bar_series))
                try:
                    bi = [k for k, s2 in enumerate(bar_series) if s2 is s_ or s2["name"] == s_["name"]][0]
                except Exception:
                    bi = 0
                group_w = slot_w * 0.64
                bw = group_w / nbar
                inner_gap = bw * 0.10
                for i, v in enumerate(vals):
                    if v is None:
                        continue
                    xx = pl + (i + 0.5) * slot_w - group_w / 2.0 + bi * bw + inner_gap / 2.0
                    y_top = ymap(v)
                    top_, bot_ = min(y_top, zy), max(y_top, zy)
                    d.rectangle([xx, top_, xx + bw - inner_gap, bot_], fill=color)
                    if draw_labels and show_values:
                        lab = format_display(v, lab_fmt)
                        if v >= 0:
                            _draw_data_label(xx + (bw - inner_gap) / 2.0, top_ - 4 * u, lab, "mb")
                        else:
                            _draw_data_label(xx + (bw - inner_gap) / 2.0, bot_ + 3 * u, lab, "mt")

    show_values = bool(spec.get("show_values", True))
    # 先画面积，再画柱，再画线（避免线被遮挡）
    def _ordered(group: list[dict]) -> list[dict]:
        order = {"area": 0, "column": 1, "bar": 1, "line": 2}
        return sorted(group, key=lambda x: order.get(str(x["type"]).lower(), 1))

    for s_ in _ordered(prim):
        k_ = str(s_["type"] or base_kind).lower()
        if k_ not in ("column", "bar", "line", "area"):
            k_ = base_kind
        _draw_point_series(s_, (p_lo, p_hi, p_ticks), k_, True)
    for s_ in _ordered(sec):
        k_ = str(s_["type"] or "line").lower()
        _draw_point_series(s_, (s_lo, s_hi, s_ticks), k_ if k_ in ("column", "bar", "line", "area") else "line", True)
    _draw_legend()
    try:
        img = img.resize((target_w, target_h), Image.LANCZOS)
    except Exception:
        pass
    return img


def _font(family: str, size_pt: float, u: float, bold: bool = False) -> Any:
    return pil_font(family, max(1, int(round(size_pt * PX_PER_PT * u))), bold)


# ===========================================================================
# 五、整页渲染
# ===========================================================================
_HF_CODE_RE = re.compile(r"&(L|C|R)")


def _render_hf_text(text: str, sheet: Any, wb: Any) -> list[tuple[str, str]]:
    """解析 Excel 页眉页脚字符串 -> [(align, text)]；align: L/C/R。"""
    if not text:
        return []
    text = str(text)
    # 去掉字体/字号/颜色控制码
    text = re.sub(r'&"[^"]*"', "", text)
    text = re.sub(r"&[0-9]{1,2}", "", text)
    text = re.sub(r"&K[0-9A-Fa-f]{6}", "", text)
    text = text.replace("&&", "\x00")
    today = datetime.now().strftime("%Y-%m-%d")
    parts: list[tuple[str, str]] = []
    matches = list(_HF_CODE_RE.finditer(text))
    if not matches:
        return [("L", text.replace("\x00", "&"))]
    for i, m in enumerate(matches):
        align = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        seg = text[start:end]
        seg = seg.replace("&P", "1").replace("&N", "1").replace("&D", today).replace("&T", datetime.now().strftime("%H:%M"))
        seg = seg.replace("&A", getattr(sheet, "name", "")).replace("&F", getattr(wb, "__class__", type(wb)).__name__)
        seg = seg.replace("\x00", "&")
        parts.append((align, seg))
    return parts


def _draw_header_footer(page: Image.Image, parts: list[tuple[str, str]], y_center: float, left_x: float, right_x: float,
                        theme: Any, s: float) -> None:
    if not parts:
        return
    draw = ImageDraw.Draw(page)
    f = pil_font(theme.f("body"), max(8, int(round(8.0 * PX_PER_PT * s))), False)
    color = _c(mix(theme.c("muted"), theme.c("bg"), 0.15))
    for align, seg in parts:
        if not seg:
            continue
        if align == "L":
            tx, anchor = left_x, "lm"
        elif align == "C":
            tx, anchor = page.width / 2.0, "mm"
        else:
            tx, anchor = right_x, "rm"
        try:
            draw.text((tx, y_center), seg, font=f, fill=color, anchor=anchor)
        except Exception:
            draw.text((tx, y_center), seg, font=f, fill=color)


def _sheet_grid(sheet: Any) -> tuple[list[float], list[float]]:
    try:
        max_r, max_c = sheet.used_bounds()
    except Exception:
        max_r, max_c = -1, -1
    if max_r < 0 or max_c < 0:
        return [], []
    widths = [float(sheet.col_widths.get(c, sheet.default_col_width)) for c in range(max_c + 1)]
    heights = [float(sheet.row_heights.get(r, sheet.default_row_height)) for r in range(max_r + 1)]
    return widths, heights


def render_sheet(wb: Any, sheet: Any, out_path: str | os.PathLike) -> dict:
    """渲染单个工作表为一张 PNG（近似印刷版式）。返回 {path,width,height}。"""
    theme = wb.theme
    bg_hex = theme.c("bg")
    page_bg = _c(bg_hex)
    ink = _c(theme.c("ink"))
    surface = _c(theme.c("surface"))
    pc = dict(getattr(sheet, "print_cfg", {}) or {})
    orientation = str(pc.get("orientation") or "landscape").lower()
    paper = str(pc.get("paper") or "A4").upper()
    base_w, base_h = PAPER_PX.get(paper, PAPER_PX["A4"])
    landscape = orientation.startswith("land")
    page_w_base, page_h_base = (base_h, base_w) if landscape else (base_w, base_h)
    target_w = 1754 if landscape else 1240
    base_scale = target_w / float(page_w_base)
    target_h = int(round(page_h_base * base_scale))

    widths, heights = _sheet_grid(sheet)
    n_r, n_c = len(heights), len(widths)
    col_w_base = [_col_px(w) for w in widths]
    row_h_base = [_row_px(h) for h in heights]
    content_w_base = sum(col_w_base)
    content_h_base = sum(row_h_base)
    margins = pc.get("margins") or {}
    ml = float(margins.get("left", 0.4))
    mr = float(margins.get("right", 0.4))
    mt = float(margins.get("top", 0.55))
    mb = float(margins.get("bottom", 0.6))
    fit_w = pc.get("fit_width", 1)
    fit = 1.0
    if content_w_base > 0 and fit_w and int(fit_w) >= 1:
        printable_w_base = page_w_base - (ml + mr) * 96.0
        if printable_w_base > 20 and content_w_base > printable_w_base:
            fit = printable_w_base / content_w_base
    s = base_scale * fit
    left = ml * 96.0 * s
    right_room = mr * 96.0 * s
    top = mt * 96.0 * s
    bottom_room = max(mb * 96.0 * s, 34.0 * s)
    content_w = content_w_base * s
    content_h = content_h_base * s
    page_w = target_w
    if content_w + left + right_room > page_w + 0.5 and not (fit_w and int(fit_w) >= 1):
        page_w = int(math.ceil(left + content_w + right_room))
    page_h = max(target_h, int(math.ceil(top + content_h + bottom_room + 10.0 * s)))
    page = Image.new("RGB", (page_w, page_h), "#FFFFFF")
    draw = ImageDraw.Draw(page)
    # 纸面底色（对应写入到 used range 的背景填充）
    if content_w > 0 and content_h > 0:
        draw.rectangle([round(left), round(top), round(left + content_w), round(top + content_h)], fill=page_bg)
    col_w = [w * s for w in col_w_base]
    row_h = [h * s for h in row_h_base]
    col_x = [left]
    for w in col_w:
        col_x.append(col_x[-1] + w)
    row_y = [top]
    for h in row_h:
        row_y.append(row_y[-1] + h)
    # 网格线（默认关闭；gridlines=True 时显示）
    if getattr(sheet, "gridlines", False) and content_w > 0 and content_h > 0:
        gcol = _c(mix(theme.c("line"), theme.c("bg"), 0.35))
        for x in col_x:
            draw.line([(x, top), (x, top + content_h)], fill=gcol, width=1)
        for y in row_y:
            draw.line([(left, y), (left + content_w, y)], fill=gcol, width=1)
    # 合并映射
    merge_map: dict[tuple[int, int], dict] = {}
    covered: set[tuple[int, int]] = set()
    for m in getattr(sheet, "merges", []):
        merge_map[(m["r1"], m["c1"])] = m
        for rr in range(m["r1"], m["r2"] + 1):
            for cc in range(m["c1"], m["c2"] + 1):
                if (rr, cc) != (m["r1"], m["c1"]):
                    covered.add((rr, cc))
    cf_engine = _CFEngine(wb, sheet)
    cells = sheet.cells
    body_family = theme.f("body")
    for r in range(n_r):
        if r >= len(row_h):
            break
        for c in range(n_c):
            if c >= len(col_w):
                break
            if (r, c) in covered:
                continue
            is_merged = (r, c) in merge_map
            cell = cells.get((r, c))
            fmt: dict = {}
            rect: tuple[float, float, float, float]
            if is_merged:
                m = merge_map[(r, c)]
                rect = (col_x[c], row_y[r], col_x[min(m["c2"] + 1, len(col_x) - 1)], row_y[min(m["r2"] + 1, len(row_y) - 1)])
                if cell is not None and cell.fmt:
                    fmt = cell.fmt
                elif m.get("format"):
                    fmt = m["format"]
                elif cell is None:
                    continue
            else:
                if cell is None:
                    continue
                fmt = cell.fmt or {}
                rect = (col_x[c], row_y[r], col_x[c + 1], row_y[r + 1])
            x0, y0, x1, y1 = rect
            if x1 - x0 < 0.5 or y1 - y0 < 0.5:
                continue
            effects = []
            try:
                effects = cf_engine.effects(r, c)
            except Exception:
                effects = []
            if is_merged:
                effects = [e for e in effects if e.get("type") in ("fill", "dxf")]
            bg = _fmt_bg(fmt)
            data_bar = None
            icon = None
            dxf_font_color = None
            dxf_bold = None
            for e in effects:
                typ = e.get("type")
                if typ == "fill":
                    bg = _c(e.get("color"))
                elif typ == "dxf":
                    dx = e.get("dxf") or {}
                    if dx.get("bg_color"):
                        bg = _c(dx["bg_color"])
                    if dx.get("font_color"):
                        dxf_font_color = _c(dx["font_color"])
                    if dx.get("bold") is not None:
                        dxf_bold = bool(dx.get("bold"))
                elif typ == "data_bar":
                    data_bar = e
                elif typ == "icon":
                    icon = e
            if bg:
                draw.rectangle([x0, y0, x1, y1], fill=bg)
            # 文本值 → 显示文本
            raw_val = cell_raw_value(cell) if cell is not None else None
            num_code = fmt.get("num_format")
            if cell is None:
                text = ""
            elif isinstance(raw_val, str):
                text = raw_val
            else:
                text = format_display(raw_val, num_code)
            bar_only = bool(data_bar and data_bar.get("only"))
            icon_only = bool(icon and icon.get("only"))
            # 数据条
            if data_bar is not None and not is_merged:
                st_ = max(0.0, min(1.0, float(data_bar.get("start", 0.0))))
                en_ = max(0.0, min(1.0, float(data_bar.get("end", 0.0))))
                bx0 = x0 + (x1 - x0) * min(st_, en_) + 1.2 * s
                bx1 = x0 + (x1 - x0) * max(st_, en_) - 1.2 * s
                if bx1 - bx0 >= 1.0:
                    inset = max(1.5 * s, min(4.0 * s, (y1 - y0) * 0.16))
                    try:
                        draw.rounded_rectangle([bx0, y0 + inset, bx1, y1 - inset], radius=min(4.0 * s, (bx1 - bx0) / 2.0, (y1 - y0 - 2 * inset) / 2.0),
                                               fill=_c(data_bar.get("color") or theme.c("accent")))
                    except Exception:
                        draw.rectangle([bx0, y0 + inset, bx1, y1 - inset], fill=_c(data_bar.get("color") or theme.c("accent")))
            # 边框
            try:
                _draw_borders(page, draw, rect, fmt, s)
            except Exception:
                pass
            # 字体/对齐
            family = fmt.get("font_name") or body_family
            size_pt = float(fmt.get("font_size") or 10.0)
            bold = bool(fmt.get("bold"))
            if dxf_bold is not None:
                bold = dxf_bold
            color = _c(fmt.get("font_color") or ink)
            if dxf_font_color:
                color = dxf_font_color
            align = str(fmt.get("align") or ("right" if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool) else "left")).lower()
            if align in ("centre",):
                align = "center"
            if align not in ("left", "center", "right"):
                align = "left"
            valign = str(fmt.get("valign") or "vcenter").lower()
            wrap = bool(fmt.get("text_wrap"))
            indent = int(fmt.get("indent") or 0)
            pad_left = (5.0 + indent * 7.0) * s
            pad_right = 5.0 * s
            pad_top = 2.0 * s
            pad_bottom = 2.0 * s
            icon_size = 0.0
            if icon is not None and not is_merged:
                icon_size = min((y1 - y0) * 0.56, 14.0 * s)
                ix, iy = x0 + 6.0 * s, y0 + ((y1 - y0) - icon_size) / 2.0
                try:
                    _draw_icon(page, draw, str(icon.get("style") or "3_traffic_lights"), int(icon.get("idx") or 0), int(icon.get("n") or 3), ix, iy, icon_size, theme)
                    page_rgba = page  # page is RGB; drawing already applied
                except Exception:
                    pass
                pad_left = 6.0 * s + icon_size + 5.0 * s
            if icon_only:
                text = ""
            if bar_only:
                text = ""
            if text:
                inner_w = max(4.0, (x1 - x0) - pad_left - pad_right)
                inner_h = max(4.0, (y1 - y0) - pad_top - pad_bottom)
                lines = _text_block_layout(text, family, size_pt, bold, wrap, inner_w, s)
                clip = (x0 + 0.5, y0 + 0.5, x1 - 0.5, y1 - 0.5)
                if not wrap and not is_merged and align == "left" and icon is None:
                    # 与 Excel 相同：左侧文本可溢出到右侧空单元格
                    cc = c + 1
                    while cc < n_c and (r, cc) not in cells and (r, cc) not in covered and (r, cc) not in merge_map and cc < len(col_w) + 1:
                        clip = (clip[0], clip[1], min(col_x[cc + 1] if cc + 1 < len(col_x) else x1, left + content_w), clip[3])
                        cc += 1
                try:
                    fnt = pil_font(family, max(1, int(round(size_pt * PX_PER_PT * s))), bold)
                    _draw_cell_text(page, rect, lines, fnt, size_pt, s, color, align, valign, clip,
                                    pad_left, pad_right, pad_top, pad_bottom, bold)
                except Exception:
                    pass
    # 图片（位于图表之下/按插入顺序，简化处理：先图片后图表）
    for im_spec in getattr(sheet, "images", []):
        try:
            src = im_spec.get("path")
            if not src or not os.path.isfile(src):
                continue
            im = Image.open(src)
            im = im.convert("RGBA")
            xs = float(im_spec.get("x_scale") or 1.0)
            ys = float(im_spec.get("y_scale") or 1.0)
            tw = max(1, int(round(im.width * xs * s)))
            th = max(1, int(round(im.height * ys * s)))
            im = im.resize((tw, th), Image.LANCZOS)
            c_ = int(im_spec.get("col") or 0)
            r_ = int(im_spec.get("row") or 0)
            ix = left + (sum(col_w_base[:c_]) if c_ > 0 else 0.0) * s + float(im_spec.get("x_offset") or 0) * s
            iy = top + (sum(row_h_base[:r_]) if r_ > 0 else 0.0) * s + float(im_spec.get("y_offset") or 0) * s
            page.paste(im, (int(round(ix)), int(round(iy))), im)
        except Exception:
            continue
    # 图表
    palette = chart_palette(theme)
    for ch_spec in getattr(sheet, "charts", []):
        try:
            cimg = render_chart_image(ch_spec, theme, s, palette)
            c_ = int(ch_spec.get("col") or 0)
            r_ = int(ch_spec.get("row") or 0)
            ix = left + (sum(col_w_base[:c_]) if c_ > 0 else 0.0) * s + float(ch_spec.get("x_offset") or 0) * s
            iy = top + (sum(row_h_base[:r_]) if r_ > 0 else 0.0) * s + float(ch_spec.get("y_offset") or 0) * s
            page.paste(cimg, (int(round(ix)), int(round(iy))), cimg)
        except Exception:
            continue
    # 页眉 / 页脚（默认页脚由 Sheet._effective_footer() 生成：&L AI生成&R 标题 · 工作表 · 页码）
    footer_text = ""
    try:
        footer_text = sheet._effective_footer() or ""
    except Exception:
        footer_text = pc.get("footer") or ""
    if not footer_text and pc.get("footer"):
        footer_text = str(pc.get("footer"))
    fparts = _render_hf_text(footer_text, sheet, wb)
    footer_center_y = page_h - max(bottom_room * 0.42, 16.0 * s)
    _draw_header_footer(page, fparts, footer_center_y, left, page_w - right_room, theme, s)
    hparts = _render_hf_text(pc.get("header") or "", sheet, wb)
    if hparts:
        _draw_header_footer(page, hparts, top * 0.42, left, page_w - right_room, theme, s)
    out = Path(out_path)
    ensure_dir(out.parent)
    page.save(out, optimize=True)
    return {"path": str(out), "width": page.width, "height": page.height}


def _render_contact_sheet(wb_title: str, pages: list[dict], out_path: str | os.PathLike, cols: int = 2,
                          thumb_w: int = 860) -> str:
    paths = [p["path"] for p in pages]
    labels = ["%02d  %s  ·  %d×%d" % (p.get("index", i + 1), p.get("sheet", ""), p.get("width", 0), p.get("height", 0)) for i, p in enumerate(pages)]
    title = (wb_title or "Workbook") + " · 工作表预览（Pillow 近似渲染，非 Office 截图）"
    sizes = set()
    try:
        for p in paths:
            with Image.open(p) as im:
                sizes.add(im.size)
    except Exception:
        sizes = set()
    if len(sizes) == 1:
        return make_contact_sheet(paths, out_path, cols=cols, thumb_w=thumb_w, gap=24, labels=labels, title=title)
    # 混合方向/长页：保留比例，letterbox 到统一缩略框
    ims = [Image.open(p).convert("RGB") for p in paths]
    gap, pad, title_h, label_h = 24, 28, 52, 30
    thumb_h = max(min(1100, int(round(im.height * thumb_w / im.width))) for im in ims)
    rows = int(math.ceil(len(ims) / cols))
    W = pad * 2 + cols * thumb_w + (cols - 1) * gap
    H = pad * 2 + title_h + rows * (thumb_h + label_h + gap) - gap
    sheet = Image.new("RGB", (W, H), "#141414")
    d = ImageDraw.Draw(sheet)
    tfont = pil_font("Microsoft YaHei", 24, True)
    lfont = pil_font("Microsoft YaHei", 15, False)
    d.text((pad, pad), title, fill="#EAE6DD", font=tfont)
    y0 = pad + title_h
    for i, im in enumerate(ims):
        rr, cc = divmod(i, cols)
        x = pad + cc * (thumb_w + gap)
        y = y0 + rr * (thumb_h + label_h + gap)
        d.rectangle([x, y, x + thumb_w - 1, y + thumb_h - 1], fill="#1E1E1E")
        ratio = min(thumb_w / im.width, thumb_h / im.height)
        nw, nh = max(1, int(round(im.width * ratio))), max(1, int(round(im.height * ratio)))
        thumb = im.resize((nw, nh), Image.LANCZOS)
        sheet.paste(thumb, (x + (thumb_w - nw) // 2, y + (thumb_h - nh) // 2))
        d.text((x + 2, y + thumb_h + 6), labels[i], fill="#BBB6AB", font=lfont)
    out_p = Path(out_path)
    ensure_dir(out_p.parent)
    sheet.save(out_p, optimize=True)
    return str(out_p)


def render_workbook(wb: Any, preview_dir: str | os.PathLike, contact_sheet: bool = True,
                    thumb_w: int = 860, cols: Optional[int] = None) -> dict:
    """渲染工作簿中所有可见工作表；返回 {previews, pages, contact_sheet}。"""
    out = ensure_dir(preview_dir)
    pages: list[dict] = []
    visible = [s for s in wb.sheets if not getattr(s, "hidden", False)]
    if not visible:
        visible = list(wb.sheets)
    for seq, sheet in enumerate(wb.sheets, start=1):
        if getattr(sheet, "hidden", False):
            continue
        out_path = out / ("sheet-%02d.png" % seq)
        info = render_sheet(wb, sheet, out_path)
        info.update({"sheet": sheet.name, "index": seq})
        pages.append(info)
    contact = None
    if contact_sheet and pages:
        n = len(pages)
        c = cols if cols else (2 if n > 1 else 1)
        contact_path = out / "contact-sheet.png"
        try:
            contact = _render_contact_sheet(getattr(wb, "title", "") or "", pages, contact_path, cols=c, thumb_w=thumb_w)
        except Exception:
            contact = None
    return {"previews": [p["path"] for p in pages], "pages": pages, "contact_sheet": contact}


__all__ = [
    "render_workbook", "render_sheet", "render_chart_image", "chart_palette",
    "format_display", "estimate_text_px", "is_percent_format", "PAPER_PX", "PX_PER_PT",
]

# -*- coding: utf-8 -*-
"""xlsx.py — Guncat Office Studio v4 的 Excel 工作簿引擎（XlsxWriter 主写 + openpyxl 回读 QA）。

设计目标：生成“真正可编辑、有设计感”的 .xlsx，而不是把数据倒进默认表格。

核心 API（契约）::

    wb = Workbook(title='...', theme='editorial-ivory', author='...', meta={...})
    ws = wb.sheet('看板', tab_color=None, gridlines=False, zoom=100, right_to_left=False, hidden=False)
    ws.title('经营看板', subtitle='...', tag='...', accent=None)
    ws.section(row, col, '经营亮点', width_cols=6)
    ws.kpis(items, row=4, col=1, width_cols=3, gap=1)
    info = ws.table(row, col, headers, rows, col_formats=..., col_widths=..., ...)
    ws.formula('B5', '=SUM(C5:C12)', value=450, format='currency')
    ws.conditional('D5:D12', kind='data_bar', color='#...')
    ws.validation('D5:D12', ['选项A', '选项B'], input_title='...', input_message='...')
    ws.chart('column', row=18, col=1, width_px=470, height_px=280, categories=[...], series=[...], title='...')
    ws.image(path, row, col, x_scale=..., y_scale=...)
    ws.merge('A1:C2', value='...', format='...')
    ws.freeze('A5'); ws.autofilter('A4:H14'); ws.print_setup(orientation='landscape')
    result = wb.build('out.xlsx', preview_dir=None, qa=True, contact_sheet=True)

约定：
* 所有 row / col 参数都是 1-based（row=4, col=1 即第 4 行 A 列），与 Excel 习惯一致；
  也接受 A1 字符串（如 'B5'）作为单元格位置。merge / conditional / validation /
  freeze / autofilter 接收 A1 范围字符串。
* 颜色统一 '#RRGGBB' 字符串；数字格式既可用 NUM_FORMATS 的别名（'int'/'currency'/'percent'/
  'delta'/'wan' 等），也可直接传 Excel 自定义格式串。
* formula(cell, formula, value=None)：value 为给不重算预览器/图表用的缓存值；不传时会尝试
  用内置 xlsx_formula 求值器自动计算缓存；求值器不支持的函数会留空缓存并在 QA 中 warn。
* 公式求值器支持常用函数（SUM/AVERAGE/IF/IFERROR/ROUND/SUMIF/COUNTIF/SUMPRODUCT/SUBTOTAL 等），
  但不是完整 Excel 引擎；未覆盖的函数会如实报告“未验证”。所有产物都由 Excel 打开时
  fullCalcOnLoad=1 触发重算，本地不依赖 Excel/LibreOffice/COM。
* AIGC：由应用设置「AI生成标识」总开关控制（默认关闭）；打开时写入打印页脚 &L AI生成 与
  docProps/custom.xml 的 AIGC 隐式标识（core.stamp_ooxml），关闭时产物不带任何标识。
* QA：Workbook.check() 可在不落盘目标文件的情况下做一次临时序列化 + 回读检查；
  build() 会写 <name>_qa_report.md/.json。
"""
from __future__ import annotations

import builtins
import copy
import json
import math
import os
import re
import shutil
import tempfile
import time
import warnings
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

try:
    from .core import (
        get_theme, Theme, normalize_color, mix, lighten, darken, readable_on, contrast_ratio,
        luminance, ensure_dir, make_contact_sheet, stamp_ooxml, write_qa_report, AIGC_LABEL,
        new_produce_id, resolve_aigc, line_width_pt, wrap_text, pil_font, has_cjk, hex_to_rgb, rgb_to_hex,
    )
    from . import xlsx_formula as fx
    from . import xlsx_preview as xp
except ImportError:  # pragma: no cover
    from guncat_office.core import (
        get_theme, Theme, normalize_color, mix, lighten, darken, readable_on, contrast_ratio,
        luminance, ensure_dir, make_contact_sheet, stamp_ooxml, write_qa_report, AIGC_LABEL,
        new_produce_id, resolve_aigc, line_width_pt, wrap_text, pil_font, has_cjk, hex_to_rgb, rgb_to_hex,
    )
    from guncat_office import xlsx_formula as fx
    from guncat_office import xlsx_preview as xp

__version__ = "4.0.0"

# ---------------------------------------------------------------------------
# 数字格式库（别名 -> Excel 自定义格式串）
# ---------------------------------------------------------------------------
#: 值本身以“万元”为单位时使用 'wan' / 'wan0'（不做逗号缩放，避免把 1,234,567 误显示为 1.2 万）。
NUM_FORMATS: dict[str, str] = {
    "general": "General",
    "text": "@",
    "int": '#,##0;[Red](#,##0);"-"',
    "integer": '#,##0;[Red](#,##0);"-"',
    "dec1": '#,##0.0;[Red](#,##0.0);"-"',
    "float1": '#,##0.0;[Red](#,##0.0);"-"',
    "dec2": '#,##0.00;[Red](#,##0.00);"-"',
    "float2": '#,##0.00;[Red](#,##0.00);"-"',
    "number": '#,##0.00;[Red](#,##0.00);"-"',
    "currency": '"¥"#,##0;[Red]("¥"#,##0);"-"',
    "currency0": '"¥"#,##0;[Red]("¥"#,##0);"-"',
    "currency2": '"¥"#,##0.00;[Red]("¥"#,##0.00);"-"',
    "cny": '"¥"#,##0;[Red]("¥"#,##0);"-"',
    "money": '"¥"#,##0;[Red]("¥"#,##0);"-"',
    "money2": '"¥"#,##0.00;[Red]("¥"#,##0.00);"-"',
    "rmb": '"¥"#,##0;[Red]("¥"#,##0);"-"',
    "usd": '"$"#,##0;[Red]("$"#,##0);"-"',
    "wan": '#,##0.0" 万元";[Red](#,##0.0" 万元");"-"',
    "wan0": '#,##0" 万元";[Red](#,##0" 万元");"-"',
    "wan2": '#,##0.00" 万元";[Red](#,##0.00" 万元");"-"',
    "percent": "0.0%",
    "percent1": "0.0%",
    "percent2": "0.00%",
    "percent0": "0%",
    "percent_signed": "+0.0%;[Red]-0.0%;0.0%",
    "pp": '+0.0"pp";[Red]-0.0"pp";0.0"pp"',
    "delta": "+0.0%;[Red]-0.0%;0.0%",
    "multiple": '0.0"x"',
    "multiple2": '0.00"x"',
    "ratio": '0.00"x"',
    "date": "yyyy-mm-dd",
    "date_cn": 'yyyy"年"m"月"d"日"',
    "datetime": "yyyy-mm-dd hh:mm",
    "score": "0.0",
    "score2": "0.00",
}

#: XlsxWriter 3.x 支持的 icon_set 样式（供 conditional(kind='icon_set') 校验）
ICON_STYLES = {
    "3_arrows", "3_flags", "3_traffic_lights_rimmed", "3_symbols_circled", "4_arrows", "4_red_to_black",
    "4_traffic_lights", "5_arrows_gray", "5_quarters", "3_arrows_gray", "3_traffic_lights", "3_signs",
    "3_symbols", "4_arrows_gray", "4_ratings", "5_arrows", "5_ratings",
}

_TONES = ("positive", "negative", "warning", "accent", "accent2", "accent3", "ink", "muted", "neutral", "dark", "light")


def numfmt(spec: Any) -> Optional[str]:
    """把数字格式别名/自定义格式串规范成 Excel 格式串；None 原样返回。"""
    if spec is None:
        return None
    s = str(spec)
    if s in NUM_FORMATS:
        return NUM_FORMATS[s]
    return s


def ensure_contrast(fg: str, bg: str, ratio: float = 4.5) -> str:
    """把前景色朝黑/白方向调整到与背景的对比度 >= ratio（文字可读性保护）。"""
    fg_n = normalize_color(fg)
    bg_n = normalize_color(bg)
    try:
        if contrast_ratio(fg_n, bg_n) >= ratio:
            return fg_n
    except Exception:
        return fg_n
    target = "FFFFFF" if contrast_ratio("FFFFFF", bg_n) >= contrast_ratio("000000", bg_n) else "000000"
    for i in range(1, 21):
        c = mix(fg_n, target, i / 20.0)
        if contrast_ratio(c, bg_n) >= ratio:
            return c
    return mix(fg_n, target, 1.0)


def _fit_size(text: str, family: str, bold: bool, max_width_pt: float, start: float, minimum: float, step: float = 0.5) -> float:
    """在不超过 max_width_pt 的前提下尽量使用大字号。"""
    size = float(start)
    try:
        while size > minimum and line_width_pt(text, family, size, bold) > max_width_pt:
            size -= step
    except Exception:
        return float(minimum)
    return max(float(minimum), size)


def _col_px(width: float) -> float:
    return float(width) * 7.0 + 5.0 if width and width > 0 else 0.0


def _parse_a1_range(rng: str) -> tuple[int, int, int, int]:
    """A1 区域串 -> 0-based (r1, c1, r2, c2)；允许单单元格。"""
    s = str(rng).strip()
    if s.startswith("="):
        s = s[1:].strip()
    if "!" in s:
        _, s = fx.split_sheet_ref(s, None)
    s = s.replace("$", "")
    if ":" in s:
        a, b = s.split(":", 1)
        r1, c1 = fx.cell_to_rc(a)
        r2, c2 = fx.cell_to_rc(b)
        return min(r1, r2) - 1, min(c1, c2) - 1, max(r1, r2) - 1, max(c1, c2) - 1
    r, c = fx.cell_to_rc(s)
    return r - 1, c - 1, r - 1, c - 1


def _range_a1(r1: int, c1: int, r2: int, c2: int) -> str:
    a = fx.rc_to_cell(r1 + 1, c1 + 1)
    b = fx.rc_to_cell(r2 + 1, c2 + 1)
    return a if (r1, c1) == (r2, c2) else a + ":" + b


_MISSING = object()


@dataclass
class Cell:
    """工作表单元格的 IR。"""

    value: Any = None
    formula: Optional[str] = None
    cached: Any = None
    has_user_value: bool = False
    fmt: dict = field(default_factory=dict)
    comment: Optional[str] = None
    comment_opts: dict = field(default_factory=dict)

    def display_value(self) -> Any:
        return self.cached if self.formula else self.value


# ===========================================================================
# Sheet
# ===========================================================================
class Sheet:
    """一个工作表的设计 IR + 高层版式 API。不要直接实例化，请用 Workbook.sheet()。"""

    def __init__(self, workbook: "Workbook", name: str, tab_color: Any = None, gridlines: bool = False,
                 zoom: int = 100, right_to_left: bool = False, hidden: bool = False):
        self._wb = workbook
        self.name = name
        self.tab_color = normalize_color(tab_color) if tab_color else None
        self.gridlines = bool(gridlines)
        self.zoom = int(zoom)
        self.right_to_left = bool(right_to_left)
        self.hidden = bool(hidden)
        self.cells: dict[tuple[int, int], Cell] = {}
        self.merges: list[dict] = []
        self.col_widths: dict[int, float] = {}
        self.row_heights: dict[int, float] = {}
        self.tables: list[dict] = []
        self.conditionals: list[dict] = []
        self.validations: list[dict] = []
        self.charts: list[dict] = []
        self.images: list[dict] = []
        self.freeze_cell: Optional[str] = None
        self.autofilter_range: Optional[str] = None
        self.default_col_width = float(workbook.default_col_width)
        self.default_row_height = float(workbook.default_row_height)
        self._warnings: list[str] = []
        self._title = ""
        self._subtitle = ""
        self._tag = ""
        self._layout_cols = int(workbook.layout_cols)
        self._print_cfg: dict[str, Any] = {
            "orientation": "landscape", "paper": "A4", "fit_width": 1, "fit_height": 0,
            "margins": {"left": 0.4, "right": 0.4, "top": 0.55, "bottom": 0.6, "header": 0.25, "footer": 0.25},
            "header": None, "footer": None, "center_horizontally": True, "print_area": None,
            "repeat_rows": None, "repeat_cols": None, "scale": None, "black_and_white": False,
        }

    @property
    def print_cfg(self) -> dict:
        return self._print_cfg

    # ------------------------------------------------------------------ 基础工具
    def _warn(self, msg: str) -> None:
        self._warnings.append(str(msg))
        self._wb._warnings.append(f"[{self.name}] {msg}")

    @staticmethod
    def _to_rc(row: Any, col: Any = None) -> tuple[int, int]:
        """返回 1-based (row, col)。row 可为 A1 字符串（col 省略）或 (row, col) 元组。"""
        if col is None:
            if isinstance(row, str):
                return fx.cell_to_rc(row)
            if isinstance(row, (tuple, list)) and len(row) == 2:
                return int(row[0]), int(row[1])
            raise ValueError(f"无效的单元格位置: {row!r}")
        return int(row), int(col)

    def _check_write_allowed(self, r0: int, c0: int) -> None:
        for m in self.merges:
            if m["r1"] <= r0 <= m["r2"] and m["c1"] <= c0 <= m["c2"] and (r0, c0) != (m["r1"], m["c1"]):
                raise ValueError(f"单元格 {fx.rc_to_cell(r0 + 1, c0 + 1)} 位于合并区域 {m['range']} 内，只能写入左上角")

    def _put(self, r0: int, c0: int, value: Any = None, formula: Optional[str] = None, cached: Any = None,
             has_user_value: bool = False, fmt: Optional[dict] = None, comment: Any = None,
             comment_opts: Optional[dict] = None) -> Cell:
        self._check_write_allowed(r0, c0)
        old = self.cells.get((r0, c0))
        c = Cell(
            value=value, formula=formula, cached=(cached if formula else None),
            has_user_value=bool(has_user_value) if formula else False,
            fmt=dict(fmt if fmt is not None else self._wb.presets["body"]),
            comment=(comment if comment is not None else (old.comment if old else None)),
            comment_opts=(dict(comment_opts) if comment_opts is not None else (dict(old.comment_opts) if old else {})),
        )
        self.cells[(r0, c0)] = c
        return c

    def _tone_color(self, tone: Any, default: Optional[str] = None) -> Optional[str]:
        if tone is None or tone == "":
            return default
        s = str(tone)
        if s in _TONES:
            return self._wb.theme.c(s)
        try:
            return normalize_color(s)
        except Exception:
            return default

    def _style_overrides(self, bold=None, italic=None, color=None, bg=None, align=None, valign=None,
                         wrap=None, num_format=None, indent=None, font=None, size=None, border=None,
                         underline=None, **extra) -> dict:
        o: dict[str, Any] = {}
        if bold is not None:
            o["bold"] = bool(bold)
        if italic is not None:
            o["italic"] = bool(italic)
        if underline is not None:
            o["underline"] = bool(underline) if isinstance(underline, bool) else 1
        if color is not None:
            o["font_color"] = "#" + normalize_color(color)
        if bg is not None:
            o["bg_color"] = "#" + normalize_color(bg)
        if align is not None:
            o["align"] = str(align).lower()
        if valign is not None:
            o["valign"] = str(valign).lower()
        if wrap is not None:
            o["text_wrap"] = bool(wrap)
        if num_format is not None:
            o["num_format"] = numfmt(num_format)
        if indent is not None:
            o["indent"] = int(indent)
        if font is not None:
            o["font_name"] = str(font)
        if size is not None:
            o["font_size"] = float(size)
        if border is not None:
            if isinstance(border, dict):
                o.update(border)
            elif isinstance(border, bool):
                o["border"] = 1 if border else 0
            elif isinstance(border, (int, float)):
                o["border"] = int(border)
        for k, v in extra.items():
            if v is None:
                continue
            if k == "fill":
                # 兼容技能文档里的 fill= 别名（等价于 bg= / bg_color=）
                if "bg_color" not in o:
                    o["bg_color"] = "#" + normalize_color(v)
                continue
            if k == "colour":
                k = "font_color"
                v = "#" + normalize_color(v)
            o[k] = v
        return o

    def _autofit_height(self, text: str, width_px: float, family: str, size_pt: float, bold: bool = False,
                        line_factor: float = 1.42, pad_pt: float = 7.0, minimum: float = 18.0) -> float:
        avail_pt = max(8.0, (width_px - 18.0) * 0.75)
        try:
            lines = wrap_text(str(text), family, size_pt, bold, avail_pt)
        except Exception:
            lines = str(text).split("\n")
        return max(minimum, len(lines) * size_pt * line_factor + pad_pt)

    def _width_px(self, c0: int, ncols: int = 1) -> float:
        return sum(_col_px(self.col_widths.get(c0 + k, self.default_col_width)) for k in range(ncols))

    def _col_index(self, key: Any, headers: Sequence[str]) -> int:
        """表内列键（0-based int / 表头名 / 相对列字母）-> 0-based 列偏移。"""
        if isinstance(key, bool):
            raise ValueError(f"无效的列键: {key!r}")
        if isinstance(key, int):
            if 0 <= key < len(headers):
                return key
            raise ValueError(f"列索引越界: {key}（共 {len(headers)} 列，索引从 0 开始）")
        s = str(key)
        if s in headers:
            return headers.index(s)
        if re.fullmatch(r"[A-Za-z]{1,3}", s):
            n = fx.col_to_num(s) - 1
            if 0 <= n < len(headers):
                return n
        raise KeyError(f"找不到列 {key!r}（可用表头: {', '.join(headers)}）")

    # ------------------------------------------------------------------ 基础写入
    def write_cell(self, row: Any, col: Any, value: Any, format: Any = None, bold=None, italic=None,
                   color=None, bg=None, align=None, valign=None, wrap=None, num_format=None,
                   indent=None, font=None, size=None, border=None, comment=None, **style) -> dict:
        """写入单个单元格（纯值）。字符串以 '=' 开头时自动按公式处理（自动缓存）。"""
        r, c = self._to_rc(row, col)
        r0, c0 = r - 1, c - 1
        if isinstance(value, str) and value.startswith("=") and len(value) > 1:
            return self.formula((r, c), value, value=None, format=format, bold=bold, italic=italic,
                                color=color, bg=bg, align=align, valign=valign, wrap=wrap,
                                num_format=num_format, indent=indent, font=font, size=size,
                                border=border, comment=comment, **style)
        self._check_write_allowed(r0, c0)
        ov = self._style_overrides(bold=bold, italic=italic, color=color, bg=bg, align=align, valign=valign,
                                   wrap=wrap, num_format=num_format, indent=indent, font=font, size=size,
                                   border=border, **style)
        fmt = self._wb.resolve_format(format, ov)
        if value is not None and not isinstance(value, (str, int, float, bool, date, datetime, dtime)):
            raise TypeError(f"write_cell 不支持的值类型: {type(value).__name__}（{fx.rc_to_cell(r, c)}）")
        cobj = self._put(r0, c0, value=value, fmt=fmt, comment=comment)
        if comment is not None:
            cobj.comment_opts = {}
        return {"cell": fx.rc_to_cell(r, c), "row": r, "col": c}

    def formula(self, cell: Any, formula: str, value: Any = None, format: Any = None, bold=None,
                italic=None, color=None, bg=None, align=None, valign=None, wrap=None, num_format=None,
                indent=None, font=None, size=None, border=None, comment=None, **style) -> dict:
        """写入公式。value 为缓存值；不传时构建阶段尝试用本地求值器自动计算缓存。"""
        if isinstance(cell, str):
            r, c = fx.cell_to_rc(cell)
        elif isinstance(cell, (tuple, list)) and len(cell) == 2:
            r, c = int(cell[0]), int(cell[1])
        else:
            raise ValueError(f"无效的单元格位置: {cell!r}")
        r0, c0 = r - 1, c - 1
        self._check_write_allowed(r0, c0)
        f = fx.normalize_formula(formula)
        ov = self._style_overrides(bold=bold, italic=italic, color=color, bg=bg, align=align, valign=valign,
                                   wrap=wrap, num_format=num_format, indent=indent, font=font, size=size,
                                   border=border, **style)
        old = self.cells.get((r0, c0))
        if format is None and not ov and old is not None and old.fmt:
            fmt = dict(old.fmt)
        else:
            fmt = self._wb.resolve_format(format if format is not None else "body", ov)
        has_user = value is not None
        cobj = self._put(r0, c0, value=None, formula=f, cached=(value if has_user else None),
                         has_user_value=has_user, fmt=fmt, comment=comment)
        return {"cell": fx.rc_to_cell(r, c), "formula": f, "value": value, "auto_cache": not has_user}

    # ------------------------------------------------------------------ 合并
    def merge(self, range: str, value: Any = None, format: Any = None, **style) -> dict:
        """合并 A1 区域。可同时写入值/格式；后续写入左上角单元格会用其自身格式覆盖显示样式。"""
        r1, c1, r2, c2 = _parse_a1_range(range)
        rng = _range_a1(r1, c1, r2, c2)
        for m in self.merges:
            if not (r2 < m["r1"] or r1 > m["r2"] or c2 < m["c1"] or c1 > m["c2"]):
                if (r1, c1, r2, c2) == (m["r1"], m["c1"], m["r2"], m["c2"]):
                    raise ValueError(f"合并区域 {rng} 已存在")
                raise ValueError(f"合并区域 {rng} 与已有合并 {m['range']} 重叠")
        ov = self._style_overrides(**style)
        fmt = self._wb.resolve_format(format, ov) if (format is not None or ov) else None
        for rr in builtins.range(r1, r2 + 1):
            for cc in builtins.range(c1, c2 + 1):
                if (rr, cc) == (r1, c1):
                    continue
                old = self.cells.get((rr, cc))
                if old is not None and (old.value is not None or old.formula or old.comment):
                    self._warn(f"合并 {rng} 覆盖了 {fx.rc_to_cell(rr + 1, cc + 1)} 的已有内容，已丢弃")
                self.cells.pop((rr, cc), None)
        top = self.cells.get((r1, c1))
        if top is None:
            top = self._put(r1, c1, value=None, fmt=(fmt if fmt is not None else self._wb.resolve_format(None)))
        elif fmt is not None:
            top.fmt = fmt
        if value is not None:
            top.value = value
            top.formula = None
            top.cached = None
            top.has_user_value = False
        m = {"range": rng, "r1": r1, "c1": c1, "r2": r2, "c2": c2,
             "format": fmt if (format is not None or ov) else None}
        self.merges.append(m)
        return {"range": rng, "row": r1 + 1, "col": c1 + 1, "rows": r2 - r1 + 1, "cols": c2 - c1 + 1}

    # ------------------------------------------------------------------ 标题带 / 分区 / 注释
    def title(self, title: str, subtitle: str = "", tag: str = "", accent: Any = None, row: int = 1,
              col: int = 1, width_cols: Optional[int] = None) -> dict:
        """顶部标题带：深色/主题色带 + 大标题 + 副标题 + 强调色下划线（占 3 行）。"""
        wb = self._wb
        theme = wb.theme
        r, c = int(row), int(col)
        r0, c0 = r - 1, c - 1
        wc = max(1, int(width_cols or self._layout_cols))
        accent_c = normalize_color(accent) if accent else theme.c("accent")
        p = wb.presets
        avail_px = self._width_px(c0, wc)
        avail_pt = max(40.0, avail_px * 0.75 - 26.0)
        display_font = theme.f("display")
        title_text = str(title)
        size = float(p["title"]["font_size"])
        if title_text:
            size = _fit_size(title_text, display_font, True, avail_pt, size, 16.0, 0.5)
        title_h = max(34.0, round(size * 1.56 + 4.0))
        heights = [20.0, title_h, 24.0]
        for k in range(3):
            rr = r0 + k
            self.merge(_range_a1(rr, c0, rr, c0 + wc - 1))
            self.row_heights[rr] = heights[k]
        band_fill = p["title_tag"]["bg_color"]
        kicker_color = ensure_contrast(accent_c, band_fill, 4.5)
        tag_fmt = wb.resolve_format("title_tag", {"font_color": "#" + kicker_color})
        title_fmt = wb.resolve_format("title", {"font_size": size, "text_wrap": "\n" in title_text})
        sub_fmt = wb.resolve_format("title_sub", {"bottom": 2, "bottom_color": "#" + accent_c})
        self._put(r0, c0, value=(str(tag) if tag else None), fmt=tag_fmt)
        self._put(r0 + 1, c0, value=(title_text or None), fmt=title_fmt)
        self._put(r0 + 2, c0, value=(str(subtitle) if subtitle else None), fmt=sub_fmt)
        self._title = title_text
        self._subtitle = str(subtitle or "")
        self._tag = str(tag or "")
        self._layout_cols = wc
        return {"range": _range_a1(r0, c0, r0 + 2, c0 + wc - 1), "row": r, "col": c, "width_cols": wc,
                "title_size": size, "accent": "#" + accent_c}

    def section(self, row: int, col: int, text: str, width_cols: Optional[int] = None, accent: Any = None,
                number: Any = None, size: float = 12.5, note: Optional[str] = None, **style) -> dict:
        """分区小标题：左强调竖条 + 底部细线 + 加粗标题。"""
        wb = self._wb
        theme = wb.theme
        r, c = self._to_rc(row, col)
        r0, c0 = r - 1, c - 1
        accent_c = normalize_color(accent) if accent else theme.c("accent")
        display = (f"{number}   {text}" if number is not None else str(text))
        ov = {"left": 5, "left_color": "#" + accent_c, "bottom": 1, "bottom_color": "#" + theme.c("line"),
              "font_size": float(size), "bold": True, "font_color": "#" + theme.c("ink"),
              "bg_color": "#" + theme.c("bg"), "font_name": theme.f("display")}
        ov.update(self._style_overrides(**style))
        fmt = wb.resolve_format("section", ov)
        rng = None
        if width_cols and int(width_cols) > 1:
            rng = _range_a1(r0, c0, r0, c0 + int(width_cols) - 1)
            self.merge(rng)
        self._put(r0, c0, value=display, fmt=fmt)
        self.row_heights[r0] = max(26.0, self.row_heights.get(r0, 0.0))
        return {"cell": fx.rc_to_cell(r, c), "range": rng or fx.rc_to_cell(r, c), "row": r, "col": c}

    def note(self, row: int, col: int, text: str, width_cols: Optional[int] = None, format: Any = "note",
             size: Optional[float] = None, **style) -> dict:
        """小字注释/口径说明（默认 9pt 弱化色、自动换行与行高）。"""
        wb = self._wb
        r, c = self._to_rc(row, col)
        r0, c0 = r - 1, c - 1
        ov = self._style_overrides(size=size, **style)
        fmt = wb.resolve_format(format, ov)
        wc = int(width_cols) if width_cols else 1
        rng = None
        if wc > 1:
            rng = _range_a1(r0, c0, r0, c0 + wc - 1)
            self.merge(rng)
        size_eff = float(fmt.get("font_size") or 9.0)
        avail_px = self._width_px(c0, wc)
        h = self._autofit_height(str(text), avail_px, fmt.get("font_name") or wb.theme.f("body"), size_eff,
                                 bool(fmt.get("bold")), minimum=18.0)
        self._put(r0, c0, value=str(text), fmt=fmt)
        self.row_heights[r0] = max(self.row_heights.get(r0, 0.0), h)
        return {"cell": fx.rc_to_cell(r, c), "range": rng or fx.rc_to_cell(r, c), "height": self.row_heights[r0]}

    def source(self, row: int, col: int, text: str, width_cols: Optional[int] = None, prefix: bool = True, **style) -> dict:
        """口径/来源行：默认加“来源：”前缀，弱化样式。"""
        s = str(text or "")
        if prefix and s and not re.match(r"^(来源|数据来源|资料来源|口径|注[:：]|Source|Note)", s, re.I):
            s = "来源：" + s
        return self.note(row, col, s, width_cols=width_cols, format="source", **style)

    # ------------------------------------------------------------------ 列宽 / 行高 / 冻结 / 筛选 / 打印
    def column_widths(self, widths: Any = None, **kw) -> dict:
        """设置列宽（字符单位）。widths: {列: 宽} / [第1列宽, 第2列宽...] / 关键字 A=12；列可为 1-based 整数或列字母。"""
        mapping: dict[int, float] = {}
        if widths is not None:
            if isinstance(widths, dict):
                for k, v in widths.items():
                    mapping[self._col_letter_index(k)] = float(v)
            elif isinstance(widths, (list, tuple)):
                for i, v in enumerate(widths):
                    if v is not None:
                        mapping[i] = float(v)
            elif isinstance(widths, (int, float)):
                mapping[0] = float(widths)
            else:
                raise TypeError("widths 需为 dict / list / 数字")
        for k, v in kw.items():
            if v is not None:
                mapping[self._col_letter_index(k)] = float(v)
        for c0, w in mapping.items():
            if not (0 <= c0 < fx.MAX_COL):
                raise ValueError(f"列索引越界: {c0}")
            if w <= 0 or w > 255:
                raise ValueError(f"列宽需在 (0, 255] 字符范围内: {w}")
            self.col_widths[c0] = w
        return {fx.num_to_col(c0 + 1): w for c0, w in sorted(self.col_widths.items())}

    @staticmethod
    def _col_letter_index(k: Any) -> int:
        """列键 -> 0-based 索引：1-based 整数或列字母。"""
        if isinstance(k, bool):
            raise ValueError(f"无效的列键: {k!r}")
        if isinstance(k, int):
            return k - 1
        s = str(k).strip().upper()
        if re.fullmatch(r"[A-Z]{1,3}", s):
            return fx.col_to_num(s) - 1
        if s.isdigit():
            return int(s) - 1
        raise ValueError(f"无效的列键: {k!r}")

    def row_height(self, row: int, height: float) -> dict:
        """设置行高（pt）。"""
        r = int(row)
        if r < 1:
            raise ValueError("row 必须 >= 1")
        self.row_heights[r - 1] = float(height)
        return {"row": r, "height": float(height)}

    def freeze(self, cell: str) -> dict:
        """冻结窗格：cell 为冻结线右下方的第一个单元格（如 'A6' 冻结前 5 行）。"""
        r, c = fx.cell_to_rc(str(cell))
        self.freeze_cell = fx.rc_to_cell(r, c)
        return {"freeze": self.freeze_cell}

    def autofilter(self, range: str) -> dict:
        r1, c1, r2, c2 = _parse_a1_range(range)
        rng = _range_a1(r1, c1, r2, c2)
        if self.autofilter_range is not None and self.autofilter_range != rng:
            self._warn(f"工作表仅支持一个自动筛选，{rng} 覆盖了 {self.autofilter_range}")
        self.autofilter_range = rng
        return {"autofilter": rng}

    def print_setup(self, orientation: Optional[str] = None, paper: Any = None, fit_width: Optional[int] = None,
                    fit_height: Optional[int] = None, margins: Any = None, header: Optional[str] = None,
                    footer: Any = None, center_horizontally: Optional[bool] = None,
                    print_area: Optional[str] = None, repeat_rows: Any = None, repeat_cols: Any = None,
                    scale: Optional[int] = None, black_and_white: Optional[bool] = None,
                    footer_note: bool = True, **kwargs) -> dict:
        """打印设置。默认：A4、横向、适应 1 页宽；页脚左侧 'AI生成' 仅在「AI生成标识」开关打开时写入。"""
        cfg = self._print_cfg
        if orientation is not None:
            o = str(orientation).lower()
            if o not in ("landscape", "portrait"):
                raise ValueError("orientation 需为 'landscape' 或 'portrait'")
            cfg["orientation"] = o
        if paper is not None:
            if isinstance(paper, str):
                name = paper.strip().upper()
                cfg["paper"] = name if name in xp.PAPER_PX else paper
            else:
                cfg["paper"] = int(paper)
        if fit_width is not None:
            cfg["fit_width"] = int(fit_width)
        if fit_height is not None:
            cfg["fit_height"] = int(fit_height)
        if margins is not None:
            if isinstance(margins, dict):
                cfg["margins"].update({str(k): float(v) for k, v in margins.items()})
            elif isinstance(margins, (tuple, list)):
                if len(margins) == 4:
                    cfg["margins"].update({"left": float(margins[0]), "right": float(margins[1]),
                                           "top": float(margins[2]), "bottom": float(margins[3])})
                elif len(margins) == 2:
                    cfg["margins"].update({"left": float(margins[0]), "right": float(margins[0]),
                                           "top": float(margins[1]), "bottom": float(margins[1])})
                else:
                    raise ValueError("margins 需为 dict 或 (left,right,top,bottom) / (lr,tb)")
            elif isinstance(margins, (int, float)):
                for k in ("left", "right", "top", "bottom"):
                    cfg["margins"][k] = float(margins)
        if header is not None:
            cfg["header"] = str(header) if header else None
        if footer is not None:
            ft = str(footer)
            if self._wb.aigc and AIGC_LABEL not in ft:
                # 保证可见 AI 标识落在左侧，同时保持页脚字符串可被 Excel/openpyxl 正常解析
                if "&L" in ft:
                    ft = ft.replace("&L", "&L " + AIGC_LABEL + " · ", 1)
                elif "&C" in ft or "&R" in ft:
                    ft = "&L " + AIGC_LABEL + " " + ft
                else:
                    ft = "&L " + AIGC_LABEL + ("&R " + ft if ft else "")
            cfg["footer"] = ft
        if center_horizontally is not None:
            cfg["center_horizontally"] = bool(center_horizontally)
        if print_area is not None:
            cfg["print_area"] = str(print_area) if print_area else None
        if repeat_rows is not None:
            cfg["repeat_rows"] = repeat_rows
        if repeat_cols is not None:
            cfg["repeat_cols"] = repeat_cols
        if scale is not None:
            cfg["scale"] = int(scale)
        if black_and_white is not None:
            cfg["black_and_white"] = bool(black_and_white)
        for k, v in kwargs.items():
            if v is not None and k in cfg:
                cfg[k] = v
        return dict(cfg)

    def _auto_footer(self) -> str:
        wb = self._wb
        if not wb.aigc:
            return ""
        title = wb.title or ""
        right = (f"{title} · {self.name}  ·  第 &P / &N 页" if title else f"{self.name}  ·  第 &P / &N 页")
        return f"&L {AIGC_LABEL}&R {right}"

    def _effective_footer(self) -> str:
        ft = self._print_cfg.get("footer")
        if ft is None:
            return self._auto_footer()
        return str(ft)

    # ------------------------------------------------------------------ 图片
    def image(self, path: Any, row: int, col: int, x_scale: Optional[float] = None, y_scale: Optional[float] = None,
              x_offset: int = 0, y_offset: int = 0, width_px: Optional[float] = None, height_px: Optional[float] = None,
              description: Optional[str] = None, decorative: bool = False, object_position: int = 2, **kwargs) -> dict:
        """插入图片（锚定到单元格）。可用 x_scale/y_scale 或 width_px/height_px 指定显示尺寸。"""
        from PIL import Image as _PILImage
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"image not found: {path}")
        r, c = self._to_rc(row, col)
        with _PILImage.open(p) as im:
            nw, nh = im.size
        nw, nh = max(1, nw), max(1, nh)
        if width_px is not None or height_px is not None:
            w = float(width_px) if width_px is not None else None
            h = float(height_px) if height_px is not None else None
            if w is None:
                w = h * nw / nh  # type: ignore[operator]
            if h is None:
                h = w * nh / nw
            xs, ys = w / nw, h / nh
        else:
            xs = float(x_scale) if x_scale is not None else 1.0
            ys = float(y_scale) if y_scale is not None else (float(x_scale) if x_scale is not None else 1.0)
        spec = {"path": str(p.resolve()), "row": r - 1, "col": c - 1, "x_scale": xs, "y_scale": ys,
                "x_offset": int(x_offset), "y_offset": int(y_offset),
                "description": description or p.stem, "decorative": bool(decorative),
                "object_position": int(object_position)}
        self.images.append(spec)
        return dict(spec)

    # ------------------------------------------------------------------ 条件格式
    def conditional(self, range: str, kind: str = "data_bar", column: Any = None, **options) -> dict:
        """添加条件格式。

        kind: data_bar | color_scale | icon_set | cell | formula | text | top | bottom | duplicate |
        unique | average | blanks | no_blanks。
        常用参数：
          data_bar: color=, solid=True, direction='left', negative_color=, axis_color=, only=False
          color_scale: colors=[min,mid,max] 或 min_color/mid_color/max_color；two_color=True；
                       min_type/mid_type/max_type + min_value/mid_value/max_value
          icon_set: icon_style='3_traffic_lights'|'3_arrows'|...（见 ICON_STYLES）, reverse, only
          cell: criteria='>'|'>='|'<'|'<='|'=='|'!='|'between'|'not between', value=, value2=, tone= 或 format=
          formula: formula='=AND($F5<>"",$F5<0.15)', tone= / format=
          text: criteria='containing'|'not containing'|'begins with'|'ends with', value=, tone= / format=
        """
        wb = self._wb
        theme = wb.theme
        r1, c1, r2, c2 = _parse_a1_range(range)
        rng = _range_a1(r1, c1, r2, c2)
        kind = str(kind or "data_bar").lower().replace("-", "_").replace(" ", "_")
        aliases = {"databar": "data_bar", "colorscale": "color_scale", "3_color_scale": "color_scale",
                   "2_color_scale": "color_scale", "iconset": "icon_set", "cell_is": "cell", "cellis": "cell",
                   "expression": "formula", "top10": "top"}
        kind = aliases.get(kind, kind)
        opts = dict(options)
        ir: dict[str, Any] = {"range": rng, "r1": r1, "c1": c1, "r2": r2, "c2": c2, "kind": kind, "dxf": None, "options": {}}
        if kind == "data_bar":
            color = normalize_color(opts.get("color") or opts.get("bar_color") or mix(theme.c("accent"), theme.c("surface"), 0.32))
            bar_color = "#" + color
            xl: dict[str, Any] = {"type": "data_bar", "bar_color": bar_color, "bar_solid": bool(opts.get("solid", True)),
                                  "bar_no_border": True, "bar_direction": opts.get("direction", "left")}
            ir_opts: dict[str, Any] = {"bar_color": bar_color, "bar_solid": bool(opts.get("solid", True)),
                                       "bar_direction": opts.get("direction", "left")}
            if opts.get("negative_color"):
                nc = "#" + normalize_color(opts["negative_color"])
                xl["bar_negative_color"] = nc
                ir_opts["bar_negative_color"] = nc
            if opts.get("axis_color"):
                ac = "#" + normalize_color(opts["axis_color"])
                xl["bar_axis_color"] = ac
                ir_opts["bar_axis_color"] = ac
            if opts.get("only"):
                xl["bar_only"] = True
                ir_opts["bar_only"] = True
            ir["options"] = ir_opts
            ir["xl"] = xl
        elif kind == "color_scale":
            cols = opts.get("colors")
            min_c = opts.get("min_color")
            mid_c = opts.get("mid_color", _MISSING)
            max_c = opts.get("max_color")
            if cols:
                cols = [normalize_color(c) for c in cols]
                if len(cols) >= 3:
                    min_c, mid_c, max_c = cols[0], cols[1], cols[2]
                elif len(cols) == 2:
                    min_c, max_c = cols
                    mid_c = None
            two = bool(opts.get("two_color")) or mid_c is None
            if mid_c is _MISSING:
                mid_c = None if two else theme.c("surface")
            if two:
                lo = normalize_color(min_c or mix(theme.c("surface"), theme.c("negative"), 0.24))
                hi = normalize_color(max_c or mix(theme.c("surface"), theme.c("positive"), 0.32))
                xl = {"type": "2_color_scale", "min_type": opts.get("min_type", "min"), "min_color": "#" + lo,
                      "max_type": opts.get("max_type", "max"), "max_color": "#" + hi}
                iro: dict[str, Any] = {"colors": ["#" + lo, "#" + hi], "min_type": xl["min_type"], "max_type": xl["max_type"]}
                for key in ("min_value", "max_value"):
                    if key in opts:
                        xl[key] = opts[key]
                        iro[key] = opts[key]
                if xl["min_type"] in ("num", "percent", "percentile", "formula") and "min_value" not in xl:
                    xl["min_value"] = 0
                    iro["min_value"] = 0
                if xl["max_type"] in ("num", "percent", "percentile", "formula") and "max_value" not in xl:
                    xl["max_value"] = 100
                    iro["max_value"] = 100
                ir["options"] = iro
            else:
                lo = normalize_color(min_c or mix(theme.c("surface"), theme.c("negative"), 0.20))
                md = normalize_color(mid_c if mid_c is not None else theme.c("surface"))
                hi = normalize_color(max_c or mix(theme.c("surface"), theme.c("positive"), 0.32))
                xl = {"type": "3_color_scale", "min_type": opts.get("min_type", "min"), "min_color": "#" + lo,
                      "mid_type": opts.get("mid_type", "percentile"), "mid_value": opts.get("mid_value", 50), "mid_color": "#" + md,
                      "max_type": opts.get("max_type", "max"), "max_color": "#" + hi}
                iro = {"colors": ["#" + lo, "#" + md, "#" + hi], "min_type": xl["min_type"], "mid_type": xl["mid_type"],
                       "mid_value": xl["mid_value"], "max_type": xl["max_type"]}
                for key in ("min_value", "mid_value", "max_value"):
                    if key in opts:
                        xl[key] = opts[key]
                        iro[key] = opts[key]
                ir["options"] = iro
            ir["xl"] = xl
        elif kind == "icon_set":
            style = str(opts.get("icon_style") or opts.get("style") or "3_traffic_lights")
            if style not in ICON_STYLES:
                raise ValueError(f"不支持的 icon_style {style!r}；可用: {', '.join(sorted(ICON_STYLES))}")
            xl = {"type": "icon_set", "icon_style": style}
            iro = {"icon_style": style}
            if opts.get("reverse"):
                xl["reverse_icons"] = True
                iro["reverse_icons"] = True
            if opts.get("only"):
                xl["icons_only"] = True
                iro["icons_only"] = True
            if opts.get("icons"):
                xl["icons"] = opts["icons"]
                iro["icons"] = opts["icons"]
            ir["options"] = iro
            ir["xl"] = xl
        elif kind in ("cell", "formula", "text", "top", "bottom", "duplicate", "unique", "average", "blanks", "no_blanks"):
            dxf = self._dxf_for(opts, kind=kind)
            xl = {"type": kind}
            iro = {}
            if kind == "cell":
                crit = opts.get("criteria", ">")
                v1 = opts.get("value", opts.get("minimum"))
                v2 = opts.get("value2", opts.get("maximum"))
                if str(crit).lower() in ("between", "not between"):
                    xl.update({"criteria": crit, "minimum": v1, "maximum": v2})
                    iro = {"criteria": crit, "value": v1, "value2": v2}
                else:
                    xl.update({"criteria": crit, "value": v1})
                    iro = {"criteria": crit, "value": v1}
            elif kind == "formula":
                f = opts.get("formula") or opts.get("criteria")
                if not f:
                    raise ValueError("conditional(kind='formula') 需要 formula='=...'")
                f = str(f)
                xl.update({"type": "formula", "criteria": f if f.startswith("=") else "=" + f})
                iro = {"formula": f, "criteria": f}
            elif kind == "text":
                crit = opts.get("criteria", "containing")
                val = opts.get("value", "")
                xl.update({"criteria": crit, "value": val})
                iro = {"criteria": crit, "value": val}
            elif kind in ("top", "bottom"):
                n = int(opts.get("value", 10))
                xl = {"type": kind, "value": n}
                iro = {"value": n}
            else:
                iro = dict(opts)
            xl["format"] = dxf
            ir["dxf"] = dxf
            ir["options"] = iro
            ir["xl"] = xl
        else:
            raise ValueError(f"不支持的条件格式 kind: {kind!r}")
        ir["xl"] = ir.get("xl", {})
        self.conditionals.append(ir)
        return {"range": rng, "kind": kind}

    def _dxf_for(self, opts: dict, kind: str = "cell") -> dict:
        """把 tone/format 解析成条件格式的 dxf 格式字典（只保留字体/填充键）。"""
        theme = self._wb.theme
        p = self._wb.presets
        fmt = opts.get("format")
        d: dict[str, Any] = {}
        if fmt is not None:
            if isinstance(fmt, str):
                if fmt in p:
                    d = dict(p[fmt])
                elif fmt in _TONES or re.fullmatch(r"#?[0-9A-Fa-f]{6}", str(fmt)):
                    fmt = {"tone": fmt}
                else:
                    raise ValueError(f"未知的条件格式 format: {fmt!r}（可用预设名、tone 或字典）")
            elif isinstance(fmt, dict):
                d = dict(fmt)
            else:
                raise TypeError("conditional format 需为预设名/dict/tone")
        if fmt is None or (isinstance(fmt, dict) and not d):
            tone = opts.get("tone") or ("negative" if kind == "negative" else "accent")
            tc = self._tone_color(tone, theme.c("accent")) or theme.c("accent")
            tint = mix(theme.c("surface"), tc, 0.16)
            d = {"bg_color": "#" + tint, "font_color": "#" + ensure_contrast(tc, tint, 4.5), "bold": True}
        if isinstance(fmt, dict) and "tone" in fmt:
            tone = fmt.get("tone")
            if tone:
                tc = self._tone_color(tone, theme.c("accent")) or theme.c("accent")
                tint = mix(theme.c("surface"), tc, 0.16)
                d.update({"bg_color": "#" + tint, "font_color": "#" + ensure_contrast(tc, tint, 4.5)})
        if "color" in d and "font_color" not in d:
            d["font_color"] = d.pop("color")
        allowed = ("font_color", "bold", "italic", "underline", "bg_color", "font_strikeout", "border", "border_color")
        out: dict[str, Any] = {}
        for k in allowed:
            if k in d and d[k] is not None:
                v = d[k]
                if k in ("font_color", "bg_color", "border_color"):
                    v = "#" + normalize_color(v)
                out[k] = v
        if not out:
            out = {"bold": True}
        return out

    # ------------------------------------------------------------------ 数据验证
    def validation(self, range: str, options: Any = None, **kwargs) -> dict:
        """添加数据验证。

        options 可为列表（等价于下拉列表 values）或字典：
          type: list / integer(whole) / decimal / date / time / length / custom(formula) / any
          list: values=[...] 或 source='=Sheet!$A$1:$A$5'
          integer/decimal/...: criteria='between'|'>='|'<='|'>'|'<'|'=='|'!='；minimum/maximum 或 min/max 或 value/value2
          custom: formula='=AND(...)'
          input_title/input_message/error_title/error_message/error_type/ignore_blank/dropdown/show_input/show_error
        """
        r1, c1, r2, c2 = _parse_a1_range(range)
        rng = _range_a1(r1, c1, r2, c2)
        if options is None:
            opts: dict[str, Any] = {}
        elif isinstance(options, (list, tuple)):
            opts = {"type": "list", "values": list(options)}
        elif isinstance(options, dict):
            opts = dict(options)
        elif isinstance(options, str):
            opts = {"type": "list", "values": [options]}
        else:
            opts = {"type": "list", "values": [options]}
        opts.update(kwargs)
        # 兼容技能文档/常见叫法：prompt -> input_message，prompt_title -> input_title，error -> error_message
        if "prompt" in opts and "input_message" not in opts:
            opts["input_message"] = opts.pop("prompt")
        if "prompt_title" in opts and "input_title" not in opts:
            opts["input_title"] = opts.pop("prompt_title")
        if "error" in opts and "error_message" not in opts:
            opts["error_message"] = opts.pop("error")
        vtype = str(opts.get("type") or opts.get("validate") or ("list" if ("values" in opts or "list" in opts or "source" in opts) else "any")).lower()
        type_map = {"list": "list", "whole": "integer", "whole number": "integer", "integer": "integer", "int": "integer",
                    "decimal": "decimal", "number": "decimal", "float": "decimal", "date": "date", "time": "time",
                    "length": "length", "text length": "length", "text_length": "length", "custom": "custom",
                    "formula": "custom", "any": "any"}
        if vtype not in type_map:
            raise ValueError(f"不支持的数据验证类型: {vtype!r}")
        vt = type_map[vtype]
        xl: dict[str, Any] = {"validate": vt}
        if vt == "list":
            src = opts.get("values", opts.get("list", opts.get("source")))
            if src is None:
                raise ValueError("列表验证需要 values=[...] 或 source='=范围'")
            if isinstance(src, (list, tuple)):
                vals = [str(x) for x in src]
                joined = ",".join(vals)
                if len(joined) > 255:
                    raise ValueError("列表验证内联选项超过 Excel 255 字符上限，请改用区域引用 source='=Sheet!$A$1:$A$5'")
                xl["source"] = vals
                xl["_values"] = vals
            elif isinstance(src, str):
                s = src.strip()
                if s.startswith("=") or "!" in s or (":" in s and re.fullmatch(r"[A-Za-z0-9_$:'! ]+", s)):
                    xl["source"] = s if s.startswith("=") else "=" + s
                else:
                    vals = [x.strip() for x in s.split(",") if x.strip() != ""]
                    if len(s) > 255:
                        raise ValueError("列表验证内联选项超过 Excel 255 字符上限")
                    xl["source"] = vals
                    xl["_values"] = vals
            else:
                raise ValueError("列表验证的 values 需为列表或字符串")
        elif vt in ("integer", "decimal", "date", "time", "length"):
            crit = opts.get("criteria")
            v1 = opts.get("value", opts.get("min", opts.get("minimum")))
            v2 = opts.get("value2", opts.get("max", opts.get("maximum")))
            if crit is None:
                if ("max" in opts or "maximum" in opts):
                    if opts.get("value") is not None or opts.get("min") is not None or opts.get("minimum") is not None:
                        crit = "between"
                    else:
                        crit = "<="
                        v1, v2 = (opts.get("max", opts.get("maximum"))), None
                elif ("min" in opts or "minimum" in opts):
                    v1 = opts.get("min", opts.get("minimum"))
                    crit = ">="
                elif opts.get("value") is not None:
                    crit = ">="
                else:
                    crit = "between"
            crit_l = str(crit).lower()
            xl["criteria"] = crit
            if crit_l in ("between", "not between"):
                minimum = opts.get("minimum", opts.get("min"))
                maximum = opts.get("maximum", opts.get("max"))
                if minimum is None and "value2" not in opts:
                    minimum = v1
                if maximum is None:
                    maximum = v2
                if minimum is None or maximum is None:
                    raise ValueError(f"{vt} 验证的 between 条件需要 minimum 与 maximum（或 min/max）")
                xl["minimum"] = minimum
                xl["maximum"] = maximum
            else:
                xl["value"] = v1 if v1 is not None else v2
        elif vt == "custom":
            f = opts.get("formula") or opts.get("criteria") or opts.get("value")
            if not f:
                raise ValueError("custom 验证需要 formula='=AND(...)'")
            xl["value"] = str(f) if str(f).startswith("=") else "=" + str(f)
        for k in ("ignore_blank", "dropdown", "show_input", "input_title", "input_message", "show_error",
                  "error_title", "error_message", "error_type"):
            if k in opts and opts[k] is not None:
                xl[k] = opts[k]
        for k, limit in (("input_title", 32), ("error_title", 32)):
            if isinstance(xl.get(k), str) and len(xl[k]) > limit:
                self._warn(f"数据验证 {k} 超过 Excel {limit} 字符限制，已截断")
                xl[k] = xl[k][:limit]
        for k in ("input_message", "error_message"):
            if isinstance(xl.get(k), str) and len(xl[k]) > 255:
                self._warn(f"数据验证 {k} 超过 Excel 255 字符限制，已截断")
                xl[k] = xl[k][:255]
        rule = {"range": rng, "r1": r1, "c1": c1, "r2": r2, "c2": c2, "type": vt, "xl": xl}
        self.validations.append(rule)
        return {"range": rng, "type": vt}

    # ------------------------------------------------------------------ 观点小卡 / 财务辅助
    def callout(self, row: int, col: int, title: str, text: str = "", width_cols: int = 3,
                tone: Any = "accent", accent: Any = None, body_rows: Optional[int] = None, **style) -> dict:
        """要点/洞察卡片：强调色左侧竖条 + 浅色底 + 标题 + 自动换行正文。"""
        wb = self._wb
        theme = wb.theme
        r, c = self._to_rc(row, col)
        r0, c0 = r - 1, c - 1
        wc = max(1, int(width_cols))
        tc = normalize_color(accent) if accent else (self._tone_color(tone, theme.c("accent")) or theme.c("accent"))
        tint = mix(theme.c("surface"), tc, 0.07 if luminance(theme.c("bg")) > 0.45 else 0.14)
        edge = theme.c("line")
        tkw: dict[str, Any] = {
            "font_name": theme.f("body"), "font_size": 10.5, "bold": True, "font_color": "#" + theme.c("ink"),
            "bg_color": "#" + tint, "align": "left", "valign": "vcenter", "indent": 1,
            "left": 5, "left_color": "#" + tc, "right": 1, "right_color": "#" + edge,
            "top": 1, "top_color": "#" + edge, "bottom": 0 if text else 1, "bottom_color": "#" + edge,
        }
        title_fmt = wb.resolve_format(None, tkw)
        self.merge(_range_a1(r0, c0, r0, c0 + wc - 1))
        self._put(r0, c0, value=str(title), fmt=title_fmt)
        self.row_heights[r0] = max(24.0, self.row_heights.get(r0, 0.0))
        nrows = 0
        if text:
            avail_px = self._width_px(c0, wc)
            body_size = float(style.get("size") or 9.5)
            body_font = style.get("font") or theme.f("body")
            try:
                lines = wrap_text(str(text), body_font, body_size, False, max(12.0, (avail_px - 28.0) * 0.75))
            except Exception:
                lines = str(text).split("\n")
            need_pt = len(lines) * body_size * 1.42 + 10.0
            nrows = int(body_rows or max(1, math.ceil(need_pt / 19.0)))
            row_h = max(19.0, need_pt / nrows)
            body_fmt = wb.resolve_format(None, {
                "font_name": body_font, "font_size": body_size, "font_color": "#" + mix(theme.c("ink"), tint, 0.10),
                "bg_color": "#" + tint, "align": "left", "valign": "top", "indent": 1, "text_wrap": True,
                "left": 5, "left_color": "#" + tc, "right": 1, "right_color": "#" + edge,
                "bottom": 1, "bottom_color": "#" + edge, "top": 0,
            })
            self.merge(_range_a1(r0 + 1, c0, r0 + nrows, c0 + wc - 1))
            self._put(r0 + 1, c0, value=str(text), fmt=body_fmt)
            for k in range(1, nrows + 1):
                self.row_heights[r0 + k] = max(row_h, self.row_heights.get(r0 + k, 0.0))
        return {"row": r, "col": c, "range": _range_a1(r0, c0, r0 + nrows, c0 + wc - 1), "rows": 1 + nrows, "width_cols": wc}

    def input(self, row: Any, col: Any, value: Any, format: Any = None, key: bool = False, **style) -> dict:
        """财务模型输入单元格：蓝字；key=True 时黄底关键假设。format 可传数字格式别名或预设/字典。"""
        base = "fin_key" if key else "fin_input"
        fmt = self._fin_format(base, format, style)
        r, c = self._to_rc(row, col)
        return self.write_cell(r, c, value, format=fmt)

    def calc(self, row: Any, col: Any, formula: str, value: Any = None, format: Any = None, link: bool = False,
             **style) -> dict:
        """财务模型计算单元格：黑字公式；link=True 表示跨表链接（绿字）。value 为缓存值（可省略自动求值）。"""
        base = "fin_link" if link else "fin_formula"
        fmt = self._fin_format(base, format, style)
        r, c = self._to_rc(row, col)
        return self.formula((r, c), formula, value=value, format=fmt, **style)

    def _fin_format(self, base: str, format: Any, style: dict) -> dict:
        wb = self._wb
        if format is None:
            return wb.resolve_format(base, self._style_overrides(**style))
        if isinstance(format, str):
            if format in wb.presets:
                return wb.resolve_format(format, self._style_overrides(**style))
            return wb.resolve_format(base, {"num_format": numfmt(format), **self._style_overrides(**style)})
        if isinstance(format, dict):
            merged = dict(wb.presets.get(base, {}))
            merged.update(format)
            return wb.resolve_format(merged, self._style_overrides(**style))
        raise TypeError("format 需为预设名/数字格式别名/dict")

    def checks(self, row: int, col: int, items: Sequence[dict], label_cols: int = 2, status_cols: int = 2,
               tolerance: float = 0.01, ok_text: str = "✓ 通过", fail_text: str = "✗ 差异", **kwargs) -> dict:
        """Check 区：每项一行 = 检查项标签 + 差异值公式 + 动态状态公式（IF(ABS(差异)<=容差, 通过, 差异)）。

        items: [{'label': '资产 = 负债 + 权益', 'formula': '=J18-J19', 'value': 0.0（可选缓存）,
                 'tolerance': 0.01（可覆盖）, 'format': 'dec2', 'ok_text': ..., 'fail_text': ...}]
        状态列写成真正的公式并带缓存，输入变化后 Excel 重算会自动更新。
        """
        wb = self._wb
        r0, c0 = int(row) - 1, int(col) - 1
        label_cols = max(1, int(label_cols))
        status_cols = max(1, int(status_cols))
        out_items: list[dict] = []
        all_ok = True
        for i, it in enumerate(items):
            rr = r0 + i
            label = str(it.get("label", f"检查 {i + 1}"))
            formula = it.get("formula")
            tol = float(it.get("tolerance", tolerance))
            ok_t = str(it.get("ok_text", ok_text))
            fail_t = str(it.get("fail_text", fail_text))
            num_code = numfmt(it.get("format") or "dec2")
            lrng = _range_a1(rr, c0, rr, c0 + label_cols - 1)
            if label_cols > 1:
                self.merge(lrng)
            self._put(rr, c0, value=label, fmt=wb.resolve_format("check_label"))
            metric_c0 = c0 + label_cols
            status_c0 = metric_c0 + 1
            metric_val: Any = it.get("value", _MISSING)
            if formula:
                f = fx.normalize_formula(formula)
                if metric_val is _MISSING:
                    metric_val = None
                    has_user = False
                else:
                    has_user = True
                self._put(rr, metric_c0, value=None, formula=f, cached=(metric_val if has_user else None),
                          has_user_value=has_user, fmt=wb.resolve_format("fin_formula", {"num_format": num_code, "align": "right"}))
            else:
                if metric_val is _MISSING:
                    metric_val = None
                self._put(rr, metric_c0, value=metric_val,
                          fmt=wb.resolve_format("fin_formula", {"num_format": num_code, "align": "right"}))
            metric_ref = fx.rc_to_cell(rr + 1, metric_c0 + 1)
            status_formula = f'=IF(ABS({metric_ref})<={tol:g},"{ok_t}","{fail_t}")'
            status_text: Optional[str] = None
            ok: Optional[bool] = None
            try:
                numeric: Optional[float] = None
                if isinstance(metric_val, (int, float)) and not isinstance(metric_val, bool):
                    numeric = float(metric_val)
                elif metric_val is None and formula:
                    evaluated = wb._compute_cell_value(self.name, rr, metric_c0)
                    if isinstance(evaluated, (int, float)) and not isinstance(evaluated, bool):
                        numeric = float(evaluated)
                if numeric is not None:
                    ok = abs(numeric) <= tol + 1e-9
                    status_text = ok_t if ok else fail_t
            except Exception:
                numeric = None
            state_preset = "check_ok" if ok is True else ("check_fail" if ok is False else "check_pending")
            srng = _range_a1(rr, status_c0, rr, status_c0 + status_cols - 1)
            if status_cols > 1:
                self.merge(srng)
            self._put(rr, status_c0, value=None, formula=status_formula, cached=status_text,
                      has_user_value=(status_text is not None), fmt=wb.resolve_format(state_preset, {"align": "center", "bold": True}))
            if ok is False:
                all_ok = False
            self.row_heights[rr] = max(22.0, self.row_heights.get(rr, 0.0))
            out_items.append({"label": label, "row": rr + 1, "metric_cell": metric_ref,
                              "status_cell": fx.rc_to_cell(rr + 1, status_c0 + 1), "metric_formula": formula,
                              "status_formula": status_formula, "value": numeric, "ok": ok, "status": status_text})
        end_c = c0 + label_cols + 1 + status_cols - 1
        return {"row": r0 + 1, "col": c0 + 1, "rows": len(items),
                "range": _range_a1(r0, c0, r0 + max(0, len(items) - 1), end_c),
                "items": out_items, "ok": all_ok}

    # ------------------------------------------------------------------ KPI 卡片
    def kpis(self, items: Sequence[Any], row: int = 4, col: int = 1, width_cols: int = 3, gap: int = 1,
             value_format: Any = None, delta_format: Any = None, accent: Any = None, card_fill: Any = None,
             card_border: Any = None, max_value_size: float = 26.0, min_value_size: float = 15.0,
             label_row_h: float = 20.0, value_row_h: float = 38.0, delta_row_h: float = 18.0,
             hint_row_h: float = 16.0, fill: Any = None, height_rows: Optional[int] = None, **kwargs) -> dict:
        """KPI 卡片组：每张卡跨 width_cols 列 × 4 行（标签/大数字/涨跌/提示），卡片间留 gap 列。

        items: [{'label': '营业收入', 'value': 4280, 'format': 'wan0', 'delta': 0.124,
                 'hint': '同比 · 较去年同期', 'tone': 'positive'}]
        说明：delta 为数值时按小数比例（0.124 = +12.4%）以 'delta' 百分比格式显示并自动涨跌配色；
        也可直接传字符串（如 '+12.4%' / '达标 104%'）。tone 可覆盖顶部强调条与涨跌色。
        """
        wb = self._wb
        theme = wb.theme
        r0 = int(row) - 1
        c0 = int(col) - 1
        width_cols = max(1, int(width_cols))
        gap = max(0, int(gap))
        norm_items: list[dict] = []
        for it in items:
            if isinstance(it, dict):
                norm_items.append(dict(it))
            elif isinstance(it, (tuple, list)):
                d = {"label": it[0] if len(it) > 0 else "", "value": it[1] if len(it) > 1 else "",
                     "delta": it[2] if len(it) > 2 else None, "hint": it[3] if len(it) > 3 else ""}
                norm_items.append(d)
            else:
                raise TypeError("kpis 的 items 需为 dict 或 (label, value[, delta[, hint]])")
        n = len(norm_items)
        cards: list[dict] = []
        if n == 0:
            return {"cards": [], "row": r0 + 1, "col": c0 + 1, "rows": 4, "width_cols": width_cols, "gap": gap}
        used_last = c0 + n * (width_cols + gap) - gap - 1
        for cc in range(c0, used_last + 1):
            if cc not in self.col_widths:
                self.col_widths[cc] = 10.2 if ((cc - c0) % (width_cols + gap)) < width_cols else 1.2
        if card_fill is None and fill is not None:
            card_fill = fill
        fill = normalize_color(card_fill) if card_fill else theme.c("surface")
        edge = normalize_color(card_border) if card_border else theme.c("line")
        body_font = theme.f("body")
        display_font = theme.f("display")
        ink = theme.c("ink")
        muted = theme.c("muted")

        def card_fmt(k: int, extra: Optional[dict] = None) -> dict:
            d: dict[str, Any] = {"font_name": body_font, "font_size": 9.0, "font_color": "#" + ink,
                                 "bg_color": "#" + fill, "align": "left", "valign": "vcenter", "indent": 1}
            if k == 0:
                d.update({"top": 5, "top_color": "#" + bar_color, "left": 1, "left_color": "#" + edge,
                          "right": 1, "right_color": "#" + edge})
            elif k == 3:
                d.update({"left": 1, "left_color": "#" + edge, "right": 1, "right_color": "#" + edge,
                          "bottom": 1, "bottom_color": "#" + edge})
            else:
                d.update({"left": 1, "left_color": "#" + edge, "right": 1, "right_color": "#" + edge})
            if extra:
                d.update(extra)
            return d

        for i, item in enumerate(norm_items):
            cc0 = c0 + i * (width_cols + gap)
            for k in range(4):
                self.merge(_range_a1(r0 + k, cc0, r0 + k, cc0 + width_cols - 1))
            tone = item.get("tone")
            bar_color: Optional[str] = None
            if item.get("accent") is not None:
                bar_color = normalize_color(item["accent"])
            elif tone in ("positive", "negative", "warning", "accent", "accent2", "accent3"):
                bar_color = theme.c(tone)
            elif tone:
                try:
                    bar_color = normalize_color(tone)
                except Exception:
                    bar_color = None
            if bar_color is None:
                bar_color = normalize_color(accent) if accent else theme.c("accent")
            # 标签
            label = str(item.get("label", ""))
            self._put(r0, cc0, value=(label or None),
                      fmt=card_fmt(0, {"font_size": 9.0, "bold": True, "font_color": "#" + muted}))
            # 大数字
            raw_val = item.get("value", "")
            code = numfmt(item.get("format") or value_format or "int")
            is_num = isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool)
            display = xp.format_display(raw_val, code) if is_num else str(raw_val if raw_val is not None else "")
            avail_pt = max(24.0, (self._width_px(cc0, width_cols) - 24.0) * 0.75)
            if display:
                size = _fit_size(display, display_font, True, avail_pt, max_value_size, min_value_size, 0.5)
            else:
                size = float(max_value_size)
            vf = card_fmt(1, {"font_name": display_font, "font_size": float(size), "bold": True, "font_color": "#" + ink})
            if is_num:
                vf["num_format"] = code
            self._put(r0 + 1, cc0, value=(raw_val if raw_val is not None else None), fmt=vf)
            # 涨跌
            delta = item.get("delta")
            if delta is not None and delta != "":
                if isinstance(delta, (int, float)) and not isinstance(delta, bool):
                    delta_code = numfmt(item.get("delta_format") or delta_format or "delta")
                    dcolor = None
                    if item.get("delta_tone") is not None:
                        dcolor = self._tone_color(item["delta_tone"])
                    elif item.get("delta_color") is not None:
                        dcolor = self._tone_color(item["delta_color"])
                    elif tone in ("positive", "negative", "warning"):
                        dcolor = theme.c(tone)
                    if dcolor is None:
                        dcolor = theme.c("positive") if delta > 0 else (theme.c("negative") if delta < 0 else theme.c("muted"))
                    df = card_fmt(2, {"font_size": 9.5, "bold": True, "font_color": "#" + dcolor, "num_format": delta_code})
                    self._put(r0 + 2, cc0, value=delta, fmt=df)
                else:
                    delta_text = str(delta)
                    dcolor = None
                    if item.get("delta_tone") is not None:
                        dcolor = self._tone_color(item["delta_tone"])
                    elif item.get("delta_color") is not None:
                        dcolor = self._tone_color(item["delta_color"])
                    elif tone in ("positive", "negative", "warning"):
                        dcolor = theme.c(tone)
                    if dcolor is None:
                        s = delta_text.strip()
                        if s.startswith(("+", "▲", "↑", "增长", "提升", "上升")):
                            dcolor = theme.c("positive")
                        elif s.startswith(("-", "−", "–", "▼", "↓", "下降", "减少", "下滑")):
                            dcolor = theme.c("negative")
                        else:
                            dcolor = theme.c("muted")
                    df = card_fmt(2, {"font_size": 9.5, "bold": True, "font_color": "#" + dcolor})
                    self._put(r0 + 2, cc0, value=delta_text, fmt=df)
            else:
                self._put(r0 + 2, cc0, value=None, fmt=card_fmt(2))
            # 提示
            hint = item.get("hint")
            if hint not in (None, ""):
                self._put(r0 + 3, cc0, value=str(hint), fmt=card_fmt(3, {"font_size": 8.5, "font_color": "#" + muted}))
            else:
                self._put(r0 + 3, cc0, value=None, fmt=card_fmt(3))
            cards.append({"label": label, "value": raw_val, "delta": delta, "hint": item.get("hint"),
                          "row": r0 + 1, "col": cc0 + 1, "width_cols": width_cols,
                          "range": _range_a1(r0, cc0, r0 + 3, cc0 + width_cols - 1),
                          "value_cell": fx.rc_to_cell(r0 + 2, cc0 + 1), "bar_color": "#" + bar_color})
        for k, h in enumerate((label_row_h, value_row_h, delta_row_h, hint_row_h)):
            self.row_heights[r0 + k] = max(float(h), self.row_heights.get(r0 + k, 0.0))
        return {"cards": cards, "row": r0 + 1, "col": c0 + 1, "rows": 4, "width_cols": width_cols, "gap": gap,
                "range": _range_a1(r0, c0, r0 + 3, used_last)}

    def metrics(self, *args, **kwargs) -> dict:
        """kpis 的别名。"""
        return self.kpis(*args, **kwargs)

    # ------------------------------------------------------------------ 数据表格
    def table(self, row: int, col: int, headers: Sequence[str], rows: Sequence[Sequence[Any]],
              col_formats: Any = None, col_widths: Any = None, col_align: Any = None,
              total_rows: Any = None, autofilter: bool = True, freeze: Any = True, zebra: bool = False,
              header_fill: Any = None, conditional: Any = None, validations: Any = None,
              comments: Any = None, table_name: Optional[str] = None, *, col_aggs: Any = None,
              totals: Any = None, wrap: bool = False, header_wrap: Optional[bool] = None,
              header_height: Optional[float] = None, row_height: Optional[float] = None,
              first_col_bold: bool = False, header_color: Any = None, cell_bg: Any = None,
              total_style: str = "auto", **kwargs) -> dict:
        """写入带设计的表格（表头/数字格式/列宽行高/对齐/合计公式+缓存/条件格式/验证/批注/筛选/冻结）。

        headers: 表头字符串列表。
        rows: 每行一个 list；单元格可为：
          * 标量（str/数字/日期/None）；以 '=' 开头的字符串自动按公式处理并自动求值缓存；
          * dict: {'value': 值} 或 {'formula': '=...', 'cached': 缓存值(可省，自动求值)}；
            可附带 'format'（预设名/数字格式别名/dict）、'bold','italic','color','bg','align','wrap','num_format','comment','tone'。
        col_formats: 每列格式，list/dict；元素可为 None / 数字格式别名或自定义格式 / 预设名(如 'fin_input','fin_key','fin_formula','fin_link') / dict{'base','num_format',...}。
        col_widths: 每列列宽（字符），None 时自动估算。
        col_align: 每列对齐；None 自动（数字右对齐、文本左对齐、日期居中）。
        total_rows: 合计行规格；支持：
          * True -> 自动追加一行“合计”（数值列求和，百分比/倍数列跳过）；
          * dict 或 [dict, ...] -> 追加合计/小计行：{'label': '合计', 'style': 'total'|'subtotal',
              'agg': {列键: 'sum'|'avg'|'min'|'max'|'count'|'median'|None}, 'values': {列键: 值},
              'formulas': {列键: '=SUM(...)'}, 'cached': {列键: 缓存值}, 'label_col': 0}
            列键可为表头名、0-based 列索引或列字母；合计公式写成真正的 Excel 公式（SUM/AVERAGE/...）并带 Python 计算的缓存值。
          * int / [int, ...] -> 把 rows 中对应 0-based 数据行改为合计样式（不追加）。
          * totals= 为 total_rows 的别名。
        conditional: 内联条件格式规格（dict 或 list）：{'column': 表头名/列索引, 'kind': 'data_bar'|'color_scale'|'icon_set'|'cell'|'formula'|...,...}
          或带 'range' 的显式规格；作用于数据行（不含表头/合计行）。
        validations: 内联数据验证规格（dict 或 list）：{'column': 表头名/列索引, 'type': 'list', 'values': [...], ...} 或带 'range'。
        comments: 批注：dict {列键: '批注文本' 或 {'text':..., 'author':..., 'width':..., 'height':...}} 附加到表头；
          或 list [{'column': 列键, 'row': 数据行 0-based, 'text': '...'}, {'cell': 'H7', 'text': '...'}]。
        table_name: 逻辑表名（用于返回信息与 QA；不创建 Excel ListObject，见最终说明）。
        """
        wb = self._wb
        theme = wb.theme
        p = wb.presets
        r = int(row)
        c = int(col)
        r0, c0 = r - 1, c - 1
        headers = [str(h) for h in headers]
        ncols = len(headers)
        if ncols == 0:
            raise ValueError("table 至少需要 1 列")
        rows_in = [list(rr) for rr in (rows or [])]
        for rr in rows_in:
            if len(rr) < ncols:
                rr.extend([None] * (ncols - len(rr)))
            elif len(rr) > ncols:
                raise ValueError(f"第 {rows_in.index(rr) + 1} 行有 {len(rr)} 个单元格，多于 {ncols} 列")
        nrows = len(rows_in)
        body_font = theme.f("body")
        surface = theme.c("surface")
        ink = theme.c("ink")
        muted = theme.c("muted")
        line_c = theme.c("line")
        zebra_bg = mix(surface, theme.c("surface2"), 0.55)

        # ---- 合计行参数规范化
        appended_specs: list[dict] = []
        style_indices: list[int] = []

        def _consume_totals(arg: Any) -> None:
            if arg is None or arg is False:
                return
            if arg is True:
                appended_specs.append({})
                return
            if isinstance(arg, dict):
                appended_specs.append(dict(arg))
                return
            if isinstance(arg, int) and not isinstance(arg, bool):
                style_indices.append(int(arg))
                return
            if isinstance(arg, (list, tuple)):
                for x in arg:
                    _consume_totals(x)
                return
            raise TypeError(f"无效的 total_rows/totals 规格: {arg!r}")

        _consume_totals(total_rows)
        _consume_totals(totals)
        # 表头占 1 行 + 数据 nrows 行 + 追加合计行 len(appended_specs) 行（合计行从 r0+nrows+1 开始）
        end_row0 = r0 + nrows + len(appended_specs)
        end_col0 = c0 + ncols - 1
        for m in self.merges:
            if not (end_row0 < m["r1"] or r0 > m["r2"] or end_col0 < m["c1"] or c0 > m["c2"]):
                raise ValueError(f"表格区域 {_range_a1(r0, c0, end_row0, end_col0)} 与已有合并 {m['range']} 重叠")
        existing = [k for k in self.cells.keys() if r0 <= k[0] <= end_row0 and c0 <= k[1] <= end_col0]
        if existing and nrows > 0:
            self._warn(f"表格 {table_name or _range_a1(r0, c0, end_row0, end_col0)} 覆盖了 {len(existing)} 个已有单元格")

        def _col_list(arg: Any, default: Any = None) -> list:
            if arg is None:
                return [default] * ncols
            if isinstance(arg, dict):
                out = [default] * ncols
                for k, v in arg.items():
                    out[self._col_index(k, headers)] = v
                return out
            if isinstance(arg, (list, tuple)):
                out = [default] * ncols
                for i, v in enumerate(arg[:ncols]):
                    out[i] = v
                return out
            if isinstance(arg, str):
                out = [default] * ncols
                out[0] = arg
                return out
            raise TypeError("列参数需为 list / dict / 单值")

        def _parse_colspec(spec: Any) -> dict:
            d: dict[str, Any] = {"num_format": None, "base": "table_cell", "overrides": {}}
            if spec is None:
                return d
            if isinstance(spec, str):
                if spec in p:
                    d["base"] = spec
                    nf0 = p[spec].get("num_format")
                    if nf0:
                        d["num_format"] = nf0
                else:
                    d["num_format"] = numfmt(spec)
                return d
            if isinstance(spec, dict):
                s = dict(spec)
                base = s.pop("base", None) or "table_cell"
                if base not in p:
                    raise ValueError(f"未知的列格式预设: {base!r}")
                nf = s.pop("num_format", None)
                if nf is not None:
                    nf = numfmt(nf)
                d["base"] = base
                d["num_format"] = nf
                d["overrides"] = s
                return d
            raise TypeError(f"无效的 col_formats 项: {spec!r}")

        colspecs = [_parse_colspec(x) for x in _col_list(col_formats, None)]

        # ---- 对齐
        def _auto_align(i: int) -> str:
            cs = colspecs[i]
            nf_a = cs.get("num_format") or ""
            if (nf_a and nf_a != "@") or cs["base"] in ("fin_input", "fin_key", "fin_formula", "fin_link"):
                return "right"
            nums = 0
            texts = 0
            for rowvals in rows_in:
                v = rowvals[i]
                raw = v
                if isinstance(v, dict):
                    raw = v.get("formula") or v.get("value", v.get("v"))
                if raw is None or raw == "":
                    continue
                if isinstance(raw, bool):
                    texts += 1
                elif isinstance(raw, (int, float)):
                    nums += 1
                elif isinstance(raw, (date, datetime)):
                    return "center"
                else:
                    texts += 1
            return "right" if (nums > 0 and nums >= texts) else "left"

        raw_aligns = _col_list(col_align, None)
        aligns: list[str] = []
        for i, a in enumerate(raw_aligns):
            if a is None or str(a).lower() == "auto":
                aligns.append(_auto_align(i))
            else:
                aa = str(a).lower()
                aligns.append(aa if aa in ("left", "center", "right") else "left")

        # ---- 列宽
        raw_widths = _col_list(col_widths, None)
        widths: list[float] = []
        for i in range(ncols):
            w = raw_widths[i]
            if w is None and (c0 + i) in self.col_widths:
                # 尊重调用方预先通过 column_widths() 设置的列宽
                w = self.col_widths[c0 + i]
            if w is None:
                texts: list[str] = [headers[i]]
                for rowvals in rows_in:
                    v = rowvals[i]
                    code = colspecs[i]["num_format"]
                    raw = v
                    if isinstance(v, dict):
                        if v.get("formula"):
                            raw = v.get("cached", v.get("cache", v.get("value")))
                            if raw is None:
                                raw = None
                        else:
                            raw = v.get("value", v.get("v"))
                        if v.get("num_format"):
                            code = numfmt(v["num_format"])
                    if isinstance(raw, str) and raw.startswith("="):
                        raw = None
                    if raw is None:
                        continue
                    texts.append(str(raw) if isinstance(raw, str) else xp.format_display(raw, code))
                for sp in appended_specs:
                    texts.append(str(sp.get("label", "合计")))
                max_px = max([xp.estimate_text_px(t, body_font, 10.0, False) for t in texts] + [36.0])
                max_px = max(max_px, xp.estimate_text_px(headers[i], body_font, 10.0, True))
                w = round(max(9.0, min(34.0, (max_px + 17.0) / 7.0)), 1)
            w = float(w)
            if w <= 0:
                w = self.col_widths.get(c0 + i, self.default_col_width)
            widths.append(w)
            self.col_widths[c0 + i] = w

        # ---- 格式构造
        def _apply_extra_fmt(fmt: dict, extra: Optional[dict]) -> dict:
            if not extra:
                return fmt
            return wb.resolve_format(fmt, extra)

        def _body_fmt(i: int, override: Any = None, *, row_kind: str = "body", alt: bool = False,
                      align: Optional[str] = None, extra: Optional[dict] = None) -> dict:
            cs = colspecs[i]
            base = "table_cell" if row_kind == "body" else ("table_total" if row_kind == "total" else "table_subtotal")
            nf = cs.get("num_format")
            ov: dict[str, Any] = {}
            if row_kind == "body":
                ov.update(cs["overrides"])
            if nf:
                ov["num_format"] = nf
            if align:
                ov["align"] = align
            if override is not None:
                if isinstance(override, str):
                    if override in p:
                        pp = dict(p[override])
                        if nf and not pp.get("num_format"):
                            pp["num_format"] = nf
                        if row_kind != "body":
                            tp = p[base]
                            pp["bold"] = True
                            for kk in ("top", "top_color", "bottom", "bottom_color"):
                                if kk in tp:
                                    pp[kk] = tp[kk]
                            if "align" not in pp:
                                pp["align"] = align or "left"
                        return _apply_extra_fmt(wb.resolve_format(pp, {}), extra)
                    ov["num_format"] = numfmt(override)
                elif isinstance(override, dict):
                    ov.update(override)
                else:
                    raise TypeError(f"无效的单元格 format: {override!r}")
            fmt = wb.resolve_format(base, ov)
            if alt and row_kind == "body" and fmt.get("bg_color") == "#" + surface and "bg_color" not in (extra or {}):
                fmt["bg_color"] = "#" + zebra_bg
            if row_kind == "body" and first_col_bold and i == 0:
                fmt["bold"] = True
            if row_kind == "body" and cell_bg is not None and "bg_color" not in (extra or {}) and cs["base"] == "table_cell":
                fmt["bg_color"] = "#" + normalize_color(cell_bg)
            return _apply_extra_fmt(fmt, extra)

        # ---- 表头
        if header_fill is not None:
            hfill = normalize_color(header_fill)
        else:
            hfill = normalize_color(p["table_header"]["bg_color"])
        if header_color is not None:
            hcolor = normalize_color(header_color)
        elif header_fill is not None:
            hcolor = ensure_contrast(readable_on(hfill, "#111111", "#FFFFFF"), hfill, 4.5)
        else:
            hcolor = normalize_color(p["table_header"]["font_color"])
        header_h = float(header_height) if header_height is not None else 26.0
        hfmt_base = p["table_header"]
        for j in range(ncols):
            hf = wb.resolve_format("table_header", {"bg_color": "#" + hfill, "font_color": "#" + hcolor, "align": aligns[j]})
            avail_px = self._width_px(c0 + j, 1) - 16.0
            need_wrap = header_wrap if header_wrap is not None else (xp.estimate_text_px(headers[j], body_font, 10.0, True) > max(12.0, avail_px))
            if need_wrap:
                hf["text_wrap"] = True
                try:
                    hlines = wrap_text(headers[j], body_font, 10.0, True, max(8.0, avail_px * 0.75))
                except Exception:
                    hlines = headers[j].split("\n")
                header_h = max(header_h, len(hlines) * 13.4 + 11.0)
            else:
                hf["text_wrap"] = False
            self._put(r0, c0 + j, value=(headers[j] if headers[j] != "" else None), fmt=hf)
        self.row_heights[r0] = max(self.row_heights.get(r0, 0.0), header_h)

        # ---- 数据行（整数形式的 total_rows 用于把已有行改成合计样式；支持 -1 指最后一行）
        style_idx_set = set()
        for _sidx in style_indices:
            try:
                _si = int(_sidx)
            except Exception:
                continue
            style_idx_set.add(_si if _si >= 0 else nrows + _si)
        for i, rowvals in enumerate(rows_in):
            rr = r0 + 1 + i
            max_h = float(row_height) if row_height is not None else 22.0
            for j in range(ncols):
                spec = rowvals[j]
                formula: Optional[str] = None
                raw: Any = None
                cached: Any = None
                has_user = False
                override: Any = None
                extra: dict[str, Any] = {}
                comment: Any = None
                if isinstance(spec, dict):
                    d = dict(spec)
                    if d.get("formula"):
                        formula = fx.normalize_formula(d["formula"])
                        if "cached" in d:
                            cval = d["cached"]
                        elif "cache" in d:
                            cval = d["cache"]
                        elif "value" in d:
                            cval = d["value"]
                        else:
                            cval = _MISSING
                        has_user = cval is not _MISSING and cval is not None
                        cached = cval if has_user else None
                        raw = None
                    else:
                        raw = d.get("value", d.get("v"))
                        if isinstance(raw, str) and raw.startswith("=") and len(raw) > 1:
                            formula = fx.normalize_formula(raw)
                            raw = None
                    override = d.get("format")
                    comment = d.get("comment")
                    if d.get("tone") and override is None:
                        tc = self._tone_color(d.get("tone"))
                        if tc:
                            extra["font_color"] = "#" + tc
                    for k_src, k_dst in (("bold", "bold"), ("italic", "italic"), ("color", "font_color"),
                                         ("bg", "bg_color"), ("align", "align"), ("wrap", "text_wrap"),
                                         ("indent", "indent"), ("num_format", "num_format"), ("size", "font_size")):
                        if k_src in d and d[k_src] is not None:
                            val = d[k_src]
                            if k_dst in ("font_color", "bg_color"):
                                val = "#" + normalize_color(val)
                            elif k_dst == "num_format":
                                val = numfmt(val)
                            extra[k_dst] = val
                else:
                    raw = spec
                    if isinstance(raw, str) and raw.startswith("=") and len(raw) > 1:
                        formula = fx.normalize_formula(raw)
                        raw = None
                rk = "total" if i in style_idx_set else "body"
                fmt = _body_fmt(j, override, row_kind=rk, alt=(bool(zebra) and i % 2 == 1), align=aligns[j], extra=extra)
                if wrap:
                    fmt["text_wrap"] = True
                if formula:
                    self._put(rr, c0 + j, value=None, formula=formula, cached=cached, has_user_value=has_user, fmt=fmt, comment=comment)
                else:
                    if raw is not None and not isinstance(raw, (str, int, float, bool, date, datetime, dtime)):
                        raise TypeError(f"表格单元格不支持的类型 {type(raw).__name__}（{fx.rc_to_cell(rr + 1, c0 + j + 1)}）")
                    self._put(rr, c0 + j, value=raw, fmt=fmt, comment=comment)
                if wrap and not formula:
                    txt = str(raw) if isinstance(raw, str) else xp.format_display(raw, colspecs[j].get("num_format"))
                    if txt:
                        avail_pt = max(8.0, (self._width_px(c0 + j, 1) - 17.0) * 0.75)
                        try:
                            ln = wrap_text(txt, body_font, 10.0, False, avail_pt)
                        except Exception:
                            ln = txt.split("\n")
                        max_h = max(max_h, len(ln) * 13.6 + 8.0)
                elif formula and wrap and cached is not None and isinstance(cached, str):
                    max_h = max(max_h, 24.0)
            self.row_heights[rr] = max(self.row_heights.get(rr, 0.0), max_h)

        # ---- 合计行（追加）
        def _numeric_cell_value(row0: int, col0: int) -> Optional[float]:
            cell = self.cells.get((row0, col0))
            if cell is None:
                return None
            if cell.formula:
                v = cell.cached
                if v is None or isinstance(v, bool) or not isinstance(v, (int, float)):
                    try:
                        v = wb._compute_cell_value(self.name, row0, col0)
                    except Exception:
                        v = None
                return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            v = cell.value
            return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        if col_aggs is not None:
            col_aggs_list: Optional[list] = _col_list(col_aggs, _MISSING)
        else:
            col_aggs_list = None
        func_map = {"sum": "SUM", "avg": "AVERAGE", "average": "AVERAGE", "mean": "AVERAGE",
                    "min": "MIN", "max": "MAX", "count": "COUNT", "median": "MEDIAN"}

        def _clean_num(x: Any) -> Any:
            if isinstance(x, float):
                if abs(x - round(x)) < 1e-9:
                    return int(round(x))
                return round(x, 10)
            return x

        total_infos: list[dict] = []
        for ti, sp in enumerate(appended_specs):
            tr = r0 + nrows + 1 + ti
            style_kind = str(sp.get("style") or (total_style if total_style and total_style != "auto" else "total")).lower()
            row_kind = "total" if style_kind in ("total", "grand", "合计") else "subtotal"
            label_col = self._col_index(sp.get("label_col", 0), headers)
            label = str(sp.get("label", "合计" if ti == 0 else "小计"))
            val_map: dict[int, Any] = {}
            fml_map: dict[int, Any] = {}
            cache_map: dict[int, Any] = {}
            agg_map: dict[int, Any] = {}
            for key, target in (("values", val_map), ("formulas", fml_map), ("cached", cache_map), ("agg", agg_map)):
                rawm = sp.get(key)
                if rawm is None:
                    continue
                if isinstance(rawm, dict):
                    for k, v in rawm.items():
                        target[self._col_index(k, headers)] = v
                elif isinstance(rawm, (list, tuple)):
                    for k, v in enumerate(rawm):
                        if k < ncols and v is not None:
                            target[k] = v
            for j in range(ncols):
                rk_align = aligns[j] if j != label_col else "left"
                if j in val_map:
                    v = val_map[j]
                    fmt = _body_fmt(j, None, row_kind=row_kind, align=rk_align)
                    self._put(tr, c0 + j, value=v, fmt=fmt)
                    continue
                if j in fml_map:
                    fml = fx.normalize_formula(fml_map[j])
                    cv = cache_map.get(j, _MISSING)
                    has_u = cv is not _MISSING and cv is not None
                    fmt = _body_fmt(j, None, row_kind=row_kind, align=rk_align)
                    self._put(tr, c0 + j, value=None, formula=fml, cached=(cv if has_u else None), has_user_value=has_u, fmt=fmt)
                    continue
                if j == label_col:
                    fmt = _body_fmt(j, None, row_kind=row_kind, align="left")
                    fmt["bold"] = True
                    self._put(tr, c0 + j, value=label, fmt=fmt)
                    continue
                # 聚合方式
                if j in agg_map:
                    agg = agg_map[j]
                elif col_aggs_list is not None and col_aggs_list[j] is not _MISSING:
                    agg = col_aggs_list[j]
                else:
                    nf = colspecs[j].get("num_format") or ""
                    if "%" in nf or '"x"' in nf or "x\"" in nf:
                        agg = None
                    else:
                        cnt = sum(1 for k in range(nrows) if _numeric_cell_value(r0 + 1 + k, c0 + j) is not None)
                        agg = "sum" if cnt > 0 else None
                if agg in (None, "", "none", False):
                    self._put(tr, c0 + j, value=None, fmt=_body_fmt(j, None, row_kind=row_kind, align=rk_align))
                    continue
                func = func_map.get(str(agg).lower())
                if func is None:
                    raise ValueError(f"不支持的聚合方式: {agg!r}（可用 sum/avg/min/max/count/median/None）")
                if nrows == 0:
                    self._put(tr, c0 + j, value=None, fmt=_body_fmt(j, None, row_kind=row_kind, align=rk_align))
                    continue
                nums = [_numeric_cell_value(r0 + 1 + k, c0 + j) for k in range(nrows)]
                nums = [x for x in nums if x is not None]
                if not nums and func not in ("COUNT",):
                    self._put(tr, c0 + j, value=None, fmt=_body_fmt(j, None, row_kind=row_kind, align=rk_align))
                    continue
                if func == "SUM":
                    pyval: Any = sum(nums)
                elif func == "AVERAGE":
                    pyval = sum(nums) / len(nums)
                elif func == "MIN":
                    pyval = min(nums)
                elif func == "MAX":
                    pyval = max(nums)
                elif func == "COUNT":
                    pyval = len(nums)
                else:  # MEDIAN
                    s_ = sorted(nums)
                    n_ = len(s_)
                    pyval = s_[n_ // 2] if n_ % 2 else (s_[n_ // 2 - 1] + s_[n_ // 2]) / 2.0
                pyval = _clean_num(pyval)
                col_letter = fx.num_to_col(c0 + j + 1)
                ref_rng = f"{col_letter}{r + 1}:{col_letter}{r + nrows}"
                fml = f"={func}({ref_rng})"
                fmt = _body_fmt(j, None, row_kind=row_kind, align=rk_align)
                self._put(tr, c0 + j, value=None, formula=fml, cached=pyval, has_user_value=True, fmt=fmt)
            self.row_heights[tr] = max(self.row_heights.get(tr, 0.0), 24.0)
            total_infos.append({"label": label, "row": tr + 1, "range": _range_a1(tr, c0, tr, end_col0),
                                "style": row_kind})

        # ---- 批注
        n_comments = 0

        def _attach_comment(row0: int, col0: int, text: Any, opts: Optional[dict] = None) -> None:
            if text is None or str(text) == "":
                return
            cell = self.cells.get((row0, col0))
            if cell is None:
                cell = self._put(row0, col0, value=None, fmt=wb.resolve_format("body"))
            cell.comment = str(text)
            cell.comment_opts = dict(opts or {})

        if comments:
            if isinstance(comments, dict):
                for key, val in comments.items():
                    idx = self._col_index(key, headers)
                    if isinstance(val, dict):
                        txt = val.get("text", val.get("comment", ""))
                        copts = {k: v for k, v in val.items() if k not in ("text", "comment")}
                    else:
                        txt, copts = str(val), {}
                    _attach_comment(r0, c0 + idx, txt, copts)
                    n_comments += 1
            elif isinstance(comments, (list, tuple)):
                for item in comments:
                    if not isinstance(item, dict):
                        raise TypeError("comments 列表项需为 dict")
                    it = dict(item)
                    txt = it.pop("text", it.pop("comment", ""))
                    if "cell" in it:
                        cr, cc = fx.cell_to_rc(str(it["cell"]))
                        _attach_comment(cr - 1, cc - 1, txt, it)
                    else:
                        key = it.get("column", it.get("col", it.get("header")))
                        if key is None:
                            raise ValueError("comments 项需要 column/header/cell")
                        idx = self._col_index(key, headers)
                        di = it.get("row", it.get("data_row", None))
                        rr = (r0 + 1 + int(di)) if di is not None else r0
                        opts = {k: v for k, v in it.items() if k not in ("row", "data_row", "column", "col", "header")}
                        _attach_comment(rr, c0 + idx, txt, opts)
                    n_comments += 1

        # ---- 内联条件格式 / 数据验证
        cond_infos: list[dict] = []
        if conditional:
            cs_list = conditional if isinstance(conditional, (list, tuple)) else [conditional]
            for cs in cs_list:
                if not isinstance(cs, dict):
                    raise TypeError("table 的 conditional 需为 dict 或 list[dict]")
                spec_c = dict(cs)
                if "range" in spec_c:
                    rng_ = spec_c.pop("range")
                    kind_ = spec_c.pop("kind", spec_c.pop("type", "data_bar"))
                else:
                    key = spec_c.pop("column", spec_c.pop("col", spec_c.pop("header", None)))
                    if key is None:
                        raise ValueError("table 的 conditional 需要 column/header 或 range")
                    idx = self._col_index(key, headers)
                    kind_ = spec_c.pop("kind", spec_c.pop("type", "data_bar"))
                    if nrows <= 0:
                        continue
                    rng_ = _range_a1(r0 + 1, c0 + idx, r0 + nrows, c0 + idx)
                cond_infos.append(self.conditional(rng_, kind=kind_, **spec_c))
        val_infos: list[dict] = []
        if validations:
            vs_list = validations if isinstance(validations, (list, tuple)) else [validations]
            for vs in vs_list:
                if not isinstance(vs, dict):
                    raise TypeError("table 的 validations 需为 dict 或 list[dict]")
                spec_v = dict(vs)
                if "range" in spec_v:
                    rng_ = spec_v.pop("range")
                else:
                    key = spec_v.pop("column", spec_v.pop("col", spec_v.pop("header", None)))
                    if key is None:
                        raise ValueError("table 的 validations 需要 column/header 或 range")
                    idx = self._col_index(key, headers)
                    if nrows <= 0:
                        continue
                    rng_ = _range_a1(r0 + 1, c0 + idx, r0 + nrows, c0 + idx)
                val_infos.append(self.validation(rng_, spec_v))

        # ---- 自动筛选 / 冻结
        applied_filter = None
        if autofilter and nrows >= 1:
            frng = _range_a1(r0, c0, r0 + nrows, end_col0)
            applied_filter = self.autofilter(frng)
        if freeze:
            if self.freeze_cell is None or freeze == "force":
                # 冻结线位于表头下方、表格起始列：如表头在第 6 行、表格在 A 列 -> 冻结点 A7
                self.freeze(fx.rc_to_cell(r + 1, c))
            elif freeze is not True:
                pass

        # ---- 汇总信息
        columns_info: dict[str, dict] = {}
        for j, h in enumerate(headers):
            columns_info[h] = {"index": j, "letter": fx.num_to_col(c0 + j + 1),
                               "header_cell": fx.rc_to_cell(r, c0 + j + 1),
                               "data_range": _range_a1(r0 + 1, c0 + j, r0 + nrows, c0 + j) if nrows else None,
                               "format": colspecs[j].get("num_format"), "align": aligns[j], "width": widths[j]}
        tname = table_name or f"Table{len(self.tables) + 1}"
        info = {
            "name": tname, "row": r, "col": c, "rows": nrows, "cols": ncols,
            "range": _range_a1(r0, c0, end_row0, end_col0),
            "header_range": _range_a1(r0, c0, r0, end_col0),
            "data_range": _range_a1(r0 + 1, c0, r0 + nrows, end_col0) if nrows else None,
            "data_start_row": (r + 1) if nrows else None, "data_end_row": (r + nrows) if nrows else None,
            "end_row": end_row0 + 1, "headers": list(headers), "columns": columns_info,
            "total_rows": total_infos, "autofilter": applied_filter["autofilter"] if applied_filter else None,
            "conditional": cond_infos, "validations": val_infos,
            "comment_count": n_comments, "formula_count": sum(1 for k in range(r0, end_row0 + 1) for j in range(ncols) if (self.cells.get((k, c0 + j)) is not None and self.cells[(k, c0 + j)].formula)),
        }
        self.tables.append({"name": tname, "row": r, "col": c, "rows": nrows, "cols": ncols, "headers": list(headers),
                            "range": info["range"], "data_range": info["data_range"], "columns": columns_info,
                            "total_rows": total_infos, "colspecs": colspecs})
        return info

    # ------------------------------------------------------------------ 原生图表
    def _ref_info(self, ref: str) -> tuple[str, int, int, int, int]:
        wb = self._wb
        s = str(ref).strip()
        if s.startswith("="):
            s = s[1:].strip()
        if "!" in s:
            sheet_name, body = fx.split_sheet_ref(s, self.name)
        else:
            sheet_name, body = self.name, s
        if sheet_name not in [x.name for x in wb.sheets]:
            raise ValueError(f"图表引用的工作表不存在: {sheet_name!r}")
        rr = fx.parse_ref_text(body, sheet_name)
        if isinstance(rr, fx.Ref):
            return sheet_name, rr.row, rr.col, rr.row, rr.col
        return sheet_name, rr.r1, rr.c1, rr.r2, rr.c2

    def _range_for_chart(self, info: tuple[str, int, int, int, int]) -> list[Any]:
        wb = self._wb
        sh_name, r1, c1, r2, c2 = info
        sh = wb._sheet_by_name(sh_name)
        if r1 == r2 and c1 == c2:
            cells = [(r1, c1)]
        elif r1 == r2:
            cells = [(r1, cc) for cc in range(c1, c2 + 1)]
        elif c1 == c2:
            cells = [(rr, c1) for rr in range(r1, r2 + 1)]
        else:
            raise ValueError(f"图表数据范围必须是单行或单列: {sh_name}!{fx.rc_to_cell(r1, c1)}:{fx.rc_to_cell(r2, c2)}")
        out: list[Any] = []
        for (rr, cc) in cells:
            cell = sh.cells.get((rr - 1, cc - 1))
            v = xp.cell_raw_value(cell)
            if cell is not None and cell.formula and cell.cached is None:
                v = wb._compute_cell_value(sh_name, rr - 1, cc - 1)
            code = (cell.fmt or {}).get("num_format") if cell is not None else None
            out.append((v, code))
        return out

    def chart(self, kind: str, row: int, col: int, width_px: int = 640, height_px: int = 320,
              categories: Any = None, series: Any = None, title: Optional[str] = None,
              subtitle: Optional[str] = None, stacked: bool = False, percent_stacked: bool = False,
              legend: bool = True, legend_position: str = "bottom", grid: bool = True,
              show_values: bool = True, show_percentage: Optional[bool] = None,
              show_category: bool = False, show_series_name: bool = False,
              num_format: Optional[str] = None, secondary_num_format: Optional[str] = None,
              value_format: Optional[str] = None, colors: Optional[Sequence[str]] = None,
              accent: Any = None, gap: int = 60, overlap: Optional[int] = None, smooth: bool = False,
              hole_size: int = 58, label_position: Optional[str] = None, data_labels: Optional[dict] = None,
              x_axis_title: Optional[str] = None, y_axis_title: Optional[str] = None,
              title_size: float = 13.5, font_size: float = 9.5, title_color: Any = None,
              subtitle_color: Any = None, chart_bg: Any = None, plot_bg: Any = None, border: bool = False,
              line_width: float = 2.25, marker_size: int = 5, source_data: str = "hidden",
              x_offset: int = 0, y_offset: int = 0, object_position: int = 2, **kwargs) -> dict:
        """插入 XlsxWriter 原生图表（可编辑、Excel 可重算/重绘）。

        kind: column（柱）/ bar（横向条）/ line（折线）/ area（面积）/ pie（饼）/ doughnut（环）/ combo（组合）。
        categories / series 中每一项的 values 可以是：
          * Python 列表（原始数据）→ 自动写入一张隐藏的“图表数据N”辅助表并让图表引用它；
          * 单元格区域字符串（如 'B5:B12'、'=明细!$C$5:$C$12'）→ 直接引用该区域，数据变化图表自动更新。
        series: [{'name': '营业收入', 'values': [...], 'color': '#..', 'type': 'column'|'line'|...（combo 用）, 'axis': 'primary'|'secondary', 'num_format': ...}, ...]
          combo 时每个系列用 type 指定图形，axis='secondary' 走次坐标轴（如营收柱 + 毛利率线）。
        show_values: 数据标签；show_percentage: 饼/环默认显示百分比（默认 None -> 自动 True），show_category 可附类别名。
        num_format: 轴与数据标签的数字格式（Excel 自定义格式串，如 '#,##0'、'0.0%'）；未指定时可用 value_format 的常见 Python 格式串推断。
        """
        wb = self._wb
        theme = wb.theme
        r0, c0 = int(row) - 1, int(col) - 1
        raw_kind = str(kind or "column").lower().strip()
        kind_aliases = {"col": "column", "hbar": "bar", "donut": "doughnut", "combined": "combo"}
        raw_kind = kind_aliases.get(raw_kind, raw_kind)
        if raw_kind not in ("column", "bar", "line", "area", "pie", "doughnut", "combo"):
            raise ValueError(f"不支持的图表类型: {kind!r}（可用 column/bar/line/area/pie/doughnut/combo）")
        if series is None:
            raise ValueError("chart 需要 series")
        if isinstance(series, dict):
            series = [{"name": str(k), "values": v} for k, v in series.items()]
        series = list(series)
        if not series:
            raise ValueError("chart 的 series 不能为空")
        palette = xp.chart_palette(theme)
        if accent is not None:
            palette = ["#" + normalize_color(accent)] + palette[1:]
        if colors:
            palette = ["#" + normalize_color(x) for x in colors] + palette[len(colors):]
        body_font = theme.f("body")
        display_font = theme.f("display") or body_font
        surface = theme.c("surface")
        muted = theme.c("muted")
        num_fmt = numfmt(num_format) if num_format else None
        if not num_fmt:
            vf = str(value_format or "").strip()
            vf_map = {"{:.0f}": "#,##0", "{:,.0f}": "#,##0", "{:,.1f}": "#,##0.0", "{:.1f}": "#,##0.0",
                      "{:,.2f}": "#,##0.00", "{:.2f}": "#,##0.00", "{:.0%}": "0%", "{:.1%}": "0.0%",
                      "{:.2%}": "0.00%", "{:,.0%}": "0%", "{:,.1%}": "0.0%", "{:.0f}%": "0#%"}
            if not vf:
                num_fmt = "#,##0"
            elif vf in vf_map:
                num_fmt = vf_map[vf]
            elif vf.startswith("{"):
                num_fmt = "#,##0"
            else:
                # 技能文档里 value_format 也可能直接传 Excel 数字格式（如 "#,##0"、"¥#,##0"、"0.0%"）
                num_fmt = vf
        sec_fmt = numfmt(secondary_num_format) if secondary_num_format else num_fmt

        # 解析 categories / series 的数据来源
        helper_needed = False
        cat_raw_list: Optional[list] = None
        cat_ref: Optional[tuple] = None
        if categories is None:
            cat_raw_list = None
        elif isinstance(categories, str):
            cat_ref = self._ref_info(categories)
        else:
            cat_raw_list = list(categories)
        entries: list[dict] = []
        for i, s in enumerate(series):
            if not isinstance(s, dict):
                raise TypeError("series 项需为 dict（至少包含 values）")
            vals = s.get("values", s.get("data"))
            if vals is None:
                raise ValueError(f"series[{i}] 缺少 values")
            typ = str(s.get("type") or s.get("kind") or ("column" if (raw_kind == "combo" and i == 0) else ("line" if raw_kind == "combo" else raw_kind))).lower()
            typ = kind_aliases.get(typ, typ)
            if raw_kind == "doughnut":
                typ = "doughnut"
            elif raw_kind == "pie":
                typ = "pie"
            elif raw_kind != "combo":
                typ = raw_kind
            if typ not in ("column", "bar", "line", "area", "pie", "doughnut"):
                raise ValueError(f"不支持的系列图形类型: {typ!r}")
            axis = str(s.get("axis") or "primary").lower()
            if axis not in ("primary", "secondary"):
                axis = "primary"
            if raw_kind in ("pie", "doughnut"):
                axis = "primary"
            col = s.get("color") or s.get("colour")
            if col:
                color = "#" + normalize_color(col)
            else:
                color = palette[(0 if raw_kind in ("pie", "doughnut") else i) % len(palette)]
            name = s.get("name")
            values_list: list[float | None] = []
            values_ref: Optional[tuple] = None
            helper_col: Optional[int] = None
            if isinstance(vals, str):
                values_ref = self._ref_info(vals)
                for (v, code) in self._range_for_chart(values_ref):
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        values_list.append(float(v))
                    else:
                        values_list.append(None)
                if not name:
                    sh_name, vr1, vc1, vr2, vc2 = values_ref
                    sh_ = wb._sheet_by_name(sh_name)
                    if vr1 > 1:
                        above = sh_.cells.get((vr1 - 2, vc1 - 1))
                        if above is not None and isinstance(above.display_value(), str) and str(above.display_value()).strip():
                            name = str(above.display_value())
            else:
                helper_needed = True
                rawl = list(vals)
                for v in rawl:
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        values_list.append(float(v))
                    else:
                        values_list.append(None)
            sfmt = numfmt(s.get("num_format")) if s.get("num_format") else None
            entries.append({"name": str(name) if name not in (None, "") else f"系列{i + 1}", "type": typ, "axis": axis,
                            "color": color, "values_raw": values_list, "values_ref": values_ref,
                            "helper_col": None, "num_format": sfmt, "raw_list": (not isinstance(vals, str))})
        # 类目显示列表
        ncat = max([len(e["values_raw"]) for e in entries] + ([len(cat_raw_list)] if cat_raw_list is not None else []) + ([0]))
        cat_display: list[str] = []
        if cat_ref is not None:
            for (v, code) in self._range_for_chart(cat_ref):
                if v is None:
                    cat_display.append("")
                elif isinstance(v, str):
                    cat_display.append(v)
                elif isinstance(v, (date, datetime)):
                    cat_display.append(xp.format_display(v, code or "yyyy-mm-dd"))
                else:
                    cat_display.append(xp.format_display(v, code or "General"))
        elif cat_raw_list is not None:
            for v in cat_raw_list:
                if v is None:
                    cat_display.append("")
                elif isinstance(v, str):
                    cat_display.append(v)
                elif isinstance(v, (date, datetime)):
                    cat_display.append(xp.format_display(v, "yyyy-mm-dd"))
                else:
                    cat_display.append(xp.format_display(v, "General"))
        else:
            cat_display = [str(i + 1) for i in range(ncat)]
        if len(cat_display) < ncat:
            cat_display = cat_display + [""] * (ncat - len(cat_display))
        for e in entries:
            if len(e["values_raw"]) < ncat:
                e["values_raw"] = e["values_raw"] + [None] * (ncat - len(e["values_raw"]))
        # 生成辅助数据表（隐藏或可见）
        helper_name: Optional[str] = None
        helper_hidden = str(source_data or "hidden").lower() not in ("visible", "show")
        if raw_kind in ("pie", "doughnut"):
            entries = entries[:1]
        if helper_needed or (cat_raw_list is not None and any(e["raw_list"] for e in entries)):
            used_names = {x.name for x in wb.sheets} | {h["name"] for h in wb._chart_data}
            idx_h = len(wb._chart_data) + 1
            helper_name = f"图表数据{idx_h}"
            while helper_name in used_names:
                helper_name = "_" + helper_name
            helper_series = [e for e in entries if e["raw_list"]]
            helper = {"name": helper_name, "hidden": helper_hidden,
                      "categories": list(cat_display) if cat_raw_list is not None else None,
                      "series": [{"name": e["name"], "values": list(e["values_raw"])} for e in helper_series]}
            wb._chart_data.append(helper)
            next_col = 1
            if helper["categories"] is not None:
                next_col = 1
            for e in helper_series:
                e["helper_col"] = next_col
                next_col += 1
            if cat_raw_list is not None:
                # 类目在 helper 的 A 列
                pass
        # 色板：饼/环按类别着色
        point_colors: list[str] = []
        if raw_kind in ("pie", "doughnut"):
            if colors:
                pc = ["#" + normalize_color(x) for x in colors]
                point_colors = [pc[i % len(pc)] for i in range(max(1, ncat))]
            else:
                point_colors = [palette[i % len(palette)] for i in range(max(1, ncat))]
            for e in entries:
                e["color"] = point_colors[0] if point_colors else e["color"]
        # 坐标轴是否真的存在次坐标
        has_primary = any(e["axis"] == "primary" for e in entries)
        if not has_primary:
            for e in entries:
                e["axis"] = "primary"
        show_pct = show_percentage
        if raw_kind in ("pie", "doughnut") and show_pct is None:
            show_pct = True
        title_c = "#" + normalize_color(title_color) if title_color else "#" + theme.c("ink")
        sub_c = "#" + normalize_color(subtitle_color) if subtitle_color else "#" + mix(theme.c("ink"), theme.c("surface"), 0.42)
        stacked_eff = bool(stacked or percent_stacked) and raw_kind not in ("pie", "doughnut", "line", "combo")
        spec: dict[str, Any] = {
            "kind": raw_kind, "row": r0, "col": c0, "x_offset": int(x_offset), "y_offset": int(y_offset),
            "width_px": int(width_px), "height_px": int(height_px),
            "title": str(title or ""), "subtitle": str(subtitle or ""),
            "categories": cat_display, "series": entries,
            "stacked": bool(stacked), "percent_stacked": bool(percent_stacked),
            "show_values": bool(show_values), "show_percentage": show_pct,
            "show_category": bool(show_category), "show_series_name": bool(show_series_name),
            "num_format": num_fmt, "secondary_num_format": sec_fmt,
            "legend": bool(legend), "legend_position": str(legend_position or "bottom").lower(),
            "grid": bool(grid), "hole_size": int(hole_size), "point_colors": point_colors,
            "title_size": float(title_size), "font_size": float(font_size),
            "title_color": title_c, "subtitle_color": sub_c,
            "title_font": display_font, "font_family": body_font,
            "gap": int(gap), "overlap": overlap, "smooth": bool(smooth), "line_width": float(line_width),
            "marker_size": int(marker_size),
            "data_labels": data_labels, "label_position": label_position,
            "x_axis_title": x_axis_title, "y_axis_title": y_axis_title,
            "helper_name": helper_name, "helper_hidden": helper_hidden,
            "cat_ref": cat_ref, "cat_has_helper": bool(helper_name and cat_raw_list is not None),
            "accent": "#" + normalize_color(accent) if accent else None,
            "border": bool(border), "chart_bg": chart_bg, "plot_bg": plot_bg,
            "object_position": int(object_position),
            "anchor": fx.rc_to_cell(r0 + 1, c0 + 1),
        }
        self.charts.append(spec)
        return {"anchor": spec["anchor"], "row": r0 + 1, "col": c0 + 1, "kind": raw_kind,
                "width_px": int(width_px), "height_px": int(height_px), "title": spec["title"],
                "categories": cat_display,
                "series": [{"name": e["name"], "type": e["type"], "axis": e["axis"], "color": e["color"], "values": e["values_raw"]} for e in entries],
                "helper": helper_name, "helper_hidden": helper_hidden if helper_name else None}

    # ------------------------------------------------------------------ 封面
    def cover(self, title: Optional[str] = None, subtitle: str = "", tag: str = "", meta: Any = None,
              accent: Any = None, contents: Any = None, width_cols: int = 10,
              title_size: Optional[float] = None, **kwargs) -> dict:
        """封面版式：深色主视觉面板 + 大标题 + 副标题 + 元信息 + 强调色条 + 目录卡片。"""
        wb = self._wb
        theme = wb.theme
        title_text = str(title if title is not None else (wb.title or "工作簿"))
        accent_c = normalize_color(accent) if accent else theme.c("accent")
        wc = max(4, int(width_cols))
        for k in range(wc):
            if k not in self.col_widths:
                self.col_widths[k] = 14.0 if wc == 10 else round(140.0 / wc, 1)
        panel_fill = theme.c("dark")
        panel_text = ensure_contrast(theme.c("light"), panel_fill, 7.0)
        panel_muted = ensure_contrast(mix(panel_text, panel_fill, 0.25), panel_fill, 4.5)
        panel_kicker = ensure_contrast(accent_c, panel_fill, 4.5)
        c0 = 0
        row = 0
        base_fill: dict[str, Any] = {"font_name": theme.f("body"), "font_size": 10.0, "font_color": "#" + panel_text,
                                      "bg_color": "#" + panel_fill, "align": "left", "valign": "vcenter", "indent": 2}

        def band_row(value: Any, fmt: dict, height: float) -> None:
            nonlocal row
            self.merge(_range_a1(row, c0, row, c0 + wc - 1))
            self.row_heights[row] = float(height)
            self._put(row, c0, value=value, fmt=fmt)
            row += 1

        band_row(None, dict(base_fill), 20.0)
        band_row((str(tag) if tag else None),
                 {**base_fill, "font_size": 9.5, "bold": True, "font_color": "#" + panel_kicker, "valign": "bottom"}, 22.0)
        band_row(None, dict(base_fill), 8.0)
        lines = title_text.split("\n")
        size0 = float(title_size or (40.0 if len(title_text) <= 16 else 34.0))
        avail_pt = self._width_px(c0, wc) * 0.75 - 34.0
        for ln in lines:
            size_ln = _fit_size(ln, theme.f("display"), True, avail_pt, size0, 24.0, 0.5)
            tfmt = {**base_fill, "font_name": theme.f("display"), "font_size": size_ln, "bold": True,
                    "font_color": "#" + panel_text, "valign": "vcenter"}
            band_row(ln, tfmt, max(48.0, round(size_ln * 1.44 + 8.0)))
        band_row(None, dict(base_fill), 10.0)
        sub_text = str(subtitle or "")
        if sub_text:
            sub_fmt = {**base_fill, "font_size": 12.0, "font_color": "#" + panel_muted}
            for ln in sub_text.split("\n"):
                band_row(ln, sub_fmt, 26.0)
        band_row(None, dict(base_fill), 14.0)
        meta_list: list[str] = []
        if meta:
            if isinstance(meta, dict):
                meta_list = [f"{k}：{v}" for k, v in meta.items() if v]
            elif isinstance(meta, str):
                meta_list = [meta]
            else:
                meta_list = [str(x) for x in meta if x]
        for mline in meta_list:
            band_row(str(mline), {**base_fill, "font_size": 9.5, "font_color": "#" + panel_muted}, 22.0)
        band_row(None, dict(base_fill), 8.0)
        # 强调色条
        self.merge(_range_a1(row, c0, row, c0 + wc - 1))
        self.row_heights[row] = 6.0
        self._put(row, c0, value=None, fmt={"bg_color": "#" + accent_c, "font_name": theme.f("body"), "font_size": 8.0,
                                            "font_color": "#" + accent_c})
        row += 1
        band_row(None, {"bg_color": "#" + theme.c("bg"), "font_name": theme.f("body"), "font_size": 8.0}, 14.0)
        # 目录
        items: list[tuple[str, str]] = []
        if contents is None:
            for sh in wb.sheets:
                if sh is self or sh.hidden:
                    continue
                sub = getattr(sh, "_subtitle", "") or ""
                items.append((sh.name, sub))
        else:
            for it in contents:
                if isinstance(it, dict):
                    items.append((str(it.get("title") or it.get("name") or ""), str(it.get("subtitle") or it.get("desc") or "")))
                elif isinstance(it, (tuple, list)):
                    items.append((str(it[0]), str(it[1]) if len(it) > 1 else ""))
                else:
                    items.append((str(it), ""))
        if items:
            self.merge(_range_a1(row, c0, row, c0 + wc - 1))
            self.row_heights[row] = 24.0
            self._put(row, c0, value="本册内容  /  CONTENTS",
                      fmt={"font_name": theme.f("body"), "font_size": 9.0, "bold": True,
                           "font_color": "#" + ensure_contrast(accent_c, theme.c("bg"), 4.5),
                           "bg_color": "#" + theme.c("bg"), "align": "left", "valign": "vcenter", "indent": 2})
            row += 1
            for idx_i, (nm, sub) in enumerate(items):
                txt = f"{idx_i + 1:02d}    {nm}" + (f"   ·   {sub}" if sub else "")
                self.merge(_range_a1(row, c0, row + 1, c0 + wc - 1))
                fmt = {"font_name": theme.f("body"), "font_size": 10.5, "font_color": "#" + theme.c("ink"),
                       "bg_color": "#" + theme.c("surface"), "align": "left", "valign": "vcenter", "indent": 2,
                       "bottom": 1, "bottom_color": "#" + theme.c("line"), "left": 1, "left_color": "#" + theme.c("line"),
                       "right": 1, "right_color": "#" + theme.c("line")}
                self.row_heights[row] = 19.0
                self.row_heights[row + 1] = 19.0
                self._put(row, c0, value=txt, fmt=fmt)
                row += 2
        self._title = title_text
        self._subtitle = str(subtitle or "")
        self._tag = str(tag or "")
    def used_bounds(self) -> tuple[int, int]:
        """返回已使用内容（含图表/图片近似占位）的 (max_row, max_col)，0-based；空表返回 (-1, -1)。"""
        max_r = -1
        max_c = -1
        for (r, c) in self.cells.keys():
            if r > max_r:
                max_r = r
            if c > max_c:
                max_c = c
        for m in self.merges:
            max_r = max(max_r, m["r2"])
            max_c = max(max_c, m["c2"])
        for r in self.row_heights.keys():
            if r > max_r:
                max_r = r
        if max_r < 0 and max_c < 0:
            return -1, -1
        for ch in self.charts:
            r0 = int(ch.get("row") or 0)
            c0 = int(ch.get("col") or 0)
            hpx = float(ch.get("height_px") or 280.0)
            wpx = float(ch.get("width_px") or 480.0)
            y = 0.0
            rr = r0
            while y < hpx and rr < fx.MAX_ROW:
                y += float(self.row_heights.get(rr, self.default_row_height)) * 96.0 / 72.0
                rr += 1
            x = 0.0
            cc = c0
            while x < wpx and cc < fx.MAX_COL:
                x += _col_px(self.col_widths.get(cc, self.default_col_width))
                cc += 1
            max_r = max(max_r, (rr - 1) if hpx > 0 else r0)
            max_c = max(max_c, (cc - 1) if wpx > 0 else c0)
        for im in self.images:
            r0 = int(im.get("row") or 0)
            c0 = int(im.get("col") or 0)
            try:
                from PIL import Image as _I
                with _I.open(im["path"]) as pim:
                    wpx = pim.width * float(im.get("x_scale") or 1.0)
                    hpx = pim.height * float(im.get("y_scale") or 1.0)
            except Exception:
                wpx, hpx = 200.0, 120.0
            y = 0.0
            rr = r0
            while y < hpx and rr < fx.MAX_ROW:
                y += float(self.row_heights.get(rr, self.default_row_height)) * 96.0 / 72.0
                rr += 1
            x = 0.0
            cc = c0
            while x < wpx and cc < fx.MAX_COL:
                x += _col_px(self.col_widths.get(cc, self.default_col_width))
                cc += 1
            max_r = max(max_r, rr - 1)
            max_c = max(max_c, cc - 1)
        return int(max_r), int(max_c)

# ===========================================================================
# Workbook
# ===========================================================================
_FMT_KEYS = {
    "font_name", "font_size", "font_color", "bold", "italic", "underline", "font_strikeout", "bg_color",
    "pattern", "border", "border_color", "top", "bottom", "left", "right", "top_color", "bottom_color",
    "left_color", "right_color", "align", "valign", "text_wrap", "indent", "num_format", "shrink",
    "rotation", "font_outline", "font_shadow",
}

_COLOR_FMT_KEYS = ("font_color", "bg_color", "border_color", "top_color", "bottom_color", "left_color", "right_color")


class Workbook:
    """Guncat Office Studio v4 的 Excel 工作簿。"""

    def __init__(self, title: str = "", theme: Any = "editorial-ivory", author: str = "", meta: Optional[dict] = None,
                 aigc: Optional[bool] = None, name: Optional[str] = None, default_col_width: float = 10.0,
                 default_row_height: float = 18.0, layout_cols: int = 10, company: Optional[str] = None,
                 subject: Optional[str] = None, keywords: Optional[str] = None, **kwargs):
        self.theme = get_theme(theme)
        self.title = str(title or "")
        self.author = str(author or "")
        self.meta = dict(meta or {})
        # None = 跟随应用设置「AI生成标识」(默认关闭); 总开关关闭时即使显式传 True 也不写标识。
        self.aigc = resolve_aigc(aigc)
        self.name = str(name) if name else None
        self.default_col_width = float(default_col_width)
        self.default_row_height = float(default_row_height)
        self.layout_cols = int(layout_cols)
        self.company = company or self.meta.get("company") or ""
        self.subject = subject or self.meta.get("subject") or self.title
        self.keywords = keywords or self.meta.get("keywords") or ""
        self.sheets: list[Sheet] = []
        self._warnings: list[str] = []
        self._chart_data: list[dict] = []
        self._qa_report: Optional[dict] = None
        self._built_path: Optional[str] = None
        self._produce_id: Optional[str] = None
        self._eval_memo: dict[tuple, Any] = {}
        self._eval_stack: list[tuple] = []
        self._eval_warnings: list[str] = []
        self._last_eval_error: Optional[str] = None
        self.presets: dict[str, dict] = self._build_presets()

    # ------------------------------------------------------------------ 主题预设
    def _build_presets(self) -> dict[str, dict]:
        t = self.theme
        p = t.palette
        body = t.f("body")
        display = t.f("display")

        def hc(k: str) -> str:
            return "#" + p[k]

        light_theme = luminance(p["bg"]) > 0.45
        band_fill = p["dark"] if light_theme else p["surface2"]
        band_text = ensure_contrast(p["light"] if light_theme else p["ink"], band_fill, 7.0)
        band_kicker = ensure_contrast(p["accent"], band_fill, 4.5)
        band_muted = ensure_contrast(mix(band_text, band_fill, 0.28), band_fill, 4.5)
        header_fill = p["ink"] if light_theme else p["surface2"]
        header_color = ensure_contrast(p["light"] if light_theme else p["ink"], header_fill, 7.0)
        total_bg = mix(p["surface"], p["accent"], 0.10 if light_theme else 0.14)
        zebra_bg = mix(p["surface"], p["surface2"], 0.55)
        hairline = mix(p["line"], p["surface"], 0.35)
        base = {"font_name": body, "font_size": 10.0, "font_color": hc("ink"), "valign": "vcenter"}
        ok_bg = mix(p["surface"], p["positive"], 0.10)
        fail_bg = mix(p["surface"], p["negative"], 0.10)
        pend_bg = mix(p["surface"], p["warning"], 0.12)
        # 财务建模约定色：浅色主题蓝字 #1F4E9E；深色主题自动提亮保证可读
        fin_input_color = "#1F4E9E" if light_theme else ensure_contrast("#8CC2FF", p["surface"], 4.5)
        fin_link_color = "#1E6B52" if light_theme else ensure_contrast(p["positive"], p["surface"], 4.5)
        fin_input_line = "#DCE0E6" if light_theme else "#" + mix(p["line"], p["surface"], 0.45)
        presets: dict[str, dict] = {
            "body": dict(base),
            "label": {**base, "font_size": 9.5, "font_color": hc("muted"), "bg_color": hc("bg")},
            "note": {**base, "font_size": 9.0, "font_color": hc("muted"), "bg_color": hc("bg"),
                     "align": "left", "valign": "top", "text_wrap": True},
            "source": {**base, "font_size": 8.5, "font_color": hc("muted"), "bg_color": hc("bg"),
                       "align": "left", "valign": "top", "text_wrap": True},
            "title_tag": {"font_name": body, "font_size": 9.0, "bold": True, "font_color": "#" + band_kicker,
                          "bg_color": "#" + band_fill, "align": "left", "valign": "bottom", "indent": 1},
            "title": {"font_name": display, "font_size": 24.0, "bold": True, "font_color": "#" + band_text,
                      "bg_color": "#" + band_fill, "align": "left", "valign": "vcenter", "indent": 1},
            "title_sub": {"font_name": body, "font_size": 10.5, "font_color": "#" + band_muted,
                          "bg_color": "#" + band_fill, "align": "left", "valign": "top", "indent": 1},
            "section": {"font_name": display, "font_size": 12.5, "bold": True, "font_color": hc("ink"),
                        "bg_color": hc("bg"), "align": "left", "valign": "vcenter", "indent": 1,
                        "left": 5, "left_color": hc("accent"), "bottom": 1, "bottom_color": hc("line")},
            "table_header": {"font_name": body, "font_size": 10.0, "bold": True, "font_color": "#" + header_color,
                             "bg_color": "#" + header_fill, "align": "left", "valign": "vcenter", "indent": 1,
                             "bottom": 2, "bottom_color": hc("accent")},
            "table_cell": {**base, "bg_color": hc("surface"), "align": "left", "indent": 1,
                           "bottom": 1, "bottom_color": "#" + hairline},
            "table_total": {"font_name": body, "font_size": 10.0, "bold": True, "font_color": hc("ink"),
                            "bg_color": "#" + total_bg, "align": "left", "valign": "vcenter", "indent": 1,
                            "top": 2, "top_color": hc("accent"), "bottom": 1, "bottom_color": hc("accent")},
            "table_subtotal": {"font_name": body, "font_size": 10.0, "bold": True, "font_color": hc("ink"),
                               "bg_color": "#" + zebra_bg, "align": "left", "valign": "vcenter", "indent": 1,
                               "top": 1, "top_color": hc("line"), "bottom": 1, "bottom_color": hc("line")},
            "fin_input": {**base, "font_color": fin_input_color, "bg_color": hc("surface"), "align": "right",
                          "indent": 1, "bottom": 1, "bottom_color": fin_input_line},
            "fin_key": {"font_name": body, "font_size": 10.0, "bold": True, "font_color": "#173F8A",
                        "bg_color": "#FFF1B5", "align": "right", "valign": "vcenter", "indent": 1,
                        "top": 1, "top_color": "#E4CB72", "bottom": 1, "bottom_color": "#E4CB72",
                        "left": 1, "left_color": "#E4CB72", "right": 1, "right_color": "#E4CB72"},
            "fin_formula": {**base, "font_color": hc("ink"), "bg_color": hc("surface"), "align": "right",
                            "indent": 1, "bottom": 1, "bottom_color": "#" + hairline},
            "fin_link": {**base, "font_color": fin_link_color, "bg_color": hc("surface"), "align": "right",
                         "indent": 1, "bottom": 1, "bottom_color": "#" + hairline},
            "fin_label": {**base, "bg_color": hc("surface"), "align": "left", "indent": 1,
                          "bottom": 1, "bottom_color": "#" + hairline},
            "check_label": {**base, "bg_color": hc("surface"), "align": "left", "indent": 1,
                            "bottom": 1, "bottom_color": "#" + hairline},
            "check_ok": {"font_name": body, "font_size": 10.0, "bold": True,
                         "font_color": "#" + ensure_contrast(p["positive"], ok_bg, 4.5), "bg_color": "#" + ok_bg,
                         "align": "center", "valign": "vcenter", "bottom": 1, "bottom_color": "#" + hairline},
            "check_fail": {"font_name": body, "font_size": 10.0, "bold": True,
                           "font_color": "#" + ensure_contrast(p["negative"], fail_bg, 4.5), "bg_color": "#" + fail_bg,
                           "align": "center", "valign": "vcenter", "bottom": 1, "bottom_color": "#" + hairline},
            "check_pending": {"font_name": body, "font_size": 10.0, "bold": True,
                              "font_color": "#" + ensure_contrast(p["warning"], pend_bg, 4.5), "bg_color": "#" + pend_bg,
                              "align": "center", "valign": "vcenter", "bottom": 1, "bottom_color": "#" + hairline},
        }
        return presets

    # ------------------------------------------------------------------ 工作表
    def sheet(self, name: str, tab_color: Any = None, gridlines: bool = False, zoom: int = 100,
              right_to_left: bool = False, hidden: bool = False) -> Sheet:
        """新建并返回一个工作表。sheet 名需合法（<=31 字符、不含 []:*?/\、不以单引号开头/结尾）且不重复。"""
        nm = str(name)
        if not nm or len(nm) > 31:
            raise ValueError("工作表名长度需在 1–31 个字符之间")
        if re.search(r"[\[\]:*?/\\]", nm) or nm.startswith("'") or nm.endswith("'"):
            raise ValueError(f"工作表名含非法字符或以单引号开头/结尾: {nm!r}")
        existing = {s.name.lower() for s in self.sheets} | {h["name"].lower() for h in self._chart_data}
        if nm.lower() in existing:
            raise ValueError(f"工作表名重复: {nm!r}")
        if tab_color is None:
            pal = [self.theme.c("accent"), self.theme.c("accent2"), self.theme.c("accent3"),
                   self.theme.c("positive"), self.theme.c("warning")]
            tab_color = pal[len(self.sheets) % len(pal)]
        sh = Sheet(self, nm, tab_color=tab_color, gridlines=gridlines, zoom=zoom,
                   right_to_left=right_to_left, hidden=hidden)
        self.sheets.append(sh)
        return sh

    @property
    def sheets_by_name(self) -> dict[str, Sheet]:
        return {s.name: s for s in self.sheets}

    def _sheet_by_name(self, name: str) -> Optional[Sheet]:
        for s in self.sheets:
            if s.name == name:
                return s
        low = str(name).lower()
        for s in self.sheets:
            if s.name.lower() == low:
                return s
        return None

    # ------------------------------------------------------------------ 格式解析
    def resolve_format(self, fmt: Any = None, overrides: Optional[dict] = None) -> dict:
        """把格式预设名 / 数字格式别名 / dict 解析成 XlsxWriter 格式字典（并过滤非法键）。"""
        if fmt is None:
            base = dict(self.presets["body"])
        elif isinstance(fmt, str):
            if fmt in self.presets:
                base = dict(self.presets[fmt])
            else:
                base = dict(self.presets["body"])
                base["num_format"] = numfmt(fmt)
        elif isinstance(fmt, dict):
            base = dict(self.presets["body"])
            base.update(fmt)
        else:
            raise TypeError(f"无效的格式: {fmt!r}")
        if overrides:
            base.update({k: v for k, v in overrides.items() if v is not None})
        out: dict[str, Any] = {}
        for k, v in base.items():
            if k not in _FMT_KEYS or v is None:
                continue
            if k in _COLOR_FMT_KEYS:
                v = "#" + normalize_color(v)
            elif k == "num_format":
                v = numfmt(v)
            elif k in ("top", "bottom", "left", "right", "border", "indent"):
                v = int(v)
            elif k == "font_size":
                v = float(v)
            elif k in ("bold", "italic", "underline", "text_wrap", "font_strikeout", "shrink"):
                v = bool(v)
            out[k] = v
        # XlsxWriter/Excel 的 indent 只对 left/right/distributed 生效：center 若带 indent 会被写成 left+indent，
        # 导致“居中”失效。这里对居中类对齐移除 indent，保证居中对齐按预期落盘。
        if str(out.get("align") or "").lower() in ("center", "centre", "fill", "justify", "center_across"):
            out.pop("indent", None)
        return out

    def format_names(self) -> list[str]:
        """可用的格式预设名列表。"""
        return sorted(self.presets.keys())

    # ------------------------------------------------------------------ 公式求值器（缓存自动填充 / 校验）
    def _max_used_row(self) -> int:
        m = 1
        for sh in self.sheets:
            for (r, c) in sh.cells.keys():
                if r + 1 > m:
                    m = r + 1
        return m

    def _eval_ctx(self, current_sheet: str) -> fx.EvalContext:
        return fx.EvalContext(self._provider, current_sheet=current_sheet, max_row_hint=max(1, self._max_used_row()),
                              max_range_cells=250000, get_formula=self._cell_formula)

    def _cell_formula(self, sheet_name: str, row: int, col: int) -> Optional[str]:
        sh = self._sheet_by_name(sheet_name)
        if sh is None:
            return None
        cell = sh.cells.get((row - 1, col - 1))
        return cell.formula if cell is not None else None

    def _provider(self, sheet_name: str, row: int, col: int) -> Any:
        sh = self._sheet_by_name(sheet_name)
        if sh is None:
            raise fx.FormulaError("#REF!", f"引用的工作表不存在: {sheet_name}")
        cell = sh.cells.get((row - 1, col - 1))
        if cell is None:
            return None
        if not cell.formula:
            return cell.value
        key = (sh.name, row - 1, col - 1)
        if key in self._eval_memo:
            return self._eval_memo[key]
        if key in self._eval_stack:
            path = [f"{k[0]}!{fx.rc_to_cell(k[1] + 1, k[2] + 1)}" for k in self._eval_stack[self._eval_stack.index(key):]]
            raise fx.CircularReferenceError(path + [f"{sh.name}!{fx.rc_to_cell(row, col)}"])
        self._eval_stack.append(key)
        try:
            try:
                val = fx.evaluate(cell.formula, self._eval_ctx(sh.name))
            except fx.UnsupportedFormula:
                if cell.cached is not None:
                    return cell.cached
                raise
            except fx.FormulaError:
                if cell.has_user_value and cell.cached is not None:
                    return cell.cached
                raise
            self._eval_memo[key] = val
            return val
        finally:
            self._eval_stack.pop()

    def _compute_cell_value(self, sheet_name: str, r0: int, c0: int) -> Any:
        """尝试用本地求值器计算某公式单元格的值（失败返回 None，不写回缓存）。"""
        self._eval_memo = {}
        self._eval_stack = []
        sh = self._sheet_by_name(sheet_name)
        if sh is None:
            return None
        cell = sh.cells.get((r0, c0))
        if cell is None:
            return None
        if not cell.formula:
            return cell.value
        try:
            return fx.evaluate(cell.formula, self._eval_ctx(sh.name))
        except (fx.FormulaError, fx.UnsupportedFormula, fx.FormulaSyntaxError, fx.CircularReferenceError):
            return None

    def _prepare(self) -> None:
        """构建前处理：解析公式缓存（未提供 value 的公式尝试自动求值）。"""
        self._eval_warnings = []
        self._eval_memo = {}
        self._eval_stack = []
        for sh in self.sheets:
            for (r0, c0) in sorted(sh.cells.keys()):
                cell = sh.cells[(r0, c0)]
                if not cell.formula:
                    continue
                coord = f"{sh.name}!{fx.rc_to_cell(r0 + 1, c0 + 1)}"
                if cell.has_user_value:
                    continue
                try:
                    val = fx.evaluate(cell.formula, self._eval_ctx(sh.name))
                    if isinstance(val, float) and not math.isfinite(val):
                        raise fx.FormulaError("#NUM!", "非有限数")
                    cell.cached = val
                except fx.FormulaSyntaxError as exc:
                    cell.cached = None
                    msg = f"公式语法错误 {coord}：{exc}（{cell.formula}），缓存留空"
                    self._eval_warnings.append(msg)
                except fx.CircularReferenceError as exc:
                    cell.cached = None
                    msg = f"循环引用 {coord}：{exc}，缓存留空"
                    self._eval_warnings.append(msg)
                except fx.UnsupportedFormula as exc:
                    cell.cached = None
                    msg = f"公式未由本地求值器验证 {coord}：{exc}；缓存留空，留待 Excel 重算"
                    self._eval_warnings.append(msg)
                except fx.FormulaError as exc:
                    cell.cached = None
                    msg = f"公式本地求值失败 {coord}：{exc.code}（{cell.formula}）；缓存留空，请检查公式或显式传 value"
                    self._eval_warnings.append(msg)
                except Exception as exc:  # pragma: no cover - 防御
                    cell.cached = None
                    msg = f"公式自动求值异常 {coord}：{type(exc).__name__}: {exc}；缓存留空"
                    self._eval_warnings.append(msg)

    # ------------------------------------------------------------------ XlsxWriter 写入
    def _xf(self, xl_wb: Any, fmt: dict) -> Any:
        cache = getattr(self, "_fmt_cache_map", None)
        if cache is None:
            cache = {}
            self._fmt_cache_map = cache
        key = tuple(sorted(fmt.items()))
        if key not in cache:
            cache[key] = xl_wb.add_format(dict(fmt))
        return cache[key]

    _PAPER_IDS = {"A4": 9, "A3": 8, "A5": 11, "LETTER": 1, "LEGAL": 5, "TABLOID": 3, "B4": 12, "B5": 13}

    def _write_xlsx(self, path: Path) -> None:
        """把 IR 序列化成 xlsx（XlsxWriter），随后修补公式空缓存与图表标题副标题，并写入 AIGC 标识。"""
        import xlsxwriter
        xl_wb = xlsxwriter.Workbook(str(path), {"strings_to_numbers": False, "strings_to_formulas": False,
                                                "strings_to_urls": False, "nan_inf_values": "raise",
                                                "default_date_format": "yyyy-mm-dd", "in_memory": False})
        self._fmt_cache_map = {}
        self._xl_warnings: list[str] = []
        try:
            props: dict[str, Any] = {"title": self.title or "Guncat Workbook", "subject": self.subject,
                                     "author": self.author or "Guncat Work", "company": self.company or "Guncat Work",
                                     "keywords": self.keywords, "comments": "由 Guncat Office Studio v4 xlsx 引擎生成"}
            xl_wb.set_properties(props)
            xl_ws: dict[str, Any] = {}
            for sh in self.sheets:
                xl_ws[sh.name] = xl_wb.add_worksheet(sh.name)
            # 图表辅助数据表（追加在可见表之后；默认隐藏）
            helper_fmt_h = self._xf(xl_wb, {"font_name": self.theme.f("body"), "font_size": 9.0, "bold": True,
                                            "font_color": "#" + self.theme.c("light"), "bg_color": "#" + self.theme.c("accent")})
            helper_fmt_t = self._xf(xl_wb, {"font_name": self.theme.f("body"), "font_size": 9.0, "font_color": "#" + self.theme.c("ink")})
            helper_fmt_n = self._xf(xl_wb, {"font_name": self.theme.f("body"), "font_size": 9.0, "font_color": "#" + self.theme.c("ink")})
            for h in self._chart_data:
                hw = xl_wb.add_worksheet(h["name"])
                if h.get("hidden"):
                    hw.hide()
                if self.aigc:
                    # 隐藏的图表辅助表也有 worksheet XML；合规扫描要求每张表都带 AI生成 页脚
                    hw.set_footer("&L " + AIGC_LABEL)
                hw.write_string(0, 0, "类别", helper_fmt_h)
                cats = h.get("categories")
                if cats is not None:
                    for i, cat in enumerate(cats):
                        if cat is None or cat == "":
                            continue
                        hw.write_string(1 + i, 0, str(cat), helper_fmt_t)
                for j, ser in enumerate(h.get("series") or []):
                    hw.write_string(0, 1 + j, str(ser.get("name") or f"系列{j + 1}"), helper_fmt_h)
                    for i, v in enumerate(ser.get("values") or []):
                        if isinstance(v, bool):
                            hw.write_boolean(1 + i, 1 + j, v, helper_fmt_n)
                        elif isinstance(v, (int, float)):
                            if math.isfinite(float(v)):
                                hw.write_number(1 + i, 1 + j, v, helper_fmt_n)
                        elif isinstance(v, (date, datetime)):
                            hw.write_datetime(1 + i, 1 + j, v, helper_fmt_n)
                hw.set_column(0, max(0, 1 + len(h.get("series") or [])), 14.0)
            with warnings.catch_warnings(record=True) as wrec:
                warnings.simplefilter("always")
                for sh in self.sheets:
                    self._write_sheet_to_xl(xl_wb, sh, xl_ws[sh.name])
                xl_wb.close()
            for w in wrec:
                msg = str(w.message)
                self._xl_warnings.append(msg)
                if msg and ("ignoring" in msg.lower() or "unknown" in msg.lower() or "unsupported" in msg.lower() or "must" in msg.lower() or "invalid" in msg.lower()):
                    self._warnings.append("[XlsxWriter] " + msg)
        except Exception:
            try:
                xl_wb.close()
            except Exception:
                pass
            raise
        # 修补：空缓存 <v></v> 去掉；图表标题拆分主/副标题并左对齐
        chart_specs: list[dict] = []
        for sh in self.sheets:
            chart_specs.extend(sh.charts)
        self._patch_xlsx(path, chart_specs)
        if self.aigc:
            self._produce_id = stamp_ooxml(str(path), getattr(self, "_produce_id", None))

    def _write_sheet_to_xl(self, xl_wb: Any, sh: Sheet, ws: Any) -> None:
        theme = self.theme
        # 视图/标签
        if sh.tab_color:
            ws.set_tab_color("#" + sh.tab_color)
        ws.hide_gridlines(0 if sh.gridlines else 2)
        if sh.zoom and int(sh.zoom) != 100:
            ws.set_zoom(int(sh.zoom))
        if sh.right_to_left:
            ws.right_to_left()
        if sh.hidden:
            ws.hide()
        max_r, max_c = sh.used_bounds()
        max_r = max(0, max_r)
        max_c = max(0, max_c)
        ws.set_default_row(float(sh.default_row_height))
        max_col_set = max(max_c, max(sh.col_widths.keys()) if sh.col_widths else 0)
        for c_ in range(0, max_col_set + 1):
            w_ = float(sh.col_widths.get(c_, sh.default_col_width))
            ws.set_column(c_, c_, w_)
        for r_, h_ in sorted(sh.row_heights.items()):
            if r_ >= 0:
                ws.set_row(r_, float(h_))
        # 合并区域映射
        covered: set[tuple[int, int]] = set()
        merge_map: dict[tuple[int, int], dict] = {}
        for m in sh.merges:
            merge_map[(m["r1"], m["c1"])] = m
            for rr in range(m["r1"], m["r2"] + 1):
                for cc in range(m["c1"], m["c2"] + 1):
                    if (rr, cc) != (m["r1"], m["c1"]):
                        covered.add((rr, cc))
        # 1) 合并（先写，保证覆盖范围内格式/底色铺满）
        for m in sh.merges:
            top = sh.cells.get((m["r1"], m["c1"]))
            fmt = m.get("format") or (top.fmt if top is not None and top.fmt else self.presets["body"])
            ws.merge_range(m["r1"], m["c1"], m["r2"], m["c2"], "", self._xf(xl_wb, fmt))
        # 2) 纸面底色：将 used range 内空白单元格填成主题背景色（形成设计稿的整页底色）
        paper_fmt = self.resolve_format(None, {"bg_color": "#" + theme.c("bg")})
        pf = self._xf(xl_wb, paper_fmt)
        area = (max_r + 1) * (max_c + 1)
        paper_filled = 0
        if area <= 24000:
            for rr in range(0, max_r + 1):
                for cc in range(0, max_c + 1):
                    if (rr, cc) in covered or (rr, cc) in sh.cells:
                        continue
                    ws.write_blank(rr, cc, None, pf)
                    paper_filled += 1
        else:
            self._warnings.append(f"[{sh.name}] 表格区域较大（{area} 单元格），未铺设整页底色，仅保留单元格自身填充")
        # 3) 单元格
        for (r0, c0) in sorted(sh.cells.keys()):
            if (r0, c0) in covered:
                continue
            cell = sh.cells[(r0, c0)]
            value_fmt = dict(cell.fmt or self.presets["body"])
            if isinstance(cell.value, (datetime, date, dtime)) and cell.formula is None and not value_fmt.get("num_format"):
                value_fmt["num_format"] = "yyyy-mm-dd hh:mm" if isinstance(cell.value, datetime) else ("HH:MM" if isinstance(cell.value, dtime) else "yyyy-mm-dd")
            f = self._xf(xl_wb, value_fmt)
            if cell.formula:
                cached = cell.cached
                if cached is not None and isinstance(cached, float) and not math.isfinite(cached):
                    cached = None
                ws.write_formula(r0, c0, cell.formula, f, cached if cached is not None else "")
            else:
                v = cell.value
                if v is None:
                    ws.write_blank(r0, c0, None, f)
                elif isinstance(v, bool):
                    ws.write_boolean(r0, c0, v, f)
                elif isinstance(v, (int, float)):
                    if not math.isfinite(float(v)):
                        raise ValueError(f"单元格 {fx.rc_to_cell(r0 + 1, c0 + 1)} 的数值不是有限数: {v!r}")
                    ws.write_number(r0, c0, v, f)
                elif isinstance(v, (datetime, date, dtime)):
                    ws.write_datetime(r0, c0, v, f)
                elif isinstance(v, str):
                    ws.write_string(r0, c0, v, f)
                else:
                    raise TypeError(f"无法写入单元格 {fx.rc_to_cell(r0 + 1, c0 + 1)} 的值类型: {type(v).__name__}")
        # 4) 批注
        for (r0, c0) in sorted(sh.cells.keys()):
            cell = sh.cells[(r0, c0)]
            if not cell.comment:
                continue
            if (r0, c0) in covered:
                continue
            raw_opts = dict(cell.comment_opts or {})
            copts: dict[str, Any] = {"author": str(raw_opts.get("author") or self.author or "Guncat Office"),
                                     "width": int(raw_opts.get("width") or 260), "height": int(raw_opts.get("height") or 104),
                                     "visible": bool(raw_opts.get("visible", False))}
            for kk in ("x_scale", "y_scale"):
                if kk in raw_opts:
                    copts[kk] = raw_opts[kk]
            ws.write_comment(r0, c0, str(cell.comment), copts)
        # 5) 条件格式
        for rule in sh.conditionals:
            xl = dict(rule.get("xl") or {})
            dxf = xl.get("format")
            if isinstance(dxf, dict):
                xl["format"] = self._xf(xl_wb, dxf)
            res = ws.conditional_format(rule["range"], xl)
            if res not in (0, None):
                self._warnings.append(f"[{sh.name}] conditional_format({rule['range']}, {rule.get('kind')}) 返回 {res}")
        # 6) 数据验证
        for rule in sh.validations:
            xl = {k: v for k, v in (rule.get("xl") or {}).items() if not str(k).startswith("_")}
            res = ws.data_validation(rule["range"], xl)
            if res not in (0, None):
                self._warnings.append(f"[{sh.name}] data_validation({rule['range']}) 返回 {res}")
        # 7) 自动筛选 / 冻结
        if sh.autofilter_range:
            rng = sh.autofilter_range
            if ":" in rng:
                r1, c1, r2, c2 = _parse_a1_range(rng)
                ws.autofilter(r1, c1, r2, c2)
            else:
                ws.autofilter(rng)
        if sh.freeze_cell:
            fr, fc = fx.cell_to_rc(sh.freeze_cell)
            if fr > 1 or fc > 1:
                ws.freeze_panes(fr - 1, fc - 1)
        # 8) 图片
        for im in sh.images:
            opts = {"x_offset": int(im.get("x_offset") or 0), "y_offset": int(im.get("y_offset") or 0),
                    "x_scale": float(im.get("x_scale") or 1.0), "y_scale": float(im.get("y_scale") or 1.0),
                    "object_position": int(im.get("object_position") or 2),
                    "description": str(im.get("description") or ""), "decorative": bool(im.get("decorative"))}
            ws.insert_image(int(im.get("row") or 0), int(im.get("col") or 0), str(im["path"]), opts)
        # 9) 图表
        for spec in sh.charts:
            self._write_chart_to_xl(xl_wb, ws, spec)
        # 10) 打印设置
        cfg = sh._print_cfg
        if str(cfg.get("orientation") or "landscape").lower() == "portrait":
            ws.set_portrait()
        else:
            ws.set_landscape()
        paper = cfg.get("paper") or "A4"
        if isinstance(paper, str):
            pid = self._PAPER_IDS.get(paper.upper(), 9)
        else:
            pid = int(paper)
        ws.set_paper(pid)
        fw = int(cfg.get("fit_width") or 0)
        fh = int(cfg.get("fit_height") or 0)
        if fw or fh:
            ws.fit_to_pages(fw, fh)
        elif cfg.get("scale"):
            ws.set_print_scale(int(cfg["scale"]))
        mg = cfg.get("margins") or {}
        ws.set_margins(left=float(mg.get("left", 0.4)), right=float(mg.get("right", 0.4)),
                       top=float(mg.get("top", 0.55)), bottom=float(mg.get("bottom", 0.6)))
        header = cfg.get("header")
        if header:
            ws.set_header(str(header), margin=float(mg.get("header", 0.25)))
        footer = sh._effective_footer()
        if footer:
            ws.set_footer(footer, margin=float(mg.get("footer", 0.25)))
        if cfg.get("center_horizontally", True):
            ws.center_horizontally()
        if cfg.get("black_and_white"):
            ws.print_black_and_white()
        # 打印区域
        if cfg.get("print_area"):
            ws.print_area(str(cfg["print_area"]))
        else:
            ws.print_area(0, 0, max_r, max_c)
        # 重复行/列
        def _rep(spec_: Any) -> Optional[tuple[int, int]]:
            if spec_ is None:
                return None
            if isinstance(spec_, int):
                return spec_, spec_
            if isinstance(spec_, str) and ":" in spec_:
                a, b = spec_.split(":", 1)
                return int(a), int(b)
            if isinstance(spec_, (tuple, list)) and len(spec_) == 2:
                return int(spec_[0]), int(spec_[1])
            return None
        rr_ = _rep(cfg.get("repeat_rows"))
        if rr_:
            ws.repeat_rows(max(0, rr_[0] - 1), max(0, rr_[1] - 1))
        rc_ = _rep(cfg.get("repeat_cols"))
        if rc_:
            ws.repeat_columns(max(0, rc_[0] - 1), max(0, rc_[1] - 1))

    def _build_xl_chart(self, xl_wb: Any, spec: dict, group: dict, is_primary: bool) -> Any:
        theme = self.theme
        xtype = group["type"]
        axis = group["axis"]
        entries = group["entries"]
        secondary = bool(axis == "secondary" and not is_primary)
        stacked = bool(spec.get("stacked"))
        pct = bool(spec.get("percent_stacked"))
        stacked_eff = (stacked or pct) and xtype in ("column", "bar", "area")
        opt: dict[str, Any] = {"type": xtype}
        if stacked_eff:
            opt["subtype"] = "percent_stacked" if pct else "stacked"
        chart = xl_wb.add_chart(opt)
        if chart is None:
            raise RuntimeError(f"XlsxWriter 无法创建图表类型 {xtype!r}")
        surface = "#" + theme.c("surface")
        ink = "#" + theme.c("ink")
        muted = "#" + theme.c("muted")
        body_font = spec.get("font_family") or theme.f("body")
        title_font = spec.get("title_font") or theme.f("display")
        helper_name = spec.get("helper_name")

        def _range_xl(info: tuple) -> list:
            sh_, r1_, c1_, r2_, c2_ = info
            return [sh_, r1_ - 1, c1_ - 1, r2_ - 1, c2_ - 1]

        if spec.get("cat_ref"):
            cat_xl: Any = _range_xl(spec["cat_ref"])
        elif helper_name:
            n_ = max(1, len(spec.get("categories") or []))
            cat_xl = [helper_name, 1, 0, n_, 0]
        else:
            cat_xl = None
        for e in entries:
            if e.get("helper_col") is not None:
                n_ = max(1, len(e.get("values_raw") or []))
                val_xl: Any = [helper_name, 1, int(e["helper_col"]), n_, int(e["helper_col"])]
            elif e.get("values_ref"):
                val_xl = _range_xl(e["values_ref"])
            else:
                continue
            ser: dict[str, Any] = {"name": e["name"], "values": val_xl}
            if cat_xl is not None:
                ser["categories"] = cat_xl
            color = e["color"]
            if secondary:
                ser["y2_axis"] = True
            if xtype in ("pie", "doughnut"):
                pcs = spec.get("point_colors") or [color]
                npts = max(1, len(spec.get("categories") or []))
                pts = []
                for k_ in range(npts):
                    pts.append({"fill": {"color": pcs[k_ % len(pcs)]}, "border": {"color": surface, "width": 1.5}})
                ser["points"] = pts
            elif xtype in ("column", "bar"):
                ser["fill"] = {"color": color}
                ser["border"] = {"none": True}
                ser["gap"] = int(spec.get("gap") or 60)
                if stacked_eff:
                    ser["overlap"] = 100
                elif spec.get("overlap") is not None:
                    ser["overlap"] = int(spec["overlap"])
            elif xtype == "line":
                ser["line"] = {"color": color, "width": float(spec.get("line_width") or 2.25)}
                ser["marker"] = {"type": "circle", "size": int(spec.get("marker_size") or 5),
                                 "border": {"color": color, "width": 1.5}, "fill": {"color": surface}}
                if spec.get("smooth"):
                    ser["smooth"] = True
            elif xtype == "area":
                ser["fill"] = {"color": color, "transparency": 0 if stacked_eff else 28}
                ser["border"] = {"color": color, "width": 1.75}
            labfont = {"name": body_font, "size": float(max(8.0, float(spec.get("font_size") or 9.5) - 0.5)), "color": ink}
            if xtype in ("pie", "doughnut"):
                dl = spec.get("data_labels")
                if dl is not None:
                    lab = dict(dl)
                    f = dict(labfont)
                    f.update(lab.get("font", {}))
                    lab["font"] = f
                else:
                    lab = {"font": labfont, "position": spec.get("label_position") or "outside_end"}
                    show_pct = spec.get("show_percentage")
                    if show_pct:
                        lab["percentage"] = True
                    if spec.get("show_values") and not show_pct:
                        lab["value"] = True
                    if spec.get("show_category"):
                        lab["category"] = True
                    if spec.get("show_series_name"):
                        lab["series_name"] = True
                    if spec.get("num_format"):
                        lab["num_format"] = spec["num_format"]
                ser["data_labels"] = lab
            else:
                dl = spec.get("data_labels")
                if spec.get("show_values") or dl is not None:
                    lab = dict(dl or {})
                    f = dict(labfont)
                    f.update(lab.get("font", {}))
                    lab["font"] = f
                    lab.setdefault("value", True)
                    nf_lab = spec.get("num_format") or "#,##0"
                    if secondary:
                        nf_lab = spec.get("secondary_num_format") or nf_lab
                    lab.setdefault("num_format", nf_lab)
                    if xtype in ("column", "bar", "line"):
                        pos = spec.get("label_position") or ("outside_end" if xtype in ("column", "bar") else "above")
                        lab.setdefault("position", pos)
                    ser["data_labels"] = lab
            chart.add_series(ser)
        if is_primary:
            title = spec.get("title") or ""
            subtitle = spec.get("subtitle") or ""
            if title or subtitle:
                tname = title + ("\n" + subtitle if subtitle else "")
                if not title and subtitle:
                    tname = subtitle
                # XlsxWriter 会把形如 "xxx!B5:B8" 的标题误判为单元格公式引用并告警/改写；
                # 标题最终由 _patch_xlsx 按 IR 重建，因此这里对首个 '!' 做安全占位，避免误判。
                safe_name = tname
                if re.match(r"^=?[^!]+!\$?[A-Za-z]+\$?\d+", tname):
                    safe_name = tname.replace("!", "！", 1)
                chart.set_title({"name": safe_name, "name_font": {"name": title_font, "size": float(spec.get("title_size") or 13.5),
                                                               "bold": True, "color": spec.get("title_color") or ink}})
            else:
                chart.set_title({"none": True})
            chart.set_chartarea({"fill": {"color": surface}, "border": {"none": True}})
            chart.set_plotarea({"fill": {"color": surface}, "border": {"none": True}})
            chart.set_size({"width": int(spec.get("width_px") or 640), "height": int(spec.get("height_px") or 320)})
            if spec.get("legend"):
                pos = spec.get("legend_position") or "bottom"
                if pos not in ("top", "bottom", "left", "right", "top_right"):
                    pos = "bottom"
                chart.set_legend({"position": pos, "font": {"name": body_font,
                                                            "size": float(max(8.0, float(spec.get("font_size") or 9.5) - 0.5)),
                                                            "color": muted}})
            else:
                chart.set_legend({"none": True})
        if xtype in ("pie", "doughnut"):
            if xtype == "doughnut":
                try:
                    chart.set_hole_size(int(spec.get("hole_size") or 58))
                except Exception:
                    pass
        else:
            axis_font = {"name": body_font, "size": float(max(8.0, float(spec.get("font_size") or 9.5) - 0.5)), "color": muted}
            grid_line = {"color": "#" + mix(theme.c("line"), theme.c("surface"), 0.45), "width": 0.75}
            cat_opts: dict[str, Any] = {"num_font": axis_font, "line": {"color": "#" + theme.c("line"), "width": 0.75},
                                        "major_tick_mark": "none", "minor_tick_mark": "none",
                                        "major_gridlines": {"visible": False}}
            val_opts: dict[str, Any] = {"num_font": axis_font, "num_format": spec.get("num_format") or "#,##0",
                                        "line": {"none": True}, "major_tick_mark": "none", "minor_tick_mark": "none",
                                        "major_gridlines": {"visible": bool(spec.get("grid", True)), "line": grid_line}}
            xa_title = spec.get("x_axis_title")
            ya_title = spec.get("y_axis_title")
            if xtype == "bar":
                if xa_title:
                    val_opts["name"] = xa_title
                    val_opts["name_font"] = axis_font
                if ya_title:
                    cat_opts["name"] = ya_title
                    cat_opts["name_font"] = axis_font
                chart.set_x_axis(val_opts)
                chart.set_y_axis(cat_opts)
            else:
                if xa_title:
                    cat_opts["name"] = xa_title
                    cat_opts["name_font"] = axis_font
                if ya_title:
                    val_opts["name"] = ya_title
                    val_opts["name_font"] = axis_font
                chart.set_x_axis(cat_opts)
                chart.set_y_axis(val_opts)
            if secondary:
                sec_opts = {"num_font": axis_font,
                            "num_format": spec.get("secondary_num_format") or spec.get("num_format") or "#,##0",
                            "line": {"none": True}, "major_tick_mark": "none", "minor_tick_mark": "none",
                            "major_gridlines": {"visible": False}}
                chart.set_y2_axis(sec_opts)
        return chart

    def _write_chart_to_xl(self, xl_wb: Any, ws: Any, spec: dict) -> None:
        entries = spec.get("series") or []
        if not entries:
            return
        has_secondary = any(e.get("axis") == "secondary" for e in entries) and any(e.get("axis") != "secondary" for e in entries)
        groups: list[dict] = []
        for e in entries:
            xt = e.get("type") or spec.get("kind") or "column"
            axis = "secondary" if (has_secondary and e.get("axis") == "secondary") else "primary"
            for g in groups:
                if g["type"] == xt and g["axis"] == axis:
                    g["entries"].append(e)
                    break
            else:
                groups.append({"type": xt, "axis": axis, "entries": [e]})
        groups.sort(key=lambda g: 0 if g["axis"] == "primary" else 1)
        base = self._build_xl_chart(xl_wb, spec, groups[0], is_primary=True)
        for g in groups[1:]:
            other = self._build_xl_chart(xl_wb, spec, g, is_primary=False)
            base.combine(other)
        ws.insert_chart(int(spec.get("row") or 0), int(spec.get("col") or 0), base,
                        {"x_offset": int(spec.get("x_offset") or 0), "y_offset": int(spec.get("y_offset") or 0),
                         "object_position": int(spec.get("object_position") or 2)})

    # ------------------------------------------------------------------ 后处理：空缓存 & 图表标题
    def _patch_xlsx(self, path: Path, chart_specs: Sequence[dict]) -> None:
        """XlsxWriter 对 value=None 的公式会写 <v>None</v> 或被转成 0；这里统一处理为无缓存，
        并把图表标题拆成主标题 + 副标题两个段落（副标题小号弱化色、左对齐）。"""
        try:
            with zipfile.ZipFile(path, "r") as zin:
                names = zin.namelist()
                data = {n: zin.read(n) for n in names}
        except Exception:
            return
        changed = False
        # 1) 去掉空公式缓存（我们写入时对无缓存公式传 value='' -> <v></v>）
        for n in list(names):
            if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n):
                try:
                    txt = data[n].decode("utf-8")
                except Exception:
                    continue
                new = re.sub(r"(</f>)<v></v>", r"\1", txt)
                # 同时清理 XlsxWriter 可能写出的 None 文本（旧版本行为）
                new = re.sub(r"(</f>)<v>None</v>", r"\1", new)
                if new != txt:
                    data[n] = new.encode("utf-8")
                    changed = True
        # 2) 图表标题：主标题 + 副标题
        chart_names = sorted([n for n in names if re.fullmatch(r"xl/charts/chart\d+\.xml", n)],
                             key=lambda x: int(re.search(r"chart(\d+)\.xml$", x).group(1)))
        for n in chart_names:
            idx = int(re.search(r"chart(\d+)\.xml$", n).group(1)) - 1
            if idx < 0 or idx >= len(chart_specs):
                continue
            spec = chart_specs[idx]
            if not (spec.get("title") or spec.get("subtitle")):
                continue
            try:
                new_bytes = self._patch_chart_title(data[n], spec)
                if new_bytes is not None and new_bytes != data[n]:
                    data[n] = new_bytes
                    changed = True
            except Exception:
                continue
        if not changed:
            return
        tmp = path.with_suffix(path.suffix + ".tmp")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
                for n in names:
                    if n in data:
                        zout.writestr(n, data[n])
            os.replace(tmp, path)
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass

    def _patch_chart_title(self, xml_bytes: bytes, spec: dict) -> Optional[bytes]:
        from lxml import etree
        C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        A = "http://schemas.openxmlformats.org/drawingml/2006/main"
        title = spec.get("title") or ""
        subtitle = spec.get("subtitle") or ""
        if not (title or subtitle):
            return None
        root = etree.fromstring(xml_bytes)
        title_el = root.find(".//{%s}title" % C)
        if title_el is None:
            return None
        tx = title_el.find("{%s}tx" % C)
        if tx is None:
            return None
        rich = tx.find("{%s}rich" % C)
        if rich is None:
            rich = tx.find("{%s}rich" % A)
        if rich is None:
            return None
        old_p = rich.find("{%s}p" % A)
        if old_p is None:
            return None
        old_pPr = old_p.find("{%s}pPr" % A)
        old_r = old_p.find("{%s}r" % A)
        if old_r is None:
            return None
        old_rPr = old_r.find("{%s}rPr" % A)
        if old_rPr is None:
            old_rPr = old_pPr.find("{%s}defRPr" % A) if old_pPr is not None else None
        if old_rPr is None:
            return None
        theme = self.theme
        t_size = float(spec.get("title_size") or 13.5)
        s_size = max(8.0, t_size * 0.68)
        t_color = normalize_color(spec.get("title_color") or theme.c("ink"))
        s_color = normalize_color(spec.get("subtitle_color") or mix(theme.c("ink"), theme.c("surface"), 0.42))
        t_font = spec.get("title_font") or theme.f("display")
        s_font = spec.get("font_family") or theme.f("body")
        paras: list[tuple[str, float, str, str, bool]] = []
        if title:
            paras.append((title, t_size, t_color, t_font, True))
        if subtitle:
            paras.append((subtitle, s_size, s_color, s_font, False))
        # 移除旧段落
        for p_ in rich.findall("{%s}p" % A):
            rich.remove(p_)

        def _mk_rpr(tmpl: Any, size: float, color: str, font: str, bold: bool) -> Any:
            rPr = copy.deepcopy(tmpl)
            rPr.tag = "{%s}rPr" % A
            rPr.set("sz", str(int(round(size * 100))))
            if bold:
                rPr.set("b", "1")
            elif "b" in rPr.attrib:
                rPr.attrib.pop("b", None)
            # 颜色：替换/插入 solidFill（位于 ln 之后、latin 之前）
            for sf in rPr.findall("{%s}solidFill" % A):
                rPr.remove(sf)
            sf = etree.Element("{%s}solidFill" % A)
            clr = etree.SubElement(sf, "{%s}srgbClr" % A)
            clr.set("val", color)
            # 插入位置：latin 之前
            idx = 0
            for i_, ch in enumerate(list(rPr)):
                if etree.QName(ch).localname in ("latin", "ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst"):
                    idx = i_
                    break
                idx = i_ + 1
            rPr.insert(idx, sf)
            lat = rPr.find("{%s}latin" % A)
            if lat is not None:
                lat.set("typeface", font)
            return rPr

        for text, size, color, font, bold in paras:
            p = etree.SubElement(rich, "{%s}p" % A)
            if old_pPr is not None:
                pPr = copy.deepcopy(old_pPr)
                pPr.tag = "{%s}pPr" % A
                pPr.set("algn", "l")
                for d_ in pPr.findall("{%s}defRPr" % A):
                    pPr.remove(d_)
                dPr = etree.SubElement(pPr, "{%s}defRPr" % A)
                dPr.set("sz", str(int(round(size * 100))))
                if bold:
                    dPr.set("b", "1")
                sf = etree.SubElement(dPr, "{%s}solidFill" % A)
                clr = etree.SubElement(sf, "{%s}srgbClr" % A)
                clr.set("val", color)
                lat = etree.SubElement(dPr, "{%s}latin" % A)
                lat.set("typeface", font)
                p.append(pPr)
            r = etree.SubElement(p, "{%s}r" % A)
            r.append(_mk_rpr(old_rPr, size, color, font, bold))
            t = etree.SubElement(r, "{%s}t" % A)
            t.text = text
        # 若存在 layout 且没有 manual layout，保持自动布局
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    # ------------------------------------------------------------------ QA
    _CHECK_FORMULA_RE = re.compile(r"^=IF\(ABS\([A-Z]+\$?\d+\)<=")

    def _run_qa(self, xl_path: Any) -> dict:
        """对已写出的 xlsx 做完整 QA：包完整性、openpyxl 回读、公式审计、错误值、循环引用、魔法数、
        百分比尺度、截断/换行、对比度、空表、合并重叠、AIGC 标识，并如实列出未验证项。"""
        import openpyxl
        path = Path(xl_path)
        errors: list[str] = []
        warns: list[str] = []
        infos: list[str] = []
        issues: list[dict] = []
        checks: list[dict] = []

        def issue(sev: str, cat: str, msg: str, sheet: Optional[str] = None, cell: Optional[str] = None) -> None:
            rec = {"severity": sev, "category": cat, "sheet": sheet, "cell": cell, "message": msg}
            issues.append(rec)
            text = (f"[{sheet}!{cell}] " if sheet and cell else (f"[{sheet}] " if sheet else "")) + msg
            if sev == "error":
                errors.append(text)
            elif sev == "warning":
                warns.append(text)
            else:
                infos.append(text)

        def add_check(name: str, status: str, detail: str = "") -> None:
            checks.append({"name": name, "status": status, "detail": detail})

        theme = self.theme
        body_font = theme.f("body")
        sheets_by_name = {s.name: s for s in self.sheets}
        self._eval_warnings = []
        self._eval_memo = {}
        self._eval_stack = []

        # ---------- 1. 包完整性 ----------
        names: list[str] = []
        zip_ok = False
        produce_id = None
        try:
            with zipfile.ZipFile(path, "r") as z:
                names = z.namelist()
                bad = z.testzip()
            zip_ok = bad is None
            if not zip_ok:
                issue("error", "包完整性", f"zip 内成员 CRC 校验失败: {bad}")
        except Exception as exc:
            issue("error", "包完整性", f"xlsx 无法作为 zip 打开: {type(exc).__name__}: {exc}")
        add_check("zip 完整性 / 可解压", "pass" if zip_ok else "fail", f"{len(names)} 个成员" if zip_ok else "失败")
        if zip_ok:
            for req in ("[Content_Types].xml", "xl/workbook.xml", "_rels/.rels"):
                if req not in names:
                    issue("error", "包完整性", f"xlsx 缺少必需部件: {req}")
            sheet_xmls = sorted([n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)])
            chart_xmls = sorted([n for n in names if re.fullmatch(r"xl/charts/chart\d+\.xml", n)])
            add_check("工作表/图表部件", "pass" if len(sheet_xmls) >= len(self.sheets) else "fail",
                      f"worksheet={len(sheet_xmls)}（主表 {len(self.sheets)} + 图表数据辅助表 {len(self._chart_data)}），chart={len(chart_xmls)}")
            try:
                from lxml import etree
                custom = None
                with zipfile.ZipFile(path, "r") as z:
                    if "docProps/custom.xml" in names:
                        custom = z.read("docProps/custom.xml")
                if custom is not None:
                    croot = etree.fromstring(custom)
                    for prop in croot.iter():
                        if etree.QName(prop).localname == "property" and prop.get("name") == "AIGC":
                            txts = [t.strip() for t in prop.itertext() if t and t.strip()]
                            payload = "".join(txts)
                            obj = json.loads(payload)
                            aigc = obj.get("AIGC", {})
                            produce_id = aigc.get("ProduceID")
                            if str(aigc.get("Label")) != "1" or not produce_id:
                                issue("error", "AIGC", f"AIGC 自定义属性不完整: {payload[:160]}")
                            if "Guncat" not in str(aigc.get("ContentProducer", "")):
                                issue("warning", "AIGC", f"AIGC ContentProducer 非 Guncat: {aigc.get('ContentProducer')!r}")
            except Exception as exc:
                issue("error" if self.aigc else "info", "AIGC", f"解析 docProps/custom.xml 失败: {type(exc).__name__}: {exc}")
            if self.aigc:
                if produce_id:
                    add_check("AIGC 隐式标识（custom.xml）", "pass", f"ProduceID={produce_id}")
                else:
                    issue("error", "AIGC", "缺少 AIGC 隐式标识（docProps/custom.xml 中无有效 AIGC 属性）")
                    add_check("AIGC 隐式标识（custom.xml）", "fail")
            else:
                add_check("AIGC 隐式标识（custom.xml）", "info", "aigc=False，未写入")

        # ---------- 2. openpyxl 回读 ----------
        rb_f = None
        rb_v = None
        rb_warnings: list[str] = []
        rb_ok = False
        try:
            with warnings.catch_warnings(record=True) as wrec:
                warnings.simplefilter("always")
                rb_f = openpyxl.load_workbook(str(path), data_only=False)
                rb_v = openpyxl.load_workbook(str(path), data_only=True)
            rb_warnings = sorted({str(w.message) for w in wrec})
            rb_ok = True
        except Exception as exc:
            issue("error", "回读", f"openpyxl 回读失败: {type(exc).__name__}: {exc}")
        add_check("openpyxl 回读（公式 + 缓存）", "pass" if rb_ok else "fail", "；".join(rb_warnings[:2]) if rb_warnings else "")
        if rb_warnings:
            infos.append("openpyxl 回读提示（不影响文件，仅说明 openpyxl 会忽略这些扩展特性）: " + "；".join(rb_warnings[:4]))
        rb_summary: dict[str, dict] = {}
        if rb_ok and rb_f is not None and rb_v is not None:
            exp_names = [s.name for s in self.sheets] + [h["name"] for h in self._chart_data]
            if list(rb_f.sheetnames) != exp_names:
                issue("error", "回读", f"工作表顺序/名称不一致：IR={exp_names}，回读={list(rb_f.sheetnames)}")
            for sh in self.sheets:
                info_rb: dict[str, Any] = {"ws": sh.name}
                rb_summary[sh.name] = info_rb
                try:
                    ws_f = rb_f[sh.name]
                    ws_v = rb_v[sh.name]
                except Exception as exc:
                    issue("error", "回读", f"回读缺少工作表 {sh.name}: {exc}")
                    continue
                rb_formulas: dict[str, str] = {}
                for row in ws_f.iter_rows():
                    for cell_ in row:
                        v_ = cell_.value
                        if isinstance(v_, str) and v_.startswith("="):
                            rb_formulas[cell_.coordinate] = v_
                ir_formulas = {fx.rc_to_cell(r + 1, c + 1): cell_.formula for (r, c), cell_ in sh.cells.items() if cell_.formula}
                info_rb["formulas_ir"] = len(ir_formulas)
                info_rb["formulas_rb"] = len(rb_formulas)
                if len(ir_formulas) != len(rb_formulas):
                    issue("error", "回读", f"公式数量不一致：IR {len(ir_formulas)} 个，回读 {len(rb_formulas)} 个", sh.name)
                missing_f = sorted(set(ir_formulas) - set(rb_formulas))
                extra_f = sorted(set(rb_formulas) - set(ir_formulas))
                if missing_f:
                    issue("error", "回读", f"回读缺少公式单元格: {', '.join(missing_f[:12])}", sh.name)
                if extra_f:
                    issue("error", "回读", f"回读出现 IR 中不存在的公式单元格: {', '.join(extra_f[:12])}", sh.name)
                for coord, f_ir in ir_formulas.items():
                    f_rb = rb_formulas.get(coord)
                    if f_rb is not None and f_rb.lstrip("=").strip() != f_ir.lstrip("=").strip():
                        issue("warning", "回读", f"{coord} 公式文本回读不一致：IR={f_ir!r}，回读={f_rb!r}", sh.name, coord)
                cache_bad = 0
                cache_checked = 0
                for (r, c), cell_ in sh.cells.items():
                    if not cell_.formula:
                        continue
                    coord = fx.rc_to_cell(r + 1, c + 1)
                    rb_cached = ws_v[coord].value
                    if cell_.cached is None:
                        if rb_cached is not None and rb_cached != "":
                            issue("warning", "回读", f"{coord} IR 无缓存，但回读得到 {rb_cached!r}", sh.name, coord)
                    else:
                        cache_checked += 1
                        if not _values_close(cell_.cached, rb_cached):
                            cache_bad += 1
                            issue("warning", "回读", f"{coord} 缓存回读不一致：IR={cell_.cached!r}，回读={rb_cached!r}", sh.name, coord)
                info_rb["cache_checked"] = cache_checked
                info_rb["cache_bad"] = cache_bad
                rb_merges = {str(r_) for r_ in ws_f.merged_cells.ranges}
                ir_merges = {m["range"] for m in sh.merges}
                info_rb["merges"] = len(rb_merges)
                if rb_merges != ir_merges:
                    issue("error", "回读", f"合并区域不一致：缺少 {sorted(ir_merges - rb_merges)[:5]}，多出 {sorted(rb_merges - ir_merges)[:5]}", sh.name)
                rb_charts = list(getattr(ws_f, "_charts", []) or [])
                rb_chart_types = [type(c_).__name__ for c_ in rb_charts]
                info_rb["charts"] = len(rb_charts)
                info_rb["chart_types"] = rb_chart_types
                if len(rb_charts) != len(sh.charts):
                    issue("error", "回读", f"原生图表数量不一致：IR {len(sh.charts)}，openpyxl 回读 {len(rb_charts)}", sh.name)
                rb_rules = 0
                for cf_ in ws_f.conditional_formatting:
                    rb_rules += len(cf_.rules)
                info_rb["cond_rules"] = rb_rules
                if rb_rules != len(sh.conditionals):
                    issue("error", "回读", f"条件格式规则数量不一致：IR {len(sh.conditionals)}，回读 {rb_rules}", sh.name)
                rb_dvs = list(ws_f.data_validations.dataValidation) if ws_f.data_validations is not None else []
                info_rb["validations"] = len(rb_dvs)
                if len(rb_dvs) != len(sh.validations):
                    issue("error", "回读", f"数据验证数量不一致：IR {len(sh.validations)}，回读 {len(rb_dvs)}", sh.name)
                rb_freeze = ws_f.freeze_panes
                info_rb["freeze"] = rb_freeze
                if (rb_freeze or None) != (sh.freeze_cell or None):
                    issue("error", "回读", f"冻结窗格不一致：IR={sh.freeze_cell!r}，回读={rb_freeze!r}", sh.name)
                rb_af = str(ws_f.auto_filter.ref).replace("$", "") if ws_f.auto_filter is not None and ws_f.auto_filter.ref else None
                info_rb["autofilter"] = rb_af
                if (rb_af or None) != (sh.autofilter_range or None):
                    issue("error", "回读", f"自动筛选范围不一致：IR={sh.autofilter_range!r}，回读={rb_af!r}", sh.name)
                cfg = sh._print_cfg
                rb_orient = ws_f.page_setup.orientation
                info_rb["orientation"] = rb_orient
                if rb_orient and str(rb_orient).lower() != str(cfg.get("orientation") or "landscape").lower():
                    issue("error", "回读", f"打印方向不一致：IR={cfg.get('orientation')}，回读={rb_orient}", sh.name)
                rb_paper = ws_f.page_setup.paperSize
                info_rb["paper"] = rb_paper
                exp_pid = cfg.get("paper")
                exp_pid = self._PAPER_IDS.get(str(exp_pid).upper(), 9) if isinstance(exp_pid, str) else int(exp_pid or 9)
                if rb_paper is not None and str(rb_paper) != str(exp_pid):
                    issue("warning", "回读", f"纸张代码回读不一致：期望 {exp_pid}，回读 {rb_paper}", sh.name)
                rb_grid = ws_f.sheet_view.showGridLines
                if rb_grid is None:
                    rb_grid = True
                if bool(rb_grid) != bool(sh.gridlines):
                    issue("error", "回读", f"网格线设置不一致：IR gridlines={sh.gridlines}，回读 showGridLines={rb_grid}", sh.name)
                rb_state = ws_f.sheet_state
                if (rb_state == "hidden") != bool(sh.hidden):
                    issue("error", "回读", f"工作表隐藏状态不一致：IR hidden={sh.hidden}，回读 {rb_state}", sh.name)
                if int(sh.zoom) != 100 and ws_f.sheet_view.zoomScale is not None and int(ws_f.sheet_view.zoomScale) != int(sh.zoom):
                    issue("warning", "回读", f"缩放比例不一致：IR={sh.zoom}，回读={ws_f.sheet_view.zoomScale}", sh.name)
                try:
                    tc_ = ws_f.sheet_properties.tabColor
                    rb_tab = (getattr(tc_, "rgb", None) or getattr(tc_, "theme", None)) if tc_ is not None else None
                    if sh.tab_color and rb_tab and not str(rb_tab).upper().endswith(sh.tab_color.upper()):
                        issue("warning", "回读", f"工作表标签色回读不一致：IR={sh.tab_color}，回读={rb_tab}", sh.name)
                except Exception:
                    pass
            if zip_ok and self.aigc:
                footer_missing: list[str] = []
                with zipfile.ZipFile(path, "r") as z:
                    for i_, sh in enumerate(self.sheets):
                        member = f"xl/worksheets/sheet{i_ + 1}.xml"
                        try:
                            xml_txt = z.read(member).decode("utf-8", "ignore")
                        except Exception:
                            continue
                        mfoot = re.search(r"<oddFooter[^>]*>(.*?)</oddFooter>", xml_txt, re.S) or re.search(r"<footer[^>]*>(.*?)</footer>", xml_txt, re.S)
                        foot_txt = mfoot.group(1) if mfoot else ""
                        if sh.hidden:
                            continue
                        if AIGC_LABEL not in foot_txt:
                            footer_missing.append(sh.name)
                if footer_missing:
                    for nm in footer_missing:
                        issue("error", "AIGC", "缺少可见 AI 生成标识：打印页脚未包含 'AI生成'（aigc=True）", nm)
                    add_check("AIGC 可见标识（页脚 &L AI生成）", "fail", f"缺失: {', '.join(footer_missing)}")
                elif self.sheets:
                    add_check("AIGC 可见标识（页脚 &L AI生成）", "pass", f"覆盖 {len([s for s in self.sheets if not s.hidden])} 个可见工作表")
            elif not self.aigc:
                add_check("AIGC 可见标识（页脚 &L AI生成）", "info", "aigc=False，未写入")

        # ---------- 3. IR 结构：合并重叠 / 空表 / 表头 / 数值列格式 / 图表 / 图像 ----------
        total_merges = 0
        for sh in self.sheets:
            total_merges += len(sh.merges)
            if not sh.cells and not sh.charts and not sh.images:
                issue("warning", "空表", "工作表没有任何内容", sh.name)
            ms = sorted(sh.merges, key=lambda m: (m["r1"], m["c1"]))
            for i_ in range(len(ms)):
                for j_ in range(i_ + 1, len(ms)):
                    a, b_ = ms[i_], ms[j_]
                    if not (a["r2"] < b_["r1"] or a["r1"] > b_["r2"] or a["c2"] < b_["c1"] or a["c1"] > b_["c2"]):
                        issue("error", "合并", f"合并区域重叠: {a['range']} 与 {b_['range']}", sh.name)
            for ti, t in enumerate(sh.tables):
                tname = t.get("name") or f"Table{ti + 1}"
                if t["rows"] == 0:
                    issue("warning", "空表", f"表格 {tname}（{t['range']}）没有数据行", sh.name)
                if any(str(h).strip() == "" for h in t["headers"]):
                    issue("warning", "表头", f"表格 {tname} 存在空表头", sh.name)
                dups = sorted({h for h in t["headers"] if list(t["headers"]).count(h) > 1})
                if dups:
                    issue("warning", "表头", f"表格 {tname} 表头重复: {', '.join(dups)}", sh.name)
                for j in range(ti + 1, len(sh.tables)):
                    t2 = sh.tables[j]
                    r1_, c1_, r2_, c2_ = _parse_a1_range(t["range"])
                    u1, v1, u2, v2 = _parse_a1_range(t2["range"])
                    if not (r2_ < u1 or r1_ > u2 or c2_ < v1 or c1_ > v2):
                        issue("warning", "空表", f"表格 {tname} 与 {t2.get('name')} 区域重叠", sh.name)
                colspecs_t = t.get("colspecs") or []
                for j, h in enumerate(t["headers"]):
                    colspec = colspecs_t[j] if j < len(colspecs_t) else {}
                    nf = colspec.get("num_format") or ""
                    numeric_cnt = 0
                    nonempty = 0
                    for k in range(t["rows"]):
                        r0 = t["row"] + k
                        c0 = t["col"] - 1 + j
                        cell_ = sh.cells.get((r0, c0))
                        if cell_ is None:
                            continue
                        raw_ = cell_.cached if cell_.formula else cell_.value
                        if raw_ is None or raw_ == "":
                            continue
                        nonempty += 1
                        if isinstance(raw_, (int, float)) and not isinstance(raw_, bool):
                            numeric_cnt += 1
                    if nonempty and numeric_cnt >= max(1, nonempty * 0.6) and not nf and colspec.get("base") not in ("fin_input", "fin_key", "fin_formula", "fin_link"):
                        issue("warning", "数字格式", f"表格 {tname} 的数值列「{h}」未设置数字格式（General），大数/小数展示与对齐可能不专业", sh.name)
                for tot in t.get("total_rows") or []:
                    tr = tot["row"] - 1
                    for j in range(t["cols"]):
                        cell_ = sh.cells.get((tr, t["col"] - 1 + j))
                        if cell_ is not None and cell_.formula and cell_.cached is None:
                            issue("warning", "公式缓存", f"合计行 {fx.rc_to_cell(tr + 1, t['col'] + j)} 的公式缺少缓存值：{cell_.formula}", sh.name, fx.rc_to_cell(tr + 1, t["col"] + j))
            for ci, ch in enumerate(sh.charts):
                title_ = ch.get("title") or f"图表{ci + 1}"
                series_ = ch.get("series") or []
                if not series_:
                    issue("warning", "图表", f"图表「{title_}」没有系列", sh.name)
                for e in series_:
                    vals_ = [v for v in e.get("values_raw", []) if v is not None]
                    if not vals_:
                        issue("warning", "图表", f"图表「{title_}」系列「{e.get('name')}」没有有效数值", sh.name)
                    if len(e.get("values_raw", [])) != len(ch.get("categories") or []):
                        issue("warning", "图表", f"图表「{title_}」系列「{e.get('name')}」长度 {len(e.get('values_raw', []))} 与分类数 {len(ch.get('categories') or [])} 不一致", sh.name)
                    try:
                        cr_ = contrast_ratio(normalize_color(e.get("color") or "#888888"), normalize_color(theme.c("surface")))
                        if cr_ < 1.8:
                            issue("warning", "图表配色", f"图表「{title_}」系列「{e.get('name')}」颜色 {e.get('color')} 与图表底色对比度偏低（{cr_:.2f}:1）", sh.name)
                    except Exception:
                        pass
                for pc in ch.get("point_colors") or []:
                    try:
                        cr_ = contrast_ratio(normalize_color(pc), normalize_color(theme.c("surface")))
                        if cr_ < 1.8:
                            issue("warning", "图表配色", f"图表「{title_}」扇区颜色 {pc} 与底色对比度偏低（{cr_:.2f}:1）", sh.name)
                            break
                    except Exception:
                        pass
            for vrule in sh.validations:
                xl = vrule.get("xl") or {}
                if vrule.get("type") == "list":
                    vals_ = xl.get("_values")
                    if isinstance(vals_, list):
                        if any("," in str(v) for v in vals_):
                            issue("warning", "数据验证", f"列表验证 {vrule['range']} 的某个选项含英文逗号，Excel 会把它当分隔符", sh.name)
                        if len(vals_) < 2:
                            issue("info", "数据验证", f"列表验证 {vrule['range']} 只有 {len(vals_)} 个选项", sh.name)
                if vrule.get("type") == "custom" and not str(xl.get("value") or "").startswith("="):
                    issue("warning", "数据验证", f"自定义验证 {vrule['range']} 的公式未以 '=' 开头", sh.name)
        total_tables = sum(len(s.tables) for s in self.sheets)
        total_charts = sum(len(s.charts) for s in self.sheets)
        total_conds = sum(len(s.conditionals) for s in self.sheets)
        total_vals = sum(len(s.validations) for s in self.sheets)
        total_comments = sum(1 for s in self.sheets for c_ in s.cells.values() if c_.comment)
        add_check("IR 结构（合并/空表/表头/图表数据）", "warn" if any(i_["category"] in ("合并", "空表", "表头", "图表", "图表配色", "数据验证") and i_["severity"] == "warning" for i_ in issues) else "pass",
                  f"表格 {total_tables}、图表 {total_charts}、合并 {total_merges}")

        # ---------- 4. 文本截断 / 换行高度 / 对比度 / 百分比尺度 ----------
        trunc_count = 0
        contrast_fail = 0
        contrast_low = 0
        pct_issue_count = 0
        for sh in self.sheets:
            max_r, max_c = sh.used_bounds()
            if max_r < 0:
                continue
            merge_map: dict[tuple[int, int], dict] = {}
            covered_: set[tuple[int, int]] = set()
            for m in sh.merges:
                merge_map[(m["r1"], m["c1"])] = m
                for rr in range(m["r1"], m["r2"] + 1):
                    for cc in range(m["c1"], m["c2"] + 1):
                        if (rr, cc) != (m["r1"], m["c1"]):
                            covered_.add((rr, cc))
            for r in range(max_r + 1):
                for c in range(max_c + 1):
                    if (r, c) in covered_:
                        continue
                    cell_ = sh.cells.get((r, c))
                    if cell_ is None:
                        continue
                    fmt = cell_.fmt or {}
                    raw = xp.cell_raw_value(cell_)
                    if cell_.formula and raw is None:
                        continue
                    if raw is None:
                        continue
                    coord = fx.rc_to_cell(r + 1, c + 1)
                    code = fmt.get("num_format")
                    if isinstance(raw, str):
                        text = raw
                    elif isinstance(raw, (date, datetime, dtime)):
                        text = xp.format_display(raw, code or "yyyy-mm-dd")
                    else:
                        text = xp.format_display(raw, code)
                    if not text:
                        continue
                    bg = fmt.get("bg_color") or ("#" + theme.c("bg"))
                    fg = fmt.get("font_color") or ("#" + theme.c("ink"))
                    try:
                        cr_ = contrast_ratio(normalize_color(fg), normalize_color(bg))
                    except Exception:
                        cr_ = 0.0
                    if cr_ < 3.0:
                        contrast_fail += 1
                        issue("warning", "对比度", f"文字与背景对比度偏低（{cr_:.2f}:1，文字 {fg} / 底色 {bg}）：{text[:24]!r}", sh.name, coord)
                    elif cr_ < 4.5:
                        contrast_low += 1
                    mrg = merge_map.get((r, c))
                    r2_, c2_ = (mrg["r2"], mrg["c2"]) if mrg else (r, c)
                    total_w = sum(_col_px(sh.col_widths.get(cc, sh.default_col_width)) for cc in range(c, c2_ + 1))
                    total_h = sum(float(sh.row_heights.get(rr, sh.default_row_height)) for rr in range(r, r2_ + 1))
                    indent = int(fmt.get("indent") or 0)
                    avail_px = total_w - 10.0 - indent * 7.0
                    family = fmt.get("font_name") or body_font
                    size = float(fmt.get("font_size") or 10.0)
                    bold = bool(fmt.get("bold"))
                    wrap = bool(fmt.get("text_wrap")) or ("\n" in raw if isinstance(raw, str) else False)
                    is_num = isinstance(raw, (int, float)) and not isinstance(raw, bool)
                    if wrap:
                        try:
                            lines_ = wrap_text(text, family, size, bold, max(4.0, avail_px * 0.75))
                        except Exception:
                            lines_ = text.split("\n")
                        need_h = len(lines_) * size * 1.30 + 1.5
                        if total_h + 1.0 < need_h:
                            trunc_count += 1
                            issue("warning", "截断/换行", f"换行文本高度可能不足：预计需 {need_h:.1f}pt（{len(lines_)} 行），实际行高合计 {total_h:.1f}pt", sh.name, coord)
                    else:
                        measured = xp.estimate_text_px(text, family, size, bold)
                        if measured > avail_px + 1.0:
                            align = str(fmt.get("align") or ("right" if is_num else "left")).lower()
                            allowed = False
                            if not mrg and not is_num and align == "left":
                                ext = total_w
                                cc = c + 1
                                while cc <= max_c and (r, cc) not in sh.cells and (r, cc) not in covered_ and (r, cc) not in merge_map:
                                    ext += _col_px(sh.col_widths.get(cc, sh.default_col_width))
                                    cc += 1
                                if ext - 10.0 - indent * 7.0 >= measured - 1.0:
                                    allowed = True
                            if not allowed:
                                trunc_count += 1
                                kind_s = "数字可能显示为 ###" if is_num else "文本可能被截断"
                                issue("warning", "截断/换行", f"{kind_s}：显示约需 {measured:.0f}px，可用 {max(0.0, avail_px):.0f}px（列宽合计 {total_w:.0f}px，{size:g}pt，{family}）", sh.name, coord)
                    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                        codes = str(code or "")
                        if "%" in codes and abs(float(raw)) > 1.5:
                            pct_issue_count += 1
                            issue("warning", "百分比尺度", f"值 {raw:g} 使用了百分比格式（显示为 {xp.format_display(raw, code)}）；若意图是 {raw:g}% 应存为 {raw / 100.0:g}", sh.name, coord)
                        if cell_.formula:
                            compact_f = cell_.formula.replace(" ", "")
                            if "%" in codes and ("*100" in compact_f or "*100.0" in compact_f or "/0.01" in compact_f):
                                pct_issue_count += 1
                                issue("warning", "百分比尺度", f"公式含 *100（或 /0.01）且单元格为百分比格式，可能重复放大 100 倍：{cell_.formula}", sh.name, coord)
        pct_kw = ("率", "占比", "同比", "环比", "增长", "达成", "margin", "rate", "折扣", "比例")
        for sh in self.sheets:
            for t in sh.tables:
                if t["rows"] == 0:
                    continue
                for h, ci in (t.get("columns") or {}).items():
                    if not any(k.lower() in str(h).lower() for k in pct_kw):
                        continue
                    for k in range(t["rows"]):
                        r0 = t["row"] + k
                        c0 = t["col"] - 1 + ci["index"]
                        cell_ = sh.cells.get((r0, c0))
                        if cell_ is None:
                            continue
                        raw = cell_.cached if cell_.formula else cell_.value
                        if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw == 0:
                            continue
                        code = str((cell_.fmt or {}).get("num_format") or "")
                        if "%" in code or '"x"' in code or 'x"' in code:
                            continue
                        if abs(float(raw)) <= 1.5:
                            pct_issue_count += 1
                            issue("warning", "百分比尺度", f"表头「{h}」看似比例列，但单元格未使用百分比格式（值 {raw:g}，格式 {code or 'General'}）；若 0.35 表示 35% 请用 percent 格式", sh.name, fx.rc_to_cell(r0 + 1, c0 + 1))

        # ---------- 5. 公式审计 ----------
        fmap: dict[tuple[str, int, int], Cell] = {}
        for sh in self.sheets:
            for (r, c), cell_ in sh.cells.items():
                if cell_.formula:
                    fmap[(sh.name, r, c)] = cell_
        graph: dict[tuple, set] = {}
        for key, cell_ in fmap.items():
            sh = sheets_by_name[key[0]]
            info = fx.analyze_formula(cell_.formula, sh.name)
            edges: set[tuple] = set()
            if info.ok:
                for rf in info.refs:
                    ts = rf.sheet or sh.name
                    if ts not in sheets_by_name:
                        continue
                    if isinstance(rf, fx.Ref):
                        k2 = (ts, rf.row - 1, rf.col - 1)
                        if k2 in fmap:
                            edges.add(k2)
                    else:
                        for k2 in fmap:
                            if k2[0] == ts and rf.r1 <= k2[1] + 1 <= rf.r2 and rf.c1 <= k2[2] + 1 <= rf.c2:
                                edges.add(k2)
            graph[key] = edges
        cycles: list[str] = []
        color_: dict[tuple, int] = {}

        def _dfs(u: tuple, stack: list) -> None:
            color_[u] = 1
            stack.append(u)
            for v in sorted(graph.get(u, ())):
                if color_.get(v, 0) == 0:
                    _dfs(v, stack)
                elif color_.get(v, 0) == 1 and v in stack:
                    cyc = stack[stack.index(v):] + [v]
                    label = " -> ".join(f"{k[0]}!{fx.rc_to_cell(k[1] + 1, k[2] + 1)}" for k in cyc)
                    if label not in cycles:
                        cycles.append(label)
            stack.pop()
            color_[u] = 2

        for k in sorted(graph.keys()):
            if color_.get(k, 0) == 0:
                _dfs(k, [])
        for cyc in cycles:
            issue("error", "循环引用", f"检测到循环引用: {cyc}")

        formula_records: list[dict] = []
        magic_count = 0
        missing_cache = 0
        auto_cache_ok = 0
        user_cache_ok = 0
        mismatch_count = 0
        eval_error_count = 0
        blank_refs = 0
        unverified_formulas: list[str] = []
        unsupported_funcs: set[str] = set()
        error_values: list[str] = []
        for sh in self.sheets:
            for (r0, c0) in sorted(sh.cells.keys()):
                cell_ = sh.cells[(r0, c0)]
                if not cell_.formula:
                    continue
                coord = fx.rc_to_cell(r0 + 1, c0 + 1)
                info = fx.analyze_formula(cell_.formula, sh.name)
                rec = {"sheet": sh.name, "cell": coord, "formula": cell_.formula, "cached": cell_.cached,
                       "user_value": cell_.has_user_value, "status": ""}
                if info.syntax_error:
                    rec["status"] = "语法错误"
                    issue("error", "公式语法", f"公式语法错误：{info.syntax_error}（{cell_.formula}）", sh.name, coord)
                    formula_records.append(rec)
                    continue
                for rf in info.refs:
                    ts = rf.sheet or sh.name
                    if ts not in sheets_by_name:
                        issue("error", "公式引用", f"引用了不存在的工作表 {ts!r}：{cell_.formula}", sh.name, coord)
                        continue
                    if isinstance(rf, fx.Ref):
                        if not (1 <= rf.row <= fx.MAX_ROW and 1 <= rf.col <= fx.MAX_COL):
                            issue("error", "公式引用", f"引用越界：{rf.label()}（{cell_.formula}）", sh.name, coord)
                        elif (rf.row - 1, rf.col - 1) not in sheets_by_name[ts].cells:
                            blank_refs += 1
                    else:
                        if rf.r2 > fx.MAX_ROW or rf.c2 > fx.MAX_COL or rf.r1 < 1 or rf.c1 < 1:
                            issue("error", "公式引用", f"区域引用越界：{rf.label()}（{cell_.formula}）", sh.name, coord)
                if info.names:
                    issue("warning", "公式未验证", f"使用了命名区域/未知标识符 {', '.join(info.names)}，本地求值器不支持：{cell_.formula}", sh.name, coord)
                    if f"{sh.name}!{coord}" not in unverified_formulas:
                        unverified_formulas.append(f"{sh.name}!{coord}")
                ev = None
                unsupported: Optional[str] = None
                eval_err: Optional[Any] = None
                self._eval_memo = {}
                self._eval_stack = []
                try:
                    ev = fx.evaluate(cell_.formula, self._eval_ctx(sh.name))
                except fx.UnsupportedFormula as exc:
                    unsupported = str(exc)
                except fx.FormulaError as exc:
                    eval_err = exc
                except fx.CircularReferenceError:
                    unsupported = None
                except fx.FormulaSyntaxError as exc:
                    issue("error", "公式语法", f"公式语法错误：{exc}", sh.name, coord)
                if unsupported:
                    for fn in re.findall(r"[A-Z][A-Z0-9\.]+\(\)", unsupported):
                        unsupported_funcs.add(fn)
                    if f"{sh.name}!{coord}" not in unverified_formulas:
                        unverified_formulas.append(f"{sh.name}!{coord}")
                    if cell_.cached is None:
                        issue("warning", "公式未验证", f"公式未由本地求值器验证（{unsupported}），且缺少缓存值：{cell_.formula}", sh.name, coord)
                    else:
                        issue("info", "公式未验证", f"公式未由本地求值器验证（{unsupported}），使用传入缓存值 {cell_.cached!r}，未独立校验：{cell_.formula}", sh.name, coord)
                exempt = bool(self._CHECK_FORMULA_RE.match(cell_.formula))
                if info.magic_numbers and not exempt:
                    for mnum in info.magic_numbers:
                        magic_count += 1
                        kindtxt = "硬编码比例" if mnum["kind"] == "ratio" else "硬编码数字"
                        issue("warning", "魔法数", f"公式含{kindtxt} {mnum['value']}（建议引用假设单元格）：{cell_.formula}", sh.name, coord)
                if cell_.cached is None:
                    missing_cache += 1
                    rec["status"] = "无缓存"
                    if eval_err is not None:
                        issue("warning", "公式求值", f"公式本地求值失败（可能产生错误值 {eval_err.code}），缓存留空：{cell_.formula}", sh.name, coord)
                    elif not unsupported:
                        issue("warning", "公式缓存", f"公式缺少缓存值（不重算的预览器可能显示为空；Excel 打开会重算）：{cell_.formula}", sh.name, coord)
                else:
                    if isinstance(cell_.cached, str) and cell_.cached in fx.ERROR_LITERALS:
                        rec["status"] = "错误值"
                        issue("error", "错误值", f"公式缓存为错误值 {cell_.cached}：{cell_.formula}", sh.name, coord)
                        error_values.append(f"{sh.name}!{coord} = {cell_.cached}")
                    elif eval_err is not None:
                        eval_error_count += 1
                        rec["status"] = "求值差异"
                        issue("warning", "公式求值", f"本地求值得到 {eval_err.code}，与缓存值 {cell_.cached!r} 不一致（可能依赖本地求值器未覆盖的语义）：{cell_.formula}", sh.name, coord)
                    elif ev is not None:
                        if not _values_close(cell_.cached, ev):
                            mismatch_count += 1
                            rec["status"] = "缓存不一致"
                            issue("warning", "缓存一致性", f"缓存值与本地求值结果不一致：缓存 {cell_.cached!r}，求值 {ev!r}（{cell_.formula}）", sh.name, coord)
                        else:
                            if cell_.has_user_value:
                                user_cache_ok += 1
                            else:
                                auto_cache_ok += 1
                            rec["status"] = "已校验"
                    else:
                        rec["status"] = "未验证"
                formula_records.append(rec)
        for sh in self.sheets:
            for (r, c), cell_ in sh.cells.items():
                if not cell_.formula and isinstance(cell_.value, str) and cell_.value in fx.ERROR_LITERALS:
                    issue("warning", "错误值", f"以文本形式存储了与 Excel 错误值同形的字符串 {cell_.value!r}", sh.name, fx.rc_to_cell(r + 1, c + 1))
        add_check("公式审计（语法/引用/循环/缓存）", "fail" if (cycles or any(i_["category"] in ("公式语法", "公式引用") and i_["severity"] == "error" for i_ in issues)) else ("warn" if (missing_cache or mismatch_count or magic_count or eval_error_count or error_values) else "pass"),
                  f"公式 {len(formula_records)}，已校验 {auto_cache_ok + user_cache_ok}，无缓存 {missing_cache}，不一致 {mismatch_count}，魔法数 {magic_count}，错误值 {len(error_values)}，循环 {len(cycles)}")
        if blank_refs:
            infos.append(f"公式中有 {blank_refs} 处单单元格引用指向空白/未写入单元格（可能是预留输入位或拼写错误，已计入公式引用统计）")

        # ---------- 6. 汇总 & 报告 ----------
        formula_total = len(formula_records)
        ws_count = len(self.sheets)
        summary: dict[str, Any] = {
            "结论": ("通过" if not errors else "存在问题") + f"（{len(errors)} 错误 / {len(warns)} 警告）",
            "工作簿": self.title or path.name,
            "主题": f"{theme.name}（{theme.label}）",
            "工作表数": ws_count,
            "公式总数": formula_total,
            "已校验缓存": auto_cache_ok + user_cache_ok,
            "自动求值缓存": auto_cache_ok,
            "显式缓存校验通过": user_cache_ok,
            "缺少缓存": missing_cache,
            "缓存不一致": mismatch_count,
            "未验证公式": len(unverified_formulas),
            "错误值": len(error_values),
            "循环引用": len(cycles),
            "魔法数/硬编码比例": magic_count,
            "百分比尺度可疑": pct_issue_count,
            "截断/换行风险": trunc_count,
            "对比度不足(<3:1)": contrast_fail,
            "表格": total_tables,
            "图表": total_charts,
            "条件格式规则": total_conds,
            "数据验证": total_vals,
            "批注": total_comments,
            "合并区域": total_merges,
            "AIGC 隐式标识": (f"已写入（ProduceID={produce_id}）" if produce_id else ("未启用（aigc=False）" if not self.aigc else "缺失")),
            "文件大小": f"{path.stat().st_size} bytes",
        }
        lines: list[str] = []
        lines += ["## 结论", "",
                  f"- 状态：{'通过' if not errors else '存在问题'}：{len(errors)} 个错误、{len(warns)} 个警告、{len(infos)} 条提示。",
                  "- 验证边界：本环境没有 Microsoft Excel / WPS / LibreOffice，**未做真实 Office 打开、重算与渲染验证**；以下结论来自 IR 静态审计 + 内置求值器 + openpyxl 回读 + zip 检查 + Pillow 近似预览。",
                  "- 公式缓存由本地求值器自动计算（或由调用方传入）；Excel 打开时工作簿设置了 fullCalcOnLoad=1 会重新计算全部公式。",
                  ""]
        lines += ["## 工作表结构", "", "| # | 工作表 | 主题/方向 | 尺寸(行×列) | 单元格 | 公式 | 合并 | 表格 | 图表 | 条件格式 | 数据验证 | 批注 | 冻结 | 筛选 | 打印 | 预览 |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for i_, sh in enumerate(self.sheets):
            mr, mc = sh.used_bounds()
            shape = f"{mr + 1}×{mc + 1}" if mr >= 0 else "0×0"
            cfgs = sh._print_cfg
            fml_n = sum(1 for c_ in sh.cells.values() if c_.formula)
            cmt_n = sum(1 for c_ in sh.cells.values() if c_.comment)
            lines.append(f"| {i_ + 1:02d} | {sh.name} | {cfgs.get('orientation')}/{cfgs.get('paper')} | {shape} | {len(sh.cells)} | {fml_n} | {len(sh.merges)} | {len(sh.tables)} | {len(sh.charts)} | {len(sh.conditionals)} | {len(sh.validations)} | {cmt_n} | {sh.freeze_cell or '—'} | {sh.autofilter_range or '—'} | {'隐藏' if sh.hidden else '可见'} | {'隐藏' if sh.hidden else f'sheet-{i_ + 1:02d}.png'} |")
        if self._chart_data:
            lines += ["", "图表辅助数据表（默认隐藏，供原生图表引用；可在 Excel 取消隐藏查看）：" + "、".join(f"{h['name']}（{'隐藏' if h.get('hidden') else '可见'}）" for h in self._chart_data)]
        lines.append("")
        lines += ["## 公式审计", "",
                  f"- 公式总数 {formula_total}；已由本地求值器校验 {auto_cache_ok + user_cache_ok}（自动缓存 {auto_cache_ok} + 显式缓存校验通过 {user_cache_ok}，显式缓存含调用方传入与合计/Check 等引擎预计算值）。",
                  f"- 缺少缓存 {missing_cache}；缓存与求值不一致 {mismatch_count}；本地求值失败/差异 {eval_error_count}；未验证公式 {len(unverified_formulas)}；错误值 {len(error_values)}；循环引用 {len(cycles)}。",
                  f"- 硬编码数字/比例（魔法数）命中 {magic_count} 处；百分比尺度可疑 {pct_issue_count} 处。", ""]
        if unverified_formulas:
            lines.append("- 未由本地求值器验证的公式：" + "、".join(unverified_formulas[:30]) + (" …" if len(unverified_formulas) > 30 else ""))
        if unsupported_funcs:
            lines.append("- 本地求值器未覆盖的函数：" + "、".join(sorted(unsupported_funcs)))
        lines.append("")
        if formula_records:
            lines += ["| 工作表 | 单元格 | 公式 | 缓存值 | 缓存来源 | 审计状态 |", "| --- | --- | --- | --- | --- | --- |"]
            shown = formula_records[:160]
            for rec in shown:
                fml_disp = str(rec["formula"]).replace("|", "\\|")
                cached_disp = "—" if rec["cached"] is None else str(rec["cached"]).replace("|", "\\|")
                src = "显式缓存" if rec.get("user_value") else "自动/留空"
                lines.append(f"| {rec['sheet']} | {rec['cell']} | {fml_disp} | {cached_disp} | {src} | {rec['status']} |")
            if len(formula_records) > len(shown):
                lines.append("")
                lines.append(f"> 公式明细仅列出前 {len(shown)} 条，共 {len(formula_records)} 条；统计数字覆盖全部公式。")
            lines.append("")

        def _emit(cat_title: str, cats: Sequence[str], limit: int = 80) -> None:
            sel = [i_ for i_ in issues if i_["category"] in cats]
            if not sel:
                return
            lines.append(f"### {cat_title}")
            lines.append("")
            for it_ in sel[:limit]:
                loc = (f"{it_['sheet']}!" if it_.get("sheet") else "") + (it_.get("cell") or "")
                tag = {"error": "错误", "warning": "警告", "info": "提示"}.get(it_["severity"], it_["severity"])
                prefix = ("[" + loc + "] ") if loc else ""
                lines.append(f"- **[{tag}]** {prefix}{it_['message']}")
            if len(sel) > limit:
                lines.append(f"- …… 另有 {len(sel) - limit} 条同类问题未逐条列出（见 JSON 报告的 issues）。")
            lines.append("")

        _emit("错误值与循环引用", ("错误值", "循环引用", "公式语法", "公式引用"))
        _emit("公式缓存与未验证项", ("公式缓存", "缓存一致性", "公式求值", "公式未验证"))
        _emit("魔法数与百分比尺度", ("魔法数", "百分比尺度"))
        _emit("截断 / 换行 / 对比度 / 数字格式", ("截断/换行", "对比度", "数字格式"))
        _emit("结构问题（空表 / 表头 / 合并 / 图表 / 数据验证）", ("空表", "表头", "合并", "图表", "图表配色", "数据验证", "AIGC", "回读", "包完整性"))
        if not any(i_["severity"] in ("error", "warning") for i_ in issues):
            lines += ["### 问题清单", "", "- 未发现错误或警告。", ""]
        lines += ["## 图表清单", ""]
        if total_charts == 0:
            lines += ["- 本工作簿未包含原生图表。", ""]
        else:
            lines += ["| 工作表 | 锚点 | 类型 | 标题 | 系列数 | 分类数 | 辅助数据表 | 系列色 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
            for sh in self.sheets:
                for ch in sh.charts:
                    lines.append(f"| {sh.name} | {ch.get('anchor')} | {ch.get('kind')} | {ch.get('title') or '—'} | {len(ch.get('series') or [])} | {len(ch.get('categories') or [])} | {ch.get('helper_name') or '—'} | {', '.join(e['color'] for e in ch.get('series') or [])} |")
            lines.append("")
        lines += ["## 条件格式、数据验证与批注", ""]
        cf_lines = 0
        for sh in self.sheets:
            for rule in sh.conditionals:
                cf_lines += 1
                opt_ = rule.get("options") or {}
                extra = ""
                if rule["kind"] == "data_bar":
                    extra = f"bar_color={opt_.get('bar_color')}"
                elif rule["kind"] == "color_scale":
                    extra = f"colors={opt_.get('colors')}"
                elif rule["kind"] == "icon_set":
                    extra = f"icon_style={opt_.get('icon_style')}"
                elif rule["kind"] == "formula":
                    extra = f"formula={opt_.get('formula')}"
                elif rule["kind"] in ("cell", "text"):
                    extra = f"criteria={opt_.get('criteria')} value={opt_.get('value')}"
                lines.append(f"- 条件格式 · {sh.name} · {rule['range']} · {rule['kind']}" + (f"（{extra}）" if extra else ""))
        for sh in self.sheets:
            for vr in sh.validations:
                xl = vr.get("xl") or {}
                t_ = vr.get("type")
                if t_ == "list":
                    vals_ = xl.get("_values")
                    src = "选项=" + "/".join(str(x) for x in vals_) if isinstance(vals_, list) else f"source={xl.get('source')}"
                else:
                    src = ", ".join(f"{k}={v}" for k, v in xl.items() if k in ("criteria", "value", "minimum", "maximum"))
                lines.append(f"- 数据验证 · {sh.name} · {vr['range']} · {t_}（{src}）")
        for sh in self.sheets:
            for (r, c), cell_ in sorted(sh.cells.items()):
                if cell_.comment:
                    txt = str(cell_.comment).replace("\n", " ")
                    lines.append(f"- 批注 · {sh.name}!{fx.rc_to_cell(r + 1, c + 1)} · {txt[:80]}{'…' if len(txt) > 80 else ''}")
        if cf_lines == 0 and total_vals == 0 and total_comments == 0:
            lines.append("- 无。")
        lines.append("")
        lines += ["## openpyxl 回读校验", ""]
        if rb_summary:
            lines += ["| 工作表 | 公式(IR/回读) | 缓存核对(通过/失败) | 合并 | 图表(回读类型) | 条件格式 | 数据验证 | 冻结 | 自动筛选 | 打印方向/纸张 |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for sh in self.sheets:
                rb = rb_summary.get(sh.name) or {}
                if not rb:
                    continue
                lines.append(f"| {sh.name} | {rb.get('formulas_ir', '—')}/{rb.get('formulas_rb', '—')} | {rb.get('cache_checked', 0)}/{rb.get('cache_bad', 0)} | {rb.get('merges', '—')} | {rb.get('charts', '—')}（{', '.join(rb.get('chart_types') or []) or '—'}） | {rb.get('cond_rules', '—')} | {rb.get('validations', '—')} | {rb.get('freeze') or '—'} | {rb.get('autofilter') or '—'} | {rb.get('orientation') or '—'}/{rb.get('paper') or '—'} |")
            lines.append("")
            lines.append("回读校验覆盖：zip 可解压；openpyxl 可加载（公式模式 + data_only 缓存模式）；公式单元格逐一比对；缓存值逐一比对；合并区域集合一致；原生图表数量/类型回读；条件格式规则数、数据验证数、冻结窗格、自动筛选范围、页眉页脚/纸张方向/网格线等页面属性回读。")
        else:
            lines.append("- openpyxl 回读不可用（详见错误区）。")
        lines.append("")
        lines += ["## 未验证项与已知限制", "",
                  "1. **未在 Microsoft Excel / WPS / LibreOffice 中实际打开、重算、打印或渲染**（当前主机与设备均未安装 Office）：公式计算结果由内置求值器校验缓存、openpyxl 回读结构；Excel 打开时 fullCalcOnLoad=1 会重算，最终显示以 Office 为准。",
                  "2. **图表、条件格式、数据验证、批注、打印分页的实际 Office 呈现未验证**：仅验证了写入结构（openpyxl 可回读到图表/规则/验证）与数据引用；Pillow 预览是近似绘制，不是 Office 截图，颜色/字体/间距/数据条/图标/图表坐标轴等与真实 Excel 可能存在差异。",
                  "3. **公式求值器覆盖范围有限**：支持 SUM/AVERAGE/COUNT/COUNTA/COUNTBLANK/MIN/MAX/MEDIAN/PRODUCT/STDEV/ROUND/ROUNDUP/ROUNDDOWN/INT/TRUNC/ABS/SIGN/SQRT/POWER/MOD/EXP/LN/LOG10/LOG/PI/CEILING/FLOOR/IF/IFS/IFERROR/IFNA/AND/OR/XOR/NOT/CHOOSE/ISBLANK/ISNUMBER/ISTEXT/ISLOGICAL/ISERROR/ISNA/ISERR/SUMIF(S)/COUNTIF(S)/AVERAGEIF(S)/SUMPRODUCT/SUBTOTAL/CONCAT/CONCATENATE/LEFT/RIGHT/MID/LEN/LOWER/UPPER/TRIM/EXACT/SUBSTITUTE/REPLACE/FIND/SEARCH/VALUE；VLOOKUP/HLOOKUP/INDEX/MATCH/TEXT、日期函数、命名区域、数组公式等不在覆盖范围，相关公式的缓存不会被独立验证（若未传 value 将留空并告警）。",
                  "4. **预览是近似排版**：由同一 IR 用 Pillow 渲染，字体按本机可用字体回落（如 Noto Serif CJK SC → STSong、Microsoft YaHei → HarmonyOS Sans SC）；数据条/色阶/图标集/公式条件格式/图表为近似算法；多页长表在预览中合并为一张长图，不做真实分页。",
                  "5. **表格不是 Excel ListObject**：table() 写出的是设计化单元格区域 + 合计公式 + 自动筛选（可选），不创建结构化引用表对象；table_name 仅用于 IR/QA 标识。",
                  "6. **条件格式公式规则**：预览/QA 用相对引用平移做近似求值（支持常用函数），与 Excel 的动态数组/隐式交集语义可能不同；Excel 中的真实效果以 Excel 为准。",
                  "7. **性能与规模**：面向最多约几千行×数十列的设计化报表；超大表（used range > 24000 单元格）不铺设整页底色；整页预览渲染时间随单元格/图表数量线性增长。", ""]
        report = {"ok": not errors, "errors": errors, "warnings": warns, "info": infos, "issues": issues, "checks": checks,
                  "summary": summary, "formula_records": formula_records, "readback": rb_summary,
                  "produce_id": produce_id, "aigc": {"enabled": self.aigc, "produce_id": produce_id},
                  "counts": {"sheets": ws_count, "formulas": formula_total, "auto_cache": auto_cache_ok, "user_cache": user_cache_ok,
                             "missing_cache": missing_cache, "mismatch": mismatch_count, "cycles": len(cycles),
                             "magic_numbers": magic_count, "percent_issues": pct_issue_count, "truncation": trunc_count,
                             "contrast_fail": contrast_fail, "contrast_low": contrast_low, "tables": total_tables,
                             "charts": total_charts, "conditional_formats": total_conds, "validations": total_vals,
                             "comments": total_comments, "merges": total_merges, "unverified_formulas": len(unverified_formulas),
                             "error_values": len(error_values), "blank_refs": blank_refs},
                  "lines": lines}
        return report

    # ------------------------------------------------------------------ 构建 / 自检
    def build(self, path: Any, preview_dir: Any = None, qa: bool = True, contact_sheet: bool = True) -> dict:
        """写出 xlsx +（可选）Pillow 预览/contact sheet + QA 报告，返回摘要 dict。

        返回键：xlsx, path, previews, preview_dir, contact_sheet, pages, qa_md, qa_json, qa, sheets,
        warnings, errors, ok, formula_count, charts, tables, produce_id, size_bytes, title。
        """
        out_path = Path(path)
        if out_path.suffix.lower() != ".xlsx":
            out_path = out_path.with_suffix(".xlsx")
        if not self.sheets:
            raise ValueError("工作簿至少需要一个工作表（先调用 wb.sheet(...)）")
        ensure_dir(out_path.parent)
        self._warnings = []
        self._xl_warnings = []
        self._produce_id = None
        self._prepare()
        warnings_from_eval = list(self._eval_warnings)
        self._write_xlsx(out_path)
        report: Optional[dict] = None
        qa_md = None
        qa_json = None
        if qa:
            report = self._run_qa(out_path)
            # 与 ppt/docx 引擎及技能文档一致：默认固定输出 xlsx_qa_report.md/.json（可用 Workbook(name=...) 覆写前缀）
            report_name = self.name or "xlsx"
            title = f"{self.title or out_path.stem} · xlsx QA 报告"
            qa_md, qa_json = write_qa_report(out_path.parent, report_name, title, report["summary"], report["lines"])
            report["qa_md"] = qa_md
            report["qa_json"] = qa_json
        # 预览
        pdir = Path(preview_dir) if preview_dir is not None else (out_path.parent / (out_path.stem + "_previews"))
        preview_info: dict = {"previews": [], "pages": [], "contact_sheet": None}
        try:
            preview_info = xp.render_workbook(self, pdir, contact_sheet=bool(contact_sheet))
        except Exception as exc:
            self._warnings.append(f"预览渲染失败: {type(exc).__name__}: {exc}")
        preview_by_sheet = {p["sheet"]: p["path"] for p in preview_info.get("pages", [])}
        sheets_info: list[dict] = []
        for sh in self.sheets:
            mr, mc = sh.used_bounds()
            sheets_info.append({
                "name": sh.name, "hidden": bool(sh.hidden), "rows": max(0, mr + 1), "cols": max(0, mc + 1),
                "cells": len(sh.cells), "formulas": sum(1 for c_ in sh.cells.values() if c_.formula),
                "tables": len(sh.tables), "charts": len(sh.charts), "conditionals": len(sh.conditionals),
                "validations": len(sh.validations), "merges": len(sh.merges),
                "freeze": sh.freeze_cell, "autofilter": sh.autofilter_range,
                "preview": preview_by_sheet.get(sh.name),
            })
        all_warnings: list[str] = []
        if report is not None:
            all_warnings.extend(report["warnings"])
        for w in warnings_from_eval:
            if w not in all_warnings:
                all_warnings.append(w)
        for w in list(self._warnings) + list(self._xl_warnings):
            if w and w not in all_warnings:
                all_warnings.append(w)
        result: dict[str, Any] = {
            "xlsx": str(out_path.resolve()), "path": str(out_path.resolve()), "qa_name": (self.name or "xlsx"),
            "previews": preview_info.get("previews", []), "preview_dir": str(Path(pdir).resolve()),
            "contact_sheet": preview_info.get("contact_sheet"), "pages": preview_info.get("pages", []),
            "qa_md": qa_md, "qa_json": qa_json, "qa": report,
            "sheets": sheets_info,
            "warnings": all_warnings,
            "errors": list(report["errors"]) if report is not None else [],
            "ok": (report["ok"] if report is not None else True),
            "formula_count": sum(1 for s in self.sheets for c_ in s.cells.values() if c_.formula),
            "charts": sum(len(s.charts) for s in self.sheets),
            "tables": sum(len(s.tables) for s in self.sheets),
            "produce_id": getattr(self, "_produce_id", None),
            "size_bytes": out_path.stat().st_size,
            "title": self.title,
        }
        self._qa_report = report
        self._built_path = str(out_path.resolve())
        return result

    def check(self) -> dict:
        """运行 QA 并返回报告 dict（不覆盖目标产物）。

        若已 build 且产物仍在，直接返回最近一次 QA 报告；否则在临时目录写出一份副本做回读检查（不触碰目标文件）。
        """
        if self._qa_report is not None and self._built_path and Path(self._built_path).is_file():
            return self._qa_report
        if not self.sheets:
            raise ValueError("工作簿至少需要一个工作表")
        self._warnings = []
        self._xl_warnings = []
        self._prepare()
        # 在当前工作目录（或系统临时目录）直接写一个临时 xlsx 文件，再回读检查；
        # 不新建子目录：部分设备/沙箱环境下 mkdtemp 创建的受限目录不可写。
        import uuid
        tmp: Optional[Path] = None
        for base_dir in (os.getcwd(), tempfile.gettempdir()):
            cand = Path(base_dir) / ("guncat_xlsx_check_" + uuid.uuid4().hex[:12] + ".xlsx")
            try:
                with open(cand, "wb") as fh:
                    fh.write(b"")
                tmp = cand
                break
            except Exception:
                try:
                    cand.unlink()
                except Exception:
                    pass
        if tmp is None:
            raise RuntimeError("无法创建临时文件用于 xlsx 自检（cwd 与系统临时目录均不可写）")
        try:
            self._write_xlsx(tmp)
            report = self._run_qa(tmp)
        finally:
            try:
                tmp.unlink()
            except Exception:
                pass
        return report


# ===========================================================================
# 模块级小工具
# ===========================================================================
def _values_close(a: Any, b: Any, tol: float = 1e-6) -> bool:
    """缓存值与回读/求值结果的近似比较（数字用相对容差，其余按值比较）。"""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        fa, fb = float(a), float(b)
        return abs(fa - fb) <= tol * max(1.0, abs(fa), abs(fb))
    if a is None and b is None:
        return True
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a == b


def inspect_xlsx(path: Any) -> dict:
    """回读一个 .xlsx（openpyxl + zip，不依赖 Office）：返回结构、公式/缓存、合并、图表类型、
    条件格式、数据验证、批注、打印/AIGC 摘要。供上层工具在重启后核对 guncat_office 产物。"""
    import openpyxl
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(path))
    wb_f = openpyxl.load_workbook(str(p), data_only=False)
    wb_v = openpyxl.load_workbook(str(p), data_only=True)
    info: dict[str, Any] = {"xlsx": str(p.resolve()), "size_bytes": p.stat().st_size, "sheets": [],
                            "produce_id": None, "aigc": None, "zip_ok": False, "chart_parts": 0}
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            info["zip_ok"] = z.testzip() is None
            info["chart_parts"] = len([n for n in names if re.fullmatch(r"xl/charts/chart\d+\.xml", n)])
            if "docProps/custom.xml" in names:
                from lxml import etree
                root = etree.fromstring(z.read("docProps/custom.xml"))
                for el in root.iter():
                    if etree.QName(el).localname == "property" and el.get("name") == "AIGC":
                        payload = "".join(t.strip() for t in el.itertext() if t and t.strip())
                        info["aigc"] = json.loads(payload).get("AIGC", {})
                        info["produce_id"] = (info["aigc"] or {}).get("ProduceID")
    except Exception as exc:  # pragma: no cover
        info["zip_error"] = f"{type(exc).__name__}: {exc}"
    for name in wb_f.sheetnames:
        ws_f = wb_f[name]
        ws_v = wb_v[name]
        formulas: list[dict] = []
        for row in ws_f.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and v.startswith("="):
                    formulas.append({"cell": cell.coordinate, "formula": v, "cached": ws_v[cell.coordinate].value})
        cf_rules: list[dict] = []
        for cf in ws_f.conditional_formatting:
            for rule in cf.rules:
                cf_rules.append({"range": str(cf.sqref), "type": rule.type})
        dvs = []
        if ws_f.data_validations is not None:
            for d in ws_f.data_validations.dataValidation:
                dvs.append({"range": str(d.sqref), "type": d.type, "formula1": getattr(d, "formula1", None),
                            "formula2": getattr(d, "formula2", None)})
        comments: list[dict] = []
        for row in ws_f.iter_rows():
            for cell in row:
                cm = getattr(cell, "comment", None)
                if cm is not None and getattr(cm, "text", None):
                    comments.append({"cell": cell.coordinate, "text": cm.text})
        images = len(getattr(ws_f, "_images", []) or [])
        try:
            footer_left = ws_f.oddFooter.left.text
            footer_right = ws_f.oddFooter.right.text
        except Exception:
            footer_left = footer_right = None
        info["sheets"].append({
            "name": name, "state": ws_f.sheet_state, "max_row": ws_f.max_row, "max_column": ws_f.max_column,
            "formula_count": len(formulas), "formulas": formulas[:300],
            "merged": [str(r) for r in ws_f.merged_cells.ranges],
            "charts": [type(c).__name__ for c in (getattr(ws_f, "_charts", []) or [])],
            "conditional_formats": cf_rules, "validations": dvs, "comments": comments, "images": images,
            "freeze_panes": ws_f.freeze_panes,
            "auto_filter": (str(ws_f.auto_filter.ref) if ws_f.auto_filter is not None and ws_f.auto_filter.ref else None),
            "orientation": ws_f.page_setup.orientation, "paper_size": ws_f.page_setup.paperSize,
            "show_gridlines": ws_f.sheet_view.showGridLines,
            "footer_left": footer_left, "footer_right": footer_right,
        })
    info["sheet_count"] = len(wb_f.sheetnames)
    info["formula_count"] = sum(s["formula_count"] for s in info["sheets"])
    info["chart_count"] = sum(len(s["charts"]) for s in info["sheets"])
    return info


__all__ = ["Workbook", "Sheet", "Cell", "NUM_FORMATS", "ICON_STYLES", "numfmt", "ensure_contrast", "inspect_xlsx", "__version__"]

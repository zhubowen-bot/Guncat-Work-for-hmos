# -*- coding: utf-8 -*-
"""guncat_office.ppt — Guncat Office Studio v4 的 PPT 场景图引擎。

设计目标
--------
* 给 coding agent 一套稳定的 "场景图" API：Deck / Slide / ShapeRef，坐标以 pt 为单位，
  960 x 540 画布（16:9），自由拼出非模板化的高端页面；
* 输出原生可编辑的 .pptx：文字、形状、连接线、多边形、图片、GIF、表格、矢量图表全部是
  PowerPoint 原生对象；文字带运行级字体/字号/颜色/粗斜体/字距，并设置 a:ea 中文字体；
* 同一份 IR 用 Pillow 渲染 1920 x 1080 近似预览 PNG、联系表与 QA 报告；
* 动画/转场：在 build() 结束前通过 guncat_office.ppt_motion.apply_motion(prs, specs)
  写入（未安装该模块或写入异常时降级为无动画版本并在 warnings 中说明，不使 build 失败）；
* AIGC：由应用设置「AI生成标识」总开关控制（默认关闭）；打开时每页左下角写可见 "AI生成" 小字，
  并用 core.stamp_ooxml 写入 docProps/custom.xml，关闭时产物不带任何标识。

最小示例::

    from guncat_office import Deck
    deck = Deck(title="Launch", theme="midnight-cinema", author="Guncat")
    s = deck.slide("Cover", transition="morph", notes="开场 15 秒")
    s.rect("bg", 0, 0, 960, 540, gradient=["#0B0E13", "#1B2432"], gradient_angle=115)
    s.text("title", 64, 170, 700, 96, "让想法成为现场", size=60, bold=True, font="Noto Serif CJK SC")
    s.icon("dot", 64, 300, 20, color="accent")
    s.anim("title", "fade", trigger="after", delay=150, duration=800)
    out = deck.build("out/deck.pptx", preview_dir="out/previews")

说明：预览是 Pillow 基于同一 IR 的近似排版，不是 PowerPoint/WPS 真实渲染；本项目不调用
COM / LibreOffice，也不声称已在真实 PowerPoint/WPS 中验证。动效 XML 由 ppt_motion 负责。
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from lxml import etree
from pptx import Presentation
from pptx.util import Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.oxml.ns import qn
from pptx.oxml import parse_xml

from .core import (
    DESIGN_W, DESIGN_H, AIGC_LABEL, Theme, get_theme, ensure_dir, normalize_color,
    contrast_ratio, readable_on, hex_to_rgb, rgb_to_hex, mix, lighten, darken,
    has_cjk, line_width_pt, prepare_image, make_contact_sheet, stamp_ooxml,
    write_qa_report, new_produce_id, resolve_aigc,
    is_latin_family as _is_latin_family, preview_latin_family,
)
from . import ppt_preview as _pv
from . import icons as _icons

__all__ = ["Deck", "Slide", "ShapeRef", "inspect_pptx", "CHART_KINDS", "ANIM_EFFECTS"]

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"

CHART_KINDS = ("bar", "hbar", "line", "area", "donut", "pie")
ANIM_EFFECTS = (
    "appear", "fade", "flyIn", "wipe", "splitIn", "bounce", "flipIn", "zoom", "pulse",
    "spin", "grow", "teeter", "disappear", "fadeOut", "flyOut", "wipeOut", "shrink",
    "zoomOut", "motionPath",
)

_NO_STYLE_GUID = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"

_DASH_PRESET = {
    "dash": "dash", "round_dot": "sysDot", "dot": "sysDot", "square_dot": "sysDash",
    "dash_dot": "dashDot", "long_dash": "lgDash", "long_dash_dot": "lgDashDot",
    "sys_dash": "sysDash", "sys_dot": "sysDot", "sys_dash_dot": "sysDashDot",
}
_DASH_ALIASES = {
    "dash": "dash", "dashed": "dash", "dot": "round_dot", "dotted": "round_dot",
    "round-dot": "round_dot", "round_dot": "round_dot", "rounddot": "round_dot",
    "square-dot": "square_dot", "square_dot": "square_dot", "squaredot": "square_dot",
    "dash-dot": "dash_dot", "dash_dot": "dash_dot", "dashdot": "dash_dot",
    "long-dash": "long_dash", "long_dash": "long_dash", "longdash": "long_dash",
    "long-dash-dot": "long_dash_dot", "long_dash_dot": "long_dash_dot",
    "longdashdot": "long_dash_dot", "sys-dash": "sys_dash", "sys_dash": "sys_dash",
    "sys-dot": "sys_dot", "sys_dot": "sys_dot", "sys-dash-dot": "sys_dash_dot",
    "sys_dash_dot": "sys_dash_dot", "solid": "solid", "none": "solid", "": "solid",
}
_DASH_TO_MSO = {
    "dash": "DASH", "round_dot": "ROUND_DOT", "dot": "ROUND_DOT", "square_dot": "SQUARE_DOT",
    "dash_dot": "DASH_DOT", "long_dash": "LONG_DASH", "long_dash_dot": "LONG_DASH_DOT",
    "sys_dash": "DASH", "sys_dot": "ROUND_DOT", "sys_dash_dot": "DASH_DOT",
}


# ===========================================================================
# 通用小工具
# ===========================================================================
def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _num(v: Any, what: str = "value") -> float:
    try:
        f = float(v)
    except Exception as exc:
        raise TypeError(f"{what} must be a number, got {v!r}") from exc
    if not math.isfinite(f):
        raise ValueError(f"{what} must be finite, got {v!r}")
    return f


def _resolve_color(value: Any, theme: Theme, default: Optional[str] = None) -> Optional[str]:
    """主题 token 或 HEX -> 6 位大写 HEX；未知名称给出清晰报错。"""
    if value is None:
        value = default
    if value is None:
        return None
    if isinstance(value, str):
        s = value.strip()
        if s in theme.palette:
            return theme.palette[s]
        try:
            return normalize_color(s)
        except Exception:
            pass
    raise ValueError(
        f"unknown color {value!r}: use a hex value like '#C94B2E' or a theme token "
        f"({', '.join(sorted(theme.palette))})"
    )


def _preview_family(family: str, text: str, theme: Theme) -> str:
    """预览/测量实际使用的字体族：拉丁字体不含 CJK 字形时回退主题正文字体。"""
    fam = str(family or theme.f("body"))
    if has_cjk(text) and _is_latin_family(fam):
        return theme.f("body")
    return fam


def _measure(text: str, family: str, theme: Theme, size: float, bold: bool = False,
             tracking: float = 0.0) -> float:
    if not text:
        return 0.0
    fam = _preview_family(family, text, theme)
    return line_width_pt(text, fam, float(size), bold, float(tracking or 0.0))


def _norm_dash(dash: Any) -> Optional[str]:
    if dash is None:
        return None
    if isinstance(dash, str):
        key = dash.strip().lower().replace(" ", "_")
        canon = _DASH_ALIASES.get(key, _DASH_ALIASES.get(key.replace("_", "-"), None))
        if canon is None:
            raise ValueError(f"unknown dash style {dash!r}; use dash/dot/square_dot/dash_dot/long_dash/long_dash_dot/sys_dash")
        return None if canon == "solid" else canon
    if isinstance(dash, (list, tuple)):
        return [float(v) for v in dash]
    raise TypeError(f"dash must be a string, list or None, got {dash!r}")


def _line_spec(color: Any, width: float, dash: Any, opacity: float, theme: Theme) -> Optional[dict]:
    if color is None:
        return None
    w = _num(width, "line width")
    if w <= 0:
        raise ValueError("line width must be > 0")
    return {"color": _resolve_color(color, theme), "width": w, "dash": _norm_dash(dash),
            "opacity": _clamp(_num(opacity, "line opacity"), 0.0, 1.0)}


def _norm_fill(fill: Any, gradient: Any, angle: float, theme: Theme, opacity: float = 1.0) -> Optional[dict]:
    """把 fill / gradient 规范成 {'type':'solid',...} 或 {'type':'gradient','stops':[(pos,hex,opacity)],'angle':deg}。"""
    op = _clamp(_num(opacity, "opacity"), 0.0, 1.0)
    if gradient is not None:
        ang = float(angle or 0.0)
        raw: Any = gradient
        if isinstance(gradient, dict):
            raw = gradient.get("stops", gradient.get("colors"))
            ang = float(gradient.get("angle", ang))
            if raw is None:
                raise ValueError("gradient dict must contain 'stops' or 'colors'")
        if isinstance(raw, (str, tuple)) or not isinstance(raw, Iterable):
            raw = list(raw) if isinstance(raw, (str, tuple)) else [raw]
        raw = list(raw)
        if not raw:
            raise ValueError("gradient requires at least one color stop")
        stops: list[tuple[float, str, float]] = []
        n = len(raw)
        for i, st in enumerate(raw):
            pos: Optional[float] = None
            color: Any = None
            sop = 1.0
            if isinstance(st, str):
                color = st
            elif isinstance(st, dict):
                color = st.get("color")
                if "pos" in st:
                    pos = float(st["pos"])
                sop = float(st.get("opacity", 1.0))
            elif isinstance(st, (list, tuple)):
                vals = list(st)
                if vals and isinstance(vals[0], (int, float)) and not isinstance(vals[0], bool):
                    pos = float(vals[0]); color = vals[1] if len(vals) > 1 else None
                    if len(vals) > 2:
                        sop = float(vals[2])
                else:
                    color = vals[0] if vals else None
                    if len(vals) > 1 and isinstance(vals[1], (int, float)):
                        pos = float(vals[1])
                    if len(vals) > 2:
                        sop = float(vals[2])
            else:
                raise TypeError(f"unsupported gradient stop {st!r}")
            if pos is None:
                pos = (i / (n - 1)) if n > 1 else 0.0
            stops.append((pos, _resolve_color(color, theme) or "000000", _clamp(sop * op, 0.0, 1.0)))
        if all(s[0] <= 1.0 for s in stops) and any(s[0] > 1.0 for s in stops) is False:
            pass
        if any(s[0] > 1.0 for s in stops):
            stops = [(p / 100.0, c, a) for p, c, a in stops]
        stops = sorted([(_clamp(p, 0.0, 1.0), c, a) for p, c, a in stops], key=lambda s: s[0])
        if len(stops) == 1:
            return {"type": "solid", "color": stops[0][1], "opacity": stops[0][2]}
        return {"type": "gradient", "angle": ang % 360.0, "stops": stops}
    if fill is None:
        return None
    if isinstance(fill, dict) and fill.get("type") in ("solid", "gradient"):
        # 已规范化的 fill 规范直接透传（可乘 opacity）
        if fill["type"] == "solid":
            return {"type": "solid", "color": _resolve_color(fill["color"], theme), "opacity": _clamp(float(fill.get("opacity", 1.0)) * op, 0.0, 1.0)}
        return _norm_fill(None, fill, float(fill.get("angle", 0.0)), theme, op)
    return {"type": "solid", "color": _resolve_color(fill, theme), "opacity": op}


def _shadow_spec(shadow: Any, theme: Theme) -> Optional[dict]:
    if not shadow:
        return None
    base = {"blur": 14.0, "dist": 4.0, "dir": 90.0, "color": "000000", "opacity": 0.16}
    if isinstance(shadow, dict):
        base.update(shadow)
    base["blur"] = max(0.0, float(base["blur"]))
    base["dist"] = float(base["dist"])
    base["dir"] = float(base["dir"]) % 360.0
    base["color"] = _resolve_color(base["color"], theme)
    base["opacity"] = _clamp(float(base["opacity"]), 0.0, 1.0)
    return base


def _parse_points(points: Any, min_count: int = 2, what: str = "points") -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    try:
        it = list(points)
    except Exception as exc:
        raise TypeError(f"{what} must be a sequence of (x, y) pairs") from exc
    for p in it:
        if isinstance(p, dict):
            if "x" not in p or "y" not in p:
                raise ValueError(f"{what} dict point needs x and y: {p!r}")
            out.append((_num(p["x"], what), _num(p["y"], what)))
        else:
            try:
                x, y = p[0], p[1]
            except Exception as exc:
                raise ValueError(f"{what} items must be (x, y) pairs, got {p!r}") from exc
            out.append((_num(x, what), _num(y, what)))
    if len(out) < min_count:
        raise ValueError(f"{what} requires at least {min_count} points, got {len(out)}")
    return out


def _normalize_spans(spans: Any, defaults: dict, theme: Theme) -> list[list[dict]]:
    """把 rich spans（(text, overrides) 元组或带 text 的 dict）规范成段落列表。"""
    paras: list[list[dict]] = [[]]
    if spans is None:
        spans = [("", {})]
    if isinstance(spans, (str, dict)):
        spans = [spans]
    for sp in spans:
        if isinstance(sp, str):
            text, ov = sp, {}
        elif isinstance(sp, dict):
            ov = dict(sp)
            text = ov.pop("text", "")
        else:
            try:
                text = sp[0]
                ov = dict(sp[1] or {}) if len(sp) > 1 else {}
            except Exception as exc:
                raise TypeError(f"unsupported span {sp!r}; use (text, overrides) or dict with 'text'") from exc
        text = "" if text is None else str(text)
        size = float(ov.get("size", defaults["size"]))
        if size <= 0:
            raise ValueError(f"span size must be > 0, got {size}")
        color = _resolve_color(ov.get("color", defaults["color"]), theme, default=defaults["color"])
        family = str(ov.get("font") or defaults["font"] or theme.f("body"))
        bold = bool(ov.get("bold", defaults.get("bold", False)))
        italic = bool(ov.get("italic", defaults.get("italic", False)))
        tracking = float(ov.get("tracking", defaults.get("tracking", 0.0)) or 0.0)
        opacity = _clamp(float(ov.get("opacity", defaults.get("opacity", 1.0))), 0.0, 1.0)
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i > 0:
                paras.append([])
            if part == "":
                continue
            fam = _preview_family(family, part, theme)
            paras[-1].append({"text": part, "size": size, "color": color, "bold": bold,
                              "italic": italic, "font": fam, "ooxml_font": family,
                              "tracking": tracking, "opacity": opacity})
    return paras


def _scale_paras(paras: Sequence[Sequence[dict]], factor: float) -> list[list[dict]]:
    out: list[list[dict]] = []
    for p in paras:
        row = []
        for r in p:
            rr = dict(r)
            rr["size"] = float(r["size"]) * factor
            rr["tracking"] = float(r.get("tracking", 0.0)) * factor
            row.append(rr)
        out.append(row)
    return out


def _layout_with_fit(paras: list[list[dict]], w: float, h: float, align: str, valign: str,
                     ls: float, base_size: float, fit: bool):
    """返回 (scaled_paras, layout, scale, fit_applied)。fit=True 时自动寻找最大可容纳缩放比（下限 0.5），
    绝不静默缩字：fit=False 时保持字号，由 QA 报告溢出。"""
    base = copy.deepcopy(paras)
    layout = _pv.layout_text(base, w, h, align, valign, ls, base_size)
    if not fit or (layout["fits_h"] and layout["fits_w"]):
        return base, layout, 1.0, False
    lo, hi = 0.5, 1.0
    best = None
    for _ in range(14):
        mid = (lo + hi) / 2.0
        cand = _scale_paras(paras, mid)
        lay = _pv.layout_text(cand, w, h, align, valign, ls, base_size * mid)
        if lay["fits_h"] and lay["fits_w"]:
            best = (cand, lay, mid)
            lo = mid
        else:
            hi = mid
    if best is None:
        cand = _scale_paras(paras, 0.5)
        lay = _pv.layout_text(cand, w, h, align, valign, ls, base_size * 0.5)
        return cand, lay, 0.5, True
    return best[0], best[1], best[2], True


# ===========================================================================
# ShapeRef
# ===========================================================================
class ShapeRef:
    """场景图中的一个图元引用（由 Slide 的绘制方法返回，可用于动画与查询）。"""

    def __init__(self, slide: "Slide", name: str, kind: str, x: float, y: float, w: float, h: float,
                 meta: Optional[dict] = None, shape: Any = None, shape_id: Optional[int] = None):
        self.slide = slide
        self.name = name
        self.kind = kind
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.meta = meta if meta is not None else {}
        self.shape = shape
        self.shape_id = shape_id

    @property
    def id(self) -> Optional[int]:
        """PPTX 内真实 shape id（build 之后才可用）。"""
        return self.shape_id

    @property
    def left(self) -> float:
        return self.x

    @property
    def top(self) -> float:
        return self.y

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def bbox(self) -> tuple[float, float, float, float]:
        return self.x, self.y, self.x + self.w, self.y + self.h

    def anim(self, effect: str = "fade", trigger: str = "after", delay: float = 0,
             duration: float = 500, **kwargs: Any) -> "ShapeRef":
        """给本图元添加动画（等价于 slide.anim(self, ...)），返回自身便于链式调用。"""
        self.slide.anim(self, effect=effect, trigger=trigger, delay=delay, duration=duration, **kwargs)
        return self

    def bleed_ok(self) -> "ShapeRef":
        """标记为有意出血：QA 不再对越界发出警告（仅允许超出画布最多 2pt 以外时生效）。"""
        self.meta["bleed_ok"] = True
        return self

    def __repr__(self) -> str:
        return f"<ShapeRef {self.name!r} kind={self.kind} id={self.shape_id}>"


# ===========================================================================
# Slide
# ===========================================================================
_VALIGN = {"top": "top", "middle": "middle", "center": "middle", "bottom": "bottom"}
_ALIGN = {"left": "left", "center": "center", "right": "right", "justify": "justify", "justified": "justify"}


class Slide:
    """一页幻灯片：坐标原点左上，画布 960 x 540 pt（可由 Deck.width/height 覆写）。"""

    def __init__(self, deck: "Deck", index: int, name: str = "", transition: Any = None,
                 transition_ms: float = 800, auto_ms: float = 0, notes: str = "", notes_title: str = ""):
        self.deck = deck
        self.theme: Theme = deck.theme
        self.index = index
        self.name = str(name) if name else f"Slide {index:02d}"
        self.width = deck.width
        self.height = deck.height
        self.shapes: list[ShapeRef] = []
        self._by_name: dict[str, list[ShapeRef]] = {}
        self._animations: list[dict] = []
        self._transition_spec: Optional[dict] = None
        self._auto_ms = float(auto_ms or 0)
        self._notes_text = str(notes or "")
        self._notes_title = str(notes_title or "")
        self._footer_added = False
        if transition is not None:
            if isinstance(transition, dict):
                self.transition(transition, auto_ms=(auto_ms if auto_ms else None))
            else:
                self.transition(transition, duration_ms=transition_ms, auto_ms=(auto_ms if auto_ms else None))
        elif auto_ms:
            self._transition_spec = {"effect": "cut", "durationMs": 0, "advanceAfterMs": int(round(self._auto_ms))}

    # ---- 内部注册 ---------------------------------------------------------
    def _register(self, name: str, kind: str, x: float, y: float, w: float, h: float,
                  meta: Optional[dict] = None) -> ShapeRef:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("shape name must be a non-empty string")
        ref = ShapeRef(self, name=name, kind=kind, x=float(x), y=float(y), w=float(w), h=float(h), meta=meta or {})
        self.shapes.append(ref)
        self._by_name.setdefault(name, []).append(ref)
        return ref

    def resolve(self, target: Any) -> ShapeRef:
        """把 ShapeRef / 名称 / shape id 解析为本页唯一的 ShapeRef。"""
        if isinstance(target, ShapeRef):
            if target.slide is not self:
                raise ValueError(f"ShapeRef {target.name!r} belongs to another slide")
            return target
        if isinstance(target, dict) and "name" in target:
            target = target["name"]
        if isinstance(target, int) and not isinstance(target, bool):
            hits = [r for r in self.shapes if r.shape_id == target]
            if len(hits) == 1:
                return hits[0]
            raise KeyError(f"no shape with id {target} on slide {self.index}")
        if isinstance(target, str):
            hits = self._by_name.get(target, [])
            if not hits:
                near = difflib.get_close_matches(target, list(self._by_name), n=3)
                hint = ("; did you mean: " + ", ".join(near)) if near else ""
                raise KeyError(f"no shape named {target!r} on slide {self.index}{hint}")
            if len(hits) > 1:
                raise ValueError(f"shape name {target!r} is duplicated on slide {self.index}; rename or pass a ShapeRef")
            return hits[0]
        raise TypeError(f"unsupported target {target!r}; pass a ShapeRef, shape name or shape id")

    # ---- 文本 -------------------------------------------------------------
    def text(self, name: str, x: float, y: float, w: float, h: float, text: Any, size: float = 18,
             color: Any = None, font: Optional[str] = None, bold: bool = False, italic: bool = False,
             align: str = "left", valign: str = "top", line_spacing: float = 1.18,
             tracking: float = 0.0, opacity: float = 1.0, fit: bool = False) -> ShapeRef:
        """普通文本框（单个样式，支持 \n 分段）。align: left/center/right/justify；valign: top/middle/bottom。

        fit=False（默认）保持字号，溢出由 QA 报告；fit=True 时按实测自动缩小字号（下限 50%）并在 meta.fit_scale 记录。
        """
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("text box width/height must be >= 0")
        size = _num(size, "size")
        if size <= 0:
            raise ValueError("size must be > 0")
        defaults = {"size": size, "color": _resolve_color(color, self.theme, default=self.theme.c("ink")),
                    "font": font or self.theme.f("body"), "bold": bool(bold), "italic": bool(italic),
                    "tracking": float(tracking or 0.0), "opacity": _clamp(float(opacity), 0.0, 1.0)}
        paras = _normalize_spans([(text, {})], defaults, self.theme)
        return self._make_text("text", name, x, y, w, h, paras, align, valign, line_spacing, size, fit)

    def rich(self, name: str, x: float, y: float, w: float, h: float, spans: Any, size: float = 18,
             color: Any = None, font: Optional[str] = None, line_spacing: float = 1.18,
             align: str = "left", valign: str = "top", bold: bool = False, italic: bool = False,
             tracking: float = 0.0, opacity: float = 1.0, fit: bool = False) -> ShapeRef:
        """富文本：spans 可为 [(text, {overrides}), ...] 或 [{'text':.., 'color':.., 'bold':.., 'size':.., 'font':..}]。

        overrides 支持 color/bold/italic/size/font/tracking/opacity；span 文本中的 \n 开启新段落。
        """
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("text box width/height must be >= 0")
        size = _num(size, "size")
        if size <= 0:
            raise ValueError("size must be > 0")
        defaults = {"size": size, "color": _resolve_color(color, self.theme, default=self.theme.c("ink")),
                    "font": font or self.theme.f("body"), "bold": bool(bold), "italic": bool(italic),
                    "tracking": float(tracking or 0.0), "opacity": _clamp(float(opacity), 0.0, 1.0)}
        paras = _normalize_spans(spans, defaults, self.theme)
        return self._make_text("rich", name, x, y, w, h, paras, align, valign, line_spacing, size, fit)

    def _make_text(self, kind: str, name: str, x: float, y: float, w: float, h: float,
                   paras: list[list[dict]], align: str, valign: str, line_spacing: float,
                   base_size: float, fit: bool) -> ShapeRef:
        al = _ALIGN.get(str(align or "left").lower())
        if al is None:
            raise ValueError(f"unknown align {align!r}; use left/center/right/justify")
        va = _VALIGN.get(str(valign or "top").lower())
        if va is None:
            raise ValueError(f"unknown valign {valign!r}; use top/middle/bottom")
        ls = _num(line_spacing, "line_spacing")
        if ls <= 0.3:
            raise ValueError("line_spacing must be > 0.3")
        scaled, layout, scale, fit_applied = _layout_with_fit(paras, w, h, al, va, ls, base_size, bool(fit))
        meta = {
            "layout": layout, "fit": bool(fit), "fit_scale": round(float(scale), 4),
            "fit_applied": bool(fit_applied), "base_size": float(base_size),
            "plain": "\n".join("".join(t for _ri, t in seg) for seg in [ln for p in layout["paras"] for ln in p["lines"]]),
        }
        return self._register(name, kind, x, y, w, h, meta)

    # ---- 基础形状 ---------------------------------------------------------
    def rect(self, name: str, x: float, y: float, w: float, h: float, fill: Any = None, line: Any = None,
             line_width: float = 0.75, radius: float = 0, opacity: float = 1.0, dash: Any = None,
             gradient: Any = None, gradient_angle: float = 0, shadow: Any = False) -> ShapeRef:
        """矩形；radius>0 时为圆角矩形（半径 pt，自动夹紧到短边一半）。fill/line 可传主题 token 或 HEX；
        gradient 支持 [c1, c2]、[(pos, color[, opacity]), ...] 或 {'stops': [...], 'angle': deg}；opacity 作用于填充。"""
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("rect width/height must be >= 0")
        r = max(0.0, _num(radius, "radius"))
        geom = "round" if r > 0.01 else "rect"
        if geom == "round":
            r = min(r, min(w, h) / 2.0) if min(w, h) > 0 else 0.0
        fill_spec = _norm_fill(fill, gradient, gradient_angle, self.theme, opacity)
        line_spec = _line_spec(line, line_width, dash, 1.0, self.theme) if line is not None else None
        meta = {"geom": geom, "radius": r, "fill": fill_spec, "line": line_spec,
                "shadow": _shadow_spec(shadow, self.theme)}
        return self._register(name, "shape", x, y, w, h, meta)

    def round_rect(self, name: str, x: float, y: float, w: float, h: float, fill: Any = None, line: Any = None,
                   line_width: float = 0.75, radius: float = 10, opacity: float = 1.0, dash: Any = None,
                   gradient: Any = None, gradient_angle: float = 0, shadow: Any = False) -> ShapeRef:
        """圆角矩形（radius 单位 pt）。"""
        return self.rect(name, x, y, w, h, fill=fill, line=line, line_width=line_width, radius=radius,
                         opacity=opacity, dash=dash, gradient=gradient, gradient_angle=gradient_angle, shadow=shadow)

    def pill(self, name: str, x: float, y: float, w: float, h: float, fill: Any = None, line: Any = None,
             line_width: float = 0.75, opacity: float = 1.0, dash: Any = None, gradient: Any = None,
             gradient_angle: float = 0, shadow: Any = False) -> ShapeRef:
        """胶囊形（圆角半径 = 短边一半）。"""
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("pill width/height must be >= 0")
        r = min(w, h) / 2.0
        fill_spec = _norm_fill(fill, gradient, gradient_angle, self.theme, opacity)
        line_spec = _line_spec(line, line_width, dash, 1.0, self.theme) if line is not None else None
        meta = {"geom": "round", "radius": r, "fill": fill_spec, "line": line_spec,
                "shadow": _shadow_spec(shadow, self.theme)}
        return self._register(name, "shape", x, y, w, h, meta)

    def ellipse(self, name: str, x: float, y: float, w: float, h: float, fill: Any = None, line: Any = None,
                line_width: float = 0.75, opacity: float = 1.0, dash: Any = None, gradient: Any = None,
                gradient_angle: float = 0, shadow: Any = False) -> ShapeRef:
        """椭圆 / 圆。"""
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("ellipse width/height must be >= 0")
        fill_spec = _norm_fill(fill, gradient, gradient_angle, self.theme, opacity)
        line_spec = _line_spec(line, line_width, dash, 1.0, self.theme) if line is not None else None
        meta = {"geom": "ellipse", "fill": fill_spec, "line": line_spec,
                "shadow": _shadow_spec(shadow, self.theme)}
        return self._register(name, "shape", x, y, w, h, meta)

    def line(self, name: str, x1: float, y1: float, x2: float, y2: float, color: Any = None,
             width: float = 1.0, dash: Any = None, begin_arrow: bool = False, end_arrow: bool = False,
             opacity: float = 1.0) -> ShapeRef:
        """直线（连接线，可选首尾箭头）；color 默认主题 ink。"""
        x1, y1, x2, y2 = _num(x1, "x1"), _num(y1, "y1"), _num(x2, "x2"), _num(y2, "y2")
        col = _resolve_color(color, self.theme, default=self.theme.c("ink"))
        ln = _line_spec(col, width, dash, opacity, self.theme)
        meta = {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "line": ln,
                "begin_arrow": bool(begin_arrow), "end_arrow": bool(end_arrow)}
        return self._register(name, "line", min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), meta)

    def polygon(self, name: str, points: Any, fill: Any = None, line: Any = None, line_width: float = 0.75,
                opacity: float = 1.0, gradient: Any = None, gradient_angle: float = 0, shadow: Any = False) -> ShapeRef:
        """闭合多边形（原生 freeform）。fill 与 line 都省略时默认用主题 accent 填充；opacity 作用于填充。"""
        pts = _parse_points(points, 3, "polygon points")
        if fill is None and gradient is None and line is None:
            fill = self.theme.c("accent")
        fill_spec = _norm_fill(fill, gradient, gradient_angle, self.theme, opacity)
        line_spec = _line_spec(line, line_width, None, 1.0, self.theme) if line is not None else None
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        meta = {"points": pts, "fill": fill_spec, "line": line_spec, "close": True,
                "begin_arrow": False, "end_arrow": False, "shadow": _shadow_spec(shadow, self.theme)}
        return self._register(name, "polygon", min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys), meta)

    def polyline(self, name: str, points: Any, color: Any = None, width: float = 1.5, dash: Any = None,
                 opacity: float = 1.0, close: bool = False, fill: Any = None, begin_arrow: bool = False,
                 end_arrow: bool = False) -> ShapeRef:
        """折线 / 折线轮廓（原生 freeform，不自动平滑）。close=True 或提供 fill 时闭合；fill 与线共用 opacity。"""
        pts = _parse_points(points, 2, "polyline points")
        col = _resolve_color(color, self.theme, default=self.theme.c("ink"))
        op = _clamp(_num(opacity, "opacity"), 0.0, 1.0)
        ln = _line_spec(col, width, dash, op, self.theme)
        fill_spec = {"type": "solid", "color": _resolve_color(fill, self.theme), "opacity": op} if fill is not None else None
        closed = bool(close) or fill_spec is not None
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        meta = {"points": pts, "fill": fill_spec, "line": ln, "close": closed,
                "begin_arrow": bool(begin_arrow), "end_arrow": bool(end_arrow), "shadow": None}
        return self._register(name, "polyline", min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys), meta)

    # ---- 图标 / 图片 / GIF -------------------------------------------------
    def icon(self, name: str, x: float, y: float, size: float = 24, color: Any = None, stroke: float = 1.5,
             opacity: float = 1.0, shape_name: Optional[str] = None) -> ShapeRef:
        """内置线性图标（见 guncat_office.icons.list_icons()）。以 4x 超采样 PNG 嵌入并缓存，按 size pt 正方形放置。

        name 为图标名（如 'rocket'）；默认图形名 = 图标名，同一页重复使用同名图标时自动追加 #2/#3 避免重名。
        需要稳定可引用的图形名（动画/Morph）时传 shape_name='my_icon'。
        """
        x, y, size = _num(x, "x"), _num(y, "y"), _num(size, "size")
        if size <= 0:
            raise ValueError("icon size must be > 0")
        col = _resolve_color(color, self.theme, default=self.theme.c("ink"))
        px = int(_clamp(round(size * 4.0), 64, 1024))
        png = _icons.icon_png(name, color=col, px=px, stroke=float(stroke), opacity=float(opacity))
        meta = {"png": png, "icon": str(name), "color": col, "stroke": float(stroke), "opacity": 1.0,
                "px": px}
        base = str(shape_name) if shape_name else str(name)
        final = base
        if not shape_name:
            k = 2
            while final in self._by_name:
                final = f"{base}#{k}"
                k += 1
        return self._register(final, "icon", x, y, size, size, meta)

    def image(self, name: str, src: Any, x: float, y: float, w: float, h: float, fit: str = "cover",
              radius: float = 0, grayscale: bool = False, duotone: Any = None, tint: Any = None,
              overlay: Any = None, blur: float = 0, grain: float = 0, border_color: Any = None,
              border_px: int = 0, opacity: float = 1.0) -> ShapeRef:
        """图片。静态图在 build 时由 core.prepare_image 按目标 2x 像素预处理后嵌入（圆角/灰度/双色调/叠色/模糊/颗粒/描边）。

        源为 .gif 时以原始字节嵌入（保留动画），预览取首帧拉伸到 w x h；其余 fit/radius 等参数对 GIF 不生效
        （仅 opacity 生效）。源文件不存在立即抛 FileNotFoundError；源在 build 前被删除/损坏时 QA 记为 error。
        """
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w < 0 or h < 0:
            raise ValueError("image width/height must be >= 0")
        src_p = Path(str(src))
        if not src_p.is_file():
            raise FileNotFoundError(f"image not found: {src}")
        is_gif = src_p.suffix.lower() == ".gif"
        if fit not in ("cover", "contain", "stretch"):
            raise ValueError("fit must be 'cover', 'contain' or 'stretch'")
        meta = {"src": str(src_p), "is_gif": is_gif, "fit": fit, "radius": max(0.0, _num(radius, "radius")),
                "grayscale": bool(grayscale), "duotone": list(duotone) if duotone else None,
                "tint": list(tint) if tint else None, "overlay": list(overlay) if overlay else None,
                "blur": max(0.0, _num(blur, "blur")), "grain": max(0.0, _num(grain, "grain")),
                "border_color": _resolve_color(border_color, self.theme) if border_color else None,
                "border_px": int(max(0, border_px or 0)), "opacity": _clamp(_num(opacity, "opacity"), 0.0, 1.0),
                "loop": True, "autoplay": True}
        return self._register(name, "image", x, y, w, h, meta)

    def gif(self, name: str, src: Any, x: float = 0, y: float = 0, w: float = 960, h: float = 540,
            loop: bool = True, autoplay: bool = True) -> ShapeRef:
        """动态 GIF：默认满版 960x540（建议源为 960x540 或 16:9）。原始 GIF 字节嵌入 PPTX，放映时自动播放。

        loop/autoplay 仅作为播放语义记录（QA 报告/IR）；PPTX 中 GIF 的循环遵循 GIF 自身 loop 与播放器行为。
        预览取首帧；如需"GIF 上叠加暗色渐层 + 文案"，先放 gif()，再放半透明 rect()/text() 即可。
        """
        ref = self.image(name, src, x, y, w, h, fit="stretch")
        ref.kind = "gif"
        ref.meta["loop"] = bool(loop)
        ref.meta["autoplay"] = bool(autoplay)
        return ref

    # ---- 表格 -------------------------------------------------------------
    def table(self, name: str, headers: Any, rows: Any, x: float, y: float, w: float, h: float,
              col_widths: Optional[Sequence[float]] = None, font_size: float = 12,
              header_fill: Any = None, header_color: Any = None, band: bool = False,
              align: Any = None, *, header_size: Optional[float] = None, text_color: Any = None,
              band_fill: Any = None, body_fill: Any = None, border_color: Any = None,
              border_width: float = 0.75, rule_color: Any = None, rule_width: float = 0.6,
              outer_border: bool = False, header_height: Optional[float] = None,
              row_height: Optional[float] = None, row_heights: Optional[Sequence[float]] = None,
              pad_x: float = 7.0, pad_y: float = 4.0, header_bold: bool = True,
              first_col_bold: bool = False, font: Optional[str] = None,
              header_font: Optional[str] = None, line_spacing: float = 1.16) -> ShapeRef:
        """原生可编辑表格。headers 可为空（无表头）；rows 为二维列表；单元格可为 str/数字或
        {'text','color','bold','size','align','fill','font'}。

        col_widths: None=等宽，或权重列表（按比例铺满 w）。行高：header_height/row_height/row_heights
        省略时自动分配；表格总高 = header_h + 各行高。align: None=首列左对齐、数值列右对齐，或单值/逐列列表。
        border_color 画横向分隔与表头底线；rule_color 画列间竖线；outer_border 画外框。
        """
        x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
        if w <= 0 or h <= 0:
            raise ValueError("table width/height must be > 0")
        header_list = [] if headers is None else list(headers)
        has_header = len(header_list) > 0
        row_list = [list(r) for r in (rows or [])]
        ncols = len(header_list) if has_header else (max((len(r) for r in row_list), default=0))
        if ncols == 0:
            raise ValueError("table requires at least one header or row cell")
        if has_header and row_list and max(len(r) for r in row_list) > ncols:
            raise ValueError(f"table row has more cells ({max(len(r) for r in row_list)}) than headers ({ncols})")
        for r in row_list:
            while len(r) < ncols:
                r.append("")
        if has_header:
            while len(header_list) < ncols:
                header_list.append("")
        fs = _num(font_size, "font_size")
        hs = float(header_size) if header_size is not None else fs
        fam = font or self.theme.f("body")
        hfam = header_font or fam
        hfill = _resolve_color(header_fill, self.theme, default=self.theme.c("ink"))
        hcolor = _resolve_color(header_color, self.theme, default=readable_on(hfill))
        tcolor = _resolve_color(text_color, self.theme, default=self.theme.c("ink"))
        bfill = _resolve_color(band_fill, self.theme, default=mix(self.theme.c("surface"), self.theme.c("surface2"), 0.55))
        body_fill_hex = _resolve_color(body_fill, self.theme) if body_fill is not None else None
        bcolor = _resolve_color(border_color, self.theme) if border_color is not None else None
        rcolor = _resolve_color(rule_color, self.theme) if rule_color is not None else None
        if outer_border and bcolor is None:
            bcolor = rcolor or self.theme.c("line")
        # 列宽
        if col_widths is None:
            weights = [1.0] * ncols
        else:
            weights = [max(0.01, _num(v, "col_widths")) for v in col_widths]
            if len(weights) != ncols:
                raise ValueError(f"col_widths has {len(weights)} entries, expected {ncols}")
        tot = sum(weights)
        col_ws = [w * wt / tot for wt in weights]
        col_x: list[float] = []
        acc = 0.0
        for cw in col_ws:
            col_x.append(acc)
            acc += cw
        # 行高
        nrows = len(row_list)
        if nrows == 0:
            header_h = float(header_height) if header_height is not None else float(h)
            row_hs: list[float] = []
        else:
            header_h = float(header_height) if header_height is not None else (max(30.0, hs * 2.2) if header_list else 0.0)
            if row_heights is not None:
                row_hs = [float(v) for v in row_heights]
                if len(row_hs) != nrows:
                    raise ValueError(f"row_heights has {len(row_hs)} entries, expected {nrows}")
            elif row_height is not None:
                row_hs = [float(row_height)] * nrows
            else:
                each = max(4.0, (h - header_h) / nrows) if nrows else 0.0
                row_hs = [each] * nrows
        total_h = header_h + sum(row_hs)
        # 对齐
        def _looks_num(v: Any) -> bool:
            s = str(v).strip()
            if not s:
                return False
            return bool(re.fullmatch(r"[-+]?[¥$€£]?\s*[\d,]+(?:\.\d+)?\s*[%xX倍]?", s))

        if align is None:
            aligns: list[str] = []
            for ci in range(ncols):
                vals = []
                for r in row_list:
                    cell = r[ci]
                    vals.append(cell.get("text", "") if isinstance(cell, dict) else cell)
                nonempty = [v for v in vals if str(v).strip() != ""]
                if ci == 0:
                    aligns.append("left")
                elif nonempty and all(_looks_num(v) for v in nonempty):
                    aligns.append("right")
                else:
                    aligns.append("left")
        elif isinstance(align, str):
            al0 = _ALIGN.get(align.lower())
            if al0 is None:
                raise ValueError(f"unknown align {align!r}")
            aligns = [al0] * ncols
        else:
            aligns = []
            for ci in range(ncols):
                a0 = align[ci] if ci < len(align) else "left"
                al1 = _ALIGN.get(str(a0).lower())
                if al1 is None:
                    raise ValueError(f"unknown align {a0!r}")
                aligns.append(al1)

        def _cell_text(v: Any) -> str:
            if v is None:
                return ""
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            return str(v)

        def _make_cell(v: Any, ci: int, is_header: bool) -> dict:
            cd = v if isinstance(v, dict) else {"text": v}
            text = _cell_text(cd.get("text", ""))
            csize = _num(cd.get("size", hs if is_header else fs), "cell size")
            cbold = bool(cd.get("bold", header_bold if is_header else (first_col_bold and ci == 0)))
            ccol = _resolve_color(cd.get("color"), self.theme, default=(hcolor if is_header else tcolor))
            cfam = str(cd.get("font") or (hfam if is_header else fam))
            calign = _ALIGN.get(str(cd.get("align", aligns[ci])).lower(), aligns[ci])
            cfill = _resolve_color(cd.get("fill"), self.theme) if cd.get("fill") is not None else None
            defaults = {"size": csize, "color": ccol, "font": cfam, "bold": cbold, "italic": False,
                        "tracking": 0.0, "opacity": 1.0}
            spans = [(line, {}) for line in text.split("\n")] if text != "" else [("", {})]
            # 每个原始行成为独立段落：_normalize_spans 以 \n 分段，这里直接传整段文本即可
            paras = _normalize_spans([(text, {})], defaults, self.theme)
            inner_w = max(1.0, col_ws[ci] - 2.0 * pad_x)
            inner_h = max(1.0, (header_h if is_header else row_hs[0] if row_hs else header_h) - 2.0 * pad_y)
            cell_layout = _pv.layout_text(paras, inner_w, inner_h, calign, "middle", float(line_spacing), csize)
            return {"text": text, "size": csize, "font": cfam, "bold": cbold, "color": ccol,
                    "align": calign, "fill": cfill, "layout": cell_layout}

        header_cells: list[dict] = []
        if header_list:
            for ci in range(ncols):
                cell = _make_cell(header_list[ci], ci, True)
                header_cells.append(_relayout_cell(self.theme, cell, col_ws[ci], header_h, pad_x, pad_y, line_spacing))
        body_cells: list[list[dict]] = []
        for ri, r in enumerate(row_list):
            row_cells: list[dict] = []
            rh = row_hs[ri]
            for ci in range(ncols):
                cell = _make_cell(r[ci], ci, False)
                row_cells.append(_relayout_cell(self.theme, cell, col_ws[ci], rh, pad_x, pad_y, line_spacing))
            body_cells.append(row_cells)
        meta = {
            "x": x, "y": y, "w": w, "h": total_h, "col_widths": col_ws, "col_x": col_x,
            "header_h": header_h, "row_heights": row_hs, "header": header_cells, "rows": body_cells,
            "header_fill": hfill, "header_color": hcolor, "text_color": tcolor, "band": bool(band),
            "band_fill": bfill, "body_fill": body_fill_hex, "border_color": bcolor,
            "border_width": float(border_width), "rule_color": rcolor, "rule_width": float(rule_width),
            "outer_border": bool(outer_border), "pad_x": float(pad_x), "pad_y": float(pad_y),
            "aligns": aligns,
        }
        return self._register(name, "table", x, y, w, total_h, meta)

    # ---- 图表（实现见模块级 _chart_impl） ---------------------------------
    def chart(self, name: str, kind: str, x: float, y: float, w: float, h: float, categories: Any,
              series: Any, title: Optional[str] = None, subtitle: Optional[str] = None,
              show_values: bool = True, value_format: str = "{:.0f}", accent: Any = None,
              text_color: Any = None, grid: bool = True, legend: bool = True, **kwargs: Any) -> dict:
        """原生矢量图表（由矩形/圆/多边形/文本等可编辑图元组成，可逐项动画）。

        kind: bar（纵向柱）/ hbar（横向条）/ line（折线）/ area（面积）/ donut（环形）/ pie（饼）。
        series: [{'name': '系列名', 'values': [...], 'color': 可选}, ...]；也接受 {name: values} 或单列表数字。
        常用 kwargs：stacked, colors, max_value/min_value, value_max/value_min, tick_count,
        smooth, markers, bar_gap, group_gap, bar_radius, line_width, area_opacity, point_radius,
        donut_hole, gap_deg, start_angle, show_total, center_text, center_label, total_format,
        label_mode('percent'|'value'|'both'), legend_values('percent'|'value'|'both'|'none'),
        title_size, label_size, cat_size, tick_size, legend_size 等。
        返回 dict：{'bars': [[name...] per series], 'points': [[name...]], 'labels': ..., 'slices': [...],
        'lines': [...], 'areas': [...], 'series_shapes': [[...]], 'legend': [...], 'categories': [...],
        'grid': [...], 'title': name|None, ...}，其中的名称可直接传给 slide.anim()。
        """
        n0 = len(self.shapes)
        saved: dict[str, list[ShapeRef]] = {k: list(v) for k, v in self._by_name.items()}
        try:
            return _chart_impl(self, name, kind, x, y, w, h, categories, series, title=title, subtitle=subtitle,
                               show_values=show_values, value_format=value_format, accent=accent,
                               text_color=text_color, grid=grid, legend=legend, **kwargs)
        except Exception:
            # 参数校验/布局失败时不留下半成品图元
            for ref in self.shapes[n0:]:
                try:
                    ref.slide = None  # type: ignore[assignment]
                except Exception:
                    pass
            del self.shapes[n0:]
            self._by_name = {k: v for k, v in saved.items() if v}
            raise

    # ---- 动画 / 转场 / 备注 ------------------------------------------------
    def anim(self, target: Any, effect: str = "fade", trigger: str = "after", delay: float = 0,
             duration: float = 500, **kwargs: Any) -> "Slide":
        """添加动画记录（写入 ppt_motion）。target: ShapeRef / 名称 / shape id，或它们的列表。

        trigger: 'click'|'with'|'after' -> ppt_motion 的 onClick/withPrev/afterPrev。
        effect: appear/fade/flyIn/wipe/splitIn/bounce/flipIn/zoom/pulse/spin/grow/teeter/
        disappear/fadeOut/flyOut/wipeOut/shrink/zoomOut/motionPath。
        kwargs 透传：direction, repeatCount, overshoot, curve, motionPath, paragraph, accelerate, decelerate 等。
        """
        if isinstance(target, (list, tuple)):
            if not target:
                raise ValueError("anim target list must not be empty")
            for t in target:
                self.anim(t, effect=effect, trigger=trigger, delay=delay, duration=duration, **kwargs)
            return self
        ref = self.resolve(target)
        canon = _normalize_effect(effect)
        trig = _normalize_trigger(trigger)
        dur = _num(duration, "duration")
        dly = _num(delay, "delay")
        if dur <= 0:
            raise ValueError("duration must be > 0 ms")
        if dly < 0:
            raise ValueError("delay must be >= 0 ms")
        entry: dict[str, Any] = {"target": ref.name, "_ref": ref, "effect": canon, "trigger": trig,
                                 "durationMs": int(round(dur)), "delayMs": int(round(dly))}
        allowed = {"direction", "repeatCount", "overshoot", "curve", "motionPath", "paragraph",
                   "accelerate", "decelerate", "durationMs", "delayMs", "speed", "from", "to"}
        for k, v in kwargs.items():
            if v is None:
                continue
            if k not in allowed:
                raise TypeError(f"anim() got an unexpected keyword argument {k!r}")
            entry[k] = v
        entry["durationMs"] = int(round(_num(entry["durationMs"], "durationMs")))
        entry["delayMs"] = int(round(_num(entry["delayMs"], "delayMs")))
        if entry["delayMs"] < 0 or entry["durationMs"] <= 0:
            raise ValueError("anim delayMs must be >= 0 and durationMs > 0")
        if canon == "motionPath" and not entry.get("motionPath"):
            raise ValueError("effect='motionPath' requires motionPath=... (e.g. 'M 0 0 L 0.2 0')")
        self._animations.append(entry)
        return self

    def transition(self, effect: Any = "fade", duration_ms: Optional[float] = None, auto_ms: Optional[float] = None,
                   **kwargs: Any) -> "Slide":
        """设置本页切换（effect 可为字符串或 dict，如 {'effect':'morph','durationMs':900,'option':'byObject'}）；
        auto_ms>0 时写入 advanceAfterMs（该页自动换片毫秒数）。返回 self。"""
        if isinstance(effect, dict):
            spec = copy.deepcopy(effect)
            if "effect" not in spec or not spec["effect"]:
                raise ValueError("transition dict requires 'effect'")
            if duration_ms is not None:
                spec["durationMs"] = int(round(_num(duration_ms, "duration_ms")))
            spec.setdefault("durationMs", int(self.deck._transition_ms))
        else:
            if effect is None or str(effect).strip().lower() in ("none", ""):
                self._transition_spec = None
                if auto_ms:
                    self._auto_ms = float(auto_ms)
                    self._transition_spec = {"effect": "cut", "durationMs": 0, "advanceAfterMs": int(round(self._auto_ms))}
                return self
            ms = self.deck._transition_ms if duration_ms is None else _num(duration_ms, "duration_ms")
            spec = {"effect": str(effect).strip().lower(), "durationMs": int(round(ms))}
        spec.update({k: v for k, v in kwargs.items() if v is not None})
        if auto_ms is not None:
            self._auto_ms = float(auto_ms)
            if self._auto_ms > 0:
                spec["advanceAfterMs"] = int(round(self._auto_ms))
        self._transition_spec = spec
        return self

    def notes(self, text: Any = None, title: Optional[str] = None) -> "Slide":
        """设置演讲者备注（纯文本）；title 可选，会作为备注首行。返回 self。"""
        if title is not None:
            self._notes_title = str(title)
        if text is not None:
            self._notes_text = str(text)
        return self

    # ---- 便捷查询 ---------------------------------------------------------
    def get(self, name: str) -> ShapeRef:
        return self.resolve(name)

    @property
    def transitions(self) -> Optional[dict]:
        return copy.deepcopy(self._transition_spec)

    @property
    def animations(self) -> list[dict]:
        return [{k: v for k, v in a.items() if not k.startswith("_")} for a in self._animations]

    def __repr__(self) -> str:
        return f"<Slide {self.index} {self.name!r} shapes={len(self.shapes)} anims={len(self._animations)}>"


def _relayout_cell(theme: Theme, cell: dict, col_w: float, row_h: float, pad_x: float, pad_y: float,
                   line_spacing: float) -> dict:
    """按最终列宽/行高重新计算单元格文本 layout。"""
    text = cell["text"]
    defaults = {"size": cell["size"], "color": cell["color"], "font": cell["font"], "bold": cell["bold"],
                "italic": False, "tracking": 0.0, "opacity": 1.0}
    paras = _normalize_spans([(text, {})], defaults, theme)
    inner_w = max(1.0, col_w - 2.0 * pad_x)
    inner_h = max(1.0, row_h - 2.0 * pad_y)
    lay = _pv.layout_text(paras, inner_w, inner_h, cell["align"], "middle", float(line_spacing), cell["size"])
    out = dict(cell)
    out["layout"] = lay
    return out


# ===========================================================================
# 动效命名规范化
# ===========================================================================
_EFFECT_MAP = {
    "appear": "appear", "appearance": "appear",
    "fade": "fade", "fadein": "fade", "fadeinfrom": "fade",
    "flyin": "flyIn", "fly": "flyIn", "flyinfrom": "flyIn",
    "wipe": "wipe", "wipein": "wipe", "wipeinfrom": "wipe",
    "splitin": "splitIn", "split": "splitIn", "splitinfrom": "splitIn",
    "bounce": "bounce", "bouncein": "bounce",
    "flipin": "flipIn", "flip": "flipIn",
    "zoom": "zoom", "zoomin": "zoom", "zoominfrom": "zoom", "expand": "zoom",
    "pulse": "pulse", "spin": "spin", "grow": "grow", "growin": "grow", "teeter": "teeter",
    "disappear": "disappear", "fadeout": "fadeOut", "fadeoutto": "fadeOut",
    "flyout": "flyOut", "flyoutto": "flyOut", "wipeout": "wipeOut", "wipeoutto": "wipeOut",
    "shrink": "shrink", "shrinkout": "shrink", "zoomout": "zoomOut", "zoomoutto": "zoomOut",
    "motionpath": "motionPath", "motion": "motionPath", "path": "motionPath",
}
_TRIGGER_MAP = {
    "click": "onClick", "onclick": "onClick",
    "with": "withPrev", "withprev": "withPrev", "withprevious": "withPrev", "with_previous": "withPrev",
    "after": "afterPrev", "afterprev": "afterPrev", "afterprevious": "afterPrev", "after_previous": "afterPrev",
}


def _normalize_effect(effect: Any) -> str:
    key = re.sub(r"[^a-z]", "", str(effect or "").strip().lower())
    canon = _EFFECT_MAP.get(key)
    if canon is None:
        raise ValueError(f"unknown animation effect {effect!r}; supported: {', '.join(ANIM_EFFECTS)}")
    return canon


def _normalize_trigger(trigger: Any) -> str:
    key = re.sub(r"[^a-z_]", "", str(trigger or "").strip().lower())
    canon = _TRIGGER_MAP.get(key)
    if canon is None:
        raise ValueError(f"unknown trigger {trigger!r}; use 'click', 'with' or 'after'")
    return canon


# ===========================================================================
# 原生矢量图表
# ===========================================================================
_KIND_ALIASES = {
    "column": "bar", "column-chart": "bar", "columnchart": "bar", "bar-chart": "bar",
    "vertical-bar": "bar", "bars": "bar",
    "horizontal-bar": "hbar", "horizontal_bar": "hbar", "horizontalbar": "hbar", "barh": "hbar",
    "line-chart": "line", "linechart": "line", "area-chart": "area", "areachart": "area",
    "doughnut": "donut", "doughnut-chart": "donut", "donut-chart": "donut", "ring": "donut",
    "pie-chart": "pie", "piechart": "pie",
}


def _nice_ticks(vmin: float, vmax: float, target: int = 5) -> tuple[float, float, float, list[float]]:
    """生成"好看"的刻度：步长取 1/2/2.5/5 x 10^n，覆盖 [vmin, vmax]。"""
    vmin, vmax = float(vmin), float(vmax)
    if vmax < vmin:
        vmin, vmax = vmax, vmin
    if abs(vmax - vmin) < 1e-12:
        if abs(vmax) < 1e-12:
            vmax = 1.0
        elif vmax > 0:
            vmin = 0.0
        else:
            vmax = 0.0
    span = vmax - vmin
    raw = span / max(1, int(target))
    mag = 10.0 ** math.floor(math.log10(raw))
    step = mag * 10.0
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        if raw <= m * mag + 1e-12:
            step = m * mag
            break
    lo = hi = 0.0
    n = 0
    for _ in range(10):
        lo = math.floor(vmin / step + 1e-9) * step
        hi = math.ceil(vmax / step - 1e-9) * step
        n = int(round((hi - lo) / step)) + 1
        if n <= 9:
            break
        step *= 2.0
    ticks = [round(lo + i * step, 10) for i in range(n)]
    return round(lo, 10), round(hi, 10), step, ticks


def _catmull_rom(points: Sequence[tuple[float, float]], samples: int = 10) -> list[tuple[float, float]]:
    """Catmull-Rom 样条采样（用于平滑折线 / 面积边缘）；返回稠密折线点。"""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 3:
        return pts
    ext = [pts[0]] + pts + [pts[-1]]
    out: list[tuple[float, float]] = []
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        for s in range(samples):
            t = s / float(samples)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


def _make_formatter(value_format: Any):
    if callable(value_format):
        return lambda v: str(value_format(v))
    fmt = str(value_format or "{:.0f}")

    def _fmt(v: float) -> str:
        try:
            return fmt.format(v)
        except Exception:
            return f"{v:.0f}" if float(v).is_integer() else f"{v:.2f}"

    return _fmt


def _chart_palette(theme: Theme, accent: Any = None, colors: Any = None) -> list[str]:
    base = [theme.c("accent"), theme.c("accent2"), theme.c("accent3"), theme.c("positive"),
            theme.c("negative"), theme.c("warning"), theme.c("muted"), theme.c("ink")]
    if accent is not None:
        base[0] = _resolve_color(accent, theme)
    if colors:
        base = [_resolve_color(c, theme) for c in colors] + base
    return base


def _add_pie_slice(slide: Slide, name: str, x: float, y: float, w: float, h: float, color: str,
                   start: float, sweep: float) -> ShapeRef:
    meta = {"geom": "pie", "fill": {"type": "solid", "color": color, "opacity": 1.0}, "line": None,
            "shadow": None, "radius": 0.0, "pie": {"start": float(start), "sweep": float(sweep)}}
    return slide._register(name, "shape", x, y, w, h, meta)


def _add_donut_ring(slide: Slide, name: str, x: float, y: float, w: float, h: float, color: str,
                    hole: float, start: float, sweep: float) -> ShapeRef:
    meta = {"geom": "ring", "fill": {"type": "solid", "color": color, "opacity": 1.0}, "line": None,
            "shadow": None, "radius": 0.0,
            "ring": {"hole": float(hole), "start": float(start), "sweep": float(sweep)}}
    return slide._register(name, "shape", x, y, w, h, meta)


def _chart_impl(slide: Slide, name: str, kind: str, x: float, y: float, w: float, h: float,
                categories: Any, series: Any, *, title: Optional[str] = None, subtitle: Optional[str] = None,
                show_values: bool = True, value_format: Any = "{:.0f}", accent: Any = None,
                text_color: Any = None, grid: bool = True, legend: bool = True, **opts: Any) -> dict:
    theme = slide.theme
    if not isinstance(name, str) or not name.strip():
        raise ValueError("chart name must be a non-empty string")
    k = str(kind or "").strip().lower().replace("_", "-")
    k = _KIND_ALIASES.get(k, k)
    if k not in CHART_KINDS:
        raise ValueError(f"unsupported chart kind {kind!r}; use one of {', '.join(CHART_KINDS)}")
    x, y, w, h = _num(x, "x"), _num(y, "y"), _num(w, "w"), _num(h, "h")
    if w <= 0 or h <= 0:
        raise ValueError("chart width/height must be > 0")
    cats = [str(c) for c in categories]
    if not cats:
        raise ValueError("chart requires at least one category")
    raw_iter: list[Any]
    if isinstance(series, dict):
        raw_iter = [{"name": k2, "values": v} for k2, v in series.items()]
    elif isinstance(series, (list, tuple)) and series and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in series):
        raw_iter = [{"name": "", "values": list(series)}]
    else:
        raw_iter = list(series or [])
    if not raw_iter:
        raise ValueError("chart requires at least one series")
    ser: list[dict] = []
    for i, s in enumerate(raw_iter):
        scols = None
        if isinstance(s, dict):
            nm = s.get("name", f"系列 {i + 1}")
            vals = s.get("values", s.get("data"))
            col = s.get("color")
            scols = s.get("colors")
            if isinstance(col, (list, tuple)):
                scols = col
                col = None
        else:
            nm, vals, col = f"系列 {i + 1}", list(s), None
        if vals is None:
            raise ValueError(f"series {nm!r} needs 'values'")
        vals = [_num(v, f"series {nm!r} value") for v in vals]
        if len(vals) != len(cats):
            raise ValueError(f"series {nm!r} has {len(vals)} values but there are {len(cats)} categories")
        ser.append({"name": str(nm), "values": vals,
                    "color": _resolve_color(col, theme) if col is not None else None,
                    "colors": list(scols) if scols else None})
    n = len(cats)
    ns = len(ser)
    fmt = _make_formatter(value_format)
    bg = theme.c("bg")
    # 柱/环内部的小号数据标签：在色块上选用纯黑/纯白中对比度更高者（最大对比度 >= 4.58，满足小字 4.5:1）
    darkc = "000000"
    lightc = "FFFFFF"
    ink = _resolve_color(text_color, theme, default=theme.c("ink"))
    if text_color is None:
        muted = theme.c("muted")
        grid_c = theme.c("line")
    else:
        muted = mix(ink, bg, 0.35)
        grid_c = mix(ink, bg, 0.84)
    palette = _chart_palette(theme, accent, opts.pop("colors", None))

    def scolor(i: int) -> str:
        return ser[i]["color"] or palette[i % len(palette)]

    body_font = theme.f("body")
    title_size = float(opts.pop("title_size", 15.0))
    subtitle_size = float(opts.pop("subtitle_size", 9.5))
    legend_size = float(opts.pop("legend_size", 9.5))
    label_size = float(opts.pop("label_size", 9.5))
    tick_size = float(opts.pop("tick_size", 9.0))
    cat_size = float(opts.pop("cat_size", 9.5))

    result: dict[str, Any] = {
        "name": name, "kind": k, "bars": [], "points": [], "labels": [], "slices": [],
        "lines": [], "areas": [], "series_shapes": [], "legend": [], "legend_texts": [],
        "categories": [], "grid": [], "ticks": [], "tick_labels": [], "texts": [],
        "title": None, "subtitle": None, "series": [s["name"] for s in ser],
    }

    def add_text(suffix: str, tx: float, ty: float, tw: float, th: float, text: Any, size: float,
                 color: str, bold: bool = False, align: str = "left", valign: str = "top",
                 line_spacing: float = 1.16) -> ShapeRef:
        nm = f"{name}.{suffix}"
        ref = slide.text(nm, tx, ty, tw, th, str(text), size=size, color=color, font=body_font,
                         bold=bold, align=align, valign=valign, line_spacing=line_spacing)
        result["texts"].append(nm)
        return ref

    # ---- 标题 / 副标题 ------------------------------------------------------
    title_block_h = 0.0
    if title:
        ty_ = y + 1.0
        th_ = title_size * 1.34
        add_text("title", x, ty_, w, th_, title, title_size, ink, bold=True, line_spacing=1.1)
        result["title"] = f"{name}.title"
        title_block_h = (ty_ - y) + th_
    if subtitle:
        sy_ = y + title_block_h + (0.5 if title else 1.0)
        sh_ = subtitle_size * 1.5
        add_text("subtitle", x, sy_, w, sh_, subtitle, subtitle_size, muted, line_spacing=1.12)
        result["subtitle"] = f"{name}.subtitle"
        title_block_h = (sy_ - y) + sh_

    # =======================================================================
    # 直角坐标图：bar / hbar / line / area
    # =======================================================================
    if k in ("bar", "hbar", "line", "area"):
        stacked = bool(opts.pop("stacked", False))
        if stacked and k == "line":
            raise ValueError("stacked line is not supported; use area, bar or hbar")
        smooth = bool(opts.pop("smooth", False))
        markers = opts.pop("markers", None)
        if markers is None:
            markers = (k == "line")
        markers = bool(markers)
        tick_count = int(opts.pop("tick_count", 5))
        tick_format = opts.pop("tick_format", None)
        tfmt = _make_formatter(tick_format) if tick_format else fmt

        # ---- 图例（水平，右上或标题下方换行） ----
        legend_items: list[tuple[str, str]] = []
        if legend and (ns > 1 or any(s["name"] for s in ser)):
            legend_items = [(ser[i]["name"] or f"系列 {i + 1}", scolor(i)) for i in range(ns)]
        leg_row_h = legend_size * 1.6
        leg_gap = 16.0
        sw = 6.0
        rows: list[list[tuple[str, str, float]]] = []
        single_row = False
        if legend_items:
            def _lw(label: str) -> float:
                return sw + 6.0 + _measure(label, body_font, theme, legend_size)

            total_w = sum(_lw(l) + leg_gap for l, _c in legend_items) - leg_gap
            title_w = max((_measure(str(title), body_font, theme, title_size, bold=True) if title else 0.0),
                          (_measure(str(subtitle), body_font, theme, subtitle_size) if subtitle else 0.0))
            avail = w - (title_w + 26.0 if title_block_h else 0.0)
            if total_w <= max(avail, 0.0):
                rows = [[(l, c, _lw(l)) for l, c in legend_items]]
                single_row = True
            else:
                cur: list[tuple[str, str, float]] = []
                curw = 0.0
                for l, c in legend_items:
                    iw = _lw(l)
                    if cur and curw + leg_gap + iw > w + 0.01:
                        rows.append(cur)
                        cur = []
                        curw = 0.0
                    curw += (leg_gap if cur else 0.0) + iw
                    cur.append((l, c, iw))
                if cur:
                    rows.append(cur)
        if single_row:
            legend_top = y + (1.0 if title_block_h else 0.0) + (max(0.0, (title_size * 1.34 - leg_row_h) / 2.0) if title else 0.0)
            header_bottom = max(y + title_block_h, legend_top + leg_row_h)
        elif rows:
            legend_top = y + title_block_h + (6.0 if title_block_h else 0.0)
            header_bottom = legend_top + len(rows) * leg_row_h
        else:
            legend_top = y
            header_bottom = y + title_block_h
        header_h = header_bottom - y
        for r_i, row in enumerate(rows):
            row_y = legend_top + r_i * leg_row_h
            if single_row:
                cur_x = x + w - (sum(iw for _l, _c, iw in row) + leg_gap * (len(row) - 1))
            else:
                cur_x = x
            for (label, color, iw) in row:
                idx = len(result["legend"])
                nm_dot = f"{name}.legend.{idx}"
                slide.ellipse(nm_dot, cur_x, row_y + (leg_row_h - sw) / 2.0, sw, sw, fill=color)
                result["legend"].append(nm_dot)
                add_text(f"legend-text.{idx}", cur_x + sw + 6.0, row_y, iw - sw - 4.0, leg_row_h, label,
                         legend_size, ink, valign="middle", line_spacing=1.0)
                result["legend_texts"].append(f"{name}.legend-text.{idx}")
                cur_x += iw + leg_gap

        # ---- 数据域 / 刻度 ----
        values = [v for s in ser for v in s["values"]]
        if stacked:
            if any(v < -1e-12 for v in values):
                raise ValueError("stacked charts require non-negative values")
            totals = [sum(ser[si]["values"][ci] for si in range(ns)) for ci in range(n)]
            dmin, dmax = 0.0, max(totals + [0.0])
        else:
            dmin, dmax = min(values + [0.0]), max(values + [0.0])
        vmin_opt = opts.pop("value_min", opts.pop("min_value", None))
        vmax_opt = opts.pop("value_max", opts.pop("max_value", None))
        if vmin_opt is not None:
            dmin = float(vmin_opt)
        if vmax_opt is not None:
            dmax = float(vmax_opt)
        if k in ("bar", "hbar", "area"):
            dmin = min(dmin, 0.0)
            dmax = max(dmax, 0.0)
        if dmax <= dmin:
            dmax = dmin + 1.0
        lo, hi, step, ticks = _nice_ticks(dmin, dmax, tick_count)
        tick_labels = [tfmt(0.0) if abs(t) < 1e-9 else tfmt(t) for t in ticks]
        has_neg = any(v < -1e-12 for v in values) and not stacked
        tick_w = max(_measure(t, body_font, theme, tick_size) for t in tick_labels) if grid else 0.0
        tick_h = tick_size * 1.5
        label_h = label_size * 1.42
        vals_str = [[fmt(v) for v in s["values"]] for s in ser]
        max_label_w = max((_measure(t, body_font, theme, label_size) for row in vals_str for t in row), default=0.0) if show_values else 0.0
        cat_line_h = cat_size * 1.32

        def _cat_wrap(max_w: float) -> list[list[str]]:
            out = []
            for cat in cats:
                out.append(_pv.wrap_one(cat, {"font": _preview_family(body_font, cat, theme), "size": cat_size,
                                              "bold": False, "tracking": 0.0}, max(20.0, max_w)))
            return out

        # ---- 各 kind 的边距与绘图区 ----
        if k == "bar":
            left_m = (tick_w + 14.0) if grid else 6.0
            band_est = max(1.0, (w - left_m - 6.0) / n)
            cat_lines = _cat_wrap(band_est - 8.0)
            max_cat_lines = max(len(x_) for x_ in cat_lines)
            bottom_m = 12.0 + max_cat_lines * cat_line_h + ((label_h + 2.0) if (has_neg and show_values) else 0.0)
            top_extra = 19.0 if show_values else 6.0
            plot_left, plot_right = x + left_m, x + w - 5.0
            plot_top, plot_bottom = y + header_h + top_extra, y + h - bottom_m
        elif k == "hbar":
            max_cat_w = max(_measure(cat, body_font, theme, cat_size) for cat in cats)
            cat_col_w = min(max(38.0, max_cat_w), w * 0.34)
            cat_lines = _cat_wrap(cat_col_w - 8.0)
            left_m = cat_col_w + 10.0 + ((tick_w / 2.0 + 6.0) if grid else 0.0) + ((max_label_w + 8.0) if (has_neg and show_values) else 0.0)
            right_m = 8.0 + ((max_label_w + 6.0) if (show_values and not has_neg) else 0.0)
            bottom_m = 10.0 + ((tick_h + 5.0) if grid else 0.0)
            plot_left, plot_right = x + left_m, x + w - right_m
            plot_top, plot_bottom = y + header_h + (6.0 if header_h else 2.0), y + h - bottom_m
        else:
            left_m = (tick_w + 14.0) if grid else 6.0
            band_est = max(1.0, (w - left_m - 6.0) / n)
            cat_lines = _cat_wrap(band_est - 8.0)
            max_cat_lines = max(len(x_) for x_ in cat_lines)
            bottom_m = 12.0 + max_cat_lines * cat_line_h
            top_extra = 22.0 if show_values else 6.0
            plot_left, plot_right = x + left_m, x + w - 5.0
            plot_top, plot_bottom = y + header_h + top_extra, y + h - bottom_m
        plot_w = plot_right - plot_left
        plot_h = plot_bottom - plot_top
        if plot_w < 24 or plot_h < 24:
            raise ValueError(f"chart {name!r} plot area is too small ({plot_w:.1f} x {plot_h:.1f} pt); increase w/h or simplify decorations")

        def xv(v: float) -> float:
            return plot_left + (v - lo) / (hi - lo) * plot_w

        def yv(v: float) -> float:
            return plot_bottom - (v - lo) / (hi - lo) * plot_h

        # ---- 网格与刻度 ----
        for ti, tv in enumerate(ticks):
            zero = abs(tv) < 1e-9
            is_axis = zero and has_neg
            gc = mix(grid_c, ink, 0.38) if is_axis else grid_c
            gw = 1.0 if is_axis else 0.6
            if grid:
                if k == "hbar":
                    ref = slide.line(f"{name}.grid.{ti}", xv(tv), plot_top, xv(tv), plot_bottom, color=gc, width=gw, opacity=0.95)
                else:
                    ref = slide.line(f"{name}.grid.{ti}", plot_left, yv(tv), plot_right, yv(tv), color=gc, width=gw, opacity=0.95)
                result["grid"].append(ref.name)
                if k == "hbar":
                    tw_ = max(tick_w + 8.0, 24.0)
                    add_text(f"tick.{ti}", xv(tv) - tw_ / 2.0, plot_bottom + 6.0, tw_, tick_h, tick_labels[ti],
                             tick_size, muted, align="center", valign="top", line_spacing=1.0)
                else:
                    add_text(f"tick.{ti}", x, yv(tv) - tick_h / 2.0, tick_w + 8.0, tick_h, tick_labels[ti],
                             tick_size, muted, align="right", valign="middle", line_spacing=1.0)
                result["tick_labels"].append(f"{name}.tick.{ti}")
        if not grid:
            axis_c = mix(grid_c, ink, 0.38)
            if k == "hbar":
                ref = slide.line(f"{name}.axis", xv(0.0), plot_top, xv(0.0), plot_bottom, color=axis_c, width=0.9, opacity=0.9)
            else:
                base_v = max(lo, min(hi, 0.0))
                ref = slide.line(f"{name}.axis", plot_left, yv(base_v), plot_right, yv(base_v), color=axis_c, width=0.9, opacity=0.9)
            result["grid"].append(ref.name)
        result["ticks"] = [float(t) for t in ticks]

        # ===================================================================
        if k in ("bar", "hbar"):
            group_gap = _clamp(float(opts.pop("group_gap", 0.34)), 0.0, 0.72)
            bar_gap = _clamp(float(opts.pop("bar_gap", 0.14)), 0.0, 0.6)
            bar_radius_opt = opts.pop("bar_radius", None)
            default_radius = 3.0
            bars: list[list[Optional[str]]] = [[None] * n for _ in range(ns)]
            labels: list[list[Optional[str]]] = [[None] * n for _ in range(ns)]
            if k == "bar":
                band = plot_w / n
                group_w = band * (1.0 - group_gap)
                bar_w = group_w / (ns + bar_gap * (ns - 1)) if ns else group_w
                base_y = yv(0.0)
                for ci in range(n):
                    band_x = plot_left + ci * band
                    if stacked:
                        cum = 0.0
                        last_pos = -1
                        for si in range(ns):
                            if ser[si]["values"][ci] > 1e-12:
                                last_pos = si
                        for si in range(ns):
                            v = ser[si]["values"][ci]
                            if v <= 1e-12:
                                continue
                            bx = band_x + (band - group_w) / 2.0
                            y_prev = yv(cum)
                            cum2 = cum + v
                            y_top = yv(cum2)
                            seg_y, seg_h = min(y_prev, y_top), abs(y_prev - y_top)
                            color = scolor(si)
                            if bar_radius_opt is not None:
                                r = min(float(bar_radius_opt), group_w * 0.45, seg_h * 0.45)
                            elif si == last_pos:
                                r = min(default_radius, group_w * 0.32, seg_h * 0.45)
                            else:
                                r = 0.0
                            nm = f"{name}.bar.{si}.{ci}"
                            if r > 0.05:
                                slide.round_rect(nm, bx, seg_y, group_w, max(seg_h, 0.01), fill=color, radius=max(0.0, r))
                            else:
                                slide.rect(nm, bx, seg_y, group_w, max(seg_h, 0.01), fill=color)
                            bars[si][ci] = nm
                            if show_values and seg_h >= label_h + 2.0 and group_w >= 14.0:
                                lab = fmt(v)
                                lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                add_text(f"label.{si}.{ci}", bx + (group_w - lw_) / 2.0, seg_y + (seg_h - label_h) / 2.0,
                                         lw_, label_h, lab, label_size, readable_on(color, dark=darkc, light=lightc),
                                         align="center", valign="middle", line_spacing=1.0)
                                labels[si][ci] = f"{name}.label.{si}.{ci}"
                            cum = cum2
                    else:
                        for si in range(ns):
                            v = ser[si]["values"][ci]
                            bx = band_x + (band - group_w) / 2.0 + si * (bar_w * (1.0 + bar_gap))
                            if abs(v) < 1e-12:
                                if show_values:
                                    lab = fmt(v)
                                    lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                    add_text(f"label.{si}.{ci}", bx + bar_w / 2.0 - lw_ / 2.0, base_y - label_h - 2.0,
                                             lw_, label_h, lab, label_size, ink, align="center", valign="middle", line_spacing=1.0)
                                    labels[si][ci] = f"{name}.label.{si}.{ci}"
                                continue
                            y_bar = yv(v)
                            seg_y, seg_h = min(y_bar, base_y), abs(y_bar - base_y)
                            color = scolor(si)
                            if bar_radius_opt is not None:
                                r = min(float(bar_radius_opt), bar_w * 0.45, seg_h * 0.45)
                            else:
                                r = min(default_radius, bar_w * 0.32, seg_h * 0.45)
                            nm = f"{name}.bar.{si}.{ci}"
                            if r > 0.05:
                                slide.round_rect(nm, bx, seg_y, bar_w, max(seg_h, 0.01), fill=color, radius=max(0.0, r))
                            else:
                                slide.rect(nm, bx, seg_y, bar_w, max(seg_h, 0.01), fill=color)
                            bars[si][ci] = nm
                            if show_values:
                                lab = fmt(v)
                                lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                ly = (seg_y - label_h - 2.0) if v > 0 else (seg_y + seg_h + 2.0)
                                add_text(f"label.{si}.{ci}", bx + bar_w / 2.0 - lw_ / 2.0, ly, lw_, label_h, lab,
                                         label_size, ink, align="center", valign="middle", line_spacing=1.0)
                                labels[si][ci] = f"{name}.label.{si}.{ci}"
                for ci, cat in enumerate(cats):
                    cx = plot_left + ci * band
                    lns = cat_lines[ci]
                    th_ = len(lns) * cat_size * 1.18
                    add_text(f"cat.{ci}", cx + 2.0, plot_bottom + 8.0, max(band - 4.0, 20.0), th_ + 3.0,
                             "\n".join(lns), cat_size, muted, align="center", valign="top", line_spacing=1.18)
                    result["categories"].append(f"{name}.cat.{ci}")
            else:  # hbar
                band = plot_h / n
                group_h = band * (1.0 - group_gap)
                bar_h = group_h / (ns + bar_gap * (ns - 1)) if ns else group_h
                base_x = xv(0.0)
                for ci in range(n):
                    band_y = plot_top + ci * band
                    if stacked:
                        cum = 0.0
                        last_pos = -1
                        for si in range(ns):
                            if ser[si]["values"][ci] > 1e-12:
                                last_pos = si
                        for si in range(ns):
                            v = ser[si]["values"][ci]
                            if v <= 1e-12:
                                continue
                            by = band_y + (band - group_h) / 2.0
                            x_prev = xv(cum)
                            cum2 = cum + v
                            x_end = xv(cum2)
                            seg_x, seg_w = x_prev, abs(x_end - x_prev)
                            color = scolor(si)
                            if bar_radius_opt is not None:
                                r = min(float(bar_radius_opt), group_h * 0.45, seg_w * 0.45)
                            elif si == last_pos:
                                r = min(default_radius, group_h * 0.32, seg_w * 0.45)
                            else:
                                r = 0.0
                            nm = f"{name}.bar.{si}.{ci}"
                            if r > 0.05:
                                slide.round_rect(nm, seg_x, by, max(seg_w, 0.01), group_h, fill=color, radius=max(0.0, r))
                            else:
                                slide.rect(nm, seg_x, by, max(seg_w, 0.01), group_h, fill=color)
                            bars[si][ci] = nm
                            if show_values and seg_w >= 30.0 and group_h >= label_h:
                                lab = fmt(v)
                                lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                if seg_w >= lw_ + 4.0:
                                    add_text(f"label.{si}.{ci}", seg_x + seg_w - lw_ - 3.0, by + (group_h - label_h) / 2.0,
                                             lw_, label_h, lab, label_size, readable_on(color, dark=darkc, light=lightc),
                                             align="center", valign="middle", line_spacing=1.0)
                                    labels[si][ci] = f"{name}.label.{si}.{ci}"
                            cum = cum2
                    else:
                        for si in range(ns):
                            v = ser[si]["values"][ci]
                            by = band_y + (band - group_h) / 2.0 + si * (bar_h * (1.0 + bar_gap))
                            if abs(v) < 1e-12:
                                if show_values:
                                    lab = fmt(v)
                                    lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                    add_text(f"label.{si}.{ci}", base_x + 4.0, by + bar_h / 2.0 - label_h / 2.0, lw_, label_h,
                                             lab, label_size, ink, align="left", valign="middle", line_spacing=1.0)
                                    labels[si][ci] = f"{name}.label.{si}.{ci}"
                                continue
                            x_end = xv(v)
                            seg_x, seg_w = min(x_end, base_x), abs(x_end - base_x)
                            color = scolor(si)
                            if bar_radius_opt is not None:
                                r = min(float(bar_radius_opt), bar_h * 0.45, seg_w * 0.45)
                            else:
                                r = min(default_radius, bar_h * 0.32, seg_w * 0.45)
                            nm = f"{name}.bar.{si}.{ci}"
                            if r > 0.05:
                                slide.round_rect(nm, seg_x, by, max(seg_w, 0.01), bar_h, fill=color, radius=max(0.0, r))
                            else:
                                slide.rect(nm, seg_x, by, max(seg_w, 0.01), bar_h, fill=color)
                            bars[si][ci] = nm
                            if show_values:
                                lab = fmt(v)
                                lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                                if v > 0:
                                    add_text(f"label.{si}.{ci}", seg_x + seg_w + 4.0, by + bar_h / 2.0 - label_h / 2.0, lw_, label_h,
                                             lab, label_size, ink, align="left", valign="middle", line_spacing=1.0)
                                else:
                                    add_text(f"label.{si}.{ci}", seg_x - lw_ - 4.0, by + bar_h / 2.0 - label_h / 2.0, lw_, label_h,
                                             lab, label_size, ink, align="right", valign="middle", line_spacing=1.0)
                                labels[si][ci] = f"{name}.label.{si}.{ci}"
                for ci, cat in enumerate(cats):
                    cy_ = plot_top + ci * band
                    lns = cat_lines[ci]
                    th_ = len(lns) * cat_size * 1.18
                    add_text(f"cat.{ci}", x, cy_ + (band - th_) / 2.0, cat_col_w, th_ + 3.0, "\n".join(lns),
                             cat_size, muted, align="right", valign="top", line_spacing=1.18)
                    result["categories"].append(f"{name}.cat.{ci}")
            result["bars"] = bars
            result["labels"] = labels
            result["series_shapes"] = bars
        else:
            # ---------------- line / area ----------------
            line_w = float(opts.pop("line_width", 2.2))
            area_op = _clamp(float(opts.pop("area_opacity", 0.5)), 0.02, 1.0)
            pt_r = float(opts.pop("point_radius", 3.4))
            marker_ring = _resolve_color(opts.pop("marker_ring", None), theme, default=bg)
            band = plot_w / n
            xs = [plot_left + (ci + 0.5) * band for ci in range(n)]
            lines: list[str] = []
            areas: list[str] = []
            points: list[list[Optional[str]]] = [[None] * n for _ in range(ns)]
            labels = [[None] * n for _ in range(ns)]

            label_jobs: list[tuple[int, int, float, float, str]] = []

            def _add_markers(si: int, curve: list[tuple[float, float]], color: str, force: bool = False) -> None:
                for ci in range(n):
                    if markers or force:
                        nm_p = f"{name}.point.{si}.{ci}"
                        slide.ellipse(nm_p, xs[ci] - pt_r, curve[ci][1] - pt_r, 2.0 * pt_r, 2.0 * pt_r,
                                      fill=color, line=marker_ring, line_width=1.6)
                        points[si][ci] = nm_p

            single = n == 1
            if stacked:
                cum = [0.0] * n
                prev_curve: list[tuple[float, float]] = [(xs[i], yv(0.0)) for i in range(n)]
                for si in range(ns):
                    cur_vals = [cum[i] + ser[si]["values"][i] for i in range(n)]
                    color = scolor(si)
                    top_curve = [(xs[i], yv(cur_vals[i])) for i in range(n)]
                    if not single:
                        dense_top = _catmull_rom(top_curve, 12) if smooth else top_curve
                        if si == 0:
                            base_curve = [(xs[i], yv(0.0)) for i in range(n)]
                            dense_base = base_curve
                        else:
                            dense_base = _catmull_rom(prev_curve, 12) if smooth else prev_curve
                        nm_area = f"{name}.area.{si}"
                        poly = list(dense_top) + list(reversed(dense_base))
                        slide.polygon(nm_area, poly, fill=color, opacity=_clamp(area_op * 0.92, 0.05, 1.0))
                        areas.append(nm_area)
                        nm_line = f"{name}.line.{si}"
                        slide.polyline(nm_line, dense_top, color=color, width=line_w)
                        lines.append(nm_line)
                    _add_markers(si, top_curve, color, force=single)
                    for ci in range(n):
                        label_jobs.append((si, ci, xs[ci], top_curve[ci][1], fmt(cur_vals[ci])))
                    prev_curve = top_curve
                    cum = cur_vals
            else:
                for si in range(ns):
                    vals_ = ser[si]["values"]
                    color = scolor(si)
                    curve = [(xs[i], yv(vals_[i])) for i in range(n)]
                    if not single:
                        dense = _catmull_rom(curve, 12) if smooth else curve
                        if k == "area":
                            y0 = yv(0.0)
                            nm_area = f"{name}.area.{si}"
                            poly = [(xs[0], y0)] + dense + [(xs[-1], y0)]
                            slide.polygon(nm_area, poly, gradient=[(0.0, color, area_op), (0.62, color, _clamp(area_op * 0.36, 0.02, 1.0)), (1.0, color, 0.025)], gradient_angle=90)
                            areas.append(nm_area)
                        nm_line = f"{name}.line.{si}"
                        slide.polyline(nm_line, dense, color=color, width=line_w)
                        lines.append(nm_line)
                    _add_markers(si, curve, color, force=single)
                    for ci in range(n):
                        label_jobs.append((si, ci, xs[ci], curve[ci][1], fmt(vals_[ci])))
            # ---- 数据标签避让：上方优先；若与其它系列数据点或已放置标签重叠则改放下方 ----
            if show_values and label_jobs:
                placed: list[tuple[float, float, float, float]] = []
                obstacles: list[tuple[float, float, float, float]] = []
                rr2 = (pt_r if markers else 3.2) + 2.0
                if stacked:
                    cum2 = [0.0] * n
                    for si2 in range(ns):
                        for ci2 in range(n):
                            cum2[ci2] += ser[si2]["values"][ci2]
                            cx2, cy2 = xs[ci2], yv(cum2[ci2])
                            obstacles.append((cx2 - rr2, cy2 - rr2, cx2 + rr2, cy2 + rr2))
                else:
                    for si2 in range(ns):
                        for ci2 in range(n):
                            cx2, cy2 = xs[ci2], yv(ser[si2]["values"][ci2])
                            obstacles.append((cx2 - rr2, cy2 - rr2, cx2 + rr2, cy2 + rr2))

                def _ov(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
                    ox = min(a[2], b[2]) - max(a[0], b[0])
                    oy = min(a[3], b[3]) - max(a[1], b[1])
                    return ox * oy if (ox > 0 and oy > 0) else 0.0

                def _score(r: tuple[float, float, float, float]) -> float:
                    s_ = 0.0
                    for o in obstacles:
                        s_ += _ov(r, o) * 3.0
                    for o in placed:
                        s_ += _ov(r, o) * 2.0
                    return s_

                for (si, ci, px_, py_, lab) in label_jobs:
                    lw_ = max(_measure(lab, body_font, theme, label_size), 16.0) + 4.0
                    above = (px_ - lw_ / 2.0, py_ - label_h - 8.0, px_ + lw_ / 2.0, py_ - 8.0)
                    below = (px_ - lw_ / 2.0, py_ + 8.0, px_ + lw_ / 2.0, py_ + 8.0 + label_h)
                    below_ok = below[3] <= plot_bottom + 4.0
                    rect_ = below if (below_ok and _score(below) + 0.5 < _score(above)) else above
                    placed.append(rect_)
                    add_text(f"label.{si}.{ci}", rect_[0], rect_[1], lw_, label_h, lab, label_size, ink,
                             align="center", valign="middle", line_spacing=1.0)
                    labels[si][ci] = f"{name}.label.{si}.{ci}"
            for ci, cat in enumerate(cats):
                cx = xs[ci]
                lns = cat_lines[ci]
                th_ = len(lns) * cat_size * 1.18
                add_text(f"cat.{ci}", cx - band / 2.0 + 2.0, plot_bottom + 8.0, max(band - 4.0, 20.0), th_ + 3.0,
                         "\n".join(lns), cat_size, muted, align="center", valign="top", line_spacing=1.18)
                result["categories"].append(f"{name}.cat.{ci}")
            result["lines"] = lines
            result["areas"] = areas
            result["points"] = points
            result["labels"] = labels
            result["series_shapes"] = points

    # =======================================================================
    # donut / pie
    # =======================================================================
    else:
        header_h = title_block_h
        if ns > 1:
            raise ValueError("pie/donut supports a single series; pass one series of values per category")
        vals = ser[0]["values"]
        total = sum(vals)
        if any(v < -1e-12 for v in vals):
            raise ValueError("pie/donut values must be non-negative")
        if total <= 0:
            raise ValueError("pie/donut requires values with a positive total")
        hole = _clamp(float(opts.pop("donut_hole", 0.62)), 0.25, 0.88) if k == "donut" else 0.0
        gap = float(opts.pop("gap_deg", 1.4 if n > 1 else 0.0))
        start = float(opts.pop("start_angle", -90.0))
        show_total = bool(opts.pop("show_total", True))
        center_text = opts.pop("center_text", None)
        center_label = opts.pop("center_label", None)
        label_mode = str(opts.pop("label_mode", "percent")).lower()
        legend_values = str(opts.pop("legend_values", "percent")).lower()
        pct_fmt = opts.pop("percent_format", None)
        if pct_fmt is None:
            pct_fmt = "{:.1f}%" if any(0 < v / total * 100.0 < 1.0 for v in vals) else "{:.0f}%"
        pfmt = _make_formatter(pct_fmt)
        slice_colors = [palette[i % len(palette)] for i in range(n)]
        if ser[0].get("colors"):
            override = [_resolve_color(c, theme) for c in ser[0]["colors"]]
            for i, c in enumerate(override[:n]):
                slice_colors[i] = c
        # ---- 右侧纵向图例（类别 + 数值/占比） ----
        leg_rows: list[tuple[str, str, str]] = []
        if legend:
            for ci, cat in enumerate(cats):
                pct = vals[ci] / total * 100.0
                if legend_values == "none":
                    vtxt = ""
                elif legend_values == "value":
                    vtxt = fmt(vals[ci])
                elif legend_values == "both":
                    vtxt = f"{fmt(vals[ci])} · {pfmt(pct)}"
                else:
                    vtxt = pfmt(pct)
                leg_rows.append((cat, slice_colors[ci], vtxt))
        body_top = y + header_h + (8.0 if header_h else 4.0)
        body_h = h - (body_top - y) - 6.0
        if leg_rows:
            max_name_w = max(_measure(r[0], body_font, theme, 10.0) for r in leg_rows)
            max_val_w = max((_measure(r[2], body_font, theme, 9.5) for r in leg_rows), default=0.0)
            legend_w = 16.0 + max_name_w + ((10.0 + max_val_w) if max_val_w > 0 else 0.0) + 4.0
            legend_w = min(max(legend_w, 80.0), w * 0.46)
            lx = x + w - legend_w
            row_h = min(26.0, max(15.0, body_h / max(1, len(leg_rows))))
            tot_h = row_h * len(leg_rows)
            ly0 = body_top + max(0.0, (body_h - tot_h) / 2.0)
            for i, (cat, color, vtxt) in enumerate(leg_rows):
                ry = ly0 + i * row_h
                idx = len(result["legend"])
                nm_dot = f"{name}.legend.{idx}"
                slide.ellipse(nm_dot, lx + 1.0, ry + (row_h - 6.0) / 2.0, 6.0, 6.0, fill=color)
                result["legend"].append(nm_dot)
                name_w = max(20.0, legend_w - 16.0 - ((max_val_w + 10.0) if vtxt else 0.0))
                add_text(f"legend-text.{idx}", lx + 12.0, ry, name_w, row_h, cat, 10.0, ink, valign="middle", line_spacing=1.0)
                result["legend_texts"].append(f"{name}.legend-text.{idx}")
                if vtxt:
                    add_text(f"legend-value.{idx}", x + w - max_val_w - 2.0, ry, max_val_w + 4.0, row_h, vtxt, 9.5, muted,
                             align="right", valign="middle", line_spacing=1.0)
            area_right = x + w - legend_w - 14.0
        else:
            area_right = x + w
        area_left = x
        area_w = area_right - area_left
        if area_w < 48 or body_h < 54:
            raise ValueError(f"chart {name!r} pie/donut area is too small ({area_w:.1f} x {body_h:.1f} pt)")
        radius = (min(area_w, body_h) - 8.0) / 2.0
        cx = (area_left + area_right) / 2.0
        cy = body_top + body_h / 2.0
        bx, by, bw, bh = cx - radius, cy - radius, 2.0 * radius, 2.0 * radius
        slices: list[Optional[str]] = [None] * n
        slice_labels: list[Optional[str]] = [None] * n
        nonzero = [i for i, v in enumerate(vals) if v > 1e-12]
        full = len(nonzero) == 1
        cum = 0.0
        for ci, v in enumerate(vals):
            color = slice_colors[ci]
            sweep = v / total * 360.0
            if v <= 1e-12:
                continue
            nm = f"{name}.slice.{ci}"
            mid = -90.0 if full else start + cum + sweep / 2.0
            if full:
                if k == "pie":
                    slide.ellipse(nm, bx, by, bw, bh, fill=color)
                else:
                    _add_donut_ring(slide, nm, bx, by, bw, bh, color, hole, 0.0, 360.0)
                slices[ci] = nm
            else:
                g = min(float(gap), sweep * 0.42) if gap > 0 else 0.0
                a0 = start + cum + g / 2.0
                sw = sweep - g
                if sw <= 0.05:
                    cum += sweep
                    continue
                oa0 = a0 % 360.0
                if k == "pie":
                    _add_pie_slice(slide, nm, bx, by, bw, bh, color, oa0, sw)
                else:
                    _add_donut_ring(slide, nm, bx, by, bw, bh, color, hole, oa0, sw)
                slices[ci] = nm
            if show_values:
                pct = v / total * 100.0
                if label_mode == "value":
                    lab = fmt(v)
                elif label_mode == "both":
                    lab = f"{fmt(v)} · {pfmt(pct)}"
                else:
                    lab = pfmt(pct)
                lw_ = max(_measure(lab, body_font, theme, 10.0, bold=True), 20.0) + 6.0
                lh_ = 10.0 * 1.42
                rad_mid = (radius * (1.0 + hole) / 2.0) if k == "donut" else radius * 0.64
                skip = False
                if k == "pie":
                    skip = sweep < 22.0
                else:
                    band_w = radius * (1.0 - hole)
                    skip = (sweep - (min(float(gap), sweep * 0.42) if not full and gap > 0 else 0.0) < 26.0 or band_w < lh_ + 3.0
                            or band_w * math.radians(sweep) * 0.46 < lw_ * 0.5)
                if not skip:
                    mx = cx + rad_mid * math.cos(math.radians(mid))
                    my = cy + rad_mid * math.sin(math.radians(mid))
                    add_text(f"slice-label.{ci}", mx - lw_ / 2.0, my - lh_ / 2.0, lw_, lh_, lab, 10.0,
                             readable_on(color, dark=darkc, light=lightc), bold=True, align="center", valign="middle", line_spacing=1.0)
                    slice_labels[ci] = f"{name}.slice-label.{ci}"
            cum += sweep
        if k == "donut" and show_total:
            tf_src = opts.pop("total_format", None)
            if tf_src is None:
                tf_src = "{:,.0f}" if str(value_format) == "{:.0f}" else value_format
            if center_text is not None:
                big = str(center_text)
            else:
                try:
                    big = _make_formatter(tf_src)(total)
                except Exception:
                    big = fmt(total)
            cw_ = max(20.0, 2.0 * radius * hole * 0.88)
            big_size = min(28.0, max(12.0, radius * 0.30))
            while big_size > 9.0 and _measure(big, body_font, theme, big_size, bold=True) > cw_:
                big_size -= 1.0
            bh_ = big_size * 1.28
            small = center_label if center_label is not None else "总计"
            sh_ = 9.0 * 1.45
            if small:
                big_y = cy - bh_ * 0.64
                small_y = cy + bh_ * 0.40
            else:
                big_y = cy - bh_ / 2.0
                small_y = cy
            add_text("total", cx - cw_ / 2.0, big_y, cw_, bh_, big, big_size, ink, bold=True, align="center", valign="middle", line_spacing=1.05)
            result["total"] = f"{name}.total"
            if small:
                add_text("total-label", cx - cw_ / 2.0, small_y, cw_, sh_, str(small), 9.0, muted, align="center", valign="middle", line_spacing=1.1)
                result["total_label"] = f"{name}.total-label"
        result["slices"] = slices
        result["labels"] = slice_labels
        result["series_shapes"] = [slices]

    if opts:
        raise TypeError(f"chart() got unexpected keyword argument(s): {', '.join(sorted(opts))}")
    return result


# ===========================================================================
# OOXML / python-pptx 写出
# ===========================================================================
def _insert_spPr_child(spPr: Any, el: Any) -> None:
    """按 spPr 子元素顺序（xfrm, geom, fill, ln, effectLst, ... extLst）插入元素。"""
    for tag in ("a:ln", "a:effectLst", "a:effectDag", "a:scene3d", "a:sp3d", "a:extLst"):
        node = spPr.find(qn(tag))
        if node is not None:
            node.addprevious(el)
            return
    spPr.append(el)


def _set_shape_fill_xml(spPr: Any, fill: Optional[dict]) -> None:
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:blipFill", "a:pattFill", "a:grpFill"):
        old = spPr.find(qn(tag))
        if old is not None:
            spPr.remove(old)
    if not fill:
        el = etree.Element(qn("a:noFill"))
    elif fill.get("type") == "solid":
        el = etree.Element(qn("a:solidFill"))
        clr = etree.SubElement(el, qn("a:srgbClr"))
        clr.set("val", fill["color"])
        op = _clamp(float(fill.get("opacity", 1.0)), 0.0, 1.0)
        if op < 0.999:
            a = etree.SubElement(clr, qn("a:alpha"))
            a.set("val", str(int(round(op * 100000))))
    else:
        el = etree.Element(qn("a:gradFill"))
        el.set("rotWithShape", "1")
        gsLst = etree.SubElement(el, qn("a:gsLst"))
        for pos, color, op in fill.get("stops") or []:
            gs = etree.SubElement(gsLst, qn("a:gs"))
            gs.set("pos", str(int(round(_clamp(pos, 0.0, 1.0) * 100000))))
            c = etree.SubElement(gs, qn("a:srgbClr"))
            c.set("val", color)
            op = _clamp(float(op), 0.0, 1.0)
            if op < 0.999:
                a = etree.SubElement(c, qn("a:alpha"))
                a.set("val", str(int(round(op * 100000))))
        lin = etree.SubElement(el, qn("a:lin"))
        lin.set("ang", str(int(round((float(fill.get("angle", 0.0)) % 360.0) * 60000))))
        lin.set("scaled", "1")
    _insert_spPr_child(spPr, el)


def _apply_line_xml(shp: Any, line: Optional[dict], begin_arrow: bool = False, end_arrow: bool = False) -> None:
    spPr = shp._element.spPr
    old = spPr.find(qn("a:ln"))
    if old is not None:
        spPr.remove(old)
    ln = etree.Element(qn("a:ln"))
    if not line or not line.get("color"):
        ln.set("w", "0")
        etree.SubElement(ln, qn("a:noFill"))
    else:
        w = max(0.25, float(line["width"]))
        ln.set("w", str(int(round(w * 12700))))
        ln.set("cap", "rnd")
        sf = etree.SubElement(ln, qn("a:solidFill"))
        clr = etree.SubElement(sf, qn("a:srgbClr"))
        clr.set("val", line["color"])
        op = _clamp(float(line.get("opacity", 1.0)), 0.0, 1.0)
        if op < 0.999:
            a = etree.SubElement(clr, qn("a:alpha"))
            a.set("val", str(int(round(op * 100000))))
        dash = line.get("dash")
        if dash:
            if isinstance(dash, str):
                preset = _DASH_PRESET.get(dash)
                if preset:
                    pd = etree.SubElement(ln, qn("a:prstDash"))
                    pd.set("val", preset)
            else:
                cd = etree.SubElement(ln, qn("a:custDash"))
                vals = list(dash)
                for di in range(0, len(vals) - 1, 2):
                    ds = etree.SubElement(cd, qn("a:ds"))
                    ds.set("d", str(max(1, int(round(float(vals[di]) * w * 100000)))))
                    ds.set("sp", str(max(1, int(round(float(vals[di + 1]) * w * 100000)))))
        etree.SubElement(ln, qn("a:round"))
        if begin_arrow or end_arrow:
            if begin_arrow:
                he = etree.SubElement(ln, qn("a:headEnd"))
                he.set("type", "triangle"); he.set("w", "med"); he.set("len", "med")
            if end_arrow:
                te = etree.SubElement(ln, qn("a:tailEnd"))
                te.set("type", "triangle"); te.set("w", "med"); te.set("len", "med")
    eff = spPr.find(qn("a:effectLst"))
    if eff is not None:
        eff.addprevious(ln)
    else:
        spPr.append(ln)


def _apply_shadow_xml(shp: Any, shadow: Optional[dict]) -> None:
    spPr = shp._element.spPr
    old = spPr.find(qn("a:effectLst"))
    if old is not None:
        spPr.remove(old)
    eff = etree.Element(qn("a:effectLst"))
    if shadow:
        sh = etree.SubElement(eff, qn("a:outerShdw"))
        sh.set("blurRad", str(int(round(max(0.0, float(shadow.get("blur", 10.0))) * 12700))))
        sh.set("dist", str(int(round(float(shadow.get("dist", 4.0)) * 12700))))
        sh.set("dir", str(int(round((float(shadow.get("dir", 90.0)) % 360.0) * 60000))))
        sh.set("algn", "ctr")
        sh.set("rotWithShape", "0")
        clr = etree.SubElement(sh, qn("a:srgbClr"))
        clr.set("val", shadow.get("color") or "000000")
        a = etree.SubElement(clr, qn("a:alpha"))
        a.set("val", str(int(round(_clamp(float(shadow.get("opacity", 0.16)), 0.0, 1.0) * 100000))))
    ln = spPr.find(qn("a:ln"))
    if ln is not None:
        ln.addnext(eff)
    else:
        _insert_spPr_child(spPr, eff)


def _ring_custgeom_xml(ring: dict) -> str:
    """环形扇段的自定义几何（外弧 + 内弧反向闭合），支持任意 hole 比例与跨 360° 的扇段。"""
    hole = _clamp(float(ring.get("hole", 0.62)), 0.05, 0.95)
    start = float(ring.get("start", 0.0))
    sweep = float(ring.get("sweep", 360.0))
    if sweep <= 0.01:
        sweep = 0.01
    C = 50000.0
    RO = 50000.0
    RI = RO * hole

    def pt(ang: float, r: float) -> tuple[float, float]:
        a = math.radians(ang)
        return C + r * math.cos(a), C + r * math.sin(a)

    chunks: list[tuple[float, float]] = []
    rem = sweep
    cur = start
    while rem > 1e-6:
        stp = min(rem, 180.0)
        chunks.append((cur, stp))
        cur += stp
        rem -= stp
    ox, oy = pt(start, RO)
    ix, iy = pt(start + sweep, RI)
    parts: list[str] = []
    parts.append('<a:moveTo><a:pt x="%d" y="%d"/></a:moveTo>' % (round(ox), round(oy)))
    for a, sw in chunks:
        parts.append('<a:arcTo wR="%d" hR="%d" stAng="%d" swAng="%d"/>' % (round(RO), round(RO), round(a * 60000), round(sw * 60000)))
    parts.append('<a:lnTo><a:pt x="%d" y="%d"/></a:lnTo>' % (round(ix), round(iy)))
    for a, sw in reversed(chunks):
        parts.append('<a:arcTo wR="%d" hR="%d" stAng="%d" swAng="%d"/>' % (round(RI), round(RI), round((a + sw) * 60000), round(-sw * 60000)))
    parts.append('<a:close/>')
    return ('<a:custGeom xmlns:a="%s"><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="l" t="t" r="r" b="b"/>'
            '<a:pathLst><a:path w="100000" h="100000">%s</a:path></a:pathLst></a:custGeom>') % (A_NS, "".join(parts))


def _set_east_asian_fonts(rPr: Any, family: str, theme: Theme, text: str) -> None:
    """在 a:rPr 中设置 a:latin / a:ea / a:cs：纯拉丁文本按与预览相同的族名回退规则选拉丁字体，
    拉丁字体遇到中文时 ea 回退主题正文字体。"""
    fam = str(family or theme.f("body"))
    latin_face = fam if has_cjk(text) else preview_latin_family(fam)
    ea_face = theme.f("body") if _is_latin_family(fam) else fam
    latin = rPr.find(qn("a:latin"))
    if latin is None:
        latin = etree.SubElement(rPr, qn("a:latin"))
    latin.set("typeface", latin_face)
    for tag in ("a:ea", "a:cs"):
        old = rPr.find(qn(tag))
        if old is not None:
            rPr.remove(old)
    ea = etree.Element(qn("a:ea"))
    ea.set("typeface", ea_face)
    latin.addnext(ea)
    cs = etree.Element(qn("a:cs"))
    cs.set("typeface", latin_face)
    ea.addnext(cs)


def _set_color_alpha(rPr: Any, opacity: float) -> None:
    sf = rPr.find(qn("a:solidFill"))
    if sf is None:
        return
    clr = sf.find(qn("a:srgbClr"))
    if clr is None:
        return
    old = clr.find(qn("a:alpha"))
    if old is not None:
        clr.remove(old)
    a = etree.SubElement(clr, qn("a:alpha"))
    a.set("val", str(int(round(_clamp(opacity, 0.0, 1.0) * 100000))))


def _style_ppt_run(run_obj: Any, run: dict, theme: Theme) -> None:
    f = run_obj.font
    f.size = Pt(max(0.5, round(float(run["size"]), 2)))
    f.bold = bool(run.get("bold"))
    f.italic = bool(run.get("italic"))
    family = str(run.get("ooxml_font") or run.get("font") or theme.f("body"))
    text = str(run.get("text", ""))
    f.name = family if has_cjk(text) else preview_latin_family(family)
    f.color.rgb = RGBColor.from_string(str(run["color"]).upper())
    rPr = run_obj._r.get_or_add_rPr()
    rPr.set("lang", "zh-CN" if has_cjk(text) else "en-US")
    rPr.set("altLang", "en-US")
    tracking = float(run.get("tracking", 0.0) or 0.0)
    spc = int(round(tracking * 100))
    if spc:
        rPr.set("spc", str(spc))
    _set_east_asian_fonts(rPr, family, theme, text)
    op = float(run.get("opacity", 1.0))
    if op < 0.999:
        _set_color_alpha(rPr, op)


def _style_end_para(p: Any, pdata: dict) -> None:
    a_p = p._p
    end = a_p.find(qn("a:endParaRPr"))
    if end is None:
        end = etree.SubElement(a_p, qn("a:endParaRPr"))
    sz = int(round(float(pdata.get("max_size", 18.0)) * 100))
    end.set("sz", str(max(100, sz)))
    end.set("lang", "zh-CN")
    end.set("altLang", "en-US")
    end.set("dirty", "0")


def _ppt_add_text(ps: Any, ref: ShapeRef, slide: Slide) -> None:
    theme = slide.theme
    meta = ref.meta
    shp = ps.shapes.add_textbox(Pt(ref.x), Pt(ref.y), Pt(max(ref.w, 0.1)), Pt(max(ref.h, 0.1)))
    shp.name = ref.name
    tf = shp.text_frame
    tf.word_wrap = True
    try:
        tf.auto_size = MSO_AUTO_SIZE.NONE
    except Exception:
        pass
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    layout = meta["layout"]
    tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}.get(layout.get("valign", "top"), MSO_ANCHOR.TOP)
    first = True
    for pdata in layout["paras"]:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}.get(pdata.get("align", "left"), PP_ALIGN.LEFT)
        try:
            p.line_spacing = Pt(round(max(1.0, float(pdata.get("advance", 18.0))), 2))
        except Exception:
            pass
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        for run in pdata.get("runs") or []:
            if not run.get("text"):
                continue
            r = p.add_run()
            r.text = run["text"]
            _style_ppt_run(r, run, theme)
        _style_end_para(p, pdata)
    ref.shape = shp
    ref.shape_id = shp.shape_id


def _ppt_add_shape(ps: Any, ref: ShapeRef, slide: Slide) -> None:
    meta = ref.meta
    theme = slide.theme
    geom = meta.get("geom", "rect")
    W, Hh = max(float(ref.w), 0.01), max(float(ref.h), 0.01)
    if geom == "ellipse":
        shp = ps.shapes.add_shape(MSO_SHAPE.OVAL, Pt(ref.x), Pt(ref.y), Pt(W), Pt(Hh))
    elif geom == "pie":
        shp = ps.shapes.add_shape(MSO_SHAPE.PIE, Pt(ref.x), Pt(ref.y), Pt(W), Pt(Hh))
        pie = meta.get("pie") or {}
        start = float(pie.get("start", 0.0)) % 360.0
        sweep = _clamp(float(pie.get("sweep", 0.0)), 0.01, 359.9)
        try:
            shp.adjustments[0] = start * 0.6
            shp.adjustments[1] = ((start + sweep) % 360.0) * 0.6
        except Exception:
            pass
    elif geom == "round" and float(meta.get("radius", 0.0) or 0.0) > 0.01:
        shp = ps.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Pt(ref.x), Pt(ref.y), Pt(W), Pt(Hh))
        try:
            shp.adjustments[0] = _clamp(float(meta["radius"]) / max(0.01, min(W, Hh)), 0.0, 0.5)
        except Exception:
            pass
    elif geom == "ring":
        shp = ps.shapes.add_shape(MSO_SHAPE.RECTANGLE, Pt(ref.x), Pt(ref.y), Pt(W), Pt(Hh))
        spPr = shp._element.spPr
        prst = spPr.find(qn("a:prstGeom"))
        if prst is not None:
            spPr.replace(prst, parse_xml(_ring_custgeom_xml(meta.get("ring") or {})))
    else:
        shp = ps.shapes.add_shape(MSO_SHAPE.RECTANGLE, Pt(ref.x), Pt(ref.y), Pt(W), Pt(Hh))
    shp.name = ref.name
    spPr = shp._element.spPr
    _set_shape_fill_xml(spPr, meta.get("fill"))
    _apply_line_xml(shp, meta.get("line"))
    _apply_shadow_xml(shp, meta.get("shadow"))
    ref.shape = shp
    ref.shape_id = shp.shape_id


def _ppt_add_line(ps: Any, ref: ShapeRef) -> None:
    meta = ref.meta
    shp = ps.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Pt(meta["x1"]), Pt(meta["y1"]), Pt(meta["x2"]), Pt(meta["y2"]))
    shp.name = ref.name
    _apply_line_xml(shp, meta.get("line"), bool(meta.get("begin_arrow")), bool(meta.get("end_arrow")))
    ref.shape = shp
    ref.shape_id = shp.shape_id


def _ppt_add_freeform(ps: Any, ref: ShapeRef) -> None:
    meta = ref.meta
    pts = meta["points"]
    prec = 4.0
    fb = ps.shapes.build_freeform(float(pts[0][0]) * prec, float(pts[0][1]) * prec, scale=Pt(1.0) / prec)
    fb.add_line_segments([(float(px) * prec, float(py) * prec) for px, py in pts[1:]], close=bool(meta.get("close", True)))
    shp = fb.convert_to_shape()
    shp.name = ref.name
    spPr = shp._element.spPr
    _set_shape_fill_xml(spPr, meta.get("fill"))
    _apply_line_xml(shp, meta.get("line"), bool(meta.get("begin_arrow")), bool(meta.get("end_arrow")))
    _apply_shadow_xml(shp, meta.get("shadow"))
    ref.shape = shp
    ref.shape_id = shp.shape_id


def _ppt_add_icon(ps: Any, ref: ShapeRef) -> None:
    pic = ps.shapes.add_picture(ref.meta["png"], Pt(ref.x), Pt(ref.y), width=Pt(max(ref.w, 0.1)), height=Pt(max(ref.h, 0.1)))
    pic.name = ref.name
    ref.shape = pic
    ref.shape_id = pic.shape_id


def _ppt_add_media(ps: Any, ref: ShapeRef, slide: Slide, asset_dir: Path, runtime_issues: list[dict]) -> None:
    meta = ref.meta
    theme = slide.theme
    src = Path(str(meta.get("src", "")))
    if not src.is_file():
        runtime_issues.append({"code": "missing_image", "slide": slide.index, "shape": ref.name,
                               "message": f"图片来源不存在，已跳过嵌入：{src}"})
        return
    slug = re.sub(r"[^0-9A-Za-z_-]+", "_", ref.name)[:28] or "image"
    digest = hashlib.md5((ref.name + src.name).encode("utf-8")).hexdigest()[:6]
    base = f"s{slide.index:02d}_{digest}_{slug}"
    try:
        if meta.get("is_gif"):
            from PIL import Image as _Image
            im = _Image.open(src)
            try:
                im.seek(0)
            except Exception:
                pass
            frame = im.convert("RGB")
            tw, th = max(1, int(round(ref.w * 2.0))), max(1, int(round(ref.h * 2.0)))
            frame = frame.resize((tw, th), _Image.LANCZOS)
            png_path = asset_dir / f"{base}_frame0.png"
            frame.save(png_path, "PNG")
            meta["png"] = str(png_path)
            pic = ps.shapes.add_picture(str(src), Pt(ref.x), Pt(ref.y), width=Pt(ref.w), height=Pt(ref.h))
        else:
            dst = asset_dir / f"{base}.png"
            kw = dict(fit=meta.get("fit", "cover"), radius_px=int(round(float(meta.get("radius", 0.0)) * 2.0)),
                      grayscale=bool(meta.get("grayscale")), duotone=tuple(meta["duotone"]) if meta.get("duotone") else None,
                      tint=tuple(meta["tint"]) if meta.get("tint") else None,
                      overlay=tuple(meta["overlay"]) if meta.get("overlay") else None,
                      blur=float(meta.get("blur", 0.0) or 0.0), grain=float(meta.get("grain", 0.0) or 0.0),
                      border_color=meta.get("border_color"), border_px=int(meta.get("border_px", 0) or 0))
            try:
                out = prepare_image(str(src), str(dst), max(1, int(round(ref.w * 2.0))), max(1, int(round(ref.h * 2.0))), **kw)
            except ModuleNotFoundError:
                kw["grain"] = 0.0
                out = prepare_image(str(src), str(dst), max(1, int(round(ref.w * 2.0))), max(1, int(round(ref.h * 2.0))), **kw)
                runtime_issues.append({"code": "grain_skipped", "slide": slide.index, "shape": ref.name,
                                       "message": "主机缺少 numpy，grain 颗粒效果已跳过（仅影响预览/静态图，不影响 PPT 结构）", "severity": "warning"})
            meta["png"] = out
            pic = ps.shapes.add_picture(out, Pt(ref.x), Pt(ref.y), width=Pt(ref.w), height=Pt(ref.h))
        pic.name = ref.name
        op = float(meta.get("opacity", 1.0))
        if op < 0.999:
            blips = pic._element.findall(".//" + qn("a:blip"))
            if blips:
                amf = etree.SubElement(blips[0], qn("a:alphaModFix"))
                amf.set("amt", str(int(round(_clamp(op, 0.0, 1.0) * 100000))))
        ref.shape = pic
        ref.shape_id = pic.shape_id
    except Exception as exc:
        runtime_issues.append({"code": "image_embed_failed", "slide": slide.index, "shape": ref.name,
                               "message": f"图片处理/嵌入失败：{type(exc).__name__}: {exc}"})


def _apply_tc_borders(cell: Any, sides: dict) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        old = tcPr.find(qn(tag))
        if old is not None:
            tcPr.remove(old)
    for idx, key in enumerate(("L", "R", "T", "B")):
        ln = etree.Element(qn("a:ln" + key))
        spec = sides.get(key)
        if spec is None:
            ln.set("w", "0")
            etree.SubElement(ln, qn("a:noFill"))
        else:
            color, width = spec
            ln.set("w", str(max(1, int(round(float(width) * 12700)))))
            ln.set("cap", "flat")
            ln.set("cmpd", "sng")
            ln.set("algn", "ctr")
            sf = etree.SubElement(ln, qn("a:solidFill"))
            clr = etree.SubElement(sf, qn("a:srgbClr"))
            clr.set("val", color)
            pd = etree.SubElement(ln, qn("a:prstDash"))
            pd.set("val", "solid")
        tcPr.insert(idx, ln)


def _ppt_add_table(ps: Any, ref: ShapeRef, slide: Slide) -> None:
    meta = ref.meta
    theme = slide.theme
    header = meta.get("header") or []
    rows = meta.get("rows") or []
    ncols = len(meta["col_widths"])
    nrows = (1 if header else 0) + len(rows)
    if nrows == 0 or ncols == 0:
        return
    total_h = float(meta["header_h"]) + sum(float(v) for v in meta.get("row_heights") or [])
    gf = ps.shapes.add_table(nrows, ncols, Pt(ref.x), Pt(ref.y), Pt(meta["w"]), Pt(total_h))
    gf.name = ref.name
    table = gf.table
    tbl = table._tbl
    tblPr = tbl.tblPr
    try:
        tblPr.set("firstRow", "0")
        tblPr.set("bandRow", "0")
        style_el = tblPr.find(qn("a:tableStyleId"))
        if style_el is not None:
            style_el.text = _NO_STYLE_GUID
    except Exception:
        pass
    for i, cw in enumerate(meta["col_widths"]):
        table.columns[i].width = Pt(float(cw))
    heights = ([float(meta["header_h"])] if header else []) + [float(v) for v in meta.get("row_heights") or []]
    for i, rh in enumerate(heights):
        table.rows[i].height = Pt(max(1.0, rh))
    hfill = meta.get("header_fill")
    bfill = meta.get("band_fill")
    body_fill = meta.get("body_fill")
    border_color = meta.get("border_color")
    border_width = float(meta.get("border_width", 0.75))
    rule_color = meta.get("rule_color")
    rule_width = float(meta.get("rule_width", 0.6))
    outer = bool(meta.get("outer_border"))
    pad_x, pad_y = float(meta.get("pad_x", 7.0)), float(meta.get("pad_y", 4.0))
    for ri in range(len(heights)):
        is_header = bool(header) and ri == 0
        body_i = ri - (1 if header else 0)
        for ci in range(ncols):
            cell = table.cell(ri, ci)
            if is_header:
                cd = header[ci]
                fill_hex = cd.get("fill") or hfill
            else:
                cd = rows[body_i][ci] if body_i < len(rows) and ci < len(rows[body_i]) else {"text": "", "color": meta.get("text_color"), "layout": _pv.layout_text([[]], 1, 1, "left", "middle", 1.16, 12)}
                fill_hex = cd.get("fill") or (bfill if (meta.get("band") and body_i % 2 == 1) else body_fill)
            sides: dict[str, Any] = {"L": None, "R": None, "T": None, "B": None}
            if border_color:
                if is_header:
                    sides["B"] = (border_color, border_width)
                elif body_i < len(rows) - 1 or outer:
                    sides["B"] = (border_color, border_width)
            if rule_color and not is_header and ci < ncols - 1:
                sides["R"] = (rule_color, rule_width)
            if outer and border_color:
                if is_header and ri == 0:
                    sides["T"] = (border_color, border_width)
                if ci == 0:
                    sides["L"] = (border_color, border_width)
                if ci == ncols - 1:
                    sides["R"] = (border_color, border_width)
                if not is_header and body_i == len(rows) - 1:
                    sides["B"] = (border_color, border_width)
            _apply_tc_borders(cell, sides)
            try:
                if fill_hex:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(str(fill_hex).upper())
                else:
                    cell.fill.background()
            except Exception:
                pass
            cell.margin_left = Pt(pad_x)
            cell.margin_right = Pt(pad_x)
            cell.margin_top = Pt(pad_y)
            cell.margin_bottom = Pt(pad_y)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = cell.text_frame
            tf.word_wrap = True
            layout = cd.get("layout") or {"paras": []}
            first = True
            for pdata in layout.get("paras") or []:
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}.get(pdata.get("align", cd.get("align", "left")), PP_ALIGN.LEFT)
                try:
                    p.line_spacing = Pt(round(max(1.0, float(pdata.get("advance", 14.0))), 2))
                except Exception:
                    pass
                p.space_before = Pt(0)
                p.space_after = Pt(0)
                for run in pdata.get("runs") or []:
                    if not run.get("text"):
                        continue
                    r = p.add_run()
                    r.text = run["text"]
                    _style_ppt_run(r, run, theme)
                _style_end_para(p, pdata)
            if first:
                _style_end_para(tf.paragraphs[0], {"max_size": float(cd.get("size", 12.0))})
    ref.shape = gf
    ref.shape_id = gf.shape_id


def _ppt_add_ref(ps: Any, ref: ShapeRef, slide: Slide, asset_dir: Path, runtime_issues: list[dict]) -> None:
    k = ref.kind
    if k in ("text", "rich"):
        _ppt_add_text(ps, ref, slide)
    elif k == "shape":
        _ppt_add_shape(ps, ref, slide)
    elif k == "line":
        _ppt_add_line(ps, ref)
    elif k in ("polygon", "polyline"):
        _ppt_add_freeform(ps, ref)
    elif k == "icon":
        _ppt_add_icon(ps, ref)
    elif k in ("image", "gif"):
        _ppt_add_media(ps, ref, slide, asset_dir, runtime_issues)
    elif k == "table":
        _ppt_add_table(ps, ref, slide)
    else:  # pragma: no cover
        raise ValueError(f"unknown shape kind {k!r}")


def _build_presentation(deck: "Deck", asset_dir: Path, runtime_issues: list[dict]) -> Any:
    prs = Presentation()
    prs.slide_width = Pt(deck.width)
    prs.slide_height = Pt(deck.height)
    for s in deck.slides:
        for ref in s.shapes:
            ref.shape = None
            ref.shape_id = None
    try:
        cp = prs.core_properties
        cp.title = deck.title or "Presentation"
        cp.author = deck.author or "Guncat Office Studio"
        cp.subject = deck.theme.label
        cp.last_modified_by = deck.author or "Guncat Office Studio"
        cp.comments = "Generated by Guncat Office Studio v4 (Pillow preview; native editable OOXML)."
        cp.keywords = ("Guncat Office Studio; PPTX; editable; AI-generated" if deck.aigc
                       else "Guncat Office Studio; PPTX; editable")
    except Exception:
        pass
    blank = prs.slide_layouts[6]
    for s in deck.slides:
        ps = prs.slides.add_slide(blank)
        try:
            ps._element.cSld.set("name", s.name)
        except Exception:
            pass
        try:
            ps.background.fill.solid()
            ps.background.fill.fore_color.rgb = RGBColor.from_string(deck.theme.c("bg"))
        except Exception:
            pass
        for ref in s.shapes:
            try:
                _ppt_add_ref(ps, ref, s, asset_dir, runtime_issues)
            except Exception as exc:
                runtime_issues.append({"code": "build_error", "slide": s.index, "shape": ref.name,
                                       "message": f"生成 PPTX 形状失败：{type(exc).__name__}: {exc}"})
        note = "\n".join([x for x in (s._notes_title, s._notes_text) if x and x.strip()])
        if note.strip():
            try:
                ps.notes_slide.notes_text_frame.text = note
            except Exception as exc:
                runtime_issues.append({"code": "notes_error", "slide": s.index, "shape": None,
                                       "message": f"写入备注失败：{type(exc).__name__}: {exc}"})
    return prs


# ===========================================================================
# QA 辅助
# ===========================================================================
def _point_in_poly(px: float, py: float, pts: Sequence[tuple[float, float]]) -> bool:
    inside = False
    n = len(pts)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _hit_fill_shape(sh: ShapeRef, px: float, py: float) -> bool:
    if px < sh.x or px > sh.x + sh.w or py < sh.y or py > sh.y + sh.h:
        return False
    k = sh.kind
    m = sh.meta
    if k == "polygon":
        return _point_in_poly(px, py, m.get("points") or [])
    if k != "shape":
        return False
    geom = m.get("geom", "rect")
    if geom == "rect" or geom == "round":
        return True
    cx, cy = sh.x + sh.w / 2.0, sh.y + sh.h / 2.0
    if sh.w <= 0 or sh.h <= 0:
        return False
    if geom == "ellipse":
        return ((px - cx) / (sh.w / 2.0)) ** 2 + ((py - cy) / (sh.h / 2.0)) ** 2 <= 1.0 + 1e-6
    ro = min(sh.w, sh.h) / 2.0
    d = math.hypot(px - cx, py - cy)
    if geom == "ring":
        ring = m.get("ring") or {}
        ri = ro * float(ring.get("hole", 0.62))
        if d > ro + 1e-6 or d < ri - 1e-6:
            return False
        sweep = float(ring.get("sweep", 360.0))
        if sweep >= 359.999:
            return True
        ang = math.degrees(math.atan2(py - cy, px - cx))
        rel = (ang - float(ring.get("start", 0.0))) % 360.0
        return rel <= sweep + 1e-6
    if geom == "pie":
        if d > ro + 1e-6:
            return False
        pie = m.get("pie") or {}
        ang = math.degrees(math.atan2(py - cy, px - cx))
        rel = (ang - float(pie.get("start", 0.0))) % 360.0
        return rel <= float(pie.get("sweep", 0.0)) + 1e-6
    return True


def _fill_avg(fill: Optional[dict]) -> tuple[Optional[str], float]:
    if not fill:
        return None, 0.0
    if fill.get("type") == "solid":
        return fill["color"], float(fill.get("opacity", 1.0))
    stops = fill.get("stops") or []
    if not stops:
        return None, 0.0
    r = g = b = 0.0
    a = 0.0
    wsum = 0.0
    for pos, color, op in stops:
        cr, cg, cb = hex_to_rgb(color)
        w_ = 1.0 + 0.0 * pos
        r += cr * w_; g += cg * w_; b += cb * w_; a += float(op) * w_; wsum += w_
    if wsum <= 0:
        return None, 0.0
    return rgb_to_hex([r / wsum, g / wsum, b / wsum]), a / wsum


def _bg_at(slide: Slide, index: int, px: float, py: float) -> Optional[str]:
    """估算某图元中心点下方的背景色（用于文本对比度检查）。

    自下而上复合：图片 / GIF / 表格视为"未知底"；若其后有（不透明）填充完全覆盖该点，
    仍可给出确定背景；半透明填充叠在未知底上、或最终仍被图片覆盖时返回 None（无法判定）。
    """
    bg = slide.theme.c("bg")
    unknown = False
    for i in range(index):
        sh = slide.shapes[i]
        k = sh.kind
        m = sh.meta
        if k in ("image", "gif", "table"):
            if sh.x <= px <= sh.x + sh.w and sh.y <= py <= sh.y + sh.h:
                unknown = True
            continue
        fc: Optional[str] = None
        fa = 0.0
        if k == "shape":
            fill = m.get("fill")
            if fill and _hit_fill_shape(sh, px, py):
                fc, fa = _fill_avg(fill)
        elif k == "polygon":
            fill = m.get("fill")
            if fill and _point_in_poly(px, py, m.get("points") or []):
                fc, fa = _fill_avg(fill)
        if not fc:
            continue
        fa = _clamp(fa, 0.0, 1.0)
        if fa >= 0.999:
            bg = fc
            unknown = False
        elif unknown:
            # 半透明填充叠在图片/表格等未知底图上：仍无法判定
            continue
        else:
            bg = mix(bg, fc, fa)
    return None if unknown else bg


def _shape_extent(sh: ShapeRef) -> tuple[float, float, float, float]:
    k = sh.kind
    m = sh.meta
    if k == "line":
        ln = m.get("line") or {}
        w = float(ln.get("width", 1.0))
        pad = w / 2.0 + (max(6.0, w * 3.2) if (m.get("begin_arrow") or m.get("end_arrow")) else 0.0)
        xs = [float(m["x1"]), float(m["x2"])]
        ys = [float(m["y1"]), float(m["y2"])]
        return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    if k in ("polygon", "polyline"):
        xs = [p[0] for p in m.get("points") or []]
        ys = [p[1] for p in m.get("points") or []]
        if not xs:
            return sh.x, sh.y, sh.x, sh.y
        ln = m.get("line") or {}
        pad = (float(ln.get("width", 1.0)) / 2.0) if ln else 0.0
        if m.get("begin_arrow") or m.get("end_arrow"):
            pad += max(6.0, float(ln.get("width", 1.0)) * 3.2)
        return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    return sh.x, sh.y, sh.x + sh.w, sh.y + sh.h


def _anim_total_ms(slide: Slide) -> float:
    total = 0.0
    prev_start = 0.0
    group_end = 0.0
    for a in slide._animations:
        trig = a.get("trigger", "afterPrev")
        dur = max(1.0, float(a.get("durationMs", 500) or 0))
        dly = max(0.0, float(a.get("delayMs", 0) or 0))
        if trig == "onClick":
            prev_start = 0.0
            group_end = 0.0
            base = 0.0
        elif trig == "withPrev":
            base = prev_start
        else:
            base = group_end
        start = base + dly
        end = start + dur
        total = max(total, end)
        prev_start = start
        group_end = max(group_end, end)
    return total


def _read_aigc(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path, "r") as z:
            if "docProps/custom.xml" not in z.namelist():
                return {"custom_prop": False, "payload": None}
            root = etree.fromstring(z.read("docProps/custom.xml"))
            ns = {"cp": "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties",
                  "vt": "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"}
            for prop in root.findall("cp:property", ns):
                if prop.get("name") == "AIGC":
                    val = prop.find(".//vt:lpwstr", ns)
                    return {"custom_prop": True, "payload": val.text if val is not None else None}
            return {"custom_prop": False, "payload": None}
    except Exception as exc:
        return {"custom_prop": False, "payload": None, "error": f"{type(exc).__name__}: {exc}"}


def _check_package(path: str | Path) -> dict:
    info: dict[str, Any] = {"ok": False, "zip_ok": False, "xml_parts": 0, "bad_xml": [], "slide_parts": 0,
                            "media": [], "has_custom_xml": False, "reopen_ok": False, "reopen_slides": 0,
                            "slide_order_ok": True, "bad_order": []}
    bad_order: list[str] = []
    try:
        with zipfile.ZipFile(str(path), "r") as z:
            bad = z.testzip()
            info["zip_ok"] = bad is None
            names = z.namelist()
            for n in names:
                if n.endswith(".xml") or n.endswith(".rels"):
                    try:
                        etree.fromstring(z.read(n))
                        info["xml_parts"] += 1
                    except Exception:
                        info["bad_xml"].append(n)
                if re.fullmatch(r"ppt/slides/slide\d+\.xml", n):
                    info["slide_parts"] += 1
                    try:
                        root = etree.fromstring(z.read(n))
                        order = ["cSld", "clrMapOvr", "transition", "timing", "extLst"]
                        idx = [order.index(etree.QName(ch).localname) for ch in root if etree.QName(ch).localname in order]
                        if idx != sorted(idx):
                            bad_order.append(n)
                    except Exception:
                        pass
            info["media"] = [n for n in names if n.startswith("ppt/media/")]
            info["has_custom_xml"] = "docProps/custom.xml" in names
    except Exception as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    info["bad_order"] = bad_order
    info["slide_order_ok"] = not bad_order
    try:
        p = Presentation(str(path))
        info["reopen_ok"] = True
        info["reopen_slides"] = len(p.slides)
    except Exception as exc:
        info["reopen_error"] = f"{type(exc).__name__}: {exc}"
    info["ok"] = bool(info["zip_ok"] and not info["bad_xml"] and info["reopen_ok"] and info["slide_order_ok"])
    return info


# ===========================================================================
# Deck
# ===========================================================================
class Deck:
    """演示文稿场景图：持有主题、幻灯片列表与全局设置。"""

    def __init__(self, title: str = "", theme: Any = "editorial-ivory", author: str = "",
                 autoplay: bool = False, hold_ms: int = 1200, aigc: Optional[bool] = None,
                 width: float = DESIGN_W, height: float = DESIGN_H):
        self.title = str(title or "")
        self.theme: Theme = get_theme(theme)
        self.author = str(author or "")
        # None = 跟随应用设置「AI生成标识」(默认关闭); 总开关关闭时即使显式传 True 也不写标识。
        self.aigc = resolve_aigc(aigc)
        self.width = _num(width, "width")
        self.height = _num(height, "height")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Deck width/height must be > 0")
        self.slides: list[Slide] = []
        self._transition_ms = 800
        self._autoplay = bool(autoplay)
        self._hold_ms = max(0, int(hold_ms if hold_ms is not None else 1200))
        self._autoplay_transition = "fade"
        self._runtime_issues: list[dict] = []
        self._last_build: Optional[dict] = None

    def slide(self, name: str = "", transition: Any = None, transition_ms: float = 800, auto_ms: float = 0,
              notes: str = "", notes_title: str = "") -> Slide:
        """新增一页并返回 Slide。transition 可为 'morph'|'fade'|'push'|'wipe'|'cut'|... 或 dict。"""
        s = Slide(self, len(self.slides) + 1, name=name, transition=transition, transition_ms=transition_ms,
                  auto_ms=auto_ms, notes=notes, notes_title=notes_title)
        self.slides.append(s)
        return s

    def autoplay(self, default_transition: str = "fade", hold_ms: int = 1200) -> "Deck":
        """开启自动换片：为缺少切换的页补上 default_transition；每页 advanceAfterMs =
        显式 slide(auto_ms=...) 或 hold_ms + 动画总时长（动画按顺序累计，withPrev 与上一动画同时开始）。"""
        self._autoplay = True
        self._autoplay_transition = str(default_transition or "fade")
        self._hold_ms = max(0, int(hold_ms if hold_ms is not None else 1200))
        for s in self.slides:
            if s._transition_spec is None:
                s.transition(self._autoplay_transition, duration_ms=self._transition_ms)
        self._apply_autoplay()
        return self

    def _apply_autoplay(self) -> None:
        for s in self.slides:
            if s._transition_spec is None:
                s.transition(self._autoplay_transition or "fade", duration_ms=self._transition_ms)
            if not isinstance(s._transition_spec, dict):
                continue
            if s._auto_ms > 0:
                adv = int(round(s._auto_ms))
            else:
                adv = int(round(self._hold_ms + _anim_total_ms(s)))
            s._transition_spec["advanceAfterMs"] = max(1, adv)

    def _ensure_footers(self) -> None:
        """为每页追加可见 AIGC 标识（左下角小字）；幂等，并始终置于最后渲染/序列化。"""
        if not self.aigc:
            return
        bg = self.theme.c("bg")
        ink = self.theme.c("ink")
        muted = self.theme.c("muted")
        col = muted
        for k in range(12):
            if contrast_ratio(col, bg) >= 5.0:
                break
            col = mix(muted, ink, (k + 1) / 12.0)
        if contrast_ratio(col, bg) < 4.8:
            col = ink if contrast_ratio(ink, bg) >= contrast_ratio(bg, "FFFFFF") else "FFFFFF"
        for s in self.slides:
            existing = [r for r in s.shapes if r.name == "_aigc_footer"]
            footer = existing[-1] if existing else None
            if footer is None:
                footer = s.text("_aigc_footer", 26.0, self.height - 20.0, 120.0, 11.0, AIGC_LABEL, size=7.5, color=col,
                                opacity=1.0, line_spacing=1.1)
            elif not s.shapes or s.shapes[-1] is not footer:
                # check() 之后调用方又追加了背景等元素：把 footer 移回末尾，避免被不透明元素遮盖
                try:
                    s.shapes.remove(footer)
                    s.shapes.append(footer)
                except ValueError:
                    pass
            s._footer_added = True

    def _motion_specs(self, serialized_only: bool = False) -> dict:
        specs: dict[int, dict] = {}
        for s in self.slides:
            anims: list[dict] = []
            for a in s._animations:
                d = {k: v for k, v in a.items() if not k.startswith("_")}
                ref = a.get("_ref")
                if isinstance(ref, ShapeRef):
                    if ref.shape_id is None and serialized_only:
                        # 目标在本次构建中未成功写出（如缺图）：丢弃动画，避免沿用旧 id 指向其他形状
                        continue
                    if ref.shape_id is not None:
                        d["target"] = int(ref.shape_id)
                anims.append(d)
            specs[s.index] = {"transition": copy.deepcopy(s._transition_spec), "animations": anims}
        return specs

    # ---- QA ---------------------------------------------------------------
    def check(self) -> dict:
        """对当前场景图做 QA（不写文件）。返回 {'ok','errors','warnings','infos','timeline','morph','slide_info','counts'}。"""
        self._ensure_footers()
        if self._autoplay:
            self._apply_autoplay()
        return self._collect_qa()

    def _collect_qa(self) -> dict:
        issues: list[dict] = []
        seen: set = set()

        def add(sev: str, code: str, slide: Any, shape: Any, msg: str) -> None:
            key = (sev, code, slide, shape, msg)
            if key in seen:
                return
            seen.add(key)
            issues.append({"severity": sev, "code": code, "slide": slide, "shape": shape, "message": msg})

        W, H = self.width, self.height
        if not self.slides:
            add("error", "no_slides", None, None, "Deck 中没有任何幻灯片；请先调用 deck.slide()")
        timeline: list[dict] = []
        morph_report: list[dict] = []
        slide_info: list[dict] = []
        total_shapes = 0
        total_anims = 0
        transition_count = 0
        for s in self.slides:
            total_shapes += len(s.shapes)
            counts: dict[str, int] = {}
            for r in s.shapes:
                counts[r.name] = counts.get(r.name, 0) + 1
            for nm, c in counts.items():
                if c > 1:
                    add("error", "duplicate_name", s.index, nm, f"名称 {nm!r} 在本页重复 {c} 次；动画/Morph 匹配会产生歧义")
            for idx, sh in enumerate(s.shapes):
                m = sh.meta
                kind = sh.kind
                if kind in ("text", "rich"):
                    lay = m.get("layout") or {}
                    plain = str(m.get("plain", ""))
                    if not plain.strip():
                        add("warning", "empty_text", s.index, sh.name, "文本框内容为空")
                    if not lay.get("fits_h", True) or not lay.get("fits_w", True):
                        parts = []
                        if float(lay.get("overflow_h", 0.0)) > 0.75:
                            parts.append(f"高 {lay.get('overflow_h', 0.0):.1f}pt")
                        if float(lay.get("overflow_w", 0.0)) > 0.6:
                            parts.append(f"宽 {lay.get('overflow_w', 0.0):.1f}pt")
                        add("warning", "text_overflow", s.index, sh.name,
                            f"文本超出文本框（{' / '.join(parts) or '轻微'}）；box {sh.w:.0f}x{sh.h:.0f}pt，文本块高 {lay.get('block_h', 0.0):.1f}pt")
                    if m.get("fit") and m.get("fit_applied"):
                        add("info", "text_fit", s.index, sh.name, f"fit=True：字号自动缩放到 {float(m.get('fit_scale', 1.0)) * 100:.0f}%（下限 50%）")
                    if plain.strip():
                        runs_info = []
                        for p in lay.get("paras") or []:
                            for r in p.get("runs") or []:
                                if str(r.get("text", "")).strip():
                                    runs_info.append((r.get("color", "000000"), float(r.get("opacity", 1.0)), float(r.get("size", 12.0)), bool(r.get("bold"))))
                        if runs_info:
                            bgc = _bg_at(s, idx, sh.x + sh.w / 2.0, sh.y + sh.h / 2.0)
                            if bgc is not None:
                                worst = None
                                for (col, op, size, bold) in runs_info:
                                    eff = mix(bgc, col, _clamp(op, 0.0, 1.0))
                                    ratio = contrast_ratio(eff, bgc)
                                    th = 3.0 if (size >= 18.0 or (bold and size >= 14.0)) else 4.5
                                    if ratio < th - 0.05 and (worst is None or ratio < worst[0]):
                                        worst = (ratio, th, col, size)
                                if worst is not None:
                                    add("warning", "low_contrast", s.index, sh.name,
                                        f"低对比度：文本对比度 {worst[0]:.2f} < {worst[1]:.1f}（文字 #{worst[2]} / 近似背景 #{bgc}，字号 {worst[3]:g}pt）")
                elif kind == "shape":
                    if not m.get("fill") and not m.get("line"):
                        add("warning", "invisible_shape", s.index, sh.name, "形状既无填充也无描边，可能不可见")
                    if sh.w <= 0.01 or sh.h <= 0.01:
                        add("warning", "degenerate_shape", s.index, sh.name, "形状宽或高为 0，可能不可见")
                elif kind in ("image", "gif"):
                    src = Path(str(m.get("src", "")))
                    if not src.is_file():
                        add("error", "missing_image", s.index, sh.name, f"图片来源不存在：{m.get('src')}")
                    if kind == "gif" or m.get("is_gif"):
                        add("info", "gif", s.index, sh.name, "GIF 原始字节嵌入，预览取首帧；loop/autoplay 为语义标注")
                elif kind == "line":
                    if abs(float(m.get("x2", 0)) - float(m.get("x1", 0))) < 1e-6 and abs(float(m.get("y2", 0)) - float(m.get("y1", 0))) < 1e-6:
                        add("warning", "zero_length_line", s.index, sh.name, "零长度线段，不可见")
                elif kind == "table":
                    tm = m
                    base_bg = _bg_at(s, idx, sh.x + sh.w / 2.0, sh.y + min(sh.h / 2.0, 24.0))
                    groups: list[tuple[str, list[dict], Optional[str]]] = []
                    if tm.get("header"):
                        groups.append(("表头", tm["header"], tm.get("header_fill")))
                    for ri, row in enumerate(tm.get("rows") or []):
                        rf = tm.get("band_fill") if (tm.get("band") and ri % 2 == 1) else (tm.get("body_fill") or None)
                        groups.append((f"第 {ri + 1} 行", row, rf))
                    for gname, cells, row_fill in groups:
                        for ci, cell in enumerate(cells):
                            cl = cell.get("layout") or {}
                            if not cl.get("fits_h", True) or not cl.get("fits_w", True):
                                add("warning", "table_cell_overflow", s.index, sh.name,
                                    f"表格{gname}第 {ci + 1} 列文本超出单元格（高 {cl.get('overflow_h', 0.0):.1f}pt / 宽 {cl.get('overflow_w', 0.0):.1f}pt）")
                            bgc = cell.get("fill") or row_fill or base_bg
                            if bgc is None:
                                continue
                            bad = None
                            for p in cl.get("paras") or []:
                                for r in p.get("runs") or []:
                                    if not str(r.get("text", "")).strip():
                                        continue
                                    eff = mix(bgc, r.get("color", "000000"), _clamp(float(r.get("opacity", 1.0)), 0.0, 1.0))
                                    ratio = contrast_ratio(eff, bgc)
                                    size = float(r.get("size", 12.0))
                                    th = 3.0 if (size >= 18.0 or (bool(r.get("bold")) and size >= 14.0)) else 4.5
                                    if ratio < th - 0.05:
                                        bad = (ratio, th)
                                        break
                                if bad:
                                    break
                            if bad:
                                add("warning", "low_contrast_table", s.index, sh.name,
                                    f"低对比度：表格{gname}第 {ci + 1} 列文本对比度 {bad[0]:.2f} < {bad[1]:.1f}（背景 #{bgc}）")
                ex0, ey0, ex1, ey1 = _shape_extent(sh)
                tol = 2.0
                if ex0 < -tol or ey0 < -tol or ex1 > W + tol or ey1 > H + tol:
                    msg = f"超出画布（范围 {ex0:.1f},{ey0:.1f} → {ex1:.1f},{ey1:.1f}；画布 {W:.0f}x{H:.0f}）"
                    if m.get("bleed_ok"):
                        add("info", "bleed", s.index, sh.name, msg + "（已声明有意出血）")
                    else:
                        add("warning", "out_of_bounds", s.index, sh.name, msg + "；如为有意出血请调用 ref.bleed_ok()")
            for k, a in enumerate(s._animations):
                ref = a.get("_ref")
                tgt = a.get("target")
                ok_target = isinstance(ref, ShapeRef) and any(x is ref for x in s.shapes)
                if not ok_target:
                    add("error", "anim_target_missing", s.index, str(tgt), f"动画 #{k + 1} 的目标 {tgt!r} 不存在于本页")
                if a.get("effect") not in ANIM_EFFECTS:
                    add("error", "anim_effect_unknown", s.index, str(tgt), f"动画 #{k + 1} 使用了未知效果 {a.get('effect')!r}")
                if a.get("trigger") not in ("onClick", "withPrev", "afterPrev"):
                    add("error", "anim_trigger_unknown", s.index, str(tgt), f"动画 #{k + 1} 使用了未知触发 {a.get('trigger')!r}")
                timeline.append({"slide": s.index, "order": k + 1, "target": str(tgt),
                                 "shape_id": getattr(ref, "shape_id", None), "effect": a.get("effect"),
                                 "trigger": a.get("trigger"), "delayMs": a.get("delayMs"), "durationMs": a.get("durationMs")})
            total_anims += len(s._animations)
            has_notes = bool(s._notes_text.strip() or s._notes_title.strip())
            if not has_notes:
                add("warning", "notes_missing", s.index, None, "本页没有演讲者备注（建议为每页写 notes，方便演示者）")
            t = s._transition_spec
            if t:
                transition_count += 1
                eff = str(t.get("effect", "")).lower()
                if eff == "morph":
                    if s.index == 1:
                        add("warning", "morph_on_first_slide", s.index, None, "第 1 页使用 morph 没有上一页可配对，将退化为普通出现")
                    else:
                        prev = self.slides[s.index - 2]
                        prev_bang = {r.name for r in prev.shapes if r.name.startswith("!!")}
                        cur_bang = {r.name for r in s.shapes if r.name.startswith("!!")}
                        pairs = sorted(prev_bang & cur_bang)
                        only_prev = sorted(prev_bang - cur_bang)
                        only_cur = sorted(cur_bang - prev_bang)
                        morph_report.append({"slide": s.index, "pairs": pairs, "exit": only_prev, "enter": only_cur})
                        if not pairs:
                            add("warning", "morph_no_pairs", s.index, None, "本页使用 morph 切换，但与上一页没有同名 !! 配对元素；Morph 会退化为普通切换")
                        elif only_prev or only_cur:
                            add("info", "morph_partial", s.index, None,
                                f"Morph 配对 {len(pairs)} 个 {pairs}；仅上一页有 {only_prev or '无'}；仅本页有 {only_cur or '无'}")
            if self._autoplay and (not t or not t.get("advanceAfterMs")):
                add("warning", "autoplay_missing", s.index, None, "autoplay 已开启但本页没有 advanceAfterMs")
            slide_info.append({"index": s.index, "name": s.name, "shapes": len(s.shapes), "animations": len(s._animations),
                               "transition": copy.deepcopy(t), "notes": has_notes})
        for iss in self._runtime_issues:
            sev = str(iss.get("severity", "error"))
            add(sev if sev in ("error", "warning", "info") else "error", str(iss.get("code", "runtime_error")), iss.get("slide"), iss.get("shape"), str(iss.get("message", "")))

        def _fmt(i: dict) -> str:
            loc = []
            if i.get("slide") is not None:
                loc.append(f"P{i['slide']:02d}")
            if i.get("shape"):
                loc.append(str(i["shape"]))
            return ((" ".join(loc) + "：") if loc else "") + str(i["message"])

        errors = [_fmt(i) for i in issues if i["severity"] == "error"]
        warnings = [_fmt(i) for i in issues if i["severity"] == "warning"]
        infos = [_fmt(i) for i in issues if i["severity"] == "info"]
        return {"ok": not errors, "errors": errors, "warnings": warnings, "infos": infos, "issues": issues,
                "timeline": timeline, "morph": morph_report, "slide_info": slide_info,
                "counts": {"slides": len(self.slides), "shapes": total_shapes, "animations": total_anims,
                           "transitions": transition_count}}

    # ---- 构建 -------------------------------------------------------------
    def build(self, path: Any, preview_dir: Any = None, qa: bool = True, contact_sheet: bool = True,
              qa_dir: Any = None) -> dict:
        """写出 .pptx、逐页预览 PNG、联系表与 QA 报告。

        path           : .pptx 输出路径
        preview_dir    : 预览目录；None -> <pptx 同目录>/<stem>_previews；传 False 跳过预览（QA 仍可生成）
        qa / contact_sheet : 是否写 QA 报告 / 联系表
        qa_dir         : QA 报告目录（默认 pptx 同目录；文件名固定 ppt_qa_report.md / .json）

        返回摘要 dict：pptx, previews, qa_md, slides, animations, warnings, ...（详见实现）。
        """
        if not self.slides:
            raise ValueError("Deck has no slides; add at least one with deck.slide()")
        out_path = Path(str(path))
        ensure_dir(out_path.parent)
        self._ensure_footers()
        if self._autoplay:
            self._apply_autoplay()
        self._runtime_issues = []
        build_warnings: list[str] = []
        motion: dict[str, Any] = {"available": False, "applied": False, "animations": 0, "warnings": []}
        do_previews = preview_dir is not False
        temp_dir: Optional[Path] = None
        if do_previews:
            if preview_dir in (None, True):
                pdir = ensure_dir(out_path.parent / (out_path.stem + "_previews"))
            else:
                pdir = ensure_dir(Path(str(preview_dir)))
            asset_dir = ensure_dir(pdir / "_assets")
            if not any(r.kind in ("image", "gif") for s in self.slides for r in s.shapes):
                try:
                    asset_dir.rmdir()
                except Exception:
                    pass
        else:
            pdir = None
            # 注意：不用 tempfile.mkdtemp（其 0o700 权限在部分 Android/Windows 沙箱下不可再写入）；
            # 改用系统临时目录下的普通子目录，默认权限即可写。
            temp_dir = Path(tempfile.gettempdir()) / f"guncat_ppt_assets_{os.getpid()}_{hashlib.md5(os.urandom(8)).hexdigest()[:8]}"
            try:
                temp_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                # 极少数设备上系统临时目录不可写：退回 pptx 同目录下的隐藏临时目录
                temp_dir = out_path.parent / f".{out_path.stem}_assets_tmp"
                temp_dir.mkdir(parents=True, exist_ok=True)
            asset_dir = temp_dir
        try:
            prs = _build_presentation(self, asset_dir, self._runtime_issues)
            specs = self._motion_specs(serialized_only=True)
            _motion = None
            try:
                from . import ppt_motion as _motion  # type: ignore
                motion["available"] = True
            except Exception as exc:
                motion["warnings"].append(f"ppt_motion 不可用，已跳过动画/转场写入（{type(exc).__name__}: {exc}）")
            if _motion is not None:
                try:
                    res = _motion.apply_motion(prs, specs)
                    motion["applied"] = True
                    if isinstance(res, dict):
                        motion["animations"] = int(res.get("animations", 0) or 0)
                        motion["transitions"] = int(res.get("transitions", 0) or 0)
                        motion["morphs"] = int(res.get("morphs", 0) or 0)
                        motion["warnings"].extend([str(w) for w in (res.get("warnings") or [])])
                        motion["result"] = {k: v for k, v in res.items() if k != "warnings"}
                except Exception as exc:
                    motion["warnings"].append(f"ppt_motion.apply_motion 失败，已保存无动画版本（{type(exc).__name__}: {exc}）")
                    motion["error"] = f"{type(exc).__name__}: {exc}"
            prs.save(str(out_path))
            produce_id = new_produce_id()
            if self.aigc:
                stamp_ooxml(str(out_path), produce_id=produce_id)
            pkg = _check_package(out_path)
            motion_validation = None
            motion_readback = None
            if motion["applied"] and _motion is not None:
                try:
                    if hasattr(_motion, "validate_motion"):
                        motion_validation = _motion.validate_motion(str(out_path))
                except Exception as exc:
                    build_warnings.append(f"ppt_motion.validate_motion 回读失败：{type(exc).__name__}: {exc}")
                try:
                    if hasattr(_motion, "read_animations"):
                        motion_readback = _motion.read_animations(str(out_path))
                except Exception as exc:
                    build_warnings.append(f"ppt_motion.read_animations 回读失败：{type(exc).__name__}: {exc}")
            motion["validation"] = motion_validation
            motion["readback"] = motion_readback
            # 预览
            previews: list[str] = []
            contact_path: Optional[str] = None
            if pdir is not None:
                digits = max(2, len(str(len(self.slides))))
                for s in self.slides:
                    pp = pdir / f"slide-{s.index:0{digits}d}.png"
                    try:
                        _pv.render_slide(self, s, pp)
                        previews.append(str(pp))
                    except Exception as exc:
                        build_warnings.append(f"第 {s.index} 页预览渲染失败：{type(exc).__name__}: {exc}")
                if contact_sheet and previews:
                    try:
                        cols = 3 if len(previews) <= 9 else 4
                        labels = [f"{i + 1:02d} · {self.slides[i].name}" for i in range(len(previews))]
                        contact_path = make_contact_sheet(previews, pdir / "contact-sheet.png", cols=cols, thumb_w=640, gap=24,
                                                          labels=labels, title=f"{self.title or 'Guncat Office Studio v4'} · Deck Preview")
                    except Exception as exc:
                        build_warnings.append(f"联系表生成失败：{type(exc).__name__}: {exc}")
            # QA
            qa_result = self._collect_qa()
            warnings = list(qa_result["warnings"]) + list(build_warnings) + list(motion.get("warnings") or [])
            errors = list(qa_result["errors"])
            md_path = json_path = None
            preview_size = [_pv.PREVIEW_WIDTH, int(round(self.height * _pv.PREVIEW_WIDTH / self.width))]
            if qa:
                title_s = f"{self.title or 'Presentation'} · PPT QA 报告"
                summary = {
                    "幻灯片数": len(self.slides),
                    "形状总数": qa_result["counts"]["shapes"],
                    "动画记录": qa_result["counts"]["animations"],
                    "切换页数": qa_result["counts"]["transitions"],
                    "错误 error": len(errors),
                    "警告 warning": len(warnings),
                    "主题": f"{self.theme.name} · {self.theme.label}",
                    "画布": f"{self.width:.0f} x {self.height:.0f} pt",
                    "预览尺寸": f"{preview_size[0]} x {preview_size[1]} px（Pillow 近似排版）",
                    "AIGC 可见标识": f"每页左下角 {AIGC_LABEL}" if self.aigc else "关闭",
                    "AIGC ProduceID": produce_id if self.aigc else "—",
                    "动效写入": "已写入" if motion.get("applied") else "未写入（见警告）",
                    "真实 Office 验证": "未验证（无 PowerPoint/WPS；预览为近似排版）",
                }
                lines = _report_lines(self, qa_result, package=pkg, motion=motion,
                                      motion_validation=motion_validation, motion_readback=motion_readback, produce_id=produce_id)
                qd = Path(str(qa_dir)) if qa_dir else out_path.parent
                md_path, json_path = write_qa_report(qd, "ppt", title_s, summary, lines)
            summary_out: dict[str, Any] = {
                "pptx": str(out_path), "previews": previews, "contact_sheet": contact_path,
                "qa_md": md_path, "qa_json": json_path, "slides": len(self.slides),
                "animations": qa_result["counts"]["animations"],
                "motion_animations": motion.get("animations", 0),
                "warnings": warnings, "errors": errors,
                "produce_id": produce_id if self.aigc else None, "aigc": bool(self.aigc),
                "theme": self.theme.name, "preview_size": preview_size,
                "bytes": out_path.stat().st_size if out_path.exists() else 0,
                "ok": bool(qa_result["ok"] and not errors and pkg.get("ok", True)),
                "qa": qa_result, "package": pkg, "motion": motion,
                "motion_validation": motion_validation, "motion_readback": motion_readback,
                "build_warnings": build_warnings,
            }
            self._last_build = summary_out
            return summary_out
        finally:
            if temp_dir is not None:
                shutil.rmtree(temp_dir, ignore_errors=True)

    def __len__(self) -> int:
        return len(self.slides)

    def __iter__(self):
        return iter(self.slides)

    def __getitem__(self, i: int) -> Slide:
        return self.slides[i]

    def __repr__(self) -> str:
        return f"<Deck {self.title!r} theme={self.theme.name} slides={len(self.slides)}>"


# ===========================================================================
# QA 报告正文
# ===========================================================================
def _report_lines(deck: Deck, res: dict, package: Optional[dict] = None, motion: Optional[dict] = None,
                  motion_validation: Any = None, motion_readback: Any = None, produce_id: Optional[str] = None) -> list[str]:
    lines: list[str] = []
    lines += ["## 结论", "",
              f"- 结果：{'通过（无 error；warning 见下）' if res['ok'] else '存在 error，请修复后重新 build'}",
              f"- error {len(res['errors'])} 条，warning {len(res['warnings'])} 条，info {len(res['infos'])} 条",
              f"- 主题：{deck.theme.name} · {deck.theme.label}；画布 {deck.width:.0f} x {deck.height:.0f} pt；预览 {_pv.PREVIEW_WIDTH} px 宽（Pillow 近似排版）",
              (f"- AIGC：可见标识 {AIGC_LABEL}（每页左下角）已写入；ProduceID {produce_id or '—'}" if deck.aigc
               else "- 本次构建未写入任何 AI 生成标识（可见标识、文档属性与隐式属性均无）"), ""]
    lines += ["## 错误（error）", ""] + ([f"- {e}" for e in res["errors"]] or ["- 无"]) + [""]
    lines += ["## 警告（warning）", ""] + ([f"- {w}" for w in res["warnings"]] or ["- 无"]) + [""]
    if res["infos"]:
        lines += ["## 提示（info）", ""] + [f"- {i}" for i in res["infos"]] + [""]
    lines += ["## 逐页概览", "", "| 页 | 名称 | 形状数 | 动画数 | 切换 | 自动换片 ms | 演讲者备注 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for si in res["slide_info"]:
        t = si.get("transition")
        if t:
            tstr = f"{t.get('effect', '')} ({t.get('durationMs', '—')}ms)" + (f" +{t.get('speed')}" if t.get("speed") else "")
            adv = t.get("advanceAfterMs", "—")
        else:
            tstr, adv = "—", "—"
        lines.append(f"| {si['index']:02d} | {si['name']} | {si['shapes']} | {si['animations']} | {tstr} | {adv} | {'有' if si['notes'] else '缺'} |")
    lines += ["", "## 动画时间线清单", ""]
    if res["timeline"]:
        lines += ["| 页 | 序 | 目标 | shape id | 效果 | 触发(pptx) | 延迟 ms | 时长 ms |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for a in res["timeline"]:
            lines.append(f"| {a['slide']:02d} | {a['order']} | {a['target']} | {a.get('shape_id', '—')} | {a['effect']} | {a['trigger']} | {a['delayMs']} | {a['durationMs']} |")
    else:
        lines.append("- 无动画记录")
    lines += ["", "## Morph 配对", ""]
    if res["morph"]:
        for mp in res["morph"]:
            lines.append(f"- 第 {mp['slide']} 页 ← 第 {mp['slide'] - 1} 页：配对 {len(mp['pairs'])} 个 {mp['pairs']}；仅上一页有 {mp['exit'] or '无'}；仅本页有 {mp['enter'] or '无'}")
    else:
        lines.append("- 未使用 morph 切换（或没有可配对的相邻页）")
    lines.append("")
    if package:
        lines += ["## 包结构校验（真实回读）", "",
                  f"- zip 完整：{package.get('zip_ok')}；XML 合法：{package.get('xml_parts', 0)} 个部件（xml/rels），坏部件：{package.get('bad_xml') or '无'}；slide 子元素顺序：{'ok' if package.get('slide_order_ok', True) else ('异常 ' + str(package.get('bad_order')))}",
                  f"- python-pptx 重新打开：{package.get('reopen_ok')}（{package.get('reopen_slides', 0)} 页）；slide 部件 {package.get('slide_parts', 0)} 个；媒体文件 {len(package.get('media') or [])} 个；AIGC custom.xml：{package.get('has_custom_xml')}", ""]
    if motion is not None:
        lines += ["## 动效写入（ppt_motion）", "",
                  f"- 模块可用：{motion.get('available')}；已写入：{motion.get('applied')}；写入动画数：{motion.get('animations', 0)}；场景图动画记录总数：{len(res['timeline'])}"]
        for w in motion.get("warnings") or []:
            lines.append(f"- 警告：{w}")
        if motion_validation is not None:
            try:
                txt = json.dumps(motion_validation, ensure_ascii=False) if not isinstance(motion_validation, str) else motion_validation
            except Exception:
                txt = str(motion_validation)
            lines.append(f"- validate_motion 回读：{txt[:1600]}")
        if motion_readback is not None:
            try:
                txt = json.dumps(motion_readback, ensure_ascii=False)
            except Exception:
                txt = str(motion_readback)
            lines.append(f"- read_animations 回读：{txt[:2400]}")
        lines.append("")
    lines += ["## 说明与限制", "",
              "- 本报告由 Guncat Office Studio v4 PPT 引擎自动生成；QA 覆盖场景图 IR 与生成后的 OOXML 包，不替代真实 PowerPoint / WPS 的打开、排版与放映检查。",
              "- 预览 PNG 为 Pillow 基于同一 IR 的近似排版（默认 1920x1080，2 px/pt）；字体回退、字距与行高可能与真实 Office 有细微差异；未在真实 PowerPoint/WPS 中验证。",
              "- 动效（切换/动画）由 guncat_office.ppt_motion 写入 p:transition / p:timing；若该模块不可用或写入异常，build 仍产出可打开的无动画版本并在 warnings 中说明。",
              "- GIF 以原始字节嵌入，预览取首帧；循环与自动播放遵循 GIF 自身与播放器行为。静态图片按目标 2x 像素预处理后嵌入。",
              "- Morph 需要 PowerPoint 2019 / Microsoft 365 等支持；WPS 等兼容软件可能退化为普通切换。以 !! 开头的同名元素由 Morph 强制配对。",
              ("- 可见 AI 生成标识位于每页左下角；隐式标识写入 docProps/custom.xml 的 AIGC 属性。" if deck.aigc
               else "- 本次构建未写入可见或隐式 AI 生成标识。"),
              "- QA 的对比度基于对下层填充/渐变的平均色估算；下方为图片/表格/渐变复杂区域时结论为近似值。", ""]
    return lines


# ===========================================================================
# inspect_pptx — 对生成产物做真实回读
# ===========================================================================
def inspect_pptx(path: Any) -> dict:
    """用 python-pptx + zipfile + ppt_motion 回读 .pptx，返回结构摘要（不修改文件）。

    返回 {'path','bytes','ok','package','slide_count','slides':[{'index','name','shape_count','shapes':[...],
    'has_notes','notes','pictures'}], 'aigc':{'custom_prop','payload'}, 'visible_aigc_slides', 'animations', ...}
    """
    p = Path(str(path))
    if not p.is_file():
        raise FileNotFoundError(f"pptx not found: {path}")
    pkg = _check_package(p)
    aigc = _read_aigc(p)
    out: dict[str, Any] = {"path": str(p), "bytes": p.stat().st_size, "ok": False, "package": pkg,
                           "slide_count": 0, "slides": [], "aigc": aigc, "animations": None,
                           "visible_aigc_slides": [], "warnings": []}
    try:
        prs = Presentation(str(p))
    except Exception as exc:
        out["warnings"].append(f"python-pptx 打开失败：{type(exc).__name__}: {exc}")
        return out
    out["slide_count"] = len(prs.slides)
    vis: set[int] = set()
    for si, slide in enumerate(prs.slides, 1):
        shapes = []
        name = None
        try:
            name = slide._element.cSld.get("name")
        except Exception:
            pass
        for sh in slide.shapes:
            item: dict[str, Any] = {"id": sh.shape_id, "name": sh.name, "type": str(sh.shape_type), "text": ""}
            for attr in ("left", "top", "width", "height"):
                try:
                    val = getattr(sh, attr)
                    item[attr] = round(val / 12700.0, 2) if val is not None else None
                except Exception:
                    item[attr] = None
            try:
                if sh.has_text_frame:
                    item["text"] = sh.text_frame.text
                elif getattr(sh, "has_table", False):
                    rows = [[c.text for c in r.cells] for r in sh.table.rows]
                    item["table"] = rows
                    item["text"] = " | ".join(rows[0]) if rows else ""
            except Exception:
                pass
            shapes.append(item)
            if item.get("text", "").strip() == AIGC_LABEL:
                vis.add(si)
        notes = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                notes = slide.notes_slide.notes_text_frame.text
        except Exception:
            pass
        pictures = 0
        for sh in slide.shapes:
            try:
                if str(sh.shape_type).startswith("PICTURE"):
                    pictures += 1
            except Exception:
                pass
        out["slides"].append({"index": si, "name": name, "shape_count": len(shapes), "shapes": shapes,
                              "has_notes": bool(notes.strip()), "notes": notes, "pictures": pictures})
    out["visible_aigc_slides"] = sorted(vis)
    try:
        from . import ppt_motion as _m  # type: ignore
        if hasattr(_m, "read_animations"):
            out["animations"] = _m.read_animations(str(p))
        if hasattr(_m, "validate_motion"):
            out["motion_validation"] = _m.validate_motion(str(p))
    except Exception as exc:
        out["warnings"].append(f"ppt_motion 回读不可用：{type(exc).__name__}: {exc}")
    out["ok"] = bool(pkg.get("ok") and out["slide_count"] > 0)
    return out

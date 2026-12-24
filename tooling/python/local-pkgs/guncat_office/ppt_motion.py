# -*- coding: utf-8 -*-
"""Guncat Office Studio v4 — PPT 原生动画 / 切换编译器（pptx motion compiler）。

把简洁的 Python / JSON 动画 DSL 编译为 PowerPoint 原生 OOXML：
  * 入场 / 强调 / 退出 / 路径动画（19 种效果、onClick / withPrev / afterPrev 触发、
    overshoot 自定义关键帧曲线、repeatCount、accelerate / decelerate、paragraph 构建、触发器动画）；
  * 页间切换（fade / push / wipe / wheel / cut ... 以及带 mc:AlternateContent 回退的 Morph）；
  * 自动换片（advanceAfterMs -> advTm）；
  * 结构校验（validate_motion）与回读（read_animations），不依赖 PowerPoint / COM / LibreOffice。

本模块的动画 XML 生成算法基于 MIT 许可的 dsh-pptx-animation（pptx_anim_compiler.py）改写并增强为库接口，
保留原始归属声明如下：

    MIT License

    Copyright (c) 2026 YG

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.

相对参考实现的主要改动（详见各函数文档）：
  * 变成纯库接口：apply_motion / compile_pptx 返回 dict（animations / warnings / validation ...），
    不再 print / sys.exit，也不自动探测或调用 PowerPoint COM（因此没有 verify_pptx）。
  * 目标解析：int / 名称 / {'name'|'text'|'shape_id'|'id'} / 鸭子类型 ShapeRef；int 必须真实存在；
    歧义或缺失目标写入 warnings 并跳过该条动画，而不是生成永不播放的节点。
  * Morph：p14 命名空间修正为标准 2010/main；mc:Choice Requires="p159" + p159:morph，
    mc:Fallback 为 fade；p14:dur 同时用于自定义时长（Morph 与其它切换）。
  * 非 Morph 切换也支持 durationMs（写 p14:dur）与 advanceOnClick；插件式的节点插入保证
    p:sld 子元素顺序 cSld -> clrMapOvr -> transition -> timing -> extLst。
  * 支持静态（仅转场）/ 演示（点击推进）/ 自动播放（advTm）场景。
  * 新增逐页结构校验 validate_motion：transition 位置与数量、p:sld 顺序、timing 结构、
    cTn id 唯一性、行为目标存在性、bldLst 引用、时间线起止、Morph 结构 / 回退 / 相邻页 !! 配对，
    并可选写出 Markdown 报告。
  * charRange 依旧只是「带上并告警」：bldLst 仅产生 build="p"，字符级构建不可靠，请用 paragraph。
  * 未提供 verifier 的 COM 放映验证：动画的视觉正确性仍需在 PowerPoint / WPS 中实机播放确认；
    validate_motion 只证明 OOXML 结构与数据层自洽。

公开 API：
    apply_motion(prs, slide_specs) -> {'animations', 'warnings', 'transitions', 'morphs', 'slides', ...}
    build_timing_xml(anims, triggers=None) -> str            # 空列表返回 ''（绝不写空 timing）
    transition_xml(spec) -> str                              # 空 / None 返回 ''
    compile_pptx(src, dst, spec) -> dict                     # spec 可为 dict 或 JSON 路径
    read_animations(pptx_path) -> {'slides': [{'slide', 'animations', 'transition', ...}]}
    validate_motion(pptx_path, out_path=None) -> dict         # 结构校验报告（ok/errors/warnings/slides/summary/checks）
    format_motion_report(report) -> str                      # 人读 Markdown 报告
"""
from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional
from xml.sax.saxutils import escape as _xml_escape

from lxml import etree
from pptx import Presentation

__all__ = [
    "apply_motion", "build_timing_xml", "transition_xml", "compile_pptx",
    "read_animations", "validate_motion", "format_motion_report",
    "AmbiguousTarget", "PRESET", "TRANSITION_TAGS", "CURVES",
]

# ---------------------------------------------------------------------------
# 命名空间与常量
# ---------------------------------------------------------------------------
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
P159_NS = "http://schemas.microsoft.com/office/powerpoint/2015/09/main"
# p14 的官方命名空间是 PowerPoint 2010 main（参考实现里的 2007/7/12 命名空间有误，这里修正）。
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"

# 效果 -> (presetID, presetClass, presetSubtype)  —— PowerPoint 动画窗格显示名
PRESET: dict[str, tuple[int, str, int]] = {
    "appear": (1, "entr", 0),
    "fade": (10, "entr", 0),
    "flyIn": (2, "entr", 4),
    "wipe": (22, "entr", 1),
    "splitIn": (16, "entr", 21),
    "bounce": (26, "entr", 0),
    "flipIn": (30, "entr", 0),
    "zoom": (23, "entr", 16),
    "pulse": (26, "emph", 0),
    "spin": (8, "emph", 0),
    "grow": (6, "emph", 0),
    "teeter": (32, "emph", 0),
    "disappear": (1, "exit", 0),
    "fadeOut": (10, "exit", 0),
    "flyOut": (2, "exit", 4),
    "wipeOut": (22, "exit", 1),
    "shrink": (30, "exit", 0),
    "zoomOut": (23, "exit", 16),
    "motionPath": (0, "path", 0),
}
# 反向映射（用于 read_animations / validate_motion）；path 类统一视为 motionPath。
EFFECT_BY_PRESET: dict[tuple[str, int], str] = {}
for _name, (_pid, _cls, _sub) in PRESET.items():
    if _cls == "path":
        continue
    EFFECT_BY_PRESET[(_cls, _pid)] = _name

ALIAS = {
    "fadeIn": "fade", "fadein": "fade", "in": "fade",
    "flyin": "flyIn", "flyIn": "flyIn", "fly-in": "flyIn",
    "wipeIn": "wipe", "flyout": "flyOut", "fly-out": "flyOut",
    "growSpin": "spin", "shrinkAway": "shrink", "zoomIn": "zoom", "zoom-in": "zoom",
    "zoom-out": "zoomOut", "splitin": "splitIn", "flipin": "flipIn",
    "bounceIn": "bounce", "motionpath": "motionPath",
}
# 触发：输入别名 -> OOXML nodeType 语义名
TRIGGER = {
    "click": "onClick", "onClick": "onClick", "onclick": "onClick", "on-click": "onClick",
    "with": "withPrev", "withPrev": "withPrev", "withprev": "withPrev",
    "withPrevious": "withPrev", "withprevious": "withPrev",
    "after": "afterPrev", "afterPrev": "afterPrev", "afterprev": "afterPrev",
    "afterPrevious": "afterPrev", "afterprevious": "afterPrev",
    "onEntry": "afterPrev", "auto": "afterPrev", "entry": "afterPrev",
}
NODE_TYPE = {"onClick": "clickEffect", "withPrev": "withEffect", "afterPrev": "afterEffect"}
NODE_TRIGGER = {v: k for k, v in NODE_TYPE.items()}
FLY_SUB = {"top": 1, "bottom": 4, "left": 8, "right": 2}
WIPE_SUB = {"top": 4, "bottom": 1, "left": 8, "right": 2}
_DIR_ALIAS = {"top": "top", "up": "top", "bottom": "bottom", "down": "bottom",
              "left": "left", "right": "right"}
FLY_OFF = {
    "top": ("#ppt_x", "0-#ppt_h/2"),
    "bottom": ("#ppt_x", "1+#ppt_h/2"),
    "left": ("0-#ppt_w/2", "#ppt_y"),
    "right": ("1+#ppt_w/2", "#ppt_y"),
}
WIPE_IN = {"top": "down", "bottom": "up", "left": "right", "right": "left"}
WIPE_OUT = {"top": "up", "bottom": "down", "left": "left", "right": "right"}
OVERSHOOT_EFFECTS = ("flyIn", "fade", "zoom", "appear")

TRANSITION_TAGS = {
    "fade": "fade", "push": "push", "wipe": "wipe", "cut": "cut",
    "dissolve": "dissolve", "split": "split", "cover": "cover", "random": "random",
    "blinds": "blinds", "checker": "checker", "comb": "comb", "bars": "bars",
    "strips": "strips", "circle": "circle", "diamond": "diamond", "plus": "plus",
    "wedge": "wedge", "wheel": "wheel", "rotate": "wheel", "reveal": "reveal",
    "newsflash": "newsflash", "pull": "pull", "randomBar": "randomBar", "randombar": "randomBar",
    "zoom": "zoom",
}
SPEEDS = ("slow", "med", "fast")
MORPH_OPTIONS = ("byObject", "byWord", "byChar")
SLIDE_ORDER = ["cSld", "clrMapOvr", "transition", "timing", "extLst"]

BEHAVIOR_TAGS = {"set", "animEffect", "anim", "animScale", "animRot", "animMotion",
                 "animClr", "cmd", "audio", "video"}

# compile_pptx 中可从 spec['defaults'] 继承的动画字段（不继承 target / effect）
_ANIM_DEFAULT_KEYS = (
    "durationMs", "delayMs", "trigger", "direction", "overshoot", "curve",
    "curveSamples", "curveEasing", "overshootDistance", "overshootScaleFrom",
    "accelerate", "decelerate", "repeatCount", "repeatDelayMs", "autoRev", "degrees",
)


def _qn(local: str) -> str:
    return "{%s}%s" % (P_NS, local)


def _local(el) -> str:
    return etree.QName(el).localname


def _ns(el) -> str:
    return etree.QName(el).namespace or ""


def _parse_spid(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        v = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _int_value(value: Any, name: str, minimum: Optional[int] = None) -> int:
    """严格整数解析（拒绝 bool / 非数字字符串 / 非整浮点）。"""
    if isinstance(value, bool):
        raise ValueError("%s must be an integer, got %r" % (name, value))
    if isinstance(value, int):
        v = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not float(value).is_integer():
            raise ValueError("%s must be an integer, got %r" % (name, value))
        v = int(value)
    elif isinstance(value, str) and re.fullmatch(r"\s*[+-]?\d+\s*", value):
        v = int(value.strip())
    else:
        raise ValueError("%s must be an integer, got %r" % (name, value))
    if minimum is not None and v < minimum:
        raise ValueError("%s must be >= %d, got %r" % (name, minimum, value))
    return v


class IdGen:
    """时序树内唯一的 cTn id 生成器（从 1 开始）。"""

    def __init__(self, start: int = 0):
        self.n = start

    def next(self) -> int:
        self.n += 1
        return self.n


class AmbiguousTarget(ValueError):
    """目标名/文本匹配到多个形状——静默取第一个会动画错对象，必须显式暴露。"""


# ---------------------------------------------------------------------------
# 形状定位
# ---------------------------------------------------------------------------
def _iter_shapes_deep(shapes):
    """递归遍历形状（顶层 + 组合内子形状），用于 id 集合与 Morph 名称收集。"""
    for sh in shapes:
        yield sh
        sub = getattr(sh, "shapes", None)
        if sub is not None:
            try:
                for child in _iter_shapes_deep(sub):
                    yield child
            except Exception:
                pass


def _top_shapes(slide):
    try:
        return list(slide.shapes)
    except Exception:
        return []


def _shape_ids(slide) -> set:
    ids = set()
    for sh in _iter_shapes_deep(_top_shapes(slide)):
        sid = getattr(sh, "shape_id", None)
        if isinstance(sid, int):
            ids.add(sid)
    if not ids:
        # 回退：直接读 spTree 的 cNvPr（跳过根组合）
        sld = getattr(slide, "_element", None)
        if sld is not None:
            for cnv in sld.iter(_qn("cNvPr")):
                par = cnv.getparent()
                if par is not None and par.getparent() is not None and _local(par) == "nvGrpSpPr":
                    gpar = par.getparent()
                    if gpar.getparent() is not None and _local(gpar.getparent()) == "spTree":
                        continue
                sid = _parse_spid(cnv.get("id"))
                if sid is not None:
                    ids.add(sid)
    return ids


def _pick_shape(slide, needle: str, mode: str = "name"):
    """精确匹配优先；模糊匹配命中多个时抛 AmbiguousTarget；未命中返回 None。"""
    exact, fuzzy = [], []
    for sh in _top_shapes(slide):
        if mode == "name":
            name = getattr(sh, "name", "") or ""
            if name == needle:
                exact.append(sh)
            elif needle and needle in name:
                fuzzy.append(sh)
        else:
            if not getattr(sh, "has_text_frame", False):
                continue
            try:
                txt = sh.text_frame.text.strip()
            except Exception:
                continue
            if txt == needle:
                exact.append(sh)
            elif needle and needle in txt:
                fuzzy.append(sh)
    hits = exact or fuzzy
    if len(hits) > 1:
        names = ", ".join("%s(id=%s)" % (getattr(s, "name", "?"), getattr(s, "shape_id", "?"))
                          for s in hits[:8])
        raise AmbiguousTarget(
            "target %r matches %d shapes: %s. Use an exact name or shape id to disambiguate."
            % (needle, len(hits), names))
    return hits[0] if hits else None


def _resolve_spid(slide, target: Any) -> Optional[int]:
    """把动画 target 解析为 shape id。

    target 可为：int shape_id（必须存在）；str 名称（精确优先，其次唯一子串；再回退文本）；
    {'name':..} / {'text':..} / {'shape_id':..} / {'id':..}；以及带 shape_id / name 属性的对象
    （如 ppt.Slide 的 ShapeRef）。找不到返回 None；歧义抛 AmbiguousTarget。
    """
    if target is None or isinstance(target, bool):
        return None
    ids = _shape_ids(slide)
    if isinstance(target, int):
        return target if target in ids else None
    if isinstance(target, dict):
        for idkey in ("shape_id", "id"):
            if idkey in target and target[idkey] is not None:
                sid = _parse_spid(target[idkey])
                return sid if sid in ids else None
        if "name" in target and target["name"] is not None:
            hit = _pick_shape(slide, str(target["name"]), "name")
            if hit is not None:
                return hit.shape_id
        if "text" in target and target["text"] is not None:
            hit = _pick_shape(slide, str(target["text"]), "text")
            if hit is not None:
                return hit.shape_id
        return None
    if isinstance(target, str):
        hit = _pick_shape(slide, target, "name")
        if hit is not None:
            return hit.shape_id
        hit = _pick_shape(slide, target, "text")
        return hit.shape_id if hit is not None else None
    # 鸭子类型：ShapeRef / Shape 对象
    sid = getattr(target, "shape_id", None)
    if isinstance(sid, int) and not isinstance(sid, bool):
        if sid in ids:
            return sid
    name = getattr(target, "name", None)
    if isinstance(name, str) and name:
        hit = _pick_shape(slide, name, "name")
        if hit is not None:
            return hit.shape_id
    # 某些引用对象的 name 是属性/方法，再尝试一次 shape.shape_id
    shape = getattr(target, "_shape", None)
    if shape is not None:
        return _resolve_spid(slide, shape)
    return None


# ---------------------------------------------------------------------------
# 校验 / 规范化：效果、触发、参数
# ---------------------------------------------------------------------------
def _canonical_effect(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("effect must be a non-empty string, got %r" % (name,))
    raw = name.strip()
    if raw in PRESET:
        return raw
    if raw in ALIAS:
        return ALIAS[raw]
    low = raw.lower()
    for k in PRESET:
        if k.lower() == low:
            return k
    for k, v in ALIAS.items():
        if k.lower() == low:
            return v
    raise ValueError("unknown effect %r; supported: %s" % (name, ", ".join(PRESET)))


def _canonical_trigger(value: Any) -> str:
    if value is None:
        return "afterPrev"
    if not isinstance(value, str) or not value.strip():
        raise ValueError("trigger must be a non-empty string, got %r" % (value,))
    raw = value.strip()
    if raw in TRIGGER:
        return TRIGGER[raw]
    low = raw.lower()
    for k, v in TRIGGER.items():
        if k.lower() == low:
            return v
    raise ValueError("unknown trigger %r; expected click/with/after (onClick/withPrev/afterPrev)"
                     % (value,))


def _canonical_direction(value: Any, effect: Optional[str] = None) -> str:
    if value is None:
        return "bottom"
    if not isinstance(value, str):
        raise ValueError("direction must be top/bottom/left/right, got %r" % (value,))
    low = value.strip().lower()
    if effect == "spin":
        # 参考实现扩展：spin 可用 ccw / counterclockwise / reverse / left 表示逆时针，cw 表示顺时针
        if low in ("ccw", "counterclockwise", "reverse", "left"):
            return "ccw"
        if low in ("cw", "clockwise", "forward", "right"):
            return "cw"
        if low in ("top", "bottom", "up", "down"):
            return "bottom"
        raise ValueError("spin direction must be cw/ccw (or clockwise/counterclockwise/reverse/left), got %r" % (value,))
    if low not in _DIR_ALIAS:
        raise ValueError("direction must be top/bottom/left/right, got %r" % (value,))
    return _DIR_ALIAS[low]


def _ease_value(value: Any, name: str) -> int:
    """DSL 用 0-100 百分比（也接受 0-100000 千分比原值）；返回 OOXML 千分比。"""
    v = _int_value(value, name, 0)
    out = v * 1000 if v <= 100 else v
    if out > 100000:
        raise ValueError("%s must be 0-100 percent (or 0-100000 thousandths), got %r" % (name, value))
    return out


def _norm_repeat(value: Any) -> Any:
    """repeatCount: 次数（int >= 1）或 'indefinite'。"""
    if isinstance(value, bool):
        raise ValueError("repeatCount must be a positive integer or 'indefinite', got %r" % (value,))
    if isinstance(value, str) and value.strip().lower() == "indefinite":
        return "indefinite"
    v = _int_value(value, "repeatCount", 1)
    return v


def _fmt_repeat(value: Any) -> str:
    """OOXML repeatCount: 次数按千分比 (3 -> 3000)；indefinite 原样。"""
    if str(value).strip().lower() == "indefinite":
        return "indefinite"
    return str(int(value) * 1000)


def _normalize_motion_path(raw: Any) -> str:
    if raw is None:
        path = "M 0 0 L 0.25 0"
    elif isinstance(raw, str):
        path = re.sub(r"\s+", " ", raw).strip()
    else:
        raise ValueError("motionPath must be a path string, got %r" % (raw,))
    if not path:
        raise ValueError("motionPath must not be empty")
    if path[0] not in "Mm":
        raise ValueError("motionPath must start with M or m (e.g. 'M 0 0 C 0.1 -0.2 0.3 -0.2 0.4 0 E')")
    if not re.fullmatch(r"[MmLlHhVvCcSsQqTtAaEe0-9+\-., ]+", path):
        raise ValueError("motionPath contains unsupported characters: %r" % (raw,))
    if not re.search(r"[Ee]$", path):
        path += " E"
    return path


# ---------------------------------------------------------------------------
# 物理运动曲线 (overshoot) —— 沿用 MIT 参考实现
# ---------------------------------------------------------------------------
def _ease_out_back(t, s):
    """真实惯性落位：快速起步 -> 减速 -> 越过终点 -> 回落稳定。"""
    return 1 + (s + 1) * (t - 1) ** 3 + s * (t - 1) ** 2


def _ease_out_quint(t):
    return 1 - (1 - t) ** 5


def _ease_in_out_cubic(t):
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _ease_out_bounce(t):
    n1, d1 = 7.5625, 2.75
    if t < 1 / d1:
        return n1 * t * t
    if t < 2 / d1:
        t -= 1.5 / d1
        return n1 * t * t + 0.75
    if t < 2.5 / d1:
        t -= 2.25 / d1
        return n1 * t * t + 0.9375
    t -= 2.625 / d1
    return n1 * t * t + 0.984375


def _ease_in_back(t, s):
    """蓄力后加速冲出：先向反方向退一点，再加速越过终点。"""
    c = (s + 1) * t - s
    return c * t * t * t


def _ease_in_out_back(t, s):
    """两端都有过冲：起步先反冲，落位再回弹。"""
    c = s * 1.525
    if t < 0.5:
        return ((2 * t) ** 2 * ((c + 1) * 2 * t - c)) / 2
    return ((2 * t - 2) ** 2 * ((c + 1) * (2 * t - 2) + c) + 2) / 2


def _ease_in_cubic(t):
    """纯加速，无减速。"""
    return t * t * t


CURVES = {
    "back": _ease_out_back,           # 惯性过冲（默认）
    "inBack": _ease_in_back,          # 蓄力反冲 -> 加速冲出
    "inOutBack": _ease_in_out_back,   # 两端过冲，弹性体
    "inCubic": _ease_in_cubic,        # 纯加速
    "quint": _ease_out_quint,         # 强减速无过冲
    "cubic": _ease_in_out_cubic,      # 两端慢中间快
    "bounce": _ease_out_bounce,       # 落地弹跳
}
_CURVES_WITH_S = {"back", "inBack", "inOutBack"}


def _resolve_curve(anim: dict):
    """返回 (曲线函数, 过冲强度) 或 (None, None)。仅在 overshoot 不为 None 时启用关键帧曲线。"""
    ov = anim.get("overshoot")
    if ov is None:
        return None, None
    name = anim.get("curve", "back")
    if name not in CURVES:
        raise ValueError("curve must be one of %s, got %r" % (sorted(CURVES), name))
    if isinstance(ov, bool):
        raise ValueError("overshoot must be a number >= 0, got %r" % (ov,))
    try:
        s = float(ov)
    except (TypeError, ValueError):
        raise ValueError("overshoot must be a number >= 0, got %r" % (ov,))
    if not math.isfinite(s) or s < 0:
        raise ValueError("overshoot must be a finite number >= 0, got %r" % (ov,))
    base = CURVES[name]
    fn = (lambda t, _b=base, _s=s: _b(t, _s)) if name in _CURVES_WITH_S else base
    es = anim.get("curveEasing")
    if es is not None:
        if isinstance(es, bool):
            raise ValueError("curveEasing must be a number > 0, got %r" % (es,))
        try:
            es = float(es)
        except (TypeError, ValueError):
            raise ValueError("curveEasing must be a number > 0, got %r" % (es,))
        if not math.isfinite(es) or es <= 0:
            raise ValueError("curveEasing must be > 0, got %r" % (anim.get("curveEasing"),))
        if es != 1.0:
            inner = fn
            fn = lambda t, _inner=inner, _es=es: _inner(t ** _es)
    return fn, s


def _samples(anim: dict, default: int = 18) -> int:
    n = anim.get("curveSamples", default)
    n = _int_value(n, "curveSamples")
    if n < 4:
        raise ValueError("curveSamples must be >= 4, got %r" % (n,))
    if n > 120:
        raise ValueError("curveSamples must be <= 120, got %r (each frame is a <p:tav>; hundreds bloat the file)" % (n,))
    return n


def overshoot_frames(distance: float, fn, n: int = 18):
    """位移关键帧：从 distance 处回到 0，中途越过 0 形成过冲。"""
    frames = []
    for i in range(n + 1):
        t = i / n
        off = distance * (1 - fn(t))
        frames.append((int(round(t * 100000)), off))
    return frames


def scale_overshoot_frames(fn, n: int = 18, start: float = 0.86):
    """缩放关键帧：start -> 1.0，可越过 1.0 再回落。"""
    frames = []
    for i in range(n + 1):
        t = i / n
        v = start + (1.0 - start) * fn(t)
        frames.append((int(round(t * 100000)), int(round(v * 100000))))
    return frames


def _format_move_frames(frames, attr: str) -> str:
    out = []
    for tm, off in frames:
        if abs(off) < 5e-5:
            val = "#%s" % attr
        else:
            val = ("#%s+%.4f" if off > 0 else "#%s-%.4f") % (attr, abs(off))
        out.append('<p:tav tm="%d"><p:val><p:strVal val="%s"/></p:val></p:tav>' % (tm, val))
    return "".join(out)


def _format_scale_frames(frames) -> str:
    return "".join(
        '<p:tav tm="%d"><p:val><p:fltVal val="%.5f"/></p:val></p:tav>' % (tm, v / 100000.0)
        for tm, v in frames
    )


# ---------------------------------------------------------------------------
# 行为 XML
# ---------------------------------------------------------------------------
def _tgt_el_xml(spid: int, paragraph: Optional[int] = None, char_range=None) -> str:
    if char_range is not None:
        st, end = char_range
        inner = ('<p:spTgt spid="%d"><p:txEl><p:charRg st="%d" end="%d"/></p:txEl></p:spTgt>'
                 % (spid, st, end))
    elif paragraph is None:
        inner = '<p:spTgt spid="%d"/>' % spid
    else:
        inner = ('<p:spTgt spid="%d"><p:txEl><p:pgRg st="%d" end="%d"/></p:txEl></p:spTgt>'
                 % (spid, paragraph, paragraph))
    return "<p:tgtEl>%s</p:tgtEl>" % inner


def _set_visibility_xml(gen: IdGen, tgt: str, visible: bool, delay_ms: int) -> str:
    val = "visible" if visible else "hidden"
    return ('<p:set><p:cBhvr><p:cTn id="%d" dur="1" fill="hold">'
            '<p:stCondLst><p:cond delay="%d"/></p:stCondLst></p:cTn>'
            '%s<p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst>'
            '</p:cBhvr><p:to><p:strVal val="%s"/></p:to></p:set>'
            % (gen.next(), delay_ms, tgt, val))


def _keyframe_anim_xml(gen: IdGen, tgt: str, dur: int, attr: str, frames) -> str:
    tavs = "".join(
        '<p:tav tm="%d"><p:val><p:strVal val="%s"/></p:val></p:tav>' % (tm, v)
        for tm, v in frames)
    return ('<p:anim calcmode="lin" valueType="num"><p:cBhvr additive="base">'
            '<p:cTn id="%d" dur="%d" fill="hold"/>%s'
            '<p:attrNameLst><p:attrName>%s</p:attrName></p:attrNameLst></p:cBhvr>'
            '<p:tavLst>%s</p:tavLst></p:anim>'
            % (gen.next(), dur, tgt, attr, tavs))


def _overshoot_move_xml(gen: IdGen, tgt: str, dur: int, attr: str, distance: float, fn, n: int) -> str:
    tavs = _format_move_frames(overshoot_frames(distance, fn, n), attr)
    return ('<p:anim calcmode="lin" valueType="num"><p:cBhvr additive="base">'
            '<p:cTn id="%d" dur="%d" fill="hold"/>%s'
            '<p:attrNameLst><p:attrName>%s</p:attrName></p:attrNameLst></p:cBhvr>'
            '<p:tavLst>%s</p:tavLst></p:anim>'
            % (gen.next(), dur, tgt, attr, tavs))


def _overshoot_scale_xml(gen: IdGen, tgt: str, dur: int, fn, start: float, n: int) -> str:
    tavs = _format_scale_frames(scale_overshoot_frames(fn, n, start))
    return ('<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s</p:cBhvr>'
            '<p:tavLst>%s</p:tavLst></p:animScale>' % (gen.next(), dur, tgt, tavs))


def _move_anim_xml(gen: IdGen, tgt: str, dur: int, attr: str, frm: str, to: str) -> str:
    return _keyframe_anim_xml(gen, tgt, dur, attr, [(0, frm), (100000, to)])


def _xml_attr(value: str) -> str:
    return _xml_escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _effect_behaviors_xml(gen: IdGen, anim: dict, warnings: list) -> str:
    """生成一个效果 par 的 childTnLst 内容（行为节点）。"""
    effect = anim["effect"]
    dur = max(1, int(anim.get("durationMs", 500)))
    tgt = _tgt_el_xml(anim["spid"], anim.get("paragraph"), anim.get("charRange"))
    show = _set_visibility_xml(gen, tgt, True, 0)
    hide_end = _set_visibility_xml(gen, tgt, False, max(0, dur - 1))
    d = anim.get("direction", "bottom")
    if d not in FLY_OFF:
        d = "bottom"

    # overshoot：用自定义关键帧取代默认的线性/预设插值，获得真实惯性
    curve_fn, _s = _resolve_curve(anim)
    if curve_fn is not None:
        if effect in OVERSHOOT_EFFECTS:
            axis = "x" if d in ("left", "right") else "y"
            dist = float(anim.get("overshootDistance", 0.18))
            sign = -1.0 if d in ("top", "left") else 1.0
            nsample = _samples(anim)
            body = show
            fade_beh = ('<p:animEffect transition="in" filter="fade">'
                        '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>')
            if effect == "zoom":
                start = float(anim.get("overshootScaleFrom", 0.86))
                body += fade_beh % (gen.next(), max(120, dur // 2), tgt)
                body += _overshoot_scale_xml(gen, tgt, dur, curve_fn, start, nsample)
            elif effect == "fade":
                body += fade_beh % (gen.next(), dur, tgt)
            else:
                body += fade_beh % (gen.next(), max(120, dur // 3), tgt)
            if dist:
                body += _overshoot_move_xml(gen, tgt, dur, "ppt_%s" % axis,
                                            sign * dist, curve_fn, nsample)
            return body
        warnings.append("overshoot ignored for effect %r (supported: %s)"
                        % (effect, " / ".join(OVERSHOOT_EFFECTS)))

    if effect == "appear":
        return show
    if effect == "fade":
        return (show + '<p:animEffect transition="in" filter="fade">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>'
                % (gen.next(), dur, tgt))
    if effect == "flyIn":
        x, y = FLY_OFF[d]
        return (show + _move_anim_xml(gen, tgt, dur, "ppt_x", x, "#ppt_x")
                + _move_anim_xml(gen, tgt, dur, "ppt_y", y, "#ppt_y"))
    if effect == "wipe":
        return (show + '<p:animEffect transition="in" filter="wipe(%s)">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>'
                % (WIPE_IN[d], gen.next(), dur, tgt))
    if effect == "splitIn":
        return (show + '<p:animEffect transition="in" filter="split(inHorizontal)">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>'
                % (gen.next(), dur, tgt))
    if effect == "zoom":
        return (show + '<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s</p:cBhvr>'
                '<p:from x="0" y="0"/><p:to x="100000" y="100000"/></p:animScale>'
                % (gen.next(), dur, tgt))
    if effect in ("bounce", "bounceIn"):
        return show + _keyframe_anim_xml(gen, tgt, dur, "ppt_y", [
            (0, "#ppt_y-0.25"), (55000, "#ppt_y"), (70000, "#ppt_y-0.08"),
            (85000, "#ppt_y"), (92000, "#ppt_y-0.03"), (100000, "#ppt_y")])
    if effect == "flipIn":
        return (show + '<p:animEffect transition="in" filter="fade">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>'
                % (gen.next(), dur, tgt)
                + '<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s</p:cBhvr>'
                '<p:from x="0" y="100000"/><p:to x="100000" y="100000"/></p:animScale>'
                % (gen.next(), dur, tgt))
    if effect == "pulse":
        return ('<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" autoRev="1" fill="hold"/>%s</p:cBhvr>'
                '<p:by x="106000" y="106000"/></p:animScale>'
                % (gen.next(), max(1, dur // 2), tgt))
    if effect == "spin":
        deg = float(anim.get("degrees", 360))
        if str(anim.get("direction", "")).lower() in ("ccw", "counterclockwise", "reverse", "left"):
            deg = -abs(deg)
        by = int(deg * 60000)  # 1 度 = 60000 单位
        eas = ""
        if anim.get("accelerate"):
            eas += ' accelerate="%d"' % int(anim["accelerate"])
        if anim.get("decelerate"):
            eas += ' decelerate="%d"' % int(anim["decelerate"])
        return ('<p:animRot by="%d"><p:cBhvr>'
                '<p:cTn id="%d" dur="%d" fill="hold"%s/>%s'
                '<p:attrNameLst><p:attrName>r</p:attrName></p:attrNameLst></p:cBhvr></p:animRot>'
                % (by, gen.next(), dur, eas, tgt))
    if effect == "grow":
        return ('<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s</p:cBhvr>'
                '<p:by x="150000" y="150000"/></p:animScale>' % (gen.next(), dur, tgt))
    if effect == "teeter":
        return _keyframe_anim_xml(gen, tgt, dur, "ppt_r", [
            (0, "#ppt_r"), (12500, "#ppt_r-9"), (37500, "#ppt_r+9"),
            (62500, "#ppt_r-6"), (87500, "#ppt_r+3"), (100000, "#ppt_r")])
    if effect == "disappear":
        return _set_visibility_xml(gen, tgt, False, 0)
    if effect == "fadeOut":
        return ('<p:animEffect transition="out" filter="fade">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>' % (gen.next(), dur, tgt)
                + hide_end)
    if effect == "flyOut":
        x, y = FLY_OFF[d]
        return (_move_anim_xml(gen, tgt, dur, "ppt_x", "#ppt_x", x)
                + _move_anim_xml(gen, tgt, dur, "ppt_y", "#ppt_y", y) + hide_end)
    if effect == "wipeOut":
        return ('<p:animEffect transition="out" filter="wipe(%s)">'
                '<p:cBhvr><p:cTn id="%d" dur="%d"/>%s</p:cBhvr></p:animEffect>'
                % (WIPE_OUT[d], gen.next(), dur, tgt) + hide_end)
    if effect in ("shrink", "zoomOut"):
        return ('<p:animScale><p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s</p:cBhvr>'
                '<p:from x="100000" y="100000"/><p:to x="1000" y="1000"/></p:animScale>'
                % (gen.next(), dur, tgt) + hide_end)
    if effect == "motionPath":
        path = _xml_attr(anim.get("motionPath") or "M 0 0 L 0.25 0 E")
        return ('<p:animMotion origin="layout" path="%s" pathEditMode="relative">'
                '<p:cBhvr><p:cTn id="%d" dur="%d" fill="hold"/>%s'
                '<p:attrNameLst><p:attrName>ppt_x</p:attrName><p:attrName>ppt_y</p:attrName></p:attrNameLst>'
                '</p:cBhvr></p:animMotion>' % (path, gen.next(), dur, tgt))
    # 不会到这里（_normalize_anim 已拦截未知效果），保守兜底
    return show


# ---------------------------------------------------------------------------
# 动画规范化
# ---------------------------------------------------------------------------
def _normalize_anim(raw: Any) -> dict:
    """校验并规范化单条动画（spid 必须已是整数）。返回新 dict，不修改入参。"""
    if not isinstance(raw, dict):
        raise ValueError("each animation must be a dict, got %r" % (type(raw).__name__,))
    spid = raw.get("spid")
    if isinstance(spid, bool) or not isinstance(spid, int) or spid <= 0:
        raise ValueError("animation is missing a resolved positive integer spid (got %r)" % (spid,))
    effect = _canonical_effect(raw.get("effect", "fade"))
    trigger = _canonical_trigger(raw.get("trigger", "afterPrev"))
    direction = _canonical_direction(raw.get("direction"), effect)

    dur_raw = raw.get("durationMs", 500)
    dur = 500 if dur_raw is None else _int_value(dur_raw, "durationMs", 0)
    dur = max(1, dur)
    delay_raw = raw.get("delayMs", 0)
    delay = 0 if delay_raw is None else max(0, _int_value(delay_raw, "delayMs"))

    out: dict[str, Any] = {
        "spid": spid,
        "effect": effect,
        "trigger": trigger,
        "durationMs": dur,
        "delayMs": delay,
        "direction": direction,
    }

    # paragraph / charRange
    para = raw.get("paragraph")
    if para is not None:
        out["paragraph"] = _int_value(para, "paragraph", 0)
    cr = raw.get("charRange")
    if cr is not None:
        if not isinstance(cr, (list, tuple)) or len(cr) != 2:
            raise ValueError("charRange must be a [start, end] pair, got %r" % (cr,))
        st = _int_value(cr[0], "charRange[0]", 0)
        end = _int_value(cr[1], "charRange[1]", 0)
        if end < st:
            raise ValueError("charRange end must be >= start, got %r" % (cr,))
        out["charRange"] = (st, end)

    # repeat / autoRev
    if raw.get("repeatCount") is not None:
        out["repeatCount"] = _norm_repeat(raw["repeatCount"])
        rd = raw.get("repeatDelayMs", 0)
        out["repeatDelayMs"] = 0 if rd is None else _int_value(rd, "repeatDelayMs", 0)
        out["autoRev"] = bool(raw.get("autoRev", False))

    # easing
    if raw.get("accelerate") is not None:
        out["accelerate"] = _ease_value(raw["accelerate"], "accelerate")
    if raw.get("decelerate") is not None:
        out["decelerate"] = _ease_value(raw["decelerate"], "decelerate")

    if "degrees" in raw and raw["degrees"] is not None:
        try:
            deg = float(raw["degrees"])
        except (TypeError, ValueError):
            raise ValueError("degrees must be a number, got %r" % (raw["degrees"],))
        if not math.isfinite(deg):
            raise ValueError("degrees must be finite, got %r" % (raw["degrees"],))
        out["degrees"] = deg

    # overshoot 参数总是校验（即使效果不支持，也早失败而不是静默忽略错曲线）
    if raw.get("overshoot") is not None:
        for k in ("overshoot", "curve", "curveSamples", "curveEasing",
                  "overshootDistance", "overshootScaleFrom"):
            if k in raw:
                out[k] = raw[k]
        _resolve_curve(out)
        _samples(out)
        for k in ("overshootDistance", "overshootScaleFrom"):
            if k in out and out[k] is not None:
                if isinstance(out[k], bool):
                    raise ValueError("%s must be a number, got %r" % (k, out[k]))
                try:
                    fv = float(out[k])
                except (TypeError, ValueError):
                    raise ValueError("%s must be a number, got %r" % (k, out[k]))
                if not math.isfinite(fv):
                    raise ValueError("%s must be finite, got %r" % (k, out[k]))
                out[k] = fv

    if "motionPath" in raw and raw["motionPath"] is not None:
        out["motionPath"] = _normalize_motion_path(raw["motionPath"])

    if raw.get("triggerSpid") is not None:
        tsp = raw["triggerSpid"]
        if isinstance(tsp, bool) or not isinstance(tsp, int) or tsp <= 0:
            raise ValueError("triggerSpid must be a positive integer shape id, got %r" % (tsp,))
        out["triggerSpid"] = tsp
    return out


def _place_anims(anims: list) -> list:
    """把一组（已按点击分组的）动画排进时间线分组；返回 groups（副本）。"""
    groups = []
    grp_count: dict[int, int] = {}
    prev_start = group_end = 0
    for a in anims:
        trig = a["trigger"]
        if trig == "onClick" or not groups:
            groups.append({"auto": trig != "onClick", "items": []})
            prev_start = group_end = 0
        base = group_end if trig == "afterPrev" else (prev_start if trig == "withPrev" else 0)
        start = base + max(0, int(a.get("delayMs", 0)))
        gid = grp_count.get(a["spid"], 0)
        grp_count[a["spid"]] = gid + 1
        a["grpId"] = gid  # 回写副本，供 bld_ps_xml 复用，避免两处计数器发散
        a["startMs"] = start
        groups[-1]["items"].append({"a": a, "startMs": start, "grpId": gid})
        prev_start = start
        end = start + max(1, int(a.get("durationMs", 500)))
        group_end = max(group_end, end)
    return groups


def _preset_subtype(anim: dict) -> int:
    base = PRESET[anim["effect"]][2]
    d = anim.get("direction")
    if not d:
        return base
    if anim["effect"] in ("flyIn", "flyOut"):
        return FLY_SUB.get(d, base)
    if anim["effect"] in ("wipe", "wipeOut"):
        return WIPE_SUB.get(d, base)
    return base


def _effect_par_xml(gen: IdGen, p: dict, warnings: list) -> str:
    a = p["a"]
    pid, cls, _ = PRESET[a["effect"]]
    repeat_attr = ""
    if a.get("repeatCount") is not None:
        repeat_attr = (' repeatCount="%s" repeatDelay="%d"'
                       % (_fmt_repeat(a["repeatCount"]), int(a.get("repeatDelayMs", 0))))
        if a.get("autoRev"):
            repeat_attr += ' autoRev="1"'
    ease_attr = ""
    if a.get("accelerate"):
        ease_attr += ' accelerate="%d"' % int(a["accelerate"])
    if a.get("decelerate"):
        ease_attr += ' decelerate="%d"' % int(a["decelerate"])
    return ('<p:par><p:cTn id="%d" presetID="%d" presetClass="%s" presetSubtype="%d" fill="hold" '
            'grpId="%d" nodeType="%s"%s%s>'
            '<p:stCondLst><p:cond delay="%d"/></p:stCondLst>'
            '<p:childTnLst>%s</p:childTnLst></p:cTn></p:par>'
            % (gen.next(), pid, cls, _preset_subtype(a), p["grpId"], NODE_TYPE[a["trigger"]],
               repeat_attr, ease_attr, p["startMs"], _effect_behaviors_xml(gen, a, warnings)))


def _group_par_xml(gen: IdGen, g: dict, warnings: list) -> str:
    effects = "".join(_effect_par_xml(gen, p, warnings) for p in g["items"])
    delay = "0" if g["auto"] else "indefinite"
    return ('<p:par><p:cTn id="%d" fill="hold">'
            '<p:stCondLst><p:cond delay="%s"/></p:stCondLst>'
            '<p:childTnLst><p:par>'
            '<p:cTn id="%d" fill="hold"><p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            '<p:childTnLst>%s</p:childTnLst></p:cTn>'
            '</p:par></p:childTnLst></p:cTn></p:par>'
            % (gen.next(), delay, gen.next(), effects))


def _bld_ps_xml(anims: Iterable[dict]) -> str:
    """生成 bldLst：bldP 的 grpId 复用 place_anims 已分配好的值，避免两处计数器发散。"""
    out, seen = [], set()
    for a in anims:
        spid = a["spid"]
        gid = a.get("grpId", 0)
        if a.get("paragraph") is not None:
            key = "p:%s" % spid
            if key in seen:
                continue
            seen.add(key)
            out.append('<p:bldP spid="%d" grpId="%d" uiExpand="1" build="p"/>' % (spid, gid))
        else:
            key = "%s:%s" % (spid, gid)
            if key in seen:
                continue
            seen.add(key)
            out.append('<p:bldP spid="%d" grpId="%d"/>' % (spid, gid))
    return "".join(out)


def _interactive_seq_xml(gen: IdGen, trigger_spid: int, anims: list, warnings: list) -> str:
    """点击 trigger_spid 触发的动画序列（PowerPoint 触发器动画）。"""
    if not anims:
        return ""
    groups = "".join(_group_par_xml(gen, g, warnings) for g in _place_anims(anims))
    seq_id = gen.next()
    return ('<p:seq concurrent="1" nextAc="none">'
            '<p:cTn id="%d" restart="whenNotActive" fill="hold" '
            'evtFilter="cancelBubble" nodeType="interactiveSeq">'
            '<p:stCondLst><p:cond evt="onClick" delay="0"><p:tgtEl>'
            '<p:spTgt spid="%d"/></p:tgtEl></p:cond></p:stCondLst>'
            '<p:childTnLst>%s</p:childTnLst></p:cTn></p:seq>' % (seq_id, trigger_spid, groups))


def _build_timing_xml(anims: Iterable[dict], triggers: Optional[Iterable[dict]], warnings: list) -> str:
    triggers = list(triggers or [])
    main_anims = [_normalize_anim(a) for a in anims
                  if not (isinstance(a, dict) and a.get("triggerSpid"))]
    trig_norm = []
    for t in triggers:
        if not isinstance(t, dict):
            raise ValueError("each trigger group must be a dict, got %r" % (type(t).__name__,))
        tsp = t.get("triggerSpid")
        if isinstance(tsp, bool) or not isinstance(tsp, int) or tsp <= 0:
            raise ValueError("trigger group needs a positive integer triggerSpid, got %r" % (tsp,))
        tas = [_normalize_anim(a) for a in (t.get("animations") or [])]
        for a in tas:
            a["triggerSpid"] = tsp
        if tas:
            trig_norm.append({"triggerSpid": tsp, "animations": tas})
    if not main_anims and not trig_norm:
        return ""  # 绝不写空 timing（空 childTnLst 会让 PowerPoint 拒绝打开文件）
    gen = IdGen()
    root_id, seq_id = gen.next(), gen.next()
    main_seq = ""
    if main_anims:
        groups_xml = "".join(_group_par_xml(gen, g, warnings) for g in _place_anims(main_anims))
        main_seq = ('<p:seq concurrent="1" nextAc="seek">'
                    '<p:cTn id="%d" dur="indefinite" nodeType="mainSeq">'
                    '<p:childTnLst>%s</p:childTnLst></p:cTn>'
                    '<p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
                    '<p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
                    '</p:seq>' % (seq_id, groups_xml))
    trig_seq = "".join(_interactive_seq_xml(gen, t["triggerSpid"], t["animations"], warnings)
                       for t in trig_norm)
    blds = _bld_ps_xml(main_anims + [a for t in trig_norm for a in t["animations"]])
    return ('<p:timing xmlns:p="%s"><p:tnLst><p:par>'
            '<p:cTn id="%d" dur="indefinite" restart="never" nodeType="tmRoot"><p:childTnLst>'
            '%s%s</p:childTnLst></p:cTn></p:par></p:tnLst>'
            '%s</p:timing>'
            % (P_NS, root_id, main_seq, trig_seq,
               ("<p:bldLst>%s</p:bldLst>" % blds) if blds else ""))


def build_timing_xml(anims, triggers=None) -> str:
    """把动画列表编译为 p:timing XML 字符串（空列表返回 ''，不写空 timing）。

    anims: 动画 dict 列表。每条至少要有已解析的 'spid'（int shape id）与 'effect'；
           可选 'trigger'（onClick/withPrev/afterPrev 或 click/with/after，默认 afterPrev）、
           'durationMs'（默认 500）、'delayMs'、'direction'、'repeatCount'、'repeatDelayMs'、
           'autoRev'、'accelerate'、'decelerate'、'degrees'、'overshoot'、'curve'、
           'curveSamples'、'curveEasing'、'overshootDistance'、'overshootScaleFrom'、
           'motionPath'、'paragraph'、'charRange'。带 'triggerSpid' 的条目属于触发器序列，
           需通过 triggers 传入（形如 [{'triggerSpid': 5, 'animations': [...]}]）。
    返回：自包含的 <p:timing xmlns:p="...">...</p:timing>；所有 cTn id 唯一（从 1 递增）。
    注意：本函数不解析 target 名称，也不检查 spid 是否存在于某页——那是 apply_motion /
    validate_motion 的职责。非法参数抛 ValueError。
    """
    warnings: list = []
    return _build_timing_xml(anims, triggers, warnings)


# ---------------------------------------------------------------------------
# 切换 XML
# ---------------------------------------------------------------------------
def _norm_speed(value: Any) -> str:
    if value is None:
        return "med"
    s = str(value).strip().lower()
    s = {"medium": "med", "normal": "med"}.get(s, s)
    if s not in SPEEDS:
        raise ValueError("transition speed must be one of %s, got %r" % (SPEEDS, value))
    return s


def _transition_xml(spec: Any, warnings: list) -> str:
    if spec is None or spec == "" or spec is False:
        return ""
    if isinstance(spec, str):
        spec = {"effect": spec}
    if not isinstance(spec, dict):
        raise ValueError("transition must be a dict or str, got %s" % type(spec).__name__)

    raw_eff = spec.get("effect", "fade")
    if raw_eff is None:
        return ""
    eff = str(raw_eff).strip().lower()
    if eff in ("none", ""):
        return ""
    spd = _norm_speed(spec.get("speed"))
    adv_raw = spec.get("advanceAfterMs")
    if adv_raw is None:
        adv_raw = spec.get("advTm")
    adv = None
    if adv_raw is not None and adv_raw is not False:
        adv = _int_value(adv_raw, "advanceAfterMs", 0)
    adv_click = spec.get("advanceOnClick", spec.get("advClick"))
    click_flag = None if adv_click is None else (1 if bool(adv_click) else 0)
    dur_ms = None
    if spec.get("durationMs") is not None:
        # durationMs=0 允许：表示瞬时切换（如 ppt.Slide.transition(None, auto_ms=...) 生成的 cut 自动换片），
        # 此时不写 p14:dur（cut 本身就是瞬时；旧版本也能读），advTm 仍照常写入。
        dur_ms = _int_value(spec["durationMs"], "durationMs", 0)
        if dur_ms == 0:
            dur_ms = None

    adv_attrs = ""
    if adv is not None:
        # 定时自动换片：未显式指定 advanceOnClick 时与参考实现一致，关闭点击推进（纯定时）。
        adv_attrs = ' advClick="%d" advTm="%d"' % (0 if click_flag is None else click_flag, adv)
    elif click_flag is not None:
        adv_attrs = ' advClick="%d"' % click_flag

    # ---- 平滑切换 Morph (p159 + mc:AlternateContent，回退 fade) ----
    if eff == "morph":
        option = str(spec.get("option", "byObject") or "byObject").strip()
        if option not in MORPH_OPTIONS:
            raise ValueError("morph option must be byObject|byWord|byChar, got %r" % (option,))
        if option != "byObject":
            warnings.append('transition: morph option="%s" 在多数 PowerPoint 版本会静默降级为淡出；'
                            '如非必要请用 byObject' % option)
        # p14:dur 仅被较新版本识别；spd 才是通用旋钮，二者都写以兼容。
        choice_attrs = ' spd="%s"' % spd
        if dur_ms is not None:
            choice_attrs += ' p14:dur="%d"' % dur_ms
        choice_attrs += adv_attrs
        fallback_attrs = ' spd="%s"%s' % (spd, adv_attrs)
        return ('<mc:AlternateContent xmlns:mc="%s" xmlns:p="%s" xmlns:p159="%s" xmlns:p14="%s">'
                '<mc:Choice Requires="p159"><p:transition%s><p159:morph option="%s"/></p:transition></mc:Choice>'
                '<mc:Fallback><p:transition%s><p:fade/></p:transition></mc:Fallback>'
                '</mc:AlternateContent>'
                % (MC_NS, P_NS, P159_NS, P14_NS, choice_attrs, option, fallback_attrs))

    # ---- 轮盘切换 Wheel (辐条数 1/2/3/4/8) ----
    if eff in ("wheel", "rotate"):
        spokes_raw = spec.get("spokes", 4)
        try:
            spokes = _int_value(spokes_raw, "spokes")
        except ValueError:
            spokes = 4
            warnings.append("transition: wheel spokes %r is not an integer, using 4" % (spokes_raw,))
        if spokes not in (1, 2, 3, 4, 8):
            warnings.append("transition: wheel spokes %r not in (1, 2, 3, 4, 8), using 4" % (spokes,))
            spokes = 4
        inner = '<p:wheel spokes="%d"/>' % spokes
    else:
        tag = TRANSITION_TAGS.get(eff)
        if tag is None:
            warnings.append('transition: unknown effect "%s", falling back to fade' % eff)
            tag = "fade"
        inner = "<p:%s/>" % tag
    if dur_ms is not None:
        return ('<p:transition xmlns:p="%s" xmlns:p14="%s" spd="%s" p14:dur="%d"%s>%s</p:transition>'
                % (P_NS, P14_NS, spd, dur_ms, adv_attrs, inner))
    return '<p:transition xmlns:p="%s" spd="%s"%s>%s</p:transition>' % (P_NS, spd, adv_attrs, inner)


def transition_xml(spec) -> str:
    """把切换描述编译为 XML 字符串（None / '' / {'effect':'none'} 返回 ''）。

    spec 可为字符串（如 'fade'）或 dict：
      effect: morph / fade / push / wipe / wheel / cut / dissolve / split / cover / blinds /
              checker / comb / circle / diamond / plus / wedge / strips / random / newsflash /
              pull / zoom ...（未知效果回退 fade）
      durationMs: 毫秒；>0 时 Morph 写 p14:dur 到 mc:Choice 的 p:transition（spd 保留为通用回退），
                  其它切换写 p14:dur（PowerPoint 2010+ 识别；旧版本回退 spd）；=0 表示瞬时切换（不写 p14:dur，
                  例如自动换片的 cut）
      speed: 'slow' | 'med' | 'fast'（也接受 'medium'/'normal'）
      advanceAfterMs: 自动换片毫秒（写 advTm；默认同时 advClick="0" 关闭点击推进）
      advanceOnClick: False/True 显式控制 advClick
      option: Morph 专用 byObject（默认）| byWord | byChar（非 byObject 会有降级警告）
      spokes: wheel 专用 1/2/3/4/8
    Morph 返回 mc:AlternateContent（Choice Requires="p159" 含 p159:morph，Fallback 为 p:fade）。
    参数非法抛 ValueError；可回退的情况（未知 transition 效果、非 byObject）由调用方收集警告。
    """
    warnings: list = []
    return _transition_xml(spec, warnings)


# ---------------------------------------------------------------------------
# apply_motion / compile_pptx
# ---------------------------------------------------------------------------
def _fragment_elements(xml: str):
    wrapper = '<root xmlns:p="%s" xmlns:mc="%s" xmlns:p159="%s" xmlns:p14="%s">%s</root>' % (
        P_NS, MC_NS, P159_NS, P14_NS, xml)
    return list(etree.fromstring(wrapper.encode("utf-8")))


def _has_transition_descendant(el) -> bool:
    for d in el.iter():
        if _ns(d) == P_NS and _local(d) == "transition":
            return True
    return False


def _remove_slide_motion(sld) -> None:
    """删除旧的 transition / timing 及包裹 Morph 的 mc:AlternateContent（保留其它扩展）。"""
    for el in list(sld):
        ns, ln = _ns(el), _local(el)
        if ns == P_NS and ln in ("transition", "timing"):
            sld.remove(el)
        elif ln == "AlternateContent" and _has_transition_descendant(el):
            sld.remove(el)


def _insert_motion(sld, transition_xml_str: str, timing_xml_str: str) -> None:
    """按 cSld -> clrMapOvr -> transition -> timing -> extLst 顺序插入片段。"""
    frag = (transition_xml_str or "") + (timing_xml_str or "")
    if not frag:
        return
    children = list(sld)
    pos = 0
    for anchor in ("clrMapOvr", "cSld"):
        el = sld.find(_qn(anchor))
        if el is not None:
            pos = children.index(el) + 1
            break
    ext = sld.find(_qn("extLst"))
    if ext is not None:
        pos = min(pos, children.index(ext))
    for el in _fragment_elements(frag):
        sld.insert(pos, el)
        pos += 1


def _order_problem(sld, idx: int = 0) -> Optional[str]:
    slots = []
    for el in sld:
        ns, ln = _ns(el), _local(el)
        if ns == P_NS and ln in SLIDE_ORDER:
            slots.append(ln)
        elif ln == "AlternateContent" and _has_transition_descendant(el):
            slots.append("transition")
    ranks = [SLIDE_ORDER.index(n) for n in slots]
    if ranks != sorted(ranks):
        return ("p%d: p:sld child order is %s, expected %s; PowerPoint silently ignores "
                "out-of-order transition/timing." % (idx, slots, " -> ".join(SLIDE_ORDER[:4])))
    return None


def _prepare_anim(slide, raw: Any, tw: list) -> Optional[dict]:
    """解析 target 并规范化单条动画；失败抛 ValueError / AmbiguousTarget；告警追加到 tw。"""
    if not isinstance(raw, dict):
        raise ValueError("each animation must be a dict, got %r" % (type(raw).__name__,))
    if "target" in raw and raw["target"] is not None:
        target = raw["target"]
    elif "shape_id" in raw and raw["shape_id"] is not None:
        target = raw["shape_id"]
    elif "spid" in raw and raw["spid"] is not None:
        target = raw["spid"]
    else:
        raise ValueError("animation is missing 'target'")
    spid = _resolve_spid(slide, target)
    if spid is None:
        raise ValueError("target not found: %r" % (target,))
    built: dict[str, Any] = {"spid": spid}
    for k in ("effect", "trigger", "durationMs", "delayMs", "direction", "repeatCount",
              "repeatDelayMs", "autoRev", "degrees", "overshoot", "curve", "curveSamples",
              "curveEasing", "overshootDistance", "overshootScaleFrom", "motionPath",
              "paragraph", "charRange", "accelerate", "decelerate"):
        if k in raw:
            built[k] = raw[k]
    if raw.get("triggerShape") is not None:
        try:
            tsp = _resolve_spid(slide, raw["triggerShape"])
        except AmbiguousTarget as e:
            raise AmbiguousTarget("triggerShape: %s" % e)
        if tsp is None:
            tw.append("triggerShape not found: %r; animation stays in the main sequence"
                      % (raw["triggerShape"],))
        else:
            built["triggerSpid"] = tsp
    norm = _normalize_anim(built)
    if norm.get("charRange") is not None:
        tw.append('charRange is unreliable (bldLst only emits build="p"); use paragraph instead')
    if norm.get("paragraph") is not None:
        # 段落索引越界：PowerPoint 找不到对应段落时动画不会播，给出告警（0 基索引）
        try:
            shape = next((sh for sh in _top_shapes(slide)
                          if getattr(sh, "shape_id", None) == spid), None)
            if shape is not None and getattr(shape, "has_text_frame", False):
                n_para = len(shape.text_frame.paragraphs)
                if norm["paragraph"] >= n_para:
                    tw.append("paragraph %d is out of range for shape %r (it has %d paragraphs, "
                              "0-based); this build may not play" % (norm["paragraph"], shape.name, n_para))
        except Exception:
            pass
    return norm


def _apply_to_slide(slide, sspec: Any, idx: int, warnings: list):
    """改写单页的 transition / timing；返回 (applied_anims, transition_effect_or_None, is_morph)。"""
    if sspec is None:
        sspec = {}
    if isinstance(sspec, (list, tuple)):
        sspec = {"animations": list(sspec)}
    if not isinstance(sspec, dict):
        warnings.append("p%d: slide spec must be a dict, got %r; ignored" % (idx, type(sspec).__name__))
        return 0, None, False
    sld = slide._element
    _remove_slide_motion(sld)

    # ---- transition ----
    t_xml = ""
    t_effect = None
    t_spec = sspec.get("transition")
    if t_spec:
        tw: list = []
        try:
            t_xml = _transition_xml(t_spec, tw)
        except (ValueError, TypeError) as e:
            warnings.append("p%d: transition skipped: %s" % (idx, e))
            t_xml = ""
            tw = []
        warnings.extend("p%d: %s" % (idx, w) for w in tw)
        if t_xml:
            eff = t_spec if isinstance(t_spec, str) else (t_spec.get("effect", "fade") if isinstance(t_spec, dict) else "fade")
            t_effect = str(eff or "fade").strip().lower()

    # ---- animations ----
    raw_anims = sspec.get("animations")
    if raw_anims is None:
        raw_anims = []
    if not isinstance(raw_anims, (list, tuple)):
        warnings.append("p%d: 'animations' must be a list, got %r; ignored" % (idx, type(raw_anims).__name__))
        raw_anims = []
    prepared: list = []
    trig_map: dict = {}
    for raw in raw_anims:
        tw = []
        try:
            a = _prepare_anim(slide, raw, tw)
        except AmbiguousTarget as e:
            warnings.append("p%d: %s; animation skipped" % (idx, e))
            continue
        except (ValueError, TypeError, KeyError) as e:
            warnings.append("p%d: %s; animation skipped" % (idx, e))
            continue
        warnings.extend("p%d: %s" % (idx, w) for w in tw)
        if a is None:
            continue
        if a.get("triggerSpid") is not None:
            trig_map.setdefault(a["triggerSpid"], []).append(a)
            continue
        prepared.append(a)
    trig_list = [{"triggerSpid": k, "animations": v} for k, v in trig_map.items()]
    tim_xml = ""
    if prepared or trig_list:
        bw: list = []
        try:
            tim_xml = _build_timing_xml(prepared, trig_list, bw)
        except (ValueError, TypeError) as e:
            warnings.append("p%d: timing build failed: %s; animations skipped" % (idx, e))
            tim_xml = ""
            bw = []
        warnings.extend("p%d: %s" % (idx, w) for w in bw)
    n_applied = (len(prepared) + sum(len(v) for v in trig_map.values())) if tim_xml else 0

    # ---- insert in schema order ----
    try:
        _insert_motion(sld, t_xml, tim_xml)
    except Exception as e:  # pragma: no cover - lxml/parse failure is exceptional
        warnings.append("p%d: failed to insert transition/timing XML: %s" % (idx, e))
        return 0, None, False
    problem = _order_problem(sld, idx)
    if problem:
        warnings.append(problem)
    return n_applied, (t_effect if t_xml else None), (t_effect == "morph" if t_xml else False)


def _fresh_morph_names(slide) -> tuple[list, list]:
    """收集幻灯片上的 !! 形状名（用于 apply 阶段的配对/重名提醒）。"""
    names, dups = [], []
    for sh in _iter_shapes_deep(_top_shapes(slide)):
        nm = getattr(sh, "name", "") or ""
        if nm.startswith("!!"):
            if nm in names:
                if nm not in dups:
                    dups.append(nm)
            else:
                names.append(nm)
    return names, dups


def apply_motion(prs, slide_specs: dict) -> dict:
    """把动画/切换写入 python-pptx Presentation 的每一页（就地修改，不保存）。

    prs: python-pptx Presentation 对象。
    slide_specs: {1-based slide index: {'transition': dict|str|None, 'animations': [dict]}}；
                 键可为 int 或数字字符串；未列出的页面保持原样；列出的页面用 spec 整体替换
                 旧的 transition / timing（transition=None 且 animations=[] 即清除该页动效）。
                 也容忍 list（下标即页序）与「slide 值直接是动画列表」的形式。
    animation dict（dsh-pptx-animation DSL）：
        target: shape id (int，必须存在) / 名称 str（精确优先、唯一子串、回退文本）/
                {'name'|'text'|'shape_id'|'id'} / 鸭子类型 ShapeRef
        effect: appear fade flyIn wipe splitIn bounce flipIn zoom pulse spin grow teeter
                disappear fadeOut flyOut wipeOut shrink zoomOut motionPath（大小写/别名容错）
        trigger: onClick/withPrev/afterPrev（或 click/with/after；默认 afterPrev）
        durationMs (默认 500)、delayMs (默认 0)、direction (top/bottom/left/right，默认 bottom)、
        repeatCount (次数或 'indefinite')、repeatDelayMs、autoRev、accelerate、decelerate (0-100)、
        degrees (spin)、overshoot (+curve/curveSamples/curveEasing/overshootDistance/overshootScaleFrom)、
        motionPath (如 'M 0 0 C 0.1 -0.2 0.3 -0.2 0.4 0 E')、paragraph (0 基，按段构建)、
        charRange ([start,end]，不推荐)、triggerShape（点击该形状触发的交互序列）。
    transition dict：见 transition_xml（effect/durationMs/speed/advanceAfterMs/advanceOnClick/
        option/spokes/...）。
    返回 {'animations': 实际写入的动画条数, 'warnings': [人读告警...],
          'transitions': 写入的切换数, 'morphs': Morph 数,
          'slides': [{'slide', 'animations', 'transition'}]}。
    自动播放（advTm）属于 transition；点击推进（onClick）与自动入场（afterPrev/withPrev）属于 timing；
    纯静态页不写 transition/timing；无动画的页绝不写空 timing。
    """
    warnings: list = []
    if slide_specs is None:
        slide_specs = {}
    if isinstance(slide_specs, (list, tuple)):
        slide_specs = {i + 1: v for i, v in enumerate(slide_specs) if v is not None}
    if not isinstance(slide_specs, dict):
        raise TypeError("slide_specs must be a dict keyed by 1-based slide index, got %r"
                        % type(slide_specs).__name__)
    by_idx: dict = {}
    for k, v in slide_specs.items():
        try:
            if isinstance(k, bool):
                raise ValueError
            idx = int(str(k).strip())
        except (TypeError, ValueError):
            warnings.append("invalid slide key %r ignored" % (k,))
            continue
        by_idx[idx] = v

    slides = list(prs.slides)
    n = len(slides)
    total_anims = total_trans = total_morphs = 0
    slides_info: list = []
    for idx in sorted(by_idx):
        if idx < 1 or idx > n:
            warnings.append("spec for slide %d ignored: deck has %d slides" % (idx, n))
            continue
        slide = slides[idx - 1]
        before = len(warnings)
        n_applied, t_effect, is_morph = _apply_to_slide(slide, by_idx[idx], idx, warnings)
        total_anims += n_applied
        if t_effect is not None:
            total_trans += 1
        if is_morph:
            total_morphs += 1
            names, dups = _fresh_morph_names(slide)
            if dups:
                warnings.append("p%d: duplicate !! shape names on a Morph slide: %s "
                                "(Morph pairing is ambiguous)" % (idx, ", ".join(dups)))
            # 注：首页 Morph 无上一页可配对只在 validate_motion 中提醒（morph_no_previous），
            # 避免与上层 Deck 的配对 QA 重复告警。
        slides_info.append({"slide": idx, "animations": n_applied, "transition": t_effect})
        del before
    return {"animations": total_anims, "warnings": warnings, "transitions": total_trans,
            "morphs": total_morphs, "slides": slides_info}


def compile_pptx(src, dst, spec) -> dict:
    """读取 src 演示文稿，按 spec 写入动效后另存为 dst，并做结构校验。

    src / dst: pptx 路径。spec: dict（或 JSON 文件路径）：
        {
          'defaults': {'durationMs': 500, 'direction': 'bottom', 'trigger': 'afterPrev',
                       'transition': {...}（可选：仅在 slide 未写 transition 时套用）},
          'slides': {'1': {'transition': {...} | 'morph' | None,
                           'animations': [{'target': 'Title', 'effect': 'fade', ...}]}, ...}
        }
    slides 也可为 list（下标即页序）；键可为 int 或字符串。not in deck 的页被忽略并告警。
    返回 dict：
        {'src', 'dst', 'slides', 'animations', 'transitions', 'morphs',
         'warnings': [...], 'errors': [...], 'ok': bool, 'validation': validate_motion 报告}
    说明：不写 AIGC 标识（由上层 Deck.build 调 core.stamp_ooxml 负责）；不调用任何 Office/COM；
    校验只证明 OOXML 结构自洽，真实放映效果仍需 PowerPoint/WPS 实机确认。
    """
    if isinstance(spec, (str, Path)):
        spec_path = Path(spec)
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise TypeError("spec must be a dict or a JSON file path, got %r" % type(spec).__name__)
    if "slides" not in spec:
        extra = [k for k in spec if k not in ("defaults", "name", "meta", "title")]
        raise ValueError('spec has no "slides" key'
                         + (" but has top-level %s" % extra if extra else "")
                         + '. Expected {"defaults": {...}, "slides": {"1": {...}}}. '
                           'Did you forget the "slides" wrapper?')
    slides_spec = spec.get("slides")
    if slides_spec is None:
        slides_spec = {}
    if isinstance(slides_spec, (list, tuple)):
        slides_spec = {str(i + 1): v for i, v in enumerate(slides_spec) if v is not None}
    if not isinstance(slides_spec, dict):
        raise ValueError('spec["slides"] must be a dict keyed by 1-based slide index, got %r'
                         % type(slides_spec).__name__)
    defaults = spec.get("defaults") or {}
    if not isinstance(defaults, dict):
        defaults = {}

    prs = Presentation(str(src))
    n = len(prs.slides)
    eff_specs: dict = {}
    for k, v in slides_spec.items():
        if not isinstance(v, dict):
            eff_specs[k] = v
            continue
        ss = dict(v)
        if "transition" not in ss and defaults.get("transition") is not None:
            ss["transition"] = defaults["transition"]
        anims = []
        raw_anims = ss.get("animations") or []
        if isinstance(raw_anims, (list, tuple)):
            for raw in raw_anims:
                if isinstance(raw, dict):
                    merged = dict(raw)
                    for dk in _ANIM_DEFAULT_KEYS:
                        if dk not in merged and dk in defaults:
                            merged[dk] = defaults[dk]
                    anims.append(merged)
                else:
                    anims.append(raw)
        else:
            anims = raw_anims
        ss["animations"] = anims
        eff_specs[k] = ss

    warnings: list = []
    if not slides_spec:
        warnings.append("spec.slides is empty — nothing to animate")
    result = apply_motion(prs, eff_specs)
    warnings.extend(result["warnings"])

    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(dst_p))
    try:
        report = validate_motion(str(dst_p))
    except Exception as e:  # 校验器自身异常不应吞掉已保存的成品，但必须显式失败
        report = {"ok": False, "pptx": str(dst_p), "slide_count": n,
                  "errors": [{"slide": 0, "code": "validation_failed", "message": str(e)}],
                  "warnings": [], "slides": [], "summary": {"errors": 1, "warnings": 0},
                  "checks": {"validation": False}}
    errors = ["p%s: %s: %s" % (e.get("slide", 0), e.get("code", "error"), e.get("message", ""))
              for e in report.get("errors", [])]
    return {
        "src": str(src), "dst": str(dst_p), "slides": n,
        "animations": result["animations"], "transitions": result["transitions"],
        "morphs": result["morphs"], "warnings": warnings, "errors": errors,
        "ok": bool(report.get("ok", False)) and not errors,
        "validation": report,
    }


# ---------------------------------------------------------------------------
# 结构分析 / 回读 / 校验
# ---------------------------------------------------------------------------
TRANSITION_ERROR_CODES = {"transition_count", "transition_empty", "transition_structure",
                          "transition_duration", "transition_advance",
                          "morph_structure", "morph_fallback", "morph_option"}


def _path_find(el, *locals_):
    cur = el
    for ln in locals_:
        if cur is None:
            return None
        cur = cur.find(_qn(ln))
    return cur


def _transition_common_attrs(tr, idx: int, err, warn) -> dict:
    d = {"spd": tr.get("spd"), "advance_on_click": tr.get("advClick"),
         "advance_after_ms": None, "duration_ms": None}
    adv = tr.get("advTm")
    if adv is not None:
        try:
            d["advance_after_ms"] = _int_value(adv, "advTm", 0)
        except ValueError:
            err("transition_advance", "p:transition has invalid advTm=%r" % (adv,))
    ac = tr.get("advClick")
    if ac is not None and ac not in ("0", "1", "true", "false"):
        err("transition_advance", "p:transition has invalid advClick=%r" % (ac,))
    dur_raw = None
    for k, v in tr.attrib.items():
        if etree.QName(k).localname == "dur":
            dur_raw = v
            break
    if dur_raw is not None:
        try:
            d["duration_ms"] = _int_value(dur_raw, "p14:dur", 0)
        except ValueError:
            err("transition_duration", "p:transition has invalid duration p14:dur=%r" % (dur_raw,))
    return d


def _transition_effect_children(tr):
    return [ch for ch in tr if _ns(ch) == P_NS and _local(ch) != "extLst"]


def _parse_direct_transition(tr, idx: int, err, warn) -> dict:
    attrs = _transition_common_attrs(tr, idx, err, warn)
    morphs = list(tr.iter("{%s}morph" % P159_NS))
    kids = _transition_effect_children(tr)
    if morphs:
        eff = "morph"
        err("morph_structure",
            "p159:morph appears in a direct p:transition without mc:AlternateContent fallback; "
            "older PowerPoint versions ignore it and some refuse the file")
        if kids:
            warn("transition_structure", "morph transition also contains sibling effect elements")
    else:
        if not kids:
            err("transition_empty", "p:transition contains no effect element")
            eff = None
        else:
            eff = _local(kids[0])
            if len(kids) > 1:
                err("transition_structure", "p:transition contains %d effect elements; expected exactly one"
                    % len(kids))
    d = {"effect": eff, "placement": "direct", "morph": eff == "morph",
         "fallback": None, "option": None, "requires": None, "has_fallback": False}
    d.update(attrs)
    return d


def _parse_alt_transition(alt, idx: int, err, warn) -> dict:
    choices = [c for c in alt if _ns(c) == MC_NS and _local(c) == "Choice"]
    fallbacks = [c for c in alt if _ns(c) == MC_NS and _local(c) == "Fallback"]
    choice_trs = [t for c in choices for t in c.iter(_qn("transition"))]
    choice_morphs = [m for c in choices for m in c.iter("{%s}morph" % P159_NS)]
    fb_trs = [t for c in fallbacks for t in c.iter(_qn("transition"))]
    if not choices:
        err("morph_structure", "mc:AlternateContent has no mc:Choice")
    if choice_morphs:
        for c in choices:
            req = c.get("Requires") or ""
            if "p159" not in req.split():
                err("morph_structure",
                    'mc:Choice Requires=%r must include "p159" for a Morph transition' % (req,))
        if len(choice_trs) != 1:
            err("morph_structure", "Morph mc:Choice must contain exactly one p:transition, found %d"
                % len(choice_trs))
        option = choice_morphs[0].get("option", "byObject")
        if option not in MORPH_OPTIONS:
            err("morph_option", "p159:morph option=%r is not byObject|byWord|byChar" % (option,))
        elif option != "byObject":
            warn("morph_option", "p159:morph option=%r silently degrades to fade in most PowerPoint versions"
                 % (option,))
        if len(choice_morphs) > 1:
            err("morph_structure", "mc:Choice contains %d p159:morph elements; expected one"
                % len(choice_morphs))
        if not fallbacks:
            err("morph_fallback", "Morph mc:AlternateContent has no mc:Fallback")
        fb_eff = None
        if fallbacks:
            if len(fb_trs) != 1:
                err("morph_fallback",
                    "Morph mc:Fallback must contain exactly one p:transition, found %d" % len(fb_trs))
            if fb_trs:
                fk = _transition_effect_children(fb_trs[0])
                if not fk:
                    err("morph_fallback", "Morph mc:Fallback p:transition is empty")
                else:
                    fb_eff = _local(fk[0])
                    if fb_eff != "fade":
                        warn("morph_fallback",
                             "Morph mc:Fallback effect is <p:%s>; the recommended fallback is <p:fade>" % fb_eff)
        attrs = _transition_common_attrs(choice_trs[0], idx, err, warn) if choice_trs else {}
        if attrs and attrs.get("duration_ms") is None:
            warn("morph_duration",
                 "Morph transition has no p14:dur; duration falls back to spd=%r" % (attrs.get("spd"),))
        d = {"effect": "morph", "placement": "alternateContent", "morph": True,
             "option": option, "fallback": fb_eff, "requires": "p159",
             "has_fallback": bool(fallbacks)}
        d.update(attrs)
        return d
    # 非 Morph 的 AlternateContent（允许，但不常见）
    tr = choice_trs[0] if choice_trs else (fb_trs[0] if fb_trs else None)
    if tr is None:
        err("transition_structure", "mc:AlternateContent does not contain a p:transition")
        return {"effect": None, "placement": "alternateContent", "morph": False,
                "fallback": None, "option": None, "requires": None, "has_fallback": bool(fallbacks)}
    kids = _transition_effect_children(tr)
    if not kids:
        err("transition_empty", "p:transition inside mc:AlternateContent contains no effect element")
        eff = None
    else:
        eff = _local(kids[0])
        if len(kids) > 1:
            err("transition_structure", "p:transition inside mc:AlternateContent contains %d effects" % len(kids))
    d = {"effect": eff, "placement": "alternateContent", "morph": False,
         "fallback": None, "option": None, "requires": None, "has_fallback": bool(fallbacks)}
    d.update(_transition_common_attrs(tr, idx, err, warn))
    return d


def _analyze_timing(idx: int, timing_el, shape_ids: set, shape_names: dict, errors: list, warnings: list) -> dict:
    """解析一页的 p:timing：检查结构 / id / 目标 / bldLst / 时间线，并返回动画与时间线信息。"""
    def err(code, msg):
        errors.append({"slide": idx, "code": code, "message": msg})

    def warn(code, msg):
        warnings.append({"slide": idx, "code": code, "message": msg})

    info: dict[str, Any] = {"present": True, "ctn_count": 0, "effects": 0, "groups": 0,
                            "auto_groups": 0, "click_groups": 0, "interactive_sequences": 0,
                            "bld_count": 0, "monotonic": True, "timeline": {},
                            "animations": []}
    all_ctns = list(timing_el.iter(_qn("cTn")))
    info["ctn_count"] = len(all_ctns)
    # 注意：lxml 的元素代理对象不保证同一性，不能用 id(el) 做键；用稳定的 XPath 路径。
    xpath_tree = timing_el.getroottree()

    # --- cTn id：存在、正整数、全局唯一 ---
    seen_ids: dict = {}
    for ctn in all_ctns:
        raw = ctn.get("id")
        if raw is None:
            err("ctn_id_missing", "p:cTn without id")
            continue
        v = _parse_spid(raw)
        if v is None:
            err("ctn_id_invalid", "p:cTn id=%r is not a positive integer" % (raw,))
            continue
        if v in seen_ids:
            err("ctn_id_duplicate", "duplicate p:cTn id=%d in p:timing (ids must be unique)" % v)
        else:
            seen_ids[v] = True
    for cl in timing_el.iter(_qn("childTnLst")):
        if len(cl) == 0:
            err("empty_child_list",
                "empty <p:childTnLst/> in p:timing (PowerPoint may refuse to open such a file)")

    # --- 根结构 ---
    tnlst = timing_el.find(_qn("tnLst"))
    root_ctn = None
    if tnlst is None:
        err("timing_structure", "p:timing is missing p:tnLst")
    else:
        root_pars = tnlst.findall(_qn("par"))
        if len(root_pars) != 1:
            err("timing_structure", "p:tnLst must contain exactly one root p:par, found %d" % len(root_pars))
        if root_pars:
            root_ctn = root_pars[0].find(_qn("cTn"))
            if root_ctn is None:
                err("timing_structure", "root p:par is missing p:cTn")
            else:
                if root_ctn.get("nodeType") != "tmRoot":
                    err("timing_structure", 'root cTn nodeType should be "tmRoot", got %r'
                        % (root_ctn.get("nodeType"),))
                if root_ctn.get("dur") != "indefinite":
                    err("timing_structure", 'root cTn dur should be "indefinite", got %r'
                        % (root_ctn.get("dur"),))

    # --- 序列与分组 ---
    seqs = []
    if root_ctn is not None:
        rcl = root_ctn.find(_qn("childTnLst"))
        if rcl is not None:
            for ch in rcl:
                if _ns(ch) == P_NS and _local(ch) == "seq":
                    seqs.append(ch)
                else:
                    warn("timing_structure", "unexpected <%s> directly under root childTnLst" % _local(ch))
    main_seq_count = 0
    group_meta: dict = {}
    group_order: list = []
    group_entries: dict = {}
    for si, seq in enumerate(seqs):
        sctn = seq.find(_qn("cTn"))
        if sctn is None:
            err("timing_structure", "p:seq is missing p:cTn")
            continue
        stype = sctn.get("nodeType")
        trig_spid = None
        if stype == "mainSeq":
            main_seq_count += 1
            if sctn.get("dur") != "indefinite":
                err("timing_structure", 'mainSeq cTn dur should be "indefinite", got %r'
                    % (sctn.get("dur"),))
        elif stype == "interactiveSeq":
            info["interactive_sequences"] += 1
            cond = _path_find(sctn, "stCondLst", "cond")
            if cond is None:
                err("interactive_structure", "interactiveSeq is missing stCondLst/cond")
            else:
                if cond.get("evt") != "onClick":
                    warn("interactive_structure",
                         "interactiveSeq cond evt=%r (expected \"onClick\")" % (cond.get("evt"),))
                sp = _path_find(cond, "tgtEl", "spTgt")
                if sp is None:
                    err("interactive_structure", "interactiveSeq trigger condition is missing tgtEl/spTgt")
                else:
                    trig_spid = _parse_spid(sp.get("spid"))
                    if trig_spid is None:
                        err("interactive_structure", "interactiveSeq trigger spid is invalid: %r"
                            % (sp.get("spid"),))
                    elif trig_spid not in shape_ids:
                        err("target_missing", "interactiveSeq trigger targets spid=%d, which does not exist"
                            % trig_spid)
        else:
            warn("timing_structure", "p:seq cTn nodeType is %r; expected mainSeq or interactiveSeq" % (stype,))
        scl = sctn.find(_qn("childTnLst"))
        if scl is None:
            continue
        for ch in scl:
            if not (_ns(ch) == P_NS and _local(ch) == "par"):
                warn("timing_structure", "unexpected <%s> directly under sequence childTnLst" % _local(ch))
        for gp in [g for g in scl if _ns(g) == P_NS and _local(g) == "par"]:
            gctn = gp.find(_qn("cTn"))
            if gctn is None:
                err("group_structure", "group p:par is missing p:cTn")
                continue
            gcond = _path_find(gctn, "stCondLst", "cond")
            gdelay_raw = gcond.get("delay") if gcond is not None else None
            kind, gdelay = "auto", 0
            if gdelay_raw is None:
                err("group_structure", "group cTn id=%s is missing stCondLst/cond delay" % gctn.get("id"))
            elif gdelay_raw == "indefinite":
                kind = "click"
            else:
                try:
                    gdelay = _int_value(gdelay_raw, "delay", 0)
                except ValueError:
                    err("group_delay", "group cTn id=%s delay=%r is not \"indefinite\" or a non-negative integer"
                        % (gctn.get("id"), gdelay_raw))
                    gdelay = 0
            gcl = gctn.find(_qn("childTnLst"))
            if gcl is not None and len(gcl) > 0:
                if not any(_ns(p) == P_NS and _local(p) == "par" for p in gcl):
                    warn("group_structure", "group cTn id=%s childTnLst contains no p:par" % gctn.get("id"))
            gid = xpath_tree.getpath(gp)
            group_meta[gid] = {"key": gid, "index": len(group_order), "kind": kind,
                               "delay_ms": gdelay, "interactive": stype == "interactiveSeq",
                               "trigger_spid": trig_spid, "seq_index": si}
            group_order.append(gid)
            group_entries[gid] = []
    info["groups"] = len(group_order)
    info["auto_groups"] = sum(1 for g in group_order if group_meta[g]["kind"] == "auto")
    info["click_groups"] = sum(1 for g in group_order if group_meta[g]["kind"] == "click")
    if seqs and main_seq_count == 0 and info["interactive_sequences"] == 0:
        err("timing_structure", "p:timing has p:seq but no mainSeq / interactiveSeq")

    # --- 效果节点 ---
    effect_ctns = [c for c in all_ctns if c.get("presetClass") is not None or c.get("presetID") is not None]
    if not effect_ctns:
        err("timing_empty", "p:timing contains no animation effects")
    animations: list = []
    timeline_entries: list = []
    effect_pairs = set()
    for ctn in effect_ctns:
        parent = ctn.getparent()
        if parent is None or _ns(parent) != P_NS or _local(parent) != "par":
            err("effect_structure", "effect cTn id=%s is not a direct child of p:par" % ctn.get("id"))
        gp_key = None
        anc = ctn.getparent()
        while anc is not None:
            if _ns(anc) == P_NS and _local(anc) == "par":
                cand = xpath_tree.getpath(anc)
                if cand in group_meta:
                    gp_key = cand
                    break
            anc = anc.getparent()
        meta = group_meta.get(gp_key) if gp_key is not None else None
        if meta is None:
            err("effect_structure",
                "effect cTn id=%s is not inside a group p:par of a p:seq; it will not play" % ctn.get("id"))
            meta = {"key": None, "index": -1, "kind": "unknown", "delay_ms": 0,
                    "interactive": False, "trigger_spid": None}
        node = ctn.get("nodeType")
        trigger = NODE_TRIGGER.get(node)
        if node is None:
            warn("effect_nodetype", "effect cTn id=%s is missing nodeType" % ctn.get("id"))
        elif trigger is None:
            warn("effect_nodetype", "unexpected effect nodeType=%r on cTn id=%s" % (node, ctn.get("id")))
        cls = ctn.get("presetClass")
        pid = None
        if ctn.get("presetID") is not None:
            try:
                pid = _int_value(ctn.get("presetID"), "presetID", 0)
            except ValueError:
                err("effect_preset", "effect cTn id=%s has invalid presetID=%r"
                    % (ctn.get("id"), ctn.get("presetID")))
        if cls is None:
            err("effect_preset", "effect cTn id=%s is missing presetClass" % ctn.get("id"))
            cls = "?"
        if pid is None and cls != "path":
            err("effect_preset", "effect cTn id=%s is missing a valid presetID" % ctn.get("id"))
            pid = -1
        sub = None
        if ctn.get("presetSubtype") is not None:
            try:
                sub = _int_value(ctn.get("presetSubtype"), "presetSubtype")
            except ValueError:
                warn("effect_preset", "effect cTn id=%s has invalid presetSubtype=%r"
                     % (ctn.get("id"), ctn.get("presetSubtype")))
        effect = "motionPath" if cls == "path" else EFFECT_BY_PRESET.get((cls, pid if pid is not None else -1))
        if effect is None:
            effect = "preset:%s:%s" % (cls, pid)
            warn("unknown_preset", "unknown presetClass=%r presetID=%r on cTn id=%s (PowerPoint may ignore it)"
                 % (cls, pid, ctn.get("id")))
        cond = _path_find(ctn, "stCondLst", "cond")
        delay_raw = cond.get("delay") if cond is not None else None
        delay = 0
        if delay_raw is None:
            err("effect_delay", "effect cTn id=%s is missing stCondLst/cond delay" % ctn.get("id"))
        else:
            try:
                delay = _int_value(delay_raw, "delay", 0)
            except ValueError:
                err("effect_delay", "effect cTn id=%s delay=%r is not a non-negative integer"
                    % (ctn.get("id"), delay_raw))

        child_list = ctn.find(_qn("childTnLst"))
        behaviors = list(child_list) if child_list is not None else []
        if not behaviors:
            err("effect_empty", "effect cTn id=%s has an empty childTnLst (no behaviors)" % ctn.get("id"))
        durations, spids = [], []
        paragraph, char_range = None, None
        for b in behaviors:
            if _ns(b) != P_NS:
                warn("behavior_unknown", "non-presentationml behavior under effect cTn id=%s" % ctn.get("id"))
                continue
            bname = _local(b)
            if bname not in BEHAVIOR_TAGS:
                warn("behavior_unknown", "unsupported behavior <p:%s> under effect cTn id=%s"
                     % (bname, ctn.get("id")))
            bhvr = b.find(_qn("cBhvr"))
            if bhvr is None:
                err("behavior_structure", "behavior <p:%s> under effect cTn id=%s is missing p:cBhvr"
                    % (bname, ctn.get("id")))
                continue
            bctn = bhvr.find(_qn("cTn"))
            if bctn is None:
                err("behavior_structure", "behavior <p:%s> under effect cTn id=%s is missing p:cBhvr/p:cTn"
                    % (bname, ctn.get("id")))
            else:
                d_raw = bctn.get("dur")
                if d_raw is None:
                    err("behavior_duration", "behavior <p:%s> cTn id=%s has no dur attribute"
                        % (bname, bctn.get("id")))
                else:
                    try:
                        d = _int_value(d_raw, "dur", 1)
                        durations.append(d)
                    except ValueError:
                        err("behavior_duration", "behavior <p:%s> cTn id=%s has invalid dur=%r"
                            % (bname, bctn.get("id"), d_raw))
            tgt = _path_find(bhvr, "tgtEl", "spTgt")
            if tgt is None:
                err("behavior_structure",
                    "behavior <p:%s> under effect cTn id=%s is missing p:cBhvr/p:tgtEl/p:spTgt"
                    % (bname, ctn.get("id")))
            for sp in b.iter(_qn("spTgt")):
                sid = _parse_spid(sp.get("spid"))
                if sid is None:
                    err("behavior_target", "behavior <p:%s> has invalid spid=%r" % (bname, sp.get("spid")))
                    continue
                spids.append(sid)
                if sid not in shape_ids:
                    err("target_missing", "behavior <p:%s> targets spid=%d, which does not exist on slide %d"
                        % (bname, sid, idx))
            if paragraph is None and tgt is not None:
                pg = _path_find(tgt, "txEl", "pgRg")
                if pg is not None:
                    try:
                        paragraph = _int_value(pg.get("st"), "paragraph", 0)
                    except ValueError:
                        warn("effect_paragraph", "invalid paragraph range on effect cTn id=%s" % ctn.get("id"))
            if char_range is None and tgt is not None:
                cr = _path_find(tgt, "txEl", "charRg")
                if cr is not None:
                    try:
                        char_range = (_int_value(cr.get("st"), "charRange[0]", 0),
                                      _int_value(cr.get("end"), "charRange[1]", 0))
                    except ValueError:
                        warn("effect_char_range", "invalid char range on effect cTn id=%s" % ctn.get("id"))
        duration = max(durations) if durations else 0
        if behaviors and not spids:
            err("effect_target", "effect cTn id=%s has no target shape (spTgt)" % ctn.get("id"))
        base = meta["delay_ms"] if meta["kind"] == "auto" else 0
        start = base + delay
        end = start + duration
        gidx = meta["index"]
        first_spid = spids[0] if spids else None
        if meta["key"] is not None:
            group_entries[meta["key"]].append((start, node, ctn.get("id")))
        if first_spid is not None:
            gid_raw = ctn.get("grpId")
            if gid_raw is not None:
                for s in set(spids):
                    effect_pairs.add((s, gid_raw))
        entry = {"group": gidx, "kind": meta["kind"], "interactive": meta["interactive"],
                 "triggerShape": meta["trigger_spid"], "spid": first_spid, "effect": effect,
                 "nodeType": node, "trigger": trigger, "startMs": start,
                 "durationMs": duration, "endMs": end}
        timeline_entries.append(entry)

        a: dict[str, Any] = {
            "spid": first_spid,
            "target_name": shape_names.get(first_spid) if first_spid is not None else None,
            "effect": effect,
            "trigger": trigger,
            "nodeType": node,
            "delayMs": delay,
            "durationMs": duration,
            "startMs": start,
            "endMs": end,
            "group": gidx,
            "groupKind": meta["kind"],
            "interactive": meta["interactive"],
            "presetID": pid if (pid is not None and pid >= 0) else None,
            "presetClass": cls,
            "presetSubtype": sub,
        }
        if effect in ("flyIn", "flyOut") and sub is not None:
            d = {v: k for k, v in FLY_SUB.items()}.get(sub)
            if d:
                a["direction"] = d
        elif effect in ("wipe", "wipeOut") and sub is not None:
            d = {v: k for k, v in WIPE_SUB.items()}.get(sub)
            if d:
                a["direction"] = d
        if paragraph is not None:
            a["paragraph"] = paragraph
        if char_range is not None:
            a["charRange"] = list(char_range)
        if meta["interactive"] and meta["trigger_spid"] is not None:
            a["triggerShape"] = meta["trigger_spid"]
        if ctn.get("grpId") is not None:
            try:
                a["grpId"] = int(ctn.get("grpId"))
            except ValueError:
                pass
        rep = ctn.get("repeatCount")
        if rep is not None:
            a["repeatCount"] = rep
            if rep.isdigit():
                a["repeat"] = int(rep) // 1000
        if ctn.get("repeatDelay") is not None:
            try:
                a["repeatDelayMs"] = int(ctn.get("repeatDelay"))
            except ValueError:
                pass
        if ctn.get("autoRev") == "1":
            a["autoRev"] = True
        acc, dec = ctn.get("accelerate"), ctn.get("decelerate")
        if acc is not None:
            try:
                a["accelerate"] = int(acc) // 1000
                a["accelerateRaw"] = int(acc)
            except ValueError:
                pass
        if dec is not None:
            try:
                a["decelerate"] = int(dec) // 1000
                a["decelerateRaw"] = int(dec)
            except ValueError:
                pass
        animations.append(a)

    info["effects"] = len(animations)
    info["animations"] = animations

    # --- 时间线：组内起点单调、nodeType 与组类型一致 ---
    mono = True
    for gid in group_order:
        ents = group_entries[gid]
        meta = group_meta[gid]
        last = -1
        for (start, node, cid) in ents:
            if start < last:
                mono = False
            last = start
        if not ents:
            continue
        first_start, first_node, first_cid = ents[0]
        if meta["kind"] == "click" and first_node != "clickEffect":
            warn("timeline_nodetype",
                 "first effect cTn id=%s of a click group (delay=\"indefinite\") should have "
                 'nodeType="clickEffect", got %r' % (first_cid, first_node))
        if meta["kind"] == "auto" and first_node == "clickEffect":
            warn("timeline_nodetype",
                 "first effect cTn id=%s of an automatic group has nodeType=\"clickEffect\"; "
                 "it may wait for an extra click" % first_cid)
        for (start, node, cid) in ents[1:]:
            if node == "clickEffect":
                warn("timeline_nodetype",
                     'effect cTn id=%s has nodeType="clickEffect" but is not the first effect of its '
                     "group; it may wait for an extra click" % cid)
    if not mono:
        info["monotonic"] = False
        warn("timeline_order", "effect start times are not monotonic inside a group (negative delay?)")
    main_auto = [e for e in timeline_entries if not e["interactive"] and e["kind"] == "auto"]
    main_click = [e for e in timeline_entries if not e["interactive"] and e["kind"] == "click"]
    inter = [e for e in timeline_entries if e["interactive"]]
    info["timeline"] = {
        "effects": len(timeline_entries),
        "groups": len(group_order),
        "auto_groups": info["auto_groups"],
        "click_groups": info["click_groups"],
        "interactive_sequences": info["interactive_sequences"],
        "auto_end_ms": max((e["endMs"] for e in main_auto), default=None),
        "click_end_ms": max((e["endMs"] for e in main_click), default=None),
        "interactive_end_ms": max((e["endMs"] for e in inter), default=None),
        "first_start_ms": min((e["startMs"] for e in timeline_entries), default=None),
        "end_ms": max((e["endMs"] for e in timeline_entries), default=None),
        "monotonic": mono,
        "entries": timeline_entries,
    }

    # --- bldLst ---
    bldlst = timing_el.find(_qn("bldLst"))
    bld_count = 0
    if bldlst is not None:
        for bp in bldlst:
            if _ns(bp) != P_NS or _local(bp) != "bldP":
                # PowerPoint 对图表 / 组合 / SmartArt 等会写 bldGraphic、bldAsOne、bldChart ...（不带头像 spTgt 语义不同），
                # 这些是合法构建信息，只计数不告警；未知标签才提示。
                if _ns(bp) == P_NS and _local(bp) in ("bldGraphic", "bldAsOne", "bldChart", "bldDgm",
                                                       "bldOleChart", "bldSub"):
                    bld_count += 1
                    continue
                if _ns(bp) == P_NS:
                    bld_count += 1
                    warn("build_structure", "unexpected <%s> in p:bldLst (only p:bldP is checked)" % _local(bp))
                continue
            bld_count += 1
            sid = _parse_spid(bp.get("spid"))
            if sid is None or sid not in shape_ids:
                err("build_target_missing", "p:bldP references spid=%r, which does not exist on slide %d"
                    % (bp.get("spid"), idx))
                continue
            gid_raw = bp.get("grpId")
            if gid_raw is not None and effect_pairs:
                want = {g for (s, g) in effect_pairs if s == sid}
                if want and gid_raw not in want:
                    warn("build_group_mismatch",
                         "p:bldP spid=%d grpId=%s does not match any effect group for that shape (%s)"
                         % (sid, gid_raw, ", ".join(sorted(want))))
    elif timeline_entries:
        warn("build_list_missing", "p:timing has animations but no p:bldLst (PowerPoint usually tolerates this)")
    info["bld_count"] = bld_count
    return info


def _collect_morph_names(root) -> tuple:
    """从 slide XML 直接收集 !! 前缀形状名（校验用，无需 python-pptx 对象）。"""
    names, dups = [], []
    sp_tree = _path_find(root, "cSld", "spTree")
    if sp_tree is None:
        return names, dups
    for cnv in sp_tree.iter(_qn("cNvPr")):
        par = cnv.getparent()
        if par is not None and _local(par) == "nvGrpSpPr":
            gp = par.getparent()
            if gp is not None and _local(gp) == "spTree":
                continue
        nm = cnv.get("name") or ""
        if nm.startswith("!!"):
            if nm in names:
                if nm not in dups:
                    dups.append(nm)
            else:
                names.append(nm)
    return names, dups


def _analyze_slide(idx: int, root) -> tuple:
    """分析单页 XML，返回 (info, errors, warnings)。"""
    errors: list = []
    warnings: list = []

    def err(code, msg):
        errors.append({"slide": idx, "code": code, "message": msg})

    def warn(code, msg):
        warnings.append({"slide": idx, "code": code, "message": msg})

    # --- 形状 id / 名称 ---
    shape_ids: set = set()
    shape_names: dict = {}
    sp_tree = _path_find(root, "cSld", "spTree")
    if sp_tree is None:
        err("slide_structure", "p:sld is missing p:cSld/p:spTree")
    else:
        for cnv in sp_tree.iter(_qn("cNvPr")):
            par = cnv.getparent()
            if par is not None and _ns(par) == P_NS and _local(par) == "nvGrpSpPr":
                gp = par.getparent()
                if gp is not None and _ns(gp) == P_NS and _local(gp) == "spTree":
                    continue  # 根组合的 cNvPr
            sid = _parse_spid(cnv.get("id"))
            if sid is None:
                err("shape_id_invalid", "shape cNvPr has invalid id=%r" % (cnv.get("id"),))
                continue
            if sid in shape_ids:
                err("shape_id_duplicate", "duplicate shape id=%d on slide %d" % (sid, idx))
            shape_ids.add(sid)
            shape_names[sid] = cnv.get("name") or ""
    morph_names, morph_dups = _collect_morph_names(root)

    # --- p:sld 子元素顺序与数量 ---
    slots: list = []
    direct: list = []
    alts: list = []
    for ch in root:
        ns, ln = _ns(ch), _local(ch)
        if ns == P_NS and ln in ("cSld", "clrMapOvr", "timing", "extLst"):
            slots.append(ln)
        elif ns == P_NS and ln == "transition":
            slots.append("transition")
            direct.append(ch)
        elif ns == MC_NS and ln == "AlternateContent":
            trs = [d for d in ch.iter(_qn("transition"))]
            if trs:
                slots.append("transition")
                alts.append((ch, trs))
            else:
                slots.append("alternateContent")
                warn("slide_child", "mc:AlternateContent on p:sld does not wrap a p:transition")
        else:
            slots.append("other:" + ln)
            warn("slide_child", "unexpected child <%s> on p:sld" % ln)
    known = [s for s in slots if s in SLIDE_ORDER]
    ranks = [SLIDE_ORDER.index(s) for s in known]
    order_ok = ranks == sorted(ranks)
    if not order_ok:
        err("slide_order",
            "p:sld children are %s; expected order %s (out-of-order transition/timing is silently ignored by PowerPoint)"
            % (slots, " -> ".join(SLIDE_ORDER)))
    if known.count("cSld") != 1:
        err("slide_order", "p:sld must contain exactly one p:cSld, found %d" % known.count("cSld"))
    for nm in ("clrMapOvr", "timing", "extLst"):
        if known.count(nm) > 1:
            err("slide_order", "p:sld contains %d <%s> elements (at most one allowed)"
                % (known.count(nm), nm))

    # --- 切换 ---
    trans_count = len(direct) + len(alts)
    if trans_count > 1:
        err("transition_count", "slide has %d transitions; at most one is allowed" % trans_count)
    parsed = []
    for alt, _trs in alts:
        parsed.append(_parse_alt_transition(alt, idx, err, warn))
    for tr in direct:
        parsed.append(_parse_direct_transition(tr, idx, err, warn))
    transition = parsed[0] if parsed else None
    if transition is not None:
        transition["count"] = trans_count
        transition["position_ok"] = order_ok

    # --- timing ---
    timings = [ch for ch in root if _ns(ch) == P_NS and _local(ch) == "timing"]
    if len(timings) > 1:
        err("timing_count", "slide has %d p:timing elements; at most one is allowed" % len(timings))
    timing_info = None
    if timings:
        timing_info = _analyze_timing(idx, timings[0], shape_ids, shape_names, errors, warnings)

    info = {
        "slide": idx,
        "children": slots,
        "order_ok": order_ok,
        "shape_count": len(shape_ids),
        "transition": transition,
        "transition_count": trans_count,
        "timing": timing_info,
        "animations": timing_info["animations"] if timing_info else [],
        "morph_shapes": morph_names,
        "morph_duplicates": morph_dups,
        "morph_pairing": None,
    }
    return info, errors, warnings


def _slide_parts(pptx_path) -> tuple:
    """返回 (Path, [slide XML bytes...] 按 slideN 数字排序)。"""
    p = Path(pptx_path)
    if not p.is_file():
        raise FileNotFoundError("pptx not found: %s" % (p,))
    try:
        zf = zipfile.ZipFile(str(p), "r")
    except zipfile.BadZipFile as e:
        raise ValueError("not a valid pptx/zip file: %s (%s)" % (p, e))
    with zf:
        names = zf.namelist()
        slide_names = sorted(
            [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)],
            key=lambda x: int(re.search(r"\d+", x).group()))
        datas = [zf.read(n) for n in slide_names]
    return p, datas


def read_animations(pptx_path) -> dict:
    """回读 pptx 中每页的切换与动画（纯 XML 解析，不需要 PowerPoint）。

    返回 {'pptx': path, 'slide_count': n, 'slides': [
        {'slide': 1-based, 'animations': [...], 'transition': effect 名或 None,
         'transition_ms': int|None, 'advance_after_ms': int|None, 'speed': str|None,
         'morph_option': str|None, 'fallback': str|None}, ...]}。
    animations 每条包含：spid、target_name、effect、trigger（onClick/withPrev/afterPrev）、
    nodeType、delayMs（相对组起点的 delay 属性）、durationMs（行为最长 dur）、startMs、endMs、
    group、groupKind（auto/click）、interactive、presetID/presetClass/presetSubtype，
    以及可选 direction/paragraph/charRange/triggerShape/repeatCount/repeat/accelerate/decelerate 等。
    注意：appear / disappear 的 durationMs 在 XML 里实际是 1ms（visibility 行为），其它效果为行为 dur。
    """
    p, datas = _slide_parts(pptx_path)
    if not datas:
        raise ValueError("no slides found in %s" % (p,))
    slides = []
    for idx, data in enumerate(datas, 1):
        try:
            root = etree.fromstring(data)
        except etree.XMLSyntaxError as e:
            slides.append({"slide": idx, "animations": [], "transition": None, "error": str(e)})
            continue
        info, _errs, _warns = _analyze_slide(idx, root)
        tr = info["transition"]
        row = {
            "slide": idx,
            "animations": info["animations"],
            "transition": tr.get("effect") if tr else None,
            "transition_ms": tr.get("duration_ms") if tr else None,
            "advance_after_ms": tr.get("advance_after_ms") if tr else None,
            "speed": tr.get("spd") if tr else None,
            "morph_option": tr.get("option") if tr else None,
            "fallback": tr.get("fallback") if tr else None,
        }
        slides.append(row)
    return {"pptx": str(p), "slide_count": len(slides), "slides": slides}


def _error_category(code: str) -> str:
    if code == "slide_order":
        return "order"
    if code.startswith("morph_"):
        return "morph"
    if code in TRANSITION_ERROR_CODES:
        return "transition"
    if code in ("target_missing", "behavior_target", "build_target_missing",
                "shape_id_duplicate", "shape_id_invalid"):
        return "targets"
    return "timing"


def validate_motion(pptx_path, out_path=None) -> dict:
    """逐页校验 pptx 的切换 / 动画结构；返回结构化报告（不做任何 Office/COM 调用）。

    检查内容：
      * transition：在 p:sld 中的位置（cSld -> clrMapOvr -> transition -> timing -> extLst）、
        数量（<=1）、效果子节点、advTm/advClick、p14:dur；Morph 必须是 mc:AlternateContent，
        Choice Requires="p159" 且含 p159:morph/byObject，Fallback 含 fade；p:sld 顺序/重复节点。
      * timing：tmRoot / mainSeq / interactiveSeq / 分组结构；每个 cTn id 为正整数且唯一；
        不允许空 childTnLst；每个效果 par 有 presetClass/presetID、nodeType、起始 delay、
        非空行为列表；每个行为有 cBhvr/tgtEl/spTgt 与正的 dur；bldLst 引用存在且 grpId 一致。
      * 动画 target：timing 中所有 spTgt（含触发器）必须引用该页存在的形状 id。
      * 时间线：每条动画的起点、时长、终点；组内起点非递减；首效果的 nodeType 与组类型一致。
        报告给出 first_start_ms / end_ms / auto_end_ms / click_end_ms / interactive_end_ms。
      * Morph 配对：带 morph 的页与上一页同名 !! 形状对比：matched / prev_only / curr_only；
        首页 morph、无配对、单边缺失给 warnings；morph 相关页的 !! 重名记 errors。
    参数：pptx_path；out_path 可选（给定时写出 Markdown 报告）。
    返回 dict：{'pptx','ok','slide_count','summary':{'slides','transitions','morphs','animations',
        'errors','warnings','ok'}, 'checks':{'slide_order','transition','timing','targets',
        'morph_structure','morph_pairing'}, 'errors':[{'slide','code','message'}],
        'warnings':[...], 'slides':[info...], 'report': Markdown 文本}。
      errors 为空即 ok=True；warnings 不影响 ok。结构通过不等于真实放映效果，Morph 的视觉连续性
      仍需在 PowerPoint / WPS 中放映截帧确认；Morph 与入场动画互斥（同一 !! 形状勿加入场）。
    """
    p, datas = _slide_parts(pptx_path)
    if not datas:
        raise ValueError("no slides found in %s" % (p,))
    infos: list = []
    errors: list = []
    warnings: list = []
    for idx, data in enumerate(datas, 1):
        try:
            root = etree.fromstring(data)
        except etree.XMLSyntaxError as e:
            errors.append({"slide": idx, "code": "slide_xml_invalid",
                           "message": "slide %d XML is not well-formed: %s" % (idx, e)})
            infos.append({"slide": idx, "children": [], "order_ok": False, "shape_count": 0,
                          "transition": None, "transition_count": 0, "timing": None,
                          "animations": [], "morph_shapes": [], "morph_duplicates": [],
                          "morph_pairing": None})
            continue
        try:
            info, errs, warns = _analyze_slide(idx, root)
        except Exception as e:  # 校验器对畸形结构必须容错并报告，而不是崩溃
            errors.append({"slide": idx, "code": "slide_analysis_failed",
                           "message": "slide %d could not be analysed: %s: %s" % (idx, type(e).__name__, e)})
            infos.append({"slide": idx, "children": [], "order_ok": False, "shape_count": 0,
                          "transition": None, "transition_count": 0, "timing": None,
                          "animations": [], "morph_shapes": [], "morph_duplicates": [],
                          "morph_pairing": None})
            continue
        infos.append(info)
        errors.extend(errs)
        warnings.extend(warns)

    # --- Morph 配对（相邻页同名 !! 形状）---
    for i, info in enumerate(infos):
        tr = info.get("transition")
        if not tr or tr.get("effect") != "morph":
            continue
        si = info["slide"]
        if i == 0:
            info["morph_pairing"] = {"prev": None, "matched": [], "prev_only": [], "curr_only": [],
                                     "status": "first_slide"}
            warnings.append({"slide": si, "code": "morph_no_previous",
                             "message": "Morph on the first slide has no previous slide to morph from"})
            continue
        prev = infos[i - 1].get("morph_shapes") or []
        curr = info.get("morph_shapes") or []
        ps, cs = set(prev), set(curr)
        matched = sorted(ps & cs)
        prev_only = sorted(ps - cs)
        curr_only = sorted(cs - ps)
        if matched and not prev_only and not curr_only:
            status = "paired"
        elif matched:
            status = "partial"
        elif not ps and not cs:
            status = "no_marker_shapes"
        else:
            status = "unpaired"
        info["morph_pairing"] = {"prev": infos[i - 1]["slide"], "matched": matched,
                                 "prev_only": prev_only, "curr_only": curr_only, "status": status}
        if not matched:
            warnings.append({"slide": si, "code": "morph_no_pair",
                             "message": "Morph from slide %d to slide %d has no matching !!-prefixed shape "
                                        "names (prev: %s; curr: %s); it will behave like a cross-fade"
                                        % (infos[i - 1]["slide"], si,
                                           ", ".join(prev) or "none", ", ".join(curr) or "none")})
        if prev_only:
            warnings.append({"slide": si, "code": "morph_prev_only",
                             "message": "!! shapes on previous slide %d have no same-named counterpart on "
                                        "slide %d: %s" % (infos[i - 1]["slide"], si, ", ".join(prev_only))})
        if curr_only:
            warnings.append({"slide": si, "code": "morph_curr_only",
                             "message": "!! shapes on slide %d have no same-named counterpart on previous "
                                        "slide %d: %s" % (si, infos[i - 1]["slide"], ", ".join(curr_only))})

    # --- !! 重名（只对参与 Morph 配对的页构成错误）---
    for i, info in enumerate(infos):
        here = bool(info.get("transition") and info["transition"].get("effect") == "morph")
        nxt = i + 1 < len(infos) and bool(infos[i + 1].get("transition")
                                          and infos[i + 1]["transition"].get("effect") == "morph")
        if (here or nxt) and info.get("morph_duplicates"):
            errors.append({"slide": info["slide"], "code": "morph_duplicate_name",
                           "message": "duplicate !! shape names on a Morph-paired slide: %s "
                                      "(pairing is ambiguous)" % ", ".join(info["morph_duplicates"])})

    n_trans = sum(1 for i in infos if i.get("transition"))
    n_morph = sum(1 for i in infos if i.get("transition") and i["transition"].get("effect") == "morph")
    n_anim = sum(len(i.get("animations") or []) for i in infos)
    err_codes = [e["code"] for e in errors]
    warn_codes = [w["code"] for w in warnings]
    checks = {
        "slide_order": "slide_order" not in err_codes,
        "transition": not any(_error_category(c) in ("order", "transition", "morph") for c in err_codes),
        "timing": not any(_error_category(c) == "timing" for c in err_codes),
        "targets": not any(_error_category(c) == "targets" for c in err_codes),
        "morph_structure": not any(_error_category(c) == "morph" for c in err_codes),
        "morph_pairing": not any(c in ("morph_no_pair", "morph_prev_only", "morph_curr_only",
                                       "morph_no_previous") for c in warn_codes),
    }
    ok = not errors
    summary = {"slides": len(infos), "transitions": n_trans, "morphs": n_morph,
               "animations": n_anim, "errors": len(errors), "warnings": len(warnings), "ok": ok}
    report = {"pptx": str(p), "ok": ok, "slide_count": len(infos), "summary": summary,
              "checks": checks, "errors": errors, "warnings": warnings, "slides": infos}
    report["report"] = format_motion_report(report)
    if out_path is not None:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(report["report"], encoding="utf-8")
    return report


def format_motion_report(report: dict) -> str:
    """把 validate_motion 的报告格式化为中文 Markdown（QA 报告 / 人读摘要）。"""
    s = report.get("summary") or {}
    lines = [
        "# PPT Motion 结构校验报告", "",
        "- 文件: %s" % report.get("pptx", ""),
        "- 结论: **%s**" % ("通过（结构层）" if report.get("ok") else "存在问题"),
        "- 页数: %s ｜ 切换: %s ｜ Morph: %s ｜ 动画: %s ｜ 错误: %s ｜ 警告: %s" % (
            s.get("slides", report.get("slide_count", 0)), s.get("transitions", 0), s.get("morphs", 0),
            s.get("animations", 0), s.get("errors", len(report.get("errors") or [])),
            s.get("warnings", len(report.get("warnings") or []))),
        "",
    ]
    checks = report.get("checks") or {}
    if checks:
        names = {
            "slide_order": "p:sld 子元素顺序 / 数量（cSld→clrMapOvr→transition→timing→extLst）",
            "transition": "切换结构（Morph AlternateContent / 回退 / p14:dur / advTm）",
            "timing": "timing 结构与 cTn id 唯一性 / bldLst",
            "targets": "动画目标 spid 存在性",
            "morph_structure": "Morph 结构",
            "morph_pairing": "相邻页 !! 形状配对",
        }
        lines += ["## 检查项", "", "| 检查 | 结果 |", "| --- | --- |"]
        for k in ("slide_order", "transition", "timing", "targets", "morph_structure", "morph_pairing"):
            if k in checks:
                lines.append("| %s | %s |" % (names.get(k, k), "PASS" if checks[k] else "FAIL"))
        lines.append("")

    lines += ["## 逐页概览", "",
              "| 页 | 切换 | 时长 | 自动换片 | 顺序 | 动画 | 自动/点击组 | 起点→终点(ms) | Morph 配对 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for info in report.get("slides", []):
        tr = info.get("transition")
        tim = info.get("timing") or {}
        tl = tim.get("timeline") or {}
        if not tr:
            teff = "—"
        elif tr.get("effect") == "morph":
            teff = "morph (%s)" % (tr.get("option") or "byObject")
        else:
            teff = str(tr.get("effect") or "—")
        tdur = tr.get("duration_ms") if tr else None
        adv = tr.get("advance_after_ms") if tr else None
        span = ("%s→%s" % (tl.get("first_start_ms"), tl.get("end_ms"))) if tl.get("effects") else "—"
        mp = info.get("morph_pairing")
        mp_txt = "—"
        if mp:
            if mp.get("status") == "first_slide":
                mp_txt = "首页（无上一页）"
            else:
                mp_txt = "配对 %d / 仅前页 %d / 仅本页 %d" % (
                    len(mp.get("matched", [])), len(mp.get("prev_only", [])), len(mp.get("curr_only", [])))
        lines.append("| %s | %s | %s | %s | %s | %s | %s/%s | %s | %s |" % (
            info.get("slide"),
            teff,
            ("%dms" % tdur) if tdur is not None else "—",
            ("%dms" % adv) if adv is not None else "—",
            "OK" if info.get("order_ok") else "FAIL",
            len(info.get("animations") or []),
            tl.get("auto_groups", 0), tl.get("click_groups", 0), span, mp_txt))
    lines.append("")

    detail: list = []
    for info in report.get("slides", []):
        anims = info.get("animations") or []
        if not anims:
            continue
        detail += ["### 第 %s 页" % info.get("slide"), "",
                   "| 目标 | 效果 | 触发 | 起点 ms | 时长 ms | 终点 ms | 组 |",
                   "| --- | --- | --- | --- | --- | --- | --- |"]
        for a in anims:
            if a.get("spid") is not None:
                tgt = "%s (spid=%s)" % (a.get("target_name") or "?", a.get("spid"))
            else:
                tgt = "?"
            grp = "interactive" if a.get("interactive") else a.get("groupKind")
            detail.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                tgt, a.get("effect"), a.get("trigger") or a.get("nodeType") or "—",
                a.get("startMs"), a.get("durationMs"), a.get("endMs"), grp))
        detail.append("")
    if detail:
        lines += ["## 动画时间线", ""] + detail

    if report.get("errors"):
        lines += ["## 错误", ""]
        for e in report["errors"]:
            lines.append("- **[p%s · %s]** %s" % (e.get("slide"), e.get("code"), e.get("message")))
        lines.append("")
    if report.get("warnings"):
        lines += ["## 警告", ""]
        for w in report["warnings"]:
            lines.append("- (p%s · %s) %s" % (w.get("slide"), w.get("code"), w.get("message")))
        lines.append("")

    morph_pairs = [(i.get("slide"), i.get("morph_pairing")) for i in report.get("slides", [])
                   if i.get("morph_pairing")]
    if morph_pairs:
        lines += ["## Morph 配对", ""]
        for sl, mp in morph_pairs:
            if mp.get("status") == "first_slide":
                lines.append("- 第 %s 页: 首页 Morph 没有上一页可配对。" % sl)
            else:
                lines.append("- 第 %s 页 ← 第 %s 页: 配对 %s；仅前页 %s；仅本页 %s。" % (
                    sl, mp.get("prev"),
                    ", ".join(mp.get("matched", [])) or "无",
                    ", ".join(mp.get("prev_only", [])) or "无",
                    ", ".join(mp.get("curr_only", [])) or "无"))
        lines.append("")

    lines += ["> 说明: 本报告仅验证 OOXML 结构 / 目标 / 时间线 / Morph 配对等数据层，不等于 PowerPoint / WPS "
              "实际放映效果。Morph 与入场动画互斥：同一 !! 形状不要再加入场动画；跨页连续性请在 "
              "PowerPoint / WPS 中放映截帧确认。", ""]
    return "\n".join(lines)

# -*- coding: utf-8 -*-
"""guncat_office.docx_preview — docx.py 的 Pillow 渲染伙伴（纯 Pillow + 标准库）。

职责（不依赖 numpy / matplotlib / LibreOffice / Word / COM）：
* 行内轻量标记解析（**粗体** *斜体* ==强调== 反引号代码 [链接](url)），Word 写入器与预览共用；
* FontBook：主题字体 -> 实际字体文件 + 仿粗体回退；CJK 避头尾折行；
* 主题推导样式（callout / quote / stats / table / timeline / code / 字号自适应），写入器与预览共用同一套颜色；
* 高 DPI 图表 PNG 绘制（bar / hbar / line / area / donut / pie），与主题一致；
* 封面构图：布局 + 背景艺术 + 可选照片（满版 / 半版 / 嵌入）；
* 近似 Word 自动分页（A4/Letter，页眉页脚、标题、正文、表格跨页重复表头、callout、图片/图表、统计卡），
  输出每页 PNG 与 contact sheet。预览是近似排版，不是 Word 真实渲染结果。
"""
from __future__ import annotations

import math
import os
import random
import re
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

try:
    from . import core
except ImportError:  # pragma: no cover - 允许以顶层模块导入
    import core

# 150 dpi 预览：A4 = 1240 x 1754 px；1 pt = 150/72 px；1 cm = 150/2.54 px
PX_PER_CM = 150.0 / 2.54
PX_PER_PT = 150.0 / 72.0
LINE_FACTOR = 1.3           # Word 行距近似：单倍行高 ≈ 1.3 x 字号（预览与写入器都用精确行高）
A4_CM = (21.0, 29.7)
LETTER_CM = (21.59, 27.94)
BT = chr(96)

_CN_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f\u2014\u2018\u2019\u201c\u201d\u2026\u00b7]")
CLOSING = "，。、；：！？）》」』】…—,.;:!?)]}%”’·"
OPENING = "（《「『【([{“‘"


# ---------------------------------------------------------------------------
# 基础换算
# ---------------------------------------------------------------------------
def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def px_cm(v):
    return float(v) * PX_PER_CM


def px_pt(v):
    return float(v) * PX_PER_PT


def cm_px(v):
    return float(v) / PX_PER_CM


def pt_px(v):
    return float(v) / PX_PER_PT


def line_height_pt(size_pt, spacing=1.5):
    return float(size_pt) * LINE_FACTOR * float(spacing)


def norm_line_spacing(value, default=1.55):
    """行距倍率安全收敛：空值/非法值回退默认，非有限值回退默认，下限 1.0。"""
    if value is None or value == "":
        value = default
    v = float(value)
    if not math.isfinite(v):
        return float(max(1.0, default))
    return max(1.0, v)


def norm_nonneg(value, default=0.0):
    """非负排版量（pt / 字符数）安全收敛：空值/非法值回退默认，非有限值回退默认，下限 0。"""
    if value is None or value == "":
        value = default
    v = float(value)
    if not math.isfinite(v):
        return float(max(0.0, default))
    return max(0.0, v)


def line_height_px(size_px, spacing=1.5):
    return float(size_px) * LINE_FACTOR * float(spacing)


def rgb_tuple(c):
    return core.hex_to_rgb(c)


def hexc(c):
    return core.normalize_color(c)


def hx(c):
    """Pillow 需要 #RRGGBB；主题色是裸 HEX。"""
    if c is None:
        return None
    if isinstance(c, (tuple, list)):
        return tuple(c)
    return "#" + core.normalize_color(c)


# 这些符号在拉丁字体（Georgia 等）里常缺字，强制走 CJK 字体渲染（HarmonyOS / STSong 均覆盖）
_SYMBOLS = set("→←↑↓■□▲▼◆◇●○★☆√▍｜•")


def _is_cjk(ch):
    return bool(_CN_RE.match(ch)) or ch in _SYMBOLS


def is_dark_theme(theme):
    return core.luminance(theme.c("bg")) < 0.45


def page_background(theme):
    return theme.c("bg")


# ---------------------------------------------------------------------------
# 行内标记
# ---------------------------------------------------------------------------
_INLINE_RE = re.compile(
    r"(\*\*[^*\n]+?\*\*|==[^=\n]+?==|\*[^*\n]+?\*|" + BT + r"[^" + BT + r"\n]+?" + BT + r"|\[[^\]\n]+\]\([^)\s]+\))"
)


def parse_inline(text):
    """把轻量标记解析为 span 列表：{text,bold,italic,emphasis,code,link,url}。"""
    text = "" if text is None else str(text)
    spans = []
    pos = 0

    def add(t, **kw):
        if not t:
            return
        d = {"text": t, "bold": False, "italic": False, "emphasis": False, "code": False, "link": False, "url": ""}
        d.update(kw)
        spans.append(d)

    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            add(text[pos:m.start()])
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            add(tok[2:-2], bold=True)
        elif tok.startswith("==") and tok.endswith("==") and len(tok) > 4:
            add(tok[2:-2], emphasis=True)
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            add(tok[1:-1], italic=True)
        elif tok.startswith(BT) and tok.endswith(BT) and len(tok) > 2:
            add(tok[1:-1], code=True)
        elif tok.startswith("[") and "](" in tok and tok.endswith(")"):
            inner, url = tok[1:-1].split("](", 1)
            add(inner, link=True, url=url)
        else:
            add(tok)
        pos = m.end()
    if pos < len(text):
        add(text[pos:])
    return spans


def plain_text(text):
    """去掉行内标记后的纯文本（目录、QA、回读比对用）。"""
    return "".join(sp["text"] for sp in parse_inline(text))


# ---------------------------------------------------------------------------
# 字体簿：主题字体 -> 字体文件；仿粗体回退
# ---------------------------------------------------------------------------
_SERIF_HINTS = ("serif", "song", "simsun", "simsun", "ming", "georgia", "times", "cambria", "garamond", "palatino")

_LATIN_REG = {
    "georgia": ["georgia.ttf", "Georgia.ttf", "georgia.ttc"],
    "arial": ["arial.ttf", "Arial.ttf", "Arial Unicode.ttf"],
    "helvetica": ["helvetica.ttf", "Helvetica.ttf", "arial.ttf", "Arial.ttf"],
    "times new roman": ["times.ttf", "Times New Roman.ttf", "times.ttc"],
    "consolas": ["consola.ttf", "Consolas.ttf"],
    "courier new": ["cour.ttf", "Courier New.ttf", "consola.ttf"],
}
_LATIN_BOLD = {
    "georgia": ["georgiab.ttf", "Georgia Bold.ttf"],
    "arial": ["arialbd.ttf", "Arial Bold.ttf"],
    "helvetica": ["helvetica-bold.ttf", "arialbd.ttf", "Arial Bold.ttf"],
    "times new roman": ["timesbd.ttf", "Times New Roman Bold.ttf"],
    "consolas": ["consolab.ttf", "Consolas Bold.ttf"],
    "courier new": ["courbd.ttf", "Courier New Bold.ttf", "consolab.ttf"],
}
_FAKE_BOLD_PATH_NAMES = {"simsun.ttc", "simsun.ttf", "simsunb.ttf", "stson.ttf"}

_FB_CACHE = {}


class FontBook:
    """按主题解析预览字体。CJK 字体与拉丁字体分离，贴近 Word 的 eastAsia / ascii 行为。"""

    def __init__(self, theme):
        self.theme = theme
        self.families = {
            "display": theme.f("display"),
            "body": theme.f("body"),
            "mono": theme.f("mono") or "Consolas",
            "latin_display": theme.f("latin_display") or "Georgia",
            "latin_body": theme.f("latin_body") or "Arial",
        }
        self._paths = {}
        self._fonts = {}
        self.warnings = []

    # -- 路径解析 ---------------------------------------------------------
    def _find_in_font_dirs(self, names):
        try:
            dirs = core._font_dirs()  # noqa: SLF001 - 复用共享的字体目录发现
        except Exception:
            dirs = []
        for d in dirs:
            for name in names:
                try:
                    p = Path(d) / name
                    if p.is_file():
                        return str(p)
                except Exception:
                    continue
        return None

    def _cjk(self, role, bold):
        key = ("cjk", role, bold)
        if key in self._paths:
            return self._paths[key]
        family = self.families.get(role, self.families["body"])
        try:
            reg = core.resolve_font(family, False)
            reg = str(reg) if reg else None
        except Exception:
            reg = None
        if not bold:
            self._paths[key] = (reg, False)
            return self._paths[key]
        try:
            bp = core.resolve_font(family, True)
            bp = str(bp) if bp else None
        except Exception:
            bp = None
        if not bp:
            self._paths[key] = (reg, reg is not None)
        elif reg and os.path.normcase(os.path.abspath(bp)) == os.path.normcase(os.path.abspath(reg)):
            self._paths[key] = (reg, True)
        elif Path(bp).name.lower() in _FAKE_BOLD_PATH_NAMES:
            self._paths[key] = (reg or bp, True)
        else:
            self._paths[key] = (bp, False)
        return self._paths[key]

    def _latin(self, role, bold):
        key = ("latin", role, bold)
        if key in self._paths:
            return self._paths[key]
        family = self.families.get(role, self.families["latin_body"])
        key_l = family.strip().lower()
        if bold:
            p = self._find_in_font_dirs(_LATIN_BOLD.get(key_l, []) + [key_l.replace(" ", "") + "bd.ttf", key_l.replace(" ", "") + "-bold.ttf"])
            if p:
                self._paths[key] = (p, False)
                return self._paths[key]
        p = self._find_in_font_dirs(_LATIN_REG.get(key_l, [key_l.replace(" ", "") + ".ttf", family + ".ttf"]))
        if p:
            self._paths[key] = (p, bool(bold))
            return self._paths[key]
        try:
            reg = core.resolve_font(family, False)
            reg = str(reg) if reg else None
        except Exception:
            reg = None
        self._paths[key] = (reg, bool(bold) and reg is not None)
        return self._paths[key]

    # -- 字体对象 ---------------------------------------------------------
    def resolve(self, role, bold=False, italic=False, cjk=True):
        """返回 (字体文件路径 or None, 是否需要仿粗体)。"""
        if role in ("latin_display", "latin_body"):
            cjk = False
        if cjk:
            if role == "mono":
                return self._cjk("body", bold)
            return self._cjk(role if role in ("display", "body") else "body", bold)
        lrole = {"display": "latin_display", "body": "latin_body", "mono": "mono"}.get(role, role)
        return self._latin(lrole, bold)

    def _pil(self, path, size_px):
        from PIL import ImageFont
        size = max(1, int(round(size_px)))
        key = (path or "default", size)
        if key in self._fonts:
            return self._fonts[key]
        font = None
        if path:
            try:
                font = ImageFont.truetype(str(path), size)
            except Exception:
                font = None
        if font is None:
            try:
                font = ImageFont.load_default()
            except Exception:
                font = None
            if path and self.warnings is not None and len(self.warnings) < 6:
                self.warnings.append("预览字体加载失败，回退默认字体：" + str(path))
        self._fonts[key] = font
        return font

    def font_for(self, role, size_px, bold=False, italic=False, cjk=True):
        """返回 (PIL 字体对象, 仿粗体描边像素)。"""
        path, fake = self.resolve(role, bold, italic, cjk)
        return self._pil(path, size_px), fake

    @staticmethod
    def fake_stroke(fake, size_px):
        if not fake:
            return 0
        return max(1, int(round(float(size_px) * 0.027)))

    # -- 度量 -------------------------------------------------------------
    def split_runs(self, text, role):
        """按脚本把文本切成 [(子串, 是否 CJK 字体)]。"""
        if role in ("latin_display", "latin_body"):
            return [(text, False)] if text else []
        out = []
        cur = ""
        cur_cjk = None
        for ch in text:
            c = _is_cjk(ch)
            if cur and c != cur_cjk:
                out.append((cur, cur_cjk))
                cur = ""
            cur += ch
            cur_cjk = c
        if cur:
            out.append((cur, cur_cjk))
        return out

    def measure(self, text, role, size_px, bold=False, italic=False, tracking=0.0):
        if not text:
            return 0.0
        total = 0.0
        for sub, cjk in self.split_runs(text, role):
            font, _ = self.font_for(role, size_px, bold, italic, cjk)
            try:
                total += font.getlength(sub)
            except Exception:
                total += len(sub) * size_px * 0.55
        if tracking:
            total += tracking * len(text)
        return total


def get_fontbook(theme):
    key = getattr(theme, "name", "custom") + "|" + str(sorted(getattr(theme, "fonts", {}).items()))
    if key not in _FB_CACHE:
        _FB_CACHE[key] = FontBook(theme)
    return _FB_CACHE[key]


# ---------------------------------------------------------------------------
# 富文本折行（CJK 避头尾）
# ---------------------------------------------------------------------------
def _tokenize_part(part):
    """把一段文字切成 (kind, text)：space / cjk / word。"""
    out = []
    buf = ""
    i = 0
    n = len(part)
    while i < n:
        ch = part[i]
        if ch == " " or ch == "\u3000" or ch == "\t":
            if buf:
                out.append(("word", buf))
                buf = ""
            j = i
            while j < n and part[j] in (" ", "\u3000", "\t"):
                j += 1
            out.append(("space", " "))
            i = j
        elif _is_cjk(ch):
            if buf:
                out.append(("word", buf))
                buf = ""
            out.append(("cjk", ch))
            i += 1
        else:
            buf += ch
            i += 1
    if buf:
        out.append(("word", buf))
    return out


def wrap_rich(fb, spans, max_w, role="body", size_px=22.9, color="#111111", bold=False, italic=False,
              accent="#C94B2E", link_color="#245B5E", code_color="#245B5E", code_bg="#EAE2D4",
              first_indent=0.0, tracking=0.0):
    """把 span 列表折成行。返回 [{'segs': [...], 'indent': px, 'width': px}]。"""
    if isinstance(spans, str):
        spans = parse_inline(spans)
    max_w = max(4.0, float(max_w))
    tokens = []
    style_keys = ("role", "size", "color", "bold", "italic", "highlight", "underline", "strike", "tracking")

    for sp in spans:
        txt = sp.get("text", "")
        if not txt:
            continue
        is_code = bool(sp.get("code"))
        is_link = bool(sp.get("link"))
        is_em = bool(sp.get("emphasis"))
        st = {
            "role": "mono" if is_code else role,
            "size": size_px * 0.90 if is_code else size_px,
            "color": code_color if is_code else (link_color if is_link else (accent if is_em else color)),
            "bold": bool(bold or sp.get("bold") or is_em),
            "italic": bool(italic or sp.get("italic")),
            "highlight": code_bg if is_code else None,
            "underline": is_link,
            "strike": False,
            "tracking": 0.0 if is_code else float(tracking),
        }
        parts = txt.split("\n")
        for pi, part in enumerate(parts):
            if pi > 0:
                tokens.append({"type": "newline"})
            if part == "":
                continue
            for kind, t in _tokenize_part(part):
                item = {"type": kind, "t": t, "style": st}
                item["w"] = fb.measure(t, st["role"], st["size"], st["bold"], st["italic"], st["tracking"])
                tokens.append(item)

    lines = []
    cur = []
    cur_w = 0.0
    first = True
    cur_max = max_w - first_indent

    def flush():
        nonlocal cur, cur_w, first, cur_max
        while cur and cur[-1]["type"] == "space":
            cur_w -= cur[-1]["w"]
            cur.pop()
        indent = first_indent if first else 0.0
        lines.append({"tokens": cur, "indent": indent})
        first = False
        cur = []
        cur_w = 0.0
        cur_max = max_w

    for tok in tokens:
        ttype = tok["type"]
        if ttype == "newline":
            flush()
            continue
        if ttype == "space":
            if not cur:
                continue
            cur.append(tok)
            cur_w += tok["w"]
            continue
        tw = tok["w"]
        if cur and cur_w + tw > cur_max + 0.35:
            # 避头：闭合标点允许悬挂在行尾
            if ttype == "cjk" and tok["t"] in CLOSING and cur_w <= cur_max + 0.35:
                cur.append(tok)
                cur_w += tw
                continue
            # 避尾：行尾的开括号移到下一行
            carry = []
            while cur and cur[-1]["type"] == "cjk" and cur[-1]["t"] in OPENING:
                carry.insert(0, cur.pop())
                cur_w -= carry[0]["w"]
            if cur:
                flush()
                cur = carry
                cur_w = sum(c["w"] for c in carry)
            if not cur and ttype == "space":
                continue
            cur.append(tok)
            cur_w += tw
        else:
            cur.append(tok)
            cur_w += tw
    flush()

    out = []
    for ln in lines:
        segs = []
        width = 0.0
        for tok in ln["tokens"]:
            width += tok["w"]
            st = tok["style"]
            if segs:
                last = segs[-1]
                if all(last.get(k) == st.get(k) for k in style_keys) and last.get("role") == st["role"]:
                    last["t"] += tok["t"]
                    continue
            seg = {"t": tok["t"]}
            seg.update(st)
            segs.append(seg)
        if not segs:
            base = {"t": "", "role": role, "size": size_px, "color": color, "bold": bool(bold), "italic": bool(italic),
                    "highlight": None, "underline": False, "strike": False, "tracking": 0.0}
            segs.append(base)
        out.append({"segs": segs, "indent": ln["indent"], "width": width})
    if not out:
        out.append({"segs": [{"t": "", "role": role, "size": size_px, "color": color, "bold": bool(bold), "italic": bool(italic),
                              "highlight": None, "underline": False, "strike": False, "tracking": 0.0}], "indent": 0.0, "width": 0.0})
    return out


def fit_font_size(theme, text, max_width_pt, role="display", bold=True, start=27.0, minimum=12.0):
    """二分/步进寻找能放进 max_width_pt 的最大字号（pt）。写入器与预览共用。"""
    fb = get_fontbook(theme)
    size = float(start)
    while size > minimum:
        wpt = fb.measure(text, role, size * PX_PER_PT, bold, False, 0.0) / PX_PER_PT
        if wpt <= max_width_pt:
            return round(size * 2) / 2.0
        size -= 0.5
    return round(float(minimum) * 2) / 2.0


# ---------------------------------------------------------------------------
# 主题推导样式（写入器与预览共用）
# ---------------------------------------------------------------------------
TONE_ALIASES = {
    "accent": "accent", "primary": "accent", "brand": "accent",
    "info": "accent2", "blue": "accent2", "teal": "accent2",
    "warn": "warning", "warning": "warning", "amber": "warning",
    "success": "positive", "positive": "positive", "done": "positive",
    "danger": "negative", "negative": "negative", "error": "negative",
    "gold": "accent3", "accent3": "accent3", "accent2": "accent2",
}

CALLOUT_ICONS = {
    "info": "i", "note": "i", "tip": "★", "idea": "★", "star": "★",
    "warn": "!", "warning": "!", "caution": "!", "alert": "!",
    "check": "√", "done": "√", "success": "√", "ok": "√",
    "bolt": "▲", "flag": "▲", "accent": "■", "dot": "■", "mark": "■",
}


def _on(bg, color):
    """用 ink 作前景时在给定背景上可读性不足的兜底。"""
    return color


def resolve_tone(theme, tone):
    if tone is None:
        return theme.c("accent")
    key = str(tone).strip().lower()
    if key in TONE_ALIASES:
        return theme.c(TONE_ALIASES[key])
    if key in theme.palette:
        return theme.c(key)
    try:
        return core.normalize_color(tone)
    except Exception:
        return theme.c("accent")


def callout_style(theme, tone="accent"):
    """callout 配色：tint 背景、左侧强调条、标题色（保证对比度）。"""
    dark = is_dark_theme(theme)
    tcol = resolve_tone(theme, tone)
    bg = theme.c("bg")
    surface = theme.c("surface")
    tint = core.mix(bg, tcol, 0.16 if dark else 0.075)
    if not dark:
        tint = core.mix(surface, tcol, 0.085)
    title = tcol
    if core.contrast_ratio(title, tint) < 4.2:
        title = core.lighten(tcol, 0.28) if dark else core.darken(tcol, 0.32)
        if core.contrast_ratio(title, tint) < 4.2 and not dark:
            title = core.darken(tcol, 0.5)
    body = theme.c("ink")
    return {"tone": tcol, "title": title, "bg": tint, "body": body, "bar": tcol}


def quote_style(theme):
    dark = is_dark_theme(theme)
    accent = theme.c("accent")
    bg = core.mix(theme.c("bg"), accent, 0.14 if dark else 0.06)
    if not dark:
        bg = core.mix(theme.c("surface"), accent, 0.075)
    return {"bg": bg, "bar": accent, "text": theme.c("ink"), "mark": accent, "author": theme.c("accent2") if core.contrast_ratio(theme.c("accent2"), bg) >= 3.6 and not dark else (theme.c("muted") if dark else accent)}


def code_style(theme):
    dark = is_dark_theme(theme)
    if dark:
        bg = core.mix(theme.c("bg"), theme.c("ink"), 0.075)
        fg = core.mix(theme.c("ink"), theme.c("bg"), 0.06)
        muted = theme.c("muted")
        lang = theme.c("accent3")
    else:
        bg = core.mix(theme.c("dark"), theme.c("ink"), 0.04)
        fg = core.mix(theme.c("light"), "FFFFFF", 0.1)
        muted = core.mix(fg, bg, 0.42)
        lang = core.mix(theme.c("accent3"), "FFFFFF", 0.25)
    return {"bg": bg, "fg": fg, "muted": muted, "lang": lang}


def stats_style(theme, accent=None):
    dark = is_dark_theme(theme)
    bg = theme.c("bg")
    card = core.mix(bg, theme.c("surface"), 0.72) if not dark else core.mix(bg, theme.c("surface"), 0.9)
    outline = core.mix(card, theme.c("line"), 0.72)
    accents = [resolve_tone(theme, accent)] if accent else []
    if not accents:
        accents = [theme.c("accent"), theme.c("accent2"), theme.c("accent3"), theme.c("positive"), theme.c("accent")]
    return {
        "card": card, "outline": outline, "accents": accents,
        "value": theme.c("ink"), "label": theme.c("muted"),
        "hint": theme.c("faint"), "pos": theme.c("positive"), "neg": theme.c("negative"),
        "delta": theme.c("muted"),
    }


def table_style(theme, variant="grid", header_fill=None, header_color=None, zebra=False,
                accent=None, border_color=None, row_fill=None, alt_fill=None, text_color=None):
    dark = is_dark_theme(theme)
    bg = theme.c("bg")
    surface = theme.c("surface")
    line = theme.c("line")
    ink = theme.c("ink")
    accent_col = resolve_tone(theme, accent) if accent else theme.c("accent")
    accent_given = accent is not None and str(accent) != ""
    variant = (variant or "grid").lower()
    if variant in ("three-line", "threeline", "three_line", "academic"):
        variant = "three-line"
    elif variant in ("striped", "zebra"):
        variant = "striped"
        zebra = True
    elif variant in ("lines", "bordered", "full"):
        variant = "lines"
    elif variant in ("minimal", "clean", "plain"):
        variant = "minimal"
    else:
        variant = "grid"
    st = {
        "variant": variant,
        "header_bg": None, "header_fg": ink,
        "row_bg": None, "alt_bg": None,
        "line": line, "outer": line, "header_bottom": None,
        "top": None, "bottom": None, "inside_h": None, "inside_v": None,
        "first_col_bold": False, "text": ink,
    }
    if variant == "three-line":
        accent_rule = accent_col if accent_given else ink
        st.update({"header_fg": ink, "top": accent_rule, "bottom": accent_rule, "header_bottom": accent_rule,
                   "inside_h": None, "inside_v": None, "line": core.mix(bg, ink, 0.2)})
    elif variant == "lines":
        st.update({"header_bg": core.mix(bg, ink, 0.07 if not dark else 0.12), "header_fg": ink,
                   "line": core.mix(bg, line, 0.85), "outer": core.mix(bg, line, 0.95),
                   "inside_h": core.mix(bg, line, 0.9), "inside_v": core.mix(bg, line, 0.9),
                   "top": core.mix(bg, line, 0.95), "bottom": core.mix(bg, line, 0.95)})
        if zebra:
            st["alt_bg"] = core.mix(bg, ink, 0.035 if not dark else 0.06)
    elif variant == "minimal":
        st.update({"header_fg": ink, "header_bottom": accent_col,
                   "inside_h": core.mix(bg, line, 0.7), "outside_v": None, "outer": None, "top": None, "bottom": None})
        if zebra:
            st["alt_bg"] = core.mix(bg, ink, 0.035 if not dark else 0.06)
    elif variant == "striped":
        hf = header_fill or accent_col
        st.update({"header_bg": hexc(hf), "header_fg": header_color or core.readable_on(hf, theme.c("dark"), "FFFFFF"),
                   "alt_bg": core.mix(surface, ink, 0.045 if not dark else 0.07),
                   "row_bg": None, "line": core.mix(bg, line, 0.85),
                   "inside_h": core.mix(bg, line, 0.9), "outer": None, "top": None, "bottom": None})
    else:  # grid —— 现代咨询表格：实色表头 + 细横线 + 可选斑马纹
        hf = header_fill or accent_col
        st.update({"header_bg": hexc(hf), "header_fg": header_color or core.readable_on(hf, theme.c("dark"), "FFFFFF"),
                   "line": core.mix(bg, line, 0.9), "outer": None, "top": None, "bottom": None,
                   "inside_h": core.mix(bg, line, 0.92)})
        if zebra:
            st["alt_bg"] = core.mix(surface, ink, 0.04 if not dark else 0.065)
            st["alt_bg"] = core.mix(bg, ink, 0.045 if not dark else 0.065)
    # 可选覆盖项：默认都不生效，保持既有主题派生视觉不变
    if border_color is not None and str(border_color) != "":
        bc = resolve_tone(theme, border_color)
        for key in ("line", "outer", "top", "bottom", "inside_h", "inside_v", "header_bottom"):
            if st.get(key) is not None:
                st[key] = bc
    if row_fill is not None and str(row_fill) != "":
        st["row_bg"] = resolve_tone(theme, row_fill)
    if alt_fill is not None and str(alt_fill) != "":
        st["alt_bg"] = resolve_tone(theme, alt_fill)
    if text_color is not None and str(text_color) != "":
        tc = resolve_tone(theme, text_color)
        st["text"] = tc
        if header_color is None or str(header_color) == "":
            st["header_fg"] = tc
    st["row_bg"] = st.get("row_bg") or None
    return st


def table_padding(spec):
    """表格单元格内边距 (pad_x, pad_y, pad_hy) cm；默认值保持既有版式。"""
    pad = spec.get("padding") if isinstance(spec, dict) else None
    pad_x, pad_y, pad_hy = 0.20, 0.17, 0.20
    if isinstance(pad, dict):
        vx = pad.get("x", pad.get("left", None))
        vy = pad.get("y", pad.get("top", None))
        vh = pad.get("header_y", None)
        pad_x = pad_x if vx is None else float(vx)
        pad_y = pad_y if vy is None else float(vy)
        pad_hy = pad_y if vh is None else float(vh)
    elif isinstance(pad, (int, float)):
        pad_x = pad_y = pad_hy = float(pad)
    elif isinstance(pad, (list, tuple)) and len(pad) >= 2:
        pad_x, pad_y = float(pad[0]), float(pad[1])
        pad_hy = pad_y
    return pad_x, pad_y, pad_hy


def timeline_style(theme):
    dark = is_dark_theme(theme)
    bg = theme.c("bg")
    card = core.mix(bg, theme.c("surface"), 0.72) if not dark else core.mix(bg, theme.c("surface"), 0.9)
    return {"card": card, "outline": core.mix(card, theme.c("line"), 0.72), "bar": theme.c("accent"),
            "date": theme.c("accent") if core.contrast_ratio(theme.c("accent"), bg) >= 3.2 else (core.lighten(theme.c("accent"), 0.25) if dark else core.darken(theme.c("accent"), 0.25)),
            "title": theme.c("ink"), "text": theme.c("muted")}


def steps_style(theme):
    bg = theme.c("bg")
    accent = theme.c("accent")
    rail = core.mix(accent, theme.c("line"), 0.45 if not is_dark_theme(theme) else 0.3)
    return {"num": accent if core.contrast_ratio(accent, bg) >= 3.0 else theme.c("ink"), "rail": rail,
            "title": theme.c("ink"), "text": theme.c("muted")}


def reference_style(theme):
    return {"title": theme.c("ink"), "rule": theme.c("accent"), "num": theme.c("accent"),
            "text": theme.c("ink"), "muted": theme.c("muted")}


def toc_style(theme):
    return {"title": theme.c("ink"), "kicker": theme.c("accent"), "bar": theme.c("accent"),
            "rule": theme.c("line"), "l1": theme.c("ink"), "l2": theme.c("ink"), "l3": theme.c("muted"),
            "num": theme.c("accent"), "page": theme.c("muted"), "page1": theme.c("accent"),
            "leader": theme.c("faint"), "hint": theme.c("faint")}


def cover_palette(theme, style="editorial", accent=None):
    """封面用色：主题色 + 可选 accent 覆盖。"""
    dark = is_dark_theme(theme)
    acc = resolve_tone(theme, accent) if accent else theme.c("accent")
    bg = theme.c("bg")
    ink = theme.c("ink")
    muted = theme.c("muted")
    if style in ("dark", "photo"):
        base = theme.c("dark") if core.luminance(theme.c("dark")) < 0.3 else "#101114"
        text = theme.c("light")
        sub = core.mix(text, base, 0.30)
        meta_label = core.mix(acc, "FFFFFF", 0.12) if core.luminance(acc) < 0.62 else acc
        meta_val = core.mix(text, base, 0.1)
        art_bg = base
    elif style == "report":
        text = core.readable_on(acc, theme.c("dark"), theme.c("light"))
        band_ink = text
        sub = core.mix(text, acc, 0.22)
        meta_label = acc if core.contrast_ratio(acc, bg) >= 3.0 else (core.darken(acc, 0.25) if not dark else core.lighten(acc, 0.2))
        meta_val = ink
        art_bg = bg
    else:
        text = ink
        sub = core.mix(ink, bg, 0.38)
        meta_label = acc if core.contrast_ratio(acc, bg) >= 2.8 else (core.darken(acc, 0.25) if not dark else core.lighten(acc, 0.2))
        meta_val = ink
        art_bg = bg
    return {"accent": acc, "bg": art_bg, "ink": text, "muted": sub, "sub": sub, "meta_label": meta_label, "meta_val": meta_val,
            "accent2": theme.c("accent2"), "accent3": theme.c("accent3"), "line": theme.c("line"),
            "surface": theme.c("surface"), "paper": bg, "theme_ink": ink, "dark_bg": dark}


# ---------------------------------------------------------------------------
# 基础绘制原语（ops 回放）
# ---------------------------------------------------------------------------
def draw_simple_text(draw, fb, text, x, y, role="body", size_px=16.7, color="#111111", bold=False,
                     anchor="left", line_h=None, tracking=0.0, italic=False):
    """单行文本绘制（按脚本自动切换 CJK / 拉丁字体），y 为行框顶部。返回文本宽度。"""
    text = "" if text is None else str(text)
    if line_h is None:
        line_h = float(size_px) * LINE_FACTOR * 1.3
    runs = fb.split_runs(text, role)
    asc = desc = 0
    fonts = []
    for sub, cjk in runs:
        f, fake = fb.font_for(role, size_px, bold, italic, cjk)
        try:
            a, d = f.getmetrics()
        except Exception:
            a, d = int(size_px * 0.9), int(size_px * 0.25)
        asc = max(asc, a)
        desc = max(desc, d)
        fonts.append((sub, f, fake))
    if not asc and not desc:
        asc, desc = line_h * 0.75, line_h * 0.25
    baseline = y + (line_h - (asc + desc)) / 2.0 + asc
    total = fb.measure(text, role, size_px, bold, italic, tracking)
    if anchor == "right":
        start = x - total
    elif anchor == "center":
        start = x - total / 2.0
    else:
        start = x
    cx = start
    col = rgb_tuple(color)
    for sub, f, fake in fonts:
        sw = fb.fake_stroke(fake, size_px)
        if tracking:
            for ch in sub:
                draw.text((cx, baseline), ch, font=f, fill=col, anchor="ls", stroke_width=sw, stroke_fill=col)
                try:
                    cx += f.getlength(ch) + tracking
                except Exception:
                    cx += size_px + tracking
        else:
            draw.text((cx, baseline), sub, font=f, fill=col, anchor="ls", stroke_width=sw, stroke_fill=col)
            try:
                cx += f.getlength(sub)
            except Exception:
                cx += len(sub) * size_px * 0.55
    return total


def _segs_metrics(fb, segs):
    asc = desc = 0
    for seg in segs:
        role = seg.get("role", "body")
        size = seg.get("size", 20)
        for sub, cjk in fb.split_runs(seg.get("t", ""), role):
            if not sub:
                continue
            f, _fake = fb.font_for(role, size, seg.get("bold"), seg.get("italic"), cjk)
            try:
                a, d = f.getmetrics()
            except Exception:
                a, d = int(size * 0.9), int(size * 0.25)
            asc = max(asc, a)
            desc = max(desc, d)
    return asc, desc


def draw_rich_lines(img, draw, fb, x, y, lines, line_height, width, align="left"):
    """回放一个 rich op：逐行绘制混合样式片段。lines 为 wrap_rich 的输出。"""
    for line in lines:
        segs = line.get("segs") or []
        indent = float(line.get("indent", 0.0))
        segs = [s for s in segs if s.get("t", "") != ""] or segs
        asc, desc = _segs_metrics(fb, segs)
        if not asc and not desc:
            asc, desc = line_height * 0.74, line_height * 0.26
        baseline = y + (line_height - (asc + desc)) / 2.0 + asc
        total_w = 0.0
        for seg in segs:
            total_w += fb.measure(seg.get("t", ""), seg.get("role", "body"), seg.get("size", 20),
                                  bool(seg.get("bold")), bool(seg.get("italic")), float(seg.get("tracking") or 0.0))
        avail = float(width) - indent
        if align == "center":
            cx = x + indent + max(0.0, (avail - total_w) / 2.0)
        elif align == "right":
            cx = x + indent + max(0.0, avail - total_w)
        else:
            cx = x + indent
        line_top = y
        line_bottom = y + line_height
        for seg in segs:
            t = seg.get("t", "")
            if not t:
                continue
            role = seg.get("role", "body")
            size = float(seg.get("size", 20))
            bold = bool(seg.get("bold"))
            italic = bool(seg.get("italic"))
            tr = float(seg.get("tracking") or 0.0)
            color = seg.get("color") or "#111111"
            col = rgb_tuple(color)
            hl = seg.get("highlight")
            seg_x0 = cx
            for sub, cjk in fb.split_runs(t, role):
                f, fake = fb.font_for(role, size, bold, italic, cjk)
                sw = fb.fake_stroke(fake, size)
                if tr:
                    for ch in sub:
                        try:
                            cw = f.getlength(ch)
                        except Exception:
                            cw = size * 0.55
                        if hl:
                            draw.rectangle((cx, line_top + 1, cx + cw + tr, line_bottom - 1), fill=hx(hl))
                        draw.text((cx, baseline), ch, font=f, fill=col, anchor="ls", stroke_width=sw, stroke_fill=col)
                        cx += cw + tr
                else:
                    try:
                        sw_w = f.getlength(sub)
                    except Exception:
                        sw_w = len(sub) * size * 0.55
                    if hl:
                        draw.rectangle((cx, line_top + 1, cx + sw_w, line_bottom - 1), fill=hx(hl))
                    draw.text((cx, baseline), sub, font=f, fill=col, anchor="ls", stroke_width=sw, stroke_fill=col)
                    cx += sw_w
            if seg.get("underline"):
                uy = baseline + max(1.0, size * 0.10)
                draw.line((seg_x0, uy, max(seg_x0 + 1, cx - 1), uy), fill=col, width=max(1, int(round(size * 0.05))))
            if seg.get("strike"):
                sy = baseline - size * 0.30
                draw.line((seg_x0, sy, max(seg_x0 + 1, cx - 1), sy), fill=col, width=max(1, int(round(size * 0.05))))
        y += line_height


def render_page_image(ops, cfg, theme, fb, page_no, total_pages):
    """把一页 ops 回放为 RGB 图像（含页眉页脚；封面页除外）。"""
    from PIL import Image, ImageDraw
    W = int(round(cfg["page_w_cm"] * PX_PER_CM))
    H = int(round(cfg["page_h_cm"] * PX_PER_CM))
    img = Image.new("RGB", (W, H), rgb_tuple(page_background(theme)))
    if page_no is not None:
        _draw_watermark(img, cfg, theme, fb)
    draw = ImageDraw.Draw(img, "RGBA")
    for op in ops:
        kind = op.get("op")
        if kind == "rect":
            x, y, w, h = op["x"], op["y"], op["w"], op["h"]
            rad = max(0, int(round(op.get("radius", 0))))
            fill = hx(op.get("fill"))
            outline = hx(op.get("outline"))
            width = max(1, int(round(op.get("width", 1)))) if outline else 0
            box = (int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h)))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            if rad > 0:
                draw.rounded_rectangle(box, radius=rad, fill=fill, outline=outline, width=width)
            else:
                draw.rectangle(box, fill=fill, outline=outline, width=width)
        elif kind == "ellipse":
            x, y, w, h = op["x"], op["y"], op["w"], op["h"]
            draw.ellipse((int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))),
                         fill=hx(op.get("fill")), outline=hx(op.get("outline")),
                         width=max(1, int(round(op.get("width", 1)))) if op.get("outline") else 0)
        elif kind == "line":
            draw.line((op["x1"], op["y1"], op["x2"], op["y2"]), fill=hx(op.get("color", "#000000")),
                      width=max(1, int(round(op.get("width", 1)))))
        elif kind == "polygon":
            pts = [(float(px), float(py)) for px, py in op["points"]]
            if op.get("fill"):
                draw.polygon(pts, fill=hx(op["fill"]))
            if op.get("outline"):
                draw.line(pts + [pts[0]], fill=hx(op["outline"]), width=max(1, int(round(op.get("width", 1)))))
        elif kind == "image":
            p = op.get("path")
            try:
                im = Image.open(p)
                im.load()
                tw = max(1, int(round(op["w"])))
                th = max(1, int(round(op["h"])))
                if im.size != (tw, th):
                    im = im.resize((tw, th), Image.LANCZOS)
                x = int(round(op["x"]))
                y = int(round(op["y"]))
                if im.mode == "RGBA":
                    img.paste(im, (x, y), im)
                else:
                    img.paste(im.convert("RGB"), (x, y))
            except Exception:
                draw.rectangle((op["x"], op["y"], op["x"] + op["w"], op["y"] + op["h"]),
                               fill="#E8E2D6", outline="#C94B2E", width=3)
        elif kind == "rich":
            draw_rich_lines(img, draw, fb, op["x"], op["y"], op["lines"], op["line_height"], op["width"], op.get("align", "left"))
    if page_no is not None:
        draw_chrome(img, draw, cfg, theme, fb, page_no, total_pages)
    return img


def _draw_watermark(img, cfg, theme, fb):
    """在正文页叠加预览水印（与 Word 页眉 VML 水印使用同一组参数）。"""
    wm = cfg.get("watermark")
    if not wm or not str(wm.get("text") or "").strip():
        return
    from PIL import Image, ImageDraw
    text = str(wm.get("text"))
    size_px = max(8.0, px_pt(float(wm.get("size") or 60)))
    font, _ = fb.font_for("display", size_px, True, False, True)
    color = core.normalize_color(wm.get("color") or theme.c("muted"))
    r, g, b = rgb_tuple(color)
    alpha = int(round(255 * max(0.0, min(1.0, float(wm.get("opacity", 0.08))))))
    probe = ImageDraw.Draw(Image.new("RGBA", (4, 4), (0, 0, 0, 0)))
    bbox = probe.textbbox((0, 0), text, font=font)
    tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
    pad = int(size_px * 0.6)
    layer = Image.new("RGBA", (tw + 2 * pad, th + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=(r, g, b, alpha))
    angle = float(wm.get("angle") if wm.get("angle") is not None else -45)
    layer = layer.rotate(-angle, expand=True, resample=Image.BICUBIC)
    cx, cy = img.width // 2, img.height // 2
    img.paste(layer, (cx - layer.width // 2, cy - layer.height // 2), layer)


def draw_chrome(img, draw, cfg, theme, fb, page_no, total_pages):
    """页眉（标题 + 右侧品牌）与页脚（文档名 · AI生成 + 第 X 页 / 共 Y 页）。"""
    W = int(round(cfg["page_w_cm"] * PX_PER_CM))
    H = int(round(cfg["page_h_cm"] * PX_PER_CM))
    x0 = px_cm(cfg.get("margin_left", cfg.get("margin_l", 2.0)))
    x1 = W - px_cm(cfg.get("margin_right", cfg.get("margin_r", 2.0)))
    ink_muted = theme.c("muted")
    faint = theme.c("faint")
    accent = theme.c("accent")
    line_col = core.mix(theme.c("bg"), theme.c("line"), 0.92)
    size_px = px_pt(8.0)
    lh = px_pt(line_height_pt(8.0, 1.3))
    # header
    top = px_cm(cfg.get("header_top_cm", 0.95))
    draw.rectangle((x0, top + px_cm(0.045), x0 + px_pt(2.4), top + px_cm(0.40)), fill=hx(accent))
    use_even = bool(cfg.get("even_odd_headers")) and (page_no % 2 == 0)
    htext = (cfg.get("even_header_left") if use_even else cfg.get("header_left")) or ""
    if htext:
        draw_simple_text(draw, fb, htext, x0 + px_cm(0.24), top, "body", size_px, ink_muted, bold=False, line_h=lh)
    hright = (cfg.get("even_header_right") if use_even else cfg.get("header_right")) or ""
    if hright:
        draw_simple_text(draw, fb, hright, x1, top, "body", size_px, faint, bold=False, anchor="right", line_h=lh)
    line_y = px_cm(cfg.get("header_line_cm", 1.568))
    draw.line((x0, line_y, x1, line_y), fill=hx(line_col), width=max(1, int(round(px_pt(0.6)))))
    # footer
    fy = H - px_cm(cfg.get("footer_bottom_cm", 0.90)) - lh
    fline_y = fy - px_cm(0.141)
    draw.line((x0, fline_y, x1, fline_y), fill=hx(line_col), width=max(1, int(round(px_pt(0.6)))))
    draw.rectangle((x0, fy + px_cm(0.045), x0 + px_pt(2.4), fy + px_cm(0.40)), fill=hx(accent))
    fleft = (cfg.get("even_footer_left") if use_even else cfg.get("footer_left")) or ""
    if fleft:
        draw_simple_text(draw, fb, fleft, x0 + px_cm(0.24), fy, "body", size_px, ink_muted, bold=False, line_h=lh)
    fright = "第 %d 页 / 共 %d 页" % (page_no, total_pages)
    draw_simple_text(draw, fb, fright, x1, fy, "body", size_px, faint, bold=False, anchor="right", line_h=lh)


# ---------------------------------------------------------------------------
# 高 DPI 图表（Pillow 自绘；bar / hbar / line / area / donut / pie）
# ---------------------------------------------------------------------------
CHART_KINDS = ("bar", "hbar", "line", "area", "donut", "pie")


def _nice_step(span, target=4):
    if span <= 0:
        return 1.0
    raw = span / float(target)
    exp = math.floor(math.log10(raw))
    base = raw / (10.0 ** exp)
    if base <= 1:
        mult = 1.0
    elif base <= 2:
        mult = 2.0
    elif base <= 2.5:
        mult = 2.5
    elif base <= 5:
        mult = 5.0
    else:
        mult = 10.0
    return mult * (10.0 ** exp)


def _axis_domain(vals, n_ticks=4, max_value=None, include_zero=True):
    vals = [float(v) for v in vals] or [0.0]
    lo, hi = min(vals), max(vals)
    if include_zero:
        lo = min(0.0, lo)
        hi = max(0.0, hi)
    else:
        pad = (hi - lo) * 0.16 if hi > lo else max(1.0, abs(hi) * 0.1)
        lo -= pad
        hi += pad
        if lo < 0 and min(vals) >= 0:
            lo = 0.0
    if max_value is not None:
        hi = max(float(max_value), hi)
    if hi <= lo:
        hi = lo + 1.0
    step = _nice_step(hi - lo, n_ticks)
    t_lo = math.floor(lo / step + 1e-9) * step
    t_hi = math.ceil(hi / step - 1e-9) * step
    ticks = []
    v = t_lo
    guard = 0
    while v <= t_hi + step * 0.001 and guard < 40:
        ticks.append(round(v, 10))
        v += step
        guard += 1
    return t_lo, t_hi, ticks, step


def _fmt_tick(v, step, unit=""):
    av = abs(v)
    if av >= 1000:
        s = "{:,.0f}".format(v)
    elif step >= 1:
        s = "{:.0f}".format(v)
    elif step >= 0.1:
        s = "{:.1f}".format(v)
    else:
        s = "{:.2f}".format(v)
    if unit == "%":
        s += "%"
    return s


def _fmt_value(v, value_format, unit="", comma=False):
    try:
        s = value_format.format(v)
    except Exception:
        s = ("{:,.0f}" if comma else "{:.1f}").format(v)
    if comma and "," not in s:
        try:
            s = "{:,.2f}".format(v) if "." in s else "{:,.0f}".format(v)
        except Exception:
            pass
    return s + (unit or "")


def _cjk_font(fb, role, size_px, bold=False):
    return fb.font_for(role, size_px, bold, False, True)


def _cmeasure(fb, text, role, size_pt, fs, bold=False):
    f, _ = _cjk_font(fb, role, size_pt * fs, bold)
    try:
        return f.getlength(str(text))
    except Exception:
        return len(str(text)) * size_pt * fs * 0.6


def _ctext(draw, fb, text, x, y, role, size_pt, color, bold=False, anchor="la", fs=8.333):
    size_px = max(1.0, size_pt * fs)
    f, fake = _cjk_font(fb, role, size_px, bold)
    sw = fb.fake_stroke(fake, size_px)
    col = rgb_tuple(color)
    try:
        draw.text((x, y), str(text), font=f, fill=col, anchor=anchor, stroke_width=sw, stroke_fill=col)
    except Exception:
        draw.text((x, y), str(text), font=f, fill=col)


def _wrap_label(text, fb, role, size_pt, fs, max_w, bold=False, max_lines=3):
    """图表坐标轴标签折行（简单 CJK 逐字 + 拉丁词）。"""
    text = str(text)
    if _cmeasure(fb, text, role, size_pt, fs, bold) <= max_w:
        return [text]
    lines = []
    cur = ""
    tokens = []
    buf = ""
    for ch in text:
        if _is_cjk(ch) or ch in "，。、；：！？（）":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    for tok in tokens:
        trial = cur + tok
        if cur and _cmeasure(fb, trial.rstrip(), role, size_pt, fs, bold) > max_w:
            lines.append(cur.rstrip())
            cur = tok.lstrip()
            if len(lines) >= max_lines:
                cur = ""
                break
        else:
            cur = trial
    if cur.strip():
        lines.append(cur.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines or [text]


def _round_bar_v(draw, x0, x1, ytop, ybase, color, r, up=True):
    """竖直柱：up=True 顶部圆角、底部平直；up=False 底部圆角、顶部平直。"""
    if x1 - x0 < 1 or abs(ybase - ytop) < 1:
        return
    y0 = min(ytop, ybase)
    y1 = max(ytop, ybase)
    rr = int(max(0, min(r, (x1 - x0) / 2.0, (y1 - y0))))
    if rr <= 0:
        draw.rectangle((x0, y0, x1, y1), fill=hx(color))
        return
    draw.rounded_rectangle((x0, y0, x1, y1), radius=rr, fill=hx(color))
    if up:
        draw.rectangle((x0, y1 - rr, x1, y1), fill=hx(color))
    else:
        draw.rectangle((x0, y0, x1, y0 + rr), fill=hx(color))


def _round_bar_h(draw, x0, x1, y0, y1, color, r, right=True):
    if y1 - y0 < 1 or abs(x1 - x0) < 1:
        return
    xa, xb = min(x0, x1), max(x0, x1)
    rr = int(max(0, min(r, (y1 - y0) / 2.0, (xb - xa))))
    if rr <= 0:
        draw.rectangle((xa, y0, xb, y1), fill=hx(color))
        return
    draw.rounded_rectangle((xa, y0, xb, y1), radius=rr, fill=hx(color))
    if right:
        draw.rectangle((xa, y0, xa + rr, y1), fill=hx(color))
    else:
        draw.rectangle((xb - rr, y0, xb, y1), fill=hx(color))


def _legend_items_width(fb, items, fs, size_pt=8.4):
    total = 0.0
    for label, _color in items:
        sw = size_pt * fs * 0.72
        gap = size_pt * fs * 0.42
        total += sw + gap + fb.measure(str(label), "body", size_pt * fs, False, False, 0.0) + size_pt * fs * 1.35
    return total - size_pt * fs * 1.35 if items else 0.0


def _draw_legend_row(draw, fb, items, x_right, y_center, fs, size_pt=8.4, text_color="#333333"):
    total = _legend_items_width(fb, items, fs, size_pt)
    x = x_right - total
    lh = size_pt * fs * 1.3 * 1.3
    for label, color in items:
        sw = size_pt * fs * 0.72
        gap = size_pt * fs * 0.42
        cy = y_center
        draw.rounded_rectangle((x, cy - sw / 2.0, x + sw, cy + sw / 2.0), radius=max(1, int(round(sw * 0.28))), fill=hx(color))
        x += sw + gap
        draw_simple_text(draw, fb, str(label), x, y_center - lh / 2.0, "body", size_pt * fs, text_color, bold=False, line_h=lh)
        x += fb.measure(str(label), "body", size_pt * fs, False, False, 0.0) + size_pt * fs * 1.35
    return total


def _catmull_rom(pts, samples=14):
    if len(pts) < 3:
        return list(pts)
    out = []
    ext = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for s in range(samples):
            t = s / float(samples)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


def _area_fill(img, color, poly, top_y, base_y, alpha_top=0.36, alpha_bottom=0.02):
    from PIL import Image, ImageDraw, ImageChops
    W, H = img.size
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)
    top_i = max(0, int(max(0, min(top_y, base_y))))
    bot_i = min(H - 1, int(max(top_y, base_y)))
    if bot_i <= top_i:
        return
    grad = Image.new("L", (1, H), 0)
    px = grad.load()
    for yy in range(top_i, bot_i + 1):
        t = (yy - top_i) / float(max(1, bot_i - top_i))
        a = int(round(255 * (alpha_top * (1 - t) ** 1.25 + alpha_bottom)))
        px[0, yy] = max(0, min(255, a))
    grad = grad.resize((W, H))
    combined = ImageChops.multiply(mask, grad)
    solid = Image.new("RGB", (W, H), rgb_tuple(color))
    img.paste(solid, (0, 0), combined)


def render_chart(theme, spec, out_path, dpi=300):
    """绘制主题化图表 PNG。spec 由 Doc.chart 规范化：
    {kind, categories, series:[{name, values}], title, subtitle, show_values, value_format, unit,
     accent, colors, legend, grid, stacked, highlight, max_value, center_label, label_series}
    返回 {'path', 'width_cm', 'height_cm', 'pixel_w', 'pixel_h'}。"""
    from PIL import Image, ImageDraw
    kind = spec.get("kind", "bar")
    if kind not in CHART_KINDS:
        raise ValueError("unsupported chart kind: %r" % (kind,))
    cats = [str(c) for c in (spec.get("categories") or [])]
    series = []
    for s in spec.get("series") or []:
        series.append({"name": str(s.get("name", "")), "values": [float(v) for v in s.get("values", [])]})
    if not cats:
        raise ValueError("chart categories must not be empty")
    if not series:
        raise ValueError("chart series must not be empty")
    for s in series:
        if len(s["values"]) != len(cats):
            raise ValueError("chart series %r has %d values, expected %d" % (s["name"], len(s["values"]), len(cats)))
    width_cm = float(spec.get("width_cm") or 16.0)
    height_cm = float(spec.get("height_cm") or 8.0)
    target_w = max(320, int(round(width_cm / 2.54 * dpi)))
    target_h = max(200, int(round(height_cm / 2.54 * dpi)))
    SS = 2
    W, H = target_w * SS, target_h * SS
    fs = dpi * SS / 72.0  # 每 pt 在绘制画布上的像素

    bg = theme.c("bg")
    ink = theme.c("ink")
    muted = theme.c("muted")
    faint = theme.c("faint")
    line = theme.c("line")
    dark = is_dark_theme(theme)
    accent = resolve_tone(theme, spec.get("accent")) if spec.get("accent") else theme.c("accent")
    palette_opts = [accent, theme.c("accent2"), theme.c("accent3"), theme.c("positive"), theme.c("warning"), theme.c("negative"),
                    core.mix(accent, theme.c("accent2"), 0.5), core.mix(theme.c("accent2"), theme.c("accent3"), 0.5)]
    colors = []
    for i in range(len(series)):
        if spec.get("colors") and i < len(spec["colors"]) and spec["colors"][i]:
            colors.append(hexc(spec["colors"][i]))
        else:
            colors.append(palette_opts[i % len(palette_opts)])
    grid_col = core.mix(bg, ink, 0.13 if dark else 0.10)
    axis_col = core.mix(bg, ink, 0.36 if dark else 0.30)
    label_col = ink
    tick_col = muted

    img = Image.new("RGB", (W, H), rgb_tuple(bg))
    draw = ImageDraw.Draw(img, "RGBA")
    fb = get_fontbook(theme)

    # ---- 标题 / 副标题 / 图例 ------------------------------------------------
    title = spec.get("title")
    subtitle = spec.get("subtitle")
    pad_l = W * 0.045
    pad_r = W * 0.045
    cur_top = H * 0.055
    title_w = 0.0
    if title:
        _ctext(draw, fb, title, pad_l, cur_top, "display", 13.0, ink, bold=True, anchor="la", fs=fs)
        title_w = _cmeasure(fb, title, "display", 13.0, fs, True)
        cur_top += 13.0 * fs * 1.24
    if subtitle:
        _ctext(draw, fb, subtitle, pad_l, cur_top, "body", 8.5, muted, bold=False, anchor="la", fs=fs)
        cur_top += 8.5 * fs * 1.35
    plot_top = cur_top + H * 0.050
    legend_top_y = H * 0.070
    if kind in ("bar", "hbar", "line", "area") and spec.get("legend", True) and len(series) > 1:
        items = [(s["name"] or ("系列 %d" % (i + 1)), colors[i]) for i, s in enumerate(series)]
        lw = _legend_items_width(fb, items, fs, 8.4)
        fits_right = (W - pad_r - lw) > (pad_l + title_w + W * 0.05)
        if fits_right:
            _draw_legend_row(draw, fb, items, W - pad_r, legend_top_y, fs, 8.4, muted)
            legend_bottom = legend_top_y + H * 0.035
        else:
            _draw_legend_row(draw, fb, items, W - pad_r, cur_top + H * 0.020, fs, 8.4, muted)
            legend_bottom = cur_top + H * 0.055
        plot_top = max(plot_top, legend_bottom + H * 0.020)
    elif not title and kind in ("bar", "hbar", "line", "area"):
        plot_top = H * 0.075
        if kind == "bar" and spec.get("legend", True) and len(series) > 1:
            plot_top = H * 0.12

    value_format = spec.get("value_format") or "{:.0f}"
    unit = spec.get("unit") or ""
    show_values = spec.get("show_values", True)

    # ======================================================================
    # 极坐标：pie / donut
    # ======================================================================
    if kind in ("pie", "donut"):
        vals = [max(0.0, v) for v in series[0]["values"]]
        total = sum(vals) or 1.0
        plot_bottom = H * 0.90
        region_top = plot_top
        region_h = plot_bottom - region_top
        cy = region_top + region_h / 2.0
        if spec.get("legend", True):
            cx = W * 0.30
            outer_r = min(region_h * 0.44, W * 0.20)
        else:
            cx = W * 0.50
            outer_r = min(region_h * 0.46, W * 0.36)
        inner_r = outer_r * 0.62 if kind == "donut" else 0.0
        gap_px = int(round(1.8 * fs))
        start = -90.0
        angles = []
        for v in vals:
            sweep = 360.0 * v / total
            angles.append((start, start + sweep, v))
            start += sweep
        bbox = (cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r)
        if kind == "pie":
            # 轻微外偏移做出层次（不使用阴影，保持扁平编辑感）
            pass
        for i, (a0, a1, v) in enumerate(angles):
            if a1 - a0 <= 0.02:
                continue
            col = colors[i % len(colors)]
            draw.pieslice(bbox, a0, a1, fill=hx(col), outline=hx(bg), width=gap_px)
        if kind == "donut":
            draw.ellipse((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), fill=hx(bg))
        # 中心文字
        if kind == "donut" or spec.get("center_value") is not None:
            cval = spec.get("center_value")
            if cval is None:
                cval = _fmt_value(total, value_format, unit)
            else:
                cval = str(cval)
            _ctext(draw, fb, cval, cx, cy - H * 0.030, "display", 19.0, ink, bold=True, anchor="mm", fs=fs)
            clabel = spec.get("center_label") or ("合计" if kind == "donut" else "")
            if clabel:
                _ctext(draw, fb, clabel, cx, cy + H * 0.045, "body", 8.4, muted, bold=False, anchor="mm", fs=fs)
        # 图例
        if spec.get("legend", True):
            lx = W * 0.555
            box_w = W - pad_r - lx
            n = len(cats)
            row_h = min(H * 0.088, max(H * 0.052, region_h * 0.92 / max(1, n)))
            total_lh = n * row_h
            ly = region_top + (region_h - total_lh) / 2.0
            for i, name in enumerate(cats):
                col = colors[i % len(colors)]
                pct = 100.0 * vals[i] / total
                dot_r = max(5.0, 4.2 * fs * 0.5)
                dcy = ly + row_h * 0.30
                draw.ellipse((lx, dcy - dot_r, lx + 2 * dot_r, dcy + dot_r), fill=hx(col))
                name_x = lx + 2 * dot_r + 0.9 * fs
                _ctext(draw, fb, name, name_x, dcy, "body", 8.8, ink, bold=True, anchor="lm", fs=fs)
                detail = _fmt_value(vals[i], value_format, unit) + "  ·  {:.1f}%".format(pct)
                _ctext(draw, fb, detail, name_x, dcy + row_h * 0.36, "body", 8.0, muted, bold=False, anchor="lm", fs=fs)
                ly += row_h
        else:
            for i, name in enumerate(cats):
                a0, a1, v = angles[i]
                mid = math.radians((a0 + a1) / 2.0)
                pct = 100.0 * vals[i] / total
                lx2 = cx + (outer_r + 1.4 * fs) * math.cos(mid)
                ly2 = cy + (outer_r + 1.4 * fs) * math.sin(mid)
                anchor = "lm" if math.cos(mid) >= 0 else "rm"
                _ctext(draw, fb, "%s %.0f%%" % (name, pct), lx2, ly2, "body", 8.2, ink, bold=False, anchor=anchor, fs=fs)
        _save_chart(img, out_path, target_w, target_h)
        return {"path": str(out_path), "width_cm": width_cm, "height_cm": height_cm, "pixel_w": target_w, "pixel_h": target_h}

    # ======================================================================
    # 直角坐标：bar / hbar / line / area
    # ======================================================================
    all_vals = [v for s in series for v in s["values"]]
    n = len(cats)
    ns = len(series)

    if kind == "hbar":
        label_pt = 8.6
        max_lw = 0.0
        for c in cats:
            max_lw = max(max_lw, _cmeasure(fb, c, "body", label_pt, fs, False))
        max_lw = min(max_lw, W * 0.24)
        plot_x0 = pad_l + max_lw + W * 0.022
        plot_x1 = W - pad_r - W * 0.075
        plot_bottom = H * 0.855
        plot_top = max(plot_top, H * 0.105 if not title else plot_top)
        plot_w = plot_x1 - plot_x0
        plot_h = plot_bottom - plot_top
        lo, hi, ticks, step = _axis_domain(all_vals, 4, spec.get("max_value"), include_zero=True)
        if hi <= 0:
            hi = max(1.0, hi)
        def xv(v):
            return plot_x0 + (v - lo) / (hi - lo) * plot_w
        # 网格与刻度
        if spec.get("grid", True):
            for t in ticks:
                xx = xv(t)
                draw.line((xx, plot_top, xx, plot_bottom), fill=hx(grid_col), width=max(1, int(round(0.7 * fs))))
        zero_x = xv(0.0)
        draw.line((zero_x, plot_top, zero_x, plot_bottom), fill=hx(axis_col), width=max(1, int(round(0.9 * fs))))
        for t in ticks:
            _ctext(draw, fb, _fmt_tick(t, step, unit), xv(t), plot_bottom + H * 0.018, "body", 7.8, tick_col, bold=False, anchor="ma", fs=fs)
        row_h = plot_h / n
        zone_h = row_h * 0.60
        bar_h = zone_h / ns
        for i, c in enumerate(cats):
            cy_row = plot_top + (i + 0.5) * row_h
            _ctext(draw, fb, c, plot_x0 - W * 0.014, cy_row, "body", label_pt, ink if i == 0 or True else muted, bold=False, anchor="rm", fs=fs)
            for si, s in enumerate(series):
                v = s["values"][i]
                y0 = cy_row - zone_h / 2.0 + si * bar_h + bar_h * 0.08
                y1 = y0 + bar_h * 0.84
                x_end = xv(v)
                r = int(min(bar_h * 0.34, max(2, 12 * fs * 0.5)))
                col = colors[si]
                if v >= 0:
                    _round_bar_h(draw, zero_x, x_end, y0, y1, col, r, right=True)
                    _ctext(draw, fb, _fmt_value(v, value_format, unit), x_end + 0.55 * fs, (y0 + y1) / 2.0, "body", 8.0, label_col, bold=True, anchor="lm", fs=fs)
                else:
                    _round_bar_h(draw, zero_x, x_end, y0, y1, col, r, right=False)
                    _ctext(draw, fb, _fmt_value(v, value_format, unit), x_end - 0.55 * fs, (y0 + y1) / 2.0, "body", 8.0, label_col, bold=True, anchor="rm", fs=fs)
        _save_chart(img, out_path, target_w, target_h)
        return {"path": str(out_path), "width_cm": width_cm, "height_cm": height_cm, "pixel_w": target_w, "pixel_h": target_h}

    # ---- 竖直角坐标 -----------------------------------------------------------
    plot_x0 = W * 0.108
    plot_x1 = W - pad_r
    plot_bottom = H * 0.825
    plot_top = max(plot_top, H * 0.115 if not title else plot_top)
    plot_w = plot_x1 - plot_x0
    plot_h = plot_bottom - plot_top

    include_zero = spec.get("zero", kind in ("bar", "area"))
    if kind == "line" and not include_zero:
        lo, hi, ticks, step = _axis_domain(all_vals, 4, spec.get("max_value"), include_zero=False)
    else:
        lo, hi, ticks, step = _axis_domain(all_vals, 4, spec.get("max_value"), include_zero=True)

    def yv(v):
        return plot_bottom - (v - lo) / (hi - lo) * plot_h

    stacked = bool(spec.get("stacked")) and kind == "bar"
    if stacked:
        max_tot = max(sum(max(0.0, s["values"][i]) for s in series) for i in range(n))
        lo, hi, ticks, step = _axis_domain([min(0.0, min(all_vals)), max_tot], 4, spec.get("max_value"), include_zero=True)

    # 网格 / Y 轴刻度
    if spec.get("grid", True):
        for t in ticks:
            yy = yv(t)
            draw.line((plot_x0, yy, plot_x1, yy), fill=hx(grid_col), width=max(1, int(round(0.7 * fs))))
    zero_y = yv(0.0)
    draw.line((plot_x0, zero_y, plot_x1, zero_y), fill=hx(axis_col), width=max(1, int(round(1.0 * fs))))
    for t in ticks:
        _ctext(draw, fb, _fmt_tick(t, step, unit), plot_x0 - W * 0.014, yv(t), "body", 7.8, tick_col, bold=False, anchor="rm", fs=fs)

    group_w = plot_w / n
    x_centers = [plot_x0 + (i + 0.5) * group_w for i in range(n)]

    # ---- bar ------------------------------------------------------------------
    if kind == "bar":
        highlight = spec.get("highlight")
        if isinstance(highlight, int):
            highlight = [highlight]
        for si, s in enumerate(series):
            col = colors[si]
            if stacked:
                zone_w = min(group_w * 0.56, group_w * 0.80)
                bw = zone_w
            else:
                zone_w = group_w * 0.62
                bw = zone_w / ns
            for i in range(n):
                v = s["values"][i]
                c = col
                if highlight is not None and ns == 1:
                    c = col if i in highlight else core.mix(col, bg, 0.55) if not dark else core.mix(col, bg, 0.45)
                if stacked:
                    base = sum(max(0.0, ss["values"][i]) for ss in series[:si])
                    x0 = x_centers[i] - bw / 2.0
                    x1 = x_centers[i] + bw / 2.0
                    y_top = yv(base + max(0.0, v))
                    y_base = yv(base)
                    r = int(min(14 * (dpi / 300.0) * SS / 2.0, bw * 0.20, 0.9 * fs * 2))
                    r = int(min(bw * 0.20, max(2.0, 0.9 * fs)))
                    if y_base - y_top > 0.5:
                        _round_bar_v(draw, x0, x1, y_top, y_base, c, r, up=True)
                else:
                    x0 = plot_x0 + i * group_w + (group_w - zone_w) / 2.0 + si * bw + bw * 0.07
                    x1 = x0 + bw * 0.86
                    y_top = yv(v)
                    y_base = zero_y
                    r = int(min(12 * (dpi / 300.0) * SS / 2.0, (x1 - x0) * 0.22, 1.1 * fs))
                    r = int(min((x1 - x0) * 0.22, max(2.0, 1.1 * fs)))
                    if v >= 0:
                        _round_bar_v(draw, x0, x1, y_top, y_base, c, r, up=True)
                    else:
                        _round_bar_v(draw, x0, x1, y_base, y_top, c, r, up=False)
                    if show_values:
                        _ctext(draw, fb, _fmt_value(v, value_format, unit), (x0 + x1) / 2.0,
                               (y_top - H * 0.018) if v >= 0 else (y_top + H * 0.020), "body",
                               8.0 if ns > 1 else 8.4, label_col, bold=(ns == 1), anchor="ma", fs=fs)
        if stacked and show_values:
            for i in range(n):
                tot = sum(max(0.0, s["values"][i]) for s in series)
                _ctext(draw, fb, _fmt_value(tot, value_format, unit), x_centers[i], yv(tot) - H * 0.018,
                       "body", 8.4, label_col, bold=True, anchor="ma", fs=fs)

    # ---- line / area ------------------------------------------------------------
    elif kind in ("line", "area"):
        label_series = spec.get("label_series", "first" if ns > 1 else "all")
        base_zero_y = yv(0.0)
        # 先画面积
        if kind == "area":
            for si, s in enumerate(series):
                col = colors[si]
                pts = [(x_centers[i], yv(s["values"][i])) for i in range(n)]
                smooth = _catmull_rom(pts)
                smooth = [(px_, clamp(py_, plot_top - 2, base_zero_y)) for px_, py_ in smooth]
                poly = [(x_centers[0], base_zero_y)] + smooth + [(x_centers[-1], base_zero_y)]
                top_y = min(p[1] for p in smooth)
                _area_fill(img, col, poly, top_y, base_zero_y, alpha_top=0.34 if si == 0 else 0.22, alpha_bottom=0.015)
        draw = ImageDraw.Draw(img, "RGBA")
        marker_r = max(3.0, 4.4 * fs * 0.5)
        for si, s in enumerate(series):
            col = colors[si]
            pts = [(x_centers[i], yv(s["values"][i])) for i in range(n)]
            if n == 1:
                smooth = pts
            else:
                smooth = _catmull_rom(pts)
                smooth = [(px_, clamp(py_, plot_top - 2, plot_bottom + 2)) for px_, py_ in smooth]
            lw = max(2, int(round(3.0 * fs)))
            draw.line(smooth, fill=hx(col), width=lw, joint="curve")
            for (mx_, my_) in pts:
                draw.ellipse((mx_ - marker_r, my_ - marker_r, mx_ + marker_r, my_ + marker_r), fill=hx(bg), outline=hx(col), width=max(2, int(round(2.3 * fs * 0.5))))
        # 数值标签
        if show_values:
            for si, s in enumerate(series):
                if label_series == "all" or (label_series == "first" and si == 0) or (label_series == "last" and si == ns - 1):
                    for i, v in enumerate(s["values"]):
                        ly = yv(v) - marker_r - H * 0.020
                        if ns > 1 and si > 0:
                            ly -= H * 0.030 * si
                        _ctext(draw, fb, _fmt_value(v, value_format, unit), x_centers[i], ly, "body",
                               8.0 if ns > 1 else 8.4, label_col, bold=(si == 0), anchor="ma", fs=fs)

    # X 轴分类标签
    for i, c in enumerate(cats):
        lines = _wrap_label(c, fb, "body", 8.0, fs, max(40.0, group_w * 0.96), False, 3)
        lh = 8.0 * fs * 1.28
        total_h = len(lines) * lh
        ty = plot_bottom + H * 0.030 - (total_h - lh) / 2.0
        for ln in lines:
            _ctext(draw, fb, ln, x_centers[i], ty, "body", 8.0, tick_col if kind != "bar" else muted, bold=False, anchor="ma", fs=fs)
            ty += lh
    # X 轴细线
    draw.line((plot_x0, plot_bottom + 2, plot_x1, plot_bottom + 2), fill=hx(axis_col), width=max(1, int(round(0.8 * fs * 0.5))))
    _save_chart(img, out_path, target_w, target_h)
    return {"path": str(out_path), "width_cm": width_cm, "height_cm": height_cm, "pixel_w": target_w, "pixel_h": target_h}


def _save_chart(img, out_path, target_w, target_h):
    from PIL import Image
    if img.size != (target_w, target_h):
        img = img.resize((target_w, target_h), Image.LANCZOS)
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_p, "PNG", optimize=True)


# ---------------------------------------------------------------------------
# 封面：布局 + 背景艺术 + 可选照片
# ---------------------------------------------------------------------------
def _px(v_cm):
    return float(v_cm) * PX_PER_CM


def _mk_cover_text(fb, text, role, size_pt, bold, color, x, y, w, align="left", spacing=1.28, tracking=0.0, tag=""):
    text = "" if text is None else str(text)
    size_px = float(size_pt) * PX_PER_PT
    lines = wrap_rich(fb, [{"text": text}], max(8.0, px_cm(w)), role=role, size_px=size_px, color=color,
                      bold=bold, italic=False, accent=color, tracking=float(tracking) * PX_PER_PT)
    # 标题 / 副标题折成多行时做“均衡折行”，避免出现 7+3 这类头重脚轻的断行
    if tag in ("title", "subtitle") and len(lines) > 1 and text and "\n" not in text:
        n_lines = len(lines)
        k0 = int(math.ceil(len(text) / float(n_lines)))
        tr_px = float(tracking) * PX_PER_PT
        for kk in range(k0, len(text) + 1):
            widest = 0.0
            for si in range(0, len(text) - kk + 1):
                widest = max(widest, fb.measure(text[si:si + kk], role, size_px, bold, False, tr_px))
            cand = wrap_rich(fb, [{"text": text}], min(max(8.0, px_cm(w)), widest + 1.5), role=role, size_px=size_px, color=color,
                             bold=bold, italic=False, accent=color, tracking=tr_px)
            if len(cand) == n_lines:
                lines = cand
                break
    lh_pt = line_height_pt(size_pt, spacing)
    h_cm = len(lines) * lh_pt * 2.54 / 72.0
    return {
        "kind": "text", "role": role, "size": float(size_pt), "bold": bool(bold), "color": color,
        "x": float(x), "y": float(y), "w": float(w), "align": align, "spacing": spacing,
        "tracking": float(tracking), "tag": tag,
        "lines": [{"segs": ln["segs"], "indent": 0.0} for ln in lines],
        "lines_text": ["".join(s["t"] for s in ln["segs"]) for ln in lines],
        "line_height_pt": lh_pt, "h": h_cm,
    }


def _norm_meta(meta, author="", brand="Guncat Office Studio"):
    items = []
    if isinstance(meta, dict):
        seq = list(meta.items())
    elif meta:
        seq = list(meta)
    else:
        seq = []
    for it in seq:
        if isinstance(it, dict):
            label = str(it.get("label", it.get("k", "")) or "")
            value = str(it.get("value", it.get("v", "")) or "")
        elif isinstance(it, (tuple, list)):
            if len(it) >= 2:
                label, value = str(it[0] or ""), str(it[1] or "")
            elif len(it) == 1:
                label, value = "", str(it[0])
            else:
                continue
        else:
            label, value = "", str(it)
        if label == "" and value == "":
            continue
        items.append((label, value))
    if not items and author:
        items = [("作者", str(author))]
    if not items and brand:
        items = [("出品", str(brand))]
    return items


def _place_meta(fb, meta, x, bottom_y, total_w, pal, cols=1, label_size=7.5, value_size=9.4,
                row_gap=0.27, col_gap=0.8, label_tracking=0.9, value_color=None, align="left"):
    n = len(meta)
    if n == 0:
        return [], bottom_y
    cols = max(1, min(int(cols or 1), n))
    rows = int(math.ceil(n / float(cols)))
    cell_w = (total_w - (cols - 1) * col_gap) / cols
    elems = []
    row_heights = [0.0] * rows
    for idx, (label, value) in enumerate(meta):
        r = idx // cols
        c = idx % cols
        cx = x + c * (cell_w + col_gap)
        th = 0.0
        if label:
            lab = _mk_cover_text(fb, label, "body", label_size, True, pal["meta_label"], cx, 0, cell_w,
                                 spacing=1.2, tracking=label_tracking, tag="meta_label", align=align)
            elems.append(lab)
            th += lab["h"] + 0.07
        val = _mk_cover_text(fb, value, "body", value_size, False, value_color or pal["meta_val"], cx, 0, cell_w,
                             spacing=1.42, tag="meta_value", align=align)
        elems.append(val)
        th += val["h"]
        row_heights[r] = max(row_heights[r], th)
    total = sum(row_heights) + row_gap * (rows - 1)
    y = bottom_y - total
    # 按行分配 y（同一行的标签/值分别落在各自基线）
    row_top = []
    yy = y
    for r in range(rows):
        row_top.append(yy)
        yy += row_heights[r] + row_gap
    out = []
    idx_el = 0
    for idx, (label, value) in enumerate(meta):
        r = idx // cols
        cur_y = row_top[r]
        if label:
            lab = elems[idx_el]
            idx_el += 1
            lab["y"] = cur_y
            out.append(lab)
            cur_y += lab["h"] + 0.07
        val = elems[idx_el]
        idx_el += 1
        val["y"] = cur_y
        out.append(val)
    return out, y


def _brand(fb, x, y, color, text="GUNCAT OFFICE STUDIO", align="left", width=9.5):
    return _mk_cover_text(fb, text, "body", 7.0, True, color, x, y, width,
                          spacing=1.2, tracking=1.7, tag="brand", align=align)


def _hex_rgba(c, a):
    r, g, b = rgb_tuple(c)
    return (r, g, b, int(max(0, min(255, round(255 * a)))))


def _grad_rgb(w, h, top, bottom, horizontal=False):
    from PIL import Image
    w, h = max(1, int(w)), max(1, int(h))
    a, b = rgb_tuple(top), rgb_tuple(bottom)
    if horizontal:
        strip = Image.new("RGB", (w, 1))
        px = strip.load()
        for x in range(w):
            t = x / float(max(1, w - 1))
            px[x, 0] = tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))
        return strip.resize((w, h), Image.BILINEAR)
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    for y in range(h):
        t = y / float(max(1, h - 1))
        px[0, y] = tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))
    return strip.resize((w, h), Image.BILINEAR)


def _paper_finish(img, strength=0.035):
    from PIL import Image
    try:
        noise = Image.effect_noise(img.size, 24).convert("RGB")
        return Image.blend(img, noise, strength)
    except Exception:
        return img


def _soft_glow(layer, cx, cy, rx, ry, color, alpha, blur_px):
    from PIL import Image, ImageDraw, ImageFilter
    ov = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=_hex_rgba(color, alpha))
    ov = ov.filter(ImageFilter.GaussianBlur(max(1.0, blur_px)))
    layer.alpha_composite(ov)


def _ring(layer, cx, cy, r, color, width_cm=0.03, alpha=1.0):
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    wpx = max(1, int(round(width_cm * PX_PER_CM)))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=_hex_rgba(color, alpha), width=wpx)


def _dot_grid(layer, x0, y0, x1, y1, step_cm, dot_cm, color, alpha):
    from PIL import ImageDraw
    d = ImageDraw.Draw(layer)
    r = dot_cm * PX_PER_CM / 2.0
    y = y0
    while y <= y1:
        x = x0
        while x <= x1:
            d.ellipse((x - r, y - r, x + r, y + r), fill=_hex_rgba(color, alpha))
            x += step_cm * PX_PER_CM
        y += step_cm * PX_PER_CM


COVER_MOTIFS = ("rings", "waves", "dots", "grid", "diagonal")


def _draw_motif(layer, motif, theme, pal, W, H, region=None):
    """在封面局部区域绘制可选的装饰母题；只画装饰，不参与文字与版式线。"""
    from PIL import Image, ImageDraw
    if motif in (None, "", "none", "off", "clean", "false", False):
        return
    accent, accent2, accent3 = pal["accent"], pal["accent2"], pal["accent3"]
    if region is None:
        region = (W * 0.52, H * 0.02, W - 0.35, H * 0.94)
    x0, y0, x1, y1 = [float(v) for v in region]
    if x1 <= x0 or y1 <= y0:
        return
    px0, py0, px1, py1 = _px(x0), _px(y0), _px(x1), _px(y1)
    d = ImageDraw.Draw(layer)
    if motif == "rings":
        cx, cy = px1 - _px(min(2.4, (x1 - x0) * 0.30)), py0 + _px(min(2.2, (y1 - y0) * 0.17))
        _soft_glow(layer, cx, cy, _px(2.8), _px(2.8), accent3, 0.26, _px(1.3))
        for rr, col, wcm, al in ((1.6, accent, 0.03, 0.42), (2.35, accent2, 0.022, 0.30), (3.15, accent, 0.018, 0.18)):
            _ring(layer, cx, cy, _px(rr), col, wcm, al)
        _dot_grid(layer, _px(x0 + 0.5), _px(y1 - 2.4), px1 - _px(0.35), py1 - _px(0.4), 0.34, 0.038, accent, 0.36)
    elif motif == "waves":
        n = max(5, int((y1 - y0) / 1.15))
        for k in range(n):
            base_y = py0 + (py1 - py0) * (k + 0.5) / n
            pts = []
            steps = 64
            amp = _px(0.32 + 0.05 * (k % 3))
            for i in range(steps + 1):
                t = i / float(steps)
                xx = px0 + (px1 - px0) * t
                yy = base_y + math.sin(t * math.pi * (1.5 + 0.22 * k) + k * 0.7) * amp
                pts.append((xx, yy))
            col = (accent, accent2, accent3)[k % 3]
            d.line(pts, fill=_hex_rgba(col, 0.16 + 0.05 * (k % 3)), width=max(2, int(round(_px(0.045)))))
        _soft_glow(layer, _px((x0 + x1) * 0.62), _px((y0 + y1) * 0.28), _px(2.6), _px(2.2), accent3, 0.18, _px(1.4))
    elif motif == "dots":
        _dot_grid(layer, px0, py0, px1, py1, 0.42, 0.055, accent, 0.32)
        _dot_grid(layer, px0 + _px(0.21), py0 + _px(0.21), px1, py1, 0.84, 0.035, accent2, 0.26)
    elif motif == "grid":
        step = _px(0.95)
        xx = px0
        while xx <= px1 + 0.5:
            d.line((xx, py0, xx, py1), fill=_hex_rgba(accent2, 0.14), width=1)
            xx += step
        yy = py0
        while yy <= py1 + 0.5:
            d.line((px0, yy, px1, yy), fill=_hex_rgba(accent2, 0.14), width=1)
            yy += step
        d.rectangle((px0, py0, px0 + _px(1.25), py0 + _px(1.25)), outline=_hex_rgba(accent, 0.45), width=max(2, int(round(_px(0.03)))))
    elif motif == "diagonal":
        ov = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        width, height = px1 - px0, py1 - py0
        step = _px(1.15)
        off = -width
        idx = 0
        while off <= width + height:
            od.line((px0 + off, py1, px0 + off + width, py0),
                    fill=_hex_rgba(accent if idx % 2 == 0 else accent2, 0.20),
                    width=max(2, int(round(_px(0.05)))))
            off += step
            idx += 1
        mask = Image.new("L", layer.size, 0)
        ImageDraw.Draw(mask).rectangle((px0, py0, px1, py1), fill=255)
        ov = Image.composite(ov, Image.new("RGBA", layer.size, (0, 0, 0, 0)), mask)
        layer.alpha_composite(ov)


def _cover_photo(src, dst, tw, th, mode, pal, radius_px=0):
    """封面照片预处理：cover 裁剪 + 按风格调色 / 圆角。"""
    from PIL import Image, ImageOps, ImageEnhance, ImageDraw, ImageFilter
    im = Image.open(src)
    try:
        im.load()
    except Exception:
        pass
    im = im.convert("RGB")
    im = ImageOps.fit(im, (max(1, tw), max(1, th)), method=Image.LANCZOS, centering=(0.5, 0.5))
    if mode in ("dark", "photo"):
        im = ImageEnhance.Color(im).enhance(0.72)
        im = ImageEnhance.Brightness(im).enhance(0.84)
        base = Image.new("RGB", im.size, rgb_tuple(pal["bg"]))
        im = Image.blend(im, base, 0.34)
    elif mode == "split":
        im = ImageEnhance.Color(im).enhance(1.02)
        warm = Image.new("RGB", im.size, rgb_tuple(pal["accent3"]))
        im = Image.blend(im, warm, 0.045)
    elif mode == "band":
        im = ImageEnhance.Color(im).enhance(0.96)
        tint = Image.new("RGB", im.size, rgb_tuple(pal["accent"]))
        im = Image.blend(im, tint, 0.07)
    elif mode == "inset":
        im = ImageEnhance.Color(im).enhance(1.0)
    if radius_px and radius_px > 0:
        rr = int(min(radius_px, im.width // 2, im.height // 2))
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=rr, fill=255)
        out = im.convert("RGBA")
        out.putalpha(mask)
        out.save(dst, "PNG", optimize=True)
    else:
        im.save(dst, "PNG", optimize=True)
    return str(dst)


def prepare_cover(cfg, cover, out_dir, page_w_cm, page_h_cm, theme, fb=None, warnings=None):
    """计算封面文字布局 + 生成背景艺术 / 照片资源。返回 {'texts','images','style','warnings'}。"""
    from PIL import Image, ImageDraw
    fb = fb or get_fontbook(theme)
    warnings = warnings if warnings is not None else []
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    W, H = float(page_w_cm), float(page_h_cm)
    Wpx, Hpx = int(round(W * PX_PER_CM)), int(round(H * PX_PER_CM))

    raw_style = str((cover or {}).get("style") or getattr(theme, "cover_style", None) or "editorial").strip().lower()
    alias = {"image": "photo", "cinematic": "photo", "full": "photo", "fullbleed": "photo", "night": "dark",
             "magazine": "editorial", "classic": "editorial", "clean": "minimal", "light": "minimal",
             "consulting": "report", "corporate": "report", "business": "report"}
    style = alias.get(raw_style, raw_style)
    if style not in ("editorial", "dark", "minimal", "report", "photo", "centered", "poster"):
        warnings.append("未知封面样式 %r，已回退为 editorial" % raw_style)
        style = "editorial"
    pal = cover_palette(theme, style, cover.get("accent"))
    accent = pal["accent"]
    title = cover.get("title") or cfg.get("title") or "文档标题"
    subtitle = cover.get("subtitle") if cover.get("subtitle") is not None else (cfg.get("subtitle") or "")
    kicker = cover.get("kicker") or ""
    # 封面品牌署名：None=沿用文档/引擎默认；""/False=隐藏
    brand_raw = cover.get("brand", None)
    if brand_raw is None:
        brand_raw = cfg.get("cover_brand", cfg.get("brand", "GUNCAT OFFICE STUDIO"))
    brand_text = "" if brand_raw is False else str(brand_raw or "").strip()
    meta = _norm_meta(cover.get("meta"), cfg.get("author") or "", cfg.get("brand_doc", "Guncat Office Studio"))
    title_size_opt = cover.get("title_size")
    subtitle_size_opt = cover.get("subtitle_size")
    kicker_size_opt = cover.get("kicker_size")
    meta_cols_opt = cover.get("meta_columns")
    # 装饰母题：True/None=既有默认；False/"none"=纯版式无装饰；或 rings/waves/dots/grid/diagonal
    art_opt = cover.get("art", None)
    if art_opt is None:
        art_opt = getattr(theme, "art", True)
    if isinstance(art_opt, str):
        a_low = art_opt.strip().lower()
        if a_low in ("", "none", "off", "clean", "false", "no", "0"):
            decor_enabled, motif_opt = False, "none"
        elif a_low in ("true", "on", "full", "auto", "yes", "1"):
            decor_enabled, motif_opt = True, None
        elif a_low in COVER_MOTIFS:
            decor_enabled, motif_opt = True, a_low
        else:
            warnings.append("未知封面装饰母题 %r，已回退为默认" % art_opt)
            decor_enabled, motif_opt = True, None
    else:
        decor_enabled, motif_opt = bool(art_opt), None
    if not decor_enabled:
        motif_opt = "none"
    image = cover.get("image")
    has_image = bool(image and Path(str(image)).is_file())
    if image and not has_image:
        warnings.append("封面图片不存在，已忽略：%s" % image)
    texts = []
    images = []

    def add_texts(seq):
        for el in seq:
            texts.append(el)

    def art_path(name):
        return str(out_dir / name)

    def add_brand(x, y, color, align="left", width=9.5):
        if brand_text:
            add_texts([_brand(fb, x, y, color, text=brand_text, align=align, width=width)])

    if style == "dark" or style == "photo" or (style == "photo" and not has_image):
        if style == "photo" and not has_image:
            warnings.append("photo 封面样式需要 image，未提供时回退为 dark 艺术背景")
        base = pal["bg"]
        accent_text = accent if core.contrast_ratio(accent, base) >= 4.2 else core.lighten(accent, 0.24)
        light = pal["ink"]
        sub_col = pal["muted"]
        M = 2.15
        tw = W - 2 * M
        meta_els, meta_top = _place_meta(fb, meta, M, H - 2.0, tw, {"meta_label": accent_text, "meta_val": pal["meta_val"]},
                                         cols=int(meta_cols_opt or (2 if len(meta) > 3 else 1)), label_size=7.5, value_size=9.5,
                                         row_gap=0.27, col_gap=0.9)
        rule_y = meta_top - 0.62
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.6), True, accent_text, M, 0, tw, spacing=1.2, tracking=1.5, tag="kicker") if kicker else None
        kicker_h = (kicker_el["h"] + 0.46) if kicker_el else 0.0
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 14.0), False, sub_col, M, 0, tw * 0.84, spacing=1.58, tag="subtitle") if subtitle else None
        sub_h = (sub_el["h"] + 0.62) if sub_el else 0.0
        title_el = None
        chosen = None
        for size in ((float(title_size_opt),) if title_size_opt else (42, 40, 38, 36, 34, 32, 30, 28, 26, 24)):
            te = _mk_cover_text(fb, title, "display", size, True, light, M, 0, tw * 0.94, spacing=1.2, tag="title")
            block_h = kicker_h + te["h"] + 0.45 + sub_h
            if block_h <= (rule_y - 0.85) - 2.6:
                title_el, chosen = te, size
                break
            title_el = te
        block_h = kicker_h + title_el["h"] + 0.45 + sub_h
        y = max(2.6, min(H * 0.285, rule_y - 0.85 - block_h))
        top_bar_y = y - 0.52
        if kicker_el:
            kicker_el["y"] = y
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.46
        title_el["y"] = y
        add_texts([title_el])
        y += title_el["h"] + 0.20
        short_rule_y = y
        y += 0.25
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        add_texts(meta_els)
        add_brand(M, H - 1.08, core.mix(light, base, 0.52))
        info = {"M": M, "tw": tw, "top_bar_y": top_bar_y, "kicker_y": kicker_el["y"] if kicker_el else y,
                "short_rule_y": short_rule_y, "meta_rule_y": rule_y, "rule_x1": W - M, "accent_text": accent_text,
                "light": light}
        art = _make_art_dark(theme, pal, W, H, Wpx, Hpx, info, has_image, art_path("cover-art.png"),
                             decor=decor_enabled, motif=motif_opt)
        if has_image:
            photo = _cover_photo(image, art_path("cover-photo.png"), Wpx, Hpx, "photo", pal)
            images = [{"path": photo, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_photo"},
                      {"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        else:
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "dark" if style != "photo" else "photo", "warnings": warnings,
                "palette": pal, "has_image": has_image}

    if style == "report":
        band_h = min(10.8, H * 0.36)
        band_ink = pal["ink"]
        sub_col = pal["sub"]
        if has_image:
            band_left = W * 0.555
            tx, tw = 1.9, band_left - 1.9 - 0.95
        else:
            band_left = W
            tx, tw = 2.05, W - 2.05 - 2.3
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.6), True, core.mix(band_ink, accent, 0.12), tx, 0, tw, spacing=1.2, tracking=1.5, tag="kicker") if kicker else None
        y = 1.95
        if kicker_el:
            kicker_el["y"] = y
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.55
        title_y = y
        title_el = None
        start_size = 36 if not has_image else 32
        title_sizes = [float(title_size_opt)] if title_size_opt else list(range(start_size, 17, -2))
        for size in title_sizes:
            te = _mk_cover_text(fb, title, "display", size, True, band_ink, tx, 0, tw, spacing=1.2, tag="title")
            if title_y + te["h"] <= band_h - 1.55:
                title_el = te
                break
            title_el = te
        title_el["y"] = title_y
        add_texts([title_el])
        y = title_y + title_el["h"] + 0.36
        short_rule_y = y
        y += 0.28
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or (13.2 if not has_image else 12.0)), False, sub_col, tx, 0, tw * 0.92, spacing=1.55, tag="subtitle") if subtitle else None
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        if y > band_h - 0.55:
            warnings.append("report 封面标题较长，副标题接近色带下沿，建议缩短标题")
        # 纸面区域：元信息
        meta_x, meta_w = 2.05, W - 4.1
        meta_top_target = band_h + 1.15
        meta_els, meta_top = _place_meta(fb, meta, meta_x, 0, meta_w, {"meta_label": pal["meta_label"], "meta_val": pal["meta_val"]},
                                         cols=int(meta_cols_opt or (2 if len(meta) > 2 else 1)), label_size=7.6, value_size=10.0,
                                         row_gap=0.34, col_gap=1.1)
        # 将元信息从底部对齐改为从纸面顶部开始
        shift = meta_top_target - meta_top
        for el in meta_els:
            el["y"] += shift
        meta_top = meta_top_target
        add_texts(meta_els)
        add_brand(meta_x, H - 1.08, core.mix(pal["muted"], pal["bg"], 0.28))
        info = {"M": tx, "tw": tw, "band_h": band_h, "band_left": band_left, "short_rule_y": short_rule_y,
                "title_y": title_y, "title_bottom": title_y + title_el["h"], "meta_top": meta_top, "meta_x": meta_x,
                "meta_w": meta_w, "band_ink": band_ink, "has_image": has_image}
        art = _make_art_report(theme, pal, W, H, Wpx, Hpx, info, has_image, art_path("cover-art.png"),
                               decor=decor_enabled, motif=motif_opt)
        if has_image:
            pw = int(round((W - band_left) * PX_PER_CM))
            ph = int(round(band_h * PX_PER_CM))
            photo = _cover_photo(image, art_path("cover-photo.png"), pw, ph, "band", pal)
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"},
                      {"path": photo, "x": band_left, "y": 0.0, "w": W - band_left, "h": band_h, "tag": "cover_photo"}]
        else:
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "report", "warnings": warnings, "palette": pal, "has_image": has_image}

    if style == "centered":
        M = 2.15
        tw = W - 2 * M
        meta_els, meta_top = _place_meta(fb, meta, M, H - 1.95, tw, pal,
                                         cols=int(meta_cols_opt or (2 if len(meta) > 3 else 1)),
                                         label_size=7.4, value_size=9.4, row_gap=0.27, col_gap=0.9,
                                         align="center")
        rule_y = meta_top - 0.66
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.6), True, pal["meta_label"], M, 2.15, tw,
                                   spacing=1.2, tracking=1.5, tag="kicker", align="center") if kicker else None
        y = 2.15
        if kicker_el:
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.52
        title_y = y
        title_el = None
        for size in ((float(title_size_opt),) if title_size_opt else (40, 38, 36, 34, 32, 30, 28, 26, 24, 22, 20)):
            te = _mk_cover_text(fb, title, "display", size, True, pal["ink"], M, 0, tw * 0.94,
                                spacing=1.22, tag="title", align="center")
            sub_est = 1.35 if subtitle else 0.0
            if y + te["h"] + 0.48 + sub_est <= rule_y - 0.7:
                title_el = te
                break
            title_el = te
        title_el["y"] = y
        add_texts([title_el])
        y += title_el["h"] + 0.26
        short_rule_y = y
        y += 0.32
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 14.2), False,
                                core.mix(pal["ink"], pal["bg"], 0.38), M, y, tw * 0.84,
                                spacing=1.6, tag="subtitle", align="center") if subtitle else None
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        if y > rule_y - 0.35:
            warnings.append("centered 封面文字块较长，已接近底部元信息区，建议缩短标题或副标题")
        add_texts(meta_els)
        add_brand(M, H - 1.08, core.mix(pal["muted"], pal["bg"], 0.30), align="center", width=tw)
        info = {"M": M, "tw": tw, "top_bar_y": 1.66, "short_rule_y": short_rule_y, "rule_y": rule_y,
                "rule_x1": W - M, "title_y": title_y, "title_bottom": title_y + title_el["h"], "has_image": False,
                "center_x": W / 2.0}
        art = _make_art_centered(theme, pal, W, H, Wpx, Hpx, info, False, art_path("cover-art.png"),
                                 decor=decor_enabled, motif=motif_opt)
        images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "centered", "warnings": warnings, "palette": pal, "has_image": False}

    if style == "poster":
        M = 1.95
        if has_image:
            panel_x = W * 0.635
            tw = panel_x - M - 0.85
        else:
            panel_x = W
            tw = W - 2 * M
        meta_els, meta_top = _place_meta(fb, meta, M, H - 1.95, tw, pal,
                                         cols=int(meta_cols_opt or (2 if len(meta) > 2 and not has_image else 1)),
                                         label_size=7.4, value_size=9.4, row_gap=0.25, col_gap=0.7)
        rule_y = meta_top - 0.62
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 9.2), True, pal["meta_label"], M, 2.15, tw,
                                   spacing=1.2, tracking=1.7, tag="kicker") if kicker else None
        y = 2.15
        if kicker_el:
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.50
        title_y = y
        title_el = None
        for size in ((float(title_size_opt),) if title_size_opt else (54, 50, 46, 42, 38, 34, 30, 28, 26)):
            te = _mk_cover_text(fb, title, "display", size, True, pal["ink"], M, 0, tw * 0.96,
                                spacing=1.12, tag="title")
            sub_est = 1.25 if subtitle else 0.0
            if y + te["h"] + 0.50 + sub_est <= rule_y - 0.75:
                title_el = te
                break
            title_el = te
        title_el["y"] = y
        add_texts([title_el])
        y += title_el["h"] + 0.28
        short_rule_y = y
        y += 0.30
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 14.8), False,
                                core.mix(pal["ink"], pal["bg"], 0.34), M, y, tw * 0.94,
                                spacing=1.58, tag="subtitle") if subtitle else None
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        if y > rule_y - 0.35:
            warnings.append("poster 封面文字块较长，已接近底部元信息区，建议缩短标题或副标题")
        add_texts(meta_els)
        add_brand(M, H - 1.06, core.mix(pal["muted"], pal["bg"], 0.28))
        info = {"M": M, "tw": tw, "panel_x": panel_x, "top_bar_y": 1.60, "short_rule_y": short_rule_y,
                "rule_y": rule_y, "rule_x1": (panel_x - 0.85) if has_image else (W - M),
                "title_y": title_y, "title_bottom": title_y + title_el["h"], "has_image": has_image}
        art = _make_art_poster(theme, pal, W, H, Wpx, Hpx, info, has_image, art_path("cover-art.png"),
                               decor=decor_enabled, motif=motif_opt)
        if has_image:
            pw = int(round((W - panel_x) * PX_PER_CM))
            photo = _cover_photo(image, art_path("cover-photo.png"), pw, Hpx, "split", pal)
            images = [{"path": photo, "x": panel_x, "y": 0.0, "w": W - panel_x, "h": H, "tag": "cover_photo"},
                      {"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        else:
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "poster", "warnings": warnings, "palette": pal, "has_image": has_image}

    # ------------------------------------------------------------------
    # editorial / minimal（共享亮色版式逻辑）
    # ------------------------------------------------------------------
    style = "minimal" if style == "minimal" else "editorial"
    if style == "minimal":
        M = 2.3
        plain_bg = core.mix(pal["bg"], "#FFFFFF", 0.42) if not is_dark_theme(theme) else pal["bg"]
        pal = dict(pal)
        pal["bg"] = plain_bg
        if has_image:
            img_x, img_y, img_w = 1.9, 1.9, W - 3.8
            img_h = H * 0.40
            text_top = img_y + img_h + 0.95
        else:
            img_x = img_y = img_w = img_h = 0.0
            text_top = H * 0.265
        tw = W - 2 * M
        meta_els, meta_top = _place_meta(fb, meta, M, H - 1.95, tw, pal, cols=int(meta_cols_opt or (2 if len(meta) > 3 else 1)),
                                         label_size=7.3, value_size=9.2, row_gap=0.25, col_gap=0.9)
        rule_y = meta_top - 0.55
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.4), True, pal["meta_label"], M, text_top, tw, spacing=1.2, tracking=1.5, tag="kicker") if kicker else None
        y = text_top
        if kicker_el:
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.42
        title_top = y
        title_el = None
        for size in ((float(title_size_opt),) if title_size_opt else (38, 36, 34, 32, 30, 28, 26, 24, 22)):
            te = _mk_cover_text(fb, title, "display", size, True, pal["ink"], M, 0, tw * 0.93, spacing=1.2, tag="title")
            sub_est = 0.8 if subtitle else 0.0
            if y + te["h"] + sub_est <= rule_y - 0.6:
                title_el = te
                break
            title_el = te
        title_el["y"] = y
        add_texts([title_el])
        y += title_el["h"] + 0.30
        short_rule_y = y
        y += 0.30
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 13.6), False, core.mix(pal["ink"], pal["bg"], 0.42), M, y, tw * 0.82, spacing=1.58, tag="subtitle") if subtitle else None
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        if y > rule_y - 0.35:
            warnings.append("minimal 封面文字块较长，已接近底部元信息区，建议缩短标题或副标题")
        add_texts(meta_els)
        add_brand(M, H - 1.06, core.mix(pal["muted"], pal["bg"], 0.30))
        info = {"M": M, "tw": tw, "text_top": text_top, "short_rule_y": short_rule_y, "meta_rule_y": rule_y,
                "title_top": title_top, "has_image": has_image, "img_x": img_x, "img_y": img_y, "img_w": img_w, "img_h": img_h}
        art = _make_art_minimal(theme, pal, W, H, Wpx, Hpx, info, has_image, art_path("cover-art.png"),
                                decor=decor_enabled, motif=motif_opt)
        if has_image:
            pw, ph = int(round(img_w * PX_PER_CM)), int(round(img_h * PX_PER_CM))
            photo = _cover_photo(image, art_path("cover-photo.png"), pw, ph, "inset", pal, radius_px=int(round(0.28 * PX_PER_CM)))
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"},
                      {"path": photo, "x": img_x, "y": img_y, "w": img_w, "h": img_h, "tag": "cover_photo"}]
        else:
            images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "minimal", "warnings": warnings, "palette": pal, "has_image": has_image}

    # ---- editorial ------------------------------------------------------
    if has_image:
        panel_w = min(11.55, W * 0.56)
        photo_x = panel_w + 0.28
        M = 1.78
        tw = panel_w - M - 1.25
        meta_els, meta_top = _place_meta(fb, meta, M, H - 1.95, tw, pal, cols=int(meta_cols_opt or 1), label_size=7.2, value_size=9.2,
                                         row_gap=0.24, col_gap=0.0, label_tracking=0.9)
        rule_y = meta_top - 0.52
        top_bar_y = 1.72
        kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.4), True, pal["meta_label"], M, 2.10, tw, spacing=1.2, tracking=1.45, tag="kicker") if kicker else None
        y = 2.10
        if kicker_el:
            add_texts([kicker_el])
            y += kicker_el["h"] + 0.52
        title_y = y
        title_el = None
        for size in ((float(title_size_opt),) if title_size_opt else (34, 32, 30, 28, 26, 24, 22, 20, 18)):
            te = _mk_cover_text(fb, title, "display", size, True, pal["ink"], M, 0, tw, spacing=1.22, tag="title")
            sub_est = 1.1 if subtitle else 0.0
            if y + te["h"] + 0.44 + sub_est <= rule_y - 0.65:
                title_el = te
                break
            title_el = te
        title_el["y"] = y
        add_texts([title_el])
        y += title_el["h"] + 0.22
        short_rule_y = y
        y += 0.30
        sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 12.8), False, core.mix(pal["ink"], pal["bg"], 0.36), M, y, tw * 0.94, spacing=1.62, tag="subtitle") if subtitle else None
        if sub_el:
            sub_el["y"] = y
            add_texts([sub_el])
            y += sub_el["h"]
        if y > rule_y - 0.35:
            warnings.append("editorial 封面（配图）文字块较长，请缩短标题或副标题")
        add_texts(meta_els)
        add_brand(M, H - 1.08, core.mix(pal["muted"], pal["bg"], 0.36))
        info = {"M": M, "tw": tw, "panel_w": panel_w, "photo_x": photo_x, "top_bar_y": top_bar_y,
                "short_rule_y": short_rule_y, "rule_y": rule_y, "rule_x1": panel_w - 0.95,
                "title_y": title_y, "title_bottom": title_y + title_el["h"], "has_image": True}
        art = _make_art_editorial(theme, pal, W, H, Wpx, Hpx, info, has_image, art_path("cover-art.png"),
                                  decor=decor_enabled, motif=motif_opt)
        pw, ph = int(round((W - photo_x) * PX_PER_CM)), Hpx
        photo = _cover_photo(image, art_path("cover-photo.png"), pw, ph, "split", pal)
        images = [{"path": photo, "x": photo_x, "y": 0.0, "w": W - photo_x, "h": H, "tag": "cover_photo"},
                  {"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
        return {"texts": texts, "images": images, "style": "editorial", "warnings": warnings, "palette": pal, "has_image": True}

    M = 2.05
    tw = W - 2 * M
    meta_els, meta_top = _place_meta(fb, meta, M, H - 1.95, tw, pal, cols=int(meta_cols_opt or (2 if len(meta) > 3 else 1)),
                                     label_size=7.5, value_size=9.5, row_gap=0.27, col_gap=0.9)
    rule_y = meta_top - 0.62
    top_bar_y = 1.66
    kicker_el = _mk_cover_text(fb, kicker, "body", float(kicker_size_opt or 8.6), True, pal["meta_label"], M, 2.05, tw, spacing=1.2, tracking=1.5, tag="kicker") if kicker else None
    y = 2.05
    if kicker_el:
        add_texts([kicker_el])
        y += kicker_el["h"] + 0.52
    title_y = y
    title_el = None
    for size in ((float(title_size_opt),) if title_size_opt else (42, 40, 38, 36, 34, 32, 30, 28, 26, 24, 22)):
        te = _mk_cover_text(fb, title, "display", size, True, pal["ink"], M, 0, tw * 0.94, spacing=1.2, tag="title")
        sub_est = 1.35 if subtitle else 0.0
        if y + te["h"] + 0.48 + sub_est <= rule_y - 0.7:
            title_el = te
            break
        title_el = te
    title_el["y"] = y
    add_texts([title_el])
    y += title_el["h"] + 0.22
    short_rule_y = y
    y += 0.30
    sub_el = _mk_cover_text(fb, subtitle, "body", float(subtitle_size_opt or 15.2), False, core.mix(pal["ink"], pal["bg"], 0.38), M, y, tw * 0.82, spacing=1.6, tag="subtitle") if subtitle else None
    if sub_el:
        sub_el["y"] = y
        add_texts([sub_el])
        y += sub_el["h"]
    if y > rule_y - 0.35:
        warnings.append("editorial 封面文字块较长，已接近底部元信息区，建议缩短标题或副标题")
    add_texts(meta_els)
    add_brand(M, H - 1.08, core.mix(pal["muted"], pal["bg"], 0.30))
    info = {"M": M, "tw": tw, "top_bar_y": top_bar_y, "short_rule_y": short_rule_y, "rule_y": rule_y,
            "rule_x1": W - M, "title_y": title_y, "title_bottom": title_y + title_el["h"], "has_image": False}
    art = _make_art_editorial(theme, pal, W, H, Wpx, Hpx, info, False, art_path("cover-art.png"),
                              decor=decor_enabled, motif=motif_opt)
    images = [{"path": art, "x": 0.0, "y": 0.0, "w": W, "h": H, "tag": "cover_art"}]
    return {"texts": texts, "images": images, "style": "editorial", "warnings": warnings, "palette": pal, "has_image": False}


# ---- 各风格封面艺术 -------------------------------------------------------
def _make_art_editorial(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    from PIL import Image, ImageDraw, ImageFilter
    bg = pal["bg"]
    accent, accent2, accent3 = pal["accent"], pal["accent2"], pal["accent3"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    if has_image:
        panel_w = info["panel_w"]
        pw = int(round(panel_w * PX_PER_CM))
        base = _paper_finish(_grad_rgb(pw, Hpx, core.lighten(bg, 0.10), bg), 0.04)
        layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
        layer.paste(base.convert("RGBA"), (0, 0))
        ov = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
        if legacy_motif:
            # 左侧面板内的环形装饰与柔光
            _soft_glow(ov, _px(panel_w - 1.2), _px(H * 0.19), _px(3.0), _px(3.0), accent3, 0.30, _px(1.1))
            _ring(ov, _px(panel_w - 1.15), _px(H * 0.155), _px(1.05), accent, 0.028, 0.55)
            _ring(ov, _px(panel_w - 1.15), _px(H * 0.155), _px(1.55), accent, 0.022, 0.32)
            _ring(ov, _px(panel_w - 1.15), _px(H * 0.155), _px(2.08), accent, 0.018, 0.18)
            _dot_grid(ov, _px(panel_w - 2.4), _px(H * 0.83), _px(panel_w - 1.05), _px(H * 0.83 - 1.0), 0.30, 0.035, accent, 0.42)
        elif motif_draw:
            _draw_motif(ov, motif, theme, pal, W, H, region=(info["M"] + 0.3, 0.5, panel_w - 0.35, H - 1.25))
        # 面板与照片之间的强调竖条
        d = ImageDraw.Draw(ov)
        d.rectangle((_px(panel_w), 0, _px(info["photo_x"]), Hpx), fill=_hex_rgba(accent, 1.0))
        d.rectangle((_px(info["photo_x"] - 0.06), 0, _px(info["photo_x"]), Hpx), fill=_hex_rgba(core.mix(accent, "#111111", 0.28), 1.0))
        # 顶部小色块 / 标题下短线 / 元信息分隔线
        d.rectangle((_px(info["M"]), _px(info["top_bar_y"]), _px(info["M"] + 1.25), _px(info["top_bar_y"] + 0.11)), fill=_hex_rgba(accent, 1.0))
        d.rectangle((_px(info["M"]), _px(info["short_rule_y"]), _px(info["M"] + 2.0), _px(info["short_rule_y"] + 0.10)), fill=_hex_rgba(accent, 1.0))
        d.ellipse((_px(info["M"] + 2.22), _px(info["short_rule_y"] - 0.01), _px(info["M"] + 2.42), _px(info["short_rule_y"] + 0.19)), fill=_hex_rgba(accent3, 1.0))
        d.line((_px(info["M"]), _px(info["rule_y"]), _px(info["rule_x1"]), _px(info["rule_y"])), fill=_hex_rgba(theme.c("line"), 0.95), width=max(1, int(round(0.6 * PX_PER_PT))))
        d.rectangle((_px(info["M"]), _px(info["rule_y"] - 0.025), _px(info["M"] + 1.0), _px(info["rule_y"] + 0.025)), fill=_hex_rgba(accent, 1.0))
        layer.alpha_composite(ov)
        layer.save(out_path, "PNG", optimize=True)
        return out_path

    # 无图：满版纸面 + 右上金色圆形与朱砂圆环
    img = _paper_finish(_grad_rgb(Wpx, Hpx, core.lighten(bg, 0.12), core.mix(bg, accent3, 0.05)), 0.045)
    layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if legacy_motif:
        _soft_glow(layer, _px(W * 0.80), _px(H * 0.19), _px(3.6), _px(3.6), accent3, 0.34, _px(1.4))
        _soft_glow(layer, _px(W * 0.10), _px(H * 0.92), _px(3.5), _px(3.5), accent2, 0.09, _px(1.6))
        # 右上实心圆（被页面裁切）+ 同心环
        cx, cy = _px(W * 0.865), _px(H * 0.185)
        d.ellipse((cx - _px(2.4), cy - _px(2.4), cx + _px(2.4), cy + _px(2.4)), fill=_hex_rgba(accent3, 0.88))
        d.ellipse((cx - _px(2.4), cy - _px(2.4), cx + _px(2.4), cy + _px(2.4)), outline=_hex_rgba(accent, 0.55), width=max(1, int(round(0.03 * PX_PER_CM))))
        _ring(layer, cx, cy, _px(3.05), accent, 0.03, 0.55)
        _ring(layer, cx, cy, _px(3.72), accent2, 0.022, 0.40)
        _ring(layer, cx, cy, _px(4.45), accent, 0.018, 0.22)
        # 圆内细线纹理
        for k in range(6):
            xx = cx - _px(2.1) + k * _px(0.42)
            d.line((xx, cy - _px(2.0), xx + _px(0.9), cy + _px(2.0)), fill=_hex_rgba(core.mix(accent3, "#FFFFFF", 0.5), 0.35), width=max(1, int(round(0.03 * PX_PER_CM))))
        # 中下部圆环 + 点阵
        _ring(layer, _px(W * 0.875), _px(H * 0.615), _px(2.5), accent2, 0.02, 0.26)
        _ring(layer, _px(W * 0.875), _px(H * 0.615), _px(3.25), accent, 0.018, 0.20)
        _dot_grid(layer, _px(W * 0.72), _px(H * 0.70), _px(W - 1.4), _px(H * 0.70 + 3.0), 0.34, 0.038, accent, 0.40)
    elif motif_draw:
        _draw_motif(layer, motif, theme, pal, W, H, region=(W * 0.55, H * 0.02, W - 0.45, H * 0.86))
    # 左侧竖细线
    d.line((_px(info["M"] + 0.02), _px(info["title_bottom"] + 1.15), _px(info["M"] + 0.02), _px(H * 0.70)), fill=_hex_rgba(theme.c("line"), 0.9), width=max(1, int(round(0.55 * PX_PER_PT))))
    # 顶部色块 / 标题下短线 / 元信息分隔线
    d.rectangle((_px(info["M"]), _px(info["top_bar_y"]), _px(info["M"] + 1.35), _px(info["top_bar_y"] + 0.12)), fill=_hex_rgba(accent, 1.0))
    d.rectangle((_px(info["M"]), _px(info["short_rule_y"]), _px(info["M"] + 2.1), _px(info["short_rule_y"] + 0.105)), fill=_hex_rgba(accent, 1.0))
    d.ellipse((_px(info["M"] + 2.32), _px(info["short_rule_y"] - 0.015), _px(info["M"] + 2.53), _px(info["short_rule_y"] + 0.195)), fill=_hex_rgba(accent3, 1.0))
    d.line((_px(info["M"]), _px(info["rule_y"]), _px(info["rule_x1"]), _px(info["rule_y"])), fill=_hex_rgba(theme.c("line"), 0.95), width=max(1, int(round(0.6 * PX_PER_PT))))
    d.rectangle((_px(info["M"]), _px(info["rule_y"] - 0.025), _px(info["M"] + 1.1), _px(info["rule_y"] + 0.025)), fill=_hex_rgba(accent, 1.0))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


def _make_art_minimal(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    from PIL import Image, ImageDraw
    bg = pal["bg"]
    accent, accent2, accent3 = pal["accent"], pal["accent2"], pal["accent3"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    img = _paper_finish(_grad_rgb(Wpx, Hpx, core.lighten(bg, 0.35), bg), 0.025)
    layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    M = info["M"]
    # 左上角小色块 + 极细竖线
    d.rectangle((_px(M), _px(1.78), _px(M + 0.34), _px(1.78 + 0.14)), fill=_hex_rgba(accent, 1.0))
    d.line((_px(W - M), _px(1.82), _px(W - M), _px(2.62)), fill=_hex_rgba(accent, 0.9), width=max(1, int(round(1.4 * PX_PER_PT))))
    if has_image:
        # 图片外框细线
        x, y, w, h = info["img_x"], info["img_y"], info["img_w"], info["img_h"]
        d.rectangle((_px(x - 0.16), _px(y - 0.16), _px(x + w + 0.16), _px(y + h + 0.16)), outline=_hex_rgba(theme.c("line"), 0.9), width=max(1, int(round(0.55 * PX_PER_PT))))
        d.rectangle((_px(x - 0.16), _px(y - 0.16), _px(x + 0.55), _px(y - 0.16 + 0.055)), fill=_hex_rgba(accent, 1.0))
        if legacy_motif:
            _ring(layer, _px(W * 0.86), _px(H * 0.86), _px(3.1), accent2, 0.018, 0.20)
            _ring(layer, _px(W * 0.86), _px(H * 0.86), _px(4.1), accent2, 0.014, 0.12)
        elif motif_draw:
            _draw_motif(layer, motif, theme, pal, W, H, region=(info["M"], y + h + 0.35, W - info["M"], H - 1.35))
    else:
        if legacy_motif:
            _ring(layer, _px(W * 0.86), _px(H * 0.72), _px(3.0), accent2, 0.02, 0.22)
            _ring(layer, _px(W * 0.86), _px(H * 0.72), _px(4.2), accent2, 0.015, 0.12)
            _dot_grid(layer, _px(W * 0.70), _px(H * 0.765), _px(W - M - 0.2), _px(H * 0.765 + 2.0), 0.32, 0.036, accent, 0.36)
            d.ellipse((_px(W * 0.77), _px(H * 0.70), _px(W * 0.77 + 0.42), _px(H * 0.70 + 0.42)), fill=_hex_rgba(accent3, 0.95))
        elif motif_draw:
            _draw_motif(layer, motif, theme, pal, W, H, region=(W * 0.52, H * 0.30, W - M, H * 0.72))
    # 标题下短线
    d.rectangle((_px(M), _px(info["short_rule_y"]), _px(M + 1.45), _px(info["short_rule_y"] + 0.085)), fill=_hex_rgba(accent, 1.0))
    # 元信息分隔线
    ry = info["meta_rule_y"]
    d.line((_px(M), _px(ry), _px(W - M), _px(ry)), fill=_hex_rgba(theme.c("line"), 0.95), width=max(1, int(round(0.55 * PX_PER_PT))))
    d.rectangle((_px(M), _px(ry - 0.02), _px(M + 0.55), _px(ry + 0.02)), fill=_hex_rgba(accent, 1.0))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


def _make_art_dark(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    from PIL import Image, ImageDraw
    base = pal["bg"]
    accent = pal["accent"]
    accent2, accent3 = pal["accent2"], pal["accent3"]
    light = pal["ink"]
    M = info["M"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    if has_image:
        layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
        # 上下渐变遮罩，保证文字可读
        ov = _grad_rgb(Wpx, Hpx, core.mix(base, accent2, 0.10), base)
        mask = Image.new("L", (Wpx, Hpx), 0)
        mp = mask.load()
        for yy in range(Hpx):
            t = yy / float(max(1, Hpx - 1))
            alpha = int(round(255 * (0.30 + 0.66 * (t ** 1.25))))
            for xx in range(0, Wpx, 8):
                mp[xx, yy] = alpha
        # 用渐变遮罩把暗色底图叠到照片上
        grad_img = Image.new("RGB", (Wpx, Hpx), rgb_tuple(base))
        # 生成逐行 alpha 的 RGBA 渐变层
        grad_rgba = Image.new("RGBA", (1, Hpx))
        gp = grad_rgba.load()
        top_rgb = rgb_tuple(core.mix(base, accent2, 0.10))
        bot_rgb = rgb_tuple(base)
        for yy in range(Hpx):
            t = yy / float(max(1, Hpx - 1))
            a = int(round(255 * (0.26 + 0.70 * (t ** 1.2))))
            gp[0, yy] = (top_rgb[0], top_rgb[1], top_rgb[2], a) if t < 0.5 else (bot_rgb[0], bot_rgb[1], bot_rgb[2], a)
        grad_rgba = grad_rgba.resize((Wpx, Hpx))
        layer.alpha_composite(grad_rgba)
        if legacy_motif:
            _soft_glow(layer, _px(W * 0.82), _px(H * 0.14), _px(4.6), _px(3.2), accent, 0.20, _px(1.8))
            _soft_glow(layer, _px(W * 0.08), _px(H * 0.78), _px(4.0), _px(4.0), accent2, 0.14, _px(2.0))
            _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(1.5), accent, 0.028, 0.55)
            _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(2.25), accent, 0.022, 0.38)
            _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(3.15), accent, 0.018, 0.24)
            _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(4.2), accent, 0.015, 0.14)
            _dot_grid(layer, _px(W * 0.74), _px(H * 0.47), _px(W - 1.6), _px(H * 0.47 + 2.1), 0.34, 0.036, accent3, 0.45)
        elif motif_draw:
            _draw_motif(layer, motif, theme, pal, W, H, region=(W * 0.55, H * 0.04, W - 0.45, H * 0.82))
        d = ImageDraw.Draw(layer)
        d.rectangle((0, 0, Wpx, max(1, int(round(0.10 * PX_PER_CM)))), fill=_hex_rgba(accent, 0.95))
        d.rectangle((_px(M), _px(info["top_bar_y"]), _px(M + 1.3), _px(info["top_bar_y"] + 0.11)), fill=_hex_rgba(accent, 1.0))
        d.rectangle((_px(M), _px(info["short_rule_y"]), _px(M + 2.0), _px(info["short_rule_y"] + 0.10)), fill=_hex_rgba(accent, 1.0))
        d.line((_px(M), _px(info["meta_rule_y"]), _px(info["rule_x1"]), _px(info["meta_rule_y"])), fill=_hex_rgba(core.mix(light, base, 0.70), 0.9), width=max(1, int(round(0.6 * PX_PER_PT))))
        d.rectangle((_px(M), _px(info["meta_rule_y"] - 0.025), _px(M + 1.05), _px(info["meta_rule_y"] + 0.025)), fill=_hex_rgba(accent, 1.0))
        layer.save(out_path, "PNG", optimize=True)
        return out_path

    img = _paper_finish(_grad_rgb(Wpx, Hpx, core.mix(base, accent2, 0.10), core.mix(base, "#000000", 0.25)), 0.04)
    layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    if legacy_motif:
        _soft_glow(layer, _px(W * 0.82), _px(H * 0.14), _px(4.8), _px(3.4), accent, 0.20, _px(1.8))
        _soft_glow(layer, _px(W * 0.06), _px(H * 0.80), _px(4.2), _px(4.2), accent2, 0.14, _px(2.0))
        _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(1.5), accent, 0.028, 0.55)
        _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(2.25), accent, 0.022, 0.38)
        _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(3.15), accent, 0.018, 0.24)
        _ring(layer, _px(W * 0.865), _px(H * 0.145), _px(4.2), accent, 0.015, 0.14)
        _dot_grid(layer, _px(W * 0.74), _px(H * 0.47), _px(W - 1.6), _px(H * 0.47 + 2.1), 0.34, 0.036, accent3, 0.45)
        # 左上角大号描边装饰弧
        _ring(layer, _px(-0.6), _px(H * 0.16), _px(2.6), accent2, 0.02, 0.22)
    elif motif_draw:
        _draw_motif(layer, motif, theme, pal, W, H, region=(W * 0.55, H * 0.06, W - 0.45, H * 0.78))
    d.rectangle((0, 0, Wpx, max(1, int(round(0.10 * PX_PER_CM)))), fill=_hex_rgba(accent, 0.95))
    d.rectangle((_px(M), _px(info["top_bar_y"]), _px(M + 1.3), _px(info["top_bar_y"] + 0.11)), fill=_hex_rgba(accent, 1.0))
    d.rectangle((_px(M), _px(info["short_rule_y"]), _px(M + 2.0), _px(info["short_rule_y"] + 0.10)), fill=_hex_rgba(accent, 1.0))
    d.line((_px(M), _px(info["meta_rule_y"]), _px(info["rule_x1"]), _px(info["meta_rule_y"])), fill=_hex_rgba(core.mix(light, base, 0.70), 0.9), width=max(1, int(round(0.6 * PX_PER_PT))))
    d.rectangle((_px(M), _px(info["meta_rule_y"] - 0.025), _px(M + 1.05), _px(info["meta_rule_y"] + 0.025)), fill=_hex_rgba(accent, 1.0))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


def _make_art_report(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    from PIL import Image, ImageDraw
    accent = pal["accent"]
    bg = core.mix(pal["bg"], "#FFFFFF", 0.30) if not is_dark_theme(theme) else pal["bg"]
    band_h = info["band_h"]
    band_left = info["band_left"]
    band_ink = info["band_ink"]
    M = info["M"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    img = _paper_finish(_grad_rgb(Wpx, Hpx, core.lighten(bg, 0.30), bg), 0.03)
    layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # 顶部色带
    bh_px = _px(band_h)
    bl_px = _px(band_left)
    d.rectangle((0, 0, bl_px, bh_px), fill=_hex_rgba(accent, 1.0))
    # 色带上的柔和渐变与装饰圆（同色系叠加，保证文字可读）
    if legacy_motif:
        for i, (fx, fy, fr, al) in enumerate([(0.90, 0.10, 4.6, 0.10), (0.78, 0.92, 3.2, 0.12), (0.97, 0.72, 2.2, 0.10)]):
            cx, cy = _px(W * fx), _px(band_h * fy)
            d.ellipse((cx - _px(fr), cy - _px(fr), cx + _px(fr), cy + _px(fr)), fill=_hex_rgba(core.mix(accent, "#FFFFFF", 0.35), al))
        _ring(layer, _px(W * 0.90), _px(band_h * 0.12), _px(1.7), core.mix(accent, "#FFFFFF", 0.45), 0.028, 0.38)
        _ring(layer, _px(W * 0.90), _px(band_h * 0.12), _px(2.5), core.mix(accent, "#FFFFFF", 0.45), 0.022, 0.26)
        _ring(layer, _px(W * 0.90), _px(band_h * 0.12), _px(3.35), core.mix(accent, "#FFFFFF", 0.45), 0.018, 0.16)
    elif motif_draw:
        _draw_motif(layer, motif, theme, pal, W, H, region=(max(M + 4.2, W * 0.48), 0.35, band_left - 0.6, band_h - 0.45))
    # 色带底边细亮线
    d.rectangle((0, bh_px - _px(0.12), bl_px, bh_px), fill=_hex_rgba(pal["accent3"], 1.0))
    # 标题下短线（色带内，用 band_ink）
    d.rectangle((_px(M), _px(info["short_rule_y"]), _px(M + 1.9), _px(info["short_rule_y"] + 0.095)), fill=_hex_rgba(band_ink, 1.0))
    # 纸面区域装饰
    if legacy_motif:
        _soft_glow(layer, _px(W * 0.88), _px(H * 0.72), _px(4.0), _px(4.0), accent, 0.08, _px(1.8))
        _ring(layer, _px(W * 0.91), _px(H * 0.74), _px(2.9), accent, 0.018, 0.22)
        _ring(layer, _px(W * 0.91), _px(H * 0.74), _px(4.0), accent, 0.015, 0.13)
        _dot_grid(layer, _px(W - 5.3), _px(H * 0.58), _px(W - 1.6), _px(H * 0.58 + 1.7), 0.32, 0.036, accent, 0.32)
    elif motif_draw:
        _draw_motif(layer, motif, theme, pal, W, H, region=(W * 0.58, band_h + 0.4, W - 0.7, H - 1.3))
    # 元信息上方细线 + 左侧小色块
    d.line((_px(info["meta_x"]), _px(info["meta_top"] - 0.55), _px(info["meta_x"] + info["meta_w"]), _px(info["meta_top"] - 0.55)),
           fill=_hex_rgba(theme.c("line"), 0.95), width=max(1, int(round(0.6 * PX_PER_PT))))
    d.rectangle((_px(info["meta_x"]), _px(info["meta_top"] - 0.58), _px(info["meta_x"] + 1.1), _px(info["meta_top"] - 0.52)), fill=_hex_rgba(accent, 1.0))
    # 底部细条
    d.rectangle((0, Hpx - _px(0.14), Wpx, Hpx), fill=_hex_rgba(accent, 1.0))
    d.rectangle((0, Hpx - _px(0.14), _px(W * 0.32), Hpx), fill=_hex_rgba(pal["accent3"], 1.0))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


def _make_art_centered(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    """居中式封面：对称版式 + 角部轻装饰；decor=False 时仅保留纸面与功能性细线。"""
    from PIL import Image, ImageDraw
    bg = pal["bg"]
    accent, accent2, accent3 = pal["accent"], pal["accent2"], pal["accent3"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    img = _paper_finish(_grad_rgb(Wpx, Hpx, core.lighten(bg, 0.24), core.mix(bg, accent3, 0.04)), 0.035)
    layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    M = info["M"]
    if legacy_motif:
        _soft_glow(layer, _px(W * 0.50), _px(H * 0.12), _px(4.2), _px(3.0), accent3, 0.18, _px(1.7))
        _ring(layer, _px(W * 0.90), _px(H * 0.90), _px(2.2), accent, 0.022, 0.26)
        _ring(layer, _px(W * 0.90), _px(H * 0.90), _px(3.1), accent2, 0.016, 0.18)
        _ring(layer, _px(W * 0.08), _px(H * 0.10), _px(1.7), accent2, 0.02, 0.20)
        _dot_grid(layer, _px(W * 0.78), _px(H * 0.06), _px(W - 0.95), _px(H * 0.06 + 1.3), 0.32, 0.036, accent, 0.32)
    elif motif_draw:
        _draw_motif(layer, motif, theme, pal, W, H, region=(M * 0.55, H * 0.035, W - M * 0.55, H * 0.24))
        _draw_motif(layer, motif, theme, pal, W, H, region=(M * 0.55, H * 0.78, W - M * 0.55, H * 0.965))
    # 顶部/底部细线与居中短色条（功能性版式线，始终保留）
    d.line((_px(M), _px(1.42), _px(W - M), _px(1.42)), fill=_hex_rgba(theme.c("line"), 0.9),
           width=max(1, int(round(0.55 * PX_PER_PT))))
    d.rectangle((_px(W / 2.0 - 0.62), _px(1.37), _px(W / 2.0 + 0.62), _px(1.37 + 0.10)), fill=_hex_rgba(accent, 1.0))
    d.rectangle((_px(W / 2.0 - 0.90), _px(info["short_rule_y"]), _px(W / 2.0 + 0.90), _px(info["short_rule_y"] + 0.09)),
                fill=_hex_rgba(accent, 1.0))
    d.line((_px(M), _px(info["rule_y"]), _px(W - M), _px(info["rule_y"])), fill=_hex_rgba(theme.c("line"), 0.95),
           width=max(1, int(round(0.6 * PX_PER_PT))))
    d.rectangle((_px(W / 2.0 - 0.55), _px(info["rule_y"] - 0.022), _px(W / 2.0 + 0.55), _px(info["rule_y"] + 0.022)),
                fill=_hex_rgba(accent, 1.0))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


def _make_art_poster(theme, pal, W, H, Wpx, Hpx, info, has_image, out_path, decor=True, motif=None):
    """海报式封面：大字号 + 几何色块；配图时右侧满高照片，左侧纸面保留版式线。"""
    from PIL import Image, ImageDraw
    bg = pal["bg"]
    accent, accent2, accent3 = pal["accent"], pal["accent2"], pal["accent3"]
    legacy_motif = decor and motif in (None, "auto", "full", "rings")
    motif_draw = decor and motif not in (None, "auto", "full", "rings", "none", "off", "clean", False)
    M = info["M"]
    panel_x = info["panel_x"]
    if has_image:
        pw = int(round(panel_x * PX_PER_CM))
        base = _paper_finish(_grad_rgb(pw, Hpx, core.lighten(bg, 0.20), core.mix(bg, accent3, 0.05)), 0.035)
        layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
        layer.paste(base.convert("RGBA"), (0, 0))
        d = ImageDraw.Draw(layer)
        if legacy_motif:
            _soft_glow(layer, _px(panel_x * 0.82), _px(H * 0.16), _px(3.2), _px(2.8), accent3, 0.20, _px(1.4))
            _ring(layer, _px(panel_x * 0.82), _px(H * 0.14), _px(1.5), accent, 0.022, 0.32)
            _ring(layer, _px(panel_x * 0.82), _px(H * 0.14), _px(2.25), accent2, 0.016, 0.20)
            _dot_grid(layer, _px(panel_x * 0.56), _px(H * 0.78), _px(panel_x - 0.55), _px(H * 0.78 + 1.6), 0.32, 0.036, accent, 0.34)
        elif motif_draw:
            _draw_motif(layer, motif, theme, pal, W, H, region=(M + 0.2, 0.6, panel_x - 0.35, H - 1.3))
    else:
        img = _paper_finish(_grad_rgb(Wpx, Hpx, core.lighten(bg, 0.22), core.mix(bg, accent3, 0.06)), 0.04)
        layer = Image.new("RGBA", (Wpx, Hpx), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        # 右下大面积几何色块 + 圆与阶梯细线
        bx0, by0 = _px(W * 0.66), _px(H * 0.52)
        d.rectangle((bx0, by0, Wpx, _px(H * 0.90)), fill=_hex_rgba(accent, 0.92))
        cx, cy = _px(W * 0.66), _px(H * 0.52)
        d.ellipse((cx - _px(2.15), cy - _px(2.15), cx + _px(2.15), cy + _px(2.15)), fill=_hex_rgba(accent3, 0.90))
        d.ellipse((cx - _px(2.15), cy - _px(2.15), cx + _px(2.15), cy + _px(2.15)), outline=_hex_rgba(accent2, 0.50),
                  width=max(1, int(round(0.028 * PX_PER_CM))))
        if legacy_motif:
            _ring(layer, _px(W * 0.88), _px(H * 0.78), _px(1.5), core.mix(accent, "#FFFFFF", 0.4), 0.024, 0.36)
            _ring(layer, _px(W * 0.88), _px(H * 0.78), _px(2.35), core.mix(accent, "#FFFFFF", 0.4), 0.018, 0.24)
            _dot_grid(layer, _px(W * 0.70), _px(H * 0.665), _px(W - 0.85), _px(H * 0.665 + 1.25), 0.30, 0.036, core.mix(accent, "#FFFFFF", 0.55), 0.45)
        elif motif_draw:
            _draw_motif(layer, motif, theme, pal, W, H, region=(M + 0.2, 0.55, W * 0.64, H - 1.4))
    # 结构线：顶部粗色条、短色条、元信息分隔线
    d = ImageDraw.Draw(layer)
    d.rectangle((_px(M), _px(info["top_bar_y"]), _px(M + 1.55), _px(info["top_bar_y"] + 0.18)), fill=_hex_rgba(accent, 1.0))
    d.rectangle((_px(M), _px(info["short_rule_y"]), _px(M + 2.2), _px(info["short_rule_y"] + 0.12)), fill=_hex_rgba(accent, 1.0))
    d.line((_px(M), _px(info["rule_y"]), _px(info["rule_x1"]), _px(info["rule_y"])),
           fill=_hex_rgba(theme.c("line"), 0.95), width=max(1, int(round(0.65 * PX_PER_PT))))
    d.rectangle((_px(M), _px(info["rule_y"] - 0.028), _px(M + 1.15), _px(info["rule_y"] + 0.028)), fill=_hex_rgba(accent, 1.0))
    if has_image:
        d.rectangle((_px(panel_x), 0, _px(panel_x + 0.22), Hpx), fill=_hex_rgba(accent, 1.0))
        d.rectangle((_px(panel_x + 0.22), 0, _px(panel_x + 0.30), Hpx),
                    fill=_hex_rgba(core.mix(accent, "#111111", 0.28), 0.9))
        layer.save(out_path, "PNG", optimize=True)
        return out_path
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    img.save(out_path, "PNG", optimize=True)
    return out_path


# ---------------------------------------------------------------------------
# 正文图片 / 图标 / 统计卡数据整理
# ---------------------------------------------------------------------------
def prepare_body_image(src, out_dir, index, width_cm=None, max_height_cm=None, content_w_cm=16.8,
                       content_h_cm=24.0, radius=0, border=False, border_color=None, shadow=False, dpi=220):
    """把正文图片处理为带圆角/描边/柔和投影的透明 PNG（投影内置于画布，Word 与预览显示同一张图）。"""
    from PIL import Image, ImageOps, ImageDraw, ImageFilter
    src_p = Path(src)
    if not src_p.is_file():
        raise FileNotFoundError("image not found: %s" % src)
    im = Image.open(src_p)
    try:
        im.load()
    except Exception:
        pass
    if getattr(im, "is_animated", False):
        try:
            im.seek(0)
        except Exception:
            pass
    im = im.convert("RGB")
    iw, ih = im.size
    if iw <= 0 or ih <= 0:
        raise ValueError("invalid image size: %s" % src)
    w_cm = float(width_cm) if width_cm else min(content_w_cm, 15.5)
    w_cm = min(w_cm, content_w_cm)
    max_h = float(max_height_cm) if max_height_cm else min(content_h_cm * 0.56, 13.2)
    pad_cm = 0.28 if shadow else 0.0
    h_cm = w_cm * ih / float(iw) + 2.0 * pad_cm
    if h_cm > max_h:
        scale = max_h / h_cm
        w_cm *= scale
        h_cm *= scale
    pad_px = int(round(pad_cm / 2.54 * dpi))
    box_w_px = max(2 * pad_px + 8, int(round(w_cm / 2.54 * dpi)))
    box_h_px = max(2 * pad_px + 8, int(round(h_cm / 2.54 * dpi)))
    img_w = max(1, box_w_px - 2 * pad_px)
    img_h = max(1, box_h_px - 2 * pad_px)
    fitted = ImageOps.fit(im, (img_w, img_h), method=Image.LANCZOS)
    r = max(0, min(int(round(radius or 0)), img_w // 2, img_h // 2))
    mask = Image.new("L", (img_w, img_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img_w - 1, img_h - 1), radius=r, fill=255)
    canvas = Image.new("RGBA", (box_w_px, box_h_px), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("L", (box_w_px, box_h_px), 0)
        dy = int(round(pad_px * 0.30))
        ImageDraw.Draw(sh).rounded_rectangle((pad_px, pad_px + dy, pad_px + img_w - 1, pad_px + img_h - 1 + dy), radius=r, fill=110)
        sh = sh.filter(ImageFilter.GaussianBlur(max(1.0, pad_px * 0.62)))
        shadow_layer = Image.new("RGBA", (box_w_px, box_h_px), (0, 0, 0, 0))
        shadow_layer.putalpha(sh)
        canvas.alpha_composite(shadow_layer)
    fg = fitted.convert("RGBA")
    fg.putalpha(mask)
    canvas.alpha_composite(fg, (pad_px, pad_px))
    if border:
        d = ImageDraw.Draw(canvas)
        bc = border_color or "#D5CBBB"
        d.rounded_rectangle((pad_px, pad_px, pad_px + img_w - 1, pad_px + img_h - 1), radius=r,
                            outline=_hex_rgba(bc, 1.0), width=max(1, int(round(dpi / 220.0 * 1.6))))
    out_p = Path(out_dir) / ("image-%02d.png" % index)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, "PNG", optimize=True)
    return {"path": str(out_p), "width_cm": w_cm, "height_cm": h_cm}


def make_check_icon(out_dir, done, theme, accent=None, size_px=120):
    """生成圆形勾选图标（已完成：实心强调色 + 白色对勾；待办：空心圆环）。"""
    from PIL import Image, ImageDraw
    accent = resolve_tone(theme, accent) if accent else theme.c("accent")
    bg = theme.c("bg")
    img = Image.new("RGBA", (size_px, size_px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(size_px * 0.10)
    if done:
        d.ellipse((pad, pad, size_px - pad, size_px - pad), fill=_hex_rgba(accent, 1.0))
        pts = [(size_px * 0.30, size_px * 0.52), (size_px * 0.44, size_px * 0.66), (size_px * 0.71, size_px * 0.37)]
        w = max(2, int(size_px * 0.08))
        d.line(pts, fill=(255, 255, 255, 255), width=w, joint="curve")
        rr = w / 2.0
        for p in pts:
            d.ellipse((p[0] - rr, p[1] - rr, p[0] + rr, p[1] + rr), fill=(255, 255, 255, 255))
    else:
        w = max(2, int(size_px * 0.065))
        ring = core.mix(theme.c("muted"), bg, 0.22)
        d.ellipse((pad + w // 2, pad + w // 2, size_px - pad - w // 2, size_px - pad - w // 2), outline=_hex_rgba(ring, 1.0), width=w)
    p = Path(out_dir) / ("check-%s.png" % ("done" if done else "todo"))
    p.parent.mkdir(parents=True, exist_ok=True)
    img.save(p, "PNG", optimize=True)
    return str(p)


def normalize_stats(items):
    """统一 stats items 为 dict：value / label / delta / hint / tone。"""
    out = []
    for it in items or []:
        if isinstance(it, dict):
            out.append({
                "value": str(it.get("value", it.get("v", "")) if it.get("value", it.get("v", "")) is not None else ""),
                "label": str(it.get("label", it.get("l", "")) or ""),
                "delta": str(it.get("delta") or ""),
                "hint": str(it.get("hint") or ""),
                "tone": it.get("tone") or it.get("accent") or "",
            })
        elif isinstance(it, (tuple, list)):
            vals = list(it) + ["", "", "", ""]
            vals = [("" if v is None else str(v)) for v in vals]
            out.append({"value": vals[0], "label": vals[1], "delta": vals[2], "hint": vals[3], "tone": ""})
        else:
            out.append({"value": "" if it is None else str(it), "label": "", "delta": "", "hint": "", "tone": ""})
    return out


# ---------------------------------------------------------------------------
# 目录（TOC）近似渲染
# ---------------------------------------------------------------------------
def _seg(text, role="body", size=22.9, color="#111111", bold=False, italic=False, highlight=None,
         underline=False, strike=False, tracking=0.0):
    return {"t": str(text), "role": role, "size": float(size), "color": color, "bold": bool(bold),
            "italic": bool(italic), "highlight": highlight, "underline": bool(underline), "strike": bool(strike),
            "tracking": float(tracking)}


def _line_op(ops, lines, x, y, width, lh, align="left"):
    ops.append({"op": "rich", "x": float(x), "y": float(y), "width": float(width),
                "lines": [{"segs": ln["segs"], "indent": ln.get("indent", 0.0)} for ln in lines],
                "line_height": float(lh), "align": align})


def _single_op(ops, text, x, y, role="body", size_pt=9.0, color="#111111", bold=False, align="left", width=None,
               width_px=None, tracking=0.0, line_spacing=1.3, fb=None):
    size_px = px_pt(size_pt)
    lh = px_pt(line_height_pt(size_pt, line_spacing))
    seg = _seg(text, role=role, size=size_px, color=color, bold=bold, tracking=tracking * PX_PER_PT)
    if width_px is not None:
        w = width_px
    elif width is not None:
        w = width
    elif fb is not None:
        w = fb.measure(text, role, size_px, bold, False, tracking * PX_PER_PT) + 6.0
    else:
        w = max(20.0, len(str(text)) * size_px * 0.7 + 6.0)
    ops.append({"op": "rich", "x": float(x), "y": float(y), "width": float(w),
                "lines": [{"segs": [seg], "indent": 0.0}], "line_height": lh, "align": align})
    return lh


def layout_toc(cfg, theme, fb, toc_cfg, entries, warnings=None):
    """绘制目录页 ops（不依赖页码数值宽度）。返回 [ops_page, ...]。"""
    W = px_cm(cfg["page_w_cm"])
    H = px_cm(cfg["page_h_cm"])
    x0 = px_cm(cfg["margin_left"])
    x1 = W - px_cm(cfg["margin_right"])
    cw = x1 - x0
    top = px_cm(cfg["margin_top"])
    bottom = H - px_cm(cfg["margin_bottom"])
    ts = toc_style(theme)
    accent = theme.c("accent")
    dark = is_dark_theme(theme)
    code_bg = core.mix(theme.c("bg"), theme.c("ink"), 0.13 if dark else 0.075)
    link_col = theme.c("accent2") if core.contrast_ratio(theme.c("accent2"), theme.c("bg")) >= 3.0 else accent
    pages = [[]]
    ops = pages[0]
    y = top + px_cm(0.12)
    # 标题区
    ops.append({"op": "rect", "x": x0, "y": y, "w": px_cm(1.25), "h": px_cm(0.105), "fill": accent, "radius": px_cm(0.02)})
    y += px_cm(0.30)
    _single_op(ops, "CONTENTS", x0, y, "body", 8.0, accent, bold=True, tracking=1.9, line_spacing=1.2, fb=fb)
    y += px_pt(line_height_pt(8.0, 1.2)) + px_pt(2.0)
    _single_op(ops, toc_cfg.get("title") or "目录", x0, y, "display", 27.0, ts["title"], bold=True, line_spacing=1.22, fb=fb)
    y += px_pt(line_height_pt(27.0, 1.22)) + px_pt(11.0)
    ops.append({"op": "line", "x1": x0, "y1": y, "x2": x1, "y2": y, "color": ts["rule"], "width": max(1.0, px_pt(0.75))})
    y += px_pt(17.0)

    page_col = px_cm(1.25)
    first = True
    for entry in entries or []:
        level = int(entry.get("level", 1))
        if level == 1:
            size, role, bold, color, indent = 12.0, "display", True, ts["l1"], 0.0
            before = 0.0 if first else px_pt(11.0)
            psize, pcolor, pbold = 10.5, ts["page1"], True
        elif level == 2:
            size, role, bold, color, indent = 10.4, "body", False, ts["l2"], px_cm(0.58)
            before = px_pt(5.0)
            psize, pcolor, pbold = 9.4, ts["page"], False
        else:
            size, role, bold, color, indent = 9.4, "body", False, ts["l3"], px_cm(1.18)
            before = px_pt(2.5)
            psize, pcolor, pbold = 8.8, ts["page"], False
        max_w = cw - indent - page_col
        spans = []
        if entry.get("number") not in (None, ""):
            spans.append({"text": str(entry["number"]) + "   ", "emphasis": True, "bold": True})
        spans.extend(parse_inline(entry.get("text", "")))
        size_px = px_pt(size)
        lh = px_pt(line_height_pt(size, 1.38))
        lines = wrap_rich(fb, spans, max_w, role=role, size_px=size_px, color=color, bold=bold,
                          accent=accent, link_color=link_col, code_color=link_col, code_bg=code_bg)
        h = len(lines) * lh
        if pages[-1] and y + before + h + px_pt(12) > bottom + 0.5:
            pages.append([])
            ops = pages[-1]
            y = top + px_cm(0.12)
            before = 0.0
        y += before
        tx = x0 + indent
        for li, ln in enumerate(lines):
            ops.append({"op": "rich", "x": float(tx), "y": float(y), "width": float(max_w),
                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "left"})
            y += lh
        # 点线引导
        last_w = lines[-1]["width"] if lines else 0.0
        dots_x0 = tx + last_w + px_pt(7.0)
        dots_x1 = x1 - page_col - px_pt(7.0)
        if dots_x1 - dots_x0 > px_pt(6.0):
            step = px_cm(0.17)
            r = max(0.9, px_pt(0.72))
            xx = dots_x0
            while xx <= dots_x1:
                ops.append({"op": "ellipse", "x": xx - r, "y": y - lh * 0.56 - r, "w": 2 * r, "h": 2 * r, "fill": ts["leader"]})
                xx += step
        # 页码
        pseg = _seg(str(entry.get("page", "") if entry.get("page", "") is not None else ""), role=role, size=px_pt(psize),
                    color=pcolor, bold=pbold)
        ops.append({"op": "rich", "x": float(x1 - page_col), "y": float(y - lh), "width": float(page_col),
                    "lines": [{"segs": [pseg], "indent": 0.0}], "line_height": float(lh), "align": "right"})
        first = False

    # 域更新提示
    hint = toc_cfg.get("hint")
    if hint and not toc_cfg.get("static"):
        hint_spans = [{"text": "提示  ", "emphasis": True, "bold": True}] + parse_inline(hint)
        hsize = 7.8
        hpx = px_pt(hsize)
        hlh = px_pt(line_height_pt(hsize, 1.55))
        hlines = wrap_rich(fb, hint_spans, cw * 0.94, role="body", size_px=hpx, color=ts["hint"], bold=False,
                           accent=accent, link_color=link_col, code_color=link_col, code_bg=code_bg)
        hh = len(hlines) * hlh
        if pages[-1] and y + px_pt(20) + hh > bottom:
            pages.append([])
            ops = pages[-1]
            y = top + px_cm(0.2)
        else:
            y += px_pt(18.0)
        ops.append({"op": "line", "x1": x0, "y1": y, "x2": x1, "y2": y, "color": core.mix(theme.c("bg"), theme.c("line"), 0.85), "width": max(1.0, px_pt(0.55))})
        y += px_pt(8.0)
        _line_op(ops, hlines, x0, y, cw * 0.94, hlh, "left")
        y += hh
    return pages


# ---------------------------------------------------------------------------
# 分页器：把 blocks 近似排成 Word 页面 ops
# ---------------------------------------------------------------------------
AIGC_NOTICE_LEAD = "AI生成"
AIGC_NOTICE_TEXT = "｜本文件由 Guncat Office Studio 辅助生成，含人工智能生成内容；请在采用前核实关键信息与数据。"


class _Paginator:
    def __init__(self, cfg, theme, fb, blocks, cover_ctx=None, toc_cfg=None, toc_entries=None, warnings=None):
        self.cfg = cfg
        self.theme = theme
        self.fb = fb
        self.blocks = blocks
        self.warnings = warnings if warnings is not None else []
        self.W = px_cm(cfg["page_w_cm"])
        self.H = px_cm(cfg["page_h_cm"])
        self.x0 = px_cm(cfg["margin_left"])
        self.x1 = self.W - px_cm(cfg["margin_right"])
        self.cw = self.x1 - self.x0
        self.top = px_cm(cfg["margin_top"])
        self.bottom = self.H - px_cm(cfg["margin_bottom"])
        self.y = self.top
        self.pages = []
        self.cur = None
        self.page_map = {}
        self.toc_slot = None
        self.toc_cfg = toc_cfg or {}
        self.toc_entries = toc_entries or []
        bg = theme.c("bg")
        dark = is_dark_theme(theme)
        self.ink = theme.c("ink")
        self.muted = theme.c("muted")
        self.faint = theme.c("faint")
        self.line = theme.c("line")
        self.accent = theme.c("accent")
        self.accent_text = self.accent if core.contrast_ratio(self.accent, bg) >= 2.8 else (core.lighten(self.accent, 0.22) if dark else core.darken(self.accent, 0.22))
        self.link_col = theme.c("accent2") if core.contrast_ratio(theme.c("accent2"), bg) >= 3.0 else self.accent_text
        self.code_bg = core.mix(bg, self.ink, 0.14 if dark else 0.075)
        self.bg = bg
        self.dark = dark
        self.fb = fb
        self.base_size = float(cfg.get("body_size_pt", 11.0))
        self.base_ls = norm_line_spacing(cfg.get("body_line_spacing"), 1.55)
        self.base_after = norm_nonneg(cfg.get("body_space_after_pt"), 7.0)
        self.first_indent_chars = norm_nonneg(cfg.get("body_first_indent_chars"), 2.0)
        self.toc_n = 0
        if cover_ctx:
            self.pages.append({"kind": "cover", "ops": self._cover_ops(cover_ctx)})

    # -- 基础页面操作 -----------------------------------------------------
    def _page_no(self):
        return len(self.pages)

    def _has_content(self):
        return bool(self.cur is not None and self.cur["ops"])

    def _new_page(self, kind="body"):
        self.pages.append({"kind": kind, "ops": []})
        self.cur = self.pages[-1]
        self.y = self.top

    def _ensure_page(self, kind="body"):
        if self.cur is None:
            self._new_page(kind)

    def _cover_ops(self, ctx):
        ops = []
        for im in ctx.get("images", []):
            ops.append({"op": "image", "path": im["path"], "x": px_cm(im["x"]), "y": px_cm(im["y"]),
                        "w": px_cm(im["w"]), "h": px_cm(im["h"])})
        for el in ctx.get("texts", []):
            ops.append({"op": "rich", "x": px_cm(el["x"]), "y": px_cm(el["y"]), "width": px_cm(el["w"]),
                        "lines": el["lines"], "line_height": px_pt(el["line_height_pt"]), "align": el["align"]})
        return ops

    def _rich_op(self, spans, x, y, w, role, size_pt, color, bold=False, italic=False, align="left",
                 line_spacing=1.55, first_indent=0.0, accent=None, tracking=0.0):
        size_px = px_pt(size_pt)
        lh = px_pt(line_height_pt(size_pt, line_spacing))
        lines = wrap_rich(self.fb, spans, w, role=role, size_px=size_px, color=color, bold=bold, italic=italic,
                          accent=accent or self.accent_text, link_color=self.link_col, code_color=self.link_col,
                          code_bg=self.code_bg, first_indent=first_indent, tracking=px_pt(tracking))
        op = {"op": "rich", "x": float(x), "y": float(y), "width": float(w),
              "lines": [{"segs": ln["segs"], "indent": ln["indent"]} for ln in lines],
              "line_height": float(lh), "align": align}
        return op, lines, lh

    def _emit_lines_flow(self, lines, x, w, lh, align="left"):
        """按行流式输出；必要时跨页。假设 lines 已在整版宽度折行。"""
        n = len(lines)
        idx = 0
        while idx < n:
            if self.cur is None:
                self._new_page("body")
            avail = self.bottom - self.y
            fit = int(avail / lh + 1e-6)
            if fit <= 0:
                if self._has_content():
                    self._new_page("body")
                    continue
                fit = 1
            chunk = lines[idx:idx + fit]
            idx += len(chunk)
            self.cur["ops"].append({"op": "rich", "x": float(x), "y": float(self.y), "width": float(w),
                                    "lines": [{"segs": ln["segs"], "indent": ln.get("indent", 0.0)} for ln in chunk],
                                    "line_height": float(lh), "align": align})
            self.y += len(chunk) * lh
            if idx < n:
                self._new_page("body")

    def _caption_metrics(self, label, text, w, kind="figure"):
        """返回 (spans, lines, lh, height)。figure: 8.6pt 居中 muted；table: 9.2pt 左对齐 ink 粗体。"""
        if kind == "table":
            size, color, bold, ls, align = 9.3, self.ink, True, 1.42, "left"
        else:
            size, color, bold, ls, align = 8.6, self.muted, False, 1.45, "center"
        spans = ([{"text": str(label) + "  ", "emphasis": True, "bold": True}] if label else []) + parse_inline(text)
        if kind == "table":
            for sp in spans[(1 if label else 0):]:
                sp["bold"] = True
        size_px = px_pt(size)
        lh = px_pt(line_height_pt(size, ls))
        lines = wrap_rich(self.fb, spans, w, role="body", size_px=size_px, color=color, bold=bold,
                          accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        return spans, lines, lh, len(lines) * lh, align

    def _draw_caption(self, label, text, kind="figure"):
        _, lines, lh, h, align = self._caption_metrics(label, text, self.cw, kind)
        self._emit_lines_flow(lines, self.x0, self.cw, lh, align)
        return h

    def _draw_note_lines(self, text, align="left"):
        spans = parse_inline(text)
        op, lines, lh = self._rich_op(spans, self.x0, self.y, self.cw, "body", 7.9, self.faint,
                                      align=align, line_spacing=1.5)
        self._emit_lines_flow(lines, self.x0, self.cw, lh, align)
        return len(lines) * lh

    # -- 段落 / 标题 -------------------------------------------------------
    def _blk_p(self, idx, b):
        lead = b["type"] == "lead" or b.get("lead")
        text = b.get("text", "")
        size = float(b.get("size") or (13.2 if lead else self.base_size))
        color = b.get("color") or self.ink
        align = b.get("align") or "left"
        indent = b.get("indent")
        has_cjk = bool(_CN_RE.search(text))
        if indent is None:
            indent = (not lead) and align in ("left", "justify") and has_cjk
        first_indent_pt = norm_nonneg(b.get("first_indent_pt")) if b.get("first_indent_pt") is not None else (self.first_indent_chars * size if indent else 0.0)
        space_before = norm_nonneg(b.get("space_before_pt")) if b.get("space_before_pt") is not None else 0.0
        space_after = norm_nonneg(b.get("space_after_pt") if b.get("space_after_pt") is not None else (11.0 if lead else self.base_after))
        ls = norm_line_spacing(b.get("line_spacing") or (1.62 if lead else self.base_ls))
        spans = parse_inline(text)
        op, lines, lh = self._rich_op(spans, self.x0, self.y, self.cw, "body", size, color, align=align,
                                      line_spacing=ls, first_indent=px_pt(first_indent_pt))
        n = len(lines)
        self._ensure_page("body")
        at_top = not self._has_content()
        if not at_top:
            self.y += px_pt(space_before)
            if self.y + min(2, n) * lh > self.bottom + 0.5:
                self._new_page("body")
        self._emit_lines_flow(lines, self.x0, self.cw, lh, align)
        self.y += px_pt(space_after)

    def _blk_lead(self, idx, b):
        self._blk_p(idx, b)

    def _heading_room(self, need_px, min_next_px):
        """标题与后续内容保持同页（keep_with_next 近似）。返回是否另起一页。"""
        self._ensure_page("body")
        if self._has_content():
            if self.y + need_px + min_next_px > self.bottom + 0.5:
                self._new_page("body")
                return True
        return False

    def _blk_h1(self, idx, b):
        text = b.get("text", "")
        number = b.get("number")
        kicker = b.get("kicker")
        size = float(b.get("size") or 21.0)
        spans = []
        if number not in (None, ""):
            spans.append({"text": str(number) + "   ", "emphasis": True, "bold": True})
        spans.extend(parse_inline(text))
        lh = px_pt(line_height_pt(size, 1.22))
        size_px = px_pt(size)
        lines = wrap_rich(self.fb, spans, self.cw, role="display", size_px=size_px, color=self.ink, bold=True,
                          accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        title_h = len(lines) * lh
        kidx = None
        if kicker:
            kspans = [{"text": plain_text(kicker)}]
            kop, klines, klh = self._rich_op(kspans, self.x0, self.y, self.cw, "body", 8.6, self.accent_text, bold=True,
                                             line_spacing=1.2, tracking=1.3)
            kh = len(klines) * klh
        else:
            klines = []
            klh = 0.0
            kh = 0.0
        rule_gap = px_pt(8.0)
        rule_w = px_pt(1.15)
        after = px_pt(16.0)
        min_next = px_pt(line_height_pt(self.base_size, self.base_ls)) * 3.0
        need = kh + (px_pt(5.0) if kicker else 0.0) + title_h + rule_gap + rule_w
        self._heading_room(need, min_next)
        self.page_map[idx] = self._page_no()
        if kicker:
            self.cur["ops"].append(kop)
            self.y += kh + px_pt(5.0)
        for ln in lines:
            self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(self.cw),
                                    "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "left"})
            self.y += lh
        self.y += rule_gap
        self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": self.y, "x2": self.x1, "y2": self.y,
                                "color": self.accent, "width": max(1.0, rule_w)})
        self.y += rule_w + after

    def _blk_h2(self, idx, b):
        text = b.get("text", "")
        number = b.get("number")
        size = float(b.get("size") or 14.5)
        spans = []
        if number not in (None, ""):
            spans.append({"text": str(number) + "  ", "emphasis": True, "bold": True})
        spans.extend(parse_inline(text))
        tx = self.x0 + px_cm(0.34)
        w = self.cw - px_cm(0.34)
        size_px = px_pt(size)
        lh = px_pt(line_height_pt(size, 1.30))
        lines = wrap_rich(self.fb, spans, w, role="display", size_px=size_px, color=self.ink, bold=True,
                          accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        h = len(lines) * lh
        before = px_pt(19.0)
        after = px_pt(7.0)
        min_next = px_pt(line_height_pt(self.base_size, self.base_ls)) * 2.6
        self._ensure_page("body")
        if self._has_content():
            if self.y + before + h + min_next > self.bottom + 0.5:
                self._new_page("body")
            else:
                self.y += before
        self.page_map[idx] = self._page_no()
        bar_w = px_pt(2.7)
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": self.y + px_pt(1.2), "w": bar_w, "h": max(px_pt(4.0), h - px_pt(4.0)),
                                "fill": self.accent, "radius": max(1.0, bar_w * 0.45)})
        self._emit_lines_flow(lines, tx, w, lh, "left")
        self.y += after

    def _blk_h3(self, idx, b):
        text = b.get("text", "")
        size = float(b.get("size") or 11.6)
        color = self.theme.c("accent2")
        if core.contrast_ratio(color, self.bg) < 3.2:
            color = self.accent_text if core.contrast_ratio(self.accent_text, self.bg) >= 3.2 else self.ink
        spans = parse_inline(text)
        size_px = px_pt(size)
        lh = px_pt(line_height_pt(size, 1.34))
        lines = wrap_rich(self.fb, spans, self.cw, role="display", size_px=size_px, color=color, bold=True,
                          accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        h = len(lines) * lh
        before = px_pt(13.0)
        after = px_pt(4.0)
        min_next = px_pt(line_height_pt(self.base_size, self.base_ls)) * 1.8
        self._ensure_page("body")
        if self._has_content():
            if self.y + before + h + min_next > self.bottom + 0.5:
                self._new_page("body")
            else:
                self.y += before
        self.page_map[idx] = self._page_no()
        self._emit_lines_flow(lines, self.x0, self.cw, lh, "left")
        self.y += after

    # -- 引语 ---------------------------------------------------------------
    def _blk_quote(self, idx, b):
        qs = quote_style(self.theme)
        pad_x = px_cm(0.56)
        pad_t = px_cm(0.32)
        pad_b = px_cm(0.34)
        bar_w = px_pt(3.0)
        inner_x = self.x0 + pad_x + bar_w + px_pt(0.15)
        inner_w = self.cw - 2 * pad_x - bar_w - px_pt(0.15)
        mark_size = 26.0
        mark_lh = px_pt(line_height_pt(mark_size, 1.0))
        text = b.get("text", "")
        tsize = float(b.get("size") or 13.8)
        t_lh = px_pt(line_height_pt(tsize, 1.62))
        t_lines = wrap_rich(self.fb, parse_inline(text), inner_w, role="display", size_px=px_pt(tsize), color=qs["text"],
                            bold=False, accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        author = b.get("author") or ""
        source = b.get("source") or ""
        auth_txt = ""
        if author or source:
            auth_txt = "— " + str(author) + (("  ·  " + str(source)) if source else "")
        a_lh = px_pt(line_height_pt(9.2, 1.45))
        a_lines = []
        if auth_txt:
            a_lines = wrap_rich(self.fb, [{"text": auth_txt}], inner_w, role="body", size_px=px_pt(9.2), color=qs["author"], bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        total = pad_t + mark_lh + px_pt(0.5) + len(t_lines) * t_lh + ((px_pt(8.0) + len(a_lines) * a_lh) if a_lines else 0.0) + pad_b
        after = px_pt(12.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        y0 = self.y
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y0, "w": self.cw, "h": total, "fill": qs["bg"], "radius": 5.0})
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y0 + 4.0, "w": bar_w, "h": max(2.0, total - 8.0), "fill": qs["bar"], "radius": bar_w / 2.0})
        cy = y0 + pad_t
        mark_op = {"op": "rich", "x": float(inner_x), "y": float(cy), "width": float(inner_w),
                   "lines": [{"segs": [_seg("“", role="display", size=px_pt(mark_size), color=qs["mark"], bold=True)], "indent": 0.0}],
                   "line_height": float(mark_lh), "align": "left"}
        self.cur["ops"].append(mark_op)
        cy += mark_lh + px_pt(0.5)
        for ln in t_lines:
            self.cur["ops"].append({"op": "rich", "x": float(inner_x), "y": float(cy), "width": float(inner_w),
                                    "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(t_lh), "align": "left"})
            cy += t_lh
        if a_lines:
            cy += px_pt(8.0)
            for ln in a_lines:
                self.cur["ops"].append({"op": "rich", "x": float(inner_x), "y": float(cy), "width": float(inner_w),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(a_lh), "align": "right"})
                cy += a_lh
        self.y = y0 + total + after

    # -- Callout -------------------------------------------------------------
    def _blk_callout(self, idx, b):
        cs = callout_style(self.theme, b.get("tone", "accent"))
        pad_x = px_cm(0.48)
        pad_t = px_cm(0.30)
        pad_b = px_cm(0.32)
        bar_w = px_pt(3.0)
        inner_x = self.x0 + pad_x + bar_w + px_pt(0.10)
        inner_w = self.cw - 2 * pad_x - bar_w - px_pt(0.10)
        title = b.get("title") or ""
        icon = b.get("icon")
        symbol = CALLOUT_ICONS.get(str(icon).strip().lower(), "■") if icon else "■"
        tsize = 10.4
        t_lh = px_pt(line_height_pt(tsize, 1.35))
        t_lines = []
        if title:
            t_spans = [{"text": symbol + "   ", "emphasis": True, "bold": True}] + parse_inline(title)
            t_lines = wrap_rich(self.fb, t_spans, inner_w, role="body", size_px=px_pt(tsize), color=self.ink, bold=True,
                                accent=cs["title"], link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        t_h = len(t_lines) * t_lh
        text = b.get("text", "")
        if isinstance(text, (list, tuple)):
            text = "\n".join(str(x) for x in text)
        paras = [x for x in str(text).split("\n")]
        bsize = 9.8
        b_lh = px_pt(line_height_pt(bsize, 1.56))
        body_paras = []
        for para in paras:
            if para.strip() == "":
                continue
            blines = wrap_rich(self.fb, parse_inline(para), inner_w, role="body", size_px=px_pt(bsize), color=cs["body"], bold=False,
                               accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            body_paras.append(blines)
        body_h = sum(len(bl) * b_lh for bl in body_paras) + max(0, len(body_paras) - 1) * px_pt(4.0)
        total = pad_t + t_h + ((px_pt(5.0) + body_h) if body_paras and title else body_h) + pad_b
        after = px_pt(12.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        y0 = self.y
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y0, "w": self.cw, "h": total, "fill": cs["bg"], "radius": 5.0})
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y0 + 4.0, "w": bar_w, "h": max(2.0, total - 8.0), "fill": cs["bar"], "radius": bar_w / 2.0})
        cy = y0 + pad_t
        for ln in t_lines:
            self.cur["ops"].append({"op": "rich", "x": float(inner_x), "y": float(cy), "width": float(inner_w),
                                    "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(t_lh), "align": "left"})
            cy += t_lh
        if body_paras:
            if title:
                cy += px_pt(5.0)
            for pi, bl in enumerate(body_paras):
                if pi > 0:
                    cy += px_pt(4.0)
                for ln in bl:
                    self.cur["ops"].append({"op": "rich", "x": float(inner_x), "y": float(cy), "width": float(inner_w),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(b_lh), "align": "left"})
                    cy += b_lh
        self.y = y0 + total + after

    # -- 统计卡 ---------------------------------------------------------------
    def _blk_stats(self, idx, b):
        items = b.get("items") or []
        if not items:
            return
        n = len(items)
        columns = max(1, min(int(b.get("columns") or 3), n))
        rows = int(math.ceil(n / float(columns)))
        st = stats_style(self.theme, b.get("accent"))
        gap = px_cm(0.30)
        card_w = (self.cw - gap * (columns - 1)) / columns
        pad_x = px_cm(0.40)
        pad_t = px_cm(0.36)
        pad_b = px_cm(0.34)
        inner_w = card_w - 2 * pad_x
        lh_label = px_pt(line_height_pt(8.8, 1.42))
        lh_delta = px_pt(line_height_pt(8.5, 1.35))
        lh_hint = px_pt(line_height_pt(7.8, 1.42))
        cards = []
        for i, item in enumerate(items):
            value = item.get("value", "")
            vsize = fit_font_size(self.theme, value, inner_w / PX_PER_PT, "display", True, 27.0, 14.0)
            v_lines = wrap_rich(self.fb, [{"text": value}], inner_w, role="display", size_px=px_pt(vsize), color=st["value"], bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            v_lh = px_pt(line_height_pt(vsize, 1.18))
            label = item.get("label", "")
            l_lines = wrap_rich(self.fb, parse_inline(label), inner_w, role="body", size_px=px_pt(8.8), color=st["label"], bold=False,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if label else []
            delta = item.get("delta", "")
            d_color = st["delta"]
            if delta[:1] in ("+", "↑"):
                d_color = st["pos"]
            elif delta[:1] in ("-", "−", "↓"):
                d_color = st["neg"]
            d_lines = wrap_rich(self.fb, parse_inline(delta), inner_w, role="body", size_px=px_pt(8.5), color=d_color, bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if delta else []
            hint = item.get("hint", "")
            h_lines = wrap_rich(self.fb, parse_inline(hint), inner_w, role="body", size_px=px_pt(7.8), color=st["hint"], bold=False,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if hint else []
            ch = pad_t + len(v_lines) * v_lh
            if l_lines:
                ch += px_pt(3.0) + len(l_lines) * lh_label
            if d_lines:
                ch += px_pt(4.0) + len(d_lines) * lh_delta
            if h_lines:
                ch += px_pt(2.0) + len(h_lines) * lh_hint
            ch += pad_b
            tone = item.get("tone") or ""
            acc = resolve_tone(self.theme, tone) if tone else st["accents"][i % len(st["accents"])]
            cards.append({"v_lines": v_lines, "v_lh": v_lh, "l_lines": l_lines, "d_lines": d_lines, "h_lines": h_lines,
                          "ch": ch, "acc": acc})
        row_heights = []
        for r in range(rows):
            hs = [cards[r * columns + c]["ch"] for c in range(columns) if r * columns + c < n]
            row_heights.append(max(hs) if hs else 0.0)
        total = sum(row_heights) + gap * (rows - 1)
        after = px_pt(12.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        top0 = self.y
        y = top0
        for r in range(rows):
            row_h = row_heights[r]
            for c in range(columns):
                i = r * columns + c
                if i >= n:
                    break
                card = cards[i]
                x = self.x0 + c * (card_w + gap)
                self.cur["ops"].append({"op": "rect", "x": x, "y": y, "w": card_w, "h": row_h, "fill": st["card"], "outline": st["outline"], "width": 1.0, "radius": 5.0})
                self.cur["ops"].append({"op": "rect", "x": x + px_cm(0.26), "y": y + px_cm(0.015), "w": card_w - px_cm(0.52), "h": px_pt(2.6), "fill": card["acc"], "radius": 1.5})
                cy = y + pad_t
                for ln in card["v_lines"]:
                    self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(card["v_lh"]), "align": "left"})
                    cy += card["v_lh"]
                if card["l_lines"]:
                    cy += px_pt(3.0)
                    for ln in card["l_lines"]:
                        self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                                "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_label), "align": "left"})
                        cy += lh_label
                if card["d_lines"]:
                    cy += px_pt(4.0)
                    for ln in card["d_lines"]:
                        self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                                "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_delta), "align": "left"})
                        cy += lh_delta
                if card["h_lines"]:
                    cy += px_pt(2.0)
                    for ln in card["h_lines"]:
                        self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                                "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_hint), "align": "left"})
                        cy += lh_hint
            y += row_h + gap
        self.y = top0 + total
        note = b.get("note")
        if note:
            self.y += px_pt(1.0)
            self._draw_note_lines(note)
        self.y += after


    # -- 表格 ---------------------------------------------------------------
    def _blk_table(self, idx, b):
        headers_in = list(b.get("headers") or [])
        headers = [str(h.get("text", "")) if isinstance(h, dict) else ("" if h is None else str(h)) for h in headers_in]
        rows = [list(r) if isinstance(r, (list, tuple)) else [r] for r in (b.get("rows") or [])]
        ncols = len(headers)
        if ncols == 0:
            ncols = max([len(r) for r in rows] + [0])
        if ncols == 0:
            self.warnings.append("跳过空表格（无表头与数据）")
            return
        headers = headers + [""] * (ncols - len(headers))
        widths = list(b.get("col_widths_cm") or [])
        if len(widths) != ncols or sum(widths) <= 0:
            widths = [self.cw / PX_PER_CM / ncols] * ncols
        col_w = [px_cm(w) for w in widths]
        total_w = sum(col_w)
        if abs(total_w - self.cw) > 0.5:
            sc = self.cw / total_w
            col_w = [w * sc for w in col_w]
        xs = [self.x0]
        for w in col_w:
            xs.append(xs[-1] + w)
        variant = b.get("variant", "grid") or "grid"
        st = table_style(self.theme, variant, b.get("header_fill"), b.get("header_color"), bool(b.get("zebra")),
                         accent=b.get("accent"), border_color=b.get("border_color"), row_fill=b.get("row_fill"),
                         alt_fill=b.get("alt_fill"), text_color=b.get("text_color"))
        variant = st["variant"]
        fs = float(b.get("font_size") or 9.5)
        hfs = float(b.get("header_size") or max(8.8, fs - 0.2))
        pad_x_cm, pad_y_cm, pad_hy_cm = table_padding(b)
        pad_x = px_cm(pad_x_cm)
        pad_y = px_cm(pad_y_cm)
        pad_hy = px_cm(pad_hy_cm)
        tls = norm_line_spacing(b.get("line_spacing") or 1.38)
        lh = px_pt(line_height_pt(fs, tls))
        hlh = px_pt(line_height_pt(hfs, 1.32))
        align_param = b.get("align")
        align_cols = []
        for j in range(ncols):
            a = None
            if isinstance(align_param, (list, tuple)):
                a = align_param[j] if j < len(align_param) else None
            elif isinstance(align_param, str):
                a = align_param
            if not a:
                a = "right" if _col_is_numeric(rows, j) else "left"
            align_cols.append(_norm_align(a))

        # 表头单元格
        hcells = []
        for j in range(ncols):
            hspans = parse_inline(headers[j])
            hl = wrap_rich(self.fb, hspans, max(8.0, col_w[j] - 2 * pad_x), role="body", size_px=px_pt(hfs),
                           color=st["header_fg"], bold=True, accent=st["header_fg"], link_color=st["header_fg"],
                           code_color=st["header_fg"], code_bg=st["header_bg"] or self.code_bg)
            hcells.append(hl)
        header_h = max([len(c) * hlh + 2 * pad_hy for c in hcells] + [px_cm(0.82)])

        # 数据单元格（支持 colspan / rowspan）
        nrows = len(rows)
        grid = {}
        covered = set()
        has_rowspan = False
        for r in range(nrows):
            row = rows[r]
            raw_idx = 0
            for c in range(ncols):
                if (r, c) in covered:
                    continue
                if raw_idx >= len(row):
                    continue
                raw = row[raw_idx]
                raw_idx += 1
                if isinstance(raw, dict):
                    tv = raw.get("text", raw.get("v", ""))
                    text = "" if tv is None else str(tv)
                    cs = max(1, min(int(raw.get("colspan", 1) or 1), ncols - c))
                    rs = max(1, min(int(raw.get("rowspan", 1) or 1), nrows - r))
                    ccol = raw.get("color")
                    cfill = raw.get("fill")
                    cbold = bool(raw.get("bold", False))
                    calign = raw.get("align")
                else:
                    text = "" if raw is None else str(raw)
                    cs = rs = 1
                    ccol = cfill = calign = None
                    cbold = False
                if rs > 1:
                    has_rowspan = True
                for rr in range(r, r + rs):
                    for cc in range(c, c + cs):
                        if (rr, cc) != (r, c):
                            covered.add((rr, cc))
                grid[(r, c)] = {"r": r, "c": c, "cs": cs, "rs": rs, "text": text, "color": ccol, "fill": cfill,
                                "bold": cbold, "align": calign}

        row_h = [px_cm(0.72)] * nrows
        cells = []
        for key in sorted(grid.keys()):
            cell = grid[key]
            r, c, cs, rs = cell["r"], cell["c"], cell["cs"], cell["rs"]
            span_w = sum(col_w[c:c + cs])
            inner_w = max(8.0, span_w - 2 * pad_x)
            a = _norm_align(cell["align"] or align_cols[c])
            col = cell["color"] or st.get("text") or self.ink
            bold = bool(cell["bold"] or (b.get("first_col_bold") and c == 0))
            lines = wrap_rich(self.fb, parse_inline(cell["text"]), inner_w, role="body", size_px=px_pt(fs), color=col,
                              bold=bold, accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            ch = len(lines) * lh + 2 * pad_y
            cell.update({"lines": lines, "align": a, "color": col, "bold": bold, "ch": ch})
            cells.append(cell)
            if rs == 1 and ch > row_h[r]:
                row_h[r] = ch
        for cell in cells:
            if cell["rs"] > 1:
                r = cell["r"]
                span_h = sum(row_h[r:r + cell["rs"]])
                if cell["ch"] > span_h:
                    row_h[r + cell["rs"] - 1] += cell["ch"] - span_h
        table_h = header_h + sum(row_h)

        caption = b.get("caption")
        cap_label = b.get("caption_label") or ""
        note = b.get("note")
        cap_lines = []
        cap_lh = 0.0
        cap_h = 0.0
        cap_align = "left"
        if caption:
            _, cap_lines, cap_lh, cap_h, cap_align = self._caption_metrics(cap_label, caption, self.cw, "table")
        gap_cap = px_pt(9.0) if caption else 0.0
        after = px_pt(12.0)
        self._ensure_page("body")
        table_fits = table_h <= (self.bottom - self.top) - px_pt(2.0)
        if caption:
            if self._has_content() and self.y + px_pt(4.0) + cap_h + gap_cap + header_h + (row_h[0] if nrows else 0.0) > self.bottom + 0.5:
                self._new_page("body")
            self.y += px_pt(4.0)
            for ln in cap_lines:
                self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(self.cw),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(cap_lh), "align": cap_align})
                self.y += cap_lh
            self.y += gap_cap
        else:
            if self._has_content() and self.y + header_h + (row_h[0] if nrows else 0.0) + after > self.bottom + 0.5 and table_fits:
                self._new_page("body")
        if has_rowspan and table_fits and self._has_content() and self.y + table_h + after > self.bottom + 0.5:
            self._new_page("body")

        def draw_header(y):
            if st["header_bg"]:
                self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y, "w": self.cw, "h": header_h, "fill": st["header_bg"]})
            for j, hlines in enumerate(hcells):
                th = len(hlines) * hlh
                ty = y + (header_h - th) / 2.0
                for ln in hlines:
                    self.cur["ops"].append({"op": "rich", "x": float(xs[j] + pad_x), "y": float(ty), "width": float(col_w[j] - 2 * pad_x),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(hlh), "align": align_cols[j]})
                    ty += hlh

        def draw_row(r, y):
            rh = row_h[r]
            if st.get("alt_bg") and r % 2 == 1:
                self.cur["ops"].append({"op": "rect", "x": self.x0, "y": y, "w": self.cw, "h": rh, "fill": st["alt_bg"]})
            # 单元格自定义底色
            for cell in cells:
                if cell["fill"] is not None and cell["r"] <= r < cell["r"] + cell["rs"]:
                    if r == cell["r"] or True:
                        yy = sum(row_h[cell["r"]:r]) + y
                        self.cur["ops"].append({"op": "rect", "x": float(xs[cell["c"]]), "y": float(yy), "w": float(sum(col_w[cell["c"]:cell["c"] + cell["cs"]])),
                                                "h": float(sum(row_h[r:cell["r"] + cell["rs"]])), "fill": hexc(cell["fill"])})
            for cell in cells:
                if cell["r"] != r:
                    continue
                span_w = sum(col_w[cell["c"]:cell["c"] + cell["cs"]])
                content_h = len(cell["lines"]) * lh
                span_h = sum(row_h[r:r + cell["rs"]])
                ty = y + (span_h - content_h) / 2.0
                for ln in cell["lines"]:
                    self.cur["ops"].append({"op": "rich", "x": float(xs[cell["c"]] + pad_x), "y": float(ty), "width": float(span_w - 2 * pad_x),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": cell["align"]})
                    ty += lh

        thin = max(1.0, round(px_pt(0.55) * 2) / 2.0)
        start_row = 0
        first_chunk = True
        while start_row < nrows or (nrows == 0 and first_chunk):
            if self._has_content() and self.y + header_h + (row_h[start_row] if nrows else 0.0) > self.bottom + 0.5 and table_fits:
                self._new_page("body")
            chunk_top = self.y
            draw_header(chunk_top)
            self.y += header_h
            r = start_row
            if nrows == 0:
                self.y += px_cm(0.10)
            while r < nrows:
                rh = row_h[r]
                if self.y + rh > self.bottom + 0.5 and r > start_row:
                    break
                if self.y + rh > self.bottom + 0.5 and r == start_row and self._has_content() and rh <= (self.bottom - self.top - header_h):
                    # 当前页放不下首行：退回表头并换页（由外层处理）
                    stuck = True
                    break
                draw_row(r, chunk_top + header_h + sum(row_h[start_row:r]))
                self.y += rh
                r += 1
            else:
                stuck = False
            if r == start_row and nrows > 0:
                if self._has_content() and not first_chunk:
                    self.warnings.append("表格第 %d 行过高，已尽量绘制" % (start_row + 1))
                if not self._has_content() or (self.y + row_h[start_row] > self.bottom + 0.5 and self.y <= self.top + header_h + 1):
                    self.warnings.append("表格第 %d 行高于可用版心，预览中可能超出页面" % (start_row + 1))
                draw_row(start_row, self.y)
                self.y += row_h[start_row]
                r = start_row + 1
            chunk_bottom = self.y
            # 边框/线条
            last_chunk = r >= nrows
            if variant == "three-line":
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": chunk_top, "x2": self.x1, "y2": chunk_top, "color": st["top"], "width": max(1.0, px_pt(2.0))})
                y_hb = chunk_top + header_h
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": y_hb, "x2": self.x1, "y2": y_hb, "color": st["header_bottom"], "width": max(1.0, px_pt(0.95))})
                if last_chunk:
                    self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": chunk_bottom, "x2": self.x1, "y2": chunk_bottom, "color": st["bottom"], "width": max(1.0, px_pt(2.0))})
            elif variant == "lines":
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": chunk_top, "x2": self.x1, "y2": chunk_top, "color": st["top"], "width": thin})
                y_hb = chunk_top + header_h
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": y_hb, "x2": self.x1, "y2": y_hb, "color": st["inside_h"], "width": thin})
                yy = y_hb
                for rr in range(start_row, r):
                    yy += row_h[rr]
                    self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": yy, "x2": self.x1, "y2": yy, "color": st["inside_h"], "width": thin})
                for xx in xs[1:-1]:
                    self.cur["ops"].append({"op": "line", "x1": xx, "y1": chunk_top, "x2": xx, "y2": chunk_bottom, "color": st["inside_v"], "width": thin})
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": chunk_top, "x2": self.x0, "y2": chunk_bottom, "color": st["outer"], "width": thin})
                self.cur["ops"].append({"op": "line", "x1": self.x1, "y1": chunk_top, "x2": self.x1, "y2": chunk_bottom, "color": st["outer"], "width": thin})
                if last_chunk:
                    self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": chunk_bottom, "x2": self.x1, "y2": chunk_bottom, "color": st["bottom"], "width": thin})
            elif variant == "minimal":
                y_hb = chunk_top + header_h
                self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": y_hb, "x2": self.x1, "y2": y_hb, "color": st["header_bottom"], "width": max(1.0, px_pt(1.4))})
                yy = y_hb
                for rr in range(start_row, r):
                    yy += row_h[rr]
                    if rr < r - 1 or not last_chunk:
                        self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": yy, "x2": self.x1, "y2": yy, "color": st["inside_h"], "width": thin})
            else:  # grid / striped
                yy = chunk_top + header_h
                for rr in range(start_row, r):
                    yy += row_h[rr]
                    if rr < r - 1 or not last_chunk:
                        self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": yy, "x2": self.x1, "y2": yy, "color": st["inside_h"], "width": thin})
            first_chunk = False
            if last_chunk:
                break
            self._new_page("body")
            start_row = r
        self.y += px_pt(5.0)
        if note:
            self._draw_note_lines(note)
        self.y += after

    # -- 步骤 / 时间线 / 清单 ---------------------------------------------------
    def _blk_steps(self, idx, b):
        items = b.get("items") or []
        if not items:
            return
        norm = []
        for it in items:
            if isinstance(it, dict):
                norm.append({"title": str(it.get("title", it.get("name", "")) or ""), "text": str(it.get("text", it.get("detail", it.get("desc", ""))) or "")})
            elif isinstance(it, (tuple, list)):
                vals = [("" if v is None else str(v)) for v in it] + ["", ""]
                norm.append({"title": vals[0], "text": vals[1]})
            else:
                norm.append({"title": "" if it is None else str(it), "text": ""})
        st = steps_style(self.theme)
        num_w = px_cm(1.16)
        gap_after = px_cm(0.32)
        x_line = self.x0 + num_w
        content_x = x_line + gap_after
        content_w = self.x1 - content_x
        num_size = 15.0
        lh_num = px_pt(line_height_pt(num_size, 1.25))
        lh_t = px_pt(line_height_pt(10.6, 1.40))
        lh_x = px_pt(line_height_pt(9.7, 1.56))
        start = int(b.get("start") or 1)
        rows = []
        for i, it in enumerate(norm):
            num_txt = "%02d" % (start + i)
            t_lines = wrap_rich(self.fb, parse_inline(it["title"]), content_w, role="body", size_px=px_pt(10.6), color=st["title"], bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["title"] else []
            x_lines = wrap_rich(self.fb, parse_inline(it["text"]), content_w, role="body", size_px=px_pt(9.7), color=st["text"], bold=False,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["text"] else []
            h_t = len(t_lines) * lh_t
            h_x = len(x_lines) * lh_x
            content_h = h_t + ((px_pt(3.0) + h_x) if x_lines else 0.0)
            row_h_i = max(lh_num, content_h)
            rows.append({"num": num_txt, "t_lines": t_lines, "x_lines": x_lines, "content_h": content_h, "h": row_h_i})
        row_gap = px_cm(0.28)
        total = sum(r["h"] for r in rows) + row_gap * (len(rows) - 1)
        after = px_pt(12.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        y0 = self.y
        yy = y0
        rail_w = max(1.0, px_pt(0.9))
        for r in rows:
            self.cur["ops"].append({"op": "line", "x1": x_line, "y1": yy, "x2": x_line, "y2": yy + r["h"], "color": st["rail"], "width": rail_w})
            self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(yy), "width": float(num_w - px_cm(0.14)),
                                    "lines": [{"segs": [_seg(r["num"], role="display", size=px_pt(num_size), color=st["num"], bold=True)], "indent": 0.0}],
                                    "line_height": float(lh_num), "align": "right"})
            cy = yy
            for ln in r["t_lines"]:
                self.cur["ops"].append({"op": "rich", "x": float(content_x), "y": float(cy), "width": float(content_w),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_t), "align": "left"})
                cy += lh_t
            if r["x_lines"]:
                cy += px_pt(3.0)
                for ln in r["x_lines"]:
                    self.cur["ops"].append({"op": "rich", "x": float(content_x), "y": float(cy), "width": float(content_w),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_x), "align": "left"})
                    cy += lh_x
            yy += r["h"] + row_gap
        self.y = y0 + total + after

    def _blk_timeline(self, idx, b):
        items = b.get("items") or []
        if not items:
            return
        norm = []
        for it in items:
            if isinstance(it, dict):
                date = it.get("date", it.get("year", it.get("time", it.get("phase", it.get("label", "")))))
                norm.append({"date": str(date if date is not None else ""), "title": str(it.get("title", "") or ""),
                             "text": str(it.get("text", it.get("detail", it.get("desc", ""))) or "")})
            elif isinstance(it, (tuple, list)):
                vals = [("" if v is None else str(v)) for v in it] + ["", ""]
                norm.append({"date": vals[0], "title": vals[1], "text": vals[2] if len(it) > 2 else ""})
            else:
                norm.append({"date": "", "title": "" if it is None else str(it), "text": ""})
        ts = timeline_style(self.theme)
        date_w = px_cm(2.75)
        gap = px_cm(0.34)
        date_max_w = date_w - gap
        card_x = self.x0 + date_w
        card_w = self.x1 - card_x
        pad_l = px_cm(0.38)
        pad_r = px_cm(0.36)
        pad_t = px_cm(0.26)
        pad_b = px_cm(0.28)
        lh_d = px_pt(line_height_pt(11.2, 1.34))
        lh_t = px_pt(line_height_pt(10.4, 1.42))
        lh_x = px_pt(line_height_pt(9.3, 1.54))
        rows = []
        for it in norm:
            d_lines = wrap_rich(self.fb, [{"text": it["date"]}], date_max_w, role="display", size_px=px_pt(11.2), color=ts["date"], bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["date"] else []
            t_lines = wrap_rich(self.fb, parse_inline(it["title"]), card_w - pad_l - pad_r, role="body", size_px=px_pt(10.4), color=ts["title"], bold=True,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["title"] else []
            x_lines = wrap_rich(self.fb, parse_inline(it["text"]), card_w - pad_l - pad_r, role="body", size_px=px_pt(9.3), color=ts["text"], bold=False,
                                accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["text"] else []
            inner_h = len(t_lines) * lh_t + (px_pt(3.0) + len(x_lines) * lh_x if x_lines else 0.0)
            card_h = pad_t + inner_h + pad_b
            date_h = len(d_lines) * lh_d
            row_h = max(card_h, date_h)
            rows.append({"d_lines": d_lines, "t_lines": t_lines, "x_lines": x_lines, "card_h": card_h, "h": row_h})
        gap_y = px_cm(0.26)
        total = sum(r["h"] for r in rows) + gap_y * (len(rows) - 1)
        after = px_pt(12.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        y0 = self.y
        yy = y0
        for r in rows:
            # 日期
            cy = yy + px_cm(0.03)
            for ln in r["d_lines"]:
                self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(cy), "width": float(date_max_w),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_d), "align": "right"})
                cy += lh_d
            # 卡片
            self.cur["ops"].append({"op": "rect", "x": card_x, "y": yy, "w": card_w, "h": r["card_h"], "fill": ts["card"], "outline": ts["outline"], "width": 1.0, "radius": 5.0})
            bar_w = px_pt(2.8)
            self.cur["ops"].append({"op": "rect", "x": card_x, "y": yy + 3.0, "w": bar_w, "h": max(2.0, r["card_h"] - 6.0), "fill": ts["bar"], "radius": bar_w / 2.0})
            cy = yy + pad_t
            for ln in r["t_lines"]:
                self.cur["ops"].append({"op": "rich", "x": float(card_x + pad_l), "y": float(cy), "width": float(card_w - pad_l - pad_r),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_t), "align": "left"})
                cy += lh_t
            if r["x_lines"]:
                cy += px_pt(3.0)
                for ln in r["x_lines"]:
                    self.cur["ops"].append({"op": "rich", "x": float(card_x + pad_l), "y": float(cy), "width": float(card_w - pad_l - pad_r),
                                            "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh_x), "align": "left"})
                    cy += lh_x
            yy += r["h"] + gap_y
        self.y = y0 + total + after

    def _blk_checklist(self, idx, b):
        items = b.get("items") or []
        if not items:
            return
        norm = []
        for it in items:
            if isinstance(it, dict):
                done = bool(it.get("done", it.get("checked", False)))
                text = str(it.get("text", it.get("label", "")) or "")
            elif isinstance(it, (tuple, list)):
                text = str(it[0]) if len(it) > 0 and it[0] is not None else ""
                done = bool(it[1]) if len(it) > 1 else False
            else:
                text = "" if it is None else str(it)
                done = False
            norm.append({"text": text, "done": done})
        icons = b.get("_icons") or {}
        icon_px = px_cm(0.37)
        text_x = self.x0 + px_cm(0.60)
        text_w = self.x1 - text_x
        size = 10.2
        lh = px_pt(line_height_pt(size, 1.52))
        rows = []
        for it in norm:
            spans = parse_inline(it["text"])
            if it["done"]:
                for sp in spans:
                    pass
            lines = wrap_rich(self.fb, spans, text_w, role="body", size_px=px_pt(size), color=self.ink, bold=False,
                              accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            rows.append({"lines": lines, "done": it["done"], "h": len(lines) * lh})
        gap = px_pt(6.5)
        total = sum(r["h"] for r in rows) + gap * (len(rows) - 1)
        after = px_pt(10.0)
        self._ensure_page("body")
        if self._has_content() and self.y + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
        y0 = self.y
        yy = y0
        for r in rows:
            icon_path = icons.get("done" if r["done"] else "todo")
            if icon_path:
                iy = yy + max(0.0, (lh - icon_px) / 2.0)
                self.cur["ops"].append({"op": "image", "path": icon_path, "x": self.x0 + px_cm(0.04), "y": iy, "w": icon_px, "h": icon_px})
            else:
                self.cur["ops"].append({"op": "ellipse", "x": self.x0 + px_cm(0.07), "y": yy + lh / 2.0 - icon_px / 2.0, "w": icon_px, "h": icon_px,
                                        "fill": self.accent if r["done"] else None, "outline": None if r["done"] else self.muted, "width": 1.2})
            cy = yy
            for ln in r["lines"]:
                self.cur["ops"].append({"op": "rich", "x": float(text_x), "y": float(cy), "width": float(text_w),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "left"})
                cy += lh
            yy += r["h"] + gap
        self.y = y0 + total + after

    def _blk_bullets(self, idx, b):
        items = b.get("items") or []
        if not items:
            return
        numbered = bool(b.get("numbered"))
        start = int(b.get("start") or 1)
        size = float(b.get("size") or 10.6)
        ls = norm_line_spacing(b.get("line_spacing") or 1.55)
        lh = px_pt(line_height_pt(size, ls))
        color = b.get("color") or self.ink
        prefix_w = px_cm(0.72) if numbered else px_cm(0.52)
        text_x = self.x0 + prefix_w
        text_w = self.x1 - text_x
        after = px_pt(9.0)
        self._ensure_page("body")
        for i, it in enumerate(items):
            text = it.get("text", "") if isinstance(it, dict) else str(it)
            prefix = ("%02d" % (start + i)) if numbered else "•"
            spans = parse_inline(text)
            lines = wrap_rich(self.fb, spans, text_w, role="body", size_px=px_pt(size), color=color, bold=False,
                              accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            h = len(lines) * lh
            before = px_pt(4.0) if i > 0 else 0.0
            if self._has_content() and self.y + before + min(2, len(lines)) * lh > self.bottom + 0.5:
                self._new_page("body")
                before = 0.0
            elif i > 0:
                self.y += before
            self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(prefix_w),
                                    "lines": [{"segs": [_seg(prefix, role="display" if numbered else "body", size=px_pt(size if not numbered else size - 1.2), color=self.accent_text, bold=True)], "indent": 0.0}],
                                    "line_height": float(lh), "align": "left"})
            self._emit_lines_flow(lines, text_x, text_w, lh, "left")
        self.y += after

    # -- 代码 / 分隔线 / 参考资料 ------------------------------------------------
    def _blk_code(self, idx, b):
        cs = code_style(self.theme)
        text = str(b.get("text", "") or "").replace("\r\n", "\n").replace("\r", "\n")
        lang = str(b.get("lang", "") or "")
        pad_x = px_cm(0.44)
        pad_y = px_cm(0.36)
        x = self.x0
        inner_w = self.cw - 2 * pad_x
        size = float(b.get("size") or 8.6)
        lh = px_pt(line_height_pt(size, 1.48))
        char_w = self.fb.measure("M", "mono", px_pt(size), False, False, 0.0)
        max_chars = max(8, int(inner_w / max(1.0, char_w)))
        raw_lines = [ln.replace("\t", "    ") for ln in text.rstrip("\n").split("\n")]
        wrapped = []
        for line in raw_lines:
            if line == "":
                wrapped.append("")
            else:
                for st in range(0, len(line), max_chars):
                    wrapped.append(line[st:st + max_chars])
        if not wrapped:
            wrapped = [""]
        long_lines = any(len(ln) > max_chars for ln in raw_lines)
        if long_lines:
            self.warnings.append("代码块存在超宽行，预览按字符折行；Word 中按面板宽度自动换行")
        lang_lh = px_pt(line_height_pt(7.6, 1.25)) + px_pt(4.0) if lang else 0.0
        after = px_pt(12.0)
        self._ensure_page("body")
        i = 0
        while i < len(wrapped):
            if self._has_content() and self.y + 2 * pad_y + lang_lh + lh + after > self.bottom + 0.5:
                self._new_page("body")
            avail = self.bottom - self.y
            fit = int((avail - 2 * pad_y - lang_lh) / lh + 1e-6)
            if fit <= 0:
                if self._has_content():
                    self._new_page("body")
                    continue
                fit = 1
            chunk = wrapped[i:i + fit]
            i += len(chunk)
            panel_h = 2 * pad_y + lang_lh + len(chunk) * lh
            self.cur["ops"].append({"op": "rect", "x": x, "y": self.y, "w": self.cw, "h": panel_h, "fill": cs["bg"], "radius": 5.0})
            cy = self.y + pad_y
            if lang:
                self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                        "lines": [{"segs": [_seg(lang.upper(), role="body", size=px_pt(7.6), color=cs["lang"], bold=True, tracking=1.2 * PX_PER_PT)], "indent": 0.0}],
                                        "line_height": float(px_pt(line_height_pt(7.6, 1.25))), "align": "left"})
                cy += lang_lh
            for line in chunk:
                self.cur["ops"].append({"op": "rich", "x": float(x + pad_x), "y": float(cy), "width": float(inner_w),
                                        "lines": [{"segs": [_seg(line, role="mono", size=px_pt(size), color=cs["fg"], bold=False)], "indent": 0.0}],
                                        "line_height": float(lh), "align": "left"})
                cy += lh
            self.y += panel_h
            if i < len(wrapped):
                self._new_page("body")
        self.y += after

    def _blk_divider(self, idx, b):
        label = b.get("label") or ""
        hair = core.mix(self.bg, self.line, 0.92)
        after = px_pt(14.0)
        self._ensure_page("body")
        if label:
            spans = parse_inline(label)
            op, lines, lh = self._rich_op(spans, self.x0, self.y, self.cw, "body", 8.0, self.accent_text, bold=True,
                                          align="center", line_spacing=1.35, tracking=1.2)
            if self._has_content() and self.y + px_pt(6.0) + len(lines) * lh + px_pt(8.0) + px_pt(1.0) > self.bottom + 0.5:
                self._new_page("body")
            elif self._has_content():
                self.y += px_pt(6.0)
            for ln in lines:
                self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(self.cw),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "center"})
                self.y += lh
            self.y += px_pt(8.0)
            self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": self.y, "x2": self.x1, "y2": self.y, "color": hair, "width": max(1.0, px_pt(0.6))})
            self.y += px_pt(0.6) + after
        else:
            if self._has_content():
                self.y += px_pt(10.0)
            if self._has_content() and self.y + px_pt(1.0) + after > self.bottom + 0.5:
                self._new_page("body")
            self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": self.y, "x2": self.x1, "y2": self.y, "color": hair, "width": max(1.0, px_pt(0.65))})
            self.y += px_pt(0.65) + after

    def _blk_references(self, idx, b):
        items = b.get("items") or []
        title = b.get("title") or "参考资料"
        rs = reference_style(self.theme)
        if self._has_content():
            self.y += px_pt(6.0)
        t_size = 16.0
        t_lh = px_pt(line_height_pt(t_size, 1.25))
        t_lines = wrap_rich(self.fb, parse_inline(title), self.cw - px_cm(0.34), role="display", size_px=px_pt(t_size), color=rs["title"], bold=True,
                            accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        t_h = len(t_lines) * t_lh
        first_lines_h = 0.0
        if items:
            first_lines_h = px_pt(line_height_pt(8.9, 1.56)) * 2
        need = t_h + px_pt(8.0) + px_pt(0.8) + px_pt(11.0) + first_lines_h
        if self._has_content() and self.y + need > self.bottom + 0.5 and need <= (self.bottom - self.top):
            self._new_page("body")
        # 标题 + 强调竖条
        bar_w = px_pt(3.0)
        self.cur["ops"].append({"op": "rect", "x": self.x0, "y": self.y + px_pt(1.0), "w": bar_w, "h": max(4.0, t_h - px_pt(2.0)), "fill": rs["rule"], "radius": bar_w / 2.0})
        tx = self.x0 + px_cm(0.34)
        for ln in t_lines:
            self.cur["ops"].append({"op": "rich", "x": float(tx), "y": float(self.y), "width": float(self.cw - px_cm(0.34)),
                                    "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(t_lh), "align": "left"})
            self.y += t_lh
        self.y += px_pt(8.0)
        self.cur["ops"].append({"op": "line", "x1": self.x0, "y1": self.y, "x2": self.x1, "y2": self.y, "color": core.mix(self.bg, self.line, 0.95), "width": max(1.0, px_pt(0.6))})
        self.y += px_pt(11.0)
        num_w = px_cm(0.68)
        text_x = self.x0 + num_w
        text_w = self.x1 - text_x
        size = 8.9
        lh = px_pt(line_height_pt(size, 1.56))
        for i, it in enumerate(items):
            if isinstance(it, dict):
                text = str(it.get("text", it.get("title", "")) or "")
                url = str(it.get("url", "") or "")
            else:
                text = "" if it is None else str(it)
                url = ""
            spans = parse_inline(text)
            if url and url not in text:
                spans.append({"text": "  ", "bold": False, "italic": False, "emphasis": False, "code": False, "link": False, "url": ""})
                spans.append({"text": url, "bold": False, "italic": False, "emphasis": False, "code": False, "link": True, "url": url})
            lines = wrap_rich(self.fb, spans, text_w, role="body", size_px=px_pt(size), color=rs["text"], bold=False,
                              accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            h = len(lines) * lh
            before = px_pt(5.0) if i > 0 else 0.0
            if self._has_content() and self.y + before + min(2, len(lines)) * lh > self.bottom + 0.5:
                self._new_page("body")
                before = 0.0
            elif i > 0:
                self.y += before
            self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(num_w),
                                    "lines": [{"segs": [_seg("[%d]" % (i + 1), role="body", size=px_pt(size), color=rs["num"], bold=True)], "indent": 0.0}],
                                    "line_height": float(lh), "align": "left"})
            for ln in lines:
                self.cur["ops"].append({"op": "rich", "x": float(text_x), "y": float(self.y), "width": float(text_w),
                                        "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "left"})
                self.y += lh
        self.y += px_pt(10.0)

    # -- 图片 / 图表 ------------------------------------------------------------
    def _figure(self, idx, b):
        asset = b.get("_asset")
        if not asset or not asset.get("path"):
            self.warnings.append("图片/图表缺少已生成资源，已跳过：%s" % (b.get("caption") or b.get("type")))
            return
        align = b.get("align") or "center"
        w_px = px_cm(float(asset["width_cm"]))
        h_px = px_cm(float(asset["height_cm"]))
        if w_px > self.cw + 0.5:
            sc = self.cw / w_px
            w_px *= sc
            h_px *= sc
            self.warnings.append("图片宽度超出水印版心，已按版心宽度缩放显示")
        caption = b.get("caption")
        label = b.get("caption_label") or ""
        note = b.get("note")
        cap_lines = []
        cap_lh = 0.0
        cap_h = 0.0
        cap_align = "center"
        if caption:
            _, cap_lines, cap_lh, cap_h, cap_align = self._caption_metrics(label, caption, self.cw, "figure")
        note_lines = []
        note_lh = 0.0
        note_h = 0.0
        if note:
            note_lh = px_pt(line_height_pt(7.9, 1.5))
            note_lines = wrap_rich(self.fb, parse_inline(note), self.cw, role="body", size_px=px_pt(7.9), color=self.faint, bold=False,
                                   accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            note_h = len(note_lines) * note_lh
        total = h_px + ((px_pt(7.0) + cap_h) if caption else 0.0) + ((px_pt(3.0) + note_h) if note else 0.0)
        after = px_pt(12.0)
        self._ensure_page("body")
        gap_before = px_pt(4.0) if self._has_content() else 0.0
        if self._has_content() and self.y + gap_before + total + after > self.bottom + 0.5 and total <= (self.bottom - self.top):
            self._new_page("body")
            gap_before = 0.0
        else:
            self.y += gap_before
        if align == "left":
            x = self.x0
        elif align == "right":
            x = self.x1 - w_px
        else:
            x = self.x0 + (self.cw - w_px) / 2.0
        self.cur["ops"].append({"op": "image", "path": asset["path"], "x": float(x), "y": float(self.y), "w": float(w_px), "h": float(h_px)})
        self.y += h_px
        if caption:
            self.y += px_pt(7.0)
            self._emit_lines_flow(cap_lines, self.x0, self.cw, cap_lh, cap_align)
        if note:
            self.y += px_pt(3.0)
            self._emit_lines_flow(note_lines, self.x0, self.cw, note_lh, "center")
        self.y += after

    def _blk_image(self, idx, b):
        self._figure(idx, b)

    def _blk_chart(self, idx, b):
        self._figure(idx, b)

    def _blk_spacer(self, idx, b):
        if self.cur is None:
            return
        pt = float(b.get("pt", 12) or 0.0)
        if pt <= 0:
            return
        self.y += px_pt(pt)
        if self.y > self.bottom + 1.0:
            self._new_page("body")

    def _blk_aigc(self):
        size = 7.8
        lh = px_pt(line_height_pt(size, 1.55))
        spans = [{"text": AIGC_NOTICE_LEAD + " ", "emphasis": True, "bold": True}, {"text": AIGC_NOTICE_TEXT}]
        lines = wrap_rich(self.fb, spans, self.cw * 0.96, role="body", size_px=px_pt(size), color=self.faint, bold=False,
                          accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
        h = len(lines) * lh
        total = px_pt(16.0) + px_pt(0.7) + px_pt(9.0) + h
        if self._has_content() and self.y + total > self.bottom + 0.5:
            self._new_page("body")
        self.y += px_pt(16.0)
        self.cur["ops"].append({"op": "line", "x1": float(self.x0), "y1": float(self.y), "x2": float(self.x1), "y2": float(self.y),
                                "color": core.mix(self.bg, self.line, 0.92), "width": max(1.0, px_pt(0.65))})
        self.y += px_pt(0.7) + px_pt(9.0)
        for ln in lines:
            self.cur["ops"].append({"op": "rich", "x": float(self.x0), "y": float(self.y), "width": float(self.cw),
                                    "lines": [{"segs": ln["segs"], "indent": 0.0}], "line_height": float(lh), "align": "center"})
            self.y += lh

    # -- 主循环 ---------------------------------------------------------------
    def run(self):
        toc_cfg = self.toc_cfg or {}
        self.toc_n = 0
        probe = []
        if toc_cfg:
            probe = [dict(e, page=0) for e in (self.toc_entries or [])]
            probe_pages = layout_toc(self.cfg, self.theme, self.fb, toc_cfg, probe, warnings=self.warnings)
            self.toc_n = max(1, len(probe_pages))
        self.final_entries = []
        for idx, b in enumerate(self.blocks):
            t = b.get("type")
            if t == "page_break":
                if self._has_content():
                    self._new_page("body")
                continue
            if t == "toc":
                if self._has_content():
                    self._new_page("toc")
                else:
                    self._ensure_page("toc")
                    self.cur["kind"] = "toc"
                start = len(self.pages) - 1
                for _ in range(max(1, self.toc_n) - 1):
                    self._new_page("toc")
                self.toc_slot = (start, max(1, self.toc_n))
                self._new_page("body")
                continue
            if b.get("page_break") and self._has_content():
                self._new_page("body")
            self._ensure_page("body")
            if self.cur["kind"] != "body":
                self._new_page("body")
            handler = getattr(self, "_blk_" + str(t), None)
            if handler is None:
                self.warnings.append("预览忽略未知块类型：%s" % t)
                continue
            handler(idx, b)
        if self.cfg.get("aigc"):
            self._ensure_page("body")
            if self.cur["kind"] != "body":
                self._new_page("body")
            self._blk_aigc()
        # 移除末尾空白页
        while len(self.pages) > 1 and self.pages[-1]["kind"] == "body" and not self.pages[-1]["ops"]:
            self.pages.pop()
            self.cur = self.pages[-1]
        if self.toc_slot is not None:
            start, n = self.toc_slot
            entries = [dict(e, page=self.page_map.get(e.get("block_index"), "")) for e in (self.toc_entries or [])]
            toc_ops = layout_toc(self.cfg, self.theme, self.fb, toc_cfg, entries, warnings=self.warnings)
            if len(toc_ops) != n:
                self.warnings.append("目录页数估算偏差（预估 %d 页，实际 %d 页）；预览按实际页数排版" % (n, len(toc_ops)))
                if len(toc_ops) > n:
                    for _ in range(len(toc_ops) - n):
                        self.pages.insert(start + n, {"kind": "toc", "ops": []})
                else:
                    for _ in range(n - len(toc_ops)):
                        self.pages.pop(start + len(toc_ops))
                n = len(toc_ops)
            for i in range(n):
                self.pages[start + i] = {"kind": "toc", "ops": toc_ops[i]}
            self.final_entries = entries
        else:
            self.final_entries = []
        return self.pages


def _norm_align(a):
    return {"center": "center", "centre": "center", "middle": "center", "right": "right", "end": "right",
            "left": "left", "start": "left", "justify": "left", "both": "left"}.get(str(a or "left").strip().lower(), "left")


def _col_is_numeric(rows, j):
    seen = False
    for row in rows:
        if j >= len(row):
            continue
        raw = row[j]
        if isinstance(raw, dict):
            if int(raw.get("colspan", 1) or 1) != 1 or int(raw.get("rowspan", 1) or 1) != 1:
                continue
            txt = str(raw.get("text", "") or "").strip()
        elif raw is None:
            continue
        else:
            txt = str(raw).strip()
        if txt in ("", "—", "–", "-", "/", "N/A", "n/a", "NA"):
            continue
        seen = True
        if not _NUM_RE.match(txt):
            return False
    return seen


_NUM_RE = re.compile(
    r"^[+\-−]?[¥$€£]?\s*\d[\d,]*(\.\d+)?\s*(%|％|×|x|X|bp|pt|个|人|家|万|亿|元|万元|亿元|倍|天|小时|分钟|秒|次|条|件|台|套|项|座|分|位)?$"
)


def layout_pages(cfg, theme, blocks, cover_ctx=None, toc_cfg=None, toc_entries=None, warnings=None):
    """近似分页：返回 {'pages', 'page_map', 'entries', 'page_count', 'warnings', 'fb'}。"""
    fb = get_fontbook(theme)
    pg = _Paginator(cfg, theme, fb, blocks, cover_ctx=cover_ctx, toc_cfg=toc_cfg, toc_entries=toc_entries, warnings=warnings)
    pages = pg.run()
    if not pages:
        pages = [{"kind": "body", "ops": []}]
    return {"pages": pages, "page_map": pg.page_map, "entries": pg.final_entries, "page_count": len(pages),
            "warnings": pg.warnings, "fb": fb}


def render_pages(layout, cfg, theme, out_dir, contact_sheet=True, title=None):
    """把 layout 的每页 ops 渲染为 PNG（150 dpi，A4=1240x1754），并生成 contact sheet。"""
    from PIL import Image
    fb = layout.get("fb") or get_fontbook(theme)
    pages = layout["pages"]
    total = len(pages)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    # 清理上一次构建遗留的页图，避免旧页面（例如上次页数更多时）混入本次产物
    for old in out.glob("page-*.png"):
        try:
            old.unlink()
        except Exception:
            pass
    old_cs = out / "contact-sheet.png"
    if old_cs.exists():
        try:
            old_cs.unlink()
        except Exception:
            pass
    paths = []
    for i, page in enumerate(pages):
        page_no = None if page.get("kind") == "cover" else (i + 1)
        img = render_page_image(page["ops"], cfg, theme, fb, page_no, total)
        p = out / ("page-%02d.png" % (i + 1))
        img.save(p, "PNG", optimize=True)
        paths.append(str(p))
    cs = None
    if contact_sheet:
        cols = min(4, total) if total <= 8 else 4
        labels = []
        for i, page in enumerate(pages):
            k = {"cover": "封面", "toc": "目录"}.get(page.get("kind"), "正文")
            labels.append("P%02d · %s" % (i + 1, k))
        try:
            cs = core.make_contact_sheet(paths, str(out / "contact-sheet.png"), cols=cols, thumb_w=520, gap=22,
                                         labels=labels, title=(title or cfg.get("title") or "文档") + " · 近似排版预览（非 Word 真实渲染）")
        except Exception as exc:  # pragma: no cover
            cs = None
    return {"previews": paths, "contact_sheet": cs}


# ---------------------------------------------------------------------------
# 版式审计：边界 / 溢出 / 字号 / 缺字（预览级，用于自动发现错位与方块字）
# ---------------------------------------------------------------------------
_GLYPH_MISS_CACHE = {}


def _glyph_missing(fb, role, bold, italic, cjk, ch):
    try:
        path, fake = fb.resolve(role, bold, italic, cjk)
    except Exception:
        return False
    key = (path, ch)
    if key in _GLYPH_MISS_CACHE:
        return _GLYPH_MISS_CACHE[key]
    missing = False
    try:
        font, _ = fb.font_for(role, 40.0, bold, italic, cjk)

        def sig(m):
            try:
                return (m.size, bytes(m))
            except Exception:
                return (getattr(m, "size", None), None)

        ref = sig(font.getmask("\u0378"))
        cur = sig(font.getmask(ch))
        missing = (cur == ref) and (not ch.isspace()) and ch not in "\u3000\u00a0"
    except Exception:
        missing = False
    _GLYPH_MISS_CACHE[key] = missing
    return missing


def audit_layout(layout, cfg, theme, fb=None):
    """对 layout 的每页 ops 做几何与字形审计。返回 {'issues': [...], 'missing_glyphs': [...], 'pages': n}。"""
    fb = fb or layout.get("fb") or get_fontbook(theme)
    W = px_cm(cfg["page_w_cm"])
    H = px_cm(cfg["page_h_cm"])
    x0 = px_cm(cfg["margin_left"])
    x1 = W - px_cm(cfg["margin_right"])
    top = px_cm(cfg["margin_top"])
    bottom = H - px_cm(cfg["margin_bottom"])
    tol = 2.0
    issues = []
    missing = {}
    pages_checked = 0

    def add_issue(page, kind, detail):
        if len(issues) < 80:
            issues.append({"page": page + 1, "kind": kind, "detail": detail})

    for pi, page in enumerate(layout.get("pages") or []):
        pages_checked += 1
        kind = page.get("kind", "body")
        cover = kind == "cover"
        ops = page.get("ops") or []
        if not ops:
            add_issue(pi, "empty", "页面没有任何绘制内容")
            continue
        for oi, op in enumerate(ops):
            k = op.get("op")
            if k == "rich":
                x = float(op["x"])
                y = float(op["y"])
                w = float(op["width"])
                lh = float(op["line_height"])
                n = len(op.get("lines") or [])
                bottom_y = y + n * lh
                label = ""
                try:
                    label = "".join(s.get("t", "") for s in (op["lines"][0]["segs"] if op.get("lines") else []))[:24]
                except Exception:
                    pass
                if x < -tol or y < -tol or x + w > W + tol or bottom_y > H + tol:
                    add_issue(pi, "bounds", "文本块越出页面：%r（x=%.1f y=%.1f w=%.1f bottom=%.1f）" % (label, x, y, w, bottom_y))
                if not cover:
                    if x < x0 - tol or x + w > x1 + tol + 0.5:
                        add_issue(pi, "bounds", "文本块越出版心水平范围：%r（x=%.1f–%.1f，版心 %.1f–%.1f）" % (label, x, x + w, x0, x1))
                    if bottom_y > bottom + 2.0:
                        add_issue(pi, "overflow-bottom", "文本超出下边距：%r（bottom=%.1f > %.1f）" % (label, bottom_y, bottom))
                    if y < top - 3.0:
                        add_issue(pi, "overflow-top", "文本高于上边距：%r（y=%.1f < %.1f）" % (label, y, top))
                for ln in op.get("lines") or []:
                    indent = float(ln.get("indent", 0.0))
                    line_w = 0.0
                    max_size = 0.0
                    for seg in ln.get("segs") or []:
                        role = seg.get("role", "body")
                        size = float(seg.get("size", 20))
                        bold = bool(seg.get("bold"))
                        italic = bool(seg.get("italic"))
                        max_size = max(max_size, size)
                        if size < px_pt(6.8):
                            add_issue(pi, "tiny-font", "字号过小（%.1f pt）：%r" % (size / PX_PER_PT, seg.get("t", "")[:20]))
                        line_w += fb.measure(seg.get("t", ""), role, size, bold, italic, float(seg.get("tracking") or 0.0))
                        for sub, cjk in fb.split_runs(seg.get("t", ""), role):
                            for ch in sub:
                                if ch.isspace() or ch in "\u3000\u00a0":
                                    continue
                                if _glyph_missing(fb, role, bold, italic, cjk, ch):
                                    path, _fake = fb.resolve(role, bold, italic, cjk)
                                    key = (ch, role, path)
                                    if key not in missing:
                                        missing[key] = {"char": ch, "code": "U+%04X" % ord(ch), "font": Path(path).name if path else "default",
                                                        "role": role, "pages": []}
                                    if (pi + 1) not in missing[key]["pages"]:
                                        missing[key]["pages"].append(pi + 1)
                    allow = max(18.0, 1.20 * max_size)
                    if line_w > w - indent + allow:
                        add_issue(pi, "line-overflow", "折行溢出：%r 行宽 %.1fpx > 容器 %.1fpx" % (label, line_w, w - indent))
            elif k == "image":
                x, y, w, h = float(op["x"]), float(op["y"]), float(op["w"]), float(op["h"])
                if x < -tol or y < -tol or x + w > W + tol or y + h > H + tol:
                    add_issue(pi, "bounds", "图片越出页面：x=%.1f y=%.1f w=%.1f h=%.1f" % (x, y, w, h))
                if not cover:
                    if x < x0 - tol or x + w > x1 + tol + 0.5 or y < top - tol - 1.0 or y + h > bottom + 1.5:
                        add_issue(pi, "bounds", "图片越出版心：x=%.1f–%.1f y=%.1f–%.1f（版心 %.1f–%.1f / %.1f–%.1f）" % (
                            x, x + w, y, y + h, x0, x1, top, bottom))
            elif k in ("rect", "ellipse"):
                x, y, w, h = float(op["x"]), float(op["y"]), float(op["w"]), float(op["h"])
                if x < -tol or y < -tol or x + w > W + tol or y + h > H + tol:
                    add_issue(pi, "bounds", "形状越出页面：%s x=%.1f y=%.1f w=%.1f h=%.1f" % (k, x, y, w, h))
                if not cover and (x < x0 - 1.0 or x + w > x1 + 1.5 or y + h > bottom + 2.0):
                    add_issue(pi, "bounds", "形状越出版心：%s x=%.1f–%.1f y=%.1f–%.1f" % (k, x, x + w, y, y + h))
            elif k == "line":
                for cx, cy in ((op["x1"], op["y1"]), (op["x2"], op["y2"])):
                    if cx < -tol or cx > W + tol or cy < -tol or cy > H + tol:
                        add_issue(pi, "bounds", "线条越出页面：(%.1f, %.1f)" % (cx, cy))
    missing_list = sorted(missing.values(), key=lambda d: (d["font"], d["code"]))
    return {"issues": issues, "missing_glyphs": missing_list, "pages": pages_checked}

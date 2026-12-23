# -*- coding: utf-8 -*-
"""guncat_office.ppt_preview — 用 Pillow 把 PPT 场景图 IR 渲染成高保真近似预览。

* 输出固定宽度 1920 px（960x540 pt 画布即 1920x1080，2 px/pt）；内部再 2x 超采样后 LANCZOS 下采样。
* 与 PPTX 共用同一份文本 layout（折行、行距、对齐、valign）、同一组颜色/渐变/图标/图片处理结果。
* 这是"近似排版预览"：PowerPoint/WPS 的真实渲染受字体、字距与自动缩放影响，可能与预览有细微差异。
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .core import (
    contrast_ratio, has_cjk, hex_to_rgb, line_width_pt, normalize_color, pil_font,
    preview_font_family,
)

__all__ = ["render_slide", "layout_text", "ascii_preview", "PREVIEW_WIDTH"]

PREVIEW_WIDTH = 1920
_SUPERSAMPLE = 2

_CLOSING = "，。、；：！？）》」』】…—,.;:!?)]}%"
_OPENING = "（《「『【([{“‘"

_DASH = {
    "dash": [4.0, 2.6], "dot": [0.05, 2.4], "round_dot": [0.05, 2.4], "square_dot": [1.0, 2.0],
    "dash_dot": [4.0, 2.2, 0.05, 2.2], "long_dash": [8.0, 3.0],
    "long_dash_dot": [8.0, 2.4, 0.05, 2.4], "sys_dash": [3.0, 1.2], "sys_dot": [1.0, 1.0],
    "sys_dash_dot": [3.0, 1.0, 1.0, 1.0],
}


# ---------------------------------------------------------------------------
# 文本布局（ppt.py 的 QA / fit 与预览共用）
# ---------------------------------------------------------------------------
def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    buf = ""
    for ch in text:
        if has_cjk(ch) or ch in _CLOSING or ch in _OPENING:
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
    return tokens


def _run_w(run: dict, text: str) -> float:
    return line_width_pt(text, run["font"], run["size"], bool(run.get("bold")), float(run.get("tracking", 0.0) or 0.0))


def _append_seg(segs: list[tuple[int, str]], ri: int, tok: str) -> None:
    if segs and segs[-1][0] == ri:
        segs[-1] = (ri, segs[-1][1] + tok)
    else:
        segs.append((ri, tok))


def _trim_segs(segs: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out = list(segs)
    while out and out[-1][1].strip() == "":
        out.pop()
    if out:
        ri, t = out[-1]
        t2 = t.rstrip(" ")
        out[-1] = (ri, t2)
    return [s for s in out if s[1] != ""]


def wrap_rich(runs: list[dict], max_w: float) -> list[list[tuple[int, str]]]:
    """跨 run 折行：CJK 按字、西文按词、避头标点不落行首。返回 [[(run_index, text), ...], ...]。"""
    max_w = max(1.0, float(max_w))
    tokens: list[tuple[int, str]] = []
    for ri, run in enumerate(runs):
        for tok in _tokenize(run.get("text", "")):
            tokens.append((ri, tok))
    if not tokens:
        return [[]]
    lines: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    cur_w = 0.0
    for ri, tok in tokens:
        if tok == " " and not cur:
            continue
        w = _run_w(runs[ri], tok)
        if cur and cur_w + w > max_w + 1e-6:
            if len(tok) == 1 and tok in _CLOSING:
                _append_seg(cur, ri, tok)
                cur_w += w
                continue
            cur = _trim_segs(cur)
            lines.append(cur)
            cur = []
            cur_w = 0.0
            if tok == " ":
                continue
        _append_seg(cur, ri, tok)
        cur_w += w
    cur = _trim_segs(cur)
    if cur or not lines:
        lines.append(cur)
    return lines


def layout_text(paras: Sequence[Sequence[dict]], box_w: float, box_h: float,
                align: str = "left", valign: str = "top", line_spacing: float = 1.18,
                base_size: float = 18.0) -> dict[str, Any]:
    """测量并折行文本。paras: [[run, ...], ...]；run 含 text/size/font/bold/tracking。

    行高模型（与 PPTX 的固定行距 spcPts 对齐）：行步进 = 段内最大字号 x line_spacing。
    返回 {'paras': [{'runs','lines','widths','advance','max_size'}], 'block_h', 'fits_h', 'fits_w', ...}
    """
    align = (align or "left").lower()
    valign = (valign or "top").lower()
    ls = float(line_spacing) if line_spacing and float(line_spacing) > 0 else 1.18
    max_w = max(1.0, float(box_w))
    out_paras: list[dict[str, Any]] = []
    block_h = 0.0
    fits_w = True
    max_line_w = 0.0
    overflow_w = 0.0
    for raw_runs in paras:
        runs = [r for r in (raw_runs or []) if r.get("text", "") != ""]
        sizes = [float(r.get("size", base_size)) for r in runs]
        max_size = max(sizes) if sizes else float(base_size)
        if not runs:
            lines: list[list[tuple[int, str]]] = [[]]
        elif len(runs) == 1:
            r0 = runs[0]
            wrapped = wrap_one(r0.get("text", ""), r0, max_w)
            lines = [[(0, ln)] for ln in wrapped]
        else:
            lines = wrap_rich(runs, max_w)
        widths: list[float] = []
        for seg in lines:
            lw = 0.0
            for ri, text in seg:
                lw += _run_w(runs[ri], text)
            widths.append(lw)
        if widths:
            max_line_w = max(max_line_w, max(widths))
        adv = max_size * ls
        block_h += adv * len(lines)
        out_paras.append({"runs": runs, "lines": lines, "widths": widths, "advance": adv,
                          "max_size": max_size, "align": align})
    tol_w = 0.6
    toler = max(0.75, 0.0)
    for p in out_paras:
        for lw in p["widths"]:
            if lw > max_w + tol_w:
                fits_w = False
                overflow_w = max(overflow_w, lw - max_w)
    fits_h = block_h <= float(box_h) + toler
    return {
        "paras": out_paras, "block_h": block_h, "fits_h": fits_h, "fits_w": fits_w,
        "overflow_h": max(0.0, block_h - float(box_h)),
        "overflow_w": max(0.0, overflow_w), "max_line_w": max_line_w,
        "align": align, "valign": valign, "line_spacing": ls, "box_w": float(box_w), "box_h": float(box_h),
    }


def wrap_one(text: str, run: dict, max_w: float) -> list[str]:
    """单 run 折行：复用 core.wrap_text（与 core 文本测量完全一致）。"""
    from .core import wrap_text
    if text == "":
        return [""]
    return wrap_text(text, run["font"], float(run["size"]), bool(run.get("bold")), max_w,
                     float(run.get("tracking", 0.0) or 0.0))


# ---------------------------------------------------------------------------
# 基础绘制辅助
# ---------------------------------------------------------------------------
def _rgba(color: str, opacity: float = 1.0) -> tuple[int, int, int, int]:
    r, g, b = hex_to_rgb(normalize_color(color))
    return r, g, b, int(round(max(0.0, min(1.0, float(opacity))) * 255))


def _blit(canvas: Image.Image, layer: Image.Image, ox: int, oy: int) -> None:
    cw, ch = canvas.size
    lw, lh = layer.size
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(cw, ox + lw), min(ch, oy + lh)
    if x1 <= x0 or y1 <= y0:
        return
    if (x0, y0, x1, y1) != (ox, oy, ox + lw, oy + lh):
        layer = layer.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy))
    canvas.alpha_composite(layer, dest=(x0, y0))


def _fill_layer(w: int, h: int, fill: Optional[dict]) -> Optional[Image.Image]:
    if not fill:
        return None
    w, h = max(1, int(w)), max(1, int(h))
    if fill.get("type") == "solid":
        return Image.new("RGBA", (w, h), _rgba(fill["color"], fill.get("opacity", 1.0)))
    stops = sorted(fill.get("stops") or [], key=lambda s: s[0])
    if not stops:
        return None
    if len(stops) == 1:
        p, c, a = stops[0]
        return Image.new("RGBA", (w, h), _rgba(c, a))
    ang = math.radians(float(fill.get("angle", 0.0) or 0.0))
    ca, sa = math.cos(ang), math.sin(ang)
    proj = [0.0, w * ca, h * sa, w * ca + h * sa]
    pmin, pmax = min(proj), max(proj)
    span = pmax - pmin
    if abs(span) < 1e-6:
        span = 1.0
    scale = min(1.0, 420.0 / max(w, h))
    gw = max(2, int(round(w * scale)))
    gh = max(2, int(round(h * scale)))
    # 低分辨率逐像素计算（纯 Python，不依赖 numpy），再双三次放大到目标尺寸
    data = bytearray(gw * gh * 4)
    # 注意：a 是 0..1 的 opacity，需乘 255 转成 alpha 字节（此前漏乘导致渐变几乎全透明）
    st = [(float(p), *hex_to_rgb(c), float(a) * 255.0) for p, c, a in stops]
    idx = 0
    for gy in range(gh):
        yy = (gy + 0.5) / gh * h
        for gx in range(gw):
            xx = (gx + 0.5) / gw * w
            t = ((xx * ca + yy * sa) - pmin) / span
            if t <= st[0][0]:
                p0, r0, g0, b0, a0 = st[0]
                r, g, b, a = r0, g0, b0, a0
            elif t >= st[-1][0]:
                p0, r0, g0, b0, a0 = st[-1]
                r, g, b, a = r0, g0, b0, a0
            else:
                k = 1
                while k < len(st) - 1 and st[k][0] < t:
                    k += 1
                lo, hi = st[k - 1], st[k]
                f = 0.0 if hi[0] == lo[0] else (t - lo[0]) / (hi[0] - lo[0])
                f = max(0.0, min(1.0, f))
                r = lo[1] + (hi[1] - lo[1]) * f
                g = lo[2] + (hi[2] - lo[2]) * f
                b = lo[3] + (hi[3] - lo[3]) * f
                a = lo[4] + (hi[4] - lo[4]) * f
            data[idx] = int(round(r)); data[idx + 1] = int(round(g))
            data[idx + 2] = int(round(b)); data[idx + 3] = int(round(a))
            idx += 4
    img = Image.frombytes("RGBA", (gw, gh), bytes(data))
    if (gw, gh) != (w, h):
        img = img.resize((w, h), Image.BICUBIC)
    return img


def _dash_px(dash: Any, lw_pt: float, S: float) -> Optional[list[float]]:
    if not dash:
        return None
    if isinstance(dash, str):
        pat = _DASH.get(dash.lower().strip())
        if pat is None:
            return None
    else:
        try:
            pat = [float(v) for v in dash]
        except Exception:
            return None
        if not pat:
            return None
    unit = max(0.35, float(lw_pt)) * S
    return [max(0.4, v * unit) for v in pat]


def _stroke_path(draw: ImageDraw.ImageDraw, pts: Sequence[tuple[float, float]], rgba: tuple[int, int, int, int],
                 width_px: float, dash_px: Optional[list[float]] = None, closed: bool = False) -> None:
    if len(pts) < 2:
        return
    w = max(1, int(round(width_px)))
    path = [(float(p[0]), float(p[1])) for p in pts]
    if closed:
        path = path + [path[0]]
    if not dash_px:
        draw.line(path, fill=rgba, width=w, joint="curve")
        r = w / 2.0
        if w >= 1:
            for (x, y) in path:
                if w <= 2:
                    r = 1.0
                draw.ellipse((x - r, y - r, x + r, y + r), fill=rgba)
        return
    pat = list(dash_px)
    if len(pat) % 2 == 1:
        pat = pat + pat
    pat_i = 0
    rem = pat[0]
    on = True
    for i in range(len(path) - 1):
        ax, ay = path[i]
        bx, by = path[i + 1]
        dx, dy = bx - ax, by - ay
        seglen = math.hypot(dx, dy)
        if seglen < 1e-6:
            continue
        ux, uy = dx / seglen, dy / seglen
        used = 0.0
        guard = 0
        while used < seglen - 1e-6 and guard < 5000:
            guard += 1
            step = min(rem, seglen - used)
            x1, y1 = ax + ux * used, ay + uy * used
            x2, y2 = ax + ux * (used + step), ay + uy * (used + step)
            if on:
                draw.line([(x1, y1), (x2, y2)], fill=rgba, width=w)
                r = max(0.6, w / 2.0)
                draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=rgba)
                draw.ellipse((x2 - r, y2 - r, x2 + r, y2 + r), fill=rgba)
            used += step
            rem -= step
            if rem <= 1e-6:
                pat_i = (pat_i + 1) % len(pat)
                rem = pat[pat_i]
                on = pat_i % 2 == 0


def _arrow(draw: ImageDraw.ImageDraw, tip: tuple[float, float], frm: tuple[float, float],
           rgba: tuple[int, int, int, int], lw_pt: float, S: float) -> None:
    dx, dy = tip[0] - frm[0], tip[1] - frm[1]
    d = math.hypot(dx, dy)
    if d < 1e-6:
        return
    ux, uy = dx / d, dy / d
    L = max(6.0, lw_pt * 3.2) * S
    W = max(2.6, lw_pt * 1.55) * S
    bx, by = tip[0] - ux * L, tip[1] - uy * L
    px, py = -uy, ux
    poly = [tip, (bx + px * W, by + py * W), (bx - px * W, by - py * W)]
    draw.polygon(poly, fill=rgba)


def _geom_mask(w: int, h: int, geom: str, radius_px: float = 0.0, ring: Optional[dict] = None) -> Image.Image:
    w, h = max(1, int(w)), max(1, int(h))
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    if geom == "rect":
        d.rectangle((0, 0, w - 1, h - 1), fill=255)
    elif geom == "round":
        r = max(0.0, min(float(radius_px), w / 2.0, h / 2.0))
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    elif geom == "ellipse":
        d.ellipse((0, 0, w - 1, h - 1), fill=255)
    elif geom == "ring":
        ring = ring or {}
        cx = w / 2.0
        cy = h / 2.0
        ro = min(w, h) / 2.0
        ri = ro * float(ring.get("hole", 0.62))
        a0 = math.radians(float(ring.get("start", 0.0)))
        sw = math.radians(float(ring.get("sweep", 360.0)))
        n = max(10, int(abs(math.degrees(sw)) / 2.5) + 2)
        pts = []
        for k in range(n + 1):
            a = a0 + sw * k / n
            pts.append((cx + ro * math.cos(a), cy + ro * math.sin(a)))
        for k in range(n, -1, -1):
            a = a0 + sw * k / n
            pts.append((cx + ri * math.cos(a), cy + ri * math.sin(a)))
        d.polygon(pts, fill=255)
    elif geom == "pie":
        pie = ring or {}
        cx, cy = w / 2.0, h / 2.0
        ro = min(w, h) / 2.0
        a0 = math.radians(float(pie.get("start", 0.0)))
        sw = math.radians(float(pie.get("sweep", 0.0)))
        n = max(6, int(abs(math.degrees(sw)) / 2.0) + 2)
        pts = [(cx, cy)] + [(cx + ro * math.cos(a0 + sw * k / n), cy + ro * math.sin(a0 + sw * k / n)) for k in range(n + 1)]
        d.polygon(pts, fill=255)
    elif geom == "poly":
        pts = ring or []
        if len(pts) >= 3:
            d.polygon(pts, fill=255)
    else:
        d.rectangle((0, 0, w - 1, h - 1), fill=255)
    return mask


def _outline_path(geom: str, x0: float, y0: float, x1: float, y1: float, radius_px: float = 0.0,
                  ring: Optional[dict] = None) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    if geom == "rect":
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    elif geom == "round":
        r = max(0.0, min(float(radius_px), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
        if r <= 0.5:
            return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        steps = 8
        corners = [(x1 - r, y0 + r, -90, 0), (x1 - r, y1 - r, 0, 90), (x0 + r, y1 - r, 90, 180), (x0 + r, y0 + r, 180, 270)]
        for cx, cy, a0, a1 in corners:
            for k in range(steps + 1):
                a = math.radians(a0 + (a1 - a0) * k / steps)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    elif geom == "ellipse":
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
        n = 72
        pts = [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)]
    elif geom == "ring":
        ring = ring or {}
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        ro = min(x1 - x0, y1 - y0) / 2.0
        ri = ro * float(ring.get("hole", 0.62))
        a0 = math.radians(float(ring.get("start", 0.0)))
        sw = math.radians(float(ring.get("sweep", 360.0)))
        n = max(12, int(abs(math.degrees(sw)) / 2.0) + 2)
        outer = [(cx + ro * math.cos(a0 + sw * k / n), cy + ro * math.sin(a0 + sw * k / n)) for k in range(n + 1)]
        inner = [(cx + ri * math.cos(a0 + sw * k / n), cy + ri * math.sin(a0 + sw * k / n)) for k in range(n, -1, -1)]
        pts = outer + inner
    elif geom == "pie":
        pie = ring or {}
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        ro = min(x1 - x0, y1 - y0) / 2.0
        a0 = math.radians(float(pie.get("start", 0.0)))
        sw = math.radians(float(pie.get("sweep", 0.0)))
        n = max(6, int(abs(math.degrees(sw)) / 2.0) + 2)
        pts = [(cx, cy)] + [(cx + ro * math.cos(a0 + sw * k / n), cy + ro * math.sin(a0 + sw * k / n)) for k in range(n + 1)]
    return pts


def _draw_geometry(canvas: Image.Image, x: float, y: float, w: float, h: float, geom: str, S: float,
                   fill: Optional[dict], line: Optional[dict], radius_pt: float = 0.0,
                   shadow: Optional[dict] = None, ring: Optional[dict] = None) -> None:
    if w <= 0 or h <= 0:
        return
    sw = int(max(1, round(w * S)))
    sh = int(max(1, round(h * S)))
    lw_px = (float(line["width"]) * S) if line else 0.0
    pad = int(math.ceil(lw_px / 2.0 + 2))
    blur_px = 0.0
    dist_px = 0.0
    if shadow:
        blur_px = float(shadow.get("blur", 10.0)) * S
        dist_px = float(shadow.get("dist", 4.0)) * S
        pad = max(pad, int(math.ceil(blur_px * 3.0 + dist_px + 4)))
    W = sw + 2 * pad
    H = sh + 2 * pad
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    radius_px = max(0.0, float(radius_pt)) * S
    if geom == "ring":
        mask = _geom_mask(sw, sh, "ring", 0.0, ring)
    elif geom == "pie":
        mask = _geom_mask(sw, sh, "pie", 0.0, ring)
    else:
        mask = _geom_mask(sw, sh, geom, radius_px)
    if shadow:
        ang = math.radians(float(shadow.get("dir", 90.0)))
        dx, dy = math.cos(ang) * dist_px, math.sin(ang) * dist_px
        smask = Image.new("L", (W, H), 0)
        smask.paste(mask, (pad + int(round(dx)), pad + int(round(dy))))
        if blur_px > 0.2:
            smask = smask.filter(ImageFilter.GaussianBlur(radius=blur_px))
        op = float(shadow.get("opacity", 0.16))
        smask = smask.point(lambda v, _op=op: int(v * _op))
        s_col = _rgba(shadow.get("color", "000000"), 1.0)
        sil = Image.new("RGBA", (W, H), s_col[:3] + (0,))
        sil.putalpha(smask)
        layer.alpha_composite(sil)
    if fill:
        fl = _fill_layer(sw, sh, fill)
        if fl is not None:
            fl.putalpha(ImageChops.multiply(fl.getchannel("A"), mask))
            layer.alpha_composite(fl, (pad, pad))
    if line:
        rgba = _rgba(line["color"], line.get("opacity", 1.0))
        dash = _dash_px(line.get("dash"), float(line["width"]), S)
        ol = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ol)
        wpx = max(1, int(round(lw_px)))
        x0, y0, x1, y1 = pad, pad, pad + sw - 1, pad + sh - 1
        if dash:
            pts = _outline_path(geom, x0, y0, x1, y1, radius_px, ring)
            _stroke_path(od, pts, rgba, lw_px, dash, closed=True)
        elif geom == "rect":
            od.rectangle((x0, y0, x1, y1), outline=rgba, width=wpx)
        elif geom == "round":
            od.rounded_rectangle((x0, y0, x1, y1), radius=min(radius_px, sw / 2.0, sh / 2.0), outline=rgba, width=wpx)
        elif geom == "ellipse":
            od.ellipse((x0, y0, x1, y1), outline=rgba, width=wpx)
        else:
            pts = _outline_path(geom, x0, y0, x1, y1, radius_px, ring)
            _stroke_path(od, pts, rgba, lw_px, None, closed=True)
        layer.alpha_composite(ol)
    _blit(canvas, layer, int(round(x * S)) - pad, int(round(y * S)) - pad)


def _draw_path(canvas: Image.Image, points: Sequence[tuple[float, float]], fill: Optional[dict],
               line: Optional[dict], closed: bool, S: float, begin_arrow: bool = False,
               end_arrow: bool = False) -> None:
    if not points:
        return
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    lw_pt = float(line["width"]) if line else 0.0
    arrow_pad = (max(6.0, lw_pt * 3.2) if (begin_arrow or end_arrow) else 0.0)
    pad_pt = lw_pt / 2.0 + arrow_pad + 1.5
    ox = int(math.floor((min(xs) - pad_pt) * S))
    oy = int(math.floor((min(ys) - pad_pt) * S))
    ex = int(math.ceil((max(xs) + pad_pt) * S))
    ey = int(math.ceil((max(ys) + pad_pt) * S))
    W, H = max(1, ex - ox), max(1, ey - oy)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pts = [(float(p[0]) * S - ox, float(p[1]) * S - oy) for p in points]
    if fill and len(pts) >= 3:
        mask = Image.new("L", (W, H), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.polygon(pts, fill=255)
        fl = _fill_layer(W, H, fill)
        if fl is not None:
            fl.putalpha(ImageChops.multiply(fl.getchannel("A"), mask))
            layer.alpha_composite(fl)
    if line:
        rgba = _rgba(line["color"], line.get("opacity", 1.0))
        dash = _dash_px(line.get("dash"), lw_pt, S)
        dr = ImageDraw.Draw(layer)
        # 箭头略缩短线段端点，避免线帽穿出箭尖
        stroke_pts = list(pts)
        if end_arrow and len(stroke_pts) >= 2:
            ax, ay = stroke_pts[-2]
            bx, by = stroke_pts[-1]
            d = math.hypot(bx - ax, by - ay)
            if d > 1e-6:
                cut = min(d * 0.5, max(4.0, lw_pt * 1.8) * S)
                stroke_pts[-1] = (bx - (bx - ax) / d * cut, by - (by - ay) / d * cut)
        if begin_arrow and len(stroke_pts) >= 2:
            ax, ay = stroke_pts[1]
            bx, by = stroke_pts[0]
            d = math.hypot(bx - ax, by - ay)
            if d > 1e-6:
                cut = min(d * 0.5, max(4.0, lw_pt * 1.8) * S)
                stroke_pts[0] = (bx - (bx - ax) / d * cut, by - (by - ay) / d * cut)
        _stroke_path(dr, stroke_pts, rgba, lw_pt * S, dash, closed=closed and not (begin_arrow or end_arrow))
        if begin_arrow and len(pts) >= 2:
            _arrow(dr, pts[0], pts[1], rgba, lw_pt, S)
        if end_arrow and len(pts) >= 2:
            _arrow(dr, pts[-1], pts[-2], rgba, lw_pt, S)
    _blit(canvas, layer, ox, oy)


# ---------------------------------------------------------------------------
# 文本绘制
# ---------------------------------------------------------------------------
def _draw_runs_on(draw: ImageDraw.ImageDraw, px: float, base_y: float, runs: list[dict],
                  segs: list[tuple[int, str]], S: float) -> None:
    """在 overlay 上绘制一行（px/base_y 为相对 overlay 的像素坐标）。"""
    cx = float(px)
    for ri, text in segs:
        if not text:
            continue
        run = runs[ri]
        size_px = max(1.0, float(run["size"]) * S)
        fam = preview_font_family(run.get("font", "Arial"), text, bool(run.get("bold")))
        font = pil_font(fam, size_px, bool(run.get("bold")))
        rgba = _rgba(run.get("color", "000000"), float(run.get("opacity", 1.0)))
        trk = float(run.get("tracking", 0.0) or 0.0) * S
        try:
            if abs(trk) < 0.01:
                draw.text((cx, base_y), text, font=font, fill=rgba, anchor="ls")
                cx += font.getlength(text)
            else:
                for ch in text:
                    draw.text((cx, base_y), ch, font=font, fill=rgba, anchor="ls")
                    cx += font.getlength(ch) + trk
        except Exception:
            draw.text((cx, base_y), text, font=font, fill=rgba, anchor="ls")
            cx += size_px * len(text) * 0.6


def _paint_text_meta(canvas: Image.Image, x: float, y: float, w: float, h: float, meta: dict, S: float) -> None:
    layout = meta.get("layout")
    if not layout:
        return
    paras = layout.get("paras") or []
    if not paras:
        return
    block_h = float(layout.get("block_h", 0.0))
    align = layout.get("align", "left")
    valign = layout.get("valign", "top")
    if valign == "middle":
        top = y + (h - block_h) / 2.0
    elif valign == "bottom":
        top = y + h - block_h
    else:
        top = y
    # overlay 范围必须涵盖溢出文本，避免预览被自身图层裁切
    min_x, max_x = x, x + w
    cursor_y = top
    rows: list[tuple[float, float, list[dict], list[tuple[int, str]], float, float]] = []
    for p in paras:
        runs = p.get("runs") or []
        lines = p.get("lines") or [[]]
        widths = p.get("widths") or [0.0] * len(lines)
        adv = float(p.get("advance", 0.0))
        for li, segs in enumerate(lines):
            lw = widths[li] if li < len(widths) else 0.0
            palign = p.get("align", align)
            if palign == "center":
                sx = x + (w - lw) / 2.0
            elif palign == "right":
                sx = x + w - lw
            else:
                sx = x
            min_x = min(min_x, sx)
            max_x = max(max_x, sx + lw)
            rows.append((cursor_y, sx, runs, segs, lw, adv))
            cursor_y += adv
        cursor_y += 0.0
    max_y = max(y + h, cursor_y)
    pad = 6.0
    ox = int(math.floor((min_x - pad) * S))
    oy = int(math.floor((min(top, y) - pad) * S))
    ex = int(math.ceil((max_x + pad) * S))
    ey = int(math.ceil((max_y + pad) * S))
    W, H = max(1, ex - ox), max(1, ey - oy)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for (line_top, sx, runs, segs, lw, adv) in rows:
        if not runs:
            continue
        # 基线：取本行最大字号 run 的 ascent
        dom = None
        dom_size = -1.0
        for ri, _t in segs:
            if float(runs[ri]["size"]) > dom_size:
                dom_size = float(runs[ri]["size"])
                dom = runs[ri]
        if dom is None:
            dom = max(runs, key=lambda r: float(r.get("size", 0)))
        size_px = max(1.0, float(dom["size"]) * S)
        fam = preview_font_family(dom.get("font", "Arial"), dom.get("text", ""), bool(dom.get("bold")))
        try:
            ascent = pil_font(fam, size_px, bool(dom.get("bold"))).getmetrics()[0]
        except Exception:
            ascent = size_px * 0.86
        base_y = line_top * S + ascent - oy
        _draw_runs_on(draw, sx * S - ox, base_y, runs, segs, S)
    _blit(canvas, overlay, ox, oy)


# ---------------------------------------------------------------------------
# 表格
# ---------------------------------------------------------------------------
def _draw_cell_text(canvas: Image.Image, cell: dict, x: float, y: float, w: float, h: float,
                    pad_x: float, pad_y: float, S: float) -> None:
    ix, iy = x + pad_x, y + pad_y
    iw, ih = max(1.0, w - 2 * pad_x), max(1.0, h - 2 * pad_y)
    run = {"text": cell.get("text", ""), "size": float(cell.get("size", 11.0)),
           "font": cell.get("font", "Arial"), "preview_font": True,
           "bold": bool(cell.get("bold", False)), "tracking": float(cell.get("tracking", 0.0) or 0.0),
           "opacity": 1.0, "color": cell.get("color", "111111")}
    layout = cell.get("layout")
    if layout is None:
        layout = layout_text([[run]], iw, ih, cell.get("align", "left"), "middle", cell.get("line_spacing", 1.16), run["size"])
    meta = {"layout": layout}
    _paint_text_meta(canvas, ix, iy, iw, ih, meta, S)


def _draw_table(canvas: Image.Image, meta: dict, S: float) -> None:
    x, y, w = float(meta["x"]), float(meta["y"]), float(meta["w"])
    cols = meta.get("col_widths") or []
    col_x = meta.get("col_x") or []
    header_h = float(meta.get("header_h", 0.0))
    row_hs = meta.get("row_heights") or []
    total_h = header_h + sum(row_hs)
    pad_x = float(meta.get("pad_x", 7.0))
    pad_y = float(meta.get("pad_y", 4.0))
    band = bool(meta.get("band", False))
    band_fill = meta.get("band_fill")
    header_fill = meta.get("header_fill")
    border = meta.get("border_color")
    border_w = float(meta.get("border_width", 0.75))
    rule = meta.get("rule_color")
    rule_w = float(meta.get("rule_width", 0.6))
    rows = meta.get("rows") or []
    header = meta.get("header") or []
    ncols = len(cols)
    # 底色
    if header_fill and header:
        _draw_geometry(canvas, x, y, w, header_h, "rect", S, {"type": "solid", "color": header_fill, "opacity": 1.0}, None)
    ycur = y + header_h
    for ri, rh in enumerate(row_hs):
        fill = None
        if band and ri % 2 == 1 and band_fill:
            fill = {"type": "solid", "color": band_fill, "opacity": 1.0}
        elif meta.get("body_fill"):
            fill = {"type": "solid", "color": meta["body_fill"], "opacity": 1.0}
        if fill:
            _draw_geometry(canvas, x, ycur, w, rh, "rect", S, fill, None)
        ycur += rh
    # 单元格级 fill 覆盖（与 PPTX 写出逻辑一致）
    if header:
        for ci, cell in enumerate(header):
            if cell.get("fill"):
                _draw_geometry(canvas, x + col_x[ci], y, cols[ci], header_h, "rect", S, {"type": "solid", "color": cell["fill"], "opacity": 1.0}, None)
    ycur = y + header_h
    for ri, rh in enumerate(row_hs):
        row = rows[ri] if ri < len(rows) else []
        for ci in range(ncols):
            cell = row[ci] if ci < len(row) else {}
            if cell.get("fill"):
                _draw_geometry(canvas, x + col_x[ci], ycur, cols[ci], rh, "rect", S, {"type": "solid", "color": cell["fill"], "opacity": 1.0}, None)
        ycur += rh
    # 线条
    dr_layer = Image.new("RGBA", (int(round(w * S)) + 4, int(round(total_h * S)) + 4), (0, 0, 0, 0))
    od = ImageDraw.Draw(dr_layer)
    ox, oy = int(round(x * S)) - 2, int(round(y * S)) - 2
    if border:
        rgba = _rgba(border, 1.0)
        bw = max(1, int(round(border_w * S)))
        if header:
            od.line([(x * S - ox, (y + header_h) * S - oy), ((x + w) * S - ox, (y + header_h) * S - oy)], fill=rgba, width=bw)
        for ri, rh in enumerate(row_hs):
            yy = (y + header_h + sum(row_hs[:ri]) + rh) * S - oy
            if ri < len(row_hs) - 1 or meta.get("outer_border"):
                od.line([(x * S - ox, yy), ((x + w) * S - ox, yy)], fill=rgba, width=bw)
        if meta.get("outer_border"):
            od.rectangle((x * S - ox, y * S - oy, (x + w) * S - ox, (y + total_h) * S - oy), outline=rgba, width=bw)
    if rule:
        rgba = _rgba(rule, 1.0)
        bw = max(1, int(round(rule_w * S)))
        # 仅列间细分隔线
        for ci in range(1, ncols):
            xx = (x + col_x[ci]) * S - ox
            od.line([(xx, (y + (header_h if header else 0) + 4) * S - oy), (xx, (y + total_h - 4) * S - oy)], fill=rgba, width=bw)
    if border or rule:
        _blit(canvas, dr_layer, ox, oy)
    # 单元格文字
    if header:
        for ci, cell in enumerate(header):
            _draw_cell_text(canvas, cell, x + col_x[ci], y, cols[ci], header_h, pad_x, pad_y, S)
    ycur = y + header_h
    for ri, rh in enumerate(row_hs):
        row = rows[ri] if ri < len(rows) else []
        for ci in range(ncols):
            cell = row[ci] if ci < len(row) else {"text": ""}
            _draw_cell_text(canvas, cell, x + col_x[ci], ycur, cols[ci], rh, pad_x, pad_y, S)
        ycur += rh


# ---------------------------------------------------------------------------
# 幻灯片渲染
# ---------------------------------------------------------------------------
def _draw_shape(canvas: Image.Image, sh: Any, S: float) -> None:
    kind = sh.kind
    meta = sh.meta or {}
    if kind in ("text", "rich"):
        _paint_text_meta(canvas, sh.x, sh.y, sh.w, sh.h, meta, S)
    elif kind == "shape":
        _draw_geometry(canvas, sh.x, sh.y, sh.w, sh.h, meta.get("geom", "rect"), S,
                       meta.get("fill"), meta.get("line"), float(meta.get("radius", 0.0) or 0.0),
                       meta.get("shadow"), meta.get("ring") or meta.get("pie"))
    elif kind == "line":
        _draw_path(canvas, [(meta["x1"], meta["y1"]), (meta["x2"], meta["y2"])], None, meta.get("line"),
                   False, S, bool(meta.get("begin_arrow")), bool(meta.get("end_arrow")))
    elif kind in ("polygon", "polyline"):
        _draw_path(canvas, meta.get("points") or [], meta.get("fill"), meta.get("line"),
                   bool(meta.get("close", kind == "polygon")), S, bool(meta.get("begin_arrow")), bool(meta.get("end_arrow")))
    elif kind in ("icon", "image", "gif"):
        path = meta.get("png") or meta.get("preview")
        if not path:
            return
        try:
            im = Image.open(path).convert("RGBA")
        except Exception:
            return
        tw = max(1, int(round(sh.w * S)))
        th = max(1, int(round(sh.h * S)))
        im = im.resize((tw, th), Image.LANCZOS)
        op = float(meta.get("opacity", 1.0) if kind != "icon" else 1.0)
        if op < 0.999:
            a = im.getchannel("A").point(lambda v, _op=op: int(v * _op))
            im.putalpha(a)
        _blit(canvas, im, int(round(sh.x * S)), int(round(sh.y * S)))
    elif kind == "table":
        _draw_table(canvas, meta, S)


def render_slide(deck: Any, slide: Any, out_path: str | Path) -> str:
    """把 Slide 的 IR 渲染为 PNG（默认 1920x1080）。返回输出路径。"""
    W_pt = float(getattr(deck, "width", 960.0) or 960.0)
    H_pt = float(getattr(deck, "height", 540.0) or 540.0)
    theme = deck.theme
    final_w = PREVIEW_WIDTH
    final_scale = final_w / W_pt
    final_h = int(round(H_pt * final_scale))
    S = final_scale * _SUPERSAMPLE
    cw, ch = int(math.ceil(W_pt * S)), int(math.ceil(H_pt * S))
    bg = theme.c("bg")
    canvas = Image.new("RGBA", (cw, ch), _rgba(bg, 1.0))
    for sh in slide.shapes:
        try:
            _draw_shape(canvas, sh, S)
        except Exception as exc:  # 预览单个图元失败不应中断整页
            try:
                sh.meta.setdefault("preview_error", repr(exc))
            except Exception:
                pass
    out = Image.new("RGB", (final_w, final_h), hex_to_rgb(bg))
    out.paste(canvas.convert("RGB").resize((final_w, final_h), Image.LANCZOS))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, format="PNG", optimize=False, compress_level=6)
    return str(out_path)


# ---------------------------------------------------------------------------
# 文本化预览（无图形界面环境下自检构图：亮度 ASCII）
# ---------------------------------------------------------------------------
def ascii_preview(image_path: str | Path, cols: int = 100, aspect: float = 0.48,
                  invert: bool = False, chars: str = " .:-=+*#%@") -> str:
    """把 PNG 缩成亮度 ASCII 图，便于在纯文本终端检查构图/留白/块面分布。"""
    im = Image.open(image_path).convert("L")
    w, h = im.size
    rows = max(1, int(round(cols * (h / w) * aspect)))
    small = im.resize((cols, rows), Image.LANCZOS)
    pix = small.load()
    n = len(chars) - 1
    lines: list[str] = []
    for y in range(rows):
        row = []
        for x in range(cols):
            v = pix[x, y] / 255.0
            if invert:
                v = 1.0 - v
            row.append(chars[min(n, max(0, int(round(v * n))))])
        lines.append("".join(row))
    return "\n".join(lines)

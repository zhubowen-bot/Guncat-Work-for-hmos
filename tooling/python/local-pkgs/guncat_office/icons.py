# -*- coding: utf-8 -*-
"""guncat_office.icons — 内置线性图标库（Pillow 4x 超采样绘制 + 磁盘缓存）。

设计约定
--------
* 24 x 24 设计网格，线性风格（圆头端点、圆角转折），无 emoji、无字体图标依赖；
* 每个图标先以 4x 超采样绘制，再 LANCZOS 下采样为 PNG（透明底、单色或指定 alpha）；
* icon_png(name, color, px, stroke, opacity) 返回缓存 PNG 路径；同一组参数复用同一文件；
* PPT 与预览共用同一张 PNG，保证图标颜色、粗细、尺寸一致；
* 缓存目录优先 GUNCAT_ICON_CACHE 环境变量，其次系统临时目录，最后回退到包目录。

用法::

    from guncat_office import icons
    path = icons.icon_png("rocket", color="E7B45A", px=128, stroke=1.75)
    icons.list_icons()   # 所有可用名称（含别名）
"""
from __future__ import annotations

import hashlib
import math
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "ICON_NAMES", "ICON_VERSION", "ICON_VIEWBOX", "list_icons", "has_icon",
    "icon_png", "get_icon_path", "clear_cache", "cache_dir",
]

ICON_VERSION = "2"
ICON_VIEWBOX = 24.0
_SUPERSAMPLE = 4

# ---------------------------------------------------------------------------
# 几何采样辅助
# ---------------------------------------------------------------------------
Point = tuple[float, float]


def _cubic(p0: Point, c1: Point, c2: Point, p3: Point, n: int = 22) -> list[Point]:
    out: list[Point] = []
    for i in range(1, n + 1):
        t = i / n
        mt = 1.0 - t
        a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
        out.append((a * p0[0] + b * c1[0] + c * c2[0] + d * p3[0],
                    a * p0[1] + b * c1[1] + c * c2[1] + d * p3[1]))
    return out


def _arc_pts(cx: float, cy: float, rx: float, ry: float, a0: float, a1: float,
             n: Optional[int] = None) -> list[Point]:
    sweep = a1 - a0
    if n is None:
        n = max(6, int(abs(sweep) / 8.0) + 2)
    out: list[Point] = []
    for i in range(n + 1):
        a = math.radians(a0 + sweep * i / n)
        out.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return out


def _path_subpaths(cmds: Sequence[tuple]) -> list[tuple[list[Point], bool]]:
    """把 M/L/C/Q/Z 命令解析成若干折线子路径：[(points, closed), ...]。"""
    subs: list[tuple[list[Point], bool]] = []
    cur: list[Point] = []
    pos: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    closed = False
    i = 0
    n_cmd = len(cmds)
    while i < n_cmd:
        c = cmds[i]
        op = c[0]
        if op == "M":
            if cur:
                subs.append((cur, closed))
            pos = (float(c[1]), float(c[2]))
            start = pos
            cur = [pos]
            closed = False
            i += 1
        elif op == "L":
            pos = (float(c[1]), float(c[2]))
            cur.append(pos)
            i += 1
        elif op == "C":
            if len(c) == 3 and i + 2 < n_cmd and cmds[i + 1][0] == "C" and cmds[i + 2][0] == "L":
                # 简写：("C", 控制点1), ("C", 控制点2), ("L", 终点) 组成一段三次贝塞尔
                c1 = (float(c[1]), float(c[2]))
                nxt = cmds[i + 1]
                endc = cmds[i + 2]
                c2 = (float(nxt[1]), float(nxt[2]))
                end = (float(endc[1]), float(endc[2]))
                cur.extend(_cubic(pos, c1, c2, end))
                pos = end
                i += 3
                continue
            c1 = (float(c[1]), float(c[2]))
            c2 = (float(c[3]), float(c[4]))
            end = (float(c[5]), float(c[6]))
            cur.extend(_cubic(pos, c1, c2, end))
            pos = end
            i += 1
        elif op == "Q":
            c1 = (float(c[1]), float(c[2]))
            end = (float(c[3]), float(c[4]))
            cc1 = (pos[0] + 2.0 / 3.0 * (c1[0] - pos[0]), pos[1] + 2.0 / 3.0 * (c1[1] - pos[1]))
            cc2 = (end[0] + 2.0 / 3.0 * (c1[0] - end[0]), end[1] + 2.0 / 3.0 * (c1[1] - end[1]))
            cur.extend(_cubic(pos, cc1, cc2, end))
            pos = end
            i += 1
        elif op == "Z":
            cur.append(start)
            pos = start
            closed = True
            i += 1
        else:
            i += 1
    if cur:
        subs.append((cur, closed))
    return subs


def _capsule_pts(x1: float, y1: float, x2: float, y2: float, r: float) -> list[Point]:
    ang = math.degrees(math.atan2(y2 - y1, x2 - x1))
    pts: list[Point] = []
    pts.extend(_arc_pts(x2, y2, r, r, ang - 90, ang + 90, 14))
    pts.extend(_arc_pts(x1, y1, r, r, ang + 90, ang + 270, 14))
    pts.append(pts[0])
    return pts


def _star_pts(cx: float = 12.0, cy: float = 12.4, ro: float = 9.0, ri: float = 3.9,
              n: int = 5, rot: float = -90.0) -> list[Point]:
    pts: list[Point] = []
    for i in range(n * 2):
        r = ro if i % 2 == 0 else ri
        a = math.radians(rot + i * 180.0 / n)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    pts.append(pts[0])
    return pts


# ---------------------------------------------------------------------------
# 图标定义（24x24 网格）
# 图元：line / poly / path / circle / dot / rect / arc / earc / capsule / fillpath
# ---------------------------------------------------------------------------
def _defs() -> dict[str, list[tuple]]:
    d: dict[str, list[tuple]] = {}

    # ---- 箭头与方向 -------------------------------------------------------
    d["arrow-right"] = [("line", [(4, 12), (20, 12)]), ("line", [(14, 6), (20, 12), (14, 18)])]
    d["arrow-left"] = [("line", [(20, 12), (4, 12)]), ("line", [(10, 6), (4, 12), (10, 18)])]
    d["arrow-up"] = [("line", [(12, 20), (12, 4)]), ("line", [(6, 10), (12, 4), (18, 10)])]
    d["arrow-down"] = [("line", [(12, 4), (12, 20)]), ("line", [(6, 14), (12, 20), (18, 14)])]
    d["arrow-up-right"] = [("line", [(6, 18), (18, 6)]), ("line", [(8, 6), (18, 6), (18, 16)])]
    d["arrow-down-right"] = [("line", [(6, 6), (18, 18)]), ("line", [(18, 8), (18, 18), (8, 18)])]
    d["arrow-down-left"] = [("line", [(18, 6), (6, 18)]), ("line", [(6, 18), (6, 8), (16, 8)])]
    d["chevron-right"] = [("line", [(9, 5), (16, 12), (9, 19)])]
    d["chevron-left"] = [("line", [(15, 5), (8, 12), (15, 19)])]
    d["chevron-down"] = [("line", [(5, 9), (12, 16), (19, 9)])]
    d["chevron-up"] = [("line", [(5, 15), (12, 8), (19, 15)])]
    d["trending-up"] = [("line", [(3, 17), (9, 11), (13, 15), (21, 7)]), ("line", [(15, 7), (21, 7), (21, 13)])]
    d["trending-down"] = [("line", [(3, 7), (9, 13), (13, 9), (21, 17)]), ("line", [(15, 17), (21, 17), (21, 11)])]
    d["refresh"] = [("arc", 12, 12, 8, 190, 320, True), ("arc", 12, 12, 8, 10, 140, True)]
    d["download"] = [("line", [(12, 3), (12, 15)]), ("line", [(7, 10), (12, 15), (17, 10)]),
                     ("line", [(4, 16), (4, 20), (20, 20), (20, 16)])]
    d["upload"] = [("line", [(12, 16), (12, 4)]), ("line", [(7, 9), (12, 4), (17, 9)]),
                   ("line", [(4, 16), (4, 20), (20, 20), (20, 16)])]
    d["maximize"] = [("line", [(4, 9), (4, 4), (9, 4)]), ("line", [(15, 4), (20, 4), (20, 9)]),
                     ("line", [(20, 15), (20, 20), (15, 20)]), ("line", [(9, 20), (4, 20), (4, 15)])]

    # ---- 数据与图表 -------------------------------------------------------
    d["chart-bar"] = [("line", [(4, 3.5), (4, 20), (20.5, 20)]),
                      ("line", [(8.2, 20), (8.2, 12)], 2.0),
                      ("line", [(12.2, 20), (12.2, 7)], 2.0),
                      ("line", [(16.2, 20), (16.2, 10)], 2.0)]
    d["chart-line"] = [("line", [(4, 3.5), (4, 20), (20.5, 20)]),
                       ("line", [(6.6, 15.2), (10.2, 11), (13.2, 13.2), (18.4, 6.8)]),
                       ("dot", 18.4, 6.8, 1.15)]
    d["chart-pie"] = [("circle", 12, 12, 8.5), ("line", [(12, 12), (12, 3.5)]),
                      ("line", [(12, 12), (19.4, 16.3)])]
    d["activity"] = [("line", [(3, 12), (7, 12), (9.5, 5), (13.5, 19), (16, 12), (21, 12)])]
    d["database"] = [("ellipse", 12, 5.6, 7.6, 2.8), ("line", [(4.4, 5.6), (4.4, 18.4)]),
                     ("line", [(19.6, 5.6), (19.6, 18.4)]),
                     ("earc", 12, 12, 7.6, 2.8, 0, 180), ("earc", 12, 18.4, 7.6, 2.8, 0, 180)]
    d["cpu"] = [("rect", 6.2, 6.2, 11.6, 11.6, 2.2), ("rect", 9.4, 9.4, 5.2, 5.2, 1.0),
                ("line", [(9.2, 2.8), (9.2, 6.2)]), ("line", [(12, 2.8), (12, 6.2)]), ("line", [(14.8, 2.8), (14.8, 6.2)]),
                ("line", [(9.2, 17.8), (9.2, 21.2)]), ("line", [(12, 17.8), (12, 21.2)]), ("line", [(14.8, 17.8), (14.8, 21.2)]),
                ("line", [(2.8, 9.2), (6.2, 9.2)]), ("line", [(2.8, 12), (6.2, 12)]), ("line", [(2.8, 14.8), (6.2, 14.8)]),
                ("line", [(17.8, 9.2), (21.2, 9.2)]), ("line", [(17.8, 12), (21.2, 12)]), ("line", [(17.8, 14.8), (21.2, 14.8)])]
    d["network"] = [("circle", 12, 12, 2.5), ("circle", 5, 5, 2.2), ("circle", 19, 5, 2.2),
                    ("circle", 5, 19, 2.2), ("circle", 19, 19, 2.2),
                    ("line", [(10.2, 10.2), (6.6, 6.6)]), ("line", [(13.8, 10.2), (17.4, 6.6)]),
                    ("line", [(10.2, 13.8), (6.6, 17.4)]), ("line", [(13.8, 13.8), (17.4, 17.4)])]
    d["flow"] = [("rect", 2.4, 8, 5.6, 8, 1.5), ("rect", 9.2, 8, 5.6, 8, 1.5), ("rect", 16, 8, 5.6, 8, 1.5),
                 ("line", [(8, 12), (9.2, 12)]), ("line", [(14.8, 12), (16, 12)])]
    d["layers"] = [("poly", [(12, 3), (21, 8), (12, 13), (3, 8)]),
                   ("line", [(3, 12), (12, 17), (21, 12)]), ("line", [(3, 16), (12, 21), (21, 16)])]
    d["grid"] = [("rect", 4, 4, 6.5, 6.5, 1.5), ("rect", 13.5, 4, 6.5, 6.5, 1.5),
                 ("rect", 4, 13.5, 6.5, 6.5, 1.5), ("rect", 13.5, 13.5, 6.5, 6.5, 1.5)]
    d["filter"] = [("poly", [(4, 5), (20, 5), (14, 12.5), (14, 19), (10, 21), (10, 12.5)])]
    d["sliders"] = [("line", [(4, 7), (20, 7)]), ("circle", 9, 7, 2.4),
                    ("line", [(4, 12), (20, 12)]), ("circle", 15, 12, 2.4),
                    ("line", [(4, 17), (20, 17)]), ("circle", 8, 17, 2.4)]

    # ---- 人物与沟通 -------------------------------------------------------
    d["user"] = [("circle", 12, 8, 3.8),
                 ("path", [("M", 4.6, 20), ("C", 4.6, 15.4), ("C", 7.8, 13.2), ("L", 12, 13.2)]),
                 ("path", [("M", 12, 13.2), ("C", 16.2, 13.2), ("C", 19.4, 15.4), ("L", 19.4, 20)])]
    d["users"] = [("circle", 9.2, 8, 3.3),
                  ("path", [("M", 3.2, 19.6), ("C", 3.2, 15.3), ("C", 5.6, 13.2), ("L", 9.2, 13.2)]),
                  ("path", [("M", 9.2, 13.2), ("C", 12.8, 13.2), ("C", 15.2, 15.3), ("L", 15.2, 19.6)]),
                  ("arc", 17.4, 8.2, 2.7, -78, 72),
                  ("path", [("M", 17.3, 13.5), ("C", 19.6, 14.1), ("C", 21, 16.3), ("L", 21, 19.6)])]
    d["message-circle"] = [("path", [("M", 20.5, 11.6),
                                     ("C", 20.5, 16.3), ("C", 16.7, 20.1), ("L", 12, 20.1),
                                     ("C", 10.6, 20.1), ("C", 9.3, 19.7), ("L", 8.2, 19.1),
                                     ("L", 3.8, 20.4), ("L", 5.2, 16.2),
                                     ("C", 4.2, 14.9), ("C", 3.5, 13.3), ("L", 3.5, 11.6),
                                     ("C", 3.5, 6.9), ("C", 7.3, 3.1), ("L", 12, 3.1),
                                     ("C", 16.7, 3.1), ("C", 20.5, 6.9), ("L", 20.5, 11.6), ("Z",)]),
                           ("dot", 8.4, 11.7, 0.95), ("dot", 12, 11.7, 0.95), ("dot", 15.6, 11.7, 0.95)]
    d["message-square"] = [("path", [("M", 6, 4), ("L", 18, 4),
                                     ("C", 19.5, 4), ("C", 20.5, 5), ("L", 20.5, 6.5),
                                     ("L", 20.5, 14), ("C", 20.5, 15.5), ("C", 19.5, 16.5), ("L", 18, 16.5),
                                     ("L", 12.5, 16.5), ("L", 8, 20.5), ("L", 8, 16.5), ("L", 6, 16.5),
                                     ("C", 4.5, 16.5), ("C", 3.5, 15.5), ("L", 3.5, 14),
                                     ("L", 3.5, 6.5), ("C", 3.5, 5), ("C", 4.5, 4), ("L", 6, 4), ("Z",)])]
    d["mail"] = [("rect", 3, 5.5, 18, 13, 2.2), ("line", [(3.6, 7), (12, 13), (20.4, 7)])]
    d["send"] = [("poly", [(21.2, 2.8), (2.8, 10.4), (9.6, 13.4), (20, 4.2), (12.2, 14.4), (14.8, 20.8)])]
    d["bell"] = [("path", [("M", 6, 9.2), ("C", 6, 5.6), ("C", 8.5, 3.4), ("L", 12, 3.4),
                           ("C", 15.5, 3.4), ("C", 18, 5.6), ("L", 18, 9.2),
                           ("C", 18, 14.8), ("C", 20.4, 16.6), ("L", 20.4, 17),
                           ("L", 3.6, 17), ("C", 3.6, 16.6), ("C", 6, 14.8), ("L", 6, 9.2), ("Z",)]),
                  ("path", [("M", 10, 19.4), ("C", 10.5, 21.6), ("C", 13.5, 21.6), ("L", 14, 19.4)])]
    d["link"] = [("capsule", 9.45, 14.55, 12.28, 11.72, 3.55), ("capsule", 11.72, 12.28, 14.55, 9.45, 3.55)]

    # ---- 时间与位置 -------------------------------------------------------
    d["clock"] = [("circle", 12, 12, 8.5), ("line", [(12, 7), (12, 12), (15.6, 14.1)])]
    d["calendar"] = [("rect", 3.5, 5, 17, 15, 2.2), ("line", [(3.5, 9.6), (20.5, 9.6)]),
                     ("line", [(8, 3), (8, 6.4)]), ("line", [(16, 3), (16, 6.4)]),
                     ("dot", 8, 13.4, 0.9), ("dot", 12, 13.4, 0.9), ("dot", 16, 13.4, 0.9),
                     ("dot", 8, 17, 0.9), ("dot", 12, 17, 0.9)]
    d["compass"] = [("circle", 12, 12, 8.5), ("poly", [(15.8, 8.2), (13.6, 13.6), (8.2, 15.8), (10.4, 10.4)])]
    d["map-pin"] = [("path", [("M", 12, 21.4), ("C", 12, 21.4), ("C", 5, 15.5), ("L", 5, 10),
                              ("C", 5, 6.2), ("C", 8, 3.2), ("L", 12, 3.2),
                              ("C", 16, 3.2), ("C", 19, 6.2), ("L", 19, 10),
                              ("C", 19, 15.5), ("C", 12, 21.4), ("L", 12, 21.4), ("Z",)]),
                     ("circle", 12, 10, 2.5)]
    d["globe"] = [("circle", 12, 12, 8.5), ("ellipse", 12, 12, 3.5, 8.5),
                  ("line", [(3.5, 12), (20.5, 12)]),
                  ("path", [("M", 4.4, 8), ("C", 8, 9.7), ("C", 16, 9.7), ("L", 19.6, 8)]),
                  ("path", [("M", 4.4, 16), ("C", 8, 14.3), ("C", 16, 14.3), ("L", 19.6, 16)])]

    # ---- 符号与状态 -------------------------------------------------------
    d["target"] = [("circle", 12, 12, 8.5), ("circle", 12, 12, 4.8), ("dot", 12, 12, 1.6)]
    d["check"] = [("line", [(4.5, 12.6), (9.5, 17.6), (19.5, 6.6)])]
    d["check-circle"] = [("circle", 12, 12, 8.8), ("line", [(8, 12.3), (11, 15.3), (16.2, 9.4)])]
    d["x"] = [("line", [(6, 6), (18, 18)]), ("line", [(18, 6), (6, 18)])]
    d["plus"] = [("line", [(12, 5), (12, 19)]), ("line", [(5, 12), (19, 12)])]
    d["minus"] = [("line", [(5, 12), (19, 12)])]
    d["star"] = [("poly", _star_pts())]
    d["sparkles"] = [("path", [("M", 10.6, 2.8), ("C", 11.2, 7.8), ("C", 12.8, 9.4), ("L", 17.8, 10),
                               ("C", 12.8, 10.6), ("C", 11.2, 12.2), ("L", 10.6, 17.2),
                               ("C", 10, 12.2), ("C", 8.4, 10.6), ("L", 3.4, 10),
                               ("C", 8.4, 9.4), ("C", 10, 7.8), ("L", 10.6, 2.8), ("Z",)]),
                     ("line", [(18.4, 14.6), (18.4, 20.2)]), ("line", [(15.6, 17.4), (21.2, 17.4)])]
    d["heart"] = [("path", [("M", 12, 20.6), ("C", 12, 20.6), ("C", 3, 15), ("L", 3, 8.8),
                            ("C", 3, 5.8), ("C", 5.3, 3.5), ("L", 8.2, 3.5),
                            ("C", 9.9, 3.5), ("C", 11.3, 4.4), ("L", 12, 5.8),
                            ("C", 12.7, 4.4), ("C", 14.1, 3.5), ("L", 15.8, 3.5),
                            ("C", 18.7, 3.5), ("C", 21, 5.8), ("L", 21, 8.8),
                            ("C", 21, 15), ("C", 12, 20.6), ("L", 12, 20.6), ("Z",)])]
    d["play"] = [("poly", [(7.4, 4.6), (19.6, 12), (7.4, 19.4)])]
    d["pause"] = [("rect", 6.6, 5, 3.8, 14, 1.4), ("rect", 13.6, 5, 3.8, 14, 1.4)]
    d["eye"] = [("path", [("M", 2.4, 12), ("C", 5, 7.1), ("C", 8.3, 5), ("L", 12, 5),
                          ("C", 15.7, 5), ("C", 19, 7.1), ("L", 21.6, 12),
                          ("C", 19, 16.9), ("C", 15.7, 19), ("L", 12, 19),
                          ("C", 8.3, 19), ("C", 5, 16.9), ("L", 2.4, 12), ("Z",)]),
                  ("circle", 12, 12, 3.2)]
    d["bookmark"] = [("path", [("M", 6.5, 20.4), ("L", 6.5, 4.4), ("C", 6.5, 4.2), ("C", 6.5, 4), ("L", 7, 4),
                               ("L", 17, 4), ("C", 17.5, 4), ("C", 17.5, 4.2), ("L", 17.5, 4.4),
                               ("L", 17.5, 20.4), ("L", 12, 16.2), ("L", 6.5, 20.4), ("Z",)])]
    d["flag"] = [("line", [(5.5, 21), (5.5, 3.8)]),
                 ("path", [("M", 5.5, 4.6), ("C", 8.5, 2.6), ("C", 11, 6.4), ("L", 14, 4.8),
                           ("C", 16.5, 3.5), ("C", 18.5, 4), ("L", 20, 5.4), ("L", 20, 14.6),
                           ("C", 18.5, 13.2), ("C", 16.5, 12.7), ("L", 14, 14),
                           ("C", 11, 15.6), ("C", 8.5, 11.8), ("L", 5.5, 13.7)])]
    d["bolt"] = [("poly", [(13.4, 2.4), (5.2, 13.2), (10.8, 13.2), (10.4, 21.6), (18.8, 10.8), (13.2, 10.8)])]
    d["diamond"] = [("poly", [(12, 3), (21, 12), (12, 21), (3, 12)])]

    # ---- 信息安全与钥匙 ---------------------------------------------------
    d["shield"] = [("path", [("M", 12, 2.8), ("L", 4, 6), ("L", 4, 11.6),
                             ("C", 4, 16), ("C", 7.5, 19.6), ("L", 12, 21.2),
                             ("C", 16.5, 19.6), ("C", 20, 16), ("L", 20, 11.6),
                             ("L", 20, 6), ("L", 12, 2.8), ("Z",)]),
                    ("line", [(8.6, 11.8), (11, 14.2), (15.5, 9.6)])]
    d["lock"] = [("rect", 5, 10.6, 14, 9.8, 2.2),
                 ("path", [("M", 8.2, 10.6), ("L", 8.2, 7.6), ("C", 8.2, 2.8), ("C", 15.8, 2.8), ("L", 15.8, 7.6), ("L", 15.8, 10.6)]),
                 ("dot", 12, 15.3, 1.3), ("line", [(12, 16.3), (12, 18)])]
    d["key"] = [("circle", 8, 15.8, 3.9), ("line", [(10.9, 13), (19.5, 4.4)]),
                ("line", [(15.2, 8.7), (17.6, 11.1)]), ("line", [(12.4, 11.5), (14.6, 13.7)])]
    d["search"] = [("circle", 10.5, 10.5, 6.5), ("line", [(15.4, 15.4), (20.6, 20.6)])]

    # ---- 编辑与开发 -------------------------------------------------------
    d["code"] = [("line", [(8, 7), (3, 12), (8, 17)]), ("line", [(16, 7), (21, 12), (16, 17)]), ("line", [(13.6, 4.8), (10.4, 19.2)])]
    d["terminal"] = [("rect", 3, 4.5, 18, 15, 2.4), ("line", [(7, 9.4), (11, 12.4), (7, 15.4)]), ("line", [(13, 15.4), (17, 15.4)])]
    d["file-text"] = [("path", [("M", 13.4, 3), ("L", 6.4, 3), ("C", 5.3, 3), ("C", 4.4, 3.9), ("L", 4.4, 5),
                                ("L", 4.4, 19), ("C", 4.4, 20.1), ("C", 5.3, 21), ("L", 6.4, 21),
                                ("L", 17.6, 21), ("C", 18.7, 21), ("C", 19.6, 20.1), ("L", 19.6, 19),
                                ("L", 19.6, 9.2), ("L", 13.4, 3), ("Z",)]),
                    ("line", [(13.4, 3), (13.4, 9.2), (19.6, 9.2)]),
                    ("line", [(8, 13), (16, 13)]), ("line", [(8, 17), (13.2, 17)])]
    d["book-open"] = [("path", [("M", 12, 6.6), ("C", 10, 4.9), ("C", 6.8, 4.5), ("L", 3.5, 5.3),
                                ("L", 3.5, 19), ("C", 6.8, 18.2), ("C", 10, 18.5), ("L", 12, 20.2)]),
                      ("path", [("M", 12, 6.6), ("C", 14, 4.9), ("C", 17.2, 4.5), ("L", 20.5, 5.3),
                                ("L", 20.5, 19), ("C", 17.2, 18.2), ("C", 14, 18.5), ("L", 12, 20.2)]),
                      ("line", [(12, 6.6), (12, 20.2)])]
    d["award"] = [("circle", 12, 9.1, 5.6), ("line", [(8.4, 13.8), (7, 21), (12, 18.4), (17, 21), (15.6, 13.8)]),
                  ("dot", 12, 9.1, 1.5)]
    d["rocket"] = [("path", [("M", 12, 2.8), ("C", 15.3, 5.2), ("C", 17.2, 9), ("L", 17.2, 13.4),
                             ("L", 17.2, 16.8), ("L", 6.8, 16.8), ("L", 6.8, 13.4),
                             ("C", 6.8, 9), ("C", 8.7, 5.2), ("L", 12, 2.8), ("Z",)]),
                    ("circle", 12, 10, 2.2),
                    ("line", [(6.8, 12.4), (3.5, 15.4), (3.5, 19.4), (6.8, 17)]),
                    ("line", [(17.2, 12.4), (20.5, 15.4), (20.5, 19.4), (17.2, 17)]),
                    ("line", [(10, 19.6), (12, 22.2), (14, 19.6)])]
    d["lightbulb"] = [("path", [("M", 9.5, 18), ("C", 9.5, 15.5), ("C", 7, 14), ("L", 7, 10.8),
                                ("C", 7, 7), ("C", 9.3, 4.3), ("L", 12, 4.3),
                                ("C", 14.7, 4.3), ("C", 17, 7), ("L", 17, 10.8),
                                ("C", 17, 14), ("C", 14.5, 15.5), ("L", 14.5, 18), ("Z",)]),
                      ("line", [(9.7, 21), (14.3, 21)]),
                      ("line", [(10.6, 9.2), (12, 11.2), (13.4, 9.2)])]
    d["cloud"] = [("path", [("M", 7.2, 18.6), ("C", 4.6, 18.6), ("C", 2.8, 16.6), ("L", 2.8, 14.3),
                            ("C", 2.8, 12.1), ("C", 4.3, 10.4), ("L", 6.5, 10.1),
                            ("C", 7.2, 6.9), ("C", 9.9, 4.5), ("L", 13, 4.5),
                            ("C", 16.7, 4.5), ("C", 19.7, 7.4), ("L", 19.7, 11.1),
                            ("C", 21, 11.7), ("C", 21.8, 13), ("L", 21.8, 14.6),
                            ("C", 21.8, 16.8), ("C", 20, 18.6), ("L", 17.8, 18.6), ("Z",)])]
    return d


_ICONS: dict[str, list[tuple]] = _defs()
ICON_ALIASES: dict[str, str] = {
    # 常见命名差异的统一入口
    "zap": "bolt", "flash": "bolt", "settings": "sliders", "sliders-horizontal": "sliders",
    "bar-chart": "chart-bar", "chart-column": "chart-bar", "chart": "chart-bar",
    "line-chart": "chart-line", "chart-line-up": "chart-line",
    "pie": "chart-pie", "pie-chart": "chart-pie", "donut-chart": "chart-pie", "doughnut": "chart-pie",
    "shield-check": "shield", "circle-check": "check-circle", "checkmark": "check",
    "close": "x", "cross": "x", "user-circle": "user", "person": "user", "people": "users",
    "chat": "message-circle", "comment": "message-circle", "email": "mail", "envelope": "mail",
    "paper-plane": "send", "notification": "bell", "alarm": "bell",
    "location": "map-pin", "earth": "globe", "world": "globe",
    "lock-closed": "lock", "magnifier": "search", "magnifying-glass": "search",
    "reload": "refresh", "sync": "refresh", "rotate": "refresh",
    "trend-up": "trending-up", "trend-down": "trending-down",
    "sparkle": "sparkles", "spark": "sparkles", "ai": "sparkles", "magic": "sparkles",
    "idea": "lightbulb", "bulb": "lightbulb", "rocket-launch": "rocket",
    "database-stack": "database", "chip": "cpu", "processor": "cpu",
    "share": "network", "nodes": "network", "sitemap": "flow", "workflow": "flow",
    "stack": "layers", "layout-grid": "grid", "book": "book-open", "document": "file-text",
    "file": "file-text", "medal": "award", "trophy": "award", "pulse": "activity",
    "waveform": "activity", "clock-time": "clock", "schedule": "calendar",
    "compass-rose": "compass", "expand": "maximize", "fullscreen": "maximize",
    "badge-check": "check-circle",
}

_RESOLVED: dict[str, list[tuple]] = {}
for _name, _prims in _ICONS.items():
    _RESOLVED[_name] = _prims
for _alias, _target in ICON_ALIASES.items():
    if _target in _ICONS and _alias not in _RESOLVED:
        _RESOLVED[_alias] = _ICONS[_target]

ICON_NAMES: list[str] = sorted(_RESOLVED)
CANONICAL_ICONS: list[str] = sorted(_ICONS)


def list_icons() -> list[str]:
    """返回所有可用图标名称（含别名，按字母排序）。"""
    return list(ICON_NAMES)


def has_icon(name: str) -> bool:
    return str(name) in _RESOLVED


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _render(name: str, color_hex: str, px: int, stroke: float, opacity: float):
    from PIL import Image, ImageDraw

    prims = _RESOLVED[name]
    size = px * _SUPERSAMPLE
    k = size / ICON_VIEWBOX
    rgb = (int(color_hex[0:2], 16), int(color_hex[2:4], 16), int(color_hex[4:6], 16))
    fill = rgb + (int(round(_clamp(opacity, 0.0, 1.0) * 255)),)
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    def sc(pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] * k, pt[1] * k)

    def stroke_pts(pts: Sequence[Point], mult: float = 1.0) -> None:
        if len(pts) < 2:
            return
        w = max(1, int(round(stroke * mult * k)))
        q = [sc(p) for p in pts]
        d.line(q, fill=fill, width=w, joint="curve")
        r = w / 2.0
        for (x, y) in q:
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    for prim in prims:
        kind = prim[0]
        if kind == "line":
            stroke_pts(prim[1], prim[2] if len(prim) > 2 else 1.0)
        elif kind == "poly":
            stroke_pts(list(prim[1]) + [prim[1][0]])
        elif kind == "path":
            for pts, _closed in _path_subpaths(prim[1]):
                stroke_pts(pts)
        elif kind == "circle":
            cx, cy, r = prim[1], prim[2], prim[3]
            w = max(1, int(round(stroke * k)))
            d.ellipse(((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k), outline=fill, width=w)
        elif kind == "dot":
            cx, cy, r = prim[1], prim[2], prim[3]
            d.ellipse(((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k), fill=fill)
        elif kind == "ellipse":
            cx, cy, rx, ry = prim[1], prim[2], prim[3], prim[4]
            w = max(1, int(round(stroke * k)))
            d.ellipse(((cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k), outline=fill, width=w)
        elif kind == "rect":
            x, y, w_, h_, r = prim[1], prim[2], prim[3], prim[4], prim[5]
            wpx = max(1, int(round(stroke * k)))
            d.rounded_rectangle((x * k, y * k, (x + w_) * k, (y + h_) * k), radius=r * k, outline=fill, width=wpx)
        elif kind == "arc":
            cx, cy, r, a0, a1 = prim[1], prim[2], prim[3], prim[4], prim[5]
            arrow = bool(prim[6]) if len(prim) > 6 else False
            pts = _arc_pts(cx, cy, r, r, a0, a1)
            stroke_pts(pts)
            if arrow:
                ex, ey = pts[-1]
                tx = -math.sin(math.radians(a1))
                ty = math.cos(math.radians(a1))
                L = 2.3
                for sgn in (-1, 1):
                    ang = sgn * math.radians(32)
                    bx = -(tx * math.cos(ang) - ty * math.sin(ang))
                    by = -(tx * math.sin(ang) + ty * math.cos(ang))
                    stroke_pts([(ex, ey), (ex + bx * L, ey + by * L)], 0.92)
        elif kind == "earc":
            cx, cy, rx, ry, a0, a1 = prim[1], prim[2], prim[3], prim[4], prim[5], prim[6]
            stroke_pts(_arc_pts(cx, cy, rx, ry, a0, a1))
        elif kind == "capsule":
            stroke_pts(_capsule_pts(prim[1], prim[2], prim[3], prim[4], prim[5]))
        elif kind == "fillpath":
            for pts, _closed in _path_subpaths(prim[1]):
                if len(pts) >= 3:
                    d.polygon([sc(p) for p in pts], fill=fill)
        else:  # pragma: no cover - 防御性
            raise ValueError(f"unknown icon primitive: {kind!r}")
    out = im.resize((px, px), Image.LANCZOS)
    # LANCZOS 在边缘可能产生 alpha 过冲；按目标 opacity 夹紧，保证透明度语义准确
    if opacity < 0.999:
        amax = int(round(_clamp(opacity, 0.0, 1.0) * 255))
        out.putalpha(out.getchannel("A").point(lambda v, _m=amax: min(v, _m)))
    return out


# ---------------------------------------------------------------------------
# 磁盘缓存
# ---------------------------------------------------------------------------
_CACHE_LOCK = threading.Lock()
_CACHE_DIR: Optional[Path] = None


def _writable_dir(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / f".probe_{os.getpid()}_{threading.get_ident()}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except Exception:
        return False


def cache_dir(cache_dir: Optional[str | os.PathLike] = None) -> Path:
    """返回可用缓存目录（优先显式参数 / 环境变量 / 临时目录 / 包目录）。"""
    global _CACHE_DIR
    candidates: list[Path] = []
    if cache_dir is not None:
        candidates.append(Path(cache_dir))
    env = os.environ.get("GUNCAT_ICON_CACHE")
    if env:
        candidates.append(Path(env))
    if _CACHE_DIR is not None:
        candidates.append(_CACHE_DIR)
    candidates.append(Path(tempfile.gettempdir()) / "guncat_office_icons")
    candidates.append(Path(__file__).resolve().parent / "_icon_cache")
    for c in candidates:
        try:
            if _writable_dir(c):
                if cache_dir is None and _CACHE_DIR is None:
                    _CACHE_DIR = c
                return c
        except Exception:
            continue
    raise OSError("no writable cache directory available for icons")


def icon_png(name: str, color: str = "1A1714", px: int = 96, stroke: float = 1.75,
             opacity: float = 1.0, cache_dir: Optional[str | os.PathLike] = None) -> str:
    """绘制（或复用缓存的）线性图标 PNG，返回文件路径。

    参数
    ----
    name    : 图标名（见 list_icons()，含常用别名）
    color   : HEX / 主题色值（6 位或 #RGB）
    px      : 输出 PNG 像素边长（建议为目标 pt 尺寸的 4 倍，如 24pt -> 96px）
    stroke  : 线宽，单位为 24 网格单位（1.5-2.0 为佳）
    opacity : 0-1 像素 alpha
    """
    from .core import normalize_color

    key_name = str(name).strip()
    if key_name not in _RESOLVED:
        import difflib
        near = difflib.get_close_matches(key_name, ICON_NAMES, n=5)
        hint = ("; did you mean: " + ", ".join(near)) if near else ""
        raise KeyError(f"unknown icon {name!r}{hint}; see guncat_office.icons.list_icons()")
    color_hex = normalize_color(color)
    px_i = int(round(_clamp(float(px), 16, 2048)))
    stroke_f = round(_clamp(float(stroke), 0.5, 4.0), 3)
    op_f = round(_clamp(float(opacity), 0.0, 1.0), 3)
    key = f"{key_name}|{color_hex}|{px_i}|{stroke_f:.3f}|{op_f:.3f}|v{ICON_VERSION}"
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    cdir = globals()["cache_dir"](cache_dir=cache_dir) if cache_dir is not None else globals()["cache_dir"]()
    out = cdir / f"{key_name}_{color_hex}_{px_i}_{digest}.png"
    if out.is_file():
        try:
            if out.stat().st_size > 0:
                return str(out)
        except OSError:
            pass
    with _CACHE_LOCK:
        if out.is_file():
            try:
                if out.stat().st_size > 0:
                    return str(out)
            except OSError:
                pass
        im = _render(key_name, color_hex, px_i, stroke_f, op_f)
        tmp = out.with_name(out.name + f".tmp{os.getpid()}_{threading.get_ident()}")
        try:
            im.save(tmp, format="PNG", optimize=True)
            os.replace(tmp, out)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    return str(out)


get_icon_path = icon_png


def clear_cache() -> int:
    """清空图标缓存目录中的 PNG，返回删除数量。"""
    n = 0
    try:
        cdir = _CACHE_DIR or cache_dir()
    except Exception:
        return 0
    try:
        for p in cdir.glob("*.png"):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    except OSError:
        pass
    return n

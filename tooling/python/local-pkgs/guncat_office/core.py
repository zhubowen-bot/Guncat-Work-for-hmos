# -*- coding: utf-8 -*-
"""guncat_office.core — 共享设计基础设施。

设计坐标统一为 **960 × 540 pt (16:9)**；预览按 2 px/pt 渲染为 1920 × 1080。
所有 Office 引擎（PPT / Word / Excel）共享本模块的主题、字体测量、图像处理与
AI 生成标识盖章能力，保证产物视觉血缘一致。
"""
from __future__ import annotations

import io
import json
import math
import os
import random
import re
import shutil
import string
import sys
import time
import zipfile
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

# ---------------------------------------------------------------------------
# 设计画布与通用工具
# ---------------------------------------------------------------------------
DESIGN_W = 960.0
DESIGN_H = 540.0


def ensure_dir(path: str | os.PathLike) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    s = normalize_color(value)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def normalize_color(value: str) -> str:
    """把 #RGB / 0xRRGGBB / RGB 字符串规范成 6 位大写 HEX（不带 #）。"""
    if value is None:
        raise ValueError("color must not be None")
    s = str(value).strip()
    if s.startswith("#"):
        s = s[1:]
    if s.lower().startswith("0x"):
        s = s[2:]
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 8:  # AARRGGBB / RRGGBBAA 均不在这里猜测，取后 6 位
        s = s[-6:]
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise ValueError(f"invalid color: {value!r}")
    return s.upper()


def rgb_to_hex(rgb: Sequence[int]) -> str:
    r, g, b = [max(0, min(255, int(round(v)))) for v in rgb[:3]]
    return f"{r:02X}{g:02X}{b:02X}"


def mix(c1: str, c2: str, t: float) -> str:
    """线性混色，t=0 返回 c1，t=1 返回 c2。"""
    a, b = hex_to_rgb(c1), hex_to_rgb(c2)
    t = max(0.0, min(1.0, float(t)))
    return rgb_to_hex([a[i] + (b[i] - a[i]) * t for i in range(3)])


def lighten(c: str, amount: float) -> str:
    return mix(c, "FFFFFF", amount)


def darken(c: str, amount: float) -> str:
    return mix(c, "000000", amount)


def rgb_to_hsl(rgb: Sequence[float]) -> tuple[float, float, float]:
    r, g, b = [v / 255.0 for v in rgb[:3]]
    mx, mn = max(r, g, b), min(r, g, b)
    l = (mx + mn) / 2.0
    if mx == mn:
        h = s = 0.0
    else:
        d = mx - mn
        s = d / (2.0 - mx - mn) if l > 0.5 else d / (mx + mn)
        if mx == r:
            h = (g - b) / d + (6 if g < b else 0)
        elif mx == g:
            h = (b - r) / d + 2
        else:
            h = (r - g) / d + 4
        h /= 6.0
    return h, s, l


def hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    if s == 0:
        v = int(round(l * 255))
        return v, v, v
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def hue(t: float) -> float:
        t = t % 1.0
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p

    return int(round(hue(h + 1 / 3) * 255)), int(round(hue(h) * 255)), int(round(hue(h - 1 / 3) * 255))


def adjust_lightness(c: str, delta: float) -> str:
    h, s, l = rgb_to_hsl(hex_to_rgb(c))
    return rgb_to_hex(hsl_to_rgb(h, s, max(0.0, min(1.0, l + delta))))


def luminance(c: str) -> float:
    rr, gg, bb = [v / 255.0 for v in hex_to_rgb(c)]
    vals = []
    for v in (rr, gg, bb):
        vals.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]


def contrast_ratio(c1: str, c2: str) -> float:
    l1, l2 = luminance(c1), luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def readable_on(bg: str, dark: str = "111111", light: str = "FFFFFF") -> str:
    return dark if contrast_ratio(bg, dark) >= contrast_ratio(bg, light) else light


# ---------------------------------------------------------------------------
# 主题（色板 + 字体体系）
# ---------------------------------------------------------------------------
# 每个主题是完整的视觉方向起点：背景/纸面、主墨色、强调色、辅助色、线色、语义色，
# 以及标题/正文字体。可在 Theme(...) 中任意覆写，或复制后改色。
THEMES: dict[str, dict[str, Any]] = {
    "editorial-ivory": {
        "label": "编辑纸本 · 朱砂",
        "palette": {
            "bg": "F4EFE5", "surface": "FFFDF7", "surface2": "EAE2D4",
            "ink": "1A1714", "muted": "6E6459", "faint": "9C9285", "line": "D5CBBB",
            "accent": "B33F24", "accent2": "245B5E", "accent3": "BE8628",
            "positive": "2F6F55", "negative": "B23A30", "warning": "B5791B",
            "dark": "171411", "light": "F7F3EB",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "人文、杂志、品牌故事、文化、品牌发布",
    },
    "midnight-cinema": {
        "label": "午夜影院 · 金与青",
        "palette": {
            "bg": "0B0E13", "surface": "131923", "surface2": "1B2432",
            "ink": "F4EFE4", "muted": "A6ADB9", "faint": "6F7888", "line": "2A3342",
            "accent": "E7B45A", "accent2": "57A8C7", "accent3": "D85C45",
            "positive": "63C79A", "negative": "EF7A6D", "warning": "E4B04E",
            "dark": "080A0E", "light": "F6F2E9",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "HarmonyOS Sans SC",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "发布会、科技叙事、晚宴/盛典、产品首映、沉浸式路演",
    },
    "swiss-paper": {
        "label": "瑞士纸面 · 信号红",
        "palette": {
            "bg": "F7F6F1", "surface": "FFFFFF", "surface2": "EEECE4",
            "ink": "101010", "muted": "5D5D5A", "faint": "97968F", "line": "D5D3CB",
            "accent": "C23A2B", "accent2": "1746A2", "accent3": "C8931B",
            "positive": "1E7A55", "negative": "C9332B", "warning": "B97916",
            "dark": "111111", "light": "FAF9F5",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Arial", "latin_body": "Arial",
        },
        "mood": "战略汇报、设计/建筑、架构评审、极简高冲击、咨询报告",
    },
    "botanical-archive": {
        "label": "植物图鉴 · 深松与苔绿",
        "palette": {
            "bg": "102A24", "surface": "17362E", "surface2": "20463B",
            "ink": "F3EAD8", "muted": "B4C2B1", "faint": "7C9487", "line": "2D5247",
            "accent": "E0B45A", "accent2": "C96F4A", "accent3": "9FC5A8",
            "positive": "86C9A2", "negative": "F09A82", "warning": "E5C168",
            "dark": "091B17", "light": "F4EEDF",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "可持续、农业/食品、自然人文、高端品牌、健康与生命科学",
    },
    "signal-blue": {
        "label": "信号蓝 · 技术蓝图",
        "palette": {
            "bg": "0E1B2A", "surface": "15283B", "surface2": "1D354C",
            "ink": "EEF4FA", "muted": "9CB0C4", "faint": "61798F", "line": "29455E",
            "accent": "4C9DFF", "accent2": "62E0D2", "accent3": "FFB454",
            "positive": "5CD6A3", "negative": "FF7E7E", "warning": "FFC15C",
            "dark": "09131E", "light": "F4F8FC",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Arial", "latin_body": "Arial",
        },
        "mood": "AI/云/芯片、数据基础设施、安全、工程方案、技术发布会",
    },
    "terracotta-studio": {
        "label": "赤陶工作室 · 暖白与砖红",
        "palette": {
            "bg": "F3E8DB", "surface": "FBF5EC", "surface2": "E8D7C3",
            "ink": "2A1E18", "muted": "756154", "faint": "A08A79", "line": "D8C4AE",
            "accent": "A8422B", "accent2": "2F6762", "accent3": "B27A22",
            "positive": "3F7A5A", "negative": "B33A2E", "warning": "B67A20",
            "dark": "201712", "light": "FBF6EE",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "消费品牌、空间/建筑、生活方式、产品故事、创意提案",
    },
    "black-gold": {
        "label": "黑金 · 典礼与年度时刻",
        "palette": {
            "bg": "090909", "surface": "141312", "surface2": "1E1C19",
            "ink": "F1E6CE", "muted": "B6AA93", "faint": "7F7667", "line": "302B23",
            "accent": "CDA45A", "accent2": "9B2C24", "accent3": "6E8B7E",
            "positive": "7FB58B", "negative": "D76C5D", "warning": "DAB366",
            "dark": "050505", "light": "F5EEDC",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "年度盛典、颁奖、品牌周年、高端晚宴、纪念主题",
    },
    "rose-editorial": {
        "label": "玫瑰编辑 · 干枯玫瑰与墨蓝",
        "palette": {
            "bg": "F5E8E5", "surface": "FFF8F6", "surface2": "EBD5D1",
            "ink": "2A1D20", "muted": "7C6267", "faint": "A88C91", "line": "DBC0BE",
            "accent": "B23A48", "accent2": "274C77", "accent3": "D4A373",
            "positive": "3F7E67", "negative": "A92F3D", "warning": "B37A2A",
            "dark": "1F1417", "light": "FDF6F4",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "美妆、时尚、女性成长、艺术展览、生活方式、情感叙事",
    },
    "academic-paper": {
        "label": "学术纸 · 牛津红与墨蓝",
        "palette": {
            "bg": "FBFAF6", "surface": "FFFFFF", "surface2": "F0EDE4",
            "ink": "1B1A18", "muted": "5F5B54", "faint": "969087", "line": "D6D1C5",
            "accent": "7B1E2B", "accent2": "2B4C6F", "accent3": "A67C36",
            "positive": "2E6D52", "negative": "9E2B2B", "warning": "A16B1A",
            "dark": "161514", "light": "FCFBF7",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "SimSun",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Times New Roman",
        },
        "mood": "学术答辩、研究报告、论文汇报、政策/智库、严肃分析",
    },
    "neon-studio": {
        "label": "霓虹工作室 · 酸橙与紫电",
        "palette": {
            "bg": "0C0C11", "surface": "15151D", "surface2": "1F1F2B",
            "ink": "F4F1FF", "muted": "ADA9C4", "faint": "716D87", "line": "2C2B3D",
            "accent": "D4FF3F", "accent2": "9B7BFF", "accent3": "FF5D8F",
            "positive": "B5F26B", "negative": "FF6B8A", "warning": "F6D06B",
            "dark": "07070A", "light": "F7F5FF",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Arial", "latin_body": "Arial",
        },
        "mood": "Z 世代、游戏/潮玩、创意大赛、青年活动、先锋科技",
    },
    "oceanic-depths": {
        "label": "深海 · 青绿与珊瑚",
        "palette": {
            "bg": "06242D", "surface": "0D3540", "surface2": "154650",
            "ink": "E8F5F2", "muted": "9EC2C1", "faint": "658E90", "line": "1F505B",
            "accent": "55D6C2", "accent2": "F2B15C", "accent3": "F07967",
            "positive": "7BE0B8", "negative": "F78F7E", "warning": "F3C16D",
            "dark": "03171E", "light": "EFF8F6",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "海洋/气候/新能源、医药、ESG、旅行、探索与发现",
    },
    "kraft-journal": {
        "label": "牛皮手账 · 墨绿与暖橙",
        "palette": {
            "bg": "D8C3A5", "surface": "F4EAD8", "surface2": "E7D5BA",
            "ink": "262019", "muted": "4F4236", "faint": "7A6754", "line": "B99E7E",
            "accent": "7A2E1C", "accent2": "3E6250", "accent3": "9C5F1A",
            "positive": "456B52", "negative": "AD392D", "warning": "B87320",
            "dark": "1D1915", "light": "F7EFDF",
        },
        "fonts": {
            "display": "Noto Serif CJK SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Georgia", "latin_body": "Arial",
        },
        "mood": "手作、文旅、独立品牌、个人分享、成长记录、读书会",
    },
    "nordic-fog": {
        "label": "北欧雾 · 灰蓝与铜橙",
        "palette": {
            "bg": "F0F2F3", "surface": "FFFFFF", "surface2": "E3E8EA",
            "ink": "1B252B", "muted": "5C6B74", "faint": "95A3AA", "line": "CDD6DA",
            "accent": "9C4A26", "accent2": "3B6E8F", "accent3": "6E7D4F",
            "positive": "3D7A63", "negative": "B74B3F", "warning": "B47D2C",
            "dark": "121A1F", "light": "F7F9FA",
        },
        "fonts": {
            "display": "HarmonyOS Sans SC", "body": "Microsoft YaHei",
            "mono": "Consolas", "latin_display": "Arial", "latin_body": "Arial",
        },
        "mood": "医疗/康养、教育、公共服务、设计调研、清新商务",
    },
}


class Theme:
    """一套完整的设计主题（色板 + 字体）。可以直接传色值覆写。"""

    def __init__(self, name: str = "custom", palette: Optional[dict[str, str]] = None,
                 fonts: Optional[dict[str, str]] = None, label: str = "", mood: str = ""):
        base = THEMES.get(name, {})
        self.name = name
        self.label = label or base.get("label", name)
        self.mood = mood or base.get("mood", "")
        self.palette: dict[str, str] = dict(base.get("palette", {}))
        if not self.palette:
            self.palette = dict(THEMES["editorial-ivory"]["palette"])
        if palette:
            self.palette.update({k: normalize_color(v) for k, v in palette.items()})
        self.palette = {k: normalize_color(v) for k, v in self.palette.items()}
        self.fonts: dict[str, str] = dict(base.get("fonts", THEMES["editorial-ivory"]["fonts"]))
        if fonts:
            self.fonts.update(fonts)

    def c(self, token: str) -> str:
        if token in self.palette:
            return self.palette[token]
        try:
            return normalize_color(token)
        except Exception:
            return self.palette.get("ink", "111111")

    def f(self, role: str = "body") -> str:
        return self.fonts.get(role, self.fonts.get("body", "Microsoft YaHei"))

    def with_(self, palette: Optional[dict[str, str]] = None,
              fonts: Optional[dict[str, str]] = None, **kwargs: Any) -> "Theme":
        t = Theme(self.name, palette={**self.palette, **(palette or {})},
                  fonts={**self.fonts, **(fonts or {})}, label=self.label, mood=self.mood)
        for k, v in kwargs.items():
            setattr(t, k, v)
        return t

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "mood": self.mood,
                "palette": self.palette, "fonts": self.fonts}


def get_theme(name_or_theme: str | Theme = "editorial-ivory") -> Theme:
    if isinstance(name_or_theme, Theme):
        return name_or_theme
    if name_or_theme in THEMES:
        return Theme(name_or_theme)
    raise KeyError(f"unknown theme {name_or_theme!r}; available: {', '.join(THEMES)}")


def list_themes() -> list[tuple[str, str, str]]:
    return [(k, v.get("label", k), v.get("mood", "")) for k, v in THEMES.items()]


# ---------------------------------------------------------------------------
# 字体解析与文本测量
# ---------------------------------------------------------------------------
_CJK_RE = re.compile(r"[⺀-鿿豈-﫿＀-￯　-〿]")


def has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


_FONT_FILES = {
    # 无衬线中文
    "sans_cjk": ["HarmonyOS_Sans_SC.ttf", "HarmonyOS_Sans_SC_Regular.ttf",
                 "NotoSansCJK-Regular.ttc", "NotoSansSC-Regular.ttf", "SourceHanSansSC-Regular.otf",
                 "ShuS-SC.ttf", "DroidSansFallbackFull.ttf", "msyh.ttc", "msyh.ttf", "simhei.ttf"],
    "sans_cjk_bold": ["HarmonyOS_Sans_SC_Bold.ttf", "HarmonyOS_Sans_SC_Medium.ttf",
                      "NotoSansCJK-Bold.ttc", "NotoSansSC-Bold.otf", "NotoSansSC-Bold.ttf",
                      "msyhbd.ttc", "msyhbd.ttf", "simhei.ttf", "msyh.ttc", "SourceHanSansSC-Regular.otf"],
    "serif_cjk": ["NotoSerifCJK-Regular.ttc", "NotoSerifSC-Regular.otf", "NotoSerifSC-Regular.ttf",
                  "SourceHanSerifSC-Regular.otf", "STSong.ttf", "simsun.ttc", "msyh.ttc", "SourceHanSansSC-Regular.otf"],
    "serif_cjk_bold": ["NotoSerifCJK-Bold.ttc", "NotoSerifSC-Bold.otf", "NotoSerifSC-Bold.ttf",
                       "SourceHanSerifSC-Bold.otf", "simsun.ttc", "msyhbd.ttc", "simhei.ttf", "SourceHanSansSC-Regular.otf"],
    "mono": ["consola.ttf", "consolab.ttf", "DejaVuSansMono.ttf", "SFMono-Regular.otf",
             "NotoSansMono-Regular.ttf", "Courier New.ttf", "SourceHanSansSC-Regular.otf"],
    "latin_sans": ["arial.ttf", "Arial.ttf", "Helvetica.ttf", "DejaVuSans.ttf", "SourceHanSansSC-Regular.otf"],
    "latin_sans_bold": ["arialbd.ttf", "Arial Bold.ttf", "Helvetica-Bold.ttf", "DejaVuSans-Bold.ttf", "SourceHanSansSC-Regular.otf"],
    "latin_serif": ["georgia.ttf", "Georgia.ttf", "times.ttf", "Times New Roman.ttf", "DejaVuSerif.ttf", "SourceHanSansSC-Regular.otf"],
    "latin_serif_bold": ["georgiab.ttf", "Georgia Bold.ttf", "timesbd.ttf", "Times New Roman Bold.ttf", "DejaVuSerif-Bold.ttf", "SourceHanSansSC-Regular.otf"],
    "display_black": ["impact.ttf", "ariblk.ttf", "Arial Black.ttf", "impact.ttf", "arialbd.ttf", "SourceHanSansSC-Regular.otf"],
    "hand": ["STXINGKA.TTF", "STKAITI.TTF", "simkai.ttf", "kaiu.ttf", "STKaiti.ttf", "georgia.ttf", "SourceHanSansSC-Regular.otf"],
    "hand_bold": ["STXINGKA.TTF", "STKAITI.TTF", "simkai.ttf", "kaiu.ttf", "STKaiti.ttf", "georgiab.ttf", "SourceHanSansSC-Regular.otf"],
}

_FONT_DIRS_CACHE: Optional[list[Path]] = None


def _font_dirs() -> list[Path]:
    global _FONT_DIRS_CACHE
    if _FONT_DIRS_CACHE is not None:
        return _FONT_DIRS_CACHE
    dirs: list[Path] = []
    for env_name in ("GUNCAT_FONT_DIR", "GUNCAT_FONTS_DIR"):
        v = os.environ.get(env_name)
        if v:
            dirs.append(Path(v))
    # 随包 / 运行目录字体
    try:
        import guncat_fonts  # type: ignore
        p = guncat_fonts.path()
        if p:
            dirs.append(Path(p).parent)
    except Exception:
        pass
    here = Path(__file__).resolve().parent
    dirs.extend([here / "fonts", here.parent / "fonts", Path.cwd() / "fonts"])
    # 仓库内随包字体（测试 / 源码态直接运行、CI 无系统 CJK 字体时也能排版）
    try:
        cwd = Path.cwd().resolve()
        for base in [cwd] + list(cwd.parents)[:3]:
            dirs.append(base / "entry" / "src" / "main" / "resources" / "rawfile" / "python" / "fonts")
    except Exception:
        pass
    # 设备系统字体
    dirs.append(Path("/system/fonts"))
    # Linux（CI / 桌面）常见字体目录
    dirs.extend([Path("/usr/share/fonts"), Path("/usr/share/fonts/truetype/dejavu"),
                 Path("/usr/share/fonts/truetype/liberation"), Path("/usr/share/fonts/truetype/noto"),
                 Path("/usr/local/share/fonts")])
    # Windows
    windir = os.environ.get("WINDIR", r"C:\Windows")
    dirs.append(Path(windir) / "Fonts")
    # macOS
    dirs.extend([Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"])
    out: list[Path] = []
    seen = set()
    for d in dirs:
        try:
            if d.is_dir() and str(d) not in seen:
                seen.add(str(d))
                out.append(d)
        except Exception:
            pass
    _FONT_DIRS_CACHE = out
    return out


def _find_font_file(candidates: Sequence[str]) -> Optional[Path]:
    for name in candidates:
        for d in _font_dirs():
            p = d / name
            try:
                if p.is_file():
                    return p
            except Exception:
                pass
    return None


def _font_kind(family: str) -> str:
    f = (family or "").lower()
    if any(k in f for k in ("consolas", "mono", "courier", "code", "menlo", "monaco")):
        return "mono"
    if any(k in f for k in ("serif", "song", "ming", "宋", "georgia", "times", "cambria", "garamond", "palatino")):
        return "serif"
    if any(k in f for k in ("impact", "black", "bebas", "oswald", "anton")):
        return "black"
    if any(k in f for k in ("kai", "xing", "hand", "行楷", "楷")):
        return "hand"
    if any(k in f for k in ("arial", "helvetica", "calibri", "segoe", "trebuchet", "futura", "montserrat", "inter", "roboto")):
        return "latin_sans"
    return "sans_cjk"


def resolve_font(family: str, bold: bool = False) -> Optional[Path]:
    """返回预览/排版测量实际使用的字体文件路径。"""
    kind = _font_kind(family)
    # 若字体名本身就是系统里的拉丁字体，优先精确匹配（Windows/Linux）
    f = (family or "").strip()
    exact_candidates = []
    if f:
        clean = f.replace(" ", "")
        exact_candidates = [f + ".ttf", clean + ".ttf", f + ".ttc", clean + ".ttc", f + ".otf"]
        if bold:
            exact_candidates = [f + "bd.ttf", clean + "bd.ttf", f + "-Bold.ttf", clean + "-Bold.ttf"] + exact_candidates
    for name in exact_candidates:
        for d in _font_dirs():
            p = d / name
            try:
                if p.is_file():
                    return p
            except Exception:
                pass
    if kind == "mono":
        return _find_font_file(_FONT_FILES["mono"])
    if kind == "serif":
        return _find_font_file(_FONT_FILES["serif_cjk_bold" if bold else "serif_cjk"])
    if kind == "black":
        return _find_font_file(_FONT_FILES["display_black"])
    if kind == "hand":
        return _find_font_file(_FONT_FILES["hand_bold" if bold else "hand"])
    if kind == "latin_sans" and not has_cjk(f):
        return _find_font_file(_FONT_FILES["latin_sans_bold" if bold else "latin_sans"])
    return _find_font_file(_FONT_FILES["sans_cjk_bold" if bold else "sans_cjk"])


_PIL_FONT_CACHE: dict[tuple, Any] = {}


def pil_font(family: str, size_px: float, bold: bool = False, italic: bool = False):
    """获取 Pillow 字体对象。size_px 为像素字号。"""
    from PIL import ImageFont
    p = resolve_font(family, bold)
    size = max(1, int(round(size_px)))
    key = (str(p) if p else "default", size)
    if key in _PIL_FONT_CACHE:
        return _PIL_FONT_CACHE[key]
    try:
        if p is not None:
            # ttc/otf 默认 index 0 即为 Regular/Bold 常用面
            font = ImageFont.truetype(str(p), size)
        else:
            font = ImageFont.load_default()
    except Exception:
        try:
            import guncat_fonts  # type: ignore
            font = ImageFont.truetype(guncat_fonts.path(), size) if guncat_fonts.path() else ImageFont.load_default()
        except Exception:
            font = ImageFont.load_default()
    _PIL_FONT_CACHE[key] = font
    return font


def is_latin_family(family: str) -> bool:
    """字体族名是否显式指向拉丁字体（而非中文/其他族名）。"""
    f = str(family or "").strip().lower()
    keys = ("arial", "helvetica", "georgia", "times", "consolas", "courier", "impact",
            "calibri", "segoe", "trebuchet", "verdana", "inter", "roboto", "montserrat",
            "futura", "menlo", "monaco", "sf mono", "sf pro", "cambria", "garamond", "palatino")
    return any(k in f for k in keys)


def preview_latin_family(family: str) -> str:
    """纯拉丁文本在预览测量与 PPTX 写出时共用的拉丁字体族选择规则。

    显式拉丁字体族保留原名；其他族名（含中文族名）按字族类型回退：衬线→Georgia、
    等宽→Consolas、展示黑体→Impact，其余（含 CJK 无衬线）→Arial。
    """
    fam = str(family or "").strip()
    if not fam:
        return "Arial"
    if is_latin_family(fam):
        return fam
    kind = _font_kind(fam)
    if kind == "serif":
        return "Georgia"
    if kind == "mono":
        return "Consolas"
    if kind == "black":
        return "Impact"
    return "Arial"


def preview_font_family(family: str, text: str = "", bold: bool = False) -> str:
    """为预览选择实际字体族：纯拉丁文本可走拉丁字体，CJK 自动回落 CJK。"""
    if not text or has_cjk(text):
        return family
    fam = str(family or "").strip()
    if is_latin_family(fam):
        # 显式拉丁字体在预览里按字族选用可定位的等价字体；写出仍保留原名。
        kind = _font_kind(fam)
        if kind == "serif":
            return "Georgia"
        if kind == "mono":
            return "Consolas"
        if kind == "black":
            return "Impact"
        return fam
    return preview_latin_family(fam)


def line_width_pt(text: str, family: str, size_pt: float, bold: bool = False,
                  tracking_pt: float = 0.0) -> float:
    """测量单行文本宽度（pt）。内部以 4x 字号精度测量。"""
    if not text:
        return 0.0
    scale = 4.0
    fam = preview_font_family(family, text, bold)
    font = pil_font(fam, size_pt * scale, bold)
    try:
        w = font.getlength(text) / scale
    except Exception:
        w = len(text) * size_pt
    if tracking_pt:
        w += max(0, len(text) - 1) * tracking_pt
    return w


def wrap_text(text: str, family: str, size_pt: float, bold: bool, max_width_pt: float,
              tracking_pt: float = 0.0) -> list[str]:
    """折行（CJK 按字、西文按词，避头标点不落在行首）。返回行列表。"""
    out: list[str] = []
    max_w = max(1.0, float(max_width_pt))
    closing = "，。、；：！？）》」』】…—,.;:!?)]}"
    opening = "（《「『【([{“‘"
    for raw in str(text).split("\n"):
        if raw == "":
            out.append("")
            continue
        # tokens: 连续的拉丁/数字/下划线保持为词，CJK 单字，空白单列
        tokens: list[str] = []
        buf = ""
        for ch in raw:
            if has_cjk(ch) or ch in closing or ch in opening:
                if buf:
                    tokens.append(buf); buf = ""
                tokens.append(ch)
            elif ch == " ":
                if buf:
                    tokens.append(buf); buf = ""
                tokens.append(" ")
            else:
                buf += ch
        if buf:
            tokens.append(buf)
        cur = ""
        for tok in tokens:
            if tok == "\n":
                out.append(cur); cur = ""; continue
            trial = cur + tok
            if cur and line_width_pt(trial, family, size_pt, bold, tracking_pt) > max_w:
                # 避头标点：如果 tok 是闭合标点，允许挂在当前行末尾稍超一点
                if len(tok) == 1 and tok in closing:
                    cur = trial
                    continue
                out.append(cur.rstrip())
                cur = tok.lstrip() if tok != " " else ""
            else:
                cur = trial
        if cur.strip() != "" or not out:
            out.append(cur.rstrip())
        elif out and out[-1] == "":
            pass
    return out or [""]


def text_height_pt(text: str, family: str, size_pt: float, bold: bool, max_width_pt: float,
                   line_spacing: float = 1.15, tracking_pt: float = 0.0) -> float:
    lines = wrap_text(text, family, size_pt, bold, max_width_pt, tracking_pt)
    return len(lines) * size_pt * line_spacing


# ---------------------------------------------------------------------------
# 图像预处理
# ---------------------------------------------------------------------------
def cover_crop(im, target_w: int, target_h: int):
    from PIL import Image
    target_w, target_h = max(1, int(target_w)), max(1, int(target_h))
    iw, ih = im.size
    if iw == 0 or ih == 0:
        return Image.new("RGB", (target_w, target_h), (20, 20, 20))
    scale = max(target_w / iw, target_h / ih)
    nw, nh = max(target_w, int(round(iw * scale))), max(target_h, int(round(ih * scale)))
    im2 = im.resize((nw, nh), Image.LANCZOS)
    x = (nw - target_w) // 2
    y = (nh - target_h) // 2
    return im2.crop((x, y, x + target_w, y + target_h))


def _hex_to_rgba(c: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    r, g, b = hex_to_rgb(c)
    return r, g, b, int(max(0, min(255, round(alpha * 255))))


def round_corners(im, radius_px: int):
    from PIL import Image, ImageDraw
    if radius_px <= 0:
        return im
    w, h = im.size
    radius_px = min(radius_px, w // 2, h // 2)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius_px, fill=255)
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out


def prepare_image(src: str | os.PathLike, dst: str | os.PathLike, width_px: int, height_px: int,
                  fit: str = "cover", radius_px: int = 0, grayscale: bool = False,
                  duotone: Optional[tuple[str, str]] = None, tint: Optional[tuple[str, float]] = None,
                  overlay: Optional[tuple[str, float]] = None, blur: float = 0.0,
                  grain: float = 0.0, border_color: Optional[str] = None,
                  border_px: int = 0, shadow: bool = False, quality: int = 92) -> str:
    """按目标像素尺寸裁剪/处理图片并写到 dst（PNG/JPEG）。返回输出路径。"""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
    src_p = Path(src)
    if not src_p.is_file():
        raise FileNotFoundError(f"image not found: {src}")
    im = Image.open(src_p)
    try:
        im.load()
    except Exception:
        pass
    # GIF: 取首帧（预览/静态图）；PPT 中带动画 GIF 保留原文件由引擎处理
    if getattr(im, "is_animated", False):
        im.seek(0)
    im = im.convert("RGBA")
    w, h = max(1, int(width_px)), max(1, int(height_px))
    fit = (fit or "cover").lower()
    if fit == "contain":
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        scale = min(w / im.width, h / im.height)
        nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
        resized = im.resize((nw, nh), Image.LANCZOS)
        canvas.alpha_composite(resized, ((w - nw) // 2, (h - nh) // 2))
        im = canvas
    elif fit == "stretch":
        im = im.resize((w, h), Image.LANCZOS)
    else:
        # cover
        im = cover_crop(im.convert("RGB"), w, h).convert("RGBA")
    if blur > 0:
        im = im.filter(ImageFilter.GaussianBlur(radius=float(blur)))
    if grayscale:
        g = ImageOps.grayscale(im)
        im = Image.merge("RGBA", (g, g, g, im.getchannel("A")))
    if duotone:
        dark, light = duotone
        g = ImageOps.grayscale(im.convert("RGB"))
        dr, dg, db = hex_to_rgb(dark)
        lr, lg, lb = hex_to_rgb(light)
        def lut(a: int, b: int):
            return [int(round(a + (b - a) * i / 255.0)) for i in range(256)]
        r = g.point(lut(dr, lr)); gg = g.point(lut(dg, lg)); b = g.point(lut(db, lb))
        im = Image.merge("RGBA", (r, gg, b, im.getchannel("A")))
    if tint:
        col, strength = tint
        color_layer = Image.new("RGBA", im.size, _hex_to_rgba(col, strength))
        alpha = im.getchannel("A")
        im = Image.alpha_composite(im, color_layer)
        im.putalpha(alpha)
    if grain > 0:
        # 细颗粒：在 RGB 上加随机噪声，保留 alpha。设备有 numpy；主机无 numpy 时用
        # Pillow 自身的高斯噪声做近似回退，保证同一脚本可跨环境运行。
        try:
            import numpy as np
            arr = np.asarray(im.convert("RGB")).astype("int16")
            rng = np.random.default_rng(42)
            noise = rng.normal(0, 18 * grain, arr.shape[:2]).astype("int16")[..., None]
            arr = np.clip(arr + noise, 0, 255).astype("uint8")
            gi = Image.fromarray(arr, "RGB").convert("RGBA")
        except Exception:
            from PIL import ImageChops
            n = Image.effect_noise(im.size, max(1, int(18 * grain))).convert("L")
            rgb = im.convert("RGB")
            n3 = Image.merge("RGB", (n, n, n))
            # 以 0.35 的权重叠加零均值噪声
            rgb = ImageChops.add(rgb, n3, scale=1.0, offset=-128)
            gi = rgb.convert("RGBA")
        gi.putalpha(im.getchannel("A")); im = gi
    if overlay:
        col, op = overlay
        layer = Image.new("RGBA", im.size, _hex_to_rgba(col, op))
        alpha = im.getchannel("A")
        im = Image.alpha_composite(im, layer)
        im.putalpha(alpha)
    if radius_px > 0:
        im = round_corners(im, radius_px)
    if border_px > 0 and border_color:
        # 在 alpha 边缘描边
        d = ImageDraw.Draw(im)
        for i in range(border_px):
            d.rounded_rectangle((i, i, w - 1 - i, h - 1 - i), radius=max(0, radius_px - i),
                                outline=_hex_to_rgba(border_color, 1.0), width=1)
    dst_p = Path(dst)
    ensure_dir(dst_p.parent)
    ext = dst_p.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        if im.mode == "RGBA":
            bg.paste(im, mask=im.getchannel("A"))
        else:
            bg.paste(im.convert("RGB"))
        bg.save(dst_p, quality=quality, optimize=True)
    else:
        im.save(dst_p, optimize=False)
    return str(dst_p)


def make_contact_sheet(image_paths: Sequence[str | os.PathLike], out_path: str | os.PathLike,
                       cols: int = 3, thumb_w: int = 640, gap: int = 24,
                       bg: str = "#141414", fg: str = "#EAE6DD", labels: Optional[Sequence[str]] = None,
                       title: str = "") -> str:
    """把多张页面预览拼成联系表（方便 view_image 一次看全）。"""
    from PIL import Image, ImageDraw
    paths = [Path(p) for p in image_paths if Path(p).is_file()]
    if not paths:
        raise ValueError("no images for contact sheet")
    cols = max(1, int(cols))
    ims = [Image.open(p).convert("RGB") for p in paths]
    ratio = thumb_w / ims[0].width
    thumb_h = int(round(ims[0].height * ratio))
    rows = int(math.ceil(len(ims) / cols))
    label_h = 30 if labels is not None else 0
    title_h = 52 if title else 0
    pad = 28
    W = pad * 2 + cols * thumb_w + (cols - 1) * gap
    H = pad * 2 + title_h + rows * (thumb_h + label_h + gap) - gap
    sheet = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(sheet)
    y0 = pad
    if title:
        try:
            f = pil_font("Microsoft YaHei", 24, bold=True)
        except Exception:
            f = None
        d.text((pad, pad), title, fill=fg, font=f)
        y0 += title_h
    try:
        fl = pil_font("Microsoft YaHei", 15, bold=False)
    except Exception:
        fl = None
    for i, im in enumerate(ims):
        r, c = divmod(i, cols)
        x = pad + c * (thumb_w + gap)
        y = y0 + r * (thumb_h + label_h + gap)
        if im.width != thumb_w or im.height != thumb_h:
            im = im.resize((thumb_w, thumb_h), Image.LANCZOS)
        sheet.paste(im, (x, y))
        if labels is not None:
            lab = labels[i] if i < len(labels) else str(i + 1)
            d.text((x + 2, y + thumb_h + 6), lab, fill="#BBB6AB", font=fl)
    out_p = Path(out_path)
    ensure_dir(out_p.parent)
    sheet.save(out_p, optimize=True)
    return str(out_p)


# ---------------------------------------------------------------------------
# AI 生成内容标识（显式 + 隐式），与 AigcMark.ts 的 OOXML 约定一致
# ---------------------------------------------------------------------------
AIGC_LABEL = "AI生成"
AIGC_PRODUCER = "Guncat Work"
AIGC_PRODUCER_CODE = "com.bowenapp.guncataibeta"
AIGC_PROPAGATOR = "Guncat Work"
AIGC_PROPAGATOR_CODE = "com.bowenapp.guncataibeta"
CUSTOM_CT = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
CUSTOM_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"


def _parse_aigc_flag(raw: Any) -> Optional[bool]:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in ("1", "true", "on", "yes"):
        return True
    if text in ("0", "false", "off", "no"):
        return False
    return None


def aigc_mark_enabled() -> bool:
    """读取应用设置「AI生成标识」的当前值; 未配置时默认关闭(升级后全部关闭)。

    解析顺序: 环境变量 GUNCAT_AIGC_MARK → GUNCAT_AIGC_MARK_CONFIG 指定文件 →
    Python 运行库根目录(sys.prefix / PYTHONHOME)下由设置页写入的 aigc_mark.conf。
    非法值/缺文件一律按关闭处理, 避免旧环境意外带出标识。
    """
    env_flag = _parse_aigc_flag(os.environ.get("GUNCAT_AIGC_MARK"))
    if env_flag is not None:
        return env_flag
    candidates: list[Path] = []
    cfg = os.environ.get("GUNCAT_AIGC_MARK_CONFIG", "").strip()
    if cfg:
        candidates.append(Path(cfg))
    try:
        candidates.append(Path(sys.prefix) / "aigc_mark.conf")
    except Exception:
        pass
    home = os.environ.get("PYTHONHOME", "").strip()
    if home:
        candidates.append(Path(home) / "aigc_mark.conf")
    # 兜底: PythonService 的 PYTHONPATH 指向 <runtimeDir>/lib/python3.12/site-packages.zip,
    # 部分嵌入式启动方式下 sys.prefix 未必等于 runtimeDir, 这里从路径祖先反推同一位置。
    for entry in (os.environ.get("PYTHONPATH", "") or "").split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        try:
            parents = Path(entry).parents
            if len(parents) >= 3:
                candidates.append(parents[2] / "aigc_mark.conf")
        except Exception:
            continue
    for path in candidates:
        try:
            if path.is_file():
                flag = _parse_aigc_flag(path.read_text(encoding="utf-8", errors="ignore"))
                if flag is not None:
                    return flag
        except Exception:
            continue
    return False


def resolve_aigc(value: Optional[bool] = None) -> bool:
    """总开关是最终裁决: 关闭时即使调用方传 aigc=True 也不写任何标识;
    打开时默认写入, 只有显式传 aigc=False 才单独关闭某个产物。"""
    if not aigc_mark_enabled():
        return False
    return True if value is None else bool(value)


def new_produce_id() -> str:
    t = time.localtime()
    return "GW-" + time.strftime("%Y%m%d%H%M%S", t) + "-" + "".join(random.choice("0123456789abcdef") for _ in range(8))


def aigc_json(produce_id: Optional[str] = None) -> str:
    pid = produce_id or new_produce_id()
    producer = f"{AIGC_PRODUCER} ({AIGC_PRODUCER_CODE})"
    propagator = f"{AIGC_PROPAGATOR} ({AIGC_PROPAGATOR_CODE})"
    return json.dumps({
        "AIGC": {
            "Label": "1", "ContentProducer": producer, "ProduceID": pid,
            "ReservedCode1": "", "ContentPropagator": propagator,
            "PropagateID": pid, "ReservedCode2": "",
        }
    }, ensure_ascii=False, separators=(",", ":"))


def stamp_ooxml(path: str | os.PathLike, produce_id: Optional[str] = None) -> str:
    """给 docx/pptx/xlsx 写入 docProps/custom.xml 的 AIGC 隐式标识（幂等）。

    保留所有原有 zip 成员与压缩方式之外的内容，只添加/更新 AIGC 属性、关系与内容类型。
    """
    from lxml import etree
    if not aigc_mark_enabled():
        return ""
    p = Path(path)
    pid = produce_id or new_produce_id()
    payload = aigc_json(pid)
    tmp = p.with_suffix(p.suffix + ".tmpstamp")
    CP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
    VT_NS = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
    REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
    CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
    with zipfile.ZipFile(p, "r") as zin:
        names = zin.namelist()
        data = {n: zin.read(n) for n in names}
    # 1) custom.xml
    if "docProps/custom.xml" in data:
        try:
            root = etree.fromstring(data["docProps/custom.xml"])
        except Exception:
            root = etree.Element(f"{{{CP_NS}}}Properties", nsmap={None: CP_NS, "vt": VT_NS})
        found = False
        for prop in root.findall(f"{{{CP_NS}}}property"):
            if prop.get("name") == "AIGC":
                found = True
                for ch in list(prop):
                    prop.remove(ch)
                val = etree.SubElement(prop, f"{{{VT_NS}}}lpwstr")
                val.text = payload
        if not found:
            pids = [int(x.get("pid")) for x in root.findall(f"{{{CP_NS}}}property") if (x.get("pid") or "").isdigit()]
            npid = max([1] + pids) + 1
            prop = etree.SubElement(root, f"{{{CP_NS}}}property")
            prop.set("fmtid", "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}")
            prop.set("pid", str(npid))
            prop.set("name", "AIGC")
            val = etree.SubElement(prop, f"{{{VT_NS}}}lpwstr")
            val.text = payload
        data["docProps/custom.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
    else:
        root = etree.Element(f"{{{CP_NS}}}Properties", nsmap={None: CP_NS, "vt": VT_NS})
        prop = etree.SubElement(root, f"{{{CP_NS}}}property")
        prop.set("fmtid", "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}")
        prop.set("pid", "2"); prop.set("name", "AIGC")
        val = etree.SubElement(prop, f"{{{VT_NS}}}lpwstr"); val.text = payload
        data["docProps/custom.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
    # 2) root rels
    rels_name = "_rels/.rels"
    root = etree.fromstring(data[rels_name])
    if not any(rel.get("Type") == CUSTOM_REL for rel in root.findall(f"{{{REL_NS}}}Relationship")):
        used = {rel.get("Id") for rel in root.findall(f"{{{REL_NS}}}Relationship")}
        n = 1
        while f"rId{n}" in used:
            n += 1
        rel = etree.SubElement(root, f"{{{REL_NS}}}Relationship")
        rel.set("Id", f"rId{n}"); rel.set("Type", CUSTOM_REL); rel.set("Target", "docProps/custom.xml")
        data[rels_name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
    # 3) content types
    ct_name = "[Content_Types].xml"
    root = etree.fromstring(data[ct_name])
    if not any(o.get("PartName") == "/docProps/custom.xml" for o in root.findall(f"{{{CT_NS}}}Override")):
        o = etree.SubElement(root, f"{{{CT_NS}}}Override")
        o.set("PartName", "/docProps/custom.xml"); o.set("ContentType", CUSTOM_CT)
        data[ct_name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
    # rewrite zip preserving order
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in list(dict.fromkeys(names + list(data.keys()))):
            if n in data:
                zout.writestr(n, data[n])
    os.replace(tmp, p)
    return pid


# ---------------------------------------------------------------------------
# QA 报告
# ---------------------------------------------------------------------------
def write_qa_report(out_dir: str | os.PathLike, name: str, title: str,
                    summary: dict[str, Any], lines: Sequence[str]) -> tuple[str, str]:
    """写 <out_dir>/<name>_qa_report.md 与 .json，返回 (md_path, json_path)。"""
    out = ensure_dir(out_dir)
    md_path = out / f"{name}_qa_report.md"
    json_path = out / f"{name}_qa_report.json"
    md = [f"# {title}", ""]
    if summary:
        md.append("## 摘要")
        md.append("")
        md.append("| 项 | 值 |")
        md.append("| --- | --- |")
        for k, v in summary.items():
            md.append(f"| {k} | {v} |")
        md.append("")
    md.extend(lines)
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps({"title": title, "summary": summary, "lines": list(lines)},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
    return str(md_path), str(json_path)

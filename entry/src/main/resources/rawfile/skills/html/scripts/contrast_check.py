#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WCAG 2.x 对比度检查（纯标准库，离线）。

用于验证 HTML / DESIGN.md 中前景色与背景色的对比度：
  - 正常文字：AA >= 4.5:1，AAA >= 7.0:1
  - 大字（>=24px 常规或 >=18.66px 粗体）与 UI 图形：AA >= 3.0:1，AAA >= 4.5:1

用法:
  python3 contrast_check.py --fg "#111111" --bg "#ffffff"
  python3 contrast_check.py --pair "正文=#111111,#ffffff" --pair "次要=#555555,#ffffff"
  python3 contrast_check.py --pair "大字=#533afd,#ffffff" --large
  python3 contrast_check.py --pair "按钮文字=#ffffff,#533afd" --json
  python3 contrast_check.py --fg "rgba(0,0,0,.6)" --bg "#fff" --ui

退出码: 0 全部达标；1 存在未达标组合；2 参数/颜色解析错误。
支持颜色: #rgb/#rgba/#rrggbb/#rrggbbaa、rgb()/rgba()（逗号或空格、斜杠 alpha）、常用 CSS 色名。
半透明前景先合成到背景；半透明背景先合成到白底。
"""
from __future__ import annotations

import argparse
import json
import re
import sys

NAMED_COLORS = {
    "black": (0, 0, 0, 1.0), "white": (255, 255, 255, 1.0), "transparent": (0, 0, 0, 0.0),
    "red": (255, 0, 0, 1.0), "green": (0, 128, 0, 1.0), "blue": (0, 0, 255, 1.0),
    "gray": (128, 128, 128, 1.0), "grey": (128, 128, 128, 1.0), "silver": (192, 192, 192, 1.0),
    "navy": (0, 0, 128, 1.0), "teal": (0, 128, 128, 1.0), "orange": (255, 165, 0, 1.0),
    "purple": (128, 0, 128, 1.0), "maroon": (128, 0, 0, 1.0), "olive": (128, 128, 0, 1.0),
    "yellow": (255, 255, 0, 1.0), "lime": (0, 255, 0, 1.0), "aqua": (0, 255, 255, 1.0),
    "fuchsia": (255, 0, 255, 1.0), "cyan": (0, 255, 255, 1.0), "magenta": (255, 0, 255, 1.0),
}


def parse_color(value):
    """解析 CSS 颜色 -> (r, g, b, a)；r/g/b 为 0-255 浮点，a 为 0-1。失败抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("颜色必须是字符串")
    s = value.strip().lower()
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        if len(h) == 8:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255.0)
        raise ValueError("HEX 颜色必须是 3/4/6/8 位: %r" % value)
    m = re.match(r"^rgba?\((.+)\)$", s)
    if m:
        inner = m.group(1).replace("/", " ").replace(",", " ")
        parts = [p for p in inner.split() if p]
        if len(parts) not in (3, 4):
            raise ValueError("rgb()/rgba() 需要 3 或 4 个分量: %r" % value)
        rgb = []
        for p in parts[:3]:
            if p.endswith("%"):
                rgb.append(max(0.0, min(255.0, float(p[:-1]) * 2.55)))
            else:
                rgb.append(max(0.0, min(255.0, float(p))))
        alpha = 1.0
        if len(parts) == 4:
            a = parts[3]
            alpha = max(0.0, min(1.0, float(a[:-1]) / 100.0 if a.endswith("%") else float(a)))
        return (rgb[0], rgb[1], rgb[2], alpha)
    raise ValueError("无法解析颜色（支持 #hex / rgb() / rgba() / 常见色名）: %r" % value)


def composite_over(fg, bg):
    a = fg[3]
    if a >= 1.0:
        return (fg[0], fg[1], fg[2], 1.0)
    return (fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1.0)


def relative_luminance(rgb):
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast_ratio(fg, bg):
    """返回 WCAG 2.x 对比度（1-21）。"""
    f = parse_color(fg) if isinstance(fg, str) else tuple(fg)
    b = parse_color(bg) if isinstance(bg, str) else tuple(bg)
    if b[3] < 1.0:
        b = composite_over(b, (255.0, 255.0, 255.0, 1.0))
    if f[3] < 1.0:
        f = composite_over(f, b)
    l1, l2 = relative_luminance(f), relative_luminance(b)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def grade(ratio, level="normal"):
    if level == "normal":
        return ratio + 1e-9 >= 4.5, ratio + 1e-9 >= 7.0
    return ratio + 1e-9 >= 3.0, ratio + 1e-9 >= 4.5


def parse_pair_spec(spec):
    """'名称=#fg,#bg' 或 '#fg,#bg' -> (name, fg, bg)。"""
    body = (spec or "").strip()
    name = ""
    if "=" in body:
        name, body = body.split("=", 1)
        name = name.strip()
    parts = [p.strip() for p in body.split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError("--pair 格式应为 名称=前景,背景（如 正文=#111111,#ffffff）: %r" % spec)
    return (name or "pair", parts[0], parts[1])


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        prog="contrast_check.py",
        description="WCAG 2.x 对比度检查：正常文字 AA 4.5 / AAA 7.0；大字与 UI 图形 AA 3.0 / AAA 4.5。",
        epilog="示例: contrast_check.py --pair \"正文=#111111,#ffffff\" --pair \"次要=#555555,#ffffff\"；失败退出码 1。",
    )
    parser.add_argument("--fg", default="", help="前景色")
    parser.add_argument("--bg", default="", help="背景色")
    parser.add_argument("--pair", action="append", default=[], help="名称=前景,背景（可重复）")
    parser.add_argument("--large", action="store_true", help="大字阈值（AA >= 3.0，AAA >= 4.5）")
    parser.add_argument("--ui", action="store_true", help="UI 图形/控件阈值（AA >= 3.0，AAA >= 4.5）")
    parser.add_argument("--min-ratio", type=float, default=None, help="自定义最低对比度（覆盖默认阈值）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    specs = []
    try:
        if args.fg or args.bg:
            if not (args.fg and args.bg):
                raise ValueError("--fg 与 --bg 必须同时提供")
            specs.append(("自定义组合", args.fg, args.bg))
        for spec in args.pair:
            name, fg, bg = parse_pair_spec(spec)
            specs.append((name, fg, bg))
        if not specs:
            raise ValueError("至少提供 --fg/--bg，或用 --pair \"名称=前景,背景\"（可重复）")
    except ValueError as exc:
        print("错误: %s" % exc, file=sys.stderr)
        return 2

    level = "large" if args.large else ("ui" if args.ui else "normal")
    results = []
    all_ok = True
    for name, fg, bg in specs:
        try:
            ratio = contrast_ratio(fg, bg)
        except ValueError as exc:
            print("错误: 「%s」%s" % (name, exc), file=sys.stderr)
            return 2
        aa, aaa = grade(ratio, level)
        req = float(args.min_ratio) if args.min_ratio is not None else (3.0 if level in ("large", "ui") else 4.5)
        passed = ratio + 1e-9 >= req
        all_ok = all_ok and passed
        results.append({"name": name, "fg": fg, "bg": bg, "ratio": round(ratio, 2), "requirement": req, "pass": passed, "aa": aa, "aaa": aaa, "level": level})
    if args.json:
        print(json.dumps({"level": level, "all_pass": all_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        label = {"normal": "正常文字：AA >= 4.5，AAA >= 7.0", "large": "大字：AA >= 3.0，AAA >= 4.5", "ui": "UI 图形：AA >= 3.0，AAA >= 4.5"}[level]
        print("WCAG 2.x 对比度检查（%s）" % label)
        for r in results:
            print("  [%s] %-24s %s on %s = %.2f:1（要求 >= %.2f；AA %s / AAA %s）" % (
                "PASS" if r["pass"] else "FAIL", r["name"], r["fg"], r["bg"], r["ratio"], r["requirement"],
                "✓" if r["aa"] else "✗", "✓" if r["aaa"] else "✗"))
        print("结果: %s" % ("全部通过" if all_ok else "存在未达标组合：调整前景/背景，或仅用于大字/装饰"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""browser_check.py — 离线“渲染就绪”静态检查（替代无头浏览器真渲染）。

设备端没有 GUI/浏览器/Playwright，本脚本不启动浏览器、不联网，而是从 HTML 结构与 SVG 几何
做可复现的静态审查，尽量提前发现“能生成但打开是白图/截断/缺数据/缺无障碍信息”的问题：
  1. 复用 html_report.validate_html 的 8 项技术校验（HTML 基础/离线自包含/内联 JSON/占位符/SVG
     结构/图表绑定/dom id/结构）；
  2. 必需区块与内容量：一句话结论、≥3 个 KPI、≥1 张图表、≥1 条洞察、数据说明；
  3. SVG 文本边界：按字号估算每个 <text> 的左右边界，检查是否超出 viewBox（防止标签被裁切）；
  4. 图表可访问性：role=img、aria-label、<title>、<desc>、图表数据表 <details> 数量与图表数一致；
  5. HTML 标签配对（HTMLParser）与 section/figure 完整性；
  6. 打印样式 @media print 存在；每张图表卡片有 figcaption。
输出 JSON：ok / mode="offline-static" / checks / issues / warnings / human_summary。
退出码 0=通过，1=有问题，2=输入不可读。--strict 把 warnings 视为失败。
注意：这是静态审查，不等于真实浏览器渲染截图；交付前仍应人工/设备查看 HTML。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from html_report import validate_html

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class _BalanceParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.mismatches: list[str] = []
        self.counts: dict[str, int] = {}
        self.tag_ids: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        self.counts[tag] = self.counts.get(tag, 0) + 1
        attr_map = dict(attrs)
        if attr_map.get("id"):
            self.tag_ids.append((tag, attr_map["id"]))
        if tag not in VOID_TAGS:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        self.counts[tag] = self.counts.get(tag, 0) + 1

    def handle_endtag(self, tag):
        if tag in VOID_TAGS:
            return
        if not self.stack:
            self.mismatches.append(f"第 {self.getpos()[0]} 行多余的结束标签 </{tag}>")
            return
        if self.stack[-1][0] == tag:
            self.stack.pop()
            return
        # 允许隐式关闭的可选结束标签（li/p/td/tr 等），其余记为不匹配
        optional = {"li", "p", "td", "th", "tr", "thead", "tbody", "option", "dt", "dd"}
        depth = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                depth = i
                break
        if depth is None:
            self.mismatches.append(f"第 {self.getpos()[0]} 行出现未打开标签的结束标签 </{tag}>")
            return
        for open_tag, line in self.stack[depth + 1:]:
            if open_tag not in optional:
                self.mismatches.append(f"第 {line} 行 <{open_tag}> 未正确闭合（在 </{tag}> 前）")
        del self.stack[depth:]


def _estimate_text_width(text: str, size: float) -> float:
    width = 0.0
    for ch in text:
        if ord(ch) > 0x2E80:
            width += size * 1.0
        elif ch in "ilI.,:;|'! ":
            width += size * 0.32
        elif ch.isupper():
            width += size * 0.68
        else:
            width += size * 0.56
    return width


def check_svg_geometry(html: str) -> tuple[list[str], list[str], int]:
    issues: list[str] = []
    warnings: list[str] = []
    svgs = re.findall(r"<svg\b[^>]*>.*?</svg>", html, flags=re.S | re.I)
    ns = "{http://www.w3.org/2000/svg}"
    for idx, svg in enumerate(svgs, 1):
        try:
            root = ET.fromstring(svg)
        except ET.ParseError as exc:
            issues.append(f"SVG {idx} 解析失败: {exc}")
            continue
        chart_id = root.attrib.get("data-chart", f"#{idx}")
        viewbox = re.split(r"[\s,]+", root.attrib.get("viewBox", "").strip())
        if len(viewbox) != 4:
            issues.append(f"{chart_id}: viewBox 非法，无法检查文本边界")
            continue
        try:
            vb_w, vb_h = float(viewbox[2]), float(viewbox[3])
        except ValueError:
            issues.append(f"{chart_id}: viewBox 数值非法")
            continue
        text_count = 0
        overflow = 0
        for node in root.iter(f"{ns}text"):
            text = "".join(node.itertext()).strip()
            if not text:
                continue
            text_count += 1
            try:
                x = float(node.attrib.get("x", "0"))
                y = float(node.attrib.get("y", "0"))
                size = float(node.attrib.get("font-size", "12"))
            except ValueError:
                issues.append(f"{chart_id}: 文本坐标/字号非法: {text[:20]!r}")
                continue
            anchor = node.attrib.get("text-anchor", "start")
            width = _estimate_text_width(text, size)
            if anchor == "middle":
                left, right = x - width / 2, x + width / 2
            elif anchor == "end":
                left, right = x - width, x
            else:
                left, right = x, x + width
            if left < -3 or right > vb_w + 3 or y - size < -3 or y > vb_h + 3:
                overflow += 1
                if overflow <= 3:
                    warnings.append(f"{chart_id}: 文本可能越界（估算 [{left:.0f}, {right:.0f}]，viewBox 宽 {vb_w:.0f}）: {text[:18]!r}")
                    # 越界超过 12px 视为明确截断风险
                    if right - vb_w > 12 or left < -12:
                        issues.append(f"{chart_id}: 文本超出 viewBox 超过 12px，可能被裁切: {text[:18]!r}")
        if text_count == 0:
            issues.append(f"{chart_id}: SVG 没有任何文本标签（无标题/坐标/数值标注）")
    return issues, warnings, len(svgs)


def run_static_check(html: str, file_path: str | None = None, strict: bool = False) -> dict:
    base = validate_html(html, file_path, strict=False)
    issues: list[str] = list(base["errors"])
    warnings: list[str] = list(base["warnings"])
    checks: dict[str, str] = dict(base["validation"]["checks"])

    # 1) 区块内容量
    section_issues = []
    kpi_count = len(re.findall(r'class="card kpi"', html))
    if kpi_count < 3:
        section_issues.append(f"KPI 卡片只有 {kpi_count} 个（建议 3-6 个）")
    chart_cards = len(re.findall(r'class="chart-card"', html))
    if chart_cards < 1:
        section_issues.append("没有任何图表卡片")
    if 'class="card insight"' not in html:
        section_issues.append("没有任何洞察条目")
    if 'class="auto-note"' in html:
        warnings.append("报告处于自动初稿模式（仅事实摘录）；正式交付前请用 --spec 提供带 fact/cause/action 的洞察")
    checks["content_sections"] = "fail" if section_issues else "pass"
    issues.extend(f"[content] {item}" for item in section_issues)

    # 2) SVG 文本边界
    geo_issues, geo_warnings, svg_count = check_svg_geometry(html)
    checks["svg_text_fit"] = "warn" if geo_warnings and not geo_issues else ("fail" if geo_issues else "pass")
    issues.extend(f"[svg_fit] {item}" for item in geo_issues)
    warnings.extend(geo_warnings)

    # 3) 可访问性与图表数据表
    a11y_issues = []
    for match in re.finditer(r"<svg\b[^>]*>", html):
        tag = match.group(0)
        if 'role="img"' not in tag:
            a11y_issues.append("SVG 缺少 role=\"img\"")
        if "aria-label=" not in tag:
            a11y_issues.append("SVG 缺少 aria-label")
    detail_tables = len(re.findall(r'<details class="data-table">', html))
    if detail_tables < chart_cards:
        a11y_issues.append(f"图表 {chart_cards} 张，但数据表只有 {detail_tables} 个（每张图应有可访问数据表）")
    if "scroll" not in html and chart_cards > 6:
        warnings.append("图表数量较多，考虑检查打印分页")
    checks["a11y_chart_tables"] = "fail" if a11y_issues else "pass"
    issues.extend(f"[a11y] {item}" for item in a11y_issues)

    # 4) 标签配对
    parser = _BalanceParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception as exc:
        parser.mismatches.append(f"HTML 解析异常: {exc}")
    for tag, line in parser.stack:
        if tag not in ("html", "body"):
            parser.mismatches.append(f"第 {line} 行 <{tag}> 未闭合")
    checks["tag_balance"] = "fail" if parser.mismatches else "pass"
    issues.extend(f"[tag_balance] {item}" for item in parser.mismatches[:8])

    # 5) 必需结构与样式
    structure_issues = []
    if "@media print" not in html:
        structure_issues.append("缺少 @media print 打印样式")
    if len(re.findall(r"<figcaption>", html)) < chart_cards:
        structure_issues.append("存在没有 figcaption 的图表卡片")
    if len(re.findall(r"<table\b", html)) < 1:
        structure_issues.append("缺少关键数字表（<table>）")
    for blocked in ("<script src=", "<link rel=\"stylesheet\"", "echarts.init", "cdn.jsdelivr.net", "unpkg.com", "registry.npmmirror.com"):
        if blocked in html:
            structure_issues.append(f"检测到不期望的外部/JS 依赖片段: {blocked}")
    checks["render_ready"] = "fail" if structure_issues else "pass"
    issues.extend(f"[render_ready] {item}" for item in structure_issues)

    if strict:
        issues.extend(warnings)
        warnings = []
    ok = not issues
    return {
        "ok": ok,
        "generated_by": "browser_check.py",
        "mode": "offline-static",
        "file": file_path,
        "checks": checks,
        "issues": issues,
        "warnings": warnings,
        "stats": {"charts": chart_cards, "svgs": svg_count, "kpis": kpi_count, "data_tables": detail_tables},
        "human_summary": (
            f"离线静态渲染检查{'通过' if ok else '未通过'}（{len(checks)} 项；图表 {chart_cards}，SVG {svg_count}，KPI {kpi_count}；"
            f"{len(issues)} 个问题，{len(warnings)} 个警告）。本检查不替代真实浏览器/设备打开预览。"
        ),
        "notice": "无头浏览器真渲染已移除（设备无浏览器）；本检查基于 HTML/SVG 结构与几何静态审查。",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="browser_check.py",
        description="离线渲染就绪静态检查（HTML 结构 + SVG 文本边界 + 可访问性 + 标签配对）；不启动浏览器、不联网。",
        epilog="示例: python3 browser_check.py outputs/report.html [--strict] [--output check.json]",
    )
    parser.add_argument("html", help="待检查的 HTML 报告")
    parser.add_argument("--strict", action="store_true", help="把 warnings 也视为失败")
    parser.add_argument("--output", help="把检查结果 JSON 写入文件")
    args = parser.parse_args(argv)
    try:
        html = Path(args.html).read_text(encoding="utf-8")
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"无法读取 HTML: {exc}"}, ensure_ascii=False))
        return 2
    result = run_static_check(html, str(Path(args.html).resolve()), strict=args.strict)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

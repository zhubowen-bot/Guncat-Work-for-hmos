#!/usr/bin/env python3
"""html_report.py — 从 xlsx_analyze.py 的分析 JSON 生成离线自包含 HTML 报告 + 技术校验。

两种模式：
  1) 生成（默认）：
       python3 html_report.py build analysis.json --output report.html [--spec report_spec.json] [--force]
     输出纯 HTML + 内联 CSS + 内联 SVG 图表 + 内联 JSON 数据；零外网依赖、零 JS 依赖，
     双击即可离线打开（无 ECharts CDN、无 fetch、无外链字体）。
     不传 --spec 时自动生成 KPI / 趋势线 / 分类条形图 / 事实型发现，作为可运行初稿；
     正式交付请提供 report_spec.json（summary、kpis、charts、insights[fact/cause/action]、next_steps）。
  2) 校验：
       python3 html_report.py --validate-html report.html [--strict]
     执行 8 项静态检查：HTML 基础结构、离线自包含（禁外链脚本/样式/图片）、内联 JSON 可解析且无
     NaN/Infinity、占位符/模板残留、SVG 结构（well-formed/role/title/desc/可绘制图元）、图表绑定
     （卡片 id ↔ SVG data-chart ↔ 内联数据 charts）、图表数据非空且为有限数、可见文本无 NaN/None。
     输出 JSON；ok=false 时退出码 1；--strict 把 warnings 也视为失败。

不涉及浏览器渲染（设备无 GUI/浏览器）；真渲染就绪的额外静态检查由 browser_check.py 完成。
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

GENERATOR = "html_report.py"
PALETTE = ["#2563eb", "#0d9488", "#d97706", "#dc2626", "#7c3aed", "#64748b", "#0891b2", "#be185d"]
INK = "#0f172a"
MUTED = "#64748b"
GRID = "#e2e8f0"
AXIS = "#94a3b8"
FONT_STACK = "system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', 'Source Han Sans SC', sans-serif"

TYPE_LABELS = {
    "outlier": "离群值", "distribution": "分布偏态", "concentration": "集中度", "composition": "构成",
    "comparison": "分组对比", "trend": "趋势", "spike": "异常波动", "growth_rate": "增长率",
    "periodicity": "周期性", "correlation": "相关性", "percentile": "长尾分位",
    "cross_dimension": "交叉维度", "data_quality": "数据质量",
}
TYPE_ORDER = ["trend", "growth_rate", "spike", "outlier", "concentration", "comparison", "correlation",
              "distribution", "data_quality", "percentile", "cross_dimension", "periodicity", "composition"]
TRAP_ACTIONS = {
    "title_rows": "确认表头行已正确识别（跳过标题/说明行），核对列名与口径。",
    "merged_header": "按合并范围恢复多级表头后再引用列名，不要用无边界前向填充。",
    "merged_cells": "按 merge range 恢复锚点值并保留原始行号。",
    "duplicate_header": "确认重名列的口径差异并重命名后再聚合。",
    "blank_header": "核对空表头列对应的原始单元格，补齐列名。",
    "percent_string": "确认百分比已按小数解析（15% → 0.15）后再聚合。",
    "numeric_text": "确认带单位/千分位数值的量级与币种后再计算。",
    "date_serial": "日期序列号已换算为日期后再用于时间趋势。",
    "date_string": "日期已解析为日期类型后再用于时间趋势。",
    "formula_error_cells": "定位并修复/剔除公式错误值，记录剔除条数，不要用 0 掩盖。",
    "formula_cache_missing": "从明细重算，或先在表格软件中重算保存以生成缓存值。",
    "summary_rows": "聚合时已剔除汇总行；请用合计行回验分项之和是否一致。",
    "mixed_types": "核对混合类型列，按数值聚合时统计被转为空值的行数。",
    "vba_macro": "宏未执行；确认 VBA 计算结果是否影响本报告。",
}

CSS = """
:root { --ink: #0f172a; --muted: #64748b; --line: #e2e8f0; --bg: #f1f5f9; --card: #ffffff;
  --accent: #2563eb; --teal: #0d9488; --amber: #b45309; --red: #b91c1c; }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink);
  font-family: system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', sans-serif;
  font-size: 14px; line-height: 1.65; }
.wrap { max-width: 1080px; margin: 0 auto; padding: 28px 20px 48px; }
.hero { background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%); color: #fff; border-radius: 18px;
  padding: 30px 32px 26px; margin-bottom: 20px; }
.eyebrow { font-size: 12px; letter-spacing: .12em; text-transform: uppercase; color: #bfdbfe; margin-bottom: 8px; }
.hero h1 { margin: 0 0 8px; font-size: 28px; line-height: 1.3; font-weight: 700; }
.hero .subtitle { margin: 0 0 14px; color: #dbeafe; font-size: 14px; max-width: 820px; }
.hero .meta { font-size: 12px; color: #bfdbfe; display: flex; flex-wrap: wrap; gap: 6px 18px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 14px; padding: 20px 22px;
  box-shadow: 0 1px 2px rgba(15,23,42,.04); }
.section-title { font-size: 16px; margin: 26px 0 12px; display: flex; align-items: center; gap: 8px; }
.section-title::before { content: ""; width: 4px; height: 16px; border-radius: 2px; background: var(--accent); }
.summary { border-left: 4px solid var(--accent); margin-bottom: 16px; }
.summary h2 { font-size: 13px; color: var(--muted); font-weight: 600; margin: 0 0 6px; letter-spacing: .04em; }
.summary p { margin: 0; font-size: 17px; font-weight: 600; line-height: 1.55; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }
.kpi { padding: 16px 18px; }
.kpi .label { font-size: 12px; color: var(--muted); margin-bottom: 6px; }
.kpi .value { font-size: 24px; font-weight: 700; line-height: 1.25; word-break: break-word; }
.kpi .value.small { font-size: 18px; }
.kpi .note { font-size: 12px; color: var(--muted); margin-top: 6px; }
.kpi .delta { display: inline-block; font-size: 12px; font-weight: 600; margin-left: 6px; padding: 1px 6px; border-radius: 999px; }
.kpi .delta.up { color: #047857; background: #d1fae5; }
.kpi .delta.down { color: #b91c1c; background: #fee2e2; }
.kpi .delta.flat { color: #475569; background: #e2e8f0; }
.charts { display: grid; grid-template-columns: 1fr; gap: 14px; }
.chart-card { margin: 0; padding: 18px 20px 14px; background: var(--card); border: 1px solid var(--line); border-radius: 14px; }
.chart-card figcaption h3 { font-size: 15px; margin: 0 0 3px; }
.chart-card figcaption p { font-size: 12px; color: var(--muted); margin: 0 0 8px; }
.chart-svg { width: 100%; height: auto; display: block; }
.chart-svg text { font-family: system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', 'PingFang SC', 'Noto Sans SC', sans-serif; }
.data-table { margin-top: 8px; font-size: 12px; color: var(--muted); }
.data-table summary { cursor: pointer; color: var(--accent); }
.data-table table { margin-top: 6px; }
.insights { display: grid; gap: 12px; }
.insight { padding: 18px 20px; }
.insight-head { display: flex; align-items: center; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.insight-head .idx { font-size: 12px; font-weight: 700; color: #fff; background: var(--accent); border-radius: 6px; padding: 2px 7px; }
.insight-head h3 { font-size: 15px; margin: 0; }
.tag { font-size: 11px; padding: 1px 8px; border-radius: 999px; background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; }
.insight dl { margin: 0; display: grid; grid-template-columns: 88px 1fr; gap: 8px 12px; }
.insight dt { color: var(--muted); font-size: 12px; font-weight: 600; padding-top: 1px; }
.insight dd { margin: 0; }
.insight .action { color: #065f46; }
.auto-note { font-size: 12px; color: var(--amber); background: #fffbeb; border: 1px solid #fde68a; border-radius: 10px; padding: 8px 12px; margin: 0 0 12px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 12px; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.table-wrap { overflow-x: auto; }
.notes ul { margin: 8px 0 0; padding-left: 20px; }
.notes li { margin: 4px 0; }
.notes code { background: #f1f5f9; border-radius: 4px; padding: 1px 5px; font-size: 12px; word-break: break-word; }
.trap { display: inline-block; font-size: 11px; font-weight: 700; padding: 1px 7px; border-radius: 999px; margin-right: 6px; }
.trap.high { background: #fee2e2; color: #b91c1c; }
.trap.medium { background: #fef3c7; color: #92400e; }
.trap.low { background: #e2e8f0; color: #475569; }
.muted { color: var(--muted); }
.steps ol { margin: 8px 0 0; padding-left: 20px; }
footer { margin-top: 26px; font-size: 12px; color: var(--muted); text-align: center; line-height: 1.8; }
@media (min-width: 860px) { .charts.two { grid-template-columns: 1fr; } }
@media print {
  body { background: #fff; }
  .wrap { max-width: none; padding: 0; }
  .hero { border-radius: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .card, .chart-card { box-shadow: none; break-inside: avoid; }
  .chart-card { page-break-inside: avoid; }
  .data-table { display: none; }
  a { color: inherit; text-decoration: none; }
}
"""

ACTION_TEMPLATE = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="__GENERATOR__">
<meta name="description" content="__META_DESC__">
<title>__TITLE__</title>
<style>__CSS__</style>
</head>
<body>
<div class="wrap">
<header class="hero">
  <div class="eyebrow">数据分析报告 · 离线自包含</div>
  <h1>__TITLE__</h1>
  <p class="subtitle">__SUBTITLE__</p>
  <div class="meta"><span>数据源：__SOURCE_NAME__</span><span>生成时间：__GENERATED_AT__</span><span>报告 ID：__REPORT_ID__</span></div>
</header>
<main>
  <section class="card summary" aria-label="一句话结论">
    <h2>一句话结论</h2>
    <p>__SUMMARY__</p>
  </section>
  <h2 class="section-title">关键指标</h2>
  <section class="kpis" aria-label="关键指标">__KPI_CARDS__</section>
  <h2 class="section-title">图表</h2>
  <section class="charts" aria-label="图表">__CHARTS__</section>
  <h2 class="section-title">洞察与行动建议</h2>
  <section class="insights" aria-label="洞察与行动建议">__INSIGHTS__</section>
  <h2 class="section-title">关键数字表</h2>
  <section class="card table-wrap" aria-label="关键数字表">__STATS_TABLE__</section>
  <h2 class="section-title">下一步建议</h2>
  <section class="card steps" aria-label="下一步建议">__NEXT_STEPS__</section>
  <h2 class="section-title">数据说明与质量</h2>
  <section class="card notes" aria-label="数据说明与质量">__NOTES__</section>
</main>
<footer>本报告由本地脚本 __GENERATOR__ 生成 · 纯 HTML + 内联 SVG + 内联 JSON 数据，不依赖网络、外部 CDN、浏览器插件或 JavaScript 运行时 · 图表为可访问的静态矢量图，附数据表</footer>
</div>
<script type="application/json" id="report-data">__DATA_JSON__</script>
</body>
</html>
"""


# ----------------------------------------------------------------------------
# 格式化与转义
# ----------------------------------------------------------------------------

def esc(value) -> str:
    return html_lib.escape(str(value if value is not None else ""), quote=True)


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _sanitize(value):
    """递归把 NaN/Infinity 转为 None，保证 JSON 合法。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize(v) for v in value]
    if isinstance(value, (datetime,)):
        return value.isoformat()
    return value


def fmt_number(value, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    if not _finite(value):
        return "—"
    number = float(value)
    if abs(number - round(number)) < 1e-9 and abs(number) < 1e15:
        return f"{int(round(number)):,}"
    return f"{number:,.{digits}f}".rstrip("0").rstrip(".")


def fmt_compact(value) -> str:
    """KPI/轴标签用的紧凑数字：>=1e8 亿，>=1e4 万，否则千分位。"""
    if value is None or not _finite(value):
        return "—"
    number = float(value)
    if abs(number) >= 1e8:
        return f"{number / 1e8:,.2f} 亿".replace(".00", "")
    if abs(number) >= 1e4:
        return f"{number / 1e4:,.2f} 万".replace(".00", "")
    if abs(number - round(number)) < 1e9 and abs(number) < 1e9:
        if abs(number - round(number)) < 1e-9:
            return f"{int(round(number)):,}"
    return f"{number:,.2f}".rstrip("0").rstrip(".")


def fmt_axis(value) -> str:
    if value is None or not _finite(value):
        return ""
    number = float(value)
    if abs(number) >= 1e8:
        text = f"{number / 1e8:g}亿"
    elif abs(number) >= 1e4:
        text = f"{number / 1e4:g}万"
    elif abs(number - round(number)) < 1e-9:
        text = f"{int(round(number))}"
    else:
        text = f"{number:.3g}"
    return text


def fmt_percent(value, digits: int = 1) -> str:
    if not _finite(value):
        return "—"
    return f"{float(value) * 100:.{digits}f}%"


def shorten(text, limit: int) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


# ----------------------------------------------------------------------------
# SVG 图表（纯内联，无 JS）
# ----------------------------------------------------------------------------

def _nice_step(span: float) -> float:
    if span <= 0:
        return 1.0
    raw = span / 4.0
    magnitude = 10 ** math.floor(math.log10(raw))
    norm = raw / magnitude
    if norm <= 1:
        step = 1.0
    elif norm <= 2:
        step = 2.0
    elif norm <= 2.5:
        step = 2.5
    elif norm <= 5:
        step = 5.0
    else:
        step = 10.0
    return step * magnitude


def _axis_ticks(vmin: float, vmax: float, target: int = 4):
    if not (_finite(vmin) and _finite(vmax)):
        return [0.0, 1.0]
    if vmax <= vmin:
        vmax = vmin + (abs(vmin) * 0.1 or 1.0)
    step = _nice_step(vmax - vmin)
    start = math.ceil(vmin / step - 1e-9) * step
    ticks = []
    value = start
    while value <= vmax + step * 1e-6 and len(ticks) < 12:
        ticks.append(round(value, 10))
        value += step
    if not ticks:
        ticks = [vmin, vmax]
    return ticks


def _svg_text(x, y, text, size=12, fill=INK, anchor="start", weight="normal", extra="") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
        f'text-anchor="{anchor}" font-weight="{weight}"{(" " + extra) if extra else ""}>{esc(text)}</text>'
    )


def _marker(shape: str, cx: float, cy: float, color: str) -> str:
    if shape == "square":
        return f'<rect x="{cx - 3.2:.1f}" y="{cy - 3.2:.1f}" width="6.4" height="6.4" fill="{color}" stroke="#fff" stroke-width="0.8"/>'
    if shape == "diamond":
        return f'<polygon points="{cx:.1f},{cy - 4:.1f} {cx + 4:.1f},{cy:.1f} {cx:.1f},{cy + 4:.1f} {cx - 4:.1f},{cy:.1f}" fill="{color}" stroke="#fff" stroke-width="0.8"/>'
    if shape == "triangle":
        return f'<polygon points="{cx:.1f},{cy - 4:.1f} {cx + 4:.1f},{cy + 3.4:.1f} {cx - 4:.1f},{cy + 3.4:.1f}" fill="{color}" stroke="#fff" stroke-width="0.8"/>'
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.4" fill="{color}" stroke="#fff" stroke-width="0.8"/>'


def render_line_svg(chart: dict, chart_id: str) -> str | None:
    x = [str(v) for v in chart.get("x", [])]
    raw_series = chart.get("series", []) or []
    series = []
    for item in raw_series:
        values = []
        for v in item.get("values", []):
            if v is None or isinstance(v, bool):
                values.append(None)
            else:
                try:
                    number = float(v)
                    values.append(number if math.isfinite(number) else None)
                except (TypeError, ValueError):
                    values.append(None)
        series.append({"name": str(item.get("name", "系列")), "values": values})
    if not x or not series or not any(any(v is not None for v in s["values"]) for s in series):
        return None
    W, H = 720, 320
    ml, mr, mt, mb = 66, 26, 58, 50
    pw, ph = W - ml - mr, H - mt - mb
    n = len(x)
    all_values = [v for s in series for v in s["values"] if v is not None]
    vmin, vmax = min(all_values), max(all_values)
    span = vmax - vmin
    pad = span * 0.12 if span > 0 else (abs(vmax) * 0.15 or 1.0)
    low = vmin - pad
    if vmin >= 0:
        low = max(0.0, low)
    high = vmax + pad
    ticks = _axis_ticks(low, high)
    y_low, y_high = min(low, ticks[0]), max(high, ticks[-1])
    if y_high <= y_low:
        y_high = y_low + 1
    def x_pos(i):
        return ml + (pw / 2 if n == 1 else pw * i / (n - 1))
    def y_pos(v):
        return mt + ph * (1 - (v - y_low) / (y_high - y_low))
    unit = chart.get("unit")
    parts = [f'<svg class="chart-svg" data-chart="{esc(chart_id)}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(chart.get("title", "趋势图"))}" xmlns="http://www.w3.org/2000/svg">']
    parts.append(f'<title>{esc(chart.get("title", "趋势图"))}</title>')
    parts.append(f'<desc>{esc(chart.get("subtitle") or "折线图，数据点与坐标详见下方数据表")}</desc>')
    parts.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
    for tick in ticks:
        py = y_pos(tick)
        if py < mt - 1 or py > mt + ph + 1:
            continue
        parts.append(f'<line x1="{ml}" y1="{py:.1f}" x2="{W - mr}" y2="{py:.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(_svg_text(ml - 8, py + 3.5, fmt_axis(tick), size=10.5, fill=MUTED, anchor="end"))
    parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{W - mr}" y2="{mt + ph}" stroke="{AXIS}" stroke-width="1"/>')
    if unit:
        parts.append(_svg_text(ml, 16, f"单位：{unit}", size=11, fill=MUTED))
    # 图例
    legend_x = ml
    for idx, item in enumerate(series[:4]):
        color = PALETTE[idx % len(PALETTE)]
        shapes = ["circle", "square", "diamond", "triangle"]
        label = shorten(item["name"], 12)
        if legend_x > W - 110:
            break
        parts.append(f'<line x1="{legend_x}" y1="34" x2="{legend_x + 16}" y2="34" stroke="{color}" stroke-width="2.2"/>')
        parts.append(_marker(shapes[idx % 4], legend_x + 8, 34, color))
        parts.append(_svg_text(legend_x + 22, 38, label, size=11.5, fill=INK))
        legend_x += 34 + sum(11.5 if ord(ch) > 127 else 6.4 for ch in shorten(item["name"], 12))
    # 数据折线（None 断开，不跨缺口连线）
    for idx, item in enumerate(series[:4]):
        color = PALETTE[idx % len(PALETTE)]
        shapes = ["circle", "square", "diamond", "triangle"]
        dash = ["", ' stroke-dasharray="6 4"', ' stroke-dasharray="2 3"', ' stroke-dasharray="8 3 2 3"'][idx % 4]
        run = []
        for i, v in enumerate(item["values"]):
            if v is None:
                if len(run) >= 2:
                    points = " ".join(f"{x_pos(j):.1f},{y_pos(item['values'][j]):.1f}" for j in run)
                    parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"{dash}/>')
                run = []
            else:
                run.append(i)
        if len(run) >= 2:
            points = " ".join(f"{x_pos(j):.1f},{y_pos(item['values'][j]):.1f}" for j in run)
            parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"{dash}/>')
    # 标记点 + 悬浮提示 + 少点时直接标数值
    for idx, item in enumerate(series[:4]):
        color = PALETTE[idx % len(PALETTE)]
        shapes = ["circle", "square", "diamond", "triangle"]
        for i, v in enumerate(item["values"]):
            if v is None or i >= n:
                continue
            px, py = x_pos(i), y_pos(v)
            parts.append(f'<g><title>{esc(item["name"])} · {esc(x[i])}：{esc(fmt_number(v))}</title>{_marker(shapes[idx % 4], px, py, color)}</g>')
            if len(series) == 1 and n <= 8:
                parts.append(_svg_text(px, py - 9, fmt_compact(v), size=10.5, fill=INK, anchor="middle"))
    # x 轴标签（点数多时抽稀）
    step = max(1, math.ceil(n / 10))
    shown = list(range(0, n, step))
    if shown and shown[-1] != n - 1:
        if n - 1 - shown[-1] < step * 0.6:
            shown[-1] = n - 1
        else:
            shown.append(n - 1)
    for i in shown:
        anchor = "start" if (i == 0 and n > 1) else ("end" if i == n - 1 and n > 1 else "middle")
        label_x = x_pos(i) - 2 if anchor == "start" else (x_pos(i) + 2 if anchor == "end" else x_pos(i))
        parts.append(_svg_text(label_x, H - mb + 22, shorten(x[i], 10), size=10.5, fill=MUTED, anchor=anchor))
    parts.append("</svg>")
    return "".join(parts)


def render_bar_svg(chart: dict, chart_id: str) -> str | None:
    categories = [str(c) for c in chart.get("categories", [])]
    values = []
    for v in chart.get("values", []):
        try:
            number = float(v)
        except (TypeError, ValueError):
            number = None
        values.append(number if number is not None and math.isfinite(number) else None)
    pairs = [(c, v) for c, v in zip(categories, values) if v is not None]
    if not pairs:
        return None
    pairs = pairs[:20]
    n = len(pairs)
    W = 720
    ml, mr, mt, row, mb = 138, 84, 56, 30, 34
    H = mt + n * row + mb
    pw = W - ml - mr
    vals = [v for _, v in pairs]
    vmin, vmax = min(vals), max(vals)
    if vmin < 0:
        total_span = abs(vmin) + max(vmax, 0.0) or 1.0
        x0 = ml + pw * abs(vmin) / total_span
        pos_max = max(vmax, 0.0) or 1.0
        neg_max = abs(vmin) or 1.0
        scale_pos = (W - mr - x0) / pos_max
        scale_neg = (x0 - ml) / neg_max
        def bx(v):
            return x0 + v * scale_pos if v >= 0 else x0 + v * scale_neg
        tick_lo, tick_hi = min(vmin, 0.0), max(0.0, vmax)
    else:
        x0 = ml
        scale = pw / (vmax or 1.0)
        def bx(v):
            return ml + v * scale
        tick_lo, tick_hi = 0.0, vmax
    unit = chart.get("unit")
    parts = [f'<svg class="chart-svg" data-chart="{esc(chart_id)}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(chart.get("title", "条形图"))}" xmlns="http://www.w3.org/2000/svg">']
    parts.append(f'<title>{esc(chart.get("title", "条形图"))}</title>')
    parts.append(f'<desc>{esc(chart.get("subtitle") or "横向条形图，数值标注在条形末端，详见下方数据表")}</desc>')
    parts.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
    if unit:
        parts.append(_svg_text(ml, 16, f"单位：{unit}", size=11, fill=MUTED))
    ticks = _axis_ticks(tick_lo, tick_hi)
    for tick in ticks:
        px = bx(tick)
        if px < ml - 2 or px > W - mr + 2:
            continue
        parts.append(f'<line x1="{px:.1f}" y1="{mt - 8}" x2="{px:.1f}" y2="{H - mb + 2}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(_svg_text(px, H - mb + 18, fmt_axis(tick), size=10.5, fill=MUTED, anchor="middle"))
    parts.append(f'<line x1="{x0:.1f}" y1="{mt - 8}" x2="{x0:.1f}" y2="{H - mb + 2}" stroke="{AXIS}" stroke-width="1"/>')
    for i, (name, value) in enumerate(pairs):
        y = mt + i * row
        bar_h = row * 0.6
        left, right = min(x0, bx(value)), max(x0, bx(value))
        width = max(1.5, right - left)
        color = PALETTE[0] if i == 0 else PALETTE[1] if i == 1 else "#64748b"
        parts.append(f'<g><title>{esc(name)}：{esc(fmt_number(value))}</title>')
        parts.append(f'<rect x="{left:.1f}" y="{y + (row - bar_h) / 2:.1f}" width="{width:.1f}" height="{bar_h:.1f}" rx="3" fill="{color}"/>')
        parts.append(_svg_text(ml - 10, y + row / 2 + 4, shorten(name, 8), size=11.5, fill=INK, anchor="end"))
        if value >= 0:
            parts.append(_svg_text(right + 6, y + row / 2 + 4, fmt_compact(value), size=11, fill=INK, anchor="start", weight="600"))
        else:
            parts.append(_svg_text(left - 6, y + row / 2 + 4, fmt_compact(value), size=11, fill=INK, anchor="end", weight="600"))
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def render_histogram_svg(chart: dict, chart_id: str) -> str | None:
    values = []
    for v in chart.get("values", []):
        try:
            number = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            values.append(number)
    if len(values) < 2:
        return None
    bins = int(chart.get("bins") or 10)
    bins = max(3, min(20, bins))
    vmin, vmax = min(values), max(values)
    if vmax <= vmin:
        vmax = vmin + 1.0
    width = (vmax - vmin) / bins
    counts = [0] * bins
    for v in values:
        idx = min(bins - 1, int((v - vmin) / width))
        counts[idx] += 1
    W, H = 720, 300
    ml, mr, mt, mb = 58, 22, 52, 52
    pw, ph = W - ml - mr, H - mt - mb
    ticks = _axis_ticks(0.0, float(max(counts)))
    top = max(ticks[-1], float(max(counts)), 1.0)
    def y_pos(c):
        return mt + ph * (1 - c / top)
    unit = chart.get("unit")
    parts = [f'<svg class="chart-svg" data-chart="{esc(chart_id)}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(chart.get("title", "直方图"))}" xmlns="http://www.w3.org/2000/svg">']
    parts.append(f'<title>{esc(chart.get("title", "直方图"))}</title>')
    parts.append(f'<desc>{esc(chart.get("subtitle") or "直方图：横轴为数值分箱，纵轴为频数，详见下方数据表")}</desc>')
    parts.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="#ffffff"/>')
    if unit:
        parts.append(_svg_text(ml, 16, f"单位：{unit}", size=11, fill=MUTED))
    for tick in ticks:
        py = y_pos(tick)
        parts.append(f'<line x1="{ml}" y1="{py:.1f}" x2="{W - mr}" y2="{py:.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(_svg_text(ml - 8, py + 3.5, fmt_axis(tick), size=10.5, fill=MUTED, anchor="end"))
    slot = pw / bins
    bar_w = max(3.0, slot - 3.0)
    for i, count in enumerate(counts):
        left = ml + i * slot + (slot - bar_w) / 2
        top_y = y_pos(count)
        bottom = mt + ph
        parts.append(f'<g><title>{esc(fmt_number(vmin + i * width, 2))} ~ {esc(fmt_number(vmin + (i + 1) * width, 2))}：{count} 条</title>')
        parts.append(f'<rect x="{left:.1f}" y="{top_y:.1f}" width="{bar_w:.1f}" height="{max(0.0, bottom - top_y):.1f}" rx="2" fill="{PALETTE[0]}"/>')
        if bins <= 12 and count > 0:
            parts.append(_svg_text(left + bar_w / 2, top_y - 5, str(count), size=10.5, fill=INK, anchor="middle"))
        parts.append("</g>")
    parts.append(f'<line x1="{ml}" y1="{mt + ph}" x2="{W - mr}" y2="{mt + ph}" stroke="{AXIS}" stroke-width="1"/>')
    for i in range(bins + 1):
        if i not in (0, bins // 2, bins) and bins > 6 and i % 2 == 1:
            continue
        px = ml + i * slot
        parts.append(_svg_text(px, H - mb + 22, fmt_axis(vmin + i * width), size=10.5, fill=MUTED, anchor="middle"))
    if chart.get("x_label"):
        parts.append(_svg_text(ml + pw / 2, H - 8, str(chart["x_label"]), size=11, fill=MUTED, anchor="middle"))
    parts.append("</svg>")
    return "".join(parts)


def render_chart(chart: dict, chart_id: str) -> str | None:
    ctype = str(chart.get("type", "line")).lower()
    if ctype == "line":
        return render_line_svg(chart, chart_id)
    if ctype == "bar":
        return render_bar_svg(chart, chart_id)
    if ctype == "histogram":
        return render_histogram_svg(chart, chart_id)
    return None


def chart_data_table(chart: dict) -> str:
    """图表的可访问数据表（附在 <details> 中）。"""
    ctype = str(chart.get("type", "line")).lower()
    rows = []
    if ctype == "line":
        x = [str(v) for v in chart.get("x", [])]
        series = chart.get("series", [])
        head = "<tr><th>" + esc(chart.get("x_label") or "期间") + "</th>" + "".join(f'<th class="num">{esc(s.get("name", "值"))}</th>' for s in series) + "</tr>"
        for i, label in enumerate(x):
            cells = "".join(f'<td class="num">{esc(fmt_number(s.get("values", [None] * len(x))[i]) if i < len(s.get("values", [])) else "—")}</td>' for s in series)
            rows.append(f"<tr><td>{esc(label)}</td>{cells}</tr>")
    elif ctype == "bar":
        head = f'<tr><th>{esc(chart.get("category_label") or "类别")}</th><th class="num">数值</th></tr>'
        for name, value in zip(chart.get("categories", []), chart.get("values", [])):
            rows.append(f'<tr><td>{esc(name)}</td><td class="num">{esc(fmt_number(value))}</td></tr>')
    elif ctype == "histogram":
        values = []
        for v in chart.get("values", []):
            try:
                number = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number):
                values.append(number)
        if not values:
            return ""
        bins = max(3, min(20, int(chart.get("bins") or 10)))
        vmin, vmax = min(values), max(values)
        if vmax <= vmin:
            vmax = vmin + 1.0
        width = (vmax - vmin) / bins
        counts = [0] * bins
        for v in values:
            counts[min(bins - 1, int((v - vmin) / width))] += 1
        head = '<tr><th>分箱区间</th><th class="num">频数</th></tr>'
        for i, count in enumerate(counts):
            rows.append(f'<tr><td>{esc(fmt_number(vmin + i * width))} ~ {esc(fmt_number(vmin + (i + 1) * width))}</td><td class="num">{count}</td></tr>')
    else:
        return ""
    return f'<details class="data-table"><summary>查看图表数据表</summary><div class="table-wrap"><table><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table></div></details>'


# ----------------------------------------------------------------------------
# 自动规格（无 spec 时的初稿）
# ----------------------------------------------------------------------------

def _primary_sheet(analysis: dict) -> dict | None:
    profile = analysis.get("profile", []) or []
    for role in ("data", "text_only"):
        for item in profile:
            if item.get("role") == role:
                return item
    return profile[0] if profile else None


def _fmt_kpi_value(header: str, value) -> str:
    if value is None:
        return "—"
    if re.search(r"(率|占比|比例|rate|ratio|pct|percent)$", header, re.IGNORECASE) or (isinstance(value, (int, float)) and abs(value) <= 1 and re.search(r"(率|占比|比例)", header)):
        return fmt_percent(value, 2)
    return fmt_compact(value)


def derive_auto(analysis: dict) -> dict:
    """基于 analysis.json 产出中性的自动初稿：KPI、趋势/条形图、事实型发现、下一步。"""
    sheet_info = _primary_sheet(analysis) or {}
    sheet = sheet_info.get("sheet", "")
    rs = (analysis.get("raw_stats") or {}).get(sheet, {}) or {}
    agg = (analysis.get("aggregates") or {}).get(sheet, {}) or {}
    rows = sheet_info.get("rows", 0)
    measures = [h for h, v in rs.items() if v.get("kind") == "number"]
    dates = [h for h, v in rs.items() if v.get("kind") == "date"]
    dimensions = agg.get("dimensions", {}) or {}
    name_clean = Path(str(analysis.get("file_name") or analysis.get("file") or "数据")).stem

    primary = next((m for m in measures if re.search(r"销售额|收入|营收|金额|gmv|amount|sales|revenue|总值|总量|消费", m, re.IGNORECASE)), measures[0] if measures else None)
    secondary = next((m for m in measures if m != primary and not re.search(r"(率|占比|比例|rate|ratio)", m, re.IGNORECASE)), None)
    dim_rank = sorted(dimensions, key=lambda d: (0 if 3 <= int(dimensions[d].get("cardinality", 0)) <= 10 else 1, int(dimensions[d].get("cardinality", 0)))) if dimensions else []
    primary_dim = dim_rank[0] if dim_rank else None

    kpis = []
    kpis.append({"label": "数据记录", "value": f"{rows:,}", "note": f"{sheet} · 已剔除 {len(sheet_info.get('summary_rows_excluded', []))} 行汇总行"})
    if primary and primary in rs:
        stats = rs[primary]
        is_rate = bool(re.search(r"(率|占比|比例|均价|平均|单价|rate|ratio|avg|mean|price)", primary, re.IGNORECASE))
        if is_rate:
            kpis.append({"label": f"{primary}（均值）", "value": _fmt_kpi_value(primary, stats.get("mean")), "note": f"中位数 {fmt_number(stats.get('median'))} · 非空 n={stats.get('count')}"})
        else:
            kpis.append({"label": f"{primary}合计", "value": fmt_compact(stats.get("sum")), "note": f"均值 {fmt_compact(stats.get('mean'))} · 中位数 {fmt_compact(stats.get('median'))} · n={stats.get('count')}"})
    if dates and rs.get(dates[0], {}).get("min_date"):
        dstat = rs[dates[0]]
        kpis.append({"label": "时间范围", "value": f"{dstat['min_date']} ~ {dstat['max_date']}", "small": True, "note": f"{dates[0]} · 跨 {dstat.get('span_days')} 天 · {dstat.get('nunique')} 个日期"})
    if primary_dim and primary and primary_dim in dimensions:
        entry = dimensions[primary_dim]
        if primary in entry.get("measures", {}):
            groups = entry["measures"][primary]["groups"]
            metric = entry["measures"][primary]["metric"]
            if groups:
                total = sum(g["value"] for g in groups if _finite(g.get("value")))
                top = groups[0]
                if metric == "sum" and total:
                    note = f"{primary} {fmt_compact(top['value'])}，占 {fmt_percent(top['value'] / total)}（{len(groups)} 组）"
                else:
                    note = f"{primary}均值 {fmt_compact(top['value'])} · n={top.get('n')}（{len(groups)} 组）"
                kpis.append({"label": f"Top {primary_dim}", "value": str(top["name"]), "small": True, "note": note})
    if secondary and secondary in rs:
        kpis.append({"label": f"{secondary}合计", "value": fmt_compact(rs[secondary].get("sum")), "note": f"均值 {fmt_compact(rs[secondary].get('mean'))} · n={rs[secondary].get('count')}"})
    traps = analysis.get("data_traps", []) or []
    if traps:
        kpis.append({"label": "数据质量提示", "value": f"{len(traps)} 条", "note": "、".join(dict.fromkeys(TYPE_LABELS.get(t.get("type"), t.get("type", "")) for t in traps))[:60]})
    if len(kpis) < 3:
        kpis.append({"label": "字段数", "value": str(sheet_info.get("cols", 0)), "note": f"共 {len(analysis.get('sheets_analyzed', []))} 个 sheet"})
        kpis.append({"label": "自动发现", "value": f"{len(analysis.get('findings', []))} 条", "note": "纯事实摘录；原因与建议需分析者补充"})
    kpis = kpis[:6]

    charts = []
    ts_list = agg.get("time_series", []) or []
    ts = next((t for t in ts_list if t.get("measure") == primary), ts_list[0] if ts_list else None)
    if ts and ts.get("periods"):
        gran = {"day": "日", "week": "周", "month": "月"}.get(ts.get("granularity"), "期")
        metric_label = "求和" if ts.get("aggregation") == "sum" else "均值"
        periods = ts["periods"]
        charts.append({
            "id": "trend", "type": "line",
            "title": f"{ts['measure']} · {gran}度趋势",
            "subtitle": f"按{gran}聚合（{metric_label}）· 口径：{sheet} 全部有效记录（剔除汇总行）· 期间 {periods[0]['period']} ~ {periods[-1]['period']} · 共 {len(periods)} 期",
            "x": [p["period"] for p in periods],
            "series": [{"name": ts["measure"], "values": [p["value"] for p in periods]}],
            "x_label": f"{gran}度",
        })
    bar_added = 0
    if primary_dim and primary and primary_dim in dimensions and primary in dimensions[primary_dim].get("measures", {}):
        measure_data = dimensions[primary_dim]["measures"][primary]
        groups = [g for g in measure_data["groups"] if _finite(g.get("value"))][:12]
        if groups:
            metric_label = "求和" if measure_data["metric"] == "sum" else "均值"
            truncated = len(measure_data["groups"]) > len(groups)
            charts.append({
                "id": "category", "type": "bar",
                "title": f"{primary} · 按{primary_dim}分布",
                "subtitle": f"按「{primary}」{metric_label}，从高到低排序 · 口径：{sheet} 全部有效记录" + (f" · 仅展示前 {len(groups)} 组" if truncated else ""),
                "categories": [str(g["name"]) for g in groups],
                "values": [g["value"] for g in groups],
                "category_label": primary_dim,
            })
            bar_added += 1
    if bar_added == 0 and not ts:
        # 纯文本/分类表：用记录数构成图
        for dim in (dim_rank[:1] or list(dimensions)[:1]):
            counts = dimensions[dim].get("counts", [])[:12]
            if counts:
                charts.append({
                    "id": "category", "type": "bar",
                    "title": f"{dim} · 记录数构成",
                    "subtitle": f"按记录数计数 · 口径：{sheet} 全部有效记录 · 共 {sum(c['count'] for c in dimensions[dim].get('counts', []))} 行",
                    "categories": [str(c["name"]) for c in counts],
                    "values": [c["count"] for c in counts],
                    "category_label": dim,
                })
                break
    if bar_added >= 1 and len(dim_rank) >= 2 and primary:
        second_dim = dim_rank[1]
        entry = dimensions.get(second_dim, {})
        if primary in entry.get("measures", {}) and int(entry.get("cardinality", 0)) <= 12:
            groups = [g for g in entry["measures"][primary]["groups"] if _finite(g.get("value"))][:12]
            if groups and len(charts) < 3:
                metric_label = "求和" if entry["measures"][primary]["metric"] == "sum" else "均值"
                charts.append({
                    "id": "category-2", "type": "bar",
                    "title": f"{primary} · 按{second_dim}分布",
                    "subtitle": f"按「{primary}」{metric_label}，从高到低排序 · 口径：{sheet} 全部有效记录",
                    "categories": [str(g["name"]) for g in groups],
                    "values": [g["value"] for g in groups],
                    "category_label": second_dim,
                })
    for idx, chart in enumerate(charts, 1):
        chart["id"] = f"chart-{idx}"

    findings = analysis.get("findings", []) or []
    insights = []
    used_types = set()
    for ftype in TYPE_ORDER:
        for item in findings:
            if item.get("type") == ftype and ftype not in used_types:
                used_types.add(ftype)
                insights.append({
                    "title": TYPE_LABELS.get(ftype, ftype),
                    "fact": item.get("text", ""),
                    "level": "事实",
                    "evidence": f"{item.get('sheet', '')} · {', '.join(item.get('columns', []) or [])}",
                })
                break
        if len(insights) >= 5:
            break

    next_steps = []
    seen_trap_types = set()
    for trap in traps:
        ttype = trap.get("type")
        if ttype in seen_trap_types:
            continue
        seen_trap_types.add(ttype)
        action = TRAP_ACTIONS.get(ttype)
        if action:
            next_steps.append(action)
    next_steps.append("用源表合计/分组小计独立复核本报告的关键 KPI（spot check），并在正式交付前由分析者补充业务原因、行动建议与验证方式后重新生成报告。")

    if primary and primary in rs and rs[primary].get("sum") is not None:
        summary = f"{name_clean}共 {rows:,} 条记录；{primary}合计 {fmt_compact(rs[primary]['sum'])}" + (f"，{primary_dim}第一为「{kpis[3]['value']}」" if len(kpis) > 3 and kpis[3].get("label", "").startswith("Top ") else "") + f"，自动发现 {len(findings)} 条数据事实。"
    else:
        summary = f"{name_clean}共 {rows:,} 条记录、{sheet_info.get('cols', 0)} 个字段；自动发现 {len(findings)} 条数据事实与 {len(traps)} 条质量提示。"
    return {
        "title": f"{name_clean} · 数据分析报告",
        "subtitle": f"数据源：{analysis.get('file_name', name_clean)} · 分析范围：{', '.join(analysis.get('sheets_analyzed', [])) or '—'} · 采样：{analysis.get('sampling', {}).get('mode', 'full')}",
        "summary": summary,
        "kpis": kpis,
        "charts": charts,
        "insights": insights,
        "auto_insights": True,
        "next_steps": next_steps,
    }


# ----------------------------------------------------------------------------
# 报告构建
# ----------------------------------------------------------------------------

def _render_kpis(kpis: list[dict]) -> str:
    out = []
    for item in kpis:
        label = esc(item.get("label", ""))
        value = esc(item.get("value", "—"))
        small = " small" if item.get("small") or len(str(item.get("value", ""))) > 12 else ""
        note = esc(item.get("note", ""))
        delta = item.get("delta")
        delta_html = ""
        if delta:
            text = str(delta)
            direction = "up" if text.startswith("+") or "增" in text or "升" in text else ("down" if text.startswith("-") or "降" in text else "flat")
            delta_html = f'<span class="delta {direction}">{esc(text)}</span>'
        label_delta = item.get("delta_label")
        note_full = note + (f" · {esc(label_delta)}" if label_delta else "")
        out.append(f'<div class="card kpi"><div class="label">{label}</div><div class="value{small}">{value}{delta_html}</div><div class="note">{note_full}</div></div>')
    return "".join(out)


def _render_insights(insights: list[dict], auto: bool) -> str:
    out = []
    if auto:
        out.append('<p class="auto-note">自动初稿：以下仅为数据事实摘录，不包含原因判断与行动建议。正式交付请提供 report_spec.json 的 insights（每条含 fact / cause / action），禁止把相关性当因果。</p>')
    for idx, item in enumerate(insights, 1):
        title = esc(item.get("title") or f"洞察 {idx}")
        level = item.get("level")
        level_html = f'<span class="tag">{esc(level)}</span>' if level else ""
        parts = [f'<article class="card insight"><div class="insight-head"><span class="idx">{idx:02d}</span><h3>{title}</h3>{level_html}</div><dl>']
        fact = item.get("fact")
        cause = item.get("cause")
        action = item.get("action")
        if fact:
            parts.append(f'<dt>数字事实</dt><dd>{esc(fact)}</dd>')
        if cause:
            parts.append(f'<dt>原因/解释</dt><dd>{esc(cause)}</dd>')
        if action:
            parts.append(f'<dt>该做什么</dt><dd class="action">{esc(action)}</dd>')
        if not fact and not cause and not action:
            parts.append(f'<dt>内容</dt><dd>{esc(item.get("text", ""))}</dd>')
        evidence = item.get("evidence")
        if evidence:
            parts.append(f'<dt>证据</dt><dd class="muted">{esc(evidence)}</dd>')
        parts.append("</dl></article>")
        out.append("".join(parts))
    if not out:
        out.append('<p class="muted">暂无洞察条目。</p>')
    return "".join(out)


def _render_stats_table(analysis: dict) -> str:
    rows = []
    for sheet_info in analysis.get("profile", []) or []:
        sheet = sheet_info.get("sheet", "")
        rs = (analysis.get("raw_stats") or {}).get(sheet, {}) or {}
        for header, stat in rs.items():
            kind = stat.get("kind")
            if kind == "number":
                value_text = f"合计 {fmt_number(stat.get('sum'))} · 均值 {fmt_number(stat.get('mean'))} · 中位数 {fmt_number(stat.get('median'))}"
            elif kind == "date":
                value_text = f"{stat.get('min_date', '—')} ~ {stat.get('max_date', '—')}（{stat.get('nunique', 0)} 个日期）"
            elif kind == "text":
                top = (stat.get("top_values") or [{}])[0]
                value_text = f"{stat.get('nunique', 0)} 个取值" + (f"；最高频「{top.get('value')}」{top.get('count')} 次" if top.get("value") is not None else "")
            else:
                value_text = "—"
            rows.append(
                f"<tr><td>{esc(sheet)}</td><td>{esc(header)}</td><td>{esc({'number': '数值', 'date': '日期', 'text': '文本', 'empty': '空'}.get(kind, kind))}</td>"
                f'<td class="num">{stat.get("count", 0)}</td><td class="num">{fmt_percent(stat.get("null_rate", 0))}</td><td>{esc(value_text)}</td></tr>'
            )
    if not rows:
        return '<p class="muted">无统计结果。</p>'
    return (
        '<table><thead><tr><th>Sheet</th><th>字段</th><th>类型</th><th class="num">非空数</th><th class="num">缺失率</th><th>汇总事实（与 raw_stats 一致，可回查）</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )


def _render_notes(analysis: dict, extra_notes: list[str], source_sha: str | None) -> str:
    parts = []
    sampling = analysis.get("sampling", {}) or {}
    meta = [
        f"数据源文件：{esc(analysis.get('file_name', '—'))}（格式 {esc(analysis.get('format', '—'))}，{analysis.get('file_size_bytes', 0) / 1024:.1f} KB）" + (f"；SHA-256：<code>{esc(source_sha)}</code>" if source_sha else ""),
        f"分析范围：{esc(', '.join(analysis.get('sheets_analyzed', []) or []))}；采样模式 {esc(str(sampling.get('mode', 'full')))}；分析 {sampling.get('rows_analyzed', 0)} 行 / 总数据行 {sampling.get('rows_total', 0)} 行",
        "口径：汇总行（合计/总计/小计/Total）已从明细聚合中剔除，仅留作回验；比率类字段按小数解析（15% → 0.15）；千分位/货币符号/万/亿已换算；日期字符串与 Excel 序列号已换算为日期。",
        "图表为纯内联 SVG：柱状图零基线；折线图纵轴按数据范围留白（缺测点断开不连线）；数值可在图表数据表中逐项复核。",
    ]
    parts.append("<ul>" + "".join(f"<li>{m}</li>" for m in meta) + "</ul>")
    if extra_notes:
        parts.append('<ul class="muted">' + "".join(f"<li>{esc(n)}</li>" for n in extra_notes) + "</ul>")
    traps = analysis.get("data_traps", []) or []
    if traps:
        parts.append('<h3 style="font-size:13px;margin:14px 0 6px;">数据陷阱与处理提示</h3><ul>')
        for trap in traps:
            severity = str(trap.get("severity", "medium"))
            label = {"high": "高", "medium": "中", "low": "低"}.get(severity, severity)
            sheet = f"[{trap['sheet']}] " if trap.get("sheet") else ""
            code = f' <code>{esc(trap.get("suggested_read_code"))}</code>' if trap.get("suggested_read_code") else ""
            parts.append(f'<li><span class="trap {esc(severity)}">{esc(label)}</span>{esc(sheet)}{esc(trap.get("message", ""))}{code}</li>')
        parts.append("</ul>")
    else:
        parts.append('<p class="muted">未发现明显数据陷阱；仍建议核对源表合计与口径。</p>')
    return "".join(parts)


def _render_next_steps(steps: list[str]) -> str:
    if not steps:
        return '<p class="muted">暂无建议。</p>'
    return "<ol>" + "".join(f"<li>{esc(s)}</li>" for s in steps) + "</ol>"


def build_report(analysis: dict, spec: dict | None = None, title: str | None = None, subtitle: str | None = None) -> tuple[str, list[str]]:
    if not isinstance(analysis, dict) or not analysis.get("ok"):
        raise ValueError("analysis JSON 无效或 ok!=true；请先成功运行 xlsx_analyze.py")
    spec = spec or {}
    auto = derive_auto(analysis)
    warnings: list[str] = []

    def pick(key, default=None):
        return spec[key] if key in spec and spec[key] is not None else default

    final_title = title or pick("title") or auto["title"]
    final_subtitle = subtitle or pick("subtitle") or auto["subtitle"]
    summary = pick("summary") or auto["summary"]
    kpis = pick("kpis") or auto["kpis"]
    charts = pick("charts") if isinstance(spec.get("charts"), list) else auto["charts"]
    insights = pick("insights") or auto["insights"]
    auto_insights = not bool(spec.get("insights"))
    next_steps = pick("next_steps") or auto["next_steps"]
    extra_notes = pick("notes") or []
    if not isinstance(extra_notes, list):
        extra_notes = [str(extra_notes)]
    if spec.get("insights"):
        for idx, item in enumerate(insights, 1):
            if isinstance(item, dict):
                if not str(item.get("fact", "")).strip():
                    warnings.append(f"insight[{idx}] 缺少 fact（数字事实）")
                elif not str(item.get("cause", "")).strip():
                    warnings.append(f"insight[{idx}] 缺少 cause（原因/解释）；无证据时请写明“待验证”")
                if not str(item.get("action", "")).strip():
                    warnings.append(f"insight[{idx}] 缺少 action（该做什么）")
    if len(str(summary)) > 80:
        warnings.append("summary 超过 80 字，建议压缩为一句话结论")

    # 图表渲染与绑定
    chart_payload = []
    chart_html = []
    for idx, chart in enumerate(charts, 1):
        if not isinstance(chart, dict):
            warnings.append(f"charts[{idx}] 不是对象，已跳过")
            continue
        chart_id = f"chart-{idx}"
        chart = dict(chart)
        chart["id"] = chart_id
        svg = render_chart(chart, chart_id)
        if svg is None:
            warnings.append(f"charts[{idx}]（{chart.get('type', '?')}）没有可绘制数据，已跳过")
            continue
        chart_payload.append(chart)
        title_text = esc(chart.get("title", f"图表 {idx}"))
        subtitle_text = esc(chart.get("subtitle", ""))
        chart_html.append(
            f'<figure class="chart-card" data-chart-id="{esc(chart_id)}">'
            f'<figcaption><h3>{title_text}</h3><p>{subtitle_text}</p></figcaption>'
            f'{svg}{chart_data_table(chart)}</figure>'
        )
    if not chart_html:
        chart_html.append('<div class="card muted">当前数据未生成图表（无数值/日期/可用维度）；请查看关键数字表与数据说明。</div>')
        warnings.append("报告未包含任何图表：当前数据缺少可绘制的数值列或维度")

    source_sha = None
    source_path = Path(str(analysis.get("file") or ""))
    try:
        if source_path.is_file():
            source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    except OSError:
        source_sha = None

    generated_at = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    report_id = hashlib.sha256((str(analysis.get("file", "")) + "|" + str(analysis.get("generated_by", "")) + "|" + json.dumps(chart_payload, ensure_ascii=False, sort_keys=True)).encode("utf-8")).hexdigest()[:10]
    data_payload = _sanitize({
        "meta": {
            "title": final_title, "subtitle": final_subtitle, "generated_at": generated_at,
            "generator": GENERATOR, "report_id": report_id,
            "source_file": analysis.get("file"), "source_file_name": analysis.get("file_name"),
            "source_format": analysis.get("format"), "source_sha256": source_sha,
            "sheets_analyzed": analysis.get("sheets_analyzed"), "sampling": analysis.get("sampling"),
        },
        "summary": summary,
        "kpis": kpis,
        "charts": chart_payload,
        "insights": insights,
        "next_steps": next_steps,
        "notes": extra_notes,
        "raw_stats": analysis.get("raw_stats"),
        "aggregates": analysis.get("aggregates"),
        "findings": analysis.get("findings"),
        "data_traps": analysis.get("data_traps"),
        "profile": analysis.get("profile"),
        "auto_generated": auto_insights,
    })
    data_json = json.dumps(data_payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data_json = data_json.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")

    replacements = {
        "__GENERATOR__": GENERATOR,
        "__META_DESC__": esc(shorten(str(summary), 120)),
        "__TITLE__": esc(final_title),
        "__SUBTITLE__": esc(final_subtitle),
        "__CSS__": CSS,
        "__SOURCE_NAME__": esc(analysis.get("file_name", "—")),
        "__GENERATED_AT__": esc(generated_at),
        "__REPORT_ID__": esc(report_id),
        "__SUMMARY__": esc(summary),
        "__KPI_CARDS__": _render_kpis(kpis),
        "__CHARTS__": "".join(chart_html),
        "__INSIGHTS__": _render_insights(insights, auto_insights),
        "__STATS_TABLE__": _render_stats_table(analysis),
        "__NEXT_STEPS__": _render_next_steps(next_steps),
        "__NOTES__": _render_notes(analysis, extra_notes, source_sha),
        "__DATA_JSON__": data_json,
    }
    html = ACTION_TEMPLATE
    for key, value in replacements.items():
        html = html.replace(key, value)
    return html, warnings


# ----------------------------------------------------------------------------
# 校验
# ----------------------------------------------------------------------------

PLACEHOLDER_RES = [
    (re.compile(r"__[A-Z][A-Z0-9_]{2,}__"), "未替换的模板占位符"),
    (re.compile(r"\$\{[^}]{1,80}\}"), "疑似未渲染的模板表达式"),
    (re.compile(r"\{\{[^{}]{0,80}\}\}"), "疑似未渲染的双花括号占位符"),
]
BARE_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(NaN|Infinity|-Infinity|undefined)(?![A-Za-z0-9_])")


_OPEN_TAG_RES = {
    "script": re.compile(r"<script(?=[\s/>])", re.I),
    "style": re.compile(r"<style(?=[\s/>])", re.I),
    "svg": re.compile(r"<svg(?=[\s/>])", re.I),
}
_CLOSE_TAG_RES = {
    "script": re.compile(r"</script(?=[\s/>])", re.I),
    "style": re.compile(r"</style(?=[\s/>])", re.I),
    "svg": re.compile(r"</svg(?=[\s/>])", re.I),
}
_EMBEDDED_DATA_TYPE_RE = re.compile(r'(?<![\w-])type\s*=\s*["\']application/json["\']', re.I)
_EMBEDDED_DATA_ID_RE = re.compile(r'(?<![\w-])id\s*=\s*["\']report-data["\']', re.I)


def _iter_open_tags(html: str, tag: str):
    """线性扫描开始标签，产出 (tag_start, tag_text)；缺 > 或畸形标签不会反复回扫。

    标签名后只接受空白、/ 或 > 作为分隔符，避免把 <script-x> 之类误当开始标签。
    """
    pattern = _OPEN_TAG_RES[tag]
    pos = 0
    while True:
        match = pattern.search(html, pos)
        if not match:
            return
        gt = html.find(">", match.end())
        if gt < 0:
            return
        yield match.start(), html[match.start():gt + 1]
        pos = gt + 1


def _find_matching_close(html: str, tag: str, start: int):
    """从 start 起找最早的合法结束标签，返回 (标签起点, > 下标) 或 None。

    结束标签名后只接受空白、/ 或 >（允许 </script >、标签名后带空白等变体）；
    </script->、</script:...> 不算结束标签。用非回溯的前缀定位 + str.find(">")，
    对大量畸形前缀或始终缺少 > 的输入保持线性扫描。
    """
    match = _CLOSE_TAG_RES[tag].search(html, start)
    if not match:
        return None
    gt = html.find(">", match.end())
    if gt < 0:
        return None
    return match.start(), gt


def _strip_tag_blocks(html: str, tag: str) -> str:
    """去掉一类原始文本块（script/style/svg）；单遍扫描，不依赖跨块回溯正则。"""
    open_pattern = _OPEN_TAG_RES[tag]
    pieces = []
    pos = 0
    while True:
        open_match = open_pattern.search(html, pos)
        if not open_match:
            break
        open_gt = html.find(">", open_match.end())
        if open_gt < 0:
            break
        close = _find_matching_close(html, tag, open_gt + 1)
        if close is None:
            break
        close_start, close_gt = close
        pieces.append(html[pos:open_match.start()])
        pieces.append(" ")
        pos = close_gt + 1
    pieces.append(html[pos:])
    return "".join(pieces)


def _strip_for_text(html: str) -> str:
    """可见文本：去掉 script/style/svg 及标签。"""
    text = html
    for tag in ("script", "style", "svg"):
        text = _strip_tag_blocks(text, tag)
    text = re.sub(r"<[^>]+>", " ", text)
    return html_lib.unescape(text)


def _parse_embedded_data(html: str):
    raw = None
    for tag_start, tag_text in _iter_open_tags(html, "script"):
        if not (_EMBEDDED_DATA_TYPE_RE.search(tag_text) and _EMBEDDED_DATA_ID_RE.search(tag_text)):
            continue
        open_gt = tag_start + len(tag_text) - 1
        close = _find_matching_close(html, "script", open_gt + 1)
        if close is None:
            continue
        close_start, _close_gt = close
        raw = html[open_gt + 1:close_start].strip()
        break
    if raw is None:
        return None, "缺少内联数据块 <script type=\"application/json\" id=\"report-data\">"
    if re.search(r"(?<![A-Za-z0-9_])(NaN|Infinity|-Infinity)(?![A-Za-z0-9_])", raw):
        return None, "内联 JSON 含裸 NaN/Infinity（JSON.parse 会失败）"
    try:
        return json.loads(raw), None
    except json.JSONDecodeError as exc:
        return None, f"内联 JSON 无法解析: {exc}"


def _finite_tree(value, path=""):
    problems = []
    if isinstance(value, float):
        if not math.isfinite(value):
            problems.append(f"{path or 'root'} 非有限数")
    elif isinstance(value, dict):
        for key, item in value.items():
            problems.extend(_finite_tree(item, f"{path}.{key}" if path else str(key)))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            problems.extend(_finite_tree(item, f"{path}[{idx}]"))
    return problems


def validate_html(html: str, file_path: str | None = None, strict: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, str] = {}

    # 1) HTML 基础
    basics = []
    lower = html.lower()
    if not lower.lstrip().startswith("<!doctype html>"):
        basics.append("缺少 <!DOCTYPE html>")
    if "</html>" not in lower:
        basics.append("缺少 </html> 结束标签")
    if not re.search(r'<meta[^>]+charset\s*=\s*["\']?utf-8', lower):
        basics.append("未声明 UTF-8 charset")
    if not re.search(r'<title[^>]*>\s*[^<\s][^<]*</title>', html, flags=re.I):
        basics.append("缺少非空 <title>")
    if not re.search(r"<main\b", lower):
        basics.append("缺少 <main> 主体")
    checks["html"] = "fail" if basics else "pass"
    errors.extend(f"[html] {item}" for item in basics)

    # 2) 离线自包含
    external = []
    for tag in ("script", "link", "img", "iframe", "source", "video", "audio", "embed", "object"):
        for match in re.finditer(rf'<{tag}\b[^>]*>', html, flags=re.I):
            tag_text = match.group(0)
            ref = re.search(r'(?:src|href|data)\s*=\s*["\']\s*((?:https?:)?//[^"\']+)', tag_text, flags=re.I)
            if ref:
                external.append(f"<{tag}> 引用外部资源 {ref.group(1)[:90]}")
    if re.search(r'url\(\s*["\']?\s*(?:https?:)?//', html, flags=re.I):
        external.append("CSS url() 引用外部资源")
    if re.search(r'@import\s+(?:url\()?["\']?\s*(?:https?:)?//', html, flags=re.I):
        external.append("CSS @import 引用外部样式")
    for match in re.finditer(r'<a\b[^>]*href\s*=\s*["\']\s*((?:https?:)?//[^"\']+)', html, flags=re.I):
        warnings.append(f"存在外链 <a href>（离线时不可点击）: {match.group(1)[:90]}")
    checks["self_contained"] = "fail" if external else "pass"
    errors.extend(f"[self_contained] {item}" for item in external)

    # 3) 内联数据
    data, data_error = _parse_embedded_data(html)
    if data_error:
        checks["inline_data"] = "fail"
        errors.append(f"[inline_data] {data_error}")
    elif not isinstance(data, dict):
        checks["inline_data"] = "fail"
        errors.append("[inline_data] 内联数据顶层必须是 JSON 对象")
        data = None
    else:
        problems = _finite_tree(data)
        if problems:
            checks["inline_data"] = "fail"
            errors.extend(f"[inline_data] {item}" for item in problems[:5])
        else:
            checks["inline_data"] = "pass"

    # 4) 占位符与模板残留
    visible = _strip_for_text(html)
    placeholder_errors = []
    for pattern, label in PLACEHOLDER_RES:
        for match in pattern.finditer(html):
            token = match.group(0)[:40]
            if token.startswith("__") and token in {"__GENERATOR__"}:
                continue
            placeholder_errors.append(f"{label}: {token}")
    for match in re.finditer(r"\{[A-Za-z_][A-Za-z0-9_.]*(?::[^{}]{0,20})?\}", visible):
        placeholder_errors.append(f"可见文本疑似未渲染占位符: {match.group(0)[:40]}")
    if re.search(r"\bNone\b", visible):
        placeholder_errors.append("可见文本出现 None（应为 — 或空）")
    for match in BARE_NUMBER_RE.finditer(visible):
        placeholder_errors.append(f"可见文本出现 {match.group(1)}")
    placeholder_errors = list(dict.fromkeys(placeholder_errors))
    checks["placeholders"] = "fail" if placeholder_errors else "pass"
    errors.extend(f"[placeholders] {item}" for item in placeholder_errors[:8])

    # 5) SVG 结构
    svg_errors = []
    svg_ids = []
    svgs = re.findall(r"<svg\b[^>]*>.*?</svg>", html, flags=re.S | re.I)
    if not svgs:
        warnings.append("页面未包含任何内联 SVG 图表")
    for idx, svg in enumerate(svgs, 1):
        try:
            root = ET.fromstring(svg)
        except ET.ParseError as exc:
            svg_errors.append(f"第 {idx} 个 SVG 不是合法 XML: {exc}")
            continue
        attrs = root.attrib
        chart_attr = attrs.get("data-chart")
        if not chart_attr:
            svg_errors.append(f"第 {idx} 个 SVG 缺少 data-chart 绑定属性")
        else:
            svg_ids.append(chart_attr)
        if attrs.get("role") != "img":
            svg_errors.append(f"SVG {chart_attr or idx} 缺少 role=\"img\"")
        viewbox = attrs.get("viewBox", "")
        values = re.split(r"[\s,]+", viewbox.strip()) if viewbox else []
        if len(values) != 4 or not all(re.fullmatch(r"-?\d+(?:\.\d+)?", v) for v in values):
            svg_errors.append(f"SVG {chart_attr or idx} 的 viewBox 缺失或非法: {viewbox!r}")
        ns = "{http://www.w3.org/2000/svg}"
        title_nodes = root.findall(f"{ns}title")
        desc_nodes = root.findall(f"{ns}desc")
        if not title_nodes or not "".join(title_nodes[0].itertext()).strip():
            svg_errors.append(f"SVG {chart_attr or idx} 缺少可访问 <title>")
        if not desc_nodes or not "".join(desc_nodes[0].itertext()).strip():
            svg_errors.append(f"SVG {chart_attr or idx} 缺少可访问 <desc>")
        drawable = 0
        for node in root.iter():
            local = node.tag.rsplit("}", 1)[-1]
            if local in ("path", "rect", "line", "circle", "polyline", "polygon", "ellipse"):
                # 统计时忽略整幅白色背景矩形之外仍需至少一个图元
                drawable += 1
            if local == "text":
                if not "".join(node.itertext()).strip():
                    svg_errors.append(f"SVG {chart_attr or idx} 含空文本节点")
                for attr in ("x", "y"):
                    raw = node.attrib.get(attr, "")
                    if raw and not re.fullmatch(r"-?\d+(?:\.\d+)?", raw):
                        svg_errors.append(f"SVG {chart_attr or idx} 文本坐标非法: {attr}={raw!r}")
            for attr_name, attr_value in node.attrib.items():
                if re.search(r"(?i)(nan|infinity)", attr_value or "") and attr_name not in ("aria-label", "class", "data-chart"):
                    svg_errors.append(f"SVG {chart_attr or idx} 属性含非有限数: {attr_name}={attr_value[:30]!r}")
                if attr_name in ("x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "width", "height") and attr_value and not re.fullmatch(r"-?\d+(?:\.\d+)?", attr_value):
                    svg_errors.append(f"SVG {chart_attr or idx} 坐标属性非法: {attr_name}={attr_value[:30]!r}")
        if drawable < 2:
            svg_errors.append(f"SVG {chart_attr or idx} 没有可绘制图元（仅背景或为空）")
    checks["svg"] = "fail" if svg_errors else "pass"
    errors.extend(f"[svg] {item}" for item in svg_errors[:10])

    # 6) 图表绑定与数据
    chart_errors = []
    card_ids = re.findall(r'data-chart-id\s*=\s*["\']([^"\']+)["\']', html)
    payload_charts = []
    if isinstance(data, dict):
        payload_charts = data.get("charts", []) or []
    payload_ids = [str(c.get("id")) for c in payload_charts if isinstance(c, dict) and c.get("id")]
    if not payload_ids and data is not None:
        warnings.append("内联数据 charts 为空（报告可能仅含表格）")
    if sorted(svg_ids) != sorted(card_ids):
        chart_errors.append(f"图表卡片与 SVG 绑定不一致: cards={card_ids}, svgs={svg_ids}")
    if payload_ids and sorted(payload_ids) != sorted(svg_ids):
        chart_errors.append(f"内联数据 charts 与 SVG 绑定不一致: data={payload_ids}, svgs={svg_ids}")
    if len(set(card_ids)) != len(card_ids):
        chart_errors.append(f"图表卡片 data-chart-id 重复: {card_ids}")
    for chart in payload_charts:
        if not isinstance(chart, dict):
            chart_errors.append("charts[] 存在非对象项")
            continue
        cid = chart.get("id", "?")
        ctype = str(chart.get("type", "")).lower()
        if ctype == "line":
            x = chart.get("x") or []
            series = chart.get("series") or []
            if not x:
                chart_errors.append(f"{cid}: line 图 x 为空")
            if not series:
                chart_errors.append(f"{cid}: line 图 series 为空")
            for s in series:
                values = s.get("values") if isinstance(s, dict) else None
                if not isinstance(values, list) or not values:
                    chart_errors.append(f"{cid}: series {s.get('name') if isinstance(s, dict) else '?'} 的 data 为空")
                    continue
                if x and len(values) != len(x):
                    chart_errors.append(f"{cid}: series 长度 {len(values)} 与 x 长度 {len(x)} 不一致")
                if not any(v is not None for v in values):
                    chart_errors.append(f"{cid}: series 全部为空值")
                for v in values:
                    if v is not None and not _finite(v):
                        chart_errors.append(f"{cid}: series 含非有限数值 {v!r}")
        elif ctype == "bar":
            cats, vals = chart.get("categories") or [], chart.get("values") or []
            if not cats or not vals:
                chart_errors.append(f"{cid}: bar 图 categories/values 为空")
            elif len(cats) != len(vals):
                chart_errors.append(f"{cid}: bar 图 categories({len(cats)}) 与 values({len(vals)}) 长度不一致")
            if not any(v is not None for v in vals):
                chart_errors.append(f"{cid}: bar 图数值全为空")
            for v in vals:
                if v is not None and not _finite(v):
                    chart_errors.append(f"{cid}: bar 图含非有限数值 {v!r}")
        elif ctype == "histogram":
            vals = chart.get("values") or []
            if not vals:
                chart_errors.append(f"{cid}: histogram values 为空")
            elif sum(1 for v in vals if _finite(v)) < 2:
                chart_errors.append(f"{cid}: histogram 有效数值少于 2 个")
        else:
            chart_errors.append(f"{cid}: 未知图表类型 {ctype!r}")
    checks["chart_binding"] = "fail" if chart_errors else "pass"
    errors.extend(f"[chart_binding] {item}" for item in chart_errors[:10])

    # 7) DOM id 唯一
    ids = re.findall(r'\bid\s*=\s*["\']([^"\']+)["\']', html)
    dup_ids = sorted({item for item in ids if ids.count(item) > 1})
    if dup_ids:
        errors.append(f"[dom_ids] 存在重复 id: {dup_ids[:6]}")
    checks["dom_ids"] = "fail" if dup_ids else "pass"

    # 8) 结构完整性（必需区块）
    missing_sections = []
    for marker, label in (("class=\"card summary\"", "一句话结论"), ("class=\"kpis\"", "关键指标"), ("class=\"charts\"", "图表"), ("class=\"insights\"", "洞察"), ("class=\"card notes\"", "数据说明")):
        if marker not in html:
            missing_sections.append(f"缺少区块：{label}")
    if missing_sections:
        warnings.extend(f"[structure] {item}" for item in missing_sections)
    checks["structure"] = "warn" if missing_sections else "pass"

    if strict:
        errors.extend(warnings)
        warnings = []
    ok = not errors
    summary = f"{'校验通过' if ok else '校验失败'}（{len(checks)} 项检查，{len(errors)} 个错误，{len(warnings)} 个警告）"
    return {
        "ok": ok,
        "generated_by": GENERATOR,
        "file": file_path,
        "file_size_kb": round(len(html.encode("utf-8")) / 1024, 1),
        "validation": {"checks": checks, "errors": errors, "warnings": warnings},
        "errors": errors,
        "warnings": warnings,
        "human_summary": summary,
    }


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def _load_json(path: str, label: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"无法读取{label}: {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} 不是合法 JSON: {path}: {exc}") from exc


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--validate-html" in argv:
        parser = argparse.ArgumentParser(
            prog="html_report.py --validate-html",
            description="校验 HTML 报告的技术正确性（离线自包含/内联数据/SVG/图表绑定/占位符等），不涉及浏览器渲染。",
        )
        parser.add_argument("--validate-html", required=True, metavar="HTML", help="待校验的 HTML 报告路径")
        parser.add_argument("--strict", action="store_true", help="把 warnings 也视为失败")
        parser.add_argument("--json", action="store_true", help="输出完整 JSON（默认即 JSON）")
        parser.add_argument("--output", help="可选：把校验结果 JSON 写入文件")
        args = parser.parse_args(argv)
        try:
            html = Path(args.validate_html).read_text(encoding="utf-8")
        except OSError as exc:
            print(json.dumps({"ok": False, "error": f"无法读取 HTML: {exc}"}, ensure_ascii=False))
            return 2
        result = validate_html(html, str(Path(args.validate_html).resolve()), strict=args.strict)
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if result["ok"] else 1

    parser = argparse.ArgumentParser(
        prog="html_report.py",
        description="生成离线自包含 HTML 数据分析报告（内联 CSS/SVG/JSON，无外网依赖）；或 --validate-html 校验报告。",
        epilog="示例: python3 html_report.py build analysis.json --output report.html --spec report_spec.json --force；python3 html_report.py --validate-html report.html",
    )
    parser.add_argument("mode", nargs="?", default="build", choices=("build",), help="生成模式（默认 build）")
    parser.add_argument("analysis", help="xlsx_analyze.py 输出的 analysis.json")
    parser.add_argument("--output", "-o", required=True, help="输出 HTML 路径")
    parser.add_argument("--spec", help="可选 report_spec.json（title/summary/kpis/charts/insights/next_steps/notes）")
    parser.add_argument("--title", help="覆盖报告标题")
    parser.add_argument("--subtitle", help="覆盖副标题")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    parser.add_argument("--quiet", action="store_true", help="只输出简短状态 JSON")
    args = parser.parse_args(argv)
    try:
        analysis = _load_json(args.analysis, "分析结果 analysis.json")
        spec = _load_json(args.spec, "报告规格 report_spec.json") if args.spec else {}
        if not isinstance(spec, dict):
            raise ValueError("report_spec.json 顶层必须是对象")
        html, warnings = build_report(analysis, spec, args.title, args.subtitle)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    out = Path(args.output)
    if out.exists() and not args.force:
        print(json.dumps({"ok": False, "error": f"输出文件已存在: {out}；如需覆盖请加 --force"}, ensure_ascii=False, indent=2))
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    validation = validate_html(html, str(out.resolve()))
    result = {
        "ok": validation["ok"],
        "output": str(out.resolve()),
        "size_kb": validation["file_size_kb"],
        "warnings": warnings + validation["warnings"],
        "errors": validation["errors"],
        "checks": validation["validation"]["checks"],
        "human_summary": validation["human_summary"],
    }
    if args.quiet:
        print(json.dumps({"ok": result["ok"], "output": result["output"], "size_kb": result["size_kb"]}, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if validation["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""把 ratios.json + 分析叙述 + 图表 manifest (+ 可选估值 JSON) 渲染成 HTML / Markdown 报告。

用法:
  python3 render_report.py --ratios ratios.json --narrative narrative.json \
      [--charts charts/manifest.json] [--valuation valuation.json] \
      --out report.html [--md report.md]

说明:
  * 模板为技能 assets/report_template.html 与 assets/report_template.md，占位符统一 {{NAME}}。
  * 叙述文本一律 HTML 转义后按空行分段（防注入）；优势/风险支持字符串数组或 <li> 列表。
  * 叙述 JSON 必需键: PROFITABILITY_ANALYSIS, SOLVENCY_ANALYSIS, EFFICIENCY_ANALYSIS,
    CASHFLOW_ANALYSIS, ADVANTAGES(或 ADVANTAGES_LIST), RISKS(或 RISKS_LIST), OVERALL_ASSESSMENT。
    可选: INDUSTRY_POSITION_ANALYSIS, VALUATION_ANALYSIS。
  * 任何未替换的 {{占位符}} 都会导致失败（退出码 1），不交付半成品。
  * --valuation 接收 dcf_model.py 的输出；若未提供且叙述无 VALUATION_ANALYSIS，则明确写"未执行估值"。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2

# 统一 UTF-8 输出（Windows 控制台默认 GBK 时避免中文乱码/报错）
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SCRIPT_DIR.parent / "assets"
HTML_TEMPLATE = ASSETS_DIR / "report_template.html"
MD_TEMPLATE = ASSETS_DIR / "report_template.md"

REQUIRED_PARAS = ["PROFITABILITY_ANALYSIS", "SOLVENCY_ANALYSIS", "EFFICIENCY_ANALYSIS", "CASHFLOW_ANALYSIS", "OVERALL_ASSESSMENT"]
OPTIONAL_PARAS = ["INDUSTRY_POSITION_ANALYSIS", "VALUATION_ANALYSIS"]
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Z0-9_]+)\s*\}\}")

STATUS_LABEL = {"pass": "通过", "warn": "关注", "fail": "异常", "insufficient": "数据不足"}
STATUS_ICON = {"pass": "✓", "warn": "!", "fail": "✗", "insufficient": "?"}
LEVEL_LABEL = {"high": "高", "medium": "中", "info": "提示"}

RATIO_GROUPS = [
    ("盈利能力", [
        ("毛利率", "gross_margin", "change:gross_margin"),
        ("净利率", "net_margin", "change:net_margin"),
        ("扣非净利率", "deducted_net_margin", None),
        ("EBIT 利润率", "operating_margin", "change:operating_margin"),
        ("ROE（期末归母净资产口径）", "roe", "change:roe"),
        ("ROE（平均净资产口径）", "roe_average", None),
        ("ROA（期末总资产口径）", "roa", "change:roa"),
        ("ROA（平均总资产口径）", "roa_average", None),
        ("非经常性损益占归母净利润", "non_recurring_ratio", None),
    ]),
    ("偿债能力", [
        ("资产负债率", "debt_ratio", "change:debt_ratio"),
        ("流动比率", "current_ratio", "change:current_ratio"),
        ("速动比率", "quick_ratio", None),
        ("货币资金 / 流动负债", "cash_to_current_liabilities", None),
        ("利息保障倍数（EBIT / 利息费用）", "interest_coverage", None),
        ("有息负债 / 归母净资产", "debt_to_equity", None),
    ]),
    ("营运效率", [
        ("应收账款周转率", "ar_turnover", None),
        ("应收账款周转天数", "ar_days", None),
        ("存货周转率", "inventory_turnover", None),
        ("存货周转天数", "inventory_days", None),
        ("总资产周转率（平均余额口径）", "total_asset_turnover", None),
    ]),
    ("费用结构", [
        ("销售费用率", "selling_expense_ratio", None),
        ("管理费用率", "admin_expense_ratio", None),
        ("研发费用率", "rd_expense_ratio", None),
    ]),
    ("现金流质量", [
        ("净现比（经营现金流 / 归母净利润）", "ocf_to_net_profit", "change:ocf_to_net_profit"),
        ("经营现金流 / 营业收入", "ocf_to_revenue", None),
        ("应计利润 / 平均总资产", "accrual_ratio", None),
        ("资本开支 / 经营现金流", "capex_to_ocf", None),
        ("自由现金流（经营现金流 − 资本开支）", "fcf", None),
    ]),
]


class RenderError(ValueError):
    """渲染输入错误。"""


def _esc(s):
    return html.escape(str(s if s is not None else ""), quote=False)


def _esc_attr(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def load_json(path, label):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise RenderError(f"{label} 文件不存在: {path}")
    except json.JSONDecodeError as exc:
        raise RenderError(f"{label} JSON 解析失败: {exc}")


def _para_text(narr, key):
    v = narr.get(key)
    if v is None:
        return None
    if isinstance(v, list):
        v = "\n".join(str(x) for x in v)
    s = str(v).strip()
    return s or None


def _list_items(narr, *keys):
    v = None
    for k in keys:
        if k in narr and narr[k] is not None:
            v = narr[k]
            break
    if v is None:
        return None
    items = []
    if isinstance(v, list):
        items = [str(x).strip() for x in v]
    else:
        s = str(v)
        li = re.findall(r"<li[^>]*>(.*?)</li>", s, re.S | re.I)
        if li:
            items = [re.sub(r"<[^>]+>", "", x).strip() for x in li]
        else:
            items = [ln.strip().lstrip("-*• ").strip() for ln in s.splitlines()]
    return [x for x in items if x] or None


def validate_narrative(narr):
    errors = []
    if not isinstance(narr, dict):
        raise RenderError("narrative 文件必须是 JSON 对象")
    for k in REQUIRED_PARAS:
        if _para_text(narr, k) is None:
            errors.append(f"缺少叙述字段 {k}（段落文本，必填）")
    if _list_items(narr, "ADVANTAGES", "ADVANTAGES_LIST") is None:
        errors.append("缺少叙述字段 ADVANTAGES（字符串数组或 <li> 列表，必填）")
    if _list_items(narr, "RISKS", "RISKS_LIST") is None:
        errors.append("缺少叙述字段 RISKS（字符串数组或 <li> 列表，必填）")
    if errors:
        raise RenderError("叙述 JSON 不完整：\n  - " + "\n  - ".join(errors))


def _html_paragraphs(text):
    if text is None:
        return '<p class="muted">未提供。</p>'
    esc = _esc(text).strip()
    blocks = re.split(r"\n\s*\n", esc)
    out = []
    for b in blocks:
        b = b.strip()
        if not b:
            continue
        out.append("<p>" + b.replace("\n", "<br>") + "</p>")
    return "\n".join(out) or '<p class="muted">未提供。</p>'


def _relpath_for_target(path, target_dir):
    """把图表/文件路径转换成相对目标报告目录的可引用路径（POSIX 分隔符）。"""
    p = Path(path)
    if not p.is_absolute():
        p = Path.cwd() / p
    try:
        rel = os.path.relpath(str(p.resolve()), str(Path(target_dir).resolve()))
    except ValueError:
        rel = str(p)
    return rel.replace(os.sep, "/")


def _chart_blocks(manifest, target_dir, lang="html"):
    charts = (manifest or {}).get("charts") or {}
    keys = [
        ("financial_overview", "图1 核心财务指标对比", "Figure 1. Key financial indicators"),
        ("profitability", "图2 盈利能力与杠杆指标", "Figure 2. Profitability and leverage"),
        ("asset_structure", "图3 资产结构（负债与所有者权益）", "Figure 3. Capital structure"),
    ]
    out = {}
    for key, zh_cap, en_cap in keys:
        entry = charts.get(key)
        if not entry or not entry.get("path"):
            out[key] = ""
            continue
        src = _relpath_for_target(entry["path"], target_dir)
        cap = entry.get("title") or (zh_cap if lang == "html" else en_cap)
        alt = entry.get("alt") or cap
        if lang == "html":
            out[key] = (
                '<div class="chart-container">'
                f'<img src="{_esc_attr(src)}" alt="{_esc_attr(alt)}">'
                f'<p class="chart-caption">{_esc(cap)}</p></div>'
            )
        else:
            out[key] = f"![{alt}]({src})\n\n*{cap}*"
    return out


# ---------------------------------------------------------------------------
# 表格渲染
# ---------------------------------------------------------------------------
def summary_rows(ratios_d):
    tf = ratios_d.get("template_fields") or {}
    rows = [
        ("营业收入", tf.get("REVENUE", "N/A"), tf.get("REVENUE_GROWTH", "N/A"), "同比"),
        ("归母净利润", tf.get("NET_PROFIT", "N/A"), tf.get("NET_PROFIT_GROWTH", "N/A"), "同比"),
        ("扣非归母净利润", tf.get("DEDUCTED_NET_PROFIT", "N/A"), tf.get("DEDUCTED_GROWTH", "N/A"), "同比"),
        ("毛利率", tf.get("GROSS_MARGIN", "N/A"), tf.get("GROSS_MARGIN_CHANGE", "N/A"), "较上期"),
        ("净利率", tf.get("NET_MARGIN", "N/A"), tf.get("NET_MARGIN_CHANGE", "N/A"), "较上期"),
        ("ROE（期末归母净资产口径）", tf.get("ROE", "N/A"), tf.get("ROE_CHANGE", "N/A"), "较上期"),
        ("ROA（期末总资产口径）", tf.get("ROA", "N/A"), tf.get("ROA_CHANGE", "N/A"), "较上期"),
        ("资产负债率", tf.get("DEBT_RATIO", "N/A"), tf.get("DEBT_RATIO_CHANGE", "N/A"), "较上期"),
        ("经营现金流净额", tf.get("OPERATING_CASH_FLOW", "N/A"), tf.get("OCF_TO_REVENUE", "N/A"), "占营收"),
        ("净现比（经营现金流 / 归母净利润）", tf.get("OCF_TO_NP", "N/A"), None, ""),
        ("流动比率 / 速动比率", f"{tf.get('CURRENT_RATIO', 'N/A')} / {tf.get('QUICK_RATIO', 'N/A')}", None, ""),
        ("利息保障倍数", tf.get("INTEREST_COVERAGE", "N/A"), None, ""),
        ("应收账款周转天数 / 存货周转天数", f"{tf.get('AR_DAYS', 'N/A')} / {tf.get('INVENTORY_DAYS', 'N/A')}", None, ""),
        ("总资产周转率", tf.get("ASSET_TURNOVER", "N/A"), None, ""),
    ]
    return rows


def _change_text(change_spec, ratios_d):
    if not change_spec:
        return "—", ""
    kind, key = change_spec.split(":", 1)
    if kind == "change":
        v = (ratios_d.get("changes") or {}).get(key)
        if v is None:
            return "N/A", ""
        cls = "delta-good" if v > 0 else ("delta-bad" if v < 0 else "")
        return f"较上期 {v * 100:+.1f}pp", cls
    if kind == "growth":
        v = (ratios_d.get("growth") or {}).get(key)
        if v is None:
            return "N/A", ""
        cls = "delta-good" if v > 0 else ("delta-bad" if v < 0 else "")
        return f"同比 {v * 100:+.1f}%", cls
    return "—", ""


def ratio_rows(ratios_d):
    """返回 [(group, [(label, cur, prev, change, cls)])]。"""
    formatted = ratios_d.get("formatted") or {}
    formatted_prev = ratios_d.get("formatted_previous") or {}
    out = []
    for group, specs in RATIO_GROUPS:
        rows = []
        for label, key, change_spec in specs:
            cur = formatted.get(key)
            cur_s = cur if cur is not None else "N/A"
            if key in formatted_prev:
                prev_s = formatted_prev.get(key) or "N/A"
            else:
                prev_s = "—"
            chg_s, cls = _change_text(change_spec, ratios_d)
            rows.append((label, cur_s, prev_s, chg_s, cls))
        out.append((group, rows))
    return out


def render_ratio_tables_html(ratios_d):
    parts = []
    for group, rows in ratio_rows(ratios_d):
        parts.append(f"<h3>{_esc(group)}</h3>")
        parts.append('<table><thead><tr><th>指标</th><th class="num">本期</th><th class="num">上期</th><th class="num">变动 / 同比</th></tr></thead><tbody>')
        for label, cur, prev, chg, cls in rows:
            parts.append(f'<tr><td>{_esc(label)}</td><td class="num">{_esc(cur)}</td><td class="num">{_esc(prev)}</td><td class="num {cls}">{_esc(chg)}</td></tr>')
        parts.append("</tbody></table>")
    parts.append('<p class="muted">注：ROE 主口径为期末归母净资产；平均口径仅在本期有期初/期末数据时展示。周转率与 ROA 有上期数据时优先使用平均余额；上期周转类指标使用期末余额。净现比在归母净利润为负时不具可比性。</p>')
    return "\n".join(parts)


def render_ratio_tables_md(ratios_d):
    parts = []
    for group, rows in ratio_rows(ratios_d):
        parts.append(f"### {group}\n")
        parts.append("| 指标 | 本期 | 上期 | 变动 / 同比 |")
        parts.append("|---|---:|---:|---:|")
        for label, cur, prev, chg, _cls in rows:
            parts.append(f"| {label} | {cur} | {prev} | {chg} |")
        parts.append("")
    parts.append("> 注：ROE 主口径为期末归母净资产；平均口径仅在本期有期初/期末数据时展示。周转率与 ROA 有上期数据时优先使用平均余额；上期周转类指标使用期末余额。净现比在归母净利润为负时不具可比性。")
    return "\n".join(parts)


def checks_rows(ratios_d):
    rows = []
    for c in ratios_d.get("checks") or []:
        rows.append((c.get("label", c.get("id", "")), c.get("status", "insufficient"), c.get("detail", "")))
    return rows


def render_checks_html(ratios_d):
    rows = checks_rows(ratios_d)
    if not rows:
        return '<p class="muted">未执行自动检查。</p>'
    parts = ['<table><thead><tr><th>检查项</th><th>结果</th><th>说明</th></tr></thead><tbody>']
    for label, status, detail in rows:
        badge = f'<span class="tag tag-{_esc_attr(status)}">{STATUS_ICON.get(status, "")} {STATUS_LABEL.get(status, status)}</span>'
        parts.append(f'<tr><td>{_esc(label)}</td><td>{badge}</td><td>{_esc(detail)}</td></tr>')
    parts.append("</tbody></table>")
    parts.append('<p class="muted">检查阈值是通用经验信号（非金融企业口径），金融类企业、特殊商业模式或会计政策变更需单独判断；数据不足项不得视为通过。</p>')
    return "\n".join(parts)


def render_checks_md(ratios_d):
    rows = checks_rows(ratios_d)
    if not rows:
        return "未执行自动检查。"
    lines = ["| 检查项 | 结果 | 说明 |", "|---|---|---|"]
    for label, status, detail in rows:
        lines.append(f"| {label} | {STATUS_ICON.get(status, '')} {STATUS_LABEL.get(status, status)} | {detail.replace('|', '/')} |")
    lines.append("")
    lines.append("> 检查阈值是通用经验信号（非金融企业口径），金融类企业、特殊商业模式或会计政策变更需单独判断；数据不足项不得视为通过。")
    return "\n".join(lines)


def flags_list(ratios_d):
    return ratios_d.get("flags") or []


def render_flags_html(ratios_d):
    flags = flags_list(ratios_d)
    if not flags:
        return '<p class="muted">未触发自动风险信号；仍需结合行业、审计意见、关联交易与表外事项判断。</p>'
    order = {"high": 0, "medium": 1, "info": 2}
    parts = []
    for f in sorted(flags, key=lambda x: order.get(x.get("level", "info"), 3)):
        lv = f.get("level", "info")
        parts.append(
            f'<div class="flag flag-{_esc_attr(lv)}"><span class="flag-title">[{LEVEL_LABEL.get(lv, lv)}] {_esc(f.get("label", f.get("code", "")))}</span> '
            f'<span class="flag-msg">{_esc(f.get("message", ""))}</span></div>'
        )
    return "\n".join(parts)


def render_flags_md(ratios_d):
    flags = flags_list(ratios_d)
    if not flags:
        return "未触发自动风险信号；仍需结合行业、审计意见、关联交易与表外事项判断。"
    order = {"high": 0, "medium": 1, "info": 2}
    return "\n".join(f"- **[{LEVEL_LABEL.get(f.get('level'), f.get('level'))}] {f.get('label', f.get('code'))}**：{f.get('message', '')}" for f in sorted(flags, key=lambda x: order.get(x.get("level", "info"), 3)))


# ---------------------------------------------------------------------------
# 估值渲染
# ---------------------------------------------------------------------------
def _amt(v):
    if v is None:
        return "N/A"
    a = abs(v)
    if a >= 1e8:
        return f"{v / 1e8:,.2f} 亿"
    if a >= 1e4:
        return f"{v / 1e4:,.2f} 万"
    return f"{v:,.2f}"


def _valuation_html(val):
    b = val.get("base") or {}
    wd = val.get("wacc_detail") or {}
    cur = val.get("currency") or "CNY"
    parts = []
    parts.append("<h3>DCF 基准结果</h3>")
    parts.append(f'<p class="muted">币种：{_esc(cur)}；金额以“亿/万”自动缩放展示；估值基准日 {_esc(val.get("valuation_date") or "N/A")}。</p>')
    parts.append('<table><thead><tr><th>项目</th><th class="num">数值</th><th>说明</th></tr></thead><tbody>')
    if wd.get("mode") == "capm":
        parts.append(f'<tr><td>WACC</td><td class="num">{wd["wacc"] * 100:.2f}%</td><td class="muted">股权成本 {wd["cost_of_equity"] * 100:.2f}%（Rf {wd["risk_free"] * 100:.2f}% + β {wd["beta"]:.2f} × ERP {wd["erp"] * 100:.2f}%）；税后债务成本 {wd["after_tax_cost_of_debt"] * 100:.2f}%；E {wd["equity_weight"] * 100:.1f}% / D {wd["debt_weight"] * 100:.1f}%</td></tr>')
    else:
        parts.append(f'<tr><td>WACC</td><td class="num">{wd.get("wacc", b.get("wacc", 0)) * 100:.2f}%</td><td class="muted">直接给定，未做分项校验</td></tr>')
    parts.append(f'<tr><td>预测期 FCFF 现值合计</td><td class="num">{_amt(b.get("pv_fcff"))}</td><td class="muted">{"年中折现" if b.get("mid_year") else "年末折现"}，{len(b.get("projection") or [])} 年明确预测期</td></tr>')
    if b.get("terminal_method") == "gordon":
        tv_desc = f'Gordon 永续增长 g={b.get("growth", 0) * 100:.2f}%；终值占 EV {b.get("pv_terminal_pct", 0) * 100:.1f}%'
    else:
        tv_desc = f'退出倍数 {b.get("exit_multiple", 0):.1f}× × EBITDA_N；终值占 EV {b.get("pv_terminal_pct", 0) * 100:.1f}%'
    parts.append(f'<tr><td>终值现值</td><td class="num">{_amt(b.get("pv_terminal"))}</td><td class="muted">{_esc(tv_desc)}</td></tr>')
    parts.append(f'<tr><td><strong>企业价值 EV</strong></td><td class="num"><strong>{_amt(b.get("enterprise_value"))}</strong></td><td class="muted">预测期 FCFF 现值 + 终值现值</td></tr>')
    parts.append(f'<tr><td><strong>股权价值</strong></td><td class="num"><strong>{_amt(b.get("equity_value"))}</strong></td><td class="muted">EV + 现金 + 非经营资产 − 债务 − 租赁负债 − 优先股 − 少数股东权益</td></tr>')
    parts.append(f'<tr><td><strong>每股价值</strong></td><td class="num"><strong>{b.get("value_per_share", 0):.2f}</strong></td><td class="muted">稀释股数 {b.get("diluted_shares", 0):,.0f} 股</td></tr>')
    if b.get("current_price") is not None:
        up = b.get("upside")
        up_s = "N/A" if up is None else f"{up * 100:+.1f}%"
        up_cls = "delta-good" if (up or 0) > 0 else ("delta-bad" if (up or 0) < 0 else "")
        parts.append(f'<tr><td>当前股价 / 上行空间</td><td class="num">{b.get("current_price", 0):.2f} / <span class="{up_cls}">{up_s}</span></td><td class="muted">上行空间 = 每股价值 / 现价 − 1</td></tr>')
    if b.get("implied_exit_multiple") is not None:
        parts.append(f'<tr><td>隐含退出倍数（终值 / EBITDA_N）</td><td class="num">{b["implied_exit_multiple"]:.2f}×</td><td class="muted">终值 ÷ 末年 EBITDA，用于对照同行与历史区间</td></tr>')
    parts.append("</tbody></table>")

    sens = val.get("sensitivity") or {}
    if sens:
        parts.append("<h3>敏感性分析（每股价值）</h3>")
        if "wacc_growth" in sens:
            s = sens["wacc_growth"]
            parts.append('<table><thead><tr><th>WACC \\ g</th>' + "".join(f'<th class="num">{g * 100:.2f}%</th>' for g in s.get("growth_values", [])) + "</tr></thead><tbody>")
            for w, row in zip(s.get("wacc_values", []), s.get("values", [])):
                cells = "".join(f'<td class="num">{"N/A" if v is None else f"{v:.2f}"}</td>' for v in row)
                parts.append(f'<tr><td><strong>{w * 100:.2f}%</strong></td>{cells}</tr>')
            parts.append("</tbody></table>")
        if "wacc_exit" in sens:
            s = sens["wacc_exit"]
            parts.append('<table><thead><tr><th>WACC \\ 退出倍数</th>' + "".join(f'<th class="num">{x:.2f}×</th>' for x in s.get("exit_multiple_values", [])) + "</tr></thead><tbody>")
            for w, row in zip(s.get("wacc_values", []), s.get("values", [])):
                cells = "".join(f'<td class="num">{"N/A" if v is None else f"{v:.2f}"}</td>' for v in row)
                parts.append(f'<tr><td><strong>{w * 100:.2f}%</strong></td>{cells}</tr>')
            parts.append("</tbody></table>")
    rev = val.get("reverse") or {}
    if rev.get("available"):
        parts.append("<h3>反向 DCF（锁定当前股价）</h3>")
        parts.append('<table><thead><tr><th>反解项</th><th class="num">结果</th><th>说明</th></tr></thead><tbody>')
        def _pct_or_na(v):
            return "不可解" if v is None else f"{v * 100:.2f}%"
        parts.append(f'<tr><td>隐含永续增长率 g</td><td class="num">{_pct_or_na(rev.get("implied_growth"))}</td><td class="muted">{_esc(rev.get("implied_growth_note", ""))}</td></tr>')
        parts.append(f'<tr><td>隐含 WACC</td><td class="num">{_pct_or_na(rev.get("implied_wacc"))}</td><td class="muted">{_esc(rev.get("implied_wacc_note", ""))}</td></tr>')
        im = rev.get("implied_exit_multiple")
        parts.append(f'<tr><td>隐含退出倍数（终值 / EBITDA_N）</td><td class="num">{"N/A" if im is None else f"{im:.2f}×"}</td><td class="muted">{_esc(rev.get("implied_exit_multiple_note", ""))}</td></tr>')
        parts.append("</tbody></table>")
    sc = val.get("scenarios") or {}
    if sc:
        parts.append("<h3>情景估值</h3>")
        parts.append('<table><thead><tr><th>情景</th><th class="num">WACC</th><th>终值参数</th><th class="num">企业价值</th><th class="num">每股价值</th><th class="num">相对现价</th></tr></thead><tbody>')
        for name, s in sc.items():
            term = f'g={s["growth"] * 100:.2f}%' if s.get("growth") is not None else f'退出倍数 {s.get("exit_multiple", 0):.1f}×'
            up = "N/A" if s.get("upside") is None else f'{s["upside"] * 100:+.1f}%'
            parts.append(f'<tr><td>{_esc(s.get("label", name))}</td><td class="num">{s["wacc"] * 100:.2f}%</td><td>{term}</td><td class="num">{_amt(s.get("enterprise_value"))}</td><td class="num">{s["value_per_share"]:.2f}</td><td class="num">{up}</td></tr>')
        parts.append("</tbody></table>")
    chk = val.get("checks") or []
    if chk:
        parts.append('<p class="muted">模型校验：' + "；".join(f'{_esc(c.get("label", ""))}（{_esc(c.get("status", ""))}）' for c in chk) + "。详见 valuation.json。</p>")
    return "\n".join(parts)


def _valuation_md(val):
    b = val.get("base") or {}
    wd = val.get("wacc_detail") or {}
    cur = val.get("currency") or "CNY"
    lines = []
    lines.append(f"*币种：{cur}；金额以“亿/万”自动缩放；估值基准日：{val.get('valuation_date') or 'N/A'}。*")
    lines.append("")
    lines.append("| 项目 | 数值 | 说明 |")
    lines.append("|---|---:|---|")
    if wd.get("mode") == "capm":
        lines.append(f"| WACC | {wd['wacc'] * 100:.2f}% | 股权成本 {wd['cost_of_equity'] * 100:.2f}%；税后债务成本 {wd['after_tax_cost_of_debt'] * 100:.2f}%；E {wd['equity_weight'] * 100:.1f}% / D {wd['debt_weight'] * 100:.1f}% |")
    else:
        lines.append(f"| WACC | {wd.get('wacc', b.get('wacc', 0)) * 100:.2f}% | 直接给定 |")
    lines.append(f"| 预测期 FCFF 现值合计 | {_amt(b.get('pv_fcff'))} | {'年中折现' if b.get('mid_year') else '年末折现'}，{len(b.get('projection') or [])} 年明确预测期 |")
    if b.get("terminal_method") == "gordon":
        tv_desc = f"Gordon g={b.get('growth', 0) * 100:.2f}%；终值占 EV {b.get('pv_terminal_pct', 0) * 100:.1f}%"
    else:
        tv_desc = f"退出倍数 {b.get('exit_multiple', 0):.1f}× × EBITDA_N；终值占 EV {b.get('pv_terminal_pct', 0) * 100:.1f}%"
    lines.append(f"| 终值现值 | {_amt(b.get('pv_terminal'))} | {tv_desc} |")
    lines.append(f"| **企业价值 EV** | **{_amt(b.get('enterprise_value'))}** | 预测期 FCFF 现值 + 终值现值 |")
    lines.append(f"| **股权价值** | **{_amt(b.get('equity_value'))}** | EV + 现金 + 非经营资产 − 债务 − 租赁负债 − 优先股 − 少数股东权益 |")
    lines.append(f"| **每股价值** | **{b.get('value_per_share', 0):.2f}** | 稀释股数 {b.get('diluted_shares', 0):,.0f} 股 |")
    if b.get("current_price") is not None:
        up = b.get("upside")
        lines.append(f"| 当前股价 / 上行空间 | {b.get('current_price', 0):.2f} / {'N/A' if up is None else f'{up * 100:+.1f}%'} | 上行空间 = 每股价值 / 现价 − 1 |")
    if b.get("implied_exit_multiple") is not None:
        lines.append(f"| 隐含退出倍数（终值 / EBITDA_N） | {b['implied_exit_multiple']:.2f}× | 终值 ÷ 末年 EBITDA，用于对照同行与历史区间 |")
    lines.append("")
    sens = val.get("sensitivity") or {}
    if "wacc_growth" in sens:
        s = sens["wacc_growth"]
        lines.append("**敏感性：WACC × 永续增长率 g（每股价值）**")
        lines.append("")
        lines.append("| WACC \\ g | " + " | ".join(f"{g * 100:.2f}%" for g in s.get("growth_values", [])) + " |")
        lines.append("|---|" + "---|" * len(s.get("growth_values", [])))
        for w, row in zip(s.get("wacc_values", []), s.get("values", [])):
            lines.append(f"| {w * 100:.2f}% | " + " | ".join("N/A" if v is None else f"{v:.2f}" for v in row) + " |")
        lines.append("")
    if "wacc_exit" in sens:
        s = sens["wacc_exit"]
        lines.append("**敏感性：WACC × 退出倍数（每股价值）**")
        lines.append("")
        lines.append("| WACC \\ 退出倍数 | " + " | ".join(f"{x:.2f}×" for x in s.get("exit_multiple_values", [])) + " |")
        lines.append("|---|" + "---|" * len(s.get("exit_multiple_values", [])))
        for w, row in zip(s.get("wacc_values", []), s.get("values", [])):
            lines.append(f"| {w * 100:.2f}% | " + " | ".join("N/A" if v is None else f"{v:.2f}" for v in row) + " |")
        lines.append("")
    rev = val.get("reverse") or {}
    if rev.get("available"):
        lines.append("**反向 DCF（锁定当前股价）**")
        lines.append("")
        def _pct_or_na(v):
            return "不可解" if v is None else f"{v * 100:.2f}%"
        lines.append(f"- 隐含永续增长率 g：{_pct_or_na(rev.get('implied_growth'))}（{rev.get('implied_growth_note', '')}）")
        lines.append(f"- 隐含 WACC：{_pct_or_na(rev.get('implied_wacc'))}（{rev.get('implied_wacc_note', '')}）")
        im = rev.get("implied_exit_multiple")
        lines.append(f"- 隐含退出倍数（终值 / EBITDA_N）：{'N/A' if im is None else f'{im:.2f}×'}")
        lines.append("")
    sc = val.get("scenarios") or {}
    if sc:
        lines.append("**情景估值**")
        lines.append("")
        lines.append("| 情景 | WACC | 终值参数 | 企业价值 | 每股价值 | 相对现价 |")
        lines.append("|---|---:|---|---:|---:|---:|")
        for name, s in sc.items():
            term = f"g={s['growth'] * 100:.2f}%" if s.get("growth") is not None else f"退出倍数 {s.get('exit_multiple', 0):.1f}×"
            up = "N/A" if s.get("upside") is None else f"{s['upside'] * 100:+.1f}%"
            lines.append(f"| {s.get('label', name)} | {s['wacc'] * 100:.2f}% | {term} | {_amt(s.get('enterprise_value'))} | {s['value_per_share']:.2f} | {up} |")
        lines.append("")
    chk = val.get("checks") or []
    if chk:
        lines.append("模型校验：" + "；".join(f"{c.get('label', '')}（{c.get('status', '')}）" for c in chk) + "。详见 valuation.json。")
        lines.append("")
    return "\n".join(lines)


def _auto_valuation_para(val):
    b = val.get("base") or {}
    wd = val.get("wacc_detail") or {}
    cur = val.get("currency") or "CNY"
    parts = []
    if b.get("terminal_method") == "gordon":
        term = f"Gordon 永续增长 g={b.get('growth', 0) * 100:.2f}%"
    else:
        term = f"退出倍数 {b.get('exit_multiple', 0):.1f}×"
    parts.append(
        f"基于 DCF 模型（WACC {b.get('wacc', 0) * 100:.2f}%，{term}，{'年中' if b.get('mid_year') else '年末'}折现），"
        f"基准情景企业价值 {_amt(b.get('enterprise_value'))} {cur}，股权价值 {_amt(b.get('equity_value'))} {cur}，对应每股价值 {b.get('value_per_share', 0):.2f} {cur}。"
    )
    if b.get("current_price") is not None and b.get("upside") is not None:
        up = b["upside"]
        parts.append(f"相对当前股价 {b['current_price']:.2f} {cur}，空间为 {up * 100:+.1f}%。")
    tvp = b.get("pv_terminal_pct")
    if tvp is not None:
        parts.append(f"终值现值占企业价值 {tvp * 100:.1f}%，估值对 WACC 与永续假设较敏感，请结合敏感性矩阵与反向 DCF 解读；关键假设与失效条件须在交付说明中列明。")
    parts.append("该结果依赖上述假设，不构成投资建议。")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 主渲染
# ---------------------------------------------------------------------------
def build_context(ratios_d, narrative, charts_manifest, valuation, out_dir, md_dir, generated_at):
    """构建 HTML 与 Markdown 两套上下文字典。"""
    if "template_fields" not in ratios_d or "ratios" not in ratios_d:
        raise RenderError("ratios JSON 缺少 template_fields/ratios 字段；请使用 calculate_ratios.py 的输出。")
    tpl = dict(ratios_d["template_fields"])
    tpl["GENERATED_AT"] = generated_at

    narr = narrative or {}
    validate_narrative(narr)

    def para(k, default=None):
        v = _para_text(narr, k)
        if v is not None:
            return v
        if default is not None:
            return default
        return "未提供。"

    industry_default = "本次未提供行业可比数据与竞争格局材料；行业地位与同行对比需结合招股书/年报“行业情况”、权威行业统计或可比公司披露补充，本报告不做无依据的同行排名。"
    valuation_narr = _para_text(narr, "VALUATION_ANALYSIS")
    if valuation_narr is None:
        if valuation is not None:
            valuation_narr = _auto_valuation_para(valuation)
        else:
            valuation_narr = "本次未提供估值模型输入，未执行 DCF / 可比估值测算；本节不构成估值结论。如需估值，请按 references/valuation-modeling.md 准备假设并运行 scripts/dcf_model.py，再以 --valuation 传入结果。"

    adv = _list_items(narr, "ADVANTAGES", "ADVANTAGES_LIST")
    risks = _list_items(narr, "RISKS", "RISKS_LIST")

    chart_blocks_html = _chart_blocks(charts_manifest, out_dir, "html")
    chart_blocks_md = _chart_blocks(charts_manifest, md_dir, "md")

    val_table_html = _valuation_html(valuation) if valuation is not None else ""
    val_table_md = _valuation_md(valuation) if valuation is not None else ""

    html_ctx = {}
    for k in ("COMPANY_NAME", "YEAR", "REPORT_DATE", "DATA_SOURCE", "CURRENCY_UNIT", "GENERATED_AT"):
        html_ctx[k] = _esc(tpl.get(k, "N/A"))
    # 所有 template_fields 数值/类名原样插入（由脚本生成，非用户输入；仍转义引号安全）
    for k, v in tpl.items():
        if k in html_ctx:
            continue
        if k.endswith("_CLASS"):
            allowed = {"delta-good", "delta-bad", ""}
            html_ctx[k] = v if v in allowed else ""
        else:
            html_ctx[k] = _esc(v)
    html_ctx["CHART_OVERVIEW_BLOCK"] = chart_blocks_html.get("financial_overview", "")
    html_ctx["CHART_PROFITABILITY_BLOCK"] = chart_blocks_html.get("profitability", "")
    html_ctx["CHART_ASSET_BLOCK"] = chart_blocks_html.get("asset_structure", "")
    for k in ("PROFITABILITY_ANALYSIS", "SOLVENCY_ANALYSIS", "EFFICIENCY_ANALYSIS", "CASHFLOW_ANALYSIS"):
        html_ctx[k] = _html_paragraphs(para(k))
    html_ctx["VALUATION_ANALYSIS"] = _html_paragraphs(valuation_narr)
    html_ctx["INDUSTRY_POSITION_ANALYSIS"] = _html_paragraphs(_para_text(narr, "INDUSTRY_POSITION_ANALYSIS") or industry_default)
    html_ctx["ADVANTAGES_LIST"] = "\n".join(f"<li>{_esc(x)}</li>" for x in adv)
    html_ctx["RISKS_LIST"] = "\n".join(f"<li>{_esc(x)}</li>" for x in risks)
    html_ctx["OVERALL_ASSESSMENT"] = _html_paragraphs(para("OVERALL_ASSESSMENT"))
    html_ctx["RATIO_TABLE"] = render_ratio_tables_html(ratios_d)
    html_ctx["CHECK_TABLE"] = render_checks_html(ratios_d)
    html_ctx["FLAG_LIST"] = render_flags_html(ratios_d)
    html_ctx["VALUATION_TABLE"] = val_table_html

    # Markdown 上下文
    md_ctx = {}
    for k in ("COMPANY_NAME", "YEAR", "REPORT_DATE", "DATA_SOURCE", "CURRENCY_UNIT", "GENERATED_AT"):
        md_ctx[k] = str(tpl.get(k, "N/A"))
    md_ctx["SUMMARY_TABLE_MD"] = render_summary_md(ratios_d)
    md_ctx["CHART_OVERVIEW_MD"] = chart_blocks_md.get("financial_overview", "")
    md_ctx["CHART_PROFITABILITY_MD"] = chart_blocks_md.get("profitability", "")
    md_ctx["CHART_ASSET_MD"] = chart_blocks_md.get("asset_structure", "")
    for k in ("PROFITABILITY_ANALYSIS", "SOLVENCY_ANALYSIS", "EFFICIENCY_ANALYSIS", "CASHFLOW_ANALYSIS"):
        md_ctx[k] = para(k)
    md_ctx["VALUATION_ANALYSIS"] = valuation_narr
    md_ctx["INDUSTRY_POSITION_ANALYSIS"] = _para_text(narr, "INDUSTRY_POSITION_ANALYSIS") or industry_default
    md_ctx["ADVANTAGES_LIST_MD"] = "\n".join(f"- {x}" for x in adv)
    md_ctx["RISKS_LIST_MD"] = "\n".join(f"- {x}" for x in risks)
    md_ctx["OVERALL_ASSESSMENT"] = para("OVERALL_ASSESSMENT")
    md_ctx["RATIO_TABLE_MD"] = render_ratio_tables_md(ratios_d)
    md_ctx["CHECK_TABLE_MD"] = render_checks_md(ratios_d)
    md_ctx["FLAG_LIST_MD"] = render_flags_md(ratios_d)
    md_ctx["VALUATION_TABLE_MD"] = val_table_md
    return html_ctx, md_ctx


def render_summary_md(ratios_d):
    rows = summary_rows(ratios_d)
    lines = ["| 指标 | 本期 | 同比 / 变动 | 说明 |", "|---|---:|---:|---|"]
    for name, val, chg, note in rows:
        chg_s = chg if chg is not None else "—"
        lines.append(f"| {name} | {val} | {chg_s} | {note} |")
    return "\n".join(lines)


def substitute(template, context, label):
    out = PLACEHOLDER_RE.sub(lambda m: context.get(m.group(1), m.group(0)), template)
    left = sorted(set(PLACEHOLDER_RE.findall(out)))
    if left:
        raise RenderError(f"{label} 模板存在未填充占位符: {', '.join(left)}")
    return out


def render(ratios_d, narrative, charts_manifest=None, valuation=None, out_path="report.html", md_path=None, generated_at=None):
    generated_at = generated_at or date.today().isoformat()
    out = Path(out_path)
    out_dir = out.resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    md_dir = Path(md_path).resolve().parent if md_path else out_dir
    if md_path:
        md_dir.mkdir(parents=True, exist_ok=True)
    html_ctx, md_ctx = build_context(ratios_d, narrative, charts_manifest, valuation, out_dir, md_dir, generated_at)
    try:
        html_tpl = HTML_TEMPLATE.read_text(encoding="utf-8")
        md_tpl = MD_TEMPLATE.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise RenderError(f"模板缺失: {exc.filename}（请确认 assets/report_template.html 与 .md 完整）")
    html_out = substitute(html_tpl, html_ctx, "HTML")
    out.write_text(html_out, encoding="utf-8")
    md_out = None
    if md_path:
        md_out = substitute(md_tpl, md_ctx, "Markdown")
        Path(md_path).write_text(md_out, encoding="utf-8")
    return {"html": str(out), "md": str(md_path) if md_path else None, "html_chars": len(html_out), "md_chars": len(md_out) if md_out else None}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="将 ratios / 叙述 / 图表 / 估值渲染为 HTML（与可选 Markdown）财务分析报告。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 render_report.py --ratios ratios.json --narrative narrative.json \\\n"
            "      --charts charts/manifest.json --out report.html --md report.md\n"
            "  python3 render_report.py --ratios ratios.json --narrative narrative.json \\\n"
            "      --valuation valuation.json --out report.html\n"
        ),
    )
    parser.add_argument("--ratios", required=True, help="calculate_ratios.py 输出 JSON")
    parser.add_argument("--narrative", required=True, help="分析叙述 JSON（必需键见 --help 顶部说明）")
    parser.add_argument("--charts", help="generate_charts.py 输出的 manifest JSON（可选）")
    parser.add_argument("--valuation", help="dcf_model.py 输出的 valuation JSON（可选）")
    parser.add_argument("--out", "-o", required=True, help="HTML 输出路径")
    parser.add_argument("--md", help="Markdown 输出路径（可选）")
    parser.add_argument("--generated-at", help="覆盖报告生成日期（用于可复现测试，默认今天）")
    args = parser.parse_args(argv)
    try:
        ratios_d = load_json(args.ratios, "ratios")
        narrative = load_json(args.narrative, "narrative")
        charts = load_json(args.charts, "charts manifest") if args.charts else None
        valuation = load_json(args.valuation, "valuation") if args.valuation else None
        info = render(ratios_d, narrative, charts, valuation, args.out, args.md, args.generated_at)
    except RenderError as exc:
        print(f"[render_report] 错误: {exc}", file=sys.stderr)
        return EXIT_INPUT
    print(json.dumps({"status": "ok", **info}, ensure_ascii=False, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

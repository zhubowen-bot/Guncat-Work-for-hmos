#!/usr/bin/env python3
"""财务比率、三表勾稽与现金流质量检查。

用法:
  python3 calculate_ratios.py raw.json [--output ratios.json]

输入: extract_financials.py 输出的 raw JSON（或同 schema 的手工 JSON）。
     金额字段单位默认为"元"；若 JSON 顶部声明 "amount_unit": "万元"/"亿元" 等，会先换算为元。
输出: JSON，包含 normalized raw、ratios（0-1 比率/倍数/天数）、growth、changes、dupont、
      formatted（展示用字符串）、checks（勾稽/质量检查）、flags（风险信号）、template_fields（报告占位符）。

口径说明（详见 references/financial-metrics.md）:
  * ROE 主口径 = 归母净利润 / 期末归母净资产，便于与上期直接比较；roe_average 用期初+期末平均。
  * 周转率/ROA 优先使用平均余额（有上期数据时），否则用期末余额并标注 basis。
  * 净现比 = 经营活动现金流量净额 / 归母净利润；净利润<=0 时不具可比性，仅作提示。
  * 所有阈值是启发式信号，必须结合行业、商业模式与会计政策解读；金融类企业不适用通用阈值。
"""
from __future__ import annotations

import argparse
import json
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

AMOUNT_FIELDS = [
    "revenue", "cost_of_sales", "net_profit", "deducted_net_profit",
    "total_assets", "total_liabilities", "equity", "total_equity",
    "operating_cash_flow", "current_assets", "current_liabilities",
    "inventory", "accounts_receivable", "cash", "short_term_debt",
    "long_term_debt", "ebit", "interest_expense", "selling_expense",
    "admin_expense", "rd_expense", "capex", "depreciation_amortization",
]

UNIT_MULTIPLIER = {"元": 1.0, "千元": 1e3, "万元": 1e4, "百万元": 1e6, "亿元": 1e8}


def _num(v):
    """把数值/带逗号字符串/百分比转为 float；无法解析返回 None。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s or s in {"-", "—", "N/A", "n/a", "NA", "null", "None"}:
        return None
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    try:
        val = float(s)
    except ValueError:
        return None
    return val / 100.0 if pct else val


def _ratio(v):
    """解析已经是比率/百分数的字段（如 prev_gross_margin）：'29.5%' -> 0.295。"""
    if v is None:
        return None
    if isinstance(v, str) and v.strip().endswith("%"):
        return _num(v)
    val = _num(v)
    if val is None:
        return None
    # 0-1 视为比率；>1 视为百分数数值（如 29.5 表示 29.5%）
    return val / 100.0 if abs(val) > 1.5 else val


def _safe_div(a, b):
    if a is None or b is None or b == 0:
        return None
    try:
        return a / b
    except ZeroDivisionError:
        return None


def _avg(cur, prev):
    if cur is not None and prev is not None:
        return (cur + prev) / 2.0
    return cur


def _growth(cur, prev):
    if cur is None or prev is None:
        return None
    if prev == 0:
        return None
    return (cur - prev) / abs(prev)


def _delta(cur, prev):
    if cur is None or prev is None:
        return None
    return cur - prev


def format_amount(value):
    """按绝对值自动选择 亿元/万元/元。"""
    if value is None:
        return "N/A"
    v = float(value)
    a = abs(v)
    if a >= 1e8:
        return f"{v / 1e8:.2f}亿元"
    if a >= 1e4:
        return f"{v / 1e4:.2f}万元"
    return f"{v:.2f}元"


def format_pct(value, digits=2):
    if value is None:
        return "N/A"
    return f"{value * 100:.{digits}f}%"


def format_growth(value):
    if value is None:
        return "N/A"
    return f"{value * 100:+.1f}%"


def format_pp(value):
    if value is None:
        return "N/A"
    return f"{value * 100:+.1f}pp"


def format_multiple(value, suffix="×"):
    if value is None:
        return "N/A"
    return f"{value:.2f}{suffix}"


def format_days(value):
    if value is None:
        return "N/A"
    return f"{value:.1f}天"


def _cls(value, higher_is_better=True):
    if value is None or abs(value) < 1e-12:
        return ""
    good = (value > 0) == higher_is_better
    return "delta-good" if good else "delta-bad"


def normalize_raw(raw):
    """校验并归一化 raw JSON，返回 (cur, prev, meta_info)。"""
    if not isinstance(raw, dict):
        raise ValueError("输入必须是 JSON 对象")
    # 兼容包装: {"financial_data": {...}} / {"data": {...}}
    if len(raw) == 1:
        only = next(iter(raw.values()))
        if isinstance(only, dict) and not any(k in raw for k in AMOUNT_FIELDS):
            raw = only
    unit = str(raw.get("amount_unit") or raw.get("unit") or "元").strip()
    mult = UNIT_MULTIPLIER.get(unit, 1.0)
    warnings = []
    if unit not in UNIT_MULTIPLIER:
        warnings.append(f"未识别的 amount_unit='{unit}'，按元处理。")
        mult = 1.0
    cur, prev = {}, {}
    for f in AMOUNT_FIELDS:
        v = _num(raw.get(f))
        cur[f] = None if v is None else v * mult
        pv = _num(raw.get("prev_" + f))
        prev[f] = None if pv is None else pv * mult
    # 明确提供 prev_gross_margin / prev_roe 时覆盖派生
    prev["gross_margin_override"] = _ratio(raw.get("prev_gross_margin"))
    prev["roe_override"] = _ratio(raw.get("prev_roe"))
    meta_info = {
        "company_name": raw.get("company_name") or "未知公司",
        "report_year": str(raw.get("report_year") or raw.get("year") or "") or None,
        "report_date": raw.get("report_date"),
        "currency": raw.get("currency") or "CNY",
        "amount_unit_out": "元",
        "input_amount_unit": unit,
        "source_file": (raw.get("_meta") or {}).get("source_file") or raw.get("source_file"),
        "warnings": warnings,
    }
    return cur, prev, meta_info


def compute_ratios(raw):
    """核心纯函数：raw dict -> 结果 dict。所有计算可复算、缺数据返回 None。"""
    cur, prev, meta = normalize_raw(raw)
    c = lambda k: cur.get(k)
    p = lambda k: prev.get(k)

    r = {}

    # ---------- 盈利能力 ----------
    r["gross_margin"] = _safe_div(c("revenue") - c("cost_of_sales"), c("revenue")) if c("revenue") is not None and c("cost_of_sales") is not None else None
    r["net_margin"] = _safe_div(c("net_profit"), c("revenue"))
    r["deducted_net_margin"] = _safe_div(c("deducted_net_profit"), c("revenue"))
    r["operating_margin"] = _safe_div(c("ebit"), c("revenue"))
    r["roe"] = _safe_div(c("net_profit"), c("equity"))
    r["roe_average"] = _safe_div(c("net_profit"), _avg(c("equity"), p("equity"))) if p("equity") is not None else None
    r["roa"] = _safe_div(c("net_profit"), c("total_assets"))
    r["roa_average"] = _safe_div(c("net_profit"), _avg(c("total_assets"), p("total_assets"))) if p("total_assets") is not None else None

    # ---------- 偿债能力 ----------
    r["debt_ratio"] = _safe_div(c("total_liabilities"), c("total_assets"))
    r["current_ratio"] = _safe_div(c("current_assets"), c("current_liabilities"))
    if c("current_assets") is not None and c("inventory") is not None and c("current_liabilities"):
        r["quick_ratio"] = _safe_div(c("current_assets") - c("inventory"), c("current_liabilities"))
    else:
        r["quick_ratio"] = None
    r["cash_to_current_liabilities"] = _safe_div(c("cash"), c("current_liabilities"))
    r["interest_coverage"] = _safe_div(c("ebit"), c("interest_expense"))
    if c("short_term_debt") is not None or c("long_term_debt") is not None:
        r["interest_bearing_debt"] = (c("short_term_debt") or 0.0) + (c("long_term_debt") or 0.0)
    else:
        r["interest_bearing_debt"] = None
    r["debt_to_equity"] = _safe_div(r["interest_bearing_debt"], c("equity")) if r["interest_bearing_debt"] is not None else None

    # ---------- 营运效率 ----------
    avg_ar = _avg(c("accounts_receivable"), p("accounts_receivable"))
    avg_inv = _avg(c("inventory"), p("inventory"))
    avg_assets = _avg(c("total_assets"), p("total_assets"))
    r["ar_turnover"] = _safe_div(c("revenue"), avg_ar) if avg_ar else None
    r["ar_days"] = 365.0 / r["ar_turnover"] if r.get("ar_turnover") else None
    r["inventory_turnover"] = _safe_div(c("cost_of_sales"), avg_inv) if avg_inv else None
    r["inventory_days"] = 365.0 / r["inventory_turnover"] if r.get("inventory_turnover") else None
    r["total_asset_turnover"] = _safe_div(c("revenue"), avg_assets) if avg_assets else None
    r["total_asset_turnover_ending"] = _safe_div(c("revenue"), c("total_assets"))

    # ---------- 费用结构 ----------
    r["selling_expense_ratio"] = _safe_div(c("selling_expense"), c("revenue"))
    r["admin_expense_ratio"] = _safe_div(c("admin_expense"), c("revenue"))
    r["rd_expense_ratio"] = _safe_div(c("rd_expense"), c("revenue"))

    # ---------- 现金流质量 ----------
    # 净利润 <= 0 时净现比不具经济可比性（避免负分母造成误读），仅给 None；改用 OCF/营收等指标
    r["ocf_to_net_profit"] = _safe_div(c("operating_cash_flow"), c("net_profit")) if (c("net_profit") is not None and c("net_profit") > 0) else None
    r["ocf_to_revenue"] = _safe_div(c("operating_cash_flow"), c("revenue"))
    r["accrual_ratio"] = _safe_div(c("net_profit") - c("operating_cash_flow"), avg_assets) if c("net_profit") is not None and c("operating_cash_flow") is not None and avg_assets else None
    r["capex_to_ocf"] = _safe_div(abs(c("capex")) if c("capex") is not None else None, c("operating_cash_flow")) if c("operating_cash_flow") else None
    r["fcf"] = (c("operating_cash_flow") - abs(c("capex"))) if c("operating_cash_flow") is not None and c("capex") is not None else None
    if c("net_profit") is not None and c("deducted_net_profit") is not None and c("net_profit") != 0:
        r["non_recurring_ratio"] = (c("net_profit") - c("deducted_net_profit")) / c("net_profit")
    else:
        r["non_recurring_ratio"] = None

    # ---------- 成长性 ----------
    growth = {
        "revenue": _growth(c("revenue"), p("revenue")),
        "net_profit": _growth(c("net_profit"), p("net_profit")),
        "deducted_net_profit": _growth(c("deducted_net_profit"), p("deducted_net_profit")),
        "operating_cash_flow": _growth(c("operating_cash_flow"), p("operating_cash_flow")),
        "total_assets": _growth(c("total_assets"), p("total_assets")),
        "accounts_receivable": _growth(c("accounts_receivable"), p("accounts_receivable")),
        "inventory": _growth(c("inventory"), p("inventory")),
    }

    # ---------- 上期比率（用于同比变动） ----------
    prev_r = {}
    if p("revenue") is not None and p("cost_of_sales") is not None:
        prev_r["gross_margin"] = (p("revenue") - p("cost_of_sales")) / p("revenue") if p("revenue") != 0 else None
    if prev["gross_margin_override"] is not None:
        prev_r["gross_margin"] = prev["gross_margin_override"]
    prev_r["net_margin"] = _safe_div(p("net_profit"), p("revenue"))
    prev_r["deducted_net_margin"] = _safe_div(p("deducted_net_profit"), p("revenue"))
    prev_r["operating_margin"] = _safe_div(p("ebit"), p("revenue"))
    prev_r["roe"] = _safe_div(p("net_profit"), p("equity"))
    if prev["roe_override"] is not None:
        prev_r["roe"] = prev["roe_override"]
    prev_r["roa"] = _safe_div(p("net_profit"), p("total_assets"))
    prev_r["debt_ratio"] = _safe_div(p("total_liabilities"), p("total_assets"))
    prev_r["current_ratio"] = _safe_div(p("current_assets"), p("current_liabilities"))
    prev_r["ocf_to_net_profit"] = _safe_div(p("operating_cash_flow"), p("net_profit")) if (p("net_profit") is not None and p("net_profit") > 0) else None
    prev_r["ocf_to_revenue"] = _safe_div(p("operating_cash_flow"), p("revenue"))
    if p("current_assets") is not None and p("inventory") is not None and p("current_liabilities"):
        prev_r["quick_ratio"] = _safe_div(p("current_assets") - p("inventory"), p("current_liabilities"))
    else:
        prev_r["quick_ratio"] = None
    prev_r["cash_to_current_liabilities"] = _safe_div(p("cash"), p("current_liabilities"))
    prev_r["interest_coverage"] = _safe_div(p("ebit"), p("interest_expense"))
    if p("short_term_debt") is not None or p("long_term_debt") is not None:
        prev_r["debt_to_equity"] = _safe_div((p("short_term_debt") or 0.0) + (p("long_term_debt") or 0.0), p("equity"))
    else:
        prev_r["debt_to_equity"] = None
    prev_r["ar_turnover"] = _safe_div(p("revenue"), p("accounts_receivable")) if p("accounts_receivable") else None
    prev_r["ar_days"] = 365.0 / prev_r["ar_turnover"] if prev_r.get("ar_turnover") else None
    prev_r["inventory_turnover"] = _safe_div(p("cost_of_sales"), p("inventory")) if p("inventory") else None
    prev_r["inventory_days"] = 365.0 / prev_r["inventory_turnover"] if prev_r.get("inventory_turnover") else None
    prev_r["total_asset_turnover"] = _safe_div(p("revenue"), p("total_assets"))
    prev_r["selling_expense_ratio"] = _safe_div(p("selling_expense"), p("revenue"))
    prev_r["admin_expense_ratio"] = _safe_div(p("admin_expense"), p("revenue"))
    prev_r["rd_expense_ratio"] = _safe_div(p("rd_expense"), p("revenue"))
    if p("net_profit") not in (None, 0) and p("deducted_net_profit") is not None:
        prev_r["non_recurring_ratio"] = (p("net_profit") - p("deducted_net_profit")) / p("net_profit")
    else:
        prev_r["non_recurring_ratio"] = None

    changes = {
        "gross_margin": _delta(r["gross_margin"], prev_r.get("gross_margin")),
        "net_margin": _delta(r["net_margin"], prev_r.get("net_margin")),
        "operating_margin": _delta(r["operating_margin"], prev_r.get("operating_margin")),
        "roe": _delta(r["roe"], prev_r.get("roe")),
        "roa": _delta(r["roa"], prev_r.get("roa")),
        "debt_ratio": _delta(r["debt_ratio"], prev_r.get("debt_ratio")),
        "current_ratio": _delta(r["current_ratio"], prev_r.get("current_ratio")),
        "ocf_to_net_profit": _delta(r["ocf_to_net_profit"], prev_r.get("ocf_to_net_profit")),
    }

    # ---------- 杜邦分解（期末口径与平均口径） ----------
    def _dupont(net_margin, asset_turnover, equity_mult):
        if net_margin is None or asset_turnover is None or equity_mult is None:
            return None
        return net_margin * asset_turnover * equity_mult

    dupont = {"ending": None, "average": None}
    if r["net_margin"] is not None and r["total_asset_turnover_ending"] is not None and _safe_div(c("total_assets"), c("equity")):
        dupont["ending"] = {
            "net_margin": r["net_margin"],
            "asset_turnover": r["total_asset_turnover_ending"],
            "equity_multiplier": c("total_assets") / c("equity"),
            "roe_calc": _dupont(r["net_margin"], r["total_asset_turnover_ending"], c("total_assets") / c("equity")),
            "roe_reported": r["roe"],
        }
    if r["net_margin"] is not None and r["total_asset_turnover"] is not None and p("equity") is not None and avg_equity_val(c, p) > 0:
        em = avg_assets / avg_equity_val(c, p)
        dupont["average"] = {
            "net_margin": r["net_margin"],
            "asset_turnover": r["total_asset_turnover"],
            "equity_multiplier": em,
            "roe_calc": _dupont(r["net_margin"], r["total_asset_turnover"], em),
            "roe_reported": r["roe_average"],
        }

    # ---------- 勾稽 / 质量检查 ----------
    checks = []
    flags = []

    def add_flag(level, code, label, message, evidence=None):
        flags.append({"level": level, "code": code, "label": label, "message": message, "evidence": evidence or {}})

    # 1) 资产负债表恒等式
    eq_total = c("total_equity") if c("total_equity") is not None else c("equity")
    eq_basis = "所有者权益合计" if c("total_equity") is not None else "归母所有者权益（可能缺少数股东权益）"
    if c("total_assets") is not None and c("total_liabilities") is not None and eq_total is not None:
        expected = c("total_liabilities") + eq_total
        diff = c("total_assets") - expected
        tol = max(1.0, 0.005 * abs(c("total_assets")))
        ok = abs(diff) <= tol
        checks.append({
            "id": "balance_sheet_identity", "label": "资产 = 负债 + 所有者权益", "status": "pass" if ok else "fail",
            "detail": f"资产 {format_amount(c('total_assets'))}，负债+权益 {format_amount(expected)}，差额 {format_amount(diff)}（容差 {format_amount(tol)}；权益口径：{eq_basis}）。"
                      + ("" if ok else " 差额超出容差：核对是否遗漏少数股东权益、单位换算或科目口径。"),
            "evidence": {"total_assets": c("total_assets"), "total_liabilities": c("total_liabilities"), "equity_used": eq_total, "equity_basis": eq_basis, "difference": diff, "tolerance": tol},
        })
        if not ok:
            add_flag("high", "balance_sheet_mismatch", "资产负债表不平", f"资产与负债+权益差额 {format_amount(diff)}，超过 0.5% 容差；先排查口径/单位再分析。", {"difference": diff})
    else:
        checks.append({"id": "balance_sheet_identity", "label": "资产 = 负债 + 所有者权益", "status": "insufficient", "detail": "缺少总资产/总负债/所有者权益之一，无法勾稽。", "evidence": {}})

    # 2) 毛利率为负（成本 > 收入）
    if r["gross_margin"] is not None:
        ok = r["gross_margin"] > 0
        checks.append({"id": "gross_margin_positive", "label": "毛利率为正（营业成本 < 营业收入）", "status": "pass" if ok else "warn",
                       "detail": f"毛利率 {format_pct(r['gross_margin'])}。" + ("" if ok else " 毛利为负：需核查成本归集、收入确认或价格竞争。"), "evidence": {"gross_margin": r["gross_margin"]}})
        if not ok:
            add_flag("high", "negative_gross_margin", "毛利率为负", "营业成本高于营业收入，主业尚未实现毛利覆盖；核对成本口径并关注可持续经营。", {"gross_margin": r["gross_margin"]})

    # 3) 净现比 / 现金转化
    if c("operating_cash_flow") is not None and c("net_profit") is not None:
        if c("operating_cash_flow") < 0:
            add_flag("high", "negative_ocf", "经营现金流为负", f"经营活动现金流量净额 {format_amount(c('operating_cash_flow'))}；利润的现金含量需结合营运资本与预收/应付变化判断。", {"operating_cash_flow": c("operating_cash_flow")})
        if c("net_profit") > 0:
            ratio = r["ocf_to_net_profit"]
            status = "pass" if ratio is not None and ratio >= 0.8 else "warn"
            checks.append({"id": "cash_conversion", "label": "净现比 ≥ 0.8（利润含金量）", "status": status,
                           "detail": f"经营现金流 {format_amount(c('operating_cash_flow'))}，归母净利润 {format_amount(c('net_profit'))}，净现比 {format_pct(ratio, 1)}。" + ("" if status == "pass" else " 净利润的现金回收偏低，核查应收账款、存货与收入确认。"),
                           "evidence": {"ocf_to_net_profit": ratio}})
            if ratio is not None and ratio < 0.5:
                add_flag("high", "low_cash_conversion", "净现比低于 0.5", f"净现比 {format_pct(ratio, 1)}：利润含金量偏弱，重点核查应收/存货/关联交易与收入确认节奏。", {"ocf_to_net_profit": ratio})
            elif ratio is not None and ratio < 0.8:
                add_flag("medium", "weak_cash_conversion", "净现比低于 0.8", f"净现比 {format_pct(ratio, 1)}：利润的现金回收一般，结合营运资本与季节性判断。", {"ocf_to_net_profit": ratio})
            elif ratio is not None and ratio > 1.5:
                add_flag("info", "high_cash_conversion", "净现比高于 1.5", f"净现比 {format_pct(ratio, 1)}：现金回收高于利润，关注非付现费用、预收款或一次性回款。", {"ocf_to_net_profit": ratio})
        else:
            checks.append({"id": "cash_conversion", "label": "净现比 ≥ 0.8（利润含金量）", "status": "insufficient",
                           "detail": f"归母净利润为负（{format_amount(c('net_profit'))}），净现比不具可比性；改用经营现金流/营收（{format_pct(r['ocf_to_revenue'], 1)}）与现金消耗速度评估。", "evidence": {"ocf_to_revenue": r["ocf_to_revenue"]}})
            add_flag("medium", "negative_net_profit", "归母净利润为负", f"归母净利润 {format_amount(c('net_profit'))}，ROE {format_pct(r['roe'])}；关注亏损原因、持续经营与融资能力。", {"net_profit": c("net_profit")})
        if r["accrual_ratio"] is not None and r["accrual_ratio"] > 0.10 and c("net_profit") > 0:
            add_flag("medium", "high_accruals", "应计利润占比偏高", f"(净利润−经营现金流)/平均总资产 = {format_pct(r['accrual_ratio'], 1)}，超过 10% 的经验警戒线；利润较多依赖应计项目。", {"accrual_ratio": r["accrual_ratio"]})
    else:
        checks.append({"id": "cash_conversion", "label": "净现比 ≥ 0.8（利润含金量）", "status": "insufficient", "detail": "缺少经营现金流或净利润，无法评估利润含金量。", "evidence": {}})

    # 4) 应收账款增速 vs 营收增速
    if growth["accounts_receivable"] is not None and growth["revenue"] is not None:
        gap = growth["accounts_receivable"] - growth["revenue"]
        ok = gap <= 0.15
        checks.append({"id": "receivables_vs_revenue", "label": "应收账款增速未显著快于营收（差距 ≤ 15pp）", "status": "pass" if ok else "warn",
                       "detail": f"应收账款同比 {format_growth(growth['accounts_receivable'])}，营收同比 {format_growth(growth['revenue'])}，差距 {gap * 100:+.1f}pp。" + ("" if ok else " 回款放松或收入确认偏早的信号，核查账龄与坏账准备。"),
                       "evidence": {"ar_growth": growth["accounts_receivable"], "revenue_growth": growth["revenue"], "gap": gap}})
        if not ok:
            add_flag("medium", "receivables_outpace_revenue", "应收账款增速快于营收", f"应收账款同比 {format_growth(growth['accounts_receivable'])}，快于营收 {format_growth(growth['revenue'])} {gap * 100:.1f}pp；关注放宽信用政策、渠道压货与坏账风险。", {"gap": gap})
    else:
        checks.append({"id": "receivables_vs_revenue", "label": "应收账款增速未显著快于营收（差距 ≤ 15pp）", "status": "insufficient", "detail": "缺少本期与上期应收账款或营收，无法比较。", "evidence": {}})

    # 5) 存货增速 vs 营业成本增速
    inv_g = growth["inventory"]
    cost_g = _growth(c("cost_of_sales"), p("cost_of_sales"))
    if inv_g is not None and cost_g is not None:
        gap = inv_g - cost_g
        ok = gap <= 0.15
        checks.append({"id": "inventory_vs_cost", "label": "存货增速未显著快于营业成本（差距 ≤ 15pp）", "status": "pass" if ok else "warn",
                       "detail": f"存货同比 {format_growth(inv_g)}，营业成本同比 {format_growth(cost_g)}，差距 {gap * 100:+.1f}pp。" + ("" if ok else " 关注存货积压、跌价准备与周转放缓。"),
                       "evidence": {"inventory_growth": inv_g, "cost_growth": cost_g, "gap": gap}})
        if not ok:
            add_flag("medium", "inventory_outpaces_cost", "存货增速快于营业成本", f"存货同比 {format_growth(inv_g)}，快于营业成本 {format_growth(cost_g)} {gap * 100:.1f}pp；关注积压、跌价与需求放缓。", {"gap": gap})
    else:
        checks.append({"id": "inventory_vs_cost", "label": "存货增速未显著快于营业成本（差距 ≤ 15pp）", "status": "insufficient", "detail": "缺少本期与上期存货或营业成本，无法比较。", "evidence": {}})

    # 6) 资产负债率
    if r["debt_ratio"] is not None:
        dr = r["debt_ratio"]
        status = "pass" if dr <= 0.6 else ("warn" if dr <= 0.7 else "fail")
        checks.append({"id": "leverage", "label": "资产负债率 ≤ 60%（非金融通用经验值）", "status": status,
                       "detail": f"资产负债率 {format_pct(dr, 1)}，上期 {format_pct(prev_r.get('debt_ratio'), 1)}。" + (" 高于 70%：高杠杆，核查有息负债、期限结构与偿债现金流。" if dr > 0.7 else (" 处于 60%–70%：关注债务成本与再融资。" if dr > 0.6 else "")),
                       "evidence": {"debt_ratio": dr}})
        if dr > 0.7:
            add_flag("high", "high_leverage", "资产负债率高于 70%", f"资产负债率 {format_pct(dr, 1)}；需核查有息负债规模、期限结构、担保与契约限制。", {"debt_ratio": dr})
        elif dr > 0.6:
            add_flag("medium", "elevated_leverage", "资产负债率高于 60%", f"资产负债率 {format_pct(dr, 1)}；结合行业杠杆与债务成本判断。", {"debt_ratio": dr})
        if changes["debt_ratio"] is not None and changes["debt_ratio"] > 0.08:
            add_flag("medium", "leverage_rising", "杠杆明显上升", f"资产负债率较上期上升 {changes['debt_ratio'] * 100:.1f}pp，关注融资用途与偿债压力。", {"change": changes["debt_ratio"]})
    else:
        checks.append({"id": "leverage", "label": "资产负债率 ≤ 60%（非金融通用经验值）", "status": "insufficient", "detail": "缺少总负债或总资产。", "evidence": {}})

    # 7) 流动比率
    if r["current_ratio"] is not None:
        cr = r["current_ratio"]
        ok = cr >= 1.0
        checks.append({"id": "liquidity", "label": "流动比率 ≥ 1.0", "status": "pass" if ok else "warn",
                       "detail": f"流动比率 {format_multiple(cr)}，速动比率 {format_multiple(r['quick_ratio'])}。" + ("" if ok else " 流动资产不足以覆盖流动负债，核查短期偿债缺口与再融资安排。"),
                       "evidence": {"current_ratio": cr, "quick_ratio": r["quick_ratio"]}})
        if not ok:
            add_flag("medium", "weak_liquidity", "流动比率低于 1.0", f"流动比率 {format_multiple(cr)}：流动资产不足以覆盖流动负债，关注短债偿付与经营现金流。", {"current_ratio": cr})
        if c("inventory") is not None and (r["quick_ratio"] is not None) and r["quick_ratio"] < 0.5 and cr >= 1.0:
            add_flag("info", "liquidity_depends_on_inventory", "速动比率偏低", f"速动比率 {format_multiple(r['quick_ratio'])}：流动性较依赖存货变现。", {"quick_ratio": r["quick_ratio"]})
    else:
        checks.append({"id": "liquidity", "label": "流动比率 ≥ 1.0", "status": "insufficient", "detail": "缺少流动资产或流动负债。", "evidence": {}})

    # 8) 利息保障倍数
    if r["interest_coverage"] is not None:
        ic = r["interest_coverage"]
        status = "pass" if ic >= 3 else ("warn" if ic >= 1.5 else "fail")
        checks.append({"id": "interest_coverage", "label": "利息保障倍数 ≥ 3×", "status": status,
                       "detail": f"EBIT {format_amount(c('ebit'))} / 利息费用 {format_amount(c('interest_expense'))} = {format_multiple(ic)}。" + ("" if status == "pass" else " 利息覆盖偏薄，关注利率上行与再融资风险。"),
                       "evidence": {"interest_coverage": ic}})
        if ic < 1.5:
            add_flag("high", "weak_interest_coverage", "利息保障倍数低于 1.5×", f"EBIT 仅覆盖利息 {ic:.1f} 倍，偿债安全边际薄弱。", {"interest_coverage": ic})
        elif ic < 3:
            add_flag("medium", "low_interest_coverage", "利息保障倍数低于 3×", f"EBIT 覆盖利息 {ic:.1f} 倍，关注盈利波动对偿息能力的影响。", {"interest_coverage": ic})
    else:
        checks.append({"id": "interest_coverage", "label": "利息保障倍数 ≥ 3×", "status": "insufficient", "detail": "缺少 EBIT 或利息费用（可通过 raw JSON 的 ebit / interest_expense 补充）。", "evidence": {}})

    # 9) 现金覆盖短期借款
    if c("cash") is not None and c("short_term_debt") is not None and c("short_term_debt") > 0:
        cover = c("cash") / c("short_term_debt")
        if cover < 1.0:
            add_flag("medium", "cash_below_short_debt", "货币资金不足以覆盖短期借款", f"货币资金 {format_amount(c('cash'))}，短期借款 {format_amount(c('short_term_debt'))}，覆盖 {cover:.2f}×；关注短期再融资与受限资金。", {"cover": cover})
    # 10) 资本开支 vs 折旧摊销
    if c("capex") is not None and c("depreciation_amortization") is not None and c("depreciation_amortization") > 0:
        ratio = abs(c("capex")) / c("depreciation_amortization")
        if ratio < 0.8:
            add_flag("info", "capex_below_da", "资本开支低于折旧摊销", f"资本开支为折旧摊销的 {ratio:.2f} 倍；若长期低于 1，关注产能维护、资产老化或收缩战略。", {"capex_to_da": ratio})
    # 11) 毛利率下滑 / 非经常性损益 / 营收下滑
    if changes["gross_margin"] is not None and changes["gross_margin"] < -0.03:
        add_flag("medium", "gross_margin_decline", "毛利率下滑", f"毛利率较上期下降 {abs(changes['gross_margin']) * 100:.1f}pp，需拆解价格、产品结构、成本与产能利用率。", {"change": changes["gross_margin"]})
    if r["non_recurring_ratio"] is not None:
        nrr = r["non_recurring_ratio"]
        if nrr > 0.5:
            add_flag("high", "high_non_recurring", "非经常性损益占比高", f"（归母净利润−扣非净利润）/归母净利润 = {format_pct(nrr, 1)}，利润对非经常性项目依赖高；以扣非口径评估可持续盈利能力。", {"non_recurring_ratio": nrr})
        elif nrr > 0.3:
            add_flag("medium", "elevated_non_recurring", "非经常性损益占比偏高", f"非经常性损益占归母净利润 {format_pct(nrr, 1)}；需列明政府补助、资产处置、公允价值变动等项目。", {"non_recurring_ratio": nrr})
        elif nrr < -0.05:
            add_flag("info", "negative_non_recurring", "非经常性损益为负", f"扣非净利润高于归母净利润（非经常性损益占 {format_pct(nrr, 1)}）；核对一次性损失/减值。", {"non_recurring_ratio": nrr})
    else:
        add_flag("info", "missing_deducted", "缺少扣非净利润", "未提供扣非归母净利润，无法评估非经常性损益占比；建议从年报“扣除非经常性损益后的净利润”补充。", {})
    if growth["revenue"] is not None and growth["revenue"] < -0.10:
        add_flag("medium", "revenue_decline", "营业收入显著下滑", f"营业收入同比 {format_growth(growth['revenue'])}（下滑超过 10%）；结合量价拆分与行业需求判断。", {"growth": growth["revenue"]})
    if growth["revenue"] is not None and growth["net_profit"] is not None and abs(growth["net_profit"] - growth["revenue"]) > 0.30 and c("revenue") and c("net_profit") and c("net_profit") > 0 and p("net_profit") and p("net_profit") > 0:
        add_flag("info", "profit_revenue_divergence", "利润与营收增速背离", f"营收同比 {format_growth(growth['revenue'])}，归母净利润同比 {format_growth(growth['net_profit'])}，背离 {abs(growth['net_profit'] - growth['revenue']) * 100:.1f}pp；检查毛利率、费用率与非经常性损益。", {})

    # ---------- 展示用格式化 ----------
    formatted = {}
    for k in ["revenue", "net_profit", "deducted_net_profit", "operating_cash_flow", "total_assets", "total_liabilities", "equity", "total_equity", "cash", "short_term_debt", "long_term_debt", "ebit", "interest_expense", "capex", "depreciation_amortization", "fcf", "interest_bearing_debt"]:
        formatted[k] = format_amount(r.get(k, c(k)))
    for k in ["gross_margin", "net_margin", "deducted_net_margin", "operating_margin", "roe", "roe_average", "roa", "roa_average", "debt_ratio", "ocf_to_net_profit", "ocf_to_revenue", "accrual_ratio", "selling_expense_ratio", "admin_expense_ratio", "rd_expense_ratio", "non_recurring_ratio", "capex_to_ocf"]:
        formatted[k] = format_pct(r.get(k))
    for k in ["current_ratio", "quick_ratio", "cash_to_current_liabilities", "debt_to_equity"]:
        formatted[k] = format_multiple(r.get(k))
    for k in ["ar_turnover", "inventory_turnover", "total_asset_turnover", "total_asset_turnover_ending"]:
        formatted[k] = format_multiple(r.get(k), "次")
    formatted["ar_days"] = format_days(r.get("ar_days"))
    formatted["inventory_days"] = format_days(r.get("inventory_days"))
    formatted["interest_coverage"] = format_multiple(r.get("interest_coverage"))
    for k, v in growth.items():
        formatted["growth_" + k] = format_growth(v)
    for k, v in changes.items():
        formatted["change_" + k] = format_pp(v)
    # 上期展示值
    formatted_prev = {}
    for k in ["gross_margin", "net_margin", "deducted_net_margin", "operating_margin", "roe", "roa", "debt_ratio", "ocf_to_net_profit", "ocf_to_revenue", "non_recurring_ratio", "selling_expense_ratio", "admin_expense_ratio", "rd_expense_ratio"]:
        formatted_prev[k] = format_pct(prev_r.get(k))
    for k in ["ar_turnover", "inventory_turnover", "total_asset_turnover"]:
        formatted_prev[k] = format_multiple(prev_r.get(k), "次")
    for k in ["current_ratio", "quick_ratio", "cash_to_current_liabilities", "debt_to_equity", "interest_coverage"]:
        formatted_prev[k] = format_multiple(prev_r.get(k))
    formatted_prev["ar_days"] = format_days(prev_r.get("ar_days"))
    formatted_prev["inventory_days"] = format_days(prev_r.get("inventory_days"))
    # 上期金额（用于 FCF 等派生展示）
    prev_fcf = (p("operating_cash_flow") - abs(p("capex"))) if p("operating_cash_flow") is not None and p("capex") is not None else None
    formatted_prev["fcf"] = format_amount(prev_fcf)
    formatted_prev["operating_cash_flow"] = format_amount(p("operating_cash_flow"))

    # ---------- 报告模板占位符 ----------
    tpl = {
        "COMPANY_NAME": meta["company_name"],
        "YEAR": meta["report_year"] or "N/A",
        "REPORT_DATE": meta["report_date"] or "N/A",
        "DATA_SOURCE": meta["source_file"] or "用户提供",
        "CURRENCY_UNIT": f"{meta['currency']}（金额已换算为元）",
        "REVENUE": format_amount(c("revenue")),
        "REVENUE_GROWTH": format_growth(growth["revenue"]),
        "REVENUE_GROWTH_CLASS": _cls(growth["revenue"], True),
        "NET_PROFIT": format_amount(c("net_profit")),
        "NET_PROFIT_GROWTH": format_growth(growth["net_profit"]),
        "NET_PROFIT_GROWTH_CLASS": _cls(growth["net_profit"], True),
        "DEDUCTED_NET_PROFIT": format_amount(c("deducted_net_profit")),
        "DEDUCTED_GROWTH": format_growth(growth["deducted_net_profit"]),
        "DEDUCTED_GROWTH_CLASS": _cls(growth["deducted_net_profit"], True),
        "GROSS_MARGIN": format_pct(r["gross_margin"]),
        "GROSS_MARGIN_CHANGE": format_pp(changes["gross_margin"]),
        "GROSS_MARGIN_CHANGE_CLASS": _cls(changes["gross_margin"], True),
        "NET_MARGIN": format_pct(r["net_margin"]),
        "NET_MARGIN_CHANGE": format_pp(changes["net_margin"]),
        "NET_MARGIN_CHANGE_CLASS": _cls(changes["net_margin"], True),
        "ROE": format_pct(r["roe"]),
        "ROE_CHANGE": format_pp(changes["roe"]),
        "ROE_CHANGE_CLASS": _cls(changes["roe"], True),
        "ROA": format_pct(r["roa"]),
        "ROA_CHANGE": format_pp(changes["roa"]),
        "ROA_CHANGE_CLASS": _cls(changes["roa"], True),
        "DEBT_RATIO": format_pct(r["debt_ratio"]),
        "DEBT_RATIO_CHANGE": format_pp(changes["debt_ratio"]),
        "DEBT_RATIO_CHANGE_CLASS": _cls(changes["debt_ratio"], False),
        "OPERATING_CASH_FLOW": format_amount(c("operating_cash_flow")),
        "OCF_TO_NP": format_pct(r["ocf_to_net_profit"], 1),
        "OCF_TO_REVENUE": format_pct(r["ocf_to_revenue"], 1),
        "CURRENT_RATIO": format_multiple(r["current_ratio"]),
        "QUICK_RATIO": format_multiple(r["quick_ratio"]),
        "AR_DAYS": format_days(r["ar_days"]),
        "INVENTORY_DAYS": format_days(r["inventory_days"]),
        "ASSET_TURNOVER": format_multiple(r["total_asset_turnover"], "次"),
        "INTEREST_COVERAGE": format_multiple(r["interest_coverage"]),
    }

    return {
        "meta": meta,
        "raw": {"current": cur, "previous": prev},
        "ratios": r,
        "previous_ratios": prev_r,
        "growth": growth,
        "changes": changes,
        "dupont": dupont,
        "formatted": formatted,
        "formatted_previous": formatted_prev,
        "checks": checks,
        "flags": flags,
        "summary": {
            "grade": "high_risk" if any(f["level"] == "high" for f in flags) else ("watch" if any(f["level"] == "medium" for f in flags) else "normal"),
            "high_flags": [f["code"] for f in flags if f["level"] == "high"],
            "medium_flags": [f["code"] for f in flags if f["level"] == "medium"],
            "info_flags": [f["code"] for f in flags if f["level"] == "info"],
            "failed_or_warn_checks": [c["id"] for c in checks if c["status"] in ("warn", "fail")],
        },
        "template_fields": tpl,
    }


def avg_equity_val(c, p):
    eq = c("equity")
    peq = p("equity")
    if eq is not None and peq is not None:
        return (eq + peq) / 2.0
    return eq if eq is not None else 0.0


def load_raw(path):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ValueError(f"输入文件不存在: {path}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"输入 JSON 解析失败: {exc}")
    return raw


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="计算财务比率、三表勾稽与现金流质量检查，输出 JSON（含报告模板字段）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 calculate_ratios.py extracted.json --output ratios.json\n"
            "  python3 extract_financials.py report.md -o extracted.json && python3 calculate_ratios.py extracted.json -o ratios.json\n"
            "金额字段默认单位为元；raw 顶层可写 \"amount_unit\": \"万元\" 自动换算。\n"
        ),
    )
    parser.add_argument("input", nargs="?", help="raw 财务数据 JSON（或 --input）")
    parser.add_argument("--input", "-i", dest="input_opt", help="raw 财务数据 JSON 路径")
    parser.add_argument("--output", "-o", help="输出 JSON 路径；缺省打印到 stdout")
    args = parser.parse_args(argv)
    src = args.input or args.input_opt
    if not src:
        parser.error("需要提供 raw JSON 路径")
    try:
        raw = load_raw(src)
        result = compute_ratios(raw)
    except ValueError as exc:
        print(f"[calculate_ratios] 错误: {exc}", file=sys.stderr)
        return EXIT_INPUT
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        if out.parent and str(out.parent) not in ("", "."):
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        summary = {"status": "ok", "output": str(out), "grade": result["summary"]["grade"], "high_flags": result["summary"]["high_flags"], "medium_flags": result["summary"]["medium_flags"], "checks": {c["id"]: c["status"] for c in result["checks"]}, "generated_on": date.today().isoformat()}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(text)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""DCF / 反向 DCF / 敏感性 / 情景估值计算器（纯标准库）。

用法:
  python3 dcf_model.py model.json [--output valuation.json] [--md valuation.md]

输入 JSON 的关键字段（完整示例见 references/valuation-modeling.md）:
{
  "company_name": "示例公司", "currency": "CNY", "valuation_date": "2024-12-31",
  "projection": {
    "years": [2025, 2026, 2027, 2028, 2029],
    "revenue": [...], "ebit": [...]            # 或 "ebit_margin": [...]（按营收比例）
    "tax_rate": 0.25,                          # 或逐年数组
    "da": [...], "capex": [...], "nwc_change": [...],   # 营运资本增加=现金流出（正数）
    "fcff": [...]                              # 可选：直接给定 FCFF 时优先使用
  },
  "wacc": {"risk_free":0.022,"beta":1.0,"erp":0.06,"size_premium":0.0,"other_premium":0.0,
           "cost_of_debt":0.045,"tax_rate":0.25,"equity_weight":0.8,"debt_weight":0.2}
           # 或 {"value": 0.09} 直接给定
  "terminal": {"method":"gordon","growth":0.025,"mid_year":true}   # 或 "method":"exit","exit_multiple":8.5
  "bridge": {"cash":..., "non_operating_assets":..., "debt":..., "lease_liabilities":...,
             "preferred":..., "minority_interest":..., "diluted_shares":...},
  "market": {"share_price": 12.5},             # 可选；用于上行空间与反向 DCF
  "sensitivity": {"wacc_deltas":[-0.01,0,0.01], "growth_deltas":[-0.01,0,0.01], "exit_deltas":[-1,0,1]},
  "scenarios": {"bull": {"wacc_delta":-0.005,"growth_delta":0.005}, "bear": {...}}
}

口径:
  * FCFF = EBIT × (1 − 税率) + 折旧摊销 − 资本开支 − 营运资本增加。
  * 默认年中折现（指数 0.5, 1.5, ...）；终值位于第 N 年末，按 (N − 0.5) 折现。
  * Gordon 终值 = FCFF_N × (1 + g) / (WACC − g)，要求 WACC > g。
  * 退出倍数终值 = EBITDA_N × 退出倍数，EBITDA_N = EBIT_N + D&A_N。
  * 股权价值 = EV + 现金 + 非经营资产 − 有息债务 − 租赁负债 − 优先股 − 少数股东权益；每股 = 股权价值 / 稀释股数。
  * 反向 DCF: 锁定当前股价，反解隐含永续增长率、隐含 WACC（Gordon）与隐含退出倍数。
  * 所有输出为未舍入浮点数；报告展示时再保留 2 位小数。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2

# 统一 UTF-8 输出（Windows 控制台默认 GBK 时避免中文乱码/报错）
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass


class ModelError(ValueError):
    """模型输入/口径错误。"""


def req_num(d, key, ctx=""):
    if not isinstance(d, dict) or key not in d or d[key] is None:
        raise ModelError(f"缺少必需字段: {ctx}{key}")
    try:
        return float(d[key])
    except (TypeError, ValueError):
        raise ModelError(f"字段 {ctx}{key} 必须是数值，当前为 {d[key]!r}")


def opt_num(d, key, default=0.0, ctx=""):
    if not isinstance(d, dict) or d.get(key) is None:
        return default
    try:
        return float(d[key])
    except (TypeError, ValueError):
        raise ModelError(f"字段 {ctx}{key} 必须是数值，当前为 {d[key]!r}")


def as_list(v, n, name, default=None):
    """把标量或列表展开成长度 n 的 list。"""
    if v is None:
        if default is None:
            raise ModelError(f"缺少必需字段: {name}")
        return [default] * n
    if isinstance(v, (int, float)):
        return [float(v)] * n
    if isinstance(v, list):
        if len(v) != n:
            raise ModelError(f"{name} 长度 {len(v)} 与预测年数 {n} 不一致")
        out = []
        for i, x in enumerate(v):
            if x is None:
                out.append(None)
            else:
                try:
                    out.append(float(x))
                except (TypeError, ValueError):
                    raise ModelError(f"{name}[{i}] 必须是数值，当前为 {x!r}")
        return out
    raise ModelError(f"{name} 必须是数值或数组")


def compute_wacc(cfg):
    """返回 WACC 明细；cfg 可显式给 value 或由 CAPM 分项计算。"""
    if not isinstance(cfg, dict) or not cfg:
        raise ModelError("缺少 wacc 配置（value 或 CAPM 分项）")
    if cfg.get("value") is not None:
        w = float(cfg["value"])
        if not (0 < w < 1.5):
            raise ModelError(f"wacc.value={w} 不合理（应在 0–1.5 之间）")
        return {"mode": "explicit", "wacc": w, "warnings": ["WACC 为直接给定值，未做分项校验；请在报告中列明依据。"]}
    rf = req_num(cfg, "risk_free", "wacc.")
    beta = req_num(cfg, "beta", "wacc.")
    erp = req_num(cfg, "erp", "wacc.")
    size_p = opt_num(cfg, "size_premium", 0.0, "wacc.")
    other_p = opt_num(cfg, "other_premium", 0.0, "wacc.")
    kd = req_num(cfg, "cost_of_debt", "wacc.")
    tax = req_num(cfg, "tax_rate", "wacc.")
    if not (0 <= tax <= 1):
        raise ModelError(f"wacc.tax_rate={tax} 应在 0–1 之间")
    if "equity_weight" in cfg or "debt_weight" in cfg:
        we = req_num(cfg, "equity_weight", "wacc.")
        wd = opt_num(cfg, "debt_weight", 1.0 - we, "wacc.")
    elif cfg.get("market_equity") is not None and cfg.get("market_debt") is not None:
        me = float(cfg["market_equity"])
        md = float(cfg["market_debt"])
        if me + md <= 0:
            raise ModelError("wacc.market_equity + market_debt 必须为正")
        we, wd = me / (me + md), md / (me + md)
    else:
        raise ModelError("wacc 需要 equity_weight/debt_weight，或 market_equity/market_debt，或 value")
    if abs(we + wd - 1.0) > 0.02:
        raise ModelError(f"wacc 权重之和 {we + wd:.4f} 不等于 1（equity_weight={we}, debt_weight={wd}）")
    total_w = we + wd
    we, wd = we / total_w, wd / total_w
    ke = rf + beta * erp + size_p + other_p
    kd_at = kd * (1.0 - tax)
    wacc = we * ke + wd * kd_at
    if not (0 < wacc < 1.5):
        raise ModelError(f"计算的 WACC={wacc:.4f} 不合理，请检查 CAPM 输入")
    warnings = []
    if beta < 0 or beta > 3:
        warnings.append(f"beta={beta} 超出常见区间 [0, 3]，请说明依据。")
    if erp <= 0:
        warnings.append("股权风险溢价 erp <= 0，请核对。")
    return {
        "mode": "capm",
        "risk_free": rf, "beta": beta, "erp": erp, "size_premium": size_p, "other_premium": other_p,
        "cost_of_equity": ke, "cost_of_debt": kd, "tax_rate": tax, "after_tax_cost_of_debt": kd_at,
        "equity_weight": we, "debt_weight": wd, "wacc": wacc, "warnings": warnings,
    }


def prepare_projection(proj):
    if not isinstance(proj, dict):
        raise ModelError("缺少 projection 配置")
    years = proj.get("years")
    if not isinstance(years, list) or not years:
        raise ModelError("projection.years 必须是非空数组")
    n = len(years)
    explicit_fcff = proj.get("fcff") is not None
    revenue = None if proj.get("revenue") is None else as_list(proj["revenue"], n, "projection.revenue")
    ebit = None
    if proj.get("ebit") is not None:
        ebit = as_list(proj["ebit"], n, "projection.ebit")
    elif proj.get("ebit_margin") is not None:
        margin = as_list(proj["ebit_margin"], n, "projection.ebit_margin")
        if revenue is None:
            raise ModelError("使用 ebit_margin 时必须同时提供 revenue")
        ebit = [None if (revenue[i] is None or margin[i] is None) else revenue[i] * margin[i] for i in range(n)]
    tax = as_list(proj.get("tax_rate"), n, "projection.tax_rate")
    for i, t in enumerate(tax):
        if t is None or not (0 <= t <= 1):
            raise ModelError(f"projection.tax_rate[{i}]={t} 应在 0–1 之间")
    da = as_list(proj.get("da"), n, "projection.da", default=0.0)
    capex = as_list(proj.get("capex"), n, "projection.capex", default=0.0)
    nwc = as_list(proj.get("nwc_change"), n, "projection.nwc_change", default=0.0)
    for name, arr in (("da", da), ("capex", capex), ("nwc_change", nwc)):
        if any(x is None for x in arr):
            raise ModelError(f"projection.{name} 不能包含 null")
    if explicit_fcff:
        fcff = as_list(proj["fcff"], n, "projection.fcff")
        if any(x is None for x in fcff):
            raise ModelError("projection.fcff 不能包含 null")
    else:
        if ebit is None:
            raise ModelError("projection 需要 ebit / ebit_margin / fcff 之一")
        if any(x is None for x in ebit):
            raise ModelError("projection.ebit 不能包含 null（计算 FCFF 所需）")
        fcff = [ebit[i] * (1 - tax[i]) + da[i] - capex[i] - nwc[i] for i in range(n)]
    rows = []
    for i in range(n):
        nopat = None if ebit is None or ebit[i] is None else ebit[i] * (1 - tax[i])
        rows.append({
            "year": years[i], "revenue": None if revenue is None else revenue[i],
            "ebit": None if ebit is None else ebit[i], "tax_rate": tax[i], "nopat": nopat,
            "da": da[i], "capex": capex[i], "nwc_change": nwc[i], "fcff": fcff[i],
        })
    return {"years": years, "n": n, "rows": rows, "explicit_fcff": explicit_fcff}


class DcfEngine:
    def __init__(self, model):
        if not isinstance(model, dict):
            raise ModelError("模型输入必须是 JSON 对象")
        self.model = model
        self.proj = prepare_projection(model.get("projection"))
        self.wacc_detail = compute_wacc(model.get("wacc"))
        self.wacc = self.wacc_detail["wacc"]
        term = model.get("terminal") or {}
        self.method = str(term.get("method", "gordon")).lower()
        if self.method not in ("gordon", "exit"):
            raise ModelError("terminal.method 仅支持 gordon / exit")
        self.mid_year = bool(term.get("mid_year", True))
        self.growth = None if term.get("growth") is None else float(term["growth"])
        self.exit_multiple = None if term.get("exit_multiple") is None else float(term["exit_multiple"])
        if self.method == "gordon":
            if self.growth is None:
                raise ModelError("Gordon 终值法需要 terminal.growth")
            if not (-1 < self.growth < 1):
                raise ModelError(f"terminal.growth={self.growth} 不合理")
        if self.method == "exit" and (self.exit_multiple is None or self.exit_multiple <= 0):
            raise ModelError("退出倍数法需要 terminal.exit_multiple > 0")
        bridge = model.get("bridge")
        if not isinstance(bridge, dict):
            raise ModelError("缺少 bridge 配置（现金、债务、稀释股数等）")
        self.bridge = {
            "cash": opt_num(bridge, "cash", 0.0, "bridge."),
            "non_operating_assets": opt_num(bridge, "non_operating_assets", 0.0, "bridge."),
            "debt": opt_num(bridge, "debt", 0.0, "bridge."),
            "lease_liabilities": opt_num(bridge, "lease_liabilities", 0.0, "bridge."),
            "preferred": opt_num(bridge, "preferred", 0.0, "bridge."),
            "minority_interest": opt_num(bridge, "minority_interest", 0.0, "bridge."),
        }
        self.shares = req_num(bridge, "diluted_shares", "bridge.")
        if self.shares <= 0:
            raise ModelError("bridge.diluted_shares 必须为正数（单位：股）")
        market = model.get("market") or {}
        self.price = None
        if market.get("share_price") is not None:
            self.price = float(market["share_price"])
            if self.price <= 0:
                raise ModelError("market.share_price 必须为正数")
        self.warnings = list(self.wacc_detail.get("warnings", []))
        self._base_cache = None

    def _periods(self, n):
        return [i + 0.5 for i in range(n)] if self.mid_year else [float(i + 1) for i in range(n)]

    def _terminal_exp(self, n):
        return n - 0.5 if self.mid_year else float(n)

    def run(self, wacc=None, growth=None, exit_multiple=None, method=None):
        """按给定参数完整重算 DCF；返回明细 dict。"""
        w = self.wacc if wacc is None else float(wacc)
        g = self.growth if growth is None else float(growth)
        m = self.method if method is None else str(method).lower()
        x = self.exit_multiple if exit_multiple is None else float(exit_multiple)
        n = self.proj["n"]
        periods = self._periods(n)
        pv_fcff = 0.0
        rows_out = []
        for i, row in enumerate(self.proj["rows"]):
            df = 1.0 / ((1.0 + w) ** periods[i])
            pv = row["fcff"] * df
            pv_fcff += pv
            r2 = dict(row)
            r2.update({"discount_period": periods[i], "discount_factor": df, "pv": pv})
            rows_out.append(r2)
        last = self.proj["rows"][-1]
        ebitda_n = None
        if last["ebit"] is not None:
            ebitda_n = last["ebit"] + (last["da"] or 0.0)
        if m == "gordon":
            if not (w > g):
                raise ModelError(f"WACC({w:.4f}) 必须大于永续增长率 g({g:.4f})，否则终值无经济意义")
            tv = last["fcff"] * (1.0 + g) / (w - g)
            implied_mult = (tv / ebitda_n) if ebitda_n not in (None, 0) else None
            tv_method = "gordon"
        else:
            if x is None or x <= 0:
                raise ModelError("退出倍数法需要正的 exit_multiple")
            if ebitda_n is None:
                raise ModelError("退出倍数法需要最后一年的 EBIT（用于计算 EBITDA_N）")
            tv = x * ebitda_n
            implied_mult = x
            tv_method = "exit"
        tv_exp = self._terminal_exp(n)
        tv_df = 1.0 / ((1.0 + w) ** tv_exp)
        pv_tv = tv * tv_df
        ev = pv_fcff + pv_tv
        b = self.bridge
        equity_value = ev + b["cash"] + b["non_operating_assets"] - b["debt"] - b["lease_liabilities"] - b["preferred"] - b["minority_interest"]
        per_share = equity_value / self.shares
        upside = None if self.price is None else (per_share / self.price - 1.0)
        return {
            "wacc": w, "growth": g if m == "gordon" else None, "exit_multiple": x if m == "exit" else None,
            "terminal_method": tv_method, "mid_year": self.mid_year,
            "projection": rows_out, "pv_fcff": pv_fcff, "fcff_sum": sum(r["fcff"] for r in self.proj["rows"]),
            "terminal_value": tv, "terminal_discount_period": tv_exp, "terminal_discount_factor": tv_df, "pv_terminal": pv_tv,
            "enterprise_value": ev, "pv_terminal_pct": (pv_tv / ev) if ev else None,
            "ebitda_terminal": ebitda_n, "implied_exit_multiple": implied_mult,
            "bridge": dict(b), "equity_value": equity_value, "diluted_shares": self.shares,
            "value_per_share": per_share, "current_price": self.price, "upside": upside,
        }

    def base(self):
        if self._base_cache is None:
            self._base_cache = self.run()
        return copy.deepcopy(self._base_cache)

    def sensitivity(self):
        sens = self.model.get("sensitivity") or {}
        wd = sens.get("wacc_deltas", [-0.01, 0.0, 0.01])
        gd = sens.get("growth_deltas", [-0.01, 0.0, 0.01])
        ed = sens.get("exit_deltas", [-1.0, 0.0, 1.0])
        if not isinstance(wd, list) or not wd or not isinstance(gd, list) or not gd:
            raise ModelError("sensitivity.wacc_deltas / growth_deltas 必须是非空数组")
        out = {}
        base = self.base()
        waccs = [self.wacc + float(d) for d in wd]
        if self.method == "gordon":
            growths = [self.growth + float(d) for d in gd]
            matrix = []
            for w in waccs:
                row = []
                for g in growths:
                    if w <= g + 1e-9 or w <= 0:
                        row.append(None)
                    else:
                        row.append(self.run(wacc=w, growth=g)["value_per_share"])
                matrix.append(row)
            out["wacc_growth"] = {"wacc_values": waccs, "growth_values": growths, "values": matrix, "unit": "每股价值"}
        else:
            if not isinstance(ed, list) or not ed:
                raise ModelError("sensitivity.exit_deltas 必须是非空数组")
            mults = [self.exit_multiple + float(d) for d in ed]
            matrix = []
            for w in waccs:
                row = []
                for x in mults:
                    if w <= 0 or x <= 0:
                        row.append(None)
                    else:
                        row.append(self.run(wacc=w, exit_multiple=x)["value_per_share"])
                matrix.append(row)
            out["wacc_exit"] = {"wacc_values": waccs, "exit_multiple_values": mults, "values": matrix, "unit": "每股价值"}
        return out

    def reverse(self):
        """锁定当前股价，反解隐含增长率 / WACC / 退出倍数。"""
        if self.price is None:
            return {"available": False, "note": "未提供 market.share_price，无法反解"}
        target_equity = self.price * self.shares
        b = self.bridge
        target_ev = target_equity - b["cash"] - b["non_operating_assets"] + b["debt"] + b["lease_liabilities"] + b["preferred"] + b["minority_interest"]
        n = self.proj["n"]
        tv_exp = self._terminal_exp(n)
        tv_df = 1.0 / ((1.0 + self.wacc) ** tv_exp) if self.wacc > 0 else 1.0
        res = {"available": True, "target_share_price": self.price, "target_enterprise_value": target_ev}

        def ev_for(w=None, g=None, x=None, method=None):
            d = self.run(wacc=w, growth=g, exit_multiple=x, method=method)
            return d["enterprise_value"]

        # 隐含退出倍数（用基准 WACC 折现）
        last = self.proj["rows"][-1]
        ebitda_n = None
        if last["ebit"] is not None:
            ebitda_n = last["ebit"] + (last["da"] or 0.0)
        r0 = self.base()
        pv_fcff_base = r0["pv_fcff"]
        if ebitda_n:
            tv_needed = (target_ev - pv_fcff_base) / tv_df
            res["implied_exit_multiple"] = tv_needed / ebitda_n
            res["implied_exit_multiple_note"] = "按基准 WACC 与年中折现约定，反解退出 EBITDA 倍数"
        else:
            res["implied_exit_multiple"] = None

        # 隐含永续增长率（仅 Gordon 终值口径；基准为退出倍数法时不反解 g）
        w_base = self.wacc
        lo, hi = -0.95, w_base - 1e-4
        if self.method != "gordon":
            res["implied_growth"] = None
            res["implied_growth_note"] = "基准终值法为退出倍数法，未反解 Gordon 永续增长率；可参考隐含 WACC 与隐含退出倍数"
        else:
            try:
                f_lo = ev_for(g=lo) - target_ev
                f_hi = ev_for(g=hi) - target_ev
                if f_lo <= 0 <= f_hi or f_lo >= 0 >= f_hi:
                    a, bnd = lo, hi
                    for _ in range(200):
                        mid = (a + bnd) / 2.0
                        fm = ev_for(g=mid) - target_ev
                        if (fm > 0) == (f_hi > 0):
                            bnd = mid
                        else:
                            a = mid
                    res["implied_growth"] = (a + bnd) / 2.0
                    res["implied_growth_note"] = "Gordon 永续增长口径，基准 WACC 与其他输入不变"
                else:
                    res["implied_growth"] = None
                    res["implied_growth_note"] = "当前股价隐含企业价值超出可解区间（g∈(-95%, WACC)），无法用 Gordon 模型解释"
            except ModelError as exc:
                res["implied_growth"] = None
                res["implied_growth_note"] = f"反解失败: {exc}"

        # 隐含 WACC（基准终值法；Gordon 时 g 固定为基准 g）
        m = self.method
        w_lo = max((self.growth if m == "gordon" else 0.0) + 5e-4, 1e-4)
        w_hi = 1.5
        try:
            def ev_w(w):
                return ev_for(w=w, g=self.growth if m == "gordon" else None, x=self.exit_multiple if m == "exit" else None)
            f_lo = ev_w(w_lo) - target_ev
            f_hi = ev_w(w_hi) - target_ev
            if f_lo >= 0 >= f_hi:
                a, bnd = w_lo, w_hi
                for _ in range(200):
                    mid = (a + bnd) / 2.0
                    fm = ev_w(mid) - target_ev
                    if fm >= 0:
                        a = mid
                    else:
                        bnd = mid
                res["implied_wacc"] = (a + bnd) / 2.0
                res["implied_wacc_note"] = "保持基准现金流与终值假设不变，反解使每股价值等于现价的 WACC"
            else:
                res["implied_wacc"] = None
                res["implied_wacc_note"] = "当前股价超出 WACC∈(g, 150%) 的可解区间，无法反解"
        except ModelError as exc:
            res["implied_wacc"] = None
            res["implied_wacc_note"] = f"反解失败: {exc}"
        return res

    def scenarios(self):
        cfg = self.model.get("scenarios")
        if not isinstance(cfg, dict) or not cfg:
            return {}
        out = {}
        for name, sc in cfg.items():
            if not isinstance(sc, dict):
                raise ModelError(f"scenarios.{name} 必须是对象")
            w = self.wacc + float(sc.get("wacc_delta", 0.0))
            if sc.get("wacc") is not None:
                w = float(sc["wacc"])
            if self.method == "gordon":
                g = self.growth + float(sc.get("growth_delta", 0.0))
                if sc.get("growth") is not None:
                    g = float(sc["growth"])
                d = self.run(wacc=w, growth=g)
            else:
                x = self.exit_multiple + float(sc.get("exit_multiple_delta", 0.0))
                if sc.get("exit_multiple") is not None:
                    x = float(sc["exit_multiple"])
                d = self.run(wacc=w, exit_multiple=x)
            out[name] = {
                "label": sc.get("label", name),
                "wacc": d["wacc"], "growth": d["growth"], "exit_multiple": d["exit_multiple"],
                "enterprise_value": d["enterprise_value"], "equity_value": d["equity_value"],
                "value_per_share": d["value_per_share"],
                "upside": (d["value_per_share"] / self.price - 1.0) if self.price else None,
            }
        return out


def compute_valuation(model):
    eng = DcfEngine(model)
    base = eng.base()
    sensitivity = eng.sensitivity()
    reverse = eng.reverse()
    scenarios = eng.scenarios()
    checks = []
    # 口径检查
    checks.append({"id": "wacc_gt_growth", "label": "WACC > 永续增长率 g", "status": "pass", "detail": f"WACC {base['wacc']*100:.2f}% > g {base['growth']*100:.2f}%" if eng.method == "gordon" else "退出倍数法不适用 g 约束（TV 由退出倍数决定）"})
    share = base["pv_terminal_pct"]
    if share is not None:
        if share > 0.85:
            checks.append({"id": "terminal_share", "label": "终值占企业价值比例", "status": "warn", "detail": f"终值现值占 EV {share*100:.1f}%（>85%）：估值高度依赖永续假设，请扩大敏感性区间并说明依据。"})
            eng.warnings.append("终值占企业价值比例超过 85%，估值对永续假设高度敏感。")
        elif share > 0.75:
            checks.append({"id": "terminal_share", "label": "终值占企业价值比例", "status": "warn", "detail": f"终值现值占 EV {share*100:.1f}%（>75%）：关注永续增长率/退出倍数与再投资假设。"})
            eng.warnings.append("终值占企业价值比例超过 75%，关注永续假设。")
        else:
            checks.append({"id": "terminal_share", "label": "终值占企业价值比例", "status": "pass", "detail": f"终值现值占 EV {share*100:.1f}%。"})
    # 资本开支 vs 折旧（末年）
    last = eng.proj["rows"][-1]
    if last["capex"] is not None and last["da"] is not None and last["da"] > 0 and last["capex"] < 0.8 * last["da"]:
        eng.warnings.append("末年资本开支低于折旧摊销的 80%：长期可能难以维持现有产能/增长，需说明理由。")
        checks.append({"id": "steady_state_reinvestment", "label": "稳态再投资假设", "status": "warn", "detail": "末年资本开支 < 折旧摊销 × 0.8；若 g > 0 却低再投资，增长率可能不可持续。"})
    else:
        checks.append({"id": "steady_state_reinvestment", "label": "稳态再投资假设", "status": "pass", "detail": "末年资本开支与折旧摊销关系未见明显异常（仍需结合 g/ROIC≈再投资率判断）。"})
    if base["upside"] is not None:
        checks.append({"id": "price_position", "label": "相对现价的空间", "status": "info", "detail": f"每股价值 {base['value_per_share']:.2f} vs 现价 {base['current_price']:.2f}，上行空间 {base['upside']*100:+.1f}%。"})
    out = {
        "company_name": model.get("company_name") or "",
        "currency": model.get("currency") or "CNY",
        "valuation_date": model.get("valuation_date"),
        "wacc_detail": eng.wacc_detail,
        "base": base,
        "sensitivity": sensitivity,
        "reverse": reverse,
        "scenarios": scenarios,
        "checks": checks,
        "warnings": eng.warnings,
    }
    return out


def _fmt_money(v):
    if v is None:
        return "N/A"
    a = abs(v)
    if a >= 1e8:
        return f"{v/1e8:,.2f} 亿"
    if a >= 1e4:
        return f"{v/1e4:,.2f} 万"
    return f"{v:,.2f}"


def render_md(result):
    b = result["base"]
    cur = result.get("currency") or ""
    lines = []
    lines.append(f"# 估值摘要：{result.get('company_name') or '目标公司'}")
    lines.append("")
    lines.append(f"- 估值基准日：{result.get('valuation_date') or 'N/A'}；币种：{cur}；金额展示单位：{cur}（亿/万，按数值自动缩放）")
    wd = result["wacc_detail"]
    if wd.get("mode") == "capm":
        lines.append(f"- WACC：{wd['wacc']*100:.2f}%（股权成本 {wd['cost_of_equity']*100:.2f}%，税后债务成本 {wd['after_tax_cost_of_debt']*100:.2f}%，权重 E {wd['equity_weight']*100:.1f}% / D {wd['debt_weight']*100:.1f}%）")
    else:
        lines.append(f"- WACC：{wd['wacc']*100:.2f}%（直接给定）")
    lines.append(f"- 折现约定：{'年中折现（0.5, 1.5, …）' if b['mid_year'] else '年末折现（1, 2, …）'}；终值按第 {b['terminal_discount_period']:.1f} 年折现")
    lines.append("")
    lines.append("## 一、预测期自由现金流（FCFF）")
    lines.append("")
    lines.append("| 项目 | " + " | ".join(str(r["year"]) for r in b["projection"]) + " |")
    lines.append("|---|" + "---|" * len(b["projection"]))
    def row(label, key, pct=False):
        cells = []
        for r in b["projection"]:
            v = r.get(key)
            if v is None:
                cells.append("N/A")
            elif pct:
                cells.append(f"{v*100:.2f}%")
            else:
                cells.append(_fmt_money(v))
        return "| " + label + " | " + " | ".join(cells) + " |"
    lines.append(row("营业收入", "revenue"))
    lines.append(row("EBIT", "ebit"))
    lines.append(row("减：所得税（有效税率）", "tax_rate", pct=True))
    lines.append(row("NOPAT", "nopat"))
    lines.append(row("加：折旧摊销", "da"))
    lines.append(row("减：资本开支", "capex"))
    lines.append(row("减：营运资本增加", "nwc_change"))
    lines.append(row("FCFF", "fcff"))
    lines.append(row("折现因子", "discount_factor"))
    lines.append(row("FCFF 现值", "pv"))
    lines.append("")
    lines.append("## 二、企业价值 → 股权价值 → 每股价值")
    lines.append("")
    lines.append("| 项目 | 金额 |")
    lines.append("|---|---|")
    lines.append(f"| 预测期 FCFF 现值合计 | {_fmt_money(b['pv_fcff'])} |")
    if b["terminal_method"] == "gordon":
        lines.append(f"| 终值（Gordon，g={b['growth']*100:.2f}%） | {_fmt_money(b['terminal_value'])} |")
    else:
        lines.append(f"| 终值（退出倍数 {b['exit_multiple']:.1f}× × EBITDA_N） | {_fmt_money(b['terminal_value'])} |")
    lines.append(f"| 终值现值（占比 {b['pv_terminal_pct']*100:.1f}%） | {_fmt_money(b['pv_terminal'])} |")
    lines.append(f"| **企业价值 EV** | **{_fmt_money(b['enterprise_value'])}** |")
    br = b["bridge"]
    lines.append(f"| 加：现金 | {_fmt_money(br['cash'])} |")
    lines.append(f"| 加：非经营资产 | {_fmt_money(br['non_operating_assets'])} |")
    lines.append(f"| 减：有息债务 | {_fmt_money(br['debt'])} |")
    lines.append(f"| 减：租赁负债 | {_fmt_money(br['lease_liabilities'])} |")
    lines.append(f"| 减：优先股 | {_fmt_money(br['preferred'])} |")
    lines.append(f"| 减：少数股东权益 | {_fmt_money(br['minority_interest'])} |")
    lines.append(f"| **股权价值** | **{_fmt_money(b['equity_value'])}** |")
    lines.append(f"| 稀释股数 | {b['diluted_shares']:,.0f} |")
    lines.append(f"| **每股价值** | **{b['value_per_share']:.2f}** |")
    if b["current_price"] is not None:
        lines.append(f"| 当前股价 | {b['current_price']:.2f}（上行空间 {b['upside']*100:+.1f}%） |")
    if b.get("implied_exit_multiple") is not None:
        lines.append(f"| 隐含退出倍数（终值 / EBITDA_N） | {b['implied_exit_multiple']:.2f}× |")
    lines.append("")
    sens = result["sensitivity"]
    for key, label in (("wacc_growth", "WACC × 永续增长率 g（每股价值）"), ("wacc_exit", "WACC × 退出倍数（每股价值）")):
        if key not in sens:
            continue
        s = sens[key]
        lines.append(f"## 三、敏感性分析：{label}")
        lines.append("")
        if key == "wacc_growth":
            head = "WACC \\ g | " + " | ".join(f"{g*100:.2f}%" for g in s["growth_values"])
        else:
            head = "WACC \\ 退出倍数 | " + " | ".join(f"{x:.1f}×" for x in s["exit_multiple_values"])
        lines.append("| " + head + " |")
        lines.append("|---|" + "---|" * len(s["values"][0]))
        for w, row in zip(s["wacc_values"], s["values"]):
            lines.append("| " + f"{w*100:.2f}% | " + " | ".join("N/A" if v is None else f"{v:.2f}" for v in row) + " |")
        lines.append("")
    rev = result["reverse"]
    lines.append("## 四、反向 DCF（锁定当前股价）")
    lines.append("")
    if not rev.get("available"):
        lines.append(rev.get("note", "未提供当前股价，未做反向测算。"))
    else:
        lines.append(f"- 当前股价：{rev['target_share_price']:.2f}；隐含企业价值：{_fmt_money(rev['target_enterprise_value'])}")
        if rev.get("implied_growth") is not None:
            lines.append(f"- 隐含永续增长率 g：{rev['implied_growth']*100:.2f}%")
        else:
            lines.append(f"- 隐含永续增长率 g：不可解（{rev.get('implied_growth_note','')}）")
        if rev.get("implied_wacc") is not None:
            lines.append(f"- 隐含 WACC：{rev['implied_wacc']*100:.2f}%")
        else:
            lines.append(f"- 隐含 WACC：不可解（{rev.get('implied_wacc_note','')}）")
        if rev.get("implied_exit_multiple") is not None:
            lines.append(f"- 隐含退出倍数（终值 / EBITDA_N）：{rev['implied_exit_multiple']:.2f}×")
        lines.append("")
    sc = result.get("scenarios") or {}
    if sc:
        lines.append("## 五、情景估值")
        lines.append("")
        lines.append("| 情景 | WACC | 终值参数 | 企业价值 | 股权价值 | 每股价值 | 相对现价 |")
        lines.append("|---|---|---|---|---|---|---|")
        for name, s in sc.items():
            term = f"g={s['growth']*100:.2f}%" if s.get("growth") is not None else f"退出倍数 {s['exit_multiple']:.1f}×"
            up = "N/A" if s.get("upside") is None else f"{s['upside']*100:+.1f}%"
            lines.append(f"| {s['label']} | {s['wacc']*100:.2f}% | {term} | {_fmt_money(s['enterprise_value'])} | {_fmt_money(s['equity_value'])} | {s['value_per_share']:.2f} | {up} |")
        lines.append("")
    lines.append("## 六、校验与提示")
    lines.append("")
    for c in result["checks"]:
        lines.append(f"- [{c['status']}] {c['label']}：{c['detail']}")
    for w in result.get("warnings", []):
        lines.append(f"- 提示：{w}")
    lines.append("")
    lines.append("> 本模型为确定性测算，不构成投资建议。所有假设应由使用者核对、注明来源与失效条件。")
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="DCF / 反向 DCF / 敏感性 / 情景估值计算器（纯标准库，无网络）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 dcf_model.py dcf_input.json --output valuation.json --md valuation.md\n"
            "输入 schema 见脚本顶部 docstring 与 references/valuation-modeling.md。\n"
        ),
    )
    parser.add_argument("input", nargs="?", help="模型输入 JSON")
    parser.add_argument("--input", "-i", dest="input_opt", help="模型输入 JSON（与位置参数二选一）")
    parser.add_argument("--output", "-o", help="估值结果 JSON 路径；缺省打印到 stdout")
    parser.add_argument("--md", help="估值摘要 Markdown 输出路径（可选）")
    args = parser.parse_args(argv)
    src = args.input or args.input_opt
    if not src:
        parser.error("需要提供模型输入 JSON")
    try:
        model = json.loads(Path(src).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        print(f"[dcf_model] 错误: 输入文件不存在: {src}", file=sys.stderr)
        return EXIT_INPUT
    except json.JSONDecodeError as exc:
        print(f"[dcf_model] 错误: JSON 解析失败: {exc}", file=sys.stderr)
        return EXIT_INPUT
    try:
        result = compute_valuation(model)
    except ModelError as exc:
        print(f"[dcf_model] 错误: {exc}", file=sys.stderr)
        return EXIT_INPUT
    md = render_md(result)
    if args.output:
        out = Path(args.output)
        if out.parent and str(out.parent) not in ("", "."):
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        b = result["base"]
        summary = {"status": "ok", "output": str(out), "value_per_share": round(b["value_per_share"], 4), "enterprise_value": round(b["enterprise_value"], 4), "wacc": round(b["wacc"], 6), "pv_terminal_pct": None if b["pv_terminal_pct"] is None else round(b["pv_terminal_pct"], 4), "upside": None if b["upside"] is None else round(b["upside"], 4), "warnings": result["warnings"]}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.md:
        md_out = Path(args.md)
        if md_out.parent and str(md_out.parent) not in ("", "."):
            md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(md, encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

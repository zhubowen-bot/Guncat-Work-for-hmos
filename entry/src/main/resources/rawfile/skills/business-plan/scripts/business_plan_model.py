#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""商业计划测算 CLI：TAM/SAM/SOM、单位经济、3-5 年财务预测、融资缺口与敏感性（仅标准库）。

用法示例：
  python3 business_plan_model.py --input plan.json --format markdown --output plan_model.md
  python3 business_plan_model.py --input plan.json --format json --output plan_model.json

输入为 JSON 假设文件（字段见 assets/sample_assumptions.json 与 references/financial-assumptions.md）。
输出为确定性测算结果，不是预测保证；所有假设可编辑、可复算。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from pathlib import Path

SCHEMA_VERSION = "1.0"
MIN_YEARS = 3
MAX_YEARS = 5
DEFAULT_YEARS = 3
EVIDENCE_LEVELS = ("fact", "estimate", "assumption")
EVIDENCE_LABELS = {
    "fact": "事实/公开数据",
    "estimate": "估算/第三方预测",
    "assumption": "团队假设",
    "unspecified": "未标注",
}
DISCLAIMER = (
    "本结果是基于输入假设的机械测算，不是对未来业绩的预测或保证，也不构成投资、融资或估值建议。"
    "假设改变，结果随之改变；交付商业计划书时必须同时披露关键假设、依据等级、失效条件与敏感性区间。"
)
DEFAULT_SENSITIVITY = {
    "revenue": 0.10,
    "gross_margin": 0.05,
    "opex": 0.10,
    "new_customers": 0.20,
    "churn_pp": 0.05,
}
TOP_LEVEL_KEYS = {
    "meta",
    "market",
    "unit_economics",
    "revenue",
    "costs",
    "working_capital",
    "capex",
    "da",
    "tax_rate",
    "starting_cash",
    "minimum_cash",
    "financing",
    "sensitivity",
}


class InputError(ValueError):
    """输入假设不合法，向用户输出可读错误。"""


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def _fail(path: str, message: str) -> InputError:
    return InputError(f"{path}: {message}")


# ---------------------------------------------------------------------------
# 输入校验与规范化
# ---------------------------------------------------------------------------

def _mapping(value: object, path: str, *, required: bool = True) -> dict:
    if value is None:
        if required:
            raise _fail(path, "缺少必填对象")
        return {}
    if not isinstance(value, dict):
        raise _fail(path, "必须是 JSON 对象")
    return value


def _check_keys(mapping: dict, allowed: set, path: str) -> None:
    unknown = sorted(str(key) for key in mapping if key not in allowed)
    if unknown:
        allowed_text = ", ".join(sorted(allowed))
        raise _fail(path, f"包含未知字段 {', '.join(unknown)}；允许的字段：{allowed_text}")


def _num(
    value: object,
    path: str,
    *,
    gt: float | None = None,
    ge: float | None = None,
    lt: float | None = None,
    le: float | None = None,
) -> float:
    if value is None:
        raise _fail(path, "缺少必填数字")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(path, f"必须是数字，当前为 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise _fail(path, "必须是有限数字")
    if gt is not None and not number > gt:
        raise _fail(path, f"必须大于 {gt}，当前为 {number}")
    if ge is not None and not number >= ge:
        raise _fail(path, f"必须大于等于 {ge}，当前为 {number}")
    if lt is not None and not number < lt:
        raise _fail(path, f"必须小于 {lt}，当前为 {number}")
    if le is not None and not number <= le:
        raise _fail(path, f"必须小于等于 {le}，当前为 {number}")
    return number


def _int(value: object, path: str, *, ge: int | None = None, le: int | None = None) -> int:
    if value is None:
        raise _fail(path, "缺少必填整数")
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(path, f"必须是整数，当前为 {value!r}")
    if ge is not None and value < ge:
        raise _fail(path, f"必须大于等于 {ge}，当前为 {value}")
    if le is not None and value > le:
        raise _fail(path, f"必须小于等于 {le}，当前为 {value}")
    return value


def _optional_int(value: object, path: str, *, ge: int | None = None, le: int | None = None) -> int | None:
    if value is None:
        return None
    return _int(value, path, ge=ge, le=le)


def _text(value: object, path: str) -> str:
    if value is None:
        raise _fail(path, "缺少必填文本")
    if not isinstance(value, str) or not value.strip():
        raise _fail(path, "必须是非空字符串")
    return value.strip()


def _optional_text(value: object, path: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _fail(path, "必须是字符串")
    return value.strip() or None


def _num_list(value: object, years: int, path: str, *, ge: float | None = None, gt: float | None = None) -> list[float]:
    """接受单个数字（按年展开）或长度等于测算年数的列表。"""
    if isinstance(value, list):
        if len(value) != years:
            raise _fail(path, f"列表长度必须等于测算年数 {years}，当前为 {len(value)}")
        return [_num(item, f"{path}[{index}]", ge=ge, gt=gt) for index, item in enumerate(value)]
    if value is None:
        raise _fail(path, "缺少必填数字或数字列表")
    return [_num(value, path, ge=ge, gt=gt) for _index in range(years)]


def _evidence(value: object, path: str) -> str:
    if value is None:
        return "unspecified"
    if not isinstance(value, str) or value not in EVIDENCE_LEVELS:
        raise _fail(path, "必须是 fact / estimate / assumption 之一")
    return value


def normalize_input(raw: object) -> tuple[dict, list[str]]:
    """校验输入 JSON 并返回 (规范化假设, 默认值使用记录)。"""
    if not isinstance(raw, dict):
        raise InputError("输入根节点必须是 JSON 对象（{...}）")
    _check_keys(raw, TOP_LEVEL_KEYS, "$")
    defaults: list[str] = []

    # ---- meta ----
    meta_raw = _mapping(raw.get("meta"), "meta")
    _check_keys(meta_raw, {"project", "currency", "unit", "start_year", "years", "as_of", "notes"}, "meta")
    project = _text(meta_raw.get("project"), "meta.project")
    currency = _text(meta_raw.get("currency"), "meta.currency")
    unit = _text(meta_raw.get("unit"), "meta.unit")
    start_year = _int(meta_raw.get("start_year"), "meta.start_year", ge=1900, le=2200)
    if "years" in meta_raw:
        years = _int(meta_raw["years"], "meta.years", ge=MIN_YEARS, le=MAX_YEARS)
    else:
        years = DEFAULT_YEARS
        defaults.append(f"meta.years 未提供，默认按 {DEFAULT_YEARS} 年测算")
    meta = {
        "project": project,
        "currency": currency,
        "unit": unit,
        "start_year": start_year,
        "years": years,
        "as_of": _optional_text(meta_raw.get("as_of"), "meta.as_of"),
        "notes": _optional_text(meta_raw.get("notes"), "meta.notes"),
    }

    # ---- unit_economics ----
    ue_raw = _mapping(raw.get("unit_economics"), "unit_economics")
    _check_keys(
        ue_raw,
        {"arpu_annual", "gross_margin", "cac", "annual_churn_rate", "targets", "notes"},
        "unit_economics",
    )
    arpu = _num(ue_raw.get("arpu_annual"), "unit_economics.arpu_annual", gt=0)
    gross_margin = _num(ue_raw.get("gross_margin"), "unit_economics.gross_margin", gt=0, lt=1)
    cac = _num(ue_raw.get("cac"), "unit_economics.cac", gt=0)
    churn = _num(ue_raw.get("annual_churn_rate"), "unit_economics.annual_churn_rate", gt=0, lt=1)
    targets_raw = _mapping(ue_raw.get("targets"), "unit_economics.targets", required=False)
    _check_keys(targets_raw, {"ltv_to_cac_min", "cac_payback_months_max"}, "unit_economics.targets")
    if "ltv_to_cac_min" in targets_raw:
        ltv_target = _num(targets_raw["ltv_to_cac_min"], "unit_economics.targets.ltv_to_cac_min", gt=0)
    else:
        ltv_target = 3.0
        defaults.append("unit_economics.targets.ltv_to_cac_min 未提供，默认参考值 3.0（经验门槛，可按行业调整）")
    if "cac_payback_months_max" in targets_raw:
        payback_target = _num(
            targets_raw["cac_payback_months_max"], "unit_economics.targets.cac_payback_months_max", gt=0
        )
    else:
        payback_target = 18.0
        defaults.append("unit_economics.targets.cac_payback_months_max 未提供，默认参考值 18 个月（经验门槛，可按行业调整）")
    unit_economics = {
        "arpu_annual": arpu,
        "gross_margin": gross_margin,
        "cac": cac,
        "annual_churn_rate": churn,
        "targets": {"ltv_to_cac_min": ltv_target, "cac_payback_months_max": payback_target},
        "notes": _optional_text(ue_raw.get("notes"), "unit_economics.notes"),
    }

    # ---- revenue ----
    rev_raw = _mapping(raw.get("revenue"), "revenue")
    mode = rev_raw.get("mode")
    if mode not in ("customers", "direct"):
        raise _fail("revenue.mode", "必须是 customers 或 direct")
    if mode == "customers":
        _check_keys(rev_raw, {"mode", "starting_customers", "new_customers", "notes"}, "revenue")
        revenue = {
            "mode": "customers",
            "starting_customers": _num(rev_raw.get("starting_customers"), "revenue.starting_customers", ge=0),
            "new_customers": _num_list(rev_raw.get("new_customers"), years, "revenue.new_customers", ge=0),
            "notes": _optional_text(rev_raw.get("notes"), "revenue.notes"),
        }
    else:
        _check_keys(rev_raw, {"mode", "revenue_path", "notes"}, "revenue")
        revenue = {
            "mode": "direct",
            "revenue_path": _num_list(rev_raw.get("revenue_path"), years, "revenue.revenue_path", ge=0),
            "notes": _optional_text(rev_raw.get("notes"), "revenue.notes"),
        }

    # ---- costs ----
    costs_raw = _mapping(raw.get("costs"), "costs")
    _check_keys(costs_raw, {"opex"}, "costs")
    opex_raw = _mapping(costs_raw.get("opex"), "costs.opex")
    if not opex_raw:
        raise _fail("costs.opex", "至少需要一个费用科目（如 rd / sales_marketing / ga）")
    opex: dict[str, list[float]] = {}
    for name, value in opex_raw.items():
        key = str(name).strip()
        if not key:
            raise _fail("costs.opex", "费用科目名不能为空")
        opex[key] = _num_list(value, years, f"costs.opex.{key}", ge=0)
    costs = {"opex": opex}

    # ---- working_capital ----
    wc_raw = _mapping(raw.get("working_capital"), "working_capital", required=False)
    _check_keys(wc_raw, {"receivable_days", "inventory_days", "payable_days", "starting_nwc"}, "working_capital")

    def _wc_number(key: str, default: float, **kwargs) -> float:
        if key in wc_raw:
            return _num(wc_raw[key], f"working_capital.{key}", **kwargs)
        defaults.append(f"working_capital.{key} 未提供，默认 {default:g}")
        return default

    working_capital = {
        "receivable_days": _wc_number("receivable_days", 0.0, ge=0),
        "inventory_days": _wc_number("inventory_days", 0.0, ge=0),
        "payable_days": _wc_number("payable_days", 0.0, ge=0),
        "starting_nwc": _wc_number("starting_nwc", 0.0),
    }

    # ---- capex / da ----
    if "capex" in raw:
        capex = _num_list(raw["capex"], years, "capex", ge=0)
    else:
        capex = [0.0] * years
        defaults.append("capex 未提供，默认各年均为 0")
    if "da" in raw:
        da = _num_list(raw["da"], years, "da", ge=0)
    else:
        da = [0.0] * years
        defaults.append("da 未提供，默认各年均为 0")

    # ---- tax / cash ----
    tax_rate = _num(raw.get("tax_rate"), "tax_rate", ge=0, le=1)
    starting_cash = _num(raw.get("starting_cash"), "starting_cash", ge=0)
    minimum_cash = _num(raw.get("minimum_cash"), "minimum_cash", ge=0)

    # ---- financing ----
    fin_raw = _mapping(raw.get("financing"), "financing", required=False)
    _check_keys(fin_raw, {"planned_equity"}, "financing")
    if "planned_equity" in fin_raw:
        planned_equity = _num_list(fin_raw["planned_equity"], years, "financing.planned_equity", ge=0)
    else:
        planned_equity = [0.0] * years
        defaults.append("financing.planned_equity 未提供，默认各年计划股权融资均为 0")
    financing = {"planned_equity": planned_equity}

    # ---- sensitivity ----
    sens_raw = _mapping(raw.get("sensitivity"), "sensitivity", required=False)
    _check_keys(sens_raw, set(DEFAULT_SENSITIVITY), "sensitivity")
    sensitivity: dict[str, float] = {}
    for key, default in DEFAULT_SENSITIVITY.items():
        if key in sens_raw:
            sensitivity[key] = _num(sens_raw[key], f"sensitivity.{key}", gt=0)
        else:
            sensitivity[key] = default
            if mode == "direct" and key in ("new_customers", "churn_pp"):
                continue  # 直接模式不使用客户数/流失率敏感性，不记为默认值
            if key in ("gross_margin", "churn_pp"):
                step_text = f"±{default * 100:g}pp"
            else:
                step_text = f"±{default * 100:g}%"
            defaults.append(f"sensitivity.{key} 未提供，默认 {step_text}")
    if gross_margin - sensitivity["gross_margin"] <= 0 or gross_margin + sensitivity["gross_margin"] >= 1:
        raise _fail(
            "sensitivity.gross_margin",
            f"与 unit_economics.gross_margin={gross_margin:g} 组合后毛利率会超出 (0,1)，请调小该步长",
        )
    if mode == "customers" and (
        churn - sensitivity["churn_pp"] <= 0 or churn + sensitivity["churn_pp"] >= 1
    ):
        raise _fail(
            "sensitivity.churn_pp",
            f"与 unit_economics.annual_churn_rate={churn:g} 组合后流失率会超出 (0,1)，请调小该步长",
        )

    # ---- market（可选） ----
    market = None
    market_raw = raw.get("market")
    if market_raw is not None:
        market_map = _mapping(market_raw, "market")
        _check_keys(market_map, {"tolerance", "tam", "sam", "som", "bottom_up_sam"}, "market")
        if "tolerance" in market_map:
            tolerance = _num(market_map["tolerance"], "market.tolerance", gt=0, lt=1)
        else:
            tolerance = 0.20
            defaults.append("market.tolerance 未提供，交叉验证容差默认 20%")

        tam_raw = _mapping(market_map.get("tam"), "market.tam")
        _check_keys(
            tam_raw,
            {"total_market_value", "segment_share", "source", "year", "evidence", "notes"},
            "market.tam",
        )
        tam = {
            "total_market_value": _num(tam_raw.get("total_market_value"), "market.tam.total_market_value", gt=0),
            "segment_share": _num(tam_raw.get("segment_share"), "market.tam.segment_share", gt=0, le=1),
            "source": _text(tam_raw.get("source"), "market.tam.source"),
            "year": _optional_int(tam_raw.get("year"), "market.tam.year", ge=1900, le=2200),
            "evidence": _evidence(tam_raw.get("evidence"), "market.tam.evidence"),
            "notes": _optional_text(tam_raw.get("notes"), "market.tam.notes"),
        }

        sam_raw = _mapping(market_map.get("sam"), "market.sam")
        _check_keys(sam_raw, {"geo_share", "served_share", "source", "year", "evidence", "notes"}, "market.sam")
        sam = {
            "geo_share": _num(sam_raw.get("geo_share"), "market.sam.geo_share", gt=0, le=1),
            "served_share": _num(sam_raw.get("served_share"), "market.sam.served_share", gt=0, le=1),
            "source": _text(sam_raw.get("source"), "market.sam.source"),
            "year": _optional_int(sam_raw.get("year"), "market.sam.year", ge=1900, le=2200),
            "evidence": _evidence(sam_raw.get("evidence"), "market.sam.evidence"),
            "notes": _optional_text(sam_raw.get("notes"), "market.sam.notes"),
        }

        som_raw = _mapping(market_map.get("som"), "market.som")
        _check_keys(som_raw, {"share_of_sam", "bottom_up", "source", "year", "evidence", "notes"}, "market.som")
        share_of_sam = None
        if "share_of_sam" in som_raw:
            share_of_sam = _num(som_raw["share_of_sam"], "market.som.share_of_sam", gt=0, le=1)
        bottom_up_som = None
        if "bottom_up" in som_raw:
            bu_raw = _mapping(som_raw["bottom_up"], "market.som.bottom_up")
            _check_keys(
                bu_raw,
                {"target_customers", "penetration_rate", "annual_revenue_per_customer"},
                "market.som.bottom_up",
            )
            bottom_up_som = {
                "target_customers": _num(bu_raw.get("target_customers"), "market.som.bottom_up.target_customers", gt=0),
                "penetration_rate": _num(
                    bu_raw.get("penetration_rate"), "market.som.bottom_up.penetration_rate", gt=0, le=1
                ),
                "annual_revenue_per_customer": _num(
                    bu_raw.get("annual_revenue_per_customer"),
                    "market.som.bottom_up.annual_revenue_per_customer",
                    gt=0,
                ),
            }
        if share_of_sam is None and bottom_up_som is None:
            raise _fail("market.som", "至少提供 share_of_sam 或 bottom_up 之一")
        som = {
            "share_of_sam": share_of_sam,
            "bottom_up": bottom_up_som,
            "source": _text(som_raw.get("source"), "market.som.source"),
            "year": _optional_int(som_raw.get("year"), "market.som.year", ge=1900, le=2200),
            "evidence": _evidence(som_raw.get("evidence"), "market.som.evidence"),
            "notes": _optional_text(som_raw.get("notes"), "market.som.notes"),
        }

        bottom_up_sam = None
        if "bottom_up_sam" in market_map and market_map["bottom_up_sam"] is not None:
            bs_raw = _mapping(market_map["bottom_up_sam"], "market.bottom_up_sam")
            _check_keys(
                bs_raw,
                {"target_customers", "attach_rate", "annual_revenue_per_customer", "source", "year", "evidence", "notes"},
                "market.bottom_up_sam",
            )
            bottom_up_sam = {
                "target_customers": _num(bs_raw.get("target_customers"), "market.bottom_up_sam.target_customers", gt=0),
                "attach_rate": _num(bs_raw.get("attach_rate"), "market.bottom_up_sam.attach_rate", gt=0, le=1),
                "annual_revenue_per_customer": _num(
                    bs_raw.get("annual_revenue_per_customer"),
                    "market.bottom_up_sam.annual_revenue_per_customer",
                    gt=0,
                ),
                "source": _text(bs_raw.get("source"), "market.bottom_up_sam.source"),
                "year": _optional_int(bs_raw.get("year"), "market.bottom_up_sam.year", ge=1900, le=2200),
                "evidence": _evidence(bs_raw.get("evidence"), "market.bottom_up_sam.evidence"),
                "notes": _optional_text(bs_raw.get("notes"), "market.bottom_up_sam.notes"),
            }
        market = {
            "tolerance": tolerance,
            "tam": tam,
            "sam": sam,
            "som": som,
            "bottom_up_sam": bottom_up_sam,
        }

    spec = {
        "meta": meta,
        "market": market,
        "unit_economics": unit_economics,
        "revenue": revenue,
        "costs": costs,
        "working_capital": working_capital,
        "capex": capex,
        "da": da,
        "tax_rate": tax_rate,
        "starting_cash": starting_cash,
        "minimum_cash": minimum_cash,
        "financing": financing,
        "sensitivity": sensitivity,
    }
    return spec, defaults


# ---------------------------------------------------------------------------
# 核心计算
# ---------------------------------------------------------------------------

def compute_market(market: dict) -> dict:
    tolerance = market["tolerance"]
    tam_s = market["tam"]
    sam_s = market["sam"]
    som_s = market["som"]
    tam_value = tam_s["total_market_value"] * tam_s["segment_share"]
    sam_value = tam_value * sam_s["geo_share"] * sam_s["served_share"]

    bottom_up_som_s = som_s["bottom_up"]
    bottom_up_som_value = None
    if bottom_up_som_s is not None:
        bottom_up_som_value = (
            bottom_up_som_s["target_customers"]
            * bottom_up_som_s["penetration_rate"]
            * bottom_up_som_s["annual_revenue_per_customer"]
        )
    share_of_sam = som_s["share_of_sam"]
    if share_of_sam is not None:
        som_value = sam_value * share_of_sam
        som_method = "share_of_sam"
    else:
        som_value = bottom_up_som_value
        som_method = "bottom_up"

    checks: list[dict] = []
    bottom_up_sam = None
    bu_sam_s = market["bottom_up_sam"]
    if bu_sam_s is not None:
        bu_sam_value = (
            bu_sam_s["target_customers"]
            * bu_sam_s["attach_rate"]
            * bu_sam_s["annual_revenue_per_customer"]
        )
        diff = (bu_sam_value - sam_value) / sam_value
        status = "ok" if abs(diff) <= tolerance else "attention"
        bottom_up_sam = {
            "value": bu_sam_value,
            "target_customers": bu_sam_s["target_customers"],
            "attach_rate": bu_sam_s["attach_rate"],
            "annual_revenue_per_customer": bu_sam_s["annual_revenue_per_customer"],
            "source": bu_sam_s["source"],
            "year": bu_sam_s["year"],
            "evidence": bu_sam_s["evidence"],
            "notes": bu_sam_s["notes"],
        }
        checks.append(
            {
                "check": "sam_top_down_vs_bottom_up",
                "title": "SAM：自上而下 vs 自下而上",
                "primary": sam_value,
                "alternative": bu_sam_value,
                "diff_pct": diff,
                "tolerance_pct": tolerance,
                "status": status,
                "note": (
                    f"自下而上 SAM 与自上而下 SAM 相差 {diff * 100:+.1f}%；"
                    f"容差 ±{tolerance * 100:.0f}%。超过容差时应核对客户数、客单价或份额口径，而不是取平均掩盖差异。"
                ),
            }
        )

    if share_of_sam is not None and bottom_up_som_value is not None:
        diff = (bottom_up_som_value - som_value) / som_value
        status = "ok" if abs(diff) <= tolerance else "attention"
        checks.append(
            {
                "check": "som_share_vs_bottom_up",
                "title": "SOM：份额法 vs 自下而上",
                "primary": som_value,
                "alternative": bottom_up_som_value,
                "diff_pct": diff,
                "tolerance_pct": tolerance,
                "status": status,
                "note": (
                    f"自下而上 SOM 与份额法 SOM 相差 {diff * 100:+.1f}%；"
                    f"容差 ±{tolerance * 100:.0f}%。差异过大说明可获得份额与客户获取假设不一致。"
                ),
            }
        )

    if som_value > sam_value + 1e-9:
        checks.append(
            {
                "check": "som_le_sam",
                "title": "SOM 不应超过 SAM",
                "primary": som_value,
                "alternative": sam_value,
                "diff_pct": None,
                "tolerance_pct": tolerance,
                "status": "attention",
                "note": "SOM 高于 SAM，说明可获得份额或自下而上假设与 SAM 口径冲突，需要复核。",
            }
        )

    return {
        "tolerance": tolerance,
        "tam": {
            "value": tam_value,
            "total_market_value": tam_s["total_market_value"],
            "segment_share": tam_s["segment_share"],
            "source": tam_s["source"],
            "year": tam_s["year"],
            "evidence": tam_s["evidence"],
            "notes": tam_s["notes"],
        },
        "sam": {
            "value": sam_value,
            "geo_share": sam_s["geo_share"],
            "served_share": sam_s["served_share"],
            "source": sam_s["source"],
            "year": sam_s["year"],
            "evidence": sam_s["evidence"],
            "notes": sam_s["notes"],
        },
        "som": {
            "value": som_value,
            "method": som_method,
            "share_of_sam": share_of_sam,
            "computed_share_of_sam": som_value / sam_value if sam_value > 0 else None,
            "bottom_up": bottom_up_som_s,
            "bottom_up_value": bottom_up_som_value,
            "source": som_s["source"],
            "year": som_s["year"],
            "evidence": som_s["evidence"],
            "notes": som_s["notes"],
        },
        "bottom_up_sam": bottom_up_sam,
        "checks": checks,
    }


def compute_unit_economics(spec: dict) -> dict:
    ue = spec["unit_economics"]
    arpu = ue["arpu_annual"]
    gm = ue["gross_margin"]
    cac = ue["cac"]
    churn = ue["annual_churn_rate"]
    targets = ue["targets"]

    annual_gp_per_customer = arpu * gm
    average_lifetime_years = 1.0 / churn
    ltv = annual_gp_per_customer / churn
    ltv_to_cac = ltv / cac
    payback_months = cac / (annual_gp_per_customer / 12.0)

    checks = [
        {
            "metric": "ltv_to_cac",
            "label": "LTV / CAC",
            "value": ltv_to_cac,
            "threshold_value": targets["ltv_to_cac_min"],
            "threshold": f">= {targets['ltv_to_cac_min']:g}x",
            "status": "ok" if ltv_to_cac >= targets["ltv_to_cac_min"] else "attention",
            "note": "经验参考门槛，行业、客单价与增长阶段不同会显著变化；不能替代回款周期与现金流判断。",
        },
        {
            "metric": "cac_payback_months",
            "label": "CAC 回收期（月）",
            "value": payback_months,
            "threshold_value": targets["cac_payback_months_max"],
            "threshold": f"<= {targets['cac_payback_months_max']:g} 个月",
            "status": "ok" if payback_months <= targets["cac_payback_months_max"] else "attention",
            "note": "经验参考门槛，需结合回款账期、现金储备与毛利结构判断。",
        },
    ]
    return {
        "inputs": {"arpu_annual": arpu, "gross_margin": gm, "cac": cac, "annual_churn_rate": churn},
        "targets": targets,
        "derived": {
            "annual_gross_profit_per_customer": annual_gp_per_customer,
            "average_lifetime_years": average_lifetime_years,
            "ltv": ltv,
            "ltv_to_cac": ltv_to_cac,
            "cac_payback_months": payback_months,
        },
        "checks": checks,
        "formula": "LTV = 年 ARPU × 毛利率 ÷ 年流失率；CAC 回收期 = CAC ÷（年 ARPU × 毛利率 ÷ 12）。",
        "note": "单位经济为简化稳态口径：假设毛利率、年流失率与 ARPU 不变，不含扩张收入、折现、流失曲线变化与获客成本分期。",
    }


def compute_core(spec: dict) -> dict:
    meta = spec["meta"]
    years = meta["years"]
    ue = spec["unit_economics"]
    arpu = ue["arpu_annual"]
    gm = ue["gross_margin"]
    churn = ue["annual_churn_rate"]
    rev_spec = spec["revenue"]

    customers: list[dict] | None
    revenue: list[float]
    if rev_spec["mode"] == "customers":
        customers = []
        revenue = []
        begin = rev_spec["starting_customers"]
        for index in range(years):
            churned = begin * churn
            new = rev_spec["new_customers"][index]
            end = begin - churned + new
            average = (begin + end) / 2.0
            customers.append(
                {"begin": begin, "churned": churned, "new": new, "end": end, "average": average}
            )
            revenue.append(average * arpu)
            begin = end
    else:
        customers = None
        revenue = list(rev_spec["revenue_path"])

    revenue_growth: list[float | None] = []
    for index, value in enumerate(revenue):
        if index == 0 or revenue[index - 1] <= 0:
            revenue_growth.append(None)
        else:
            revenue_growth.append((value - revenue[index - 1]) / revenue[index - 1])

    cogs = [value * (1.0 - gm) for value in revenue]
    gross_profit = [revenue[i] - cogs[i] for i in range(years)]
    gross_margin_series = [gross_profit[i] / revenue[i] if revenue[i] > 0 else None for i in range(years)]

    opex = spec["costs"]["opex"]
    total_opex = [sum(opex[name][i] for name in opex) for i in range(years)]
    ebitda = [gross_profit[i] - total_opex[i] for i in range(years)]
    ebitda_margin = [ebitda[i] / revenue[i] if revenue[i] > 0 else None for i in range(years)]
    da = list(spec["da"])
    ebit = [ebitda[i] - da[i] for i in range(years)]

    tax_rate = spec["tax_rate"]
    taxable_income: list[float] = []
    taxes: list[float] = []
    net_income: list[float] = []
    loss_carryforward_end: list[float] = []
    loss_cf = 0.0
    for value in ebit:
        if value > 0:
            offset = min(loss_cf, value)
            taxable = value - offset
            loss_cf -= offset
            tax = taxable * tax_rate
        else:
            taxable = 0.0
            tax = 0.0
            loss_cf += -value
        taxable_income.append(taxable)
        taxes.append(tax)
        net_income.append(value - tax)
        loss_carryforward_end.append(loss_cf)

    wc = spec["working_capital"]
    receivables = [value * wc["receivable_days"] / 365.0 for value in revenue]
    inventory = [value * wc["inventory_days"] / 365.0 for value in cogs]
    payables = [value * wc["payable_days"] / 365.0 for value in cogs]
    nwc = [receivables[i] + inventory[i] - payables[i] for i in range(years)]
    delta_nwc: list[float] = []
    previous_nwc = wc["starting_nwc"]
    for value in nwc:
        delta_nwc.append(value - previous_nwc)
        previous_nwc = value

    cfo = [net_income[i] + da[i] - delta_nwc[i] for i in range(years)]
    capex = list(spec["capex"])
    fcf = [cfo[i] - capex[i] for i in range(years)]

    starting_cash = spec["starting_cash"]
    minimum_cash = spec["minimum_cash"]
    planned_equity = list(spec["financing"]["planned_equity"])
    cash_before_planned: list[float] = []
    cash_after_planned: list[float] = []
    funding_gap: list[float] = []
    ending_cash: list[float] = []
    previous_cash = starting_cash
    for index in range(years):
        before = previous_cash + fcf[index]
        after = before + planned_equity[index]
        gap = max(0.0, minimum_cash - after)
        end = after + gap
        cash_before_planned.append(before)
        cash_after_planned.append(after)
        funding_gap.append(gap)
        ending_cash.append(end)
        previous_cash = end
    planned_equity_total = sum(planned_equity)
    cumulative_funding_gap = sum(funding_gap)

    financing = {
        "starting_cash": starting_cash,
        "minimum_cash": minimum_cash,
        "planned_equity": planned_equity,
        "planned_equity_total": planned_equity_total,
        "cash_before_planned_financing": cash_before_planned,
        "cash_after_planned_financing": cash_after_planned,
        "funding_gap": funding_gap,
        "ending_cash": ending_cash,
        "cumulative_funding_gap": cumulative_funding_gap,
        "total_external_financing_required": planned_equity_total + cumulative_funding_gap,
    }
    return {
        "customers": customers,
        "revenue": revenue,
        "revenue_growth": revenue_growth,
        "cogs": cogs,
        "gross_profit": gross_profit,
        "gross_margin_series": gross_margin_series,
        "opex": opex,
        "total_opex": total_opex,
        "ebitda": ebitda,
        "ebitda_margin": ebitda_margin,
        "da": da,
        "ebit": ebit,
        "taxable_income": taxable_income,
        "taxes": taxes,
        "net_income": net_income,
        "loss_carryforward_end": loss_carryforward_end,
        "receivables": receivables,
        "inventory": inventory,
        "payables": payables,
        "nwc": nwc,
        "delta_nwc": delta_nwc,
        "cfo": cfo,
        "capex": capex,
        "fcf": fcf,
        "financing": financing,
    }


def _scenario_metrics(core: dict) -> dict:
    return {
        "final_year_revenue": core["revenue"][-1],
        "final_year_ebitda": core["ebitda"][-1],
        "cumulative_fcf": sum(core["fcf"]),
        "total_funding_gap": core["financing"]["cumulative_funding_gap"],
    }


def _apply_shock(spec: dict, driver: str, delta: float) -> None:
    if driver == "revenue":
        if spec["revenue"]["mode"] == "customers":
            spec["unit_economics"]["arpu_annual"] *= 1.0 + delta
        else:
            spec["revenue"]["revenue_path"] = [value * (1.0 + delta) for value in spec["revenue"]["revenue_path"]]
    elif driver == "gross_margin":
        spec["unit_economics"]["gross_margin"] += delta
    elif driver == "opex":
        for name in spec["costs"]["opex"]:
            spec["costs"]["opex"][name] = [value * (1.0 + delta) for value in spec["costs"]["opex"][name]]
    elif driver == "new_customers":
        spec["revenue"]["new_customers"] = [value * (1.0 + delta) for value in spec["revenue"]["new_customers"]]
    elif driver == "churn":
        spec["unit_economics"]["annual_churn_rate"] += delta
    else:  # pragma: no cover - 仅内部调用
        raise InputError(f"未知敏感性驱动：{driver}")


def compute_sensitivity(spec: dict, base_core: dict) -> dict:
    steps = spec["sensitivity"]
    mode = spec["revenue"]["mode"]
    base = _scenario_metrics(base_core)
    drivers = [
        ("revenue", "收入（ARPU / 价格）", steps["revenue"], "relative"),
        ("gross_margin", "毛利率", steps["gross_margin"], "absolute"),
        ("opex", "运营费用", steps["opex"], "relative"),
    ]
    if mode == "customers":
        drivers.append(("new_customers", "新客数量", steps["new_customers"], "relative"))
        drivers.append(("churn", "年流失率", steps["churn_pp"], "absolute"))
    rows: list[dict] = []
    for driver, label, step, kind in drivers:
        for sign in (-1.0, 1.0):
            delta = sign * step
            shocked = copy.deepcopy(spec)
            _apply_shock(shocked, driver, delta)
            metrics = _scenario_metrics(compute_core(shocked))
            if kind == "absolute":
                change_text = f"{delta * 100:+.1f}pp"
            else:
                change_text = f"{delta * 100:+.1f}%"
            rows.append(
                {
                    "driver": driver,
                    "label": label,
                    "delta": delta,
                    "change": change_text,
                    "scenario": metrics,
                    "delta_vs_base": {key: metrics[key] - base[key] for key in base},
                }
            )
    return {"steps": dict(steps), "base": base, "rows": rows}


def compute_all(spec: dict, defaults: list[str]) -> dict:
    core = compute_core(spec)
    unit = compute_unit_economics(spec)
    market = compute_market(spec["market"]) if spec["market"] is not None else None
    meta = spec["meta"]
    unit_label = meta["unit"]
    warnings: list[str] = []

    if market is not None:
        for check in market["checks"]:
            if check["status"] == "attention":
                warnings.append(f"市场测算：{check['title']} 需复核——{check['note']}")
        som_value = market["som"]["value"]
        final_revenue = core["revenue"][-1]
        ratio = (final_revenue / som_value) if som_value > 0 else None
        if ratio is not None and ratio <= 1.0:
            status = "ok"
            note = (
                f"末年（{meta['start_year'] + len(core['revenue']) - 1}）营业收入为 SOM 的 {ratio * 100:.1f}%；"
                "未超过 SOM，仍需核对 SOM 测算期与客户获取假设是否一致。"
            )
        else:
            status = "attention"
            note = (
                f"末年营业收入为 SOM 的 {ratio * 100:.1f}%，超过 SOM；"
                "说明收入假设高于可获得市场，需复核 SOM 口径、测算期或增长假设。"
                if ratio is not None
                else "无法计算末年营业收入与 SOM 的比值。"
            )
        market["checks"].append(
            {
                "check": "final_year_revenue_vs_som",
                "title": "末年营业收入 vs SOM",
                "primary": final_revenue,
                "alternative": som_value,
                "diff_pct": (ratio - 1.0) if ratio is not None else None,
                "ratio": ratio,
                "tolerance_pct": 1.0,
                "status": status,
                "note": note,
            }
        )
        if status == "attention":
            warnings.append("市场测算：末年营业收入超过 SOM，请复核 SOM 口径、测算期与增长假设。")

    for check in unit["checks"]:
        if check["status"] == "attention":
            warnings.append(
                f"单位经济：{check['label']} 为 {check['value']:.2f}，未达到参考门槛 {check['threshold']}；"
                "需解释原因、调整获客/定价/留存假设，或说明为何该门槛不适用于本业务。"
            )

    financing = core["financing"]
    if financing["cumulative_funding_gap"] > 0:
        warnings.append(
            f"融资缺口：按当前假设与计划股权融资，累计仍有 {financing['cumulative_funding_gap']:.2f} {unit_label} "
            "缺口需补足；已按每年补足至最低现金处理，补足额计入当年融资缺口。"
        )

    sensitivity = compute_sensitivity(spec, core)

    forecast = {
        "years": list(range(meta["start_year"], meta["start_year"] + meta["years"])),
        "customers": core["customers"],
        "revenue": core["revenue"],
        "revenue_growth": core["revenue_growth"],
        "cogs": core["cogs"],
        "gross_profit": core["gross_profit"],
        "gross_margin_series": core["gross_margin_series"],
        "opex": core["opex"],
        "total_opex": core["total_opex"],
        "ebitda": core["ebitda"],
        "ebitda_margin": core["ebitda_margin"],
        "da": core["da"],
        "ebit": core["ebit"],
        "taxable_income": core["taxable_income"],
        "taxes": core["taxes"],
        "net_income": core["net_income"],
        "loss_carryforward_end": core["loss_carryforward_end"],
        "receivables": core["receivables"],
        "inventory": core["inventory"],
        "payables": core["payables"],
        "nwc": core["nwc"],
        "delta_nwc": core["delta_nwc"],
        "cfo": core["cfo"],
        "capex": core["capex"],
        "fcf": core["fcf"],
    }

    assumptions = {
        "unit_economics": spec["unit_economics"],
        "revenue": spec["revenue"],
        "costs": spec["costs"],
        "working_capital": spec["working_capital"],
        "capex": spec["capex"],
        "da": spec["da"],
        "tax_rate": spec["tax_rate"],
        "starting_cash": spec["starting_cash"],
        "minimum_cash": spec["minimum_cash"],
        "financing": spec["financing"],
        "sensitivity": spec["sensitivity"],
        "market": spec["market"],
    }

    method_notes = [
        "客户驱动模式：营业收入 = 当年平均活跃客户数 × 年 ARPU；平均活跃客户数 =（期初 + 期末）÷ 2；期末 = 期初 ×（1 − 年流失率）+ 当年新客。该处理隐含新客与流失在年内均匀发生。",
        "直接模式：营业收入 = revenue_path 给定值，不测算客户数；毛利率、单位经济仍按 unit_economics 计算。",
        "毛利 = 营业收入 × 毛利率；营业成本 = 营业收入 ×（1 − 毛利率）；EBITDA = 毛利 − 运营费用合计；EBIT = EBITDA − 折旧与摊销。",
        "所得税以 EBIT 为基数，税率取 tax_rate；假设亏损可无限期结转抵扣且无抵扣上限（不模拟税法年限与优惠到期）。",
        "净营运资本 NWC = 应收账款（营业收入 × 应收天数 ÷ 365）+ 存货（营业成本 × 存货天数 ÷ 365）− 应付账款（营业成本 × 应付天数 ÷ 365）；ΔNWC 计入现金流。",
        "经营现金流 = 净利润 + 折旧与摊销 − ΔNWC；自由现金流 = 经营现金流 − 资本开支。",
        "现金：期初现金 + 自由现金流 + 计划股权融资 = 计划融资后现金；若低于最低现金，差额记为当年融资缺口并补足至最低现金，补足额在后续年度作为期初现金滚动。",
        "累计融资缺口为各年补足额之和；计划融资与缺口合计 = 计划股权融资合计 + 累计融资缺口。",
        "本模型为计划测算：不含利息、债务、税盾、其他融资工具、估值与回报测算；除计划股权融资与缺口补足外无其他融资现金流；除折旧摊销与营运资本变动外无非现金项目。",
        "敏感性为单变量情景（每次只改变一个驱动、其他假设不变），用于识别关键假设与失效边界，不是概率分布、乐观/悲观预测或上下限。",
        "TAM = 行业总规模 × 目标细分占比；SAM = TAM × 地域占比 × 可服务占比；SOM 按份额法（SAM × share_of_sam）或自下而上（目标客户数 × 渗透率 × 单客年收入）计算，并在同时提供时交叉验证。",
    ]

    result = {
        "schema_version": SCHEMA_VERSION,
        "meta": meta,
        "disclaimer": DISCLAIMER,
        "assumptions": assumptions,
        "defaults_applied": defaults,
        "market": market,
        "unit_economics": unit,
        "forecast": forecast,
        "financing": financing,
        "sensitivity": sensitivity,
        "warnings": warnings,
        "method_notes": method_notes,
    }
    return _round_floats(result, 4)


def _round_floats(value: object, ndigits: int = 4) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        rounded = round(value, ndigits)
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        return [_round_floats(item, ndigits) for item in value]
    if isinstance(value, dict):
        return {key: _round_floats(item, ndigits) for key, item in value.items()}
    return value


# ---------------------------------------------------------------------------
# Markdown 渲染
# ---------------------------------------------------------------------------

def _md_escape(value: object) -> str:
    text = str(value).replace(chr(124), chr(92) + "|")
    return " ".join(text.split())


def _money(value: object) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.2f}"


def _signed_money(value: object) -> str:
    if value is None:
        return "—"
    return f"{float(value):+,.2f}"


def _pct(value: object, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{float(value) * 100:.{digits}f}%"


def _signed_pct(value: object, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{float(value) * 100:+.{digits}f}%"


def _num_text(value: object, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.{digits}f}"


def _source_text(source: str, year: object) -> str:
    if year is None:
        return f"{source}（年份未标注）"
    return f"{source}（{year}）"


def _evidence_text(evidence: str) -> str:
    return EVIDENCE_LABELS.get(evidence, evidence)


def render_markdown(result: dict) -> str:
    meta = result["meta"]
    unit = meta["unit"]
    currency = meta["currency"]
    years = meta["years"]
    forecast = result["forecast"]
    year_labels = [str(year) for year in forecast["years"]]
    first_year = year_labels[0]
    last_year = year_labels[-1]
    financing = result["financing"]
    unit_econ = result["unit_economics"]
    market = result["market"]
    lines: list[str] = []

    def add(text: str = "") -> None:
        lines.append(text)

    def table(headers: list[str], rows: list[list[object]]) -> None:
        add("| " + " | ".join(_md_escape(cell) for cell in headers) + " |")
        add("| " + " | ".join("---" for _ in headers) + " |")
        for row in rows:
            add("| " + " | ".join(_md_escape(cell) for cell in row) + " |")
        add("")

    # 标题与元信息
    add(f"# {meta['project']} · 商业计划测算结果")
    add("")
    add(
        f"> 币种：{currency} ｜ 金额单位：{unit} ｜ 测算期：{first_year}–{last_year}（{years} 年） ｜ "
        f"输入基准日：{meta['as_of'] or '未填写'}"
    )
    add(">")
    add(f"> **免责声明**：{result['disclaimer']}")
    add("")
    if meta.get("notes"):
        add(f"输入备注：{meta['notes']}")
        add("")

    # 速览
    add("## 结论速览")
    add("")
    overview_rows: list[list[object]] = []
    if market is not None:
        overview_rows.append(["TAM（潜在总市场）", f"{_money(market['tam']['value'])} {unit}", _evidence_text(market["tam"]["evidence"])])
        overview_rows.append(["SAM（可服务市场）", f"{_money(market['sam']['value'])} {unit}", _evidence_text(market["sam"]["evidence"])])
        overview_rows.append(["SOM（可获得市场）", f"{_money(market['som']['value'])} {unit}", _evidence_text(market["som"]["evidence"])])
    overview_rows.extend(
        [
            ["末年营业收入（" + last_year + "）", f"{_money(forecast['revenue'][-1])} {unit}", "见财务预测"],
            ["末年 EBITDA（" + last_year + "）", f"{_money(forecast['ebitda'][-1])} {unit}", "见财务预测"],
            ["累计自由现金流", f"{_money(sum(forecast['fcf']))} {unit}", "见现金流"],
            ["计划股权融资合计", f"{_money(financing['planned_equity_total'])} {unit}", "输入假设"],
            ["累计融资缺口（需补足）", f"{_money(financing['cumulative_funding_gap'])} {unit}", "见融资缺口"],
            ["LTV / CAC", f"{unit_econ['derived']['ltv_to_cac']:.2f}x", f"参考门槛 {unit_econ['checks'][0]['threshold']}"],
            ["CAC 回收期", f"{unit_econ['derived']['cac_payback_months']:.2f} 个月", f"参考门槛 {unit_econ['checks'][1]['threshold']}"],
        ]
    )
    table(["指标", "测算结果", "说明"], overview_rows)

    # 一、市场规模
    add("## 一、市场规模（TAM / SAM / SOM）")
    add("")
    if market is None:
        add("未提供 market 输入，本次未测算 TAM / SAM / SOM。")
        add("")
    else:
        tam = market["tam"]
        sam = market["sam"]
        som = market["som"]
        bu_sam = market["bottom_up_sam"]
        market_rows: list[list[object]] = [
            [
                "TAM（潜在总市场）",
                f"{_money(tam['value'])} {unit}",
                f"行业总规模 {_money(tam['total_market_value'])} × 目标细分占比 {_pct(tam['segment_share'])}",
                _evidence_text(tam["evidence"]),
                _source_text(tam["source"], tam["year"]),
            ],
            [
                "SAM（可服务市场）",
                f"{_money(sam['value'])} {unit}",
                f"TAM {_money(tam['value'])} × 地域占比 {_pct(sam['geo_share'])} × 可服务占比 {_pct(sam['served_share'])}",
                _evidence_text(sam["evidence"]),
                _source_text(sam["source"], sam["year"]),
            ],
        ]
        if bu_sam is not None:
            market_rows.append(
                [
                    "SAM（自下而上交叉验证）",
                    f"{_money(bu_sam['value'])} {unit}",
                    f"目标客户 {_num_text(bu_sam['target_customers'], 0)} × 可覆盖比例 {_pct(bu_sam['attach_rate'])} × 单客年收入 {_money(bu_sam['annual_revenue_per_customer'])}",
                    _evidence_text(bu_sam["evidence"]),
                    _source_text(bu_sam["source"], bu_sam["year"]),
                ]
            )
        if som["method"] == "share_of_sam":
            som_formula = f"SAM {_money(sam['value'])} × 可获得份额 {_pct(som['share_of_sam'])}"
        else:
            bu = som["bottom_up"]
            som_formula = (
                f"目标客户 {_num_text(bu['target_customers'], 0)} × 渗透率 {_pct(bu['penetration_rate'])} × "
                f"单客年收入 {_money(bu['annual_revenue_per_customer'])}"
            )
            if som["share_of_sam"] is not None:
                som_formula += f"；份额法对照：SAM × {_pct(som['share_of_sam'])} = {_money(sam['value'] * som['share_of_sam'])} {unit}"
        market_rows.append(
            [
                "SOM（可获得市场）",
                f"{_money(som['value'])} {unit}",
                som_formula,
                _evidence_text(som["evidence"]),
                _source_text(som["source"], som["year"]),
            ]
        )
        if som["method"] == "share_of_sam" and som["bottom_up"] is not None:
            bu = som["bottom_up"]
            market_rows.append(
                [
                    "SOM（自下而上交叉验证）",
                    f"{_money(som['bottom_up_value'])} {unit}",
                    f"目标客户 {_num_text(bu['target_customers'], 0)} × 渗透率 {_pct(bu['penetration_rate'])} × 单客年收入 {_money(bu['annual_revenue_per_customer'])}",
                    _evidence_text(som["evidence"]),
                    _source_text(som["source"], som["year"]),
                ]
            )
        table(["指标", f"数值（{unit}）", "计算关系", "依据等级", "来源 / 年份"], market_rows)

        if market["checks"]:
            check_rows: list[list[object]] = []
            for check in market["checks"]:
                if check["check"] == "final_year_revenue_vs_som":
                    diff_text = f"收入/SOM = {_pct(check.get('ratio'))}"
                    tol_text = "≤ 100%"
                elif check["check"] == "som_le_sam":
                    diff_text = "—"
                    tol_text = "SOM ≤ SAM"
                else:
                    diff_text = _signed_pct(check["diff_pct"])
                    tol_text = f"±{_pct(check['tolerance_pct'], 0)}"
                check_rows.append(
                    [
                        check["title"],
                        f"{_money(check['primary'])} {unit}",
                        f"{_money(check['alternative'])} {unit}",
                        diff_text,
                        tol_text,
                        "通过" if check["status"] == "ok" else "需复核",
                    ]
                )
            table(["交叉检查", "主口径值", "对照值", "差异", "容差", "状态"], check_rows)

    # 二、单位经济
    add("## 二、单位经济")
    add("")
    ue_in = unit_econ["inputs"]
    ue_d = unit_econ["derived"]
    table(
        ["指标", "数值", "公式 / 口径"],
        [
            ["年 ARPU", f"{_money(ue_in['arpu_annual'])} {unit}", "输入假设（每客户每年收入）"],
            ["毛利率", _pct(ue_in["gross_margin"]), "输入假设"],
            ["年流失率", _pct(ue_in["annual_churn_rate"]), "输入假设（按客户数计的 logo churn）"],
            ["单客年毛利", f"{_money(ue_d['annual_gross_profit_per_customer'])} {unit}", "年 ARPU × 毛利率"],
            ["平均客户生命周期", f"{ue_d['average_lifetime_years']:.2f} 年", "1 ÷ 年流失率"],
            ["LTV（客户生命周期价值）", f"{_money(ue_d['ltv'])} {unit}", "单客年毛利 ÷ 年流失率"],
            ["CAC（单客获客成本）", f"{_money(ue_in['cac'])} {unit}", "输入假设"],
            ["LTV / CAC", f"{ue_d['ltv_to_cac']:.2f}x", "LTV ÷ CAC"],
            ["CAC 回收期", f"{ue_d['cac_payback_months']:.2f} 个月", "CAC ÷（单客年毛利 ÷ 12）"],
        ],
    )
    check_rows = []
    for check in unit_econ["checks"]:
        if check["metric"] == "ltv_to_cac":
            value_text = f"{check['value']:.2f}x"
        else:
            value_text = f"{check['value']:.2f} 个月"
        check_rows.append([check["label"], value_text, check["threshold"], "通过" if check["status"] == "ok" else "需关注"])
    table(["检查", "结果", "参考门槛", "判断"], check_rows)
    add(f"> 口径：{unit_econ['formula']} {unit_econ['note']}")
    add("")

    # 三、财务预测
    add(f"## 三、财务预测（{first_year}–{last_year}，{years} 年）")
    add("")
    add(f"以下金额单位均为 {unit}；百分比保留一位小数，尾差由四舍五入造成。")
    add("")
    if forecast["customers"] is not None:
        add("### 3.1 客户与收入驱动")
        add("")
        customers = forecast["customers"]
        table(
            ["指标", *year_labels],
            [
                ["期初活跃客户数", *[_num_text(row["begin"]) for row in customers]],
                ["流失客户数", *[_num_text(row["churned"]) for row in customers]],
                ["新增客户数", *[_num_text(row["new"]) for row in customers]],
                ["期末活跃客户数", *[_num_text(row["end"]) for row in customers]],
                ["平均活跃客户数", *[_num_text(row["average"]) for row in customers]],
            ],
        )
        add("### 3.2 利润表（管理口径）")
        add("")
    else:
        add("### 3.1 利润表（管理口径）")
        add("")
    pl_rows: list[list[object]] = [
        ["营业收入", *[_money(v) for v in forecast["revenue"]]],
        ["营业收入同比", *[_pct(v) for v in forecast["revenue_growth"]]],
        ["营业成本", *[_money(v) for v in forecast["cogs"]]],
        ["毛利", *[_money(v) for v in forecast["gross_profit"]]],
        ["毛利率", *[_pct(v) for v in forecast["gross_margin_series"]]],
    ]
    for name in forecast["opex"]:
        pl_rows.append([f"运营费用·{name}", *[_money(v) for v in forecast["opex"][name]]])
    pl_rows.extend(
        [
            ["运营费用合计", *[_money(v) for v in forecast["total_opex"]]],
            ["EBITDA", *[_money(v) for v in forecast["ebitda"]]],
            ["EBITDA 率", *[_pct(v) for v in forecast["ebitda_margin"]]],
            ["折旧与摊销", *[_money(v) for v in forecast["da"]]],
            ["EBIT", *[_money(v) for v in forecast["ebit"]]],
            ["应税所得（抵扣亏损后）", *[_money(v) for v in forecast["taxable_income"]]],
            ["所得税", *[_money(v) for v in forecast["taxes"]]],
            ["净利润", *[_money(v) for v in forecast["net_income"]]],
            ["净利率", *[_pct(forecast["net_income"][i] / forecast["revenue"][i] if forecast["revenue"][i] > 0 else None) for i in range(years)]],
        ]
    )
    table(["项目", *year_labels], pl_rows)

    add("### 3.3 营运资本与现金流" if forecast["customers"] is not None else "### 3.2 营运资本与现金流")
    add("")
    table(
        ["项目", *year_labels],
        [
            ["应收账款", *[_money(v) for v in forecast["receivables"]]],
            ["存货", *[_money(v) for v in forecast["inventory"]]],
            ["应付账款", *[_money(v) for v in forecast["payables"]]],
            ["净营运资本（NWC）", *[_money(v) for v in forecast["nwc"]]],
            ["营运资本变动（ΔNWC）", *[_money(v) for v in forecast["delta_nwc"]]],
            ["经营现金流", *[_money(v) for v in forecast["cfo"]]],
            ["资本开支", *[_money(v) for v in forecast["capex"]]],
            ["自由现金流", *[_money(v) for v in forecast["fcf"]]],
        ],
    )

    # 四、融资缺口
    add("## 四、融资缺口与现金")
    add("")
    table(
        ["项目", *year_labels],
        [
            ["期初现金", *[_money(financing["starting_cash"] if i == 0 else financing["ending_cash"][i - 1]) for i in range(years)]],
            ["自由现金流", *[_money(v) for v in forecast["fcf"]]],
            ["计划股权融资", *[_money(v) for v in financing["planned_equity"]]],
            ["计划融资后现金（补足前）", *[_money(v) for v in financing["cash_after_planned_financing"]]],
            ["当年融资缺口（补足至最低现金）", *[_money(v) for v in financing["funding_gap"]]],
            ["期末现金", *[_money(v) for v in financing["ending_cash"]]],
        ],
    )
    add(f"- 最低现金要求：{_money(financing['minimum_cash'])} {unit}")
    add(f"- 计划股权融资合计：{_money(financing['planned_equity_total'])} {unit}")
    add(f"- 累计融资缺口（各年补足额之和）：{_money(financing['cumulative_funding_gap'])} {unit}")
    add(f"- 计划融资 + 缺口合计（外部融资总额）：{_money(financing['total_external_financing_required'])} {unit}")
    add("")
    add("> 融资缺口不等于估值或融资额承诺；资金用途（研发、销售、交付、营运资金等）需结合里程碑与招聘计划另行拆分，并与本表口径一致。")
    add("")

    # 五、敏感性
    add("## 五、敏感性分析")
    add("")
    sens = result["sensitivity"]
    base = sens["base"]
    sens_rows: list[list[object]] = [
        [
            "基准情景",
            _money(base["final_year_revenue"]),
            "—",
            _money(base["final_year_ebitda"]),
            "—",
            _money(base["cumulative_fcf"]),
            "—",
            _money(base["total_funding_gap"]),
            "—",
        ]
    ]
    for row in sens["rows"]:
        scenario = row["scenario"]
        delta = row["delta_vs_base"]
        sens_rows.append(
            [
                f"{row['label']} {row['change']}",
                _money(scenario["final_year_revenue"]),
                _signed_money(delta["final_year_revenue"]),
                _money(scenario["final_year_ebitda"]),
                _signed_money(delta["final_year_ebitda"]),
                _money(scenario["cumulative_fcf"]),
                _signed_money(delta["cumulative_fcf"]),
                _money(scenario["total_funding_gap"]),
                _signed_money(delta["total_funding_gap"]),
            ]
        )
    table(
        [
            "情景",
            f"末年收入（{last_year}）",
            "Δ收入",
            "末年 EBITDA",
            "ΔEBITDA",
            "累计自由现金流",
            "ΔFCF",
            "累计融资缺口",
            "Δ缺口",
        ],
        sens_rows,
    )
    steps = sens["steps"]
    step_parts = [
        f"收入 ±{steps['revenue'] * 100:.0f}%",
        f"毛利率 ±{steps['gross_margin'] * 100:.1f}pp",
        f"运营费用 ±{steps['opex'] * 100:.0f}%",
    ]
    if forecast["customers"] is not None:
        step_parts.append(f"新客数量 ±{steps['new_customers'] * 100:.0f}%")
        step_parts.append(f"年流失率 ±{steps['churn_pp'] * 100:.1f}pp")
    add(
        "> 单变量敏感性："
        + "、".join(step_parts)
        + "；每次只改变一个驱动、其他假设不变。用于识别关键假设与失效边界，不是概率预测或上下限。"
    )
    add("")

    # 六、关键假设
    add("## 六、关键假设与默认值")
    add("")
    rev = result["assumptions"]["revenue"]
    if rev["mode"] == "customers":
        add(
            f"- 收入模式：客户驱动；期初客户 {_num_text(rev['starting_customers'], 0)}，新客数 "
            f"[{', '.join(_num_text(v, 0) for v in rev['new_customers'])}]，年 ARPU {_money(ue_in['arpu_annual'])} {unit}，年流失率 {_pct(ue_in['annual_churn_rate'])}。"
        )
    else:
        add(f"- 收入模式：直接给定收入路径 [{', '.join(_money(v) for v in rev['revenue_path'])}] {unit}。")
    add(f"- 单位经济：毛利率 {_pct(ue_in['gross_margin'])}，CAC {_money(ue_in['cac'])} {unit}。")
    opex_text = "；".join(
        f"{name} [{', '.join(_num_text(v, 2) for v in values)}]" for name, values in forecast["opex"].items()
    )
    wc = result["assumptions"]["working_capital"]
    add(f"- 运营费用（{unit}）：{opex_text}。")
    add(f"- 折旧与摊销：[{', '.join(_num_text(v, 2) for v in forecast['da'])}]；资本开支：[{', '.join(_num_text(v, 2) for v in forecast['capex'])}] {unit}。")
    add(
        f"- 营运资本：应收 {wc['receivable_days']:g} 天 / 存货 {wc['inventory_days']:g} 天 / 应付 {wc['payable_days']:g} 天；期初 NWC {_money(wc['starting_nwc'])} {unit}。"
    )
    add(f"- 所得税率：{_pct(result['assumptions']['tax_rate'])}；亏损按无限期结转简化处理。")
    add(
        f"- 现金：期初现金 {_money(result['assumptions']['starting_cash'])} {unit}，最低现金 {_money(result['assumptions']['minimum_cash'])} {unit}；"
        f"计划股权融资 [{', '.join(_money(v) for v in result['assumptions']['financing']['planned_equity'])}] {unit}。"
    )
    defaults = result["defaults_applied"]
    add(f"- 默认值使用记录：{'；'.join(defaults) if defaults else '无（所有必填假设均由输入显式提供）。'}")
    add("")

    # 七、口径与限制
    add("## 七、口径与限制")
    add("")
    for note in result["method_notes"]:
        add(f"- {note}")
    add("")

    # 八、自检与警示
    add("## 八、自检与警示")
    add("")
    if result["warnings"]:
        for warning in result["warnings"]:
            add(f"- {warning}")
    else:
        add("- 未触发自动警示；仍需人工复核假设来源、口径与合理性。")
    add("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="business_plan_model.py",
        description="商业计划测算：TAM/SAM/SOM、单位经济、3-5 年营收/成本/现金流/融资缺口与敏感性，输出 JSON 或 Markdown。",
        epilog="示例：python3 business_plan_model.py --input plan.json --format markdown --output plan_model.md",
    )
    parser.add_argument("--input", required=True, type=Path, help="输入假设 JSON 文件（字段说明见 references/financial-assumptions.md 与 assets/sample_assumptions.json）")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", help="输出格式：json（默认可机读）或 markdown（可粘贴进商业计划书）")
    parser.add_argument("--output", type=Path, help="输出文件路径；不提供时打印到 stdout")
    parser.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件；不能覆盖输入文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    try:
        if not args.input.is_file():
            raise InputError(f"输入文件不存在：{args.input}")
        if args.output:
            if args.output.resolve() == args.input.resolve():
                raise InputError("输出文件不能与输入文件相同")
            if args.output.exists() and not args.force:
                raise InputError(f"输出文件已存在：{args.output}；如需覆盖请显式提供 --force")
        try:
            raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise InputError(f"输入 JSON 解析失败：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}") from None
        spec, defaults = normalize_input(raw)
        result = compute_all(spec, defaults)
        if args.format == "json":
            text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        else:
            text = render_markdown(result)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)
    except InputError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: 读写文件失败：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

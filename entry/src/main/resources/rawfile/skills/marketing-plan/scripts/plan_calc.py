#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""营销方案预算与效果测算器（marketing-plan 随包脚本）。

离线、仅用 Python 标准库；不读环境变量 key、不联网、不写工作区之外的路径。
所有结果都是“输入假设 → 数学推演”，不是效果承诺；假设必须来自用户输入、
可追溯的行业基准或明确标注的待验证估计。

子命令：
  funnel    单渠道漏斗：预算 → 曝光/点击/订单/收入/贡献；或目标收入 → 所需预算
  allocate  多渠道预算分配 + 效果预估 + 保守/基准/乐观情景

常用示例：
  python3 plan_calc.py funnel --budget 200000 --cpm 60 --ctr 0.03 --cvr 0.02 --aov 299 --gross-margin 0.6
  python3 plan_calc.py funnel --target-revenue 500000 --cpm 60 --ctr 0.03 --cvr 0.02 --aov 299 --gross-margin 0.6
  python3 plan_calc.py allocate --plan plan.json --format md --out budget-table.md
  python3 plan_calc.py allocate --plan plan.json --scenarios 保守=0.75,基准=1.0,乐观=1.25 --format json

口径约定：
  - 金额单位与输入一致（默认按“元”展示，可用 --unit 或 plan.json 的 unit 改标签，不做换算）。
  - CTR、CVR、gross_margin、reserve_pct、share 用小数或带 % 的字符串：0.03 或 "3%" 均表示 3%。
  - CPM = 每千次曝光成本；CTR = 曝光→点击；CVR = 点击→订单（cpc/cpa 模型同样复用 CVR）；
    AOV = 客单价；ROAS = 收入 ÷ 投放花费；营销贡献 = 收入 × 毛利率 − 投放花费。
  - 回本看毛利而非收入：收入 ROAS > 1 不代表回本，需 ROAS ≥ 1 ÷ 毛利率。
  - 情景系数只作用于“可归因收入渠道”的订单量（视为转化效率综合变化），成本、
    曝光型/固定费用渠道不变。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_SCENARIOS = [("保守", 0.8), ("基准", 1.0), ("乐观", 1.2)]
MODEL_LABELS = {
    "cpm": "CPM 曝光",
    "cpc": "CPC 点击",
    "cpa": "CPA 订单",
    "reach": "仅曝光（不归因）",
    "fixed": "固定投入（不归因）",
}


class UserError(ValueError):
    """输入或口径错误：CLI 打印可读中文信息并以退出码 2 结束。"""


def _utf8_streams() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover - 非 TextIOWrapper 场景
            pass


# ---------------------------------------------------------------------------
# 解析与校验
# ---------------------------------------------------------------------------


def parse_number(value, name: str, *, allow_zero: bool = False) -> float:
    """解析有限正数；支持千分位逗号。不能解析或不为正时抛出 UserError。"""
    if isinstance(value, bool) or value is None:
        raise UserError(f"{name} 必须是数字，当前为 {value!r}")
    if isinstance(value, (int, float)):
        x = float(value)
    else:
        s = str(value).strip().replace(",", "").replace("_", "")
        if s.endswith("%"):
            raise UserError(f"{name} 需要数量而不是百分比：{value!r}")
        try:
            x = float(s)
        except ValueError as exc:
            raise UserError(f"{name} 不是有效数字：{value!r}") from exc
    if not math.isfinite(x):
        raise UserError(f"{name} 必须是有限数字，当前为 {value!r}")
    if allow_zero:
        if x < 0:
            raise UserError(f"{name} 不能为负数，当前为 {value!r}")
    elif x <= 0:
        raise UserError(f"{name} 必须大于 0，当前为 {value!r}")
    return x


def parse_ratio(value, name: str, *, allow_zero: bool = False, allow_one: bool = True) -> float:
    """解析比率：0.03 或 "3%" 均合法；返回小数。"""
    if isinstance(value, bool) or value is None:
        raise UserError(f"{name} 必须是比率（如 0.03 或 \"3%\"），当前为 {value!r}")
    if isinstance(value, (int, float)):
        x = float(value)
    else:
        s = str(value).strip().replace(" ", "")
        try:
            if s.endswith("%"):
                x = float(s[:-1]) / 100.0
            else:
                x = float(s)
        except ValueError as exc:
            raise UserError(f"{name} 不是有效比率：{value!r}（示例：0.03 或 \"3%\"）") from exc
    if not math.isfinite(x):
        raise UserError(f"{name} 必须是有限数字，当前为 {value!r}")
    if x < 0:
        raise UserError(f"{name} 不能为负数，当前为 {value!r}")
    if x == 0 and not allow_zero:
        raise UserError(f"{name} 必须大于 0，当前为 {value!r}（比率用小数或百分号：0.03 或 \"3%\"）")
    if x > 1 or (x == 1 and not allow_one):
        raise UserError(
            f"{name} 必须在 0–1 之间（比率用小数或百分号：0.03 或 \"3%\" 表示 3%），当前为 {value!r}；不要把 3 当作 3%"
        )
    return x


def parse_scenarios(spec: str | None) -> list[tuple[str, float]]:
    """解析情景系数：默认 保守=0.8,基准=1.0,乐观=1.2；支持 0.8,1.0,1.2 或 名称=系数 列表。"""
    if not spec or not str(spec).strip():
        return list(DEFAULT_SCENARIOS)
    parts = [p.strip() for p in str(spec).replace("，", ",").split(",") if p.strip()]
    if not parts:
        return list(DEFAULT_SCENARIOS)
    out: list[tuple[str, float]] = []
    seen: set[str] = set()
    for idx, part in enumerate(parts):
        if "=" in part:
            raw_name, raw_mult = part.split("=", 1)
            name = raw_name.strip() or f"情景{idx + 1}"
            mult = parse_number(raw_mult.strip(), f"情景「{name}」的系数")
        else:
            mult = parse_number(part, f"第 {idx + 1} 个情景系数")
            if len(parts) == 3:
                name = ["保守", "基准", "乐观"][idx]
            elif len(parts) == 1:
                name = "基准"
            else:
                name = f"情景{idx + 1}"
        if name in seen:
            raise UserError(f"情景名称重复：{name!r}；请为每个情景起唯一名称（如 保守=0.75,基准=1.0,乐观=1.25）")
        seen.add(name)
        out.append((name, mult))
    return out


# ---------------------------------------------------------------------------
# 格式化
# ---------------------------------------------------------------------------


def fmt_num(x: float | None, digits: int = 2) -> str:
    if x is None:
        return "—"
    return f"{x:,.{digits}f}"


def fmt_pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:.2f}%"


def fmt_ratio(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:.2f}"


def _round_json(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 6)
    if isinstance(value, dict):
        return {k: _round_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_round_json(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# funnel：单渠道漏斗
# ---------------------------------------------------------------------------


def compute_funnel(params: dict, *, direction: str) -> dict:
    """按方向计算单渠道漏斗。direction: "forward"(预算→效果) 或 "inverse"(目标收入→预算)。"""
    if direction not in ("forward", "inverse"):
        raise UserError(f"未知方向：{direction!r}")
    cpm = parse_number(params.get("cpm"), "CPM（每千次曝光成本）")
    ctr = parse_ratio(params.get("ctr"), "CTR（曝光→点击率）")
    cvr = parse_ratio(params.get("cvr"), "CVR（点击→订单转化率）")
    aov = parse_number(params.get("aov"), "AOV（客单价）")
    gm_raw = params.get("gross_margin")
    gm = parse_ratio(gm_raw, "gross_margin（毛利率）") if gm_raw is not None else None
    warnings: list[str] = []

    if direction == "forward":
        budget = parse_number(params.get("budget"), "budget（预算）")
        target_revenue = None
        impressions = budget / cpm * 1000.0
        clicks = impressions * ctr
        orders = clicks * cvr
        revenue = orders * aov
    else:
        target_revenue = parse_number(params.get("target_revenue"), "target_revenue（目标收入）")
        budget = None
        orders = target_revenue / aov
        clicks = orders / cvr
        impressions = clicks / ctr
        budget = impressions / 1000.0 * cpm
        revenue = target_revenue

    spend = budget
    assert spend is not None
    revenue_roi = (revenue - spend) / spend
    roas = revenue / spend
    cost_per_order = spend / orders if orders > 0 else None
    gross_profit = revenue * gm if gm is not None else None
    contribution = (gross_profit - spend) if gross_profit is not None else None
    profit_roi = (contribution / spend) if contribution is not None else None
    break_even_roas = (1.0 / gm) if gm is not None else None
    max_cpa = (aov * gm) if gm is not None else None
    break_even_revenue = (spend / gm) if gm is not None else None
    break_even_orders = (break_even_revenue / aov) if break_even_revenue is not None else None

    if ctr < 0.0005:
        warnings.append(f"CTR 仅 {fmt_pct(ctr)}，低于 0.05% 属极低点击假设；请核对是否有同口径基线。")
    if cvr < 0.001:
        warnings.append(f"CVR 仅 {fmt_pct(cvr)}，低于 0.1%；请核对转化口径（点击→下单/支付）与基线来源。")
    if orders < 1:
        warnings.append(f"预计订单仅 {fmt_num(orders)} 单（不足 1 单），结果只是数学换算，不宜作为承诺目标。")
    if gm is None:
        warnings.append("未提供毛利率：只测算收入与 ROAS，未判断是否回本。回本需毛利覆盖投放，请补 --gross-margin。")
    elif contribution is not None and contribution < 0:
        warnings.append(
            f"预计营销贡献为负（毛利 {fmt_num(gross_profit)} < 投放 {fmt_num(spend)}）；"
            f"当前假设下回本需收入 ≥ {fmt_num(break_even_revenue)}（ROAS ≥ {fmt_ratio(break_even_roas)}），请调整预算/目标、客单价、转化率或毛利率。"
        )
    if direction == "inverse" and gm is not None and target_revenue < break_even_revenue:
        # 与上一条互补：inverse 下 contribution<0 时已提示；此处不重复。
        pass
    if direction == "inverse" and roas < 1 and (gm is None or contribution is None or contribution >= 0):
        warnings.append(f"目标收入低于所需投放（ROAS {fmt_ratio(roas)} < 1），请确认目标口径与获客成本假设。")

    result = {
        "ok": True,
        "mode": "funnel",
        "direction": direction,
        "inputs": {
            "budget": budget if direction == "forward" else None,
            "target_revenue": target_revenue if direction == "inverse" else None,
            "cpm": cpm,
            "ctr": ctr,
            "cvr": cvr,
            "aov": aov,
            "gross_margin": gm,
        },
        "metrics": {
            "budget": spend,
            "impressions": impressions,
            "clicks": clicks,
            "orders": orders,
            "revenue": revenue,
            "cost_per_order": cost_per_order,
            "roas": roas,
            "revenue_roi": revenue_roi,
            "gross_profit": gross_profit,
            "contribution": contribution,
            "profit_roi": profit_roi,
            "break_even_roas": break_even_roas,
            "break_even_revenue": break_even_revenue,
            "break_even_orders": break_even_orders,
            "max_cpa": max_cpa,
        },
        "warnings": warnings,
    }
    return result


def render_funnel_markdown(result: dict, *, unit: str = "元") -> str:
    m = result["metrics"]
    inp = result["inputs"]
    fwd = result["direction"] == "forward"
    lines: list[str] = []
    title = "营销测算｜单渠道漏斗（预算 → 效果）" if fwd else "营销测算｜单渠道漏斗（目标收入 → 所需预算）"
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"> 金额单位：{unit}（与输入一致）；比率同时给出小数口径与百分比。表中数值四舍五入到 2 位小数，尾差属正常舍入。测算是假设推演，不是效果承诺。")
    lines.append("")
    lines.append("## 一、关键假设")
    lines.append("")
    lines.append("| 参数 | 输入值 | 口径 |")
    lines.append("| --- | ---: | --- |")
    if fwd:
        lines.append(f"| 预算 | {fmt_num(inp['budget'])} {unit} | 本次计划投入 |")
    else:
        lines.append(f"| 目标收入 | {fmt_num(inp['target_revenue'])} {unit} | 需由该渠道带来的增量收入（口径须明确） |")
    lines.append(f"| CPM | {fmt_num(inp['cpm'])} {unit}/千次曝光 | 每千次曝光成本 |")
    lines.append(f"| CTR | {fmt_pct(inp['ctr'])}（{inp['ctr']:.4f}） | 曝光 → 点击 |")
    lines.append(f"| CVR | {fmt_pct(inp['cvr'])}（{inp['cvr']:.4f}） | 点击 → 订单（下单/支付口径需说明） |")
    lines.append(f"| AOV | {fmt_num(inp['aov'])} {unit} | 客单价 |")
    lines.append(f"| 毛利率 | {fmt_pct(inp['gross_margin'])} | 收入 × 毛利率 = 毛利；未提供时不计回本 |")
    lines.append("")
    lines.append("## 二、测算结果")
    lines.append("")
    lines.append("| 指标 | 数值 | 口径 |")
    lines.append("| --- | ---: | --- |")
    lines.append(f"| 投放预算 | {fmt_num(m['budget'])} {unit} | " + ("输入预算" if fwd else "曝光 ÷ 1000 × CPM（反推）") + " |")
    lines.append(f"| 曝光量 | {fmt_num(m['impressions'])} | 预算 ÷ CPM × 1000 |")
    lines.append(f"| 点击量 | {fmt_num(m['clicks'])} | 曝光 × CTR |")
    lines.append(f"| 订单量 | {fmt_num(m['orders'])} | 点击 × CVR |")
    lines.append(f"| 收入 | {fmt_num(m['revenue'])} {unit} | 订单 × AOV |")
    lines.append(f"| 单均获客成本（CPA） | {fmt_num(m['cost_per_order'])} {unit} | 预算 ÷ 订单 |")
    lines.append(f"| ROAS（收入 ÷ 花费） | {fmt_ratio(m['roas'])} | 回本需 ROAS ≥ 1 ÷ 毛利率 |")
    lines.append(f"| 收入 ROI | {fmt_pct(m['revenue_roi'])} | （收入 − 花费）÷ 花费；未扣商品成本 |")
    lines.append(f"| 毛利 | {fmt_num(m['gross_profit'])} {unit} | 收入 × 毛利率 |")
    lines.append(f"| 营销贡献 | {fmt_num(m['contribution'])} {unit} | 毛利 − 投放预算 |")
    lines.append(f"| 毛利 ROI | {fmt_pct(m['profit_roi'])} | 营销贡献 ÷ 投放预算 |")
    lines.append(f"| 回本 ROAS | {fmt_ratio(m['break_even_roas'])} | 1 ÷ 毛利率 |")
    lines.append(f"| 回本所需收入 | {fmt_num(m['break_even_revenue'])} {unit} | 预算 ÷ 毛利率 |")
    lines.append(f"| 回本所需订单 | {fmt_num(m['break_even_orders'])} | 回本收入 ÷ AOV |")
    lines.append(f"| 可承受最高单均获客成本 | {fmt_num(m['max_cpa'])} {unit} | AOV × 毛利率 |")
    lines.append("")
    lines.append("## 三、提示与风险")
    lines.append("")
    if result["warnings"]:
        for w in result["warnings"]:
            lines.append(f"- {w}")
    else:
        lines.append("- 未触发内置风险提示；仍需人工复核假设来源、口径与数据时效。")
    lines.append("")
    lines.append("> 测算边界：只覆盖给定渠道与单一转化路径，未计自然流量、复购、跨渠道协同、退款/履约成本与税费；这些需在方案中单列假设。")
    lines.append("")
    return "\n".join(lines)


def run_funnel_cli(args) -> int:
    params = {
        "budget": args.budget,
        "target_revenue": args.target_revenue,
        "cpm": args.cpm,
        "ctr": args.ctr,
        "cvr": args.cvr,
        "aov": args.aov,
        "gross_margin": args.gross_margin,
    }
    direction = "forward" if args.budget is not None else "inverse"
    result = compute_funnel(params, direction=direction)
    if args.format == "json":
        text = json.dumps(_round_json({"unit": args.unit, **result}), ensure_ascii=False, indent=2)
    else:
        text = render_funnel_markdown(result, unit=args.unit)
    return _emit(text, args.out)


# ---------------------------------------------------------------------------
# allocate：多渠道预算分配 + 效果预估 + 情景
# ---------------------------------------------------------------------------


def _infer_model(ch: dict, name: str) -> str:
    raw = ch.get("model")
    if raw is not None:
        model = str(raw).strip().lower()
        if model not in MODEL_LABELS:
            raise UserError(f"渠道「{name}」的 model 非法：{raw!r}；可选：{' / '.join(MODEL_LABELS)}")
        return model
    present = [m for m in ("cpm", "cpc", "cpa") if m in ch]
    if len(present) == 1:
        return present[0]
    if len(present) > 1:
        raise UserError(f"渠道「{name}」同时给了 {' / '.join(present)}，请用 model 明确成本口径（cpm / cpc / cpa / reach / fixed）之一。")
    raise UserError(f"渠道「{name}」缺少成本参数：请给出 cpm、cpc、cpa 之一，或声明 model=reach（仅曝光）/ fixed（固定投入）。")


def compute_allocation(plan: dict, *, scenarios_spec: str | None = None) -> dict:
    """校验 plan 并计算渠道分配、效果、总盘与情景。plan 结构见 --help。"""
    if not isinstance(plan, dict):
        raise UserError("plan 顶层必须是 JSON 对象")
    budget_raw = plan.get("budget")
    budget = round(parse_number(budget_raw, "budget（总预算）"), 2)
    unit = str(plan.get("unit") or "元").strip() or "元"
    reserve_pct = parse_ratio(plan.get("reserve_pct", 0), "reserve_pct（预备金比例）", allow_zero=True)
    if reserve_pct >= 1:
        raise UserError(f"reserve_pct 必须小于 1（当前 {reserve_pct:.4f}），不能把全部预算留作预备金。")
    gm_default = None
    if plan.get("gross_margin") is not None:
        gm_default = parse_ratio(plan.get("gross_margin"), "gross_margin（默认毛利率）")
    channels_raw = plan.get("channels")
    if not isinstance(channels_raw, list) or not channels_raw:
        raise UserError("channels 必须是非空数组，每项至少包含 name、share 与成本/转化参数。")

    specs: list[dict] = []
    names: set[str] = set()
    for i, ch in enumerate(channels_raw, start=1):
        if not isinstance(ch, dict):
            raise UserError(f"channels 第 {i} 项必须是 JSON 对象")
        name = str(ch.get("name") or "").strip()
        if not name:
            raise UserError(f"channels 第 {i} 项缺少 name（渠道名称）")
        if name in names:
            raise UserError(f"渠道名称重复：{name!r}；请合并或改名，避免预算与效果归属不清。")
        names.add(name)
        if "share" not in ch:
            raise UserError(f"渠道「{name}」缺少 share（占投放预算的比例，如 0.4 或 \"40%\"）。")
        share = parse_ratio(ch.get("share"), f"渠道「{name}」的 share")
        model = _infer_model(ch, name)
        gm = gm_default
        if ch.get("gross_margin") is not None:
            gm = parse_ratio(ch.get("gross_margin"), f"渠道「{name}」的 gross_margin")
        spec = {
            "name": name,
            "model": model,
            "share": share,
            "note": str(ch.get("note") or "").strip(),
            "gross_margin": gm,
            "cpm": None, "cpc": None, "cpa": None, "ctr": None, "cvr": None, "aov": None,
        }
        if model in ("cpm", "reach"):
            spec["cpm"] = parse_number(ch.get("cpm"), f"渠道「{name}」的 cpm（每千次曝光成本）")
        if model == "cpm":
            spec["ctr"] = parse_ratio(ch.get("ctr"), f"渠道「{name}」的 ctr")
        if model == "cpc":
            spec["cpc"] = parse_number(ch.get("cpc"), f"渠道「{name}」的 cpc（单次点击成本）")
        if model == "cpa":
            spec["cpa"] = parse_number(ch.get("cpa"), f"渠道「{name}」的 cpa（单均获客成本）")
        if model in ("cpm", "cpc"):
            spec["cvr"] = parse_ratio(ch.get("cvr"), f"渠道「{name}」的 cvr")
        if model in ("cpm", "cpc", "cpa"):
            spec["aov"] = parse_number(ch.get("aov"), f"渠道「{name}」的 aov（客单价）")
        specs.append(spec)

    total_share = sum(s["share"] for s in specs)
    if abs(total_share - 1.0) > 0.001:
        raise UserError(
            f"渠道 share 合计为 {total_share:.4f}（{total_share * 100:.2f}%），必须等于 1.0（100%）；"
            "请调整各渠道 share（允许 ±0.1 个百分点的舍入误差）。预备金用 reserve_pct 单独设置，不计入 share。"
        )

    # 预算取整：先定投放盘，再按金额四舍五入并把尾差计入占比最大的渠道，保证表格可对账。
    working = round(budget * (1.0 - reserve_pct), 2)
    reserve = round(budget - working, 2)
    raw_spends = [working * s["share"] for s in specs]
    spends = [round(x, 2) for x in raw_spends]
    residual = round(working - sum(spends), 2)
    if abs(residual) >= 0.005:
        idx = max(range(len(specs)), key=lambda i: specs[i]["share"])
        spends[idx] = round(spends[idx] + residual, 2)
    else:
        residual = 0.0
    # 极小预算下某个非最大渠道可能被舍入为 0：保留并告警。
    warnings: list[str] = []
    for s, sp in zip(specs, spends):
        if sp <= 0:
            warnings.append(f"渠道「{s['name']}」分摊金额 ≤ 0（预算过小或占比过低），请增大预算或合并渠道；该渠道效果按 0 计。")
            sp = max(sp, 0.0)
    spends = [max(x, 0.0) for x in spends]

    channel_rows: list[dict] = []
    converting: list[dict] = []
    for s, spend in zip(specs, spends):
        model = s["model"]
        impressions = clicks = orders = revenue = None
        if model == "cpm":
            impressions = spend / s["cpm"] * 1000.0
            clicks = impressions * s["ctr"]
            orders = clicks * s["cvr"]
            revenue = orders * s["aov"]
        elif model == "cpc":
            clicks = spend / s["cpc"]
            orders = clicks * s["cvr"]
            revenue = orders * s["aov"]
        elif model == "cpa":
            orders = spend / s["cpa"]
            revenue = orders * s["aov"]
        elif model == "reach":
            impressions = spend / s["cpm"] * 1000.0
        elif model == "fixed":
            pass
        gm = s["gross_margin"]
        gross_profit = (revenue * gm) if (revenue is not None and gm is not None) else None
        contribution = (gross_profit - spend) if gross_profit is not None else None
        cost_per_order = (spend / orders) if (orders is not None and orders > 0) else None
        roas = (revenue / spend) if (revenue is not None and spend > 0) else None
        row = {
            "name": s["name"],
            "model": model,
            "model_label": MODEL_LABELS[model],
            "note": s["note"],
            "share": s["share"],
            "spend": spend,
            "share_of_total": (spend / budget) if budget > 0 else None,
            "cpm": s["cpm"], "cpc": s["cpc"], "cpa": s["cpa"],
            "ctr": s["ctr"], "cvr": s["cvr"], "aov": s["aov"],
            "gross_margin": gm,
            "impressions": impressions, "clicks": clicks, "orders": orders, "revenue": revenue,
            "cost_per_order": cost_per_order, "roas": roas,
            "gross_profit": gross_profit, "contribution": contribution,
        }
        channel_rows.append(row)
        if model in ("cpm", "cpc", "cpa"):
            converting.append(row)

    has_converting = bool(converting)
    orders_total = sum(r["orders"] for r in converting if r["orders"] is not None) if has_converting else None
    revenue_total = sum(r["revenue"] for r in converting if r["revenue"] is not None) if has_converting else None
    impressions_total = sum(r["impressions"] for r in channel_rows if r["impressions"] is not None)
    clicks_total = sum(r["clicks"] for r in channel_rows if r["clicks"] is not None)
    all_margins_known = has_converting and all(r["gross_margin"] is not None for r in converting)
    gross_profit_total = (sum(r["gross_profit"] for r in converting) if all_margins_known else None)
    contribution_total = (gross_profit_total - working) if gross_profit_total is not None else None
    roas_total = (revenue_total / working) if (has_converting and revenue_total is not None and working > 0) else None
    cost_per_order_total = (working / orders_total) if (has_converting and orders_total and orders_total > 0) else None
    profit_roi_total = (contribution_total / working) if (contribution_total is not None and working > 0) else None

    if not has_converting:
        warnings.append("没有可归因收入的渠道（均为 reach / fixed）：只输出预算分配与曝光量，不计算收入、ROAS 与回本。")
    if has_converting and not all_margins_known:
        warnings.append("部分或全部收入渠道未提供 gross_margin：未计算整体毛利与回本，只输出收入与 ROAS；补上 gross_margin（顶层默认或分渠道）后才能判断是否回本。")
    for r in converting:
        if r["contribution"] is not None and r["contribution"] < 0:
            warnings.append(
                f"单渠道回本预警：「{r['name']}」预计毛利 {fmt_num(r['gross_profit'])} < 预算 {fmt_num(r['spend'])}，营销贡献为负；"
                "若它承担品牌/种草等间接目标，请在方案中写清间接价值与评估口径，否则应减投或调假设。"
            )
    if contribution_total is not None and contribution_total < 0:
        be_roas = (1.0 / (gross_profit_total / revenue_total)) if (gross_profit_total is not None and revenue_total) else None
        extra = f"（整体回本需收入 ROAS ≥ {fmt_ratio(be_roas)}）" if be_roas is not None else ""
        warnings.append(
            f"整体营销贡献为负：预计毛利 {fmt_num(gross_profit_total)} < 投放 {fmt_num(working)}{extra}；"
            "请调整预算/渠道结构、客单价、转化率或毛利率，或把目标改成品牌/线索等间接口径并单列评估。"
        )
    if has_converting and roas_total is not None and roas_total < 1:
        warnings.append(f"整体收入 ROAS 为 {fmt_ratio(roas_total)}（< 1）：预计收入低于投放花费，请检查目标与成本假设是否现实。")

    scenario_specs = parse_scenarios(scenarios_spec)
    scenario_rows: list[dict] = []
    for name, mult in scenario_specs:
        if has_converting:
            s_orders = (orders_total * mult) if orders_total is not None else None
            s_revenue = (revenue_total * mult) if revenue_total is not None else None
            s_gp = (gross_profit_total * mult) if gross_profit_total is not None else None
            s_contrib = (s_gp - working) if s_gp is not None else None
            s_roas = (s_revenue / working) if (s_revenue is not None and working > 0) else None
            s_profit_roi = (s_contrib / working) if (s_contrib is not None and working > 0) else None
        else:
            s_orders = s_revenue = s_gp = s_contrib = s_roas = s_profit_roi = None
        scenario_rows.append({
            "name": name, "multiplier": mult,
            "orders": s_orders, "revenue": s_revenue,
            "gross_profit": s_gp, "contribution": s_contrib,
            "roas": s_roas, "profit_roi": s_profit_roi,
        })

    result = {
        "ok": True,
        "mode": "allocate",
        "name": str(plan.get("name") or "渠道组合").strip() or "渠道组合",
        "unit": unit,
        "budget": budget,
        "reserve_pct": reserve_pct,
        "reserve": reserve,
        "working_budget": working,
        "channels": channel_rows,
        "totals": {
            "budget": budget,
            "reserve": reserve,
            "working_budget": working,
            "spend_allocated": sum(spends),
            "impressions": impressions_total,
            "clicks": clicks_total,
            "orders": orders_total,
            "revenue": revenue_total,
            "cost_per_order": cost_per_order_total,
            "roas": roas_total,
            "gross_profit": gross_profit_total,
            "contribution": contribution_total,
            "profit_roi": profit_roi_total,
        },
        "scenarios": scenario_rows,
        "warnings": warnings,
    }
    return result


def render_allocation_markdown(result: dict) -> str:
    unit = result["unit"]
    rows = result["channels"]
    t = result["totals"]
    lines: list[str] = []
    lines.append(f"# 营销预算与效果测算｜{result['name']}")
    lines.append("")
    lines.append(f"> 金额单位：{unit}（与输入一致）；预算分项四舍五入到 0.01，尾差计入占比最大的渠道，保证表格可对账。效果为输入假设的数学推演，不是效果承诺。")
    lines.append("")
    lines.append("## 一、预算分配")
    lines.append("")
    lines.append(f"| 渠道 | 模型 | 预算（{unit}） | 占总预算 | 占投放预算 | 说明 |")
    lines.append("| --- | --- | ---: | ---: | ---: | --- |")
    for r in rows:
        note = r["note"] or "—"
        lines.append(
            f"| {r['name']} | {r['model_label']} | {fmt_num(r['spend'])} | {fmt_pct(r['share_of_total'])} | {fmt_pct(r['share'])} | {note} |"
        )
    lines.append(f"| 预备金（{fmt_pct(result['reserve_pct'])}） | 机动 | {fmt_num(t['reserve'])} | {fmt_pct(t['reserve'] / t['budget'] if t['budget'] else None)} | — | 不参与投放测算，用于追加/应急 |")
    lines.append(f"| **合计** | — | **{fmt_num(t['budget'])}** | **100.00%** | — | 其中投放 {fmt_num(t['working_budget'])} + 预备金 {fmt_num(t['reserve'])} |")
    lines.append("")
    lines.append("## 二、效果预估（基准）")
    lines.append("")
    lines.append(f"| 渠道 | 曝光 | 点击 | 订单 | 收入（{unit}） | 单均获客成本 | ROAS | 毛利（{unit}） | 营销贡献（{unit}） |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        lines.append(
            f"| {r['name']} | {fmt_num(r['impressions'])} | {fmt_num(r['clicks'])} | {fmt_num(r['orders'])} | {fmt_num(r['revenue'])} | {fmt_num(r['cost_per_order'])} | {fmt_ratio(r['roas'])} | {fmt_num(r['gross_profit'])} | {fmt_num(r['contribution'])} |"
        )
    lines.append(
        f"| **合计** | **{fmt_num(t['impressions'])}** | **{fmt_num(t['clicks'])}** | **{fmt_num(t['orders'])}** | **{fmt_num(t['revenue'])}** | **{fmt_num(t['cost_per_order'])}** | **{fmt_ratio(t['roas'])}** | **{fmt_num(t['gross_profit'])}** | **{fmt_num(t['contribution'])}** |"
    )
    lines.append("")
    lines.append("说明：合计的“单均获客成本”“ROAS”以全部投放预算（含仅曝光、固定投入及预备金以外的投放盘）为分母；仅曝光/固定投入渠道不贡献订单与收入；预备金未计入效果。若某个渠道只做品牌曝光，单看其 ROAS 为“—”是正常的，应在方案中另设品牌指标（触达、搜索指数、品牌词检索等）并说明不归因收入。")
    lines.append("")
    lines.append("## 三、情景测算")
    lines.append("")
    lines.append("| 情景 | 转化效率系数 | 订单 | 收入（" + unit + "） | 毛利（" + unit + "） | 营销贡献（" + unit + "） | ROAS | 毛利 ROI |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for s in result["scenarios"]:
        lines.append(
            f"| {s['name']} | ×{s['multiplier']:.2f} | {fmt_num(s['orders'])} | {fmt_num(s['revenue'])} | {fmt_num(s['gross_profit'])} | {fmt_num(s['contribution'])} | {fmt_ratio(s['roas'])} | {fmt_pct(s['profit_roi'])} |"
        )
    lines.append("")
    lines.append("情景系数只作用于可归因收入渠道的订单量（视为转化效率综合变化），成本、曝光型/固定费用渠道不变；保守情景不是下限承诺，若实际 CVR/客单价更低应另行下修假设。")
    lines.append("")
    lines.append("## 四、渠道假设明细")
    lines.append("")
    lines.append("| 渠道 | 模型 | CPM | CPC | CPA | CTR | CVR | AOV | 毛利率 |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        lines.append(
            f"| {r['name']} | {r['model_label']} | {fmt_num(r['cpm'])} | {fmt_num(r['cpc'])} | {fmt_num(r['cpa'])} | {fmt_pct(r['ctr'])} | {fmt_pct(r['cvr'])} | {fmt_num(r['aov'])} | {fmt_pct(r['gross_margin'])} |"
        )
    lines.append("")
    lines.append("口径：CPM 模型按 曝光=预算÷CPM×1000、点击=曝光×CTR、订单=点击×CVR；CPC 模型按 点击=预算÷CPC、订单=点击×CVR；CPA 模型按 订单=预算÷CPA；收入=订单×AOV；毛利=收入×毛利率；营销贡献=毛利−该渠道预算。")
    lines.append("")
    lines.append("## 五、提示与风险")
    lines.append("")
    if result["warnings"]:
        for w in result["warnings"]:
            lines.append(f"- {w}")
    else:
        lines.append("- 未触发内置风险提示；仍需人工复核假设来源、口径与数据时效。")
    lines.append("")
    lines.append("> 测算边界：未计自然流量、复购/转介绍、跨渠道协同、退款/履约成本、税费与人力成本；若涉及现金约束，需另按回款与支出时点排现金流，不能用未来利润替代当前现金。")
    lines.append("")
    return "\n".join(lines)


def run_allocate_cli(args) -> int:
    if args.plan == "-":
        raw = sys.stdin.read()
        source = "标准输入"
    else:
        plan_path = Path(args.plan)
        if not plan_path.is_file():
            raise UserError(f"找不到 plan 文件：{args.plan}")
        raw = plan_path.read_text(encoding="utf-8-sig")
        source = args.plan
    try:
        plan = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UserError(f"plan 文件（{source}）不是有效 JSON：第 {exc.lineno} 行第 {exc.colno} 列：{exc.msg}") from exc
    result = compute_allocation(plan, scenarios_spec=args.scenarios)
    if args.format == "json":
        text = json.dumps(_round_json(result), ensure_ascii=False, indent=2)
    else:
        text = render_allocation_markdown(result)
    return _emit(text, args.out)


# ---------------------------------------------------------------------------
# 输出与路径安全
# ---------------------------------------------------------------------------


def resolve_safe_out(out: str) -> Path:
    """只允许写当前工作区内（或 cwd 下）的相对路径；拒绝绝对路径、盘符与 ..。"""
    raw = str(out).strip()
    if not raw:
        raise UserError("--out 不能为空")
    p = Path(raw)
    if p.is_absolute() or (len(raw) > 1 and raw[1] == ":") or raw.startswith("\\") or raw.startswith("//"):
        raise UserError(f"--out 必须是工作区内的相对路径，不能是绝对路径：{out!r}")
    if any(part == ".." for part in p.parts):
        raise UserError(f"--out 不能包含 ..（不允许写到工作区外）：{out!r}")
    cwd = Path.cwd().resolve()
    target = (cwd / p).resolve()
    try:
        target.relative_to(cwd)
    except ValueError as exc:
        raise UserError(f"--out 解析后不在当前工作区内：{out!r}") from exc
    if target == cwd:
        raise UserError("--out 必须指向文件而不是目录")
    return target


def _emit(text: str, out: str | None) -> int:
    if out:
        target = resolve_safe_out(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        print(f"已写入：{out}（{len(text)} 字符）")
    else:
        print(text)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plan_calc.py",
        description="营销方案预算与效果测算器：单渠道漏斗（funnel）与多渠道分配/情景（allocate）。离线、仅标准库；结果为假设推演，不是效果承诺。",
        epilog=(
            "示例：\n"
            "  python3 plan_calc.py funnel --budget 200000 --cpm 60 --ctr 0.03 --cvr 0.02 --aov 299 --gross-margin 0.6\n"
            "  python3 plan_calc.py funnel --target-revenue 500000 --cpm 60 --ctr 0.03 --cvr 0.02 --aov 299 --gross-margin 0.6\n"
            "  python3 plan_calc.py allocate --plan plan.json --format md --out budget-table.md\n"
            "  python3 plan_calc.py allocate --plan plan.json --scenarios 保守=0.75,基准=1.0,乐观=1.25 --format json\n"
            "比率可写小数或百分号字符串：0.03 等价于 \"3%\"。金额单位与输入一致。\n"
            "allocate 的 plan.json 结构：{\"name\":\"方案名\",\"unit\":\"元\",\"budget\":300000,\"reserve_pct\":0.1,\"gross_margin\":0.55,"
            "\"channels\":[{\"name\":\"小红书种草\",\"share\":0.4,\"model\":\"cpm\",\"cpm\":50,\"ctr\":0.04,\"cvr\":0.03,\"aov\":199},"
            "{\"name\":\"信息流\",\"share\":0.35,\"model\":\"cpc\",\"cpc\":1.2,\"cvr\":0.025,\"aov\":199},"
            "{\"name\":\"达人内容\",\"share\":0.25,\"model\":\"cpa\",\"cpa\":70,\"aov\":199}]}；"
            "model 还支持 reach（仅曝光，需 cpm）与 fixed（固定投入，不归因）。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    pf = sub.add_parser("funnel", help="单渠道漏斗：预算 → 效果，或目标收入 → 所需预算", description="单渠道漏斗测算。给出 --budget（正向）或 --target-revenue（反向）二选一。")
    g = pf.add_mutually_exclusive_group(required=True)
    g.add_argument("--budget", help="正向：计划投放预算（金额单位与输入一致）")
    g.add_argument("--target-revenue", dest="target_revenue", help="反向：希望该渠道带来的目标收入（增量口径需自行说明）")
    pf.add_argument("--cpm", required=True, help="每千次曝光成本（>0）")
    pf.add_argument("--ctr", required=True, help="曝光→点击率，如 0.03 或 3%%")
    pf.add_argument("--cvr", required=True, help="点击→订单转化率，如 0.02 或 2%%")
    pf.add_argument("--aov", required=True, help="客单价（>0）")
    pf.add_argument("--gross-margin", dest="gross_margin", help="毛利率（可选），如 0.6 或 60%%；不填则只算收入与 ROAS，不判断回本")
    pf.add_argument("--unit", default="元", help="展示用金额单位标签（默认：元；不做换算）")
    pf.add_argument("--format", choices=["md", "json"], default="md", help="输出格式（默认 md）")
    pf.add_argument("--out", help="写入工作区内相对路径文件（默认打印到标准输出）；拒绝绝对路径与 ..")
    pf.set_defaults(func=run_funnel_cli)

    pa = sub.add_parser("allocate", help="多渠道预算分配 + 效果预估 + 情景测算", description="读取 plan JSON，校验预算/占比/指标口径，输出预算分配表、效果预估表与情景表。渠道模型 model 可选 cpm / cpc / cpa / reach / fixed；结构示例见根命令 --help。")
    pa.add_argument("--plan", required=True, help="plan JSON 文件路径；用 - 从标准输入读取")
    pa.add_argument("--scenarios", help="情景系数：默认 保守=0.8,基准=1.0,乐观=1.2；可写 0.75,1.0,1.25 或 保守=0.75,基准=1.0,乐观=1.25")
    pa.add_argument("--format", choices=["md", "json"], default="md", help="输出格式（默认 md）")
    pa.add_argument("--out", help="写入工作区内相对路径文件（默认打印到标准输出）；拒绝绝对路径与 ..")
    pa.set_defaults(func=run_allocate_cli)
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except UserError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误：读写文件失败：{exc}", file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

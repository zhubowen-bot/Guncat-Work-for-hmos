#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行业研究可复核测算器（纯标准库，输出 UTF-8，默认打印可读文本，--json 供程序读取）。

子命令：
  cagr            CAGR：--start --end --years
  market-size     量价/驱动因子相乘（TAM/SAM 自建测算）：--driver "名称=数值" ... [--divide N]
  scenarios       三情景结果：--base --years --rates "乐观=25%,中性=15%,悲观=5%"
  concentration   CR3/CR5/HHI：--shares "0.32,0.21,0.15,0.10,0.08" [--percent]
  profit-pool     分环节利润池/毛利率剪刀差：--segment "上游材料:revenue=120,gm=45%"
  unit-economics  单位经济与盈亏平衡：--price --variable-cost --volume [--fixed-cost]
  dupont          ROE 杜邦拆解：--net-profit --revenue --assets --equity

所有公式在输出里给出；结果按输入精度显示，研究时请同时记录输入来源、口径与假设。
退出码：0 成功；2 输入/参数错误。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys


class MathError(Exception):
    pass


def force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def num(raw, label: str) -> float:
    text = str(raw).strip().replace(",", "").replace("，", "")
    try:
        value = float(text)
    except ValueError as exc:
        raise MathError(f"{label} 不是有效数字: {raw!r}") from exc
    if not math.isfinite(value):
        raise MathError(f"{label} 必须是有限数字: {raw!r}")
    return value


def rate(raw, label: str, *, allow_negative: bool = True) -> float:
    """解析比例：0.25 或 25% → 0.25；如果只写 25 且不带 %，按 25 处理并提示用小数/百分号（由调用方决定范围）。"""
    text = str(raw).strip()
    is_percent = text.endswith("%") or text.endswith("％")
    if is_percent:
        text = text[:-1].strip()
    value = num(text, label)
    if is_percent:
        value = value / 100.0
    if value < 0 and not allow_negative:
        raise MathError(f"{label} 不能为负: {raw!r}")
    return value


def parse_ratio_0_1(raw, label: str) -> float:
    """把 0-1 小数或百分比（45% 或 45）转为 0-1。"""
    text = str(raw).strip()
    if text.endswith("%") or text.endswith("％"):
        value = num(text[:-1], label) / 100.0
    else:
        value = num(text, label)
        if 1 < value <= 100:
            value = value / 100.0
    if value < 0 or value > 1:
        raise MathError(f"{label} 必须在 0%-100% 之间: {raw!r}")
    return value


def rnd(value: float, digits: int = 8):
    return round(value, digits)


def parse_growth(raw, label: str) -> float:
    """增长/衰退率：0.25、25%、-5% 都接受；只要求 > -100%。纯数字 >1 视为百分数（25 → 25%）。"""
    text = str(raw).strip()
    if text.endswith("%") or text.endswith("％"):
        value = num(text[:-1], label) / 100.0
    else:
        value = num(text, label)
        if 1 < abs(value) <= 100:
            value = value / 100.0
    if value <= -1.0:
        raise MathError(f"{label} 必须 > -100%（不能跌到 0 或以下）: {raw!r}")
    if value > 5.0:
        raise MathError(f"{label} 超过 500% 的年复合增速，请核对是否为百分数/小数写错: {raw!r}")
    return value


def cmd_cagr(args) -> dict:
    start = num(args.start, "start")
    end = num(args.end, "end")
    years = num(args.years, "years")
    if start <= 0:
        raise MathError("start 必须 > 0")
    if end < 0:
        raise MathError("end 不能为负")
    if years <= 0:
        raise MathError("years 必须 > 0")
    multiple = end / start
    cagr = multiple ** (1.0 / years) - 1.0
    return {
        "formula": "(end / start) ^ (1 / years) - 1",
        "start": start, "end": end, "years": int(years) if float(years).is_integer() else years,
        "multiple": rnd(multiple, 6), "cagr": rnd(cagr, 8), "cagr_pct": rnd(cagr * 100, 4),
    }


def parse_drivers(items: list[str]) -> list[dict]:
    if not items:
        raise MathError("至少提供一个 --driver '名称=数值'")
    drivers = []
    for item in items:
        if "=" not in item:
            raise MathError(f"--driver 必须为 '名称=数值'，收到: {item!r}")
        name, raw = item.split("=", 1)
        name = name.strip()
        if not name:
            raise MathError(f"--driver 缺少名称: {item!r}")
        raw_value = raw.strip()
        if raw_value.endswith("%") or raw_value.endswith("％"):
            value = num(raw_value[:-1], f"driver[{name}]") / 100.0
        else:
            value = num(raw_value, f"driver[{name}]")
        drivers.append({"name": name, "value": value})
    return drivers


def cmd_market_size(args) -> dict:
    drivers = parse_drivers(args.driver)
    divide = num(args.divide, "divide")
    if divide <= 0:
        raise MathError("divide 必须 > 0（单位换算除数）")
    raw_product = 1.0
    for driver in drivers:
        raw_product *= driver["value"]
    result = raw_product / divide
    names = " × ".join(d["name"] for d in drivers)
    formula = f"{names}" + (f" ÷ {args.divide}" if divide != 1 else "")
    payload = {
        "formula": formula,
        "drivers": [{"name": d["name"], "value": d["value"]} for d in drivers],
        "raw_product": rnd(raw_product, 8),
        "divide": divide,
        "result": rnd(result, 8),
        "note": "结果单位 = 各驱动项单位的乘积再除以 divide；请确保量纲一致并在报告注明假设。",
    }
    if args.label:
        payload["label"] = args.label
    return payload


def cmd_scenarios(args) -> dict:
    base = num(args.base, "base")
    years = num(args.years, "years")
    if base < 0:
        raise MathError("base 不能为负")
    if years <= 0:
        raise MathError("years 必须 > 0")
    parts = [p.strip() for p in re.split(r"[,，;；]", args.rates) if p.strip()]
    if not parts:
        raise MathError("--rates 至少包含一个 '情景=年复合增速'")
    scenarios = []
    for part in parts:
        if "=" not in part:
            raise MathError(f"--rates 每项必须为 '情景=增速'，收到: {part!r}")
        name, raw = part.split("=", 1)
        name = name.strip()
        if not name:
            raise MathError(f"--rates 缺少情景名: {part!r}")
        growth = parse_growth(raw, f"rates[{name}]")
        value = base * (1.0 + growth) ** years
        scenarios.append({
            "name": name, "cagr": rnd(growth, 8), "cagr_pct": rnd(growth * 100, 4),
            "value": rnd(value, 6), "multiple": rnd((1.0 + growth) ** years, 6),
        })
    return {
        "formula": "base × (1 + cagr) ^ years",
        "base": base, "years": int(years) if float(years).is_integer() else years,
        "scenarios": scenarios,
    }


def cmd_concentration(args) -> dict:
    tokens = [t for t in re.split(r"[,，\s]+", args.shares.strip()) if t]
    if not tokens:
        raise MathError("--shares 至少提供一个份额")
    shares = []
    for token in tokens:
        value = num(token, "shares")
        if args.percent:
            value = value / 100.0
        elif value > 1:
            raise MathError(f"份额 {token!r} > 1：请用 0-1 小数，或加 --percent 表示百分数")
        if value < 0 or value > 1:
            raise MathError(f"份额必须在 0-1（或 0%-100%）之间: {token!r}")
        shares.append(value)
    total = sum(shares)
    if total > 1.0 + 1e-6:
        raise MathError(f"份额合计超过 100%: {rnd(total * 100, 4)}%")
    if total <= 0:
        raise MathError("份额合计必须 > 0")
    ordered = sorted(shares, reverse=True)
    cr3 = sum(ordered[:3])
    cr5 = sum(ordered[:5])
    hhi = sum(s * s for s in shares) * 10000.0
    return {
        "formula": "CRn = 前 n 大份额之和；HHI = Σ(份额×100)^2（0-10000）",
        "shares_sorted": [rnd(s, 6) for s in ordered],
        "count": len(shares),
        "share_sum": rnd(total, 8),
        "remaining_share": rnd(max(0.0, 1.0 - total), 8),
        "cr3": rnd(cr3, 8), "cr3_pct": rnd(cr3 * 100, 4),
        "cr5": rnd(cr5, 8), "cr5_pct": rnd(cr5 * 100, 4),
        "hhi": rnd(hhi, 4),
    }


def parse_segments(items: list[str]) -> list[dict]:
    if not items:
        raise MathError("至少提供一个 --segment '环节:revenue=数值,gm=毛利率'")
    segments = []
    for item in items:
        if ":" not in item and "：" not in item:
            raise MathError(f"--segment 格式应为 '环节:revenue=数值,gm=毛利率'，收到: {item!r}")
        name, rest = re.split(r"[:：]", item, maxsplit=1)
        name = name.strip()
        if not name:
            raise MathError(f"--segment 缺少环节名: {item!r}")
        fields: dict[str, str] = {}
        for pair in re.split(r"[,，]", rest):
            pair = pair.strip()
            if not pair:
                continue
            if "=" not in pair:
                raise MathError(f"--segment 的字段必须为 key=value: {pair!r}")
            key, value = pair.split("=", 1)
            key = key.strip().lower()
            if key == "gross_margin":
                key = "gm"
            if key not in ("revenue", "gm"):
                raise MathError(f"--segment 不支持字段 {key!r}；只支持 revenue 与 gm（或 gross_margin）")
            fields[key] = value.strip()
        if "revenue" not in fields or "gm" not in fields:
            raise MathError(f"--segment 必须同时给 revenue 与 gm: {item!r}")
        revenue = num(fields["revenue"], f"segment[{name}].revenue")
        if revenue < 0:
            raise MathError(f"segment[{name}].revenue 不能为负")
        gm = parse_ratio_0_1(fields["gm"], f"segment[{name}].gm")
        segments.append({"name": name, "revenue": revenue, "gm": gm, "gross_profit": revenue * gm})
    return segments


def cmd_profit_pool(args) -> dict:
    segments = parse_segments(args.segment)
    total_revenue = sum(s["revenue"] for s in segments)
    total_gp = sum(s["gross_profit"] for s in segments)
    if total_revenue <= 0:
        raise MathError("各环节收入合计必须 > 0")
    if total_gp <= 0:
        raise MathError("各环节毛利合计必须 > 0，无法计算利润池占比")
    rows = []
    for s in segments:
        rows.append({
            "name": s["name"], "revenue": rnd(s["revenue"], 6), "gm": rnd(s["gm"], 6),
            "gross_profit": rnd(s["gross_profit"], 6),
            "revenue_share": rnd(s["revenue"] / total_revenue, 6),
            "gross_profit_share": rnd(s["gross_profit"] / total_gp, 6),
        })
    high = max(segments, key=lambda s: s["gm"])
    low = min(segments, key=lambda s: s["gm"])
    top_profit = max(segments, key=lambda s: s["gross_profit"])
    return {
        "formula": "环节毛利 = 收入 × 毛利率；毛利占比 = 环节毛利 / Σ环节毛利；毛利率剪刀差 = 最高毛利率 − 最低毛利率",
        "segments": rows,
        "total_revenue": rnd(total_revenue, 6),
        "total_gross_profit": rnd(total_gp, 6),
        "weighted_gm": rnd(total_gp / total_revenue, 6),
        "highest_margin_segment": high["name"],
        "lowest_margin_segment": low["name"],
        "margin_spread": rnd(high["gm"] - low["gm"], 6),
        "highest_profit_segment": top_profit["name"],
    }


def cmd_unit_economics(args) -> dict:
    price = num(args.price, "price")
    variable_cost = num(args.variable_cost, "variable-cost")
    fixed_cost = num(args.fixed_cost, "fixed-cost")
    volume = num(args.volume, "volume")
    if price <= 0:
        raise MathError("price 必须 > 0")
    if variable_cost < 0:
        raise MathError("variable-cost 不能为负")
    if fixed_cost < 0:
        raise MathError("fixed-cost 不能为负")
    if volume < 0:
        raise MathError("volume 不能为负")
    contribution = price - variable_cost
    revenue = price * volume
    profit = contribution * volume - fixed_cost
    if contribution > 0:
        breakeven_volume = fixed_cost / contribution
    else:
        breakeven_volume = 0.0 if fixed_cost == 0 else None
    return {
        "formula": "单位贡献 = price − variable-cost；盈亏平衡销量 = fixed-cost ÷ 单位贡献；利润 = 单位贡献 × volume − fixed-cost",
        "price": price, "variable_cost": variable_cost, "fixed_cost": fixed_cost, "volume": volume,
        "contribution_per_unit": rnd(contribution, 6),
        "contribution_margin_pct": rnd(contribution / price * 100, 4),
        "revenue": rnd(revenue, 6),
        "profit": rnd(profit, 6),
        "profit_margin_pct": rnd(profit / revenue * 100, 4) if revenue > 0 else None,
        "breakeven_volume": None if breakeven_volume is None else rnd(breakeven_volume, 6),
        "breakeven_revenue": None if breakeven_volume is None else rnd(breakeven_volume * price, 6),
        "note": "单位贡献 ≤ 0 且存在固定成本时，无论销量多少都无法达到盈亏平衡。" if (contribution <= 0 and fixed_cost > 0) else "",
    }


def cmd_dupont(args) -> dict:
    net_profit = num(args.net_profit, "net-profit")
    revenue = num(args.revenue, "revenue")
    assets = num(args.assets, "assets")
    equity = num(args.equity, "equity")
    if revenue <= 0:
        raise MathError("revenue 必须 > 0")
    if assets <= 0:
        raise MathError("assets 必须 > 0")
    if equity <= 0:
        raise MathError("equity 必须 > 0（负权益/资不抵债不适用常规杜邦拆解，请单独分析）")
    net_margin = net_profit / revenue
    asset_turnover = revenue / assets
    equity_multiplier = assets / equity
    roe = net_margin * asset_turnover * equity_multiplier
    return {
        "formula": "ROE = 净利率 × 总资产周转率 × 权益乘数 = (net-profit/revenue) × (revenue/assets) × (assets/equity)",
        "net_margin": rnd(net_margin, 8), "net_margin_pct": rnd(net_margin * 100, 4),
        "asset_turnover": rnd(asset_turnover, 8),
        "equity_multiplier": rnd(equity_multiplier, 8),
        "roe": rnd(roe, 8), "roe_pct": rnd(roe * 100, 4),
        "roe_direct": rnd(net_profit / equity, 8),
        "roa_pct": rnd(net_profit / assets * 100, 4),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="market_math.py",
        description="行业研究可复核测算器：CAGR、市场规模量价测算、三情景、CR/HHI、利润池、单位经济、ROE 杜邦。",
        epilog="所有结果仅为输入假设下的算术结果；输入数值须来自可溯源来源，测算假设请在报告中显式说明。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("cagr", help="复合年增长率 CAGR")
    p.add_argument("--start", required=True, help="期初值（>0）")
    p.add_argument("--end", required=True, help="期末值（≥0）")
    p.add_argument("--years", required=True, help="年数（>0）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_cagr)

    p = sub.add_parser("market-size", help="量价或驱动因子相乘（TAM/SAM 自建测算）")
    p.add_argument("--driver", action="append", default=[], help="驱动因子 '名称=数值'，可重复（如 '销量(万台)=1200'）")
    p.add_argument("--divide", default="1", help="乘积后再除以该数做单位换算，默认 1")
    p.add_argument("--label", default="", help="结果标签（如 TAM/SAM/SOM）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_market_size)

    p = sub.add_parser("scenarios", help="三情景推演：按不同年复合增速计算期末值")
    p.add_argument("--base", required=True, help="基期值")
    p.add_argument("--years", required=True, help="年数（>0）")
    p.add_argument("--rates", required=True, help="'乐观=25%%,中性=15%%,悲观=-5%%'（可用小数或百分号；支持负增长；逗号/分号分隔）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_scenarios)

    p = sub.add_parser("concentration", help="CR3/CR5/HHI 集中度")
    p.add_argument("--shares", required=True, help="份额列表，如 '0.32,0.21,0.15,0.10,0.08'")
    p.add_argument("--percent", action="store_true", help="输入为百分数（如 32,21,15 表示 32%% 等）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_concentration)

    p = sub.add_parser("profit-pool", help="分环节利润池与毛利率剪刀差")
    p.add_argument("--segment", action="append", default=[], help="'环节:revenue=数值,gm=毛利率'，可重复；毛利率支持 0.45 或 45%%")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_profit_pool)

    p = sub.add_parser("unit-economics", help="单位经济、利润与盈亏平衡")
    p.add_argument("--price", required=True, help="单位售价（>0）")
    p.add_argument("--variable-cost", required=True, help="单位变动成本（≥0）")
    p.add_argument("--fixed-cost", default="0", help="固定成本总额，默认 0")
    p.add_argument("--volume", required=True, help="销量（≥0）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_unit_economics)

    p = sub.add_parser("dupont", help="ROE 杜邦拆解（净利率 × 周转率 × 权益乘数）")
    p.add_argument("--net-profit", required=True, help="净利润（可为负）")
    p.add_argument("--revenue", required=True, help="营业收入（>0）")
    p.add_argument("--assets", required=True, help="总资产（>0）")
    p.add_argument("--equity", required=True, help="归母/股东权益（>0）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(handler=cmd_dupont)
    return parser


def print_human(command: str, payload: dict) -> None:
    print(f"[market_math] {command}")
    for key, value in payload.items():
        if key in ("ok", "command"):
            continue
        if isinstance(value, list):
            print(f"{key}:")
            for item in value:
                if isinstance(item, dict):
                    print("  - " + " | ".join(f"{k}={v}" for k, v in item.items()))
                else:
                    print(f"  - {item}")
        elif isinstance(value, float):
            print(f"{key}: {value}")
        else:
            print(f"{key}: {value}")


def main(argv=None) -> int:
    force_utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        result = args.handler(args)
    except MathError as exc:
        if args.json:
            print(json.dumps({"ok": False, "command": args.command, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"[market_math] 错误: {exc}", file=sys.stderr)
        return 2
    payload = {"ok": True, "command": args.command, **result}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_human(args.command, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

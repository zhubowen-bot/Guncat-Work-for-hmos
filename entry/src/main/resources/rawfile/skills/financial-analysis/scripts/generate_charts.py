#!/usr/bin/env python3
"""生成财务分析图表（PNG）：核心指标对比、盈利能力条形图、负债权益结构环形图。

用法:
  python3 generate_charts.py raw.json [--ratios ratios.json] [--output-dir charts]
                                  [--manifest charts/manifest.json] [--lang auto|zh|en]

说明:
  * 依赖 matplotlib（Agg 后端，无需 GUI）。未安装时给出可读错误并退出码 3。
  * 自动探测中文字体；找不到时（--lang auto）退回英文标签，保证图不出现方框乱码。
  * 缺失数据的图会跳过并写入 manifest.skipped，不中断其它图。
  * manifest 记录生成图片路径，供 render_report.py 合并。
"""
from __future__ import annotations

import argparse
import json
import os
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
EXIT_DEP = 3

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.font_manager as fm
    import matplotlib.pyplot as plt
except Exception as exc:  # pragma: no cover - 取决于运行环境
    print(f"[generate_charts] 错误: 需要 matplotlib 才能生成图表（{exc}）。可跳过图表直接用 render_report.py 出报告。", file=sys.stderr)
    sys.exit(EXIT_DEP)

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from calculate_ratios import compute_ratios
except Exception as exc:  # pragma: no cover
    print(f"[generate_charts] 错误: 无法导入 calculate_ratios.py: {exc}", file=sys.stderr)
    sys.exit(EXIT_INPUT)

COLOR_NAVY = "#0f3460"
COLOR_DARK = "#16213e"
COLOR_ACCENT = "#e94560"
COLOR_PURPLE = "#533483"
COLOR_GREEN = "#15803d"
COLOR_LIGHT_BLUE = "#3498db"
COLOR_ORANGE = "#d97706"
COLOR_GRID = "#cbd5e1"
CHART_DPI = 150

CJK_CANDIDATES = [
    "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC",
    "Hiragino Sans GB", "WenQuanYi Micro Hei", "WenQuanYi Zen Hei", "Source Han Sans SC",
    "Arial Unicode MS", "Heiti TC", "STHeiti", "Songti SC",
]


def setup_chinese_font():
    """返回可用的中文字体名或 None。"""
    available = {f.name for f in fm.fontManager.ttflist}
    for name in CJK_CANDIDATES:
        if name in available:
            plt.rcParams["font.sans-serif"] = [name, "DejaVu Sans", "sans-serif"]
            plt.rcParams["font.family"] = "sans-serif"
            plt.rcParams["axes.unicode_minus"] = False
            return name
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return None


def _safe_float(v):
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _scale_for(values):
    """按最大绝对值选缩放因子与中英文单位。"""
    vals = [abs(v) for v in values if v is not None]
    m = max(vals) if vals else 0.0
    if m >= 1e8:
        return 1e8, "亿元", "100M"
    if m >= 1e4:
        return 1e4, "万元", "10K"
    return 1.0, "元", "units"


def _currency_prefix(currency, scale, lang):
    if lang == "en":
        return ""
    if currency == "CNY":
        return scale
    if currency == "HKD":
        return scale.replace("元", "港元")
    if currency == "USD":
        return scale.replace("元", "美元")
    return currency + scale


def _new_fig(w, h):
    fig, ax = plt.subplots(figsize=(w, h))
    fig.patch.set_facecolor("white")
    return fig, ax


def _style(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(color=COLOR_GRID, linestyle="--", alpha=0.55, linewidth=0.8)
    ax.set_axisbelow(True)


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, dpi=CHART_DPI, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def chart_overview(cur, prev, meta, out_dir, lang, zh_font):
    keys = ["revenue", "net_profit", "operating_cash_flow"]
    z0 = {"revenue": "营业收入", "net_profit": "归母净利润", "operating_cash_flow": "经营现金流"}
    z1 = {"revenue": "Revenue", "net_profit": "Net profit", "operating_cash_flow": "Operating cash flow"}
    labels = [z0[k] if lang == "zh" else z1[k] for k in keys]
    curr_vals = [_safe_float(cur.get(k)) for k in keys]
    prev_vals = [_safe_float(prev.get(k)) for k in keys]
    # 上期仅在与本期同指标都有值时才画
    pair = [i for i in range(len(keys)) if curr_vals[i] is not None]
    if not pair:
        return None, "缺少营业收入/净利润/经营现金流，无法绘制核心指标图"
    has_prev = any(prev_vals[i] is not None for i in pair)
    div, zunit, eunit = _scale_for([curr_vals[i] for i in pair] + ([prev_vals[i] for i in pair if prev_vals[i] is not None] if has_prev else []))
    unit = _currency_prefix(meta.get("currency", "CNY"), zunit, lang) if lang == "zh" else eunit
    company = meta.get("company_name") or ""
    year = meta.get("report_year") or ""
    fig, ax = _new_fig(10, 5.6)
    x = list(range(len(pair)))
    w = 0.36
    if has_prev:
        pv = [((prev_vals[i] or 0.0) / div) for i in pair]
        cv = [(curr_vals[i] or 0.0) / div for i in pair]
        b1 = ax.bar([i - w / 2 for i in x], pv, width=w, color="#93c5fd", edgecolor="white", label=(f"上年" if lang == "zh" else "Prior year"))
        b2 = ax.bar([i + w / 2 for i in x], cv, width=w, color=COLOR_NAVY, edgecolor="white", label=(f"{year}年" if lang == "zh" and year else ("Current year" if lang == "en" else "本期")))
        for bars, vals, color in ((b1, pv, "#2563eb"), (b2, cv, COLOR_DARK)):
            for rect, v in zip(bars, vals):
                if abs(v) < 1e-12:
                    continue
                ax.text(rect.get_x() + rect.get_width() / 2, v, f"{v:.1f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=color)
        ax.legend(loc="upper right", fontsize=9, frameon=False)
    else:
        cv = [(curr_vals[i] or 0.0) / div for i in pair]
        colors = [COLOR_NAVY, COLOR_ACCENT, COLOR_GREEN]
        bars = ax.bar(x, cv, width=0.5, color=[colors[i % len(colors)] for i in range(len(pair))], edgecolor="white")
        for rect, v in zip(bars, cv):
            if abs(v) < 1e-12:
                continue
            ax.text(rect.get_x() + rect.get_width() / 2, v, f"{v:.1f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=9, color=COLOR_DARK)
    ax.set_xticks(x)
    ax.set_xticklabels([labels[i] for i in pair], fontsize=10)
    ax.axhline(0, color="#64748b", linewidth=0.8)
    ax.set_ylabel(("金额（" + unit + "）") if lang == "zh" else ("Amount (" + unit + ")"), fontsize=10)
    title = (f"{company} {year} 核心财务指标".strip() if lang == "zh" else f"{company} {year} — Key financials".strip())
    ax.set_title(title, fontsize=13, fontweight="bold", color=COLOR_DARK)
    _style(ax)
    path = os.path.join(out_dir, "financial_overview.png")
    _save(fig, path)
    return {"path": path.replace(os.sep, "/"), "title": title, "alt": title, "unit": zunit if lang == "zh" else eunit}, None


def chart_profitability(ratios_d, meta, out_dir, lang, zh_font):
    r = ratios_d["ratios"]
    keys = ["gross_margin", "net_margin", "roe", "debt_ratio", "ocf_to_net_profit"]
    z0 = {"gross_margin": "毛利率", "net_margin": "净利率", "roe": "ROE", "debt_ratio": "资产负债率", "ocf_to_net_profit": "净现比"}
    z1 = {"gross_margin": "Gross margin", "net_margin": "Net margin", "roe": "ROE", "debt_ratio": "Debt ratio", "ocf_to_net_profit": "OCF / net profit"}
    items = [(k, r.get(k)) for k in keys if r.get(k) is not None]
    if not items:
        return None, "比率数据不足，无法绘制盈利能力图"
    labels = [z0[k] if lang == "zh" else z1[k] for k, _ in items]
    vals = [v * 100.0 for _, v in items]
    colors = [COLOR_NAVY, COLOR_LIGHT_BLUE, COLOR_GREEN, COLOR_ACCENT, COLOR_PURPLE][: len(items)]
    fig, ax = _new_fig(9.6, max(3.6, 1.0 + 0.62 * len(items)))
    y = list(range(len(items)))
    bars = ax.barh(y, vals, color=colors, height=0.55, edgecolor="white")
    lo = min(vals)
    hi = max(vals)
    span = max(hi - min(0.0, lo), 1.0)
    ax.set_xlim(min(0.0, lo) - 0.08 * span, hi + 0.22 * span)
    for rect, v in zip(bars, vals):
        if v >= 0:
            ax.text(rect.get_width() + 0.01 * span, rect.get_y() + rect.get_height() / 2, f"{v:.1f}%", va="center", ha="left", fontsize=9.5, fontweight="bold", color=COLOR_DARK)
        else:
            ax.text(rect.get_width() - 0.01 * span, rect.get_y() + rect.get_height() / 2, f"{v:.1f}%", va="center", ha="right", fontsize=9.5, fontweight="bold", color=COLOR_DARK)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=10)
    ax.axvline(0, color="#64748b", linewidth=0.8)
    ax.set_xlabel("百分比 (%)" if lang == "zh" else "Percent (%)", fontsize=10)
    company = meta.get("company_name") or ""
    year = meta.get("report_year") or ""
    title = (f"{company} {year} 盈利能力与杠杆指标" if lang == "zh" else f"{company} {year} — Profitability & leverage").strip()
    ax.set_title(title, fontsize=13, fontweight="bold", color=COLOR_DARK)
    _style(ax)
    ax.grid(axis="y", visible=False)
    path = os.path.join(out_dir, "profitability.png")
    _save(fig, path)
    return {"path": path.replace(os.sep, "/"), "title": title, "alt": title}, None


def chart_asset_structure(cur, meta, out_dir, lang, zh_font):
    liab = _safe_float(cur.get("total_liabilities"))
    eq = _safe_float(cur.get("total_equity"))
    if eq is None:
        eq = _safe_float(cur.get("equity"))
    if liab is None or eq is None:
        return None, "缺少负债或所有者权益，无法绘制结构图"
    if liab < 0 or eq < 0 or (liab + eq) <= 0:
        return None, "负债/权益为负或合计为 0，结构图不具意义"
    total = liab + eq
    div, zunit, eunit = _scale_for([liab, eq, total])
    unit = _currency_prefix(meta.get("currency", "CNY"), zunit, lang) if lang == "zh" else eunit
    if lang == "zh":
        names = ["负债", "所有者权益"]
        labels = [f"负债\n{liab / div:.2f}{unit}", f"所有者权益\n{eq / div:.2f}{unit}"]
        center_top = "负债 + 权益"
        title = f"{meta.get('company_name') or ''} {meta.get('report_year') or ''} 资产结构（负债与所有者权益）".strip()
    else:
        names = ["Liabilities", "Equity"]
        labels = [f"Liabilities\n{liab / div:.2f} {unit}", f"Equity\n{eq / div:.2f} {unit}"]
        center_top = "Liabilities + equity"
        title = f"{meta.get('company_name') or ''} {meta.get('report_year') or ''} — Capital structure".strip()
    fig, ax = _new_fig(7.2, 6.4)
    sizes = [liab, eq]
    # 极小占比时避免标签重叠：仍绘制，标签放到图例
    wedges, texts, autotexts = ax.pie(
        sizes, autopct=lambda p: f"{p:.1f}%" if p >= 3 else "", startangle=90,
        colors=[COLOR_ACCENT, COLOR_NAVY], explode=(0.02, 0.02), pctdistance=0.76,
        wedgeprops={"linewidth": 2, "edgecolor": "white"},
    )
    for t in autotexts:
        t.set_color("white")
        t.set_fontsize(11)
        t.set_fontweight("bold")
    ax.add_artist(plt.Circle((0, 0), 0.55, fc="white"))
    ax.text(0, 0.08, center_top, ha="center", va="center", fontsize=10.5, color="#475569")
    ax.text(0, -0.10, f"{total / div:.2f}{unit}" if lang == "zh" else f"{total / div:.2f} {unit}", ha="center", va="center", fontsize=15, fontweight="bold", color=COLOR_DARK)
    ax.legend(wedges, labels, loc="lower center", bbox_to_anchor=(0.5, -0.12), ncol=2, fontsize=9.5, frameon=False)
    ax.set_title(title, fontsize=12.5, fontweight="bold", color=COLOR_DARK, pad=16)
    ax.axis("equal")
    path = os.path.join(out_dir, "asset_structure.png")
    fig.tight_layout()
    fig.savefig(path, dpi=CHART_DPI, facecolor="white", bbox_inches="tight")
    plt.close(fig)
    return {"path": path.replace(os.sep, "/"), "title": title, "alt": title}, None


def generate_charts(raw, ratios_d=None, out_dir="charts", lang="auto"):
    if ratios_d is None:
        ratios_d = compute_ratios(raw)
    cur = ratios_d["raw"]["current"]
    prev = ratios_d["raw"]["previous"]
    meta = ratios_d["meta"]
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    zh_font = setup_chinese_font()
    warnings = []
    if lang == "auto":
        lang = "zh" if zh_font else "en"
        if not zh_font:
            warnings.append("未找到可用中文字体，已自动改用英文标签。")
    elif lang == "zh" and not zh_font:
        lang = "en"
        warnings.append("未找到可用中文字体，图表标签改用英文。")
    manifest = {"language": lang, "font": zh_font if lang == "zh" else "DejaVu Sans", "charts": {}, "skipped": [], "warnings": warnings}
    for name, fn in (
        ("financial_overview", lambda: chart_overview(cur, prev, meta, out_dir, lang, zh_font)),
        ("profitability", lambda: chart_profitability(ratios_d, meta, out_dir, lang, zh_font)),
        ("asset_structure", lambda: chart_asset_structure(cur, meta, out_dir, lang, zh_font)),
    ):
        try:
            entry, skip_reason = fn()
        except Exception as exc:  # 单图失败不拖垮全部
            entry, skip_reason = None, f"生成失败: {exc}"
        if entry is not None:
            manifest["charts"][name] = entry
        else:
            manifest["skipped"].append({"chart": name, "reason": skip_reason})
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="根据 raw/ratios JSON 生成财务图表（PNG）并输出 manifest。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 generate_charts.py extracted.json --ratios ratios.json --output-dir charts --manifest charts/manifest.json\n"
            "  python3 generate_charts.py extracted.json --output-dir charts --lang en\n"
        ),
    )
    parser.add_argument("raw", nargs="?", help="raw 财务数据 JSON")
    parser.add_argument("--input", "-i", dest="raw_opt", help="raw 财务数据 JSON（与位置参数二选一）")
    parser.add_argument("--ratios", help="calculate_ratios.py 输出的 ratios.json（缺省时内部计算）")
    parser.add_argument("--output-dir", "-d", default="charts", help="图表输出目录，默认 charts")
    parser.add_argument("--manifest", "-m", help="manifest JSON 输出路径；缺省只打印到 stdout")
    parser.add_argument("--lang", default="auto", choices=["auto", "zh", "en"], help="图表标签语言：auto 按字体可用性选择")
    args = parser.parse_args(argv)
    raw_path = args.raw or args.raw_opt
    if not raw_path and not args.ratios:
        parser.error("需要提供 raw JSON 或 --ratios")
    try:
        ratios_d = None
        raw = None
        if args.ratios:
            ratios_d = json.loads(Path(args.ratios).read_text(encoding="utf-8-sig"))
            if "ratios" not in ratios_d or "raw" not in ratios_d:
                raise ValueError("ratios 文件缺少 ratios/raw 字段，请使用 calculate_ratios.py 的输出")
            if raw_path:
                raw = json.loads(Path(raw_path).read_text(encoding="utf-8-sig"))
        else:
            raw = json.loads(Path(raw_path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        print(f"[generate_charts] 错误: 文件不存在: {exc.filename}", file=sys.stderr)
        return EXIT_INPUT
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"[generate_charts] 错误: {exc}", file=sys.stderr)
        return EXIT_INPUT
    manifest = generate_charts(raw, ratios_d, out_dir=args.output_dir, lang=args.lang)
    if args.manifest:
        out = Path(args.manifest)
        if out.parent and str(out.parent) not in ("", "."):
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

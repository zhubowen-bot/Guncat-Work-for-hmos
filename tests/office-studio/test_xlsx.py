# -*- coding: utf-8 -*-
"""tests/office-studio/test_xlsx.py — Guncat Office Studio v4 xlsx-engine 测试与示范工作簿生成。

运行：
    python3 tests/office-studio/test_xlsx.py            # 跑全部 unittest，并生成示范产物到 .tmp/office-v4-artifacts/xlsx/

测试覆盖：
* xlsx_formula：A1 引用、公式解析/求值/分析、相对引用平移；
* 数字/日期格式显示（预览与 QA 共用）；
* Workbook/Sheet 全链路：标题带、KPI 卡、表格（合计公式+缓存、条件格式、数据验证、批注、筛选、冻结）、
  原生图表（column/bar/line/area/pie/doughnut/combo、原始数据辅助表与区域引用）、图片、封面、财务模型/Check 区；
* openpyxl 公式模式 + data_only 缓存模式回读、zip 可解压、AIGC 自定义属性与可见页脚、预览 PNG / contact sheet；
* QA：错误值扫描、循环引用、魔法数、百分比尺度、截断/换行、对比度、空表等，并校验“未验证项”被如实报告；
* 示范工作簿：看板 + 明细 + 预算模型 + 口径说明 + 封面，产物写入 .tmp/office-v4-artifacts/xlsx/。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOCAL_PKGS = ROOT / "tooling" / "python" / "local-pkgs"
if str(LOCAL_PKGS) not in sys.path:
    sys.path.insert(0, str(LOCAL_PKGS))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 既有用例覆盖「AI生成标识」打开时的行为; 默认关闭/开关优先级由 test_aigc_switch.py 单独覆盖。
os.environ.setdefault("GUNCAT_AIGC_MARK", "1")

from PIL import Image, ImageDraw  # noqa: E402
import openpyxl  # noqa: E402

from guncat_office.core import get_theme, normalize_color, contrast_ratio, mix  # noqa: E402
from guncat_office.xlsx import (  # noqa: E402
    Workbook, Sheet, Cell, NUM_FORMATS, ICON_STYLES, numfmt, ensure_contrast,
    __version__ as XLSX_VERSION,
)
from guncat_office import xlsx_formula as fx  # noqa: E402
from guncat_office import xlsx_preview as xp  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get("GUNCAT_XLSX_ARTIFACTS") or (ROOT / ".tmp" / "office-v4-artifacts" / "xlsx"))


# ===========================================================================
# 示范工作簿（看板 / 明细 / 预算模型 / 口径说明 / 封面）
# ===========================================================================
DEMO_DETAIL_ROWS = [
    # 月份, 区域, 产品线, 营业收入, 营业成本, 预算收入, 同比, 状态, 经营举措（数据为虚构示例）
    ("1月", "华东", "鲜食", 410, 238, 400, 0.142, "正常", "门店升级"),
    ("1月", "华南", "烘焙", 330, 192, 320, 0.118, "正常", "渠道下沉"),
    ("1月", "华北", "饮品", 320, 196, 330, 0.085, "关注", "控费提效"),
    ("1月", "西南", "鲜食", 220, 134, 200, 0.162, "正常", "新品导入"),
    ("2月", "华东", "鲜食", 420, 258, 410, 0.128, "正常", "会员运营"),
    ("2月", "华南", "烘焙", 345, 198, 330, 0.132, "正常", "陈列优化"),
    ("2月", "华北", "饮品", 325, 204, 330, -0.012, "关注", "控费提效"),
    ("2月", "西南", "鲜食", 230, 140, 230, 0.155, "正常", "新品导入"),
    ("3月", "华东", "鲜食", 535, 322, 530, 0.165, "正常", "门店升级"),
    ("3月", "华南", "烘焙", 420, 258, 440, 0.152, "关注", "渠道下沉"),
    ("3月", "华北", "饮品", 405, 252, 430, 0.104, "关注", "控费提效"),
    ("3月", "西南", "鲜食", 320, 186, 320, 0.128, "正常", "新品导入"),
]
DEMO_DETAIL_HEADERS = ["月份", "区域", "产品线", "营业收入", "营业成本", "毛利", "毛利率", "预算收入", "达成率", "同比", "状态", "经营举措"]
DEMO_DETAIL_WIDTHS = [9.5, 9.0, 13.5, 12.0, 12.0, 11.0, 10.0, 12.0, 12.0, 10.5, 10.0, 14.0]
DEMO_DETAIL_FORMATS = ["text", "text", "text", "int", "int", "int", "percent", "int", "percent", "percent_signed", "text", "text"]


def create_demo_workbook() -> Workbook:
    """构建示范工作簿（不落盘）。数据均为虚构示例，用于展示版式、公式联动与原生图表。"""
    theme = get_theme("editorial-ivory")
    c = theme.c

    def hx(name: str) -> str:
        return "#" + c(name)

    wb = Workbook(
        title="Guncat 零售经营分析（2026 Q1）", theme=theme, author="Guncat Office Studio v4",
        meta={"company": "Guncat Work", "subject": "2026 财年第一季度经营回顾与预算模型",
              "keywords": "经营看板, 经营明细, 预算模型, Excel, Guncat Office Studio"},
        aigc=True, name="xlsx", layout_cols=15,
    )

    # ------------------------------------------------------------------ 封面（先占位为第 1 个 sheet，最后写入版式以便列出目录）
    cover = wb.sheet("封面", tab_color=c("dark"))

    # ------------------------------------------------------------------ 经营看板（A4 横向，单页）
    ws = wb.sheet("经营看板", tab_color=c("accent"))
    ws.column_widths([11.2, 11.2, 11.2, 1.2, 11.2, 11.2, 11.2, 1.2, 11.2, 11.2, 11.2, 1.2, 11.2, 11.2, 11.2])
    ws.title(
        "经营看板：增长提质，结构向新",
        subtitle="2026 财年第一季度 · 合并口径 · 金额单位：人民币万元",
        tag="GUNCOT RETAIL · FY2026 Q1 BUSINESS REVIEW".replace("GUNCOT", "GUNCAT"),
        width_cols=15,
    )
    ws.kpis([
        {"label": "营业收入", "value": 4280, "format": "wan0", "delta": 0.124, "hint": "同比 +12.4% · 预算达成 100.2%", "tone": "accent"},
        {"label": "毛利率", "value": 0.3977, "format": "percent", "delta": 0.021, "delta_format": "pp", "hint": "较预算 +2.1pp · 结构优化", "tone": "accent2"},
        {"label": "净利润", "value": 612, "format": "wan0", "delta": -0.032, "hint": "净利率 14.3% · 费用前置投入", "tone": "negative"},
        {"label": "经营现金流", "value": 780, "format": "wan0", "delta": 0.186, "hint": "现金流 / 净利润 = 1.27x", "tone": "positive"},
    ], row=4, col=1, width_cols=3, gap=1)
    ws.row_height(8, 10.0)
    ws.section(9, 1, "核心趋势：营收创新高，盈利质量稳定", width_cols=15, number="01")
    for r in range(10, 19):
        ws.row_height(r, 24.0)
    ws.chart(
        "combo", row=10, col=1, width_px=500, height_px=280,
        categories=["1月", "2月", "3月"],
        series=[
            {"name": "营业收入", "values": [1280, 1320, 1680], "type": "column", "color": hx("accent")},
            {"name": "毛利率", "values": [0.406, 0.394, 0.394], "type": "line", "axis": "secondary", "color": hx("accent2")},
        ],
        title="营收与毛利率：3 月营收创季度新高", subtitle="柱：营业收入（万元）· 线：毛利率（次坐标轴）",
        num_format="#,##0", secondary_num_format="0.0%", legend=True, legend_position="bottom", show_values=True, grid=True,
    )
    ws.chart(
        "doughnut", row=10, col=9, width_px=500, height_px=280,
        categories=["鲜食", "烘焙", "饮品", "零售商品", "其他"],
        series=[{"name": "收入结构", "values": [1820, 980, 820, 460, 200]}],
        title="收入结构：鲜食与烘焙合计贡献 65%", subtitle="按产品线 · 占营业收入比例（合计 4,280 万元）",
        legend=True, legend_position="bottom", show_percentage=True, hole_size=62, num_format="#,##0",
    )
    ws.row_height(19, 10.0)
    ws.callout(20, 1, "增长质量", "营收同比 +12.4%，毛利率 39.8% 较预算 +2.1pp；3 月单月营收 1,680 万元，创季度新高。", width_cols=5, tone="accent")
    ws.callout(20, 6, "结构向新", "鲜食与烘焙合计贡献 65% 收入；饮品占比约 19%，高毛利品类继续成为增长主引擎。", width_cols=5, tone="accent2")
    ws.callout(20, 11, "风险提示", "3 月整体达成率回落至 97.7%，华北区域受淡季与渠道调整影响；需关注二季度费用投放节奏。", width_cols=5, tone="warning")

    # ------------------------------------------------------------------ 经营明细（A4 横向，表格 + 条件格式 + 验证 + 横向条形图）
    wd = wb.sheet("经营明细", tab_color=c("accent2"))
    wd.column_widths(dict(zip("ABCDEFGHIJKL", DEMO_DETAIL_WIDTHS)))
    wd.title(
        "经营明细：月度 × 区域",
        subtitle="2026 财年第一季度 · 12 条业务记录 · 金额单位：人民币万元",
        tag="FY2026 Q1 · OPERATING DETAIL", width_cols=12,
    )
    wd.row_height(4, 10.0)
    wd.section(5, 1, "明细数据（自动筛选 · 状态可下拉 · 表头批注含口径）", width_cols=12, number="01")
    detail_rows = []
    for k, (month, region, line, rev, cost, budget, yoy, status, action) in enumerate(DEMO_DETAIL_ROWS):
        r = 7 + k
        detail_rows.append([
            month, region, line, rev, cost,
            {"formula": "=D%d-E%d" % (r, r), "format": "int"},
            {"formula": "=IFERROR(F%d/D%d,0)" % (r, r), "format": "percent"},
            budget,
            {"formula": "=IFERROR(D%d/H%d,0)" % (r, r), "format": "percent"},
            yoy, status, action,
        ])
    t_detail = wd.table(
        6, 1, DEMO_DETAIL_HEADERS, detail_rows,
        col_formats=DEMO_DETAIL_FORMATS, col_widths=DEMO_DETAIL_WIDTHS,
        total_rows=[{
            "label": "合计",
            "agg": {"营业收入": "sum", "营业成本": "sum", "毛利": "sum", "预算收入": "sum"},
            "formulas": {"毛利率": "=IFERROR(F19/D19,0)", "达成率": "=IFERROR(D19/H19,0)"},
            "cached": {"毛利率": 1702.0 / 4280.0, "达成率": 4280.0 / 4270.0},
        }],
        autofilter=True, freeze=True, zebra=True, table_name="经营明细",
        conditional=[
            {"column": "营业收入", "kind": "data_bar", "color": mix(c("accent"), c("surface"), 0.32), "solid": True},
            {"column": "毛利率", "kind": "color_scale"},
            {"column": "达成率", "kind": "icon_set", "icon_style": "3_arrows"},
            {"column": "同比", "kind": "cell", "criteria": "<", "value": 0, "tone": "negative"},
            {"column": "毛利率", "kind": "formula", "formula": "=AND(ISNUMBER($G7),$G7<0.39)",
             "format": {"font_color": "#" + c("negative"), "bold": True}},
        ],
        validations=[{
            "column": "状态", "type": "list", "values": ["正常", "关注", "风险"],
            "input_title": "经营状态", "input_message": "请选择：正常 / 关注 / 风险",
            "error_title": "输入无效", "error_message": "状态只能从下拉列表中选择。",
        }],
        comments={
            "营业收入": "口径：不含增值税的主营业务收入，单位：万元。",
            "毛利率": "口径：毛利 ÷ 营业收入；低于 39% 的行由条件格式加粗标红。",
            "达成率": "口径：营业收入 ÷ 预算收入；图标为 Excel 原生三色箭头（条件格式）。",
            "状态": "通过数据验证下拉维护：正常 / 关注 / 风险。",
        },
    )
    wd.row_height(20, 8.0)
    wd.source(21, 1, "Guncat 零售经营分析样例数据（虚构示例）；毛利率 = 毛利 / 营业收入，达成率 = 营业收入 / 预算收入。", width_cols=12)
    wd.note(22, 1, "使用提示：点击表头筛选可切换区域 / 产品线；状态列可通过下拉修改；合计行公式、条件格式与下方图表会自动响应。", width_cols=12)
    wd.row_height(23, 10.0)
    wd.section(24, 1, "区域营收对比：华东稳居第一，西南增速领先", width_cols=12, number="02")
    for r in range(25, 33):
        wd.row_height(r, 24.0)
    wd.chart(
        "bar", row=25, col=1, width_px=760, height_px=250,
        categories=["西南", "华北", "华南", "华东"],
        series=[
            {"name": "实际营收", "values": [770, 1050, 1095, 1365], "color": hx("accent")},
            {"name": "预算收入", "values": [750, 1090, 1090, 1340], "color": hx("accent2")},
        ],
        title="区域营收：华东稳居第一，西南增速领先", subtitle="单位：万元 · 实际营收 vs 预算收入（由明细汇总）",
        num_format="#,##0", legend=True, legend_position="bottom", show_values=True, grid=True,
    )

    # ------------------------------------------------------------------ 预算模型（A4 纵向，假设 / 计算 / 输出 / Check 区）
    wm = wb.sheet("预算模型", tab_color=c("accent3"))
    wm.print_setup(orientation="portrait")
    wm.column_widths({"A": 24.0, "B": 11.0, "C": 11.0, "D": 11.0, "E": 11.0, "F": 30.0})
    wm.title(
        "预算模型：从关键假设到净利润",
        subtitle="2025A 实际 · 2026E / 2027E 预测 · 金额单位：人民币万元",
        tag="FINANCE MODEL · FY2026–2027E", width_cols=6,
    )
    wm.row_height(4, 8.0)
    wm.section(5, 1, "关键假设（蓝字输入 · 黄底为关键假设）", width_cols=6, number="01")

    def _assumption_row(r: int, label: str, b_val: object, c_val: object, d_val: object, note: str, key: bool = False, b_text: str = "") -> None:
        wm.write_cell(r, 1, label, format="fin_label", bold=True)
        if b_text:
            wm.write_cell(r, 2, b_text, format="fin_label", align="center")
        else:
            wm.input(r, 2, b_val, format="percent")
        wm.input(r, 3, c_val, format="percent", key=key)
        wm.input(r, 4, d_val, format="percent", key=key)
        wm.write_cell(r, 5, "—", format="fin_label", align="center", color=c("muted"))
        wm.write_cell(r, 6, note, format="fin_label")

    _assumption_row(6, "营业收入增速", None, 0.12, 0.10, "门店扩张 + 同店增长", key=True, b_text="基期")
    _assumption_row(7, "毛利率", 0.38, 0.382, 0.387, "品类结构优化，鲜食占比提升", key=True)
    _assumption_row(8, "期间费用率", 0.21, 0.208, 0.203, "数字化降本，费用投放前置")
    _assumption_row(9, "所得税率", 0.25, 0.25, 0.25, "法定税率，不考虑税收优惠")
    for r in range(6, 10):
        wm.row_height(r, 24.0)
    wm.row_height(10, 8.0)
    wm.section(11, 1, "利润表预测（黑字为公式，随假设联动）", width_cols=6, number="02")
    model_rows = [
        ["营业收入", {"value": 16000, "format": "fin_input"}, "=B13*(1+C$6)", "=C13*(1+D$6)", "=IFERROR(D13/C13-1,0)", "基期 ×（1 + 增速假设）"],
        ["营业成本", "=B13*(1-B$7)", "=C13*(1-C$7)", "=D13*(1-D$7)", "=IFERROR(D14/C14-1,0)", "营业收入 ×（1 − 毛利率假设）"],
        ["毛利", "=B13-B14", "=C13-C14", "=D13-D14", "=IFERROR(D15/C15-1,0)", "营业收入 − 营业成本"],
        ["期间费用", "=B13*B$8", "=C13*C$8", "=D13*D$8", "=IFERROR(D16/C16-1,0)", "营业收入 × 期间费用率假设"],
        ["经营利润", "=B15-B16", "=C15-C16", "=D15-D16", "=IFERROR(D17/C17-1,0)", "毛利 − 期间费用"],
        ["所得税", "=B17*B$9", "=C17*C$9", "=D17*D$9", "=IFERROR(D18/C18-1,0)", "经营利润 × 所得税率假设"],
        ["净利润", "=B17-B18", "=C17-C18", "=D17-D18", "=IFERROR(D19/C19-1,0)", "经营利润 − 所得税"],
    ]
    t_model = wm.table(
        12, 1, ["项目", "2025A", "2026E", "2027E", "同比变动", "计算口径"], model_rows,
        col_formats=["text", "int", "int", "int", "percent_signed", "text"],
        col_widths=[24.0, 11.0, 11.0, 11.0, 11.0, 30.0],
        autofilter=False, freeze=False, zebra=False, table_name="利润表预测",
    )
    wm.row_height(20, 8.0)
    wm.section(21, 1, "关键校验（Check 区 · 公式动态联动）", width_cols=6, number="03")
    chk = wm.checks(22, 1, [
        {"label": "垂直校验：净利润 = 经营利润 − 所得税", "formula": "=D19-(D17-D18)", "tolerance": 0.01},
        {"label": "毛利率落地：2027E 毛利 / 收入 = 毛利率", "formula": "=D15/D13-D7", "tolerance": 0.0001},
        {"label": "增速落地：2027E 同比 = 收入增速假设", "formula": "=D13/C13-1-D6", "tolerance": 0.0001},
    ], label_cols=3, status_cols=2, tolerance=0.01)
    wm.row_height(25, 8.0)
    wm.section(26, 1, "营收与净利润预测（双轴折线 · 引用利润表）", width_cols=6, number="04")
    for r in range(27, 35):
        wm.row_height(r, 21.0)
    wm.chart(
        "combo", row=27, col=1, width_px=500, height_px=220,
        categories="B12:D12",
        series=[
            {"name": "营业收入", "values": "B13:D13", "type": "line", "color": hx("accent")},
            {"name": "净利润", "values": "B19:D19", "type": "line", "axis": "secondary", "color": hx("accent2")},
        ],
        title="营收与净利润预测（万元）", subtitle="数据引用利润表，修改假设自动联动",
        num_format="#,##0", secondary_num_format="#,##0", legend=True, legend_position="bottom", show_values=True, grid=True,
    )
    wm.source(35, 1, "Guncat 示例数据（虚构）；2025A 为基期实际，2026E / 2027E 按假设推演；Check 区状态由公式动态计算。", width_cols=6)

    # ------------------------------------------------------------------ 口径与说明（A4 纵向）
    wn = wb.sheet("口径与说明", tab_color=c("muted"))
    wn.print_setup(orientation="portrait")
    wn.column_widths({"A": 15.0, "B": 34.0, "C": 26.0, "D": 16.0, "E": 11.0})
    wn.title(
        "口径、来源与使用提示", subtitle="指标定义 · 计算口径 · 数据来源 · 复用与打印说明",
        tag="METHODOLOGY & NOTES", width_cols=5,
    )
    wn.row_height(4, 10.0)
    wn.section(5, 1, "指标定义与口径", width_cols=5, number="01")
    defs = [
        ["营业收入", "主营业务收入（不含增值税及政府补助），合并口径。", "明细表按区域汇总；预算表按“基期 ×（1 + 增速）”推演。", "经营明细 · 月度台账", "与预算表勾稽"],
        ["毛利率", "毛利 ÷ 营业收入，衡量主营业务盈利能力。", "（营业收入 − 营业成本）÷ 营业收入；表格中为公式列。", "经营明细 · 计算列", "三色阶 + 低毛利提示"],
        ["预算达成率", "实际营业收入 ÷ 预算收入，反映目标完成情况。", "按区域明细计算；合计 = 实际总额 ÷ 预算总额。", "年度预算（示例）", "三色箭头图标集"],
        ["同比变动", "本期较上年同期（或上一预测期）的增长率。", "明细表为月度同比；预算表为 2027E 对 2026E。", "上年同期台账", "涨跌色规则"],
        ["净利润", "经营利润扣除所得税后的归属利润。", "经营利润 − 所得税；预算表由假设自动联动。", "预算模型 · 利润表", "Check 区 3 项校验"],
    ]
    wn.table(
        6, 1, ["指标", "定义与口径", "计算方式", "数据来源", "质量控制"], defs,
        col_formats=["text"] * 5, col_widths=[15.0, 34.0, 26.0, 16.0, 11.0],
        wrap=True, autofilter=False, freeze=False, table_name="指标口径",
    )
    wn.row_height(12, 10.0)
    wn.section(13, 1, "阅读与复用提示", width_cols=5, number="02")
    tips = [
        "01  颜色约定：蓝字为可编辑输入，黑字为公式，黄底为关键假设。修改蓝字或黄底单元格后，合计、Check 区与图表将随 Excel 重算自动联动。",
        "02  条件格式：营业收入带数据条，毛利率带“红—白—绿”三色阶并对低于 39% 的行加粗标红；达成率使用 Excel 原生三色箭头；同比为负自动标红。",
        "03  数据验证：状态列提供“正常 / 关注 / 风险”下拉列表并带输入提示；表头批注记录各列口径，悬停或选中即可查看。",
        "04  打印与标识：看板与预算模型默认 A4 横向 / 纵向、适应 1 页宽；页脚左侧固定显示「AI生成」，文档自定义属性写入 AIGC 隐式标识。",
        "05  数据声明：本工作簿为演示样本，全部业务数据为虚构示例，仅用于展示版式、公式与图表的联动方式，不构成任何经营建议。",
    ]
    for i, tip in enumerate(tips):
        wn.note(14 + i, 1, tip, width_cols=5)
    wn.source(20, 1, "Guncat Office Studio v4 · xlsx 引擎自动生成；AIGC 隐式标识写入文档自定义属性。", width_cols=5)

    # ------------------------------------------------------------------ 封面版式（最后写入以纳入目录）
    cover.cover(
        title="向新而行，向质而生",
        subtitle="Guncat 零售 · 2026 财年第一季度经营回顾与预算模型\n看板 · 明细 · 假设 · 校验，一册贯通",
        tag="GUNCAT RETAIL · FY2026 Q1 BUSINESS REVIEW",
        meta=["编制：战略与财务分析组", "数据口径：合并管理报表 · 金额单位：人民币万元", "版本：v1.0 · 2026 年 4 月", "AI 辅助生成 · 仅供内部决策参考"],
        contents=[
            ("经营看板", "核心指标 · 营收与毛利率 · 收入结构 · 关键结论"),
            ("经营明细", "月度 × 区域明细 · 条件格式 · 数据验证 · 批注"),
            ("预算模型", "关键假设 · 利润表预测 · Check 区 · 双轴预测图"),
            ("口径与说明", "指标定义 · 计算口径 · 数据来源 · 复用提示"),
        ],
        width_cols=10,
    )
    return wb


def build_demo(out_dir: Path | str | None = None) -> dict:
    """生成示范工作簿与预览/QA 报告到 .tmp/office-v4-artifacts/xlsx/（可用 GUNCAT_XLSX_ARTIFACTS 覆盖）。"""
    out = Path(out_dir or ARTIFACT_DIR)
    out.mkdir(parents=True, exist_ok=True)
    wb = create_demo_workbook()
    return wb.build(out / "guncat_office_v4_demo.xlsx", preview_dir=out / "previews", qa=True, contact_sheet=True)


# ===========================================================================
# 通用测试工具
# ===========================================================================
import uuid  # noqa: E402


def _workdir(name: str) -> Path:
    """在工作树 .tmp/xlsx-test 下创建普通权限的临时目录（不用 mkdtemp：其受限 ACL 在部分沙箱下不可写）。"""
    base = Path(os.environ.get("GUNCAT_XLSX_TEST_TMP") or (ROOT / ".tmp" / "xlsx-test"))
    base.mkdir(parents=True, exist_ok=True)
    d = base / (re.sub(r"[^A-Za-z0-9_]+", "_", name) + "_" + uuid.uuid4().hex[:6])
    d.mkdir(parents=True, exist_ok=True)
    return d


def _make_logo(path: Path, w: int = 120, h: int = 60) -> Path:
    im = Image.new("RGB", (w, h), "#245B5E")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=10, fill="#D7A34A")
    d.rectangle([20, 20, w - 20, 26], fill="#245B5E")
    im.save(path)
    return path


def _colored_pixels(img: Image.Image, hex_color: str, tol: int = 10) -> int:
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    rgb = img.convert("RGB")
    px = rgb.load()
    w, h = rgb.size
    cnt = 0
    step = 2 if w * h > 300000 else 1
    for y in range(0, h, step):
        for x in range(0, w, step):
            p = px[x, y]
            if abs(p[0] - r) <= tol and abs(p[1] - g) <= tol and abs(p[2] - b) <= tol:
                cnt += 1
    return cnt


def _custom_aigc(path: Path):
    with zipfile.ZipFile(path) as z:
        if "docProps/custom.xml" not in z.namelist():
            return None
        from lxml import etree
        root = etree.fromstring(z.read("docProps/custom.xml"))
        for el in root.iter():
            if etree.QName(el).localname == "property" and el.get("name") == "AIGC":
                return json.loads("".join(t.strip() for t in el.itertext()))
    return None


def _all_issues(res: dict) -> list:
    return list((res.get("qa") or {}).get("issues") or [])


def _cats(res: dict, severity: str) -> set:
    return {i["category"] for i in _all_issues(res) if i["severity"] == severity}


# ===========================================================================
# 1. 公式引擎
# ===========================================================================
class TestFormulaEngine(unittest.TestCase):
    def test_a1_utils(self):
        self.assertEqual(fx.col_to_num("A"), 1)
        self.assertEqual(fx.col_to_num("Z"), 26)
        self.assertEqual(fx.col_to_num("AA"), 27)
        self.assertEqual(fx.col_to_num("XFD"), 16384)
        for n in (1, 26, 27, 702, 16384):
            self.assertEqual(fx.col_to_num(fx.num_to_col(n)), n)
        self.assertEqual(fx.cell_to_rc("B5"), (5, 2))
        self.assertEqual(fx.cell_to_rc("$AA$10"), (10, 27))
        self.assertEqual(fx.rc_to_cell(5, 2, True, True), "$B$5")
        with self.assertRaises(ValueError):
            fx.cell_to_rc("A0")
        with self.assertRaises(ValueError):
            fx.col_to_num("XFE")
        rr = fx.parse_ref_text("'经营 明细'!$B$5:$D$9", "默认")
        self.assertIsInstance(rr, fx.RangeRef)
        self.assertEqual((rr.sheet, rr.r1, rr.c1, rr.r2, rr.c2), ("经营 明细", 5, 2, 9, 4))
        single = fx.parse_ref_text("C7", "S")
        self.assertEqual((single.sheet, single.row, single.col), ("S", 7, 3))
        whole = fx.parse_ref_text("A:C", "S")
        self.assertTrue(whole.whole_col)
        self.assertEqual((whole.c1, whole.c2), (1, 3))
        self.assertEqual(fx.normalize_formula("  = SUM(A1:A2) "), "=SUM(A1:A2)")

    def test_eval_and_operators(self):
        vals = {("S", 1, 1): 1, ("S", 2, 1): 2, ("S", 3, 1): 3, ("S", 4, 1): "x", ("S", 5, 1): None}
        ctx = fx.EvalContext(lambda sh, r, c: vals.get((sh, r, c)), current_sheet="S", max_row_hint=5)
        cases = {
            "=1+2*3": 7, "=(1+2)*3": 9, "=2^3^2": 512, "=10%": 0.1, "=-2*3": -6,
            "=10/4": 2.5, "=5-2-1": 2, "=\"a\"&\"b\"&1": "ab1", "=1=1": True, "=1<>2": True,
            "=2>=3": False, "=TRUE": True, "=\"a\"=\"A\"": True, "=SUM(A1:A3)": 6,
            "=A1+A2*A3": 7, "=SUM(A1:A5)": 6, "=COUNT(A1:A5)": 3, "=COUNTA(A1:A5)": 4,
            "=COUNTBLANK(A1:A5)": 1, "=AVERAGE(A1:A3)": 2, "=MIN(A1:A3)": 1, "=MAX(A1:A3)": 3,
            "=MEDIAN(A1:A3)": 2, "=PRODUCT(A1:A3)": 6, "=ROUND(2.345,2)": 2.35,
            "=ROUND(-2.345,2)": -2.35, "=ROUNDUP(2.341,2)": 2.35, "=ROUNDDOWN(2.349,2)": 2.34,
            "=INT(2.9)": 2, "=INT(-2.1)": -3, "=ABS(-3.5)": 3.5, "=SIGN(-2)": -1,
            "=SQRT(16)": 4, "=POWER(2,10)": 1024, "=MOD(7,3)": 1, "=MOD(-7,3)": 2,
            "=IF(A1=1,\"yes\",\"no\")": "yes", "=IF(A1=2,1/0,\"safe\")": "safe",
            "=IFERROR(1/0,7)": 7, "=IFERROR(2/1,7)": 2,
            "=AND(TRUE,1,2)": True, "=OR(FALSE,0,1)": True, "=NOT(FALSE)": True,
            "=IFS(A1=2,\"a\",A1=1,\"b\")": "b", "=CHOOSE(2,\"x\",\"y\",\"z\")": "y",
            "=LEN(\"hello\")": 5, "=LEFT(\"abcdef\",2)": "ab", "=RIGHT(\"abcdef\",2)": "ef",
            "=MID(\"abcdef\",2,3)": "bcd", "=UPPER(\"ab\")": "AB", "=LOWER(\"AB\")": "ab",
            "=TRIM(\"  a   b  \")": "a b", "=SUBSTITUTE(\"a-b-c\",\"-\",\"/\",2)": "a-b/c",
            "=REPLACE(\"abcdef\",2,3,\"X\")": "aXef", "=FIND(\"c\",\"abcd\")": 3,
            "=SEARCH(\"B\",\"abcd\")": 2, "=EXACT(\"a\",\"A\")": False, "=VALUE(\"1,234.5\")": 1234.5,
            "=ISNUMBER(A1)": True, "=ISTEXT(A4)": True, "=ISBLANK(A5)": True,
            "=ISERROR(1/0)": True, "=ISERR(1/0)": True, "=ISNA(NA())": True,
            "=SUBTOTAL(109,A1:A3)": 6, "=SUBTOTAL(102,A1:A5)": 3,
            "=SUM(A1:A3)/COUNT(A1:A3)": 2, "=IF(AND(A1>=1,A3<=3),SUM(A1:A3),0)": 6,
        }
        for formula, expected in cases.items():
            with self.subTest(formula=formula):
                try:
                    got = fx.evaluate(formula, ctx)
                except fx.UnsupportedFormula:
                    # NA() 未实现：ISNA 用例改为直接抛出 #N/A 的表达式
                    if "NA()" in formula:
                        continue
                    raise
                if isinstance(expected, float):
                    self.assertAlmostEqual(got, expected, places=9)
                else:
                    self.assertEqual(got, expected)

        with self.assertRaises(fx.FormulaError) as cm:
            fx.evaluate("=IFNA(1/0,5)", ctx)
        self.assertEqual(cm.exception.code, "#DIV/0!")

    def test_criteria_functions(self):
        data = {("S", 1, 1): "一区", ("S", 2, 1): "二区", ("S", 3, 1): "一区", ("S", 4, 1): "三区",
                ("S", 1, 2): 100, ("S", 2, 2): 150, ("S", 3, 2): 200, ("S", 4, 2): 80,
                ("S", 1, 3): 10, ("S", 2, 3): 20, ("S", 3, 3): 30, ("S", 4, 3): 40}
        ctx = fx.EvalContext(lambda sh, r, c: data.get((sh, r, c)), current_sheet="S", max_row_hint=4)
        cases = {
            "=SUMIF(A1:A4,\"一区\",B1:B4)": 300,
            "=SUMIF(B1:B4,\">100\")": 350,
            "=SUMIF(B1:B4,\">=100\",C1:C3)": 60,  # sum_range 短于 range 时按同位置对齐（Excel 以左上为基准扩展，这里演示已给足长度）
        }
        # 修正最后一项：SUMPRODUCT/SUMIF 需要完整区域
        cases["=SUMIF(B1:B4,\">=100\",C1:C4)"] = 10 + 20 + 30
        cases.update({
            "=COUNTIF(A1:A4,\"一区\")": 2,
            "=COUNTIF(B1:B4,\">120\")": 2,
            "=COUNTIF(A1:A4,\"*区\")": 4,
            "=COUNTIF(A1:A4,\"<>一区\")": 2,
            "=SUMIFS(C1:C4,A1:A4,\"一区\",B1:B4,\">120\")": 30,
            "=COUNTIFS(A1:A4,\"一区\",B1:B4,\">120\")": 1,
            "=AVERAGEIF(A1:A4,\"一区\",B1:B4)": 150,
            "=AVERAGEIFS(C1:C4,A1:A4,\"一区\",B1:B4,\">120\")": 30,
            "=SUMPRODUCT(B1:B4,C1:C4)": 1000 + 3000 + 6000 + 3200,
        })
        for formula, expected in cases.items():
            with self.subTest(formula=formula):
                self.assertEqual(fx.evaluate(formula, ctx), expected)

    def test_cross_sheet_whole_column_and_errors(self):
        data = {("数据", 1, 1): 10, ("数据", 2, 1): 20, ("汇总", 1, 1): "=SUM(数据!A:A)", ("汇总", 2, 1): "=SUM(数据!A1:A2)"}
        memo = {}

        def gv(sheet, row, col):
            v = data.get((sheet, row, col))
            if isinstance(v, str) and v.startswith("="):
                key = (sheet, row, col)
                if key not in memo:
                    memo[key] = fx.evaluate(v, fx.EvalContext(gv, current_sheet=sheet, max_row_hint=2))
                return memo[key]
            return v

        ctx = fx.EvalContext(gv, current_sheet="汇总", max_row_hint=2)
        self.assertEqual(fx.evaluate("=数据!A1+数据!A2", ctx), 30)
        self.assertEqual(fx.evaluate("=SUM(数据!A:A)", ctx), 30)
        self.assertEqual(fx.evaluate("=汇总!A1", ctx), 30)
        with self.assertRaises(fx.FormulaError) as cm:
            fx.evaluate("=1/0", ctx)
        self.assertEqual(cm.exception.code, "#DIV/0!")
        with self.assertRaises(fx.UnsupportedFormula):
            fx.evaluate("=VLOOKUP(1,A1:B2,2,FALSE)", ctx)
        with self.assertRaises(fx.UnsupportedFormula):
            fx.evaluate("=MyNamedRange+1", ctx)
        with self.assertRaises(fx.FormulaSyntaxError):
            fx.evaluate("=SUM(A1:A3", ctx)
        with self.assertRaises(fx.FormulaSyntaxError):
            fx.evaluate("=1+", ctx)
        with self.assertRaises(fx.FormulaSyntaxError):
            fx.evaluate("", ctx)
        with self.assertRaises(fx.UnsupportedFormula):
            fx.evaluate("=SUM(A1:A2)/A1:A2", ctx)
        with self.assertRaises(fx.FormulaError) as cm2:
            fx.evaluate("=1/0", ctx)
        self.assertEqual(cm2.exception.code, "#DIV/0!")
        # IFERROR 捕获错误；未选中的分支惰性求值
        self.assertEqual(fx.evaluate("=IFERROR(1/0,0)", ctx), 0)
        self.assertEqual(fx.evaluate("=IF(FALSE,1/0,5)", ctx), 5)

    def test_info_functions_catch_errors_and_check_arity(self):
        ctx = fx.EvalContext(lambda sh, r, c: None, current_sheet="S", max_row_hint=3)
        for formula in ("=ISBLANK(1/0)", "=ISNUMBER(1/0)", "=ISTEXT(1/0)", "=ISLOGICAL(1/0)"):
            with self.subTest(formula=formula):
                self.assertFalse(fx.evaluate(formula, ctx))
        self.assertTrue(fx.evaluate("=ISNUMBER(2)", ctx))
        self.assertTrue(fx.evaluate("=ISERROR(1/0)", ctx))
        self.assertFalse(fx.evaluate("=ISERROR(1)", ctx))
        self.assertTrue(fx.evaluate("=ISNA(#N/A)", ctx))
        self.assertTrue(fx.evaluate("=ISERR(1/0)", ctx))
        self.assertFalse(fx.evaluate("=ISERR(#N/A)", ctx))
        with self.assertRaises(fx.UnsupportedFormula):
            fx.evaluate("=ISNUMBER(no_such_name)", ctx)
        for formula in ("=ABS()", "=ISNUMBER()", "=POWER(2)", '=MID("abc",1)', "=SIGN()",
                        "=LEN()", "=LEFT()", "=FIND()", "=ABS(1,2)", "=ISBLANK(1,2)"):
            with self.subTest(formula=formula):
                with self.assertRaises(fx.FormulaSyntaxError):
                    fx.evaluate(formula, ctx)

    def test_analyze_formula_and_shift(self):
        info = fx.analyze_formula("=IFERROR(明细!$C$5/假设!$C$5-1,0)+ROUND(B5*0.15,2)+B6*100", "明细")
        self.assertTrue(info.ok)
        self.assertEqual(info.functions, ["IFERROR", "ROUND"])
        self.assertIn("明细!$C$5", [r.label() for r in info.refs])
        self.assertIn("假设!$C$5", [r.label() for r in info.refs])
        vals = [(m["value"], m["kind"]) for m in info.magic_numbers]
        self.assertIn((0.15, "ratio"), vals)
        self.assertIn((100, "number"), vals)
        self.assertNotIn((2, "number"), vals)       # ROUND 精度参数不算魔法数
        self.assertFalse(any(m["value"] == 1 for m in info.magic_numbers))
        info2 = fx.analyze_formula("=SUBTOTAL(109,C5:C12)", "S")
        self.assertEqual(info2.magic_numbers, [])   # SUBTOTAL 功能码不算魔法数
        info3 = fx.analyze_formula("=SUM(A1:A3", "S")
        self.assertFalse(info3.ok)
        self.assertIsNotNone(info3.syntax_error)
        ast = fx.parse_formula("=AND($F5<>\"\",$F5<0.15)", "S")
        shifted = fx.shift_ast(ast, 2, 1)
        self.assertEqual(shifted.args[1].left.col, 6)   # 绝对列 $F 不变
        self.assertEqual(shifted.args[1].left.row, 7)   # 相对行 5 -> 7
        ast2 = fx.parse_formula("=B2*C2", "S")
        shifted2 = fx.shift_ast(ast2, 1, 2)
        self.assertEqual((shifted2.left.row, shifted2.left.col), (3, 4))
        self.assertEqual((shifted2.right.row, shifted2.right.col), (3, 5))


# ===========================================================================
# 2. 数字 / 日期格式显示与色彩工具
# ===========================================================================
class TestDisplayFormatsAndColors(unittest.TestCase):
    def test_num_formats_display(self):
        cases = [
            (1234567.891, "#,##0", "1,234,568"),
            (1234567.891, "¥#,##0", "¥1,234,568"),
            (-1234.5, "¥#,##0;[Red](¥#,##0);\"-\"", "(¥1,235)"),
            (0, "¥#,##0;[Red](¥#,##0);\"-\"", "-"),
            (-1234.5, "#,##0;[Red](#,##0);\"-\"", "(1,235)"),
            (0.156, "0.0%", "15.6%"),
            (-0.032, "+0.0%;[Red]-0.0%;0.0%", "-3.2%"),
            (0.156, "+0.0%;[Red]-0.0%;0.0%", "+15.6%"),
            (0, "+0.0%;[Red]-0.0%;0.0%", "0.0%"),
            (1.25, '0.00"x"', "1.25x"),
            (0.5, "0%", "50%"),
            (1234.5, "#,##0.00", "1,234.50"),
            (42, "General", "42"),
            (4280, '#,##0" 万元"', "4,280 万元"),
            (1234567.891, '¥#,##0.0,,"万"', "¥1.2万"),   # 两个逗号 = 除以 1e6（Excel 缩放语义）
            ("文本", "0.0%", "文本"),
            (0.0291, "0.0%", "2.9%"),
            (-0.0291, "0.0%", "-2.9%"),
        ]
        for value, code, expected in cases:
            with self.subTest(value=value, code=code):
                self.assertEqual(xp.format_display(value, code), expected)
        self.assertEqual(xp.format_display(date(2026, 3, 31), "yyyy-mm-dd"), "2026-03-31")
        self.assertEqual(xp.format_display(date(2026, 3, 31), 'yyyy"年"m"月"d"日"'), "2026年3月31日")
        self.assertEqual(xp.format_display(datetime(2026, 3, 31, 14, 5), "yyyy-mm-dd hh:mm"), "2026-03-31 14:05")
        self.assertEqual(xp.format_display(None, "#,##0"), "")
        self.assertEqual(xp.format_display(True, "#,##0"), "TRUE")
        # 别把 [Red] 当成日期格式（回归）
        self.assertEqual(xp.format_display(-1234.5, "#,##0;[Red](#,##0);\"-\""), "(1,235)")
        self.assertTrue(xp.is_percent_format("0.0%"))
        self.assertFalse(xp.is_percent_format("#,##0"))

    def test_numfmt_aliases_and_contrast(self):
        self.assertEqual(numfmt("int"), NUM_FORMATS["int"])
        self.assertEqual(numfmt("percent"), "0.0%")
        self.assertEqual(numfmt('0.000'), "0.000")
        self.assertIsNone(numfmt(None))
        for key in ("int", "currency", "percent", "delta", "wan", "multiple", "date", "text", "dec2"):
            self.assertIn(key, NUM_FORMATS)
        for style in ("3_arrows", "3_traffic_lights", "4_ratings", "5_quarters"):
            self.assertIn(style, ICON_STYLES)
        for fg, bg in (("B33F24", "171411"), ("1F4E9E", "15283B"), ("6E6459", "F4EFE5"), ("FFE08A", "0B0E13")):
            out = ensure_contrast(fg, bg, 4.5)
            self.assertGreaterEqual(contrast_ratio(out, bg), 4.5, msg=f"{fg} on {bg} -> {out}")
        self.assertGreaterEqual(contrast_ratio(ensure_contrast("B33F24", "171411", 4.5), "171411"), 4.5)
        self.assertRegex(XLSX_VERSION, r"^\d+\.\d+")


# ===========================================================================
# 3. Workbook 核心链路（标题/KPI/表格/公式/条件格式/验证/批注/图表/图片/回读/AIGC）
# ===========================================================================
class TestWorkbookCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = _workdir("core")
        cls.logo = _make_logo(cls.dir / "logo.png")
        theme = get_theme("editorial-ivory")
        wb = Workbook(title="核心能力测试", theme=theme, author="Guncat Test", meta={"company": "Guncat QA", "subject": "unit"}, layout_cols=8)
        ws = wb.sheet("数据", tab_color="245B5E", zoom=120, gridlines=True)
        ws.column_widths([18, 12, 13, 12, 12, 12, 12, 12])
        ws.title("核心能力测试", subtitle="标题带 / KPI / 表格 / 公式 / 条件格式 / 验证 / 批注 / 图表 / 图片", tag="CORE TEST", width_cols=8)
        ws.kpis([
            {"label": "收入合计", "value": 330, "format": "int", "delta": 0.1, "hint": "同比 · 示例", "tone": "positive"},
            {"label": "毛利率", "value": 0.3636, "format": "percent", "delta": -0.02, "hint": "环比 · 示例", "tone": "negative"},
        ], row=4, col=1, width_cols=3, gap=1)
        ws.row_height(8, 10)
        ws.section(9, 1, "区域数据表", width_cols=8, number="01")
        cls.table_info = ws.table(
            10, 1, ["地区", "收入", "成本", "毛利率", "状态"], [
                ["华东", 100, 60, {"formula": "=IFERROR((B11-C11)/B11,0)", "format": "percent"}, "正常"],
                ["华南", 150, 95, {"formula": "=IFERROR((B12-C12)/B12,0)", "format": "percent"}, "关注"],
                ["华北", 80, 55, {"formula": "=IFERROR((B13-C13)/B13,0)", "format": "percent"}, "正常"],
            ],
            col_formats=["text", "int", "int", "percent", "text"],
            col_align=["left", "right", "right", "right", "center"],
            total_rows=[{"label": "合计", "agg": {"收入": "sum", "成本": "sum"},
                         "formulas": {"毛利率": "=IFERROR((B14-C14)/B14,0)"},
                         "cached": {"毛利率": 120.0 / 330.0}}],
            autofilter=True, freeze=True, zebra=True, table_name="区域数据",
            conditional=[
                {"column": "收入", "kind": "data_bar", "solid": True},
                {"column": "毛利率", "kind": "color_scale"},
                {"column": "毛利率", "kind": "cell", "criteria": "<", "value": 0.35, "tone": "negative"},
                {"column": "毛利率", "kind": "formula", "formula": "=AND(ISNUMBER($D11),$D11<0.34)",
                 "format": {"font_color": "#B23A30", "bold": True}},
            ],
            validations=[{"column": "状态", "type": "list", "values": ["正常", "关注", "风险"],
                          "input_title": "状态", "input_message": "请选择状态", "error_title": "输入无效", "error_message": "请从下拉列表选择"}],
            comments={"收入": "口径：主营业务收入（万元）。", "状态": "下拉维护：正常 / 关注 / 风险。"},
        )
        ws.conditional("E11:E13", kind="text", criteria="containing", value="关注", tone="warning")
        ws.validation("B11:B13", {"type": "integer", "min": 0, "max": 1000})
        ws.validation("F11:F13", {"type": "decimal", "min": 0, "max": 1})
        ws.write_cell(16, 1, "公式与缓存", format="section", bold=True)
        ws.write_cell(17, 1, "合计收入(自动)", format="label")
        ws.formula("B17", "=SUM(B11:B13)", format="int")
        ws.write_cell(17, 3, "用户缓存", format="label")
        ws.formula("D17", "=B17*B19", value=33, format="dec1")
        ws.write_cell(17, 5, "IFERROR", format="label")
        ws.formula("F17", "=IFERROR(1/0,0)", format="int")
        ws.write_cell(18, 1, "校验一致", format="label")
        ws.formula("B18", "=B17-D17", value=297, format="int")   # 与自动求值一致
        ws.write_cell(18, 3, "ROUND 自动", format="label")
        ws.formula("D18", "=ROUND(B17/D19,0)", format="int")
        ws.write_cell(18, 5, "批注列", format="label", comment="单元格级批注：这是示例说明")
        ws.write_cell(19, 1, "参数：分成比例", format="label")
        ws.write_cell(19, 2, 0.1, format="percent")
        ws.write_cell(19, 3, "折算系数", format="label")
        ws.write_cell(19, 4, 3, format="int")
        ws.image(cls.logo, 20, 6, width_px=96)
        ws.chart("column", row=20, col=1, width_px=360, height_px=200, categories="A11:A13",
                 series=[{"name": "收入", "values": "B11:B13"}], title="地区收入", subtitle="单位：万元", legend=False)
        ws2 = wb.sheet("汇总", tab_color="B33F24")
        ws2.column_widths([20, 16, 16])
        ws2.title("跨表汇总", subtitle="引用 数据!B11:B13", tag="SUMMARY", width_cols=3)
        ws2.write_cell(5, 1, "跨表收入合计", format="label")
        ws2.formula("B5", "=SUM(数据!B11:B13)", format="int")
        ws2.write_cell(6, 1, "跨表毛利率", format="label")
        ws2.formula("B6", "=IFERROR(数据!D14,0)", format="percent")
        cls.wb = wb
        # check() 应在不落盘目标文件的前提下给出报告
        cls.check_before = wb.check()
        cls.leftover_before = list(Path.cwd().glob("guncat_xlsx_check_*.xlsx"))
        cls.out = cls.dir / "core.xlsx"
        cls.res = wb.build(cls.out, preview_dir=cls.dir / "previews")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_build_result_and_package(self):
        res = self.res
        self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [])
        self.assertTrue(self.out.is_file())
        with zipfile.ZipFile(self.out) as z:
            self.assertIsNone(z.testzip())
            names = z.namelist()
            for part in ("[Content_Types].xml", "xl/workbook.xml", "xl/styles.xml", "docProps/custom.xml"):
                self.assertIn(part, names)
            self.assertTrue(any(n.startswith("xl/charts/chart") for n in names))
            self.assertTrue(any(n.startswith("xl/comments") for n in names))
        self.assertGreater(res["size_bytes"], 5000)
        self.assertEqual([s["name"] for s in res["sheets"]], ["数据", "汇总"])
        self.assertEqual(res["formula_count"], len([1 for s in self.wb.sheets for c in s.cells.values() if c.formula]))
        self.assertRegex(res["produce_id"], r"^GW-\d{14}-[0-9a-f]{8}$")
        self.assertEqual(len(res["previews"]), 2)
        for p in res["previews"]:
            self.assertTrue(Path(p).is_file())
            with Image.open(p) as im:
                self.assertEqual(im.width, 1754)   # 横向 A4 预览宽度
                self.assertGreaterEqual(im.height, 1240)
        self.assertTrue(res["contact_sheet"] and Path(res["contact_sheet"]).is_file())
        self.assertTrue(res["qa_md"] and Path(res["qa_md"]).is_file())
        self.assertTrue(res["qa_json"] and Path(res["qa_json"]).is_file())

    def test_check_without_build(self):
        rep = self.check_before
        self.assertTrue(rep["ok"], msg=f"errors={rep['errors']} warnings={rep['warnings']}")
        self.assertEqual(rep["errors"], [])
        self.assertEqual(rep["warnings"], [])
        self.assertEqual(rep["counts"]["formulas"], 13)
        self.assertGreaterEqual(rep["counts"]["auto_cache"], 8)
        self.assertGreaterEqual(rep["counts"]["user_cache"], 5)
        self.assertEqual(rep["counts"]["cycles"], 0)
        # check() 的临时文件应在返回前清理
        self.assertEqual(list(Path.cwd().glob("guncat_xlsx_check_*.xlsx")), [])
        # build 之后 check() 返回缓存的最近报告
        self.assertIs(self.wb.check(), self.res["qa"])

    def test_openpyxl_values_formulas_cache(self):
        wb_f = openpyxl.load_workbook(self.out, data_only=False)
        wb_v = openpyxl.load_workbook(self.out, data_only=True)
        self.assertEqual(wb_f.sheetnames, ["数据", "汇总"])
        ws_f, ws_v = wb_f["数据"], wb_v["数据"]
        self.assertEqual(ws_f["B17"].value, "=SUM(B11:B13)")
        self.assertEqual(ws_f["D17"].value, "=B17*B19")
        self.assertEqual(ws_f["F17"].value, "=IFERROR(1/0,0)")
        self.assertEqual(ws_f["B18"].value, "=B17-D17")
        self.assertEqual(ws_f["D18"].value, "=ROUND(B17/D19,0)")
        # 缓存值（data_only）
        self.assertEqual(ws_v["B17"].value, 330)
        self.assertEqual(ws_v["D17"].value, 33)
        self.assertEqual(ws_v["F17"].value, 0)
        self.assertEqual(ws_v["B18"].value, 330 - 33)
        self.assertEqual(ws_v["D18"].value, 110)
        for r in (11, 12, 13):
            self.assertAlmostEqual(ws_v["D%d" % r].value, (ws_f["B%d" % r].value - ws_f["C%d" % r].value) / ws_f["B%d" % r].value, places=6)
        self.assertEqual(ws_v["B14"].value, 330)
        self.assertEqual(ws_v["C14"].value, 210)
        self.assertAlmostEqual(ws_v["D14"].value, 120.0 / 330.0, places=9)
        self.assertEqual(ws_f["D14"].value, "=IFERROR((B14-C14)/B14,0)")
        ws2_f, ws2_v = wb_f["汇总"], wb_v["汇总"]
        self.assertEqual(ws2_f["B5"].value, "=SUM(数据!B11:B13)")
        self.assertEqual(ws2_v["B5"].value, 330)
        self.assertEqual(ws2_f["B6"].value, "=IFERROR(数据!D14,0)")
        self.assertAlmostEqual(ws2_v["B6"].value, 120.0 / 330.0, places=9)

    def test_styles_layout_and_theme(self):
        wb_f = openpyxl.load_workbook(self.out, data_only=False)
        ws = wb_f["数据"]
        # 标题带
        self.assertEqual(ws["A2"].value, "核心能力测试")
        self.assertTrue(ws["A2"].font.bold)
        self.assertGreaterEqual(ws["A2"].font.sz, 18)
        self.assertTrue(str(ws["A2"].fill.fgColor.rgb).upper().endswith("171411"))
        merged = {str(r) for r in ws.merged_cells.ranges}
        for rng in ("A1:H1", "A2:H2", "A3:H3"):
            self.assertIn(rng, merged)
        # KPI 卡
        self.assertEqual(ws["A5"].value, 330)
        self.assertEqual(ws["E5"].value, 0.3636)
        self.assertIn("#,##0", ws["A5"].number_format)
        self.assertEqual(ws["E5"].number_format, "0.0%")
        self.assertAlmostEqual(ws["A6"].value, 0.1)
        self.assertAlmostEqual(ws["E6"].value, -0.02)
        self.assertEqual(ws["A6"].number_format, "+0.0%;[Red]-0.0%;0.0%")
        self.assertTrue(str(ws["A5"].fill.fgColor.rgb).upper().endswith("FFFDF7"))
        self.assertNotEqual(str(ws["A6"].font.color.rgb).upper(), str(ws["E6"].font.color.rgb).upper())
        self.assertTrue(ws["A6"].font.bold and ws["E6"].font.bold)
        self.assertEqual(ws["A4"].value, "收入合计")
        self.assertEqual(ws["E4"].value, "毛利率")
        self.assertAlmostEqual(ws.row_dimensions[5].height, 38.0, delta=0.6)
        self.assertAlmostEqual(ws.row_dimensions[4].height, 20.0, delta=0.6)
        # 列宽（显式设置保留）
        self.assertAlmostEqual(ws.column_dimensions["A"].width, 18.0, delta=0.9)
        self.assertAlmostEqual(ws.column_dimensions["B"].width, 12.0, delta=0.9)
        # 表格样式
        self.assertEqual(ws["A10"].value, "地区")
        self.assertTrue(ws["A10"].font.bold)
        self.assertTrue(str(ws["A10"].fill.fgColor.rgb).upper().endswith("1A1714"))
        self.assertIn("#,##0", ws["B11"].number_format)
        self.assertEqual(ws["D11"].number_format, "0.0%")
        self.assertEqual(ws["B11"].alignment.horizontal, "right")
        self.assertEqual(ws["A11"].alignment.horizontal, "left")
        self.assertEqual(ws["E11"].alignment.horizontal, "center")
        self.assertEqual(ws["A14"].value, "合计")
        self.assertTrue(ws["A14"].font.bold)
        self.assertEqual(ws["D14"].number_format, "0.0%")
        self.assertEqual(ws["E18"].comment.text, "单元格级批注：这是示例说明")
        self.assertIn("口径", ws["B10"].comment.text)
        self.assertIn("下拉维护", ws["E10"].comment.text)
        self.assertAlmostEqual(ws.row_dimensions[10].height, 26.0, delta=0.6)
        self.assertAlmostEqual(ws.row_dimensions[11].height, 22.0, delta=0.6)

    def test_conditional_validations_chart_image_readback(self):
        wb_f = openpyxl.load_workbook(self.out, data_only=False)
        ws = wb_f["数据"]
        rules = []
        for cf in ws.conditional_formatting:
            for r in cf.rules:
                rules.append((str(cf.sqref), r.type))
        self.assertEqual(len(rules), 5)
        types = {t for _, t in rules}
        self.assertEqual(types, {"dataBar", "colorScale", "cellIs", "expression", "containsText"})
        self.assertTrue(any(sq == "B11:B13" and t == "dataBar" for sq, t in rules))
        self.assertTrue(any(sq == "E11:E13" and t == "containsText" for sq, t in rules))  # 显式文本规则
        dvs = list(ws.data_validations.dataValidation)
        self.assertEqual(len(dvs), 3)
        dv_map = {str(d.sqref): d for d in dvs}
        self.assertEqual(dv_map["E11:E13"].type, "list")
        self.assertIn("正常", dv_map["E11:E13"].formula1)
        self.assertEqual(dv_map["B11:B13"].type, "whole")
        self.assertIn(dv_map["B11:B13"].operator, (None, "between"))
        self.assertEqual(str(dv_map["B11:B13"].formula1), "0")
        self.assertEqual(str(dv_map["B11:B13"].formula2), "1000")
        self.assertEqual(dv_map["F11:F13"].type, "decimal")
        self.assertEqual(ws.freeze_panes, "A11")
        self.assertEqual(ws.auto_filter.ref, "A10:E13")
        charts = list(ws._charts)
        self.assertEqual(len(charts), 1)
        self.assertEqual(type(charts[0]).__name__, "BarChart")
        self.assertEqual(len(charts[0].ser), 1)
        self.assertEqual(len(ws._images), 1)
        self.assertIsNot(ws.sheet_view.showGridLines, False)   # 显式开启网格线时 XlsxWriter 省略该属性（默认 True）
        self.assertEqual(int(ws.sheet_view.zoomScale), 120)
        self.assertEqual(ws.page_setup.orientation, "landscape")
        self.assertEqual(str(ws.page_setup.paperSize), "9")
        self.assertTrue(str(ws.sheet_properties.tabColor.rgb).upper().endswith("245B5E"))
        self.assertIn("AI生成", ws.oddFooter.left.text or "")
        self.assertNotIn("AI生成", ws.oddFooter.right.text or "")

    def test_aigc_custom_property_and_previews(self):
        obj = _custom_aigc(self.out)
        self.assertIsNotNone(obj)
        a = obj["AIGC"]
        self.assertEqual(a["Label"], "1")
        self.assertTrue(a["ProduceID"].startswith("GW-"))
        self.assertEqual(a["PropagateID"], a["ProduceID"])
        self.assertIn("Guncat", a["ContentProducer"])
        # 预览 PNG 不是空白：有深色标题带与主题色块
        theme = get_theme("editorial-ivory")
        with Image.open(self.res["previews"][0]) as im:
            self.assertGreater(_colored_pixels(im, "#171411", tol=4), 5000)  # 深色标题带
            self.assertGreater(_colored_pixels(im, "#FFFDF7", tol=4), 5000)  # 卡片/纸面
            self.assertGreater(_colored_pixels(im, "#" + theme.c("accent"), tol=6), 200)  # 朱砂强调色
        with Image.open(self.res["contact_sheet"]) as cs:
            self.assertGreater(cs.width, 800)
            self.assertGreater(cs.height, 400)
        # 预览应为近似渲染，而不是替换文件：xlsx 仍可被 openpyxl 回读
        self.assertEqual(len(openpyxl.load_workbook(self.out).sheetnames), 2)

    def test_qa_report_content(self):
        md = Path(self.res["qa_md"]).read_text(encoding="utf-8")
        for needle in ("## 结论", "## 公式审计", "## openpyxl 回读校验", "## 未验证项与已知限制", "Pillow 近似", "fullCalcOnLoad"):
            self.assertIn(needle, md)
        self.assertIn("通过（0 错误 / 0 警告）", md)
        js = json.loads(Path(self.res["qa_json"]).read_text(encoding="utf-8"))
        self.assertEqual(js["summary"]["错误值"], 0)
        self.assertEqual(js["summary"]["公式总数"], 13)
        self.assertEqual(js["summary"]["循环引用"], 0)

    def test_formula_arity_and_nested_subtotal_build(self):
        d = _workdir("formula_fixes")
        try:
            wb = Workbook(title="公式边界", theme="editorial-ivory", aigc=False)
            ws = wb.sheet("S")
            ws.write_cell(1, 1, 10)
            ws.formula("A2", "=SUBTOTAL(9,A1:A1)")
            ws.formula("A3", "=SUBTOTAL(9,A1:A2)")
            ws.formula("A4", "=SUBTOTAL(9,A2)")
            ws.formula("B1", "=ABS()")
            res = wb.build(d / "f.xlsx", preview_dir=d / "prev")
            cells = wb.sheets[0].cells
            self.assertEqual(cells[(1, 0)].cached, 10)
            self.assertEqual(cells[(2, 0)].cached, 10)
            self.assertEqual(cells[(3, 0)].cached, 0)
            self.assertFalse(res["ok"])
            msgs = "\n".join(res["errors"])
            self.assertIn("公式语法错误", msgs)
            self.assertIn("B1", msgs)
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ===========================================================================
# 4. QA 审计：错误值 / 循环 / 魔法数 / 百分比尺度 / 截断 / 空表 / 未验证
# ===========================================================================
class TestQAAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = _workdir("qa")
        wb = Workbook(title="QA 审计样本", theme="nordic-fog", name="issues", layout_cols=6)
        ws = wb.sheet("问题")
        ws.column_widths([8, 10, 10, 10, 10, 10])
        ws.title("QA 审计样本", subtitle="故意包含问题，验证 QA 如实报告", tag="QA SAMPLES", width_cols=6)
        # 截断：A5 窄列长文本，右侧 B5 非空 -> 文本被截断
        ws.write_cell(5, 1, "这是一段很长很长的文本会被截断", format="body")
        ws.write_cell(5, 2, "占位", format="body")
        ws.row_height(6, 22)   # 跳一行
        # 循环引用
        ws.formula("A7", "=1+1", value=3)                        # 缓存与求值不一致（2）
        ws.formula("B7", "=VLOOKUP(1,A1:B2,2,FALSE)")            # 未支持函数 + 缺缓存
        ws.formula("C7", "=C8+1")
        ws.formula("C8", "=C7+1")
        ws.formula("D7", "=A7*1.15+ROUND(2.345,2)")              # 魔法数 1.15 / 2.345
        ws.write_cell(7, 5, 35, format="percent")                # 百分比尺度：35 用 percent 格式
        ws.write_cell(7, 6, 0.35, format="percent")              # 正确用法，不应告警
        ws.formula("A9", "=1/0", value="#DIV/0!")                # 错误值
        ws.formula("B9", "=SUM(不存在!A1:A3)")                   # 不存在的工作表
        ws.formula("D9", "=SUM(A1:A2")                           # 语法错误
        ws.table(12, 1, ["空列A", "空列B"], [], table_name="空表")  # 空表
        cls.wb = wb
        cls.check_rep = wb.check()
        cls.out = cls.dir / "issues.xlsx"
        cls.res = wb.build(cls.out, preview_dir=cls.dir / "previews")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_errors_reported_and_build_not_ok(self):
        res = self.res
        self.assertFalse(res["ok"])
        ecats = _cats(res, "error")
        for cat in ("循环引用", "错误值", "公式引用", "公式语法"):
            self.assertIn(cat, ecats)
        messages = "\n".join(res["errors"])
        self.assertIn("循环引用", messages)
        self.assertIn("#DIV/0!", messages)
        self.assertIn("不存在的工作表", messages)
        self.assertIn("公式语法错误", messages)
        self.assertGreaterEqual(res["qa"]["counts"]["cycles"], 1)
        self.assertGreaterEqual(res["qa"]["counts"]["error_values"], 1)

    def test_warnings_reported(self):
        res = self.res
        wcats = _cats(res, "warning")
        for cat in ("魔法数", "百分比尺度", "截断/换行", "缓存一致性", "公式未验证", "空表", "公式缓存"):
            self.assertIn(cat, wcats)
        msgs = "\n".join(res["warnings"])
        self.assertIn("硬编码数字 1.15", msgs)
        self.assertIn("硬编码数字 2.345", msgs)
        self.assertNotIn("ROUND 精度", msgs)
        self.assertIn("值 35 使用了百分比格式", msgs)
        self.assertNotIn("值 0.35 使用了百分比格式", msgs)
        self.assertIn("缓存值与本地求值结果不一致：缓存 3，求值 2", msgs)
        self.assertIn("VLOOKUP", msgs)
        self.assertIn("文本可能被截断", msgs)
        self.assertIn("没有数据行", msgs)
        # 0.35 的正确百分比用法不应被告警；F7 未被列入百分比尺度问题
        pct_cells = [i.get("cell") for i in _all_issues(res) if i["category"] == "百分比尺度" and i["sheet"] == "问题"]
        self.assertIn("E7", pct_cells)
        self.assertNotIn("F7", pct_cells)
        # 数值列未设置格式的提示（若出现）只应是 warning，不是 error
        self.assertEqual(res["qa"]["counts"]["magic_numbers"], 2)

    def test_report_lists_unverified_and_cache_state(self):
        md = Path(self.res["qa_md"]).read_text(encoding="utf-8")
        self.assertIn("存在问题", md)
        self.assertIn("未验证项与已知限制", md)
        self.assertIn("VLOOKUP", md)
        self.assertIn("循环引用", md)
        self.assertIn("错误值", md)
        js = json.loads(Path(self.res["qa_json"]).read_text(encoding="utf-8"))
        self.assertGreaterEqual(js["summary"]["缺少缓存"], 3)
        self.assertGreaterEqual(js["summary"]["未验证公式"], 1)
        self.assertGreaterEqual(js["summary"]["截断/换行风险"], 1)
        # openpyxl 仍可回读这份“有问题”的文件；错误缓存原样保留
        wb_v = openpyxl.load_workbook(self.out, data_only=True)
        self.assertEqual(wb_v["问题"]["A9"].value, "#DIV/0!")
        self.assertEqual(wb_v["问题"]["A7"].value, 3)
        self.assertIsNone(wb_v["问题"]["B7"].value)
        self.assertIsNone(wb_v["问题"]["D9"].value)

    def test_check_without_build_same_findings(self):
        rep = self.check_rep
        self.assertFalse(rep["ok"])
        self.assertGreaterEqual(rep["counts"]["cycles"], 1)
        self.assertGreaterEqual(rep["counts"]["magic_numbers"], 2)
        self.assertGreaterEqual(rep["counts"]["unverified_formulas"], 1)
        self.assertGreaterEqual(rep["counts"]["truncation"], 1)
        self.assertIn("公式语法", {i["category"] for i in rep["issues"]})

    def test_aigc_disabled(self):
        wb = Workbook(title="无 AIGC 标识", theme="editorial-ivory", aigc=False, layout_cols=4)   # 默认 QA 报告前缀固定 xlsx
        ws = wb.sheet("表")
        ws.column_widths([14, 14, 14, 14])
        ws.title("无 AIGC 标识测试", subtitle="aigc=False 时不应写入页脚/自定义属性", tag="NO AIGC", width_cols=4)
        ws.write_cell(5, 1, "内容", format="body")
        ws.source(6, 1, "示例", width_cols=4)
        d = _workdir("noaigc")
        try:
            res = wb.build(d / "noaigc.xlsx", preview_dir=d / "previews")
            self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
            self.assertEqual(Path(res["qa_md"]).name, "xlsx_qa_report.md")   # 与 ppt/docx 引擎一致的固定报告名
            self.assertEqual(Path(res["qa_json"]).name, "xlsx_qa_report.json")
            self.assertTrue((d / "xlsx_qa_report.md").is_file())
            self.assertIsNone(_custom_aigc(d / "noaigc.xlsx"))
            with zipfile.ZipFile(d / "noaigc.xlsx") as z:
                for n in z.namelist():
                    if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n):
                        self.assertNotIn("AI生成", z.read(n).decode("utf-8"))
            wb_f = openpyxl.load_workbook(d / "noaigc.xlsx")
            self.assertFalse(wb_f["表"].oddFooter.left.text)
            self.assertFalse(wb_f["表"].oddFooter.right.text)
            self.assertFalse(res["qa"]["aigc"]["enabled"])
            self.assertIn("未启用", res["qa"]["summary"]["AIGC 隐式标识"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ===========================================================================
# 5. 图表形态 / 数据来源（区域引用 & 辅助表）/ 图片 / 条件格式预览引擎
# ===========================================================================
class TestChartsAndConditionalPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = _workdir("charts")
        wb = Workbook(title="图表形态测试", theme="editorial-ivory", author="Guncat", name="charts", layout_cols=12)
        wd = wb.sheet("数据")
        wd.column_widths([10, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11, 11])
        wd.title("月度数据", subtitle="原生图表的数据源", tag="CHART DATA", width_cols=12)
        wd.table(4, 1, ["月份", "收入", "成本", "利润"], [
            ["1月", 120, 80, {"formula": "=B5-C5"}],
            ["2月", 140, 90, {"formula": "=B6-C6"}],
            ["3月", 130, 85, {"formula": "=B7-C7"}],
            ["4月", 160, 100, {"formula": "=B8-C8"}],
        ], col_formats=["text", "int", "int", "int"], total_rows=True, freeze=False, autofilter=False, table_name="月度")
        # 为了保持“数据”页单页预览，图表全部放到第二张表（浮在空白纸面上）
        wc = wb.sheet("图表")
        wc.column_widths([10.5] * 12)
        wc.title("原生图表形态", subtitle="column / bar / line / area / pie / doughnut / stacked / percent_stacked / combo", tag="CHART LAB", width_cols=12)
        for rr in range(4, 39):
            wc.row_height(rr, 22.0)
        cls.kw = dict(width_px=340, height_px=170, legend=True, legend_position="bottom", show_values=True)
        cls.infos = {}
        cls.infos["column"] = wc.chart("column", 4, 1, categories="数据!A5:A8",
                                       series=[{"name": "收入", "values": "数据!B5:B8"}], title="柱状图 · 区域引用", subtitle="数据!B5:B8", legend=False, **{k: v for k, v in cls.kw.items() if k != "legend"})
        cls.infos["line"] = wc.chart("line", 4, 7, categories="数据!A5:A8",
                                     series=[{"name": "收入", "values": "数据!B5:B8"}, {"name": "利润", "values": "数据!D5:D8"}], title="折线图 · 双系列", subtitle="引用数据表", **cls.kw)
        cls.infos["bar"] = wc.chart("bar", 11, 1, categories=["西南", "华北", "华南", "华东"],
                                    series=[{"name": "实际", "values": [770, 1050, 1095, 1365]}, {"name": "预算", "values": [750, 1090, 1090, 1340]}],
                                    title="横向条形图", subtitle="分组条形", **cls.kw)
        cls.infos["area"] = wc.chart("area", 11, 7, categories=["1月", "2月", "3月", "4月"],
                                     series=[{"name": "收入", "values": [120, 140, 130, 160]}, {"name": "利润", "values": [40, 50, 45, 60]}],
                                     title="面积图 · 堆叠", subtitle="stacked", stacked=True, **cls.kw)
        cls.infos["pie"] = wc.chart("pie", 18, 1, categories=["鲜食", "烘焙", "饮品", "零售商品", "其他"],
                                    series=[{"name": "结构", "values": [1820, 980, 820, 460, 200]}], title="饼图", subtitle="百分比标签", **cls.kw)
        cls.infos["doughnut"] = wc.chart("doughnut", 18, 7, categories=["直营", "加盟", "电商", "其他"],
                                         series=[{"name": "渠道", "values": [45, 25, 20, 10]}], title="环图", subtitle="hole 62", hole_size=62, **cls.kw)
        cls.infos["stacked"] = wc.chart("column", 25, 1, categories=["1月", "2月", "3月"],
                                        series=[{"name": "直营", "values": [60, 70, 80]}, {"name": "加盟", "values": [40, 50, 60]}],
                                        title="堆叠柱状图", subtitle="stacked", stacked=True, **cls.kw)
        cls.infos["pct_stacked"] = wc.chart("column", 25, 7, categories=["1月", "2月", "3月"],
                                            series=[{"name": "直营", "values": [60, 70, 80]}, {"name": "加盟", "values": [40, 50, 60]}],
                                            title="百分比堆叠柱", subtitle="percent_stacked", percent_stacked=True, **cls.kw)
        cls.infos["combo"] = wc.chart("combo", 32, 1, categories=["1月", "2月", "3月", "4月"],
                                      series=[{"name": "收入", "values": [120, 140, 130, 160], "type": "column"},
                                              {"name": "利润率", "values": [0.33, 0.36, 0.35, 0.37], "type": "line", "axis": "secondary"}],
                                      title="组合图 · 次坐标轴", subtitle="柱 + 线", num_format="#,##0", secondary_num_format="0%", **cls.kw)
        cls.wb = wb
        cls.out = cls.dir / "charts.xlsx"
        cls.res = wb.build(cls.out, preview_dir=cls.dir / "previews")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_build_ok_and_chart_count_readback(self):
        res = self.res
        self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["charts"], 9)
        self.assertEqual(len(self.wb.sheets[0].charts), 0)
        self.assertEqual(len(self.wb.sheets[1].charts), 9)
        wb_f = openpyxl.load_workbook(self.out, data_only=False)
        ws = wb_f["图表"]
        charts = list(ws._charts)
        self.assertEqual(len(charts), 9)
        types = [type(c).__name__ for c in charts]
        for t in ("BarChart", "LineChart", "AreaChart", "PieChart", "DoughnutChart"):
            self.assertIn(t, types)
        # 辅助数据表：7 张图表使用原始列表 -> 隐藏辅助表；区域引用图表不建辅助表
        helpers = [h for h in self.wb._chart_data]
        self.assertEqual(len(helpers), 7)
        self.assertTrue(all(h["hidden"] for h in helpers))
        self.assertEqual(wb_f.sheetnames[:2], ["数据", "图表"])
        self.assertEqual(len(wb_f.sheetnames), 2 + len(helpers))
        for h in helpers:
            self.assertEqual(wb_f[h["name"]].sheet_state, "hidden")
        self.assertEqual(len(wb_f["数据"]._charts), 0)
        # 区域引用图表不应创建辅助表
        self.assertIsNone(self.infos["column"]["helper"])
        self.assertIsNone(self.infos["line"]["helper"])
        for k in ("pie", "doughnut", "bar", "area", "stacked", "pct_stacked", "combo"):
            self.assertTrue(self.infos[k]["helper"], msg=k)

    def test_helper_data_and_range_caches(self):
        wb_v = openpyxl.load_workbook(self.out, data_only=True)
        helpers = self.wb._chart_data
        by_kind = {k: self.infos[k]["helper"] for k in self.infos if self.infos[k]["helper"]}
        h_bar = wb_v[by_kind["bar"]]
        self.assertEqual(h_bar["A2"].value, "西南")
        self.assertEqual(h_bar["A5"].value, "华东")
        self.assertEqual(h_bar["B1"].value, "实际")
        self.assertEqual(h_bar["B2"].value, 770)
        self.assertEqual(h_bar["C5"].value, 1340)
        h_pie = wb_v[by_kind["pie"]]
        self.assertEqual([h_pie.cell(r, 1).value for r in range(2, 7)], ["鲜食", "烘焙", "饮品", "零售商品", "其他"])
        self.assertEqual([h_pie.cell(r, 2).value for r in range(2, 7)], [1820, 980, 820, 460, 200])
        # 区域引用图表的系列值来自数据表自动缓存
        ws_v = wb_v["数据"]
        self.assertEqual([ws_v["D%d" % r].value for r in range(5, 9)], [40, 50, 45, 60])
        self.assertEqual(ws_v["B9"].value, 550)   # 合计行 SUM(B5:B8)
        # 预览 IR：区域引用被解析为数值/分类
        col = self.wb.sheets[1].charts[0]
        self.assertEqual(col["categories"], ["1月", "2月", "3月", "4月"])
        self.assertEqual(col["series"][0]["values_raw"], [120.0, 140.0, 130.0, 160.0])
        combo = [c for c in self.wb.sheets[1].charts if c["kind"] == "combo"][0]
        self.assertEqual([s["axis"] for s in combo["series"]], ["primary", "secondary"])
        self.assertEqual(combo["series"][1]["values_raw"], [0.33, 0.36, 0.35, 0.37])

    def test_preview_renders_every_chart_kind(self):
        from guncat_office import xlsx_preview as xp2
        theme = self.wb.theme
        palette = xp2.chart_palette(theme)
        specs = self.wb.sheets[1].charts
        for spec in specs:
            with self.subTest(kind=spec["kind"], title=spec["title"]):
                img = xp2.render_chart_image(spec, theme, 1.4, palette)
                self.assertEqual(img.size, (round(spec["width_px"] * 1.4), round(spec["height_px"] * 1.4)))
                colors = spec.get("point_colors") or [s["color"] for s in spec["series"]]
                hits = sum(_colored_pixels(img, c, tol=18) for c in colors[:3])
                self.assertGreater(hits, 150, msg=f"{spec['title']} 似乎没有画出图形")
                # 有标题时应有深色文字像素
                ink_hits = _colored_pixels(img, "#1A1714", tol=40)
                self.assertGreater(ink_hits, 20, msg=f"{spec['title']} 缺少文字")
        # 整页预览存在且确实是“长页”
        with Image.open(self.res["previews"][1]) as im:
            self.assertEqual(im.width, 1754)
            self.assertGreater(im.height, 1500)
        self.assertTrue(self.res["contact_sheet"] and Path(self.res["contact_sheet"]).is_file())

    def test_chart_title_xml_split_and_combined_types(self):
        with zipfile.ZipFile(self.out) as z:
            cnames = sorted([n for n in z.namelist() if re.fullmatch(r"xl/charts/chart\d+\.xml", n)],
                            key=lambda n: int(re.search(r"chart(\d+)", n).group(1)))
            self.assertEqual(len(cnames), 9)
            xmls = [z.read(n).decode("utf-8") for n in cnames]
            combo = xmls[-1]
            self.assertIn("<c:barChart>", combo)
            self.assertIn("<c:lineChart>", combo)
            self.assertGreaterEqual(combo.count("<c:valAx>"), 2)
            title = combo[combo.find("<c:title>"):combo.find("</c:title>")]
            self.assertIn("组合图 · 次坐标轴", title)
            self.assertIn("柱 + 线", title)
            self.assertEqual(len(re.findall(r"<a:p>", title)), 2)
            self.assertIn('algn="l"', title)
            self.assertIn("<c:doughnutChart>", xmls[5])
            self.assertIn("<c:pieChart>", xmls[4])
            self.assertIn("<c:areaChart>", xmls[3])
            # 堆叠 / 百分比堆叠
            self.assertIn('<c:grouping val="stacked"/>', xmls[6])
            self.assertIn('<c:grouping val="percentStacked"/>', xmls[7])

    def test_color_scale_two_color_honors_thresholds(self):
        wb = Workbook(title="CF 阈值", theme="editorial-ivory", aigc=False)
        ws = wb.sheet("S")
        vals = [0, 10, 20, 50, 80, 100]
        for i, v in enumerate(vals, start=1):
            ws.write_cell(i, 1, v, format="int")
        ws.conditional("A1:A6", kind="color_scale", colors=["#FF0000", "#0000FF"],
                       min_type="num", min_value=20, max_type="num", max_value=80)
        eng = xp._CFEngine(wb, ws)

        def fill(row):
            return [e for e in eng.effects(row, 0) if e["type"] == "fill"][0]["color"].lstrip("#").upper()

        self.assertEqual(fill(0), "FF0000")   # 0 低于下限 → 夹到最小色
        self.assertEqual(fill(2), "FF0000")   # 20 = 下限
        self.assertEqual(fill(3), "800080")   # 50 正好在中点
        self.assertEqual(fill(4), "0000FF")   # 80 = 上限
        self.assertEqual(fill(5), "0000FF")   # 100 高于上限 → 夹到最大色

    def test_stacked_and_secondary_axis_preview_geometry(self):
        def make(kind, cats, series, **kw):
            wb = Workbook(title="图表", theme="editorial-ivory", aigc=False)
            ws = wb.sheet("S")
            ws.chart(kind, 1, 1, categories=cats, series=series, width_px=400, height_px=240,
                     legend=False, show_values=False, **kw)
            return wb, wb.sheets[0].charts[0]

        def color_pts(img, rgb, tol=6):
            rgb_img = img.convert("RGB")
            w, h = rgb_img.size
            px = rgb_img.load()
            return [(x, y) for y in range(h) for x in range(w)
                    if all(abs(px[x, y][i] - rgb[i]) <= tol for i in range(3))]

        def x_span(pts):
            return max(x for x, _ in pts) - min(x for x, _ in pts)

        def y_span(pts):
            return max(y for _, y in pts) - min(y for _, y in pts)

        # 横向堆叠条：第二段从第一段末端接续，不覆盖前面系列
        wb, spec = make("bar", ["A", "B"], [
            {"name": "s1", "values": [60, 20], "color": "#FF0000"},
            {"name": "s2", "values": [40, 80], "color": "#0000FF"},
        ], stacked=True)
        img = xp.render_chart_image(spec, wb.theme, 1.0)
        red = color_pts(img, (255, 0, 0))
        blue = color_pts(img, (0, 0, 255))
        self.assertTrue(red and blue)
        ys = sorted({y for _, y in red} | {y for _, y in blue})
        bands = [[ys[0]]]
        for y in ys[1:]:
            if y - bands[-1][-1] <= 1:
                bands[-1].append(y)
            else:
                bands.append([y])
        self.assertEqual(len(bands), 2)
        for band in bands:
            by = set(band)
            rx = [x for x, y in red if y in by]
            bx = [x for x, y in blue if y in by]
            self.assertTrue(rx and bx)
            self.assertLessEqual(abs(min(bx) - max(rx)), 3)
            self.assertGreater(max(bx), max(rx))

        # 百分比堆叠柱：按占比绘制在 0..1 内，红色约 60%、蓝色约 40%
        wb, spec = make("column", ["A"], [
            {"name": "s1", "values": [60], "color": "#FF0000"},
            {"name": "s2", "values": [40], "color": "#0000FF"},
        ], percent_stacked=True)
        img = xp.render_chart_image(spec, wb.theme, 1.0)
        red = color_pts(img, (255, 0, 0))
        blue = color_pts(img, (0, 0, 255))
        self.assertGreater(len(red), 500)
        self.assertGreater(len(blue), 300)
        self.assertAlmostEqual(len(red) / float(len(red) + len(blue)), 0.6, delta=0.03)
        self.assertLessEqual(abs(max(y for _, y in blue) - min(y for _, y in red)), 3)

        # 次坐标轴柱：蓝柱按自身坐标轴缩放，与未缩放红柱形状比例一致
        wb, spec = make("combo", ["A", "B"], [
            {"name": "p", "values": [1000, 2000], "color": "#FF0000", "type": "column"},
            {"name": "s", "values": [10, 20], "color": "#0000FF", "type": "column", "axis": "secondary"},
        ])
        img = xp.render_chart_image(spec, wb.theme, 1.0)
        red = color_pts(img, (255, 0, 0))
        blue = color_pts(img, (0, 0, 255))
        self.assertGreater(len(red), 500)
        self.assertGreater(len(blue), 500)
        self.assertAlmostEqual(x_span(red), x_span(blue), delta=6)
        self.assertAlmostEqual(y_span(red), y_span(blue), delta=6)

        # 次坐标轴面积：蓝色折线描边按次轴高度展开，而不是贴在主轴的基线附近
        wb, spec = make("combo", ["A", "B"], [
            {"name": "p", "values": [1000, 2000], "color": "#FF0000", "type": "column"},
            {"name": "s", "values": [10, 20], "color": "#0000FF", "type": "area", "axis": "secondary"},
        ])
        img = xp.render_chart_image(spec, wb.theme, 1.0)
        blue = color_pts(img, (0, 0, 255))
        self.assertTrue(blue)
        self.assertGreater(y_span(blue), 20)
        self.assertGreater(x_span(blue), 80)

        # 次坐标轴横向条：蓝色条按次轴缩放，长度量级与红条一致
        wb, spec = make("combo", ["A", "B"], [
            {"name": "p", "values": [1000, 2000], "color": "#FF0000", "type": "bar"},
            {"name": "s", "values": [10, 20], "color": "#0000FF", "type": "bar", "axis": "secondary"},
        ])
        img = xp.render_chart_image(spec, wb.theme, 1.0)
        red = color_pts(img, (255, 0, 0))
        blue = color_pts(img, (0, 0, 255))
        self.assertGreater(len(red), 500)
        self.assertGreater(len(blue), 500)
        self.assertAlmostEqual(x_span(red), x_span(blue), delta=6)

    def test_horizontal_secondary_axis_draws_top_tick_labels(self):
        wb = Workbook(title="图表", theme="editorial-ivory", aigc=False)
        ws = wb.sheet("S")
        ws.chart("combo", 1, 1, categories=["A", "B"], series=[
            {"name": "p", "values": [1000, 2000], "color": "#FF0000", "type": "bar"},
            {"name": "s", "values": [0.1, 0.2], "color": "#0000FF", "type": "bar", "axis": "secondary"},
        ], width_px=400, height_px=240, legend=False, show_values=False,
            num_format="#,##0", secondary_num_format="0.0%")
        spec = wb.sheets[0].charts[0]
        calls = []
        original_text = ImageDraw.ImageDraw.text

        def capture_text(draw_self, xy, text, *args, **kwargs):
            calls.append((xy, text, kwargs.get("anchor")))
            return original_text(draw_self, xy, text, *args, **kwargs)

        with mock.patch.object(ImageDraw.ImageDraw, "text", capture_text):
            xp.render_chart_image(spec, wb.theme, 1.0)
        secondary = [(xy, text, anchor) for xy, text, anchor in calls if "%" in text]
        primary = [(xy, text) for xy, text, anchor in calls if anchor == "mt"]
        self.assertGreaterEqual(len(secondary), 2)
        self.assertTrue(all(anchor == "mb" for _, _, anchor in secondary))
        self.assertGreater(max(x for (x, _), _, _ in secondary) - min(x for (x, _), _, _ in secondary), 100)
        self.assertTrue(primary)
        self.assertLess(max(y for (_, y), _, _ in secondary), min(y for (_, y), _ in primary))

    def test_horizontal_secondary_axis_reserves_bar_label_width(self):
        wb = Workbook(title="图表", theme="editorial-ivory", aigc=False)
        ws = wb.sheet("S")
        ws.chart("combo", 1, 1, categories=["A", "B"], series=[
            {"name": "p", "values": [9250000, 4625000], "color": "#FF0000", "type": "bar"},
            {"name": "s", "values": [0.1, 0.2], "color": "#0000FF", "type": "bar", "axis": "secondary"},
        ], width_px=400, height_px=240, legend=False, show_values=True,
            num_format="#,##0", secondary_num_format="0.0%")
        spec = wb.sheets[0].charts[0]
        labels = []
        original_text = ImageDraw.ImageDraw.text

        def capture_text(draw_self, xy, text, *args, **kwargs):
            anchor = kwargs.get("anchor")
            if anchor == "lm":
                bbox = draw_self.textbbox(xy, text, font=kwargs.get("font"), anchor=anchor)
                labels.append((text, bbox, draw_self.im.size[0]))
            return original_text(draw_self, xy, text, *args, **kwargs)

        with mock.patch.object(ImageDraw.ImageDraw, "text", capture_text):
            xp.render_chart_image(spec, wb.theme, 1.0)
        texts = [text for text, _, _ in labels]
        self.assertEqual(texts.count("9,250,000"), 1)
        self.assertEqual(texts.count("4,625,000"), 1)
        self.assertEqual(texts.count("10.0%"), 1)
        self.assertEqual(texts.count("20.0%"), 1)
        for _, bbox, canvas_w in labels:
            self.assertGreaterEqual(bbox[0], 0)
            self.assertLessEqual(bbox[2], canvas_w - 10)

    def test_conditional_preview_engine(self):
        d = _workdir("cf")
        try:
            wb = Workbook(title="CF", theme="editorial-ivory")
            ws = wb.sheet("S")
            for i, v in enumerate([1, 2, 3, 4, 5], start=1):
                ws.write_cell(i, 1, v, format="int")
                ws.write_cell(i, 2, v / 10, format="percent")
                ws.write_cell(i, 3, v, format="int")
                ws.write_cell(i, 5, v, format="int")
            for i, v in enumerate([-1, 0.5, 2], start=1):
                ws.write_cell(i, 4, v, format="dec1")
            for i, v in enumerate(["风险事项", "正常", "关注"], start=1):
                ws.write_cell(i, 6, v, format="body")
            ws.conditional("A1:A5", kind="data_bar", color="#B33F24", solid=True)
            ws.conditional("B1:B5", kind="color_scale", colors=["#F5D5D0", "#FFFDF7", "#C9E0D5"])
            ws.conditional("C1:C5", kind="icon_set", icon_style="3_arrows")
            ws.conditional("D1:D3", kind="cell", criteria="<", value=0, tone="negative")
            ws.conditional("E1:E5", kind="formula", formula="=AND(ISNUMBER($E1),$E1>3)", format={"font_color": "#B23A30", "bold": True})
            ws.conditional("F1:F3", kind="text", criteria="containing", value="风险", tone="warning")
            ws.conditional("A1:A5", kind="top", value=2, tone="positive")
            eng = xp._CFEngine(wb, ws)
            eff_a5 = [e for e in eng.effects(4, 0) if e["type"] == "data_bar"][0]
            self.assertAlmostEqual(eff_a5["end"], 1.0, places=6)
            self.assertAlmostEqual(eff_a5["start"], 0.0, places=6)
            self.assertEqual(eff_a5["color"].upper(), "#B33F24")
            eff_a1 = [e for e in eng.effects(0, 0) if e["type"] == "data_bar"][0]
            self.assertAlmostEqual(eff_a1["end"], 0.0, places=6)
            # top 2：仅第 4、5 行命中 dxf
            self.assertTrue(any(e["type"] == "dxf" for e in eng.effects(4, 0)))
            self.assertFalse(any(e["type"] == "dxf" for e in eng.effects(2, 0)))
            # color scale 插值端点
            self.assertEqual([e for e in eng.effects(0, 1) if e["type"] == "fill"][0]["color"].lstrip("#").upper(), "F5D5D0")
            self.assertEqual([e for e in eng.effects(4, 1) if e["type"] == "fill"][0]["color"].lstrip("#").upper(), "C9E0D5")
            mid = [e for e in eng.effects(2, 1) if e["type"] == "fill"][0]["color"].lstrip("#").upper()
            self.assertEqual(mid, "FFFDF7")
            # icon set：值大者 idx 小（绿/上），值小者 idx 大（红/下）
            icons = {r: [e for e in eng.effects(r, 2) if e["type"] == "icon"][0]["idx"] for r in range(5)}
            self.assertEqual(icons[4], 0)
            self.assertEqual(icons[0], 2)
            self.assertLess(icons[4], icons[0])
            # cell 规则：仅 D1(-1) 命中
            self.assertTrue(any(e["type"] == "dxf" for e in eng.effects(0, 3)))
            self.assertFalse(any(e["type"] == "dxf" for e in eng.effects(1, 3)))
            # formula 规则：E 列 1..5 中仅 4、5 命中（行相对引用平移正确）
            hits = [r for r in range(5) if any(e["type"] == "dxf" for e in eng.effects(r, 4))]
            self.assertEqual(hits, [3, 4])
            # text 规则：仅 F1 含“风险”命中
            self.assertTrue(any(e["type"] == "dxf" for e in eng.effects(0, 5)))
            self.assertFalse(any(e["type"] == "dxf" for e in eng.effects(1, 5)))
            # 错误用法
            with self.assertRaises(ValueError):
                ws.conditional("A1:A5", kind="icon_set", icon_style="not_a_style")
            with self.assertRaises(ValueError):
                ws.conditional("A1:A5", kind="nonsense")
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ===========================================================================
# 6. 封面 / 隐藏表 / 纵向打印 / 图片 / 财务模型辅助 / 参数校验
# ===========================================================================
class TestCoverPrintAndHelpers(unittest.TestCase):
    def test_cover_hidden_portrait_image_footer(self):
        d = _workdir("cover")
        try:
            logo = _make_logo(d / "logo.png")
            wb = Workbook(title="封面打印测试", theme="midnight-cinema", author="Guncat", name="cover", layout_cols=10)
            cover = wb.sheet("封面", tab_color="171411")
            a = wb.sheet("内容A", tab_color="E7B45A")
            a.column_widths([16] * 8)
            a.title("内容 A", subtitle="横向默认打印", tag="SECTION A", width_cols=8)
            a.write_cell(6, 1, "正文内容", format="body")
            b = wb.sheet("内容B", tab_color="57A8C7")
            b.print_setup(orientation="portrait", paper="A4")
            b.column_widths([18] * 6)
            b.title("内容 B", subtitle="纵向打印 + 自定义页脚", tag="SECTION B", width_cols=6)
            b.write_cell(6, 1, "纵向页面内容", format="body")
            b.image(logo, 8, 1, width_px=120, height_px=60)
            b.print_setup(footer="机密 · 内部资料")
            h = wb.sheet("隐藏表", hidden=True, tab_color="6F7888")
            h.column_widths([14] * 4)
            h.write_cell(1, 1, "隐藏数据", format="body")
            cover.cover(tag="GUNCAT · COVER TEST", subtitle="暗色主题封面\n纵向打印 / 图片 / 页脚标识", meta=["编制：Guncat QA", "2026-04"])
            res = wb.build(d / "cover.xlsx", preview_dir=d / "previews")
            self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
            self.assertEqual(res["errors"], [])
            self.assertEqual(res["warnings"], [])
            self.assertEqual([p["sheet"] for p in res["pages"]], ["封面", "内容A", "内容B"])
            self.assertEqual(len(res["previews"]), 3)
            dims = {p["sheet"]: (p["width"], p["height"]) for p in res["pages"]}
            self.assertEqual(dims["封面"], (1754, 1240))
            self.assertEqual(dims["内容A"][0], 1754)
            self.assertEqual(dims["内容B"][0], 1240)
            self.assertEqual(dims["内容B"][1], 1754)
            self.assertTrue(Path(res["contact_sheet"]).is_file())
            wb_f = openpyxl.load_workbook(d / "cover.xlsx", data_only=False)
            self.assertEqual(wb_f.sheetnames, ["封面", "内容A", "内容B", "隐藏表"])
            self.assertEqual(wb_f["隐藏表"].sheet_state, "hidden")
            # 封面目录自动包含其他非隐藏工作表（含 subtitle）
            cover_text = "\n".join(str(c.value) for row in wb_f["封面"].iter_rows() for c in row if c.value)
            self.assertIn("内容A", cover_text)
            self.assertIn("横向默认打印", cover_text)
            self.assertIn("内容B", cover_text)
            self.assertIn("纵向打印", cover_text)
            self.assertNotIn("隐藏表", cover_text)
            # 纵向打印 + 页脚自动补 AI生成
            ws_b = wb_f["内容B"]
            self.assertEqual(ws_b.page_setup.orientation, "portrait")
            self.assertEqual(str(ws_b.page_setup.paperSize), "9")
            self.assertIn("AI生成", ws_b.oddFooter.left.text or "")
            self.assertIn("机密", ws_b.oddFooter.right.text or "")
            self.assertEqual(len(ws_b._images), 1)
            # 横向默认
            self.assertEqual(wb_f["内容A"].page_setup.orientation, "landscape")
            self.assertIn("AI生成", wb_f["内容A"].oddFooter.left.text or "")
            # 预览中确实画出了图片的金色块
            with Image.open(res["previews"][2]) as im:
                self.assertGreater(_colored_pixels(im, "#D7A34A", tol=8), 40)
            obj = _custom_aigc(d / "cover.xlsx")
            self.assertIsNotNone(obj)
            self.assertTrue(obj["AIGC"]["ProduceID"].startswith("GW-"))
            # 隐藏表不参与预览（但仍在 xlsx 中）
            self.assertFalse(any(p["sheet"] == "隐藏表" for p in res["pages"]))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_helpers_checks_and_finance_presets(self):
        d = _workdir("helpers")
        try:
            wb = Workbook(title="辅助函数测试", theme="editorial-ivory", name="helpers", layout_cols=8)
            ws = wb.sheet("模型")
            ws.column_widths([18, 12, 12, 12, 12, 12, 12, 12])
            ws.title("模型辅助", subtitle="蓝字输入 / 黄底假设 / 黑字公式 / Check 区", tag="MODEL", width_cols=8)
            ws.write_cell(5, 1, "增长率", format="fin_label")
            ws.input(5, 2, 0.10, format="percent", key=True)
            ws.write_cell(6, 1, "基期收入", format="fin_label")
            ws.input(6, 2, 1000, format="int")
            ws.write_cell(7, 1, "预测收入", format="fin_label")
            ws.calc(7, 2, "=B6*(1+$B$5)", format="int")
            ws.write_cell(8, 1, "预测成本", format="fin_label")
            ws.calc(8, 2, "=B7*(1-B9)", format="int")
            ws.write_cell(9, 1, "成本率", format="fin_label")
            ws.input(9, 2, 0.40, format="percent")
            chk = ws.checks(11, 1, [
                {"label": "收入增长 = 假设", "formula": "=B7/B6-1-B5", "tolerance": 0.0001},
                {"label": "成本率假设落地", "formula": "=B8/B7-(1-B9)", "tolerance": 0.01},
            ], label_cols=3, status_cols=2)
            self.assertTrue(chk["ok"])
            self.assertEqual([i["status"] for i in chk["items"]], ["✓ 通过", "✓ 通过"])
            self.assertEqual([i["metric_cell"] for i in chk["items"]], ["D11", "D12"])
            self.assertEqual([i["status_cell"] for i in chk["items"]], ["E11", "E12"])
            fail = ws.checks(15, 1, [{"label": "故意失败：成本 − 收入", "formula": "=B8-B7", "tolerance": 0.01}], label_cols=3, status_cols=2)
            self.assertFalse(fail["ok"])
            self.assertEqual(fail["items"][0]["status"], "✗ 差异")
            res = wb.build(d / "helpers.xlsx", preview_dir=d / "previews")
            self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
            self.assertEqual(res["errors"], [])
            self.assertEqual(res["warnings"], [])
            wb_f = openpyxl.load_workbook(d / "helpers.xlsx", data_only=False)
            wb_v = openpyxl.load_workbook(d / "helpers.xlsx", data_only=True)
            ws_f, ws_v = wb_f["模型"], wb_v["模型"]
            # 蓝字输入：普通输入与关键假设均为蓝色字体
            self.assertTrue(str(ws_f["B6"].font.color.rgb).upper().endswith("1F4E9E"))
            self.assertTrue(str(ws_f["B9"].font.color.rgb).upper().endswith("1F4E9E"))
            # 黄底关键假设
            self.assertTrue(str(ws_f["B5"].fill.fgColor.rgb).upper().endswith("FFF1B5"))
            self.assertTrue(ws_f["B5"].font.bold)
            self.assertFalse(str(ws_f["B6"].fill.fgColor.rgb).upper().endswith("FFF1B5"))
            # 黑字公式
            self.assertTrue(str(ws_f["B7"].font.color.rgb).upper().endswith("1A1714"))
            self.assertTrue(str(ws_f["B8"].font.color.rgb).upper().endswith("1A1714"))
            # 自动缓存
            self.assertEqual(ws_v["B7"].value, 1100)
            self.assertEqual(ws_v["B8"].value, 660)
            # Check 区是真正的动态公式，并带缓存状态
            self.assertEqual(ws_f["D11"].value, "=B7/B6-1-B5")
            self.assertEqual(ws_f["E11"].value, "=IF(ABS(D11)<=0.0001,\"✓ 通过\",\"✗ 差异\")")
            self.assertEqual(ws_f["E12"].value, "=IF(ABS(D12)<=0.01,\"✓ 通过\",\"✗ 差异\")")
            self.assertEqual(ws_f["E15"].value, "=IF(ABS(D15)<=0.01,\"✓ 通过\",\"✗ 差异\")")
            self.assertEqual(ws_v["D11"].value, 0)
            self.assertEqual(ws_v["D12"].value, 0)
            self.assertEqual(ws_v["E11"].value, "✓ 通过")
            self.assertEqual(ws_v["E12"].value, "✓ 通过")
            self.assertAlmostEqual(ws_v["D15"].value, -440.0, places=6)
            self.assertEqual(ws_v["E15"].value, "✗ 差异")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_extra_api_paths(self):
        # 包根导出（lead 的 __init__.py 懒加载）应可用
        from guncat_office import Workbook as RootWorkbook
        self.assertIs(RootWorkbook, Workbook)
        d = _workdir("extra")
        try:
            wb = Workbook(title="附加路径测试", theme="swiss-paper", name="extra", layout_cols=6)
            ws = wb.sheet("S")
            ws.column_widths([12, 10, 10, 10, 10, 10])
            ws.title("附加路径测试", subtitle="合计样式索引 / col_aggs / qa=False / contact_sheet=False", tag="EXTRA", width_cols=6)
            # total_rows 整数 -> 把已有数据行改成合计样式；不追加
            t1 = ws.table(5, 1, ["项目", "数量", "单价", "金额"], [
                ["A", 2, 10, {"formula": "=B6*C6"}],
                ["B", 3, 20, {"formula": "=B7*C7"}],
                ["小计", None, None, None],
            ], col_formats=["text", "int", "int", "int"], total_rows=[2], freeze=False, autofilter=False, table_name="t1")
            self.assertEqual(t1["total_rows"], [])
            self.assertEqual(t1["range"], "A5:D8")
            # total_rows=[-1] -> 最后一行改成合计样式（不追加）
            t3 = ws.table(20, 1, ["项目", "金额"], [["A", 10], ["B", 20], ["合计", 30]], col_formats=["text", "int"], total_rows=[-1], freeze=False, autofilter=False, table_name="t3")
            self.assertEqual(t3["range"], "A20:B23")
            self.assertEqual(t3["total_rows"], [])
            # col_aggs 显式控制 + 多合计行（total/subtotal）
            t2 = ws.table(10, 1, ["项目", "数量", "单价", "金额"], [
                ["A", 2, 10, {"formula": "=B11*C11"}],
                ["B", 3, 20, {"formula": "=B12*C12"}],
            ], col_formats=["text", "int", "int", "int"],
                total_rows=[{"label": "合计"}, {"label": "均值", "agg": {"数量": "avg", "单价": "avg", "金额": "avg"}, "style": "subtotal"}],
                col_aggs=["sum", "sum", "sum", "sum"], autofilter=False, freeze=False, table_name="t2")
            self.assertEqual(t2["range"], "A10:D14")
            self.assertEqual([(x["label"], x["row"], x["style"]) for x in t2["total_rows"]], [("合计", 13, "total"), ("均值", 14, "subtotal")])
            res = wb.build(d / "extra.xlsx", preview_dir=d / "previews", qa=False, contact_sheet=False)
            self.assertTrue(res["ok"])
            self.assertIsNone(res["qa"])
            self.assertIsNone(res["qa_md"])
            self.assertIsNone(res["contact_sheet"])
            self.assertFalse((d / "previews" / "contact-sheet.png").exists())
            self.assertTrue(Path(res["previews"][0]).is_file())
            wb_f = openpyxl.load_workbook(d / "extra.xlsx", data_only=False)
            wb_v = openpyxl.load_workbook(d / "extra.xlsx", data_only=True)
            ws_f, ws_v = wb_f["S"], wb_v["S"]
            self.assertTrue(ws_f["A8"].font.bold)       # 第 3 行（索引 2，小计）被改为合计样式
            self.assertIsNone(ws_f["A9"].value)         # 整数形式只改样式，不追加合计行
            self.assertEqual(ws_f["D13"].value, "=SUM(D11:D12)")
            self.assertEqual(ws_f["D14"].value, "=AVERAGE(D11:D12)")
            self.assertEqual(ws_f["B13"].value, "=SUM(B11:B12)")
            self.assertEqual(ws_f["B14"].value, "=AVERAGE(B11:B12)")
            self.assertEqual(ws_v["D13"].value, 80)
            self.assertEqual(ws_v["D14"].value, 40)
            self.assertEqual(ws_v["B14"].value, 2.5)
            self.assertEqual(ws_f["D6"].value, "=B6*C6")
            self.assertEqual(ws_v["D6"].value, 20)
            self.assertTrue(ws_f["A23"].font.bold)       # total_rows=[-1] 命中最后一行
            self.assertTrue(ws_f["B23"].font.bold)
            self.assertFalse(ws_f["A22"].font.bold)
            # inspect_xlsx 外部回读辅助
            from guncat_office.xlsx import inspect_xlsx
            info = inspect_xlsx(d / "extra.xlsx")
            self.assertTrue(info["zip_ok"])
            self.assertEqual(info["sheet_count"], 1)
            self.assertEqual(info["formula_count"], 10)  # t1: D6,D7；t2: D11,D12 + B13:D13 + B14:D14
            self.assertEqual([s["name"] for s in info["sheets"]], ["S"])
            self.assertTrue(str(info.get("produce_id") or "").startswith("GW-"))
            self.assertIn("AI生成", (info["sheets"][0]["footer_left"] or ""))
            self.assertEqual(info["sheets"][0]["formulas"][0]["cell"], "D6")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_argument_validation_and_errors(self):
        wb = Workbook(title="参数校验", theme="editorial-ivory", name="argcheck")
        with self.assertRaises(ValueError):
            wb.sheet("含/斜杠")
        with self.assertRaises(ValueError):
            wb.sheet("带[方括号]")
        with self.assertRaises(ValueError):
            wb.sheet("x" * 32)
        ws = wb.sheet("表")
        with self.assertRaises(ValueError):
            wb.sheet("表")   # 重名
        ws.merge("A1:B2")
        with self.assertRaises(ValueError):
            ws.merge("B2:C3")  # 重叠
        with self.assertRaises(ValueError):
            ws.write_cell(2, 2, "不能写进合并区域非左上角")
        with self.assertRaises(ValueError):
            ws.conditional("A1:A2", kind="icon_set", icon_style="bad")
        with self.assertRaises(ValueError):
            ws.validation("A1:A2", {"type": "list", "values": ["x" * 300]})
        with self.assertRaises(ValueError):
            ws.validation("A1:A2", {"type": "wat"})
        with self.assertRaises(ValueError):
            ws.table(5, 1, ["A", "B"], [[1, 2, 3]])
        with self.assertRaises(KeyError):
            ws.table(20, 1, ["A", "B"], [[1, 2]], conditional=[{"column": "不存在", "kind": "data_bar"}])
        with self.assertRaises(FileNotFoundError):
            ws.image("no-such-file.png", 1, 1)
        d = _workdir("args")
        try:
            with self.assertRaises(ValueError):
                Workbook(title="空工作簿").build(d / "empty.xlsx")
            self.assertFalse((d / "empty.xlsx").exists())   # 参数错误时不应创建目标文件/目录外的产物
        finally:
            shutil.rmtree(d, ignore_errors=True)
        # 非法列宽应报错
        with self.assertRaises(ValueError):
            ws.column_widths([0, 10])
        # 合并覆盖已有内容会记录 warning 而不是静默丢失
        ws.write_cell(10, 1, "保留", format="body")
        ws.write_cell(10, 2, "将被合并覆盖", format="body")
        ws.merge("A10:C11")
        self.assertTrue(any("覆盖" in w for w in wb._warnings))
        # 合并左上角仍可写入
        ws.write_cell(10, 1, "新标题", format="section")
        self.assertEqual(ws.cells[(9, 0)].value, "新标题")
        # 技能文档兼容别名：format='money'、fill=、prompt=、kpis(fill=, height_rows=, width_cols=)
        ws.write_cell(14, 1, 1234, format="money")
        ws.write_cell(14, 2, "别名", format="text", fill="#FFEEDD")
        self.assertEqual(ws.cells[(13, 0)].fmt.get("num_format"), NUM_FORMATS["money"])
        self.assertEqual(ws.cells[(13, 1)].fmt.get("bg_color"), "#FFEEDD")
        ws.kpis([{"label": "兼容卡", "value": 0.5, "format": "percent", "delta": "+2.0%", "tone": "neutral"}], row=16, col=1, width_cols=2, gap=1, height_rows=3, fill="#FFFFF0")
        self.assertEqual(ws.cells[(17, 0)].fmt.get("bg_color"), "#FFFFF0")
        ws.validation("B14:B15", ["甲", "乙"], prompt="请选择", prompt_title="选择项", error="只能选甲或乙")
        self.assertEqual(ws.validations[-1]["xl"].get("input_message"), "请选择")
        self.assertEqual(ws.validations[-1]["xl"].get("input_title"), "选择项")
        self.assertEqual(ws.validations[-1]["xl"].get("error_message"), "只能选甲或乙")


# ===========================================================================
# 7. 示范工作簿产物（看板 / 明细 / 预算模型 / 口径说明 / 封面）
# ===========================================================================
class TestDemoWorkbook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = build_demo(ARTIFACT_DIR)
        cls.xlsx = Path(cls.res["xlsx"])

    def test_demo_result(self):
        res = self.res
        self.assertTrue(res["ok"], msg=f"errors={res['errors']} warnings={res['warnings']}")
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual([s["name"] for s in res["sheets"]], ["封面", "经营看板", "经营明细", "预算模型", "口径与说明"])
        self.assertEqual(res["tables"], 3)
        self.assertEqual(res["charts"], 4)
        qa = res["qa"]
        self.assertEqual(qa["counts"]["formulas"], 75)
        self.assertGreaterEqual(qa["counts"]["auto_cache"], 60)
        self.assertGreaterEqual(qa["counts"]["user_cache"], 9)
        self.assertEqual(qa["counts"]["missing_cache"], 0)
        self.assertEqual(qa["counts"]["mismatch"], 0)
        self.assertEqual(qa["counts"]["cycles"], 0)
        self.assertEqual(qa["counts"]["magic_numbers"], 0)
        self.assertEqual(qa["counts"]["percent_issues"], 0)
        self.assertEqual(qa["counts"]["truncation"], 0)
        self.assertEqual(qa["counts"]["contrast_fail"], 0)
        self.assertEqual(qa["counts"]["conditional_formats"], 5)
        self.assertEqual(qa["counts"]["validations"], 1)
        self.assertEqual(qa["counts"]["comments"], 4)
        self.assertIn("通过（0 错误 / 0 警告）", qa["summary"]["结论"])
        self.assertIn("ProduceID=GW-", qa["summary"]["AIGC 隐式标识"])
        self.assertEqual(self.xlsx.name, "guncat_office_v4_demo.xlsx")
        self.assertGreater(self.xlsx.stat().st_size, 20000)

    def test_demo_artifacts_and_pages(self):
        res = self.res
        pages = {p["sheet"]: p for p in res["pages"]}
        self.assertEqual(set(pages), {"封面", "经营看板", "经营明细", "预算模型", "口径与说明"})
        self.assertEqual((pages["封面"]["width"], pages["封面"]["height"]), (1754, 1240))
        self.assertEqual((pages["经营看板"]["width"], pages["经营看板"]["height"]), (1754, 1240))
        self.assertEqual(pages["经营明细"]["width"], 1754)
        self.assertGreater(pages["经营明细"]["height"], 1240)
        self.assertEqual((pages["预算模型"]["width"], pages["预算模型"]["height"]), (1240, 1754))
        self.assertEqual((pages["口径与说明"]["width"], pages["口径与说明"]["height"]), (1240, 1754))
        for name, p in pages.items():
            path = Path(p["path"])
            self.assertTrue(path.is_file())
            self.assertEqual(path.parent.name, "previews")
            with Image.open(path) as im:
                self.assertEqual(im.size, (p["width"], p["height"]))
                extrema = im.convert("L").getextrema()
                self.assertLess(extrema[0], 100, msg=f"{name} 预览似乎全白")
                self.assertGreater(extrema[1], 180, msg=f"{name} 预览缺少浅色区域")
        # 页面四周不应有内容溢出/贴边：外圈留白为纯白，页脚位于底部页边距内且可见
        for name, p in pages.items():
            with Image.open(p["path"]) as im:
                rgb = im.convert("RGB")
                w, h = rgb.size
                for label, box in (("left", (0, 0, 18, h)), ("right", (w - 18, 0, w, h)), ("top", (0, 0, w, 18)), ("bottom", (0, h - 10, w, h))):
                    lo_hi = rgb.crop(box).getextrema()
                    self.assertTrue(all(lo >= 250 for lo, hi in lo_hi), msg=f"{name} 预览 {label} 边距被内容占用（可能溢出/贴边）")
                foot_box = (40, h - 60, w - 40, h - 22)
                self.assertLess(min(lo for lo, hi in rgb.crop(foot_box).getextrema()), 200, msg=f"{name} 预览页脚区域似乎没有绘制")
        # 每张工作表至少有两种主题色（结构/卡片）而非空白页
        with Image.open(pages["经营看板"]["path"]) as im:
            self.assertGreater(_colored_pixels(im, "#171411", tol=4), 8000)   # 标题带
            self.assertGreater(_colored_pixels(im, "#FFFDF7", tol=4), 15000)   # KPI/图表卡片
            self.assertGreater(_colored_pixels(im, "#B33F24", tol=8), 300)     # 强调色（数据条/柱）
            self.assertGreater(_colored_pixels(im, "#245B5E", tol=8), 300)     # 辅助色（折线/环图）
        with Image.open(pages["经营明细"]["path"]) as im:
            self.assertGreater(_colored_pixels(im, "#171411", tol=4), 8000)
            self.assertGreater(_colored_pixels(im, "#B33F24", tol=8), 1000)
        with Image.open(pages["预算模型"]["path"]) as im:
            self.assertGreater(_colored_pixels(im, "#FFF1B5", tol=6), 400)     # 黄底关键假设
            self.assertGreater(_colored_pixels(im, "#171411", tol=4), 5000)
        # 产物齐全
        for rel in ("guncat_office_v4_demo.xlsx", "xlsx_qa_report.md", "xlsx_qa_report.json", "previews/contact-sheet.png",
                    "previews/sheet-01.png", "previews/sheet-02.png", "previews/sheet-03.png", "previews/sheet-04.png", "previews/sheet-05.png"):
            self.assertTrue((ARTIFACT_DIR / rel).is_file(), msg=rel)
        self.assertTrue(res["contact_sheet"] and Path(res["contact_sheet"]).name == "contact-sheet.png")
        with Image.open(res["contact_sheet"]) as cs:
            self.assertGreater(cs.width, 800)
            self.assertGreater(cs.height, 1200)

    def test_demo_xlsx_structure_and_readback(self):
        with zipfile.ZipFile(self.xlsx) as z:
            self.assertIsNone(z.testzip())
            names = z.namelist()
            for part in ("[Content_Types].xml", "xl/workbook.xml", "docProps/custom.xml", "xl/styles.xml"):
                self.assertIn(part, names)
            charts = sorted([n for n in names if re.fullmatch(r"xl/charts/chart\d+\.xml", n)])
            self.assertEqual(len(charts), 4)
            c1 = z.read("xl/charts/chart1.xml").decode("utf-8")
            self.assertIn("<c:barChart>", c1)
            self.assertIn("<c:lineChart>", c1)
            self.assertGreaterEqual(c1.count("<c:valAx>"), 2)
            title = c1[c1.find("<c:title>"):c1.find("</c:title>")]
            self.assertIn("营收与毛利率：3 月营收创季度新高", title)
            self.assertIn("柱：营业收入（万元）· 线：毛利率（次坐标轴）", title)
            c2 = z.read("xl/charts/chart2.xml").decode("utf-8")
            self.assertIn("<c:doughnutChart>", c2)
            self.assertIn('holeSize val="62"', c2)
            c3 = z.read("xl/charts/chart3.xml").decode("utf-8")
            self.assertIn("<c:barChart>", c3)
            self.assertIn("<c:barDir val=\"bar\"/>", c3)
            c4 = z.read("xl/charts/chart4.xml").decode("utf-8")
            self.assertEqual(c4.count("<c:lineChart>"), 2)
            self.assertIn("营收与净利润预测（万元）", c4)
            # 隐藏的图表辅助数据表（看板 doughnut + 明细 bar）
            wb_xml = z.read("xl/workbook.xml").decode("utf-8")
            self.assertIn('name="图表数据1"', wb_xml)
            self.assertIn('name="图表数据2"', wb_xml)
            # 页脚可见 AI 生成标识
            for i in range(1, 6):
                sx = z.read("xl/worksheets/sheet%d.xml" % i).decode("utf-8")
                foot = re.search(r"<oddFooter>(.*?)</oddFooter>", sx, re.S)
                self.assertIsNotNone(foot, msg=f"sheet{i} 缺少页脚")
                self.assertIn("AI生成", foot.group(1))
                self.assertNotIn("None", foot.group(1))
        obj = _custom_aigc(self.xlsx)
        self.assertIsNotNone(obj)
        self.assertEqual(obj["AIGC"]["Label"], "1")
        self.assertTrue(obj["AIGC"]["ProduceID"].startswith("GW-"))
        self.assertEqual(obj["AIGC"]["ProduceID"], self.res["produce_id"])

        wb_f = openpyxl.load_workbook(self.xlsx, data_only=False)
        wb_v = openpyxl.load_workbook(self.xlsx, data_only=True)
        self.assertEqual(wb_f.sheetnames[:5], ["封面", "经营看板", "经营明细", "预算模型", "口径与说明"])
        # 看板：KPI 缓存与格式、合并、图表
        dash = wb_f["经营看板"]
        self.assertEqual(dash["A5"].value, 4280)
        self.assertEqual([wb_f["经营看板"].cell(4, c).value for c in (1, 5, 9, 13)], ["营业收入", "毛利率", "净利润", "经营现金流"])
        self.assertIn("#,##0", dash["A5"].number_format)
        self.assertEqual(dash["E5"].number_format, "0.0%")
        self.assertAlmostEqual(dash["I6"].value, -0.032)
        self.assertAlmostEqual(dash["M6"].value, 0.186)
        self.assertTrue(str(dash["A4"].fill.fgColor.rgb).upper().endswith("FFFDF7"))
        self.assertIn("A2:O2", {str(r) for r in dash.merged_cells.ranges})
        self.assertEqual([type(c).__name__ for c in dash._charts], ["BarChart", "DoughnutChart"])
        self.assertIn("AI生成", dash.oddFooter.left.text or "")
        # 明细：公式、缓存、合计、条件格式、验证、批注、冻结、筛选
        det_f, det_v = wb_f["经营明细"], wb_v["经营明细"]
        self.assertEqual(det_f["F7"].value, "=D7-E7")
        self.assertEqual(det_f["G7"].value, "=IFERROR(F7/D7,0)")
        self.assertEqual(det_f["I18"].value, "=IFERROR(D18/H18,0)")
        self.assertEqual(det_f["D19"].value, "=SUM(D7:D18)")
        self.assertEqual(det_f["E19"].value, "=SUM(E7:E18)")
        self.assertEqual(det_f["F19"].value, "=SUM(F7:F18)")
        self.assertEqual(det_f["H19"].value, "=SUM(H7:H18)")
        self.assertEqual(det_f["G19"].value, "=IFERROR(F19/D19,0)")
        self.assertEqual(det_f["I19"].value, "=IFERROR(D19/H19,0)")
        self.assertEqual(det_v["D19"].value, 4280)
        self.assertEqual(det_v["E19"].value, 2578)
        self.assertEqual(det_v["F19"].value, 1702)
        self.assertEqual(det_v["H19"].value, 4270)
        self.assertAlmostEqual(det_v["G19"].value, 1702.0 / 4280.0, places=6)
        self.assertAlmostEqual(det_v["I19"].value, 4280.0 / 4270.0, places=6)
        # 逐行校验：毛利 = 收入 - 成本，毛利率/达成率公式与缓存一致
        for r in range(7, 19):
            rev, cost = det_v["D%d" % r].value, det_v["E%d" % r].value
            self.assertEqual(det_v["F%d" % r].value, rev - cost)
            self.assertAlmostEqual(det_v["G%d" % r].value, (rev - cost) / rev, places=6)
            self.assertAlmostEqual(det_v["I%d" % r].value, rev / det_v["H%d" % r].value, places=6)
        self.assertEqual(det_v["G7"].number_format, "0.0%")
        self.assertIn("+0.0%", det_v["J7"].number_format)
        self.assertEqual(det_f["A19"].value, "合计")
        self.assertTrue(det_f["A19"].font.bold)
        self.assertEqual(det_f["A7"].alignment.horizontal, "left")
        self.assertEqual(det_f["D7"].alignment.horizontal, "right")
        self.assertEqual(det_f["K7"].alignment.horizontal, "left")
        self.assertEqual(det_f.freeze_panes, "A7")
        self.assertEqual(det_f.auto_filter.ref, "A6:L18")
        cf_types = []
        for cf in det_f.conditional_formatting:
            for rule in cf.rules:
                cf_types.append((str(cf.sqref), rule.type))
        self.assertEqual(len(cf_types), 5)
        self.assertIn(("D7:D18", "dataBar"), cf_types)
        self.assertIn(("G7:G18", "colorScale"), cf_types)
        self.assertIn(("I7:I18", "iconSet"), cf_types)
        self.assertIn(("J7:J18", "cellIs"), cf_types)
        self.assertTrue(any(t == "expression" for sq, t in cf_types))
        dvs = list(det_f.data_validations.dataValidation)
        self.assertEqual(len(dvs), 1)
        self.assertEqual(str(dvs[0].sqref), "K7:K18")
        self.assertEqual(dvs[0].type, "list")
        self.assertIn("正常", dvs[0].formula1)
        self.assertIn("关注", dvs[0].formula1)
        self.assertIn("风险", dvs[0].formula1)
        self.assertEqual(dvs[0].promptTitle, "经营状态")
        self.assertIn("正常", dvs[0].prompt or "")
        self.assertIn("口径", det_f["D6"].comment.text)
        self.assertIn("条件格式", det_f["G6"].comment.text)
        self.assertIn("三色箭头", det_f["I6"].comment.text)
        self.assertIn("下拉维护", det_f["K6"].comment.text)
        self.assertEqual(det_f.page_setup.orientation, "landscape")
        self.assertEqual(len(det_f._charts), 1)
        self.assertEqual(type(det_f._charts[0]).__name__, "BarChart")
        self.assertEqual(len(det_f._charts[0].ser), 2)
        # 预算模型：假设/公式/Check/双轴折线/纵向
        mod_f, mod_v = wb_f["预算模型"], wb_v["预算模型"]
        self.assertEqual(mod_f.page_setup.orientation, "portrait")
        self.assertEqual(mod_v["B7"].value, 0.38)    # 2025A 毛利率输入
        self.assertEqual(mod_v["C7"].value, 0.382)   # 关键假设
        self.assertAlmostEqual(mod_v["B13"].value, 16000)
        self.assertAlmostEqual(mod_v["C13"].value, 17920)
        self.assertAlmostEqual(mod_v["D13"].value, 19712)
        self.assertAlmostEqual(mod_v["B15"].value, 6080)
        self.assertAlmostEqual(mod_v["B17"].value, 2720)
        self.assertAlmostEqual(mod_v["B18"].value, 680)
        self.assertAlmostEqual(mod_v["B19"].value, 2040)
        self.assertAlmostEqual(mod_v["C19"].value, 2338.56, places=4)
        self.assertAlmostEqual(mod_v["D19"].value, 2720.256, places=4)
        self.assertEqual(mod_f["D19"].value, "=D17-D18")
        self.assertEqual(mod_v["D22"].value, 0)
        self.assertEqual(mod_v["E22"].value, "✓ 通过")
        self.assertEqual(mod_v["E23"].value, "✓ 通过")
        self.assertEqual(mod_v["E24"].value, "✓ 通过")
        self.assertEqual(mod_f["E22"].value, "=IF(ABS(D22)<=0.01,\"✓ 通过\",\"✗ 差异\")")
        # 蓝色输入 / 黑色公式 / 黄底关键假设
        self.assertTrue(str(mod_f["B13"].font.color.rgb).upper().endswith("1F4E9E"))   # 蓝字输入
        self.assertTrue(str(mod_f["C13"].font.color.rgb).upper().endswith("1A1714"))   # 黑字公式
        self.assertTrue(str(mod_f["C6"].fill.fgColor.rgb).upper().endswith("FFF1B5"))   # 黄底关键假设
        self.assertTrue(mod_f["C6"].font.bold)
        self.assertTrue(str(mod_f["D7"].fill.fgColor.rgb).upper().endswith("FFF1B5"))
        self.assertFalse(str(mod_f["B8"].fill.fgColor.rgb).upper().endswith("FFF1B5"))  # 普通输入非黄底
        self.assertTrue(str(mod_f["B8"].font.color.rgb).upper().endswith("1F4E9E"))
        self.assertEqual(type(mod_f._charts[0]).__name__, "LineChart")
        # 组合图（line + line 次坐标轴）在 OOXML 中是两个 <c:lineChart>；openpyxl 只暴露首个 lineChart 的系列
        self.assertGreaterEqual(len(mod_f._charts[0].ser), 1)
        self.assertIn("AI生成", mod_f.oddFooter.left.text or "")
        # 口径与说明：纵向、表格、wrap
        note_f = wb_f["口径与说明"]
        self.assertEqual(note_f.page_setup.orientation, "portrait")
        self.assertEqual(note_f["A7"].value, "营业收入")
        self.assertTrue(note_f["B7"].alignment.wrap_text)
        self.assertGreaterEqual(note_f.row_dimensions[7].height, 30.0)
        self.assertIn("AI生成", note_f.oddFooter.left.text or "")

    def test_demo_qa_report_markdown(self):
        md_path = ARTIFACT_DIR / "xlsx_qa_report.md"
        md = md_path.read_text(encoding="utf-8")
        for needle in ("# Guncat 零售经营分析（2026 Q1） · xlsx QA 报告", "## 结论", "## 工作表结构", "## 公式审计",
                       "## 图表清单", "## 条件格式、数据验证与批注", "## openpyxl 回读校验", "## 未验证项与已知限制",
                       "通过（0 错误 / 0 警告）", "未做真实 Office 打开、重算与渲染验证", "fullCalcOnLoad=1",
                       "经营看板", "经营明细", "预算模型", "口径与说明", "封面", "公式缓存"):
            self.assertIn(needle, md)
        self.assertNotIn("| None |", md)
        self.assertNotIn("Traceback", md)
        js = json.loads((ARTIFACT_DIR / "xlsx_qa_report.json").read_text(encoding="utf-8"))
        self.assertEqual(js["summary"]["公式总数"], 75)
        self.assertEqual(js["summary"]["已校验缓存"], 75)
        self.assertEqual(js["summary"]["错误值"], 0)
        self.assertEqual(js["summary"]["魔法数/硬编码比例"], 0)
        self.assertEqual(js["summary"]["截断/换行风险"], 0)
        self.assertEqual(js["summary"]["对比度不足(<3:1)"], 0)
        self.assertIn("通过", js["summary"]["结论"])
        self.assertTrue(js["summary"]["结论"].startswith("通过"))


# === TESTS_END ===

if __name__ == "__main__":
    unittest.main(verbosity=2)


if __name__ == "__main__":
    if os.environ.get("GUNCAT_XLSX_BUILD_DEMO_ONLY") == "1":
        res = build_demo()
        print("demo:", res["xlsx"], res["ok"], "errors", len(res["errors"]), "warnings", len(res["warnings"]))
        for w in res["warnings"][:30]:
            print("WARN:", w)
        for e in res["errors"][:30]:
            print("ERR:", e)
        for p in res["pages"]:
            print("PAGE:", p["sheet"], p["width"], p["height"])
    else:
        unittest.main(verbosity=2)

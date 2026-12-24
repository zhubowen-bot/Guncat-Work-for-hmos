#!/usr/bin/env python3
"""Guncat Skills v2 回归测试：financial-analysis 与 experiment-data-analysis 核心计算。

运行：
  python3 -B -m unittest discover -s test/skills-harness -p 'finance_stats_test.py' -v

覆盖：
  * 实验分析 exp_analysis.py：分布尾概率/临界值（内置实现 vs 已知值）、Holm、t/Welch、单因素与
    2x2 Type III ANOVA（与经典平衡公式对照）、决策树（交互→简单效应 / 无交互→主效应）、
    3 水平简单效应、操纵检验（单因素/分类型/方向）、信度 α、RM/mixed/ICC 与独立公式对照、
    Bootstrap 中介（点估计 = a*b、CI 判定、可复现）、样例端到端（JSON+MD+PNG）。
  * 财务分析 financial-analysis：年报抽取（Markdown/正文兜底/XLSX/单位换算）、比率/杜邦/勾稽/信号、
    DCF/WACC/终值/敏感性/反向/情景（与独立公式对照）、图表、报告渲染与 HTML 转义、样例端到端。

不依赖网络、设备或凭据；外部库缺失时自动跳过相关用例（numpy 必需，matplotlib/openpyxl 可选）。
"""
from __future__ import annotations

import copy
import csv
import importlib
import importlib.util
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
FIN = SKILLS / "financial-analysis"
EXP = SKILLS / "experiment-data-analysis"

sys.path.insert(0, str(FIN / "scripts"))
sys.path.insert(0, str(EXP / "scripts"))

import numpy as np  # noqa: E402

import extract_financials as fa_extract  # noqa: E402
import calculate_ratios as fa_ratios  # noqa: E402
import dcf_model as fa_dcf  # noqa: E402
import render_report as fa_render  # noqa: E402
import exp_analysis as exp  # noqa: E402

try:
    import generate_charts as fa_charts
except SystemExit:
    fa_charts = None


def _tmpdir(testcase):
    d = tempfile.TemporaryDirectory()
    testcase.addCleanup(d.cleanup)
    return Path(d.name)


def _write_csv(path, fieldnames, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


# ═══════════════════════════════════════════════════════════════════════════
# 一、实验分析：分布函数、基础统计
# ═══════════════════════════════════════════════════════════════════════════
class DistributionAndHelpersTest(unittest.TestCase):
    def test_builtin_t_f_chi2_against_known_values(self):
        # 已知值：t(10) 双尾 p=0.073388 (t=2.0)；t_{.975,10}=2.228138852；F_{.95,1,10}=4.9646027；χ²_{.95,1}=3.8414588；χ²_{.95,2}=5.9914645
        p_t = exp._betai(5.0, 0.5, 10.0 / (10.0 + 4.0))
        self.assertAlmostEqual(p_t, 0.073388, delta=1e-5)
        x_f = 10.0 / (10.0 + 4.9646027)
        self.assertAlmostEqual(exp._betai(5.0, 0.5, x_f), 0.05, delta=1e-5)
        self.assertAlmostEqual(exp._gammaincc(0.5, 3.8414588 / 2.0), 0.05, delta=1e-5)
        self.assertAlmostEqual(exp._gammaincc(1.0, 5.9914645 / 2.0), 0.05, delta=1e-5)
        # 公开 API（scipy 可用时走 scipy，否则走内置）应与上述一致
        self.assertAlmostEqual(exp.t_sf_two(-2.0, 10), 0.073388, delta=1e-5)
        self.assertAlmostEqual(exp.f_sf(4.9646027, 1, 10), 0.05, delta=1e-5)
        self.assertAlmostEqual(exp.chi2_sf(3.8414588, 1), 0.05, delta=1e-5)
        self.assertAlmostEqual(exp.t_crit(10), 2.228138852, delta=1e-4)
        self.assertAlmostEqual(exp.t_crit(20), 2.085963, delta=1e-4)
        self.assertAlmostEqual(exp.f_sf(0.0, 2, 5), 1.0, places=12)
        self.assertEqual(exp.t_sf_two(0.0, 10), 1.0)
        self.assertIsNone(exp.t_sf_two(2.0, 0))

    def test_scipy_and_builtin_agree_when_scipy_available(self):
        if not exp.HAS_SCIPY:
            self.skipTest("scipy 未安装；本机走内置精确实现（已由已知值用例校验）")
        for t, df in ((2.0, 10), (-1.5, 37.5), (0.3, 4)):
            # 正则化不完全 Beta 已给出双尾 p = P(|T| >= |t|)，不再乘 2（scipy 分支同样取 2*sf）
            builtin = exp._betai(df / 2.0, 0.5, df / (df + t * t))
            self.assertAlmostEqual(exp.t_sf_two(t, df), builtin, places=10)
        for F, d1, d2 in ((4.9646027, 1, 10), (3.1, 2, 20)):
            builtin = exp._betai(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * F))
            self.assertAlmostEqual(exp.f_sf(F, d1, d2), builtin, places=10)
        for x, df in ((3.8414588, 1), (12.3, 4)):
            self.assertAlmostEqual(exp.chi2_sf(x, df), exp._gammaincc(df / 2.0, x / 2.0), places=10)

    def test_holm_adjust_monotone_and_stepdown(self):
        self.assertEqual(exp.holm_adjust([]), [])
        adj = exp.holm_adjust([0.01, 0.04, 0.03, None])
        self.assertAlmostEqual(adj[0], 0.03, places=12)
        self.assertAlmostEqual(adj[1], 0.06, places=12)
        self.assertAlmostEqual(adj[2], 0.06, places=12)
        self.assertIsNone(adj[3])
        adj2 = exp.holm_adjust([0.5, 0.02, 0.04])
        self.assertAlmostEqual(adj2[0], 0.5, places=12)  # 0.5*1 -> running max 0.5? order: .02->.06, .04->.08, .5->.5? 检查单调性
        # 单调性：按 p 升序的校正 p 不下降
        order = sorted([i for i in range(3)], key=lambda i: [0.5, 0.02, 0.04][i])
        vals = [adj2[i] for i in order]
        self.assertEqual(vals, sorted(vals))

    def test_ttest_student_and_welch(self):
        a = [1.0, 2.0, 3.0, 4.0, 5.0]
        b = [6.0, 7.0, 8.0, 9.0, 10.0]
        r = exp.ttest_ind(a, b, welch=False)
        self.assertEqual(r["method"], "student")
        self.assertAlmostEqual(r["t"], -5.0, places=10)
        self.assertAlmostEqual(r["df"], 8.0, places=10)
        self.assertAlmostEqual(r["p"], 0.001053, delta=1e-5)
        self.assertAlmostEqual(r["cohen_d"], -5.0 / math.sqrt(2.5), places=10)
        self.assertEqual(r["n1"], 5)
        self.assertAlmostEqual(r["mean_diff"], -5.0, places=12)
        # 方差相等时自动选择 Student
        r_auto = exp.ttest_ind(a, b)
        self.assertFalse(r_auto["welch"])
        # 方差不齐时自动选择 Welch，df 介于 min(n)-1 与 n1+n2-2 之间
        a2 = [1.0, 2.0, 3.0, 4.0, 5.0, 1.0, 2.0, 3.0, 4.0, 5.0]
        c2 = [1.0, 2.0, 3.0, 4.0, 5.0, 100.0, 100.0, 100.0, 100.0, 100.0]
        r_w = exp.ttest_ind(a2, c2)
        self.assertTrue(r_w["welch"])
        self.assertLess(r_w["df"], 18.0)
        self.assertGreater(r_w["df"], 5.0)
        # 一个组样本不足 → 明确报错
        with self.assertRaises(exp.StatsError):
            exp.ttest_ind([1.0], [2.0, 3.0])

    def test_oneway_anova_and_pairwise(self):
        groups = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]
        a = exp.oneway_anova(groups)
        # 组均值 2, 5, 8；grand=5 → SSB = 3*((2-5)^2+0+(8-5)^2) = 54；每组组内 SS=2 → SSW=6
        self.assertAlmostEqual(a["ss_between"], 54.0, places=10)
        self.assertAlmostEqual(a["ss_within"], 6.0, places=10)
        self.assertEqual((a["df1"], a["df2"]), (2, 6))
        self.assertAlmostEqual(a["F"], 27.0, places=10)
        self.assertAlmostEqual(a["eta2"], 54.0 / 60.0, places=10)
        self.assertAlmostEqual(a["eta_p"], 54.0 / 60.0, places=10)
        self.assertAlmostEqual(a["p"], exp.f_sf(27.0, 2, 6), places=10)
        self.assertLess(a["p"], 0.01)
        ph = exp.pairwise_posthoc(groups, ["g1", "g2", "g3"], a["ms_within"], a["df2"])
        self.assertEqual(len(ph), 3)
        self.assertAlmostEqual(ph[0]["diff"], -3.0, places=10)  # g1 - g2
        # 三组差异大：每个成对比较 p_raw ≈ .010，Holm 校正（×3 / ×2）后仍显著
        self.assertTrue(all(p["significant"] for p in ph))
        for p in ph:
            self.assertGreaterEqual(p["p_adj"], p["p_raw"])
            self.assertIsNotNone(p["ci_low"])
        adj = exp.pairwise_posthoc([[1, 2, 3, 4], [10, 11, 12, 13]], ["a", "b"], 1.0, 6)
        self.assertEqual(len(adj), 1)
        self.assertTrue(adj[0]["significant"])
        self.assertAlmostEqual(adj[0]["p_adj"], adj[0]["p_raw"], places=12)

    def test_levene_bf_and_reliability_alpha(self):
        same_spread = exp.levene_bf([[1, 2, 3, 4, 5], [10, 11, 12, 13, 14]])
        self.assertIsNotNone(same_spread)
        self.assertAlmostEqual(same_spread["F"], 0.0, places=12)
        self.assertAlmostEqual(same_spread["p"], 1.0, places=12)
        diff_spread = exp.levene_bf([[1, 1.1, 0.9, 1.05, 0.95], [0, 10, -10, 20, -20]])
        self.assertLess(diff_spread["p"], 0.05)
        # α：完全相关的 3 题项 → 1.0
        rows = [{"i1": 1, "i2": 2, "i3": 3, "y": 1}, {"i1": 2, "i2": 3, "i3": 4, "y": 2}, {"i1": 3, "i2": 4, "i3": 5, "y": 3}, {"i1": 4, "i2": 5, "i3": 6, "y": 4}]
        out_rows, rel, warns = exp.build_scales(rows, {"S": ["i1", "i2", "i3"]})
        self.assertAlmostEqual(rel["S"]["alpha"], 1.0, places=10)
        self.assertEqual(rel["S"]["n_alpha"], 4)
        self.assertAlmostEqual(out_rows[0]["S"], 2.0, places=12)
        # 缺失值：量表用可用题项均值；alpha 用完整题项案例
        rows2 = copy.deepcopy(rows)
        rows2[0]["i2"] = None
        out2, rel2, warns2 = exp.build_scales(rows2, {"S": ["i1", "i2", "i3"]})
        self.assertAlmostEqual(out2[0]["S"], (1 + 3) / 2.0, places=12)
        self.assertEqual(rel2["S"]["n_alpha"], 3)
        self.assertTrue(any("3/4" in w for w in warns2))


# ═══════════════════════════════════════════════════════════════════════════
# 二、实验分析：ANOVA、决策树、简单效应、操纵检验
# ═══════════════════════════════════════════════════════════════════════════
F2_META = {
    "A": {"label": "因素A", "source_col": "A", "levels": [0, 1], "level_labels": ["A0", "A1"], "unmapped": 0},
    "B": {"label": "因素B", "source_col": "B", "levels": [0, 1], "level_labels": ["B0", "B1"], "unmapped": 0},
}


def _make_2x2(cell_means, n=6, resid=(-1.5, -1.0, -0.5, 0.5, 1.0, 1.5)):
    rows = []
    for a in (0, 1):
        for b in (0, 1):
            for r in resid[:n]:
                rows.append({"A": a, "B": b, "y": cell_means[(a, b)] + r})
    return rows


class FactorialAnovaTest(unittest.TestCase):
    def test_type3_ss_matches_classical_balanced_2x2(self):
        rows = _make_2x2({(0, 0): 10.0, (0, 1): 12.0, (1, 0): 14.0, (1, 1): 20.0})
        res = exp.run_factorial_anova(rows, F2_META, "y", "测试DV")
        eff = {e["term"]: e for e in res["anova"]["effects"]}
        # 经典平衡 2x2：n=6/格，SS_A=216, SS_B=96, SS_AB=24, SSE=28；df=(1,1,1,20)。
        self.assertAlmostEqual(eff["A"]["ss"], 216.0, places=8)
        self.assertAlmostEqual(eff["B"]["ss"], 96.0, places=8)
        self.assertAlmostEqual(eff["A×B"]["ss"], 24.0, places=8)
        self.assertAlmostEqual(res["anova"]["residual"]["ss"], 28.0, places=8)
        self.assertEqual(res["anova"]["residual"]["df"], 20)
        self.assertAlmostEqual(eff["A"]["F"], 216.0 / 1.4, places=8)
        self.assertAlmostEqual(eff["B"]["F"], 96.0 / 1.4, places=8)
        self.assertAlmostEqual(eff["A×B"]["F"], 24.0 / 1.4, places=8)
        self.assertAlmostEqual(eff["A"]["eta_p"], 216.0 / 244.0, places=8)
        self.assertAlmostEqual(eff["B"]["eta_p"], 96.0 / 124.0, places=8)
        self.assertAlmostEqual(eff["A×B"]["eta_p"], 24.0 / 52.0, places=8)
        self.assertEqual(res["n"], 24)
        self.assertEqual(len(res["cells"]), 4)
        self.assertTrue(all(c["n"] == 6 for c in res["cells"]))
        # 交互显著 → 简单效应；不解释主效应
        self.assertEqual(res["decision"]["mode"], "simple_effects")
        self.assertTrue(res["decision"]["skip_main_effects"])
        self.assertEqual(len(res["decision"]["simple_effects"]), 2)
        blocks = {(b["interaction"], b["focal"]): b["tests"] for b in res["decision"]["simple_effects"]}
        # 焦点 A 在 B=0：10 vs 14，差 -4；SE=sqrt(1.4*(1/6+1/6))，df=20，d=-4/sqrt(1.4)
        a_b0 = blocks[("A×B", "A")][0]
        self.assertEqual(a_b0["test"], "t")
        self.assertEqual(a_b0["condition"], "因素B=B0")
        self.assertAlmostEqual(a_b0["mean_diff"], -4.0, places=8)
        exp_t = -4.0 / math.sqrt(1.4 * (2.0 / 6.0))
        self.assertAlmostEqual(a_b0["t"], exp_t, places=8)
        self.assertAlmostEqual(a_b0["df"], 10.0, places=8)  # 简单效应 t 用条件内两组的合并误差：df = 6 + 6 - 2 = 10
        self.assertAlmostEqual(a_b0["cohen_d"], -4.0 / math.sqrt(1.4), places=8)
        self.assertLess(a_b0["p_adj"], 0.001)
        self.assertTrue(a_b0["significant"])
        # 焦点 A 在 B=1：12 vs 20，差 -8
        a_b1 = blocks[("A×B", "A")][1]
        self.assertAlmostEqual(a_b1["mean_diff"], -8.0, places=8)
        self.assertEqual(a_b1["condition"], "因素B=B1")
        # 焦点 B 在 A=0：10 vs 12，差 -2
        b_a0 = blocks[("A×B", "B")][0]
        self.assertAlmostEqual(b_a0["mean_diff"], -2.0, places=8)
        self.assertAlmostEqual(b_a0["t"], -2.0 / math.sqrt(1.4 * (2.0 / 6.0)), places=8)
        # Holm：两条件中较小的 p 先校正；均显著时 p_adj 不超过 2*p_raw 且 >= p_raw
        for b in res["decision"]["simple_effects"]:
            for t in b["tests"]:
                self.assertGreaterEqual(t["p_adj"], t["p_raw"] - 1e-12)
                self.assertLessEqual(t["p_adj"], min(1.0, 2.0 * t["p_raw"] + 1e-12))

    def test_no_interaction_decisions_main_effects(self):
        # cell means: A0B0=10, A0B1=14, A1B0=12, A1B1=16 → 无交互，A 主效应 +2，B 主效应 +4
        rows = _make_2x2({(0, 0): 10.0, (0, 1): 14.0, (1, 0): 12.0, (1, 1): 16.0})
        res = exp.run_factorial_anova(rows, F2_META, "y", "测试DV")
        eff = {e["term"]: e for e in res["anova"]["effects"]}
        self.assertAlmostEqual(eff["A×B"]["ss"], 0.0, places=8)
        # A 边际均值 12 vs 14（差 2）→ SS_A = 2*6*((12-13)^2+(14-13)^2) = 24
        # B 边际均值 11 vs 15（差 4）→ SS_B = 2*6*((11-13)^2+(15-13)^2) = 96
        self.assertAlmostEqual(eff["A"]["ss"], 24.0, places=8)
        self.assertAlmostEqual(eff["B"]["ss"], 96.0, places=8)
        self.assertAlmostEqual(eff["A"]["F"], 24.0 / 1.4, places=8)
        self.assertEqual(res["decision"]["mode"], "main_effects")
        self.assertEqual(len(res["decision"]["simple_effects"]), 0)
        me = {m["factor"]: m for m in res["decision"]["main_effects"]}
        self.assertTrue(me["A"]["significant"])
        self.assertTrue(me["B"]["significant"])
        self.assertIn("高于", me["A"]["direction"])
        self.assertIn("A1", me["A"]["direction"])
        self.assertEqual(len(me["A"]["posthoc"]), 0)  # 2 水平不做事后
        self.assertEqual(len(me["A"]["level_means"]), 2)

    def test_edge_cases_empty_cell_and_wrong_encoding(self):
        rows = _make_2x2({(0, 0): 10.0, (0, 1): 12.0, (1, 0): 14.0, (1, 1): 20.0})
        rows = [r for r in rows if not (r["A"] == 1 and r["B"] == 1)]
        with self.assertRaises(exp.StatsError) as ctx:
            exp.run_factorial_anova(rows, F2_META, "y", "测试DV")
        self.assertIn("空单元格", str(ctx.exception))
        # 映射后只剩一个水平 → encode_factors 报错
        with self.assertRaises(exp.ConfigError):
            exp.encode_factors([{"X": 1}, {"X": 1}, {"X": 2}], {"X": {"levels": {"1": 0, "2": 0}}})

    def test_simple_effects_three_level_focal(self):
        meta = {
            "A": {"label": "难度", "source_col": "A", "levels": [0, 1, 2], "level_labels": ["低", "中", "高"], "unmapped": 0},
            "B": {"label": "条件", "source_col": "B", "levels": [0, 1], "level_labels": ["B0", "B1"], "unmapped": 0},
        }
        rows = []
        # B=0：三组均值 1,2,3；B=1：三组均值 5,6,7；每组内残差 [-.2,0,.2] → MSW=.04
        for b, base in ((0, 1.0), (1, 5.0)):
            for a in (0, 1, 2):
                for r in (-0.2, 0.0, 0.2):
                    rows.append({"A": a, "B": b, "y": base + a + r})
        tests = exp.simple_effects(rows, "y", "A", ["B"], meta, alpha=0.05)
        self.assertEqual(len(tests), 2)
        t0, t1 = tests
        self.assertEqual(t0["test"], "F")
        self.assertEqual(t0["condition"], "条件=B0")
        self.assertAlmostEqual(t0["F"], 75.0, places=8)  # SSB=6, MSB=3; SSW=.24, MSW=.04
        self.assertEqual((t0["df1"], t0["df2"]), (2, 6))
        self.assertAlmostEqual(t0["eta_p"], 6.0 / 6.24, places=8)
        self.assertLess(t0["p_adj"], 0.001)
        self.assertEqual(len(t0["pairwise"]), 3)
        self.assertTrue(all(p["significant"] for p in t0["pairwise"]))
        self.assertAlmostEqual(t1["F"], 75.0, places=8)
        self.assertEqual([g["label"] for g in t0["groups"]], ["低", "中", "高"])

    def test_three_way_interaction_simple_effects(self):
        # 2×2×2：仅三阶交互显著时，只在三阶交互上做简单效应；不解释主效应/二阶交互
        rng = np.random.default_rng(3)
        rows = []
        for a in (0, 1):
            for b in (0, 1):
                for c in (0, 1):
                    for _ in range(12):
                        y = 5.0 + 0.8 * a + 0.5 * b + 0.3 * c + 0.4 * a * b + 0.2 * a * c + 0.1 * b * c + (1.6 if (a and b and c) else 0.0) + rng.normal(0, 0.6)
                        rows.append({"A": a, "B": b, "C": c, "y": y})
        meta = {f: {"label": f"因素{f}", "source_col": f, "levels": [0, 1], "level_labels": [f"{f}0", f"{f}1"], "unmapped": 0} for f in ("A", "B", "C")}
        res = exp.run_factorial_anova(rows, meta, "y", "三因素")
        eff = {e["term"]: e for e in res["anova"]["effects"]}
        self.assertLess(eff["A×B×C"]["p"], 0.01)
        self.assertEqual(res["decision"]["mode"], "simple_effects")
        self.assertEqual(res["decision"]["main_effects"], [])
        blocks = res["decision"]["simple_effects"]
        self.assertEqual([(b["interaction"], b["focal"], len(b["tests"])) for b in blocks], [("A×B×C", "A", 4), ("A×B×C", "B", 4), ("A×B×C", "C", 4)])
        # 焦点 A 在 B、C 的 4 个组合下的简单效应：每个条件均为两组 t 检验
        self.assertTrue(all(t["test"] == "t" for t in blocks[0]["tests"]))
        self.assertEqual(len({t["condition"] for t in blocks[0]["tests"]}), 4)
        md = exp.render_anova_md(res)
        self.assertIn("简单效应", md)
        self.assertIn("A×B×C", md)

    def test_one_factor_three_levels_main_effects_and_posthoc(self):
        meta = {"A": {"label": "组别", "source_col": "A", "levels": [0, 1, 2], "level_labels": ["低", "中", "高"], "unmapped": 0}}
        rows = []
        for a, m in ((0, 1.0), (1, 2.0), (2, 3.0)):
            for r in (-0.2, 0.0, 0.2):
                rows.append({"A": a, "y": m + r})
        res = exp.run_factorial_anova(rows, meta, "y", "单因素")
        self.assertEqual(res["decision"]["mode"], "main_effects")
        me = res["decision"]["main_effects"][0]
        self.assertTrue(me["significant"])
        self.assertAlmostEqual(me["F"], 75.0, places=8)
        self.assertEqual(len(me["posthoc"]), 3)
        self.assertTrue(all(p["significant"] for p in me["posthoc"]))
        self.assertEqual(len(me["level_means"]), 3)

    def test_manipulation_checks_single_factor_and_direction(self):
        meta = {"X": {"label": "线索", "source_col": "X", "levels": [0, 1], "level_labels": ["无", "有"], "unmapped": 0}}
        rows = [{"X": 0, "chk": 1.0, "color": "红"}, {"X": 0, "chk": 1.2, "color": "红"}, {"X": 0, "chk": 0.8, "color": "红"}, {"X": 0, "chk": 1.1, "color": "蓝"},
                {"X": 1, "chk": 4.0, "color": "蓝"}, {"X": 1, "chk": 4.4, "color": "蓝"}, {"X": 1, "chk": 3.8, "color": "蓝"}, {"X": 1, "chk": 4.2, "color": "蓝"}]
        checks = [
            {"iv": "X", "check_var": "chk", "label": "感知操纵", "type": "continuous", "expected_direction": "high"},
            {"iv": "X", "check_var": "chk", "label": "方向写反", "type": "continuous", "expected_direction": "low"},
            {"iv": "X", "check_var": "color", "label": "颜色识别", "type": "categorical", "correct_values": {"0": "红", "1": "蓝"}, "correct_threshold": 0.7},
        ]
        out = exp.manipulation_checks(rows, meta, checks)
        self.assertTrue(out[0]["passed"])
        self.assertEqual(out[0]["method"], "t")
        self.assertTrue(out[0]["direction_ok"])
        self.assertLess(out[0]["p"], 0.001)
        self.assertFalse(out[1]["passed"])
        self.assertFalse(out[1]["direction_ok"])
        self.assertEqual(out[2]["method"], "chi_square")
        self.assertTrue(out[2]["passed"])
        rows_cat = [r for r in out[2]["rows"]]
        self.assertEqual(rows_cat[0]["n_correct"], 3)
        self.assertEqual(rows_cat[0]["n_total"], 4)
        self.assertAlmostEqual(rows_cat[1]["rate"], 1.0)
        # 未设定方向且差异显著 → 仍可通过（仅检验差异）
        out2 = exp.manipulation_checks(rows, meta, [{"iv": "X", "check_var": "chk", "label": "无方向"}])
        self.assertTrue(out2[0]["passed"])
        self.assertEqual(out2[0]["direction_text"], "未设定预期方向")
        # 单因素 3 水平：ANOVA 路径
        meta3 = {"X": {"label": "剂量", "source_col": "X", "levels": [0, 1, 2], "level_labels": ["低", "中", "高"], "unmapped": 0}}
        rows3 = []
        for x, base in ((0, 1.0), (1, 2.0), (2, 3.0)):
            for r in (-0.2, 0.0, 0.2):
                rows3.append({"X": x, "chk": base + r})
        out3 = exp.manipulation_checks(rows3, meta3, [{"iv": "X", "check_var": "chk", "label": "剂量操纵"}])[0]
        self.assertEqual(out3["method"], "oneway_anova")
        self.assertTrue(out3["passed"])
        self.assertEqual(len(out3["posthoc"]), 3)


# ═══════════════════════════════════════════════════════════════════════════
# 三、实验分析：中介 Bootstrap、ICC、RM、混合 ANOVA、样例端到端
# ═══════════════════════════════════════════════════════════════════════════
class MediationAndLimitedModesTest(unittest.TestCase):
    def test_mediation_model4_point_estimate_equals_a_times_b(self):
        rng = np.random.default_rng(11)
        n = 160
        x = rng.integers(0, 2, n).astype(float)
        m = 0.8 * x + rng.normal(0, 1, n)
        y = 0.5 * x + 0.7 * m + rng.normal(0, 1, n)
        rows = [{"X": int(x[i]), "M": float(m[i]), "Y": float(y[i])} for i in range(n)]
        meta = {"X": {"label": "X", "source_col": "X", "levels": [0, 1], "level_labels": ["0", "1"], "unmapped": 0}}
        cfg = {"X": "X", "M": "M", "Y_cols": ["Y"], "Y_names": ["结果"], "n_boot": 400, "seed": 7}
        out = exp.mediated_moderation(rows, meta, cfg)
        self.assertEqual(out["model"], "Model 4")
        o = out["outcomes"][0]
        self.assertEqual(o["n"], n)
        a = next(c for c in o["a_path"]["coefficients"] if c["term"] == "X")["B"]
        b = next(c for c in o["c_path"]["coefficients"] if c["term"] == "M")["B"]
        self.assertAlmostEqual(a, 0.8, delta=0.35)
        self.assertAlmostEqual(b, 0.7, delta=0.15)
        cond = o["conditional_indirect_effects"][0]
        self.assertAlmostEqual(cond["indirect"], a * b, places=8)
        self.assertEqual(len(o["index_of_moderated_mediation"]), 0)
        self.assertIsNotNone(cond["boot_se"])
        self.assertLess(cond["ci_low"], cond["ci_high"])
        self.assertTrue(cond["significant"])
        self.assertGreaterEqual(cond["n_valid"], 400 * 0.9)
        # 可复现：相同 seed 再跑一次，点估计与 CI 完全一致
        out2 = exp.mediated_moderation(rows, meta, cfg)
        c2 = out2["outcomes"][0]["conditional_indirect_effects"][0]
        self.assertAlmostEqual(c2["indirect"], cond["indirect"], places=12)
        self.assertAlmostEqual(c2["ci_low"], cond["ci_low"], places=12)
        self.assertAlmostEqual(c2["ci_high"], cond["ci_high"], places=12)

    def test_mediation_model8_index_and_conditional_effects(self):
        rng = np.random.default_rng(2024)
        n = 240
        x = np.tile([0.0, 1.0], n // 2)
        w = rng.integers(0, 2, n).astype(float)
        m = 0.3 + 0.05 * x + 0.85 * x * w + rng.normal(0, 0.8, n)
        y = 0.1 * x + 0.65 * m + rng.normal(0, 0.8, n)
        rows = [{"X": int(x[i]), "W": int(w[i]), "M": float(m[i]), "Y": float(y[i])} for i in range(n)]
        meta = {
            "X": {"label": "X", "source_col": "X", "levels": [0, 1], "level_labels": ["无", "有"], "unmapped": 0},
            "W": {"label": "W", "source_col": "W", "levels": [0, 1], "level_labels": ["机械", "人类"], "unmapped": 0},
        }
        out = exp.mediated_moderation(rows, meta, {"X": "X", "W": "W", "M": "M", "Y_cols": ["Y"], "n_boot": 500, "seed": 3})
        self.assertEqual(out["model"], "Model 8")
        o = out["outcomes"][0]
        a_xw = next(c for c in o["a_path"]["coefficients"] if c["term"] == "X×W")["B"]
        b = next(c for c in o["c_path"]["coefficients"] if c["term"] == "M")["B"]
        idx = o["index_of_moderated_mediation"][0]
        self.assertEqual(idx["term"], "X×W")
        self.assertAlmostEqual(idx["index"], a_xw * b, places=8)
        self.assertGreater(idx["ci_low"], 0)  # 正效应且明显 → CI 不含 0
        self.assertTrue(idx["significant"])
        cond = {c["condition"]: c for c in o["conditional_indirect_effects"]}
        self.assertEqual(set(cond.keys()), {"W=机械", "W=人类"})
        self.assertAlmostEqual(cond["W=机械"]["indirect"], (next(c for c in o["a_path"]["coefficients"] if c["term"] == "X")["B"]) * b, places=8)
        self.assertAlmostEqual(cond["W=人类"]["indirect"], (next(c for c in o["a_path"]["coefficients"] if c["term"] == "X")["B"] + a_xw) * b, places=8)
        self.assertTrue(cond["W=人类"]["significant"])
        self.assertFalse(cond["W=机械"]["significant"])
        # Index 不显著但某条件间接效应显著时，判定仍以 Index 为准（这里构造无调节：W 不影响 a）
        # 改用确定性无交互数据（W 与 X 独立，a 路径不含 X×W）
        n2 = 300
        x2 = np.tile([0.0, 1.0], n2 // 2)
        w2 = np.repeat([0.0, 1.0], n2 // 2)
        m2 = 0.5 * x2 + rng.normal(0, 1.0, n2)
        y2 = 0.6 * m2 + rng.normal(0, 1.0, n2)
        rows2 = [{"X": int(x2[i]), "W": int(w2[i]), "M": float(m2[i]), "Y": float(y2[i])} for i in range(n2)]
        out2 = exp.mediated_moderation(rows2, meta, {"X": "X", "W": "W", "M": "M", "Y_cols": ["Y"], "n_boot": 400, "seed": 3})
        idx2 = out2["outcomes"][0]["index_of_moderated_mediation"][0]
        self.assertFalse(idx2["significant"], f"无调节数据不应得到显著 Index: {idx2}")

    def test_model12_and_continuous_moderator(self):
        # Model 12：W、Z 同时调节 a 与 c′；Index 逐交互项给 Bootstrap CI；条件间接效应 4 格
        rng = np.random.default_rng(9)
        n = 400
        x = np.tile([0.0, 1.0], n // 2)
        w = rng.integers(0, 2, n).astype(float)
        z = rng.integers(0, 2, n).astype(float)
        m = 2.0 + 0.2 * x + 0.5 * x * w + 0.7 * x * z + rng.normal(0, 0.8, n)
        y = 1.0 + 0.6 * m + 0.2 * x + rng.normal(0, 0.8, n)
        rows = [{"X": int(x[i]), "W": int(w[i]), "Z": int(z[i]), "M": float(m[i]), "Y": float(y[i])} for i in range(n)]
        meta = {k: {"label": k, "source_col": k, "levels": [0, 1], "level_labels": ["0", "1"], "unmapped": 0} for k in ("X", "W", "Z")}
        out = exp.mediated_moderation(rows, meta, {"X": "X", "W": "W", "Z": "Z", "M": "M", "Y_cols": ["Y"], "n_boot": 400, "seed": 5})
        self.assertEqual(out["model"], "Model 12")
        o = out["outcomes"][0]
        self.assertEqual(o["n"], n)
        self.assertEqual(len(o["index_of_moderated_mediation"]), 3)
        self.assertEqual({r["term"] for r in o["index_of_moderated_mediation"]}, {"X×W", "X×Z", "X×W×Z"})
        self.assertEqual(len(o["conditional_indirect_effects"]), 4)
        ix = {r["term"]: r for r in o["index_of_moderated_mediation"]}
        self.assertTrue(ix["X×Z"]["significant"])
        self.assertGreater(ix["X×Z"]["ci_low"], 0)
        # Index 恒等于 a_交互 × b
        b = next(c for c in o["c_path"]["coefficients"] if c["term"] == "M")["B"]
        a_xz = next(c for c in o["a_path"]["coefficients"] if c["term"] == "X×Z")["B"]
        self.assertAlmostEqual(ix["X×Z"]["index"], a_xz * b, places=8)
        self.assertIn("Model 12", exp.render_mediation_md(out))
        # 连续调节 W：自动均值中心化，条件值为 M±SD（±1 SD）
        wc = rng.normal(0, 1, n)
        m3 = 2.0 + 0.2 * x + 0.5 * x * wc + rng.normal(0, 0.8, n)
        y3 = 1.0 + 0.6 * m3 + 0.1 * x + rng.normal(0, 0.8, n)
        rows3 = [{"X": int(x[i]), "W": float(wc[i]), "M": float(m3[i]), "Y": float(y3[i])} for i in range(n)]
        meta3 = {"X": {"label": "X", "source_col": "X", "levels": [0, 1], "level_labels": ["0", "1"], "unmapped": 0}}
        out3 = exp.mediated_moderation(rows3, meta3, {"X": "X", "W": "W", "M": "M", "Y_cols": ["Y"], "n_boot": 300, "seed": 5})
        o3 = out3["outcomes"][0]
        conds = [c["condition"] for c in o3["conditional_indirect_effects"]]
        self.assertEqual(len(conds), 2)
        self.assertTrue(all("M−SD" in c or "M+SD" in c for c in conds))
        self.assertTrue(any("均值中心化" in note for note in o3["notes"]))
        self.assertEqual(len(o3["index_of_moderated_mediation"]), 1)
        self.assertAlmostEqual(o3["index_of_moderated_mediation"][0]["index"], next(c for c in o3["a_path"]["coefficients"] if c["term"] == "X×W")["B"] * next(c for c in o3["c_path"]["coefficients"] if c["term"] == "M")["B"], places=8)

    def test_icc_matches_anova_estimator(self):
        tmp = _tmpdir(self)
        rows = []
        groups = {"C1": [1, 2, 3, 4], "C2": [5, 6, 7, 8], "C3": [9, 10, 11, 12]}
        for g, vals in groups.items():
            for v in vals:
                rows.append({"班级": g, "成绩": float(v)})
        p = tmp / "icc.csv"
        _write_csv(p, ["班级", "成绩"], rows)
        res = exp.compute_icc(str(p), "班级", "成绩")
        # 独立计算：组均值 2.5/6.5/10.5 → SSB=128, df=2 → MSB=64；组内 SS=15, df=9 → MSW=5/3；m0=4
        self.assertAlmostEqual(res["ms_between"], 64.0, places=8)
        self.assertAlmostEqual(res["ms_within"], 5.0 / 3.0, places=8)
        self.assertAlmostEqual(res["m0"], 4.0, places=8)
        expected = (64.0 - 5.0 / 3.0) / (64.0 + 3.0 * (5.0 / 3.0))
        self.assertAlmostEqual(res["icc"], expected, places=8)
        self.assertEqual(res["df_between"], 2)
        self.assertEqual(res["df_within"], 9)
        self.assertEqual(res["n"], 12)
        self.assertIn("空模型", " ".join(res["notes"]))
        self.assertIn("多层模型", " ".join(res["notes"]))
        self.assertIn("不是最终多层模型", exp.render_icc_md(res))

    def test_rm_anova_two_levels_equals_paired_t_and_sphericity_formula(self):
        tmp = _tmpdir(self)
        pre = [3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
        post = [4.5, 5.1, 6.8, 6.9, 8.6, 9.2]
        rows = []
        for i in range(len(pre)):
            rows.append({"id": f"P{i}", "time": "pre", "y": pre[i]})
            rows.append({"id": f"P{i}", "time": "post", "y": post[i]})
        p = tmp / "rm2.csv"
        _write_csv(p, ["id", "time", "y"], rows)
        rm = exp.repeated_measures_anova(str(p), "id", "time", "y")
        pt = exp.paired_ttest(post, pre)
        self.assertAlmostEqual(rm["anova"]["F"], pt["t"] ** 2, places=8)
        self.assertAlmostEqual(rm["anova"]["p_uncorrected"], pt["p"], places=10)
        self.assertEqual(rm["anova"]["correction_used"], "none")
        self.assertEqual(rm["n_subjects"], 6)
        # 直接验证球形性/GG 公式：对 k=3 的协方差，其对比协方差投影为 diag(1,9)，p=2, df_eff=20
        C = exp._orthonormal_contrasts(3)
        S = C.T @ np.diag([1.0, 9.0]) @ C
        sp = exp._sphericity_from_cov(S, 20)
        self.assertAlmostEqual(sp["W"], 0.36, places=10)
        expected_eps = 100.0 / 164.0
        self.assertAlmostEqual(sp["epsilon_gg"], expected_eps, places=10)
        expected_chi2 = -(20 - (2 * 4 + 2 + 2) / 12.0) * math.log(0.36)
        self.assertAlmostEqual(sp["chi2"], expected_chi2, places=8)
        self.assertAlmostEqual(sp["p"], exp.chi2_sf(expected_chi2, 2), places=12)
        self.assertLess(sp["p"], 0.001)
        sp_id = exp._sphericity_from_cov(np.eye(3), 20)
        self.assertAlmostEqual(sp_id["W"], 1.0, places=10)
        self.assertAlmostEqual(sp_id["epsilon_gg"], 1.0, places=10)
        self.assertAlmostEqual(sp_id["p"], 1.0, places=8)
        # 3 水平、含不完整被试的 RM：整例排除；F 与独立计算一致
        rows3 = []
        for i in range(12):
            base = 2.0 + 0.3 * i
            for j, t in enumerate(["t1", "t2", "t3"]):
                rows3.append({"id": f"P{i}", "time": t, "y": base + 0.5 * j + 0.1 * ((i + j) % 3)})
        rows3.append({"id": "P99", "time": "t1", "y": 5.0})  # 不完整 → 排除
        p3 = tmp / "rm3.csv"
        _write_csv(p3, ["id", "time", "y"], rows3)
        rm3 = exp.repeated_measures_anova(str(p3), "id", "time", "y")
        self.assertEqual(rm3["n_subjects"], 12)
        self.assertEqual(rm3["n_excluded_incomplete"], 1)
        Y = np.array([[2.0 + 0.3 * i + 0.5 * j + 0.1 * ((i + j) % 3) for j in range(3)] for i in range(12)])
        grand = Y.mean()
        ss_w = 12 * np.sum((Y.mean(axis=0) - grand) ** 2)
        ss_s = 3 * np.sum((Y.mean(axis=1) - grand) ** 2)
        ss_e = np.sum((Y - grand) ** 2) - ss_s - ss_w
        F = (ss_w / 2) / (ss_e / ((12 - 1) * 2))
        self.assertAlmostEqual(rm3["anova"]["F"], F, places=8)
        self.assertIn(rm3["anova"]["correction_used"], ("none", "greenhouse_geisser"))
        if rm3["anova"]["correction_used"] == "greenhouse_geisser":
            self.assertAlmostEqual(rm3["anova"]["p_decision"], rm3["anova"]["p_gg"], places=12)

    def test_mixed_anova_matches_independent_decompositions(self):
        tmp = _tmpdir(self)
        # 2 组 × 2 时间；组 A 前后差 ~2，组 B 前后差 ~4 → 交互明显
        pre_a = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
        post_a = [3.2, 3.8, 5.1, 5.9, 7.2, 7.8]
        pre_b = [2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
        post_b = [6.5, 7.2, 8.1, 8.9, 10.2, 10.7]
        rows = []
        for i in range(6):
            rows.append({"id": f"A{i}", "group": "实验组", "time": "前测", "y": pre_a[i]})
            rows.append({"id": f"A{i}", "group": "实验组", "time": "后测", "y": post_a[i]})
            rows.append({"id": f"B{i}", "group": "对照组", "time": "前测", "y": pre_b[i]})
            rows.append({"id": f"B{i}", "group": "对照组", "time": "后测", "y": post_b[i]})
        p = tmp / "mixed.csv"
        _write_csv(p, ["id", "group", "time", "y"], rows)
        res = exp.mixed_anova(str(p), "id", "time", "group", "y")
        self.assertEqual(res["n_subjects"], 12)
        self.assertEqual(res["n_excluded_incomplete"], 0)
        self.assertEqual(len(res["within_levels"]), 2)
        self.assertEqual(res["sphericity"]["applicable"], False)
        eff = res["effects"]
        # 独立按经典 split-plot（未加权均值）公式重算全部平方和与 F（不调用被测函数）
        Ya = np.array([[pre_a[i], post_a[i]] for i in range(6)])
        Yb = np.array([[pre_b[i], post_b[i]] for i in range(6)])
        Yall = np.vstack([Ya, Yb])
        grand = float(Yall.mean())
        m_a, m_b = float(Ya.mean()), float(Yb.mean())
        level_means = Yall.mean(axis=0)
        subj_means = Yall.mean(axis=1)
        ss_total_ref = float(((Yall - grand) ** 2).sum())
        # split-plot 被试间部分：被试均值离差在 k=2 个被试内水平上重复 → 乘 k
        ss_between_ref = 2.0 * 6.0 * ((m_a - grand) ** 2 + (m_b - grand) ** 2)
        ss_subj_ref = 2.0 * float(((subj_means[:6] - m_a) ** 2).sum() + ((subj_means[6:] - m_b) ** 2).sum())
        ss_within_ref = 12.0 * float(((level_means - grand) ** 2).sum())
        ss_bw_ref = 6.0 * float((((Ya.mean(axis=0) - m_a - level_means + grand) ** 2).sum()) + (((Yb.mean(axis=0) - m_b - level_means + grand) ** 2).sum()))
        ss_ew_ref = ss_total_ref - ss_between_ref - ss_subj_ref - ss_within_ref - ss_bw_ref
        F_between_ref = (ss_between_ref / 1) / (ss_subj_ref / 10)
        F_within_ref = (ss_within_ref / 1) / (ss_ew_ref / 10)
        F_inter_ref = ss_bw_ref / (ss_ew_ref / 10)
        self.assertAlmostEqual(eff["between"]["ss"], ss_between_ref, places=8)
        self.assertAlmostEqual(eff["between"]["F"], F_between_ref, places=8)
        self.assertAlmostEqual(eff["error_between"]["ss"], ss_subj_ref, places=8)
        self.assertEqual((eff["between"]["df1"], eff["between"]["df2"]), (1, 10))
        self.assertAlmostEqual(eff["within"]["ss"], ss_within_ref, places=8)
        self.assertAlmostEqual(eff["within"]["F"], F_within_ref, places=8)
        self.assertEqual((eff["within"]["df1"], eff["within"]["df2"]), (1, 10))
        self.assertAlmostEqual(eff["interaction"]["ss"], ss_bw_ref, places=8)
        self.assertAlmostEqual(eff["interaction"]["F"], F_inter_ref, places=8)
        self.assertAlmostEqual(eff["interaction"]["p"], exp.f_sf(F_inter_ref, 1, 10), places=10)
        self.assertAlmostEqual(eff["error_within"]["ss"], ss_ew_ref, places=8)
        self.assertAlmostEqual(eff["error_within"]["ss"] + eff["interaction"]["ss"] + eff["within"]["ss"] + eff["between"]["ss"] + eff["error_between"]["ss"], ss_total_ref, places=8)
        self.assertGreater(eff["interaction"]["F"], 10.0)  # 构造数据交互明显
        # 组间主效应与对被试均值做单因素 ANOVA 的 F/p 一致（独立实现交叉核对）
        subj_a = [(pre_a[i] + post_a[i]) / 2.0 for i in range(6)]
        subj_b = [(pre_b[i] + post_b[i]) / 2.0 for i in range(6)]
        aov_between = exp.oneway_anova([subj_a, subj_b])
        self.assertAlmostEqual(eff["between"]["F"], aov_between["F"], places=8)
        self.assertAlmostEqual(eff["between"]["p"], aov_between["p"], places=10)
        # 交互显著 → 简单效应：组内配对 2 个、各时间点组间 2 个
        self.assertTrue(eff["interaction_significant"])
        self.assertEqual(len(res["simple_effects"]["within_by_group"]), 2)
        self.assertEqual(len(res["simple_effects"]["between_by_level"]), 2)
        within = {t["group"]: t for t in res["simple_effects"]["within_by_group"]}
        self.assertTrue(within["实验组"]["significant"])
        self.assertTrue(within["对照组"]["significant"])
        between = {t["within_level"]: t for t in res["simple_effects"]["between_by_level"]}
        self.assertEqual(len(between), 2)
        self.assertIsInstance(between["前测"]["significant"], bool)
        self.assertIsInstance(between["后测"]["significant"], bool)

    def test_mixed_interaction_nonsignificant_does_not_claim_effect(self):
        tmp = _tmpdir(self)
        # 两组前后差完全相同 → 交互为 0；被试内提升显著但交互不显著
        rows = []
        for i in range(5):
            rows.append({"id": f"A{i}", "group": "G1", "time": "前测", "y": 2.0 + 0.2 * i})
            rows.append({"id": f"A{i}", "group": "G1", "time": "后测", "y": 4.0 + 0.2 * i})
        for i in range(5):
            rows.append({"id": f"B{i}", "group": "G2", "time": "前测", "y": 3.0 + 0.2 * i})
            rows.append({"id": f"B{i}", "group": "G2", "time": "后测", "y": 5.0 + 0.2 * i})
        p = tmp / "mixed_null.csv"
        _write_csv(p, ["id", "group", "time", "y"], rows)
        res = exp.mixed_anova(str(p), "id", "time", "group", "y")
        self.assertAlmostEqual(res["effects"]["interaction"]["ss"], 0.0, places=10)
        self.assertEqual(res["simple_effects"]["within_by_group"], [])
        self.assertEqual(res["simple_effects"]["between_by_level"], [])
        self.assertTrue(any("不能据此宣称干预有效" in n or "交互不显著" in n for n in res["simple_effects"]["notes"]))


class ExperimentEndToEndTest(unittest.TestCase):
    def test_sample_assets_present_and_clean(self):
        for f in ("data.csv", "config.json", "analysis_report.md", "analysis_results.json", "interaction_plot.png"):
            self.assertTrue((EXP / "assets" / "sample" / f).is_file(), f"缺少样例文件 {f}")
        report = (EXP / "assets" / "sample" / "analysis_report.md").read_text(encoding="utf-8")
        for sec in ("## 一、信度分析", "## 二、操纵检验", "## 三、描述统计与方差分析", "## 中介 / 被调节的中介分析", "## 局限性、假设与未执行项"):
            self.assertIn(sec, report)
        self.assertNotIn("C:\\", report)
        self.assertNotIn("C:/Users", report)
        self.assertNotIn("{{", report)
        # 样例数据与配置自洽：N=100，3 处缺失，2 因素
        raw = json.loads((EXP / "assets" / "sample" / "analysis_results.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["meta"]["n_rows"], 100)
        self.assertEqual(len(raw["meta"]["factors"]), 2)
        self.assertIn("拟人3", raw["quality"]["missing"])
        self.assertEqual(raw["quality"]["missing"]["拟人3"]["n_missing"], 2)
        for mc in raw["manipulation_checks"]:
            self.assertTrue(mc["passed"], f"样例操纵检验应通过: {mc.get('label')}")
        a_m = raw["anova"]["M_拟人化"]
        inter = next(e for e in a_m["anova"]["effects"] if e["term"] == "X1×X2")
        self.assertAlmostEqual(inter["F"], 11.751, delta=0.01)
        self.assertLess(inter["p"], 0.01)
        self.assertEqual(a_m["decision"]["mode"], "simple_effects")
        self.assertEqual(len(a_m["decision"]["simple_effects"]), 2)
        med = raw["mediation"]["outcomes"][0]
        idx = med["index_of_moderated_mediation"][0]
        self.assertAlmostEqual(idx["index"], 0.5927, delta=0.002)
        self.assertTrue(idx["significant"])
        self.assertGreater(idx["ci_low"], 0)
        cond = med["conditional_indirect_effects"]
        self.assertFalse(cond[0]["significant"])
        self.assertTrue(cond[1]["significant"])

    def test_run_analysis_end_to_end_in_temp_dir(self):
        tmp = _tmpdir(self)
        sample = EXP / "assets" / "sample"
        shutil.copy(sample / "data.csv", tmp / "data.csv")
        cfg = json.loads((sample / "config.json").read_text(encoding="utf-8"))
        cfg["data_file"] = "data.csv"
        cfg["output_dir"] = str(tmp / "out")
        cfg["mediation"]["n_boot"] = 2000
        cfg_path = tmp / "config.json"
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        out = exp.run_analysis(cfg, config_path=str(cfg_path))
        res = out["results"]
        self.assertTrue((tmp / "out" / "analysis_report.md").is_file())
        self.assertTrue((tmp / "out" / "analysis_results.json").is_file())
        self.assertTrue((tmp / "out" / "interaction_plot.png").is_file())
        self.assertGreater((tmp / "out" / "interaction_plot.png").stat().st_size, 5000)
        # 报告不泄露绝对路径，无未填充模板
        md = (tmp / "out" / "analysis_report.md").read_text(encoding="utf-8")
        self.assertNotIn(str(tmp), md)
        self.assertNotIn("C:\\", md)
        self.assertNotIn("C:/Users", md)
        loaded = json.loads((tmp / "out" / "analysis_results.json").read_text(encoding="utf-8"))
        self.assertEqual(loaded["meta"]["data_file"], "data.csv")
        self.assertAlmostEqual(loaded["reliability"]["M_拟人化"]["alpha"], 0.9578115, delta=1e-4)
        self.assertAlmostEqual(loaded["reliability"]["Y_满意度"]["alpha"], 0.9732565, delta=1e-4)
        for mc in loaded["manipulation_checks"]:
            self.assertTrue(mc["passed"])
        inter_m = next(e for e in loaded["anova"]["M_拟人化"]["anova"]["effects"] if e["term"] == "X1×X2")
        self.assertAlmostEqual(inter_m["F"], 11.751, delta=0.02)
        self.assertLess(inter_m["p"], 0.01)
        # 简单效应方向：有思考线索组（编码 1）拟人化更高 → t 为负（0 组 − 1 组）
        blocks = {(b["interaction"], b["focal"]): b["tests"] for b in loaded["anova"]["M_拟人化"]["decision"]["simple_effects"]}
        self.assertEqual(len(blocks[("X1×X2", "X1")]), 2)
        self.assertLess(blocks[("X1×X2", "X1")][0]["t"], 0)
        # 中介：Index 点估计 = a_交互 × b；CI 不含 0；条件效应模式
        med = loaded["mediation"]
        self.assertEqual(med["model"], "Model 8")
        o = med["outcomes"][0]
        a_xw = next(c for c in o["a_path"]["coefficients"] if c["term"] == "X1×X2")["B"]
        b = next(c for c in o["c_path"]["coefficients"] if c["term"] == "M_拟人化")["B"]
        idx = o["index_of_moderated_mediation"][0]
        self.assertAlmostEqual(idx["index"], a_xw * b, places=8)
        self.assertAlmostEqual(idx["index"], 0.5927, delta=0.005)
        self.assertTrue(idx["significant"])
        self.assertGreater(idx["ci_low"], 0)
        cond = o["conditional_indirect_effects"]
        self.assertFalse(cond[0]["significant"])
        self.assertTrue(cond[1]["significant"])
        self.assertEqual(len(loaded["limitations"]), 9)
        self.assertIn("Holm", " ".join(loaded["limitations"]))
        self.assertTrue(any("内置正则化不完全 Beta/Gamma" in l or "scipy.stats" in l for l in loaded["limitations"]))

    def test_cli_output_dir_overrides_config_and_reports_actual_paths(self):
        import subprocess
        tmp = _tmpdir(self)
        sample = EXP / "assets" / "sample"
        shutil.copy(sample / "data.csv", tmp / "data.csv")
        cfg = json.loads((sample / "config.json").read_text(encoding="utf-8"))
        cfg["data_file"] = "data.csv"
        cfg["output_dir"] = str(tmp / "config_out")
        cfg["mediation"]["n_boot"] = 1000
        (tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(
            [sys.executable, str(EXP / "scripts" / "exp_analysis.py"), "config.json", "--output-dir", "cli_out"],
            cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=180,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout[-2000:] + proc.stderr[-2000:])
        summary = json.loads(proc.stdout)
        cli_out = (tmp / "cli_out").resolve()
        self.assertEqual(Path(summary["output_dir"]).resolve(), cli_out)
        self.assertEqual(Path(summary["results"]).resolve(), cli_out / "analysis_results.json")
        self.assertEqual(Path(summary["report"]).resolve(), cli_out / "analysis_report.md")
        self.assertEqual(Path(summary["plot"]).resolve(), cli_out / "interaction_plot.png")
        self.assertTrue((cli_out / "analysis_results.json").is_file())
        self.assertTrue((cli_out / "analysis_report.md").is_file())
        self.assertTrue((cli_out / "interaction_plot.png").is_file())
        self.assertFalse((tmp / "config_out").exists(), "显式 --output-dir 时不得再写配置里的旧目录")

    def test_sav_rejected_and_missing_column_errors(self):
        tmp = _tmpdir(self)
        sav = tmp / "fake.sav"
        sav.write_bytes(b"not a real sav")
        with self.assertRaises(exp.DataFormatError) as ctx:
            exp.load_data(str(sav))
        self.assertIn(".sav", str(ctx.exception))
        with self.assertRaises(exp.ConfigError):
            exp.load_data(str(tmp / "missing.csv"))
        # 配置校验：缺字段 / n_boot 越界
        errs = exp.validate_config({"data_file": "x.csv"})
        self.assertTrue(any("factors" in e for e in errs))
        self.assertTrue(any("dvs" in e for e in errs))
        errs2 = exp.validate_config({"data_file": "x.csv", "factors": {"X": {"levels": {"1": 0, "2": 1}}}, "dvs": {"Y": "Y"}, "mediation": {"X": "X", "M": "M", "Y_cols": ["Y"], "n_boot": 10}})
        self.assertTrue(any("n_boot" in e for e in errs2))
        # 缺失变量在 check 阶段给出可读错误
        _write_csv(tmp / "d.csv", ["a", "b"], [{"a": 1, "b": 2}])
        cfg = {"data_file": str(tmp / "d.csv"), "factors": {"X": {"source_col": "nope"}}, "dvs": {"Y": "Y"}}
        with self.assertRaises(exp.ConfigError) as ctx2:
            exp.prepare_data(cfg)
        self.assertIn("变量校验失败", str(ctx2.exception))


# ═══════════════════════════════════════════════════════════════════════════
# 四、财务分析：提取
# ═══════════════════════════════════════════════════════════════════════════
class FinanceExtractionTest(unittest.TestCase):
    def test_sample_markdown_extraction_and_unit_conversion(self):
        data = fa_extract.extract_file(str(FIN / "assets" / "sample" / "annual_report_excerpt.md"))
        self.assertEqual(data["company_name"], "星河智造股份有限公司")
        self.assertEqual(data["report_year"], "2024")
        self.assertEqual(data["report_date"], "2024-12-31")
        self.assertEqual(data["currency"], "CNY")
        self.assertEqual(data["amount_unit"], "元")
        expected = {
            "revenue": 18.6e9, "cost_of_sales": 12.462e9, "net_profit": 1.86e9, "deducted_net_profit": 1.52e9,
            "total_assets": 28.5e9, "total_liabilities": 15.1e9, "equity": 12.9e9, "total_equity": 13.4e9,
            "operating_cash_flow": 2.1e9, "current_assets": 13.8e9, "current_liabilities": 9.0e9,
            "inventory": 2.85e9, "accounts_receivable": 3.6e9, "cash": 4.2e9, "short_term_debt": 1.8e9,
            "long_term_debt": 3.0e9, "ebit": 2.52e9, "interest_expense": 3.2e8, "selling_expense": 6.8e8,
            "admin_expense": 5.4e8, "rd_expense": 7.4e8, "capex": 8.6e8, "depreciation_amortization": 5.8e8,
            "prev_revenue": 16.5e9, "prev_cost_of_sales": 11.22e9, "prev_net_profit": 1.56e9,
            "prev_deducted_net_profit": 1.38e9, "prev_total_assets": 26.4e9, "prev_operating_cash_flow": 1.72e9,
        }
        for k, v in expected.items():
            self.assertAlmostEqual(data[k], v, places=2, msg=f"字段 {k} 提取错误: {data.get(k)}")
        self.assertEqual(data["_meta"]["net_profit_basis"], "parent")
        self.assertEqual(data["_meta"]["missing_fields"], [])
        self.assertEqual(data["_meta"]["detected_unit_multiplier"], 10000.0)
        self.assertGreaterEqual(data["_meta"]["table_blocks"], 2)

    def test_narrative_fallback_and_prev_values(self):
        txt = (
            "示例测试股份有限公司 2024 年年度报告\n\n单位：万元\n\n"
            "营业收入：12,000.00万元\n营业成本：8,000.00万元\n"
            "归属于上市公司股东的净利润：1,500.00万元 1,300.00万元\n"
            "资产总计：30,000.00\n负债合计：18,000.00\n所有者权益合计：12,000.00\n"
            "经营活动产生的现金流量净额：1,800.00\n"
        )
        data = fa_extract.extract_from_text(txt)
        self.assertAlmostEqual(data["revenue"], 1.2e8, places=2)
        self.assertAlmostEqual(data["cost_of_sales"], 8.0e7, places=2)
        self.assertAlmostEqual(data["net_profit"], 1.5e7, places=2)
        self.assertAlmostEqual(data["prev_net_profit"], 1.3e7, places=2)
        self.assertAlmostEqual(data["total_assets"], 3.0e8, places=2)
        self.assertAlmostEqual(data["total_equity"], 1.2e8, places=2)
        self.assertAlmostEqual(data["equity"], 1.2e8, places=2)
        self.assertAlmostEqual(data["operating_cash_flow"], 1.8e7, places=2)
        self.assertEqual(data["company_name"], "示例测试股份有限公司")
        # 正文兜底有 needs_review 警告
        self.assertTrue(any("正文" in w for w in data["_meta"]["warnings"]))

    def test_xlsx_extraction_with_unit_row(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl 未安装")
        tmp = _tmpdir(self)
        wb = Workbook()
        ws = wb.active
        ws.title = "主要数据"
        ws.append(["单位：万元"])
        ws.append(["项目", "2024年度", "2023年度"])
        ws.append(["营业收入", 120000, 100000])
        ws.append(["营业成本", 80000, 70000])
        ws.append(["归属于母公司股东的净利润", 15000, 12000])
        ws.append(["资产总计", 300000, 280000])
        ws.append(["负债合计", 180000, 170000])
        ws.append(["所有者权益合计", 120000, 110000])
        ws.append(["经营活动产生的现金流量净额", 18000, 15000])
        p = tmp / "report.xlsx"
        wb.save(p)
        data = fa_extract.extract_file(str(p))
        self.assertAlmostEqual(data["revenue"], 1.2e9, places=2)
        self.assertAlmostEqual(data["cost_of_sales"], 8.0e8, places=2)
        self.assertAlmostEqual(data["net_profit"], 1.5e8, places=2)
        self.assertAlmostEqual(data["prev_revenue"], 1.0e9, places=2)
        self.assertAlmostEqual(data["total_assets"], 3.0e9, places=2)
        self.assertAlmostEqual(data["total_equity"], 1.2e9, places=2)
        self.assertAlmostEqual(data["operating_cash_flow"], 1.8e8, places=2)
        self.assertEqual(data["report_year"], "2024")
        self.assertEqual(data["_meta"]["method"], "xlsx")

    def test_english_narrative_and_unit_declaration_precision(self):
        # 英文正文行(pattern fallback)：保留词间空格匹配；无单位声明时默认元，不因正文提到"亿元"就误放大
        txt = (
            "Example Manufacturing Co., Ltd. 2024 Annual Report\n\n"
            "Revenue 1,200,000 1,000,000\nCost of sales 800,000 700,000\nNet profit 150,000 120,000\n"
            "Total assets 3,000,000 2,800,000\nTotal liabilities 1,800,000 1,700,000\n"
            "Total equity 1,200,000 1,100,000\nOperating cash flow 180,000 150,000\n"
        )
        d = fa_extract.extract_from_text(txt)
        self.assertAlmostEqual(d["revenue"], 1200000.0, places=2)
        self.assertAlmostEqual(d["prev_revenue"], 1000000.0, places=2)
        self.assertAlmostEqual(d["cost_of_sales"], 800000.0, places=2)
        self.assertAlmostEqual(d["net_profit"], 150000.0, places=2)
        self.assertAlmostEqual(d["total_assets"], 3000000.0, places=2)
        self.assertAlmostEqual(d["total_liabilities"], 1800000.0, places=2)
        self.assertAlmostEqual(d["total_equity"], 1200000.0, places=2)
        self.assertAlmostEqual(d["equity"], 1200000.0, places=2)
        self.assertAlmostEqual(d["operating_cash_flow"], 180000.0, places=2)
        self.assertEqual(d["_meta"]["detected_unit_multiplier"], 1.0)
        # 正文出现"亿元"但没有"单位："声明 → 不得据此放大金额
        txt2 = "示例公司 2024 年年度报告\n预计所处市场规模约 100亿元。\n营业收入：120,000.00\n营业成本：80,000.00\n"
        d2 = fa_extract.extract_from_text(txt2)
        self.assertEqual(d2["_meta"]["detected_unit_multiplier"], 1.0)
        self.assertAlmostEqual(d2["revenue"], 120000.0, places=2)
        self.assertAlmostEqual(d2["cost_of_sales"], 80000.0, places=2)
        # 明确的"（人民币万元）"仍可识别
        d3 = fa_extract.extract_from_text("示例公司 2024 年度报告（金额单位：人民币万元）\n营业收入：1,000.00\n")
        self.assertEqual(d3["_meta"]["detected_unit_multiplier"], 10000.0)
        self.assertAlmostEqual(d3["revenue"], 1.0e7, places=2)

    def test_pdf_extraction_roundtrip_with_reportlab(self):
        try:
            from reportlab.pdfgen import canvas
        except ImportError:
            self.skipTest("reportlab 未安装（README 约定 CI 安装后自动启用本用例）")
        tmp = _tmpdir(self)
        pdf_path = tmp / "report.pdf"
        c = canvas.Canvas(str(pdf_path), pagesize=(612, 792))
        lines = [
            "Example Manufacturing Co., Ltd. 2024 Annual Report",
            "Revenue 1,200,000 1,000,000",
            "Cost of sales 800,000 700,000",
            "Net profit 150,000 120,000",
            "Total assets 3,000,000 2,800,000",
            "Total liabilities 1,800,000 1,700,000",
            "Total equity 1,200,000 1,100,000",
            "Operating cash flow 180,000 150,000",
        ]
        y = 740
        for ln in lines:
            c.drawString(72, y, ln)
            y -= 20
        c.save()
        d = fa_extract.extract_file(str(pdf_path))
        self.assertEqual(d["_meta"]["method"], "pdf")
        self.assertEqual(d["_meta"]["source_file"], "report.pdf")
        self.assertAlmostEqual(d["revenue"], 1200000.0, places=2)
        self.assertAlmostEqual(d["prev_revenue"], 1000000.0, places=2)
        self.assertAlmostEqual(d["cost_of_sales"], 800000.0, places=2)
        self.assertAlmostEqual(d["net_profit"], 150000.0, places=2)
        self.assertAlmostEqual(d["total_assets"], 3000000.0, places=2)
        self.assertAlmostEqual(d["total_liabilities"], 1800000.0, places=2)
        self.assertAlmostEqual(d["total_equity"], 1200000.0, places=2)
        self.assertAlmostEqual(d["operating_cash_flow"], 180000.0, places=2)
        self.assertTrue(any("PDF" in w for w in d["_meta"]["warnings"]))

    def test_json_passthrough_and_template(self):
        tmp = _tmpdir(self)
        raw = {"company_name": "手工公司", "revenue": 100, "amount_unit": "万元"}
        p = tmp / "raw.json"
        p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        data = fa_extract.extract_file(str(p))
        self.assertEqual(data["company_name"], "手工公司")
        self.assertEqual(data["_meta"]["method"], "json")
        t = {f: None for f in fa_extract.AMOUNT_FIELDS + fa_extract.PREV_FIELDS}
        self.assertIn("revenue", t)
        self.assertIn("prev_revenue", t)
        # 不存在文件 → 可读错误
        with self.assertRaises(fa_extract.ExtractionError):
            fa_extract.extract_file(str(tmp / "nope.md"))


# ═══════════════════════════════════════════════════════════════════════════
# 五、财务分析：比率、勾稽、信号
# ═══════════════════════════════════════════════════════════════════════════
class FinanceRatiosTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = fa_extract.extract_file(str(FIN / "assets" / "sample" / "annual_report_excerpt.md"))
        cls.res = fa_ratios.compute_ratios(cls.raw)

    def test_core_ratios_match_hand_calculation(self):
        r = self.res["ratios"]
        self.assertAlmostEqual(r["gross_margin"], 0.33, places=10)
        self.assertAlmostEqual(r["net_margin"], 0.10, places=10)
        self.assertAlmostEqual(r["deducted_net_margin"], 1520000 / 18600000, places=8)
        self.assertAlmostEqual(r["operating_margin"], 2520000 / 18600000, places=8)
        self.assertAlmostEqual(r["roe"], 1860000 / 12900000, places=8)
        self.assertAlmostEqual(r["roe_average"], 1860000 / 12250000, places=8)
        self.assertAlmostEqual(r["roa"], 1860000 / 28500000, places=8)
        self.assertAlmostEqual(r["debt_ratio"], 15100000 / 28500000, places=8)
        self.assertAlmostEqual(r["current_ratio"], 13800000 / 9000000, places=8)
        self.assertAlmostEqual(r["quick_ratio"], (13800000 - 2850000) / 9000000, places=8)
        self.assertAlmostEqual(r["interest_coverage"], 2520000 / 320000, places=8)
        self.assertAlmostEqual(r["ar_turnover"], 18600000 / 3400000, places=8)
        self.assertAlmostEqual(r["ar_days"], 365 / (18600000 / 3400000), places=6)
        self.assertAlmostEqual(r["inventory_turnover"], 12462000 / 2625000, places=8)
        self.assertAlmostEqual(r["inventory_days"], 365 / (12462000 / 2625000), places=6)
        self.assertAlmostEqual(r["total_asset_turnover"], 18600000 / 27450000, places=8)
        self.assertAlmostEqual(r["ocf_to_net_profit"], 2100000 / 1860000, places=8)
        self.assertAlmostEqual(r["ocf_to_revenue"], 2100000 / 18600000, places=8)
        self.assertAlmostEqual(r["accrual_ratio"], (1860000 - 2100000) / 27450000, places=8)
        self.assertAlmostEqual(r["fcf"], 1.24e9, places=2)  # 经营现金流 21.00 亿 − 资本开支 8.60 亿 = 12.40 亿元
        self.assertAlmostEqual(r["non_recurring_ratio"], 340000 / 1860000, places=8)
        # 上期对比与变动
        g = self.res["growth"]
        self.assertAlmostEqual(g["revenue"], (18600000 - 16500000) / 16500000, places=8)
        self.assertAlmostEqual(g["net_profit"], (1860000 - 1560000) / 1560000, places=8)
        ch = self.res["changes"]
        self.assertAlmostEqual(ch["gross_margin"], 0.33 - 0.32, places=8)
        self.assertAlmostEqual(ch["roe"], 1860000 / 12900000 - 1560000 / 11600000, places=8)
        self.assertAlmostEqual(ch["debt_ratio"], 15100000 / 28500000 - 14400000 / 26400000, places=8)
        # 杜邦恒等式：roe_calc == roe_reported（期末与平均口径）
        dup = self.res["dupont"]
        self.assertAlmostEqual(dup["ending"]["roe_calc"], dup["ending"]["roe_reported"], places=10)
        self.assertAlmostEqual(dup["average"]["roe_calc"], dup["average"]["roe_reported"], places=10)
        self.assertAlmostEqual(dup["ending"]["equity_multiplier"], 28500000 / 12900000, places=8)

    def test_checks_flags_and_template_fields(self):
        res = self.res
        checks = {c["id"]: c for c in res["checks"]}
        for cid in ("balance_sheet_identity", "gross_margin_positive", "cash_conversion", "receivables_vs_revenue", "inventory_vs_cost", "leverage", "liquidity", "interest_coverage"):
            self.assertIn(cid, checks)
        self.assertEqual(checks["balance_sheet_identity"]["status"], "pass")
        self.assertEqual(checks["cash_conversion"]["status"], "pass")
        self.assertEqual(res["summary"]["grade"], "normal")
        self.assertEqual(res["flags"], [])
        tf = res["template_fields"]
        self.assertEqual(tf["COMPANY_NAME"], "星河智造股份有限公司")
        self.assertEqual(tf["YEAR"], "2024")
        self.assertEqual(tf["REVENUE"], "186.00亿元")
        self.assertEqual(tf["NET_PROFIT"], "18.60亿元")
        self.assertEqual(tf["DEDUCTED_NET_PROFIT"], "15.20亿元")
        self.assertEqual(tf["GROSS_MARGIN"], "33.00%")
        self.assertEqual(tf["NET_MARGIN"], "10.00%")
        self.assertEqual(tf["ROE"], "14.42%")
        self.assertEqual(tf["DEBT_RATIO"], "52.98%")
        self.assertEqual(tf["REVENUE_GROWTH"], "+12.7%")
        self.assertEqual(tf["REVENUE_GROWTH_CLASS"], "delta-good")
        self.assertEqual(tf["DEBT_RATIO_CHANGE_CLASS"], "delta-good")  # 杠杆下降 → 好
        self.assertEqual(tf["GROSS_MARGIN_CHANGE"], "+1.0pp")
        self.assertEqual(tf["NET_PROFIT_GROWTH"], "+19.2%")
        self.assertEqual(tf["OCF_TO_NP"], "112.9%")
        self.assertEqual(tf["CURRENT_RATIO"], "1.53×")
        self.assertEqual(tf["AR_DAYS"], "66.7天")
        self.assertEqual(tf["INVENTORY_DAYS"], "76.9天")
        # 格式化比率与数值一致
        self.assertAlmostEqual(res["ratios"]["ocf_to_net_profit"], 1.129032, places=5)

    def test_amount_unit_scaling_equivalent(self):
        raw_wan = {k: (v / 1e4 if isinstance(v, (int, float)) and k in fa_extract.AMOUNT_FIELDS + fa_extract.PREV_FIELDS else v) for k, v in self.raw.items() if k != "_meta"}
        raw_wan["amount_unit"] = "万元"
        res2 = fa_ratios.compute_ratios(raw_wan)
        for k in ("gross_margin", "roe", "debt_ratio", "ocf_to_net_profit", "ar_days"):
            self.assertAlmostEqual(res2["ratios"][k], self.res["ratios"][k], places=10, msg=k)
        self.assertEqual(res2["template_fields"]["REVENUE"], self.res["template_fields"]["REVENUE"])
        self.assertEqual(res2["summary"]["grade"], self.res["summary"]["grade"])

    def test_risk_flags_on_distressed_and_mismatched_raw(self):
        raw = {
            "company_name": "风险样例", "report_year": "2024", "amount_unit": "元",
            "revenue": 100e6, "cost_of_sales": 85e6, "net_profit": 10e6, "deducted_net_profit": 2e6,
            "total_assets": 200e6, "total_liabilities": 150e6, "equity": 40e6, "total_equity": 40e6,
            "operating_cash_flow": -10e6, "current_assets": 60e6, "current_liabilities": 80e6,
            "inventory": 30e6, "accounts_receivable": 35e6, "cash": 4e6, "short_term_debt": 30e6,
            "ebit": 6e6, "interest_expense": 5e6, "capex": 3e6, "depreciation_amortization": 8e6,
            "prev_revenue": 90e6, "prev_cost_of_sales": 70e6, "prev_net_profit": 12e6,
            "prev_total_assets": 180e6, "prev_total_liabilities": 120e6, "prev_equity": 60e6,
            "prev_total_equity": 60e6, "prev_operating_cash_flow": 8e6, "prev_current_assets": 70e6,
            "prev_current_liabilities": 60e6, "prev_inventory": 20e6, "prev_accounts_receivable": 20e6,
            "prev_ebit": 9e6, "prev_interest_expense": 4e6,
        }
        res = fa_ratios.compute_ratios(raw)
        codes = {f["code"] for f in res["flags"]}
        # 资产负债表：200 vs 150+40=190 → 差 10e6 > 1e6 容差 → fail + high
        self.assertIn("balance_sheet_mismatch", codes)
        self.assertEqual({c["id"]: c["status"] for c in res["checks"]}["balance_sheet_identity"], "fail")
        for code in ("negative_ocf", "low_cash_conversion", "high_accruals", "receivables_outpace_revenue", "high_leverage", "weak_liquidity", "weak_interest_coverage", "cash_below_short_debt", "cash_below_short_debt", "high_non_recurring", "gross_margin_decline"):
            self.assertIn(code, codes, f"缺少风险信号 {code}; 实际: {sorted(codes)}")
        # 库存增速 50% vs 成本增速 21.4% → 差值 >15pp
        self.assertIn("inventory_outpaces_cost", codes)
        # 杠杆较上期上升 (150/200=75% vs 120/180=66.7%, +8.3pp)
        self.assertIn("leverage_rising", codes)
        self.assertEqual(res["summary"]["grade"], "high_risk")
        self.assertIn("balance_sheet_mismatch", res["summary"]["high_flags"])
        # 负净利润：净现比不计算/不比较
        raw2 = {"revenue": 100.0, "net_profit": -10.0, "operating_cash_flow": 5.0, "equity": -20.0, "total_assets": 50.0, "total_liabilities": 70.0}
        res2 = fa_ratios.compute_ratios(raw2)
        self.assertIsNone(res2["ratios"]["ocf_to_net_profit"])
        self.assertIn("negative_net_profit", {f["code"] for f in res2["flags"]})
        self.assertEqual({c["id"]: c["status"] for c in res2["checks"]}["cash_conversion"], "insufficient")
        # 全部缺失 → 不崩溃，全部 insufficient，模板字段 N/A
        res3 = fa_ratios.compute_ratios({})
        self.assertTrue(all(c["status"] == "insufficient" for c in res3["checks"]))
        self.assertEqual(res3["template_fields"]["REVENUE"], "N/A")
        self.assertEqual(res3["template_fields"]["COMPANY_NAME"], "未知公司")
        self.assertEqual(res3["summary"]["grade"], "normal")


# ═══════════════════════════════════════════════════════════════════════════
# 六、财务分析：DCF / 敏感性 / 反向 / 情景
# ═══════════════════════════════════════════════════════════════════════════
def _sample_dcf_input():
    return json.loads((FIN / "assets" / "sample" / "dcf_input.json").read_text(encoding="utf-8"))


class FinanceDcfTest(unittest.TestCase):
    def test_wacc_capm_and_validation(self):
        w = fa_dcf.compute_wacc({"risk_free": 0.022, "beta": 1.05, "erp": 0.06, "cost_of_debt": 0.042, "tax_rate": 0.25, "equity_weight": 0.78, "debt_weight": 0.22})
        self.assertAlmostEqual(w["cost_of_equity"], 0.085, places=12)
        self.assertAlmostEqual(w["after_tax_cost_of_debt"], 0.0315, places=12)
        self.assertAlmostEqual(w["wacc"], 0.07323, places=12)
        self.assertAlmostEqual(w["equity_weight"] + w["debt_weight"], 1.0, places=12)
        w2 = fa_dcf.compute_wacc({"value": 0.09})
        self.assertEqual(w2["mode"], "explicit")
        self.assertAlmostEqual(w2["wacc"], 0.09)
        with self.assertRaises(fa_dcf.ModelError):
            fa_dcf.compute_wacc({"risk_free": 0.02, "beta": 1.0, "erp": 0.06, "cost_of_debt": 0.04, "tax_rate": 0.25, "equity_weight": 0.7, "debt_weight": 0.5})
        with self.assertRaises(fa_dcf.ModelError):
            fa_dcf.compute_wacc({})

    def test_dcf_base_matches_independent_calculation(self):
        model = _sample_dcf_input()
        val = fa_dcf.compute_valuation(model)
        b = val["base"]
        # 独立重算
        w = 0.78 * (0.022 + 1.05 * 0.06) + 0.22 * 0.042 * (1 - 0.25)
        rev = model["projection"]["revenue"]
        margin = model["projection"]["ebit_margin"]
        ebit = [r * m for r, m in zip(rev, margin)]
        da, capex, nwc = model["projection"]["da"], model["projection"]["capex"], model["projection"]["nwc_change"]
        fcff = [ebit[i] * 0.75 + da[i] - capex[i] - nwc[i] for i in range(5)]
        self.assertAlmostEqual(fcff[0], 1.6728e9, places=2)
        self.assertAlmostEqual(fcff[-1], 2.72375e9, places=1)
        pv = sum(fcff[i] / (1 + w) ** (i + 0.5) for i in range(5))
        tv = fcff[-1] * 1.025 / (w - 0.025)
        pv_tv = tv / (1 + w) ** 4.5
        ev = pv + pv_tv
        ebitda_n = ebit[-1] + da[-1]
        equity = ev + 4.2e9 + 0.3e9 - 4.8e9 - 0.2e9 - 0.5e9
        per = equity / 1.0e9
        self.assertAlmostEqual(b["wacc"], w, places=12)
        self.assertAlmostEqual(b["enterprise_value"], ev, delta=1.0)
        self.assertAlmostEqual(b["equity_value"], equity, delta=1.0)
        self.assertAlmostEqual(b["value_per_share"], per, delta=1e-5)
        self.assertAlmostEqual(b["value_per_share"], 50.3037, delta=0.001)
        self.assertAlmostEqual(b["pv_fcff"], pv, delta=1.0)
        self.assertAlmostEqual(b["terminal_value"], tv, delta=1.0)
        self.assertAlmostEqual(b["pv_terminal_pct"], pv_tv / ev, places=10)
        self.assertAlmostEqual(b["pv_terminal_pct"], 0.8209, delta=0.001)
        self.assertAlmostEqual(b["implied_exit_multiple"], tv / ebitda_n, places=8)
        self.assertAlmostEqual(b["upside"], per / 42.0 - 1.0, places=10)
        self.assertEqual(b["terminal_discount_period"], 4.5)
        self.assertEqual(len(b["projection"]), 5)
        self.assertAlmostEqual(b["projection"][0]["discount_factor"], 1 / (1 + w) ** 0.5, places=12)
        # 敏感性矩阵中心格 = 基准每股价值；每个单元格独立重算校验
        s = val["sensitivity"]["wacc_growth"]
        mid_i = s["wacc_values"].index(min(s["wacc_values"], key=lambda x: abs(x - w)))
        mid_j = s["growth_values"].index(min(s["growth_values"], key=lambda x: abs(x - 0.025)))
        self.assertAlmostEqual(s["values"][mid_i][mid_j], b["value_per_share"], places=8)
        # 选取一个非中心格独立验证
        wi, gi = 0, len(s["growth_values"]) - 1
        w_test, g_test = s["wacc_values"][wi], s["growth_values"][gi]
        pv_t = sum(fcff[k] / (1 + w_test) ** (k + 0.5) for k in range(5))
        tv_t = fcff[-1] * (1 + g_test) / (w_test - g_test)
        ev_t = pv_t + tv_t / (1 + w_test) ** 4.5
        per_t = (ev_t + 4.2e9 + 0.3e9 - 4.8e9 - 0.2e9 - 0.5e9) / 1e9
        self.assertAlmostEqual(s["values"][wi][gi], per_t, places=6)
        # 终值占比 > 75% → 提示
        self.assertTrue(any("终值" in w_ for w_ in val["warnings"]))
        # 情景：数值完整且乐观 > 基准 > 悲观
        sc = val["scenarios"]
        self.assertEqual(set(sc.keys()), {"bull", "bear"})
        self.assertGreater(sc["bull"]["value_per_share"], b["value_per_share"])
        self.assertLess(sc["bear"]["value_per_share"], b["value_per_share"])
        self.assertAlmostEqual(sc["bull"]["value_per_share"], 62.83, delta=0.05)
        self.assertAlmostEqual(sc["bear"]["value_per_share"], 42.07, delta=0.05)

    def test_reverse_dcf_solves_to_current_price(self):
        model = _sample_dcf_input()
        val = fa_dcf.compute_valuation(model)
        rev = val["reverse"]
        self.assertTrue(rev["available"])
        self.assertAlmostEqual(rev["target_enterprise_value"], 42.0 * 1e9 - 4.2e9 - 0.3e9 + 4.8e9 + 0.2e9 + 0.5e9, places=2)
        self.assertAlmostEqual(rev["implied_growth"], 0.0138, delta=0.0005)
        self.assertAlmostEqual(rev["implied_wacc"], 0.0825, delta=0.0005)
        # 把反解值代回完整引擎：每股价值应回到现价 42.00
        eng = fa_dcf.DcfEngine(model)
        self.assertAlmostEqual(eng.run(growth=rev["implied_growth"])["value_per_share"], 42.0, delta=0.01)
        self.assertAlmostEqual(eng.run(wacc=rev["implied_wacc"])["value_per_share"], 42.0, delta=0.01)
        # 隐含退出倍数：TV_needed = mult * EBITDA_N → 用倍数法重算 EV 应等于目标 EV
        r_exit = eng.run(method="exit", exit_multiple=rev["implied_exit_multiple"])
        self.assertAlmostEqual(r_exit["enterprise_value"], rev["target_enterprise_value"], delta=1.0)
        self.assertAlmostEqual(rev["implied_exit_multiple"], 9.23, delta=0.02)
        # 隐藏当前股价 → 反向不可用，不报错
        m2 = copy.deepcopy(model)
        m2.pop("market")
        v2 = fa_dcf.compute_valuation(m2)
        self.assertFalse(v2["reverse"]["available"])
        self.assertIsNone(v2["base"]["upside"])

    def test_exit_multiple_method_and_errors(self):
        model = {
            "company_name": "退出法样例", "currency": "CNY", "valuation_date": "2024-12-31",
            "projection": {"years": [2025, 2026, 2027], "revenue": [100.0, 110.0, 120.0], "ebit": [10.0, 12.0, 14.0], "tax_rate": 0.25, "da": [3.0, 3.0, 3.0], "capex": [4.0, 4.0, 4.0], "nwc_change": [1.0, 1.0, 1.0]},
            "wacc": {"value": 0.10},
            "terminal": {"method": "exit", "exit_multiple": 8.0, "mid_year": True},
            "bridge": {"cash": 20.0, "debt": 30.0, "diluted_shares": 10.0},
            "market": {"share_price": 12.0},
            "sensitivity": {"wacc_deltas": [-0.01, 0.0, 0.01], "exit_deltas": [-1.0, 0.0, 1.0]},
        }
        val = fa_dcf.compute_valuation(model)
        b = val["base"]
        fcff = [10 * 0.75 + 3 - 4 - 1, 12 * 0.75 + 3 - 4 - 1, 14 * 0.75 + 3 - 4 - 1]  # [5.5, 7.0, 8.5]
        pv = sum(fcff[i] / 1.1 ** (i + 0.5) for i in range(3))
        tv = 8.0 * (14.0 + 3.0)  # 136
        ev = pv + tv / 1.1 ** 2.5
        equity = ev + 20.0 - 30.0
        self.assertAlmostEqual(b["terminal_value"], 136.0, places=8)
        self.assertAlmostEqual(b["enterprise_value"], ev, places=8)
        self.assertAlmostEqual(b["value_per_share"], equity / 10.0, places=8)
        self.assertIsNone(b["growth"])
        self.assertAlmostEqual(b["implied_exit_multiple"], 8.0, places=10)
        self.assertIn("wacc_exit", val["sensitivity"])
        self.assertNotIn("wacc_growth", val["sensitivity"])
        se = val["sensitivity"]["wacc_exit"]
        # 中心格 = 基准；更高退出倍数 → 更高每股价值
        mid = 1
        self.assertAlmostEqual(se["values"][mid][mid], b["value_per_share"], places=8)
        self.assertGreater(se["values"][mid][2], se["values"][mid][0])
        self.assertLess(se["values"][2][mid], se["values"][0][mid])
        # 反向：隐含 WACC、隐含 g（按 Gordon 口径）、隐含退出倍数
        rev = val["reverse"]
        self.assertIsNone(rev["implied_growth"])  # 退出倍数法不反解 Gordon g
        self.assertIsNotNone(rev["implied_exit_multiple"])
        self.assertIsNotNone(rev["implied_wacc"])
        # 用隐含退出倍数按退出法重算 EV = 现价对应目标 EV
        eng = fa_dcf.DcfEngine(model)
        self.assertAlmostEqual(eng.run(method="exit", exit_multiple=rev["implied_exit_multiple"])["enterprise_value"], rev["target_enterprise_value"], delta=1e-6)
        # 错误场景：wacc <= g
        bad = copy.deepcopy(_sample_dcf_input())
        bad["terminal"]["growth"] = 0.08
        with self.assertRaises(fa_dcf.ModelError) as ctx:
            fa_dcf.compute_valuation(bad)
        self.assertIn("必须大于", str(ctx.exception))
        bad2 = copy.deepcopy(_sample_dcf_input())
        bad2["bridge"]["diluted_shares"] = 0
        with self.assertRaises(fa_dcf.ModelError):
            fa_dcf.compute_valuation(bad2)
        bad3 = copy.deepcopy(_sample_dcf_input())
        bad3["projection"]["revenue"] = [1, 2, 3]
        with self.assertRaises(fa_dcf.ModelError):
            fa_dcf.compute_valuation(bad3)
        # fcff 显式给定优先
        m4 = copy.deepcopy(model)
        m4["projection"]["fcff"] = [5.5, 7.0, 8.5]  # 与分项公式计算结果一致 → 显式 FCFF 应得到相同估值
        v4 = fa_dcf.compute_valuation(m4)
        self.assertAlmostEqual(v4["base"]["value_per_share"], b["value_per_share"], places=10)

    def test_markdown_summary_generation(self):
        result = fa_dcf.compute_valuation(_sample_dcf_input())
        md = fa_dcf.render_md(result)
        self.assertIn("# 估值摘要：星河智造股份有限公司", md)
        self.assertIn("每股价值", md)
        self.assertIn("50.30", md)
        self.assertIn("敏感性分析", md)
        self.assertIn("反向 DCF", md)
        self.assertIn("终值 / EBITDA_N", md)
        self.assertIn("情景估值", md)


# ═══════════════════════════════════════════════════════════════════════════
# 七、财务分析：图表、渲染、样例端到端
# ═══════════════════════════════════════════════════════════════════════════
class FinanceChartsAndRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.raw = fa_extract.extract_file(str(FIN / "assets" / "sample" / "annual_report_excerpt.md"))
        cls.ratios = fa_ratios.compute_ratios(cls.raw)
        cls.narrative = json.loads((FIN / "assets" / "sample" / "sample_narrative.json").read_text(encoding="utf-8"))
        cls.valuation = fa_dcf.compute_valuation(json.loads((FIN / "assets" / "sample" / "dcf_input.json").read_text(encoding="utf-8")))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_charts_generate_and_manifest(self):
        if fa_charts is None:
            self.skipTest("matplotlib 不可用，跳过图表测试")
        outdir = self.tmpdir / "charts"
        manifest = fa_charts.generate_charts(self.raw, self.ratios, out_dir=str(outdir), lang="auto")
        self.assertEqual(set(manifest["charts"].keys()), {"financial_overview", "profitability", "asset_structure"})
        self.assertEqual(manifest["skipped"], [])
        for name in ("financial_overview", "profitability", "asset_structure"):
            p = outdir / f"{name}.png"
            self.assertTrue(p.is_file(), name)
            self.assertGreater(p.stat().st_size, 8000)
            self.assertEqual(manifest["charts"][name]["path"], f"{outdir.as_posix()}/{name}.png")
        # 缺失数据：只有收入时仅 overview 生成，其余进入 skipped（不崩溃）
        sparse = {"company_name": "稀疏样例", "report_year": "2024", "revenue": 5e8}
        m2 = fa_charts.generate_charts(sparse, None, out_dir=str(self.tmpdir / "charts2"), lang="en")
        self.assertIn("financial_overview", m2["charts"])
        skipped = {s["chart"] for s in m2["skipped"]}
        self.assertIn("profitability", skipped)
        self.assertIn("asset_structure", skipped)
        self.assertTrue(all(s["reason"] for s in m2["skipped"]))

    def test_render_report_with_charts_valuation_and_escaping(self):
        charts_dir = self.tmpdir / "charts"
        if fa_charts is None:
            self.skipTest("matplotlib 不可用")
        fa_charts.generate_charts(self.raw, self.ratios, out_dir=str(charts_dir), lang="auto")
        charts_manifest = {"charts": {"financial_overview": {"path": str(charts_dir / "financial_overview.png")}, "profitability": {"path": str(charts_dir / "profitability.png")}, "asset_structure": {"path": str(charts_dir / "asset_structure.png")}}}
        narr = copy.deepcopy(self.narrative)
        narr["PROFITABILITY_ANALYSIS"] = "第一段 <script>alert('x')</script> 结束。\n\n第二段 & 符号。"
        narr["ADVANTAGES"] = ["优势一 <b>bold</b> & more", "优势二"]
        out_html = self.tmpdir / "report.html"
        out_md = self.tmpdir / "report.md"
        info = fa_render.render(self.ratios, narr, charts_manifest, self.valuation, str(out_html), str(out_md), generated_at="2026-01-01")
        self.assertEqual(info["html"], str(out_html))
        html_text = out_html.read_text(encoding="utf-8")
        md_text = out_md.read_text(encoding="utf-8")
        self.assertNotIn("{{", html_text)
        self.assertNotIn("{{", md_text)
        self.assertNotIn("<script>alert", html_text)
        self.assertIn("&lt;script&gt;alert", html_text)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt; &amp; more", html_text)
        self.assertIn("<li>优势一 &lt;b&gt;bold&lt;/b&gt; &amp; more</li>", html_text)
        # 三张图相对路径存在
        for img in ("charts/financial_overview.png", "charts/profitability.png", "charts/asset_structure.png"):
            self.assertIn(f'src="{img}"', html_text)
            self.assertTrue((out_html.parent / img).is_file())
            self.assertIn(img, md_text)
        # 关键数字/章节
        for token in ("186.00亿元", "18.60亿元", "33.00%", "14.42%", "52.98%", "112.9%", "50.30", "42.00"):
            self.assertIn(token, html_text, f"HTML 缺少 {token}")
        self.assertIn("5. 结论与建议", html_text)
        self.assertIn("附录 B：三表勾稽与质量检查", html_text)
        self.assertIn("终值 / EBITDA_N", html_text)
        # Markdown 含摘要表与叙述
        self.assertIn("| 营业收入 | 186.00亿元 | +12.7% | 同比 |", md_text)
        self.assertIn("## 4. 估值与情景分析", md_text)
        self.assertIn("82.1%", md_text)

    def test_render_validation_and_no_valuation_fallback(self):
        narr = copy.deepcopy(self.narrative)
        del narr["ADVANTAGES"]
        with self.assertRaises(fa_render.RenderError) as ctx:
            fa_render.render(self.ratios, narr, None, None, str(self.tmpdir / "bad.html"), generated_at="2026-01-01")
        self.assertIn("ADVANTAGES", str(ctx.exception))
        # 无图表、无估值：仍能生成，明确写未执行估值，且无 img
        out = self.tmpdir / "plain.html"
        out_md = self.tmpdir / "plain.md"
        fa_render.render(self.ratios, self.narrative, None, None, str(out), str(out_md), generated_at="2026-01-01")
        narr_no_val = copy.deepcopy(self.narrative)
        narr_no_val.pop("VALUATION_ANALYSIS", None)
        fa_render.render(self.ratios, narr_no_val, None, None, str(out), str(out_md), generated_at="2026-01-01")
        h = out.read_text(encoding="utf-8")
        m = out_md.read_text(encoding="utf-8")
        self.assertIn("未执行 DCF", h)
        self.assertNotIn("<img", h)
        self.assertIn("未执行 DCF", m)
        self.assertNotIn("{{", h + m)
        # 非法 ratios → 可读错误
        with self.assertRaises(fa_render.RenderError):
            fa_render.render({"foo": 1}, self.narrative, None, None, str(self.tmpdir / "x.html"))

    def test_shipped_sample_report_is_complete_and_consistent(self):
        sample = FIN / "assets" / "sample"
        html_text = (sample / "sample_report.html").read_text(encoding="utf-8")
        md_text = (sample / "sample_report.md").read_text(encoding="utf-8")
        self.assertNotIn("{{", html_text)
        self.assertNotIn("{{", md_text)
        for img in ("charts/financial_overview.png", "charts/profitability.png", "charts/asset_structure.png"):
            self.assertIn(img, html_text)
            self.assertTrue((sample / img).is_file())
        for token in ("186.00亿元", "18.60亿元", "33.00%", "14.42%", "52.98%", "112.9%", "50.30", "42.00", "82.1%", "9.23×", "1.38%"):
            self.assertIn(token, html_text, f"样例 HTML 缺少 {token}")
        self.assertIn("| 营业收入 | 186.00亿元 | +12.7% | 同比 |", md_text)
        self.assertGreater((sample / "sample_report.html").stat().st_size, 20000)
        self.assertIn("## 4. 估值与情景分析", md_text)

    def test_full_finance_pipeline_in_temp_dir(self):
        tmp = _tmpdir(self)
        work = tmp / "finance_work"
        work.mkdir()
        # 1) 提取
        data = fa_extract.extract_file(str(FIN / "assets" / "sample" / "annual_report_excerpt.md"))
        (work / "extracted.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # 2) 比率
        ratios = fa_ratios.compute_ratios(data)
        (work / "ratios.json").write_text(json.dumps(ratios, ensure_ascii=False), encoding="utf-8")
        # 3) 估值
        val = fa_dcf.compute_valuation(_sample_dcf_input())
        (work / "valuation.json").write_text(json.dumps(val, ensure_ascii=False), encoding="utf-8")
        # 4) 渲染（无图表路径也应成功）
        out_html = work / "report.html"
        out_md = work / "report.md"
        fa_render.render(ratios, self.narrative, None, val, str(out_html), str(out_md), generated_at="2026-01-01")
        h = out_html.read_text(encoding="utf-8")
        self.assertIn("星河智造股份有限公司 2024 财务分析报告", h)
        self.assertIn("50.30", h)
        self.assertIn("82.1%", h)
        self.assertNotIn("{{", h)


if __name__ == "__main__":
    unittest.main(verbosity=2)

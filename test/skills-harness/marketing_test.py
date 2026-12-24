#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""marketing-plan 与 social-content 技能回归测试（离线，仅标准库）。

覆盖：
  - 技能资源契约：两支技能的 frontmatter/资源清单/SKILL.md 长度上限/引用文件长度/无平台残留/仅标准库脚本
  - marketing-plan/scripts/plan_calc.py：funnel 正反向与校验；allocate 预算分配、取整对账、
    cpm/cpc/cpa/reach/fixed 模型、情景、毛利与回本预警、输入校验；CLI --help/--json/--out/路径安全
  - social-content/scripts/copy_lint.py：标题/正文硬限制与建议区间、话题计数、CTA、Markdown 残留、
    疑似绝对化词、平台专属提醒、草稿解析；CLI --json/--strict/--input -/错误退出码

运行：
  python3 -m unittest discover -s test/skills-harness -p 'marketing_test.py' -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.dont_write_bytecode = True  # 导入技能脚本时不在技能目录生成 __pycache__

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
MARKETING_DIR = SKILLS / "marketing-plan"
SOCIAL_DIR = SKILLS / "social-content"
PLAN_CALC = MARKETING_DIR / "scripts" / "plan_calc.py"
COPY_LINT = SOCIAL_DIR / "scripts" / "copy_lint.py"


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PLAN = _load_module("marketing_plan_calc_under_test", PLAN_CALC)
LINT = _load_module("social_copy_lint_under_test", COPY_LINT)


def run_cmd(script: Path, args: list[str], cwd: Path, stdin_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd),
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_env(),
        timeout=60,
    )


# ===========================================================================
# 1. 资源契约与静态检查
# ===========================================================================

EXPECTED = {
    "marketing-plan": {
        "skill_chars": (8000, 14000),
        "references": {
            "references/planning-methodology.md",
            "references/hotspot-guide.md",
            "references/image-methodology.md",
            "references/output-format.md",
            "references/pricing-psychology-brief.md",
        },
        "scripts": {"scripts/plan_calc.py"},
    },
    "social-content": {
        "skill_chars": (8000, 13000),
        "references": {
            "references/platform-playbooks.md",
            "references/hook-formulas.md",
            "references/calendar-templates.md",
            "references/optimization-guide.md",
            "references/quality-and-compliance.md",
        },
        "scripts": {"scripts/copy_lint.py"},
    },
}


def parse_frontmatter_minimal(text: str) -> tuple[str, list[tuple[str, str]], str]:
    """不依赖 PyYAML 的轻量解析：取 frontmatter、resources 映射与 description 拼接文本。"""
    m = re.match(r"^---\r?\n(.*?)\r?\n---\s*\r?\n", text, re.S)
    if not m:
        raise AssertionError("SKILL.md 缺少合法 frontmatter")
    fm = m.group(1)
    dm = re.search(r"^description:\s*>?-?\s*\r?\n((?:[ \t]+.*\r?\n?)+)", fm, re.M)
    if not dm:
        raise AssertionError("frontmatter 缺少 description")
    desc = re.sub(r"\s+", " ", " ".join(line.strip() for line in dm.group(1).splitlines())).strip()
    rm = re.search(r"^    resources:\s*\r?\n((?:[ \t]+.*\r?\n?)+)", fm, re.M)
    resources: list[tuple[str, str]] = []
    if rm:
        for line in rm.group(1).splitlines():
            em = re.match(r"^\s{6}([^\s:]+):\s*(.*\S)\s*$", line)
            if em:
                resources.append((em.group(1), em.group(2)))
    return fm, resources, desc


class ResourceContractTest(unittest.TestCase):
    """静态校验两支技能的打包契约（不重复 tooling/skills.py 的完整 YAML 校验，只覆盖关键不变量）。"""

    def test_frontmatter_and_resources(self):
        for sid, cfg in EXPECTED.items():
            with self.subTest(skill=sid):
                d = SKILLS / sid
                text = (d / "SKILL.md").read_text(encoding="utf-8")
                fm, resources, desc = parse_frontmatter_minimal(text)
                self.assertRegex(fm, rf"(?m)^name:\s*{re.escape(sid)}\s*$")
                self.assertRegex(fm, r"(?m)^  guncat:\s*$")
                self.assertRegex(fm, r"(?m)^    category:\s*writing\s*$")
                self.assertRegex(fm, r"(?m)^    interactive:\s*false\s*$")
                self.assertGreaterEqual(len(desc), 80, "description 建议 80–220 字符")
                self.assertLessEqual(len(desc), 220, "description 建议 80–220 字符")
                keys = [k for k, _ in resources]
                self.assertEqual(len(keys), len(set(keys)), "resources 路径重复")
                for key, desc_text in resources:
                    self.assertTrue(desc_text.strip(), f"{key} 缺少用途说明")
                    self.assertTrue((d / key).is_file(), f"resources 列出的文件不存在: {key}")
                actual = {
                    p.relative_to(d).as_posix()
                    for p in d.rglob("*")
                    if p.is_file() and p.relative_to(d).as_posix() != "SKILL.md"
                }
                self.assertEqual(set(keys), actual, "resources 必须登记全部文件且不能多列")
                self.assertEqual(actual, cfg["references"] | cfg["scripts"])
                for p in d.rglob("*"):
                    self.assertNotIn(p.name, {"__pycache__", ".DS_Store", "Thumbs.db"}, f"垃圾文件: {p}")
                    self.assertNotIn(p.suffix, {".pyc", ".pyo"}, f"缓存文件: {p}")

    def test_skill_and_reference_lengths(self):
        for sid, cfg in EXPECTED.items():
            with self.subTest(skill=sid):
                d = SKILLS / sid
                text = (d / "SKILL.md").read_text(encoding="utf-8")
                lo, hi = cfg["skill_chars"]
                self.assertGreaterEqual(len(text), lo, f"SKILL.md 应不少于 {lo} 字符")
                self.assertLessEqual(len(text), hi, f"SKILL.md 应不超过 {hi} 字符")
                for rel in cfg["references"]:
                    ref = (d / rel).read_text(encoding="utf-8")
                    self.assertGreaterEqual(len(ref), 1500, f"{rel} 内容过短")
                    self.assertLessEqual(len(ref), 20000, f"{rel} 超过 20,000 字符建议上限")
                    self.assertGreaterEqual(len(re.findall(r"^#{1,3} ", ref, re.M)), 2, f"{rel} 缺少结构化标题")

    def test_no_platform_residue(self):
        banned = [
            ("search_web", re.compile(r"search_web")),
            ("transform_file", re.compile(r"transform_file")),
            ("run_js", re.compile(r"run_js")),
            ("lark-cli", re.compile(r"lark-cli")),
            ("dws", re.compile(r"\bdws\b")),
            ("飞书", re.compile(r"飞书")),
            ("Lark", re.compile(r"Lark")),
            ("钉钉", re.compile(r"钉钉")),
            ("__MACOSX", re.compile(r"__MACOSX")),
        ]
        for sid in EXPECTED:
            for p in sorted((SKILLS / sid).rglob("*")):
                if p.suffix not in {".md", ".py"}:
                    continue
                text = p.read_text(encoding="utf-8")
                for label, pat in banned:
                    self.assertIsNone(pat.search(text), f"{p.relative_to(SKILLS)} 含平台残留/旧工具名: {label}")

    def test_scripts_stdlib_only_and_help(self):
        allowed_imports = {"__future__", "argparse", "json", "math", "sys", "pathlib", "re"}
        for script in (PLAN_CALC, COPY_LINT):
            with self.subTest(script=script.name):
                src = script.read_text(encoding="utf-8")
                compile(src, str(script), "exec")
                imports = set(re.findall(r"^(?:from\s+(\w+)\s+import|import\s+(\w+))", src, re.M))
                flat = {a or b for a, b in imports}
                self.assertTrue(flat, "脚本应至少有导入")
                self.assertTrue(flat <= allowed_imports, f"{script.name} 导入了非标准库/未允许模块: {flat - allowed_imports}")
                self.assertIn("if __name__ == '__main__':", src)
                r = run_cmd(script, ["--help"], ROOT)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("usage:", r.stdout)
                self.assertIn(script.name, r.stdout)


# ===========================================================================
# 2. plan_calc.py：纯函数测试
# ===========================================================================

FUNNEL_FORWARD = {
    "budget": 200000,
    "cpm": 60,
    "ctr": 0.03,
    "cvr": 0.02,
    "aov": 299,
    "gross_margin": 0.6,
}


def base_plan() -> dict:
    return {
        "name": "Q3 新品上市整合传播",
        "unit": "元",
        "budget": 300000,
        "reserve_pct": 0.1,
        "gross_margin": 0.55,
        "channels": [
            {"name": "小红书种草", "share": 0.4, "model": "cpm", "cpm": 50, "ctr": 0.04, "cvr": 0.03, "aov": 199, "note": "KOC 铺量+搜索承接"},
            {"name": "信息流", "share": 0.35, "cpc": 1.2, "cvr": 0.025, "aov": 199},
            {"name": "达人内容", "share": 0.25, "cpa": 70, "aov": 199},
        ],
    }


class PlanCalcFunnelTest(unittest.TestCase):
    def test_forward_math(self):
        res = PLAN.compute_funnel(FUNNEL_FORWARD, direction="forward")
        self.assertTrue(res["ok"])
        m = res["metrics"]
        self.assertAlmostEqual(m["impressions"], 200000 / 60 * 1000, places=6)
        self.assertAlmostEqual(m["clicks"], 100000.0, places=6)
        self.assertAlmostEqual(m["orders"], 2000.0, places=6)
        self.assertAlmostEqual(m["revenue"], 598000.0, places=6)
        self.assertAlmostEqual(m["cost_per_order"], 100.0, places=6)
        self.assertAlmostEqual(m["roas"], 2.99, places=6)
        self.assertAlmostEqual(m["revenue_roi"], 1.99, places=6)
        self.assertAlmostEqual(m["gross_profit"], 358800.0, places=6)
        self.assertAlmostEqual(m["contribution"], 158800.0, places=6)
        self.assertAlmostEqual(m["profit_roi"], 0.794, places=6)
        self.assertAlmostEqual(m["break_even_roas"], 1 / 0.6, places=6)
        self.assertAlmostEqual(m["break_even_revenue"], 200000 / 0.6, places=6)
        self.assertAlmostEqual(m["max_cpa"], 179.4, places=6)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["inputs"]["gross_margin"], 0.6)

    def test_percent_strings_and_commas_equal_decimals(self):
        params = {"budget": "200,000", "cpm": "60", "ctr": "3%", "cvr": "2%", "aov": "299", "gross_margin": "60%"}
        res = PLAN.compute_funnel(params, direction="forward")
        self.assertAlmostEqual(res["metrics"]["revenue"], 598000.0, places=6)
        self.assertAlmostEqual(res["metrics"]["contribution"], 158800.0, places=6)
        self.assertEqual(res["inputs"]["ctr"], 0.03)
        self.assertEqual(res["inputs"]["cvr"], 0.02)
        self.assertEqual(res["inputs"]["gross_margin"], 0.6)

    def test_inverse_roundtrip(self):
        inv = PLAN.compute_funnel(
            {"target_revenue": 598000, "cpm": 60, "ctr": 0.03, "cvr": 0.02, "aov": 299, "gross_margin": 0.6},
            direction="inverse",
        )
        self.assertEqual(inv["direction"], "inverse")
        self.assertIsNone(inv["inputs"]["budget"])
        self.assertEqual(inv["inputs"]["target_revenue"], 598000)
        m = inv["metrics"]
        self.assertAlmostEqual(m["budget"], 200000.0, places=6)
        self.assertAlmostEqual(m["orders"], 2000.0, places=6)
        self.assertAlmostEqual(m["revenue"], 598000.0, places=6)
        self.assertAlmostEqual(m["roas"], 2.99, places=6)
        self.assertAlmostEqual(m["contribution"], 158800.0, places=6)
        fwd = PLAN.compute_funnel({**FUNNEL_FORWARD, "budget": m["budget"]}, direction="forward")
        self.assertAlmostEqual(fwd["metrics"]["revenue"], 598000.0, places=6)
        self.assertAlmostEqual(fwd["metrics"]["orders"], 2000.0, places=6)
        inv2 = PLAN.compute_funnel(
            {"target_revenue": 500000, "cpm": 45, "ctr": 0.025, "cvr": 0.018, "aov": 239, "gross_margin": 0.5},
            direction="inverse",
        )
        fwd2 = PLAN.compute_funnel(
            {"budget": inv2["metrics"]["budget"], "cpm": 45, "ctr": 0.025, "cvr": 0.018, "aov": 239, "gross_margin": 0.5},
            direction="forward",
        )
        self.assertAlmostEqual(fwd2["metrics"]["revenue"], 500000.0, places=5)

    def test_no_margin_only_revenue_roas(self):
        params = {k: v for k, v in FUNNEL_FORWARD.items() if k != "gross_margin"}
        res = PLAN.compute_funnel(params, direction="forward")
        m = res["metrics"]
        self.assertAlmostEqual(m["roas"], 2.99, places=6)
        self.assertIsNone(m["gross_profit"])
        self.assertIsNone(m["contribution"])
        self.assertIsNone(m["profit_roi"])
        self.assertIsNone(m["break_even_roas"])
        self.assertIsNone(m["max_cpa"])
        self.assertTrue(any("毛利率" in w for w in res["warnings"]))

    def test_negative_contribution_warns(self):
        params = {"budget": 100000, "cpm": 100, "ctr": 0.01, "cvr": 0.01, "aov": 100, "gross_margin": 0.3}
        res = PLAN.compute_funnel(params, direction="forward")
        m = res["metrics"]
        self.assertAlmostEqual(m["revenue"], 10000.0, places=6)
        self.assertAlmostEqual(m["gross_profit"], 3000.0, places=6)
        self.assertAlmostEqual(m["contribution"], -97000.0, places=6)
        self.assertTrue(any("营销贡献为负" in w for w in res["warnings"]))
        self.assertTrue(any("回本需收入" in w for w in res["warnings"]))

    def test_low_rates_and_tiny_orders_warn(self):
        res = PLAN.compute_funnel(
            {"budget": 1000, "cpm": 100, "ctr": 0.0001, "cvr": 0.0005, "aov": 100, "gross_margin": 0.5},
            direction="forward",
        )
        text = " ".join(res["warnings"])
        self.assertIn("CTR", text)
        self.assertIn("CVR", text)
        self.assertIn("不足 1 单", text)

    def test_invalid_inputs_raise_user_error(self):
        bad_cases = [
            ({**FUNNEL_FORWARD, "ctr": 3}, "0–1"),
            ({**FUNNEL_FORWARD, "cvr": 0}, "CVR"),
            ({**FUNNEL_FORWARD, "cpm": 0}, "CPM"),
            ({**FUNNEL_FORWARD, "aov": -10}, "AOV"),
            ({**FUNNEL_FORWARD, "gross_margin": 1.5}, "gross_margin"),
            ({**FUNNEL_FORWARD, "budget": "abc"}, "budget"),
        ]
        for params, needle in bad_cases:
            with self.subTest(params=params):
                with self.assertRaises(PLAN.UserError) as cm:
                    PLAN.compute_funnel(params, direction="forward")
                self.assertIn(needle, str(cm.exception))
        ok = PLAN.compute_funnel({**FUNNEL_FORWARD, "ctr": "3%"}, direction="forward")
        self.assertAlmostEqual(ok["metrics"]["revenue"], 598000.0, places=6)
        with self.assertRaises(PLAN.UserError):
            PLAN.compute_funnel({**FUNNEL_FORWARD, "target_revenue": 0}, direction="inverse")

    def test_ratio_and_scenario_parsers(self):
        self.assertEqual(PLAN.parse_ratio("3%", "x"), 0.03)
        self.assertEqual(PLAN.parse_ratio(" 2.5 % ", "x"), 0.025)
        self.assertEqual(PLAN.parse_ratio(0, "x", allow_zero=True), 0.0)
        self.assertAlmostEqual(PLAN.parse_number("1,234.5", "x"), 1234.5)
        self.assertEqual(PLAN.parse_scenarios(None), [("保守", 0.8), ("基准", 1.0), ("乐观", 1.2)])
        self.assertEqual(PLAN.parse_scenarios("0.75,1.0,1.25"), [("保守", 0.75), ("基准", 1.0), ("乐观", 1.25)])
        self.assertEqual(PLAN.parse_scenarios("保守=0.75,基准=1.0,乐观=1.25"), [("保守", 0.75), ("基准", 1.0), ("乐观", 1.25)])
        self.assertEqual(PLAN.parse_scenarios("0.9"), [("基准", 0.9)])
        self.assertEqual(PLAN.parse_scenarios("a=1,b=2")[0][0], "a")
        with self.assertRaises(PLAN.UserError):
            PLAN.parse_scenarios("a=1,a=2")
        with self.assertRaises(PLAN.UserError):
            PLAN.parse_scenarios("0.8,abc")
        with self.assertRaises(PLAN.UserError):
            PLAN.parse_scenarios("0.8,0")


class PlanCalcAllocateTest(unittest.TestCase):
    def test_base_plan_math_and_scenarios(self):
        res = PLAN.compute_allocation(base_plan())
        self.assertTrue(res["ok"])
        self.assertEqual(res["name"], "Q3 新品上市整合传播")
        self.assertEqual(res["unit"], "元")
        self.assertEqual(res["budget"], 300000.0)
        self.assertEqual(res["reserve"], 30000.0)
        self.assertEqual(res["working_budget"], 270000.0)
        rows = {c["name"]: c for c in res["channels"]}
        self.assertEqual([c["name"] for c in res["channels"]], ["小红书种草", "信息流", "达人内容"])
        self.assertEqual([c["spend"] for c in res["channels"]], [108000.0, 94500.0, 67500.0])
        self.assertEqual(sum(c["spend"] for c in res["channels"]), 270000.0)
        self.assertEqual(res["totals"]["spend_allocated"], 270000.0)
        self.assertEqual(rows["信息流"]["model"], "cpc")
        self.assertEqual(rows["达人内容"]["model"], "cpa")
        xhs = rows["小红书种草"]
        self.assertAlmostEqual(xhs["impressions"], 2160000.0, places=6)
        self.assertAlmostEqual(xhs["clicks"], 86400.0, places=6)
        self.assertAlmostEqual(xhs["orders"], 2592.0, places=6)
        self.assertAlmostEqual(xhs["revenue"], 515808.0, places=6)
        self.assertAlmostEqual(xhs["gross_profit"], 283694.4, places=6)
        self.assertAlmostEqual(xhs["contribution"], 175694.4, places=6)
        self.assertAlmostEqual(xhs["cost_per_order"], 108000 / 2592, places=6)
        self.assertAlmostEqual(xhs["roas"], 515808 / 108000, places=6)
        info = rows["信息流"]
        self.assertIsNone(info["impressions"])
        self.assertAlmostEqual(info["clicks"], 78750.0, places=6)
        self.assertAlmostEqual(info["orders"], 1968.75, places=6)
        self.assertAlmostEqual(info["revenue"], 391781.25, places=6)
        self.assertAlmostEqual(info["gross_profit"], 215479.6875, places=6)
        self.assertAlmostEqual(info["contribution"], 120979.6875, places=6)
        cpa = rows["达人内容"]
        self.assertIsNone(cpa["impressions"])
        self.assertIsNone(cpa["clicks"])
        self.assertAlmostEqual(cpa["orders"], 67500 / 70, places=6)
        self.assertAlmostEqual(cpa["revenue"], (67500 / 70) * 199, places=6)
        self.assertAlmostEqual(cpa["cost_per_order"], 70.0, places=6)
        t = res["totals"]
        self.assertAlmostEqual(t["impressions"], 2160000.0, places=6)
        self.assertAlmostEqual(t["clicks"], 165150.0, places=6)
        self.assertAlmostEqual(t["orders"], 5525.035714285714, places=5)
        self.assertAlmostEqual(t["revenue"], 1099482.107142857, places=5)
        self.assertAlmostEqual(t["gross_profit"], 604715.1589285714, places=5)
        self.assertAlmostEqual(t["contribution"], 334715.1589285714, places=5)
        self.assertAlmostEqual(t["roas"], 1099482.107142857 / 270000, places=6)
        self.assertAlmostEqual(t["cost_per_order"], 270000 / 5525.035714285714, places=6)
        self.assertAlmostEqual(t["profit_roi"], 334715.1589285714 / 270000, places=6)
        self.assertEqual([s["name"] for s in res["scenarios"]], ["保守", "基准", "乐观"])
        self.assertEqual([s["multiplier"] for s in res["scenarios"]], [0.8, 1.0, 1.2])
        base = res["scenarios"][1]
        self.assertAlmostEqual(base["orders"], t["orders"], places=6)
        self.assertAlmostEqual(base["revenue"], t["revenue"], places=6)
        cons = res["scenarios"][0]
        self.assertAlmostEqual(cons["orders"], t["orders"] * 0.8, places=6)
        self.assertAlmostEqual(cons["revenue"], t["revenue"] * 0.8, places=6)
        self.assertAlmostEqual(cons["gross_profit"], t["gross_profit"] * 0.8, places=6)
        self.assertAlmostEqual(cons["contribution"], t["gross_profit"] * 0.8 - 270000, places=6)
        self.assertAlmostEqual(cons["roas"], t["revenue"] * 0.8 / 270000, places=6)
        self.assertEqual(res["warnings"], [])

    def test_custom_scenarios(self):
        res = PLAN.compute_allocation(base_plan(), scenarios_spec="保守=0.75,基准=1.0,乐观=1.25")
        self.assertEqual([(s["name"], s["multiplier"]) for s in res["scenarios"]], [("保守", 0.75), ("基准", 1.0), ("乐观", 1.25)])
        self.assertAlmostEqual(res["scenarios"][0]["revenue"], res["totals"]["revenue"] * 0.75, places=5)
        self.assertAlmostEqual(res["scenarios"][2]["revenue"], res["totals"]["revenue"] * 1.25, places=5)
        self.assertAlmostEqual(res["scenarios"][2]["contribution"], res["totals"]["gross_profit"] * 1.25 - 270000, places=5)

    def test_mixed_models_reach_fixed_and_warnings(self):
        plan = {
            "name": "混合模型",
            "budget": 100000,
            "gross_margin": 0.6,
            "channels": [
                {"name": "内容制作", "share": 0.1, "model": "fixed"},
                {"name": "品牌曝光", "share": 0.2, "model": "reach", "cpm": 50},
                {"name": "达人转化", "share": 0.3, "model": "cpa", "cpa": 60, "aov": 100},
                {"name": "信息流", "share": 0.4, "model": "cpm", "cpm": 40, "ctr": 0.02, "cvr": 0.02, "aov": 100},
            ],
        }
        res = PLAN.compute_allocation(plan)
        rows = {c["name"]: c for c in res["channels"]}
        self.assertEqual([c["spend"] for c in res["channels"]], [10000.0, 20000.0, 30000.0, 40000.0])
        fixed = rows["内容制作"]
        self.assertIsNone(fixed["impressions"])
        self.assertIsNone(fixed["revenue"])
        self.assertIsNone(fixed["contribution"])
        reach = rows["品牌曝光"]
        self.assertAlmostEqual(reach["impressions"], 400000.0, places=6)
        self.assertIsNone(reach["clicks"])
        self.assertIsNone(reach["revenue"])
        self.assertIsNone(reach["contribution"])
        cpa = rows["达人转化"]
        self.assertAlmostEqual(cpa["orders"], 500.0, places=6)
        self.assertAlmostEqual(cpa["revenue"], 50000.0, places=6)
        self.assertAlmostEqual(cpa["gross_profit"], 30000.0, places=6)
        self.assertAlmostEqual(cpa["contribution"], 0.0, places=6)
        cpm = rows["信息流"]
        self.assertAlmostEqual(cpm["impressions"], 1000000.0, places=6)
        self.assertAlmostEqual(cpm["clicks"], 20000.0, places=6)
        self.assertAlmostEqual(cpm["orders"], 400.0, places=6)
        self.assertAlmostEqual(cpm["revenue"], 40000.0, places=6)
        self.assertAlmostEqual(cpm["contribution"], -16000.0, places=6)
        t = res["totals"]
        self.assertAlmostEqual(t["impressions"], 1400000.0, places=6)
        self.assertAlmostEqual(t["clicks"], 20000.0, places=6)
        self.assertAlmostEqual(t["orders"], 900.0, places=6)
        self.assertAlmostEqual(t["revenue"], 90000.0, places=6)
        self.assertAlmostEqual(t["gross_profit"], 54000.0, places=6)
        self.assertAlmostEqual(t["contribution"], -46000.0, places=6)
        self.assertAlmostEqual(t["roas"], 0.9, places=6)
        self.assertAlmostEqual(t["cost_per_order"], 100000 / 900, places=6)
        self.assertAlmostEqual(t["profit_roi"], -0.46, places=6)
        warn = " ".join(res["warnings"])
        self.assertIn("单渠道回本预警", warn)
        self.assertIn("信息流", warn)
        self.assertIn("整体营销贡献为负", warn)
        self.assertIn("整体收入 ROAS", warn)
        self.assertNotIn("没有可归因收入", warn)
        self.assertEqual(res["reserve"], 0.0)
        self.assertEqual(res["working_budget"], 100000.0)

    def test_rounding_reconciles_to_the_cent(self):
        plan = {
            "budget": 100,
            "reserve_pct": 0.07,
            "channels": [
                {"name": "A", "share": 0.333, "model": "fixed"},
                {"name": "B", "share": 0.333, "model": "fixed"},
                {"name": "C", "share": 0.333, "model": "fixed"},
            ],
        }
        res = PLAN.compute_allocation(plan)
        spends = [c["spend"] for c in res["channels"]]
        self.assertEqual(res["working_budget"], 93.0)
        self.assertEqual(res["reserve"], 7.0)
        self.assertEqual(spends, [31.06, 30.97, 30.97])
        self.assertEqual(sum(Decimal(str(x)) for x in spends), Decimal("93.00"))
        self.assertEqual(Decimal(str(res["reserve"])) + sum(Decimal(str(x)) for x in spends), Decimal("100.00"))
        self.assertEqual(res["totals"]["spend_allocated"], 93.0)
        self.assertTrue(any("没有可归因收入" in w for w in res["warnings"]))
        self.assertIsNone(res["totals"]["revenue"])
        self.assertIsNone(res["totals"]["orders"])
        self.assertIsNone(res["totals"]["roas"])
        for s in res["scenarios"]:
            self.assertIsNone(s["revenue"])
            self.assertIsNone(s["roas"])

    def test_missing_margin_and_partial_margin(self):
        plan = base_plan()
        plan.pop("gross_margin")
        res = PLAN.compute_allocation(plan)
        self.assertIsNone(res["channels"][0]["gross_profit"])
        self.assertIsNone(res["totals"]["gross_profit"])
        self.assertIsNone(res["totals"]["contribution"])
        self.assertIsNone(res["totals"]["profit_roi"])
        self.assertAlmostEqual(res["totals"]["roas"], 1099482.107142857 / 270000, places=6)
        self.assertTrue(any("gross_margin" in w for w in res["warnings"]))
        self.assertTrue(all(s["gross_profit"] is None for s in res["scenarios"]))
        self.assertIsNotNone(res["scenarios"][0]["roas"])
        plan2 = base_plan()
        plan2.pop("gross_margin")
        plan2["channels"][0]["gross_margin"] = 0.6
        res2 = PLAN.compute_allocation(plan2)
        self.assertAlmostEqual(res2["channels"][0]["gross_profit"], 515808 * 0.6, places=5)
        self.assertIsNone(res2["channels"][1]["gross_profit"])
        self.assertIsNone(res2["totals"]["gross_profit"])
        self.assertIsNone(res2["totals"]["contribution"])
        self.assertTrue(any("gross_margin" in w for w in res2["warnings"]))

    def test_no_revenue_channels(self):
        plan = {
            "budget": 10000,
            "channels": [
                {"name": "固定投入", "share": 0.5, "model": "fixed"},
                {"name": "曝光", "share": 0.5, "model": "reach", "cpm": 20},
            ],
        }
        res = PLAN.compute_allocation(plan)
        self.assertTrue(res["ok"])
        self.assertEqual(res["name"], "渠道组合")
        self.assertAlmostEqual(res["channels"][1]["impressions"], 250000.0, places=6)
        t = res["totals"]
        self.assertIsNone(t["orders"])
        self.assertIsNone(t["revenue"])
        self.assertIsNone(t["roas"])
        self.assertIsNone(t["cost_per_order"])
        self.assertIsNone(t["gross_profit"])
        self.assertIsNone(t["contribution"])
        self.assertTrue(any("没有可归因收入" in w for w in res["warnings"]))
        self.assertTrue(all(s["revenue"] is None and s["roas"] is None for s in res["scenarios"]))

    def test_validation_errors(self):
        def expect(plan, needle, scenarios=None):
            with self.assertRaises(PLAN.UserError) as cm:
                PLAN.compute_allocation(plan, scenarios_spec=scenarios)
            self.assertIn(needle, str(cm.exception))

        expect([], "JSON 对象")
        expect({"channels": []}, "budget")
        expect({"budget": -1, "channels": [{"name": "A", "share": 1, "model": "fixed"}]}, "budget")
        expect({"budget": 1000, "channels": []}, "channels")
        expect({"budget": 1000, "reserve_pct": 1, "channels": [{"name": "A", "share": 1, "model": "fixed"}]}, "reserve_pct")
        expect({"budget": 1000, "reserve_pct": 1.2, "channels": [{"name": "A", "share": 1, "model": "fixed"}]}, "reserve_pct")
        expect({"budget": 1000, "gross_margin": 1.2, "channels": [{"name": "A", "share": 1, "model": "fixed"}]}, "gross_margin")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 0.5, "model": "fixed"}, {"name": "B", "share": 0.4, "model": "fixed"}]}, "合计")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 0.6, "model": "fixed"}, {"name": "B", "share": 0.5, "model": "fixed"}]}, "合计")
        expect({"budget": 1000, "channels": [{"name": "", "share": 1, "model": "fixed"}]}, "name")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 0, "model": "fixed"}]}, "share")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1.2, "model": "fixed"}]}, "share")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1}]}, "缺少成本参数")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "cpm": 10, "cpc": 1, "ctr": 0.1, "cvr": 0.1, "aov": 10}]}, "同时给了")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "model": "video", "cpm": 10}]}, "model 非法")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "model": "cpa", "cpa": 10}]}, "aov")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "model": "cpc", "cpc": 1, "aov": 10}]}, "cvr")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "model": "cpm", "cpm": 10, "ctr": 5, "cvr": 0.1, "aov": 10}]}, "0–1")
        expect({"budget": 1000, "channels": [{"name": "A", "share": 1, "model": "reach"}]}, "cpm")
        expect(base_plan(), "情景", scenarios="a=1,a=2")
        expect(base_plan(), "情景", scenarios="x=abc")

    def test_channel_gross_margin_override(self):
        plan = base_plan()
        plan["channels"][0]["gross_margin"] = 0.8
        res = PLAN.compute_allocation(plan)
        self.assertAlmostEqual(res["channels"][0]["gross_profit"], 515808 * 0.8, places=6)
        self.assertAlmostEqual(res["channels"][1]["gross_profit"], 391781.25 * 0.55, places=6)
        expected_gp = 515808 * 0.8 + 391781.25 * 0.55 + (67500 / 70) * 199 * 0.55
        self.assertAlmostEqual(res["totals"]["gross_profit"], expected_gp, places=5)
        self.assertAlmostEqual(res["totals"]["contribution"], expected_gp - 270000, places=5)


# ===========================================================================
# 3. plan_calc.py：CLI 测试
# ===========================================================================

class PlanCalcCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="plan_calc_test_")
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write_plan(self, plan: dict | None = None, name: str = "plan.json") -> Path:
        p = self.tmp / name
        p.write_text(json.dumps(plan if plan is not None else base_plan(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def test_help_outputs(self):
        r = run_cmd(PLAN_CALC, ["funnel", "--help"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--target-revenue", r.stdout)
        self.assertIn("--gross-margin", r.stdout)
        r2 = run_cmd(PLAN_CALC, ["allocate", "--help"], self.tmp)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("--plan", r2.stdout)
        self.assertIn("--scenarios", r2.stdout)
        self.assertIn("model", r2.stdout)

    def test_funnel_cli_forward_inverse_and_json(self):
        args = ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299", "--gross-margin", "0.6", "--format", "json"]
        r = run_cmd(PLAN_CALC, args, self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["mode"], "funnel")
        self.assertEqual(data["unit"], "元")
        self.assertAlmostEqual(data["metrics"]["revenue"], 598000.0, places=4)
        self.assertAlmostEqual(data["metrics"]["contribution"], 158800.0, places=4)
        self.assertEqual(data["warnings"], [])
        args_pct = ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "3%", "--cvr", "2%", "--aov", "299", "--gross-margin", "60%", "--format", "json"]
        rp = run_cmd(PLAN_CALC, args_pct, self.tmp)
        self.assertEqual(rp.returncode, 0, rp.stderr)
        self.assertAlmostEqual(json.loads(rp.stdout)["metrics"]["revenue"], 598000.0, places=4)
        rinv = run_cmd(PLAN_CALC, ["funnel", "--target-revenue", "598000", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299", "--gross-margin", "0.6", "--format", "json"], self.tmp)
        self.assertEqual(rinv.returncode, 0, rinv.stderr)
        dinv = json.loads(rinv.stdout)
        self.assertEqual(dinv["direction"], "inverse")
        self.assertAlmostEqual(dinv["metrics"]["budget"], 200000.0, places=4)
        rmd = run_cmd(PLAN_CALC, ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299", "--gross-margin", "0.6"], self.tmp)
        self.assertEqual(rmd.returncode, 0, rmd.stderr)
        self.assertIn("# 营销测算", rmd.stdout)
        self.assertIn("订单量", rmd.stdout)
        self.assertIn("598,000.00", rmd.stdout)
        self.assertIn("回本 ROAS", rmd.stdout)

    def test_funnel_cli_errors(self):
        r = run_cmd(PLAN_CALC, ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "3", "--cvr", "0.02", "--aov", "299"], self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout.strip(), "")
        self.assertIn("错误：", r.stderr)
        self.assertIn("CTR", r.stderr)
        self.assertIn("0–1", r.stderr)
        r2 = run_cmd(PLAN_CALC, ["funnel", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299"], self.tmp)
        self.assertEqual(r2.returncode, 2)
        r3 = run_cmd(PLAN_CALC, ["funnel", "--budget", "1", "--target-revenue", "1", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299"], self.tmp)
        self.assertEqual(r3.returncode, 2)
        r4 = run_cmd(PLAN_CALC, ["funnel", "--budget", "abc", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299"], self.tmp)
        self.assertEqual(r4.returncode, 2)
        self.assertIn("budget", r4.stderr)

    def test_allocate_cli_json_scenarios_and_stdin(self):
        self._write_plan()
        r = run_cmd(PLAN_CALC, ["allocate", "--plan", "plan.json", "--format", "json", "--scenarios", "保守=0.75,基准=1.0,乐观=1.25"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["mode"], "allocate")
        self.assertEqual([s["multiplier"] for s in d["scenarios"]], [0.75, 1.0, 1.25])
        self.assertAlmostEqual(d["totals"]["revenue"], 1099482.107143, places=3)
        self.assertEqual(d["budget"], 300000.0)
        self.assertEqual([c["spend"] for c in d["channels"]], [108000.0, 94500.0, 67500.0])
        self.assertEqual(d["warnings"], [])
        raw = (self.tmp / "plan.json").read_text(encoding="utf-8")
        r2 = run_cmd(PLAN_CALC, ["allocate", "--plan", "-", "--format", "json"], self.tmp, stdin_text=raw)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertAlmostEqual(d2["totals"]["revenue"], d["totals"]["revenue"], places=4)
        r3 = run_cmd(PLAN_CALC, ["allocate", "--plan", "plan.json"], self.tmp)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        for needle in ["## 一、预算分配", "## 二、效果预估", "## 三、情景测算", "预备金", "小红书种草", "1,099,482.11"]:
            self.assertIn(needle, r3.stdout)

    def test_allocate_cli_out_safe_and_nested(self):
        self._write_plan()
        r = run_cmd(PLAN_CALC, ["allocate", "--plan", "plan.json", "--out", "out/budget-table.md"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = self.tmp / "out" / "budget-table.md"
        self.assertTrue(out.is_file())
        text = out.read_text(encoding="utf-8")
        self.assertIn("# 营销预算与效果测算", text)
        self.assertIn("300,000.00", text)
        self.assertIn("已写入：out/budget-table.md", r.stdout)
        rj = run_cmd(PLAN_CALC, ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299", "--gross-margin", "0.6", "--format", "json", "--out", "deep/dir/funnel.json"], self.tmp)
        self.assertEqual(rj.returncode, 0, rj.stderr)
        fj = self.tmp / "deep" / "dir" / "funnel.json"
        self.assertTrue(fj.is_file())
        self.assertAlmostEqual(json.loads(fj.read_text(encoding="utf-8"))["metrics"]["revenue"], 598000.0, places=4)

    def test_allocate_cli_out_rejects_escape(self):
        self._write_plan()
        r = run_cmd(PLAN_CALC, ["allocate", "--plan", "plan.json", "--out", "../escape.md"], self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("错误：", r.stderr)
        self.assertIn("..", r.stderr)
        self.assertFalse((self.tmp.parent / "escape.md").exists())
        abs_target = str(self.tmp / "abs-out.md")
        r2 = run_cmd(PLAN_CALC, ["allocate", "--plan", "plan.json", "--out", abs_target], self.tmp)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("绝对路径", r2.stderr)
        self.assertFalse((self.tmp / "abs-out.md").exists())
        self.assertFalse((self.tmp.parent / "escape.md").exists())

    def test_allocate_cli_errors(self):
        r = run_cmd(PLAN_CALC, ["allocate", "--plan", "missing.json"], self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("找不到 plan 文件", r.stderr)
        (self.tmp / "bad.json").write_text("{not json", encoding="utf-8")
        r2 = run_cmd(PLAN_CALC, ["allocate", "--plan", "bad.json"], self.tmp)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("不是有效 JSON", r2.stderr)
        bad = base_plan()
        bad["channels"][0]["share"] = 0.5
        self._write_plan(bad, "bad_plan.json")
        r3 = run_cmd(PLAN_CALC, ["allocate", "--plan", "bad_plan.json"], self.tmp)
        self.assertEqual(r3.returncode, 2)
        self.assertIn("错误：", r3.stderr)
        self.assertIn("合计", r3.stderr)
        self.assertIn("1.0", r3.stderr)
        r4 = run_cmd(PLAN_CALC, ["allocate"], self.tmp)
        self.assertEqual(r4.returncode, 2)

    def test_utf8_output(self):
        r = run_cmd(PLAN_CALC, ["funnel", "--budget", "200000", "--cpm", "60", "--ctr", "0.03", "--cvr", "0.02", "--aov", "299", "--gross-margin", "0.6"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("营销测算", r.stdout)
        self.assertNotIn("\ufffd", r.stdout)


# ===========================================================================
# 4. copy_lint.py：纯函数测试
# ===========================================================================

GOOD_TITLE = "3 个复盘模板，下班前 10 分钟搞定"
GOOD_BODY = "\n".join([
    "每次复盘都写成流水账？分享 3 个我们团队在用的模板：",
    "1. 结果对照：目标、实际、差距，各写一行，不写感想。比如目标是周会 60 分钟，实际 75 分钟，差距多出的 15 分钟。",
    "2. 原因归因：只留 3 个可控原因，别把大环境写进去。能改的写清楚，改不了的别浪费时间。",
    "3. 下周动作：每条例都带负责人和截止时间，没有认领的动作直接删掉。",
    "我用下来的变化：周会从 1 小时缩到 25 分钟，重点是第三栏终于有人认领。",
    "还有一个细节：复盘放在周五下午，不要拖到周一，记忆还热的时候写最省时间。",
    "收藏这 3 个格式，下次周会前直接套。你们团队复盘最容易卡在哪一步？评论区聊聊。",
    "#职场干货 #复盘模板 #工作效率",
])


def status_of(report: dict, cid: str):
    for c in report["checks"]:
        if c["id"] == cid:
            return c["status"]
    return None


class CopyLintPureTest(unittest.TestCase):
    def test_fixture_shape(self):
        self.assertEqual(len(GOOD_TITLE), 19)
        self.assertGreaterEqual(len(GOOD_BODY), 300)
        self.assertLessEqual(len(GOOD_BODY), 800)

    def test_hashtag_counting(self):
        self.assertEqual(LINT.count_hashtags("#职场干货 #复盘模板 #工作效率", "plain"), ["职场干货", "复盘模板", "工作效率"])
        self.assertEqual(LINT.count_hashtags("正文 #AI效率# #职场干货# 结束", "wrapped"), ["AI效率", "职场干货"])
        self.assertEqual(LINT.count_hashtags("#AI效率 #职场干货", "wrapped"), [])
        self.assertEqual(LINT.count_hashtags("#AI效率# 和 #话题[话题]# 以及 #普通", "plain"), ["AI效率", "话题[话题]", "普通"])
        self.assertEqual(LINT.count_hashtags("没有标签", "plain"), [])

    def test_parse_draft(self):
        title, body = LINT.parse_draft("xhs", "# " + GOOD_TITLE + "\n\n" + GOOD_BODY + "\n", None, None)
        self.assertEqual(title, GOOD_TITLE)
        self.assertEqual(body, GOOD_BODY)
        title, body = LINT.parse_draft("wechat", "标题：" + GOOD_TITLE + "\n" + GOOD_BODY, None, None)
        self.assertEqual(title, GOOD_TITLE)
        self.assertEqual(body, GOOD_BODY)
        title, body = LINT.parse_draft("weibo", "# 看似标题\n正文 #话题#", None, None)
        self.assertIsNone(title)
        self.assertIn("# 看似标题", body)
        title, body = LINT.parse_draft("xhs", "纯正文一行\n第二行", "给定标题", None)
        self.assertEqual(title, "给定标题")
        self.assertEqual(body, "纯正文一行\n第二行")
        title, body = LINT.parse_draft("xhs", "只有正文没有标题", None, None)
        self.assertIsNone(title)
        self.assertEqual(body, "只有正文没有标题")
        title, body = LINT.parse_draft("xhs", None, GOOD_TITLE, "直接正文")
        self.assertEqual((title, body), (GOOD_TITLE, "直接正文"))
        title, body = LINT.parse_draft("moments", "  今天的小发现\r\n第二行  ", None, None)
        self.assertIsNone(title)
        self.assertEqual(body, "  今天的小发现\n第二行  ")
        with self.assertRaises(LINT.UserError):
            LINT.parse_draft("weibo", "正文", "微博没有标题", None)
        with self.assertRaises(LINT.UserError):
            LINT.parse_draft("xhs", "正文", None, "又给正文")
        with self.assertRaises(LINT.UserError):
            LINT.parse_draft("xhs", None, None, None)

    def test_xhs_valid_copy_passes_all(self):
        report = LINT.lint_copy("xhs", GOOD_TITLE, GOOD_BODY)
        self.assertEqual(report["platform"], "xhs")
        self.assertEqual(report["label"], "小红书")
        self.assertTrue(report["ok"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        for cid in ["title.length", "body.length", "hashtags.count", "cta", "markdown.artifacts", "banned.words"]:
            self.assertEqual(status_of(report, cid), "PASS", cid)
        st = report["stats"]
        self.assertEqual(st["title_chars"], 19)
        self.assertEqual(st["body_chars"], len(GOOD_BODY))
        self.assertEqual(st["hashtags"], 3)
        self.assertTrue(st["cta_detected"])
        self.assertEqual(st["banned_terms"], [])
        self.assertEqual(st["markdown_artifacts"], [])
        empty = LINT.lint_copy("xhs", "", "  ")
        self.assertFalse(empty["ok"])
        self.assertEqual(status_of(empty, "title.missing"), "ERROR")
        self.assertEqual(status_of(empty, "body.missing"), "ERROR")

    def test_xhs_hard_limits(self):
        too_long_title = LINT.lint_copy("xhs", "标" * 21, GOOD_BODY)
        self.assertFalse(too_long_title["ok"])
        self.assertEqual(status_of(too_long_title, "title.length"), "ERROR")
        self.assertTrue(any("20" in m for m in too_long_title["errors"]))
        too_long_body = LINT.lint_copy("xhs", GOOD_TITLE, "字" * 1001 + " 收藏 #职场干货 #复盘模板 #工作效率")
        self.assertFalse(too_long_body["ok"])
        self.assertEqual(status_of(too_long_body, "body.length"), "ERROR")
        self.assertEqual(status_of(too_long_body, "cta"), "PASS")
        self.assertEqual(status_of(too_long_body, "hashtags.count"), "PASS")
        missing_title = LINT.lint_copy("xhs", None, GOOD_BODY)
        self.assertFalse(missing_title["ok"])
        self.assertEqual(status_of(missing_title, "title.missing"), "ERROR")
        short = LINT.lint_copy("xhs", GOOD_TITLE, "这是一段偏短的正文，但至少有清晰信息和行动引导，收藏起来吧。 #职场干货 #复盘模板 #工作效率")
        self.assertTrue(short["ok"])
        self.assertEqual(status_of(short, "body.advice"), "WARN")

    def test_weibo_rules(self):
        body = "观点" * 80 + "？ #AI效率# #职场干货#"
        report = LINT.lint_copy("weibo", None, body)
        self.assertTrue(report["ok"])
        self.assertEqual(status_of(report, "hashtags.count"), "PASS")
        self.assertEqual(status_of(report, "cta"), "PASS")
        self.assertEqual(status_of(report, "platform.weibo.fold"), "WARN")
        self.assertIn("140", " ".join(report["warnings"]))
        self.assertEqual(report["stats"]["hashtags"], 2)
        over = LINT.lint_copy("weibo", None, "字" * 2001 + " #话题# 留言")
        self.assertFalse(over["ok"])
        self.assertEqual(status_of(over, "body.length"), "ERROR")
        wrong_tags = LINT.lint_copy("weibo", None, "这是一条微博正文，用来测试话题标签格式是否正确，你觉得呢？ #AI效率 #职场干货")
        self.assertTrue(wrong_tags["ok"])
        self.assertEqual(status_of(wrong_tags, "hashtags.count"), "WARN")
        self.assertIn("成对", " ".join(wrong_tags["warnings"]))
        self.assertEqual(wrong_tags["stats"]["hashtags"], 0)
        unsupported = LINT.lint_copy("weibo", "不该有标题", body)
        self.assertFalse(unsupported["ok"])
        self.assertEqual(status_of(unsupported, "title.unsupported"), "ERROR")

    def test_wechat_rules(self):
        title_26 = "标" * 26
        report = LINT.lint_copy("wechat", title_26, "内" * 1600 + " 欢迎留言")
        self.assertTrue(report["ok"])
        self.assertEqual(status_of(report, "title.length"), "WARN")
        self.assertEqual(status_of(report, "body.length"), "PASS")
        self.assertIsNone(status_of(report, "hashtags.count"))
        self.assertEqual(status_of(report, "cta"), "PASS")
        hard_title = LINT.lint_copy("wechat", "标" * 65, "内" * 1600 + " 欢迎留言")
        self.assertFalse(hard_title["ok"])
        self.assertEqual(status_of(hard_title, "title.length"), "ERROR")
        long_body = LINT.lint_copy("wechat", "标题" * 10, "内" * 3200 + " 欢迎留言")
        self.assertTrue(long_body["ok"], "正文超 3000 是本技能范围提示，不是平台硬错误")
        self.assertEqual(status_of(long_body, "body.advice"), "WARN")
        self.assertEqual(status_of(long_body, "body.scope"), "WARN")
        self.assertIn("3000", " ".join(long_body["warnings"]))
        short = LINT.lint_copy("wechat", "标题" * 10, "太短的公众号正文")
        self.assertTrue(short["ok"])
        self.assertEqual(status_of(short, "body.advice"), "WARN")

    def test_moments_rules(self):
        seven = "\n".join(f"第{i}行内容，记录今天的一个小发现与一点真实感受。" for i in range(1, 8))
        report = LINT.lint_copy("moments", None, seven)
        self.assertTrue(report["ok"])
        self.assertEqual(status_of(report, "platform.moments.lines"), "WARN")
        self.assertIsNone(status_of(report, "cta"))
        self.assertIsNone(status_of(report, "hashtags.count"))
        ok = LINT.lint_copy("moments", None, "今天复盘会只开了 25 分钟，比上周少了一半。\n有时候效率不是靠加班，是靠把话说短。")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["warnings"], [])
        with self.assertRaises(LINT.UserError):
            LINT.parse_draft("moments", "正文", "标题", None)
        fold = LINT.lint_copy("moments", None, "字" * 150)
        self.assertTrue(fold["ok"])
        self.assertEqual(status_of(fold, "body.advice"), "WARN")
        self.assertEqual(status_of(fold, "platform.moments.fold"), "WARN")

    def test_douyin_and_bilibili_and_x_rules(self):
        dy = LINT.lint_copy("douyin", "标" * 60, "口" * 150 + " 评论区告诉我 #职场干货 #口播")
        self.assertTrue(dy["ok"])
        self.assertEqual(status_of(dy, "title.length"), "WARN")
        self.assertEqual(status_of(dy, "body.length"), "PASS")
        self.assertEqual(status_of(dy, "hashtags.count"), "PASS")
        self.assertEqual(status_of(dy, "cta"), "PASS")
        dy_short_title = LINT.lint_copy("douyin", "标" * 7, "口" * 150 + " 评论区告诉我 #职场干货 #口播")
        self.assertTrue(dy_short_title["ok"])
        self.assertEqual(status_of(dy_short_title, "title.length"), "WARN")
        dy_bad = LINT.lint_copy("douyin", "标" * 10, "口" * 150)
        self.assertTrue(dy_bad["ok"])
        self.assertEqual(status_of(dy_bad, "hashtags.count"), "WARN")
        self.assertEqual(status_of(dy_bad, "cta"), "WARN")
        bili_body = "简介" * 100 + " 欢迎评论，觉得有用就收藏，关注看下期。"
        bili = LINT.lint_copy("bilibili", "标" * 81, bili_body)
        self.assertFalse(bili["ok"])
        self.assertEqual(status_of(bili, "title.length"), "ERROR")
        self.assertEqual(status_of(bili, "hashtags.count"), "WARN")
        bili_ok = LINT.lint_copy("bilibili", "三个复盘模板打工人十分钟搞定啊", bili_body + "\n#知识分享 #职场 #效率")
        self.assertTrue(bili_ok["ok"])
        self.assertEqual(status_of(bili_ok, "title.length"), "PASS")
        self.assertEqual(status_of(bili_ok, "hashtags.count"), "PASS")
        self.assertEqual(status_of(bili_ok, "cta"), "PASS")
        x_over = LINT.lint_copy("x", None, "字" * 281)
        self.assertFalse(x_over["ok"])
        self.assertEqual(status_of(x_over, "body.length"), "ERROR")
        x_ok = LINT.lint_copy("x", None, "字" * 100 + " #AI")
        self.assertTrue(x_ok["ok"])
        self.assertEqual(status_of(x_ok, "hashtags.count"), "PASS")
        self.assertIsNone(status_of(x_ok, "cta"))
        self.assertIsNone(status_of(x_ok, "title.length"))

    def test_markdown_banned_cta_and_links(self):
        report = LINT.lint_copy("xhs", "测试标题要够字数", "**全网最好的产品**，100%有效。 #职场干货 #复盘模板 #工作效率")
        self.assertTrue(report["ok"], "词表命中/加粗/缺 CTA 均为 WARN，不阻断")
        self.assertEqual(status_of(report, "markdown.artifacts"), "WARN")
        self.assertEqual(status_of(report, "banned.words"), "WARN")
        self.assertEqual(status_of(report, "cta"), "WARN")
        self.assertIn("加粗语法 **", report["stats"]["markdown_artifacts"])
        for term in ["最好", "全网最", "100%"]:
            self.assertIn(term, report["stats"]["banned_terms"])
        self.assertTrue(all("仅为线索" in w for w in report["warnings"] if "疑似绝对化" in w))
        with_link = GOOD_BODY.replace("评论区聊聊。", "评论区聊聊。详细资料见 https://example.com/review")
        link_report = LINT.lint_copy("xhs", GOOD_TITLE, with_link)
        self.assertEqual(status_of(link_report, "platform.xhs.links"), "WARN")
        self.assertTrue(link_report["ok"])
        no_cta = LINT.lint_copy("xhs", "一个足够长的标题啊", "这是一段中性的正文内容，没有任何行动引导也没有提问，只是陈述事实而已。 #职场干货 #复盘模板 #工作效率")
        self.assertEqual(status_of(no_cta, "cta"), "WARN")
        self.assertTrue(no_cta["ok"])
        self.assertEqual(status_of(no_cta, "banned.words"), "PASS")
        self.assertEqual(status_of(no_cta, "markdown.artifacts"), "PASS")
        md = LINT.lint_copy("weibo", None, "> 引用一句\n| 列 | 列 |\n| --- | --- |\n# 标题\n正文很长很长，欢迎留言评论，和大家一起聊聊你的看法。 #话题#")
        self.assertEqual(status_of(md, "markdown.artifacts"), "WARN")
        joined = " ".join(md["stats"]["markdown_artifacts"])
        for label in ["Markdown 标题", "Markdown 表格", "引用符号"]:
            self.assertIn(label, joined)
        title_hit = LINT.lint_copy("xhs", "全网最低价，错过等一年", GOOD_BODY)
        self.assertIn("全网最", title_hit["stats"]["banned_terms"])
        self.assertEqual(status_of(title_hit, "banned.words"), "WARN")

    def test_render_text_and_strict(self):
        good = LINT.lint_copy("xhs", GOOD_TITLE, GOOD_BODY)
        text = LINT.render_text(good)
        self.assertIn("平台：小红书（xhs）", text)
        self.assertIn("[PASS]", text)
        self.assertIn("统计：标题 19 字", text)
        self.assertIn("结论：通过（0 错误 / 0 警告）", text)
        self.assertIn("不替代平台最新规则", text)
        warn = LINT.lint_copy("xhs", GOOD_TITLE, "这是一段偏短的正文，但至少有清晰信息和行动引导，收藏起来吧。 #职场干货 #复盘模板 #工作效率")
        text_warn = LINT.render_text(warn)
        self.assertIn("[WARN]", text_warn)
        self.assertIn("结论：通过（0 错误 / 1 警告）", text_warn)
        text_strict = LINT.render_text(warn, strict=True)
        self.assertIn("结论：未通过", text_strict)
        self.assertIn("严格模式下警告视为未通过", text_strict)
        err = LINT.lint_copy("xhs", "标" * 21, GOOD_BODY)
        self.assertIn("结论：未通过", LINT.render_text(err))


# ===========================================================================
# 5. copy_lint.py：CLI 测试
# ===========================================================================

class CopyLintCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="copy_lint_test_")
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, name: str, text: str) -> Path:
        p = self.tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_cli_json_pass_and_stdin(self):
        self._write("xhs.md", "# " + GOOD_TITLE + "\n\n" + GOOD_BODY + "\n")
        r = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "xhs.md", "--json"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["ok"])
        self.assertTrue(d["passed"])
        self.assertFalse(d["strict"])
        self.assertEqual(d["platform"], "xhs")
        self.assertEqual(d["stats"]["title_chars"], 19)
        self.assertEqual(d["stats"]["body_chars"], len(GOOD_BODY))
        self.assertEqual(d["errors"], [])
        self.assertEqual(d["warnings"], [])
        r2 = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "-", "--json"], self.tmp, stdin_text="# " + GOOD_TITLE + "\n" + GOOD_BODY)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(json.loads(r2.stdout)["ok"])
        r3 = run_cmd(COPY_LINT, ["--platform", "weibo", "--body", "AI 不会取代你，但会用 AI 的人会。你怎么看？ #AI效率# #职场干货#"], self.tmp)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertIn("平台：微博（weibo）", r3.stdout)
        self.assertIn("结论：通过", r3.stdout)

    def test_cli_strict_and_exit_codes(self):
        short_body = "这是一段偏短的正文，但至少有清晰信息和行动引导，收藏起来吧。 #职场干货 #复盘模板 #工作效率"
        self._write("short.md", "# " + GOOD_TITLE + "\n" + short_body)
        r = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "short.md"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[WARN]", r.stdout)
        r_strict = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "short.md", "--strict"], self.tmp)
        self.assertEqual(r_strict.returncode, 1)
        self.assertIn("结论：未通过", r_strict.stdout)
        rj = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "short.md", "--strict", "--json"], self.tmp)
        self.assertEqual(rj.returncode, 1)
        dj = json.loads(rj.stdout)
        self.assertTrue(dj["ok"])
        self.assertFalse(dj["passed"])
        self.assertTrue(dj["strict"])
        self._write("bad.md", "# " + "标" * 21 + "\n" + GOOD_BODY)
        r_bad = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "bad.md"], self.tmp)
        self.assertEqual(r_bad.returncode, 1)
        self.assertIn("[ERROR]", r_bad.stdout)
        self.assertIn("结论：未通过", r_bad.stdout)
        r_wb = run_cmd(COPY_LINT, ["--platform", "weibo", "--body", "观点" * 80 + "？ #AI效率# #职场干货#"], self.tmp)
        self.assertEqual(r_wb.returncode, 0, r_wb.stderr)
        r_wb_strict = run_cmd(COPY_LINT, ["--platform", "weibo", "--body", "观点" * 80 + "？ #AI效率# #职场干货#", "--strict"], self.tmp)
        self.assertEqual(r_wb_strict.returncode, 1)
        self._write("moments.txt", "\n".join(f"第{i}行内容，记录今天的一个小发现与一点真实感受。" for i in range(1, 8)))
        r_m = run_cmd(COPY_LINT, ["--platform", "moments", "--input", "moments.txt", "--json"], self.tmp)
        self.assertEqual(r_m.returncode, 0, r_m.stderr)
        dm = json.loads(r_m.stdout)
        self.assertTrue(dm["ok"])
        self.assertTrue(any("6 行" in w for w in dm["warnings"]))

    def test_cli_errors(self):
        r = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "nope.md"], self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("找不到输入文件", r.stderr)
        r2 = run_cmd(COPY_LINT, ["--platform", "weibo", "--title", "标题", "--body", "正文"], self.tmp)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("没有独立标题字段", r2.stderr)
        self._write("x.md", GOOD_BODY)
        r3 = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "x.md", "--body", "又传正文"], self.tmp)
        self.assertEqual(r3.returncode, 2)
        self.assertIn("不能同时使用", r3.stderr)
        r4 = run_cmd(COPY_LINT, ["--platform", "xhs"], self.tmp)
        self.assertEqual(r4.returncode, 2)
        self.assertIn("缺少输入", r4.stderr)
        r5 = run_cmd(COPY_LINT, ["--platform", "tiktok_zzz", "--body", "正文"], self.tmp)
        self.assertEqual(r5.returncode, 2)
        self._write("notitle.md", GOOD_BODY)
        r6 = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "notitle.md", "--json"], self.tmp)
        self.assertEqual(r6.returncode, 1)
        d6 = json.loads(r6.stdout)
        self.assertFalse(d6["ok"])
        self.assertTrue(any("缺少标题" in e for e in d6["errors"]))
        (self.tmp / "binary.md").write_bytes(b"\xff\xfe\x00\x01bad")
        r7 = run_cmd(COPY_LINT, ["--platform", "weibo", "--input", "binary.md"], self.tmp)
        self.assertEqual(r7.returncode, 2)
        self.assertIn("UTF-8", r7.stderr)

    def test_cli_input_title_override(self):
        self._write("body-only.md", GOOD_BODY)
        r = run_cmd(COPY_LINT, ["--platform", "xhs", "--input", "body-only.md", "--title", GOOD_TITLE, "--json"], self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["ok"])
        self.assertEqual(d["stats"]["title_chars"], 19)
        self.assertEqual(d["stats"]["body_chars"], len(GOOD_BODY))
        long_article = "# 一个关于团队复盘的长标题\n" + "这是一段关于复盘方法的正文内容，包含具体做法与案例说明。\n" * 120
        self._write("article.md", long_article)
        r2 = run_cmd(COPY_LINT, ["--platform", "wechat", "--input", "article.md", "--json"], self.tmp)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertTrue(d2["ok"])
        self.assertTrue(any("3000" in w for w in d2["warnings"]))

    def test_all_platforms_accept_minimal_body(self):
        for platform in LINT.PLATFORMS:
            with self.subTest(platform=platform):
                args = ["--platform", platform, "--json"]
                if LINT.PLATFORMS[platform]["title_mode"] == "required":
                    args += ["--title", "一个用于测试的合格标题"]
                args += ["--body", "这是一段用于测试的平台正文内容，包含具体做法和场景说明，希望能帮助你判断。欢迎在评论区分享你的看法。 #职场干货 #复盘模板 #效率"]
                r = run_cmd(COPY_LINT, args, self.tmp)
                self.assertIn(r.returncode, (0, 1), r.stderr)
                d = json.loads(r.stdout)
                self.assertEqual(d["platform"], platform)
                self.assertIn("checks", d)
                self.assertIn("stats", d)


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""product_business_test.py — 回归测试：product-manager / business-plan 的脚本与契约。

运行（仓库根目录）:
  python3 -m unittest discover -s test/skills-harness -p 'product_business_test.py'
  python3 test/skills-harness/product_business_test.py

覆盖:
  * product-manager/scripts/experiment_math.py  sample-size 样本量、analyze 两比例 z 检验、置信区间、
    Fisher 精确检验参考值、参数校验、输出文件与退出码
  * product-manager/scripts/score_priorities.py RICE / ICE / 加权评分、排序与同分、CSV/Markdown/JSON 输出、
    权重与输入校验、覆盖保护
  * business-plan/scripts/business_plan_model.py TAM/SAM/SOM 与交叉检查、单位经济、3-5 年预测（客户模式与直接模式）、
    亏损结转、营运资本、现金流、融资缺口、敏感性、JSON/Markdown 输出、示例假设与错误校验
  * 三个脚本均为纯标准库；测试在临时目录生成输入，不写仓库工作区、不依赖网络/设备/凭据
"""
from __future__ import annotations

import copy
import csv
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
EXPERIMENT = SKILLS / "product-manager" / "scripts" / "experiment_math.py"
PRIORITIES = SKILLS / "product-manager" / "scripts" / "score_priorities.py"
BP_MODEL = SKILLS / "business-plan" / "scripts" / "business_plan_model.py"
SAMPLE = SKILLS / "business-plan" / "assets" / "sample_assumptions.json"


def base_env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_cli(script: Path, *args, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *[str(arg) for arg in args]],
        cwd=str(cwd) if cwd is not None else None,
        env=base_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )


def run_json(script: Path, *args, cwd: Path | None = None) -> dict:
    result = run_cli(script, *args, cwd=cwd)
    if result.returncode != 0:
        raise AssertionError(f"命令失败（rc={result.returncode}）：{args}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
    return json.loads(result.stdout)


def write_text(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding, newline="")
    return path


def write_json(path: Path, data: object) -> Path:
    return write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + chr(10))


# ===========================================================================
# product-manager / experiment_math.py
# ===========================================================================

class ExperimentMathTests(unittest.TestCase):
    def assert_error(self, args: list[str], contains: str | None = None) -> None:
        result = run_cli(EXPERIMENT, *args)
        self.assertEqual(result.returncode, 2, f"应返回退出码 2；stdout={result.stdout!r} stderr={result.stderr!r}")
        self.assertIn("ERROR:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if contains is not None:
            self.assertIn(contains, result.stderr)

    def test_help(self) -> None:
        top = run_cli(EXPERIMENT, "--help")
        self.assertEqual(top.returncode, 0)
        self.assertIn("sample-size", top.stdout)
        self.assertIn("analyze", top.stdout)
        sub = run_cli(EXPERIMENT, "analyze", "--help")
        self.assertEqual(sub.returncode, 0)
        self.assertIn("--control-conversions", sub.stdout)
        self.assertIn("--direction", sub.stdout)

    def test_sample_size_two_sided_increase_known_values(self) -> None:
        # 参考公式：Fleiss 等两独立比例正态近似（合并方差为零假设方差、未合并方差为备择方差）。
        data = run_json(
            EXPERIMENT, "sample-size",
            "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
            "--allocation", "0.50", "--sides", "two", "--direction", "increase",
        )
        self.assertEqual(data["command"], "sample-size")
        self.assertEqual(data["method"], "two_independent_proportions_normal_approximation")
        self.assertAlmostEqual(data["baseline"], 0.10)
        self.assertAlmostEqual(data["treatment_rate_at_mde"], 0.11)
        self.assertEqual(data["control_sample"], 14751)
        self.assertEqual(data["treatment_sample"], 14751)
        self.assertEqual(data["total_sample"], 29502)
        self.assertIsNone(data["minimum_collection_days_from_traffic_only"])
        self.assertEqual(data["warnings"], [])
        self.assertIn("不包含", data["note"])

    def test_sample_size_daily_traffic_rounds_up(self) -> None:
        data = run_json(
            EXPERIMENT, "sample-size",
            "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
            "--allocation", "0.50", "--sides", "two", "--direction", "increase",
            "--daily-eligible-traffic", "5000",
        )
        self.assertEqual(data["total_sample"], 29502)
        # 29502 / 5000 = 5.9004 → 向上取整 6 天
        self.assertEqual(data["minimum_collection_days_from_traffic_only"], 6)
        self.assertIn("traffic_note", data)

    def test_sample_size_direction_decrease(self) -> None:
        data = run_json(
            EXPERIMENT, "sample-size",
            "--baseline", "0.10", "--mde", "0.02", "--alpha", "0.05", "--power", "0.80",
            "--allocation", "0.50", "--sides", "two", "--direction", "decrease",
        )
        self.assertAlmostEqual(data["treatment_rate_at_mde"], 0.08)
        self.assertEqual(data["control_sample"], 3213)
        self.assertEqual(data["treatment_sample"], 3213)
        self.assertEqual(data["total_sample"], 6426)

    def test_sample_size_uneven_allocation_and_sides(self) -> None:
        common = [
            "--baseline", "0.20", "--mde", "0.03", "--alpha", "0.05", "--power", "0.90",
            "--allocation", "0.40", "--direction", "increase",
        ]
        one = run_json(EXPERIMENT, "sample-size", *common, "--sides", "one")
        two = run_json(EXPERIMENT, "sample-size", *common, "--sides", "two")
        self.assertEqual(one["control_sample"], 4008)
        self.assertEqual(one["treatment_sample"], 2673)
        self.assertEqual(one["total_sample"], 6681)
        self.assertEqual(two["control_sample"], 4913)
        self.assertEqual(two["treatment_sample"], 3276)
        self.assertEqual(two["total_sample"], 8189)
        # 单侧检验所需样本量应小于双侧
        self.assertLess(one["total_sample"], two["total_sample"])
        # 实际分配比例应贴近目标 40%；处理组样本按未取整对照样本 × 分配比向上取整
        for payload in (one, two):
            self.assertEqual(payload["total_sample"], payload["control_sample"] + payload["treatment_sample"])
            self.assertAlmostEqual(payload["treatment_sample"] / payload["total_sample"], 0.40, places=3)

    def test_sample_size_warnings_are_explicit(self) -> None:
        low_power = run_json(
            EXPERIMENT, "sample-size",
            "--baseline", "0.30", "--mde", "0.05", "--alpha", "0.20", "--power", "0.60",
            "--allocation", "0.50", "--sides", "two", "--direction", "increase",
        )
        text = " ".join(low_power["warnings"])
        self.assertIn("power=0.6", text)
        self.assertIn("alpha=0.2", text)
        rare = run_json(
            EXPERIMENT, "sample-size",
            "--baseline", "0.03", "--mde", "0.005", "--alpha", "0.05", "--power", "0.80",
            "--allocation", "0.50", "--sides", "two", "--direction", "increase",
        )
        self.assertTrue(any("接近 0 或 1" in warning for warning in rare["warnings"]))

    def test_sample_size_validation_errors(self) -> None:
        base = [
            "sample-size", "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
            "--allocation", "0.50", "--sides", "two", "--direction", "increase",
        ]
        missing_direction = run_cli(
            EXPERIMENT, "sample-size", "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05",
            "--power", "0.80", "--allocation", "0.50", "--sides", "two",
        )
        self.assertEqual(missing_direction.returncode, 2)
        self.assertIn("--direction", missing_direction.stderr)
        self.assert_error([*base[:1], "--baseline", "0.95", "--mde", "0.1", "--alpha", "0.05", "--power", "0.80",
                           "--allocation", "0.50", "--sides", "two", "--direction", "increase"], "超出")
        self.assert_error([*base[:1], "--baseline", "0.0", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
                           "--allocation", "0.50", "--sides", "two", "--direction", "increase"], "baseline")
        self.assert_error([*base[:1], "--baseline", "0.10", "--mde", "0.0", "--alpha", "0.05", "--power", "0.80",
                           "--allocation", "0.50", "--sides", "two", "--direction", "increase"], "mde")
        self.assert_error([*base[:1], "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
                           "--allocation", "1.0", "--sides", "two", "--direction", "increase"], "allocation")
        self.assert_error([*base[:1], "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "1.2",
                           "--allocation", "0.50", "--sides", "two", "--direction", "increase"], "power")
        self.assert_error([*base[:1], "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
                           "--allocation", "0.50", "--sides", "two", "--direction", "increase",
                           "--daily-eligible-traffic", "0"], "daily-eligible-traffic")

    def test_sample_size_output_file_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / "sample.json"
            args = [
                "sample-size", "--baseline", "0.10", "--mde", "0.01", "--alpha", "0.05", "--power", "0.80",
                "--allocation", "0.50", "--sides", "two", "--direction", "increase", "--output", str(out),
            ]
            first = run_cli(EXPERIMENT, *args)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, "")
            self.assertTrue(out.is_file())
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["total_sample"], 29502)
            again = run_cli(EXPERIMENT, *args)
            self.assertEqual(again.returncode, 2)
            self.assertIn("已存在", again.stderr)
            forced = run_cli(EXPERIMENT, *args, "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["total_sample"], 29502)

    def test_analyze_two_sided_significant(self) -> None:
        data = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "500", "--control-n", "5000",
            "--treatment-conversions", "600", "--treatment-n", "5000",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertEqual(data["command"], "analyze")
        self.assertEqual(data["method"], "two_proportion_z_test")
        self.assertAlmostEqual(data["control"]["rate"], 0.10)
        self.assertAlmostEqual(data["treatment"]["rate"], 0.12)
        self.assertAlmostEqual(data["absolute_lift"], 0.02)
        self.assertAlmostEqual(data["relative_lift"], 0.20)
        self.assertAlmostEqual(data["pooled_rate"], 0.11)
        # 独立公式核对：z = 0.02 / sqrt(0.11*0.89*(2/5000))
        se = (0.11 * 0.89 * (1 / 5000 + 1 / 5000)) ** 0.5
        expected_z = 0.02 / se
        self.assertAlmostEqual(data["z_stat"], expected_z, places=10)
        expected_p = math.erfc(abs(expected_z) / math.sqrt(2.0))
        self.assertAlmostEqual(data["p_value"], expected_p, places=12)
        self.assertAlmostEqual(data["p_value"], 0.0013934041792054825, places=12)
        self.assertTrue(data["significant"])
        self.assertEqual(data["decision"], "significant")
        interval = data["confidence_interval"]
        self.assertAlmostEqual(interval["level"], 0.95)
        self.assertGreater(interval["lower"], 0.0)
        self.assertLess(interval["upper"], 0.04)
        self.assertAlmostEqual(interval["lower"], 0.007741212577683126, places=9)
        self.assertAlmostEqual(interval["upper"], 0.03225878742231685, places=9)
        self.assertIsNone(data["fisher_exact_p_two_sided"])
        self.assertEqual(data["fisher_note"], "最小一组样本量超过 500，未计算 Fisher 精确检验。")
        self.assertIn("差异显著", data["interpretation"])

    def test_analyze_two_sided_not_significant(self) -> None:
        data = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "500", "--control-n", "5000",
            "--treatment-conversions", "560", "--treatment-n", "5000",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertAlmostEqual(data["p_value"], 0.05128592890998929, places=12)
        self.assertFalse(data["significant"])
        self.assertEqual(data["decision"], "not_significant")
        interval = data["confidence_interval"]
        # 不显著时置信区间包含 0，应明确提示不等于证明无效应
        self.assertLess(interval["lower"], 0.0)
        self.assertGreater(interval["upper"], 0.0)
        self.assertIn("不等于证明无效应", data["interpretation"])
        self.assertTrue(any("双侧检验" in warning for warning in data["warnings"]))

    def test_analyze_one_sided_direction(self) -> None:
        common = [
            "analyze", "--control-conversions", "500", "--control-n", "5000",
            "--treatment-conversions", "560", "--treatment-n", "5000", "--alpha", "0.05", "--sides", "one",
        ]
        increase = run_json(EXPERIMENT, *common, "--direction", "increase")
        decrease = run_json(EXPERIMENT, *common, "--direction", "decrease")
        two_sided = run_json(
            EXPERIMENT, "analyze", "--control-conversions", "500", "--control-n", "5000",
            "--treatment-conversions", "560", "--treatment-n", "5000", "--alpha", "0.05", "--sides", "two",
        )
        self.assertAlmostEqual(increase["p_value"], 0.025642964454994643, places=12)
        self.assertAlmostEqual(decrease["p_value"], 0.9743570355450053, places=12)
        self.assertTrue(increase["significant"])
        self.assertFalse(decrease["significant"])
        # 双侧 p = 2 × min(单侧 p)（同方向）
        self.assertAlmostEqual(2 * min(increase["p_value"], decrease["p_value"]), two_sided["p_value"], places=12)
        self.assertEqual(increase["z_stat"], two_sided["z_stat"])
        self.assertTrue(any("单侧检验" in warning for warning in increase["warnings"]))
        self.assertEqual(increase["direction"], "increase")
        self.assertEqual(decrease["direction"], "decrease")

    def test_analyze_fisher_exact_reference_values(self) -> None:
        # 经典 2x2 表 [[1,9],[11,3]] 的 Fisher 双侧精确 p 值（与常见统计软件一致，约 0.0027594562）
        tea = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "1", "--control-n", "10",
            "--treatment-conversions", "11", "--treatment-n", "14",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertAlmostEqual(tea["fisher_exact_p_two_sided"], 0.0027594561852200836, places=12)
        self.assertTrue(tea["significant"])
        self.assertIsNotNone(tea["fisher_note"])
        # [[3,1],[1,3]] → 双侧 p = 0.4857142857...
        small = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "3", "--control-n", "4",
            "--treatment-conversions", "1", "--treatment-n", "4",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertAlmostEqual(small["fisher_exact_p_two_sided"], 0.4857142857142857, places=12)
        self.assertFalse(small["significant"])
        # [[2,48],[5,45]] → 双侧 p ≈ 0.4360315
        sparse = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "2", "--control-n", "50",
            "--treatment-conversions", "5", "--treatment-n", "50",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertAlmostEqual(sparse["fisher_exact_p_two_sided"], 0.4360315033131094, places=12)
        self.assertTrue(any("期望频数" in warning for warning in sparse["warnings"]))

    def test_analyze_zero_variance_and_zero_baseline(self) -> None:
        zero = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "0", "--control-n", "100",
            "--treatment-conversions", "0", "--treatment-n", "100",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertEqual(zero["z_stat"], 0.0)
        self.assertEqual(zero["p_value"], 1.0)
        self.assertFalse(zero["significant"])
        self.assertAlmostEqual(zero["confidence_interval"]["lower"], 0.0)
        self.assertAlmostEqual(zero["confidence_interval"]["upper"], 0.0)
        self.assertTrue(any("方差为 0" in warning for warning in zero["warnings"]))
        self.assertIn("无法检验差异", zero["interpretation"])
        self.assertAlmostEqual(zero["fisher_exact_p_two_sided"], 1.0)

        full = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "100", "--control-n", "100",
            "--treatment-conversions", "100", "--treatment-n", "100",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertEqual(full["p_value"], 1.0)
        self.assertFalse(full["significant"])

        # 基线为 0 时相对提升无定义，应返回 null 而不是抛异常
        zero_baseline = run_json(
            EXPERIMENT, "analyze",
            "--control-conversions", "0", "--control-n", "100",
            "--treatment-conversions", "3", "--treatment-n", "100",
            "--alpha", "0.05", "--sides", "two",
        )
        self.assertIsNone(zero_baseline["relative_lift"])
        self.assertAlmostEqual(zero_baseline["absolute_lift"], 0.03)
        self.assertTrue(any("期望频数" in warning for warning in zero_baseline["warnings"]))

    def test_analyze_validation_errors(self) -> None:
        common = [
            "analyze", "--control-conversions", "100", "--control-n", "1000",
            "--treatment-conversions", "120", "--treatment-n", "1000",
        ]
        self.assert_error(["analyze", "--control-conversions", "101", "--control-n", "100",
                           "--treatment-conversions", "120", "--treatment-n", "1000", "--alpha", "0.05",
                           "--sides", "two"], "不能大于样本量")
        self.assert_error(["analyze", "--control-conversions", "10", "--control-n", "0",
                           "--treatment-conversions", "12", "--treatment-n", "100", "--alpha", "0.05",
                           "--sides", "two"], "正整数")
        self.assert_error(["analyze", "--control-conversions", "-1", "--control-n", "100",
                           "--treatment-conversions", "12", "--treatment-n", "100", "--alpha", "0.05",
                           "--sides", "two"], "非负整数")
        self.assert_error([*common, "--alpha", "0.0", "--sides", "two"], "alpha")
        self.assert_error([*common, "--alpha", "0.05", "--sides", "one"], "单侧检验")
        self.assert_error([*common, "--alpha", "0.05", "--sides", "two", "--direction", "increase"], "不接受 --direction")
        missing = run_cli(EXPERIMENT, "analyze", "--control-conversions", "10")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("control-n", missing.stderr)

    def test_analyze_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "analysis.json"
            args = [
                "analyze", "--control-conversions", "500", "--control-n", "5000",
                "--treatment-conversions", "600", "--treatment-n", "5000", "--alpha", "0.05",
                "--sides", "two", "--output", str(out),
            ]
            result = run_cli(EXPERIMENT, *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(payload["significant"])
            override = run_cli(EXPERIMENT, *args, "--force")
            self.assertEqual(override.returncode, 0, override.stderr)


# ===========================================================================
# product-manager / score_priorities.py
# ===========================================================================

class ScorePrioritiesTests(unittest.TestCase):
    RICE_CSV = chr(10).join([
        "item,reach,impact,confidence,effort",
        "一键导出报告,1200,2,0.8,3",
        "移动端深色模式,4000,1,0.9,5",
        "自动周报,800,3,0.6,8",
    ]) + chr(10)

    def assert_error(self, args: list[str], contains: str | None = None) -> None:
        result = run_cli(PRIORITIES, *args)
        self.assertEqual(result.returncode, 2, f"应返回退出码 2；stdout={result.stdout!r} stderr={result.stderr!r}")
        self.assertIn("ERROR:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if contains is not None:
            self.assertIn(contains, result.stderr)

    def test_help(self) -> None:
        result = run_cli(PRIORITIES, "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("RICE", result.stdout)
        self.assertIn("--weights", result.stdout)
        self.assertIn("--format", result.stdout)

    def test_rice_csv_ranking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = write_text(Path(tmp) / "priorities.csv", self.RICE_CSV)
            result = run_cli(PRIORITIES, csv_path, "--method", "rice", cwd=Path(tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = list(csv.DictReader(io.StringIO(result.stdout)))
            self.assertEqual([row["item"] for row in rows], ["移动端深色模式", "一键导出报告", "自动周报"])
            self.assertEqual([row["score"] for row in rows], ["720", "640", "180"])
            self.assertEqual([row["rank"] for row in rows], ["1", "2", "3"])
            self.assertEqual(list(rows[0].keys()), ["item", "reach", "impact", "confidence", "effort", "score", "rank"])
            # 原始输入列保持不变
            self.assertEqual(rows[0]["reach"], "4000")
            self.assertEqual(rows[1]["confidence"], "0.8")

    def test_rice_decimal_precision_and_tie_break(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = write_text(
                Path(tmp) / "ties.csv",
                chr(10).join([
                    "item,reach,impact,confidence,effort",
                    "A,10,2,0.5,2",
                    "B,5,4,0.5,2",
                    "C,0.1,0.2,0.3,0.4",
                    "D,10,2,0.5,2",
                ]) + chr(10),
            )
            # 全部同分（A/B/D = 5），C 为 0.015；同分按输入顺序，C 因分数低排最后
            rows = list(csv.DictReader(io.StringIO(run_cli(PRIORITIES, csv_path, "--method", "rice").stdout)))
            self.assertEqual([row["item"] for row in rows], ["A", "B", "D", "C"])
            self.assertEqual([row["rank"] for row in rows], ["1", "2", "3", "4"])
            self.assertEqual([row["score"] for row in rows], ["5", "5", "5", "0.015"])

    def test_ice_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = write_text(
                Path(tmp) / "ice.csv",
                chr(10).join(["item,impact,confidence,ease", "A,8,0.7,6", "B,5,0.9,9"]) + chr(10),
            )
            payload = run_json(PRIORITIES, csv_path, "--method", "ice", "--format", "json")
            self.assertEqual(payload["method"], "ice")
            self.assertEqual(payload["columns"], ["impact", "confidence", "ease"])
            self.assertIsNone(payload["weights"])
            self.assertIn("同分", payload["tie_break"])
            rows = payload["rows"]
            self.assertEqual([row["item"] for row in rows], ["B", "A"])
            self.assertEqual([row["score"] for row in rows], ["40.5", "33.6"])
            self.assertEqual([row["rank"] for row in rows], ["1", "2"])
            # 字符串化十进制，避免浮点误差
            self.assertIsInstance(rows[0]["score"], str)

    def test_weighted_markdown_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = write_text(
                Path(tmp) / "weighted.csv",
                chr(10).join(["item,value,confidence,ease", "A,9,0.8,5", "B,7,0.9,8"]) + chr(10),
            )
            weights = "value=0.5,confidence=0.3,ease=0.2"
            markdown = run_cli(PRIORITIES, csv_path, "--method", "weighted", "--weights", weights, "--format", "markdown")
            self.assertEqual(markdown.returncode, 0, markdown.stderr)
            text = markdown.stdout
            self.assertIn("# 优先级排序（加权评分）", text)
            self.assertIn("| 排名 | 事项 | value | confidence | ease | 得分 |", text)
            self.assertIn("| 1 | A | 9 | 0.8 | 5 | 5.74 |", text)
            self.assertIn("| 2 | B | 7 | 0.9 | 8 | 5.37 |", text)
            self.assertIn("只复算输入", text)

            payload = run_json(PRIORITIES, csv_path, "--method", "weighted", "--weights", weights, "--format", "json")
            self.assertEqual(payload["method"], "weighted")
            self.assertEqual(payload["weights"], {"value": 0.5, "confidence": 0.3, "ease": 0.2})
            self.assertEqual([row["item"] for row in payload["rows"]], ["A", "B"])
            self.assertEqual([row["score"] for row in payload["rows"]], ["5.74", "5.37"])

    def test_extra_columns_preserved_and_md_escaped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = write_text(
                Path(tmp) / "extra.csv",
                chr(10).join([
                    "item,reach,impact,confidence,effort,notes",
                    "A|B,100,2,0.5,2,含|竖线",
                    "C,200,1,0.5,2,普通备注",
                ]) + chr(10),
            )
            csv_result = run_cli(PRIORITIES, csv_path, "--method", "rice")
            rows = list(csv.DictReader(io.StringIO(csv_result.stdout)))
            # A|B 与 C 同为 50 分，同分按输入顺序；额外 notes 列原样保留
            self.assertEqual([row["item"] for row in rows], ["A|B", "C"])
            self.assertEqual(rows[0]["notes"], "含|竖线")
            self.assertEqual([row["score"] for row in rows], ["50", "50"])
            self.assertEqual([row["rank"] for row in rows], ["1", "2"])
            markdown = run_cli(PRIORITIES, csv_path, "--method", "rice", "--format", "markdown").stdout
            escaped = "A" + chr(92) + "|B"
            self.assertIn(escaped, markdown)
            self.assertIn("含" + chr(92) + "|竖线", markdown)
            self.assertIn("| 排名 | 事项 | reach | impact | confidence | effort | notes | 得分 |", markdown)
            payload = run_json(PRIORITIES, csv_path, "--method", "rice", "--format", "json")
            self.assertEqual(payload["rows"][0]["notes"], "含|竖线")
            self.assertEqual(payload["rows"][0]["item"], "A|B")

    def test_bom_and_whitespace_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "bom.csv"
            raw = chr(65279) + "item,reach,impact,confidence,effort" + chr(10) + "X,10,2,0.5,2" + chr(10)
            csv_path.write_text(raw, encoding="utf-8", newline="")
            result = run_cli(PRIORITIES, csv_path, "--method", "rice")
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = list(csv.DictReader(io.StringIO(result.stdout)))
            self.assertEqual(rows[0]["item"], "X")
            self.assertEqual(rows[0]["score"], "5")

    def test_output_file_write_and_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_path = write_text(tmp_path / "p.csv", self.RICE_CSV)
            out = tmp_path / "out" / "rank.md"
            first = run_cli(PRIORITIES, csv_path, "--method", "rice", "--format", "markdown", "--output", out, cwd=tmp_path)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, "")
            text = out.read_text(encoding="utf-8")
            self.assertIn("移动端深色模式", text)
            second = run_cli(PRIORITIES, csv_path, "--method", "rice", "--format", "markdown", "--output", out, cwd=tmp_path)
            self.assertEqual(second.returncode, 2)
            self.assertIn("已存在", second.stderr)
            third = run_cli(PRIORITIES, csv_path, "--method", "rice", "--format", "csv", "--output", out,
                            "--force", cwd=tmp_path)
            self.assertEqual(third.returncode, 0, third.stderr)
            rows = list(csv.DictReader(io.StringIO(out.read_text(encoding="utf-8"))))
            self.assertEqual(rows[0]["item"], "移动端深色模式")
            same = run_cli(PRIORITIES, csv_path, "--method", "rice", "--output", csv_path, "--force")
            self.assertEqual(same.returncode, 2)
            self.assertIn("不能与输入文件相同", same.stderr)
            self.assertEqual(csv_path.read_text(encoding="utf-8"), self.RICE_CSV)

    def test_input_and_weight_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def make(name: str, text: str) -> Path:
                return write_text(tmp_path / name, text)

            rice = make("rice.csv", self.RICE_CSV)
            self.assert_error([str(tmp_path / "missing.csv"), "--method", "rice"], "输入 CSV 不存在")
            self.assert_error([str(make("missing_col.csv", "item,reach,impact,confidence" + chr(10) + "A,1,2,0.5" + chr(10))),
                               "--method", "rice"], "缺少必要列：effort")
            self.assert_error([str(make("reserved.csv", "item,reach,impact,confidence,effort,score" + chr(10) + "A,1,2,0.5,1,9" + chr(10))),
                               "--method", "rice"], "保留列")
            self.assert_error([str(make("conf.csv", "item,reach,impact,confidence,effort" + chr(10) + "A,10,2,80,3" + chr(10))),
                               "--method", "rice"], "confidence 必须在 0 到 1 之间")
            self.assert_error([str(make("effort.csv", "item,reach,impact,confidence,effort" + chr(10) + "A,10,2,0.5,0" + chr(10))),
                               "--method", "rice"], "effort 必须大于 0")
            self.assert_error([str(make("neg.csv", "item,reach,impact,confidence,effort" + chr(10) + "A,-1,2,0.5,1" + chr(10))),
                               "--method", "rice"], "不能为负")
            self.assert_error([str(make("nan.csv", "item,reach,impact,confidence,effort" + chr(10) + "A,abc,2,0.5,1" + chr(10))),
                               "--method", "rice"], "不是有效数字")
            self.assert_error([str(make("empty_item.csv", "item,reach,impact,confidence,effort" + chr(10) + ",10,2,0.5,1" + chr(10))),
                               "--method", "rice"], "item 为空")
            self.assert_error([str(make("header_only.csv", "item,reach,impact,confidence,effort" + chr(10))),
                               "--method", "rice"], "没有数据行")
            self.assert_error([str(make("dup_header.csv", "item,reach,reach,confidence,effort" + chr(10) + "A,1,2,0.5,1" + chr(10))),
                               "--method", "rice"], "重复列名")
            self.assert_error([str(make("extra_values.csv", "item,reach,impact,confidence,effort" + chr(10) + "A,10,2,0.5,1,9" + chr(10))),
                               "--method", "rice"], "字段数多于表头")
            self.assert_error([str(rice), "--method", "rice", "--weights", "value=1"], "--weights 只适用于")
            weighted_csv = make("w.csv", "item,value,confidence,ease" + chr(10) + "A,9,0.8,5" + chr(10))
            self.assert_error([str(weighted_csv), "--method", "weighted"], "必须显式提供 --weights")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "value=0.5,confidence=0.3"], "权重之和必须等于 1")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "value=0.5,value=0.5"], "重复")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "item=1"], "保留列")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "value=1.0,confidence=0.0"], "必须大于 0")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "value=0.5,confidence=0.3,missing=0.2"],
                              "缺少必要列：missing")
            self.assert_error([str(weighted_csv), "--method", "weighted", "--weights", "value=0.5,confidence=0.3,ease=0.2,foo=0"],
                              "必须大于 0")


# ===========================================================================
# business-plan / business_plan_model.py
# ===========================================================================

class BusinessPlanModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sample = json.loads(SAMPLE.read_text(encoding="utf-8"))

    def bp(self, tmp: Path, data: object, *extra: str) -> dict:
        inp = write_json(tmp / "input.json", data)
        result = run_cli(BP_MODEL, "--input", inp, "--format", "json", *extra, cwd=tmp)
        self.assertEqual(result.returncode, 0, f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
        return json.loads(result.stdout)

    def assert_bp_error(self, tmp: Path, data: object, contains: str | None = None) -> None:
        inp = write_json(tmp / "bad_input.json", data)
        result = run_cli(BP_MODEL, "--input", inp, cwd=tmp)
        self.assertEqual(result.returncode, 2, f"应返回退出码 2；stdout={result.stdout!r} stderr={result.stderr!r}")
        self.assertIn("ERROR:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if contains is not None:
            self.assertIn(contains, result.stderr)

    @staticmethod
    def direct_input() -> dict:
        return {
            "meta": {"project": "DirectMode", "currency": "CNY", "unit": "万元", "start_year": 2026},
            "unit_economics": {"arpu_annual": 10, "gross_margin": 0.5, "cac": 20, "annual_churn_rate": 0.2},
            "revenue": {"mode": "direct", "revenue_path": [100, 250, 500]},
            "costs": {"opex": {"rd": [80, 100, 120], "sales": [40, 60, 90]}},
            "working_capital": {"receivable_days": 30, "inventory_days": 15, "payable_days": 45, "starting_nwc": 5},
            "capex": [10, 15, 20],
            "da": [5, 6, 7],
            "tax_rate": 0.25,
            "starting_cash": 50,
            "minimum_cash": 80,
        }

    def test_help(self) -> None:
        result = run_cli(BP_MODEL, "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--input", result.stdout)
        self.assertIn("--format", result.stdout)
        self.assertIn("markdown", result.stdout)

    def test_sample_end_to_end_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "model.json"
            result = run_cli(BP_MODEL, "--input", SAMPLE, "--format", "json", "--output", out, cwd=Path(tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            data = json.loads(out.read_text(encoding="utf-8"))
        # 示例必须明确是虚构数据，避免被误当真实预测
        self.assertIn("虚构", data["meta"]["notes"])
        self.assertIn("不是对未来业绩的预测或保证", data["disclaimer"])
        self.assertEqual(data["schema_version"], "1.0")
        self.assertEqual(data["defaults_applied"], [])
        self.assertEqual(data["meta"]["years"], 3)
        self.assertEqual(data["forecast"]["years"], [2026, 2027, 2028])

        market = data["market"]
        self.assertAlmostEqual(market["tam"]["value"], 240000.0)
        self.assertAlmostEqual(market["sam"]["value"], 59400.0)
        self.assertAlmostEqual(market["som"]["value"], 5346.0)
        self.assertEqual(market["som"]["method"], "share_of_sam")
        self.assertAlmostEqual(market["som"]["bottom_up_value"], 5600.0)
        self.assertAlmostEqual(market["bottom_up_sam"]["value"], 60000.0)
        checks = {check["check"]: check for check in market["checks"]}
        self.assertEqual(checks["sam_top_down_vs_bottom_up"]["status"], "ok")
        self.assertAlmostEqual(checks["sam_top_down_vs_bottom_up"]["diff_pct"], 0.010101, places=4)
        self.assertEqual(checks["som_share_vs_bottom_up"]["status"], "ok")
        self.assertAlmostEqual(checks["som_share_vs_bottom_up"]["diff_pct"], 0.047512, places=4)
        self.assertEqual(checks["final_year_revenue_vs_som"]["status"], "ok")
        self.assertAlmostEqual(checks["final_year_revenue_vs_som"]["ratio"], 4301.8 / 5346.0, places=4)

        unit = data["unit_economics"]
        self.assertAlmostEqual(unit["derived"]["annual_gross_profit_per_customer"], 28.8)
        self.assertAlmostEqual(unit["derived"]["average_lifetime_years"], 10.0)
        self.assertAlmostEqual(unit["derived"]["ltv"], 288.0)
        self.assertAlmostEqual(unit["derived"]["ltv_to_cac"], 9.6)
        self.assertAlmostEqual(unit["derived"]["cac_payback_months"], 12.5)
        self.assertEqual([c["status"] for c in unit["checks"]], ["ok", "ok"])

        forecast = data["forecast"]
        customers = forecast["customers"]
        self.assertEqual(len(customers), 3)
        self.assertAlmostEqual(customers[0]["begin"], 10.0)
        self.assertAlmostEqual(customers[0]["churned"], 1.0)
        self.assertAlmostEqual(customers[0]["end"], 29.0)
        self.assertAlmostEqual(customers[0]["average"], 19.5)
        self.assertAlmostEqual(customers[1]["begin"], 29.0)
        self.assertAlmostEqual(customers[1]["churned"], 2.9)
        self.assertAlmostEqual(customers[1]["end"], 71.1)
        self.assertAlmostEqual(customers[1]["average"], 50.05)
        self.assertAlmostEqual(customers[2]["begin"], 71.1)
        self.assertAlmostEqual(customers[2]["churned"], 7.11)
        self.assertAlmostEqual(customers[2]["end"], 143.99)
        self.assertAlmostEqual(customers[2]["average"], 107.545)

        self.assertEqual(forecast["revenue"], [780.0, 2002.0, 4301.8])
        self.assertEqual(forecast["revenue_growth"][0], None)
        # revenue_growth 为比率小数（1.5667 = 156.7%），不是百分数
        self.assertAlmostEqual(forecast["revenue_growth"][1], 1.5667, places=4)
        self.assertAlmostEqual(forecast["revenue_growth"][2], 1.1488, places=4)
        self.assertAlmostEqual(forecast["cogs"][0], 218.4)
        self.assertAlmostEqual(forecast["cogs"][1], 560.56)
        self.assertAlmostEqual(forecast["cogs"][2], 1204.504)
        self.assertAlmostEqual(forecast["gross_profit"][2], 3097.296)
        self.assertEqual(forecast["total_opex"], [680.0, 800.0, 990.0])
        self.assertAlmostEqual(forecast["ebitda"][0], -118.4)
        self.assertAlmostEqual(forecast["ebitda"][1], 641.44)
        self.assertAlmostEqual(forecast["ebitda"][2], 2107.296)
        self.assertAlmostEqual(forecast["ebit"][0], -138.4)
        self.assertAlmostEqual(forecast["ebit"][1], 616.44)
        self.assertAlmostEqual(forecast["ebit"][2], 2077.296)
        # 亏损结转：2026 亏损 138.4 抵扣 2027 应税所得；2027 缴税 478.04 × 15%
        self.assertAlmostEqual(forecast["taxable_income"][0], 0.0)
        self.assertAlmostEqual(forecast["taxable_income"][1], 478.04)
        self.assertAlmostEqual(forecast["taxable_income"][2], 2077.296)
        self.assertAlmostEqual(forecast["taxes"][0], 0.0)
        self.assertAlmostEqual(forecast["taxes"][1], 71.706)
        self.assertAlmostEqual(forecast["taxes"][2], 311.5944)
        self.assertAlmostEqual(forecast["net_income"][0], -138.4)
        self.assertAlmostEqual(forecast["net_income"][1], 544.734)
        self.assertAlmostEqual(forecast["net_income"][2], 1765.7016)
        self.assertAlmostEqual(forecast["loss_carryforward_end"][0], 138.4)
        self.assertAlmostEqual(forecast["loss_carryforward_end"][1], 0.0)
        self.assertAlmostEqual(forecast["loss_carryforward_end"][2], 0.0)

        self.assertAlmostEqual(forecast["receivables"][0], 128.2192, places=4)
        self.assertAlmostEqual(forecast["payables"][0], 17.9507, places=4)
        self.assertAlmostEqual(forecast["nwc"][0], 110.2685, places=4)
        self.assertAlmostEqual(forecast["nwc"][1], 283.0225, places=4)
        self.assertAlmostEqual(forecast["nwc"][2], 608.1449, places=4)
        self.assertAlmostEqual(forecast["delta_nwc"][1], 172.754, places=4)
        self.assertAlmostEqual(forecast["cfo"][0], -228.6685, places=4)
        self.assertAlmostEqual(forecast["cfo"][1], 396.98, places=4)
        self.assertAlmostEqual(forecast["cfo"][2], 1470.5792, places=4)
        self.assertAlmostEqual(forecast["fcf"][0], -268.6685, places=4)
        self.assertAlmostEqual(forecast["fcf"][1], 351.98, places=4)
        self.assertAlmostEqual(forecast["fcf"][2], 1420.5792, places=4)

        financing = data["financing"]
        self.assertAlmostEqual(financing["cash_before_planned_financing"][0], 31.3315, places=4)
        self.assertAlmostEqual(financing["cash_after_planned_financing"][0], 231.3315, places=4)
        self.assertAlmostEqual(financing["funding_gap"][0], 168.6685, places=4)
        self.assertAlmostEqual(financing["funding_gap"][1], 0.0)
        self.assertAlmostEqual(financing["funding_gap"][2], 0.0)
        self.assertAlmostEqual(financing["ending_cash"][0], 400.0)
        self.assertAlmostEqual(financing["ending_cash"][1], 751.98, places=4)
        self.assertAlmostEqual(financing["ending_cash"][2], 2172.5592, places=4)
        self.assertAlmostEqual(financing["planned_equity_total"], 200.0)
        self.assertAlmostEqual(financing["cumulative_funding_gap"], 168.6685, places=4)
        self.assertAlmostEqual(financing["total_external_financing_required"], 368.6685, places=4)

        # 钩稽关系：毛利 = 收入 - 成本；EBITDA = 毛利 - 费用；FCF = 净利 + D&A - ΔNWC - 资本开支；累计缺口 = 各年缺口之和
        for i in range(3):
            self.assertAlmostEqual(forecast["gross_profit"][i], forecast["revenue"][i] - forecast["cogs"][i], places=3)
            self.assertAlmostEqual(forecast["ebitda"][i], forecast["gross_profit"][i] - forecast["total_opex"][i], places=3)
            self.assertAlmostEqual(
                forecast["fcf"][i],
                forecast["net_income"][i] + forecast["da"][i] - forecast["delta_nwc"][i] - forecast["capex"][i],
                places=3,
            )
            self.assertGreaterEqual(financing["ending_cash"][i], financing["minimum_cash"] - 1e-9)
        self.assertAlmostEqual(financing["cumulative_funding_gap"], sum(financing["funding_gap"]), places=4)

        sens = data["sensitivity"]
        self.assertEqual(len(sens["rows"]), 10)
        self.assertEqual([row["driver"] for row in sens["rows"]],
                         ["revenue", "revenue", "gross_margin", "gross_margin", "opex", "opex",
                          "new_customers", "new_customers", "churn", "churn"])
        base = sens["base"]
        self.assertAlmostEqual(base["final_year_revenue"], 4301.8)
        self.assertAlmostEqual(base["final_year_ebitda"], 2107.296)
        self.assertAlmostEqual(base["cumulative_fcf"], 1503.8907, places=4)
        self.assertAlmostEqual(base["total_funding_gap"], 168.6685, places=4)
        self.assertAlmostEqual(base["cumulative_fcf"], sum(forecast["fcf"]), places=4)
        rev_down = sens["rows"][0]
        self.assertEqual(rev_down["driver"], "revenue")
        self.assertAlmostEqual(rev_down["delta"], -0.1)
        self.assertEqual(rev_down["change"], "-10.0%")
        self.assertAlmostEqual(rev_down["scenario"]["final_year_revenue"], 3871.62, places=3)
        self.assertAlmostEqual(rev_down["scenario"]["final_year_ebitda"], 1797.5664, places=3)
        self.assertAlmostEqual(rev_down["scenario"]["cumulative_fcf"], 1131.1767, places=3)
        self.assertAlmostEqual(rev_down["scenario"]["total_funding_gap"], 213.8016, places=3)
        self.assertAlmostEqual(rev_down["delta_vs_base"]["final_year_revenue"], -430.18, places=3)
        rev_up = sens["rows"][1]
        self.assertEqual(rev_up["change"], "+10.0%")
        self.assertAlmostEqual(rev_up["scenario"]["final_year_revenue"], 4731.98, places=3)
        self.assertAlmostEqual(rev_up["scenario"]["final_year_ebitda"], 2417.0256, places=3)
        # 敏感性内部一致性：高收入情景的末年收入 = 基准 × 1.1；更高收入的累计缺口不应高于基准
        self.assertAlmostEqual(rev_up["scenario"]["final_year_revenue"], base["final_year_revenue"] * 1.1, places=3)
        self.assertLess(rev_up["scenario"]["total_funding_gap"], base["total_funding_gap"])
        # 毛利率变动不改变收入
        gm_down = sens["rows"][2]
        self.assertAlmostEqual(gm_down["scenario"]["final_year_revenue"], base["final_year_revenue"], places=3)
        self.assertAlmostEqual(gm_down["delta_vs_base"]["final_year_ebitda"], -215.09, places=3)
        churn_rows = [row for row in sens["rows"] if row["driver"] == "churn"]
        self.assertEqual([row["change"] for row in churn_rows], ["-5.0pp", "+5.0pp"])

        self.assertEqual(len(data["warnings"]), 1)
        self.assertIn("累计仍有 168.67", data["warnings"][0])
        self.assertIn("缺口", data["warnings"][0])

    def test_sample_markdown_and_cli_behaviour(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sample_copy = write_json(tmp_path / "plan.json", self.sample)
            markdown_path = tmp_path / "out" / "model.md"
            result = run_cli(BP_MODEL, "--input", sample_copy, "--format", "markdown", "--output", markdown_path,
                             cwd=tmp_path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")
            text = markdown_path.read_text(encoding="utf-8")
            stdout_text = run_cli(BP_MODEL, "--input", sample_copy, "--format", "markdown", cwd=tmp_path).stdout
            self.assertEqual(text, stdout_text)

            self.assertTrue(text.startswith("# 云检 QualityAI（虚构示例） · 商业计划测算结果"))
            for heading in [
                "## 结论速览",
                "## 一、市场规模（TAM / SAM / SOM）",
                "## 二、单位经济",
                "## 三、财务预测（2026–2028，3 年）",
                "### 3.1 客户与收入驱动",
                "### 3.2 利润表（管理口径）",
                "### 3.3 营运资本与现金流",
                "## 四、融资缺口与现金",
                "## 五、敏感性分析",
                "## 六、关键假设与默认值",
                "## 七、口径与限制",
                "## 八、自检与警示",
            ]:
                self.assertIn(heading, text)
            for fragment in [
                "不是对未来业绩的预测或保证",
                "240,000.00 万元",
                "59,400.00 万元",
                "5,346.00 万元",
                "9.60x",
                "12.50 个月",
                "4,301.80",
                "2,107.30",
                "168.67",
                "368.67",
                "收入（ARPU / 价格） +10.0%",
                "年流失率 +5.0pp",
                "累计仍有 168.67",
                "默认值使用记录：无",
            ]:
                self.assertIn(fragment, text)
            # 至少存在一条 Markdown 表格分隔行与若干数据行
            table_lines = [line for line in text.splitlines() if line.startswith("|")]
            self.assertGreater(len(table_lines), 60)
            self.assertTrue(any(line.startswith("| --- ") for line in table_lines))

            # 默认格式为 JSON
            default_result = run_cli(BP_MODEL, "--input", sample_copy, cwd=tmp_path)
            self.assertEqual(default_result.returncode, 0, default_result.stderr)
            self.assertEqual(json.loads(default_result.stdout)["meta"]["project"], "云检 QualityAI（虚构示例）")

            # 输出存在保护
            exists = run_cli(BP_MODEL, "--input", sample_copy, "--format", "markdown", "--output", markdown_path,
                             cwd=tmp_path)
            self.assertEqual(exists.returncode, 2)
            self.assertIn("已存在", exists.stderr)
            forced = run_cli(BP_MODEL, "--input", sample_copy, "--format", "markdown", "--output", markdown_path,
                             "--force", cwd=tmp_path)
            self.assertEqual(forced.returncode, 0, forced.stderr)
            # 不能覆盖输入文件
            same = run_cli(BP_MODEL, "--input", sample_copy, "--output", sample_copy, "--force", cwd=tmp_path)
            self.assertEqual(same.returncode, 2)
            self.assertIn("不能与输入文件相同", same.stderr)
            self.assertEqual(json.loads(sample_copy.read_text(encoding="utf-8"))["meta"]["project"],
                             "云检 QualityAI（虚构示例）")

            # 不存在的输入
            missing = run_cli(BP_MODEL, "--input", tmp_path / "nope.json", cwd=tmp_path)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("输入文件不存在", missing.stderr)
            # 非法 JSON
            bad = write_text(tmp_path / "bad.json", "{not json")
            bad_result = run_cli(BP_MODEL, "--input", bad, cwd=tmp_path)
            self.assertEqual(bad_result.returncode, 2)
            self.assertIn("输入 JSON 解析失败", bad_result.stderr)
            self.assertNotIn("Traceback", bad_result.stderr)

    def test_direct_mode_defaults_and_cash_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data = self.direct_input()
            payload = self.bp(tmp_path, data)
            self.assertIsNone(payload["market"])
            self.assertIsNone(payload["forecast"]["customers"])
            self.assertEqual(payload["meta"]["years"], 3)
            self.assertEqual(payload["forecast"]["years"], [2026, 2027, 2028])
            forecast = payload["forecast"]
            self.assertEqual(forecast["revenue"], [100.0, 250.0, 500.0])
            self.assertEqual(forecast["gross_profit"], [50.0, 125.0, 250.0])
            self.assertEqual(forecast["ebitda"], [-70.0, -35.0, 40.0])
            self.assertEqual(forecast["ebit"], [-75.0, -41.0, 33.0])
            # 亏损结转：2026 亏 75、2027 再亏 41 → 累计 116；2028 EBIT 33 全部抵扣，税为 0，剩余 83
            self.assertEqual(forecast["taxable_income"], [0.0, 0.0, 0.0])
            self.assertEqual(forecast["taxes"], [0.0, 0.0, 0.0])
            self.assertEqual(forecast["net_income"], [-75.0, -41.0, 33.0])
            self.assertEqual(forecast["loss_carryforward_end"], [75.0, 116.0, 83.0])
            self.assertAlmostEqual(forecast["nwc"][0], 4.1096, places=4)
            self.assertAlmostEqual(forecast["nwc"][1], 10.274, places=4)
            self.assertAlmostEqual(forecast["fcf"][0], -79.1096, places=3)
            self.assertAlmostEqual(forecast["fcf"][1], -56.1644, places=3)
            self.assertAlmostEqual(forecast["fcf"][2], 9.726, places=3)
            financing = payload["financing"]
            self.assertAlmostEqual(financing["funding_gap"][0], 109.1096, places=3)
            self.assertAlmostEqual(financing["funding_gap"][1], 56.1644, places=3)
            self.assertAlmostEqual(financing["funding_gap"][2], 0.0)
            self.assertEqual(financing["ending_cash"], [80.0, 80.0, 89.726])
            self.assertAlmostEqual(financing["cumulative_funding_gap"], 165.274, places=3)
            self.assertAlmostEqual(financing["total_external_financing_required"], 165.274, places=3)

            # 直接模式敏感性只有 3 个驱动 × 2 = 6 行，不出现 new_customers / churn
            drivers = [row["driver"] for row in payload["sensitivity"]["rows"]]
            self.assertEqual(drivers, ["revenue", "revenue", "gross_margin", "gross_margin", "opex", "opex"])
            self.assertEqual(payload["sensitivity"]["rows"][0]["change"], "-10.0%")
            self.assertEqual(payload["sensitivity"]["rows"][2]["change"], "-5.0pp")

            # 默认值全部显式记录；直接模式不记录未使用的客户/流失敏感性默认值
            defaults_text = " ".join(payload["defaults_applied"])
            self.assertIn("meta.years 未提供，默认按 3 年测算", defaults_text)
            self.assertIn("unit_economics.targets.ltv_to_cac_min", defaults_text)
            self.assertIn("financing.planned_equity", defaults_text)
            self.assertIn("sensitivity.revenue 未提供，默认 ±10%", defaults_text)
            # 直接模式输入已提供营运资本/资本开支/折旧，不应误报为默认值
            self.assertNotIn("working_capital", defaults_text)
            self.assertNotIn("capex 未提供", defaults_text)
            self.assertNotIn("sensitivity.new_customers", defaults_text)
            self.assertNotIn("sensitivity.churn_pp", defaults_text)

            warnings_text = " ".join(payload["warnings"])
            self.assertIn("LTV / CAC", warnings_text)
            self.assertIn("CAC 回收期", warnings_text)
            self.assertIn("累计仍有 165.27", warnings_text)
            self.assertIn("165.27", warnings_text)

            markdown = run_cli(BP_MODEL, "--input", tmp_path / "input.json", "--format", "markdown",
                               cwd=tmp_path).stdout
            self.assertIn("### 3.1 利润表（管理口径）", markdown)
            self.assertIn("### 3.2 营运资本与现金流", markdown)
            self.assertNotIn("客户与收入驱动", markdown)
            self.assertNotIn("3.3 营运资本", markdown)
            self.assertIn("未提供 market 输入", markdown)
            self.assertIn("直接模式：营业收入 = revenue_path 给定值", markdown)
            self.assertNotIn("年流失率 ±5.0pp", markdown)

    def test_minimal_input_applies_documented_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            minimal = {
                "meta": {"project": "Minimal", "currency": "CNY", "unit": "万元", "start_year": 2026},
                "unit_economics": {"arpu_annual": 5, "gross_margin": 0.6, "cac": 4, "annual_churn_rate": 0.2},
                "revenue": {"mode": "direct", "revenue_path": [10, 20, 30]},
                "costs": {"opex": {"rd": 8}},
                "tax_rate": 0.25,
                "starting_cash": 20,
                "minimum_cash": 10,
            }
            payload = self.bp(tmp_path, minimal)
            self.assertEqual(payload["forecast"]["years"], [2026, 2027, 2028])
            self.assertEqual(payload["forecast"]["da"], [0.0, 0.0, 0.0])
            self.assertEqual(payload["forecast"]["capex"], [0.0, 0.0, 0.0])
            self.assertEqual(payload["forecast"]["nwc"], [0.0, 0.0, 0.0])
            self.assertEqual(payload["financing"]["planned_equity"], [0.0, 0.0, 0.0])
            self.assertEqual(payload["forecast"]["opex"]["rd"], [8.0, 8.0, 8.0])
            self.assertAlmostEqual(payload["forecast"]["revenue"][0], 10.0)
            self.assertAlmostEqual(payload["forecast"]["ebitda"][0], 6.0 - 8.0)
            defaults_text = " ".join(payload["defaults_applied"])
            for expected in ["meta.years", "capex 未提供", "da 未提供", "working_capital.receivable_days",
                             "financing.planned_equity", "sensitivity.opex"]:
                self.assertIn(expected, defaults_text)
            # 单位经济参考门槛默认 3x / 18 个月，应体现在输出而非隐藏
            self.assertEqual(payload["unit_economics"]["targets"],
                             {"ltv_to_cac_min": 3.0, "cac_payback_months_max": 18.0})
            # BOM 输入也应可读
            bom_path = tmp_path / "bom.json"
            bom_path.write_text(chr(65279) + json.dumps(minimal, ensure_ascii=False), encoding="utf-8", newline="")
            bom = run_cli(BP_MODEL, "--input", bom_path, cwd=tmp_path)
            self.assertEqual(bom.returncode, 0, bom.stderr)
            self.assertEqual(json.loads(bom.stdout)["meta"]["project"], "Minimal")

    def test_five_year_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data = {
                "meta": {"project": "FiveYear", "currency": "CNY", "unit": "万元", "start_year": 2026, "years": 5},
                "unit_economics": {"arpu_annual": 10, "gross_margin": 0.5, "cac": 20, "annual_churn_rate": 0.2},
                "revenue": {"mode": "direct", "revenue_path": [100, 200, 300, 400, 500]},
                "costs": {"opex": {"rd": 60}},
                "capex": 10,
                "da": 2,
                "tax_rate": 0.2,
                "starting_cash": 100,
                "minimum_cash": 50,
            }
            payload = self.bp(tmp_path, data)
            forecast = payload["forecast"]
            self.assertEqual(forecast["years"], [2026, 2027, 2028, 2029, 2030])
            self.assertEqual(forecast["revenue"], [100.0, 200.0, 300.0, 400.0, 500.0])
            self.assertEqual(forecast["ebitda"], [-10.0, 40.0, 90.0, 140.0, 190.0])
            self.assertEqual(forecast["ebit"], [-12.0, 38.0, 88.0, 138.0, 188.0])
            # 2026 亏损 12 → 2027 应税 26（税 5.2）→ 2028 应税 88（税 17.6）
            self.assertEqual(forecast["taxable_income"], [0.0, 26.0, 88.0, 138.0, 188.0])
            self.assertEqual(forecast["taxes"], [0.0, 5.2, 17.6, 27.6, 37.6])
            self.assertEqual(forecast["net_income"], [-12.0, 32.8, 70.4, 110.4, 150.4])
            self.assertEqual(forecast["fcf"], [-20.0, 24.8, 62.4, 102.4, 142.4])
            self.assertEqual(payload["financing"]["ending_cash"], [80.0, 104.8, 167.2, 269.6, 412.0])
            self.assertEqual(payload["financing"]["cumulative_funding_gap"], 0.0)
            self.assertAlmostEqual(payload["sensitivity"]["base"]["final_year_revenue"], 500.0)
            self.assertAlmostEqual(payload["sensitivity"]["base"]["final_year_ebitda"], 190.0)
            markdown = run_cli(BP_MODEL, "--input", tmp_path / "input.json", "--format", "markdown",
                               cwd=tmp_path).stdout
            self.assertIn("## 三、财务预测（2026–2030，5 年）", markdown)
            self.assertIn("末年收入（2030）", markdown)
            self.assertIn("2026–2030", markdown)

    def test_market_bottom_up_method(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            data = copy.deepcopy(self.sample)
            del data["market"]["som"]["share_of_sam"]
            payload = self.bp(tmp_path, data)
            som = payload["market"]["som"]
            self.assertEqual(som["method"], "bottom_up")
            self.assertIsNone(som["share_of_sam"])
            self.assertEqual(som["value"], 5600.0)
            self.assertEqual(som["bottom_up_value"], 5600.0)
            self.assertAlmostEqual(som["computed_share_of_sam"], 5600.0 / 59400.0, places=4)
            checks = {check["check"]: check for check in payload["market"]["checks"]}
            self.assertIn("sam_top_down_vs_bottom_up", checks)
            self.assertNotIn("som_share_vs_bottom_up", checks)
            self.assertEqual(checks["final_year_revenue_vs_som"]["status"], "ok")
            # 仍应只有融资缺口警示，不应出现市场测算警示
            self.assertFalse(any("市场测算" in warning for warning in payload["warnings"]))

    def test_market_mismatch_and_som_above_sam_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # 自下而上 SAM 远高于自上而下 → 触发 SAM 交叉检查 attention
            mismatch = copy.deepcopy(self.sample)
            mismatch["market"]["bottom_up_sam"]["target_customers"] = 5000
            payload = self.bp(tmp_path, mismatch)
            checks = {check["check"]: check for check in payload["market"]["checks"]}
            self.assertEqual(checks["sam_top_down_vs_bottom_up"]["status"], "attention")
            self.assertAlmostEqual(checks["sam_top_down_vs_bottom_up"]["diff_pct"], (150000 - 59400) / 59400, places=4)
            self.assertTrue(any("SAM：自上而下 vs 自下而上" in warning for warning in payload["warnings"]))

            # 收紧容差后，1.01% 的 SAM 差异应被标为 attention
            strict = copy.deepcopy(self.sample)
            strict["market"]["tolerance"] = 0.001
            strict_payload = self.bp(tmp_path, strict)
            strict_checks = {check["check"]: check for check in strict_payload["market"]["checks"]}
            self.assertEqual(strict_checks["sam_top_down_vs_bottom_up"]["status"], "attention")
            self.assertEqual(strict_checks["som_share_vs_bottom_up"]["status"], "attention")

            # 自下而上 SOM 超过 SAM → 触发 som_le_sam attention 与警示
            overshoot = copy.deepcopy(self.sample)
            overshoot["market"]["som"] = {
                "bottom_up": {"target_customers": 2000, "penetration_rate": 1.0, "annual_revenue_per_customer": 40},
                "source": "测试假设：渗透率 100% 的极端情景",
                "evidence": "assumption",
            }
            over_payload = self.bp(tmp_path, overshoot)
            over_checks = {check["check"]: check for check in over_payload["market"]["checks"]}
            self.assertIn("som_le_sam", over_checks)
            self.assertEqual(over_checks["som_le_sam"]["status"], "attention")
            self.assertTrue(any("SOM 不应超过 SAM" in warning for warning in over_payload["warnings"]))
            self.assertEqual(over_payload["market"]["som"]["value"], 80000.0)

            # 末年收入超过 SOM → attention 与警示
            growth = copy.deepcopy(self.sample)
            growth["revenue"]["new_customers"] = [200, 500, 900]
            growth_payload = self.bp(tmp_path, growth)
            growth_checks = {check["check"]: check for check in growth_payload["market"]["checks"]}
            self.assertEqual(growth_checks["final_year_revenue_vs_som"]["status"], "attention")
            self.assertGreater(growth_checks["final_year_revenue_vs_som"]["ratio"], 1.0)
            self.assertTrue(any("超过 SOM" in warning for warning in growth_payload["warnings"]))

    def test_unit_economics_and_custom_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            weak = copy.deepcopy(self.sample)
            weak["unit_economics"]["cac"] = 200
            payload = self.bp(tmp_path, weak)
            checks = {check["metric"]: check for check in payload["unit_economics"]["checks"]}
            self.assertEqual(checks["ltv_to_cac"]["status"], "attention")
            self.assertEqual(checks["cac_payback_months"]["status"], "attention")
            self.assertAlmostEqual(checks["ltv_to_cac"]["value"], 288.0 / 200.0, places=4)
            self.assertAlmostEqual(checks["cac_payback_months"]["value"], 200.0 / (28.8 / 12), places=4)
            warning_text = " ".join(payload["warnings"])
            self.assertIn("LTV / CAC", warning_text)
            self.assertIn("CAC 回收期", warning_text)

            strict = copy.deepcopy(self.sample)
            strict["unit_economics"]["targets"] = {"ltv_to_cac_min": 20, "cac_payback_months_max": 5}
            strict_payload = self.bp(tmp_path, strict)
            strict_checks = {check["metric"]: check for check in strict_payload["unit_economics"]["checks"]}
            self.assertEqual(strict_checks["ltv_to_cac"]["status"], "attention")
            self.assertEqual(strict_checks["ltv_to_cac"]["threshold"], ">= 20x")
            self.assertEqual(strict_checks["cac_payback_months"]["threshold"], "<= 5 个月")
            self.assertNotIn("unit_economics.targets.ltv_to_cac_min 未提供",
                             " ".join(strict_payload["defaults_applied"]))

    def test_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def mutated(mutator):
                data = copy.deepcopy(self.sample)
                mutator(data)
                return data

            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d.__setitem__("mystery", 1)),
                "未知字段 mystery",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["unit_economics"].__setitem__("gross_margins", 0.7)),
                "未知字段 gross_margins",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["unit_economics"].__setitem__("gross_margin", 1.2)),
                "unit_economics.gross_margin",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["unit_economics"].__setitem__("gross_margin", 0)),
                "unit_economics.gross_margin",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["unit_economics"].__setitem__("cac", 0)),
                "unit_economics.cac",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["meta"].pop("project")),
                "meta.project",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["meta"].__setitem__("years", 2)),
                "meta.years",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["meta"].__setitem__("start_year", "2026")),
                "meta.start_year",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["revenue"].__setitem__("new_customers", [20, 45])),
                "列表长度必须等于测算年数 3",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["revenue"].__setitem__("new_customers", [-1, 10, 20])),
                "revenue.new_customers[0]",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["costs"].__setitem__("opex", {})),
                "costs.opex",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["costs"]["opex"].__setitem__("rd", [320, 360])),
                "costs.opex.rd",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["costs"]["opex"].__setitem__("rd", [-1, 2, 3])),
                "costs.opex.rd[0]",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d.__setitem__("capex", [40, -1, 50])),
                "capex[1]",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d.__setitem__("tax_rate", 1.5)),
                "tax_rate",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["financing"].__setitem__("planned_equity", [200, 0])),
                "financing.planned_equity",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["market"]["tam"].__setitem__("evidence", "rumor")),
                "market.tam.evidence",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["market"].__setitem__("som", {"source": "测试", "evidence": "assumption"})),
                "market.som",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["market"]["sam"].pop("source")),
                "market.sam.source",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["market"]["som"]["bottom_up"].__setitem__("penetration_rate", 1.5)),
                "market.som.bottom_up.penetration_rate",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["sensitivity"].__setitem__("gross_margin", 0.6)),
                "sensitivity.gross_margin",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["sensitivity"].__setitem__("churn_pp", 0.1)),
                "sensitivity.churn_pp",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d["sensitivity"].__setitem__("revenue", 0)),
                "sensitivity.revenue",
            )
            self.assert_bp_error(
                tmp_path,
                mutated(lambda d: d.__setitem__("tax_rate", float("nan"))),
                "必须是有限数字",
            )
            # 缺少必填节
            data = copy.deepcopy(self.sample)
            del data["costs"]
            self.assert_bp_error(tmp_path, data, "costs")
            # 根节点不是对象
            not_object = write_json(tmp_path / "list.json", [1, 2, 3])
            result = run_cli(BP_MODEL, "--input", not_object, cwd=tmp_path)
            self.assertEqual(result.returncode, 2)
            self.assertIn("输入根节点必须是 JSON 对象", result.stderr)
            # 错误不会被静默忽略，且不会留下输出文件
            self.assertFalse((tmp_path / "bad_input.json").is_file() and result.returncode == 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

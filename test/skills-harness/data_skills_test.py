#!/usr/bin/env python3
"""Guncat Skills v2 数据类技能回归测试：data-analysis / data-report / scientific-visualization。

运行：
  python3 -m unittest discover -s test/skills-harness -p 'data_skills_test.py' -v
只依赖本机 Python（标准库 + openpyxl + matplotlib/Pillow/pypdf）；不联网、不需要设备。
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
DA = SKILLS / "data-analysis" / "scripts"
DR = SKILLS / "data-report" / "scripts"
SV = SKILLS / "scientific-visualization" / "scripts"
# 不在技能源目录写 __pycache__（skills.py check 会拒绝 .pyc/__pycache__）
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")


def run(script: Path, *args, cwd: Path = ROOT, timeout: int = 120, check: bool = False):
    proc = subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=ENV, timeout=timeout,
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"{script.name} exited {proc.returncode}\nSTDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}")
    return proc


def run_json(script: Path, *args, cwd: Path = ROOT, expect_code: int | None = 0, timeout: int = 120):
    proc = run(script, *args, cwd=cwd, timeout=timeout)
    if expect_code is not None and proc.returncode != expect_code:
        raise AssertionError(f"{script.name} expected exit {expect_code}, got {proc.returncode}\nSTDOUT:\n{proc.stdout[-2500:]}\nSTDERR:\n{proc.stderr[-1500:]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"{script.name} did not print JSON: {exc}\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}")


def write_csv(path: Path, header: list[str], rows: list[list]):
    import csv
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


# ============================================================================
# data-analysis：纯标准库脚本
# ============================================================================

class DataAnalysisToolkitTest(unittest.TestCase):
    def test_funnel_rates_and_two_bottlenecks(self):
        out = run_json(DA / "analysis_toolkit.py", "funnel", "曝光=10000", "点击=3200", "加购=890", "下单=210")
        self.assertEqual([r["count"] for r in out["rows"]], [10000, 3200, 890, 210])
        self.assertAlmostEqual(out["rows"][1]["step_conv"], 0.32, places=4)
        self.assertAlmostEqual(out["overall_conv"], 0.021, places=4)
        self.assertEqual(out["rows"][2]["loss"], 2310)
        self.assertEqual(out["worst_step_by_rate"], "下单")
        self.assertEqual(out["worst_step_by_loss"], "点击")
        # 人数回流必须报错而不是静默计算
        bad = run(DA / "analysis_toolkit.py", "funnel", "曝光=100", "点击=120", cwd=ROOT)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("大于上一步", bad.stdout)

    def test_paired_binary_exact_and_bootstrap(self):
        args = ["ab_paired_binary", "--both_correct", "100", "--treatment_only", "20",
                "--control_only", "15", "--both_wrong", "10", "--bootstrap", "5000", "--seed", "7"]
        out = run_json(DA / "analysis_toolkit.py", *args)
        self.assertEqual(out["pairs"], 145)
        self.assertEqual(out["discordant_pairs"], 35)
        self.assertAlmostEqual(out["treatment_rate"], 120 / 145, places=4)
        self.assertAlmostEqual(out["control_rate"], 115 / 145, places=4)
        self.assertAlmostEqual(out["abs_diff"], 5 / 145, places=4)
        self.assertAlmostEqual(out["mcnemar_exact_two_sided_p"], 0.49956, places=4)
        lo, hi = out["ci_abs_paired_bootstrap"]
        self.assertLessEqual(lo, out["abs_diff"])
        self.assertGreaterEqual(hi, out["abs_diff"])
        self.assertLess(lo, 0)
        self.assertFalse(out["raw_significant"])
        self.assertEqual(out["bootstrap_repetitions"], 5000)
        # 同 seed 可复现
        again = run_json(DA / "analysis_toolkit.py", *args)
        self.assertEqual(out["ci_abs_paired_bootstrap"], again["ci_abs_paired_bootstrap"])
        # 明显差异：treatment_only 远大于 control_only → 显著
        strong = run_json(DA / "analysis_toolkit.py", "ab_paired_binary", "--both_correct", "40",
                          "--treatment_only", "45", "--control_only", "5", "--both_wrong", "10")
        self.assertTrue(strong["raw_significant"])
        self.assertGreater(strong["mcnemar_exact_two_sided_p"], 0)
        self.assertLess(strong["mcnemar_exact_two_sided_p"], 0.001)
        self.assertEqual(strong["ci_abs_paired_bootstrap"][0] > 0, True)
        # 负数/空表拒绝
        bad = run(DA / "analysis_toolkit.py", "ab_paired_binary", "--both_correct", "0", "--treatment_only", "0",
                  "--control_only", "0", "--both_wrong", "0", cwd=ROOT)
        self.assertEqual(bad.returncode, 2)

    def test_ab_rate_srm_mde_and_p_adjust(self):
        rate = run_json(DA / "analysis_toolkit.py", "ab_rate", "--nA", "1000", "--xA", "120", "--nB", "1000", "--xB", "135", "--ratio", "1:1")
        self.assertAlmostEqual(rate["rate_A"], 0.12)
        self.assertAlmostEqual(rate["rate_B"], 0.135)
        self.assertAlmostEqual(rate["abs_diff"], 0.015)
        self.assertFalse(rate["significant"])
        self.assertIsNotNone(rate["srm"])
        self.assertFalse(rate["srm"]["srm_violation"])
        srm = run_json(DA / "analysis_toolkit.py", "srm", "--nA", "1200", "--nB", "800", "--ratio", "1:1")
        self.assertTrue(srm["srm_violation"])
        self.assertLess(srm["p"], 0.001)
        mde = run_json(DA / "analysis_toolkit.py", "mde", "--n", "1000", "--base", "0.10")
        self.assertGreater(mde["rel_mde"], 0.3)
        self.assertAlmostEqual(mde["abs_mde"], mde["rel_mde"] * 0.10, places=3)
        adj = run_json(DA / "analysis_toolkit.py", "p_adjust", "--pvalues", "0.012,0.034,0.2", "--method", "holm")
        self.assertEqual(adj["adjusted_pvalues"], [0.036, 0.068, 0.2])
        self.assertEqual(adj["reject_adjusted"], [True, False, False])
        adj2 = run_json(DA / "analysis_toolkit.py", "p_adjust", "--pvalues", "0.01,0.04", "--method", "bonferroni")
        self.assertEqual(adj2["adjusted_pvalues"], [0.02, 0.08])
        bad = run(DA / "analysis_toolkit.py", "p_adjust", "--pvalues", "0.2,1.3", cwd=ROOT)
        self.assertEqual(bad.returncode, 2)


class EvidenceAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        write_csv(self.dir / "orders.csv", ["id", "user", "amount", "status"], [
            ["1", "U1", "120", "ok"], ["2", "U1", "80", "ok"],
            ["3", "U2", "50", "ok"], ["4", "U3", "100", "ok"], ["5", "U3", "40", "ok"], ["6", "U4", "30", "blocked"],
        ])

    def tearDown(self):
        self.tmp.cleanup()

    def test_rule_check_groups_before_threshold(self):
        out = run_json(DA / "evidence_audit.py", "rule-check", "--input", "orders.csv", "--keys", "user",
                       "--metric", "amount", "--op", "gt", "--threshold", "150", cwd=self.dir)
        self.assertTrue(out["ok"])
        self.assertEqual(out["row_count"], 6)
        self.assertEqual(out["group_count"], 4)
        self.assertEqual(out["candidate_group_count"], 2)
        self.assertEqual(out["violation_count"], 1)
        self.assertEqual(out["violations"][0]["key"], {"user": "U1"})
        self.assertAlmostEqual(out["violations"][0]["aggregate"], 200.0)
        self.assertEqual(out["compliant_split_count"], 1)  # U3 两行合计 140 未越界
        self.assertEqual([e["row"] for e in out["violations"][0]["evidence"]], [2, 3])

    def test_set_audit_and_reconcile(self):
        spec = {"sets": {"高额": [{"field": "amount", "op": "gt", "value": "60"}],
                         "正常": [{"field": "status", "op": "eq", "value": "ok"}]}}
        (self.dir / "sets.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = run_json(DA / "evidence_audit.py", "set-audit", "--input", "orders.csv", "--id", "id", "--spec", "sets.json", cwd=self.dir)
        self.assertEqual(out["sets"]["高额"]["ids"], ["1", "2", "4"])
        self.assertEqual(out["sets"]["正常"]["size"], 5)
        self.assertEqual(out["intersections"]["正常&高额"]["size"], 3)
        self.assertEqual(out["union"]["size"], 5)
        claims = {"tolerance": 0.01, "claims": [
            {"name": "营收合计", "reported": 1350, "components": [1200, 150]},
            {"name": "坏例子", "reported": 1300, "components": [1200, 99]},
        ]}
        (self.dir / "claims.json").write_text(json.dumps(claims, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "evidence_audit.py", "reconcile", "--spec", "claims.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        out = json.loads(proc.stdout)
        self.assertFalse(out["ok"])
        checks = {c["name"]: c for c in out["checks"]}
        self.assertTrue(checks["营收合计"]["pass"])
        self.assertFalse(checks["坏例子"]["pass"])
        self.assertAlmostEqual(checks["坏例子"]["delta"], 1.0)

    def test_record_reconcile(self):
        write_csv(self.dir / "artifact.csv", ["id", "user", "amount", "status"], [
            ["1", "U1", "120", "ok"], ["2", "U1", "80", "ok"],
            ["3", "U2", "50", "ok"], ["4", "U3", "100", "ok"], ["5", "U3", "40", "ok"], ["6", "U4", "30", "blocked"],
        ])
        ok = run_json(DA / "evidence_audit.py", "record-reconcile", "--source", "orders.csv", "--output", "artifact.csv",
                      "--keys", "id", "--fields", "user,amount,status", cwd=self.dir)
        self.assertTrue(ok["ok"])
        write_csv(self.dir / "bad.csv", ["id", "user", "amount", "status"], [
            ["1", "U1", "120", "ok"], ["2", "U9", "80", "ok"], ["3", "U2", "50", "ok"],
        ])
        proc = run(DA / "evidence_audit.py", "record-reconcile", "--source", "orders.csv", "--output", "bad.csv",
                   "--keys", "id", "--fields", "user,amount,status", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        out = json.loads(proc.stdout)
        self.assertEqual(len(out["only_source"]), 3)
        self.assertEqual(len(out["value_mismatches"]), 1)
        self.assertEqual(out["value_mismatches"][0]["field"], "user")


class TimeWindowAndGuardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from openpyxl import Workbook
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        wb = Workbook()
        specs = {
            "单日点事件": [("2025-01-01", "2025-01-01"), ("2025-01-02", "2025-01-02")],
            "互不重叠": [("2025-01-01", "2025-01-07"), ("2025-01-08", "2025-01-14")],
            "重叠期间": [("2025-01-01", "2025-01-10"), ("2025-01-05", "2025-01-15")],
            "累计快照": [("2025-01-01", "2025-01-10"), ("2025-01-01", "2025-01-20")],
        }
        first = True
        for name, intervals in specs.items():
            ws = wb.active if first else wb.create_sheet()
            first = False
            ws.title = name
            ws.append(["对象", "开始日期", "结束日期", "值"])
            for i, (start, end) in enumerate(intervals, 1):
                ws.append([f"O{i}", start, end, i * 10])
        wb.save(cls.dir / "windows.xlsx")
        # 单日期列 → 点事件
        wb2 = Workbook()
        ws = wb2.active
        ws.title = "日表"
        ws.append(["日期", "值"])
        ws.append(["2025-01-01", 1]); ws.append(["2025-01-02", 2])
        wb2.save(cls.dir / "single.xlsx")
        # 现金流：经营流入小计少 100 → 异常
        wb3 = Workbook()
        ws = wb3.active
        ws.title = "现金流量表"
        ws.append(["项目", "本期金额"])
        ws.append(["一、经营活动产生的现金流量：", ""])
        ws.append(["销售商品、提供劳务收到的现金", 1000])
        ws.append(["收到的其他与经营活动有关的现金", 100])
        ws.append(["现金流入小计", 1200])
        ws.append(["购买商品、接受劳务支付的现金", 600])
        ws.append(["支付给职工以及为职工支付的现金", 300])
        ws.append(["现金流出小计", 900])
        ws.append(["经营活动产生的现金流量净额", 250])
        ws.append(["二、投资活动产生的现金流量：", ""])
        ws.append(["收回投资收到的现金", 50])
        ws.append(["现金流入小计", 50])
        ws.append(["购建固定资产支付的现金", 20])
        ws.append(["现金流出小计", 20])
        ws.append(["投资活动产生的现金流量净额", 30])
        ws.append(["三、筹资活动产生的现金流量：", ""])
        ws.append(["吸收投资收到的现金", 0])
        ws.append(["现金流入小计", 0])
        ws.append(["偿还债务支付的现金", 0])
        ws.append(["现金流出小计", 0])
        ws.append(["筹资活动产生的现金流量净额", 0])
        ws.append(["四、现金及现金等价物净增加额", 280])
        ws.append(["期初现金及现金等价物余额", 200])
        ws.append(["期末现金及现金等价物余额", 480])
        wb3.save(cls.dir / "cashflow.xlsx")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_time_window_types(self):
        expected = {"单日点事件": "point_events", "互不重叠": "non_overlapping_periods",
                    "重叠期间": "overlapping_periods", "累计快照": "cumulative_snapshots"}
        for sheet, kind in expected.items():
            out = run_json(DA / "time_window_audit.py", "windows.xlsx", "--sheet", sheet,
                           "--start-column", "开始日期", "--end-column", "结束日期", cwd=self.dir)
            self.assertEqual(out["derived_type"], kind, msg=f"{sheet}: {out.get('derived_type')}")
            self.assertEqual(out["record_count"], 2)
        single = run_json(DA / "time_window_audit.py", "single.xlsx", "--sheet", "日表", "--start-column", "日期", cwd=self.dir)
        self.assertEqual(single["derived_type"], "point_events")
        self.assertTrue(single["single_column_mode"])
        self.assertTrue(single["can_compare"])
        bad = run(DA / "time_window_audit.py", "windows.xlsx", "--sheet", "互不重叠", "--start-column", "不存在", cwd=self.dir)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("找不到时间列", bad.stderr)

    def _base_plan(self):
        return {
            "context": {
                "change_analysis": True, "actual_config_known": False,
                "post_change_data_available": False, "objective_impaired": False,
                "primary_objectives": [], "response_evidence_type": "none",
                "time_window_type": "non_overlapping_periods", "time_fields_present": True,
                "time_source_audits": [{"source_path": "windows.xlsx", "sheet": "互不重叠", "header_row": 1,
                                        "start_column": "开始日期", "end_column": "结束日期"}],
                "time_record_count": 2,
            },
            "actions": [
                {"name": "先核验当前配置", "phase": "P0", "change_family": "verify", "action": "verify",
                 "execution_status": "verify", "impact_direction": "none", "object_identity_known": True},
            ],
        }

    def test_decision_guard_pass_and_fail(self):
        plan = self._base_plan()
        (self.dir / "plan_ok.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "decision_guard.py", "plan_ok.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)
        # 时间窗伪造：record_count 与源表不符 + 类型不一致
        bad = self._base_plan()
        bad["context"]["time_record_count"] = 1
        bad["context"]["time_window_type"] = "point_events"
        (self.dir / "plan_bad_time.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "decision_guard.py", "plan_bad_time.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("time_record_count", proc.stdout)
        self.assertIn("不一致", proc.stdout)
        # 配置未知仍给数值化控制动作 + 立即执行
        bad2 = self._base_plan()
        bad2["context"]["change_analysis"] = False
        bad2["context"]["time_fields_present"] = False
        bad2["context"]["time_window_type"] = "unknown"
        bad2["actions"] = [{
            "name": "立即降价 20%", "phase": "P1", "change_family": "price", "action": "decrease",
            "execution_status": "immediate", "impact_direction": "decrease",
            "object_identity_known": True, "relative_change": -0.2,
            "relative_basis_type": "historical_response", "relative_basis_evidence": "去年平均",
        }]
        (self.dir / "plan_bad_action.json").write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "decision_guard.py", "plan_bad_action.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("实际配置未知", proc.stdout)
        self.assertIn("relative_change", proc.stdout)

    def test_decision_guard_imports_sibling_from_other_launch_cwd(self):
        plan = self._base_plan()
        (self.dir / "runpy_plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-c",
             "import runpy, sys; sys.argv=[sys.argv[1], sys.argv[2]]; runpy.run_path(sys.argv[0], run_name='__main__')",
             str(DA / "decision_guard.py"), "runpy_plan.json"],
            cwd=self.dir, capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_final_advice_guard(self):
        plan = self._base_plan()
        plan["actions"] = [{
            "name": "条件式缩减低效预算", "phase": "P1", "change_family": "budget", "action": "decrease",
            "execution_status": "conditional", "impact_direction": "decrease",
            "object_identity_known": True, "trigger_condition": "承接验证达标后",
        }]
        (self.dir / "plan_advice.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        (self.dir / "draft_bad.md").write_text("建议立即将预算下调 20%，预计下月恢复到 30% 增长。", encoding="utf-8")
        proc = run(DA / "final_advice_guard.py", "draft_bad.md", "plan_advice.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL", proc.stdout)
        self.assertIn("立即", proc.stdout)
        (self.dir / "draft_ok.md").write_text("当前实际配置未知，先核验当前配置与对象身份；承接验证通过后再按条件式方案分阶段调整，并保留对照与回滚条件。", encoding="utf-8")
        proc = run(DA / "final_advice_guard.py", "draft_ok.md", "plan_advice.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout)
        self.assertIn("PASS", proc.stdout)

    def test_cashflow_audit(self):
        out = run_json(DA / "cashflow_audit.py", "cashflow.xlsx", "--output", "cf.json", "--markdown-output", "cf.md", cwd=self.dir)
        self.assertEqual(out["check_count"], 11)
        self.assertEqual(out["anomaly_count"], 3)
        relations = {a["relation"] for a in out["anomalies"]}
        self.assertIn("现金流入小计", relations)
        self.assertIn("活动现金流量净额", relations)
        self.assertTrue(all(a["period"] in ("", "现金流量表") for a in out["anomalies"]), msg=[a["period"] for a in out["anomalies"]])
        md = (self.dir / "cf.md").read_text(encoding="utf-8")
        self.assertIn("| 现金流量表 | 经营 | 现金流入小计 | 1,200 | 1,100 | -100 |", md)
        self.assertEqual(json.loads((self.dir / "cf.json").read_text(encoding="utf-8"))["anomaly_count"], 3)


class DeliveryGuardAndFactsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from openpyxl import Workbook
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        (cls.dir / "out").mkdir()
        # 源表：标签 + 相邻值
        wb = Workbook()
        ws = wb.active
        ws.title = "汇总"
        ws.append(["指标", "数值"])
        ws.append(["总销售额", 24000])
        ws.append(["订单数", 120])
        wb.save(cls.dir / "source.xlsx")
        # 产物工作簿
        wb2 = Workbook()
        ws2 = wb2.active
        ws2.title = "Dashboard"
        ws2.append(["指标", "数值"])
        ws2.append(["总销售额", 24000])
        ws2.append(["订单数", 120])
        ws2.append(["客单价", "=B2/B3"])
        ws2b = wb2.create_sheet("明细")
        ws2b.append(["业务键", "金额"])
        for i in range(1, 6):
            ws2b.append([f"K{i}", 4800])
        wb2.save(cls.dir / "out" / "report.xlsx")
        (cls.dir / "out" / "summary.md").write_text("# 经营分析报告\n\n总销售额 24,000 元，订单数 120。\n", encoding="utf-8")
        write_csv(cls.dir / "out" / "artifact.csv", ["业务键", "金额"], [[f"K{i}", "4800"] for i in range(1, 6)])
        (cls.dir / "request.txt").write_text("请输出 report.xlsx（含 Dashboard、明细 两个 sheet），文件名必须为 report.xlsx；并给出一份 summary.md 摘要。", encoding="utf-8")
        cls.contract = {
            "source_files": [{"path": "source.xlsx"}],
            "files": [
                {"path": "out/report.xlsx", "type": "xlsx", "exact_name": "report.xlsx",
                 "exact_sheet_names": ["Dashboard", "明细"],
                 "sheets": [
                     {"name": "Dashboard", "header_row": 1, "exact_headers": ["指标", "数值"], "data_rows": {"exact": 3}, "require_formulas": True},
                     {"name": "明细", "header_row": 1, "exact_headers": ["业务键", "金额"], "data_rows": {"exact": 5}},
                 ]},
                {"path": "out/summary.md", "type": "md", "required_text": ["总销售额 24,000"], "min_chars": 20},
            ],
            "claims": [
                {"label": "总销售额", "authority": "source_field", "source_value": 24000, "computed_value": 24000,
                 "artifact_value": 24000, "summary_value": 24000, "tolerance": 0.01,
                 "source_lookup": {"path": "source.xlsx", "sheet": "汇总", "label": "总销售额"}},
                {"label": "客单价", "authority": "derived", "formula": "总销售额 / 订单数", "source_value": 200,
                 "computed_value": 200.0, "artifact_value": 200.0, "summary_value": 200, "tolerance": 0.01},
            ],
            "acceptance_items": [
                {"quote": "请输出 report.xlsx（含 Dashboard、明细 两个 sheet），文件名必须为 report.xlsx", "status": "pass", "evidence": "out/report.xlsx 已回读两个 sheet 与表头"},
                {"quote": "并给出一份 summary.md 摘要", "status": "pass", "evidence": "out/summary.md 存在且含关键数字"},
            ],
        }

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_delivery_guard_pass(self):
        (self.dir / "contract.json").write_text(json.dumps(self.contract, ensure_ascii=False), encoding="utf-8")
        out = run_json(DA / "delivery_guard.py", "--contract", "contract.json", "--request", "request.txt", cwd=self.dir)
        self.assertTrue(out["ok"])
        self.assertEqual(out["checked"]["files"], 2)
        self.assertEqual(out["checked"]["claims"], 2)
        self.assertEqual(out["checked"]["acceptance_items"], 2)

    def test_delivery_guard_detects_mismatch_and_fabricated_quote(self):
        bad = json.loads(json.dumps(self.contract))
        bad["claims"][0]["artifact_value"] = 23990
        bad["acceptance_items"][0]["quote"] = "用户从未说过的约束：只输出 3 个 sheet"
        (self.dir / "contract_bad.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "delivery_guard.py", "--contract", "contract_bad.json", "--request", "request.txt", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        out = json.loads(proc.stdout)
        self.assertFalse(out["ok"])
        text = "\n".join(out["errors"])
        self.assertIn("跨层不一致", text)
        self.assertIn("逐字出现", text)
        # 源表回读不一致
        bad2 = json.loads(json.dumps(self.contract))
        bad2["claims"][0]["source_value"] = 25000
        bad2["claims"][0]["computed_value"] = 25000
        bad2["claims"][0]["artifact_value"] = 25000
        bad2["claims"][0]["summary_value"] = 25000
        (self.dir / "contract_bad2.json").write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "delivery_guard.py", "--contract", "contract_bad2.json", "--request", "request.txt", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("与源表实际值", proc.stdout)

    def test_final_facts(self):
        registry = {"metrics": [
            {"metric_id": "sales", "label": "总销售额", "authority": "source_field", "source_value": 24000,
             "computed_value": 24000, "artifact_value": 24000, "value": 24000, "unit": "元",
             "period": "2024-01..2024-08", "source": "source.xlsx!汇总!B2", "artifact_source": "out/report.xlsx!Dashboard!B2（回读）"},
            {"metric_id": "aov", "label": "客单价", "authority": "derived", "formula": "总销售额 / 订单数",
             "source_value": 200, "computed_value": 200.0, "artifact_value": 200.0, "value": 200.0, "unit": "元",
             "period": "2024-01..2024-08", "source": "派生", "artifact_source": "out/summary.md（回读）", "tolerance": 0.01},
        ]}
        (self.dir / "registry.json").write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "final_facts.py", "--registry", "registry.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("| 总销售额 | 2024-01..2024-08 | 24000 | 元 |", proc.stdout)
        self.assertIn("| 客单价 |", proc.stdout)
        filtered = run_json(DA / "final_facts.py", "--registry", "registry.json", "--ids", "sales", "--format", "json", cwd=self.dir)
        self.assertEqual([m["metric_id"] for m in filtered["metrics"]], ["sales"])
        # 层间不一致
        bad = json.loads(json.dumps(registry))
        bad["metrics"][0]["summary_value"] = 23000
        bad["metrics"][0]["value"] = 23000
        (self.dir / "registry_bad.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "final_facts.py", "--registry", "registry_bad.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("跨层不一致", proc.stdout)
        # derived 缺 formula
        bad2 = json.loads(json.dumps(registry))
        bad2["metrics"][1]["formula"] = ""
        (self.dir / "registry_bad2.json").write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
        proc = run(DA / "final_facts.py", "--registry", "registry_bad2.json", cwd=self.dir)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("formula", proc.stdout)


# ============================================================================
# scientific-visualization
# ============================================================================

class ScientificVisualizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_style_presets_list_show_write(self):
        listed = run_json(SV / "style_presets.py", "--list", cwd=self.dir)
        self.assertIn("default", listed["styles"])
        self.assertIn("nature", listed["styles"])
        self.assertIn("okabe_ito_on_white", listed["palettes"])
        shown = run_json(SV / "style_presets.py", "--show", "nature", "--palette", "tol_bright", cwd=self.dir)
        self.assertEqual(shown["style"], "nature")
        self.assertIn("rcparams", shown)
        self.assertNotIn("_palette_colors", shown["rcparams"])
        self.assertIn("font.sans-serif", shown["rcparams"])
        written = run(SV / "style_presets.py", "--write", "default", "custom.mplstyle", "--palette", "tol_bright", cwd=self.dir, check=True)
        text = (self.dir / "custom.mplstyle").read_text(encoding="utf-8")
        self.assertIn("axes.prop_cycle: cycler('color'", text)
        self.assertIn("Source Han Sans SC", text)
        # 不覆盖已有文件
        again = run(SV / "style_presets.py", "--write", "default", "custom.mplstyle", cwd=self.dir)
        self.assertEqual(again.returncode, 2)

    def test_palette_audit(self):
        out = run_json(SV / "palette_audit.py", "--palette", "okabe_ito_on_white", "--background", "FFFFFF", "--role", "graphical", cwd=self.dir)
        self.assertEqual(out["contrast_screen"]["review_count"], 0)
        self.assertEqual(out["palette"]["color_count"], 5)
        self.assertEqual(out["grayscale_screen"]["pair_count"], 10)
        self.assertGreater(out["grayscale_screen"]["review_count"], 0)  # 灰度启发式并非全部通过
        pale = run(SV / "palette_audit.py", "--palette", "tol_pale", "--background", "FFFFFF", "--role", "graphical", cwd=self.dir)
        self.assertEqual(pale.returncode, 0)
        self.assertGreater(json.loads(pale.stdout)["contrast_screen"]["review_count"], 0)
        failed = run(SV / "palette_audit.py", "--palette", "tol_pale", "--background", "FFFFFF", "--fail-on", "background", cwd=self.dir)
        self.assertEqual(failed.returncode, 1)
        custom = run_json(SV / "palette_audit.py", "--color", "0072B2", "--color", "D55E00", "--background", "FFFFFF", cwd=self.dir)
        self.assertEqual(custom["palette"]["name"], "custom")

    def test_export_plan_and_image_metadata(self):
        plan = run_json(SV / "export_plan.py", "--publisher", "nature", "--figure-type", "combination", "--width", "single", "--phase", "final", cwd=self.dir)
        self.assertEqual(plan["publisher"], "nature")
        self.assertAlmostEqual(plan["width"]["millimeters"], 89.0)
        self.assertTrue(plan["phase_matches_snapshot"])
        self.assertTrue(plan["sources"])
        stale = run_json(SV / "export_plan.py", "--publisher", "science", "--figure-type", "combination", "--width", "single", "--phase", "final", cwd=self.dir)
        self.assertFalse(stale["phase_matches_snapshot"])
        listed = run_json(SV / "export_plan.py", "--list", cwd=self.dir)
        self.assertIn("plos", listed["profiles"])
        # 生成 PNG/PDF 后用元数据工具检查
        run(SV / "figure_export.py", "--demo", "meta_fig", "--formats", "png,pdf", "--dpi", "300", "--manifest", "--force", cwd=self.dir, check=True)
        png = run_json(SV / "image_metadata.py", "meta_fig.png", "--format", "png", "--mode", "RGBA", "--min-dpi", "300", "--target-width-mm", "88.9", "--alpha-policy", "allow", cwd=self.dir)
        self.assertEqual(png["metadata"]["format"], "PNG")
        self.assertGreater(png["metadata"]["width_px"], 1000)
        self.assertEqual(png["screening_summary"]["fail"], 0)
        self.assertEqual(png["metadata"]["width_px"], 1050)
        self.assertEqual(png["metadata"]["height_px"], 750)
        pdf = run_json(SV / "image_metadata.py", "meta_fig.pdf", cwd=self.dir)
        self.assertEqual(pdf["metadata"]["format"], "PDF")
        self.assertEqual(pdf["metadata"]["page_count"], 1)
        self.assertAlmostEqual(pdf["metadata"]["width_mm"], 88.9, places=1)
        fonts = pdf["metadata"]["font_resources"]
        self.assertGreaterEqual(fonts["resource_count"], 1)
        self.assertEqual(fonts["unembedded_count"], 0)
        # 用 plan 筛选已导出的 PDF（矢量容器：格式/宽度/高度可判定）
        screened = run_json(SV / "export_plan.py", "--publisher", "nature", "--figure-type", "combination", "--width", "single", "--input", "meta_fig.pdf", cwd=self.dir)
        self.assertEqual(screened["screening_summary"]["fail"], 0)
        self.assertEqual(screened["inspection"]["metadata"]["format"], "PDF")
        # 错误输入
        bad = run(SV / "image_metadata.py", "not_exist.png", cwd=self.dir)
        self.assertEqual(bad.returncode, 2)

    def test_figure_export_cjk_and_preview(self):
        # demo：包含中文标签，验证 PNG/PDF/SVG 生成与中文字体注册
        proc = run(SV / "figure_export.py", "--demo", "demo_fig", "--formats", "png,pdf,svg", "--manifest", "--force", cwd=self.dir)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr[-1500:])
        report = json.loads(proc.stdout)
        self.assertEqual({o["format"] for o in report["outputs"]}, {"png", "pdf", "svg"})
        self.assertTrue(all(o["size_bytes"] > 1000 for o in report["outputs"]))
        self.assertTrue((self.dir / "demo_fig.export.json").is_file())
        self.assertEqual(report["settings"]["figure_size_inches"], [3.5, 2.5])
        self.assertIsNone(report["settings"]["bbox_inches"])
        svg = (self.dir / "demo_fig.svg").read_text(encoding="utf-8")
        self.assertIn("观测值", svg)
        self.assertIn("角度（弧度）", svg)
        self.assertIn("<text", svg)
        # 中文字体注册状态（存在 CJK 字体时 registered=True；无字体环境至少结构完整）
        status = run_json(SV / "style_presets.py", "--font-status", cwd=self.dir)
        for key in ("registered", "family", "missing_glyph_risk", "method"):
            self.assertIn(key, status)
        # 拒绝隐式覆盖
        again = run(SV / "figure_export.py", "--demo", "demo_fig", "--formats", "png", cwd=self.dir)
        self.assertEqual(again.returncode, 2)
        # 预览：整套风格 + 中文字体 + PNG/SVG
        prev = run(SV / "style_preview.py", "--output", "preview", "--style", "default", "--palette", "okabe_ito_on_white", "--formats", "png,svg", "--manifest", "--force", cwd=self.dir, timeout=120)
        self.assertEqual(prev.returncode, 0, msg=prev.stderr[-2000:])
        data = json.loads(prev.stdout)
        self.assertEqual({o["format"] for o in data["outputs"]}, {"png", "svg"})
        self.assertIn("palette_audit", data)
        self.assertNotIn("Glyph", prev.stderr)
        self.assertTrue((self.dir / "preview.svg").is_file())
        self.assertIn("风格预览", (self.dir / "preview.svg").read_text(encoding="utf-8"))


# ============================================================================
# data-report
# ============================================================================

class DataReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import random
        from datetime import date, timedelta
        from openpyxl import Workbook
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        random.seed(11)
        regions = ["华东", "华北", "华南", "西南"]
        channels = ["线上", "门店"]
        cats = ["家电", "数码", "服饰"]
        wb = Workbook()
        ws = wb.active
        ws.title = "销售明细"
        ws.append(["2024年销售明细（测试数据）"])
        ws.append(["订单编号", "日期", "区域", "渠道", "品类", "销售额", "订单量", "毛利率", "备注"])
        start = date(2024, 1, 1)
        cls.sales_rows = []
        for i in range(240):
            d = start + timedelta(days=i)
            region = regions[i % 4]
            base = {"华东": 1800, "华北": 1200, "华南": 900, "西南": 400}[region]
            sales = round(base * (0.8 + random.random() * 0.5) * (1 + 0.25 * math.sin(i / 30 * math.pi / 2)), 2)
            orders = int(sales / 120 + (3 if region == "华东" else 0))
            margin = round(0.22 + random.random() * 0.1, 3)
            if i in (50, 150):
                sales = round(sales * 4.5, 2)
            rows = [f"SO{1000 + i}", d, region, channels[i % 2], cats[i % 3], sales, orders, margin, ""]
            cls.sales_rows.append(rows)
            ws.append(rows)
        ws.append(["合计", "", "", "", "", sum(r[5] for r in cls.sales_rows), sum(r[6] for r in cls.sales_rows), "", ""])
        wb.save(cls.dir / "sales.xlsx")

        # 陷阱样例 CSV：标题行、日期文本、千分位、百分比、汇总行
        write_csv(cls.dir / "traps.csv", ["月份", "区域", "收入（万元）", "转化率", "同比增长率"], [
            ["2024-01", "华东", "1,200", "15%", "12%"],
            ["2024-02", "华东", "1350", "18%", "8%"],
            ["2024-03", "华东", "1500", "16%", "—"],
            ["2024-04", "华东", "1600", "17%", "5%"],
            ["2024-05", "华东", "1700", "19%", "6%"],
            ["合计", "", "6,350", "", ""],
        ])
        # 纯文本数据
        write_csv(cls.dir / "textonly.csv", ["功能", "状态", "负责人"], [
            ["导出", "通过", "张三"], ["导入", "通过", "李四"], ["导出", "未通过", "张三"], ["预览", "待定", "王五"], ["导入", "通过", "李四"],
        ])
        # 带重复表头/标题行的 xlsx
        wb2 = Workbook()
        ws2 = wb2.active
        ws2.title = "重复表头"
        ws2.append(["测试标题"])
        ws2.append(["销售额", "销售额", "日期"])
        ws2.append([100, 200, "2024-01-01"])
        ws2.append([150, 250, "2024-01-02"])
        wb2.save(cls.dir / "dup.xlsx")

        cls.inspect = run_json(DR / "xlsx_reader.py", "sales.xlsx", "--inspect", "--output", "inspect.json", cwd=cls.dir)
        run_json(DR / "xlsx_analyze.py", "sales.xlsx", "--output", "analysis.json", cwd=cls.dir)
        cls.analysis = json.loads((cls.dir / "analysis.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_reader_inspect_traps_and_profile(self):
        data = self.inspect
        self.assertTrue(data["ok"])
        dims = {d["name"]: d for d in data["sheet_dims"]}
        self.assertEqual(dims["销售明细"]["header_row"], 2)
        self.assertEqual(dims["销售明细"]["data_rows"], 241)  # 240 明细 + 1 合计
        trap_types = {t["type"] for t in data["data_traps"]}
        self.assertIn("title_rows", trap_types)
        self.assertIn("summary_rows", trap_types)
        cols = {c["name"]: c for c in data["column_info"]["销售明细"]}
        self.assertEqual(cols["日期"]["dtype"], "date")
        self.assertEqual(cols["销售额"]["dtype"], "number")
        self.assertEqual(cols["区域"]["dtype"], "text")
        self.assertEqual(data["profile_scope"]["销售明细"]["rows_total"], 241)
        self.assertFalse(data["profile_scope"]["销售明细"]["sampled"])
        # CSV 陷阱：百分比字符串、数字文本、标题行、汇总行
        traps = run_json(DR / "xlsx_reader.py", "traps.csv", "--inspect", cwd=self.dir)
        tt = {t["type"] for t in traps["data_traps"]}
        self.assertIn("percent_string", tt)
        self.assertIn("numeric_text", tt)
        self.assertIn("summary_rows", tt)
        self.assertEqual(traps["sheet_dims"][0]["header_row"], 1)
        tcols = {c["name"]: c for c in traps["column_info"]["Sheet1"]}
        self.assertEqual(tcols["转化率"]["dtype"], "number")
        self.assertEqual(tcols["月份"]["dtype"], "date")
        # 重复表头
        dup = run_json(DR / "xlsx_reader.py", "dup.xlsx", "--inspect", cwd=self.dir)
        dtypes = {t["type"] for t in dup["data_traps"]}
        self.assertIn("duplicate_header", dtypes)
        self.assertEqual(dup["load_spec"]["columns"], ["销售额", "销售额_2", "日期"])

    def test_validate_columns(self):
        out = run_json(DR / "xlsx_reader.py", "sales.xlsx", "--validate-columns", "销售额", "区域", "日期", "不存在列", cwd=self.dir, expect_code=None)
        self.assertFalse(out["ok"])
        self.assertEqual(set(out["matched"].values()), {"销售额", "区域", "日期"})
        self.assertEqual(out["missing"], ["不存在列"])
        self.assertIn("不存在列", out["close_matches"])

    def test_analyze_raw_stats_are_true_sum_and_findings(self):
        analysis = self.analysis
        self.assertTrue(analysis["ok"])
        rs = analysis["raw_stats"]["销售明细"]
        expected_sum = round(sum(r[5] for r in self.sales_rows), 4)
        self.assertAlmostEqual(rs["销售额"]["sum"], expected_sum, places=2)
        self.assertEqual(rs["销售额"]["count"], 240)
        expected_orders = sum(r[6] for r in self.sales_rows)
        self.assertEqual(rs["订单量"]["sum"], expected_orders)
        self.assertEqual(rs["日期"]["min_date"], "2024-01-01")
        # 汇总行已剔除，不进入 raw_stats
        p = analysis["profile"][0]
        self.assertEqual(p["summary_rows_excluded"][0]["label"], "合计")
        self.assertEqual(p["rows"], 240)
        types = set(analysis["analysis_types"])
        for expected in ("outlier", "trend", "spike", "growth_rate", "concentration", "correlation", "composition"):
            self.assertIn(expected, types, msg=f"missing finding type {expected}")
        # 13 类 finding 结构完整
        for f in analysis["findings"]:
            self.assertIn("type", f)
            self.assertIn("priority", f)
            self.assertIn("text", f)
            self.assertIn("data", f)
            self.assertIn(f["type"], {
                "outlier", "distribution", "concentration", "composition", "comparison", "trend",
                "spike", "growth_rate", "periodicity", "correlation", "percentile", "cross_dimension", "data_quality",
            })
        # 聚合事实：月度序列、区域分组
        agg = analysis["aggregates"]["销售明细"]
        self.assertIn("区域", agg["dimensions"])
        series = agg["time_series"][0]
        self.assertGreaterEqual(len(series["periods"]), 2)
        self.assertAlmostEqual(sum(p["value"] for p in series["periods"]), expected_sum, places=1)
        region_groups = agg["dimensions"]["区域"]["measures"]["销售额"]["groups"]
        self.assertEqual(len(region_groups), 4)
        self.assertAlmostEqual(sum(g["value"] for g in region_groups), expected_sum, places=1)
        # --head 采样标注
        head = run_json(DR / "xlsx_analyze.py", "sales.xlsx", "--head", "30", "--output", "head.json", cwd=self.dir)
        head_data = json.loads((self.dir / "head.json").read_text(encoding="utf-8"))
        self.assertEqual(head_data["sampling"]["mode"], "head:30")
        self.assertEqual(head_data["sampling"]["rows_analyzed"], 30)
        self.assertGreater(head_data["sampling"]["rows_total"], 200)
        # 陷阱 CSV 百分比按小数解析
        traps = run_json(DR / "xlsx_analyze.py", "traps.csv", "--output", "an_traps.json", cwd=self.dir)
        trap_data = json.loads((self.dir / "an_traps.json").read_text(encoding="utf-8"))
        trs = trap_data["raw_stats"]["Sheet1"]
        self.assertAlmostEqual(trs["转化率"]["mean"], (0.15 + 0.18 + 0.16 + 0.17 + 0.19) / 5, places=5)
        self.assertAlmostEqual(trs["收入（万元）"]["sum"], 1200 + 1350 + 1500 + 1600 + 1700, places=2)
        self.assertEqual(trs["同比增长率"]["count"], 4)  # “—” 记为空值

    def test_auto_report_build_validate_and_browser_check(self):
        build = run_json(DR / "html_report.py", "build", "analysis.json", "--output", "auto.html", "--force", cwd=self.dir)
        self.assertTrue(build["ok"])
        self.assertEqual(set(build["errors"]), set())
        self.assertTrue(all(v == "pass" for v in build["checks"].values()))
        html = (self.dir / "auto.html").read_text(encoding="utf-8")
        for marker in ("<!DOCTYPE html>", "id=\"report-data\"", 'data-chart-id="chart-1"', "<svg", "一句话结论", "关键指标", "洞察与行动建议", "数据说明与质量", "@media print"):
            self.assertIn(marker, html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("https://", html)
        self.assertNotIn('src="http', html)
        self.assertNotIn('<link rel="stylesheet"', html)
        # 内联 JSON 可解析且含数据
        import re
        match = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', html, re.S)
        self.assertIsNotNone(match)
        payload = json.loads(match.group(1))
        self.assertGreaterEqual(len(payload["charts"]), 2)
        self.assertEqual(payload["charts"][0]["type"], "line")
        self.assertGreater(len(payload["raw_stats"]["销售明细"]), 5)
        self.assertTrue(all(math.isfinite(float(v)) for v in payload["charts"][0]["series"][0]["values"]))
        self.assertEqual(len(payload["kpis"]) >= 3, True)
        # 独立校验命令
        valid = run_json(DR / "html_report.py", "--validate-html", "auto.html", cwd=self.dir)
        self.assertTrue(valid["ok"])
        self.assertEqual(valid["validation"]["checks"], {k: "pass" for k in valid["validation"]["checks"]})
        # 浏览器替代：离线静态渲染就绪检查
        check = run_json(DR / "browser_check.py", "auto.html", cwd=self.dir)
        self.assertTrue(check["ok"], msg=check.get("issues"))
        self.assertEqual(check["mode"], "offline-static")
        self.assertEqual(check["stats"]["charts"], check["stats"]["svgs"])
        self.assertGreaterEqual(check["stats"]["kpis"], 3)
        # 自动初稿会提示“仅事实摘录”
        self.assertTrue(any("自动初稿" in w for w in check["warnings"]))

    def test_spec_report_three_part_insights(self):
        spec = {
            "title": "2024 年销售经营分析（测试）",
            "subtitle": "数据源：sales.xlsx · 测试数据 · 口径：全部有效订单，剔除合计行",
            "summary": "2024 年 1-8 月销售额合计 26.95 万元，华东区与家电品类贡献最高，5 月尖峰需先复核。",
            "kpis": [
                {"label": "销售额合计", "value": "26.95 万元", "note": "2024-01 ~ 2024-08 · n=240", "delta": "+67.6%", "delta_label": "5月环比"},
                {"label": "订单量合计", "value": "2,248 单", "note": "均值 9.37 单/日"},
                {"label": "Top 区域", "value": "华东", "note": "销售额占 39.9%"},
                {"label": "平均毛利率", "value": "26.9%", "note": "毛利率均值"},
            ],
            "charts": [
                {"type": "line", "title": "销售额月度趋势", "subtitle": "按月求和 · 全部有效订单",
                 "x": ["2024-01", "2024-02", "2024-03", "2024-04", "2024-05", "2024-06", "2024-07", "2024-08"],
                 "series": [{"name": "销售额", "values": [42542.95, 32800.2, 30000.1, 26683.68, 44731.88, 35000.0, 25244.3, 22677.3]}]},
                {"type": "bar", "title": "各区域销售额", "subtitle": "按销售额求和",
                 "categories": ["华东", "华北", "华南", "西南"], "values": [107623.17, 75320.85, 59890.4, 26680.78], "category_label": "区域"},
            ],
            "insights": [
                {"title": "5 月尖峰需先复核", "level": "事实", "fact": "销售额 2024-05 环比 +67.6%，并存在 IQR 离群值。",
                 "cause": "待验证：可能来自大额订单或录入异常。", "action": "核对 5 月大额订单明细后再解释趋势。"},
            ],
            "next_steps": ["核对 5 月尖峰对应的原始订单与业务事件。"],
            "notes": ["测试数据，仅用于验证脚本流程。"],
        }
        (self.dir / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        build = run_json(DR / "html_report.py", "build", "analysis.json", "--output", "with_spec.html", "--spec", "spec.json", "--force", cwd=self.dir)
        self.assertTrue(build["ok"])
        self.assertEqual(build["warnings"], [])
        html = (self.dir / "with_spec.html").read_text(encoding="utf-8")
        self.assertIn("5 月尖峰需先复核", html)
        self.assertIn("该做什么", html)
        self.assertIn("26.95 万元", html)
        self.assertNotIn('class="auto-note"', html)
        check = run_json(DR / "browser_check.py", "with_spec.html", cwd=self.dir)
        self.assertTrue(check["ok"], msg=check.get("issues"))
        # 缺少 cause/action 时给出警告
        (self.dir / "spec_warn.json").write_text(json.dumps({"insights": [{"fact": "只有数字事实"}]}, ensure_ascii=False), encoding="utf-8")
        warn = run_json(DR / "html_report.py", "build", "analysis.json", "--output", "warn.html", "--spec", "spec_warn.json", "--force", cwd=self.dir)
        self.assertTrue(warn["ok"])
        self.assertTrue(any("cause" in w for w in warn["warnings"]))

    def test_text_only_and_traps_csv(self):
        # 纯文本数据降级为分类构成
        run_json(DR / "xlsx_analyze.py", "textonly.csv", "--output", "an_text.json", cwd=self.dir)
        text_data = json.loads((self.dir / "an_text.json").read_text(encoding="utf-8"))
        self.assertEqual(text_data["profile"][0]["role"], "text_only")
        self.assertIn("composition", text_data["analysis_types"])
        self.assertIn("data_quality", text_data["analysis_types"])
        build = run_json(DR / "html_report.py", "build", "an_text.json", "--output", "text.html", "--force", cwd=self.dir)
        self.assertTrue(build["ok"])
        self.assertGreaterEqual(build["checks"]["svg"], "pass")
        check = run_json(DR / "browser_check.py", "text.html", cwd=self.dir)
        self.assertTrue(check["ok"], msg=check.get("issues"))
        # 陷阱 CSV 生成报告并带入处理提示
        traps = run_json(DR / "xlsx_analyze.py", "traps.csv", "--output", "an_traps.json", cwd=self.dir)
        build = run_json(DR / "html_report.py", "build", "an_traps.json", "--output", "traps.html", "--force", cwd=self.dir)
        self.assertTrue(build["ok"])
        html = (self.dir / "traps.html").read_text(encoding="utf-8")
        self.assertIn("数据陷阱与处理提示", html)
        self.assertIn("percent_string", html) if "percent_string" in html else self.assertIn("百分比", html)
        check = run_json(DR / "browser_check.py", "traps.html", cwd=self.dir)
        self.assertTrue(check["ok"], msg=check.get("issues"))

    def test_html_report_end_tags_follow_delimiter_and_malformed_input_is_linear(self):
        import importlib.util
        import time
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("html_report_under_test", DR / "html_report.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 结束标签名后必须是空白、/ 或 >；内嵌 JSON 字符串里的 </script-> 或 </script: 不能提前截断。
        stripped = mod._strip_for_text('<script>var x="</script->"; var y="{leak}"; var z="</script:no>";</script><p>可见</p>')
        self.assertIn("可见", stripped)
        self.assertNotIn("leak", stripped)
        self.assertEqual(mod._strip_for_text("<script>var a=1;</script ><p>可见</p>").strip(), "可见")
        self.assertEqual(mod._strip_for_text("<style>x{color:red}</style-><b>hidden</b></style ><p>可见</p>").strip(), "可见")
        self.assertEqual(mod._strip_for_text("<svg><g/></svg-><text>hidden</text></svg\t\n bar><p>可见</p>").strip(), "可见")

        payload = '{"v":"</script->", "sep":"</script:no>", "ok":true}'
        data, err = mod._parse_embedded_data("<script type=\"application/json\" id=\"report-data\">" + payload + "</script>")
        self.assertIsNone(err)
        self.assertEqual(data["v"], "</script->")
        self.assertEqual(data["sep"], "</script:no>")
        data2, err2 = mod._parse_embedded_data("<script id='report-data' type='application/json'>{\"ok\": true}</script >")
        self.assertIsNone(err2)
        self.assertEqual(data2, {"ok": True})
        missing, missing_err = mod._parse_embedded_data("<script type='application/json' id='report-data'>{\"ok\": true}")
        self.assertIsNone(missing)
        self.assertIn("缺少内联数据块", missing_err)

        # 畸形输入下结束标签查找不得退化为二次扫描：大量无效前缀或无 > 的候选都应在毫秒级完成。
        noise = "</script-" * 24000
        start = time.perf_counter()
        out = mod._strip_for_text(noise + "<p>tail</p>")
        elapsed_bad_prefix = time.perf_counter() - start
        self.assertIn("tail", out)
        self.assertLess(elapsed_bad_prefix, 0.5, f"畸形 </script- 前缀耗时 {elapsed_bad_prefix:.3f}s")

        start = time.perf_counter()
        out2 = mod._strip_for_text("<script>ok</script " * 12000 + "</script ")
        elapsed_unclosed = time.perf_counter() - start
        self.assertIsInstance(out2, str)
        self.assertLess(elapsed_unclosed, 0.5, f"缺少 > 的结束标签候选耗时 {elapsed_unclosed:.3f}s")

    def test_validator_detects_breakage(self):
        (self.dir / "auto.html").exists() or run_json(DR / "html_report.py", "build", "analysis.json", "--output", "auto.html", "--force", cwd=self.dir)
        html = (self.dir / "auto.html").read_text(encoding="utf-8")
        cases = {
            "external.html": html.replace("</head>", '<script src="https://cdn.example.com/echarts.min.js"></script></head>'),
            "placeholder.html": html.replace("一句话结论</h2>", "一句话结论</h2><p>__LEFTOVER__</p>"),
            "empty_chart.html": html.replace('data-chart-id="chart-1"', 'data-chart-id="chart-x"', 1),
            "nan_text.html": html.replace("关键指标</h2>", "关键指标</h2><p>可见文本 NaN</p>"),
            "broken_svg.html": html.replace("</svg>", "", 1),
        }
        expected_fail = {
            "external.html": "self_contained", "placeholder.html": "placeholders", "empty_chart.html": "chart_binding",
            "nan_text.html": "placeholders", "broken_svg.html": "svg",
        }
        for name, content in cases.items():
            (self.dir / name).write_text(content, encoding="utf-8")
            proc = run(DR / "html_report.py", "--validate-html", name, cwd=self.dir)
            self.assertEqual(proc.returncode, 1, msg=f"{name} 应校验失败")
            out = json.loads(proc.stdout)
            self.assertFalse(out["ok"])
            self.assertEqual(out["validation"]["checks"].get(expected_fail[name]), "fail", msg=f"{name}: {out['validation']['checks']} / {out['errors'][:3]}")
        # 空 series 的内联数据应被 chart_binding 拒绝
        import re
        match = re.search(r'(<script type="application/json" id="report-data">)(.*?)(</script>)', html, re.S)
        payload = json.loads(match.group(2))
        payload["charts"][0]["series"][0]["values"] = []
        broken = html[:match.start(2)] + json.dumps(payload, ensure_ascii=False) + html[match.end(2):]
        (self.dir / "empty_series.html").write_text(broken, encoding="utf-8")
        proc = run(DR / "html_report.py", "--validate-html", "empty_series.html", cwd=self.dir)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("chart_binding", proc.stdout)
        self.assertIn("data 为空", proc.stdout)
        # 不覆盖已有输出
        again = run(DR / "html_report.py", "build", "analysis.json", "--output", "auto.html", cwd=self.dir)
        self.assertEqual(again.returncode, 2)
        # 不支持的输入扩展名给出可读错误
        (self.dir / "old.xls").write_bytes(b"fake")
        bad = run(DR / "xlsx_reader.py", "old.xls", "--inspect", cwd=self.dir)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("另存为 .xlsx", bad.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""全部技能脚本 --help 冒烟 + market_math 子命令帮助回归（离线、主机可跑）。"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"


def run(script, *args, timeout=20):
    return subprocess.run([sys.executable, "-B", str(script), *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


class CliHelpTest(unittest.TestCase):
    def test_all_skill_scripts_top_level_help(self):
        scripts = sorted(SKILLS.glob("*/scripts/*.py"))
        self.assertGreaterEqual(len(scripts), 60)
        failures = []
        for s in scripts:
            r = run(s, "--help")
            if r.returncode != 0:
                failures.append((str(s.relative_to(SKILLS)), r.returncode, (r.stderr or r.stdout)[-300:]))
        self.assertEqual(failures, [], f"以下脚本 --help 失败: {failures}")

    def test_market_math_subcommands_help(self):
        script = SKILLS / "industry-research" / "scripts" / "market_math.py"
        for sub in ("market-size", "cagr", "scenarios", "concentration", "profit-pool", "unit-economics"):
            r = run(script, sub, "--help")
            self.assertEqual(r.returncode, 0, f"{sub} --help: {r.stderr[-300:]}")
            self.assertIn("usage:", r.stdout.lower())


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""swe_extra_test.py — 工程类新增技能（test-engineering / performance-engineering）回归测试。

覆盖：
- 两个技能目录自身：frontmatter/描述长度、SKILL.md 字符范围（8,000–13,000）、
  资源清单与磁盘文件一致、references 4–6 个且各 ≤20,000 字符、Markdown 链接可达、
  无旧平台/旧工具残留、关键主题标记；
- performance-engineering/scripts/bench_stats.py：纯函数（R-7 p95、median/MAD、warmup 冷热）、
  CLI 摘要/对比/verdict（improved/regressed/inconclusive/insufficient_samples/point_estimate_only）、
  方向、门槛、退化预算、bootstrap 确定性、--fail-on-regression 退出码、
  --baseline/--candidate 模式、--output 工作区约束、UTF-8 输出、错误输入退出码 2、标准库约束。

运行（仓库根目录）：
  python3 -m unittest discover -s test/skills-harness -p 'swe_extra_test.py' -v
只使用标准库 + PyYAML（随包）；不访问网络/设备/凭据；临时产物在系统临时目录并清理。
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import yaml
except Exception as exc:  # pragma: no cover
    raise SystemExit(f"swe_extra_test 需要 PyYAML: {exc}")

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
TEST_ENG = SKILLS_DIR / "test-engineering"
PERF_ENG = SKILLS_DIR / "performance-engineering"
BENCH = PERF_ENG / "scripts" / "bench_stats.py"

# 技能 id -> frontmatter resources 条目数
OWN_SKILLS = {
    "test-engineering": 5,       # 5 个 references
    "performance-engineering": 6,  # 5 个 references + scripts/bench_stats.py
}
BANNED = ["transform_file", "run_js", "search_web", "lark-cli", "dws ", "__MACOSX", "agents/openai.yaml", "_meta.json"]

# 固定数据集（确定性；bootstrap 用固定 seed）
BASE10 = [100, 100.4, 99.6, 100.8, 99.2, 100.5, 99.5, 100.1, 99.9, 100.3]
GOOD10 = [80, 80.4, 79.6, 80.8, 79.2, 80.5, 79.5, 80.1, 79.9, 80.3]
SLOW3_10 = [103, 103.4, 102.6, 103.8, 102.2, 103.5, 102.5, 103.1, 102.9, 103.3]
SLOW_SMALL10 = [97, 97.4, 96.6, 97.8, 96.2, 97.5, 96.5, 97.1, 96.9, 97.3]
NOISE_B = [100, 110, 90, 105, 95, 102, 98, 101, 97, 104]
NOISE_C = [99, 112, 89, 103, 97, 101, 99, 100, 96, 106]
TPUT_B = [1000, 1010, 990, 1005, 995, 1002, 998, 1008, 992, 1000]
TPUT_C = [1200, 1210, 1190, 1205, 1195, 1202, 1198, 1208, 1192, 1200]
WARM_B = [200, 150, 120, 100, 101, 99, 100, 100.5, 99.5, 100]
WARM_C = [180, 140, 110, 80, 81, 79, 80, 80.5, 79.5, 80]


def run_cli(script: Path, *args, cwd: Path | None = None, timeout: int = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    # 故意不注入 PYTHONUTF8/PYTHONIOENCODING：脚本须自行保证 UTF-8 输出（Windows GBK 管道也不乱码/不抛解码错）
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def out(proc: subprocess.CompletedProcess) -> str:
    return (proc.stdout or "") + "\n" + (proc.stderr or "")


def parse_skill_md(raw: str) -> tuple[dict, str]:
    assert raw.startswith("---"), "SKILL.md 必须以 --- 开始"
    end = raw.index("\n---\n", 4)
    meta = yaml.safe_load(raw[4:end])
    assert isinstance(meta, dict)
    return meta, raw[end + len("\n---\n"):]


def make_doc(base, cand, **overrides) -> dict:
    doc = {
        "metric": "latency_ms",
        "unit": "ms",
        "direction": "lower",
        "threshold_pct": 5.0,
        "max_regression_pct": 0.0,
        "baseline": {"label": "base@rev1", "samples": base},
        "candidate": {"label": "cand@rev2", "samples": cand},
    }
    doc.update(overrides)
    return doc


def load_bench_module():
    spec = importlib.util.spec_from_file_location("guncat_bench_stats", BENCH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SkillDirectoryTests(unittest.TestCase):
    """两个归属技能目录必须符合 Skills v2 契约与本次任务的篇幅/内容要求。"""

    def test_frontmatter_resources_and_lengths(self):
        for sid, expected_resources in OWN_SKILLS.items():
            with self.subTest(skill=sid):
                skill = SKILLS_DIR / sid
                skill_md = skill / "SKILL.md"
                self.assertTrue(skill_md.is_file(), f"{sid} 缺少 SKILL.md")
                raw = skill_md.read_text(encoding="utf-8")
                meta, body = parse_skill_md(raw)
                self.assertEqual(meta["name"], sid)
                self.assertRegex(meta["name"], r"^[a-z0-9][a-z0-9-]{0,63}$")
                desc = re.sub(r"\s+", " ", meta["description"]).strip()
                self.assertGreaterEqual(len(desc), 80, f"{sid} description 过短({len(desc)})")
                self.assertLessEqual(len(desc), 220, f"{sid} description 过长({len(desc)})")
                for slogan in ("命中必加载", "第一步必须", "load_skill"):
                    self.assertNotIn(slogan, desc)
                guncat = meta["metadata"]["guncat"]
                self.assertEqual(guncat["category"], "engineering")
                self.assertIs(guncat["interactive"], False)
                self.assertGreaterEqual(len(raw), 8000, f"{sid} SKILL.md {len(raw)} 字符 < 8000")
                self.assertLessEqual(len(raw), 13000, f"{sid} SKILL.md {len(raw)} 字符 > 13000")
                self.assertGreater(len(body.strip()), 6000)
                resources = guncat["resources"]
                self.assertIsInstance(resources, dict)
                self.assertEqual(len(resources), expected_resources)
                actual = sorted(
                    p.relative_to(skill).as_posix()
                    for p in skill.rglob("*")
                    if p.is_file() and p.relative_to(skill).as_posix() != "SKILL.md"
                )
                self.assertEqual(sorted(resources.keys()), actual, f"{sid} resources 与磁盘文件不一致")
                for rp, rd in resources.items():
                    self.assertIsInstance(rd, str)
                    self.assertGreaterEqual(len(rd.strip()), 8, f"{sid}/{rp} 用途说明过短")
                refs = [r for r in resources if r.startswith("references/")]
                self.assertGreaterEqual(len(refs), 4)
                self.assertLessEqual(len(refs), 6)
                for ref in refs:
                    text = (skill / ref).read_text(encoding="utf-8")
                    self.assertLessEqual(len(text), 20000, f"{sid}/{ref} 超过 20000 字符")
                    self.assertGreaterEqual(len(text), 1500, f"{sid}/{ref} 过短，疑似占位")
                # resources 描述里登记的所有文件都应在 SKILL.md 正文被提到（文件名即可）
                for rp in resources:
                    self.assertIn(Path(rp).name, raw, f"{sid} SKILL.md 未提到资源 {rp}")
                # 无平台垃圾/缓存
                junk = [
                    p for p in skill.rglob("*")
                    if p.name in {"__pycache__", ".DS_Store", "__MACOSX", "_meta.json", "openai.yaml"}
                    or p.suffix in {".pyc", ".pyo"}
                ]
                self.assertEqual(junk, [], f"{sid} 存在垃圾/缓存文件: {junk}")

    def test_banned_patterns_absent(self):
        for sid in OWN_SKILLS:
            skill = SKILLS_DIR / sid
            for p in sorted(skill.rglob("*")):
                if not p.is_file() or p.suffix not in {".md", ".py", ".yaml", ".yml", ".json"}:
                    continue
                text = p.read_text(encoding="utf-8")
                for pat in BANNED:
                    self.assertNotIn(pat, text, f"{p.relative_to(skill)} 含禁用/过期模式 {pat!r}")
                if p.name == "SKILL.md":
                    self.assertNotIn("TODO", text)
                    self.assertNotIn("待补充", text)

    def test_markdown_links_resolve(self):
        link_re = re.compile(r"\]\(([^)\s]+)\)")
        for sid in OWN_SKILLS:
            skill = SKILLS_DIR / sid
            docs = [skill / "SKILL.md", *sorted((skill / "references").glob("*.md"))]
            for md in docs:
                text = md.read_text(encoding="utf-8")
                for m in link_re.finditer(text):
                    target = m.group(1)
                    if target.startswith(("http://", "https://", "#", "mailto:")):
                        continue
                    target = target.split("#", 1)[0]
                    resolved = (md.parent / target).resolve()
                    self.assertTrue(resolved.is_file(), f"{md.relative_to(skill)} 链接目标不存在: {target}")

    def test_required_topic_markers(self):
        te_md = (TEST_ENG / "SKILL.md").read_text(encoding="utf-8")
        for needle in ("review-agent", "debugging", "test-engineering", "TDD", "回归", "覆盖率", "RED", "GREEN", "run_python", "shell", "不适用"):
            self.assertIn(needle, te_md, f"test-engineering SKILL.md 缺少 {needle!r}")
        te_refs = {
            "test-design.md": ["契约", "反例", "探针", "TDD", "变异", "unit / integration", "行为依据"],
            "isolation-and-fakes.md": ["monkeypatch", "tmp_path", "useFakeTimers", "flaky", "反 mock 过拟合", "确定性"],
            "frameworks.md": ["unittest", "pytest", "Jest", "Vitest", "node:test", "Hypium", "已编写未运行", "ArkTS"],
            "coverage-and-mutation.md": ["coverage", "trace", "sys.settrace", "变异", "假绿", "pragma: no cover", "分支覆盖率"],
            "anti-patterns-and-report.md": ["behavior_failure", "test_failure", "environment_block", "not_discovered", "flaky", "已编写未运行", "交付模板"],
        }
        for name, needles in te_refs.items():
            text = (TEST_ENG / "references" / name).read_text(encoding="utf-8")
            self.assertGreater(len(text), 4000, f"{name} 内容过少")
            for needle in needles:
                self.assertIn(needle, text, f"{name} 缺少主题标记 {needle!r}")

        pe_md = (PERF_ENG / "SKILL.md").read_text(encoding="utf-8")
        for needle in ("review-agent", "debugging", "test-engineering", "bench_stats.py", "extract_skill_assets",
                       "--fail-on-regression", "基线", "单变量", "bootstrap", "回归守卫", "未实测", "不适用"):
            self.assertIn(needle, pe_md, f"performance-engineering SKILL.md 缺少 {needle!r}")
        pe_refs = {
            "measurement-and-statistics.md": ["MAD", "p95", "bootstrap", "cold", "warm", "bench_stats.py", "死代码消除", "A/A", "门槛"],
            "profiling-and-diagnosis.md": ["cProfile", "tracemalloc", "resource", "EXPLAIN QUERY PLAN", "--cpu-prof", "火焰图", "竞争假设", "热点占比"],
            "optimization-patterns.md": ["后端", "前端", "数据库", "Python", "Node", "ArkTS", "反模式", "缓存", "背压", "Amdahl"],
            "report-and-regression.md": ["ACCEPT", "REJECT", "RESTORE", "REMEASURE", "EVIDENCE_REQUIRED", "回归守卫", "报告模板", "oracle"],
            "stack-playbooks.md": ["perf_counter", "cProfile", "tracemalloc", "resource.getrusage", "sqlite3", "EXPLAIN QUERY PLAN", "--cpu-prof", "未实测", "bench_stats.py"],
        }
        for name, needles in pe_refs.items():
            text = (PERF_ENG / "references" / name).read_text(encoding="utf-8")
            self.assertGreater(len(text), 4000, f"{name} 内容过少")
            for needle in needles:
                self.assertIn(needle, text, f"{name} 缺少主题标记 {needle!r}")

    def test_boundary_with_sibling_skills_is_documented(self):
        te = (TEST_ENG / "SKILL.md").read_text(encoding="utf-8")
        pe = (PERF_ENG / "SKILL.md").read_text(encoding="utf-8")
        # 测试技能只写测试/证据，产品故障交 debugging，只读评审交 review-agent，性能交 performance-engineering
        self.assertIn("review-agent", te)
        self.assertIn("debugging", te)
        self.assertIn("performance-engineering", te)
        # 性能技能不抢 debugging/review-agent/test-engineering 的活
        self.assertIn("review-agent", pe)
        self.assertIn("debugging", pe)
        self.assertIn("test-engineering", pe)
        # 两个技能都明确不伪造运行结果
        self.assertIn("不伪造", te)
        self.assertIn("不伪造", pe)


class BenchStatsUnitTests(unittest.TestCase):
    """bench_stats.py 纯统计函数（importlib 直接加载，不经 CLI）。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_bench_module()

    def test_percentile_r7_linear_interpolation(self):
        mod = self.mod
        self.assertAlmostEqual(mod.percentile([1, 2, 3, 4], 0.95), 3.85, places=9)
        self.assertAlmostEqual(mod.percentile([1, 2, 3, 4], 0.5), 2.5, places=9)
        self.assertAlmostEqual(mod.percentile([1, 2, 3, 4], 0.0), 1.0, places=9)
        self.assertAlmostEqual(mod.percentile([1, 2, 3, 4], 1.0), 4.0, places=9)
        self.assertAlmostEqual(mod.percentile([10, 20, 30], 0.5), 20.0, places=9)
        self.assertAlmostEqual(mod.percentile([7], 0.95), 7.0, places=9)
        # 位置 (4-1)*0.9=2.7 → 3 + (4-3)*0.7 = 3.7
        self.assertAlmostEqual(mod.percentile([1, 2, 3, 4], 0.9), 3.7, places=9)
        with self.assertRaises(ValueError):
            mod.percentile([], 0.5)
        with self.assertRaises(ValueError):
            mod.percentile([1, 2], 1.2)

    def test_summarize_known_values(self):
        mod = self.mod
        s = mod.summarize([10, 12, 14, 16])
        self.assertEqual(s["n"], 4)
        self.assertAlmostEqual(s["median"], 13.0, places=9)
        self.assertAlmostEqual(s["p95"], 15.7, places=9)
        self.assertAlmostEqual(s["mad"], 2.0, places=9)
        self.assertAlmostEqual(s["mad_scaled"], 2.0 * 1.4826, places=9)
        self.assertAlmostEqual(s["mad_rel_pct"], 2.0 / 13.0 * 100.0, places=9)
        self.assertEqual((s["min"], s["max"], s["mean"]), (10.0, 16.0, 13.0))
        single = mod.summarize([5])
        self.assertEqual(single["n"], 1)
        self.assertAlmostEqual(single["median"], 5.0)
        self.assertAlmostEqual(single["mad"], 0.0)
        self.assertAlmostEqual(single["mad_rel_pct"], 0.0)
        zero = mod.summarize([0, 0, 10])
        self.assertAlmostEqual(zero["median"], 0.0)
        self.assertIsNone(zero["mad_rel_pct"])
        with self.assertRaises(ValueError):
            mod.summarize([])

    def test_analyze_side_cold_vs_warm(self):
        mod = self.mod
        side = mod.analyze_side("demo", [100, 200, 10, 12, 14, 16], 2)
        self.assertEqual(side["label"], "demo")
        self.assertEqual((side["n_total"], side["warmup"], side["n_used"]), (6, 2, 4))
        self.assertEqual(side["cold"]["n"], 6)
        self.assertEqual(side["warm"]["n"], 4)
        self.assertAlmostEqual(side["cold"]["median"], 15.0)
        self.assertAlmostEqual(side["warm"]["median"], 13.0)
        self.assertAlmostEqual(side["warm"]["p95"], 15.7)

    def test_bootstrap_improvement_lower_and_higher(self):
        mod = self.mod
        lower = mod.bootstrap_improvement(BASE10, GOOD10, "lower", 400, 5)
        self.assertEqual(lower["resamples"], 400)
        self.assertEqual(lower["seed"], 5)
        self.assertEqual(lower["valid_median_resamples"], 400)
        ci = lower["median"]
        self.assertIsNotNone(ci)
        self.assertAlmostEqual(ci["level"], 0.95)
        self.assertGreater(ci["lower"], 18.0)
        self.assertLess(ci["upper"], 22.0)
        self.assertLess(ci["lower"], ci["upper"])
        self.assertIsNotNone(lower["p95"])
        # 同 seed 完全可复现
        again = mod.bootstrap_improvement(BASE10, GOOD10, "lower", 400, 5)
        self.assertEqual(lower, again)
        # 越高越好：候选吞吐更高 → 正改善
        higher = mod.bootstrap_improvement(TPUT_B, TPUT_C, "higher", 400, 5)
        hci = higher["median"]
        self.assertIsNotNone(hci)
        self.assertGreater(hci["lower"], 18.0)
        self.assertLess(hci["upper"], 22.0)
        # 反方向：候选更差 → 负改善
        worse = mod.bootstrap_improvement(TPUT_C, TPUT_B, "higher", 400, 5)
        self.assertLess(worse["median"]["upper"], -10.0)
        with self.assertRaises(ValueError):
            mod.bootstrap_improvement(BASE10, GOOD10, "sideways", 10, 0)
        with self.assertRaises(ValueError):
            mod.bootstrap_improvement(BASE10, GOOD10, "lower", 0, 0)

    def test_script_is_stdlib_only_and_has_main_guard(self):
        source = BENCH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
        allowed = {"__future__", "argparse", "json", "math", "random", "statistics", "sys", "pathlib", "typing"}
        self.assertEqual(imports - allowed, set(), f"bench_stats.py 引入了非白名单/非标准库模块: {imports - allowed}")
        self.assertIn('if __name__ == "__main__":', source)
        self.assertIn("raise SystemExit(main())", source)
        for forbidden in ("subprocess", "socket", "urllib", "requests", "pip ", "eval(", "exec(", "pickle"):
            self.assertNotIn(forbidden, source, f"bench_stats.py 不应包含 {forbidden!r}")
        for func in ("def percentile(", "def summarize(", "def bootstrap_improvement(", "def analyze_side(", "def main("):
            self.assertIn(func, source)


class BenchStatsCliTests(unittest.TestCase):
    """bench_stats.py CLI 行为：摘要、对比、verdict、门槛、预算、冷热、确定性。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="guncat-bench-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def write(self, name: str, obj) -> Path:
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8", newline="\n")
        return p

    def bench_json(self, doc: dict, *extra: str) -> dict:
        self.write("bench.json", doc)
        proc = run_cli(BENCH, "--input", "bench.json", "--format", "json", *extra, cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        return json.loads(proc.stdout)

    # ---- help / 摘要 ----

    def test_help_and_version(self):
        proc = run_cli(BENCH, "--help")
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        for flag in ("--input", "--baseline", "--candidate", "--direction", "--threshold-pct",
                     "--max-regression-pct", "--warmup", "--bootstrap", "--seed", "--format",
                     "--output", "--fail-on-regression"):
            self.assertIn(flag, proc.stdout)
        self.assertIn("improved", proc.stdout)
        self.assertIn("regressed", proc.stdout)
        ver = run_cli(BENCH, "--version")
        self.assertEqual(ver.returncode, 0, msg=out(ver))
        self.assertIn("bench_stats.py", ver.stdout)

    def test_summary_single_list(self):
        self.write("samples.json", [10, 12, 14, 16])
        proc = run_cli(BENCH, "--input", "samples.json", "--format", "json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        data = json.loads(proc.stdout)
        self.assertEqual(data["tool"], "bench_stats.py")
        self.assertEqual(data["mode"], "summary")
        self.assertEqual(data["metric"], "metric")
        self.assertEqual(data["direction"], "lower")
        s = data["side"]
        self.assertEqual(s["label"], "samples")
        self.assertEqual((s["n_total"], s["warmup"], s["n_used"]), (4, 0, 4))
        for key in ("cold", "warm"):
            self.assertEqual(s[key]["n"], 4)
            self.assertAlmostEqual(s[key]["median"], 13.0, places=6)
            self.assertAlmostEqual(s[key]["p95"], 15.7, places=6)
            self.assertAlmostEqual(s[key]["mad"], 2.0, places=6)
            self.assertAlmostEqual(s[key]["mad_scaled"], 2.9652, places=6)
            self.assertAlmostEqual(s[key]["mad_rel_pct"], 15.384615, places=6)
            self.assertAlmostEqual(s[key]["min"], 10.0, places=6)
            self.assertAlmostEqual(s[key]["max"], 16.0, places=6)
            self.assertAlmostEqual(s[key]["mean"], 13.0, places=6)
        # 4 个样本 < 5：应有低样本提醒
        self.assertTrue(any("n=4" in n and "不稳定" in n for n in data["notes"]), data["notes"])
        # 所有浮点数四舍五入到 6 位小数
        def walk(obj):
            if isinstance(obj, float):
                self.assertEqual(obj, round(obj, 6))
            elif isinstance(obj, dict):
                for v in obj.values():
                    walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    walk(v)
        walk(data)

    def test_summary_markdown_and_warmup_override(self):
        doc = {"label": "run-x", "samples": [200, 150, 10, 12, 14, 16], "warmup": 2}
        self.write("side.json", doc)
        proc = run_cli(BENCH, "--input", "side.json", "--metric", "latency_ms", "--unit", "ms", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        self.assertTrue(proc.stdout.startswith("# Benchmark 统计报告（单侧）"), proc.stdout[:80])
        for needle in ("冷（全部样本）", "热（稳态）", "run-x", "median", "p95", "MAD", "备注"):
            self.assertIn(needle, proc.stdout)
        jproc = run_cli(BENCH, "--input", "side.json", "--metric", "latency_ms", "--unit", "ms", "--format", "json", cwd=self.tmp)
        data = json.loads(jproc.stdout)
        self.assertEqual(data["metric"], "latency_ms")
        self.assertEqual(data["unit"], "ms")
        self.assertEqual(data["side"]["label"], "run-x")
        self.assertEqual((data["side"]["n_total"], data["side"]["warmup"], data["side"]["n_used"]), (6, 2, 4))
        self.assertAlmostEqual(data["side"]["cold"]["median"], 15.0, places=6)
        self.assertAlmostEqual(data["side"]["warm"]["median"], 13.0, places=6)
        self.assertAlmostEqual(data["side"]["warm"]["p95"], 15.7, places=6)
        self.assertTrue(any("warmup=2" in n for n in data["notes"]), data["notes"])

    def test_summary_cli_warmup_default(self):
        self.write("samples.json", [90, 80, 10, 12, 14, 16])
        proc = run_cli(BENCH, "--input", "samples.json", "--warmup", "2", "--format", "json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        data = json.loads(proc.stdout)
        self.assertEqual(data["side"]["warmup"], 2)
        self.assertEqual(data["side"]["n_used"], 4)
        self.assertAlmostEqual(data["side"]["cold"]["median"], 15.0)
        self.assertAlmostEqual(data["side"]["warm"]["median"], 13.0)

    # ---- 对比与 verdict ----

    def test_improved_lower_direction(self):
        data = self.bench_json(make_doc(BASE10, GOOD10))
        self.assertEqual(data["mode"], "compare")
        self.assertEqual(data["verdict"], "improved")
        self.assertEqual(data["baseline"]["label"], "base@rev1")
        self.assertEqual(data["candidate"]["label"], "cand@rev2")
        comp = data["comparison"]
        self.assertEqual(comp["primary"], "median")
        med = comp["median"]
        self.assertAlmostEqual(med["baseline"], 100.05, places=6)
        self.assertAlmostEqual(med["candidate"], 80.05, places=6)
        self.assertAlmostEqual(med["delta"], -20.0, places=6)
        self.assertAlmostEqual(med["improvement"], 20.0, places=6)
        self.assertAlmostEqual(med["improvement_pct"], 19.990005, places=4)
        ci = med["ci_pct"]
        self.assertIsNotNone(ci)
        self.assertEqual(ci["level"], 0.95)
        self.assertEqual(ci["valid_resamples"], 2000)
        self.assertAlmostEqual(ci["lower"], 19.469, places=2)
        self.assertAlmostEqual(ci["upper"], 20.559, places=2)
        self.assertGreater(ci["lower"], comp["threshold_pct"])
        self.assertEqual(comp["bootstrap"]["resamples"], 2000)
        self.assertEqual(comp["bootstrap"]["seed"], 0)
        self.assertEqual(comp["bootstrap"]["valid_median_resamples"], 2000)
        self.assertEqual(comp["threshold_pct"], 5.0)
        self.assertEqual(comp["max_regression_pct"], 0.0)
        # p95 辅助对比也给区间，且方向一致
        p95 = comp["p95"]
        self.assertIsNotNone(p95["ci_pct"])
        self.assertGreater(p95["improvement_pct"], 15.0)
        self.assertLess(p95["delta"], 0.0)
        self.assertGreater(p95["improvement"], 0.0)
        self.assertTrue(any("improved" in n for n in data["notes"]), data["notes"])

    def test_markdown_compare_report(self):
        self.write("bench.json", make_doc(BASE10, GOOD10, unit="ms", metric="latency_ms"))
        proc = run_cli(BENCH, "--input", "bench.json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        text = proc.stdout
        self.assertTrue(text.startswith("# Benchmark 统计报告"), text[:60])
        for needle in ("latency_ms", "ms", "越低越好", "base@rev1", "cand@rev2",
                       "**improved**", "中位数改善 +19.99%", "95% bootstrap CI [+19.47%, +20.56%]",
                       "## 分布", "## 对比（warm 稳态；正改善 = 更好）", "## 备注",
                       "median（主指标）", "p95（辅助）", "冷（全部）", "热（稳态）"):
            self.assertIn(needle, text, f"Markdown 缺少 {needle!r}")
        self.assertTrue(text.endswith("\n"))

    def test_regressed_and_fail_on_regression_exit_code(self):
        doc = make_doc(GOOD10, BASE10)
        data = self.bench_json(doc)
        self.assertEqual(data["verdict"], "regressed")
        med = data["comparison"]["median"]
        self.assertLess(med["improvement_pct"], -20.0)
        self.assertLess(med["ci_pct"]["upper"], -20.0)
        self.assertTrue(any("regressed" in n for n in data["notes"]), data["notes"])
        # 不带守卫标志 → 退出 0；带 --fail-on-regression → 退出 1
        self.write("bench.json", doc)
        normal = run_cli(BENCH, "--input", "bench.json", "--format", "json", cwd=self.tmp)
        self.assertEqual(normal.returncode, 0, msg=out(normal))
        guarded = run_cli(BENCH, "--input", "bench.json", "--fail-on-regression", cwd=self.tmp)
        self.assertEqual(guarded.returncode, 1, msg=out(guarded))
        self.assertIn("regressed", guarded.stderr)
        self.assertIn("**regressed**", guarded.stdout)

    def test_higher_direction_throughput(self):
        doc = make_doc(TPUT_B, TPUT_C, metric="throughput", unit="req/s", direction="higher")
        data = self.bench_json(doc)
        self.assertEqual(data["direction"], "higher")
        self.assertEqual(data["verdict"], "improved")
        med = data["comparison"]["median"]
        self.assertAlmostEqual(med["baseline"], 1000.0, places=6)
        self.assertAlmostEqual(med["candidate"], 1200.0, places=6)
        self.assertAlmostEqual(med["delta"], 200.0, places=6)
        self.assertAlmostEqual(med["improvement"], 200.0, places=6)
        self.assertAlmostEqual(med["improvement_pct"], 20.0, places=6)
        self.assertGreater(med["ci_pct"]["lower"], 18.0)
        self.assertLess(med["ci_pct"]["upper"], 22.0)
        # 反向：候选在越高越好的方向上的退化
        reverse = self.bench_json(make_doc(TPUT_C, TPUT_B, metric="throughput", unit="req/s", direction="higher"))
        self.assertEqual(reverse["verdict"], "regressed")
        self.assertLess(reverse["comparison"]["median"]["improvement_pct"], 0.0)

    def test_inconclusive_noise_and_guard_does_not_fire(self):
        doc = make_doc(NOISE_B, NOISE_C)
        data = self.bench_json(doc)
        self.assertEqual(data["verdict"], "inconclusive")
        ci = data["comparison"]["median"]["ci_pct"]
        self.assertLess(ci["lower"], 0.0)
        self.assertGreater(ci["upper"], 0.0)
        self.assertTrue(any("inconclusive" in n for n in data["notes"]), data["notes"])
        self.write("bench.json", doc)
        proc = run_cli(BENCH, "--input", "bench.json", "--fail-on-regression", "--format", "json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))

    def test_threshold_gates_improved(self):
        # 约 3% 改善，默认门槛 5% → inconclusive；门槛降到 2% → improved
        doc = make_doc(BASE10, SLOW_SMALL10)
        data = self.bench_json(doc)
        self.assertEqual(data["verdict"], "inconclusive")
        med = data["comparison"]["median"]
        self.assertAlmostEqual(med["improvement_pct"], 2.999, places=2)
        self.assertGreater(med["ci_pct"]["lower"], 2.0)
        self.assertLess(med["ci_pct"]["lower"], 5.0)
        lower_gate = self.bench_json(doc, "--threshold-pct", "2")
        self.assertEqual(lower_gate["verdict"], "improved")
        self.assertEqual(lower_gate["comparison"]["threshold_pct"], 2.0)
        # 门槛 0：区间整体为正 → improved，但 notes 提醒这是弱证据
        zero_gate = self.bench_json(doc, "--threshold-pct", "0")
        self.assertEqual(zero_gate["verdict"], "improved")
        self.assertTrue(any("threshold_pct=0" in n for n in zero_gate["notes"]), zero_gate["notes"])

    def test_regression_budget_gates_regressed(self):
        # 约 3% 退化：预算 0 → regressed；预算 1% → regressed；预算 5% → inconclusive
        doc = make_doc(BASE10, SLOW3_10)
        strict = self.bench_json(doc)
        self.assertEqual(strict["verdict"], "regressed")
        med = strict["comparison"]["median"]
        self.assertAlmostEqual(med["improvement_pct"], -2.9985, places=2)
        self.assertLess(med["ci_pct"]["upper"], 0.0)
        budget1 = self.bench_json(doc, "--max-regression-pct", "1")
        self.assertEqual(budget1["verdict"], "regressed")
        self.assertEqual(budget1["comparison"]["max_regression_pct"], 1.0)
        # 有预算时守卫仍会变红：1% 退化预算挡不住约 3% 的退化
        self.write("bench.json", doc)
        guarded = run_cli(BENCH, "--input", "bench.json", "--max-regression-pct", "1",
                          "--fail-on-regression", "--format", "json", cwd=self.tmp)
        self.assertEqual(guarded.returncode, 1, msg=out(guarded))
        budget5 = self.bench_json(doc, "--max-regression-pct", "5")
        self.assertEqual(budget5["verdict"], "inconclusive")
        self.assertEqual(budget5["comparison"]["max_regression_pct"], 5.0)

    def test_warmup_cold_vs_warm_comparison(self):
        doc = make_doc(
            WARM_B, WARM_C,
            baseline={"label": "base-warm", "samples": WARM_B, "warmup": 3},
            candidate={"label": "cand-warm", "samples": WARM_C, "warmup": 3},
        )
        data = self.bench_json(doc)
        base = data["baseline"]
        self.assertEqual((base["n_total"], base["warmup"], base["n_used"]), (10, 3, 7))
        self.assertAlmostEqual(base["cold"]["median"], 100.25, places=6)
        self.assertAlmostEqual(base["warm"]["median"], 100.0, places=6)
        # 对比使用 warm：100.0 → 80.0 = +20%
        med = data["comparison"]["median"]
        self.assertAlmostEqual(med["baseline"], 100.0, places=6)
        self.assertAlmostEqual(med["candidate"], 80.0, places=6)
        self.assertAlmostEqual(med["improvement_pct"], 20.0, places=6)
        self.assertEqual(data["verdict"], "improved")
        self.assertTrue(any("预热" in n for n in data["notes"]), data["notes"])

    def test_baseline_candidate_files_and_warmup_priority(self):
        self.write("base.json", BASE10)
        self.write("cand.json", {"label": "cand-fast", "samples": GOOD10, "warmup": 1})
        proc = run_cli(
            BENCH, "--baseline", "base.json", "--candidate", "cand.json",
            "--metric", "custom_ms", "--unit", "ms", "--direction", "lower",
            "--threshold-pct", "5", "--warmup", "3", "--bootstrap", "500", "--seed", "3",
            "--format", "json", cwd=self.tmp,
        )
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        data = json.loads(proc.stdout)
        self.assertEqual(data["metric"], "custom_ms")
        self.assertEqual(data["direction"], "lower")
        self.assertEqual(data["baseline"]["label"], "baseline")
        self.assertEqual(data["baseline"]["warmup"], 3)       # CLI --warmup 默认值生效
        self.assertEqual(data["baseline"]["n_used"], 7)
        self.assertEqual(data["candidate"]["label"], "cand-fast")
        self.assertEqual(data["candidate"]["warmup"], 1)      # 侧对象显式 warmup 优先
        self.assertEqual(data["candidate"]["n_used"], 9)
        self.assertEqual(data["comparison"]["bootstrap"]["resamples"], 500)
        self.assertEqual(data["comparison"]["bootstrap"]["seed"], 3)
        self.assertEqual(data["verdict"], "improved")
        # markdown 模式也可用
        mdproc = run_cli(BENCH, "--baseline", "base.json", "--candidate", "cand.json", cwd=self.tmp)
        self.assertEqual(mdproc.returncode, 0, msg=out(mdproc))
        self.assertIn("# Benchmark 统计报告", mdproc.stdout)
        self.assertIn("baseline", mdproc.stdout)
        self.assertIn("cand-fast", mdproc.stdout)

    def test_bootstrap_zero_point_estimate_only(self):
        data = self.bench_json(make_doc(BASE10, GOOD10), "--bootstrap", "0")
        self.assertEqual(data["verdict"], "point_estimate_only")
        med = data["comparison"]["median"]
        self.assertIsNone(med["ci_pct"])
        self.assertIsNone(data["comparison"]["p95"]["ci_pct"])
        self.assertAlmostEqual(med["improvement_pct"], 19.990005, places=4)
        self.assertEqual(data["comparison"]["bootstrap"]["resamples"], 0)
        self.assertEqual(data["comparison"]["bootstrap"]["valid_median_resamples"], 0)
        self.assertTrue(any("bootstrap 已关闭" in n for n in data["notes"]), data["notes"])
        self.write("bench.json", make_doc(BASE10, GOOD10))
        guarded = run_cli(BENCH, "--input", "bench.json", "--bootstrap", "0", "--fail-on-regression", "--format", "json", cwd=self.tmp)
        self.assertEqual(guarded.returncode, 0, msg=out(guarded))

    def test_insufficient_samples(self):
        data = self.bench_json(make_doc(BASE10, [80]))
        self.assertEqual(data["verdict"], "insufficient_samples")
        med = data["comparison"]["median"]
        self.assertIsNone(med["ci_pct"])
        self.assertAlmostEqual(med["improvement_pct"], 20.04, places=2)
        self.assertTrue(any("insufficient_samples" in n for n in data["notes"]), data["notes"])
        self.write("bench.json", make_doc(BASE10, [80]))
        guarded = run_cli(BENCH, "--input", "bench.json", "--fail-on-regression", "--format", "json", cwd=self.tmp)
        self.assertEqual(guarded.returncode, 0, msg=out(guarded))

    def test_seed_determinism(self):
        doc = make_doc(BASE10, GOOD10)
        run_a = self.bench_json(doc, "--seed", "7")
        run_b = self.bench_json(doc, "--seed", "7")
        run_c = self.bench_json(doc, "--seed", "8")
        self.assertEqual(run_a, run_b, "同一 seed 两次运行应完全一致")
        self.assertEqual(run_a["comparison"]["bootstrap"]["seed"], 7)
        self.assertEqual(run_c["comparison"]["bootstrap"]["seed"], 8)
        # 点估计与判定不随 seed 改变；区间允许不同
        self.assertEqual(run_a["comparison"]["median"]["improvement_pct"], run_c["comparison"]["median"]["improvement_pct"])
        self.assertEqual(run_a["verdict"], run_c["verdict"])
        self.assertNotEqual(run_a["comparison"]["median"]["ci_pct"], run_c["comparison"]["median"]["ci_pct"])

    def test_zero_or_negative_median_is_not_judged(self):
        # 基线中位数为 0：百分比无定义 → inconclusive，并给出说明；不应崩溃或误判改善
        data = self.bench_json(make_doc([0, 0, 0, 1, 1], [0, 0, 0, 0, 0], threshold_pct=0.0))
        self.assertEqual(data["verdict"], "inconclusive")
        med = data["comparison"]["median"]
        self.assertIsNone(med["improvement_pct"])
        # p95 基线为 1.0（>0），其百分比仍有定义：候选 p95 0.0 更低 → +100%；判定只看主指标中位数
        self.assertAlmostEqual(data["comparison"]["p95"]["baseline"], 1.0, places=6)
        self.assertAlmostEqual(data["comparison"]["p95"]["improvement_pct"], 100.0, places=6)
        self.assertTrue(any("基线中位数" in n for n in data["notes"]), data["notes"])
        # 全 0 基线：所有重采样中位数为 0 → 有效重采样 0，ci 为 null
        all_zero = self.bench_json(make_doc([0, 0, 0, 0], [1, 1, 1, 1], threshold_pct=0.0))
        self.assertEqual(all_zero["verdict"], "inconclusive")
        self.assertIsNone(all_zero["comparison"]["median"]["ci_pct"])
        self.assertEqual(all_zero["comparison"]["bootstrap"]["valid_median_resamples"], 0)
        self.write("bench.json", make_doc([0, 0, 0, 1, 1], [0, 0, 0, 0, 0], threshold_pct=0.0))
        proc = run_cli(BENCH, "--input", "bench.json", "--fail-on-regression", "--format", "json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))

    def test_threshold_field_in_json_and_cli_override(self):
        doc = make_doc(BASE10, SLOW_SMALL10, threshold_pct=2.0, max_regression_pct=4.0)
        data = self.bench_json(doc)
        self.assertEqual(data["verdict"], "improved")
        self.assertEqual(data["comparison"]["threshold_pct"], 2.0)
        self.assertEqual(data["comparison"]["max_regression_pct"], 4.0)
        # CLI 覆盖 JSON
        overridden = self.bench_json(doc, "--threshold-pct", "5")
        self.assertEqual(overridden["verdict"], "inconclusive")
        self.assertEqual(overridden["comparison"]["threshold_pct"], 5.0)

    def test_p95_uses_r7_and_warm_stats(self):
        mod = load_bench_module()
        data = self.bench_json(make_doc(BASE10, GOOD10))
        expected_b95 = mod.percentile(sorted(BASE10), 0.95)
        expected_c95 = mod.percentile(sorted(GOOD10), 0.95)
        self.assertAlmostEqual(data["baseline"]["warm"]["p95"], round(expected_b95, 6), places=5)
        self.assertAlmostEqual(data["candidate"]["warm"]["p95"], round(expected_c95, 6), places=5)
        self.assertAlmostEqual(data["comparison"]["p95"]["baseline"], round(expected_b95, 6), places=5)
        self.assertAlmostEqual(data["comparison"]["p95"]["candidate"], round(expected_c95, 6), places=5)
        self.assertAlmostEqual(data["comparison"]["p95"]["delta"], round(expected_c95 - expected_b95, 6), places=5)


class BenchStatsErrorAndOutputTests(unittest.TestCase):
    """错误输入退出码 2 与 --output 工作区约束。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="guncat-bench-err-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.valid = self.tmp / "valid.json"
        self.valid.write_text(json.dumps(make_doc(BASE10, GOOD10)), encoding="utf-8", newline="\n")

    def write(self, name: str, obj) -> Path:
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8", newline="\n")
        return p

    def assert_data_error(self, args, needle: str, *, cwd: Path | None = None):
        proc = run_cli(BENCH, *args, cwd=cwd or self.tmp)
        self.assertEqual(proc.returncode, 2, msg=f"args={args!r}\n{out(proc)}")
        self.assertIn("错误:", proc.stderr, msg=out(proc))
        self.assertIn(needle, proc.stderr, msg=out(proc))
        self.assertNotIn("Traceback", proc.stderr, msg=out(proc))
        return proc

    def test_no_input_and_io_errors(self):
        self.assert_data_error([], "缺少输入")
        self.assert_data_error(["--input", "nope.json"], "找不到输入文件")
        (self.tmp / "bad.json").write_text("{not json", encoding="utf-8")
        self.assert_data_error(["--input", "bad.json"], "JSON 解析失败")
        (self.tmp / "latin.json").write_bytes(b"\xff\xfe[1,2,3]")
        self.assert_data_error(["--input", "latin.json"], "UTF-8")

    def test_invalid_samples(self):
        cases = [
            ({"samples": []}, "为空"),
            ({"samples": [1, -2]}, "不能为负"),
            ({"samples": ["1"]}, "必须是数字"),
            ({"samples": [True]}, "必须是数字"),
            ({"samples": [None]}, "必须是数字"),
            ({"samples": [float("nan")]}, "必须是有限数字"),
            ({"samples": [float("inf")]}, "必须是有限数字"),
            ({"samples": "abc"}, "必须是数字数组"),
            ({"samples": [1, 2], "warmup": 2}, "必须小于样本数"),
            ({"samples": [1, 2], "warmup": 1.5}, "整数"),
            ({"samples": [1, 2], "warmup": -1}, ">= 0 的整数"),
            ({"samples": [1, 2], "label": ""}, "label"),
            (123, "必须是样本数组或含 samples 的对象"),
            ({"baseline": [1, 2, 3]}, "必须同时包含 baseline 与 candidate"),
            (make_doc(BASE10, GOOD10, direction="sideways"), "direction 必须是"),
            (make_doc(BASE10, GOOD10, threshold_pct=-1), "threshold_pct 必须是 >= 0"),
            (make_doc(BASE10, GOOD10, max_regression_pct=-2), "max_regression_pct 必须是 >= 0"),
            (make_doc(BASE10, GOOD10, bootstrap=-1), "bootstrap 必须是 >= 0 的整数"),
            (make_doc(BASE10, GOOD10, seed="abc"), "seed 必须是整数"),
            (make_doc(BASE10, GOOD10, metric=""), "metric 必须是非空字符串"),
            ({"samples": [1, 2], "warmup": True}, ">= 0 的整数"),
        ]
        for i, (payload, needle) in enumerate(cases):
            with self.subTest(i=i, needle=needle):
                self.write(f"bad-{i}.json", payload)
                self.assert_data_error(["--input", f"bad-{i}.json"], needle)

    def test_invalid_cli_arguments(self):
        self.assert_data_error(["--input", "valid.json", "--threshold-pct", "-1"], "threshold_pct 必须是 >= 0")
        self.assert_data_error(["--input", "valid.json", "--max-regression-pct", "-2"], "max_regression_pct 必须是 >= 0")
        self.assert_data_error(["--input", "valid.json", "--bootstrap", "-1"], "bootstrap 必须是 >= 0 的整数")
        self.assert_data_error(["--input", "valid.json", "--warmup", "-1"], "warmup 必须是 >= 0 的整数")
        self.assert_data_error(["--input", "valid.json", "--baseline", "valid.json"], "不能同时使用")
        self.assert_data_error(["--baseline", "valid.json"], "必须同时提供")
        self.write("side.json", {"label": "x", "samples": BASE10})
        self.assert_data_error(["--input", "valid.json", "--candidate", "side.json"], "不能同时使用")
        # --baseline 传入完整对比对象 → 提示改用 --input
        self.assert_data_error(["--baseline", "valid.json", "--candidate", "side.json"], "--input")
        # argparse 自身错误（退出码 2，usage）
        proc = run_cli(BENCH, "--input", "valid.json", "--format", "xml", cwd=self.tmp)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid choice", proc.stderr)
        proc = run_cli(BENCH, "--input", "valid.json", "--direction", "sideways", cwd=self.tmp)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid choice", proc.stderr)

    def test_warmup_equals_sample_count_is_error(self):
        self.assert_data_error(["--input", "valid.json", "--warmup", "10"], "必须小于样本数")
        self.write("small.json", {"label": "s", "samples": [1, 2, 3]})
        self.assert_data_error(["--input", "small.json", "--warmup", "3"], "必须小于样本数")
        # warmup == n-1 合法：n_used=1 → 仍可输出摘要（不崩溃）
        proc = run_cli(BENCH, "--input", "small.json", "--warmup", "2", "--format", "json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "summary")
        self.assertEqual(data["side"]["n_used"], 1)
        self.assertAlmostEqual(data["side"]["warm"]["median"], 3.0)

    def test_output_file_json_and_markdown(self):
        # Markdown 输出到嵌套相对目录（自动建父目录）
        proc = run_cli(BENCH, "--input", "valid.json", "--format", "markdown", "--output", "reports/bench-report.md", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        self.assertIn("已写入", proc.stdout)
        self.assertIn("reports/bench-report.md", proc.stdout)
        md = self.tmp / "reports" / "bench-report.md"
        self.assertTrue(md.is_file())
        text = md.read_text(encoding="utf-8")
        self.assertIn("# Benchmark 统计报告", text)
        self.assertIn("**improved**", text)
        self.assertIn("median（主指标）", text)
        # JSON 输出
        proc = run_cli(BENCH, "--input", "valid.json", "--format", "json", "--output", "reports/bench-report.json", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, msg=out(proc))
        self.assertIn("bench-report.json", proc.stdout)
        data = json.loads((self.tmp / "reports" / "bench-report.json").read_text(encoding="utf-8"))
        self.assertEqual(data["verdict"], "improved")
        self.assertEqual(data["mode"], "compare")
        # 无 --output 时 stdout 就是纯 JSON / Markdown（可解析，无额外确认行）
        sproc = run_cli(BENCH, "--input", "valid.json", "--format", "json", cwd=self.tmp)
        self.assertEqual(json.loads(sproc.stdout)["verdict"], "improved")
        mproc = run_cli(BENCH, "--input", "valid.json", cwd=self.tmp)
        self.assertTrue(mproc.stdout.startswith("# Benchmark 统计报告"))
        self.assertNotIn("已写入", mproc.stdout)

    def test_output_rejects_escape_and_absolute_and_directory(self):
        escape_name = f"guncat_escape_{os.getpid()}_{id(self)}.md"
        escaped = self.tmp.parent / escape_name
        if escaped.exists():
            escaped.unlink()
        self.assert_data_error(["--input", "valid.json", "--output", f"../{escape_name}"], "工作区之外")
        self.assertFalse(escaped.exists(), "越界输出不应创建文件")
        abs_target = self.tmp / "abs-report.md"
        self.assert_data_error(["--input", "valid.json", "--output", str(abs_target)], "绝对路径")
        self.assertFalse(abs_target.exists(), "绝对路径输出不应创建文件")
        (self.tmp / "reports").mkdir()
        self.assert_data_error(["--input", "valid.json", "--output", "reports"], "目录")
        # 越界但尚不存在的子目录也拒绝
        self.assert_data_error(["--input", "valid.json", "--output", "sub/../../outside.md"], "工作区之外")

    def test_output_still_written_on_regression_guard(self):
        # --fail-on-regression 时仍写出报告（供 CI 留存），退出码 1
        reg = make_doc(GOOD10, BASE10)
        self.write("reg.json", reg)
        proc = run_cli(BENCH, "--input", "reg.json", "--output", "out/reg.json", "--format", "json",
                       "--fail-on-regression", cwd=self.tmp)
        self.assertEqual(proc.returncode, 1, msg=out(proc))
        data = json.loads((self.tmp / "out" / "reg.json").read_text(encoding="utf-8"))
        self.assertEqual(data["verdict"], "regressed")


if __name__ == "__main__":
    unittest.main()

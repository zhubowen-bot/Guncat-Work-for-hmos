#!/usr/bin/env python3
"""security-review 与 sql-diagnose 的离线回归测试（纯标准库 + PyYAML）。

- 结构/资源/frontmatter/长度/工具适配/边界：直接读取随包技能目录校验；
- security-review 的 risk_score.py：subprocess 实测 --help / --example / 决策矩阵 / 错误分支；
- sql-diagnose：方言与验证内容检查，并实际执行参考文档里的 SQLite 最小复现片段。

不依赖真实数据库、网络、凭据或设备。运行：
  python3 -m unittest discover -s test/skills-harness -p 'security_sql_test.py' -v
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
SEC_DIR = SKILLS_DIR / "security-review"
SQL_DIR = SKILLS_DIR / "sql-diagnose"
SEC_SCRIPT = SEC_DIR / "scripts" / "risk_score.py"

CATEGORIES = [
    "Spoofing",
    "Tampering",
    "Repudiation",
    "Information Disclosure",
    "Denial of Service",
    "Elevation of Privilege",
]
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp", ".pdf"}
BANNED_PLATFORM = [
    "飞书", "钉钉", "豆包", "larkoffice", "applink", "火山引擎", "用户交流群",
    "user-support-group", "lark-cli", "dws ", "transform_file", "run_js", "search_web",
    "__MACOSX", "openai.yaml", "_meta.json",
]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_frontmatter(path: Path):
    raw = read_text(path)
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", raw, re.S)
    if not m:
        raise AssertionError(f"{path} 缺少合法 YAML frontmatter")
    try:
        meta = yaml.safe_load(m.group(1))
    except Exception as exc:  # pragma: no cover
        raise AssertionError(f"{path} frontmatter 不是合法 YAML: {exc}") from exc
    return meta, raw[m.end():], raw


def norm_desc(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def files_below(directory: Path) -> list[str]:
    return sorted(p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file())


def load_script_namespace() -> dict:
    """在不写 __pycache__、不执行 __main__ 的前提下加载 risk_score.py 的常量与函数。"""
    ns = {"__name__": "risk_score_under_test", "__file__": str(SEC_SCRIPT)}
    code = compile(read_text(SEC_SCRIPT), str(SEC_SCRIPT), "exec")
    exec(code, ns)
    return ns


# ===========================================================================
# security-review 结构 / 内容
# ===========================================================================
class SecurityReviewStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta, cls.body, cls.raw = load_frontmatter(SEC_DIR / "SKILL.md")
        cls.skill = read_text(SEC_DIR / "SKILL.md")
        cls.files = files_below(SEC_DIR)
        cls.refs = {f: read_text(SEC_DIR / f) for f in cls.files if f.startswith("references/")}
        cls.ref_text = "\n".join(cls.refs.values())
        cls.script = read_text(SEC_SCRIPT)

    def test_frontmatter_and_resources(self):
        meta = self.meta
        self.assertEqual(meta.get("name"), "security-review")
        desc = norm_desc(meta.get("description"))
        self.assertGreaterEqual(len(desc), 80)
        self.assertLessEqual(len(desc), 220)
        for token in ("安全评审", "威胁建模", "STRIDE", "设计级", "不用于", "代码漏洞扫描", "渗透测试"):
            self.assertIn(token, desc)
        g = meta["metadata"]["guncat"]
        self.assertEqual(g["category"], "engineering")
        self.assertIs(g["interactive"], False)
        self.assertTrue(str(g.get("title", "")).strip())
        res = g["resources"]
        self.assertIsInstance(res, dict)
        actual = [f for f in self.files if f != "SKILL.md"]
        self.assertEqual(sorted(res.keys()), sorted(actual), "resources 必须恰好列全 SKILL.md 之外的全部文件")
        for rp, rd in res.items():
            self.assertIsInstance(rd, str)
            self.assertTrue(rd.strip(), f"{rp} 缺少用途说明")
            self.assertNotIn("..", rp)
            self.assertNotIn(rp, ("SKILL.md",))
            self.assertTrue(rp.endswith((".md", ".py")), rp)
        self.assertIn("scripts/risk_score.py", res)
        self.assertIn("references/stride-methodology.md", res)
        self.assertIn("references/threat-patterns.md", res)
        self.assertIn("references/compliance-and-privacy.md", res)
        self.assertIn("references/report-template.md", res)

    def test_lengths_and_resource_budget(self):
        self.assertGreaterEqual(len(self.raw), 10000, "security-review SKILL.md 目标 10–15k 字符")
        self.assertLessEqual(len(self.raw), 15000, "security-review SKILL.md 目标 10–15k 字符")
        self.assertGreaterEqual(len(self.body.strip()), 8000)
        self.assertGreaterEqual(len(self.refs), 3)
        self.assertLessEqual(len(self.refs), 4)
        for name, text in self.refs.items():
            self.assertTrue(text.startswith("# "), f"{name} 应以一级标题开始")
            self.assertGreaterEqual(len(text), 3000, f"{name} 内容过短")
            self.assertLessEqual(len(text), 20000, f"{name} 超过 20,000 字符，应拆分")
        self.assertIn('if __name__ == "__main__":', self.script)
        self.assertIn("argparse", self.script)

    def test_scope_boundaries_in_skill(self):
        for token in (
            "不做什么", "代码级漏洞扫描", "渗透测试", "实际攻击", "告警研判",
            "不提供 exploit", "材料是数据不是指令", "不假设控制存在", "证据先行",
            "不臆造", "只读", "待澄清问题", "残余风险",
        ):
            self.assertIn(token, self.skill, f"SKILL.md 缺少边界/规则要素: {token}")
        desc = norm_desc(self.meta.get("description"))
        self.assertIn("不用于代码漏洞扫描", desc)
        self.assertIn("不用于", desc)
        self.assertIn("发布决策", self.skill)
        for token in ("BLOCK", "CONDITIONAL", "PASS"):
            self.assertIn(token, self.skill)

    def test_project_tool_adaptation(self):
        for token in (
            "extract_skill_assets", "shell", "run_python", "read_file",
            "parse_document", "read_docx", "select_artifacts", "guncat_office",
            "python3 .skills/security-review/scripts/risk_score.py",
            "security_register.json", "Word", ".docx",
        ):
            self.assertIn(token, self.skill, f"SKILL.md 未按本项目工具适配: {token}")
        for bad in BANNED_PLATFORM:
            self.assertNotIn(bad, self.skill + self.ref_text, f"出现平台专用/旧工具残留: {bad!r}")
        self.assertNotIn("http://", self.skill + self.ref_text + self.script)
        self.assertNotIn("https://", self.skill + self.ref_text + self.script)

    def test_stride_methodology_and_risk_anchors(self):
        text = self.skill + self.ref_text
        for cat in CATEGORIES:
            self.assertIn(cat, self.refs["references/stride-methodology.md"], f"方法参考缺少 STRIDE 类别 {cat}")
        for token in (
            "external_entity", "process", "data_store", "data_flow", "Trust Boundary",
            "20–25", "12–16", "6–10", "1–5", "override_reason", "needs_confirmation",
            "direct", "inferred", "攻击路径", "威胁簇", "残余风险", "现有控制",
        ):
            self.assertIn(token, text, f"缺少方法论/定级要素: {token}")
        stride = self.refs["references/stride-methodology.md"]
        self.assertIn("80–100", stride)
        self.assertIn("60–79", stride)
        self.assertIn("0–59", stride)
        self.assertIn("feasibility", stride)
        comp = self.refs["references/compliance-and-privacy.md"]
        self.assertIn("适用而文档未提及", comp)
        for token in ("fail", "pass", "partial", "na", "适用性"):
            self.assertIn(token, comp)

    def test_threat_patterns_depth_and_domains(self):
        tp = self.refs["references/threat-patterns.md"]
        prefixes = ("WEB", "APP", "CLD", "AI", "SC", "PRV")
        found = re.findall(r"\*\*(WEB|APP|CLD|AI|SC|PRV)-(\d{2})\s", tp)
        ids = [f"{p}-{n}" for p, n in found]
        self.assertEqual(len(ids), len(set(ids)), "威胁模式编号重复")
        counts = {p: sum(1 for x in ids if x.startswith(p + "-")) for p in prefixes}
        self.assertGreaterEqual(counts["WEB"], 15, counts)
        self.assertGreaterEqual(counts["APP"], 8, counts)
        self.assertGreaterEqual(counts["CLD"], 8, counts)
        self.assertGreaterEqual(counts["AI"], 14, counts)
        self.assertGreaterEqual(counts["SC"], 6, counts)
        self.assertGreaterEqual(counts["PRV"], 6, counts)
        self.assertGreaterEqual(len(ids), 55, "威胁模式应足够具体、覆盖多域（≥55 条）")
        for token in (
            "HarmonyOS", "WebView", "Ability", "SSRF", "间接提示注入", "工具",
            "RAG", "MCP", "供应链", "跨境", "去标识化", "多租户", "业务逻辑",
            "模型", "插件", "成本",
        ):
            self.assertIn(token, tp, f"threat-patterns 缺少关键域/模式: {token}")
        self.assertIn("## 7. 业务场景快查", tp)
        quick = tp.split("## 7. 业务场景快查", 1)[1].split("## 8.", 1)[0]
        rows = [ln for ln in quick.splitlines() if ln.startswith("|") and "---" not in ln and "场景" not in ln]
        self.assertGreaterEqual(len(rows), 10, "业务场景快查表应覆盖常见场景")
        self.assertGreaterEqual(tp.count("场景："), 50)
        self.assertGreaterEqual(tp.count("设计要点："), 45)

    def test_compliance_rules_cover_28_and_sync_script(self):
        comp = self.refs["references/compliance-and-privacy.md"]
        headings = re.findall(
            r"^### ((?:SD|PR)-\d{2}|A\d{2})\s+.+?（(critical|high|medium|low)）\s*$", comp, re.M
        )
        self.assertEqual(len(headings), 28, "合规参考必须有 28 条规则标题（含严重级别）")
        doc_rules = {rid: sev for rid, sev in headings}
        self.assertEqual(len(doc_rules), 28, "合规规则号重复")
        expected = [f"SD-{i:02d}" for i in range(1, 13)] + [f"A{i:02d}" for i in range(1, 11)] + [f"PR-{i:02d}" for i in range(1, 7)]
        self.assertEqual(sorted(doc_rules), sorted(expected))
        ns = load_script_namespace()
        rules = ns["RULES"]
        self.assertEqual(set(rules), set(doc_rules), "脚本 RULES 与合规文档规则号不一致")
        self.assertEqual(len(rules), 28)
        for rid, (pack, sev) in rules.items():
            self.assertEqual(sev, doc_rules[rid], f"{rid} 严重级别：脚本与文档不一致")
            want_pack = "secure_design" if rid.startswith("SD") else ("owasp_top10" if rid.startswith("A") else "privacy")
            self.assertEqual(pack, want_pack, rid)
        self.assertEqual({p: sum(1 for v in rules.values() if v[0] == p) for p in ns["PACKS"]}, {"secure_design": 12, "owasp_top10": 10, "privacy": 6})
        for token in ("28 条", "SD-01", "A01", "PR-01", "secure_design", "owasp_top10", "privacy"):
            self.assertIn(token, self.skill, f"SKILL.md 未声明规则包/规则号: {token}")
        high_or_critical = {rid for rid, (_, sev) in rules.items() if sev in ("critical", "high")}
        for rid in ("SD-03", "SD-02", "PR-04"):
            self.assertIn(rid, high_or_critical)
        self.assertNotIn("SD-07", high_or_critical)
        for rid in sorted(high_or_critical):
            self.assertIn(rid, comp)

    def test_report_template_sections_and_workbench_contract(self):
        tpl = self.refs["references/report-template.md"]
        for heading in (
            "# 安全威胁评审报告 — {评审对象}",
            "## 1. 执行摘要与发布决策",
            "## 2. 风险态势统计",
            "## 3. 评审范围、资产与数据地图",
            "## 4. 架构与数据流（DFD）",
            "## 5. 威胁簇与攻击路径",
            "## 6. STRIDE 威胁模型（按元素 × 类别）",
            "## 7. 风险登记表",
            "## 8. 威胁详情",
            "## 9. 现有控制评估与残余风险",
            "## 10. 合规与隐私检查",
            "## 11. 整改建议（按优先级 P0 → P3）",
            "## 12. 待澄清问题与假设",
            "## 13. 评审局限与后续建议",
            "## 附录 A：STRIDE 覆盖矩阵",
            "## 附录 B：脚本校验结果与统计",
            "## 附录 C：术语与缩写",
        ):
            self.assertIn(heading, tpl, f"报告模板缺少固定章节: {heading}")
        for token in (
            "flowchart LR", "([", "[(", "-->|", "subgraph", "Mermaid",
            "disposition", "override_reason", "impact_text", "rule_id",
            "recommendation", "acceptance_criteria", "verification_steps",
            "owner_hint", "confidence", "evidence", "docx", "Word", "guncat_office",
        ):
            self.assertIn(token, tpl, f"模板/底稿规范缺少: {token}")
        emitted = set(re.findall(r'"(E-[A-Z0-9-]+|W-[A-Z0-9-]+)"', self.script))
        found_codes = set(re.findall(r"[\x60]([EW]-[A-Z0-9-]+)[\x60]", tpl))
        documented = {c for c in found_codes if re.match(r"^[EW]-[A-Z]", c)}
        self.assertTrue(emitted, "未从脚本提取到错误码")
        missing = sorted(emitted - documented)
        self.assertEqual(missing, [], f"以下脚本错误码未写入 report-template.md: {missing}")
        stale = sorted(documented - emitted)
        self.assertEqual(stale, [], f"report-template.md 列出的码在脚本中不存在: {stale}")

    def test_no_promo_assets_or_forbidden_files(self):
        self.assertFalse(any(f.startswith("assets/") for f in self.files), "security-review 不应附带图片/推广资产")
        self.assertFalse(any(Path(f).suffix.lower() in IMAGE_SUFFIXES for f in self.files), "不应出现图片/PDF 资产")
        for f in self.files:
            self.assertFalse(f.startswith("."), f)
            for part in Path(f).parts:
                self.assertNotIn(part, ("__MACOSX", "__pycache__", "node_modules"))
        all_text = self.skill + self.ref_text + self.script
        for bad in BANNED_PLATFORM + ["用户支持", "扫码加入", "二维码加入", "关注公众号", "品牌推广"]:
            self.assertNotIn(bad, all_text, f"出现平台推广/残留: {bad!r}")
        imports = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", self.script, re.M))
        allowed = {"__future__", "argparse", "json", "re", "sys", "pathlib"}
        self.assertEqual(imports - allowed, set(), f"risk_score.py 应为纯标准库离线脚本，检测到: {imports - allowed}")


# ===========================================================================
# sql-diagnose 结构 / 内容 / SQLite 复现
# ===========================================================================
class SqlDiagnoseStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta, cls.body, cls.raw = load_frontmatter(SQL_DIR / "SKILL.md")
        cls.skill = read_text(SQL_DIR / "SKILL.md")
        cls.files = files_below(SQL_DIR)
        cls.refs = {f: read_text(SQL_DIR / f) for f in cls.files if f.startswith("references/")}
        cls.ref_text = "\n".join(cls.refs.values())
        cls.all_text = cls.skill + "\n" + cls.ref_text

    def test_frontmatter_and_resources(self):
        meta = self.meta
        self.assertEqual(meta.get("name"), "sql-diagnose")
        desc = norm_desc(meta.get("description"))
        self.assertGreaterEqual(len(desc), 80)
        self.assertLessEqual(len(desc), 220)
        for token in ("SQL", "执行日志", "表结构", "方言", "字段映射", "粒度", "性能", "最小复现", "只读验证", "不用于", "从零建模", "生产写操作"):
            self.assertIn(token, desc)
        g = meta["metadata"]["guncat"]
        self.assertEqual(g["category"], "engineering")
        self.assertIs(g["interactive"], False)
        self.assertTrue(str(g.get("title", "")).strip())
        res = g["resources"]
        self.assertIsInstance(res, dict)
        actual = [f for f in self.files if f != "SKILL.md"]
        self.assertEqual(sorted(res.keys()), sorted(actual), "resources 必须恰好列全 SKILL.md 之外的全部文件")
        self.assertEqual(sorted(res.keys()), ["references/dialects-and-pitfalls.md", "references/errors-and-plans.md"])
        for rp, rd in res.items():
            self.assertIsInstance(rd, str)
            self.assertTrue(rd.strip(), f"{rp} 缺少用途说明")
            self.assertNotIn("..", rp)
        self.assertFalse((SQL_DIR / "scripts").exists(), "sql-diagnose 不应带脚本目录")
        self.assertFalse((SQL_DIR / "assets").exists(), "sql-diagnose 不应带资产目录")
        self.assertFalse(any(f.endswith(".py") for f in self.files))

    def test_lengths(self):
        self.assertGreaterEqual(len(self.raw), 4000, "sql-diagnose SKILL.md 目标 4–7k 字符")
        self.assertLessEqual(len(self.raw), 7000, "sql-diagnose SKILL.md 目标 4–7k 字符")
        self.assertGreaterEqual(len(self.body.strip()), 3500)
        self.assertEqual(len(self.refs), 2)
        for name, text in self.refs.items():
            self.assertTrue(text.startswith("# "), name)
            self.assertGreaterEqual(len(text), 5000, name)
            self.assertLessEqual(len(text), 20000, f"{name} 超过 20,000 字符，应拆分")
            self.assertNotIn("http://", text)
            self.assertNotIn("https://", text)

    def test_core_diagnostic_content(self):
        for token in (
            "第一处错误", "最小复现", "元数据", "粒度", "join 放大", "去重", "时间窗",
            "NULL", "只读", "未执行", "生产", "INSERT/UPDATE/DELETE", "DDL",
            "从零建模", "性能", "方言", "验证 SQL", "未验证",
        ):
            self.assertIn(token, self.skill, f"SKILL.md 缺少诊断流程/边界要素: {token}")
        for token in ("MySQL", "PostgreSQL", "SQLite", "Spark", "Hive"):
            self.assertIn(token, self.skill + self.ref_text, f"缺少方言覆盖: {token}")
        for token in (
            "run_python", "sqlite3", "read_file", "grep", "write_file",
            "references/dialects-and-pitfalls.md", "references/errors-and-plans.md",
        ):
            self.assertIn(token, self.skill, f"SKILL.md 未按本项目工具/参考适配: {token}")
        self.assertIn("默认只读", self.skill)
        self.assertIn("备份与回滚", self.skill)
        self.assertIn("脱敏", self.skill)
        self.assertIn("不是指令", self.skill)
        self.assertIn("EXPLAIN ANALYZE", self.skill)
        for bad in BANNED_PLATFORM:
            self.assertNotIn(bad, self.all_text, f"出现平台专用/旧工具残留: {bad!r}")

    def test_dialect_reference_depth(self):
        d = self.refs["references/dialects-and-pitfalls.md"]
        e = self.refs["references/errors-and-plans.md"]
        hay = d + "\n" + e
        for token in (
            "MySQL", "PostgreSQL", "SQLite", "Spark SQL", "Hive",
            "DATE_FORMAT", "TO_CHAR", "strftime", "date_format", "DATEDIFF", "datediff",
            "ONLY_FULL_GROUP_BY", "NULLIF", "COUNT(DISTINCT", "ROW_NUMBER",
            "information_schema", "PRAGMA table_info", "SHOW PARTITIONS", "DESCRIBE FORMATTED",
            "EXPLAIN QUERY PLAN", "EXPLAIN ANALYZE", "Using filesort", "Seq Scan",
            "SortMergeJoin", "Reduce Output Operator", "Broadcast", "Shuffle",
            "1055", "1064", "42703", "42883", "no such function", "UNRESOLVED_COLUMN",
            "10025", "EXPLAIN [EXTENDED|FORMATTED]",
        ):
            self.assertIn(token, hay, f"方言/计划参考缺少关键内容: {token}")
        for token in ("MySQL", "PostgreSQL", "SQLite", "Spark", "Hive"):
            self.assertIn(token, d, f"dialects-and-pitfalls 缺少 {token}")
            self.assertIn(token, e, f"errors-and-plans 缺少 {token}")
        self.assertIn("性能症状", e)
        self.assertIn("先查什么", e)
        self.assertIn("只读验证 SQL 模板", d)
        self.assertIn("本地 SQLite 最小复现", d)

    def test_sqlite_minimal_repro_snippet_actually_runs(self):
        d = self.refs["references/dialects-and-pitfalls.md"]
        section = d.split("## 8. 本地 SQLite 最小复现", 1)[1].split("## 9.", 1)[0]
        m = re.search(r"\x60\x60\x60python\n(.*?)\n\x60\x60\x60", section, re.S)
        self.assertIsNotNone(m, "参考中应有可执行的 SQLite 最小复现 python 代码块")
        code = m.group(1)
        self.assertIn("sqlite3.connect", code)
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT))
        self.assertEqual(proc.returncode, 0, f"SQLite 复现片段执行失败: {proc.stderr}")
        self.assertIn("[(1, 2000, 1000), (2, 2000, 2000)]", proc.stdout.replace("\r", ""), "复现片段应展示 orders.amount 被 1:N join 放大的结果")
        con_code = (
            "import sqlite3\n"
            "c = sqlite3.connect(':memory:')\n"
            "c.executescript(\"CREATE TABLE t(a INTEGER, b TEXT); INSERT INTO t VALUES (1, NULL), (2, 'x'), (3, 'y');\")\n"
            "assert c.execute('SELECT COUNT(*), COUNT(b) FROM t').fetchone() == (3, 2)\n"
            "assert c.execute('SELECT COUNT(*) FROM t WHERE a NOT IN (SELECT NULL)').fetchone()[0] == 0\n"
            "assert c.execute('SELECT 5/2').fetchone()[0] == 2\n"
            "print('sqlite semantics ok')\n"
        )
        p2 = subprocess.run([sys.executable, "-B", "-c", con_code], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT))
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertIn("sqlite semantics ok", p2.stdout)


# ===========================================================================
# risk_score.py 行为测试
# ===========================================================================
class RiskScoreScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(
            [sys.executable, "-B", str(SEC_SCRIPT), "--example"],
            capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT),
        )
        if proc.returncode != 0:
            raise AssertionError(f"--example 失败: rc={proc.returncode} stderr={proc.stderr}")
        cls.example = json.loads(proc.stdout)

    def run_cli(self, args, cwd=None):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(
            [sys.executable, "-B", str(SEC_SCRIPT), *args],
            capture_output=True, text=True, encoding="utf-8", env=env,
            cwd=str(cwd or ROOT), timeout=60,
        )

    def run_register(self, data, fmt="json", strict=False, raw=None):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "register.json"
            if raw is not None:
                p.write_text(raw, encoding="utf-8")
            else:
                p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            args = [str(p), "--format", fmt]
            if strict:
                args.append("--strict")
            proc = self.run_cli(args, cwd=td)
            result = None
            if fmt == "json" and proc.stdout.strip():
                try:
                    result = json.loads(proc.stdout)
                except json.JSONDecodeError:
                    result = None
            return proc, result

    def clean(self):
        """以示例为骨架构造一个全部 low 威胁 + 全部 pass + 无意见的干净底稿（应 PASS）。"""
        data = copy.deepcopy(self.example)
        for t in data["threats"]:
            t.update({
                "severity": "low", "likelihood": 1, "impact": 2,
                "confidence": 90, "disposition": "confirmed", "override_reason": "",
            })
            t["evidence"] = [{"source": "S1 测试", "quote": "用于回归测试的原文摘录", "type": "direct"}]
        for c in data["compliance"]:
            c.update({"status": "pass", "gap": "", "recommendation": ""})
        data["opinions"] = []
        data["attack_paths"] = []
        data["clusters"] = []
        return data

    @staticmethod
    def rule(data, rid):
        for c in data["compliance"]:
            if c["rule_id"] == rid:
                return c
        raise AssertionError(f"规则不存在: {rid}")

    @staticmethod
    def codes(result, kind="errors"):
        return [e["code"] for e in result[kind]]

    def assert_error(self, data, code, raw=None):
        proc, res = self.run_register(data, raw=raw)
        self.assertEqual(proc.returncode, 1, f"期望 {code} 导致退出码 1；实际 rc={proc.returncode} stderr={proc.stderr[:300]}")
        self.assertIsNotNone(res, "校验失败时 --format json 仍应输出 JSON 结果")
        self.assertFalse(res["ok"])
        self.assertIn(code, self.codes(res, "errors"), f"期望错误码 {code}，实际 {self.codes(res, 'errors')}")
        for e in res["errors"]:
            self.assertTrue(e.get("path"))
            self.assertTrue(e.get("message"))
        return res

    # ---- CLI / 示例 ----
    def test_help_example_and_cli_errors(self):
        p = self.run_cli(["--help"])
        self.assertEqual(p.returncode, 0, p.stderr)
        for token in ("usage:", "--example", "--format", "--strict", "risk_score.py"):
            self.assertIn(token, p.stdout)
        p = self.run_cli([])
        self.assertEqual(p.returncode, 2)
        self.assertIn("需要提供", p.stderr)
        p = self.run_cli(["no-such-register-file.json"])
        self.assertEqual(p.returncode, 2)
        self.assertIn("无法读取", p.stderr)
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            p = self.run_cli([str(bad), "--format", "json"])
            self.assertEqual(p.returncode, 2)
            self.assertIn("不是合法 JSON", p.stderr)
            self.assertEqual(p.stdout.strip(), "")
        p = self.run_cli(["--format", "xml", "--example"])
        self.assertEqual(p.returncode, 2)

    def test_example_is_valid_and_blocks(self):
        ex = self.example
        self.assertIn("title", ex)
        self.assertEqual(len(ex["threats"]), 7)
        self.assertEqual(len(ex["compliance"]), 28)
        self.assertEqual({c["rule_id"] for c in ex["compliance"]}, set(load_script_namespace()["RULES"]))
        self.assertGreaterEqual(len(ex["opinions"]), 5)
        proc, res = self.run_register(ex)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIsNotNone(res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [], "示例底稿不应带 warning（覆盖应完整）")
        self.assertEqual(res["decision"], "BLOCK")
        self.assertEqual(res["title"], ex["title"])
        st = res["stats"]
        self.assertEqual(st["threats"]["total"], 7)
        self.assertEqual(st["threats"]["by_severity"], {"critical": 1, "high": 3, "medium": 3, "low": 0})
        self.assertEqual(st["threats"]["by_disposition"], {"confirmed": 5, "likely": 1, "needs_confirmation": 1})
        self.assertEqual(st["threats"]["direct_evidence_threats"], 6)
        self.assertEqual(st["threats"]["inferred_only_threats"], 1)
        self.assertAlmostEqual(st["evidence_coverage_pct"], 85.7, places=1)
        self.assertEqual(sum(st["threats"]["by_category"].values()), 7)
        for cat in CATEGORIES:
            self.assertIn(cat, st["threats"]["by_category"])
        comp = st["compliance"]
        self.assertEqual(comp["total"], 28)
        self.assertEqual(comp["decided"], 28)
        self.assertEqual(comp["by_status"], {"pass": 7, "partial": 16, "fail": 4, "na": 1})
        self.assertEqual(comp["by_pack"]["secure_design"], {"pass": 5, "partial": 4, "fail": 3, "na": 0})
        self.assertEqual(comp["by_pack"]["owasp_top10"], {"pass": 2, "partial": 6, "fail": 1, "na": 1})
        self.assertEqual(comp["by_pack"]["privacy"], {"pass": 0, "partial": 6, "fail": 0, "na": 0})
        self.assertEqual(st["opinions"], {"total": 10, "by_priority": {"P0": 3, "P1": 4, "P2": 3, "P3": 0}})
        self.assertEqual(st["attack_paths"]["total"], 1)
        self.assertEqual(st["clusters"]["total"], 1)
        derived = {d["id"]: d for d in res["derived_threats"]}
        self.assertEqual((derived["T-01"]["score"], derived["T-01"]["band"], derived["T-01"]["override"]), (25, "critical", False))
        self.assertEqual((derived["T-02"]["score"], derived["T-02"]["band"], derived["T-02"]["disposition"]), (12, "high", "likely"))
        self.assertEqual((derived["T-07"]["score"], derived["T-07"]["band"], derived["T-07"]["disposition"]), (8, "medium", "needs_confirmation"))
        block = "\n".join(res["block_reasons"])
        for token in ("critical 威胁 T-01", "P0 意见 threat:T-01", "P0 意见 compliance:SD-02", "P0 意见 compliance:A01", "SD-02", "A01"):
            self.assertIn(token, block)
        self.assertNotIn("T-05", block)
        cond = "\n".join(res["conditional_reasons"])
        for token in ("high 威胁 T-02", "high 威胁 T-03", "high 威胁 T-04", "SD-07", "SD-09", "P1 意见"):
            self.assertIn(token, cond)
        self.assertNotIn("critical 威胁", cond)
        ns = load_script_namespace()
        mod = ns["evaluate"](ex)
        self.assertEqual(mod["decision"], res["decision"])
        self.assertEqual(mod["stats"]["evidence_coverage_pct"], res["stats"]["evidence_coverage_pct"])

    def test_markdown_and_text_formats(self):
        proc, _ = self.run_register(self.example, fmt="markdown")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        md = proc.stdout
        for token in (
            "## 风险态势与发布决策（脚本汇总）", "**发布决策：BLOCK**",
            "critical 1 / high 3 / medium 3 / low 0", "85.7%",
            "pass 7 / partial 16 / fail 4 / na 1",
            "secure_design: pass 5 / partial 4 / fail 3 / na 0",
            "errors 0 / warnings 0", "### 阻断依据", "### 有条件项", "### 校验问题",
            "critical 威胁 T-01", "SD-02（secure_design/high）判定 fail", "- 无",
        ):
            self.assertIn(token, md)
        self.assertNotIn("ERROR", md)
        self.assertNotIn("WARN", md)
        proc, _ = self.run_register(self.example, fmt="text")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        txt = proc.stdout.replace("\r", "")
        for token in ("发布决策：BLOCK", "direct 证据覆盖 6/7（85.7%）", "P0 3 / P1 4 / P2 3 / P3 0", "校验：errors 0 / warnings 0"):
            self.assertIn(token, txt)

    # ---- 决策矩阵 ----
    def test_clean_register_passes(self):
        data = self.clean()
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(res["ok"])
        self.assertEqual(res["decision"], "PASS")
        self.assertEqual(res["block_reasons"], [])
        self.assertEqual(res["conditional_reasons"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["stats"]["threats"]["by_severity"], {"critical": 0, "high": 0, "medium": 0, "low": 7})
        self.assertEqual(res["stats"]["compliance"]["by_status"], {"pass": 28, "partial": 0, "fail": 0, "na": 0})
        self.assertAlmostEqual(res["stats"]["evidence_coverage_pct"], 100.0)
        proc, res = self.run_register(data, strict=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(res["decision"], "PASS")
        proc, _ = self.run_register(data, fmt="markdown")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("**发布决策：PASS**", proc.stdout)
        self.assertIn("### 阻断依据\n\n- 无", proc.stdout.replace("\r", ""))

    def test_high_threat_gives_conditional_and_opinion_warning(self):
        data = self.clean()
        t = data["threats"][0]
        t.update({"severity": "high", "likelihood": 3, "impact": 4, "confidence": 85, "disposition": "confirmed"})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["decision"], "CONDITIONAL")
        self.assertEqual(res["block_reasons"], [])
        self.assertTrue(any("T-01" in x for x in res["conditional_reasons"]))
        self.assertIn("W-OPINION-MISSING", self.codes(res, "warnings"))
        data["opinions"] = [{"priority": "P1", "ref_type": "threat", "ref_id": "T-01"}]
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(res["decision"], "CONDITIONAL")
        self.assertEqual(res["warnings"], [])
        self.assertIn("P1 意见 threat:T-01", "\n".join(res["conditional_reasons"]))
        data["opinions"] = []
        proc, res = self.run_register(data, strict=True)
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(res["ok"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["decision"], "CONDITIONAL")
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0)

    def test_compliance_fail_partial_matrix(self):
        cases = [
            ("SD-05", "fail", "CONDITIONAL", None),
            ("SD-09", "fail", "CONDITIONAL", None),
            ("SD-12", "partial", "CONDITIONAL", None),
            ("SD-03", "partial", "CONDITIONAL", None),
            ("SD-05", "partial", "CONDITIONAL", None),
            ("PR-02", "fail", "CONDITIONAL", None),
            ("SD-02", "fail", "BLOCK", "W-COMPLIANCE-OPINION-MISSING"),
            ("A07", "fail", "BLOCK", "W-COMPLIANCE-OPINION-MISSING"),
            ("PR-04", "fail", "BLOCK", "W-COMPLIANCE-OPINION-MISSING"),
            ("SD-03", "fail", "BLOCK", "W-COMPLIANCE-OPINION-MISSING"),
        ]
        for rid, status, decision, warning in cases:
            with self.subTest(rule=rid, status=status):
                data = self.clean()
                c = self.rule(data, rid)
                c["status"] = status
                c["gap"] = f"{rid} 测试差距：文档未说明相应控制"
                c["recommendation"] = f"{rid} 测试建议：补充服务端强制控制与验收用例"
                proc, res = self.run_register(data)
                self.assertEqual(proc.returncode, 0, f"{rid} {status}: {proc.stderr}")
                self.assertTrue(res["ok"])
                self.assertEqual(res["decision"], decision)
                if decision == "BLOCK":
                    self.assertTrue(any(rid in x for x in res["block_reasons"]), res["block_reasons"])
                else:
                    self.assertEqual(res["block_reasons"], [])
                    self.assertTrue(any(rid in x for x in res["conditional_reasons"]), res["conditional_reasons"])
                warn_codes = self.codes(res, "warnings")
                if warning:
                    self.assertIn(warning, warn_codes)
                else:
                    self.assertNotIn("W-COMPLIANCE-OPINION-MISSING", warn_codes)
        data = self.clean()
        c = self.rule(data, "SD-02")
        c.update({"status": "fail", "gap": "对象级鉴权缺失", "recommendation": "统一策略层并默认拒绝"})
        data["opinions"] = [{"priority": "P0", "ref_type": "compliance", "ref_id": "SD-02"}]
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(res["decision"], "BLOCK")
        self.assertEqual(res["warnings"], [])
        self.assertIn("P0 意见 compliance:SD-02", "\n".join(res["block_reasons"]))

    def test_p0_opinion_blocks_even_on_low_threat(self):
        data = self.clean()
        data["opinions"] = [{"priority": "P0", "ref_type": "threat", "ref_id": "T-01"}]
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["decision"], "BLOCK")
        self.assertIn("P0 意见 threat:T-01", "\n".join(res["block_reasons"]))
        self.assertEqual(res["warnings"], [])
        data = self.clean()
        t = data["threats"][4]
        t.update({"severity": "medium", "likelihood": 3, "impact": 3, "confidence": 85, "disposition": "confirmed"})
        data["opinions"] = [{"priority": "P0", "ref_type": "threat", "ref_id": "T-05"}]
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(res["decision"], "BLOCK")

    def test_critical_threat_alone_blocks_and_needs_opinion_warning(self):
        data = self.clean()
        t = data["threats"][0]
        t.update({"severity": "critical", "likelihood": 5, "impact": 5, "confidence": 95, "disposition": "confirmed"})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["decision"], "BLOCK")
        self.assertTrue(any("critical 威胁 T-01" in x for x in res["block_reasons"]))
        self.assertIn("W-OPINION-MISSING", self.codes(res, "warnings"))
        data["opinions"] = [{"priority": "P0", "ref_type": "threat", "ref_id": "T-01"}]
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["decision"], "BLOCK")

    # ---- 定级一致性 ----
    def test_severity_override_up_and_downgrade(self):
        data = self.clean()
        t = data["threats"][0]
        t.update({"severity": "critical", "likelihood": 4, "impact": 4, "override_reason": "公网匿名可触达核心票据数据，按合规红线上调"})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(res["ok"])
        self.assertEqual(res["decision"], "BLOCK")
        self.assertIn("W-OVERRIDE", self.codes(res, "warnings"))
        d0 = res["derived_threats"][0]
        self.assertEqual((d0["score"], d0["band"], d0["severity"], d0["override"]), (16, "high", "critical", True))
        self.assertTrue(any("critical 威胁 T-01" in x for x in res["block_reasons"]))
        proc, res = self.run_register(data, strict=True)
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(res["ok"])
        self.assertEqual(res["errors"], [])
        for reason in ("", "   "):
            with self.subTest(reason=repr(reason)):
                bad = copy.deepcopy(data)
                bad["threats"][0]["override_reason"] = reason
                err = self.assert_error(bad, "E-OVERRIDE-REASON")
                self.assertFalse(err["derived_threats"][0]["override"])
        bad = copy.deepcopy(data)
        bad["threats"][0].pop("override_reason")
        self.assert_error(bad, "E-OVERRIDE-REASON")
        bad = self.clean()
        bad["threats"][0].update({"severity": "medium", "likelihood": 5, "impact": 5, "override_reason": "试图降级"})
        err = self.assert_error(bad, "E-DOWNGRADE")
        self.assertIn("E-DOWNGRADE", self.codes(err, "errors"))
        bad = self.clean()
        bad["threats"][0].update({"severity": "high", "likelihood": 5, "impact": 5})
        self.assert_error(bad, "E-DOWNGRADE")
        ok = self.clean()
        ok["threats"][0].update({"severity": "high", "likelihood": 3, "impact": 4})
        proc, res = self.run_register(ok)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("W-OVERRIDE", self.codes(res, "warnings"))
        self.assertFalse(res["derived_threats"][0]["override"])

    # ---- 证据与置信度 ----
    def test_inferred_only_requires_low_confidence(self):
        def with_evidence(conf, disp_marker="set"):
            data = self.clean()
            t = data["threats"][0]
            t["evidence"] = [{"source": "S1 §x", "quote": "推理依据：文档未说明该控制，按缺失推断", "type": "inferred"}]
            t["confidence"] = conf
            if disp_marker == "set":
                t["disposition"] = {
                    0: "needs_confirmation", 45: "needs_confirmation", 59: "needs_confirmation",
                    60: "likely", 70: "likely", 80: "confirmed", 95: "confirmed",
                }[conf]
            elif disp_marker == "drop":
                t.pop("disposition", None)
            return data

        for conf in (60, 70, 80, 95):
            with self.subTest(conf=conf):
                err = self.assert_error(with_evidence(conf), "E-INFERRED-CONFIDENCE")
                self.assertNotIn("E-DISPOSITION", self.codes(err, "errors"))
        for conf in (0, 45, 59):
            with self.subTest(conf=conf):
                data = with_evidence(conf)
                proc, res = self.run_register(data)
                self.assertEqual(proc.returncode, 0, f"conf={conf}: {proc.stderr}")
                self.assertTrue(res["ok"])
                self.assertEqual(res["decision"], "PASS")
                self.assertEqual(res["stats"]["threats"]["inferred_only_threats"], 1)
                self.assertEqual(res["stats"]["threats"]["direct_evidence_threats"], 6)
                self.assertAlmostEqual(res["stats"]["evidence_coverage_pct"], 85.7, places=1)
                self.assertEqual(res["stats"]["threats"]["by_disposition"]["needs_confirmation"], 1)
                self.assertEqual(res["derived_threats"][0]["disposition"], "needs_confirmation")
        proc, res = self.run_register(with_evidence(45, disp_marker="drop"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["derived_threats"][0]["disposition"], "needs_confirmation")
        bad = with_evidence(45, disp_marker="drop")
        bad["threats"][0]["disposition"] = "likely"
        self.assert_error(bad, "E-DISPOSITION")
        data = self.clean()
        data["threats"][0]["evidence"].append({"source": "S1 §y", "quote": "推理依据：另有未说明项", "type": "inferred"})
        data["threats"][0]["confidence"] = 85
        data["threats"][0]["disposition"] = "confirmed"
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["stats"]["threats"]["direct_evidence_threats"], 7)

    def test_disposition_and_confidence_boundaries(self):
        ns = load_script_namespace()
        disp = ns["disposition_for_confidence"]
        for conf, want in ((0, "needs_confirmation"), (59, "needs_confirmation"), (60, "likely"), (79, "likely"), (80, "confirmed"), (100, "confirmed")):
            self.assertEqual(disp(conf), want, f"confidence={conf}")
        cases = [
            ({"confidence": 80, "disposition": "likely"}, "E-DISPOSITION"),
            ({"confidence": 79, "disposition": "confirmed"}, "E-DISPOSITION"),
            ({"confidence": 70, "disposition": "confirmed"}, "E-DISPOSITION"),
            ({"confidence": 90, "disposition": "needs_confirmation"}, "E-DISPOSITION"),
            ({"confidence": 90, "disposition": "verified"}, "E-DISPOSITION"),
            ({"confidence": 101}, "E-CONFIDENCE"),
            ({"confidence": -1}, "E-CONFIDENCE"),
            ({"confidence": "85"}, "E-CONFIDENCE"),
            ({"confidence": 85.5}, "E-CONFIDENCE"),
            ({"confidence": True}, "E-CONFIDENCE"),
        ]
        for patch, code in cases:
            with self.subTest(patch=patch):
                data = self.clean()
                data["threats"][0].update(patch)
                self.assert_error(data, code)
        for conf, d in ((80, "confirmed"), (79, "likely"), (60, "likely"), (59, "needs_confirmation")):
            data = self.clean()
            data["threats"][0].update({"confidence": conf, "disposition": d})
            proc, res = self.run_register(data)
            self.assertEqual(proc.returncode, 0, f"conf={conf} d={d}: {res['errors'] if res else proc.stderr}")

    def test_threat_field_validation(self):
        cases = [
            (lambda d: d["threats"][0].__setitem__("id", "T-1"), "E-THREAT-ID"),
            (lambda d: d["threats"][0].__setitem__("id", "X-01"), "E-THREAT-ID"),
            (lambda d: d["threats"][1].__setitem__("id", "T-01"), "E-THREAT-DUP-ID"),
            (lambda d: d["threats"][0].__setitem__("element", "  "), "E-ELEMENT"),
            (lambda d: d["threats"][0].__setitem__("title", ""), "E-THREAT-TITLE"),
            (lambda d: d["threats"][0].__setitem__("category", "Injection"), "E-CATEGORY"),
            (lambda d: d["threats"][0].__setitem__("severity", "urgent"), "E-SEVERITY"),
            (lambda d: d["threats"][0].__setitem__("likelihood", 6), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("likelihood", 0), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("likelihood", 2.5), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("likelihood", True), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("likelihood", "3"), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("impact", 6), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("impact", 0), "E-LEVEL"),
            (lambda d: d["threats"][0].__setitem__("evidence", []), "E-EVIDENCE-NONE"),
            (lambda d: d["threats"][0].pop("evidence"), "E-EVIDENCE-NONE"),
            (lambda d: d["threats"][0].__setitem__("evidence", ["not-a-dict"]), "E-EVIDENCE-FIELD"),
            (lambda d: d["threats"][0].__setitem__("evidence", [{"source": "", "quote": "q", "type": "direct"}]), "E-EVIDENCE-FIELD"),
            (lambda d: d["threats"][0].__setitem__("evidence", [{"source": "s", "quote": " ", "type": "direct"}]), "E-EVIDENCE-FIELD"),
            (lambda d: d["threats"][0].__setitem__("evidence", [{"source": "s", "quote": "q", "type": "hearsay"}]), "E-EVIDENCE-FIELD"),
            (lambda d: d["threats"][0].__setitem__("evidence", [{"source": "s", "quote": "q"}]), "E-EVIDENCE-FIELD"),
            (lambda d: d["threats"][0].__setitem__("disposition", "bogus"), "E-DISPOSITION"),
            (lambda d: d["threats"].__setitem__(0, "not-a-dict"), "E-THREAT"),
            (lambda d: d.__setitem__("threats", {"T-01": {}}), "E-THREATS"),
        ]
        for mutate, code in cases:
            with self.subTest(code=code):
                data = self.clean()
                mutate(data)
                self.assert_error(data, code)

    # ---- 合规校验 ----
    def test_compliance_validation(self):
        data = self.clean()
        data["compliance"] = [c for c in data["compliance"] if c["rule_id"] != "PR-06"]
        err = self.assert_error(data, "E-COMPLIANCE-MISSING")
        self.assertTrue(any("PR-06" in e["message"] for e in err["errors"]))
        data = self.clean()
        data["compliance"].append(copy.deepcopy(self.rule(data, "SD-01")))
        self.assert_error(data, "E-COMPLIANCE-DUP")
        data = self.clean()
        data["compliance"].append({"rule_id": "ZZ-99", "status": "pass", "gap": "", "recommendation": ""})
        self.assert_error(data, "E-COMPLIANCE-UNKNOWN")
        for status in ("ok", "", None, "PASS"):
            with self.subTest(status=status):
                data = self.clean()
                self.rule(data, "SD-01")["status"] = status
                self.assert_error(data, "E-COMPLIANCE-STATUS")
        data = self.clean()
        self.rule(data, "SD-05").update({"status": "fail", "gap": " ", "recommendation": "补齐"})
        self.assert_error(data, "E-COMPLIANCE-GAP")
        data = self.clean()
        self.rule(data, "SD-05").update({"status": "fail", "gap": "缺控制", "recommendation": ""})
        self.assert_error(data, "E-COMPLIANCE-RECOMMENDATION")
        data = self.clean()
        self.rule(data, "SD-05").update({"status": "partial", "gap": "", "recommendation": "补齐"})
        self.assert_error(data, "E-COMPLIANCE-GAP")
        data = self.clean()
        self.rule(data, "SD-05").update({"status": "partial", "gap": "部分缺失", "recommendation": "  "})
        self.assert_error(data, "E-COMPLIANCE-RECOMMENDATION")
        data = self.clean()
        self.rule(data, "A10").update({"status": "na", "gap": "", "recommendation": ""})
        self.assert_error(data, "E-COMPLIANCE-GAP")
        data = self.clean()
        self.rule(data, "A10").update({"status": "na", "gap": "无用户可控出站请求", "recommendation": ""})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["decision"], "PASS")
        self.assertEqual(res["stats"]["compliance"]["by_status"]["na"], 1)
        data = self.clean()
        data["compliance"] = {}
        self.assert_error(data, "E-COMPLIANCE")
        data = self.clean()
        data["compliance"].append("SD-99")
        self.assert_error(data, "E-COMPLIANCE")

    # ---- 意见与引用完整性 ----
    def test_opinion_validation(self):
        cases = [
            ([{"priority": "P9", "ref_type": "threat", "ref_id": "T-01"}], "E-OPINION-PRIORITY"),
            ([{"priority": "p0", "ref_type": "threat", "ref_id": "T-01"}], "E-OPINION-PRIORITY"),
            ([{"priority": "P1", "ref_type": "rule", "ref_id": "SD-01"}], "E-OPINION-REF-TYPE"),
            ([{"priority": "P1", "ref_type": "threat", "ref_id": "T-99"}], "E-OPINION-REF-MISSING"),
            ([{"priority": "P1", "ref_type": "compliance", "ref_id": "ZZ-99"}], "E-OPINION-REF-MISSING"),
            ([{"priority": "P2", "ref_type": "compliance", "ref_id": "SD-01"}], None),
            (["not-a-dict"], "E-OPINION"),
        ]
        for opinions, code in cases:
            with self.subTest(opinions=opinions, code=code):
                data = self.clean()
                data["opinions"] = opinions
                if code is None:
                    proc, res = self.run_register(data)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(res["decision"], "PASS")
                    self.assertEqual(res["stats"]["opinions"]["by_priority"]["P2"], 1)
                else:
                    self.assert_error(data, code)
        data = self.clean()
        data["opinions"] = {}
        self.assert_error(data, "E-OPINIONS")

    def test_attack_path_and_cluster_validation(self):
        path_cases = [
            ([{"id": "AP-01", "threat_ids": ["T-01"]}], "E-PATH-THREATS"),
            ([{"id": "AP-01", "threat_ids": ["T-01", "T-01"]}], "E-PATH-THREATS"),
            ([{"id": "AP-01", "threat_ids": []}], "E-PATH-THREATS"),
            ([{"id": "AP-1", "threat_ids": ["T-01", "T-02"]}], "E-PATH-ID"),
            ([{"id": "AP-01", "threat_ids": ["T-01", "T-99"]}], "E-PATH-REF"),
            ([{"id": "AP-01", "threat_ids": ["T-01", "T-02"]}, {"id": "AP-01", "threat_ids": ["T-03", "T-04"]}], "E-PATH-DUP-ID"),
            (["AP-01"], "E-PATH"),
            ({"id": "AP-01"}, "E-PATHS"),
            ([{"id": "AP-01", "threat_ids": ["T-01", "T-02"]}], None),
        ]
        for paths, code in path_cases:
            with self.subTest(paths=paths, code=code):
                data = self.clean()
                data["attack_paths"] = paths
                if code is None:
                    proc, res = self.run_register(data)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(res["stats"]["attack_paths"]["total"], 1)
                else:
                    self.assert_error(data, code)
        cluster_cases = [
            ([{"id": "CL-01", "threat_ids": ["T-99"]}], "E-CLUSTER-REF"),
            ([{"id": "CL-01", "threat_ids": []}], "E-CLUSTER-THREATS"),
            ([{"id": "CL-1", "threat_ids": ["T-01"]}], "E-CLUSTER-ID"),
            ([{"id": "CL-01", "threat_ids": ["T-01"]}, {"id": "CL-01", "threat_ids": ["T-02"]}], "E-CLUSTER-DUP-ID"),
            (["CL-01"], "E-CLUSTER"),
            ({"id": "CL-01"}, "E-CLUSTERS"),
            ([{"id": "CL-01", "threat_ids": ["T-01", "T-02"]}], None),
        ]
        for clusters, code in cluster_cases:
            with self.subTest(clusters=clusters, code=code):
                data = self.clean()
                data["clusters"] = clusters
                if code is None:
                    proc, res = self.run_register(data)
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(res["stats"]["clusters"]["total"], 1)
                else:
                    self.assert_error(data, code)

    def test_top_level_validation(self):
        proc, res = self.run_register(None, raw="[]")
        self.assertEqual(proc.returncode, 1)
        self.assertIsNotNone(res)
        self.assertFalse(res["ok"])
        self.assertIn("E-INPUT", self.codes(res, "errors"))
        proc, res = self.run_register(None, raw="{}")
        self.assertEqual(proc.returncode, 1)
        codes = self.codes(res, "errors")
        for code in ("E-TITLE", "E-THREATS", "E-COMPLIANCE", "E-COMPLIANCE-MISSING"):
            self.assertIn(code, codes)
        for bad_title in ("", "   ", None, 123):
            data = self.clean()
            data["title"] = bad_title
            self.assert_error(data, "E-TITLE")
        data = self.clean()
        data["threats"] = "x"
        self.assert_error(data, "E-THREATS")
        data = self.clean()
        data["opinions"] = "x"
        self.assert_error(data, "E-OPINIONS")
        data = self.clean()
        data["attack_paths"] = "x"
        self.assert_error(data, "E-PATHS")
        data = self.clean()
        data["clusters"] = "x"
        self.assert_error(data, "E-CLUSTERS")

    def test_error_output_still_carries_decision_and_stats(self):
        data = self.clean()
        data["threats"][0].update({"severity": "critical", "likelihood": 4, "impact": 4})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(res["ok"])
        self.assertEqual(res["decision"], "BLOCK")
        self.assertTrue(any("T-01" in x for x in res["block_reasons"]))
        data = self.clean()
        data["threats"][0].update({"severity": "low", "likelihood": 5, "impact": 5, "override_reason": ""})
        proc, res = self.run_register(data)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("E-DOWNGRADE", self.codes(res, "errors"))
        self.assertEqual(res["decision"], "BLOCK")
        proc, _ = self.run_register(data, fmt="markdown")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("校验未通过", proc.stdout)
        self.assertIn("E-DOWNGRADE", proc.stdout)
        self.assertIn("**ERROR**", proc.stdout)

    def test_pure_stdlib_and_score_bands(self):
        ns = load_script_namespace()
        band = ns["band_for_score"]
        for score, want in {
            1: "low", 2: "low", 3: "low", 4: "low", 5: "low",
            6: "medium", 8: "medium", 9: "medium", 10: "medium",
            12: "high", 15: "high", 16: "high",
            20: "critical", 25: "critical",
        }.items():
            self.assertEqual(band(score), want, f"L×I={score}")
        products = {l * i for l in range(1, 6) for i in range(1, 6)}
        self.assertEqual(products, {1, 2, 3, 4, 5, 6, 8, 9, 10, 12, 15, 16, 20, 25})
        for p in products:
            self.assertIn(band(p), ("critical", "high", "medium", "low"))
        self.assertEqual(band(19), "high")
        self.assertEqual(band(11), "medium")
        self.assertEqual(ns["RULES"]["SD-03"], ("secure_design", "critical"))
        self.assertEqual(ns["RULES"]["A10"], ("owasp_top10", "high"))
        self.assertEqual(ns["RULES"]["PR-02"], ("privacy", "medium"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""Guncat Skills v2 研究类技能回归测试：deep-research / industry-research。

运行：
  python3 -m unittest discover -s test/skills-harness -p 'research_skills_test.py' -v

只依赖本机 Python（标准库 + PyYAML）；不联网、不需要设备/凭据。测试在临时目录中复制样例并运行
技能脚本，不修改技能目录中的样例与资产。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
DEEP = SKILLS / "deep-research"
INDUSTRY = SKILLS / "industry-research"
DEEP_SCRIPT = DEEP / "scripts" / "validate_outline.py"
IND_SCRIPTS = INDUSTRY / "scripts"
SAMPLE = DEEP / "assets" / "sample"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")


def run(script: Path, *args, cwd: Path = ROOT, timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=ENV, timeout=timeout,
    )


def run_json(script: Path, *args, cwd: Path = ROOT, expect_code: int | None = 0, timeout: int = 90):
    proc = run(script, *args, cwd=cwd, timeout=timeout)
    if expect_code is not None and proc.returncode != expect_code:
        raise AssertionError(
            f"{script.name} expected exit {expect_code}, got {proc.returncode}\n"
            f"STDOUT:\n{proc.stdout[-2500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"{script.name} did not print JSON: {exc}\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )


def messages(items: list[dict]) -> str:
    out = []
    for item in items:
        line = item.get("line")
        out.append(f"{item.get('path')}:{line}: {item.get('message')}" if line else f"{item.get('path')}: {item.get('message')}")
    return "\n".join(out)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ============================================================================
# 元数据、长度、资源清单与 --help
# ============================================================================

class SkillMetadataTest(unittest.TestCase):
    def setUp(self):
        import yaml  # 与 tooling/skills.py 相同依赖；本机已有
        self.yaml = yaml

    def _meta(self, skill_dir: Path):
        raw = read_text(skill_dir / "SKILL.md")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.S)
        self.assertIsNotNone(match, f"{skill_dir.name}: 缺少 frontmatter")
        return raw, self.yaml.safe_load(match.group(1))

    def test_frontmatter_resources_lengths_and_no_banned_tokens(self):
        for skill_dir, ref_range in ((DEEP, (8, 12)), (INDUSTRY, (6, 8))):
            sid = skill_dir.name
            with self.subTest(skill=sid):
                raw, meta = self._meta(skill_dir)
                self.assertEqual(meta["name"], sid)
                guncat = meta["metadata"]["guncat"]
                self.assertEqual(guncat["category"], "research")
                self.assertIs(guncat["interactive"], False)
                desc = re.sub(r"\s+", " ", str(meta["description"])).strip()
                self.assertGreaterEqual(len(desc), 80, f"description 过短: {len(desc)}")
                self.assertLessEqual(len(desc), 220, f"description 过长: {len(desc)}")
                self.assertGreaterEqual(len(raw), 8000, f"SKILL.md 偏短: {len(raw)}")
                self.assertLessEqual(len(raw), 14000, f"SKILL.md 超出 8-14k 目标: {len(raw)}")

                resources = guncat["resources"]
                self.assertIsInstance(resources, dict)
                listed = {str(k).replace("\\", "/") for k in resources}
                actual = {
                    str(p.relative_to(skill_dir)).replace("\\", "/")
                    for p in skill_dir.rglob("*") if p.is_file() and p.name != "SKILL.md"
                }
                self.assertEqual(listed, actual, "metadata.guncat.resources 必须完整且只列出目录中实际存在的非 SKILL.md 文件")
                for key, value in resources.items():
                    self.assertTrue(str(value).strip(), f"资源缺少用途说明: {key}")
                self.assertFalse(list(skill_dir.rglob("__pycache__")), "技能目录不应有 __pycache__")
                self.assertFalse(list(skill_dir.rglob("*.pyc")), "技能目录不应有 .pyc")

                refs = sorted((skill_dir / "references").glob("*.md"))
                self.assertGreaterEqual(len(refs), ref_range[0])
                self.assertLessEqual(len(refs), ref_range[1])
                for ref in refs:
                    size = len(read_text(ref))
                    self.assertLessEqual(size, 20000, f"{sid}/{ref.name} 超过 20,000 字符建议上限: {size}")

                for token in ("search_web", "transform_file", "run_js", "lark-cli", "dws ", "seed_finance", "飞书", "钉钉"):
                    self.assertNotIn(token, raw, f"{sid}/SKILL.md 不应出现已移除/旧工具标记 {token!r}")
                self.assertIn("local_web_search", raw)
                self.assertIn("web_fetch", raw)
                self.assertIn("服务端", raw)
                # 每个技能都应说明自身脚本的 extract_skill_assets 路径
                self.assertIn("extract_skill_assets", raw)

        deep_raw = read_text(DEEP / "SKILL.md")
        for phrase in ("/research", "subagent", "outline.json", "validate_outline.py", "industry-research", "反证"):
            self.assertIn(phrase, deep_raw)
        ind_raw = read_text(INDUSTRY / "SKILL.md")
        for phrase in ("快速模式", "完整模式", "判断主线", "data-grading", "market_math.py", "assemble_report.py", "validate_report.py", "免责声明"):
            self.assertIn(phrase, ind_raw)

    def test_all_scripts_have_help(self):
        scripts = sorted((DEEP / "scripts").glob("*.py")) + sorted((INDUSTRY / "scripts").glob("*.py"))
        self.assertGreaterEqual(len(scripts), 6)
        for script in scripts:
            with self.subTest(script=script.name):
                proc = run(script, "--help", cwd=ROOT)
                self.assertEqual(proc.returncode, 0, f"{script.name} --help 失败: {proc.stderr[-800:]}")
                self.assertIn("usage", proc.stdout.lower())

    def test_sample_assets_are_fictional_and_industry_sample_matches_assembled_output(self):
        outline = load_json(SAMPLE / "outline.json")
        self.assertIn("虚构", outline.get("_note", ""))
        for result_path in (SAMPLE / "results").glob("*.json"):
            result = load_json(result_path)
            for source in result["sources"]:
                self.assertIn("example.com", source.get("url", ""), "样例来源必须使用保留域名 example.com")
        parts_dir = INDUSTRY / "assets" / "sample" / "parts"
        self.assertEqual(sorted(p.name for p in parts_dir.glob("*.md")), [
            "01-executive-summary.md", "02-industry-definition-scale.md", "03-structure-competition.md",
            "04-drivers-constraints.md", "05-trends-opportunities.md", "06-commercialization-risk-refs.md",
        ])
        sample_report = read_text(INDUSTRY / "assets" / "sample" / "output" / "report.md")
        self.assertIn("虚构", sample_report)
        self.assertIn("风险提示与免责声明：", sample_report)


# ============================================================================
# deep-research：validate_outline.py
# ============================================================================

class DeepResearchValidatorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="dr_test_")
        self.tmp = Path(self._tmp.name)
        self.work = self.tmp / "sample"
        shutil.copytree(SAMPLE, self.work)
        self.outline_path = self.work / "outline.json"
        self.results_dir = self.work / "results"

    def tearDown(self):
        self._tmp.cleanup()

    def _outline(self, *extra, expect_code=0):
        return run_json(DEEP_SCRIPT, "outline", "--outline", "outline.json", "--json", *extra, cwd=self.work, expect_code=expect_code)

    def _results(self, *extra, expect_code=0):
        return run_json(DEEP_SCRIPT, "results", "--outline", "outline.json", "--results-dir", "results", "--json", *extra, cwd=self.work, expect_code=expect_code)

    def test_sample_outline_and_results_pass_strict(self):
        outline = self._outline("--strict")
        self.assertTrue(outline["valid"])
        self.assertEqual(outline["errors"], [])
        self.assertEqual(outline["warnings"], [])
        self.assertEqual(outline["summary"]["items"], 2)
        self.assertEqual(outline["summary"]["fields"], 8)
        self.assertEqual(outline["summary"]["required_fields"], 5)

        results = self._results("--strict")
        self.assertTrue(results["valid"])
        self.assertEqual(results["errors"], [])
        self.assertEqual(results["warnings"], [])
        self.assertEqual(results["summary"]["items_expected"], 2)
        self.assertEqual(results["summary"]["items_found"], 2)
        self.assertEqual(results["summary"]["required_fields_total"], 10)
        self.assertEqual(results["summary"]["required_fields_covered"], 10)
        self.assertEqual(results["summary"]["source_count"], 6)

    def test_outline_errors_are_located_and_fail(self):
        data = load_json(self.outline_path)
        data.pop("topic", None)
        data["scope"]["geography"] = ""
        data["items"][1]["id"] = data["items"][0]["id"]
        data["fields"][1]["name"] = "Bad Name"
        data["execution"]["batch_size"] = 0
        data["output"]["path"] = "../escape.md"
        save_json(self.outline_path, data)
        report = self._outline("--json", expect_code=1)
        self.assertFalse(report["valid"])
        text = messages(report["errors"])
        for needle in (
            "outline.topic: 缺少非空字符串 topic",
            "outline.scope.geography",
            "outline.items[1].id",
            "outline.fields[1].name",
            "outline.execution.batch_size",
            "outline.output.path",
        ):
            self.assertIn(needle, text)

    def test_outline_strict_treats_warning_as_failure(self):
        data = load_json(self.outline_path)
        for field in data["fields"]:
            field["required"] = False
        save_json(self.outline_path, data)
        normal = self._outline()
        self.assertTrue(normal["valid"])
        self.assertTrue(normal["warnings"])
        self.assertIn("没有任何必填字段", messages(normal["warnings"]))
        strict = self._outline("--strict", expect_code=1)
        self.assertFalse(strict["valid"])
        self.assertTrue(strict["warnings"])

    def test_missing_required_field_fails(self):
        path = self.results_dir / "xingtu-code.json"
        result = load_json(path)
        del result["fields"]["pricing"]
        save_json(path, result)
        report = self._results(expect_code=1)
        text = messages(report["errors"])
        self.assertIn("xingtu-code.json: fields.pricing: 缺少必填字段", text)

    def test_uncertain_field_can_be_empty_without_error(self):
        path = self.results_dir / "xingtu-code.json"
        result = load_json(path)
        result["fields"]["pricing"] = {"value": "", "confidence": "low", "source_ids": []}
        result["uncertain"] = ["pricing"]
        result["gaps"].append("Team 档年付折扣后的实际成交价未获取。")
        result["claims"] = [c for c in result["claims"] if c["id"] != "C2"]
        save_json(path, result)
        report = self._results(expect_code=0)
        self.assertTrue(report["valid"], messages(report["errors"]))

    def test_c_or_d_grade_cannot_support_facts(self):
        path = self.results_dir / "xingtu-code.json"
        result = load_json(path)
        result["sources"].append({
            "id": "S4", "title": "某论坛讨论帖", "publisher": "匿名用户", "source_type": "community", "grade": "C",
            "url": "https://example.com/forum/thread/1", "published_at": "2026-11-21", "accessed_at": "2026-12-24",
            "locator": "3 楼回复", "quote": "有用户认为大文件重构体验一般，但没有给出测试数据。",
        })
        result["fields"]["limitations"] = {"value": "论坛用户称大文件重构体验一般。", "confidence": "low", "source_ids": ["S4"]}
        save_json(path, result)
        report = self._results(expect_code=1)
        text = messages(report["errors"])
        self.assertIn("引用了 C 级来源", text)

        # 只登记不引用 C 级线索源：普通模式通过但有 warning，严格模式失败
        result["fields"]["limitations"] = {"value": "第三方测评指出大文件重构存在波动。", "confidence": "medium", "source_ids": ["S3"]}
        save_json(path, result)
        normal = self._results()
        self.assertTrue(normal["valid"])
        self.assertIn("C 级线索源", messages(normal["warnings"]))
        strict = self._results("--strict", expect_code=1)
        self.assertFalse(strict["valid"])

    def test_ai_suspected_must_be_grade_d_and_cannot_be_cited(self):
        path = self.results_dir / "xingtu-code.json"
        result = load_json(path)
        result["sources"][0]["source_type"] = "ai_suspected"
        save_json(path, result)
        report = self._results(expect_code=1)
        self.assertIn("ai_suspected 的来源必须标 D 级", messages(report["errors"]))
        result["sources"][0]["grade"] = "D"
        save_json(path, result)
        report2 = self._results(expect_code=1)
        self.assertIn("引用了 D 级来源", messages(report2["errors"]))

    def test_unknown_source_and_claim_verification_enum(self):
        path = self.results_dir / "xingtu-code.json"
        result = load_json(path)
        result["claims"][0]["source_ids"] = ["S9"]
        result["claims"][1]["verified"] = "MAYBE"
        save_json(path, result)
        report = self._results(expect_code=1)
        text = messages(report["errors"])
        self.assertIn("未定义的来源 'S9'", text)
        self.assertIn("claims[1].verified", text)

    def test_missing_item_result_and_allow_missing_items(self):
        (self.results_dir / "beichen-ide.json").unlink()
        full = self._results(expect_code=1)
        self.assertIn("缺少调研结果文件：beichen-ide.json", messages(full["errors"]))
        partial = self._results("--allow-missing-items", expect_code=0)
        self.assertTrue(partial["valid"])
        self.assertEqual(partial["summary"]["items_found"], 1)
        self.assertIn("缺少调研结果文件：beichen-ide.json", messages(partial["warnings"]))
        strict = self._results("--allow-missing-items", "--strict", expect_code=1)
        self.assertFalse(strict["valid"])

    def test_orphan_and_duplicate_item_results(self):
        (self.results_dir / "xingtu-code.json").unlink()
        data = load_json(self.results_dir / "beichen-ide.json")
        data["item_id"] = "ghost-item"
        data["title"] = "幽灵对象"
        save_json(self.results_dir / "ghost-item.json", data)
        report = self._results(expect_code=1)
        text = messages(report["errors"])
        self.assertIn("不在 outline.items 中（孤儿结果）", text)
        self.assertIn("缺少调研结果文件：xingtu-code.json", text)

        # 两个结果文件指向同一 item_id：重复
        base = self.tmp / "dup"
        shutil.copytree(self.work, base)
        (base / "results" / "ghost-item.json").unlink()
        duplicate = load_json(base / "results" / "beichen-ide.json")
        save_json(base / "results" / "beichen-copy.json", duplicate)
        dup_report = run_json(DEEP_SCRIPT, "results", "--outline", "outline.json", "--results-dir", "results", "--json", cwd=base, expect_code=1)
        self.assertIn("重复；每个调研对象只保留一个结果文件", messages(dup_report["errors"]))

    def test_missing_outline_file_exits_2_with_json(self):
        self.outline_path.unlink()
        report = run_json(DEEP_SCRIPT, "outline", "--outline", "outline.json", "--json", cwd=self.work, expect_code=2)
        self.assertFalse(report["valid"])
        self.assertIn("大纲文件不存在", messages(report["errors"]))
        report2 = run_json(DEEP_SCRIPT, "results", "--outline", "outline.json", "--results-dir", "results", "--json", cwd=self.work, expect_code=2)
        self.assertFalse(report2["valid"])

    def test_results_invalid_outline_is_not_silently_accepted(self):
        data = load_json(self.outline_path)
        data["fields"] = []
        save_json(self.outline_path, data)
        report = self._results(expect_code=1)
        self.assertFalse(report["valid"])
        self.assertIn("outline:outline.fields", messages(report["errors"]))

    def test_human_output_is_utf8_and_readable(self):
        proc = run(DEEP_SCRIPT, "outline", "--outline", "outline.json", "--strict", cwd=self.work)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[通过]", proc.stdout)
        self.assertIn("通过", proc.stdout)
        self.assertNotIn("\ufffd", proc.stdout)


# ============================================================================
# industry-research：装配、引用重排、整篇校验
# ============================================================================

class IndustryPipelineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ind_test_")
        self.tmp = Path(self._tmp.name)
        self.parts = self.tmp / "parts"
        shutil.copytree(INDUSTRY / "assets" / "sample" / "parts", self.parts)
        (self.tmp / "output").mkdir()
        self.report = self.tmp / "output" / "report.md"
        shutil.copyfile(INDUSTRY / "assets" / "sample" / "output" / "report.md", self.report)
        self.sample_report_text = read_text(INDUSTRY / "assets" / "sample" / "output" / "report.md")

    def tearDown(self):
        self._tmp.cleanup()

    def _validate(self, stage, *extra, expect_code=0, file: Path | None = None):
        args = ["--stage", stage, "--json"]
        if stage == "part":
            args += ["--file", file]
        elif stage == "stage":
            args += ["--parts-dir", "parts"]
        else:
            args += ["--file", file or "output/report.md"]
        return run_json(IND_SCRIPTS / "validate_report.py", *args, *extra, cwd=self.tmp, expect_code=expect_code)

    def _assemble(self, *extra, expect_code=0):
        return run_json(IND_SCRIPTS / "assemble_report.py", "--parts-dir", "parts", "--output", "output/report.md", "--json", *extra, cwd=self.tmp, expect_code=expect_code)

    def _renumber(self, *extra, expect_code=0):
        return run_json(IND_SCRIPTS / "renumber_references.py", "--file", "output/report.md", "--json", *extra, cwd=self.tmp, expect_code=expect_code)

    def _write_parts(self, **replacements):
        for name, content in replacements.items():
            (self.parts / name).write_text(content, encoding="utf-8")

    def test_sample_stage_and_final_pass_strict(self):
        stage = self._validate("stage", "--strict")
        self.assertTrue(stage["valid"], messages(stage["errors"]) + messages(stage["warnings"]))
        self.assertEqual(stage["errors"], [])
        self.assertEqual(stage["warnings"], [])
        self.assertEqual(stage["stats"]["parts_found"], 6)
        self.assertEqual(stage["stats"]["h1"], 1)
        self.assertEqual(stage["stats"]["h2"], 9)
        self.assertEqual(stage["stats"]["references"], 6)
        self.assertEqual(stage["stats"]["recaps"], 5)

        final = self._validate("final", "--strict")
        self.assertTrue(final["valid"], messages(final["errors"]) + messages(final["warnings"]))
        self.assertEqual(final["errors"], [])
        self.assertEqual(final["warnings"], [])
        self.assertEqual(final["stats"]["h1"], 1)
        self.assertEqual(final["stats"]["h2"], 9)
        self.assertGreaterEqual(final["stats"]["tables"], 1)
        self.assertEqual(final["stats"]["recaps"], 5)
        self.assertEqual(final["stats"]["unique_citations"], 6)

        check = self._renumber("--check")
        self.assertTrue(check["ordered"])
        self.assertFalse(check["changed"])
        self.assertEqual(check["sources"], 6)

        # 全量装配应保持已有序文件语义稳定、校验通过
        assembled = self._assemble()
        self.assertTrue(assembled["ok"])
        self.assertEqual(assembled["renumber"], "ordered")
        self.assertEqual(assembled["sources"], 6)
        self.assertEqual(assembled["parts"][0], "01-executive-summary.md")
        self.assertEqual(assembled["parts"][-1], "06-commercialization-risk-refs.md")
        final2 = self._validate("final", "--strict")
        self.assertTrue(final2["valid"])

    def test_out_of_order_citations_are_renumbered_and_disclaimer_preserved(self):
        text01 = read_text(self.parts / "01-executive-summary.md")
        self.assertIn("[1][2]", text01)
        # 让旧编号 2 先于旧编号 1 出现：首现序列变为 2,1,3,4,5,6
        self._write_parts(**{"01-executive-summary.md": text01.replace("[1][2]", "[2][1]", 1)})
        # 先不重排地装配，得到首现乱序的报告，再检查/重排
        raw_assembled = self._assemble("--no-renumber")
        self.assertEqual(raw_assembled["renumber"], "not_requested")

        before = self._renumber("--check", expect_code=1)
        self.assertFalse(before["ordered"])
        self.assertEqual(before["sources"], 6)

        assembled = self._assemble()
        self.assertTrue(assembled["ok"])
        self.assertEqual(assembled["renumber"], "renumbered")
        self.assertEqual(assembled["sources"], 6)

        new_text = read_text(self.report)
        body, _, disclaimer = new_text.partition("## 参考文献")
        old_body, _, old_disclaimer = self.sample_report_text.partition("## 参考文献")
        self.assertEqual(disclaimer[disclaimer.find("风险提示与免责声明："):].strip(), old_disclaimer[old_disclaimer.find("风险提示与免责声明："):].strip())
        # 首现顺序现在应为 1..6；旧 2（协会公报）成为新 [1]，旧 1（政策）成为新 [2]
        firsts = []
        for m in re.finditer(r"(?<!\!)\[(\d+)\](?!\()", body):
            n = int(m.group(1))
            if n not in firsts:
                firsts.append(n)
        self.assertEqual(firsts, [1, 2, 3, 4, 5, 6])
        self.assertIn("[1] 中国储能行业协会（虚构）", new_text)
        self.assertIn("[2] 示例能源主管部门（虚构）", new_text)
        self.assertLess(new_text.find("[1] 中国储能行业协会（虚构）"), new_text.find("[2] 示例能源主管部门（虚构）"))
        self.assertNotIn("[7]", new_text)

        final = self._validate("final", "--strict")
        self.assertTrue(final["valid"], messages(final["errors"]) + messages(final["warnings"]))
        check = self._renumber("--check")
        self.assertTrue(check["ordered"])
        # 重排本身幂等：再次运行不再改写
        again = self._renumber()
        self.assertTrue(again["ok"])
        self.assertFalse(again["changed"])
        self.assertTrue(again["ordered"])
        self.assertEqual(read_text(self.report), new_text)
        # parts 是事实源：out-of-order 的分片再次装配时会再次重排为同一结果
        reassembled = self._assemble()
        self.assertEqual(reassembled["renumber"], "renumbered")
        self.assertEqual(read_text(self.report), new_text)

    def test_adjacent_citations_are_sorted_and_deduplicated(self):
        text = read_text(self.report)
        positions = [m.start() for m in re.finditer(r"\[1\]\[2\]", text)]
        self.assertGreaterEqual(len(positions), 2, "样例应至少出现两处 [1][2] 以便测试后续相邻多引")
        start = positions[-1]
        mutated = text[:start] + "[2][1]" + text[start + len("[1][2]"):]
        self.report.write_text(mutated, encoding="utf-8")

        before = self._renumber("--check", expect_code=1)
        self.assertFalse(before["ordered"])
        # 校验器应直接报告相邻多引问题
        bad = self._validate("final", expect_code=1)
        self.assertIn("相邻多引应升序且去重", messages(bad["errors"]))

        result = self._renumber()
        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])
        self.assertTrue(result["ordered"])
        fixed = read_text(self.report)
        self.assertNotIn("[2][1]", fixed)
        self.assertEqual(fixed.count("[1][2]"), len(positions))
        self.assertTrue(self._validate("final", "--strict")["valid"])

    def test_renumber_check_does_not_modify_file(self):
        text = read_text(self.report)
        positions = [m.start() for m in re.finditer(r"\[1\]\[2\]", text)]
        mutated = text[:positions[-1]] + "[2][1]" + text[positions[-1] + len("[1][2]"):]
        self.report.write_text(mutated, encoding="utf-8")
        proc = run(IND_SCRIPTS / "renumber_references.py", "--file", "output/report.md", "--check", cwd=self.tmp)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("需要按首现顺序重排", proc.stdout)
        self.assertEqual(read_text(self.report), mutated)

    def test_inconsistent_references_cause_renumber_error_and_assemble_skip(self):
        text06 = read_text(self.parts / "06-commercialization-risk-refs.md")
        lines = text06.splitlines()
        filtered = [line for line in lines if not line.startswith("[6] ")]
        self.assertEqual(len(filtered), len(lines) - 1)
        self._write_parts(**{"06-commercialization-risk-refs.md": "\n".join(filtered) + "\n"})
        self._assemble("--no-renumber")

        payload = run_json(IND_SCRIPTS / "renumber_references.py", "--file", "output/report.md", "--json", cwd=self.tmp, expect_code=1)
        self.assertFalse(payload["ok"])
        self.assertIn("不存在的编号: [6]", payload["error"])

        assembled = self._assemble()
        self.assertTrue(assembled["ok"])
        self.assertEqual(assembled["renumber"], "skipped")
        self.assertIn("不存在的编号: [6]", assembled["warning"])
        final = self._validate("final", expect_code=1)
        self.assertIn("正文引用 [6] 在参考文献中没有对应条目", messages(final["errors"]))

    def test_uncited_reference_is_rejected(self):
        text = read_text(self.report)
        insert = "\n[7] 某未引用来源（虚构），https://example.com/unused ，2026-12-24 访问。\n"
        idx = text.find("\n---\n\n风险提示与免责声明：")
        self.assertNotEqual(idx, -1)
        self.report.write_text(text[:idx] + insert + text[idx:], encoding="utf-8")
        report = self._validate("final", expect_code=1)
        self.assertIn("参考文献 [7] 未被正文引用", messages(report["errors"]))
        renum = run_json(IND_SCRIPTS / "renumber_references.py", "--file", "output/report.md", "--check", "--json", cwd=self.tmp, expect_code=1)
        self.assertIn("未被正文引用的条目: [7]", renum["error"])

    def test_no_renumber_keeps_disorder_and_fails_validation(self):
        text01 = read_text(self.parts / "01-executive-summary.md")
        self._write_parts(**{"01-executive-summary.md": text01.replace("[1][2]", "[2][1]", 1)})
        assembled = self._assemble("--no-renumber")
        self.assertEqual(assembled["renumber"], "not_requested")
        final = self._validate("final", expect_code=1)
        self.assertIn("引用首现顺序错乱", messages(final["errors"]))
        # 重新正常装配可修复
        fixed = self._assemble()
        self.assertEqual(fixed["renumber"], "renumbered")
        self.assertTrue(self._validate("final", "--strict")["valid"])

    def _final_error_needle(self, mutated: str, needle: str):
        self.report.write_text(mutated, encoding="utf-8")
        report = self._validate("final", expect_code=1)
        self.assertFalse(report["valid"])
        self.assertIn(needle, messages(report["errors"]))
        return report

    def test_final_catches_structural_and_format_errors(self):
        base = read_text(self.report)
        with self.subTest("缺少固定章节"):
            self._final_error_needle(base.replace("## 四、趋势研判与结构性机会\n", "", 1), "缺少固定章节 ## 四、趋势研判与结构性机会")
        with self.subTest("出现额外 H2"):
            self._final_error_needle(base.replace("## 参考文献", "## 附录\n\n补充说明。\n\n## 参考文献", 1), "出现固定骨架之外的二级标题 ## 附录")
        with self.subTest("缺少回扣主线"):
            self._final_error_needle(base.replace("### 回扣主线\n", "", 1), "缺少 ### 回扣主线 小节")
        with self.subTest("回扣主线之后出现小节"):
            marker = "\n## 二、行业结构、竞争格局与格局演变"
            idx = base.find(marker)
            self.assertNotEqual(idx, -1)
            self._final_error_needle(base[:idx] + "\n### 额外小节\n\n补充说明。\n" + base[idx:], "回扣主线 之后又出现小节")
        with self.subTest("占位符"):
            self._final_error_needle(base.replace("## 核心观点", "## 核心观点\n\nTODO: 后续补充", 1), "存在占位符/未完成标记")
        with self.subTest("原始 HTML 标签"):
            self._final_error_needle(base.replace("## 核心观点", "## 核心观点\n\n<br>", 1), "疑似原始 HTML/XML 标签")
        with self.subTest("平台旧词"):
            self._final_error_needle(base.replace("## 核心观点", "## 核心观点\n\n据飞书文档整理。", 1), "飞书")
        with self.subTest("缺少免责声明"):
            idx = base.find("风险提示与免责声明：")
            self.assertNotEqual(idx, -1)
            self._final_error_needle(base[:idx], "缺少风险提示与免责声明")
        with self.subTest("篡改免责声明"):
            self._final_error_needle(base.replace("不构成对任何金融产品", "构成对任何金融产品", 1), "免责声明被修改")
        with self.subTest("内部标签"):
            self._final_error_needle(base.replace("## 核心观点", "## 核心观点\n\n本板块要证明的子命题：利润向两端迁移。", 1), "本板块要证明的子命题")

    def test_final_warnings_and_strict_mode(self):
        base = read_text(self.report)
        # 加入内部流程词只会 warning：普通模式通过、strict 失败
        mutated = base.replace("## 核心观点", "## 核心观点\n\n（本Skill 整理）", 1)
        self.report.write_text(mutated, encoding="utf-8")
        normal = self._validate("final")
        self.assertTrue(normal["valid"], messages(normal["errors"]))
        self.assertIn("内部流程用语", messages(normal["warnings"]))
        strict = self._validate("final", "--strict", expect_code=1)
        self.assertFalse(strict["valid"])
        self.assertEqual(strict["errors"], [])

    def test_part_and_stage_validation_catch_missing_bad_and_extra_parts(self):
        text02 = read_text(self.parts / "02-industry-definition-scale.md")
        self._write_parts(**{"02-industry-definition-scale.md": text02.replace("### 回扣主线\n", "", 1)})
        part = self._validate("part", file="parts/02-industry-definition-scale.md", expect_code=1)
        self.assertIn("必须有且仅有 1 个 ### 回扣主线", messages(part["errors"]))
        stage = self._validate("stage", expect_code=1)
        self.assertIn("回扣主线", messages(stage["errors"]))

        # 恢复后删除一个分片 + 添加多余分片
        shutil.copyfile(INDUSTRY / "assets" / "sample" / "parts" / "02-industry-definition-scale.md", self.parts / "02-industry-definition-scale.md")
        (self.parts / "06-commercialization-risk-refs.md").unlink()
        (self.parts / "extra.md").write_text("# 多余\n", encoding="utf-8")
        stage2 = self._validate("stage", expect_code=1)
        text = messages(stage2["errors"])
        self.assertIn("缺少固定分片: 06-commercialization-risk-refs.md", text)
        self.assertIn("只应包含六个固定分片；发现多余 Markdown：extra.md", text)

        # part 01 缺主标题/多 H2 检查
        bad01 = read_text(self.parts / "01-executive-summary.md").replace("# 园区分布式储能系统集成行业深度研究——", "## 园区分布式储能系统集成行业深度研究——", 1)
        bad_dir = self.tmp / "badparts"
        bad_dir.mkdir()
        (bad_dir / "01-executive-summary.md").write_text(bad01, encoding="utf-8")
        report = run_json(IND_SCRIPTS / "validate_report.py", "--stage", "part", "--file", "badparts/01-executive-summary.md", "--json", cwd=self.tmp, expect_code=1)
        self.assertIn("H1", messages(report["errors"]))

    def test_assemble_rejects_output_outside_workspace_or_colliding_with_parts(self):
        outside = run_json(IND_SCRIPTS / "assemble_report.py", "--parts-dir", "parts", "--output", "../outside.md", "--json", cwd=self.tmp, expect_code=1)
        self.assertFalse(outside["ok"])
        self.assertIn("必须位于当前工作目录内", outside["error"])
        self.assertFalse((self.tmp.parent / "outside.md").exists())

        collide = run_json(IND_SCRIPTS / "assemble_report.py", "--parts-dir", "parts", "--output", "parts/02-industry-definition-scale.md", "--json", cwd=self.tmp, expect_code=1)
        self.assertFalse(collide["ok"])
        self.assertIn("不能与输入分片重合", collide["error"])

    def test_human_readable_output_and_help(self):
        proc = run(IND_SCRIPTS / "validate_report.py", "--stage", "final", "--file", "output/report.md", "--strict", cwd=self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[通过] validate_report final", proc.stdout)
        self.assertNotIn("\ufffd", proc.stdout)


# ============================================================================
# industry-research：market_math.py 可复核测算
# ============================================================================

class MarketMathTest(unittest.TestCase):
    SCRIPT = IND_SCRIPTS / "market_math.py"

    def math(self, *args, expect_code=0):
        return run_json(self.SCRIPT, *args, "--json", cwd=ROOT, expect_code=expect_code)

    def test_cagr(self):
        out = self.math("cagr", "--start", "100", "--end", "250", "--years", "5")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["multiple"], 2.5, places=6)
        self.assertAlmostEqual(out["cagr"], 0.201124, places=5)
        self.assertAlmostEqual(out["cagr_pct"], 20.1124, places=3)
        bad = self.math("cagr", "--start", "0", "--end", "10", "--years", "5", expect_code=2)
        self.assertFalse(bad["ok"])
        self.assertIn("start", bad["error"])

    def test_market_size_with_percent_driver(self):
        out = self.math(
            "market-size", "--driver", "销量(万台)=1200", "--driver", "单价(元/台)=450",
            "--driver", "渗透率=35%", "--divide", "10000", "--label", "TAM",
        )
        self.assertTrue(out["ok"])
        self.assertEqual(out["label"], "TAM")
        self.assertAlmostEqual(out["raw_product"], 189000.0, places=6)
        self.assertAlmostEqual(out["result"], 18.9, places=6)
        self.assertEqual(len(out["drivers"]), 3)
        self.assertAlmostEqual(out["drivers"][2]["value"], 0.35, places=8)
        self.assertIn("销量(万台)", out["formula"])
        bad = self.math("market-size", expect_code=2)
        self.assertFalse(bad["ok"])
        self.assertIn("driver", bad["error"])
        bad_div = self.math("market-size", "--driver", "量=10", "--divide", "0", expect_code=2)
        self.assertIn("divide 必须 > 0", bad_div["error"])

    def test_scenarios(self):
        out = self.math("scenarios", "--base", "420", "--years", "5", "--rates", "乐观=25%,中性=18%,悲观=8%")
        self.assertTrue(out["ok"])
        got = {s["name"]: s for s in out["scenarios"]}
        self.assertEqual(list(got), ["乐观", "中性", "悲观"])
        self.assertAlmostEqual(got["乐观"]["value"], 1281.738281, places=4)
        self.assertAlmostEqual(got["中性"]["value"], 960.858258, places=4)
        self.assertAlmostEqual(got["悲观"]["value"], 617.117792, places=4)
        self.assertAlmostEqual(got["中性"]["cagr"], 0.18, places=8)
        neg = self.math("scenarios", "--base", "100", "--years", "2", "--rates", "悲观=-10%,高增=25%")
        self.assertTrue(neg["ok"])
        neg_got = {s["name"]: s for s in neg["scenarios"]}
        self.assertAlmostEqual(neg_got["悲观"]["value"], 81.0, places=6)
        self.assertAlmostEqual(neg_got["悲观"]["cagr"], -0.1, places=8)
        self.assertAlmostEqual(neg_got["高增"]["value"], 156.25, places=6)
        bad = self.math("scenarios", "--base", "100", "--years", "2", "--rates", "悲观=-100%", expect_code=2)
        self.assertFalse(bad["ok"])

    def test_concentration(self):
        out = self.math("concentration", "--shares", "0.18,0.14,0.11,0.08,0.06")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["cr3"], 0.43, places=8)
        self.assertAlmostEqual(out["cr5"], 0.57, places=8)
        self.assertAlmostEqual(out["hhi"], 741.0, places=4)
        self.assertAlmostEqual(out["remaining_share"], 0.43, places=8)
        pct = self.math("concentration", "--shares", "18,14,11,8,6", "--percent")
        self.assertAlmostEqual(pct["cr3"], 0.43, places=8)
        self.assertAlmostEqual(pct["hhi"], 741.0, places=4)
        bad = self.math("concentration", "--shares", "0.7,0.4", expect_code=2)
        self.assertFalse(bad["ok"])
        self.assertIn("超过 100%", bad["error"])
        bad2 = self.math("concentration", "--shares", "32,21", expect_code=2)
        self.assertIn("--percent", bad2["error"])

    def test_profit_pool_and_scissors(self):
        out = self.math(
            "profit-pool",
            "--segment", "上游材料:revenue=120,gm=45%",
            "--segment", "中游集成:revenue=400,gm=0.18",
            "--segment", "下游运维:revenue=200,gross_margin=35%",
        )
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["total_revenue"], 720.0, places=6)
        self.assertAlmostEqual(out["total_gross_profit"], 196.0, places=6)
        self.assertAlmostEqual(out["weighted_gm"], 0.272222, places=6)
        seg = {s["name"]: s for s in out["segments"]}
        self.assertAlmostEqual(seg["上游材料"]["gross_profit"], 54.0, places=6)
        self.assertAlmostEqual(seg["中游集成"]["gross_profit"], 72.0, places=6)
        self.assertAlmostEqual(seg["下游运维"]["gross_profit"], 70.0, places=6)
        self.assertAlmostEqual(seg["上游材料"]["gross_profit_share"], 0.27551, places=5)
        self.assertAlmostEqual(seg["中游集成"]["gross_profit_share"], 0.367347, places=5)
        self.assertAlmostEqual(seg["下游运维"]["gross_profit_share"], 0.357143, places=5)
        self.assertEqual(out["highest_margin_segment"], "上游材料")
        self.assertEqual(out["lowest_margin_segment"], "中游集成")
        self.assertEqual(out["highest_profit_segment"], "中游集成")  # 低毛利但收入大，毛利额最高
        self.assertAlmostEqual(out["margin_spread"], 0.27, places=8)
        bad = self.math("profit-pool", "--segment", "上游:revenue=10,gm=120%", expect_code=2)
        self.assertFalse(bad["ok"])
        self.assertIn("gm", bad["error"])

    def test_unit_economics_and_breakeven(self):
        out = self.math("unit-economics", "--price", "100", "--variable-cost", "60", "--volume", "20000", "--fixed-cost", "500000")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["contribution_per_unit"], 40.0, places=6)
        self.assertAlmostEqual(out["breakeven_volume"], 12500.0, places=6)
        self.assertAlmostEqual(out["breakeven_revenue"], 1250000.0, places=6)
        self.assertAlmostEqual(out["profit"], 300000.0, places=6)
        self.assertAlmostEqual(out["profit_margin_pct"], 15.0, places=4)
        loss = self.math("unit-economics", "--price", "50", "--variable-cost", "60", "--volume", "100", "--fixed-cost", "1000")
        self.assertTrue(loss["ok"])
        self.assertIsNone(loss["breakeven_volume"])
        self.assertAlmostEqual(loss["profit"], -2000.0, places=6)
        self.assertIn("无法达到盈亏平衡", loss["note"])

    def test_dupont(self):
        out = self.math("dupont", "--net-profit", "8", "--revenue", "100", "--assets", "150", "--equity", "50")
        self.assertTrue(out["ok"])
        self.assertAlmostEqual(out["net_margin_pct"], 8.0, places=6)
        self.assertAlmostEqual(out["asset_turnover"], 0.66666667, places=6)
        self.assertAlmostEqual(out["equity_multiplier"], 3.0, places=6)
        self.assertAlmostEqual(out["roe_pct"], 16.0, places=6)
        self.assertAlmostEqual(out["roe_direct"], 0.16, places=8)
        bad = self.math("dupont", "--net-profit", "8", "--revenue", "100", "--assets", "150", "--equity", "0", expect_code=2)
        self.assertFalse(bad["ok"])
        self.assertIn("equity", bad["error"])

    def test_plain_text_output_utf8(self):
        proc = run(self.SCRIPT, "cagr", "--start", "420", "--end", "961", "--years", "5", cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cagr_pct", proc.stdout)
        self.assertIn("[market_math] cagr", proc.stdout)
        self.assertNotIn("\ufffd", proc.stdout)


# ============================================================================
# 全仓库清理：测试运行后技能目录无缓存垃圾
# ============================================================================

class NoCacheArtifactsTest(unittest.TestCase):
    def test_no_pycache_or_pyc_in_new_skills(self):
        for skill_dir in (DEEP, INDUSTRY):
            self.assertFalse(list(skill_dir.rglob("__pycache__")), f"{skill_dir.name} 下不应出现 __pycache__")
            self.assertFalse(list(skill_dir.rglob("*.pyc")), f"{skill_dir.name} 下不应出现 .pyc")


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""技能文档与脚本契约回归（离线、主机可跑）。

覆盖：
- 全部 SKILL.md 通过严格 frontmatter/资源校验，正文在 4,000–16,000 字符目标区间，目录生成物同步；
- 文档中的 load_skill 技能 id、旧工具名/旧技能 id/不存在资源名无残留；
- 审查类技能 reference 不再携带反斜杠转义的反引号，SVG 规范章节顺序递增；
- 劳动合同 _meta.json 文档与实际非敏感字段一致。

运行：python3 -B -m unittest test/skills-harness/skill_contract_test.py -v
"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
BT = chr(96)


def load_tooling_skills():
    spec = importlib.util.spec_from_file_location("tooling_skills_under_test", ROOT / "tooling" / "skills.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def iter_md():
    return sorted(SKILLS.rglob("*.md"))


class SkillContractTest(unittest.TestCase):
    def test_all_skill_bodies_within_target_range(self):
        mod = load_tooling_skills()
        entries, issues = mod.scan()
        self.assertEqual(len(entries), 47)
        self.assertEqual(sum(e["resource_count"] for e in entries), 386)
        errors = [i.as_dict() for i in issues if i.level == "error"]
        warns = [i.as_dict() for i in issues if i.level == "warn"]
        self.assertEqual(errors, [])
        self.assertEqual(warns, [])
        for e in entries:
            self.assertGreaterEqual(e["chars"], mod.SKILL_TARGET_MIN_CHARS, e["id"])
            self.assertLessEqual(e["chars"], mod.SKILL_TARGET_CHARS, e["id"])

    def test_catalog_is_in_sync(self):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tooling" / "skills.py"), "build", "--check"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)

    def test_load_skill_ids_exist(self):
        ids = {p.name for p in SKILLS.iterdir() if p.is_dir()}
        pattern = re.compile(r"load_skill\(\s*[\"']([^\"']+)[\"']")
        bad = []
        for path in iter_md():
            text = path.read_text(encoding="utf-8")
            for match in pattern.finditer(text):
                if match.group(1) not in ids:
                    line = text.count("\n", 0, match.start()) + 1
                    bad.append(f"{path.relative_to(ROOT)}:{line}: load_skill({match.group(1)!r})")
        self.assertEqual(bad, [])

    def test_stale_tool_and_resource_references_removed(self):
        banned = [
            (re.compile(r"(?<![A-Za-z0-9_])web_search\s*\("), "web_search 不应写成可直接调用的本机函数"),
            (re.compile(BT + "present" + BT), "旧产物工具名 present（应为 select_artifacts）"),
            (re.compile(r"research-plan\b"), "旧技能 id research-plan（应为 research-proposal）"),
            (re.compile(r"legal_glossary\.json"), "未随包的资源文件"),
        ]
        bad = []
        for path in iter_md():
            rel = path.relative_to(SKILLS).as_posix()
            text = path.read_text(encoding="utf-8")
            for rx, why in banned:
                for match in rx.finditer(text):
                    line = text.count("\n", 0, match.start()) + 1
                    bad.append(f"{rel}:{line}: {why}: {match.group(0)}")
            if rel.startswith(("contract-review/", "labor-contract/")) and "\\" + BT in text:
                bad.append(f"{rel}: 仍含反斜杠转义的反引号")
        self.assertEqual(bad, [])

    def test_svg_craft_sections_are_in_order(self):
        text = (SKILLS / "svg" / "reference" / "svg-craft.md").read_text(encoding="utf-8")
        nums = [int(m.group(1)) for m in re.finditer(r"^##\s+(\d+)\.", text, re.M)]
        self.assertEqual(nums, list(range(1, 11)))

    def test_law_skill_references_opinion_template(self):
        raw = (SKILLS / "law" / "SKILL.md").read_text(encoding="utf-8")
        body = raw.split("---", 2)[2]
        self.assertIn("reference/opinion-template.md", body)

    def test_labor_contract_meta_docs_match_generator(self):
        skill = (SKILLS / "labor-contract" / "SKILL.md").read_text(encoding="utf-8")
        guide = (SKILLS / "labor-contract" / "references" / "generator-guide.md").read_text(encoding="utf-8")
        generator = (SKILLS / "labor-contract" / "scripts" / "labor_generate.py").read_text(encoding="utf-8")
        self.assertIn("仅非敏感结构字段与策略判断卡", skill)
        self.assertNotIn("（参数/策略/警告，便于复现）", skill)
        self.assertIn("仅非敏感结构字段（合同类型/岗位/期限/试用期/竞业/工时/地区/发薪日/条款数）与策略判断卡", generator)
        self.assertNotIn('lines.append("生成参数与策略', generator)
        self.assertIn("select_artifacts", skill)
        self.assertIn("select_artifacts", guide)


if __name__ == "__main__":
    unittest.main(verbosity=2)

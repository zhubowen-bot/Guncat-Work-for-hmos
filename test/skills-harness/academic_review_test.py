#!/usr/bin/env python3
"""Offline regression tests for the academic review skills:
  paper-reviewer  -> scripts/review_check.py
  paper-rebuttal  -> scripts/rebuttal_tracker.py
  reference-audit -> scripts/reference_audit.py

No network, no credentials, no device. Run from the repository root:
  python3 -m unittest discover -s test/skills-harness -p 'academic_review_test.py' -v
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

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
REVIEW_CHECK = SKILLS / "paper-reviewer" / "scripts" / "review_check.py"
REBUTTAL = SKILLS / "paper-rebuttal" / "scripts" / "rebuttal_tracker.py"
AUDIT = SKILLS / "reference-audit" / "scripts" / "reference_audit.py"
SKILL_IDS = ("paper-reviewer", "paper-rebuttal", "reference-audit")
BANNED_RESIDUE = (
    "search_web", "transform_file", "run_js", "lark-cli", "lark_cli",
    "飞书", "钉钉", "Lark", "MCP", "dws ",
)


def run(script: Path, *args: object, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, cwd=str(cwd) if cwd else None, timeout=90,
    )


def load_json(text: str) -> dict:
    return json.loads(text)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ===========================================================================
# Package / frontmatter / contract checks
# ===========================================================================
class SkillPackageTests(unittest.TestCase):
    def _parse_frontmatter(self, sid: str):
        raw = (SKILLS / sid / "SKILL.md").read_text(encoding="utf-8-sig")
        match = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.S)
        self.assertIsNotNone(match, f"{sid}: 缺少 frontmatter")
        yaml = __import__("yaml")
        return yaml.safe_load(match.group(1)), raw

    def test_frontmatter_resources_and_lengths(self):
        for sid in SKILL_IDS:
            with self.subTest(skill=sid):
                meta, raw = self._parse_frontmatter(sid)
                self.assertEqual(meta["name"], sid)
                guncat = meta["metadata"]["guncat"]
                self.assertEqual(guncat["category"], "academic")
                self.assertIs(guncat["interactive"], False)
                description = re.sub(r"\s+", " ", meta["description"]).strip()
                self.assertGreaterEqual(len(description), 80, f"{sid}: description 过短")
                self.assertLessEqual(len(description), 230, f"{sid}: description 过长")
                self.assertGreaterEqual(len(raw), 4000, f"{sid}: SKILL.md 低于 4k 目标")
                self.assertLessEqual(len(raw), 16000, f"{sid}: SKILL.md 超过 16k 目标")
                resources = guncat["resources"]
                self.assertIsInstance(resources, dict)
                actual = {
                    p.relative_to(SKILLS / sid).as_posix()
                    for p in (SKILLS / sid).rglob("*")
                    if p.is_file() and p.name != "SKILL.md"
                }
                self.assertEqual(set(resources), actual, f"{sid}: resources 与实际文件不一致")
                for rel, desc in resources.items():
                    self.assertTrue((SKILLS / sid / rel).is_file(), f"{sid}: 资源不存在 {rel}")
                    self.assertTrue(str(desc).strip(), f"{sid}: 资源缺说明 {rel}")
                    if rel.endswith(".md"):
                        chars = len((SKILLS / sid / rel).read_text(encoding="utf-8"))
                        self.assertLessEqual(chars, 20000, f"{sid}/{rel}: 参考文件超过 20k 字符")
                for p in (SKILLS / sid).rglob("*"):
                    self.assertNotIn("__pycache__", p.parts, f"{sid}: 不应打包 __pycache__")
                    self.assertNotEqual(p.suffix, ".pyc", f"{sid}: 不应打包 .pyc")

    def test_platform_residue_removed_and_real_tools_present(self):
        required_tools = {
            "paper-reviewer": ("parse_document", "pdf_to_images", "view_image", "web_fetch", "联网搜索", "extract_skill_assets", "write_file"),
            "paper-rebuttal": ("parse_document", "read_docx", "web_fetch", "edit", "write_file", "run_python", "extract_skill_assets"),
            "reference-audit": ("web_fetch", "parse_document", "read_docx", "normalize", "verify", "lookup-plan", "apply-lookup", "cite-check", "extract_skill_assets"),
        }
        for sid in SKILL_IDS:
            with self.subTest(skill=sid):
                texts = {}
                for p in sorted((SKILLS / sid).rglob("*")):
                    if p.is_file() and p.suffix in {".md", ".py", ".json", ".jsonl"}:
                        texts[p.relative_to(SKILLS / sid).as_posix()] = p.read_text(encoding="utf-8")
                joined = "\n".join(texts.values())
                for banned in BANNED_RESIDUE:
                    self.assertNotIn(banned, joined, f"{sid}: 残留平台依赖/旧工具名 {banned!r}")
                skill_md = texts["SKILL.md"]
                for tool in required_tools[sid]:
                    self.assertIn(tool, skill_md, f"{sid}: SKILL.md 未提到真实工具/入口 {tool!r}")

    def test_scripts_have_help(self):
        for script in (REVIEW_CHECK, REBUTTAL, AUDIT):
            with self.subTest(script=script.name):
                proc = run(script, "--help")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("usage", proc.stdout.lower())
                self.assertTrue(script.read_text(encoding="utf-8").rstrip().endswith("raise SystemExit(main())"))


# ===========================================================================
# paper-reviewer: review_check.py
# ===========================================================================
GOOD_REVIEW_EN = """# Paper Review: Component-Aware Prompting for Few-Shot Anomaly Detection

## Summary
This paper studies few-shot anomaly detection. The authors introduce a component-aware prompt module and a calibration loss. On MVTec-AD and VisA, the method improves image-level AUROC by 0.8-1.6 points over the strongest baseline in the 1-shot setting.

## Strengths
1. **The idea is simple and effective.** Section 3.2 and Table 2 show consistent gains over baselines, including +1.6 AUROC on MVTec-AD.
2. **The ablation isolates each design.** Removing the calibration loss degrades AUROC by 1.3 points in Table 4 under the same budget.

## Weaknesses
1. **Variance is not reported.** Table 2 reports a single run; the 0.8-point improvement on VisA may not exceed seed variance. The authors should report mean +/- std over at least three seeds and a paired test.
2. **The baseline tuning budget is unclear.** Section 4.1 does not state the search budget for the baseline, so the comparison may reflect tuning effort. Please report equal-budget results.

### Minor Comments
- Page 3, Eq. (2): subscript t is overloaded.

## Questions to Authors
1. Were the test sets used for model selection (Section 4.2)?
2. Do the gains persist at 4-shot and 8-shot settings (Section 4.2)?

## Limitations
The authors discuss the limitation of assuming a balanced test set.

## Overall Assessment
The design is useful (S1, S2), but the evidence lacks variance and budget-matched baselines (W1, W2). I rate the paper 6: a real contribution that needs stronger evidence in revision.

- **Score**: 6
- **Confidence**: 4 - familiar with the area, but did not verify released code.
"""

GOOD_REVIEW_ZH = """# 论文评审：少样本异常检测的组件感知提示方法

## 论文总结
本文研究少样本工业异常检测。作者提出组件感知的提示模块与校准损失，在 MVTec-AD 与 VisA 上相比最强基线在单样本设定下取得 0.8–1.6 个 AUROC 点的提升。

## 优点
1. **方法简洁有效。** 第 3.2 节与表 2 表明，在 1-shot 设定下较基线平均提升 1.6 个 AUROC 点，对缺陷样本稀缺的工业检测场景有实用价值。
2. **消融覆盖主要设计。** 表 4 在相同骨干与预算下移除校准损失后 AUROC 下降 1.3 点，较好支撑了设计选择。

## 缺点
1. **未报告随机种子方差。** 表 2 仅报告单次运行，VisA 上 0.8 点的提升可能未超过种子波动。建议报告至少 3 个种子的均值±方差与配对显著性检验。
2. **基线调参预算不清。** 第 4.1 节未说明 PromptAD 的搜索预算，难以排除调参投入差异；请补充同预算对比。

### 次要问题
- 第 7 页图 3：图注未说明误差棒含义。

## 向作者提问
1. 测试集是否参与了提示长度或校准温度的模型选择（见第 4.1–4.2 节）？
2. 该增益在 4-shot 与 8-shot 设定下是否仍然成立（见第 4.2 节）？

## 局限性
作者讨论了测试集类别均衡假设的局限，但未讨论跨域场景。

## 总体评价
组件感知提示是实用贡献（S1、S2），但方差与同预算基线证据不足（W1、W2），当前实证主张偏强。综合给予 6 分：贡献真实，需在修订中补强证据。

- **评分（Score）**：6
- **置信度（Confidence）**：4 —— 熟悉该方向，但未核验作者代码。
"""


class ReviewCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _check(self, text: str, *extra: str):
        path = self.tmp / "review.md"
        path.write_text(text, encoding="utf-8")
        proc = run(REVIEW_CHECK, "check", path, "--json", *extra)
        return proc, load_json(proc.stdout)

    def _codes(self, result: dict, kind: str = "errors") -> list[str]:
        return [item["code"] for item in result[kind]]

    def test_good_english_review_passes(self):
        proc, result = self._check(GOOD_REVIEW_EN)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        stats = result["stats"]
        self.assertEqual(stats["score"], 6)
        self.assertEqual(stats["confidence"], 4)
        self.assertEqual(stats["strengths"], 2)
        self.assertEqual(stats["major_weaknesses"], 2)
        self.assertEqual(stats["minor_comments"], 1)
        self.assertEqual(stats["questions"], 2)
        self.assertIn("overall", stats["sections"])

    def test_good_chinese_review_passes(self):
        proc, result = self._check(GOOD_REVIEW_ZH)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["errors"], [])
        stats = result["stats"]
        self.assertEqual(stats["score"], 6)
        self.assertEqual(stats["confidence"], 4)
        self.assertEqual(stats["major_weaknesses"], 2)
        self.assertEqual(stats["minor_comments"], 1)
        self.assertGreater(stats["summary_cjk_chars"], 50)

    def test_missing_section_and_bad_score(self):
        text = GOOD_REVIEW_EN.replace("## Questions to Authors", "## Other Comments")
        text = text.replace("**Score**: 6", "**Score**: 12")
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(result["ok"])
        codes = self._codes(result)
        self.assertIn("missing_section", codes)
        self.assertIn("score_out_of_range", codes)

    def test_missing_confidence_and_placeholder(self):
        text = GOOD_REVIEW_EN.replace("- **Confidence**: 4 - familiar with the area, but did not verify released code.", "")
        text = text.replace("## Summary\n", "## Summary\nTODO\n")
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 2)
        codes = self._codes(result)
        self.assertIn("confidence_missing", codes)
        self.assertIn("placeholder_found", codes)

    def test_unanchored_strength_and_weakness_are_errors(self):
        text = GOOD_REVIEW_EN.replace(
            "1. **Variance is not reported.** Table 2 reports a single run; the 0.8-point improvement on VisA may not exceed seed variance. The authors should report mean +/- std over at least three seeds and a paired test.",
            "1. **Variance is not reported.** The paper should report error bars and more seeds.",
        ).replace(
            "1. **The idea is simple and effective.** Section 3.2 and Table 2 show consistent gains over baselines, including +1.6 AUROC on MVTec-AD.",
            "1. **The idea is simple and effective.** The method is elegant and practical.",
        )
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 2)
        codes = self._codes(result)
        self.assertEqual(codes.count("anchor_missing"), 2)
        self.assertFalse(result["ok"])

    def test_three_majors_with_high_score_warns_and_strict_fails(self):
        text = GOOD_REVIEW_EN.replace(
            "\n### Minor Comments",
            "\n3. **The ablation study is incomplete.** Section 4.3 omits an ablation on the calibration weight, which weakens the claim.\n\n### Minor Comments",
        ).replace("**Score**: 6", "**Score**: 8")
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 0, result["errors"])
        self.assertEqual(result["stats"]["major_weaknesses"], 3)
        self.assertIn("score_major_mismatch", self._codes(result, "warnings"))
        proc_strict, result_strict = self._check(text, "--strict")
        self.assertEqual(proc_strict.returncode, 2)
        self.assertFalse(result_strict["ok"])
        self.assertIn("score_major_mismatch", self._codes(result_strict, "warnings"))

    def test_fatal_wording_with_high_score_warns(self):
        text = GOOD_REVIEW_EN.replace(
            "Table 2 reports a single run; the 0.8-point improvement on VisA may not exceed seed variance.",
            "The central claim is an overclaim: Table 2 reports a single run and may not exceed seed variance.",
        )
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 0, result["errors"])
        self.assertIn("fatal_with_high_score", self._codes(result, "warnings"))

    def test_level_one_headings_and_nested_bullets_are_supported(self):
        text = GOOD_REVIEW_EN.replace("\n## ", "\n# ")
        text = text.replace(
            "The authors should report mean +/- std over at least three seeds and a paired test.",
            "The authors should report mean +/- std over at least three seeds and a paired test.\n   - A nested sub-point without its own anchor belongs to the same weakness.",
        )
        proc, result = self._check(text)
        self.assertEqual(proc.returncode, 0, result["errors"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["stats"]["strengths"], 2)
        self.assertEqual(result["stats"]["major_weaknesses"], 2)
        self.assertEqual(result["stats"]["score"], 6)

    def test_skeleton_has_placeholders_and_fails_check(self):
        out = self.tmp / "draft.md"
        proc = run(REVIEW_CHECK, "skeleton", "--language", "en", "--title", "Demo Paper", "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        draft = out.read_text(encoding="utf-8")
        self.assertIn("# Paper Review: Demo Paper", draft)
        self.assertIn("<1–10>", draft)
        check_proc, result = self._check(draft)
        self.assertEqual(check_proc.returncode, 2)
        self.assertIn("placeholder_found", self._codes(result))
        self.assertIn("score_missing", self._codes(result))


# ===========================================================================
# paper-rebuttal: rebuttal_tracker.py
# ===========================================================================
REVIEWS_TEXT = """# Reviews for Submission 1234

## Meta-Review
The paper proposes a component-aware prompt module. All reviewers agree the idea is practical, but the main concern is weak empirical evidence: no variance across seeds and unclear baseline tuning. Please address these in the rebuttal.

## Reviewer 1
Score: 5
Confidence: 4

1. The paper claims a general improvement over strong baselines, but Table 2 only reports a single seed. How large is the seed variance?
2. The idea resembles PromptAD [X]. What is the essential difference beyond component grouping?
3. Minor: Figure 3 is hard to read; the caption does not define error bars.

## Reviewer 2
**Score**: 6  **Confidence**: 3

1. The baseline tuning budget is unclear (Section 4.1). Was the baseline tuned with the same budget?
2. Why not report results on VisA as well? Only MVTec-AD is shown in the main paper.
3. The paper is generally clear, but Eq. (2) has an undefined symbol.
"""

REBUTTAL_DISPOSITIONS = {"R1.1": "C", "R1.2": "D", "R1.3": "B", "R2.1": "A", "R2.2": "C", "R2.3": "B"}

GOOD_RESPONSE = r"""# Response to Reviewers

**Paper**: Component-Aware Prompting for Few-Shot Anomaly Detection  **Venue / Submission**: ICLR 2027 Submission 1234

Dear Editor and Reviewers,

We thank all reviewers for their constructive feedback. We have added multi-seed results in the revised Table 2, clarified the difference from PromptAD in Section 2, and updated the caption of Figure 3.

---

## Reviewer 1 (Score: 5, Confidence: 4)

We appreciate the reviewer's recognition of the practical value of our approach.

### [R1.1] Seed variance

> The paper claims a general improvement over strong baselines, but Table 2 only reports a single seed. How large is the seed variance?

**Response**: We agree and have now run five seeds for all methods. The mean improvement on MVTec-AD is 1.4 points with a std of 0.3, and a paired t-test gives p < 0.01; the details are in Table 2 of Section 4.2.

**Change made**: We added five-seed mean +/- std and paired significance tests to Table 2 (Section 4.2, Page 6) and updated the claims in the Abstract accordingly.

### [R1.2] Difference from PromptAD

> The idea resembles PromptAD [X]. What is the essential difference beyond component grouping?

**Response**: We thank the reviewer for raising this. PromptAD learns a global prompt per class, whereas our method conditions the prompt on component-level normal references and adds a calibration loss. Section 2 (Page 3) now explains this distinction explicitly, and Table 3 compares both methods under the same backbone.

### [R1.3] Figure 3 readability

> Minor: Figure 3 is hard to read; the caption does not define error bars.

**Response**: We apologize for the unclear figure. We have enlarged the fonts and defined the error bars as 95% confidence intervals over five seeds.

**Change made**: We updated Figure 3 and its caption on Page 7, and moved the detailed results to Table 4 in Appendix B.

---

## Reviewer 2 (Score: 6, Confidence: 3)

We thank the reviewer for the careful reading and the constructive suggestions.

### [R2.1] Baseline tuning budget

> The baseline tuning budget is unclear (Section 4.1). Was the baseline tuned with the same budget?

**Response**: Yes. Both the proposed method and PromptAD were tuned with the same grid (learning rate and prompt length) and the same budget; Section 4.1 (Page 5) previously omitted this detail. We have now added the search space and the budget-matched scores in Table 2.

### [R2.2] Results on VisA

> Why not report results on VisA as well? Only MVTec-AD is shown in the main paper.

**Response**: We agree that VisA is an important benchmark. In the revision we added full VisA results in Table 5 (Section 4.3, Page 8). The average gain on VisA is 0.9 points over five seeds, which is smaller than on MVTec-AD, so we now report both and discuss the gap in Limitations.

**Change made**: We added Table 5 with VisA results in Section 4.3 (Page 8) and discussed the smaller gain in Section 5.

### [R2.3] Undefined symbol in Eq. (2)

> The paper is generally clear, but Eq. (2) has an undefined symbol.

**Response**: We thank the reviewer for catching this. The symbol lambda in Eq. (2) is the calibration temperature; we have added its definition and range in Section 3.2.

**Change made**: We defined lambda immediately after Eq. (2) in Section 3.2 (Page 4) and clarified its value range.

---

## Summary of Changes

| Comment | Location in Revision | Change |
|---|---|---|
| R1.1 | Section 4.2, Table 2, Page 6 | Added five-seed mean +/- std and significance tests |
| R1.3 | Figure 3, Page 7; Appendix B | Enlarged figure and defined error bars |
| R2.2 | Section 4.3, Table 5, Page 8 | Added VisA results and discussion |
| R2.3 | Section 3.2, Page 4 | Defined lambda in Eq. (2) |

We hope the revisions address all concerns.

Sincerely,
The Authors
"""

GOOD_CHANGE_LOG = """# Change Log

| Comment | Location | Change |
|---|---|---|
| R1.1 | Section 4.2, Table 2, Page 6 | Added five-seed mean +/- std and paired t-test |
| R1.3 | Figure 3, Page 7 | Enlarged figure, defined error bars |
| R2.2 | Section 4.3, Table 5, Page 8 | Added VisA results and discussion |
| R2.3 | Section 3.2, Page 4 | Defined lambda after Eq. (2) |
"""


class RebuttalTrackerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.reviews = cls.tmp / "reviews.md"
        cls.reviews.write_text(REVIEWS_TEXT, encoding="utf-8")
        cls.comments_path = cls.tmp / "comments.json"
        cls.checklist_path = cls.tmp / "checklist.md"
        cls.extract_proc = run(REBUTTAL, "extract", "--reviews", cls.reviews, "--output", cls.comments_path, "--checklist", cls.checklist_path)
        cls.data = json.loads(cls.comments_path.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _with_dispositions(self, dispositions=None, name="comments") -> Path:
        data = copy.deepcopy(self.data)
        assignments = dict(REBUTTAL_DISPOSITIONS if dispositions is None else dispositions)
        for comment in data["comments"]:
            comment["disposition"] = assignments.get(comment["id"], "")
            comment["severity"] = "Minor" if comment["id"].endswith(".3") else "Major"
            comment["type"] = "实验不足"
        path = self.tmp / f"{name}_{self._testMethodName}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _check(self, comments_path: Path, response: str, log: str | None = GOOD_CHANGE_LOG, *extra: str):
        resp_path = self.tmp / f"response_{self._testMethodName}.md"
        resp_path.write_text(response, encoding="utf-8")
        args: list[object] = ["check", "--comments", comments_path, "--response", resp_path, "--json"]
        if log is not None:
            log_path = self.tmp / f"log_{self._testMethodName}.md"
            log_path.write_text(log, encoding="utf-8")
            args += ["--log", log_path]
        args += list(extra)
        proc = run(REBUTTAL, *args)
        return proc, load_json(proc.stdout)

    def _codes(self, result: dict, kind: str = "errors") -> list[str]:
        return [item["code"] for item in result[kind]]

    def test_extract_reviewers_scores_meta_and_checklist(self):
        self.assertEqual(self.extract_proc.returncode, 0, self.extract_proc.stderr)
        self.assertEqual([r["id"] for r in self.data["reviewers"]], ["R1", "R2"])
        self.assertEqual([c["id"] for c in self.data["comments"]], ["R1.1", "R1.2", "R1.3", "R2.1", "R2.2", "R2.3"])
        self.assertEqual([r["score"] for r in self.data["reviewers"]], [5.0, 6.0])
        self.assertEqual([r["confidence"] for r in self.data["reviewers"]], [4.0, 3.0])
        self.assertEqual(self.data["counts"], {"reviewers": 2, "comments": 6, "by_reviewer": {"R1": 3, "R2": 3}})
        self.assertTrue(self.data["meta_review"].startswith("The paper proposes a component-aware prompt module"))
        self.assertNotIn("# Reviews for Submission", self.data["meta_review"])
        self.assertIn("Table 2 only reports a single seed", self.data["comments"][0]["quote"])
        self.assertIn("Eq. (2) has an undefined symbol", self.data["comments"][-1]["quote"])
        checklist = self.checklist_path.read_text(encoding="utf-8")
        self.assertIn("| R1.1 |", checklist)
        self.assertIn("| R2.3 |", checklist)

    def test_extract_bullets_fallback(self):
        src = self.tmp / "bullets.md"
        src.write_text("Reviewer 1\n- The baseline is too weak.\n- The writing is unclear in Section 3.\n", encoding="utf-8")
        out = self.tmp / "bullets.json"
        proc = run(REBUTTAL, "extract", "--reviews", src, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([c["id"] for c in data["comments"]], ["R1.1", "R1.2"])
        self.assertIn("baseline is too weak", data["comments"][0]["quote"])

    def test_skeleton_contains_all_ids_and_fails_unfilled_check(self):
        comments = self._with_dispositions({}, name="empty")
        skeleton = self.tmp / "skeleton.md"
        proc = run(REBUTTAL, "skeleton", "--comments", comments, "--output", skeleton, "--language", "en", "--title", "Demo Paper")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = skeleton.read_text(encoding="utf-8")
        for cid in REBUTTAL_DISPOSITIONS:
            self.assertIn(f"[{cid}]", text)
        self.assertIn("**Response**:", text)
        self.assertIn("Demo Paper", text)
        check_proc, result = self._check(comments, text)
        self.assertEqual(check_proc.returncode, 2)
        codes = self._codes(result)
        self.assertIn("disposition_missing", codes)
        self.assertIn("placeholder_found", codes)
        self.assertFalse(result["ok"])

    def test_good_response_passes_all_checks(self):
        comments = self._with_dispositions()
        proc, result = self._check(comments, GOOD_RESPONSE, GOOD_CHANGE_LOG, "--venue-limit", "2000")
        self.assertEqual(proc.returncode, 0, json.dumps(result, ensure_ascii=False, indent=2))
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        stats = result["stats"]
        self.assertEqual(stats["answered"], 6)
        self.assertEqual(stats["missing"], [])
        self.assertEqual(stats["dispositions"], {"A": 1, "B": 2, "C": 2, "D": 1})
        self.assertEqual(stats["pending_disposition"], [])
        self.assertTrue(stats["has_change_log"])
        self.assertGreater(stats["words"], 400)
        self.assertEqual(set(stats["per_reviewer_words"]), {"R1", "R2"})

    def test_missing_comment_is_reported(self):
        comments = self._with_dispositions()
        response = re.sub(r"### \[R2\.2\].*?(?=### \[R2\.3\])", "", GOOD_RESPONSE, flags=re.S)
        response = re.sub(r"\| R2\.2 \|[^\n]*\n", "", response)
        proc, result = self._check(comments, response, GOOD_CHANGE_LOG)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("comment_not_answered", self._codes(result))
        self.assertEqual(result["stats"]["missing"], ["R2.2"])
        self.assertEqual(result["stats"]["answered"], 5)
        messages = [e["message"] for e in result["errors"] if e["code"] == "comment_not_answered"]
        self.assertTrue(any("R2.2" in m for m in messages))

    def test_missing_change_log_entry_and_invalid_disposition(self):
        comments = self._with_dispositions()
        log = "\n".join(line for line in GOOD_CHANGE_LOG.splitlines() if "R2.2" not in line)
        proc, result = self._check(comments, GOOD_RESPONSE, log)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("change_log_missing", self._codes(result))
        self.assertTrue(any(e.get("code") == "change_log_missing" and "R2.2" in e["message"] for e in result["errors"]))
        bad = self._with_dispositions({**REBUTTAL_DISPOSITIONS, "R1.1": "E"}, name="baddisp")
        proc2, result2 = self._check(bad, GOOD_RESPONSE, GOOD_CHANGE_LOG)
        self.assertEqual(proc2.returncode, 2)
        self.assertIn("disposition_invalid", self._codes(result2))

    def test_b_class_requires_change_made(self):
        comments = self._with_dispositions()
        response = GOOD_RESPONSE.replace(
            "**Change made**: We updated Figure 3 and its caption on Page 7, and moved the detailed results to Table 4 in Appendix B.\n\n",
            "",
        )
        proc, result = self._check(comments, response, GOOD_CHANGE_LOG)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("change_made_missing", self._codes(result))
        self.assertTrue(any(e.get("code") == "change_made_missing" and "R1.3" in e["message"] for e in result["errors"]))

    def test_a_class_without_anchor_warns(self):
        comments = self._with_dispositions()
        response = GOOD_RESPONSE.replace(
            "**Response**: Yes. Both the proposed method and PromptAD were tuned with the same grid (learning rate and prompt length) and the same budget; Section 4.1 (Page 5) previously omitted this detail. We have now added the search space and the budget-matched scores in Table 2.",
            "**Response**: Yes, both methods were tuned with the same budget and grid.",
        )
        proc, result = self._check(comments, response, GOOD_CHANGE_LOG)
        self.assertEqual(proc.returncode, 0, result["errors"])
        self.assertIn("answer_anchor_missing", self._codes(result, "warnings"))

    def test_tone_accusation_and_placeholder_are_errors(self):
        comments = self._with_dispositions()
        response = GOOD_RESPONSE + "\nThe reviewer is wrong and obviously missed Section 2. TODO\n"
        proc, result = self._check(comments, response, GOOD_CHANGE_LOG)
        self.assertEqual(proc.returncode, 2)
        codes = self._codes(result)
        self.assertIn("tone_accusation", codes)
        self.assertIn("placeholder_found", codes)
        self.assertIn("tone_word", self._codes(result, "warnings"))

    def test_word_limit_is_enforced(self):
        comments = self._with_dispositions()
        proc, result = self._check(comments, GOOD_RESPONSE, GOOD_CHANGE_LOG, "--venue-limit", "100")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("over_word_limit", self._codes(result))
        self.assertEqual(result["stats"]["venue_limit"], 100)

    def test_help_exits_zero(self):
        for args in (("--help",), ("extract", "--help"), ("skeleton", "--help"), ("check", "--help")):
            proc = run(REBUTTAL, *args)
            self.assertEqual(proc.returncode, 0, proc.stderr)


# ===========================================================================
# reference-audit: reference_audit.py
# ===========================================================================
BIB_TEXT = r"""@article{smith2024demo,
  title = {Highly Accurate Protein Structure Prediction with AlphaFold},
  author = {Smith, John and Doe, Jane},
  year = {2021},
  journal = {Nature},
  volume = {596},
  number = {7873},
  pages = {583--589},
  doi = {https://doi.org/10.1038/s41586-021-03819-2}
}
@inproceedings{lee2025prompt,
  title = {Component-Aware Prompting for Few-Shot Anomaly Detection},
  author = {Lee, Min and Kim, Soo},
  year = {2025},
  booktitle = {Proceedings of ICLR},
  pages = {1--15}
}
@article{zh2024digital,
  title = {数字化学习资源对高校学生学习投入的影响},
  author = {张三 and 李四},
  year = {2024},
  journal = {现代教育技术},
  volume = {34},
  number = {2},
  pages = {45-53}
}
@phdthesis{wang2022thesis,
  title = {Research on Digital Learning Resources},
  author = {Wang, Fang},
  school = {Demo University},
  year = {2022}
}
@article{broken2023,
  title = {A Study of Something Important in Chinese Education},
  author = {Zhang, Wei},
  year = {2023},
  journal = {Journal of Demo},
  doi = {not-a-doi}
}
"""

DUP_BIB_TEXT = r"""@article{dupA,
  title = {A Study of Something Important in Chinese Education},
  author = {Zhang, Wei},
  year = {2023},
  journal = {Journal of Demo},
  doi = {10.1000/dup.1}
}
@article{dupB,
  title = {A study of something important in Chinese education},
  author = {Zhang, Wei},
  year = {2023},
  journal = {Journal of Demo},
  doi = {10.1000/dup.1}
}
@article{nearC,
  title = {A Study of Something Important in Chinese Education Systems},
  author = {Zhang, Wei},
  year = {2023},
  journal = {Journal of Demo},
  doi = {10.1000/near.2}
}
"""

LOOKUP_RESULTS = {
    "items": [
        {
            "id": "smith2024demo", "provider": "crossref",
            "locator": "https://api.crossref.org/works/10.1038/s41586-021-03819-2",
            "retrieved_at": "2026-12-24", "status": "ok",
            "candidates": [{
                "title": "Highly accurate protein structure prediction with AlphaFold",
                "authors": [{"family": "Smith", "given": "John"}, {"family": "Doe", "given": "Jane"}],
                "year": 2021, "venue": "Nature", "volume": "596", "issue": "7873", "pages": "583-589",
                "doi": "10.1038/s41586-021-03819-2", "type": "article",
            }],
        },
        {
            "id": "lee2025prompt", "provider": "openalex",
            "locator": "https://api.openalex.org/works?search=Component-Aware+Prompting",
            "retrieved_at": "2026-12-24", "status": "ok",
            "candidates": [{
                "title": "Component-Aware Prompting for Few-Shot Anomaly Detection",
                "authors": [{"family": "Lee", "given": "Min"}, {"family": "Kim", "given": "Soo"}],
                "year": 2025, "venue": "Proceedings of ICLR", "pages": "1-15",
                "doi": "10.48550/arXiv.2501.00001", "type": "conference",
            }],
        },
        {
            "id": "zh2024digital", "provider": "publisher",
            "locator": "https://journal.example.org/zh2024digital",
            "retrieved_at": "2026-12-24", "status": "ok",
            "candidates": [{
                "title": "数字化学习资源对高校学生学习投入的影响",
                "authors": [{"raw": "张三"}, {"raw": "李四"}],
                "year": 2024, "venue": "现代教育技术", "volume": "34", "issue": "2", "pages": "45-53",
                "type": "article",
            }],
        },
        {
            "id": "wang2022thesis", "provider": "crossref",
            "locator": "https://api.crossref.org/works?query.title=Research+on+Digital+Learning+Resources",
            "retrieved_at": "2026-12-24", "status": "not_found", "candidates": [],
        },
        {
            "id": "broken2023", "provider": "crossref",
            "locator": "https://api.crossref.org/works?query.title=A+Study+of+Something+Important",
            "retrieved_at": "2026-12-24", "status": "ok",
            "candidates": [{
                "title": "A Study of Something Important in Chinese Education",
                "authors": [{"family": "Zhang", "given": "Wei"}],
                "year": 2022, "venue": "Journal of Demo", "volume": "12", "issue": "3", "pages": "45-60",
                "doi": "10.9999/demo.2022.001", "type": "article",
            }],
        },
    ]
}


class ReferenceAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.bib = cls.tmp / "refs.bib"
        cls.bib.write_text(BIB_TEXT, encoding="utf-8")
        cls.normalized = cls.tmp / "refs.normalized.jsonl"
        cls.normalize_proc = run(AUDIT, "normalize", "--input", cls.bib, "--output", cls.normalized)
        cls.lookup = cls.tmp / "lookup-results.json"
        cls.lookup.write_text(json.dumps(LOOKUP_RESULTS, ensure_ascii=False, indent=2), encoding="utf-8")
        cls.verified = cls.tmp / "refs.verified.jsonl"
        cls.apply_proc = run(AUDIT, "apply-lookup", "--input", cls.normalized, "--lookup", cls.lookup, "--output", cls.verified)
        cls.records = read_jsonl(cls.normalized)
        cls.verified_records = {r["id"]: r for r in read_jsonl(cls.verified)}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_normalize_bib_fields_doi_and_language(self):
        self.assertEqual(self.normalize_proc.returncode, 0, self.normalize_proc.stderr)
        summary = load_json(self.normalize_proc.stdout)
        self.assertEqual(summary["records"], 5)
        self.assertEqual(summary["by_type"], {"article": 3, "conference": 1, "thesis": 1})
        self.assertEqual(summary["verification"], {"unresolved": 5})
        self.assertEqual(summary["records_with_warnings"], 1)
        self.assertEqual(summary["records_missing_fields"], 4)
        by_id = {r["id"]: r for r in self.records}
        smith = by_id["smith2024demo"]
        self.assertEqual(smith["doi"], "10.1038/s41586-021-03819-2")
        self.assertEqual(smith["pages"], "583-589")
        self.assertEqual(smith["type"], "article")
        self.assertEqual(smith["year"], 2021)
        self.assertEqual(smith["language"], "unknown")
        self.assertEqual(smith["verification"], "unresolved")
        self.assertEqual(smith["missing_fields"], [])
        self.assertEqual([a["family"] for a in smith["authors"]], ["Smith", "Doe"])
        self.assertEqual(smith["authors"][0]["raw"], "Smith, John")
        lee = by_id["lee2025prompt"]
        self.assertEqual(lee["type"], "conference")
        self.assertEqual(lee["venue"], "Proceedings of ICLR")
        self.assertEqual(lee["missing_fields"], ["doi"])
        zh = by_id["zh2024digital"]
        self.assertEqual(zh["language"], "zh")
        self.assertEqual([a["raw"] for a in zh["authors"]], ["张三", "李四"])
        self.assertTrue(all(a["family"] is None and a["given"] is None for a in zh["authors"]))
        self.assertEqual(zh["missing_fields"], ["doi"])
        broken = by_id["broken2023"]
        self.assertIsNone(broken["doi"])
        self.assertTrue(any(w.startswith("invalid_doi") for w in broken["warnings"]))
        self.assertIn("doi", broken["missing_fields"])

    def test_normalize_jsonl_downgrades_unverified_claim_and_reads_json_object(self):
        raw = self.tmp / "claim.jsonl"
        raw.write_text(json.dumps({
            "id": "claim-exact", "type": "article", "title": "A Complete Record",
            "authors": [{"raw": "Alice Smith"}], "year": 2020, "venue": "Journal A",
            "volume": "1", "issue": "2", "pages": "1-10", "doi": "10.1000/abc.1",
            "language": "en", "source_evidence": [], "verification": "exact", "missing_fields": [],
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        out = self.tmp / "claim.out.jsonl"
        proc = run(AUDIT, "normalize", "--input", raw, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        record = read_jsonl(out)[0]
        self.assertEqual(record["verification"], "unresolved")
        self.assertTrue(any(w.startswith("unverified_claim_downgraded") for w in record["warnings"]))
        verify_proc = run(AUDIT, "verify", "--input", out, "--json")
        self.assertEqual(verify_proc.returncode, 2)
        report = load_json(verify_proc.stdout)
        self.assertIn("unverified_verification", [f["issue"] for f in report["failures"]])
        obj = self.tmp / "refs-object.json"
        obj.write_text(json.dumps({"references": [{
            "id": "r1", "type": "article", "title": "Object Record", "authors": [{"raw": "A B"}],
            "year": 2019, "venue": "J", "language": "en", "verification": "unresolved", "missing_fields": ["doi"],
        }]}, ensure_ascii=False), encoding="utf-8")
        out_json = self.tmp / "object.out.json"
        proc2 = run(AUDIT, "normalize", "--input", obj, "--output", out_json)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        data = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertIsInstance(data, list)
        self.assertEqual(data[0]["id"], "r1")
        self.assertEqual(data[0]["missing_fields"], ["doi"])

    def test_verify_duplicates_and_near_duplicates(self):
        bib = self.tmp / "dup.bib"
        bib.write_text(DUP_BIB_TEXT, encoding="utf-8")
        norm = self.tmp / "dup.jsonl"
        self.assertEqual(run(AUDIT, "normalize", "--input", bib, "--output", norm).returncode, 0)
        report_path = self.tmp / "dup-report.json"
        proc = run(AUDIT, "verify", "--input", norm, "--output", report_path)
        self.assertEqual(proc.returncode, 2)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertFalse(report["ok"])
        issues = [f["issue"] for f in report["failures"]]
        self.assertIn("duplicate_doi", issues)
        self.assertIn("duplicate_title", issues)
        self.assertIn("near_duplicate", issues)
        self.assertIn("needs_review", issues)
        summary = report["summary"]
        self.assertEqual(len(summary["duplicate_doi_groups"]), 1)
        self.assertEqual(len(summary["duplicate_title_groups"]), 1)
        self.assertEqual(len(summary["near_duplicate_pairs"]), 2)
        near = [f for f in report["failures"] if f["issue"] == "near_duplicate"]
        self.assertEqual({f["id"] for f in near}, {"nearC"})
        self.assertTrue(all(f["other"] in ("dupA", "dupB") for f in near))
        dup_doi = [f for f in report["failures"] if f["issue"] == "duplicate_doi"]
        self.assertEqual(dup_doi[0]["id"], "dupB")
        self.assertEqual(dup_doi[0]["other"], "dupA")

    def test_verify_schema_and_recorded_conflict(self):
        invalid = self.tmp / "invalid.json"
        invalid.write_text(json.dumps([{
            "id": "", "type": "alien", "title": None, "authors": [], "language": "xx",
            "verification": "valid", "missing_fields": [],
        }]), encoding="utf-8")
        proc = run(AUDIT, "verify", "--input", invalid, "--json")
        self.assertEqual(proc.returncode, 2)
        report = load_json(proc.stdout)
        schema = [f for f in report["failures"] if f["issue"] == "schema"]
        self.assertTrue(schema)
        self.assertTrue(any(f.get("field") == "id" for f in schema))
        self.assertTrue(any(f.get("field") == "type" for f in schema))
        self.assertTrue(any(f.get("field") == "verification" for f in schema))
        conflict_record = self.tmp / "conflict.json"
        conflict_record.write_text(json.dumps([{
            "id": "c1", "type": "article", "title": "Conflict Record",
            "authors": [{"raw": "A B"}], "year": 2020, "venue": "J", "doi": "10.1000/c1",
            "language": "en", "verification": "unresolved", "missing_fields": [],
            "conflicts": [{"field": "year", "existing": 2020, "incoming": 2021, "provider": "crossref"}],
            "source_evidence": [],
        }], ensure_ascii=False), encoding="utf-8")
        proc2 = run(AUDIT, "verify", "--input", conflict_record, "--json")
        self.assertEqual(proc2.returncode, 2)
        report2 = load_json(proc2.stdout)
        issues2 = [f["issue"] for f in report2["failures"]]
        self.assertIn("recorded_conflict", issues2)
        self.assertIn("needs_review", issues2)

    def test_lookup_plan_generates_doi_and_title_queries(self):
        plan_path = self.tmp / "plan.json"
        proc = run(AUDIT, "lookup-plan", "--input", self.normalized, "--output", plan_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        self.assertEqual(plan["count"], 5)
        self.assertIn("lookup_results_format", plan)
        self.assertIn("authorization_notice", plan)
        tasks = {t["id"]: t for t in plan["tasks"]}
        smith = tasks["smith2024demo"]
        kinds = {q["kind"] for q in smith["queries"]}
        self.assertIn("doi-crossref", kinds)
        self.assertIn("doi-resolver", kinds)
        urls = " ".join(q["url"] for q in smith["queries"])
        self.assertIn("api.crossref.org/works/10.1038%2Fs41586-021-03819-2", urls)
        self.assertIn("https://doi.org/10.1038/s41586-021-03819-2", urls)
        lee = tasks["lee2025prompt"]
        lee_kinds = {q["kind"] for q in lee["queries"]}
        self.assertIn("title-crossref", lee_kinds)
        self.assertIn("title-openalex", lee_kinds)
        self.assertNotIn("doi-crossref", lee_kinds)
        lee_urls = " ".join(q["url"] for q in lee["queries"])
        self.assertIn("query.title=Component-Aware", lee_urls)
        self.assertIn("query.author=Lee", lee_urls)

    def test_apply_lookup_merges_only_missing_and_records_evidence(self):
        self.assertEqual(self.apply_proc.returncode, 0, self.apply_proc.stderr)
        summary = load_json(self.apply_proc.stdout)
        self.assertEqual(summary["records"], 5)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["outcomes"], {"conflict": 1, "corroborated": 2, "exact": 1, "lookup_not_found": 1})
        self.assertEqual(summary["verification"], {"conflict": 1, "corroborated": 2, "exact": 1, "unresolved": 1})
        smith = self.verified_records["smith2024demo"]
        self.assertEqual(smith["verification"], "exact")
        self.assertEqual(smith["conflicts"], [])
        self.assertEqual(smith["missing_fields"], [])
        evidence = smith["source_evidence"][-1]
        self.assertEqual(evidence["provider"], "crossref")
        self.assertIn("api.crossref.org/works/10.1038", evidence["locator"])
        self.assertEqual(evidence["retrieved_at"], "2026-12-24")
        self.assertGreaterEqual(evidence["match_score"], 0.9)
        lee = self.verified_records["lee2025prompt"]
        self.assertEqual(lee["verification"], "corroborated")
        self.assertEqual(lee["doi"], "10.48550/arxiv.2501.00001")
        self.assertEqual(lee["missing_fields"], [])
        zh = self.verified_records["zh2024digital"]
        self.assertEqual(zh["verification"], "corroborated")
        self.assertEqual(zh["missing_fields"], ["doi"])
        self.assertEqual(zh["source_evidence"][-1]["provider"], "publisher")
        wang = self.verified_records["wang2022thesis"]
        self.assertEqual(wang["verification"], "unresolved")
        self.assertEqual(wang["conflicts"], [])
        self.assertIn("lookup_not_found", wang["warnings"])
        broken = self.verified_records["broken2023"]
        self.assertEqual(broken["verification"], "conflict")
        self.assertEqual(broken["conflicts"][0]["field"], "year")
        self.assertEqual(broken["conflicts"][0]["existing"], 2023)
        self.assertEqual(broken["conflicts"][0]["incoming"], 2022)
        self.assertEqual(broken["doi"], "10.9999/demo.2022.001")
        self.assertTrue(any(w.startswith("invalid_doi") for w in broken["warnings"]))

    def test_verify_after_lookup_flags_only_remaining_problems(self):
        report_path = self.tmp / "verify-after.json"
        proc = run(AUDIT, "verify", "--input", self.verified, "--output", report_path)
        self.assertEqual(proc.returncode, 2)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        failures = report["failures"]
        ids = {f["id"] for f in failures}
        self.assertNotIn("smith2024demo", ids)
        self.assertNotIn("lee2025prompt", ids)
        self.assertIn("zh2024digital", ids)
        self.assertIn("wang2022thesis", ids)
        self.assertIn("broken2023", ids)
        zh_issues = {f["issue"] for f in failures if f["id"] == "zh2024digital"}
        self.assertIn("missing_fields", zh_issues)
        wang_issues = {f["issue"] for f in failures if f["id"] == "wang2022thesis"}
        self.assertIn("needs_review", wang_issues)
        broken_issues = {f["issue"] for f in failures if f["id"] == "broken2023"}
        self.assertIn("recorded_conflict", broken_issues)
        self.assertIn("invalid_doi", broken_issues)
        self.assertEqual(report["summary"]["verification"], {"conflict": 1, "corroborated": 2, "exact": 1, "unresolved": 1})

    def test_apply_lookup_pending_and_unknown_ids(self):
        partial_lookup = {"items": LOOKUP_RESULTS["items"][:1] + [{
            "id": "ghost-record", "provider": "crossref", "locator": "x", "status": "not_found", "candidates": [],
        }]}
        lookup_path = self.tmp / "lookup-partial.json"
        lookup_path.write_text(json.dumps(partial_lookup, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "refs.partial.jsonl"
        proc = run(AUDIT, "apply-lookup", "--input", self.normalized, "--lookup", lookup_path, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = load_json(proc.stdout)
        self.assertEqual(summary["pending"], 4)
        self.assertEqual(summary["looked_up"], 1)
        self.assertEqual(summary["unknown_lookup_ids"], ["ghost-record"])
        records = {r["id"]: r for r in read_jsonl(out)}
        self.assertEqual(records["smith2024demo"]["verification"], "exact")
        self.assertIn("lookup_missing", records["lee2025prompt"]["warnings"])
        self.assertEqual(records["wang2022thesis"]["verification"], "unresolved")

    def test_apply_lookup_doi_title_mismatch_is_conflict(self):
        lookup = {"items": [{
            "id": "smith2024demo", "provider": "crossref",
            "locator": "https://api.crossref.org/works/10.1038/s41586-021-03819-2",
            "retrieved_at": "2026-12-24", "status": "ok",
            "candidates": [{
                "title": "A Completely Different Paper About Databases", "authors": [{"family": "Other", "given": "Person"}],
                "year": 2021, "venue": "Nature", "doi": "10.1038/s41586-021-03819-2",
            }],
        }]}
        lookup_path = self.tmp / "lookup-mismatch.json"
        lookup_path.write_text(json.dumps(lookup, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "refs.mismatch.jsonl"
        proc = run(AUDIT, "apply-lookup", "--input", self.normalized, "--lookup", lookup_path, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = load_json(proc.stdout)
        self.assertEqual(summary["outcomes"], {"conflict": 1})
        self.assertEqual(summary["pending"], 4)
        record = {r["id"]: r for r in read_jsonl(out)}["smith2024demo"]
        self.assertEqual(record["verification"], "conflict")
        self.assertTrue(any(c["field"] == "title" for c in record["conflicts"]))
        self.assertEqual(record["volume"], "596")

    def test_render_draft_only_and_needs_review(self):
        draft = self.tmp / "draft.md"
        proc = run(AUDIT, "render", "--input", self.verified, "--style", "apa-article-draft", "--output", draft)
        self.assertEqual(proc.returncode, 2)
        summary = load_json(proc.stdout)
        self.assertTrue(summary["draft_only"])
        self.assertIn("lee2025prompt", summary["unsupported_type_ids"])
        self.assertIn("wang2022thesis", summary["unsupported_type_ids"])
        self.assertIn("zh2024digital", summary["needs_review_ids"])
        self.assertIn("broken2023", summary["needs_review_ids"])
        self.assertNotIn("smith2024demo", summary["needs_review_ids"])
        text = draft.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("<!-- DRAFT ONLY:"))
        self.assertIn("Smith, J. & Doe, J. (2021).", text)
        self.assertIn("https://doi.org/10.1038/s41586-021-03819-2", text)
        self.assertIn("[需样式引擎]", text)
        clean = self.tmp / "clean.jsonl"
        clean.write_text(json.dumps({
            "id": "clean-1", "type": "article", "title": "A Complete Record",
            "authors": [{"family": "Smith", "given": "John", "raw": "John Smith"}, {"family": "Doe", "given": "Jane", "raw": "Jane Doe"}],
            "year": 2020, "venue": "Journal A", "volume": "1", "issue": "2", "pages": "1-10",
            "doi": "10.1000/abc.1", "url": None, "language": "en",
            "source_evidence": [{"provider": "crossref", "locator": "https://api.crossref.org/works/10.1000/abc.1"}],
            "verification": "exact", "missing_fields": [], "conflicts": [], "warnings": [],
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        draft2 = self.tmp / "draft-clean.md"
        proc2 = run(AUDIT, "render", "--input", clean, "--style", "gbt-article-draft", "--output", draft2)
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        clean_text = draft2.read_text(encoding="utf-8")
        self.assertIn("SMITH J", clean_text)
        self.assertIn("DOI: 10.1000/abc.1", clean_text)

    def test_cite_check_latex(self):
        bib = self.tmp / "cite.bib"
        bib.write_text(r"""@article{smith2024demo, title={A}, author={Smith, John}, year={2021}, journal={Nature}}
@article{lee2025prompt, title={B}, author={Lee, Min}, year={2025}, journal={ICLR}}
@phdthesis{wang2022thesis, title={C}, author={Wang, Fang}, year={2022}, school={Demo Univ}}
@article{unused2020, title={D}, author={Doe, Jane}, year={2020}, journal={J}}
""", encoding="utf-8")
        tex = self.tmp / "paper.tex"
        tex.write_text(r"""\section{Introduction}
Prior work~\cite{smith2024demo, lee2025prompt} shows this. See also \citep[Sec.~2]{wang2022thesis}.
A commented citation is ignored. % \cite{ghost2021}
Another one: \cite{unknown2026}.
""", encoding="utf-8")
        out = self.tmp / "cite-latex.json"
        proc = run(AUDIT, "cite-check", "--manuscript", tex, "--bibliography", bib, "--output", out)
        self.assertEqual(proc.returncode, 2)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "latex")
        self.assertFalse(report["ok"])
        self.assertEqual(sorted(report["undefined"]), ["unknown2026"])
        self.assertEqual(report["uncited"], ["unused2020"])
        self.assertEqual(sorted(report["cited"]), ["lee2025prompt", "smith2024demo", "unknown2026", "wang2022thesis"])
        self.assertNotIn("ghost2021", report["cited"])
        self.assertEqual(report["cited"]["smith2024demo"]["count"], 1)
        self.assertEqual(report["cited"]["wang2022thesis"]["lines"], [2])
        self.assertEqual(report["summary"]["bibliography_entries"], 4)
        tex2 = self.tmp / "paper-clean.tex"
        tex2.write_text(r"""\section{Introduction}
All works are cited here~\cite{smith2024demo, lee2025prompt, wang2022thesis, unused2020}.
""", encoding="utf-8")
        proc2 = run(AUDIT, "cite-check", "--manuscript", tex2, "--bibliography", bib)
        self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
        self.assertIn("[OK]", proc2.stdout)
        tex3 = self.tmp / "inlinebib.tex"
        tex3.write_text(r"""\section{Intro}
See \cite{alpha, beta}.
\begin{thebibliography}{9}
\bibitem{alpha} A.
\bibitem{beta} B.
\end{thebibliography}
""", encoding="utf-8")
        proc3 = run(AUDIT, "cite-check", "--manuscript", tex3)
        self.assertEqual(proc3.returncode, 0, proc3.stdout + proc3.stderr)

    def test_cite_check_numeric(self):
        tick = chr(96)
        md = self.tmp / "paper.md"
        md.write_text(
            "# Paper\n\n"
            "Recent work [1] and [2-3] shows this; also see [2, 4].\n"
            "A markdown link [1](https://example.com) should not count. Footnote [^1].\n"
            "Inline code " + tick + "[9]" + tick + " should not count either.\n\n"
            "## References\n\n"
            "[1] Smith. A.\n[2] Lee. B.\n[3] Wang. C.\n[4] Unused. D.\n",
            encoding="utf-8",
        )
        out = self.tmp / "cite-numeric.json"
        proc = run(AUDIT, "cite-check", "--manuscript", md, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "numeric")
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"]["unique_cited"], 4)
        self.assertEqual(report["summary"]["total_citation_mentions"], 5)
        self.assertEqual(report["cited"]["1"]["count"], 1)
        self.assertEqual(report["cited"]["2"]["count"], 2)
        self.assertEqual(report["undefined"], [])
        self.assertEqual(report["uncited"], [])
        md_bad = self.tmp / "paper-bad.md"
        md_bad.write_text("""# Paper

See [1] and [5].

## References

[1] Smith. A.
[2] Lee. B.
[3] Wang. C.
[4] Unused. D.
""", encoding="utf-8")
        out2 = self.tmp / "cite-numeric-bad.json"
        proc2 = run(AUDIT, "cite-check", "--manuscript", md_bad, "--output", out2)
        self.assertEqual(proc2.returncode, 2)
        report2 = json.loads(out2.read_text(encoding="utf-8"))
        self.assertEqual(report2["undefined"], [5])
        self.assertEqual(report2["uncited"], [2, 3, 4])

    def test_cite_check_pandoc(self):
        bib = self.tmp / "pandoc.bib"
        bib.write_text(r"""@article{smith2024demo, title={A}, author={Smith, John}, year={2021}, journal={Nature}}
@article{lee2025prompt, title={B}, author={Lee, Min}, year={2025}, journal={ICLR}}
@phdthesis{wang2022thesis, title={C}, author={Wang, Fang}, year={2022}, school={Demo Univ}}
@article{unused2020, title={D}, author={Doe, Jane}, year={2020}, journal={J}}
""", encoding="utf-8")
        md = self.tmp / "pandoc.md"
        md.write_text("""# Paper

We cite [@smith2024demo; @lee2025prompt] and [see @unused2020, p. 3].
A trailing period after the key [@smith2024demo.] must not become part of the key.
This @notincited is outside brackets and should be ignored.
""", encoding="utf-8")
        out = self.tmp / "cite-pandoc.json"
        proc = run(AUDIT, "cite-check", "--manuscript", md, "--bibliography", bib, "--output", out)
        self.assertEqual(proc.returncode, 2)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "pandoc")
        self.assertEqual(sorted(report["cited"]), ["lee2025prompt", "smith2024demo", "unused2020"])
        self.assertEqual(report["cited"]["smith2024demo"]["count"], 2)
        self.assertEqual(report["uncited"], ["wang2022thesis"])
        self.assertEqual(report["undefined"], [])

    def test_shipped_sample_and_help(self):
        sample = SKILLS / "reference-audit" / "assets" / "sample-references.jsonl"
        out = self.tmp / "sample.normalized.jsonl"
        proc = run(AUDIT, "normalize", "--input", sample, "--output", out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = load_json(proc.stdout)
        self.assertEqual(summary["records"], 4)
        self.assertEqual(summary["records_missing_fields"], 3)
        for args in (("--help",), ("normalize", "--help"), ("verify", "--help"), ("lookup-plan", "--help"),
                     ("apply-lookup", "--help"), ("render", "--help"), ("cite-check", "--help")):
            p = run(AUDIT, *args)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_missing_input_is_readable_error(self):
        proc = run(AUDIT, "normalize", "--input", self.tmp / "does-not-exist.bib", "--output", self.tmp / "x.jsonl")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("reference-audit:", proc.stderr)
        self.assertIn("无法读取", proc.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""paper-reader 技能回归测试（离线）。

覆盖：
  - parse_pdf.py：多页 PDF 的页码/章节/题注/References 抽取；粘贴文本无页码；空白页 PDF 拒绝；缓存复用；DOCX（可选）
  - verify_provenance.py：页码级证据匹配、错页 found_pages、编造数字移除、中文改写锚点、
    缺页码/越界、真实 in-place 删除与 provenance_map 对齐、二次核验通过、--fail-on-high
  - render_report.py：HTML/Markdown 内容、页码徽标、导航锚点、转义、降级 banner、无未替换占位符
  - calibrate.py：默认交付门槛 pass、收紧门槛 fail、--summary
  - fetch_arxiv_tex.py：ID 归一化、本地 tar 解包、路径穿越拒绝

运行：
  python3 -m unittest discover -s test/skills-harness -p 'paper_reader_test.py' -v
"""
from __future__ import annotations

import copy
import gzip
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # 导入技能脚本时不在技能目录生成 __pycache__

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills" / "paper-reader"
SCRIPTS = SKILL_DIR / "scripts"
ASSETS = SKILL_DIR / "assets"
TEMPLATE = ASSETS / "report-template.html"

try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except Exception:  # noqa: BLE001
    HAVE_PYPDF = False

try:
    import docx as _docx  # noqa: F401
    HAVE_DOCX = True
except Exception:  # noqa: BLE001
    HAVE_DOCX = False


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_script(script: Path, args: list[str], cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd),
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_env(),
        timeout=120,
    )


def build_text_pdf(path: Path, pages: list[list[str]]) -> None:
    """用 pypdf 生成真实的文本层多页 PDF（Helvetica，ASCII 文本，自动折行）。"""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    for lines in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        parts: list[str] = []
        y = 740
        for line in lines:
            wrapped = textwrap.wrap(line, width=86, break_long_words=False, break_on_hyphens=False) or [""]
            for seg in wrapped:
                esc = seg.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                parts.append("BT /F1 10 Tf 54 %d Td (%s) Tj ET" % (y, esc))
                y -= 14
            y -= 4
        stream = DecodedStreamObject()
        stream.set_data("\n".join(parts).encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    with open(path, "wb") as f:
        writer.write(f)


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SELF_PAGES = [
    [
        "Self-Instruct: Aligning Language Models with Self-Generated Instructions",
        "arXiv:2212.10560v1 [cs.CL] 20 Dec 2022",
        "1 Introduction",
        "Large language models need instruction data. Self-Instruct bootstraps 175 seed tasks into 52K instructions.",
        "We present a pipeline that filters low quality samples before instruction tuning.",
    ],
    [
        "2 Related Work",
        "Instruction tuning has been studied before. Prior work relies on human-written instructions.",
        "3 Method",
        "We start from 175 seed tasks and generate 52K instructions with GPT-3.",
        "A filtering step removes low quality data before fine-tuning.",
    ],
    [
        "4 Experiments",
        "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
        "Table 1: Main results on SuperNI.",
        "We evaluate on 3 model sizes.",
    ],
    [
        "5 Limitations",
        "Experiments cover 3 model sizes only.",
        "References",
        "[1] Smith, J. (2022). A survey of instruction tuning. arXiv.",
        "[2] Doe, A. (2023). Bootstrapping data. NeurIPS.",
    ],
]

LIMA_PAGES = [
    [
        "LIMA: Less Is More for Alignment",
        "1 Introduction",
        "Large language models are trained in two stages.",
        "LIMA fine-tunes a pretrained model with 1,000 curated examples.",
    ],
    [
        "3 Method",
        "We curate 1,000 examples and fine-tune LLaMA 65B.",
        "No reinforcement learning is used in LIMA.",
    ],
    [
        "4 Results",
        "LIMA achieves 43% win rate against the baseline.",
    ],
]


@unittest.skipUnless(HAVE_PYPDF, "pypdf is required for PDF fixtures")
class PaperReaderTestBase(unittest.TestCase):
    tmp: Path
    self_json: Path
    lima_json: Path
    self_data: dict
    lima_data: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="paper_reader_test_"))
        papers_dir = cls.tmp / "fixture" / "papers"
        papers_dir.mkdir(parents=True, exist_ok=True)
        self_pdf = cls.tmp / "fixture" / "self-instruct.pdf"
        lima_pdf = cls.tmp / "fixture" / "lima.pdf"
        build_text_pdf(self_pdf, SELF_PAGES)
        build_text_pdf(lima_pdf, LIMA_PAGES)
        r1 = run_script(
            SCRIPTS / "parse_pdf.py",
            ["--input", str(self_pdf), "--label", "self-instruct", "--out", "papers/self-instruct.json", "--pretty"],
            cwd=cls.tmp / "fixture",
        )
        assert r1.returncode == 0, r1.stderr
        r2 = run_script(
            SCRIPTS / "parse_pdf.py",
            ["--input", str(lima_pdf), "--label", "lima", "--out", "papers/lima.json", "--pretty"],
            cwd=cls.tmp / "fixture",
        )
        assert r2.returncode == 0, r2.stderr
        cls.self_json = papers_dir / "self-instruct.json"
        cls.lima_json = papers_dir / "lima.json"
        cls.self_data = json.loads(cls.self_json.read_text(encoding="utf-8"))
        cls.lima_data = json.loads(cls.lima_json.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def workdir(self) -> Path:
        d = self.tmp / f"case_{self._testMethodName}"
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        return d

    # ---------- fixture builders ----------

    def _paper_entry(self, parsed: dict, label: str, source_pdf: str) -> dict:
        meta = parsed["meta"]
        return {
            "label": label,
            "title": meta.get("title"),
            "authors": meta.get("authors") or [],
            "year": meta.get("year"),
            "venue": None,
            "total_pages": meta.get("total_pages"),
            "paginated": meta.get("paginated", True),
            "source_path": source_pdf,
        }

    def build_base_result(self) -> dict:
        self_paper = self._paper_entry(self.self_data, "self-instruct", "fixture/self-instruct.pdf")
        lima_paper = self._paper_entry(self.lima_data, "lima", "fixture/lima.pdf")
        self_paper.update(
            {
                "summary_card": {
                    "research_question": "如何用 Self-Instruct 自举生成 52K 指令？",
                    "method": "从 175 seed tasks 出发，用 GPT-3 生成 52K instructions，并过滤低质量数据。",
                    "dataset": "数据集为 52K instructions，由 GPT-3 生成。",
                    "key_results": [
                        "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
                        "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
                        "Fabricated claim achieves 99.9 accuracy on ImageNet.",
                        "在 SuperNI 上达到 46.8 ROUGE-L，比基线高 3.2 分。",
                        "We evaluate on 3 model sizes.",
                    ],
                    "contributions": "提出 Self-Instruct：从 175 seed tasks 自举生成指令数据。",
                    "limitations": "Experiments cover 3 model sizes only.",
                    "method_formula": "175 seed tasks -> GPT-3 bootstrap -> filter -> 52K instructions",
                    "one_line_plain": "让模型自己出题自己答，过滤后拿来微调",
                    "provenance_map": {
                        "research_question": {"page": 1, "section": "1 Introduction"},
                        "method": {"page": 2, "section": "3 Method"},
                        "dataset": {"page": 2, "section": "3 Method"},
                        "key_results": [
                            {"page": 3, "section": "4 Experiments"},
                            {"page": 2, "section": "3 Method"},
                            {"page": 3, "section": "4 Experiments"},
                            {"page": 3, "section": "4 Experiments"},
                            {},
                        ],
                        "contributions": {"page": 1, "section": "1 Introduction"},
                        "limitations": {"page": 4, "section": "5 Limitations"},
                        "method_formula": {"aggregate_pages": [1, 2], "section": "3 Method"},
                        "one_line_plain": {"page": 1, "section": "1 Introduction"},
                    },
                },
                "recommended_questions": [
                    {"q": "52K 指令如何过滤？", "why": "判断数据构造流程可复用性的关键细节"},
                    {"q": "<script>alert(1)</script>", "why": "验证 HTML 转义"},
                ],
                "connection_points": [
                    {
                        "type": "methodology_reusable",
                        "insight": "自举 + 过滤的数据构造流程可用于你的指令微调数据管线。",
                        "evidence_pages": [2, 3],
                        "relevance_score": 0.86,
                        "user_notes_placeholder": "",
                    },
                    {
                        "type": "baseline_reference",
                        "insight": "SuperNI 结果可作为后续实验的参照。",
                        "evidence_pages": [99],
                        "relevance_score": 0.5,
                        "user_notes_placeholder": "",
                    },
                ],
                "deep_dive_answers": [
                    {
                        "question": "过滤是怎么做的？",
                        "answer": "原文只说明会过滤低质量数据，没有给出完整过滤规则。",
                        "original_excerpts": [
                            {"text": "A filtering step removes low quality data before fine-tuning.", "page": 2, "section": "3 Method"},
                            {"text": "A filtering step removes low quality data before fine-tuning.", "page": 3, "section": "4 Experiments"},
                            {"text": "We use a secret 99.99 score for filtering.", "page": 2, "section": "3 Method"},
                        ],
                        "critical_analysis": {
                            "agree_with": ["数据质量过滤的方向合理。"],
                            "question": ["过滤标准和人工校验比例未量化。"],
                            "complement": ["可结合你方向的数据清洗规则做消融。"],
                        },
                    }
                ],
                "peer_review": {
                    "verdict": "weak_accept",
                    "one_line": "问题重要、流程清晰，但实验覆盖与过滤细节不足。",
                    "dimensions": [
                        {"dimension": "研究问题与新颖性", "score": 4, "comment": "自举指令数据的视角清晰。"},
                        {"dimension": "方法与技术质量", "score": 3, "comment": "流程简单有效，过滤细节偏少。"},
                        {"dimension": "实验与证据充分性", "score": 3, "comment": "只覆盖 3 个模型规模。"},
                        {"dimension": "表述与可复现性", "score": 3, "comment": "超参与过滤标准需补充。"},
                        {"dimension": "影响与价值", "score": 4, "comment": "对后续指令微调数据工作有启发。"},
                    ],
                    "major_concerns": ["过滤标准缺少量化描述。"],
                    "questions_to_authors": ["52K 指令中人工校验的比例是多少？"],
                },
                "references": self.self_data.get("references") or [],
                "references_meta": self.self_data.get("references_meta") or {},
            }
        )
        lima_paper.update(
            {
                "summary_card": {
                    "research_question": "LIMA 如何用 1,000 条精选样例实现对齐？",
                    "method": "We curate 1,000 examples and fine-tune LLaMA 65B.",
                    "dataset": "1,000 examples",
                    "key_results": ["LIMA achieves 43% win rate against the baseline."],
                    "contributions": "提出仅用 1,000 条精选样例微调 LLaMA 65B 的对齐方法。",
                    "limitations": "No reinforcement learning is used in LIMA.",
                    "provenance_map": {
                        "research_question": {"page": 1, "section": "1 Introduction"},
                        "method": {"page": 2, "section": "3 Method"},
                        "dataset": {"page": 2, "section": "3 Method"},
                        "key_results": [{"page": 3, "section": "4 Results"}],
                        "contributions": {"page": 2, "section": "3 Method"},
                        "limitations": {"page": 2, "section": "3 Method"},
                    },
                },
                "recommended_questions": [{"q": "1,000 examples 是如何挑选的？", "why": "决定方法可复现性"}],
                "deep_dive_answers": [
                    {
                        "question": "LIMA 用了强化学习吗？",
                        "answer": "没有，原文明确说明未使用 reinforcement learning。",
                        "original_excerpts": [
                            {"text": "No reinforcement learning is used in LIMA.", "page": 2, "section": "3 Method"}
                        ],
                        "critical_analysis": {"agree_with": ["结论与原文一致。"], "question": [], "complement": []},
                    }
                ],
                "references": self.lima_data.get("references") or [],
                "references_meta": self.lima_data.get("references_meta") or {},
            }
        )
        return {
            "schema_version": "paper-reader/2.0",
            "meta": {
                "mode": "compare",
                "depth_used": ["skim", "guided", "deep", "compare"],
                "language": "zh",
                "generated_at": "2026-12-24T20:00:00+09:00",
                "skill_version": "2.0.0",
            },
            "tldr": "Self-Instruct 用自举指令数据提升指令跟随；LIMA 证明少量精选数据也能有效对齐。",
            "papers": [self_paper, lima_paper],
            "comparison": {
                "papers_labels": ["self-instruct", "lima"],
                "dimensions": ["method", "data", "results"],
                "table": [
                    {
                        "dimension": "method",
                        "rows": {
                            "self-instruct": {
                                "content": "从 175 seed tasks 用 GPT-3 生成 52K instructions。",
                                "provenance": {"page": 2, "section": "3 Method"},
                            },
                            "lima": {
                                "content": "We curate 1,000 examples and fine-tune LLaMA 65B.",
                                "provenance": {"page": 2, "section": "3 Method"},
                            },
                        },
                    },
                    {
                        "dimension": "results",
                        "rows": {
                            "self-instruct": {
                                "content": "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
                                "provenance": {"page": 3, "section": "4 Experiments"},
                            },
                            "lima": {
                                "content": "LIMA achieves 99% win rate against the baseline.",
                                "provenance": {"page": 3, "section": "4 Results"},
                            },
                        },
                    },
                ],
                "differences_narrative": [
                    {
                        "theme": "数据来源与规模",
                        "summary": "Self-Instruct 自举生成 52K 指令，LIMA 只精选 1,000 条人工样例。",
                        "cite": {"self-instruct": [2], "lima": [2]},
                    },
                    {
                        "theme": "监督信号",
                        "summary": "LIMA 不使用强化学习；Self-Instruct 的重点在数据构造流程。",
                        "cite": {"self-instruct": [1], "lima": [2]},
                    },
                ],
                "cross_paper_answer": {
                    "question": "两篇论文各自的核心结果是什么？",
                    "answer": "Self-Instruct 用自举指令数据提升指令跟随；LIMA 用 1,000 条精选样例取得 43% 的胜率。",
                    "per_paper_evidence": {
                        "self-instruct": [
                            {
                                "excerpt": "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
                                "page": 3,
                                "section": "4 Experiments",
                            }
                        ],
                        "lima": [
                            {
                                "excerpt": "We use 100,000 human-written demonstrations.",
                                "page": 3,
                                "section": "4 Results",
                            }
                        ],
                    },
                },
                "key_takeaways_for_user_direction": [
                    "若你的方向是指令数据构造，可借鉴自举 + 过滤流程；若算力有限，优先验证少量高质量样例。"
                ],
                "synthesis_block": {
                    "research_lineage": "指令微调数据从大规模自举生成走向小规模高质量精选。",
                    "method_evolution": [
                        {
                            "label": "S1",
                            "year": 2022,
                            "stage": "自举指令数据",
                            "key_move": "175 seed tasks -> GPT-3 生成 -> 过滤 -> 52K",
                            "rationale": "缓解人工标注指令数据成本高的问题。",
                        }
                    ],
                    "key_disagreements": [
                        {
                            "topic": "数据规模 vs 数据质量",
                            "positions": {"self-instruct": "规模优先，自举 52K", "lima": "质量优先，只选 1,000"},
                            "evidence_pages": {"self-instruct": 2, "lima": 2},
                        }
                    ],
                    "consensus": ["指令数据的质量与多样性都会影响对齐效果。"],
                    "open_questions": ["大规模自举数据与少量精选数据的最优组合是什么？"],
                },
            },
            "warnings": [
                {
                    "level": "info",
                    "code": "HEURISTIC_METADATA",
                    "message": "标题/作者/年份/References 为启发式抽取，请人工核对，不作为引用依据。",
                }
            ],
        }


# ============================================================
# 1. parse_pdf.py
# ============================================================


@unittest.skipUnless(HAVE_PYPDF, "pypdf is required for PDF fixtures")
class TestParsePdf(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="paper_reader_parse_"))
        cls.pdf = cls.tmp / "self-instruct.pdf"
        build_text_pdf(cls.pdf, SELF_PAGES)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pdf_structure_pages_sections_refs(self) -> None:
        out = self.tmp / "out" / "paper.json"
        r = run_script(
            SCRIPTS / "parse_pdf.py",
            ["--input", str(self.pdf), "--label", "self-instruct", "--out", str(out), "--pretty"],
            cwd=self.tmp,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["parse_version"], "2.0.0")
        meta = data["meta"]
        self.assertEqual(meta["label"], "self-instruct")
        self.assertEqual(meta["total_pages"], 4)
        self.assertTrue(meta["paginated"])
        self.assertEqual(meta["source_type"], "pdf_path")
        self.assertIn("Self-Instruct", meta["title"])
        self.assertEqual(meta["year"], 2022)
        self.assertEqual(meta["empty_pages"], [])

        titles = [s["title"] for s in data["sections"]]
        for expected in ["1 Introduction", "2 Related Work", "3 Method", "4 Experiments", "5 Limitations", "References"]:
            self.assertIn(expected, titles, titles)
        for s in data["sections"]:
            self.assertIsInstance(s["first_page"], int)
            self.assertGreaterEqual(s["last_page"], s["first_page"])
        intro = next(s for s in data["sections"] if s["title"] == "1 Introduction")
        self.assertEqual((intro["first_page"], intro["last_page"]), (1, 1))
        method = next(s for s in data["sections"] if s["title"] == "3 Method")
        self.assertEqual((method["first_page"], method["last_page"]), (2, 2))

        # 所有 block 都在 1..4 页；页码与文本对应
        self.assertTrue(data["blocks"])
        for b in data["blocks"]:
            self.assertIn(b["page"], (1, 2, 3, 4))
            self.assertTrue(b["text"].strip())
        p3_text = " ".join(" ".join(b["text"] for b in data["blocks"] if b["page"] == 3).split())
        self.assertIn("46.8 ROUGE-L", p3_text)
        self.assertIn("3.2 points", p3_text)
        p2_text = " ".join(b["text"] for b in data["blocks"] if b["page"] == 2)
        self.assertIn("52K instructions with GPT-3", p2_text)

        # 题注：Table 1 on p3
        tables = [f for f in data["figures_and_tables"] if f["type"] == "table"]
        self.assertTrue(any(f["page"] == 3 and "Table 1" in f["caption"] for f in tables), data["figures_and_tables"])

        # References 启发式
        self.assertTrue(data["references_meta"]["extracted"])
        self.assertEqual(len(data["references"]), 2, data["references"])
        self.assertEqual([x["idx"] for x in data["references"]], [1, 2])
        self.assertEqual([x["year"] for x in data["references"]], [2022, 2023])
        self.assertTrue(all(x["page"] == 4 for x in data["references"]))
        self.assertIn("Smith", data["references"][0]["raw"])

        # pages 摘要
        self.assertEqual([p["page"] for p in data["pages"]], [1, 2, 3, 4])
        self.assertGreater(data["pages"][2]["chars"], 50)

    def test_pasted_text_has_no_page_numbers(self) -> None:
        text = (
            "1 Introduction\n"
            "Large language models need instruction data. Self-Instruct bootstraps 175 seed tasks into 52K instructions.\n\n"
            "3 Method\n"
            "We start from 175 seed tasks and generate 52K instructions with GPT-3.\n"
        )
        out = self.tmp / "out" / "pasted.json"
        r = run_script(SCRIPTS / "parse_pdf.py", ["--text-file", str(self._write_text(text)), "--label", "pasted", "--out", str(out), "--pretty"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertFalse(data["meta"]["paginated"])
        self.assertIsNone(data["meta"]["total_pages"])
        self.assertTrue(data["blocks"])
        self.assertTrue(all(b["page"] is None for b in data["blocks"]))
        self.assertTrue(any(b["section_title"] == "3 Method" for b in data["blocks"]))
        # stdin 路径
        out2 = self.tmp / "out" / "stdin.json"
        r2 = run_script(SCRIPTS / "parse_pdf.py", ["--text", "-", "--out", str(out2)], cwd=self.tmp, stdin=text)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        data2 = json.loads(out2.read_text(encoding="utf-8"))
        self.assertFalse(data2["meta"]["paginated"])
        # 过短文本拒绝
        r3 = run_script(SCRIPTS / "parse_pdf.py", ["--text", "too short", "--out", str(out2)], cwd=self.tmp)
        self.assertEqual(r3.returncode, 1)

    def _write_text(self, text: str) -> Path:
        p = self.tmp / "pasted.txt"
        p.write_text(text, encoding="utf-8")
        return p

    def test_blank_image_layer_pdf_rejected(self) -> None:
        from pypdf import PdfWriter

        blank = self.tmp / "blank.pdf"
        w = PdfWriter()
        w.add_blank_page(width=612, height=792)
        with open(blank, "wb") as f:
            w.write(f)
        r = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(blank), "--out", str(self.tmp / "blank.json")], cwd=self.tmp)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("OCR", r.stderr)
        self.assertFalse((self.tmp / "blank.json").exists())

    def test_missing_input_and_bad_suffix(self) -> None:
        r = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(self.tmp / "nope.pdf")], cwd=self.tmp)
        self.assertEqual(r.returncode, 1)
        bad = self.tmp / "x.txt"
        bad.write_text("hello", encoding="utf-8")
        r2 = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(bad)], cwd=self.tmp)
        self.assertEqual(r2.returncode, 1)

    def test_cache_roundtrip_inside_workspace(self) -> None:
        work = self.tmp / "cachecase"
        work.mkdir(exist_ok=True)
        r = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(self.pdf), "--label", "cached", "--cache", "--pretty"], cwd=work)
        self.assertEqual(r.returncode, 0, r.stderr)
        cache_files = list((work / ".paper-reader-cache" / "parse").glob("*.json"))
        self.assertEqual(len(cache_files), 1, cache_files)
        cached = json.loads(cache_files[0].read_text(encoding="utf-8"))
        self.assertEqual(cached["meta"]["label"], "cached")
        # --read-cache 跳过重新解析并写出同样内容
        out = work / "cached.json"
        r2 = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(self.pdf), "--read-cache", "--out", str(out)], cwd=work)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("cache hit", r2.stderr)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["meta"]["label"], "cached")
        # 不写到 home；工作区内相对 cache 目录
        self.assertEqual(cache_files[0].parent.resolve(), (work / ".paper-reader-cache" / "parse").resolve())

    def test_help(self) -> None:
        r = run_script(SCRIPTS / "parse_pdf.py", ["--help"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--read-cache", r.stdout)

    @unittest.skipUnless(HAVE_DOCX, "python-docx required")
    def test_docx_has_no_page_numbers(self) -> None:
        from docx import Document

        d = Document()
        d.add_paragraph("A Tiny Paper About Testing")
        d.add_paragraph("1 Introduction")
        d.add_paragraph("This paper studies how tests should verify page provenance without inventing page numbers for docx files.")
        d.add_paragraph("3 Method")
        d.add_paragraph("We convert paragraphs into blocks and explicitly mark them as unpaginated.")
        p = self.tmp / "tiny.docx"
        d.save(str(p))
        out = self.tmp / "tiny.json"
        r = run_script(SCRIPTS / "parse_pdf.py", ["--input", str(p), "--out", str(out), "--pretty"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["source_type"], "docx_path")
        self.assertFalse(data["meta"]["paginated"])
        self.assertTrue(all(b["page"] is None for b in data["blocks"]))
        self.assertTrue(any(b["section_title"] == "3 Method" for b in data["blocks"]))


# ============================================================
# 2. verify_provenance.py
# ============================================================


@unittest.skipUnless(HAVE_PYPDF, "pypdf is required for PDF fixtures")
class TestVerifyProvenance(PaperReaderTestBase):
    def _write_result(self, work: Path, result: dict) -> Path:
        p = work / "result.json"
        p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def _verify(self, work: Path, result_path: Path, *, in_place: bool = False, out_name: str = "audit.json", extra: list[str] | None = None):
        args = [
            "--result", str(result_path),
            "--papers", str(self.self_json), str(self.lima_json),
            "--out", str(work / out_name),
            "--pretty",
        ]
        if in_place:
            args.append("--in-place")
        if extra:
            args.extend(extra)
        r = run_script(SCRIPTS / "verify_provenance.py", args, cwd=work)
        audit = json.loads((work / out_name).read_text(encoding="utf-8")) if (work / out_name).exists() else None
        return r, audit

    def test_audit_and_inplace_removals(self) -> None:
        work = self.workdir()
        result_path = self._write_result(work, self.build_base_result())
        r, audit = self._verify(work, result_path, in_place=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(audit)
        assert audit is not None

        self.assertEqual(audit["audit_version"], "2.0.0")
        self.assertEqual(audit["total_claims_checked"], 29)
        self.assertEqual(audit["breakdown"], {"strong_checked": 16, "medium_checked": 10, "weak_skipped": 3})
        # ngram 全局分布：13 high / 9 medium / 1 low / 3 failed（错页 claim 在全文里仍然命中 → high）
        self.assertEqual(audit["match_distribution"], {"high": 13, "medium": 9, "low": 1, "failed": 3})
        self.assertEqual(audit["risk_distribution"], {"low": 21, "medium": 0, "high": 8})

        removed = audit["removed_claims"]
        self.assertEqual(len(removed), 7, [(x["claim_type"], x["reason"]) for x in removed])
        removed_types = sorted(x["claim_type"] for x in removed)
        self.assertEqual(removed_types.count("summary_card.key_results"), 3)
        self.assertEqual(removed_types.count("deep_dive.original_excerpts"), 2)
        self.assertEqual(removed_types.count("comparison.table.results"), 1)
        self.assertEqual(removed_types.count("comparison.cross_paper_answer"), 1)
        reasons = {(x["claim_type"], x["reason"]) for x in removed}
        self.assertIn(("summary_card.key_results", "page_mismatch"), reasons)
        self.assertIn(("summary_card.key_results", "text_mismatch"), reasons)
        self.assertIn(("summary_card.key_results", "page_missing"), reasons)
        self.assertIn(("deep_dive.original_excerpts", "page_mismatch"), reasons)
        self.assertIn(("deep_dive.original_excerpts", "text_mismatch"), reasons)
        self.assertIn(("comparison.cross_paper_answer", "text_mismatch"), reasons)

        # 错页 claim 应给出实际所在页 found_pages
        claims_by_key = {}
        for c in audit["claims"]:
            claims_by_key.setdefault(c["claim_type"], []).append(c)
        kr = claims_by_key["summary_card.key_results"]
        self.assertEqual(len(kr), 6)  # 5 self-instruct + 1 lima
        self.assertEqual([c["action_taken"] for c in kr], ["kept", "removed", "removed", "kept", "removed", "kept"])
        self.assertEqual(kr[5]["paper_label"], "lima")
        self.assertEqual(kr[5]["hallucination_risk"], "low")
        self.assertEqual([c["reason"] for c in kr], ["ok", "page_mismatch", "text_mismatch", "ok", "page_missing", "ok"])
        self.assertEqual(kr[1]["match_details"]["found_pages"], [3])
        self.assertIs(kr[1]["match_details"]["page_supported"], False)
        self.assertEqual(kr[1]["hallucination_risk"], "high")
        self.assertEqual(kr[2]["match_details"]["numbers_missing"], ["99.9"])
        self.assertEqual(kr[3]["match_details"]["page_evidence_kind"], "anchors")
        self.assertIs(kr[3]["match_details"]["page_supported"], True)
        self.assertEqual(kr[3]["hallucination_risk"], "low")
        self.assertIsNone(kr[4]["match_details"]["page_supported"])
        self.assertEqual(kr[4]["reason"], "page_missing")

        ex = claims_by_key["deep_dive.original_excerpts"]
        self.assertEqual(len(ex), 4)  # 3 self-instruct + 1 lima
        self.assertEqual([c["action_taken"] for c in ex], ["kept", "removed", "removed", "kept"])
        self.assertEqual(ex[1]["match_details"]["found_pages"], [2])
        self.assertEqual(ex[2]["match_details"]["numbers_missing"], ["99.99"])

        # 中文摘要走跨语言锚点；未找到完整锚点时为 medium 风险而不误删
        summary = claims_by_key["summary_card.research_question"][0]
        self.assertEqual(summary["hallucination_risk"], "low")
        self.assertIs(summary["match_details"]["page_supported"], True)
        self.assertEqual(summary["match_details"]["page_evidence_kind"], "anchors")
        self.assertTrue(summary["match_details"]["cross_language_paraphrase"])

        # 弱校验：证据页 99 越界 → high + flagged，不删除（首条关联点有 2 个合法证据页）
        weak = claims_by_key["connection_points.evidence_pages"]
        self.assertEqual(len(weak), 3)
        self.assertEqual([c["hallucination_risk"] for c in weak], ["low", "low", "high"])
        self.assertEqual(weak[2]["action_taken"], "flagged")
        self.assertEqual(weak[2]["reason"], "weak_page_invalid")
        self.assertEqual(weak[2]["ngram_match_confidence"], "skipped")
        self.assertEqual([x["claim_type"] for x in audit["flagged_for_user_review"]], ["connection_points.evidence_pages"])
        self.assertEqual(audit["flagged_for_user_review"][0]["risk"], "high")

        pe = audit["page_evidence"]
        self.assertEqual(
            {k: pe[k] for k in ("required", "grounded", "mismatch", "missing", "invalid", "unknown")},
            {"required": 26, "grounded": 19, "mismatch": 6, "missing": 1, "invalid": 0, "unknown": 0},
        )
        self.assertAlmostEqual(pe["grounded_ratio"], round(19 / 26, 4), places=4)

        cd = audit["confidence_degraded"]
        self.assertTrue(cd["is_degraded"])
        self.assertEqual(cd["reason"], "claims_removed")
        self.assertEqual(cd["removed_claims_count"], 7)

        # ---- in-place 真正删除，并保持 key_results 与 provenance_map 对齐 ----
        updated = json.loads(result_path.read_text(encoding="utf-8"))
        sc = updated["papers"][0]["summary_card"]
        self.assertEqual(
            sc["key_results"],
            [
                "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.",
                "在 SuperNI 上达到 46.8 ROUGE-L，比基线高 3.2 分。",
            ],
        )
        self.assertEqual(sc["provenance_map"]["key_results"], [{"page": 3, "section": "4 Experiments"}, {"page": 3, "section": "4 Experiments"}])
        self.assertEqual(
            [x["text"] for x in updated["papers"][0]["deep_dive_answers"][0]["original_excerpts"]],
            ["A filtering step removes low quality data before fine-tuning."],
        )
        results_row = updated["comparison"]["table"][1]
        self.assertEqual(results_row["dimension"], "results")
        self.assertEqual(results_row["rows"]["lima"]["content"], "—")
        self.assertTrue(results_row["rows"]["lima"].get("removed"))
        self.assertEqual(results_row["rows"]["lima"]["provenance"], {})
        self.assertEqual(results_row["rows"]["self-instruct"]["content"][:10], "On SuperNI")
        self.assertEqual(updated["comparison"]["cross_paper_answer"]["per_paper_evidence"]["lima"], [])
        self.assertEqual(len(updated["comparison"]["cross_paper_answer"]["per_paper_evidence"]["self-instruct"]), 1)

        meta = updated["meta"]
        self.assertTrue(meta["confidence_degraded"]["is_degraded"])
        self.assertEqual(meta["confidence_degraded"]["reason"], "claims_removed")
        ps = updated["provenance_summary"]
        self.assertEqual(ps["total_claims"], 29)
        self.assertEqual(ps["scored_claims"], 26)
        self.assertEqual(ps["removed_claims"], 7)
        self.assertEqual(ps["flagged_for_review"], 1)
        self.assertEqual(ps["page_required"], 26)
        self.assertEqual(ps["page_grounded"], 19)
        self.assertEqual(ps["ngram_match"], {"high_confidence": 13, "medium_confidence": 9, "low_confidence": 1, "failed": 3})
        self.assertEqual(ps["hallucination_risk_flags"], 8)

    def test_clean_rerun_after_fixing_weak_evidence_page(self) -> None:
        work = self.workdir()
        base = self.build_base_result()
        # 只保留合法证据页的关联点（去掉越界 99），再跑第一次：移除 7 条 strong claim
        base["papers"][0]["connection_points"] = [base["papers"][0]["connection_points"][0]]
        result_path = self._write_result(work, base)
        r1, audit1 = self._verify(work, result_path, in_place=True, out_name="audit1.json")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(len(audit1["removed_claims"]), 7)
        self.assertEqual(audit1["flagged_for_user_review"], [])
        self.assertEqual(audit1["total_claims_checked"], 28)
        self.assertEqual(audit1["breakdown"], {"strong_checked": 16, "medium_checked": 10, "weak_skipped": 2})

        # 在已清理的结果上再跑一次：无新增移除、无高风险、无降级
        r2, audit2 = self._verify(work, result_path, in_place=True, out_name="audit2.json", extra=["--fail-on-high"])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(audit2["total_claims_checked"], 21)
        self.assertEqual(audit2["breakdown"], {"strong_checked": 9, "medium_checked": 10, "weak_skipped": 2})
        self.assertEqual(audit2["removed_claims"], [])
        self.assertEqual(audit2["flagged_for_user_review"], [])
        self.assertEqual(audit2["risk_distribution"], {"low": 21, "medium": 0, "high": 0})
        self.assertEqual(audit2["match_distribution"], {"high": 10, "medium": 9, "low": 0, "failed": 0})
        pe = audit2["page_evidence"]
        self.assertEqual(
            {k: pe[k] for k in ("required", "grounded", "mismatch", "missing", "invalid", "unknown")},
            {"required": 19, "grounded": 19, "mismatch": 0, "missing": 0, "invalid": 0, "unknown": 0},
        )
        self.assertEqual(pe["grounded_ratio"], 1.0)
        cd = audit2["confidence_degraded"]
        self.assertFalse(cd["is_degraded"])
        self.assertIsNone(cd["reason"])

        final = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertFalse(final["meta"]["confidence_degraded"]["is_degraded"])
        self.assertEqual(final["provenance_summary"]["removed_claims"], 0)
        self.assertEqual(final["provenance_summary"]["page_grounded"], 19)
        self.assertEqual(final["provenance_summary"]["hallucination_risk_flags"], 0)

        # 再跑一次 verify（不写回）：结果稳定，且 --fail-on-high 退出码 0
        r3, audit3 = self._verify(work, result_path, in_place=False, out_name="audit3.json", extra=["--fail-on-high"])
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual(audit3["removed_claims"], [])
        self.assertEqual(audit3["risk_distribution"]["high"], 0)

    def test_fail_on_high_exit_code_and_missing_files(self) -> None:
        work = self.workdir()
        result_path = self._write_result(work, self.build_base_result())
        r, audit = self._verify(work, result_path, in_place=False, out_name="audit.json", extra=["--fail-on-high"])
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(len(audit["removed_claims"]), 7)
        # 非 in-place 不应修改 result
        unchanged = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertEqual(len(unchanged["papers"][0]["summary_card"]["key_results"]), 5)
        self.assertNotIn("provenance_summary", unchanged)

        r2 = run_script(SCRIPTS / "verify_provenance.py", ["--result", str(work / "nope.json"), "--papers", str(self.self_json)], cwd=work)
        self.assertEqual(r2.returncode, 1)
        bad = work / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        r3 = run_script(SCRIPTS / "verify_provenance.py", ["--result", str(bad), "--papers", str(self.self_json)], cwd=work)
        self.assertEqual(r3.returncode, 2)
        r4 = run_script(SCRIPTS / "verify_provenance.py", ["--result", str(result_path), "--papers", str(work / "nope-paper.json")], cwd=work)
        self.assertEqual(r4.returncode, 1)

    def test_unpaginated_pasted_text_audit(self) -> None:
        work = self.workdir()
        text = (
            "1 Introduction\n"
            "Large language models need instruction data. Self-Instruct bootstraps 175 seed tasks into 52K instructions.\n\n"
            "3 Method\n"
            "We start from 175 seed tasks and generate 52K instructions with GPT-3.\n"
            "A filtering step removes low quality data before fine-tuning.\n"
        )
        paper_path = work / "pasted.json"
        rp = run_script(SCRIPTS / "parse_pdf.py", ["--text", text, "--label", "pasted", "--out", str(paper_path), "--pretty"], cwd=work)
        self.assertEqual(rp.returncode, 0, rp.stderr)
        parsed = json.loads(paper_path.read_text(encoding="utf-8"))
        result = {
            "schema_version": "paper-reader/2.0",
            "meta": {"mode": "single", "depth_used": ["skim", "deep"], "language": "zh", "generated_at": "2026-12-24", "skill_version": "2.0.0"},
            "papers": [
                {
                    "label": "pasted",
                    "title": "Pasted excerpt",
                    "total_pages": None,
                    "paginated": False,
                    "summary_card": {
                        "research_question": "Self-Instruct 如何构造指令数据？",
                        "method": "We start from 175 seed tasks and generate 52K instructions with GPT-3.",
                        "key_results": ["A filtering step removes low quality data before fine-tuning.", "Fabricated result reaches 99.9 accuracy on ImageNet."],
                        "provenance_map": {
                            "research_question": {"section": "1 Introduction"},
                            "method": {"section": "3 Method"},
                            "key_results": [{"section": "3 Method"}, {"section": "3 Method"}],
                        },
                    },
                    "deep_dive_answers": [
                        {
                            "question": "过滤步骤？",
                            "answer": "原文有一句说明。",
                            "original_excerpts": [
                                {"text": "A filtering step removes low quality data before fine-tuning.", "section": "3 Method"},
                                {"text": "We use a secret 99.99 score for filtering.", "section": "3 Method"},
                            ],
                            "critical_analysis": {"agree_with": [], "question": [], "complement": []},
                        }
                    ],
                    "connection_points": [{"type": "methodology_reusable", "insight": "可复用过滤思路", "evidence_pages": [2], "relevance_score": 0.6}],
                }
            ],
        }
        result_path = work / "result.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        r = run_script(
            SCRIPTS / "verify_provenance.py",
            ["--result", str(result_path), "--papers", str(paper_path), "--out", str(work / "audit.json"), "--in-place", "--pretty"],
            cwd=work,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        audit = json.loads((work / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["page_evidence"]["required"], 0)
        self.assertIsNone(audit["page_evidence"]["grounded_ratio"])
        # 无页码不是缺页码：等同文字 claim 可保留；编造数字仍被移除
        self.assertEqual(len(audit["removed_claims"]), 2)
        removed_types = sorted(x["claim_type"] for x in audit["removed_claims"])
        self.assertEqual(removed_types, ["deep_dive.original_excerpts", "summary_card.key_results"])
        self.assertTrue(all(x["reason"] == "text_mismatch" for x in audit["removed_claims"]))
        self.assertEqual(audit["breakdown"], {"strong_checked": 4, "medium_checked": 2, "weak_skipped": 1})

        updated = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["papers"][0]["summary_card"]["key_results"], ["A filtering step removes low quality data before fine-tuning."])
        self.assertEqual(len(updated["papers"][0]["deep_dive_answers"][0]["original_excerpts"]), 1)
        self.assertTrue(updated["meta"]["confidence_degraded"]["is_degraded"])
        self.assertEqual(updated["meta"]["confidence_degraded"]["reason"], "claims_removed")
        self.assertEqual(updated["provenance_summary"]["page_required"], 0)
        # 弱校验：未分页输入不允许声称页码 → 证据页 [2] 判 high + flagged（weak_page_invalid）
        weak = [c for c in audit["claims"] if c["claim_type"] == "connection_points.evidence_pages"]
        self.assertEqual(weak[0]["hallucination_risk"], "high")
        self.assertEqual(weak[0]["action_taken"], "flagged")
        self.assertEqual(weak[0]["reason"], "weak_page_invalid")

    def test_unpaginated_rejects_invented_page_numbers(self) -> None:
        """粘贴文本/DOCX 没有页码：给任何 claim 写 page（哪怕数字看着合理）都必须判高风险。"""
        work = self.workdir()
        text = (
            "1 Introduction\n"
            "Large language models need instruction data. Self-Instruct bootstraps 175 seed tasks into 52K instructions.\n\n"
            "3 Method\n"
            "We start from 175 seed tasks and generate 52K instructions with GPT-3.\n"
            "A filtering step removes low quality data before fine-tuning.\n"
        )
        paper_path = work / "pasted.json"
        rp = run_script(SCRIPTS / "parse_pdf.py", ["--text", text, "--label", "pasted", "--out", str(paper_path), "--pretty"], cwd=work)
        self.assertEqual(rp.returncode, 0, rp.stderr)
        result = {
            "schema_version": "paper-reader/2.0",
            "meta": {"mode": "single", "depth_used": ["skim", "deep"], "language": "zh", "generated_at": "2026-12-24", "skill_version": "2.0.0"},
            "papers": [
                {
                    "label": "pasted",
                    "title": "Pasted excerpt",
                    "total_pages": None,
                    "paginated": False,
                    "summary_card": {
                        "research_question": "Self-Instruct 如何构造指令数据？",
                        "method": "We start from 175 seed tasks and generate 52K instructions with GPT-3.",
                        "key_results": ["A filtering step removes low quality data before fine-tuning."],
                        "provenance_map": {
                            "research_question": {"page": 1, "section": "1 Introduction"},
                            "method": {"section": "3 Method"},
                            "key_results": [{"page": 2, "section": "3 Method"}],
                        },
                    },
                    "deep_dive_answers": [
                        {
                            "question": "过滤步骤？",
                            "answer": "原文有一句说明。",
                            "original_excerpts": [
                                {"text": "A filtering step removes low quality data before fine-tuning.", "page": 2, "section": "3 Method"}
                            ],
                            "critical_analysis": {"agree_with": [], "question": [], "complement": []},
                        }
                    ],
                    "connection_points": [],
                }
            ],
        }
        result_path = work / "result.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        r = run_script(
            SCRIPTS / "verify_provenance.py",
            ["--result", str(result_path), "--papers", str(paper_path), "--out", str(work / "audit.json"), "--in-place", "--pretty"],
            cwd=work,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        audit = json.loads((work / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(audit["page_evidence"]["required"], 0)
        # 文本本身在粘贴段里逐字存在（ngram high），但未分页文档不能声称 p.1 / p.2
        self.assertEqual(len(audit["removed_claims"]), 2, audit["removed_claims"])
        self.assertEqual(sorted(x["claim_type"] for x in audit["removed_claims"]), ["deep_dive.original_excerpts", "summary_card.key_results"])
        self.assertTrue(all(x["reason"] == "page_invalid_for_unpaginated" for x in audit["removed_claims"]))
        removed_claims = [c for c in audit["claims"] if c["action_taken"] == "removed"]
        for c in removed_claims:
            self.assertEqual(c["ngram_match_confidence"], "high")
            self.assertEqual(c["hallucination_risk"], "high")
            self.assertEqual(c["reason"], "page_invalid_for_unpaginated")
            self.assertIs(c["match_details"]["page_valid"], False)
            self.assertIs(c["match_details"]["page_supported"], False)
        # medium 摘要字段写了 page → 不删除，但 high + flagged
        rq = next(c for c in audit["claims"] if c["claim_type"] == "summary_card.research_question")
        self.assertEqual(rq["hallucination_risk"], "high")
        self.assertEqual(rq["action_taken"], "flagged")
        self.assertEqual(rq["reason"], "page_invalid_for_unpaginated")
        self.assertEqual([x["claim_type"] for x in audit["flagged_for_user_review"]], ["summary_card.research_question"])
        self.assertEqual(audit["confidence_degraded"]["reason"], "claims_removed")

        updated = json.loads(result_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["papers"][0]["summary_card"]["key_results"], [])
        self.assertEqual(updated["papers"][0]["summary_card"]["provenance_map"]["key_results"], [])
        self.assertEqual(updated["papers"][0]["deep_dive_answers"][0]["original_excerpts"], [])
        self.assertEqual(updated["provenance_summary"]["removed_claims"], 2)
        self.assertEqual(updated["provenance_summary"]["flagged_for_review"], 1)


# ============================================================
# 3. render_report.py
# ============================================================


@unittest.skipUnless(HAVE_PYPDF, "pypdf is required for PDF fixtures")
class TestRenderReport(PaperReaderTestBase):
    def _prepare_clean(self, work: Path) -> Path:
        base = self.build_base_result()
        base["papers"][0]["connection_points"] = [base["papers"][0]["connection_points"][0]]  # 去掉越界 evidence_page
        result_path = work / "result.json"
        result_path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
        # 第一次：移除 7 条未通过核验的 strong claim；第二次：在清理后的结果上复验 → 全绿
        for name in ("audit_step1.json", "audit_final.json"):
            r = run_script(
                SCRIPTS / "verify_provenance.py",
                ["--result", str(result_path), "--papers", str(self.self_json), str(self.lima_json), "--out", str(work / name), "--in-place", "--pretty"],
                cwd=work,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
        return result_path

    def test_html_and_markdown_report_full_feature(self) -> None:
        work = self.workdir()
        result_path = self._prepare_clean(work)
        r = run_script(
            SCRIPTS / "render_report.py",
            [str(result_path), "--format", "all", "--out", str(work / "reports" / "demo")],
            cwd=work,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        html_path = work / "reports" / "demo.html"
        md_path = work / "reports" / "demo.md"
        self.assertTrue(html_path.exists())
        self.assertTrue(md_path.exists())
        html = html_path.read_text(encoding="utf-8")
        md = md_path.read_text(encoding="utf-8")

        # 占位符全部替换 + 无外链依赖
        self.assertNotRegex(html, r"\{\{[A-Z_]+\}\}")
        self.assertNotIn("http://", html.replace("arXiv", ""))  # 无 CDN 外链
        self.assertNotIn("https://", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

        for heading in ["论文对比阅读报告", "摘要卡", "推荐追问", "与你研究方向的关联点", "精读回答", "审稿视角", "参考文献（References）", "多篇对比", "差异叙述", "研究脉络与共识", "跨论文综合回答", "证据核验摘要", "警告 / 提示"]:
            self.assertIn(heading, html, f"missing heading: {heading}")
        self.assertIn("TL;DR", html)
        self.assertIn("方法公式", html)
        self.assertIn("175 seed tasks -&gt; GPT-3 bootstrap", html)

        # 目录链接必须指向存在的 id
        import re

        hrefs = re.findall(r'href="#([^"]+)"', html)
        ids = set(re.findall(r'id="([^"]+)"', html))
        self.assertTrue(hrefs)
        for h in hrefs:
            self.assertIn(h, ids, f"dangling toc link #{h}")
        self.assertIn("paper-0", ids)
        self.assertIn("paper-1", ids)
        self.assertIn("sec-comparison", ids)
        self.assertIn("sec-provenance", ids)
        self.assertIn("sec-warnings", ids)

        # 页码徽标 & 证据事实
        self.assertIn("p.3 · 4 Experiments", html)
        self.assertIn("p.2 · 3 Method", html)
        self.assertIn("46.8 ROUGE-L", html)
        self.assertIn("LIMA achieves 43% win rate against the baseline.", html)
        self.assertNotIn("99% win rate", html)  # 已移除的编造结果不得出现
        self.assertNotIn("100,000 human-written", html)
        self.assertIn("self-instruct", html)
        self.assertIn("lima", html)

        # 证据核验摘要：19/19 已核对、0 移除、降级 banner 不应出现
        self.assertIn("19/19", html)
        self.assertNotIn("置信度降级", html)
        self.assertIn("证据核验摘要", html)

        # Markdown 同源
        self.assertIn("# 论文对比阅读报告", md)
        for heading in ["### 摘要卡", "### 精读回答", "### 审稿视角", "### 参考文献（References）", "## 多篇对比", "### 差异叙述", "### 研究脉络与共识", "### 跨论文综合回答", "## 证据核验摘要", "## 警告 / 提示"]:
            self.assertIn(heading, md, f"missing md heading: {heading}")
        self.assertIn("（p.3 · 4 Experiments）", md)
        self.assertIn("（p.2 · 3 Method）", md)
        self.assertIn("**核心问题**", md)
        self.assertNotIn("99% win rate", md)
        self.assertNotIn("100,000 human-written", md)
        self.assertIn("TL;DR", md)
        self.assertIn("19/19", md)

    def test_degraded_report_shows_banner_and_removed_marks(self) -> None:
        work = self.workdir()
        result_path = work / "result.json"
        result_path.write_text(json.dumps(self.build_base_result(), ensure_ascii=False, indent=2), encoding="utf-8")
        rv = run_script(
            SCRIPTS / "verify_provenance.py",
            ["--result", str(result_path), "--papers", str(self.self_json), str(self.lima_json), "--out", str(work / "audit.json"), "--in-place", "--pretty"],
            cwd=work,
        )
        self.assertEqual(rv.returncode, 0, rv.stderr)
        r = run_script(SCRIPTS / "render_report.py", [str(result_path)], cwd=work)
        self.assertEqual(r.returncode, 0, r.stderr)
        html_path = work / "report.html"
        self.assertTrue(html_path.exists())
        html = html_path.read_text(encoding="utf-8")
        self.assertIn("置信度降级", html)
        self.assertIn("强校验失败条目已移除", html)
        self.assertNotIn("99% win rate", html)
        self.assertNotIn("99.9 accuracy", html)
        self.assertIn("已移除", html)
        self.assertIn("7", html)
        self.assertIn("错页 6", html)
        self.assertIn("缺页码 1", html)
        # 默认输出位置 <result_dir>/report.html；md 单格式
        r2 = run_script(SCRIPTS / "render_report.py", [str(result_path), "--format", "md", "--out", str(work / "notes.md")], cwd=work)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        md = (work / "notes.md").read_text(encoding="utf-8")
        self.assertIn("置信度降级", md)
        self.assertIn("—（已移除）", md)
        self.assertIn("错页 6", md)

    def test_bad_format_and_missing_result(self) -> None:
        work = self.workdir()
        result_path = self._prepare_clean(work)
        r = run_script(SCRIPTS / "render_report.py", [str(result_path), "--format", "pdf"], cwd=work)
        self.assertEqual(r.returncode, 1)
        self.assertIn("无法识别", r.stderr)
        r2 = run_script(SCRIPTS / "render_report.py", [str(work / "nope.json")], cwd=work)
        self.assertEqual(r2.returncode, 1)
        r3 = run_script(SCRIPTS / "render_report.py", [str(result_path), "--template", str(work / "nope.html")], cwd=work)
        self.assertEqual(r3.returncode, 1)

    def test_minimal_result_does_not_crash(self) -> None:
        work = self.workdir()
        minimal = {"papers": [{"label": "x", "summary_card": {"research_question": "Q", "provenance_map": {"research_question": {"page": 1}}}}]}
        result_path = work / "result.json"
        result_path.write_text(json.dumps(minimal, ensure_ascii=False), encoding="utf-8")
        r = run_script(SCRIPTS / "render_report.py", [str(result_path), "-f", "all"], cwd=work)
        self.assertEqual(r.returncode, 0, r.stderr)
        html = (work / "report.html").read_text(encoding="utf-8")
        self.assertIn("Q", html)
        self.assertIn("摘要卡", html)
        self.assertNotRegex(html, r"\{\{[A-Z_]+\}\}")


# ============================================================
# 4. calibrate.py
# ============================================================


@unittest.skipUnless(HAVE_PYPDF, "pypdf is required for PDF fixtures")
class TestCalibrate(PaperReaderTestBase):
    def _clean_audit(self, work: Path) -> Path:
        base = self.build_base_result()
        base["papers"][0]["connection_points"] = [base["papers"][0]["connection_points"][0]]
        result_path = work / "result.json"
        result_path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
        # 第一次清理 7 条 strong claim，第二次在干净结果上复验生成最终 audit
        for name in ("audit_step1.json", "audit.json"):
            r = run_script(
                SCRIPTS / "verify_provenance.py",
                ["--result", str(result_path), "--papers", str(self.self_json), str(self.lima_json), "--out", str(work / name), "--in-place", "--pretty"],
                cwd=work,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
        return work / "audit.json"

    def test_default_gate_passes_on_clean_audit(self) -> None:
        work = self.workdir()
        audit = self._clean_audit(work)
        r = run_script(SCRIPTS / "calibrate.py", ["--audit", str(audit), "--json"], cwd=work)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["checks_failed"], 0)
        self.assertGreater(report["checks_total"], 5)
        # 默认门槛确实检查了页码证据与风险
        checks = [c["check"] for c in report["checks"]]
        self.assertTrue(any("page_evidence.grounded_ratio" in c for c in checks))
        self.assertTrue(any("risk_distribution.high" in c for c in checks))
        self.assertTrue(any("removed_claims" in c for c in checks))

    def test_strict_custom_expectation_fails(self) -> None:
        work = self.workdir()
        audit = self._clean_audit(work)
        expect = {
            "name": "strict demo",
            "expected_match_distribution": {"high_min": 99, "failed_max": -1},
            "expected_removed_max": 0,
            "expected_degraded": False,
            "expected_page_evidence": {"grounded_ratio_min": 1.0, "mismatch_max": 0},
            "required_anchor_matches": [
                {"text": "46.8 ROUGE-L", "min_confidence": "medium", "page_supported": True, "max_risk": "low"},
                {"text": "LIMA achieves 99%", "min_confidence": "medium"},
            ],
            "required_claim_types": ["summary_card.key_results", "no.such.claim"],
        }
        exp_path = work / "expect.json"
        exp_path.write_text(json.dumps(expect, ensure_ascii=False), encoding="utf-8")
        r = run_script(SCRIPTS / "calibrate.py", ["--audit", str(audit), "--expect", str(exp_path), "--json"], cwd=work)
        self.assertEqual(r.returncode, 1)
        report = json.loads(r.stdout)
        self.assertEqual(report["status"], "fail")
        failed = [c["check"] for c in report["checks"] if not c["pass"]]
        self.assertTrue(any("high >= 99" in c for c in failed), failed)
        self.assertTrue(any("failed <= -1" in c for c in failed), failed)
        self.assertTrue(any("LIMA achieves 99%" in c for c in failed), failed)
        self.assertTrue(any("no.such.claim" in c for c in failed), failed)
        self.assertFalse(any("46.8 ROUGE-L" in c and not c["pass"] for c in report["checks"]))

    def test_summary_and_bad_inputs(self) -> None:
        work = self.workdir()
        audit = self._clean_audit(work)
        r = run_script(SCRIPTS / "calibrate.py", ["--audit", str(audit), "--summary"], cwd=work)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Provenance 审计分布", r.stdout)
        self.assertIn("high=10", r.stdout)
        r2 = run_script(SCRIPTS / "calibrate.py", ["--audit", str(work / "nope.json")], cwd=work)
        self.assertEqual(r2.returncode, 2)
        bad = work / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        r3 = run_script(SCRIPTS / "calibrate.py", ["--audit", str(bad)], cwd=work)
        self.assertEqual(r3.returncode, 2)

    def test_help(self) -> None:
        r = run_script(SCRIPTS / "calibrate.py", ["--help"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--summary", r.stdout)


# ============================================================
# 5. fetch_arxiv_tex.py
# ============================================================


class TestFetchArxivTex(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = load_module("paper_reader_fetch_arxiv", SCRIPTS / "fetch_arxiv_tex.py")
        cls.tmp = Path(tempfile.mkdtemp(prefix="paper_reader_arxiv_"))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_normalize_id(self) -> None:
        n = self.mod.normalize_id
        self.assertEqual(n("2401.12345"), "2401.12345")
        self.assertEqual(n("arXiv:2401.12345v2"), "2401.12345")
        self.assertEqual(n("2401.12345v2", keep_version=True), "2401.12345v2")
        self.assertEqual(n("https://arxiv.org/abs/2401.12345"), "2401.12345")
        self.assertEqual(n("https://arxiv.org/pdf/2401.12345v1.pdf"), "2401.12345")
        self.assertEqual(n("https://arxiv.org/src/2401.12345"), "2401.12345")
        self.assertEqual(n("https://arxiv.org/e-print/2401.12345"), "2401.12345")
        self.assertEqual(n("cs/0601001"), "cs/0601001")
        for bad in ["", "not-an-id", "https://example.com/paper.pdf", "1234"]:
            with self.assertRaises(ValueError):
                n(bad)

    def _make_tar(self, path: Path, files: dict[str, bytes]) -> None:
        with tarfile.open(path, "w:gz") as tf:
            for name, data in files.items():
                info = tarfile.TarInfo(name=name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

    def test_from_tar_offline_extract(self) -> None:
        work = self.tmp / "offline"
        work.mkdir(exist_ok=True)
        tar_path = work / "source.tar.gz"
        self._make_tar(
            tar_path,
            {
                "main.tex": b"\\documentclass{article}\n\\begin{document}\n\\input{sections/intro}\n\\input{sections/method}\n\\end{document}\n",
                "sections/intro.tex": b"Intro line 1.\nIntro line 2.\n",
                "sections/method.tex": b"Method line 1.\nMethod line 2.\nMethod line 3.\n",
                "figures/plot.png": b"not a real png but should be extracted safely",
            },
        )
        pdf = work / "paper.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake bytes for copy test")
        cache = work / "cache"
        r = run_script(
            SCRIPTS / "fetch_arxiv_tex.py",
            ["--from-tar", str(tar_path), "--arxiv-id", "2401.12345", "--pdf", str(pdf), "--cache-dir", str(cache)],
            cwd=work,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["arxiv_id"], "2401.12345")
        self.assertTrue(out["entry_tex"].endswith("main.tex"), out["entry_tex"])
        self.assertTrue(Path(out["pdf_path"]).exists())
        cache_dir = Path(out["cache_dir"])
        self.assertTrue((cache_dir / "manifest.json").exists())
        manifest = json.loads((cache_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["tex_entry"], "unpacked/main.tex")
        self.assertEqual(manifest["pdf_path"], "source.pdf")
        self.assertEqual(manifest["source"], "local-tar")
        # main.tex 5 行（含 \input 两行）+ intro 2 行 + method 3 行 = 10
        self.assertEqual(out["stats"]["total_tex_lines"], 10)
        self.assertTrue((cache_dir / "unpacked" / "figures" / "plot.png").exists())
        self.assertTrue((cache_dir / "source.pdf").exists())

    def test_single_gzip_tex_supported(self) -> None:
        work = self.tmp / "gzipcase"
        work.mkdir(exist_ok=True)
        archive = work / "paper.tex.gz"
        archive.write_bytes(gzip.compress(b"\\documentclass{article}\n\\begin{document}\nHello.\n\\end{document}\n"))
        r = run_script(SCRIPTS / "fetch_arxiv_tex.py", ["--from-tar", str(archive), "--cache-dir", str(work / "cache")], cwd=work)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertTrue(out["entry_tex"].endswith("main.tex"))
        self.assertEqual(out["arxiv_id"], "local")

    def test_path_traversal_rejected(self) -> None:
        work = self.tmp / "evil"
        work.mkdir(exist_ok=True)
        tar_path = work / "evil.tar.gz"
        self._make_tar(tar_path, {"../escape.tex": b"\\documentclass{article} evil", "main.tex": b"\\documentclass{article} good"})
        cache = work / "cache"
        r = run_script(SCRIPTS / "fetch_arxiv_tex.py", ["--from-tar", str(tar_path), "--cache-dir", str(cache)], cwd=work)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("路径穿越", r.stderr)
        self.assertFalse((work / "escape.tex").exists())
        self.assertFalse((cache / "unpacked" / ".." / "escape.tex").exists())

    def test_absolute_path_member_rejected(self) -> None:
        work = self.tmp / "evilabs"
        work.mkdir(exist_ok=True)
        tar_path = work / "evilabs.tar.gz"
        self._make_tar(tar_path, {"/tmp/evil-abs.tex": b"x"})
        r = run_script(SCRIPTS / "fetch_arxiv_tex.py", ["--from-tar", str(tar_path), "--cache-dir", str(work / "cache")], cwd=work)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("绝对路径", r.stderr)

    def test_help(self) -> None:
        r = run_script(SCRIPTS / "fetch_arxiv_tex.py", ["--help"], cwd=self.tmp)
        self.assertEqual(r.returncode, 0)
        self.assertIn("--from-tar", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

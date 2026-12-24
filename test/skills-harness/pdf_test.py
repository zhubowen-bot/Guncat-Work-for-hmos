#!/usr/bin/env python3
"""PDF 技能脚本回归（主机可跑；需要 pypdf + reportlab）。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills" / "pdf" / "scripts"
OPS = SCRIPTS / "pdf_ops.py"
CREATE = SCRIPTS / "pdf_create.py"


def run(*args, cwd):
    return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


class PdfSkillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "report.md").write_text(
            "# 经营分析\n\n## 结论\n\n- 收入增长 **18%**\n\n| 指标 | 本期 | 上期 |\n| --- | ---: | ---: |\n| 收入 | 1200 | 1017 |\n\n> 复购驱动。\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_info_text_and_check(self):
        r = run(CREATE, "report.md", "-o", "out/report.pdf", "--title", "经营分析", "--page-numbers", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.dir / "out" / "report.pdf").is_file())
        r = run(OPS, "info", "out/report.pdf", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        info = json.loads(r.stdout)
        self.assertEqual(info["pages"], 1)
        self.assertFalse(info["encrypted"])
        self.assertEqual(info["text_layer_pages"], 1)
        r = run(OPS, "check", "out/report.pdf", "--require-text", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = run(OPS, "text", "out/report.pdf", "-o", "out/text.json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        pages = json.loads((self.dir / "out" / "text.json").read_text(encoding="utf-8"))
        self.assertEqual(len(pages), 1)
        self.assertIn("收入", pages[0]["text"])

    def test_merge_split_rotate_watermark_meta(self):
        run(CREATE, "report.md", "-o", "out/a.pdf", cwd=self.dir)
        run(CREATE, "report.md", "-o", "out/b.pdf", cwd=self.dir)
        self.assertEqual(run(OPS, "merge", "out/a.pdf", "out/b.pdf", "-o", "out/m.pdf", cwd=self.dir).returncode, 0)
        info = json.loads(run(OPS, "info", "out/m.pdf", "--json", cwd=self.dir).stdout)
        self.assertEqual(info["pages"], 2)
        self.assertEqual(run(OPS, "split", "out/m.pdf", "--each", "-o", "out/pages", cwd=self.dir).returncode, 0)
        self.assertEqual(len(list((self.dir / "out" / "pages").glob("*.pdf"))), 2)
        self.assertEqual(run(OPS, "extract", "out/m.pdf", "--pages", "2", "-o", "out/p2.pdf", cwd=self.dir).returncode, 0)
        self.assertEqual(json.loads(run(OPS, "info", "out/p2.pdf", "--json", cwd=self.dir).stdout)["pages"], 1)
        self.assertEqual(run(OPS, "rotate", "out/m.pdf", "--degrees", "90", "--pages", "1", "-o", "out/rot.pdf", cwd=self.dir).returncode, 0)
        self.assertEqual(run(OPS, "watermark", "out/m.pdf", "-o", "out/wm.pdf", "--text", "内部资料", "--opacity", "0.1", cwd=self.dir).returncode, 0)
        self.assertEqual(run(OPS, "meta", "out/m.pdf", "-o", "out/meta.pdf", "--title", "新标题", "--author", "Guncat", cwd=self.dir).returncode, 0)
        meta = json.loads(run(OPS, "info", "out/meta.pdf", "--json", cwd=self.dir).stdout)["metadata"]
        self.assertEqual(meta.get("/Title"), "新标题")
        self.assertEqual(meta.get("/Author"), "Guncat")

    def test_bad_inputs(self):
        r = run(OPS, "info", "nope.pdf", cwd=self.dir)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("不存在", r.stderr)
        run(CREATE, "report.md", "-o", "out/x.pdf", cwd=self.dir)
        r = run(OPS, "extract", "out/x.pdf", "--pages", "99", "-o", "out/y.pdf", cwd=self.dir)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("越界", r.stderr)


if __name__ == "__main__":
    unittest.main()

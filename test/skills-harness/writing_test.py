#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""writing_test.py — 回归测试：humanizer / khazix-writer / content-rewriter 的脚本与契约。

运行（仓库根目录）:
  python3 -m unittest discover -s test/skills-harness -p 'writing_test.py'
  python3 test/skills-harness/writing_test.py

覆盖:
  * humanizer/scripts/ai_trace_scan.py  中英文扫描、位置、筛选、退出码、代码忽略、清洁文本
  * khazix-writer/scripts/khazix_lint.py  L1/L2 检查、good/bad 样本、豁免/忽略
  * content-rewriter/scripts/copy_audit.py rewrite & package
  * khazix-writer/scripts/article_to_docx.py 与 content-rewriter/scripts/package_to_docx.py 的解析与
    Word 集成（依赖随包 guncat_office；不可用时 skip）
  * 三个技能 SKILL.md 的 frontmatter/资源/长度契约（复用 tooling/skills.py）
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import re
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
HUM = SKILLS / "humanizer"
KHZ = SKILLS / "khazix-writer"
CRW = SKILLS / "content-rewriter"
GUNCAT_PKGS = ROOT / "tooling" / "python" / "local-pkgs"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def base_env(extra=None):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update(extra)
    return env


def run_py(script, args, cwd=None, env_extra=None, timeout=180):
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or ROOT),
        env=base_env(env_extra),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def call_json(script, args, cwd=None, env_extra=None):
    proc = run_py(script, [*args, "--format", "json"], cwd=cwd, env_extra=env_extra)
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:  # pragma: no cover
        raise AssertionError(f"JSON 解析失败: {exc}\nSTDOUT:\n{proc.stdout[:2000]}\nSTDERR:\n{proc.stderr[:2000]}")
    return proc, data


def guncat_available():
    try:
        p = subprocess.run([sys.executable, "-c", "import guncat_office, docx, lxml"],
                           env=base_env({"PYTHONPATH": str(GUNCAT_PKGS) + os.pathsep + os.environ.get("PYTHONPATH", "")}),
                           capture_output=True, text=True, timeout=60)
        return p.returncode == 0
    except Exception:
        return False


# ===========================================================================
# 1. humanizer / ai_trace_scan.py
# ===========================================================================
ZH_BAD = """# 在当今AI时代，重新定义效率

在这个信息爆炸的时代，随着人工智能技术的不断发展，效率已经成为每个职场人必须面对的重要课题。

这款产品不仅仅是一个工具，而是一场关于工作方式的革命。它提供了无缝、直观和强大的用户体验——确保用户能够高效地完成目标——彰显了团队的匠心精神。此外，它标志着行业进入了新阶段，为中小企业提供了前所未有的机会。

行业专家认为，这种变化将深刻影响整个行业。研究表明，超过 80% 的用户都表示满意。

- **用户体验：** 界面非常流畅。
- **性能表现：** 速度极其快速。
- **安全保障：** 数据非常安全。

然而，尽管面临诸多挑战，我们依然相信未来可期。让我们携手共进，共同书写新的篇章！

希望这篇文章对你有帮助！如有任何问题，欢迎随时告诉我。
"""

EN_BAD = """# Strategic Negotiations And Global Partnerships

In today's fast-paced digital world, the new platform serves as a testament to the company's commitment to innovation. Moreover, it offers a seamless, intuitive, and powerful experience—ensuring that users can accomplish their goals efficiently. It's not just an update, it's a revolution in how we think about productivity.

Experts believe this will have a lasting impact on the sector, highlighting the company's pivotal role in the evolving landscape. Despite these challenges, the company continues to thrive and is poised for success. The future looks bright, and exciting times lie ahead.

Would you like me to expand on any section? I hope this helps!
"""

ZH_CLEAN = """上周三下午，我们三个人把那套报表重做了一遍。

之前的版本有 14 张表，财务每月要花两天核对。新版本合并成 4 张，核对时间降到半天。负责这件事的老周说，问题不在公式，在各门店口径不一样。

我们先统一了退货的算法，再改模板。下周会拿两家门店试跑。
"""


class HumanizerScannerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = HUM / "scripts" / "ai_trace_scan.py"
        cls.mod = load_module("ai_trace_scan_mod", cls.script)

    def test_help_and_list_patterns(self):
        p = run_py(self.script, ["--help"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("ai_trace_scan.py", p.stdout)
        p = run_py(self.script, ["--list-patterns"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("ZH-C1", p.stdout)
        self.assertIn("EN-C1", p.stdout)

    def test_detect_lang_and_mask_code(self):
        mod = self.mod
        self.assertEqual(mod.detect_lang(ZH_BAD), "zh")
        self.assertEqual(mod.detect_lang(EN_BAD), "en")
        self.assertEqual(mod.detect_lang("plain english text only"), "en")
        masked = mod.mask_code("hello\n\n" + chr(96) * 3 + "python\n# In today's world\n" + chr(96) * 3 + "\n\nworld")
        self.assertNotIn("testament", masked)
        self.assertIn("world", masked)
        self.assertEqual(len(masked), len("hello\n\n" + chr(96) * 3 + "python\n# In today's world\n" + chr(96) * 3 + "\n\nworld"))

    def test_zh_bad_scan_positions_and_patterns(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "zh.md"
            fp.write_text(ZH_BAD, encoding="utf-8")
            before = fp.read_text(encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["lang"], "zh")
            ids = {h["id"] for h in data["hits"]}
            for expected in ("ZH-OPEN", "ZH-L3", "ZH-C1", "ZH-C7", "ZH-C3b", "ZH-C5", "DYN-DASH", "DYN-BOLD"):
                self.assertIn(expected, ids, f"expected {expected} in {sorted(ids)}")
            self.assertEqual(data["summary"]["high"], sum(1 for h in data["hits"] if h["severity"] == "high"))
            self.assertGreaterEqual(data["stats"]["dash_count"], 2)
            self.assertGreaterEqual(data["stats"]["bold_count"], 3)
            # 行号/列号可定位：开头 Zh-OPEN 在第 1 行
            opens = [h for h in data["hits"] if h["id"] == "ZH-OPEN"]
            self.assertTrue(any(h["line"] == 1 for h in opens))
            self.assertTrue(all(h["line"] >= 1 and h["col"] >= 1 for h in data["hits"]))
            # 不修改输入
            self.assertEqual(fp.read_text(encoding="utf-8"), before)
            # json 输出可被再次解析且 total 与 filtered_total 自洽
            self.assertEqual(data["filtered_total"], len(data["hits"]))

    def test_zh_clean_has_no_high_or_medium(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "clean.md"
            fp.write_text(ZH_CLEAN, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp), "--min-severity", "medium"])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["lang"], "zh")
            self.assertEqual(data["summary"]["high"], 0, data["hits"])
            self.assertEqual(data["summary"]["medium"], 0, data["hits"])
            self.assertEqual(data["hits"], [])

    def test_en_bad_scan(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "en.md"
            fp.write_text(EN_BAD, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["lang"], "en")
            ids = {h["id"] for h in data["hits"]}
            for expected in ("EN-C1", "EN-C3", "EN-C4", "EN-C5", "EN-C6", "EN-C7", "EN-A1", "EN-OPEN", "EN-S1"):
                self.assertIn(expected, ids, f"expected {expected} in {sorted(ids)}")
            # 英文弯引号是弱信号；中文弯引号不应被当作问题
            self.assertIn("DYN-QUOTE", {h["id"] for h in data["hits"]}) if "“" in EN_BAD else None
            self.assertNotIn("DYN-QUOTE", ids)
            # 中文自然引号在 zh 下不被标记
            zh_hits = self.mod.scan("他说“这个项目按计划推进”，然后停了一下。", lang="zh")["hits"]
            self.assertNotIn("DYN-QUOTE", {h["id"] for h in zh_hits})

    def test_fail_on_and_min_severity_filter(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "zh.md"
            fp.write_text(ZH_BAD, encoding="utf-8")
            p_hi = run_py(self.script, [str(fp), "--fail-on", "high"])
            self.assertEqual(p_hi.returncode, 1)
            p_none = run_py(self.script, [str(fp)])
            self.assertEqual(p_none.returncode, 0)
            proc, data = call_json(self.script, [str(fp), "--min-severity", "high", "--max-hits", "3"])
            self.assertEqual(proc.returncode, 0)
            self.assertLessEqual(len(data["hits"]), 3)
            self.assertTrue(all(h["severity"] == "high" for h in data["hits"]))
            self.assertTrue(data["truncated"])
            self.assertGreater(data["filtered_total"], len(data["hits"]))

    def test_code_fences_and_inline_code_ignored(self):
        text = ("看代码：\n\n" + chr(96) * 3 + "python\n# In today's world, this serves as a testament to the evolving landscape.\n"
                + "print('此外，至关重要')\n" + chr(96) * 3 + "\n\n正文只有一句话，行内 " + chr(96) + "服务质量：闭环" + chr(96) + " 不算。\n")
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "code.md"
            fp.write_text(text, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["summary"]["high"], 0)
            self.assertEqual(data["summary"]["medium"], 0)
            self.assertEqual(data["hits"], [])

    def test_markdown_format_and_stdin(self):
        p = subprocess.run([sys.executable, str(self.script), "-", "--lang", "zh", "--format", "markdown"],
                           input="值得注意的是，这款产品提供了无缝体验，此外还标志着行业进入新阶段。\n", cwd=str(ROOT), env=base_env(),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(p.returncode, 0)
        self.assertIn("AI 痕迹扫描报告", p.stdout)
        self.assertIn("值得注意的是", p.stdout)
        self.assertIn("无缝", p.stdout)

    def test_missing_or_empty_file_errors(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty.md"
            empty.write_text("   \n", encoding="utf-8")
            self.assertEqual(run_py(self.script, [str(empty)]).returncode, 2)
            self.assertEqual(run_py(self.script, [str(Path(td) / "nope.md")]).returncode, 2)
            self.assertEqual(run_py(self.script, ["--max-hits", "0", str(empty)]).returncode, 2)


# ===========================================================================
# 2. khazix-writer / khazix_lint.py
# ===========================================================================
KHZ_BAD = """# 在当今AI时代，重新定义效率

在当今AI快速发展的时代，随着人工智能技术的不断发展，我们越来越需要重新思考效率。

说白了，这款AI工具本质上是一个革命性的产品——这意味着行业将迎来巨变。

- **第一点：** 它非常强大。
- **第二点：** 它非常高效。
- **第三点：** 它非常智能。
- **第四点：** 它非常易用。

## 一、核心优势

首先，它很快速；其次，它很安全；最后，它很便宜。

我有个朋友用过，他说有一次效果特别好。正如他所说："这玩意太强了"。

---

总的来说，未来可期。
"""

KHZ_GOOD = """# 我把二十个自动写周报的工具都试了一遍，最后只留下一个

故事是这样的。

上周三晚上十点半，我还在改第五版周报，改到第三遍的时候我突然想，这玩意能不能让 AI 来写。

说真的，我以前是最烦周报的那种人。

于是我就去搜了，一口气下了二十个号称能自动写周报的工具，从开源的到一个月三百块的，全装了一遍。

结果你猜怎么着？

坏消息是，十九个都写得很像那么回事，但一看就知道不是人写的。好消息是，真有一个能用。

我先说第一个，一个界面做得特别花哨的国外产品。我晒了数据，它也不问我是哪个部门，直接给我整了一篇两千字的总结，什么闭环、抓手、赋能，全给我安排上了。

我当时就愣住了。

这玩意是帮我写周报，还是帮我辞职啊。

等等，先别笑。后面那个更离谱。

有一个号称免费的，导入在线文档之后给我把待办事项全删了。就剩一句「继续推进相关工作」。

我盯着屏幕看了半天。我寻思了一下我没寻思明白，这跟我自己写的有什么区别。区别可能就是它比我胆子大吧= =

当然，我也不是说这些工具都不行，很多朋友可能不知道，我自己也在摸索，有些想法还不成熟。

但这么多试下来，我算是发现一个规律了。

真正好用的那个，长得特别不起眼。它不追求帮你写完整篇，就做一件事，把你这一天干的事按轻重排个序，然后问你，这几件里哪件真值得写进周报？

你想想看，这个问题其实挺狠的。

因为大部分周报写得水，不是不会写，是这一天真没干啥值得报的。

回到我那天晚上，我用了它之后，周报三千字压到了八百字，领导还回了我一句，这周写得挺清楚。

我盯着那行字看了一会儿，没忍住笑了。

所以你说，AI 到底是在帮我们省时间，还是逼我们想清楚自己到底在忙什么？

可能都有吧。

我先不下了定论，毕竟我也就试了一周。下个月我打算把这二十个再跑一遍，到时候里有意思的，再跟你们聊。

至少今晚，我能早点睡了。

嗯，就这么简单。
"""


class KhazixLintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = KHZ / "scripts" / "khazix_lint.py"
        cls.mod = load_module("khazix_lint_mod", cls.script)

    def test_help_and_markdown_format(self):
        p = run_py(self.script, ["--help"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("khazix_lint.py", p.stdout)
        p = run_py(self.script, ["--format", "markdown"], env_extra=None)
        # 无输入时 stdin 为空 → 退出码 2
        self.assertEqual(p.returncode, 2)

    def test_bad_article_hard_failures(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "bad.md"
            fp.write_text(KHZ_BAD, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertFalse(data["l1"]["pass"])
            self.assertGreaterEqual(data["l1"]["hard_fail"], 8)
            rules = {h["rule"] for h in data["hits"] if h["layer"] == "L1"}
            for r in ("L1-1", "L1-2", "L1-3", "L1-4", "L1-5"):
                self.assertIn(r, rules)
            names = " ".join(h["name"] for h in data["hits"])
            for kw in ("禁用词", "冒号", "破折号", "双引号", "小标题", "bullet", "教科书", "空泛工具名", "假设性例子"):
                self.assertIn(kw, names)
            # L2 信号：口语化不足、缺少自嘲/情绪/疑问/情绪标点
            l2_rules = {h["rule"] for h in data["hits"] if h["layer"] == "L2"}
            self.assertIn("L2-COLLOQ", l2_rules)
            self.assertIn("L2-EMOTION", l2_rules)
            self.assertIn("L2-QUESTION", l2_rules)
            self.assertFalse(data["l2"]["pass"])
            # fail-on high 退出 1；默认 0
            self.assertEqual(run_py(self.script, [str(fp), "--fail-on", "high"]).returncode, 1)
            self.assertEqual(run_py(self.script, [str(fp)]).returncode, 0)
            self.assertTrue(all(v is not None for v in (data["stats"]["dash_count"], data["stats"]["colon_count"])))

    def test_good_article_passes_l1_and_l2(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "good.md"
            fp.write_text(KHZ_GOOD, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(data["l1"]["pass"], [h for h in data["hits"] if h["layer"] == "L1"])
            self.assertTrue(data["l2"]["pass"], [h for h in data["hits"] if h["layer"] == "L2"])
            self.assertGreaterEqual(data["stats"]["colloquial_distinct"], 8)
            self.assertGreaterEqual(data["stats"]["short_standalone_paragraphs"], 3)
            self.assertGreaterEqual(data["stats"]["question_marks"], 1)
            self.assertGreaterEqual(data["stats"]["emotion_punct"], 1)
            self.assertEqual(data["stats"]["headings"], 1)  # 仅标题行
            self.assertEqual(run_py(self.script, [str(fp), "--fail-on", "high"]).returncode, 0)
            self.assertEqual(run_py(self.script, [str(fp), "--fail-on", "medium"]).returncode, 0)

    def test_code_fence_urls_and_exemptions_ignored(self):
        text = ("# 一篇正常的稿子\n\n" + chr(96) * 3 + "text\n说白了：本质上——这是一个「AI 工具」。\n"
                + chr(96) * 3 + "\n\n你想想看，参考资料在 https://example.com/a:b 这里。\n\n"
                "我当时就愣住了。\n\n嗯，就这么简单，值了。\n")
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "fence.md"
            fp.write_text(text, encoding="utf-8")
            proc, data = call_json(self.script, [str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(data["l1"]["pass"], [h for h in data["hits"] if h["layer"] == "L1"])
            self.assertNotIn("说白了", json.dumps([h for h in data["hits"] if h["layer"] == "L1"], ensure_ascii=False))

    def test_second_level_heading_flagged_but_title_line_allowed(self):
        res = self.mod.lint("# 标题行\n\n正文第一段，说真的，这玩意挺好用。\n\n## 小标题\n\n我当时就愣住了。\n")
        heads = [h for h in res["hits"] if h["name"] == "正文小标题"]
        self.assertEqual(len(heads), 1)
        self.assertEqual(heads[0]["line"], 5)

    def test_empty_and_missing_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty.md"
            empty.write_text(" \n", encoding="utf-8")
            self.assertEqual(run_py(self.script, [str(empty)]).returncode, 2)
            self.assertEqual(run_py(self.script, [str(Path(td) / "no.md")]).returncode, 2)


# ===========================================================================
# 3. content-rewriter / copy_audit.py
# ===========================================================================
SOURCE_TEXT = "我们团队一共 12 人，过去每周平均花 2 小时写周报，改用三栏模板后降到 20 分钟。详细数据见 https://example.com/report 。\n"
OUT_GOOD = "团队现在有 12 位同事。以前每个人一周要拿出 2 小时来写周报，换成三栏模板以后，这件事压缩到了 20 分钟。完整记录放在 https://example.com/report 。\n"
OUT_BAD = "团队现在有 15 位同事。以前每个人一周要拿出 2 小时写周报，换成四栏模板以后效率提升到 10 分钟。\n"
OUT_SHRINK = "团队有 12 人，用三栏模板后每周写周报从 2 小时降到 20 分钟。\n"


class CopyAuditRewriteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = CRW / "scripts" / "copy_audit.py"

    def _files(self, td, src=SOURCE_TEXT, out=OUT_GOOD):
        s = Path(td) / "src.txt"
        o = Path(td) / "out.txt"
        s.write_text(src, encoding="utf-8")
        o.write_text(out, encoding="utf-8")
        return s, o

    def test_help(self):
        p = run_py(self.script, ["--help"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("rewrite", p.stdout)
        self.assertIn("package", p.stdout)
        p = run_py(self.script, ["rewrite", "--help"])
        self.assertEqual(p.returncode, 0)
        p = run_py(self.script, ["package", "--help"])
        self.assertEqual(p.returncode, 0)

    def test_rewrite_good_passes(self):
        with tempfile.TemporaryDirectory() as td:
            s, o = self._files(td)
            proc, data = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o),
                                                 "--mode", "rewrite", "--keep-term", "三栏模板"])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["verdict"], "pass")
            self.assertEqual(data["warnings"], [])
            self.assertEqual(data["numbers"]["added"], [])
            self.assertEqual(data["numbers"]["dropped"], [])
            self.assertTrue(data["terms"][0]["in_output"])
            self.assertLess(data["bigram_overlap"], 0.9)
            self.assertTrue(data["target_ok"])
            self.assertEqual(run_py(self.script, ["rewrite", "--source", str(s), "--output", str(o),
                                                  "--mode", "rewrite", "--strict"]).returncode, 0)

    def test_rewrite_bad_flags_drift_and_length(self):
        with tempfile.TemporaryDirectory() as td:
            s, o = self._files(td, out=OUT_BAD)
            proc, data = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o),
                                                 "--mode", "rewrite", "--keep-term", "三栏模板", "--strict"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(data["verdict"], "needs_review")
            codes = {w["code"] for w in data["warnings"]}
            for expected in ("LENGTH-MODE", "NUM-ADDED", "NUM-DROPPED", "URL-LOST", "TERM-MISSING"):
                self.assertIn(expected, codes)
            self.assertIn("15", data["numbers"]["added"])
            self.assertIn("12", data["numbers"]["dropped"])

    def test_shrink_mode_and_target_chars(self):
        with tempfile.TemporaryDirectory() as td:
            s, o = self._files(td, out=OUT_SHRINK)
            proc, data = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o),
                                                 "--mode", "shrink", "--target-chars", "30", "--tolerance", "0.1"])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["verdict"], "pass", data["warnings"])
            self.assertTrue(data["numbers"]["dropped"] == [])  # 数字都在
            # 目标字数不达标 → warning，strict 退出 1
            proc2, data2 = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o),
                                                   "--mode", "shrink", "--target-chars", "100", "--strict"])
            self.assertEqual(proc2.returncode, 1)
            self.assertEqual({w["code"] for w in data2["warnings"]}, {"LENGTH-TARGET"})

    def test_expand_mode_added_numbers_warn(self):
        with tempfile.TemporaryDirectory() as td:
            s = Path(td) / "src.txt"
            o = Path(td) / "out.txt"
            s.write_text("我们把流程从 4 步减到 2 步，每周省下 3 小时。", encoding="utf-8")
            o.write_text("我们把审批流程从 4 步减到了 2 步。按团队 30 人的规模算，现在每周能省下大约 3 小时，一个月就是 12 小时。"
                         "这道流程过去卡在财务复核这一环，每次都要等上两个工作日。", encoding="utf-8")
            proc, data = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o), "--mode", "expand"])
            self.assertEqual(proc.returncode, 0)
            codes = {w["code"] for w in data["warnings"]}
            self.assertIn("NUM-ADDED", codes)
            self.assertIn("30", data["numbers"]["added"])
            self.assertIn("30", data["numbers"]["added"])  # 新增事实线索必须提示

    def test_style_overlap_high(self):
        with tempfile.TemporaryDirectory() as td:
            s, o = self._files(td, out=SOURCE_TEXT)
            proc, data = call_json(self.script, ["rewrite", "--source", str(s), "--output", str(o), "--mode", "style"])
            self.assertEqual(proc.returncode, 0)
            self.assertIn("OVERLAP-HIGH", {w["code"] for w in data["warnings"]})
            self.assertGreater(data["bigram_overlap"], 0.9)

    def test_missing_or_empty_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            s, o = self._files(td)
            self.assertEqual(run_py(self.script, ["rewrite", "--source", str(Path(td) / "no.txt"), "--output", str(o)]).returncode, 2)
            e = Path(td) / "empty.txt"
            e.write_text("", encoding="utf-8")
            self.assertEqual(run_py(self.script, ["rewrite", "--source", str(s), "--output", str(e)]).returncode, 2)
            self.assertEqual(run_py(self.script, ["package", "--file", str(Path(td) / "no.md")]).returncode, 2)


# ---------- 分发包夹具 -------------------------------------------------------
GOOD_PACKAGE = """# 多平台分发方案｜把周报从两小时压到二十分钟

## 一、母稿资产卡

- **原文主题**：一位运营主管分享如何借助一张三栏周报模板，把每周写周报的时间从 2 小时降到 20 分钟。
- **核心主线**：周报写得慢，通常不是不会写，而是没有先定“这周哪件事值得写”；先定一件事，再按“结果—数据—下一步”三栏展开。
- **目标受众**：需要每周写周报、但总觉得没东西可写或写得很慢的职场人。
- **关键信息**：主角团队共 12 人；过去每人每周平均花 2 小时写周报；改用三栏模板后平均 20 分钟；按“结果—数据—下一步”三栏填写；核心是先用一句话回答“这周哪件事最值得写”。
- **可分发切口**：小红书切“周报提速的具体做法”；公众号切“为什么周报总是写成流水账”；短视频切“周五晚上改周报的痛点场景”；微博切“周报到底该不该写那么长”的讨论。
- **情绪/冲突**：周五晚上还在改周报的烦躁；写了很多却没人看的挫败。
- **方法/建议**：三栏模板、先定一件事再动笔、数据只留关键一项、下一步写清负责人和时间。
- **必须保留**：三栏模板名称“结果—数据—下一步”；时间数字 2 小时与 20 分钟；团队规模 12 人；不承诺所有团队都能达到同样效果。
- **风险与待确认**：20 分钟是团队内部 12 人的平均自测数据，不是外部研究结论；不同岗位、不同汇报对象会有差异。

---

## 二、分发策略总览

| 平台 | 分发角色 | 核心切口 | 成品模块 | 发布优先级 |
| --- | --- | --- | --- | --- |
| 小红书 | 这和我有什么关系 | 周五晚上不想改周报？分享一个三栏提速做法 | 标题备选 / 正文 / 配图建议 | 主发 |
| 公众号 | 这件事为什么重要 | 周报写成流水账，问题往往出在动笔之前 | 标题与摘要 / 正文 | 主发 |
| 短视频 | 为什么我要继续看 | 周五 21:47 还在改周报的现场 | 标题与封面文案 / 创意策略 / 分镜表 | 次发 |
| 微博 | 这件事值得怎么讨论 | 周报是写给领导看，还是写给自己理清思路 | 微博正文 / 互动引导 | 次发 |

---

## 三、小红书版本

### 1. 标题备选
- 周五别再花两小时改周报了
- 周报提速：先定一件事再动笔
- 写周报最难的，其实不是写
- 我们团队把周报压到了 20 分钟
- 三栏周报模板，打工人可以直接抄

### 2. 正文
周五晚上九点，你还在改第五版周报？

我之前也这样。写了很多，领导看完只回一句“然后呢”。

后来我们团队 12 个人换成了一张三栏周报模板，平均写周报的时间从 2 小时降到 20 分钟。不是靠写得更快，而是动笔前多问了自己一句：这周哪件事最值得写？

模板只有三栏：
第一栏写结果，一句话说清做成了什么；
第二栏放数据，只留最关键的那一项；
第三栏写下一步，负责人和时间都写明白。

最容易踩的坑是故事写得很多，结果却要领导自己找。先确定结果，再补数据，最后写下一步，顺序反过来就会变成流水账。

写周报之前，先拿一张纸回答“这周哪件事最值得写”。如果答不上来，可能不是周报的问题，是这周真的没有推进值得汇报的事。

周末不加班的那点轻松，往往就是从周五晚上少改两版周报开始的。先别急着追求完美，把最值得写的那件事写清楚，剩下的交给时间。

你们写周报最头疼哪一步？评论区聊聊，我会整理下篇。

#周报 #职场效率 #工作方法 #打工人 #向上管理

### 3. 配图与封面建议
- 封面文案“三栏周报法”+ 一张周五晚电脑屏幕的对比图；建议 3:4 竖版，以下均为建议，未生成图片。
- 图 2：三栏模板手绘示意（结果 / 数据 / 下一步），可用文字卡片；图 3：改前改后的周报片段对比（用虚构示例并标注“示例”）。

---

## 四、公众号版本

### 1. 标题与摘要
- 标题：周报写成流水账，问题往往出在动笔之前
- 摘要：不用写得更快，先想清楚这周哪件事值得写。分享一个三栏模板和团队 12 人的试用结果。
- 备选标题：别急着写周报，先回答这一个问题
- 备选标题：从 2 小时到 20 分钟，一张三栏模板的用法

### 2. 正文
周五晚上十点半，我合上电脑之前又打开了周报文档。这已经是第五版，字数一次比一次多，可我自己也说不清这一周到底做成了什么。

后来我发现，写周报慢，大多不是写得慢，而是动笔前没有想清楚：这周哪件事值得写。

我们团队一共 12 个人，过去每人每周平均要花 2 小时写周报。换成一张三栏模板之后，平均时间降到了 20 分钟。这 20 分钟不是省在打字上，而是省在了前面的判断。

#### 先定一件事，再动笔

三栏模板看上去简单，难的是第一句。很多人一打开文档就从周一写到周五，做了什么、开了什么会、回了哪些消息，全都记上。交上去像一份日程流水账，读的人却找不到重点。

我后来要求大家先不打开文档，在便签上写一句话：这周哪件事最值得写。写不出来，就先去找今天真正让你有成就感的那件事；实在没有，那周报本来也应该如实一点。

为什么是“一件事”而不是“几件事”？因为周报的读者通常只花一两分钟扫一遍。你把三件事并列，等于让读者替你排序；你先定一件，再给两个证据，读者才知道该记住什么。

#### 三栏：结果、数据、下一步

第一栏写结果。不要写“推进了某某项目”，而是写“把某个流程的审批节点从四步减到两步”。结果要能让一个没参加你会议的人看懂。

第二栏放数据。只留最关键的一项，比如“平均耗时从 2 小时降到 20 分钟”或“返工次数减少了多少”。数据必须来自你真实的记录，没有就写观察，不要编一个好看的数字。

第三栏写下一步。负责人和时间都写明白：下周谁在什么时间前完成什么。这一栏决定了周报不只是汇报，而是下周的约定。

#### 为什么有效，以及它不解决什么

它有效，是因为把“写”变成了“判断加填空”。先回答最值得写的一件事，剩下的内容自然围绕它展开；三栏只是把这个思考顺序固定下来。

但它不解决所有问题。如果你的岗位本来就需要记录大量过程性工作，或者你的汇报对象更关心过程细节，三栏模板可能太简略，需要自己加一栏过程记录。另外，20 分钟是团队内部 12 个人的平均自测数据，不是外部研究，换一个团队、换一个岗位，结果会有差异。

写作这件事也是一样。工具和方法能帮你省下时间，但省下来的时间拿去做什么，是每个人自己的选择。你可以拿去陪家人吃一顿饭，可以拿去把这个季度一直拖着没读的那本书读完，也可以只是发呆。周报写得快一点，生活未必就会立刻变好，但至少周五晚上十点半，你不用再对着一个空白的文档发愁。

周报到底是写给谁看的？我的看法是，先写给自己，把这一周理清楚；再写给需要知道你进展的人。两者顺序反了，周报就会变成一份自己也不想再读的表格。下次写周报之前，不妨先试一次：在打开文档前，先回答“这周哪件事最值得写”。如果它帮你省下了周五晚上的半小时，也欢迎告诉我。

---

## 五、短视频版本

### 1. 标题与封面文案
- 平台标题：周五晚上还在改周报？先回答这一个问题
- 平台标题：从 2 小时到 20 分钟，三栏周报模板怎么用
- 平台标题：周报总被说没重点？问题可能出在第一句
- 封面文案：周五还在改周报？
- 封面文案：周报先定一件事

### 2. 创意策略
- **创意切入**：周五晚上反复改周报的烦躁现场 + 一个能立刻试的三栏方法
- **前 3 秒钩子**：闹钟显示周五 21:47，主角在删改第五版周报，屏幕字幕弹出
- **情绪弧线**：烦躁 → 共鸣 → 发现 → 轻松 → 想试试
- **视觉关键词**：夜灯、电脑屏幕、便签、手写三栏、完成后的时钟
- **目标时长**：30s
- **主发平台/比例**：抖音 / 视频号；9:16 竖版

### 3. 分镜表
| 镜号 | 时长 | 景别 | 机位 | 画面内容 | 台词 | 音效/花字 |
| --- | --- | --- | --- | --- | --- | --- |
| 01 | 3s | 特写 | 平视固定 | 电脑右下角时间周五 21:47，手在键盘上删掉一行字 | 周五晚上九点多，你还在改周报？ | 键盘声；花字「第五版周报」 |
| 02 | 4s | 中景 | 轻推 | 主角靠在椅背上，看着满屏文字叹气 | 我以前也这样，写了很多，领导只回一句然后呢。 | 叹气声；BGM 轻节奏起 |
| 03 | 4s | 特写 | 俯拍 | 便签上写下一行字，笔尖停在句号上 | 后来发现，写周报慢，是动笔前少问了一句。 | 笔尖声；花字「先定一件事」 |
| 04 | 5s | 中景 | 平视固定 | 主角在纸上画三栏，依次写下结果、数据、下一步 | 这周哪件事最值得写？先定一件事，再按三栏填。 | 翻纸声；花字「结果 / 数据 / 下一步」 |
| 05 | 5s | 特写 | 轻推 | 镜头扫过三栏示例，手指点在第二栏的数据上 | 第一栏写结果，第二栏只留一个关键数据，第三栏写清谁在什么时候做完什么。 | 轻敲声；花字「只留一个关键数据」 |
| 06 | 5s | 中景 | 轻推 | 电脑屏幕上的周报缩短成一页，时钟显示 22:07 | 我们团队 12 个人试下来，平均从 2 小时降到了 20 分钟。 | 完成音效；花字「2 小时 → 20 分钟」 |
| 07 | 4s | 近景 | 平视固定 | 主角合上电脑，看向镜头，拿起便签 | 下一次写周报前，先拿张便签回答这个问题。 | BGM 收束；花字「先定一件事」 |
| 08 | 3s | 特写 | 俯拍 | 便签翻面，露出评论区提示的手写卡片 | 你们周报最头疼哪一步？评论区聊聊。 | 花字「评论区聊聊」 |

---

## 六、微博版本

### 1. 微博正文
周报是写给领导看，还是写给自己理清思路？

我越来越觉得，写周报慢，问题往往不在写，而在动笔前没先定“这周哪件事最值得写”。我们团队 12 个人换了三栏模板，平均写周报时间从 2 小时降到 20 分钟：结果、数据、下一步，每栏只留最关键的内容。

不过它也不是万能。如果你的汇报对象更关心过程，可能还得加一栏记录。20 分钟只是团队内部自测，不是对所有人的承诺。

你写周报时最头疼哪一步？是没东西写，还是写了没人看？#周报# #职场#

### 2. 互动引导
- 你写周报时最头疼哪一步：没东西写 / 写了没人看 / 改很多版 / 其他？
- 你的周报是写给领导看，还是先写给自己理清思路？

---

## 七、统一发布检查

| 检查项 | 结果 / 说明 |
| --- | --- |
| 事实边界 | 全部来自用户母稿：团队 12 人、2 小时、20 分钟、三栏模板。20 分钟为团队内部平均自测，不是外部研究结论，已在公众号与微博中标注差异。未新增人物经历、用户评价、外部数据或截图。 |
| 合规红线 | 未使用绝对化或效果承诺；不承诺所有团队都能达到同样效果；无医疗、金融等敏感内容；无商业合作；AI 辅助生成内容请按平台要求标识。 |
| 平台核对 | 小红书标题 5 个、正文约 600 字、标签 5 个；公众号标题 1 个、摘要约 50 字、正文约 1300 字；短视频标题 3 个、封面文案 2 个、8 镜约 33 秒；微博单条约 240 字、话题 2 个。脚本 copy_audit 已核对。 |
| 各平台一致性 | 时间 2 小时/20 分钟、团队 12 人、三栏模板名称各平台一致；微博省略了具体步骤，但结论与边界一致。 |
| 待用户确认 | 配图均为建议，需用户自行制作；真实产品截图、团队照片若要用需用户提供；发布前请确认“12 人/2 小时/20 分钟”数据与团队实际情况一致。 |
| 配图说明 | 本分发包未生成任何图片；小红书封面与内文图、短视频封面均为建议；概念画面标注示意。 |
"""


BAD_PACKAGE = """# 多平台分发方案｜问题样本

## 一、母稿资产卡
- 原文主题：测试。
- 核心主线：测试主线。
- 关键信息：团队 12 人，转化率 30%。
- 必须保留：品牌名。

## 二、分发策略总览
| 平台 | 角色 |
| --- | --- |
| 小红书 | 种草 |
| 公众号 | 深度 |

## 三、小红书版本

### 1. 标题备选
- 这是一个超过二十个字的特别特别长的小红书标题用来测试字数限制
- 短标题

### 2. 正文
**加粗的正文**，全网最低价，保证有效，第一品牌，转化率 99%，还有 {{主题}} 没填。 #一 #二

## 四、公众号版本

### 1. 标题与摘要
- 标题：一个标题
- 摘要：这段摘要故意写得非常非常长，用来测试超过一百二十字的情况，看看脚本会不会提示摘要太长。我们在写摘要的时候应该用一两句话说清楚读者读完能得到什么，而不是把正文的每一段都压缩一遍塞进来，那样摘要是放不下的，也会让分享卡片上的文字被平台截断，所以这里再补一句话确保长度超过限制，让测试能够稳定触发这个告警。

### 2. 正文
这里只有很短的一段正文，含有 **Markdown 加粗**，还提到了 88% 这个母稿里没有的数字。

## 五、短视频版本

### 1. 标题与封面文案
- 平台标题：这是一条超过五十五个字的平台标题这条平台标题故意写得很长很长很长很长很长很长很长很长很长很长很长很长真的非常非常长
- 封面文案：这个封面文案明显超过了二十个字的限制真的有点太长了吧

### 2. 分镜表
| 镜号 | 时长 | 画面内容 | 台词 |
| --- | --- | --- | --- |
| 01 | 5s | 画面一 | 台词一 |
| 02 | 5s | 画面二 | 台词二 |

## 六、微博版本

### 1. 微博正文
#话题一# #话题二# #话题三# #话题四# 短微博。 这里有一个母稿没有的数字 66。

### 2. 互动引导
- 你怎么看？

## 七、统一发布检查
- 待确认。
"""


class CopyAuditPackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = CRW / "scripts" / "copy_audit.py"
        cls.mod = load_module("copy_audit_mod", cls.script)

    def test_help(self):
        p = run_py(self.script, ["package", "--help"])
        self.assertEqual(p.returncode, 0)
        self.assertIn("--strict", p.stdout)

    def test_valid_package_passes_strict(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "pkg.md"
            fp.write_text(GOOD_PACKAGE, encoding="utf-8")
            proc = run_py(self.script, ["package", "--file", str(fp), "--strict"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("结论: ✅ 通过", proc.stdout)
            proc2, data = call_json(self.script, ["package", "--file", str(fp)])
            self.assertEqual(proc2.returncode, 0)
            self.assertEqual(data["verdict"], "pass", [i for i in data["issues"] if i["level"] in ("warn", "error")])
            self.assertEqual(data["summary"]["error"], 0)
            self.assertEqual(data["summary"]["warn"], 0)
            self.assertEqual(set(data["platforms"]), {"xhs", "wechat", "shortvideo", "weibo"})
            m = data["metrics"]
            self.assertEqual(m["xhs"]["titles"], 5)
            self.assertLessEqual(m["xhs"]["max_title_len"], 20)
            self.assertLessEqual(m["xhs"]["body_chars"], 1000)
            self.assertGreaterEqual(m["xhs"]["body_chars"], 300)
            self.assertTrue(3 <= m["xhs"]["tags"] <= 8)
            self.assertEqual(m["wechat"]["main_titles"], 1)
            self.assertLessEqual(m["wechat"]["summary_len"], 120)
            self.assertGreaterEqual(m["wechat"]["body_chars"], 1000)
            self.assertEqual(m["shortvideo"]["platform_titles"], 3)
            self.assertEqual(m["shortvideo"]["cover_titles"], 2)
            sb = m["shortvideo"]["storyboard"]
            self.assertEqual(sb["cols"], 7)
            self.assertEqual(sb["rows"], 8)
            self.assertGreaterEqual(sb["duration_s"], 25)
            self.assertLessEqual(sb["duration_s"], 35)
            self.assertEqual(m["weibo"]["mode"], "single")
            self.assertLessEqual(m["weibo"]["chars"], 2000)
            self.assertEqual(m["weibo"]["topics"], 2)

    def test_bad_package_reports_expected_issues(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "bad.md"
            fp.write_text(BAD_PACKAGE, encoding="utf-8")
            proc, data = call_json(self.script, ["package", "--file", str(fp), "--strict"])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(data["verdict"], "needs_review")
            issues = data["issues"]
            by_rule = {}
            for it in issues:
                by_rule.setdefault(it["rule"], []).append(it)
            # 标题过长、数量不足、正文加粗/过短、tags 不足
            self.assertIn("TITLE-LEN", by_rule, by_rule.keys())
            self.assertIn("TITLE-COUNT", by_rule)
            self.assertIn("BODY-LEN", by_rule)
            self.assertIn("TAGS", by_rule)
            self.assertIn("MARKDOWN", by_rule)
            # 公众号：缺摘要长度（太短只是 info；这里用 >120 才 warn 另行测）、加粗、数字漂移
            self.assertIn("NUM-DRIFT", by_rule)
            # 短视频：标题超长、封封面超20、列数不为7、镜头数不匹配
            self.assertIn("COVER-LEN", by_rule)
            self.assertIn("STORYBOARD", by_rule)
            sb_metrics = data["metrics"]["shortvideo"]["storyboard"]
            self.assertEqual(sb_metrics["cols"], 4)
            self.assertEqual(sb_metrics["rows"], 2)
            # 微博：话题超过 3 个；正文含数字 66 漂移
            self.assertIn("TOPICS", by_rule)
            # 绝对化/承诺性用语
            abs_msgs = " ".join(i["message"] for i in by_rule.get("ABSOLUTE", []))
            for kw in ("全网最", "保证有效", "第一品牌"):
                self.assertIn(kw, abs_msgs)
            # 占位符
            self.assertIn("PLACEHOLDER", by_rule)
            ph = " ".join(i["message"] for i in by_rule["PLACEHOLDER"])
            self.assertIn("{{主题}}", ph)
            # 缺少 --- 分隔
            self.assertIn("SEPARATOR", by_rule)
            # 缺少统一发布检查内容过少
            self.assertIn("CHECK-THIN", by_rule)

    def test_missing_sections_and_modules(self):
        text = """# 方案

## 一、小红书版本

### 1. 标题备选
- 这是一个正常长度标题

### 2. 正文
这里是一段正常的小红书正文，长度足够用来测试结构告警，没有加粗也没有标签。内容就是简单描述一下今天发生的事情和一点感受，读起来自然就好，不需要特别长，但也不能短到无法判断。再补一句让正文更充实一些，确保超过一百五十个字的分界线，让过短告警不出现。写到这里应该差不多了，继续补充一点日常观察：下雨天出门带伞，地铁里人很多，到公司以后喝了一杯热茶，下午把待办清单上的事情一件件划掉，回家路上买了点水果，晚上早点休息。就这样，平平安安的一天。

## 二、公众号版本

### 1. 正文
只有正文，没有标题和摘要模块。
"""
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "missing.md"
            fp.write_text(text, encoding="utf-8")
            proc, data = call_json(self.script, ["package", "--file", str(fp)])
            self.assertEqual(proc.returncode, 0)
            rules = {i["rule"] for i in data["issues"]}
            self.assertIn("MISSING-MOTHER", rules)
            self.assertIn("MISSING-STRATEGY", rules)
            self.assertIn("MISSING-CHECK", rules)
            self.assertIn("SEPARATOR", rules)
            # 公众号缺标题与摘要模块
            self.assertIn("MODULE", rules)
            self.assertFalse(data["verdict"] == "pass")

    def test_parser_units(self):
        mod = self.mod
        self.assertEqual(mod.classify_section("三、小红书版本"), "xhs")
        self.assertEqual(mod.classify_section("四、公众号版本"), "wechat")
        self.assertEqual(mod.classify_section("五、短视频版本"), "shortvideo")
        self.assertEqual(mod.classify_section("六、微博版本"), "weibo")
        self.assertEqual(mod.classify_section("七、知乎版本"), "zhihu")
        self.assertEqual(mod.classify_section("一、母稿资产卡"), "mother")
        self.assertEqual(mod.classify_section("二、分发策略总览"), "strategy")
        self.assertEqual(mod.classify_section("八、统一发布检查"), "check")
        self.assertEqual(mod.classify_module("1. 标题备选"), "title")
        self.assertEqual(mod.classify_module("2. 正文"), "body")
        self.assertEqual(mod.classify_module("3. 分镜表"), "storyboard")
        self.assertEqual(mod.classify_module("1. 标题与摘要"), "title")
        self.assertEqual(mod.classify_module("3. 配图与封面建议"), "visual")
        header, data = mod.parse_storyboard("| 镜号 | 时长 | 景别 | 机位 | 画面内容 | 台词 | 音效/花字 |\n| --- | --- | --- | --- | --- | --- | --- |\n| 01 | 3s | 特写 | 固定 | 画面 | 台词 | 无 |\n")
        self.assertEqual(len(header), 7)
        self.assertEqual(len(data), 1)
        self.assertEqual(mod.expected_shots(15)[:2], (4, 6))
        self.assertEqual(mod.expected_shots(30)[:2], (7, 10))
        self.assertEqual(mod.expected_shots(60)[:2], (12, 18))
        self.assertEqual(mod.expected_shots(90)[:2], (18, 24))

    def test_weibo_multi_and_shortvideo_oral(self):
        text = GOOD_PACKAGE.replace("""### 1. 微博正文
周报是写给领导看，还是写给自己理清思路？

我越来越觉得，写周报慢，问题往往不在写，而在动笔前没先定“这周哪件事最值得写”。我们团队 12 个人换了三栏模板，平均写周报时间从 2 小时降到 20 分钟：结果、数据、下一步，每栏只留最关键的内容。

不过它也不是万能。如果你的汇报对象更关心过程，可能还得加一栏记录。20 分钟只是团队内部自测，不是对所有人的承诺。

你写周报时最头疼哪一步？是没东西写，还是写了没人看？#周报# #职场#""",
"""### 1. 微博正文
1. 周报是写给领导看，还是写给自己理清思路？我们团队 12 个人换了三栏模板，平均写周报时间从 2 小时降到 20 分钟。 #周报#
2. 三栏分别是结果、数据、下一步。数据只留最关键的一项，下一步写清负责人和时间。 #职场#
3. 但它不是万能的，汇报对象更关心过程时可能还得加一栏。20 分钟只是团队内部自测，不是对所有人的承诺。""")
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "weibo_multi.md"
            fp.write_text(text, encoding="utf-8")
            proc, data = call_json(self.script, ["package", "--file", str(fp)])
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(data["metrics"]["weibo"]["mode"], "multi")
            self.assertEqual(data["metrics"]["weibo"]["items"], 3)
            self.assertGreater(data["metrics"]["weibo"]["chars"], 100)
            self.assertEqual(data["metrics"]["weibo"]["topics"], 2)

    def test_storyboard_shot_count_mismatch(self):
        table = ("| 镜号 | 时长 | 景别 | 机位 | 画面内容 | 台词 | 音效/花字 |\n"
                 "| --- | --- | --- | --- | --- | --- | --- |\n"
                 "| 01 | 30s | 特写 | 固定 | 画面一 | 台词一 | 无 |\n"
                 "| 02 | 30s | 特写 | 固定 | 画面二 | 台词二 | 无 |\n")
        bad = re.sub(r"(### 3\. 分镜表\n)(.*?)(\n---)", lambda m: m.group(1) + table + m.group(3), GOOD_PACKAGE, count=1, flags=re.S)
        self.assertNotEqual(bad, GOOD_PACKAGE)
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "shots.md"
            fp.write_text(bad, encoding="utf-8")
            proc, data = call_json(self.script, ["package", "--file", str(fp)])
            msgs = [i["message"] for i in data["issues"] if i["rule"] == "STORYBOARD"]
            self.assertTrue(any("镜头数 2" in m and "60s" in m for m in msgs), msgs)
            self.assertTrue(any("仅 2 行镜头" in m for m in msgs), msgs)
            self.assertEqual(data["metrics"]["shortvideo"]["storyboard"]["rows"], 2)
            self.assertEqual(data["metrics"]["shortvideo"]["storyboard"]["duration_s"], 60.0)



# ===========================================================================
# 4. Word 导出脚本（依赖随包 guncat_office；不可用时 skip）
# ===========================================================================
class DocxExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.has_guncat = guncat_available()

    def _env(self):
        return {"PYTHONPATH": str(GUNCAT_PKGS) + os.pathsep + os.environ.get("PYTHONPATH", "")}

    def test_article_to_docx_parse_unit(self):
        mod = load_module("article_to_docx_mod", KHZ / "scripts" / "article_to_docx.py")
        text = "# 我的标题\n\n第一段第一行。\n第一段第二行。\n\n- 要点一\n- 要点二\n\n> 一句引用\n\n【配图建议：封面用暖色】\n\n## 小标题\n\n第二段。\n"
        title, blocks = mod.parse_article(text)
        self.assertEqual(title, "我的标题")
        kinds = [k for k, _ in blocks]
        self.assertEqual(kinds, ["p", "bullets", "quote", "callout", "h2", "p"])
        self.assertEqual(blocks[0][1], "第一段第一行。第一段第二行。")
        self.assertEqual(blocks[1][1]["items"], ["要点一", "要点二"])
        self.assertEqual(blocks[3][1][0], "配图建议")
        with self.assertRaises(ValueError):
            mod.parse_article("没有标题的正文。\n")

    def test_article_to_docx_integration(self):
        if not self.has_guncat:
            self.skipTest("guncat_office / python-docx 在本机不可用，跳过 Word 集成测试")
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "article.md"
            md.write_text(KHZ_GOOD, encoding="utf-8")
            out = Path(td) / "文章.docx"
            p = run_py(KHZ / "scripts" / "article_to_docx.py",
                       [str(md), "--out", str(out), "--author", "卡兹克", "--date", "2026-12-24"],
                       cwd=ROOT, env_extra=self._env(), timeout=240)
            self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)
            self.assertIn("ok=True", p.stdout)
            self.assertTrue(out.is_file() and out.stat().st_size > 20000)
            with zipfile.ZipFile(out) as zf:
                names = zf.namelist()
                self.assertIn("word/document.xml", names)
                xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("我把二十个自动写周报的工具都试了一遍", xml)
                self.assertIn("故事是这样的", xml)
            self.assertTrue((Path(td) / "docx_qa_report.md").is_file())
            qa = (Path(td) / "docx_qa_report.md").read_text(encoding="utf-8")
            self.assertIn("通过", qa)
            self.assertTrue((Path(td) / "文章_preview").is_dir())

    def test_article_missing_title_errors(self):
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "notitle.md"
            md.write_text("只有正文，没有标题。\n", encoding="utf-8")
            p = run_py(KHZ / "scripts" / "article_to_docx.py", [str(md)], cwd=ROOT, env_extra=self._env())
            self.assertEqual(p.returncode, 2)
            self.assertIn("未找到文章标题", p.stderr)

    def test_package_to_docx_parse_unit(self):
        mod = load_module("package_to_docx_mod", CRW / "scripts" / "package_to_docx.py")
        text = ("# 方案标题\n\n## 一、母稿资产卡\n\n- 条目一\n- 条目二\n\n---\n\n## 二、小红书版本\n\n"
                "### 1. 标题\n\n- 标题甲\n\n### 2. 分镜表\n\n| 镜号 | 时长 | 景别 | 机位 | 画面内容 | 台词 | 音效/花字 |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n| 01 | 3s | 特写 | 固定 | 画面 | 台词 | 无 |\n")
        title, blocks = mod.parse_markdown(text)
        self.assertEqual(title, "方案标题")
        kinds = [k for k, _ in blocks]
        self.assertEqual(kinds.count("h1"), 2)
        self.assertEqual(kinds.count("h2"), 2)
        self.assertEqual(kinds.count("table"), 1)
        self.assertEqual(kinds.count("bullets"), 2)
        t = [b for k, b in blocks if k == "table"][0]
        self.assertEqual(len(t["headers"]), 7)
        self.assertEqual(len(t["rows"]), 1)
        widths, fs = mod.table_layout(t["headers"], t["rows"])
        self.assertEqual(len(widths), 7)
        self.assertLess(fs, 9.0)

    def test_package_to_docx_integration(self):
        if not self.has_guncat:
            self.skipTest("guncat_office / python-docx 在本机不可用，跳过 Word 集成测试")
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "package.md"
            md.write_text(GOOD_PACKAGE, encoding="utf-8")
            out = Path(td) / "分发方案.docx"
            p = run_py(CRW / "scripts" / "package_to_docx.py",
                       [str(md), "--out", str(out), "--title", "多平台分发方案｜把周报从两小时压到二十分钟",
                        "--author", "内容团队", "--date", "2026-12-24", "--no-preview"],
                       cwd=ROOT, env_extra=self._env(), timeout=240)
            self.assertEqual(p.returncode, 0, p.stdout + "\n" + p.stderr)
            self.assertIn("ok=True", p.stdout)
            self.assertTrue(out.is_file() and out.stat().st_size > 20000)
            with zipfile.ZipFile(out) as zf:
                xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("母稿资产卡", xml)
                self.assertIn("小红书版本", xml)
                self.assertIn("分镜表", xml)
                self.assertGreaterEqual(xml.count("<w:tbl>"), 3)
            qa = (Path(td) / "docx_qa_report.md").read_text(encoding="utf-8")
            self.assertIn("通过", qa)


# ===========================================================================
# 5. 技能契约（frontmatter / 资源 / 长度）— 复用 tooling/skills.py
# ===========================================================================
class SkillContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools_dir = ROOT / "tooling"
        if not (tools_dir / "skills.py").is_file():
            raise unittest.SkipTest("tooling/skills.py 不存在，跳过契约测试")
        try:
            cls.skills_mod = load_module("guncat_skills_mod", tools_dir / "skills.py")
        except Exception as exc:
            raise unittest.SkipTest(f"无法导入 tooling/skills.py（可能缺 PyYAML）: {exc}")

    def test_three_skills_have_no_contract_issues(self):
        for d in (HUM, KHZ, CRW):
            res = self.skills_mod.inspect_skill(d)
            self.assertIsNotNone(res["entry"], f"{d.name}: {[i.message for i in res['issues']]}")
            issues = [f"{i.level}: {i.message}" for i in res["issues"]]
            self.assertEqual(issues, [], f"{d.name} 契约问题: {issues}")

    def test_skill_lengths_and_resources(self):
        for d, lo, hi in ((HUM, 4000, 16000), (KHZ, 4000, 16000), (CRW, 4000, 16000)):
            raw = (d / "SKILL.md").read_text(encoding="utf-8")
            self.assertGreaterEqual(len(raw), lo, f"{d.name} SKILL.md 过短: {len(raw)}")
            self.assertLessEqual(len(raw), hi, f"{d.name} SKILL.md 过长: {len(raw)}")
            meta, body, err = self.skills_mod.parse_frontmatter(raw)
            self.assertIsNone(err)
            self.assertEqual(meta["name"], d.name)
            g = meta["metadata"]["guncat"]
            self.assertEqual(g["category"], "writing")
            self.assertFalse(g["interactive"])
            resources = g["resources"]
            # 资源清单必须覆盖除 SKILL.md 外所有文件
            actual = sorted(str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md")
            self.assertEqual(sorted(resources.keys()), actual, f"{d.name} resources 与目录不一致")
            for k, v in resources.items():
                self.assertTrue(isinstance(v, str) and v.strip(), f"{d.name} 资源缺少说明: {k}")

    def test_no_banned_platform_residue(self):
        banned = ["search" + "_web", "transform" + "_file", "run_" + "js", "lark-" + "cli", "dws" + " ", "__MACOSX",
                  chr(0x98DE) + chr(0x4E66), chr(0x9489) + chr(0x9489), "La" + "rk"]
        for d in (HUM, KHZ, CRW):
            for p in d.rglob("*"):
                if p.is_file() and p.suffix in (".md", ".py", ".txt"):
                    t = p.read_text(encoding="utf-8")
                    for b in banned:
                        self.assertNotIn(b, t, f"{p.relative_to(ROOT)} 含禁用残留 {b!r}")

    def test_no_cache_or_junk_files(self):
        for d in (HUM, KHZ, CRW):
            for p in d.rglob("*"):
                self.assertNotIn("__pycache__", p.parts, f"残留缓存: {p}")
                self.assertNotEqual(p.suffix, ".pyc", f"残留缓存: {p}")
                self.assertNotEqual(p.name, ".DS_Store")


if __name__ == "__main__":
    unittest.main(verbosity=2)

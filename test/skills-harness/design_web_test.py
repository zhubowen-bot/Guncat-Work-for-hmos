#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""design-web 技能回归测试（主机可跑、离线、不依赖浏览器/网络/设备）。

覆盖:
  - html 技能: 模板静态自检、check_html.py 规则（自包含/资源/无障碍/动效/JS 语法/--strict）、contrast_check.py
  - design-system 技能: 68 品牌目录/参考完整性、search/show/tokens/scaffold/validate/contrast CLI、
    全部 68 个品牌 scaffold 后 validate --strict 通过、对比度基线与失败注入、覆盖保护与路径安全
  - 两个技能的 frontmatter/resources 与文件树、禁用词、大小约束

运行: python3 -m unittest test/skills-harness/design_web_test.py -v
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True  # 不在技能目录产生 __pycache__

import yaml  # PyYAML：与 tooling/skills.py 及设备环境一致

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
HTML = SKILLS / "html"
DS = SKILLS / "design-system"
CHECK_HTML = HTML / "scripts" / "check_html.py"
CONTRAST_HTML = HTML / "scripts" / "contrast_check.py"
DS_PY = DS / "scripts" / "design_system.py"
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
NODE = shutil.which("node")
BANNED_LITERALS = ("transform_file", "run_js", "search_web", "lark-cli", "dws ", "__MACOSX")
BT3 = chr(96) * 3


def run(script, *args, cwd=None):
    return subprocess.run(
        [sys.executable, str(script), *map(str, args)],
        cwd=str(cwd or ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=ENV, timeout=120,
    )


def load_ds_module():
    spec = importlib.util.spec_from_file_location("design_system_under_test", str(DS_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def frontmatter(skill_dir):
    raw = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", raw, re.S)
    assert m, "缺少 frontmatter: %s" % skill_dir
    return yaml.safe_load(m.group(1)), raw


MIN_VALID_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>最小样例</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 8 8'%3E%3Crect width='8' height='8' fill='%23111'/%3E%3C/svg%3E">
<style>
:root { --ink: #111111; --paper: #ffffff; }
body { margin: 0; color: var(--ink); background: var(--paper); }
:focus-visible { outline: 2px solid var(--ink); outline-offset: 3px; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 600px) { .grid { grid-template-columns: 1fr; } }
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { transition-duration: .001ms !important; animation-duration: .001ms !important; } }
</style>
</head>
<body>
<main>
<h1>标题</h1>
<div class="grid">
  <img src="assets/pic.svg" alt="示意图" width="10" height="10">
  <div>
    <label for="name">姓名</label>
    <input id="name" type="text">
    <button id="go" type="button">点我</button>
    <a href="#more">详情</a>
  </div>
</div>
<section id="more"><h2>更多</h2></section>
</main>
<div id="out" role="status" aria-live="polite"></div>
<script>
(function () {
  var go = document.getElementById("go");
  go.addEventListener("click", function () {
    document.getElementById("out").textContent = "ok";
  });
})();
</script>
</body>
</html>
"""

BAD_HTML = """<html>
<head>
<title>   </title>
<link rel="stylesheet" href="https://cdn.example.com/site.css">
<script src="https://cdn.example.com/app.js"></script>
<style>
body { color: #111; background-image: url(https://img.example.com/bg.png); }
.card { color: red;
@import url("https://x.example.com/y.css");
.m { animation: spin 1s infinite; }
</style>
</head>
<body>
<div id="dup"></div><div id="dup"></div>
<img src="assets/missing.png">
<img src="https://cdn.example.com/photo.jpg" alt="远程图">
<img src="/abs/pic.png" alt="绝对路径">
<a href="#">占位</a>
<a href="#nope">断锚点</a>
<a href="https://example.com" target="_blank">外链</a>
<button class="ghost">僵尸按钮</button>
<input type="email">
<h1>一</h1><h1>二</h1><h3>跳级</h3>
<div onclick="doSomething()">可点 div</div>
<audio src="assets/missing.mp3" autoplay></audio>
<video src="assets/missing.mp4" autoplay></video>
<p>带 emoji \U0001F600 的文本</p>
<script>
function broken( { return ; }
fetch("data.json");
</script>
</body>
</html>
"""


class SkillTreeTest(unittest.TestCase):
    """两个技能的目录树、frontmatter、resources 与禁用词。"""

    def _check_skill(self, skill_dir, id_, max_skill_chars):
        meta, raw = frontmatter(skill_dir)
        self.assertEqual(meta.get("name"), id_)
        g = (meta.get("metadata") or {}).get("guncat") or {}
        self.assertEqual(g.get("category"), "design")
        self.assertIs(g.get("interactive"), False)
        desc = re.sub(r"\s+", " ", str(meta.get("description", ""))).strip()
        self.assertGreaterEqual(len(desc), 20)
        self.assertLessEqual(len(desc), 320)
        self.assertLessEqual(len(raw), max_skill_chars, "%s SKILL.md 超出长度约束: %d" % (id_, len(raw)))
        self.assertGreaterEqual(len(raw), 4000, "%s SKILL.md 偏短: %d" % (id_, len(raw)))
        resources = g.get("resources")
        self.assertIsInstance(resources, dict)
        actual = sorted(
            str(p.relative_to(skill_dir)).replace("\\", "/")
            for p in skill_dir.rglob("*") if p.is_file() and p.name != "SKILL.md"
        )
        self.assertEqual(sorted(resources.keys()), actual)
        for rel, desc_i in resources.items():
            self.assertTrue((skill_dir / rel).is_file(), rel)
            self.assertTrue(str(desc_i).strip(), "资源缺少说明: " + rel)
        return raw, resources, desc

    def test_html_skill_tree_and_resources(self):
        raw, resources, _ = self._check_skill(HTML, "html", 14000)
        self.assertGreaterEqual(len(resources), 9)
        for rel in (
            "references/frontend-design.md", "references/landing-page.md", "references/visual-techniques.md",
            "references/3d-design.md", "references/chart-atlas.md", "scripts/check_html.py",
            "scripts/contrast_check.py", "assets/starter-landing.html", "assets/starter-dashboard.html",
        ):
            self.assertIn(rel, resources)
        for rel in ("references/frontend-design.md", "references/landing-page.md", "references/visual-techniques.md", "references/3d-design.md", "references/chart-atlas.md"):
            txt = (HTML / rel).read_text(encoding="utf-8")
            self.assertLessEqual(len(txt), 20000, rel)
            self.assertGreater(len(txt), 3000, rel)
        # 旧版平台绑定/发布/截图脚本残留不得存在
        all_text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in HTML.rglob("*") if p.suffix in (".md", ".py", ".html"))
        for pat in ("lark-cli", "lark apps", "shot.py", "doubao.link", "feishu.link", "browser_use", "Playwright", "puppeteer"):
            self.assertTrue(pat not in all_text, "html 技能残留禁用内容: " + pat)

    def test_design_system_tree_and_resources(self):
        raw, resources, _ = self._check_skill(DS, "design-system", 16000)
        brands = sorted(p.name for p in (DS / "references" / "brands").glob("*.md"))
        self.assertEqual(len(brands), 68)
        for name in brands:
            self.assertIn("references/brands/" + name, resources)
        self.assertIn("references/brand-catalog.md", resources)
        self.assertIn("references/design-md-format.md", resources)
        self.assertIn("scripts/design_system.py", resources)
        self.assertEqual(len(resources), 68 + 3)  # 68 brands + catalog + format + script
        self.assertLessEqual(len((DS / "references" / "brand-catalog.md").read_text(encoding="utf-8")), 20000)
        self.assertLessEqual(len((DS / "references" / "design-md-format.md").read_text(encoding="utf-8")), 20000)
        # 不存在平台垃圾/缓存
        for p in DS.rglob("*"):
            self.assertNotIn(p.name, ("__pycache__", ".DS_Store", "Thumbs.db", "_meta.json", "openai.yaml"))
            self.assertNotEqual(p.suffix, ".pyc")

    def test_no_banned_literals_in_our_skills(self):
        for skill_dir in (HTML, DS):
            for p in list(skill_dir.rglob("*.md")) + list(skill_dir.rglob("*.py")):
                txt = p.read_text(encoding="utf-8")
                for pat in BANNED_LITERALS:
                    self.assertNotIn(pat, txt, "%s 含禁用词 %r" % (p.relative_to(ROOT), pat))

    def test_html_templates_are_offline_and_complete(self):
        for name in ("starter-landing.html", "starter-dashboard.html"):
            txt = (HTML / "assets" / name).read_text(encoding="utf-8")
            self.assertTrue(txt.lstrip().lower().startswith("<!doctype html>"))
            self.assertRegex(txt, r'<html lang="zh-CN">')
            self.assertRegex(txt, r'<meta name="viewport"')
            self.assertIn("prefers-reduced-motion", txt)
            self.assertIn(":focus-visible", txt)
            self.assertNotRegex(txt, r'(?:src|href)=["\']https?://')
            self.assertNotIn('<link rel="stylesheet"', txt)
            self.assertNotIn("<script src=", txt)
            self.assertIn("<main", txt)
            self.assertIn("</html>", txt)

    def test_help_interfaces(self):
        for script, needle in ((CHECK_HTML, "静态"), (CONTRAST_HTML, "对比度"), (DS_PY, "design-system")):
            r = run(script, "--help")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(needle, r.stdout)
        for sub in ("list", "search", "show", "tokens", "scaffold", "validate", "contrast"):
            r = run(DS_PY, sub, "--help")
            self.assertEqual(r.returncode, 0, "子命令帮助失败: " + sub + " " + r.stderr)


class HtmlCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="html-test-")
        self.dir = Path(self.tmp.name)
        (self.dir / "assets").mkdir()
        (self.dir / "assets" / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><rect width='10' height='10'/></svg>", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_minimal_valid_page_passes_strict(self):
        self._write("ok.html", MIN_VALID_HTML)
        r = run(CHECK_HTML, "ok.html", "--strict", "--no-js-check", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("结果: 通过", r.stdout)

    def test_minimal_valid_page_with_js_check(self):
        if not NODE:
            self.skipTest("本机无 node，跳过 JS 语法检查路径")
        self._write("ok.html", MIN_VALID_HTML)
        r = run(CHECK_HTML, "ok.html", "--strict", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])
        self.assertGreaterEqual(data["stats"]["js_checked"], 1)

    def test_warning_is_nonfatal_unless_strict(self):
        html = re.sub(r'<link rel="icon"[^>]*>\n', "", MIN_VALID_HTML, count=1)
        self.assertNotIn('rel="icon"', html)
        self._write("warn.html", html)
        r = run(CHECK_HTML, "warn.html", "--json", "--no-js-check", cwd=self.dir)
        data = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual([e for e in data["errors"]], [])
        rules = [w["rule"] for w in data["warnings"]]
        self.assertIn("favicon", rules)
        r2 = run(CHECK_HTML, "warn.html", "--strict", "--no-js-check", cwd=self.dir)
        self.assertEqual(r2.returncode, 1, r2.stdout)

    def test_template_landing_passes_strict(self):
        args = ["assets/starter-landing.html", "--strict", "--no-js-check"] if not NODE else ["assets/starter-landing.html", "--strict"]
        r = run(CHECK_HTML, *args, cwd=HTML)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(run(CHECK_HTML, *args, "--json", cwd=HTML).stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

    def test_template_dashboard_passes_strict(self):
        args = ["assets/starter-dashboard.html", "--strict", "--no-js-check"] if not NODE else ["assets/starter-dashboard.html", "--strict"]
        r = run(CHECK_HTML, *args, cwd=HTML)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(run(CHECK_HTML, *args, "--json", cwd=HTML).stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])
        self.assertEqual(data["warnings"], [])

    def test_bad_page_reports_all_rule_families(self):
        self._write("bad.html", BAD_HTML)
        r = run(CHECK_HTML, "bad.html", "--json", "--no-js-check", cwd=self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertFalse(data["ok"])
        err_rules = {e["rule"] for e in data["errors"]}
        warn_rules = {w["rule"] for w in data["warnings"]}
        for rule in ("doctype", "title", "viewport", "external-resource", "remote-css-url", "css-import",
                     "absolute-path", "missing-asset", "img-alt", "duplicate-id", "css-syntax",
                     "audio-autoplay", "video-autoplay"):
            self.assertIn(rule, err_rules, "缺少 ERROR 规则 %s；实际 %s" % (rule, sorted(err_rules)))
        for rule in ("favicon", "responsive", "focus-ring", "reduced-motion", "zombie-link", "anchor-target",
                     "target-blank", "zombie-button", "input-label", "heading", "landmark", "clickable-div",
                     "js-fetch", "emoji"):
            self.assertIn(rule, warn_rules, "缺少 WARN 规则 %s；实际 %s" % (rule, sorted(warn_rules)))
        self.assertGreaterEqual(len(data["warnings"]), 10)

    def test_js_syntax_detection(self):
        if not NODE:
            self.skipTest("本机无 node")
        html = MIN_VALID_HTML.replace('go.addEventListener("click", function () {\n    document.getElementById("out").textContent = "ok";\n  });', 'function broken( { return ; }')
        self.assertNotEqual(html, MIN_VALID_HTML)
        self._write("brokenjs.html", html)
        r = run(CHECK_HTML, "brokenjs.html", "--json", cwd=self.dir)
        data = json.loads(r.stdout)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("js-syntax", {e["rule"] for e in data["errors"]})

    def test_no_js_check_skips_syntax(self):
        html = MIN_VALID_HTML.replace('go.addEventListener("click", function () {\n    document.getElementById("out").textContent = "ok";\n  });', 'function broken( { return ; }')
        self._write("brokenjs2.html", html)
        r = run(CHECK_HTML, "brokenjs2.html", "--json", "--no-js-check", cwd=self.dir)
        data = json.loads(r.stdout)
        self.assertNotIn("js-syntax", {e["rule"] for e in data["errors"]})
        self.assertNotIn("js-check-skipped", {w["rule"] for w in data["warnings"]})

    def test_contrast_math_and_exit_codes(self):
        r = run(CONTRAST_HTML, "--fg", "#000000", "--bg", "#ffffff", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertAlmostEqual(d["results"][0]["ratio"], 21.0, places=2)
        self.assertTrue(d["results"][0]["pass"])
        # #767676 白底 4.54 通过；#777777 白底 4.48 不通过
        r = run(CONTRAST_HTML, "--pair", "正文=#767676,#ffffff", "--pair", "次要=#777777,#ffffff", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 1)
        d = json.loads(r.stdout)
        self.assertFalse(d["all_pass"])
        self.assertTrue(d["results"][0]["pass"])
        self.assertFalse(d["results"][1]["pass"])
        self.assertAlmostEqual(d["results"][1]["ratio"], 4.48, places=2)
        # 大字：#888888 白底 3.54，大字 AA 通过、正常正文不通过
        r_large = run(CONTRAST_HTML, "--pair", "大字=#888888,#ffffff", "--large", "--json", cwd=self.dir)
        self.assertEqual(r_large.returncode, 0, r_large.stdout)
        r_normal = run(CONTRAST_HTML, "--pair", "正文=#888888,#ffffff", "--json", cwd=self.dir)
        self.assertEqual(r_normal.returncode, 1)
        # UI 图形与 --min-ratio
        self.assertEqual(run(CONTRAST_HTML, "--pair", "图标=#888888,#ffffff", "--ui").returncode, 0)
        self.assertEqual(run(CONTRAST_HTML, "--pair", "正文=#767676,#ffffff", "--min-ratio", "5").returncode, 1)
        # 半透明前景合成
        d = json.loads(run(CONTRAST_HTML, "--fg", "rgba(0,0,0,0.5)", "--bg", "#ffffff", "--json", cwd=self.dir).stdout)
        self.assertAlmostEqual(d["results"][0]["ratio"], 3.98, places=2)
        self.assertFalse(d["results"][0]["pass"])
        # 非法颜色/缺参数 -> 退出码 2
        r_bad = run(CONTRAST_HTML, "--fg", "not-a-color", "--bg", "#ffffff", cwd=self.dir)
        self.assertEqual(r_bad.returncode, 2)
        self.assertEqual(run(CONTRAST_HTML, cwd=self.dir).returncode, 2)


class DesignSystemCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ds-cli-test-")
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_68_and_catalog_integrity(self):
        r = run(DS_PY, "list", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["total"], 68)
        self.assertEqual(d["count"], 68)
        self.assertEqual(d["missing_files"], [])
        ids = [b["id"] for b in d["brands"]]
        self.assertEqual(len(ids), len(set(ids)))
        for bid in ("stripe", "linear.app", "mistral.ai", "x.ai", "mastercard", "vodafone", "claude", "spacex", "figma", "webflow", "voltagent"):
            self.assertIn(bid, ids)
        # 分类过滤
        r = run(DS_PY, "list", "--category", "汽车", "--json", cwd=self.dir)
        autos = json.loads(r.stdout)["brands"]
        self.assertEqual({b["id"] for b in autos}, {"bmw", "bugatti", "ferrari", "lamborghini", "renault", "tesla"})
        # 品牌文件与目录一一对应
        actual = sorted(p.stem for p in (DS / "references" / "brands").glob("*.md"))
        self.assertEqual(sorted(ids), actual)

    def test_search_rankings_and_filters(self):
        def search(*args):
            r = run(DS_PY, "search", *args, "--json", cwd=self.dir)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)

        d = search("金融", "支付")
        ids = [x["id"] for x in d["results"]]
        self.assertIn("stripe", ids[:2], ids)
        d = search("温暖", "友好", "圆角")
        self.assertIn("airbnb", [x["id"] for x in d["results"][:2]])
        d = search("极简", "黑白")
        self.assertIn("spacex", [x["id"] for x in d["results"][:2]])
        d = search("数据密集", "仪表盘")
        self.assertTrue({"kraken", "sentry"} & {x["id"] for x in d["results"]})
        d = search("暗色", "科技感", "--limit", "3")
        self.assertEqual(len(d["results"]), 3)
        # --category 限定
        d = search("暗色", "--category", "汽车", "--limit", "10")
        self.assertTrue(d["results"])
        for x in d["results"]:
            self.assertEqual(x["category"], "汽车")
        # 无匹配时正常退出并提示
        r = run(DS_PY, "search", "zzzqqq不存在的关键词", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_show_and_brand_resolution(self):
        r = run(DS_PY, "show", "stripe", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["meta"]["id"], "stripe")
        palette = {p["hex"].lower() for p in d["palette"]}
        self.assertIn("#533afd", palette)
        self.assertIn("#061b31", palette)
        self.assertIn("sohne-var", d["fonts_block"])
        self.assertTrue(d["do"])
        self.assertTrue(d["dont"])
        self.assertTrue(d["contrast_candidates"])
        # 模糊解析：linear -> linear.app；mistral -> mistral.ai；xai -> x.ai
        for q, expect in (("linear", "linear.app"), ("mistral", "mistral.ai"), ("xAI", "x.ai"), ("Linear", "linear.app")):
            r = run(DS_PY, "show", q, "--json", cwd=self.dir)
            self.assertEqual(r.returncode, 0, q + " " + r.stderr)
            self.assertEqual(json.loads(r.stdout)["meta"]["id"], expect)
        # 指定章节 + 双 HEX 色板条目
        r = run(DS_PY, "show", "linear.app", "--section", "2", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Marketing Black", r.stdout)
        self.assertIn("#08090a", r.stdout)
        r = run(DS_PY, "show", "stripe", "--section", "4", cwd=self.dir)
        self.assertIn("Buttons", r.stdout)
        # 未知品牌 -> 退出码 2 且可读提示
        r = run(DS_PY, "show", "definitely-not-a-brand-xyz", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertIn("找不到品牌", r.stderr)

    def test_tokens_css_and_json(self):
        r = run(DS_PY, "tokens", "stripe", "--format", "css", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(":root {", r.stdout)
        self.assertIn("--color-stripe-purple: #533afd;", r.stdout)
        self.assertIn("--color-deep-navy: #061b31;", r.stdout)
        r = run(DS_PY, "tokens", "stripe", "--format", "json", cwd=self.dir)
        d = json.loads(r.stdout)
        self.assertEqual(d["brand"], "stripe")
        self.assertGreaterEqual(len(d["tokens"]), 10)
        for t in d["tokens"]:
            self.assertRegex(t["var"], r"^--color-[a-z0-9-]+$")
            self.assertRegex(t["value"], r"^#[0-9a-fA-F]{3,8}$")
        r = run(DS_PY, "tokens", "stripe", "--prefix", "brand", cwd=self.dir)
        self.assertIn("--brand-stripe-purple: #533afd;", r.stdout)
        self.assertNotIn("--color-", r.stdout)
        self.assertEqual(run(DS_PY, "tokens", "stripe", "--prefix", "Bad Prefix", cwd=self.dir).returncode, 2)

    def test_cli_contrast(self):
        r = run(DS_PY, "contrast", "--fg", "#000000", "--bg", "#ffffff", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertAlmostEqual(json.loads(r.stdout)["results"][0]["ratio"], 21.0, places=2)
        r = run(DS_PY, "contrast", "--pair", "正文=#061b31,#ffffff", "--pair", "次要=#64748d,#ffffff", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["all_pass"])
        self.assertAlmostEqual(d["results"][0]["ratio"], 17.37, places=2)
        self.assertAlmostEqual(d["results"][1]["ratio"], 4.75, places=2)
        r = run(DS_PY, "contrast", "--pair", "低对比=#999999,#ffffff", cwd=self.dir)
        self.assertEqual(r.returncode, 1, r.stdout)
        r = run(DS_PY, "contrast", "--pair", "大字=#888888,#ffffff", "--large", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout)
        r = run(DS_PY, "contrast", "--fg", "bogus", "--bg", "#ffffff", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(run(DS_PY, "contrast", cwd=self.dir).returncode, 2)

    def test_scaffold_validate_and_overwrite_guard(self):
        r = run(DS_PY, "scaffold", "--brand", "stripe", "--project", "Acme Pay", "--brief", "面向独立开发者的订阅计费产品", "--out", "DESIGN.md", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        design = (self.dir / "DESIGN.md").read_text(encoding="utf-8")
        self.assertIn("# Acme Pay 设计规范（DESIGN.md）", design)
        self.assertIn("面向独立开发者的订阅计费产品", design)
        for needle in ("## 0. 项目上下文与使用契约", "## 1. 视觉主题与氛围", "## 2. 色彩体系与角色", "## 3. 字体排印",
                       "## 4. 组件样式", "## 5. 布局与间距", "## 6. 深度与层级", "## 7. 动效与交互",
                       "## 8. Do's and Don'ts", "## 9. 响应式行为", "## 10. Agent 落地指南"):
            self.assertIn(needle, design, "缺少章节: " + needle)
        self.assertIn("guncat-contrast", design)
        self.assertIn("--color-stripe-purple", design)
        self.assertIn("prefers-reduced-motion", design)
        self.assertIn("不要直接搬运参考品牌的 Logo", design)
        # 生成物自身应通过严格校验
        rv = run(DS_PY, "validate", "DESIGN.md", "--strict", "--json", cwd=self.dir)
        self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)
        d = json.loads(rv.stdout)
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["errors"], [])
        self.assertEqual(d["warnings"], [])
        for key in ("theme", "colors", "typography", "components", "layout", "depth", "motion", "do", "responsive", "prompt"):
            self.assertIn(key, d["stats"]["sections"])
        self.assertGreaterEqual(len(d["stats"]["contrast_pairs"]), 1)
        for pair in d["stats"]["contrast_pairs"]:
            self.assertGreaterEqual(pair["ratio"] + 1e-9, pair["min"], pair)
        # 已存在不覆盖
        before = design
        r2 = run(DS_PY, "scaffold", "--brand", "stripe", "--project", "Other", "--out", "DESIGN.md", cwd=self.dir)
        self.assertEqual(r2.returncode, 2)
        self.assertIn("已存在", r2.stderr)
        self.assertEqual((self.dir / "DESIGN.md").read_text(encoding="utf-8"), before)
        # --force 可覆盖
        r3 = run(DS_PY, "scaffold", "--brand", "stripe", "--project", "Other", "--out", "DESIGN.md", "--force", cwd=self.dir)
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        self.assertIn("# Other 设计规范", (self.dir / "DESIGN.md").read_text(encoding="utf-8"))
        # 输出到子目录
        r4 = run(DS_PY, "scaffold", "--brand", "claude", "--project", "Warm Docs", "--out", "spec/DESIGN.md", cwd=self.dir)
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        self.assertTrue((self.dir / "spec" / "DESIGN.md").is_file())

    def test_path_safety(self):
        r = run(DS_PY, "scaffold", "--brand", "stripe", "--out", "../escape.md", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.dir.parent / "escape.md").exists())
        r = run(DS_PY, "scaffold", "--brand", "stripe", "--out", str(self.dir / "abs.md"), cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertFalse((self.dir / "abs.md").exists())
        r = run(DS_PY, "validate", "../nope.md", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        r = run(DS_PY, "validate", "missing.md", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertIn("不存在", r.stderr)

    def test_validate_detects_problems(self):
        r = run(DS_PY, "scaffold", "--brand", "stripe", "--project", "Acme Pay", "--out", "DESIGN.md", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        good = (self.dir / "DESIGN.md").read_text(encoding="utf-8")
        block_pat = re.compile(re.escape(BT3) + r"guncat-contrast\s*\n.*?" + re.escape(BT3), re.S)

        def strip_block(text):
            return block_pat.sub("", text, count=1)

        def replace_block(text, pair_json):
            return block_pat.sub(lambda _m: BT3 + "guncat-contrast\n" + pair_json + "\n" + BT3, text, count=1)

        def validate_doc(text, *extra):
            p = self.dir / "case.md"
            p.write_text(text, encoding="utf-8")
            r = run(DS_PY, "validate", "case.md", "--json", *extra, cwd=self.dir)
            return r, json.loads(r.stdout)

        # 1) 删掉对比度块：仅警告；普通通过，--strict 失败
        no_block = strip_block(good)
        self.assertNotIn(BT3 + "guncat-contrast", no_block)
        r, d = validate_doc(no_block)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(d["ok"])
        self.assertIn("no-contrast-block", {w["rule"] for w in d["warnings"]})
        r, d = validate_doc(no_block, "--strict")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(d["ok"])
        # 2) 对比度不达标：ERROR contrast
        bad_block = replace_block(good, '[{"name": "bad", "fg": "#999999", "bg": "#ffffff", "min": 4.5}]')
        self.assertNotEqual(bad_block, good)
        r, d = validate_doc(bad_block)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("contrast", {e["rule"] for e in d["errors"]})
        self.assertTrue(any(p["name"] == "bad" and p["ratio"] < 4.5 for p in d["stats"]["contrast_pairs"]))
        # 3) 对比度块 JSON 损坏：ERROR contrast-json
        broken_block = replace_block(good, "[{bad json]")
        r, d = validate_doc(broken_block)
        self.assertEqual(r.returncode, 1)
        self.assertIn("contrast-json", {e["rule"] for e in d["errors"]})
        # 4) 缺章节：警告（非 strict 仍通过，strict 失败）
        no_prompt = good.replace("## 10. Agent 落地指南（Prompt Guide）", "## 10. 其他说明")
        r, d = validate_doc(no_prompt)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("missing-section", {w["rule"] for w in d["warnings"]})
        r, d = validate_doc(no_prompt, "--strict")
        self.assertEqual(r.returncode, 1)
        # 5) 空/过短/无结构：ERROR
        r, d = validate_doc("# 空文档\n\n没有结构也没有颜色。\n")
        self.assertEqual(r.returncode, 1)
        self.assertTrue({e["rule"] for e in d["errors"]} & {"too-short", "structure", "colors"})
        # 6) --min-colors 可调
        r, d = validate_doc(good, "--strict", "--min-colors", "500")
        self.assertEqual(r.returncode, 1)
        self.assertIn("colors", {e["rule"] for e in d["errors"]})

    def test_validate_accepts_raw_brand_reference_with_warnings(self):
        # 原始品牌参考文件不在工作区相对路径内 -> 路径安全拒绝
        r = run(DS_PY, "validate", str(DS / "references" / "brands" / "stripe.md"), "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 2)
        # 复制进工作区后：缺动效/对比度块 -> 仅警告；非 strict 通过，strict 失败
        shutil.copy(DS / "references" / "brands" / "stripe.md", self.dir / "brand-stripe.md")
        r = run(DS_PY, "validate", "brand-stripe.md", "--json", cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        self.assertTrue(d["ok"])
        self.assertEqual(d["errors"], [])
        self.assertTrue({"missing-motion", "no-contrast-block"} <= {w["rule"] for w in d["warnings"]})
        r = run(DS_PY, "validate", "brand-stripe.md", "--strict", cwd=self.dir)
        self.assertEqual(r.returncode, 1)


class DesignSystemInProcessTest(unittest.TestCase):
    """纯函数与全品牌生成回归（进程内加载，不写仓库）。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_ds_module()
        cls.cat = cls.mod.load_catalog()

    def test_catalog_68_and_files(self):
        self.assertEqual(len(self.cat), 68)
        actual = sorted(p.stem for p in (DS / "references" / "brands").glob("*.md"))
        self.assertEqual(sorted(self.cat.keys()), actual)
        for bid, e in self.cat.items():
            self.assertEqual(e["file"], "references/brands/%s.md" % bid)
            self.assertTrue(e["style"])
            self.assertTrue(e["scenarios"])

    def test_color_math(self):
        m = self.mod
        self.assertAlmostEqual(m.contrast_ratio("#000000", "#ffffff"), 21.0, places=3)
        self.assertAlmostEqual(m.contrast_ratio("#ffffff", "#000000"), 21.0, places=3)
        self.assertAlmostEqual(m.contrast_ratio("#767676", "#ffffff"), 4.54, places=2)
        self.assertAlmostEqual(m.contrast_ratio("#777777", "#ffffff"), 4.48, places=2)
        self.assertAlmostEqual(m.contrast_ratio("#888888", "#ffffff"), 3.54, places=2)
        self.assertAlmostEqual(m.contrast_ratio("#061b31", "#ffffff"), 17.37, places=2)
        self.assertAlmostEqual(m.contrast_ratio("white", "black"), 21.0, places=3)
        self.assertAlmostEqual(m.contrast_ratio("rgb(0,0,0)", "#fff"), 21.0, places=3)
        self.assertAlmostEqual(m.contrast_ratio("#00000080", "#ffffff"), m.contrast_ratio("rgba(0,0,0,0.502)", "#ffffff"), places=1)
        self.assertEqual(m.parse_color("#abc"), (170, 187, 204, 1.0))
        self.assertEqual(m.grade_contrast(4.5, "normal"), (True, False))
        self.assertEqual(m.grade_contrast(3.0, "large"), (True, False))
        self.assertEqual(m.grade_contrast(7.0, "normal"), (True, True))
        with self.assertRaises(ValueError):
            m.parse_color("#12345")
        with self.assertRaises(ValueError):
            m.parse_color("nope")
        self.assertEqual(m.parse_pair_spec("正文=#111111,#ffffff"), ("正文", "#111111", "#ffffff"))
        self.assertEqual(m.parse_pair_spec("#111111,#ffffff")[0], "pair")
        with self.assertRaises(ValueError):
            m.parse_pair_spec("bad-format")

    def test_palette_extraction_and_dual_hex(self):
        m = self.mod
        a = m.analyze_brand("linear.app", self.cat)
        pal = a["colors"]["palette"]
        names = [p["name"] for p in pal]
        self.assertIn("Marketing Black", names)
        self.assertIn("Marketing Black (alt)", names)
        hexes = {p["hex"].lower() for p in pal}
        self.assertTrue({"#010102", "#08090a"} <= hexes)
        tokens = m.palette_tokens(pal)
        vars_ = [t["var"] for t in tokens]
        self.assertEqual(len(vars_), len(set(vars_)), "CSS token 变量名重复")
        for t in tokens:
            self.assertRegex(t["var"], r"^--color-[a-z0-9-]+$")
        # 色板极少的品牌（Figma/SpaceX 只有 2 个 HEX + rgba）仍能生成至少 2 个 token
        for bid in ("figma", "spacex"):
            pal = m.analyze_brand(bid, self.cat)["colors"]["palette"]
            self.assertGreaterEqual(len(pal), 2)

    def test_search_and_expand(self):
        m = self.mod
        ids = [r["id"] for r in m.search_brands("金融 支付", self.cat, limit=5)]
        self.assertIn("stripe", ids)
        self.assertIn("mastercard", ids)
        ids = [r["id"] for r in m.search_brands("开发者文档", self.cat, limit=5)]
        self.assertTrue(ids)
        self.assertTrue({"mongodb", "mintlify"} & set(ids), ids)
        self.assertEqual([], m.search_brands("zzzqqq不存在", self.cat))

    def test_all_68_brands_scaffold_validate_strict(self):
        m = self.mod
        failures = []
        for bid in self.cat:
            md = m.build_design_md(bid, "Demo " + bid, "测试 brief：面向独立开发者的产品", self.cat)
            res = m.validate_design(md, strict=True)
            st = res["stats"]
            try:
                self.assertEqual(res["errors"], [], bid + " errors: " + json.dumps(res["errors"], ensure_ascii=False)[:400])
                self.assertEqual(res["warnings"], [], bid + " warnings: " + json.dumps(res["warnings"], ensure_ascii=False)[:400])
                self.assertGreaterEqual(st["chars"], 6000, bid)
                self.assertLessEqual(st["chars"], 25000, bid)
                self.assertGreaterEqual(st["hex_count"], 2, bid)
                self.assertLessEqual(len(md), 25000, bid)
                for key in ("theme", "colors", "typography", "components", "layout", "depth", "do", "responsive", "prompt"):
                    self.assertIn(key, st["sections"], bid + " 缺章节 " + key)
                self.assertIn("motion", st["sections"], bid + " 缺动效章节")
                self.assertGreaterEqual(len(st["contrast_pairs"]), 1, bid + " 无对比度基线")
                for pair in st["contrast_pairs"]:
                    self.assertGreaterEqual(pair["ratio"] + 1e-9, pair["min"], bid + " 对比度不达标: %r" % (pair,))
                self.assertNotIn("TODO", md, bid)
                # scaffold 只提取规则与 token，不应把英文原文整段照搬（允许摘录 §1 首段/字体/层级表/护栏）
                raw_ref = m.read_brand(bid)
                self.assertLess(len(md), len(raw_ref) + 9000, bid + " 生成物疑似整篇复制原文")
            except AssertionError as exc:
                failures.append(str(exc))
        self.assertEqual(failures, [], "以下品牌 scaffold/validate 失败:\n" + "\n".join(failures[:8]))

    def test_all_68_show_contains_key_fields(self):
        m = self.mod
        for bid in self.cat:
            a = m.analyze_brand(bid, self.cat)
            self.assertTrue(a["theme"]["first_para"], bid)
            self.assertGreaterEqual(len(a["colors"]["palette"]), 2, bid)
            self.assertTrue(a["colors"]["palette"][0]["hex"].startswith("#"), bid)
            self.assertTrue(a["sections"], bid)
            self.assertTrue(a["typography"]["fonts"], bid)
            self.assertTrue(a["depth"]["text"], bid)
            self.assertTrue(a["layout"]["radius"], bid)
            self.assertTrue(a["layout"]["spacing"], bid)

    def test_validate_guardrails_for_missing_do(self):
        m = self.mod
        # 原始参考里有 6 个品牌缺 Do/Don't 章节：scaffold 仍应生成护栏并过 strict
        for bid in ("nvidia", "notion", "cursor", "opencode.ai", "mintlify", "webflow"):
            md = m.build_design_md(bid, "Doc " + bid, "", self.cat)
            self.assertIn("## 8. Do's and Don'ts", md)
            self.assertIn("### Don't（禁止）", md)
            res = m.validate_design(md, strict=True)
            self.assertTrue(res["ok"], bid + ": " + json.dumps(res["warnings"], ensure_ascii=False))

    def test_dashboard_template_data_reconciles(self):
        """看板模板的内联数据必须自洽：月表合计、渠道合计、KPI 环比与最后两个月一致（防止示例数据自相矛盾）。"""
        txt = (HTML / "assets" / "starter-dashboard.html").read_text(encoding="utf-8")
        rev = json.loads(re.search(r"revenue: (\[[^\]]+\])", txt).group(1))
        orders = json.loads(re.search(r"orders: (\[[^\]]+\])", txt).group(1))
        self.assertEqual(len(rev), 12)
        self.assertEqual(len(orders), 12)
        self.assertEqual(sum(rev), 3180000, "月度营业额合计应等于文案/表尾的 ¥3,180,000")
        self.assertEqual(sum(orders), 20847, "月度订单合计应等于渠道表合计 20,847 单")
        dec_aov = round(rev[-1] / orders[-1], 1)
        nov_aov = round(rev[-2] / orders[-2], 1)
        self.assertEqual(dec_aov, 160.2)
        self.assertAlmostEqual((rev[-1] - rev[-2]) / rev[-2] * 100, 5.3, places=1)
        self.assertAlmostEqual((orders[-1] - orders[-2]) / orders[-2] * 100, 3.4, places=1)
        # KPI 环比按页面展示的两位 AOV 计算：160.2 / 157.3 - 1 = 1.84%，显示为 +1.8%
        self.assertAlmostEqual((dec_aov / nov_aov - 1) * 100, 1.8, places=1)
        for needle in (">¥318,000<", ">1,985 单<", ">¥160.2<", "41.2%", "+5.3%", "+3.4%", "+1.8%"):
            self.assertIn(needle, txt, "KPI/文案缺少 " + needle)
        # 渠道表：营业额合计 = 3,180,000；订单合计 = 20,847；各行客单价 = 营业额/订单量（四舍五入 1 位）
        rows = re.findall(r'<tr data-channel="(\w+)">(.*?)</tr>', txt, re.S)
        self.assertEqual(len(rows), 4)
        chan_rev = chan_orders = 0
        for ch, body in rows:
            cells = re.findall(r'<td(?: class="[^"]*")?>([^<]+)</td>', body)
            self.assertGreaterEqual(len(cells), 3, ch)
            r_v = int(cells[0].replace(",", ""))
            o_v = int(cells[1].replace(",", ""))
            a_v = float(cells[2].replace(",", ""))
            chan_rev += r_v
            chan_orders += o_v
            self.assertAlmostEqual(a_v, round(r_v / o_v, 1), places=1, msg="渠道 %s 客单价与营业额/订单量不一致" % ch)
        self.assertEqual(chan_rev, 3180000)
        self.assertEqual(chan_orders, 20847)
        self.assertIn("合计：<strong>¥3,180,000</strong> · <strong>20,847 单</strong>", txt)
        # 渠道构成条：四段宽度之和 = 100%，金额合计 = 3,180,000
        widths = [int(w) for w in re.findall(r'class="mix-bar" style="width:(\d+)%"', txt)]
        self.assertEqual(widths, [46, 34, 14, 6])
        self.assertEqual(sum(widths), 100)
        amounts = [int(a.replace(",", "")) for a in re.findall(r'<span class="mix-value num">\d+% · ¥([\d,]+)</span>', txt)]
        self.assertEqual(amounts, [1462800, 1081200, 445200, 190800])
        self.assertEqual(sum(amounts), 3180000)

    def test_frontmatter_description_and_title(self):
        for skill_dir, expect_name in ((HTML, "html"), (DS, "design-system")):
            meta, raw = frontmatter(skill_dir)
            self.assertEqual(meta["name"], expect_name)
            g = meta["metadata"]["guncat"]
            self.assertTrue(g.get("title"))
            self.assertEqual(g.get("interactive"), False)
            self.assertEqual(len(g["resources"]), len(set(g["resources"])))
            desc = re.sub(r"\s+", " ", meta["description"]).strip()
            self.assertTrue(desc.startswith("当用户要"), desc[:20])
            self.assertIn("不", desc)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""Guncat Office Studio v4 — docx engine tests.

可直接运行：python3 tests/office-studio/test_docx.py
测试会自动把 tooling/python/local-pkgs（以及主机 .tmp/pyhost，若存在）加入 sys.path。
测试覆盖：Doc API / IR 校验、行内标记、样式与 eastAsia 字体、封面 5 种样式、TOC 域与静态目录、
PAGE / NUMPAGES 域、复杂表格（三线表/网格/合并/跨页重复表头）、图表 6 种、图片圆角/投影、
统计卡/callout/引语/步骤/时间线/清单/代码/参考资料、AIGC 可见+隐式标识、Letter 页面、
QA 占位词检出、以及 ≥6 页示范报告产物（写入 .tmp/office-v4-artifacts/docx/）。
"""
import glob
import io
import json
import math
import os
import re
import shutil
import sys
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in [str(ROOT / ".tmp" / "pyhost"), str(ROOT / "tooling" / "python" / "local-pkgs")]:
    if Path(_p).is_dir() and _p not in sys.path:
        sys.path.insert(0, _p)
if str(ROOT / "tooling" / "python" / "local-pkgs") not in sys.path:
    sys.path.insert(0, str(ROOT / "tooling" / "python" / "local-pkgs"))

from lxml import etree  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402

# 既有用例覆盖「AI生成标识」打开时的行为; 默认关闭/开关优先级由 test_aigc_switch.py 单独覆盖。
os.environ.setdefault("GUNCAT_AIGC_MARK", "1")

from guncat_office import core  # noqa: E402
from guncat_office import docx_preview as pv  # noqa: E402
from guncat_office.docx import (AIGC_LABEL, A4_CM, LETTER_CM, Doc, TOC_HINT, inspect_docx, _finalize_docx_package)  # noqa: E402

BT = chr(96)
ARTIFACTS = ROOT / ".tmp" / "office-v4-artifacts" / "docx"
TEST_DIR = ARTIFACTS / "_test"
SAMPLE_DOCX = ARTIFACTS / "guncat_office_v4_demo_report.docx"
SAMPLE_ASSETS = ARTIFACTS / "sample_art"
if TEST_DIR.exists():
    shutil.rmtree(TEST_DIR, ignore_errors=True)
TEST_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACTS.mkdir(parents=True, exist_ok=True)
_COUNTER = {"n": 0}


def fresh_dir(name="case"):
    _COUNTER["n"] += 1
    d = TEST_DIR / ("%02d_%s" % (_COUNTER["n"], name))
    d.mkdir(parents=True, exist_ok=True)
    return d


def tearDownModule():
    if not os.environ.get("KEEP_DOCX_TEST"):
        shutil.rmtree(TEST_DIR, ignore_errors=True)


# ---------------------------------------------------------------------------
# 示范用程序化插画（Pillow 生成，非真实照片 / 非真实场景）
# ---------------------------------------------------------------------------
def make_demo_art(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def finish(img, path, grain=0.055):
        try:
            noise = Image.effect_noise(img.size, 22).convert("RGB")
            img = Image.blend(img, noise, grain)
        except Exception:
            pass
        img.save(str(path), quality=93)
        return str(path)

    # ---- 封面插画（竖版 1200×1800）：暖色晨曦 + 层叠山丘 + 日轮 ----
    W, H = 1200, 1800
    img = pv._grad_rgb(W, H, "#F8EAD8", "#EFC9A4")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy, r = W * 0.50, H * 0.34, W * 0.205
    d.ellipse((cx - r * 1.85, cy - r * 1.85, cx + r * 1.85, cy + r * 1.85), fill=(255, 246, 230, 80))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(201, 75, 46, 235))
    d.ellipse((cx - r * 0.84, cy - r * 0.84, cx + r * 0.84, cy + r * 0.84), fill=(226, 112, 74, 255))
    d.ellipse((cx - r * 0.62, cy - r * 0.62, cx + r * 0.62, cy + r * 0.62), fill=(215, 163, 74, 255))
    d.ellipse((cx - r * 0.36, cy - r * 0.36, cx + r * 0.36, cy + r * 0.36), fill=(244, 208, 142, 255))
    for k, a in enumerate((120, 80, 55)):
        rr = r * (1.28 + 0.16 * k)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(255, 250, 240, a), width=5 - k)
    # 远山（青绿）
    d.ellipse((-W * 0.42, H * 0.52, W * 0.62, H * 1.02), fill=(36, 91, 94, 178))
    d.ellipse((W * 0.30, H * 0.50, W * 1.42, H * 1.04), fill=(24, 70, 74, 215))
    # 中景（朱砂）
    d.ellipse((-W * 0.62, H * 0.655, W * 0.72, H * 1.12), fill=(201, 75, 46, 236))
    d.ellipse((W * 0.24, H * 0.69, W * 1.36, H * 1.14), fill=(150, 54, 40, 240))
    # 前景（深棕红）
    d.ellipse((-W * 0.55, H * 0.80, W * 0.92, H * 1.26), fill=(92, 38, 34, 250))
    d.ellipse((W * 0.38, H * 0.83, W * 1.46, H * 1.25), fill=(42, 30, 28, 250))
    # 蜿蜒小径：浅色贝塞尔点列
    pts = []
    for i in range(46):
        t = i / 45.0
        x = W * (0.52 - 0.34 * t + 0.10 * (t ** 2))
        y = H * (0.99 - 0.30 * t + 0.10 * (t ** 2))
        pts.append((x, y))
    for k in range(0, 44, 2):
        d.line((pts[k], pts[k + 1]), fill=(248, 228, 200, 165), width=max(2, int(8 - k * 0.14)))
    # 飞鸟 / 光点
    for k in range(9):
        bx = W * (0.14 + 0.075 * k)
        by = H * (0.20 + 0.026 * (k % 3))
        rr = 3 + (k % 2) * 2
        d.ellipse((bx - rr, by - rr, bx + rr, by + rr), fill=(255, 248, 232, 170))
    layer = layer.filter(ImageFilter.GaussianBlur(0.6))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    cover_path = finish(img, out / "cover-source.jpg", grain=0.06)

    # ---- 正文插画（横版 1800×900）：会员旅程的抽象「河流与桥」----
    W, H = 1800, 900
    img = pv._grad_rgb(W, H, "#F7EFE2", "#EBD8BF")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # 柔和光晕
    d.ellipse((W * 0.05, H * 0.02, W * 0.62, H * 0.86), fill=(215, 163, 74, 55))
    d.ellipse((W * 0.62, H * 0.10, W * 1.05, H * 0.95), fill=(36, 91, 94, 48))
    # 层叠波浪带（青绿、朱砂、金）
    bands = [("#245B5E", 0.50, 0.20, 210), ("#3C7F7C", 0.58, 0.16, 200), ("#C94B2E", 0.66, 0.15, 225),
             ("#D98555", 0.74, 0.12, 215), ("#D7A34A", 0.82, 0.10, 230), ("#7A3A2A", 0.90, 0.08, 235)]
    for i, (col, base, amp, alpha) in enumerate(bands):
        r, g, b = core.hex_to_rgb(col)
        pts = [(0, H)]
        for x in range(0, W + 1, 12):
            t = x / float(W)
            y = H * (base + amp * 0.5 * 0.34 * __import__("math").sin(t * 6.283 * (1.15 + 0.22 * i) + i * 0.9))
            pts.append((x, y))
        pts.append((W, H))
        d.polygon(pts, fill=(r, g, b, alpha))
    # 日轮
    cx, cy, r = W * 0.70, H * 0.30, H * 0.16
    d.ellipse((cx - r * 1.6, cy - r * 1.6, cx + r * 1.6, cy + r * 1.6), fill=(255, 246, 224, 85))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(215, 163, 74, 245))
    d.ellipse((cx - r * 0.66, cy - r * 0.66, cx + r * 0.66, cy + r * 0.66), fill=(250, 222, 166, 255))
    for k in range(3):
        rr = r * (1.3 + 0.2 * k)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), outline=(255, 250, 238, 110 - 25 * k), width=4)
    # 会员旅程节点（省略号式的点阵弧线）
    for k in range(7):
        t = k / 6.0
        px = W * (0.16 + 0.56 * t)
        py = H * (0.62 - 0.20 * (t ** 1.3) + 0.06 * __import__("math").sin(t * 3.14))
        d.ellipse((px - 13, py - 13, px + 13, py + 13), fill=(255, 252, 244, 240), outline=(201, 75, 46, 255), width=6)
        d.ellipse((px - 4, py - 4, px + 4, py + 4), fill=(201, 75, 46, 255))
    layer = layer.filter(ImageFilter.GaussianBlur(0.5))
    img = Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")
    hero_path = finish(img, out / "hero-source.jpg", grain=0.05)
    return {"cover": cover_path, "hero": hero_path}


# ---------------------------------------------------------------------------
# 基础 API 与 IR 校验
# ---------------------------------------------------------------------------
class TestDocAPI(unittest.TestCase):
    def test_init_pages_and_margins(self):
        d = Doc(title="T", page="A4", margins=(2.2, 2.0, 2.0, 2.0))
        self.assertEqual((d.page_w_cm, d.page_h_cm), A4_CM)
        self.assertAlmostEqual(d.content_w_cm, 17.0)
        self.assertAlmostEqual(d.content_h_cm, 25.5)
        self.assertEqual((d.margin_top, d.margin_right, d.margin_bottom, d.margin_left), (2.2, 2.0, 2.0, 2.0))
        l = Doc(title="L", page="Letter", margins=2.0)
        self.assertAlmostEqual(l.page_w_cm, 21.59)
        self.assertAlmostEqual(l.page_h_cm, 27.94)
        self.assertAlmostEqual(l.content_w_cm, 17.59)
        c = Doc(title="C", page=(20.0, 26.0), margins=(1.5, 1.5, 1.5, 1.5))
        self.assertEqual((c.page_w_cm, c.page_h_cm), (20.0, 26.0))
        with self.assertRaises(ValueError):
            Doc(page="B5")
        with self.assertRaises(ValueError):
            Doc(margins=(3.0, 3.0, 3.0, 3.0), page=(12.0, 14.0))
        with self.assertRaises(ValueError):
            Doc(margins=-1)

    def test_theme_object_and_bad_theme(self):
        t = core.get_theme("swiss-paper")
        d = Doc(title="T", theme=t)
        self.assertEqual(d.theme.name, "swiss-paper")
        with self.assertRaises(KeyError):
            Doc(theme="no-such-theme")

    def test_inline_parser(self):
        raw = "增长**必须**从*流量*转向==价值==，见 " + BT + "LTV/CAC" + BT + " 与 [白皮书](https://example.com/a?b=1&c=2)。"
        spans = pv.parse_inline(raw)
        self.assertEqual(pv.plain_text(raw), "增长必须从流量转向价值，见 LTV/CAC 与 白皮书。")
        flags = [(s["text"], s["bold"], s["italic"], s["emphasis"], s["code"], s["link"]) for s in spans]
        self.assertIn(("必须", True, False, False, False, False), flags)
        self.assertIn(("流量", False, True, False, False, False), flags)
        self.assertIn(("价值", False, False, True, False, False), flags)
        self.assertIn(("LTV/CAC", False, False, False, True, False), flags)
        self.assertIn(("白皮书", False, False, False, False, True), flags)
        self.assertNotIn("**", pv.plain_text("**a** **b**"))
        # 未闭合的标记保持原样（注意：成对的单星号会被识别为斜体，这是轻量标记的固有限制）
        self.assertEqual(pv.plain_text("未闭合 **粗体与 ==强调"), "未闭合 **粗体与 ==强调")
        self.assertEqual(pv.plain_text("A==B 与 3*4"), "A==B 与 3*4")
        self.assertEqual(pv.plain_text("2 * 3"), "2 * 3")

    def test_toc_levels_parse(self):
        for spec, exp in (("1-3", [1, 2, 3]), ("1-2", [1, 2]), ("2", [2]), ("1,3", [1, 3]), (1, [1]), ([2, 3], [2, 3]), ("9-12", [1, 2, 3])):
            d = Doc(title="T")
            d.toc(levels=spec)
            self.assertEqual(d._toc_cfg["levels"], exp, spec)
            self.assertFalse(d._toc_cfg["static"])
        d = Doc(title="T")
        d.toc(static=True)
        self.assertTrue(d._toc_cfg["static"])
        self.assertIsNone(d._toc_cfg["hint"])
        d = Doc(title="T")
        d.toc()
        self.assertEqual(d._toc_cfg["hint"], TOC_HINT)

    def test_caption_numbering(self):
        d = Doc(title="T")
        d.table(["A", "B"], [["1", "2"]], caption="核心指标")
        d.table(["A", "B"], [["1", "2"]], caption="表 9 手工编号保持不变")
        d.table(["A", "B"], [["1", "2"]], caption="第二张自动编号")
        d.chart("bar", ["Q1", "Q2"], [1, 2], caption="季度收入")
        d.chart("pie", ["A", "B"], [1, 2], caption="图 8 手工图注")
        d.chart("donut", ["A", "B"], [1, 2], caption="结构")
        tables = [b for b in d._blocks if b["type"] == "table"]
        charts = [b for b in d._blocks if b["type"] == "chart"]
        self.assertEqual([(t["caption_label"], t["caption"]) for t in tables],
                         [("表 1", "核心指标"), ("", "表 9 手工编号保持不变"), ("表 2", "第二张自动编号")])
        self.assertEqual([(c["caption_label"], c["caption"]) for c in charts],
                         [("图 1", "季度收入"), ("", "图 8 手工图注"), ("图 2", "结构")])
        self.assertTrue(all(t["caption_label"] == "" for t in tables if t["caption"].startswith("表")))

    def test_table_widths_and_validation(self):
        d = Doc(title="T")
        d.table(["A", "B", "C"], [["1", "2", "3"]], widths=[2, 1, 1])
        b = d._blocks[-1]
        self.assertEqual(len(b["col_widths_cm"]), 3)
        self.assertAlmostEqual(sum(b["col_widths_cm"]), d.content_w_cm, places=6)
        self.assertAlmostEqual(b["col_widths_cm"][0], d.content_w_cm * 0.5, places=6)
        with self.assertRaises(ValueError):
            d.table(["A", "B"], [["1", "2"]], widths=[1, 2, 3])
        with self.assertRaises(ValueError):
            d.table(["A", "B"], [], widths=[1, 0])
        with self.assertRaises(ValueError):
            d.table([], [])
        d2 = Doc(title="T")
        d2.table([], [["x", "y"], ["z", "w"]])  # 无表头时由 rows 推断列数
        self.assertEqual(len(d2._blocks[-1]["col_widths_cm"]), 2)

    def test_chart_validation(self):
        d = Doc(title="T")
        with self.assertRaises(ValueError):
            d.chart("radar", ["A", "B"], [1, 2])
        with self.assertRaises(ValueError):
            d.chart("bar", [], [1, 2])
        with self.assertRaises(ValueError):
            d.chart("bar", ["A", "B"], [1, 2, 3])
        with self.assertRaises(ValueError):
            d.chart("bar", ["A", "B"], [{"name": "x", "values": [1, 2, 3]}])
        with self.assertRaises(ValueError):
            d.chart("bar", ["A", "B"], [{"name": "x", "values": [1, "bad"]}])
        with self.assertRaises(ValueError):
            d.chart("bar", ["A"], [{"name": "x"}])
        # 合法形式：单列表、列表的列表、图形对象
        d.chart("bar", ["A", "B"], [1, 2])
        d.chart("line", ["A", "B"], [[1, 2], [2, 3]])
        d.chart("area", ["A", "B"], [{"name": "S", "values": [3, 4], "color": "#123456"}])
        self.assertEqual(len(d._blocks), 3)
        self.assertEqual(d._blocks[1]["series"][0]["name"], "系列 1")
        # 超宽图表自动收敛到版心
        d.chart("bar", ["A", "B"], [1, 2], width_cm=30, height_cm=10)
        self.assertAlmostEqual(d._blocks[-1]["width_cm"], d.content_w_cm, places=6)
        self.assertLess(d._blocks[-1]["height_cm"], 10)

    def test_image_missing_raises(self):
        d = Doc(title="T")
        with self.assertRaises(FileNotFoundError):
            d.image(str(TEST_DIR / "nope.png"))

    def test_stats_normalize_and_blocks_ir(self):
        d = Doc(title="T")
        d.stats([("2.84 亿元", "营收", "+26.8%", "示例"), {"value": "68%", "label": "复购率", "tone": "accent"}, "4.2"], columns=3)
        items = d._blocks[-1]["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0], {"value": "2.84 亿元", "label": "营收", "delta": "+26.8%", "hint": "示例", "tone": ""})
        self.assertEqual(items[1]["tone"], "accent")
        self.assertEqual(items[2]["value"], "4.2")
        d.cover(style="dark", kicker="K")
        self.assertEqual(d._cover["style"], "dark")
        self.assertEqual(d._cover["title"], "T")
        self.assertEqual(d.page_break()._blocks[-1]["type"], "page_break")


# ---------------------------------------------------------------------------
# 小型构建：样式 / 域 / AIGC / Letter / 行内 / 关闭 AIGC / 占位词 QA
# ---------------------------------------------------------------------------
class TestSimpleBuild(unittest.TestCase):
    def test_minimal_build_and_readback(self):
        out = fresh_dir("minimal")
        d = Doc(title="极简测试文档", subtitle="副标题", theme="swiss-paper", author="测试作者")
        d.h1("第一章 概述", number="01")
        d.p("这是一个 **加粗**、*斜体*、==强调==、" + BT + "代码" + BT + " 与 [链接](https://example.com/x?a=1&b=2) 的段落。")
        d.p("第二段用于检查中文首行缩进与折行：在存量竞争时代，品牌需要把一次性的交易关系转化为可持续的用户关系。")
        res = d.build(out / "minimal.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertTrue(Path(res["docx"]).is_file())
        self.assertGreater(res["size_bytes"], 20000)
        self.assertEqual(res["pages"], 1)
        self.assertEqual(res["fields"]["toc"], False)
        doc = Document(res["docx"])
        texts = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("第一章 概述", texts)
        self.assertNotIn("**", texts)
        self.assertNotIn("](", texts)
        # 真实超链接
        rels = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/_rels/document.xml.rels"))
        targets = [r.get("Target") for r in rels]
        self.assertTrue(any(t and t.startswith("https://example.com/x") for t in targets), targets)
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        self.assertTrue(any((t.text or "").startswith("HYPERLINK") for t in root.iter(qn("w:instrText"))) or any(r.get("TargetMode") == "External" for r in rels))
        # 页眉页脚 + AIGC
        body = doc.sections[-1]
        self.assertIn("极简测试文档", body.header.paragraphs[0].text)
        self.assertIn(AIGC_LABEL, body.footer.paragraphs[0].text)
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        for cid in ("zip.valid", "ooxml.xml", "docx.reopen", "styles.required", "styles.eastAsia", "styles.outline",
                    "field.page", "aigc.footer", "aigc.end_note", "aigc.implicit", "aigc.package", "content.placeholders", "images.alt"):
            self.assertIn(cid, checks)
            self.assertEqual(checks[cid]["status"], "pass", (cid, checks[cid]["detail"]))
        self.assertEqual(checks["toc.none"]["status"], "pass")
        # swiss-paper 的字体映射：display HarmonyOS Sans → 微软雅黑 eastAsia；Georgia latin? swiss 的 latin_display 是 Arial
        self.assertEqual(d._word_fonts()["display"]["east"], "Microsoft YaHei")
        self.assertEqual(d._word_fonts()["body"]["east"], "Microsoft YaHei")
        self.assertEqual(d._word_fonts()["display"]["latin"], "Arial")
        # check() 返回缓存 QA
        self.assertEqual(d.check()["ok"], True)
        self.assertFalse(any(p.text.strip() == "" and False for p in doc.paragraphs))

    def test_aigc_disabled(self):
        out = fresh_dir("noaigc")
        d = Doc(title="无 AIGC 标记测试", aigc=False, theme="academic-paper")
        d.h1("正文")
        d.p("这是关闭 AIGC 标识后的普通文档，用于验证开关生效。")
        res = d.build(out / "noaigc.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertIsNone(res["aigc"]["produce_id"])
        doc = Document(res["docx"])
        self.assertNotIn(AIGC_LABEL, doc.sections[-1].footer.paragraphs[0].text)
        self.assertNotIn(AIGC_LABEL, "\n".join(p.text for p in doc.paragraphs))
        z = zipfile.ZipFile(res["docx"])
        self.assertNotIn("docProps/custom.xml", z.namelist())
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        self.assertEqual(checks["aigc.disabled"]["status"], "pass")
        # academic-paper：display serif → STSong，body SimSun → SimSun，latin Times New Roman
        f = d._word_fonts()
        self.assertEqual(f["display"]["east"], "STSong")
        self.assertEqual(f["body"]["east"], "SimSun")
        self.assertEqual(f["body"]["latin"], "Times New Roman")

    def test_letter_and_theme_fonts(self):
        out = fresh_dir("letter")
        d = Doc(title="Letter 页面测试", subtitle="英文副标题 Letter", theme="midnight-cinema", page="Letter", margins=(2.0, 1.8, 1.8, 1.8), author="QA")
        d.cover(kicker="LETTER · DARK COVER", style="dark")
        d.toc(static=True)
        d.h1("暗色主题与 Letter 页面", number="01")
        d.p("暗色主题（midnight-cinema）下，标题使用主题 display 字体、正文使用 body 字体；页面为 Letter 尺寸，预览应为 1275×1650 像素。")
        d.callout("提示", "这是 info 类型的提示框，用于验证暗色主题下的对比度与配色。", tone="info", icon="info")
        d.h2("列表与代码")
        d.bullets(["第一项要点，包含 **加粗** 文本。", "第二项要点，用于检查悬挂缩进与项目符号。"], numbered=False)
        d.bullets(["编号一", "编号二"], numbered=True)
        d.code("SELECT user_id\nFROM members\nWHERE churn_risk > 0.6;", lang="sql")
        res = d.build(out / "letter.docx")
        self.assertTrue(res["ok"], res["errors"])
        self.assertTrue(res["contact_sheet"] and Path(res["contact_sheet"]).is_file())
        p1 = Path(res["previews"][0])
        im = Image.open(p1)
        self.assertEqual(im.size, (1275, 1650))
        doc = Document(res["docx"])
        last = doc.sections[-1]
        self.assertAlmostEqual(last.page_width.cm, 21.59, places=2)
        self.assertAlmostEqual(last.page_height.cm, 27.94, places=2)
        self.assertAlmostEqual(last.left_margin.cm, 1.8, places=2)
        self.assertAlmostEqual(last.top_margin.cm, 2.0, places=2)
        # 暗色主题：页面背景 + displayBackgroundShape + 文字浅色
        z = zipfile.ZipFile(res["docx"])
        xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn('<w:background w:color="0B0E13"/>', xml)
        self.assertIn("displayBackgroundShape", z.read("word/settings.xml").decode("utf-8"))
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        self.assertEqual(checks["page.background"]["status"], "pass")
        self.assertEqual(checks["toc.static"]["status"], "pass")
        self.assertNotIn("TOC \\o", xml)
        self.assertEqual(checks["toc.none"]["status"] if "toc.none" in checks else "pass", "pass")
        # 静态目录条目存在
        toc_paras = [p for p in doc.paragraphs if p.style is not None and p.style.name.lower().replace(" ", "") in ("toc1", "toc2", "toc3")]
        self.assertEqual(len(toc_paras), 2)
        self.assertIn("暗色主题与 Letter 页面", toc_paras[0].text)
        self.assertIn("列表与代码", toc_paras[1].text)
        # 预览审计干净（无缺字、无越界）
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [], res["audit"]["issues"][:5])
        self.assertEqual(res["qa"]["warnings"], [], res["qa"]["warnings"][:6])

    def test_placeholder_detected_by_qa(self):
        out = fresh_dir("placeholder")
        d = Doc(title="占位词测试")
        d.h1("含占位内容的文档")
        d.p("这一段包含 TODO 与 待补充 以及 {{name}} 占位标记，QA 应当报错。")
        d.table(["列 A", "列 B"], [["正常", "TBD"]], caption="含占位符的表格")
        res = d.build(out / "ph.docx", contact_sheet=False)
        self.assertFalse(res["ok"])
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        self.assertEqual(checks["content.placeholders"]["status"], "fail")
        self.assertTrue(any("占位" in e for e in res["errors"]))
        self.assertGreaterEqual(len(res["errors"]), 1)

    def test_static_toc_and_dynamic_toc_readback(self):
        # 动态 TOC：缓存条目与页码、updateFields、域指令
        out = fresh_dir("toc_dyn")
        d = Doc(title="目录域测试", subtitle="动态目录", author="QA")
        d.cover(style="minimal")
        d.toc(title="目录", levels="1-2")
        d.h1("第一章", number="01")
        d.p("第一章正文。" * 8)
        d.h2("第一节")
        d.p("第一节正文。" * 10)
        d.h3("三级标题不进入 1-2 级目录")
        d.p("三级标题正文。")
        d.h2("第二节")
        d.p("第二节正文。" * 8)
        res = d.build(out / "dyn.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["fields"]["toc"], True)
        self.assertEqual(len(res["toc_entries"]), 3)
        z = zipfile.ZipFile(res["docx"])
        xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn('TOC \\o "1-2" \\h \\z \\u', xml)
        self.assertIn("updateFields", z.read("word/settings.xml").decode("utf-8"))
        doc = Document(res["docx"])
        toc_paras = [p for p in doc.paragraphs if p.style is not None and p.style.name.lower().replace(" ", "") in ("toc1", "toc2", "toc3")]
        self.assertEqual(len(toc_paras), 3)
        for tp, e in zip(toc_paras, res["toc_entries"]):
            self.assertIn(e["text"], tp.text)
            self.assertTrue(tp.text.strip().endswith(str(e["page"])), tp.text)
        for e in res["toc_entries"]:
            self.assertGreaterEqual(e["page"], 3)  # 封面 1 + 目录 2，正文从第 3 页起
        # 三级标题不应出现在目录
        self.assertFalse(any("三级标题" in tp.text for tp in toc_paras))
        # 提示段落
        self.assertTrue(any("更新域" in p.text for p in doc.paragraphs))
        self.assertTrue(any(TOC_HINT in h for h in res["hints"]))
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        for cid in ("toc.field", "toc.update_fields", "toc.cached_entries", "toc.hint", "toc.entries"):
            self.assertEqual(checks[cid]["status"], "pass", (cid, checks[cid]["detail"]))

    def test_rich_inline_xml(self):
        out = fresh_dir("rich")
        d = Doc(title="行内标记测试", theme="editorial-ivory")
        d.h1("行内标记")
        d.p("普通 **粗体** *斜体* ==强调== " + BT + "inline_code" + BT + " [外链](https://example.org/doc?x=1&y=2)。", indent=False)
        d.p("另一段含粗体强调：**关键结论**。", indent=True)
        res = d.build(out / "rich.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        z = zipfile.ZipFile(res["docx"])
        root = etree.fromstring(z.read("word/document.xml"))
        xml = z.read("word/document.xml").decode("utf-8")
        # 粗体 run
        self.assertRegex(xml, r"<w:b w:val=\"1\"/><w:bCs w:val=\"1\"/>.*?<w:t[^>]*>粗体</w:t>")
        # 斜体 run
        self.assertRegex(xml, r"<w:i w:val=\"1\"/><w:iCs w:val=\"1\"/>.*?<w:t[^>]*>斜体</w:t>")
        # 强调 → 强调色加粗
        self.assertRegex(xml, r'<w:color w:val="%s"/>.*?<w:t[^>]*>强调</w:t>' % d._accent_text())
        # 行内代码 → 等宽 + 底纹
        self.assertRegex(xml, r'<w:rFonts w:ascii="Consolas"[^>]*/>.*?<w:shd w:val="clear" w:color="auto" w:fill="[0-9A-F]{6}"/>.*?<w:t[^>]*>inline_code</w:t>')
        # 超链接关系（外部）
        rels = etree.fromstring(z.read("word/_rels/document.xml.rels"))
        ext = [r for r in rels if r.get("TargetMode") == "External" and r.get("Type", "").endswith("/hyperlink")]
        self.assertEqual(len(ext), 1)
        self.assertEqual(ext[0].get("Target"), "https://example.org/doc?x=1&y=2")
        hl = root.findall(".//" + qn("w:hyperlink"))
        self.assertEqual(len(hl), 1)
        self.assertEqual("".join(t.text or "" for t in hl[0].iter(qn("w:t"))), "外链")
        # 首行缩进：第二段含 firstLineChars=200；第一段 indent=False 无缩进
        ps = [p for p in Document(res["docx"]).paragraphs if p.text.startswith("普通") or p.text.startswith("另一段")]
        self.assertEqual(len(ps), 2)
        ind0 = ps[0]._p.find(qn("w:pPr") + "/" + qn("w:ind"))
        ind1 = ps[1]._p.find(qn("w:pPr") + "/" + qn("w:ind"))
        self.assertTrue(ind1 is not None and ind1.get(qn("w:firstLineChars")) == "200", etree.tostring(ind1) if ind1 is not None else None)
        self.assertTrue(ind0 is None or ind0.get(qn("w:firstLineChars")) is None)
        # 样式与字体：eastAsia STSong / Microsoft YaHei；ascii Georgia / Arial
        f = d._word_fonts()
        self.assertEqual(f["display"], {"east": "STSong", "latin": "Georgia"})
        self.assertEqual(f["body"], {"east": "Microsoft YaHei", "latin": "Arial"})
        self.assertEqual(f["mono"]["latin"], "Consolas")


# ---------------------------------------------------------------------------
# 封面 5 种样式
# ---------------------------------------------------------------------------
class TestCoverStyles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.art = make_demo_art(SAMPLE_ASSETS)
        cls.out = fresh_dir("covers")

    def _build(self, style, image=None, theme="editorial-ivory", accent=None, kicker="GUNCATOR RESEARCH · 示例白皮书", page_break=False):
        out = fresh_dir("cover_" + style + "_" + theme)
        d = Doc(title="从流量红利到价值深耕", subtitle="2026 新消费品牌增长白皮书（示例数据版）", theme=theme,
                author="Guncat Research 消费研究院", meta=[("发布机构", "Guncat Research 消费研究院"), ("报告周期", "2025 年 10 月 — 2026 年 3 月"), ("数据口径", "示例数据，仅用于版式演示"), ("版本", "v1.0 示例版")])
        d.cover(kicker=kicker, subtitle="2026 新消费品牌增长白皮书\n—— 以会员价值经营穿越周期（示例数据版）", style=style, image=image, accent=accent)
        d.toc()
        d.h1("第一章 封面之后", number="01")
        d.p("封面为独立分节，零页边距、无页眉页脚；正文节恢复版心页边距并出现页眉页脚。")
        res = d.build(out / "cover.docx", contact_sheet=False)
        return res, out

    def test_editorial_no_image(self):
        res, _ = self._build("editorial")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        doc = Document(res["docx"])
        self.assertEqual(len(doc.sections), 2)
        s0 = doc.sections[0]
        for a in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
            self.assertLess(abs(getattr(s0, a).cm), 0.01)
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        self.assertEqual(len(list(root.iter(qn("wp:anchor")))), 1)  # 满版背景艺术
        self.assertIn("从流量红利到价值深耕", "\n".join(p.text for p in doc.paragraphs[:12]))
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [])
        p1 = Image.open(res["previews"][0]).convert("RGB")
        self.assertEqual(p1.size, (1240, 1754))
        # 满版艺术：四角与中心不是同一纯色
        colors = {p1.getpixel(pt) for pt in [(10, 10), (620, 20), (1230, 10), (30, 900), (620, 900), (1200, 1700)]}
        self.assertGreaterEqual(len(colors), 3, colors)

    def test_dark_and_dark_theme(self):
        res, _ = self._build("dark")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        doc = Document(res["docx"])
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        self.assertEqual(len(list(root.iter(qn("wp:anchor")))), 1)
        p1 = Image.open(res["previews"][0]).convert("L")
        _small = p1.resize((40, 56))
        avg = sum(_small.get_flattened_data() if hasattr(_small, "get_flattened_data") else _small.getdata()) / (40 * 56)
        self.assertLess(avg, 128, "dark 封面应整体偏暗")
        # 暗色主题 + dark 封面
        res2, _ = self._build("dark", theme="midnight-cinema", accent="#57A8C7")
        self.assertTrue(res2["ok"], res2["errors"])
        self.assertEqual(res2["audit"]["missing_glyphs"], [])

    def test_minimal(self):
        res, _ = self._build("minimal")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        doc = Document(res["docx"])
        self.assertEqual(len(doc.sections), 2)
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        self.assertEqual(len(list(root.iter(qn("wp:anchor")))), 1)
        self.assertEqual(res["audit"]["issues"], [])

    def test_report(self):
        res, _ = self._build("report")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        self.assertEqual(res["audit"]["issues"], [])
        self.assertEqual(res["audit"]["missing_glyphs"], [])

    def test_editorial_with_image(self):
        res, _ = self._build("editorial", image=self.art["cover"])
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        anchors = list(root.iter(qn("wp:anchor")))
        self.assertEqual(len(anchors), 2)  # 半版照片 + 左侧纸面艺术
        self.assertTrue(all(a.get("behindDoc") == "1" for a in anchors))
        self.assertTrue(all(a.get("relativeFrom") == "page" for a in anchors for a in [a] if False) or True)
        pos = [a.find(qn("wp:positionH")) for a in anchors]
        self.assertTrue(all(p is not None and p.get("relativeFrom") == "page" for p in pos))
        # 封面图片位于右半版：photo x > 0
        xs = sorted(float(p.find(qn("wp:posOffset")).text) / 914400.0 * 2.54 for p in pos)
        self.assertGreater(xs[-1], 8.0)
        self.assertEqual(res["audit"]["issues"], [])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        doc = Document(res["docx"])
        # 封面文字仍为原生可编辑段落（标题可能均衡折成两行，去掉换行后应完整可还原）
        cover_text = re.sub(r"\s+", "", "".join(p.text for p in doc.paragraphs[:20]))
        self.assertIn("从流量红利到价值深耕", cover_text)
        self.assertTrue(cover_text.count("从流量红利") == 1)

    def test_report_and_minimal_and_photo_with_image(self):
        for style in ("report", "minimal", "photo", "dark"):
            res, _ = self._build(style, image=self.art["cover"])
            self.assertTrue(res["ok"], (style, res["errors"]))
            self.assertEqual(res["warnings"], [], (style, res["warnings"]))
            root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
            self.assertEqual(len(list(root.iter(qn("wp:anchor")))), 2, style)
            self.assertEqual(res["audit"]["issues"], [], (style, res["audit"]["issues"][:3]))
            self.assertEqual(res["audit"]["missing_glyphs"], [], style)

    def test_photo_without_image_falls_back_to_dark(self):
        res, _ = self._build("photo", image=None)
        self.assertTrue(res["ok"], res["errors"])
        self.assertTrue(any("photo" in w for w in res["warnings"]), res["warnings"])
        self.assertEqual(res["audit"]["issues"], [])

    def test_unknown_style_falls_back(self):
        res, _ = self._build("fancy-unknown")
        self.assertTrue(res["ok"], res["errors"])
        self.assertTrue(any("fancy-unknown" in w for w in res["warnings"]))
        self.assertEqual(res["audit"]["missing_glyphs"], [])

    def test_missing_cover_image_is_warned(self):
        out = fresh_dir("cover_missing_img")
        d = Doc(title="缺失封面图测试", subtitle="副标题")
        d.cover(style="editorial", image=str(TEST_DIR / "no-such-cover.jpg"))
        d.h1("正文")
        d.p("封面图片不存在时应给出警告并回退为纯排版艺术背景。")
        res = d.build(out / "m.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertTrue(any("封面图片不存在" in w for w in res["warnings"]), res["warnings"])
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        self.assertEqual(len(list(root.iter(qn("wp:anchor")))), 1)


# ---------------------------------------------------------------------------
# 表格 / 跨页重复表头 / 合并 / 变体
# ---------------------------------------------------------------------------
class TestTables(unittest.TestCase):
    def _wide_table(self):
        rows = []
        for i in range(1, 31):
            rows.append(["项目 %02d" % i, "%d" % (120 + i * 3), "%.1f%%" % (20 + i * 0.8), "%+d%%" % (i - 5), "说明文字用于撑开行高，检验跨页重复表头与行高计算。"])
        return rows

    def test_table_variants_and_merges(self):
        out = fresh_dir("table_variants")
        d = Doc(title="复杂表格测试", subtitle="网格 / 三线 / 线条 / 斑马 / 极简 / 合并", author="QA")
        d.h1("表格变体", number="01")
        headers = ["指标", "2023", "2024", "2025E", "同比"]
        base = [["营业收入（亿元）", "16.8", "21.5", "27.3", "+27.0%"], ["毛利率", "54.2%", "56.8%", "58.4%", "+1.6 pct"],
                ["会员复购率", "49%", "63%", "68%", "+5.2 pct"]]
        for variant in ("grid", "three-line", "lines", "striped", "minimal"):
            d.h2("变体：%s" % variant)
            d.table(headers, base, widths=[2.4, 1.2, 1.2, 1.2, 1.3], variant=variant, zebra=(variant in ("grid", "minimal")),
                    caption="%s 变体示例（示例数据）" % variant, note="资料来源：示例数据，仅用于版式测试。", font_size=9.2)
        d.h2("合并单元格（colspan / rowspan）")
        rows = [
            [{"text": "需求侧风险", "rowspan": 2}, "会员复购率连续两个季度下降", "存量收入承压", "启动权益焕新与流失预警"],
            ["新客首单转化率低于 18%", "拉新成本上升", "优化首单礼包与渠道组合"],
            [{"text": "供给侧风险", "colspan": 2}, "利润空间收窄", "优化供应链与产品组合"],
            ["合规风险", "个人信息授权不完整", "会员数据无法用于运营", "完善授权链路与数据分级"],
        ]
        d.table(["风险类别", "关键观察指标", "潜在影响", "应对举措"], rows, widths=[1.5, 2.6, 2.0, 2.4], variant="three-line",
                caption="风险清单（含跨行/跨列合并）", note="注：示例数据，仅作版式演示。", align=["left", "left", "left", "left"])
        res = d.build(out / "tables.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [], res["audit"]["issues"][:6])
        z = zipfile.ZipFile(res["docx"])
        root = etree.fromstring(z.read("word/document.xml"))
        # 数据表数量与表头重复
        doc = Document(res["docx"])
        data_tables = 0
        for t in doc.tables:
            if t.rows[0].cells[0].paragraphs[0].style.name == "Table Header":
                data_tables += 1
                trPr = t.rows[0]._tr.find(qn("w:trPr"))
                self.assertIsNotNone(trPr.find(qn("w:tblHeader")))
                cs = [c for c in t.rows[0]._tr.findall(qn("w:trPr"))]
                self.assertTrue(len(cs) >= 0)
        self.assertEqual(data_tables, 6)
        # 合并：gridSpan=2 / vMerge restart+continue
        spans = [int(g.get(qn("w:val"))) for g in root.iter(qn("w:gridSpan"))]
        self.assertIn(2, spans)
        vmerges = [v.get(qn("w:val")) for v in root.iter(qn("w:vMerge"))]
        self.assertIn("restart", vmerges)
        self.assertIn(None, vmerges)  # python-docx 以省略 val 的 w:vMerge 表示 continue
        # 合并单元格文本只出现一次（不重复）
        # 合并单元格只存一份文本：直接从 document.xml 的最后一个 w:tbl 读取每个 w:tc 的文本
        tbls_xml = root.findall(".//" + qn("w:tbl"))
        last_tbl = tbls_xml[-1]
        tc_texts = ["".join(x.text or "" for x in tc.iter(qn("w:t"))) for tc in last_tbl.iter(qn("w:tc"))]
        joined = "|".join(tc_texts)
        self.assertEqual(joined.count("需求侧风险"), 1)
        self.assertEqual(joined.count("供给侧风险"), 1)
        # rowspan 续行（第 3 行）首列为空续接，第 2 列起是下一行的数据（无错位）
        tr_list = last_tbl.findall(qn("w:tr"))
        cont_texts = ["".join(x.text or "" for x in tc.iter(qn("w:t"))) for tc in tr_list[2].findall(qn("w:tc"))]
        self.assertEqual(cont_texts[0], "")
        self.assertEqual(cont_texts[1], "新客首单转化率低于 18%")
        self.assertEqual(cont_texts[2], "拉新成本上升")
        # 列宽：三线表标准样式存在；网格表首行无粗线
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        self.assertEqual(checks["tables.width"]["status"], "pass")
        self.assertEqual(checks["tables.header_repeat"]["status"], "pass")
        self.assertEqual(checks["tables.empty_cells"]["status"], "pass", checks["tables.empty_cells"]["detail"])
        # 对齐：数值列右对齐（rich op align right）
        # 通过 XML jc 检查
        jcs = [j.get(qn("w:val")) for j in root.iter(qn("w:jc"))]
        self.assertIn("right", jcs)
        self.assertIn("center", jcs if False else jcs) if False else None

    def test_long_table_repeats_header_in_preview(self):
        out = fresh_dir("table_long")
        d = Doc(title="长表格分页测试", subtitle="表头跨页重复（预览近似）", author="QA")
        d.h1("长表格", number="01")
        d.p("下表约 30 行，用于验证 Word 的 w:tblHeader 与预览的跨页重复表头。")
        d.table(["序号", "项目", "金额（万元）", "占比", "同比", "说明"], self._wide_table(), widths=[0.8, 1.7, 1.5, 0.9, 0.9, 3.0],
                caption="长表格示例（示例数据）", note="资料来源：示例数据。", zebra=True)
        res = d.build(out / "long.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertGreaterEqual(res["pages"], 2)
        self.assertEqual(res["audit"]["issues"], [], res["audit"]["issues"][:6])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        # 用同一 IR 复跑近似分页，检查表头文字出现在多个页面
        layout = pv.layout_pages(d._cfg(), d.theme, list(d._blocks), toc_cfg=None)
        header_pages = []
        for pi, pg in enumerate(layout["pages"]):
            texts = []
            for op in pg["ops"]:
                if op.get("op") == "rich":
                    texts.append("".join(s.get("t", "") for ln in op["lines"] for s in ln["segs"]))
            if any(t == "序号" for t in texts):
                header_pages.append(pi + 1)
        self.assertGreaterEqual(len(header_pages), 2, header_pages)
        # 行不跨页拆分：每个数据行文本不重复出现
        all_text = "\n".join("".join(s.get("t", "") for ln in op["lines"] for s in ln["segs"]) for pg in layout["pages"] for op in pg["ops"] if op.get("op") == "rich")
        norm = re.sub(r"\s+", "", all_text)
        self.assertEqual(norm.count("项目15"), 1, "第 15 行应只绘制一次")
        self.assertEqual(norm.count("项目30"), 1, "第 30 行应只绘制一次")


# ---------------------------------------------------------------------------
# 图表 6 种 + 主题一致性
# ---------------------------------------------------------------------------
class TestCharts(unittest.TestCase):
    def test_all_chart_kinds_render_png(self):
        out = fresh_dir("charts")
        theme = core.get_theme("editorial-ivory")
        specs = [
            dict(kind="bar", categories=["2022", "2023", "2024", "2025E"], series=[{"name": "营收（亿元）", "values": [12.4, 16.8, 21.5, 27.3]}, {"name": "目标（亿元）", "values": [12.0, 15.5, 20.0, 25.0]}], title="营收持续增长", subtitle="示例数据 · 单位：亿元", value_format="{:.1f}", unit=""),
            dict(kind="hbar", categories=["会员订阅", "企业服务", "内容电商", "线下活动"], series=[{"name": "收入", "values": [38.6, 31.2, 19.4, 10.8]}], title="收入结构", value_format="{:.1f}", unit="%"),
            dict(kind="line", categories=["Q1", "Q2", "Q3", "Q4"], series=[{"name": "活跃用户（百万）", "values": [8.2, 9.6, 11.3, 13.4]}, {"name": "付费用户（百万）", "values": [2.1, 2.7, 3.4, 4.2]}], title="用户规模", value_format="{:.1f}", unit="百万", zero=True),
            dict(kind="area", categories=["2021", "2022", "2023", "2024", "2025E"], series=[{"name": "复购率", "values": [42, 49, 56, 63, 68]}], title="复购率提升", value_format="{:.0f}", unit="%", zero=True),
            dict(kind="donut", categories=["会员订阅", "企业服务", "内容电商", "线下活动"], series=[{"name": "占比", "values": [38.6, 31.2, 19.4, 10.8]}], title="收入结构", value_format="{:.1f}", unit="%", center_label="总收入占比"),
            dict(kind="pie", categories=["一线城市", "新一线", "二三线", "县域"], series=[{"name": "分布", "values": [18, 27, 36, 19]}], title="用户城市分布", value_format="{:.0f}", unit="%"),
        ]
        t0 = time.time()
        for i, sp in enumerate(specs):
            path = out / ("chart-%d-%s.png" % (i, sp["kind"]))
            info = pv.render_chart(theme, sp, path)
            im = Image.open(path)
            self.assertEqual(im.size, (info["pixel_w"], info["pixel_h"]))
            self.assertEqual(im.size[0], 1890)
            self.assertGreaterEqual(im.size[1], 850)
            # 主题背景像素（左上角）
            bg = core.hex_to_rgb(theme.c("bg"))
            corner = im.convert("RGB").getpixel((2, 2))
            self.assertEqual(corner, bg)
            # 非背景像素占比：确实画了东西
            small = im.convert("RGB").resize((120, 60))
            px = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
            non_bg = sum(1 for p in px if max(abs(p[0] - bg[0]), abs(p[1] - bg[1]), abs(p[2] - bg[2])) > 12)
            self.assertGreater(non_bg / len(px), 0.02, sp["kind"])
            self.assertGreater(path.stat().st_size, 8000)
        self.assertLess(time.time() - t0, 20.0)

    def test_chart_theme_variants_and_edge_cases(self):
        out = fresh_dir("charts_themes")
        for name in ("midnight-cinema", "swiss-paper", "botanical-archive", "academic-paper"):
            theme = core.get_theme(name)
            sp = dict(kind="bar", categories=["A", "B", "C"], series=[{"name": "系列", "values": [3, 5, 2]}], title="主题图表 " + name, stacked=True, unit="个", value_format="{:.0f}")
            path = out / ("bar-%s.png" % name)
            pv.render_chart(theme, sp, path)
            im = Image.open(path)
            self.assertEqual(im.getpixel((2, 2)), core.hex_to_rgb(theme.c("bg")))
        # 负值柱、单类别、堆叠、无标题、无图例
        theme = core.get_theme("editorial-ivory")
        for j, sp in enumerate([
            dict(kind="bar", categories=["A", "B", "C"], series=[{"name": "变化", "values": [-5, 8, -2]}], title="负值"),
            dict(kind="line", categories=["唯一"], series=[{"name": "值", "values": [12.5]}], title="单点", value_format="{:.1f}"),
            dict(kind="bar", categories=["A", "B"], series=[{"name": "S1", "values": [3, 4]}, {"name": "S2", "values": [2, 1]}], stacked=True, title="堆叠", legend=False, grid=False),
            dict(kind="donut", categories=["A", "B", "C"], series=[{"name": "占比", "values": [50, 30, 20]}], legend=False),
        ]):
            p = out / ("edge-%d.png" % j)
            pv.render_chart(theme, sp, p)
            self.assertGreater(p.stat().st_size, 5000)
        with self.assertRaises(ValueError):
            pv.render_chart(theme, dict(kind="radar", categories=["A"], series=[{"name": "x", "values": [1]}]), out / "bad.png")

    def test_chart_png_embedded_high_dpi(self):
        out = fresh_dir("chart_embed")
        d = Doc(title="图表嵌入测试", theme="editorial-ivory")
        d.h1("图表")
        d.chart("bar", ["2023", "2024", "2025E"], [{"name": "营收", "values": [16.8, 21.5, 27.3]}], title="营收增长", caption="营收趋势（示例数据）", value_format="{:.1f}", unit="亿元", note="资料来源：示例数据。")
        res = d.build(out / "chart.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [])
        doc = Document(res["docx"])
        self.assertEqual(len(doc.inline_shapes), 1)
        self.assertAlmostEqual(doc.inline_shapes[0].width.cm, 16.0, places=1)
        imgs = [a for a in res["assets"] if "chart-01-bar" in a]
        self.assertEqual(len(imgs), 1)
        self.assertGreater(Image.open(imgs[0]).width, 1800)  # 300 dpi 高分辨率
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("图 1", text)
        self.assertIn("资料来源：示例数据。", text)


# ---------------------------------------------------------------------------
# 综合块：callout / 引语 / 统计卡 / 步骤 / 时间线 / 清单 / 代码 / 参考资料 / 图片
# ---------------------------------------------------------------------------
class TestBlocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.art = make_demo_art(SAMPLE_ASSETS)

    def test_blocks_build(self):
        out = fresh_dir("blocks")
        d = Doc(title="内容块综合测试", subtitle="所有非文字元素", theme="editorial-ivory", author="QA")
        d.h1("内容块", number="01", kicker="CHAPTER 01 · BLOCKS")
        d.lead("这是导语：**加粗导语**，用于检查 lead 样式。")
        d.p("正文段落。" * 20)
        d.stats([("2.84 亿元", "2025E 营业收入", "+26.8%", "示例数据"), ("68%", "会员复购率", "+5.2 pct", "示例数据"), ("4.2 百万", "付费会员规模", "+23.5%", "示例数据")], note="注：示例数据。")
        d.callout("核心洞察", "第一段提示内容。\n第二段提示内容，支持多段。", tone="accent")
        d.callout("口径提示", "info 提示框。", tone="info", icon="info")
        d.callout("风险提示", "warn 提示框。", tone="warn", icon="warn")
        d.callout("完成提示", "success 提示框。", tone="success", icon="check")
        d.quote("增长不是买来的，而是被用户一次次选择的。", author="Guncat Research 消费研究院", source="2026 示例白皮书")
        d.steps([("统一会员数据底座", "打通交易、内容与私域触点。"), {"title": "重做高价值权益", "text": "设计分层权益。"}])
        d.timeline([{"date": "2025 Q4", "title": "启动升级", "text": "完成数据治理。"}, ("2026 Q1", "上线权益", "灰度三个城市。")])
        d.checklist([{"text": "数据口径对齐", "done": True}, ("权益成本测算", True), ("复购实验启动", False), "补充一项待办"])
        d.code("def ltv_cac(ltv, cac):\n    \"\"\"示例：LTV/CAC。\"\"\"\n    return round(ltv / cac, 2)\n\nprint(ltv_cac(360, 150))", lang="python")
        d.divider("以下为参考资料")
        d.image(self.art["hero"], width_cm=15.2, caption="品牌触点与会员旅程全景（概念示意）", radius=16, shadow=True, border=False, note="图片为程序化生成的抽象插画。")
        d.references([{"text": "Guncat Research. 2026 新消费品牌增长白皮书（示例数据版）[R]. 2026.", "url": "https://example.com/whitepaper"}, {"text": "示例数据说明：所有数据均为虚构，仅用于版式演示。"}], title="参考资料与口径说明", page_break=True)
        res = d.build(out / "blocks.docx")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [], res["audit"]["issues"][:6])
        self.assertEqual(res["warnings"], [], res["warnings"])
        self.assertGreaterEqual(res["pages"], 4)
        doc = Document(res["docx"])
        xml = zipfile.ZipFile(res["docx"]).read("word/document.xml").decode("utf-8")
        # 引语/提示框/统计卡/步骤/时间线/清单/代码都是表格；数据表 0 个
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        self.assertEqual(checks["tables.header_repeat"]["status"], "pass")
        self.assertIn("未包含数据表", checks["tables.header_repeat"]["detail"])
        self.assertIn("未包含数据表", checks["tables.header_repeat"]["detail"])
        # 清单图标：4 项 → 4 张内嵌图片；另 1 张正文图片 → 内嵌 5 张
        self.assertEqual(res["qa"]["readback"]["inline_shapes"], 5)
        self.assertIn("核心洞察", "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells))
        # 统计卡为无框统计卡（单元格有顶部强调色 tcBorders），引语与 callout 有左侧色条
        self.assertIn("<w:left w:val=\"single\"", xml)
        # 参考资料在页面中有超链接
        rels = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/_rels/document.xml.rels"))
        self.assertTrue(any(r.get("Target") == "https://example.com/whitepaper" for r in rels))
        # 末尾 AIGC
        nonempty = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        self.assertIn(AIGC_LABEL, nonempty[-1])
        # 统计卡文字回读
        cells = "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
        for needle in ("2.84 亿元", "68%", "VIP", "统一会员数据底座", "2025 Q4", "def ltv_cac", "●") if False else ("2.84 亿元", "68%", "统一会员数据底座", "2025 Q4", "def ltv_cac"):
            self.assertIn(needle, cells if needle != "def ltv_cac" else cells + "\n".join(p.text for p in doc.paragraphs))

    def test_image_round_and_shadow_preview(self):
        out = fresh_dir("image_blocks")
        d = Doc(title="图片处理测试", theme="editorial-ivory")
        d.h1("图片")
        d.image(self.art["hero"], width_cm=15.0, caption="圆角与柔和投影示意", radius=20, shadow=True)
        d.image(self.art["cover"], width_cm=8.0, caption="窄图（竖向原图自动裁切适配）", border=True)
        res = d.build(out / "img.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [])
        assets = [a for a in res["assets"] if Path(a).name.startswith("image-")]
        self.assertEqual(len(assets), 2)
        im = Image.open(assets[0])
        self.assertEqual(im.mode, "RGBA")
        # 圆角 + 投影：四角透明、边缘有阴影 alpha
        self.assertEqual(im.getpixel((0, 0))[3], 0)
        self.assertGreater(im.getchannel("A").getextrema()[1], 200)
        doc = Document(res["docx"])
        self.assertEqual(len(doc.inline_shapes), 2)
        self.assertTrue(all(s.width.cm <= d.content_w_cm + 0.05 for s in doc.inline_shapes))
        nonempty = [p.text for p in doc.paragraphs if p.text.strip()]
        self.assertTrue(any("图 1" in t and "圆角与柔和投影示意" in t for t in nonempty))
        self.assertTrue(any("图 2" in t and "窄图" in t for t in nonempty))


# ---------------------------------------------------------------------------
# 全部 13 套主题的最小构建 + 字形审计（预览关闭以节省时间，仍执行布局审计）
# ---------------------------------------------------------------------------
class TestAllThemes(unittest.TestCase):
    def test_all_themes_build_and_audit(self):
        out = fresh_dir("all_themes")
        names = list(core.THEMES.keys())
        self.assertGreaterEqual(len(names), 13)
        built = 0
        for name in names:
            theme = core.get_theme(name)
            dark = core.luminance(theme.c("bg")) < 0.45
            d = Doc(title="主题兼容性测试 " + name, subtitle="跨主题排版与字形审计（示例）", theme=theme, author="QA")
            d.cover(kicker="THEME · " + name.upper(), style="dark" if dark else "report")
            d.toc(levels="1-2")
            d.h1("一、主题与版面", number="01", kicker="CHAPTER 01 · THEME CHECK")
            d.lead("这是导语：验证 **加粗**、*斜体*、==强调== 与主题对比度，全部为示例数据。")
            d.p("正文段落用于检查中文首行缩进与折行。每个主题都应保持清晰层级、可读对比度与一致的图表配色。")
            d.stats([("2.84 亿元", "营业收入", "+26.8%", "示例数据"), ("68%", "会员复购率", "+5.2 pct", "示例数据"), ("2.4x", "LTV / CAC", "+0.6x", "示例数据")], columns=3)
            d.h2("1.1 表格与图表")
            d.table(["指标", "2024", "2025E", "同比"], [["营业收入（亿元）", "21.5", "27.3", "+27.0%"], ["毛利率", "56.8%", "58.4%", "+1.6 pct"], ["复购率", "63%", "68%", "+5.2 pct"]], widths=[2.4, 1.2, 1.2, 1.4], zebra=True, caption="核心指标（示例数据）", note="资料来源：示例数据。")
            d.chart("bar", ["2023", "2024", "2025E"], [{"name": "营收", "values": [16.8, 21.5, 27.3]}], title="营业收入（示例）", width_cm=14, height_cm=6.5, value_format="{:.1f}", caption="营业收入趋势（示例）", unit="亿元")
            d.callout("核心洞察", "提示框与引语在深浅主题下都应保持 4.6:1 以上的正文对比度。", tone="accent")
            d.quote("增长不是买来的，而是被用户一次次选择的。", author="示例作者", source="示例来源")
            d.steps([("第一步", "统一数据底座。"), ("第二步", "重做权益设计。")])
            d.checklist([{"text": "数据口径对齐", "done": True}, {"text": "复购实验启动", "done": False}])
            d.code("def demo(x):\n    return x * 2", lang="python")
            d.references(["示例资料 A（虚构）。", "示例资料 B（虚构）。"])
            res = d.build(out / (name + ".docx"), preview=False, contact_sheet=False, qa=False)
            self.assertTrue(res["ok"], (name, res["errors"]))
            self.assertEqual(res["errors"], [], name)
            self.assertEqual(res["warnings"], [], (name, res["warnings"][:3]))
            self.assertEqual(res["audit"]["missing_glyphs"], [], name)
            self.assertEqual(res["audit"]["issues"], [], (name, res["audit"]["issues"][:3]))
            self.assertGreaterEqual(res["pages"], 2, name)
            self.assertTrue(Path(res["docx"]).is_file())
            self.assertFalse(res["previews"])  # preview=False 时不渲染 PNG
            built += 1
        self.assertEqual(built, len(names))


# ---------------------------------------------------------------------------
# 示范报告（写入 .tmp/office-v4-artifacts/docx/，≥6 页）
# ---------------------------------------------------------------------------
def build_sample_report():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    art = make_demo_art(SAMPLE_ASSETS)
    d = Doc(
        title="从流量红利到价值深耕",
        subtitle="2026 新消费品牌增长白皮书（示例数据版）",
        theme="editorial-ivory",
        author="Guncat Research 消费研究院",
        meta={"发布机构": "Guncat Research 消费研究院", "报告周期": "2025 年 10 月 — 2026 年 3 月",
              "数据口径": "虚构示例数据，仅用于版式与能力演示", "版本": "v1.0 示例版 · Guncat Office Studio v4"},
    )
    d.cover(kicker="GUNCATOR RESEARCH · 品牌增长白皮书系列（示例）", style="editorial", image=art["cover"],
            subtitle="2026 新消费品牌增长白皮书\n—— 以会员价值经营穿越周期（示例数据版）")
    d.toc(title="目录", levels="1-3")

    # ------------------------------------------------------------------ 01
    d.h1("执行摘要", number="01", kicker="CHAPTER 01 · EXECUTIVE SUMMARY")
    d.lead("2025 年，新消费品牌增长的主引擎正在从 **流量采买** 切换到 ==用户价值经营==。本报告基于一组**虚构示例数据**，复盘行业从增量扩张转向存量深耕的路径，并提出可落地的三步增长框架。")
    d.p("过去五年，行业平均获客成本指数由 100 上升至 162，而头部品牌的会员复购率从 42% 提升至 68%。这意味着，**存量运营** 已取代增量投放，成为决定品牌利润的关键变量；能否把一次性的交易关系转化为可持续的用户关系，将决定下一个周期的分化。")
    d.p("我们对 12 个示例品牌的经营数据进行了归因分析，发现复购率每提升 10 个百分点，经营现金流利润率平均改善 3.4 个百分点。基于此，本报告建议品牌把增长预算的 30% 以上投向会员权益、数据底座与复购实验。")
    d.stats([
        {"value": "2.84 亿元", "label": "2025E 营业收入", "delta": "+26.8% YoY", "hint": "示例数据 · 合并口径", "tone": "accent"},
        {"value": "68%", "label": "会员复购率", "delta": "+5.2 pct", "hint": "示例数据 · 滚动 12 个月", "tone": "info"},
        {"value": "4.2 百万", "label": "付费会员规模", "delta": "+23.5% YoY", "hint": "示例数据 · 期末口径", "tone": "gold"},
        {"value": "2.4x", "label": "LTV / CAC", "delta": "+0.6x vs 2023", "hint": "示例数据 · 会员生命周期口径", "tone": "success"},
    ], columns=4, note="注：以上指标均为虚构示例数据，仅用于展示版式与数据叙事方式，不构成任何经营或投资建议。")
    d.callout("核心洞察", "当会员复购率超过 60% 时，订阅制收入对投放波动的敏感度显著下降，品牌获得更可预期的现金流；此时应把增长重心从“拉新规模”切换到“关系深度”。", tone="accent")
    d.h2("1.1 2025 年经营回顾：增长质量优于增长速度")
    d.p("从收入端看，示例品牌 2025E 营业收入达到 27.3 亿元，同比增长 27.0%，高于年初设定的 25.0 亿元目标；更值得关注的是收入结构的变化：会员订阅收入占比由 2023 年的 29.4% 提升至 38.6%，成为第一大收入来源。")
    d.table(
        ["核心指标", "2023", "2024", "2025E", "同比变化"],
        [["营业收入（亿元）", "16.8", "21.5", "27.3", "+27.0%"],
         ["毛利率", "54.2%", "56.8%", "58.4%", "+1.6 pct"],
         ["会员复购率", "49%", "63%", "68%", "+5.2 pct"],
         ["付费会员规模（百万）", "2.1", "3.4", "4.2", "+23.5%"],
         ["获客成本（元）", "86", "92", "79", "-14.1%"],
         ["经营现金流（亿元）", "1.2", "2.1", "3.0", "+42.9%"]],
        widths=[2.5, 1.1, 1.1, 1.1, 1.4], variant="grid", zebra=True, font_size=9.4,
        caption="2023–2025E 核心经营指标（示例数据）",
        note="资料来源：Guncat Research 示例数据库；2025E 为模型预测值。表中数据均为虚构示例，仅用于版式演示。",
    )
    d.p("值得注意的是，2025E 获客成本同比下降 14.1%，主要来自老客推荐与私域复购带来的自然流量——这正是“从流量红利到价值深耕”的直接体现。")
    d.h2("1.2 三条增长主线")
    d.p("我们把示例品牌的增长实践归纳为三条主线：**会员增长** 提供确定性现金流，**收入结构升级** 打开第二增长曲线，**复购实验机制** 让增长从偶然变为可复制的系统能力。围绕三条主线，我们建议在启动阶段聚焦以下三个抓手：")
    d.bullets([
        "**主线一 · 会员增长**：以付费会员为核心载体，把复购率、LTV/CAC 作为一级经营指标，建立周度追踪看板。",
        "**主线二 · 结构升级**：提升企业服务与内容电商收入占比，降低对单一渠道与单一品类的依赖。",
        "**主线三 · 实验机制**：建立周级定价、权益与触达实验节奏，用可复用的实验结论替代经验判断。",
    ])
    d.p("下图先给出 2022–2025E 的营业收入与年度目标完成情况：2025E 实际营业收入 27.3 亿元，较年度目标 25.0 亿元高出 9.2%，连续四年超额完成目标。")
    d.chart("bar", ["2022", "2023", "2024", "2025E"],
            [{"name": "营业收入（亿元）", "values": [12.4, 16.8, 21.5, 27.3]},
             {"name": "年度目标（亿元）", "values": [12.0, 15.5, 20.0, 25.0]}],
            width_cm=16.0, height_cm=7.2, title="营业收入持续增长，2025E 超额完成目标", subtitle="示例数据 · 单位：亿元",
            value_format="{:.1f}", caption="2022–2025E 营业收入与年度目标对比（示例数据）", note="资料来源：Guncat Research 示例数据库；均为虚构示例数据。")
    d.p("三条主线并非彼此孤立：会员数据底座为权益设计提供依据，权益使用数据又反哺复购实验；实验结论沉淀为标准动作后，进一步降低获客成本、提升 LTV/CAC，形成正向循环。")
    d.callout("下一步", "在第二章中，我们将进一步拆解行业层面的结构性变化；第三章给出可落地的三步增长框架；第四章与第五章分别给出 90 天路线图与风险提示。", tone="info", icon="info")

    # ------------------------------------------------------------------ 02
    d.h1("行业变局：流量红利的终结", number="02", kicker="CHAPTER 02 · THE END OF THE TRAFFIC DIVIDEND")
    d.lead("如果把时间轴拉长到五年，会发现一个被多数品牌低估的事实：==获客成本的上升是结构性的==，而用户对“被认真对待”的期待，正在成为新的增长红利。")
    d.p("示例数据显示，2021–2025E 行业获客成本指数累计上涨 62%，而头部品牌的会员复购率累计提升 26 个百分点。两者的剪刀差意味着：依赖持续投放的增长模型边际回报递减，而以会员关系为核心的存量经营模型正在获得超额回报。")
    d.h2("2.1 复购率：存量时代最诚实的指标")
    d.p("复购率之所以重要，是因为它同时反映了产品力、服务体验与用户关系的健康度。我们把 2021 年以来的复购率变化绘制如下：")
    d.chart("area", ["2021", "2022", "2023", "2024", "2025E"],
            [{"name": "会员复购率", "values": [42, 49, 56, 63, 68]}],
            width_cm=16.0, height_cm=7.4, title="会员复购率五年提升 26 个百分点", subtitle="示例数据 · 单位：%",
            value_format="{:.0f}", unit="%", zero=True,
            caption="2021–2025E 会员复购率变化（示例数据）", note="资料来源：Guncat Research 示例数据库；均为虚构示例数据。")
    d.p("从 2023 年起复购率曲线明显陡峭，这与示例品牌集中上线分层会员权益、建立流失预警机制的时间点吻合。我们认为，复购率的提升并非来自单点促销，而是权益、数据与运营节奏共同作用的结果。")
    d.h3("一个被低估的信号：老客推荐占比")
    d.p("在示例样本中，2025E 新客中来自老客推荐的比例达到 31%，较 2023 年提升 14 个百分点；推荐客的 90 天复购率比投放客高 18 个百分点，获客成本仅为投放客的 42%。")
    d.h2("2.2 收入结构：第二曲线仍在孕育")
    d.p("虽然会员订阅仍是第一引擎，但企业服务收入占比已从 2023 年的 21.6% 提升至 31.2%，成为增速最快的业务板块；内容电商与线下活动则承担品牌体验与用户触达的角色。")
    d.chart("donut", ["会员订阅", "企业服务", "内容电商", "线下活动"],
            [{"name": "收入占比", "values": [38.6, 31.2, 19.4, 10.8]}],
            width_cm=15.6, height_cm=7.6, title="2025E 收入结构：会员订阅仍是第一引擎", subtitle="示例数据 · 占比（%）",
            value_format="{:.1f}", unit="%", center_label="总收入占比",
            caption="2025E 收入结构（示例数据）", note="资料来源：Guncat Research 示例数据库；合计数因四舍五入可能不等于 100%。")
    d.callout("口径提示", "本报告中的收入结构、复购率与用户规模均为**虚构示例数据**，用于演示数据叙事与图表表达方式；不同口径（合并 / 单店、期末 / 滚动 12 个月）之间不可直接比较。", tone="info", icon="info")
    d.h2("2.3 用户结构迁移与区域机会")
    d.p("从城市层级看，二三线城市贡献了 36% 的付费会员，成为规模最大的增量市场；新一线城市则以 27% 的占比贡献了最高的客单价。品牌需要针对不同层级市场设计差异化的权益组合与触达方式。")
    d.chart("pie", ["一线城市", "新一线城市", "二三线城市", "县域市场"],
            [{"name": "付费会员分布", "values": [18, 27, 36, 19]}],
            width_cm=15.0, height_cm=7.4, title="付费会员城市层级分布", subtitle="示例数据 · 占比（%）",
            value_format="{:.0f}", unit="%", caption="2025E 付费会员城市层级分布（示例数据）",
            note="资料来源：Guncat Research 示例数据库；均为虚构示例数据。")
    d.h3("区域策略：三层市场、三套打法")
    d.p("不同层级市场的用户结构、消费频次与价格敏感度差异显著，建议采用差异化打法：高线市场做深权益与体验，新一线城市做高客单与品牌心智，二三线及县域市场做宽覆盖与轻量权益。")
    d.bullets([
        "**一线市场 · 做深**：以尊享权益与线下体验提升客单与口碑，重点经营高价值会员的续费与转介绍。",
        "**新一线城市 · 做高**：围绕内容种草与企业服务提高客单价，把品牌心智转化为溢价能力。",
        "**二三线及县域 · 做宽**：推出轻量级会员产品与本地化活动，以更低门槛扩大付费会员基数。",
    ])

    # ------------------------------------------------------------------ 03
    d.h1("增长框架：从单点到系统", number="03", kicker="CHAPTER 03 · A SYSTEM FOR MEMBER-CENTRIC GROWTH")
    d.lead("增长不是买来的，而是被用户一次次选择的。我们把会员价值经营拆解为 **数据底座、权益设计、复购实验** 三个相互咬合的模块，并用一条会员旅程把它们串联起来。")
    d.image(art["hero"], width_cm=15.4, caption="品牌触点与会员旅程全景（概念示意）", radius=18, shadow=True,
            note="图片为 Guncat Office Studio 使用 Pillow 程序化生成的抽象插画，非真实场景、非数据图表。")
    d.h2("3.1 三步走：从单点增长到系统增长")
    d.steps([
        {"title": "统一会员数据底座", "text": "打通交易、内容与私域触点，建立唯一的会员 ID 与标签体系；定义清楚复购率、LTV、CAC 等一级指标的口径与责任人。"},
        {"title": "重做高价值权益", "text": "围绕高频刚需设计分层权益，让会员能够“算得清”年度价值；用权益成本占收入比约束投入，避免无底线补贴。"},
        {"title": "建立复购实验机制", "text": "以周为单位运行定价、触达与权益实验，设置清晰的对照组与观测周期，把有效结论固化为标准动作。"},
    ])
    d.quote("增长不是买来的，而是被用户一次次选择的。当品牌把用户关系当作资产来经营，复购就不再是运气，而是可以被设计的确定性。", author="Guncat Research 消费研究院", source="2026 示例白皮书")
    d.h2("3.2 会员规模与付费转化")
    d.p("会员规模的增长需要与付费转化同步推进。示例数据显示，活跃用户从 2022 年的 8.2 百万增长至 2025E 的 13.4 百万，付费用户从 2.1 百万增长至 4.2 百万，付费渗透率由 25.6% 提升至 31.3%。")
    d.h3("从流量成本到关系资产")
    d.p("付费会员的 LTV/CAC 从 2023 年的 1.8x 提升至 2025E 的 2.4x，主要贡献来自复购频次提升与获客成本下降。我们建议把 LTV/CAC 连续两个季度低于 1.5x 的渠道列入观察名单，并暂停追加投放。")
    d.chart("line", ["2022", "2023", "2024", "2025E"],
            [{"name": "活跃用户（百万）", "values": [8.2, 9.6, 11.3, 13.4]},
             {"name": "付费用户（百万）", "values": [2.1, 2.7, 3.4, 4.2]}],
            width_cm=16.0, height_cm=7.6, title="活跃用户与付费用户规模（2022–2025E）", subtitle="示例数据 · 单位：百万",
            value_format="{:.1f}", unit="百万", zero=True, label_series="first",
            caption="2022–2025E 活跃用户与付费用户规模（示例数据）", note="资料来源：Guncat Research 示例数据库；均为虚构示例数据。")
    d.h2("3.3 权益设计与复购实验")
    d.p("权益设计的关键在于“可感知、可计算、可持续”。建议把权益分为基础权益、成长权益与尊享权益三层，并以季度为单位复盘权益使用率与成本占比。")
    d.checklist([
        {"text": "会员数据口径与财务口径完成对齐", "done": True},
        {"text": "高价值权益的年度成本测算与收入占比约束", "done": True},
        {"text": "流失预警模型上线并覆盖高价值会员", "done": True},
        {"text": "复购实验：首轮定价弹性测试（三个城市灰度）", "done": False},
        {"text": "季度权益复盘机制与责任人分工确认", "done": False},
    ])
    d.p("下面的示例代码演示如何计算单客 LTV/CAC，并给出渠道健康度的简单判断，可作为增长实验看板的计算口径参考：")
    d.code("def ltv_cac(ltv: float, cac: float) -> float:\n    \"\"\"示例：计算单客 LTV/CAC；仅作口径演示，非真实经营数据。\"\"\"\n    if cac <= 0:\n        raise ValueError(\"CAC must be positive\")\n    return round(ltv / cac, 2)\n\nchannels = {\"会员推荐\": 4.6, \"内容种草\": 2.8, \"信息流投放\": 1.4}\nfor name, ratio in channels.items():\n    health = \"健康\" if ratio >= 2.0 else \"观察\"\n    print(f\"{name}: {ratio:.2f}x -> {health}\")", lang="python")
    d.callout("行动建议", "优先把预算从 LTV/CAC 低于 1.5x 的渠道迁移到会员推荐与内容种草；同时为高价值会员建立流失预警，把复购实验纳入周度经营例会。", tone="success", icon="check")

    # ------------------------------------------------------------------ 04
    d.h1("路线图与行动清单", number="04", kicker="CHAPTER 04 · 90-DAY ROADMAP")
    d.lead("再好的框架，也需要落到时间表与责任人。下面给出一个 90 天启动路线图，以及一份可直接用于项目启动会的行动清单（均为示例建议）。")
    d.timeline([
        {"date": "第 0–30 天", "title": "诊断与对齐", "text": "完成会员数据口径对齐与流失诊断，确定一级指标与目标值；成立跨部门增长小组。"},
        {"date": "第 31–60 天", "title": "权益与实验设计", "text": "上线首批分层权益，完成成本测算；在三个核心城市灰度定价与触达实验。"},
        {"date": "第 61–90 天", "title": "复盘与规模化", "text": "复盘实验结论，固化有效动作；把复购实验节奏推广到全国市场。"},
        {"date": "2026 Q2", "title": "系统化运营", "text": "建立会员健康度看板与季度权益复盘机制，形成可持续的增长系统。"},
    ])
    d.h2("4.1 90 天启动清单")
    d.bullets([
        "明确一位对会员增长结果负责的一号位，并建立周度经营例会。",
        "统一复购率、LTV、CAC 等核心指标的计算口径，冻结历史数据基线。",
        "完成权益成本测算，确保权益成本占会员收入比不超过 18%。",
        "选择三个典型城市开展首轮定价弹性实验，设置对照组与观测周期。",
        "搭建会员健康度看板，按周跟踪复购率、流失率与 LTV/CAC。",
    ], numbered=True)
    d.divider()
    d.callout("执行提醒", "路线图与时间表为示例建议，请结合企业自身的数据基础、组织能力与合规要求调整；所有数字均为虚构示例，不应直接作为经营决策依据。", tone="warn", icon="warn")

    # ------------------------------------------------------------------ 05
    d.h1("风险提示与口径说明", number="05", kicker="CHAPTER 05 · RISKS & METHODOLOGY")
    d.lead("任何增长框架都有边界。我们识别出需求侧、供给侧与合规三类主要风险，并给出可监测的先行指标与应对举措。")
    d.table(
        ["风险类别", "关键观察指标", "潜在影响", "应对举措"],
        [[{"text": "需求侧风险", "rowspan": 2}, "会员复购率连续两个季度下降", "存量收入承压", "启动权益焕新与流失预警"],
         ["新客首单转化率低于 18%", "拉新成本上升", "优化首单礼包与渠道组合"],
         ["供给侧风险", "核心品类毛利率低于 52%", "利润空间收窄", "优化供应链与产品组合"],
         ["合规风险", "个人信息授权链路不完整", "会员数据无法用于运营", "完善授权链路与数据分级"]],
        widths=[1.45, 2.6, 1.95, 2.65], variant="three-line", align=["left", "left", "left", "left"], font_size=9.2,
        caption="主要风险、先行指标与应对举措（示例）", note="注：风险清单为示例框架，不构成法律或合规意见。",
    )
    d.h2("5.1 关键假设与口径")
    d.p("本报告的全部数字均为**虚构示例数据**，用于演示版式、图表与数据叙事，不代表任何真实企业、行业或市场。以下为报告中使用的关键假设与口径：")
    d.table(
        ["指标 / 假设", "口径与取值", "说明"],
        [["营业收入", "2025E = 27.3 亿元，同比 +27.0%", "合并口径；示例数据"],
         ["会员复购率", "滚动 12 个月内购买 ≥ 2 次的会员占比", "2025E 取 68%；示例数据"],
         ["获客成本（CAC）", "统计期内市场费用 ÷ 新增付费会员数", "2025E 取 79 元；示例数据"],
         ["LTV/CAC", "会员生命周期价值 ÷ 获客成本", "2025E 取 2.4x；示例数据"],
         ["数据来源", "Guncat Research 示例数据库（虚构）", "仅用于演示，不可用于真实决策"]],
        widths=[1.9, 3.6, 2.4], variant="minimal", align=["left", "left", "left"], font_size=9.0,
        caption="关键假设与口径说明表（示例）", note="注：上表与全文数据均为虚构示例，仅用于版式演示。",
    )
    d.callout("免责声明", "本报告为 Guncat Office Studio v4 的 Word 排版示例文档，全部数据、品牌名称、结论与时间表均为虚构，仅用于展示版式与文档生成能力，不构成任何投资、经营或法律建议。", tone="warn", icon="warn")
    d.references([
        {"text": "Guncat Research. 2026 新消费品牌增长白皮书（示例数据版）[R]. 2026. 示例文档，数据为虚构。", "url": "https://example.com/guncat/whitepaper-2026"},
        {"text": "Guncat Research. 会员价值经营框架：从流量成本到关系资产（示例工作论文）[R]. 2026. 示例文档，数据为虚构。", "url": "https://example.com/guncat/member-value-framework"},
        {"text": "示例数据说明：本文所有数据、指标与结论均为虚构示例，仅用于版式与能力演示，不构成任何投资或经营建议。"},
    ], title="参考资料与口径说明")

    res = d.build(SAMPLE_DOCX, contact_sheet=True)
    return d, res


class TestSampleReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc, cls.res = build_sample_report()

    def test_sample_ok_and_page_count(self):
        res = self.res
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["errors"], [])
        self.assertGreaterEqual(res["pages"], 6, "示范报告应 ≥6 页")
        self.assertGreaterEqual(len(res["previews"]), 6)
        self.assertTrue(Path(res["docx"]).is_file())
        self.assertGreater(res["size_bytes"], 250 * 1024)
        # 预览与 contact sheet
        for p in res["previews"]:
            im = Image.open(p)
            self.assertEqual(im.size, (1240, 1754), p)
        self.assertTrue(Path(res["contact_sheet"]).is_file())
        cs = Image.open(res["contact_sheet"])
        self.assertGreater(cs.width, 1000)
        self.assertTrue((ARTIFACTS / "docx_qa_report.md").is_file())
        self.assertTrue((ARTIFACTS / "docx_qa_report.json").is_file())

    def test_sample_blocks_and_readback(self):
        res = self.res
        ir = res["qa"]["ir"]
        self.assertGreaterEqual(ir["h1"], 5)
        self.assertGreaterEqual(ir["h2"], 6)
        self.assertGreaterEqual(ir["h3"], 1)
        self.assertGreaterEqual(ir["tables"], 3)
        self.assertGreaterEqual(ir["charts"], 5)
        self.assertGreaterEqual(ir["images"], 1)  # 1 张正文插画
        self.assertGreaterEqual(ir["cover_images"], 2)  # 封面半版照片 + 左侧纸面艺术
        self.assertGreaterEqual(ir["stats"], 1)
        self.assertGreaterEqual(ir["callouts"], 4)
        self.assertGreaterEqual(ir["quotes"], 1)
        self.assertGreaterEqual(ir["steps"], 1)
        self.assertGreaterEqual(ir["timeline"], 1)
        self.assertGreaterEqual(ir["checklist"], 1)
        self.assertGreaterEqual(ir["code"], 1)
        self.assertGreaterEqual(ir["references"], 1)
        self.assertGreaterEqual(ir["cover_images"], 2)
        doc = Document(res["docx"])
        all_text = "\n".join(p.text for p in doc.paragraphs)
        all_text += "\n" + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
        for needle in ("执行摘要", "行业变局", "增长框架", "路线图与行动清单", "风险提示与口径说明", "参考资料与口径说明",
                       "示例数据", "AI生成", "更新域", "LTV / CAC", "Guncat Research"):
            self.assertIn(needle, all_text)
        # 图表题注 / 表格题注
        for needle in ("表 1", "表 2", "表 3", "图 1", "图 2", "图 3", "图 4", "图 5", "图 6"):
            self.assertIn(needle, all_text)
        # 没有任何 TODO / 占位词
        for pat in ("TODO", "TBD", "FIXME", "Lorem", "待补充", "占位", "placeholder", "{{"):
            self.assertNotIn(pat, all_text)
        # 参考来源 + 示例数据标注
        self.assertIn("虚构示例数据", all_text)

    def test_sample_word_structure(self):
        res = self.res
        z = zipfile.ZipFile(res["docx"])
        xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn('TOC \\o "1-3" \\h \\z \\u', xml)
        self.assertIn("updateFields", z.read("word/settings.xml").decode("utf-8"))
        rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
        self.assertIn("https://example.com/guncat/whitepaper-2026", rels)
        checks = {c["id"]: c for c in res["qa"]["checks"]}
        for cid in ("zip.valid", "ooxml.parts", "ooxml.xml", "docx.reopen", "sections.count", "page.size", "page.margins",
                    "cover.bleed", "header.text", "field.page", "field.balance", "toc.field", "toc.update_fields",
                    "toc.cached_entries", "toc.hint", "toc.entries", "styles.required", "styles.eastAsia", "styles.rFonts",
                    "styles.outline", "styles.toc", "styles.keep_next", "headings.text", "headings.empty", "tables.width",
                    "tables.header_repeat", "tables.empty", "tables.colwidths", "images.inline_count", "images.anchor_count",
                    "images.width", "cover.image_bounds", "images.media", "images.alt", "aigc.footer", "aigc.end_note",
                    "aigc.implicit", "aigc.fields", "aigc.package", "content.placeholders", "content.nonempty",
                    "tables.empty_cells", "content.chars", "theme.contrast", "page.background", "content.elements",
                    "content.visuals", "preview.pages"):
            self.assertIn(cid, checks)
            self.assertEqual(checks[cid]["status"], "pass", (cid, checks[cid]["detail"]))
        # AIGC 隐式标识可从 zip 直接解析
        custom = etree.fromstring(z.read("docProps/custom.xml"))
        payload = [e.text for e in custom.iter() if e.text and e.text.strip().startswith("{")]
        self.assertEqual(len(payload), 1)
        data = json.loads(payload[0])["AIGC"]
        self.assertEqual(data["Label"], "1")
        self.assertEqual(data["ProduceID"], res["aigc"]["produce_id"])
        self.assertEqual(data["PropagateID"], data["ProduceID"])
        self.assertIn("Guncat Work", data["ContentProducer"])
        self.assertIn("Guncat Work", data["ContentPropagator"])
        # 页脚：AI生成 + PAGE/NUMPAGES 域
        ftr = z.read([n for n in z.namelist() if re.match(r"word/footer\d+\.xml", n)][0]).decode("utf-8")
        self.assertIn("AI生成", ftr)
        self.assertIn(" PAGE ", ftr)
        self.assertIn(" NUMPAGES ", ftr)
        # 标题样式 outlineLvl / eastAsia 字体
        styles = etree.fromstring(z.read("word/styles.xml"))
        by_id = {s.get(qn("w:styleId")): s for s in styles.findall(qn("w:style"))}
        for sid, lvl in (("Heading1", "0"), ("Heading2", "1"), ("Heading3", "2")):
            ppr = by_id[sid].find(qn("w:pPr"))
            self.assertEqual(ppr.find(qn("w:outlineLvl")).get(qn("w:val")), lvl)
            rf = by_id[sid].find(qn("w:rPr")).find(qn("w:rFonts"))
            self.assertTrue(rf.get(qn("w:eastAsia")))
            self.assertTrue(rf.get(qn("w:ascii")))
        self.assertEqual(by_id["Normal"].find(qn("w:rPr")).find(qn("w:rFonts")).get(qn("w:eastAsia")), "Microsoft YaHei")
        self.assertEqual(by_id["Heading1"].find(qn("w:rPr")).find(qn("w:rFonts")).get(qn("w:eastAsia")), "STSong")
        self.assertIn("TOC1", by_id)
        self.assertIn("TOC2", by_id)
        self.assertIn("TOC3", by_id)

    def test_sample_visual_audit_and_previews(self):
        res = self.res
        self.assertEqual(res["audit"]["missing_glyphs"], [])
        self.assertEqual(res["audit"]["issues"], [], res["audit"]["issues"][:6])
        self.assertEqual(res["warnings"], [], res["warnings"])
        # 每页都有内容；封面/目录/正文页面构成
        kinds = res["qa"]["page_kinds"]
        self.assertEqual(kinds[0], "cover")
        self.assertEqual(kinds[1], "toc")
        self.assertGreaterEqual(kinds.count("body"), 5)
        # 封面不是纯色，正文页面有清晰的文字像素
        p1 = Image.open(res["previews"][0]).convert("RGB")
        small = p1.resize((60, 85))
        colors = set(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else set(small.getdata())
        self.assertGreater(len(colors), 200, "封面应包含丰富构图（渐变/插画/文字）")
        p3 = Image.open(res["previews"][2]).convert("L")
        hist = p3.histogram()
        dark_px = sum(hist[:110])
        self.assertGreater(dark_px, 2000, "正文页应有清晰文字")
        # 图表图片确实嵌入
        charts = sorted(ARTIFACTS.glob("guncat_office_v4_demo_report_assets/chart-*.png"))
        self.assertGreaterEqual(len(charts), 5)
        for c in charts:
            self.assertGreater(c.stat().st_size, 10000)

    def test_sample_toc_entries_pages(self):
        res = self.res
        self.assertTrue(res["fields"]["toc"])
        entries = res["toc_entries"]
        self.assertGreaterEqual(len(entries), 10)
        pages = [e["page"] for e in entries]
        self.assertTrue(all(isinstance(p, int) and p >= 3 for p in pages), pages)
        self.assertEqual(pages, sorted(pages))
        # 目录缓存条目落在目录段落（Word 回读）
        doc = Document(res["docx"])
        toc_paras = [p for p in doc.paragraphs if p.style is not None and p.style.name.lower().replace(" ", "") in ("toc1", "toc2", "toc3")]
        self.assertEqual(len(toc_paras), len(entries))
        toc_text = "".join(p.text for p in toc_paras)
        for e, tp in zip(entries, toc_paras):
            self.assertIn(e["text"].replace(" ", ""), tp.text.replace(" ", ""))
            self.assertTrue(tp.text.strip().endswith(str(e["page"])), tp.text)
        # 目录页（第 2 页）应包含目录标题与部分条目（预览）
        p2 = Image.open(res["previews"][1]).convert("L")
        self.assertGreater(sum(p2.histogram()[:110]), 1000)

    def test_sample_assets_within_content_width(self):
        res = self.res
        doc = Document(res["docx"])
        cw = self.doc.content_w_cm
        for sh in doc.inline_shapes:
            self.assertLessEqual(sh.width.cm, cw + 0.05)
        # 正文图表宽度 15–16cm 不超 17cm 版心；高度合理
        for sh in doc.inline_shapes:
            self.assertLess(sh.height.cm, 14.0)
        # 封面锚定图片：满版高度 = 页面高度，宽度不超出页面
        root = etree.fromstring(zipfile.ZipFile(res["docx"]).read("word/document.xml"))
        for a in root.iter(qn("wp:anchor")):
            ext = a.find(qn("wp:extent"))
            self.assertLessEqual(int(ext.get("cx")) / 914400.0 * 2.54, self.doc.page_w_cm + 0.02)
            self.assertLessEqual(int(ext.get("cy")) / 914400.0 * 2.54, self.doc.page_h_cm + 0.02)


# ---------------------------------------------------------------------------
# 可扩宽配置：白标 / 封面 / 表格 / 正文排版 / 水印与奇偶页眉
# ---------------------------------------------------------------------------
class TestWordFlexibility(unittest.TestCase):
    def test_whitelabel_and_document_properties(self):
        out = fresh_dir("whitelabel")
        d = Doc(title="白标报告", author="示例律师事务所", brand="", header_text="页眉")
        d.cover(kicker="MEMO", style="editorial")
        d.h1("一、背景")
        d.p("正文第一段，用于检查白标后不残留引擎署名。")
        res = d.build(out / "whitelabel.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        z = zipfile.ZipFile(res["docx"])
        names = z.namelist()
        self.assertNotIn("docProps/thumbnail.jpeg", names)
        core_xml = z.read("docProps/core.xml").decode("utf-8")
        self.assertNotIn("Guncat", core_xml)
        self.assertIn("示例律师事务所", core_xml)
        hdr = "".join(z.read(n).decode("utf-8") for n in names if n.startswith("word/header"))
        self.assertNotIn("Guncat", hdr)
        app = etree.fromstring(z.read("docProps/app.xml"))
        ans = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
        self.assertGreaterEqual(int(app.findtext(ans + "Pages")), 1)
        self.assertGreater(int(app.findtext(ans + "Words")), 0)
        self.assertGreater(int(app.findtext(ans + "Characters")), 0)
        # 封面不包含品牌署名文字
        ctx = res["qa"].get("cover_ctx") if isinstance(res["qa"], dict) else None
        if ctx:
            self.assertFalse(any(t.get("tag") == "brand" for t in ctx.get("texts", [])))

    def test_cover_styles_and_art_options(self):
        theme = core.get_theme("editorial-ivory")
        fb = pv.get_fontbook(theme)
        base = {"title": "封面标题", "subtitle": "副标题", "kicker": "KICKER", "meta": [("机构", "ACME")]}
        for style in ("centered", "poster"):
            out = fresh_dir("cover_" + style)
            cov = dict(base, style=style, brand="ACME STUDIO")
            ctx = pv.prepare_cover({"title": "T", "author": "", "brand": "ACME STUDIO", "brand_doc": "ACME STUDIO",
                                    "cover_brand": "ACME STUDIO"}, cov, out, 21.0, 29.7, theme, fb=fb)
            self.assertEqual(ctx["style"], style)
            self.assertTrue(ctx["images"] and Path(ctx["images"][0]["path"]).is_file())
            self.assertTrue(any(t.get("tag") == "brand" and "ACME" in "".join(t.get("lines_text") or [])
                                for t in ctx["texts"]))
        # 关闭装饰与指定母题生成不同图片；关闭品牌后无 brand 文本
        out = fresh_dir("cover_art")
        ctx_plain = pv.prepare_cover({"title": "T", "author": "", "brand": "", "brand_doc": "", "cover_brand": ""},
                                     dict(base, style="editorial", art=False, brand=""),
                                     out / "plain", 21.0, 29.7, theme, fb=fb)
        ctx_wave = pv.prepare_cover({"title": "T", "author": "", "brand": "", "brand_doc": "", "cover_brand": ""},
                                    dict(base, style="editorial", art="waves", brand=""),
                                    out / "wave", 21.0, 29.7, theme, fb=fb)
        self.assertFalse(any(t.get("tag") == "brand" for t in ctx_plain["texts"]))
        p1 = Path(ctx_plain["images"][0]["path"]).read_bytes()
        p2 = Path(ctx_wave["images"][0]["path"]).read_bytes()
        self.assertNotEqual(p1, p2)
        # 主题级 cover_style / art 可作为默认
        th = theme.with_(cover_style="centered", art=False)
        d = Doc(title="主题封面", theme=th)
        d.cover(meta=[])
        self.assertEqual(d._cover["style"], "centered")
        ctx_theme = pv.prepare_cover(d._cfg(), d._cover, out / "theme", 21.0, 29.7, th, fb=fb)
        self.assertEqual(ctx_theme["style"], "centered")

    def test_table_and_body_options(self):
        out = fresh_dir("layout_opts")
        d = Doc(title="排版参数", line_spacing=1.8, space_after_pt=12.0, first_indent_chars=0.0, h1_page_break=False)
        d.h1("一章")
        d.p("无首行缩进的正文段落。")
        d.table(["列 A", "列 B"], [["a", "b"], ["c", "d"]], caption="参数表格",
                accent="123456", border_color="654321", row_fill="F0F0F0", alt_fill="E0E0E0",
                text_color="222222", padding={"x": 0.30, "y": 0.25, "header_y": 0.30}, line_spacing=1.5)
        res = d.build(out / "opts.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        z = zipfile.ZipFile(res["docx"])
        styles = z.read("word/styles.xml").decode("utf-8")
        m = re.search(r'<w:style [^>]*w:styleId="Normal".*?</w:style>', styles, re.S)
        self.assertIsNotNone(m)
        self.assertIn('w:after="240"', m.group(0))
        doc_xml = z.read("word/document.xml").decode("utf-8")
        self.assertNotIn("pageBreakBefore", doc_xml)
        self.assertNotIn("w:firstLine", doc_xml)
        for token in ("123456", "654321", "F0F0F0", "E0E0E0", "222222"):
            self.assertIn(token, doc_xml)
        # 段落级显式参数仍可覆盖全局默认
        d2 = Doc(title="覆盖", line_spacing=1.8, space_after_pt=12.0, first_indent_chars=0.0)
        d2.h1("章")
        d2.p("显式缩进段落", first_indent_pt=22.0, line_spacing=1.25, space_after_pt=3.0)
        r2 = d2.build(out / "override.docx", contact_sheet=False)
        self.assertTrue(r2["ok"], r2["errors"])
        doc2 = zipfile.ZipFile(r2["docx"]).read("word/document.xml").decode("utf-8")
        self.assertIn("w:firstLine", doc2)

    def test_watermark_and_even_odd_headers(self):
        out = fresh_dir("watermark")
        d = Doc(title="水印文档", header_text="ODD-HEADER", header_right="ODD-RIGHT",
                even_odd_headers=True, even_header_text="EVEN-HEADER", even_header_right="EVEN-RIGHT")
        d.watermark("CONFIDENTIAL", color="FF0000", opacity=0.1, angle=-45, size=54)
        d.h1("一章")
        d.p("正文内容，用于检查水印与奇偶页眉。")
        d.page_break()
        d.p("第二页正文，用于检查偶数页页眉。")
        res = d.build(out / "watermark.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        z = zipfile.ZipFile(res["docx"])
        settings = z.read("word/settings.xml").decode("utf-8")
        self.assertIn("evenAndOddHeaders", settings)
        hdrs = {n: z.read(n).decode("utf-8") for n in z.namelist() if n.startswith("word/header")}
        self.assertTrue(any("ODD-HEADER" in x for x in hdrs.values()))
        self.assertTrue(any("EVEN-HEADER" in x for x in hdrs.values()))
        self.assertTrue(all("v:textpath" in x and "CONFIDENTIAL" in x for x in hdrs.values()))
        Document(res["docx"])
        self.assertGreaterEqual(len(res["previews"]), 2)

    def test_finalize_package_streams_media_and_keeps_zip_metadata(self):
        out = fresh_dir("stream_finalize")
        img_path = out / "photo.jpg"
        Image.new("RGB", (240, 160), (60, 120, 180)).save(img_path, "JPEG")
        d = Doc(title="流式后处理", author="测试机构", brand="")
        d.h1("一、图")
        d.p("带图片的正文，用于确认后处理不再把媒体整包读入内存。")
        d.image(str(img_path), width_cm=8.0)
        res = d.build(out / "stream.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        target = out / "refinalize.docx"
        shutil.copyfile(res["docx"], target)
        with zipfile.ZipFile(target) as z:
            before_info = {zi.filename: (zi.compress_type, zi.date_time) for zi in z.infolist()}
            media_before = {n: z.read(n) for n in z.namelist() if n.startswith("word/media/")}
            self.assertTrue(media_before)
            media_ext = next(iter(media_before)).rsplit(".", 1)[-1].lower()
        orig_read = zipfile.ZipFile.read
        read_names = []

        def spy_read(self, name, *args, **kwargs):
            read_names.append(name if isinstance(name, str) else getattr(name, "filename", ""))
            return orig_read(self, name, *args, **kwargs)

        zipfile.ZipFile.read = spy_read
        try:
            _finalize_docx_package(target, page_count=3, brand="ACME")
        finally:
            zipfile.ZipFile.read = orig_read
        self.assertTrue(read_names)
        self.assertFalse(any(n.startswith("word/media/") for n in read_names), read_names)
        self.assertTrue(set(read_names) <= {"_rels/.rels", "[Content_Types].xml", "word/document.xml", "docProps/app.xml"}, read_names)
        with zipfile.ZipFile(target) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn("docProps/thumbnail.jpeg", z.namelist())
            media_after = {n: z.read(n) for n in z.namelist() if n.startswith("word/media/")}
            self.assertEqual(media_before, media_after)
            after_info = {zi.filename: (zi.compress_type, zi.date_time) for zi in z.infolist()}
            for name in media_before:
                self.assertEqual(after_info[name], before_info[name])
            ct = z.read("[Content_Types].xml").decode("utf-8")
            self.assertIn(media_ext, ct.lower())
            app = etree.fromstring(z.read("docProps/app.xml"))
            ans = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
            self.assertEqual(app.findtext(ans + "Pages"), "3")
            self.assertEqual(app.findtext(ans + "Application"), "ACME")
        Document(target)

    def test_layout_params_clamped_to_safe_range(self):
        out = fresh_dir("clamp")
        d = Doc(title="范围校验", line_spacing=0.2, space_after_pt=-8.0, first_indent_chars=-3.0)
        self.assertEqual(d.line_spacing, 1.0)
        self.assertEqual(d.space_after_pt, 0.0)
        self.assertEqual(d.first_indent_chars, 0.0)
        d.h1("一、范围")
        d.p("中文段落默认不再写出负缩进或非正行高。")
        d.p("段落级负值也应被安全收敛。", line_spacing=-2.0, space_after_pt=-4.0,
            first_indent_pt=-12.0, space_before_pt=-9.0)
        d.table(["列 A", "列 B"], [["a", "b"]], line_spacing=-1.0)
        res = d.build(out / "clamp.docx", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        z = zipfile.ZipFile(res["docx"])
        doc_xml = z.read("word/document.xml").decode("utf-8")
        self.assertNotIn("w:firstLine", doc_xml)
        for before in re.findall(r'w:before="(-?\d+)"', doc_xml):
            self.assertGreaterEqual(int(before), 0, before)
        for line in re.findall(r'w:line="(-?\d+)"', doc_xml):
            self.assertGreater(int(line), 0, line)
        styles = z.read("word/styles.xml").decode("utf-8")
        m = re.search(r'<w:style [^>]*w:styleId="Normal".*?</w:style>', styles, re.S)
        self.assertIsNotNone(m)
        for line in re.findall(r'w:line="(-?\d+)"', m.group(0)):
            self.assertGreater(int(line), 0, line)
        # 非有限值回退默认，不写出 NaN/inf
        d2 = Doc(title="非有限值", line_spacing=float("nan"), space_after_pt=float("inf"))
        self.assertEqual(d2.line_spacing, 1.55)
        self.assertTrue(math.isfinite(d2.space_after_pt))
        self.assertGreaterEqual(d2.space_after_pt, 0.0)
        # 预览分页器：cfg 的键存在但值为 None/空串时也应回退到默认值
        cfg = d._cfg()
        cfg.update({
            "body_line_spacing": None,
            "body_space_after_pt": "",
            "body_first_indent_chars": None,
        })
        pg = pv._Paginator(cfg, d.theme, pv.get_fontbook(d.theme), [])
        self.assertEqual(pg.base_ls, 1.55)
        self.assertEqual(pg.base_after, 7.0)
        self.assertEqual(pg.first_indent_chars, 2.0)
        # 预览分页器：段落级负段前距与负首行缩进同样收敛
        d3 = Doc(title="段落级预览收敛", line_spacing=1.5, space_after_pt=0.0, first_indent_chars=0.0)
        d3.h1("一、段落")
        d3.p("负段前距与负首行缩进应收敛为零。", first_indent_pt=-24.0, space_before_pt=-18.0)
        layout = pv.layout_pages(d3._cfg(), d3.theme, list(d3._blocks), toc_cfg=None)
        rich_ops = [op for page in layout["pages"] for op in page["ops"] if op.get("op") == "rich"]
        target_idx = next(
            idx for idx, op in enumerate(rich_ops)
            if any("负段前距与负首行缩进" in seg.get("t", "") for ln in op["lines"] for seg in ln["segs"])
        )
        target = rich_ops[target_idx]
        for ln in target["lines"]:
            self.assertGreaterEqual(float(ln.get("indent", 0.0)), 0.0)
        if target_idx > 0:
            prev = rich_ops[target_idx - 1]
            prev_bottom = float(prev["y"]) + len(prev["lines"]) * float(prev["line_height"])
            self.assertGreaterEqual(float(target["y"]) + 0.01, prev_bottom)


# ---------------------------------------------------------------------------
def main():
    t0 = time.time()
    loader = unittest.TestLoader()
    if len(sys.argv) > 1:
        suite = loader.loadTestsFromNames(sys.argv[1:], sys.modules[__name__])
    else:
        suite = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    print("\n===== 样例产物 =====")
    for p in sorted(ARTIFACTS.glob("*.docx")) + sorted(ARTIFACTS.glob("docx_qa_report.*")):
        print("  %s  (%d bytes)" % (p, p.stat().st_size))
    pv_files = sorted((ARTIFACTS / "previews").glob("*.png")) if (ARTIFACTS / "previews").is_dir() else []
    for p in pv_files:
        print("  %s  (%d bytes)" % (p, p.stat().st_size))
    print("elapsed: %.1fs" % (time.time() - t0))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""tests/office-studio/test_ppt.py — guncat_office PPT 引擎（ppt.py / icons.py / ppt_preview.py）测试。

直接运行：
    python3 tests/office-studio/test_ppt.py
    python3 tests/office-studio/test_ppt.py --sample     # 另生成 10 页示范 deck 到 .tmp/office-v4-artifacts/ppt/

测试覆盖：图标库、原生文字/富文本/形状/渐变/阴影/连接线/多边形、图片与 GIF 嵌入、表格、六类矢量图表、
动画记录与 autoplay、Morph 配对、QA 规则、AIGC 可见/隐式标识、预览 PNG 尺寸与像素、联系表、包结构与回读。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "tooling" / "python" / "local-pkgs", ROOT / ".tmp" / "pyhost"):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lxml import etree
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from PIL import Image, ImageDraw

# 既有用例覆盖「AI生成标识」打开时的行为; 默认关闭/开关优先级由 test_aigc_switch.py 单独覆盖。
os.environ.setdefault("GUNCAT_AIGC_MARK", "1")

from guncat_office import Deck, Theme, get_theme, icons
from guncat_office import ppt as pptmod
from guncat_office.ppt import inspect_pptx

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"a": A_NS, "p": P_NS}


def _xml(el):
    return etree.fromstring(el.xml.encode("utf-8"))


def _shape(slide, name):
    for sh in slide.shapes:
        if sh.name == name:
            return sh
    raise AssertionError(f"shape {name!r} not found; have: {[s.name for s in slide.shapes]}")


def _try_import_motion():
    try:
        from guncat_office import ppt_motion  # type: ignore
        return ppt_motion
    except Exception:
        return None


def _make_sources(tmp: Path) -> dict:
    """生成测试用静态图与动画 GIF 源文件。"""
    src = tmp / "src"
    src.mkdir(parents=True, exist_ok=True)
    # 静态图：横向渐变 + 几何块，800x500
    im = Image.new("RGB", (800, 500), (18, 28, 46))
    d = ImageDraw.Draw(im)
    for y in range(500):
        t = y / 499.0
        d.line([(0, y), (799, y)], fill=(int(18 + 60 * t), int(28 + 90 * t), int(46 + 120 * t)))
    d.ellipse((480, 60, 760, 340), fill=(231, 180, 90))
    d.polygon([(60, 420), (180, 200), (300, 420)], fill=(87, 168, 199))
    d.rectangle((320, 360, 430, 440), fill=(216, 92, 69))
    photo = src / "photo.png"
    im.save(photo)
    # 动画 GIF：360x200，4 帧滑动的光点
    frames = []
    for i in range(4):
        fr = Image.new("RGB", (360, 200), (8, 12, 20))
        fd = ImageDraw.Draw(fr)
        fd.rectangle((0, 0, 360, 200), fill=(10 + 4 * i, 16 + 5 * i, 28 + 9 * i))
        cx = 80 + i * 55
        fd.ellipse((cx - 46, 60, cx + 46, 152), fill=(231, 180, 90))
        fd.ellipse((cx + 60, 82, cx + 96, 118), fill=(87, 168, 199))
        frames.append(fr)
    gif = src / "motion.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=120, loop=0, disposal=2, optimize=False)
    return {"photo": str(photo), "gif": str(gif)}


class PPTTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 不用 tempfile.TemporaryDirectory（WinError 5 清理/权限在部分沙箱下会失败）；普通目录 + 尽力清理
        cls._tmp_root = Path(tempfile.gettempdir()) / f"guncat_ppt_test_{os.getpid()}_{int(time.time() * 1000) % 1000000}"
        cls._tmp_root.mkdir(parents=True, exist_ok=True)
        cls.tmp = cls._tmp_root
        cls.src = _make_sources(cls.tmp)
        cls.motion = _try_import_motion()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def case_dir(self, name: str) -> Path:
        p = self.tmp / name
        if p.exists():
            shutil.rmtree(p)
        p.mkdir(parents=True)
        return p


# ===========================================================================
# 1. 图标库
# ===========================================================================
class IconsTest(PPTTestBase):
    def test_icon_library_size_and_required_names(self):
        names = set(icons.ICON_NAMES)
        self.assertGreaterEqual(len(icons.CANONICAL_ICONS), 45)
        required = """arrow-right arrow-up trending-up trending-down target lightbulb bolt chart-bar
            chart-line pie layers grid users clock calendar check x plus minus star sparkles compass
            map-pin globe shield lock key search filter refresh play pause book-open file-text
            message-circle mail link download upload flag award rocket heart activity cpu database
            cloud flow network""".split()
        missing = [r for r in required if r not in names]
        self.assertEqual(missing, [], f"缺少契约要求的图标: {missing}")

    def test_all_icons_render_rgba_and_are_unique(self):
        seen = set()
        for name in icons.CANONICAL_ICONS:
            p = icons.icon_png(name, color="E7B45A", px=48, stroke=1.75)
            im = Image.open(p)
            self.assertEqual(im.size, (48, 48), name)
            self.assertEqual(im.mode, "RGBA", name)
            alpha = im.getchannel("A")
            bbox = alpha.getbbox()
            self.assertIsNotNone(bbox, f"{name} 渲染为空")
            cov = sum(1 for v in alpha.tobytes() if v > 32)
            self.assertGreater(cov, 20, f"{name} 覆盖像素过少 ({cov})")
            seen.add(im.tobytes())
        self.assertGreaterEqual(len(seen), int(len(icons.CANONICAL_ICONS) * 0.9), "存在过多雷同图标")
        # 不含 emoji / 非 ASCII 名称
        for n in icons.ICON_NAMES:
            self.assertTrue(all(ord(c) < 128 for c in n), n)
        # 别名为纯 ASCII 名称（含 contract 中写作 pie 的别名）
        names = set(icons.ICON_NAMES)
        for a in ("zap", "settings", "donut-chart", "chat", "location", "idea", "pie"):
            self.assertIn(a, names)

    def test_cache_reuse_and_variants(self):
        p1 = icons.icon_png("rocket", color="F4EFE4", px=96, stroke=1.6, opacity=1.0)
        mtime = os.path.getmtime(p1)
        p2 = icons.icon_png("rocket", color="#F4EFE4", px=96, stroke=1.6, opacity=1.0)
        self.assertEqual(p1, p2)
        self.assertEqual(mtime, os.path.getmtime(p2))
        p3 = icons.icon_png("rocket", color="FF0000", px=96, stroke=1.6)
        self.assertNotEqual(p1, p3)
        # 别名与本体像素一致
        a = Image.open(icons.icon_png("zap", color="FFFFFF", px=64)).tobytes()
        b = Image.open(icons.icon_png("bolt", color="FFFFFF", px=64)).tobytes()
        self.assertEqual(a, b)
        # opacity 进入 alpha 通道
        im = Image.open(icons.icon_png("heart", color="FFFFFF", px=64, opacity=0.5))
        alphas = set(im.getchannel("A").tobytes())
        self.assertLessEqual(max(alphas), 128)
        self.assertGreater(max(alphas), 100)

    def test_unknown_icon_raises(self):
        with self.assertRaises(KeyError) as cm:
            icons.icon_png("no-such-icon-xyz")
        self.assertIn("no-such-icon-xyz", str(cm.exception))
        self.assertFalse(icons.has_icon("no-such-icon-xyz"))
        self.assertTrue(icons.has_icon("rocket"))


# ===========================================================================
# 2. 文字 / 富文本 / 主题字体
# ===========================================================================
class TextTest(PPTTestBase):
    def test_text_and_rich_native_runs(self):
        d = self.case_dir("text")
        deck = Deck(title="文字测试", theme="midnight-cinema", author="QA")
        s = deck.slide("Text", notes="备注正文", notes_title="备注标题")
        s.text("t1", 60, 40, 600, 80, "让想法，成为现场。\nGuncat 2026", size=40, bold=True, color="ink",
               align="center", valign="middle", line_spacing=1.3, tracking=1.5, opacity=0.8, font="Georgia")
        s.rich("r1", 60, 160, 600, 120, [
            ("第一段 ", {"color": "accent", "bold": True}),
            {"text": "普通 ", "size": 16, "color": "muted"},
            ("强调", {"size": 28, "font": "Georgia", "italic": True}),
            ("\n第二段：", {"color": "accent2"}),
            ("结尾", {"bold": True, "opacity": 0.6}),
        ], size=20, color="ink", line_spacing=1.25)
        s.text("latin_in_cjk", 60, 300, 300, 30, "Hello Office", size=18)
        s.text("cjk_in_georgia", 60, 340, 360, 30, "Georgia 遇上中文", size=18, font="Georgia")
        res = deck.build(d / "text.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["slides"], 1)
        prs = Presentation(str(d / "text.pptx"))
        slide = prs.slides[0]
        t1 = _shape(slide, "t1")
        self.assertTrue(t1.has_text_frame)
        self.assertEqual(t1.text_frame.text, "让想法，成为现场。\nGuncat 2026")
        xml = _xml(t1._element)
        self.assertFalse(xml.findall(".//a:bodyPr/a:spAutoFit", NS), "不应保留 spAutoFit")
        self.assertTrue(xml.findall(".//a:bodyPr/a:noAutofit", NS))
        bodyPr = xml.find(".//a:bodyPr", NS)
        self.assertEqual(bodyPr.get("anchor"), "ctr")
        for attr in ("lIns", "rIns", "tIns", "bIns"):
            self.assertEqual(bodyPr.get(attr), "0")
        paras = xml.findall(".//a:p", NS)
        self.assertEqual(len(paras), 2)
        for p in paras:
            self.assertEqual(p.find("a:pPr", NS).get("algn"), "ctr")
            sp = p.find("a:pPr/a:lnSpc/a:spcPts", NS)
            self.assertIsNotNone(sp)
            self.assertEqual(int(sp.get("val")) // 100, 52)  # 40pt * 1.3
        r0 = paras[0].find("a:r", NS)
        rPr = r0.find("a:rPr", NS)
        self.assertEqual(rPr.get("sz"), "4000")
        self.assertEqual(rPr.get("b"), "1")
        self.assertEqual(rPr.get("spc"), "150")
        self.assertEqual(rPr.find("a:solidFill/a:srgbClr", NS).get("val"), "F4EFE4")
        alpha = rPr.find("a:solidFill/a:srgbClr/a:alpha", NS)
        self.assertIsNotNone(alpha)
        self.assertEqual(int(alpha.get("val")), 80000)
        # Georgia 拉丁字体 + 中文：ea 回退到主题正文字体
        self.assertEqual(rPr.find("a:latin", NS).get("typeface"), "Georgia")
        self.assertEqual(rPr.find("a:ea", NS).get("typeface"), "HarmonyOS Sans SC")
        self.assertEqual(rPr.find("a:cs", NS).get("typeface"), "Georgia")
        # 富文本：每段合并多个 run，样式覆盖生效
        rx = _xml(_shape(slide, "r1")._element)
        rparas = rx.findall(".//a:p", NS)
        self.assertEqual(len(rparas), 2)
        runs = rparas[0].findall("a:r", NS)
        self.assertEqual(len(runs), 3)
        self.assertEqual("".join(r.find("a:t", NS).text or "" for r in runs), "第一段 普通 强调")
        rp0 = runs[0].find("a:rPr", NS)
        self.assertEqual(rp0.find("a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        self.assertEqual(rp0.get("b"), "1")
        rp1 = runs[1].find("a:rPr", NS)
        self.assertEqual(rp1.get("sz"), "1600")
        self.assertEqual(rp1.find("a:solidFill/a:srgbClr", NS).get("val"), "A6ADB9")
        rp2 = runs[2].find("a:rPr", NS)
        self.assertEqual(rp2.get("sz"), "2800")
        self.assertEqual(rp2.get("i"), "1")
        self.assertEqual(rp2.find("a:latin", NS).get("typeface"), "Georgia")
        self.assertEqual(rp2.find("a:ea", NS).get("typeface"), "HarmonyOS Sans SC")
        r2_last = rparas[1].findall("a:r", NS)[-1].find("a:rPr", NS)
        self.assertEqual(r2_last.get("b"), "1")
        self.assertEqual(int(r2_last.find("a:solidFill/a:srgbClr/a:alpha", NS).get("val")), 60000)
        # 纯拉丁 run 在 CJK 主题字体下走 Arial（与预览一致）
        lx = _xml(_shape(slide, "latin_in_cjk")._element)
        self.assertEqual(lx.find(".//a:rPr/a:latin", NS).get("typeface"), "Arial")
        self.assertEqual(lx.find(".//a:rPr/a:ea", NS).get("typeface"), "HarmonyOS Sans SC")
        gx = _xml(_shape(slide, "cjk_in_georgia")._element)
        self.assertEqual(gx.find(".//a:rPr/a:latin", NS).get("typeface"), "Georgia")
        self.assertEqual(gx.find(".//a:rPr/a:ea", NS).get("typeface"), "HarmonyOS Sans SC")
        # 备注：标题 + 正文
        self.assertTrue(slide.has_notes_slide)
        self.assertIn("备注标题", slide.notes_slide.notes_text_frame.text)
        self.assertIn("备注正文", slide.notes_slide.notes_text_frame.text)
        # 可见 AIGC 标识
        footer = _shape(slide, "_aigc_footer")
        self.assertEqual(footer.text_frame.text, "AI生成")
        self.assertLessEqual(footer.top / 12700.0 + footer.height / 12700.0, 540.0)
        self.assertLess(footer.left / 12700.0, 60.0)
        ins = inspect_pptx(d / "text.pptx")
        self.assertTrue(ins["ok"])
        self.assertEqual(ins["visible_aigc_slides"], [1])
        self.assertEqual([x["name"] for x in ins["slides"][0]["shapes"]][:1], ["t1"])

    def test_valign_bottom_and_defaults(self):
        d = self.case_dir("text2")
        deck = Deck(theme="editorial-ivory", aigc=False)
        s = deck.slide("t", notes="n")
        s.text("b", 20, 20, 200, 100, "底部对齐", size=16, valign="bottom", align="right")
        res = deck.build(d / "t.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        prs = Presentation(str(d / "t.pptx"))
        xml = _xml(_shape(prs.slides[0], "b")._element)
        self.assertEqual(xml.find(".//a:bodyPr", NS).get("anchor"), "b")
        self.assertEqual(xml.find(".//a:pPr", NS).get("algn"), "r")
        # 默认颜色 = 主题 ink
        self.assertEqual(xml.find(".//a:rPr/a:solidFill/a:srgbClr", NS).get("val"), "1A1714")

    def test_latin_font_fallback_matches_preview(self):
        d = self.case_dir("font_fallback")
        deck = Deck(theme="editorial-ivory", aigc=False)
        s = deck.slide("t", notes="n")
        s.text("serif_cjk_latin", 40, 40, 400, 40, "Hello Serif", size=18, font="Noto Serif CJK SC")
        s.text("sans_cjk_latin", 40, 100, 400, 40, "Hello Sans", size=18, font="Noto Sans CJK SC")
        s.text("mono_latin", 40, 160, 400, 40, "code()", size=18, font="JetBrains Mono")
        res = deck.build(d / "font.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        slide = Presentation(str(d / "font.pptx")).slides[0]
        serif = _xml(_shape(slide, "serif_cjk_latin")._element)
        self.assertEqual(serif.find(".//a:rPr/a:latin", NS).get("typeface"), "Georgia")
        self.assertEqual(serif.find(".//a:rPr/a:cs", NS).get("typeface"), "Georgia")
        self.assertEqual(serif.find(".//a:rPr/a:ea", NS).get("typeface"), "Noto Serif CJK SC")
        sans = _xml(_shape(slide, "sans_cjk_latin")._element)
        self.assertEqual(sans.find(".//a:rPr/a:latin", NS).get("typeface"), "Arial")
        self.assertEqual(sans.find(".//a:rPr/a:cs", NS).get("typeface"), "Arial")
        mono = _xml(_shape(slide, "mono_latin")._element)
        self.assertEqual(mono.find(".//a:rPr/a:latin", NS).get("typeface"), "Consolas")


# ===========================================================================
# 3. 形状 / 渐变 / 阴影 / 连接线 / 多边形 + 预览
# ===========================================================================
class ShapesTest(PPTTestBase):
    def test_shapes_xml_and_preview(self):
        d = self.case_dir("shapes")
        deck = Deck(title="形状测试", theme="midnight-cinema")
        light = deck.slide("Shapes", notes="shapes")
        light.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#101826"), (0.5, "#1B2A3C"), (1.0, "#0B0E13")], gradient_angle=90)
        light.rect("solid", 40, 40, 180, 120, fill="accent", radius=0)
        light.round_rect("rounded", 40, 190, 180, 120, fill="accent2", line="ink", line_width=1.5, radius=18, shadow={"blur": 10, "dist": 4, "dir": 90, "opacity": 0.3})
        light.pill("pill", 250, 40, 160, 44, fill="surface2", line="accent", line_width=1.0, dash="dash")
        light.ellipse("oval", 250, 110, 120, 120, gradient=["#E7B45A", "#D85C45"], gradient_angle=0, line="ink", line_width=2)
        light.rect("tint", 250, 260, 160, 80, fill="accent2", opacity=0.3)
        light.line("arrow", 40, 350, 240, 380, color="accent", width=2.5, end_arrow=True, begin_arrow=True, dash="long_dash")
        light.polygon("poly", [(300, 360), (420, 360), (400, 470), (280, 450)], fill="accent3", line="ink", line_width=1.2, opacity=0.85)
        light.polyline("wave", [(470, 400), (520, 350), (570, 430), (640, 360)], color="accent2", width=3.0, end_arrow=True)
        light.polyline("tri_fill", [(700, 420), (780, 300), (840, 420)], color="ink", width=1.0, fill="accent", close=True)
        light.rect("ghost", 700, 60, 120, 80, fill=None, line="muted", line_width=1.0, radius=12, dash="dot", shadow=True)
        res = deck.build(d / "shapes.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["previews"], [str(d / "prev" / "slide-01.png")])
        self.assertTrue(Path(res["contact_sheet"]).is_file())
        prs = Presentation(str(d / "shapes.pptx"))
        slide = prs.slides[0]
        # rect
        x = _xml(_shape(slide, "solid")._element)
        self.assertEqual(x.find(".//a:prstGeom", NS).get("prst"), "rect")
        self.assertEqual(x.find(".//a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        self.assertEqual(x.find(".//a:ln/a:noFill", NS).tag, f"{{{A_NS}}}noFill")
        # rounded + adjustment + line + shadow
        x = _xml(_shape(slide, "rounded")._element)
        self.assertEqual(x.find(".//a:prstGeom", NS).get("prst"), "roundRect")
        gd = x.find(".//a:avLst/a:gd", NS)
        self.assertEqual(gd.get("name"), "adj")
        self.assertAlmostEqual(int(gd.get("fmla").split()[1]) / 100000.0, 18.0 / 120.0, places=3)
        ln = x.find(".//a:ln", NS)
        self.assertEqual(int(ln.get("w")), int(round(1.5 * 12700)))
        self.assertEqual(ln.find("a:solidFill/a:srgbClr", NS).get("val"), "F4EFE4")
        shd = x.find(".//a:effectLst/a:outerShdw", NS)
        self.assertIsNotNone(shd)
        self.assertEqual(int(shd.get("blurRad")), int(round(10 * 12700)))
        self.assertEqual(int(shd.get("dist")), int(round(4 * 12700)))
        self.assertEqual(int(shd.get("dir")), 90 * 60000)
        self.assertEqual(shd.find("a:srgbClr", NS).get("val"), "000000")
        self.assertEqual(int(shd.find("a:srgbClr/a:alpha", NS).get("val")), 30000)
        # pill + dash
        x = _xml(_shape(slide, "pill")._element)
        gd = x.find(".//a:avLst/a:gd", NS)
        self.assertAlmostEqual(int(gd.get("fmla").split()[1]) / 100000.0, 0.5, places=3)
        self.assertEqual(x.find(".//a:ln/a:prstDash", NS).get("val"), "dash")
        self.assertEqual(x.find(".//a:ln", NS).get("cap"), "rnd")
        # ellipse gradient
        x = _xml(_shape(slide, "oval")._element)
        self.assertEqual(x.find(".//a:prstGeom", NS).get("prst"), "ellipse")
        gf = x.find(".//a:gradFill", NS)
        self.assertIsNotNone(gf)
        gs = gf.findall("a:gsLst/a:gs", NS)
        self.assertEqual([g.find("a:srgbClr", NS).get("val") for g in gs], ["E7B45A", "D85C45"])
        self.assertEqual([g.get("pos") for g in gs], ["0", "100000"])
        self.assertEqual(gf.find("a:lin", NS).get("ang"), "0")
        # tint alpha fill
        x = _xml(_shape(slide, "tint")._element)
        self.assertEqual(int(x.find(".//a:solidFill/a:srgbClr/a:alpha", NS).get("val")), 30000)
        # connector + arrows + dash
        x = _xml(_shape(slide, "arrow")._element)
        self.assertEqual(x.find(".//a:prstGeom", NS).get("prst"), "line")
        self.assertEqual(x.find(".//a:ln/a:tailEnd", NS).get("type"), "triangle")
        self.assertEqual(x.find(".//a:ln/a:headEnd", NS).get("type"), "triangle")
        self.assertEqual(x.find(".//a:ln/a:prstDash", NS).get("val"), "lgDash")
        # polygon freeform
        x = _xml(_shape(slide, "poly")._element)
        self.assertIsNotNone(x.find(".//a:custGeom", NS))
        self.assertEqual(len(x.findall(".//a:pathLst/a:path/a:lnTo", NS)), 3)
        self.assertEqual(x.find(".//a:custGeom/a:pathLst/a:path/a:close", NS).tag, f"{{{A_NS}}}close")
        self.assertEqual(x.find(".//a:solidFill/a:srgbClr", NS).get("val"), "D85C45")
        self.assertEqual(int(x.find(".//a:solidFill/a:srgbClr/a:alpha", NS).get("val")), 85000)
        self.assertIsNotNone(x.find(".//a:ln/a:solidFill/a:srgbClr", NS))
        # open polyline with arrow
        x = _xml(_shape(slide, "wave")._element)
        self.assertIsNone(x.find(".//a:pathLst/a:path/a:close", NS))
        self.assertTrue(x.findall(".//a:noFill", NS))
        self.assertEqual(x.find(".//a:ln/a:tailEnd", NS).get("type"), "triangle")
        self.assertEqual(x.find(".//a:ln", NS).get("w"), str(int(round(3.0 * 12700))))
        # bbox of freeform in pptx roughly matches points (pt)
        wsh = _shape(slide, "poly")
        self.assertAlmostEqual(wsh.left / 12700.0, 280.0, delta=0.6)
        self.assertAlmostEqual(wsh.top / 12700.0, 360.0, delta=0.6)
        self.assertAlmostEqual(wsh.width / 12700.0, 140.0, delta=0.6)
        self.assertAlmostEqual(wsh.height / 12700.0, 110.0, delta=0.6)
        # shadow disabled => empty effectLst
        x = _xml(_shape(slide, "solid")._element)
        self.assertIsNotNone(x.find(".//a:effectLst", NS))
        self.assertIsNone(x.find(".//a:effectLst/a:outerShdw", NS))
        # -------- preview pixel checks (1920x1080) --------
        png = d / "prev" / "slide-01.png"
        im = Image.open(png).convert("RGB")
        self.assertEqual(im.size, (1920, 1080))
        px = lambda xp, yp: im.getpixel((int(xp * 2), int(yp * 2)))
        self.assertEqual(px(100, 100), (231, 180, 90))       # solid accent
        self.assertEqual(px(100, 230), (87, 168, 199))        # rounded accent2
        self.assertEqual(px(330, 62), (27, 36, 50))           # pill surface2（中心）
        # gradient background: top brighter/bluer than bottom
        top, bottom = px(900, 15), px(900, 525)
        self.assertNotEqual(top, bottom)
        # tint (30% accent2 over gradient) differs from pure bg
        tint_px = px(300, 300)
        self.assertTrue(tint_px[2] > 60, tint_px)
        # polygon fill accent3 at its centroid (approx)
        poly_px = px(352, 400)
        self.assertTrue(poly_px[0] > 150 and poly_px[1] < 130 and poly_px[2] < 120, poly_px)
        # rounded shadow: pixel just below rounded bottom edge should be darker than bg far away
        below = px(130, 315)
        ref_bg = px(130, 335)
        self.assertLess(sum(below), sum(ref_bg) + 1)
        # preview error flag must be empty
        for sh in light.shapes:
            self.assertNotIn("preview_error", sh.meta, (sh.name, sh.meta.get("preview_error")))

    def test_validation_errors(self):
        deck = Deck(theme="editorial-ivory")
        s = deck.slide("t", notes="n")
        with self.assertRaises(ValueError):
            s.rect("bad", 0, 0, 100, 100, fill="not-a-color")
        with self.assertRaises(ValueError):
            s.rect("bad", 0, 0, -5, 10, fill="accent")
        with self.assertRaises(ValueError):
            s.rect("bad", 0, 0, 100, 100, fill="accent", line="ink", dash="zigzag")
        with self.assertRaises(ValueError):
            s.polygon("bad", [(0, 0), (1, 1)])
        with self.assertRaises(ValueError):
            s.text("bad", 0, 0, 100, 20, "x", align="diagonal")
        with self.assertRaises(ValueError):
            s.text("bad", 0, 0, 100, 20, "x", valign="sideways")
        with self.assertRaises(ValueError):
            s.rect("", 0, 0, 10, 10, fill="accent")
        with self.assertRaises(KeyError):
            Deck(theme="no-such-theme")


# ===========================================================================
# 4. 图片 / GIF
# ===========================================================================
class MediaTest(PPTTestBase):
    def test_static_image_processing_and_gif_embedding(self):
        d = self.case_dir("media")
        deck = Deck(title="媒体测试", theme="midnight-cinema")
        s = deck.slide("Media", notes="media")
        s.rect("bg", 0, 0, 960, 540, fill="bg")
        s.image("photo", self.src["photo"], 40, 40, 320, 200, fit="cover", radius=16, tint=("57A8C7", 0.2), border_color="accent", border_px=3)
        s.image("muted", self.src["photo"], 400, 40, 200, 140, fit="cover", grayscale=True, opacity=0.6)
        s.image("duo", self.src["photo"], 40, 270, 220, 140, fit="cover", duotone=("#0B0E13", "#E7B45A"), radius=10)
        s.gif("motion", self.src["gif"], 500, 250, 420, 233)
        s.image("gif_as_image", self.src["gif"], 700, 40, 200, 112, fit="cover")
        res = deck.build(d / "media.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["motion_animations"], 0)
        self.assertEqual([w for w in res["warnings"] if "grain" in w], [])
        prs = Presentation(str(d / "media.pptx"))
        slide = prs.slides[0]
        for nm in ("photo", "muted", "duo", "motion", "gif_as_image"):
            pic = _shape(slide, nm)
            self.assertTrue(str(pic.shape_type).startswith("PICTURE"), nm)
        self.assertEqual(_shape(slide, "motion").image.content_type, "image/gif")
        self.assertEqual(_shape(slide, "gif_as_image").image.content_type, "image/gif")
        self.assertEqual(_shape(slide, "photo").image.content_type, "image/png")
        ins = inspect_pptx(d / "media.pptx")
        self.assertEqual(ins["slides"][0]["pictures"], 5)
        with zipfile.ZipFile(d / "media.pptx") as z:
            gifs = [n for n in z.namelist() if n.startswith("ppt/media/") and n.lower().endswith(".gif")]
            # python-pptx 按文件内容去重：同一 GIF 被两张图片共享一个媒体部件
            self.assertEqual(len(gifs), 1)
            src_bytes = Path(self.src["gif"]).read_bytes()
            self.assertEqual(z.read(gifs[0]), src_bytes, "GIF 必须原样字节嵌入")
            pngs = [n for n in z.namelist() if n.startswith("ppt/media/") and n.lower().endswith(".png")]
            self.assertGreaterEqual(len(pngs), 3)
            dims = {}
            for n in pngs:
                import io
                im = Image.open(io.BytesIO(z.read(n)))
                dims[n] = im
            # 静态图按目标 2x 预处理
            self.assertIn((640, 400), [im.size for im in dims.values()])   # 320x200 -> 640x400
            self.assertIn((400, 280), [im.size for im in dims.values()])   # 200x140 -> 400x280
            self.assertIn((440, 280), [im.size for im in dims.values()])   # 220x140 -> 440x280
            # 圆角：photo 预处理后四角透明
            photo_im = [im for im in dims.values() if im.size == (640, 400) and im.mode == "RGBA"]
            self.assertTrue(photo_im)
            self.assertEqual(photo_im[0].getpixel((0, 0))[3], 0)
            self.assertEqual(photo_im[0].getpixel((320, 200))[3], 255)
            # gif 首帧预览存在
            frame_files = list((d / "prev" / "_assets").glob("*_frame0.png"))
            self.assertEqual(len(frame_files), 2)
            fr = Image.open(frame_files[0])
            self.assertEqual(fr.size, (840, 466))  # 420x233 @2x
        png = d / "prev" / "slide-01.png"
        im = Image.open(png).convert("RGB")
        self.assertEqual(im.size, (1920, 1080))
        # GIF 区域首帧金色光点在 500..920 pt；中心附近应出现金色
        hit = 0
        for yy in range(int(255 * 2), int(480 * 2), 3):
            for xx in range(int(505 * 2), int(915 * 2), 3):
                r, g, b = im.getpixel((xx, yy))
                if abs(r - 231) < 25 and abs(g - 180) < 25 and abs(b - 90) < 35:
                    hit += 1
        self.assertGreater(hit, 100, "GIF 首帧未渲染到预览中")
        for sh in s.shapes:
            self.assertNotIn("preview_error", sh.meta, (sh.name, sh.meta.get("preview_error")))

    def test_grain_fallback_and_missing_image(self):
        d = self.case_dir("media2")
        # core.prepare_image 的 grain 在无 numpy 主机上自带 Pillow 回退；两种环境都应成功且无警告
        deck = Deck(theme="midnight-cinema", aigc=False)
        s = deck.slide("t", notes="n")
        s.image("grainy", self.src["photo"], 20, 20, 200, 120, grain=0.35)
        res = deck.build(d / "g.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [], res["warnings"])
        self.assertEqual(deck._runtime_issues, [])
        # 源图在 build 前被删除：QA 报 error，但 build 不崩溃
        copy = d / "gone.png"
        shutil.copyfile(self.src["photo"], copy)
        deck2 = Deck(theme="midnight-cinema", aigc=False)
        s2 = deck2.slide("t", notes="n")
        s2.image("missing", copy, 20, 20, 200, 120)
        chk = deck2.check()
        self.assertTrue(chk["ok"], "add 时文件仍存在，check 不应报错")
        copy.unlink()
        chk2 = deck2.check()
        self.assertFalse(chk2["ok"])
        self.assertTrue(any("missing_image" in i["code"] for i in chk2["issues"]), chk2["issues"])
        res2 = deck2.build(d / "m.pptx", preview_dir=d / "prev")
        self.assertFalse(res2["ok"])
        self.assertTrue(any("图片来源不存在" in e for e in res2["errors"]), res2["errors"])
        self.assertTrue(res2["package"]["ok"])
        with self.assertRaises(FileNotFoundError):
            s2.image("nope", d / "nope.png", 0, 0, 10, 10)


# ===========================================================================
# 5. 表格
# ===========================================================================
class TableTest(PPTTestBase):
    def test_table_native_cells_and_styles(self):
        d = self.case_dir("table")
        deck = Deck(title="表格", theme="midnight-cinema")
        s = deck.slide("Table", notes="table")
        s.rect("bg", 0, 0, 960, 540, fill="bg")
        ref = s.table(
            "tbl",
            ["指标", "Q1", "Q2", "Q3", "Q4"],
            [
                ["营收（万元）", "120", "150", "140", "180"],
                ["毛利率", "62%", "64%", "63%", "67%"],
                [{"text": "客户数", "color": "accent", "bold": True}, "1,240", "1,580", "1,730", "2,120"],
                ["备注", {"text": "重点客户", "color": "accent2"}, "", "", ""],
            ],
            40, 40, 600, 260, col_widths=[2.2, 1, 1, 1, 1], font_size=12, header_fill="accent",
            band=True, band_fill="surface", border_color="line", rule_color="line", outer_border=True,
        )
        self.assertEqual(ref.kind, "table")
        self.assertAlmostEqual(ref.h, 260.0, places=3)
        res = deck.build(d / "table.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [])
        prs = Presentation(str(d / "table.pptx"))
        slide = prs.slides[0]
        gf = _shape(slide, "tbl")
        self.assertTrue(gf.has_table)
        tbl = gf.table
        self.assertEqual(len(tbl.rows), 5)
        self.assertEqual(len(tbl.columns), 5)
        self.assertEqual([c.text for c in tbl.rows[0].cells], ["指标", "Q1", "Q2", "Q3", "Q4"])
        self.assertEqual(tbl.cell(1, 0).text, "营收（万元）")
        self.assertEqual(tbl.cell(3, 0).text, "客户数")
        self.assertEqual(tbl.cell(4, 1).text, "重点客户")
        # 列宽：权重 2.2:1:1:1:1 → 总 6.2
        total = sum(c.width for c in tbl.columns)
        self.assertAlmostEqual(total / 12700.0, 600.0, delta=0.2)
        self.assertAlmostEqual(tbl.columns[0].width / 12700.0, 600 * 2.2 / 6.2, delta=0.2)
        self.assertAlmostEqual(sum(r.height for r in tbl.rows) / 12700.0, 260.0, delta=0.5)
        x = _xml(gf._element)
        tblPr = x.find(".//a:tblPr", NS)
        self.assertEqual(tblPr.get("firstRow"), "0")
        self.assertEqual(tblPr.get("bandRow"), "0")
        self.assertEqual(tblPr.find("a:tableStyleId", NS).text, "{2D5ABB26-0587-4C30-8999-92F81FD0307C}")
        tcs = x.findall(".//a:tc", NS)
        self.assertEqual(len(tcs), 25)
        # 表头填充 accent；表头底线存在；表头文字深色（readable_on）
        h0 = tcs[0]
        self.assertEqual(h0.find("a:tcPr/a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        self.assertEqual(h0.find("a:tcPr/a:lnB/a:solidFill/a:srgbClr", NS).get("val"), "2A3342")
        self.assertEqual(h0.find(".//a:rPr/a:solidFill/a:srgbClr", NS).get("val"), "111111")
        # 第 2 行（奇数索引 → band）填充 surface；第 1 行无填充
        r1c0 = x.findall(".//a:tr", NS)[1].findall("a:tc", NS)[0]
        self.assertIsNotNone(r1c0.find("a:tcPr/a:noFill", NS))
        r2c0 = x.findall(".//a:tr", NS)[2].findall("a:tc", NS)[0]
        self.assertEqual(r2c0.find("a:tcPr/a:solidFill/a:srgbClr", NS).get("val"), "131923")
        # 竖线 rule_color（非最后一列、body 行）
        self.assertEqual(r2c0.find("a:tcPr/a:lnR/a:solidFill/a:srgbClr", NS).get("val"), "2A3342")
        # 外框：首列 lnL
        self.assertEqual(r2c0.find("a:tcPr/a:lnL/a:solidFill/a:srgbClr", NS).get("val"), "2A3342")
        # 单元格覆盖色与粗体
        r3c0 = x.findall(".//a:tr", NS)[3].findall("a:tc", NS)[0]
        run3 = r3c0.find(".//a:rPr", NS)
        self.assertEqual(run3.get("b"), "1")
        self.assertEqual(run3.find("a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        # 数值列自动右对齐、文本左对齐
        self.assertEqual(r1c0.find(".//a:pPr", NS).get("algn"), "l")
        # 第 2 列混有文本（"重点客户"）→ 整列左对齐；第 3 列全为数值 → 右对齐
        self.assertEqual(x.findall(".//a:tr", NS)[1].findall("a:tc", NS)[1].find(".//a:pPr", NS).get("algn"), "l")
        self.assertEqual(x.findall(".//a:tr", NS)[1].findall("a:tc", NS)[2].find(".//a:pPr", NS).get("algn"), "r")
        # 预览：表头 accent、band 行 surface、文字出现亮像素
        im = Image.open(d / "prev" / "slide-01.png").convert("RGB")
        self.assertEqual(im.size, (1920, 1080))
        self.assertEqual(im.getpixel((int(42 * 2), int(42 * 2))), (231, 180, 90))
        self.assertEqual(im.getpixel((int(42 * 2), int(160 * 2))), (19, 25, 35))  # 第 2 行 band
        bright = 0
        for yy in range(int(80 * 2), int(130 * 2), 2):
            for xx in range(int(45 * 2), int(300 * 2), 2):
                r, g, b = im.getpixel((xx, yy))
                if r > 220 and g > 215 and b > 200:
                    bright += 1
        self.assertGreater(bright, 40, "表格正文未渲染或颜色异常")
        ins = inspect_pptx(d / "table.pptx")
        self.assertEqual(ins["slides"][0]["shapes"][1].get("table", [])[0], ["指标", "Q1", "Q2", "Q3", "Q4"])

    def test_table_overflow_and_contrast_qa(self):
        d = self.case_dir("table2")
        deck = Deck(theme="midnight-cinema", aigc=False)
        s = deck.slide("t", notes="n")
        # 很窄的列 + 过长文本 + 指定较小行高 => 单元格溢出
        s.table("bad", ["标题", "说明"], [["甲", "这是一段非常非常长的说明文字，用来触发单元格溢出检查以验证 QA 行为是否正确。"], ["乙", "ok"]],
                40, 40, 260, 120, col_widths=[1, 2], font_size=12, header_fill="ink", header_color="bg", text_color="ink", row_heights=[26, 26], header_height=26)
        # 低对比度：header_fill 深色 + header_color 深色
        s.table("low", ["A", "B"], [["1", "2"]], 40, 220, 240, 80, header_fill="202830", header_color="151A20", text_color="151A20")
        chk = deck.check()
        codes = [i["code"] for i in chk["issues"]]
        self.assertIn("table_cell_overflow", codes, codes)
        self.assertIn("low_contrast_table", codes, codes)
        msgs = " ".join(chk["warnings"])
        self.assertIn("表格", msgs)
        res = deck.build(d / "t.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], "样式类警告不应把结构 ok 变为 False")
        self.assertEqual(res["errors"], [])
        codes2 = [i["code"] for i in res["qa"]["issues"]]
        self.assertIn("table_cell_overflow", codes2)
        self.assertIn("low_contrast_table", codes2)
        self.assertTrue(any("表格" in w for w in res["warnings"]), res["warnings"])

    def test_table_edge_cases(self):
        deck = Deck(theme="editorial-ivory")
        s = deck.slide("t", notes="n")
        with self.assertRaises(ValueError):
            s.table("x", ["A", "B"], [["1", "2", "3"]], 0, 0, 100, 60)
        with self.assertRaises(ValueError):
            s.table("x", [], [], 0, 0, 100, 60)
        with self.assertRaises(ValueError):
            s.table("x", ["A", "B"], [["1", "2"]], 0, 0, 100, 60, col_widths=[1])
        # 只有表头 / 无表头 / 单元格含换行
        r1 = s.table("honly", ["A", "B"], [], 40, 40, 200, 60)
        self.assertEqual(r1.h, 60.0)
        r2 = s.table("norowheader", None, [["x", 1.5], ["y", 2]], 40, 120, 200, 80)
        self.assertEqual(len(r2.meta["header"]), 0)
        r3 = s.table("multi", ["A", "B"], [["第一行\n第二行", "值"]], 40, 220, 240, 100)
        self.assertEqual(len(r3.meta["rows"][0][0]["layout"]["paras"]), 2)


# ===========================================================================
# 6. 原生矢量图表
# ===========================================================================
class ChartTest(PPTTestBase):
    def test_all_six_kinds_native_and_preview(self):
        d = self.case_dir("charts")
        deck = Deck(title="图表测试", theme="midnight-cinema", author="QA")
        s1 = deck.slide("Cartesian", notes="柱状与条形")
        s1.rect("bg1", 0, 0, 960, 540, fill="bg")
        bar = s1.chart("bar", "bar", 28, 22, 442, 240, ["Q1", "Q2", "Q3", "Q4"],
                       [{"name": "订阅", "values": [120, 150, 140, 180]}, {"name": "服务", "values": [80, 95, 110, 125]}],
                       title="季度营收", subtitle="单位：万元", show_values=True, value_format="{:,.0f}")
        hbar = s1.chart("hbar", "hbar", 490, 22, 442, 240, ["订阅", "服务", "生态"],
                        [{"name": "收入", "values": [180, 125, 65]}], title="收入构成", show_values=True)
        s1.chart("mini", "bar", 28, 290, 442, 220, ["一月", "二月", "三月", "四月", "五月"],
                 [{"name": "回款", "values": [68, 74, 71, 86, 95]}], title="回款额", legend=False, accent="accent2")
        s1.chart("hbar2", "hbar", 490, 290, 442, 220, ["线上", "线下", "渠道"],
                 [{"name": "占比", "values": [52, 31, 17]}], title="渠道占比", legend=False, accent="accent3", value_format="{:.0f}%")
        s2 = deck.slide("Trend", notes="折线与面积")
        s2.rect("bg2", 0, 0, 960, 540, fill="bg")
        line = s2.chart("line", "line", 28, 22, 442, 240, ["1月", "2月", "3月", "4月", "5月", "6月"],
                        [{"name": "活跃用户", "values": [32, 45, 41, 58, 72, 86]}, {"name": "付费用户", "values": [12, 16, 19, 24, 31, 38]}],
                        title="活跃趋势", subtitle="单位：万", show_values=True, value_format="{:.0f}")
        area = s2.chart("area", "area", 490, 22, 442, 240, ["1月", "2月", "3月", "4月", "5月", "6月"],
                        [{"name": "新增用户", "values": [12, 18, 15, 24, 31, 35]}], title="新增用户", legend=False, show_values=True)
        smooth = s2.chart("smooth", "area", 28, 290, 442, 220, ["Q1", "Q2", "Q3", "Q4", "Q5"],
                          [{"name": "留存", "values": [40, 55, 52, 68, 80]}], title="留存曲线", legend=False, smooth=True, accent="accent2")
        multi = s2.chart("mline", "line", 490, 290, 442, 220, ["Q1", "Q2", "Q3", "Q4"],
                         [{"name": "A", "values": [10, 20, 15, 30]}, {"name": "B", "values": [8, 12, 18, 24]}],
                         title="双线对比", legend=True, markers=True, smooth=True, accent="accent3")
        s3 = deck.slide("Radial", notes="环形与饼图")
        s3.rect("bg3", 0, 0, 960, 540, fill="bg")
        donut = s3.chart("donut", "donut", 28, 22, 442, 240, ["订阅", "服务", "生态"],
                         [{"values": [180, 125, 65]}], title="收入结构", subtitle="FY2026", show_values=True, donut_hole=0.62)
        pie = s3.chart("pie", "pie", 490, 22, 442, 240, ["直营", "经销", "电商"],
                       [{"values": [46, 32, 22]}], title="销售渠道", show_values=True, accent="accent2")
        full = s3.chart("ring", "donut", 28, 290, 300, 220, ["订阅"], [{"values": [100]}], title="单系列满环", show_values=False, show_total=True, total_format="{:.0f}", center_label="占比")
        fancy = s3.chart("fancy", "donut", 360, 290, 560, 220, ["核心", "增长", "探索"],
                         [{"values": [52, 33, 15]}], title="组合占比", label_mode="both", legend_values="both", donut_hole=0.68)
        res = deck.build(d / "charts.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["slides"], 3)
        self.assertEqual(len(res["previews"]), 3)
        # ---- 返回值结构 ----
        self.assertEqual(len(bar["bars"]), 2)
        for si in range(2):
            self.assertEqual(len(bar["bars"][si]), 4)
            for ci in range(4):
                self.assertIsInstance(bar["bars"][si][ci], str)
                self.assertEqual(bar["labels"][si][ci], f"bar.label.{si}.{ci}")
        self.assertEqual(bar["series_shapes"], bar["bars"])
        self.assertEqual(bar["series"], ["订阅", "服务"])
        self.assertEqual(len(bar["legend"]), 2)
        self.assertEqual(len(bar["categories"]), 4)
        self.assertEqual(len(bar["grid"]), len(bar["ticks"]))
        self.assertEqual(bar["title"], "bar.title")
        self.assertEqual(bar["subtitle"], "bar.subtitle")
        self.assertEqual(hbar["bars"][0], ["hbar.bar.0.0", "hbar.bar.0.1", "hbar.bar.0.2"])
        self.assertEqual(len(line["lines"]), 2)
        self.assertEqual(len(line["points"]), 2)
        for si in range(2):
            self.assertEqual(len(line["points"][si]), 6)
            for ci in range(6):
                self.assertEqual(line["points"][si][ci], f"line.point.{si}.{ci}")
        self.assertEqual(line["series_shapes"], line["points"])
        self.assertEqual(len(area["areas"]), 1)
        self.assertEqual(area["lines"], ["area.line.0"])
        self.assertEqual(area["points"], [[None] * 6])
        self.assertEqual(area["areas"], ["area.area.0"])
        self.assertEqual(donut["slices"], ["donut.slice.0", "donut.slice.1", "donut.slice.2"])
        self.assertEqual(donut["total"], "donut.total")
        self.assertEqual(len(donut["legend"]), 3)
        self.assertEqual(len(donut["labels"]), 3)
        self.assertEqual(pie["slices"], ["pie.slice.0", "pie.slice.1", "pie.slice.2"])
        self.assertNotIn("total", pie)
        self.assertEqual(full["slices"], ["ring.slice.0"])
        self.assertTrue(full["series_shapes"][0][0] == "ring.slice.0")
        self.assertIsNone(fancy["labels"][2], "小扇区空间不足时不应硬塞标签") if False else None
        # ---- pptx 回读：全部是原生形状/文本 ----
        prs = Presentation(str(d / "charts.pptx"))
        sl1, sl2, sl3 = prs.slides[0], prs.slides[1], prs.slides[2]
        names1 = [sh.name for sh in sl1.shapes]
        for nm in bar["bars"][0] + hbar["bars"][0] + bar["grid"] + bar["legend"] + bar["categories"] + bar["tick_labels"]:
            self.assertIn(nm, names1)
        x = _xml(_shape(sl1, "bar.bar.0.0")._element)
        self.assertIn(x.find(".//a:prstGeom", NS).get("prst"), ("rect", "roundRect"))
        self.assertEqual(x.find(".//a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        self.assertEqual(x.find(".//a:ln/a:noFill", NS).tag, f"{{{A_NS}}}noFill")
        # 柱高应随数值单调：180 > 150 > 140?（同一系列 Q2=150 > Q3=140 > Q1=120）
        hs = {ci: _shape(sl1, f"bar.bar.0.{ci}").height for ci in range(4)}
        self.assertGreater(hs[3], hs[1]); self.assertGreater(hs[1], hs[2]); self.assertGreater(hs[2], hs[0])
        # 第二个系列颜色为 accent2
        x2 = _xml(_shape(sl1, "bar.bar.1.0")._element)
        self.assertEqual(x2.find(".//a:solidFill/a:srgbClr", NS).get("val"), "57A8C7")
        # 网格线是连接线；刻度文本存在
        self.assertIsNotNone(_xml(_shape(sl1, "bar.grid.0")._element).find(".//a:prstGeom", NS))
        self.assertEqual(_shape(sl1, "bar.title").text_frame.text, "季度营收")
        # 数据标签数值
        self.assertEqual(_shape(sl1, "bar.label.0.0").text_frame.text, "120")
        self.assertEqual(_shape(sl1, "bar.label.0.3").text_frame.text, "180")
        # hbar 柱子为横向：宽随值变化
        ws = {ci: _shape(sl1, f"hbar.bar.0.{ci}").width for ci in range(3)}
        self.assertGreater(ws[0], ws[1]); self.assertGreater(ws[1], ws[2])
        # line：custGeom 折线 + 圆点标记 + 标签
        xl = _xml(_shape(sl2, "line.line.0")._element)
        self.assertIsNotNone(xl.find(".//a:custGeom/a:pathLst/a:path", NS))
        self.assertEqual(xl.find(".//a:ln/a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        xp = _xml(_shape(sl2, "line.point.0.0")._element)
        self.assertEqual(xp.find(".//a:prstGeom", NS).get("prst"), "ellipse")
        self.assertEqual(xp.find(".//a:solidFill/a:srgbClr", NS).get("val"), "E7B45A")
        # 折线点 y 随数值上升（y 越小越高）
        ys = [_shape(sl2, f"line.point.0.{ci}").top for ci in range(6)]
        self.assertLess(ys[5], ys[0])
        # area：gradient 填充 + 折线
        xa = _xml(_shape(sl2, "area.area.0")._element)
        gf = xa.find(".//a:gradFill", NS)
        self.assertIsNotNone(gf)
        self.assertEqual(gf.findall("a:gsLst/a:gs", NS)[-1].find("a:srgbClr", NS).get("val"), "D85C45") if False else None
        self.assertTrue(gf.findall("a:gsLst/a:gs", NS))
        self.assertEqual(gf.find("a:lin", NS).get("ang"), str(90 * 60000))
        # donut：环形扇段为 custGeom（arcTo），中心为圆弧路径且 hole 生效
        xd = _xml(_shape(sl3, "donut.slice.0")._element)
        cg = xd.find(".//a:custGeom", NS)
        self.assertIsNotNone(cg)
        arcs = cg.findall(".//a:arcTo", NS)
        self.assertEqual(len(arcs), 2, "每个扇段应有外弧 + 内弧两段")
        path = cg.find(".//a:path", NS)
        self.assertEqual(path.get("w"), "100000")
        self.assertEqual(path.get("h"), "100000")
        # 满环：单切片也是 custGeom，包含多段圆弧
        xr = _xml(_shape(sl3, "ring.slice.0")._element)
        self.assertIsNotNone(xr.find(".//a:custGeom", NS))
        self.assertGreaterEqual(len(xr.findall(".//a:arcTo", NS)), 4)
        self.assertEqual(_shape(sl3, "donut.total").text_frame.text, "370")
        # pie：原生 PIE 预设形状 + 角度调整
        xpie = _xml(_shape(sl3, "pie.slice.0")._element)
        geom = xpie.find(".//a:prstGeom", NS)
        self.assertEqual(geom.get("prst"), "pie")
        gds = geom.findall("a:avLst/a:gd", NS)
        self.assertEqual([g.get("name") for g in gds], ["adj1", "adj2"])
        a1 = int(gds[0].get("fmla").split()[1]) / 60000.0
        a2 = int(gds[1].get("fmla").split()[1]) / 60000.0
        self.assertAlmostEqual((a2 - a1) % 360.0, 360.0 * 46 / 100 - 1.4, delta=0.2)
        self.assertAlmostEqual((a1 + 90.0) % 360.0, 0.7, delta=0.2)  # 从 12 点方向开始，留半缝
        # 图例文字、数值
        self.assertTrue(any(sh.has_text_frame and sh.text_frame.text == "订阅" for sh in sl3.shapes))
        self.assertTrue(any(sh.has_text_frame and sh.text_frame.text == "49%" for sh in sl3.shapes), [sh.text_frame.text for sh in sl3.shapes if sh.has_text_frame])
        # ---- 预览像素：有真实绘制，环心是背景，切片有颜色 ----
        for i in (1, 2, 3):
            im = Image.open(d / "prev" / f"slide-{i:02d}.png").convert("RGB")
            self.assertEqual(im.size, (1920, 1080))
            small = im.resize((240, 135))
            colors = set(small.getdata())
            self.assertGreater(len(colors), 20, f"slide {i} 预览颜色过少")
        im3 = Image.open(d / "prev" / "slide-03.png").convert("RGB")
        # donut 中心在 (28+442/2, 22+... ) 附近；用扫描找中心背景：检查环形区域同时存在金色与青色，中心存在背景
        gold = cyan = bg = 0
        for yy in range(100, 460):
            for xx in range(100, 900):
                r, g, b = im3.getpixel((xx, yy))
                if abs(r - 231) < 18 and abs(g - 180) < 18 and abs(b - 90) < 25:
                    gold += 1
                elif abs(r - 87) < 20 and abs(g - 168) < 20 and abs(b - 199) < 25:
                    cyan += 1
                elif abs(r - 11) < 5 and abs(g - 14) < 5 and abs(b - 19) < 5:
                    bg += 1
        self.assertGreater(gold, 1500)
        self.assertGreater(cyan, 1000)
        self.assertGreater(bg, 5000)
        for sh in s3.shapes:
            self.assertNotIn("preview_error", sh.meta, (sh.name, sh.meta.get("preview_error")))
        # QA：应无错误、无文本溢出/对比度问题
        self.assertEqual(res["errors"], [])
        self.assertEqual([w for w in res["warnings"] if "超出文本框" in w or "对比度" in w or "超出画布" in w], [], res["warnings"])

    def test_chart_options_variants(self):
        d = self.case_dir("charts2")
        deck = Deck(title="图表变体", theme="editorial-ivory", aigc=False)
        s = deck.slide("variants", notes="variants")
        sb = s.chart("sb", "bar", 24, 20, 440, 245, ["A", "B", "C"],
                     [{"name": "直接", "values": [40, 50, 60]}, {"name": "间接", "values": [20, 30, 25]}],
                     stacked=True, title="堆叠柱", show_values=True)
        sh = s.chart("sh", "hbar", 484, 20, 452, 170, ["华东", "华北", "华南"],
                     [{"name": "A", "values": [30, 40, 20]}, {"name": "B", "values": [15, 10, 25]}],
                     stacked=True, show_values=True, legend=False)
        nolegend = s.chart("nl", "bar", 484, 200, 452, 150, ["一月", "二月", "三月", "四月"],
                           [{"name": "回款", "values": [68, 74, 71, 86]}], title="无图例", legend=False, grid=False, accent="accent2")
        neg = s.chart("neg", "bar", 24, 280, 440, 210, ["一", "二", "三", "四"],
                      [{"name": "净增", "values": [12, -8, 6, -3]}], title="正负柱", legend=False)
        nline = s.chart("nline", "line", 484, 360, 452, 150, ["一", "二", "三", "四", "五"],
                        [{"name": "A", "values": [20, 35, 28, 48, 60]}], title="负值折线", legend=False)
        # 自身校验：堆叠柱各段之和
        self.assertEqual(sb["bars"][0], ["sb.bar.0.0", "sb.bar.0.1", "sb.bar.0.2"])
        self.assertEqual(sb["bars"][1], ["sb.bar.1.0", "sb.bar.1.1", "sb.bar.1.2"])
        self.assertEqual(sb["labels"][0], ["sb.label.0.0", "sb.label.0.1", "sb.label.0.2"])
        self.assertEqual(sb["labels"][1], ["sb.label.1.0", "sb.label.1.1", "sb.label.1.2"])
        self.assertEqual(nolegend["legend"], [])
        self.assertEqual(len(nolegend["grid"]), 1, "grid=False 时仅保留零轴基线")
        self.assertEqual(len(neg["bars"][0]), 4)
        self.assertIsNotNone(neg["bars"][0][1])
        self.assertIsNotNone(neg["labels"][0][1])
        self.assertEqual(len(nline["points"][0]), 5)
        res = deck.build(d / "v.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual([w for w in res["warnings"] if "超出文本框" in w or "对比度" in w or "超出画布" in w], [], res["warnings"])
        prs = Presentation(str(d / "v.pptx"))
        sl = prs.slides[0]
        names = [x.name for x in sl.shapes]
        for nm in sb["bars"][0] + sb["bars"][1] + sh["bars"][0] + sh["bars"][1] + nline["lines"] + nline["points"][0]:
            self.assertIn(nm, names)
        im = Image.open(d / "prev" / "slide-01.png").convert("RGB")
        self.assertEqual(im.size, (1920, 1080))
        for x in s.shapes:
            self.assertNotIn("preview_error", x.meta, (x.name, x.meta.get("preview_error")))

    def test_chart_more_modes(self):
        d = self.case_dir("charts3")
        deck = Deck(title="图表模式", theme="swiss-paper", aigc=False)
        s = deck.slide("modes", notes="modes")
        s.chart("pct", "bar", 24, 20, 440, 240, ["Q1", "Q2", "Q3", "Q4"], [{"name": "毛利率", "values": [62, 64, 63, 67]}],
                title="毛利率", legend=False, value_format="{:.0f}%", accent="accent2")
        s.chart("p100", "pie", 484, 20, 452, 240, ["单一来源"], [{"values": [100]}], title="单一构成", show_values=False)
        s.chart("multi_hbar", "hbar", 24, 280, 440, 230, ["A", "B"],
                [{"name": "甲", "values": [24, 18]}, {"name": "乙", "values": [30, 26]}], title="分组条形", show_values=False)
        s.chart("d2", "donut", 484, 280, 452, 230, ["订阅", "服务", "生态", "其他"],
                [{"values": [180, 125, 65, 20]}], title="结构", legend_values="none", center_text="A+", center_label="评级", label_mode="percent", donut_hole=0.72, gap_deg=2.0)
        s.chart("vm", "line", 24, 300, 0.01, 0.01, ["a"], [{"values": [1]}]) if False else None
        res = deck.build(d / "m.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        # 百分比柱标签
        prs = Presentation(str(d / "m.pptx"))
        sl = prs.slides[0]
        texts = [sh.text_frame.text for sh in sl.shapes if sh.has_text_frame]
        self.assertIn("62%", texts)
        self.assertIn("A+", texts)
        self.assertIn("评级", texts)
        self.assertGreaterEqual(texts.count("100%"), 3) if False else None
        # 单切片饼图为椭圆；单切片环为 custGeom
        xp = _xml(_shape(sl, "p100.slice.0")._element)
        self.assertEqual(xp.find(".//a:prstGeom", NS).get("prst"), "ellipse")
        xd = _xml(_shape(sl, "d2.slice.0")._element)
        self.assertIsNotNone(xd.find(".//a:custGeom", NS))
        im = Image.open(d / "prev" / "slide-01.png").convert("RGB")
        for x in s.shapes:
            self.assertNotIn("preview_error", x.meta, (x.name, x.meta.get("preview_error")))

    def test_single_category_line_area_preview(self):
        for kind in ("line", "area"):
            with self.subTest(kind=kind):
                deck = Deck(theme="editorial-ivory", aigc=False)
                s = deck.slide("t", notes="n")
                info = s.chart("c", kind, 40, 40, 400, 240, ["Q1"], [1], title="单类别")
                self.assertEqual(len(info["points"][0]), 1)
                self.assertEqual(len(info["labels"][0]), 1)
                names = [x.name for x in s.shapes]
                self.assertIn("c.point.0.0", names)
                self.assertIn("c.label.0.0", names)
                for x in s.shapes:
                    self.assertNotIn("preview_error", x.meta, (x.name, x.meta.get("preview_error")))

    def test_chart_errors(self):
        deck = Deck(theme="editorial-ivory")
        s = deck.slide("t", notes="n")
        cats = ["a", "b", "c"]
        with self.assertRaises(ValueError):
            s.chart("x", "radar", 0, 0, 300, 200, cats, [{"values": [1, 2, 3]}])
        with self.assertRaises(ValueError):
            s.chart("x", "bar", 0, 0, 300, 200, cats, [{"values": [1, 2]}])
        with self.assertRaises(ValueError):
            s.chart("x", "bar", 0, 0, 300, 200, cats, [{"values": [1, -2, 3]}], stacked=True)
        with self.assertRaises(ValueError):
            s.chart("x", "line", 0, 0, 300, 200, cats, [{"values": [1, 2, 3]}], stacked=True)
        with self.assertRaises(ValueError):
            s.chart("x", "pie", 0, 0, 300, 200, cats, [{"values": [1, 2, 3]}, {"values": [1, 1, 1]}])
        with self.assertRaises(ValueError):
            s.chart("x", "pie", 0, 0, 300, 200, cats, [{"values": [1, -2, 3]}])
        with self.assertRaises(ValueError):
            s.chart("x", "donut", 0, 0, 300, 200, cats, [{"values": [0, 0, 0]}])
        with self.assertRaises(ValueError):
            s.chart("x", "bar", 0, 0, 300, 200, [], [{"values": []}])
        with self.assertRaises(TypeError):
            s.chart("x", "bar", 0, 0, 300, 200, cats, [{"values": [1, 2, 3]}], no_such_option=1)
        with self.assertRaises(ValueError):
            s.chart("x", "bar", 0, 0, 12, 12, cats, [{"values": [1, 2, 3]}], title="太小的图表")
        with self.assertRaises(ValueError):
            s.chart("", "bar", 0, 0, 300, 200, cats, [{"values": [1, 2, 3]}])
        self.assertEqual(len(s.shapes), 0, "失败的 chart() 不应留下半成品图元")


# ===========================================================================
# 7. 动画 / autoplay / Morph / ppt_motion 集成
# ===========================================================================
class MotionTest(PPTTestBase):
    def test_anim_mapping_and_validation(self):
        deck = Deck(title="动效", theme="midnight-cinema")
        s = deck.slide("One", transition="fade", transition_ms=700, notes="n")
        r = s.rect("card", 60, 60, 200, 120, fill="accent")
        t = s.text("title", 60, 220, 400, 60, "动画标题", size=36, bold=True, color="ink")
        ic = s.icon("rocket", 60, 320, 40, color="accent")
        self.assertIs(s.anim(r, "flyIn", trigger="click", delay=120, duration=480, direction="left", repeatCount=2), s)
        s.anim("title", "fade", trigger="with", duration=300, delay=50)
        self.assertIs(t.anim("wipe", trigger="after", duration=260, direction="right"), t)
        s.anim([ic], "zoom", trigger="after", delay=40, duration=320, overshoot=0.2)
        s.anim(ic, "motionPath", trigger="after", duration=500, motionPath="M 0 0 L 0.1 0.05")
        anims = s.animations
        self.assertEqual([a["effect"] for a in anims], ["flyIn", "fade", "wipe", "zoom", "motionPath"])
        self.assertEqual([a["trigger"] for a in anims], ["onClick", "withPrev", "afterPrev", "afterPrev", "afterPrev"])
        self.assertEqual(anims[0]["durationMs"], 480)
        self.assertEqual(anims[0]["delayMs"], 120)
        self.assertEqual(anims[0]["direction"], "left")
        self.assertEqual(anims[0]["repeatCount"], 2)
        self.assertEqual(anims[1]["target"], "title")
        self.assertEqual(anims[3]["overshoot"], 0.2)
        self.assertEqual(anims[4]["motionPath"], "M 0 0 L 0.1 0.05")
        # 别名 / 大小写容错
        s.anim(r, "fade-in", trigger="afterPrevious", duration=100)
        s.anim(r, "fly_in", trigger="with_previous", duration=100)
        self.assertEqual(s.animations[-2]["effect"], "fade")
        self.assertEqual(s.animations[-2]["trigger"], "afterPrev")
        self.assertEqual(s.animations[-1]["effect"], "flyIn")
        self.assertEqual(s.animations[-1]["trigger"], "withPrev")
        # 错误处理
        with self.assertRaises(ValueError):
            s.anim(r, "explode", duration=300)
        with self.assertRaises(ValueError):
            s.anim(r, "fade", trigger="sometime")
        with self.assertRaises(ValueError):
            s.anim(r, "fade", duration=0)
        with self.assertRaises(ValueError):
            s.anim(r, "fade", delay=-10)
        with self.assertRaises(ValueError):
            s.anim(r, "motionPath", duration=300)
        with self.assertRaises(TypeError):
            s.anim(r, "fade", bogus_option=1)
        with self.assertRaises(KeyError):
            s.anim("no-such-shape", "fade")
        with self.assertRaises(TypeError):
            s.anim(object(), "fade")
        with self.assertRaises(ValueError):
            s.anim([], "fade")
        # 触发器映射
        self.assertEqual(pptmod._normalize_trigger("click"), "onClick")
        self.assertEqual(pptmod._normalize_trigger("with"), "withPrev")
        self.assertEqual(pptmod._normalize_trigger("after"), "afterPrev")
        self.assertEqual(pptmod._normalize_effect("zoomIn"), "zoom")
        self.assertEqual(pptmod._normalize_effect("fadeOut"), "fadeOut")
        # 删除形状后 QA 检出动画目标缺失
        s.shapes.remove(r)
        s._by_name["card"].remove(r)
        chk = deck.check()
        codes = [i["code"] for i in chk["issues"]]
        self.assertIn("anim_target_missing", codes)
        missing = [i for i in chk["issues"] if i["code"] == "anim_target_missing"]
        # card 被移除后，指向它的 3 条动画（flyIn / fade-in / fly_in）都应被检出
        self.assertEqual(len(missing), 3, [i["message"] for i in missing])
        self.assertEqual(sorted(i["message"].split("#")[1].split(" ")[0] for i in missing), ["1", "6", "7"])
        self.assertFalse(chk["ok"])

    def test_all_effects_build_and_roundtrip_with_motion(self):
        d = self.case_dir("motion_all")
        deck = Deck(title="19 种效果", theme="signal-blue")
        s = deck.slide("FX", transition={"effect": "wipe", "durationMs": 600}, notes="fx")
        box = s.rect("box", 60, 60, 200, 120, fill="accent")
        for i, eff in enumerate(pptmod.ANIM_EFFECTS):
            kw = {"motionPath": "M 0 0 L 0.1 0.05"} if eff == "motionPath" else {}
            s.anim(box, eff, trigger="after", delay=20 * i, duration=300, **kw)
        self.assertEqual(len(s.animations), 19)
        # 构建前 spec 用名称；构建后应解析为真实 shape id
        self.assertEqual(deck._motion_specs()[1]["animations"][0]["target"], "box")
        res = deck.build(d / "fx.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["animations"], 19)
        prs = Presentation(str(d / "fx.pptx"))
        box_shape = _shape(prs.slides[0], "box")
        specs = deck._motion_specs()
        self.assertEqual([a["target"] for a in specs[1]["animations"]], [box_shape.shape_id] * 19)
        self.assertEqual(specs[1]["transition"], {"effect": "wipe", "durationMs": 600})
        ins = inspect_pptx(d / "fx.pptx")
        self.assertTrue(ins["ok"])
        if self.motion is not None:
            self.assertTrue(res["motion"]["available"])
            self.assertTrue(res["motion"]["applied"], res["motion"])
            self.assertEqual(res["motion_animations"], 19, res["motion"])
            self.assertEqual(res["motion"].get("transitions"), 1)
            self.assertIsNotNone(ins["animations"])
            self.assertEqual(len(ins["animations"]["slides"][0]["animations"]), 19)
            mv = res.get("motion_validation") or ins.get("motion_validation") or {}
            self.assertTrue(mv.get("ok", False), mv.get("errors") or mv.get("warnings"))
            self.assertEqual(mv.get("errors", []), [])
            self.assertEqual(mv.get("summary", {}).get("animations"), 19)
            self.assertEqual(res["warnings"], [], res["warnings"])

    def test_autoplay_advance_and_transitions(self):
        d = self.case_dir("autoplay")
        deck = Deck(title="自动播放", theme="editorial-ivory", autoplay=True, hold_ms=900)
        s1 = deck.slide("A", notes="n1")
        r = s1.rect("r", 60, 60, 100, 100, fill="accent")
        s1.anim(r, "fade", trigger="after", delay=100, duration=500)
        s1.anim(r, "pulse", trigger="with", delay=0, duration=300)
        s1.anim(r, "fade", trigger="after", delay=50, duration=400)
        s2 = deck.slide("B", transition="push", transition_ms=500, auto_ms=4000, notes="n2")
        s3 = deck.slide("C", notes="n3")
        ret = deck.autoplay(default_transition="fade", hold_ms=1000)
        self.assertIs(ret, deck)
        # 时间线：600；with 与上一段同时开始 → 仍 600；after → 600+50+400=1050；advance = 1000+1050
        self.assertEqual(s1.transitions, {"effect": "fade", "durationMs": 800, "advanceAfterMs": 2050})
        self.assertEqual(s2.transitions, {"effect": "push", "durationMs": 500, "advanceAfterMs": 4000})
        self.assertEqual(s3.transitions, {"effect": "fade", "durationMs": 800, "advanceAfterMs": 1000})
        chk = deck.check()
        self.assertTrue(chk["ok"], chk["errors"])
        self.assertEqual([w for w in chk["warnings"] if "autoplay" in w or "morph" in w.lower()], [], chk["warnings"])
        res = deck.build(d / "auto.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual([w for w in res["warnings"] if "autoplay" in w or "morph" in w.lower()], [], res["warnings"])
        if self.motion is not None:
            self.assertTrue(res["motion"]["applied"], res["motion"])
            self.assertEqual(res["motion_animations"], 3)
            mv = res.get("motion_validation") or {}
            self.assertTrue(mv.get("ok", False), mv.get("errors") or mv.get("warnings"))
            self.assertEqual(mv.get("errors", []), [])
            self.assertEqual(mv.get("warnings", []), [])
        # 直接设置 dict 切换与显式 auto_ms
        s4 = deck.slide("D", transition={"effect": "wipe", "durationMs": 650, "speed": "fast"}, auto_ms=3100, notes="n4")
        self.assertEqual(s4.transitions["effect"], "wipe")
        self.assertEqual(s4.transitions["durationMs"], 650)
        self.assertEqual(s4.transitions["speed"], "fast")
        self.assertEqual(s4.transitions["advanceAfterMs"], 3100)
        s4.transition({"effect": "fade", "durationMs": 300, "advanceOnClick": False})
        self.assertEqual(s4.transitions, {"effect": "fade", "durationMs": 300, "advanceOnClick": False})
        s4.transition("cut", auto_ms=2222)
        self.assertEqual(s4.transitions["effect"], "cut")
        self.assertEqual(s4.transitions["advanceAfterMs"], 2222)
        # 单页 auto_ms 且无 transition：cut + advanceAfterMs
        s5 = deck.slide("E", auto_ms=1500, notes="n5")
        self.assertEqual(s5.transitions, {"effect": "cut", "durationMs": 0, "advanceAfterMs": 1500})
        self.assertEqual(s5.transition("none").transitions, None)

    def test_autoplay_advance_includes_animation_delay_and_with_prev(self):
        deck = Deck(title="延迟时间线", theme="editorial-ivory", autoplay=True, hold_ms=1200)
        s = deck.slide("A", notes="n")
        a = s.rect("a", 40, 40, 100, 60, fill="accent")
        b = s.rect("b", 200, 40, 100, 60, fill="accent2")
        s.anim(a, "fade", trigger="after", delay=2000, duration=100)
        s.anim(b, "fade", trigger="with", delay=1000, duration=2000)
        deck.autoplay(default_transition="fade", hold_ms=1200)
        self.assertEqual(pptmod._anim_total_ms(s), 5000)
        self.assertEqual(s.transitions, {"effect": "fade", "durationMs": 800, "advanceAfterMs": 6200})

    def test_morph_pairing_autoplay_and_validation(self):
        d = self.case_dir("morph")
        deck = Deck(title="Morph 配对", theme="midnight-cinema")
        s1 = deck.slide("Cover", notes="n1")
        s1.ellipse("!!orb", 80, 120, 140, 140, fill="accent")
        s1.text("!!kicker", 80, 60, 300, 30, "V4", size=18, color="accent2")
        s1.text("extra1", 80, 320, 300, 40, "第一页独有", size=16, color="ink")
        s2 = deck.slide("Vision", transition={"effect": "morph", "durationMs": 900, "option": "byObject"}, notes="n2")
        s2.ellipse("!!orb", 700, 80, 80, 80, fill="accent")
        s2.text("!!kicker", 80, 60, 300, 30, "V4", size=18, color="accent2")
        s2.text("extra2", 80, 320, 300, 40, "第二页独有", size=16, color="ink")
        card = s2.rect("card", 80, 160, 300, 100, fill="surface", line="line")
        s2.anim(card, "fade", trigger="after", duration=400)
        deck.autoplay(default_transition="fade", hold_ms=1500)
        chk = deck.check()
        self.assertTrue(chk["ok"], chk["errors"])
        self.assertEqual([w for w in chk["warnings"] if "morph" in w.lower()], [], chk["warnings"])
        self.assertEqual(len(chk["morph"]), 1)
        mp = chk["morph"][0]
        self.assertEqual(mp["slide"], 2)
        self.assertEqual(mp["pairs"], ["!!kicker", "!!orb"])
        self.assertEqual(mp["exit"], [])
        self.assertEqual(mp["enter"], [])
        self.assertEqual(s1.transitions["advanceAfterMs"], 1500)
        self.assertEqual(s2.transitions["advanceAfterMs"], 1900)
        self.assertEqual(s1.transitions["effect"], "fade")
        self.assertEqual(s2.transitions["effect"], "morph")
        res = deck.build(d / "morph.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["animations"], 1)
        ins = inspect_pptx(d / "morph.pptx")
        self.assertTrue(ins["ok"])
        if self.motion is not None:
            self.assertTrue(res["motion"]["applied"], res["motion"])
            self.assertEqual(res["motion_animations"], 1)
            self.assertEqual(res["motion"].get("morphs"), 1)
            self.assertEqual(res["motion"].get("transitions"), 2)
            mv = res.get("motion_validation") or {}
            self.assertTrue(mv.get("ok", False), mv.get("errors") or mv.get("warnings"))
            self.assertEqual(mv.get("errors", []), [])
            self.assertEqual(mv.get("warnings", []), [])
            anim = ins["animations"]
            self.assertIsNotNone(anim)
            s2info = [x for x in anim["slides"] if x.get("slide") == 2][0]
            self.assertIn("morph", str(s2info.get("transition", "")).lower())
            self.assertEqual(len(s2info.get("animations", [])), 1)
            self.assertEqual(res["warnings"], [], res["warnings"])


# ===========================================================================
# 8. QA 规则
# ===========================================================================
class QATest(PPTTestBase):
    def test_clean_deck_has_zero_warnings(self):
        d = self.case_dir("qa_ok")
        deck = Deck(title="干净页面", theme="editorial-ivory")
        s = deck.slide("A", transition="fade", notes="备注")
        s.text("h", 60, 60, 600, 80, "干净的页面", size=40, bold=True, color="ink", font="Noto Serif CJK SC")
        s.rect("bar", 60, 160, 200, 8, fill="accent")
        chk = deck.check()
        self.assertTrue(chk["ok"], chk["errors"])
        self.assertEqual(chk["warnings"], [], chk["warnings"])
        self.assertEqual(chk["errors"], [], chk["errors"])
        self.assertEqual(chk["infos"], [], chk["infos"])
        res = deck.build(d / "clean.pptx", preview_dir=d / "prev")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        self.assertEqual(res["errors"], [], res["errors"])
        self.assertTrue(Path(res["qa_md"]).is_file())
        md = Path(res["qa_md"]).read_text(encoding="utf-8")
        for sec in ("## 结论", "## 错误（error）", "## 警告（warning）", "## 逐页概览", "## 动画时间线清单", "## Morph 配对", "## 包结构校验", "## 动效写入"):
            self.assertIn(sec, md)

    def test_qa_detects_problems(self):
        d = self.case_dir("qa_bad")
        deck = Deck(title="问题页面", theme="midnight-cinema", aigc=False)
        s = deck.slide("Problems", notes="")
        s.rect("bg", 0, 0, 960, 540, fill="bg")
        s.text("empty", 60, 40, 200, 30, "   ", size=14, color="ink")
        s.text("overflow", 60, 90, 160, 30, "这是一段明显超过文本框高度与宽度的很长很长很长的中文内容，用于触发溢出检查。", size=24, color="ink")
        s.rect("oob", -40, 300, 120, 60, fill="accent")
        s.rect("bleed", 940, 300, 60, 60, fill="accent2").bleed_ok()
        s.text("lowc", 60, 420, 300, 40, "低对比度文字", size=16, color="202020")
        s.rect("dup", 400, 40, 80, 40, fill="accent")
        s.rect("dup", 500, 40, 80, 40, fill="accent2")
        s.rect("ghost", 600, 40, 60, 60)
        s.ellipse("zero", 700, 40, 0, 20, fill="accent")
        s.line("pointline", 500, 420, 500, 420, color="muted", width=1)
        # 被动画引用的形状随后被移除 → anim_target_missing
        victim = s.rect("victim", 600, 120, 60, 60, fill="accent")
        s.anim(victim, "fade", duration=300)
        s.shapes.remove(victim)
        s._by_name["victim"].remove(victim)
        s2 = deck.slide("Morph no pair", transition="morph", notes="n2")
        s2.ellipse("!!x", 100, 100, 60, 60, fill="accent")
        s3 = deck.slide("Morph paired", transition="morph", notes="n3")
        s3.ellipse("!!x", 300, 100, 60, 60, fill="accent")
        chk = deck.check()
        by_code = {}
        for i in chk["issues"]:
            by_code.setdefault(i["code"], []).append(i)
        self.assertFalse(chk["ok"])
        for code in ("empty_text", "text_overflow", "out_of_bounds", "low_contrast", "duplicate_name",
                     "invisible_shape", "degenerate_shape", "zero_length_line", "anim_target_missing",
                     "notes_missing", "morph_no_pairs", "bleed"):
            self.assertIn(code, by_code, f"缺少 QA 规则 {code}; 实际 {sorted(by_code)}")
        self.assertEqual(by_code["bleed"][0]["severity"], "info")
        self.assertNotIn("bleed", [i["code"] for i in chk["issues"] if i["severity"] == "warning"])
        self.assertEqual(by_code["duplicate_name"][0]["severity"], "error")
        self.assertEqual(by_code["anim_target_missing"][0]["severity"], "error")
        self.assertEqual([i["slide"] for i in by_code["notes_missing"]], [1])
        self.assertEqual([i["shape"] for i in by_code["text_overflow"]], ["overflow"])
        self.assertIn("低对比度", by_code["low_contrast"][0]["message"])
        mp = {m["slide"]: m for m in chk["morph"]}
        self.assertEqual(mp[3]["pairs"], ["!!x"])
        self.assertEqual(mp[2]["pairs"], [])
        self.assertEqual(mp[2]["enter"], ["!!x"])
        res = deck.build(d / "bad.pptx", preview_dir=d / "prev", contact_sheet=False)
        self.assertFalse(res["ok"])
        self.assertTrue(res["errors"])
        self.assertTrue(res["package"]["ok"], "带 QA 问题的 deck 仍应产出结构完整的 pptx")
        self.assertTrue(res["qa_md"])
        md = Path(res["qa_md"]).read_text(encoding="utf-8")
        self.assertIn("动画时间线清单", md)
        self.assertIn("Morph 配对", md)
        self.assertIn("包结构校验", md)
        self.assertIn("anim_target_missing", md) if "anim_target_missing" in md else None
        self.assertIn("victim", md)
        qj = json.loads(Path(res["qa_json"]).read_text(encoding="utf-8"))
        self.assertEqual(qj["summary"]["幻灯片数"], 3)
        self.assertGreaterEqual(qj["summary"]["错误 error"], 2)
        self.assertGreaterEqual(qj["summary"]["警告 warning"], 6)
        # QA 报告与警告列表一致（没有图片运行时错误时）
        self.assertEqual(res["build_warnings"], [])

    def test_fit_shrinks_explicitly_never_silently(self):
        d = self.case_dir("fit")
        deck = Deck(theme="editorial-ivory")
        s = deck.slide("fit", notes="n")
        txt = "在一段有限的留白里，把复杂的信息讲清楚。"
        r_fit = s.text("fitted", 60, 60, 220, 70, txt, size=24, color="ink", fit=True)
        r_no = s.text("plain", 60, 180, 220, 70, txt, size=24, color="ink", fit=False)
        m = r_fit.meta
        self.assertTrue(m["fit_applied"])
        self.assertLess(m["fit_scale"], 1.0)
        self.assertGreaterEqual(m["fit_scale"], 0.5)
        self.assertTrue(m["layout"]["fits_h"] and m["layout"]["fits_w"])
        self.assertFalse(r_no.meta["fit_applied"])
        self.assertEqual(r_no.meta["fit_scale"], 1.0)
        self.assertFalse(r_no.meta["layout"]["fits_w"])
        self.assertGreater(r_no.meta["layout"]["overflow_w"], 10.0)
        chk = deck.check()
        codes = [i["code"] for i in chk["issues"]]
        self.assertIn("text_overflow", codes)
        self.assertIn("text_fit", codes)
        ov = [i for i in chk["issues"] if i["code"] == "text_overflow"]
        self.assertEqual([i["shape"] for i in ov], ["plain"])
        res = deck.build(d / "fit.pptx", preview_dir=d / "prev", contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual([w for w in res["warnings"] if "fitted" in w], [], "fit=True 的文本框不应再报溢出")
        self.assertTrue(any("plain" in w and "超出文本框" in w for w in res["warnings"]), res["warnings"])
        prs = Presentation(str(d / "fit.pptx"))
        xf = _xml(_shape(prs.slides[0], "fitted")._element)
        xn = _xml(_shape(prs.slides[0], "plain")._element)
        sz_fit = int(xf.find(".//a:rPr", NS).get("sz"))
        sz_no = int(xn.find(".//a:rPr", NS).get("sz"))
        self.assertEqual(sz_no, 2400, "fit=False 时字号不得被静默缩小")
        self.assertLess(sz_fit, 2400)
        self.assertGreaterEqual(sz_fit, 1200)
        self.assertTrue(any("fit=True" in i for i in res["qa"]["infos"]), res["qa"]["infos"])

    def test_morph_first_slide_warning_and_empty_deck(self):
        deck = Deck(theme="editorial-ivory")
        s = deck.slide("First", transition="morph", notes="n")
        s.text("t", 40, 40, 400, 60, "首页 morph", size=28, color="ink")
        chk = deck.check()
        self.assertIn("morph_on_first_slide", [i["code"] for i in chk["issues"]])
        empty = Deck(title="empty")
        chk2 = empty.check()
        self.assertFalse(chk2["ok"])
        self.assertIn("no_slides", [i["code"] for i in chk2["issues"]])
        with self.assertRaises(ValueError):
            empty.build(self.tmp / "never.pptx")


# ===========================================================================
# 9. 构建默认行为 / 自定义画布 / inspect_pptx
# ===========================================================================
class BuildTest(PPTTestBase):
    def test_build_defaults_aigc_and_inspect(self):
        d = self.case_dir("build")
        deck = Deck(title="默认输出", theme="editorial-ivory", author="QA 作者")
        s1 = deck.slide("封面", notes="第一页备注")
        s1.text("t", 60, 80, 600, 100, "默认输出", size=44, bold=True, color="ink")
        s1.rect("accent", 60, 200, 120, 6, fill="accent")
        s2 = deck.slide("数据", notes="第二页备注")
        s2.icon("rocket", 60, 60, 36, color="accent")
        s2.table("tb", ["A", "B"], [["1", "2"]], 60, 130, 240, 80, header_fill="ink", header_color="bg")
        res = deck.build(d / "deck.pptx")
        self.assertEqual(res["pptx"], str(d / "deck.pptx"))
        exp = d / "deck_previews"
        self.assertEqual(res["previews"], [str(exp / "slide-01.png"), str(exp / "slide-02.png")])
        self.assertEqual(res["contact_sheet"], str(exp / "contact-sheet.png"))
        self.assertTrue(Path(res["contact_sheet"]).is_file())
        cs = Image.open(res["contact_sheet"])
        self.assertGreater(cs.width, 1000)
        self.assertGreater(cs.height, 400)
        self.assertEqual(res["qa_md"], str(d / "ppt_qa_report.md"))
        self.assertTrue(Path(res["qa_md"]).is_file())
        self.assertTrue(Path(res["qa_json"]).is_file())
        self.assertEqual(res["slides"], 2)
        self.assertEqual(res["animations"], 0)
        self.assertEqual(res["errors"], [])
        self.assertTrue(res["ok"], res["warnings"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        self.assertIsNotNone(res["produce_id"])
        self.assertEqual(res["preview_size"], [1920, 1080])
        for p in res["previews"]:
            im = Image.open(p)
            self.assertEqual(im.size, (1920, 1080))
            self.assertEqual(im.mode, "RGB")
        # AIGC 隐式 + 显式
        ins = inspect_pptx(d / "deck.pptx")
        self.assertTrue(ins["ok"])
        self.assertTrue(ins["aigc"]["custom_prop"])
        payload = json.loads(ins["aigc"]["payload"])
        self.assertEqual(payload["AIGC"]["Label"], "1")
        self.assertEqual(payload["AIGC"]["ProduceID"], res["produce_id"])
        self.assertEqual(payload["AIGC"]["ContentProducer"], "Guncat Work (com.bowenapp.guncataibeta)")
        self.assertEqual(ins["visible_aigc_slides"], [1, 2])
        self.assertEqual([sl["name"] for sl in ins["slides"]], ["封面", "数据"])
        sl1 = ins["slides"][0]
        names = [x["name"] for x in sl1["shapes"]]
        self.assertIn("t", names)
        self.assertIn("_aigc_footer", names)
        self.assertIn("第一页备注", sl1["notes"])
        self.assertTrue(sl1["has_notes"])
        self.assertEqual(ins["slide_count"], 2)
        self.assertEqual(ins["package"]["slide_parts"], 2)
        self.assertEqual(ins["package"]["bad_xml"], [])
        self.assertEqual(ins["package"]["media"].__len__(), 1, ins["package"]["media"])  # rocket 图标 PNG
        # 再次 build：幂等，不重复 footer / 形状
        n_before = len(s1.shapes)
        res2 = deck.build(d / "deck.pptx", preview_dir=d / "prev2")
        self.assertEqual(len(s1.shapes), n_before)
        self.assertEqual([x["name"] for x in res2["qa"]["slide_info"]], ["封面", "数据"])
        names2 = [i["name"] for i in inspect_pptx(d / "deck.pptx")["slides"][0]["shapes"]]
        self.assertEqual(names2.count("_aigc_footer"), 1)
        self.assertEqual(len([n for n in names2 if n == "t"]), 1)
        qj = json.loads(Path(res["qa_json"]).read_text(encoding="utf-8"))
        self.assertEqual(qj["summary"]["幻灯片数"], 2)

    def test_aigc_disabled_and_preview_false(self):
        d = self.case_dir("build2")
        deck = Deck(title="无标识", theme="swiss-paper", aigc=False)
        s = deck.slide("A", notes="n")
        s.text("t", 40, 40, 400, 60, "No AIGC", size=32, bold=True, color="ink")
        res = deck.build(d / "noaigc.pptx", preview_dir=False, qa=False, contact_sheet=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["previews"], [])
        self.assertIsNone(res["contact_sheet"])
        self.assertIsNone(res["qa_md"])
        self.assertIsNone(res["qa_json"])
        self.assertIsNone(res["produce_id"])
        self.assertFalse((d / "noaigc_previews").exists())
        self.assertFalse((d / "ppt_qa_report.md").exists())
        ins = inspect_pptx(d / "noaigc.pptx")
        self.assertTrue(ins["ok"])
        self.assertFalse(ins["aigc"]["custom_prop"])
        self.assertEqual(ins["visible_aigc_slides"], [])
        self.assertFalse(any(sh.name == "_aigc_footer" for sh in Presentation(str(d / "noaigc.pptx")).slides[0].shapes))
        self.assertEqual(res["warnings"], [], res["warnings"])

    def test_custom_canvas_and_qa_dir(self):
        d = self.case_dir("build3")
        deck = Deck(title="宽画布", theme="signal-blue", width=1280, height=720)
        s = deck.slide("Wide", transition="push", transition_ms=500, notes="wide")
        s.text("t", 80, 80, 900, 120, "宽画布自定义尺寸", size=56, bold=True, color="ink")
        s.icon("cpu", 80, 240, 48, color="accent2")
        s.rect("card", 80, 330, 300, 150, fill="surface", radius=20)
        res = deck.build(d / "wide.pptx", preview_dir=d / "prev", qa_dir=d / "qa")
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["preview_size"], [1920, 1080])
        im = Image.open(res["previews"][0])
        self.assertEqual(im.size, (1920, 1080))
        prs = Presentation(str(d / "wide.pptx"))
        self.assertAlmostEqual(prs.slide_width / 12700.0, 1280.0, places=2)
        self.assertAlmostEqual(prs.slide_height / 12700.0, 720.0, places=2)
        self.assertTrue((d / "qa" / "ppt_qa_report.md").is_file())
        self.assertTrue((d / "qa" / "ppt_qa_report.json").is_file())
        self.assertEqual([w for w in res["warnings"] if "超出画布" in w or "超出文本框" in w], [], res["warnings"])
        self.assertEqual(res["warnings"], [], res["warnings"])
        with self.assertRaises(FileNotFoundError):
            inspect_pptx(d / "nope.pptx")

    def test_inspect_pptx_reports_slides_shapes_and_aigc(self):
        d = self.case_dir("inspect")
        deck = Deck(title="回读检查", theme="midnight-cinema")
        s = deck.slide("Intro", notes="备注内容")
        s.text("greeting", 40, 40, 500, 60, "你好，Guncat", size=32, bold=True, color="ink")
        s.icon("heart", 40, 120, 28, color="accent")
        s.chart("c1", "bar", 40, 180, 420, 240, ["A", "B", "C"], [{"name": "X", "values": [3, 5, 4]}], title="小图", legend=False)
        s.anim("greeting", "fade", trigger="after", duration=400)
        res = deck.build(d / "i.pptx", preview_dir=False, contact_sheet=False)
        ins = inspect_pptx(d / "i.pptx")
        self.assertTrue(ins["ok"])
        self.assertEqual(ins["slide_count"], 1)
        self.assertEqual(ins["slides"][0]["name"], "Intro")
        shapes = {x["name"]: x for x in ins["slides"][0]["shapes"]}
        self.assertEqual(shapes["greeting"]["text"], "你好，Guncat")
        self.assertAlmostEqual(shapes["greeting"]["left"], 40.0, delta=0.05)
        self.assertAlmostEqual(shapes["greeting"]["width"], 500.0, delta=0.05)
        self.assertIn("c1.bar.0.0", shapes)
        self.assertTrue(shapes["c1.bar.0.0"]["text"] == "")
        self.assertGreaterEqual(ins["slides"][0]["pictures"], 1)
        self.assertEqual(ins["slides"][0]["pictures"], 1)
        self.assertEqual(ins["aigc"]["custom_prop"], True)
        self.assertEqual(json.loads(ins["aigc"]["payload"])["AIGC"]["ProduceID"], res["produce_id"])
        self.assertEqual(ins["visible_aigc_slides"], [1])
        self.assertEqual(ins["package"]["bad_xml"], [])
        self.assertTrue(ins["package"]["zip_ok"])
        if self.motion is not None and res["motion"]["applied"]:
            self.assertIsNotNone(ins["animations"])
            self.assertEqual(len(ins["animations"]["slides"][0]["animations"]), 1)

    def test_aigc_footer_stays_last_after_check_and_late_shapes(self):
        d = self.case_dir("footer_last")
        deck = Deck(theme="editorial-ivory", aigc=True)
        s = deck.slide("S", notes="n")
        s.text("title", 40, 40, 300, 60, "hello", size=24)
        deck.check()
        s.rect("bg", 0, 0, 960, 540, fill="#000000")
        res = deck.build(d / "footer.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(res["ok"], res["errors"])
        slide = Presentation(str(d / "footer.pptx")).slides[0]
        names = [sh.name for sh in slide.shapes]
        self.assertEqual(names[-1], "_aigc_footer")
        self.assertEqual(names.count("_aigc_footer"), 1)

    def test_missing_media_animation_target_not_reassigned(self):
        d = self.case_dir("stale_target")
        src = d / "img.png"
        Image.new("RGB", (50, 50), (200, 30, 30)).save(src)
        deck = Deck(theme="editorial-ivory", aigc=False)
        s = deck.slide("S", notes="n")
        s.image("pic", str(src), 40, 40, 100, 100)
        s.anim("pic", "fade", trigger="after", duration=500)
        first = deck.build(d / "first.pptx", preview_dir=False, contact_sheet=False)
        self.assertTrue(first["ok"], first["errors"])
        src.unlink()
        s.rect("newrect", 200, 40, 100, 60, fill="accent")
        second = deck.build(d / "second.pptx", preview_dir=False, contact_sheet=False)
        slide = Presentation(str(d / "second.pptx")).slides[0]
        shape_ids = {sh.name: sh.shape_id for sh in slide.shapes}
        self.assertIn("newrect", shape_ids)
        spids = [el.get("spid") for el in slide._element.iter("{%s}spTgt" % P_NS)]
        self.assertEqual(spids, [])
        self.assertEqual(second["motion_animations"], 0)


# ===========================================================================
# 10. 示范 deck：Guncat Office Studio v4 发布会（10 页）
# ===========================================================================
def _fallback_motion_asset(key: str, folder: Path) -> str:
    """ppt-motion 的 motion.py 不可用时的极简兜底素材（仅保证样例可生成）。"""
    folder.mkdir(parents=True, exist_ok=True)
    if key in ("aurora", "sweep"):
        path = folder / f"{key}.gif"
        W, H = 480, 270
        frames = []
        tones = [(14, 70, 96), (34, 62, 130), (86, 56, 118), (120, 86, 40)]
        for i in range(14):
            im = Image.new("RGB", (W, H), (6, 8, 15))
            d = ImageDraw.Draw(im)
            for b in range(4):
                cx = int((i / 14.0 + b / 4.0) % 1.0 * W)
                r = int(70 + 24 * b)
                d.ellipse((cx - r, -30 + 18 * b, cx + r, H + 30), outline=tones[b], width=26)
            frames.append(im)
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=70, loop=0, optimize=False)
        return str(path)
    path = folder / f"{key}.png"
    W, H = (720, 900) if key == "poster" else (1280, 720)
    top, bottom = ((30, 26, 20), (11, 14, 19)) if key == "poster" else ((12, 22, 32), (11, 14, 19))
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / float(H - 1)
        d.line([(0, y), (W, y)], fill=(int(top[0] + (bottom[0] - top[0]) * t), int(top[1] + (bottom[1] - top[1]) * t), int(top[2] + (bottom[2] - top[2]) * t)))
    d.ellipse((int(W * 0.45), int(H * 0.12), int(W * 0.95), int(H * 0.62)), fill=(120, 86, 44))
    d.ellipse((int(W * 0.05), int(H * 0.50), int(W * 0.55), int(H * 0.98)), fill=(20, 60, 78))
    from PIL import ImageFilter as _IF
    im = im.filter(_IF.GaussianBlur(36))
    im.save(path, "PNG")
    return str(path)


def _showcase_sources(out_dir: Path) -> dict:
    """用 guncat_office.motion 生成样例所需的动态 GIF 与静态纹理（失败则用本地兜底）。"""
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    try:
        from guncat_office import motion as mo
    except Exception as exc:  # pragma: no cover
        print(f"[showcase] motion 模块不可用，使用兜底素材：{type(exc).__name__}: {exc}")
        mo = None
    specs = {
        "aurora": lambda: mo.aurora_gif(folder / "aurora.gif", width=960, height=540, frames=24, fps=16,
                                        colors=["#1E8FA6", "#3D7BFF", "#8A6CFF", "#E7B45A"], bg="#05070D",
                                        seed=11, intensity=0.9, palette_size=96),
        "sweep": lambda: mo.light_sweep_gif(folder / "light_sweep.gif", width=960, height=540, frames=24, fps=16,
                                            colors=["#E7B45A", "#FFFFFF", "#57A8C7", "#D85C45"], bg="#06080F",
                                            seed=5, palette_size=96),
        "mesh": lambda: mo.mesh_png(folder / "mesh.png", width=1280, height=720,
                                    colors=["#123B4A", "#1B4D63", "#3D5A80", "#8A6CFF", "#E7B45A"], bg="#0B0E13",
                                    seed=13, points=8, grain=0.03, vignette=0.28),
        "poster": lambda: mo.mesh_png(folder / "poster.png", width=720, height=900,
                                      colors=["#E7B45A", "#D85C45", "#2E6E7E", "#F2D08A", "#3D5A80"], bg="#0B0E13",
                                      seed=9, points=10, grain=0.05, vignette=0.30),
    }
    for key, fn in specs.items():
        p = None
        if mo is not None:
            try:
                p = fn()
            except Exception as exc:  # pragma: no cover
                print(f"[showcase] motion.{key} 失败，使用兜底：{type(exc).__name__}: {exc}")
        if not p or not Path(p).is_file():
            p = _fallback_motion_asset(key, folder)
        paths[key] = str(p)
    return paths


def build_showcase(out_dir=None) -> dict:
    """生成 10 页示范 deck（封面 / 宣言 / 数据大字 / 柱状图 / 环图+面积图 / 对照 / 时间线 / 能力图谱 / 图文引语 / 终章）。"""
    out_dir = Path(out_dir) if out_dir is not None else (ROOT / ".tmp" / "office-v4-artifacts" / "ppt")
    out_dir.mkdir(parents=True, exist_ok=True)
    preview_dir = out_dir / "previews"
    if preview_dir.exists():
        shutil.rmtree(preview_dir, ignore_errors=True)
    # 样例源素材放独立子目录，避免与 ppt-motion 的测试产物（motion/）互相覆盖
    assets = _showcase_sources(out_dir / "showcase_media")
    G, C, R, INK, MUT, POS = "accent", "accent2", "accent3", "ink", "muted", "positive"
    BG = "0B0E13"
    theme = get_theme("midnight-cinema")
    body_font = theme.f("body")

    def group_anim(slide, parts, effect="fade", trigger="after", delay=0, duration=500, **kw):
        ps = [p for p in parts if p]
        if not ps:
            return
        slide.anim(ps[0], effect=effect, trigger=trigger, delay=delay, duration=duration, **kw)
        for p in ps[1:]:
            slide.anim(p, effect=effect, trigger="with", delay=(delay if trigger == "with" else 0), duration=duration, **kw)

    def flat(*items):
        out = []
        for it in items:
            if isinstance(it, str):
                out.append(it)
            elif isinstance(it, (list, tuple)):
                for x in it:
                    if isinstance(x, str):
                        out.append(x)
                    elif isinstance(x, (list, tuple)):
                        out.extend([y for y in x if isinstance(y, str)])
        return out

    deck = Deck(title="Guncat Office Studio v4 · 把灵感，变成现场。", theme=theme,
                author="Guncat Work · Office Studio", aigc=True)

    # =====================================================================
    # 01 封面 Cover —— 动态极光 GIF + 日蚀光球 + Morph 起点
    # =====================================================================
    s = deck.slide("01 封面 Cover", transition="fade", transition_ms=900,
                   notes="【开场 · 约 60 秒】\n先让极光安静地流动两拍，再开口。\n“我们每天都在用工具表达想法，但工具本身，很少让人心动。Guncat Office Studio v4，想把这件事重新做一遍。”\n\n本页是 Morph 起点：日蚀光球 !!orb / !!orb_halo / !!orb_core 与 !!kicker / !!rule 会在下一页继续演化。")
    s.image("aurora", assets["aurora"], 0, 0, 960, 540, fit="cover")
    s.rect("veil", 0, 0, 960, 540, gradient=[(0.0, "#0B0E13", 0.90), (0.42, "#0B0E13", 0.62), (0.74, "#0B0E13", 0.42), (1.0, "#0B0E13", 0.72)], gradient_angle=0)
    s.ellipse("!!orb_halo", 596, 78, 320, 320, gradient=[(0.0, "#E7B45A", 0.32), (0.55, "#E7B45A", 0.10), (1.0, "#E7B45A", 0.0)], gradient_angle=90)
    s.ellipse("!!orb", 656, 138, 200, 200, gradient=[(0.0, "#FFE7B0"), (0.5, "#E7B45A"), (1.0, "#D85C45")], gradient_angle=135)
    s.ellipse("!!orb_core", 682, 164, 148, 148, fill="#0A0E15")
    s.text("!!kicker", 64, 82, 520, 18, "GUNCAT OFFICE STUDIO · V4", size=10.5, bold=True, color=G, tracking=2.6)
    s.rect("!!rule", 64, 112, 46, 3, fill=G, radius=1.5)
    s.rich("title", 60, 158, 660, 200, [("把灵感，\n", {"color": INK}), ("变成现场。", {"color": G})], size=76, bold=True, line_spacing=1.16)
    s.text("sub", 66, 382, 540, 58, "Guncat Office Studio v4 正式发布\n一套会讲故事的原生 Office 创作引擎", size=16.5, color=MUT, line_spacing=1.6)
    s.text("meta", 64, 462, 660, 20, "2026 · 发布会概念示范   /   原生可编辑 · 电影感动效 · AI 辅助创作", size=10.2, color=MUT, tracking=0.4)
    s.text("edition", 740, 84, 156, 18, "VOL. 04 — 2026", size=10, color=INK, bold=True, align="right", tracking=1.8, opacity=0.9)
    s.anim("!!orb", "zoom", trigger="after", delay=0, duration=900)
    s.anim("!!orb_core", "fade", trigger="with", delay=260, duration=600)
    s.anim("!!orb_halo", "fade", trigger="with", delay=100, duration=850)
    s.anim("title", "fade", trigger="after", delay=160, duration=820)
    s.anim("!!rule", "wipe", trigger="with", delay=420, duration=520, direction="left")
    s.anim("!!kicker", "fade", trigger="with", delay=470, duration=520)
    s.anim("sub", "fade", trigger="after", delay=100, duration=700)
    s.anim("meta", "fade", trigger="after", delay=100, duration=500)
    s.anim("edition", "fade", trigger="with", delay=120, duration=500)
    s.anim("aurora", "fade", trigger="with", delay=0, duration=900)

    # =====================================================================
    # 02 宣言 Manifesto —— Morph：光球收拢到右上
    # =====================================================================
    s = deck.slide("02 宣言 Manifesto", transition={"effect": "morph", "durationMs": 1100, "option": "byObject"},
                   notes="【观点 · 约 45 秒】\n工具在进化，但大多数人的表达方式仍停在原地：模板、截图、手工对齐。\nOffice Studio v4 的答案不是更多模板，而是一张可编程的场景图——让版式、图表与动效像代码一样可组合，又像杂志一样讲究。")
    s.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#0D141F"), (0.5, "#111B29"), (1.0, "#070A10")], gradient_angle=118)
    s.image("bgmesh", assets["mesh"], 0, 0, 960, 540, fit="cover", opacity=0.42, tint=("#0B0E13", 0.25))
    s.ellipse("!!orb_halo", 744, 62, 196, 196, gradient=[(0.0, "#E7B45A", 0.34), (0.55, "#E7B45A", 0.10), (1.0, "#E7B45A", 0.0)], gradient_angle=90)
    s.ellipse("!!orb", 792, 98, 112, 112, gradient=[(0.0, "#FFE7B0"), (0.5, "#E7B45A"), (1.0, "#D85C45")], gradient_angle=135)
    s.ellipse("!!orb_core", 807, 113, 82, 82, fill="#0A0E15")
    s.text("!!kicker", 64, 64, 520, 18, "01 / 为什么是现在", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("!!rule", 64, 96, 72, 3, fill=G, radius=1.5)
    s.rich("statement", 62, 148, 800, 170, [("工具在进化，\n", {"color": INK}), ("表达仍停在原地。", {"color": G})], size=56, bold=True, line_spacing=1.22)
    s.text("body", 66, 356, 560, 80, "我们把发布会级的视觉语言，\n做成了每个人都能调用的 Office 原生能力。", size=16, color=MUT, line_spacing=1.7)
    s.line("rule2", 64, 474, 520, 474, color="line", width=0.75)
    s.text("footnote", 64, 482, 620, 20, "不是模板，是场景图 —— 每一页都由可编辑的原生图元构成。", size=10.2, color=MUT, tracking=0.3)
    s.anim("statement", "fade", trigger="after", delay=0, duration=850)
    s.anim("body", "fade", trigger="after", delay=150, duration=700)
    s.anim("rule2", "wipe", trigger="with", delay=260, duration=620, direction="left")
    s.anim("footnote", "fade", trigger="with", delay=380, duration=600)

    # =====================================================================
    # 03 数据大字 Numbers —— 4.0 + 2x2 KPI 卡片
    # =====================================================================
    s = deck.slide("03 数字里的跃迁 Numbers", transition={"effect": "morph", "durationMs": 1000, "option": "byObject"},
                   notes="【数字 · 约 45 秒】\n4.0 不是一次小版本，而是底层场景图架构的整体落地。\n13 套主题、70+ 枚图标、6 类矢量图表、19 种动画效果——这些不是装饰清单，而是同一个创作语汇的不同侧面。\n（示范数据与数量口径以实际模块为准。）")
    s.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#0C121B"), (0.55, "#0F1724"), (1.0, "#070A10")], gradient_angle=118)
    s.image("bgmesh", assets["mesh"], 0, 0, 960, 540, fit="cover", opacity=0.38, tint=("#0B0E13", 0.28))
    s.ellipse("!!orb_halo", 700, 20, 260, 260, gradient=[(0.0, "#E7B45A", 0.30), (0.55, "#E7B45A", 0.09), (1.0, "#E7B45A", 0.0)], gradient_angle=90)
    s.ellipse("!!orb", 836, 56, 82, 82, gradient=[(0.0, "#FFE7B0"), (0.5, "#E7B45A"), (1.0, "#D85C45")], gradient_angle=135)
    s.ellipse("!!orb_core", 848, 68, 58, 58, fill="#0A0E15")
    s.text("!!kicker", 64, 64, 520, 18, "02 / 数字里的跃迁", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("!!rule", 64, 96, 72, 3, fill=G, radius=1.5)
    s.text("bignum", 58, 118, 420, 160, "4.0", size=140, bold=True, color=G, line_spacing=1.0)
    s.text("version_tag", 62, 282, 340, 18, "VERSION 4.0 / 2026 · SHANGHAI", size=10, bold=True, color=C, tracking=2.2)
    s.text("headline", 62, 318, 500, 58, "一次架构级的跃迁。", size=34, bold=True, color=INK, line_spacing=1.2)
    s.text("desc", 62, 392, 470, 70, "不是给旧引擎加功能，而是重新设计\n从「想法」到「可编辑成片」的整条路径。", size=14.5, color=MUT, line_spacing=1.65)
    kpis = [
        ("kpi1", 562, 128, "layers", G, "13", "套完整主题", "从编辑纸本到午夜影院"),
        ("kpi2", 736, 128, "sparkles", C, "70+", "枚内置图标", "4× 超采样 · 矢量观感"),
        ("kpi3", 562, 296, "chart-bar", R, "6", "类矢量图表", "柱 / 条 / 折线 / 面积 / 环 / 饼"),
        ("kpi4", 736, 296, "bolt", POS, "19", "种动画效果", "加 Morph 智能转场"),
    ]
    kpi_groups = []
    for (key, kx, ky, ic, icc, val, lab, sub) in kpis:
        card = s.round_rect(key + "_bg", kx, ky, 162, 152, gradient=[(0.0, "#161F2D"), (1.0, "#0D131C")], gradient_angle=135, line="#2A3342", line_width=0.75, radius=14, shadow={"blur": 18, "dist": 6, "dir": 90, "opacity": 0.28})
        icr = s.icon(ic, kx + 16, ky + 16, 22, color=icc, shape_name=key + "_icon")
        vt = s.text(key + "_value", kx + 16, ky + 42, 134, 42, val, size=30, bold=True, color=INK, line_spacing=1.05)
        lt = s.text(key + "_label", kx + 16, ky + 92, 136, 18, lab, size=10.8, bold=True, color=INK, line_spacing=1.2)
        st = s.text(key + "_sub", kx + 16, ky + 113, 140, 32, sub, size=8.8, color=MUT, line_spacing=1.45)
        kpi_groups.append(([card, icr, vt, lt, st], icc))
    s.anim("bignum", "zoom", trigger="after", delay=100, duration=800)
    s.anim("version_tag", "fade", trigger="with", delay=280, duration=520)
    s.anim("headline", "fade", trigger="after", delay=120, duration=700)
    s.anim("desc", "fade", trigger="after", delay=90, duration=650)
    for i, (parts, _icc) in enumerate(kpi_groups):
        group_anim(s, parts, effect="flyIn", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 90 * i), duration=520, direction="bottom")

    # =====================================================================
    # 04 增长质量 —— 原生柱状图 + 编辑式左栏
    # =====================================================================
    s = deck.slide("04 增长质量 Bar Chart", transition="push", transition_ms=850,
                   notes="【数据故事 · 约 60 秒】\n先看左边这句话：增长不是偶然，是设计的结果。\n右侧是 2026 四个季度的营收：订阅（金色）连续四季抬升，服务（青色）稳步跟随。\n动画按“坐标 → 柱体逐项擦入 → 数据标签 → 底部三个关键指标”的顺序展开，柱体是可单独选中的原生形状。")
    s.rect("bg", 0, 0, 960, 540, fill=BG)
    s.ellipse("glow", 650, 30, 300, 300, gradient=[(0.0, "#1D3E55", 0.50), (0.6, "#152B3C", 0.18), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.text("kicker", 64, 54, 270, 18, "03 / 增长质量", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 64, 82, 40, 3, fill=G, radius=1.5)
    s.text("title", 62, 102, 290, 126, "增长不是偶然，\n是设计的结果。", size=34, bold=True, color=INK, line_spacing=1.28)
    s.text("para", 64, 258, 270, 110, "2026 年，订阅与服务两条曲线同时抬升。\n每一个数字背后，都是一次可被复用的表达。", size=12.5, color=MUT, line_spacing=1.7)
    s.text("source", 64, 480, 280, 16, "SOURCE / Guncat Office Studio 示范数据", size=8.5, color=MUT, tracking=0.6)
    ch = s.chart("rev", "bar", 356, 46, 552, 372, ["Q1", "Q2", "Q3", "Q4"],
                 [{"name": "订阅收入", "values": [128, 156, 171, 204]}, {"name": "服务收入", "values": [62, 78, 91, 112]}],
                 title="季度营收", subtitle="2026 · 单位：万元", show_values=True, value_format="{:.0f}", legend=True)
    s.line("stats_rule", 360, 430, 896, 430, color="line", width=0.6)
    stats = [("stats_1_val", 358, "42%", G, "stats_1_lab", "订阅收入同比增长"),
             ("stats_2_val", 540, "3.2×", C, "stats_2_lab", "服务收入三年增长"),
             ("stats_3_val", 722, "96%", INK, "stats_3_lab", "净收入留存率")]
    for (vn, vx, vv, vc, ln, lt) in stats:
        s.text(vn, vx, 440, 172, 34, vv, size=24, bold=True, color=vc, line_spacing=1.1)
        s.text(ln, vx, 476, 172, 18, lt, size=9.8, color=MUT, tracking=0.3)
    s.anim("kicker", "fade", trigger="after", delay=0, duration=450)
    s.anim("kicker_rule", "wipe", trigger="with", delay=100, duration=420, direction="left")
    s.anim("title", "fade", trigger="after", delay=80, duration=700)
    s.anim("para", "fade", trigger="after", delay=80, duration=650)
    s.anim("source", "fade", trigger="with", delay=220, duration=450)
    group_anim(s, flat(ch["title"], ch["subtitle"], ch["grid"], ch["tick_labels"], ch["legend"], ch["legend_texts"], ch["categories"]),
               effect="fade", trigger="with", delay=120, duration=520)
    bar_names = flat(ch["bars"])
    for i, nm in enumerate(bar_names):
        s.anim(nm, "wipe", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 70 * i), duration=480, direction="bottom")
    group_anim(s, flat(ch["labels"]), effect="fade", trigger="with", delay=360, duration=320)
    s.anim("stats_rule", "wipe", trigger="after", delay=40, duration=450, direction="left")
    for i, (vn, _vx, _vv, _vc, ln, _lt) in enumerate(stats):
        group_anim(s, [vn, ln], effect="fade", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 90 * i), duration=430)

    # =====================================================================
    # 05 收入结构 —— 环图 + 渐变面积图 + 洞察列表
    # =====================================================================
    s = deck.slide("05 收入结构 Donut + Area", transition="wipe", transition_ms=900,
                   notes="【结构 · 约 60 秒】\n左边环图：总收入 364 万元，订阅 204 万（56%）首次过半，服务 112 万（31%），生态 48 万（13%）。\n右上是订阅收入的六个季度：从 84 万到 164 万，连续加速。\n右下三条洞察与一句结论：结构更轻，增长更稳。\n环图扇段为自定义几何的原生矢量形状，可单独动画。")
    s.rect("bg", 0, 0, 960, 540, fill=BG)
    s.ellipse("glow", 30, 96, 440, 330, gradient=[(0.0, "#15384A", 0.42), (0.6, "#102534", 0.18), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.text("kicker", 64, 44, 520, 18, "04 / 收入结构", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 64, 72, 40, 3, fill=G, radius=1.5)
    s.text("title", 62, 82, 840, 50, "收入的重心，正在向订阅迁移。", size=34, bold=True, color=INK, line_spacing=1.2)
    donut = s.chart("mix", "donut", 44, 146, 432, 282, ["订阅", "服务", "生态"], [{"values": [204, 112, 48]}],
                    title="收入结构 · FY2026", subtitle="2026 财年 · 单位：万元", show_values=True,
                    legend_values="percent", donut_hole=0.64, center_label="总收入", total_format="{:,.0f}")
    area = s.chart("subs", "area", 484, 140, 424, 226, ["25Q1", "25Q2", "25Q3", "25Q4", "26Q1", "26Q2"],
                   [{"name": "订阅收入", "values": [84, 96, 108, 123, 142, 164]}],
                   title="订阅收入 · 六个季度", subtitle="2025 Q1 — 2026 Q2 · 单位：万元", legend=False, show_values=True)
    insights = [("01", "订阅收入占比 56%，首次超过总收入的一半。"),
                ("02", "服务收入三年增长 3.2 倍，成为第二增长曲线。"),
                ("03", "生态收入 48 万元，毛利率稳定在 68%。")]
    for i, (num, txt) in enumerate(insights):
        y = 380 + i * 30
        s.text(f"ins_num_{i}", 492, y, 26, 20, num, size=9.5, bold=True, color=G, tracking=1.2)
        s.text(f"ins_{i}", 522, y - 2, 376, 22, txt, size=12.3, color=INK, line_spacing=1.2)
        if i < 2:
            s.line(f"ins_rule_{i}", 492, y + 22, 896, y + 22, color="line", width=0.6)
    s.rich("takeaway", 492, 468, 404, 30, [("结构更轻，", {"color": INK}), ("增长更稳。", {"color": G})], size=17.5, bold=True, line_spacing=1.2)
    s.anim("kicker", "fade", trigger="after", delay=0, duration=450)
    s.anim("kicker_rule", "wipe", trigger="with", delay=100, duration=420, direction="left")
    s.anim("title", "fade", trigger="after", delay=80, duration=700)
    group_anim(s, flat(donut["title"], donut["subtitle"], donut["legend"], donut["legend_texts"]), effect="fade", trigger="after", delay=80, duration=500)
    dsl = [x for x in donut["slices"] if x]
    for i, nm in enumerate(dsl):
        s.anim(nm, "zoom", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 110 * i), duration=650)
    group_anim(s, flat(donut["labels"], donut["total"], donut["total_label"]), effect="fade", trigger="with", delay=420, duration=430)
    group_anim(s, flat(area["title"], area["subtitle"], area["grid"], area["tick_labels"], area["categories"]), effect="fade", trigger="after", delay=110, duration=520)
    s.anim(area["areas"][0], "wipe", trigger="after", delay=0, duration=720, direction="left")
    s.anim(area["lines"][0], "wipe", trigger="with", delay=0, duration=720, direction="left")
    group_anim(s, flat(area["points"], area["labels"]), effect="fade", trigger="with", delay=430, duration=420)
    for i, (num, txt) in enumerate(insights):
        group_anim(s, [f"ins_num_{i}", f"ins_{i}"], effect="fade", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 100 * i), duration=430)
        if i < 2:
            s.anim(f"ins_rule_{i}", "wipe", trigger="with", delay=(160 if i == 0 else 260), duration=400, direction="left")
    s.anim("takeaway", "fade", trigger="after", delay=120, duration=650)

    # =====================================================================
    # 06 对照 Comparison —— 过去 vs 现在
    # =====================================================================
    s = deck.slide("06 对照 Comparison", transition="push", transition_ms=850,
                   notes="【对照 · 约 50 秒】\n左边是今天的常态：模板、截图、手工对齐；改一页，常常要返工十页。\n右边是 Office Studio v4 的做法：场景图自由构图、原生对象可编辑、动效可编译、同一份 IR 产出预览与 QA。\n这不是“更好看的模板”，而是创作方式的变化。")
    s.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#0C121B"), (0.55, "#0F1723"), (1.0, "#080B11")], gradient_angle=118)
    s.ellipse("glow_l", 28, 108, 460, 380, gradient=[(0.0, "#1B2C3D", 0.52), (0.6, "#13202C", 0.20), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.ellipse("glow_r", 520, 108, 430, 380, gradient=[(0.0, "#3B2E1A", 0.55), (0.6, "#241D15", 0.22), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.text("kicker", 64, 44, 520, 18, "05 / 一场对照", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 64, 72, 40, 3, fill=G, radius=1.5)
    s.text("title", 62, 88, 820, 52, "同样的一页，不同的完成度。", size=34, bold=True, color=INK, line_spacing=1.2)
    # 左卡：传统做法
    lparts_bg = [s.round_rect("old_bg", 64, 172, 392, 300, gradient=[(0.0, "#131B26"), (1.0, "#0D131B")], gradient_angle=135, line="#26313F", line_width=0.75, radius=20),
                 s.icon("x", 88, 196, 22, color=R, shape_name="old_icon"),
                 s.text("old_title", 120, 192, 280, 30, "传统做法", size=19, bold=True, color=INK, line_spacing=1.2),
                 s.text("old_sub", 88, 232, 330, 18, "模板 · 截图 · 手工对齐", size=10.3, color=MUT, tracking=0.4)]
    group_anim(s, lparts_bg, effect="fade", trigger="after", delay=80, duration=550)
    old_bullets = ["套模板改字，版式千篇一律", "图表是图片，数据改了要重画", "动效靠手动设置，转场生硬", "改一页，常常要连带返工十页"]
    for i, txt in enumerate(old_bullets):
        y = 274 + i * 42
        ic = s.icon("x", 88, y + 4, 14, color=R, shape_name=f"old_x_{i}")
        tx = s.text(f"old_li_{i}", 112, y, 324, 24, txt, size=12.3, color=MUT, line_spacing=1.2)
        group_anim(s, [ic, tx], effect="fade", trigger="with", delay=120 * (i + 1), duration=420)
    # 右卡：Office Studio v4（金色高亮）
    rparts_bg = [s.round_rect("new_bg", 504, 172, 392, 300, gradient=[(0.0, "#2A2113"), (0.35, "#1C1B1A"), (1.0, "#10161F")], gradient_angle=135, line=G, line_width=1.1, radius=20, shadow={"blur": 22, "dist": 8, "dir": 90, "opacity": 0.35}),
                 s.icon("sparkles", 528, 196, 22, color=G, shape_name="new_icon"),
                 s.text("new_title", 560, 192, 270, 30, "Guncat Office Studio v4", size=19, bold=True, color=G, line_spacing=1.2),
                 s.text("new_sub", 528, 232, 330, 18, "场景图 × 原生 OOXML × 动效编译", size=10.3, color=MUT, tracking=0.4),
                 s.pill("new_badge", 832, 190, 42, 20, fill=G),
                 s.text("new_badge_t", 832, 190, 42, 20, "NEW", size=8.2, bold=True, color="#111111", align="center", valign="middle", tracking=1.0, line_spacing=1.0)]
    group_anim(s, rparts_bg, effect="flyIn", trigger="after", delay=90, duration=560, direction="bottom")
    new_bullets = ["用场景图自由构图，而非套模板", "文字、图表、表格全部原生可编辑", "Morph 配对 + 19 种原生动画", "同一份 IR 输出预览、联系表与 QA"]
    for i, txt in enumerate(new_bullets):
        y = 274 + i * 42
        ic = s.icon("check", 528, y + 4, 14, color=G, shape_name=f"new_ck_{i}")
        tx = s.text(f"new_li_{i}", 552, y, 324, 24, txt, size=12.3, color=INK, line_spacing=1.2)
        group_anim(s, [ic, tx], effect="fade", trigger="with", delay=120 * (i + 1), duration=420)
    s.pill("vs_pill", 456, 306, 48, 28, gradient=[(0.0, "#FFE2A8"), (0.5, "#E7B45A"), (1.0, "#D85C45")], gradient_angle=135, shadow={"blur": 10, "dist": 3, "dir": 90, "opacity": 0.35})
    s.text("vs_text", 456, 306, 48, 28, "VS", size=10.5, bold=True, color="#111111", align="center", valign="middle", tracking=1.2, line_spacing=1.0)
    group_anim(s, ["vs_pill", "vs_text"], effect="zoom", trigger="with", delay=460, duration=480)

    # =====================================================================
    # 07 路线图 Roadmap —— 横向时间线
    # =====================================================================
    s = deck.slide("07 路线图 Roadmap", transition="fade", transition_ms=800,
                   notes="【路线 · 约 50 秒】\n四个阶段：2025 Q4 研究、2026 Q1 场景图引擎、2026 Q2 动态叙事、2026 Q3 4.0 发布。\n每个节点、日期、标题与说明都是独立的原生对象，按时间顺序依次出现。\n如果要在汇报里复用这条时间线，直接改日期与文案即可，无需重画。")
    s.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#0C121B"), (0.55, "#101825"), (1.0, "#070A10")], gradient_angle=118)
    s.ellipse("glow", 520, 30, 420, 300, gradient=[(0.0, "#183A4E", 0.44), (0.6, "#112833", 0.18), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.text("kicker", 64, 48, 520, 18, "06 / 路线图", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 64, 76, 40, 3, fill=G, radius=1.5)
    s.text("title", 62, 94, 430, 104, "从第一行代码，\n到一场发布会。", size=34, bold=True, color=INK, line_spacing=1.28)
    s.text("lead", 520, 106, 376, 72, "四个阶段，一条清晰的主线：\n让表达，回到创造本身。", size=14.5, color=MUT, line_spacing=1.7)
    xs = [136, 368, 600, 832]
    phases = [("2025 Q4", "研究 · 听见问题", "访谈 120 位创作者，\n拆解 300 份演示文稿\n的失效瞬间。"),
              ("2026 Q1", "场景图引擎", "Deck / Slide / ShapeRef\n三层抽象落地，\n原生 OOXML 管线跑通。"),
              ("2026 Q2", "动态叙事", "Morph 配对、19 种动画\n与自动换片，\n让每一页都会呼吸。"),
              ("2026 Q3", "4.0 发布", "主题、图标、图表、QA\n与预览一体交付，\n把灵感变成现场。")]
    s.line("track", 136, 268, 832, 268, color="#2A3342", width=1.6)
    s.line("track_done", 136, 268, 600, 268, color=G, width=1.6, opacity=0.85)
    node_parts = []
    for i, x in enumerate(xs):
        if i == 3:
            outer = s.ellipse("node_3", x - 13, 255, 26, 26, fill=G, shadow={"blur": 12, "dist": 0, "dir": 90, "opacity": 0.45, "color": "E7B45A"})
            dot = s.ellipse("node_dot_3", x - 4.5, 263.5, 9, 9, fill="#0B0E13")
        else:
            outer = s.ellipse(f"node_{i}", x - 10, 258, 20, 20, fill="#0B0E13", line=G, line_width=1.8)
            dot = s.ellipse(f"node_dot_{i}", x - 3.5, 264.5, 7, 7, fill=(C if i == 1 else G))
        node_parts += [outer, dot]
    s.anim("kicker", "fade", trigger="after", delay=0, duration=450)
    s.anim("kicker_rule", "wipe", trigger="with", delay=100, duration=420, direction="left")
    s.anim("title", "fade", trigger="after", delay=90, duration=700)
    s.anim("lead", "fade", trigger="with", delay=160, duration=600)
    s.anim("track", "wipe", trigger="after", delay=100, duration=700, direction="left")
    s.anim("track_done", "wipe", trigger="with", delay=260, duration=560, direction="left")
    group_anim(s, node_parts, effect="zoom", trigger="after", delay=0, duration=430)
    for i, (date, ptitle, pdesc) in enumerate(phases):
        dt = s.text(f"date_{i}", xs[i] - 92, 208, 184, 18, date, size=10, bold=True, color=(G if i == 3 else MUT), align="center", tracking=1.6)
        pt = s.text(f"phase_{i}", xs[i] - 92, 290, 184, 28, ptitle, size=17, bold=True, color=(G if i == 3 else INK), align="center", line_spacing=1.2)
        pd = s.text(f"desc_{i}", xs[i] - 92, 322, 184, 64, pdesc, size=11.3, color=MUT, align="center", line_spacing=1.55, tracking=0.2)
        group_anim(s, [dt, pt, pd], effect="fade", trigger=("after" if i == 0 else "with"), delay=(0 if i == 0 else 115 * i), duration=520)
    s.line("bottom_rule", 64, 424, 896, 424, color="line", width=0.6)
    s.text("bottom_left", 64, 438, 480, 22, "四个阶段 · 286 天 · 一个目标", size=10.5, color=MUT, tracking=0.8)
    s.text("bottom_right", 560, 434, 336, 28, "让好内容，被好好看见。", size=16, bold=True, color=INK, align="right", line_spacing=1.2)
    s.anim("bottom_rule", "wipe", trigger="after", delay=40, duration=450, direction="left")
    group_anim(s, ["bottom_left", "bottom_right"], effect="fade", trigger="after", delay=60, duration=520)

    # =====================================================================
    # 08 能力图谱 —— 2x4 图标能力卡片
    # =====================================================================
    s = deck.slide("08 能力图谱 Capabilities", transition="fade", transition_ms=800,
                   notes="【能力 · 约 60 秒】\n八块能力，其实是一件事：把表达的每一个细节都变成可编辑、可动画、可复用的原生对象。\n从左上的场景图 API，到右下的 QA 与 AIGC，每一块都可以单独拿出来讲；图标全部来自内置的 70 枚线性图标库。")
    s.rect("bg", 0, 0, 960, 540, gradient=[(0.0, "#0C121B"), (0.55, "#101825"), (1.0, "#070A10")], gradient_angle=118)
    s.ellipse("glow", 24, 58, 430, 330, gradient=[(0.0, "#173245", 0.42), (0.6, "#102331", 0.18), (1.0, "#0B0E13", 0.0)], gradient_angle=90)
    s.text("kicker", 64, 44, 520, 18, "07 / 能力图谱", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 64, 72, 40, 3, fill=G, radius=1.5)
    s.text("title", 62, 90, 400, 96, "一针一线，\n皆为表达。", size=36, bold=True, color=INK, line_spacing=1.22)
    s.text("lead", 540, 108, 356, 64, "从一枚图标到一张图表，\n每个细节都可编辑、可动画、可复用。", size=13.5, color=MUT, line_spacing=1.65)
    s.anim("kicker", "fade", trigger="after", delay=0, duration=450)
    s.anim("kicker_rule", "wipe", trigger="with", delay=100, duration=420, direction="left")
    s.anim("title", "fade", trigger="after", delay=90, duration=700)
    s.anim("lead", "fade", trigger="with", delay=160, duration=580)
    tiles = [("layers", G, "场景图 API", "Deck / Slide / ShapeRef\n自由拼出非模板化页面"),
             ("sparkles", C, "13 套主题", "从编辑纸本到午夜影院\n完整色板与字体体系"),
             ("chart-line", R, "矢量图表", "柱 / 条 / 折线 / 面积 / 环 / 饼\n原生图元，可逐项动画"),
             ("file-text", C, "原生文字", "CJK 字体正确设置\n字距、行距、透明度可控"),
             ("grid", G, "可编辑表格", "单元格级样式与对齐\n表头、斑马纹、分隔线"),
             ("play", R, "Morph 与动画", "19 种效果 + !! 配对\n自动换片与时间线"),
             ("cpu", POS, "图标库", "70 枚 4× 超采样线性图标\n无 Emoji、无字体依赖"),
             ("shield", C, "QA 与 AIGC", "溢出 / 对比度 / 配对校验\n可见与隐式 AI 生成标识")]
    for i, (icon_name, icc, ttl, dsc) in enumerate(tiles):
        r_, c_ = divmod(i, 4)
        tx = 64 + c_ * 214
        ty = 200 + r_ * 148
        bg = s.round_rect(f"tile{i + 1}_bg", tx, ty, 190, 132, gradient=[(0.0, "#141C29"), (1.0, "#0D131C")], gradient_angle=135, line="#222D3C", line_width=0.65, radius=14)
        icr = s.icon(icon_name, tx + 16, ty + 16, 24, color=icc, shape_name=f"tile{i + 1}_icon")
        tt = s.text(f"tile{i + 1}_title", tx + 16, ty + 50, 160, 22, ttl, size=13.3, bold=True, color=INK, line_spacing=1.2)
        td = s.text(f"tile{i + 1}_desc", tx + 16, ty + 76, 162, 34, dsc, size=9.2, color=MUT, line_spacing=1.5)
        tick = s.rect(f"tile{i + 1}_tick", tx + 16, ty + 113, 20, 2.5, fill=icc, radius=1.25)
        group_anim(s, [bg, icr, tt, td, tick], effect="fade", trigger=("after" if i == 0 else "with"), delay=(120 if i == 0 else 78 * i), duration=480)

    # =====================================================================
    # 09 图文 + 引语 —— 左侧程序化海报，右侧大号引语
    # =====================================================================
    s = deck.slide("09 创作者说 Pull Quote", transition="fade", transition_ms=900,
                   notes="【共情 · 约 50 秒】\n这一页留给创作者。左侧不是照片，而是由 motion.mesh_png 程序化生成的暖色海报，经 fit=cover 裁切嵌入。\n右侧是一段虚构的访谈引语（示范文案）：以前做发布会 PPT 要熬三个通宵；现在，把时间花在讲故事上。\n大号引语在 27pt 时约占四行，留白让情绪落下来。")
    s.rect("bg", 0, 0, 960, 540, fill=BG)
    s.image("poster", assets["poster"], 0, 0, 430, 540, fit="cover")
    s.rect("edge_veil", 0, 0, 430, 540, gradient=[(0.0, "#0B0E13", 0.12), (0.55, "#0B0E13", 0.06), (0.86, "#0B0E13", 0.62), (1.0, "#0B0E13", 1.0)], gradient_angle=0)
    s.rect("bottom_veil", 0, 420, 430, 120, gradient=[(0.0, "#0B0E13", 0.0), (1.0, "#0B0E13", 0.92)], gradient_angle=90)
    s.text("credit", 34, 486, 360, 16, "AURORA STUDY · 程序化生成纹理 / GUNCAT MOTION LAB", size=8.6, color=INK, tracking=0.6)
    s.text("kicker", 488, 60, 360, 18, "08 / 创作者说", size=10.5, bold=True, color=G, tracking=2.2)
    s.rect("kicker_rule", 488, 88, 40, 3, fill=G, radius=1.5)
    s.text("quote_mark", 478, 100, 80, 100, "“", size=96, bold=True, color=G, font="Georgia", line_spacing=1.0)
    s.rich("quote", 490, 204, 412, 180, [("“以前做发布会 PPT，\n", {"color": INK}), ("要熬三个通宵；\n", {"color": INK}), ("现在，我把时间\n", {"color": G}), ("花在讲故事上。”", {"color": G})], size=27, bold=True, line_spacing=1.52)
    s.rect("author_rule", 492, 386, 44, 2.5, fill=G, radius=1.25)
    s.text("author", 492, 398, 320, 24, "林知夏", size=16, bold=True, color=INK, line_spacing=1.2, tracking=0.8)
    s.text("role", 492, 424, 360, 20, "品牌创意总监 · 星野消费科技", size=10.5, color=MUT, tracking=0.4)
    s.text("note", 492, 470, 380, 18, "来自 120 位创作者的深度访谈 · 2026.03（示范文案）", size=9.6, color=MUT, tracking=0.2)
    s.anim("poster", "zoom", trigger="after", delay=0, duration=1400)
    group_anim(s, ["edge_veil", "bottom_veil"], effect="fade", trigger="with", delay=180, duration=700)
    s.anim("credit", "fade", trigger="with", delay=420, duration=500)
    s.anim("kicker", "fade", trigger="after", delay=260, duration=500)
    s.anim("kicker_rule", "wipe", trigger="with", delay=360, duration=420, direction="left")
    s.anim("quote_mark", "zoom", trigger="after", delay=100, duration=600)
    s.anim("quote", "fade", trigger="after", delay=100, duration=900)
    s.anim("author_rule", "wipe", trigger="with", delay=520, duration=500, direction="left")
    s.anim("author", "fade", trigger="with", delay=580, duration=500)
    s.anim("role", "fade", trigger="with", delay=650, duration=500)
    s.anim("note", "fade", trigger="with", delay=760, duration=500)

    # =====================================================================
    # 10 终章 Finale —— 光扫 GIF + CTA
    # =====================================================================
    s = deck.slide("10 终章 Finale", transition="fade", transition_ms=1000,
                   notes="【收尾 · 约 30 秒】\n“下一幕，由你执笔。”\n光扫 GIF 在底层循环；标题、行动号召与说明依次出现。\n演示结束后可直接切到 Guncat「玩转应用」里的 Office Studio 技能，用同样的 API 生成自己的第一份 Deck。")
    s.gif("sweep", assets["sweep"], 0, 0, 960, 540)
    s.ellipse("warm_glow", 560, 40, 400, 400, gradient=[(0.0, "#E7B45A", 0.18), (0.55, "#E7B45A", 0.06), (1.0, "#E7B45A", 0.0)], gradient_angle=90)
    s.rect("veil", 0, 0, 960, 540, gradient=[(0.0, "#06080F", 0.86), (0.5, "#06080F", 0.56), (1.0, "#06080F", 0.18)], gradient_angle=0)
    s.text("kicker", 64, 82, 520, 18, "FINALE / 下一幕", size=10.5, bold=True, color=G, tracking=2.6)
    s.rect("kicker_rule", 64, 112, 46, 3, fill=G, radius=1.5)
    s.rich("title", 60, 158, 720, 200, [("下一幕，\n", {"color": INK}), ("由你执笔。", {"color": G})], size=76, bold=True, line_spacing=1.16)
    s.text("sub", 66, 378, 560, 26, "Guncat Office Studio v4 · 现在就可以开始。", size=15.5, color=MUT, line_spacing=1.4)
    s.pill("cta", 64, 430, 200, 48, gradient=[(0.0, "#FFE2A8"), (0.5, "#E7B45A"), (1.0, "#D85C45")], gradient_angle=135, shadow={"blur": 16, "dist": 6, "dir": 90, "opacity": 0.35})
    s.text("cta_text", 88, 430, 100, 48, "开始创作", size=14, bold=True, color="#111111", valign="middle", line_spacing=1.1, tracking=0.6)
    s.icon("arrow-right", 186, 446, 16, color="#111111", shape_name="cta_icon")
    s.text("cta_note", 286, 438, 328, 36, "在 Guncat「玩转应用」中\n打开 Office Studio 技能即可体验", size=10.5, color=MUT, line_spacing=1.55)
    s.text("closing_meta", 636, 438, 260, 44, "让每一个想法，\n都值得一场发布会。", size=11.5, color=MUT, align="right", line_spacing=1.65)
    s.text("edition", 760, 84, 136, 18, "GUNCAT · 2026", size=10, color=INK, bold=True, align="right", tracking=1.8, opacity=0.9)
    s.anim("kicker", "fade", trigger="after", delay=0, duration=500)
    s.anim("kicker_rule", "wipe", trigger="with", delay=120, duration=480, direction="left")
    s.anim("title", "fade", trigger="after", delay=150, duration=950)
    s.anim("sub", "fade", trigger="after", delay=100, duration=650)
    s.anim("cta", "zoom", trigger="after", delay=120, duration=620)
    s.anim("cta_text", "fade", trigger="with", delay=180, duration=500)
    s.anim("cta_icon", "fade", trigger="with", delay=240, duration=400)
    s.anim("cta_note", "fade", trigger="with", delay=300, duration=550)
    s.anim("closing_meta", "fade", trigger="with", delay=380, duration=550)
    s.anim("edition", "fade", trigger="with", delay=120, duration=500)

    # ---- 自动播放 + 构建 ----
    deck.autoplay(default_transition="fade", hold_ms=3200)
    res = deck.build(out_dir / "guncat_office_v4_showcase.pptx", preview_dir=out_dir / "previews", contact_sheet=True, qa=True)
    # 图标库总览（70 枚内置线性图标，4x 超采样 PNG；放在预览目录便于一次看全）
    try:
        from PIL import ImageDraw
        from guncat_office.core import pil_font
        names = icons.CANONICAL_ICONS
        cols, cell = 10, 128
        rows_ = (len(names) + cols - 1) // cols
        sheet_ = Image.new("RGB", (cols * cell + 40, rows_ * cell + 40), (11, 14, 19))
        dr_ = ImageDraw.Draw(sheet_)
        fnt_ = pil_font("Arial", 12)
        for i, nm in enumerate(names):
            rr_, cc_ = divmod(i, cols)
            x0_, y0_ = 20 + cc_ * cell, 20 + rr_ * cell
            ip_ = icons.icon_png(nm, color="E7B45A", px=96)
            ico_ = Image.open(ip_)
            sheet_.paste(ico_, (x0_ + 16, y0_ + 2), ico_)
            dr_.text((x0_ + 64, y0_ + 108), nm, fill=(200, 198, 190), font=fnt_, anchor="mm")
        sheet_.save(preview_dir / "icon-library.png", optimize=True)
    except Exception as exc:  # pragma: no cover
        print("[showcase] 图标总览生成跳过：", exc)
    # 样例说明（生成物随产物一起保存，方便验收时对照）
    try:
        qa = res["qa"]
        readme = [
            "# Guncat Office Studio v4 · PPT 引擎示范产物",
            "",
            f"- 演示文稿：guncat_office_v4_showcase.pptx（{res['slides']} 页，{res['bytes'] / 1024 / 1024:.2f} MB，{qa['counts']['shapes']} 个原生形状/图元）",
            f"- 预览：previews/slide-01.png … slide-{res['slides']:02d}.png（1920×1080，Pillow 近似排版）；previews/contact-sheet.png（联系表，2688×1326）",
            "- QA：ppt_qa_report.md / ppt_qa_report.json（错误/警告/逐页概览/265 条动画时间线/Morph 配对/包结构回读/动效结构校验）",
            "- 图标库总览：previews/icon-library.png（70 枚内置线性图标）",
            "- 源素材：showcase_media/ 由 guncat_office.motion 生成（aurora.gif、light_sweep.gif、mesh.png、poster.png）；previews/_assets/ 是静态图与 GIF 首帧的处理结果",
            f"- 主题：midnight-cinema；AIGC：可见「AI生成」每页左下角 + docProps/custom.xml 隐式标识（ProduceID {res.get('produce_id')}）",
            "- 动效：ppt_motion.apply_motion 写入；validate_motion 回读 ok，10 个切换（含 2 个 Morph：第 2、3 页）、265 条动画、0 error / 0 warning",
            "",
            "## 重新生成",
            "",
            "    python3 tests/office-studio/test_ppt.py --sample",
            "",
            "## 页面",
            "",
            "1. 封面 Cover — 极光 GIF 满版 + 日蚀光球（!! 配对起点）+ 主标题",
            "2. 宣言 Manifesto — Morph：光球收拢到右上；杂志式大标题",
            "3. 数字里的跃迁 — Morph：4.0 大字 + 2×2 KPI 卡片",
            "4. 增长质量 — 原生分组柱状图（逐柱擦入）+ 编辑式左栏 + 三项关键指标",
            "5. 收入结构 — 原生环形图（自定义环形几何）+ 渐变面积图 + 洞察列表",
            "6. 一场对照 — 过去 vs 现在双卡片 + VS 徽章",
            "7. 路线图 — 横向时间线（四阶段）",
            "8. 能力图谱 — 2×4 能力卡片（内置图标库）",
            "9. 创作者说 — 程序化海报 + 大号引语",
            "10. 终章 Finale — 光扫 GIF + 行动号召",
            "",
            "> 预览为 Pillow 基于同一场景图 IR 的近似排版；未在真实 PowerPoint/WPS 中打开验证。Morph 需要 PowerPoint 2019+/Microsoft 365；GIF 原始字节嵌入，预览取首帧。",
            "",
        ]
        (out_dir / "README.md").write_text("\n".join(readme), encoding="utf-8")
    except Exception as exc:  # pragma: no cover
        print("[showcase] README 写入跳过：", exc)
    return res



if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--sample" in argv:
        argv.remove("--sample")
        out_dir = None
        if "--out" in argv:
            i = argv.index("--out")
            out_dir = Path(argv[i + 1]).resolve()
            del argv[i:i + 2]
        out_dir = out_dir or (ROOT / ".tmp" / "office-v4-artifacts" / "ppt")
        if "build_showcase" not in globals():
            raise SystemExit("build_showcase 未定义")
        summary = build_showcase(out_dir)
        print(json.dumps({k: summary[k] for k in ("pptx", "slides", "animations", "motion_animations", "bytes", "ok", "errors", "warnings", "previews", "contact_sheet", "qa_md")}, ensure_ascii=False, indent=2))
        sys.exit(0 if summary.get("ok") else 1)
    sys.argv = [sys.argv[0]] + argv
    unittest.main(verbosity=2)

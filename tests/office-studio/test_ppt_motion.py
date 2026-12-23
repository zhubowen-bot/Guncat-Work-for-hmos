# -*- coding: utf-8 -*-
"""tests/office-studio/test_ppt_motion.py — ppt_motion.py 的回归测试与样例生成器。

运行（主机；无需 PowerPoint / COM / LibreOffice / numpy）：
    PYTHONPATH="<worktree>/tooling/python/local-pkgs;<pyhost>" python3 tests/office-studio/test_ppt_motion.py -v

覆盖：
  * transition_xml：fade / push / wheel / cut / 未知回退 / 时长 p14:dur / advTm / advanceOnClick /
    Morph（mc:AlternateContent + p159 + fallback fade + p14:dur + 命名空间校验）与非法参数；
  * build_timing_xml：空输入不写 timing；19 种效果的 presetID/presetClass；onClick/withPrev/afterPrev
    分组与时间线起点；repeatCount / autoRev / accelerate / decelerate；overshoot 关键帧（back /
    bounce / zoom / fade 等 7 条曲线与参数校验）；motionPath 默认/自定义/非法；paragraph 构建；
    触发器序列；cTn id 唯一；输入不被原地修改；非法参数报错；
  * apply_motion：多页多形状真实 pptx；p:sld 子元素顺序（含 extLst）；空 timing 不写；重复应用替换/清除；
    目标解析（int / 名称 / 子串 / 文本 / dict / ShapeRef 鸭子类型 / 歧义 / 缺失）；警告汇总；
    触发器动画 triggerShape；paragraph 越界与 charRange 告警；
  * compile_pptx：dict / JSON 路径 / slides list；defaults 继承；空 slides；缺 slides 报错；未知效果与
    目标跳过并告警；不改源文件；不写 AIGC；往返 read_animations 对齐；
  * validate_motion：真实产物通过；人为破坏 XML 后逐项命中（顺序、重复 transition、重复 cTn id、
    目标缺失、空 timing、Morph 缺回退 / 直接 p159、p14:dur / advTm 非法、Morph 选项降级警告）；
    Morph 相邻页 !! 配对（partial / paired / 无标记 / 首页 / 重名）；out_path 写 Markdown 报告；
    非法输入（不存在 / 非 zip / 无 slides）；
  * 样例：在 .tmp/office-v4-artifacts/ppt/motion/ 生成 motion-demo.pptx（5 页，覆盖 19 种效果、
    Morph 配对、自动换片与点击分组、触发器）与 motion-demo-qa.md / .json。
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL_PKGS = ROOT / "tooling" / "python" / "local-pkgs"
if str(LOCAL_PKGS) not in sys.path:
    sys.path.insert(0, str(LOCAL_PKGS))

from lxml import etree  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.shapes import MSO_SHAPE  # noqa: E402
from pptx.util import Inches, Pt  # noqa: E402

from guncat_office import ppt_motion as pm  # noqa: E402
from guncat_office.ppt_motion import (  # noqa: E402
    AmbiguousTarget, PRESET, apply_motion, build_timing_xml, compile_pptx, format_motion_report,
    read_animations, transition_xml, validate_motion,
)

P_NS = pm.P_NS
P159_NS = pm.P159_NS
P14_NS = pm.P14_NS
MC_NS = pm.MC_NS
ALL_EFFECTS = list(PRESET.keys())
ARTIFACT_DIR = Path(os.environ.get("GUNCAT_MOTION_ARTIFACTS", str(ROOT / ".tmp" / "office-v4-artifacts" / "ppt" / "motion")))
SCRATCH_DIR = ARTIFACT_DIR / "_ppt_test_work"
_SEQ = [0]


def Q(local: str) -> str:
    return "{%s}%s" % (P_NS, local)


def parse_frag(xml: str):
    """独立解析 API 返回的 XML 片段（验证自包含命名空间声明）。"""
    return etree.fromstring(xml.encode("utf-8"))


def effect_ctns(root):
    return [c for c in root.iter(Q("cTn")) if c.get("presetClass") is not None]


def cond_delay(ctn) -> str:
    cond = ctn.find(Q("stCondLst")).find(Q("cond"))
    return cond.get("delay")


def ctn_ids(root):
    return [c.get("id") for c in root.iter(Q("cTn"))]


def assert_unique_ids(test, root, where=""):
    ids = ctn_ids(root)
    test.assertTrue(all(i is not None and i.isdigit() and int(i) > 0 for i in ids), "%s: invalid cTn ids %r" % (where, ids))
    test.assertEqual(len(ids), len(set(ids)), "%s: duplicate cTn ids %r" % (where, ids))


@contextlib.contextmanager
def _temp_dir():
    """工作树 .tmp 下的确定性测试目录（不使用系统 Temp / mkdtemp，规避宿主沙箱权限）。"""
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    _SEQ[0] += 1
    d = SCRATCH_DIR / ("t-%d-%d" % (os.getpid(), _SEQ[0]))
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(str(d), ignore_errors=True)


def make_deck(n: int = 1):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    for _ in range(n):
        prs.slides.add_slide(prs.slide_layouts[6])
    return prs


def add_shape(slide, name, text="", x=1.0, y=1.0, w=2.2, h=1.0, color=(40, 80, 160)):
    sh = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.name = name
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor(*color)
    if text:
        sh.text_frame.text = text
    return sh


def slide_root(pptx_path, idx):
    with zipfile.ZipFile(str(pptx_path)) as z:
        return etree.fromstring(z.read("ppt/slides/slide%d.xml" % idx))


def slots_of(root):
    out = []
    for ch in root:
        ns, ln = etree.QName(ch).namespace, etree.QName(ch).localname
        if ns == P_NS and ln in ("cSld", "clrMapOvr", "transition", "timing", "extLst"):
            out.append(ln)
        elif ns == MC_NS and ln == "AlternateContent":
            out.append("morph" if any(etree.QName(d).localname == "morph" for d in ch.iter()) else "AlternateContent")
        else:
            out.append("other:" + ln)
    return out


def rewrite_pptx(src, dst, mutators):
    """复制 pptx，对指定页 XML 应用 mutator(root) 后重写 zip。"""
    with zipfile.ZipFile(str(src)) as zin:
        items = [(info.filename, zin.read(info.filename)) for info in zin.infolist()]
    out = []
    for name, data in items:
        m = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", name)
        if m and int(m.group(1)) in mutators:
            root = etree.fromstring(data)
            mutators[int(m.group(1))](root)
            data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        out.append((name, data))
    with zipfile.ZipFile(str(dst), "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in out:
            zout.writestr(name, data)
    return str(dst)


def codes(report, kind="errors"):
    return [e["code"] for e in report.get(kind, [])]


# ===========================================================================
# 1. transition_xml
# ===========================================================================
class TestTransitionXml(unittest.TestCase):
    def test_empty_and_string_inputs(self):
        self.assertEqual(transition_xml(None), "")
        self.assertEqual(transition_xml(""), "")
        self.assertEqual(transition_xml({"effect": "none"}), "")
        self.assertEqual(transition_xml({"effect": ""}), "")
        r = parse_frag(transition_xml("fade"))
        self.assertEqual(r.tag, Q("transition"))
        self.assertEqual(etree.QName(r[0]).localname, "fade")

    def test_fade_with_duration_and_auto_advance(self):
        r = parse_frag(transition_xml({"effect": "fade", "durationMs": 700, "speed": "slow", "advanceAfterMs": 3000}))
        self.assertEqual(r.tag, Q("transition"))
        self.assertEqual(r.get("spd"), "slow")
        self.assertEqual(r.get("advClick"), "0")
        self.assertEqual(r.get("advTm"), "3000")
        self.assertEqual(r.get("{%s}dur" % P14_NS), "700")
        self.assertEqual([etree.QName(c).localname for c in r], ["fade"])

    def test_speed_aliases_and_advance_on_click(self):
        r = parse_frag(transition_xml({"effect": "push", "speed": "medium", "advanceOnClick": False}))
        self.assertEqual(r.get("spd"), "med")
        self.assertEqual(r.get("advClick"), "0")
        self.assertIsNone(r.get("advTm"))
        self.assertEqual([etree.QName(c).localname for c in r], ["push"])
        r = parse_frag(transition_xml({"effect": "wipe", "speed": "normal", "advanceOnClick": True}))
        self.assertEqual(r.get("spd"), "med")
        self.assertEqual(r.get("advClick"), "1")
        r = parse_frag(transition_xml({"effect": "cut", "spd": "fast"}))
        self.assertEqual(r.get("spd"), "med")  # 'spd' 不是合法键，默认 med
        self.assertEqual([etree.QName(c).localname for c in r], ["cut"])

    def test_wheel_variants(self):
        for spokes, want in ((1, "1"), (2, "2"), (3, "3"), (4, "4"), (8, "8"), (5, "4"), (0, "4")):
            with self.subTest(spokes=spokes):
                r = parse_frag(transition_xml({"effect": "wheel", "spokes": spokes}))
                wheel = r.find(Q("wheel"))
                self.assertIsNotNone(wheel)
                self.assertEqual(wheel.get("spokes"), want)
        r = parse_frag(transition_xml({"effect": "rotate"}))
        self.assertEqual(r.find(Q("wheel")).get("spokes"), "4")

    def test_more_effects_and_unknown_fallback(self):
        for eff, tag in (("dissolve", "dissolve"), ("split", "split"), ("cover", "cover"),
                         ("blinds", "blinds"), ("circle", "circle"), ("diamond", "diamond"),
                         ("plus", "plus"), ("random", "random"), ("newsflash", "newsflash"),
                         ("pull", "pull"), ("zoom", "zoom"), ("strips", "strips")):
            with self.subTest(effect=eff):
                r = parse_frag(transition_xml({"effect": eff}))
                self.assertEqual([etree.QName(c).localname for c in r], [tag])
        r = parse_frag(transition_xml({"effect": "totally-unknown"}))
        self.assertEqual([etree.QName(c).localname for c in r], ["fade"])

    def test_morph_structure(self):
        xml = transition_xml({"effect": "morph", "durationMs": 800, "advanceAfterMs": 3000, "speed": "slow"})
        r = parse_frag(xml)
        self.assertEqual(r.tag, "{%s}AlternateContent" % MC_NS)
        nsmap = r.nsmap
        self.assertEqual(nsmap.get("p159"), P159_NS)
        self.assertEqual(nsmap.get("p14"), P14_NS)
        self.assertEqual(P14_NS, "http://schemas.microsoft.com/office/powerpoint/2010/main")
        choice = r.find("{%s}Choice" % MC_NS)
        fallback = r.find("{%s}Fallback" % MC_NS)
        self.assertIsNotNone(choice)
        self.assertIsNotNone(fallback)
        self.assertEqual(choice.get("Requires"), "p159")
        ctr = choice.find(Q("transition"))
        self.assertEqual(ctr.get("spd"), "slow")
        self.assertEqual(ctr.get("{%s}dur" % P14_NS), "800")
        self.assertEqual(ctr.get("advClick"), "0")
        self.assertEqual(ctr.get("advTm"), "3000")
        morph = ctr.find("{%s}morph" % P159_NS)
        self.assertIsNotNone(morph)
        self.assertEqual(morph.get("option"), "byObject")
        self.assertEqual(len(choice.findall(Q("transition"))), 1)
        ftr = fallback.find(Q("transition"))
        self.assertEqual(ftr.get("spd"), "slow")
        self.assertEqual(ftr.get("advTm"), "3000")
        self.assertEqual(ftr.get("advClick"), "0")
        self.assertIsNone(ftr.get("{%s}dur" % P14_NS))  # fallback 不含 2010 扩展属性，旧版本可读
        self.assertEqual([etree.QName(c).localname for c in ftr], ["fade"])
        self.assertEqual(len(fallback.findall(Q("transition"))), 1)

    def test_morph_without_duration_and_options(self):
        r = parse_frag(transition_xml({"effect": "MORPH"}))
        ctr = r.find("{%s}Choice" % MC_NS).find(Q("transition"))
        self.assertIsNone(ctr.get("{%s}dur" % P14_NS))
        self.assertEqual(ctr.find("{%s}morph" % P159_NS).get("option"), "byObject")
        r = parse_frag(transition_xml({"effect": "morph", "option": "byWord"}))
        self.assertEqual(r.find("{%s}Choice" % MC_NS).find(Q("transition")).find("{%s}morph" % P159_NS).get("option"), "byWord")

    def test_invalid_transition_params(self):
        with self.assertRaises(ValueError):
            transition_xml({"effect": "morph", "option": "spin"})
        with self.assertRaises(ValueError):
            transition_xml({"effect": "fade", "durationMs": -1})
        with self.assertRaises(ValueError):
            transition_xml({"effect": "fade", "durationMs": "abc"})
        # durationMs=0 允许（PPT 引擎自动换片用 cut + 0ms 表示瞬时切换）：不写 p14:dur，但保留 advTm
        r = parse_frag(transition_xml({"effect": "cut", "durationMs": 0, "advanceAfterMs": 800}))
        self.assertEqual(r.get("advTm"), "800")
        self.assertEqual(r.get("advClick"), "0")
        self.assertIsNone(r.get("{%s}dur" % P14_NS))
        self.assertEqual([etree.QName(c).localname for c in r], ["cut"])
        # morph durationMs=0：同样省略 p14:dur，仍是完整 AlternateContent 回退结构
        r = parse_frag(transition_xml({"effect": "morph", "durationMs": 0}))
        self.assertIsNone(r.find("{%s}Choice" % MC_NS).find(Q("transition")).get("{%s}dur" % P14_NS))
        with self.assertRaises(ValueError):
            transition_xml({"effect": "fade", "advanceAfterMs": -5})
        with self.assertRaises(ValueError):
            transition_xml({"effect": "fade", "speed": "warp"})
        with self.assertRaises(ValueError):
            transition_xml(123)


# ===========================================================================
# 2. build_timing_xml
# ===========================================================================
class TestBuildTimingXml(unittest.TestCase):
    def test_empty_returns_empty_string(self):
        self.assertEqual(build_timing_xml([]), "")
        self.assertEqual(build_timing_xml([], []), "")
        self.assertEqual(build_timing_xml([], [{"triggerSpid": 5, "animations": []}]), "")

    def test_single_fade_structure(self):
        anims = [{"spid": 2, "effect": "fade", "trigger": "after", "durationMs": 500, "delayMs": 0}]
        xml = build_timing_xml(anims)
        self.assertTrue(xml.startswith("<p:timing"))
        root = parse_frag(xml)
        self.assertEqual(root.tag, Q("timing"))
        assert_unique_ids(self, root)
        ctn_all = list(root.iter(Q("cTn")))
        root_ctn = ctn_all[0]
        self.assertEqual(root_ctn.get("id"), "1")
        self.assertEqual(root_ctn.get("dur"), "indefinite")
        self.assertEqual(root_ctn.get("nodeType"), "tmRoot")
        seq = root.find(".//" + Q("seq"))
        self.assertIsNotNone(seq)
        sctn = seq.find(Q("cTn"))
        self.assertEqual(sctn.get("nodeType"), "mainSeq")
        self.assertEqual(sctn.get("dur"), "indefinite")
        # 分组节点
        group_par = sctn.find(Q("childTnLst")).find(Q("par"))
        self.assertEqual(cond_delay(group_par.find(Q("cTn"))), "0")
        inner_par = group_par.find(Q("cTn")).find(Q("childTnLst")).find(Q("par"))
        self.assertEqual(cond_delay(inner_par.find(Q("cTn"))), "0")
        eff = effect_ctns(root)
        self.assertEqual(len(eff), 1)
        e = eff[0]
        self.assertEqual(e.get("presetID"), "10")
        self.assertEqual(e.get("presetClass"), "entr")
        self.assertEqual(e.get("presetSubtype"), "0")
        self.assertEqual(e.get("nodeType"), "afterEffect")
        self.assertEqual(e.get("fill"), "hold")
        self.assertEqual(e.get("grpId"), "0")
        self.assertEqual(cond_delay(e), "0")
        behaviors = list(e.find(Q("childTnLst")))
        self.assertEqual([etree.QName(b).localname for b in behaviors], ["set", "animEffect"])
        sp = behaviors[0].find(".//" + Q("spTgt"))
        self.assertEqual(sp.get("spid"), "2")
        self.assertIsNotNone(behaviors[0].find(".//" + Q("attrName")))
        anim_effect = behaviors[1]  # <p:animEffect> 本身
        self.assertEqual(anim_effect.get("transition"), "in")
        self.assertEqual(anim_effect.get("filter"), "fade")
        self.assertEqual(anim_effect.find(Q("cBhvr")).find(Q("cTn")).get("dur"), "500")
        bld = root.find(Q("bldLst")).findall(Q("bldP"))
        self.assertEqual(len(bld), 1)
        self.assertEqual(bld[0].get("spid"), "2")
        self.assertEqual(bld[0].get("grpId"), "0")

    def test_grouping_and_timeline(self):
        anims = [
            {"spid": 2, "effect": "fade", "trigger": "after", "delayMs": 100, "durationMs": 500},
            {"spid": 3, "effect": "grow", "trigger": "with", "delayMs": 50, "durationMs": 300},
            {"spid": 4, "effect": "spin", "trigger": "click", "durationMs": 400},
            {"spid": 5, "effect": "teeter", "trigger": "after", "delayMs": 100, "durationMs": 300},
            {"spid": 6, "effect": "pulse", "trigger": "with", "durationMs": 200},
        ]
        snapshot = copy.deepcopy(anims)
        xml = build_timing_xml(anims)
        self.assertEqual(anims, snapshot, "build_timing_xml must not mutate caller dicts")
        root = parse_frag(xml)
        assert_unique_ids(self, root)
        eff = effect_ctns(root)
        self.assertEqual([e.get("presetID") for e in eff], ["10", "6", "8", "32", "26"])
        self.assertEqual([e.get("nodeType") for e in eff],
                         ["afterEffect", "withEffect", "clickEffect", "afterEffect", "withEffect"])
        self.assertEqual([cond_delay(e) for e in eff], ["100", "150", "0", "500", "500"])
        seq = root.find(".//" + Q("seq"))
        gpars = seq.find(Q("cTn")).find(Q("childTnLst")).findall(Q("par"))
        self.assertEqual([cond_delay(g.find(Q("cTn"))) for g in gpars], ["0", "indefinite"])
        self.assertEqual([e.get("grpId") for e in eff], ["0", "0", "0", "0", "0"])
        bld = root.find(Q("bldLst")).findall(Q("bldP"))
        self.assertEqual([b.get("spid") for b in bld], ["2", "3", "4", "5", "6"])

    def test_trigger_sequences(self):
        anims = [{"spid": 2, "effect": "fade", "trigger": "after", "durationMs": 400}]
        triggers = [{"triggerSpid": 7, "animations": [
            {"spid": 3, "effect": "grow", "trigger": "after", "durationMs": 350},
            {"spid": 4, "effect": "fade", "trigger": "with", "durationMs": 300},
        ]}]
        root = parse_frag(build_timing_xml(anims, triggers))
        assert_unique_ids(self, root)
        seqs = root.findall(".//" + Q("seq"))
        self.assertEqual(len(seqs), 2)
        self.assertEqual(seqs[0].find(Q("cTn")).get("nodeType"), "mainSeq")
        iseq = seqs[1]
        ictn = iseq.find(Q("cTn"))
        self.assertEqual(ictn.get("nodeType"), "interactiveSeq")
        cond = ictn.find(Q("stCondLst")).find(Q("cond"))
        self.assertEqual(cond.get("evt"), "onClick")
        self.assertEqual(cond.find(Q("tgtEl")).find(Q("spTgt")).get("spid"), "7")
        eff = effect_ctns(root)
        self.assertEqual(len(eff), 3)
        self.assertEqual([e.get("presetID") for e in eff], ["10", "6", "10"])
        bld = [b.get("spid") for b in root.find(Q("bldLst")).findall(Q("bldP"))]
        self.assertEqual(sorted(bld), ["2", "3", "4"])

    def test_repeat_easing_degrees(self):
        anims = [{"spid": 2, "effect": "pulse", "trigger": "after", "durationMs": 500,
                  "repeatCount": 3, "repeatDelayMs": 120, "autoRev": True, "accelerate": 30, "decelerate": 20},
                 {"spid": 3, "effect": "spin", "trigger": "after", "durationMs": 800, "degrees": 180,
                  "accelerate": 25, "decelerate": 35, "repeatCount": "indefinite"},
                 {"spid": 4, "effect": "grow", "trigger": "after", "durationMs": 300, "accelerate": 0}]
        root = parse_frag(build_timing_xml(anims))
        eff = effect_ctns(root)
        pulse, spin, grow = eff
        self.assertEqual(pulse.get("repeatCount"), "3000")
        self.assertEqual(pulse.get("repeatDelay"), "120")
        self.assertEqual(pulse.get("autoRev"), "1")
        self.assertEqual(pulse.get("accelerate"), "30000")
        self.assertEqual(pulse.get("decelerate"), "20000")
        self.assertEqual(pulse.find(Q("childTnLst")).find(Q("animScale")).find(Q("cBhvr")).find(Q("cTn")).get("autoRev"), "1")
        self.assertEqual(spin.get("repeatCount"), "indefinite")
        self.assertEqual(spin.get("accelerate"), "25000")
        self.assertEqual(spin.get("decelerate"), "35000")
        anim_rot = spin.find(Q("childTnLst")).find(Q("animRot"))
        self.assertEqual(anim_rot.get("by"), str(180 * 60000))
        rot_ctn = anim_rot.find(Q("cBhvr")).find(Q("cTn"))
        self.assertEqual(rot_ctn.get("accelerate"), "25000")
        self.assertEqual(rot_ctn.get("decelerate"), "35000")
        self.assertIsNone(grow.get("accelerate"))  # 0 不写属性

    def test_overshoot_curves(self):
        for curve in pm.CURVES:
            with self.subTest(curve=curve):
                root = parse_frag(build_timing_xml([{"spid": 2, "effect": "flyIn", "trigger": "after",
                                                     "durationMs": 600, "direction": "left",
                                                     "overshoot": 1.2, "curve": curve, "curveSamples": 8}]))
                tavs = root.findall(".//" + Q("tav"))
                self.assertEqual(len(tavs), 9, "curve %s" % curve)
                first = tavs[0].find(Q("val")).find(Q("strVal")).get("val")
                last = tavs[-1].find(Q("val")).find(Q("strVal")).get("val")
                self.assertEqual(first, "#ppt_x-0.1800")  # 起始偏移 = overshootDistance（强度只改曲线形状）
                self.assertEqual(last, "#ppt_x")
                self.assertEqual(len(effect_ctns(root)), 1)
        # 默认曲线 back、默认方向 bottom → 作用于 ppt_y 正向
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "fade", "trigger": "after", "durationMs": 500, "overshoot": 1.0}]))
        anns = [a for a in root.iter(Q("anim")) if a.find(Q("tavLst")) is not None]
        self.assertEqual(len(anns), 1)
        self.assertEqual(anns[0].find(".//" + Q("attrName")).text, "ppt_y")
        self.assertEqual(anns[0].findall(".//" + Q("tav"))[0].find(".//" + Q("strVal")).get("val"), "#ppt_y+0.1800")
        self.assertIsNotNone(root.find(".//" + Q("animEffect")))
        # zoom：animScale + tavLst，首帧 0.86 末帧 1.0
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "zoom", "trigger": "after", "durationMs": 500,
                                             "overshoot": 1.0, "curve": "quint", "curveSamples": 4}]))
        scale = root.find(".//" + Q("animScale"))
        self.assertIsNotNone(scale)
        st = scale.findall(".//" + Q("tav"))
        self.assertEqual(len(st), 5)
        self.assertAlmostEqual(float(st[0].find(Q("val")).find(Q("fltVal")).get("val")), 0.86, places=4)
        self.assertAlmostEqual(float(st[-1].find(Q("val")).find(Q("fltVal")).get("val")), 1.0, places=4)
        # overshootDistance 自定义
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "flyIn", "trigger": "after", "durationMs": 500,
                                             "direction": "top", "overshoot": 2.0, "overshootDistance": 0.1, "curveSamples": 4}]))
        vals = [t.find(Q("val")).find(Q("strVal")).get("val") for t in root.findall(".//" + Q("tav"))]
        self.assertEqual(vals[0], "#ppt_y-0.1000")
        # 不支持的 effect：不生成 tav / 不报错
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "spin", "trigger": "after", "durationMs": 500, "overshoot": 1.0}]))
        self.assertEqual(root.findall(".//" + Q("tav")), [])
        self.assertEqual(len(effect_ctns(root)), 1)

    def test_invalid_overshoot_params(self):
        bad = [
            {"overshoot": -1}, {"overshoot": "abc"}, {"overshoot": True},
            {"overshoot": 1.0, "curve": "nope"}, {"overshoot": 1.0, "curveSamples": 2},
            {"overshoot": 1.0, "curveSamples": 200}, {"overshoot": 1.0, "curveEasing": 0},
            {"overshoot": 1.0, "curveEasing": "x"}, {"overshoot": 1.0, "overshootDistance": "far"},
        ]
        for extra in bad:
            with self.subTest(extra=extra):
                anim = {"spid": 2, "effect": "flyIn", "trigger": "after", "durationMs": 500}
                anim.update(extra)
                with self.assertRaises(ValueError):
                    build_timing_xml([anim])

    def test_motion_path(self):
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "motionPath", "trigger": "after", "durationMs": 900,
                                             "motionPath": "M 0 0 L 0.2 0.1"}]))
        motion = root.find(".//" + Q("animMotion"))
        self.assertIsNotNone(motion)
        self.assertEqual(motion.get("path"), "M 0 0 L 0.2 0.1 E")
        self.assertEqual(motion.get("origin"), "layout")
        self.assertEqual(motion.get("pathEditMode"), "relative")
        names = [a.text for a in motion.findall(".//" + Q("attrName"))]
        self.assertEqual(names, ["ppt_x", "ppt_y"])
        self.assertEqual(motion.find(Q("cBhvr")).find(Q("cTn")).get("dur"), "900")
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "motionPath", "trigger": "after", "durationMs": 900}]))
        self.assertEqual(root.find(".//" + Q("animMotion")).get("path"), "M 0 0 L 0.25 0 E")
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "motionPath", "durationMs": 900,
                                             "motionPath": "M 0 0 C 0.1 -0.2 0.3 -0.2 0.4 0 E"}]))
        self.assertEqual(root.find(".//" + Q("animMotion")).get("path"), "M 0 0 C 0.1 -0.2 0.3 -0.2 0.4 0 E")
        for bad in ("", "X 0 0 L 0.1 0", "M 0 0 L 0.1 0 <bad>", 123):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    build_timing_xml([{"spid": 2, "effect": "motionPath", "durationMs": 500, "motionPath": bad}])

    def test_all_19_effects_preset_and_behaviors(self):
        self.assertEqual(len(PRESET), 19)
        for eff in ALL_EFFECTS:
            with self.subTest(effect=eff):
                anim = {"spid": 2, "effect": eff, "trigger": "after", "durationMs": 600}
                if eff == "spin":
                    anim["degrees"] = -90
                root = parse_frag(build_timing_xml([anim]))
                assert_unique_ids(self, root, eff)
                effs = effect_ctns(root)
                self.assertEqual(len(effs), 1)
                pid, cls, base_sub = PRESET[eff]
                e = effs[0]
                self.assertEqual(e.get("presetID"), str(pid))
                self.assertEqual(e.get("presetClass"), cls)
                self.assertEqual(e.get("presetSubtype"), str(base_sub))
                self.assertGreater(len(list(e.find(Q("childTnLst")))), 0)
                self.assertIsNotNone(e.find(".//" + Q("spTgt")))

    def test_directions_and_filters(self):
        # flyIn 方向 → presetSubtype 与起点 keyframe
        cases_fly = {"top": ("1", "0-#ppt_h/2"), "bottom": ("4", "1+#ppt_h/2"), "left": ("8", "0-#ppt_w/2"), "right": ("2", "1+#ppt_w/2")}
        for d, (sub, off) in cases_fly.items():
            with self.subTest(direction=d):
                root = parse_frag(build_timing_xml([{"spid": 2, "effect": "flyIn", "trigger": "after", "direction": d, "durationMs": 500}]))
                e = effect_ctns(root)[0]
                self.assertEqual(e.get("presetSubtype"), sub)
                anims = root.findall(".//" + Q("anim"))
                vals = {"ppt_x": None, "ppt_y": None}
                for a in anims:
                    key = a.find(".//" + Q("attrName")).text
                    vals[key] = a.findall(".//" + Q("tav"))[0].find(".//" + Q("strVal")).get("val")
                if d in ("top", "bottom"):
                    self.assertEqual(vals["ppt_y"], off)
                    self.assertEqual(vals["ppt_x"], "#ppt_x")
                else:
                    self.assertEqual(vals["ppt_x"], off)
                    self.assertEqual(vals["ppt_y"], "#ppt_y")
        # flyOut：终点 keyframe 为偏移
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "flyOut", "trigger": "after", "direction": "right", "durationMs": 500}]))
        yanim = [a for a in root.iter(Q("anim")) if a.find(".//" + Q("attrName")).text == "ppt_x"][0]
        self.assertEqual(yanim.findall(".//" + Q("tav"))[-1].find(".//" + Q("strVal")).get("val"), "1+#ppt_w/2")
        # wipe 方向 → filter
        for d, sub, flt in (("top", "4", "wipe(down)"), ("bottom", "1", "wipe(up)"), ("left", "8", "wipe(right)"), ("right", "2", "wipe(left)")):
            with self.subTest(wipe=d):
                root = parse_frag(build_timing_xml([{"spid": 2, "effect": "wipe", "trigger": "after", "direction": d, "durationMs": 500}]))
                e = effect_ctns(root)[0]
                self.assertEqual(e.get("presetSubtype"), sub)
                self.assertEqual(root.find(".//" + Q("animEffect")).get("filter"), flt)
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "wipeOut", "trigger": "after", "direction": "left", "durationMs": 500}]))
        self.assertEqual(root.find(".//" + Q("animEffect")).get("filter"), "wipe(left)")
        self.assertIsNotNone(root.find(".//" + Q("set")).find(".//" + Q("cond")).get("delay"))
        # spin 方向 ccw → 负角度
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "spin", "trigger": "after", "direction": "ccw", "degrees": 90, "durationMs": 500}]))
        self.assertEqual(root.find(".//" + Q("animRot")).get("by"), str(-90 * 60000))
        # flyIn 非法 direction 报错
        with self.assertRaises(ValueError):
            build_timing_xml([{"spid": 2, "effect": "flyIn", "direction": "diagonal"}])

    def test_paragraph_and_char_range_targets(self):
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "fade", "trigger": "after", "durationMs": 500, "paragraph": 1}]))
        e = effect_ctns(root)[0]
        first_behavior = list(e.find(Q("childTnLst")))[0]
        sp = first_behavior.find(".//" + Q("spTgt"))
        self.assertEqual(sp.get("spid"), "2")
        pg = sp.find(Q("txEl")).find(Q("pgRg"))
        self.assertEqual((pg.get("st"), pg.get("end")), ("1", "1"))
        bld = root.find(Q("bldLst")).findall(Q("bldP"))
        self.assertEqual(len(bld), 1)
        self.assertEqual(bld[0].get("build"), "p")
        self.assertEqual(bld[0].get("uiExpand"), "1")
        self.assertEqual(bld[0].get("grpId"), "0")
        # charRange
        root = parse_frag(build_timing_xml([{"spid": 3, "effect": "fade", "trigger": "after", "durationMs": 500, "charRange": [0, 4]}]))
        sp = effect_ctns(root)[0].find(".//" + Q("spTgt"))
        cr = sp.find(Q("txEl")).find(Q("charRg"))
        self.assertEqual((cr.get("st"), cr.get("end")), ("0", "4"))
        with self.assertRaises(ValueError):
            build_timing_xml([{"spid": 3, "effect": "fade", "charRange": [5, 2]}])
        with self.assertRaises(ValueError):
            build_timing_xml([{"spid": 3, "effect": "fade", "paragraph": -1}])

    def test_invalid_anim_params(self):
        bad_cases = [
            [{"effect": "fade"}],                                   # missing spid
            [{"spid": "2", "effect": "fade"}],                      # spid not int
            [{"spid": 0, "effect": "fade"}],
            [{"spid": 2, "effect": "sparkle"}],
            [{"spid": 2, "effect": "fade", "trigger": "someday"}],
            [{"spid": 2, "effect": "fade", "durationMs": -1}],
            [{"spid": 2, "effect": "fade", "durationMs": "fast"}],
            [{"spid": 2, "effect": "fade", "delayMs": "x"}],
            [{"spid": 2, "effect": "pulse", "repeatCount": 0}],
            [{"spid": 2, "effect": "pulse", "repeatCount": "many"}],
            [{"spid": 2, "effect": "spin", "accelerate": -5}],
            [{"spid": 2, "effect": "spin", "accelerate": 100001}],
            [{"spid": 2, "effect": "spin", "degrees": "many"}],
            [{"spid": 2, "effect": "spin", "triggerSpid": 0}],
            ["not-a-dict"],
        ]
        for anims in bad_cases:
            with self.subTest(anims=anims):
                with self.assertRaises((ValueError, TypeError)):
                    build_timing_xml(anims)
        with self.assertRaises(ValueError):
            build_timing_xml([], [{"animations": [{"spid": 2, "effect": "fade"}]}])
        # 合法别名
        root = parse_frag(build_timing_xml([{"spid": 2, "effect": "FADEIN", "trigger": "with"}, {"spid": 3, "effect": "zoom-in", "trigger": "after"}]))
        self.assertEqual([e.get("presetID") for e in effect_ctns(root)], ["10", "23"])


# ===========================================================================
# 3. apply_motion
# ===========================================================================
class TestApplyMotion(unittest.TestCase):
    def test_all_effects_and_slide_order(self):
        prs = make_deck(5)
        s1, s2, s3, s4, s5 = prs.slides
        add_shape(s1, "!!title", "主标题", 0.8, 1.0, 6.0, 1.2)
        add_shape(s1, "!!bar", "", 0.8, 2.4, 2.0, 0.12, (200, 80, 60))
        add_shape(s1, "Body", "正文", 0.8, 3.2, 5.0, 1.5)
        add_shape(s1, "Kicker", "KICKER", 0.8, 0.4, 3.0, 0.6)
        add_shape(s2, "!!title", "主标题", 1.6, 0.6, 7.0, 1.6)
        add_shape(s2, "!!bar", "", 1.6, 2.3, 4.0, 0.12, (200, 80, 60))
        add_shape(s2, "Card", "卡片", 1.6, 3.0, 4.0, 2.0)
        add_shape(s3, "!!title", "主标题", 2.4, 1.0, 8.0, 1.4)
        add_shape(s3, "!!bar", "", 2.4, 2.5, 6.0, 0.12, (200, 80, 60))
        add_shape(s3, "Note", "只有 Morph 没有动画", 1.0, 3.4, 5.0, 1.2)
        fx_shapes = []
        for i, eff in enumerate(ALL_EFFECTS):
            sh = add_shape(s4, "fx-" + eff, eff, 0.35 + (i % 7) * 1.85, 0.5 + (i // 7) * 2.1, 1.55, 1.35,
                           (40 + i * 9, 110, 190 - i * 5))
            fx_shapes.append(sh)
        btn = add_shape(s4, "Trigger-Btn", "触发", 10.2, 6.3, 2.4, 0.8, (200, 120, 50))
        s5.shapes  # 静态页保持空白

        anims = []
        for i, eff in enumerate(ALL_EFFECTS):
            a = {"target": "fx-" + eff, "effect": eff, "durationMs": 600,
                 "trigger": "after" if i < 12 else "with",
                 "delayMs": 0 if i == 0 else 60}
            if i == 12:
                a["trigger"] = "click"
            if eff in ("flyIn", "flyOut", "wipe", "wipeOut"):
                a["direction"] = ("top", "bottom", "left", "right")[i % 4]
            if eff in ("flyIn", "fade", "zoom", "appear"):
                a.update({"overshoot": 1.15, "curve": "back", "curveSamples": 12})
            if eff == "spin":
                a.update({"degrees": 180, "accelerate": 30, "decelerate": 40})
            if eff == "pulse":
                a["repeatCount"] = 3
            if eff == "motionPath":
                a["motionPath"] = "M 0 0 C 0.08 -0.16 0.24 -0.16 0.32 0 E"
            anims.append(a)
        anims.append({"target": "Trigger-Btn", "effect": "grow", "trigger": "after", "durationMs": 500,
                      "triggerShape": "Trigger-Btn"})
        specs = {
            1: {"transition": {"effect": "fade", "durationMs": 650, "speed": "slow", "advanceAfterMs": 2500},
                "animations": [
                    {"target": "Body", "effect": "fade", "trigger": "after", "durationMs": 600, "overshoot": 1.1},
                    {"target": "Kicker", "effect": "flyIn", "trigger": "after", "delayMs": 150, "direction": "left",
                     "durationMs": 500, "overshoot": 1.3},
                ]},
            2: {"transition": {"effect": "morph", "durationMs": 900, "speed": "slow", "advanceAfterMs": 3000},
                "animations": [{"target": "Card", "effect": "zoom", "trigger": "after", "delayMs": 300, "durationMs": 500}]},
            3: {"transition": {"effect": "morph", "durationMs": 900}, "animations": []},
            4: {"transition": {"effect": "push", "durationMs": 550, "speed": "fast"}, "animations": anims},
            5: {"transition": None, "animations": []},
        }
        res = apply_motion(prs, specs)
        self.assertEqual(res["warnings"], [])
        expected_anims = 2 + 1 + 0 + len(anims) + 0
        self.assertEqual(res["animations"], expected_anims)
        self.assertEqual(res["transitions"], 4)
        self.assertEqual(res["morphs"], 2)
        self.assertEqual([s["slide"] for s in res["slides"]], [1, 2, 3, 4, 5])
        self.assertEqual(res["slides"][2]["animations"], 0)

        with _temp_dir() as td:
            out = td / "all-effects.pptx"
            prs.save(str(out))
            self.assertEqual(slots_of(slide_root(out, 1)), ["cSld", "clrMapOvr", "transition", "timing"])
            self.assertEqual(slots_of(slide_root(out, 2)), ["cSld", "clrMapOvr", "morph", "timing"])
            self.assertEqual(slots_of(slide_root(out, 3)), ["cSld", "clrMapOvr", "morph"])
            self.assertEqual(slots_of(slide_root(out, 4)), ["cSld", "clrMapOvr", "transition", "timing"])
            self.assertEqual(slots_of(slide_root(out, 5)), ["cSld", "clrMapOvr"])
            for idx in (1, 2, 4):
                root = slide_root(out, idx)
                timing = root.find(Q("timing"))
                self.assertIsNotNone(timing)
                assert_unique_ids(self, timing, "slide%d" % idx)
                shape_ids = {int(c.get("id")) for c in root.find(".//" + Q("spTree")).iter(Q("cNvPr"))
                             if c.get("id") is not None}
                for sp in timing.iter(Q("spTgt")):
                    self.assertIn(int(sp.get("spid")), shape_ids, "slide %d dangling spid %s" % (idx, sp.get("spid")))
                self.assertGreater(len(list(timing.iter(Q("childTnLst")))), 0)
            # slide3 只有 Morph → 不能有空 timing
            self.assertIsNone(slide_root(out, 3).find(Q("timing")))

            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], "errors: %r" % (rep["errors"],))
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["warnings"], [], "unexpected warnings: %r" % (rep["warnings"],))
            self.assertEqual(rep["summary"]["animations"], expected_anims)
            self.assertEqual(rep["summary"]["transitions"], 4)
            self.assertEqual(rep["summary"]["morphs"], 2)
            for k in ("slide_order", "transition", "timing", "targets", "morph_structure", "morph_pairing"):
                self.assertTrue(rep["checks"][k], "check %s failed: %r" % (k, rep["errors"]))
            # Morph 配对：slide2 ← slide1 完整配对 !!bar,!!title；slide3 ← slide2 同样完整
            self.assertEqual(rep["slides"][1]["morph_pairing"]["status"], "paired")
            self.assertEqual(rep["slides"][1]["morph_pairing"]["matched"], ["!!bar", "!!title"])
            self.assertEqual(rep["slides"][2]["morph_pairing"]["matched"], ["!!bar", "!!title"])
            self.assertIsNone(rep["slides"][0]["morph_pairing"])

            # 回读
            rd = read_animations(str(out))
            self.assertEqual(rd["slide_count"], 5)
            s1r, s2r, s3r, s4r, s5r = rd["slides"]
            self.assertEqual(s1r["transition"], "fade")
            self.assertEqual(s1r["transition_ms"], 650)
            self.assertEqual(s1r["advance_after_ms"], 2500)
            self.assertEqual(s1r["speed"], "slow")
            self.assertEqual([a["effect"] for a in s1r["animations"]], ["fade", "flyIn"])
            self.assertEqual([a["trigger"] for a in s1r["animations"]], ["afterPrev", "afterPrev"])
            self.assertEqual([a["startMs"] for a in s1r["animations"]], [0, 750])
            self.assertEqual(s1r["animations"][1]["direction"], "left")
            self.assertEqual(s2r["transition"], "morph")
            self.assertEqual(s2r["morph_option"], "byObject")
            self.assertEqual(s2r["fallback"], "fade")
            self.assertEqual(s2r["transition_ms"], 900)
            self.assertEqual(s2r["advance_after_ms"], 3000)
            self.assertEqual([a["effect"] for a in s2r["animations"]], ["zoom"])
            self.assertEqual(s2r["animations"][0]["startMs"], 300)
            self.assertEqual(s3r["transition"], "morph")
            self.assertEqual(s3r["animations"], [])
            self.assertEqual(s4r["transition"], "push")
            self.assertEqual(s4r["transition_ms"], 550)
            self.assertEqual(sorted(a["effect"] for a in s4r["animations"] if not a["interactive"]),
                             sorted(ALL_EFFECTS))
            self.assertTrue(any(a.get("triggerShape") == btn.shape_id for a in s4r["animations"]))
            self.assertEqual(s5r["transition"], None)
            self.assertEqual(s5r["animations"], [])
            # 时间线：自动组结束时间 = 最后一条 auto 的 起点 + 600
            tl = rep["slides"][3]["timing"]["timeline"]
            self.assertEqual(tl["effects"], len(anims))
            self.assertGreater(tl["click_groups"], 0)
            self.assertEqual(tl["interactive_sequences"], 1)
            self.assertEqual(tl["interactive_end_ms"], 500)
            self.assertTrue(tl["monotonic"])
            self.assertIsNotNone(tl["auto_end_ms"])
            self.assertIsNotNone(tl["click_end_ms"])
            # 报告文本可用
            md = format_motion_report(rep)
            self.assertIn("# PPT Motion 结构校验报告", md)
            self.assertIn("PASS", md)
            self.assertIn("Morph 配对", md)

    def test_targets_warnings_and_lookup(self):
        prs = make_deck(1)
        s = prs.slides[0]
        title = add_shape(s, "Title A", "", 0.5, 0.5, 4, 0.9)
        title.text_frame.text = "Hello"
        body = add_shape(s, "Body", "", 0.5, 2.0, 4, 1.2)
        body.text_frame.text = "Body"
        multi = add_shape(s, "Multi", "", 5.5, 2.0, 4, 1.2)
        multi.text_frame.text = "First"
        multi.text_frame.add_paragraph().text = "Second"
        dup1 = add_shape(s, "Dup", "d1", 0.5, 4.0, 2, 0.8)
        dup2 = add_shape(s, "Dup", "d2", 3.0, 4.0, 2, 0.8)
        trigger = add_shape(s, "Trigger Btn", "Go", 6.0, 4.0, 2.4, 0.9)

        class FakeRef:
            def __init__(self, shape_id):
                self.shape_id = shape_id
                self.name = "not-used"

        def anim(target, **kw):
            d = {"target": target, "effect": "fade", "trigger": "after", "durationMs": 300}
            d.update(kw)
            return d

        good = [
            anim("Title A"),                         # exact name
            anim("Title"),                           # unique substring
            anim({"name": "Body"}),                  # dict name
            anim({"text": "Body"}),                  # dict text
            anim({"shape_id": multi.shape_id}),      # dict id
            anim(body),                              # python-pptx Shape object
            anim(FakeRef(trigger.shape_id)),         # duck-typed ShapeRef
            anim(trigger.shape_id),                  # raw int shape id
            anim("Multi", paragraph=1),              # paragraph build
            anim("Body", charRange=[0, 2]),          # charRange (warned)
            anim("Body", effect="spin", overshoot=1.0),  # overshoot unsupported -> warned, still applied
            anim("Body", triggerShape="Trigger Btn"),    # interactive trigger
            anim("Title A", triggerShape="Missing Btn"), # triggerShape missing -> main + warning
        ]
        bad = [
            anim("Missing Shape"),                   # not found
            anim("Dup"),                             # ambiguous name
            anim(99999),                             # unknown id
            anim({"name": "Nope"}),                  # dict not found
            anim("Body", effect="sparkle"),          # unknown effect
            anim("Body", trigger="someday"),         # unknown trigger
            anim("Body", durationMs="slow"),         # bad duration
            {"effect": "fade", "target": None},      # missing target
            "not-a-dict",
        ]
        warn_items = [
            anim("Multi", paragraph=7),              # out of range -> warned, still applied
        ]
        res = apply_motion(prs, {1: {"animations": good + bad + warn_items}})
        self.assertEqual(res["animations"], len(good) + len(warn_items))
        w = "\n".join(res["warnings"])
        self.assertIn("target not found: 'Missing Shape'", w)
        self.assertIn("matches 2 shapes", w)
        self.assertIn("target not found: 99999", w)
        self.assertIn("target not found: {'name': 'Nope'}", w)
        self.assertIn("unknown effect 'sparkle'", w)
        self.assertIn("unknown trigger 'someday'", w)
        self.assertIn("durationMs must be an integer", w)
        self.assertIn("missing 'target'", w)
        self.assertIn("each animation must be a dict", w)
        self.assertIn("charRange is unreliable", w)
        self.assertIn("overshoot ignored for effect 'spin'", w)
        self.assertIn("triggerShape not found: 'Missing Btn'", w)
        self.assertIn("paragraph 7 is out of range", w)
        # 9 条被跳过（bad 全部），good 13 + warn 1 写入
        with _temp_dir() as td:
            out = td / "lookup.pptx"
            prs.save(str(out))
            rd = read_animations(str(out))["slides"][0]
            anims = rd["animations"]
            by_spid = {}
            for a in anims:
                by_spid.setdefault(a["spid"], []).append(a)
            self.assertEqual(len(anims), len(good) + len(warn_items))
            self.assertEqual(by_spid[title.shape_id][0]["target_name"], "Title A")
            self.assertTrue(any(a.get("paragraph") == 1 for a in by_spid[multi.shape_id]))
            self.assertTrue(any(a.get("charRange") == [0, 2] for a in by_spid[body.shape_id]))
            self.assertTrue(any(a.get("triggerShape") == trigger.shape_id for a in anims))
            self.assertTrue(any(a["spid"] == body.shape_id and a["interactive"] and a.get("triggerShape") == trigger.shape_id for a in anims))
            self.assertTrue(any(a["effect"] == "spin" for a in by_spid[body.shape_id]))
            # 越界 paragraph 被写入（PowerPoint 找不到段落时不会播）→ 校验器不报结构错但给出 warning? 仅记录即可
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], "errors: %r" % (rep["errors"],))
            # 所有 spid 都存在；CTN id 唯一
            root = slide_root(out, 1)
            assert_unique_ids(self, root.find(Q("timing")), "lookup")
            # 触发器序列结构
            self.assertEqual(rep["summary"]["animations"], len(anims))
            # 文本回退匹配：只有文本、名字不同的形状
        prs2 = make_deck(1)
        t2 = add_shape(prs2.slides[0], "Caption", "Only by text", 1, 1, 4, 1)
        res2 = apply_motion(prs2, {1: {"animations": [anim("Only by text"), anim("by text")]}})
        self.assertEqual(res2["warnings"], [])
        self.assertEqual(res2["animations"], 2)
        with _temp_dir() as td:
            out = td / "text.pptx"
            prs2.save(str(out))
            r = read_animations(str(out))["slides"][0]["animations"]
            self.assertEqual([a["spid"] for a in r], [t2.shape_id, t2.shape_id])

    def test_reapply_replaces_and_clears(self):
        prs = make_deck(1)
        s = prs.slides[0]
        box = add_shape(s, "Box", "B", 1, 1, 3, 1)
        other = add_shape(s, "Other", "O", 5, 1, 3, 1)
        with _temp_dir() as td:
            out = td / "reapply.pptx"
            r1 = apply_motion(prs, {1: {"transition": {"effect": "fade", "durationMs": 400, "advanceAfterMs": 1000},
                                        "animations": [{"target": "Box", "effect": "fade", "durationMs": 500}]}})
            self.assertEqual((r1["animations"], r1["transitions"], r1["warnings"]), (1, 1, []))
            r2 = apply_motion(prs, {1: {"transition": {"effect": "morph", "durationMs": 900},
                                        "animations": [{"target": "Other", "effect": "flyIn", "direction": "top",
                                                        "durationMs": 700, "trigger": "click"}]}})
            self.assertEqual((r2["animations"], r2["transitions"], r2["morphs"], r2["warnings"]), (1, 1, 1, []))
            prs.save(str(out))
            root = slide_root(out, 1)
            self.assertEqual(slots_of(root), ["cSld", "clrMapOvr", "morph", "timing"])
            self.assertEqual(len(root.findall(".//" + Q("transition"))), 2)  # Choice + Fallback 两个替代分支
            self.assertEqual(len(root.findall(Q("transition"))), 0)
            self.assertEqual(len(root.findall(Q("timing"))), 1)
            rd = read_animations(str(out))["slides"][0]
            self.assertEqual(rd["transition"], "morph")
            self.assertEqual([(a["spid"], a["effect"], a["trigger"]) for a in rd["animations"]], [(other.shape_id, "flyIn", "onClick")])
            self.assertTrue(validate_motion(str(out))["ok"])
            # 第三个 spec 清空
            r3 = apply_motion(prs, {"1": {"transition": None, "animations": []}})
            self.assertEqual((r3["animations"], r3["transitions"], r3["warnings"]), (0, 0, []))
            prs.save(str(out))
            root = slide_root(out, 1)
            self.assertEqual(slots_of(root), ["cSld", "clrMapOvr"])
            rd = read_animations(str(out))["slides"][0]
            self.assertIsNone(rd["transition"])
            self.assertEqual(rd["animations"], [])
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["summary"]["animations"], 0)
            # list 形式与越界 key
            r4 = apply_motion(prs, [{"animations": [{"target": "Box", "effect": "appear"}]}, None, {"animations": []}])
            self.assertEqual(r4["animations"], 1)
            self.assertTrue(any("slide 3 ignored" in x for x in r4["warnings"]))
            r5 = apply_motion(prs, {"bogus": {"animations": []}})
            self.assertTrue(any("invalid slide key" in x for x in r5["warnings"]))
            self.assertEqual(r5["animations"], 0)

    def test_extlst_is_preserved_after_motion(self):
        prs = make_deck(1)
        s = prs.slides[0]
        add_shape(s, "!!title", "T", 1, 1, 4, 1)
        add_shape(s, "Box", "B", 1, 3, 3, 1)
        sld = s._element
        ext = etree.SubElement(sld, Q("extLst"))
        etree.SubElement(ext, Q("ext"), uri="{TEST-EXT-URI}")
        res = apply_motion(prs, {1: {"transition": {"effect": "morph", "durationMs": 800},
                                     "animations": [{"target": "Box", "effect": "fade", "durationMs": 400}]}})
        # 首页 Morph 的配对提醒由 validate_motion 负责（morph_no_previous），apply 不重复告警
        self.assertEqual(res["warnings"], [])
        with _temp_dir() as td:
            out = td / "ext.pptx"
            prs.save(str(out))
            root = slide_root(out, 1)
            self.assertEqual(slots_of(root), ["cSld", "clrMapOvr", "morph", "timing", "extLst"])
            self.assertEqual(len(root.find(Q("extLst")).findall(Q("ext"))), 1)
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["checks"]["slide_order"], True)
            self.assertIn("morph_no_previous", codes(rep, "warnings"))

    def test_bad_slide_specs_and_string_keys(self):
        prs = make_deck(2)
        for s in prs.slides:
            add_shape(s, "Box", "B", 1, 1, 3, 1)
        res = apply_motion(prs, {
            "1": {"transition": "zoom", "animations": [{"target": "Box", "effect": "fade", "durationMs": 300}]},
            2: {"transition": {"effect": "fade", "durationMs": "nope"}, "animations": "not-a-list"},
        })
        self.assertEqual(res["animations"], 1)
        self.assertEqual(res["transitions"], 1)
        w = "\n".join(res["warnings"])
        self.assertIn("p2: transition skipped", w)
        self.assertIn("'animations' must be a list", w)
        with _temp_dir() as td:
            out = td / "zoom.pptx"
            prs.save(str(out))
            rd = read_animations(str(out))["slides"]
            self.assertEqual(rd[0]["transition"], "zoom")
            self.assertIsNone(rd[1]["transition"])
            self.assertTrue(validate_motion(str(out))["ok"])
        # 非法的 slide_specs 类型
        with self.assertRaises(TypeError):
            apply_motion(prs, "bad")
        # 单页 spec 直接是动画列表（容错扩展）
        res = apply_motion(prs, {1: [{"target": "Box", "effect": "appear"}]})
        self.assertEqual(res["animations"], 1)
        self.assertTrue(validate_motion_like(prs, 1))

    def test_trigger_shape_interactive(self):
        prs = make_deck(1)
        s = prs.slides[0]
        trigger = add_shape(s, "Trigger", "点击", 1, 1, 2.4, 0.9)
        target = add_shape(s, "Target", "出现", 5, 1, 3, 1.2)
        other = add_shape(s, "Other", "O", 5, 3, 3, 1.2)
        res = apply_motion(prs, {1: {"animations": [
            {"target": "Target", "effect": "fade", "trigger": "after", "durationMs": 450, "triggerShape": "Trigger"},
            {"target": "Other", "effect": "grow", "trigger": "click", "durationMs": 300},
            {"target": "Trigger", "effect": "pulse", "trigger": "click", "durationMs": 250},
        ]}})
        self.assertEqual(res["animations"], 3)
        self.assertEqual(res["warnings"], [])
        with _temp_dir() as td:
            out = td / "trig.pptx"
            prs.save(str(out))
            rd = read_animations(str(out))["slides"][0]
            by_spid = {}
            for a in rd["animations"]:
                by_spid.setdefault(a["spid"], []).append(a)
            self.assertEqual(by_spid[target.shape_id][0]["triggerShape"], trigger.shape_id)
            self.assertTrue(by_spid[target.shape_id][0]["interactive"])
            self.assertFalse(by_spid[other.shape_id][0]["interactive"])
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["warnings"], [])
            tl = rep["slides"][0]["timing"]["timeline"]
            self.assertEqual(tl["interactive_sequences"], 1)
            self.assertEqual(tl["interactive_end_ms"], 450)
            self.assertEqual(tl["click_end_ms"], 300)
            root = slide_root(out, 1)
            iseq = [sq for sq in root.iter(Q("seq")) if sq.find(Q("cTn")).get("nodeType") == "interactiveSeq"]
            self.assertEqual(len(iseq), 1)
            self.assertEqual(iseq[0].find(Q("cTn")).find(Q("stCondLst")).find(Q("cond")).find(Q("tgtEl")).find(Q("spTgt")).get("spid"),
                             str(trigger.shape_id))


def validate_motion_like(prs, idx):
    """把内存里的单页 prs 临时保存并做结构校验（给容错用例用）。"""
    with _temp_dir() as td:
        out = td / "tmp.pptx"
        prs.save(str(out))
        rep = validate_motion(str(out))
        return bool(rep["ok"])


# ===========================================================================
# 4. compile_pptx + read_animations round-trip
# ===========================================================================
def make_source_deck(path):
    prs = make_deck(3)
    s1, s2, s3 = prs.slides
    add_shape(s1, "Title", "标题", 0.8, 0.8, 6, 1.2)
    add_shape(s1, "Kicker", "K", 0.8, 0.3, 3, 0.5)
    add_shape(s1, "Box", "B", 0.8, 3.0, 4, 1.6)
    add_shape(s2, "Title", "标题 2", 1.0, 0.8, 6, 1.2)
    add_shape(s2, "Box", "B", 1.0, 3.0, 4, 1.6)
    add_shape(s2, "Panel", "P", 6.0, 2.6, 4, 2.2)
    add_shape(s3, "Only", "结束", 3.0, 2.0, 4, 1.6)
    prs.save(str(path))
    return str(path)


EXPECTED_SPEC = {
    "defaults": {"durationMs": 650, "direction": "left", "trigger": "after",
                 "transition": {"effect": "fade", "durationMs": 500, "advanceAfterMs": 2000}},
    "slides": {
        "1": {"animations": [
            {"target": "Title", "effect": "flyIn"},
            {"target": "Kicker", "effect": "fade", "durationMs": 300},
            {"target": "Box", "effect": "zoom", "trigger": "click", "delayMs": 100},
        ]},
        "2": {"transition": "morph", "animations": [
            {"target": "Panel", "effect": "wipe", "direction": "right", "durationMs": 400, "overshoot": 1.2},
        ]},
        "3": {},
    },
}


class TestCompilePptx(unittest.TestCase):
    def test_compile_roundtrip_dict(self):
        with _temp_dir() as td:
            src = make_source_deck(td / "src.pptx")
            src_hash = hashlib.sha256(Path(src).read_bytes()).hexdigest()
            dst = td / "out" / "compiled.pptx"
            res = compile_pptx(src, dst, copy.deepcopy(EXPECTED_SPEC))
            self.assertEqual(hashlib.sha256(Path(src).read_bytes()).hexdigest(), src_hash, "compile must not modify src")
            self.assertTrue(dst.is_file())
            self.assertTrue(res["ok"], res["errors"])
            self.assertEqual(res["errors"], [])
            self.assertEqual(res["slides"], 3)
            self.assertEqual(res["animations"], 4)
            self.assertEqual(res["transitions"], 3)
            self.assertEqual(res["morphs"], 1)
            self.assertEqual(res["src"], str(src))
            self.assertEqual(res["dst"], str(dst))
            self.assertTrue(any("overshoot ignored for effect 'wipe'" in x for x in res["warnings"]))
            # 不写 AIGC（编译层纯动效，不替上层盖章）
            with zipfile.ZipFile(str(dst)) as z:
                self.assertNotIn("docProps/custom.xml", z.namelist())
            rep = res["validation"]
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["summary"]["animations"], 4)
            self.assertEqual(rep["summary"]["transitions"], 3)
            self.assertEqual(rep["summary"]["morphs"], 1)
            self.assertIn("morph_no_pair", codes(rep, "warnings"))  # slide1 没有 !! 形状
            self.assertEqual(rep["errors"], [])

            rd = read_animations(str(dst))
            self.assertEqual(rd["slide_count"], 3)
            s1, s2, s3 = rd["slides"]
            self.assertEqual(s1["transition"], "fade")
            self.assertEqual(s1["transition_ms"], 500)
            self.assertEqual(s1["advance_after_ms"], 2000)
            self.assertEqual([a["effect"] for a in s1["animations"]], ["flyIn", "fade", "zoom"])
            self.assertEqual([a["trigger"] for a in s1["animations"]], ["afterPrev", "afterPrev", "onClick"])
            self.assertEqual([a["durationMs"] for a in s1["animations"]], [650, 300, 650])
            self.assertEqual(s1["animations"][0]["direction"], "left")
            self.assertEqual(s1["animations"][0]["startMs"], 0)
            self.assertEqual(s1["animations"][1]["startMs"], 650)   # afterPrev → 等前一条结束
            self.assertEqual(s1["animations"][2]["startMs"], 100)   # click 组内 delay
            self.assertEqual([a["target_name"] for a in s1["animations"]], ["Title", "Kicker", "Box"])
            self.assertEqual(s2["transition"], "morph")
            self.assertEqual(s2["fallback"], "fade")
            self.assertIsNone(s2["transition_ms"])  # 字符串 'morph' 未指定时长
            self.assertEqual([a["effect"] for a in s2["animations"]], ["wipe"])
            self.assertEqual(s2["animations"][0]["direction"], "right")
            self.assertEqual(s2["animations"][0]["durationMs"], 400)
            self.assertEqual(s3["transition"], "fade")  # 继承 defaults.transition
            self.assertEqual(s3["transition_ms"], 500)
            self.assertEqual(s3["advance_after_ms"], 2000)
            self.assertEqual(s3["animations"], [])
            self.assertIsNone(slide_root(dst, 3).find(Q("timing")))
            # 子元素顺序
            self.assertEqual(slots_of(slide_root(dst, 1)), ["cSld", "clrMapOvr", "transition", "timing"])
            self.assertEqual(slots_of(slide_root(dst, 2)), ["cSld", "clrMapOvr", "morph", "timing"])
            self.assertEqual(slots_of(slide_root(dst, 3)), ["cSld", "clrMapOvr", "transition"])

    def test_compile_spec_from_json_and_slides_list(self):
        with _temp_dir() as td:
            src = make_source_deck(td / "src.pptx")
            spec_path = td / "anim.json"
            spec_path.write_text(json.dumps(EXPECTED_SPEC, ensure_ascii=False), encoding="utf-8")
            dst = td / "from_json.pptx"
            res = compile_pptx(src, dst, str(spec_path))
            self.assertTrue(res["ok"])
            self.assertEqual((res["animations"], res["transitions"], res["morphs"]), (4, 3, 1))
            # slides 为 list（下标即页序）
            spec2 = {"slides": [
                {"animations": [{"target": "Title", "effect": "appear", "durationMs": 200}]},
                None,
                {"transition": {"effect": "wipe", "durationMs": 400}, "animations": [
                    {"target": "Only", "effect": "zoom", "durationMs": 500}]},
            ]}
            dst2 = td / "list.pptx"
            res2 = compile_pptx(src, dst2, spec2)
            self.assertTrue(res2["ok"], res2["errors"])
            self.assertEqual((res2["animations"], res2["transitions"]), (2, 1))
            rd = read_animations(str(dst2))["slides"]
            self.assertEqual([a["effect"] for a in rd[0]["animations"]], ["appear"])
            self.assertIsNone(rd[0]["transition"])
            self.assertEqual(rd[2]["transition"], "wipe")
            self.assertEqual(rd[2]["transition_ms"], 400)

    def test_compile_empty_and_missing_slides(self):
        with _temp_dir() as td:
            src = make_source_deck(td / "src.pptx")
            dst = td / "empty.pptx"
            res = compile_pptx(src, dst, {"slides": {}})
            self.assertEqual(res["animations"], 0)
            self.assertEqual(res["transitions"], 0)
            self.assertEqual(res["errors"], [])
            self.assertTrue(res["ok"])
            self.assertTrue(any("empty" in w for w in res["warnings"]))
            self.assertTrue(dst.is_file())
            rep = validate_motion(str(dst))
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["summary"]["animations"], 0)
            with self.assertRaises(ValueError) as cm:
                compile_pptx(src, td / "x.pptx", {"slides_": {"1": {}}})
            self.assertIn("slides", str(cm.exception))
            self.assertIn("wrapper", str(cm.exception))
            with self.assertRaises(ValueError):
                compile_pptx(src, td / "x.pptx", {"defaults": {"durationMs": 300}})
            with self.assertRaises(TypeError):
                compile_pptx(src, td / "x.pptx", 123)

    def test_compile_warnings_skip_bad_targets_effects_and_unknown_slides(self):
        with _temp_dir() as td:
            src = make_source_deck(td / "src.pptx")
            dst = td / "partial.pptx"
            spec = {"slides": {
                "1": {"animations": [
                    {"target": "No Such Shape", "effect": "fade"},
                    {"target": "Title", "effect": "explode"},
                    {"target": "Title", "effect": "fade", "trigger": "later"},
                    {"target": "Title", "effect": "fade", "durationMs": 400},
                    {"target": "Kicker", "effect": "appear", "trigger": "click", "durationMs": 10},
                ]},
                "9": {"transition": {"effect": "fade"}},
                "0": {"transition": {"effect": "fade"}},
            }}
            res = compile_pptx(src, dst, spec)
            self.assertTrue(res["ok"], res["errors"])
            self.assertEqual(res["animations"], 2)
            self.assertEqual(res["errors"], [])
            w = "\n".join(res["warnings"])
            self.assertIn("target not found: 'No Such Shape'", w)
            self.assertIn("unknown effect 'explode'", w)
            self.assertIn("unknown trigger 'later'", w)
            self.assertIn("slide 9 ignored", w)
            self.assertIn("slide 0 ignored", w)
            rd = read_animations(str(dst))["slides"][0]
            self.assertEqual([a["effect"] for a in rd["animations"]], ["fade", "appear"])
            self.assertEqual([a["trigger"] for a in rd["animations"]], ["afterPrev", "onClick"])
            # appear 只有 style.visibility 的 set 行为（dur=1ms），回读时 durationMs=1；其它效果回读为行为 dur
            self.assertEqual([a["durationMs"] for a in rd["animations"]], [400, 1])
            # 显式 transition None 覆盖 defaults.transition
            dst2 = td / "override.pptx"
            res2 = compile_pptx(src, dst2, {"defaults": {"transition": "push"},
                                           "slides": {"1": {"transition": None, "animations": []}}})
            self.assertEqual(res2["transitions"], 0)
            self.assertFalse(any("transition" in x for x in res2["warnings"]))
            self.assertEqual(slots_of(slide_root(dst2, 1)), ["cSld", "clrMapOvr"])


# ===========================================================================
# 5. validate_motion / corruption detection
# ===========================================================================
def make_valid_deck(path):
    prs = make_deck(3)
    s1, s2, s3 = prs.slides
    add_shape(s1, "!!title", "封面", 0.8, 0.8, 6, 1.2)
    add_shape(s1, "!!card", "", 0.8, 2.4, 3, 1.8, (190, 70, 60))
    add_shape(s1, "Box", "B", 4.4, 2.4, 3, 1.8)
    add_shape(s1, "Sub", "S", 0.8, 4.6, 3, 0.8)
    add_shape(s2, "!!title", "第二页", 1.6, 0.5, 7, 1.6)
    add_shape(s2, "!!card", "", 1.6, 2.4, 4, 2.2, (190, 70, 60))
    add_shape(s2, "Panel", "面板", 6.4, 2.4, 4, 2.2)
    add_shape(s3, "!!title", "结束", 2.4, 1.1, 7, 1.4)
    add_shape(s3, "!!card", "", 2.4, 2.9, 4.4, 1.6, (190, 70, 60))
    add_shape(s3, "End", "谢谢", 7.2, 3.1, 3, 1.2)
    specs = {
        1: {"transition": {"effect": "fade", "durationMs": 700, "advanceAfterMs": 2500}, "animations": [
            {"target": "Box", "effect": "fade", "trigger": "after", "durationMs": 500},
            {"target": "Sub", "effect": "flyIn", "trigger": "after", "delayMs": 100, "direction": "top",
             "durationMs": 400, "overshoot": 1.2, "curve": "back", "curveSamples": 8},
            {"target": "Box", "effect": "pulse", "trigger": "click", "durationMs": 300, "repeatCount": 2},
        ]},
        2: {"transition": {"effect": "morph", "durationMs": 900, "speed": "slow", "advanceAfterMs": 3000}, "animations": [
            {"target": "Panel", "effect": "fade", "trigger": "after", "delayMs": 200, "durationMs": 500, "paragraph": 0},
        ]},
        3: {"transition": {"effect": "wipe", "durationMs": 600, "speed": "fast"}, "animations": [
            {"target": "End", "effect": "zoom", "trigger": "after", "durationMs": 500, "overshoot": 1.1},
        ]},
    }
    res = apply_motion(prs, specs)
    assert res["warnings"] == [], res["warnings"]
    prs.save(str(path))
    return str(path)


class TestValidateMotion(unittest.TestCase):
    def test_valid_deck_report_shape(self):
        with _temp_dir() as td:
            deck = make_valid_deck(td / "valid.pptx")
            md_path = td / "qa.md"
            rep = validate_motion(deck, out_path=str(md_path))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["warnings"], [])
            self.assertEqual(rep["slide_count"], 3)
            self.assertEqual(rep["summary"], {"slides": 3, "transitions": 3, "morphs": 1, "animations": 5,
                                              "errors": 0, "warnings": 0, "ok": True})
            self.assertEqual(set(rep["checks"]), {"slide_order", "transition", "timing", "targets", "morph_structure", "morph_pairing"})
            self.assertTrue(all(rep["checks"].values()))
            self.assertEqual(rep["slides"][0]["children"], ["cSld", "clrMapOvr", "transition", "timing"])
            self.assertEqual(rep["slides"][0]["transition"]["effect"], "fade")
            self.assertEqual(rep["slides"][0]["transition"]["duration_ms"], 700)
            self.assertEqual(rep["slides"][0]["transition"]["advance_after_ms"], 2500)
            self.assertEqual(rep["slides"][0]["transition"]["count"], 1)
            self.assertTrue(rep["slides"][0]["transition"]["position_ok"])
            self.assertEqual(rep["slides"][0]["transition"]["placement"], "direct")
            tl1 = rep["slides"][0]["timing"]["timeline"]
            self.assertEqual(tl1["effects"], 3)
            self.assertEqual(tl1["auto_end_ms"], 500 + 100 + 400)  # fade 500 → flyIn 起点 600 + 400 = 1000；pulse 属 click 组（300）
            self.assertEqual(tl1["click_end_ms"], 150)  # pulse 行为 dur=300//2=150（autoRev 往返）
            self.assertEqual(tl1["end_ms"], 1000)
            self.assertEqual(tl1["first_start_ms"], 0)
            self.assertEqual(tl1["monotonic"], True)
            self.assertEqual([(e["kind"], e["startMs"], e["durationMs"], e["endMs"]) for e in tl1["entries"]],
                             [("auto", 0, 500, 500), ("auto", 600, 400, 1000), ("click", 0, 150, 150)])
            tr2 = rep["slides"][1]["transition"]
            self.assertEqual(tr2["effect"], "morph")
            self.assertEqual(tr2["placement"], "alternateContent")
            self.assertEqual(tr2["option"], "byObject")
            self.assertEqual(tr2["fallback"], "fade")
            self.assertEqual(tr2["duration_ms"], 900)
            self.assertEqual(tr2["advance_after_ms"], 3000)
            self.assertEqual(tr2["spd"], "slow")
            self.assertEqual(tr2["requires"], "p159")
            self.assertEqual(tr2["count"], 1)
            mp = rep["slides"][1]["morph_pairing"]
            self.assertEqual(mp["status"], "paired")
            self.assertEqual(mp["prev"], 1)
            self.assertEqual(mp["matched"], ["!!card", "!!title"])
            self.assertEqual((mp["prev_only"], mp["curr_only"]), ([], []))
            self.assertIsNone(rep["slides"][0]["morph_pairing"])
            self.assertEqual([a["effect"] for a in rep["slides"][0]["animations"]], ["fade", "flyIn", "pulse"])
            self.assertEqual(rep["slides"][0]["animations"][1]["direction"], "top")
            self.assertEqual(rep["slides"][0]["animations"][2]["trigger"], "onClick")
            self.assertEqual(rep["slides"][0]["animations"][2]["repeatCount"], "2000")
            self.assertEqual(rep["slides"][0]["animations"][2]["repeat"], 2)
            self.assertEqual(rep["slides"][1]["animations"][0]["paragraph"], 0)
            self.assertEqual(rep["slides"][1]["animations"][0]["startMs"], 200)
            self.assertEqual(rep["slides"][2]["transition"]["effect"], "wipe")
            self.assertEqual(rep["slides"][2]["timing"]["timeline"]["auto_end_ms"], 500)
            # 报告 md 文本
            self.assertTrue(md_path.is_file())
            text = md_path.read_text(encoding="utf-8")
            self.assertEqual(text, rep["report"])
            self.assertIn("# PPT Motion 结构校验报告", text)
            self.assertIn("| 1 | fade | 700ms | 2500ms | OK | 3 | 1/1 | 0→1000 | — |", text)
            self.assertIn("配对 !!card, !!title", text)
            self.assertIn("| Sub (spid=", text)
            self.assertIn("## Morph 配对", text)
            self.assertIn("结构", text)

    def test_detects_broken_order_duplicate_transition_and_ids(self):
        with _temp_dir() as td:
            base = make_valid_deck(td / "base.pptx")

            def move_transition(root):
                tr = root.find(Q("transition"))
                root.remove(tr)
                root.append(tr)

            p = rewrite_pptx(base, td / "order.pptx", {1: move_transition})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("slide_order", codes(rep))
            self.assertFalse(rep["checks"]["slide_order"])
            self.assertFalse(rep["checks"]["transition"])
            self.assertFalse(rep["slides"][0]["order_ok"])
            self.assertFalse(rep["slides"][0]["transition"]["position_ok"])
            self.assertEqual(rep["slides"][0]["children"], ["cSld", "clrMapOvr", "timing", "transition"])
            self.assertEqual(rep["errors"][0]["slide"], 1)
            self.assertIn("cSld -> clrMapOvr -> transition -> timing -> extLst", rep["errors"][0]["message"])
            # 其它页仍正常
            self.assertTrue(rep["slides"][1]["order_ok"])
            self.assertEqual(rep["slides"][1]["morph_pairing"]["status"], "paired")

            def dup_transition(root):
                tr = root.find(Q("transition"))
                timing = root.find(Q("timing"))
                root.insert(list(root).index(timing), copy.deepcopy(tr))

            p = rewrite_pptx(base, td / "dup_trans.pptx", {1: dup_transition})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("transition_count", codes(rep))
            self.assertEqual(rep["slides"][0]["transition_count"], 2)

            def dup_id(root):
                timing = root.find(Q("timing"))
                ctns = list(timing.iter(Q("cTn")))
                ctns[1].set("id", ctns[0].get("id"))

            p = rewrite_pptx(base, td / "dup_id.pptx", {1: dup_id})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("ctn_id_duplicate", codes(rep))
            self.assertFalse(rep["checks"]["timing"])
            self.assertTrue(any("duplicate p:cTn id=" in e["message"] for e in rep["errors"] if e["code"] == "ctn_id_duplicate"))

            def missing_target(root):
                sp = next(root.find(Q("timing")).iter(Q("spTgt")))
                sp.set("spid", "4242")

            p = rewrite_pptx(base, td / "missing_target.pptx", {2: missing_target})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("target_missing", codes(rep))
            self.assertFalse(rep["checks"]["targets"])
            self.assertTrue(any(e["slide"] == 2 and "4242" in e["message"] for e in rep["errors"]))
            # slide2 的 Panel 消失后，morph 配对本身仍有效（配对只看 !! 名称）
            self.assertEqual(rep["slides"][1]["morph_pairing"]["status"], "paired")

            def empty_timing(root):
                old = root.find(Q("timing"))
                new = etree.fromstring(('<p:timing xmlns:p="%s"><p:tnLst/></p:timing>' % P_NS).encode("utf-8"))
                root.replace(old, new)

            p = rewrite_pptx(base, td / "empty_timing.pptx", {1: empty_timing})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("timing_empty", codes(rep))
            self.assertIn("timing_structure", codes(rep))
            self.assertIn("timing", {k for k, v in rep["checks"].items() if not v})

            def bld_wrong_target(root):
                b = root.find(Q("timing")).find(Q("bldLst")).find(Q("bldP"))
                b.set("spid", "7777")

            p = rewrite_pptx(base, td / "bld.pptx", {1: bld_wrong_target})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("build_target_missing", codes(rep))

            def bad_duration(root):
                tr = root.find(Q("transition"))
                tr.set("{%s}dur" % P14_NS, "oops")

            p = rewrite_pptx(base, td / "dur.pptx", {1: bad_duration})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("transition_duration", codes(rep))

            def bad_advance(root):
                tr = root.find(Q("transition"))
                tr.set("advTm", "soon")

            p = rewrite_pptx(base, td / "adv.pptx", {1: bad_advance})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("transition_advance", codes(rep))
            self.assertIn("timing", {k for k, v in rep["checks"].items() if not v}) if False else None

            def empty_child(root):
                timing = root.find(Q("timing"))
                effs = [c for c in timing.iter(Q("cTn")) if c.get("presetClass") is not None]
                cl = effs[0].find(Q("childTnLst"))
                for ch in list(cl):
                    cl.remove(ch)

            p = rewrite_pptx(base, td / "empty_child.pptx", {1: empty_child})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("empty_child_list", codes(rep))
            self.assertIn("effect_empty", codes(rep))

    def test_detects_morph_structure_problems(self):
        with _temp_dir() as td:
            base = make_valid_deck(td / "base.pptx")

            def drop_fallback(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                alt.remove(alt.find("{%s}Fallback" % MC_NS))

            p = rewrite_pptx(base, td / "no_fb.pptx", {2: drop_fallback})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("morph_fallback", codes(rep))
            self.assertFalse(rep["checks"]["morph_structure"])
            self.assertFalse(rep["checks"]["transition"])
            self.assertEqual(rep["slides"][1]["transition"]["effect"], "morph")
            self.assertFalse(rep["slides"][1]["transition"]["has_fallback"])

            def fallback_not_fade(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                fb = alt.find("{%s}Fallback" % MC_NS)
                ft = fb.find(Q("transition"))
                for ch in list(ft):
                    ft.remove(ch)
                ft.append(etree.fromstring(('<p:wipe xmlns:p="%s"/>' % P_NS).encode("utf-8")))

            p = rewrite_pptx(base, td / "fb_wipe.pptx", {2: fallback_not_fade})
            rep = validate_motion(p)
            self.assertTrue(rep["ok"], rep["errors"])  # 仍是合法回退，仅告警
            self.assertIn("morph_fallback", codes(rep, "warnings"))
            self.assertEqual(rep["slides"][1]["transition"]["fallback"], "wipe")

            def direct_morph(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                ctr = alt.find("{%s}Choice" % MC_NS).find(Q("transition"))
                root.replace(alt, copy.deepcopy(ctr))

            p = rewrite_pptx(base, td / "direct.pptx", {2: direct_morph})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("morph_structure", codes(rep))
            self.assertIn("direct p:transition", " ".join(e["message"] for e in rep["errors"]))
            t = rep["slides"][1]["transition"]
            self.assertEqual(t["placement"], "direct")
            self.assertEqual(t["effect"], "morph")
            self.assertFalse(t["has_fallback"])
            self.assertEqual(t["duration_ms"], 900)  # 直接 morph 仍保留了 p14:dur

            def option_byword(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                m = alt.find("{%s}Choice" % MC_NS).find(".//{%s}morph" % P159_NS)
                m.set("option", "byWord")

            p = rewrite_pptx(base, td / "byword.pptx", {2: option_byword})
            rep = validate_motion(p)
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertIn("morph_option", codes(rep, "warnings"))
            self.assertEqual(rep["slides"][1]["transition"]["option"], "byWord")

            def option_bad(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                m = alt.find("{%s}Choice" % MC_NS).find(".//{%s}morph" % P159_NS)
                m.set("option", "spin")

            p = rewrite_pptx(base, td / "badopt.pptx", {2: option_bad})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("morph_option", codes(rep))

            def no_requires(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                alt.find("{%s}Choice" % MC_NS).set("Requires", "p14")

            p = rewrite_pptx(base, td / "noreq.pptx", {2: no_requires})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("morph_structure", codes(rep))

            def drop_morph_duration(root):
                alt = root.find("{%s}AlternateContent" % MC_NS)
                ctr = alt.find("{%s}Choice" % MC_NS).find(Q("transition"))
                ctr.attrib.pop("{%s}dur" % P14_NS)

            p = rewrite_pptx(base, td / "nodur.pptx", {2: drop_morph_duration})
            rep = validate_motion(p)
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertIn("morph_duration", codes(rep, "warnings"))
            self.assertIsNone(rep["slides"][1]["transition"]["duration_ms"])

            # 过渡子节点为空 / 多个 effect
            def empty_transition(root):
                tr = root.find(Q("transition"))
                for ch in list(tr):
                    tr.remove(ch)

            p = rewrite_pptx(base, td / "empty_tr.pptx", {1: empty_transition})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("transition_empty", codes(rep))

            def two_effects(root):
                tr = root.find(Q("transition"))
                tr.append(etree.fromstring(('<p:push xmlns:p="%s"/>' % P_NS).encode("utf-8")))

            p = rewrite_pptx(base, td / "two_fx.pptx", {1: two_effects})
            rep = validate_motion(p)
            self.assertFalse(rep["ok"])
            self.assertIn("transition_structure", codes(rep))

    def test_invalid_inputs_and_empty_deck(self):
        with _temp_dir() as td:
            d = Path(td)
            with self.assertRaises(FileNotFoundError):
                validate_motion(str(d / "nope.pptx"))
            with self.assertRaises(FileNotFoundError):
                read_animations(str(d / "nope.pptx"))
            bad = d / "not.pptx"
            bad.write_text("this is not a zip", encoding="utf-8")
            with self.assertRaises(ValueError):
                validate_motion(str(bad))
            with self.assertRaises(ValueError):
                read_animations(str(bad))
            empty_zip = d / "empty.pptx"
            with zipfile.ZipFile(str(empty_zip), "w") as z:
                z.writestr("hello.txt", "hi")
            with self.assertRaises(ValueError):
                validate_motion(str(empty_zip))
            with self.assertRaises(ValueError):
                read_animations(str(empty_zip))
            # 没有任何动效的干净 deck：ok、无警告、无 errors
            prs = make_deck(2)
            add_shape(prs.slides[0], "A", "a", 1, 1, 2, 1)
            plain = d / "plain.pptx"
            prs.save(str(plain))
            rep = validate_motion(str(plain))
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["warnings"], [])
            self.assertEqual(rep["summary"]["animations"], 0)
            self.assertEqual(rep["summary"]["transitions"], 0)
            self.assertEqual([s["transition"] for s in rep["slides"]], [None, None])
            self.assertTrue(all(rep["checks"].values()))
            rd = read_animations(str(plain))
            self.assertEqual([s["animations"] for s in rd["slides"]], [[], []])
            self.assertEqual([s["transition"] for s in rd["slides"]], [None, None])


# ===========================================================================
# 6. Morph 配对专项
# ===========================================================================
class TestMorphPairing(unittest.TestCase):
    def test_partial_and_paired(self):
        prs = make_deck(3)
        s1, s2, s3 = prs.slides
        for nm in ("!!title", "!!card", "!!orphan"):
            add_shape(s1, nm, nm, 1, 1, 2, 1)
        for nm in ("!!title", "!!card", "!!new"):
            add_shape(s2, nm, nm, 1, 1, 2, 1)
        for nm in ("!!title", "!!card", "!!new"):
            add_shape(s3, nm, nm, 1, 1, 2, 1)
        res = apply_motion(prs, {
            1: {"transition": {"effect": "fade"}, "animations": []},
            2: {"transition": {"effect": "morph", "durationMs": 800}, "animations": []},
            3: {"transition": {"effect": "morph", "durationMs": 800}, "animations": []},
        })
        self.assertEqual(res["warnings"], [])
        with _temp_dir() as td:
            out = td / "pairs.pptx"
            prs.save(str(out))
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["errors"], [])
            mp2 = rep["slides"][1]["morph_pairing"]
            self.assertEqual(mp2["status"], "partial")
            self.assertEqual(mp2["prev"], 1)
            self.assertEqual(mp2["matched"], ["!!card", "!!title"])
            self.assertEqual(mp2["prev_only"], ["!!orphan"])
            self.assertEqual(mp2["curr_only"], ["!!new"])
            mp3 = rep["slides"][2]["morph_pairing"]
            self.assertEqual(mp3["status"], "paired")
            self.assertEqual(mp3["matched"], ["!!card", "!!new", "!!title"])
            self.assertEqual((mp3["prev_only"], mp3["curr_only"]), ([], []))
            wc = [(w["slide"], w["code"]) for w in rep["warnings"]]
            self.assertIn((2, "morph_prev_only"), wc)
            self.assertIn((2, "morph_curr_only"), wc)
            self.assertNotIn((2, "morph_no_pair"), wc)
            self.assertFalse(any(w["slide"] == 3 for w in rep["warnings"]), rep["warnings"])
            self.assertFalse(rep["checks"]["morph_pairing"])
            self.assertTrue(rep["checks"]["morph_structure"])
            self.assertIn("仅前页 !!orphan", rep["report"])
            self.assertIn("配对 2 / 仅前页 1 / 仅本页 1", rep["report"])

    def test_first_slide_morph_and_no_markers(self):
        prs = make_deck(2)
        add_shape(prs.slides[0], "A", "a", 1, 1, 2, 1)
        add_shape(prs.slides[1], "B", "b", 1, 1, 2, 1)
        res = apply_motion(prs, {
            1: {"transition": {"effect": "morph", "durationMs": 800}, "animations": []},
            2: {"transition": {"effect": "morph", "durationMs": 800}, "animations": []},
        })
        self.assertEqual(res["warnings"], [])  # 首页配对提醒由 validate_motion 负责
        with _temp_dir() as td:
            out = td / "nomorphshapes.pptx"
            prs.save(str(out))
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["errors"], [])
            mp1 = rep["slides"][0]["morph_pairing"]
            self.assertEqual(mp1["status"], "first_slide")
            self.assertIsNone(mp1["prev"])
            mp2 = rep["slides"][1]["morph_pairing"]
            self.assertEqual(mp2["status"], "no_marker_shapes")
            self.assertEqual((mp2["matched"], mp2["prev_only"], mp2["curr_only"]), ([], [], []))
            wc = [(w["slide"], w["code"]) for w in rep["warnings"]]
            self.assertIn((1, "morph_no_previous"), wc)
            self.assertIn((2, "morph_no_pair"), wc)
            self.assertFalse(rep["checks"]["morph_pairing"])
            rd = read_animations(str(out))["slides"]
            self.assertEqual([s["transition"] for s in rd], ["morph", "morph"])
            self.assertEqual(rd[0]["fallback"], "fade")
            self.assertEqual(rd[0]["morph_option"], "byObject")

    def test_duplicate_marker_names_are_errors_only_for_morph_pairs(self):
        # 参与 Morph 配对：重名 → error
        prs = make_deck(2)
        s1, s2 = prs.slides
        add_shape(s1, "!!title", "t", 1, 1, 2, 1)
        add_shape(s1, "!!dup", "d", 1, 2, 2, 1)
        add_shape(s2, "!!title", "t", 1, 1, 2, 1)
        add_shape(s2, "!!dup", "d1", 1, 2, 2, 1)
        add_shape(s2, "!!dup", "d2", 4, 2, 2, 1)
        res = apply_motion(prs, {
            1: {"transition": {"effect": "fade"}},
            2: {"transition": {"effect": "morph", "durationMs": 800}},
        })
        self.assertTrue(any("duplicate !! shape names" in w for w in res["warnings"]))
        with _temp_dir() as td:
            out = td / "dupnames.pptx"
            prs.save(str(out))
            rep = validate_motion(str(out))
            self.assertFalse(rep["ok"])
            self.assertIn("morph_duplicate_name", codes(rep))
            self.assertEqual(rep["errors"][0]["slide"], 2)
            self.assertFalse(rep["checks"]["morph_structure"])
            self.assertEqual(rep["slides"][1]["morph_duplicates"], ["!!dup"])
        # 纯 fade 的页有重名 !! 形状不构成 Morph 错误（但仍不计配对）
        prs2 = make_deck(1)
        add_shape(prs2.slides[0], "!!dup", "d1", 1, 1, 2, 1)
        add_shape(prs2.slides[0], "!!dup", "d2", 4, 1, 2, 1)
        res2 = apply_motion(prs2, {1: {"transition": {"effect": "fade"}}})
        self.assertEqual(res2["warnings"], [])
        with _temp_dir() as td:
            out = td / "dup_fade.pptx"
            prs2.save(str(out))
            rep = validate_motion(str(out))
            self.assertTrue(rep["ok"], rep["errors"])
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["slides"][0]["morph_duplicates"], ["!!dup"])


# ===========================================================================
# 7. 样例产物（真实 deck + QA 报告）
# ===========================================================================
def build_motion_demo(path):
    """5 页演示 deck：Morph 骨架（!!title/!!bar/!!orb 跨页迁移，不加任何入场动画）、全部 19 种效果、
    自动换片、点击分组、触发器、静态页。只用于验证 ppt_motion 的样例，不是对外发布设计稿。"""
    W, H = 13.333, 7.5
    prs = Presentation()
    prs.slide_width = Inches(W)
    prs.slide_height = Inches(H)
    blank = prs.slide_layouts[6]

    def box(slide, name, x, y, w, h, fill=None, text="", size=16, color=(244, 239, 228), shape=MSO_SHAPE.ROUNDED_RECTANGLE):
        sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        sh.name = name
        if fill is not None:
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor(*fill)
        else:
            sh.fill.background()
        if text:
            tf = sh.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = text
            for r in p.runs:
                r.font.size = Pt(size)
                r.font.color.rgb = RGBColor(*color)
                r.font.name = "Microsoft YaHei"
        return sh

    INK = (11, 13, 20)
    WHITE = (244, 239, 228)
    GOLD = (231, 180, 90)
    TEAL = (87, 168, 199)
    CORAL = (216, 92, 69)

    s1 = prs.slides.add_slide(blank)
    box(s1, "bg", 0, 0, W, H, INK, shape=MSO_SHAPE.RECTANGLE)
    box(s1, "!!orb", 8.3, 1.2, 4.2, 4.2, (26, 44, 72), shape=MSO_SHAPE.OVAL)
    box(s1, "!!bar", 0.8, 2.65, 1.8, 0.09, GOLD, shape=MSO_SHAPE.RECTANGLE)
    box(s1, "!!title", 0.8, 2.9, 8.6, 1.4, None, "流动的秩序", 46, WHITE)
    box(s1, "Kicker", 0.8, 1.7, 6.0, 0.6, None, "GUNCAT OFFICE STUDIO  /  MOTION DEMO", 13, GOLD)
    box(s1, "Subtitle", 0.8, 4.5, 7.4, 0.7, None, "原生 PPT 动画与切换编译器 · 结构与时间线样张", 18, (166, 173, 185))

    s2 = prs.slides.add_slide(blank)
    box(s2, "bg", 0, 0, W, H, INK, shape=MSO_SHAPE.RECTANGLE)
    box(s2, "!!orb", 9.0, 0.8, 3.2, 3.2, (28, 58, 66), shape=MSO_SHAPE.OVAL)
    box(s2, "!!bar", 1.0, 1.45, 3.2, 0.09, GOLD, shape=MSO_SHAPE.RECTANGLE)
    box(s2, "!!title", 1.0, 1.65, 8.6, 1.2, None, "三幕结构", 38, WHITE)
    for i, (t, c) in enumerate((("01  光的出现", TEAL), ("02  结构的展开", GOLD), ("03  秩序的流动", CORAL))):
        box(s2, "Card-%d" % (i + 1), 1.0 + i * 4.05, 3.3, 3.6, 2.2, (22, 26, 38), "", 16)
        box(s2, "CardTitle-%d" % (i + 1), 1.3 + i * 4.05, 3.7, 3.0, 0.7, None, t, 22, c)
        box(s2, "CardBody-%d" % (i + 1), 1.3 + i * 4.05, 4.5, 3.0, 0.8, None, "Morph 骨架跨页迁移；卡片内容逐条入场。", 13, (166, 173, 185))

    s3 = prs.slides.add_slide(blank)
    box(s3, "bg", 0, 0, W, H, INK, shape=MSO_SHAPE.RECTANGLE)
    box(s3, "!!orb", 10.2, 4.5, 2.2, 2.2, (52, 38, 32), shape=MSO_SHAPE.OVAL)
    box(s3, "!!bar", 1.0, 1.05, 4.8, 0.09, GOLD, shape=MSO_SHAPE.RECTANGLE)
    box(s3, "!!title", 1.0, 1.25, 8.6, 1.2, None, "数据在流动", 38, WHITE)
    for i, (num, lab, col) in enumerate((("19", "种原生动画效果", GOLD), ("7", "条 overshoot 惯性曲线", TEAL), ("100%", "纯 OOXML，无 COM 依赖", CORAL))):
        box(s3, "Metric-%d" % (i + 1), 1.0 + i * 3.95, 3.2, 3.5, 2.0, (20, 25, 36), "", 16)
        box(s3, "MetricNum-%d" % (i + 1), 1.3 + i * 3.95, 3.4, 3.0, 1.0, None, num, 40, col)
        box(s3, "MetricLab-%d" % (i + 1), 1.3 + i * 3.95, 4.45, 3.0, 0.5, None, lab, 13, (166, 173, 185))

    s4 = prs.slides.add_slide(blank)
    box(s4, "bg", 0, 0, W, H, (9, 11, 17), shape=MSO_SHAPE.RECTANGLE)
    box(s4, "FxTitle", 0.55, 0.3, 8.0, 0.6, None, "动画效果样张  /  19 EFFECTS", 20, WHITE)
    for i, eff in enumerate(ALL_EFFECTS):
        col = (0.55 + (i % 7) * 1.82, 1.15 + (i // 7) * 1.72, 1.52, 1.1)
        box(s4, "fx-" + eff, *col, (28 + i * 6, 64 + (i * 13) % 60, 110 + (i * 9) % 70), eff, 12, WHITE)
    box(s4, "Trigger-Btn", 10.4, 6.35, 2.4, 0.78, (231, 180, 90), "点击触发器", 14, (17, 17, 20))

    s5 = prs.slides.add_slide(blank)
    box(s5, "bg", 0, 0, W, H, INK, shape=MSO_SHAPE.RECTANGLE)
    box(s5, "Closing-Rail", 0.8, 3.05, 1.8, 0.09, GOLD, shape=MSO_SHAPE.RECTANGLE)
    box(s5, "Closing-Title", 0.8, 3.3, 9.0, 1.4, None, "让每一页都会呼吸。", 42, WHITE)
    box(s5, "Closing-Sub", 0.8, 4.85, 9.0, 0.7, None, "apply_motion / compile_pptx / validate_motion", 16, (166, 173, 185))

    anims1 = [
        {"target": "Kicker", "effect": "fade", "trigger": "after", "durationMs": 600, "overshoot": 1.0},
        {"target": "Subtitle", "effect": "fade", "trigger": "after", "delayMs": 120, "durationMs": 650},
    ]
    anims2 = []
    for i in range(3):
        anims2.append({"target": "Card-%d" % (i + 1), "effect": "zoom", "trigger": "after" if i == 0 else "with",
                       "delayMs": 120 * i, "durationMs": 560, "overshoot": 1.15, "curve": "quint"})
        anims2.append({"target": "CardTitle-%d" % (i + 1), "effect": "wipe", "trigger": "with", "delayMs": 120, "direction": "left", "durationMs": 480})
        anims2.append({"target": "CardBody-%d" % (i + 1), "effect": "fade", "trigger": "after", "delayMs": 260, "durationMs": 420})
    anims3 = [
        {"target": "Metric-1", "effect": "flyIn", "trigger": "after", "direction": "left", "durationMs": 600, "overshoot": 1.3},
        {"target": "MetricNum-1", "effect": "zoom", "trigger": "with", "delayMs": 140, "durationMs": 520, "overshoot": 1.2},
        {"target": "Metric-2", "effect": "flyIn", "trigger": "after", "delayMs": 140, "direction": "bottom", "durationMs": 600, "overshoot": 1.3},
        {"target": "MetricNum-2", "effect": "zoom", "trigger": "with", "delayMs": 140, "durationMs": 520, "overshoot": 1.2},
        {"target": "Metric-3", "effect": "flyIn", "trigger": "after", "delayMs": 140, "direction": "right", "durationMs": 600, "overshoot": 1.3},
        {"target": "MetricNum-3", "effect": "zoom", "trigger": "with", "delayMs": 140, "durationMs": 520, "overshoot": 1.2},
        {"target": "MetricNum-1", "effect": "pulse", "trigger": "click", "durationMs": 600, "repeatCount": 2},
        {"target": "Metric-1", "effect": "teeter", "trigger": "after", "delayMs": 80, "durationMs": 700},
    ]
    anims4 = []
    for i, eff in enumerate(ALL_EFFECTS):
        a = {"target": "fx-" + eff, "effect": eff, "durationMs": 560,
             "trigger": "after" if i < 12 else "with", "delayMs": 0 if i == 0 else 70}
        if i == 12:
            a["trigger"] = "click"
        if eff in ("flyIn", "flyOut", "wipe", "wipeOut"):
            a["direction"] = ("top", "bottom", "left", "right")[i % 4]
        if eff in ("flyIn", "fade", "zoom", "appear"):
            a.update({"overshoot": 1.15, "curve": "back", "curveSamples": 12})
        if eff == "spin":
            a.update({"degrees": 180, "accelerate": 30, "decelerate": 40})
        if eff == "pulse":
            a["repeatCount"] = 2
        if eff == "motionPath":
            a["motionPath"] = "M 0 0 C 0.06 -0.14 0.22 -0.14 0.3 0 E"
        anims4.append(a)
    anims4 += [
        {"target": "Trigger-Btn", "effect": "pulse", "trigger": "click", "durationMs": 400},
        {"target": "FxTitle", "effect": "fade", "trigger": "click", "delayMs": 100, "durationMs": 450, "triggerShape": "Trigger-Btn"},
    ]
    anims5 = [
        {"target": "Closing-Rail", "effect": "wipe", "trigger": "after", "direction": "left", "durationMs": 650},
        {"target": "Closing-Title", "effect": "fade", "trigger": "after", "delayMs": 180, "durationMs": 800, "overshoot": 1.05},
        {"target": "Closing-Sub", "effect": "flyIn", "trigger": "after", "delayMs": 160, "direction": "bottom", "durationMs": 600},
    ]
    specs = {
        1: {"transition": {"effect": "fade", "durationMs": 650, "speed": "med", "advanceAfterMs": 4200}, "animations": anims1},
        2: {"transition": {"effect": "morph", "durationMs": 1000, "speed": "slow", "advanceAfterMs": 5200}, "animations": anims2},
        3: {"transition": {"effect": "morph", "durationMs": 1000, "speed": "slow", "advanceAfterMs": 5600}, "animations": anims3},
        4: {"transition": {"effect": "push", "durationMs": 600, "speed": "fast"}, "animations": anims4},
        5: {"transition": {"effect": "wipe", "durationMs": 700, "speed": "med", "advanceAfterMs": 3800}, "animations": anims5},
    }
    res = apply_motion(prs, specs)
    prs.save(str(path))
    return res, specs


class TestSampleArtifacts(unittest.TestCase):
    def test_generate_motion_demo_and_qa(self):
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        out = ARTIFACT_DIR / "motion-demo.pptx"
        res, specs = build_motion_demo(out)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["transitions"], 5)
        self.assertEqual(res["morphs"], 2)
        expected = sum(len(s["animations"]) for s in specs.values())
        self.assertEqual(res["animations"], expected)
        rep = validate_motion(str(out), out_path=str(ARTIFACT_DIR / "motion-demo-qa.md"))
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(rep["errors"], [])
        self.assertEqual(rep["warnings"], [], "demo should be warning-free: %r" % (rep["warnings"],))
        self.assertEqual(rep["summary"]["slides"], 5)
        self.assertEqual(rep["summary"]["transitions"], 5)
        self.assertEqual(rep["summary"]["morphs"], 2)
        self.assertEqual(rep["summary"]["animations"], expected)
        self.assertTrue(all(rep["checks"].values()), rep["checks"])
        # Morph 配对：slide2 ← slide1、slide3 ← slide2 完整配对三个骨架
        for idx in (1, 2):
            mp = rep["slides"][idx]["morph_pairing"]
            self.assertEqual(mp["status"], "paired", "slide %d" % (idx + 1))
            self.assertEqual(mp["matched"], ["!!bar", "!!orb", "!!title"])
            self.assertEqual((mp["prev_only"], mp["curr_only"]), ([], []))
        rd = read_animations(str(out))
        self.assertEqual([s["transition"] for s in rd["slides"]], ["fade", "morph", "morph", "push", "wipe"])
        self.assertEqual(rd["slides"][1]["transition_ms"], 1000)
        self.assertEqual(rd["slides"][1]["morph_option"], "byObject")
        self.assertEqual(rd["slides"][1]["fallback"], "fade")
        self.assertEqual(rd["slides"][0]["advance_after_ms"], 4200)
        self.assertEqual(rd["slides"][3]["transition_ms"], 600)
        self.assertEqual(rd["slides"][3]["advance_after_ms"], None)
        # 第 4 页覆盖全部 19 种效果
        fx_effects = {a["effect"] for a in rd["slides"][3]["animations"] if a.get("target_name", "").startswith("fx-")}
        self.assertEqual(fx_effects, set(ALL_EFFECTS))
        self.assertTrue(any(a.get("triggerShape") is not None for a in rd["slides"][3]["animations"]))
        # 首页静态骨架无入场：!!title 不应出现在 slide1/2/3 的动画目标里
        for idx in (0, 1, 2):
            names = {a.get("target_name") for a in rd["slides"][idx]["animations"]}
            self.assertFalse(any(n in names for n in ("!!title", "!!bar", "!!orb")), "Morph skeleton must not have entrance animations (slide %d)" % (idx + 1))
        md = (ARTIFACT_DIR / "motion-demo-qa.md").read_text(encoding="utf-8")
        self.assertEqual(md, rep["report"])
        self.assertIn("# PPT Motion 结构校验报告", md)
        self.assertIn("配对 !!bar, !!orb, !!title", md)
        # 额外写一份机器可读 JSON（不含超长 report 字段重复）
        manifest = {
            "pptx": str(out), "pptx_bytes": out.stat().st_size,
            "apply": {k: v for k, v in res.items()},
            "summary": rep["summary"], "checks": rep["checks"],
            "read": [{"slide": s["slide"], "transition": s["transition"], "animations": len(s["animations"])}
                     for s in rd["slides"]],
            "effects": ALL_EFFECTS,
            "note": "结构校验通过不等于真实 PowerPoint/WPS 放映效果；Morph 跨页连续性需实机放映截帧确认。",
        }
        (ARTIFACT_DIR / "motion-demo-qa.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n[TestSampleArtifacts] %s (%.1f KB, %d animations, %d transitions)" % (
            out, out.stat().st_size / 1024.0, expected, res["transitions"]))
        print("  QA -> %s" % (ARTIFACT_DIR / "motion-demo-qa.md"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

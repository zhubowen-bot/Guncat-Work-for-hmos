#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gongwen_resume_test.py — 回归测试：gongwen（公文）与 resume-helper（简历）技能脚本与契约。

运行（仓库根目录）:
  python3 -m unittest discover -s test/skills-harness -p 'gongwen_resume_test.py'
  python3 test/skills-harness/gongwen_resume_test.py

覆盖:
  * gongwen: build_templates（重建模板/目录/页面属性）、fill_template（official-document / official-letter /
    meeting-material 全字段/最小字段/缺必填/--strict/多段展开/错误路径）、format_gongwen（MD/DOCX/TXT、覆盖参数、
    编号/日期/落款识别、不迁移表格）、audit_gongwen（规范文档 0 错误；问题文档检出页面/字体/字号/行距/页码/
    层次/日期/文种/标点/措辞；默认与 --strict 退出码；JSON 结构）、gongwen_checklist。
  * resume-helper: resume_lint（好/坏样本、日期倒序与格式、量化/弱动词/主观词、占位符/敏感信息、DOCX 的表格/页眉/分栏、
    关键词覆盖 --keywords/--jd、--strict、错误路径）、resume_to_docx（Markdown→DOCX 属性回读、--no-color、
    生成物可被 lint 复查、错误路径）。
  * 两个技能目录的 frontmatter/资源清单/长度/无缓存垃圾（复用 tooling/skills.py）。

测试全部离线，只使用临时目录，不依赖网络/Word/LibreOffice/真实凭据。
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
GW = SKILLS / "gongwen"
RS = SKILLS / "resume-helper"
GW_SCRIPTS = GW / "scripts"
RS_SCRIPTS = RS / "scripts"
FILL = GW_SCRIPTS / "fill_template.py"
FORMAT = GW_SCRIPTS / "format_gongwen.py"
AUDIT = GW_SCRIPTS / "audit_gongwen.py"
BUILD = GW_SCRIPTS / "build_templates.py"
CHECKLIST = GW_SCRIPTS / "gongwen_checklist.py"
LINT = RS_SCRIPTS / "resume_lint.py"
RESUME_DOCX = RS_SCRIPTS / "resume_to_docx.py"

FLAG_OFFSET_PT = 35.0 / 25.4 * 72.0  # ≈99.21pt
LINE_PT = 29.0


# ── 合成样例数据（非真实单位/人名/数据，仅用于脚本验证）────────────────────────────
GW_FULL = {
    "份号": "000001",
    "密级和保密期限": "秘密★1年",
    "紧急程度": "加急",
    "发文机关标志": "XX市人民政府",
    "发文字号": "X政发〔2026〕5号",
    "签发人": "张三",
    "标题": "关于做好2026年春节期间有关工作的通知",
    "主送机关": "各县（市、区）人民政府，市政府各部门",
    "正文第一段": [
        "春节临近，为切实做好节日期间各项工作，现将有关事项通知如下。",
        "各地要高度重视，压实责任。",
    ],
    "一级标题": "加强组织领导",
    "正文第二段": ["成立工作专班，明确责任分工，确保各项任务落到实处。"],
    "二级标题": "压实工作责任",
    "正文第三段": ["各地区、各部门要于2026年2月10日前报送工作总结。"],
    "附件名称": ["1. 春节期间值班安排表", "2. 重点任务分工清单"],
    "发文机关署名": "XX市人民政府",
    "成文日期": "2026年1月20日",
    "抄送机关": "市委办公室，市人大常委会办公室",
    "印发机关": "XX市人民政府办公室",
    "印发日期": "2026年1月21日",
}

GW_MIN = {
    "发文机关标志": "XX市人民政府",
    "发文字号": "X政发〔2026〕8号",
    "标题": "关于简化流程的通知",
    "正文第一段": "为进一步优化服务，现就有关事项通知如下。",
    "发文机关署名": "XX市人民政府",
    "成文日期": "2026年5月27日",
    "印发机关": "XX市人民政府办公室",
    "印发日期": "2026年5月28日",
}

GW_PARTIAL = {**GW_MIN, "份号": "000002", "抄送机关": "市委办公室"}

LETTER_FULL = {
    "发文机关标志": "XX省人民政府办公厅",
    "发文字号": "X政办函〔2026〕12号",
    "标题": "关于商请协助做好XX论坛筹备工作的函",
    "主送机关": "XX市人民政府",
    "正文第一段": ["为办好XX论坛，现商请贵市协助做好有关筹备工作。"],
    "一级标题": "协助事项",
    "正文第二段": ["请贵市协调做好会场保障、交通疏导和志愿服务等工作。"],
    "二级标题": "联系方式",
    "正文第三段": ["有关具体事宜请与我厅办公室联系。"],
    "结束语": "专此函达。",
    "联系人": "李四",
    "联系电话": "0551-12345678",
    "发文机关署名": "XX省人民政府办公厅",
    "成文日期": "2026年5月27日",
}

LETTER_MIN = {
    "发文机关标志": "XX省人民政府办公厅",
    "标题": "关于商请协助做好XX论坛筹备工作的函",
    "正文第一段": "现商请贵市协助做好论坛筹备工作。",
    "结束语": "专此函达。",
    "联系人": "李四",
    "联系电话": "0551-12345678",
    "发文机关署名": "XX省人民政府办公厅",
    "成文日期": "2026年5月27日",
}

MEETING_FULL = {
    "会议名称": "全市数字化转型工作推进会",
    "标题": "在全市数字化转型工作推进会上的讲话",
    "讲话人": "张三",
    "日期": "2026年5月27日",
    "称呼": "同志们",
    "开场段": ["今天，我们召开全市数字化转型工作推进会，主要任务是总结工作、分析形势、部署任务。"],
    "第一部分标题": "肯定成绩，坚定信心",
    "第一部分正文": ["过去一年，全市数字经济核心产业增加值增长12%，转型基础不断夯实。"],
    "第二部分标题": "正视问题，补齐短板",
    "第二部分正文": ["数据共享、人才支撑等方面仍有不足，需要持续发力。"],
    "第三部分标题": "聚焦重点，狠抓落实",
    "第三部分正文": ["各地各部门要于2026年6月底前制定年度任务清单。"],
    "结束段": ["同志们，让我们以更大力度推动各项任务落地见效。"],
}

MEETING_MIN = {"标题": "在全市数字化转型工作推进会上的讲话"}

DRAFT_MD = """# 关于开展安全生产专项检查的通知

各市、县人民政府，省政府各部门：

为深入贯彻落实安全生产工作部署，现就开展专项检查有关事项通知如下：

## 总体要求

坚持人民至上、生命至上，全面排查整治风险隐患。

### 检查范围

覆盖重点行业领域和人员密集场所。

#### 重点企业

对高危行业企业实行全覆盖检查。

#### 一般企业

采取企业自查与部门抽查相结合方式。

## 工作要求

各地要于2026年6月30日前完成检查并报送总结。

附件：专项检查任务分工表

XX省人民政府

2026年5月27日
"""

REPORT_WARN_MD = """# 关于XX工作的报告

各有关单位：

现将有关情况报告如下。

一、主要成效

我们取得了全面领先的成绩,请批示。[待补充：数据]

XX市人民政府

2026年5月27日
"""

GOOD_RESUME_MD = """# 林晓

电话：13800001234 | 邮箱：linxiao@example.com | 城市：杭州

## 求职意向

后端开发工程师

## 教育背景

**星河大学** | 计算机科学与技术 | 本科 | 2018.09 - 2022.06
- GPA 3.8/4.0，专业前 10%

## 工作经历

**云杉科技有限公司** | 后端开发工程师 | 2022.07 - 至今
- **主导**订单服务重构，引入缓存与异步队列，接口 P99 延迟从 800ms 降至 180ms。
- 设计并实现对账任务调度平台，覆盖 12 个业务线，日处理流水 300 万笔，对账耗时降低 60%。

## 项目经验

**智能仓储调度系统** | 核心开发 | 2022.09 - 2023.06
- 搭建基于优先队列的任务分配模块，支撑 5 个仓库、日均 20 万单调度，平均拣货路径缩短 25%。

## 专业技能

- 后端：熟练掌握 Python、Java，掌握 Spring Boot、Flask。
- 数据：熟练使用 MySQL、Redis、Kafka，了解 Elasticsearch，具备数据分析与 SQL 调优经验。
"""

BAD_RESUME_MD = """# 张三

电话：13800001234

## 工作经历

**某某公司** | 开发工程师 | 2023.06 - 2024.03
- 负责开发工作
- 参与项目讨论
- 认真负责，积极主动，优秀的沟通能力

**XX集团** | 实习生 | 2024.01 - 2024.06
- 协助完成日常事务

## 教育背景

**某大学** | 计算机 | 本科 | 2022-09 - 2026-06

身份证号：110101200001011234
家庭住址：北京市某某区某某路
"""


# ── 通用工具 ──────────────────────────────────────────────────────────────────

def run_py(script, args, cwd=None, timeout=180):
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"})
    return subprocess.run(
        [sys.executable, str(script), *[str(a) for a in args]],
        cwd=str(cwd or ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


def east_asia(run):
    rpr = run._element.rPr
    rf = rpr.rFonts if rpr is not None else None
    return rf.get(qn("w:eastAsia")) if rf is not None else None


def first_line_chars(paragraph):
    ppr = paragraph._p.pPr
    ind = ppr.find(qn("w:ind")) if ppr is not None else None
    return ind.get(qn("w:firstLineChars")) if ind is not None else None


def run_applies_line_exact(paragraph, line_pt=LINE_PT, tol=0.15):
    pf = paragraph.paragraph_format
    return pf.line_spacing_rule == WD_LINE_SPACING.EXACTLY and pf.line_spacing is not None and abs(pf.line_spacing.pt - line_pt) <= tol


def p_borders(paragraph):
    ppr = paragraph._p.pPr
    pbdr = ppr.find(qn("w:pBdr")) if ppr is not None else None
    out = {}
    if pbdr is not None:
        for child in pbdr:
            out[child.tag.split("}")[-1]] = {"color": (child.get(qn("w:color")) or "").upper(), "sz": int(child.get(qn("w:sz")) or 0)}
    return out


def by_style(doc, style_name):
    return [p for p in doc.paragraphs if p.style is not None and p.style.name == style_name and p.text.strip()]


def find_para(doc, prefix, style=None):
    for p in doc.paragraphs:
        if p.text.startswith(prefix) and (style is None or (p.style is not None and p.style.name == style)):
            return p
    raise AssertionError(f"未找到段落 prefix={prefix!r} style={style!r}；现有: {[p.text[:24] for p in doc.paragraphs]}")


def audit_json(path, *extra):
    proc = run_py(AUDIT, [str(path), *extra, "--format", "json"])
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"audit JSON 解析失败: {exc}\nSTDOUT:{proc.stdout[:1500]}\nSTDERR:{proc.stderr[:1500]}")
    return proc, data


def lint_json(path, *extra):
    proc = run_py(LINT, [str(path), *extra, "--format", "json"])
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(f"lint JSON 解析失败: {exc}\nSTDOUT:{proc.stdout[:1500]}\nSTDERR:{proc.stderr[:1500]}")
    return proc, data


def codes(report):
    return {item["code"] for item in report["issues"]}


def footer_xml_map(docx_path):
    out = {}
    with zipfile.ZipFile(docx_path) as z:
        for name in z.namelist():
            if name.startswith("word/footer") and name.endswith(".xml"):
                out[name] = z.read(name).decode("utf-8")
        out["__settings__"] = z.read("word/settings.xml").decode("utf-8")
        out["__styles__"] = z.read("word/styles.xml").decode("utf-8")
    return out


def assert_a4_gongwen(testcase, doc):
    sec = doc.sections[0]
    testcase.assertAlmostEqual(sec.page_width.mm, 210.0, delta=0.6)
    testcase.assertAlmostEqual(sec.page_height.mm, 297.0, delta=0.6)
    testcase.assertAlmostEqual(sec.top_margin.mm, 37.0, delta=0.5)
    testcase.assertAlmostEqual(sec.bottom_margin.mm, 35.0, delta=0.5)
    testcase.assertAlmostEqual(sec.left_margin.mm, 28.0, delta=0.5)
    testcase.assertAlmostEqual(sec.right_margin.mm, 26.0, delta=0.5)


def fill(template, data, out, *extra):
    """写数据 JSON 并运行 fill_template；返回 (proc, data_path)。"""
    data_path = out.parent / (out.stem + ".json")
    data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    proc = run_py(FILL, ["--template", template, "--data", data_path, "-o", out, *extra])
    return proc, data_path


class BaseTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp = Path(self._td.name)
        self.addCleanup(self._td.cleanup)


# ── 1. 技能契约 ───────────────────────────────────────────────────────────────

class SkillContractTest(BaseTest):
    def _inspect(self, sid):
        spec = importlib.util.spec_from_file_location("guncat_skills_tool", ROOT / "tooling" / "skills.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.inspect_skill(SKILLS / sid)

    def test_gongwen_frontmatter_resources_length(self):
        res = self._inspect("gongwen")
        self.assertEqual([i.as_dict() for i in res["issues"]], [])
        entry = res["entry"]
        self.assertEqual(entry["id"], "gongwen")
        self.assertEqual(entry["category"], "office")
        self.assertIs(entry["interactive"], False)
        self.assertGreaterEqual(entry["chars"], 8000)
        self.assertLessEqual(entry["chars"], 14000)
        self.assertTrue(80 <= len(entry["description"]) <= 220, len(entry["description"]))
        self.assertEqual(entry["resource_count"], 15)
        files = {f["file"] for f in entry["files"]}
        for required in ("references/document-types.md", "references/format-and-style.md", "references/template-adaptation.md",
                         "references/docx-production.md", "references/quality-checklist.md", "scripts/gongwen_core.py",
                         "scripts/fill_template.py", "scripts/format_gongwen.py", "scripts/audit_gongwen.py",
                         "scripts/build_templates.py", "scripts/gongwen_checklist.py", "assets/templates/official-document.docx",
                         "assets/templates/official-letter.docx", "assets/templates/meeting-material.docx", "assets/templates/template-catalog.json"):
            self.assertIn(required, files)

    def test_resume_frontmatter_resources_length(self):
        res = self._inspect("resume-helper")
        self.assertEqual([i.as_dict() for i in res["issues"]], [])
        entry = res["entry"]
        self.assertEqual(entry["id"], "resume-helper")
        self.assertEqual(entry["category"], "business")
        self.assertIs(entry["interactive"], False)
        self.assertGreaterEqual(entry["chars"], 6000)
        self.assertLessEqual(entry["chars"], 12000)
        self.assertTrue(80 <= len(entry["description"]) <= 220, len(entry["description"]))
        self.assertEqual(entry["resource_count"], 7)
        files = {f["file"] for f in entry["files"]}
        for required in ("references/resume-playbook.md", "references/optimization-rubric.md", "references/ats-and-layout.md",
                         "references/interview-prep.md", "references/templates.md", "scripts/resume_lint.py", "scripts/resume_to_docx.py"):
            self.assertIn(required, files)
        self.assertNotIn("scripts/validate_skill.py", files)

    def test_no_platform_or_cache_junk(self):
        for skill_dir in (GW, RS):
            for p in skill_dir.rglob("*"):
                rel = p.relative_to(skill_dir).as_posix()
                self.assertNotIn("__pycache__", rel, rel)
                self.assertNotIn("agents/openai.yaml", rel)
                self.assertNotIn("_meta.json", rel)
                self.assertNotEqual(p.suffix, ".pyc")
                self.assertNotIn("__MACOSX", rel)
        for skill_dir in (GW, RS):
            for p in skill_dir.rglob("*.md"):
                t = p.read_text(encoding="utf-8")
                for banned in ("lark-cli", "present_files", "WebSearch", "QoderWork", "resume-template.html", "agents/openai.yaml"):
                    self.assertNotIn(banned, t, f"{p}: 含平台残留 {banned}")

    def test_all_scripts_help(self):
        for script in (FILL, FORMAT, AUDIT, BUILD, CHECKLIST, LINT, RESUME_DOCX):
            proc = run_py(script, ["--help"])
            self.assertEqual(proc.returncode, 0, f"{script.name}: {proc.stderr[:400]}")
            self.assertIn("usage", proc.stdout.lower(), script.name)

    def test_resume_not_html_or_platform_dependent(self):
        for p in RS.rglob("*.md"):
            t = p.read_text(encoding="utf-8")
            self.assertNotIn("resume-template.html", t)
            self.assertNotIn("present_files", t)
            self.assertNotIn("Ctrl+P", t)
            self.assertNotIn("Read 工具", t)
        lint_src = LINT.read_text(encoding="utf-8")
        for banned in ("requests", "selenium", "playwright", "webbrowser"):
            self.assertNotIn(banned, lint_src)
        conv_src = RESUME_DOCX.read_text(encoding="utf-8")
        for banned in ("requests", "selenium", "playwright", "webbrowser", "PIL", "reportlab"):
            self.assertNotIn(banned, conv_src)


# ── 2. 模板构建 ───────────────────────────────────────────────────────────────

class BuildTemplatesTest(BaseTest):
    def test_build_to_custom_dir_and_readback(self):
        out = self.tmp / "templates"
        proc = run_py(BUILD, ["--out-dir", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("已重建 4 个文件", proc.stdout)
        for name in ("official-document.docx", "official-letter.docx", "meeting-material.docx", "template-catalog.json"):
            self.assertTrue((out / name).is_file(), name)
        catalog = json.loads((out / "template-catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(catalog["version"], 2)
        self.assertEqual([t["id"] for t in catalog["templates"]], ["official-document", "official-letter", "meeting-material"])
        for tpl in catalog["templates"]:
            required, optional, placeholders = set(tpl["required"]), set(tpl["optional"]), set(tpl["placeholders"])
            self.assertEqual(required & optional, set(), tpl["id"])
            self.assertEqual(required | optional, placeholders, tpl["id"])
            self.assertTrue(required <= placeholders)
            doc_path = out / Path(tpl["path"]).name
            doc = Document(str(doc_path))
            text = "\n".join(p.text for p in doc.paragraphs)
            for ph in placeholders:
                self.assertIn("{{" + ph + "}}", text, f"{tpl['id']} 模板缺少占位符 {{{{{ph}}}}}")
            assert_a4_gongwen(self, doc)
            self.assertEqual(len(doc.tables), 0)
            # 模板使用显式公文字体与样式
            style_names = {s.name for s in doc.styles}
            self.assertIn("公文标题", style_names, tpl["id"])
            self.assertIn("正文", style_names, tpl["id"])
            self.assertIn("一级标题", style_names, tpl["id"])
            normal = doc.styles["Normal"]
            ea = normal.element.get_or_add_rPr().get_or_add_rFonts().get(qn("w:eastAsia"))
            self.assertEqual(ea, "仿宋_GB2312")
            # 兼容模式 15；默认模板主题蓝已清理
            fx = footer_xml_map(doc_path)
            self.assertIn('w:name="compatibilityMode"', fx["__settings__"])
            self.assertIn('w:val="15"', fx["__settings__"])
            self.assertNotIn("4F81BD", fx["__styles__"])
            self.assertNotIn("365F91", fx["__styles__"])

    def test_shipped_templates_match_catalog_and_pages(self):
        catalog = json.loads((GW / "assets" / "templates" / "template-catalog.json").read_text(encoding="utf-8"))
        for tpl in catalog["templates"]:
            doc_path = GW / tpl["path"]
            self.assertTrue(doc_path.is_file(), str(doc_path))
            doc = Document(str(doc_path))
            assert_a4_gongwen(self, doc)
            text = "\n".join(p.text for p in doc.paragraphs)
            for ph in tpl["placeholders"]:
                self.assertIn("{{" + ph + "}}", text)
            self.assertGreater((doc_path).stat().st_size, 30000)

    def test_show_fields_cli(self):
        proc = run_py(BUILD, ["--show-fields"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for token in ("official-document", "official-letter", "meeting-material", "必填", "可选", "签发人"):
            self.assertIn(token, proc.stdout)

    def test_footer_fields_in_templates(self):
        fx = footer_xml_map(GW / "assets" / "templates" / "official-document.docx")
        self.assertIn("<w:evenAndOddHeaders/>", fx["__settings__"])
        footers = [v for k, v in fx.items() if k.startswith("word/footer")]
        self.assertEqual(len(footers), 2)
        for xml in footers:
            self.assertIn("PAGE", xml)
            self.assertIn("— ", xml)
            self.assertIn("14", xml)  # 4号=14pt，w:sz 半磅值 28
        fx_letter = footer_xml_map(GW / "assets" / "templates" / "official-letter.docx")
        letter_footers = [v for k, v in fx_letter.items() if k.startswith("word/footer")]
        self.assertEqual(len(letter_footers), 3)  # 首页空 + 奇 + 偶
        with_page = [x for x in letter_footers if "PAGE" in x]
        self.assertEqual(len(with_page), 2)
        self.assertTrue(any("w:jc w:val=\"right\"" in x for x in with_page))
        self.assertTrue(any("w:jc w:val=\"left\"" in x for x in with_page))


# ── 3. 模板填充 ───────────────────────────────────────────────────────────────

class FillTemplateTest(BaseTest):
    def test_official_document_full_end_to_end(self):
        out = self.tmp / "通知.docx"
        proc, _ = fill("official-document", GW_FULL, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("已生成", proc.stdout)
        self.assertIn("必填字段: 全部已填", proc.stdout)
        self.assertIn("多段展开: 正文第一段、附件名称", proc.stdout)
        self.assertNotIn("未使用", proc.stdout)
        doc = Document(str(out))
        assert_a4_gongwen(self, doc)
        all_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("{{", all_text)
        self.assertNotIn("[待补充", all_text)
        self.assertIn("XX市人民政府文件", all_text)
        # 版头元信息：3号黑体，顶格
        meta = by_style(doc, "版头元信息")
        self.assertEqual([p.text for p in meta], ["000001", "秘密★1年", "加急"])
        for p in meta:
            self.assertEqual(p.alignment, WD_ALIGN_PARAGRAPH.LEFT)
            self.assertEqual(east_asia(p.runs[0]), "黑体")
            self.assertEqual(p.runs[0].font.size.pt, 16.0)
            self.assertEqual(p.paragraph_format.first_line_indent.pt, 0.0)
        # 发文机关标志：红色小标宋 28pt，距版心上缘 35mm − 3 行元信息
        flag = find_para(doc, "XX市人民政府文件", "发文机关标志")
        self.assertEqual(flag.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(flag.runs[0]), "方正小标宋简体")
        self.assertEqual(flag.runs[0].font.size.pt, 28.0)
        self.assertEqual(str(flag.runs[0].font.color.rgb), "C00000")
        self.assertAlmostEqual(flag.paragraph_format.space_before.pt, FLAG_OFFSET_PT - 3 * LINE_PT, delta=0.2)
        # 发文字号 + 签发人同行（上行文）：上行文签发行左对齐、签发人楷体
        docnum = find_para(doc, "　X政发〔2026〕5号", "发文字号")
        self.assertIn("签发人：张三", docnum.text)
        self.assertEqual(docnum.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        self.assertAlmostEqual(docnum.paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        self.assertIn("张三", [r.text for r in docnum.runs])
        name_run = [r for r in docnum.runs if r.text == "张三"][0]
        self.assertEqual(east_asia(name_run), "楷体")
        self.assertEqual(name_run.font.size.pt, 16.0)
        self.assertEqual(p_borders(docnum).get("bottom", {}).get("color"), "C00000")
        self.assertGreaterEqual(p_borders(docnum).get("bottom", {}).get("sz", 0), 8)
        # 标题：2号小标宋居中黑字、无缩进
        title = find_para(doc, "关于做好2026年春节期间有关工作的通知", "公文标题")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(title.runs[0]), "方正小标宋简体")
        self.assertEqual(title.runs[0].font.size.pt, 22.0)
        self.assertEqual(str(title.runs[0].font.color.rgb), "000000")
        self.assertEqual(title.paragraph_format.first_line_indent.pt, 0.0)
        self.assertAlmostEqual(title.paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        # 主送机关：顶格、全角冒号、3号仿宋
        recipient = find_para(doc, "各县（市、区）人民政府，市政府各部门：", "主送机关")
        self.assertEqual(recipient.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        self.assertEqual(east_asia(recipient.runs[0]), "仿宋_GB2312")
        self.assertEqual(recipient.runs[0].font.size.pt, 16.0)
        self.assertEqual(recipient.paragraph_format.first_line_indent.pt, 0.0)
        self.assertAlmostEqual(recipient.paragraph_format.space_before.pt, LINE_PT, delta=0.2)
        # 正文：3号仿宋、首行缩进2字符、固定行距29pt、两端对齐；多段展开
        bodies = by_style(doc, "正文")
        self.assertEqual(len(bodies), 4)
        self.assertEqual([p.text for p in bodies[:2]], GW_FULL["正文第一段"])
        for p in bodies:
            self.assertEqual(p.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
            self.assertEqual(east_asia(p.runs[0]), "仿宋_GB2312")
            self.assertEqual(p.runs[0].font.size.pt, 16.0)
            self.assertAlmostEqual(p.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
            self.assertEqual(first_line_chars(p), "200")
            self.assertTrue(run_applies_line_exact(p), p.text[:12])
            self.assertEqual(p.paragraph_format.space_before.pt, 0.0)
            self.assertEqual(str(p.runs[0].font.color.rgb), "000000")
        # 一级黑体 / 二级楷体，均左空二字
        h1 = find_para(doc, "一、加强组织领导", "一级标题")
        self.assertEqual(east_asia(h1.runs[0]), "黑体")
        self.assertEqual(h1.runs[0].font.size.pt, 16.0)
        self.assertAlmostEqual(h1.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        self.assertTrue(run_applies_line_exact(h1))
        h2 = find_para(doc, "（一）压实工作责任", "二级标题")
        self.assertEqual(east_asia(h2.runs[0]), "楷体")
        self.assertEqual(h2.runs[0].font.size.pt, 16.0)
        self.assertAlmostEqual(h2.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        # 附件说明：首行“附件：1.…”左空二字；续行与名称首字对齐（左缩进5字符）
        attachments = by_style(doc, "附件说明")
        self.assertEqual([p.text for p in attachments], ["附件：1. 春节期间值班安排表", "2. 重点任务分工清单"])
        self.assertEqual(attachments[0].runs[0].font.size.pt, 16.0)
        self.assertAlmostEqual(attachments[0].paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        self.assertAlmostEqual(attachments[0].paragraph_format.space_before.pt, LINE_PT, delta=0.2)
        self.assertEqual(attachments[1].paragraph_format.first_line_indent.pt, 0.0)
        self.assertAlmostEqual(attachments[1].paragraph_format.left_indent.pt, 80.0, delta=0.5)
        self.assertEqual(attachments[1].paragraph_format.space_before.pt, 0.0)
        # 落款：右对齐、署名右空二字、日期右空四字
        signs = by_style(doc, "落款")
        self.assertEqual([p.text for p in signs], ["XX市人民政府", "2026年1月20日"])
        self.assertEqual(signs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertAlmostEqual(signs[0].paragraph_format.right_indent.pt, 32.0, delta=0.5)
        self.assertAlmostEqual(signs[0].paragraph_format.space_before.pt, LINE_PT, delta=0.2)
        self.assertEqual(signs[1].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertAlmostEqual(signs[1].paragraph_format.right_indent.pt, 64.0, delta=0.5)
        for p in signs:
            self.assertEqual(east_asia(p.runs[0]), "仿宋_GB2312")
            self.assertEqual(p.runs[0].font.size.pt, 16.0)
        # 版记：抄送行 4号仿宋、末尾句号；印发行 4号仿宋、含“印发”；首末粗线/中间细线
        copy_p = find_para(doc, "抄送：市委办公室，市人大常委会办公室。", "版记抄送")
        self.assertEqual(copy_p.runs[0].font.size.pt, 14.0)
        self.assertEqual(east_asia(copy_p.runs[0]), "仿宋_GB2312")
        cb = p_borders(copy_p)
        self.assertEqual(cb.get("top", {}).get("sz"), 8)
        self.assertEqual(cb.get("bottom", {}).get("sz"), 6)
        print_p = find_para(doc, "　XX市人民政府办公室", "版记印发")
        self.assertIn("2026年1月21日印发", print_p.text)
        self.assertIn("\t", print_p.text)
        self.assertEqual(print_p.runs[0].font.size.pt, 14.0)
        pb = p_borders(print_p)
        self.assertNotIn("top", pb)
        self.assertEqual(pb.get("bottom", {}).get("sz"), 8)
        tabs = list(print_p.paragraph_format.tab_stops)
        self.assertEqual(len(tabs), 1)
        self.assertEqual(tabs[0].alignment, 2)  # RIGHT
        self.assertAlmostEqual(tabs[0].position.pt, 156.0 / 25.4 * 72.0 - 14.0, delta=1.0)
        # 页码：奇偶页不同、PAGE 域、— 1 —、4号宋体，单右双左
        self.assertTrue(doc.settings.odd_and_even_pages_header_footer)
        sec = doc.sections[0]
        odd, even = sec.footer.paragraphs[0], sec.even_page_footer.paragraphs[0]
        self.assertEqual(odd.text.strip(), "— 1 —")
        self.assertEqual(even.text.strip(), "— 1 —")
        self.assertEqual(odd.alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(even.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        self.assertAlmostEqual(odd.paragraph_format.right_indent.pt, 14.0, delta=0.2)
        self.assertAlmostEqual(even.paragraph_format.left_indent.pt, 14.0, delta=0.2)
        for p in (odd, even):
            text_runs = [r for r in p.runs if r.text.strip()]
            self.assertTrue(text_runs)
            for r in text_runs:
                self.assertEqual(east_asia(r), "宋体")
                self.assertEqual(r.font.size.pt, 14.0)
        fx = footer_xml_map(out)
        footers = [v for k, v in fx.items() if k.startswith("word/footer")]
        self.assertEqual(len(footers), 2)
        for xml in footers:
            self.assertIn("PAGE", xml)
            self.assertIn("w:fldCharType=\"separate\"", xml)
            self.assertIn("w:instrText", xml)
        # 交付前自动审查：0 错误 0 警告
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0, "infos": 0})
        self.assertEqual(report["doc_type"], "通知")
        self.assertEqual(report["page"]["page_width_mm"], 210.0)
        self.assertEqual(report["page"]["top_mm"], 37.0)
        self.assertTrue(report["footers"]["odd_even"])

    def test_official_document_minimal_removes_optional_and_reflows(self):
        out = self.tmp / "min.docx"
        proc, _ = fill("official-document", GW_MIN, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("必填字段: 全部已填", proc.stdout)
        for removed in ("份号", "密级和保密期限", "紧急程度", "签发人", "主送机关", "一级标题", "二级标题", "附件名称", "抄送机关"):
            self.assertIn(removed, proc.stdout)
        doc = Document(str(out))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("{{", text)
        self.assertNotIn("[待补充", text)
        for gone in ("签发人", "抄送", "附件", "一、", "（一）"):
            self.assertNotIn(gone, text)
        # 无版头元信息：标志距版心上缘仍为 35mm
        flag = find_para(doc, "XX市人民政府文件", "发文机关标志")
        self.assertAlmostEqual(flag.paragraph_format.space_before.pt, FLAG_OFFSET_PT, delta=0.2)
        # 无签发人：发文字号居中、无签发人
        docnum = find_para(doc, "X政发〔2026〕8号", "发文字号")
        self.assertEqual(docnum.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertNotIn("签发人", docnum.text)
        self.assertEqual(p_borders(docnum).get("bottom", {}).get("color"), "C00000")
        # 无主送机关：正文首段标题下空二行（段前 2×29pt）
        bodies = by_style(doc, "正文")
        self.assertEqual(len(bodies), 1)
        self.assertAlmostEqual(bodies[0].paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        self.assertEqual(first_line_chars(bodies[0]), "200")
        # 无抄送：印发行补顶部粗线
        print_p = find_para(doc, "　XX市人民政府办公室", "版记印发")
        pb = p_borders(print_p)
        self.assertEqual(pb.get("top", {}).get("sz"), 8)
        self.assertEqual(pb.get("bottom", {}).get("sz"), 8)
        # 简化文件审查：无错误、无警告，仅无主送提示
        aproc, report = audit_json(out)
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertIn("no_recipient", codes(report))
        self.assertEqual(report["doc_type"], "通知")

    def test_official_document_partial_meta_and_copy(self):
        out = self.tmp / "partial.docx"
        proc, _ = fill("official-document", GW_PARTIAL, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = Document(str(out))
        flag = find_para(doc, "XX市人民政府文件", "发文机关标志")
        self.assertAlmostEqual(flag.paragraph_format.space_before.pt, FLAG_OFFSET_PT - LINE_PT, delta=0.25)
        copy_p = find_para(doc, "抄送：市委办公室。", "版记抄送")
        self.assertEqual(p_borders(copy_p).get("top", {}).get("sz"), 8)
        self.assertEqual(p_borders(copy_p).get("bottom", {}).get("sz"), 6)
        print_p = find_para(doc, "　XX市人民政府办公室", "版记印发")
        self.assertNotIn("top", p_borders(print_p))
        self.assertEqual(p_borders(print_p).get("bottom", {}).get("sz"), 8)
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["summary"]["infos"], 1)  # 未填主送机关 → 结构提示
        self.assertIn("no_recipient", codes(report))

    def test_missing_required_and_strict(self):
        out = self.tmp / "missing.docx"
        data = {"标题": "关于简化流程的通知", "发文机关署名": "XX市人民政府", "成文日期": "2026年5月27日"}
        proc, _ = fill("official-document", data, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("保留待补充（必填缺失）", proc.stdout)
        self.assertIn("[待补充：发文机关标志]", proc.stdout)
        self.assertIn("[待补充：发文字号]", proc.stdout)
        self.assertIn("[待补充：正文第一段]", proc.stdout)
        doc = Document(str(out))
        text = "\n".join(p.text for p in doc.paragraphs)
        for key in ("发文机关标志", "发文字号", "正文第一段", "印发机关", "印发日期"):
            self.assertIn(f"[待补充：{key}]", text)
        self.assertNotIn("{{", text)
        # 缺必填仍可审查：占位符提示为 warning，不阻断非 strict 流程
        aproc, report = audit_json(out)
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertIn("v1_placeholder", codes(report))
        self.assertEqual(report["summary"]["errors"], 0)
        # --strict：退出码 2，文档仍写出
        out2 = self.tmp / "missing_strict.docx"
        proc2, _ = fill("official-document", data, out2, "--strict")
        self.assertEqual(proc2.returncode, 2)
        self.assertIn("--strict", proc2.stderr)
        self.assertTrue(out2.is_file())
        # 未使用数据键提示
        out3 = self.tmp / "unused.docx"
        proc3, _ = fill("official-document", {**GW_MIN, "不存在的字段": "x"}, out3)
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertIn("未被模板使用", proc3.stdout)
        self.assertIn("不存在的字段", proc3.stdout)

    def test_fill_error_paths(self):
        # 多行值填入含固定前缀的占位符 → 可读错误、不产生输出
        out = self.tmp / "bad_multi.docx"
        proc, _ = fill("official-document", {**GW_FULL, "一级标题": ["加强组织领导", "第二行"]}, out)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("只能填单行文本", proc.stderr)
        self.assertFalse(out.exists())
        # 模板不存在
        out2 = self.tmp / "none.docx"
        proc2, _ = fill("no-such-template", GW_MIN, out2)
        self.assertEqual(proc2.returncode, 1)
        self.assertIn("找不到模板", proc2.stderr)
        # 数据文件缺失
        proc3 = run_py(FILL, ["--template", "official-document", "--data", self.tmp / "no.json", "-o", out2])
        self.assertEqual(proc3.returncode, 1)
        self.assertIn("找不到数据文件", proc3.stderr)
        # 非法 JSON
        bad_json = self.tmp / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        proc4 = run_py(FILL, ["--template", "official-document", "--data", bad_json, "-o", out2])
        self.assertEqual(proc4.returncode, 1)
        self.assertIn("JSON 解析失败", proc4.stderr)
        # 顶层非对象
        arr_json = self.tmp / "arr.json"
        arr_json.write_text("[1, 2]", encoding="utf-8")
        proc5 = run_py(FILL, ["--template", "official-document", "--data", arr_json, "-o", out2])
        self.assertEqual(proc5.returncode, 1)
        self.assertIn("顶层必须是对象", proc5.stderr)
        # 输出非 .docx
        proc6, _ = fill("official-document", GW_MIN, self.tmp / "out.txt")
        self.assertEqual(proc6.returncode, 1)
        self.assertIn(".docx", proc6.stderr)
        # 输出路径不能覆盖内置模板
        proc7 = run_py(FILL, ["--template", "official-document", "--show-fields"])
        self.assertEqual(proc7.returncode, 0)
        # 缺 --data/--output → argparse 退出码 2
        proc8 = run_py(FILL, ["--template", "official-document"])
        self.assertEqual(proc8.returncode, 2)
        # 自定义模板：--optional 生效，未声明字段按必填
        custom = self.tmp / "custom.docx"
        d = Document()
        d.add_paragraph("关于{{事由}}的{{文种}}")
        d.add_paragraph("{{备注}}")
        d.add_paragraph("联系人：{{联系人}}")
        d.save(str(custom))
        data_file = self.tmp / "custom.json"
        data_file.write_text(json.dumps({"事由": "测试", "文种": "通知", "联系人": "王五"}, ensure_ascii=False), encoding="utf-8")
        out_custom = self.tmp / "custom_out.docx"
        pc = run_py(FILL, ["--template", custom, "--data", data_file, "-o", out_custom, "--optional", "备注"])
        self.assertEqual(pc.returncode, 0, pc.stderr)
        ctext = "\n".join(p.text for p in Document(str(out_custom)).paragraphs)
        self.assertIn("关于测试的通知", ctext)
        self.assertIn("联系人：王五", ctext)
        self.assertNotIn("{{备注}}", ctext)
        self.assertNotIn("[待补充：备注]", ctext)
        # 自定义模板未声明可选：缺失备注 → [待补充：备注]
        out_custom2 = self.tmp / "custom_out2.docx"
        pc2 = run_py(FILL, ["--template", custom, "--data", data_file, "-o", out_custom2])
        self.assertEqual(pc2.returncode, 0, pc2.stderr)
        ctext2 = "\n".join(p.text for p in Document(str(out_custom2)).paragraphs)
        self.assertIn("[待补充：备注]", ctext2)
        # 表格单元格中的占位符
        custom_tbl = self.tmp / "table.docx"
        dt = Document()
        table = dt.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "姓名：{{姓名}}"
        table.cell(0, 1).text = "{{岗位}}"
        dt.save(str(custom_tbl))
        tf = self.tmp / "table.json"
        tf.write_text(json.dumps({"姓名": "赵六", "岗位": "工程师"}, ensure_ascii=False), encoding="utf-8")
        out_tbl = self.tmp / "table_out.docx"
        pt = run_py(FILL, ["--template", custom_tbl, "--data", tf, "-o", out_tbl])
        self.assertEqual(pt.returncode, 0, pt.stderr)
        dtxt = "\n".join(c.text for t in Document(str(out_tbl)).tables for row in t.rows for c in row.cells)
        self.assertIn("姓名：赵六", dtxt)
        self.assertIn("工程师", dtxt)
        self.assertNotIn("{{", dtxt)

    def test_official_letter_full(self):
        out = self.tmp / "函.docx"
        proc, _ = fill("official-letter", LETTER_FULL, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("必填字段: 全部已填", proc.stdout)
        doc = Document(str(out))
        assert_a4_gongwen(self, doc)
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("{{", text)
        self.assertNotIn("[待补充", text)
        flag = find_para(doc, "XX省人民政府办公厅", "发文机关标志")
        self.assertEqual(flag.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(flag.runs[0]), "方正小标宋简体")
        self.assertEqual(str(flag.runs[0].font.color.rgb), "C00000")
        self.assertEqual(flag.runs[0].font.size.pt, 28.0)
        # 红色双线：上粗下细
        dbl = [p for p in doc.paragraphs if p.style is not None and p.style.name == "Normal" and p_borders(p)]
        self.assertEqual(len(dbl), 1)
        b = p_borders(dbl[0])
        self.assertEqual(b.get("top", {}).get("color"), "C00000")
        self.assertEqual(b.get("bottom", {}).get("color"), "C00000")
        self.assertGreater(b["top"]["sz"], b["bottom"]["sz"])
        # 可选发文字号：居右空一字
        docnum = find_para(doc, "X政办函〔2026〕12号", "函件发文字号")
        self.assertEqual(docnum.alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertAlmostEqual(docnum.paragraph_format.right_indent.pt, 16.0, delta=0.5)
        self.assertEqual(east_asia(docnum.runs[0]), "仿宋_GB2312")
        self.assertEqual(docnum.runs[0].font.size.pt, 16.0)
        title = find_para(doc, "关于商请协助做好XX论坛筹备工作的函", "公文标题")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(title.runs[0]), "方正小标宋简体")
        self.assertEqual(title.runs[0].font.size.pt, 22.0)
        self.assertAlmostEqual(title.paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        recipient = find_para(doc, "XX市人民政府：", "主送机关")
        self.assertEqual(recipient.paragraph_format.first_line_indent.pt, 0.0)
        self.assertEqual(find_para(doc, "一、协助事项", "一级标题").runs[0].font.size.pt, 16.0)
        self.assertEqual(east_asia(find_para(doc, "一、协助事项", "一级标题").runs[0]), "黑体")
        self.assertEqual(east_asia(find_para(doc, "（一）联系方式", "二级标题").runs[0]), "楷体")
        self.assertIn("联系人：李四，联系电话：0551-12345678。", text)
        signs = by_style(doc, "落款")
        self.assertEqual([p.text for p in signs], ["XX省人民政府办公厅", "2026年5月27日"])
        self.assertAlmostEqual(signs[0].paragraph_format.right_indent.pt, 32.0, delta=0.5)
        self.assertAlmostEqual(signs[1].paragraph_format.right_indent.pt, 64.0, delta=0.5)
        # 首页不显示页码；奇偶页 footers 有 PAGE 域
        sec = doc.sections[0]
        self.assertTrue(sec.different_first_page_header_footer)
        self.assertNotIn("PAGE", "".join(p.text for p in sec.first_page_footer.paragraphs))
        self.assertEqual(sec.first_page_footer.paragraphs[0].text.strip(), "")
        self.assertEqual(sec.footer.paragraphs[0].text.strip(), "— 1 —")
        self.assertEqual(sec.even_page_footer.paragraphs[0].text.strip(), "— 1 —")
        self.assertEqual(sec.footer.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(sec.even_page_footer.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.LEFT)
        fx = footer_xml_map(out)
        self.assertIn("<w:evenAndOddHeaders/>", fx["__settings__"])
        footers = [v for k, v in fx.items() if k.startswith("word/footer")]
        self.assertEqual(len(footers), 3)
        self.assertEqual(len([x for x in footers if "PAGE" in x]), 2)
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["summary"]["infos"], 1)
        self.assertIn("footer_first_blank", codes(report))
        self.assertEqual(report["doc_type"], "函")

    def test_official_letter_minimal_optional_removed(self):
        out = self.tmp / "letter_min.docx"
        proc, _ = fill("official-letter", LETTER_MIN, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("必填字段: 全部已填", proc.stdout)
        for removed in ("发文字号", "主送机关", "一级标题", "正文第二段", "二级标题", "正文第三段"):
            self.assertIn(removed, proc.stdout)
        doc = Document(str(out))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("{{", text)
        self.assertNotIn("[待补充", text)
        self.assertNotIn("X政办函", text)
        self.assertEqual(by_style(doc, "主送机关"), [])
        self.assertEqual(len(by_style(doc, "一级标题")), 0)
        bodies = by_style(doc, "正文")
        self.assertEqual(bodies[0].text, "现商请贵市协助做好论坛筹备工作。")
        # 无主送机关：正文首段标题下空二行
        self.assertAlmostEqual(bodies[0].paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        # 无发文字号：标题段前距仍为 2 行（相对红线下）
        title = find_para(doc, "关于商请协助做好XX论坛筹备工作的函", "公文标题")
        self.assertAlmostEqual(title.paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        self.assertIn("专此函达。", text)
        self.assertIn("联系人：李四，联系电话：0551-12345678。", text)
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["doc_type"], "函")

    def test_meeting_material_full_and_minimal(self):
        out = self.tmp / "讲话.docx"
        proc, _ = fill("meeting-material", MEETING_FULL, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("必填字段: 全部已填", proc.stdout)
        doc = Document(str(out))
        assert_a4_gongwen(self, doc)
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("{{", text)
        self.assertNotIn("[待补充", text)
        head = find_para(doc, "全市数字化转型工作推进会", "会议资料头")
        self.assertEqual(head.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(head.runs[0]), "楷体")
        self.assertEqual(head.runs[0].font.size.pt, 16.0)
        title = find_para(doc, "在全市数字化转型工作推进会上的讲话", "公文标题")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(title.runs[0]), "方正小标宋简体")
        self.assertEqual(title.runs[0].font.size.pt, 22.0)
        meta = find_para(doc, "张三", "会议资料信息")
        self.assertEqual(meta.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertIn("2026年5月27日", meta.text)
        self.assertEqual(meta.runs[0].font.size.pt, 14.0)
        self.assertEqual(east_asia(meta.runs[0]), "仿宋_GB2312")
        self.assertEqual(find_para(doc, "同志们：", "主送机关").paragraph_format.first_line_indent.pt, 0.0)
        h1s = by_style(doc, "一级标题")
        self.assertEqual([p.text for p in h1s], ["一、肯定成绩，坚定信心", "二、正视问题，补齐短板", "三、聚焦重点，狠抓落实"])
        for p in h1s:
            self.assertEqual(east_asia(p.runs[0]), "黑体")
            self.assertAlmostEqual(p.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        self.assertEqual(len(by_style(doc, "正文")), 5)
        self.assertEqual(by_style(doc, "落款"), [])  # 会议材料无落款
        # 所有页显示页码
        self.assertFalse(doc.sections[0].different_first_page_header_footer)
        self.assertEqual(doc.sections[0].footer.paragraphs[0].text.strip(), "— 1 —")
        self.assertEqual(doc.sections[0].even_page_footer.paragraphs[0].text.strip(), "— 1 —")
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["summary"]["infos"], 1)
        self.assertIn("no_date", codes(report))
        self.assertEqual(report["doc_type"], "讲话")
        # 最小字段：仅标题，其余可选全删
        out2 = self.tmp / "讲话_min.docx"
        proc2, _ = fill("meeting-material", MEETING_MIN, out2)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        doc2 = Document(str(out2))
        non_empty = [p.text for p in doc2.paragraphs if p.text.strip()]
        self.assertEqual(non_empty, ["在全市数字化转型工作推进会上的讲话"])
        self.assertEqual(by_style(doc2, "正文"), [])
        aproc2, report2 = audit_json(out2, "--strict")
        self.assertEqual(aproc2.returncode, 0, report2["issues"])
        self.assertEqual(report2["summary"]["errors"], 0)
        self.assertEqual(report2["summary"]["warnings"], 0)


# ── 4. 草稿转规范版式 ──────────────────────────────────────────────────────────

class FormatGongwenTest(BaseTest):
    def _write(self, name, content):
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_markdown_draft_to_docx_and_audit(self):
        src = self._write("draft.md", DRAFT_MD)
        out = self.tmp / "通知.docx"
        proc = run_py(FORMAT, [src, "-o", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("已生成", proc.stdout)
        self.assertIn("一级 2", proc.stdout)
        self.assertIn("二级 1", proc.stdout)
        self.assertIn("三级 2", proc.stdout)
        self.assertEqual(src.read_text(encoding="utf-8"), DRAFT_MD)  # 源文件不被改写
        doc = Document(str(out))
        assert_a4_gongwen(self, doc)
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("##", text)
        self.assertNotIn("**", text)
        title = find_para(doc, "关于开展安全生产专项检查的通知", "公文标题")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertEqual(east_asia(title.runs[0]), "方正小标宋简体")
        self.assertEqual(title.runs[0].font.size.pt, 22.0)
        recipient = find_para(doc, "各市、县人民政府，省政府各部门：", "主送机关")
        self.assertEqual(recipient.paragraph_format.first_line_indent.pt, 0.0)
        self.assertEqual(east_asia(recipient.runs[0]), "仿宋_GB2312")
        h1s = by_style(doc, "一级标题")
        self.assertEqual([p.text for p in h1s], ["一、总体要求", "二、工作要求"])
        for p in h1s:
            self.assertEqual(east_asia(p.runs[0]), "黑体")
            self.assertEqual(p.runs[0].font.size.pt, 16.0)
            self.assertAlmostEqual(p.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
            self.assertEqual(p.alignment, WD_ALIGN_PARAGRAPH.LEFT)
        h2 = by_style(doc, "二级标题")
        self.assertEqual([p.text for p in h2], ["（一）检查范围"])
        self.assertEqual(east_asia(h2[0].runs[0]), "楷体")
        h3 = by_style(doc, "三级标题")
        self.assertEqual([p.text for p in h3], ["1.重点企业", "2.一般企业"])
        for p in h3:
            self.assertEqual(east_asia(p.runs[0]), "仿宋_GB2312")
            self.assertAlmostEqual(p.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        bodies = by_style(doc, "正文")
        self.assertEqual(len(bodies), 6)
        # 有主送机关时：正文首段紧随主送，段前 0
        self.assertEqual(bodies[0].paragraph_format.space_before.pt, 0.0)
        self.assertEqual(bodies[0].text, "为深入贯彻落实安全生产工作部署，现就开展专项检查有关事项通知如下：")
        for p in bodies:
            self.assertEqual(p.alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
            self.assertEqual(east_asia(p.runs[0]), "仿宋_GB2312")
            self.assertEqual(p.runs[0].font.size.pt, 16.0)
            self.assertAlmostEqual(p.paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
            self.assertEqual(first_line_chars(p), "200")
            self.assertTrue(run_applies_line_exact(p))
        att = by_style(doc, "附件说明")
        self.assertEqual([p.text for p in att], ["附件：专项检查任务分工表"])
        self.assertAlmostEqual(att[0].paragraph_format.first_line_indent.pt, 32.0, delta=0.5)
        self.assertAlmostEqual(att[0].paragraph_format.space_before.pt, LINE_PT, delta=0.2)
        signs = by_style(doc, "落款")
        self.assertEqual([p.text for p in signs], ["XX省人民政府", "2026年5月27日"])
        self.assertEqual(signs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertAlmostEqual(signs[0].paragraph_format.right_indent.pt, 32.0, delta=0.5)
        self.assertAlmostEqual(signs[1].paragraph_format.right_indent.pt, 64.0, delta=0.5)
        self.assertAlmostEqual(signs[0].paragraph_format.space_before.pt, LINE_PT, delta=0.2)
        sec = doc.sections[0]
        self.assertTrue(doc.settings.odd_and_even_pages_header_footer)
        self.assertEqual(sec.footer.paragraphs[0].text.strip(), "— 1 —")
        self.assertEqual(sec.even_page_footer.paragraphs[0].text.strip(), "— 1 —")
        self.assertEqual(sec.footer.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.RIGHT)
        self.assertEqual(sec.even_page_footer.paragraphs[0].alignment, WD_ALIGN_PARAGRAPH.LEFT)
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0, "infos": 0})
        self.assertEqual(report["doc_type"], "通知")
        self.assertEqual(report["stats"]["headings"], {"h1": 2, "h2": 1, "h3": 2, "h4": 0})

    def test_markdown_existing_numbers_preserved_and_counters_synced(self):
        md = """# 关于XX工作的通报

各有关单位：

## 一、基本情况

### （一）主要成效

各项工作有序推进。

### 补充说明

需要持续改进。

XX市人民政府

2026年5月27日
"""
        src = self._write("numbered.md", md)
        out = self.tmp / "numbered.docx"
        proc = run_py(FORMAT, [src, "-o", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = Document(str(out))
        self.assertEqual([p.text for p in by_style(doc, "一级标题")], ["一、基本情况"])
        self.assertEqual([p.text for p in by_style(doc, "二级标题")], ["（一）主要成效", "（二）补充说明"])
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])

    def test_txt_with_overrides_and_no_recipient_layout(self):
        txt = self._write("draft.txt", "各有关单位：\n\n请于2026年6月30日前报送总结。\n\n旧机关名\n\n2026-05-27\n")
        out = self.tmp / "override.docx"
        proc = run_py(FORMAT, [txt, "-o", out, "--title", "关于报送工作总结的通知", "--recipient", "各有关单位", "--issuer", "XX办公室", "--date", "2026-05-27"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("2026年5月27日", proc.stdout)
        doc = Document(str(out))
        title = find_para(doc, "关于报送工作总结的通知", "公文标题")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        recipient = find_para(doc, "各有关单位：", "主送机关")
        self.assertNotIn("各有关单位：\n", recipient.text)
        bodies = by_style(doc, "正文")
        self.assertEqual([p.text for p in bodies], ["请于2026年6月30日前报送总结。"])
        self.assertEqual(bodies[0].paragraph_format.space_before.pt, 0.0)
        signs = by_style(doc, "落款")
        self.assertEqual([p.text for p in signs], ["XX办公室", "2026年5月27日"])
        self.assertNotIn("旧机关名", "\n".join(p.text for p in doc.paragraphs))
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])
        # 无 --recipient、无主送机关：正文首段标题下空二行
        txt2 = self._write("norecipient.txt", "关于简化流程的通知\n\n为进一步优化服务，现就有关事项通知如下。\n\nXX市人民政府\n\n2026年5月27日\n")
        out2 = self.tmp / "norecipient.docx"
        proc2 = run_py(FORMAT, [txt2, "-o", out2])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("主送机关: （无）", proc2.stdout)
        doc2 = Document(str(out2))
        self.assertEqual(by_style(doc2, "主送机关"), [])
        self.assertAlmostEqual(by_style(doc2, "正文")[0].paragraph_format.space_before.pt, 2 * LINE_PT, delta=0.2)
        aproc2, report2 = audit_json(out2, "--strict")
        self.assertEqual(aproc2.returncode, 0, report2["issues"])
        self.assertEqual(report2["summary"]["warnings"], 0)
        self.assertIn("no_recipient", codes(report2))

    def test_docx_input_and_table_not_migrated(self):
        src_docx = self.tmp / "source.docx"
        d = Document()
        d.add_paragraph("关于开展专项检查的通知")
        d.add_paragraph("各有关单位：")
        d.add_paragraph("为做好专项检查，现将有关事项通知如下：")
        d.add_paragraph("一、检查范围")
        d.add_paragraph("覆盖重点行业领域。")
        d.add_paragraph("（一）重点对象")
        d.add_paragraph("1.重点企业")
        d.add_paragraph("实行全覆盖检查。")
        tbl = d.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "附表"
        tbl.cell(1, 0).text = "不应迁移"
        d.add_paragraph("XX市人民政府")
        d.add_paragraph("2026年5月27日")
        d.save(str(src_docx))
        out = self.tmp / "from_docx.docx"
        proc = run_py(FORMAT, [src_docx, "-o", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("表格", proc.stdout)
        doc = Document(str(out))
        self.assertEqual(len(doc.tables), 0)
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("不应迁移", text)
        self.assertIn("一、检查范围", [p.text for p in by_style(doc, "一级标题")])
        self.assertIn("（一）重点对象", [p.text for p in by_style(doc, "二级标题")])
        self.assertIn("1.重点企业", [p.text for p in by_style(doc, "三级标题")])
        self.assertEqual([p.text for p in by_style(doc, "落款")], ["XX市人民政府", "2026年5月27日"])
        aproc, report = audit_json(out, "--strict")
        self.assertEqual(aproc.returncode, 0, report["issues"])

    def test_error_paths(self):
        out = self.tmp / "x.docx"
        # 输入不存在
        p1 = run_py(FORMAT, [self.tmp / "missing.md", "-o", out])
        self.assertEqual(p1.returncode, 1)
        self.assertIn("找不到输入文件", p1.stderr)
        self.assertFalse(out.exists())
        # 不支持的扩展名
        pdf = self._write("a.pdf", "%PDF-1.4")
        p2 = run_py(FORMAT, [pdf, "-o", out])
        self.assertEqual(p2.returncode, 1)
        self.assertIn("不支持的输入格式", p2.stderr)
        # 无正文
        only_title = self._write("only_title.md", "# 关于XX的通知\n")
        p3 = run_py(FORMAT, [only_title, "-o", out])
        self.assertEqual(p3.returncode, 1)
        self.assertIn("没有正文段落", p3.stderr)
        self.assertFalse(out.exists())
        # --allow-empty-body 允许
        p4 = run_py(FORMAT, [only_title, "-o", out, "--allow-empty-body"])
        self.assertEqual(p4.returncode, 0, p4.stderr)
        self.assertTrue(out.is_file())
        # 非法 --date
        src = self._write("valid.md", DRAFT_MD)
        out2 = self.tmp / "y.docx"
        p5 = run_py(FORMAT, [src, "-o", out2, "--date", "not-a-date"])
        self.assertEqual(p5.returncode, 1)
        self.assertIn("--date", p5.stderr)
        self.assertFalse(out2.exists())
        # 输出与输入相同（docx）→ 拒绝覆盖
        src_docx = self.tmp / "same.docx"
        Document().save(str(src_docx))
        p6 = run_py(FORMAT, [src_docx, "-o", src_docx])
        self.assertEqual(p6.returncode, 1)
        self.assertIn("不能与输入相同", p6.stderr)
        # 输出非 .docx
        p7 = run_py(FORMAT, [src, "-o", self.tmp / "out.txt"])
        self.assertEqual(p7.returncode, 1)
        self.assertIn(".docx", p7.stderr)


# ── 5. 格式审查 ───────────────────────────────────────────────────────────────

def _docx_text_runs(doc, text, *, font="微软雅黑", size=12.0, bold=False, color="000000", align=None, first=None):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.name = font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    rfonts.set(qn("w:eastAsia"), font)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    if align is not None:
        p.alignment = align
    if first is not None:
        p.paragraph_format.first_line_indent = Pt(first)
    return p


class AuditGongwenTest(BaseTest):
    def test_bad_docx_reports_expected_errors_and_warnings(self):
        bad = self.tmp / "bad.docx"
        doc = Document()  # 默认 Letter 纸张 + 1 英寸页边距；无页码
        _docx_text_runs(doc, "关于XX工作的报告", size=22.0, color="1F4E79", align=WD_ALIGN_PARAGRAPH.CENTER)
        _docx_text_runs(doc, "各单位:", size=16.0, align=WD_ALIGN_PARAGRAPH.LEFT, first=21.0)
        _docx_text_runs(doc, "一、总体情况", size=12.0, align=WD_ALIGN_PARAGRAPH.LEFT)
        _docx_text_runs(doc, "我们取得了全面领先的成绩,大家注意,请批示。[待补充：数据]", size=12.0, align=WD_ALIGN_PARAGRAPH.LEFT)
        _docx_text_runs(doc, "三、工作要求", size=12.0, align=WD_ALIGN_PARAGRAPH.LEFT)
        _docx_text_runs(doc, "1.具体措施", size=12.0, align=WD_ALIGN_PARAGRAPH.LEFT)
        _docx_text_runs(doc, "XX市人民政府", size=12.0, align=WD_ALIGN_PARAGRAPH.RIGHT)
        _docx_text_runs(doc, "2026年05月07日", size=12.0, align=WD_ALIGN_PARAGRAPH.RIGHT)
        doc.save(str(bad))
        proc, report = audit_json(bad)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(report["ok"])
        found = codes(report)
        expected = {
            "page_size", "page_margin",
            "footer_even_odd", "footer_missing_page_field",
            "title_font", "title_color",
            "recipient_font", "recipient_indent", "recipient_colon",
            "body_font", "body_size", "body_indent", "body_spacing",
            "heading_font", "heading_size", "heading_indent", "heading_spacing",
            "signature_font", "signature_size", "signature_indent",
            "date_font", "date_size", "date_indent", "date_format",
            "numbering_sequence", "numbering_skip",
            "doc_type_report_request", "v1_placeholder", "wording_absolute", "wording_colloquial", "punctuation_halfwidth",
        }
        missing = expected - found
        self.assertFalse(missing, f"未检出的预期问题: {missing}；实际: {sorted(found)}")
        self.assertGreaterEqual(report["summary"]["errors"], 10)
        self.assertGreaterEqual(report["summary"]["warnings"], 10)
        self.assertEqual(report["doc_type"], "报告")
        self.assertEqual(report["page"]["page_width_mm"], 215.9)
        # 每条问题带定位与可读信息
        for item in report["issues"]:
            self.assertIn(item["severity"], ("error", "warning", "info"))
            self.assertTrue(item["code"])
            self.assertTrue(item["location"])
            self.assertTrue(item["message"])
        # 默认：有 error → 退出码 1；--strict 仍为 1；markdown 输出含报告标题
        p2, _ = audit_json(bad, "--strict")
        self.assertEqual(p2.returncode, 1)
        md = run_py(AUDIT, [bad, "--doc-type", "请示"])
        self.assertEqual(md.returncode, 1)
        self.assertIn("# 公文格式审查报告", md.stdout)
        self.assertIn("未做 Word/LibreOffice 渲染", md.stdout)
        self.assertIn("识别文种：请示", md.stdout)

    def test_warnings_only_exit_codes(self):
        src = self.tmp / "report.md"
        src.write_text(REPORT_WARN_MD, encoding="utf-8")
        out = self.tmp / "report.docx"
        fproc = run_py(FORMAT, [src, "-o", out])
        self.assertEqual(fproc.returncode, 0, fproc.stderr)
        proc, report = audit_json(out)
        self.assertEqual(proc.returncode, 0, report["issues"])  # 默认：只有 warning 仍成功
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertGreaterEqual(report["summary"]["warnings"], 4)
        found = codes(report)
        for code in ("doc_type_report_request", "v1_placeholder", "wording_absolute", "punctuation_halfwidth"):
            self.assertIn(code, found)
        self.assertEqual(report["doc_type"], "报告")
        # --strict：warning 视为失败
        proc2, report2 = audit_json(out, "--strict")
        self.assertEqual(proc2.returncode, 1)
        self.assertEqual(report2["summary"]["errors"], 0)
        self.assertGreaterEqual(report2["summary"]["warnings"], 4)
        # 指定 --doc-type 报告 → 同样；指定 请示 → 不再报报告夹带请示
        proc3, report3 = audit_json(out, "--doc-type", "请示")
        self.assertEqual(proc3.returncode, 0)
        self.assertNotIn("doc_type_report_request", codes(report3))
        self.assertNotIn("doc_type_please", codes(report3))  # 正文含“请批示”
        # 指定 通知 等无文种规则 → 无 doc_type_*
        proc4, report4 = audit_json(out, "--doc-type", "通知")
        self.assertFalse(any(c.startswith("doc_type_") for c in codes(report4)))

    def test_text_rule_variants(self):
        # 请示缺请批语；批复无明确意见；函无结束语；占位符 {{}} 为错误
        cases = [
            ("# 关于申请经费的请示\n\n市财政局：\n\n一、基本情况\n\n因工作需要，现申请专项经费。\n\nXX市人民政府\n\n2026年5月27日\n", "请示", {"doc_type_please"}, 0),
            ("# 关于XX事项的批复\n\nXX局：\n\n一、来文收悉\n\n经研究，现就有关事项答复如下。\n\nXX市人民政府\n\n2026年5月27日\n", "批复", {"doc_type_reply"}, 0),
            ("# 关于商请协助的函\n\nXX局：\n\n一、商请事项\n\n请贵局协助提供有关资料。\n\nXX市人民政府\n\n2026年5月27日\n", "函", {"doc_type_letter_ending"}, 0),
            ("# 关于XX工作的通知\n\n各单位：\n\n现将《{{文件名称}}》印发给你们，请认真贯彻执行。\n\nXX市人民政府\n\n2026年5月27日\n", "通知", {"v1_template_brace"}, 1),
        ]
        for idx, (md, dtype, expected_codes, expected_errors) in enumerate(cases):
            src = self.tmp / f"case{idx}.md"
            src.write_text(md, encoding="utf-8")
            out = self.tmp / f"case{idx}.docx"
            fp = run_py(FORMAT, [src, "-o", out])
            self.assertEqual(fp.returncode, 0, fp.stderr)
            proc, report = audit_json(out)
            found = codes(report)
            self.assertEqual(report["doc_type"], dtype, md[:20])
            self.assertTrue(expected_codes <= found, f"{dtype}: 缺 {expected_codes - found}，实际 {sorted(found)}")
            self.assertEqual(report["summary"]["errors"], expected_errors, f"{dtype}: {report['issues']}")

    def test_input_errors(self):
        p1 = run_py(AUDIT, [self.tmp / "missing.docx"])
        self.assertEqual(p1.returncode, 2)
        self.assertIn("找不到 DOCX", p1.stderr)
        bad = self.tmp / "not_docx.txt"
        bad.write_text("hello", encoding="utf-8")
        p2 = run_py(AUDIT, [bad])
        self.assertEqual(p2.returncode, 2)
        self.assertIn("仅支持 .docx", p2.stderr)
        corrupt = self.tmp / "corrupt.docx"
        corrupt.write_bytes(b"not a zip")
        p3 = run_py(AUDIT, [corrupt])
        self.assertEqual(p3.returncode, 2)
        self.assertIn("无法读取 DOCX", p3.stderr)

    def test_checklist_cli(self):
        expected = {"standard": ["37", "35", "28", "26", "156", "小标宋", "仿宋", "黑体", "楷体", "PAGE"],
                    "letter": ["30mm", "红色双线", "首页不显示页码"],
                    "order": ["命令", "20mm", "签名章"],
                    "minutes": ["纪要", "35mm", "列席"]}
        for kind, tokens in expected.items():
            proc = run_py(CHECKLIST, ["--type", kind])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for token in tokens:
                self.assertIn(token, proc.stdout, f"{kind} 缺少 {token}")
            proc_json = run_py(CHECKLIST, ["--type", kind, "--format", "json"])
            self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
            data = json.loads(proc_json.stdout)
            self.assertEqual(data["type"], kind)
            self.assertGreaterEqual(len(data["items"]), 4)
        bad = run_py(CHECKLIST, ["--type", "unknown"])
        self.assertEqual(bad.returncode, 2)
        self.assertIn("invalid choice", bad.stderr)

    def test_custom_external_docx_heuristic_role_detection(self):
        # 外部生成的无内置样式 DOCX：靠字号/居中/日期/冒号行启发式审查，仍应检出硬伤
        path = self.tmp / "external.docx"
        doc = Document()
        sec = doc.sections[0]
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin, sec.bottom_margin, sec.left_margin, sec.right_margin = Cm(3.7), Cm(3.5), Cm(2.8), Cm(2.6)
        _docx_text_runs(doc, "关于XX工作的通知", font="方正小标宋简体", size=22.0, align=WD_ALIGN_PARAGRAPH.CENTER)
        _docx_text_runs(doc, "各单位：", font="仿宋_GB2312", size=16.0, align=WD_ALIGN_PARAGRAPH.LEFT)
        p = _docx_text_runs(doc, "请于2026年6月30日前报送总结。", font="仿宋_GB2312", size=16.0, align=WD_ALIGN_PARAGRAPH.JUSTIFY, first=32.0)
        pf = p.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(29.0)
        doc.save(str(path))
        proc, report = audit_json(path)
        self.assertEqual(proc.returncode, 1, report["issues"])  # 缺页码 → error，阻断
        self.assertEqual(report["doc_type"], "通知")
        # 标题/正文可识别；缺页码/页脚距边界是主要问题
        found = codes(report)
        self.assertIn("footer_even_odd", found)
        self.assertIn("footer_missing_page_field", found)
        self.assertNotIn("title_missing", found)
        self.assertNotIn("body_font", found)
        self.assertNotIn("body_indent", found)
        self.assertNotIn("body_spacing", found)
        self.assertIn("no_date", found)


# ── 6. 简历内容检查 ───────────────────────────────────────────────────────────

class ResumeLintTest(BaseTest):
    def _write(self, name, content):
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_good_resume_clean_and_strict(self):
        src = self._write("good.md", GOOD_RESUME_MD)
        proc, report = lint_json(src, "--strict")
        self.assertEqual(proc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"], {"errors": 0, "warnings": 0, "infos": 0})
        self.assertEqual(report["stats"]["sections"], 5)
        self.assertEqual(report["stats"]["date_ranges"], 3)
        self.assertGreaterEqual(report["stats"]["achievements"], 3)
        self.assertEqual(report["stats"]["quantified"], report["stats"]["achievements"])
        self.assertEqual(report["stats"]["placeholder_hits"], 0)
        self.assertEqual(report["keywords"]["source"], "none")
        md = run_py(LINT, [src])
        self.assertEqual(md.returncode, 0)
        self.assertIn("# 简历内容检查报告", md.stdout)
        self.assertIn("未发现错误、警告或提示", md.stdout)

    def test_bad_resume_detects_issues(self):
        src = self._write("bad.md", BAD_RESUME_MD)
        proc, report = lint_json(src)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(report["ok"])
        found = codes(report)
        expected = {"missing_email", "missing_intention", "placeholder", "sensitive_id", "sensitive_personal",
                    "missing_section", "too_short", "date_format_mixed", "date_order",
                    "unquantified", "weak_verb", "subjective_words"}
        missing = expected - found
        self.assertFalse(missing, f"未检出: {missing}；实际: {sorted(found)}")
        self.assertGreaterEqual(report["summary"]["errors"], 1)
        self.assertGreaterEqual(report["summary"]["warnings"], 8)
        self.assertEqual(report["stats"]["unquantified"], report["stats"]["achievements"])
        # 手机号存在 → 不应报 missing_phone
        self.assertNotIn("missing_phone", found)
        # 日期格式混合：dot + dash
        fmt_issue = next(i for i in report["issues"] if i["code"] == "date_format_mixed")
        self.assertIn("YYYY.MM", fmt_issue["message"])
        self.assertIn("YYYY-MM", fmt_issue["message"])
        # 敏感信息 error 为 ID
        id_issue = next(i for i in report["issues"] if i["code"] == "sensitive_id")
        self.assertEqual(id_issue["severity"], "error")
        # 占位符 token 包含 某某公司 与 XX
        ph = next(i for i in report["issues"] if i["code"] == "placeholder")
        self.assertIn("某某公司", ph["message"])
        self.assertIn("XX", ph["message"])
        # 显式关键词缺失 → warning keyword_missing，退出码 1（已有 error），strict 也 1
        proc2, report2 = lint_json(src, "--keywords", "Python,SQL,数据分析,项目管理", "--strict")
        self.assertEqual(proc2.returncode, 1)
        kw = report2["keywords"]
        self.assertEqual(kw["source"], "explicit")
        self.assertEqual(kw["missing_explicit"], ["Python", "SQL", "数据分析", "项目管理"])
        kw_issue = next(i for i in report2["issues"] if i["code"] == "keyword_missing")
        self.assertEqual(kw_issue["severity"], "warning")

    def test_missing_phone_and_no_name(self):
        txt = self._write("nophone.md", "## 工作经历\n\n**某公司** | 工程师 | 2023.01 - 2024.01\n- 主导接口优化，响应时间降低 30%。\n")
        proc, report = lint_json(txt)
        self.assertEqual(proc.returncode, 1)
        found = codes(report)
        for code in ("missing_phone", "missing_email", "missing_intention", "missing_name", "missing_section"):
            self.assertIn(code, found)
        phone_issue = next(i for i in report["issues"] if i["code"] == "missing_phone")
        self.assertEqual(phone_issue["severity"], "error")

    def test_keywords_explicit_and_jd(self):
        src = self._write("good.md", GOOD_RESUME_MD)
        # 显式关键词：命中 Python/SQL/数据分析，缺 项目管理/React
        proc, report = lint_json(src, "--keywords", "Python,SQL,数据分析,项目管理,React")
        self.assertEqual(proc.returncode, 0, report["issues"])  # warning 不阻断默认
        self.assertEqual(report["summary"]["warnings"], 1)
        kw = report["keywords"]
        self.assertEqual(kw["source"], "explicit")
        self.assertEqual(set(kw["matched"]), {"Python", "SQL", "数据分析"})
        self.assertEqual(set(kw["missing_explicit"]), {"项目管理", "React"})
        issue = next(i for i in report["issues"] if i["code"] == "keyword_missing")
        self.assertEqual(issue["severity"], "warning")
        self.assertIn("项目管理", issue["message"])
        # --strict 下 keyword_missing warning → 失败
        proc_strict, _ = lint_json(src, "--keywords", "项目管理", "--strict")
        self.assertEqual(proc_strict.returncode, 1)
        # --jd 自动抽取（英文技能词 + 内置中文词表）
        jd = self._write("jd.txt", "岗位要求：熟悉 Python、SQL、React，具备数据分析与项目管理经验，能够独立完成需求分析。\n")
        proc2, report2 = lint_json(src, "--jd", jd)
        self.assertEqual(proc2.returncode, 0, report2["issues"])
        kw2 = report2["keywords"]
        self.assertEqual(kw2["source"], "jd")
        self.assertIn("Python", kw2["matched"])
        self.assertIn("SQL", kw2["matched"])
        self.assertIn("数据分析", kw2["matched"])
        self.assertIn("React", kw2["missing_auto"])
        self.assertIn("项目管理", kw2["missing_auto"])
        auto_issue = next(i for i in report2["issues"] if i["code"] == "keyword_missing")
        self.assertEqual(auto_issue["severity"], "info")
        # 仅 info：strict 仍成功
        proc3, _ = lint_json(src, "--jd", jd, "--strict")
        self.assertEqual(proc3.returncode, 0)
        # --jd 文件不存在（读取失败不输出 JSON，退出码 2）
        proc4 = run_py(LINT, [src, "--jd", self.tmp / "no_jd.txt", "--format", "json"])
        self.assertEqual(proc4.returncode, 2)
        self.assertIn("找不到 JD 文件", proc4.stderr)

    def test_date_present_order_detection(self):
        md = self._write("present.md", """# 林晓

电话：13800001234 | 邮箱：linxiao@example.com

## 求职意向

后端开发工程师

## 工作经历

**甲公司** | 后端工程师 | 2022.07 - 至今
- 主导接口优化，响应时间降低 30%。

**乙公司** | 后端工程师 | 2024.01 - 2024.06
- 设计对账平台，覆盖 12 条业务线。

## 专业技能

- 后端：熟练掌握 Python、SQL。
""")
        proc, report = lint_json(md)
        self.assertEqual(proc.returncode, 0, report["issues"])
        found = codes(report)
        self.assertIn("date_order", found)
        self.assertIn("date_present_order", found)
        present_issue = next(i for i in report["issues"] if i["code"] == "date_present_order")
        self.assertEqual(present_issue["severity"], "warning")
        self.assertIn("至今", present_issue["message"])

    def test_unknown_section_and_missing_intention(self):
        md = self._write("weird.md", "# 林晓\n\n电话：13800001234 | 邮箱：linxiao@example.com\n\n## 我的旅程\n\n- 负责开发工作\n")
        proc, report = lint_json(md)
        self.assertEqual(proc.returncode, 0)
        found = codes(report)
        for code in ("missing_intention", "missing_section"):
            self.assertIn(code, found)
        self.assertEqual(report["stats"]["sections"], 1)
        self.assertEqual(report["sections"][0]["canonical"], "other")

    def test_max_chars_and_too_long(self):
        src = self._write("good.md", GOOD_RESUME_MD)
        proc, report = lint_json(src, "--max-chars", "100")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("too_long", codes(report))
        proc2, _ = lint_json(src, "--max-chars", "100", "--strict")
        self.assertEqual(proc2.returncode, 1)
        md = run_py(LINT, [src, "--max-chars", "100"])
        self.assertIn("too_long", md.stdout)

    def test_docx_ats_risks_table_header(self):
        path = self.tmp / "table_resume.docx"
        doc = Document()
        doc.add_paragraph("林晓")
        doc.add_paragraph("电话：13800001234 | 邮箱：linxiao@example.com")
        doc.add_paragraph("求职意向：后端开发工程师")
        table = doc.add_table(rows=2, cols=1)
        table.cell(0, 0).text = "工作经历"
        table.cell(1, 0).text = "云杉科技有限公司 | 2022.07 - 至今"
        doc.sections[0].header.paragraphs[0].text = "林晓的简历"
        doc.save(str(path))
        proc, report = lint_json(path)
        found = codes(report)
        self.assertIn("ats_table", found)
        self.assertIn("ats_header_footer", found)
        table_issue = next(i for i in report["issues"] if i["code"] == "ats_table")
        self.assertIn("1 个表格", table_issue["message"])

    def test_error_paths(self):
        p1 = run_py(LINT, [self.tmp / "missing.md"])
        self.assertEqual(p1.returncode, 2)
        self.assertIn("找不到简历文件", p1.stderr)
        pdf = self.tmp / "a.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        p2 = run_py(LINT, [pdf])
        self.assertEqual(p2.returncode, 2)
        self.assertIn("不支持的简历格式", p2.stderr)
        empty = self.tmp / "empty.md"
        empty.write_text("   \n", encoding="utf-8")
        p3 = run_py(LINT, [empty])
        self.assertEqual(p3.returncode, 2)
        self.assertIn("简历内容为空", p3.stderr)
        corrupt = self.tmp / "bad.docx"
        corrupt.write_bytes(b"not zip")
        p4 = run_py(LINT, [corrupt])
        self.assertEqual(p4.returncode, 2)
        self.assertIn("无法读取 DOCX", p4.stderr)


# ── 7. 简历 Markdown → DOCX ───────────────────────────────────────────────────

class ResumeToDocxTest(BaseTest):
    def test_good_markdown_to_docx_readback_and_lint(self):
        src = self.tmp / "resume.md"
        src.write_text(GOOD_RESUME_MD, encoding="utf-8")
        out = self.tmp / "林晓_后端开发工程师_简历.docx"
        proc = run_py(RESUME_DOCX, [src, "-o", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("已生成", proc.stdout)
        self.assertIn("单栏、无表格/图片/页眉页脚", proc.stdout)
        self.assertIn("未做 Word/LibreOffice 渲染", proc.stdout)
        doc = Document(str(out))
        sec = doc.sections[0]
        self.assertAlmostEqual(sec.page_width.mm, 210.0, delta=0.3)
        self.assertAlmostEqual(sec.page_height.mm, 297.0, delta=0.3)
        for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
            self.assertAlmostEqual(getattr(sec, attr).cm, 1.6, delta=0.02)
        self.assertEqual(len(doc.tables), 0)
        self.assertEqual(len(doc.inline_shapes), 0)
        self.assertEqual(len(doc.sections), 1)
        hf_text = [p.text for s in doc.sections for p in list(s.header.paragraphs) + list(s.footer.paragraphs) if p.text.strip()]
        self.assertEqual(hf_text, [])
        # 姓名：20pt 粗体主题色，微软雅黑
        name_p = doc.paragraphs[0]
        self.assertEqual(name_p.text, "林晓")
        name_run = name_p.runs[0]
        self.assertEqual(name_run.font.size.pt, 20.0)
        self.assertTrue(name_run.bold)
        self.assertEqual(str(name_run.font.color.rgb), "1F4E79")
        self.assertEqual(east_asia(name_run), "微软雅黑")
        # 联系行：9.5pt
        contact_p = next(p for p in doc.paragraphs if p.text.startswith("电话："))
        self.assertEqual(contact_p.runs[0].font.size.pt, 9.5)
        self.assertIn("13800001234", contact_p.text)
        # 章节标题：5 个，12pt 粗体主题色 + 底部边框 + 与下段同页
        section_titles = ["求职意向", "教育背景", "工作经历", "项目经验", "专业技能"]
        section_ps = []
        for title in section_titles:
            p = next((p for p in doc.paragraphs if p.text == title), None)
            self.assertIsNotNone(p, title)
            section_ps.append(p)
            run = p.runs[0]
            self.assertEqual(run.font.size.pt, 12.0, title)
            self.assertTrue(run.bold, title)
            self.assertEqual(str(run.font.color.rgb), "1F4E79", title)
            self.assertTrue(east_asia(run) == "微软雅黑", title)
            self.assertTrue(p.paragraph_format.keep_with_next)
            border = p_borders(p)
            self.assertEqual(border.get("bottom", {}).get("color"), "1F4E79", title)
        # 条目标题：3 条，粗体 10.5pt；日期右对齐制表位 + 9.5pt 灰色日期
        entries = [p for p in doc.paragraphs if "\t" in p.text and not p.text.startswith("•")]
        self.assertEqual(len(entries), 3)
        for p in entries:
            self.assertIn("\t", p.text)
            self.assertEqual(p.runs[0].font.size.pt, 10.5)
            self.assertTrue(p.runs[0].bold)
            date_run = p.runs[-1]
            self.assertEqual(date_run.font.size.pt, 9.5)
            self.assertEqual(str(date_run.font.color.rgb), "4B5563")
            tabs = list(p.paragraph_format.tab_stops)
            self.assertEqual(len(tabs), 1)
            self.assertEqual(tabs[0].alignment, 2)  # RIGHT
            self.assertAlmostEqual(tabs[0].position.cm, 21.0 - 2 * 1.6, delta=0.03)
        entry_texts = [p.text for p in entries]
        self.assertTrue(any("星河大学" in t and "2018.09 - 2022.06" in t for t in entry_texts))
        self.assertTrue(any("云杉科技有限公司" in t and "2022.07 - 至今" in t for t in entry_texts))
        self.assertTrue(any("智能仓储调度系统" in t and "2022.09 - 2023.06" in t for t in entry_texts))
        # 要点：手动 • + 制表位悬挂缩进；粗体内联保留
        bullets = [p for p in doc.paragraphs if p.text.startswith("•\t")]
        self.assertEqual(len(bullets), 6)
        for p in bullets:
            pf = p.paragraph_format
            self.assertAlmostEqual(pf.left_indent.cm, 0.45, delta=0.02)
            self.assertAlmostEqual(pf.first_line_indent.cm, -0.45, delta=0.02)
            tabs = list(pf.tab_stops)
            self.assertEqual(len(tabs), 1)
            self.assertAlmostEqual(tabs[0].position.cm, 0.45, delta=0.02)
            self.assertEqual(p.runs[0].text, "•\t")
            self.assertTrue(p.runs[0].bold)
            self.assertEqual(str(p.runs[0].font.color.rgb), "1F4E79")
            self.assertEqual(p.runs[1].font.size.pt, 10.5)
        lead_bullet = next(p for p in bullets if "主导订单服务重构" in p.text)
        self.assertTrue(any(r.text == "主导" and r.bold for r in lead_bullet.runs))
        self.assertTrue(any(r.text.startswith("订单服务重构") and not r.bold for r in lead_bullet.runs))
        # 回读生成物：lint 通过（DOCX 单栏、无表格、无页眉页脚）
        lproc, report = lint_json(out, "--strict")
        self.assertEqual(lproc.returncode, 0, report["issues"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["stats"]["sections"], 5)
        self.assertEqual(report["stats"]["date_ranges"], 3)
        self.assertEqual(report["stats"]["achievements"], 3)
        self.assertEqual(report["stats"]["quantified"], 3)
        self.assertEqual(report["stats"]["placeholder_hits"], 0)
        self.assertIn("教育背景", [s["title"] for s in report["sections"]])

    def test_no_color_and_layout_options(self):
        src = self.tmp / "resume.md"
        src.write_text(GOOD_RESUME_MD, encoding="utf-8")
        out = self.tmp / "black.docx"
        proc = run_py(RESUME_DOCX, [src, "-o", out, "--no-color", "--margin-cm", "1.5", "--font", "宋体", "--latin-font", "Calibri", "--line-spacing", "1.05"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("全黑", proc.stdout)
        doc = Document(str(out))
        sec = doc.sections[0]
        self.assertAlmostEqual(sec.left_margin.cm, 1.5, delta=0.02)
        for p in doc.paragraphs:
            for r in p.runs:
                if r.text.strip():
                    self.assertEqual(str(r.font.color.rgb), "000000", f"--no-color 仍有彩色: {r.text[:12]}")
        self.assertEqual(east_asia(doc.paragraphs[0].runs[0]), "宋体")
        entry = next(p for p in doc.paragraphs if "\t" in p.text and not p.text.startswith("•"))
        self.assertAlmostEqual(list(entry.paragraph_format.tab_stops)[0].position.cm, 21.0 - 2 * 1.5, delta=0.03)
        # 自定义 accent 合法 / 非法
        out2 = self.tmp / "accent.docx"
        p2 = run_py(RESUME_DOCX, [src, "-o", out2, "--accent", "#8B1A1A"])
        self.assertEqual(p2.returncode, 0, p2.stderr)
        d2 = Document(str(out2))
        self.assertEqual(str(d2.paragraphs[0].runs[0].font.color.rgb), "8B1A1A")
        p3 = run_py(RESUME_DOCX, [src, "-o", out2, "--accent", "red"])
        self.assertEqual(p3.returncode, 1)
        self.assertIn("6 位十六进制", p3.stderr)

    def test_error_paths(self):
        src = self.tmp / "resume.md"
        src.write_text(GOOD_RESUME_MD, encoding="utf-8")
        out = self.tmp / "out.docx"
        p1 = run_py(RESUME_DOCX, [self.tmp / "missing.md", "-o", out])
        self.assertEqual(p1.returncode, 1)
        self.assertIn("找不到输入文件", p1.stderr)
        # 非 Markdown 输入
        docx_in = self.tmp / "resume.docx"
        Document().save(str(docx_in))
        p2 = run_py(RESUME_DOCX, [docx_in, "-o", out])
        self.assertEqual(p2.returncode, 1)
        self.assertIn("输入需为 Markdown/TXT", p2.stderr)
        # 输出非 .docx
        p3 = run_py(RESUME_DOCX, [src, "-o", self.tmp / "out.pdf"])
        self.assertEqual(p3.returncode, 1)
        self.assertIn(".docx", p3.stderr)
        # 空文件
        empty = self.tmp / "empty.md"
        empty.write_text("", encoding="utf-8")
        p4 = run_py(RESUME_DOCX, [empty, "-o", out])
        self.assertEqual(p4.returncode, 1)
        self.assertIn("输入内容为空", p4.stderr)
        # 没有姓名行（直接以 ## 开头）
        no_name = self.tmp / "no_name.md"
        no_name.write_text("## 教育背景\n\n某大学 | 计算机 | 本科 | 2018.09 - 2022.06\n", encoding="utf-8")
        p5 = run_py(RESUME_DOCX, [no_name, "-o", out])
        self.assertEqual(p5.returncode, 1)
        self.assertIn("未识别到姓名/标题行", p5.stderr)
        # 输出与输入相同（.md → 要求 .docx 已拦截；同路径 .docx 不适用）
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

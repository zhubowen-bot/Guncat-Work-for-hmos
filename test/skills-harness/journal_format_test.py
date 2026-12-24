#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offline regression tests for the journal-format skill (Guncat Skills v2).

Run from the workspace root:
    python3 -m unittest discover -s test/skills-harness -p "journal_format_test.py"

Covered end to end with synthetic DOCX files (python-docx + raw OOXML + Pillow):
- real native template -> OpenXML edit -> output -> structural QA
- preservation of body text, OMML equations, inline images, OLE embedding,
  hyperlinks/relationships, tables, headers/footers and package integrity
- role routing, template style extraction, direct-format cleanup, three-line
  table borders, equation tab stops, superscripts, reference numbering,
  Chinese classification metadata tab layout
- explicit opt-in postprocess (body citations italic, round reference prefixes,
  caption prefix + first-sentence bold) and its preservation report
- rules-only route (blank carrier + fallback), flat rule priority over fallback
- template + user rules override
- PDF author-guide text rules via pypdf -> rules JSON -> formatted DOCX
- negative guards (.doc legacy, non-zip target, overwrite protection, PDF as
  template) and helper script CLI contracts
"""

from __future__ import annotations

import atexit
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills" / "journal-format"
SCRIPTS_DIR = SKILL_DIR / "scripts"
REFERENCES_DIR = SKILL_DIR / "references"
FALLBACK_SPEC = SKILL_DIR / "assets" / "fallback_ooxml_spec.json"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR = "{http://schemas.openxmlformats.org/package/2006/relationships}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

TITLE = "面向学术论文的自动化排版方法研究"
AUTHOR = "张三1，李四2"
AFFIL = "（某某大学计算机学院，北京 100000）"
ABSTRACT = "摘要：针对学术论文排版效率低、格式不一致的问题，本文提出一种基于角色映射的自动化排版方法，并在多种期刊模板上进行了验证。"
KEYWORDS = "关键词：学术论文；自动化排版；OpenXML；角色映射"
META = "中图分类号：TP391.1    文献标志码：A"
CITATION = "已有研究表明，自动化排版可以显著提升效率[1]，同时降低格式错误率[2]。"
OLE_TEXT = " OLE 公式对象示例"

# ---------------------------------------------------------------------------
# process helpers
# ---------------------------------------------------------------------------


def run_script(name, args, cwd, timeout=180):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS_DIR / name)] + [str(a) for a in args]
    return subprocess.run(
        cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def zip_parts(path):
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad is not None:
            raise AssertionError("corrupt zip part: %s" % (bad,))
        return {name: z.read(name) for name in z.namelist()}


def combined_output(res):
    return (res.stdout or "") + "\n" + (res.stderr or "")


# ---------------------------------------------------------------------------
# synthetic template + messy target builders
# ---------------------------------------------------------------------------


def _set_font(style, east="宋体", ascii_="Times New Roman", size=10.5, bold=False, color=None):
    from docx.shared import Pt, RGBColor
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    f = style.font
    f.name = ascii_
    f.size = Pt(size)
    f.bold = bold
    if color is not None:
        f.color.rgb = RGBColor(*color)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), ascii_)
    rfonts.set(qn("w:hAnsi"), ascii_)
    rfonts.set(qn("w:eastAsia"), east)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rfonts.get(qn(attr)) is not None:
            del rfonts.attrib[qn(attr)]


def _add_style(doc, name, east="宋体", ascii_="Times New Roman", size=10.5, bold=False,
               align=None, line=1.5, before=0, after=0, first_line=None, left=None,
               hanging=None, color=None):
    from docx.enum.style import WD_STYLE_TYPE
    from docx.shared import Pt

    try:
        st = doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    _set_font(st, east, ascii_, size, bold, color=color)
    pf = st.paragraph_format
    if align is not None:
        pf.alignment = align
    if line is not None:
        pf.line_spacing = line
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if first_line is not None:
        pf.first_line_indent = Pt(first_line)
    if left is not None:
        pf.left_indent = Pt(left)
    if hanging is not None:
        pf.first_line_indent = Pt(-hanging)
    return st


def build_template(path):
    """A realistic Chinese journal template with styles, page setup, header/footer, sample content."""
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.6)
    sec.bottom_margin = Cm(2.4)
    sec.left_margin = Cm(2.5)
    sec.right_margin = Cm(2.3)
    sec.header_distance = Cm(1.5)
    sec.footer_distance = Cm(1.6)
    sec.header.paragraphs[0].text = "测试学报  第 1 卷  第 1 期"
    sec.header.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_p = sec.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_p.add_run("第 ")
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    inner = OxmlElement("w:r")
    inner_t = OxmlElement("w:t")
    inner_t.text = "1"
    inner.append(inner_t)
    fld.append(inner)
    footer_p._p.append(fld)
    footer_p.add_run(" 页")

    _add_style(doc, "Normal", east="宋体", size=10.5, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.5, first_line=21, before=0, after=0)
    _add_style(doc, "Title", east="黑体", size=18, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=0, after=12, first_line=0)
    _add_style(doc, "Author", east="宋体", size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=0, after=3, first_line=0)
    _add_style(doc, "Affiliation", east="宋体", size=9, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=0, after=9, first_line=0)
    _add_style(doc, "Abstract", east="楷体", size=9, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.25, before=6, after=3, first_line=18)
    _add_style(doc, "Keywords", east="楷体", size=9, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.25, before=0, after=9, first_line=0)
    _add_style(doc, "Heading 1", east="黑体", size=12, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.5, before=12, after=6, first_line=0)
    _add_style(doc, "Heading 2", east="黑体", size=10.5, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.5, before=6, after=3, first_line=0)
    _add_style(doc, "FigureCaption", east="宋体", size=9, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=3, after=6, first_line=0)
    _add_style(doc, "TableCaption", east="宋体", size=9, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=6, after=3, first_line=0)
    _add_style(doc, "ReferencesHeading", east="黑体", size=12, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.5, before=12, after=6, first_line=0)
    _add_style(doc, "ReferenceItem", east="宋体", size=9, align=WD_ALIGN_PARAGRAPH.JUSTIFY, line=1.25, before=0, after=2, left=21, hanging=21)

    doc.add_paragraph("面向复杂版式的学术论文自动排版方法", style="Title")
    ap = doc.add_paragraph(style="Author")
    ap.add_run("张三")
    sup = ap.add_run("1")
    sup.font.superscript = True
    ap.add_run("，李四")
    sup = ap.add_run("2")
    sup.font.superscript = True
    doc.add_paragraph("（某某大学计算机学院，北京 100000）", style="Affiliation")
    doc.add_paragraph("摘要：本文提出一种面向学术论文的自动排版方法，通过角色映射将正文内容绑定到期刊样式，并在多类文档上验证了方法的有效性。", style="Abstract")
    doc.add_paragraph("关键词：学术论文；排版；模板；角色样式", style="Keywords")
    doc.add_paragraph("1 引言", style="Heading 1")
    body = "学术论文的排版需要遵循期刊的格式要求。本文方法通过分析段落角色来建立样式与内容之间的对应关系，从而提升排版效率。" * 12
    doc.add_paragraph(body, style="Normal")
    doc.add_paragraph("1.1 研究背景", style="Heading 2")
    doc.add_paragraph("随着文档处理技术的发展，自动化排版成为可能。" * 12, style="Normal")
    doc.add_paragraph("图1 学术论文自动化排版流程示意图", style="FigureCaption")
    doc.add_paragraph("表1 不同排版参数的比较", style="TableCaption")
    doc.add_paragraph("参考文献", style="ReferencesHeading")
    doc.add_paragraph("[1] 张三. 学术论文排版方法研究[J]. 测试学报, 2020, 12(3): 1-10.", style="ReferenceItem")
    doc.add_paragraph("[2] 李四. 文档自动化处理技术[M]. 北京: 测试出版社, 2021: 25-40.", style="ReferenceItem")
    doc.save(str(path))


def build_target(path, img_path):
    """A messy Chinese paper with clashing direct formatting, image, table, OMML, OLE, hyperlink, metadata."""
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn, nsdecls
    from docx.oxml import OxmlElement, parse_xml

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.59)
    sec.page_height = Cm(27.94)  # US Letter, deliberately different from the A4 template
    sec.top_margin = Cm(1.8)
    sec.bottom_margin = Cm(1.8)
    sec.left_margin = Cm(1.5)
    sec.right_margin = Cm(1.5)
    sec.header.paragraphs[0].text = "旧页眉：待排版稿件"
    sec.footer.paragraphs[0].text = "旧页脚"

    _add_style(doc, "Normal", east="微软雅黑", ascii_="Arial", size=12, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.0, before=0, after=8)
    _add_style(doc, "Heading 1", east="微软雅黑", ascii_="Arial", size=16, bold=False, align=WD_ALIGN_PARAGRAPH.CENTER, color=(0x1F, 0x4E, 0x79))

    p = doc.add_paragraph()
    r = p.add_run(TITLE)
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    r.font.name = "Arial"
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT

    p = doc.add_paragraph()
    r = p.add_run("张三")
    r.font.size = Pt(12)
    r.font.name = "Arial"
    sup = p.add_run("1")
    sup.font.superscript = True
    sup.font.size = Pt(12)
    r = p.add_run("，李四")
    r.font.size = Pt(12)
    r.font.name = "Arial"
    sup = p.add_run("2")
    sup.font.superscript = True
    sup.font.size = Pt(12)

    p = doc.add_paragraph()
    r = p.add_run(AFFIL)
    r.font.size = Pt(12)
    p = doc.add_paragraph()
    r = p.add_run(ABSTRACT)
    r.font.size = Pt(12)
    p = doc.add_paragraph()
    r = p.add_run(KEYWORDS)
    r.font.size = Pt(12)
    doc.add_paragraph(META)

    doc.add_paragraph("1 引言", style="Heading 1")
    b1 = doc.add_paragraph()
    r = b1.add_run("学术论文的排版通常需要遵循期刊模板的严格要求。传统的人工排版方式效率较低，且容易出现格式不一致的问题。")
    r.bold = True
    r.font.size = Pt(12)
    r.font.name = "Arial"
    r.font.color.rgb = RGBColor(0x00, 0x00, 0xFF)
    b1.paragraph_format.first_line_indent = Pt(0)
    b1.alignment = WD_ALIGN_PARAGRAPH.LEFT
    b1.add_run("本文提出一种基于角色映射的自动化排版方法，通过直接编辑 OpenXML 包来保留文档中的公式、图片、表格与关系。")
    doc.add_paragraph("1.1 研究背景", style="Heading 1")
    doc.add_paragraph("近年来，越来越多的学者开始关注文档自动化处理技术。通过对段落角色的识别，可以将目标文档的内容绑定到模板定义的样式上，从而实现批量、可重复的排版。")
    doc.add_paragraph("2 方法")
    doc.add_paragraph("本文的方法包括角色识别、样式生成、页面设置与结构校验四个步骤。每个步骤都直接作用于目标 DOCX 的 OpenXML 部件。")
    doc.add_paragraph(CITATION)

    doc.add_picture(str(img_path), width=Cm(4))
    doc.add_paragraph("图1 系统总体框架示意图")
    doc.add_paragraph("表1 不同方法的排版效果对比")
    tbl = doc.add_table(rows=3, cols=3)
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    data = [("方法", "准确率", "耗时"), ("人工排版", "95%", "30 min"), ("本文方法", "98%", "2 min")]
    for i, row in enumerate(data):
        for j, val in enumerate(row):
            tbl.cell(i, j).text = val
    tbl.autofit = False
    for col in tbl.columns:
        col.width = Cm(5.0)
    for row in tbl.rows:
        for cell in row.cells:
            cell.width = Cm(5.0)
    grid_sum = sum(int(gc.get(qn("w:w"))) for gc in tbl._tbl.tblGrid.gridCol_lst)
    tblPr = tbl._tbl.tblPr
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(grid_sum))

    # display equation is inserted as raw OMML after the lead-in paragraph
    p = doc.add_paragraph("公式（1）给出了质能关系的示例：")
    eq_xml = (
        "<w:p %s>"
        "<w:pPr><w:jc w:val=\"center\"/></w:pPr>"
        "<m:oMathPara><m:oMath>"
        "<m:r><m:t>E</m:t></m:r><m:r><m:t>=</m:t></m:r><m:r><m:t>m</m:t></m:r>"
        "<m:sSup><m:e><m:r><m:t>c</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>"
        "</m:oMath></m:oMathPara>"
        "<w:r><w:t xml:space=\"preserve\">    </w:t></w:r><w:r><w:tab/><w:t>(1)</w:t></w:r>"
        "</w:p>"
    ) % nsdecls("w", "m")
    p._p.addnext(parse_xml(eq_xml))

    # body after equation, includes an external hyperlink relationship
    p = doc.add_paragraph()
    p.add_run("更多实现细节可以参考")
    rid = doc.part.relate_to(
        "https://example.org/journal-format",
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("r:id"), rid)
    rr = OxmlElement("w:r")
    tt = OxmlElement("w:t")
    tt.text = "在线示例"
    rr.append(tt)
    hl.append(rr)
    p._p.append(hl)
    p.add_run("。")

    doc.add_paragraph("3 结论")
    doc.add_paragraph("实验结果表明，该方法能够在保留文档对象的前提下完成期刊模板的排版。后续工作将进一步扩展对复杂版式的支持。")

    doc.add_paragraph("参考文献")
    doc.add_paragraph("张三. 学术论文排版方法研究[J]. 测试学报, 2020, 12(3): 1-10.")
    doc.add_paragraph("李四. 文档自动化处理技术[M]. 北京: 测试出版社, 2021: 25-40.")

    tmp = str(path) + ".base.docx"
    doc.save(tmp)

    # add an OLE embedding + relationship + w:object paragraph before the references heading
    with zipfile.ZipFile(tmp) as zin:
        names = zin.namelist()
        blobs = {n: zin.read(n) for n in names}
    doc_xml = blobs["word/document.xml"].decode("utf-8")
    rels_xml = blobs["word/_rels/document.xml.rels"].decode("utf-8")
    m = re.search(r"Id=\"(rId[0-9]+)\"[^>]*Type=\"[^\"]*/image\"", rels_xml)
    if not m:
        m = re.search(r"Type=\"[^\"]*/image\"[^>]*Id=\"(rId[0-9]+)\"", rels_xml)
    img_rid = m.group(1) if m else "rId1"
    ole_rid = "rIdOle9001"
    ole_p = (
        "<w:p %s>"
        "<w:r><w:object w:dxaOrig=\"1440\" w:dyaOrig=\"720\">"
        "<v:shape id=\"_x0000_i1025\" type=\"#_x0000_t75\" style=\"width:72pt;height:36pt\">"
        "<v:imagedata r:id=\"" + img_rid + "\" o:title=\"\"/>"
        "</v:shape>"
        "<o:OLEObject Type=\"Embed\" ProgID=\"Equation.DSMT4\" ShapeID=\"_x0000_i1025\" DrawAspect=\"Content\" ObjectID=\"_1700000001\" r:id=\"" + ole_rid + "\"/>"
        "</w:object></w:r>"
        "<w:r><w:t xml:space=\"preserve\">" + OLE_TEXT + "</w:t></w:r>"
        "</w:p>"
    ) % (nsdecls("w", "r") + " xmlns:v=\"urn:schemas-microsoft-com:vml\" xmlns:o=\"urn:schemas-microsoft-com:office:office\"")
    ref_marker = doc_xml.find("参考文献")
    assert ref_marker > 0
    idx = max(doc_xml.rfind("<w:p>", 0, ref_marker), doc_xml.rfind("<w:p ", 0, ref_marker))
    assert idx > 0
    doc_xml = doc_xml[:idx] + ole_p + doc_xml[idx:]
    blobs["word/document.xml"] = doc_xml.encode("utf-8")
    rels_xml = rels_xml.replace(
        "</Relationships>",
        "<Relationship Id=\"" + ole_rid + "\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject\" Target=\"embeddings/oleObject1.bin\"/></Relationships>",
    )
    blobs["word/_rels/document.xml.rels"] = rels_xml.encode("utf-8")
    ct = blobs["[Content_Types].xml"].decode("utf-8")
    if "Extension=\"bin\"" not in ct:
        ct = ct.replace(
            "<Default Extension=\"xml\"",
            "<Default Extension=\"bin\" ContentType=\"application/vnd.openxmlformats-officedocument.oleObject\"/><Default Extension=\"xml\"",
            1,
        )
    blobs["[Content_Types].xml"] = ct.encode("utf-8")
    blobs["word/embeddings/oleObject1.bin"] = b"FAKE-OLE-PAYLOAD-" + bytes(range(64))
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zout:
        for n in names + ["word/embeddings/oleObject1.bin"]:
            zout.writestr(n, blobs[n])
    os.unlink(tmp)


_SAMPLE_DIR = None


def sample_dir():
    """Build the shared template/target once per test process."""
    global _SAMPLE_DIR
    if _SAMPLE_DIR is None:
        from PIL import Image

        _SAMPLE_DIR = tempfile.mkdtemp(prefix="journal_format_samples_")
        atexit.register(shutil.rmtree, _SAMPLE_DIR, True)
        img_path = os.path.join(_SAMPLE_DIR, "figure.png")
        Image.new("RGB", (160, 90), (30, 90, 180)).save(img_path)
        build_template(os.path.join(_SAMPLE_DIR, "template.docx"))
        build_target(os.path.join(_SAMPLE_DIR, "target.docx"), img_path)
    return _SAMPLE_DIR


# ---------------------------------------------------------------------------
# XML / package inspection helpers
# ---------------------------------------------------------------------------


def doc_root(parts):
    return ET.fromstring(parts["word/document.xml"])


def w_texts(root):
    return [t.text or "" for t in root.iter(W + "t")]


def m_texts(root):
    return [t.text or "" for t in root.iter(M + "t")]


def rels_map(parts, name="word/_rels/document.xml.rels"):
    root = ET.fromstring(parts[name])
    out = {}
    for rel in root:
        out[rel.get("Id")] = (rel.get("Type"), rel.get("Target"), rel.get("TargetMode"))
    return out


def style_elem(parts, style_id):
    root = ET.fromstring(parts["word/styles.xml"])
    for style in root.iter(W + "style"):
        if style.get(W + "styleId") == style_id:
            return style
    return None


def _attr_dict(elem, local_filter=None):
    if elem is None:
        return {}
    out = {}
    for k, v in elem.attrib.items():
        key = k.split("}")[-1]
        if local_filter is None or key in local_filter:
            out[key] = v
    return out


def style_props(parts, style_id):
    style = style_elem(parts, style_id)
    if style is None:
        return None
    ppr = style.find(W + "pPr")
    rpr = style.find(W + "rPr")
    b = rpr.find(W + "b") if rpr is not None else None
    bold = None
    if b is not None:
        val = b.get(W + "val")
        bold = True if val is None else val not in ("0", "false", "False", "off")
    i_el = rpr.find(W + "i") if rpr is not None else None
    italic = None
    if i_el is not None:
        val = i_el.get(W + "val")
        italic = True if val is None else val not in ("0", "false", "False", "off")
    return {
        "fonts": _attr_dict(rpr.find(W + "rFonts") if rpr is not None else None, {"ascii", "hAnsi", "eastAsia", "cs"}),
        "size": (rpr.find(W + "sz").get(W + "val") if rpr is not None and rpr.find(W + "sz") is not None else None),
        "bold": bold,
        "italic": italic,
        "spacing": _attr_dict(ppr.find(W + "spacing") if ppr is not None else None),
        "ind": _attr_dict(ppr.find(W + "ind") if ppr is not None else None),
        "jc": (ppr.find(W + "jc").get(W + "val") if ppr is not None and ppr.find(W + "jc") is not None else None),
        "keep_next": ppr is not None and ppr.find(W + "keepNext") is not None,
    }


def para_by_prefix(doc, prefix):
    matches = [p for p in doc.paragraphs if p.text.startswith(prefix)]
    if not matches:
        raise AssertionError("paragraph not found for prefix: %r" % (prefix,))
    return matches[0]


def cell_borders(tc):
    tcpr = tc.find(W + "tcPr")
    borders = tcpr.find(W + "tcBorders") if tcpr is not None else None
    if borders is None:
        return {}
    return {child.tag.split("}")[-1]: (child.get(W + "val"), child.get(W + "sz")) for child in borders}


def section_infos(root):
    infos = []
    for sect in root.iter(W + "sectPr"):
        cols = sect.find(W + "cols")
        pg = sect.find(W + "pgSz")
        mar = sect.find(W + "pgMar")
        infos.append({
            "cols": _attr_dict(cols),
            "pgSz": _attr_dict(pg),
            "pgMar": _attr_dict(mar),
        })
    return infos


# ---------------------------------------------------------------------------
# skill contract / static checks
# ---------------------------------------------------------------------------


class SkillContractTests(unittest.TestCase):
    def setUp(self):
        self.skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")

    def test_frontmatter_and_resources(self):
        import yaml

        m = re.match(r"^---\s*\n(.*?)\n---\s*\n", self.skill_text, re.S)
        self.assertIsNotNone(m, "SKILL.md must start with YAML frontmatter")
        meta = yaml.safe_load(m.group(1))
        self.assertEqual(meta["name"], "journal-format")
        desc = re.sub(r"\s+", " ", meta["description"]).strip()
        self.assertTrue(80 <= len(desc) <= 220, "description length=%d" % len(desc))
        guncat = meta["metadata"]["guncat"]
        self.assertEqual(guncat["category"], "academic")
        self.assertIs(guncat["interactive"], False)
        resources = guncat["resources"]
        self.assertIsInstance(resources, dict)
        self.assertGreaterEqual(len(resources), 8)
        self.assertNotIn("SKILL.md", resources)
        for rel, desc_text in resources.items():
            self.assertTrue((SKILL_DIR / rel).is_file(), "missing resource: %s" % rel)
            self.assertTrue(str(desc_text).strip(), "empty resource description: %s" % rel)
        actual = sorted(
            str(p.relative_to(SKILL_DIR)).replace("\\", "/")
            for p in SKILL_DIR.rglob("*") if p.is_file() and p.name != "SKILL.md"
        )
        self.assertEqual(sorted(resources.keys()), actual)
        for bad in ("__pycache__", ".pyc", "agents/openai.yaml", ".DS_Store", "_meta.json"):
            self.assertFalse(any(bad in a for a in actual), "junk in skill dir: %s" % bad)

    def test_skill_and_reference_lengths(self):
        self.assertTrue(10000 <= len(self.skill_text) <= 16000, "SKILL.md chars=%d" % len(self.skill_text))
        refs = sorted(REFERENCES_DIR.glob("*.md"))
        self.assertTrue(4 <= len(refs) <= 6, "expected 4-6 references, got %d" % len(refs))
        for ref in refs:
            n = len(ref.read_text(encoding="utf-8"))
            self.assertLessEqual(n, 20000, "%s is %d chars" % (ref.name, n))
            self.assertGreater(n, 1500, "%s is too thin (%d chars)" % (ref.name, n))

    def test_no_forbidden_platform_or_tool_residue(self):
        texts = [self.skill_text] + [p.read_text(encoding="utf-8") for p in REFERENCES_DIR.glob("*.md")]
        joined = "\n".join(texts)
        for token in ("lark-cli", "dws ", "transform_file", "run_js", "search_web", "agents/openai.yaml"):
            self.assertNotIn(token, joined)
        for script in SCRIPTS_DIR.glob("*.py"):
            src = script.read_text(encoding="utf-8").lower()
            for banned in ("import win32com", "win32com", "comtypes", "import lark", "lark_cli", "import requests", "soffice", "render_docx", "render_and_diff"):
                self.assertNotIn(banned, src, "%s contains banned token %r" % (script.name, banned))
        fmt_src = (SCRIPTS_DIR / "format_docx.py").read_text(encoding="utf-8")
        self.assertNotIn("import subprocess", fmt_src)
        self.assertNotIn("run_render", fmt_src)
        self.assertNotIn("--render-qa-dir", fmt_src)
        self.assertNotIn("--allow-legacy-word-conversion", fmt_src)

    def test_fallback_spec_variants(self):
        data = json.loads(FALLBACK_SPEC.read_text(encoding="utf-8"))
        self.assertEqual(set(data["variants"].keys()), {"zh_single", "zh_double", "en_single", "en_double"})
        for key, variant in data["variants"].items():
            roles = variant.get("roles") or {}
            for role in ("title", "heading1", "body", "abstract", "keywords", "reference_item", "figure_caption", "table_caption"):
                self.assertIn(role, roles, "%s missing role %s" % (key, role))
                self.assertTrue(roles[role].get("pPr_xml") and roles[role].get("rPr_xml"))
            self.assertIn("three_line", variant.get("tables") or {})
            self.assertIn("sections", variant)
            self.assertIn("normal", variant)
            self.assertIn("docDefaults", variant)

    def test_scripts_help_and_compile(self):
        expected = {
            "format_docx.py": ["--template", "--target", "--output", "--rules-json", "--role-map-out", "--qa-report-out", "--explicit-postprocess-json"],
            "qa_audit.py": ["--out-json"],
            "explicit_postprocess.py": ["--ops-json", "--report-out"],
            "extract_pdf_format.py": ["--out-json", "--rules-json", "--body-cols"],
        }
        with tempfile.TemporaryDirectory(prefix="jf_help_") as tmp:
            for name, flags in expected.items():
                path = SCRIPTS_DIR / name
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
                res = run_script(name, ["--help"], cwd=tmp, timeout=60)
                self.assertEqual(res.returncode, 0, "%s --help failed: %s" % (name, combined_output(res)[:800]))
                self.assertIn("usage:", res.stdout.lower())
                for flag in flags:
                    self.assertIn(flag, res.stdout, "%s --help missing %s" % (name, flag))


# ---------------------------------------------------------------------------
# pure engine helpers
# ---------------------------------------------------------------------------


class EngineUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("jf_format_docx_unit", str(SCRIPTS_DIR / "format_docx.py"))
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def _classify(self, text, index=0, in_refs=False):
        return self.mod.classify_paragraph(text, index, in_refs, {"mode": None, "step": 0}, {})

    def test_chinese_role_classification(self):
        cases = [
            (TITLE, 0, "title"),
            ("张三，李四", 1, "author"),
            (AFFIL, 2, "affiliation"),
            (ABSTRACT, 3, "abstract"),
            (KEYWORDS, 4, "keywords"),
            ("1 引言", 5, "heading1"),
            ("1.1 研究背景", 7, "heading2"),
            ("1.1.1 小节标题", 8, "heading3"),
            ("图1 系统总体框架示意图", 12, "figure_caption"),
            ("表1 不同方法的排版效果对比", 13, "table_caption"),
            ("参考文献", 19, "references_heading"),
            ("中图分类号：TP391.1    文献标志码：A", 5, "metadata"),
        ]
        for text, idx, expected in cases:
            self.assertEqual(self._classify(text, idx), expected, text)
        self.assertEqual(self._classify("张三. 学术论文排版方法研究[J]. 测试学报, 2020.", 21, True), "reference_item")
        self.assertEqual(self._classify("近年来，越来越多的学者开始关注文档自动化处理技术，并开展了大量研究。", 8), "body")

    def test_english_captions_are_not_authors(self):
        self.assertEqual(self._classify("Figure 1: A red figure.", 6), "figure_caption")
        self.assertEqual(self._classify("Fig. 2. Another figure.", 7), "figure_caption")
        self.assertEqual(self._classify("Table 1: A table.", 6), "table_caption")
        self.assertFalse(self.mod.looks_like_english_author_line("Figure 1: A red figure."))
        self.assertFalse(self.mod.looks_like_english_author_line("Table 2: Results."))
        self.assertTrue(self.mod.looks_like_english_author_line("Alice Zhang, Bob Li"))

    def test_line_spacing_normalization(self):
        norm = self.mod.normalize_spacing_rule
        self.assertEqual(norm({"line": "1.5"}), {"line": "360", "lineRule": "auto"})
        self.assertEqual(norm({"line": "single"}), {"line": "240", "lineRule": "auto"})
        self.assertEqual(norm({"line": "double"}), {"line": "480", "lineRule": "auto"})
        self.assertEqual(norm({"line": "20pt"}), {"line": "400", "lineRule": "auto"})
        self.assertEqual(norm({"line": "360", "lineRule": "auto"}), {"line": "360", "lineRule": "auto"})
        self.assertEqual(norm({"line": "18磅", "lineRule": "exact"}), {"line": "360", "lineRule": "exact"})
        rule = self.mod.normalize_user_rule({"line_spacing": "1.5", "font_size": "24", "alignment": "both"})
        self.assertEqual(rule["spacing"]["line"], "360")
        self.assertEqual(rule["size"], "24")
        self.assertEqual(rule["align"], "both")

    def test_reference_number_formats(self):
        f = self.mod.format_reference_number
        self.assertEqual(f(1, "bracket"), "[1] ")
        self.assertEqual(f(2, "paren"), "2) ")
        self.assertEqual(f(3, "dot"), "3. ")
        self.assertEqual(f(4, "fullwidth_bracket"), "［4］ ")
        self.assertEqual(f(5, "ideographic_comma"), "5、")

    def test_hanging_indent_guard(self):
        ind = ET.Element(W + "ind")
        ind.set(W + "hanging", "420")
        changed = self.mod.ensure_hanging_indent_has_left(ind)
        self.assertEqual(ind.get(W + "left"), "420")
        self.assertTrue(changed)

    def test_blank_carrier_is_valid_docx(self):
        with tempfile.TemporaryDirectory(prefix="jf_carrier_unit_") as tmp:
            carrier = os.path.join(tmp, "blank.docx")
            self.mod.create_blank_carrier_docx(carrier)
            parts = zip_parts(carrier)
            self.assertIn("word/document.xml", parts)
            self.assertIn("word/styles.xml", parts)
            self.assertIn("_rels/.rels", parts)
            audit = self.mod.audit_docx_package(carrier)
            self.assertNotIn("error", audit)
            self.assertEqual(audit["summary"]["section_count"], 1)
            self.assertEqual(audit["summary"]["paragraph_count"], 0)


# ---------------------------------------------------------------------------
# template route end-to-end
# ---------------------------------------------------------------------------


class TemplateRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="jf_template_route_")
        cls.work = Path(cls.tmp.name)
        cls.sample = Path(sample_dir())
        cls.template = cls.sample / "template.docx"
        cls.target = cls.sample / "target.docx"
        cls.target_sha = sha256_file(cls.target)
        cls.out = cls.work / "formatted.docx"
        cls.res = run_script("format_docx.py", [
            "-t", str(cls.template), "-i", str(cls.target), "-o", str(cls.out),
            "--role-map-out", str(cls.work / "role_map.json"),
            "--style-spec-out", str(cls.work / "style_spec.json"),
            "--qa-report-out", str(cls.work / "qa_report.json"),
            "--format-report-out", str(cls.work / "format_report.json"),
            "--superscript-map-out", str(cls.work / "superscript_map.json"),
            "--table-format-map-out", str(cls.work / "table_format_map.json"),
            "--equation-layout-map-out", str(cls.work / "equation_layout_map.json"),
            "--reference-numbering-map-out", str(cls.work / "reference_map.json"),
        ], cwd=cls.work)

        cls.ops_path = cls.work / "postprocess_ops.json"
        cls.ops_path.write_text(json.dumps({
            "enabled": True,
            "operations": [
                {"type": "normalize_body_citations", "to": "parentheses", "italic": True},
                {"type": "normalize_reference_prefixes", "style": "round", "renumber": False, "add_missing": False},
                {"type": "normalize_figure_captions", "prefix": "Fig.", "separator": ":", "first_sentence_bold": True},
                {"type": "normalize_table_captions", "prefix": "Table", "separator": ":", "first_sentence_bold": True},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        cls.out_pp = cls.work / "formatted_postprocessed.docx"
        cls.res_pp = run_script("format_docx.py", [
            "-t", str(cls.template), "-i", str(cls.target), "-o", str(cls.out_pp),
            "--explicit-postprocess-json", str(cls.ops_path),
            "--explicit-postprocess-report-out", str(cls.work / "postprocess_report.json"),
            "--qa-report-out", str(cls.work / "qa_report_pp.json"),
        ], cwd=cls.work)
        if cls.res.returncode == 0:
            cls.parts = zip_parts(cls.out)
            cls.target_parts = zip_parts(cls.target)
            cls.root = doc_root(cls.parts)
            cls.doc = Document(str(cls.out))
            cls.qa = json.loads((cls.work / "qa_report.json").read_text(encoding="utf-8"))
            cls.fmt = json.loads((cls.work / "format_report.json").read_text(encoding="utf-8"))
            cls.role_map = json.loads((cls.work / "role_map.json").read_text(encoding="utf-8"))
            cls.style_spec = json.loads((cls.work / "style_spec.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_01_exit_and_outputs(self):
        self.assertEqual(self.res.returncode, 0, combined_output(self.res)[-2000:])
        self.assertNotIn("Traceback", combined_output(self.res))
        self.assertTrue(self.out.is_file())
        self.assertTrue(zipfile.is_zipfile(self.out))
        self.assertEqual(sha256_file(self.target), self.target_sha, "target original must stay untouched")
        for name in ("role_map.json", "style_spec.json", "qa_report.json", "format_report.json", "superscript_map.json"):
            self.assertTrue((self.work / name).is_file(), name)
        self.assertIn("Final structural QA summary", self.res.stdout)
        self.assertIn("Visual render QA skipped", self.res.stdout)

    def test_02_role_map_and_bound_styles(self):
        paragraphs = self.role_map["paragraphs"]
        by_expected = {
            TITLE: "title",
            AUTHOR: "author",
            AFFIL: "affiliation",
            ABSTRACT: "abstract",
            KEYWORDS: "keywords",
            META: "metadata",
            "1 引言": "heading1",
            "2 方法": "heading1",
            "3 结论": "heading1",
            "1.1 研究背景": "heading2",
            "图1 系统总体框架示意图": "figure_caption",
            "表1 不同方法的排版效果对比": "table_caption",
            "参考文献": "references_heading",
            "张三. 学术论文排版方法研究[J]. 测试学报, 2020, 12(3): 1-10.": "reference_item",
            "李四. 文档自动化处理技术[M]. 北京: 测试出版社, 2021: 25-40.": "reference_item",
        }
        seen = {}
        for item in paragraphs:
            text = item["text"].strip()
            if text in by_expected:
                seen[text] = item["role"]
            if "oMath" in text or text == "(1)":
                self.assertEqual(item["role"], "equation", item)
            if "已有研究表明" in text or "OLE" in text or text.startswith("公式（1）") or text.startswith("更多实现细节"):
                self.assertEqual(item["role"], "body", item)
        for text, expected in by_expected.items():
            self.assertEqual(seen.get(text), expected, "role mismatch for %r" % text)
        self.assertNotIn("author", [it["role"] for it in paragraphs if "系统总体框架" in it["text"]])

        # actual document pStyle follows role_map exactly for every visible paragraph
        visible = [p for p in self.doc.paragraphs if p.text.strip() or "oMath" in p._p.xml]
        self.assertEqual(len(visible), len(paragraphs), "visible paragraph count mismatch")
        for p, item in zip(visible, paragraphs):
            self.assertEqual(p.style.style_id, item["style_id"], (p.text[:30], item))
        self.assertEqual(para_by_prefix(self.doc, "图1").style.style_id, "10figurecaption")
        self.assertEqual(para_by_prefix(self.doc, "表1").style.style_id, "11tablecaption")
        self.assertEqual(para_by_prefix(self.doc, "参考文献").style.style_id, "12referencesheading")
        self.assertEqual(para_by_prefix(self.doc, "1 引言").style.style_id, "6heading1")
        self.assertEqual(para_by_prefix(self.doc, "1.1 研究背景").style.style_id, "7heading2")

    def test_03_preservation_of_content_objects_and_relationships(self):
        t = self.target_parts
        o = self.parts
        # zip + media + embeddings byte-identical
        self.assertIsNone(zipfile.ZipFile(self.out).testzip())
        self.assertIn("word/embeddings/oleObject1.bin", o)
        self.assertIn("word/media/image1.png", o)
        self.assertEqual(sha256_bytes(o["word/media/image1.png"]), sha256_bytes(t["word/media/image1.png"]))
        self.assertEqual(sha256_bytes(o["word/embeddings/oleObject1.bin"]), sha256_bytes(t["word/embeddings/oleObject1.bin"]))

        # body text: every original w:t node still present (count-wise); only [n] prefixes are new
        t_root = doc_root(t)
        from collections import Counter
        target_texts = w_texts(t_root)
        out_texts = w_texts(self.root)
        # the Chinese classification metadata line is deliberately re-laid out as
        # "中图分类号：... <tab> 文献标志码：..." runs; all other target nodes stay verbatim
        meta_combined = [t for t in target_texts if "中图分类号" in t and "文献标志码" in t]
        before = Counter(t for t in target_texts if t not in meta_combined)
        after = Counter(out_texts)
        missing = before - after
        self.assertEqual(dict(missing), {}, "text nodes lost: %r" % dict(missing))
        extra = after - before
        allowed_extra = {"[1] ", "[2] ", "中图分类号：TP391.1", "文献标志码：A"}
        self.assertTrue(set(extra.keys()) <= allowed_extra, "unexpected extra text nodes: %r" % dict(extra))
        joined = "".join(out_texts)
        self.assertIn("中图分类号：TP391.1", joined)
        self.assertIn("文献标志码：A", joined)
        self.assertIn("已有研究表明，自动化排版可以显著提升效率[1]，同时降低格式错误率[2]。", joined)
        self.assertIn(OLE_TEXT, joined)

        # OMML equation preserved verbatim
        self.assertEqual(m_texts(self.root), ["E", "=", "m", "c", "2"])
        self.assertEqual(m_texts(t_root), m_texts(self.root))
        self.assertEqual(sum(1 for _ in self.root.iter(M + "oMathPara")), 1)
        self.assertEqual(o["word/document.xml"].count(b"OLEObject"), 1)
        self.assertIn(OLE_TEXT.encode("utf-8"), o["word/document.xml"])
        self.assertEqual(len(list(self.root.iter(W + "drawing"))), 1)
        self.assertEqual(len(list(self.root.iter(W + "tbl"))), 1)

        # relationships: every target relationship id/type/target survives; external hyperlink kept
        tr = rels_map(t)
        orl = rels_map(o)
        for rid, (rtype, target, mode) in tr.items():
            self.assertIn(rid, orl, "relationship dropped: %s" % rid)
            self.assertEqual(orl[rid][1], target, "relationship target changed: %s" % rid)
            self.assertEqual(orl[rid][2], mode, "relationship TargetMode changed: %s" % rid)
            self.assertIn(rtype, orl[rid][0])
        self.assertTrue(any(v[1] == "https://example.org/journal-format" and v[2] == "External" for v in orl.values()))
        self.assertTrue(any(v[0].endswith("/oleObject") for v in orl.values()))
        self.assertTrue(any(v[0].endswith("/image") for v in orl.values()))

        # QA summary vs target baseline
        summary = self.qa["final_audit"]["summary"]
        before_summary = self.qa["target_before_audit"]["summary"]
        for key in ("table_count", "media_count", "embedding_count", "drawing_count"):
            self.assertEqual(summary[key], before_summary[key], key)
        self.assertEqual(summary["table_count"], 1)
        self.assertEqual(summary["media_count"], 1)
        self.assertEqual(summary["embedding_count"], 1)
        self.assertEqual(summary["drawing_count"], 1)
        self.assertEqual(summary["field_count"], 1)
        self.assertEqual(summary["section_count"], 1)
        self.assertEqual(summary["table_issue_count"], 0)
        self.assertEqual(self.qa["final_audit"]["tables"]["issues"], [])
        self.assertEqual(self.qa["final_audit"]["images"]["issues"], [])

    def test_04_page_setup_header_footer(self):
        tpl = zip_parts(self.template)
        tpl_root = doc_root(tpl)
        tpl_sec = section_infos(tpl_root)[-1]
        out_secs = section_infos(self.root)
        self.assertEqual(len(out_secs), 1)
        self.assertEqual(out_secs[0]["pgSz"], tpl_sec["pgSz"])
        self.assertEqual(out_secs[0]["pgMar"], tpl_sec["pgMar"])
        # target US Letter was replaced by template A4
        self.assertEqual(out_secs[0]["pgSz"]["w"], "11906")
        self.assertEqual(out_secs[0]["pgSz"]["h"], "16838")
        self.assertEqual(out_secs[0]["pgMar"]["left"], "1417")
        self.assertEqual(out_secs[0]["pgMar"]["right"], "1304")

        sec = self.doc.sections[0]
        self.assertTrue(sec.header.paragraphs[0].text.startswith("测试学报"))
        footer_xml = sec.footer._element.xml
        self.assertIn("PAGE", footer_xml)
        self.assertIn("第", sec.footer.paragraphs[0].text)
        self.assertIn("页", sec.footer.paragraphs[0].text)
        # old target header/footer text is no longer referenced by any output XML part
        all_xml = b"\n".join(v for k, v in self.parts.items() if k.endswith(".xml") or k.endswith(".rels"))
        self.assertNotIn("旧页眉：待排版稿件".encode("utf-8"), all_xml)
        self.assertNotIn("旧页脚".encode("utf-8"), all_xml)
        # template settings/fontTable/theme copied
        for name in ("word/settings.xml", "word/fontTable.xml", "word/theme/theme1.xml"):
            if name in tpl and name in self.parts:
                self.assertEqual(sha256_bytes(self.parts[name]), sha256_bytes(tpl[name]), name)

    def test_05_role_styles_follow_template(self):
        p = style_props(self.parts, "9body")
        self.assertEqual(p["fonts"].get("eastAsia"), "宋体")
        self.assertEqual(p["fonts"].get("ascii"), "Times New Roman")
        self.assertEqual(p["size"], "21")
        self.assertEqual(p["spacing"].get("line"), "360")
        self.assertEqual(p["spacing"].get("lineRule"), "auto")
        self.assertEqual(p["spacing"].get("before"), "0")
        self.assertEqual(p["spacing"].get("after"), "0")
        self.assertEqual(p["ind"].get("firstLine"), "420")
        self.assertEqual(p["jc"], "both")
        self.assertFalse(p["bold"])

        p = style_props(self.parts, "1title")
        self.assertEqual(p["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(p["size"], "36")  # template Title = 18 pt -> 36 half-points
        self.assertTrue(p["bold"])
        self.assertEqual(p["jc"], "center")
        self.assertEqual(p["spacing"].get("line"), "300")
        self.assertEqual(p["spacing"].get("before"), "0")
        self.assertEqual(p["spacing"].get("after"), "240")

        p = style_props(self.parts, "6heading1")
        self.assertEqual(p["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(p["size"], "24")
        self.assertTrue(p["bold"])
        self.assertEqual(p["jc"], "left")
        self.assertEqual(p["spacing"].get("line"), "360")
        self.assertEqual(p["spacing"].get("before"), "240")
        self.assertEqual(p["spacing"].get("after"), "120")
        self.assertTrue(p["keep_next"])
        self.assertEqual(p["ind"].get("firstLine"), "0")

        p = style_props(self.parts, "7heading2")
        self.assertEqual(p["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(p["size"], "21")
        self.assertTrue(p["bold"])
        self.assertEqual(p["jc"], "left")
        self.assertEqual(p["spacing"].get("before"), "120")
        self.assertEqual(p["spacing"].get("after"), "60")

        p = style_props(self.parts, "4abstract")
        self.assertEqual(p["fonts"].get("eastAsia"), "楷体")
        self.assertEqual(p["size"], "18")
        self.assertFalse(p["bold"])
        self.assertEqual(p["jc"], "both")
        self.assertEqual(p["spacing"].get("line"), "300")
        self.assertEqual(p["spacing"].get("before"), "120")
        self.assertEqual(p["spacing"].get("after"), "60")
        self.assertEqual(p["ind"].get("firstLine"), "360")

        p = style_props(self.parts, "5keywords")
        self.assertEqual(p["fonts"].get("eastAsia"), "楷体")
        self.assertEqual(p["size"], "18")
        self.assertFalse(p["bold"])
        self.assertEqual(p["spacing"].get("line"), "300")
        self.assertEqual(p["spacing"].get("after"), "180")

        p = style_props(self.parts, "10figurecaption")
        self.assertEqual(p["fonts"].get("eastAsia"), "宋体")
        self.assertEqual(p["size"], "18")
        self.assertEqual(p["jc"], "center")
        self.assertEqual(p["spacing"].get("before"), "60")
        self.assertEqual(p["spacing"].get("after"), "120")

        p = style_props(self.parts, "11tablecaption")
        self.assertEqual(p["fonts"].get("eastAsia"), "宋体")
        self.assertEqual(p["size"], "18")
        self.assertTrue(p["bold"])
        self.assertEqual(p["jc"], "center")
        self.assertEqual(p["spacing"].get("before"), "120")
        self.assertEqual(p["spacing"].get("after"), "60")

        p = style_props(self.parts, "12referencesheading")
        self.assertEqual(p["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(p["size"], "24")
        self.assertTrue(p["bold"])
        self.assertEqual(p["jc"], "left")
        self.assertEqual(p["spacing"].get("before"), "240")
        self.assertEqual(p["spacing"].get("after"), "120")

        p = style_props(self.parts, "13referenceitem")
        self.assertEqual(p["fonts"].get("eastAsia"), "宋体")
        self.assertEqual(p["size"], "18")
        self.assertEqual(p["jc"], "both")
        self.assertEqual(p["spacing"].get("line"), "300")
        self.assertEqual(p["spacing"].get("after"), "40")
        self.assertEqual(p["ind"].get("left"), "420")
        self.assertEqual(p["ind"].get("hanging"), "420")

        self.assertIsNotNone(style_elem(self.parts, "14equation"))
        self.assertIsNotNone(style_elem(self.parts, "20metadata"))
        # style spec trust: template styles were honoured rather than overwritten by fallback
        for role in ("title", "heading1", "abstract", "keywords", "reference_item"):
            role_spec = self.style_spec["roles"][role]
            self.assertTrue(role_spec.get("source_paragraph_format_trusted"), role)
            self.assertFalse(role_spec.get("granular_fallback_applied"), role)

    def test_06_direct_formatting_cleaned(self):
        intro = para_by_prefix(self.doc, "学术论文的排版通常需要遵循")
        ppr = intro._p.pPr
        children = [c.tag.split("}")[-1] for c in ppr] if ppr is not None else []
        self.assertEqual(children, ["pStyle"], "direct paragraph formatting not cleaned: %r" % children)
        for run in intro.runs:
            self.assertTrue(run._r.rPr is None or len(run._r.rPr) == 0, "direct run formatting left: %r" % run.text[:20])
        title = para_by_prefix(self.doc, TITLE)
        self.assertIsNone(title.runs[0].font.color.rgb)
        self.assertFalse(title.runs[0].bold)
        h1 = para_by_prefix(self.doc, "1 引言")
        self.assertTrue(h1._p.pPr is not None)
        self.assertEqual([c.tag.split("}")[-1] for c in h1._p.pPr], ["pStyle"])
        # superscript runs are structural and must survive cleanup until the superscript pass
        author = para_by_prefix(self.doc, "张三")
        sup_runs = [r.text for r in author.runs if r.font.superscript]
        self.assertEqual(sup_runs, ["1", "2"])

    def test_07_table_three_line_borders_and_width_preserved(self):
        tbl = next(self.root.iter(W + "tbl"))
        rows = tbl.findall(W + "tr")
        self.assertEqual(len(rows), 3)
        grid = [int(g.get(W + "w")) for g in tbl.find(W + "tblGrid").findall(W + "gridCol")]
        self.assertEqual(grid, [2835, 2835, 2835])
        texts = []
        for tr in rows:
            texts.append(["".join(t.text or "" for t in tc.iter(W + "t")) for tc in tr.findall(W + "tc")])
        self.assertEqual(texts, [["方法", "准确率", "耗时"], ["人工排版", "95%", "30 min"], ["本文方法", "98%", "2 min"]])

        # target table width dxa preserved (not overridden by template/fallback)
        t_tbl = next(doc_root(self.target_parts).iter(W + "tbl"))
        t_w = _attr_dict(t_tbl.find(W + "tblPr").find(W + "tblW"))
        o_w = _attr_dict(tbl.find(W + "tblPr").find(W + "tblW"))
        self.assertEqual(o_w.get("type"), "dxa")
        self.assertEqual(o_w.get("w"), t_w.get("w"))
        self.assertEqual(o_w.get("w"), "8505")

        for cell in rows[0].findall(W + "tc"):
            b = cell_borders(cell)
            self.assertEqual(b.get("top"), ("single", "12"))
            self.assertEqual(b.get("bottom"), ("single", "8"))
            self.assertEqual(b.get("left"), ("none", None))
            self.assertEqual(b.get("right"), ("none", None))
        for cell in rows[1].findall(W + "tc"):
            b = cell_borders(cell)
            self.assertEqual(b.get("top"), ("single", "8"))
            self.assertEqual(b.get("bottom"), ("none", None))
        for cell in rows[2].findall(W + "tc"):
            b = cell_borders(cell)
            self.assertEqual(b.get("bottom"), ("single", "12"))
            self.assertEqual(b.get("top"), ("none", None))
            self.assertEqual(b.get("left"), ("none", None))
            self.assertEqual(b.get("right"), ("none", None))
        tbl_borders = {c.tag.split("}")[-1]: (c.get(W + "val"), c.get(W + "sz")) for c in tbl.find(W + "tblPr").find(W + "tblBorders")}
        self.assertEqual(tbl_borders.get("top"), ("single", "12"))
        self.assertEqual(tbl_borders.get("bottom"), ("single", "12"))
        for side in ("left", "right", "insideH", "insideV"):
            self.assertEqual(tbl_borders.get(side), ("none", None))

    def test_08_equation_tabs_and_omml_preserved(self):
        eq_p = None
        for p in self.root.iter(W + "p"):
            if p.find(".//" + M + "oMathPara") is not None:
                eq_p = p
                break
        self.assertIsNotNone(eq_p)
        ppr = eq_p.find(W + "pPr")
        style_val = ppr.find(W + "pStyle").get(W + "val")
        self.assertEqual(style_val, "14equation")
        tabs = [(t.get(W + "val"), t.get(W + "pos")) for t in ppr.find(W + "tabs")]
        self.assertEqual(tabs, [("center", "4592"), ("right", "9185")])
        self.assertEqual(m_texts(eq_p), ["E", "=", "m", "c", "2"])
        text = "".join(t.text or "" for t in eq_p.iter(W + "t"))
        self.assertIn("(1)", text)
        self.assertGreaterEqual(len(eq_p.findall(W + "r")), 2)
        self.assertEqual(self.qa["format_conformance_qa"]["ok"], True)

    def test_09_superscripts_and_metadata_layout(self):
        smap = json.loads((self.work / "superscript_map.json").read_text(encoding="utf-8"))
        self.assertTrue(smap["enabled"])
        self.assertEqual(smap["patterns"]["author_markers"], ["1", "2"])
        stats = self.fmt["superscript"]["stats"]
        self.assertEqual(stats.get("cleared"), 2)
        self.assertEqual(stats.get("applied"), 2)
        self.assertTrue(stats.get("reference_citation_rule_missing"))

        meta_p = para_by_prefix(self.doc, "中图分类号")
        self.assertEqual(meta_p.style.style_id, "20metadata")
        self.assertIn("\t", meta_p.text)
        self.assertIn("中图分类号：TP391.1", meta_p.text)
        self.assertIn("文献标志码：A", meta_p.text)
        self.assertNotIn("     ", meta_p.text)
        mpr = meta_p._p.pPr
        tabs = [(t.get(W + "val"), t.get(W + "pos")) for t in mpr.find(W + "tabs")]
        self.assertEqual(tabs, [("right", "9185")])
        self.assertEqual(mpr.find(W + "jc").get(W + "val"), "left")
        self.assertEqual([r.text for r in meta_p.runs], ["中图分类号：TP391.1", "\t", "文献标志码：A"])
        self.assertEqual(self.fmt["metadata_tab_layout"]["paragraphs_changed"], 1)

    def test_10_reference_numbering_only_on_reference_items(self):
        refs = [p for p in self.doc.paragraphs if p.style.style_id == "13referenceitem"]
        self.assertEqual([p.text[:4] for p in refs], ["[1] ", "[2] "])
        self.assertIn("张三. 学术论文排版方法研究[J]", refs[0].text)
        self.assertIn("李四. 文档自动化处理技术[M]", refs[1].text)
        cite = para_by_prefix(self.doc, "已有研究表明")
        self.assertIn("[1]", cite.text)
        self.assertIn("[2]", cite.text)
        stats = self.fmt["reference_numbering"]["stats"]
        self.assertEqual(stats.get("added"), 2)
        self.assertEqual(stats.get("renumbered"), 0)
        ref_map = json.loads((self.work / "reference_map.json").read_text(encoding="utf-8"))
        self.assertTrue(ref_map["enabled"])
        self.assertEqual(ref_map["pattern"], "bracket")

    def test_11_qa_report_and_risks(self):
        q = self.qa
        self.assertEqual(q["format_source"]["type"], "docx_template")
        self.assertTrue(q["format_conformance_qa"]["ok"])
        self.assertEqual(q["visual_verification"]["required"], True)
        self.assertEqual(q["visual_verification"]["automated_render_qa"], False)
        for stale in ("libreoffice_compatibility_qa", "render_compare_qa", "render_qa"):
            self.assertNotIn(stale, q)
        risks = {r["type"] for r in self.fmt["risk_items"]}
        for expected in ("local_word_visual_check_required", "reference_list_numbering_repair", "equation_layout_computed_fallback", "table_three_line_fallback", "table_width_preserved", "metadata_tab_layout_repair"):
            self.assertIn(expected, risks, "missing risk item %s" % expected)
        self.assertNotIn("qa_object_count_drop", risks)
        self.assertNotIn("format_conformance_unresolved", risks)
        text = json.dumps(self.fmt, ensure_ascii=False)
        self.assertNotIn("LibreOffice could not load", text)
        self.assertNotIn("mandatory render comparison", text)
        # remaining direct formatting is expected and explained: 2 superscript runs, equation+metadata tabs
        self.assertEqual(q["final_audit"]["summary"]["direct_run_formatting_runs"], 2)
        self.assertEqual(q["final_audit"]["summary"]["direct_paragraph_formatting_paragraphs"], 2)
        self.assertIn("word_fields_need_refresh", risks)

    def test_12_explicit_postprocess_integration(self):
        self.assertEqual(self.res_pp.returncode, 0, combined_output(self.res_pp)[-2000:])
        self.assertNotIn("Traceback", combined_output(self.res_pp))
        self.assertTrue(self.out_pp.is_file())
        self.assertIsNone(zipfile.ZipFile(self.out_pp).testzip())
        doc = Document(str(self.out_pp))
        parts = zip_parts(self.out_pp)
        root = doc_root(parts)

        # captions: prefix + separator normalised, first sentence bold
        fig = para_by_prefix(doc, "Fig. 1:")
        self.assertEqual(fig.text, "Fig. 1: 系统总体框架示意图")
        self.assertTrue(fig.runs[0].bold)
        self.assertEqual(fig.runs[0].text, "Fig.")
        self.assertFalse(any(r.bold for r in fig.runs[1:]))
        tab_cap = para_by_prefix(doc, "Table 1:")
        self.assertEqual(tab_cap.text, "Table 1: 不同方法的排版效果对比")
        self.assertTrue(tab_cap.runs[0].bold)

        # body citations converted to italic parentheses; reference zone not touched by citation op
        cite = para_by_prefix(doc, "已有研究表明")
        self.assertIn("(1)", cite.text)
        self.assertIn("(2)", cite.text)
        self.assertNotIn("[1]", cite.text)
        self.assertNotIn("[2]", cite.text)
        italic_runs = [r.text for r in cite.runs if r.italic]
        self.assertEqual(italic_runs, ["(1)", "(2)"])
        plain_text = "".join(r.text for r in cite.runs if not r.italic)
        self.assertIn("已有研究表明", plain_text)

        # reference prefixes converted by the separately requested prefix operation
        refs = [p for p in doc.paragraphs if p.style.style_id == "13referenceitem"]
        self.assertTrue(refs[0].text.startswith("(1) 张三."))
        self.assertTrue(refs[1].text.startswith("(2) 李四."))

        pp = json.loads((self.work / "postprocess_report.json").read_text(encoding="utf-8"))
        self.assertTrue(pp["ok"])
        self.assertTrue(pp["enabled"])
        self.assertEqual(pp["preservation_issues"], [])
        self.assertEqual(pp["warnings"], [])
        ops = {op.get("operation"): op for op in pp["operations"]}
        self.assertEqual(set(ops), {"normalize_body_citations", "normalize_reference_prefixes", "normalize_figure_captions", "normalize_table_captions"})
        self.assertEqual(ops["normalize_body_citations"]["changed_markers"], 2)
        self.assertEqual(ops["normalize_reference_prefixes"]["changed"], 2)
        self.assertEqual(ops["normalize_figure_captions"]["changed"], 1)
        self.assertEqual(ops["normalize_table_captions"]["changed"], 1)
        qa = json.loads((self.work / "qa_report_pp.json").read_text(encoding="utf-8"))
        self.assertTrue(qa["explicit_postprocess"]["ok"])
        self.assertEqual(qa["explicit_postprocess"]["preservation_issues"], [])
        self.assertIn("Postprocess results:", self.res_pp.stdout)

        # postprocess must not disturb objects, media, tables or OMML
        self.assertEqual(m_texts(root), ["E", "=", "m", "c", "2"])
        self.assertEqual(len(list(root.iter(W + "tbl"))), 1)
        self.assertEqual(len(list(root.iter(W + "drawing"))), 1)
        self.assertEqual(parts["word/document.xml"].count(b"OLEObject"), 1)
        self.assertEqual(sha256_bytes(parts["word/media/image1.png"]), sha256_bytes(self.target_parts["word/media/image1.png"]))
        self.assertEqual(sha256_bytes(parts["word/embeddings/oleObject1.bin"]), sha256_bytes(self.target_parts["word/embeddings/oleObject1.bin"]))


# ---------------------------------------------------------------------------
# rules-only route + PDF text rules + overrides
# ---------------------------------------------------------------------------


class RulesRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="jf_rules_route_")
        cls.work = Path(cls.tmp.name)
        cls.sample = Path(sample_dir())
        cls.template = cls.sample / "template.docx"
        cls.target = cls.sample / "target.docx"
        cls.target_sha = sha256_file(cls.target)
        cls.rules = cls.work / "rules.json"
        cls.rules.write_text(json.dumps({
            "roles": {
                "title": {"size": "32", "fonts": {"eastAsia": "黑体", "ascii": "Times New Roman", "hAnsi": "Times New Roman"}, "bold": True, "align": "center"},
                "body": {"size": "21", "fonts": {"eastAsia": "宋体", "ascii": "Times New Roman", "hAnsi": "Times New Roman"}, "align": "both", "line_spacing": "1.5"},
                "heading1": {"size": "24", "fonts": {"eastAsia": "黑体"}, "bold": True, "align": "left"},
            }
        }, ensure_ascii=False), encoding="utf-8")
        cls.out = cls.work / "rules_out.docx"
        cls.res = run_script("format_docx.py", [
            "-i", str(cls.target), "-o", str(cls.out), "--rules-json", str(cls.rules),
            "--style-spec-out", str(cls.work / "style_spec.json"),
            "--role-map-out", str(cls.work / "role_map.json"),
            "--qa-report-out", str(cls.work / "qa_report.json"),
            "--format-report-out", str(cls.work / "format_report.json"),
        ], cwd=cls.work)
        cls.out2 = cls.work / "rules_cols2.docx"
        cls.res2 = run_script("format_docx.py", [
            "-i", str(cls.target), "-o", str(cls.out2), "--rules-json", str(cls.rules),
            "--body-cols", "2",
            "--qa-report-out", str(cls.work / "qa_cols2.json"),
            "--format-report-out", str(cls.work / "fmt_cols2.json"),
        ], cwd=cls.work)
        cls.override_rules = cls.work / "override.json"
        cls.override_rules.write_text(json.dumps({
            "roles": {
                "body": {"size": "24", "fonts": {"eastAsia": "仿宋", "ascii": "Arial", "hAnsi": "Arial"}, "line_spacing": "1.5", "align": "left"},
                "title": {"size": "28", "fonts": {"eastAsia": "楷体"}, "bold": False, "italic": True, "align": "left"},
            }
        }, ensure_ascii=False), encoding="utf-8")
        cls.out3 = cls.work / "override_out.docx"
        cls.res3 = run_script("format_docx.py", [
            "-t", str(cls.template), "-i", str(cls.target), "-o", str(cls.out3),
            "--rules-json", str(cls.override_rules),
            "--qa-report-out", str(cls.work / "qa_override.json"),
            "--format-report-out", str(cls.work / "fmt_override.json"),
        ], cwd=cls.work)
        if cls.res.returncode == 0:
            cls.parts = zip_parts(cls.out)
            cls.target_parts = zip_parts(cls.target)
            cls.root = doc_root(cls.parts)
            cls.doc = Document(str(cls.out))
            cls.qa = json.loads((cls.work / "qa_report.json").read_text(encoding="utf-8"))
            cls.fmt = json.loads((cls.work / "format_report.json").read_text(encoding="utf-8"))
            cls.spec = json.loads((cls.work / "style_spec.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_01_rules_only_route_basics(self):
        self.assertEqual(self.res.returncode, 0, combined_output(self.res)[-2000:])
        self.assertTrue(self.out.is_file())
        self.assertIsNone(zipfile.ZipFile(self.out).testzip())
        self.assertEqual(sha256_file(self.target), self.target_sha)
        fs = self.qa["format_source"]
        self.assertEqual(fs["type"], "text_rules")
        self.assertTrue(fs["non_docx_text_only_route"])
        self.assertIn("fallback_materialized", fs)
        self.assertIn("Applying standard fallback page setup", self.res.stdout)
        self.assertIn("Skipping header/footer migration", self.res.stdout)
        self.assertIn("Skipping support file migration", self.res.stdout)
        roles = {item["role"] for item in json.loads((self.work / "role_map.json").read_text(encoding="utf-8"))["paragraphs"]}
        for role in ("title", "author", "affiliation", "abstract", "keywords", "metadata", "heading1", "heading2", "body", "figure_caption", "table_caption", "equation", "references_heading", "reference_item"):
            self.assertIn(role, roles)

    def test_02_rule_properties_win_over_fallback(self):
        body = style_props(self.parts, "9body")
        self.assertEqual(body["fonts"].get("eastAsia"), "宋体")
        self.assertEqual(body["fonts"].get("ascii"), "Times New Roman")
        self.assertEqual(body["size"], "21")
        self.assertEqual(body["spacing"].get("line"), "360")
        self.assertEqual(body["spacing"].get("lineRule"), "auto")
        self.assertEqual(body["spacing"].get("before"), "0")
        self.assertEqual(body["spacing"].get("after"), "0")
        self.assertEqual(body["ind"].get("firstLine"), "420")
        self.assertEqual(body["jc"], "both")
        self.assertFalse(body["bold"])

        title = style_props(self.parts, "1title")
        self.assertEqual(title["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(title["size"], "32")
        self.assertTrue(title["bold"])
        self.assertEqual(title["jc"], "center")
        # undeclared title rhythm comes from the zh fallback
        self.assertEqual(title["spacing"].get("line"), "360")
        self.assertEqual(title["spacing"].get("before"), "240")
        self.assertEqual(title["spacing"].get("after"), "120")

        # the critical priority check: flat user rule size=24 and align=left must not be overwritten by fallback (28/center)
        h1 = style_props(self.parts, "6heading1")
        self.assertEqual(h1["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(h1["fonts"].get("ascii"), "Times New Roman")  # undeclared Latin font from fallback
        self.assertEqual(h1["size"], "24")
        self.assertTrue(h1["bold"])
        self.assertEqual(h1["jc"], "left")
        self.assertEqual(h1["spacing"].get("line"), "360")
        self.assertEqual(h1["spacing"].get("before"), "240")
        self.assertEqual(h1["spacing"].get("after"), "120")
        # rule did not set an indent; zh fallback heading1 has no first-line indent (normalized as absent/0)
        self.assertIn(h1["ind"].get("firstLine"), (None, "0"))
        rule = self.spec["roles"]["heading1"]["text_rule"]
        self.assertEqual(rule.get("source"), "user_rules")
        self.assertEqual(rule.get("confidence"), "explicit")
        self.assertEqual(rule.get("size"), "24")
        self.assertTrue(self.spec["roles"]["heading1"].get("granular_fallback_applied"))

        # Normal/docDefaults body baseline follows the explicit body line spacing (not target's old single spacing)
        normal = style_props(self.parts, "Normal")
        self.assertEqual(normal["spacing"].get("line"), "360")
        self.assertEqual(normal["spacing"].get("lineRule"), "auto")
        self.assertEqual(normal["jc"], "both")
        doc_defaults = ET.fromstring(self.parts["word/styles.xml"]).find(W + "docDefaults")
        default_spacing = doc_defaults.find(".//" + W + "pPrDefault/" + W + "pPr/" + W + "spacing")
        self.assertIsNotNone(default_spacing)
        self.assertEqual(default_spacing.get(W + "line"), "360")
        self.assertEqual(default_spacing.get(W + "lineRule"), "auto")
        self.assertEqual(self.qa["format_source"]["rules_schema_diagnostics"]["warnings"], [])

    def test_03_rules_preservation_page_and_fallback_behaviour(self):
        t = self.target_parts
        o = self.parts
        self.assertEqual(sha256_bytes(o["word/media/image1.png"]), sha256_bytes(t["word/media/image1.png"]))
        self.assertEqual(sha256_bytes(o["word/embeddings/oleObject1.bin"]), sha256_bytes(t["word/embeddings/oleObject1.bin"]))
        self.assertEqual(m_texts(self.root), ["E", "=", "m", "c", "2"])
        self.assertEqual(len(list(self.root.iter(W + "tbl"))), 1)
        self.assertEqual(len(list(self.root.iter(W + "drawing"))), 1)
        self.assertEqual(o["word/document.xml"].count(b"OLEObject"), 1)
        # target support files are kept untouched on text-rules route
        for name in ("word/settings.xml", "word/fontTable.xml", "word/theme/theme1.xml"):
            if name in t and name in o:
                self.assertEqual(sha256_bytes(o[name]), sha256_bytes(t[name]), name)
        # target headers/footers kept (not migrated), no template header; template's PAGE field is not imported
        sec = self.doc.sections[0]
        self.assertIn("旧页眉", sec.header.paragraphs[0].text)
        self.assertIn("旧页脚", sec.footer.paragraphs[0].text)
        summary = self.qa["final_audit"]["summary"]
        self.assertEqual(summary["section_count"], 1)
        self.assertEqual(summary["field_count"], 0)
        self.assertEqual(summary["table_count"], 1)
        self.assertEqual(summary["drawing_count"], 1)
        self.assertEqual(summary["media_count"], 1)
        self.assertEqual(summary["embedding_count"], 1)
        self.assertEqual(summary["table_issue_count"], 0)
        # fallback zh single-column A4 page
        secs = section_infos(self.root)
        self.assertEqual(len(secs), 1)
        self.assertEqual(secs[0]["pgSz"].get("w"), "11906")
        self.assertEqual(secs[0]["pgSz"].get("h"), "16838")
        self.assertNotIn("num", secs[0]["cols"])
        self.assertEqual(secs[0]["pgMar"].get("left"), "1417")
        self.assertEqual(secs[0]["pgMar"].get("right"), "1417")
        # QA contract
        self.assertEqual(self.qa["format_source"]["type"], "text_rules")
        self.assertTrue(self.qa["visual_verification"]["required"])
        risks = {r["type"] for r in self.fmt["risk_items"]}
        for expected in ("non_docx_standard_fallback", "local_word_visual_check_required", "reference_list_numbering_repair", "equation_layout_computed_fallback", "table_three_line_fallback"):
            self.assertIn(expected, risks)
        # no template header/footer text imported (journal name legitimately appears in reference entries)
        hf_xml = "".join(v.decode("utf-8", "ignore") for k, v in o.items() if re.match(r"word/(header|footer)[0-9]+\.xml$", k))
        self.assertNotIn("第 1 卷", hf_xml)
        self.assertNotIn("测试学报  第 1 卷", hf_xml)
        self.assertIn("旧页眉", hf_xml)

    def test_04_rules_route_labels_superscripts_and_metadata(self):
        # weak route: abstract/keywords leading label bold, following content explicitly non-bold
        abstract = para_by_prefix(self.doc, "摘要：")
        self.assertEqual(abstract.style.style_id, "4abstract")
        self.assertEqual(abstract.runs[0].text, "摘要：")
        self.assertTrue(abstract.runs[0].bold)
        self.assertFalse(abstract.runs[1].bold)
        kw = para_by_prefix(self.doc, "关键词：")
        self.assertEqual(kw.runs[0].text, "关键词：")
        self.assertTrue(kw.runs[0].bold)
        self.assertFalse(kw.runs[1].bold)
        # target superscripts preserved even without template superscript evidence
        author = para_by_prefix(self.doc, "张三")
        self.assertEqual([r.text for r in author.runs if r.font.superscript], ["1", "2"])
        # metadata tab stop computed from fallback page width (11906 - 1417 - 1417 = 9072)
        meta_p = para_by_prefix(self.doc, "中图分类号")
        self.assertEqual(meta_p.style.style_id, "20metadata")
        tabs = [(t.get(W + "val"), t.get(W + "pos")) for t in meta_p._p.pPr.find(W + "tabs")]
        self.assertEqual(tabs, [("right", "9072")])
        self.assertEqual(meta_p._p.pPr.find(W + "jc").get(W + "val"), "left")
        # references numbered with standard bracket fallback; body citations untouched
        refs = [p for p in self.doc.paragraphs if p.style.style_id == "13referenceitem"]
        self.assertEqual([p.text[:4] for p in refs], ["[1] ", "[2] "])
        cite = para_by_prefix(self.doc, "已有研究表明")
        self.assertIn("[1]", cite.text)
        self.assertIn("[2]", cite.text)
        # equation tabs computed for zh single fallback text width 9072
        eq_p = next(p for p in self.root.iter(W + "p") if p.find(".//" + M + "oMathPara") is not None)
        tabs = [(t.get(W + "val"), t.get(W + "pos")) for t in eq_p.find(W + "pPr").find(W + "tabs")]
        self.assertEqual(tabs, [("center", "4536"), ("right", "9072")])

    def test_05_rules_route_body_cols_2(self):
        self.assertEqual(self.res2.returncode, 0, combined_output(self.res2)[-2000:])
        self.assertTrue(self.out2.is_file())
        self.assertIsNone(zipfile.ZipFile(self.out2).testzip())
        parts = zip_parts(self.out2)
        root = doc_root(parts)
        secs = section_infos(root)
        self.assertEqual(len(secs), 2)
        self.assertNotIn("num", secs[0]["cols"])
        self.assertEqual(secs[1]["cols"].get("num"), "2")
        self.assertEqual(secs[0]["pgSz"].get("w"), "11906")
        qa = json.loads((self.work / "qa_cols2.json").read_text(encoding="utf-8"))
        self.assertEqual(qa["final_audit"]["summary"]["section_count"], 2)
        self.assertEqual(qa["final_audit"]["summary"]["table_count"], 1)
        self.assertEqual(qa["final_audit"]["summary"]["media_count"], 1)
        self.assertEqual(qa["final_audit"]["summary"]["embedding_count"], 1)
        self.assertEqual(qa["final_audit"]["summary"]["table_issue_count"], 0)
        self.assertEqual(m_texts(root), ["E", "=", "m", "c", "2"])
        self.assertEqual(sha256_bytes(parts["word/media/image1.png"]), sha256_bytes(self.target_parts["word/media/image1.png"]))
        self.assertEqual(sha256_bytes(parts["word/embeddings/oleObject1.bin"]), sha256_bytes(self.target_parts["word/embeddings/oleObject1.bin"]))
        # equation tab stops use column width, not page width
        eq_p = next(p for p in root.iter(W + "p") if p.find(".//" + M + "oMathPara") is not None)
        tabs = [(t.get(W + "val"), t.get(W + "pos")) for t in eq_p.find(W + "pPr").find(W + "tabs")]
        self.assertEqual(tabs, [("center", "2304"), ("right", "4609")])
        self.assertIn("Fitted wide objects to multicolumn column width", self.res2.stdout)
        # section break inserted before body: front-matter title/abstract stay in section 0 (single column)
        body = root.find(W + "body")
        sect_break_para = None
        for child in body:
            if child.tag == W + "p":
                ppr = child.find(W + "pPr")
                if ppr is not None and ppr.find(W + "sectPr") is not None:
                    sect_break_para = child
                    break
        self.assertIsNotNone(sect_break_para)
        break_text = "".join(t.text or "" for t in sect_break_para.iter(W + "t"))
        # the continuous section break is attached to the paragraph right after keywords (metadata line)
        self.assertTrue("关键词" in break_text or "中图分类号" in break_text, break_text)
        body_order = [
            "".join(t.text or "" for t in child.iter(W + "t"))
            for child in body if child.tag == W + "p"
        ]
        break_pos = next(i for i, child in enumerate(body if child.tag == W + "p" else []) if child is sect_break_para)
        # title and keywords stay in the single-column front section before the break
        self.assertLess(next(i for i, t in enumerate(body_order) if TITLE in t), break_pos)
        self.assertLess(next(i for i, t in enumerate(body_order) if KEYWORDS[:4] in t), break_pos)

    def test_06_template_plus_user_rules_override(self):
        self.assertEqual(self.res3.returncode, 0, combined_output(self.res3)[-2000:])
        parts = zip_parts(self.out3)
        root = doc_root(parts)
        body = style_props(parts, "9body")
        self.assertEqual(body["fonts"].get("eastAsia"), "仿宋")
        self.assertEqual(body["fonts"].get("ascii"), "Arial")
        self.assertEqual(body["fonts"].get("hAnsi"), "Arial")
        self.assertEqual(body["size"], "24")
        self.assertEqual(body["spacing"].get("line"), "360")
        self.assertEqual(body["spacing"].get("lineRule"), "auto")
        self.assertEqual(body["jc"], "left")
        title = style_props(parts, "1title")
        self.assertEqual(title["fonts"].get("eastAsia"), "楷体")
        self.assertEqual(title["size"], "28")
        self.assertFalse(title["bold"])
        self.assertTrue(title["italic"])
        self.assertEqual(title["jc"], "left")
        # untouched role keeps the template style
        h1 = style_props(parts, "6heading1")
        self.assertEqual(h1["fonts"].get("eastAsia"), "黑体")
        self.assertEqual(h1["size"], "24")
        self.assertTrue(h1["bold"])
        self.assertEqual(h1["jc"], "left")
        qa = json.loads((self.work / "qa_override.json").read_text(encoding="utf-8"))
        self.assertEqual(qa["format_source"]["type"], "docx_template")
        self.assertEqual(qa["format_source"]["rules_schema_diagnostics"]["valid_roles"], ["body", "title"])
        self.assertEqual(qa["format_source"]["rules_schema_diagnostics"]["warnings"], [])
        # page still comes from the template
        sec = section_infos(root)[0]
        self.assertEqual(sec["pgSz"].get("w"), "11906")
        self.assertEqual(sec["pgMar"].get("left"), "1417")
        self.assertEqual(sec["pgMar"].get("right"), "1304")
        self.assertEqual(sha256_bytes(parts["word/media/image1.png"]), sha256_bytes(self.target_parts["word/media/image1.png"]))
        self.assertEqual(m_texts(root), ["E", "=", "m", "c", "2"])
        self.assertIn("PAGE", self.doc.sections[0].footer._element.xml if False else Document(str(self.out3)).sections[0].footer._element.xml)

    def test_07_pdf_text_rules_via_pypdf_end_to_end(self):
        try:
            from reportlab.pdfgen import canvas
            from reportlab.lib.pagesizes import A4
        except Exception as exc:  # pragma: no cover - reportlab is bundled on device/host
            self.skipTest("reportlab not available: %s" % exc)
        guide_pdf = self.work / "guide.pdf"
        lines = [
            "Instructions for Authors",
            "Manuscript Preparation",
            "",
            "Title: Times New Roman 16 pt bold, centered.",
            "Abstract: Times New Roman 10 pt, justified.",
            "Keywords: Times New Roman 10 pt, justified.",
            "Body text: Times New Roman 12 pt, single line spacing, justified.",
            "Heading 1: Arial 14 pt bold.",
            "Heading 2: Arial 12 pt bold.",
            "Figure captions: Times New Roman 9 pt, centered.",
            "Table captions: Times New Roman 9 pt, centered.",
            "References: Times New Roman 9 pt, justified.",
        ]
        c = canvas.Canvas(str(guide_pdf), pagesize=A4)
        y = 800
        for line in lines:
            c.setFont("Helvetica", 11)
            c.drawString(60, y, line)
            y -= 20
        c.save()

        evidence = self.work / "pdf_evidence.json"
        pdf_rules = self.work / "pdf_rules.json"
        res = run_script("extract_pdf_format.py", [str(guide_pdf), "--out-json", str(evidence), "--rules-json", str(pdf_rules)], cwd=self.work)
        self.assertEqual(res.returncode, 0, combined_output(res))
        ev = json.loads(evidence.read_text(encoding="utf-8"))
        self.assertEqual(ev["plain_text_extraction"].get("extractor"), "pypdf")
        self.assertTrue(ev["plain_text_extraction"].get("available"))
        self.assertTrue(ev["text_rule_evidence"]["is_text_format_guide"])
        roles = ev["roles"]
        for role in ("title", "abstract", "keywords", "body", "heading1", "heading2", "figure_caption", "table_caption", "reference_item"):
            self.assertIn(role, roles, role)
        self.assertEqual(roles["title"].get("size"), "32")
        self.assertTrue(roles["title"].get("bold"))
        self.assertEqual(roles["title"].get("align"), "center")
        self.assertEqual(roles["body"].get("size"), "24")
        self.assertEqual(roles["body"].get("align"), "both")
        self.assertEqual(roles["body"].get("spacing"), {"line": "240", "lineRule": "auto"})
        self.assertNotIn("bold", roles["body"], "heading bold must not bleed into body rule")
        self.assertEqual(roles["heading1"].get("fonts", {}).get("ascii"), "Arial")
        self.assertEqual(roles["heading1"].get("size"), "28")
        self.assertTrue(roles["heading1"].get("bold"))
        self.assertEqual(roles["figure_caption"].get("size"), "18")
        self.assertEqual(roles["figure_caption"].get("align"), "center")
        self.assertEqual(roles["table_caption"].get("size"), "18")
        self.assertEqual(roles["abstract"].get("size"), "20")
        self.assertEqual(roles["keywords"].get("size"), "20")
        self.assertEqual(roles["reference_item"].get("size"), "18")
        self.assertEqual(roles["reference_item"].get("align"), "both")
        rules_doc = json.loads(pdf_rules.read_text(encoding="utf-8"))
        self.assertEqual(rules_doc["_meta"]["source_type"], "text_rules")
        self.assertEqual(rules_doc["_meta"]["fallback_columns"], 1)

        # manual column override for the PDF fallback selection
        rules_cols = self.work / "pdf_rules_cols2.json"
        ev2 = self.work / "pdf_evidence_cols2.json"
        res_cols = run_script("extract_pdf_format.py", [str(guide_pdf), "--out-json", str(ev2), "--rules-json", str(rules_cols), "--body-cols", "2"], cwd=self.work)
        self.assertEqual(res_cols.returncode, 0, combined_output(res_cols))
        rc = json.loads(rules_cols.read_text(encoding="utf-8"))
        self.assertEqual(rc["_meta"]["fallback_columns"], 2)
        self.assertTrue(rc["_meta"]["source_column_detection"].get("manual_override"))

        # apply the PDF text rules -> formatted DOCX (no template)
        out_pdf = self.work / "pdf_rules_out.docx"
        res_fmt = run_script("format_docx.py", [
            "-i", str(self.target), "-o", str(out_pdf), "--rules-json", str(pdf_rules),
            "--qa-report-out", str(self.work / "qa_pdf.json"),
            "--format-report-out", str(self.work / "fmt_pdf.json"),
        ], cwd=self.work)
        self.assertEqual(res_fmt.returncode, 0, combined_output(res_fmt)[-2500:])
        self.assertTrue(zip_parts(out_pdf))
        parts = zip_parts(out_pdf)
        body = style_props(parts, "9body")
        self.assertEqual(body["fonts"].get("ascii"), "Times New Roman")
        self.assertEqual(body["size"], "24")
        self.assertEqual(body["spacing"].get("line"), "240")
        self.assertEqual(body["spacing"].get("lineRule"), "auto")
        self.assertEqual(body["jc"], "both")
        title = style_props(parts, "1title")
        self.assertEqual(title["size"], "32")
        self.assertTrue(title["bold"])
        self.assertEqual(title["jc"], "center")
        h1 = style_props(parts, "6heading1")
        self.assertEqual(h1["fonts"].get("ascii"), "Arial")
        self.assertEqual(h1["size"], "28")
        self.assertTrue(h1["bold"])
        abstract = style_props(parts, "4abstract")
        self.assertEqual(abstract["size"], "20")
        self.assertEqual(abstract["jc"], "both")
        fig = style_props(parts, "10figurecaption")
        self.assertEqual(fig["size"], "18")
        self.assertEqual(fig["jc"], "center")
        qa = json.loads((self.work / "qa_pdf.json").read_text(encoding="utf-8"))
        self.assertEqual(qa["format_source"]["type"], "text_rules")
        risks = {r["type"] for r in json.loads((self.work / "fmt_pdf.json").read_text(encoding="utf-8"))["risk_items"]}
        self.assertIn("non_docx_standard_fallback", risks)
        self.assertIn("local_word_visual_check_required", risks)
        # preservation still holds through the PDF rules route
        self.assertEqual(sha256_bytes(parts["word/media/image1.png"]), sha256_bytes(self.target_parts["word/media/image1.png"]))
        self.assertEqual(sha256_bytes(parts["word/embeddings/oleObject1.bin"]), sha256_bytes(self.target_parts["word/embeddings/oleObject1.bin"]))
        self.assertEqual(m_texts(doc_root(parts)), ["E", "=", "m", "c", "2"])
        self.assertEqual(qa["final_audit"]["summary"]["table_count"], 1)
        self.assertEqual(qa["final_audit"]["summary"]["embedding_count"], 1)
        self.assertEqual(qa["final_audit"]["summary"]["drawing_count"], 1)


# ---------------------------------------------------------------------------
# helper script CLI tests
# ---------------------------------------------------------------------------


class HelperScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="jf_helper_")
        self.work = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_qa_audit_cli_and_bad_input(self):
        from docx import Document
        from docx.shared import Pt
        p = self.work / "mini.docx"
        d = Document()
        d.add_paragraph("标题")
        d.add_paragraph("正文段落")
        t = d.add_table(rows=2, cols=2)
        t.cell(0, 0).text = "A"
        t.cell(0, 1).text = "B"
        t.cell(1, 0).text = "1"
        t.cell(1, 1).text = "2"
        d.save(str(p))
        out = self.work / "audit.json"
        res = run_script("qa_audit.py", [str(p), "--out-json", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 0, combined_output(res))
        self.assertIn("paragraph_count", res.stdout)
        data = json.loads(out.read_text(encoding="utf-8"))
        for key in ("sections", "formatting", "tables", "images", "fields", "headings", "package", "summary"):
            self.assertIn(key, data)
        self.assertEqual(data["summary"]["table_count"], 1)
        # paragraph_count counts every w:p, including the four table-cell paragraphs
        self.assertEqual(data["summary"]["paragraph_count"], 6)
        # bad input: readable error, non-zero exit
        bad = self.work / "bad.docx"
        bad.write_text("not a zip", encoding="utf-8")
        res_bad = run_script("qa_audit.py", [str(bad)], cwd=self.work)
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("Error:", res_bad.stderr)

    def test_explicit_postprocess_cli_disabled_unknown_and_enabled(self):
        target = Path(sample_dir()) / "target.docx"
        # disabled -> no changes, warning recorded
        ops_off = self.work / "ops_off.json"
        ops_off.write_text(json.dumps({"enabled": False, "operations": [{"type": "normalize_body_citations", "to": "parentheses"}]}), encoding="utf-8")
        out_off = self.work / "off.docx"
        rep_off = self.work / "off_report.json"
        res = run_script("explicit_postprocess.py", [str(target), str(out_off), "--ops-json", str(ops_off), "--report-out", str(rep_off)], cwd=self.work)
        self.assertEqual(res.returncode, 0, combined_output(res))
        rep = json.loads(rep_off.read_text(encoding="utf-8"))
        self.assertFalse(rep["enabled"])
        self.assertTrue(any("disabled" in w for w in rep["warnings"]))
        # disabled ops must not change document content (serialization may normalise namespaces)
        off_root = doc_root(zip_parts(out_off))
        tgt_root = doc_root(zip_parts(target))
        self.assertEqual(w_texts(off_root), w_texts(tgt_root))
        self.assertEqual(m_texts(off_root), m_texts(tgt_root))
        self.assertEqual(len(list(off_root.iter(W + "tbl"))), 1)

        # unknown op -> skipped + warning, package still valid
        ops_bad = self.work / "ops_bad.json"
        ops_bad.write_text(json.dumps({"enabled": True, "operations": [{"type": "bogus_operation"}]}), encoding="utf-8")
        out_bad = self.work / "bad_op.docx"
        rep_bad = self.work / "bad_op_report.json"
        res = run_script("explicit_postprocess.py", [str(target), str(out_bad), "--ops-json", str(ops_bad), "--report-out", str(rep_bad)], cwd=self.work)
        self.assertEqual(res.returncode, 0, combined_output(res))
        rep = json.loads(rep_bad.read_text(encoding="utf-8"))
        self.assertTrue(rep["operations"][0]["skipped"])
        self.assertTrue(any("unsupported" in w for w in rep["warnings"]))
        self.assertEqual(rep["preservation_issues"], [])
        self.assertIsNone(zipfile.ZipFile(out_bad).testzip())

        # enabled citation conversion on the raw target (no reference-prefix op)
        ops_on = self.work / "ops_on.json"
        ops_on.write_text(json.dumps({"enabled": True, "operations": [{"type": "normalize_body_citations", "to": "parentheses", "italic": True}]}), encoding="utf-8")
        out_on = self.work / "on.docx"
        rep_on = self.work / "on_report.json"
        res = run_script("explicit_postprocess.py", [str(target), str(out_on), "--ops-json", str(ops_on), "--report-out", str(rep_on)], cwd=self.work)
        self.assertEqual(res.returncode, 0, combined_output(res))
        rep = json.loads(rep_on.read_text(encoding="utf-8"))
        self.assertEqual(rep["preservation_issues"], [])
        op = rep["operations"][0]
        self.assertEqual(op["changed_markers"], 2)
        self.assertEqual(op["changed_paragraphs"], 1)
        doc = Document(str(out_on))
        cite = para_by_prefix(doc, "已有研究表明")
        self.assertIn("(1)", cite.text)
        self.assertNotIn("[1]", cite.text)
        self.assertEqual([r.text for r in cite.runs if r.italic], ["(1)", "(2)"])
        # reference list is untouched by body-citation op; raw target refs stay unnumbered
        refs = [p for p in doc.paragraphs if p.text.startswith("张三.") or p.text.startswith("李四.")]
        self.assertEqual(len(refs), 2)
        # source target unchanged, output zip valid
        self.assertTrue(zip_parts(out_on)["word/document.xml"])
        self.assertEqual(sha256_bytes(zip_parts(out_on)["word/media/image1.png"]), sha256_bytes(zip_parts(target)["word/media/image1.png"]))

    def test_extract_pdf_missing_file(self):
        res = run_script("extract_pdf_format.py", [str(self.work / "nope.pdf"), "--out-json", str(self.work / "e.json")], cwd=self.work)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not found", res.stderr.lower())


# ---------------------------------------------------------------------------
# input / overwrite guards
# ---------------------------------------------------------------------------


class GuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="jf_guards_")
        cls.work = Path(cls.tmp.name)
        cls.sample = Path(sample_dir())
        cls.template = cls.sample / "template.docx"
        cls.target = cls.sample / "target.docx"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_missing_format_source_is_rejected(self):
        out = self.work / "no_source.docx"
        res = run_script("format_docx.py", ["-i", str(self.target), "-o", str(out)], cwd=self.work)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("--template is required unless --rules-json", combined_output(res))
        self.assertFalse(out.exists())

    def test_output_cannot_overwrite_target_or_template(self):
        for dest in (self.target, self.template):
            before = sha256_file(dest)
            res = run_script("format_docx.py", ["-t", str(self.template), "-i", str(self.target), "-o", str(dest)], cwd=self.work)
            self.assertEqual(res.returncode, 2, combined_output(res))
            self.assertIn("must be a new file", combined_output(res))
            self.assertEqual(sha256_file(dest), before, "input file was modified: %s" % dest)

    def test_existing_output_requires_overwrite_flag(self):
        out = self.work / "existing.docx"
        out.write_text("placeholder", encoding="utf-8")
        res = run_script("format_docx.py", ["-t", str(self.template), "-i", str(self.target), "-o", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 2, combined_output(res))
        self.assertIn("already exists", combined_output(res))
        self.assertEqual(out.read_text(encoding="utf-8"), "placeholder")
        res2 = run_script("format_docx.py", ["-t", str(self.template), "-i", str(self.target), "-o", str(out), "--overwrite"], cwd=self.work)
        self.assertEqual(res2.returncode, 0, combined_output(res2)[-2000:])
        self.assertTrue(zipfile.is_zipfile(out))
        self.assertIsNone(zipfile.ZipFile(out).testzip())

    def test_legacy_doc_target_is_rejected_with_actionable_message(self):
        legacy = self.work / "old.doc"
        legacy.write_bytes(b"legacy binary word placeholder")
        out = self.work / "legacy_out.docx"
        res = run_script("format_docx.py", ["-t", str(self.template), "-i", str(legacy), "-o", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 1, combined_output(res))
        text = combined_output(res)
        self.assertIn("legacy Word", text)
        self.assertIn("Export the file as .docx", text)
        self.assertFalse(out.exists())

    def test_non_zip_target_and_bad_template_are_rejected(self):
        bad = self.work / "fake.docx"
        bad.write_text("this is not a docx zip", encoding="utf-8")
        out = self.work / "bad_out.docx"
        res = run_script("format_docx.py", ["-t", str(self.template), "-i", str(bad), "-o", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 1, combined_output(res))
        self.assertIn("not a valid .docx", combined_output(res))
        self.assertFalse(out.exists())

        pdf_as_template = self.work / "guide.pdf"
        pdf_as_template.write_bytes(b"%PDF-1.4 placeholder")
        res2 = run_script("format_docx.py", ["-t", str(pdf_as_template), "-i", str(self.target), "-o", str(out)], cwd=self.work)
        self.assertEqual(res2.returncode, 1, combined_output(res2))
        self.assertIn("template must be a native .docx/.dotx", combined_output(res2))
        self.assertFalse(out.exists())

    def test_missing_files_and_rules_are_rejected(self):
        out = self.work / "x.docx"
        res = run_script("format_docx.py", ["-t", str(self.template), "-i", str(self.work / "nope.docx"), "-o", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 2)
        self.assertIn("Target file not found", res.stderr)
        res = run_script("format_docx.py", ["-i", str(self.target), "-o", str(out), "--rules-json", str(self.work / "nope.json")], cwd=self.work)
        self.assertEqual(res.returncode, 2)
        self.assertIn("Rules JSON not found", res.stderr)
        res = run_script("format_docx.py", ["-t", str(self.work / "nope_tpl.docx"), "-i", str(self.target), "-o", str(out)], cwd=self.work)
        self.assertEqual(res.returncode, 2)
        self.assertIn("Template file not found", res.stderr)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

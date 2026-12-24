#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gongwen_core.py — 公文脚本公共模块（版式常量、字体/段落/页码工具、文本识别）。

只使用标准库 + python-docx；被 build_templates.py / format_gongwen.py / audit_gongwen.py 复用。
本模块不是独立 CLI；命令行入口见同目录其它脚本。
"""
from __future__ import annotations

import re
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

# ── GB/T 9704-2012 版式基线（内置模板与转换脚本共用）────────────────────────────
PAGE_WIDTH_MM = 210.0
PAGE_HEIGHT_MM = 297.0
TOP_MARGIN_MM = 37.0
BOTTOM_MARGIN_MM = 35.0
LEFT_MARGIN_MM = 28.0
RIGHT_MARGIN_MM = 26.0
HEADER_DISTANCE_MM = 15.0
FOOTER_DISTANCE_MM = 25.0
CORE_WIDTH_PT = 156.0 / 25.4 * 72.0   # 版心宽 156mm ≈ 442.2pt
CORE_HEIGHT_PT = 225.0 / 25.4 * 72.0
FLAG_OFFSET_PT = 35.0 / 25.4 * 72.0   # 发文机关标志上边缘距版心上边缘 35mm

TITLE_PT = 22.0      # 二号
BODY_PT = 16.0       # 三号
PAGE_PT = 14.0       # 四号
BANJI_PT = 14.0      # 版记 4号
LINE_PT = 29.0       # 固定行距默认值（规范允许 28–30 磅）
TITLE_LINE_PT = 34.0

FONT_TITLE = "方正小标宋简体"
FONT_BODY = "仿宋_GB2312"
FONT_H1 = "黑体"
FONT_H2 = "楷体"
FONT_PAGE = "宋体"
FONT_LATIN = "Times New Roman"
BLACK = "000000"
RED = "C00000"

# 样式名（同时作为审计时的角色线索；模板与填充脚本共用）
STYLE_TITLE = "公文标题"
STYLE_BODY = "正文"
STYLE_H1 = "一级标题"
STYLE_H2 = "二级标题"
STYLE_H3 = "三级标题"
STYLE_META = "版头元信息"
STYLE_FLAG = "发文机关标志"
STYLE_DOCNUM = "发文字号"
STYLE_SIGNATORY = "签发人"
STYLE_LETTER_DOCNUM = "函件发文字号"
STYLE_RECIPIENT = "主送机关"
STYLE_ATTACH = "附件说明"
STYLE_SIGN = "落款"
STYLE_BANJI_COPY = "版记抄送"
STYLE_BANJI_PRINT = "版记印发"
STYLE_MEETING_HEAD = "会议资料头"
STYLE_MEETING_META = "会议资料信息"

_STYLE_DEFS = [
    ("GwTitle", STYLE_TITLE, FONT_TITLE, TITLE_PT, False, TITLE_LINE_PT),
    ("GwBody", STYLE_BODY, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwH1", STYLE_H1, FONT_H1, BODY_PT, False, LINE_PT),
    ("GwH2", STYLE_H2, FONT_H2, BODY_PT, False, LINE_PT),
    ("GwH3", STYLE_H3, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwMeta", STYLE_META, FONT_H1, BODY_PT, False, LINE_PT),
    ("GwFlag", STYLE_FLAG, FONT_TITLE, 28.0, False, TITLE_LINE_PT),
    ("GwDocNum", STYLE_DOCNUM, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwSignatory", STYLE_SIGNATORY, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwLetterDocNum", STYLE_LETTER_DOCNUM, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwRecipient", STYLE_RECIPIENT, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwAttach", STYLE_ATTACH, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwSign", STYLE_SIGN, FONT_BODY, BODY_PT, False, LINE_PT),
    ("GwBanjiCopy", STYLE_BANJI_COPY, FONT_BODY, BANJI_PT, False, 24.0),
    ("GwBanjiPrint", STYLE_BANJI_PRINT, FONT_BODY, BANJI_PT, False, 24.0),
    ("GwMeetingHead", STYLE_MEETING_HEAD, FONT_H2, BODY_PT, False, LINE_PT),
    ("GwMeetingMeta", STYLE_MEETING_META, FONT_BODY, 14.0, False, 24.0),
]

ROLE_DEFAULTS = {
    # role: (font, size_pt, align, first_line_chars, line_pt, color)
    "title": (FONT_TITLE, TITLE_PT, "center", 0, TITLE_LINE_PT, BLACK),
    "flag": (FONT_TITLE, 28.0, "center", 0, TITLE_LINE_PT, RED),
    "meta_header": (FONT_H1, BODY_PT, "left", 0, LINE_PT, BLACK),
    "docnum": (FONT_BODY, BODY_PT, "center", 0, LINE_PT, BLACK),
    "letter_docnum": (FONT_BODY, BODY_PT, "right", 0, LINE_PT, BLACK),
    "recipient": (FONT_BODY, BODY_PT, "left", 0, LINE_PT, BLACK),
    "h1": (FONT_H1, BODY_PT, "left", 2, LINE_PT, BLACK),
    "h2": (FONT_H2, BODY_PT, "left", 2, LINE_PT, BLACK),
    "h3": (FONT_BODY, BODY_PT, "left", 2, LINE_PT, BLACK),
    "h4": (FONT_BODY, BODY_PT, "left", 2, LINE_PT, BLACK),
    "body": (FONT_BODY, BODY_PT, "justify", 2, LINE_PT, BLACK),
    "attachment": (FONT_BODY, BODY_PT, "left", 2, LINE_PT, BLACK),
    "signature": (FONT_BODY, BODY_PT, "right", 0, LINE_PT, BLACK),
    "date": (FONT_BODY, BODY_PT, "right", 0, LINE_PT, BLACK),
    "banji_copy": (FONT_BODY, BANJI_PT, "left", 0, 24.0, BLACK),
    "banji_print": (FONT_BODY, BANJI_PT, "left", 0, 24.0, BLACK),
    "meta_center": (FONT_BODY, 14.0, "center", 0, 24.0, BLACK),
}

ALIGN_MAP = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}

ROLE_STYLE = {
    "title": STYLE_TITLE, "body": STYLE_BODY, "h1": STYLE_H1, "h2": STYLE_H2, "h3": STYLE_H3,
    "meta_header": STYLE_META, "flag": STYLE_FLAG, "docnum": STYLE_DOCNUM, "signatory": STYLE_SIGNATORY,
    "recipient": STYLE_RECIPIENT, "attachment": STYLE_ATTACH, "signature": STYLE_SIGN, "date": STYLE_SIGN,
    "banji_copy": STYLE_BANJI_COPY, "banji_print": STYLE_BANJI_PRINT,
}

# ── 基础排版工具 ───────────────────────────────────────────────────────────────

def set_run_font(run, east_asia: str, size_pt: float, *, bold: bool = False, color: str = BLACK, latin: str | None = None):
    """显式设置 run 的中西文字体、字号、字重、颜色；不依赖 Word 内置主题样式。"""
    latin_name = latin or FONT_LATIN
    run.font.name = latin_name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:ascii"), latin_name)
    rfonts.set(qn("w:hAnsi"), latin_name)
    rfonts.set(qn("w:eastAsia"), east_asia)
    rfonts.set(qn("w:cs"), latin_name)
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def add_text_run(paragraph, text: str, east_asia: str, size_pt: float, *, bold: bool = False, color: str = BLACK, latin: str | None = None):
    run = paragraph.add_run(text)
    set_run_font(run, east_asia, size_pt, bold=bold, color=color, latin=latin)
    if text != text.strip() or "  " in text:
        for t in run._element.findall(qn("w:t")):
            t.set(qn("xml:space"), "preserve")
    return run


def set_paragraph_rhythm(paragraph, *, first_line_chars: float = 0, line_pt: float = LINE_PT,
                         before_pt: float = 0, after_pt: float = 0,
                         left_indent_pt: float = 0, right_indent_pt: float = 0) -> None:
    """固定行距 + 段前段后 + 首行缩进（同时写 firstLineChars，保证东亚版式按 2 字符）。"""
    fmt = paragraph.paragraph_format
    fmt.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    fmt.line_spacing = Pt(line_pt)
    fmt.space_before = Pt(before_pt)
    fmt.space_after = Pt(after_pt)
    fmt.left_indent = Pt(left_indent_pt)
    fmt.right_indent = Pt(right_indent_pt)
    fmt.first_line_indent = Pt(BODY_PT * first_line_chars)
    ppr = paragraph._p.get_or_add_pPr()
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    ind.set(qn("w:firstLineChars"), str(int(round(first_line_chars * 100))))


def set_borders(paragraph, *, top: dict | None = None, bottom: dict | None = None) -> None:
    """替换段落边框。spec: {"size": int(1/8pt), "color": hex, "space": pt}。"""
    ppr = paragraph._p.get_or_add_pPr()
    old = ppr.find(qn("w:pBdr"))
    if old is not None:
        ppr.remove(old)
    if not top and not bottom:
        return
    pbdr = OxmlElement("w:pBdr")
    for edge, spec in (("top", top), ("bottom", bottom)):
        if not spec:
            continue
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(int(spec.get("size", 12))))
        el.set(qn("w:space"), str(int(spec.get("space", 1))))
        el.set(qn("w:color"), str(spec.get("color", BLACK)))
        pbdr.append(el)
    successors = (
        "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
        "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
        "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
        "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
        "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
    )
    ppr.insert_element_before(pbdr, *successors)


def configure_section(section) -> None:
    """A4 + 公文页边距（上37/下35/左28/右26 mm），版心 156×225mm。"""
    section.page_width = Mm(PAGE_WIDTH_MM)
    section.page_height = Mm(PAGE_HEIGHT_MM)
    section.top_margin = Mm(TOP_MARGIN_MM)
    section.bottom_margin = Mm(BOTTOM_MARGIN_MM)
    section.left_margin = Mm(LEFT_MARGIN_MM)
    section.right_margin = Mm(RIGHT_MARGIN_MM)
    section.header_distance = Mm(HEADER_DISTANCE_MM)
    section.footer_distance = Mm(FOOTER_DISTANCE_MM)
    section.gutter = Mm(0)


# ── 页码（4号半角宋体，— 1 —，单页码居右空一字、双页码居左空一字）──────────────────

def _clear_paragraph(paragraph) -> None:
    for child in list(paragraph._p):
        if child.tag != qn("w:pPr"):
            paragraph._p.remove(child)


def _add_page_field(paragraph, placeholder: str = "1") -> None:
    """在段落末尾追加 PAGE 域（begin/instrText/separate/占位结果/end）。"""
    def _field_run(kind: str | None = None, text: str | None = None):
        run = paragraph.add_run()
        set_run_font(run, FONT_PAGE, PAGE_PT, color=BLACK, latin=FONT_PAGE)
        if kind == "begin":
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), "begin")
            run._r.append(el)
        elif kind == "instr":
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text or " PAGE "
            run._r.append(el)
        elif kind == "separate":
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), "separate")
            run._r.append(el)
        elif kind == "end":
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), "end")
            run._r.append(el)
        elif text is not None:
            run.text = text
        return run

    _field_run("begin")
    _field_run("instr", " PAGE ")
    _field_run("separate")
    _field_run(text=placeholder)
    _field_run("end")


def _write_page_footer(footer, *, align, left_indent_pt: float = 0.0, right_indent_pt: float = 0.0) -> None:
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    _clear_paragraph(paragraph)
    paragraph.alignment = align
    fmt = paragraph.paragraph_format
    fmt.left_indent = Pt(left_indent_pt)
    fmt.right_indent = Pt(right_indent_pt)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.first_line_indent = Pt(0)
    add_text_run(paragraph, "— ", FONT_PAGE, PAGE_PT, latin=FONT_PAGE)
    _add_page_field(paragraph, "1")
    add_text_run(paragraph, " —", FONT_PAGE, PAGE_PT, latin=FONT_PAGE)


def add_page_numbers(doc, *, first_page_blank: bool = False) -> None:
    """启用奇偶页不同页码：奇数页（默认页脚）居右空一字，偶数页居左空一字。
    first_page_blank=True 用于信函格式：首页页脚留空、不显示页码。
    """
    doc.settings.odd_and_even_pages_header_footer = True
    section = doc.sections[0]
    if first_page_blank:
        section.different_first_page_header_footer = True
        first = section.first_page_footer
        first.is_linked_to_previous = False
        fp = first.paragraphs[0] if first.paragraphs else first.add_paragraph()
        _clear_paragraph(fp)
    _write_page_footer(section.footer, align=WD_ALIGN_PARAGRAPH.RIGHT, right_indent_pt=PAGE_PT)
    _write_page_footer(section.even_page_footer, align=WD_ALIGN_PARAGRAPH.LEFT, left_indent_pt=PAGE_PT)


# ── 样式与段落工厂（模板生成 / 格式转换共用）────────────────────────────────────

def add_gongwen_styles(doc) -> None:
    """建立公文语义样式（黑字、无主题蓝、固定行距），并设置 Normal。"""
    from docx.enum.style import WD_STYLE_TYPE

    normal = doc.styles["Normal"]
    normal.font.name = FONT_LATIN
    npr = normal.element.get_or_add_rPr()
    nrfonts = npr.get_or_add_rFonts()
    nrfonts.set(qn("w:ascii"), FONT_LATIN)
    nrfonts.set(qn("w:hAnsi"), FONT_LATIN)
    nrfonts.set(qn("w:eastAsia"), FONT_BODY)
    nrfonts.set(qn("w:cs"), FONT_LATIN)
    normal.font.size = Pt(BODY_PT)
    normal.font.color.rgb = RGBColor.from_string(BLACK)
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    normal.paragraph_format.line_spacing = Pt(LINE_PT)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)

    for style_id, name, font, size, bold, line_pt in _STYLE_DEFS:
        style = doc.styles.add_style(style_id, WD_STYLE_TYPE.PARAGRAPH)
        style.name = name
        style.base_style = doc.styles["Normal"]
        style.font.name = FONT_LATIN
        spr = style.element.get_or_add_rPr()
        srfonts = spr.get_or_add_rFonts()
        srfonts.set(qn("w:ascii"), FONT_LATIN)
        srfonts.set(qn("w:hAnsi"), FONT_LATIN)
        srfonts.set(qn("w:eastAsia"), font)
        srfonts.set(qn("w:cs"), FONT_LATIN)
        style.font.size = Pt(size)
        style.font.bold = bold
        style.font.color.rgb = RGBColor.from_string(BLACK)
        pf = style.paragraph_format
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(line_pt)
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)


def add_para(doc, text: str, role: str = "body", *, style: str | None = None,
             before_pt: float = 0.0, after_pt: float = 0.0,
             right_indent_chars: float = 0.0, left_indent_pt: float = 0.0,
             align: str | None = None, first_line_chars: float | None = None,
             line_pt: float | None = None, font: str | None = None,
             size: float | None = None, bold: bool = False, color: str | None = None):
    """按角色追加段落并显式设置字体/字号/缩进/行距；返回 python-docx Paragraph。"""
    def_font, def_size, def_align, def_first, def_line, def_color = ROLE_DEFAULTS[role]
    font = font or def_font
    size = def_size if size is None else size
    line = def_line if line_pt is None else line_pt
    first = def_first if first_line_chars is None else first_line_chars
    color = color or def_color
    paragraph = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    if text:
        add_text_run(paragraph, text, font, size, bold=bold, color=color)
    paragraph.alignment = ALIGN_MAP[align or def_align]
    set_paragraph_rhythm(paragraph, first_line_chars=first, line_pt=line, before_pt=before_pt,
                         after_pt=after_pt, left_indent_pt=left_indent_pt,
                         right_indent_pt=right_indent_chars * size)
    return paragraph


# ── 文本识别（转换脚本与审计脚本共用；均为启发式，不替代人工判断）──────────────────

CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,"六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100}

RE_H1 = re.compile(r"^[一二三四五六七八九十百]+、")
RE_H2 = re.compile(r"^（[一二三四五六七八九十百]+）")
RE_H3 = re.compile(r"^\d{1,2}\.(?!\d)")
RE_H4 = re.compile(r"^（\d{1,2}）")
RE_DATE_CN = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$")
RE_DATE_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
RE_PHONE_OR_OTHER = re.compile(r"^[\d\s\-—–]+$")
RE_ORG_SUFFIX = re.compile(
    r"(委员会|办公室|办公厅|政府|党委|党组|党支部|支部|机关|局|厅|部|委|院|校|公司|中心|集团|协会|学会|"
    r"联合会|事务所|研究所|研究院|处|科|室|站|队|馆|社|单位|大学|学院|学校|银行|医院|基金会)$"
)


def strip_ws(text: str) -> str:
    return re.sub(r"[\s\u3000]+", "", (text or "").strip())


def detect_heading_level(text: str) -> int | None:
    """识别规范层次序号：一、 → （一） → 1. → （1）。非规范写法返回 None（由审计另行提示）。"""
    t = (text or "").strip()
    if not t:
        return None
    if RE_H1.match(t):
        return 1
    if RE_H2.match(t):
        return 2
    if RE_H3.match(t):
        return 3
    if RE_H4.match(t):
        return 4
    return None


def cn_to_int(text: str) -> int | None:
    """中文数字（一 … 九十九）转整数；失败返回 None。"""
    s = (text or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    current = 0
    for ch in s:
        if ch in CN_DIGITS:
            current = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            total += (current or 1) * unit
            current = 0
        else:
            return None
    return total + current


def int_to_cn(num: int) -> str:
    """1–99 转中文数字（用于序号连续性提示）。"""
    digits = "零一二三四五六七八九"
    if num <= 0 or num >= 100:
        return str(num)
    if num < 10:
        return digits[num]
    tens, ones = divmod(num, 10)
    prefix = "" if tens == 1 else digits[tens]
    return prefix + "十" + (digits[ones] if ones else "")


def normalize_cn_date(text: str) -> str | None:
    """把 2026-5-7 / 2026.05.07 / 2026/05/07 / 2026年5月7日 统一为 2026年5月7日；无效返回 None。"""
    t = (text or "").strip()
    m = RE_DATE_CN.match(t) or RE_DATE_ISO.match(t)
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year}年{month}月{day}日"


def looks_like_issuer(text: str) -> bool:
    t = (text or "").strip()
    if not (2 <= len(t) <= 40):
        return False
    if re.search(r"[。！？；：，,;:]", t):
        return False
    if detect_heading_level(t) is not None:
        return False
    if t.startswith(("附件", "抄送", "印发", "主题词", "（", "(")):
        return False
    return bool(RE_ORG_SUFFIX.search(t))


def looks_like_recipient(text: str) -> bool:
    """判断是否为“主送机关：”行。排除“现将……通知如下：”等正文起首句与层次标题。"""
    t = (text or "").strip()
    if not (2 <= len(t.rstrip(":：")) <= 60):
        return False
    if not t.endswith(("：", ":")):
        return False
    body = t.rstrip(":：")
    if detect_heading_level(t) is not None:
        return False
    if re.search(r"[。！？；]", body):
        return False
    if re.search(r"(如下|通知如下|报告如下|批复如下|现就|现将|根据|为了|按照|经研究|特此|此致|专此)", body):
        return False
    if len(body) <= 8 and re.search(r"(同志们|各位|大家|领导|嘉宾|代表)", body):
        return True
    return True


# 供其它模块按需导入
__all__ = [name for name in dir() if not name.startswith("_")]

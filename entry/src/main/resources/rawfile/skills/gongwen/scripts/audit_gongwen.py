#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_gongwen.py — 公文 DOCX 格式与文本规范审查（结构回读 + 启发式规则）。

用法:
  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx
  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx --format json --strict
  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx --doc-type 报告

检查内容:
  1) 页面：A4、上下左右边距 37/35/28/26mm（±1mm）、页脚距边界；
  2) 版式：标题 2号小标宋居中黑字、正文 3号仿宋首行缩进2字固定行距28–30pt、
     一级黑体/二级楷体/三级四级仿宋、主送机关顶格全角冒号、附件说明缩进、
     落款右对齐、发文机关标志红色、发文字号红色分隔线、版记 4号仿宋；
  3) 页码：奇偶页不同、PAGE 域、— 1 — 形式、4号宋体、单页码居右/双页码居左；
  4) 文本启发式：占位符残留、层次序号格式/连续性/跳级、成文日期、文种规则
     （请示请批语/报告不得夹带请示/批复明确意见/函结束语）、中文半角标点、绝对化与口语化措辞。

边界: 不做 Word/LibreOffice 渲染与分页模拟；字体按 DOCX 中声明的中文字体名核对，不代表本机已安装；
      文种与措辞规则为启发式提示，需人工复核。字体为替代字体时降为警告；事实/政策合规不在本脚本范围。
退出码: 0 无错误；1 存在错误，或 --strict 下存在警告；2 参数/读取错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):  # Windows 重定向/管道下输出 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn

from gongwen_core import (
    RE_DATE_CN, RE_DATE_ISO, cn_to_int, detect_heading_level, int_to_cn, looks_like_issuer,
)

# ── 字体白名单 ─────────────────────────────────────────────────────────────────
TITLE_CANON = {s.lower() for s in ["方正小标宋简体", "方正小标宋_GBK", "小标宋", "FZXiaoBiaoSong-B05S", "方正小标宋_简体"]}
TITLE_FALLBACK = {s.lower() for s in ["宋体", "SimSun", "华文中宋", "STZhongsong", "思源宋体", "Source Han Serif SC", "Source Han Serif CN", "Noto Serif CJK SC", "Noto Serif SC", "方正书宋简体", "华文宋体", "STSong"]}
BODY_CANON = {s.lower() for s in ["仿宋", "仿宋_GB2312", "FangSong", "FangSong_GB2312", "华文仿宋", "STFangsong", "方正仿宋_GBK", "方正仿宋简体"]}
BODY_FALLBACK = {s.lower() for s in ["宋体", "SimSun", "思源宋体", "Source Han Serif SC", "Source Han Serif CN", "Noto Serif CJK SC", "方正书宋简体"]}
HEI_FONTS = {s.lower() for s in ["黑体", "SimHei", "思源黑体", "Source Han Sans SC", "Source Han Sans CN", "Noto Sans CJK SC", "方正黑体_GBK", "方正黑体简体"]}
KAI_FONTS = {s.lower() for s in ["楷体", "楷体_GB2312", "KaiTi", "KaiTi_GB2312", "华文楷体", "STKaiti", "方正楷体_GBK", "方正楷体简体"]}
PAGE_CANON = {s.lower() for s in ["宋体", "SimSun", "新宋体", "NSimSun", "方正书宋简体"]}
PAGE_FALLBACK = {s.lower() for s in ["仿宋", "仿宋_GB2312", "FangSong"]}

STYLE_ROLE = {
    "公文标题": "title", "发文机关标志": "flag", "版头元信息": "meta_header",
    "发文字号": "docnum", "签发人": "signatory", "函件发文字号": "letter_docnum",
    "主送机关": "recipient", "一级标题": "h1", "二级标题": "h2", "三级标题": "h3",
    "正文": "body", "附件说明": "attachment", "版记抄送": "banji_copy", "版记印发": "banji_print",
    "会议资料头": "meeting_head", "会议资料信息": "meeting_meta",
}
SKIP_FOR_SIG = {"banji_copy", "banji_print", "meta_header", "meta_center", "meeting_head", "meeting_meta"}
HEADING_ROLES = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}
LEVEL_NAMES = {1: "一级", 2: "二级", 3: "三级", 4: "四级"}

RE_DATE_LIKE = re.compile(r"^\d{4}\s*[年\-/.．]\s*\d{1,2}\s*[月\-/.．]\s*\d{1,2}\s*日?$")
RE_DATE_LOOSE = re.compile(r"^\d{4}年\d{1,2}月\d{1,2}日$")
RE_DATE_OVER = re.compile(r"^\d{4}年0\d月|月0\d日$")
RE_PLACEHOLDER = re.compile(r"\[待补充[^\]]*\]|【待补充[^】]*】|\[待填写[^\]]*\]|\{\{[^{}]+\}\}")
RE_ATTACH = re.compile(r"^附件\s*[：:]")


def _add(issues: list[dict], severity: str, code: str, location: str, message: str, suggestion: str = "") -> None:
    issues.append({"severity": severity, "code": code, "location": location, "message": message, "suggestion": suggestion})


# ── 读取有效格式（run → 段落样式 → 文档默认）────────────────────────────────────

def _style_chain(style):
    seen = set()
    while style is not None and id(style) not in seen:
        seen.add(id(style))
        yield style
        style = style.base_style


def _doc_default_rpr(doc):
    dd = doc.styles.element.find(qn("w:docDefaults"))
    if dd is None:
        return None
    rprd = dd.find(qn("w:rPrDefault"))
    if rprd is None:
        return None
    return rprd.find(qn("w:rPr"))


def _rfonts_east(rpr):
    if rpr is None:
        return None
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        return None
    return rf.get(qn("w:eastAsia")) or rf.get(qn("w:ascii"))


def effective_eastasia(run, paragraph, doc):
    rpr = run._r.rPr
    val = _rfonts_east(rpr)
    if val:
        return val
    for st in _style_chain(paragraph.style):
        val = _rfonts_east(st.element.find(qn("w:rPr")))
        if val:
            return val
    return _rfonts_east(_doc_default_rpr(doc))


def _rpr_size(rpr):
    if rpr is None:
        return None
    sz = rpr.find(qn("w:sz"))
    if sz is None:
        return None
    try:
        return float(sz.get(qn("w:val"))) / 2.0
    except (TypeError, ValueError):
        return None


def effective_size(run, paragraph, doc):
    val = _rpr_size(run._r.rPr)
    if val is not None:
        return val
    for st in _style_chain(paragraph.style):
        val = _rpr_size(st.element.find(qn("w:rPr")))
        if val is not None:
            return val
    return _rpr_size(_doc_default_rpr(doc))


def _rpr_color(rpr):
    if rpr is None:
        return None
    c = rpr.find(qn("w:color"))
    if c is None:
        return None
    theme = c.get(qn("w:themeColor"))
    if theme:
        return "theme:" + theme
    val = c.get(qn("w:val"))
    if val:
        return val.upper()
    return None


def effective_color(run, paragraph, doc):
    val = _rpr_color(run._r.rPr)
    if val:
        return val
    for st in _style_chain(paragraph.style):
        val = _rpr_color(st.element.find(qn("w:rPr")))
        if val:
            return val
    val = _rpr_color(_doc_default_rpr(doc))
    return val or "000000"


def effective_bold(run, paragraph):
    if run.bold is not None:
        return bool(run.bold)
    for st in _style_chain(paragraph.style):
        if st.font.bold is not None:
            return bool(st.font.bold)
    return False


def para_alignment(paragraph):
    if paragraph.alignment is not None:
        return paragraph.alignment
    for st in _style_chain(paragraph.style):
        if st.paragraph_format.alignment is not None:
            return st.paragraph_format.alignment
    return None


def para_line_pt(paragraph):
    pf = paragraph.paragraph_format
    rule, val = pf.line_spacing_rule, pf.line_spacing
    if rule is None:
        for st in _style_chain(paragraph.style):
            rule, val = st.paragraph_format.line_spacing_rule, st.paragraph_format.line_spacing
            if rule is not None:
                break
    if rule == WD_LINE_SPACING.EXACTLY and val is not None and hasattr(val, "pt"):
        return float(val.pt)
    return None


def para_first_line(paragraph):
    pf = paragraph.paragraph_format
    val = pf.first_line_indent
    chars = None
    ppr = paragraph._p.pPr
    ind = ppr.find(qn("w:ind")) if ppr is not None else None
    if ind is not None:
        chars = ind.get(qn("w:firstLineChars"))
    if val is None:
        for st in _style_chain(paragraph.style):
            val = st.paragraph_format.first_line_indent
            if val is not None:
                break
    return (float(val.pt) if val is not None else 0.0), chars


def para_right_indent(paragraph):
    pf = paragraph.paragraph_format
    val = pf.right_indent
    if val is None:
        for st in _style_chain(paragraph.style):
            val = st.paragraph_format.right_indent
            if val is not None:
                break
    return float(val.pt) if val is not None else 0.0


def _is_centered(info) -> bool:
    return info["align"] == WD_ALIGN_PARAGRAPH.CENTER


def _is_right(info) -> bool:
    return info["align"] == WD_ALIGN_PARAGRAPH.RIGHT


def _is_leftish(info) -> bool:
    return info["align"] in (None, WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY, WD_ALIGN_PARAGRAPH.DISTRIBUTE)


def iter_paragraph_infos(doc):
    infos: list[dict] = []
    for idx, p in enumerate(doc.paragraphs):
        text = (p.text or "").strip()
        if not text:
            continue
        runs = []
        for r in p.runs:
            if not r.text or not r.text.strip():
                continue
            runs.append({
                "text": r.text,
                "east": effective_eastasia(r, p, doc),
                "size": effective_size(r, p, doc),
                "color": effective_color(r, p, doc),
                "bold": effective_bold(r, p),
            })
        first_pt, first_chars = para_first_line(p)
        ppr = p._p.pPr
        pbdr = ppr.find(qn("w:pBdr")) if ppr is not None else None
        bottom_color = None
        if pbdr is not None:
            bottom = pbdr.find(qn("w:bottom"))
            if bottom is not None and (bottom.get(qn("w:val")) or "none") != "none":
                bottom_color = (bottom.get(qn("w:color")) or "").upper()
        sizes = [r["size"] for r in runs if r["size"] is not None]
        colors = [r["color"] for r in runs if r["color"]]
        infos.append({
            "index": idx, "text": text, "style": p.style.name if p.style is not None else "",
            "align": para_alignment(p), "line": para_line_pt(p), "first": first_pt, "first_chars": first_chars,
            "right_indent": para_right_indent(p), "left_indent": float(p.paragraph_format.left_indent.pt) if p.paragraph_format.left_indent is not None else 0.0, "runs": runs,
            "max_size": max(sizes) if sizes else None, "min_size": min(sizes) if sizes else None,
            "colors": colors, "is_red": any(c in ("C00000", "FF0000", "RED") for c in colors),
            "bottom_border_color": bottom_color,
            "numPr": bool(ppr is not None and ppr.find(qn("w:numPr")) is not None),
        })
    return infos


def looks_like_date_text(text: str) -> bool:
    return RE_DATE_LOOSE.match((text or "").strip()) is not None or RE_DATE_ISO.match((text or "").strip()) is not None or RE_DATE_LIKE.match((text or "").strip()) is not None


def assign_roles(infos: list[dict]):
    roles: list[str | None] = [None] * len(infos)
    attach_seen = False
    for i, info in enumerate(infos):
        st = info["style"]
        if st == "落款":
            roles[i] = "date" if looks_like_date_text(info["text"]) else "signature"
        elif st == "附件说明":
            # 首个附件说明带“附件：”，后续为多附件续行（与附件名称首字对齐，左缩进 5 字符）
            roles[i] = "attachment_cont" if attach_seen else "attachment"
            attach_seen = True
        elif st in STYLE_ROLE:
            roles[i] = STYLE_ROLE[st]

    # 标题：优先样式；否则取居中、约 22pt、非红色的段落
    if "title" not in roles:
        for i, info in enumerate(infos):
            if roles[i] is not None:
                continue
            if _is_centered(info) and info["max_size"] is not None and 20.0 <= info["max_size"] <= 24.5 and not info["is_red"]:
                roles[i] = "title"
                break
    if "title" not in roles:
        for i, info in enumerate(infos):
            if roles[i] is None and _is_centered(info) and info["max_size"] is not None and info["max_size"] >= 20 and not info["is_red"]:
                roles[i] = "title"
                break
    title_idx = roles.index("title") if "title" in roles else -1

    # 标题前：红色居中大字号 → 发文机关标志；其余居中 → 会议资料头/信息；左对齐短行 → 版头元信息
    for i, info in enumerate(infos):
        if i >= title_idx and title_idx >= 0:
            break
        if roles[i] is not None:
            continue
        if _is_centered(info) and info["is_red"] and info["max_size"] is not None and info["max_size"] >= 20:
            roles[i] = "flag"
        elif _is_centered(info):
            roles[i] = "meeting_head" if info["max_size"] is not None and info["max_size"] >= 15.5 else "meta_center"
        elif info["max_size"] is not None and info["max_size"] <= 14.5 and not info["is_red"]:
            roles[i] = "meta_header"
        else:
            roles[i] = "meta_header"

    # 落款：从后向前跳过版记/元信息，识别日期与其上方署名
    date_idx = sig_idx = None
    order = [i for i in range(title_idx + 1, len(infos)) if roles[i] not in SKIP_FOR_SIG]
    if order:
        last = order[-1]
        if looks_like_date_text(infos[last]["text"]):
            date_idx = last
            roles[last] = "date"
            prev = order[-2] if len(order) >= 2 else None
            if prev is not None and roles[prev] is None:
                t = infos[prev]["text"]
                if (looks_like_issuer(t) or _is_right(infos[prev])) and detect_heading_level(t) is None and not RE_ATTACH.match(t) and len(t) <= 40:
                    sig_idx = prev
                    roles[prev] = "signature"
        elif _is_right(infos[last]) and looks_like_issuer(infos[last]["text"]):
            sig_idx = last
            roles[last] = "signature"

    recipient_seen = False
    body_started = False
    for i, info in enumerate(infos):
        if i <= title_idx or roles[i] is not None:
            if roles[i] == "recipient":
                recipient_seen = True
            continue
        text = info["text"]
        if not recipient_seen and not body_started:
            if _is_centered(info) and (info["max_size"] is None or info["max_size"] <= 18.0) and not text.endswith(("：", ":")):
                roles[i] = "meta_center"
                continue
            if text.endswith(("：", ":")) and len(text) <= 80 and not _is_centered(info) and detect_heading_level(text) is None:
                roles[i] = "recipient"
                recipient_seen = True
                continue
            body_started = True
        lvl = detect_heading_level(text)
        if lvl is not None:
            roles[i] = f"h{lvl}"
        elif RE_ATTACH.match(text):
            roles[i] = "attachment"
        else:
            roles[i] = "body"
    return roles


# ── 字体 / 字号 / 颜色检查工具 ──────────────────────────────────────────────────

def classify_font(font: str | None, canon: set[str], fallback: set[str]) -> str:
    if not font:
        return "missing"
    f = font.strip().lower()
    if f in canon:
        return "ok"
    if f in fallback:
        return "fallback"
    return "bad"


def _distinct_fonts(info) -> list[str | None]:
    fonts: list[str | None] = []
    for r in info["runs"]:
        if r["east"] not in fonts:
            fonts.append(r["east"])
    return fonts or [None]


def _distinct_sizes(info) -> list[float | None]:
    sizes: list[float | None] = []
    for r in info["runs"]:
        s = round(r["size"], 2) if r["size"] is not None else None
        if s not in sizes:
            sizes.append(s)
    return sizes or [None]


def check_font(info, canon, fallback, code, label, expect, issues, loc, *, missing_sev="error", fallback_sev="warning", bad_sev="error"):
    for font in _distinct_fonts(info):
        cls = classify_font(font, canon, fallback)
        if cls == "ok":
            continue
        if cls == "missing":
            _add(issues, missing_sev, code, loc, f"{label}未显式设置中文字体（可能继承默认主题字体），应为{expect}", f"在 Word/WPS 中把{label}中文字体设为{expect}，并确认未使用主题字体")
        elif cls == "fallback":
            _add(issues, fallback_sev, code, loc, f"{label}使用替代字体“{font}”，规范优先{expect}；若本机缺少公文字体可接受为兜底", f"安装公文字体后改为{expect}，或在单位模板中明确替代字体")
        else:
            _add(issues, bad_sev, code, loc, f"{label}字体为“{font}”，应为{expect}", f"改为{expect}，不要使用等线/微软雅黑/Arial/Calibri 或主题字体作为公文主字体")


def check_size(info, target: float, tol: float, code, label, unit_desc: str, issues, loc, *, missing_sev="error", bad_sev="error"):
    for size in _distinct_sizes(info):
        if size is None:
            _add(issues, missing_sev, code, loc, f"{label}未显式设置字号，应为{unit_desc}（{target:g}pt）", f"把{label}字号设为{target:g}pt（{unit_desc}）")
        elif abs(size - target) > tol:
            _add(issues, bad_sev, code, loc, f"{label}字号为 {size:g}pt，应为{unit_desc}（{target:g}pt）", f"把{label}字号改为{target:g}pt（{unit_desc}）")


def check_black(info, code, label, issues, loc, *, sev="error"):
    for color in info["colors"]:
        if color.startswith("theme:") or color not in ("000000", "AUTO"):
            _add(issues, sev, code, loc, f"{label}使用非黑色（{color}）；公文正文/标题应为黑色", f"改用黑色（000000），不要使用主题色或蓝色标题")
            return


def check_indent2(info, code, label, issues, loc, *, sev="error"):
    chars_ok = str(info["first_chars"] or "").strip() == "200"
    pt_ok = 28.0 <= info["first"] <= 40.0
    if not (chars_ok or pt_ok):
        _add(issues, sev, code, loc, f"{label}首行缩进为 {info['first']:g}pt（firstLineChars={info['first_chars']}），应左空二字（2 字符，约 32pt）", "将段落首行缩进设为 2 字符（32pt 或 firstLineChars=200）")


def check_line(info, code, label, issues, loc, *, sev="error"):
    line = info["line"]
    if line is None:
        _add(issues, sev, code, loc, f"{label}行距不是固定值（当前非“固定值”行距），应为固定值 28–30 磅（默认 29 磅）", "段落 → 行距 → 固定值 29 磅（或 28–30 磅），以匹配每面 22 行")
    elif not (28.0 <= line <= 30.5):
        _add(issues, sev, code, loc, f"{label}行距为固定值 {line:g}pt，超出 28–30 磅基线", "改为固定值 29 磅（或 28–30 磅），确保每面约 22 行")


# ── 页面与页码 ────────────────────────────────────────────────────────────────

def audit_page(doc, issues) -> dict:
    sec = doc.sections[0]
    info = {
        "page_width_mm": round(sec.page_width.mm, 1), "page_height_mm": round(sec.page_height.mm, 1),
        "top_mm": round(sec.top_margin.mm, 1), "bottom_mm": round(sec.bottom_margin.mm, 1),
        "left_mm": round(sec.left_margin.mm, 1), "right_mm": round(sec.right_margin.mm, 1),
        "footer_distance_mm": round(sec.footer_distance.mm, 1),
        "sections": len(doc.sections),
    }
    loc = "页面设置"
    if abs(sec.page_width.mm - 210.0) > 1.0 or abs(sec.page_height.mm - 297.0) > 1.0:
        _add(issues, "error", "page_size", loc, f"纸张为 {info['page_width_mm']}×{info['page_height_mm']} mm，应为 A4（210×297 mm）", "页面设置 → 纸张 A4")
    for key, label, target in (("top_mm", "上白边（天头）", 37.0), ("bottom_mm", "下白边", 35.0), ("left_mm", "左白边（订口）", 28.0), ("right_mm", "右白边", 26.0)):
        if abs(info[key] - target) > 1.0:
            _add(issues, "error", "page_margin", loc, f"{label}为 {info[key]} mm，应为 {target:g} mm（±1mm）；版心应为 156×225 mm", f"页面设置 → 页边距：上37 / 下35 / 左28 / 右26 mm（公差 ±1mm）")
    if not (15.0 <= sec.footer_distance.mm <= 30.0):
        _add(issues, "warning", "page_footer_distance", loc, f"页脚距边界为 {info['footer_distance_mm']} mm；内置基线为 25 mm（页码上缘距版心下边缘约 7mm 的近似）", "将页脚距边界设为约 25mm，并在 Word/WPS 中目检页码位置")
    if len(doc.sections) > 1:
        _add(issues, "warning", "page_multi_section", loc, f"文档含 {len(doc.sections)} 节；本工具仅按第 1 节核验纸张/页边距，其余节请人工核对", "统一各节页面设置，或删除多余分节")
    return info


def _inspect_footer(footer, doc, alignment, label: str) -> dict:
    el = footer._element
    instr = " ".join((t.text or "") for t in el.iter(qn("w:instrText")))
    simple = " ".join((f.get(qn("w:instr")) or "") for f in el.iter(qn("w:fldSimple")))
    has_page = "PAGE" in (instr + " " + simple).upper()
    paras = footer.paragraphs
    text = "".join(p.text for p in paras).strip()
    runs = []
    for p in paras:
        for r in p.runs:
            if r.text and r.text.strip():
                runs.append({"text": r.text, "east": effective_eastasia(r, p, doc), "size": effective_size(r, p, doc), "color": effective_color(r, p, doc)})
    align = para_alignment(paras[0]) if paras else None
    return {"label": label, "has_page_field": has_page, "text": text, "runs": runs, "align": align, "alignment_expected": alignment}


def audit_footers(doc, issues) -> dict:
    odd_even = bool(doc.settings.odd_and_even_pages_header_footer)
    sec = doc.sections[0]
    result: dict = {"odd_even": odd_even, "first_page_different": bool(sec.different_first_page_header_footer)}

    def check_one(finfo, *, align_required: str, label: str):
        loc = f"页脚（{label}）"
        if not finfo["has_page_field"]:
            if any(ch.isdigit() for ch in finfo["text"]):
                _add(issues, "error", "footer_static_page", loc, f"检测到静态页码“{finfo['text']}”，未使用 PAGE 域，增页时不会自动更新", "插入域 → PAGE，并设置“— 1 —”格式；建议用内置模板重新生成")
            else:
                _add(issues, "error", "footer_missing_page_field", loc, f"未检测到 PAGE 域页码（当前页脚文本：{finfo['text']!r}）", "在页脚插入 PAGE 域，格式为“— 1 —”，4号宋体")
        else:
            if not re.search(r"—\s*[0-9]*\s*—", finfo["text"]):
                _add(issues, "warning", "footer_format", loc, f"页码文本为“{finfo['text']}”，应为“— 1 —”（数字左右各一条一字线）", "把页码设为“— ” + PAGE 域 + “ —”")
        # 对齐
        if align_required == "right":
            if finfo["align"] != WD_ALIGN_PARAGRAPH.RIGHT:
                _add(issues, "warning", "footer_align", loc, "单页码（奇数页）应居右空一字", "奇数页页脚右对齐并右缩进一字（14pt）")
        elif finfo["align"] not in (None, WD_ALIGN_PARAGRAPH.LEFT):
            _add(issues, "warning", "footer_align", loc, "双页码（偶数页）应居左空一字", "偶数页页脚左对齐并左缩进一字（14pt）")
        # 字体/字号：4号半角宋体
        fonts = []
        for r in finfo["runs"]:
            if r["east"] not in fonts:
                fonts.append(r["east"])
        for font in (fonts or [None]):
            cls = classify_font(font, PAGE_CANON, PAGE_FALLBACK)
            if cls == "ok":
                continue
            if cls == "missing":
                _add(issues, "warning", "footer_font", loc, "页码未显式设置中文字体，建议 4号半角宋体", "页码字体设为宋体、14pt")
            elif cls == "fallback":
                _add(issues, "warning", "footer_font", loc, f"页码字体为“{font}”，建议 4号半角宋体", "页码字体设为宋体、14pt")
            else:
                _add(issues, "warning", "footer_font", loc, f"页码字体为“{font}”，建议 4号半角宋体", "页码字体设为宋体、14pt")
        for r in finfo["runs"]:
            if r["size"] is None or abs(r["size"] - 14.0) > 0.6:
                _add(issues, "warning", "footer_size", loc, f"页码字号为 {r['size'] if r['size'] is not None else '未设置'}pt，应为四号（14pt）", "页码字号设为 14pt")
                break

    if odd_even:
        odd = _inspect_footer(sec.footer, doc, "right", "奇数页")
        even = _inspect_footer(sec.even_page_footer, doc, "left", "偶数页")
        check_one(odd, align_required="right", label="奇数页")
        check_one(even, align_required="left", label="偶数页")
        result["odd"] = odd
        result["even"] = even
    else:
        _add(issues, "warning", "footer_even_odd", "页面设置", "未启用“奇偶页不同”页眉页脚；GB/T 9704 页码要求单页码居右空一字、双页码居左空一字", "页面设置 → 版式 → 勾选“奇偶页不同”，并分别设置奇/偶页页脚")
        odd = _inspect_footer(sec.footer, doc, "right", "默认（奇数页）")
        check_one(odd, align_required="right", label="默认（奇数页）")
        result["odd"] = odd

    if sec.different_first_page_header_footer:
        first = _inspect_footer(sec.first_page_footer, doc, None, "首页")
        result["first"] = first
        if first["has_page_field"]:
            pass
        else:
            _add(issues, "info", "footer_first_blank", "页脚（首页）", "首页不显示页码（信函格式允许；普通公文首页应显示页码，请按文种确认）", "非信函格式请取消“首页不同”或为首页设置页码")
    return result


# ── 段落角色检查 ───────────────────────────────────────────────────────────────

def _loc(i: int, info: dict, role_label: str) -> str:
    snippet = info["text"]
    if len(snippet) > 18:
        snippet = snippet[:18] + "…"
    return f"段落 {i + 1}（{role_label}：“{snippet}”）"


def audit_roles(infos, roles, issues) -> None:
    for i, (info, role) in enumerate(zip(infos, roles)):
        if role is None:
            continue
        if role == "title":
            loc = _loc(i, info, "标题")
            if not _is_centered(info):
                _add(issues, "error", "title_align", loc, "标题未居中", "标题段落设为居中对齐")
            check_font(info, TITLE_CANON, TITLE_FALLBACK, "title_font", "标题", "2号小标宋（方正小标宋简体/方正小标宋_GBK）", issues, loc)
            check_size(info, 22.0, 0.6, "title_size", "标题", "二号", issues, loc)
            check_black(info, "title_color", "标题", issues, loc)
            if info["first"] > 2.0:
                _add(issues, "warning", "title_indent", loc, f"标题设置了首行缩进 {info['first']:g}pt；居中标题不应缩进", "取消标题首行缩进")
            if info["line"] is not None and not (28.0 <= info["line"] <= 38.0):
                _add(issues, "warning", "title_spacing", loc, f"标题固定行距 {info['line']:g}pt，多行标题建议 28–36pt 保持行距协调", "标题行距设为固定值 34pt 左右")
        elif role == "flag":
            loc = _loc(i, info, "发文机关标志")
            if not _is_centered(info):
                _add(issues, "error", "flag_align", loc, "发文机关标志未居中", "发文机关标志居中排布")
            check_font(info, TITLE_CANON, TITLE_FALLBACK, "flag_font", "发文机关标志", "小标宋体（方正小标宋简体/方正小标宋_GBK）", issues, loc)
            if info["max_size"] is None or info["max_size"] < 22.0 or info["max_size"] > 40.0:
                _add(issues, "error", "flag_size", loc, f"发文机关标志字号为 {info['max_size']}pt，应不小于二号（22pt）且不超过 40pt（推荐 28pt 左右，字号由发文机关酌定）", "发文机关标志字号设为 28pt 左右（或按上级机关规范）")
            if not all(c in ("C00000", "FF0000", "C00000", "EE0000", "RED") for c in (info["colors"] or ["000000"])):
                _add(issues, "error", "flag_color", loc, f"发文机关标志颜色为 {info['colors']}，应为红色", "发文机关标志使用红色（推荐 C00000）")
        elif role == "meta_header":
            loc = _loc(i, info, "版头元信息")
            if not _is_leftish(info):
                _add(issues, "warning", "meta_header_align", loc, "版头元信息（份号/密级和保密期限/紧急程度）应顶格编排在版心左上角", "左对齐、顶格（零缩进）")
            cls = [classify_font(f, HEI_FONTS, set()) for f in _distinct_fonts(info)]
            if any(c == "bad" for c in cls):
                _add(issues, "warning", "meta_header_font", loc, f"版头元信息字体为 {_distinct_fonts(info)}，建议 3 号黑体", "份号用 3 号数字，密级和保密期限、紧急程度用 3 号黑体")
            check_size(info, 16.0, 0.6, "meta_header_size", "版头元信息", "三号", issues, loc, missing_sev="warning", bad_sev="warning")
        elif role == "docnum":
            loc = _loc(i, info, "发文字号")
            has_sign = "签发人" in info["text"]
            if has_sign:
                if _is_centered(info) or _is_right(info):
                    _add(issues, "error", "docnum_align", loc, "上行文标注签发人时，发文字号应居左空一字、与签发人同行（签发人居右空一字）", "发文字号左空一字、签发人右空一字排在同一行")
            elif not _is_centered(info):
                _add(issues, "warning", "docnum_align", loc, "未标注签发人的发文字号宜居中编排", "发文字号段落设为居中（上行文在 Word/WPS 中补签发人后改为左空一字）")
            fonts = _distinct_fonts(info)
            bad = [f for f in fonts if classify_font(f, BODY_CANON | KAI_FONTS, BODY_FALLBACK) in ("bad", "missing")]
            if bad:
                _add(issues, "error", "docnum_font", loc, f"发文字号字体为 {fonts}，应为 3 号仿宋（签发人姓名可为楷体）", "发文字号用 3 号仿宋，签发人姓名用 3 号楷体")
            check_size(info, 16.0, 0.6, "docnum_size", "发文字号", "三号", issues, loc)
            if info["bottom_border_color"] not in ("C00000", "FF0000", "EE0000", "RED"):
                _add(issues, "error", "docnum_separator", loc, "发文字号下未检测到红色分隔线（应为发文字号之下 4mm、与版心等宽的红色细线）", "在发文字号段落下方加红色分隔线（推荐 1.5pt，颜色 C00000），或使用内置模板重新生成")
        elif role == "signatory":
            loc = _loc(i, info, "签发人")
            _add(issues, "warning", "signatory_alone", loc, "签发人单独占一行；上行文签发人应与发文字号同行，居右空一字", "使用 fill_template.py 填写“签发人”会自动并入发文字号同行（签发人三字仿宋、姓名楷体）")
        elif role == "letter_docnum":
            loc = _loc(i, info, "发文字号")
            if not _is_right(info):
                _add(issues, "warning", "docnum_align", loc, "函件发文字号宜居右空一字编排在红色双线下方", "右对齐并右缩进一字")
            check_font(info, BODY_CANON, BODY_FALLBACK, "docnum_font", "发文字号", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "docnum_size", "发文字号", "三号", issues, loc)
            check_black(info, "body_color", "发文字号", issues, loc)
        elif role == "recipient":
            loc = _loc(i, info, "主送机关")
            if not _is_leftish(info):
                _add(issues, "error", "recipient_align", loc, "主送机关应居左顶格编排", "左对齐、零缩进")
            check_font(info, BODY_CANON, BODY_FALLBACK, "recipient_font", "主送机关", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "recipient_size", "主送机关", "三号", issues, loc)
            check_black(info, "body_color", "主送机关", issues, loc)
            if info["first"] > 2.0:
                _add(issues, "error", "recipient_indent", loc, f"主送机关首行缩进 {info['first']:g}pt，应顶格编排", "取消首行缩进，居左顶格；回行仍顶格")
            if info["text"].endswith(":"):
                _add(issues, "warning", "recipient_colon", loc, "主送机关末尾使用了半角冒号，应为全角冒号“：”", "改为全角冒号")
            elif not info["text"].endswith("："):
                _add(issues, "warning", "recipient_colon", loc, "主送机关末尾应以全角冒号“：”结尾", "在最后一个机关名称后加全角冒号")
            if info["line"] is not None and not (28.0 <= info["line"] <= 30.5):
                _add(issues, "warning", "recipient_spacing", loc, f"主送机关行距 {info['line']:g}pt，建议与正文一致（固定值 29pt）", "行距设为固定值 29pt")
        elif role in ("h1", "h2", "h3", "h4"):
            level = HEADING_ROLES[role]
            labels = {1: "一级标题", 2: "二级标题", 3: "三级标题", 4: "四级标题"}
            loc = _loc(i, info, labels[level])
            if _is_centered(info) or _is_right(info):
                _add(issues, "error", "heading_align", loc, f"{labels[level]}应左空二字、回行顶格，不应居中/居右", "左对齐（或两端对齐）并设置首行缩进 2 字符")
            if level == 1:
                check_font(info, HEI_FONTS, set(), "heading_font", "一级标题", "3号黑体", issues, loc)
            elif level == 2:
                check_font(info, KAI_FONTS, set(), "heading_font", "二级标题", "3号楷体", issues, loc)
            else:
                check_font(info, BODY_CANON, BODY_FALLBACK, "heading_font", f"{labels[level]}", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "heading_size", labels[level], "三号", issues, loc)
            check_indent2(info, "heading_indent", labels[level], issues, loc)
            check_line(info, "heading_spacing", labels[level], issues, loc)
            check_black(info, "heading_color", labels[level], issues, loc)
        elif role == "body":
            loc = _loc(i, info, "正文")
            if not _is_leftish(info):
                _add(issues, "error", "body_align", loc, "正文段落应两端对齐或左对齐，不应居中/居右", "正文段落设为两端对齐（或左对齐）")
            check_font(info, BODY_CANON, BODY_FALLBACK, "body_font", "正文", "3号仿宋（仿宋_GB2312/仿宋）", issues, loc)
            check_size(info, 16.0, 0.6, "body_size", "正文", "三号", issues, loc)
            check_indent2(info, "body_indent", "正文", issues, loc)
            check_line(info, "body_spacing", "正文", issues, loc)
            check_black(info, "body_color", "正文", issues, loc)
        elif role == "attachment":
            loc = _loc(i, info, "附件说明")
            if not _is_leftish(info):
                _add(issues, "error", "attachment_align", loc, "附件说明应左对齐（左空二字）", "左对齐并设置首行缩进 2 字符")
            check_font(info, BODY_CANON, BODY_FALLBACK, "attachment_font", "附件说明", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "attachment_size", "附件说明", "三号", issues, loc)
            check_indent2(info, "attachment_indent", "附件说明", issues, loc)
            check_black(info, "body_color", "附件说明", issues, loc)
            if "：" not in info["text"][:8]:
                _add(issues, "warning", "attachment_format", loc, "附件说明应为“附件：”加全角冒号和附件名称（多个附件用“1.”编号）", "改为“附件：1. XXX”等格式；附件名称后不加标点")
            if info["text"].rstrip().endswith(("。", ".", "；", ";")):
                _add(issues, "warning", "attachment_format", loc, "附件名称后不加标点符号", "删除附件名称末尾句号/分号")
        elif role == "attachment_cont":
            loc = _loc(i, info, "附件说明续行")
            if not _is_leftish(info):
                _add(issues, "error", "attachment_align", loc, "附件说明续行应左对齐", "左对齐，续行与上一行附件名称首字对齐（左缩进约 5 字符）")
            check_font(info, BODY_CANON, BODY_FALLBACK, "attachment_font", "附件说明续行", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "attachment_size", "附件说明续行", "三号", issues, loc)
            check_black(info, "body_color", "附件说明续行", issues, loc)
            if not (64.0 <= info["left_indent"] <= 96.0) or info["first"] > 2.0:
                _add(issues, "warning", "attachment_indent", loc, f"附件说明续行左缩进 {info['left_indent']:g}pt、首行缩进 {info['first']:g}pt，应与附件名称首字对齐（约左缩进 80pt、首行 0）", "续行左缩进 5 字符（80pt），或使用 fill_template.py 自动对齐")
        elif role == "signature":
            loc = _loc(i, info, "发文机关署名")
            if not _is_right(info):
                _add(issues, "error", "signature_align", loc, "发文机关署名应右对齐（右空二字）", "右对齐并右缩进 2 字符")
            check_font(info, BODY_CANON, BODY_FALLBACK, "signature_font", "发文机关署名", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "signature_size", "发文机关署名", "三号", issues, loc)
            check_black(info, "body_color", "发文机关署名", issues, loc)
            if not (8.0 <= info["right_indent"] <= 90.0):
                _add(issues, "warning", "signature_indent", loc, f"发文机关署名右缩进 {info['right_indent']:g}pt，建议右空二字（32pt）", "右缩进 2 字符（32pt）；盖章件按印章位置调整")
        elif role == "date":
            loc = _loc(i, info, "成文日期")
            if not _is_right(info):
                _add(issues, "error", "date_align", loc, "成文日期应右对齐（一般右空四字）", "右对齐并右缩进 4 字符（64pt）")
            check_font(info, BODY_CANON, BODY_FALLBACK, "date_font", "成文日期", "3号仿宋", issues, loc)
            check_size(info, 16.0, 0.6, "date_size", "成文日期", "三号", issues, loc)
            check_black(info, "body_color", "成文日期", issues, loc)
            if not (8.0 <= info["right_indent"] <= 90.0):
                _add(issues, "warning", "date_indent", loc, f"成文日期右缩进 {info['right_indent']:g}pt，建议右空四字（64pt）", "右缩进 4 字符（64pt），或按印章位置调整")
        elif role == "meeting_head":
            loc = _loc(i, info, "会议名称")
            if not _is_centered(info):
                _add(issues, "warning", "meta_align", loc, "会议名称宜居中编排", "设为居中")
            check_size(info, 16.0, 0.8, "meta_size", "会议名称", "三号", issues, loc, missing_sev="warning", bad_sev="warning")
        elif role == "meta_center":
            loc = _loc(i, info, "会议信息")
            if not _is_centered(info):
                _add(issues, "warning", "meta_align", loc, "会议名称/讲话人/日期等信息宜居中编排", "设为居中")
            if info["max_size"] is None or not (13.5 <= info["max_size"] <= 16.5):
                _add(issues, "warning", "meta_size", loc, f"会议信息字号为 {info['max_size']}pt，建议四号（14pt）或三号（16pt）", "讲话人/日期用 14pt，会议名称用 16pt")
        elif role in ("banji_copy", "banji_print"):
            loc = _loc(i, info, "版记抄送" if role == "banji_copy" else "版记印发机关/日期")
            check_font(info, BODY_CANON, BODY_FALLBACK, "banji_font", "版记", "4号仿宋", issues, loc)
            check_size(info, 14.0, 0.6, "banji_size", "版记", "四号", issues, loc)
            check_black(info, "body_color", "版记", issues, loc)
            if role == "banji_copy":
                if not info["text"].startswith("抄送："):
                    _add(issues, "warning", "banji_copy_format", loc, "抄送行应以“抄送：”开头、全角冒号", "改为“抄送：机关名称。”")
                if not info["text"].rstrip().endswith("。"):
                    _add(issues, "warning", "banji_copy_period", loc, "最后一个抄送机关名称后应标句号", "在抄送机关末尾加“。”")
            else:
                if "印发" not in info["text"]:
                    _add(issues, "warning", "banji_print_format", loc, "印发行应由印发机关（左空一字）和“日期印发”（右空一字）组成", "使用“印发机关\t日期印发”并右对齐日期")
        if info["numPr"]:
            _add(issues, "warning", "auto_numbering", _loc(i, info, role), "检测到 Word 自动编号/项目符号；公文层次序号建议作为正文文本生成，避免编号错位", "把层次序号改为正文文本（一、/（一）/1./（1）），清除自动编号")


# ── 文本启发式规则 ─────────────────────────────────────────────────────────────

def detect_doc_type(title: str, specified: str | None = None) -> str | None:
    if specified and specified != "auto":
        return specified
    t = (title or "").strip().rstrip("。；，.;,")
    keywords = ["调研报告", "整改报告", "工作报告", "会议通知", "邀请函", "实施方案", "工作方案", "工作总结", "讲话稿",
                "请示", "报告", "批复", "通知", "通报", "决定", "意见", "函", "纪要", "命令", "令", "公告", "通告",
                "议案", "决议", "公报", "方案", "总结", "讲话", "制度", "办法", "细则"]
    for kw in sorted(keywords, key=len, reverse=True):
        if t.endswith(kw):
            return kw
    for kw in sorted(keywords, key=len, reverse=True):
        if kw in t:
            return kw
    return None


def audit_text(infos, roles, doc_type: str | None, issues) -> dict:
    stats = {"placeholders": 0, "halfwidth_punct": 0}
    title_info = next((inf for inf, r in zip(infos, roles) if r == "title"), None)
    title = title_info["text"] if title_info else ""
    full_text = "\n".join(inf["text"] for inf in infos)
    body_text = "\n".join(inf["text"] for inf, r in zip(infos, roles) if r not in ("title", "flag", "meta_header", "meeting_head", "meeting_meta"))

    # 1) 占位符残留
    seen: set[str] = set()
    for i, (info, role) in enumerate(zip(infos, roles)):
        for m in RE_PLACEHOLDER.finditer(info["text"]):
            token = m.group(0)
            if token in seen:
                continue
            seen.add(token)
            loc = _loc(i, info, role or "正文")
            if token.startswith("{{"):
                _add(issues, "error", "v1_template_brace", loc, f"仍有未替换的模板占位符 {token}", "用 fill_template.py 填充数据，或手动替换该占位符")
            else:
                _add(issues, "warning", "v1_placeholder", loc, f"仍有待补充字段 {token}", "补齐事实后再交付；无法确认的信息在“需确认事项”中列明")
    stats["placeholders"] = len(seen)

    # 2) 标题文本规则
    if title_info is not None:
        if re.search(r"关于有关", title):
            _add(issues, "warning", "title_about_about", _loc(title_info["index"], title_info, "标题"), "标题出现“关于有关……”叠用，表意空泛", "改为“关于……的通知”等，明确事由")
        if title.rstrip().endswith(("。", "；", "，", ".", ";", ",")):
            _add(issues, "warning", "title_period", _loc(title_info["index"], title_info, "标题"), "公文标题末尾一般不加标点符号", "删除标题末尾句号/逗号等")
        if len(title) > 60:
            _add(issues, "warning", "title_length", _loc(title_info["index"], title_info, "标题"), f"标题较长（{len(title)} 字）；多行回行时请按梯形或菱形排布并检查词意完整", "精简标题，或在 Word/WPS 中手动换行排成梯形/菱形")

    # 3) 文种规则（启发式）
    if doc_type == "请示":
        if not any(k in full_text for k in ("请批示", "请批复", "请指示", "请予批准", "请审批", "请予批复", "妥否", "当否", "请予支持")):
            _add(issues, "warning", "doc_type_please", "文种规则（请示）", "未检测到明确请批语；请示应在结尾提出请批事项（如“妥否，请批示。”）", "补充请批语，并确认一文一事、请示事项具体可行")
    elif doc_type == "报告":
        m = re.search(r"(妥否[，,]?请批示|请批示|请批复|请予批准|请审批|请予批复)", body_text)
        if m:
            _add(issues, "warning", "doc_type_report_request", "文种规则（报告）", f"报告中发现请批语“{m.group(1)}”；报告不得夹带需要上级批复的请示事项", "删除请批语；确需上级批准的事项请改用请示（一文一事）")
    elif doc_type == "批复":
        if not any(k in body_text for k in ("批复如下", "现批复", "同意", "不同意", "原则同意")):
            _add(issues, "warning", "doc_type_reply", "文种规则（批复）", "未检测到明确批复意见（同意/不同意/原则同意）", "开头引用来文，明确同意、不同意或附条件同意及工作要求")
    elif doc_type == "函":
        if not any(k in body_text for k in ("专此函达", "特此函告", "特此函复", "请予函复", "请予批复", "盼复", "此复", "请予支持", "请予协助", "请予办理", "特此函询", "请予回复", "即请函复")):
            _add(issues, "warning", "doc_type_letter_ending", "文种规则（函）", "函未见明确结束语（如“专此函达。”“特此函告。”“请予函复。”）", "根据事项补充得体结束语；函的语气应平和商洽，不用命令式表述")

    # 4) 主送机关与日期
    has_recipient = "recipient" in roles
    if not has_recipient:
        _add(issues, "info", "no_recipient", "结构", "未识别到主送机关（决定、公告、通告、纪要等可无；通知/报告/请示/函请核对）", "如属应写主送机关的文种，在标题下空一行顶格补全并以全角冒号结尾")
    date_infos = [(i, inf) for i, (inf, r) in enumerate(zip(infos, roles)) if r == "date"]
    if date_infos:
        i, dinf = date_infos[0]
        text = dinf["text"]
        loc = _loc(i, dinf, "成文日期")
        if RE_DATE_LOOSE.match(text) and not RE_DATE_OVER.search(text):
            pass
        elif RE_DATE_OVER.search(text):
            _add(issues, "warning", "date_format", loc, f"成文日期“{text}”月/日使用了前导零；月、日不编虚位", "改为阿拉伯数字全年月日且不补零，如 2026年5月7日")
        elif re.search(r"\d{4}[-/.．]\d{1,2}[-/.．]\d{1,2}", text):
            _add(issues, "warning", "date_format", loc, f"成文日期“{text}”未使用中文年月日", "改为“2026年5月27日”格式：用阿拉伯数字将年、月、日标全，年份标全称，月、日不编虚位")
        else:
            _add(issues, "warning", "date_format", loc, f"成文日期“{text}”格式异常", "写成“2026年5月27日”：阿拉伯数字、全年份、月日不补零")
    else:
        has_sig = "signature" in roles or "banji_print" in roles
        if has_sig:
            _add(issues, "warning", "date_missing", "结构", "存在发文机关署名/版记但未识别到成文日期", "在发文机关署名下一行右空四字添写成文日期（阿拉伯数字全年月日、不补零）")
        else:
            _add(issues, "info", "no_date", "结构", "未识别到成文日期（会议材料/讲话稿等可无；正式公文请核对）", "正式公文应在署名下方标注成文日期")

    # 5) 层次序号：格式、连续性、跳级
    last: list[int | None] = [None, None, None, None]
    suspicious = [
        (r"^[０-９]+[、.．]", "使用了全角数字序号", "改为半角阿拉伯数字：1.（三级）或 （1）（四级）"),
        (r"^\d{1,2}、", "三级层次使用了“1、”式顿号", "三级序号规范写法为“1.”（阿拉伯数字加下圆点）"),
        (r"^\d{1,2}．", "三级层次使用了全角句点“．”", "三级序号规范写法为“1.”（半角下圆点）"),
        (r"^[IVXLC]+[.、．]", "使用了罗马数字层次序号", "不得使用罗马数字；依次用 一、/（一）/1./（1）"),
        (r"^[（(][IVXLC]+[）)]", "使用了罗马数字层次序号", "不得使用罗马数字；依次用 一、/（一）/1./（1）"),
        (r"^[一二三四五六七八九十百]+[.．]", "一级层次使用了“一.”式句点", "一级层次规范写法为“一、”（中文数字加顿号）"),
        (r"^\([一二三四五六七八九十百\d]+\)", "层次序号使用了半角圆括号", "层次序号应使用全角括号：（一）/（1）"),
        (r"^[•·▪■◆●○◦*\-–—]\s*", "正文使用了项目符号或短横线列表", "正式公文正文改用层次序号（一、/（一）/1./（1）），不用项目符号"),
    ]
    for i, (info, role) in enumerate(zip(infos, roles)):
        if role in ("title", "flag", "meta_header", "docnum", "signatory", "letter_docnum", "recipient", "signature", "date", "banji_copy", "banji_print", "meeting_head", "meeting_meta"):
            continue
        text = info["text"]
        if role in HEADING_ROLES:
            level = HEADING_ROLES[role]
            m_num = None
            if level == 1:
                mm = re.match(r"^([一二三四五六七八九十百]+)、", text)
                m_num = cn_to_int(mm.group(1)) if mm else None
            elif level == 2:
                mm = re.match(r"^（([一二三四五六七八九十百]+)）", text)
                m_num = cn_to_int(mm.group(1)) if mm else None
            elif level == 3:
                mm = re.match(r"^(\d{1,2})\.(?!\d)", text)
                m_num = int(mm.group(1)) if mm else None
            elif level == 4:
                mm = re.match(r"^（(\d{1,2})）", text)
                m_num = int(mm.group(1)) if mm else None
            if m_num is None:
                continue
            loc = _loc(i, info, f"{LEVEL_NAMES[level]}层次")
            def fmt(lv: int, n: int) -> str:
                if lv == 1:
                    return f"{int_to_cn(n)}、"
                if lv == 2:
                    return f"（{int_to_cn(n)}）"
                if lv == 3:
                    return f"{n}."
                return f"（{n}）"
            if level >= 2 and last[level - 2] is None:
                _add(issues, "warning", "numbering_skip", loc, f"层次跳级：出现{LEVEL_NAMES[level]}序号“{fmt(level, m_num)}”，但此前未出现{LEVEL_NAMES[level - 1]}层次序号", f"按 一、→（一）→1.→（1）逐级展开，不跳级")
            prev = last[level - 1]
            expected = 1 if prev is None else prev + 1
            if m_num != expected:
                if prev is None:
                    _add(issues, "warning", "numbering_sequence", loc, f"首个{LEVEL_NAMES[level]}标题序号为“{fmt(level, m_num)}”，应从“{fmt(level, 1)}”开始", "从 1/一/（一） 重新连续编号")
                else:
                    _add(issues, "warning", "numbering_sequence", loc, f"{LEVEL_NAMES[level]}标题序号不连续：上一条为“{fmt(level, prev)}”，本条为“{fmt(level, m_num)}”，应为“{fmt(level, expected)}”", "按顺序连续编号，不要跳号或重复")
            last[level - 1] = m_num
            for j in range(level, 4):
                last[j] = None
            continue
        # 非规范可疑写法（仅正文/未识别为标题的段落）
        for pattern, what, fix in suspicious:
            if re.match(pattern, text):
                _add(issues, "warning", "numbering_format", _loc(i, info, role or "正文"), f"层次序号不规范：{what}（“{text[:16]}…”）", fix)
                break

    # 6) 中文半角标点（启发式）
    halfwidth_examples: list[str] = []
    paren_examples: list[str] = []
    period_examples: list[str] = []
    for i, (info, role) in enumerate(zip(infos, roles)):
        text = info["text"]
        if re.search(r"(?<=[\u4e00-\u9fff])[,;:](?=[\u4e00-\u9fff])", text):
            mm = re.search(r"(?<=[\u4e00-\u9fff])[,;:](?=[\u4e00-\u9fff])", text)
            halfwidth_examples.append(f"段落 {i + 1}“{text[max(0, mm.start() - 4):mm.end() + 4]}…”")
        if re.search(r"\([^()]*[\u4e00-\u9fff][^()]*\)", text):
            mm = re.search(r"\([^()]*[\u4e00-\u9fff][^()]*\)", text)
            paren_examples.append(f"段落 {i + 1}“{mm.group(0)[:16]}”")
        if re.search(r"[\u4e00-\u9fff]\.(?=\s|$)", text):
            period_examples.append(f"段落 {i + 1}“{text[-14:]}”")
    stats["halfwidth_punct"] = len(halfwidth_examples) + len(paren_examples) + len(period_examples)
    if halfwidth_examples:
        _add(issues, "warning", "punctuation_halfwidth", halfwidth_examples[0].split("“")[0].strip(), f"中文正文使用了半角逗号/分号/冒号（共 {len(halfwidth_examples)} 处），应改为全角“，；：”；例：{'；'.join(halfwidth_examples[:3])}", "中文句子使用中文全角标点；数字、文号、网址内部符号保持半角")
    if paren_examples:
        _add(issues, "warning", "punctuation_parentheses", paren_examples[0].split("“")[0].strip(), f"中文内容使用了半角括号（共 {len(paren_examples)} 处），建议改用全角“（）”；例：{'；'.join(paren_examples[:3])}", "括号内为中文时改用全角括号")
    if period_examples:
        _add(issues, "warning", "punctuation_period", period_examples[0].split("“")[0].strip(), f"中文句子以半角句点结尾（共 {len(period_examples)} 处），应改为全角句号“。”；例：{'；'.join(period_examples[:3])}", "中文句末改用全角句号；小数、版本号、文件名扩展名保持半角")

    # 7) 措辞（启发式）
    absolute_words = ["史无前例", "全面领先", "极大成功", "空前", "完美", "一定能", "百分之百保证", "最先进", "世界一流", "遥遥领先", "颠覆性", "零缺陷", "万无一失"]
    colloquial_words = ["搞一下", "尽快弄完", "大家注意", "搞定", "弄好", "咋", "差不多", "随便", "挺好的"]
    abs_hits = [w for w in absolute_words if w in full_text]
    if abs_hits:
        _add(issues, "warning", "wording_absolute", "措辞（启发式）", f"发现绝对化或缺乏事实支撑的表述：{'、'.join(abs_hits)}；请核对是否有数据/依据支撑", "改为可核验的事实、数据或克制表述")
    col_hits = [w for w in colloquial_words if w in full_text]
    if col_hits:
        _add(issues, "warning", "wording_colloquial", "措辞（启发式）", f"发现口语化表述：{'、'.join(col_hits)}", "改为庄重、准确、可执行的机关语体")

    return stats


def audit_document(doc, source_name: str, doc_type_arg: str | None = None) -> dict:
    issues: list[dict] = []
    page = audit_page(doc, issues)
    footers = audit_footers(doc, issues)
    infos = iter_paragraph_infos(doc)
    roles = assign_roles(infos)
    audit_roles(infos, roles, issues)
    title_info = next((inf for inf, r in zip(infos, roles) if r == "title"), None)
    title = title_info["text"] if title_info else ""
    if title_info is None:
        _add(issues, "error", "title_missing", "标题", "未识别到标题：需为居中、二号（22pt）左右、黑色的段落；请检查字体/字号/对齐或使用内置模板", "将标题设为二号小标宋、居中、黑色、无缩进，或使用 fill_template.py 生成")
    doc_type = detect_doc_type(title, doc_type_arg)
    stats = audit_text(infos, roles, doc_type, issues)
    errors = sum(1 for x in issues if x["severity"] == "error")
    warnings = sum(1 for x in issues if x["severity"] == "warning")
    infos_count = sum(1 for x in issues if x["severity"] == "info")
    return {
        "file": source_name,
        "doc_type": doc_type or "未识别",
        "ok": errors == 0,
        "summary": {"errors": errors, "warnings": warnings, "infos": infos_count},
        "page": page,
        "footers": {k: v for k, v in footers.items() if k not in ("odd", "even", "first")},
        "stats": {"non_empty_paragraphs": len(infos), "headings": {k: sum(1 for r in roles if r == k) for k in ("h1", "h2", "h3", "h4")}, **stats},
        "issues": issues,
    }


def render_markdown(report: dict, strict: bool = False) -> str:
    s = report["summary"]
    p = report["page"]
    lines = [
        "# 公文格式审查报告",
        "",
        f"- 文件：{report['file']}",
        f"- 识别文种：{report['doc_type']}",
        f"- 结果：错误 {s['errors']} | 警告 {s['warnings']} | 提示 {s['infos']}" + ("（--strict：警告也视为失败）" if strict else ""),
        f"- 页面：{p['page_width_mm']}×{p['page_height_mm']} mm；页边距 上{p['top_mm']}/下{p['bottom_mm']}/左{p['left_mm']}/右{p['right_mm']} mm；页脚距边界 {p['footer_distance_mm']} mm",
        f"- 页码：奇偶页不同={'是' if report['footers'].get('odd_even') else '否'}；首页不同={'是' if report['footers'].get('first_page_different') else '否'}",
        f"- 段落：非空 {report['stats']['non_empty_paragraphs']} 段；一级 {report['stats']['headings']['h1']} / 二级 {report['stats']['headings']['h2']} / 三级 {report['stats']['headings']['h3']} / 四级 {report['stats']['headings']['h4']}",
        "- 边界：本报告基于 DOCX 结构/格式属性回读与文本启发式规则，**未做 Word/LibreOffice 渲染与分页模拟**；字体核对的是 DOCX 声明的字体名，不等于本机已安装字库；视觉版面、印章位置、分页与首屏效果请在 Word/WPS 中目检。",
        "",
    ]
    grouped = {"error": [], "warning": [], "info": []}
    for item in report["issues"]:
        grouped[item["severity"]].append(item)
    labels = {"error": "错误", "warning": "警告", "info": "提示"}
    if not report["issues"]:
        lines += ["## 问题清单", "", "未发现错误、警告或提示。仍需在 Word/WPS 中目检分页与视觉版面。", ""]
    else:
        lines += ["## 问题清单", ""]
        for sev in ("error", "warning", "info"):
            items = grouped[sev]
            if not items:
                continue
            lines.append(f"### {labels[sev]}（{len(items)}）")
            lines.append("")
            for item in items:
                suggestion = f" 建议：{item['suggestion']}" if item.get("suggestion") else ""
                lines.append(f"- `[{item['code']}]` {item['location']}：{item['message']}{suggestion}")
            lines.append("")
    lines += [
        "## 已自动核验的项目",
        "",
        "- 纸张 A4、页边距 37/35/28/26mm（±1mm）、版心 156×225mm；页脚距边界基线 25mm。",
        "- 标题 2号小标宋居中黑字；正文 3号仿宋、首行缩进 2 字符、固定行距 28–30pt；一级黑体、二级楷体、三级/四级仿宋。",
        "- 主送机关顶格全角冒号；附件说明左空二字；落款右对齐；发文字号红色分隔线；版记 4号仿宋。",
        "- 奇偶页不同页码、PAGE 域、— 1 — 形式、4号宋体、单页码居右/双页码居左（首页不显示页码按信函格式豁免并提示）。",
        "- 文本启发式：占位符残留、层次序号格式/连续性/跳级、成文日期、文种规则、中文半角标点、绝对化/口语化措辞。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="公文 DOCX 格式与文本规范审查（结构回读 + 启发式；不渲染分页）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n"
                "  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx\n"
                "  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx --format json --strict\n"
                "  python3 .skills/gongwen/scripts/audit_gongwen.py 通知.docx --doc-type 报告\n"),
    )
    parser.add_argument("docx", help="待审查的 .docx 文件")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="输出格式（默认 markdown）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（退出码 1）")
    parser.add_argument("--doc-type", default="auto", help="指定文种（默认 auto 从标题识别；如 请示/报告/批复/函/通知 等）")
    args = parser.parse_args(argv)

    path = Path(args.docx)
    if not path.is_file():
        print(f"[错误] 找不到 DOCX 文件: {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() != ".docx":
        print(f"[错误] 仅支持 .docx 文件: {path}（旧 .doc 请先另存为 .docx）", file=sys.stderr)
        return 2
    try:
        doc = Document(str(path))
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法读取 DOCX（文件损坏或格式不支持）: {exc}", file=sys.stderr)
        return 2
    report = audit_document(doc, str(path), args.doc_type)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report, args.strict))
    s = report["summary"]
    if s["errors"] > 0:
        return 1
    if args.strict and s["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

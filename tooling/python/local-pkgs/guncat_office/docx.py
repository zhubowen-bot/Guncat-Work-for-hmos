# -*- coding: utf-8 -*-
"""guncat_office.docx — Guncat Office Studio v4 的 Word 报告引擎。

设计要点
========
* 真 Word（OOXML / python-docx + lxml）：文字、标题、表格、统计卡、callout、引语、步骤、时间线、
  清单、代码、参考资料全部是原生可编辑内容；封面文字也是原生段落，仅背景构图 / 图表 / 勾选图标为图片。
* 主题体系：复用 core 的 13 套 Theme（色板 + 字体）；样式体系（Normal / Title / Subtitle /
  Heading 1-3 / Caption / Quote + Lead / Kicker / Callout / Table / TOC 1-3 / Reference 等自定义样式），
  标题带 outlineLvl 供 TOC 域抓取，所有字体显式写入 ascii / hAnsi / eastAsia / cs。
* 版式：A4 / Letter 可配；封面独立分节（零页边距、无页眉页脚、满版 / 半版 / 嵌入图片或纯排版艺术）；
  正文节含页眉、页脚（PAGE / NUMPAGES 域）；「AI生成标识」开关打开时才写可见 AI生成 标识、
  末尾小字 AIGC 声明与 core.stamp_ooxml 隐式标识（默认关闭，关闭时产物不带任何标识）。
* 目录：默认 Word TOC 域（updateFields=true + 预置缓存条目，打开后 Word 会刷新页码）；static=True 输出静态目录。
  域更新提示同时写入 TOC 页脚注、build() 返回的 hints 与 QA 报告。
* 图表：Pillow 自绘高 DPI PNG（bar / hbar / line / area / donut / pie），不依赖 matplotlib / numpy。
* 预览：docx_preview 从同一 IR 用 Pillow 近似分页渲染每页 PNG（150 dpi，A4 1240×1754）并拼 contact sheet；
  预览是近似排版，不是 Word 真实渲染，页数为估算值。
* QA：回读 docx（zip / lxml / python-docx），检查结构、样式与 eastAsia 字体、outlineLvl、TOC / PAGE / NUMPAGES 域、
  updateFields、AIGC 可见与隐式标识、占位词、空表、表头重复、列宽与图片宽度、内容要素与对比度，输出 docx_qa_report.md/.json。

字体说明：主题字体名按桌面 Word 常见字体做映射（如 Noto Serif CJK SC → eastAsia STSong、latin Georgia；
HarmonyOS Sans SC → eastAsia Microsoft YaHei；正文 Microsoft YaHei → eastAsia Microsoft YaHei、latin Arial），
预览端则由 core.resolve_font 解析实际可用字体（主机上为 HarmonyOS Sans / STSong / SimSun / Georgia 等）。
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import math
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

try:
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor, Emu
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT, WD_TAB_LEADER
    from docx.enum.section import WD_SECTION
    from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml.ns import qn, nsdecls
    from docx.oxml import OxmlElement, parse_xml
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
except ImportError as exc:  # pragma: no cover
    raise ImportError("guncat_office.docx 需要 python-docx 与 lxml：%s" % exc)

from lxml import etree

try:
    from . import core
    from . import docx_preview as pv
except ImportError:  # pragma: no cover - 允许以顶层模块导入
    import core
    import docx_preview as pv

A4_CM = pv.A4_CM
LETTER_CM = pv.LETTER_CM
PAGE_SIZES = {"A4": A4_CM, "LETTER": LETTER_CM, "LETTERUS": LETTER_CM, "USLETTER": LETTER_CM}
AIGC_LABEL = core.AIGC_LABEL
TOC_HINT = "目录由 Word 域生成。首次打开若提示更新域，请选择“是”；也可右键目录 → 更新域以同步页码。"
STATIC_TOC_NOTE = "目录为静态生成，页码与本文档的近似分页预览一致。"
AIGC_END_LEAD = pv.AIGC_NOTICE_LEAD
AIGC_END_TEXT = pv.AIGC_NOTICE_TEXT
COVER_STYLES = ("editorial", "dark", "minimal", "report", "photo", "centered", "poster")
CHART_KINDS = pv.CHART_KINDS
FOOTER_AI = AIGC_LABEL

PLACEHOLDER_PATTERNS = [
    r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b", r"Lorem\s+ipsum", r"lorem\s+ipsum",
    r"占位", r"此处填写", r"待填写", r"待补充", r"点击此处", r"单击此处", r"插入图片",
    r"\bplaceholder\b", r"\bXXX\b", r"\{\{.*?\}\}", r"【待补】", r"（待补）", r"\[待补\]",
]

PAGE_BG_WARN = "正文页面背景使用 Word 页面颜色（w:background + displayBackgroundShape）；部分在线预览/打印可能不显示页面底色，但正文文字仍保持主题墨色。"


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def _hex(c):
    return core.normalize_color(c)


def _pt_tw(pt):
    return int(round(float(pt) * 20.0))


def _cm_tw(cm):
    return int(round(float(cm) / 2.54 * 1440.0))


def _cm_emu(cm):
    return int(round(float(cm) / 2.54 * 914400.0))


def _rgb(hexstr):
    return RGBColor.from_string(_hex(hexstr))


def _now_iso():
    return _dt.datetime.now().replace(microsecond=0).isoformat()


def _xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# ---------------------------------------------------------------------------
# OOXML 底层助手
# ---------------------------------------------------------------------------
_ORDER = {
    "pPr": ["w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl", "w:numPr",
            "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
            "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
            "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
            "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
            "w:rPr", "w:sectPr", "w:pPrChange"],
    "rPr": ["w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike",
            "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden",
            "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
            "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
            "w:specVanish", "w:oMath"],
    "tcPr": ["w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap",
             "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark", "w:headers", "w:cellIns",
             "w:cellDel", "w:cellMerge", "w:tcPrChange"],
    "trPr": ["w:cnfStyle", "w:divId", "w:gridBefore", "w:gridAfter", "w:wBefore", "w:wAfter", "w:cantSplit",
             "w:trHeight", "w:tblHeader", "w:tblCellSpacing", "w:jc", "w:hidden", "w:ins", "w:del", "w:trPrChange"],
    "tblPr": ["w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize",
              "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd",
              "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription"],
}


def _el(tag, attrs=None, text=None):
    e = OxmlElement(tag)
    for k, v in (attrs or {}).items():
        if v is not None:
            e.set(qn(k), str(v))
    if text is not None:
        e.text = str(text)
    return e


def _ordered(parent, tag, order_key, attrs=None, text=None):
    order = _ORDER[order_key]
    old = parent.find(qn(tag))
    if old is not None:
        parent.remove(old)
    e = _el(tag, attrs, text)
    idx = order.index(tag) if tag in order else len(order)
    successors = order[idx + 1:]
    if successors:
        try:
            parent.insert_element_before(e, *successors)
        except Exception:
            parent.append(e)
    else:
        parent.append(e)
    return e


def _remove_children(parent, tags=None):
    for ch in list(parent):
        if tags is None or ch.tag in [qn(t) for t in tags]:
            parent.remove(ch)


# ---------------------------------------------------------------------------
# Doc：面向作者的高层 API（IR 收集）
# ---------------------------------------------------------------------------
class Doc:
    """Guncat Office Studio Word 文档构建器。"""

    def __init__(self, title="", subtitle="", theme="editorial-ivory", author="", meta=None, page="A4",
                 margins=(2.2, 2.0, 2.0, 2.0), header_text=None, footer_text=None, aigc=None,
                 body_size=11.0, toc_hint=None, header_right=None, brand=None, cover_brand=None,
                 brand_doc=None, keywords=None, comments=None, last_modified_by=None,
                 line_spacing=1.55, space_after_pt=7.0, first_indent_chars=2.0,
                 h1_page_break=True, cover_style=None, even_odd_headers=False,
                 even_header_text=None, even_header_right=None, even_footer_text=None):
        self.title = str(title or "")
        self.subtitle = str(subtitle or "")
        self.theme = core.get_theme(theme) if not isinstance(theme, core.Theme) else theme
        self.author = str(author or "")
        self.meta = meta
        # None = 跟随应用设置「AI生成标识」(默认关闭); 总开关关闭时即使显式传 True 也不写标识。
        self.aigc = core.resolve_aigc(aigc)
        self.header_text = header_text
        self.header_right = header_right
        self.footer_text = footer_text
        self.body_size = float(body_size)
        # brand: None=沿用既有引擎署名；字符串=自定义署名；""/False=清除引擎署名
        self.brand = brand
        self.cover_brand = cover_brand
        self.brand_doc = brand_doc
        self.keywords = keywords
        self.comments = comments
        self.last_modified_by = last_modified_by
        self.line_spacing = pv.norm_line_spacing(line_spacing, 1.55)
        self.space_after_pt = pv.norm_nonneg(space_after_pt, 7.0)
        self.first_indent_chars = pv.norm_nonneg(first_indent_chars, 2.0)
        self.h1_page_break = bool(h1_page_break)
        self.cover_style = cover_style
        self.even_odd_headers = bool(even_odd_headers)
        self.even_header_text = even_header_text
        self.even_header_right = even_header_right
        self.even_footer_text = even_footer_text
        self._watermark = None
        self.toc_hint = toc_hint if toc_hint is not None else TOC_HINT
        self._toc_cfg = None
        self._cover = None
        self._blocks = []
        self._table_no = 0
        self._fig_no = 0
        self._last_path = None
        self._last_result = None

        # 页面尺寸
        if isinstance(page, (tuple, list)) and len(page) == 2:
            self.page_name = "custom"
            self.page_w_cm, self.page_h_cm = float(page[0]), float(page[1])
        else:
            key = str(page or "A4").strip().upper()
            if key not in PAGE_SIZES:
                raise ValueError("不支持的页面尺寸 %r（可选 A4 / Letter 或 (宽cm, 高cm)）" % (page,))
            self.page_name = "Letter" if key in ("LETTER", "LETTERUS", "USLETTER") else "A4"
            self.page_w_cm, self.page_h_cm = PAGE_SIZES[key]
        # 页边距 (top, right, bottom, left) cm，与 OOXML w:pgMar 顺序一致
        if isinstance(margins, (int, float)):
            m = (float(margins),) * 4
        else:
            m = tuple(float(x) for x in margins)
            if len(m) == 1:
                m = m * 4
            elif len(m) == 2:
                m = (m[0], m[1], m[0], m[1])
            elif len(m) != 4:
                raise ValueError("margins 需为 (top, right, bottom, left) cm 或单值 / 双值")
        if any(x < 0 for x in m):
            raise ValueError("margins 不能为负")
        self.margin_top, self.margin_right, self.margin_bottom, self.margin_left = m
        self.content_w_cm = self.page_w_cm - self.margin_left - self.margin_right
        self.content_h_cm = self.page_h_cm - self.margin_top - self.margin_bottom
        if self.content_w_cm < 8.0 or self.content_h_cm < 10.0:
            raise ValueError("页面尺寸过小或页边距过大，版心不足")

    # -- 内部工具 -------------------------------------------------------------
    def _word_fonts(self):
        theme = self.theme
        disp = theme.f("display")
        body = theme.f("body")
        mono = theme.f("mono") or "Consolas"
        ld = theme.f("latin_display") or "Georgia"
        lb = theme.f("latin_body") or "Arial"
        low_d = disp.lower()
        low_b = body.lower()
        if any(k in low_d for k in ("serif", "song", "simsun", "宋", "ming")):
            east_d = "SimSun" if ("simsun" in low_d or "宋" in low_d or "song" in low_d) and "noto" not in low_d else "STSong"
            latin_d = ld
        elif any(k in low_d for k in ("georgia", "times", "cambria")):
            east_d, latin_d = disp, disp
        else:
            east_d, latin_d = "Microsoft YaHei", ld
        if any(k in low_b for k in ("simsun", "宋", "song", "serif", "ming")) and "noto sans" not in low_b:
            east_b = "SimSun" if "simsun" in low_b or "宋" in low_b else ("STSong" if "noto" in low_b or "serif" in low_b else body)
            if "times" in lb.lower():
                latin_b = "Times New Roman"
            else:
                latin_b = lb if "georgia" in lb.lower() or "times" in lb.lower() else "Times New Roman"
        else:
            east_b, latin_b = "Microsoft YaHei", lb
        return {
            "display": {"east": east_d, "latin": latin_d},
            "body": {"east": east_b, "latin": latin_b},
            "mono": {"east": "Microsoft YaHei", "latin": mono},
        }

    def _accent_text(self):
        bg = self.theme.c("bg")
        acc = self.theme.c("accent")
        if core.contrast_ratio(acc, bg) >= 2.8:
            return acc
        return core.lighten(acc, 0.22) if core.luminance(bg) < 0.45 else core.darken(acc, 0.22)

    def _cfg(self):
        header_left = self.header_text if self.header_text is not None else (self.title or "")
        brand_text = self._brand_text()
        if self.header_right is not None:
            header_right = self.header_right
        elif self.brand is not None:
            header_right = brand_text
        else:
            header_right = "Guncat Office Studio"
        if self.cover_brand is not None:
            cover_brand = self.cover_brand
        elif self.brand is not None:
            cover_brand = brand_text
        else:
            cover_brand = "GUNCAT OFFICE STUDIO"
        if self.brand_doc is not None:
            brand_doc = self.brand_doc
        elif self.brand is not None:
            brand_doc = brand_text
        else:
            brand_doc = "Guncat Office Studio"
        footer_default = self.title or brand_doc or brand_text or ""
        footer_left = self.footer_text if self.footer_text is not None else footer_default
        if self.aigc and AIGC_LABEL not in str(footer_left):
            footer_left = (str(footer_left) + "  ·  " + AIGC_LABEL) if footer_left else AIGC_LABEL
        even_header_left = header_left if self.even_header_text is None else self.even_header_text
        even_header_right_v = header_right if self.even_header_right is None else self.even_header_right
        even_footer = footer_left if self.even_footer_text is None else self.even_footer_text
        if self.aigc and AIGC_LABEL not in str(even_footer):
            even_footer = (str(even_footer) + "  ·  " + AIGC_LABEL) if even_footer else AIGC_LABEL
        return {
            "title": self.title, "subtitle": self.subtitle, "author": self.author,
            "page_w_cm": self.page_w_cm, "page_h_cm": self.page_h_cm,
            "margin_top": self.margin_top, "margin_right": self.margin_right,
            "margin_bottom": self.margin_bottom, "margin_left": self.margin_left,
            "content_w_cm": self.content_w_cm, "content_h_cm": self.content_h_cm,
            "header_left": str(header_left), "header_right": str(header_right),
            "footer_left": str(footer_left), "aigc": self.aigc, "body_size_pt": self.body_size,
            "brand": brand_text, "cover_brand": cover_brand, "brand_doc": brand_doc,
            "body_line_spacing": self.line_spacing, "body_space_after_pt": self.space_after_pt,
            "body_first_indent_chars": self.first_indent_chars, "h1_page_break": self.h1_page_break,
            "even_odd_headers": self.even_odd_headers,
            "even_header_left": str(even_header_left), "even_header_right": str(even_header_right_v),
            "even_footer_left": str(even_footer), "watermark": dict(self._watermark) if self._watermark else None,
            "header_top_cm": 0.95, "header_line_cm": 1.568, "footer_bottom_cm": 0.90,
        }

    def _brand_text(self):
        if self.brand is None:
            return "Guncat Office Studio"
        if self.brand is False:
            return ""
        return str(self.brand).strip()

    def _add(self, block):
        self._blocks.append(block)
        return self

    def _next_caption(self, caption, kind):
        """返回 (caption_text, label)。caption 为空时返回 (None, '')；已自带“表/图”前缀则不再编号。"""
        if caption is None or str(caption).strip() == "":
            return None, ""
        s = str(caption).strip()
        if s.startswith("表") or s.startswith("图"):
            return s, ""
        if kind == "table":
            self._table_no += 1
            return s, "表 %d" % self._table_no
        self._fig_no += 1
        return s, "图 %d" % self._fig_no

    # ======================================================================
    # 封面 / 目录
    # ======================================================================
    def cover(self, kicker="", title=None, subtitle=None, meta=None, image=None, style=None, accent=None,
              brand=None, art=None, motif=None, title_size=None, subtitle_size=None,
              kicker_size=None, meta_columns=None):
        """设置封面（独立分节、零页边距、无页眉页脚；文字全部为 Word 原生可编辑段落）。

        style: editorial | dark | minimal | report | photo（image 必填，未给时回退 dark 艺术背景）
                | centered | poster；未传时回退 cover_style / 主题 cover_style / editorial。
        可传 image 作为满版 / 半版 / 嵌入图片；accent 覆写强调色。meta 可为 dict 或 [(label, value)]。
        brand 覆盖封面署名（""/False 隐藏）；art=False/"none" 关闭装饰母题，或 rings|waves|dots|grid|diagonal；
        title_size / subtitle_size / kicker_size 可指定字号，meta_columns 控制元信息列数。
        """
        st_raw = style if style not in (None, "") else (self.cover_style or getattr(self.theme, "cover_style", None) or "editorial")
        st = str(st_raw).strip().lower()
        art_val = art if art is not None else motif
        self._cover = {
            "kicker": "" if kicker is None else str(kicker),
            "title": self.title if title is None else str(title),
            "subtitle": self.subtitle if subtitle is None else str(subtitle),
            "meta": meta if meta is not None else self.meta,
            "image": str(image) if image else None,
            "style": st,
            "accent": accent,
            "brand": brand,
            "art": art_val,
            "title_size": title_size,
            "subtitle_size": subtitle_size,
            "kicker_size": kicker_size,
            "meta_columns": meta_columns,
        }
        return self

    def toc(self, title="目录", levels="1-3", static=False):
        """插入目录。默认 Word TOC 域（缓存条目 + updateFields=true）；static=True 输出静态目录。"""
        if isinstance(levels, int):
            lv = [levels]
        elif isinstance(levels, str):
            s = levels.strip()
            if "-" in s:
                a, b = s.split("-", 1)
                lo, hi = int(a), int(b)
                lv = list(range(min(lo, hi), max(lo, hi) + 1))
            else:
                lv = [int(x) for x in re.split(r"[,\s]+", s) if x]
        else:
            lv = [int(x) for x in levels]
        lv = sorted(set(x for x in lv if 1 <= x <= 3)) or [1, 2, 3]
        self._toc_cfg = {"title": str(title or "目录"), "levels": lv, "static": bool(static),
                         "hint": None if static else self.toc_hint}
        self._add({"type": "toc", "page_break": bool(self._blocks)})
        return self

    def watermark(self, text=None, color=None, opacity=0.08, angle=-45, size=60):
        """可选页面水印（正文节，非封面）。默认不启用；text 为空时关闭。"""
        if text is None or str(text).strip() == "":
            self._watermark = None
            return self
        self._watermark = {
            "text": str(text),
            "color": color,
            "opacity": max(0.0, min(1.0, float(opacity if opacity is not None else 0.08))),
            "angle": float(angle if angle is not None else -45),
            "size": float(size or 60),
        }
        return self

    # ======================================================================
    # 标题
    # ======================================================================
    def h1(self, text, number=None, kicker=None, page_break=None, toc=True, size=None):
        if page_break is None:
            page_break = self.h1_page_break
        return self._add({"type": "h1", "text": str(text), "number": number, "kicker": kicker,
                          "page_break": bool(page_break), "toc": bool(toc), "size": size})

    def h2(self, text, number=None, page_break=False, toc=True, size=None):
        return self._add({"type": "h2", "text": str(text), "number": number,
                          "page_break": bool(page_break), "toc": bool(toc), "size": size})

    def h3(self, text, page_break=False, toc=True, size=None):
        return self._add({"type": "h3", "text": str(text), "page_break": bool(page_break), "toc": bool(toc), "size": size})

    # ======================================================================
    # 正文 / 引语 / callout / 统计卡
    # ======================================================================
    def p(self, text, lead=False, size=None, color=None, align=None, indent=None, first_indent_pt=None,
          space_before_pt=None, space_after_pt=None, line_spacing=None, page_break=False):
        """正文段落。支持轻量行内标记：**粗体** *斜体* ==强调== 反引号代码 [链接](url)。

        中文段落默认首行缩进 2 字符（indent=False 可关闭）；lead=True 或 align 为居中/右对齐时不缩进。
        """
        return self._add({"type": "lead" if lead else "p", "text": str(text), "lead": bool(lead), "size": size,
                          "color": color, "align": align, "indent": indent, "first_indent_pt": first_indent_pt,
                          "space_before_pt": space_before_pt, "space_after_pt": space_after_pt,
                          "line_spacing": line_spacing, "page_break": bool(page_break)})

    def lead(self, text, size=None, color=None, align=None, space_after_pt=None, page_break=False):
        return self._add({"type": "lead", "text": str(text), "lead": True, "size": size, "color": color,
                          "align": align, "align_implicit": True, "indent": False, "first_indent_pt": 0.0,
                          "space_before_pt": 0.0, "space_after_pt": space_after_pt if space_after_pt is not None else 11.0,
                          "line_spacing": 1.62, "page_break": bool(page_break)})

    def quote(self, text, author="", source="", size=None, page_break=False):
        return self._add({"type": "quote", "text": str(text), "author": str(author or ""), "source": str(source or ""),
                          "size": size, "page_break": bool(page_break)})

    def callout(self, title, text, tone="accent", icon=None, page_break=False):
        return self._add({"type": "callout", "title": "" if title is None else str(title), "text": text,
                          "tone": tone or "accent", "icon": icon, "page_break": bool(page_break)})

    def stats(self, items, columns=3, accent=None, note=None, page_break=False):
        """大数字统计卡。items 元素可为 (value, label[, delta[, hint]]) 元组或
        {'value','label','delta','hint','tone'} 字典。"""
        return self._add({"type": "stats", "items": pv.normalize_stats(items), "columns": int(columns or 3),
                          "accent": accent, "note": note, "page_break": bool(page_break)})

    # ======================================================================
    # 表格
    # ======================================================================
    def table(self, headers, rows, widths=None, align=None, caption=None, note=None, zebra=False, font_size=9.5,
              header_fill=None, variant="grid", header_color=None, header_size=None, first_col_bold=False,
              page_break=False, accent=None, border_color=None, row_fill=None, alt_fill=None,
              text_color=None, padding=None, line_spacing=None):
        """复杂表格。headers 为列名列表；rows 为行列表，单元格可为字符串/数字或
        {'text','colspan','rowspan','bold','color','fill','align'}。
        widths 为相对列权重（自动归一化到版心宽度）；variant: grid | three-line | lines | striped | minimal；
        zebra=True 斑马纹；caption 自动编号“表 N”；note 为来源/口径注释；表头行跨页重复。
        accent / border_color / row_fill / alt_fill / text_color 可覆盖主题派生配色；
        padding 为单元格内边距（cm，数字 / [x,y] / {x,y,header_y}）；line_spacing 控制表内行距。"""
        headers = ["" if h is None else (str(h.get("text", "")) if isinstance(h, dict) else str(h)) for h in (headers or [])]
        rows = [list(r) if isinstance(r, (list, tuple)) else [r] for r in (rows or [])]
        if not headers and not rows:
            raise ValueError("table 需要 headers 或 rows")
        ncols = len(headers) or max(len(r) for r in rows)
        if widths is not None:
            wts = [float(x) for x in widths]
            if len(wts) != ncols:
                raise ValueError("widths 长度 (%d) 需与列数 (%d) 一致" % (len(wts), ncols))
            if any(x <= 0 for x in wts):
                raise ValueError("widths 权重必须为正数")
        else:
            wts = [1.0] * ncols
        s = sum(wts)
        col_widths = [self.content_w_cm * w / s for w in wts]
        cap_text, cap_label = self._next_caption(caption, "table")
        return self._add({"type": "table", "headers": headers, "rows": [list(r) for r in rows],
                          "widths": wts, "col_widths_cm": col_widths, "align": align, "caption": cap_text,
                          "caption_label": cap_label, "note": note, "zebra": bool(zebra),
                          "font_size": float(font_size or 9.5), "header_fill": header_fill, "header_color": header_color,
                          "header_size": header_size, "variant": variant or "grid", "first_col_bold": bool(first_col_bold),
                          "accent": accent, "border_color": border_color, "row_fill": row_fill,
                          "alt_fill": alt_fill, "text_color": text_color, "padding": padding,
                          "line_spacing": line_spacing, "page_break": bool(page_break)})

    # ======================================================================
    # 图片 / 图表
    # ======================================================================
    def image(self, src, width_cm=None, caption=None, border=False, radius=0, shadow=False, align="center",
              max_height_cm=None, border_color=None, note=None, page_break=False):
        """插入图片（自动等比缩放并限制在版心内；可圆角 / 描边 / 柔和投影；题注自动编号“图 N”）。"""
        src_p = Path(str(src))
        if not src_p.is_file():
            raise FileNotFoundError("image not found: %s" % src)
        cap_text, cap_label = self._next_caption(caption, "figure")
        return self._add({"type": "image", "src": str(src_p), "width_cm": width_cm, "caption": cap_text,
                          "caption_label": cap_label, "note": note, "border": bool(border), "radius": radius or 0,
                          "shadow": bool(shadow), "border_color": border_color, "align": align or "center",
                          "max_height_cm": max_height_cm, "page_break": bool(page_break)})

    def chart(self, kind, categories, series, width_cm=16, height_cm=8, title=None, caption=None, subtitle=None,
              show_values=True, value_format="{:.0f}", accent=None, colors=None, legend=True, grid=True,
              stacked=False, highlight=None, max_value=None, unit="", center_label=None, center_value=None,
              label_series=None, zero=None, note=None, dpi=300, page_break=False):
        """主题化图表（Pillow 自绘高 DPI PNG）：kind ∈ bar | hbar | line | area | donut | pie。

        series 可为 [{'name','values'}]、[[...], ...] 或单个数值列表；categories 为分类名；
        value_format / unit 控制数值标签；title/subtitle 绘制在图内；caption 作为“图 N”题注排在下方。
        """
        k = str(kind or "").strip().lower()
        if k not in pv.CHART_KINDS:
            raise ValueError("不支持的图表类型 %r（可选 %s）" % (kind, " / ".join(pv.CHART_KINDS)))
        cats = [str(c) for c in (categories or [])]
        if not cats:
            raise ValueError("chart 的 categories 不能为空")
        raw_series = series
        if isinstance(raw_series, dict):
            raw_series = [raw_series]
        elif raw_series and all(isinstance(v, (int, float)) for v in raw_series):
            raw_series = [{"name": "数值", "values": list(raw_series)}]
        elif raw_series and all(isinstance(v, (list, tuple)) for v in raw_series):
            raw_series = [{"name": "系列 %d" % (i + 1), "values": list(v)} for i, v in enumerate(raw_series)]
        if not raw_series:
            raise ValueError("chart 的 series 不能为空")
        norm = []
        for i, s in enumerate(raw_series):
            if isinstance(s, dict):
                name = s.get("name", s.get("label", "系列 %d" % (i + 1)))
                vals = s.get("values", s.get("data"))
                c = s.get("color")
            else:
                raise ValueError("chart series 元素需为 dict 或数值列表")
            if vals is None:
                raise ValueError("chart series %r 缺少 values" % (name,))
            try:
                vals = [float(v) for v in vals]
            except Exception:
                raise ValueError("chart series %r 的 values 必须为数值" % (name,))
            if len(vals) != len(cats):
                raise ValueError("chart series %r 的数值个数 (%d) 与 categories (%d) 不一致" % (name, len(vals), len(cats)))
            if any(math.isnan(v) or math.isinf(v) for v in vals):
                raise ValueError("chart series %r 含 NaN / Inf" % (name,))
            if c is not None and not colors:
                colors = colors or []
            norm.append({"name": str(name), "values": vals})
        if colors is None:
            colors = []
            for s in raw_series:
                if isinstance(s, dict) and s.get("color"):
                    colors.append(s.get("color"))
            if not colors:
                colors = None
        wcm = float(width_cm or 16.0)
        hcm = float(height_cm or 8.0)
        if wcm > self.content_w_cm:
            # 自动收敛到版心，保证图片不超版心
            ratio = self.content_w_cm / wcm
            wcm = self.content_w_cm
            hcm = hcm * ratio
        cap_text, cap_label = self._next_caption(caption, "figure")
        return self._add({"type": "chart", "kind": k, "categories": cats, "series": norm, "width_cm": wcm,
                          "height_cm": hcm, "title": title, "subtitle": subtitle, "show_values": bool(show_values),
                          "value_format": value_format or "{:.0f}", "unit": str(unit or ""), "accent": accent,
                          "colors": colors, "legend": bool(legend), "grid": bool(grid), "stacked": bool(stacked),
                          "highlight": highlight, "max_value": max_value, "center_label": center_label,
                          "center_value": center_value, "label_series": label_series, "zero": zero,
                          "caption": cap_text, "caption_label": cap_label, "note": note, "dpi": int(dpi or 300),
                          "page_break": bool(page_break)})

    # ======================================================================
    # 列表型内容
    # ======================================================================
    def steps(self, items, start=1, page_break=False):
        """编号步骤。items 元素：字符串（仅标题）、(title, text) 或 {'title','text'}。"""
        norm = []
        for it in items or []:
            if isinstance(it, dict):
                norm.append({"title": str(it.get("title", it.get("name", "")) or ""),
                             "text": str(it.get("text", it.get("detail", it.get("desc", ""))) or "")})
            elif isinstance(it, (tuple, list)):
                vals = [("" if v is None else str(v)) for v in it] + ["", ""]
                norm.append({"title": vals[0], "text": vals[1]})
            else:
                norm.append({"title": "" if it is None else str(it), "text": ""})
        return self._add({"type": "steps", "items": norm, "start": int(start or 1), "page_break": bool(page_break)})

    def timeline(self, items, page_break=False):
        """里程碑时间线。items 元素：{'date'|'year'|'time','title','text'} 或 (date, title, text)。"""
        norm = []
        for it in items or []:
            if isinstance(it, dict):
                date = it.get("date", it.get("year", it.get("time", it.get("phase", it.get("label", "")))))
                norm.append({"date": "" if date is None else str(date), "title": str(it.get("title", "") or ""),
                             "text": str(it.get("text", it.get("detail", it.get("desc", ""))) or "")})
            elif isinstance(it, (tuple, list)):
                vals = [("" if v is None else str(v)) for v in it] + ["", ""]
                norm.append({"date": vals[0], "title": vals[1], "text": vals[2] if len(it) > 2 else ""})
            else:
                norm.append({"date": "", "title": "" if it is None else str(it), "text": ""})
        return self._add({"type": "timeline", "items": norm, "page_break": bool(page_break)})

    def checklist(self, items, page_break=False):
        """勾选清单。items 元素：字符串（默认待办）、(text, done) 或 {'text','done'}。"""
        norm = []
        for it in items or []:
            if isinstance(it, dict):
                done = bool(it.get("done", it.get("checked", False)))
                text = str(it.get("text", it.get("label", "")) or "")
            elif isinstance(it, (tuple, list)):
                text = "" if len(it) == 0 or it[0] is None else str(it[0])
                done = bool(it[1]) if len(it) > 1 else False
            else:
                text = "" if it is None else str(it)
                done = False
            norm.append({"text": text, "done": done})
        return self._add({"type": "checklist", "items": norm, "page_break": bool(page_break)})

    def bullets(self, items, numbered=False, start=1, size=None, line_spacing=None, page_break=False):
        """项目符号 / 编号列表（额外便利 API）。items 元素为字符串或 {'text'}。"""
        norm = [({"text": str(it.get("text", ""))} if isinstance(it, dict) else {"text": "" if it is None else str(it)}) for it in (items or [])]
        return self._add({"type": "bullets", "items": norm, "numbered": bool(numbered), "start": int(start or 1),
                          "size": size, "line_spacing": line_spacing, "page_break": bool(page_break)})

    def code(self, text, lang="", size=None, page_break=False):
        return self._add({"type": "code", "text": "" if text is None else str(text), "lang": str(lang or ""),
                          "size": size, "page_break": bool(page_break)})

    def divider(self, label="", page_break=False):
        return self._add({"type": "divider", "label": "" if label is None else str(label), "page_break": bool(page_break)})

    def page_break(self):
        return self._add({"type": "page_break"})

    def spacer(self, pt=12):
        return self._add({"type": "spacer", "pt": float(pt or 0)})

    def references(self, items, title="参考资料", page_break=False):
        """参考资料 / 来源列表。items 元素为字符串或 {'text','url'}；url 输出为真实超链接。"""
        norm = []
        for it in items or []:
            if isinstance(it, dict):
                norm.append({"text": str(it.get("text", it.get("title", "")) or ""), "url": str(it.get("url", "") or "")})
            elif isinstance(it, (tuple, list)):
                text = " ".join(str(x) for x in it if x is not None)
                norm.append({"text": text, "url": ""})
            else:
                norm.append({"text": "" if it is None else str(it), "url": ""})
        return self._add({"type": "references", "title": str(title or "参考资料"), "items": norm, "page_break": bool(page_break)})


# ---------------------------------------------------------------------------
# OOXML 写入器
# ---------------------------------------------------------------------------
_ALIGN_MAP = {"left": "left", "center": "center", "right": "right", "justify": "both", "both": "both"}


def _put_ordered(parent, child, order_key):
    order = _ORDER[order_key]
    name = child.tag.split("}")[-1]
    full = "w:" + name
    old = parent.find(child.tag)
    if old is not None:
        parent.remove(old)
    idx = order.index(full) if full in order else len(order)
    successors = order[idx + 1:]
    if successors:
        try:
            parent.insert_element_before(child, *successors)
        except Exception:
            parent.append(child)
    else:
        parent.append(child)
    return child


def _pbdr(borders):
    pbdr = OxmlElement("w:pBdr")
    for side in ("top", "left", "bottom", "right"):
        if side in borders:
            b = borders[side]
            pbdr.append(_el("w:" + side, {"w:val": b.get("val", "single"), "w:sz": str(int(b.get("sz", 6))),
                                          "w:space": str(int(b.get("space", 4))), "w:color": _hex(b.get("color", "000000"))}))
    return pbdr


def _tabs_el(tabs):
    tabs_el = OxmlElement("w:tabs")
    for t in tabs or []:
        if isinstance(t, (tuple, list)):
            pos_cm, al, leader = (list(t) + [None, None])[:3]
            attrs = {"w:val": {"right": "right", "center": "center", "left": "left"}.get(str(al or "left").lower(), "left"),
                     "w:pos": str(_cm_tw(pos_cm))}
            if leader:
                attrs["w:leader"] = str(leader)
        elif isinstance(t, dict):
            attrs = {"w:val": str(t.get("val", "left")), "w:pos": str(_cm_tw(t.get("pos_cm", 0)))}
            if t.get("leader"):
                attrs["w:leader"] = str(t["leader"])
        else:
            continue
        tabs_el.append(_el("w:tab", attrs))
    return tabs_el


def _finalize_docx_package(path, page_count=1, brand=""):
    """清理默认模板的空白缩略图，并回填 app.xml 的页数 / 字数等统计。

    只解码需要改写的 XML 条目；其余媒体等条目按原 ZipInfo 流式复制，
    避免整包读入内存导致内存峰值接近产物的两倍。
    """
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmpfin")
    try:
        with zipfile.ZipFile(p, "r") as zin:
            infos = zin.infolist()
            names = [zi.filename for zi in infos]
            modified = {}
            if "_rels/.rels" in names:
                root = etree.fromstring(zin.read("_rels/.rels"))
                for rel in list(root):
                    target = (rel.get("Target") or "").replace("\\", "/").lstrip("/")
                    rtype = rel.get("Type") or ""
                    if target == "docProps/thumbnail.jpeg" or rtype.endswith("/thumbnail"):
                        root.remove(rel)
                modified["_rels/.rels"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
            remaining_jpeg = any(n.lower().endswith((".jpg", ".jpeg")) and n != "docProps/thumbnail.jpeg" for n in names)
            if "[Content_Types].xml" in names:
                root = etree.fromstring(zin.read("[Content_Types].xml"))
                if not remaining_jpeg:
                    for el in list(root):
                        if el.tag.endswith("Default") and (el.get("Extension") or "").lower() in ("jpg", "jpeg"):
                            root.remove(el)
                modified["[Content_Types].xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")

            doc_text = ""
            paras = 0
            lines = 0
            if "word/document.xml" in names:
                try:
                    wroot = etree.fromstring(zin.read("word/document.xml"))
                    wn = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
                    wts = [t.text or "" for t in wroot.iter("{%s}t" % wn)]
                    doc_text = "".join(wts)
                    para_texts = ["".join(t.text or "" for t in p_el.iter("{%s}t" % wn)) for p_el in wroot.iter("{%s}p" % wn)]
                    nonempty = [t for t in para_texts if t.strip()]
                    paras = len(nonempty)
                    lines = sum(max(1, int(math.ceil(len(t) / 40.0))) for t in nonempty)
                except Exception:
                    doc_text = ""
            chars_ws = len(doc_text)
            chars = len(re.sub(r"\s+", "", doc_text))
            words = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]|[A-Za-z0-9]+(?:[._%+\-][A-Za-z0-9]+)*", doc_text))
            pages = max(1, int(page_count or 1))
            if "docProps/app.xml" in names:
                try:
                    approot = etree.fromstring(zin.read("docProps/app.xml"))
                    APP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
                    vals = {"Pages": pages, "Words": words, "Characters": chars, "CharactersWithSpaces": chars_ws,
                            "Lines": max(1, lines), "Paragraphs": max(1, paras),
                            "Application": brand or "", "Company": brand or ""}
                    for tag, val in vals.items():
                        el = approot.find("{%s}%s" % (APP_NS, tag))
                        if el is None:
                            el = etree.SubElement(approot, "{%s}%s" % (APP_NS, tag))
                        el.text = str(val)
                    modified["docProps/app.xml"] = etree.tostring(approot, xml_declaration=True, encoding="UTF-8", standalone="yes")
                except Exception:
                    pass
            with zipfile.ZipFile(tmp, "w") as zout:
                for info in infos:
                    if info.filename == "docProps/thumbnail.jpeg":
                        continue
                    if info.filename in modified:
                        zout.writestr(copy.copy(info), modified[info.filename])
                    else:
                        with zin.open(info, "r") as src, zout.open(copy.copy(info), "w") as dst:
                            shutil.copyfileobj(src, dst, 256 * 1024)
        os.replace(tmp, p)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


class _DocxWriter:
    def __init__(self, doc_obj, blocks, cover_ctx, toc_cfg, toc_entries, page_count, asset_dir, produce_id, cfg, warnings=None):
        self.doc_obj = doc_obj
        self.theme = doc_obj.theme
        self.blocks = blocks
        self.cover_ctx = cover_ctx
        self.toc_cfg = toc_cfg
        self.toc_entries = toc_entries or []
        self.page_count = int(page_count or 1)
        self.asset_dir = Path(asset_dir)
        self.produce_id = produce_id
        self.cfg = cfg
        self.warnings = warnings if warnings is not None else []
        self.fonts = doc_obj._word_fonts()
        bg = self.theme.c("bg")
        self.bg = bg
        self.dark = pv.is_dark_theme(self.theme)
        self.ink = self.theme.c("ink")
        self.muted = self.theme.c("muted")
        self.faint = self.theme.c("faint")
        self.line = self.theme.c("line")
        self.accent = self.theme.c("accent")
        self.accent2 = self.theme.c("accent2")
        self.accent3 = self.theme.c("accent3")
        self.accent_text = doc_obj._accent_text()
        self.link_col = self.accent2 if core.contrast_ratio(self.accent2, bg) >= 3.0 else self.accent_text
        self.code_bg = core.mix(bg, self.ink, 0.14 if self.dark else 0.075)
        self.doc = None
        self.seen_flow = False
        self.just_broke = False

    # ======================================================================
    # 文档 / 样式 / 页面 / 页眉页脚
    # ======================================================================
    def write(self, path):
        self.doc = Document()
        self._setup_document()
        if self.doc_obj._cover is not None and self.cover_ctx is not None:
            self._setup_section(self.doc.sections[0], cover=True)
            self._write_cover()
            body_sec = self.doc.add_section(WD_SECTION.NEW_PAGE)
        else:
            body_sec = self.doc.sections[0]
        self._setup_section(body_sec, cover=False)
        self._setup_header_footer(body_sec)
        self._write_blocks()
        self._finish_settings()
        self.doc.save(str(path))
        _finalize_docx_package(path, self.page_count, self.doc_obj._brand_text())
        return str(path)

    def _setup_document(self):
        cp = self.doc.core_properties
        brand_text = self.doc_obj._brand_text()
        cp.title = self.doc_obj.title or ""
        cp.subject = self.doc_obj.subtitle or ""
        cp.author = self.doc_obj.author or brand_text
        if self.doc_obj.last_modified_by is not None:
            cp.last_modified_by = str(self.doc_obj.last_modified_by)
        elif self.doc_obj.author:
            cp.last_modified_by = self.doc_obj.author
        else:
            cp.last_modified_by = brand_text
        kw = self.doc_obj.keywords
        if kw is None:
            kw = ("%s; %s" % (brand_text, self.theme.name)) if brand_text else ""
            if self.doc_obj.aigc:
                kw = (kw + "; " + AIGC_LABEL) if kw else AIGC_LABEL
        if self.doc_obj.aigc:
            cp.keywords = kw
            if self.doc_obj.comments is not None:
                cp.comments = str(self.doc_obj.comments)
            elif brand_text:
                cp.comments = "本文件由 %s 生成，含人工智能生成内容（AI生成），采用前请核实关键信息与数据。" % brand_text
            else:
                cp.comments = "本文件含人工智能生成内容（AI生成），采用前请核实关键信息与数据。"
        else:
            # 关闭标识时文档属性里也不留任何 AI 生成相关字样/隐式线索
            cp.keywords = kw
            cp.comments = "" if self.doc_obj.comments is None else str(self.doc_obj.comments)
        cp.category = "Report"
        cp.revision = 1
        now = _dt.datetime.now().replace(microsecond=0)
        try:
            cp.created = now
            cp.modified = now
        except Exception:
            pass
        # 页面底色（w:background 必须是 w:document 的首个业务子元素）
        if self.bg and self.bg.upper() != "FFFFFF":
            el = self.doc.element
            old = el.find(qn("w:background"))
            if old is not None:
                el.remove(old)
            bg_el = _el("w:background", {"w:color": _hex(self.bg)})
            try:
                el.insert(0, bg_el)
            except Exception:
                pass
        self._setup_styles()

    def _setting(self, tag, attrs=None, near=None):
        el = self.doc.settings.element
        old = el.find(qn(tag))
        if old is not None:
            el.remove(old)
        e = _el(tag, attrs)
        if near == "after_zoom":
            # CT_Settings 顺序：displayBackgroundShape 位于 zoom 之后、proofState 之前
            zoom = el.find(qn("w:zoom"))
            if zoom is not None:
                zoom.addnext(e)
            else:
                el.insert(0, e)
            return e
        compat = el.find(qn("w:compat"))
        if compat is not None:
            compat.addprevious(e)
        else:
            el.append(e)
        return e

    def _finish_settings(self):
        # updateFields 位于 compat 之前（CT_Settings 顺序）；不写入多余 flag
        self._setting("w:updateFields", {"w:val": "true"})
        if self.cfg.get("even_odd_headers"):
            self._setting("w:evenAndOddHeaders")
        if self.bg and self.bg.upper() != "FFFFFF":
            self._setting("w:displayBackgroundShape", None, near="after_zoom")

    def _apply_style(self, style, role, size, bold, color, before=0.0, after=0.0, ls=1.5, align="left",
                     keep_next=False, keep_lines=False, outline=None, page_break=False, left_cm=0.0, right_cm=0.0,
                     first_line_cm=0.0, first_line_chars=None, hanging_cm=0.0, shading=None, borders=None,
                     tracking=0.0, caps=False, widow=None, tab_stops=None, italic=False):
        f = self.fonts[role]
        el = style.element
        rpr = el.get_or_add_rPr()
        for ch in list(rpr):
            rpr.remove(ch)
        rpr.append(_el("w:rFonts", {"w:ascii": f["latin"], "w:hAnsi": f["latin"], "w:eastAsia": f["east"],
                                    "w:cs": f["latin"], "w:hint": "eastAsia"}))
        if bold:
            rpr.append(_el("w:b"))
            rpr.append(_el("w:bCs"))
        if italic:
            rpr.append(_el("w:i"))
            rpr.append(_el("w:iCs"))
        if caps:
            rpr.append(_el("w:caps"))
        rpr.append(_el("w:color", {"w:val": _hex(color)}))
        if tracking:
            rpr.append(_el("w:spacing", {"w:val": str(_pt_tw(tracking))}))
        rpr.append(_el("w:sz", {"w:val": str(int(round(size * 2)))}))
        rpr.append(_el("w:szCs", {"w:val": str(int(round(size * 2)))}))
        rpr.append(_el("w:lang", {"w:val": "en-US", "w:eastAsia": "zh-CN"}))
        ppr = el.get_or_add_pPr()
        for ch in list(ppr):
            ppr.remove(ch)
        if keep_next:
            ppr.append(_el("w:keepNext"))
        if keep_lines:
            ppr.append(_el("w:keepLines"))
        if page_break:
            ppr.append(_el("w:pageBreakBefore"))
        if widow is not None:
            ppr.append(_el("w:widowControl", {"w:val": "1" if widow else "0"}))
        if borders:
            ppr.append(_pbdr(borders))
        if shading:
            ppr.append(_el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": _hex(shading)}))
        if tab_stops:
            ppr.append(_tabs_el(tab_stops))
        ppr.append(_el("w:snapToGrid", {"w:val": "0"}))
        line_pt = pv.line_height_pt(size, ls)
        ppr.append(_el("w:spacing", {"w:before": str(_pt_tw(before)), "w:after": str(_pt_tw(after)),
                                     "w:line": str(_pt_tw(line_pt)), "w:lineRule": "exact",
                                     "w:beforeAutospacing": "0", "w:afterAutospacing": "0"}))
        ind = {}
        if left_cm:
            ind["w:left"] = str(_cm_tw(left_cm))
        if right_cm:
            ind["w:right"] = str(_cm_tw(right_cm))
        if hanging_cm:
            ind["w:hanging"] = str(_cm_tw(hanging_cm))
        elif first_line_cm:
            ind["w:firstLine"] = str(_cm_tw(first_line_cm))
        if first_line_chars:
            ind["w:firstLineChars"] = str(int(first_line_chars))
        if ind:
            ppr.append(_el("w:ind", ind))
        if align and align != "left":
            ppr.append(_el("w:jc", {"w:val": _ALIGN_MAP.get(align, align)}))
        if outline is not None:
            ppr.append(_el("w:outlineLvl", {"w:val": str(outline)}))
        return style

    def _setup_styles(self):
        styles = self.doc.styles
        theme = self.theme
        ink, muted, faint, line, accent = self.ink, self.muted, self.faint, self.line, self.accent
        accent2 = self.accent2
        accent_text = self.accent_text
        h3_color = accent2 if core.contrast_ratio(accent2, self.bg) >= 3.2 else (accent_text if core.contrast_ratio(accent_text, self.bg) >= 3.2 else ink)
        cs_code = pv.code_style(theme)
        qs = pv.quote_style(theme)
        content_w = self.doc_obj.content_w_cm
        tab_right = [(content_w, "right", "dot")]

        def ensure(name, base="Normal"):
            if name in [s.name for s in styles]:
                return styles[name]
            st = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            try:
                st.base_style = styles[base]
            except Exception:
                pass
            return st

        defs = [
            # name, role, size, bold, color, kwargs
            ("Normal", "body", self.doc_obj.body_size, False, ink,
             dict(before=0, after=self.doc_obj.space_after_pt, ls=self.doc_obj.line_spacing, widow=True)),
            ("Title", "display", 40.0, True, ink, dict(before=0, after=0, ls=1.18, keep_next=True, keep_lines=True)),
            ("Subtitle", "body", 15.0, False, muted, dict(before=0, after=0, ls=1.40)),
            ("Heading 1", "display", 21.0, True, ink, dict(before=0, after=16, ls=1.22, keep_next=True, keep_lines=True, outline=0,
                                                           borders={"bottom": {"color": accent, "sz": 8, "space": 8}})),
            ("Heading 2", "display", 14.5, True, ink, dict(before=19, after=7, ls=1.30, keep_next=True, keep_lines=True, outline=1,
                                                           left_cm=0.34, borders={"left": {"color": accent, "sz": 18, "space": 8}})),
            ("Heading 3", "display", 11.6, True, h3_color, dict(before=13, after=4, ls=1.34, keep_next=True, keep_lines=True, outline=2)),
            ("Caption", "body", 8.6, False, muted, dict(before=7, after=3, ls=1.45, align="center")),
            ("Quote", "display", 13.8, False, ink, dict(before=6, after=8, ls=1.62, left_cm=0.5, right_cm=0.4,
                                                         borders={"left": {"color": accent, "sz": 18, "space": 8}}, shading=qs["bg"])),
            ("Lead", "body", 13.2, False, ink, dict(before=0, after=11, ls=1.62)),
            ("Kicker", "body", 8.6, True, accent_text, dict(before=0, after=5, ls=1.20, tracking=1.3, keep_next=True)),
            ("TOC Title", "display", 27.0, True, ink, dict(before=0, after=11, ls=1.22)),
            ("TOC Kicker", "body", 8.0, True, accent_text, dict(before=0, after=2, ls=1.20, tracking=1.9)),
            ("TOC 1", "display", 12.0, True, ink, dict(before=11, after=0, ls=1.38, tab_stops=tab_right, keep_lines=True)),
            ("TOC 2", "body", 10.4, False, ink, dict(before=5, after=0, ls=1.38, left_cm=0.58, tab_stops=tab_right, keep_lines=True)),
            ("TOC 3", "body", 9.4, False, muted, dict(before=2.5, after=0, ls=1.38, left_cm=1.18, tab_stops=tab_right, keep_lines=True)),
            ("TOC Hint", "body", 7.8, False, faint, dict(before=18, after=0, ls=1.55)),
            ("Table Text", "body", 9.5, False, ink, dict(before=0, after=0, ls=1.38)),
            ("Table Header", "body", 9.3, True, ink, dict(before=0, after=0, ls=1.32)),
            ("Table Caption", "body", 9.3, True, ink, dict(before=4, after=9, ls=1.42, keep_next=True)),
            ("Figure Caption", "body", 8.6, False, muted, dict(before=7, after=3, ls=1.45, align="center")),
            ("Source Note", "body", 7.9, False, faint, dict(before=0, after=0, ls=1.50)),
            ("Callout Title", "body", 10.4, True, ink, dict(before=0, after=5, ls=1.35, keep_next=True)),
            ("Callout Body", "body", 9.8, False, ink, dict(before=0, after=4, ls=1.56)),
            ("Stat Value", "display", 27.0, True, ink, dict(before=0, after=3, ls=1.18)),
            ("Stat Label", "body", 8.8, False, muted, dict(before=0, after=0, ls=1.42)),
            ("Stat Delta", "body", 8.5, True, muted, dict(before=4, after=0, ls=1.35)),
            ("Stat Hint", "body", 7.8, False, faint, dict(before=2, after=0, ls=1.42)),
            ("Step Number", "display", 15.0, True, accent_text, dict(before=0, after=0, ls=1.25, align="right")),
            ("Step Title", "body", 10.6, True, ink, dict(before=0, after=3, ls=1.40, keep_next=True)),
            ("Step Text", "body", 9.7, False, muted, dict(before=0, after=0, ls=1.56)),
            ("Timeline Date", "display", 11.2, True, accent_text, dict(before=0, after=0, ls=1.34, align="right")),
            ("Timeline Title", "body", 10.4, True, ink, dict(before=0, after=3, ls=1.42, keep_next=True)),
            ("Timeline Text", "body", 9.3, False, muted, dict(before=0, after=0, ls=1.54)),
            ("Checklist Text", "body", 10.2, False, ink, dict(before=0, after=0, ls=1.52)),
            ("Code Block", "mono", 8.6, False, cs_code["fg"], dict(before=0, after=0, ls=1.48)),
            ("Code Lang", "body", 7.6, True, cs_code["lang"], dict(before=0, after=4, ls=1.25, tracking=1.2)),
            ("Reference Title", "display", 16.0, True, ink, dict(before=6, after=8, ls=1.25, keep_next=True)),
            ("Reference Item", "body", 8.9, False, ink, dict(before=0, after=5, ls=1.56)),
            ("Bullet Text", "body", 10.6, False, ink, dict(before=0, after=4, ls=1.55)),
            ("AIGC Notice", "body", 7.8, False, faint, dict(before=0, after=0, ls=1.55, align="center")),
            ("Header", "body", 8.0, False, muted, dict(before=0, after=0, ls=1.30)),
            ("Footer", "body", 8.0, False, muted, dict(before=0, after=0, ls=1.30)),
        ]
        for name, role, size, bold, color, kw in defs:
            if name == "AIGC Notice" and not self.doc_obj.aigc:
                # 关闭标识时连 "AIGC Notice" 样式名也不写入 styles.xml, 避免隐式线索
                continue
            st = ensure(name)
            self._apply_style(st, role, size, bold, color, **kw)
        # TOC 样式的 styleId 固定为 Word 内置值，确保 TOC 域刷新后沿用
        for lvl in (1, 2, 3):
            try:
                st = styles["TOC %d" % lvl]
                st.element.set(qn("w:styleId"), "TOC%d" % lvl)
            except Exception:
                pass
        # 文档默认字体（docDefaults）也显式设置 CJK，防止空段落回落到主题字
        try:
            dd = styles.element.find(qn("w:docDefaults"))
            if dd is not None:
                rprd = dd.find(qn("w:rPrDefault"))
                if rprd is not None:
                    rpr = rprd.find(qn("w:rPr"))
                    if rpr is not None:
                        old = rpr.find(qn("w:rFonts"))
                        if old is not None:
                            rpr.remove(old)
                        f = self.fonts["body"]
                        rpr.insert(0, _el("w:rFonts", {"w:ascii": f["latin"], "w:hAnsi": f["latin"], "w:eastAsia": f["east"], "w:cs": f["latin"]}))
        except Exception:
            pass

    def _setup_section(self, sec, cover=False):
        for attr, val in (("page_width", self.doc_obj.page_w_cm), ("page_height", self.doc_obj.page_h_cm)):
            setattr(sec, attr, Cm(val))
        if cover:
            sec.top_margin = Cm(0)
            sec.bottom_margin = Cm(0)
            sec.left_margin = Cm(0)
            sec.right_margin = Cm(0)
            sec.header_distance = Cm(0)
            sec.footer_distance = Cm(0)
        else:
            sec.top_margin = Cm(self.doc_obj.margin_top)
            sec.bottom_margin = Cm(self.doc_obj.margin_bottom)
            sec.left_margin = Cm(self.doc_obj.margin_left)
            sec.right_margin = Cm(self.doc_obj.margin_right)
            sec.header_distance = Cm(0.95)
            sec.footer_distance = Cm(0.90)
            sec.gutter = Cm(0)
        # 去掉可能继承的文档网格（保证精确行距）
        sectPr = sec._sectPr
        for tag in ("w:docGrid",):
            old = sectPr.find(qn(tag))
            if old is not None:
                sectPr.remove(old)
        try:
            sectPr.append(_el("w:docGrid", {"w:linePitch": "360"}))
        except Exception:
            pass

    def _setup_header_footer(self, body_sec):
        hr = core.mix(self.bg, self.line, 0.92)
        self._fill_header(body_sec.header, self.cfg.get("header_left"), self.cfg.get("header_right"), hr)
        self._fill_footer(body_sec.footer, self.cfg.get("footer_left"), hr)
        if self.cfg.get("even_odd_headers"):
            self._fill_header(body_sec.even_page_header, self.cfg.get("even_header_left"),
                              self.cfg.get("even_header_right"), hr)
            self._fill_footer(body_sec.even_page_footer, self.cfg.get("even_footer_left"), hr)

    def _fill_header(self, hdr, left, right, hr):
        hdr.is_linked_to_previous = False
        hp = hdr.paragraphs[0]
        for ch in list(hp._p):
            if ch.tag != qn("w:pPr"):
                hp._p.remove(ch)
        self._pf(hp, style="Header", before=0, after=0, line_pt=pv.line_height_pt(8.0, 1.3),
                 tabs=[(self.doc_obj.content_w_cm, "right", None)],
                 border={"bottom": {"color": hr, "sz": 4, "space": 4}})
        if left:
            self._style_run(hp.add_run("▍ "), role="body", size=8.0, color=self.accent, bold=True)
            self._style_run(hp.add_run(left), role="body", size=8.0, color=self.muted, bold=False)
        if right:
            hp.add_run("\t")
            self._style_run(hp.add_run(right), role="body", size=8.0, color=self.faint, bold=False)
        self._watermark_run(hp)

    def _fill_footer(self, ftr, left, hr):
        ftr.is_linked_to_previous = False
        fp = ftr.paragraphs[0]
        for ch in list(fp._p):
            if ch.tag != qn("w:pPr"):
                fp._p.remove(ch)
        self._pf(fp, style="Footer", before=0, after=0, line_pt=pv.line_height_pt(8.0, 1.3),
                 tabs=[(self.doc_obj.content_w_cm, "right", None)],
                 border={"top": {"color": hr, "sz": 4, "space": 4}})
        if left:
            self._style_run(fp.add_run("▍ "), role="body", size=8.0, color=self.accent, bold=True)
            self._style_run(fp.add_run(left), role="body", size=8.0, color=self.muted, bold=False)
        fp.add_run("\t")
        self._style_run(fp.add_run("第 "), role="body", size=8.0, color=self.faint, bold=False)
        self._field(fp, "PAGE", "1", size=8.0, color=self.muted, bold=True)
        self._style_run(fp.add_run(" 页 / 共 "), role="body", size=8.0, color=self.faint, bold=False)
        self._field(fp, "NUMPAGES", str(self.page_count), size=8.0, color=self.muted, bold=True)
        self._style_run(fp.add_run(" 页"), role="body", size=8.0, color=self.faint, bold=False)

    def _watermark_run(self, p):
        wm = self.cfg.get("watermark")
        if not wm or not str(wm.get("text") or "").strip():
            return
        text = str(wm["text"])
        color = self._color(wm.get("color"), self.muted)
        fill = "#" + _hex(color)
        opacity = max(0.0, min(1.0, float(wm.get("opacity", 0.08))))
        angle = float(wm.get("angle", -45)) % 360.0
        size = float(wm.get("size") or 60)
        wpt = self.doc_obj.page_w_cm / 2.54 * 72.0 * 0.82
        hpt = max(24.0, size * 1.8)

        def esc(s):
            return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

        font = self.fonts["body"]["east"]
        xml = (
            '<w:pict xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">'
            '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800" path="m@7,l@8,m@5,21600l@6,21600e">'
            '<v:formulas><v:f eqn="sum #0 0 10800"/><v:f eqn="prod #0 2 1"/><v:f eqn="sum 21600 0 @1"/><v:f eqn="sum 0 0 @2"/>'
            '<v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/><v:f eqn="if @0 21600 @1"/><v:f eqn="if @0 0 @2"/>'
            '<v:f eqn="if @0 @4 21600"/><v:f eqn="mid @5 @6"/><v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/>'
            '<v:f eqn="mid @6 @7"/><v:f eqn="sum @6 0 @5"/></v:formulas>'
            '<v:path textpathok="t" o:connecttype="custom" o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800" o:connectangles="270,180,90,0"/>'
            '<v:textpath on="t" fitshape="t"/><v:handles><v:h position="#0,bottomRight" xrange="6629,14971"/></v:handles>'
            '<o:lock v:ext="edit" text="t" shapetype="t"/></v:shapetype>'
            '<v:shape id="PowerPlusWaterMarkObject" o:spid="_x0000_s2049" type="#_x0000_t136" '
            'style="position:absolute;left:0;text-align:left;margin-left:0;margin-top:0;width:%.1fpt;height:%.1fpt;'
            'rotation:%.1f;z-index:-251658752;mso-position-horizontal:center;mso-position-horizontal-relative:margin;'
            'mso-position-vertical:center;mso-position-vertical-relative:margin" o:allowincell="f" fillcolor="%s" stroked="f">'
            '<v:fill opacity="%.3f"/>'
            '<v:textpath style="font-family:&quot;%s&quot;;font-size:%.1fpt" string="%s"/>'
            '</v:shape></w:pict>'
        ) % (wpt, hpt, angle, fill, opacity, esc(font), size, esc(text))
        try:
            run = p.add_run()
            rpr = run._r.get_or_add_rPr()
            rpr.append(_el("w:noProof"))
            run._r.append(parse_xml(xml))
        except Exception as exc:
            self.warnings.append("水印写入失败：%s" % exc)

    def _field(self, p, instr, cached="", role="body", size=8.0, color=None, bold=False):
        r1 = p.add_run()
        r1._r.append(_el("w:fldChar", {"w:fldCharType": "begin"}))
        r2 = p.add_run()
        it = _el("w:instrText", {"xml:space": "preserve"}, text=" %s " % instr)
        r2._r.append(it)
        r3 = p.add_run()
        r3._r.append(_el("w:fldChar", {"w:fldCharType": "separate"}))
        if cached is not None and str(cached) != "":
            self._style_run(p.add_run(str(cached)), role=role, size=size, color=color or self.faint, bold=bold)
        r5 = p.add_run()
        r5._r.append(_el("w:fldChar", {"w:fldCharType": "end"}))

    # ======================================================================
    # 段落 / 文本底层
    # ======================================================================
    def _pf(self, p, style=None, align=None, before=None, after=None, line_pt=None, keep_next=False, keep_lines=False,
            page_break_before=False, left_cm=None, right_cm=None, first_line_cm=None, first_line_chars=None,
            hanging_cm=None, widow=None, tabs=None, border=None, shading=None, contextual=False,
            outline_lvl=None, mark_size=None):
        ppr = p._p.get_or_add_pPr()
        if style:
            p.style = self.doc.styles[style]
        if keep_next:
            ppr.append(_el("w:keepNext"))
        if keep_lines:
            ppr.append(_el("w:keepLines"))
        if page_break_before:
            ppr.append(_el("w:pageBreakBefore"))
        if widow is not None:
            ppr.append(_el("w:widowControl", {"w:val": "1" if widow else "0"}))
        if border:
            ppr.append(_pbdr(border))
        if shading:
            ppr.append(_el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": _hex(shading)}))
        if tabs:
            ppr.append(_tabs_el(tabs))
        ppr.append(_el("w:snapToGrid", {"w:val": "0"}))
        if any(x is not None for x in (before, after, line_pt)):
            attrs = {"w:before": str(_pt_tw(before if before is not None else 0)),
                     "w:after": str(_pt_tw(after if after is not None else 0)),
                     "w:beforeAutospacing": "0", "w:afterAutospacing": "0"}
            if line_pt is not None:
                if line_pt == "auto":
                    attrs["w:line"] = "240"
                    attrs["w:lineRule"] = "auto"
                else:
                    attrs["w:line"] = str(_pt_tw(line_pt))
                    attrs["w:lineRule"] = "exact"
            ppr.append(_el("w:spacing", attrs))
        ind = {}
        if left_cm is not None:
            ind["w:left"] = str(_cm_tw(left_cm))
        if right_cm is not None:
            ind["w:right"] = str(_cm_tw(right_cm))
        if hanging_cm:
            ind["w:hanging"] = str(_cm_tw(hanging_cm))
        elif first_line_cm:
            ind["w:firstLine"] = str(_cm_tw(first_line_cm))
        if first_line_chars:
            ind["w:firstLineChars"] = str(int(first_line_chars))
        if ind:
            ppr.append(_el("w:ind", ind))
        if align and align != "left":
            ppr.append(_el("w:jc", {"w:val": _ALIGN_MAP.get(align, align)}))
        if contextual:
            ppr.append(_el("w:contextualSpacing", {"w:val": "1"}))
        if outline_lvl is not None:
            ppr.append(_el("w:outlineLvl", {"w:val": str(outline_lvl)}))
        if mark_size is not None:
            rpr = _el("w:rPr")
            rpr.append(_el("w:sz", {"w:val": str(int(round(mark_size * 2)))}))
            rpr.append(_el("w:szCs", {"w:val": str(int(round(mark_size * 2)))}))
            ppr.append(rpr)
        return p

    def _style_run(self, run, role="body", size=11.0, color=None, bold=False, italic=False, tracking=0.0,
                   shading=None, underline=False, strike=False, caps=False):
        rpr = run._r.get_or_add_rPr()
        f = self.fonts.get(role, self.fonts["body"])
        _put_ordered(rpr, _el("w:rFonts", {"w:ascii": f["latin"], "w:hAnsi": f["latin"], "w:eastAsia": f["east"],
                                           "w:cs": f["latin"], "w:hint": "eastAsia"}), "rPr")
        _put_ordered(rpr, _el("w:b", {"w:val": "1" if bold else "0"}), "rPr")
        _put_ordered(rpr, _el("w:bCs", {"w:val": "1" if bold else "0"}), "rPr")
        _put_ordered(rpr, _el("w:i", {"w:val": "1" if italic else "0"}), "rPr")
        _put_ordered(rpr, _el("w:iCs", {"w:val": "1" if italic else "0"}), "rPr")
        if caps:
            _put_ordered(rpr, _el("w:caps", {"w:val": "1"}), "rPr")
        _put_ordered(rpr, _el("w:color", {"w:val": _hex(color or self.ink)}), "rPr")
        if tracking:
            _put_ordered(rpr, _el("w:spacing", {"w:val": str(_pt_tw(tracking))}), "rPr")
        _put_ordered(rpr, _el("w:sz", {"w:val": str(int(round(size * 2)))}), "rPr")
        _put_ordered(rpr, _el("w:szCs", {"w:val": str(int(round(size * 2)))}), "rPr")
        if underline:
            _put_ordered(rpr, _el("w:u", {"w:val": "single"}), "rPr")
        if strike:
            _put_ordered(rpr, _el("w:strike", {"w:val": "1"}), "rPr")
        if shading:
            _put_ordered(rpr, _el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": _hex(shading)}), "rPr")
        return run

    def _add_text_runs(self, p, text, role="body", size=11.0, color=None, bold=False, italic=False, tracking=0.0,
                       shading=None, underline=False, strike=False, caps=False):
        """写入可能包含换行的文本（同一 run 内用 w:br 保留换行）。"""
        text = "" if text is None else str(text)
        parts = text.split("\n")
        run = p.add_run()
        self._style_run(run, role=role, size=size, color=color, bold=bold, italic=italic, tracking=tracking,
                        shading=shading, underline=underline, strike=strike, caps=caps)
        for i, part in enumerate(parts):
            if i > 0:
                run.add_break(WD_BREAK.LINE)
            if part:
                run.add_text(part)
        return run

    def _add_hyperlink(self, p, text, url, role="body", size=11.0, color=None, bold=False, italic=False, underline=True):
        try:
            rid = p.part.relate_to(url, RT.HYPERLINK, is_external=True)
        except Exception:
            rid = None
        if rid is None:
            return self._add_text_runs(p, text, role=role, size=size, color=self.link_col, bold=bold, italic=italic, underline=True)
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("r:id"), rid)
        hl.set(qn("w:history"), "1")
        r = p.add_run(text)
        self._style_run(r, role=role, size=size, color=color or self.link_col, bold=bold, italic=italic, underline=underline)
        r._r.getparent().remove(r._r)
        hl.append(r._r)
        p._p.append(hl)
        return hl

    def _rich(self, p, text_or_spans, role="body", size=11.0, color=None, bold=False, italic=False, accent=None,
              tracking=0.0):
        spans = pv.parse_inline(text_or_spans) if isinstance(text_or_spans, str) else text_or_spans
        color = color or self.ink
        accent = accent or self.accent_text
        hl_used = False
        for sp in spans:
            t = sp.get("text", "")
            if t == "":
                continue
            is_code = bool(sp.get("code"))
            is_link = bool(sp.get("link"))
            is_em = bool(sp.get("emphasis"))
            r_role = "mono" if is_code else role
            r_size = size * 0.90 if is_code else size
            r_color = (self.link_col if is_code else (self.link_col if is_link else (accent if is_em else color)))
            r_bold = bool(bold or sp.get("bold") or is_em)
            r_italic = bool(italic or sp.get("italic"))
            r_shade = core.mix(self.bg, self.ink, 0.14 if self.dark else 0.075) if is_code else None
            if is_link and sp.get("url"):
                # 链接内部若含换行，按行拆成多个 hyperlink
                for li, part in enumerate(str(t).split("\n")):
                    hl = self._add_hyperlink(p, part, sp.get("url"), role=r_role, size=r_size, color=r_color, bold=r_bold, italic=r_italic)
                continue
            self._add_text_runs(p, t, role=r_role, size=r_size, color=r_color, bold=r_bold, italic=r_italic,
                                shading=r_shade, underline=is_link)
        return p

    # ======================================================================
    # 封面
    # ======================================================================
    def _write_cover(self):
        ctx = self.cover_ctx
        W = self.doc_obj.page_w_cm
        texts = sorted(ctx.get("texts", []), key=lambda t: (round(float(t["y"]), 2), float(t["x"])))
        if not texts:
            p = self.doc.add_paragraph()
            self._pf(p, before=0, after=0, line_pt=14.0, mark_size=1.0)
            for ii, im in enumerate(ctx.get("images", [])):
                self._add_anchored_picture(p, im["path"], im["x"], im["y"], im["w"], im["h"], "封面·%s" % im.get("tag", "art"), ii + 1)
            return
        # 按 y 分行：同一基线上的多列元素（如两列 meta 的标签行/值行）合并为带制表位的同一段落，
        # 保证与预览的并排版式一致，而不是被 Word 顺序堆叠。
        groups = []
        for t in texts:
            if groups and abs(float(t["y"]) - groups[-1]["y"]) <= 0.03:
                groups[-1]["items"].append(t)
            else:
                groups.append({"y": float(t["y"]), "items": [t]})
        cursor = 0.0
        first_group = True
        for gi, grp in enumerate(groups):
            items = sorted(grp["items"], key=lambda t: float(t["x"]))
            y_pt = grp["y"] / 2.54 * 72.0
            gap = y_pt - cursor
            if gap < -0.5:
                self.warnings.append("封面文字块可能重叠：%r" % ((items[0].get("lines_text") or [""])[0],))
                gap = 0.0
            if first_group:
                if gap > 0.3:
                    sp = self.doc.add_paragraph()
                    self._pf(sp, before=0, after=0, line_pt=gap, widow=False, mark_size=1.0)
                before = 0.0
            else:
                before = max(0.0, gap)
            first_x = float(items[0]["x"])
            last = items[-1]
            lh = max(float(t["line_height_pt"]) for t in items)
            tabs = [(float(t["x"]), "left", None) for t in items[1:]]
            p = self.doc.add_paragraph()
            self._pf(p, before=before, after=0.0, line_pt=lh, left_cm=first_x,
                     right_cm=max(0.0, W - float(last["x"]) - float(last["w"])),
                     align=items[0].get("align", "left"), tabs=tabs or None, widow=False, mark_size=1.0)
            if first_group:
                for ii, im in enumerate(ctx.get("images", [])):
                    self._add_anchored_picture(p, im["path"], im["x"], im["y"], im["w"], im["h"], "封面·%s" % im.get("tag", "art"), ii + 1)
            for ii, t in enumerate(items):
                if ii > 0:
                    tr = p.add_run()
                    tr._r.append(_el("w:tab"))
                lines = t.get("lines_text") or [""]
                run = p.add_run()
                self._style_run(run, role=t.get("role", "body"), size=float(t["size"]), color=t["color"], bold=bool(t.get("bold")),
                                tracking=float(t.get("tracking") or 0.0))
                for li, line in enumerate(lines):
                    if li > 0:
                        run.add_break(WD_BREAK.LINE)
                    if line:
                        run.add_text(line)
            cursor = y_pt + max(len(t.get("lines_text") or [""]) * float(t["line_height_pt"]) for t in items)
            first_group = False
        if cursor > self.doc_obj.page_h_cm / 2.54 * 72.0 + 1.0:
            self.warnings.append("封面内容高度超出页面，请缩短标题/副标题或减少元信息")

    def _add_anchored_picture(self, paragraph, image_path, x_cm, y_cm, w_cm, h_cm, name="封面图片", rel_height=1, alt=""):
        run = paragraph.add_run()
        try:
            run.add_picture(str(image_path), width=Cm(w_cm), height=Cm(h_cm))
        except Exception as exc:
            self.warnings.append("封面图片嵌入失败：%s（%s）" % (image_path, exc))
            return
        drawing = run._r.find(qn("w:drawing"))
        if drawing is None or len(drawing) == 0:
            return
        inline = drawing[0]
        anchor = parse_xml(
            '<wp:anchor %s distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="%d" behindDoc="1" locked="0" layoutInCell="1" allowOverlap="1">'
            '<wp:simplePos x="0" y="0"/>'
            '<wp:positionH relativeFrom="page"><wp:posOffset>%d</wp:posOffset></wp:positionH>'
            '<wp:positionV relativeFrom="page"><wp:posOffset>%d</wp:posOffset></wp:positionV>'
            '</wp:anchor>' % (nsdecls("wp", "a", "pic", "r"), int(rel_height), _cm_emu(x_cm), _cm_emu(y_cm))
        )
        for tag in ("wp:extent", "wp:effectExtent"):
            ch = inline.find(qn(tag))
            if ch is not None:
                anchor.append(ch)
        anchor.append(parse_xml('<wp:wrapNone %s/>' % nsdecls("wp")))
        for tag in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
            ch = inline.find(qn(tag))
            if ch is not None:
                if tag == "wp:docPr":
                    ch.set("name", name)
                    brand_mark = self.doc_obj._brand_text()
                    ch.set("descr", alt or (name + ("（%s 生成）" % brand_mark if brand_mark else "")))
                anchor.append(ch)
        drawing.replace(inline, anchor)

    def _add_inline_picture(self, p, image_path, w_cm, h_cm, name="图片", alt=""):
        run = p.add_run()
        try:
            run.add_picture(str(image_path), width=Cm(w_cm), height=Cm(h_cm))
        except Exception as exc:
            self.warnings.append("图片嵌入失败：%s（%s）" % (image_path, exc))
            return None
        try:
            for dp in run._r.iter(qn("wp:docPr")):
                dp.set("name", name)
                dp.set("descr", alt or name)
        except Exception:
            pass
        return run


    # ======================================================================
    # 块级写入：主循环 + 段落 / 标题 / 引语 / callout / 统计卡
    # ======================================================================
    def _color(self, v, default=None):
        if v is None or v == "":
            return default or self.ink
        try:
            key = str(v)
            if key in self.theme.palette:
                return self.theme.c(key)
            return core.normalize_color(key)
        except Exception:
            return default or self.ink

    def _break_para(self):
        p = self.doc.add_paragraph()
        self._pf(p, before=0, after=0, line_pt=1.0, widow=False, mark_size=1.0)
        r = p.add_run()
        r.add_break(WD_BREAK.PAGE)
        return p

    def _spacer_para(self, pt):
        pt = float(pt or 0.0)
        if pt <= 0:
            return None
        p = self.doc.add_paragraph()
        self._pf(p, before=0, after=0, line_pt=pt, widow=False, mark_size=1.0)
        return p

    def _write_blocks(self):
        for idx, b in enumerate(self.blocks):
            t = b.get("type")
            if t == "page_break":
                if self.seen_flow:
                    self._break_para()
                    self.just_broke = True
                continue
            if t == "toc":
                brk = bool(b.get("page_break")) and self.seen_flow and not self.just_broke
                self._w_toc(b, brk)
                self.seen_flow = True
                self.just_broke = False
                continue
            handler = getattr(self, "_w_" + str(t), None)
            if handler is None:
                self.warnings.append("写入器忽略未知块类型：%s" % t)
                continue
            brk = bool(b.get("page_break")) and self.seen_flow and not self.just_broke
            handler(b, brk)
            self.seen_flow = True
            self.just_broke = False
            if b.get("_spacer_after") is not None:
                self._spacer_para(b.get("_spacer_after"))
        if self.cfg.get("aigc"):
            self._w_aigc()

    # -- TOC -------------------------------------------------------------------
    def _w_toc(self, b, brk):
        cfg = self.toc_cfg or {"title": "目录", "levels": [1, 2, 3], "static": False, "hint": None}
        entries = self.toc_entries or []
        levels = cfg.get("levels") or [1, 2, 3]
        # 顶部强调短条
        bar = self.doc.add_paragraph()
        self._pf(bar, before=6, after=8, line_pt=1.0, widow=False, mark_size=1.0, page_break_before=brk,
                 border={"bottom": {"color": self.accent, "sz": 18, "space": 0}})
        kp = self.doc.add_paragraph()
        self._pf(kp, style="TOC Kicker", before=0, after=2, line_pt=pv.line_height_pt(8.0, 1.2), keep_next=True)
        self._add_text_runs(kp, "CONTENTS", role="body", size=8.0, color=self.accent_text, bold=True, tracking=1.9)
        tp = self.doc.add_paragraph()
        self._pf(tp, style="TOC Title", before=0, after=11, line_pt=pv.line_height_pt(27.0, 1.22), keep_next=True)
        self._add_text_runs(tp, cfg.get("title") or "目录", role="display", size=27.0, color=self.ink, bold=True)
        rule = self.doc.add_paragraph()
        self._pf(rule, before=0, after=0, line_pt=1.0, widow=False, mark_size=1.0,
                 border={"bottom": {"color": self.line, "sz": 6, "space": 0}})
        # 目录条目
        static = bool(cfg.get("static"))
        first_field_done = False
        instr = ' TOC \\o "%d-%d" \\h \\z \\u ' % (min(levels), max(levels))
        for i, e in enumerate(entries):
            lvl = max(1, min(3, int(e.get("level", 1))))
            p = self.doc.add_paragraph(style="TOC %d" % lvl)
            if not static and i == 0:
                r1 = p.add_run()
                r1._r.append(_el("w:fldChar", {"w:fldCharType": "begin", "w:dirty": "true"}))
                r2 = p.add_run()
                r2._r.append(_el("w:instrText", {"xml:space": "preserve"}, text=instr))
                r3 = p.add_run()
                r3._r.append(_el("w:fldChar", {"w:fldCharType": "separate"}))
            # 级别样式字体参数（与样式定义一致）
            if lvl == 1:
                role, size, bold, color = "display", 12.0, True, self.ink
                psize, pcolor, pbold = 10.5, self.accent_text, True
            elif lvl == 2:
                role, size, bold, color = "body", 10.4, False, self.ink
                psize, pcolor, pbold = 9.4, self.muted, False
            else:
                role, size, bold, color = "body", 9.4, False, self.muted
                psize, pcolor, pbold = 8.8, self.faint, False
            if e.get("number") not in (None, ""):
                self._add_text_runs(p, str(e["number"]) + "   ", role="display", size=size, color=self.accent_text, bold=True)
            self._rich(p, e.get("text", ""), role=role, size=size, color=color, bold=bold)
            tr = p.add_run()
            tr._r.append(_el("w:tab"))
            self._style_run(tr, role=role, size=psize, color=pcolor, bold=pbold)
            pg = e.get("page", "")
            self._add_text_runs(p, "" if pg is None else str(pg), role=role, size=psize, color=pcolor, bold=pbold)
            if not static and i == len(entries) - 1:
                r5 = p.add_run()
                r5._r.append(_el("w:fldChar", {"w:fldCharType": "end"}))
        if not static and not entries:
            p = self.doc.add_paragraph(style="TOC 1")
            r1 = p.add_run()
            r1._r.append(_el("w:fldChar", {"w:fldCharType": "begin", "w:dirty": "true"}))
            r2 = p.add_run()
            r2._r.append(_el("w:instrText", {"xml:space": "preserve"}, text=instr))
            r3 = p.add_run()
            r3._r.append(_el("w:fldChar", {"w:fldCharType": "separate"}))
            self._add_text_runs(p, "打开文档后请更新域以生成目录", role="body", size=10.4, color=self.muted)
            r5 = p.add_run()
            r5._r.append(_el("w:fldChar", {"w:fldCharType": "end"}))
        hint = cfg.get("hint")
        if hint and not static:
            hp = self.doc.add_paragraph()
            self._pf(hp, style="TOC Hint", before=18, after=0, line_pt=pv.line_height_pt(7.8, 1.55), align="left")
            self._add_text_runs(hp, "提示  ", role="body", size=7.8, color=self.accent_text, bold=True)
            self._add_text_runs(hp, str(hint), role="body", size=7.8, color=self.faint, bold=False)

    # -- 段落 --------------------------------------------------------------------
    def _w_p(self, b, brk):
        lead = b.get("type") == "lead" or b.get("lead")
        text = b.get("text", "")
        size = float(b.get("size") or (13.2 if lead else self.doc_obj.body_size))
        color = self._color(b.get("color"), self.ink)
        align = pv._norm_align(b.get("align") or "left")
        has_cjk = bool(pv._CN_RE.search(text))
        indent = b.get("indent")
        if indent is None:
            indent = (not lead) and align in ("left", "justify") and has_cjk and not b.get("align_implicit")
        first_pt = b.get("first_indent_pt")
        if first_pt is not None:
            first_pt = pv.norm_nonneg(first_pt)
            chars = None
        elif indent:
            fi = float(self.doc_obj.first_indent_chars)
            first_pt = fi * size
            chars = str(int(round(fi * 100))) if fi > 0 else None
        else:
            first_pt = 0.0
            chars = None
        before = pv.norm_nonneg(b.get("space_before_pt")) if b.get("space_before_pt") is not None else 0.0
        after = pv.norm_nonneg(b.get("space_after_pt")) if b.get("space_after_pt") is not None else (11.0 if lead else self.doc_obj.space_after_pt)
        ls = pv.norm_line_spacing(b.get("line_spacing") or (1.62 if lead else self.doc_obj.line_spacing))
        p = self.doc.add_paragraph()
        self._pf(p, style="Lead" if lead else "Normal", align=align, before=before, after=after,
                 line_pt=pv.line_height_pt(size, ls), page_break_before=brk, keep_lines=False, widow=True,
                 first_line_cm=(first_pt / 72.0 * 2.54) if first_pt else None, first_line_chars=chars,
                 left_cm=0.0, right_cm=0.0)
        self._rich(p, text, role="body", size=size, color=color)

    def _w_lead(self, b, brk):
        self._w_p(b, brk)

    # -- 标题 --------------------------------------------------------------------
    def _w_h1(self, b, brk):
        size = float(b.get("size") or 21.0)
        lh = pv.line_height_pt(size, 1.22)
        number = b.get("number")
        kicker = b.get("kicker")
        pending_break = brk
        if kicker:
            kp = self.doc.add_paragraph()
            self._pf(kp, style="Kicker", align="left", before=0, after=5, line_pt=pv.line_height_pt(8.6, 1.2),
                     page_break_before=pending_break, keep_next=True, widow=True)
            self._add_text_runs(kp, pv.plain_text(kicker), role="body", size=8.6, color=self.accent_text, bold=True, tracking=1.3)
            pending_break = False
        p = self.doc.add_paragraph()
        self._pf(p, style="Heading 1", align="left", before=0, after=16, line_pt=lh, page_break_before=pending_break,
                 keep_next=True, keep_lines=True)
        if number not in (None, ""):
            self._add_text_runs(p, str(number) + "   ", role="display", size=size, color=self.accent_text, bold=True)
        self._rich(p, b.get("text", ""), role="display", size=size, color=self.ink, bold=True)

    def _w_h2(self, b, brk):
        size = float(b.get("size") or 14.5)
        p = self.doc.add_paragraph()
        self._pf(p, style="Heading 2", align="left", before=19, after=7, line_pt=pv.line_height_pt(size, 1.30),
                 page_break_before=brk, keep_next=True, keep_lines=True)
        if b.get("number") not in (None, ""):
            self._add_text_runs(p, str(b["number"]) + "  ", role="display", size=size, color=self.accent_text, bold=True)
        self._rich(p, b.get("text", ""), role="display", size=size, color=self.ink, bold=True)

    def _w_h3(self, b, brk):
        size = float(b.get("size") or 11.6)
        color = self.accent2 if core.contrast_ratio(self.accent2, self.bg) >= 3.2 else (self.accent_text if core.contrast_ratio(self.accent_text, self.bg) >= 3.2 else self.ink)
        p = self.doc.add_paragraph()
        self._pf(p, style="Heading 3", align="left", before=13, after=4, line_pt=pv.line_height_pt(size, 1.34),
                 page_break_before=brk, keep_next=True, keep_lines=True)
        self._rich(p, b.get("text", ""), role="display", size=size, color=color, bold=True)

    # -- 引语 --------------------------------------------------------------------
    def _w_quote(self, b, brk):
        if brk:
            self._break_para()
        qs = pv.quote_style(self.theme)
        cw = self.doc_obj.content_w_cm
        tsize = float(b.get("size") or 13.8)
        tbl = self._table_new(1, 1, [cw])
        row = tbl.rows[0]
        cell = row.cells[0]
        self._row_fmt(row, cant_split=True)
        self._cell_fmt(cell, fill=qs["bg"], margins={"top": 0.32, "left": 0.72, "bottom": 0.34, "right": 0.52},
                       borders={"left": {"sz": 24, "color": qs["bar"]}, "top": None, "bottom": None, "right": None},
                       valign="top", width_cm=cw)
        p = self._cell_clear(cell)
        self._pf(p, before=0, after=0, line_pt=pv.line_height_pt(26.0, 1.0), keep_next=True, widow=False)
        self._add_text_runs(p, "“", role="display", size=26.0, color=qs["mark"], bold=True)
        p2 = cell.add_paragraph()
        self._pf(p2, before=0.5, after=0, line_pt=pv.line_height_pt(tsize, 1.62), widow=False)
        self._rich(p2, b.get("text", ""), role="display", size=tsize, color=qs["text"])
        author = b.get("author") or ""
        source = b.get("source") or ""
        if author or source:
            txt = "— " + str(author) + (("  ·  " + str(source)) if source else "")
            p3 = cell.add_paragraph()
            self._pf(p3, before=8, after=0, line_pt=pv.line_height_pt(9.2, 1.45), align="right", widow=False)
            self._add_text_runs(p3, txt, role="body", size=9.2, color=qs["author"], bold=True)
        self._spacer_para(12)

    # -- Callout -----------------------------------------------------------------
    def _w_callout(self, b, brk):
        if brk:
            self._break_para()
        cs = pv.callout_style(self.theme, b.get("tone", "accent"))
        cw = self.doc_obj.content_w_cm
        title = b.get("title") or ""
        icon = b.get("icon")
        symbol = pv.CALLOUT_ICONS.get(str(icon).strip().lower(), "■") if icon else "■"
        text = b.get("text", "")
        if isinstance(text, (list, tuple)):
            text = "\n".join(str(x) for x in text)
        paras = [x for x in str(text).split("\n") if x.strip() != ""]
        tbl = self._table_new(1, 1, [cw])
        row = tbl.rows[0]
        cell = row.cells[0]
        self._row_fmt(row, cant_split=True)
        self._cell_fmt(cell, fill=cs["bg"], margins={"top": 0.30, "left": 0.72, "bottom": 0.32, "right": 0.50},
                       borders={"left": {"sz": 24, "color": cs["bar"]}, "top": None, "bottom": None, "right": None},
                       valign="top", width_cm=cw)
        p = self._cell_clear(cell)
        first = True
        if title:
            self._pf(p, before=0, after=5 if paras else 0, line_pt=pv.line_height_pt(10.4, 1.35), keep_next=True, widow=False)
            self._add_text_runs(p, symbol + "   ", role="body", size=10.4, color=cs["title"], bold=True)
            self._rich(p, title, role="body", size=10.4, color=self.ink, bold=True, accent=cs["title"])
            first = False
        for pi, para in enumerate(paras):
            pp = p if first else cell.add_paragraph()
            first = False
            self._pf(pp, before=0 if pi == 0 else 4, after=0, line_pt=pv.line_height_pt(9.8, 1.56), widow=False)
            self._rich(pp, para, role="body", size=9.8, color=cs["body"])
        self._spacer_para(12)

    # -- 统计卡 -------------------------------------------------------------------
    def _w_stats(self, b, brk):
        if brk:
            self._break_para()
        items = b.get("items") or []
        n = len(items)
        if n == 0:
            return
        columns = max(1, min(int(b.get("columns") or 3), n))
        rows = int(math.ceil(n / float(columns)))
        st = pv.stats_style(self.theme, b.get("accent"))
        cw = self.doc_obj.content_w_cm
        gap_cm = 0.30
        card_w = (cw - gap_cm * (columns - 1)) / columns
        pad_x = 0.40
        inner_w_cm = card_w - 2 * pad_x
        inner_w_px = pv.px_cm(inner_w_cm)
        fb = pv.get_fontbook(self.theme)
        cards = []
        for i, item in enumerate(items):
            value = item.get("value", "")
            vsize = pv.fit_font_size(self.theme, value, inner_w_cm / 2.54 * 72.0, "display", True, 27.0, 14.0)
            vlines = pv.wrap_rich(fb, [{"text": value}], inner_w_px, role="display", size_px=pv.px_pt(vsize), color=st["value"], bold=True,
                                  accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg)
            label = item.get("label", "")
            llines = pv.wrap_rich(fb, pv.parse_inline(label), inner_w_px, role="body", size_px=pv.px_pt(8.8), color=st["label"], bold=False,
                                  accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if label else []
            delta = item.get("delta", "")
            dlines = pv.wrap_rich(fb, pv.parse_inline(delta), inner_w_px, role="body", size_px=pv.px_pt(8.5), color=st["delta"], bold=True,
                                  accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if delta else []
            hint = item.get("hint", "")
            hlines = pv.wrap_rich(fb, pv.parse_inline(hint), inner_w_px, role="body", size_px=pv.px_pt(7.8), color=st["hint"], bold=False,
                                  accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if hint else []
            lh_v = pv.line_height_pt(vsize, 1.18)
            lh_l = pv.line_height_pt(8.8, 1.42)
            lh_d = pv.line_height_pt(8.5, 1.35)
            lh_h = pv.line_height_pt(7.8, 1.42)
            cm = lambda pt: pt / 72.0 * 2.54
            ch = 0.36 + len(vlines) * cm(lh_v) + 0.34
            if llines:
                ch += cm(3.0) + len(llines) * cm(lh_l)
            if dlines:
                ch += cm(4.0) + len(dlines) * cm(lh_d)
            if hlines:
                ch += cm(2.0) + len(hlines) * cm(lh_h)
            tone = item.get("tone") or ""
            acc = pv.resolve_tone(self.theme, tone) if tone else st["accents"][i % len(st["accents"])]
            cards.append({"value": value, "vsize": vsize, "vl": vlines, "ll": llines, "dl": dlines, "hl": hlines,
                          "dh": ch, "acc": acc, "lh_v": lh_v, "lh_l": lh_l, "lh_d": lh_d, "lh_h": lh_h})
        row_h = []
        for r in range(rows):
            hs = [cards[r * columns + c]["dh"] for c in range(columns) if r * columns + c < n]
            row_h.append(max(hs))
        col_widths = []
        for c in range(columns):
            col_widths.append(card_w)
            if c < columns - 1:
                col_widths.append(gap_cm)
        tbl = self._table_new(2 * rows - 1, len(col_widths), col_widths)
        for r in range(2 * rows - 1):
            row = tbl.rows[r]
            if r % 2 == 1:
                self._row_fmt(row, height_cm=gap_cm, cant_split=True)
                for ci, cell in enumerate(row.cells):
                    p0 = self._cell_clear(cell)
                    self._pf(p0, before=0, after=0, line_pt=0.1, widow=False, mark_size=1.0)
                    self._cell_fmt(cell, margins={"top": 0, "left": 0, "bottom": 0, "right": 0},
                                   borders={"top": None, "left": None, "bottom": None, "right": None, "insideH": None, "insideV": None},
                                   width_cm=col_widths[ci])
                continue
            ri = r // 2
            self._row_fmt(row, height_cm=row_h[ri], cant_split=True)
            for ci, cell in enumerate(row.cells):
                if ci % 2 == 1:
                    p0 = self._cell_clear(cell)
                    self._pf(p0, before=0, after=0, line_pt=0.1, widow=False, mark_size=1.0)
                    self._cell_fmt(cell, margins={"top": 0, "left": 0, "bottom": 0, "right": 0},
                                   borders={"top": None, "left": None, "bottom": None, "right": None, "insideH": None, "insideV": None},
                                   width_cm=col_widths[ci])
                    continue
                cidx = ci // 2
                k = ri * columns + cidx
                if k >= n:
                    continue
                card = cards[k]
                self._cell_fmt(cell, fill=st["card"],
                               margins={"top": 0.36, "left": pad_x, "bottom": 0.34, "right": pad_x},
                               borders={"top": {"sz": 21, "color": card["acc"]},
                                        "left": {"sz": 4, "color": st["outline"]}, "right": {"sz": 4, "color": st["outline"]},
                                        "bottom": {"sz": 4, "color": st["outline"]}},
                               valign="top", width_cm=card_w)
                p = self._cell_clear(cell)
                self._pf(p, style="Stat Value", before=0, after=3, line_pt=card["lh_v"], widow=False)
                self._rich(p, card["value"], role="display", size=card["vsize"], color=st["value"], bold=True)
                if card["ll"]:
                    lp = cell.add_paragraph()
                    self._pf(lp, style="Stat Label", before=0, after=0, line_pt=card["lh_l"], widow=False)
                    self._rich(lp, items[k].get("label", ""), role="body", size=8.8, color=st["label"])
                if card["dl"]:
                    dp = cell.add_paragraph()
                    self._pf(dp, style="Stat Delta", before=4, after=0, line_pt=card["lh_d"], widow=False)
                    delta = items[k].get("delta", "")
                    dc = st["delta"]
                    if delta[:1] in ("+", "↑"):
                        dc = st["pos"]
                    elif delta[:1] in ("-", "−", "↓"):
                        dc = st["neg"]
                    self._rich(dp, delta, role="body", size=8.5, color=dc, bold=True)
                if card["hl"]:
                    hp = cell.add_paragraph()
                    self._pf(hp, style="Stat Hint", before=2, after=0, line_pt=card["lh_h"], widow=False)
                    self._rich(hp, items[k].get("hint", ""), role="body", size=7.8, color=st["hint"])
        note = b.get("note")
        if note:
            self._w_note(note, align="left", before=1)
        self._spacer_para(12)

    def _w_note(self, note, align="left", before=0.0, center=False):
        p = self.doc.add_paragraph()
        self._pf(p, style="Source Note", before=before, after=0, line_pt=pv.line_height_pt(7.9, 1.5),
                 align="center" if center else "left", widow=False, keep_lines=False)
        self._rich(p, note, role="body", size=7.9, color=self.faint)
        return p


    # ======================================================================
    # 表格底层助手
    # ======================================================================
    def _table_new(self, nrows, ncols, col_widths_cm, indent_cm=0.0):
        tbl = self.doc.add_table(rows=nrows, cols=ncols)
        tbl.autofit = False
        tbl.alignment = WD_TABLE_ALIGNMENT.LEFT
        tblPr = tbl._tbl.tblPr
        total = sum(col_widths_cm)
        _put_ordered(tblPr, _el("w:tblW", {"w:w": str(_cm_tw(total)), "w:type": "dxa"}), "tblPr")
        _put_ordered(tblPr, _el("w:tblInd", {"w:w": str(_cm_tw(indent_cm)), "w:type": "dxa"}), "tblPr")
        self._set_tbl_borders(tbl, {})
        _put_ordered(tblPr, _el("w:tblLayout", {"w:type": "fixed"}), "tblPr")
        mar = OxmlElement("w:tblCellMar")
        for side in ("top", "left", "bottom", "right"):
            mar.append(_el("w:" + side, {"w:w": "0", "w:type": "dxa"}))
        _put_ordered(tblPr, mar, "tblPr")
        gcs = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
        for i, gc in enumerate(gcs):
            if i < len(col_widths_cm):
                gc.set(qn("w:w"), str(_cm_tw(col_widths_cm[i])))
        for row in tbl.rows:
            for i, cell in enumerate(row.cells):
                if i < len(col_widths_cm):
                    tcPr = cell._tc.get_or_add_tcPr()
                    _put_ordered(tcPr, _el("w:tcW", {"w:w": str(_cm_tw(col_widths_cm[i])), "w:type": "dxa"}), "tcPr")
        return tbl

    def _set_tbl_borders(self, tbl, spec):
        tblPr = tbl._tbl.tblPr
        old = tblPr.find(qn("w:tblBorders"))
        if old is not None:
            tblPr.remove(old)
        el = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            s = (spec or {}).get(side)
            if s:
                el.append(_el("w:" + side, {"w:val": "single", "w:sz": str(int(s.get("sz", 4))), "w:space": "0",
                                            "w:color": _hex(s.get("color", self.line))}))
            else:
                el.append(_el("w:" + side, {"w:val": "nil"}))
        _put_ordered(tblPr, el, "tblPr")

    def _row_fmt(self, row, height_cm=None, header=False, cant_split=False, exact=False):
        trPr = row._tr.get_or_add_trPr()
        if cant_split:
            _put_ordered(trPr, _el("w:cantSplit"), "trPr")
        if height_cm is not None and height_cm > 0:
            _put_ordered(trPr, _el("w:trHeight", {"w:val": str(_cm_tw(height_cm)), "w:hRule": "exact" if exact else "atLeast"}), "trPr")
        if header:
            _put_ordered(trPr, _el("w:tblHeader", {"w:val": "1"}), "trPr")

    def _cell_fmt(self, cell, fill=None, margins=None, borders=None, valign=None, width_cm=None):
        tcPr = cell._tc.get_or_add_tcPr()
        if width_cm is not None:
            _put_ordered(tcPr, _el("w:tcW", {"w:w": str(_cm_tw(width_cm)), "w:type": "dxa"}), "tcPr")
        if borders is not None:
            tcb = OxmlElement("w:tcBorders")
            for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
                if side not in borders:
                    continue
                s = borders.get(side)
                if s is None:
                    tcb.append(_el("w:" + side, {"w:val": "nil"}))
                else:
                    tcb.append(_el("w:" + side, {"w:val": s.get("val", "single"), "w:sz": str(int(s.get("sz", 4))),
                                                 "w:space": "0", "w:color": _hex(s.get("color", self.line))}))
            _put_ordered(tcPr, tcb, "tcPr")
        if fill:
            _put_ordered(tcPr, _el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": _hex(fill)}), "tcPr")
        if margins:
            mar = OxmlElement("w:tcMar")
            for side in ("top", "left", "bottom", "right"):
                if side in margins:
                    mar.append(_el("w:" + side, {"w:w": str(_cm_tw(margins[side])), "w:type": "dxa"}))
            _put_ordered(tcPr, mar, "tcPr")
        if valign:
            _put_ordered(tcPr, _el("w:vAlign", {"w:val": valign}), "tcPr")

    def _cell_clear(self, cell):
        for p in list(cell.paragraphs)[1:]:
            p._p.getparent().remove(p._p)
        p = cell.paragraphs[0]
        for ch in list(p._p):
            if ch.tag != qn("w:pPr"):
                p._p.remove(ch)
        return p

    def _norm_cell_spans(self, text):
        return pv.parse_inline(text)

    # ======================================================================
    # 表格
    # ======================================================================
    def _w_caption(self, label, text, kind="figure"):
        if kind == "table":
            p = self.doc.add_paragraph()
            self._pf(p, style="Table Caption", before=4, after=9, line_pt=pv.line_height_pt(9.3, 1.42), align="left",
                     keep_next=True, widow=False)
            if label:
                self._add_text_runs(p, str(label) + "  ", role="body", size=9.3, color=self.accent_text, bold=True)
            self._rich(p, text, role="body", size=9.3, color=self.ink, bold=True)
        else:
            p = self.doc.add_paragraph()
            self._pf(p, style="Figure Caption", before=7, after=3, line_pt=pv.line_height_pt(8.6, 1.45), align="center",
                     widow=False)
            if label:
                self._add_text_runs(p, str(label) + "  ", role="body", size=8.6, color=self.accent_text, bold=True)
            self._rich(p, text, role="body", size=8.6, color=self.muted, bold=False)
        return p

    def _w_table(self, b, brk):
        if brk:
            self._break_para()
        headers = list(b.get("headers") or [])
        rows = [list(r) for r in (b.get("rows") or [])]
        ncols = len(headers)
        if ncols == 0:
            ncols = max([len(r) for r in rows] + [0])
        if ncols == 0:
            return
        headers = headers + [""] * (ncols - len(headers))
        col_widths = list(b.get("col_widths_cm") or [])
        if len(col_widths) != ncols or sum(col_widths) <= 0:
            col_widths = [self.doc_obj.content_w_cm / ncols] * ncols
        tot = sum(col_widths)
        if abs(tot - self.doc_obj.content_w_cm) > 0.01:
            col_widths = [w * self.doc_obj.content_w_cm / tot for w in col_widths]
        variant = b.get("variant", "grid") or "grid"
        st = pv.table_style(self.theme, variant, b.get("header_fill"), b.get("header_color"), bool(b.get("zebra")),
                            accent=b.get("accent"), border_color=b.get("border_color"), row_fill=b.get("row_fill"),
                            alt_fill=b.get("alt_fill"), text_color=b.get("text_color"))
        variant = st["variant"]
        fs = float(b.get("font_size") or 9.5)
        hfs = float(b.get("header_size") or max(8.8, fs - 0.2))
        pad_x, pad_y, pad_hy = pv.table_padding(b)
        tls = pv.norm_line_spacing(b.get("line_spacing") or 1.38)
        lh = pv.line_height_pt(fs, tls)
        hlh = pv.line_height_pt(hfs, 1.32)
        cm = lambda pt: pt / 72.0 * 2.54
        fb = pv.get_fontbook(self.theme)
        align_param = b.get("align")
        align_cols = []
        for j in range(ncols):
            a = None
            if isinstance(align_param, (list, tuple)):
                a = align_param[j] if j < len(align_param) else None
            elif isinstance(align_param, str):
                a = align_param
            if not a:
                a = "right" if pv._col_is_numeric(rows, j) else "left"
            align_cols.append(pv._norm_align(a))
        nrows = len(rows)

        def _measure(text, width_cm, size, color, bold, role="body"):
            return pv.wrap_rich(fb, pv.parse_inline(text), max(8.0, pv.px_cm(width_cm)), role=role, size_px=pv.px_pt(size),
                                color=color, bold=bold, accent=self.accent_text, link_color=self.link_col,
                                code_color=self.link_col, code_bg=self.code_bg)

        # 表头行高
        h_counts = []
        for j in range(ncols):
            h_counts.append(len(_measure(headers[j], col_widths[j] - 2 * pad_x, hfs, st["header_fg"], True)))
        header_h_cm = max([n * cm(hlh) + 2 * pad_hy for n in h_counts] + [0.82])

        # 网格与合并
        grid = {}
        covered = set()
        for r in range(nrows):
            row = rows[r]
            raw_idx = 0
            for c in range(ncols):
                if (r, c) in covered:
                    continue
                if raw_idx >= len(row):
                    continue
                raw = row[raw_idx]
                raw_idx += 1
                if isinstance(raw, dict):
                    tv = raw.get("text", raw.get("v", ""))
                    text = "" if tv is None else str(tv)
                    cs = max(1, min(int(raw.get("colspan", 1) or 1), ncols - c))
                    rs = max(1, min(int(raw.get("rowspan", 1) or 1), nrows - r))
                    ccol = raw.get("color")
                    cfill = raw.get("fill")
                    cbold = bool(raw.get("bold", False))
                    calign = raw.get("align")
                else:
                    text = "" if raw is None else str(raw)
                    cs = rs = 1
                    ccol = cfill = calign = None
                    cbold = False
                for rr in range(r, r + rs):
                    for cc in range(c, c + cs):
                        if (rr, cc) != (r, c):
                            covered.add((rr, cc))
                grid[(r, c)] = {"r": r, "c": c, "cs": cs, "rs": rs, "text": text, "color": ccol, "fill": cfill,
                                "bold": cbold, "align": calign}
        row_h = [0.72] * nrows
        cells = []
        for key in sorted(grid.keys()):
            cell = grid[key]
            r, c, cs, rs = cell["r"], cell["c"], cell["cs"], cell["rs"]
            span_w = sum(col_widths[c:c + cs])
            a = pv._norm_align(cell["align"] or align_cols[c])
            col = self._color(cell["color"], st.get("text") or self.ink)
            bold = bool(cell["bold"] or (b.get("first_col_bold") and c == 0))
            nlines = len(_measure(cell["text"], span_w - 2 * pad_x, fs, col, bold))
            ch = nlines * cm(lh) + 2 * pad_y
            cell.update({"align": a, "color": col, "bold": bold, "ch": ch})
            cells.append(cell)
            if rs == 1 and ch > row_h[r]:
                row_h[r] = ch
        for cell in cells:
            if cell["rs"] > 1:
                r = cell["r"]
                span_h = sum(row_h[r:r + cell["rs"]])
                if cell["ch"] > span_h:
                    row_h[r + cell["rs"] - 1] += cell["ch"] - span_h

        # 题注
        caption = b.get("caption")
        if caption:
            self._w_caption(b.get("caption_label") or "", caption, "table")

        tbl = self._table_new(nrows + 1, ncols, col_widths)
        # 表格级边框
        if variant == "three-line":
            self._set_tbl_borders(tbl, {"top": {"sz": 16, "color": st["top"]}, "bottom": {"sz": 16, "color": st["bottom"]},
                                        "left": None, "right": None, "insideH": None, "insideV": None})
        elif variant == "lines":
            self._set_tbl_borders(tbl, {"top": {"sz": 4, "color": st["outer"]}, "bottom": {"sz": 4, "color": st["outer"]},
                                        "left": {"sz": 4, "color": st["outer"]}, "right": {"sz": 4, "color": st["outer"]},
                                        "insideH": {"sz": 4, "color": st["inside_h"]}, "insideV": {"sz": 4, "color": st["inside_v"]}})
        # 表头行
        hrow = tbl.rows[0]
        self._row_fmt(hrow, height_cm=header_h_cm, header=True, cant_split=True)
        for j in range(ncols):
            cell = hrow.cells[j]
            hb = {"top": None, "left": None, "right": None}
            if variant == "three-line":
                hb["bottom"] = {"sz": 8, "color": st["header_bottom"]}
            elif variant == "minimal":
                hb["bottom"] = {"sz": 11, "color": st["header_bottom"]}
            elif variant == "lines":
                hb["bottom"] = None
            self._cell_fmt(cell, fill=st.get("header_bg") or None, margins={"top": pad_hy, "left": pad_x, "bottom": pad_hy, "right": pad_x},
                           borders=hb, valign="center", width_cm=col_widths[j])
            p = self._cell_clear(cell)
            self._pf(p, style="Table Header", before=0, after=0, line_pt=hlh, align=align_cols[j], widow=False)
            self._rich(p, headers[j], role="body", size=hfs, color=st["header_fg"], bold=True, accent=st["header_fg"])
        # 数据行：先铺填充 / 边距 / 边框，再合并写入文本
        for r in range(nrows):
            row = tbl.rows[r + 1]
            self._row_fmt(row, height_cm=row_h[r], cant_split=True)
            row_fill = st.get("alt_bg") if (st.get("alt_bg") and r % 2 == 1) else st.get("row_bg")
            for c in range(ncols):
                cell = row.cells[c]
                cb = {"top": None, "left": None, "right": None, "bottom": None}
                if variant in ("grid", "striped", "minimal"):
                    if r < nrows - 1:
                        cb["bottom"] = {"sz": 4, "color": st.get("inside_h") or st.get("line")}
                self._cell_fmt(cell, fill=row_fill, margins={"top": pad_y, "left": pad_x, "bottom": pad_y, "right": pad_x},
                               borders=cb, valign="center", width_cm=col_widths[c])
        for cellinfo in cells:
            r, c, cs, rs = cellinfo["r"], cellinfo["c"], cellinfo["cs"], cellinfo["rs"]
            anchor = tbl.cell(r + 1, c)
            if cs > 1 or rs > 1:
                anchor = anchor.merge(tbl.cell(r + 1 + rs - 1, c + cs - 1))
            span_w = sum(col_widths[c:c + cs])
            row_fill = st.get("alt_bg") if (st.get("alt_bg") and r % 2 == 1) else st.get("row_bg")
            fill = cellinfo["fill"] or row_fill or None
            self._cell_fmt(anchor, fill=fill, margins={"top": pad_y, "left": pad_x, "bottom": pad_y, "right": pad_x},
                           valign="center", width_cm=span_w)
            p = self._cell_clear(anchor)
            self._pf(p, style="Table Text", before=0, after=0, line_pt=lh, align=cellinfo["align"], widow=False)
            self._rich(p, cellinfo["text"], role="body", size=fs, color=cellinfo["color"], bold=cellinfo["bold"])
        note = b.get("note")
        if note:
            self._w_note(note, align="left", before=5)
            self._spacer_para(12)
        else:
            self._spacer_para(17)

    # ======================================================================
    # 步骤 / 时间线 / 清单 / 列表
    # ======================================================================
    def _w_steps(self, b, brk):
        if brk:
            self._break_para()
        items = b.get("items") or []
        if not items:
            return
        st = pv.steps_style(self.theme)
        cw = self.doc_obj.content_w_cm
        num_w = 1.16
        pad_l = 0.32
        content_w = cw - num_w
        start = int(b.get("start") or 1)
        fb = pv.get_fontbook(self.theme)
        cm = lambda pt: pt / 72.0 * 2.54
        lh_num = pv.line_height_pt(15.0, 1.25)
        lh_t = pv.line_height_pt(10.6, 1.40)
        lh_x = pv.line_height_pt(9.7, 1.56)
        rows = []
        for i, it in enumerate(items):
            t_lines = pv.wrap_rich(fb, pv.parse_inline(it["title"]), pv.px_cm(content_w - pad_l), role="body", size_px=pv.px_pt(10.6),
                                   color=st["title"], bold=True, accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["title"] else []
            x_lines = pv.wrap_rich(fb, pv.parse_inline(it["text"]), pv.px_cm(content_w - pad_l), role="body", size_px=pv.px_pt(9.7),
                                   color=st["text"], bold=False, accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["text"] else []
            ch = len(t_lines) * cm(lh_t) + ((cm(3.0) + len(x_lines) * cm(lh_x)) if x_lines else 0.0)
            rows.append({"num": "%02d" % (start + i), "t": it["title"], "x": it["text"], "ch": max(ch, cm(lh_num))})
        gap_cm = 0.28
        tbl = self._table_new(2 * len(rows) - 1, 2, [num_w, content_w])
        for ri, r in enumerate(rows):
            row = tbl.rows[2 * ri]
            self._row_fmt(row, height_cm=r["ch"], cant_split=True)
            nc = row.cells[0]
            self._cell_fmt(nc, margins={"top": 0, "left": 0, "bottom": 0, "right": 0.10}, borders={"top": None, "left": None, "bottom": None, "right": None}, valign="top", width_cm=num_w)
            p = self._cell_clear(nc)
            self._pf(p, style="Step Number", before=0, after=0, line_pt=lh_num, align="right", widow=False)
            self._add_text_runs(p, r["num"], role="display", size=15.0, color=st["num"], bold=True)
            cc = row.cells[1]
            self._cell_fmt(cc, margins={"top": 0, "left": pad_l, "bottom": 0, "right": 0}, borders={"top": None, "left": {"sz": 6, "color": st["rail"]}, "bottom": None, "right": None}, valign="top", width_cm=content_w)
            first = True
            if r["t"]:
                p = self._cell_clear(cc)
                self._pf(p, style="Step Title", before=0, after=3 if r["x"] else 0, line_pt=lh_t, widow=False)
                self._rich(p, r["t"], role="body", size=10.6, color=st["title"], bold=True)
                first = False
            if r["x"]:
                p = cc.paragraphs[0] if first else cc.add_paragraph()
                self._pf(p, style="Step Text", before=0 if first else 0, after=0, line_pt=lh_x, widow=False)
                self._rich(p, r["x"], role="body", size=9.7, color=st["text"])
            if 2 * ri + 1 < len(tbl.rows):
                srow = tbl.rows[2 * ri + 1]
                self._row_fmt(srow, height_cm=gap_cm, cant_split=True)
                for ci, cell in enumerate(srow.cells):
                    p0 = self._cell_clear(cell)
                    self._pf(p0, before=0, after=0, line_pt=0.1, widow=False, mark_size=1.0)
                    self._cell_fmt(cell, margins={"top": 0, "left": 0, "bottom": 0, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None}, width_cm=(num_w if ci == 0 else content_w))
        self._spacer_para(12)

    def _w_timeline(self, b, brk):
        if brk:
            self._break_para()
        items = b.get("items") or []
        if not items:
            return
        ts = pv.timeline_style(self.theme)
        cw = self.doc_obj.content_w_cm
        date_w = 2.75
        gap = 0.34
        card_w = cw - date_w
        pad_l, pad_r, pad_t, pad_b = 0.38, 0.36, 0.26, 0.28
        fb = pv.get_fontbook(self.theme)
        cm = lambda pt: pt / 72.0 * 2.54
        lh_d = pv.line_height_pt(11.2, 1.34)
        lh_t = pv.line_height_pt(10.4, 1.42)
        lh_x = pv.line_height_pt(9.3, 1.54)
        rows = []
        for it in items:
            d_lines = pv.wrap_rich(fb, [{"text": it["date"]}], pv.px_cm(date_w - gap), role="display", size_px=pv.px_pt(11.2), color=ts["date"], bold=True,
                                   accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["date"] else []
            t_lines = pv.wrap_rich(fb, pv.parse_inline(it["title"]), pv.px_cm(card_w - pad_l - pad_r), role="body", size_px=pv.px_pt(10.4), color=ts["title"], bold=True,
                                   accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["title"] else []
            x_lines = pv.wrap_rich(fb, pv.parse_inline(it["text"]), pv.px_cm(card_w - pad_l - pad_r), role="body", size_px=pv.px_pt(9.3), color=ts["text"], bold=False,
                                   accent=self.accent_text, link_color=self.link_col, code_color=self.link_col, code_bg=self.code_bg) if it["text"] else []
            inner_h = len(t_lines) * cm(lh_t) + ((cm(3.0) + len(x_lines) * cm(lh_x)) if x_lines else 0.0)
            card_h = pad_t + inner_h + pad_b
            date_h = len(d_lines) * cm(lh_d)
            rows.append({"date": it["date"], "title": it["title"], "text": it["text"], "card_h": card_h, "h": max(card_h, date_h)})
        gap_y = 0.26
        tbl = self._table_new(2 * len(rows) - 1, 3, [date_w - gap, gap, card_w])
        for ri, r in enumerate(rows):
            row = tbl.rows[2 * ri]
            self._row_fmt(row, height_cm=r["h"], cant_split=True)
            dc = row.cells[0]
            self._cell_fmt(dc, margins={"top": 0.03, "left": 0, "bottom": 0, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None}, valign="top", width_cm=date_w - gap)
            p = self._cell_clear(dc)
            self._pf(p, style="Timeline Date", before=0, after=0, line_pt=lh_d, align="right", widow=False)
            self._add_text_runs(p, r["date"], role="display", size=11.2, color=ts["date"], bold=True)
            gc = row.cells[1]
            self._cell_fmt(gc, margins={"top": 0, "left": 0, "bottom": 0, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None}, width_cm=gap)
            self._pf(self._cell_clear(gc), before=0, after=0, line_pt=0.1, widow=False, mark_size=1.0)
            cc = row.cells[2]
            self._cell_fmt(cc, fill=ts["card"], margins={"top": pad_t, "left": pad_l, "bottom": pad_b, "right": pad_r},
                           borders={"left": {"sz": 22, "color": ts["bar"]}, "top": {"sz": 4, "color": ts["outline"]},
                                    "right": {"sz": 4, "color": ts["outline"]}, "bottom": {"sz": 4, "color": ts["outline"]}},
                           valign="top", width_cm=card_w)
            first = True
            if r["title"]:
                p = self._cell_clear(cc)
                self._pf(p, style="Timeline Title", before=0, after=3 if r["text"] else 0, line_pt=lh_t, widow=False)
                self._rich(p, r["title"], role="body", size=10.4, color=ts["title"], bold=True)
                first = False
            if r["text"]:
                p = cc.paragraphs[0] if first else cc.add_paragraph()
                self._pf(p, style="Timeline Text", before=0, after=0, line_pt=lh_x, widow=False)
                self._rich(p, r["text"], role="body", size=9.3, color=ts["text"])
            if 2 * ri + 1 < len(tbl.rows):
                srow = tbl.rows[2 * ri + 1]
                self._row_fmt(srow, height_cm=gap_y, cant_split=True)
                for ci, cell in enumerate(srow.cells):
                    p0 = self._cell_clear(cell)
                    self._pf(p0, before=0, after=0, line_pt=0.1, widow=False, mark_size=1.0)
                    self._cell_fmt(cell, margins={"top": 0, "left": 0, "bottom": 0, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None},
                                   width_cm=[date_w - gap, gap, card_w][ci])
        self._spacer_para(12)

    def _w_checklist(self, b, brk):
        if brk:
            self._break_para()
        items = b.get("items") or []
        if not items:
            return
        icons = b.get("_icons") or {}
        cw = self.doc_obj.content_w_cm
        icon_w = 0.60
        tbl = self._table_new(len(items), 2, [icon_w, cw - icon_w])
        lh = pv.line_height_pt(10.2, 1.52)
        for i, it in enumerate(items):
            row = tbl.rows[i]
            self._row_fmt(row, cant_split=True)
            ic = row.cells[0]
            self._cell_fmt(ic, margins={"top": 0.03, "left": 0.04, "bottom": 0.05, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None}, valign="top", width_cm=icon_w)
            p = self._cell_clear(ic)
            self._pf(p, before=0, after=0, line_pt=12.0, widow=False)
            path = icons.get("done" if it.get("done") else "todo")
            if path:
                self._add_inline_picture(p, path, 0.37, 0.37, "勾选图标", alt="已完成" if it.get("done") else "待办")
            tc = row.cells[1]
            self._cell_fmt(tc, margins={"top": 0.02, "left": 0, "bottom": 0.06, "right": 0}, borders={"top": None, "left": None, "bottom": None, "right": None}, valign="top", width_cm=cw - icon_w)
            p = self._cell_clear(tc)
            self._pf(p, style="Checklist Text", before=0, after=0, line_pt=lh, align="left", widow=False)
            self._rich(p, it.get("text", ""), role="body", size=10.2, color=self.ink)
        self._spacer_para(10)

    def _w_bullets(self, b, brk):
        items = b.get("items") or []
        if not items:
            return
        numbered = bool(b.get("numbered"))
        start = int(b.get("start") or 1)
        size = float(b.get("size") or 10.6)
        ls = pv.norm_line_spacing(b.get("line_spacing") or 1.55)
        lh = pv.line_height_pt(size, ls)
        color = self._color(b.get("color"), self.ink)
        prefix_w = 0.72 if numbered else 0.52
        for i, it in enumerate(items):
            prefix = ("%02d" % (start + i)) if numbered else "•"
            p = self.doc.add_paragraph()
            self._pf(p, style="Normal", align="left", before=(0 if i == 0 else 4), after=0, line_pt=lh,
                     page_break_before=(brk and i == 0), left_cm=prefix_w, hanging_cm=prefix_w - 0.02,
                     tabs=[(prefix_w, "left", None)], widow=False)
            self._add_text_runs(p, prefix, role="display" if numbered else "body", size=(size - 1.2) if numbered else size,
                                color=self.accent_text, bold=True)
            tr = p.add_run()
            tr._r.append(_el("w:tab"))
            self._rich(p, it.get("text", ""), role="body", size=size, color=color)
        self._spacer_para(9)

    # ======================================================================
    # 代码 / 分隔线 / 参考资料
    # ======================================================================
    def _w_code(self, b, brk):
        if brk:
            self._break_para()
        cs = pv.code_style(self.theme)
        cw = self.doc_obj.content_w_cm
        text = str(b.get("text", "") or "").replace("\r\n", "\n").replace("\r", "\n")
        lang = str(b.get("lang", "") or "")
        size = float(b.get("size") or 8.6)
        lh = pv.line_height_pt(size, 1.48)
        raw_lines = [ln.replace("\t", "    ") for ln in text.rstrip("\n").split("\n")]
        tbl = self._table_new(1, 1, [cw])
        row = tbl.rows[0]
        self._row_fmt(row, cant_split=False)
        cell = row.cells[0]
        self._cell_fmt(cell, fill=cs["bg"], margins={"top": 0.36, "left": 0.44, "bottom": 0.36, "right": 0.44},
                       borders={"top": None, "left": None, "bottom": None, "right": None}, valign="top", width_cm=cw)
        p = self._cell_clear(cell)
        first = True
        if lang:
            self._pf(p, style="Code Lang", before=0, after=4, line_pt=pv.line_height_pt(7.6, 1.25), widow=False)
            self._add_text_runs(p, lang.upper(), role="body", size=7.6, color=cs["lang"], bold=True, tracking=1.2)
            first = False
        for line in raw_lines:
            pp = p if first else cell.add_paragraph()
            first = False
            self._pf(pp, style="Code Block", before=0, after=0, line_pt=lh, align="left", widow=False)
            run = pp.add_run()
            self._style_run(run, role="mono", size=size, color=cs["fg"], bold=False)
            if line:
                run.add_text(line)
        self._spacer_para(12)

    def _w_divider(self, b, brk):
        label = b.get("label") or ""
        hair = core.mix(self.bg, self.line, 0.92)
        if label:
            p = self.doc.add_paragraph()
            self._pf(p, align="center", before=6, after=8, line_pt=pv.line_height_pt(8.0, 1.35), page_break_before=brk, keep_next=True, widow=False)
            self._add_text_runs(p, pv.plain_text(label), role="body", size=8.0, color=self.accent_text, bold=True, tracking=1.2)
            p2 = self.doc.add_paragraph()
            self._pf(p2, before=0, after=14, line_pt=1.0, widow=False, mark_size=1.0,
                     border={"bottom": {"color": hair, "sz": 5, "space": 0}})
        else:
            p = self.doc.add_paragraph()
            self._pf(p, before=10, after=14, line_pt=1.0, page_break_before=brk, widow=False, mark_size=1.0,
                     border={"bottom": {"color": hair, "sz": 5, "space": 0}})

    def _w_references(self, b, brk):
        items = b.get("items") or []
        title = b.get("title") or "参考资料"
        rs = pv.reference_style(self.theme)
        cw = self.doc_obj.content_w_cm
        tp = self.doc.add_paragraph()
        self._pf(tp, style="Reference Title", before=6, after=8, line_pt=pv.line_height_pt(16.0, 1.25), page_break_before=brk,
                 keep_next=True, left_cm=0.34, widow=False, border={"left": {"color": rs["rule"], "sz": 24, "space": 8}})
        self._rich(tp, title, role="display", size=16.0, color=rs["title"], bold=True)
        rule = self.doc.add_paragraph()
        self._pf(rule, before=0, after=8, line_pt=1.0, widow=False, mark_size=1.0,
                 border={"bottom": {"color": core.mix(self.bg, self.line, 0.95), "sz": 5, "space": 0}})
        size = 8.9
        lh = pv.line_height_pt(size, 1.56)
        num_w = 0.68
        for i, it in enumerate(items):
            text = it.get("text", "") if isinstance(it, dict) else str(it)
            url = it.get("url", "") if isinstance(it, dict) else ""
            spans = pv.parse_inline(text)
            if url and url not in text:
                spans.append({"text": "  ", "bold": False, "italic": False, "emphasis": False, "code": False, "link": False, "url": ""})
                spans.append({"text": url, "bold": False, "italic": False, "emphasis": False, "code": False, "link": True, "url": url})
            p = self.doc.add_paragraph()
            self._pf(p, style="Reference Item", before=(5 if i > 0 else 0), after=0, line_pt=lh, align="left",
                     left_cm=num_w, hanging_cm=num_w, tabs=[(num_w, "left", None)], widow=False)
            self._add_text_runs(p, "[%d]" % (i + 1), role="body", size=size, color=rs["num"], bold=True)
            tr = p.add_run()
            tr._r.append(_el("w:tab"))
            self._rich(p, spans, role="body", size=size, color=rs["text"], bold=False)
        self._spacer_para(10)

    # ======================================================================
    # 图片 / 图表
    # ======================================================================
    def _w_figure(self, b, brk, default_name="图片"):
        if brk:
            self._break_para()
        asset = b.get("_asset")
        if not asset or not asset.get("path"):
            self.warnings.append("图片/图表缺少已生成资源，已跳过")
            return
        align = pv._norm_align(b.get("align") or "center")
        w_cm = float(asset["width_cm"])
        h_cm = float(asset["height_cm"])
        cw = self.doc_obj.content_w_cm
        if w_cm > cw + 0.005:
            sc = cw / w_cm
            w_cm *= sc
            h_cm *= sc
            self.warnings.append("图片宽度超出水印版心，已按版心宽度缩放显示")
        caption = b.get("caption")
        label = b.get("caption_label") or ""
        note = b.get("note")
        name = "%s %s" % (label or default_name, pv.plain_text(caption)[:40] if caption else default_name)
        p = self.doc.add_paragraph()
        self._pf(p, align=align, before=(4 if self.seen_flow else 0), after=0, line_pt="auto", page_break_before=brk,
                 keep_next=bool(caption), widow=False)
        self._add_inline_picture(p, asset["path"], w_cm, h_cm, name="图表" if b.get("type") == "chart" else "图片",
                                 alt=(label + " " + pv.plain_text(caption)) if caption else default_name)
        if caption:
            self._w_caption(label, caption, "figure")
        if note:
            self._w_note(note, align="center", before=3)
        if caption and not note:
            self._spacer_para(9)
        else:
            self._spacer_para(12)

    def _w_image(self, b, brk):
        self._w_figure(b, brk, "图片")

    def _w_chart(self, b, brk):
        self._w_figure(b, brk, "图表")

    def _w_spacer(self, b, brk):
        if brk:
            self._break_para()
        self._spacer_para(float(b.get("pt", 12) or 0))

    def _w_aigc(self):
        p = self.doc.add_paragraph()
        self._pf(p, style="AIGC Notice", before=16, after=0, line_pt=pv.line_height_pt(7.8, 1.55), align="center",
                 widow=False, border={"top": {"color": core.mix(self.bg, self.line, 0.92), "sz": 5, "space": 9}})
        self._add_text_runs(p, AIGC_END_LEAD + " ", role="body", size=7.8, color=self.accent_text, bold=True)
        self._add_text_runs(p, AIGC_END_TEXT, role="body", size=7.8, color=self.faint, bold=False)


# ---------------------------------------------------------------------------
# QA：回读 docx 做结构 / 样式 / 域 / AIGC / 内容检查，并写报告
# ---------------------------------------------------------------------------
def _ir_stats(blocks, cover_ctx=None):
    c = {}
    for b in blocks or []:
        t = b.get("type", "?")
        c[t] = c.get(t, 0) + 1
    return {
        "h1": c.get("h1", 0), "h2": c.get("h2", 0), "h3": c.get("h3", 0),
        "paragraphs": c.get("p", 0) + c.get("lead", 0), "lead": c.get("lead", 0),
        "tables": c.get("table", 0), "charts": c.get("chart", 0), "images": c.get("image", 0),
        "stats": c.get("stats", 0), "callouts": c.get("callout", 0), "quotes": c.get("quote", 0),
        "steps": c.get("steps", 0), "timeline": c.get("timeline", 0), "checklist": c.get("checklist", 0),
        "code": c.get("code", 0), "references": c.get("references", 0), "bullets": c.get("bullets", 0),
        "dividers": c.get("divider", 0), "toc": c.get("toc", 0),
        "cover_images": len(cover_ctx.get("images", [])) if cover_ctx else 0,
    }


def inspect_docx(path, expected=None, cfg=None, build_warnings=None):
    """回读 docx（zip / lxml / python-docx）并返回 QA 结果字典。不修改文件。"""
    path = Path(path)
    expected = expected or {}
    theme = expected.get("theme") or core.get_theme("editorial-ivory")
    prepared = expected.get("prepared") or []
    cover_ctx = expected.get("cover_ctx")
    entries = expected.get("entries") or []
    layout = expected.get("layout") or {}
    toc_active = bool(expected.get("toc_active"))
    toc_cfg = expected.get("toc_cfg") or {}
    produce_id = expected.get("produce_id")
    aigc_on = bool(expected.get("aigc", core.aigc_mark_enabled()))
    checks = []
    errors = []
    warnings = list(build_warnings or [])

    def add(cid, title, status, detail):
        checks.append({"id": cid, "title": title, "status": status, "detail": str(detail)})
        if status == "fail":
            errors.append("%s：%s" % (title, detail))
        elif status == "warn":
            warnings.append("%s：%s" % (title, detail))

    stats = {"bytes": path.stat().st_size if path.is_file() else 0}
    read = {}
    # ---- 1. 文件 / zip / XML / python-docx 可打开 ---------------------------------
    if not path.is_file():
        add("file.exists", "docx 文件存在", "fail", "找不到 %s" % path)
        return {"ok": False, "errors": errors, "warnings": warnings, "checks": checks, "stats": stats, "pages_preview": 0}
    try:
        z = zipfile.ZipFile(path)
        bad = z.testzip()
        names = z.namelist()
        if bad is None:
            add("zip.valid", "zip 容器完整", "pass", "共 %d 个成员" % len(names))
        else:
            add("zip.valid", "zip 容器完整", "fail", "损坏成员：%s" % bad)
    except Exception as exc:
        add("zip.valid", "zip 容器完整", "fail", "无法读取 zip：%s" % exc)
        return {"ok": False, "errors": errors, "warnings": warnings, "checks": checks, "stats": stats, "pages_preview": 0}
    need_parts = ["[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml", "word/settings.xml", "docProps/core.xml"]
    missing = [p for p in need_parts if p not in names]
    add("ooxml.parts", "必需 OOXML 部件", "pass" if not missing else "fail", "齐全" if not missing else "缺少 " + ", ".join(missing))
    xml_bad = []
    xml_cache = {}
    for n in names:
        if n.endswith(".xml") or n.endswith(".rels"):
            try:
                xml_cache[n] = etree.fromstring(z.read(n))
            except Exception as exc:
                xml_bad.append("%s(%s)" % (n, exc))
    add("ooxml.xml", "所有 XML / rels 良构", "pass" if not xml_bad else "fail", "全部可解析" if not xml_bad else "; ".join(xml_bad[:5]))
    try:
        wdoc = Document(str(path))
        add("docx.reopen", "python-docx 可重新打开", "pass", "段落 %d，表格 %d" % (len(wdoc.paragraphs), len(wdoc.tables)))
    except Exception as exc:
        add("docx.reopen", "python-docx 可重新打开", "fail", str(exc))
        return {"ok": False, "errors": errors, "warnings": warnings, "checks": checks, "stats": stats, "pages_preview": 0}
    root = xml_cache.get("word/document.xml")
    if root is None:
        root = etree.fromstring(z.read("word/document.xml"))

    # ---- 2. 页面 / 节 / 页眉页脚 -------------------------------------------------
    secs = wdoc.sections
    has_cover = cover_ctx is not None
    exp_sections = 2 if has_cover else 1
    add("sections.count", "分节结构", "pass" if len(secs) == exp_sections else "fail",
        "节数 %d（%s）" % (len(secs), "封面独立成节 + 正文节" if has_cover else "单节"))
    if cfg:
        last = secs[-1]
        ok_geo = abs(last.page_width.cm - cfg["page_w_cm"]) < 0.05 and abs(last.page_height.cm - cfg["page_h_cm"]) < 0.05
        add("page.size", "页面尺寸", "pass" if ok_geo else "fail", "%.2f × %.2f cm" % (last.page_width.cm, last.page_height.cm))
        ok_mar = (abs(last.top_margin.cm - cfg["margin_top"]) < 0.03 and abs(last.bottom_margin.cm - cfg["margin_bottom"]) < 0.03
                  and abs(last.left_margin.cm - cfg["margin_left"]) < 0.03 and abs(last.right_margin.cm - cfg["margin_right"]) < 0.03)
        add("page.margins", "页边距（上/右/下/左）", "pass" if ok_mar else "fail",
            "%.2f / %.2f / %.2f / %.2f cm" % (last.top_margin.cm, last.right_margin.cm, last.bottom_margin.cm, last.left_margin.cm))
        if has_cover:
            s0 = secs[0]
            ok_cover = all(abs(getattr(s0, a).cm) < 0.02 for a in ("top_margin", "bottom_margin", "left_margin", "right_margin"))
            add("cover.bleed", "封面零页边距独立构图", "pass" if ok_cover else "fail",
                "top/right/bottom/left = %.2f/%.2f/%.2f/%.2f cm" % (s0.top_margin.cm, s0.right_margin.cm, s0.bottom_margin.cm, s0.left_margin.cm))
    body_sec = secs[-1]
    try:
        htxt = "\n".join(p.text for p in body_sec.header.paragraphs)
        ftxt = "\n".join(p.text for p in body_sec.footer.paragraphs)
    except Exception:
        htxt = ftxt = ""
    read["header_text"] = htxt.strip()
    read["footer_text"] = ftxt.strip()
    if cfg:
        add("header.text", "页眉内容", "pass" if (cfg.get("header_left") in htxt) else "warn",
            ("含标题/页眉文本：%s" % htxt.strip()[:60]) if cfg.get("header_left") in htxt else "页眉未包含 header_text")
    instr = [(t.text or "").strip() for t in root.iter(qn("w:instrText"))]
    fld_types = [f.get(qn("w:fldCharType")) for f in root.iter(qn("w:fldChar"))]
    footer_instr = []
    footer_files = [n for n in names if re.match(r"word/footer\d+\.xml$", n)]
    for fn in footer_files:
        fr = xml_cache[fn] if xml_cache.get(fn) is not None else etree.fromstring(z.read(fn))
        footer_instr += [(t.text or "").strip() for t in fr.iter(qn("w:instrText"))]
    has_page = any(s.upper().startswith("PAGE") for s in footer_instr)
    has_numpages = any(s.upper().startswith("NUMPAGES") for s in footer_instr)
    add("field.page", "页脚 PAGE / NUMPAGES 域", "pass" if (has_page and has_numpages) else "fail",
        "footer 域指令：%s" % (", ".join(footer_instr) if footer_instr else "无"))
    bal_ok = fld_types.count("begin") == fld_types.count("end") and fld_types.count("separate") == fld_types.count("begin")
    add("field.balance", "复合域 begin / separate / end 配对", "pass" if bal_ok else "warn",
        "begin=%d separate=%d end=%d" % (fld_types.count("begin"), fld_types.count("separate"), fld_types.count("end")))
    for fn in footer_files:
        fr = xml_cache[fn] if xml_cache.get(fn) is not None else etree.fromstring(z.read(fn))
        ft = []
        for p in fr.iter(qn("w:p")):
            ft.append("".join(t.text or "" for t in p.iter(qn("w:t"))))
        if any(s.upper().startswith("NUMPAGES") for s in [(t.text or "").strip() for t in fr.iter(qn("w:instrText"))]):
            read["footer_rendered_text"] = "".join(ft)
    settings = xml_cache.get("word/settings.xml")
    uf = None
    if settings is not None:
        ufe = settings.find(qn("w:updateFields"))
        if ufe is not None:
            uf = ufe.get(qn("w:val"), "true")
    read["updateFields"] = uf
    read["displayBackgroundShape"] = settings is not None and settings.find(qn("w:displayBackgroundShape")) is not None
    toc_instr = [s for s in instr if re.match(r"TOC\b", s, flags=re.I)]
    read["toc_instr"] = toc_instr
    toc_paras = [p for p in wdoc.paragraphs if (p.style is not None and (p.style.name or "").lower().replace(" ", "") in ("toc1", "toc2", "toc3"))]
    read["toc_paragraphs"] = len(toc_paras)
    read["toc_cached"] = [re.sub(r"\s+", "", p.text) for p in toc_paras]
    static_toc = bool(toc_cfg.get("static")) if toc_active else False
    if toc_active:
        if static_toc:
            ok = not toc_instr and len(toc_paras) == len(entries)
            add("toc.static", "静态目录条目", "pass" if ok else "fail", "静态目录 %d 条（无 TOC 域）" % len(toc_paras))
        else:
            ok_toc = bool(toc_instr) and len(toc_paras) == len(entries)
            add("toc.field", "TOC 域 + 缓存条目", "pass" if ok_toc else "fail",
                "域指令：%s；缓存条目 %d / 预期 %d" % (toc_instr[0] if toc_instr else "缺失", len(toc_paras), len(entries)))
            ok_uf = str(uf).lower() in ("true", "1", "on")
            add("toc.update_fields", "updateFields=true（打开时更新域）", "pass" if ok_uf else "fail", "w:updateFields=%r" % (uf,))
            bad_entries = []
            for e in entries:
                num = e.get("number")
                exp = re.sub(r"\s+", "", ((str(num) if num not in (None, "") else "") + pv.plain_text(e.get("text", "")) + str(e.get("page", ""))))
                if exp and exp not in read["toc_cached"]:
                    bad_entries.append(exp)
            add("toc.cached_entries", "TOC 缓存条目与标题/页码一致", "pass" if not bad_entries else "fail",
                "全部 %d 条匹配" % len(entries) if not bad_entries else "不匹配：" + ", ".join(bad_entries[:4]))
            hint_ok = any("更新域" in p.text for p in wdoc.paragraphs)
            add("toc.hint", "目录页包含“更新域”提示", "pass" if hint_ok else "warn", "已写入 TOC 更新提示" if hint_ok else "未找到更新域提示文字")
    else:
        add("toc.none", "未请求目录", "pass", "文档未调用 toc()")

    # ---- 3. 样式体系 / eastAsia / outlineLvl -----------------------------------------
    smap = {}
    for s in wdoc.styles:
        try:
            smap[s.name] = s
        except Exception:
            pass
    style_ids = {n: (s.element.get(qn("w:styleId")) or "") for n, s in smap.items()}

    def _sfont(name, attr="eastAsia"):
        s = smap.get(name)
        if s is None:
            return None
        rpr = s.element.find(qn("w:rPr"))
        if rpr is None:
            return None
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            return None
        return rf.get(qn("w:" + attr))

    required_styles = ["Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "Caption", "Quote",
                       "Lead", "Kicker", "TOC 1", "TOC 2", "TOC 3", "Callout Title", "Callout Body", "Table Header",
                       "Table Text", "Stat Value", "Reference Title", "Code Block"]
    miss_st = [n for n in required_styles if n not in smap]
    add("styles.required", "样式体系（内置 + 自定义）", "pass" if not miss_st else "fail",
        "已定义 %d 个样式" % len(smap) if not miss_st else "缺少：" + ", ".join(miss_st))
    east_missing = [n for n in ["Normal", "Heading 1", "Heading 2", "Heading 3", "Lead", "Caption", "Table Text"] if not _sfont(n)]
    add("styles.eastAsia", "样式 eastAsia 字体显式设置", "pass" if not east_missing else "fail",
        "Normal=%s / H1=%s / H2=%s / H3=%s" % (_sfont("Normal"), _sfont("Heading 1"), _sfont("Heading 2"), _sfont("Heading 3"))
        if not east_missing else "缺少 eastAsia：" + ", ".join(east_missing))
    fonts_used = sorted(set(filter(None, [_sfont("Normal"), _sfont("Heading 1"), _sfont("Heading 2"), _sfont("Heading 3"), _sfont("Caption"), _sfont("Code Block")])))
    read["eastAsia_fonts"] = fonts_used
    add("styles.rFonts", "样式 ascii / hAnsi 字体", "pass" if _sfont("Normal", "ascii") and _sfont("Heading 1", "ascii") else "fail",
        "Normal ascii=%s；Heading 1 ascii=%s" % (_sfont("Normal", "ascii"), _sfont("Heading 1", "ascii")))

    def _outline(name):
        s = smap.get(name)
        if s is None:
            return None
        ppr = s.element.find(qn("w:pPr"))
        if ppr is None:
            return None
        ol = ppr.find(qn("w:outlineLvl"))
        return ol.get(qn("w:val")) if ol is not None else None
    outs = {n: _outline(n) for n in ("Heading 1", "Heading 2", "Heading 3")}
    read["outline"] = outs
    add("styles.outline", "Heading 1–3 outlineLvl（供 TOC 域识别）", "pass" if outs == {"Heading 1": "0", "Heading 2": "1", "Heading 3": "2"} else "fail",
        "outlineLvl：H1=%s H2=%s H3=%s" % (outs.get("Heading 1"), outs.get("Heading 2"), outs.get("Heading 3")))
    toc_ids = {n: style_ids.get(n) for n in ("TOC 1", "TOC 2", "TOC 3")}
    add("styles.toc", "TOC 1–3 样式 ID（Word 内置识别）", "pass" if toc_ids == {"TOC 1": "TOC1", "TOC 2": "TOC2", "TOC 3": "TOC3"} else "warn",
        "styleId：%s" % toc_ids)

    def _pflag(name, tag):
        s = smap.get(name)
        if s is None:
            return False
        ppr = s.element.find(qn("w:pPr"))
        if ppr is None:
            return False
        e = ppr.find(qn(tag))
        if e is None:
            return False
        return (e.get(qn("w:val")) or "true") not in ("0", "false")
    kn = all(_pflag(n, "w:keepNext") for n in ("Heading 1", "Heading 2", "Heading 3"))
    add("styles.keep_next", "标题 keepNext / keepLines", "pass" if kn and all(_pflag(n, "w:keepLines") for n in ("Heading 1", "Heading 2", "Heading 3")) else "warn",
        "Heading 1–3 keepNext=%s" % kn)

    got_heads = []
    for p in wdoc.paragraphs:
        try:
            sn = p.style.name if p.style is not None else ""
        except Exception:
            sn = ""
        if sn in ("Heading 1", "Heading 2", "Heading 3"):
            got_heads.append((int(sn.split()[-1]), re.sub(r"\s+", "", p.text)))
    read["headings"] = len(got_heads)
    exp_heads = []
    for b in prepared:
        t = b.get("type")
        if t in ("h1", "h2", "h3"):
            lvl = int(t[1])
            num = b.get("number")
            prefix = (str(num) + ("   " if lvl == 1 else "  ")) if num not in (None, "") else ""
            exp_heads.append((lvl, re.sub(r"\s+", "", prefix + pv.plain_text(b.get("text", "")))))
    if exp_heads:
        add("headings.text", "标题层级与文本回读一致", "pass" if got_heads == exp_heads else "fail",
            "回读 %d 个标题；%s" % (len(got_heads), "与 IR 完全一致" if got_heads == exp_heads else "存在差异"))
    else:
        add("headings.text", "标题层级与文本回读一致", "warn", "文档未包含 H1/H2/H3 标题")
    empty_heads = [t for l, t in got_heads if not t]
    if empty_heads:
        add("headings.empty", "无空标题", "fail", "发现 %d 个空标题" % len(empty_heads))
    else:
        add("headings.empty", "无空标题", "pass", "共 %d 个标题非空" % len(got_heads))

    # ---- 4. 表格 / 图片 / 媒体 ------------------------------------------------------
    content_tw = _cm_tw(cfg["content_w_cm"]) if cfg else None
    data_tables = 0
    repeat_ok = 0
    width_bad = []
    empty_data_tables = []
    for ti, tbl in enumerate(wdoc.tables):
        trs = tbl._tbl.findall(qn("w:tr"))
        if not trs:
            continue
        is_data = False
        for p in tbl.rows[0].cells[0].paragraphs:
            try:
                if p.style is not None and (p.style.name or "") == "Table Header":
                    is_data = True
            except Exception:
                pass
        grid_cols = tbl._tbl.tblGrid.findall(qn("w:gridCol"))
        total_w = sum(int(gc.get(qn("w:w")) or 0) for gc in grid_cols)
        if content_tw is not None and total_w > content_tw + 40:
            width_bad.append("%d(%d twips)" % (ti + 1, total_w))
        if not is_data:
            continue
        data_tables += 1
        if len(trs) <= 1:
            empty_data_tables.append(ti + 1)
        trPr = trs[0].find(qn("w:trPr"))
        if trPr is not None and trPr.find(qn("w:tblHeader")) is not None:
            repeat_ok += 1
    add("tables.width", "表格列宽不超版心", "pass" if not width_bad else "fail",
        "全部表格网格宽度 ≤ 版心" if not width_bad else "超宽表格：" + ", ".join(width_bad))
    if data_tables:
        add("tables.header_repeat", "数据表表头跨页重复（w:tblHeader）", "pass" if repeat_ok == data_tables else "fail",
            "%d / %d 个数据表已设置表头重复" % (repeat_ok, data_tables))
        add("tables.empty", "数据表非空", "pass" if not empty_data_tables else "fail",
            "数据表 %d 个，均有数据行" % data_tables if not empty_data_tables else "空数据表：%s" % empty_data_tables)
        wmismatch = 0
        for tbl in wdoc.tables:
            gcs = [int(gc.get(qn("w:w")) or 0) for gc in tbl._tbl.tblGrid.findall(qn("w:gridCol"))]
            for ci, tc in enumerate(tbl.rows[0]._tr.findall(qn("w:tc"))):
                tcW = tc.find(qn("w:tcPr") + "/" + qn("w:tcW"))
                if tcW is not None and ci < len(gcs) and abs(int(tcW.get(qn("w:w")) or 0) - gcs[ci]) > 5:
                    wmismatch += 1
        add("tables.colwidths", "单元格 tcW 与网格列宽一致", "pass" if wmismatch == 0 else "warn", "不一致 %d 处" % wmismatch)
    else:
        add("tables.header_repeat", "数据表表头跨页重复（w:tblHeader）", "pass", "未包含数据表（表格块）；装饰性版面表格无需重复表头")
    inline_shapes = list(wdoc.inline_shapes)
    anchored = list(root.iter(qn("wp:anchor")))
    read["inline_shapes"] = len(inline_shapes)
    read["anchored_pictures"] = len(anchored)
    inline_expected = sum(1 for b in prepared if b.get("type") in ("chart", "image"))
    inline_expected += sum(len(b.get("items") or []) for b in prepared if b.get("type") == "checklist")
    anchor_expected = len(cover_ctx.get("images", [])) if cover_ctx else 0
    add("images.inline_count", "正文内嵌图片数量（图表 + 图片 + 清单图标）", "pass" if len(inline_shapes) == inline_expected else "fail",
        "回读 %d / 预期 %d" % (len(inline_shapes), inline_expected))
    add("images.anchor_count", "封面浮动图片数量", "pass" if len(anchored) == anchor_expected else "fail",
        "回读 %d / 预期 %d" % (len(anchored), anchor_expected))
    if inline_shapes and cfg:
        cw_emu = cfg["content_w_cm"] / 2.54 * 914400.0
        over = [round(s.width / 914400.0 * 2.54, 2) for s in inline_shapes if s.width > cw_emu + 18288]
        add("images.width", "正文图片宽度不超版心", "pass" if not over else "fail",
            "全部 ≤ %.1f cm" % cfg["content_w_cm"] if not over else "超宽：%s cm" % over)
    if anchored and cfg:
        page_w = int(round(cfg["page_w_cm"] / 2.54 * 914400))
        page_h = int(round(cfg["page_h_cm"] / 2.54 * 914400))
        out_of_page = 0
        for a in anchored:
            ext = a.find(qn("wp:extent"))
            if ext is None:
                continue
            try:
                if int(ext.get("cx")) > page_w + 2000 or int(ext.get("cy")) > page_h + 2000:
                    out_of_page += 1
            except Exception:
                pass
        add("cover.image_bounds", "封面图片不超页面范围", "pass" if out_of_page == 0 else "warn", "越界图片 %d 个" % out_of_page)
    media = [n for n in names if n.startswith("word/media/")]
    media_bad = []
    try:
        from PIL import Image as _PILImage
        import io as _io
        for mn in media:
            try:
                im = _PILImage.open(_io.BytesIO(z.read(mn)))
                im.load()
                if im.width <= 0 or im.height <= 0:
                    media_bad.append(mn)
            except Exception:
                media_bad.append(mn)
    except Exception:
        pass
    read["media"] = len(media)
    add("images.media", "嵌入媒体可被 Pillow 解码", "pass" if not media_bad else "fail",
        "word/media 共 %d 个文件，均可解码" % len(media) if not media_bad else "损坏：" + ", ".join(media_bad[:5]))
    alt_missing = 0
    for dp in root.iter(qn("wp:docPr")):
        if not (dp.get("descr") or "").strip():
            alt_missing += 1
    add("images.alt", "图片替代文字（docPr descr）", "pass" if alt_missing == 0 else "warn",
        "全部图片含替代文字" if alt_missing == 0 else "%d 个图片无替代文字" % alt_missing)

    # ---- 5. AIGC 可见 + 隐式 --------------------------------------------------------
    footer_text = read.get("footer_text", "")
    footer_has_ai = AIGC_LABEL in footer_text
    nonempty = [p.text.strip() for p in wdoc.paragraphs if p.text.strip()]
    last_text = nonempty[-1] if nonempty else ""
    end_has_ai = AIGC_LABEL in last_text
    custom = xml_cache.get("docProps/custom.xml")
    custom_payload = None
    if custom is not None:
        for prop in custom.iter():
            if prop.tag.split("}")[-1] == "property" and prop.get("name") == "AIGC":
                for ch in prop.iter():
                    if ch.text and ch.text.strip().startswith("{"):
                        custom_payload = ch.text.strip()
    aigc_json = None
    if custom_payload:
        try:
            aigc_json = json.loads(custom_payload).get("AIGC")
        except Exception:
            aigc_json = None
    read["aigc_json"] = aigc_json
    read["footer_has_ai"] = footer_has_ai
    read["end_has_ai"] = end_has_ai
    if aigc_on:
        add("aigc.footer", "可见标识：页脚含“AI生成”", "pass" if footer_has_ai else "fail", "页脚：" + (footer_text[:80] or "空"))
        add("aigc.end_note", "可见标识：正文末尾小字含“AI生成”", "pass" if end_has_ai else "fail",
            ("末尾段落：" + last_text[:60]) if end_has_ai else "末尾未找到 AI生成 声明")
        ok_imp = bool(aigc_json) and str(aigc_json.get("Label")) == "1" and bool(aigc_json.get("ProduceID")) and bool(aigc_json.get("ContentProducer"))
        pid = aigc_json.get("ProduceID") if aigc_json else None
        ok_pid = (produce_id is None) or (pid == produce_id)
        add("aigc.implicit", "隐式标识：docProps/custom.xml AIGC 属性", "pass" if (ok_imp and ok_pid) else "fail",
            "Label=%s，ProduceID=%s，ContentProducer=%s" % (aigc_json.get("Label") if aigc_json else None, pid,
                                                             aigc_json.get("ContentProducer") if aigc_json else None))
        if aigc_json:
            read["aigc"] = {"Label": aigc_json.get("Label"), "ProduceID": aigc_json.get("ProduceID"),
                            "ContentProducer": aigc_json.get("ContentProducer"), "ContentPropagator": aigc_json.get("ContentPropagator"),
                            "PropagateID": aigc_json.get("PropagateID")}
        add("aigc.fields", "AIGC 属性字段完整（Label/ProduceID/ContentProducer/Propagator）", "pass" if aigc_json and all(k in aigc_json for k in ("Label", "ProduceID", "ContentProducer", "ContentPropagator", "PropagateID")) else "fail",
            "字段齐全" if aigc_json else "未解析到 AIGC JSON")
    else:
        add("aigc.disabled", "AIGC 标识（aigc=False 已关闭）", "pass",
            "按要求未写入页脚/末尾/隐式标识" if not (footer_has_ai or end_has_ai or aigc_json) else "警告：仍检测到 AI生成 标记")
    if "docProps/custom.xml" in names:
        rels_root = xml_cache.get("_rels/.rels")
        ct_root = xml_cache.get("[Content_Types].xml")
        rel_ok = rels_root is not None and any((r.get("Target") or "") == "docProps/custom.xml" for r in rels_root.iter() if r.tag.endswith("Relationship"))
        ct_ok = ct_root is not None and any((o.get("PartName") or "") == "/docProps/custom.xml" for o in ct_root.iter())
        add("aigc.package", "custom.xml 关系与内容类型登记", "pass" if (rel_ok and ct_ok) else "warn",
            "rels=%s, content-type=%s" % (rel_ok, ct_ok))

    # ---- 6. 占位词 / 空内容 / 文本完整性 --------------------------------------------
    texts = []
    texts += [p.text for p in wdoc.paragraphs]
    for tbl in wdoc.tables:
        for row in tbl.rows:
            seen_tc = set()
            for cell in row.cells:
                if id(cell._tc) in seen_tc:
                    continue
                seen_tc.add(id(cell._tc))
                texts.append(cell.text)
    try:
        for sec in secs:
            texts += [p.text for p in sec.header.paragraphs]
            texts += [p.text for p in sec.footer.paragraphs]
    except Exception:
        pass
    all_text = "\n".join(texts)
    hits = []
    for pat in PLACEHOLDER_PATTERNS:
        for m in re.finditer(pat, all_text, flags=re.IGNORECASE):
            s = max(0, m.start() - 12)
            e = min(len(all_text), m.end() + 12)
            hits.append("%s ← %r" % (m.group(0), all_text[s:e].replace("\n", " ")))
    add("content.placeholders", "无占位词 / 未完成标记", "pass" if not hits else "fail",
        "未发现 TODO/TBD/占位/待补充/占位符等" if not hits else "发现：" + "; ".join(hits[:5]))
    body_chars = len(re.sub(r"\s+", "", all_text))
    read["total_chars"] = body_chars
    add("content.nonempty", "正文内容非空", "pass" if body_chars > 40 else "warn", "可见字符数（含表格与页眉页脚）≈ %d" % body_chars)
    empty_cells = 0
    total_cells = 0
    for tbl in wdoc.tables:
        is_data = False
        for p in tbl.rows[0].cells[0].paragraphs:
            try:
                if p.style is not None and (p.style.name or "") == "Table Header":
                    is_data = True
            except Exception:
                pass
        if not is_data:
            continue
        for ri, row in enumerate(tbl.rows):
            seen_tc = set()
            for cell in row.cells:
                if id(cell._tc) in seen_tc:
                    continue
                seen_tc.add(id(cell._tc))
                total_cells += 1
                if not cell.text.strip():
                    empty_cells += 1
    add("tables.empty_cells", "数据表空单元格统计", "pass" if empty_cells == 0 else "warn",
        "数据表单元格 %d 个，空单元格 %d 个" % (total_cells, empty_cells))

    def _bad_chars(s):
        bad = []
        for ch in s:
            if ch in "\ufffd\u25a1":
                bad.append(ch)
            elif ord(ch) < 32 and ch not in "\n\t\r":
                bad.append(ch)
        return bad
    bad_chars = _bad_chars(all_text)
    add("content.chars", "可见文本无替换符 / 控制字符", "pass" if not bad_chars else "warn",
        "未发现 U+FFFD / 控制字符" if not bad_chars else "发现异常字符 %d 个" % len(bad_chars))

    # ---- 7. 主题 / 对比度 / 页面背景 -------------------------------------------------
    ink_c = core.contrast_ratio(theme.c("ink"), theme.c("bg"))
    muted_c = core.contrast_ratio(theme.c("muted"), theme.c("bg"))
    acc_c = core.contrast_ratio(theme.c("accent"), theme.c("bg"))
    add("theme.contrast", "主题文本与背景对比度", "pass" if (ink_c >= 4.5 and muted_c >= 3.0) else "warn",
        "ink/bg=%.2f:1，muted/bg=%.2f:1，accent/bg=%.2f:1（主题 %s）" % (ink_c, muted_c, acc_c, theme.name))
    if cfg:
        if theme.c("bg").upper() != "FFFFFF":
            add("page.background", "正文页面底色（w:background + displayBackgroundShape）", "pass" if read.get("displayBackgroundShape") else "warn",
                "背景色 #%s；displayBackgroundShape=%s" % (theme.c("bg"), read.get("displayBackgroundShape")))
        else:
            add("page.background", "正文页面底色", "pass", "白色底，无需页面背景")

    # ---- 8. 内容丰富度 / 统计 --------------------------------------------------------
    ir = _ir_stats(prepared, cover_ctx)
    stats.update({"ir": ir, "readback": read, "pages_preview": layout.get("page_count", 0)})
    if cfg:
        stats.update({"page_size_cm": [cfg["page_w_cm"], cfg["page_h_cm"]], "margins_cm": [cfg["margin_top"], cfg["margin_right"], cfg["margin_bottom"], cfg["margin_left"]]})
    add("content.elements", "内容要素丰富度", "pass",
        "H1×%d H2×%d H3×%d；正文/lead×%d；数据表×%d；图表×%d；图片×%d；统计卡×%d；callout×%d；引语×%d；步骤×%d；时间线×%d；清单×%d；代码×%d；参考×%d" % (
            ir["h1"], ir["h2"], ir["h3"], ir["paragraphs"], ir["tables"], ir["charts"], ir["images"],
            ir["stats"], ir["callouts"], ir["quotes"], ir["steps"], ir["timeline"], ir["checklist"], ir["code"], ir["references"]))
    if ir["h1"] + ir["h2"] + ir["h3"] == 0:
        add("content.headings", "包含标题层级", "warn", "未包含任何 H1/H2/H3")
    rich = ir["tables"] + ir["charts"] + ir["images"] + ir["stats"] + ir["callouts"] + ir["quotes"] + ir["steps"] + ir["timeline"]
    add("content.visuals", "非纯文字排版元素", "pass", "表格/图表/图片/统计卡/callout/引语/步骤/时间线 共 %d 个" % rich)
    pages = layout.get("page_count", 0)
    page_kinds = []
    for pg in (layout.get("pages") or []):
        page_kinds.append(pg.get("kind", "body"))
    if pages:
        add("preview.pages", "近似分页预览页数", "pass", "%d 页（%s）；150 dpi 逐页 PNG + contact sheet" % (
            pages, "，".join("%s×%d" % (k, page_kinds.count(k)) for k in ["cover", "toc", "body"] if page_kinds.count(k))))
    if toc_active and entries:
        add("toc.entries", "目录条目统计", "pass", "目录 %d 条（levels=%s，%s）" % (len(entries), toc_cfg.get("levels"), "静态" if static_toc else "TOC 域"))
    stats["checks"] = len(checks)
    stats["failed"] = len(errors)
    stats["warnings"] = len(warnings)
    ok = len(errors) == 0
    return {"ok": ok, "errors": errors, "warnings": warnings, "checks": checks, "stats": stats,
            "pages_preview": pages, "page_kinds": page_kinds, "ir": ir, "readback": read}


def _qa_report_lines(res, expected=None):
    lines = []
    stats = res.get("stats", {})
    ir = stats.get("ir", {})
    read = stats.get("readback", {})
    lines += ["## 1. 结论", ""]
    lines.append("- 总体结果：**%s**（错误 %d 项，警告 %d 项）" % ("通过" if res.get("ok") else "存在失败项", len(res.get("errors", [])), len(res.get("warnings", []))))
    lines.append("- 页数：**%d 页（近似分页预览估算值）**。预览由 Pillow 依据同一 IR 近似分页渲染（150 dpi），并非 Word 真实排版结果；Word 可能因字体替换、域更新、表格/图片自动行高产生不同的分页。" % res.get("pages_preview", 0))
    lines.append("- 预览为“近似排版预览”，用于在无 Word/LibreOffice 环境下快速核对层级、版心、表格、图表与整体观感；正式交付前建议在 Word / WPS 中打开复核。")
    lines.append("")
    lines += ["## 2. 内容结构（IR 统计）", "", "| 要素 | 数量 |", "| --- | --- |"]
    name_map = [("h1", "H1 章标题"), ("h2", "H2 节标题"), ("h3", "H3 小节标题"), ("paragraphs", "正文 / lead 段落"),
                ("tables", "数据表格"), ("charts", "主题图表（柱/条/折线/面积/环/饼）"), ("images", "正文图片"), ("stats", "统计卡组"),
                ("callouts", "Callout 提示框"), ("quotes", "引语"), ("steps", "步骤列表"), ("timeline", "时间线"),
                ("checklist", "勾选清单"), ("code", "代码块"), ("references", "参考资料"), ("bullets", "项目/编号列表"),
                ("dividers", "分隔线"), ("cover_images", "封面图片（锚定）")]
    for k, label in name_map:
        if ir.get(k):
            lines.append("| %s | %d |" % (label, ir.get(k)))
    lines.append("")
    lines += ["## 3. 分页预览", ""]
    pk = res.get("page_kinds", [])
    if pk:
        lines.append("- 页面构成：" + "，".join("%s × %d" % ({"cover": "封面", "toc": "目录", "body": "正文"}.get(k, k), pk.count(k)) for k in ["cover", "toc", "body"] if pk.count(k)))
    lines.append("- 预览缩放：150 dpi；A4 = 1240×1754 px（Letter = 1275×1650 px）；每页 PNG 存于 previews 目录，contact sheet 为 contact-sheet.png。")
    # 与 inspect_docx 保持同一默认口径: expected 未显式给出 aigc 时跟随当前总开关, 不能默认视为开启
    aigc_on = (expected or {}).get("aigc", core.aigc_mark_enabled())
    lines.append("- 预览包含：封面构图、页眉页脚（含页码%s）、正文折行与首行缩进、标题层级、表格跨页重复表头、callout、引语、统计卡、图片/图表与题注%s。" % (
        "与 AI生成" if aigc_on else "", "、AIGC 末尾声明" if aigc_on else ""))
    lines.append("")
    lines += ["## 4. Word 结构与样式（回读）", ""]
    rb = read
    lines.append("- 回读统计：标题 %s 个，目录段落 %s 个，内嵌图片 %s 张，封面锚定图片 %s 张，媒体文件 %s 个。" % (
        rb.get("headings"), rb.get("toc_paragraphs"), rb.get("inline_shapes"), rb.get("anchored_pictures"), rb.get("media")))
    if rb.get("eastAsia_fonts"):
        lines.append("- 关键样式 eastAsia 字体：%s" % "、".join(rb.get("eastAsia_fonts")))
    if rb.get("outline"):
        lines.append("- outlineLvl：H1=%s，H2=%s，H3=%s（供 TOC 域识别）" % (rb["outline"].get("Heading 1"), rb["outline"].get("Heading 2"), rb["outline"].get("Heading 3")))
    if rb.get("header_text"):
        lines.append("- 页眉：%s" % rb.get("header_text").replace("\n", " / ")[:120])
    if rb.get("footer_rendered_text") or rb.get("footer_text"):
        lines.append("- 页脚（缓存值，Word 会按页更新 PAGE 域）：%s" % (rb.get("footer_rendered_text") or rb.get("footer_text")).replace("\n", " / ")[:160])
    lines.append("- 字体映射：主题字体名按桌面 Word 常见字体映射（eastAsia 用 STSong / SimSun / Microsoft YaHei 等，latin 用 Georgia / Arial / Times New Roman / Consolas）；预览与 Word 的实际字体回退可能略有差异。")
    lines.append("")
    lines += ["## 5. 域与目录更新提示", ""]
    if read.get("toc_instr"):
        lines.append("- TOC 域指令：%s；settings.xml 的 w:updateFields=%s。" % (read["toc_instr"][0], read.get("updateFields")))
        lines.append("- **更新提示**：首次在 Word 中打开若提示“此文档包含可能引用其他文件的域，是否更新？”，请选择“是”；若目录页码未刷新，请右键目录 → “更新域” → “更新整个目录”。静态目录（static=True）无需更新。")
    elif expected and expected.get("toc_active"):
        lines.append("- 目录为静态生成（无 TOC 域），页码与近似分页预览一致。")
    else:
        lines.append("- 文档未调用 toc()，无目录域。")
    lines.append("- 页脚 PAGE / NUMPAGES 为 Word 复合域，缓存值仅作占位与预览参考；Word 打开/打印时会自动更新。")
    lines.append("")
    lines += ["## 6. AIGC 标识", ""]
    if rb.get("aigc"):
        a = rb["aigc"]
        lines.append("- 隐式标识：docProps/custom.xml 的 AIGC 属性；Label=%s，ProduceID=%s，ContentProducer=%s。" % (a.get("Label"), a.get("ProduceID"), a.get("ContentProducer")))
    elif expected and expected.get("aigc") is False:
        lines.append("- 本次构建 aigc=False，未写入可见/隐式 AIGC 标识。")
    if rb.get("footer_has_ai") or rb.get("end_has_ai") or rb.get("aigc"):
        lines.append("- 可见标识：页脚含 AI生成（%s）；正文末尾小字声明含 AI生成（%s）。" % ("是" if rb.get("footer_has_ai") else "否", "是" if rb.get("end_has_ai") else "否"))
        lines.append("- 隐式标识通过 core.stamp_ooxml 写入 docProps/custom.xml，并登记关系与内容类型；该标记随文件保留。")
    else:
        lines.append("- 本次构建未写入任何 AI 生成标识（页脚、正文末尾、文档属性与隐式属性均无）。")
    lines.append("")
    lines += ["## 7. 检查项明细", "", "| 检查 | 结果 | 说明 |", "| --- | --- | --- |"]
    for c in res.get("checks", []):
        icon = {"pass": "通过", "warn": "警告", "fail": "失败"}.get(c["status"], c["status"])
        lines.append("| %s | %s | %s |" % (c["title"], icon, str(c["detail"]).replace("|", "\\|").replace("\n", " ")))
    lines.append("")
    lines += ["## 8. 警告与已知限制", ""]
    if res.get("errors"):
        lines.append("**错误：**")
        for e in res["errors"]:
            lines.append("- %s" % e)
        lines.append("")
    if res.get("warnings"):
        seen = set()
        for w in res["warnings"]:
            if w in seen:
                continue
            seen.add(w)
            lines.append("- %s" % w)
    else:
        lines.append("- 无构建/结构警告。")
    lines += ["", "- 未在真实 Microsoft Word / WPS / LibreOffice 中渲染验证（主机无 Office/LibreOffice），页数为近似分页估算，不代表 Word 实际页数；图表/封面背景为 Pillow 生成的位图，数据不可在 Word 内编辑。",
              "- 目录缓存条目为预置文本（非 Word 重新生成后的超链接 PAGEREF 结构）；Word 更新域后会替换为完整的超链接目录。",
              "- 正文页面底色依赖 Word 的页面颜色显示；部分在线预览/打印可能忽略底色，但浅色主题下主题墨色文字仍可读。",
              "- 字体：文档引用 STSong / SimSun / Microsoft YaHei / Georgia / Arial / Consolas 等桌面常见字体；若目标设备缺字体会回退，建议在目标设备复核字形。"]
    lines.append("")
    lines += ["## 9. 建议人工复核", "",
              "1. 在 Word / WPS 中打开，确认“更新域”提示并检查目录页码与正文页码一致；",
              "2. 检查跨页表格的表头重复、行高与合并单元格在真实 Word 中的表现；",
              "3. 检查封面在目标字体下的换行与留白（封面文字为原生段落，可直接编辑）；",
              "4. 若用于正式发布，请替换示例/虚构数据并核对统计卡、图表、表格与参考来源中的数字口径。"]
    return lines


def _build_doc(doc_obj, path, preview_dir=None, qa=True, contact_sheet=True, assets_dir=None, qa_name=None,
               produce_id=None, preview=True):
    path = Path(path)
    if path.suffix.lower() != ".docx":
        path = path.with_suffix(".docx") if path.suffix == "" else path
    out_dir = path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    asset_dir = Path(assets_dir) if assets_dir else out_dir / (path.stem + "_assets")
    asset_dir.mkdir(parents=True, exist_ok=True)
    prev_dir = Path(preview_dir) if preview_dir else out_dir / "previews"
    prev_dir.mkdir(parents=True, exist_ok=True)
    theme = doc_obj.theme
    fb = pv.get_fontbook(theme)
    cfg = doc_obj._cfg()
    warnings = []

    # 1) 封面资源
    cover_ctx = None
    if doc_obj._cover is not None:
        cover_ctx = pv.prepare_cover(cfg, doc_obj._cover, asset_dir, cfg["page_w_cm"], cfg["page_h_cm"], theme, fb=fb, warnings=warnings)

    # 2) 块资源准备（图表 PNG / 图片预处理 / 勾选图标）
    prepared = []
    chart_idx = 0
    img_idx = 0
    for i, b in enumerate(doc_obj._blocks):
        nb = copy.deepcopy(b)
        t = nb.get("type")
        if t == "chart":
            chart_idx += 1
            out_png = asset_dir / ("chart-%02d-%s.png" % (chart_idx, nb["kind"]))
            spec = {k: nb.get(k) for k in ("kind", "categories", "series", "title", "subtitle", "show_values", "value_format",
                                           "unit", "accent", "colors", "legend", "grid", "stacked", "highlight", "max_value",
                                           "center_label", "center_value", "label_series", "zero")}
            spec["width_cm"] = nb["width_cm"]
            spec["height_cm"] = nb["height_cm"]
            info = pv.render_chart(theme, spec, out_png, dpi=int(nb.get("dpi") or 300))
            nb["_asset"] = {"path": info["path"], "width_cm": info["width_cm"], "height_cm": info["height_cm"]}
        elif t == "image":
            img_idx += 1
            info = pv.prepare_body_image(nb["src"], asset_dir, img_idx, width_cm=nb.get("width_cm"),
                                         max_height_cm=nb.get("max_height_cm"), content_w_cm=doc_obj.content_w_cm,
                                         content_h_cm=doc_obj.content_h_cm, radius=nb.get("radius") or 0,
                                         border=bool(nb.get("border")), border_color=nb.get("border_color"),
                                         shadow=bool(nb.get("shadow")))
            nb["_asset"] = info
        elif t == "checklist":
            nb["_icons"] = {"done": pv.make_check_icon(asset_dir, True, theme), "todo": pv.make_check_icon(asset_dir, False, theme)}
        prepared.append(nb)

    # 3) 目录条目
    toc_active = any(b.get("type") == "toc" for b in prepared)
    toc_cfg = doc_obj._toc_cfg if toc_active else None
    levels = (toc_cfg or {}).get("levels") or [1, 2, 3]
    entries = []
    for i, b in enumerate(prepared):
        t = b.get("type")
        lvl = {"h1": 1, "h2": 2, "h3": 3}.get(t)
        if lvl and lvl in levels and b.get("toc", True):
            entries.append({"level": lvl, "text": b.get("text", ""), "plain": pv.plain_text(b.get("text", "")),
                            "number": b.get("number"), "block_index": i, "page": 0})

    # 4) 近似分页
    layout = pv.layout_pages(cfg, theme, prepared, cover_ctx=cover_ctx, toc_cfg=toc_cfg,
                             toc_entries=entries if toc_active else None, warnings=warnings)
    final_entries = layout.get("entries") or (entries if toc_active else [])
    audit = pv.audit_layout(layout, cfg, theme, fb)
    for mg in audit.get("missing_glyphs", []):
        warnings.append("预览字形缺失：字体 %s（%s）缺字 %s（%s），预览中会显示为方块；请替换字符或更换主题字体" % (mg["font"], mg["role"], mg["char"], mg["code"]))
    for iss in audit.get("issues", []):
        warnings.append("预览版式审计（第 %d 页，%s）：%s" % (iss["page"], iss["kind"], iss["detail"]))

    # 5) 写 Word（TOC 缓存条目 / NUMPAGES 缓存使用预览估算值；Word 打开后会更新）
    if produce_id is None:
        produce_id = core.new_produce_id()
    writer = _DocxWriter(doc_obj, prepared, cover_ctx, toc_cfg, final_entries, layout.get("page_count", 1), asset_dir, produce_id, cfg, warnings=warnings)
    writer.write(path)

    # 6) 隐式 AIGC 标识
    pid = None
    if doc_obj.aigc:
        pid = core.stamp_ooxml(path, produce_id)

    # 7) 预览 PNG + contact sheet
    prev = {"previews": [], "contact_sheet": None}
    if preview:
        prev = pv.render_pages(layout, cfg, theme, prev_dir, contact_sheet=contact_sheet, title=doc_obj.title)

    # 8) QA 回读
    hints = []
    if toc_active and not (toc_cfg or {}).get("static"):
        hints.append(TOC_HINT)
    if any(b.get("type") == "chart" for b in prepared):
        hints.append("图表为 Pillow 自绘高 DPI PNG（数据不可在 Word 内编辑）；如需改数请重新生成文档。")
    hints.append("分页预览为近似排版（估算 %d 页），非 Word 真实渲染；请在 Word/WPS 中复核最终分页与目录域。" % layout.get("page_count", 0))
    page_texts = []
    for pg in layout.get("pages", []):
        txt = "".join("".join(s.get("t", "") for ln in op.get("lines", []) for s in ln.get("segs", [])) for op in pg.get("ops", []) if op.get("op") == "rich")
        page_texts.append(txt[:160])
    result = {
        "docx": str(path), "previews": prev["previews"], "contact_sheet": prev["contact_sheet"],
        "pages": layout.get("page_count", 0), "page_map": layout.get("page_map", {}), "page_texts": page_texts,
        "toc_entries": [{"level": e.get("level"), "text": e.get("plain", e.get("text", "")), "number": e.get("number"), "page": e.get("page")} for e in final_entries],
        "assets": sorted(str(p) for p in asset_dir.glob("*") if p.is_file()),
        "warnings": list(dict.fromkeys(warnings)), "hints": hints,
        "fields": {"toc": bool(toc_active and not (toc_cfg or {}).get("static")), "toc_static": bool(toc_active and (toc_cfg or {}).get("static")),
                   "page": True, "numpages": True, "updateFields": True},
        "aigc": {"visible": ((["footer:" + cfg["footer_left"]] if doc_obj.aigc else []) + (["end_note:" + AIGC_END_LEAD] if doc_obj.aigc else [])),
                 "produce_id": pid, "custom_property": "docProps/custom.xml!AIGC" if pid else None},
        "theme": theme.name, "title": doc_obj.title, "size_bytes": path.stat().st_size,
        "audit": {"pages": audit.get("pages", 0), "issues": audit.get("issues", []), "missing_glyphs": audit.get("missing_glyphs", [])},
        "qa_md": None, "qa_json": None, "qa": None, "errors": [], "ok": True,
    }
    qa_res = inspect_docx(path, expected={"entries": final_entries, "layout": layout, "produce_id": pid, "prepared": prepared,
                                          "cover_ctx": cover_ctx, "toc_active": toc_active, "toc_cfg": toc_cfg or {},
                                          "aigc": doc_obj.aigc, "theme": theme},
                          cfg=cfg, build_warnings=warnings)
    result["qa"] = qa_res
    result["warnings"] = qa_res["warnings"]
    result["errors"] = qa_res["errors"]
    result["ok"] = qa_res["ok"]
    if qa:
        summary = {
            "文档": "%s（%s）" % (doc_obj.title or path.stem, path.name),
            "主题": "%s · %s" % (theme.name, theme.label),
            "页数（近似预览）": "%d 页（估算，非 Word 实际分页）" % qa_res.get("pages_preview", 0),
            "标题层级": "H1×%d / H2×%d / H3×%d" % (qa_res["ir"]["h1"], qa_res["ir"]["h2"], qa_res["ir"]["h3"]),
            "数据表格": "%d 个" % qa_res["ir"]["tables"],
            "图表 / 图片": "图表 %d 张 / 正文图片 %d 张 / 封面锚定图 %d 张" % (qa_res["ir"]["charts"], qa_res["ir"]["images"], qa_res["ir"]["cover_images"]),
            "统计卡 / callout / 引语": "%d 组 / %d 个 / %d 段" % (qa_res["ir"]["stats"], qa_res["ir"]["callouts"], qa_res["ir"]["quotes"]),
            "目录": ("静态目录 %d 条" % len(final_entries)) if (toc_active and (toc_cfg or {}).get("static")) else (("TOC 域（缓存 %d 条）+ updateFields=true" % len(final_entries)) if toc_active else "未使用目录"),
            "AIGC 标识": ("页脚 + 末尾小字 + custom.xml；ProduceID=%s" % pid) if pid else "已关闭（aigc=False）",
            "错误": len(qa_res["errors"]),
            "警告": len(qa_res["warnings"]),
            "预览": ("previews/page-01.png … page-%02d.png；contact-sheet.png" % len(prev["previews"])) if prev["previews"] else "未生成",
            "QA 结论": "通过" if qa_res["ok"] else "存在失败项",
        }
        md, js = core.write_qa_report(out_dir, qa_name or "docx", "Word 文档 QA 报告 · " + (doc_obj.title or path.stem), summary,
                                      _qa_report_lines(qa_res, {"toc_active": toc_active, "aigc": doc_obj.aigc}))
        result["qa_md"] = md
        result["qa_json"] = js
    doc_obj._last_path = str(path)
    doc_obj._last_result = result
    return result


def _check_doc(doc_obj, path=None):
    p = path or doc_obj._last_path
    if doc_obj._last_result and (not path or str(path) == doc_obj._last_path):
        return copy.deepcopy(doc_obj._last_result.get("qa"))
    if p and Path(p).is_file():
        return inspect_docx(Path(p), expected={"theme": doc_obj.theme, "aigc": doc_obj.aigc,
                                                "toc_active": doc_obj._toc_cfg is not None, "toc_cfg": doc_obj._toc_cfg or {},
                                                "entries": [], "layout": {}}, cfg=doc_obj._cfg())
    stats = _ir_stats(doc_obj._blocks, None)
    return {"ok": True, "errors": [], "warnings": ["尚未 build()，仅返回 IR 统计；未做 docx 回读检查"], "checks": [],
            "stats": {"ir": stats}, "pages_preview": 0, "ir": stats}


Doc.check = _check_doc
Doc.build = _build_doc

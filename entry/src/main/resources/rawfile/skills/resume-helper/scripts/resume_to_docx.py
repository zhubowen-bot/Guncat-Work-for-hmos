#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""resume_to_docx.py — 把 Markdown 简历排成 ATS 友好的单栏 DOCX（纯 python-docx，离线可跑）。

用法:
  python3 .skills/resume-helper/scripts/resume_to_docx.py resume.md -o out/林晓_后端开发工程师_简历.docx
  python3 .skills/resume-helper/scripts/resume_to_docx.py resume.md -o out/resume.docx --font 微软雅黑 --accent 1F4E79 --margin-cm 1.6
  python3 .skills/resume-helper/scripts/resume_to_docx.py resume.md -o out/resume.docx --no-color   # 全黑，保守 ATS/打印

版式（ATS 友好基线）:
  * A4 单栏；页边距默认 1.6cm（可调）；无表格、无文本框、无图片、无页眉页脚、无分栏；
  * 姓名 20pt 粗体主题色；联系方式/意向 9.5pt 灰色；章节标题 12pt 粗体 + 细分隔线；
  * 条目标题 10.5pt 粗体，日期以右对齐制表位排在行尾；要点使用手动“• + 制表位”悬挂缩进，不依赖 Word 自动编号；
  * 正文 10.5pt，默认 1.12 倍行距；字体默认 微软雅黑（中文）+ Arial（西文），可用 --font/--latin-font 替换。

边界: 这是 ATS/打印友好的单栏基线，不追求设计感；需要品牌化/多栏/图表时用 docx 技能或 guncat_office。
      无 Word/LibreOffice 渲染，不保证分页与每页容量；不生成 PDF（请用户在 Word/WPS 中“另存为 PDF”）。
      支持 Markdown 子集：# 姓名、## 章节、### 条目标题、**粗体**、`code`、[文字](链接)、- / * / • 列表；不支持表格/图片/HTML。
退出码: 0 成功；1 输入/输出错误；2 参数错误。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):  # Windows 重定向/管道下输出 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

DEFAULT_FONT = "微软雅黑"
DEFAULT_LATIN = "Arial"
DEFAULT_ACCENT = "1F4E79"
DEFAULT_MARGIN_CM = 1.6
ENTRY_DATE_RE = re.compile(
    r"(?:[|｜]\s*)?((?:19|20)\d{2}\s*[.\-/年]\s*\d{1,2}\s*月?\s*(?:-|–|—|~|～|至|to)\s*(?:至今|现在|今|present|now|(?:19|20)\d{2}\s*[.\-/年]\s*\d{1,2}\s*月?))\s*$",
    re.I,
)
ENTRY_YEAR_RE = re.compile(r"(?:[|｜]\s*)?((?:19|20)\d{2}\s*(?:-|–|—|~|至|to)\s*(?:至今|现在|present|now|(?:19|20)\d{2}))\s*$", re.I)
BULLET_RE = re.compile(r"^([ \t]*)[-*•·▪]\s+(.*)$")


class RenderError(Exception):
    """可读的输入/内容错误。"""


def strip_inline(text: str) -> str:
    s = (text or "").strip()
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: m.group(1) if m.group(1).strip() == m.group(2).strip() else f"{m.group(1)}（{m.group(2)}）", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return s.strip()


def parse_markdown(text: str):
    """返回 (name, blocks)。blocks: (kind, text, indent_level)；kind ∈ section/entry/bullet/paragraph。"""
    name: str | None = None
    blocks: list[tuple[str, str, int]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            continue
        if s.startswith("<!--"):
            continue
        if name is None and not blocks:
            m = re.match(r"^#\s+(.*)$", s)
            if m:
                name = strip_inline(m.group(1))
                continue
            if not s.startswith("#"):
                name = strip_inline(s)
                continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            level = len(m.group(1))
            title = strip_inline(m.group(2))
            if not title:
                continue
            blocks.append(("section" if level <= 2 else "entry", title, 0))
            continue
        bm = BULLET_RE.match(raw)
        if bm:
            spaces = len(bm.group(1).expandtabs(4))
            level = 0 if spaces < 2 else min(2, spaces // 2)
            blocks.append(("bullet", bm.group(2).strip(), level))
            continue
        plain = strip_inline(s)
        # 条目标题：**公司** | 职位 | 日期（结尾带日期区间）或 “**机构** | 职位” 形式
        if ENTRY_DATE_RE.search(plain) or ENTRY_YEAR_RE.search(plain) or re.match(r"^\*\*.+?\*\*", s) and "|" in s:
            blocks.append(("entry", s, 0))
            continue
        blocks.append(("paragraph", s, 0))
    return name, blocks


def normalize_hex(value: str, label: str) -> str:
    v = (value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", v):
        raise RenderError(f"{label} 需为 6 位十六进制颜色（如 1F4E79），收到: {value!r}")
    return v.upper()


def set_run(run, *, east: str, latin: str, size: float, bold: bool = False, color: str = "000000") -> None:
    run.font.name = latin
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:ascii"), latin)
    rfonts.set(qn("w:hAnsi"), latin)
    rfonts.set(qn("w:eastAsia"), east)
    rfonts.set(qn("w:cs"), latin)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def add_inline_runs(paragraph, text: str, *, east: str, latin: str, size: float, color: str, base_bold: bool = False) -> None:
    """渲染 **粗体**、`行内代码`、[文字](链接)；其余按普通文本。"""
    pos = 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            run = paragraph.add_run(text[pos:m.start()])
            set_run(run, east=east, latin=latin, size=size, bold=base_bold, color=color)
        token = m.group(0)
        if token.startswith("**"):
            run = paragraph.add_run(token[2:-2])
            set_run(run, east=east, latin=latin, size=size, bold=True, color=color)
        elif token.startswith("`"):
            run = paragraph.add_run(token[1:-1])
            set_run(run, east=east, latin=latin, size=size, bold=base_bold, color=color)
        else:
            lm = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token)
            label, url = lm.group(1), lm.group(2)
            run = paragraph.add_run(label if label.strip() == url.strip() else f"{label}（{url}）")
            set_run(run, east=east, latin=latin, size=size, bold=base_bold, color=color)
        pos = m.end()
    if pos < len(text):
        run = paragraph.add_run(text[pos:])
        set_run(run, east=east, latin=latin, size=size, bold=base_bold, color=color)


def bottom_border(paragraph, color: str, size: int = 6, space: int = 2) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    old = ppr.find(qn("w:pBdr"))
    if old is not None:
        ppr.remove(old)
    pbdr = OxmlElement("w:pBdr")
    el = OxmlElement("w:bottom")
    el.set(qn("w:val"), "single")
    el.set(qn("w:sz"), str(size))
    el.set(qn("w:space"), str(space))
    el.set(qn("w:color"), color)
    pbdr.append(el)
    successors = (
        "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
        "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
        "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
        "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
        "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
    )
    ppr.insert_element_before(pbdr, *successors)


def split_entry_date(text: str) -> tuple[str, str | None]:
    """把条目标题拆为（左标题, 右侧日期）。兼容结尾的 2022.07 - 至今 / 2022.09 - 2023.06。"""
    plain = strip_inline(text)
    for regex in (ENTRY_DATE_RE, ENTRY_YEAR_RE):
        m = regex.search(plain)
        if m:
            left = plain[:m.start()].rstrip(" |｜-–—\t")
            date_text = m.group(1).strip()
            if left:
                return left, date_text
            return plain, None
    return plain, None


def build_docx(name: str, blocks, out_path: Path, *, font: str, latin: str, accent: str, no_color: bool, margin_cm: float, line_spacing: float) -> dict:
    if no_color:
        accent = "000000"
        c_name = c_section = c_entry = c_text = c_date = c_contact = "000000"
    else:
        c_name = accent
        c_section = accent
        c_entry = "111827"
        c_text = "1F2937"
        c_date = "4B5563"
        c_contact = "374151"

    doc = Document()
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(section, attr, Cm(margin_cm))
    section.header_distance = Cm(0.8)
    section.footer_distance = Cm(0.8)
    content_width = Cm(21.0 - 2 * margin_cm)

    normal = doc.styles["Normal"]
    normal.font.name = latin
    npr = normal.element.get_or_add_rPr()
    nrfonts = npr.get_or_add_rFonts()
    nrfonts.set(qn("w:ascii"), latin)
    nrfonts.set(qn("w:hAnsi"), latin)
    nrfonts.set(qn("w:eastAsia"), font)
    nrfonts.set(qn("w:cs"), latin)
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string(c_text)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = line_spacing

    counts = {"sections": 0, "entries": 0, "bullets": 0, "paragraphs": 0}

    def new_para(space_before: float = 0.0, space_after: float = 0.0):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(space_before)
        pf.space_after = Pt(space_after)
        pf.line_spacing = line_spacing
        pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        return p

    # 姓名
    p = new_para(space_before=0.0, space_after=2.0)
    pf = p.paragraph_format
    pf.line_spacing = 1.0
    add_inline_runs(p, name, east=font, latin=latin, size=20.0, color=c_name, base_bold=True)

    seen_section = False
    for kind, text, level in blocks:
        if kind == "section":
            seen_section = True
            p = new_para(space_before=9.0, space_after=3.0)
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = 1.0
            add_inline_runs(p, text, east=font, latin=latin, size=12.0, color=c_section, base_bold=True)
            bottom_border(p, accent if not no_color else "000000", size=6, space=2)
            counts["sections"] += 1
        elif kind == "entry":
            seen_section = True
            p = new_para(space_before=7.0, space_after=1.0)
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = 1.08
            p.paragraph_format.tab_stops.add_tab_stop(content_width, WD_TAB_ALIGNMENT.RIGHT)
            left, date_text = split_entry_date(text)
            add_inline_runs(p, left, east=font, latin=latin, size=10.5, color=c_entry, base_bold=True)
            if date_text:
                run = p.add_run("\t" + date_text)
                set_run(run, east=font, latin=latin, size=9.5, bold=False, color=c_date)
            counts["entries"] += 1
        elif kind == "bullet":
            p = new_para(space_before=0.0, space_after=1.5)
            left_cm = 0.45 + 0.45 * level
            pf = p.paragraph_format
            pf.left_indent = Cm(left_cm)
            pf.first_line_indent = Cm(-left_cm)
            pf.tab_stops.add_tab_stop(Cm(left_cm), WD_TAB_ALIGNMENT.LEFT)
            run = p.add_run("•\t")
            set_run(run, east=font, latin=latin, size=10.5, bold=True, color=accent)
            add_inline_runs(p, text, east=font, latin=latin, size=10.5, color=c_text)
            counts["bullets"] += 1
        else:
            p = new_para(space_before=0.0, space_after=2.0)
            if not seen_section:
                add_inline_runs(p, text, east=font, latin=latin, size=9.5, color=c_contact)
            else:
                add_inline_runs(p, text, east=font, latin=latin, size=10.5, color=c_text)
            counts["paragraphs"] += 1

    doc.core_properties.title = name
    doc.core_properties.author = name
    doc.core_properties.subject = "简历"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="把 Markdown 简历排成 ATS 友好的单栏 DOCX（A4、无表格、无图片、无页眉页脚）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n"
                "  python3 .skills/resume-helper/scripts/resume_to_docx.py resume.md -o out/林晓_后端开发工程师_简历.docx\n"
                "  python3 .skills/resume-helper/scripts/resume_to_docx.py resume.md -o out/resume.docx --no-color --margin-cm 1.5\n"),
    )
    parser.add_argument("input", help="Markdown 简历文件（.md/.markdown/.txt，UTF-8）")
    parser.add_argument("--output", "-o", required=True, help="输出 .docx 路径")
    parser.add_argument("--font", default=DEFAULT_FONT, help=f"中文字体（默认 {DEFAULT_FONT}；可用 宋体/思源黑体 等）")
    parser.add_argument("--latin-font", default=DEFAULT_LATIN, help=f"西文字体（默认 {DEFAULT_LATIN}；ATS 友好可选 Arial/Calibri）")
    parser.add_argument("--accent", default=DEFAULT_ACCENT, help=f"主题色（6 位十六进制，默认 {DEFAULT_ACCENT}）")
    parser.add_argument("--no-color", action="store_true", help="全黑输出（保守 ATS/打印；主题色与灰色全部改黑色）")
    parser.add_argument("--margin-cm", type=float, default=DEFAULT_MARGIN_CM, help=f"页边距（cm，四边相同；默认 {DEFAULT_MARGIN_CM}，建议 1.4–2.0）")
    parser.add_argument("--line-spacing", type=float, default=1.12, help="正文行距倍数（默认 1.12，建议 1.05–1.3）")
    args = parser.parse_args(argv)

    src = Path(args.input)
    out = Path(args.output)
    if not src.is_file():
        print(f"[错误] 找不到输入文件: {src}", file=sys.stderr)
        return 1
    if src.suffix.lower() not in (".md", ".markdown", ".txt"):
        print(f"[错误] 输入需为 Markdown/TXT（.md/.markdown/.txt）；收到 {src.suffix!r}。若源是 DOCX，请直接用 Word/WPS 修改或先提取 Markdown。", file=sys.stderr)
        return 1
    if out.suffix.lower() != ".docx":
        print(f"[错误] 输出文件需以 .docx 结尾: {out}", file=sys.stderr)
        return 1
    try:
        if out.exists() and out.resolve() == src.resolve():
            print("[错误] 输出路径不能与输入相同", file=sys.stderr)
            return 1
    except OSError:
        pass
    if not (1.0 <= args.margin_cm <= 2.5):
        print(f"[错误] --margin-cm 建议在 1.0–2.5 之间，收到 {args.margin_cm}", file=sys.stderr)
        return 1
    if not (1.0 <= args.line_spacing <= 1.6):
        print(f"[错误] --line-spacing 建议在 1.0–1.6 之间，收到 {args.line_spacing}", file=sys.stderr)
        return 1
    try:
        accent = normalize_hex(args.accent, "--accent")
    except RenderError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1
    try:
        text = src.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        print("[错误] 输入文件不是 UTF-8 编码；请另存为 UTF-8 后重试", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法读取输入: {exc}", file=sys.stderr)
        return 1
    if not text.strip():
        print("[错误] 输入内容为空", file=sys.stderr)
        return 1
    name, blocks = parse_markdown(text)
    if not name:
        print("[错误] 未识别到姓名/标题行；请在首行写姓名（或使用“# 姓名”）", file=sys.stderr)
        return 1
    if not any(kind == "section" for kind, _, _ in blocks):
        print("[提示] 未检测到“## 章节”标题；将按连续段落排版，请确认 Markdown 使用了 ## 章节标题。")
    try:
        counts = build_docx(name, blocks, out, font=args.font, latin=args.latin_font, accent=accent, no_color=args.no_color, margin_cm=args.margin_cm, line_spacing=args.line_spacing)
    except PermissionError as exc:
        print(f"[错误] 无法写入输出文件（可能被 Word/WPS 占用）: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 生成失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"已生成: {out}")
    print(f"姓名: {name} | 主题色: {'全黑' if args.no_color else '#' + accent} | 字体: {args.font} / {args.latin_font} | 页边距: {args.margin_cm:g}cm | 行距: {args.line_spacing:g}")
    print(f"结构: 章节 {counts['sections']} | 条目 {counts['entries']} | 要点 {counts['bullets']} | 段落 {counts['paragraphs']}；单栏、无表格/图片/页眉页脚。")
    print("边界: 未做 Word/LibreOffice 渲染，不保证分页与页数；请在 Word/WPS 中打开目检，再“另存为 PDF”；可用 resume_lint.py 复查内容。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

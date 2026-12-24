#!/usr/bin/env python3
"""Guncat Skills · Markdown → 排版 PDF（reportlab）。

支持：#/##/### 标题、段落、-/* 无序列表、1. 有序列表、> 引用、``` 代码块、| 表格 |、--- 分隔线、**粗体**、`行内代码`。
自动使用可用中文字体（设备 /system/fonts 或 Windows 微软雅黑/黑体）；纯英文无字体时用 Helvetica。
含中日韩文字但找不到可嵌入的 TrueType 字体时默认报错退出，只有显式传 --allow-helvetica-fallback 才允许回退（会缺字）。
示例：
  python3 pdf_create.py report.md -o output/report.pdf --title "季度分析报告" --page-numbers
"""
from __future__ import annotations
import argparse, html, os, re, sys
from pathlib import Path

try:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle,
                                    PageBreak, KeepTogether, Preformatted)
except Exception as exc:
    print(f"[pdf_create] 缺少 reportlab: {exc}", file=sys.stderr); sys.exit(2)


def font_candidates() -> list[str]:
    cands = []
    env = os.environ.get('PDF_CJK_FONT')
    if env: cands.append(env)
    cands += [
        '/system/fonts/HarmonyOS_Sans_SC.ttf', '/system/fonts/ShuS-SC.ttf', '/system/fonts/HarmonyOS_Sans.ttf', '/system/fonts/NotoSansCJK-Regular.ttf',
        '/system/fonts/NotoSansCJK-Regular.ttc', '/system/fonts/NotoSerifCJK-Regular.ttc',
        'C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/msyh.ttf', 'C:/Windows/Fonts/simhei.ttf',
        'C:/Windows/Fonts/simsun.ttc', 'C:/Windows/Fonts/Deng.ttf',
        # Prefer TrueType-outline CJK for reportlab; Noto CJK .ttc on Linux is CFF (OTF) and reportlab TTFont cannot embed it.
        '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc', '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
        '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    ]
    return cands


def register_cjk_font(name: str) -> str | None:
    """Try each candidate; return the first font reportlab can actually embed."""
    for c in font_candidates():
        if not (c and os.path.isfile(c)):
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, c, subfontIndex=0))
            return c
        except Exception:
            continue
    return None


def _needs_cjk(text: str) -> bool:
    """文本是否含中日韩文字/全角标点；这些字符不能依赖 Helvetica 回退。"""
    for ch in text:
        cp = ord(ch)
        if (0x2E80 <= cp <= 0x9FFF or 0xAC00 <= cp <= 0xD7AF or 0xF900 <= cp <= 0xFAFF
                or 0xFE30 <= cp <= 0xFE4F or 0xFF00 <= cp <= 0xFFEF or 0x20000 <= cp <= 0x2FA1F):
            return True
    return False


def esc(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
    s = re.sub(r'(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)', r'<i>\1</i>', s)
    s = re.sub(r'`([^`]+)`', r'<font face="Courier">\1</font>', s)
    return s


def parse_table(lines: list[str]):
    rows = []
    for ln in lines:
        s = ln.strip()
        if not s.startswith('|'): continue
        cells = [c.strip() for c in s.strip('|').split('|')]
        if all(re.fullmatch(r':?-{2,}:?', c or '') for c in cells): continue
        rows.append(cells)
    return rows


def build_story(md: str, styles: dict):
    story = []
    lines = md.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        if not line:
            i += 1; continue
        if line.startswith('```'):
            j = i + 1; buf = []
            while j < len(lines) and not lines[j].strip().startswith('```'):
                buf.append(lines[j]); j += 1
            story.append(Preformatted('\n'.join(buf), styles['code']))
            story.append(Spacer(1, 3 * mm)); i = j + 1; continue
        if line.startswith('|') and i + 1 < len(lines) and lines[i + 1].strip().startswith('|'):
            j = i; buf = []
            while j < len(lines) and lines[j].strip().startswith('|'):
                buf.append(lines[j]); j += 1
            rows = parse_table(buf)
            if rows:
                ncol = max(len(r) for r in rows)
                data = [[Paragraph(esc(c), styles['table']) for c in (r + [''] * (ncol - len(r)))] for r in rows]
                avail = getattr(styles, '_avail', 170 * mm)
                t = Table(data, colWidths=[avail / ncol] * ncol, repeatRows=1)
                t.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#EAF1FB')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#13213A')),
                    ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#B8C7DC')),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
                    ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F7F9FC')]),
                ]))
                story.append(t); story.append(Spacer(1, 4 * mm))
            i = j; continue
        if re.fullmatch(r'-{3,}|\*{3,}', line):
            story.append(Spacer(1, 3 * mm)); story.append(Table([['']], colWidths=[170 * mm], rowHeights=[0.3], style=TableStyle([('LINEBELOW', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1'))]))); story.append(Spacer(1, 3 * mm)); i += 1; continue
        m = re.match(r'^(#{1,6})\s+(.*)$', line)
        if m:
            level = len(m.group(1)); text = m.group(2).strip()
            style = 'h1' if level == 1 else ('h2' if level == 2 else ('h3' if level == 3 else 'h4'))
            story.append(Paragraph(esc(text), styles[style]))
            i += 1; continue
        m = re.match(r'^[-*+]\s+(.*)$', line)
        if m:
            story.append(Paragraph('• ' + esc(m.group(1)), styles['bullet'])); i += 1; continue
        m = re.match(r'^(\d+)[.)]\s+(.*)$', line)
        if m:
            story.append(Paragraph(f"{m.group(1)}. " + esc(m.group(2)), styles['bullet'])); i += 1; continue
        if line.startswith('>'):
            buf = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                buf.append(lines[i].strip().lstrip('>').strip()); i += 1
            story.append(Paragraph(esc(' '.join(buf)), styles['quote'])); continue
        # paragraph: gather until blank / block marker
        buf = [line]; i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r'^(#{1,6}\s|[-*+]\s|\d+[.)]\s|>|\||```|---)', lines[i].strip()):
            buf.append(lines[i].strip()); i += 1
        story.append(Paragraph(esc(' '.join(buf)), styles['body']))
    return story


def make_styles(font: str, base: float, leading: float, accent: str) -> dict:
    ss = getSampleStyleSheet()
    def S(name, **kw):
        opts = dict(fontName=font, fontSize=base, leading=leading,
                    textColor=colors.HexColor('#1F2937'), spaceAfter=2 * mm)
        opts.update(kw)
        return ParagraphStyle(name, parent=ss['Normal'], **opts)
    styles = {
        'body': S('Body'),
        'h1': S('H1', fontSize=base * 1.9, leading=leading * 1.8, textColor=colors.HexColor('#0F172A'), spaceBefore=4 * mm, spaceAfter=4 * mm, alignment=TA_LEFT),
        'h2': S('H2', fontSize=base * 1.42, leading=leading * 1.35, textColor=colors.HexColor(accent), spaceBefore=5 * mm, spaceAfter=2.5 * mm),
        'h3': S('H3', fontSize=base * 1.16, leading=leading * 1.12, textColor=colors.HexColor('#0F172A'), spaceBefore=4 * mm, spaceAfter=2 * mm),
        'h4': S('H4', fontSize=base, leading=leading, textColor=colors.HexColor('#334155'), spaceBefore=3 * mm),
        'bullet': S('Bullet', leftIndent=6 * mm, firstLineIndent=-4 * mm, spaceAfter=1.2 * mm),
        'quote': S('Quote', leftIndent=6 * mm, textColor=colors.HexColor('#475569'), backColor=colors.HexColor('#F1F5F9'), borderPadding=6, spaceBefore=2 * mm, spaceAfter=3 * mm),
        'table': S('Table', fontSize=base * 0.88, leading=leading * 0.9, spaceAfter=0),
        'code': ParagraphStyle('Code', parent=ss['Code'], fontName='Courier', fontSize=base * 0.82, leading=leading * 0.86, textColor=colors.HexColor('#1E293B'), backColor=colors.HexColor('#F8FAFC'), borderPadding=6, leftIndent=2 * mm, spaceBefore=2 * mm, spaceAfter=3 * mm),
    }
    return styles


def main() -> int:
    ap = argparse.ArgumentParser(description="Markdown → 排版 PDF（reportlab，自动中文字体）")
    ap.add_argument('input', help='Markdown 输入文件')
    ap.add_argument('-o', '--output', required=True, help='输出 PDF 路径')
    ap.add_argument('--title', default='', help='封面标题（可选；默认用文件名）')
    ap.add_argument('--subtitle', default='', help='副标题（可选）')
    ap.add_argument('--author', default='', help='作者（可选）')
    ap.add_argument('--font-size', type=float, default=10.5)
    ap.add_argument('--leading', type=float, default=17)
    ap.add_argument('--accent', default='#1D4ED8', help='强调色（十六进制）')
    ap.add_argument('--page-size', choices=['A4', 'LETTER'], default='A4')
    ap.add_argument('--margin', type=float, default=20, help='页边距 mm')
    ap.add_argument('--page-numbers', action='store_true', help='页脚页码')
    ap.add_argument('--allow-helvetica-fallback', action='store_true', help='含中日韩文字但缺可嵌入 TTF 时仍回退 Helvetica（会缺字；默认拒绝生成）')
    args = ap.parse_args()
    src = Path(args.input)
    if not src.is_file():
        print(f"[pdf_create] 输入不存在: {src}", file=sys.stderr); return 1
    md = src.read_text(encoding='utf-8-sig')
    needs_cjk = _needs_cjk('\n'.join((md, args.title, args.subtitle, args.author)))
    fp = register_cjk_font('GuncatPDF')
    if not fp and needs_cjk and not args.allow_helvetica_fallback:
        print("[pdf_create] 未找到可嵌入的 TrueType 中文字体（可用 PDF_CJK_FONT 指定 TTF/TTC 路径）；中文会缺字，已拒绝生成。确需回退 Helvetica 时显式加 --allow-helvetica-fallback", file=sys.stderr)
        return 2
    font = 'GuncatPDF' if fp else 'Helvetica'
    if not fp and needs_cjk:
        print("[pdf_create] 警告：按 --allow-helvetica-fallback 回退 Helvetica，中日韩文字会缺字", file=sys.stderr)
    styles = make_styles(font, args.font_size, args.leading, args.accent)
    pagesize = A4 if args.page_size == 'A4' else LETTER
    out = Path(args.output); out.parent.mkdir(parents=True, exist_ok=True)
    margin = args.margin * mm
    title = args.title or src.stem
    doc = BaseDocTemplate(str(out), pagesize=pagesize, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin + (8 * mm if args.page_numbers else 0),
                          title=title, author=args.author)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='main')
    styles['_avail'] = doc.width

    def on_page(canvas, d):
        if args.page_numbers:
            canvas.saveState(); canvas.setFont(font, 8.5); canvas.setFillColor(colors.HexColor('#64748B'))
            canvas.drawCentredString(doc.pagesize[0] / 2, 10 * mm, f"— {d.page} —"); canvas.restoreState()

    doc.addPageTemplates([PageTemplate(id='main', frames=[frame], onPage=on_page)])
    story = []
    # cover header block
    if args.title or args.subtitle:
        story.append(Paragraph(esc(args.title or title), styles['h1']))
        if args.subtitle:
            story.append(Paragraph(esc(args.subtitle), ParagraphStyle('Sub', parent=styles['body'], fontSize=args.font_size * 1.25, leading=args.leading * 1.3, textColor=colors.HexColor('#475569'), spaceAfter=5 * mm)))
        if args.author:
            story.append(Paragraph(esc(args.author), ParagraphStyle('By', parent=styles['body'], fontSize=args.font_size * 0.95, textColor=colors.HexColor('#64748B'), spaceAfter=4 * mm)))
        story.append(Spacer(1, 3 * mm))
        story.append(Table([['']], colWidths=[doc.width], rowHeights=[0.7], style=TableStyle([('LINEBELOW', (0, 0), (-1, -1), 1.0, colors.HexColor(args.accent))])))
        story.append(Spacer(1, 6 * mm))
    story += build_story(md, styles)
    try:
        doc.build(story)
    except Exception as exc:
        print(f"[pdf_create] 生成失败: {type(exc).__name__}: {exc}", file=sys.stderr); return 1
    print(f"已生成 PDF → {out}（字体: {font}{' · ' + fp if fp else ''}；页数见 info）")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

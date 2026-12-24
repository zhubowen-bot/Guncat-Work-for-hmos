#!/usr/bin/env python3
"""Guncat Skills · PDF 确定性操作工具（pypdf + reportlab）。"""
from __future__ import annotations
import argparse, io, json, os, sys
from pathlib import Path
try:
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import PdfReadError
except Exception as exc:
    print(f"[pdf_ops] 缺少 pypdf: {exc}", file=sys.stderr); sys.exit(2)

def die(msg, code=1):
    print(f"[pdf_ops] ERROR: {msg}", file=sys.stderr); raise SystemExit(code)

def open_pdf(path):
    p = Path(path)
    if not p.is_file(): die(f"输入文件不存在: {path}")
    try: return PdfReader(str(p))
    except PdfReadError as exc: die(f"无法解析 PDF（可能损坏或不是 PDF）: {path}: {exc}")

def ensure_parent(path):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True); return p

def parse_ranges(spec, total):
    if not spec or not spec.strip(): return list(range(total))
    out, seen = [], set()
    for part in spec.split(','):
        part = part.strip()
        if not part: continue
        if '-' in part:
            a, b = part.split('-', 1)
            a = int(a) if a.strip() else 1
            b = int(b) if b.strip() else total
            if a > b: a, b = b, a
            rng = range(a, b + 1)
        else: rng = range(int(part), int(part) + 1)
        for n in rng:
            if n < 1 or n > total: die(f"页码越界: {n}（文档共 {total} 页）")
            if n - 1 not in seen: seen.add(n - 1); out.append(n - 1)
    if not out: die("未选择任何页面")
    return out

def cmd_info(args):
    r = open_pdf(args.input); pages = len(r.pages); encrypted = bool(r.is_encrypted)
    try: meta = {str(k): str(v) for k, v in (r.metadata or {}).items()}
    except Exception: meta = {}
    rows, text_pages = [], 0
    for i, page in enumerate(r.pages):
        try: t = page.extract_text() or ''
        except Exception: t = ''
        if t.strip(): text_pages += 1
        try: mb = round(float(page.mediabox.width) * float(page.mediabox.height) / 5184.0, 2)
        except Exception: mb = 0.0
        rows.append({"page": i + 1, "text_chars": len(t.strip()), "area_in2": mb})
    out = {"file": args.input, "pages": pages, "encrypted": encrypted, "text_layer_pages": text_pages, "metadata": meta, "pages_detail": rows}
    if args.json: print(json.dumps(out, ensure_ascii=False, indent=2)); return 0
    print(f"文件: {args.input}\n页数: {pages} | 加密: {'是' if encrypted else '否'} | 有文本层页: {text_pages}/{pages}")
    for k, v in meta.items(): print(f"  {k}: {v}")
    if args.verbose:
        for row in rows: print(f"  p{row['page']:>3}: {row['text_chars']:>5} 字符 | {row['area_in2']} in^2")
    if text_pages == 0: print("提示: 未检测到文本层（扫描件/图片型 PDF）；请用 pdf_to_images + view_image 阅读，或用 OCR 方案。")
    return 0

def cmd_merge(args):
    if len(args.inputs) < 2: die("merge 至少需要 2 个输入 PDF")
    w = PdfWriter()
    for f in args.inputs:
        r = open_pdf(f)
        if r.is_encrypted: die(f"输入已加密，请先解密: {f}")
        w.append(r)
    out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已合并 {len(args.inputs)} 个文件 → {out} ({len(w.pages)} 页)"); return 0

def cmd_split(args):
    r = open_pdf(args.input); total = len(r.pages)
    if args.each: groups = [[i] for i in range(total)]
    else:
        groups = [parse_ranges(spec, total) for spec in (args.ranges or '').split(';') if spec.strip()]
        if not groups: groups = [list(range(total))]
    out_base = Path(args.output); ensure_parent(str(out_base)); written = []
    if len(groups) == 1 and not args.each and '{' not in str(out_base):
        w = PdfWriter()
        for i in groups[0]: w.add_page(r.pages[i])
        with open(out_base, 'wb') as fh: w.write(fh)
        written.append(str(out_base))
    else:
        for gi, idxs in enumerate(groups, 1):
            if '{' in str(out_base): outp = str(out_base).replace('{i}', str(gi)).replace('{page}', str(idxs[0] + 1))
            elif out_base.suffix.lower() == '.pdf': outp = str(out_base.with_name(f"{out_base.stem}_{gi:02d}{out_base.suffix}"))
            else: outp = str(out_base / f"part_{gi:02d}.pdf")
            ensure_parent(outp); w = PdfWriter()
            for i in idxs: w.add_page(r.pages[i])
            with open(outp, 'wb') as fh: w.write(fh)
            written.append(outp)
    print("已拆分 → " + ", ".join(written)); return 0

def cmd_extract(args):
    r = open_pdf(args.input); idxs = parse_ranges(args.pages, len(r.pages)); w = PdfWriter()
    for i in idxs: w.add_page(r.pages[i])
    out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已抽取 {len(idxs)} 页 → {out}"); return 0

def cmd_rotate(args):
    r = open_pdf(args.input); idxs = parse_ranges(args.pages, len(r.pages)) if args.pages else list(range(len(r.pages)))
    deg = args.degrees % 360
    if deg not in (0, 90, 180, 270): die("degrees 只支持 90/180/270")
    w = PdfWriter()
    for i, page in enumerate(r.pages):
        if i in idxs: page.rotate(deg)
        w.add_page(page)
    out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已旋转 {len(idxs)} 页 {deg}° → {out}"); return 0

def _font_candidates():
    cands = []
    env = os.environ.get('PDF_CJK_FONT')
    if env: cands.append(env)
    cands += ['/system/fonts/HarmonyOS_Sans_SC.ttf', '/system/fonts/ShuS-SC.ttf', '/system/fonts/HarmonyOS_Sans.ttf', '/system/fonts/NotoSansCJK-Regular.ttf', '/system/fonts/NotoSansCJK-Regular.ttc',
              'C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/msyh.ttf', 'C:/Windows/Fonts/simhei.ttf', 'C:/Windows/Fonts/simsun.ttc',
              # Prefer TrueType-outline CJK for reportlab (Noto CJK .ttc on Linux is CFF, unsupported by TTFont).
              '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc', '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
              '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc', '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
    return cands


def _register_cjk_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for c in _font_candidates():
        if not (c and os.path.isfile(c)):
            continue
        try:
            pdfmetrics.registerFont(TTFont('GuncatCJK', c, subfontIndex=0))
            return c
        except Exception:
            continue
    return None

def cmd_watermark(args):
    from reportlab.pdfgen import canvas
    from reportlab.lib.colors import Color
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    r = open_pdf(args.input)
    if r.is_encrypted: die("输入已加密，无法叠加水印")
    font_name = 'Helvetica'
    if any(ord(ch) > 127 for ch in args.text):
        if not _register_cjk_font():
            die("水印含非 ASCII 字符但没有可嵌入的 TTF 中文字体；请设 PDF_CJK_FONT 或改用英文水印")
        font_name = 'GuncatCJK'
    w = PdfWriter()
    for page in r.pages:
        try: pw, ph = float(page.mediabox.width), float(page.mediabox.height)
        except Exception: pw, ph = 595.0, 842.0
        buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=(pw, ph)); c.saveState()
        c.setFillColor(Color(0.35, 0.35, 0.35, alpha=args.opacity)); c.setFont(font_name, args.size)
        c.translate(pw / 2, ph / 2); c.rotate(args.angle); c.drawCentredString(0, 0, args.text); c.restoreState(); c.save(); buf.seek(0)
        # pypdf 7+ 要求页面先归属 writer 才能 merge_page（旧版先 merge 再 add_page 会在 7.x 抛 DeprecationError）
        w.add_page(page)
        w.pages[-1].merge_page(PdfReader(buf).pages[0])
    out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已叠加水印「{args.text}」→ {out}"); return 0

def cmd_meta(args):
    r = open_pdf(args.input); w = PdfWriter()
    for page in r.pages: w.add_page(page)
    meta = dict(r.metadata or {})
    for key, val in (('title', args.title), ('author', args.author), ('subject', args.subject), ('keywords', args.keywords)):
        if val is not None: meta['/' + key.capitalize()] = val
    w.add_metadata(meta); out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已写入元数据 → {out}"); return 0

def cmd_fields(args):
    r = open_pdf(args.input); fields = r.get_fields() or {}
    if not args.set:
        print(json.dumps([{"name": n, "type": str(f.get('/FT')), "value": str(f.get('/V', ''))} for n, f in fields.items()], ensure_ascii=False, indent=2)); return 0
    updates = {}
    for pair in args.set:
        if '=' not in pair: die(f"--set 需要 key=value: {pair}")
        k, v = pair.split('=', 1); updates[k] = v
    w = PdfWriter(); w.append(r); ok = False
    for page in w.pages:
        try: w.update_page_form_field_values(page, updates); ok = True
        except Exception: pass
    if not ok: die("填充表单失败（字段名或表单结构可能不兼容）")
    out = ensure_parent(args.output)
    with open(out, 'wb') as fh: w.write(fh)
    print(f"已填充 {len(updates)} 个字段 → {out}（未验证渲染，请人工核对）"); return 0

def cmd_text(args):
    r = open_pdf(args.input); pages = []
    for i, page in enumerate(r.pages):
        try: t = page.extract_text() or ''
        except Exception: t = ''
        pages.append({"page": i + 1, "text": t})
    if args.output:
        out = ensure_parent(args.output)
        if out.suffix.lower() == '.json': out.write_text(json.dumps(pages, ensure_ascii=False, indent=2), encoding='utf-8')
        else: out.write_text('\n\n'.join(f"=== 第 {p['page']} 页 ===\n{p['text']}" for p in pages), encoding='utf-8')
        print(f"已写出 {len(pages)} 页文本 → {out}")
    else:
        for p in pages: print(f"=== 第 {p['page']} 页 ==="); print(p['text'])
    return 0

def cmd_check(args):
    r = open_pdf(args.input); total = len(r.pages); text_pages = 0; bad = []
    for i, page in enumerate(r.pages):
        try:
            t = (page.extract_text() or '').strip()
            if t: text_pages += 1
            if float(page.mediabox.width) <= 0 or float(page.mediabox.height) <= 0: bad.append(i + 1)
        except Exception: bad.append(i + 1)
    ok = total > 0 and not bad and not r.is_encrypted
    print(json.dumps({"file": args.input, "ok": ok, "pages": total, "text_layer_pages": text_pages, "bad_pages": bad, "encrypted": bool(r.is_encrypted)}, ensure_ascii=False, indent=2))
    if args.require_text and text_pages == 0:
        print("FAIL: 没有任何文本层；扫描件需要 OCR/视觉阅读，不能声称已提取正文。", file=sys.stderr); return 3
    return 0 if ok else 1

def build_parser():
    p = argparse.ArgumentParser(description="Guncat PDF 工具（pypdf）：合并/拆分/抽取/旋转/水印/元数据/表单/文本/校验")
    sub = p.add_subparsers(dest='cmd', required=True)
    q = sub.add_parser('info'); q.add_argument('input'); q.add_argument('--json', action='store_true'); q.add_argument('-v', '--verbose', action='store_true'); q.set_defaults(func=cmd_info)
    q = sub.add_parser('merge'); q.add_argument('inputs', nargs='+'); q.add_argument('-o', '--output', required=True); q.set_defaults(func=cmd_merge)
    q = sub.add_parser('split'); q.add_argument('input'); q.add_argument('-o', '--output', required=True); q.add_argument('--ranges', help="分号分隔多组范围，如 '1-3;4-6'；或 {page} 命名模式"); q.add_argument('--each', action='store_true'); q.set_defaults(func=cmd_split)
    q = sub.add_parser('extract'); q.add_argument('input'); q.add_argument('--pages', required=True); q.add_argument('-o', '--output', required=True); q.set_defaults(func=cmd_extract)
    q = sub.add_parser('rotate'); q.add_argument('input'); q.add_argument('-o', '--output', required=True); q.add_argument('--degrees', type=int, required=True); q.add_argument('--pages'); q.set_defaults(func=cmd_rotate)
    q = sub.add_parser('watermark'); q.add_argument('input'); q.add_argument('-o', '--output', required=True); q.add_argument('--text', required=True); q.add_argument('--opacity', type=float, default=0.12); q.add_argument('--size', type=float, default=48); q.add_argument('--angle', type=float, default=45); q.set_defaults(func=cmd_watermark)
    q = sub.add_parser('meta'); q.add_argument('input'); q.add_argument('-o', '--output', required=True); q.add_argument('--title'); q.add_argument('--author'); q.add_argument('--subject'); q.add_argument('--keywords'); q.set_defaults(func=cmd_meta)
    q = sub.add_parser('fields'); q.add_argument('input'); q.add_argument('-o', '--output'); q.add_argument('--set', action='append'); q.set_defaults(func=cmd_fields)
    q = sub.add_parser('text'); q.add_argument('input'); q.add_argument('-o', '--output'); q.set_defaults(func=cmd_text)
    q = sub.add_parser('check'); q.add_argument('input'); q.add_argument('--require-text', action='store_true'); q.set_defaults(func=cmd_check)
    return p

def main():
    args = build_parser().parse_args()
    try: return args.func(args)
    except SystemExit: raise
    except Exception as exc: die(f"{type(exc).__name__}: {exc}")

if __name__ == '__main__': raise SystemExit(main())

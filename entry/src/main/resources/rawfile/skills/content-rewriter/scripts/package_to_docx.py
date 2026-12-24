#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""package_to_docx.py — 把标准分发包 Markdown 转成排版好的 Word（guncat_office）。

用法:
  python3 package_to_docx.py 分发包.md
  python3 package_to_docx.py 分发包.md --out 输出/分发包.docx --title "多平台分发方案｜主题"
  python3 package_to_docx.py 分发包.md --theme swiss-paper --no-cover --no-toc

依赖随包 guncat_office（python-docx + lxml + Pillow）；在 Guncat 的 run_python / 随包 Python 环境运行，
本机测试可设 PYTHONPATH=<repo>/tooling/python/local-pkgs。缺依赖时给出可读提示，Markdown 源文件不受影响。

解析约定（与 references/package-format.md 的 SSOT 一致）:
  # 文档标题 → 封面 + 文首标题；## 一、… → H1（新页）；### 1. … → H2；#### → H3；
  | 管道表格 | → 原生 Word 表格（自动列宽权重，分镜表 7 列用更小字号）；- 列表 / 1. 列表 → bullet/编号；
  > 引用 → 引语；--- 忽略（由章节分页承担）；图片语法若路径存在则插入，否则忽略；
  其余连续行合并为段落，保留 **粗体** 等轻量行内标记。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import re
import sys
from pathlib import Path

VERSION = "1.0.0"
BT = chr(96)
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
BULLET_RE = re.compile(r"^[ \t]*[-*+•][ \t]+(.+)$")
NUMBER_RE = re.compile(r"^[ \t]*\d+[.)、][ \t]+(.+)$")
QUOTE_RE = re.compile(r"^[ \t]*>[ \t]?(.*)$")
TABLE_LINE_RE = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$")


def join_lines(parts):
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
            continue
        prev, nxt = out[-1], p[0]
        if (prev.isascii() and prev.isalnum()) and (nxt.isascii() and nxt.isalnum()):
            out += " " + p
        elif prev in ",.;:!?)]}" and nxt.isascii() and nxt.isalnum():
            out += " " + p
        else:
            out += p
    return out


def clean_cell(s):
    s = s.strip()
    s = re.sub(r"<br\s*/?>", " / ", s, flags=re.I)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.replace("**", "").replace("__", "").replace(BT, "")
    return s.strip()


def plain_inline(s):
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.replace("**", "").replace("__", "").replace(BT, "")
    return s.strip()


def split_table_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells = []
    cur = []
    for ch in s:
        if ch == "|":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    cells.append("".join(cur).strip())
    return cells


def parse_markdown(text, title_override=None):
    """返回 (title, blocks)。blocks: [(kind, payload)]。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None:
        raise ValueError("文件为空，没有可转换的内容。")
    title = None
    m = HEADING_RE.match(lines[first])
    if m and len(m.group(1)) == 1:
        title = m.group(2).strip()
        lines[first] = ""
    if title_override:
        title = title_override.strip()
    if not title:
        raise ValueError("未找到文档标题：请在首行写「# 标题」，或用 --title 指定。")

    blocks = []
    para, bullets, quotes = [], [], []
    bullet_numbered = False

    def flush_para():
        nonlocal para
        if para:
            t = join_lines(para)
            if t:
                blocks.append(("p", t))
            para = []

    def flush_bullets():
        nonlocal bullets, bullet_numbered
        if bullets:
            blocks.append(("bullets", {"items": bullets, "numbered": bullet_numbered}))
            bullets = []
            bullet_numbered = False

    def flush_quotes():
        nonlocal quotes
        if quotes:
            blocks.append(("quote", join_lines(quotes)))
            quotes = []

    def flush_all():
        flush_para()
        flush_bullets()
        flush_quotes()

    i = 0
    n = len(lines)
    in_fence = False
    while i < n:
        ln = lines[i]
        s = ln.strip()
        if s.startswith(BT * 3) or s.startswith("~~~"):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            if s:
                para.append(s)
            else:
                flush_para()
            i += 1
            continue
        if not s:
            flush_all()
            i += 1
            continue
        if re.match(r"^-{3,}\s*$", s) or re.match(r"^\*{3,}\s*$", s):
            flush_all()
            i += 1
            continue
        hm = HEADING_RE.match(ln)
        if hm:
            flush_all()
            level = len(hm.group(1))
            txt = hm.group(2).strip()
            blocks.append(("h1" if level == 2 else "h2" if level == 3 else "h3" if level >= 4 else "h1", txt))
            i += 1
            continue
        # 表格：连续以 | 开头的行
        if TABLE_LINE_RE.match(ln):
            flush_all()
            rows = []
            while i < n and TABLE_LINE_RE.match(lines[i]):
                rows.append(split_table_row(lines[i]))
                i += 1
            if len(rows) >= 2 and all(SEP_CELL_RE.match(c.replace(" ", "")) for c in rows[1] if c):
                header = [clean_cell(c) for c in rows[0]]
                data = [[clean_cell(c) for c in r] for r in rows[2:] if any(c.strip() for c in r)]
            else:
                header = [clean_cell(c) for c in rows[0]]
                data = [[clean_cell(c) for c in r] for r in rows[1:] if any(c.strip() for c in r)]
            width = max([len(header)] + [len(r) for r in data]) if (header or data) else 0
            for r in data:
                if len(r) < width:
                    r.extend([""] * (width - len(r)))
            if header:
                header = header + [""] * (width - len(header))
            if width >= 2 and (header or data):
                blocks.append(("table", {"headers": header, "rows": data}))
            continue
        im = IMAGE_RE.match(s)
        if im:
            flush_all()
            blocks.append(("image", {"alt": im.group(1), "src": im.group(2)}))
            i += 1
            continue
        qm = QUOTE_RE.match(ln)
        if qm:
            flush_para()
            flush_bullets()
            q = qm.group(1).strip()
            if q:
                quotes.append(q)
            elif quotes:
                flush_quotes()
            i += 1
            continue
        bm = BULLET_RE.match(ln)
        nm = NUMBER_RE.match(ln)
        if bm or nm:
            flush_para()
            flush_quotes()
            is_num = bool(nm)
            item = (nm or bm).group(1).strip()
            if bullets and bullet_numbered != is_num:
                flush_bullets()
            bullet_numbered = is_num
            bullets.append(item)
            i += 1
            continue
        flush_bullets()
        flush_quotes()
        para.append(s)
        i += 1
    flush_all()
    return title, blocks


def table_layout(headers, rows):
    ncols = len(headers) or 1
    if ncols == 7 and any("镜号" in h for h in headers):
        return [0.070, 0.075, 0.085, 0.115, 0.265, 0.230, 0.160], 8.0
    if ncols == 6:
        return [0.10, 0.16, 0.20, 0.24, 0.16, 0.14], 8.3
    if ncols == 5:
        return [0.17, 0.20, 0.23, 0.22, 0.18], 8.8
    if ncols == 4:
        return [0.22, 0.24, 0.27, 0.27], 9.2
    if ncols == 3:
        return [0.24, 0.38, 0.38], 9.4
    if ncols == 2:
        return [0.30, 0.70], 9.6
    return None, 9.0


def build_docx(text, out_path, title=None, subtitle="", author="", kicker="多平台分发方案", date=None,
               theme="editorial-ivory", cover=True, toc=True, preview_dir=None, no_preview=False,
               cover_style="editorial"):
    try:
        from guncat_office import Doc, list_themes
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "无法导入随包 guncat_office（%s）。请在 Guncat 的 run_python / 随包 Python 环境运行，"
            "或设置 PYTHONPATH 指向 tooling/python/local-pkgs；也可改用 docx 技能。Markdown 分发包不受影响。" % exc
        )
    valid = [t[0] for t in list_themes()]
    if theme not in valid:
        raise ValueError("未知 theme: %s；可选：%s" % (theme, ", ".join(valid)))
    title, blocks = parse_markdown(text, title_override=title)
    if not blocks:
        raise ValueError("文档只有标题，没有可排版的章节内容。")
    date = date or _dt.date.today().isoformat()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = Doc(
        title=title,
        subtitle=subtitle,
        theme=theme,
        author=author,
        header_text=author or kicker,
        footer_text=title,
        h1_page_break=True,
        first_indent_chars=0.0,
        space_after_pt=8.0,
        line_spacing=1.58,
        body_size=10.8,
    )
    if cover:
        meta = [m for m in [author, date] if m]
        doc.cover(kicker=kicker, title=title, subtitle=subtitle, meta=meta, style=cover_style)
    else:
        doc.h1(title, kicker=kicker)
    if toc:
        doc.toc()

    table_count = 0
    image_count = 0
    for kind, payload in blocks:
        if kind == "p":
            doc.p(payload)
        elif kind == "h1":
            doc.h1(payload)
        elif kind == "h2":
            doc.h2(payload)
        elif kind == "h3":
            doc.h3(payload)
        elif kind == "bullets":
            items = [plain_inline(x) for x in payload["items"]]
            doc.bullets(items, numbered=payload["numbered"])
        elif kind == "quote":
            doc.quote(plain_inline(payload))
        elif kind == "table":
            headers, rows = payload["headers"], payload["rows"]
            widths, fs = table_layout(headers, rows)
            table_count += 1
            doc.table(headers, rows, widths=widths, font_size=fs, variant="grid", zebra=True)
        elif kind == "image":
            src = Path(payload["src"])
            if src.is_file():
                doc.image(str(src), caption=payload["alt"] or None)
                image_count += 1
            else:
                doc.p("［配图未生成/未找到：%s］" % (payload["alt"] or payload["src"]))

    prev_dir = Path(preview_dir) if preview_dir else out_path.parent / (out_path.stem + "_preview")
    res = doc.build(str(out_path), preview_dir=str(prev_dir), preview=not no_preview)
    return {"out": str(out_path), "title": title, "blocks": len(blocks), "tables": table_count,
            "images": image_count, "result": res, "preview_dir": str(prev_dir)}


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="package_to_docx.py",
        description="把标准分发包 Markdown 转成排版好的 Word（guncat_office：封面/目录/表格/预览/QA）。",
        epilog="示例: python3 package_to_docx.py 输出/分发包.md --out 输出/分发包.docx --author 内容团队",
    )
    parser.add_argument("input", help="输入分发包 Markdown 文件（UTF-8）")
    parser.add_argument("--out", "-o", default=None, help="输出 .docx 路径；默认与输入同目录同名 .docx")
    parser.add_argument("--title", default=None, help="覆盖标题（默认取首行 # 标题）")
    parser.add_argument("--subtitle", default="", help="副标题")
    parser.add_argument("--author", default="", help="作者/团队署名（默认空）")
    parser.add_argument("--kicker", default="多平台分发方案", help="封面/文首小字，默认 多平台分发方案")
    parser.add_argument("--date", default=None, help="封面日期，默认今天 YYYY-MM-DD")
    parser.add_argument("--theme", default="editorial-ivory", help="guncat_office 主题，默认 editorial-ivory")
    parser.add_argument("--cover-style", default="editorial", choices=["editorial", "dark", "minimal", "report", "centered", "poster"], help="封面风格，默认 editorial")
    parser.add_argument("--no-cover", action="store_true", help="不要封面")
    parser.add_argument("--no-toc", action="store_true", help="不要目录")
    parser.add_argument("--preview-dir", default=None, help="预览图目录，默认 <输出名>_preview")
    parser.add_argument("--no-preview", action="store_true", help="不生成预览图（仍生成 QA 报告）")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    args = parser.parse_args(argv)

    p = Path(args.input)
    if not p.is_file():
        print(f"错误：找不到输入文件：{args.input}", file=sys.stderr)
        return 2
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        print(f"错误：{args.input} 不是 UTF-8 文本（{exc}）。请先转 UTF-8。", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误：无法读取 {args.input}：{exc}", file=sys.stderr)
        return 2
    if not text.strip():
        print("错误：分发包为空。", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else p.with_suffix(".docx")
    try:
        info = build_docx(
            text, out, title=args.title, subtitle=args.subtitle, author=args.author, kicker=args.kicker,
            date=args.date, theme=args.theme, cover=not args.no_cover, toc=not args.no_toc,
            preview_dir=args.preview_dir, no_preview=args.no_preview, cover_style=args.cover_style,
        )
    except RuntimeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"错误：生成 Word 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    res = info["result"] or {}
    errors = res.get("errors") or []
    warnings = res.get("warnings") or []
    print(f"已生成 Word: {info['out']}")
    print(f"标题: {info['title']}｜内容块: {info['blocks']}｜表格: {info['tables']}｜图片: {info['images']}｜主题: {args.theme}")
    print(f"构建结果: ok={res.get('ok')}｜errors={len(errors)}｜warnings={len(warnings)}")
    for e in errors[:8]:
        print(f"  [ERROR] {e}")
    for wmsg in warnings[:5]:
        print(f"  [WARN] {wmsg}")
    if not args.no_preview:
        print(f"预览目录: {info['preview_dir']}（近似分页预览，不代表真实 Word 分页）")
    qa = Path(info["out"]).parent / "docx_qa_report.md"
    if qa.is_file():
        print(f"QA 报告: {qa}")
    if not res.get("ok"):
        print("Word 构建未通过 QA 阻断项，请查看 QA 报告修复或改用 docx 技能精修；Markdown 分发包仍可交付。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

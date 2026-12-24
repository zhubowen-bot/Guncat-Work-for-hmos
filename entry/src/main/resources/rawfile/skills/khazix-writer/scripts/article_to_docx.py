#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""article_to_docx.py — 把卡兹克风格定稿文章（Markdown/纯文本）转成排版好的 Word。

用法:
  python3 article_to_docx.py article.md
  python3 article_to_docx.py article.md --out 输出/文章.docx --title "标题" --author "卡兹克"
  python3 article_to_docx.py article.md --theme kraft-journal --subtitle "副标题" --no-cover

依赖随包 guncat_office（python-docx + lxml + Pillow）。在 Guncat 设备里用 run_python 或 shell 运行；
本机测试可设 PYTHONPATH=<repo>/tooling/python/local-pkgs。缺依赖时会给出可读提示，不影响 Markdown 交付。

解析约定（与 khazix-writer 交付稿一致）:
  * 第一个 "# 标题" 或 --title 作为文章标题；正文默认无小标题。
  * 空行分段；连续行合并为一段（中文直接拼接，英文/数字间补空格）。
  * "## " / "### " 若存在则映射为二级/三级标题（一般不用）。
  * 连续 "- " 或 "1. " 行转为 bullet / 编号列表（分条方法论备用）。
  * 连续 "> " 引用块转为引语样式。
  * "---" 分隔线忽略（备选标题列表保留为列表）。
  * "【配图建议：…】" 行转为提示框；不生成任何图片。
  * 正文段落里轻量 Markdown（**粗体**、*斜体*、反引号代码、[链接](url)）交给 guncat_office 渲染。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import re
import sys
from pathlib import Path

VERSION = "1.0.0"
BT = chr(96)
BULLET_RE = re.compile(r"^[ \t]*[-*+•][ \t]+(.+)$")
NUMBER_RE = re.compile(r"^[ \t]*\d+[.)、][ \t]+(.+)$")
HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
QUOTE_RE = re.compile(r"^[ \t]*>[ \t]?(.*)$")
IMAGE_HINT_RE = re.compile(r"^[ \t]*【配图建议[：:]\s*(.*?)】[ \t]*$")


def join_lines(parts):
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
            continue
        prev = out[-1]
        nxt = p[0]
        if (prev.isascii() and prev.isalnum()) and (nxt.isascii() and nxt.isalnum()):
            out += " " + p
        elif prev in ",.;:!?)]}" and nxt.isascii() and nxt.isalnum():
            out += " " + p
        else:
            out += p
    return out


def parse_article(text, title_override=None, title_lines=1):
    """把 Markdown/纯文本解析为 (title, blocks)。blocks: [(kind, payload)]。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    title = None
    # 找到第一个非空行
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None:
        raise ValueError("文章为空，没有可转换的内容。")
    m = HEADING_RE.match(lines[first])
    if m and len(m.group(1)) == 1:
        title = m.group(2).strip()
        lines[first] = ""
    elif m and title_override is None:
        # 允许 ## 作为标题（若用户这样写）
        title = m.group(2).strip()
        lines[first] = ""
    if title_override:
        title = title_override.strip()
    if not title:
        raise ValueError("未找到文章标题：请在首行写「# 标题」，或用 --title 指定。")

    blocks = []
    para = []
    bullets = []
    bullet_numbered = False
    quotes = []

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

    for ln in lines:
        s = ln.strip()
        if not s:
            flush_all()
            continue
        if re.match(r"^-{3,}\s*$", s) or re.match(r"^\*{3,}\s*$", s):
            flush_all()
            continue
        hm = HEADING_RE.match(ln)
        if hm:
            flush_all()
            level = len(hm.group(1))
            blocks.append(("h2" if level == 2 else "h3" if level >= 3 else "h1", hm.group(2).strip()))
            continue
        im = IMAGE_HINT_RE.match(ln)
        if im:
            flush_all()
            blocks.append(("callout", ("配图建议", im.group(1).strip())))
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
            continue
        # 普通正文行
        flush_bullets()
        flush_quotes()
        para.append(s)
    flush_all()
    return title, blocks


def build_docx(text, out_path, title=None, subtitle="", author="卡兹克", kicker="数字生命卡兹克",
               date=None, theme="editorial-ivory", cover=True, toc=False, preview_dir=None,
               no_preview=False, cover_style="minimal"):
    try:
        from guncat_office import Doc, list_themes
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "无法导入随包 guncat_office（%s）。请在 Guncat 的 run_python / 随包 Python 环境运行，"
            "或设置 PYTHONPATH 指向 tooling/python/local-pkgs；也可改用 docx 技能生成 Word。Markdown 定稿不受影响。" % exc
        )
    valid = [t[0] for t in list_themes()]
    if theme not in valid:
        raise ValueError("未知 theme: %s；可选：%s" % (theme, ", ".join(valid)))
    title, blocks = parse_article(text, title_override=title)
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
        h1_page_break=False,
        first_indent_chars=0.0,
        space_after_pt=11.0,
        line_spacing=1.72,
        body_size=11.5,
    )
    if cover:
        meta = [m for m in [author, date] if m]
        doc.cover(kicker=kicker, title=title, subtitle=subtitle, meta=meta, style=cover_style)
    doc.h1(title, kicker=kicker if cover else (author or kicker))
    if toc:
        doc.toc()

    for kind, payload in blocks:
        if kind == "p":
            doc.p(payload)
        elif kind == "h1":
            # 正文中再次出现一级标题（非首行）按二级处理，避免结构重复
            doc.h2(payload)
        elif kind == "h2":
            doc.h2(payload)
        elif kind == "h3":
            doc.h3(payload)
        elif kind == "bullets":
            doc.bullets(payload["items"], numbered=payload["numbered"])
        elif kind == "quote":
            doc.quote(payload)
        elif kind == "callout":
            doc.callout(payload[0], payload[1], tone="accent")

    if not blocks:
        raise ValueError("文章正文为空：只有标题，没有可排版的段落。")

    prev_dir = Path(preview_dir) if preview_dir else out_path.parent / (out_path.stem + "_preview")
    res = doc.build(str(out_path), preview_dir=str(prev_dir), preview=not no_preview)
    return {"out": str(out_path), "title": title, "blocks": len(blocks), "result": res, "preview_dir": str(prev_dir)}


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="article_to_docx.py",
        description="把卡兹克风格定稿文章（Markdown/纯文本）转成排版好的 Word（guncat_office：封面 + 正文 + 预览 + QA）。",
        epilog="示例: python3 article_to_docx.py article.md --out 输出/文章.docx --author 卡兹克",
    )
    parser.add_argument("input", help="输入文章文件（UTF-8 .md/.txt）")
    parser.add_argument("--out", "-o", default=None, help="输出 .docx 路径；默认与输入同目录同名 .docx")
    parser.add_argument("--title", default=None, help="覆盖文章标题（默认取首行 # 标题）")
    parser.add_argument("--subtitle", default="", help="副标题（封面与文首）")
    parser.add_argument("--author", default="卡兹克", help="作者署名，默认 卡兹克；不想署名可传空字符串")
    parser.add_argument("--kicker", default="数字生命卡兹克", help="封面/文首上方小字，默认 数字生命卡兹克")
    parser.add_argument("--date", default=None, help="封面日期，默认今天 YYYY-MM-DD")
    parser.add_argument("--theme", default="editorial-ivory", help="guncat_office 主题，默认 editorial-ivory")
    parser.add_argument("--cover-style", default="minimal", choices=["editorial", "dark", "minimal", "report", "centered", "poster"], help="封面风格，默认 minimal")
    parser.add_argument("--no-cover", action="store_true", help="不要封面，直接从标题开始")
    parser.add_argument("--toc", action="store_true", help="插入目录（仅当文章有小标题时有用）")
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
        print("错误：文章为空。", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else p.with_suffix(".docx")
    try:
        info = build_docx(
            text, out, title=args.title, subtitle=args.subtitle, author=args.author, kicker=args.kicker,
            date=args.date, theme=args.theme, cover=not args.no_cover, toc=args.toc,
            preview_dir=args.preview_dir, no_preview=args.no_preview, cover_style=args.cover_style,
        )
    except RuntimeError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # guncat_office 内部错误可读输出
        print(f"错误：生成 Word 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    res = info["result"] or {}
    errors = res.get("errors") or []
    warnings = res.get("warnings") or []
    print(f"已生成 Word: {info['out']}")
    print(f"标题: {info['title']}｜正文块: {info['blocks']}｜主题: {args.theme}")
    print(f"构建结果: ok={res.get('ok')}｜errors={len(errors)}｜warnings={len(warnings)}")
    for e in errors[:8]:
        print(f"  [ERROR] {e}")
    for wmsg in warnings[:5]:
        print(f"  [WARN] {wmsg}")
    if not args.no_preview:
        print(f"预览目录: {info['preview_dir']}（近似分页预览，不代表真实 Word 分页）")
    out_dir = Path(info["out"]).parent
    qa = out_dir / "docx_qa_report.md"
    if qa.is_file():
        print(f"QA 报告: {qa}")
    if not res.get("ok"):
        print("Word 构建未通过 QA 阻断项，请查看 QA 报告修复后重试；Markdown 定稿仍可交付。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

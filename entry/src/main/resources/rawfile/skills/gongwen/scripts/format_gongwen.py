#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""format_gongwen.py — 把已有草稿（DOCX / Markdown / TXT）转成规范公文版式的 DOCX。

用法:
  python3 .skills/gongwen/scripts/format_gongwen.py draft.md -o out/通知.docx
  python3 .skills/gongwen/scripts/format_gongwen.py draft.docx -o out/通知.docx --title "关于…的通知"
  python3 .skills/gongwen/scripts/format_gongwen.py draft.txt -o out.docx --recipient "各单位" --issuer "XX办公室" --date 2026年5月27日

能力:
  * 输入 .docx（读取正文段落文本）、.md/.markdown（识别 # 标题与 ##/###/####/##### 自动补层次序号）、.txt。
  * 自动识别：标题（首行或 Markdown # / --title）、主送机关（标题后“…：”行 / --recipient）、
    层次序号（一、/（一）/1./（1））、落款日期（末行中文或 ISO 日期 / --date）、发文机关署名（日期前机关名 / --issuer）。
  * 输出：A4、上37/下35/左28/右26mm、固定行距29pt、标题2号小标宋、正文3号仿宋首行缩进2字、
    一级黑体/二级楷体/三级四级仿宋、奇偶页不同页码（— 1 —，单右双左）、成文日期与署名右对齐。
  * 不迁移源文件的表格、图片、页眉页脚、批注与修订；需要红头/版记/模板栏目时请改用 fill_template.py。
  * 只做版式与结构规范化，不改写事实与措辞；半角标点、序号跳号等由 audit_gongwen.py 另行提示。
退出码: 0 成功；1 输入/输出/内容错误；2 参数错误。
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
from docx.enum.text import WD_ALIGN_PARAGRAPH

from gongwen_core import (
    LINE_PT, ROLE_STYLE, STYLE_ATTACH, STYLE_BODY, STYLE_H1, STYLE_H2, STYLE_H3, STYLE_RECIPIENT, STYLE_SIGN,
    STYLE_TITLE, add_gongwen_styles, add_page_numbers, add_para, cn_to_int, configure_section, detect_heading_level,
    int_to_cn, looks_like_issuer, looks_like_recipient, normalize_cn_date,
)

SUPPORTED_SUFFIXES = {".docx", ".md", ".markdown", ".txt"}
RE_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
RE_ATTACH = re.compile(r"^附件\s*[：:]")


class ConvertError(Exception):
    """可读的输入/内容错误。"""


def strip_md_inline(text: str) -> str:
    """轻量清理 Markdown 行内标记（加粗、行内代码、链接、图片），不改写文字内容。"""
    s = (text or "").strip()
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: m.group(1) if m.group(1).strip() == m.group(2).strip() else f"{m.group(1)}（{m.group(2)}）", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", " ", s).strip()


def read_items(path: Path, warnings: list[str]) -> list[tuple[str, str | None, int | str]]:
    """返回 [(text, align, level)]；level 为 'title' 或 Markdown 标题层级 1–4（0 为普通行）。"""
    suffix = path.suffix.lower()
    items: list[tuple[str, str | None, int | str]] = []
    if suffix == ".docx":
        try:
            src = Document(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ConvertError(f"无法读取 DOCX: {exc}") from exc
        for p in src.paragraphs:
            text = (p.text or "").strip()
            if not text:
                continue
            align = "right" if p.alignment == WD_ALIGN_PARAGRAPH.RIGHT else None
            items.append((text, align, 0))
        if src.tables:
            warnings.append(f"源文档含 {len(src.tables)} 个表格，未迁移到输出，请手动核对是否需要保留。")
        try:
            if src.inline_shapes:
                warnings.append(f"源文档含 {len(src.inline_shapes)} 个内嵌图片/图形，未迁移到输出。")
        except Exception:  # noqa: BLE001
            pass
        if any((sec.header.paragraphs and any(p.text.strip() for p in sec.header.paragraphs)) for sec in src.sections):
            warnings.append("源文档包含页眉文字，未迁移到输出。")
        return items

    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConvertError("文本文件不是 UTF-8 编码；请另存为 UTF-8 后重试") from exc
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"无法读取文本文件: {exc}") from exc

    in_fence = False
    for line in raw.splitlines():
        s = line.strip()
        if suffix in (".md", ".markdown") and s.startswith("```"):
            in_fence = not in_fence
            continue
        if not s:
            continue
        if suffix in (".md", ".markdown") and re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            continue
        if in_fence:
            items.append((s, None, 0))
            continue
        s = re.sub(r"^>\s?", "", s)
        if suffix in (".md", ".markdown"):
            m = RE_MD_HEADING.match(s)
            if m:
                level = len(m.group(1))
                content = strip_md_inline(m.group(2))
                if not content:
                    continue
                if level == 1:
                    items.append((content, None, "title"))
                elif level <= 5:
                    items.append((content, None, level - 1))
                else:
                    items.append((content, None, 0))
                continue
            s = re.sub(r"^[-*+]\s+", "", s)
            s = strip_md_inline(s)
        items.append((s, None, 0))
    return items


def _heading_number(text: str, level: int) -> int | None:
    if level == 1:
        m = re.match(r"^([一二三四五六七八九十百]+)、", text)
        return cn_to_int(m.group(1)) if m else None
    if level == 2:
        m = re.match(r"^（([一二三四五六七八九十百]+)）", text)
        return cn_to_int(m.group(1)) if m else None
    if level == 3:
        m = re.match(r"^(\d{1,2})\.(?!\d)", text)
        return int(m.group(1)) if m else None
    if level == 4:
        m = re.match(r"^（(\d{1,2})）", text)
        return int(m.group(1)) if m else None
    return None


def apply_md_auto_numbering(body_items: list[tuple[str, str | None, int | str]]) -> list[tuple[str, str | None, int | str]]:
    """对 Markdown ##/###/####/##### 标题：已有规范序号则保留并同步计数，否则自动补 一、/（一）/1./（1）。"""
    counters = [0, 0, 0, 0]
    result: list[tuple[str, str | None, int | str]] = []
    for text, align, lvl in body_items:
        if not isinstance(lvl, int) or lvl < 1 or lvl > 4:
            result.append((text, align, lvl))
            continue
        existing = _heading_number(text, lvl)
        if existing is not None:
            counters[lvl - 1] = existing
            for j in range(lvl, 4):
                counters[j] = 0
            result.append((text, align, 0))
            continue
        counters[lvl - 1] += 1
        for j in range(lvl, 4):
            counters[j] = 0
        n = counters[lvl - 1]
        if lvl == 1:
            prefix = f"{int_to_cn(n)}、"
        elif lvl == 2:
            prefix = f"（{int_to_cn(n)}）"
        elif lvl == 3:
            prefix = f"{n}."
        else:
            prefix = f"（{n}）"
        result.append((prefix + text, align, 0))
    return result


def normalize_recipient(text: str) -> str:
    body = (text or "").strip().rstrip(":：").strip()
    return body + "："


def plan_document(items, args, warnings: list[str]):
    """解析标题、主送机关、落款与正文条目，返回 (title, recipient, issuer, date_text, body_items)。"""
    title: str | None = None
    rest: list[tuple[str, str | None, int | str]] = []
    for text, align, lvl in items:
        if lvl == "title":
            if title is None:
                title = text
            else:
                rest.append((text, align, 0))
        else:
            rest.append((text, align, lvl))
    if args.title:
        title = re.sub(r"\s+", " ", args.title).strip()
        if rest and rest[0][0].strip() == title:
            rest.pop(0)
    if title is None and rest and rest[0][2] == 0:
        title = rest[0][0]
        rest.pop(0)
    if not title:
        raise ConvertError("未识别到公文标题；请检查首行/一级标题，或用 --title 指定标题")
    rest = apply_md_auto_numbering(rest)

    # ── 主送机关 ──
    recipient: str | None = None
    if args.recipient:
        recipient = normalize_recipient(args.recipient)
        if rest and looks_like_recipient(rest[0][0]):
            rest.pop(0)
    elif rest and rest[0][2] == 0 and looks_like_recipient(rest[0][0]):
        recipient = normalize_recipient(rest[0][0])
        rest.pop(0)

    # ── 落款：日期与发文机关署名 ──
    issuer: str | None = None
    date_text: str | None = None
    if args.date:
        date_text = normalize_cn_date(args.date)
        if date_text is None:
            raise ConvertError(f"--date 不是有效日期: {args.date!r}（示例：2026年5月27日 或 2026-05-27）")
        if rest and rest[-1][2] == 0 and (normalize_cn_date(rest[-1][0]) is not None or rest[-1][0].strip() == str(args.date).strip()):
            rest.pop()
    elif rest and rest[-1][2] == 0 and normalize_cn_date(rest[-1][0]) is not None and detect_heading_level(rest[-1][0]) is None:
        date_text = normalize_cn_date(rest[-1][0])
        rest.pop()

    if args.issuer:
        issuer = args.issuer.strip()
        if rest and rest[-1][0].strip() == issuer:
            rest.pop()
        elif rest and rest[-1][2] == 0 and date_text is not None and len(rest[-1][0].strip()) <= 40 and not re.search(r"[。！？；：，,;:]", rest[-1][0]) and detect_heading_level(rest[-1][0]) is None and not RE_ATTACH.match(rest[-1][0]):
            rest.pop()  # 显式 --issuer 且已识别日期：日期前一行视为旧署名，替换为新署名
        elif rest and rest[-1][2] == 0 and looks_like_issuer(rest[-1][0]):
            rest.pop()
    elif rest and rest[-1][2] == 0 and looks_like_issuer(rest[-1][0]) and (date_text is not None or rest[-1][1] == "right"):
        issuer = rest[-1][0].strip()
        rest.pop()

    if date_text is None and issuer is None:
        warnings.append("未识别到成文日期/发文机关署名；如需落款请用 --date / --issuer 指定。")
    if date_text is not None and issuer is None:
        warnings.append("已识别成文日期但未识别到发文机关署名；如需署名请用 --issuer 指定。")

    body_items: list[tuple[str, str | None, int | str]] = []
    for text, align, lvl in rest:
        clean = re.sub(r"\s+", " ", str(text)).strip()
        if clean:
            body_items.append((clean, align, lvl))
    if not body_items and not args.allow_empty_body:
        raise ConvertError("除标题/落款外没有正文段落；如确需生成仅标题文档请加 --allow-empty-body")
    return title, recipient, issuer, date_text, body_items


def build_document(title: str, recipient: str | None, issuer: str | None, date_text: str | None, body_items, out_path: Path) -> dict:
    doc = Document()
    configure_section(doc.sections[0])
    add_gongwen_styles(doc)
    add_page_numbers(doc, first_page_blank=False)

    counts = {"h1": 0, "h2": 0, "h3": 0, "h4": 0, "body": 0, "attachment": 0}
    add_para(doc, title, "title", style=STYLE_TITLE)
    if recipient:
        add_para(doc, recipient, "recipient", style=STYLE_RECIPIENT, before_pt=LINE_PT)

    first_body = True
    prev_role: str | None = None
    for text, _align, _lvl in body_items:
        level = detect_heading_level(text)
        before = 0.0
        if first_body and recipient is None:
            before = 2 * LINE_PT  # 无主送机关时，标题下空二行编排正文
        if level == 1:
            role, style = "h1", STYLE_H1
        elif level == 2:
            role, style = "h2", STYLE_H2
        elif level == 3:
            role, style = "h3", STYLE_H3
        elif level == 4:
            role, style = "h4", STYLE_H3
        elif RE_ATTACH.match(text):
            role, style = "attachment", STYLE_ATTACH
            if prev_role != "attachment":
                before = LINE_PT  # 附件说明在正文下空一行、左空二字
        else:
            role, style = "body", STYLE_BODY
        add_para(doc, text, role, style=style, before_pt=before)
        counts[role] = counts.get(role, 0) + 1
        first_body = False
        prev_role = role

    if issuer:
        add_para(doc, issuer, "signature", style=STYLE_SIGN, before_pt=LINE_PT, right_indent_chars=2.0)
    if date_text:
        add_para(doc, date_text, "date", style=STYLE_SIGN, before_pt=(0.0 if issuer else LINE_PT), right_indent_chars=(4.0 if issuer else 2.0))

    doc.core_properties.title = title
    doc.core_properties.subject = "公文版式（GB/T 9704-2012 基线）"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="把 DOCX / Markdown / TXT 草稿转换为规范公文版式 DOCX（不迁移表格、图片、页眉页脚）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n"
                "  python3 .skills/gongwen/scripts/format_gongwen.py draft.md -o out/通知.docx\n"
                "  python3 .skills/gongwen/scripts/format_gongwen.py draft.docx -o out/通知.docx --title \"关于…的通知\"\n"
                "  python3 .skills/gongwen/scripts/format_gongwen.py draft.txt -o out.docx --recipient \"各单位\" --issuer \"XX办公室\" --date 2026年5月27日\n"),
    )
    parser.add_argument("input", help="输入文件: .docx / .md / .markdown / .txt（UTF-8）")
    parser.add_argument("--output", "-o", default=None, help="输出 .docx 路径（默认 <输入名>_gongwen.docx，与输入同目录）")
    parser.add_argument("--title", default="", help="覆盖/指定公文标题")
    parser.add_argument("--recipient", default="", help="指定主送机关（不含末尾冒号亦可；源中首行主送机关会被替换）")
    parser.add_argument("--issuer", default="", help="指定发文机关署名")
    parser.add_argument("--date", default="", help="指定成文日期（2026年5月27日 或 2026-05-27，自动规范为中文年月日）")
    parser.add_argument("--allow-empty-body", action="store_true", help="允许仅标题/落款的文档（默认报错）")
    args = parser.parse_args(argv)

    src = Path(args.input)
    if not src.is_file():
        print(f"[错误] 找不到输入文件: {src}", file=sys.stderr)
        return 1
    if src.suffix.lower() not in SUPPORTED_SUFFIXES:
        print(f"[错误] 不支持的输入格式 {src.suffix!r}；仅支持 .docx/.md/.markdown/.txt（旧 .doc 请先另存为 .docx）", file=sys.stderr)
        return 1
    out = Path(args.output) if args.output else src.with_name(src.stem + "_gongwen.docx")
    if out.suffix.lower() != ".docx":
        print(f"[错误] 输出文件需以 .docx 结尾: {out}", file=sys.stderr)
        return 1
    try:
        if out.exists() and out.resolve() == src.resolve():
            print("[错误] 输出路径不能与输入相同，避免覆盖草稿；请换一个输出文件名", file=sys.stderr)
            return 1
    except OSError:
        pass

    warnings: list[str] = []
    try:
        items = read_items(src, warnings)
        title, recipient, issuer, date_text, body_items = plan_document(items, args, warnings)
        counts = build_document(title, recipient, issuer, date_text, body_items, out)
    except ConvertError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1
    except PermissionError as exc:
        print(f"[错误] 无法写入输出文件（可能被 Word/WPS 占用）: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 转换失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"已生成: {out}")
    print(f"标题: {title}")
    print(f"主送机关: {recipient if recipient else '（无）'}")
    print(f"正文段落: 一级 {counts['h1']} / 二级 {counts['h2']} / 三级 {counts['h3']} / 四级 {counts['h4']} / 正文 {counts['body']} / 附件说明 {counts['attachment']}")
    print(f"落款: 署名 {issuer if issuer else '（无）'}；成文日期 {date_text if date_text else '（无）'}")
    print(f"版式: A4，上37/下35/左28/右26mm，固定行距29pt，奇偶页页码（— 1 —）；字体为声明字体名，不嵌入字库。")
    for w in warnings:
        print(f"提示: {w}")
    print("建议下一步: python3 .skills/gongwen/scripts/audit_gongwen.py <输出.docx> 做格式与文本审查；视觉分页请在 Word/WPS 中目检。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fill_template.py — 用 JSON 数据填充公文模板，生成规范 DOCX。

用法:
  python3 .skills/gongwen/scripts/fill_template.py --show-fields --template official-document
  python3 .skills/gongwen/scripts/fill_template.py --template official-document --data data.json -o out/通知.docx
  python3 .skills/gongwen/scripts/fill_template.py --template my.docx --data data.json -o out.docx [--optional 备注]
  python3 .skills/gongwen/scripts/fill_template.py ... --strict        # 有必填字段缺失时退出码 2

规则:
  * 内置模板: official-document / official-letter / meeting-material（字段见 --show-fields）。
  * 数据为 JSON 对象，键名与占位符一致（{{标题}} → "标题"）。
  * 必填缺失 → 写入 [待补充：字段名]；可选缺失 → 删除整段/移除占位（--strict 时必填缺失退出码 2）。
  * 仅含单个占位符的段落（如 {{正文第一段}}）可填字符串数组或换行字符串，按多段展开；
    含固定前缀/编号的占位符（如 一、{{一级标题}}）只能填单行文本。
  * 支持正文段落与表格单元格中的占位符；其它未识别的 {{...}} 会保留并提示。
退出码: 0 成功；1 输入/模板/数据错误；2 参数错误或 --strict 下仍有必填缺失。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

sys.dont_write_bytecode = True
if hasattr(sys.stdout, "reconfigure"):  # Windows 重定向/管道下输出 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph

from gongwen_core import (
    BODY_PT, CORE_WIDTH_PT, FONT_BODY, FONT_H2, LINE_PT, STYLE_ATTACH, STYLE_BANJI_COPY, STYLE_BANJI_PRINT,
    STYLE_BODY, STYLE_DOCNUM, STYLE_FLAG, STYLE_META, STYLE_RECIPIENT, STYLE_SIGNATORY,
    add_text_run, set_borders, set_paragraph_rhythm,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "assets" / "templates" / "template-catalog.json"
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")

THICK = {"size": 8, "color": "000000", "space": 4}   # 版记首末线 0.35mm≈1pt
THIN = {"size": 6, "color": "000000", "space": 4}    # 版记中间线 0.25mm≈0.7pt


class FillError(Exception):
    """可读的业务/输入错误（CLI 捕获后退出码 1）。"""


def load_catalog() -> dict:
    if not CATALOG_PATH.is_file():
        raise FillError(f"找不到模板目录文件: {CATALOG_PATH}（请确认已 extract_skill_assets('gongwen') 且 assets 完整）")
    try:
        data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise FillError(f"模板目录 JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("templates"), list):
        raise FillError("模板目录格式异常：缺少 templates 列表")
    return data


def find_template(spec: str, catalog: dict) -> tuple[Path, dict | None]:
    for tpl in catalog.get("templates", []):
        if tpl.get("id") == spec:
            path = ROOT / str(tpl.get("path", ""))
            if not path.is_file():
                raise FillError(f"内置模板文件缺失: {path}（可运行 build_templates.py 重建）")
            return path, tpl
    path = Path(spec)
    if not path.is_file():
        ids = "/".join(str(t.get("id")) for t in catalog.get("templates", []))
        raise FillError(f"找不到模板: {spec}。可用内置 id: {ids}；或传入已存在的 .docx 路径")
    if path.suffix.lower() != ".docx":
        raise FillError(f"模板必须是 .docx 文件: {path}（旧 .doc 请先另存为 .docx）")
    return path, None


def normalize_value(raw) -> list[str]:
    """把 JSON 值规范为去空白后的非空行列表。"""
    if raw is None:
        return []
    items: list[str] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if item is None:
                continue
            if isinstance(item, (dict, list)):
                raise FillError(f"占位符值不支持嵌套对象/数组: {item!r}")
            items.extend(str(item).splitlines())
    elif isinstance(raw, (str, int, float)):
        items = str(raw).splitlines()
    else:
        raise FillError(f"占位符值类型不支持: {type(raw).__name__}")
    return [s.strip() for s in items if s.strip()]


def iter_table_paragraphs(tables):
    for table in tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    yield paragraph
                yield from iter_table_paragraphs(cell.tables)


def collect_placeholders(doc) -> list[str]:
    keys: list[str] = []
    paragraphs = list(doc.paragraphs) + list(iter_table_paragraphs(doc.tables))
    for paragraph in paragraphs:
        for match in PLACEHOLDER_RE.finditer(paragraph.text):
            key = match.group(1).strip()
            if key not in keys:
                keys.append(key)
    return keys


def _make_run(run_el, text: str):
    """以给定 run 的 rPr 为模板新建 run；文本中的制表符写成 w:tab，保留版记右对齐。"""
    new_r = deepcopy(run_el)
    for child in list(new_r):
        if child.tag != qn("w:rPr"):
            new_r.remove(child)
    parts = text.split("\t")
    for idx, part in enumerate(parts):
        if idx > 0:
            new_r.append(OxmlElement("w:tab"))
        if part:
            t = OxmlElement("w:t")
            t.set(qn("xml:space"), "preserve")
            t.text = part
            new_r.append(t)
    return new_r


def _rewrite_paragraph(paragraph, replacements: dict[str, str]) -> None:
    """按字符位置映射到源 run，替换占位符并尽量保留各段格式（支持占位符跨 run）。"""
    runs = list(paragraph.runs)
    if not runs:
        return
    texts = [r.text for r in runs]
    full = "".join(texts)
    matches = list(PLACEHOLDER_RE.finditer(full))
    if not matches:
        return
    boundaries: list[tuple[int, int, int]] = []
    pos = 0
    for idx, text in enumerate(texts):
        boundaries.append((pos, pos + len(text), idx))
        pos += len(text)

    def run_idx_at(offset: int) -> int:
        for start, end, idx in boundaries:
            if start <= offset < end:
                return idx
        return len(runs) - 1

    segments: list[list] = []
    cursor = 0
    for match in matches:
        if match.start() > cursor:
            for start, end, idx in boundaries:
                a, b = max(start, cursor), min(end, match.start())
                if a < b:
                    segments.append([idx, full[a:b]])
        key = match.group(1).strip()
        replacement = replacements.get(key, match.group(0))
        if replacement:
            segments.append([run_idx_at(match.start()), replacement])
        cursor = match.end()
    if cursor < len(full):
        for start, end, idx in boundaries:
            a, b = max(start, cursor), min(end, len(full))
            if a < b:
                segments.append([idx, full[a:b]])
    merged: list[list] = []
    for idx, text in segments:
        if not text:
            continue
        if merged and merged[-1][0] == idx:
            merged[-1][1] += text
        else:
            merged.append([idx, text])
    templates = [deepcopy(r._r) for r in runs]
    for child in list(paragraph._p):
        if child.tag == qn("w:r"):
            paragraph._p.remove(child)
    for idx, text in merged:
        paragraph._p.append(_make_run(templates[idx], text))


def _sole_placeholder(full: str, key: str) -> bool:
    return re.fullmatch(r"\{\{\s*" + re.escape(key) + r"\s*\}\}", full.strip()) is not None


def _allows_multiline(full: str, key: str) -> bool:
    """允许展开为多段的占位符：仅含该占位符的段落；或“附件：{{附件名称}}”（续行由版式校齐对齐附件名称首字）。"""
    if _sole_placeholder(full, key):
        return True
    if key == "附件名称":
        return re.fullmatch(r"附件[：:]\s*\{\{\s*附件名称\s*\}\}", full.strip()) is not None
    return False


def _fill_body_paragraph(paragraph, data: dict, optional: set[str], report: dict, used: set[str]) -> None:
    full = paragraph.text
    matches = list(PLACEHOLDER_RE.finditer(full))
    if not matches:
        return
    keys = list(dict.fromkeys(m.group(1).strip() for m in matches))
    values: dict[str, list[str]] = {}
    for key in keys:
        values[key] = normalize_value(data.get(key)) if key in data else []
    filled_keys = [k for k in keys if values[k]]

    # 段落只承载可选占位符且全部为空 → 整段删除，避免残留“抄送：。”等空行
    if not filled_keys and all(k in optional for k in keys):
        for key in keys:
            used.add(key)
            if key not in report["removed_optional"]:
                report["removed_optional"].append(key)
        parent = paragraph._p.getparent()
        if parent is not None:
            parent.remove(paragraph._p)
        return

    replacements: dict[str, str] = {}
    expand_values: list[str] | None = None
    expand_key: str | None = None
    had_optional_empty = False
    for key in keys:
        used.add(key)
        vals = values[key]
        if vals:
            if len(vals) > 1:
                if not _allows_multiline(full, key):
                    raise FillError(
                        f"占位符 {{{{{key}}}}} 所在段落含固定文字或编号（“{full.strip()[:36]}”），只能填单行文本；"
                        "需要多段内容时请使用仅含该占位符的正文段落（如 正文第二段 / 第一部分正文）。"
                    )
                expand_values = vals
                expand_key = key
            replacements[key] = vals[0]
            if key not in report["filled"]:
                report["filled"].append(key)
        elif key in optional:
            replacements[key] = ""
            had_optional_empty = True
            if key not in report["removed_optional"]:
                report["removed_optional"].append(key)
        else:
            replacements[key] = f"[待补充：{key}]"
            if key not in report["missing_required"]:
                report["missing_required"].append(key)
            if key not in report["filled"]:
                report["filled"].append(key)

    _rewrite_paragraph(paragraph, replacements)
    if had_optional_empty:
        cleaned = paragraph.text.strip(" \t\u3000")
        if cleaned != paragraph.text and cleaned:
            runs = list(paragraph.runs)
            if runs:
                template_r = deepcopy(runs[0]._r)
                for child in list(paragraph._p):
                    if child.tag == qn("w:r"):
                        paragraph._p.remove(child)
                paragraph._p.append(_make_run(template_r, cleaned))

    if expand_key and expand_values:
        extra_values = expand_values[1:]
        if extra_values:
            if expand_key not in report["expanded"]:
                report["expanded"].append(expand_key)
            anchor = paragraph._p
            for extra in extra_values:
                clone = deepcopy(paragraph._p)
                for child in list(clone):
                    if child.tag == qn("w:r"):
                        clone.remove(child)
                template_r = deepcopy(paragraph.runs[0]._r)
                clone.append(_make_run(template_r, extra))
                anchor.addnext(clone)
                anchor = clone


def _fill_table_paragraph(paragraph, data: dict, optional: set[str], report: dict, used: set[str]) -> None:
    full = paragraph.text
    matches = list(PLACEHOLDER_RE.finditer(full))
    if not matches:
        return
    keys = list(dict.fromkeys(m.group(1).strip() for m in matches))
    replacements: dict[str, str] = {}
    for key in keys:
        used.add(key)
        vals = normalize_value(data.get(key)) if key in data else []
        if len(vals) > 1:
            raise FillError(f"表格单元格中的占位符 {{{{{key}}}}} 只支持单行文本，不能填多行/数组。")
        if vals:
            replacements[key] = vals[0]
            if key not in report["filled"]:
                report["filled"].append(key)
        elif key in optional:
            replacements[key] = ""
            if key not in report["removed_optional"]:
                report["removed_optional"].append(key)
        else:
            replacements[key] = f"[待补充：{key}]"
            if key not in report["missing_required"]:
                report["missing_required"].append(key)
            if key not in report["filled"]:
                report["filled"].append(key)
    _rewrite_paragraph(paragraph, replacements)


def _clear_runs(paragraph) -> None:
    for child in list(paragraph._p):
        if child.tag == qn("w:r"):
            paragraph._p.remove(child)


def normalize_layout(doc, data: dict, template_id: str | None) -> None:
    """填充后的版式校正：版头定位、签发人同行、主送机关缺失时的空行、版记边框、附件续行对齐。"""
    def by_style(name: str):
        return [p for p in doc.paragraphs if p.style is not None and p.style.name == name]

    # 1) 发文机关标志距版心上边缘 35mm：随保留的版头元信息行数重新计算段前距
    flags = by_style(STYLE_FLAG)
    if flags:
        flag = flags[0]
        all_paras = list(doc.paragraphs)
        idx = next(i for i, p in enumerate(all_paras) if p._p is flag._p)
        meta_count = sum(1 for p in all_paras[:idx] if p.style is not None and p.style.name == STYLE_META)
        from gongwen_core import FLAG_OFFSET_PT
        flag.paragraph_format.space_before = Pt(max(0.0, FLAG_OFFSET_PT - meta_count * LINE_PT))

    # 2) 签发人：从独立段落并入发文字号同行（上行文：字号居左空一字、签发人居右空一字，姓名 3 号楷体）
    nums = by_style(STYLE_DOCNUM)
    signs = by_style(STYLE_SIGNATORY)
    if nums and signs:
        num_p, sign_p = nums[0], signs[0]
        name = str(data.get("签发人", "") or "").strip()
        if name:
            _clear_runs(num_p)
            num_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            fmt = num_p.paragraph_format
            fmt.left_indent = Pt(0)
            fmt.right_indent = Pt(0)
            fmt.first_line_indent = Pt(0)
            try:
                fmt.tab_stops.clear_all()
            except Exception:  # noqa: BLE001
                pass
            fmt.tab_stops.add_tab_stop(Pt(CORE_WIDTH_PT - BODY_PT), WD_TAB_ALIGNMENT.RIGHT)
            num_text = str(data.get("发文字号", "") or "").strip()
            add_text_run(num_p, "\u3000" + num_text, FONT_BODY, BODY_PT)
            add_text_run(num_p, "\t签发人：", FONT_BODY, BODY_PT)
            add_text_run(num_p, name, FONT_H2, BODY_PT)
            add_text_run(num_p, "\u3000", FONT_BODY, BODY_PT)
        parent = sign_p._p.getparent()
        if parent is not None:
            parent.remove(sign_p._p)

    # 3) 主送机关（称呼）被删除时，正文首段补空行
    if template_id in ("official-document", "official-letter"):
        if not by_style(STYLE_RECIPIENT):
            bodies = by_style(STYLE_BODY)
            if bodies:
                bodies[0].paragraph_format.space_before = Pt(2 * LINE_PT)
    elif template_id == "meeting-material":
        if not by_style(STYLE_RECIPIENT):
            bodies = by_style(STYLE_BODY)
            if bodies:
                bodies[0].paragraph_format.space_before = Pt(LINE_PT)

    # 4) 版记边框：首条/末条粗线，中间细线；抄送被移除时印发行补上粗线
    copies = by_style(STYLE_BANJI_COPY)
    prints = by_style(STYLE_BANJI_PRINT)
    if copies:
        for p in copies:
            set_borders(p, top=THICK, bottom=THIN)
        for p in prints:
            set_borders(p, top=None, bottom=THICK)
    else:
        for p in prints:
            set_borders(p, top=THICK, bottom=THICK)

    # 5) 附件说明多行：续行与附件名称首字对齐（左缩进 5 字符 = 2 字符首行缩进 + “附件：” 3 字符）
    attachments = by_style(STYLE_ATTACH)
    for p in attachments[1:]:
        set_paragraph_rhythm(p, first_line_chars=0, line_pt=LINE_PT, before_pt=0.0, left_indent_pt=5 * BODY_PT)


def fill_document(doc, data: dict, optional: set[str], template_id: str | None) -> dict:
    report: dict = {"filled": [], "missing_required": [], "removed_optional": [], "expanded": [], "unused_keys": []}
    used: set[str] = set()
    for paragraph in list(doc.paragraphs):
        _fill_body_paragraph(paragraph, data, optional, report, used)
    for paragraph in iter_table_paragraphs(doc.tables):
        _fill_table_paragraph(paragraph, data, optional, report, used)
    normalize_layout(doc, data, template_id)
    report["unused_keys"] = [k for k in data.keys() if not str(k).startswith("_") and k not in used]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="用 JSON 数据填充公文模板（内置或自定义 .docx），生成规范 DOCX",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n"
                "  python3 .skills/gongwen/scripts/fill_template.py --show-fields --template official-document\n"
                "  python3 .skills/gongwen/scripts/fill_template.py --template official-document --data data.json -o out/通知.docx\n"),
    )
    parser.add_argument("--template", "-t", required=True, help="内置模板 id（official-document / official-letter / meeting-material）或自定义 .docx 路径")
    parser.add_argument("--data", "-d", help="字段数据 JSON 文件（UTF-8）")
    parser.add_argument("--output", "-o", help="输出 .docx 路径（相对工作区或绝对路径的上级目录会自动创建）")
    parser.add_argument("--optional", action="append", default=[], metavar="字段", help="自定义模板时把某字段声明为可选，可重复或用逗号分隔")
    parser.add_argument("--strict", action="store_true", help="有必填字段缺失时以退出码 2 结束（仍写出带 [待补充] 的文档）")
    parser.add_argument("--show-fields", action="store_true", help="只显示模板字段（必填/可选/说明），不生成文件")
    args = parser.parse_args(argv)

    try:
        catalog = load_catalog()
        template_path, tpl = find_template(args.template, catalog)
    except FillError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    if args.show_fields:
        print(f"模板: {args.template} → {template_path}")
        if tpl:
            print(f"名称: {tpl.get('name', '')}")
            print("必填: " + "、".join(tpl.get("required", [])))
            print("可选: " + "、".join(tpl.get("optional", [])))
            notes = tpl.get("field_notes", {})
            if isinstance(notes, dict) and notes:
                for key, note in notes.items():
                    print(f"  - {key}: {note}")
        else:
            try:
                doc = Document(str(template_path))
            except Exception as exc:  # noqa: BLE001
                print(f"[错误] 无法读取模板 {template_path}: {exc}", file=sys.stderr)
                return 1
            keys = collect_placeholders(doc)
            print("模板占位符: " + ("、".join(keys) if keys else "（未发现 {{占位符}}）"))
            print("自定义模板默认全部视为必填；可用 --optional 字段1,字段2 声明可选。")
        return 0

    if not args.data or not args.output:
        parser.error("生成文档需要 --data 与 --output（查看字段用 --show-fields）")
    if not str(args.output).lower().endswith(".docx"):
        print(f"[错误] 输出文件需以 .docx 结尾: {args.output}", file=sys.stderr)
        return 1
    data_path = Path(args.data)
    if not data_path.is_file():
        print(f"[错误] 找不到数据文件: {data_path}", file=sys.stderr)
        return 1
    try:
        data = json.loads(data_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        print(f"[错误] 数据 JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）: {exc.msg}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法读取数据文件 {data_path}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("[错误] 数据 JSON 顶层必须是对象（键名=占位符名）", file=sys.stderr)
        return 1
    # 允许下划线开头的注释键，但值仍应为标量；其余未知键在填充后提示
    optional: set[str] = set()
    if tpl:
        optional.update(str(k) for k in tpl.get("optional", []))
    else:
        for item in args.optional:
            optional.update(part.strip() for part in str(item).replace("，", ",").split(",") if part.strip())

    output_path = Path(args.output)
    try:
        if output_path.exists() and output_path.resolve() == template_path.resolve():
            raise FillError("输出路径不能覆盖模板文件本身，请换一个输出文件名")
        doc = Document(str(template_path))
    except FillError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 无法读取模板 {template_path}: {exc}", file=sys.stderr)
        return 1

    template_keys = set(collect_placeholders(doc))
    for key in optional:
        if key not in template_keys:
            print(f"[提示] 可选字段 {key!r} 不在模板占位符中，已忽略")
    optional &= template_keys

    try:
        report = fill_document(doc, data, optional, tpl.get("id") if tpl else None)
    except FillError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1

    leftovers = [k for k in template_keys if k not in report["filled"] and k not in report["removed_optional"]]
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path))
    except Exception as exc:  # noqa: BLE001
        print(f"[错误] 保存失败 {output_path}: {exc}", file=sys.stderr)
        return 1

    print(f"已生成: {output_path}")
    print(f"模板: {tpl.get('id') if tpl else args.template}（{tpl.get('name') if tpl else '自定义模板'}）")
    print(f"已填充字段 {len(report['filled'])} 个: {'、'.join(report['filled']) if report['filled'] else '（无）'}")
    if report["expanded"]:
        print(f"多段展开: {'、'.join(report['expanded'])}")
    if report["missing_required"]:
        print("保留待补充（必填缺失）: " + "、".join(f"[待补充：{k}]" for k in report["missing_required"]))
    else:
        print("必填字段: 全部已填")
    if report["removed_optional"]:
        print("可选字段为空/缺省（已移除对应占位）: " + "、".join(report["removed_optional"]))
    if report["unused_keys"]:
        print("提示：以下数据键未被模板使用（请检查拼写）: " + "、".join(map(str, report["unused_keys"])))
    if leftovers:
        print("提示：模板中仍有未处理的占位符: " + "、".join(leftovers))

    if report["missing_required"]:
        if args.strict:
            print("[错误] --strict：仍有必填字段缺失，已写出含 [待补充] 的文档供继续编辑，退出码 2。", file=sys.stderr)
            return 2
        print("提示：以上必填字段缺失已用 [待补充：字段] 标出，补齐后重新生成，或加 --strict 让缺失显式失败。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

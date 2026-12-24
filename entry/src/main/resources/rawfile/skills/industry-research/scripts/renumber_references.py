#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按正文首次出现顺序重排引用编号 [n] 与文末参考文献条目。

设计：写作阶段可以先用台账临时编号（同一来源全文同号、参考文献用行首 [n] 列出）；
定稿后由本脚本按正文首次出现顺序重新编号 1..N，同步重排参考文献，并把相邻多引
（如 [14][8]）规范为升序去重（[8][14]）。不改变引用指向的来源，不改写正文内容。

用法：
  python3 renumber_references.py --file output/report.md
  python3 renumber_references.py --file output/report.md --check   # 只检查；需要重排时退出码 1

退出码：0 已有序/重排成功；1 引用信息不一致或需要重排（--check）或文件读写失败；2 用法错误。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from report_pipeline_common import (  # noqa: E402
    DEFAULT_OUTPUT_PATH,
    REFERENCE_HEADING,
    ValidationError,
    build_number_mapping,
    emit_json,
    ensure_inside_workspace,
    extract_unique_citations_in_order,
    force_utf8_stdio,
    format_reference_block,
    parse_reference_entries,
    read_utf8,
    renumber_body,
    require,
    split_report,
)


def analyze(report_path: Path, check_only: bool = False) -> dict:
    """检查并按需重排。返回 {file, sources, ordered, changed}；不一致时抛 ValidationError。"""
    text = read_utf8(report_path)
    body, reference_block, disclaimer_block = split_report(text)
    ordered = extract_unique_citations_in_order(body)
    require(bool(ordered), "正文未检测到任何引用编号 [n]；无法整理引用（请先按 data-grading 规则添加 [n]）")
    mapping = build_number_mapping(ordered)
    entries = parse_reference_entries(reference_block)
    cited = set(mapping)
    listed = set(entries)
    require(
        cited.issubset(listed),
        "正文引用了参考文献中不存在的编号: " + ", ".join(f"[{n}]" for n in sorted(cited - listed)),
    )
    require(
        listed.issubset(cited),
        "参考文献存在未被正文引用的条目: " + ", ".join(f"[{n}]" for n in sorted(listed - cited)),
    )

    new_body = renumber_body(body, mapping)
    referenced_order = list(entries)
    expected_order = list(range(1, len(entries) + 1))
    already_ordered = (new_body == body) and (referenced_order == expected_order)
    result = {"file": str(report_path), "sources": len(mapping), "ordered": already_ordered, "changed": False}
    if check_only or already_ordered:
        return result

    new_reference_block = format_reference_block(entries, mapping)
    new_text = new_body.rstrip() + "\n\n" + REFERENCE_HEADING + "\n" + new_reference_block
    if disclaimer_block.strip():
        new_text = new_text.rstrip() + "\n\n---\n\n" + disclaimer_block.strip() + "\n"
    else:
        new_text = new_text.rstrip() + "\n"
    ensure_inside_workspace(report_path, "报告文件")
    try:
        report_path.write_text(new_text, encoding="utf-8")
    except OSError as exc:
        raise ValidationError(f"无法写入报告文件: {report_path} ({exc})") from exc
    result["changed"] = True
    result["ordered"] = True
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="renumber_references.py",
        description="按正文首次出现顺序重排 [n] 引用编号与文末参考文献，并规范相邻多引顺序。",
        epilog="退出码：0 已有序/重排成功；1 需要重排（--check）或引用不一致/读写失败。",
    )
    parser.add_argument("--file", type=Path, default=Path(DEFAULT_OUTPUT_PATH), help="报告 Markdown 文件，默认 output/report.md")
    parser.add_argument("--check", action="store_true", help="只检查是否已按首现顺序编号，不改写文件；需要重排时退出码 1")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main(argv=None) -> int:
    force_utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        result = analyze(args.file, check_only=args.check)
    except (ValidationError, OSError) as exc:
        if args.json:
            emit_json({"ok": False, "file": str(args.file), "error": str(exc)})
        else:
            print(f"[renumber_references] 失败: {exc}", file=sys.stderr)
        return 1

    if args.json:
        emit_json({"ok": True, **result, "check": bool(args.check)})
    elif args.check:
        if result["ordered"]:
            print(f"[renumber_references] 编号已符合首现顺序（{result['sources']} 个来源）；仅检查，未改写: {args.file}")
        else:
            print(f"[renumber_references] 编号需要按首现顺序重排（{result['sources']} 个来源）；仅检查，未改写: {args.file}")
    elif result["ordered"]:
        print(f"[renumber_references] 编号已符合首现顺序（{result['sources']} 个来源），未改动: {args.file}")
    else:
        print(f"[renumber_references] 已按首现顺序重排 {result['sources']} 个来源的编号与参考文献: {args.file}")
    if args.check and not result["ordered"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按文件名顺序拼接 Markdown 分片为完整行业研究报告，并自动整理引用编号。

用法：
  python3 assemble_report.py --parts-dir parts --output output/report.md
  python3 assemble_report.py --parts-dir parts --output output/report.md --no-renumber
  python3 assemble_report.py --parts-dir parts --output output/report.md --json

行为：
  1) 读取 parts-dir 下全部 *.md（按文件名升序），去尾空白后用空行拼接，写 UTF-8；
  2) 输出必须位于当前工作区内，且不能与任一分片重合；
  3) 默认调用 renumber_references 按正文首现顺序重排 [n] 与参考文献；若引用信息不一致
     则保留原文并在 stderr 警告（退出码仍为 0），由 validate_report.py 最终拦截。

退出码：0 生成成功（即使引用重排被跳过）；1 失败（无分片/读写错误/输出越界等）。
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
    DEFAULT_PARTS_DIR,
    ValidationError,
    emit_json,
    ensure_inside_workspace,
    ensure_parent,
    force_utf8_stdio,
    normalize_trailing_newline,
    read_utf8,
    require,
)
from renumber_references import analyze  # noqa: E402


def assemble(parts_dir: Path, output_path: Path, renumber: bool = True) -> dict:
    parts_dir = Path(parts_dir)
    output_path = Path(output_path)
    require(parts_dir.exists() and parts_dir.is_dir(), f"分片目录不存在或不是目录: {parts_dir}")
    part_paths = sorted(parts_dir.glob("*.md"))
    require(bool(part_paths), f"分片目录中没有 Markdown 文件: {parts_dir}")
    out_resolved = ensure_inside_workspace(output_path, "输出文件")
    require(
        out_resolved not in {path.resolve() for path in part_paths},
        "输出文件不能与输入分片重合",
    )
    assembled: list[str] = []
    for part_path in part_paths:
        text = read_utf8(part_path)
        require(bool(text.strip()), f"分片内容为空: {part_path}")
        assembled.append(normalize_trailing_newline(text))

    final_text = "\n\n".join(part.rstrip() for part in assembled) + "\n"
    ensure_parent(out_resolved)
    try:
        out_resolved.write_text(final_text, encoding="utf-8")
    except OSError as exc:
        raise ValidationError(f"无法写入输出文件: {out_resolved} ({exc})") from exc

    result = {
        "ok": True,
        "output": str(output_path),
        "parts": [path.name for path in part_paths],
        "bytes": len(final_text.encode("utf-8")),
        "renumber": "not_requested",
        "sources": 0,
        "warning": "",
    }
    if not renumber:
        return result

    try:
        renumbered = analyze(out_resolved, check_only=False)
    except ValidationError as exc:
        result["renumber"] = "skipped"
        result["warning"] = str(exc)
        print(f"[assemble_report] 警告: 引用整理已跳过，报告原文已保留: {exc}", file=sys.stderr)
        print("[assemble_report] 请修复引用/参考文献后重跑；validate_report.py 会拦截不一致。", file=sys.stderr)
        return result

    result["sources"] = renumbered["sources"]
    result["renumber"] = "renumbered" if renumbered["changed"] else "ordered"
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="assemble_report.py",
        description="拼接行业研究报告 Markdown 分片，并默认按首现顺序重排引用编号与参考文献。",
        epilog="退出码：0 生成成功（引用整理被跳过时仅在 stderr 警告）；1 失败。",
    )
    parser.add_argument("--parts-dir", type=Path, default=Path(DEFAULT_PARTS_DIR), help="分片目录，默认 parts")
    parser.add_argument("--output", type=Path, default=Path(DEFAULT_OUTPUT_PATH), help="输出 Markdown，默认 output/report.md")
    parser.add_argument("--no-renumber", action="store_true", help="只拼接，不自动重排引用编号")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main(argv=None) -> int:
    force_utf8_stdio()
    args = build_parser().parse_args(argv)
    try:
        result = assemble(args.parts_dir, args.output, renumber=not args.no_renumber)
    except (ValidationError, OSError) as exc:
        if args.json:
            emit_json({"ok": False, "error": str(exc)})
        else:
            print(f"[assemble_report] 失败: {exc}", file=sys.stderr)
        return 1

    if args.json:
        emit_json(result)
    else:
        print(f"[assemble_report] 成功生成: {result['output']}（{len(result['parts'])} 个分片，{result['bytes']} 字节）")
        if result["renumber"] == "ordered":
            print(f"[assemble_report] 引用编号已符合首现顺序（{result['sources']} 个来源），未改动")
        elif result["renumber"] == "renumbered":
            print(f"[assemble_report] 检测到首现乱序，已按首现顺序重排 {result['sources']} 个来源的引用编号与参考文献")
        elif result["renumber"] == "not_requested":
            print("[assemble_report] 已跳过引用重排（--no-renumber）；交付前请自行确保引用顺序与双向一致")
        else:
            print("[assemble_report] 引用未调整；请查看 stderr 警告并用 validate_report.py 校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

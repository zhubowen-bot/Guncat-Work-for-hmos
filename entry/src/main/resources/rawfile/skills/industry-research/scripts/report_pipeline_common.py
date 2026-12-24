#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""industry-research 报告管线共享常量与纯函数（无第三方依赖、不联网）。

被 assemble_report.py / renumber_references.py / validate_report.py 导入。
直接运行本文件只打印帮助信息：
  python3 report_pipeline_common.py --help
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DEFAULT_PARTS_DIR = "parts"
DEFAULT_OUTPUT_PATH = "output/report.md"

PART_FILES: tuple[str, ...] = (
    "01-executive-summary.md",
    "02-industry-definition-scale.md",
    "03-structure-competition.md",
    "04-drivers-constraints.md",
    "05-trends-opportunities.md",
    "06-commercialization-risk-refs.md",
)

# 报告固定章节（H2 必须恰好为这些标题且按此顺序出现）
FINAL_REQUIRED_SECTIONS: tuple[str, ...] = (
    "核心观点",
    "一、行业定义、规模测算与历史坐标",
    "二、行业结构、竞争格局与格局演变",
    "三、核心驱动力与制约因素",
    "四、趋势研判与结构性机会",
    "五、商业化路径、盈利质量与落地建议",
    "风险提示",
    "结语",
    "参考文献",
)

# 板块一至五（每个板块末尾必须有且仅有一个 ### 回扣主线 小节）
CHAPTER_SECTIONS: tuple[str, ...] = FINAL_REQUIRED_SECTIONS[1:6]

REFERENCE_HEADING = "## 参考文献"
DISCLAIMER_MARKER = "风险提示与免责声明："
RECAP_HEADING = "### 回扣主线"

DISCLAIMER_TEXT = """风险提示与免责声明：
以上内容为AI自动生成或AI辅助生成，仅用于信息整理、投研辅助、教育交流或一般性分析参考，不构成对任何金融产品、交易策略或投资行为的推荐、邀约、承诺或保证，也不构成投资、法律、税务、会计等专业意见。
以上内容可能基于公开信息、历史数据或用户提供材料进行总结、归纳、推演与情景分析，但相关内容可能存在时效性不足、信息缺漏、事实误差、模型偏差或生成性错误，历史数据、历史业绩、回测结果及情景假设均不代表未来表现。
用户应基于自身风险承受能力、投资目标、财务状况及适用法律法规独立作出判断，必要时咨询持牌专业机构或顾问。任何因依赖以上内容而作出的决策及其后果，由用户自行承担。"""

TITLE_PATTERN = re.compile(r"^\s*#\s+(\S.*)$", re.MULTILINE)
H1_LINE_PATTERN = re.compile(r"^#\s+\S")
H2_LINE_PATTERN = re.compile(r"^##\s+(.+?)\s*$")
ANY_HEADING_PATTERN = re.compile(r"^#{1,6}\s+")
# 正文数字引用 [n]：排除图片 ![n] 与 Markdown 链接 [n](url)
CITATION_PATTERN = re.compile(r"(?<!\!)\[(\d+)\](?!\()")
ADJACENT_RUN_PATTERN = re.compile(r"(?:(?<!\!)\[\d+\](?!\()){2,}")
REFERENCE_LINE_PATTERN = re.compile(r"^\s*\[(\d+)\]\s+(.*)$")
FENCED_CODE_PATTERN = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_PATTERN = re.compile(r"`[^`\n]*`")
TABLE_SEPARATOR_PATTERN = re.compile(
    r"^\s*\|.*\|\s*$\n^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$",
    re.MULTILINE,
)
RAW_TAG_PATTERN = re.compile(r"<[A-Za-z/][^>]*>")
HORIZONTAL_RULE_PATTERN = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")


class ValidationError(Exception):
    """面向用户的、可读的校验/管线错误。"""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def read_utf8(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError(f"文件不是 UTF-8 文本: {path} ({exc})") from exc
    except OSError as exc:
        raise ValidationError(f"无法读取文件: {path} ({exc})") from exc


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def ensure_inside_workspace(path: Path, label: str = "输出文件") -> Path:
    """写入前确认目标位于当前工作目录内（技能脚本不写工作区外）。"""
    resolved = path.resolve()
    root = Path.cwd().resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValidationError(f"{label}必须位于当前工作目录内: {resolved}（cwd={root}）") from exc
    return resolved


def normalize_trailing_newline(text: str) -> str:
    return text.rstrip() + "\n"


def first_non_empty_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def extract_title(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def has_markdown_table(text: str) -> bool:
    return bool(TABLE_SEPARATOR_PATTERN.search(text))


def mask_code(text: str) -> str:
    """把围栏代码块/行内代码替换为等长空格（保留换行），避免把示例中的 [n] 当引用。"""
    def blank(match: re.Match) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    masked = FENCED_CODE_PATTERN.sub(blank, text)
    return INLINE_CODE_PATTERN.sub(blank, masked)


def extract_citations(text: str) -> list[int]:
    return [int(number) for number in CITATION_PATTERN.findall(mask_code(text))]


def extract_unique_citations_in_order(text: str) -> list[int]:
    seen: list[int] = []
    for number in extract_citations(text):
        if number not in seen:
            seen.append(number)
    return seen


def extract_reference_numbers(text: str) -> list[int]:
    return [int(number) for number in REFERENCE_LINE_PATTERN.findall(text)]


def split_report(text: str) -> tuple[str, str, str]:
    """按参考文献标题与免责声明标记拆成 (body, reference_block, disclaimer_block)。

    找不到 ## 参考文献 时抛 ValidationError；找不到免责声明时返回空 disclaimer_block。
    """
    match = re.search(r"(?m)^##[ \t]+参考文献[ \t]*$", text)
    require(match is not None, "缺少 ## 参考文献 二级标题")
    body = text[: match.start()]
    after = text[match.end():]
    marker_index = after.find(DISCLAIMER_MARKER)
    if marker_index == -1:
        return body, after, ""
    return body, after[:marker_index], after[marker_index:]


def parse_reference_entries(reference_block: str) -> dict[int, str]:
    """解析参考文献条目：行首 [n] 空格开始，续行并入上一条；水平分割线中断归属。"""
    entries: dict[int, str] = {}
    current: int | None = None
    for raw_line in reference_block.splitlines():
        line = raw_line.rstrip()
        match = REFERENCE_LINE_PATTERN.match(line)
        if match:
            number = int(match.group(1))
            require(number not in entries, f"参考文献编号 [{number}] 重复")
            entries[number] = match.group(2).strip()
            current = number
        elif not line.strip():
            continue
        elif HORIZONTAL_RULE_PATTERN.match(line):
            current = None
        elif current is not None:
            entries[current] = (entries[current] + " " + line.strip()).strip()
        else:
            raise ValidationError(f"参考文献部分存在无法归属到条目的文本: {line.strip()[:60]}")
    return entries


def build_number_mapping(ordered_old_numbers: list[int]) -> dict[int, int]:
    return {old: new for new, old in enumerate(ordered_old_numbers, start=1)}


def _protected_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in (FENCED_CODE_PATTERN, INLINE_CODE_PATTERN):
        for match in pattern.finditer(text):
            spans.append(match.span())
    return spans


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < p_end and end > p_start for p_start, p_end in spans)


def sort_adjacent_runs(text: str) -> str:
    """把相邻多引 [14][8][2] 规范为升序去重 [2][8][14]（跳过代码内容）。"""
    def sort_run(match: re.Match) -> str:
        numbers = sorted({int(number) for number in re.findall(r"\[(\d+)\]", match.group(0))})
        return "".join(f"[{number}]" for number in numbers)

    protected = _protected_spans(text)
    result: list[str] = []
    last = 0
    for match in ADJACENT_RUN_PATTERN.finditer(text):
        if _overlaps(*match.span(), protected):
            continue
        result.append(text[last:match.start()])
        result.append(sort_run(match))
        last = match.end()
    result.append(text[last:])
    return "".join(result)


def renumber_body(body: str, mapping: dict[int, int]) -> str:
    """按映射重写正文引用，并整理相邻多引的顺序。"""
    def replace_match(match: re.Match) -> str:
        old = int(match.group(1))
        require(old in mapping, f"正文引用 [{old}] 在编号映射中不存在")
        return f"[{mapping[old]}]"

    protected = _protected_spans(body)
    parts: list[str] = []
    last = 0
    for match in CITATION_PATTERN.finditer(body):
        if _overlaps(*match.span(), protected):
            continue
        parts.append(body[last:match.start()])
        parts.append(replace_match(match))
        last = match.end()
    parts.append(body[last:])
    return sort_adjacent_runs("".join(parts))


def format_reference_block(entries: dict[int, str], mapping: dict[int, int]) -> str:
    lines = [""]
    for old, new in sorted(mapping.items(), key=lambda item: item[1]):
        lines.append(f"[{new}] {entries[old]}")
        lines.append("")
    return "\n".join(lines)


def emit_json(payload: dict) -> None:
    import json
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _main() -> int:
    force_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="report_pipeline_common.py",
        description="行业研究报告管线的共享常量与纯函数库；通常由 assemble/renumber/validate 脚本导入，不直接执行任务。",
        epilog="直接运行仅显示本帮助；请使用 assemble_report.py / renumber_references.py / validate_report.py / market_math.py。",
    )
    parser.parse_args()
    print("这是共享库，不直接执行任务。请运行同目录的 assemble_report.py、renumber_references.py 或 validate_report.py（均支持 --help）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

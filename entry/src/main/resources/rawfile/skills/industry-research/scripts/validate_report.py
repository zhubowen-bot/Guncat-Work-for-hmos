#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行业深度研究报告的确定性校验器（纯标准库，不联网、不写文件）。

阶段：
  --stage part  --file parts/02-industry-definition-scale.md   单分片基础检查
  --stage stage --parts-dir parts                              六分片齐全 + 每片检查 + 内存拼接整篇校验
  --stage final --file output/report.md                        整篇结构/引用/免责声明/占位符/格式校验

退出码：0 通过（--strict 时无 warning）；1 校验失败或读取失败。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from report_pipeline_common import (  # noqa: E402
    ANY_HEADING_PATTERN,
    CHAPTER_SECTIONS,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_PARTS_DIR,
    DISCLAIMER_MARKER,
    DISCLAIMER_TEXT,
    FINAL_REQUIRED_SECTIONS,
    H1_LINE_PATTERN,
    PART_FILES,
    RAW_TAG_PATTERN,
    RECAP_HEADING,
    ValidationError,
    emit_json,
    extract_citations,
    first_non_empty_line,
    force_utf8_stdio,
    has_markdown_table,
    mask_code,
    parse_reference_entries,
    read_utf8,
    require,
    split_report,
)

PLACEHOLDER_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z])(?:TODO|TBD|FIXME|XXX)(?![A-Za-z])", "TODO/TBD/XXX 占位标记"),
    (r"\{\{[^{}\n]*\}\}", "{{…}} 模板占位"),
    (r"待补充|待填写|此处填写|此处展开|占位文本", "中文占位词"),
    (r"Lorem ipsum", "Lorem ipsum 占位文本"),
)

# 本环境不可用的在线文档平台/旧工具标记：报告正文不应出现（出现即报错）。
# 拆串书写仅避免仓库静态扫描把“拦截词表”误判为平台依赖；校验器仍会逐字拦截这些词。
PLATFORM_TOKENS: tuple[str, ...] = (
    "lark" + "-cli",
    "dws" + " ",
    "seed" + "_finance",
    "upload" + "_report",
    "search" + "_web",
    "transform" + "_file",
    "run" + "_js",
    "\u98de\u4e66",
    "\u9489\u9489",
)

INTERNAL_TERMS: tuple[str, ...] = (
    "本Skill",
    "本 Skill",
    "子代理",
    "校验器",
    "outline.json",
    "validate_report",
    "assemble_report",
    "report_pipeline_common",
    "market_math",
)

PART_EXPECTATIONS: dict[str, dict] = {
    "01-executive-summary.md": {"h2": "核心观点", "h1": True, "recap": False},
    "02-industry-definition-scale.md": {"h2": "一、行业定义、规模测算与历史坐标", "h1": False, "recap": True},
    "03-structure-competition.md": {"h2": "二、行业结构、竞争格局与格局演变", "h1": False, "recap": True},
    "04-drivers-constraints.md": {"h2": "三、核心驱动力与制约因素", "h1": False, "recap": True},
    "05-trends-opportunities.md": {"h2": "四、趋势研判与结构性机会", "h1": False, "recap": True},
    "06-commercialization-risk-refs.md": {"h2": "五、商业化路径、盈利质量与落地建议", "h1": False, "recap": True, "multi_h2": True},
}

H1_RE = re.compile(r"(?m)^#\s+(\S.*?)\s*$")
H2_RE = re.compile(r"(?m)^##\s+(.+?)\s*$")
RECAP_RE = re.compile(r"(?m)^###\s+回扣主线\s*$")
T_SIGNAL_RE = re.compile(r"(?<![A-Za-z0-9])T[1-9]\d*(?![A-Za-z0-9])")


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _issue(errors: list, warnings: list, path: str, message: str, line: int | None = None, level: str = "error") -> None:
    item = {"path": path, "message": message}
    if line is not None:
        item["line"] = line
    (errors if level == "error" else warnings).append(item)


def basic_text_checks(text: str, label: str, errors: list, warnings: list) -> None:
    if not text.strip():
        _issue(errors, warnings, label, "内容为空")
        return
    for pattern, desc in PLACEHOLDER_PATTERNS:
        for match in re.finditer(pattern, text):
            _issue(errors, warnings, label, f"存在占位符/未完成标记: {match.group(0)!r}（{desc}）", _line_of(text, match.start()))
    for match in RAW_TAG_PATTERN.finditer(text):
        _issue(errors, warnings, label, f"疑似原始 HTML/XML 标签: {match.group(0)[:40]!r}；请改用 Markdown 原生语法", _line_of(text, match.start()))
    for token in PLATFORM_TOKENS:
        start = 0
        while True:
            index = text.find(token, start)
            if index == -1:
                break
            _issue(errors, warnings, label, f"出现本环境不可用/已移除的平台或旧工具标记 {token!r}；请改为本地文件/真实工具路径", _line_of(text, index))
            start = index + len(token)
    for token in INTERNAL_TERMS:
        index = text.find(token)
        if index != -1:
            _issue(errors, warnings, label, f"正文出现内部流程用语 {token!r}；读者只需看到研究范围/方法/证据", _line_of(text, index), level="warning")


def validate_part_text(text: str, filename: str) -> tuple[list, list]:
    errors: list = []
    warnings: list = []
    basic_text_checks(text, filename, errors, warnings)
    expectation = PART_EXPECTATIONS.get(filename)
    if expectation is None or not text.strip():
        return errors, warnings

    lines = text.splitlines()
    h1_lines = [(index + 1, line.strip()) for index, line in enumerate(lines) if H1_LINE_PATTERN.match(line)]
    if expectation["h1"]:
        if len(h1_lines) != 1:
            _issue(errors, warnings, filename, f"批 1 必须恰好有 1 个 H1 主标题（当前 {len(h1_lines)} 个）")
        first = first_non_empty_line(text)
        if not first.startswith("# "):
            _issue(errors, warnings, filename, "批 1 的第一个非空行必须是 H1 主标题（# …）")
        if h1_lines and "——" not in h1_lines[0][1]:
            _issue(errors, warnings, filename, "主标题建议用「——」连接一句话核心判断（如：X行业深度研究——核心判断）", h1_lines[0][0], level="warning")
    elif h1_lines:
        _issue(errors, warnings, filename, f"本分片不应包含 H1 主标题（发现 {len(h1_lines)} 个），整篇只允许批 1 有一个 H1", h1_lines[0][0])

    h2_titles = [match.group(1).strip() for match in H2_RE.finditer(text)]
    expected_h2 = expectation["h2"]
    if expected_h2 not in h2_titles:
        _issue(errors, warnings, filename, f"缺少本章固定二级标题 ## {expected_h2}")
    if not expectation.get("multi_h2") and len(h2_titles) > 1:
        _issue(errors, warnings, filename, f"分片内出现多个 H2：{h2_titles}；每个分片只应包含本章节（批 1 仅核心观点）")
    if expectation.get("multi_h2"):
        expected_multi = ["五、商业化路径、盈利质量与落地建议", "风险提示", "结语", "参考文献"]
        if h2_titles != expected_multi:
            _issue(errors, warnings, filename, f"批 6 的二级标题应依次为 {expected_multi}，当前为 {h2_titles}")
    if expectation["recap"]:
        recaps = RECAP_RE.findall(text)
        if len(recaps) != 1:
            _issue(errors, warnings, filename, f"本章末尾必须有且仅有 1 个 ### 回扣主线 小节（当前 {len(recaps)} 个）")
    if filename == "06-commercialization-risk-refs.md":
        for required_h2 in ("风险提示", "结语", "参考文献"):
            if required_h2 not in h2_titles:
                _issue(errors, warnings, filename, f"批 6 缺少固定二级标题 ## {required_h2}")
        if DISCLAIMER_MARKER not in text:
            _issue(errors, warnings, filename, f"批 6 缺少免责声明标记 {DISCLAIMER_MARKER!r}")
    return errors, warnings


def _chapter_region(body: str, title: str) -> tuple[str, int] | None:
    """返回 (章节文本区, 标题行号)；区域不含下一个 H2 标题。"""
    matches = list(H2_RE.finditer(body))
    for index, match in enumerate(matches):
        if match.group(1).strip() != title:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        return body[match.end():end], _line_of(body, match.start())
    return None


def validate_final_text(text: str) -> tuple[list, list, dict]:
    errors: list = []
    warnings: list = []
    label = "report"
    stats = {"chars": len(text), "h1": 0, "h2": 0, "tables": 0, "references": 0, "citations": 0, "unique_citations": 0, "recaps": 0}
    basic_text_checks(text, label, errors, warnings)
    if not text.strip():
        return errors, warnings, stats

    lines = text.splitlines()
    # H1
    h1_matches = list(H1_RE.finditer(text))
    stats["h1"] = len(h1_matches)
    if len(h1_matches) != 1:
        _issue(errors, warnings, label, f"整篇必须有且仅有 1 个 H1 主标题（当前 {len(h1_matches)} 个）")
    first = first_non_empty_line(text)
    if not first.startswith("# "):
        _issue(errors, warnings, label, "第一个非空行必须是 H1 主标题（# …）")
    if h1_matches and "——" not in h1_matches[0].group(1):
        _issue(errors, warnings, label, "主标题建议用「——」连接一句话核心判断（如：X行业深度研究——核心判断）", _line_of(text, h1_matches[0].start()), level="warning")

    # H2 固定骨架
    h2_matches = list(H2_RE.finditer(text))
    actual_h2 = [(match.group(1).strip(), _line_of(text, match.start())) for match in h2_matches]
    stats["h2"] = len(actual_h2)
    actual_titles = [title for title, _ in actual_h2]
    for expected in FINAL_REQUIRED_SECTIONS:
        if expected not in actual_titles:
            _issue(errors, warnings, label, f"缺少固定章节 ## {expected}")
    for title, line_no in actual_h2:
        if title not in FINAL_REQUIRED_SECTIONS:
            _issue(errors, warnings, label, f"出现固定骨架之外的二级标题 ## {title}（完整报告只允许 9 个固定 H2；附录请并入相应章节或用 ### 小节）", line_no)
    filtered = [title for title in actual_titles if title in FINAL_REQUIRED_SECTIONS]
    if filtered != list(FINAL_REQUIRED_SECTIONS) and not any("缺少固定章节" in e["message"] for e in errors):
        _issue(errors, warnings, label, "二级标题顺序或数量不符合固定骨架：应为 核心观点 → 一 → 二 → 三 → 四 → 五 → 风险提示 → 结语 → 参考文献")
    elif filtered != list(FINAL_REQUIRED_SECTIONS) and len(filtered) == len(FINAL_REQUIRED_SECTIONS):
        _issue(errors, warnings, label, "二级标题顺序不符合固定骨架：应为 核心观点 → 一 → 二 → 三 → 四 → 五 → 风险提示 → 结语 → 参考文献")

    # 拆分 references / disclaimer
    body = text
    reference_block = ""
    disclaimer_block = ""
    try:
        body, reference_block, disclaimer_block = split_report(text)
    except ValidationError as exc:
        _issue(errors, warnings, label, str(exc))

    # 板块一至五：回扣主线
    for title in CHAPTER_SECTIONS:
        region_info = _chapter_region(body, title)
        if region_info is None:
            continue
        region, heading_line = region_info
        recaps = list(RECAP_RE.finditer(region))
        stats["recaps"] += len(recaps)
        if len(recaps) == 0:
            _issue(errors, warnings, label, f"章节「{title}」末尾缺少 ### 回扣主线 小节", heading_line)
        elif len(recaps) > 1:
            _issue(errors, warnings, label, f"章节「{title}」出现 {len(recaps)} 个 ### 回扣主线；每章只保留 1 个", heading_line)
        else:
            after = region[recaps[0].end():]
            content_lines: list[str] = []
            for line in after.splitlines():
                if ANY_HEADING_PATTERN.match(line):
                    break
                content_lines.append(line)
            content = "\n".join(content_lines).strip()
            if len(re.sub(r"\s+", "", content)) < 10:
                _issue(errors, warnings, label, f"章节「{title}」的 回扣主线 小节为空或过短；应用 2-3 句总结本章并回扣核心判断", _line_of(text, body.find(region) + recaps[0].start()))
        # 每章最后非空内容前应有回扣主线：回扣主线之后不应再出现本 H2 以外的其它内容（可允许引用/分隔线，不允许新小节）
        if len(recaps) == 1:
            after_recap = region[recaps[0].end():]
            for heading in re.finditer(r"(?m)^#{3,6}\s+(.+?)\s*$", after_recap):
                _issue(errors, warnings, label, f"章节「{title}」的 回扣主线 之后又出现小节「{heading.group(1).strip()}」；回扣主线应是本章最后一节", _line_of(text, body.find(region) + recaps[0].end() + heading.start()))

    # 内容要求（表格 / T 信号 / 三情景）
    table_count = len(re.findall(r"^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$", text, flags=re.MULTILINE))
    stats["tables"] = table_count
    if not has_markdown_table(text):
        _issue(errors, warnings, label, "完整报告至少应包含 Markdown 表格（对比表/信号清单/三情景等）")
    if not T_SIGNAL_RE.search(body):
        _issue(errors, warnings, label, "未检测到 T1/T2… 信号编号；4.4 信号验证清单与风险提示应使用可观测的 T 信号并联动", level="warning")
    for word in ("乐观", "中性", "悲观"):
        if word not in body:
            _issue(errors, warnings, label, f"未检测到三情景关键词「{word}」；4.7 三情景推演须给结果", level="warning")
    if "本板块要证明的子命题" in text:
        _issue(errors, warnings, label, "出现内部标签式表述「本板块要证明的子命题」；应改为亮明判断的主题句")

    # 引用与参考文献
    citations = extract_citations(body)
    stats["citations"] = len(citations)
    stats["unique_citations"] = len(set(citations))
    if not citations:
        _issue(errors, warnings, label, "正文未检测到任何 [n] 引用；每个关键数据/事实须句末或句内紧邻标注来源编号")
    else:
        unique_in_order: list[int] = []
        for number in citations:
            if number not in unique_in_order:
                unique_in_order.append(number)
        first_bad = next((number for index, number in enumerate(unique_in_order) if number != index + 1), None)
        if first_bad is not None:
            _issue(errors, warnings, label, f"引用首现顺序错乱：按正文首次出现应依次为 1,2,3…，实际首现序列为 {unique_in_order}；请运行 renumber_references.py 或 assemble_report.py 自动重排")
        unique_sorted = sorted(set(citations))
        expected_numbers = list(range(1, unique_sorted[-1] + 1))
        if unique_sorted != expected_numbers:
            missing_numbers = [n for n in expected_numbers if n not in unique_sorted]
            extra_numbers = [n for n in unique_sorted if n not in expected_numbers]
            _issue(errors, warnings, label, f"正文引用编号不连续：缺少 {missing_numbers or '无'}，越界/异常 {extra_numbers or '无'}")

        masked_body = mask_code(body)
        for run in re.finditer(r"(?:(?<!\!)\[\d+\](?!\()){2,}", masked_body):
            numbers = [int(n) for n in re.findall(r"\[(\d+)\]", run.group(0))]
            if numbers != sorted(set(numbers)):
                _issue(errors, warnings, label, f"相邻多引应升序且去重（如 [8][14]），当前为 {run.group(0)}；请运行 renumber_references.py", _line_of(body, run.start()))

    entries: dict[int, str] = {}
    try:
        entries = parse_reference_entries(reference_block)
    except ValidationError as exc:
        _issue(errors, warnings, label, f"参考文献解析失败: {exc}")
    stats["references"] = len(entries)
    if reference_block.strip() and not entries:
        _issue(errors, warnings, label, "参考文献部分为空或没有以 [n] 开头的条目")
    listed = sorted(entries)
    if listed and listed != list(range(1, len(listed) + 1)):
        _issue(errors, warnings, label, f"参考文献编号应为连续 1..{len(listed)}，当前为 {listed}")
    cited_set = set(int(n) for n in citations)
    listed_set = set(listed)
    for number in sorted(cited_set - listed_set):
        _issue(errors, warnings, label, f"正文引用 [{number}] 在参考文献中没有对应条目")
    for number in sorted(listed_set - cited_set):
        _issue(errors, warnings, label, f"参考文献 [{number}] 未被正文引用（请删除凑数条目或补上引用）")
    for number in listed:
        entry = entries[number]
        if not re.search(r"https?://", entry) and not re.search(r"(?:\.pdf|\.md|\.xlsx?|\.csv|本地文件|工作区|internal|内部资料)", entry, re.IGNORECASE):
            _issue(errors, warnings, label, f"参考文献 [{number}] 未包含可访问链接或本地文件线索；每条应给真实 URL 或文件路径与取数通道", level="warning")
            continue
        if not re.search(r"https?://", entry):
            _issue(errors, warnings, label, f"参考文献 [{number}] 未包含公开 URL；如为无公开链接的数据库/内部文件，请在来源说明中披露取数通道", level="warning")

    # 免责声明
    if not disclaimer_block.strip():
        _issue(errors, warnings, label, f"缺少风险提示与免责声明：应置于参考文献之后，以「{DISCLAIMER_MARKER}」开头并原样保留全文")
    elif disclaimer_block.strip() != DISCLAIMER_TEXT.strip():
        _issue(errors, warnings, label, "免责声明被修改或含多余内容；请原样保留 report-blueprint.md 中的「风险提示与免责声明」全文（置于参考文献之后，用 --- 分隔）")

    return errors, warnings, stats


def validate_part_file(path: Path) -> tuple[list, list, dict]:
    try:
        require(path.exists() and path.is_file(), f"分片文件不存在: {path}")
        text = read_utf8(path)
    except ValidationError as exc:
        return [{"path": str(path), "message": str(exc)}], [], {}
    errors, warnings = validate_part_text(text, path.name)
    return errors, warnings, {"chars": len(text), "file": path.name}


def validate_stage(parts_dir: Path) -> tuple[list, list, dict]:
    errors: list = []
    warnings: list = []
    stats = {"stage": "stage", "parts_found": 0, "parts_expected": len(PART_FILES)}
    try:
        require(parts_dir.exists() and parts_dir.is_dir(), f"分片目录不存在或不是目录: {parts_dir}")
    except ValidationError as exc:
        return [{"path": str(parts_dir), "message": str(exc)}], [], stats

    existing = sorted(path.name for path in parts_dir.glob("*.md"))
    stats["parts_found"] = len([name for name in existing if name in PART_FILES])
    for name in PART_FILES:
        if name not in existing:
            errors.append({"path": str(parts_dir / name), "message": f"缺少固定分片: {name}"})
    for name in existing:
        if name not in PART_FILES:
            errors.append({"path": str(parts_dir / name), "message": f"parts 目录只应包含六个固定分片；发现多余 Markdown：{name}"})
    texts: list[str] = []
    for name in PART_FILES:
        path = parts_dir / name
        if not path.exists():
            continue
        try:
            text = read_utf8(path)
        except ValidationError as exc:
            errors.append({"path": name, "message": str(exc)})
            continue
        part_errors, part_warnings = validate_part_text(text, name)
        errors.extend(part_errors)
        warnings.extend(part_warnings)
        texts.append(text.rstrip())

    if len(texts) == len(PART_FILES):
        assembled = "\n\n".join(texts) + "\n"
        final_errors, final_warnings, final_stats = validate_final_text(assembled)
        # 终检里的路径统一标为 assembled:，便于和分片问题区分
        for item in final_errors:
            errors.append({"path": f"assembled:{item['path']}", "message": item["message"], **({"line": item["line"]} if "line" in item else {})})
        for item in final_warnings:
            warnings.append({"path": f"assembled:{item['path']}", "message": item["message"], **({"line": item["line"]} if "line" in item else {})})
        stats.update(final_stats)
    else:
        stats["note"] = "分片未齐全，仅完成已有分片的单文件检查，未做整篇拼接校验"
    return _dedupe_issues(errors), _dedupe_issues(warnings), stats


def _dedupe_issues(items: list) -> list:
    seen: set[tuple] = set()
    result: list = []
    for item in items:
        key = (item.get("path"), item.get("line"), item.get("message"))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def validate_final_file(path: Path) -> tuple[list, list, dict]:
    try:
        require(path.exists() and path.is_file(), f"报告文件不存在: {path}")
        text = read_utf8(path)
    except ValidationError as exc:
        return [{"path": str(path), "message": str(exc)}], [], {}
    errors, warnings, stats = validate_final_text(text)
    return errors, warnings, stats


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="validate_report.py",
        description="行业研究报告多阶段校验：单分片 / 六分片阶段 / 整篇定稿。",
        epilog="退出码：0 通过（--strict 时无 warning）；1 校验失败或读取失败。",
    )
    parser.add_argument("--stage", choices=("part", "stage", "final"), required=True, help="校验阶段：part=单分片；stage=六分片阶段；final=整篇定稿")
    parser.add_argument("--file", type=Path, help="--stage part/final 时的文件；final 省略时使用 --output")
    parser.add_argument("--parts-dir", type=Path, default=Path(DEFAULT_PARTS_DIR), help="分片目录，默认 parts")
    parser.add_argument("--output", type=Path, default=Path(DEFAULT_OUTPUT_PATH), help="整篇报告默认路径，默认 output/report.md")
    parser.add_argument("--strict", action="store_true", help="把 warning 视为失败")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def _print_issues(title: str, items: list) -> None:
    for item in items:
        location = str(item.get("path", ""))
        if item.get("line"):
            location += f":{item['line']}"
        print(f"  [{title}] {location}: {item['message']}")


def main(argv=None) -> int:
    force_utf8_stdio()
    args = build_parser().parse_args(argv)

    if args.stage == "part":
        if args.file is None:
            parser = build_parser()
            parser.error("--stage part 时必须提供 --file")
        errors, warnings, stats = validate_part_file(args.file)
        heading = f"part {args.file}"
    elif args.stage == "stage":
        errors, warnings, stats = validate_stage(args.parts_dir)
        heading = f"stage {args.parts_dir}"
    else:
        target = args.file or args.output
        errors, warnings, stats = validate_final_file(target)
        heading = f"final {target}"

    errors = _dedupe_issues(errors)
    warnings = _dedupe_issues(warnings)
    valid = not errors and (not args.strict or not warnings)
    report = {"stage": args.stage, "valid": valid, "strict": bool(args.strict), "errors": errors, "warnings": warnings, "stats": stats}

    if args.json:
        emit_json(report)
    else:
        print(f"[{'通过' if valid else '失败'}] validate_report {heading}" + ("（严格模式：警告视为失败）" if args.strict else ""))
        if stats:
            brief = "，".join(f"{k}={v}" for k, v in stats.items() if k not in ("file", "note"))
            if brief:
                print(f"摘要: {brief}")
            if stats.get("note"):
                print(f"说明: {stats['note']}")
        _print_issues("错误", errors)
        _print_issues("警告", warnings)
        print(f"错误 {len(errors)} 项，警告 {len(warnings)} 项。")
        if valid and warnings:
            print("提示: 警告不阻断通过；交付前请逐条处理或说明。")
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())

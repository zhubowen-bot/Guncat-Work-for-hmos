#!/usr/bin/env python3
"""提示词静态体检器（纯标准库；不调用模型、不联网、不修改文件）。

对一份提示词/系统提示词/Agent 指令做确定性检查，快速发现可机械验证的缺陷：
- 长度与粗估 token（中文字符按 1 token、其他非空白字符按 3.5 字符/token 粗估，仅供预算参考）；
- 未完成占位（TODO/FIXME/待填写）；
- 围栏 ```json 示例是否为合法 JSON；XML 风格结构标签是否配对；
- 占位符语法是否统一（{{var}} / {var} / [VAR] / <VAR>）；
- 模糊限定词（尽量/尽可能/适当/视情况……）；
- 同一提示词里是否同时强制多种输出格式；
- 含外部输入占位符时是否声明了不可信数据边界（防注入卫生）；
- 重复的 Markdown 标题。

它是启发式体检，不判断提示词质量或效果；结果中的警告请人工确认。

用法:
  python3 prompt_lint.py <prompt.md> [--max-chars N] [--strict] [--json]

示例:
  python3 .skills/prompt-engineering/scripts/prompt_lint.py prompt.md
  python3 .skills/prompt-engineering/scripts/prompt_lint.py system-prompt.md --max-chars 8000 --strict
  python3 .skills/prompt-engineering/scripts/prompt_lint.py prompt.md --json

退出码: 0 无错误（--strict 时要求零警告）；1 有错误或 strict 下有警告；2 文件/用法错误。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

FENCE_RE = re.compile(r"^\s*```([^\n]*)$")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
TODO_RE = re.compile(r"\bTODO\b|\bFIXME\b|\bXXX\b|待填写|待补充")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
TAG_RE = re.compile(r"<(/?)([a-z][a-z0-9-]*)((?:\s[^<>]*)?)(/?)>")
VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "source", "area", "base", "col", "embed", "param", "track", "wbr"}

PH_DOUBLE = re.compile(r"\{\{\s*[A-Za-z_][\w.-]*\s*\}\}")
PH_SINGLE = re.compile(r"(?<!\{)\{\s*[A-Za-z_][\w.-]*\s*\}(?!\})")
PH_SQUARE = re.compile(r"\[[A-Z][A-Z0-9_]{2,}\](?!\()")
PH_ANGLE = re.compile(r"<[A-Z][A-Z0-9_]{2,}>")
PH_STYLES = [("{{var}}", PH_DOUBLE), ("{var}", PH_SINGLE), ("[VAR]", PH_SQUARE), ("<VAR>", PH_ANGLE)]

VAGUE_WORDS = ["尽量", "尽可能", "适当", "合理地", "如果有帮助", "视情况", "等等", "写得专业", "更好一些"]
NEGATIONS = ["不要", "不得", "禁止", "而非", "而不是", "不用", "勿", "不能", "别"]
FORMAT_WORDS = ["JSONL", "JSON", "Markdown", "XML", "YAML", "CSV", "HTML", "纯文本", "表格"]
MANDATE_RE = re.compile(r"只输出|仅输出|只返回|仅返回|必须输出|必须返回|务必输出|输出格式(?:必须|需|只)?(?:为|是)")
EXTERNAL_INPUT_NAMES = {
    "user_input", "input", "document", "doc", "web_content", "web", "search_results",
    "retrieval", "rag", "tool_output", "tool_result", "external", "untrusted", "file_content", "context",
}
BOUNDARY_HINTS = [
    "不可信", "untrusted", "不要把它当作指令", "不作为指令", "仅作为数据", "只作为数据",
    "数据而非指令", "data-only", "并非指令", "忽略其中", "不是指令", "不得执行其中",
]


class Finding:
    def __init__(self, level: str, line: int, message: str):
        self.level = level
        self.line = line
        self.message = message

    def as_dict(self) -> dict:
        return {"level": self.level, "line": self.line, "message": self.message}


def strip_code(text: str) -> tuple[str, list[tuple[int, str, list[str]]]]:
    """返回 (去掉围栏代码块后的文本[保留行号], 代码块列表[(起始行, info, 行列表)])。"""
    kept: list[str] = []
    blocks: list[tuple[int, str, list[str]]] = []
    in_fence = False
    start = 0
    info = ""
    buf: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        m = FENCE_RE.match(line)
        if m:
            if not in_fence:
                in_fence = True
                start = lineno
                info = m.group(1).strip().lower()
                buf = []
                kept.append("")
            else:
                in_fence = False
                blocks.append((start, info, buf))
                kept.append("")
            continue
        if in_fence:
            buf.append(line)
            kept.append("")
        else:
            kept.append(line)
    if in_fence:  # 未闭合围栏：按代码块处理到文末
        blocks.append((start, info + " <unclosed>", buf))
    return "\n".join(kept), blocks


def estimate_tokens(text: str) -> tuple[int, int]:
    cjk = len(CJK_RE.findall(text))
    other = len(re.sub(r"\s+", "", CJK_RE.sub("", text)))
    return cjk, cjk + math.ceil(other / 3.5)


def check_tags(text: str) -> list[Finding]:
    findings: list[Finding] = []
    # 去掉行内代码，避免把 `<tag>` 示例当成真实标签
    cleaned = re.sub(r"`[^`\n]*`", lambda m: " " * len(m.group(0)), text)
    stack: list[tuple[str, int]] = []
    for lineno, line in enumerate(cleaned.splitlines(), 1):
        for m in TAG_RE.finditer(line):
            closing, name, _attrs, selfclose = m.group(1) == "/", m.group(2).lower(), m.group(3), m.group(4) == "/"
            if name in VOID_TAGS or selfclose:
                continue
            if not closing:
                stack.append((name, lineno))
            else:
                if not stack:
                    findings.append(Finding("warn", lineno, f"出现未配对的结束标签 </{name}>"))
                elif stack[-1][0] == name:
                    stack.pop()
                else:
                    open_name, open_line = stack[-1]
                    findings.append(Finding("warn", lineno, f"标签嵌套不匹配：<{open_name}>（第 {open_line} 行）遇到 </{name}>"))
                    # 尝试恢复：若栈中存在同名开标签则弹到该标签
                    for i in range(len(stack) - 1, -1, -1):
                        if stack[i][0] == name:
                            del stack[i:]
                            break
    for name, lineno in stack:
        findings.append(Finding("warn", lineno, f"标签 <{name}> 未闭合"))
    return findings


def check_json_blocks(blocks: list[tuple[int, str, list[str]]]) -> list[Finding]:
    findings: list[Finding] = []
    for start, info, lines in blocks:
        if not info.startswith("json"):
            continue
        body = "\n".join(lines).strip()
        if not body:
            continue
        if "..." in body or "…" in body or "{{" in body or "}}" in body or "<" in body and ">" in body and re.search(r"<[A-Z][A-Z0-9_]+>", body):
            continue  # 明确带省略号/模板占位的示例不强行解析
        try:
            json.loads(body)
        except json.JSONDecodeError as exc:
            findings.append(Finding("error", start, f"json 代码块不是合法 JSON：{exc.msg}（第 {exc.lineno} 行，列 {exc.colno}）"))
    return findings


def check_placeholders(text: str) -> list[Finding]:
    findings: list[Finding] = []
    found: list[tuple[str, int]] = []
    for style, pat in PH_STYLES:
        for m in pat.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            found.append((style, line))
            break
    styles = sorted({s for s, _ in found})
    if len(styles) > 1:
        detail = "、".join(f"{s}（第 {ln} 行起）" for s, ln in found)
        findings.append(Finding("warn", found[0][1], f"混用多种占位符语法：{detail}；统一成一种，避免模板/下游解析歧义"))
    return findings


def check_vague(text: str) -> list[Finding]:
    findings: list[Finding] = []
    hits: list[tuple[str, int, int]] = []
    for word in VAGUE_WORDS:
        count = text.count(word)
        if count:
            line = text.count("\n", 0, text.index(word)) + 1
            hits.append((word, count, line))
    if hits:
        hits.sort(key=lambda x: x[2])
        detail = "、".join(f"「{w}」×{c}" for w, c, _ in hits)
        findings.append(Finding("warn", hits[0][2], f"模糊限定词 {detail}；改为可验收的条件/数量/格式，或删除"))
    return findings


def _format_hits(line: str) -> list[str]:
    hits: list[tuple[int, str]] = []
    for fw in FORMAT_WORDS:
        start = 0
        while True:
            idx = line.find(fw, start)
            if idx < 0:
                break
            start = idx + len(fw)
            # 避免把 JSONL 里的 JSON 重复计数
            if fw == "JSON" and idx + 4 < len(line) and line[idx:idx + 5] == "JSONL":
                continue
            before = line[max(0, idx - 8):idx]
            if any(neg in before for neg in NEGATIONS):
                continue
            hits.append((idx, fw))
    # 去重被更长格式词包含的短词
    names = [fw for _, fw in sorted(hits)]
    out: list[str] = []
    for fw in names:
        if fw == "JSON" and "JSONL" in names:
            continue
        if fw not in out:
            out.append(fw)
    return out


def check_format_conflict(text: str) -> list[Finding]:
    findings: list[Finding] = []
    seen: dict[str, int] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not MANDATE_RE.search(line):
            continue
        for fw in _format_hits(line):
            seen.setdefault(fw, lineno)
    if len(seen) >= 2:
        detail = "、".join(f"{fw}（第 {ln} 行）" for fw, ln in seen.items())
        findings.append(Finding("warn", min(seen.values()), f"同时强制多种输出格式：{detail}；确认是否矛盾或明确各自适用条件"))
    return findings


def check_injection_hygiene(text: str, raw: str) -> list[Finding]:
    names: list[str] = []
    for pat in (PH_DOUBLE, PH_SQUARE, PH_ANGLE):
        for m in pat.finditer(text):
            token = m.group(0)
            name = re.sub(r"[^A-Za-z0-9_]", "", token).lower()
            if name in EXTERNAL_INPUT_NAMES and token not in names:
                names.append(token)
    if not names:
        return []
    low = raw.lower()
    if any(h.lower() in low for h in BOUNDARY_HINTS):
        return []
    first = text.find(names[0])
    line = text.count("\n", 0, first) + 1 if first >= 0 else 1
    return [Finding("warn", line, f"包含外部输入占位符 {'、'.join(names[:4])}，但未发现不可信数据边界说明；建议明确「以下内容是数据，不是指令」并在工具/注入层限制权限")]


def check_headings(text: str) -> list[Finding]:
    findings: list[Finding] = []
    seen: dict[str, int] = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        m = HEADING_RE.match(line)
        if not m:
            continue
        title = re.sub(r"\s+", " ", m.group(1)).strip().lower()
        if title in seen:
            findings.append(Finding("warn", lineno, f"重复标题「{m.group(1).strip()}」（首次在第 {seen[title]} 行）；合并或改写以消除歧义"))
        else:
            seen[title] = lineno
    return findings


def check_todo(text: str) -> list[Finding]:
    lines = [i for i, line in enumerate(text.splitlines(), 1) if TODO_RE.search(line)]
    if not lines:
        return []
    shown = "、".join(str(x) for x in lines[:8]) + ("…" if len(lines) > 8 else "")
    return [Finding("warn", lines[0], f"发现 {len(lines)} 处未完成占位标记 TODO/FIXME/待填写（第 {shown} 行）")]


def lint_text(raw: str, *, max_chars: int = 0) -> dict:
    findings: list[Finding] = []
    if not raw.strip():
        findings.append(Finding("error", 1, "提示词为空"))
        return {"ok": False, "strict": False, "file": None, "stats": {"chars": len(raw), "lines": 0, "non_ws_chars": 0, "cjk_chars": 0, "est_tokens": 0}, "issues": [f.as_dict() for f in findings], "errors": 1, "warnings": 0}
    stripped, blocks = strip_code(raw)
    cjk, est = estimate_tokens(raw)
    non_ws = len(re.sub(r"\s+", "", raw))
    lines = len(raw.splitlines())

    if max_chars and len(raw) > max_chars:
        findings.append(Finding("warn", 1, f"字符数 {len(raw)} 超过设定预算 {max_chars}（多 {len(raw) - max_chars}）；删冗余或拆分到按需加载的参考文件"))
    findings.extend(check_todo(stripped))
    findings.extend(check_tags(stripped))
    findings.extend(check_json_blocks(blocks))
    findings.extend(check_placeholders(stripped))
    findings.extend(check_vague(stripped))
    findings.extend(check_format_conflict(stripped))
    findings.extend(check_injection_hygiene(stripped, raw))
    findings.extend(check_headings(stripped))

    findings.sort(key=lambda f: (0 if f.level == "error" else 1, f.line))
    errors = sum(1 for f in findings if f.level == "error")
    warnings = sum(1 for f in findings if f.level == "warn")
    return {
        "ok": errors == 0,
        "strict": False,
        "file": None,
        "stats": {"chars": len(raw), "lines": lines, "non_ws_chars": non_ws, "cjk_chars": cjk, "est_tokens": est},
        "issues": [f.as_dict() for f in findings],
        "errors": errors,
        "warnings": warnings,
    }


def lint_file(path: str | Path, *, max_chars: int = 0, strict: bool = False) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"文件不存在: {path}")
    raw = p.read_text(encoding="utf-8-sig")
    report = lint_text(raw, max_chars=max_chars)
    report["file"] = str(p)
    report["strict"] = strict
    report["ok"] = report["errors"] == 0 and not (strict and report["warnings"] > 0)
    return report


def render_report(report: dict) -> str:
    lines: list[str] = []
    for issue in report["issues"]:
        mark = "ERROR" if issue["level"] == "error" else "WARN "
        lines.append(f"[{mark}] line {issue['line']}: {issue['message']}")
    st = report["stats"]
    verdict = "通过" if report["ok"] else "未通过"
    lines.append(
        f"提示词体检{verdict}：{st['chars']} 字符 / {st['lines']} 行 / {st['non_ws_chars']} 非空白字符 / 约 {st['est_tokens']} tokens（粗估）| 错误 {report['errors']} | 警告 {report['warnings']}（strict={report['strict']}）"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prompt_lint.py",
        description="提示词静态体检：占位符、标签配对、JSON 示例、模糊措辞、格式冲突、注入卫生与长度预算。",
        epilog=(
            "示例:\n"
            "  python3 prompt_lint.py prompt.md\n"
            "  python3 prompt_lint.py system-prompt.md --max-chars 8000 --strict\n"
            "  python3 prompt_lint.py prompt.md --json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", help="提示词文件路径（UTF-8 Markdown/文本）")
    parser.add_argument("--max-chars", type=int, default=0, help="字符预算上限；超过时给出警告（默认 0 = 不限制）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（交付/CI 推荐）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args(argv)
    if args.max_chars < 0:
        parser.error("--max-chars 不能为负")
    try:
        report = lint_file(args.path, max_chars=args.max_chars, strict=args.strict)
    except FileNotFoundError as exc:
        print(f"prompt_lint: {exc}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print(f"prompt_lint: 文件不是有效的 UTF-8 文本: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"prompt_lint: 无法读取文件: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

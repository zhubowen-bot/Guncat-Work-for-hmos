#!/usr/bin/env python3
"""Deterministic lint for OpenReview-style paper reviews.

This script checks FORM only: required sections, evidence anchors, score and
confidence ranges, and simple score/weakness consistency heuristics. It never
reads the paper, never judges scientific quality, and never invents content.
Use it after drafting a review; treat warnings as prompts to re-read the paper.

Commands:
  check     validate a Markdown review
  skeleton  print an empty review skeleton

Exit codes: 0 = no blocking problems, 2 = lint errors (or warnings with --strict),
1 = input/runtime error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED_SECTIONS = ("summary", "strengths", "weaknesses", "questions", "overall")
SECTION_LABELS = {
    "summary": "Summary",
    "strengths": "Strengths",
    "weaknesses": "Weaknesses",
    "minor": "Minor Comments",
    "questions": "Questions to Authors",
    "limitations": "Limitations",
    "overall": "Overall Assessment",
}

# Heading -> canonical section. Order matters: more specific first.
_HEADING_RULES = (
    ("minor", re.compile(r"(?i)minor\s+(?:comments?|issues?|points?|concerns?)|次要问题|小问题|minor\b")),
    ("overall", re.compile(r"(?i)overall(?:\s+(?:assessment|evaluation|recommendation|score))?|总体评价|总体评估|综合评估|综合评审|评分与理由|总体打分")),
    ("questions", re.compile(r"(?i)questions?(?:\s+(?:to|for)\s+(?:the\s+)?authors?)?|向作者提问|作者问题|问题清单")),
    ("limitations", re.compile(r"(?i)limitations?(?:\s+confirmation)?|局限性|局限与不足")),
    ("strengths", re.compile(r"(?i)strengths?|优点|优势|亮点")),
    ("weaknesses", re.compile(r"(?i)weakness(?:es)?|major\s+issues?|缺点|不足|弱点|主要问题")),
    ("summary", re.compile(r"(?i)\bsummary\b|论文总结|总结|概述")),
)

ANCHOR_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:sections?|sec\.?|tables?|tab\.?|figures?|fig\.?|eqs?\.?|equations?|appendix|appendices|app\.?|pages?|pp?\.?|lines?|theorems?|thm\.?|lemmas?|propositions?|corollaries|corollary|definitions?|algorithms?|listings?|footnotes?)\s*[`]?\s*[\(\[]?\s*(?:\d+|(?-i:[A-Z]\d*|[IVX]+))"
    r"|\b(?:abstract|introduction|conclusions?|related work|background|limitations?|supplementary(?:\s+material)?|acknowledg(?:e)?ments?)\b"
    r"|§\s*[A-Za-z\d]"
    r"|第\s*(?:\d+(?:[.\-–—]\d+)*|[一二三四五六七八九十]+)\s*[章节页段行条]"
    r"|(?:表|图|式|附录|定理|引理|命题|算法|定义)\s*[\(（]?\s*[0-9A-Z一二三四五六七八九十]+"
    r"|(?:摘要|引言|绪论|结论|相关工作|附录|补充材料|局限性)"
    r")"
)

SCORE_RE = re.compile(
    r"(?im)(?:\*\*)?\s*(?:overall\s+score|score|评分|总分|打分)\s*(?:[/／]\s*(?:score|评分))?\s*"
    r"(?:[（(][^）)\n]{0,24}[）)])?\s*(?:\*\*)?\s*[:：=]\s*(?:\*\*)?\s*(\d+(?:\.\d+)?)"
    r"(?:\s*(?:/\s*10|out\s+of\s+10))?"
)
CONFIDENCE_RE = re.compile(
    r"(?im)(?:\*\*)?\s*(?:confidence|置信度|把握程度)\s*(?:[/／]\s*(?:confidence|置信度))?\s*"
    r"(?:[（(][^）)\n]{0,24}[）)])?\s*(?:\*\*)?\s*[:：=]\s*(?:\*\*)?\s*(\d+(?:\.\d+)?)"
    r"(?:\s*(?:/\s*5|out\s+of\s+5))?"
)
TODO_PLACEHOLDER_RE = re.compile(r"(?i)\b(?:TODO|TBD|FIXME)\b|待填写|待补充|待完善|<\.\.\.>|<…>")
ANGLE_PLACEHOLDER_RE = re.compile(r"<[A-Za-z0-9\u4e00-\u9fff][^<>\n]{0,80}>")
HTML_TAG_RE = re.compile(r"(?i)^/?(?:br|sub|sup|i|b|em|strong|code|a|p|div|span|u|s|small|img|hr|mark|pre|blockquote|table|tr|td|th)(?:\s[^<>]*)?/?$")


def _find_placeholders(text: str) -> list[str]:
    """Unfilled TODO markers and angle-bracket placeholders such as <Claim> or <1–10>; HTML tags and URLs are ignored."""
    found = {m.group(0) for m in TODO_PLACEHOLDER_RE.finditer(text)}
    for m in ANGLE_PLACEHOLDER_RE.finditer(text):
        inner = m.group(0)[1:-1].strip()
        if re.fullmatch(r"https?://\S+", inner) or HTML_TAG_RE.match(inner):
            continue
        found.add(m.group(0))
    return sorted(found)
FATAL_RE = re.compile(
    r"(?i)fatal|overclaim|data\s+leakage|test[- ]set\s+leakage|leakage|proof\s+(?:is|appears|seems)\s+(?:wrong|incorrect|flawed|invalid)|"
    r"not\s+reproducible|cannot\s+be\s+reproduced|无法支撑|数据泄漏|证明(?:存在)?错误|结论不成立|根本性错误|学术诚信"
)
ITEM_RE = re.compile(r"^(\s*)(?:(\d+)[.)、]|([-*+])|\((\d+)\))\s+(.*)$")
FENCE_RE = re.compile(r"^\s*(?:\x7e{3,}|\x60{3,})")


def _strip_md(text: str) -> str:
    text = re.sub(r"[*_\x7e]{1,3}", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def parse_sections(text: str) -> tuple[str, dict[str, dict]]:
    """Split a Markdown review into canonical sections (headings outside code fences)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = ""
    sections: dict[str, dict] = {}
    current: str | None = None
    body: list[str] = []
    in_fence = False
    titles: dict[str, str] = {}

    def flush() -> None:
        nonlocal body
        if current is not None and current not in sections:
            sections[current] = {"title": titles.get(current, SECTION_LABELS.get(current, current)), "lines": body}
        body = []

    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            if current is not None:
                body.append(line)
            continue
        if not in_fence:
            heading = re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)
            if heading:
                level = len(heading.group(1))
                raw_title = _strip_md(heading.group(2))
                key = None
                for candidate, pattern in _HEADING_RULES:
                    if pattern.search(raw_title):
                        key = candidate
                        break
                if key is not None:
                    # Recognised section headings may be level 1 or deeper (e.g. "# Summary").
                    flush()
                    current = key
                    titles.setdefault(key, raw_title)
                    continue
                if level == 1 and not title:
                    title = raw_title
                # Any other heading closes the current section.
                flush()
                current = None
                continue
        if current is not None:
            body.append(line)
    flush()
    for key, sec in sections.items():
        sec["title"] = titles.get(key, sec["title"])
    return title, sections


def parse_items(body_lines: list[str]) -> list[str]:
    """Extract list items; fall back to blank-line separated paragraphs."""
    items: list[str] = []
    current: list[str] = []
    saw_list = False

    def flush() -> None:
        nonlocal current
        if current:
            text = "\n".join(current).strip()
            if text:
                items.append(text)
            current = []

    for line in body_lines:
        if not line.strip():
            if saw_list:
                flush()
            continue
        match = ITEM_RE.match(line)
        if match:
            # Indented bullets inside the current item are sub-points, not new top-level items.
            if match.group(3) and match.group(1) and current:
                current.append(line.strip())
                continue
            saw_list = True
            flush()
            current = [match.group(5).strip()]
        else:
            if current:
                current.append(line.strip())
    flush()
    if saw_list and items:
        return items
    # Paragraph fallback (e.g. prose-only strengths/weaknesses).
    paragraphs: list[str] = []
    buf: list[str] = []
    for line in body_lines:
        if not line.strip():
            if buf:
                paragraphs.append(" ".join(buf).strip())
                buf = []
        elif re.match(r"^\s*#{1,6}\s+", line):
            continue
        else:
            buf.append(line.strip())
    if buf:
        paragraphs.append(" ".join(buf).strip())
    return [p for p in paragraphs if p]


def _find_score(pattern: re.Pattern, overall_text: str, full_text: str) -> tuple[str | None, float | None]:
    for scope in (overall_text, full_text):
        matches = list(pattern.finditer(scope or ""))
        if matches:
            raw = matches[-1].group(1)
            try:
                value = float(raw)
            except ValueError:
                return raw, None
            return raw, value
    return None, None


def _is_integer(raw: str) -> bool:
    return bool(re.fullmatch(r"\d+", raw.strip()))


def _cjk_count(text: str) -> int:
    return len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]", text))


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z][A-Za-z'\-]*", text))


def check_review(text: str, min_strengths: int = 2, max_major: int = 4) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(code: str, message: str) -> None:
        errors.append({"code": code, "message": message})

    def warn(code: str, message: str) -> None:
        warnings.append({"code": code, "message": message})

    title, sections = parse_sections(text)
    for key in REQUIRED_SECTIONS:
        if key not in sections:
            err("missing_section", f"缺少章节 {SECTION_LABELS[key]}（标题需可识别，如 '## {SECTION_LABELS[key]}'）")

    items: dict[str, list[str]] = {}
    for key in ("strengths", "weaknesses", "minor", "questions"):
        if key in sections:
            items[key] = parse_items(sections[key]["lines"])
    if "strengths" in sections and not items.get("strengths"):
        err("empty_strengths", "Strengths 章节为空：至少写出 1 条有证据支撑的优点")
    if "weaknesses" in sections and not items.get("weaknesses"):
        err("empty_weaknesses", "Weaknesses 章节为空：至少写出 1 条有证据支撑的主要问题")
    if "questions" in sections and not "".join(sections["questions"]["lines"]).strip():
        err("empty_questions", "Questions to Authors 章节为空（若确无问题，请写 'None.' 或 '无'）")

    strengths = items.get("strengths", [])
    weaknesses = items.get("weaknesses", [])
    minor = items.get("minor", [])
    questions = items.get("questions", [])
    major = [w for w in weaknesses if not re.match(r"(?i)^(?:minor|nit|次要|小问题)", _strip_md(w))]

    if strengths and len(strengths) < min_strengths:
        warn("few_strengths", f"Strengths 仅 {len(strengths)} 条（建议 {min_strengths}–5 条；若论文亮点确实少可保留）")
    if len(major) > max_major:
        warn("many_majors", f"Major weaknesses 有 {len(major)} 条（建议 2–4 条核心问题；考虑合并同根因条目或移入 Minor）")

    # Evidence anchors.
    for label, collection in (("Strengths", strengths), ("Weaknesses", weaknesses)):
        for index, item in enumerate(collection, 1):
            if not ANCHOR_RE.search(item):
                err(
                    "anchor_missing",
                    f"{label} 第 {index} 条缺少论文证据锚点（章节/表/图/公式/附录/页码等）：{_strip_md(item)[:60]}...",
                )
    for index, item in enumerate(questions, 1):
        if not ANCHOR_RE.search(item):
            warn("question_anchor_missing", f"Questions 第 {index} 条未注明相关章节或位置：{_strip_md(item)[:60]}...")

    # Placeholders.
    for found in _find_placeholders(text):
        err("placeholder_found", f"存在未替换的占位符或草稿标记：{found}")

    # Score / confidence.
    overall = sections.get("overall", {}).get("lines", [])
    overall_text = "\n".join(overall)
    score_raw, score = _find_score(SCORE_RE, overall_text, text)
    conf_raw, confidence = _find_score(CONFIDENCE_RE, overall_text, text)
    if score_raw is None:
        err("score_missing", "未找到 Score（1–10），Overall Assessment 中应给出如 '**Score**: 6'")
    elif score is None or not (1.0 <= score <= 10.0):
        err("score_out_of_range", f"Score 必须在 1–10 之间，当前为 {score_raw}")
    elif not _is_integer(score_raw):
        warn("score_non_integer", f"Score 为 {score_raw}；常见审稿刻度为整数 1–10，若 venue 允许小数请忽略")

    if conf_raw is None:
        err("confidence_missing", "未找到 Confidence（1–5），应有如 '**Confidence**: 4 — <原因>'")
    elif confidence is None or not (1.0 <= confidence <= 5.0):
        err("confidence_out_of_range", f"Confidence 必须在 1–5 之间，当前为 {conf_raw}")
    elif not _is_integer(conf_raw):
        warn("confidence_non_integer", f"Confidence 为 {conf_raw}；常见刻度为整数 1–5，若 venue 允许小数请忽略")

    # Score/weakness consistency heuristics.
    if score is not None and 1.0 <= score <= 10.0:
        if score >= 7.0 and len(major) >= 3:
            warn(
                "score_major_mismatch",
                f"Score {score:g} 较高但列了 {len(major)} 条 major weakness；请回看是否自洽或合并同根因问题",
            )
        fatal_hits = []
        for index, item in enumerate(major, 1):
            found = FATAL_RE.search(item)
            if found:
                fatal_hits.append(f"W{index}:{found.group(0)}")
        if fatal_hits and score >= 6.0:
            warn(
                "fatal_with_high_score",
                f"Major weakness 中出现致命缺陷措辞（{', '.join(fatal_hits[:4])}）但 Score={score:g}（≥6）；"
                "按评分锚点致命缺陷通常应压到 4 分及以下，请核验是否措辞过重或分数偏高",
            )
        if score <= 4.0 and not major:
            warn("low_score_without_major", f"Score {score:g} 偏低但未列出 major weakness；请在 Weaknesses 中说明核心缺陷或调回分数")

    # Summary length and overall rationale.
    summary_text = " ".join(sections.get("summary", {}).get("lines", [])).strip()
    if summary_text:
        if _cjk_count(summary_text) >= 100:
            if _cjk_count(summary_text) > 420:
                warn("summary_too_long", f"Summary 约 {_cjk_count(summary_text)} 个中文字符，建议控制在 3–5 句 / 250 字内")
        elif _word_count(summary_text) > 220:
            warn("summary_too_long", f"Summary 约 {_word_count(summary_text)} 个英文词，建议控制在 3–5 句 / 150 词内")

    if overall_text.strip():
        rationale = SCORE_RE.sub("", overall_text)
        rationale = CONFIDENCE_RE.sub("", rationale)
        rationale = re.sub(r"[#*\-\s]", "", rationale)
        if len(rationale) < 20:
            warn("overall_rationale_missing", "Overall Assessment 除了分数/置信度外缺少打分理由；请引用 S/W 编号解释为何落在该分数档")

    stats = {
        "title": title,
        "sections": [key for key in SECTION_LABELS if key in sections],
        "strengths": len(strengths),
        "major_weaknesses": len(major),
        "minor_comments": len(minor),
        "questions": len(questions),
        "score": score,
        "confidence": confidence,
        "summary_words": _word_count(summary_text),
        "summary_cjk_chars": _cjk_count(summary_text),
    }
    return {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats}


def build_skeleton(language: str, title: str) -> str:
    if language == "zh":
        return (
            f"# 论文评审：{title}\n\n"
            "## 论文总结\n<3–5 句：问题、核心方法、主要结果；只陈述不评价>\n\n"
            "## 优点\n1. **<结论句>。** <证据位置与价值>\n2. **<结论句>。** <证据位置与价值>\n\n"
            "## 缺点\n1. **<主要问题>。** <位置/证据 + 影响 + 修复建议>\n2. **<主要问题>。** <位置/证据 + 影响 + 修复建议>\n\n"
            "### 次要问题\n- <页码/位置：问题>\n\n"
            "## 向作者提问\n1. <答案会改变判断的问题（见第 X 节）>\n\n"
            "## 局限性\n<作者是否如实讨论局限>\n\n"
            "## 总体评价\n<综合 S/W 编号解释为何给该分数>\n\n"
            "- **评分（Score）**：<1–10>\n- **置信度（Confidence）**：<1–5> —— <原因>\n"
        )
    return (
        f"# Paper Review: {title}\n\n"
        "## Summary\n<3–5 sentences: problem, core idea, main results; no evaluation, no abstract copy>\n\n"
        "## Strengths\n1. **<Claim>.** <Evidence location + why it matters>\n2. **<Claim>.** <Evidence location + why it matters>\n\n"
        "## Weaknesses\n1. **<Problem>.** <Location/evidence + impact + actionable fix>\n2. **<Problem>.** <Location/evidence + impact + actionable fix>\n\n"
        "### Minor Comments\n- <page/section: issue>\n\n"
        "## Questions to Authors\n1. <Decision-changing question (see Section X)>\n\n"
        "## Limitations\n<Did the authors honestly discuss limitations?>\n\n"
        "## Overall Assessment\n<Rationale citing S/W numbers and the score anchors>\n\n"
        "- **Score**: <1–10>\n- **Confidence**: <1–5> — <reason>\n"
    )


def cmd_check(args: argparse.Namespace) -> int:
    path = Path(args.review)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"review_check: 无法读取评审文件 {path}: {exc}", file=sys.stderr)
        return 1
    result = check_review(text, min_strengths=args.min_strengths, max_major=args.max_major)
    ok = result["ok"] and not (args.strict and result["warnings"])
    result["ok"] = ok
    result["strict"] = bool(args.strict)
    result["file"] = str(path)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result["stats"]
        print(
            f"[review_check] {path} | sections={len(s['sections'])} strengths={s['strengths']} "
            f"major_weaknesses={s['major_weaknesses']} minor={s['minor_comments']} questions={s['questions']} "
            f"score={s['score']} confidence={s['confidence']}"
        )
        for item in result["errors"]:
            print(f"[ERROR] {item['code']}: {item['message']}")
        for item in result["warnings"]:
            print(f"[WARN]  {item['code']}: {item['message']}")
        if ok:
            print("[OK] 形式体检通过。脚本不评价论证质量；请再按 review-template.md 第十节人工终检。")
        else:
            print("[FAIL] 请修正上述问题后重新检查。")
    return 0 if ok else 2


def cmd_skeleton(args: argparse.Namespace) -> int:
    if args.language not in ("en", "zh"):
        print("review_check: --language 只支持 en 或 zh", file=sys.stderr)
        return 1
    text = build_skeleton(args.language, args.title)
    if args.output:
        target = Path(args.output)
        try:
            if target.parent and not target.parent.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"review_check: 无法写入 {target}: {exc}", file=sys.stderr)
            return 1
        print(f"[review_check] 骨架已写入 {target}；请替换所有 <...> 占位符并运行 check。")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review_check.py",
        description="OpenReview 风格评审稿的形式体检（章节、证据锚点、分数/置信度范围、一致性提示）。不读论文、不评价质量、不生成评审内容。",
        epilog="示例: python3 review_check.py check review.md --json --strict",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="校验一份 Markdown 评审稿")
    check.add_argument("review", help="评审稿 Markdown 路径（UTF-8）")
    check.add_argument("--json", action="store_true", help="输出 JSON 结果")
    check.add_argument("--strict", action="store_true", help="把 warning 也视为未通过")
    check.add_argument("--min-strengths", type=int, default=2, help="少于该数量的 Strengths 给出警告（默认 2）")
    check.add_argument("--max-major", type=int, default=4, help="多于该数量的 major weaknesses 给出警告（默认 4）")
    check.set_defaults(func=cmd_check)

    skel = sub.add_parser("skeleton", help="输出空白评审骨架（所有占位符需替换）")
    skel.add_argument("--language", choices=("en", "zh"), default="en", help="评审语言（默认 en）")
    skel.add_argument("--title", default="<Paper Title>", help="论文标题占位")
    skel.add_argument("--output", help="写入 Markdown 文件路径（缺省打印到 stdout）")
    skel.set_defaults(func=cmd_skeleton)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        args = build_parser().parse_args(argv)
        return args.func(args)
    except KeyboardInterrupt:
        print("review_check: 已中断", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(f"review_check: 运行错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

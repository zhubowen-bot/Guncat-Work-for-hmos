#!/usr/bin/env python3
"""Offline tracker and lint for author responses (rebuttal / response letter).

Three deterministic commands:
  extract   split reviewer reports into minimal reply units (comments.json) and
            optionally print a Markdown checklist for the agent to fill.
  skeleton  render a point-by-point response skeleton from comments.json.
  check     verify coverage, disposition validity, Change-made/log consistency,
            tone warnings, placeholders and optional venue word limit.

The script NEVER reads or edits the paper, never judges whether a response is
persuasive, and never invents reviewer comments. The agent fills type /
severity / disposition fields and writes the actual responses.

Exit codes: 0 = no blocking problems, 2 = lint errors (or warnings with --strict),
1 = input/runtime error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA = "rebuttal-comments/v1"
DISPOSITIONS = ("A", "B", "C", "D")
DISPOSITION_HELP = {
    "A": "可直接回答（不改论文）",
    "B": "需小修改（改论文，不动核心内容）",
    "C": "需实质修改（补实验/分析/章节）",
    "D": "意见不成立（有硬证据的礼貌反驳）",
}
TYPES = (
    "新颖性质疑", "方法质疑", "实验不足", "结果质疑", "理解与表述",
    "文献遗漏", "写作与格式", "局限性/影响", "超范围要求", "其他",
)
SEVERITIES = ("Major", "Minor", "Question")

# ---- extraction patterns -------------------------------------------------
_REVIEWER_HEAD = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*)?\s*(?:reviewer|review|referee|审稿人|评审专家|审稿专家|专家)\s*[-–—]?\s*#?\s*([0-9]+|[A-Za-z])\b"
    r"(?:\s*[（(][^）)\n]{0,80}[）)])?(?:\s*[:：]\s*)?(?:\*\*)?\s*$",
    re.I,
)
_R_HEAD = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*)?\s*R([0-9]+)\b(?:\s*[:：\-–—]?\s*)?(?:\*\*)?\s*$",
    re.I,
)
_META_HEAD = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*)?\s*(?:meta[- ]?review|meta[- ]?review\s+summary|area\s+chair(?:\s+summary)?|AC\s+summary|metareview|总评|元审稿|元评审|领域主席)\b.*$",
    re.I,
)
_NUM_ITEM = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*)?\s*(?:(\d+)[.)、:：]|\((\d+)\))\s*(?:\*\*)?\s+(.*)$"
)
_LABEL_ITEM = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:\*\*)?\s*(?:comment|point|question|concern|意见|问题)\s*#?\s*(\d+)\s*[:：.、)\-]\s*(.*)$",
    re.I,
)
_BULLET_ITEM = re.compile(r"^\s*[-*+]\s+(.*)$")
_SCORE_RE = re.compile(r"(?i)\b(?:overall\s+score|score|rating)[*_]*\s*[:：=]?\s*[*_]*\s*(\d+(?:\.\d+)?)\s*(?:/\s*10)?|(?:评分|打分|总分)[*_]*\s*[:：=]?\s*[*_]*\s*(\d+(?:\.\d+)?)")
_CONF_RE = re.compile(r"(?i)\bconfidence[*_]*\s*[:：=]?\s*[*_]*\s*(\d+(?:\.\d+)?)\s*(?:/\s*5)?|置信度[*_]*\s*[:：=]?\s*[*_]*\s*(\d+(?:\.\d+)?)")

# ---- check patterns ------------------------------------------------------
ANCHOR_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:sections?|sec\.?|tables?|tab\.?|figures?|fig\.?|eqs?\.?|equations?|appendix|appendices|app\.?|pages?|pp?\.?|lines?|theorems?|thm\.?|lemmas?|algorithms?|footnotes?)\s*[\(\[]?\s*(?:\d+|(?-i:[A-Z]\d*|[IVX]+))"
    r"|\b(?:abstract|introduction|conclusions?|related work|limitations?|supplementary(?:\s+material)?|revision|revised manuscript)\b"
    r"|§\s*[A-Za-z\d]"
    r"|第\s*(?:\d+(?:[.\-–—]\d+)*|[一二三四五六七八九十]+)\s*[章节页段行条]"
    r"|(?:表|图|式|附录|定理|引理|算法|补充材料|补充实验|修订稿)\s*[\(（]?\s*[0-9A-Z一二三四五六七八九十]*"
    r"|(?:摘要|引言|结论|附录|补充材料|修订稿)"
    r")"
)
URL_EVIDENCE_RE = re.compile(r"(?i)https?://|doi:\s*10\.|doi\.org/|arxiv[:\s]|10\.\d{4,9}/")
CHANGE_MARKER_RE = re.compile(
    r"(?i)\b(?:change(?:s)?\s+made|changes?\s+in\s+(?:the\s+)?(?:revised\s+)?(?:manuscript|paper|revision)|"
    r"revisions?\s+(?:made|in\s+(?:the\s+)?(?:revised\s+)?(?:manuscript|paper))|"
    r"we\s+have\s+(?:revised|added|updated|modified|changed|clarified|expanded|included|rewritten|rephrased)|"
    r"we\s+(?:revised|added|updated|modified|changed|clarified|expanded|included)\s+(?:the\s+)?(?:section|manuscript|paper|text|table|figure|appendix|related\s+work|limitations))\b"
    r"|修改说明|修订说明|修改内容|已修改|已(?:在|对|于).{0,16}(?:修改|修订|补充|新增|更新|改写|澄清)|已在.{0,12}(?:节|页|表|图|附录)"
)
TONE_ERROR_RE = re.compile(
    r"(?i)\breviewer(?:s)?\s+(?:is|are)\s+(?:wrong|mistaken|incorrect)\b|\byou\s+are\s+wrong\b|"
    r"审稿人(?:错了|误解了|没读懂|根本不懂)|审稿专家(?:错了|误解了)|评审人(?:错了|误解了)"
)
TONE_WARN_RE = re.compile(
    r"(?i)\bobviously\b|\bclearly\b|\bnonsense\b|\babsurd\b|the\s+reviewer\s+(?:misunderstood|failed\s+to\s+understand)|"
    r"审稿人误解|显然|荒谬|无稽之谈"
)
TODO_PLACEHOLDER_RE = re.compile(r"(?i)\b(?:TODO|TBD|FIXME)\b|待填写|待补充|待完善|<\.\.\.>|<…>")
ANGLE_PLACEHOLDER_RE = re.compile(r"<[A-Za-z0-9\u4e00-\u9fff][^<>\n]{0,80}>")
HTML_TAG_RE = re.compile(r"(?i)^/?(?:br|sub|sup|i|b|em|strong|code|a|p|div|span|u|s|small|img|hr|mark|pre|blockquote|table|tr|td|th)(?:\s[^<>]*)?/?$")
ID_TOKEN_RE = re.compile(r"\bR[0-9A-Za-z]+\.\d+\b")
OPENING_RE = re.compile(r"(?i)\b(?:thank|grateful|appreciat)|感谢|致谢|谢谢")
FENCE_RE = re.compile(r"^\s*(?:```|`{3,}|\x60{3,})")


def _strip_md(text: str) -> str:
    text = re.sub(r"[*_\x7e]{1,3}", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _find_placeholders(text: str) -> list[str]:
    """Unfilled TODO markers and angle-bracket placeholders such as <topic>; HTML tags and URLs are ignored."""
    found = {m.group(0) for m in TODO_PLACEHOLDER_RE.finditer(text)}
    for m in ANGLE_PLACEHOLDER_RE.finditer(text):
        inner = m.group(0)[1:-1].strip()
        if re.fullmatch(r"https?://\S+", inner) or HTML_TAG_RE.match(inner):
            continue
        found.add(m.group(0))
    return sorted(found)


def _norm_ws(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


def _read_text(path: str, what: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except OSError as exc:
        raise TrackerError(f"无法读取{what} {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise TrackerError(f"{what} {path} 不是 UTF-8 文本: {exc}") from exc


class TrackerError(RuntimeError):
    pass


# ---- extract -------------------------------------------------------------
def _match_reviewer_heading(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return None
    m = _REVIEWER_HEAD.match(line)
    if m:
        token = m.group(1)
        return ("R" + token.upper()) if not token.isdigit() else ("R" + str(int(token)))
    m = _R_HEAD.match(line)
    if m:
        return "R" + str(int(m.group(1)))
    return None


def _parse_reviewer_items(lines: list[str]) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    saw_numbered = False

    def flush() -> None:
        nonlocal current
        if current:
            text = " ".join(part for part in current if part).strip()
            if text:
                items.append(_norm_ws(text))
            current = []

    for line in lines:
        if not line.strip():
            continue
        if _META_HEAD.match(line):
            continue
        numbered = _NUM_ITEM.match(line) or _LABEL_ITEM.match(line)
        if numbered:
            saw_numbered = True
            flush()
            current = [(numbered.group(numbered.lastindex or 0) or "").strip()]
            continue
        if _REVIEWER_HEAD.match(line) or _R_HEAD.match(line):
            continue
        # sub-headings such as "### Weaknesses" inside a review are kept as text
        if current:
            current.append(re.sub(r"^\s*#{1,6}\s*", "", line).strip())
    flush()
    if saw_numbered and items:
        return items
    # Fallback: bullets.
    bullets: list[str] = []
    for line in lines:
        m = _BULLET_ITEM.match(line)
        if m:
            bullets.append(_norm_ws(m.group(1)))
    if bullets:
        return [b for b in bullets if b]
    # Fallback: paragraphs.
    paragraphs: list[str] = []
    buf: list[str] = []
    for line in lines:
        if not line.strip():
            if buf:
                paragraphs.append(_norm_ws(" ".join(buf)))
                buf = []
        elif _META_HEAD.match(line):
            continue
        else:
            buf.append(re.sub(r"^\s*#{1,6}\s*", "", line).strip())
    if buf:
        paragraphs.append(_norm_ws(" ".join(buf)))
    return [p for p in paragraphs if p]


def _extract_score(text: str, pattern: re.Pattern) -> float | None:
    match = pattern.search(text)
    if not match:
        return None
    raw = next((g for g in match.groups() if g is not None), None)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def extract_reviews(text: str, source: str = "") -> dict:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    sections: list[dict] = []
    meta_lines: list[str] = []
    preamble_lines: list[str] = []
    mode = "none"  # none | meta | reviewer | preamble
    current: dict | None = None
    seen_keys: dict[str, int] = {}

    def flush() -> None:
        nonlocal current
        if current is not None:
            sections.append(current)
            current = None

    for line in lines:
        reviewer = _match_reviewer_heading(line)
        if reviewer:
            flush()
            key = reviewer
            if key in seen_keys:
                seen_keys[key] += 1
                key = f"{reviewer}{seen_keys[key]}"
            else:
                seen_keys[key] = 1
            current = {"key": key, "label": _strip_md(line.strip().lstrip("#").strip()), "lines": [], "raw": []}
            mode = "reviewer"
            continue
        if _META_HEAD.match(line):
            flush()
            mode = "meta"
            meta_lines = []
            continue
        if mode == "reviewer" and current is not None:
            current["lines"].append(line)
            current["raw"].append(line)
        elif mode == "meta":
            # A meta-review ends at the next non-empty top-level heading (unless reviewer).
            if re.match(r"^\s{0,3}#{1,3}\s+\S", line) and not _META_HEAD.match(line):
                mode = "none"
                continue
            meta_lines.append(line)
        else:
            # Text before any reviewer/meta heading: kept separately, to be treated
            # as an unheaded review (Reviewer 1) only if no reviewer sections exist.
            if line.strip() or mode == "preamble":
                mode = "preamble"
                preamble_lines.append(line)
    flush()

    comments: list[dict] = []
    reviewers: list[dict] = []
    if not sections:
        # No reviewer headings: treat the whole text as one reviewer report.
        body = list(preamble_lines) + [ln for ln in meta_lines if not _META_HEAD.match(ln)]
        if "".join(body).strip():
            sections = [{"key": "R1", "label": "Reviewer 1", "lines": body, "raw": body}]
            meta_lines = []
    preamble_lines = []

    for section in sections:
        raw_text = "\n".join(section["raw"])
        items = _parse_reviewer_items(section["lines"])
        ids: list[str] = []
        for index, quote in enumerate(items, 1):
            cid = f"{section['key']}.{index}"
            ids.append(cid)
            comments.append(
                {
                    "id": cid,
                    "reviewer": section["key"],
                    "index": index,
                    "quote": quote,
                    "type": "",
                    "severity": "",
                    "disposition": "",
                    "notes": "",
                }
            )
        reviewers.append(
            {
                "id": section["key"],
                "label": section["label"] or section["key"],
                "score": _extract_score(raw_text, _SCORE_RE),
                "confidence": _extract_score(raw_text, _CONF_RE),
                "comment_ids": ids,
            }
        )
    meta_review = _norm_ws("\n".join(ln for ln in meta_lines if ln.strip() and not _META_HEAD.match(ln)))
    return {
        "schema": SCHEMA,
        "source": source,
        "meta_review": meta_review,
        "reviewers": reviewers,
        "comments": comments,
        "counts": {
            "reviewers": len(reviewers),
            "comments": len(comments),
            "by_reviewer": {r["id"]: len(r["comment_ids"]) for r in reviewers},
        },
    }


def render_checklist(data: dict) -> str:
    lines = [
        "# 审稿意见清单（由 rebuttal_tracker.py extract 生成，供执行者回填）",
        "",
        f"- 来源：{data.get('source') or '(input)'}",
        f"- 审稿人 {len(data.get('reviewers', []))} 位，最小可回复单元 {len(data.get('comments', []))} 条",
        "- 回填字段：类型（见 comment-taxonomy.md）、严重度（Major/Minor/Question）、判定（A/B/C/D）、修改位置/备注；可直接编辑 comments.json 对应字段。",
        "",
        "| ID | 审稿人 | 意见摘要 | 类型 | 严重度 | 判定 | 修改位置/备注 |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in data.get("comments", []):
        summary = _strip_md(c.get("quote", "")).replace("|", "\\|")
        if len(summary) > 90:
            summary = summary[:87] + "..."
        lines.append(
            f"| {c['id']} | {c['reviewer']} | {summary} | {c.get('type', '')} | {c.get('severity', '')} | {c.get('disposition', '')} | {c.get('notes', '')} |"
        )
    meta = data.get("meta_review")
    if meta:
        lines += ["", "## Meta-review / 总评摘要", "", meta[:1500] + ("..." if len(meta) > 1500 else "")]
    return "\n".join(lines) + "\n"


# ---- skeleton ------------------------------------------------------------
def _quote_lines(quote: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\n+", quote) if p.strip()]
    return ["> " + p for p in parts] or ["> "]


def render_skeleton(data: dict, language: str = "en", title: str = "") -> str:
    reviewers = data.get("reviewers", [])
    comments = data.get("comments", [])
    by_reviewer: dict[str, list[dict]] = {}
    for c in comments:
        by_reviewer.setdefault(c.get("reviewer", ""), []).append(c)

    if language == "zh":
        out = ["# 审稿意见回复", ""]
        out.append(f"**论文**：{title or '<论文标题>'}    **投稿载体/编号**：<venue / submission ID>")
        out.append("")
        out.append("尊敬的编辑与各位审稿专家：")
        out.append("")
        out.append("感谢各位审稿专家的宝贵意见与建设性建议。我们已逐条修改，主要修改包括：<列出 3–5 项主要修改，对应 Major 意见与 meta-review 关切>。")
        out.append("")
        out.append("以下按审稿人逐条回复，审稿意见以引用块给出，修改处已注明修订稿位置。")
        out.append("")
        out.append("---")
        out.append("")
        for r in reviewers:
            rid = r.get("id")
            label = r.get("label") or rid
            meta = []
            if r.get("score") is not None:
                meta.append(f"评分 {r['score']:g}")
            if r.get("confidence") is not None:
                meta.append(f"置信度 {r['confidence']:g}")
            out.append(f"## {label}" + (f"（{'，'.join(meta)}）" if meta else ""))
            out.append("")
            out.append("<简要回应总体评价，一句即可>")
            out.append("")
            for c in by_reviewer.get(rid, []):
                out.append(f"### [{c['id']}] <意见主题词>")
                out.append("")
                out += _quote_lines(c.get("quote", ""))
                out.append("")
                out.append("**回复**：<结论先行：A 类给解释+原文位置；D 类给澄清+证据；B/C 类确认问题并简述方案。>")
                out.append("")
                if c.get("disposition") in ("", None, "B", "C"):
                    out.append("**修改说明**：<仅 B/C 类：修改位置 + 内容摘要，须与修改日志一致；A/D 类删除本行。>")
                    out.append("")
                out.append("")
            out.append("---")
            out.append("")
        out.append("## 修改汇总")
        out.append("")
        out.append("| 意见编号 | 修订稿位置 | 修改内容 |")
        out.append("|---|---|---|")
        for c in comments:
            if c.get("disposition") in ("B", "C"):
                out.append(f"| {c['id']} | <位置> | <修改摘要> |")
        out.append("")
        out.append("我们希望以上回复与修改能够回应各位专家的关切，并乐于进一步补充说明。")
        out.append("")
        out.append("此致")
        out.append("")
        out.append("<作者>")
        return "\n".join(out) + "\n"

    out = ["# Response to Reviewers", ""]
    out.append(f"**Paper**: {title or '<paper title>'}    **Venue / Submission**: <venue / submission ID>")
    out.append("")
    out.append("Dear Editor and Reviewers,")
    out.append("")
    out.append("We thank the editor and all reviewers for their time and constructive feedback. <1-2 sentences responding to the meta-review / overall assessments; list the 3-5 major changes made in this revision.>")
    out.append("")
    out.append("All changes are highlighted in the revised manuscript. Below we address each comment point by point; reviewer comments are shown in block quotes.")
    out.append("")
    out.append("---")
    out.append("")
    for r in reviewers:
        rid = r.get("id")
        label = r.get("label") or rid
        meta = []
        if r.get("score") is not None:
            meta.append(f"Score: {r['score']:g}")
        if r.get("confidence") is not None:
            meta.append(f"Confidence: {r['confidence']:g}")
        out.append(f"## {label}" + (f" ({', '.join(meta)})" if meta else ""))
        out.append("")
        out.append("<Briefly acknowledge the overall assessment in one sentence.>")
        out.append("")
        for c in by_reviewer.get(rid, []):
            out.append(f"### [{c['id']}] <topic>")
            out.append("")
            out += _quote_lines(c.get("quote", ""))
            out.append("")
            out.append("**Response**: <Answer first: A = explanation + paper location; D = clarification + evidence; B/C = confirm the issue and state the plan.>")
            out.append("")
            if c.get("disposition") in ("", None, "B", "C"):
                out.append("**Change made**: <B/C only: location in the revision + summary, consistent with the change log; delete this line for A/D.>")
                out.append("")
            out.append("")
        out.append("---")
        out.append("")
    out.append("## Summary of Changes")
    out.append("")
    out.append("| Comment | Location in Revision | Change |")
    out.append("|---|---|---|")
    for c in comments:
        if c.get("disposition") in ("B", "C"):
            out.append(f"| {c['id']} | <location> | <change summary> |")
    out.append("")
    out.append("We hope the revised manuscript and our responses address all concerns. We are happy to make further adjustments if needed.")
    out.append("")
    out.append("Sincerely,")
    out.append("")
    out.append("<authors>")
    return "\n".join(out) + "\n"


# ---- check ---------------------------------------------------------------
def _count_words(text: str) -> int:
    """Approximate venue word count: CJK characters + Latin word tokens."""
    cjk = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'’\-]*", text))
    return cjk + latin


def _id_positions(text: str, ids: list[str]) -> list[tuple[int, int, str]]:
    events: list[tuple[int, int, str]] = []
    for cid in ids:
        for m in re.finditer(r"(?<![A-Za-z0-9])" + re.escape(cid) + r"(?![A-Za-z0-9])", text):
            events.append((m.start(), m.end(), cid))
    events.sort(key=lambda x: (x[0], -x[1]))
    return events


def check_response(data: dict, response: str, log_text: str | None = None, venue_limit: int | None = None, strict: bool = False) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(code: str, message: str) -> None:
        errors.append({"code": code, "message": message})

    def warn(code: str, message: str) -> None:
        warnings.append({"code": code, "message": message})

    comments = data.get("comments")
    if not isinstance(comments, list) or not comments:
        raise TrackerError("comments.json 缺少非空 comments 数组；请先运行 extract 或检查文件")
    ids: list[str] = []
    for index, c in enumerate(comments):
        if not isinstance(c, dict) or not str(c.get("id", "")).strip():
            raise TrackerError(f"comments[{index}] 缺少 id")
        cid = str(c["id"]).strip()
        if cid in ids:
            raise TrackerError(f"comments 中存在重复 id: {cid}")
        ids.append(cid)
    missing_disp: list[str] = []

    for c in comments:
        cid = str(c["id"]).strip()
        disp = str(c.get("disposition", "") or "").strip().upper()
        if not disp:
            err("disposition_missing", f"{cid}: 尚未填写处置类别（A/B/C/D）")
            missing_disp.append(cid)
        elif disp not in DISPOSITIONS:
            err("disposition_invalid", f"{cid}: disposition={disp!r} 非法，只允许 A/B/C/D")
            missing_disp.append(cid)

    events = _id_positions(response, ids)
    occurrences: dict[str, list[tuple[int, int]]] = {}
    for start, end, cid in events:
        occurrences.setdefault(cid, []).append((start, end))
    # An ID may also appear in the Summary of Changes table. For each comment,
    # keep the occurrence followed by the longest authored block (the full reply).
    blocks: dict[str, str] = {}
    for cid, occ_list in occurrences.items():
        best = ""
        for _start, end in occ_list:
            next_start = min((e[0] for e in events if e[0] >= end), default=len(response))
            candidate = response[end:next_start]
            if len(_strip_md(candidate)) > len(_strip_md(best)):
                best = candidate
        blocks[cid] = best

    def _response_part(block: str) -> str:
        """Authored reply only: drop quoted reviewer lines (>) and keep text after **Response**."""
        lines = [ln for ln in block.splitlines() if not ln.lstrip().startswith(">")]
        text = "\n".join(lines).strip()
        match = re.search(r"(?i)\*\*(?:response|回复)\*\*\s*[:：]?", text)
        if match:
            text = text[match.end():].strip()
        return text

    authored_text = "\n".join(ln for ln in response.splitlines() if not ln.lstrip().startswith(">"))

    answered = 0
    for c in comments:
        cid = str(c["id"]).strip()
        disp = str(c.get("disposition", "") or "").strip().upper()
        if cid not in occurrences:
            err("comment_not_answered", f"{cid}: 回复中未找到该意见编号（逐条回复必须显式标注 ID，如 [{cid}]）")
            continue
        answered += 1
        block = blocks.get(cid, "")
        body = _response_part(block)
        if len(_strip_md(body)) < 25:
            err("response_too_short", f"{cid}: 回复内容过短或为空（需给出实质回答，不能只列编号）")
        block_has_anchor = bool(ANCHOR_RE.search(body)) or bool(URL_EVIDENCE_RE.search(body))
        if disp == "A" and not block_has_anchor:
            warn("answer_anchor_missing", f"{cid}: A 类回复缺少论文具体位置（§/Table/Figure/Page/附录等）或文献证据")
        if disp == "B" or disp == "C":
            if not CHANGE_MARKER_RE.search(body):
                err("change_made_missing", f"{cid}: {disp} 类意见必须在回复中给出修改说明（如 'Change made: ...' / '修改说明：...'）")
        if disp == "D":
            if not block_has_anchor:
                warn("rebuttal_evidence_missing", f"{cid}: D 类反驳缺少硬证据（论文位置、数据、文献引用或 DOI/链接）")

    if any(str(c.get("disposition", "") or "").strip().upper() in ("B", "C") for c in comments) and log_text is None:
        warn("no_change_log", "存在 B/C 类意见但未提供 --log 修改日志；建议维护可追溯日志并用 --log 复核")

    if log_text is not None:
        log_ids = set(ID_TOKEN_RE.findall(log_text))
        for c in comments:
            cid = str(c["id"]).strip()
            disp = str(c.get("disposition", "") or "").strip().upper()
            if disp in ("B", "C") and cid not in log_ids:
                err("change_log_missing", f"{cid}: {disp} 类意见未出现在修改日志中（可追溯性要求）")
            if disp in ("A", "D") and cid in log_ids:
                warn("change_log_for_answered", f"{cid}: 处置为 {disp} 但修改日志中出现该编号；若实际改了论文请升级为 B/C，否则请从日志移除")
        for unknown in sorted(log_ids - set(ids)):
            warn("change_log_unknown_id", f"修改日志中出现未知意见编号: {unknown}")

    known = set(ids)
    for unknown in sorted(set(ID_TOKEN_RE.findall(authored_text)) - known):
        warn("unknown_comment_id", f"回复中出现不在 comments.json 的编号: {unknown}")

    # Tone and placeholder heuristics apply to authored text, not to quoted reviewer comments.
    for m in TONE_ERROR_RE.finditer(authored_text):
        err("tone_accusation", f"回复含直接指责审稿人的措辞: {m.group(0)!r}；改为中性澄清（如 'We apologize for the ambiguity; we have clarified ...'）")
    warn_words = sorted({m.group(0) for m in TONE_WARN_RE.finditer(authored_text)}, key=str.lower)
    if warn_words:
        warn("tone_word", f"回复含可能显得防御/居高临下的措辞: {', '.join(warn_words[:6])}；建议改为直接陈述事实")

    for found in _find_placeholders(authored_text):
        err("placeholder_found", f"回复中存在未替换的占位符或草稿标记：{found}")

    # Header / opening.
    head_window = authored_text[:800]
    if not OPENING_RE.search(head_window):
        warn("opening_missing", "开头 800 字符内未见致谢/总述；建议先简短感谢并回应 meta-review 或整体关切")

    # Word count.
    total_words = _count_words(response)
    if venue_limit is not None:
        if venue_limit <= 0:
            raise TrackerError("--venue-limit 必须为正整数")
        if total_words > venue_limit:
            err("over_word_limit", f"回复约 {total_words} 词/字，超过 venue 限制 {venue_limit}（按 CJK 字符+英文词近似计数，最终以 venue 系统为准）")
        elif total_words > venue_limit * 0.95:
            warn("near_word_limit", f"回复约 {total_words} 词/字，已接近上限 {venue_limit}")

    # Per-reviewer word counts: split by top-level reviewer headings if present.
    per_reviewer: dict[str, int] = {}
    split_re = re.compile(r"(?im)^#{1,6}\s*(?:reviewer|审稿人|评审专家|referee)\s*#?\s*([0-9]+|[A-Za-z])\b.*$")
    marks = list(split_re.finditer(response))
    if marks:
        for i, m in enumerate(marks):
            token = m.group(1)
            rid = ("R" + token.upper()) if not token.isdigit() else ("R" + str(int(token)))
            start = m.end()
            end = marks[i + 1].start() if i + 1 < len(marks) else len(response)
            per_reviewer[rid] = per_reviewer.get(rid, 0) + _count_words(response[start:end])

    disp_counts = {d: 0 for d in DISPOSITIONS}
    for c in comments:
        disp = str(c.get("disposition", "") or "").strip().upper()
        if disp in disp_counts:
            disp_counts[disp] += 1

    result = {
        "ok": not errors and not (strict and warnings),
        "strict": bool(strict),
        "stats": {
            "comments": len(comments),
            "answered": answered,
            "missing": [cid for cid in ids if cid not in occurrences],
            "dispositions": disp_counts,
            "pending_disposition": missing_disp,
            "words": total_words,
            "venue_limit": venue_limit,
            "per_reviewer_words": per_reviewer,
            "has_change_log": log_text is not None,
        },
        "errors": errors,
        "warnings": warnings,
    }
    return result


def cmd_extract(args: argparse.Namespace) -> int:
    text = _read_text(args.reviews, "审稿意见文件")
    data = extract_reviews(text, source=str(args.reviews))
    if not data["comments"]:
        raise TrackerError("未能从输入中解析出任何意见条目；请检查文件是否为审稿意见文本（Reviewer 1 / 审稿人 1 + 编号条目）")
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    checklist_note = ""
    if args.checklist:
        cl = Path(args.checklist)
        cl.parent.mkdir(parents=True, exist_ok=True)
        cl.write_text(render_checklist(data), encoding="utf-8")
        checklist_note = f" checklist={cl}"
    print(
        f"[rebuttal_tracker] extracted reviewers={len(data['reviewers'])} comments={len(data['comments'])} "
        f"-> {target}{checklist_note}"
    )
    for r in data["reviewers"]:
        print(f"  {r['id']}: {len(r['comment_ids'])} comments  score={r['score']} confidence={r['confidence']}  ({r['label']})")
    print("下一步：逐条填写 comments.json 中每条意见的 type / severity / disposition(A/B/C/D) / notes，再生成骨架或撰写回复。")
    return 0


def load_comments(path: str) -> dict:
    raw = _read_text(path, "comments 文件")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TrackerError(f"comments 文件不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("comments"), list):
        raise TrackerError("comments 文件应为 rebuttal_tracker.py extract 生成的 JSON 对象（含 comments 数组）")
    return data


def cmd_skeleton(args: argparse.Namespace) -> int:
    data = load_comments(args.comments)
    if args.language not in ("en", "zh"):
        raise TrackerError("--language 只支持 en 或 zh")
    text = render_skeleton(data, language=args.language, title=args.title or "")
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"[rebuttal_tracker] skeleton written: {target} ({len(data['comments'])} comments, language={args.language})")
    print("请替换所有 <...> 占位符并实际完成论文修改/修改日志后，再运行 check。")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    data = load_comments(args.comments)
    response = _read_text(args.response, "回复文件")
    log_text = _read_text(args.log, "修改日志") if args.log else None
    result = check_response(data, response, log_text=log_text, venue_limit=args.venue_limit, strict=args.strict)
    result["files"] = {"comments": str(args.comments), "response": str(args.response), "log": str(args.log) if args.log else None}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        s = result["stats"]
        limit = f"/{s['venue_limit']}" if s["venue_limit"] else ""
        print(
            f"[rebuttal_tracker] comments={s['comments']} answered={s['answered']}/{s['comments']} "
            f"dispositions={s['dispositions']} words={s['words']}{limit}"
        )
        for item in result["errors"]:
            print(f"[ERROR] {item['code']}: {item['message']}")
        for item in result["warnings"]:
            print(f"[WARN]  {item['code']}: {item['message']}")
        if result["ok"]:
            print("[OK] 覆盖与一致性检查通过。脚本不判断回复是否说服审稿人；请人工复核 D 类措辞与 C 类承诺。")
        else:
            print("[FAIL] 请修正上述问题后重新检查。")
    return 0 if result["ok"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rebuttal_tracker.py",
        description="审稿意见提取、回复骨架与 rebuttal 覆盖/一致性检查（纯离线，不读写论文、不评价说服力）。",
        epilog="典型流程: extract -> 回填 comments.json 的 type/severity/disposition -> skeleton -> 撰写与修改 -> check",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ex = sub.add_parser("extract", help="把审稿意见拆成最小可回复单元并生成 comments.json")
    ex.add_argument("--reviews", required=True, help="审稿意见文本/Markdown 路径（UTF-8）")
    ex.add_argument("--output", required=True, help="输出 comments.json 路径")
    ex.add_argument("--checklist", help="可选：输出 Markdown 意见清单路径")
    ex.set_defaults(func=cmd_extract)

    sk = sub.add_parser("skeleton", help="按 comments.json 生成 point-by-point 回复骨架")
    sk.add_argument("--comments", required=True, help="comments.json 路径")
    sk.add_argument("--output", required=True, help="输出回复草稿路径（.md）")
    sk.add_argument("--language", choices=("en", "zh"), default="en", help="回复语言（默认 en；中文期刊用 zh）")
    sk.add_argument("--title", default="", help="论文标题（可选）")
    sk.set_defaults(func=cmd_skeleton)

    ck = sub.add_parser("check", help="检查回复覆盖、处置类别、修改说明/日志一致性、语气与字数")
    ck.add_argument("--comments", required=True, help="已回填 disposition 的 comments.json")
    ck.add_argument("--response", required=True, help="rebuttal/response letter Markdown 路径")
    ck.add_argument("--log", help="可选：修改日志 Markdown/CSV 路径（含意见编号即可被核对）")
    ck.add_argument("--venue-limit", type=int, help="可选：venue 字数上限（近似计数：CJK 字符 + 英文词）")
    ck.add_argument("--json", action="store_true", help="输出 JSON 结果")
    ck.add_argument("--strict", action="store_true", help="把 warning 也视为未通过")
    ck.set_defaults(func=cmd_check)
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
    except TrackerError as exc:
        print(f"rebuttal_tracker: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("rebuttal_tracker: 已中断", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"rebuttal_tracker: 文件读写错误: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(f"rebuttal_tracker: 运行错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

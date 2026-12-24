#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_report.py — result.json → 单文件 HTML / Markdown 精读报告（paper-reader v2）。

特点：
  - 零外部依赖（标准库），HTML 模板内联 CSS、无 CDN/JS，离线可开、可直接打印为 PDF；
  - 顶部目录只链接报告里真实存在的章节，不编造内容；
  - 所有事实字段渲染页码徽标；缺失页码显式标红提示，而不是留空；
  - 支持单篇 / 多篇对比、三档输出（摘要卡 / 关联点 / 精读）、审稿视角、证据核验摘要。

用法：
  python3 render_report.py result.json
  python3 render_report.py result.json --format md
  python3 render_report.py result.json --format all --out reports/self-instruct
  python3 render_report.py result.json --template assets/report-template.html --out report.html

PDF 说明：本技能不依赖浏览器/weasyprint。需要 PDF 时用系统浏览器打开生成的 HTML → 打印为 PDF。

退出码：0 成功；1 参数/文件/模板错误。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

SCRIPT_VERSION = "2.0.0"
DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "report-template.html"

SUMMARY_FIELDS: list[tuple[str, str]] = [
    ("research_question", "核心问题"),
    ("method", "方法框架"),
    ("dataset", "数据集"),
    ("key_results", "关键结果"),
    ("contributions", "核心贡献"),
    ("limitations", "局限性"),
]

CONNECTION_TYPES: dict[str, str] = {
    "methodology_reusable": "方法可复用",
    "baseline_reference": "基线参照",
    "gap_identified": "研究缺口",
    "data_overlap": "数据重叠",
    "novelty_related": "新颖性关联",
    "theory_extension": "理论延伸",
}

PEER_VERDICTS: dict[str, str] = {
    "strong_accept": "强接收（strong accept）",
    "accept": "接收（accept）",
    "weak_accept": "弱接收（weak accept）",
    "borderline": "边缘（borderline）",
    "weak_reject": "弱拒（weak reject）",
    "reject": "拒稿（reject）",
    "strong_reject": "强拒（strong reject）",
}


# ============================================================
# 基础工具
# ============================================================


def esc(x: Any) -> str:
    if x is None:
        return ""
    return html.escape(str(x), quote=True)


def _dict(x: Any) -> dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _list(x: Any) -> list[Any]:
    return x if isinstance(x, list) else []


def _prov_text(loc: Any, paginated: bool = True) -> str:
    """把 provenance 位置转成文本，如 （p.3 · 4.1 Data）。"""
    if not isinstance(loc, dict) or not loc:
        return ""
    raw_pages: list[Any] = []
    for key in ("aggregate_pages", "pages"):
        v = loc.get(key)
        if isinstance(v, list):
            raw_pages.extend(v)
    if loc.get("page") is not None:
        raw_pages.append(loc["page"])
    pages: list[Any] = []
    for p in raw_pages:
        if p is not None and p not in pages:
            pages.append(p)
    section = loc.get("section")
    parts: list[str] = []
    if pages:
        parts.append("p." + ", p.".join(str(p) for p in pages))
    elif not paginated:
        parts.append("未分页")
    if section:
        parts.append(str(section))
    if not parts:
        return ""
    return "（" + " · ".join(parts) + "）"


def prov_badge(loc: Any, paginated: bool = True, missing: bool = False) -> str:
    text = _prov_text(loc, paginated)
    if text:
        return f'<span class="prov">{esc(text)}</span>'
    if missing and paginated:
        return '<span class="prov prov-missing">未标页码</span>'
    return ""


def _md_prov(loc: Any, paginated: bool = True, missing: bool = False) -> str:
    text = _prov_text(loc, paginated)
    if text:
        return f" {text}"
    if missing and paginated:
        return " （未标页码）"
    return ""


def _paginated(paper: dict[str, Any]) -> bool:
    return bool(paper.get("paginated", True))


# ============================================================
# HTML：单篇论文
# ============================================================


def render_summary_card(paper: dict[str, Any]) -> str:
    sc = _dict(paper.get("summary_card"))
    pmap = _dict(sc.get("provenance_map"))
    paginated = _paginated(paper)
    rows: list[str] = []

    for key, label in SUMMARY_FIELDS:
        value = sc.get(key)
        if value is None or value == "" or value == []:
            continue
        loc = pmap.get(key)
        if isinstance(value, list):
            lis: list[str] = []
            for i, item in enumerate(value):
                if isinstance(loc, list):
                    item_loc: Any = loc[i] if i < len(loc) else {}
                elif isinstance(loc, dict) and key == "key_results" and (
                    loc.get("page") is not None or loc.get("aggregate_pages")
                ):
                    item_loc = loc
                else:
                    item_loc = {}
                badge = prov_badge(item_loc, paginated, missing=(key == "key_results"))
                lis.append(f"<li><span>{esc(item)}</span>{badge}</li>")
            value_html = f"<ul class='kv-list'>{''.join(lis)}</ul>"
            if key != "key_results":
                value_html += prov_badge(loc if isinstance(loc, dict) else {}, paginated, missing=False)
        else:
            badge = prov_badge(loc if isinstance(loc, dict) else {}, paginated, missing=True)
            value_html = f"<span>{esc(value)}</span>{badge}"
        rows.append(
            f'<div class="field"><div class="label">{esc(label)}</div><div class="value">{value_html}</div></div>'
        )

    formula = sc.get("method_formula")
    if formula:
        loc = _dict(pmap.get("method_formula"))
        rows.append(
            '<div class="field"><div class="label">方法公式</div>'
            f'<div class="value"><pre class="formula-box">{esc(formula)}</pre>'
            f'{prov_badge(loc, paginated, missing=True)}</div></div>'
        )

    body = "".join(rows)
    one_line = sc.get("one_line_plain")
    if one_line:
        loc = _dict(pmap.get("one_line_plain"))
        body += (
            f'<div class="one-line"><span class="label">一句话</span>'
            f'<span class="text">{esc(one_line)}</span>{prov_badge(loc, paginated, missing=False)}</div>'
        )
    if not body:
        body = '<div class="note">未提供摘要卡。</div>'
    return _section("摘要卡", body, "sec-summary", extra_class="summary-section")


def render_recommended_questions(paper: dict[str, Any]) -> str:
    rq = _list(paper.get("recommended_questions"))
    if not rq:
        return ""
    lis: list[str] = []
    for item in rq:
        if not isinstance(item, dict):
            continue
        q = item.get("q") or item.get("question") or ""
        why = item.get("why") or ""
        if not q:
            continue
        lis.append(
            f'<li><span class="q">{esc(q)}</span>'
            + (f'<span class="why">为什么问：{esc(why)}</span>' if why else "")
            + "</li>"
        )
    if not lis:
        return ""
    return _section("推荐追问", f'<ol class="questions">{"".join(lis)}</ol>', "sec-questions")


def render_connection_points(paper: dict[str, Any]) -> str:
    cps = _list(paper.get("connection_points"))
    if not cps:
        return ""
    cards: list[str] = []
    for cp in cps:
        if not isinstance(cp, dict):
            continue
        raw_type = str(cp.get("type") or "")
        type_label = CONNECTION_TYPES.get(raw_type, raw_type or "关联")
        pages = _list(cp.get("evidence_pages"))
        pages_str = ", ".join(f"p.{p}" for p in pages) if pages else "未标注证据页"
        score = cp.get("relevance_score")
        try:
            score_str = f"{float(score):.2f}" if score is not None else "—"
        except (TypeError, ValueError):
            score_str = str(score)
        evidence_cls = "evidence" if pages else "evidence prov-missing-plain"
        cards.append(
            '<div class="cp-card">'
            f'<div class="cp-meta"><span class="tag">{esc(type_label)}</span>'
            f'<span class="tag code">{esc(raw_type)}</span>'
            f'<span class="score">relevance {esc(score_str)}</span></div>'
            f'<div class="insight">{esc(cp.get("insight"))}</div>'
            f'<div class="{evidence_cls}">证据页：{esc(pages_str)}</div>'
            "</div>"
        )
    if not cards:
        return ""
    return _section("与你研究方向的关联点", f'<div class="cp-grid">{"".join(cards)}</div>', "sec-connections")


def render_deep_dive(paper: dict[str, Any]) -> str:
    dd = _list(paper.get("deep_dive_answers"))
    if not dd:
        return ""
    paginated = _paginated(paper)
    blocks: list[str] = []
    for item in dd:
        if not isinstance(item, dict):
            continue
        q = item.get("question") or item.get("q") or ""
        a = item.get("answer") or ""
        excerpts = _list(item.get("original_excerpts"))
        exc_html = ""
        for ex in excerpts:
            if not isinstance(ex, dict):
                continue
            page = ex.get("page")
            section = ex.get("section") or ""
            cite_parts = []
            if page is not None:
                cite_parts.append(f"p.{page}")
            elif not paginated:
                cite_parts.append("未分页")
            if section:
                cite_parts.append(str(section))
            cite = " · ".join(cite_parts) if cite_parts else "未标出处"
            exc_html += (
                f'<div class="excerpt">{esc(ex.get("text"))}'
                f'<span class="cite">— {esc(cite)}</span></div>'
            )
        if not exc_html:
            exc_html = '<div class="note">没有可引用的原文片段（若原文未提及该问题，这是预期结果，不要补造引用）。</div>'

        ca = _dict(item.get("critical_analysis"))
        ca_html = ""
        for key, label, cls in [
            ("agree_with", "同意 / 认可", "agree"),
            ("question", "质疑 / 追问", "question"),
            ("complement", "对你方向的补充", "complement"),
        ]:
            items = [x for x in _list(ca.get(key)) if x not in (None, "")]
            if items:
                lis = "".join(f"<li>{esc(x)}</li>" for x in items)
                ca_html += f'<div class="ca-col {cls}"><h4>{label}</h4><ul>{lis}</ul></div>'
        ca_block = f'<div class="ca-grid">{ca_html}</div>' if ca_html else ""

        blocks.append(
            '<div class="dd-block">'
            f'<p class="dd-q">Q：{esc(q)}</p>'
            f'<p class="dd-answer">{esc(a)}</p>'
            f'<div class="excerpts"><h3>原文片段</h3>{exc_html}</div>'
            f"{ca_block}</div>"
        )
    if not blocks:
        return ""
    return _section("精读回答", "".join(blocks), "sec-deepdive")


def render_peer_review(paper: dict[str, Any]) -> str:
    pr = _dict(paper.get("peer_review"))
    if not pr:
        return ""
    verdict_raw = str(pr.get("verdict") or "")
    verdict = PEER_VERDICTS.get(verdict_raw, verdict_raw or "—")
    parts: list[str] = []
    head = f'<div><b>审稿判决：</b><span class="peer-verdict">{esc(verdict)}</span>'
    if pr.get("one_line"):
        head += f' — {esc(pr.get("one_line"))}'
    parts.append(head + "</div>")
    dims = _list(pr.get("dimensions"))
    if dims:
        dim_html = ""
        for d in dims:
            if not isinstance(d, dict):
                continue
            score = d.get("score")
            score_str = f"{esc(score)} / 5" if score is not None else ""
            dim_html += (
                '<div class="peer-dim">'
                f'<div><b>{esc(d.get("dimension"))}</b><div class="peer-score">{score_str}</div></div>'
                f'<div>{esc(d.get("comment"))}</div></div>'
            )
        parts.append(f'<div class="peer-dims">{dim_html}</div>')
    for key, label in [("major_concerns", "主要顾虑"), ("questions_to_authors", "给作者的问题")]:
        items = [x for x in _list(pr.get(key)) if x not in (None, "")]
        if items:
            lis = "".join(f"<li>{esc(x)}</li>" for x in items)
            parts.append(f'<div class="synth-section"><b>{label}</b><ul>{lis}</ul></div>')
    return _section("审稿视角", f'<div class="peer-box">{"".join(parts)}</div>', "sec-peer")


def render_references_html(paper: dict[str, Any]) -> str:
    refs = _list(paper.get("references"))
    meta = _dict(paper.get("references_meta"))
    notes = _list(meta.get("extraction_notes"))
    if not refs and not notes:
        return ""
    body_parts: list[str] = []
    if notes:
        note_html = "".join(f"<li>{esc(n)}</li>" for n in notes)
        body_parts.append(f'<ul class="refs-note">{note_html}</ul>')
    if refs:
        items: list[str] = []
        for r in refs:
            if not isinstance(r, dict):
                continue
            bits = ""
            if r.get("page") is not None:
                bits += f'<span class="prov">p.{esc(r.get("page"))}</span>'
            if r.get("year") is not None:
                bits += f'<span class="ref-year">{esc(r.get("year"))}</span>'
            items.append(f'<li><b>[{esc(r.get("idx") or "?")}]</b> {esc(r.get("raw"))} {bits}</li>')
        body_parts.append(f'<ul class="refs-list">{"".join(items)}</ul>')
    else:
        body_parts.append('<div class="note">未抽取到 references。</div>')
    body = "".join(body_parts)
    return (
        '<details class="collapsible"><summary>参考文献（References）'
        f'<span class="ref-year">启发式抽取 · 共 {len(refs)} 条 · 仅作定位线索</span></summary>{body}</details>'
    )


def _section(title: str, body: str, anchor: str, extra_class: str = "") -> str:
    cls = "section" + (f" {extra_class}" if extra_class else "")
    return f'<section class="{cls}" id="{anchor}"><h2>{esc(title)}</h2>{body}</section>'


def render_paper_block(paper: dict[str, Any], paper_idx: int = 0) -> str:
    label = paper.get("label") or ""
    title = paper.get("title") or "（未提供标题）"
    paginated = _paginated(paper)
    meta_parts: list[str] = []
    authors = paper.get("authors") or []
    if authors:
        meta_parts.append(f'<span>作者：{esc(", ".join(str(a) for a in authors[:12]))}</span>')
    if paper.get("year"):
        meta_parts.append(f'<span>年份：{esc(paper.get("year"))}</span>')
    if paper.get("venue"):
        meta_parts.append(f'<span>发表于：{esc(paper.get("venue"))}</span>')
    if paginated:
        meta_parts.append(f'<span>共 {esc(paper.get("total_pages", "?"))} 页</span>')
    else:
        meta_parts.append("<span>未分页输入（粘贴文本 / DOCX）</span>")
    if paper.get("source_path"):
        meta_parts.append(f'<span>来源：{esc(paper.get("source_path"))}</span>')

    sections_html = "".join(
        [
            render_summary_card(paper),
            render_recommended_questions(paper),
            render_connection_points(paper),
            render_deep_dive(paper),
            render_peer_review(paper),
            render_references_html(paper),
        ]
    )
    label_html = f'<span class="paper-label">{esc(label)}</span>' if label else ""
    return (
        f'<article class="paper" id="paper-{paper_idx}">'
        f'<div class="paper-hero">{label_html}<h2>{esc(title)}</h2></div>'
        + (f'<div class="paper-meta">{"".join(meta_parts)}</div>' if meta_parts else "")
        + sections_html
        + "</article>"
    )


# ============================================================
# HTML：多篇对比
# ============================================================


DIMENSION_LABELS: dict[str, str] = {
    "research_question": "研究问题",
    "problem": "研究问题",
    "method": "方法",
    "architecture": "架构",
    "training": "训练方式",
    "data": "数据",
    "dataset": "数据集",
    "evaluation": "评测",
    "results": "结果",
    "performance": "性能",
    "baselines": "基线",
    "contributions": "贡献",
    "limitations": "局限",
    "reproducibility": "可复现性",
    "cost": "成本/效率",
    "setting": "实验设定",
}


def render_synthesis_block_html(synth: Any) -> str:
    if not isinstance(synth, dict) or not synth:
        return ""
    parts: list[str] = []
    lineage = str(synth.get("research_lineage") or "").strip()
    if lineage:
        parts.append(f'<div class="synth-section"><b>研究脉络：</b>{esc(lineage)}</div>')
    evolution = _list(synth.get("method_evolution"))
    if evolution:
        items: list[str] = []
        for stage in evolution:
            if not isinstance(stage, dict):
                continue
            label = esc(stage.get("label") or "")
            year = stage.get("year")
            year_str = f" · {esc(year)}" if year is not None else ""
            items.append(
                "<li>"
                f'<span class="synth-stage-head"><b>[{label}] {esc(stage.get("stage") or "")}</b>{year_str}</span>'
                f'<div class="synth-key-move">{esc(stage.get("key_move") or "")}</div>'
                f'<div class="synth-rationale">动机：{esc(stage.get("rationale") or "")}</div>'
                "</li>"
            )
        if items:
            parts.append(f'<div class="synth-section"><b>方法演进</b><ol class="synth-evolution">{"".join(items)}</ol></div>')
    disagreements = _list(synth.get("key_disagreements"))
    if disagreements:
        items = []
        for d in disagreements:
            if not isinstance(d, dict):
                continue
            topic = esc(d.get("topic") or "")
            positions = _dict(d.get("positions"))
            ev_pages = _dict(d.get("evidence_pages"))
            pos_lines: list[str] = []
            for lbl, pos in positions.items():
                page = ev_pages.get(lbl)
                page_str = f'<span class="prov">p.{esc(page)}</span>' if page is not None else ""
                pos_lines.append(f"<li><b>[{esc(lbl)}]</b> {esc(pos)}{page_str}</li>")
            items.append(f'<div class="synth-disagreement"><div class="synth-topic"><b>· {topic}</b></div><ul>{"".join(pos_lines)}</ul></div>')
        if items:
            parts.append(f'<div class="synth-section"><b>关键分歧</b>{"".join(items)}</div>')
    consensus = [x for x in _list(synth.get("consensus")) if x not in (None, "")]
    if consensus:
        lis = "".join(f"<li>{esc(c)}</li>" for c in consensus)
        parts.append(f'<div class="synth-section"><b>共识</b><ul>{lis}</ul></div>')
    open_qs = [x for x in _list(synth.get("open_questions")) if x not in (None, "")]
    if open_qs:
        lis = "".join(f"<li>{esc(q)}</li>" for q in open_qs)
        parts.append(f'<div class="synth-section"><b>未解之谜</b><ul>{lis}</ul></div>')
    if not parts:
        return ""
    return f'<div class="synth-block">{"".join(parts)}</div>'


def render_comparison(comp: dict[str, Any], papers: list[dict[str, Any]]) -> str:
    if not comp:
        return ""
    labels = [str(x) for x in _list(comp.get("papers_labels"))] or [str(p.get("label") or f"paper-{i+1}") for i, p in enumerate(papers)]
    paper_by_label: dict[str, dict[str, Any]] = {}
    for i, p in enumerate(papers):
        paper_by_label[str(p.get("label") or f"paper-{i+1}")] = p
    for i, lbl in enumerate(labels):
        if lbl not in paper_by_label and i < len(papers):
            paper_by_label[lbl] = papers[i]

    def _pag(label: str) -> bool:
        return _paginated(paper_by_label.get(label, {}))

    table = _list(comp.get("table"))
    thead = "<thead><tr><th>维度</th>" + "".join(f"<th>{esc(l)}</th>" for l in labels) + "</tr></thead>"
    rows_html: list[str] = []
    for row in table:
        if not isinstance(row, dict):
            continue
        dim = row.get("dimension")
        dim_label = DIMENSION_LABELS.get(str(dim), str(dim or ""))
        rows_data = _dict(row.get("rows"))
        cells: list[str] = []
        for l in labels:
            cell = _dict(rows_data.get(l))
            content = cell.get("content")
            content_html = esc(content) if content not in (None, "") else "—"
            if cell.get("removed"):
                content_html = '<span class="prov prov-missing">已移除</span>'
            prov = cell.get("provenance")
            badge = prov_badge(prov, _pag(l), missing=False)
            if content not in (None, "", "—", "-") and not prov and not cell.get("removed"):
                badge = prov_badge({}, _pag(l), missing=True)
            cells.append(f"<td>{content_html}{badge}</td>")
        rows_html.append(f"<tr><th>{esc(dim_label)}</th>{''.join(cells)}</tr>")
    table_html = (
        f'<div class="comp-wrap"><table class="comp-table">{thead}<tbody>{"".join(rows_html)}</tbody></table></div>'
        if rows_html
        else '<div class="note">未提供对比表。</div>'
    )

    parts: list[str] = ['<div class="section-inner">' + table_html]

    narrative_raw = comp.get("differences_narrative")
    narrative_html = ""
    if isinstance(narrative_raw, str) and narrative_raw.strip():
        for para in [p.strip() for p in narrative_raw.split("\n\n") if p.strip()]:
            narrative_html += f'<div class="narrative-theme"><div>{esc(para)}</div></div>'
    elif isinstance(narrative_raw, list):
        for t in narrative_raw:
            if not isinstance(t, dict):
                if str(t).strip():
                    narrative_html += f'<div class="narrative-theme"><div>{esc(str(t))}</div></div>'
                continue
            cites = _dict(t.get("cite"))
            cite_str = "；".join(
                f"{esc(k)}: " + ", ".join(f"p.{esc(p)}" for p in _list(v))
                for k, v in cites.items()
            )
            narrative_html += (
                f'<div class="narrative-theme"><span class="theme-name">{esc(t.get("theme"))}</span>'
                f'<span>{esc(t.get("summary"))}</span>'
                + (f'<div class="narrative-cite">{cite_str}</div>' if cite_str else "")
                + "</div>"
            )
    if narrative_html:
        parts.append(f'<div class="results-block"><h3>差异叙述</h3>{narrative_html}</div>')

    synth_html = render_synthesis_block_html(comp.get("synthesis_block"))
    if synth_html:
        parts.append(f'<div class="results-block"><h3>研究脉络与共识</h3>{synth_html}</div>')

    cpa = _dict(comp.get("cross_paper_answer"))
    if cpa:
        cpa_html = f'<p><b>问题：</b>{esc(cpa.get("question"))}</p><p>{esc(cpa.get("answer"))}</p>'
        for lbl, evs in _dict(cpa.get("per_paper_evidence")).items():
            for ex in _list(evs):
                if not isinstance(ex, dict):
                    continue
                page = ex.get("page")
                section = ex.get("section") or ""
                cite_parts = []
                if page is not None:
                    cite_parts.append(f"p.{page}")
                if section:
                    cite_parts.append(str(section))
                cite = " · ".join(cite_parts) if cite_parts else "未标出处"
                cpa_html += (
                    f'<div class="excerpt">{esc(ex.get("excerpt") or ex.get("text"))}'
                    f'<span class="cite">— [{esc(lbl)}] {esc(cite)}</span></div>'
                )
        parts.append(f'<div class="results-block"><h3>跨论文综合回答</h3>{cpa_html}</div>')

    kt = [x for x in _list(comp.get("key_takeaways_for_user_direction")) if x not in (None, "")]
    if kt:
        lis = "".join(f"<li>{esc(x)}</li>" for x in kt)
        parts.append(f'<div class="results-block"><h3>对你研究方向的启示</h3><ul>{lis}</ul></div>')

    parts.append("</div>")
    return (
        '<section class="comparison-block" id="sec-comparison">'
        '<div class="paper-hero"><h2>多篇对比</h2></div>'
        f'<div class="section">{"".join(parts)}</div>'
        "</section>"
    )


# ============================================================
# HTML：置信度降级 / Provenance 摘要 / 警告 / 整篇
# ============================================================


def _degraded_obj(result: dict[str, Any]) -> dict[str, Any]:
    meta = _dict(result.get("meta"))
    cd = _dict(meta.get("confidence_degraded"))
    if not cd:
        cd = _dict(_dict(result.get("provenance_summary")).get("confidence_degraded"))
    return cd


def render_degraded_banner_html(result: dict[str, Any]) -> str:
    cd = _degraded_obj(result)
    if not cd.get("is_degraded"):
        return ""
    reason = str(cd.get("reason") or "unknown")
    reason_label = {
        "claims_removed": "强校验失败条目已移除",
        "page_evidence_insufficient": "页码证据不足",
        "failed_count_exceeds": "多条 claim 无法定位原文",
    }.get(reason, reason)
    stats = _dict(cd.get("stats"))
    advice = cd.get("advice_zh") or "请对照原文核对关键结论后再引用。"
    pgr = cd.get("page_grounded_ratio")
    ratio_part = f"{pgr:.0%}" if isinstance(pgr, (int, float)) else "—"
    stats_part = (
        f"high={stats.get('high', 0)} · medium={stats.get('medium', 0)} · "
        f"low={stats.get('low', 0)} · failed={stats.get('failed', 0)} · 计分 {stats.get('total', 0)} 条"
    )
    return (
        '<div class="degraded-banner" role="alert">'
        f'<div class="degraded-head"><span class="degraded-icon">!</span>'
        f'<span>置信度降级 · {esc(reason_label)}</span></div>'
        f'<div class="degraded-stats">页码证据覆盖 <b>{esc(ratio_part)}</b>（{esc(stats_part)}）</div>'
        f'<div class="degraded-advice">{esc(advice)}</div>'
        "</div>"
    )


def render_tldr_html(result: dict[str, Any]) -> str:
    tldr = str(result.get("tldr") or "").strip()
    if not tldr:
        papers = _list(result.get("papers"))
        if papers and not result.get("comparison"):
            tldr = str(_dict(_dict(papers[0]).get("summary_card")).get("one_line_plain") or "").strip()
    if not tldr:
        return ""
    return (
        '<div class="tldr-banner"><span class="tldr-label">TL;DR</span>'
        f'<span class="tldr-text">{esc(tldr)}</span></div>'
    )


def render_provenance_summary_html(result: dict[str, Any]) -> str:
    ps = _dict(result.get("provenance_summary"))
    if not ps:
        return ""
    total = int(ps.get("total_claims") or 0)
    scored = int(ps.get("scored_claims") if ps.get("scored_claims") is not None else total)
    ng = _dict(ps.get("ngram_match"))
    high = int(ng.get("high_confidence") or 0)
    medium = int(ng.get("medium_confidence") or 0)
    low = int(ng.get("low_confidence") or 0)
    failed = int(ng.get("failed") or 0)
    required = int(ps.get("page_required") or 0)
    grounded = int(ps.get("page_grounded") or 0)
    mismatch = int(ps.get("page_mismatch") or 0)
    missing = int(ps.get("page_missing") or 0)
    invalid = int(ps.get("page_invalid") or 0)
    unknown = int(ps.get("page_unknown") or 0)
    removed = int(ps.get("removed_claims") or 0)
    flagged = int(ps.get("flagged_for_review") or 0)
    with_page = int(ps.get("with_page_citation") or 0)
    ratio = (grounded / required) if required > 0 else None

    if removed > 0:
        status_cls, overall, status_label = "warn", "部分 claim 未通过页码核验并已移除；引用前请回原文核对。", "需留意"
    elif required > 0 and ratio is not None and ratio < 0.6:
        status_cls, overall, status_label = "warn", "页码证据覆盖不足；关键结论务必翻原文核对。", "需留意"
    elif flagged > 0 or mismatch > 0:
        status_cls, overall, status_label = "warn", "主体有据，少量 claim 仍需人工核对。", "需留意"
    elif required == 0:
        status_cls, overall, status_label = ("warn" if failed else "ok"), "未分页输入：仅做全文文本核对，无法做页码级验证。", ("需留意" if failed else "通过")
    else:
        status_cls, overall, status_label = "ok", "页码证据充分，未发现高风险 claim。", "通过"

    cards: list[str] = []
    if required > 0:
        cards.append(
            f'<div class="prov-card {"ok" if ratio is not None and ratio >= 0.6 else "warn"}">'
            f'<div class="num">{grounded}/{required}</div><div class="lab">页码已核对</div>'
            '<div class="help">所标页码找到原文文本或数字/专名锚点</div></div>'
        )
    else:
        cards.append(
            '<div class="prov-card"><div class="num">—</div><div class="lab">未分页输入</div>'
            '<div class="help">粘贴文本 / DOCX 无页码，仅核对全文文本</div></div>'
        )
    cards.append(
        f'<div class="prov-card {"ok" if high else ""}"><div class="num">{high}</div>'
        '<div class="lab">原句强匹配</div><div class="help">5-gram 命中且数字/专名一致</div></div>'
    )
    cards.append(
        f'<div class="prov-card {"warn" if (medium + low) else ""}"><div class="num">{medium + low}</div>'
        '<div class="lab">锚点 / 部分匹配</div><div class="help">数字、专名定位到页或措辞非逐字</div></div>'
    )
    cards.append(
        f'<div class="prov-card {"warn" if flagged else "ok"}"><div class="num">{flagged}</div>'
        '<div class="lab">待人工核对</div><div class="help">中/高风险但未自动删除，多为中文改写或仅锚点</div></div>'
    )
    cards.append(
        f'<div class="prov-card {"danger" if removed else "ok"}"><div class="num">{removed}</div>'
        '<div class="lab">已自动移除</div><div class="help">strong claim 在原文找不到依据</div></div>'
    )
    detail_parts = [
        f"共 <b>{total}</b> 条 claim（计分 {scored} 条，弱校验 {total - scored} 条）",
        f"带页码引用 {with_page}/{total}",
    ]
    if required > 0:
        detail_parts.append(
            f"错页 {mismatch} · 缺页码 {missing} · 页码越界 {invalid} · 无法确认 {unknown}"
        )
    detail = " · ".join(detail_parts)

    advice_bits: list[str] = []
    if removed > 0:
        advice_bits.append(
            "已移除的条目不再出现在正文；请在 provenance-audit.json 的 removed_claims 查看原因与位置，回原文核对后补齐正确页码/原文，再重跑 verify_provenance.py --in-place。"
        )
    if mismatch > 0:
        advice_bits.append("错页 claim 在原文实际出现的页码见 audit JSON 中对应 claim 的 found_pages；改正页码后重跑核验。")
    if failed > 0:
        advice_bits.append(f"{failed} 条 claim 文本无法在原文定位，优先回原文重写这些结论。")
    if flagged > 0:
        advice_bits.append(f"{flagged} 条 claim 待人工核对（risk 中/高但未删除），见 audit JSON 的 flagged_for_user_review；引用前先看这些条目。")
    if not advice_bits:
        advice_bits.append("自动核验未发现需要处理的条目；引用关键数字前仍建议抽核原文。")
    advice_html = "".join(f"<li>{esc(a)}</li>" for a in advice_bits)

    body = (
        f'<div class="prov-overall">{esc(overall)}</div>'
        f'<div class="prov-grid">{"".join(cards)}</div>'
        f'<div class="prov-detail">{detail}</div>'
        f'<div class="prov-advice"><b>下一步：</b><ul>{advice_html}</ul></div>'
    )
    return (
        '<section class="section prov-section" id="sec-provenance">'
        f'<h2>证据核验摘要 <span class="badge {"teal" if status_cls == "ok" else "warn"}">{esc(status_label)}</span></h2>'
        f"{body}</section>"
    )


def render_warnings(warnings: Any) -> str:
    items = [w for w in _list(warnings) if isinstance(w, dict)]
    if not items:
        return ""
    boxes: list[str] = []
    for w in items:
        level = str(w.get("level") or "info").lower()
        css = {"error": "error", "warning": "warning"}.get(level, "info")
        extra = ""
        if w.get("paper_label"):
            extra += f" · 论文 {esc(w.get('paper_label'))}"
        if w.get("affected_field"):
            extra += f" · 字段 {esc(w.get('affected_field'))}"
        boxes.append(
            f'<div class="warn-box {css}"><b>[{esc(level.upper())}] {esc(w.get("code") or "")}</b> — '
            f'{esc(w.get("message") or "")}{extra}</div>'
        )
    return (
        '<section class="warnings-block" id="sec-warnings">'
        '<div class="section"><h2>警告 / 提示</h2>' + "".join(boxes) + "</div></section>"
    )


def render(result: dict[str, Any], template: str) -> str:
    meta = _dict(result.get("meta"))
    papers = [p for p in _list(result.get("papers")) if isinstance(p, dict)]
    comparison = _dict(result.get("comparison"))
    warnings = result.get("warnings")
    prov_summary = _dict(result.get("provenance_summary"))
    depth_used = [str(x) for x in _list(meta.get("depth_used"))] or ["skim"]

    is_compare = bool(comparison) or len(papers) > 1
    title_zh = "论文对比阅读报告" if is_compare else "论文精读报告"
    if is_compare:
        names = [str(p.get("title") or p.get("label") or f"paper-{i+1}") for i, p in enumerate(papers)]
        subtitle = " vs ".join(names)[:240]
    else:
        subtitle = str(papers[0].get("title") or "") if papers else ""
    page_title = title_zh + (f" · {subtitle[:80]}" if subtitle else "")

    toc: list[tuple[str, str]] = []
    for i, p in enumerate(papers):
        name = str(p.get("label") or p.get("title") or f"论文 {i+1}")[:26]
        toc.append((f"paper-{i}", name))
    if comparison:
        toc.append(("sec-comparison", "多篇对比"))
    if prov_summary:
        toc.append(("sec-provenance", "证据核验"))
    if warnings:
        toc.append(("sec-warnings", "警告/提示"))
    toc_html = "".join(f'<a href="#{a}">{esc(label)}</a>' for a, label in toc)

    badges = [
        f'<span class="badge">模式：{esc(meta.get("mode") or ("compare" if is_compare else "single"))}</span>',
        f'<span class="badge teal">深度：{esc(" / ".join(depth_used))}</span>',
        f'<span class="badge plain">{len(papers)} 篇</span>',
        '<span class="badge plain">页码级 Provenance</span>',
    ]
    meta_parts: list[str] = []
    if meta.get("generated_at"):
        meta_parts.append(f'<span>生成时间：{esc(meta.get("generated_at"))}</span>')
    meta_parts.append(f'<span>语言：{esc(meta.get("language") or "zh")}</span>')
    meta_parts.append('<span>核对方式：全文 n-gram + 所标页码 + 数字/专名锚点</span>')
    meta_parts.append(f'<span>paper-reader v{esc(meta.get("skill_version") or SCRIPT_VERSION)}</span>')

    content_blocks: list[str] = [render_paper_block(p, i) for i, p in enumerate(papers)]
    if comparison:
        content_blocks.append(render_comparison(comparison, papers))

    mapping = {
        "TITLE": esc(page_title),
        "TITLE_ZH": esc(title_zh),
        "TITLE_EN": esc(subtitle),
        "TOC_LINKS": toc_html,
        "HERO_BADGES": "".join(badges),
        "HERO_META": "".join(meta_parts),
        "DEGRADED_BANNER": render_degraded_banner_html(result),
        "TLDR_BLOCK": render_tldr_html(result),
        "PROV_SUMMARY_BLOCK": render_provenance_summary_html(result),
        "CONTENT": "\n".join(content_blocks),
        "WARNINGS_BLOCK": render_warnings(warnings),
        "GENERATED_AT": esc(meta.get("generated_at") or "—"),
        "SKILL_VERSION": esc(meta.get("skill_version") or SCRIPT_VERSION),
    }
    out = template
    for k, v in mapping.items():
        out = out.replace("{{" + k + "}}", v)
    return out


# ============================================================
# Markdown 渲染
# ============================================================


def _md_paper(paper: dict[str, Any]) -> str:
    label = paper.get("label") or ""
    title = paper.get("title") or "（未提供标题）"
    paginated = _paginated(paper)
    out: list[str] = []
    out.append(f"## [{label}] {title}" if label else f"## {title}")
    out.append("")
    bits: list[str] = []
    if paper.get("authors"):
        bits.append("**作者** " + ", ".join(str(a) for a in (paper.get("authors") or [])[:12]))
    if paper.get("year"):
        bits.append(f"**年份** {paper.get('year')}")
    if paper.get("venue"):
        bits.append(f"**发表于** {paper.get('venue')}")
    if paginated:
        bits.append(f"**共 {paper.get('total_pages', '?')} 页**")
    else:
        bits.append("**未分页输入（粘贴文本 / DOCX）**")
    out.append(" · ".join(bits))
    out.append("")

    sc = _dict(paper.get("summary_card"))
    pmap = _dict(sc.get("provenance_map"))
    out.append("### 摘要卡")
    out.append("")
    for key, label_zh in SUMMARY_FIELDS:
        value = sc.get(key)
        if value is None or value == "" or value == []:
            continue
        loc = pmap.get(key)
        if isinstance(value, list):
            out.append(f"**{label_zh}**：")
            for i, item in enumerate(value):
                if isinstance(loc, list):
                    item_loc: Any = loc[i] if i < len(loc) else {}
                elif isinstance(loc, dict) and key == "key_results" and (loc.get("page") is not None or loc.get("aggregate_pages")):
                    item_loc = loc
                else:
                    item_loc = {}
                out.append(f"- {item}{_md_prov(item_loc, paginated, missing=(key == 'key_results'))}")
            out.append("")
        else:
            out.append(f"**{label_zh}**：{value}{_md_prov(loc if isinstance(loc, dict) else {}, paginated, missing=True)}")
            out.append("")
    if sc.get("method_formula"):
        out.append("**方法公式**：")
        out.append("")
        out.append("```text")
        out.append(str(sc.get("method_formula")))
        out.append("```")
        out.append(_md_prov(_dict(pmap.get("method_formula")), paginated, missing=True).strip())
        out.append("")
    if sc.get("one_line_plain"):
        out.append(f"> **一句话** — {sc.get('one_line_plain')}{_md_prov(_dict(pmap.get('one_line_plain')), paginated)}")
        out.append("")

    rq = [x for x in _list(paper.get("recommended_questions")) if isinstance(x, dict)]
    if rq:
        out.append("### 推荐追问")
        out.append("")
        for item in rq:
            q = item.get("q") or item.get("question") or ""
            why = item.get("why") or ""
            if q:
                out.append(f"- **{q}**" + (f" — _{why}_" if why else ""))
        out.append("")

    cps = [x for x in _list(paper.get("connection_points")) if isinstance(x, dict)]
    if cps:
        out.append("### 与你研究方向的关联点")
        out.append("")
        for cp in cps:
            raw_type = str(cp.get("type") or "")
            type_label = CONNECTION_TYPES.get(raw_type, raw_type or "关联")
            pages = _list(cp.get("evidence_pages"))
            pages_str = ", ".join(f"p.{p}" for p in pages) if pages else "未标注证据页"
            score = cp.get("relevance_score")
            try:
                score_str = f"{float(score):.2f}" if score is not None else "—"
            except (TypeError, ValueError):
                score_str = str(score)
            out.append(f"- **[{type_label} / {raw_type}]**（relevance {score_str}）{cp.get('insight')}")
            out.append(f"  - 证据页：{pages_str}")
        out.append("")

    dd = [x for x in _list(paper.get("deep_dive_answers")) if isinstance(x, dict)]
    if dd:
        out.append("### 精读回答")
        out.append("")
        for item in dd:
            out.append(f"#### Q：{item.get('question') or item.get('q') or ''}")
            out.append("")
            out.append(str(item.get("answer") or ""))
            out.append("")
            excerpts = [x for x in _list(item.get("original_excerpts")) if isinstance(x, dict)]
            if not excerpts:
                out.append("_没有可引用的原文片段（若原文未提及该问题，这是预期结果，不要补造引用）。_")
                out.append("")
            for ex in excerpts:
                page = ex.get("page")
                section = ex.get("section") or ""
                cite_parts = []
                if page is not None:
                    cite_parts.append(f"p.{page}")
                elif not paginated:
                    cite_parts.append("未分页")
                if section:
                    cite_parts.append(str(section))
                cite = " · ".join(cite_parts) if cite_parts else "未标出处"
                quoted = str(ex.get("text") or "").replace("\n", " ")
                out.append(f"> {quoted}")
                out.append(f"> — {cite}")
                out.append("")
            ca = _dict(item.get("critical_analysis"))
            for key, ca_label in [("agree_with", "同意 / 认可"), ("question", "质疑 / 追问"), ("complement", "对你方向的补充")]:
                vals = [x for x in _list(ca.get(key)) if x not in (None, "")]
                if vals:
                    out.append(f"**{ca_label}**：")
                    for v in vals:
                        out.append(f"- {v}")
                    out.append("")

    pr = _dict(paper.get("peer_review"))
    if pr:
        out.append("### 审稿视角")
        out.append("")
        verdict_raw = str(pr.get("verdict") or "")
        verdict = PEER_VERDICTS.get(verdict_raw, verdict_raw or "—")
        out.append(f"**审稿判决**：{verdict}" + (f" — {pr.get('one_line')}" if pr.get("one_line") else ""))
        out.append("")
        for d in _list(pr.get("dimensions")):
            if not isinstance(d, dict):
                continue
            score = d.get("score")
            score_str = f"（{score}/5）" if score is not None else ""
            out.append(f"- **{d.get('dimension')}**{score_str}：{d.get('comment')}")
        out.append("")
        for key, label in [("major_concerns", "主要顾虑"), ("questions_to_authors", "给作者的问题")]:
            vals = [x for x in _list(pr.get(key)) if x not in (None, "")]
            if vals:
                out.append(f"**{label}**：")
                for v in vals:
                    out.append(f"- {v}")
                out.append("")

    refs = [r for r in _list(paper.get("references")) if isinstance(r, dict)]
    refs_meta = _dict(paper.get("references_meta"))
    notes = _list(refs_meta.get("extraction_notes"))
    if refs or notes:
        out.append("### 参考文献（References）")
        out.append("")
        if notes:
            for n in notes:
                out.append(f"> {n}")
            out.append("")
        for r in refs:
            bits2 = []
            if r.get("page") is not None:
                bits2.append(f"p.{r.get('page')}")
            if r.get("year") is not None:
                bits2.append(str(r.get("year")))
            tail = f" _（{' · '.join(bits2)}）_" if bits2 else ""
            out.append(f"- **[{r.get('idx') or '?'}]** {r.get('raw')}{tail}")
        if refs:
            out.append("")

    out.append("---")
    out.append("")
    return "\n".join(out)


def _md_comparison(comp: dict[str, Any], papers: list[dict[str, Any]]) -> str:
    out: list[str] = ["## 多篇对比", ""]
    labels = [str(x) for x in _list(comp.get("papers_labels"))] or [str(p.get("label") or f"paper-{i+1}") for i, p in enumerate(papers)]
    paper_by_label: dict[str, dict[str, Any]] = {}
    for i, p in enumerate(papers):
        paper_by_label[str(p.get("label") or f"paper-{i+1}")] = p
    for i, lbl in enumerate(labels):
        if lbl not in paper_by_label and i < len(papers):
            paper_by_label[lbl] = papers[i]

    table = [r for r in _list(comp.get("table")) if isinstance(r, dict)]
    if table:
        out.append("| 维度 | " + " | ".join(labels) + " |")
        out.append("|---|" + "---|" * len(labels))
        for row in table:
            dim = row.get("dimension")
            dim_label = DIMENSION_LABELS.get(str(dim), str(dim or ""))
            rows_data = _dict(row.get("rows"))
            cells: list[str] = []
            for l in labels:
                cell = _dict(rows_data.get(l))
                content = cell.get("content")
                if cell.get("removed"):
                    content_text = "—（已移除）"
                elif content in (None, ""):
                    content_text = "—"
                else:
                    content_text = str(content).replace("|", "\\|").replace("\n", " ")
                paginated_l = _paginated(paper_by_label.get(l, {}))
                prov = _md_prov(cell.get("provenance"), paginated_l)
                if content not in (None, "", "—", "-") and not cell.get("provenance") and not cell.get("removed"):
                    prov = _md_prov({}, paginated_l, missing=True)
                cells.append(content_text + prov)
            out.append(f"| **{dim_label}** | " + " | ".join(cells) + " |")
        out.append("")

    narrative = comp.get("differences_narrative")
    if narrative:
        out.append("### 差异叙述")
        out.append("")
        if isinstance(narrative, str):
            out.append(narrative)
            out.append("")
        elif isinstance(narrative, list):
            for t in narrative:
                if isinstance(t, dict):
                    out.append(f"**{t.get('theme', '')}** — {t.get('summary', '')}")
                    cites = _dict(t.get("cite"))
                    if cites:
                        cite_str = "；".join(
                            f"{k}: " + ", ".join(f"p.{p}" for p in _list(v)) for k, v in cites.items()
                        )
                        out.append(f"  - _{cite_str}_")
                elif str(t).strip():
                    out.append(f"- {t}")
            out.append("")

    synth = _dict(comp.get("synthesis_block"))
    if synth:
        out.append("### 研究脉络与共识")
        out.append("")
        if synth.get("research_lineage"):
            out.append(f"**研究脉络**：{synth.get('research_lineage')}")
            out.append("")
        evolution = [x for x in _list(synth.get("method_evolution")) if isinstance(x, dict)]
        if evolution:
            out.append("**方法演进**：")
            out.append("")
            for i, stage in enumerate(evolution, 1):
                year = stage.get("year")
                out.append(f"{i}. **[{stage.get('label', '')}] {stage.get('stage', '')}**" + (f" · {year}" if year is not None else ""))
                out.append(f"   - {stage.get('key_move', '')}")
                out.append(f"   - 动机：{stage.get('rationale', '')}")
            out.append("")
        for d in _list(synth.get("key_disagreements")):
            if not isinstance(d, dict):
                continue
            out.append(f"- **{d.get('topic', '')}**")
            positions = _dict(d.get("positions"))
            ev_pages = _dict(d.get("evidence_pages"))
            for lbl, pos in positions.items():
                page = ev_pages.get(lbl)
                out.append(f"  - **[{lbl}]** {pos}" + (f" _(p.{page})_" if page is not None else ""))
        if _list(synth.get("key_disagreements")):
            out.append("")
        for key, label in [("consensus", "共识"), ("open_questions", "未解之谜")]:
            vals = [x for x in _list(synth.get(key)) if x not in (None, "")]
            if vals:
                out.append(f"**{label}**：")
                for v in vals:
                    out.append(f"- {v}")
                out.append("")

    cpa = _dict(comp.get("cross_paper_answer"))
    if cpa:
        out.append("### 跨论文综合回答")
        out.append("")
        out.append(f"**问题**：{cpa.get('question', '')}")
        out.append("")
        out.append(str(cpa.get("answer") or ""))
        out.append("")
        for lbl, evs in _dict(cpa.get("per_paper_evidence")).items():
            for ex in _list(evs):
                if not isinstance(ex, dict):
                    continue
                page = ex.get("page")
                section = ex.get("section") or ""
                cite_bits = []
                if page is not None:
                    cite_bits.append(f"p.{page}")
                if section:
                    cite_bits.append(str(section))
                cite = " · ".join(cite_bits) if cite_bits else "未标出处"
                out.append(f"> [{lbl}] {ex.get('excerpt') or ex.get('text')}")
                out.append(f"> — {cite}")
                out.append("")

    kt = [x for x in _list(comp.get("key_takeaways_for_user_direction")) if x not in (None, "")]
    if kt:
        out.append("### 对你研究方向的启示")
        out.append("")
        for x in kt:
            out.append(f"- {x}")
        out.append("")
    out.append("---")
    out.append("")
    return "\n".join(out)


def _md_provenance_summary(result: dict[str, Any]) -> str:
    ps = _dict(result.get("provenance_summary"))
    if not ps:
        return ""
    total = int(ps.get("total_claims") or 0)
    scored = int(ps.get("scored_claims") if ps.get("scored_claims") is not None else total)
    ng = _dict(ps.get("ngram_match"))
    high = int(ng.get("high_confidence") or 0)
    medium = int(ng.get("medium_confidence") or 0)
    low = int(ng.get("low_confidence") or 0)
    failed = int(ng.get("failed") or 0)
    required = int(ps.get("page_required") or 0)
    grounded = int(ps.get("page_grounded") or 0)
    mismatch = int(ps.get("page_mismatch") or 0)
    missing = int(ps.get("page_missing") or 0)
    invalid = int(ps.get("page_invalid") or 0)
    unknown = int(ps.get("page_unknown") or 0)
    removed = int(ps.get("removed_claims") or 0)
    flagged = int(ps.get("flagged_for_review") or 0)
    ratio = (grounded / required) if required > 0 else None

    out: list[str] = ["## 证据核验摘要", ""]
    if removed > 0:
        out.append(f"> ⚠️ **需留意**：{removed} 条 strong claim 未通过页码核验并已移除；引用前请回原文核对。")
    elif required > 0 and ratio is not None and ratio < 0.6:
        out.append("> ⚠️ **需留意**：页码证据覆盖不足；关键结论务必翻原文核对。")
    elif flagged > 0 or mismatch > 0:
        out.append("> ⚠️ **需留意**：主体有据，少量 claim 仍需人工核对。")
    elif required == 0:
        out.append("> ℹ️ 未分页输入：仅做全文文本核对，无法做页码级验证。")
    else:
        out.append("> ✅ 页码证据充分，未发现高风险 claim。")
    out.append("")
    if required > 0:
        out.append(f"- **页码已核对**：{grounded}/{required} 条 claim 在所标页找到文本或数字/专名锚点")
        out.append(f"- 错页 {mismatch} · 缺页码 {missing} · 页码越界 {invalid} · 无法确认 {unknown}")
    else:
        out.append("- **未分页输入**：无法做页码级核对，仅做全文 n-gram / 数字 / 专名核对")
    out.append(f"- **原句强匹配**：{high} 条（5-gram 命中且数字/专名一致）")
    out.append(f"- **锚点 / 部分匹配**：{medium + low} 条（medium={medium} · low={low}）")
    out.append(f"- **文本无法定位**：{failed} 条")
    out.append(f"- **待人工核对**：{flagged} 条（中/高风险但未自动删除）")
    out.append(f"- **已自动移除**：{removed} 条")
    out.append("")
    out.append(f"_共 {total} 条 claim（计分 {scored} 条，弱校验 {total - scored} 条） · 带页码引用 {ps.get('with_page_citation', 0)}/{total}_")
    out.append("")
    advice: list[str] = []
    if removed > 0:
        advice.append("已移除的条目不再出现在正文；请在 provenance-audit.json 的 removed_claims 查看原因与位置，回原文核对后补齐正确页码/原文，再重跑 verify_provenance.py --in-place。")
    if mismatch > 0:
        advice.append("错页 claim 在原文实际出现的页码见 audit JSON 中对应 claim 的 found_pages；改正页码后重跑核验。")
    if failed > 0:
        advice.append(f"{failed} 条 claim 文本无法在原文定位，优先回原文重写这些结论。")
    if flagged > 0:
        advice.append(f"{flagged} 条 claim 待人工核对，见 audit JSON 的 flagged_for_user_review；引用前先看这些条目。")
    if not advice:
        advice.append("自动核验未发现需要处理的条目；引用关键数字前仍建议抽核原文。")
    out.append("**下一步：**")
    out.append("")
    for i, a in enumerate(advice, 1):
        out.append(f"{i}. {a}")
    out.append("")
    out.append("---")
    out.append("")
    return "\n".join(out)


def render_markdown(result: dict[str, Any]) -> str:
    meta = _dict(result.get("meta"))
    papers = [p for p in _list(result.get("papers")) if isinstance(p, dict)]
    comparison = _dict(result.get("comparison"))
    warnings = [w for w in _list(result.get("warnings")) if isinstance(w, dict)]
    depth_used = [str(x) for x in _list(meta.get("depth_used"))] or ["skim"]
    is_compare = bool(comparison) or len(papers) > 1
    title = "论文对比阅读报告" if is_compare else "论文精读报告"
    if is_compare:
        names = [str(p.get("title") or p.get("label") or f"paper-{i+1}") for i, p in enumerate(papers)]
        title += " · " + " vs ".join(names)[:180]
    elif papers:
        title += " · " + str(papers[0].get("title") or "")
    out: list[str] = [f"# {title}", ""]
    meta_bar = [
        "**模式** `%s`" % (meta.get("mode") or ("compare" if is_compare else "single")),
        "**深度** `%s`" % (" / ".join(depth_used)),
        f"**论文数** {len(papers)}",
        f"**语言** {meta.get('language') or 'zh'}",
        f"**生成于** {meta.get('generated_at') or '—'}",
    ]
    out.append(" · ".join(meta_bar))
    out.append("")

    cd = _degraded_obj(result)
    if cd.get("is_degraded"):
        reason = str(cd.get("reason") or "unknown")
        why = {
            "claims_removed": "强校验失败条目已移除",
            "page_evidence_insufficient": "页码证据不足",
            "failed_count_exceeds": "多条 claim 无法定位原文",
        }.get(reason, reason)
        stats = _dict(cd.get("stats"))
        pgr = cd.get("page_grounded_ratio")
        ratio_part = f"{pgr:.0%}" if isinstance(pgr, (int, float)) else "—"
        out.append(f"> ⚠️ **置信度降级 · {why}**")
        out.append(f"> 页码证据覆盖 **{ratio_part}**（high={stats.get('high', 0)} · medium={stats.get('medium', 0)} · low={stats.get('low', 0)} · failed={stats.get('failed', 0)} · 计分 {stats.get('total', 0)} 条）")
        out.append(f"> {cd.get('advice_zh') or '请对照原文核对关键结论后再引用。'}")
        out.append("")

    tldr = str(result.get("tldr") or "").strip()
    if not tldr and papers and not comparison:
        tldr = str(_dict(papers[0].get("summary_card")).get("one_line_plain") or "").strip()
    if tldr:
        out.append(f"> **TL;DR** — {tldr}")
        out.append("")

    out.append("---")
    out.append("")
    for p in papers:
        out.append(_md_paper(p))
    if comparison:
        out.append(_md_comparison(comparison, papers))
    out.append(_md_provenance_summary(result))
    if warnings:
        out.append("## 警告 / 提示")
        out.append("")
        for w in warnings:
            level = str(w.get("level") or "info").upper()
            extra = ""
            if w.get("paper_label"):
                extra += f" · 论文 {w.get('paper_label')}"
            if w.get("affected_field"):
                extra += f" · 字段 {w.get('affected_field')}"
            out.append(f"- **[{level}]** `{w.get('code', '')}` — {w.get('message', '')}{extra}")
        out.append("")
    out.append("---")
    out.append("")
    out.append(
        f"_由 **paper-reader** v{meta.get('skill_version') or SCRIPT_VERSION} 生成 · "
        "每条事实均标注原文页码（p.N）或章节；请以原文为准。_"
    )
    out.append("")
    return "\n".join(out)


# ============================================================
# CLI
# ============================================================


def _parse_format_arg(raw: str) -> set[str]:
    if not raw:
        return set()
    out: set[str] = set()
    for token in raw.replace(",", " ").split():
        t = token.strip().lower()
        if t in ("all", "both"):
            out |= {"html", "md"}
        elif t in ("html", "md", "markdown"):
            out.add("md" if t == "markdown" else t)
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render paper-reader result.json to a self-contained HTML / Markdown report.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 render_report.py result.json                      # -> <result_dir>/report.html\n"
            "  python3 render_report.py result.json -f md --out notes.md\n"
            "  python3 render_report.py result.json -f all --out reports/self-instruct\n"
        ),
    )
    parser.add_argument("result", help="Path to result.json")
    parser.add_argument("--out", "-o", default=None,
                        help="Output path. Single format: exact file; multiple formats: basename (extensions auto). "
                             "Default: <result_dir>/report.{html|md}")
    parser.add_argument("--format", "-f", default="html",
                        help="Output format: html (default) / md / all (html+md). Multiple: 'html,md'")
    parser.add_argument("--template", "-t", default=None,
                        help="HTML template path (default: assets/report-template.html)")
    args = parser.parse_args(argv)

    result_path = Path(args.result).expanduser()
    if not result_path.exists():
        _err(f"result.json 不存在: {result_path}")
        return 1
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        _err(f"result.json 解析失败: {e}")
        return 1
    if not isinstance(result, dict):
        _err("result.json 顶层必须是 JSON object")
        return 1

    formats = _parse_format_arg(args.format)
    if not formats:
        _err(f"无法识别的 --format 取值: {args.format!r}（支持 html / md / all）")
        return 1
    formats = {f for f in ("html", "md") if f in formats}

    out_arg = Path(args.out).expanduser() if args.out else None
    multi = len(formats) > 1
    written: list[Path] = []

    html_out: Optional[str] = None
    if "html" in formats:
        tpl_path = Path(args.template).expanduser() if args.template else DEFAULT_TEMPLATE
        if not tpl_path.exists():
            _err(f"HTML 模板不存在: {tpl_path}")
            return 1
        template = tpl_path.read_text(encoding="utf-8")
        if "{{CONTENT}}" not in template:
            _err(f"HTML 模板缺少 CONTENT 占位符: {tpl_path}")
            return 1
        html_out = render(result, template)
        unresolved = sorted(set(re.findall(r"\{\{[A-Z_]+\}\}", html_out)))
        if unresolved:
            _err(f"模板存在未替换占位符（已原样保留）: {', '.join(unresolved)}")

    def _path_for(ext: str) -> Path:
        if out_arg and not multi:
            return out_arg if out_arg.suffix.lower() == ext else out_arg.with_suffix(ext)
        if out_arg and multi:
            base = out_arg.with_suffix("") if out_arg.suffix.lower() in (".html", ".md") else out_arg
            return base.with_suffix(ext)
        return result_path.parent / f"report{ext}"

    if "html" in formats:
        html_path = _path_for(".html")
        html_path.parent.mkdir(parents=True, exist_ok=True)
        assert html_out is not None
        html_path.write_text(html_out, encoding="utf-8")
        written.append(html_path)

    if "md" in formats:
        md_path = _path_for(".md")
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(result), encoding="utf-8")
        written.append(md_path)

    for p in written:
        _err(f"已生成: {p}")
    if "html" in formats:
        _err("需要 PDF 时：用浏览器打开 HTML → 打印 → 另存为 PDF（本脚本不依赖浏览器/weasyprint）。")
    return 0


def _err(msg: str) -> None:
    sys.stderr.write(f"[render_report] {msg}\n")


if __name__ == "__main__":
    sys.exit(main())

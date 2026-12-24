#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_provenance.py — 论文阅读结果的页码级 Provenance 审计（防幻觉闭环）。

与上游「只校验页码在范围内」不同，本版逐条做**页码级证据核对**：
  1. 把每条 claim 与它所标 page 的原文做 3-gram / 5-gram / 短句词覆盖匹配；
  2. 中文改写（跨语言）无法 n-gram 匹配时，核对 claim 里的数字与英文专名是否真的出现在该页；
  3. 若该页没有依据，回查全文找出它实际出现在哪几页（found_pages）；
  4. strong claim（key_results / original_excerpts / comparison 单元格 / 跨篇证据）
     在页码缺失、越界、错页或完全无依据时自动移除（--in-place）；medium claim 只标记待人工核对。

用法：
  python3 verify_provenance.py --result result.json --papers paper_a.json [paper_b.json ...] \\
      --out provenance-audit.json --pretty
  python3 verify_provenance.py --result result.json --papers paper_a.json --in-place --pretty
  python3 verify_provenance.py --help

--in-place 会：
  - 从 papers[].summary_card.key_results 移除未通过校验的条目并同步 provenance_map；
  - 从 deep_dive_answers[].original_excerpts 移除未通过校验的引用；
  - 把 comparison.table 未通过的单元格置为 "—" 并标 removed；
  - 从 comparison.cross_paper_answer.per_paper_evidence 移除未通过证据；
  - 写入 result.meta.confidence_degraded 与 result.provenance_summary 供 render_report.py 展示。

退出码：
  0 审计完成（是否存在风险看 audit JSON）
  1 参数/文件错误
  2 result.json 格式错误，或 --fail-on-high 下存在 removed/high 风险
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

SCRIPT_VERSION = "2.0.0"

# 整篇降级阈值（见 references/provenance-rules.md）
DEGRADED_PAGE_RATIO_THRESHOLD = 0.60
DEGRADED_FAILED_COUNT_THRESHOLD = 3
DEGRADED_FAILED_RATIO_THRESHOLD = 0.40

# ============================================================
# 1. 文本归一化
# ============================================================

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def _soft_join(text: str) -> str:
    """去掉行内/换行断词连字符：self-instruct / representa-\\ntion → selfinstruct / representation。"""
    return re.sub(r"(?<=[A-Za-z0-9])-\s*(?=[A-Za-z0-9])", "", text or "")


def normalize(text: str) -> str:
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    t = _soft_join(t).lower()
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", t, flags=re.UNICODE)
    return re.sub(r"\s+", " ", t).strip()


def tokenize(text: str) -> list[str]:
    """英文/数字按词切；中文按单字切（与英文相邻时自动分开）。"""
    norm = normalize(text)
    tokens: list[str] = []
    for chunk in norm.split():
        buf = ""
        for ch in chunk:
            if "\u4e00" <= ch <= "\u9fff":
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            else:
                buf += ch
        if buf:
            tokens.append(buf)
    return tokens


def make_ngrams(tokens: list[str], n: int) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return set()
    return {tuple(tokens[i: i + n]) for i in range(len(tokens) - n + 1)}


# ============================================================
# 2. 数字 / 专名提取（作为跨语言锚点与硬事实校验）
# ============================================================

NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+(?:[.,]\d+)*)(?:\s*([kKmMbB])(?![A-Za-z]))?(?![A-Za-z0-9_])"
)

# 只收「强专名」：全大写缩写、含内部大写的驼峰、连字符号名、字母+数字型号（GPT-4/T5/LLaMA-2）
NAME_RE = re.compile(
    r"\b(?:"
    r"[A-Z]{2,}(?:[-_][A-Za-z0-9]+)*"
    r"|[A-Z][a-z0-9]+(?:[-_][A-Z][A-Za-z0-9]+)+"
    r"|[A-Z][A-Za-z0-9]*[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*"
    r"|[A-Za-z]+\d+[A-Za-z0-9-]*"
    r")\b"
)


def extract_numbers(text: str) -> list[str]:
    out: list[str] = []
    for m in NUMBER_RE.finditer(text or ""):
        num = m.group(1).replace(",", "")
        suffix = (m.group(2) or "").lower()
        out.append(num + suffix)
    return out


def extract_names(text: str) -> list[str]:
    return [m.group(0) for m in NAME_RE.finditer(text or "")]


# ============================================================
# 3. 文本上下文与论文索引
# ============================================================


class TextCtx:
    __slots__ = ("text", "tokens", "token_set", "ngrams3", "ngrams5", "numbers", "names_norm")

    def __init__(self, text: str = ""):
        self.text = text or ""
        self.tokens = tokenize(self.text)
        self.token_set = set(self.tokens)
        self.ngrams3 = make_ngrams(self.tokens, 3)
        self.ngrams5 = make_ngrams(self.tokens, 5)
        self.numbers = set(extract_numbers(self.text))
        self.names_norm = {normalize(n) for n in extract_names(self.text)}


class PaperIndex:
    def __init__(self, paper_json: dict[str, Any]):
        self.meta = paper_json.get("meta", {}) or {}
        self.total_pages = int(self.meta.get("total_pages") or 0)
        self.paginated = bool(self.meta.get("paginated", True))
        self.sections = paper_json.get("sections", []) or []
        self.section_titles_lc = {str(s.get("title", "")).strip().lower() for s in self.sections if s.get("title")}
        self.blocks = paper_json.get("blocks", []) or []

        page_parts: dict[int, list[str]] = {}
        full_parts: list[str] = []
        for b in self.blocks:
            text = str(b.get("text", "") or "")
            if not text:
                continue
            full_parts.append(text)
            pg = b.get("page")
            if isinstance(pg, int) and pg >= 1:
                page_parts.setdefault(pg, []).append(text)
        # 章节标题也算可核对的原文（便于核对 "3.2 Dataset" 这类锚点）
        for s in self.sections:
            title = str(s.get("title", "") or "")
            if not title:
                continue
            full_parts.append(title)
            if self.paginated:
                pg = s.get("first_page")
                if isinstance(pg, int) and pg >= 1:
                    page_parts.setdefault(pg, []).append(title)

        self.full_text = "\n".join(full_parts)
        self.global_ctx = TextCtx(self.full_text)
        self._page_ctx: dict[int, TextCtx] = {}
        self._page_text: dict[int, str] = {pg: "\n".join(parts) for pg, parts in page_parts.items()}
        sample = self.full_text[:3000]
        cjk_count = sum(1 for c in sample if "\u4e00" <= c <= "\u9fff")
        self.is_english = (cjk_count / max(1, len(sample))) < 0.2

    def page_ctx(self, page: int) -> TextCtx:
        if page not in self._page_ctx:
            self._page_ctx[page] = TextCtx(self._page_text.get(page, ""))
        return self._page_ctx[page]

    def section_exists(self, section_title: Optional[str]) -> bool:
        if not section_title:
            return False
        lc = str(section_title).strip().lower()
        if lc in self.section_titles_lc:
            return True
        lc_norm = normalize(section_title)
        for t in self.section_titles_lc:
            tn = normalize(t)
            if not tn:
                continue
            if lc_norm == tn or lc_norm in tn or tn in lc_norm:
                return True
        return False


# ============================================================
# 4. 匹配打分
# ============================================================


def _score_against(ctx: TextCtx, claim_tokens: list[str], claim_numbers: list[str], claim_names: list[str]) -> dict[str, Any]:
    c5 = make_ngrams(claim_tokens, 5)
    c3 = make_ngrams(claim_tokens, 3)
    hit5 = len(c5 & ctx.ngrams5)
    hit3 = len(c3 & ctx.ngrams3)
    ratio5 = hit5 / len(c5) if c5 else 0.0
    ratio3 = hit3 / len(c3) if c3 else 0.0
    uniq = set(claim_tokens)
    containment = (sum(1 for t in uniq if t in ctx.token_set) / len(uniq)) if uniq else 0.0

    numbers_matched = [n for n in claim_numbers if n in ctx.numbers]
    numbers_missing = [n for n in claim_numbers if n not in ctx.numbers]
    names_matched = [n for n in claim_names if n in ctx.names_norm or n in ctx.token_set]
    names_missing = [n for n in claim_names if n not in names_matched]

    return {
        "5gram_hit_ratio": round(ratio5, 3),
        "3gram_hit_ratio": round(ratio3, 3),
        "token_containment": round(containment, 3),
        "numbers_matched": numbers_matched,
        "numbers_missing": numbers_missing,
        "names_matched": names_matched,
        "names_missing": names_missing,
        "anchors_matched": len(numbers_matched) + len(names_matched),
    }


def _global_confidence(g: dict[str, Any], cross_language: bool) -> str:
    if g["5gram_hit_ratio"] >= 0.6 and not g["numbers_missing"] and not g["names_missing"]:
        conf = "high"
    elif (g["5gram_hit_ratio"] >= 0.3 or g["3gram_hit_ratio"] >= 0.7) and not g["numbers_missing"]:
        conf = "medium"
    elif g["3gram_hit_ratio"] >= 0.4:
        conf = "low"
    else:
        conf = "failed"

    # 跨语言改写：中文 claim 对英文原文，ngram 天然失配；用数字+专名锚点兜底
    if cross_language and not g["numbers_missing"] and not g["names_missing"]:
        if g["anchors_matched"] >= 2 and conf in ("failed", "low"):
            conf = "medium"
        elif g["anchors_matched"] >= 1 and conf == "failed":
            conf = "low"
    return conf


def _parse_page(raw_page: Any) -> tuple[Optional[int], bool]:
    """返回 (page_int_or_None, is_valid_type)。支持 3 / '3' / 'p.3'。"""
    if raw_page is None:
        return None, True
    if isinstance(raw_page, bool):
        return None, False
    if isinstance(raw_page, int):
        return raw_page, True
    if isinstance(raw_page, float) and raw_page.is_integer():
        return int(raw_page), True
    if isinstance(raw_page, str):
        s = raw_page.strip().lower().lstrip("p").lstrip(".").strip()
        if s.isdigit():
            return int(s), True
    return None, False


def _check_page(
    idx: PaperIndex,
    claim_text: str,
    claim_tokens: list[str],
    claim_numbers: list[str],
    claim_names: list[str],
    cross_language: bool,
    raw_page: Any,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "claimed_page": raw_page,
        "page_in_range": None,
        "page_supported": None,
        "page_evidence_kind": None,
        "page_5gram_hit_ratio": None,
        "page_3gram_hit_ratio": None,
        "page_containment": None,
        "page_numbers_missing": None,
        "page_names_missing": None,
        "found_pages": [],
        "note": None,
    }
    if not idx.paginated:
        if raw_page is not None:
            # 未分页输入（粘贴文本 / DOCX）不允许声称任何页码：编造页码一律高风险
            info["page_in_range"] = False
            info["page_supported"] = False
            info["note"] = "unpaginated source: page numbers are not allowed"
        else:
            info["note"] = "unpaginated source: page-level check skipped"
        return info

    page, valid_type = _parse_page(raw_page)
    if not valid_type:
        info["page_in_range"] = False
        info["page_supported"] = False
        info["note"] = "page must be an integer"
        return info
    if page is None:
        info["note"] = "page not provided"
        return info
    info["claimed_page"] = page
    if page < 1 or page > idx.total_pages:
        info["page_in_range"] = False
        info["page_supported"] = False
        info["note"] = f"page out of range 1..{idx.total_pages}"
        return info
    info["page_in_range"] = True

    ctx = idx.page_ctx(page)
    p = _score_against(ctx, claim_tokens, claim_numbers, claim_names)
    info["page_5gram_hit_ratio"] = p["5gram_hit_ratio"]
    info["page_3gram_hit_ratio"] = p["3gram_hit_ratio"]
    info["page_containment"] = p["token_containment"]
    info["page_numbers_missing"] = p["numbers_missing"]
    info["page_names_missing"] = p["names_missing"]

    has_anchors = bool(claim_numbers or claim_names)
    short_ok = (
        len(claim_tokens) <= 8
        and p["token_containment"] >= 0.8
        and not p["numbers_missing"]
        and not p["names_missing"]
    )
    text_supported = p["5gram_hit_ratio"] >= 0.45 or p["3gram_hit_ratio"] >= 0.75 or short_ok
    anchor_supported = has_anchors and not p["numbers_missing"] and not p["names_missing"]

    if text_supported:
        info["page_supported"] = True
        info["page_evidence_kind"] = "text"
    elif anchor_supported:
        info["page_supported"] = True
        info["page_evidence_kind"] = "anchors"
    elif cross_language and not p["numbers_missing"]:
        # 中文改写：数字没有缺失，但没有任何锚点或专名未在页内命中
        # （例如把 Large Language Models 简写成 LLM）。这属于“无法确认”，
        # 不是“错页/编造”；标记为 unknown 交给人工复核，不自动删除。
        info["page_supported"] = None
        info["note"] = "cross-language claim: no complete numeric/named anchors on claimed page"
    else:
        info["page_supported"] = False
        info["note"] = "claimed page does not contain supporting text/anchors"

    # 未命中时回查全文，找出它实际出现过的页（帮助定位“页码写错”）
    if info["page_supported"] is not True:
        found: list[int] = []
        for other in range(1, idx.total_pages + 1):
            if other == page:
                continue
            ctx2 = idx.page_ctx(other)
            p2 = _score_against(ctx2, claim_tokens, claim_numbers, claim_names)
            if cross_language:
                ok = (
                    bool(claim_numbers)
                    and not p2["numbers_missing"]
                    and not p2["names_missing"]
                )
            else:
                ok = (
                    p2["5gram_hit_ratio"] >= 0.5
                    or p2["3gram_hit_ratio"] >= 0.8
                    or (
                        len(claim_tokens) <= 8
                        and p2["token_containment"] >= 0.8
                        and not p2["numbers_missing"]
                    )
                )
            if ok:
                found.append(other)
                if len(found) >= 8:
                    break
        info["found_pages"] = found
    return info


def _decide_risk(
    *,
    strength: str,
    paginated: bool,
    page_info: dict[str, Any],
    confidence: str,
    cross_language: bool,
    section_ok: bool,
    numbers_missing: list[str],
    names_missing: list[str],
    anchors_matched: int,
) -> tuple[str, str]:
    """返回 (hallucination_risk, reason)。risk ∈ low / medium / high。"""
    pin = page_info.get("page_in_range")
    ps = page_info.get("page_supported")
    kind = page_info.get("page_evidence_kind")
    claimed = page_info.get("claimed_page")
    has_anchors_missing = bool(numbers_missing or names_missing)

    if strength == "weak":
        if pin is False:
            return "high", "weak_page_invalid"
        return "low", "ok"

    if not paginated:
        if pin is False:
            return "high", "page_invalid_for_unpaginated"
        if confidence == "high":
            return ("low" if section_ok else "medium"), "ok"
        if confidence == "medium":
            return ("low" if section_ok else "medium"), "ok"
        if confidence == "low":
            return "medium", "paraphrase_needs_review"
        return "high", "text_mismatch"

    # 已分页文档
    if pin is False:
        return "high", "page_out_of_range"
    if claimed is None:
        return ("high" if strength == "strong" else "medium"), "page_missing"
    if ps is False:
        if page_info.get("found_pages"):
            return "high", "page_mismatch"
        return "high", "text_mismatch"
    if ps is None:
        # 中文改写且无任何锚点
        if strength == "strong":
            return "high", "unanchored_strong_claim"
        return "medium", "unanchored_claim"

    # ps is True
    if kind == "text":
        if confidence in ("high", "medium"):
            return ("low" if section_ok else "medium"), "ok"
        if has_anchors_missing:
            return "medium", "anchor_mismatch"
        return ("low" if section_ok else "medium"), "ok"

    # anchors only：数字/专名都在该页，但句式无法 n-gram 核对
    if cross_language:
        if section_ok and anchors_matched >= 2 and not has_anchors_missing:
            return "low", "ok"
        return "medium", "anchors_only"
    return "medium", "anchors_only"


def evaluate_claim(
    idx: PaperIndex,
    claim_text: str,
    strength: str,
    raw_page: Any,
    section: Optional[str],
) -> dict[str, Any]:
    """评估单条 claim（纯函数式，便于单元测试/校准）。"""
    claim_tokens = tokenize(claim_text)
    nums = list(dict.fromkeys(extract_numbers(claim_text)))
    names = list(dict.fromkeys(n for n in (normalize(x) for x in extract_names(claim_text)) if n))
    cross = _has_cjk(claim_text) and idx.is_english

    if strength == "weak":
        page_info = _check_page(idx, claim_text, claim_tokens, nums, names, cross, raw_page)
        risk, reason = _decide_risk(
            strength="weak", paginated=idx.paginated, page_info=page_info, confidence="skipped",
            cross_language=cross, section_ok=True, numbers_missing=[], names_missing=[], anchors_matched=0,
        )
        return {
            "confidence": "skipped",
            "risk": risk,
            "reason": reason,
            "cross_language": cross,
            "page_info": page_info,
            "section_ok": True,
            "match_details": {"note": "weak check: only page validity is verified"},
        }

    g = _score_against(idx.global_ctx, claim_tokens, nums, names)
    confidence = _global_confidence(g, cross)
    page_info = _check_page(idx, claim_text, claim_tokens, nums, names, cross, raw_page)
    section_ok = idx.section_exists(section) if section else True
    risk, reason = _decide_risk(
        strength=strength,
        paginated=idx.paginated,
        page_info=page_info,
        confidence=confidence,
        cross_language=cross,
        section_ok=section_ok,
        numbers_missing=g["numbers_missing"],
        names_missing=g["names_missing"],
        anchors_matched=g["anchors_matched"],
    )
    details = {
        "5gram_hit_ratio": g["5gram_hit_ratio"],
        "3gram_hit_ratio": g["3gram_hit_ratio"],
        "token_containment": g["token_containment"],
        "numbers_matched": g["numbers_matched"],
        "numbers_missing": g["numbers_missing"],
        "names_matched": g["names_matched"],
        "names_missing": g["names_missing"],
        "cross_language_paraphrase": cross,
        "page_valid": page_info["page_in_range"] is not False,
        "page_supported": page_info["page_supported"],
        "page_evidence_kind": page_info["page_evidence_kind"],
        "page_5gram_hit_ratio": page_info["page_5gram_hit_ratio"],
        "page_3gram_hit_ratio": page_info["page_3gram_hit_ratio"],
        "page_containment": page_info["page_containment"],
        "page_numbers_missing": page_info["page_numbers_missing"],
        "page_names_missing": page_info["page_names_missing"],
        "found_pages": page_info["found_pages"],
        "section_valid": section_ok,
    }
    return {
        "confidence": confidence,
        "risk": risk,
        "reason": reason,
        "cross_language": cross,
        "page_info": page_info,
        "section_ok": section_ok,
        "match_details": details,
    }


# ============================================================
# 5. 遍历 result.json 的 claim
# ============================================================


def _stringify(x: Any) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, list):
        return " ; ".join(_stringify(i) for i in x)
    if isinstance(x, dict):
        return json.dumps(x, ensure_ascii=False)
    return str(x)


def iter_claims(result: dict[str, Any]) -> list[dict[str, Any]]:
    """枚举需要审计的 claim；每条带 _paper_pos / _locator 供定位与自动移除。"""
    claims: list[dict[str, Any]] = []
    papers = result.get("papers") or []
    for pi, p in enumerate(papers):
        if not isinstance(p, dict):
            continue
        label = p.get("label")
        sc = p.get("summary_card") or {}
        pmap = sc.get("provenance_map") or {}

        # --- 摘要卡标量字段（medium） ---
        for field in ("research_question", "method", "dataset", "contributions", "limitations"):
            content = sc.get(field)
            if content is None or content == "" or content == []:
                continue
            loc = pmap.get(field) if isinstance(pmap, dict) else None
            if not isinstance(loc, dict):
                loc = {}
            claims.append(
                {
                    "claim_type": f"summary_card.{field}",
                    "paper_label": label,
                    "claim_text": _stringify(content),
                    "claimed_location": {"page": loc.get("page"), "section": loc.get("section")},
                    "strength": "medium",
                    "_paper_pos": pi,
                    "_locator": {"kind": "summary_field", "paper_pos": pi, "field": field},
                }
            )

        # --- key_results（strong：必须给数字/英文锚点与页码） ---
        results_arr = sc.get("key_results") or []
        if isinstance(results_arr, str):
            results_arr = [results_arr]
        pmap_kr = pmap.get("key_results") if isinstance(pmap, dict) else None
        for i, item in enumerate(results_arr):
            if isinstance(pmap_kr, list) and i < len(pmap_kr) and isinstance(pmap_kr[i], dict):
                loc = pmap_kr[i]
            elif isinstance(pmap_kr, dict):
                loc = pmap_kr
            else:
                loc = {}
            claims.append(
                {
                    "claim_type": "summary_card.key_results",
                    "paper_label": label,
                    "claim_text": _stringify(item),
                    "claimed_location": {"page": loc.get("page"), "section": loc.get("section")},
                    "strength": "strong",
                    "_paper_pos": pi,
                    "_locator": {"kind": "key_result", "paper_pos": pi, "item_index": i},
                }
            )

        # --- 精读原文摘录（strong：必须逐字） ---
        for ddi, dd in enumerate(p.get("deep_dive_answers") or []):
            if not isinstance(dd, dict):
                continue
            for exi, ex in enumerate(dd.get("original_excerpts") or []):
                if not isinstance(ex, dict):
                    continue
                claims.append(
                    {
                        "claim_type": "deep_dive.original_excerpts",
                        "paper_label": label,
                        "claim_text": str(ex.get("text") or ""),
                        "claimed_location": {"page": ex.get("page"), "section": ex.get("section")},
                        "strength": "strong",
                        "_paper_pos": pi,
                        "_locator": {"kind": "excerpt", "paper_pos": pi, "dd_index": ddi, "ex_index": exi},
                    }
                )

        # --- 关联点证据页（weak：只验页码合法） ---
        for cpi, cp in enumerate(p.get("connection_points") or []):
            if not isinstance(cp, dict):
                continue
            for pg in cp.get("evidence_pages") or []:
                claims.append(
                    {
                        "claim_type": "connection_points.evidence_pages",
                        "paper_label": label,
                        "claim_text": str(cp.get("insight") or "")[:200],
                        "claimed_location": {"page": pg, "section": None},
                        "strength": "weak",
                        "_paper_pos": pi,
                        "_locator": {"kind": "connection_evidence", "paper_pos": pi, "cp_index": cpi, "page": pg},
                    }
                )

    # --- 多篇对比 ---
    comp = result.get("comparison") or {}
    if isinstance(comp, dict) and comp:
        label_to_pos: dict[str, int] = {}
        for pi, p in enumerate(papers):
            if isinstance(p, dict) and p.get("label"):
                label_to_pos[str(p["label"])] = pi
        labels_order = list(comp.get("papers_labels") or [])

        def _pos_for(label: str) -> Optional[int]:
            if label in label_to_pos:
                return label_to_pos[label]
            if label in labels_order:
                idx2 = labels_order.index(label)
                if idx2 < len(papers):
                    return idx2
            return None

        for ri, row in enumerate(comp.get("table") or []):
            if not isinstance(row, dict):
                continue
            dim = row.get("dimension")
            for label, cell in (row.get("rows") or {}).items():
                if not isinstance(cell, dict):
                    continue
                content = cell.get("content")
                if content in (None, "", "—", "-"):
                    continue
                prov = cell.get("provenance") if isinstance(cell.get("provenance"), dict) else {}
                pos = _pos_for(str(label))
                claims.append(
                    {
                        "claim_type": f"comparison.table.{dim}",
                        "paper_label": str(label),
                        "claim_text": _stringify(content),
                        "claimed_location": {"page": prov.get("page"), "section": prov.get("section")},
                        "strength": "strong",
                        "_paper_pos": pos,
                        "_locator": {"kind": "comparison_cell", "row_index": ri, "label": str(label)},
                    }
                )

        cpa = comp.get("cross_paper_answer") or {}
        if isinstance(cpa, dict):
            for label, evs in (cpa.get("per_paper_evidence") or {}).items():
                if not isinstance(evs, list):
                    continue
                for ei, ex in enumerate(evs):
                    if not isinstance(ex, dict):
                        continue
                    claims.append(
                        {
                            "claim_type": "comparison.cross_paper_answer",
                            "paper_label": str(label),
                            "claim_text": str(ex.get("excerpt") or ex.get("text") or ""),
                            "claimed_location": {"page": ex.get("page"), "section": ex.get("section")},
                            "strength": "strong",
                            "_paper_pos": _pos_for(str(label)),
                            "_locator": {"kind": "cpa_evidence", "label": str(label), "item_index": ei},
                        }
                    )
    return claims


# ============================================================
# 6. 主审计流程
# ============================================================


def compute_confidence_degraded(audit_obj: dict[str, Any]) -> dict[str, Any]:
    md = audit_obj.get("match_distribution") or {}
    high = int(md.get("high", 0))
    medium = int(md.get("medium", 0))
    low = int(md.get("low", 0))
    failed = int(md.get("failed", 0))
    total = high + medium + low + failed
    removed_count = len(audit_obj.get("removed_claims") or [])
    page = audit_obj.get("page_evidence") or {}
    required = int(page.get("required", 0))
    grounded = int(page.get("grounded", 0))
    grounded_ratio: Optional[float] = (grounded / required) if required > 0 else None
    high_ratio: Optional[float] = (high / total) if total > 0 else None
    failed_ratio = (failed / total) if total > 0 else 0.0

    reason: Optional[str] = None
    if removed_count > 0:
        reason = "claims_removed"
    elif required > 0 and grounded_ratio is not None and grounded_ratio < DEGRADED_PAGE_RATIO_THRESHOLD:
        reason = "page_evidence_insufficient"
    elif failed >= DEGRADED_FAILED_COUNT_THRESHOLD and failed_ratio > DEGRADED_FAILED_RATIO_THRESHOLD:
        reason = "failed_count_exceeds"

    is_degraded = reason is not None
    advice_zh: Optional[str] = None
    if is_degraded:
        if reason == "claims_removed":
            advice_zh = (
                "有 claim 未能在所标页码找到原文依据，已从结果中自动移除（见 removed_claims）；"
                "请回到原文核对对应段落，补齐正确页码/原文后再引用。"
            )
        elif reason == "page_evidence_insufficient":
            advice_zh = (
                f"仅 {grounded}/{required} 条 claim 在所标页码找到可核对依据（阈值 {DEGRADED_PAGE_RATIO_THRESHOLD:.0%}）。"
                "常见原因：中文摘要缺少英文关键词/数字锚点、页码写错或解析漏段；请逐条翻原文核对，"
                "并给摘要补上原文术语与数字。"
            )
        else:
            advice_zh = (
                f"有 {failed} 条 claim 的文本无法在原文定位（占 {failed_ratio:.0%}）；"
                "可能是意译过度、数字/专名与原文不一致，或解析缺失。请对照原文重写关键结论。"
            )

    return {
        "is_degraded": is_degraded,
        "reason": reason,
        "stats": {"high": high, "medium": medium, "low": low, "failed": failed, "total": total},
        "high_ratio": round(high_ratio, 4) if high_ratio is not None else None,
        "failed_ratio": round(failed_ratio, 4),
        "threshold": DEGRADED_PAGE_RATIO_THRESHOLD,
        "page_grounded_ratio": round(grounded_ratio, 4) if grounded_ratio is not None else None,
        "removed_claims_count": removed_count,
        "advice_zh": advice_zh,
    }


def _empty_claim_entry(cid: str, claim: dict[str, Any], label: Any) -> dict[str, Any]:
    loc = claim.get("claimed_location") or {}
    return {
        "id": cid,
        "claim_type": claim["claim_type"],
        "paper_label": label,
        "claim_text": claim["claim_text"][:400],
        "claimed_location": {"page": loc.get("page"), "section": loc.get("section")},
    }


def audit(result: dict[str, Any], ordered_indices: list[PaperIndex]) -> dict[str, Any]:
    audit_claims: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []

    match_dist = {"high": 0, "medium": 0, "low": 0, "failed": 0}
    risk_dist = {"low": 0, "medium": 0, "high": 0}
    strong = medium_n = weak = 0
    page_stats = {"required": 0, "grounded": 0, "mismatch": 0, "missing": 0, "invalid": 0, "unknown": 0}

    for idx, claim in enumerate(iter_claims(result), start=1):
        cid = f"c-{idx:03d}"
        strength = claim.get("strength", "weak")
        label = claim.get("paper_label")
        text = claim.get("claim_text", "") or ""
        loc = claim.get("claimed_location") or {}
        raw_page, section = loc.get("page"), loc.get("section")

        if strength == "strong":
            strong += 1
        elif strength == "medium":
            medium_n += 1
        else:
            weak += 1

        pos = claim.get("_paper_pos")
        pidx = ordered_indices[pos] if isinstance(pos, int) and 0 <= pos < len(ordered_indices) else None

        base = _empty_claim_entry(cid, claim, label)

        if pidx is None:
            match_dist["failed"] += 1
            risk_dist["high"] += 1
            risk, reason = "high", "no_paper_index"
            if pidx is None and strength != "weak":
                page_stats["required"] += 1
                page_stats["unknown"] += 1
            action = "removed" if strength == "strong" else "flagged"
            entry = dict(base)
            entry.update(
                {
                    "strength": strength,
                    "ngram_match_confidence": "failed",
                    "match_details": {"error": "未找到对应 paper 索引（检查 --papers 顺序/数量与 result.papers 是否一致）"},
                    "hallucination_risk": risk,
                    "action_taken": action,
                    "reason": reason,
                }
            )
            audit_claims.append(entry)
            if action == "removed":
                removed.append(
                    {
                        "claim_id": cid,
                        "claim_type": claim["claim_type"],
                        "paper_label": label,
                        "reason": reason,
                        "loc": {"page": raw_page, "section": section},
                        "locator": claim.get("_locator"),
                        "claim_text": text[:160],
                    }
                )
            else:
                flagged.append({"claim_id": cid, "claim_type": claim["claim_type"], "paper_label": label, "risk": risk, "reason": reason})
            continue

        evaluated = evaluate_claim(pidx, text, strength, raw_page, section)
        risk = evaluated["risk"]
        reason = evaluated["reason"]
        conf = evaluated["confidence"]
        info = evaluated["page_info"]

        risk_dist[risk] = risk_dist.get(risk, 0) + 1
        if conf != "skipped":
            match_dist[conf] = match_dist.get(conf, 0) + 1
            if pidx.paginated:
                page_stats["required"] += 1
                if info["page_in_range"] is False:
                    page_stats["invalid"] += 1
                elif info["claimed_page"] is None:
                    page_stats["missing"] += 1
                elif info["page_supported"] is True:
                    page_stats["grounded"] += 1
                elif info["page_supported"] is False:
                    page_stats["mismatch"] += 1
                else:
                    page_stats["unknown"] += 1

        action = "kept"
        if strength == "strong" and risk == "high":
            action = "removed"
        elif risk in ("medium", "high"):
            action = "flagged"

        entry = dict(base)
        entry.update(
            {
                "strength": strength,
                "ngram_match_confidence": conf,
                "match_details": evaluated["match_details"],
                "hallucination_risk": risk,
                "action_taken": action,
                "reason": reason,
            }
        )
        audit_claims.append(entry)

        if action == "removed":
            removed.append(
                {
                    "claim_id": cid,
                    "claim_type": claim["claim_type"],
                    "paper_label": label,
                    "reason": reason,
                    "loc": {"page": raw_page, "section": section},
                    "locator": claim.get("_locator"),
                    "claim_text": text[:160],
                }
            )
        elif action == "flagged":
            flagged.append(
                {
                    "claim_id": cid,
                    "claim_type": claim["claim_type"],
                    "paper_label": label,
                    "risk": risk,
                    "reason": reason,
                }
            )

    required = page_stats["required"]
    grounded = page_stats["grounded"]
    page_stats["grounded_ratio"] = round(grounded / required, 4) if required else None

    audit_obj: dict[str, Any] = {
        "audit_version": SCRIPT_VERSION,
        "audit_timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_claims_checked": len(audit_claims),
        "breakdown": {"strong_checked": strong, "medium_checked": medium_n, "weak_skipped": weak},
        "match_distribution": match_dist,
        "risk_distribution": risk_dist,
        "page_evidence": page_stats,
        "claims": audit_claims,
        "removed_claims": removed,
        "flagged_for_user_review": flagged,
    }
    audit_obj["confidence_degraded"] = compute_confidence_degraded(audit_obj)
    return audit_obj


def build_provenance_summary(audit_obj: dict[str, Any]) -> dict[str, Any]:
    """从 audit 生成 render_report.py 消费的 provenance_summary。"""
    claims = audit_obj.get("claims") or []
    scored = [c for c in claims if c.get("ngram_match_confidence") != "skipped"]
    md = audit_obj.get("match_distribution") or {}
    page = audit_obj.get("page_evidence") or {}
    return {
        "total_claims": len(claims),
        "scored_claims": len(scored),
        "with_page_citation": sum(
            1 for c in claims if (c.get("claimed_location") or {}).get("page") is not None
        ),
        "ngram_match": {
            "high_confidence": int(md.get("high", 0)),
            "medium_confidence": int(md.get("medium", 0)),
            "low_confidence": int(md.get("low", 0)),
            "failed": int(md.get("failed", 0)),
        },
        "hallucination_risk_flags": sum(1 for c in claims if c.get("hallucination_risk") == "high"),
        "risk_distribution": audit_obj.get("risk_distribution") or {},
        "page_required": int(page.get("required", 0)),
        "page_grounded": int(page.get("grounded", 0)),
        "page_mismatch": int(page.get("mismatch", 0)),
        "page_missing": int(page.get("missing", 0)),
        "page_invalid": int(page.get("invalid", 0)),
        "page_unknown": int(page.get("unknown", 0)),
        "page_grounded_ratio": page.get("grounded_ratio"),
        "removed_claims": len(audit_obj.get("removed_claims") or []),
        "flagged_for_review": len(audit_obj.get("flagged_for_user_review") or []),
        "confidence_degraded": audit_obj.get("confidence_degraded"),
    }


def apply_removals_in_place(result: dict[str, Any], removed: list[dict[str, Any]]) -> bool:
    """把 strong 且 risk=high 的 claim 从 result 中真正删除/置空（返回是否有改动）。"""
    papers = result.get("papers") or []
    drop_kr: dict[int, set[int]] = {}
    drop_ex: dict[tuple[int, int], set[int]] = {}
    drop_cpa: dict[str, set[int]] = {}
    touched = False

    for r in removed:
        loc = r.get("locator") or {}
        kind = loc.get("kind")
        if kind == "key_result":
            drop_kr.setdefault(int(loc["paper_pos"]), set()).add(int(loc["item_index"]))
        elif kind == "excerpt":
            drop_ex.setdefault((int(loc["paper_pos"]), int(loc["dd_index"])), set()).add(int(loc["ex_index"]))
        elif kind == "cpa_evidence":
            drop_cpa.setdefault(str(loc["label"]), set()).add(int(loc["item_index"]))
        elif kind == "comparison_cell":
            comp = result.get("comparison") or {}
            rows = comp.get("table") or []
            ri = loc.get("row_index")
            label = loc.get("label")
            if isinstance(ri, int) and 0 <= ri < len(rows) and isinstance(rows[ri], dict):
                cells = rows[ri].get("rows") or {}
                cell = cells.get(label)
                if isinstance(cell, dict):
                    cell["content"] = "—"
                    cell["provenance"] = {}
                    cell["removed"] = True
                    cell["removed_reason"] = "未能在原文定位，已从报告中移除"
                    touched = True

    for pos, indices in drop_kr.items():
        if not (0 <= pos < len(papers)):
            continue
        p = papers[pos]
        sc = p.setdefault("summary_card", {})
        kr = sc.get("key_results")
        if not isinstance(kr, list):
            continue
        sc["key_results"] = [item for i, item in enumerate(kr) if i not in indices]
        pm = sc.get("provenance_map")
        if isinstance(pm, dict) and isinstance(pm.get("key_results"), list):
            old = pm["key_results"]
            if len(old) == len(kr):
                pm["key_results"] = [old[i] for i in range(len(old)) if i not in indices]
        touched = True

    for (pos, ddi), indices in drop_ex.items():
        if not (0 <= pos < len(papers)):
            continue
        dds = papers[pos].get("deep_dive_answers") or []
        if 0 <= ddi < len(dds) and isinstance(dds[ddi], dict):
            exs = dds[ddi].get("original_excerpts")
            if isinstance(exs, list):
                dds[ddi]["original_excerpts"] = [ex for i, ex in enumerate(exs) if i not in indices]
                if len(dds[ddi]["original_excerpts"]) < len(exs):
                    touched = True

    if drop_cpa:
        comp = result.get("comparison") or {}
        cpa = comp.get("cross_paper_answer") or {}
        ev = cpa.get("per_paper_evidence") or {}
        for label, indices in drop_cpa.items():
            if label in ev and isinstance(ev[label], list):
                before = len(ev[label])
                ev[label] = [x for i, x in enumerate(ev[label]) if i not in indices]
                if len(ev[label]) < before:
                    touched = True

    return touched


# ============================================================
# 7. CLI
# ============================================================


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Page-level provenance audit for paper-reader result.json (ngram + numeric/name anchors + claimed page).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 verify_provenance.py --result run/result.json --papers run/papers/a.json \\\n"
            "      --out run/provenance-audit.json --pretty\n"
            "  python3 verify_provenance.py --result run/result.json --papers run/papers/a.json \\\n"
            "      --in-place --pretty\n"
        ),
    )
    parser.add_argument("--result", "-r", required=True, help="Path to result.json")
    parser.add_argument(
        "--papers", "-p", nargs="+", required=True,
        help="Paths to parsed paper JSONs produced by parse_pdf.py, in the SAME order as result.papers[]",
    )
    parser.add_argument("--out", "-o", default="provenance-audit.json", help="Audit JSON output path (default: provenance-audit.json)")
    parser.add_argument("--in-place", action="store_true", help="Apply removals + write meta.confidence_degraded & provenance_summary back into result.json")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON")
    parser.add_argument("--fail-on-high", action="store_true", help="Exit 2 if any strong claim was removed or any high-risk claim exists")
    args = parser.parse_args(argv)

    result_path = Path(args.result).expanduser()
    if not result_path.exists():
        _err(f"result.json 不存在: {result_path}")
        return 1
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        _err(f"result.json 解析失败: {e}")
        return 2
    if not isinstance(result, dict):
        _err("result.json 顶层必须是 JSON object")
        return 2

    ordered: list[PaperIndex] = []
    for pp in args.papers:
        path = Path(pp).expanduser()
        if not path.exists():
            _err(f"paper json 不存在: {path}")
            return 1
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            _err(f"paper json 解析失败 ({path}): {e}")
            return 1
        if not isinstance(data, dict) or "blocks" not in data:
            _err(f"不是 parse_pdf.py 产出的 paper json: {path}")
            return 1
        ordered.append(PaperIndex(data))

    audit_result = audit(result, ordered)

    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(audit_result, ensure_ascii=False, indent=2 if args.pretty else None), encoding="utf-8")
    _err(f"已写入 audit: {out_path}")

    if args.in_place:
        apply_removals_in_place(result, audit_result["removed_claims"])
        result.setdefault("meta", {})["confidence_degraded"] = audit_result["confidence_degraded"]
        result["provenance_summary"] = build_provenance_summary(audit_result)
        result_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None), encoding="utf-8"
        )
        _err(f"已原地更新: {result_path}")
        if audit_result["confidence_degraded"]["is_degraded"]:
            _err(f"! confidence_degraded={audit_result['confidence_degraded']['reason']}")

    md = audit_result["match_distribution"]
    _err(
        "claims={n} (strong={s} medium={m} weak={w})；ngram high={h} medium={md} low={l} failed={f}；"
        "page required={pr} grounded={pg} mismatch={mm} missing={mi} invalid={iv} unknown={u}；removed={r} flagged={fl}".format(
            n=audit_result["total_claims_checked"],
            s=audit_result["breakdown"]["strong_checked"],
            m=audit_result["breakdown"]["medium_checked"],
            w=audit_result["breakdown"]["weak_skipped"],
            h=md.get("high", 0), md=md.get("medium", 0), l=md.get("low", 0), f=md.get("failed", 0),
            pr=audit_result["page_evidence"]["required"],
            pg=audit_result["page_evidence"]["grounded"],
            mm=audit_result["page_evidence"]["mismatch"],
            mi=audit_result["page_evidence"]["missing"],
            iv=audit_result["page_evidence"]["invalid"],
            u=audit_result["page_evidence"]["unknown"],
            r=len(audit_result["removed_claims"]),
            fl=len(audit_result["flagged_for_user_review"]),
        )
    )

    if args.fail_on_high and (
        audit_result["removed_claims"] or audit_result["risk_distribution"].get("high", 0) > 0
    ):
        return 2
    return 0


def _err(msg: str) -> None:
    sys.stderr.write(f"[verify_provenance] {msg}\n")


if __name__ == "__main__":
    sys.exit(main())

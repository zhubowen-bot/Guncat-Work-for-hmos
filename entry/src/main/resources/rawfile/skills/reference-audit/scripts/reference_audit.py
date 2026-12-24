#!/usr/bin/env python3
"""Offline reference-audit toolkit (standard library only, no network).

Deterministic checks for citation/bibliography audits:
  normalize      parse BibTeX / JSON / JSONL, normalize fields, flag bad values
  verify         schema, field completeness, DOI format, duplicates, conflicts
  lookup-plan    build a verification queue with DOI/title lookup URLs and the
                 lookup-results.json format for the agent to fill with web_fetch
  apply-lookup   merge agent-saved lookup candidates, record evidence/conflicts
  render         render non-authoritative journal-article citation drafts
  cite-check     in-text vs bibliography correspondence (LaTeX / Pandoc / numeric)

This script never accesses the network, never invents metadata and never judges
whether a cited source supports a claim. Semantic support auditing is done by
the agent following references/audit-rules.md.

Exit codes: 0 = clean / no blocking findings, 2 = audit findings or lint errors,
1 = input/runtime error.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import difflib
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

SCHEMA = "reference-audit/v1"
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$", re.I)
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
DASH_RE = re.compile(r"[\u2010-\u2015\u2212]")

REQUIRED_BY_TYPE = {
    "article": ["title", "authors", "year", "venue"],
    "book": ["title", "authors", "year"],
    "thesis": ["title", "authors", "year"],
    "conference": ["title", "authors", "year", "venue"],
    "report": ["title", "year"],
    "web": ["title", "url"],
    "dataset": ["title", "year"],
    "preprint": ["title", "authors", "year"],
    "standard": ["title", "year"],
}
TYPE_ALIASES = {
    "article-journal": "article",
    "journal-article": "article",
    "journal": "article",
    "inproceedings": "conference",
    "proceedings": "conference",
    "conference-paper": "conference",
    "paper-conference": "conference",
    "incollection": "book",
    "inbook": "book",
    "book-chapter": "book",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "ph.d. dissertation": "thesis",
    "doctoral dissertation": "thesis",
    "master's thesis": "thesis",
    "masters thesis": "thesis",
    "硕士学位论文": "thesis",
    "博士学位论文": "thesis",
    "techreport": "report",
    "technical report": "report",
    "online": "web",
    "webpage": "web",
    "misc": "web",
    "unpublished": "preprint",
    "posted-content": "preprint",
    "preprint": "preprint",
    "dataset": "dataset",
    "software": "dataset",
    "standard": "standard",
}
FIELD_NAMES = ("title", "authors", "year", "venue", "volume", "issue", "pages", "doi", "url")
DRAFT_STYLES = ("gbt-article-draft", "apa-article-draft", "mla-article-draft")
ALLOWED_TYPES = set(REQUIRED_BY_TYPE)
ALLOWED_VERIFICATIONS = {"exact", "corroborated", "partial", "conflict", "unresolved", "rejected"}
ALLOWED_LANGUAGES = {"zh", "en", "other", "unknown"}
LANGUAGE_ALIASES = {
    "zh-cn": "zh", "zh-hans": "zh", "zh_cn": "zh", "chinese": "zh", "中文": "zh",
    "en-us": "en", "en-gb": "en", "english": "en", "英语": "en",
}
DRAFT_NOTICE = (
    "<!-- DRAFT ONLY: common journal-article preview; not a complete implementation of "
    "GB/T 7714, APA, or MLA. Verify with an authoritative style engine before submission. -->"
)
DOI_RECOMMENDED_TYPES = {"article", "conference", "thesis", "report", "dataset", "preprint"}


class AuditError(RuntimeError):
    pass


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today() -> str:
    return dt.date.today().isoformat()


def text(value: Any) -> Optional[str]:
    if value is None:
        return None
    value = html.unescape(str(value)).strip()
    return value or None


def dedupe(values: Iterable[Any]) -> list[Any]:
    seen: list[Any] = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen


def normalize_doi(value: Any) -> Optional[str]:
    """Normalize a DOI string without claiming that it resolves."""
    value = text(value)
    if not value:
        return None
    value = re.sub(r"^\s*(?:doi\s*:\s*)", "", value, flags=re.I)
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.I)
    value = value.strip().strip("<>[]{}\"'")
    value = re.sub(r"[\s\u00a0]+", "", value)
    value = value.rstrip(".,;:。；，、)]}")
    return value.lower() if DOI_RE.match(value) else None


def clean_title(value: Any) -> str:
    value = text(value) or ""
    value = re.sub(r"[\s\u00a0]+", " ", value)
    return value.strip(" \t\r\n.,;:。；，、")


def normalize_title(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u3400-\u9fff]+", "", clean_title(value).lower())


def normalize_type(value: Any) -> str:
    raw = (text(value) or "article").lower()
    return TYPE_ALIASES.get(raw, raw)


def parse_year(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        year = int(value)
        return year if 1000 <= year <= 9999 else None
    match = re.search(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b", str(value))
    return int(match.group(1)) if match else None


def normalize_author(value: Any) -> dict[str, Optional[str]]:
    if isinstance(value, dict):
        raw = text(value.get("raw") or value.get("name") or value.get("literal"))
        family = text(value.get("family") or value.get("familyName"))
        given = text(value.get("given") or value.get("givenName"))
        if not raw:
            raw = " ".join(part for part in (given, family) if part) or None
        return {"family": family, "given": given, "raw": raw}
    raw = text(value)
    if not raw:
        return {"family": None, "given": None, "raw": None}
    if "," in raw:
        family, given = (part.strip() for part in raw.split(",", 1))
        return {"family": family or None, "given": given or None, "raw": raw}
    return {"family": None, "given": None, "raw": raw}


def normalize_authors(value: Any) -> list[dict[str, Optional[str]]]:
    if value is None:
        return []
    if isinstance(value, str):
        # Preserve raw names; never infer a family/given split from an email or context.
        values = [part.strip() for part in re.split(r"\s+and\s+|\s*;\s*|\s*；\s*", value) if part.strip()]
    elif isinstance(value, (list, tuple)):
        values = list(value)
    else:
        values = [value]
    normalized = []
    for item in values:
        author = normalize_author(item)
        if author.get("raw"):
            normalized.append(author)
    return normalized


def missing_fields(record: dict[str, Any]) -> list[str]:
    required = REQUIRED_BY_TYPE.get(record.get("type"), REQUIRED_BY_TYPE["article"])
    missing: list[str] = []
    for field in required:
        value = record.get(field)
        if field == "authors":
            if not value:
                missing.append(field)
        elif value is None or value == "":
            missing.append(field)
    # DOI is not required for every source, but surface its absence for citable research records.
    if record.get("type") in DOI_RECOMMENDED_TYPES and not record.get("doi"):
        missing.append("doi")
    return list(dict.fromkeys(missing))


def _is_chinese_record(record: dict[str, Any]) -> bool:
    return bool(CJK_RE.search(" ".join(str(record.get(field) or "") for field in ("title", "venue"))))


def normalize_record(raw: dict[str, Any], index: int = 0) -> dict[str, Any]:
    record = dict(raw or {})
    warnings: list[Any] = list(record.get("warnings")) if isinstance(record.get("warnings"), list) else []
    record["id"] = text(record.get("id")) or f"ref-{index + 1:04d}"
    record["type"] = normalize_type(record.get("type"))
    record["title"] = clean_title(record.get("title")) or None
    raw_authors = record.get("authors") if record.get("authors") not in (None, "", []) else record.get("author")
    record["authors"] = normalize_authors(raw_authors)
    raw_year = record.get("year") if record.get("year") not in (None, "") else record.get("published")
    record["year"] = parse_year(raw_year)
    for field in ("venue", "volume", "issue", "pages", "url"):
        record[field] = text(record.get(field))
    if record.get("pages"):
        # Normalize BibTeX page ranges (583--589, en-dash) to a single hyphen form.
        record["pages"] = re.sub(r"\s*[\u2010-\u2015\u2212-]{2,}\s*", "-", record["pages"])
        record["pages"] = DASH_RE.sub("-", record["pages"])
    raw_doi = record.get("doi") if record.get("doi") not in (None, "") else record.get("DOI")
    record["doi"] = normalize_doi(raw_doi)
    if raw_doi not in (None, "") and record["doi"] is None:
        warnings.append(f"invalid_doi: {text(raw_doi)}")
    raw_lang = text(record.get("language"))
    lang = raw_lang.lower() if raw_lang else ""
    lang = LANGUAGE_ALIASES.get(lang, lang)
    if raw_lang:
        if lang not in ALLOWED_LANGUAGES:
            warnings.append(f"unknown_language: {raw_lang}")
            lang = "other"
    else:
        lang = "zh" if _is_chinese_record(record) else "unknown"
    record["language"] = lang
    for field in ("source_evidence", "conflicts", "warnings", "candidates"):
        if not isinstance(record.get(field), list):
            record[field] = []
    record["warnings"] = warnings
    record["candidates"] = list(record.get("candidates") or [])
    verification = (text(record.get("verification")) or "unresolved").lower()
    if verification not in ALLOWED_VERIFICATIONS:
        warnings.append(f"invalid_verification: {verification}")
        verification = "unresolved"
    if verification in {"exact", "corroborated", "partial"} and not record["source_evidence"]:
        warnings.append(f"unverified_claim_downgraded: {verification}")
        verification = "unresolved"
    if record["conflicts"]:
        verification = "conflict"
    record["verification"] = verification
    record["warnings"] = dedupe(warnings)
    record["missing_fields"] = missing_fields(record)
    return record


def schema_issues(record: Any) -> list[dict[str, str]]:
    """Validate the deterministic record contract (assets/reference-record.schema.json)."""
    issues: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [{"field": "$", "issue": "not_object"}]
    for field in ("id", "type", "title", "authors", "language", "verification", "missing_fields"):
        if field not in record:
            issues.append({"field": field, "issue": "required"})
    if not isinstance(record.get("id"), str) or not str(record.get("id", "")).strip():
        issues.append({"field": "id", "issue": "nonempty_string_required"})
    if record.get("type") not in ALLOWED_TYPES:
        issues.append({"field": "type", "issue": "invalid_enum"})
    if record.get("language") not in ALLOWED_LANGUAGES:
        issues.append({"field": "language", "issue": "invalid_enum"})
    if record.get("verification") not in ALLOWED_VERIFICATIONS:
        issues.append({"field": "verification", "issue": "invalid_enum"})
    if record.get("title") is not None and not isinstance(record.get("title"), str):
        issues.append({"field": "title", "issue": "string_or_null_required"})
    if not isinstance(record.get("authors"), list):
        issues.append({"field": "authors", "issue": "array_required"})
    else:
        for index, author in enumerate(record["authors"]):
            if not isinstance(author, dict):
                issues.append({"field": f"authors[{index}]", "issue": "object_required"})
    year = record.get("year")
    if year is not None and (not isinstance(year, int) or isinstance(year, bool)):
        issues.append({"field": "year", "issue": "integer_or_null_required"})
    for field in ("venue", "volume", "issue", "pages", "doi", "url"):
        if record.get(field) is not None and not isinstance(record.get(field), str):
            issues.append({"field": field, "issue": "string_or_null_required"})
    for field in ("source_evidence", "missing_fields", "conflicts", "warnings"):
        if field in record and not isinstance(record.get(field), list):
            issues.append({"field": field, "issue": "array_required"})
    return issues


# ---------------------------------------------------------------------------
# BibTeX / JSON / JSONL parsing
# ---------------------------------------------------------------------------
def _parse_bib_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    pos = 0
    while pos < len(body):
        match = re.search(r"([A-Za-z][A-Za-z0-9_-]*)\s*=\s*", body[pos:])
        if not match:
            break
        name = match.group(1).lower()
        value_start = pos + match.end()
        if value_start >= len(body):
            break
        if body[value_start] == "{":
            depth = 1
            end = value_start + 1
            while end < len(body) and depth:
                if body[end] == "{" and (end == 0 or body[end - 1] != "\\"):
                    depth += 1
                elif body[end] == "}" and (end == 0 or body[end - 1] != "\\"):
                    depth -= 1
                end += 1
            value = body[value_start + 1:end - 1]
        elif body[value_start] == '"':
            end = value_start + 1
            while end < len(body):
                if body[end] == '"' and body[end - 1] != "\\":
                    break
                end += 1
            value = body[value_start + 1:end]
            end += 1
        else:
            end = body.find(",", value_start)
            if end < 0:
                end = len(body)
            value = body[value_start:end]
        fields[name] = value.strip()
        nxt = body.find(",", end)
        pos = nxt + 1 if nxt >= 0 else len(body)
    return fields


def _bib_to_record(item: dict[str, Any]) -> dict[str, Any]:
    entry_type = normalize_type(item.get("_bibtex_type") or item.get("type"))
    original = {key: value for key, value in item.items() if key != "_bibtex_type"}
    original["bibtex_entry_type"] = text(item.get("_bibtex_type")) or entry_type
    return {
        "id": item.get("id"),
        "type": entry_type,
        "title": item.get("title"),
        "authors": item.get("author"),
        "year": item.get("year"),
        "venue": (
            item.get("journal")
            or item.get("booktitle")
            or item.get("school")
            or item.get("institution")
            or item.get("publisher")
        ),
        "volume": item.get("volume"),
        "issue": item.get("number") or item.get("issue"),
        "pages": item.get("pages"),
        "doi": item.get("doi"),
        "url": item.get("url"),
        "language": item.get("language"),
        "original": original,
    }


def parse_bibtex(text_value: str) -> list[dict[str, Any]]:
    """Parse common BibTeX entries without evaluating macros or executing TeX."""
    entries: list[dict[str, Any]] = []
    start_re = re.compile(r"@([A-Za-z]+)\s*([{(])")
    cursor = 0
    while True:
        match = start_re.search(text_value, cursor)
        if not match:
            break
        opening = match.end() - 1
        closing = "}" if text_value[opening] == "{" else ")"
        depth = 0
        in_quote = False
        escaped = False
        end = None
        for pos in range(opening, len(text_value)):
            char = text_value[pos]
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
                continue
            if char == '"':
                in_quote = not in_quote
            if in_quote:
                continue
            if char == text_value[opening]:
                depth += 1
            elif char == closing:
                depth -= 1
                if depth == 0:
                    end = pos
                    break
        if end is None:
            break
        body = text_value[match.end():end]
        comma = body.find(",")
        if comma < 0:
            cursor = end + 1
            continue
        key = body[:comma].strip()
        fields = _parse_bib_fields(body[comma + 1:])
        # Keep the BibTeX entry type separate: a legitimate type = {...} field must not
        # overwrite @phdthesis, @mastersthesis, or another entry kind.
        item: dict[str, Any] = {"id": key, "_bibtex_type": match.group(1).lower()}
        item.update(fields)
        entries.append(_bib_to_record(item))
        cursor = end + 1
    return entries


def load_input(path: str, normalize: bool = True, suffix: Optional[str] = None) -> list[dict[str, Any]]:
    source = Path(path)
    try:
        raw = source.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise AuditError(f"无法读取输入文件 {source}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise AuditError(f"输入文件 {source} 不是 UTF-8 文本: {exc}") from exc
    real_suffix = (suffix if suffix is not None else source.suffix).lower()
    if real_suffix in {".bib", ".bibtex"}:
        values: Any = parse_bibtex(raw)
    else:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            values = []
            for line_no, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    values.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise AuditError(f"第 {line_no} 行不是合法 JSON: {exc.msg}") from exc
        else:
            if isinstance(parsed, list):
                values = parsed
            elif isinstance(parsed, dict):
                container = None
                for key in ("references", "items", "records"):
                    if isinstance(parsed.get(key), list):
                        container = parsed[key]
                        break
                if container is not None:
                    values = container
                elif any(key in parsed for key in ("id", "title", "doi", "author", "authors")):
                    values = [parsed]
                else:
                    raise AuditError("JSON 对象需为单条记录、记录数组，或包含 references/items/records 数组的对象")
            else:
                raise AuditError("输入必须是 JSON 数组、JSONL、BibTeX 或包含 references/items/records 的 JSON 对象")
    if not isinstance(values, list):
        raise AuditError("输入必须是 JSON 数组、JSONL、BibTeX 或包含 references/items/records 的 JSON 对象")
    for index, item in enumerate(values):
        if not isinstance(item, dict):
            raise AuditError(f"第 {index + 1} 条记录不是 JSON 对象")
    if normalize:
        return [normalize_record(item, index) for index, item in enumerate(values)]
    return values


def write_records(path: str, records: Sequence[dict[str, Any]], json_array: bool = False) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="\n") as handle:
        if json_array or destination.suffix.lower() == ".json":
            json.dump(list(records), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        else:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


# ---------------------------------------------------------------------------
# Similarity / merge
# ---------------------------------------------------------------------------
def title_similarity(left: Any, right: Any) -> float:
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _name_parts(author: dict[str, Any]) -> set[str]:
    """Order-insensitive name tokens so 'Lee, Min' matches 'Min Lee'."""
    family = text(author.get("family")) or ""
    given = text(author.get("given")) or ""
    source = f"{family} {given}" if (family or given) else (text(author.get("raw")) or "")
    return set(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", source.lower()))


def _names_match(left: set[str], right: set[str]) -> bool:
    if not left or not right:
        return False
    if left == right:
        return True
    shared = left & right
    if not shared:
        return False
    return len(shared) / max(len(left), len(right)) >= 0.5


def author_similarity(left: Sequence[dict[str, Any]], right: Sequence[dict[str, Any]]) -> float:
    a = [parts for parts in (_name_parts(author) for author in (left or [])) if parts]
    b = [parts for parts in (_name_parts(author) for author in (right or [])) if parts]
    if not a or not b:
        return 0.0
    matched_a = sum(1 for x in a if any(_names_match(x, y) for y in b))
    matched_b = sum(1 for y in b if any(_names_match(x, y) for x in a))
    return max(matched_a, matched_b) / max(1, min(len(a), len(b)))


def candidate_score(base: dict[str, Any], candidate: dict[str, Any]) -> float:
    title = title_similarity(base.get("title"), candidate.get("title"))
    authors = author_similarity(base.get("authors") or [], candidate.get("authors") or [])
    byear, cyear = parse_year(base.get("year")), parse_year(candidate.get("year"))
    year = 1.0 if byear and cyear and abs(byear - cyear) <= 1 else (0.4 if not byear or not cyear else 0.0)
    return round(title * 0.7 + authors * 0.2 + year * 0.1, 4)


def _norm_scalar(value: Any) -> str:
    value = str(value or "")
    value = DASH_RE.sub("-", value)
    value = re.sub(r"\s+", " ", value).strip().lower()
    return value.strip(" .,;:")


def _same_value(field: str, left: Any, right: Any) -> bool:
    if field == "doi":
        return normalize_doi(left) == normalize_doi(right)
    if field == "year":
        return parse_year(left) == parse_year(right)
    if field == "title":
        return title_similarity(left, right) >= 0.96
    if field == "authors":
        return author_similarity(left or [], right or []) >= 0.75
    if field == "pages":
        return re.sub(r"-+", "-", _norm_scalar(left).replace(" ", "")) == re.sub(r"-+", "-", _norm_scalar(right).replace(" ", ""))
    return _norm_scalar(left) == _norm_scalar(right)


def merge_record(
    base: dict[str, Any],
    incoming: dict[str, Any],
    provider: str,
    score: Optional[float] = None,
    locator: Optional[str] = None,
    retrieved_at: Optional[str] = None,
) -> None:
    """Fill missing fields only; existing values are preserved and disagreements become conflicts."""
    for field in FIELD_NAMES:
        value = incoming.get(field)
        if field == "authors":
            value = normalize_authors(value)
        elif field == "doi":
            value = normalize_doi(value)
        elif field == "year":
            value = parse_year(value)
        elif field == "title":
            value = clean_title(value) or None
        else:
            value = text(value)
        if not value:
            continue
        if not base.get(field):
            base[field] = value
        elif not _same_value(field, base[field], value):
            conflict = {
                "field": field,
                "existing": base[field],
                "incoming": value,
                "provider": provider,
            }
            existing_conflicts = base.setdefault("conflicts", [])
            duplicate = any(
                c.get("field") == field and c.get("incoming") == value and c.get("existing") == base[field]
                for c in existing_conflicts
            )
            if not duplicate:
                existing_conflicts.append(conflict)
    evidence: dict[str, Any] = {"provider": provider, "locator": locator or provider}
    if retrieved_at:
        evidence["retrieved_at"] = retrieved_at
    if score is not None:
        evidence["match_score"] = round(score, 4)
    base.setdefault("source_evidence", []).append(evidence)


# ---------------------------------------------------------------------------
# normalize command
# ---------------------------------------------------------------------------
def cmd_normalize(args: argparse.Namespace) -> int:
    records = load_input(args.input, normalize=True)
    write_records(args.output, records, json_array=args.json_array)
    by_type: dict[str, int] = {}
    ver: dict[str, int] = {}
    warned = 0
    missing = 0
    for record in records:
        by_type[record["type"]] = by_type.get(record["type"], 0) + 1
        ver[record["verification"]] = ver.get(record["verification"], 0) + 1
        if record.get("warnings"):
            warned += 1
        if record.get("missing_fields"):
            missing += 1
    summary = {
        "command": "normalize",
        "records": len(records),
        "output": str(args.output),
        "by_type": dict(sorted(by_type.items())),
        "verification": dict(sorted(ver.items())),
        "records_with_warnings": warned,
        "records_missing_fields": missing,
        "notice": "离线规范化不会把任何记录升级为 exact/corroborated；联网核验后请运行 lookup-plan / apply-lookup。",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# verify command
# ---------------------------------------------------------------------------
def cmd_verify(args: argparse.Namespace) -> int:
    path = Path(args.input)
    suffix = path.suffix.lower()
    if suffix in {".bib", ".bibtex"}:
        records = load_input(str(path), normalize=True)
    else:
        records = load_input(str(path), normalize=False)
    failures: list[dict[str, Any]] = []
    by_issue: dict[str, int] = {}
    verification_counts: dict[str, int] = {}
    ids_seen: dict[str, str] = {}
    doi_groups: dict[str, list[str]] = {}
    title_groups: dict[str, list[str]] = {}
    near_pairs: list[dict[str, Any]] = []
    prior: list[dict[str, Any]] = []

    def fail(item: dict[str, Any]) -> None:
        failures.append(item)
        issue = item["issue"]
        by_issue[issue] = by_issue.get(issue, 0) + 1

    for index, raw in enumerate(records):
        raw_id = text(raw.get("id")) or f"ref-{index + 1:04d}"
        issues = schema_issues(raw)
        if issues:
            for entry in issues:
                fail({"id": raw_id, "issue": "schema", "field": entry["field"], "schema_issue": entry["issue"]})
            continue
        work = normalize_record(raw, index)
        rid = work["id"]
        if rid in ids_seen:
            fail({"id": rid, "other": ids_seen[rid], "issue": "duplicate_id"})
        else:
            ids_seen[rid] = rid
        for warning in work.get("warnings", []):
            if warning.startswith("invalid_doi"):
                fail({"id": rid, "issue": "invalid_doi", "detail": warning})
            elif warning.startswith("unverified_claim_downgraded"):
                fail({"id": rid, "issue": "unverified_verification", "detail": warning})
        verification = work["verification"]
        verification_counts[verification] = verification_counts.get(verification, 0) + 1
        if work.get("language") == "other" and any(str(w).startswith("unknown_language") for w in work.get("warnings", [])):
            fail({"id": rid, "issue": "unknown_language", "detail": "language not recognized; mapped to 'other'"})

        doi = normalize_doi(work.get("doi"))
        if doi:
            doi_groups.setdefault(doi, []).append(rid)
            if len(doi_groups[doi]) > 1:
                fail({"id": rid, "other": doi_groups[doi][0], "issue": "duplicate_doi", "doi": doi})
        title_norm = normalize_title(work.get("title"))
        if title_norm and len(title_norm) >= 6:
            title_groups.setdefault(title_norm, []).append(rid)
            if len(title_groups[title_norm]) > 1:
                fail({"id": rid, "other": title_groups[title_norm][0], "issue": "duplicate_title", "title": work.get("title")})

        missing = work.get("missing_fields") or []
        if missing:
            fail({"id": rid, "issue": "missing_fields", "fields": missing})
        if work.get("conflicts"):
            fail({"id": rid, "issue": "recorded_conflict", "conflicts": work["conflicts"]})
        if verification in {"unresolved", "partial", "conflict", "rejected"} or missing:
            fail({
                "id": rid,
                "issue": "needs_review",
                "verification": verification,
                "missing_fields": missing,
            })

        # Near-duplicate detection against earlier records (title + author + year evidence).
        for prev in prior:
            prev_doi = prev["doi"]
            if doi and prev_doi and doi == prev_doi:
                continue
            if title_norm and prev["title_norm"] and title_norm == prev["title_norm"]:
                continue
            sim = title_similarity(work.get("title"), prev["record"].get("title"))
            if sim < 0.90:
                continue
            asim = author_similarity(work.get("authors") or [], prev["record"].get("authors") or [])
            byear, pyear = work.get("year"), prev["record"].get("year")
            year_ok = not (byear and pyear) or abs(byear - pyear) <= 1
            both_authors = bool(work.get("authors")) and bool(prev["record"].get("authors"))
            if not year_ok:
                continue
            if both_authors and asim < 0.5:
                continue
            if not both_authors and sim < 0.96:
                continue
            pair = {
                "a": rid,
                "b": prev["id"],
                "title_similarity": round(sim, 4),
                "author_similarity": round(asim, 4),
                "year": [byear, pyear],
            }
            near_pairs.append(pair)
            fail({
                "id": rid,
                "other": prev["id"],
                "issue": "near_duplicate",
                "title_similarity": round(sim, 4),
                "author_similarity": round(asim, 4),
            })
        prior.append({"id": rid, "doi": doi, "title_norm": title_norm, "record": work})

    dup_doi = {key: ids for key, ids in doi_groups.items() if len(ids) > 1}
    dup_title = {key: ids for key, ids in title_groups.items() if len(ids) > 1}
    report = {
        "schema": "reference-audit/verify/v1",
        "input": str(args.input),
        "records": len(records),
        "ok": not failures,
        "summary": {
            "by_issue": dict(sorted(by_issue.items())),
            "failures": len(failures),
            "verification": dict(sorted(verification_counts.items())),
            "duplicate_doi_groups": dup_doi,
            "duplicate_title_groups": dup_title,
            "near_duplicate_pairs": near_pairs,
        },
        "failures": failures,
    }
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[reference-audit] verify: records={len(records)} ok={report['ok']} failures={len(failures)}")
        print(f"  by_issue: {json.dumps(report['summary']['by_issue'], ensure_ascii=False)}")
        print(f"  verification: {json.dumps(report['summary']['verification'], ensure_ascii=False)}")
        dup = report["summary"]
        print(
            f"  duplicates: doi_groups={len(dup['duplicate_doi_groups'])} "
            f"title_groups={len(dup['duplicate_title_groups'])} near_pairs={len(dup['near_duplicate_pairs'])}"
        )
        shown = 0
        for item in failures:
            if shown >= 40:
                break
            shown += 1
            detail = {k: v for k, v in item.items() if k not in ("id", "issue")}
            detail_text = json.dumps(detail, ensure_ascii=False) if detail else ""
            print(f"[FAIL] {item['id']} {item['issue']} {detail_text[:200]}")
        if len(failures) > shown:
            print(f"  ... 另有 {len(failures) - shown} 条问题；完整明细见 --output 或 --json")
        if args.output:
            print(f"  report: {args.output}")
    return 0 if report["ok"] else 2


# ---------------------------------------------------------------------------
# lookup-plan command
# ---------------------------------------------------------------------------
def _first_author_text(record: dict[str, Any]) -> Optional[str]:
    authors = record.get("authors") or []
    if not authors:
        return None
    author = authors[0]
    return text(author.get("family") or author.get("raw"))


def cmd_lookup_plan(args: argparse.Namespace) -> int:
    records = load_input(args.input, normalize=True)
    tasks: list[dict[str, Any]] = []
    for record in records:
        needs = (
            args.all
            or record.get("verification") not in {"exact", "corroborated"}
            or bool(record.get("missing_fields"))
            or bool(record.get("conflicts"))
        )
        if not needs:
            continue
        doi = normalize_doi(record.get("doi"))
        queries: list[dict[str, str]] = []
        title = record.get("title") or ""
        if doi:
            queries.append({
                "kind": "doi-crossref",
                "url": f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}",
                "purpose": "DOI 精确题录（Crossref）",
            })
            if record.get("type") in {"dataset", "preprint"}:
                queries.append({
                    "kind": "doi-datacite",
                    "url": f"https://api.datacite.org/dois/{urllib.parse.quote(doi, safe='')}",
                    "purpose": "DOI 精确题录（DataCite）",
                })
            queries.append({
                "kind": "doi-resolver",
                "url": f"https://doi.org/{urllib.parse.quote(doi, safe='/')}",
                "purpose": "出版商/机构官方落地页：核对版本、勘误、撤稿/表达关切",
            })
        elif title:
            params = f"query.title={urllib.parse.quote(title)}&rows=3"
            first_author = _first_author_text(record)
            if first_author:
                params += f"&query.author={urllib.parse.quote(first_author)}"
            queries.append({
                "kind": "title-crossref",
                "url": f"https://api.crossref.org/works?{params}",
                "purpose": "无 DOI：按标题+第一作者检索候选，只保留少量候选并逐项匹配",
            })
            if record.get("type") in {"dataset", "preprint"}:
                queries.append({
                    "kind": "title-datacite",
                    "url": "https://api.datacite.org/dois?query=" + urllib.parse.quote(f'titles.title:"{title}"') + "&page[size]=3",
                    "purpose": "无 DOI 的数据集/预印本：DataCite 标题检索",
                })
            queries.append({
                "kind": "title-openalex",
                "url": "https://api.openalex.org/works?search=" + urllib.parse.quote(title) + "&per-page=3",
                "purpose": "补充候选来源（OpenAlex）；仅作线索，最终回到官方记录",
            })
        tasks.append({
            "id": record["id"],
            "title": record.get("title"),
            "type": record.get("type"),
            "doi": doi,
            "year": record.get("year"),
            "first_author": _first_author_text(record),
            "verification": record.get("verification"),
            "missing_fields": record.get("missing_fields") or [],
            "queries": queries,
            "checks": ["题名", "作者", "年份", "载体（期刊/会议/出版社）", "卷期页码/文章编号", "DOI", "版本/勘误/撤稿状态"],
        })
    payload = {
        "schema": "reference-audit/lookup-plan/v1",
        "generated_at": utc_now(),
        "input": str(args.input),
        "count": len(tasks),
        "authorization_notice": "联网前确认用户已授权将公开题名/作者/DOI 发送到 Crossref/DataCite/OpenAlex 等公开服务；未发表或保密材料保持离线。",
        "how_to_use": [
            "用 web_fetch 或联网搜索逐条打开 queries；也可直接 web_fetch https://api.crossref.org/works/<DOI> 获取 JSON。",
            "每条记录人工核对标题、作者、年份、载体与 DOI；只采纳身份匹配的候选，不把首个结果或相似度当结论。",
            "把结果写入 lookup-results.json（格式见 lookup_results_format），再运行 apply-lookup。",
            "not_found / request_failed 也如实记录；不要编造候选或把未查清写成已核实。",
        ],
        "lookup_results_format": {
            "items": [
                {
                    "id": "<task id>",
                    "provider": "crossref | datacite | openalex | pubmed | arxiv | publisher | other",
                    "locator": "<实际查询 URL 或官方记录 URL>",
                    "retrieved_at": "YYYY-MM-DD",
                    "status": "ok | not_found | request_failed",
                    "candidates": [
                        {
                            "title": "...", "authors": ["..."], "year": 2024,
                            "venue": "...", "volume": "...", "issue": "...", "pages": "...",
                            "doi": "10.xxxx/...", "url": "https://...", "type": "article",
                        }
                    ],
                }
            ]
        },
        "tasks": tasks,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[reference-audit] lookup-plan: tasks={len(tasks)} (of {len(records)} records) -> {out}\n"
        "提示：脚本不联网；请用 web_fetch / 联网搜索按 queries 获取公开题录，保存为 lookup-results.json 后运行 apply-lookup。"
    )
    return 0


# ---------------------------------------------------------------------------
# apply-lookup command
# ---------------------------------------------------------------------------
def _normalize_candidate(candidate: dict[str, Any], default_provider: str) -> dict[str, Any]:
    provider = text(candidate.get("provider")) or default_provider or "unknown"
    pages = candidate.get("pages") or candidate.get("page") or candidate.get("article-number") or candidate.get("article_number")
    return {
        "title": clean_title(candidate.get("title")) or None,
        "authors": normalize_authors(candidate.get("authors") if candidate.get("authors") is not None else candidate.get("author")),
        "year": parse_year(candidate.get("year") if candidate.get("year") not in (None, "") else candidate.get("published")),
        "venue": text(candidate.get("venue") or candidate.get("container_title") or candidate.get("container-title") or candidate.get("journal") or candidate.get("booktitle")),
        "volume": text(candidate.get("volume")),
        "issue": text(candidate.get("issue")),
        "pages": text(pages),
        "doi": normalize_doi(candidate.get("doi") if candidate.get("doi") not in (None, "") else candidate.get("DOI")),
        "url": text(candidate.get("url") or candidate.get("URL")),
        "type": normalize_type(candidate.get("type")) if candidate.get("type") else None,
        "provider": provider,
    }


def load_lookup(path: str) -> list[dict[str, Any]]:
    raw = Path(path).read_text(encoding="utf-8-sig")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AuditError(f"lookup 文件不是合法 JSON: {exc}") from exc
    items: Any = None
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("items", "results"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        if items is None:
            # Accept a mapping {id: {candidates: [...]}} produced by hand.
            mapped = []
            for key, value in data.items():
                if isinstance(value, dict) and any(field in value for field in ("candidates", "status", "provider", "locator")):
                    entry = dict(value)
                    entry.setdefault("id", key)
                    mapped.append(entry)
            if mapped:
                items = mapped
    if not isinstance(items, list):
        raise AuditError("lookup 文件应为 {\"items\": [...]}、{\"results\": [...]}、记录数组或 id 映射")
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise AuditError(f"lookup items[{index}] 不是对象")
        if not text(item.get("id")):
            raise AuditError(f"lookup items[{index}] 缺少 id")
        normalized.append(item)
    return normalized


def _author_ok(base_authors: Sequence[dict[str, Any]], cand_authors: Sequence[dict[str, Any]]) -> bool:
    if not base_authors or not cand_authors:
        return True
    return author_similarity(base_authors, cand_authors) >= 0.5


def _year_ok(base: dict[str, Any], cand: dict[str, Any]) -> bool:
    byear, cyear = parse_year(base.get("year")), parse_year(cand.get("year"))
    return not (byear and cyear) or abs(byear - cyear) <= 1


def _apply_one(record: dict[str, Any], item: dict[str, Any]) -> str:
    provider_default = text(item.get("provider")) or "unknown"
    locator = text(item.get("locator")) or ""
    retrieved_at = text(item.get("retrieved_at")) or ""
    raw_candidates = item.get("candidates") or []
    if not isinstance(raw_candidates, list):
        raw_candidates = []
    status = (text(item.get("status")) or ("ok" if raw_candidates else "not_found")).lower()
    candidates = [c for c in (_normalize_candidate(raw, provider_default) for raw in raw_candidates if isinstance(raw, dict)) if c.get("title") or c.get("doi")]
    if not candidates:
        warning = "lookup_request_failed" if status in {"request_failed", "error", "timeout"} else "lookup_not_found"
        record["warnings"] = dedupe(list(record.get("warnings") or []) + [warning])
        return warning
    base_authors = record.get("authors") or []
    scored: list[dict[str, Any]] = []
    for candidate in candidates:
        tsim = title_similarity(record.get("title"), candidate.get("title"))
        c_doi = normalize_doi(candidate.get("doi"))
        b_doi = normalize_doi(record.get("doi"))
        doi_match = bool(b_doi and c_doi and b_doi == c_doi)
        asim = author_similarity(base_authors, candidate.get("authors") or [])
        scored.append({
            "candidate": candidate,
            "tsim": tsim,
            "doi_match": doi_match,
            "asim": asim,
            "year_ok": _year_ok(record, candidate),
            "score": candidate_score(record, candidate),
        })
    scored.sort(key=lambda row: (row["doi_match"], row["score"], row["tsim"]), reverse=True)
    chosen: Optional[dict[str, Any]] = None
    conflict_kind: Optional[str] = None
    for row in scored:
        candidate = row["candidate"]
        c_doi = normalize_doi(candidate.get("doi"))
        b_doi = normalize_doi(record.get("doi"))
        if row["doi_match"]:
            if row["tsim"] >= 0.88 or not record.get("title") or not candidate.get("title"):
                chosen = row
                conflict_kind = None
            else:
                chosen = row
                conflict_kind = "doi_title_mismatch"
            break
        if row["tsim"] < 0.90:
            continue
        if b_doi and c_doi and b_doi != c_doi:
            if _author_ok(base_authors, candidate.get("authors") or []) and row["year_ok"]:
                chosen = row
                conflict_kind = "doi_mismatch"
                break
            continue
        if not _author_ok(base_authors, candidate.get("authors") or []):
            continue
        if not row["year_ok"]:
            continue
        chosen = row
        conflict_kind = None
        break
    if chosen is None:
        record["warnings"] = dedupe(list(record.get("warnings") or []) + ["lookup_no_acceptable_match"])
        record["lookup_candidates"] = [
            {
                "title": row["candidate"].get("title"),
                "year": row["candidate"].get("year"),
                "doi": row["candidate"].get("doi"),
                "provider": row["candidate"].get("provider"),
                "score": row["score"],
            }
            for row in scored[:3]
        ]
        return "no_match"
    candidate = chosen["candidate"]
    provider = candidate.get("provider") or provider_default
    if conflict_kind == "doi_title_mismatch":
        conflict = {
            "field": "title",
            "existing": record.get("title"),
            "incoming": candidate.get("title"),
            "provider": provider,
            "reason": "doi_match_but_title_mismatch",
        }
        if conflict not in record.setdefault("conflicts", []):
            record["conflicts"].append(conflict)
        evidence: dict[str, Any] = {"provider": provider, "locator": locator or provider, "match_score": round(chosen["score"], 4), "note": "doi_match_but_title_mismatch"}
        if retrieved_at:
            evidence["retrieved_at"] = retrieved_at
        record.setdefault("source_evidence", []).append(evidence)
        record["verification"] = "conflict"
        record["missing_fields"] = missing_fields(record)
        return "conflict"
    if conflict_kind == "doi_mismatch":
        conflict = {
            "field": "doi",
            "existing": normalize_doi(record.get("doi")),
            "incoming": normalize_doi(candidate.get("doi")),
            "provider": provider,
            "reason": "title_match_but_doi_mismatch",
        }
        if conflict not in record.setdefault("conflicts", []):
            record["conflicts"].append(conflict)
    merge_record(record, candidate, provider, score=chosen["score"], locator=locator, retrieved_at=retrieved_at)
    record["missing_fields"] = missing_fields(record)
    if record.get("conflicts"):
        record["verification"] = "conflict"
        return "conflict"
    # Identity verification and field completeness are separate dimensions:
    # missing optional/recommended fields are reported via missing_fields and
    # must not hide a successful DOI/title match.
    if chosen["doi_match"] and provider.lower() in {"crossref", "datacite"}:
        record["verification"] = "exact"
        return "exact"
    record["verification"] = "corroborated"
    return "corroborated"


def cmd_apply_lookup(args: argparse.Namespace) -> int:
    records = load_input(args.input, normalize=True)
    items = load_lookup(args.lookup)
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        key = str(item.get("id"))
        if key in by_id:
            raise AuditError(f"lookup 文件中存在重复 id: {key!r}")
        by_id[key] = item
    outcomes: dict[str, int] = {}
    pending = 0
    record_ids = {str(r["id"]) for r in records}
    for record in records:
        item = by_id.get(str(record["id"]))
        if item is None:
            pending += 1
            record["warnings"] = dedupe(list(record.get("warnings") or []) + ["lookup_missing"])
            continue
        outcome = _apply_one(record, item)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    write_records(args.output, records, json_array=args.json_array)
    ver: dict[str, int] = {}
    for record in records:
        ver[record["verification"]] = ver.get(record["verification"], 0) + 1
    unknown_ids = sorted(set(by_id) - record_ids)
    summary = {
        "command": "apply-lookup",
        "records": len(records),
        "looked_up": len(records) - pending,
        "pending": pending,
        "outcomes": dict(sorted(outcomes.items())),
        "verification": dict(sorted(ver.items())),
        "unknown_lookup_ids": unknown_ids,
        "output": str(args.output),
        "notice": "exact=DOI 由 Crossref/DataCite 精确匹配且题名一致、无冲突；corroborated=按题名+作者+年份匹配；conflict/unresolved 需人工复核；字段缺失单独列在 missing_fields，不改变 exact/corroborated。脚本不判断正文引用是否支持主张。",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# render command
# ---------------------------------------------------------------------------
def _author_label(author: dict[str, Any], style: str) -> str:
    raw = text(author.get("raw"))
    family, given = text(author.get("family")), text(author.get("given"))
    if raw and not family and not given:
        return raw
    is_cjk_name = bool(CJK_RE.search(f"{family or ''}{given or ''}")) and not bool(re.search(r"[A-Za-z]", f"{family or ''}{given or ''}"))
    if style.startswith("gbt"):
        if is_cjk_name:
            return f"{family or ''}{given or ''}" or raw or "[缺失]"
        initials = _given_initials(given, periods=False)
        return " ".join(part for part in ((family or "").upper(), initials) if part) or raw or "[缺失]"
    if style == "apa-article-draft":
        if is_cjk_name:
            return f"{family or ''}{given or ''}" or raw or "[缺失]"
        initials = _given_initials(given, periods=True)
        return ", ".join(part for part in (family, initials) if part) or raw or "[缺失]"
    if is_cjk_name:
        return f"{family or ''}{given or ''}" or raw or "[缺失]"
    return ", ".join(part for part in (family, given) if part) or raw or "[缺失]"


def _given_initials(given: Optional[str], periods: bool) -> str:
    initials = []
    for token in re.split(r"[\s-]+", given or ""):
        letters = re.findall(r"[^\W\d_]", token, flags=re.UNICODE)
        if letters:
            initials.append(letters[0].upper() + ("." if periods else ""))
    return " ".join(initials)


def _authors(record: dict[str, Any], style: str) -> str:
    values = [_author_label(author, style) for author in record.get("authors") or []]
    if not values:
        return "[缺失]"
    if style == "mla-article-draft":
        if len(values) == 1:
            return values[0]
        return values[0] + ", et al"
    if style == "apa-article-draft":
        if len(values) > 20:
            return ", ".join(values[:19]) + ", ... " + values[-1]
        if len(values) == 1:
            return values[0]
        if len(values) == 2:
            return " & ".join(values)
        return ", ".join(values[:-1]) + ", & " + values[-1]
    return ", ".join(values)


def _missing(value: Any) -> str:
    return str(value) if value not in (None, "", []) else "[缺失]"


def render_record(record: dict[str, Any], style: str, number: int) -> str:
    if style not in DRAFT_STYLES:
        raise ValueError(f"不支持的草稿样式: {style}")
    if record.get("type") != "article":
        record_id = record.get("id") or f"ref-{number:04d}"
        return f"[需样式引擎] {record_id}: type={record.get('type') or 'unknown'} 不支持内置期刊条目草稿。"
    title, year, venue = _missing(record.get("title")), _missing(record.get("year")), _missing(record.get("venue"))
    authors = _authors(record, style)
    volume, issue, pages = _missing(record.get("volume")), _missing(record.get("issue")), _missing(record.get("pages"))
    doi = normalize_doi(record.get("doi"))
    doi_text = f" https://doi.org/{doi}" if doi else " [缺失 DOI]"
    if style == "gbt-article-draft":
        volume_issue = f"{volume}({issue})" if record.get("volume") and record.get("issue") else volume if record.get("volume") else issue if record.get("issue") else "[缺失卷期]"
        return f"[{number}] {authors}. {title}[J]. {venue}, {year}, {volume_issue}: {pages}." + (f" DOI: {doi}." if doi else " DOI: [缺失].")
    if style == "apa-article-draft":
        volume_issue = volume + (f"({record.get('issue')})" if record.get("issue") else "") if record.get("volume") else "[缺失卷期]"
        return f"{authors} ({year}). {title}. {venue}, {volume_issue}, {pages}." + (doi_text + "." if doi else "")
    if style == "mla-article-draft":
        volume_issue = f"vol. {volume}, no. {issue}" if record.get("volume") and record.get("issue") else f"vol. {volume}" if record.get("volume") else f"no. {issue}" if record.get("issue") else "[缺失卷期]"
        return f"{authors}. \"{title}.\" {venue}, {volume_issue}, {year}, pp. {pages}." + (doi_text + "." if doi else "")
    raise AssertionError("unreachable draft style")


def render_records(records: Sequence[dict[str, Any]], style: str) -> str:
    entries = [render_record(normalize_record(record, index), style, index + 1) for index, record in enumerate(records)]
    return "\n\n".join([DRAFT_NOTICE, *entries]) + "\n"


def cmd_render(args: argparse.Namespace) -> int:
    records = load_input(args.input, normalize=True)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_records(records, args.style), encoding="utf-8")
    unsupported = [record["id"] for record in records if record.get("type") != "article"]
    needs_review = [
        record["id"] for record in records
        if record.get("verification") not in {"exact", "corroborated"} or record.get("missing_fields")
    ]
    summary = {
        "draft_only": True,
        "records": len(records),
        "unsupported_type_ids": unsupported,
        "needs_review_ids": needs_review,
        "authoritative_style_engine_required": True,
        "output": str(destination),
        "notice": "DRAFT ONLY：仅常见期刊条目的粗略草稿，不是 GB/T 7714、APA、MLA 的完整实现；投稿前须用权威样式引擎/期刊要求核对。",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if unsupported or needs_review else 0


# ---------------------------------------------------------------------------
# cite-check command
# ---------------------------------------------------------------------------
LATEX_CITE_RE = re.compile(
    r"\\(?:autocites|parencites|textcites|citeyearpar|citeauthor|citet|citep|citealp|citealt|citeyear|autocite|parencite|textcite|footcite|nocite|cites|cite)\*?(?:\s*\[[^\]]*\]){0,2}\s*\{([^}]*)\}"
)
PANDOC_BRACKET_RE = re.compile(r"\[([^\[\]\n]*@[^\[\]\n]+)\]")
PANDOC_KEY_RE = re.compile(r"@([A-Za-z0-9_][A-Za-z0-9_:.\-]*)")
NUMERIC_GROUP_RE = re.compile(r"(?<![!\\])\[(\d+(?:\s*[,，;；\-–—]\s*\d+)*)\](?!\()")
REF_HEADING_RE = re.compile(r"(?i)^\s*(?:#{1,6}\s*)?(?:references|bibliography|参考文献|引用文献|参考文献列表)\s*:?\s*$")
BIBITEM_RE = re.compile(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}")
FENCE_RE = re.compile(r"^\s*(?:~~~|~{3,}|\x60{3,})")


def _strip_tex_comment(line: str) -> str:
    match = re.search(r"(?<!\\)%", line)
    return line[:match.start()] if match else line


def _expand_numeric(expr: str) -> list[int]:
    numbers: list[int] = []
    for part in re.split(r"[,，;；]", expr):
        part = part.strip()
        match = re.fullmatch(r"(\d+)\s*[\-–—]\s*(\d+)", part)
        if match:
            start, end = int(match.group(1)), int(match.group(2))
            if start <= end:
                if end - start <= 200:
                    numbers.extend(range(start, end + 1))
                else:
                    numbers.extend([start, end])
            else:
                numbers.extend([start, end])
        elif re.fullmatch(r"\d+", part):
            numbers.append(int(part))
    return numbers


def _extract_citations(manuscript: str, mode: str) -> tuple[dict[Any, dict[str, Any]], bool, list[str], int]:
    lines = manuscript.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cited: dict[Any, dict[str, Any]] = {}
    nocite_all = False
    ref_start = len(lines)
    for index, line in enumerate(lines):
        if REF_HEADING_RE.match(line):
            ref_start = index
            break

    def record(key: Any, line_no: int) -> None:
        entry = cited.setdefault(key, {"count": 0, "lines": []})
        entry["count"] += 1
        if line_no not in entry["lines"]:
            entry["lines"].append(line_no)

    in_fence = False
    for index, raw_line in enumerate(lines[:ref_start]):
        line_no = index + 1
        if FENCE_RE.match(raw_line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        content = raw_line
        if mode == "latex":
            content = _strip_tex_comment(content)
            for match in LATEX_CITE_RE.finditer(content):
                prefix = content[:match.start()]
                command = re.match(r"\\([A-Za-z]+)", match.group(0))
                cmd = command.group(1) if command else ""
                keys = [part.strip() for part in match.group(1).split(",") if part.strip()]
                if cmd == "nocite":
                    if "*" in keys:
                        nocite_all = True
                    else:
                        for key in keys:
                            record(key, line_no)
                    continue
                for key in keys:
                    record(key, line_no)
        elif mode == "pandoc":
            content = re.sub(r"\x60[^\x60]*\x60", "", content)
            for match in PANDOC_BRACKET_RE.finditer(content):
                for key_match in PANDOC_KEY_RE.finditer(match.group(1)):
                    key = key_match.group(1).rstrip(".:-")
                    if key:
                        record(key, line_no)
        else:
            content = re.sub(r"\x60[^\x60]*\x60", "", content)
            for match in NUMERIC_GROUP_RE.finditer(content):
                for number in _expand_numeric(match.group(1)):
                    record(number, line_no)
    return cited, nocite_all, lines[ref_start:], ref_start


def cmd_cite_check(args: argparse.Namespace) -> int:
    manuscript_path = Path(args.manuscript)
    try:
        manuscript = manuscript_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise AuditError(f"无法读取稿件 {manuscript_path}: {exc}") from exc
    suffix = manuscript_path.suffix.lower()
    mode = args.mode
    if mode == "auto":
        if suffix == ".tex" or LATEX_CITE_RE.search(manuscript):
            mode = "latex"
        elif re.search(r"\[[^\[\]\n]*@[A-Za-z0-9_]", manuscript):
            mode = "pandoc"
        elif re.search(r"\[\d+", manuscript):
            mode = "numeric"
        else:
            raise AuditError("未识别到文内引用；请用 --mode latex|pandoc|numeric 指定")
    cited, nocite_all, ref_lines, _ = _extract_citations(manuscript, mode)
    issues: list[dict[str, Any]] = []
    duplicate_keys: list[str] = []
    defined_keys: list[Any] = []
    defined_display: list[Any] = []
    if mode in {"latex", "pandoc"}:
        bib_keys: list[str] = []
        if args.bibliography:
            bib_records = load_input(args.bibliography, normalize=False)
            for index, record in enumerate(bib_records):
                key = text(record.get("id"))
                if not key:
                    raise AuditError(f"参考文献第 {index + 1} 条缺少 id/citation key（cite-check 需要条目 id 作为引用键）")
                bib_keys.append(key)
        elif mode == "latex":
            bib_keys = [key.strip() for key in BIBITEM_RE.findall(manuscript) if key.strip()]
            if not bib_keys:
                raise AuditError("latex 模式需要 --bibliography，或稿件内包含 \\bibitem{key} 列表")
        else:
            raise AuditError("pandoc 模式需要 --bibliography")
        seen: set[str] = set()
        for key in bib_keys:
            if key in seen and key not in duplicate_keys:
                duplicate_keys.append(key)
            seen.add(key)
        defined_keys = list(bib_keys)
        defined_display = list(bib_keys)
        if nocite_all:
            uncited: list[Any] = []
        else:
            uncited = [key for key in defined_keys if key not in cited]
        undefined = [key for key in cited if key not in seen]
        for key in duplicate_keys:
            issues.append({"code": "duplicate_bibliography_key", "key": key, "message": f"参考文献中存在重复引用键: {key}"})
    else:
        defined_numbers: list[int] = []
        if args.bibliography:
            bib_records = load_input(args.bibliography, normalize=False)
            defined_numbers = list(range(1, len(bib_records) + 1))
            defined_display = [f"[{n}] {text(r.get('title')) or ''}".strip() for n, r in enumerate(bib_records, 1)]
        else:
            for line in ref_lines:
                match = re.match(r"^\s*(?:\[(\d+)\]|(\d+)[.)、])\s+\S", line)
                if match:
                    defined_numbers.append(int(match.group(1) or match.group(2)))
            if not defined_numbers:
                raise AuditError("numeric 模式需要 --bibliography，或稿件 References/参考文献 小节中含编号条目（如 [1] ...）")
            defined_display = [f"[{n}]" for n in defined_numbers]
        defined_set = set(defined_numbers)
        cited_set = set(cited.keys())
        if nocite_all:
            uncited = []
        else:
            uncited = sorted(defined_set - cited_set)
        undefined = sorted(cited_set - defined_set)
        defined_keys = sorted(defined_set)
        defined_display = defined_display

    for key in undefined:
        issues.append({"code": "undefined_citation", "key": key, "message": f"文内引用 {key} 在参考文献中无对应条目"})
    for key in uncited:
        issues.append({"code": "uncited_entry", "key": key, "message": f"参考文献条目 {key} 未在正文中被引用"})

    cited_view: dict[str, dict[str, Any]] = {}
    for key, value in (cited.items() if mode != "numeric" else sorted(cited.items(), key=lambda item: int(item[0]))):
        cited_view[str(key)] = value
    report = {
        "schema": "reference-audit/cite-check/v1",
        "mode": mode,
        "manuscript": str(args.manuscript),
        "bibliography": str(args.bibliography) if args.bibliography else None,
        "ok": not issues,
        "summary": {
            "bibliography_entries": len(defined_keys),
            "unique_cited": len(cited),
            "total_citation_mentions": sum(entry["count"] for entry in cited.values()),
            "undefined": len(undefined),
            "uncited": len(uncited),
            "duplicate_bibliography_keys": len(duplicate_keys),
            "nocite_all": nocite_all,
        },
        "cited": cited_view,
        "defined": [str(k) for k in defined_keys] if mode != "numeric" else defined_keys,
        "defined_display": defined_display,
        "undefined": [str(k) for k in undefined] if mode != "numeric" else undefined,
        "uncited": [str(k) for k in uncited] if mode != "numeric" else uncited,
        "duplicate_keys": duplicate_keys,
        "issues": issues,
    }
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        summary = report["summary"]
        print(
            f"[reference-audit] cite-check ({mode}): entries={summary['bibliography_entries']} "
            f"unique_cited={summary['unique_cited']} mentions={summary['total_citation_mentions']} "
            f"undefined={summary['undefined']} uncited={summary['uncited']} duplicates={summary['duplicate_bibliography_keys']} ok={report['ok']}"
        )
        for issue in issues[:40]:
            print(f"[FAIL] {issue['code']}: {issue['message']}")
        if len(issues) > 40:
            print(f"  ... 另有 {len(issues) - 40} 条；完整明细见 --output 或 --json")
        if not issues:
            print("[OK] 文内引用与参考文献条目一一对应。")
        if args.output:
            print(f"  report: {args.output}")
    return 0 if report["ok"] else 2


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reference_audit.py",
        description="参考文献离线审计工具：BibTeX/JSON/JSONL 解析、规范化、题录体检、去重/冲突、核对草稿、引用草稿、文内-文后对应。不联网、不判断语义支持。",
        epilog="典型流程: normalize -> verify -> lookup-plan -> (web_fetch 保存 lookup-results.json) -> apply-lookup -> verify -> render/cite-check",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("normalize", help="离线解析并规范化 BibTeX/JSON/JSONL，保留原始值与警告")
    p.add_argument("--input", required=True, help="输入 .bib/.json/.jsonl 路径")
    p.add_argument("--output", required=True, help="输出规范化 JSONL（或 .json 数组）路径")
    p.add_argument("--json-array", action="store_true", help="输出 JSON 数组（默认 JSONL；.json 后缀自动为数组）")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("verify", help="离线体检：schema、字段完整性、DOI 格式、重复/近似重复、冲突与待核验状态")
    p.add_argument("--input", required=True, help="规范化 JSON/JSONL，或 .bib")
    p.add_argument("--output", help="可选：写入完整 JSON 报告路径")
    p.add_argument("--json", action="store_true", help="把完整报告打印到 stdout（JSON）")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("lookup-plan", help="生成待核验队列、DOI/题名查询 URL 与 lookup-results.json 填写格式（脚本不联网）")
    p.add_argument("--input", required=True, help="规范化 JSONL/JSON（normalize 输出）")
    p.add_argument("--output", required=True, help="输出 lookup-plan.json 路径")
    p.add_argument("--all", action="store_true", help="所有记录都生成任务（默认只列未核实/缺字段/有冲突的记录）")
    p.set_defaults(func=cmd_lookup_plan)

    p = sub.add_parser("apply-lookup", help="合并人工/web_fetch 保存的 lookup-results.json，记录证据并标记 exact/corroborated/partial/conflict/unresolved")
    p.add_argument("--input", required=True, help="规范化 JSONL/JSON（作为底稿）")
    p.add_argument("--lookup", required=True, help="lookup-results.json 路径（格式见 lookup-plan 输出）")
    p.add_argument("--output", required=True, help="输出合并后的 JSONL/JSON 路径")
    p.add_argument("--json-array", action="store_true", help="输出 JSON 数组（默认 JSONL；.json 后缀自动为数组）")
    p.set_defaults(func=cmd_apply_lookup)

    p = sub.add_parser("render", help="生成期刊条目引用草稿（DRAFT ONLY，非最终合规书目；需人工/样式引擎复核）")
    p.add_argument("--input", required=True, help="规范化/已核验 JSONL 或 .bib")
    p.add_argument("--output", required=True, help="输出 Markdown 草稿路径")
    p.add_argument("--style", required=True, choices=DRAFT_STYLES, help="草稿样式")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("cite-check", help="检查文内引用与文后参考文献对应（LaTeX \\cite/.bib、Pandoc @key、编号 [n]）")
    p.add_argument("--manuscript", required=True, help="稿件 .tex/.md/.txt 路径（UTF-8）")
    p.add_argument("--bibliography", help="参考文献 .bib/.json/.jsonl 路径（keyed 模式必需，除非 LaTeX 内含 \\bibitem；numeric 模式可选）")
    p.add_argument("--mode", choices=("auto", "latex", "pandoc", "numeric"), default="auto", help="引用模式（默认 auto）")
    p.add_argument("--output", help="可选：写入 JSON 报告路径")
    p.add_argument("--json", action="store_true", help="把完整报告打印到 stdout（JSON）")
    p.set_defaults(func=cmd_cite_check)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        args = build_parser().parse_args(argv)
        return args.func(args)
    except AuditError as exc:
        print(f"reference-audit: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("reference-audit: 已中断", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"reference-audit: 文件读写错误: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - defensive
        print(f"reference-audit: 运行错误: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

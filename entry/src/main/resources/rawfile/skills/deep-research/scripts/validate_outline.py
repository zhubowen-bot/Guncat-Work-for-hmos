#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deep Research 大纲与逐项结果的确定性校验器（纯标准库，无网络、不写文件）。

用法：
  python3 validate_outline.py outline --outline outline.json
  python3 validate_outline.py results --outline outline.json --results-dir results
  python3 validate_outline.py results --outline outline.json --results-dir results --allow-missing-items

退出码：0 通过（--strict 时无 warning）；1 校验失败；2 输入不可读或 JSON 解析失败。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

SCHEMA_VERSION = "1.0"
SOURCE_GRADES = ("S", "A", "B", "C", "D")
CITABLE_GRADES = {"S", "A", "B"}
SOURCE_TYPES = (
    "official",
    "primary_data",
    "academic",
    "authoritative_media",
    "industry_media",
    "professional_blog",
    "community",
    "ai_suspected",
)
CONFIDENCE = ("high", "medium", "low")
DETAIL_LEVELS = ("brief", "standard", "detailed")
OUTPUT_FORMATS = ("markdown", "docx", "html")
CHECK_STATUS = ("VERIFIED", "MINOR", "MAJOR", "UNVERIFIABLE")

ITEM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
FIELD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
SOURCE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATE_LOOSE_RE = re.compile(r"^\d{4}(?:-\d{2}){0,2}$")

OUTLINE_KEYS = {"schema_version", "topic", "research_question", "as_of", "scope", "output", "items", "fields", "execution"}
SCOPE_KEYS = {"geography", "time_window", "audience", "language", "notes"}
OUTPUT_KEYS = {"format", "path"}
ITEM_KEYS = {"id", "name", "category", "description", "must_cover"}
FIELD_KEYS = {"name", "label", "category", "description", "required", "detail_level"}
EXECUTION_KEYS = {"output_dir", "batch_size", "items_per_agent"}
RESULT_KEYS = {
    "schema_version", "item_id", "title", "researched_at", "fields", "uncertain",
    "sources", "claims", "conflicts", "counter_evidence", "gaps",
}
SOURCE_KEYS = {
    "id", "title", "publisher", "source_type", "grade", "url", "local_path",
    "published_at", "accessed_at", "locator", "quote", "notes",
}
CLAIM_KEYS = {"id", "claim", "source_ids", "confidence", "verified", "evidence_type", "notes"}
COUNTER_KEYS = {"claim", "source_ids", "impact", "notes"}
CONFLICT_KEYS = {"topic", "positions", "resolution", "notes"}
POSITION_KEYS = {"view", "source_ids"}


class InputError(Exception):
    """输入文件不可读 / JSON 结构无法解析。"""


def iso_date(value) -> bool:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def loose_date(value) -> bool:
    if not isinstance(value, str) or not DATE_LOOSE_RE.match(value):
        return False
    parts = value.split("-")
    try:
        date(int(parts[0]), int(parts[1]) if len(parts) > 1 else 1, int(parts[2]) if len(parts) > 2 else 1)
    except ValueError:
        return False
    return True


def safe_rel_path(value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    raw = value.strip().replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return False
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if not parts:
        return False
    return ".." not in parts


def nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def add_unknown_keys(obj: dict, allowed: set, path: str, warnings: list) -> None:
    for key in obj:
        if key not in allowed and not str(key).startswith("_"):
            warnings.append({"path": f"{path}.{key}", "message": "未定义的字段（将被忽略，请核对拼写）"})


def load_json(path: Path, label: str):
    if not path.exists():
        raise InputError(f"{label}不存在: {path}")
    if not path.is_file():
        raise InputError(f"{label}不是文件: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise InputError(f"{label}不是 UTF-8 文本: {path} ({exc})") from exc
    except json.JSONDecodeError as exc:
        raise InputError(f"{label} JSON 解析失败: {path} 第 {exc.lineno} 行第 {exc.colno} 列: {exc.msg}") from exc


# ---------------------------------------------------------------------------
# outline
# ---------------------------------------------------------------------------

def validate_outline_data(data):
    errors: list[dict] = []
    warnings: list[dict] = []

    def err(path: str, message: str) -> None:
        errors.append({"path": path, "message": message})

    def warn(path: str, message: str) -> None:
        warnings.append({"path": path, "message": message})

    if not isinstance(data, dict):
        err("outline", "顶层必须是 JSON 对象")
        return errors, warnings, {}

    add_unknown_keys(data, OUTLINE_KEYS, "outline", warnings)

    if data.get("schema_version") != SCHEMA_VERSION:
        err("outline.schema_version", f"必须为 {SCHEMA_VERSION!r}（当前 {data.get('schema_version')!r}）")

    if not nonempty_str(data.get("topic")):
        err("outline.topic", "缺少非空字符串 topic")
    if not nonempty_str(data.get("research_question")):
        err("outline.research_question", "缺少非空字符串 research_question（要回答的可判断问题）")
    as_of = data.get("as_of")
    if not iso_date(as_of):
        err("outline.as_of", "必须为 YYYY-MM-DD 格式的有效日期（研究基准日）")

    scope = data.get("scope")
    if not isinstance(scope, dict):
        err("outline.scope", "缺少对象 scope（研究边界）")
    else:
        add_unknown_keys(scope, SCOPE_KEYS, "outline.scope", warnings)
        for key in ("geography", "time_window"):
            if not nonempty_str(scope.get(key)):
                err(f"outline.scope.{key}", f"缺少非空字符串 scope.{key}")
        for key in ("audience", "language", "notes"):
            if key in scope and not nonempty_str(scope.get(key)):
                err(f"outline.scope.{key}", "如提供必须为非空字符串")

    output = data.get("output")
    if not isinstance(output, dict):
        err("outline.output", "缺少对象 output")
    else:
        add_unknown_keys(output, OUTPUT_KEYS, "outline.output", warnings)
        if output.get("format") not in OUTPUT_FORMATS:
            err("outline.output.format", f"必须为 {OUTPUT_FORMATS} 之一")
        if not safe_rel_path(output.get("path")):
            err("outline.output.path", "必须为工作区内相对路径（非绝对路径、不含 ..）")

    # items
    items = data.get("items")
    item_ids: dict[str, int] = {}
    item_names: dict[str, int] = {}
    if not isinstance(items, list) or not items:
        err("outline.items", "必须是非空数组（至少 1 个调研对象）")
        items = []
    for index, item in enumerate(items):
        base = f"outline.items[{index}]"
        if not isinstance(item, dict):
            err(base, "每个 item 必须是对象")
            continue
        add_unknown_keys(item, ITEM_KEYS, base, warnings)
        iid = item.get("id")
        if not isinstance(iid, str) or not ITEM_ID_RE.match(iid):
            err(f"{base}.id", "id 必须匹配 ^[a-z0-9][a-z0-9-]{0,47}$（用于结果文件名与引用）")
        elif iid in item_ids:
            err(f"{base}.id", f"id {iid!r} 与 items[{item_ids[iid]}] 重复")
        else:
            item_ids[iid] = index
        name = item.get("name")
        if not nonempty_str(name):
            err(f"{base}.name", "缺少非空字符串 name")
        elif name.strip() in item_names:
            warn(f"{base}.name", f"name {name.strip()!r} 与 items[{item_names[name.strip()]}] 重复；请确认是否应合并或改名")
        else:
            item_names[name.strip()] = index
        for key in ("category", "description"):
            if key in item and not nonempty_str(item.get(key)):
                err(f"{base}.{key}", "如提供必须为非空字符串")
        if "must_cover" in item and not isinstance(item.get("must_cover"), bool):
            err(f"{base}.must_cover", "必须为布尔值")

    # fields
    fields = data.get("fields")
    field_names: dict[str, int] = {}
    required_count = 0
    if not isinstance(fields, list) or not fields:
        err("outline.fields", "必须是非空数组（至少 1 个调研字段）")
        fields = []
    for index, field in enumerate(fields):
        base = f"outline.fields[{index}]"
        if not isinstance(field, dict):
            err(base, "每个 field 必须是对象")
            continue
        add_unknown_keys(field, FIELD_KEYS, base, warnings)
        fname = field.get("name")
        if not isinstance(fname, str) or not FIELD_NAME_RE.match(fname):
            err(f"{base}.name", "字段 key 必须匹配 ^[a-z][a-z0-9_]{0,47}$（结果 JSON 的属性名）")
        elif fname in field_names:
            err(f"{base}.name", f"字段 {fname!r} 与 fields[{field_names[fname]}] 重复")
        else:
            field_names[fname] = index
        for key in ("label", "category", "description"):
            if not nonempty_str(field.get(key)):
                err(f"{base}.{key}", f"缺少非空字符串 {key}")
        if "required" in field:
            if not isinstance(field.get("required"), bool):
                err(f"{base}.required", "必须为布尔值")
            elif field["required"]:
                required_count += 1
        if "detail_level" in field and field.get("detail_level") not in DETAIL_LEVELS:
            err(f"{base}.detail_level", f"必须为 {DETAIL_LEVELS} 之一")
    if fields and required_count == 0:
        warn("outline.fields", "没有任何必填字段；建议至少把 2-4 个决定结论的字段设为 required")

    # execution
    execution = data.get("execution")
    if not isinstance(execution, dict):
        err("outline.execution", "缺少对象 execution")
    else:
        add_unknown_keys(execution, EXECUTION_KEYS, "outline.execution", warnings)
        if not safe_rel_path(execution.get("output_dir")):
            err("outline.execution.output_dir", "必须为工作区内相对路径（非绝对路径、不含 ..）")
        defaults = {"batch_size": 2, "items_per_agent": 1}
        for key, default in defaults.items():
            value = execution.get(key, default)
            if type(value) is not int or value < 1:
                err(f"outline.execution.{key}", f"必须为 >=1 的整数（默认 {default}）")

    summary = {
        "topic": data.get("topic") if isinstance(data.get("topic"), str) else "",
        "items": len(item_ids),
        "fields": len(field_names),
        "required_fields": required_count,
    }
    return errors, warnings, summary


# ---------------------------------------------------------------------------
# results
# ---------------------------------------------------------------------------

def _cited_sources(source_ids, source_map, path, errors, *, required=True):
    """校验引用列表并返回可引用的来源（S/A/B）。"""
    if not isinstance(source_ids, list) or (required and not source_ids):
        if required:
            errors.append({"path": path, "message": "source_ids 必须是非空数组，每个 id 对应 sources 中的一条证据"})
        return []
    if any(not isinstance(sid, str) or not sid.strip() for sid in source_ids):
        errors.append({"path": path, "message": "source_ids 中存在非字符串或空值"})
    valid = []
    for sid in source_ids:
        if not isinstance(sid, str) or sid not in source_map:
            errors.append({"path": path, "message": f"引用了未定义的来源 {sid!r}（sources 中不存在）"})
            continue
        source = source_map[sid]
        grade = source.get("grade")
        if grade in CITABLE_GRADES:
            if sid not in valid:
                valid.append(sid)
        else:
            errors.append({
                "path": path,
                "message": f"引用了 {grade} 级来源 {sid!r}；C/D 级只能作为发现线索，不得作为事实依据，请改用 S/A/B 级原文",
            })
    return valid


def validate_sources(sources, base, errors, warnings):
    """返回 (source_map, citable_ids)。"""
    source_map: dict[str, dict] = {}
    if not isinstance(sources, list) or not sources:
        errors.append({"path": base, "message": "sources 必须是非空数组（每个进入报告的证据都要登记）"})
        return source_map
    for index, source in enumerate(sources):
        sp = f"{base}[{index}]"
        if not isinstance(source, dict):
            errors.append({"path": sp, "message": "每个 source 必须是对象"})
            continue
        add_unknown_keys(source, SOURCE_KEYS, sp, warnings)
        sid = source.get("id")
        if not isinstance(sid, str) or not SOURCE_ID_RE.match(sid):
            errors.append({"path": f"{sp}.id", "message": "id 必须匹配 ^[A-Za-z][A-Za-z0-9_-]{0,31}$（建议 S1、S2…）"})
            sid = None
        elif sid in source_map:
            errors.append({"path": f"{sp}.id", "message": f"来源 id {sid!r} 重复"})
            sid = None
        if not nonempty_str(source.get("title")):
            errors.append({"path": f"{sp}.title", "message": "缺少非空字符串 title"})
        if "publisher" in source and not nonempty_str(source.get("publisher")):
            errors.append({"path": f"{sp}.publisher", "message": "如提供必须为非空字符串"})
        stype = source.get("source_type")
        if stype not in SOURCE_TYPES:
            errors.append({"path": f"{sp}.source_type", "message": f"必须为 {SOURCE_TYPES} 之一"})
        grade = source.get("grade")
        if grade not in SOURCE_GRADES:
            errors.append({"path": f"{sp}.grade", "message": f"必须为 {SOURCE_GRADES} 之一"})
            grade = None
        if stype == "ai_suspected" and grade != "D":
            errors.append({"path": f"{sp}.grade", "message": "source_type=ai_suspected 的来源必须标 D 级"})
        url = source.get("url")
        local_path = source.get("local_path")
        if url is None and local_path is None:
            errors.append({"path": sp, "message": "必须提供 url 或 local_path 以便复核"})
        if url is not None:
            if not isinstance(url, str) or not re.match(r"^https?://[^\s]+$", url):
                errors.append({"path": f"{sp}.url", "message": "url 必须是 http(s) 链接"})
        if local_path is not None and not safe_rel_path(local_path):
            errors.append({"path": f"{sp}.local_path", "message": "local_path 必须是工作区内相对路径"})
        if "published_at" in source and source.get("published_at") not in (None, ""):
            if not loose_date(source.get("published_at")):
                errors.append({"path": f"{sp}.published_at", "message": "published_at 必须为 YYYY、YYYY-MM 或 YYYY-MM-DD"})
        elif grade in ("S", "A"):
            warnings.append({"path": f"{sp}.published_at", "message": "S/A 级来源缺少发布时间；时效敏感结论需补充并标注访问日期"})
        if not iso_date(source.get("accessed_at")):
            errors.append({"path": f"{sp}.accessed_at", "message": "accessed_at 必须为 YYYY-MM-DD（实际打开原文的日期）"})
        if not nonempty_str(source.get("locator")):
            errors.append({"path": f"{sp}.locator", "message": "缺少 locator（章节标题、页码或 8-20 字可搜索原文短语）"})
        quote = source.get("quote")
        if not nonempty_str(quote):
            errors.append({"path": f"{sp}.quote", "message": "缺少 quote（打开原文后摘录的逐字引文，不得改写或编造）"})
        elif len(quote.strip()) < 6:
            warnings.append({"path": f"{sp}.quote", "message": "quote 过短（<6 字符），难以作为可复核证据"})
        if sid is not None:
            source_map[sid] = source
    for sid, source in source_map.items():
        if source.get("grade") in ("C", "D"):
            warnings.append({"path": base, "message": f"{sid} 为 {source.get('grade')} 级线索源，仅用于发现实体，不得进入正文引用"})
    return source_map


def validate_result_data(data, outline, filename, errors, warnings):
    """校验单个结果 JSON；返回该结果的覆盖率信息。"""
    def err(path: str, message: str) -> None:
        errors.append({"path": f"{filename}: {path}", "message": message})

    def warn(path: str, message: str) -> None:
        warnings.append({"path": f"{filename}: {path}", "message": message})

    if not isinstance(data, dict):
        err("$", "顶层必须是 JSON 对象")
        return None
    add_unknown_keys(data, RESULT_KEYS, "$", warnings)

    item_ids = {item.get("id"): item for item in outline.items if isinstance(item, dict) and isinstance(item.get("id"), str)}
    item_id = data.get("item_id")
    if not isinstance(item_id, str) or item_id not in item_ids:
        err("item_id", f"必须是大纲 items 中的 id；当前 {item_id!r}，可选 {sorted(item_ids)}")
    else:
        expected_name = item_ids[item_id].get("name")
        if nonempty_str(expected_name) and isinstance(data.get("title"), str) and data.get("title").strip() != expected_name.strip():
            warn("title", f"与大纲 item.name {expected_name!r} 不一致（允许别名，但报告目录应统一）")
    if not nonempty_str(data.get("title")):
        err("title", "缺少非空字符串 title")
    if not iso_date(data.get("researched_at")):
        err("researched_at", "必须为 YYYY-MM-DD（实际完成检索的日期）")
    if data.get("schema_version") != SCHEMA_VERSION:
        err("schema_version", f"必须为 {SCHEMA_VERSION!r}")

    source_map = validate_sources(data.get("sources"), "sources", errors, warnings)

    # uncertain
    uncertain = data.get("uncertain")
    uncertainty: set[str] = set()
    if not isinstance(uncertain, list):
        err("uncertain", "必须为数组（无不确定字段时写 []）")
        uncertain = []
    else:
        for index, name in enumerate(uncertain):
            if not isinstance(name, str) or not name.strip():
                err(f"uncertain[{index}]", "必须为非空字段名")
            elif name in uncertainty:
                err(f"uncertain[{index}]", f"字段 {name!r} 重复")
            else:
                uncertainty.add(name)
        unknown_uncertain = sorted(uncertainty - set(outline.field_map))
        if unknown_uncertain:
            err("uncertain", f"包含大纲未定义的字段: {unknown_uncertain}")

    # fields
    fields = data.get("fields")
    if not isinstance(fields, dict):
        err("fields", "fields 必须是对象：{字段名: {value, confidence, source_ids}}")
        fields = {}
    covered_required = 0
    for fdef in outline.fields_list:
        name = fdef["name"]
        if name not in fields:
            if fdef.get("required"):
                err(f"fields.{name}", "缺少必填字段")
            continue
        fp = f"fields.{name}"
        record = fields[name]
        if not isinstance(record, dict):
            err(fp, "字段值必须是对象 {value, confidence, source_ids}")
            continue
        value = record.get("value")
        is_uncertain = name in uncertainty
        if not is_uncertain:
            empty = value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, (list, dict)) and not value)
            if empty:
                err(fp, "value 为空；若确实无法核实，请把字段名加入 uncertain 并说明缺口")
            elif isinstance(value, str) and "[不确定]" in value:
                err(fp, "value 含 [不确定] 但字段名未列入 uncertain")
            conf = record.get("confidence")
            if conf not in CONFIDENCE:
                err(f"{fp}.confidence", f"必须为 {CONFIDENCE} 之一")
            _cited_sources(record.get("source_ids"), source_map, f"{fp}.source_ids", errors)
            if fdef.get("required"):
                covered_required += 1
        else:
            # 不确定字段允许空值；若仍给了引用则校验其合法性
            if record.get("source_ids") is not None:
                _cited_sources(record.get("source_ids"), source_map, f"{fp}.source_ids", errors, required=False)
            conf = record.get("confidence")
            if conf is not None and conf not in CONFIDENCE:
                err(f"{fp}.confidence", f"必须为 {CONFIDENCE} 之一")
        extra_keys = set(record) - {"value", "confidence", "source_ids", "notes"}
        if extra_keys:
            warn(fp, f"字段记录含未定义属性 {sorted(extra_keys)}（允许 value/confidence/source_ids/notes）")
    extra_fields = sorted(set(fields) - set(outline.field_map))
    for name in extra_fields:
        warn(f"fields.{name}", "大纲未定义该字段；如为重要补充请在 outline.fields 登记，报告可归入“其他发现”")

    # claims
    claims = data.get("claims")
    if not isinstance(claims, list) or not claims:
        err("claims", "claims 必须是非空数组：至少登记一条可核验的关键结论/主张（claim + source_ids + confidence + verified）")
        claims = []
    claim_ids: set[str] = set()
    for index, claim in enumerate(claims):
        cp = f"claims[{index}]"
        if not isinstance(claim, dict):
            err(cp, "每条 claim 必须是对象")
            continue
        add_unknown_keys(claim, CLAIM_KEYS, cp, warnings)
        if "id" in claim:
            cid = claim.get("id")
            if not nonempty_str(cid):
                err(f"{cp}.id", "如提供必须为非空字符串")
            elif cid in claim_ids:
                err(f"{cp}.id", f"claim id {cid!r} 重复")
            else:
                claim_ids.add(cid)
        if not nonempty_str(claim.get("claim")):
            err(f"{cp}.claim", "缺少非空字符串 claim")
        _cited_sources(claim.get("source_ids"), source_map, f"{cp}.source_ids", errors)
        if claim.get("confidence") not in CONFIDENCE:
            err(f"{cp}.confidence", f"必须为 {CONFIDENCE} 之一")
        if claim.get("verified") not in CHECK_STATUS:
            err(f"{cp}.verified", f"必须为 {CHECK_STATUS} 之一")
        for key in ("evidence_type", "notes"):
            if key in claim and not nonempty_str(claim.get(key)):
                err(f"{cp}.{key}", "如提供必须为非空字符串")

    # conflicts
    conflicts = data.get("conflicts", [])
    if conflicts is None:
        conflicts = []
    if not isinstance(conflicts, list):
        err("conflicts", "必须为数组（无冲突写 []）")
        conflicts = []
    for index, conflict in enumerate(conflicts):
        cp = f"conflicts[{index}]"
        if not isinstance(conflict, dict):
            err(cp, "每条 conflict 必须是对象")
            continue
        add_unknown_keys(conflict, CONFLICT_KEYS, cp, warnings)
        if not nonempty_str(conflict.get("topic")):
            err(f"{cp}.topic", "缺少非空字符串 topic")
        positions = conflict.get("positions")
        if not isinstance(positions, list) or len(positions) < 2:
            err(f"{cp}.positions", "positions 至少需要 2 个对立/差异观点")
            positions = positions if isinstance(positions, list) else []
        for pindex, position in enumerate(positions):
            pp = f"{cp}.positions[{pindex}]"
            if not isinstance(position, dict):
                err(pp, "每个 position 必须是对象 {view, source_ids}")
                continue
            add_unknown_keys(position, POSITION_KEYS, pp, warnings)
            if not nonempty_str(position.get("view")):
                err(f"{pp}.view", "缺少非空字符串 view")
            _cited_sources(position.get("source_ids"), source_map, f"{pp}.source_ids", errors)
        if not nonempty_str(conflict.get("resolution")):
            err(f"{cp}.resolution", "缺少非空 resolution（采信判断/口径差异解释；无法判断时写明证据不足）")

    # counter_evidence / gaps
    counter = data.get("counter_evidence")
    if counter is None:
        warn("counter_evidence", "未提供 counter_evidence；请记录可能推翻或限定结论的反证（确无则写 [] 并在 gaps 说明）")
        counter = []
    if not isinstance(counter, list):
        err("counter_evidence", "必须为数组")
        counter = []
    elif not counter:
        warn("counter_evidence", "counter_evidence 为空；确认已做过反证检索并在报告中写明局限")
    for index, item in enumerate(counter):
        cp = f"counter_evidence[{index}]"
        if not isinstance(item, dict):
            err(cp, "每条 counter_evidence 必须是对象 {claim, source_ids, impact}")
            continue
        add_unknown_keys(item, COUNTER_KEYS, cp, warnings)
        if not nonempty_str(item.get("claim")):
            err(f"{cp}.claim", "缺少非空字符串 claim")
        _cited_sources(item.get("source_ids"), source_map, f"{cp}.source_ids", errors)
        if not nonempty_str(item.get("impact")):
            err(f"{cp}.impact", "缺少非空字符串 impact（对主结论的限定/推翻作用）")

    gaps = data.get("gaps")
    if gaps is None:
        warn("gaps", "未提供 gaps；请显式写明信息缺口（确无则写 ['无重大缺口']）")
        gaps = []
    elif not isinstance(gaps, list):
        err("gaps", "必须为数组")
        gaps = []
    elif not gaps:
        warn("gaps", "gaps 为空；请至少写明 '无重大缺口' 或列出缺口")
    for index, gap in enumerate(gaps):
        if not nonempty_str(gap):
            err(f"gaps[{index}]", "必须为非空字符串")

    return {
        "item_id": item_id,
        "covered_required": covered_required,
        "required_total": sum(1 for f in outline.fields_list if f.get("required")),
        "source_count": len(source_map),
    }


class OutlineView:
    def __init__(self, data):
        self.data = data if isinstance(data, dict) else {}
        self.items = self.data.get("items") if isinstance(self.data.get("items"), list) else []
        self.fields_list = [f for f in (self.data.get("fields") if isinstance(self.data.get("fields"), list) else []) if isinstance(f, dict) and isinstance(f.get("name"), str)]
        self.field_map = {f["name"]: f for f in self.fields_list}


def validate_results_dir(outline_data, results_dir: Path, allow_missing_items: bool):
    errors: list[dict] = []
    warnings: list[dict] = []
    outline = OutlineView(outline_data)
    if not results_dir.exists() or not results_dir.is_dir():
        errors.append({"path": str(results_dir), "message": "结果目录不存在或不是目录"})
        return errors, warnings, {"items_expected": len(outline.items), "items_found": 0}

    files = sorted(results_dir.glob("*.json"))
    if not files:
        errors.append({"path": str(results_dir), "message": "结果目录下没有任何 .json 文件"})
        return errors, warnings, {"items_expected": len(outline.items), "items_found": 0}

    expected_ids = [item.get("id") for item in outline.items if isinstance(item, dict) and isinstance(item.get("id"), str)]
    seen: dict[str, str] = {}
    covered_required = 0
    required_total = 0
    source_count = 0
    for file_path in files:
        try:
            data = load_json(file_path, "结果文件")
        except InputError as exc:
            errors.append({"path": file_path.name, "message": str(exc)})
            continue
        before_err = len(errors)
        info = validate_result_data(data, outline, file_path.name, errors, warnings)
        item_id = data.get("item_id") if isinstance(data, dict) else None
        if isinstance(item_id, str):
            if item_id in seen:
                errors.append({"path": file_path.name, "message": f"item_id {item_id!r} 与 {seen[item_id]} 重复；每个调研对象只保留一个结果文件"})
            else:
                seen[item_id] = file_path.name
            if item_id not in expected_ids:
                errors.append({"path": file_path.name, "message": f"item_id {item_id!r} 不在 outline.items 中（孤儿结果）"})
        if info:
            covered_required += info["covered_required"]
            required_total += info["required_total"]
            source_count += info["source_count"]
        elif len(errors) == before_err:
            errors.append({"path": file_path.name, "message": "结果文件未产生有效校验信息"})

    missing = [iid for iid in expected_ids if iid not in seen]
    for iid in missing:
        entry = {"path": f"items.{iid}", "message": f"缺少调研结果文件：{iid}.json"}
        if allow_missing_items:
            warnings.append(entry)
        else:
            errors.append(entry)
    summary = {
        "items_expected": len(expected_ids),
        "items_found": len([iid for iid in expected_ids if iid in seen]),
        "result_files": len(files),
        "required_fields_total": required_total,
        "required_fields_covered": covered_required,
        "source_count": source_count,
    }
    return errors, warnings, summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="validate_outline.py",
        description="Deep Research 确定性校验：outline.json 结构 / results/*.json 字段覆盖与证据纪律。",
        epilog="退出码：0 通过；1 校验失败；2 输入不可读或 JSON 解析失败。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_outline = sub.add_parser("outline", help="校验 outline.json（研究问题、对象、字段、执行配置）")
    p_outline.add_argument("--outline", default="outline.json", help="大纲 JSON 路径，默认 outline.json")
    p_outline.add_argument("--strict", action="store_true", help="把 warning 视为失败")
    p_outline.add_argument("--json", action="store_true", help="只输出机器可读 JSON")

    p_results = sub.add_parser("results", help="校验 results/*.json：必填字段、来源等级、引文、反证与缺口")
    p_results.add_argument("--outline", default="outline.json", help="大纲 JSON 路径，默认 outline.json")
    p_results.add_argument("--results-dir", default="results", help="结果目录，默认 results")
    p_results.add_argument("--allow-missing-items", action="store_true", help="研究进行中：缺少 item 结果只记为 warning（默认 error）")
    p_results.add_argument("--strict", action="store_true", help="把 warning 视为失败")
    p_results.add_argument("--json", action="store_true", help="只输出机器可读 JSON")

    return parser


def emit(report: dict, as_json: bool, heading: str) -> None:
    valid = report["valid"]
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(f"[{'通过' if valid else '失败'}] {heading}")
    if report.get("summary"):
        summary = report["summary"]
        brief = "，".join(f"{k}={v}" for k, v in summary.items())
        print(f"摘要: {brief}")
    for item in report["errors"]:
        print(f"  [错误] {item['path']}: {item['message']}")
    for item in report["warnings"]:
        print(f"  [警告] {item['path']}: {item['message']}")
    print(f"错误 {len(report['errors'])} 项，警告 {len(report['warnings'])} 项。")
    if valid and report["warnings"]:
        print("提示: 警告不阻断通过；交付前请逐条处理或说明。")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    outline_path = Path(args.outline)
    try:
        outline_data = load_json(outline_path, "大纲文件")
    except InputError as exc:
        report = {"command": args.command, "valid": False, "errors": [{"path": str(outline_path), "message": str(exc)}], "warnings": [], "summary": {}}
        if getattr(args, "json", False):
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(f"[失败] {exc}", file=sys.stderr)
        return 2

    outline_errors, outline_warnings, outline_summary = validate_outline_data(outline_data)

    if args.command == "outline":
        errors, warnings, summary = outline_errors, outline_warnings, outline_summary
        heading = f"outline: {outline_path}"
    else:
        if outline_errors:
            errors = [{"path": f"outline:{e['path']}", "message": e["message"]} for e in outline_errors]
            warnings = outline_warnings
            summary = outline_summary
            heading = f"results: {args.results_dir}（大纲未通过，未继续校验结果）"
        else:
            errors, warnings, summary = validate_results_dir(outline_data, Path(args.results_dir), args.allow_missing_items)
            warnings = list(outline_warnings) + warnings
            summary = dict(summary)
            summary["outline_topic"] = outline_summary.get("topic", "")
            heading = f"results: {args.results_dir}（{summary.get('result_files', 0)} 个结果文件）"

    valid = not errors and (not args.strict or not warnings)
    report = {"command": args.command, "valid": valid, "strict": bool(args.strict), "errors": errors, "warnings": warnings, "summary": summary}
    emit(report, args.json, heading)
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())

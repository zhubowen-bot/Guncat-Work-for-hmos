#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_mermaid.py — 研究谱系图 Markdown 的离线校验器（research-lineage-map v2）。

不依赖 mermaid-cli / node / 浏览器；用纯标准库做启发式静态校验：
  1. 围栏与图类型：mermaid 代码块未闭合、空块、未知图类型；
  2. 基础语法：双引号成对、() [] {} 配平、边标签 |...| 成对、flowchart 的 subgraph/end 配对；
  3. 节点与边：非法节点 ID、label 含特殊字符却未加引号、subgraph 标题未引号、
     未定义 classDef、同 ID 冲突 label、边引用未定义节点、自环、缺少边标签；
  4. 年份硬约束：每个 flowchart 节点 label 必须含 4 位年份（1900–2099；确未核实可写“待考”并告警）；
     边两端年份不得倒置（源晚于目标 → ERROR）；timeline 事件年份不得倒序；
  5. 节点明细表：含“年份”列的表，每行年份必须合法或写“待考”；图表同名节点年份必须一致；
     图中节点/表中节点未互相同步时告警；缺推荐章节（演进总图/关键节点明细/阶段叙事/参考资料）告警；
  6. 可选 --strict：警告也视为失败；--no-year-check 关闭年份/表/章节检查；--json 输出机读结果。

用法：
  python3 validate_mermaid.py research-lineage.md
  python3 validate_mermaid.py research-lineage.md --strict
  python3 validate_mermaid.py a.md b.md --json > validation.json
  python3 validate_mermaid.py --help

退出码：0 通过（无 ERROR；--strict 时也无 WARN）；1 存在错误/文件不可读；2 参数错误。
"""
from __future__ import annotations

import argparse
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
BT = chr(96)
FENCE_BT = BT * 3

KNOWN_DIAGRAMS = {
    "flowchart", "graph", "timeline", "sequenceDiagram", "classDiagram",
    "stateDiagram", "stateDiagram-v2", "erDiagram", "gantt", "pie",
    "journey", "mindmap", "gitGraph", "quadrantChart", "xychart-beta",
    "block-beta", "sankey-beta", "requirementDiagram", "C4Context",
}
FLOW_TYPES = {"flowchart", "graph"}
SPECIAL_RE = re.compile(r"[()\[\]{}:;&#|]")
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
NODE_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ARROW_RE = re.compile(r"(--->|-->|==>|-\.->|===|---)")
INLINE_LABEL_RE = re.compile(r"(?:^|\s)(?:--|==|-\.)\s+[^|>]+?\s+(?:-->|==>|\.->)")
VAGUE_LABELS = {"改进", "引用", "后续", "影响", "提升", "优化", "提升性能", "相关", "better", "improve", "extension", "related", "更优"}

# opener -> closer，按长前缀优先
OPENERS: list[tuple[str, str]] = [
    ("[[", "]]"), ("((", "))"), ("{{", "}}"), ("([", "])"), ("[(", ")]"),
    ("[", "]"), ("(", ")"), ("{", "}"),
]


# ============================================================
# 1. Markdown 围栏提取
# ============================================================


def extract_blocks(lines: list[str]) -> tuple[list[tuple[int, list[tuple[int, str]]]], bool]:
    """返回 (blocks, unclosed)。blocks: [(起始行号, [(行号, 原文), ...])]；支持反引号围栏与 ~~~ 围栏。"""
    blocks: list[tuple[int, list[tuple[int, str]]]] = []
    in_block = False
    fence_char = ""
    start = 0
    buf: list[tuple[int, str]] = []
    unclosed = False
    for i, line in enumerate(lines, 1):
        s = line.strip()
        low = s.lower()
        if not in_block:
            if low.startswith(FENCE_BT + "mermaid") or low.startswith("~~~mermaid"):
                in_block = True
                fence_char = FENCE_BT if s.startswith(FENCE_BT) else "~~~"
                start, buf = i, []
        else:
            if s == fence_char:
                blocks.append((start, buf))
                in_block = False
            else:
                buf.append((i, line))
    if in_block:
        blocks.append((start, buf))
        unclosed = True
    return blocks, unclosed


def strip_quoted(text: str) -> str:
    """移除双引号内容与 %% 注释，避免括号/竖线误报。"""
    text = re.sub(r'"[^"\n]*"', '""', text)
    text = re.sub(r"%%.*$", "", text)
    return text


# ============================================================
# 2. flowchart 节点 / 边解析
# ============================================================


def _scan_node_defs(line: str) -> list[dict[str, Any]]:
    """扫描一行里的节点定义 ID[label] / ID(label) / ID{label} / ID[[...]] 等（引号内不误识别）。"""
    defs: list[dict[str, Any]] = []
    i, n = 0, len(line)
    in_quote = False
    while i < n:
        ch = line[i]
        if ch == '"' and (i == 0 or line[i - 1] != "\\"):
            in_quote = not in_quote
            i += 1
            continue
        if in_quote:
            i += 1
            continue
        m = NODE_WORD_RE.match(line, i)
        if not m:
            i += 1
            continue
        nid = m.group(0)
        start = m.start()
        j = m.end()
        k = j
        while k < n and line[k] in " \t":
            k += 1
        matched: Optional[tuple[str, str]] = None
        for op, cl in OPENERS:
            if line.startswith(op, k):
                matched = (op, cl)
                break
        if matched is None:
            i = j
            continue
        op, cl = matched
        p = k + len(op)
        q = p
        inq = False
        found = -1
        while q < n:
            c = line[q]
            if c == '"' and (q == 0 or line[q - 1] != "\\"):
                inq = not inq
            elif not inq and line.startswith(cl, q):
                found = q
                break
            q += 1
        if found == -1:
            inner = line[p:]
            after_end = n
        else:
            inner = line[p:found]
            after_end = found + len(cl)
        defs.append({"id": nid, "inner": inner.strip(), "start": start, "end": after_end})
        i = after_end
    return defs


def _unquote(inner: str) -> tuple[str, bool]:
    s = inner.strip()
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        return s[1:-1], True
    return s, False


def _mask_defs(line: str, defs: list[dict[str, Any]]) -> str:
    out = line
    for d in sorted(defs, key=lambda x: x["start"], reverse=True):
        out = out[: d["start"]] + d["id"] + out[d["end"]:]
    return out


def _parse_edges(line: str, line_no: int) -> tuple[list[dict[str, Any]], list[tuple[int, str]]]:
    """从（已用 ID 替换节点定义的）一行中解析边：A -->|label| B，支持链式 A -->|x| B -->|y| C。"""
    edges: list[dict[str, Any]] = []
    errors: list[tuple[int, str]] = []
    rest = re.sub(r":::[A-Za-z_][A-Za-z0-9_]*", "", line).strip().rstrip(";").strip()
    prev: Optional[str] = None
    for _ in range(50):  # 防死循环
        m = ARROW_RE.search(rest)
        if not m:
            break
        arrow = m.group(1)
        left = rest[: m.start()].strip()
        ids = NODE_WORD_RE.findall(left)
        src = ids[-1] if ids else prev
        after = rest[m.end():].lstrip()
        label: Optional[str] = None
        labeled = False
        if after.startswith("|"):
            end = after.find("|", 1)
            if end == -1:
                errors.append((line_no, "边标签竖线 '|' 未闭合"))
                break
            raw_label = after[1:end].strip()
            labeled = True
            if len(raw_label) >= 2 and raw_label.startswith('"') and raw_label.endswith('"'):
                label = raw_label[1:-1]
            else:
                label = raw_label
            after = after[end + 1:].lstrip()
        tm = NODE_WORD_RE.match(after)
        if not tm:
            errors.append((line_no, "边 '%s' 缺少目标节点 ID（检查是否写成 A -->|标签| B）" % arrow))
            break
        dst = tm.group(0)
        edges.append({"line": line_no, "src": src, "dst": dst, "arrow": arrow, "label": label, "labeled": labeled})
        prev = dst
        rest = after[tm.end():].lstrip()
    return edges, errors


def _parse_flowchart(rows: list[tuple[int, str]], year_check: bool = True) -> dict[str, Any]:
    errors: list[tuple[int, str]] = []
    warnings: list[tuple[int, str]] = []
    nodes: dict[str, dict[str, Any]] = {}
    node_order: list[str] = []
    edges: list[dict[str, Any]] = []
    defined_classes: set[str] = set()
    used_classes: list[tuple[int, str]] = []

    for no, raw in rows:
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        low = line.lower()
        if low.startswith("subgraph"):
            continue
        if line == "end":
            continue
        if re.match(r"^(classDef|class|style|linkStyle|click)\b", line):
            m = re.match(r"^classDef\s+([A-Za-z_][A-Za-z0-9_]*)", line)
            if m:
                defined_classes.add(m.group(1))
            m2 = re.match(r"^class\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*,\s*[A-Za-z_][A-Za-z0-9_]*)*)\s+([A-Za-z_][A-Za-z0-9_]*)\s*$", line)
            if m2:
                used_classes.append((no, m2.group(2)))
            continue
        if re.match(r"^direction\s+(TB|TD|BT|RL|LR)\s*$", line):
            continue
        if low in ("flowchart", "graph") or re.match(r"^(flowchart|graph)\s+(TB|TD|BT|RL|LR)\s*$", line):
            continue

        defs = _scan_node_defs(line)
        for d in defs:
            nid = d["id"]
            label, quoted = _unquote(d["inner"])
            if nid in nodes and nodes[nid]["label"] != label:
                warnings.append((no, "节点 '%s' 被重复定义且 label 不一致（前值: %s；今值: %s）" % (nid, nodes[nid]["label"], label)))
            if nid not in nodes:
                node_order.append(nid)
            nodes[nid] = {"id": nid, "label": label, "quoted": quoted, "line": no}
            if not quoted:
                if SPECIAL_RE.search(label):
                    errors.append((no, "节点 '%s' 的 label 含特殊字符但未加双引号: %s" % (nid, label[:40])))
                else:
                    warnings.append((no, "节点 '%s' 的 label 建议加双引号: %s" % (nid, label[:40])))
        for c in re.findall(r":::([A-Za-z_][A-Za-z0-9_]*)", line):
            used_classes.append((no, c))

        # 内联边标签（A -- text --> B）不支持：要求统一 A -->|"text"| B
        if INLINE_LABEL_RE.search(line) and "|" not in line:
            errors.append((no, '内联边标签不受支持；请统一写成 A -->|"解决了什么问题"| B'))
            continue

        masked = _mask_defs(line, defs)
        line_edges, errs = _parse_edges(masked, no)
        errors.extend(errs)
        for e in line_edges:
            if e["src"] is None:
                errors.append((no, "边缺少源节点（检查是否写成 A -->|标签| B）"))
                continue
            edges.append(e)

    # ---- 边与节点校验 ----
    for e in edges:
        no = e["line"]
        src, dst = e["src"], e["dst"]
        if src == dst:
            errors.append((no, "自环边: %s -> %s" % (src, dst)))
        for nid in (src, dst):
            if nid not in nodes:
                errors.append((no, '边引用了未定义的节点 \'%s\'（缺少 %s["名称 (年份)"] 定义）' % (nid, nid)))
        if not e["labeled"] or not (e["label"] or "").strip():
            errors.append((no, "演进边缺少'问题→解决'标签: %s %s %s（写成 %s -->|\"解决了什么问题\"| %s）" % (src, e["arrow"], dst, src, dst)))
        else:
            lab = (e["label"] or "").strip()
            if lab in VAGUE_LABELS or len(lab) < 3:
                warnings.append((no, "边标签过于空泛/过短: '%s'（应写清后来者解决了前人的什么具体问题）" % lab))

    # ---- 节点年份校验 ----
    for nid in node_order:
        node = nodes[nid]
        label = node["label"]
        years = [int(y) for y in YEAR_RE.findall(label)]
        node["years"] = years
        node["year"] = years[0] if years else None
        if year_check:
            if not years:
                if "待考" in label or "年份待考" in label:
                    warnings.append((node["line"], "节点 '%s' 未给出可核实年份（标为待考）: %s" % (nid, label)))
                else:
                    errors.append((node["line"], "节点 '%s' 的 label 缺少 4 位年份（1900–2099）: %s" % (nid, label)))
            else:
                bad = [y for y in years if not (1900 <= y <= 2099)]
                if bad:
                    errors.append((node["line"], "节点 '%s' 的年份超出 1900–2099: %s" % (nid, bad)))
                if years != sorted(years):
                    errors.append((node["line"], "节点 '%s' 的年份区间倒置: %s" % (nid, years)))

    if year_check:
        for e in edges:
            if e["src"] not in nodes or e["dst"] not in nodes:
                continue
            sy = nodes[e["src"]].get("year")
            dy = nodes[e["dst"]].get("year")
            if sy is not None and dy is not None and sy > dy:
                errors.append((e["line"], "年份倒置：%s (%s) %s %s (%s)，后者不应早于前者的年份（节点：%s → %s）" % (e["src"], sy, e["arrow"], e["dst"], dy, nodes[e["src"]]["label"], nodes[e["dst"]]["label"])))

    # ---- classDef ----
    for no, cname in used_classes:
        if cname not in defined_classes:
            warnings.append((no, "使用了未定义的 classDef 类: '%s'（在图中补 classDef %s ...）" % (cname, cname)))

    # ---- 节点数量建议 ----
    n_nodes = len(node_order)
    if n_nodes > 20:
        warnings.append((0, "节点 %d 个 > 20：建议拆分为总览图 + 分支子图，避免渲染拥挤" % n_nodes))
    elif 0 < n_nodes < 6:
        warnings.append((0, "节点仅 %d 个：谱系图建议 8–20 个关键节点（小主题 6–7 个可接受并说明）" % n_nodes))
    if not nodes and not edges:
        warnings.append((0, "flowchart 未解析到任何节点/边"))

    # ---- subgraph 标题引号 ----
    for no, raw in rows:
        s = raw.strip()
        if not s.lower().startswith("subgraph"):
            continue
        rest = s[len("subgraph"):].strip()
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\[(.*)\]\s*$", rest)
        if m:
            inner = m.group(2).strip()
            if not (len(inner) >= 2 and inner.startswith('"') and inner.endswith('"')):
                if SPECIAL_RE.search(inner) or " " in inner or re.search(r"[\u4e00-\u9fff–—·]", inner):
                    errors.append((no, "subgraph 标题含空格/特殊字符/中文但未加双引号: subgraph %s[%s]" % (m.group(1), inner[:40])))
        elif rest:
            if not (rest.startswith('"') and rest.endswith('"')):
                if SPECIAL_RE.search(rest) or " " in rest or re.search(r"[\u4e00-\u9fff–—·]", rest):
                    errors.append((no, "subgraph 标题未加双引号且含空格/特殊字符: subgraph %s" % rest[:40]))

    # subgraph/end 配对（按顺序，避免只有数量相等但嵌套错位）
    depth = 0
    for no, raw in rows:
        s = raw.strip()
        if s.lower().startswith("subgraph"):
            depth += 1
        elif s == "end":
            depth -= 1
            if depth < 0:
                errors.append((no, "多余的 end：没有对应的 subgraph"))
                depth = 0
    if depth != 0:
        errors.append((0, "subgraph 与 end 不配对：缺少 %d 个 end" % depth))

    return {"errors": errors, "warnings": warnings, "nodes": nodes, "node_order": node_order, "edges": edges, "type": "flowchart"}


# ============================================================
# 3. timeline 校验
# ============================================================


def _check_timeline(rows: list[tuple[int, str]]) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    errors: list[tuple[int, str]] = []
    warnings: list[tuple[int, str]] = []
    years: list[tuple[int, int]] = []
    for no, raw in rows:
        s = raw.strip()
        if not s or s.startswith("%%") or s.lower() == "timeline" or s.lower().startswith("title "):
            continue
        m = re.match(r"^(\d{4})\s*[:：]", s)
        if m:
            y = int(m.group(1))
            if not (1900 <= y <= 2099):
                errors.append((no, "timeline 年份超出 1900–2099: %d" % y))
            years.append((no, y))
        elif re.match(r"^\d{4}", s) and not re.match(r"^\d{4}\s*[-–—]\s*\d{4}", s):
            errors.append((no, "timeline 行格式应为 '年份 : 事件': %s" % s[:50]))
    if not years:
        warnings.append((0, "timeline 未解析到 '年份 : 事件' 条目"))
    for (pno, py), (cno, cy) in zip(years, years[1:]):
        if cy < py:
            errors.append((cno, "timeline 年份倒序：%d 出现在 %d 之后（行 %d → 行 %d）" % (cy, py, pno, cno)))
    return errors, warnings


# ============================================================
# 4. 单块校验（通用语法 + 类型专项）
# ============================================================


def check_block(start_line: int, rows: list[tuple[int, str]], *, year_check: bool = True) -> dict[str, Any]:
    errors: list[tuple[int, str]] = []
    warnings: list[tuple[int, str]] = []
    content_rows = [(n, l) for n, l in rows if l.strip() and not l.strip().startswith("%%")]
    info: dict[str, Any] = {"start_line": start_line, "type": None, "nodes": {}, "node_order": [], "edges": [], "is_flow": False}

    if not content_rows:
        errors.append((start_line, "空的 mermaid 代码块"))
        return {"errors": errors, "warnings": warnings, "info": info, "start_line": start_line}

    first_no, first_line = content_rows[0]
    first_token = first_line.strip().split()[0]
    if first_token not in KNOWN_DIAGRAMS:
        errors.append((first_no, "首行不是已知 Mermaid 图类型: '%s'" % first_token))
    info["type"] = first_token
    is_flow = first_token in FLOW_TYPES
    info["is_flow"] = is_flow

    # 双引号成对（逐行，忽略 %% 注释）
    for no, raw in rows:
        line = re.sub(r"%%.*$", "", raw)
        if line.count('"') % 2 != 0:
            errors.append((no, "双引号不配平（节点/边标签的引号未闭合）"))

    # 括号配平（累计，忽略引号/注释）
    depth = {"(": 0, "[": 0, "{": 0}
    pairs = {")": "(", "]": "[", "}": "{"}
    for no, raw in rows:
        for ch in strip_quoted(raw):
            if ch in depth:
                depth[ch] += 1
            elif ch in pairs:
                depth[pairs[ch]] -= 1
                if depth[pairs[ch]] < 0:
                    errors.append((no, "括号不配平: 多余的 '%s'" % ch))
                    depth[pairs[ch]] = 0
    for ch, d in depth.items():
        if d > 0:
            errors.append((start_line, "括号不配平: '%s' 缺少 %d 个闭合" % (ch, d)))

    # 边标签竖线配平（忽略引号内）
    for no, raw in rows:
        s = raw.strip()
        if s.startswith("%%") or is_flow is False:
            continue
        stripped = strip_quoted(raw)
        if "|" in stripped and stripped.count("|") % 2 != 0:
            errors.append((no, "边标签竖线 '|' 不配平"))

    if is_flow:
        fc = _parse_flowchart(rows, year_check=year_check)
        errors.extend(fc["errors"])
        warnings.extend(fc["warnings"])
        info["nodes"] = fc["nodes"]
        info["node_order"] = fc["node_order"]
        info["edges"] = fc["edges"]
    elif first_token == "timeline" and year_check:
        te, tw = _check_timeline(rows)
        errors.extend(te)
        warnings.extend(tw)

    def _dedup(items: list[tuple[int, str]]) -> list[tuple[int, str]]:
        seen = set()
        out = []
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return out

    return {"errors": _dedup(errors), "warnings": _dedup(warnings), "info": info, "start_line": start_line}


# ============================================================
# 5. Markdown 表格解析（节点明细）
# ============================================================


def _clean_cell(cell: str) -> str:
    s = cell.strip()
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)  # markdown links/images -> text
    s = s.replace("**", "").replace("__", "").replace(BT, "")
    s = s.replace("*", "").strip()
    return s.strip()


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    # 保留转义 \|：先替换占位
    s = s.replace("\\|", "\u0000")
    return [c.replace("\u0000", "|").strip() for c in s.split("|")]


def _parse_year_tables(lines: list[str]) -> tuple[list[dict[str, Any]], list[tuple[int, str]], list[tuple[int, str]]]:
    """解析含“年份”列的 Markdown 表 → 行 [{line, node, year, raw_year, source}] + errors + warnings。"""
    rows_out: list[dict[str, Any]] = []
    errors: list[tuple[int, str]] = []
    warnings: list[tuple[int, str]] = []
    i = 0
    n = len(lines)
    while i < n:
        if not lines[i].strip().startswith("|"):
            i += 1
            continue
        table_lines: list[tuple[int, str]] = []
        j = i
        while j < n and lines[j].strip().startswith("|"):
            table_lines.append((j + 1, lines[j]))
            j += 1
        i = j
        if len(table_lines) < 2:
            continue
        header = _split_row(table_lines[0][1])
        header_norm = [_clean_cell(h).lower() for h in header]
        sep = table_lines[1][1]
        if not re.search(r"-{2,}", sep):
            continue
        year_idx = next((k for k, h in enumerate(header_norm) if "年份" in h or h in ("year", "years", "时间")), None)
        if year_idx is None:
            continue
        source_idx = next((k for k, h in enumerate(header_norm) if "来源" in h or h in ("source", "参考", "链接")), None)
        node_idx = 0
        for line_no, raw in table_lines[2:]:
            cells = _split_row(raw)
            if not cells or all(not c.strip() for c in cells):
                continue
            if all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip()):
                continue
            node = _clean_cell(cells[node_idx]) if node_idx < len(cells) else ""
            year_cell = _clean_cell(cells[year_idx]) if year_idx < len(cells) else ""
            source_cell = _clean_cell(cells[source_idx]) if source_idx is not None and source_idx < len(cells) else ""
            years = [int(y) for y in YEAR_RE.findall(year_cell)]
            pending = ("待考" in year_cell) or ("未知" in year_cell) or ("不详" in year_cell)
            entry: dict[str, Any] = {"line": line_no, "node": node, "year": years[0] if years else None, "years": years, "raw_year": year_cell, "source": source_cell, "pending": pending}
            rows_out.append(entry)
            if not node:
                errors.append((line_no, "明细表行缺少节点名称"))
            if not years:
                if pending:
                    warnings.append((line_no, "明细表节点 '%s' 年份待考（交付时须向用户披露未核实节点）" % (node or "?")))
                else:
                    errors.append((line_no, "明细表节点 '%s' 的年份缺失/非法: '%s'（应含 4 位年份 1900–2099 或写“待考”）" % (node or "?", year_cell)))
            else:
                bad = [y for y in years if not (1900 <= y <= 2099)]
                if bad:
                    errors.append((line_no, "明细表节点 '%s' 的年份超出 1900–2099: %s" % (node or "?", bad)))
            if source_idx is not None and not source_cell:
                warnings.append((line_no, "明细表节点 '%s' 缺少来源（来源列应给出核实链接或写“年份待考”）" % (node or "?")))
    return rows_out, errors, warnings


def _base_name(text: str) -> str:
    s = _clean_cell(text)
    s = re.sub(r"[（(]\s*(?:19|20)\d{2}[^)）]*[)）]\s*$", "", s).strip()
    s = s.replace("系列", "").strip()
    return re.sub(r"\s+", " ", s).lower()


def _year_in_node(year: int, node: dict[str, Any]) -> bool:
    years = node.get("years") or []
    if not years:
        return True
    if len(years) == 1:
        return year == years[0]
    return min(years) <= year <= max(years)


# ============================================================
# 6. 整篇 Markdown 分析
# ============================================================


def analyze_markdown(text: str, *, path: str = "<markdown>", year_check: bool = True) -> dict[str, Any]:
    """纯函数：分析一份 Markdown 文本，返回 {path, blocks, errors, warnings, stats}。"""
    lines = text.split("\n")
    blocks, unclosed = extract_blocks(lines)
    errors: list[tuple[int, str]] = []
    warnings: list[tuple[int, str]] = []

    if unclosed:
        errors.append((blocks[-1][0] if blocks else len(lines), "mermaid 代码块未闭合（缺少对应的闭合围栏）"))

    block_reports: list[dict[str, Any]] = []
    flow_nodes: dict[str, dict[str, Any]] = {}
    flow_edges: list[dict[str, Any]] = []
    n_flow = 0
    for idx, (start_line, rows) in enumerate(blocks, 1):
        rep = check_block(start_line, rows, year_check=year_check)
        rep["index"] = idx
        rep["start_line"] = start_line
        block_reports.append(rep)
        errors.extend(rep["errors"])
        warnings.extend(rep["warnings"])
        if rep["info"].get("is_flow"):
            n_flow += 1
            for nid, node in (rep["info"].get("nodes") or {}).items():
                if nid not in flow_nodes:
                    flow_nodes[nid] = node
            flow_edges.extend(rep["info"].get("edges") or [])

    if not blocks:
        warnings.append((0, "未发现任何 mermaid 代码块（交付物必须包含演进图）"))

    if year_check and n_flow > 0:
        rows_out, table_errors, table_warnings = _parse_year_tables(lines)
        errors.extend(table_errors)
        warnings.extend(table_warnings)
        table_bases: dict[str, dict[str, Any]] = {}
        for row in rows_out:
            base = _base_name(row["node"])
            if base:
                table_bases.setdefault(base, row)
        if not rows_out:
            warnings.append((0, "未找到含“年份”列的节点明细表（应在 “## 关键节点明细” 下）"))
        else:
            for base, row in table_bases.items():
                match_nid = next((nid for nid in flow_nodes if _base_name(nid) == base or _base_name(flow_nodes[nid]["label"]) == base), None)
                if match_nid is None:
                    cands = [nid for nid in flow_nodes if base and (_base_name(flow_nodes[nid]["label"]) in base or base in _base_name(flow_nodes[nid]["label"]))]
                    if len(cands) == 1:
                        match_nid = cands[0]
                if match_nid is None:
                    warnings.append((row["line"], "明细表节点 '%s' 未在图中出现（图与表应同源）" % row["node"]))
                    continue
                node = flow_nodes[match_nid]
                if row.get("year") is not None and node.get("year") is not None and not _year_in_node(row["year"], node):
                    errors.append((row["line"], "年份不一致：明细表 '%s' 写 %s，但图中节点 %s 的标注为 %s" % (row["node"], row["year"], match_nid, node.get("years"))))
            graph_bases = {_base_name(node["label"]): nid for nid, node in flow_nodes.items()}
            table_base_list = list(table_bases.keys())
            for base, nid in graph_bases.items():
                node = flow_nodes[nid]
                matched = base in table_bases or any(base and (base in tb or tb in base) for tb in table_base_list)
                if not matched and "待考" not in node["label"]:
                    warnings.append((node["line"], "图中节点 '%s' 未在关键节点明细表中出现（图与表应同源）" % node["label"]))
            pending_nodes = [nid for nid, node in flow_nodes.items() if not node.get("years")]
            if pending_nodes:
                warnings.append((0, "图中存在年份待考节点: %s；交付时须明确告知用户未核实节点" % ", ".join(pending_nodes)))

        required_sections = [
            ("演进总图", r"演进总图|总览图|谱系图|演进图"),
            ("关键节点明细", r"关键节点明细|节点明细|节点表"),
            ("演进阶段叙事", r"演进阶段叙事|阶段叙事|演进叙事|发展脉络"),
            ("参考资料", r"参考资料|参考来源|参考文献|延伸阅读|Sources|References"),
        ]
        for name, pat in required_sections:
            if not re.search(pat, text):
                warnings.append((0, "缺少推荐章节：%s（见 references/output-template.md）" % name))

    def _unify(items: list[tuple[int, str]]) -> list[tuple[int, str]]:
        seen = set()
        out = []
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return sorted(out, key=lambda x: (x[0], x[1]))

    errors = _unify(errors)
    warnings = _unify(warnings)

    stats = {
        "blocks": len(blocks),
        "flowchart_blocks": n_flow,
        "nodes": len(flow_nodes),
        "edges": len(flow_edges),
        "errors": len(errors),
        "warnings": len(warnings),
    }
    return {
        "path": path,
        "version": SCRIPT_VERSION,
        "blocks": block_reports,
        "errors": [{"line": no, "message": msg} for no, msg in errors],
        "warnings": [{"line": no, "message": msg} for no, msg in warnings],
        "stats": stats,
    }


def analyze_file(path: Path, *, year_check: bool = True) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as e:
        return {
            "path": str(path), "version": SCRIPT_VERSION, "blocks": [],
            "errors": [{"line": 0, "message": "无法读取文件: %s" % e}],
            "warnings": [], "stats": {"blocks": 0, "flowchart_blocks": 0, "nodes": 0, "edges": 0, "errors": 1, "warnings": 0},
        }
    return analyze_markdown(text, path=str(path), year_check=year_check)


# ============================================================
# 7. CLI
# ============================================================


def _print_report(report: dict[str, Any]) -> None:
    print("== %s: 发现 %d 个 mermaid 块 ==" % (report["path"], len(report["blocks"])))
    for b in report["blocks"]:
        idx = b["index"]
        info = b["info"]
        if not b["errors"] and not b["warnings"]:
            extra = ""
            if info.get("is_flow"):
                extra = "（%s · 节点 %d · 边 %d）" % (info.get("type") or "flowchart", len(info.get("node_order") or []), len(info.get("edges") or []))
            print("  [OK   ] 块%d (起始于行 %d) 通过全部检查%s" % (idx, b["start_line"], extra))
        for no, msg in b["errors"]:
            print("  [ERROR] 块%d 行%d: %s" % (idx, no, msg))
        for no, msg in b["warnings"]:
            print("  [WARN ] 块%d 行%d: %s" % (idx, no, msg))
    block_err_pairs = {(no, msg) for b in report["blocks"] for no, msg in b["errors"]}
    block_warn_pairs = {(no, msg) for b in report["blocks"] for no, msg in b["warnings"]}
    for e in report["errors"]:
        if (e["line"], e["message"]) not in block_err_pairs:
            print("  [ERROR] 行%d: %s" % (e["line"], e["message"]))
    for w in report["warnings"]:
        if (w["line"], w["message"]) not in block_warn_pairs:
            print("  [WARN ] 行%d: %s" % (w["line"], w["message"]))
    st = report["stats"]
    print("  -- 统计: 节点 %d · 边 %d · 错误 %d · 警告 %d" % (st["nodes"], st["edges"], st["errors"], st["warnings"]))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate_mermaid.py",
        description="Offline validator for research-lineage Mermaid maps (syntax + years + edges + node table).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 validate_mermaid.py research-lineage.md\n"
            "  python3 validate_mermaid.py research-lineage.md --strict\n"
            "  python3 validate_mermaid.py out.md --json\n"
        ),
    )
    parser.add_argument("files", nargs="+", help="Markdown 文件（一个或多个）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（交付前推荐）")
    parser.add_argument("--no-year-check", action="store_true", help="关闭年份/明细表/推荐章节检查（仅做语法与边检查）")
    parser.add_argument("--json", action="store_true", help="输出机读 JSON（列表）")
    parser.add_argument("--version", action="version", version="validate_mermaid %s" % SCRIPT_VERSION)
    args = parser.parse_args(argv)

    reports = [analyze_file(Path(f).expanduser(), year_check=not args.no_year_check) for f in args.files]
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for i, rep in enumerate(reports):
            if i:
                print("")
            _print_report(rep)
        total_e = sum(r["stats"]["errors"] for r in reports)
        total_w = sum(r["stats"]["warnings"] for r in reports)
        failed = total_e > 0 or (args.strict and total_w > 0)
        if failed:
            if total_e:
                print("\n校验完成: 存在错误，请修复后重试（错误 %d · 警告 %d）" % (total_e, total_w))
            else:
                print("\n校验完成: --strict 下有警告视为失败（警告 %d）；修复或在交付说明中保留" % total_w)
        else:
            print("\n校验完成: 全部通过（错误 0 · 警告 %d）" % total_w)
    total_e = sum(r["stats"]["errors"] for r in reports)
    total_w = sum(r["stats"]["warnings"] for r in reports)
    return 1 if (total_e > 0 or (args.strict and total_w > 0)) else 0


if __name__ == "__main__":
    sys.exit(main())

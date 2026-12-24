#!/usr/bin/env python3
"""财报数据提取：从文本/表格/PDF/XLSX 中定位核心科目，输出统一 JSON。

用法:
  python3 extract_financials.py SOURCE [--format auto|text|markdown|xlsx|pdf|csv|json]
                                  [--sheet NAME] [--output extracted.json]

设计原则:
  * 只做"定位 + 归一化"，不做判断；所有金额统一换算为"元"（数值形态），单位/币种记录在元数据。
  * 表格提取优先（Markdown/管道表/XLSX/CSV），正文正则兜底；兜底结果会带 needs_review 警告。
  * 提取结果必须对照原文抽查；缺失字段保持 null，绝不猜测。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_INPUT = 2

# 统一 UTF-8 输出（Windows 控制台默认 GBK 时避免中文乱码/报错）
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

# 所有金额字段（统一按"元"输出数值）
AMOUNT_FIELDS = [
    "revenue", "cost_of_sales", "net_profit", "deducted_net_profit",
    "total_assets", "total_liabilities", "equity", "total_equity",
    "operating_cash_flow", "current_assets", "current_liabilities",
    "inventory", "accounts_receivable", "cash", "short_term_debt",
    "long_term_debt", "ebit", "interest_expense", "selling_expense",
    "admin_expense", "rd_expense", "capex", "depreciation_amortization",
]
PREV_FIELDS = ["prev_" + f for f in AMOUNT_FIELDS]

INFO_FIELDS = ["company_name", "report_year", "report_date", "currency", "amount_unit"]

# 科目标签 -> 规范字段。顺序即优先级（越靠前越可信）；英文均为小写比较。
SYNONYMS = {
    "revenue": [
        "营业总收入", "营业收入", "revenue from operations", "operating revenue",
        "total revenue", "revenue", "net sales", "sales",
    ],
    "cost_of_sales": [
        "营业成本", "cost of sales", "cost of revenue", "cost of goods sold", "operating cost",
        "营业总成本", "total operating cost",
    ],
    "net_profit": [
        "归属于母公司股东的净利润", "归属于上市公司股东的净利润", "归属于母公司所有者的净利润",
        "归属于上市公司股东净利润", "归母净利润", "net profit attributable to parent",
        "net income attributable to parent", "net profit attributable to shareholders",
        "net income attributable to shareholders", "net profit", "net income", "净利润",
    ],
    "deducted_net_profit": [
        "扣除非经常性损益后的净利润", "扣除非经常性损益后归属于母公司股东的净利润",
        "扣除非经常性损益后归属于上市公司股东的净利润", "扣除非经常性损益后归属于母公司所有者的净利润",
        "扣除非经常性损益后的归母净利润", "扣非归母净利润", "扣非净利润",
        "net profit excluding non-recurring items", "deducted net profit",
    ],
    "total_assets": ["资产总计", "总资产", "total assets"],
    "total_liabilities": ["负债合计", "总负债", "total liabilities"],
    "equity": [
        "归属于母公司所有者权益合计", "归属于母公司股东权益合计", "归属于上市公司股东的净资产",
        "归属于上市公司股东所有者权益合计", "归属于上市公司股东的所有者权益", "归母净资产",
        "归母所有者权益", "equity attributable to parent", "equity attributable to shareholders",
    ],
    "total_equity": [
        "所有者权益或股东权益合计", "所有者权益合计", "股东权益合计", "所有者权益总计",
        "total equity", "total shareholders equity", "total stockholders equity",
    ],
    "operating_cash_flow": [
        "经营活动产生的现金流量净额", "经营活动现金流量净额", "经营活动现金净流量",
        "net cash from operating activities", "net cash provided by operating activities",
        "operating cash flow", "cash flow from operations",
    ],
    "current_assets": ["流动资产合计", "current assets"],
    "current_liabilities": ["流动负债合计", "current liabilities"],
    "inventory": ["存货净额", "存货", "inventories", "inventory"],
    "accounts_receivable": ["应收账款净额", "应收账款", "accounts receivable", "trade receivables"],
    "cash": ["货币资金", "现金及现金等价物", "cash and cash equivalents", "cash"],
    "short_term_debt": ["短期借款", "short-term borrowings", "short term debt", "short-term debt"],
    "long_term_debt": ["长期借款", "long-term borrowings", "long term debt", "long-term debt"],
    "ebit": ["息税前利润", "ebit", "operating profit before interest and tax"],
    "interest_expense": ["利息费用", "利息支出", "interest expense", "finance costs"],
    "selling_expense": ["销售费用", "selling expenses", "selling expense"],
    "admin_expense": ["管理费用", "administrative expenses", "administrative expense"],
    "rd_expense": ["研发费用", "research and development expenses", "rd expenses"],
    "capex": [
        "购建固定资产无形资产和其他长期资产支付的现金", "购建固定资产无形资产和其他长期资产所支付的现金",
        "资本性支出", "capital expenditures", "capital expenditure", "capex",
    ],
    "depreciation_amortization": [
        "固定资产折旧油气资产折耗生产性生物资产折旧", "固定资产折旧油气资产折耗生产性生物资产折旧等",
        "折旧与摊销", "折旧及摊销", "depreciation and amortization", "depreciation and amortisation",
    ],
}

UNIT_MULTIPLIER = {"元": 1.0, "千元": 1e3, "万元": 1e4, "百万元": 1e6, "亿元": 1e8, "million": 1e6, "billion": 1e9, "thousand": 1e3}
UNIT_WORDS = "亿元|百万元|万元|千元|元"

YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")  # 不把 120000 之类金额误识别为年份
NUMBER_SUFFIX_RE = re.compile(r"(" + UNIT_WORDS + r")\s*$")


class ExtractionError(Exception):
    """输入不可读或格式不支持。"""


def normalize_label(raw: str) -> str:
    """清理科目标签：去空白、序号、括号注释、冒号与常见前后缀。"""
    s = str(raw or "").strip()
    s = s.replace("\u3000", " ").strip()
    # 去掉 markdown 粗体/星号与列表符号
    s = re.sub(r"^[\-\*\u2022\s]+", "", s)
    s = s.replace("**", "").strip()
    # 去掉前导序号: 一、 / （一） / 1. / 1) / 其中：
    s = re.sub(r"^(?:其中|加|减|包括)[：:]\s*", "", s)
    s = re.sub(r"^(?:[一二三四五六七八九十]+[、.．]|（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\)|\d+[、.．)]|\(\d+\)|（\d+）)\s*", "", s)
    # 去掉括号内说明（单位、注释编号、备抵等）——括号后若还有文字则保留
    s = re.sub(r"[（(]\s*(?:元|万元|亿元|人民币|未经审计|经审计|已重述|注释?\d*|\d+)\s*[）)]", "", s)
    s = s.replace("（", "").replace("）", "").replace("(", "").replace(")", "")
    s = s.replace("、", "").replace("·", "").replace("•", "")
    s = re.sub(r"[：:]\s*$", "", s)
    s = re.sub(r"\s+", "", s)
    return s.strip("：:、，,")


_NORM_SYNONYMS = None


def _synonym_index():
    global _NORM_SYNONYMS
    if _NORM_SYNONYMS is None:
        table = []
        for field, labels in SYNONYMS.items():
            for rank, lab in enumerate(labels):
                table.append((re.sub(r"\s+", "", lab.lower()), field, rank))
        _NORM_SYNONYMS = table
    return _NORM_SYNONYMS


def match_field(raw_label: str):
    """把原始标签匹配到规范字段，返回 (field, rank, basis) 或 None。

    basis 仅对 net_profit 有意义: "parent"（归母）或 "total"（净利润合计）。
    """
    label = normalize_label(raw_label)
    if not label:
        return None
    low = label.lower()
    best = None
    for syn, field, rank in _synonym_index():
        if low == syn:
            cand = (field, rank, 0, syn)
        elif len(syn) >= 3 and syn in low:
            # 含匹配加惩罚；排除误配：营业总收入 vs 营业成本等由具体标签优先
            cand = (field, rank, 100 + len(low) - len(syn), syn)
        else:
            continue
        if best is None or cand[:3] < best[:3]:
            best = cand
    if best is None:
        return None
    field, rank, penalty, syn = best
    basis = None
    if field == "net_profit":
        if "归属" in label or "attributable" in low or "归母" in label:
            basis = "parent"
        else:
            basis = "total"
    if field == "equity" and ("归属" not in label and "attributable" not in low):
        # 没有"归属于"的"所有者权益合计"不应走到这里（由 total_equity 精确命中），保底按 total
        basis = "total"
    return field, rank + penalty, basis


def parse_number(token):
    """解析金额单元格，返回 (float 或 None, 单元格后缀单位或 None)。"""
    if token is None:
        return None, None
    if isinstance(token, (int, float)):
        return float(token), None
    s = str(token).strip().replace("\u3000", " ").replace("\xa0", " ")
    if not s or s in {"-", "—", "--", "–", "无", "不适用", "N/A", "n/a", "NA", "nm", "NM"}:
        return None, None
    s = s.replace("，", ",").replace("－", "-").replace("−", "-").replace("＋", "+")
    s = s.replace("人民币", "").replace("¥", "").replace("￥", "").replace("$", "").strip()
    suffix = None
    m = NUMBER_SUFFIX_RE.search(s)
    if m:
        suffix = m.group(1)
        s = s[:m.start()].strip()
    s = s.replace(" ", "")
    # 括号表示负数
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    elif s.startswith("（") and s.endswith("）"):
        neg = True
        s = s[1:-1]
    s = s.replace(",", "")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        # 单元格夹带文本/附注：尝试提取第一个数值
        m2 = re.match(r"([+-]?\d[\d,]*(?:\.\d+)?)", s)
        if not m2:
            return None, suffix
        s = m2.group(1).replace(",", "")
    try:
        val = float(s)
    except ValueError:
        return None, suffix
    if neg:
        val = -abs(val)
    return val, suffix


def detect_unit_multiplier(text_head: str):
    """从表头/说明文字中识别金额单位，返回 (multiplier, unit_word)。

    只认明确的单位声明（"单位：万元"/"金额单位为人民币万元"/"（人民币万元）"），
    不因正文里出现"亿元/万元"字样就误判全局单位。
    """
    head = text_head[:4000]
    patterns = [
        r"(?:金额|报表|货币)?单位\s*(?:为|是)?\s*[：:]?\s*(?:人民币|RMB|CNY)?\s*(" + UNIT_WORDS + r")",
        r"[（(]\s*(?:金额)?(?:人民币)?\s*(亿元|百万元|万元|千元)\s*[）)]",
        r"(?:金额|报表)?单位\s*[：:]\s*(?:人民币)?\s*(亿元|百万元|万元|千元|元)",
    ]
    for pat in patterns:
        m = re.search(pat, head)
        if m:
            unit = m.group(1)
            key = unit if unit in UNIT_MULTIPLIER else unit.lower()
            if key in UNIT_MULTIPLIER:
                return UNIT_MULTIPLIER[key], unit
    # 英文报表: "in millions" / "(in thousands)"
    m = re.search(r"\(?in\s+(millions|thousands|billions)\)?", head, re.I)
    if m:
        unit = m.group(1).lower()
        return UNIT_MULTIPLIER.get(unit, 1.0), unit
    return 1.0, "元"


def detect_currency(text: str) -> str:
    """识别报告币种：只看标题/表头附近的显式声明，避免正文提到"美元结算"就误判整份报告币种。"""
    head = text[:800]
    title_head = text[:300]
    explicit = re.search(r"(?:币种|记账本位币|货币单位)\s*[：:]\s*(人民币|港元|港币|美元|欧元|CNY|RMB|HKD|USD|EUR)", head)
    if explicit:
        token = explicit.group(1)
        if token in ("港元", "港币", "HKD"):
            return "HKD"
        if token in ("美元", "USD"):
            return "USD"
        if token in ("欧元", "EUR"):
            return "EUR"
        return "CNY"
    # 未显式声明币种时，只根据标题/表头附近（前 300 字符）的币种标识判断
    if re.search(r"港元|港币|HKD|HK\$", title_head):
        return "HKD"
    if re.search(r"美元|US\$|USD", title_head):
        return "USD"
    if re.search(r"欧元|EUR", title_head):
        return "EUR"
    return "CNY"


def detect_company(text: str):
    head = text[:4000]
    patterns = [
        r"公司名称\s*[：:]\s*([^\n，,。；;]{2,40}?(?:股份有限公司|有限责任公司|有限公司|集团|公司))",
        r"([\u4e00-\u9fa5A-Za-z0-9（）()]{2,30}?(?:股份有限公司|有限责任公司|有限公司))\s*(?:20\d{2}\s*年|年度报告|年报)",
        r"([\u4e00-\u9fa5]{2,20}?(?:股份有限公司|有限责任公司|有限公司))",
    ]
    for pat in patterns:
        m = re.search(pat, head)
        if m:
            name = m.group(1).strip().lstrip("#* ")
            name = re.sub(r"^(?:证券简称|公司名称|股票简称)[：:\s]*", "", name)
            if name and name not in {"本公司", "公司", "上市公司", "年度报告", "半年度报告"}:
                return name
    return None


def detect_year(text: str):
    head = text[:5000]
    patterns = [
        r"((?:19|20)\d{2})\s*年\s*(?:年度|半年度|前三季度|第一季度|第三季度|中期)?\s*报告",
        r"((?:19|20)\d{2})\s*年度",
        r"报告期\s*[：:]\s*((?:19|20)\d{2})\s*年",
        r"((?:19|20)\d{2})\s*年\s*(?:12|06|6|09|9|03|3)\s*月\s*\d{1,2}\s*日",
        r"\b((?:19|20)\d{2})\b",
    ]
    for pat in patterns:
        m = re.search(pat, head)
        if m:
            return m.group(1)
    return None


def detect_date(text: str, year: str = None):
    """识别报告期末日期：优先"报告期末/截至/至"等期末语境与季末/年末日期，避免取到报告期起始日。"""
    head = text[:6000]
    patterns = [
        r"((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日",
        r"((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})",
        r"((?:19|20)\d{2})/(\d{1,2})/(\d{1,2})",
    ]
    cands = []
    for pat in patterns:
        for m in re.finditer(pat, head):
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if year and str(y) != str(year):
                continue
            if not (1 <= mo <= 12 and 1 <= d <= 31):
                continue
            prefix = head[max(0, m.start() - 12):m.start()]
            score = 0
            if re.search(r"报告期末|截至|截止|期末|至\s*$", prefix):
                score += 3
            if (mo, d) in ((12, 31), (6, 30), (9, 30), (3, 31)):
                score += 2
            if re.search(r"报告期\s*[：:]\s*$", prefix):
                score -= 0.5  # 报告期：2024年1月1日 更可能是起始日
            cands.append((score, f"{y:04d}-{mo:02d}-{d:02d}"))
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return cands[0][1]


def _split_pipe(line: str):
    s = line.strip()
    if "|" not in s:
        return None
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_separator(cells):
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c != "") and any(c for c in cells)


def _header_role(cell: str, report_year):
    """判断表头单元格是否是数据列，并返回 (role, year)。role: current/prev/None。"""
    c = str(cell or "").strip()
    if not c:
        return None, None
    ym = YEAR_RE.search(c)
    # 排除"附注/注释"列
    if not ym and re.search(r"附注|注释|note|index|序号", c, re.I):
        return None, None
    if ym:
        y = ym.group(1)
        if report_year:
            if y == str(report_year):
                return "current", y
            if y == str(int(report_year) - 1):
                return "prev", y
            return ("prev" if int(y) < int(report_year) else None), y
        return "current", y
    if re.search(r"本期|本年|期末|本报告期|当年度|current|this year|year ended.*(?:20\d{2})", c, re.I):
        return "current", None
    if re.search(r"上期|上年|期初|去年同期|prior|previous|last year", c, re.I):
        return "prev", None
    return None, None


def _extract_from_tables(lines, report_year, global_mult, candidates, warnings):
    """解析 Markdown/管道表（含 XLSX 合成表），写入 candidates[field][role] = (priority, value, label, source)。"""
    i = 0
    n = len(lines)
    table_count = 0
    while i < n:
        cells = _split_pipe(lines[i])
        if cells is None:
            i += 1
            continue
        # 找分隔行：当前行是表头，下一行是 --- 或者（XLSX 合成表）就是数据
        is_sep_next = i + 1 < n and _split_pipe(lines[i + 1]) is not None and _is_separator(_split_pipe(lines[i + 1]))
        header_roles = [_header_role(c, report_year) for c in cells]
        data_idx = [(idx, role) for idx, (role, _y) in enumerate(header_roles) if role in ("current", "prev")]
        # 处理 report_year 缺失时：年份表头默认按从大到小/左到右定 current/prev
        if data_idx and report_year is None and any(header_roles[idx][1] for idx, _ in data_idx):
            years = [(idx, header_roles[idx][1]) for idx, _ in data_idx if header_roles[idx][1]]
            if years:
                latest = max(y for _, y in years)
                data_idx = [(idx, "current" if y == latest else "prev") for idx, y in years]
        if not data_idx or not is_sep_next and not _looks_like_data_row(lines[i + 1] if i + 1 < n else "", data_idx):
            i += 1
            continue
        # 找到表头，解析其后数据行
        j = i + 2 if is_sep_next else i + 1
        while j < n:
            row_cells = _split_pipe(lines[j])
            if row_cells is None or _is_separator(row_cells):
                break
            if len(row_cells) <= max(idx for idx, _ in data_idx):
                j += 1
                continue
            matched = None
            for li in range(min(2, len(row_cells))):
                matched = match_field(row_cells[li])
                if matched:
                    label_idx = li
                    break
            if matched:
                field, priority, basis = matched
                label = row_cells[label_idx]
                for idx, role in data_idx:
                    val, suffix = parse_number(row_cells[idx])
                    if val is None:
                        continue
                    mult = UNIT_MULTIPLIER.get(suffix, global_mult) if suffix else global_mult
                    value = val * mult
                    if field == "net_profit" and basis == "total":
                        key = (field, "total")
                    else:
                        key = (field, None)
                    prev = candidates.get(key, {}).get(role)
                    if prev is None or priority < prev[0]:
                        candidates.setdefault(key, {})[role] = (priority, value, label, "table")
            j += 1
        table_count += 1
        i = max(j, i + 1)
    return table_count


def _looks_like_data_row(line, data_idx):
    cells = _split_pipe(line)
    if cells is None:
        return False
    return any(idx < len(cells) and parse_number(cells[idx])[0] is not None for idx, _ in data_idx)


def _line_numbers(rest: str):
    """从标签后的文本中提取前两个数值 token（用于正文兜底）。"""
    out = []
    for m in re.finditer(r"([（(]?[+-]?\d[\d,]*(?:\.\d+)?[）)]?)\s*(" + UNIT_WORDS + r")?", rest):
        raw = m.group(1)
        val, _suffix = parse_number(raw)
        if val is not None:
            out.append((raw, m.group(2), val))
        if len(out) >= 2:
            break
    return out


def _extract_from_lines(lines, report_year, global_mult, candidates, warnings):
    """正文兜底：行首命中科目标签后取后面的数值。只补充表格没拿到的字段。"""
    existing = set()
    for (field, basis) in candidates:
        existing.add(field)
    # 按标签长度倒序，避免"净利润"抢在"归属于...净利润"之前
    syn_list = []
    for field, labels in SYNONYMS.items():
        for rank, lab in enumerate(labels):
            # 保留英文词间空格（normalize_label 会去空白，仅适用于表格标签精确匹配）
            syn_list.append((re.sub(r"\s+", " ", str(lab).lower().strip()), field, rank))
    syn_list.sort(key=lambda x: -len(x[0]))
    hits = 0
    for raw_line in lines:
        line = raw_line.strip()
        if not line or "|" in line:
            continue
        line = re.sub(r"^[\-\*\u2022>#\s]+", "", line).replace("**", "").strip()
        low = line.lower()
        for syn, field, rank in syn_list:
            if len(syn) < 2:
                continue
            if not low.startswith(syn):
                continue
            rest = line[len(syn):]
            # 标签后必须紧跟冒号/空白，或（英文报表）直接跟数值；避免"营业收入增长率"误命中
            if rest and rest[0] not in "：: \t ，," and not re.match(r"^[（(]?[+-]?\d", rest):
                continue
            rest_norm = re.sub(r"^[（(][^）)]{0,12}[）)]", "", rest).strip().lstrip("：: \t，,")
            # 跳过表头/说明性数值：rest 去标签后必须以数字（或括号负数）开头
            if not re.match(r"^[（(]?[+-]?\d", rest_norm):
                continue
            nums = _line_numbers(rest_norm)
            if not nums:
                continue
            basis = None
            if field == "net_profit":
                basis = "parent" if ("归属" in syn or "归母" in syn or "attributable" in syn) else "total"
            key = (field, basis) if basis == "total" else (field, None)
            roles = ["current", "prev"] if report_year or True else ["current"]
            # 已经有表格结果的角色不覆盖；已有值不覆盖
            for role, (raw_num, suffix, val) in zip(roles, nums):
                if role in candidates.get(key, {}):
                    continue
                if role == "prev" and len(nums) < 2:
                    continue
                mult = UNIT_MULTIPLIER.get(suffix, global_mult) if suffix else global_mult
                candidates.setdefault(key, {})[role] = (500 + rank, val * mult, syn, "text")
                hits += 1
            break
    if hits:
        warnings.append("部分字段来自正文行首匹配（非表格），请对照原文抽查后再使用。")
    return hits


def _assemble(candidates, report_year, warnings):
    """把候选值装配为 canonical 字段。net_profit 优先归母口径，其次净利润合计。"""
    data = {f: None for f in AMOUNT_FIELDS + PREV_FIELDS}
    for key, cands in candidates.items():
        field, _basis = key
        if field == "net_profit":
            continue
        for role, (priority, value, label, source) in cands.items():
            target = field if role == "current" else "prev_" + field
            data[target] = value
    parent = candidates.get(("net_profit", None), {})
    total = candidates.get(("net_profit", "total"), {})
    net_basis = None
    for role in ("current", "prev"):
        target = "net_profit" if role == "current" else "prev_net_profit"
        if role in parent:
            data[target] = parent[role][1]
            if role == "current":
                net_basis = "parent"
            else:
                net_basis = "parent_total_mixed" if net_basis == "total" else ("parent" if net_basis else net_basis)
        elif role in total:
            data[target] = total[role][1]
            if role == "current":
                net_basis = "total"
    if data["equity"] is None and data["total_equity"] is not None:
        data["equity"] = data["total_equity"]
    return data, net_basis


def extract_from_text(text: str, source_name: str = "<text>", method: str = "text"):
    """从纯文本/Markdown/CSV 文本中提取；返回 canonical dict。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    warnings = []
    report_year = detect_year(text)
    global_mult, _unit = detect_unit_multiplier(text)
    lines = text.split("\n")
    candidates = {}
    table_count = _extract_from_tables(lines, report_year, global_mult, candidates, warnings)
    _extract_from_lines(lines, report_year, global_mult, candidates, warnings)
    data, net_basis = _assemble(candidates, report_year, warnings)
    data["company_name"] = detect_company(text)
    data["report_year"] = report_year
    data["report_date"] = detect_date(text, report_year)
    data["currency"] = detect_currency(text)
    data["amount_unit"] = "元"
    extracted = [k for k in AMOUNT_FIELDS + PREV_FIELDS if data.get(k) is not None]
    missing = [k for k in AMOUNT_FIELDS if data.get(k) is None]
    if data["net_profit"] is None:
        missing = [m for m in missing if m != "net_profit"]
        if "net_profit" not in missing:
            missing.append("net_profit")
    data["_meta"] = {
        "source_file": os.path.basename(source_name),
        "method": method,
        "table_blocks": table_count,
        "text_length": len(text),
        "detected_unit_multiplier": global_mult,
        "net_profit_basis": net_basis,
        "extracted_fields": extracted,
        "missing_fields": sorted(set(missing)),
        "warnings": warnings + ["金额已统一换算为元（数值形态）；请对照原文抽查关键数字。"],
        "needs_review": True,
    }
    return data


def _rows_to_pipe(rows):
    """把二维表（xlsx/csv）转成含表头分隔行的管道表文本。"""
    out = []
    for row in rows:
        cells = []
        for v in row:
            if v is None:
                cells.append("")
            elif isinstance(v, float):
                cells.append(("%.10f" % v).rstrip("0").rstrip(".") if v == v else "")
            else:
                cells.append(str(v).replace("\n", " ").replace("|", "/").strip())
        if any(cells):
            out.append("| " + " | ".join(cells) + " |")
    return out


def _inject_separators(pipe_lines):
    """为 xlsx/csv 合成表：在识别为表头的行后插入 --- 分隔行。"""
    out = []
    for i, line in enumerate(pipe_lines):
        out.append(line)
        cells = _split_pipe(line) or []
        role_hits = sum(1 for c in cells if _header_role(c, None)[0] in ("current", "prev"))
        if role_hits >= 1 and not (i > 0 and _split_pipe(pipe_lines[i - 1]) and _is_separator(_split_pipe(pipe_lines[i - 1]))):
            # 仅当下一行不是分隔行且当前行不含数字金额时，视为表头
            nxt = _split_pipe(pipe_lines[i + 1]) if i + 1 < len(pipe_lines) else None
            if nxt is not None and not _is_separator(nxt):
                out.append("| " + " | ".join(["---"] * len(cells)) + " |")
    return out


def read_text_file(path: str):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_csv_as_text(path: str):
    text = read_text_file(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    return "\n".join(_inject_separators(_rows_to_pipe(rows)))


def read_xlsx_as_text(path: str, sheet: str = None):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ExtractionError("读取 .xlsx 需要 openpyxl；未安装时请另存为 CSV 或手动提供 raw JSON。") from exc
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ExtractionError(f"无法打开工作簿: {exc}") from exc
    names = wb.sheetnames
    if sheet:
        if sheet not in names:
            wb.close()
            raise ExtractionError(f"工作表 '{sheet}' 不存在；可用: {names}")
        names = [sheet]
    parts = []
    for name in names:
        ws = wb[name]
        parts.append(f"### {name}")
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(list(r))
        parts.extend(_inject_separators(_rows_to_pipe(rows)))
    wb.close()
    return "\n".join(parts)


def read_pdf_as_text(path: str):
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractionError("读取 PDF 需要 pypdf；未安装时请提供文本/Excel 或 raw JSON。") from exc
    try:
        reader = PdfReader(path)
    except Exception as exc:
        raise ExtractionError(f"无法打开 PDF: {exc}") from exc
    parts = []
    empty_pages = 0
    for page in reader.pages:
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        if not t.strip():
            empty_pages += 1
        parts.append(t)
    text = "\n".join(parts)
    if not text.strip():
        raise ExtractionError("PDF 未提取到文本层（可能为扫描件）；请用 parse_document/OCR 或手工提供 raw JSON。")
    return text


def extract_file(path: str, fmt: str = "auto", sheet: str = None):
    p = Path(path)
    if not p.is_file():
        raise ExtractionError(f"文件不存在: {path}")
    ext = p.suffix.lower()
    if fmt == "auto":
        fmt = {".xlsx": "xlsx", ".xlsm": "xlsx", ".pdf": "pdf", ".csv": "csv", ".tsv": "csv", ".json": "json", ".md": "markdown", ".markdown": "markdown", ".txt": "text"}.get(ext, "text")
    warnings = []
    if fmt == "json":
        try:
            obj = json.loads(read_text_file(path))
        except Exception as exc:
            raise ExtractionError(f"JSON 解析失败: {exc}") from exc
        if not isinstance(obj, dict):
            raise ExtractionError("JSON 顶层必须是对象（raw financial data）")
        obj.setdefault("_meta", {})
        obj["_meta"].update({"source_file": p.name, "method": "json", "needs_review": obj["_meta"].get("needs_review", True)})
        return obj
    if fmt == "xlsx":
        text = read_xlsx_as_text(path, sheet)
        method = "xlsx"
    elif fmt == "pdf":
        text = read_pdf_as_text(path)
        method = "pdf"
        warnings.append("PDF 版面经文本化后表格结构可能丢失，提取结果务必对照原页核对。")
    elif fmt == "csv":
        text = read_csv_as_text(path)
        method = "csv"
    elif fmt in ("text", "markdown"):
        text = read_text_file(path)
        method = fmt
    else:
        raise ExtractionError(f"不支持的格式: {fmt}")
    if not text.strip():
        raise ExtractionError("文件内容为空或无法解析。")
    data = extract_from_text(text, source_name=p.name, method=method)
    data["_meta"]["warnings"] = warnings + data["_meta"]["warnings"]
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="从财报文本/CSV/XLSX/PDF 提取核心财务数据，输出统一 JSON（金额统一为元）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 extract_financials.py annual_report_excerpt.md --output extracted.json\n"
            "  python3 extract_financials.py report.xlsx --sheet 利润表 --output extracted.json\n"
            "  python3 extract_financials.py report.pdf --output extracted.json\n"
            "  提取结果务必对照原文抽查；缺字段保持 null，可用 --template 生成手工填写模板。\n"
        ),
    )
    parser.add_argument("source", nargs="?", help="财报源文件（txt/md/csv/xlsx/pdf/json）")
    parser.add_argument("--format", default="auto", choices=["auto", "text", "markdown", "xlsx", "pdf", "csv", "json"], help="输入格式，默认按扩展名判断")
    parser.add_argument("--sheet", help="xlsx 工作表名（默认扫描全部工作表）")
    parser.add_argument("--output", "-o", help="输出 JSON 路径；缺省打印到 stdout")
    parser.add_argument("--template", action="store_true", help="不读取文件，输出一份可手工填写的 raw JSON 模板")
    args = parser.parse_args(argv)
    try:
        if args.template:
            data = {f: None for f in AMOUNT_FIELDS + PREV_FIELDS}
            data.update({"company_name": None, "report_year": None, "report_date": None, "currency": "CNY", "amount_unit": "元"})
            data["_meta"] = {"template": True, "note": "按 canonical 字段手工填写；金额单位：元。net_profit 填归母净利润，deducted_net_profit 填扣非归母净利润。"}
        else:
            if not args.source:
                parser.error("需要提供 SOURCE 文件，或使用 --template")
            data = extract_file(args.source, args.format, args.sheet)
    except ExtractionError as exc:
        print(f"[extract_financials] 错误: {exc}", file=sys.stderr)
        return EXIT_INPUT
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        if out.parent and str(out.parent) not in ("", "."):
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        meta = data.get("_meta", {})
        summary = {"status": "ok", "output": str(out), "extracted_count": len(meta.get("extracted_fields", [])), "missing_fields": meta.get("missing_fields", []), "warnings": meta.get("warnings", [])}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(text)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国商事合同审查 CLI（本地、确定性初筛 + 结构化报告）。

用法（先在工作区执行 extract_skill_assets("contract-review")，脚本位于 .skills/contract-review/scripts/）：

  python3 .skills/contract-review/scripts/contract_review.py parse  --input 合同.docx --output parsed.json
  python3 .skills/contract-review/scripts/contract_review.py review --input 合同.docx --party 甲方 --output-dir out/
  python3 .skills/contract-review/scripts/contract_review.py review --input 合同.pdf  --party 乙方 --output-dir out/ --annotate
  python3 .skills/contract-review/scripts/contract_review.py review --input 合同.docx --output-dir out/ --extra analyst_findings.json

能力边界：
  * 解析 docx（含表格）/ pdf 文本层（pypdf）/ txt / md；
  * 按条切分 + 确定性核验（金额大小写与分期、日期与期限、交叉引用、主体名称、必备条款、占位符）；
  * 方向敏感规则按“我方立场”闸门过滤，对我方有利/中性的候选不提示并记入 gate_discarded；
  * 输出结构化 JSON、Markdown 与 Word 审查报告；--annotate 可对 docx 追加“批注”（w:comments），
    不修改原文、不写 Track Changes 修订痕迹；pdf/txt 不支持批注。
  * 规则引擎是初筛，不替代审查人的语义复核（权利义务对等、交易实质、隐性免责、行业合规等）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

sys.dont_write_bytecode = True  # 不在随包技能目录生成 __pycache__
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from docx_comments import CommentPayload, export_docx_with_comments  # noqa: E402

ENGINE_VERSION = "1.0"
REPORT_TITLE = "合同审查报告"

LEVEL_ORDER = {"P0": 0, "P1": 1, "P2": 2}
LEVEL_LABEL = {"P0": "高风险 · 必须修改", "P1": "中风险 · 优先争取", "P2": "低风险 · 建议完善"}
NEGOTIATION_BY_LEVEL = {
    "P0": "底线条款：本次签署前必须修改，不接受口头承诺替代",
    "P1": "核心商业条件：优先争取修改，可作为价格/交付条件交换",
    "P2": "完善性条款：可接受现有安排，或作为让步筹码",
}

# ---------------------------------------------------------------------------
# 立场与当事人标签
# ---------------------------------------------------------------------------
PARTY_LABELS = [
    "甲方", "乙方", "丙方", "买方", "卖方", "委托方", "受托方", "采购方", "供应方",
    "出租方", "承租方", "发包方", "承包方", "许可方", "被许可方", "转让方", "受让方",
]
SIDE_A = {"甲方", "买方", "委托方", "采购方", "出租方", "发包方", "许可方", "转让方"}
SIDE_B = {"乙方", "卖方", "受托方", "供应方", "承租方", "承包方", "被许可方", "受让方"}
LABEL_ALT = "|".join(sorted(PARTY_LABELS, key=len, reverse=True))
LABEL_RE = re.compile("(?:" + LABEL_ALT + ")")
ACTOR_GROUP = "(?P<actor>" + LABEL_ALT + ")"


def label_side(label: Optional[str]) -> Optional[str]:
    if not label:
        return None
    label = label.strip()
    if label in SIDE_A:
        return "A"
    if label in SIDE_B:
        return "B"
    return None


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------
@dataclass
class Block:
    pid: str
    text: str
    kind: str = "paragraph"


@dataclass
class Clause:
    cid: str
    heading: str
    title: str
    article_num: Optional[int]
    blocks: List[Block] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks)


@dataclass
class ParsedDoc:
    source: str
    fmt: str
    title: str
    blocks: List[Block]
    anchors: Dict[str, str]
    clauses: List[Clause]
    body_chars: int


# ---------------------------------------------------------------------------
# 解析：docx / pdf / txt / md
# ---------------------------------------------------------------------------
_EMPTY_LINE_RE = re.compile(r"^第\s*\d+\s*页(?:\s*[／/]?\s*共\s*\d+\s*页)?$|^[-—–]?\s*\d{1,3}\s*[-—–]?$")
_PAGE_LINE_RE = re.compile(r"^第\s*\d+\s*页\s*[／/]?\s*共\s*\d+\s*页$")


def _clean_text(text: str) -> str:
    text = (text or "").replace("\u3000", " ").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _is_noise_line(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if _PAGE_LINE_RE.match(t):
        return True
    if re.fullmatch(r"[-—–]?\s*\d{1,3}\s*[-—–]?", t):
        return True
    if re.fullmatch(r"(?:第\s*\d+\s*页)?\s*共\s*\d+\s*页", t):
        return True
    return False


def _parse_docx(path: Path) -> Tuple[List[Block], Dict[str, str], str]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    body = doc.element.body
    blocks: List[Block] = []
    anchors: Dict[str, str] = {}
    p_index = 0
    t_index = 0
    title = path.stem
    first_text_seen = False
    for child in list(body.iterchildren()):
        if child.tag == qn("w:p"):
            p_index += 1
            text = _clean_text(Paragraph(child, doc).text)
            if not text:
                continue
            pid = "p%d" % p_index
            anchors[pid] = text
            if not first_text_seen:
                first_text_seen = True
                if len(text) <= 60 and not re.match(r"^(?:甲方|乙方|合同编号|编号)", text):
                    title = text
            if _is_noise_line(text):
                continue
            blocks.append(Block(pid=pid, text=text, kind="paragraph"))
        elif child.tag == qn("w:tbl"):
            t_index += 1
            table = Table(child, doc)
            rows = child.findall("./" + qn("w:tr"))
            for r_idx, tr in enumerate(rows, start=1):
                tcs = tr.findall("./" + qn("w:tc"))
                cell_texts: List[str] = []
                for c_idx, tc in enumerate(tcs, start=1):
                    paras = tc.findall("./" + qn("w:p"))
                    for cp_idx, pel in enumerate(paras, start=1):
                        txt = _clean_text(Paragraph(pel, doc).text)
                        if not txt:
                            continue
                        cpid = "t%dr%dc%dp%d" % (t_index, r_idx, c_idx, cp_idx)
                        anchors[cpid] = txt
                        cell_texts.append(txt)
                if cell_texts:
                    row_text = " | ".join(cell_texts)
                    if _is_noise_line(row_text):
                        continue
                    rid = "t%dr%d" % (t_index, r_idx)
                    anchors.setdefault(rid, row_text)
                    blocks.append(Block(pid=rid, text=row_text, kind="table_row"))
    # anchors also include row pids (for quote fallback)
    return blocks, anchors, title


def _parse_pdf(path: Path) -> Tuple[List[Block], Dict[str, str], str]:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("解析 PDF 需要 pypdf（随包环境已提供）: %s" % exc)
    reader = PdfReader(str(path))
    blocks: List[Block] = []
    anchors: Dict[str, str] = {}
    title = path.stem
    n = 0
    first_seen = False
    for page_no, page in enumerate(reader.pages, start=1):
        try:
            page_text = page.extract_text() or ""
        except Exception as exc:
            print("警告：第 %d 页文本抽取失败，已跳过：%s" % (page_no, exc), file=sys.stderr)
            continue
        for line_no, raw in enumerate(page_text.splitlines(), start=1):
            text = _clean_text(raw)
            if not text or _is_noise_line(text):
                continue
            n += 1
            pid = "pg%dl%d" % (page_no, line_no)
            anchors[pid] = text
            if not first_seen:
                first_seen = True
                if len(text) <= 60:
                    title = text
            blocks.append(Block(pid=pid, text=text, kind="pdf_line"))
    return blocks, anchors, title


def _parse_plain(path: Path) -> Tuple[List[Block], Dict[str, str], str]:
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise RuntimeError("无法解码文本文件（已尝试 UTF-8 / GB18030），请另存为 UTF-8 后重试")
    blocks: List[Block] = []
    anchors: Dict[str, str] = {}
    title = path.stem
    n = 0
    first_seen = False
    for raw_line in text.splitlines():
        line = _clean_text(raw_line)
        if not line or _is_noise_line(line):
            continue
        n += 1
        pid = "b%d" % n
        anchors[pid] = line
        if not first_seen:
            first_seen = True
            if len(line) <= 60:
                title = line
        blocks.append(Block(pid=pid, text=line, kind="text_line"))
    return blocks, anchors, title


def parse_input(path: Path) -> ParsedDoc:
    if not path.exists():
        raise FileNotFoundError("输入文件不存在: %s" % path)
    suffix = path.suffix.lower()
    if suffix == ".docx":
        blocks, anchors, title = _parse_docx(path)
        fmt = "docx"
    elif suffix == ".pdf":
        blocks, anchors, title = _parse_pdf(path)
        fmt = "pdf"
    elif suffix in (".txt", ".md", ".markdown"):
        blocks, anchors, title = _parse_plain(path)
        fmt = "text"
    elif suffix == ".doc":
        raise RuntimeError("不支持旧二进制 .doc：请用 Word/WPS 另存为 .docx 后重试")
    else:
        raise RuntimeError("不支持的文件类型: %s（支持 .docx/.pdf/.txt/.md）" % suffix)
    if not blocks:
        raise RuntimeError("未从文件中提取到任何文本（扫描版 PDF 需先 OCR；空白文档请检查）")
    clauses = split_clauses(blocks)
    body_chars = sum(len(b.text) for b in blocks)
    return ParsedDoc(source=str(path), fmt=fmt, title=title, blocks=blocks, anchors=anchors, clauses=clauses, body_chars=body_chars)


# ---------------------------------------------------------------------------
# 条款切分
# ---------------------------------------------------------------------------
_CN_NUM = "零〇一二两三四五六七八九十百千"
_ARTICLE_RE = re.compile(r"^第\s*([" + _CN_NUM + r"\d]+)\s*条(?:\s*[、.．:：]?\s*(.*))?$")
_CHAPTER_RE = re.compile(r"^第\s*([" + _CN_NUM + r"\d]+)\s*[章节编部分]")
_CN_HEAD_RE = re.compile(r"^([一二三四五六七八九十]+)\s*[、.．]\s*(.*)$")
_NUM_HEAD_RE = re.compile(r"^(\d+)\s*[、.．]\s*(.+)$")


def cn_to_int(text: str) -> Optional[int]:
    """把常见中文数字（≤999）或阿拉伯数字转成 int。"""
    if text is None:
        return None
    s = text.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000}
    total = 0
    num = 0
    for ch in s:
        if ch in digits:
            num = digits[ch]
        elif ch in units:
            total += (num or 1) * units[ch]
            num = 0
        else:
            return None
    return total + num


def _heading_title(rest: str) -> str:
    rest = (rest or "").strip(" 、.．:：")
    if len(rest) <= 24 and not rest.endswith("。"):
        return rest
    return ""


def split_clauses(blocks: List[Block]) -> List[Clause]:
    article_hits = [b for b in blocks if _ARTICLE_RE.match(b.text)]
    chapter_hits = [b for b in blocks if _CHAPTER_RE.match(b.text)]
    cn_hits = [b for b in blocks if _CN_HEAD_RE.match(b.text) and len(b.text) <= 40]
    num_hits = [b for b in blocks if _NUM_HEAD_RE.match(b.text) and len(b.text) <= 40]

    def finalize(clauses: List[Clause]) -> List[Clause]:
        for c in clauses:
            c.blocks = [b for b in c.blocks if b.text.strip()]
        return [c for c in clauses if c.blocks]

    if article_hits:
        clauses: List[Clause] = []
        current: Optional[Clause] = None
        preamble: List[Block] = []
        for b in blocks:
            m = _ARTICLE_RE.match(b.text)
            if m:
                if current is not None:
                    clauses.append(current)
                num_raw = m.group(1)
                num = cn_to_int(num_raw)
                rest = m.group(2) or ""
                title = _heading_title(rest)
                heading = "第%s条%s" % (num_raw, (" " + title) if title else "")
                current = Clause(cid="", heading=heading, title=title or ("第%s条" % num_raw), article_num=num, blocks=[b])
            elif current is None:
                preamble.append(b)
            else:
                current.blocks.append(b)
        if current is not None:
            clauses.append(current)
        all_clauses: List[Clause] = []
        if preamble:
            all_clauses.append(Clause(cid="C00", heading="首部/前言", title="合同首部与当事人信息", article_num=None, blocks=preamble))
        for i, c in enumerate(clauses, start=1):
            c.cid = "C%02d" % i
            all_clauses.append(c)
        return finalize(all_clauses)

    if chapter_hits:
        clauses = []
        current = None
        preamble = []
        for b in blocks:
            if _CHAPTER_RE.match(b.text):
                if current is not None:
                    clauses.append(current)
                current = Clause(cid="", heading=b.text, title=b.text, article_num=None, blocks=[b])
            elif current is None:
                preamble.append(b)
            else:
                current.blocks.append(b)
        if current is not None:
            clauses.append(current)
        all_clauses = []
        if preamble:
            all_clauses.append(Clause(cid="C00", heading="首部/前言", title="合同首部与当事人信息", article_num=None, blocks=preamble))
        for i, c in enumerate(clauses, start=1):
            c.cid = "C%02d" % i
            all_clauses.append(c)
        return finalize(all_clauses)

    if cn_hits:
        clauses = []
        current = None
        preamble = []
        for b in blocks:
            m = _CN_HEAD_RE.match(b.text)
            if m and len(b.text) <= 40:
                if current is not None:
                    clauses.append(current)
                title = _heading_title(m.group(2))
                current = Clause(cid="", heading=b.text, title=title or b.text, article_num=None, blocks=[b])
            elif current is None:
                preamble.append(b)
            else:
                current.blocks.append(b)
        if current is not None:
            clauses.append(current)
        all_clauses = []
        if preamble:
            all_clauses.append(Clause(cid="C00", heading="首部/前言", title="合同首部与当事人信息", article_num=None, blocks=preamble))
        for i, c in enumerate(clauses, start=1):
            c.cid = "C%02d" % i
            all_clauses.append(c)
        return finalize(all_clauses)

    if num_hits and len(num_hits) >= 2:
        clauses = []
        current = None
        preamble = []
        for b in blocks:
            m = _NUM_HEAD_RE.match(b.text)
            if m and len(b.text) <= 40:
                if current is not None:
                    clauses.append(current)
                title = _heading_title(m.group(2))
                current = Clause(cid="", heading=b.text, title=title or b.text, article_num=None, blocks=[b])
            elif current is None:
                preamble.append(b)
            else:
                current.blocks.append(b)
        if current is not None:
            clauses.append(current)
        all_clauses = []
        if preamble:
            all_clauses.append(Clause(cid="C00", heading="首部/前言", title="合同首部与当事人信息", article_num=None, blocks=preamble))
        for i, c in enumerate(clauses, start=1):
            c.cid = "C%02d" % i
            all_clauses.append(c)
        return finalize(all_clauses)

    # 无标题结构：每段一条，保留原文顺序
    return [Clause(cid="C%02d" % i, heading="段落 %d" % i, title="段落 %d" % i, article_num=None, blocks=[b]) for i, b in enumerate(blocks, start=1)]


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def sentence_quote(text: str, start: int, end: int, max_len: int = 180) -> str:
    left = max(text.rfind("。", 0, start), text.rfind("；", 0, start), text.rfind("\n", 0, start))
    left = 0 if left < 0 else left + 1
    rights = [i for i in (text.find("。", end), text.find("；", end), text.find("\n", end)) if i >= 0]
    right = min(rights) + 1 if rights else len(text)
    quote = text[left:right].strip()
    if len(quote) > max_len:
        pad_l = min(40, max(0, start - left))
        pad_r = min(60, max(0, right - end))
        s = max(left, start - pad_l)
        e = min(right, end + pad_r)
        quote = ("…" if s > left else "") + text[s:e].strip() + ("…" if e < right else "")
    return quote


def block_of_clause(clause: Clause, pid: str) -> Optional[Block]:
    for b in clause.blocks:
        if b.pid == pid:
            return b
    return None


def contract_text(parsed: ParsedDoc) -> str:
    return "\n".join(b.text for b in parsed.blocks)


# ---------------------------------------------------------------------------
# 规则引擎：方向敏感的正则规则
# ---------------------------------------------------------------------------
@dataclass
class Rule:
    id: str
    category: str
    title: str
    level: str
    pattern: str
    direction: str  # always | self | other | benefit_other
    explanation: str
    suggestion: str
    negotiation: str
    legal_basis: str = ""
    confidence: str = "中"
    validator: Optional[Any] = None  # callable(match, ctx) -> bool
    actor_group: Optional[str] = "actor"


def _pct_ge(match: re.Match, threshold: float) -> bool:
    for g in match.groups():
        if g is None:
            continue
        try:
            return float(g) >= threshold
        except ValueError:
            continue
    return False


RULES: List[Rule] = [
    Rule(
        id="R-BREACH-50", category="违约责任", title="我方违约金比例畸高（≥50%）", level="P0",
        pattern=r"(?P<actor>" + LABEL_ALT + r")(?:[^。；\n]{0,25}?(?:违约金|违约责任)[^。；\n]{0,22}?(?:按|为|达|支付|计|承担|处以)[^。；\n]{0,14}?([5-9]\d|\d{3,}(?:\.\d+)?)\s*[%％]|[^。；\n]{0,42}?(?:按|为|达|支付|计|承担|处以)[^。；\n]{0,14}?([5-9]\d|\d{3,}(?:\.\d+)?)\s*[%％][^。；\n]{0,18}?(?:违约金|违约责任))",
        direction="self",
        explanation="该条约定我方违约金按合同价款的高比例计算，一旦触发，赔付敞口可能远超我方在该交易中的收益；违约金过分高于实际损失的，虽可依法请求调减，但需另行举证且存在裁量不确定。",
        suggestion="将违约金比例降至与实际损失相当（建议不超过合同总价的 20%–30%），明确违约金以实际损失为限并设置赔偿总额上限；同时争取对等约定对方违约责任。",
        negotiation="底线条款：签署前必须修改，不接受仅以“届时可请求法院调减”作为保留理由",
        legal_basis="《中华人民共和国民法典》第五百八十五条（违约金过分高于造成的损失的，可请求适当减少）",
        validator=lambda m, ctx: _pct_ge(m, 50),
    ),
    Rule(
        id="R-BREACH-30", category="违约责任", title="我方违约金比例偏高（30%–50%）", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")(?:[^。；\n]{0,25}?(?:违约金|违约责任)[^。；\n]{0,22}?(?:按|为|达|支付|计|承担|处以)[^。；\n]{0,14}?((?:3\d|4\d)(?:\.\d+)?)\s*[%％]|[^。；\n]{0,42}?(?:按|为|达|支付|计|承担|处以)[^。；\n]{0,14}?((?:3\d|4\d)(?:\.\d+)?)\s*[%％][^。；\n]{0,18}?(?:违约金|违约责任))",
        direction="self",
        explanation="该比例高于商事交易通常可接受水平（行业惯例多在合同总价 10%–30%），触发时我方现金流出压力大，且可能挤压后续谈判空间。",
        suggestion="争取降至 20%–30% 区间，或改为按实际损失计算并设上限；对等核查对方违约责任是否同比例约定。",
        negotiation="核心商业条件：优先争取修改，可作为价款或付款节点让步的交换",
        legal_basis="《中华人民共和国民法典》第五百八十五条",
        validator=lambda m, ctx: _pct_ge(m, 30),
    ),
    Rule(
        id="R-UNLIMITED-LIAB", category="违约责任", title="我方承担全部/无限责任且未设上限", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,20}?(?:承担|赔偿|负责)[^。；\n]{0,18}?(?:一切|全部|所有|无限|任何)(?:的)?(?:法律)?(?:责任|损失|赔偿|费用)",
        direction="self",
        explanation="“全部/一切/无限责任”未区分过错程度、因果关系与损失范围，可能使我方为第三方行为或间接损失买单，且缺乏可预期的风险上限。",
        suggestion="限缩为“因我方违约给守约方造成的直接损失”，明确排除间接损失、可得利益、商誉损失；设置累计赔偿上限（如合同总价的 100% 或已收款项金额）。",
        negotiation="核心商业条件：优先争取，至少设置赔偿上限与排除间接损失",
        legal_basis="《中华人民共和国民法典》第五百八十四条（损失赔偿额以违约造成的损失为限，包括可得利益但受可预见规则限制）",
        validator=lambda m, ctx: not re.search(r"无需承担|不承担|不负责|免除", m.group(0)),
    ),
    Rule(
        id="R-INDIRECT-WAIVER-OTHER", category="违约责任", title="对方被免除间接损失/可得利益赔偿责任", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,22}?(?:不承担|无需承担|不负|不赔偿|均不承担)[^。；\n]{0,18}?(?:间接损失|可得利益|预期利益|利润损失|商誉损失)",
        direction="benefit_other",
        explanation="对方违约时，我方本可主张的可得利益、预期利润等损失被预先排除，赔偿范围被压缩至直接损失，可能不足以覆盖我方实际商业损失。",
        suggestion="删除该排除或改为双向适用；至少保留对方违约时我方就可得利益、替代交易差价及合理维权费用索赔的权利。",
        negotiation="核心商业条件：优先争取删除或对等化",
        legal_basis="《中华人民共和国民法典》第五百八十四条",
    ),
    Rule(
        id="R-EXEMPT-ALL-OTHER", category="违约责任", title="对方被免除全部/一切责任", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,20}?(?:不承担|免除|无需承担|无需负责)[^。；\n]{0,12}?(?:任何|全部|一切)(?:的)?(?:法律)?责任",
        direction="benefit_other",
        explanation="该条款使对方在违约、侵权或数据/合规事件中不承担任何责任，我方救济渠道被实质性掏空，权利义务显失对等。",
        suggestion="删除“任何/全部责任”的概括免责，改为按过错与因果关系承担相应责任；明确因对方故意或重大过失造成损失不得免责。",
        negotiation="底线条款：签署前必须修改",
        legal_basis="《中华人民共和国民法典》第五百零六条（造成对方人身损害、因故意或重大过失造成对方财产损失的免责条款无效）",
        validator=lambda m, ctx: not re.search(r"解除|终止", m.group(0)),
    ),
    Rule(
        id="R-TERMINATE-ANYTIME-OTHER", category="履行/解除", title="对方享有随时/无条件单方解除权", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,12}?(?:有权|可以)[^。；\n]{0,10}?(?:随时|单方|无条件|无需说明理由|无理由|任意)[^。；\n]{0,10}?(?:解除|终止)",
        direction="other",
        explanation="对方可在无正当理由、无通知期或无补偿的情况下单方解除，我方为履约已投入的备货、人力、定制开发成本可能无法收回。",
        suggestion="删除随时解除权，或限定为对方严重违约/法定解除情形；如保留任意解除权，应约定不少于 30 日的书面通知期及已发生成本、未履行部分合理利润的补偿。",
        negotiation="核心商业条件：优先争取对等权利或补偿机制",
        legal_basis="《中华人民共和国民法典》第五百六十二条、第五百六十三条（约定解除与法定解除）",
    ),
    Rule(
        id="R-TERMINATE-NO-LIAB-OTHER", category="履行/解除", title="对方解除/终止合同无需通知或无需承担责任", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,12}?(?:有权|可以)[^。；\n]{0,10}?(?:单方)?(?:解除|终止)[^。；\n]{0,16}?(?:无需|无须|不必|不承担)[^。；\n]{0,10}?(?:提前通知|通知|补偿|赔偿|责任)",
        direction="other",
        explanation="对方解除时既无通知期也无需承担补偿或赔偿责任，我方无法提前安排替代交易或主张投入损失。",
        suggestion="约定解除须提前不少于 30 日书面通知，并对已接收款项、已投入成本及未履行部分作出结算；因对方原因解除的应承担违约责任。",
        negotiation="核心商业条件：优先争取",
        legal_basis="《中华人民共和国民法典》第五百六十六条（合同解除后的恢复原状、赔偿损失）",
    ),
    Rule(
        id="R-VARIATION-UNILATERAL-OTHER", category="履行/解除", title="对方享有单方变更/调整合同权利", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,12}?(?:有权|可以)[^。；\n]{0,8}?(?:单方|随时|自行)?(?:变更|修改|调整)(?:本合同|本协议|合同|协议)(?:的)?(?:内容|条款|价款|价格|服务范围)?",
        direction="other",
        explanation="对方可单方变更合同内容、价格或服务范围，我方对履约成本与预期收益失去确定性。",
        suggestion="改为“变更须经双方协商一致并签署书面补充协议”；确需保留单方调整权的，限定事由、提前通知期及我方解除/退出权。",
        negotiation="核心商业条件：优先争取",
        legal_basis="《中华人民共和国民法典》第五百四十三条（当事人协商一致可以变更合同）",
    ),
    Rule(
        id="R-ASSIGN-UNILATERAL-OTHER", category="履行/解除", title="对方可单方转让合同权利义务", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,16}?(?:有权|可以)[^。；\n]{0,10}?(?:转让|转移|让与)[^。；\n]{0,12}?(?:本合同|本协议|合同|协议)?(?:项下)?(?:的)?(?:权利|义务|权利义务|全部权利)",
        direction="other",
        explanation="合同权利义务概括转让无需我方同意时，我方可能被迫与资信、履约能力不明的第三方继续交易。",
        suggestion="约定任何一方转让合同权利义务须经对方事先书面同意；关联公司内部重组转让的，应提前通知并保证履约能力不降低。",
        negotiation="可交换：若对方为大型集团，可接受关联方转让但须保留书面通知与履约担保",
        legal_basis="《中华人民共和国民法典》第五百五十一条（债务转移须经债权人同意）、第五百五十五条（合同权利义务一并转让须经对方同意）",
    ),
    Rule(
        id="R-SETOFF-UNILATERAL-OTHER", category="价款与支付", title="对方享有单方抵扣/抵销权", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,18}?(?:有权|可以|可直接)[^。；\n]{0,14}?(?:抵扣|抵销|扣除)[^。；\n]{0,16}?(?:应付|货款|款项|费用|报酬)",
        direction="other",
        explanation="对方可单方从应付款项中抵扣其单方认定的违约金、损失或费用，我方回款金额与现金流被单方削减，且难以事前异议。",
        suggestion="删除单方抵扣权，或限定为“经双方书面确认或生效裁判文书确定的到期债权”，并明确抵扣前书面通知及异议期。",
        negotiation="核心商业条件：优先争取限制",
        legal_basis="《中华人民共和国民法典》第五百六十八条（法定抵销的条件与通知）",
    ),
    Rule(
        id="R-GUARANTEE-JOINT", category="违约责任", title="我方提供连带责任保证/担保", level="P0",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,20}?(?:提供|承担|作为|出具)[^。；\n]{0,12}?连带(?:责任)?(?:保证|担保|责任)",
        direction="self",
        explanation="连带责任保证下，债权人可直接要求我方在保证范围内承担全部责任，无需先向主债务人追偿；若未约定保证范围与期间，风险敞口可能覆盖主债务全部本息及实现债权费用。",
        suggestion="优先改为一般保证或删除；确需提供连带保证的，明确保证范围（仅本金/明确上限）、保证期间（主债务履行期届满之日起 6 个月）及追偿权、反担保安排。",
        negotiation="底线条款：签署前必须修改并履行内部担保审批",
        legal_basis="《中华人民共和国民法典》第六百八十一条至第六百九十三条（保证合同；保证范围与保证期间）",
    ),
    Rule(
        id="R-ACCEPTANCE-DEEMED", category="履行/验收", title="逾期未验收/未异议即视为验收合格", level="P1",
        pattern=r"(?:(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,18}?)?(?:逾期|未在[^。；\n]{0,10}?内)[^。；\n]{0,12}?(?:未提出异议|未验收|未回复|未提出|未确认)[^。；\n]{0,12}?视为(?:验收合格|验收通过|验收完成|认可|同意|接受)",
        direction="self",
        explanation="以期限届满或未回复推定验收合格，可能使我方在未实际完成检验、隐蔽瑕疵尚未发现时丧失质量异议与索赔权利。",
        suggestion="改为“经双方签署书面验收单后方为验收合格”；保留“逾期未答复仅视为同意启动验收，不视为放弃质量异议”，并约定隐蔽瑕疵在质保期内仍可主张。",
        negotiation="核心商业条件：优先争取",
        legal_basis="《中华人民共和国民法典》第六百二十条至第六百二十三条（买受人检验期限、质量异议）",
        confidence="中",
    ),
    Rule(
        id="R-ACCEPTANCE-WAIVER", category="履行/验收", title="验收后排除质量异议/追责权利", level="P1",
        pattern=r"验收(?:合格|通过|完成)后[^。；\n]{0,20}?(?:不得|无权|不再|不能)[^。；\n]{0,12}?(?:提出异议|主张|追究|索赔|要求)",
        direction="always",
        explanation="验收通过即免除供方质量责任，会使隐蔽瑕疵、质量保证期内的故障修复与索赔失去合同依据。",
        suggestion="限缩为“验收仅证明表面质量，不免除供方对隐蔽瑕疵、质量问题及质保期内的维修、更换与赔偿责任”。",
        negotiation="核心商业条件：优先争取",
        legal_basis="《中华人民共和国民法典》第六百一十七条、第六百二十一条（质量不符合约定的违约责任；隐蔽瑕疵）",
    ),
    Rule(
        id="R-IP-OWNERSHIP-OTHER", category="知识产权", title="成果知识产权归属对方或未保留我方权益", level="P1",
        pattern=r"(?:知识产权|著作权|专利权|技术成果|开发成果|研究成果|设计成果|项目成果|成果)[^。；\n]{0,28}?(?:归|属于|由)(?P<actor>甲方|乙方|双方)[^。；\n]{0,10}?(?:所有|享有|持有)",
        direction="benefit_other",
        explanation="成果知识产权全部归属对方时，我方作为出资/委托一方可能无法自行实施、改进或再许可，后续使用需另行取得授权，存在被“锁定”的风险。",
        suggestion="争取成果归我方所有，或至少约定我方享有永久、不可撤销、免费、可转授权的全球实施许可；明确背景知识产权各自保留，改进成果归属与收益分配；对方享有著作人身权的，应约定署名与修改安排。",
        negotiation="底线条款：核心成果权属属底线，可接受共有但须明确实施与处置规则",
        legal_basis="《中华人民共和国民法典》第八百四十三条至第八百六十一条（技术合同成果归属）；《中华人民共和国著作权法》第十九条（委托作品约定优先）",
    ),
    Rule(
        id="R-IP-OWNERSHIP-BOTH", category="知识产权", title="成果由双方共有，未明确份额与处置规则", level="P2",
        pattern=r"(?:知识产权|著作权|专利权|技术成果|开发成果|研究成果|设计成果|项目成果|成果)[^。；\n]{0,28}?(?:归|属于|由)(?P<actor>双方|甲乙双方)(?:共同)?[^。；\n]{0,8}?(?:所有|享有|持有)",
        direction="always",
        explanation="共有知识产权在申请、实施许可、转让、维权及费用分担上缺乏规则时，容易因一方不同意而无法处置，收益分配也易产生争议。",
        suggestion="补充共有份额、单独实施与许可规则、转让与维权决策机制、申请及维持费用分担、收益分配与放弃权利时的处理。",
        negotiation="可交换：共有本身可接受，但须补齐实施与处置规则",
        legal_basis="《中华人民共和国民法典》第八百六十条（合作开发成果申请专利的权利归属）；《中华人民共和国专利法》第十四条（共有专利权的行使）",
        actor_group="actor",
    ),
    Rule(
        id="R-CONF-PERPETUAL", category="保密", title="永久/无限期保密义务且范围未限缩", level="P2",
        pattern=r"(?:永久|无限期|长期|永久性)[^。；\n]{0,8}?保密|保密(?:义务|期限)[^。；\n]{0,12}?(?:永久|无限期|不受期限限制)",
        direction="always",
        explanation="保密义务无期限、无例外情形时，我方在信息已公开或自主研发完成后仍受约束，举证与合规成本长期存在。",
        suggestion="明确保密期限（一般为披露后 3–5 年，商业秘密可至信息进入公有领域为止）；补充已合法知悉、公开信息、独立开发、依法披露等例外；如我方为接收方，限缩为披露方书面标明“保密”的信息。",
        negotiation="可交换：可接受长期保密，但应补齐例外与期限",
        legal_basis="《中华人民共和国反不正当竞争法》第九条（商业秘密）；《中华人民共和国民法典》第五百零一条（缔约保密义务）",
    ),
    Rule(
        id="R-CONF-LIQUIDATED", category="保密", title="违反保密义务的固定违约金/赔偿金额", level="P2",
        pattern=r"(?:违反|泄露)[^。；\n]{0,12}?保密(?:义务|约定|信息)?[^。；\n]{0,18}?(?:支付|承担|赔偿)[^。；\n]{0,12}?([0-9][0-9,，]*(?:\.\d+)?)\s*(?:万元|万|元)",
        direction="always",
        explanation="固定金额的保密违约金未与实际损失挂钩，可能畸高或被认定无效；我方作为接收方时赔付敞口不可控，作为披露方时难以覆盖实际损失。",
        suggestion="改为赔偿实际损失（含合理维权费用、商誉损失），或约定违约金的同时明确不足部分可另行追偿；金额应结合信息价值与可能损失合理确定。",
        negotiation="可交换：可接受违约金机制，但金额与计算基础需合理",
        legal_basis="《中华人民共和国民法典》第五百八十五条；《中华人民共和国反不正当竞争法》第十七条",
    ),
    Rule(
        id="R-PRIVACY-BROAD-CONSENT", category="合规", title="个人信息/数据授权范围过宽或不可撤销", level="P1",
        pattern=r"(?:个人信息|个人数据|用户数据|数据信息)[^。；\n]{0,20}?(?:无条件|无需另行|不可撤销|永久|无限期)[^。；\n]{0,12}?(?:授权|同意|使用|共享|处理)",
        direction="always",
        explanation="概括、不可撤销的数据授权可能不符合个人信息处理的“告知—同意”“最小必要”要求，若涉及个人信息超范围处理，双方均面临合规与侵权风险。",
        suggestion="按处理目的、方式、数据种类、保存期限、共享对象逐项列明并取得单独同意；约定删除/返还、安全保护义务、数据泄露通知及责任分担；明确一方违约导致行政处罚或第三方索赔的赔偿责任。",
        negotiation="底线条款：合规要求不可让步，授权范围须可限定、可撤回",
        legal_basis="《中华人民共和国个人信息保护法》第六条、第十三条至第十七条、第四十七条；《中华人民共和国数据安全法》第二十七条",
    ),
    Rule(
        id="R-FINAL-INTERPRETATION", category="合规", title="单方享有合同最终解释权", level="P2",
        pattern=r"最终解释权(?:归|属于)(?P<actor>甲方|乙方|本公司|本单位|双方)",
        direction="benefit_other",
        explanation="单方最终解释权属于格式条款中排除对方主要权利、加重对方责任的情形，可能被认定无效，且无助于争议解决。",
        suggestion="删除单方最终解释权；约定条款歧义时按合同目的、交易习惯及诚信原则解释，或由双方协商达成书面补充协议。",
        negotiation="可交换：通常对方会接受删除",
        legal_basis="《中华人民共和国民法典》第四百九十六条至第四百九十八条（格式条款提示说明义务与不利解释规则）",
    ),
    Rule(
        id="R-FORCE-MAJEURE-WIDE", category="履行/解除", title="不可抗力范围过宽，可能涵盖商业风险", level="P2",
        pattern=r"不可抗力[^。；\n]{0,25}?(?:包括|含|系指)[^。；\n]{0,30}?(?:市场(?:行情)?变化|价格(?:上涨|波动)|原材料(?:涨价|上涨)|经营困难|政策(?:调整|变化)|资金周转)",
        direction="always",
        explanation="将市场价格波动、经营困难等商业风险纳入不可抗力，可能导致对方在无过错情形下免责、拒绝履行或解除合同。",
        suggestion="限缩为“不能预见、不能避免且不能克服的客观情况”，明确排除商业风险、资金困难、上游涨价；补充通知时限、证明文件及减损义务，并约定持续超过一定期限后的解除与结算。",
        negotiation="可交换：通常可按法定定义收窄",
        legal_basis="《中华人民共和国民法典》第一百八十条、第五百九十条（不可抗力定义、通知与证明）",
    ),
    Rule(
        id="R-LAW-REPEALED", category="效力/援引", title="援引已废止法律", level="P1",
        pattern=r"《(?:中华人民共和国)?(?:经济合同法|合同法|担保法|物权法|民法通则|侵权责任法|婚姻法|继承法|收养法)》",
        direction="always",
        explanation="《合同法》《担保法》《物权法》《民法通则》《侵权责任法》等已随《民法典》施行而废止，继续援引会导致合同依据不准确，影响可执行性与专业判断。",
        suggestion="统一更新为《中华人民共和国民法典》对应编章及现行有效的法律、行政法规；同步核对具体条文序号。",
        negotiation="可交换：技术性修订，通常对方无异议",
        legal_basis="《中华人民共和国民法典》第一千二百六十条（自 2021 年 1 月 1 日起施行，相关单行法同时废止）",
    ),
    Rule(
        id="R-ARB-INSTITUTION", category="争议解决", title="仲裁机构约定不明确", level="P1",
        pattern=r"(?:提交|申请|由|向)[^。；\n]{0,14}?仲裁(?:解决|处理|裁决)?",
        direction="always",
        explanation="仅约定“提交仲裁”而未写明具体的仲裁委员会名称，可能因仲裁机构约定不明导致仲裁协议效力争议，最终仍需通过诉讼确认管辖，增加解决成本。",
        suggestion="明确写明“提交××仲裁委员会，按照该会届时有效的仲裁规则进行仲裁”，并约定仲裁地、仲裁语言、仲裁员人数与送达方式；注意仲裁与诉讼只能择一。",
        negotiation="核心商业条件：可与管辖地一并谈判",
        legal_basis="《中华人民共和国仲裁法》第十六条、第十八条（仲裁协议内容；仲裁委员会约定不明的补充协议）",
        confidence="高",
        validator=lambda m, ctx: not re.search(r"仲裁委员会|仲裁院|仲裁机构|仲裁中心|CIETAC|贸仲", m.string),
    ),
    Rule(
        id="R-JURISDICTION-OTHER", category="争议解决", title="约定对方所在地法院管辖，增加我方应诉成本", level="P1",
        pattern=r"(?P<actor>" + LABEL_ALT + r")(?:所在地|住所地|注册地|登记地|营业地)(?:的)?(?:有管辖权)?(?:的)?人民法院",
        direction="benefit_other",
        explanation="约定由对方所在地法院专属管辖的，我方作为原告时需异地起诉，作为被告时需异地应诉，差旅、律师与时间成本显著上升，且地方法院对本地企业的倾向性不可忽视。",
        suggestion="争取改为“我方所在地人民法院”或“被告所在地人民法院”；如对方坚持，可接受“合同履行地”或约定由中立第三方仲裁机构仲裁。",
        negotiation="核心商业条件：优先争取，可作为价格让步的交换",
        legal_basis="《中华人民共和国民事诉讼法》第三十五条（协议管辖）；《中华人民共和国民法典》第四百九十六条至第四百九十八条（格式条款）",
    ),
    Rule(
        id="R-PAYMENT-BEFORE-INVOICE", category="价款与支付", title="先付款后开票，我方付款后取得发票存在风险", level="P2",
        pattern=r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,16}?(?:先(?:行)?(?:付款|支付)|付款后|支付后)[^。；\n]{0,14}?(?:开票|开具发票|提供发票|取得发票)",
        direction="self",
        explanation="先款后票时，若对方延迟开票或开具不合规发票，我方已付款却无法及时抵扣进项税，催票与追偿成本较高。",
        suggestion="约定对方在收款前或收款同时开具合规增值税专用发票（注明税率、开票信息），或约定“付款以收到合规发票为前提”；补充延迟开票的违约责任及进项税损失承担。",
        negotiation="可交换：可接受先款后票，但须约定开票时限与违约责任",
        legal_basis="《中华人民共和国发票管理办法》第十九条、第二十条（销售商品、提供服务应开具发票）",
    ),
    Rule(
        id="R-EXCLUSIVE-ARRANGEMENT", category="合规", title="独家/排他性合作安排，缺少期限、区域或退出机制", level="P2",
        pattern=r"(?:独家|排他|唯一)[^。；\n]{0,10}?(?:供应商|经销商|代理商|合作方|渠道商|授权方)",
        direction="always",
        explanation="独家或排他安排会限制我方在相关区域/渠道的选择权，若未约定业绩考核、期限、区域范围与退出条件，可能在合作不达预期时被动。",
        suggestion="明确独家范围（产品、区域、渠道、客户）、期限、最低采购/销售目标、考核与解除条件、违反排他义务的违约责任及终止后的过渡安排。",
        negotiation="核心商业条件：只在对方能带来明确资源或业绩承诺时接受",
        legal_basis="《中华人民共和国民法典》第五百零九条（诚信履行）、第五百六十二条（约定解除）",
    ),
]


def _find_actor(text: str, match: re.Match, rule: Rule) -> Tuple[Optional[str], str]:
    label = None
    if rule.actor_group:
        try:
            label = match.group(rule.actor_group)
        except (IndexError, KeyError):
            label = None
    if label:
        if label in ("双方", "甲乙双方"):
            return "BOTH", label
        return label_side(label), label
    prefix = text[: match.start()]
    cut = max(prefix.rfind("。"), prefix.rfind("；"), prefix.rfind("\n"))
    prefix = prefix[cut + 1:]
    hits = list(LABEL_RE.finditer(prefix))
    if hits:
        label = hits[-1].group(0)
        return label_side(label), label
    return None, ""


# ---------------------------------------------------------------------------
# 审查上下文与发现项
# ---------------------------------------------------------------------------
class Ctx:
    def __init__(self, parsed: ParsedDoc, party: str, today: _dt.date, title: Optional[str] = None):
        self.parsed = parsed
        self.party = party
        self.neutral = party in ("中立", "neutral", "均势")
        self.our_side: Optional[str] = None if self.neutral else label_side(party)
        if not self.neutral and self.our_side is None:
            raise ValueError("--party 需为 甲方/乙方/买方/卖方/委托方/受托方 等当事人称谓，或 中立")
        self.our_label = party if not self.neutral else "中立"
        self.today = today
        self.title = title or parsed.title
        self.findings: List[Dict[str, Any]] = []
        self.gate_discarded: List[Dict[str, Any]] = []
        self.checks: Dict[str, Any] = {}
        self._seen: set = set()

    def other_side(self) -> Optional[str]:
        if self.our_side == "A":
            return "B"
        if self.our_side == "B":
            return "A"
        return None

    def add(self, *, rule_id: str, level: str, category: str, title: str, explanation: str,
            suggestion: str, clause: Optional[Clause] = None, block: Optional[Block] = None,
            quote: str = "", negotiation: Optional[str] = None, legal_basis: str = "",
            confidence: str = "中", source: str = "deterministic", paragraph_id: Optional[str] = None,
            clause_position: Optional[str] = None, revised_text: str = "") -> Optional[Dict[str, Any]]:
        key = (rule_id, clause.cid if clause else "", (quote or "")[:36])
        if key in self._seen:
            return None
        self._seen.add(key)
        pos = clause_position if clause_position is not None else (clause.heading if clause else "全文")
        pid = paragraph_id if paragraph_id is not None else (block.pid if block else None)
        f = {
            "id": "",
            "rule_id": rule_id,
            "level": level if level in LEVEL_ORDER else "P1",
            "category": category,
            "title": title,
            "clause_id": clause.cid if clause else None,
            "clause_position": pos,
            "paragraph_id": pid,
            "quote": quote,
            "explanation": explanation,
            "suggestion": suggestion,
            "revised_text": revised_text,
            "negotiation": negotiation or NEGOTIATION_BY_LEVEL[level],
            "legal_basis": legal_basis,
            "confidence": confidence,
            "source": source,
        }
        self.findings.append(f)
        return f

    def gate(self, rule: Rule, actor_side: Optional[str], actor_label: str, clause: Clause, quote: str) -> Optional[str]:
        """返回 None 表示保留；返回字符串表示丢弃原因。"""
        if self.neutral:
            return None
        if rule.direction == "always":
            return None
        if rule.direction == "self":
            if actor_side and actor_side != "BOTH" and actor_side != self.our_side:
                return "责任/义务主体为对方（%s），该条款对我方有利或中性" % (actor_label or "对方")
            return None
        if rule.direction in ("other", "benefit_other"):
            if actor_side == "BOTH":
                return "双方共同享有/承担，对我方无单向不利"
            if actor_side == self.our_side:
                return "权利/受益方为我方（%s），该条款对我方有利" % (actor_label or self.our_label)
            return None
        return None

    def discard(self, rule_id: str, title: str, clause: Optional[Clause], quote: str, reason: str) -> None:
        self.gate_discarded.append({
            "rule_id": rule_id, "title": title,
            "clause_position": clause.heading if clause else "全文",
            "quote": quote[:120], "reason": reason,
        })


# ---------------------------------------------------------------------------
# 正则规则扫描
# ---------------------------------------------------------------------------
def run_rule_scan(ctx: Ctx) -> None:
    for rule in RULES:
        rx = re.compile(rule.pattern)
        for clause in ctx.parsed.clauses:
            for block in clause.blocks:
                for m in rx.finditer(block.text):
                    if rule.validator is not None:
                        try:
                            if not rule.validator(m, ctx):
                                continue
                        except Exception:
                            continue
                    actor_side, actor_label = _find_actor(block.text, m, rule)
                    quote = sentence_quote(block.text, m.start(), m.end())
                    reason = ctx.gate(rule, actor_side, actor_label, clause, quote)
                    if reason:
                        ctx.discard(rule.id, rule.title, clause, quote, reason)
                        continue
                    if rule.direction == "self" and actor_side and actor_side == "BOTH":
                        # 双方共同承担，降级为提示
                        level = "P2"
                        conf = "中"
                    else:
                        level = rule.level
                        conf = rule.confidence if (actor_side or rule.direction == "always") else "低"
                    ctx.add(
                        rule_id=rule.id, level=level, category=rule.category, title=rule.title,
                        explanation=rule.explanation, suggestion=rule.suggestion, clause=clause,
                        block=block, quote=quote, negotiation=rule.negotiation,
                        legal_basis=rule.legal_basis, confidence=conf,
                    )


# ---------------------------------------------------------------------------
# 金额核验
# ---------------------------------------------------------------------------
CN_UPPER_DIGITS = {"零": 0, "〇": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9}
CN_UPPER_UNITS = {"拾": 10, "佰": 100, "仟": 1000}
CN_UPPER_BIG = {"万": 10000, "亿": 100000000}
_UP_CHARS = "零壹贰叁肆伍陆柒捌玖拾佰仟万亿元圆角分整正"


def parse_cn_upper_amount(raw: str) -> Optional[float]:
    s = (raw or "").strip().replace("人民币", "").replace(" ", "")
    s = s.rstrip("整正")
    if not s:
        return None
    s = s.replace("圆", "元")
    frac = 0.0
    if "元" in s:
        int_part, frac_part = s.split("元", 1)
    else:
        int_part, frac_part = s, ""
    total = 0
    section = 0
    number = 0
    for ch in int_part:
        if ch in CN_UPPER_DIGITS:
            number = CN_UPPER_DIGITS[ch]
        elif ch in CN_UPPER_UNITS:
            section += (number or 1) * CN_UPPER_UNITS[ch]
            number = 0
        elif ch in CN_UPPER_BIG:
            section += number
            total += section * CN_UPPER_BIG[ch]
            section = 0
            number = 0
        elif ch == "零":
            continue
        else:
            return None
    total += section + number
    if frac_part:
        m = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", frac_part)
        if m:
            frac += CN_UPPER_DIGITS[m.group(1)] * 0.1
        m = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", frac_part)
        if m:
            frac += CN_UPPER_DIGITS[m.group(1)] * 0.01
    return float(total) + frac


def _money_value(num: str, unit: str) -> float:
    v = float(num.replace(",", "").replace("，", ""))
    if unit in ("万", "万元"):
        v *= 10000.0
    return v


def _fmt_money(v: float) -> str:
    if abs(v - round(v)) < 0.005:
        return "{:,.2f}".format(v)
    return "{:,.2f}".format(v)


_UP1_RE = re.compile(r"(?:人民币)?\s*[（(]?\s*(?:大写|大写金额)\s*[）)]?\s*[:：为]?\s*(?:人民币)?\s*([" + _UP_CHARS + r"]{2,})")
_UP2_RE = re.compile(r"人民币\s*([" + _UP_CHARS + r"]{2,}(?:元|圆)[零壹贰叁肆伍陆柒捌玖拾佰仟万亿角分整正]{0,8})")
_LOW_NEAR_RE = re.compile(r"(?:小写|￥|¥|RMB|人民币)\s*[:：]?\s*([0-9][0-9,，]*(?:\.[0-9]+)?)\s*(万元|万|元)?")
_LOW_GEN_RE = re.compile(r"([0-9][0-9,，]*(?:\.[0-9]+)?)\s*(万元|万|元)")
_TOTAL_KEY = r"(?:合同总价(?:款)?|合同总金额|合同总额|总价款|价款总额|总金额|合同价款|项目总价|项目总金额)"
_TOTAL_AMT_RE = re.compile(_TOTAL_KEY + r"[^。；\n]{0,24}?(?:人民币|￥|¥|RMB)?\s*([0-9][0-9,，]*(?:\.[0-9]+)?)\s*(万元|万|元)")
_TOTAL_UP_RE = re.compile(_TOTAL_KEY + r"[^。；\n]{0,24}?(?:人民币)?\s*[（(]?\s*(?:大写|大写金额)\s*[）)]?\s*[:：为]?\s*(?:人民币)?\s*([" + _UP_CHARS + r"]{2,})")
_PAY_WORDS_RE = re.compile(r"付款|支付|预付|首付|进度款|尾款|结算|货款|服务费|报酬|价款|款项|费用")
_PAY_EXCLUDE_RE = re.compile(r"违约金|滞纳金|逾期|利率|折扣|保证金|税|上浮|下浮|赔偿")
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
_PCT_CN_RE = re.compile(r"百分之([零一二三四五六七八九十百\d]+(?:点[零一二三四五六七八九\d]+)?)")


def _cn_small_number(text: str) -> Optional[float]:
    if text.isdigit():
        return float(text)
    if "点" in text:
        a, b = text.split("点", 1)
        ia = cn_to_int(a)
        if ia is None:
            return None
        digits = "".join(str(cn_to_int(ch)) for ch in b if cn_to_int(ch) is not None)
        return float("%s.%s" % (ia, digits)) if digits else float(ia)
    v = cn_to_int(text)
    return float(v) if v is not None else None


def _extract_pcts(text: str) -> List[Tuple[float, int, int]]:
    out: List[Tuple[float, int, int]] = []
    for m in _PCT_RE.finditer(text):
        ctx_txt = text[max(0, m.start() - 10): m.end() + 8]
        if _PAY_EXCLUDE_RE.search(ctx_txt):
            continue
        try:
            out.append((float(m.group(1)), m.start(), m.end()))
        except ValueError:
            pass
    for m in _PCT_CN_RE.finditer(text):
        ctx_txt = text[max(0, m.start() - 10): m.end() + 8]
        if _PAY_EXCLUDE_RE.search(ctx_txt):
            continue
        v = _cn_small_number(m.group(1))
        if v is not None:
            out.append((v, m.start(), m.end()))
    out.sort(key=lambda x: x[1])
    return out


def check_amounts(ctx: Ctx) -> None:
    parsed = ctx.parsed
    total: Optional[float] = None
    total_block: Optional[Tuple[Clause, Block, str]] = None
    total_upper: Optional[float] = None
    # 1) 合同总价
    for clause in parsed.clauses:
        for block in clause.blocks:
            m = _TOTAL_AMT_RE.search(block.text)
            if m:
                v = _money_value(m.group(1), m.group(2) or "元")
                if total is None:
                    total = v
                    total_block = (clause, block, m.group(0))
                break
            mu = _TOTAL_UP_RE.search(block.text)
            if mu:
                v = parse_cn_upper_amount(mu.group(1))
                if v and total is None:
                    total = v
                    total_upper = v
                    total_block = (clause, block, mu.group(0))
                break
        if total is not None:
            break
    # 2) 大写/小写逐处比对
    for clause in parsed.clauses:
        for block in clause.blocks:
            text = block.text
            ups: List[Tuple[str, float, int, int]] = []
            for m in _UP1_RE.finditer(text):
                v = parse_cn_upper_amount(m.group(1))
                if v is not None:
                    ups.append((m.group(1), v, m.start(), m.end()))
            for m in _UP2_RE.finditer(text):
                # avoid duplicate overlapping with _UP1_RE
                if any(not (m.end() <= s or m.start() >= e) for _, _, s, e in ups):
                    continue
                v = parse_cn_upper_amount(m.group(1))
                if v is not None:
                    ups.append((m.group(1), v, m.start(), m.end()))
            if not ups:
                continue
            lows: List[Tuple[float, int, int]] = []
            for m in _LOW_NEAR_RE.finditer(text):
                lows.append((_money_value(m.group(1), m.group(2) or "元"), m.start(), m.end()))
            for m in _LOW_GEN_RE.finditer(text):
                if any(not (m.end() <= s or m.start() >= e) for _, s, e in lows):
                    continue
                lows.append((_money_value(m.group(1), m.group(2) or "元"), m.start(), m.end()))
            for raw_up, up_val, us, ue in ups:
                # choose nearest lowercase amount in same block
                candidates = [l for l in lows if l[2] > ue - 2 or l[1] < us]
                chosen = None
                if candidates:
                    chosen = min(candidates, key=lambda l: min(abs(l[1] - us), abs(ue - l[2])))
                elif total is not None and re.search(_TOTAL_KEY, text):
                    chosen = (total, us, ue)
                if chosen is None:
                    continue
                low_val, ls, le = chosen
                if abs(up_val - low_val) > max(0.01, 0.0005 * max(abs(up_val), abs(low_val))):
                    s0 = min(us, ls) if ls != us else us
                    e0 = max(ue, le)
                    f = ctx.add(
                        rule_id="A-1", level="P0", category="金额/价款", title="合同金额大写与小写不一致",
                        explanation="同一笔金额的中文大写为 %s（折合 %s 元），小写金额为 %s 元，二者相差 %s 元。金额不一致时，争议中通常以大写为准或以合同解释规则确定，但我方付款/收款预期将产生重大不确定性，对方可能据此主张更高金额。" % (raw_up, _fmt_money(up_val), _fmt_money(low_val), _fmt_money(abs(up_val - low_val))),
                        suggestion="核对真实交易金额，统一大写与小写至完全一致；建议以“人民币（大写）××元整（¥××.××）”格式书写，并同步核对分期金额、发票金额及印花税计税依据。",
                        clause=clause, block=block, quote=sentence_quote(text, s0, e0),
                        negotiation=NEGOTIATION_BY_LEVEL["P0"],
                        legal_basis="《中华人民共和国民法典》第一百四十二条、第四百六十六条（合同解释规则）；金额记载不一致时应结合实际履行与交易习惯确定真实意思",
                        confidence="高",
                    )
    # 3) 付款比例 / 分期金额
    pct_nodes: List[Tuple[Clause, Block, float]] = []
    pay_blocks: List[Tuple[Clause, Block, List[Tuple[float, int, int]], List[Tuple[float, int, int]]]] = []
    for clause in parsed.clauses:
        for block in clause.blocks:
            text = block.text
            if not _PAY_WORDS_RE.search(text):
                continue
            pcts = _extract_pcts(text)
            # amounts in this block
            amts: List[Tuple[float, int, int]] = []
            for m in _LOW_GEN_RE.finditer(text):
                amts.append((_money_value(m.group(1), m.group(2) or "元"), m.start(), m.end()))
            for m in _LOW_NEAR_RE.finditer(text):
                if any(not (m.end() <= s or m.start() >= e) for _, s, e in amts):
                    continue
                amts.append((_money_value(m.group(1), m.group(2) or "元"), m.start(), m.end()))
            pay_blocks.append((clause, block, pcts, amts))
            for v, s, e in pcts:
                pct_nodes.append((clause, block, v))
    # 3a) 比例合计
    if len(pct_nodes) >= 2:
        total_pct = sum(x[2] for x in pct_nodes)
        if 50.0 <= total_pct <= 150.0 and abs(total_pct - 100.0) > 0.01:
            first_clause, first_block, _ = pct_nodes[0]
            detail = "、".join("%.4g%%" % x[2] for x in pct_nodes)
            positions = sorted({x[0].heading for x in pct_nodes})
            first_pct = _extract_pcts(first_block.text)
            q = sentence_quote(first_block.text, first_pct[0][1], first_pct[0][2]) if first_pct else first_block.text[:150]
            ctx.add(
                rule_id="A-3", level="P0", category="金额/价款", title="分期付款比例合计不等于 100%",
                explanation="全文付款条款中的比例合计为 %.4g%%（%s），与 100%% 相差 %.4g%%。比例缺口或溢出的部分没有对应付款节点，可能导致条件达成后无法确定应付金额，或出现重复支付/漏付争议。" % (total_pct, detail, abs(total_pct - 100.0)),
                suggestion="核对各期付款比例，使之合计等于 100%；如保留质保金/尾款，请明确其比例、支付条件与期限。修改后请同步核对各期金额与合同总价的一致性。",
                clause=first_clause, block=first_block, quote=q,
                negotiation=NEGOTIATION_BY_LEVEL["P0"],
                legal_basis="《中华人民共和国民法典》第五百一十条、第五百一十一条（合同约定不明确的补充与确定）",
                confidence="高",
            )
    # 3b) 分期金额合计
    if total is not None:
        amt_nodes: List[Tuple[Clause, Block, float]] = []
        for clause, block, pcts, amts in pay_blocks:
            text = block.text
            if not amts or pcts:
                continue
            if re.search(_TOTAL_KEY, text):
                continue
            if re.search(r"违约金|滞纳金|保证金|押金|赔偿", text):
                continue
            for amt_val, _s, _e in amts:
                amt_nodes.append((clause, block, amt_val))
        if len(amt_nodes) >= 2:
            s = sum(x[2] for x in amt_nodes)
            if abs(s - total) > max(1.0, 0.005 * total):
                c0, b0, _ = amt_nodes[0]
                detail = " + ".join(_fmt_money(x[2]) for x in amt_nodes)
                am = _LOW_GEN_RE.search(b0.text)
                q = sentence_quote(b0.text, am.start(), am.end()) if am else b0.text[:150]
                ctx.add(
                    rule_id="A-2", level="P0", category="金额/价款", title="分期付款金额合计与合同总价不一致",
                    explanation="各期付款金额合计为 %s 元（%s），合同总价为 %s 元，差额 %s 元。分期合计与总价不符时，双方对未覆盖部分是否仍需支付极易产生争议。" % (_fmt_money(s), detail, _fmt_money(total), _fmt_money(total - s)),
                    suggestion="核对合同总价与各期金额：调整分期金额使其合计等于合同总价，或明确差额部分的性质（如质保金、尾款）及支付条件；同步核对含税/不含税口径。",
                    clause=c0, block=b0, quote=q,
                    negotiation=NEGOTIATION_BY_LEVEL["P0"],
                    legal_basis="《中华人民共和国民法典》第五百一十条、第五百一十一条",
                    confidence="高",
                )
        # 3c) 单期金额与百分比
        for clause, block, pcts, amts in pay_blocks:
            text = block.text
            if len(pcts) != 1 or len(amts) != 1:
                continue
            if re.search(_TOTAL_KEY, text):
                continue
            pct = pcts[0][0]
            amt = amts[0][0]
            expected = total * pct / 100.0
            if abs(amt - expected) > max(1.0, 0.01 * expected):
                start = min(pcts[0][1], amts[0][1])
                end = max(pcts[0][2], amts[0][2])
                ctx.add(
                    rule_id="A-4", level="P0", category="金额/价款", title="单期付款金额与约定比例不一致",
                    explanation="该期约定按 %.4g%% 付款，按合同总价 %s 元计算应为 %s 元，但条款载明的金额为 %s 元，二者相差 %s 元。" % (pct, _fmt_money(total), _fmt_money(expected), _fmt_money(amt), _fmt_money(abs(amt - expected))),
                    suggestion="核对付款比例与金额，二者择一修订并保持全篇一致；若金额为含税/不含税口径差异，应在条款中明确。",
                    clause=clause, block=block, quote=sentence_quote(text, start, end),
                    negotiation=NEGOTIATION_BY_LEVEL["P0"],
                    legal_basis="《中华人民共和国民法典》第五百一十条、第五百一十一条",
                    confidence="高",
                )
    ctx.checks["amounts"] = {
        "total": total,
        "total_upper": total_upper,
        "total_quote": total_block[2] if total_block else None,
        "percentages": [x[2] for x in pct_nodes],
        "percent_sum": round(sum(x[2] for x in pct_nodes), 4) if pct_nodes else None,
        "payment_blocks": len(pay_blocks),
    }


# ---------------------------------------------------------------------------
# 日期/期限核验
# ---------------------------------------------------------------------------
_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ISO_DATE_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_RANGE_RE = re.compile(
    r"(?:自|从)?\s*(?:(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(\d{4})[-/.](\d{1,2})[-/.](\d{1,2}))\s*(?:起)?\s*(?:至|到|—|–|-|~|～)\s*(?:(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(\d{4})[-/.](\d{1,2})[-/.](\d{1,2}))\s*(?:止)?"
)


def _to_date(y: Any, m: Any, d: Any) -> Optional[_dt.date]:
    try:
        return _dt.date(int(y), int(m), int(d))
    except (TypeError, ValueError):
        return None


def _extract_dates(text: str) -> List[Tuple[_dt.date, int, int]]:
    out: List[Tuple[_dt.date, int, int]] = []
    for m in _DATE_RE.finditer(text):
        dt = _to_date(m.group(1), m.group(2), m.group(3))
        if dt:
            out.append((dt, m.start(), m.end()))
    for m in _ISO_DATE_RE.finditer(text):
        if any(not (m.end() <= s or m.start() >= e) for _, s, e in out):
            continue
        dt = _to_date(m.group(1), m.group(2), m.group(3))
        if dt:
            out.append((dt, m.start(), m.end()))
    out.sort(key=lambda x: x[1])
    return out


def check_dates(ctx: Ctx) -> None:
    today = ctx.today
    ranges: List[Dict[str, Any]] = []
    seen_ranges: set = set()
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            text = block.text
            if not re.search(r"期限|有效期|合同期|服务期|合作期|租赁期|履行期|雇用期|聘用期|自.{0,12}起", text):
                continue
            if re.search(r"试用期", text) and not re.search(r"合同期限|合同期|有效期", text):
                continue
            m = _RANGE_RE.search(text)
            if not m:
                continue
            g = m.groups()
            start = _to_date(g[0], g[1], g[2]) if g[0] else _to_date(g[3], g[4], g[5])
            end = _to_date(g[6], g[7], g[8]) if g[6] else _to_date(g[9], g[10], g[11])
            if not start or not end:
                continue
            key = (start, end, clause.cid)
            if key in seen_ranges:
                continue
            seen_ranges.add(key)
            ranges.append({
                "clause_id": clause.cid, "clause_position": clause.heading,
                "paragraph_id": block.pid, "start": start.isoformat(), "end": end.isoformat(),
                "quote": sentence_quote(text, m.start(), m.end()),
            })
            if end < start:
                ctx.add(
                    rule_id="A-5", level="P0", category="期限/日期", title="合同起止日期倒置（终止日早于起始日）",
                    explanation="合同起始日为 %s，终止日为 %s，终止日早于起始日，期限约定自相矛盾，履行期限无法确定。" % (start.isoformat(), end.isoformat()),
                    suggestion="核对真实起止日期并更正；如为笔误，统一全文日期表述；同步检查付款、交付、质保等依赖期限的条款。",
                    clause=clause, block=block, quote=sentence_quote(text, m.start(), m.end()),
                    negotiation=NEGOTIATION_BY_LEVEL["P0"],
                    legal_basis="《中华人民共和国民法典》第四百七十条、第五百一十条（合同内容与约定不明的确定）",
                    confidence="高",
                )
                continue
            if end < today:
                ctx.add(
                    rule_id="A-7", level="P0", category="期限/日期", title="合同期限已届满（截止日早于审查日）",
                    explanation="合同期限至 %s 止，审查日为 %s，合同期限已届满。若双方仍在履行，将处于无书面合同或需续签/顺延的状态，权利义务与争议解决依据可能落空。" % (end.isoformat(), today.isoformat()),
                    suggestion="核实是否已续签、延期或以实际履行继续；如已续签请一并审查新合同；如仍履行请尽快签署书面续期协议，并核对续期后的价款、期限与解除条件。",
                    clause=clause, block=block, quote=sentence_quote(text, m.start(), m.end()),
                    negotiation=NEGOTIATION_BY_LEVEL["P0"],
                    legal_basis="《中华人民共和国民法典》第七百零五条（租赁期限不得超过二十年）、第五百五十七条（合同权利义务终止）",
                    confidence="高",
                )
            elif start < today - _dt.timedelta(days=30):
                ctx.add(
                    rule_id="A-7", level="P1", category="期限/日期", title="合同起始日早于审查日超过 30 天（倒签/追溯生效风险）",
                    explanation="合同起始日为 %s，距审查日 %s 已超过 30 天。若实际签署日晚于起始日，属于倒签/追溯生效，可能影响签署前已履行部分的责任认定、保险与合规备案。" % (start.isoformat(), today.isoformat()),
                    suggestion="确认签署日期与实际履行起始日是否一致；如为补签，建议在合同中写明实际履行起点及对已履行部分的追认，并核对签署日期、生效条件与用印审批留痕。",
                    clause=clause, block=block, quote=sentence_quote(text, m.start(), m.end()),
                    negotiation=NEGOTIATION_BY_LEVEL["P1"],
                    legal_basis="《中华人民共和国民法典》第四百九十条、第五百零二条（合同成立与生效时间）",
                    confidence="中",
                )
            # 期限描述一致性
            dm = re.search(r"(?:共计|合计|期限为|期限：|期限:|有效期为|有效期：|有效期:|合同期为|合同期限为)\s*([一二两三四五六七八九十\d]+)\s*(年|个月|月)", text)
            if dm:
                num = cn_to_int(dm.group(1))
                unit = dm.group(2)
                if num is not None:
                    months = num * 12.0 if unit == "年" else float(num)
                    actual_days = (end - start).days
                    actual_months = actual_days / 30.4375
                    if abs(actual_months - months) > max(1.2, months * 0.08):
                        ctx.add(
                            rule_id="A-5", level="P0", category="期限/日期", title="期限描述与起止日期不一致",
                            explanation="条款约定期限为 %s（约 %.1f 个月），但按载明的起止日期 %s 至 %s 计算约为 %.1f 个月，二者不一致，履行期限与到期日存在争议。" % (dm.group(0).split("：")[-1].split(":")[-1], months, start.isoformat(), end.isoformat(), actual_months),
                            suggestion="核对真实期限并统一：要么修正起止日期，要么修正期限表述；同步核对续约、通知期、付款及质保到期日等依赖期限的条款。",
                            clause=clause, block=block, quote=sentence_quote(text, m.start(), m.end()),
                            negotiation=NEGOTIATION_BY_LEVEL["P0"],
                            legal_basis="《中华人民共和国民法典》第一百四十二条、第四百六十六条（合同解释）；第五百一十条（约定不明的确定）",
                            confidence="高",
                        )
    # 关键日期缺失（无任何完整起止日期）
    if not ranges:
        all_text = contract_text(ctx.parsed)
        if not re.search(r"长期有效|无固定期限|直至.*(?:终止|完成)|永久有效", all_text):
            ctx.add(
                rule_id="C-TERM", level="P1", category="期限/日期", title="未检测到明确的合同期限/有效期",
                explanation="全文未检测到“自××年××月××日至××年××月××日”形式的期限或“长期有效/无固定期限”等表述。缺少期限将导致合同何时终止、通知期与续约条件无法确定。",
                suggestion="补充合同期限条款（生效日、终止日或终止条件）；如为框架协议，明确有效期、续签/终止条件及终止后的结算与存续条款。",
                clause=None, block=None, quote="", clause_position="全文",
                negotiation=NEGOTIATION_BY_LEVEL["P1"],
                legal_basis="《中华人民共和国民法典》第四百七十条（合同内容）；第五百一十条、第五百一十一条（约定不明的补充）",
                confidence="中",
            )
    ctx.checks["dates"] = {"today": today.isoformat(), "ranges": ranges}


# ---------------------------------------------------------------------------
# 交叉引用核验
# ---------------------------------------------------------------------------
_XREF_RE = re.compile(r"第\s*([" + _CN_NUM + r"\d]+)\s*条")
_LAW_HINT_RE = re.compile(r"《[^》]{1,30}》|民法典|合同法|劳动法|劳动合同法|民事诉讼法|仲裁法|公司法|证券法|税法|著作权法|专利法|商标法|反不正当竞争法|个人信息保护法|数据安全法|社会保险法|法律法规|司法解释|本条例|本法|该法|实施办法")


def _strip_law_spans(text: str) -> str:
    return re.sub(r"《[^》]{0,40}》\s*第\s*[零〇一二两三四五六七八九十百千\d]+\s*条", lambda m: " " * len(m.group(0)), text)


def check_cross_refs(ctx: Ctx) -> None:
    existing = {c.article_num for c in ctx.parsed.clauses if c.article_num is not None}
    refs: List[Dict[str, Any]] = []
    if not existing:
        ctx.checks["cross_refs"] = {"available": False, "reason": "未检测到“第X条”式条款编号，跳过交叉引用核验", "total": 0, "invalid": 0}
        return
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            text = block.text
            masked = _strip_law_spans(text)
            for m in _XREF_RE.finditer(masked):
                # skip heading occurrence at start
                if m.start() == 0 and clause.article_num is not None and _ARTICLE_RE.match(text):
                    continue
                before = masked[max(0, m.start() - 18): m.start()]
                if re.search(r"《|》|民法典|本法|条例|法律|法规|解释|合同编|第[零〇一二两三四五六七八九十百千\d]+编", before):
                    continue
                num = cn_to_int(m.group(1))
                if num is None:
                    continue
                refs.append({"ref_num": num, "ref_raw": m.group(0), "clause_id": clause.cid, "clause_position": clause.heading, "paragraph_id": block.pid, "quote": sentence_quote(text, m.start(), m.end())})
    invalid = [r for r in refs if r["ref_num"] not in existing]
    # dedupe invalid per (clause, ref_raw, quote)
    seen = set()
    for r in invalid:
        key = (r["clause_id"], r["ref_raw"], r["quote"])
        if key in seen:
            continue
        seen.add(key)
        clause = next((c for c in ctx.parsed.clauses if c.cid == r["clause_id"]), None)
        block = block_of_clause(clause, r["paragraph_id"]) if clause else None
        ctx.add(
            rule_id="A-8", level="P1", category="援引/交叉引用", title="交叉引用条款不存在（%s）" % r["ref_raw"],
            explanation="%s引用了“%s”，但全文解析到的条款编号中不存在该条（现有条款：%s）。错误引用会导致权利义务指向不明，争议时无法依据被引条款主张权利或抗辩。" % (r["clause_position"], r["ref_raw"], "、".join("第%d条" % n for n in sorted(existing))),
            suggestion="核对该引用指向的真实条款并更正编号；若为援引外部法律，请写明法律全称与准确条文；新增/删除条款后应全文复核所有交叉引用。",
            clause=clause, block=block, quote=r["quote"],
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国民法典》第一百四十二条、第四百六十六条（合同解释）",
            confidence="高",
        )
    ctx.checks["cross_refs"] = {
        "available": True,
        "existing_articles": sorted(existing),
        "total": len(refs),
        "valid": len(refs) - len(invalid),
        "invalid": len(invalid),
        "refs": refs[:80],
        "note": "仅核验“第X条”编号存在性；内容相关性与定义匹配需审查人语义复核。",
    }


# ---------------------------------------------------------------------------
# 主体名称与当事人
# ---------------------------------------------------------------------------
_PARTY_FIELD_RE = re.compile(r"^((?:甲方|乙方|丙方|买方|卖方|委托方|受托方|采购方|供应方|出租方|承租方|发包方|承包方|许可方|被许可方|转让方|受让方)(?:[（(][^）)]{0,12}[）)])?)\s*(?:名称)?\s*[：:]\s*(.*)$")
_COMPANY_RE = re.compile(r"[\u4e00-\u9fa5A-Za-z0-9（）()·]{2,40}?(?:有限责任公司|股份有限公司|有限公司|集团公司|集团|研究院|研究所|事务所|合伙企业(?:（有限合伙）)?|个体工商户|中心|厂|店|商行|工作室|协会|基金会|学校|医院|银行)")


def _extract_party_name(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^名称[：:]\s*", "", s)
    s = re.split(r"[，,；;]\s*(?:统一社会信用代码|法定代表人|住所|地址|联系人|电话|联系电话|注册地址|经营地)|（以下简称|\(以下简称", s)[0].strip()
    s = re.sub(r"[（(]\s*(?:盖章|签字|签章|公章|以下简称[^）)]*)\s*[）)]", "", s).strip()
    return s


def check_subjects(ctx: Ctx) -> None:
    parsed = ctx.parsed
    roles: Dict[str, List[Tuple[str, Clause, Block]]] = {}
    for clause in parsed.clauses:
        for block in clause.blocks:
            m = _PARTY_FIELD_RE.match(block.text)
            if not m:
                continue
            role = m.group(1)
            role = re.sub(r"[（(].*?[）)]", "", role).strip()
            val = _extract_party_name(m.group(2))
            if not val or not role:
                continue
            roles.setdefault(role, []).append((val, clause, block))
    parties: Dict[str, str] = {}
    for role, entries in roles.items():
        # choose the longest reasonable non-placeholder name
        vals = [v for v, _, _ in entries if not re.fullmatch(r"[_\s＿—-]+|（\s*）|\(\s*\)", v)]
        if not vals:
            continue
        name_like = [v for v in vals if _COMPANY_RE.search(v) or len(v) >= 4]
        parties[role] = (name_like or vals)[0]
        # inconsistency: different values for same role
        distinct: List[str] = []
        for v, c, b in entries:
            vv = v.strip()
            if not vv or re.fullmatch(r"[_\s＿—-]+|（\s*）|\(\s*\)", vv):
                continue
            if len(vv) < 4:
                continue
            if not _COMPANY_RE.search(vv) and not re.search(r"[\u4e00-\u9fa5]{2,}", vv):
                continue
            if all(vv not in d and d not in vv for d in distinct):
                distinct.append(vv)
        if len(distinct) >= 2:
            # filter out clearly different granularity like "XX公司" vs "XX公司北京分公司" (keep if neither contains other)
            clash = [d for d in distinct]
            reduced: List[str] = []
            for d in clash:
                if not any(d != o and d in o for o in clash):
                    reduced.append(d)
            if len(reduced) >= 2:
                first_v, first_c, first_b = next((e for e in entries if e[0].strip() == reduced[0]), entries[0])
                ctx.add(
                    rule_id="A-10", level="P1", category="主体/形式", title="同一主体名称前后不一致",
                    explanation="“%s”在合同中出现不同名称表述：%s。主体名称不一致可能导致签约主体、付款主体或诉讼被告主体认定争议，影响合同效力与执行。" % (role, " / ".join("“%s”" % r for r in reduced[:4])),
                    suggestion="以营业执照/身份证件记载的全称为准，统一首部、正文、落款及附件中的主体名称；简称应在首次出现时定义并全文一致使用；核对统一社会信用代码与签署主体。",
                    clause=first_c, block=first_b, quote=first_b.text[:160],
                    negotiation=NEGOTIATION_BY_LEVEL["P1"],
                    legal_basis="《中华人民共和国民法典》第四百七十条、第五百零二条（合同内容与生效）；第四百六十五条（合同相对性）",
                    confidence="中",
                )
    # both names identical
    if parties.get("甲方") and parties.get("乙方") and parties.get("甲方") == parties.get("乙方"):
        ctx.add(
            rule_id="A-10", level="P0", category="主体/形式", title="甲方与乙方名称相同，疑似复制错误",
            explanation="甲方与乙方名称均为“%s”，交易双方为同一主体时合同权利义务混同，可能不构成真实交易或构成关联交易/自我交易。" % parties["甲方"],
            suggestion="核对双方主体信息，区分甲乙双方名称、统一社会信用代码与联系方式；如确为关联方交易，应改用相应协议并说明交易背景与定价公允性。",
            clause=None, block=None, quote="甲方：%s；乙方：%s" % (parties["甲方"], parties["乙方"]), clause_position="首部",
            negotiation=NEGOTIATION_BY_LEVEL["P0"], legal_basis="《中华人民共和国民法典》第四百六十五条、第一百四十六条（虚假意思表示）",
            confidence="中",
        )
    # missing parties
    if "甲方" not in parties and "买方" not in parties and "委托方" not in parties and "采购方" not in parties:
        ctx.add(
            rule_id="C-PARTY", level="P1", category="主体/形式", title="未检测到甲方/买方等一方主体信息",
            explanation="未从“甲方：”“买方：”等字段提取到当事人名称。缺少一方主体信息将影响合同成立与主体资格审查。",
            suggestion="在首部补全双方名称（与营业执照/身份证件一致）、统一社会信用代码/身份证号、住所、法定代表人/负责人、联系方式；核对签约主体与用印主体一致。",
            clause=None, block=None, quote="", clause_position="首部",
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国民法典》第四百七十条（合同一般包括当事人的姓名或者名称和住所）",
            confidence="中",
        )
    if "乙方" not in parties and "卖方" not in parties and "受托方" not in parties and "供应方" not in parties:
        ctx.add(
            rule_id="C-PARTY", level="P1", category="主体/形式", title="未检测到乙方/卖方等另一方主体信息",
            explanation="未从“乙方：”“卖方：”等字段提取到当事人名称。缺少一方主体信息将影响合同成立与主体资格审查。",
            suggestion="在首部补全另一方名称、证件号码/统一社会信用代码、住所、联系人及联系方式，并核对与落款签章一致。",
            clause=None, block=None, quote="", clause_position="首部",
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国民法典》第四百七十条",
            confidence="中",
        )
    ctx.checks["parties"] = parties


# ---------------------------------------------------------------------------
# 必备条款完备性
# ---------------------------------------------------------------------------
_TOPICS: List[Dict[str, Any]] = [
    {"key": "subject", "name": "当事人信息", "level": "P2", "pattern": r"甲方|乙方|买方|卖方|委托方|受托方", "rule": "C-1", "suggestion": "补全双方名称、住所、统一社会信用代码/身份证号、法定代表人/负责人及联系方式。"},
    {"key": "object", "name": "标的/交易内容", "level": "P0", "pattern": r"标的|服务内容|服务范围|货物|产品|工作内容|项目内容|委托事项|采购|供应|开发|设计|交付内容|合作内容", "rule": "C-1", "suggestion": "在标的条款中明确交易对象、规格型号/服务范围、数量、技术要求及交付成果；避免“相关产品”“等”笼统表述。"},
    {"key": "price", "name": "价款与支付", "level": "P0", "pattern": r"价款|价格|金额|报酬|费用|支付|付款|结算|总价|计价", "rule": "C-1", "suggestion": "明确合同总价（大小写）、币种、含税/不含税及税率、发票类型、各期付款比例与金额、付款条件与期限、收款账户。"},
    {"key": "performance", "name": "履行/交付安排", "level": "P1", "pattern": r"交付|履行|验收|完成期限|工期|交货|服务期限|进度|交付时间|交付地点|到场|实施", "rule": "C-3", "suggestion": "明确交付时间、地点、方式、分批安排、风险转移节点及双方履行顺序。"},
    {"key": "quality", "name": "质量标准与验收", "level": "P1", "pattern": r"质量|验收|检验|标准|质保|保修|保证期", "rule": "C-3", "suggestion": "约定可量化的质量标准、验收标准与流程、验收期限、质量异议期、质保期及不合格产品的退换/返工/赔偿安排。"},
    {"key": "breach", "name": "违约责任", "level": "P0", "pattern": r"违约|违约金|赔偿(?:责任|损失|范围)?|损失赔偿", "rule": "C-1", "suggestion": "分别约定双方主要义务对应的违约责任、违约金计算标准、赔偿范围与上限、继续履行/解除权及救济方式。"},
    {"key": "term", "name": "合同期限/生效", "level": "P1", "pattern": r"期限|有效期|生效|终止|届满|合同期|服务期|合作期|自.{0,8}起", "rule": "C-11", "suggestion": "明确生效条件、合同起止日期/终止条件、续约机制及终止后的结算、存续条款。"},
    {"key": "dispute", "name": "争议解决", "level": "P2", "pattern": r"争议|仲裁|管辖|诉讼|法院", "rule": "C-23", "suggestion": "明确适用法律，并在仲裁与诉讼之间择一：仲裁写明具体仲裁委员会；诉讼写明有管辖权的法院；确认管辖对我方是否便利。"},
    {"key": "confidentiality", "name": "保密条款", "level": "P2", "pattern": r"保密|商业秘密|机密信息|保密信息", "rule": "C-14", "suggestion": "补充保密信息范围、保密期限、使用限制、例外情形、返还/销毁义务及违反保密义务的赔偿责任；涉技术秘密、源代码、个人信息时重点审查。"},
    {"key": "notice", "name": "通知与送达", "level": "P2", "pattern": r"送达|通知方式|通知地址|书面通知|通讯地址", "rule": "C-24", "suggestion": "约定双方通知地址、电子邮箱、送达方式、视为送达情形及地址变更通知义务，并与争议解决条款衔接。"},
]
_IP_TRIGGER_RE = re.compile(r"开发|定制|软件|源代码|编程|设计|创作|研发|技术合作|委托开发|著作权|专利|商标|技术成果|作品|内容制作|拍摄|策划|算法|模型|数据产品")
_IP_TOPIC_RE = re.compile(r"知识产权|著作权|专利权|商标权|技术成果|成果归属|版权|专利申请|软件著作权")


def check_completeness(ctx: Ctx) -> None:
    text = contract_text(ctx.parsed)
    results: List[Dict[str, Any]] = []
    for t in _TOPICS:
        found = bool(re.search(t["pattern"], text))
        results.append({"key": t["key"], "name": t["name"], "status": "有" if found else "缺", "level_if_missing": t["level"]})
        if found:
            continue
        # 当事人/通知类不铺满：当事人缺失已由主体检查提示，避免重复
        if t["key"] == "subject":
            continue
        ctx.add(
            rule_id=t["rule"], level=t["level"], category="条款完备性", title="未检测到%s相关约定" % t["name"],
            explanation="通读全文未发现“%s”相关约定。缺失该模块时，一旦发生争议，只能适用法律默认规则，可能不符合我方交易安排与风险控制预期。" % t["name"],
            suggestion=t["suggestion"],
            clause=None, block=None, quote="", clause_position="全文",
            negotiation=NEGOTIATION_BY_LEVEL[t["level"]],
            legal_basis="《中华人民共和国民法典》第四百七十条（合同内容）、第五百一十条、第五百一十一条（约定不明的补充与确定）",
            confidence="中",
        )
    # IP conditional
    ip_trigger = bool(_IP_TRIGGER_RE.search(text))
    ip_found = bool(_IP_TOPIC_RE.search(text))
    if ip_trigger and not ip_found:
        results.append({"key": "ip", "name": "知识产权归属（涉开发/创作/技术）", "status": "缺", "level_if_missing": "P1"})
        ctx.add(
            rule_id="C-13", level="P1", category="知识产权", title="涉开发/创作/技术合作但未约定知识产权归属",
            explanation="合同内容涉及开发、定制、设计、创作或技术成果，但未检测到知识产权归属、许可或侵权责任约定。成果权属不明时，依法可能归受托方/创作者所有，我方付费后无法当然取得使用权或所有权。",
            suggestion="补充知识产权条款：区分背景知识产权与新增成果；明确成果归我方所有或授予我方永久、免费、可转授权的实施许可；约定不侵权保证、第三方侵权索赔责任及职务/委托作品的权利安排。",
            clause=None, block=None, quote="", clause_position="全文",
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国民法典》第八百四十三条至第八百六十一条（技术合同）；《中华人民共和国著作权法》第十九条（委托作品）；《中华人民共和国专利法》第六条（职务发明）",
            confidence="中",
        )
    else:
        results.append({"key": "ip", "name": "知识产权归属（涉开发/创作/技术）", "status": "有" if ip_found else "不适用", "level_if_missing": "P1"})
    ctx.checks["completeness"] = results


# ---------------------------------------------------------------------------
# 占位符 / 内容空置（聚合为 1 条 P2）
# ---------------------------------------------------------------------------
_VACANCY_RE = re.compile(r"_{2,}|＿{2,}|（\s{0,4}）|\(\s{0,4}\)|\[\s{0,4}\]|【\s{0,4}】|待填|待补充|请填写|TODO|TBD|×××")


def check_vacancy(ctx: Ctx) -> None:
    hits: List[Tuple[Clause, Block, str]] = []
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            if _VACANCY_RE.search(block.text):
                hits.append((clause, block, block.text[:120]))
    if not hits:
        ctx.checks["vacancy"] = {"count": 0}
        return
    clauses = []
    for c, _, _ in hits:
        if c.heading not in clauses:
            clauses.append(c.heading)
    first_clause, first_block, first_text = hits[0]
    ctx.add(
        rule_id="C-19", level="P2", category="形式/内容空置", title="合同存在待填写空白/占位符（%d 处）" % len(hits),
        explanation="全文检测到 %d 处空白、占位符或待补充内容，分布于：%s。签署前未补齐的，可能导致主体、金额、期限等核心条款约定不明或无法履行。" % (len(hits), "、".join(clauses[:8]) + ("等" if len(clauses) > 8 else "")),
        suggestion="签署前逐项补齐并复核：金额、日期与比例不得留空；无法确定的条款应通过协商明确或删除，避免以“待定”“另行协商”悬置核心义务。如属空白模板，请以最终定稿版本重新审查。",
        clause=first_clause, block=first_block, quote=first_text,
        negotiation="签署前必须补齐；补齐后应复核金额、期限与主体信息的一致性",
        legal_basis="《中华人民共和国民法典》第四百七十条、第五百一十条、第五百一十一条",
        confidence="高",
    )
    ctx.checks["vacancy"] = {"count": len(hits), "locations": [{"clause": c.heading, "paragraph_id": b.pid, "excerpt": t} for c, b, t in hits[:40]]}


# ---------------------------------------------------------------------------
# 自定义：逾期违约金年化、定金/预付、违约金不对等、自动续约、争议解决并存/签订地管辖、开票
# ---------------------------------------------------------------------------
_RATE_RE = re.compile(r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,24}?(?:逾期|迟延|延迟)(?:付款|支付|交货|履行|完成|交付)?[^。；\n]{0,22}?(?:每日|按日|日|每天)[^。；\n]{0,10}?(?:按|为|计|支付|承担)?[^。；\n]{0,10}?(\d+(?:\.\d+)?)\s*(‰|[%％]|千分之)")


def check_overdue_rates(ctx: Ctx) -> None:
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            text = block.text
            for m in _RATE_RE.finditer(text):
                num = float(m.group(2)) if m.group(2) else float(m.group(3))
                unit = m.group(2) if m.group(2) in ("‰", "%", "％") else m.group(3)
                daily_pct = num * 0.1 if unit == "‰" else (num if unit in ("%", "％") else num * 0.1)
                annual = daily_pct * 365
                if annual <= 24:
                    continue
                actor_side = label_side(m.group("actor")) if m.group("actor") else None
                rule = Rule(id="R-OVERDUE-HIGH", category="违约责任", title="逾期违约金折年化过高", level="P1",
                            pattern="", direction="self", explanation="", suggestion="", negotiation="")
                quote = sentence_quote(text, m.start(), m.end())
                reason = ctx.gate(rule, actor_side, m.group("actor") or "", clause, quote)
                if reason:
                    ctx.discard("R-OVERDUE-HIGH", "逾期违约金折年化过高", clause, quote, reason)
                    continue
                level = "P0" if annual > 36 else "P1"
                ctx.add(
                    rule_id="R-OVERDUE-HIGH", level=level, category="违约责任", title="我方逾期违约金折年化 %.1f%%，高于常见司法保护上限" % annual,
                    explanation="条款约定每日 %s%s，折合年化约 %.1f%%。司法实践对违约金过分高于损失的通常参照实际损失调减（商事逾期付款常见参考 LPR 的一定倍数），高额违约金会显著放大我方逾期成本。" % (("%g" % num), unit, annual),
                    suggestion="争取将日违约金降至 0.03%–0.05%（年化约 11%–18%），或约定“以实际损失为限，最高不超过合同总价的 ×%”；同时设置宽限期与不可归责于己方的顺延情形。",
                    clause=clause, block=block, quote=quote,
                    negotiation=NEGOTIATION_BY_LEVEL[level],
                    legal_basis="《中华人民共和国民法典》第五百八十五条（违约金过分高于损失可请求适当减少）；《最高人民法院关于审理买卖合同纠纷案件适用法律问题的解释》第十八条（逾期付款损失参照 LPR 计算）",
                    confidence="高",
                )


def check_deposit_prepay(ctx: Ctx) -> None:
    text_all = contract_text(ctx.parsed)
    total = ctx.checks.get("amounts", {}).get("total")
    # 定金/订金混用
    if "定金" in text_all and "订金" in text_all:
        for clause in ctx.parsed.clauses:
            for block in clause.blocks:
                if "订金" in block.text:
                    m = re.search(r"订金", block.text)
                    ctx.add(
                        rule_id="C-MIX-DEPOSIT", level="P2", category="价款与支付", title="“定金”与“订金”混用，法律性质不同",
                        explanation="合同中同时出现“定金”与“订金”。定金适用定金罚则（给付方违约不得请求返还，收受方违约应双倍返还），订金一般视为预付款不适用罚则；混用将导致适用何种规则产生争议。",
                        suggestion="统一用语并明确性质：若拟适用定金罚则，统一写“定金”并约定不超过主合同标的额的 20%；若仅为预付款，统一写“预付款/订金”并删除双倍返还表述。",
                        clause=clause, block=block, quote=sentence_quote(block.text, m.start(), m.end()),
                        negotiation=NEGOTIATION_BY_LEVEL["P2"],
                        legal_basis="《中华人民共和国民法典》第五百八十六条、第五百八十七条（定金合同；定金不得超过主合同标的额的百分之二十，超过部分不产生定金效力）",
                        confidence="高",
                    )
                    break
            else:
                continue
            break
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            text = block.text
            # 定金比例
            for m in re.finditer(r"定金[^。；\n]{0,14}?(\d+(?:\.\d+)?)\s*[%％]", text):
                pct = float(m.group(1))
                prefix = text[:m.start()]
                cut = max(prefix.rfind("。"), prefix.rfind("；"), prefix.rfind("\n"))
                sent = text[cut + 1:]
                payer_side = None
                payer_label = ""
                hm = list(LABEL_RE.finditer(sent))
                if hm:
                    payer_label = hm[-1].group(0)
                    # only treat as payer if payment verb follows the label near 定金
                    payer_side = label_side(payer_label)
                if ctx.neutral or payer_side == ctx.our_side:
                    if pct > 20:
                        ctx.add(
                            rule_id="R-DEPOSIT-CAP", level="P0", category="价款与支付", title="我方支付定金比例 %.4g%%，超过 20% 法定上限" % pct,
                            explanation="《民法典》规定定金数额不得超过主合同标的额的 20%，超过部分不产生定金效力。约定 %.4g%% 时，超出 20%% 的部分按预付款处理，若我方违约无法援引定金罚则预期，且资金被长期占用；若对方违约，双倍返还仅以 20%% 为限。" % pct,
                            suggestion="将定金比例降至不超过合同总价的 20%；超出部分改为预付款/首付款并明确可退；核实定金已实际交付（定金合同自实际交付定金时成立），并约定对方违约时的双倍返还责任。",
                            clause=clause, block=block, quote=sentence_quote(text, m.start(), m.end()),
                            negotiation=NEGOTIATION_BY_LEVEL["P0"],
                            legal_basis="《中华人民共和国民法典》第五百八十六条、第五百八十七条",
                            confidence="高",
                        )
                elif payer_side is not None and payer_side != ctx.our_side:
                    ctx.discard("R-DEPOSIT-CAP", "对方支付定金比例超过 20%", clause, sentence_quote(text, m.start(), m.end()), "定金由对方支付，对我方有利/中性")
            # 预付款比例
            for m in re.finditer(r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,14}?(?:预付|首付|先付)[^。；\n]{0,12}?(\d+(?:\.\d+)?)\s*[%％]", text):
                pct = float(m.group(2))
                actor_side = label_side(m.group("actor"))
                quote = sentence_quote(text, m.start(), m.end())
                if pct <= 30:
                    continue
                if actor_side == ctx.our_side or ctx.neutral:
                    ctx.add(
                        rule_id="R-PREPAY-30", level="P1", category="价款与支付", title="我方预付款比例 %.4g%%，超过 30%% 常见风险阈值" % pct,
                        explanation="我方需在收到货物/服务前支付 %.4g%% 款项，若对方履约能力不足、延迟交付或项目烂尾，资金回收与追偿难度较大，且缺乏履约担保。" % pct,
                        suggestion="将预付比例降至 30% 以内，或要求对方提供同等金额的履约保函/担保；约定预付款专款专用、按里程碑抵扣、逾期交付的退款及违约责任；核对收款账户与合同主体一致。",
                        clause=clause, block=block, quote=quote,
                        negotiation=NEGOTIATION_BY_LEVEL["P1"],
                        legal_basis="《中华人民共和国民法典》第五百零九条（全面履行）、第五百二十七条（不安抗辩权）、第五百六十三条（法定解除）",
                        confidence="中",
                    )
                elif actor_side is not None:
                    ctx.discard("R-PREPAY-30", "预付款比例偏高", clause, quote, "预付款由对方支付，我方提前收款，属有利条款")


def check_penalty_balance(ctx: Ctx) -> None:
    if ctx.neutral or ctx.our_side is None:
        return
    our: List[Tuple[float, Clause, Block, re.Match]] = []
    other: List[Tuple[float, Clause, Block, re.Match]] = []
    pat = re.compile(r"(?P<actor>" + LABEL_ALT + r")[^。；\n]{0,24}?(?:违约金|违约责任)[^。；\n]{0,18}?(?:按|为|达|支付|计|承担|处以)[^。；\n]{0,12}?(\d+(?:\.\d+)?)\s*[%％]")
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            for m in pat.finditer(block.text):
                side = label_side(m.group("actor"))
                pct = float(m.group(2))
                if side == ctx.our_side:
                    our.append((pct, clause, block, m))
                elif side == ctx.other_side():
                    other.append((pct, clause, block, m))
    if our and other:
        our_max = max(x[0] for x in our)
        other_max = max(x[0] for x in other)
        pct, clause, block, m = max(our, key=lambda x: x[0])
        quote = sentence_quote(block.text, m.start(), m.end())
        if our_max >= 10 and our_max >= other_max * 2:
            ctx.add(
                rule_id="R-PENALTY-UNBALANCED", level="P1", category="违约责任", title="双方违约金明显不对等（我方 %.4g%% vs 对方 %.4g%%）" % (our_max, other_max),
                explanation="我方违约金比例最高 %.4g%%，对方仅 %.4g%%，相差超过两倍。责任配置失衡时，我方在履约波动中承担主要风险，而对方违约成本偏低，难以形成对等约束。" % (our_max, other_max),
                suggestion="争取将双方违约金调整至同一水平（如均为合同总价的 10%–20%）；如对方拒绝，可要求提高对方逾期交付/质量违约的违约金，或增加我方单方解除权与赔偿上限。",
                clause=clause, block=block, quote=quote,
                negotiation=NEGOTIATION_BY_LEVEL["P1"],
                legal_basis="《中华人民共和国民法典》第六条（公平原则）、第五百八十五条（违约金调整）",
                confidence="中",
            )
        elif other_max >= 10 and other_max >= our_max * 2:
            ctx.discard("R-PENALTY-UNBALANCED", "双方违约金明显不对等", clause, quote, "对方违约金明显高于我方，该条款对我方有利")
    # 单方仅约定我方违约金 / 仅对方有违约责任救济（粗略）
    if our and not other:
        all_text = contract_text(ctx.parsed)
        if not re.search(r"(?:对方|对方应|违约方|守约方有权|赔偿损失|赔偿守约方)", all_text):
            pct, clause, block, m = max(our, key=lambda x: x[0])
            ctx.add(
                rule_id="R-PENALTY-ONEWAY", level="P1", category="违约责任", title="仅约定我方违约金，未见对方违约的对应责任",
                explanation="全文未见对方违约的违约金或明确赔偿责任约定，而仅对我方设置违约金。对方延迟交付、质量不合格或泄露信息时，我方只能主张法定损失赔偿，举证难度与成本更高。",
                suggestion="为对方主要义务（交付/验收/质量/保密）对应设置违约责任与违约金；至少明确“对方违约应赔偿我方因此遭受的全部损失，包括替代采购差价、律师费与诉讼/仲裁费用”。",
                clause=clause, block=block, quote=sentence_quote(block.text, m.start(), m.end()),
                negotiation=NEGOTIATION_BY_LEVEL["P1"],
                legal_basis="《中华人民共和国民法典》第五百七十七条、第五百八十四条（违约责任与损失赔偿范围）",
                confidence="中",
            )


def check_auto_renew(ctx: Ctx) -> None:
    pat = re.compile(r"自动续约|自动续期|自动续签|自动顺延|自动延长")
    seen_clauses = set()
    for clause in ctx.parsed.clauses:
        clause_text = clause.text
        m = pat.search(clause_text)
        if not m:
            continue
        # locate block containing keyword
        blk = next((b for b in clause.blocks if pat.search(b.text)), clause.blocks[0])
        bm = pat.search(blk.text)
        quote = sentence_quote(blk.text, bm.start(), bm.end()) if bm else blk.text[:120]
        has_optout = bool(re.search(r"提前[^。；]{0,12}?(?:书面)?通知|不再续约|不再续签|不续约|不续签|提出异议|书面提出不再", clause_text))
        if not has_optout:
            ctx.add(
                rule_id="C-AUTO-RENEW", level="P0", category="期限/日期", title="自动续约/续期且未约定退出通知机制",
                explanation="条款约定合同自动续约/顺延，但未约定提前通知不续约的权利与期限，也未限制续约次数。合同可能在双方未重新议价的情况下持续延长，我方失去重新谈判价格、服务范围与退出安排的机会。",
                suggestion="明确续约需双方书面确认，或约定“任一方可在期满前不少于 30 日书面通知不再续约”；限制自动续约次数与累计期限；续约后的价格调整机制、履约条件及提前解除权一并约定。",
                clause=clause, block=blk, quote=quote,
                negotiation=NEGOTIATION_BY_LEVEL["P0"],
                legal_basis="《中华人民共和国民法典》第五百一十条（约定不明的补充）、第七百零五条（租赁期限上限）、第五百六十二条（约定解除）",
                confidence="高",
            )
        else:
            ctx.add(
                rule_id="C-AUTO-RENEW", level="P2", category="期限/日期", title="自动续约/续期条款，请核对续约次数与通知方式",
                explanation="条款约定自动续约/顺延并设置了提前通知退出机制，风险相对可控；但仍需核对续约次数是否有限制、通知方式是否有效、续约后的价格与条件是否明确。",
                suggestion="核对续约次数上限与通知期限；建议将通知方式与送达条款衔接并保留送达证据；明确续约期间的价格调整与服务范围。",
                clause=clause, block=blk, quote=quote,
                negotiation=NEGOTIATION_BY_LEVEL["P2"],
                legal_basis="《中华人民共和国民法典》第五百一十条、第五百六十二条",
                confidence="中",
            )


def check_dispute_resolution(ctx: Ctx) -> None:
    # 仲裁与诉讼并存
    for clause in ctx.parsed.clauses:
        ct = clause.text
        if "仲裁" not in ct:
            continue
        if not re.search(r"人民法院|诉讼|起诉", ct):
            continue
        if re.search(r"仲裁(?:裁决)?(?:后|不成|不服)[^。；]{0,12}?(?:诉讼|起诉|人民法院)", ct):
            continue
        blk = next((b for b in clause.blocks if "仲裁" in b.text or re.search(r"人民法院|诉讼|起诉", b.text)), clause.blocks[0])
        bm = re.search(r"仲裁|人民法院|诉讼|起诉", blk.text)
        s, e = (bm.start(), bm.end()) if bm else (0, min(10, len(blk.text)))
        ctx.add(
            rule_id="C-15", level="P1", category="争议解决", title="仲裁与诉讼并存，争议解决方式冲突",
            explanation="同一争议解决条款中同时出现“仲裁”与“人民法院/诉讼/起诉”表述。仲裁协议与诉讼管辖只能择一有效，并存约定可能导致仲裁协议无效或管辖异议，延误争议解决并增加费用。",
            suggestion="二选一并删除另一项：选择仲裁的，写明具体仲裁委员会、仲裁地、仲裁语言与仲裁员人数；选择诉讼的，明确有管辖权的人民法院。同步检查合同其他条款（如附件、补充协议）中的争议解决表述是否一致。",
            clause=clause, block=blk, quote=sentence_quote(blk.text, s, e),
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国仲裁法》第五条、第十六条、第十八条；《最高人民法院关于适用〈中华人民共和国仲裁法〉若干问题的解释》第七条（约定争议可向仲裁机构申请仲裁也可向人民法院起诉的，仲裁协议无效）",
            confidence="高",
        )
    # 签订地管辖但未写明签订地
    all_text = contract_text(ctx.parsed)
    sign_place_filled = False
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            if re.search(r"(?:合同)?签订地(?:点)?\s*[：:为]\s*([^\s，。；、]{2,})", block.text) or re.search(r"签订(?:于|地在)\s*([^\s，。；、]{2,})", block.text):
                sign_place_filled = True
    for clause in ctx.parsed.clauses:
        if "仲裁" in clause.text and "签订地" in clause.text:
            continue  # 仲裁地另论
        if not re.search(r"签订地|签署地", clause.text):
            continue
        if not re.search(r"人民法院|管辖|仲裁", clause.text):
            continue
        if sign_place_filled:
            continue
        blk = next((b for b in clause.blocks if re.search(r"签订地|签署地", b.text)), clause.blocks[0])
        bm = re.search(r"签订地|签署地", blk.text)
        s, e = (bm.start(), bm.end()) if bm else (0, min(10, len(blk.text)))
        ctx.add(
            rule_id="C-26", level="P1", category="争议解决", title="约定以合同签订地/签署地确定管辖，但未写明签订地",
            explanation="争议解决条款以“合同签订地/签署地人民法院”确定管辖，但全文首部、落款、签署栏均未写明具体签订地（城市/区县）。签订地无法确定时，该管辖约定可能无法执行，最终回落至法定管辖（通常为被告住所地或合同履行地），我方可能被拖至异地应诉。",
            suggestion="二选一处理：①在争议解决条款中直接写明具体管辖法院所在地（如“由甲方所在地有管辖权的人民法院管辖”）；②在合同首部或落款明确填写合同签订地（具体到市/区县），并确保与管辖条款表述一致。",
            clause=clause, block=blk, quote=sentence_quote(blk.text, s, e),
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国民事诉讼法》第三十五条（协议管辖）；《中华人民共和国民法典》第四百九十三条（合同成立地点）",
            confidence="高",
        )


def check_invoice(ctx: Ctx) -> None:
    all_text = contract_text(ctx.parsed)
    payer_labels = {ctx.our_label} if not ctx.neutral else set()
    if ctx.our_side == "A":
        payer_labels |= {"甲方", "买方", "委托方", "采购方"}
    elif ctx.our_side == "B":
        payer_labels |= {"乙方", "买方", "委托方", "采购方"}
    # who pays: infer from payment clauses mentioning our label + 付款/支付
    our_pays = False
    for clause in ctx.parsed.clauses:
        for block in clause.blocks:
            if re.search(r"付款|支付|预付|结算", block.text) and re.search(r"(?:" + "|".join(sorted(payer_labels, key=len, reverse=True)) + r")[^。；\n]{0,20}?(?:应向|应当|需|须|负责|将|按)?[^。；\n]{0,10}?(?:付款|支付|预付|结算)", block.text):
                our_pays = True
    if not our_pays and not ctx.neutral:
        # fallback: if our label is a payer-type label and contract has payment clause
        if ctx.our_label in ("买方", "委托方", "采购方", "甲方", "乙方"):
            pass
    if ctx.neutral or not our_pays:
        ctx.checks["invoice"] = {"our_pays": our_pays, "checked": False}
        return
    has_invoice = "发票" in all_text
    if not has_invoice:
        first_block = next((b for c in ctx.parsed.clauses for b in c.blocks if len(b.text) > 12 and re.search(r"付款|支付|预付|结算", b.text) and not _ARTICLE_RE.match(b.text)), None)
        if first_block is None:
            first_block = next((b for c in ctx.parsed.clauses for b in c.blocks if _PAY_WORDS_RE.search(b.text)), None)
        clause = next((c for c in ctx.parsed.clauses if first_block in c.blocks), None)
        ctx.add(
            rule_id="B-9", level="P1", category="价款与支付", title="我方为付款方，但全文未约定对方开票义务",
            explanation="我方作为付款方，合同未约定对方开具发票的义务、发票类型、税率与开票时间。付款后可能无法及时取得合规发票用于进项抵扣或成本入账，追索发票也缺乏合同依据。",
            suggestion="增加开票条款：对方应在收款前/收款同时开具税率为 ×% 的增值税专用发票（或普通发票），列明开票信息；约定延迟开票的违约责任及因发票不合规造成的进项税/税前扣除损失由对方承担。",
            clause=clause, block=first_block, quote=(first_block.text[:150] if first_block else ""),
            negotiation=NEGOTIATION_BY_LEVEL["P1"],
            legal_basis="《中华人民共和国发票管理办法》第十九条、第二十条；《中华人民共和国民法典》第五百零九条（全面履行）",
            confidence="中",
        )
    elif not re.search(r"含税|不含税|税率|增值税|增值税专用发票|增值税普通发票|普票|专票", all_text):
        first_block = next((b for c in ctx.parsed.clauses for b in c.blocks if "发票" in b.text), None)
        clause = next((c for c in ctx.parsed.clauses if first_block in c.blocks), None)
        bm = re.search(r"发票", first_block.text) if first_block else None
        ctx.add(
            rule_id="C-TAX", level="P2", category="价款与支付", title="未明确价款是否含税、税率及发票类型",
            explanation="合同虽提及发票，但未明确价款为含税价还是不含税价、适用税率及发票类型（专票/普票）。交易后若税率调整或对方开具普票，我方进项抵扣与成本可能超出预期。",
            suggestion="在价款条款中写明“合同总价为含税价/不含税价，增值税税率 ×%，对方应开具增值税专用发票”；税率调整时价款是否调整一并约定。",
            clause=clause, block=first_block, quote=sentence_quote(first_block.text, bm.start(), bm.end()) if bm else (first_block.text[:120] if first_block else ""),
            negotiation=NEGOTIATION_BY_LEVEL["P2"],
            legal_basis="《中华人民共和国民法典》第五百一十条、第五百一十一条；《中华人民共和国增值税暂行条例》",
            confidence="中",
        )
    ctx.checks["invoice"] = {"our_pays": our_pays, "checked": True, "has_invoice": has_invoice}


# ---------------------------------------------------------------------------
# 审查主流程
# ---------------------------------------------------------------------------
def _normalize_extra(ctx: Ctx, extra: Any) -> int:
    items = extra.get("findings") if isinstance(extra, dict) else extra
    if not isinstance(items, list):
        raise ValueError("--extra 需为发现项数组，或包含 findings 数组的对象")
    n = 0
    now = ctx.today
    for it in items:
        if not isinstance(it, dict):
            continue
        level = str(it.get("level") or it.get("risk_level") or "P1").upper().replace("P", "P")
        level = {"HIGH": "P0", "MEDIUM": "P1", "LOW": "P2", "高": "P0", "中": "P1", "低": "P2", "P0": "P0", "P1": "P1", "P2": "P2"}.get(level, "P1")
        quote = str(it.get("quote") or it.get("original_excerpt") or "")
        clause_id = it.get("clause_id")
        clause = next((c for c in ctx.parsed.clauses if c.cid == clause_id), None) if clause_id else None
        pos = it.get("clause_position") or (clause.heading if clause else "全文")
        if clause is None and pos and pos != "全文":
            # try match by heading / article number in position
            for c in ctx.parsed.clauses:
                if pos in c.heading or c.heading in pos:
                    clause = c
                    break
            if clause is None:
                am = re.search(r"第\s*[" + _CN_NUM + r"\d]+\s*条", pos)
                if am:
                    num = cn_to_int(am.group(0).replace("第", "").replace("条", "").strip())
                    clause = next((c for c in ctx.parsed.clauses if c.article_num == num), None)
        pid = it.get("paragraph_id") or it.get("pid")
        block = None
        if clause is not None:
            if pid and any(b.pid == pid for b in clause.blocks):
                block = block_of_clause(clause, pid)
            if block is None and quote:
                for b in clause.blocks:
                    if quote in b.text or (len(quote) >= 6 and quote[:12] in b.text):
                        block = b
                        break
        if block is None and quote:
            for c in ctx.parsed.clauses:
                for b in c.blocks:
                    if quote in b.text:
                        clause, block = c, b
                        break
                if block is not None:
                    break
        if block is None and clause is not None and clause.blocks:
            block = clause.blocks[0]
        if block is not None and not pid:
            pid = block.pid
        ctx.add(
            rule_id=str(it.get("rule_id") or "ANALYST"), level=level,
            category=str(it.get("category") or "综合审查"),
            title=str(it.get("title") or it.get("risk_title") or "审查人补充意见"),
            explanation=str(it.get("explanation") or it.get("risk_analysis") or it.get("risk_message") or ""),
            suggestion=str(it.get("suggestion") or it.get("revision_suggestion") or ""),
            clause=clause, block=block, quote=quote or (block.text[:150] if block else ""),
            negotiation=it.get("negotiation") or NEGOTIATION_BY_LEVEL[level],
            legal_basis=str(it.get("legal_basis") or ""),
            confidence=str(it.get("confidence") or "中"),
            source="analyst",
            paragraph_id=pid,
            clause_position=pos,
            revised_text=str(it.get("revised_text") or it.get("revised_text_example") or ""),
        )
        n += 1
    return n


def review(parsed: ParsedDoc, party: str, today: _dt.date, extra: Optional[Any] = None, title: Optional[str] = None) -> Dict[str, Any]:
    ctx = Ctx(parsed, party, today, title)
    # 先做结构/事实核验，供后续规则引用（金额总价、日期等）
    check_amounts(ctx)
    check_dates(ctx)
    check_cross_refs(ctx)
    check_subjects(ctx)
    check_completeness(ctx)
    check_vacancy(ctx)
    check_overdue_rates(ctx)
    check_deposit_prepay(ctx)
    check_penalty_balance(ctx)
    check_auto_renew(ctx)
    check_dispute_resolution(ctx)
    check_invoice(ctx)
    run_rule_scan(ctx)
    analyst_count = _normalize_extra(ctx, extra) if extra is not None else 0
    # sort: level then clause order then discovery order
    clause_order = {c.cid: i for i, c in enumerate(parsed.clauses)}
    ctx.findings.sort(key=lambda f: (LEVEL_ORDER.get(f["level"], 9), clause_order.get(f.get("clause_id") or "", 999), f["rule_id"]))
    for i, f in enumerate(ctx.findings, start=1):
        f["id"] = "F%03d" % i
    counts = {"P0": 0, "P1": 0, "P2": 0}
    by_category: Dict[str, int] = {}
    for f in ctx.findings:
        counts[f["level"]] = counts.get(f["level"], 0) + 1
        by_category[f["category"]] = by_category.get(f["category"], 0) + 1
    result = {
        "meta": {
            "engine_version": ENGINE_VERSION,
            "title": ctx.title,
            "source": parsed.source,
            "format": parsed.fmt,
            "reviewed_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "today": today.isoformat(),
            "party": ctx.our_label,
            "party_side": ctx.our_side or "neutral",
            "stance_basis": "用户指定" if party not in ("甲方",) else "默认按甲方立场（如实际为乙方或对方，请用 --party 重新审查）",
            "analyst_findings": analyst_count,
            "disclaimer": "本报告为合同审查初筛与修改建议，不构成正式法律意见；重大交易、跨境或涉特殊监管行业请由执业律师复核。",
        },
        "clauses": [
            {"id": c.cid, "heading": c.heading, "title": c.title, "article_num": c.article_num,
             "paragraph_ids": [b.pid for b in c.blocks], "text": c.text, "chars": len(c.text)}
            for c in parsed.clauses
        ],
        "summary": {
            "total": len(ctx.findings),
            "counts": counts,
            "by_category": by_category,
            "gate_discarded": len(ctx.gate_discarded),
            "different_from_default_party": party != "甲方",
        },
        "checks": ctx.checks,
        "gate_discarded": ctx.gate_discarded,
        "findings": ctx.findings,
    }
    return result


# ---------------------------------------------------------------------------
# Markdown 报告
# ---------------------------------------------------------------------------
def _md_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def render_markdown(result: Dict[str, Any]) -> str:
    meta = result["meta"]
    summary = result["summary"]
    checks = result["checks"]
    findings = result["findings"]
    counts = summary["counts"]
    L: List[str] = []
    L.append("# 合同审查报告")
    L.append("")
    L.append("> 本报告由条款解析、确定性规则核验与审查人语义复核合并生成，用于交易谈判与修改沟通，不构成正式法律意见；重大交易、跨境或涉特殊监管行业请由执业律师复核。")
    L.append("")
    L.append("## 一、审查概况")
    L.append("")
    L.append("| 项目 | 内容 |")
    L.append("| --- | --- |")
    L.append("| 合同名称 | %s |" % _md_cell(meta["title"]))
    L.append("| 源文件 | %s |" % _md_cell(str(meta["source"]).replace("\\", "/")))
    L.append("| 文件格式 | %s |" % meta["format"])
    L.append("| 审查日期 | %s |" % meta["today"])
    L.append("| 我方立场 | %s（%s） |" % (meta["party"], meta["stance_basis"]))
    L.append("| 条款/段落 | %d 条 / %d 个文本块 |" % (len(result["clauses"]), sum(len(c["paragraph_ids"]) for c in result["clauses"])))
    L.append("| 规则引擎 | v%s（确定性核验 + 方向敏感规则 + 立场闸门） |" % meta["engine_version"])
    L.append("")
    L.append("## 二、结论与风险矩阵")
    L.append("")
    total = summary["total"]
    p0, p1, p2 = counts.get("P0", 0), counts.get("P1", 0), counts.get("P2", 0)
    if p0:
        conclusion = "存在 %d 项高风险（P0）问题，**不建议按现状签署**；须先完成底线条款修改，并就核心商业条件达成书面一致。" % p0
    elif p1:
        conclusion = "未发现必须否决签署的 P0 问题，但存在 %d 项中风险（P1）条款，建议在签署前完成修改或取得对等安排。" % p1
    elif p2:
        conclusion = "未发现 P0/P1 级实质风险，存在 %d 项低风险（P2）完善事项，可在定稿时一并处理。" % p2
    else:
        conclusion = "规则引擎未命中风险项；仍建议审查人完成语义复核（交易实质、附件、授权与行业合规）。"
    L.append("**初步结论**：%s" % conclusion)
    L.append("")
    L.append("| 等级 | 数量 | 含义 | 谈判定位 |")
    L.append("| --- | --- | --- | --- |")
    L.append("| P0 高风险 | %d | 违法/可能无效、重大敞口、核心条款缺失或自相矛盾 | 底线条款：签署前必须修改 |" % p0)
    L.append("| P1 中风险 | %d | 明显不利或约定不完整、可谈判 | 核心商业条件：优先争取，可作交换 |" % p1)
    L.append("| P2 低风险 | %d | 规范性、表述或辅助性缺失 | 完善性条款：可接受或作让步筹码 |" % p2)
    L.append("")
    L.append("共识别 %d 项风险：P0 %d 项 / P1 %d 项 / P2 %d 项；因条款对我方有利或中性而被立场闸门过滤 %d 项（见第五节）；审查人补充 %d 项。" % (total, p0, p1, p2, summary["gate_discarded"], meta.get("analyst_findings", 0)))
    L.append("")
    if p0 or p1:
        L.append("### 签署前必办事项（按优先级）")
        L.append("")
        for f in findings:
            if f["level"] in ("P0", "P1"):
                L.append("- **%s %s**（%s，%s）：%s" % (f["level"], f["title"], f["category"], f["clause_position"], _first_sentence(f["suggestion"])))
        L.append("")
        L.append("### 谈判策略建议")
        L.append("")
        L.append("- **先锁定底线**：P0 项（特别是金额/期限矛盾、违约金畸高、无限责任、核心成果权属）不与商业条款捆绑交换；对手方以“行业惯例”“标准模板”拒绝时，要求其书面说明依据并要求对等安排。")
        L.append("- **交换筹码**：付款节奏、验收配合、宣传/案例授权、非核心交付时间等可作为 P1 项的交换；每一次让步均应换取等值回报，并记录在修订稿或会议纪要中。")
        L.append("- **书面留痕**：所有修改以书面补充协议/修订稿确认；邮件、微信沟通不能替代书面变更；对方法务审批周期应计入签署计划。")
        L.append("- **不做无依据让步**：对“我方有利/中性”的条款（第五节）不要主动提出修改；如对方要求对等，再作为谈判筹码评估。")
        L.append("")
    L.append("## 三、审查意见明细（按严重度 P0 → P1 → P2）")
    L.append("")
    if not findings:
        L.append("_未发现规则命中的风险项。请结合审查范围与边界完成语义复核。_")
        L.append("")
    for f in findings:
        L.append("### %s [%s] %s" % (f["id"], f["level"], f["title"]))
        L.append("")
        L.append("- **风险类别**：%s ｜ **规则/来源**：%s ｜ **命中方式**：%s ｜ **置信度**：%s" % (f["category"], f["rule_id"], "规则引擎" if f["source"] == "deterministic" else "审查人补充", f["confidence"]))
        loc = f["clause_position"] or "全文"
        if f.get("paragraph_id"):
            loc += "（段落 %s）" % f["paragraph_id"]
        L.append("- **条款位置**：%s" % loc)
        if f.get("quote"):
            L.append("- **原文引用**：")
            L.append("")
            L.append("  > %s" % f["quote"].replace("\n", " ").strip())
            L.append("")
        L.append("- **风险分析**：%s" % f["explanation"])
        L.append("- **修改建议**：%s" % f["suggestion"])
        if f.get("revised_text"):
            L.append("- **建议修改文本（示例）**：%s" % f["revised_text"])
        L.append("- **谈判优先级**：%s" % f["negotiation"])
        if f.get("legal_basis"):
            L.append("- **法律依据**：%s" % f["legal_basis"])
        L.append("")
    L.append("## 四、确定性事实与结构核验")
    L.append("")
    L.append("### 4.1 金额与支付")
    am = checks.get("amounts", {})
    L.append("- 合同总价：%s" % (_fmt_money(am["total"]) + " 元" if am.get("total") is not None else "未自动识别（请人工核对）"))
    L.append("- 大写金额折算：%s" % (_fmt_money(am["total_upper"]) + " 元（取自大写）" if am.get("total_upper") is not None else "—"))
    pcts = am.get("percentages") or []
    L.append("- 付款条款识别：%d 个付款相关文本块；识别比例：%s%s" % (am.get("payment_blocks", 0), "、".join("%.4g%%" % p for p in pcts) if pcts else "无", ("；合计 %.4g%%" % am["percent_sum"]) if am.get("percent_sum") is not None and pcts else ""))
    L.append("- 核验结论：见 A-1/A-2/A-3/A-4 及第五节说明；金额识别为规则抽取，请以合同原文为准。")
    L.append("")
    L.append("### 4.2 日期与期限")
    dt = checks.get("dates", {})
    L.append("- 审查基准日：%s" % dt.get("today"))
    rs = dt.get("ranges") or []
    if rs:
        for r in rs:
            L.append("- 期限：%s 至 %s（%s / %s）" % (r["start"], r["end"], r["clause_position"], r["paragraph_id"]))
    else:
        L.append("- 未自动识别到完整的起止日期区间；请人工核对期限条款与签署日期。")
    L.append("")
    L.append("### 4.3 交叉引用核验")
    xr = checks.get("cross_refs", {})
    if xr.get("available"):
        L.append("- 已识别条款编号：%s；共提取“第X条”引用 %d 处，有效 %d 处，编号不存在 %d 处。" % ("、".join("第%d条" % n for n in xr.get("existing_articles", [])), xr.get("total", 0), xr.get("valid", 0), xr.get("invalid", 0)))
        L.append("- 说明：仅核验编号存在性；引用内容是否与被引条款主题匹配，需审查人逐条语义复核。")
    else:
        L.append("- 未检测到“第X条”式条款编号，跳过交叉引用核验（如合同使用其他编号体系请人工核对）。")
    L.append("")
    L.append("### 4.4 主体信息")
    parties = checks.get("parties") or {}
    if parties:
        for role, name in parties.items():
            L.append("- %s：%s" % (role, name))
    else:
        L.append("- 未自动提取到主体名称，请人工核对首部与落款。")
    L.append("")
    L.append("### 4.5 必备条款存在性检查")
    L.append("")
    L.append("| 条款类型 | 是否存在 | 缺失时等级 | 备注 |")
    L.append("| --- | --- | --- | --- |")
    for it in checks.get("completeness", []):
        status = it["status"]
        note = "自动关键词检测，需人工确认实质内容是否完备" if status == "有" else ("未触发（不适用）" if status == "不适用" else "见对应意见")
        L.append("| %s | %s | %s | %s |" % (it["name"], status, it["level_if_missing"] if status == "缺" else "-", note))
    L.append("")
    vac = checks.get("vacancy", {})
    L.append("### 4.6 空白/占位符")
    L.append("- 检测到 %d 处待填写或占位内容%s" % (vac.get("count", 0), "（明细见 C-19 或 JSON checks.vacancy）" if vac.get("count") else ""))
    L.append("")
    L.append("## 五、立场闸门过滤清单（对我方有利/中性，未作为风险提示）")
    L.append("")
    gd = result.get("gate_discarded") or []
    if gd:
        L.append("| 规则 | 要点 | 位置 | 原文摘录 | 过滤理由 |")
        L.append("| --- | --- | --- | --- | --- |")
        for g in gd[:30]:
            L.append("| %s | %s | %s | %s | %s |" % (g["rule_id"], _md_cell(g["title"]), _md_cell(g["clause_position"]), _md_cell(g["quote"][:70]), _md_cell(g["reason"])))
        if len(gd) > 30:
            L.append("")
            L.append("（其余 %d 项见 JSON gate_discarded）" % (len(gd) - 30))
    else:
        L.append("_无。_")
    L.append("")
    L.append("## 六、审查范围、边界与人工复核提示")
    L.append("")
    L.append("- **自动化已覆盖**：金额大小写/分期合计/比例合计、期限起止与有效期、交叉引用编号、主体名称一致性、必备条款关键词存在性、空白占位符，以及约 30 条方向敏感规则（违约金、赔偿上限、单方解除/变更/转让/抵扣、验收视为合格、知识产权归属、保密、争议解决、数据合规等）。")
    L.append("- **必须由审查人复核（规则引擎无法判断）**：①交易实质与合同类型（穿透标题看资金、标的、权利流向）；②权利义务是否对等及对我方的实际商业影响；③违约情形与主要义务是否一一对应、是否存在隐性免责；④知识产权/数据条款与具体业务场景的匹配（如开源合规、职务成果、第三方素材）；⑤管辖便利性与仲裁机构/仲裁地可行性；⑥附件、报价单、SOW、SLA 与正文一致性；⑦签约主体授权、用印审批、行业资质与监管合规；⑧本合同是否已实际履行及履行证据。")
    L.append("- **程序提示**：本报告“已过滤的有利条款”不应主动向对方提出修改；如对方要求全面对等，应回到谈判策略逐项评估，避免将对我方有利条款作为交换筹码自动让出。")
    L.append("- **独立性与免责**：审查结果基于所提供的合同文本及审查日有效的法律法规，不构成对交易商业判断、税务、刑事或跨境合规的正式意见；正式签署前建议由执业律师复核最终稿。")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


def _first_sentence(text: str, limit: int = 70) -> str:
    text = (text or "").strip()
    m = re.search(r"[。；]", text)
    s = text[: m.start() + 1] if m else text
    return s if len(s) <= limit else s[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# Word 报告
# ---------------------------------------------------------------------------
def _set_run_font(run, size: float = 10.5, bold: bool = False, color=None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = bold
    run._element.get_or_add_rPr()
    rpr = run._element.rPr
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "宋体")
    if color:
        run.font.color.rgb = RGBColor(*color)


def write_docx_report(result: Dict[str, Any], output: Path) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Cm, RGBColor

    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2.2)
        section.bottom_margin = Cm(2.2)
        section.left_margin = Cm(2.4)
        section.right_margin = Cm(2.4)
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)

    def para(text: str = "", *, bold: bool = False, size: float = 10.5, color=None, align=None, after: float = 4):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.line_spacing = 1.25
        if align is not None:
            p.alignment = align
        run = p.add_run(text)
        _set_run_font(run, size=size, bold=bold, color=color)
        return p

    def heading(text: str, level: int = 1):
        p = doc.add_heading(level=level)
        run = p.add_run(text)
        _set_run_font(run, size=15 if level == 1 else 12.5, bold=True, color=(0x1F, 0x3A, 0x5F) if level <= 1 else (0x2E, 0x54, 0x7A))
        p.paragraph_format.space_before = Pt(10 if level == 1 else 8)
        p.paragraph_format.space_after = Pt(6)
        return p

    def kv_table(rows: List[Tuple[str, str]]) -> None:
        table = doc.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        for k, v in rows:
            cells = table.add_row().cells
            cells[0].width = Cm(4.0)
            cells[1].width = Cm(12.5)
            r0 = cells[0].paragraphs[0].add_run(k)
            _set_run_font(r0, size=10, bold=True)
            r1 = cells[1].paragraphs[0].add_run(v)
            _set_run_font(r1, size=10)

    meta = result["meta"]
    summary = result["summary"]
    checks = result["checks"]
    findings = result["findings"]
    counts = summary["counts"]

    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = t.add_run("合同审查报告")
    _set_run_font(tr, size=20, bold=True)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub.add_run(meta["title"])
    _set_run_font(sr, size=11, color=(0x55, 0x55, 0x55))
    para("本报告由条款解析、确定性规则核验与审查人语义复核合并生成，用于交易谈判与修改沟通，不构成正式法律意见；重大交易、跨境或涉特殊监管行业请由执业律师复核。", size=9, color=(0x66, 0x66, 0x66), after=8)

    heading("一、审查概况", 1)
    kv_table([
        ("合同名称", meta["title"]),
        ("源文件", str(meta["source"]).replace("\\", "/")),
        ("文件格式", str(meta["format"])),
        ("审查日期", str(meta["today"])),
        ("我方立场", "%s（%s）" % (meta["party"], meta["stance_basis"])),
        ("条款/段落", "%d 条 / %d 个文本块" % (len(result["clauses"]), sum(len(c["paragraph_ids"]) for c in result["clauses"]))),
        ("规则引擎", "v%s（确定性核验 + 方向敏感规则 + 立场闸门）" % meta["engine_version"]),
    ])
    heading("二、结论与风险矩阵", 1)
    p0, p1, p2 = counts.get("P0", 0), counts.get("P1", 0), counts.get("P2", 0)
    if p0:
        conclusion = "存在 %d 项高风险（P0）问题，不建议按现状签署；须先完成底线条款修改，并就核心商业条件达成书面一致。" % p0
    elif p1:
        conclusion = "未发现必须否决签署的 P0 问题，但存在 %d 项中风险（P1）条款，建议在签署前完成修改或取得对等安排。" % p1
    elif p2:
        conclusion = "未发现 P0/P1 级实质风险，存在 %d 项低风险（P2）完善事项，可在定稿时一并处理。" % p2
    else:
        conclusion = "规则引擎未命中风险项；仍建议审查人完成语义复核（交易实质、附件、授权与行业合规）。"
    para("初步结论：" + conclusion, bold=True)
    para("共识别 %d 项风险：P0 %d 项 / P1 %d 项 / P2 %d 项；因条款对我方有利或中性而被立场闸门过滤 %d 项；审查人补充 %d 项。" % (summary["total"], p0, p1, p2, summary["gate_discarded"], meta.get("analyst_findings", 0)), size=10)
    mt = doc.add_table(rows=1, cols=4)
    mt.style = "Table Grid"
    for i, h in enumerate(["等级", "数量", "含义", "谈判定位"]):
        r = mt.rows[0].cells[i].paragraphs[0].add_run(h)
        _set_run_font(r, size=10, bold=True)
    for lvl, desc, neg in [
        ("P0 高风险", "违法/可能无效、重大敞口、核心条款缺失或自相矛盾", "底线条款：签署前必须修改"),
        ("P1 中风险", "明显不利或约定不完整、可谈判", "核心商业条件：优先争取，可作交换"),
        ("P2 低风险", "规范性、表述或辅助性缺失", "完善性条款：可接受或作让步筹码"),
    ]:
        cells = mt.add_row().cells
        for i, val in enumerate([lvl, str(counts.get(lvl[:2], 0)), desc, neg]):
            r = cells[i].paragraphs[0].add_run(val)
            _set_run_font(r, size=9.5, bold=(i == 0))
    if p0 or p1:
        para("")
        para("签署前必办事项（按优先级）", bold=True, size=11)
        for f in findings:
            if f["level"] in ("P0", "P1"):
                para("• [%s] %s（%s，%s）：%s" % (f["level"], f["title"], f["category"], f["clause_position"], _first_sentence(f["suggestion"], 90)), size=9.5, after=2)
        para("")
        para("谈判策略建议", bold=True, size=11)
        for s in [
            "先锁定底线：P0 项（特别是金额/期限矛盾、违约金畸高、无限责任、核心成果权属）不与商业条款捆绑交换；对手方以“行业惯例”“标准模板”拒绝时，要求其书面说明依据并要求对等安排。",
            "交换筹码：付款节奏、验收配合、宣传/案例授权、非核心交付时间等可作为 P1 项的交换；每一次让步均应换取等值回报，并记录在修订稿或会议纪要中。",
            "书面留痕：所有修改以书面补充协议/修订稿确认；邮件、微信沟通不能替代书面变更；对方法务审批周期应计入签署计划。",
            "不做无依据让步：对我方有利/中性的条款（第五节）不要主动提出修改；如对方要求对等，再作为谈判筹码评估。",
        ]:
            para("• " + s, size=9.5, after=2)

    heading("三、审查意见明细（按严重度 P0 → P1 → P2）", 1)
    if not findings:
        para("未发现规则命中的风险项。请结合审查范围与边界完成语义复核。")
    for f in findings:
        level_color = {"P0": (0xB0, 0x1C, 0x1C), "P1": (0xB4, 0x6A, 0x00), "P2": (0x2B, 0x5C, 0x8A)}.get(f["level"], (0, 0, 0))
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(3)
        hr = hp.add_run("%s [%s] %s" % (f["id"], f["level"], f["title"]))
        _set_run_font(hr, size=11.5, bold=True, color=level_color)
        loc = f["clause_position"] or "全文"
        if f.get("paragraph_id"):
            loc += "（段落 %s）" % f["paragraph_id"]
        rows: List[Tuple[str, str]] = [
            ("风险类别 / 来源", "%s ｜ %s ｜ %s ｜ 置信度：%s" % (f["category"], f["rule_id"], "规则引擎" if f["source"] == "deterministic" else "审查人补充", f["confidence"])),
            ("条款位置", loc),
        ]
        if f.get("quote"):
            rows.append(("原文引用", f["quote"].replace("\n", " ").strip()))
        rows.append(("风险分析", f["explanation"]))
        rows.append(("修改建议", f["suggestion"]))
        if f.get("revised_text"):
            rows.append(("建议修改文本（示例）", f["revised_text"]))
        rows.append(("谈判优先级", f["negotiation"]))
        if f.get("legal_basis"):
            rows.append(("法律依据", f["legal_basis"]))
        table = doc.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        for k, v in rows:
            cells = table.add_row().cells
            cells[0].width = Cm(3.2)
            cells[1].width = Cm(13.3)
            r0 = cells[0].paragraphs[0].add_run(k)
            _set_run_font(r0, size=9, bold=True)
            r1 = cells[1].paragraphs[0].add_run(v)
            _set_run_font(r1, size=9.5)

    heading("四、确定性事实与结构核验", 1)
    am = checks.get("amounts", {})
    para("（一）金额与支付", bold=True, size=10.5)
    para("合同总价：%s；大写折算：%s；付款相关文本块 %d 个；识别比例：%s%s。" % (
        (_fmt_money(am["total"]) + " 元") if am.get("total") is not None else "未自动识别（请人工核对）",
        (_fmt_money(am["total_upper"]) + " 元") if am.get("total_upper") is not None else "—",
        am.get("payment_blocks", 0),
        "、".join("%.4g%%" % p for p in (am.get("percentages") or [])) or "无",
        ("；合计 %.4g%%" % am["percent_sum"]) if am.get("percent_sum") is not None and am.get("percentages") else "",
    ), size=9.5)
    para("（二）日期与期限", bold=True, size=10.5)
    para("审查基准日：%s。" % checks.get("dates", {}).get("today"), size=9.5)
    rs = checks.get("dates", {}).get("ranges") or []
    if rs:
        for r in rs:
            para("• %s 至 %s（%s / %s）" % (r["start"], r["end"], r["clause_position"], r["paragraph_id"]), size=9.5, after=1)
    else:
        para("• 未自动识别到完整的起止日期区间；请人工核对期限条款与签署日期。", size=9.5)
    para("（三）交叉引用核验", bold=True, size=10.5)
    xr = checks.get("cross_refs", {})
    if xr.get("available"):
        para("已识别条款编号：%s；共提取“第X条”引用 %d 处，有效 %d 处，编号不存在 %d 处。仅核验编号存在性，内容相关性需语义复核。" % ("、".join("第%d条" % n for n in xr.get("existing_articles", [])), xr.get("total", 0), xr.get("valid", 0), xr.get("invalid", 0)), size=9.5)
    else:
        para("未检测到“第X条”式条款编号，跳过交叉引用核验（如合同使用其他编号体系请人工核对）。", size=9.5)
    para("（四）主体信息", bold=True, size=10.5)
    parties = checks.get("parties") or {}
    if parties:
        for role, name in parties.items():
            para("• %s：%s" % (role, name), size=9.5, after=1)
    else:
        para("• 未自动提取到主体名称，请人工核对首部与落款。", size=9.5)
    para("（五）必备条款存在性检查", bold=True, size=10.5)
    ct = doc.add_table(rows=1, cols=4)
    ct.style = "Table Grid"
    for i, h in enumerate(["条款类型", "是否存在", "缺失时等级", "备注"]):
        r = ct.rows[0].cells[i].paragraphs[0].add_run(h)
        _set_run_font(r, size=9.5, bold=True)
    for it in checks.get("completeness", []):
        status = it["status"]
        note = "自动关键词检测，需人工确认实质内容" if status == "有" else ("未触发（不适用）" if status == "不适用" else "见对应意见")
        cells = ct.add_row().cells
        for i, val in enumerate([it["name"], status, it["level_if_missing"] if status == "缺" else "-", note]):
            r = cells[i].paragraphs[0].add_run(val)
            _set_run_font(r, size=9)
    para("")
    para("（六）空白/占位符：检测到 %d 处待填写或占位内容。" % checks.get("vacancy", {}).get("count", 0), size=9.5)

    heading("五、立场闸门过滤清单（对我方有利/中性，未作为风险提示）", 1)
    gd = result.get("gate_discarded") or []
    if gd:
        gt = doc.add_table(rows=1, cols=4)
        gt.style = "Table Grid"
        for i, h in enumerate(["规则 / 要点", "位置", "原文摘录", "过滤理由"]):
            r = gt.rows[0].cells[i].paragraphs[0].add_run(h)
            _set_run_font(r, size=9.5, bold=True)
        for g in gd[:30]:
            cells = gt.add_row().cells
            for i, val in enumerate(["%s %s" % (g["rule_id"], g["title"]), g["clause_position"], g["quote"][:80], g["reason"]]):
                r = cells[i].paragraphs[0].add_run(val)
                _set_run_font(r, size=8.5)
        if len(gd) > 30:
            para("（其余 %d 项见 JSON gate_discarded）" % (len(gd) - 30), size=9)
    else:
        para("无。")

    heading("六、审查范围、边界与人工复核提示", 1)
    for s in [
        "自动化已覆盖：金额大小写/分期合计/比例合计、期限起止与有效期、交叉引用编号、主体名称一致性、必备条款关键词存在性、空白占位符，以及方向敏感规则（违约金、赔偿上限、单方解除/变更/转让/抵扣、验收视为合格、知识产权归属、保密、争议解决、数据合规等）。",
        "必须由审查人复核（规则引擎无法判断）：①交易实质与合同类型（穿透标题看资金、标的、权利流向）；②权利义务是否对等及对我方的实际商业影响；③违约情形与主要义务是否一一对应、是否存在隐性免责；④知识产权/数据条款与具体业务场景的匹配（如开源合规、职务成果、第三方素材）；⑤管辖便利性与仲裁机构/仲裁地可行性；⑥附件、报价单、SOW、SLA 与正文一致性；⑦签约主体授权、用印审批、行业资质与监管合规；⑧本合同是否已实际履行及履行证据。",
        "程序提示：本报告“已过滤的有利条款”不应主动向对方提出修改；如对方要求全面对等，应回到谈判策略逐项评估，避免将对我方有利条款作为交换筹码自动让出。",
        "独立性与免责：审查结果基于所提供的合同文本及审查日有效的法律法规，不构成对交易商业判断、税务、刑事或跨境合规的正式意见；正式签署前建议由执业律师复核最终稿。",
    ]:
        para("• " + s, size=9.5, after=3)

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))


# ---------------------------------------------------------------------------
# 批注版 DOCX
# ---------------------------------------------------------------------------
def _resolve_anchor(pid: Optional[str], quote: str, parsed: ParsedDoc) -> Optional[str]:
    if not pid:
        # try unique quote match
        cands = [p for p, t in parsed.anchors.items() if quote and quote in t and not re.fullmatch(r"t\d+r\d+", p)]
        return cands[0] if len(cands) == 1 else None
    if pid in parsed.anchors and (not quote or quote in parsed.anchors[pid]):
        if not re.fullmatch(r"t\d+r\d+", pid):
            return pid
    if re.fullmatch(r"t\d+r\d+", pid or ""):
        for cpid, txt in parsed.anchors.items():
            if cpid.startswith(pid + "c") and quote and quote in txt:
                return cpid
    if quote:
        cands = [p for p, t in parsed.anchors.items() if quote in t and not re.fullmatch(r"t\d+r\d+", p)]
        if len(cands) == 1:
            return cands[0]
    if pid in parsed.anchors:
        return pid
    return None


def annotate_docx(source: Path, output: Path, result: Dict[str, Any], parsed: ParsedDoc) -> Tuple[int, int, str]:
    comments: List[CommentPayload] = []
    skipped = 0
    for f in result["findings"]:
        if f["level"] not in ("P0", "P1"):
            continue
        anchor = _resolve_anchor(f.get("paragraph_id"), f.get("quote") or "", parsed)
        if not anchor:
            skipped += 1
            continue
        body_lines = [
            "【风险等级】%s %s" % (f["level"], {"P0": "高风险", "P1": "中风险", "P2": "低风险"}.get(f["level"], "")),
            "【条款位置】%s" % (f["clause_position"] or "全文"),
            "【风险分析】%s" % f["explanation"],
            "【修改建议】%s" % f["suggestion"],
            "【谈判优先级】%s" % f["negotiation"],
        ]
        if f.get("legal_basis"):
            body_lines.append("【法律依据】%s" % f["legal_basis"])
        comments.append(CommentPayload(
            paragraph_id=anchor,
            excerpt=(f.get("quote") or "")[:120],
            body="\n".join(body_lines),
            author="合同审查助手",
            comment_title=f["title"],
        ))
    if not comments:
        return 0, skipped, "no_findings_to_annotate"
    res = export_docx_with_comments(source, output, comments)
    return res.applied_count, skipped + res.skipped_count, res.status


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_stem(name: str) -> str:
    base = Path(name).stem
    safe = "".join(ch if (ch.isalnum() or ch in "._-" or "\u4e00" <= ch <= "\u9fff") else "_" for ch in base)
    return safe.strip("_") or "contract"


def cmd_parse(args: argparse.Namespace) -> int:
    parsed = parse_input(Path(args.input))
    data = {
        "meta": {"source": parsed.source, "format": parsed.fmt, "title": parsed.title, "blocks": len(parsed.blocks), "clauses": len(parsed.clauses), "chars": parsed.body_chars},
        "clauses": [
            {"id": c.cid, "heading": c.heading, "title": c.title, "article_num": c.article_num,
             "paragraphs": [{"paragraph_id": b.pid, "text": b.text} for b in c.blocks], "text": c.text}
            for c in parsed.clauses
        ],
    }
    if args.output:
        _write_json(Path(args.output), data)
        print("已解析：%d 条 / %d 块 / %d 字符 -> %s" % (len(parsed.clauses), len(parsed.blocks), parsed.body_chars, args.output))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    parsed = parse_input(input_path)
    try:
        today = _dt.date.fromisoformat(args.today) if args.today else _dt.date.today()
    except ValueError:
        print("错误：--today 需为 YYYY-MM-DD 格式", file=sys.stderr)
        return 2
    extra = None
    if args.extra:
        ep = Path(args.extra)
        if not ep.is_file():
            print("错误：--extra 文件不存在: %s" % args.extra, file=sys.stderr)
            return 2
        try:
            extra = json.loads(ep.read_text(encoding="utf-8-sig"))
        except Exception as exc:
            print("错误：--extra 不是合法 JSON：%s" % exc, file=sys.stderr)
            return 2
    try:
        result = review(parsed, args.party, today, extra=extra, title=args.title)
    except ValueError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2
    stem = _safe_stem(args.name or parsed.title or input_path.name)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / (stem + "_findings.json")
    parse_path = out_dir / (stem + "_clauses.json")
    md_path = out_dir / (stem + "_审查报告.md")
    docx_path = out_dir / (stem + "_审查报告.docx")
    _write_json(json_path, result)
    _write_json(parse_path, {
        "meta": {"source": parsed.source, "format": parsed.fmt, "title": parsed.title},
        "anchors": parsed.anchors,
        "clauses": [{"id": c.cid, "heading": c.heading, "article_num": c.article_num, "paragraphs": [{"paragraph_id": b.pid, "text": b.text} for b in c.blocks]} for c in parsed.clauses],
    })
    md = render_markdown(result)
    md_path.write_text(md, encoding="utf-8")
    lines: List[str] = []
    counts = result["summary"]["counts"]
    lines.append("合同审查完成：%s" % result["meta"]["title"])
    lines.append("立场：%s；识别 %d 项（P0 %d / P1 %d / P2 %d）；立场闸门过滤 %d 项；审查人补充 %d 项。" % (
        result["meta"]["party"], result["summary"]["total"], counts.get("P0", 0), counts.get("P1", 0), counts.get("P2", 0),
        result["summary"]["gate_discarded"], result["meta"]["analyst_findings"]))
    if counts.get("P0", 0):
        lines.append("必须优先处理：" + "；".join("%s %s" % (f["id"], f["title"]) for f in result["findings"] if f["level"] == "P0")[:300])
    if not args.no_docx_report:
        try:
            write_docx_report(result, docx_path)
            lines.append("Word 报告：%s" % docx_path)
        except Exception as exc:  # python-docx 缺失或写入失败时仍交付 MD/JSON
            lines.append("提示：Word 报告生成失败（%s），已交付 Markdown/JSON 报告。" % exc)
    lines.append("Markdown 报告：%s" % md_path)
    lines.append("结构化结果：%s" % json_path)
    lines.append("条款解析：%s" % parse_path)
    if args.annotate:
        if parsed.fmt != "docx":
            lines.append("提示：批注版仅支持 .docx 输入，当前为 %s，已跳过批注。" % parsed.fmt)
        else:
            ann_path = Path(args.annotated_docx) if args.annotated_docx else out_dir / (stem + "_批注版.docx")
            try:
                applied, skipped, status = annotate_docx(input_path, ann_path, result, parsed)
                if applied:
                    lines.append("批注版（仅批注，不改原文，无修订痕迹）：%s（写入 %d 条，跳过 %d 条）" % (ann_path, applied, skipped))
                else:
                    lines.append("提示：无可写入批注的风险项或未定位到锚点（%s），未生成批注版。" % status)
            except Exception as exc:
                lines.append("提示：批注版生成失败（%s），Markdown/Word 审查报告仍可交付。" % exc)
    print("\n".join(lines))
    return 0



def cmd_render(args: argparse.Namespace) -> int:
    """对人工修订后的 findings JSON 重新渲染报告/批注（不重跑规则）。"""
    fp = Path(args.findings)
    if not fp.is_file():
        print("错误：findings JSON 不存在: %s" % args.findings, file=sys.stderr)
        return 2
    try:
        result = json.loads(fp.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        print("错误：findings JSON 解析失败：%s" % exc, file=sys.stderr)
        return 2
    if not isinstance(result, dict) or not isinstance(result.get("findings"), list):
        print("错误：findings JSON 缺少 findings 数组，无法渲染", file=sys.stderr)
        return 2
    # 规范化 & 重排序
    clause_order = {c.get("cid") or c.get("id"): i for i, c in enumerate(result.get("clauses") or [])}
    findings = [f for f in result["findings"] if isinstance(f, dict)]
    for f in findings:
        lvl = str(f.get("level") or "P1").upper()
        if lvl in ("HIGH", "高"):
            lvl = "P0"
        elif lvl in ("MEDIUM", "中"):
            lvl = "P1"
        elif lvl in ("LOW", "低"):
            lvl = "P2"
        f["level"] = lvl if lvl in LEVEL_ORDER else "P1"
        f.setdefault("negotiation", NEGOTIATION_BY_LEVEL[f["level"]])
        f.setdefault("confidence", "中")
        f.setdefault("source", "analyst")
        f.setdefault("clause_id", None)
        f.setdefault("clause_position", "全文")
        f.setdefault("quote", "")
        f.setdefault("category", "综合审查")
        f.setdefault("rule_id", "ANALYST")
        f.setdefault("title", "审查意见")
        f.setdefault("explanation", "")
        f.setdefault("suggestion", "")
        f.setdefault("revised_text", "")
        f.setdefault("legal_basis", "")
        f.setdefault("paragraph_id", None)
    findings.sort(key=lambda f: (LEVEL_ORDER.get(f["level"], 9), clause_order.get(f.get("clause_id") or "", 999), str(f.get("rule_id") or "")))
    for i, f in enumerate(findings, start=1):
        f["id"] = "F%03d" % i
    result["findings"] = findings
    counts = {"P0": 0, "P1": 0, "P2": 0}
    by_cat: Dict[str, int] = {}
    for f in findings:
        counts[f["level"]] = counts.get(f["level"], 0) + 1
        by_cat[f["category"]] = by_cat.get(f["category"], 0) + 1
    summary = result.setdefault("summary", {})
    summary["total"] = len(findings)
    summary["counts"] = counts
    summary["by_category"] = by_cat
    summary.setdefault("gate_discarded", len(result.get("gate_discarded") or []))
    meta = result.setdefault("meta", {})
    meta.setdefault("title", fp.stem.replace("_findings", ""))
    meta.setdefault("source", args.source or "")
    meta.setdefault("format", Path(str(meta.get("source") or "")).suffix.lstrip(".") or "unknown")
    meta.setdefault("today", _dt.date.today().isoformat())
    meta.setdefault("party", "甲方")
    meta.setdefault("stance_basis", "用户指定")
    meta.setdefault("engine_version", ENGINE_VERSION)
    meta.setdefault("analyst_findings", sum(1 for f in findings if f.get("source") == "analyst"))
    result.setdefault("checks", {})
    result.setdefault("clauses", [])
    result.setdefault("gate_discarded", [])
    out_dir = Path(args.output_dir) if args.output_dir else fp.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(args.name or meta.get("title") or fp.stem.replace("_findings", ""))
    _write_json(out_dir / (stem + "_findings.json"), result)
    md_path = out_dir / (stem + "_审查报告.md")
    md_path.write_text(render_markdown(result), encoding="utf-8")
    lines = ["重渲染完成：%s（P0 %d / P1 %d / P2 %d）" % (meta.get("title"), counts["P0"], counts["P1"], counts["P2"]),
             "Markdown 报告：%s" % md_path,
             "结构化结果：%s" % (out_dir / (stem + "_findings.json"))]
    if not args.no_docx_report:
        docx_path = out_dir / (stem + "_审查报告.docx")
        try:
            write_docx_report(result, docx_path)
            lines.append("Word 报告：%s" % docx_path)
        except Exception as exc:
            lines.append("提示：Word 报告生成失败（%s），已交付 Markdown/JSON。" % exc)
    if args.annotate:
        src = Path(args.source) if args.source else (Path(meta["source"]) if meta.get("source") and Path(meta["source"]).is_file() else None)
        if src is None or not src.is_file() or src.suffix.lower() != ".docx":
            lines.append("提示：--annotate 需要 --source 指向原始 .docx；未生成批注版。")
        else:
            try:
                parsed = parse_input(src)
                ann_path = Path(args.annotated_docx) if args.annotated_docx else out_dir / (stem + "_批注版.docx")
                applied, skipped, status = annotate_docx(src, ann_path, result, parsed)
                if applied:
                    lines.append("批注版：%s（写入 %d 条，跳过 %d 条）" % (ann_path, applied, skipped))
                else:
                    lines.append("提示：无可写入批注项或未定位到锚点（%s）。" % status)
            except Exception as exc:
                lines.append("提示：批注版生成失败（%s）。" % exc)
    print("\n".join(lines))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contract_review.py",
        description="中国商事合同审查：解析 docx/pdf/txt -> 条款切分 -> 金额/日期/引用/主体/必备条款核验 + 方向敏感规则初筛 -> JSON/Markdown/Word 报告；docx 可选追加批注版。",
        epilog="示例：python3 contract_review.py review --input 合同.docx --party 甲方 --output-dir out/ --annotate",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_parse = sub.add_parser("parse", help="仅解析并输出条款结构 JSON")
    p_parse.add_argument("--input", "-i", required=True, help="合同文件（.docx/.pdf/.txt/.md）")
    p_parse.add_argument("--output", "-o", default=None, help="输出 JSON 路径；省略则打印到 stdout")
    p_parse.set_defaults(func=cmd_parse)

    p_rev = sub.add_parser("review", help="完整审查：解析 + 核验 + 报告（+ 可选批注版）")
    p_rev.add_argument("--input", "-i", required=True, help="合同文件（.docx/.pdf/.txt/.md）")
    p_rev.add_argument("--output-dir", "-o", default="contract_review_output", help="输出目录（默认 contract_review_output）")
    p_rev.add_argument("--party", default="甲方", help="我方立场：甲方/乙方/买方/卖方/委托方/受托方等，或 中立（默认 甲方）")
    p_rev.add_argument("--today", default=None, help="审查基准日 YYYY-MM-DD（默认系统日期；用于期限是否届满/倒签判断）")
    p_rev.add_argument("--title", default=None, help="报告中的合同名称（默认取首段/文件名）")
    p_rev.add_argument("--name", default=None, help="输出文件名前缀（默认取合同名称）")
    p_rev.add_argument("--extra", default=None, help="审查人语义复核补充的 findings JSON（数组或 {findings:[...]}）")
    p_rev.add_argument("--no-docx-report", action="store_true", help="不生成 Word 审查报告（仅 Markdown/JSON）")
    p_rev.add_argument("--annotate", action="store_true", help="对 docx 原件生成带批注的副本（仅批注，不改原文；默认输出 <stem>_批注版.docx）")
    p_rev.add_argument("--annotated-docx", default=None, help="批注版输出路径（需同时 --annotate）")
    p_rev.set_defaults(func=cmd_review)

    p_ren = sub.add_parser("render", help="对人工修订后的 findings JSON 重新渲染报告/批注")
    p_ren.add_argument("--findings", "-f", required=True, help="已有 findings JSON（可人工增删改）")
    p_ren.add_argument("--source", "-s", default=None, help="原始 docx（生成批注版时需要）")
    p_ren.add_argument("--output-dir", "-o", default=None, help="输出目录（默认与 findings JSON 同目录）")
    p_ren.add_argument("--name", default=None, help="输出文件名前缀")
    p_ren.add_argument("--no-docx-report", action="store_true", help="不生成 Word 审查报告")
    p_ren.add_argument("--annotate", action="store_true", help="生成 docx 批注版（需 --source）")
    p_ren.add_argument("--annotated-docx", default=None, help="批注版输出路径")
    p_ren.set_defaults(func=cmd_render)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

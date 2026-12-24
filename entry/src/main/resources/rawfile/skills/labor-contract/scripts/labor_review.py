#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国大陆劳动合同审查 CLI：解析 docx/txt -> 规则校验 -> 报告/批注版。

用法（先 extract_skill_assets("labor-contract")，脚本位于 .skills/labor-contract/scripts/）：
  python3 .skills/labor-contract/scripts/labor_review.py review --input 劳动合同.docx --party 甲方 --output-dir out/ --annotate
  python3 .skills/labor-contract/scripts/labor_review.py review --input 劳动合同.docx --extra analyst_issues.json --output-dir out/ --annotate
  python3 .skills/labor-contract/scripts/labor_review.py annotate --document 劳动合同.docx --issues-json out/xxx_issues.json --output out/xxx_批注版.docx
  python3 .skills/labor-contract/scripts/labor_review.py render --review-json out/xxx_review.json --output-dir out/

能力边界：
  * 解析 docx（含表格）与 txt/md；按“第X条/一、/1.”切分条款并保留段落锚点。
  * 内置 LCR001-LCR017 与 HFR001-HFR015 的确定性检查子集；空白模板中已设置但未填写的字段只进“需确认事项”，不当作风险。
  * 输出 Markdown 报告、Word 报告、review.json/issues.json；--annotate 仅对 docx 追加 w:comments 批注，不改原文、不写 Track Changes。
  * 规则引擎是初筛，语义复核（扩展风险 EXTENDED-xx）由审查人通过 --extra 补充。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True  # 不在随包技能目录生成 __pycache__
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from docx_comments import CommentPayload, export_docx_with_comments  # noqa: E402

ENGINE_VERSION = "1.0"
AUTHOR = "劳动合同审查助手"
LEVELS = ("高", "中", "低")
LEVEL_ORDER = {"高": 0, "中": 1, "低": 2}
LEVEL_TAG = {"高": "高风险", "中": "中风险", "低": "低风险"}
LEVEL_LABEL = {
    "高": "涉及必备条款缺失、主体资格或核心权利义务违法、显失平衡或高度不确定，足以影响合同效力、履行或争议结果。",
    "中": "条款存在明显瑕疵、约定不完整、边界不清或补偿责任不足，容易引发争议，建议优先修改。",
    "低": "条款存在轻微不完整、引用不规范或辅助信息缺失，通常不单独导致合同失效，建议补齐或优化。",
}
NEGOTIATION = {
    "高": "底线条款：签署前必须修改，不接受口头承诺；如为空白模板，应在启用前完成修订。",
    "中": "优先修改：影响胜诉、举证或管理成本，建议在签署前完成，必要时以其他条件交换。",
    "低": "建议完善：不阻塞签署，可在定稿或制度修订时一并处理。",
}

# ---------------------------------------------------------------------------
# 基础文本解析
# ---------------------------------------------------------------------------
_CN_NUM = "零〇一二两三四五六七八九十百千"
_ARTICLE_RE = re.compile(r"^第\s*([" + _CN_NUM + r"\d]+)\s*条(?:\s*[、.．:：]?\s*(.*))?$")
_CHAPTER_RE = re.compile(r"^第\s*([" + _CN_NUM + r"\d]+)\s*[章节编部分]")
_CN_HEAD_RE = re.compile(r"^([一二三四五六七八九十]+)\s*[、.．]\s*(.*)$")
_NUM_HEAD_RE = re.compile(r"^(\d+)\s*[、.．]\s*(.+)$")
_PAGE_RE = re.compile(r"^第\s*\d+\s*页\s*[／/]?\s*共\s*\d+\s*页$")


class Block:
    __slots__ = ("pid", "text", "kind")

    def __init__(self, pid: str, text: str, kind: str = "paragraph"):
        self.pid = pid
        self.text = text
        self.kind = kind


class Clause:
    def __init__(self, cid: str, heading: str, article_num: Optional[int], blocks: Optional[List[Block]] = None):
        self.cid = cid
        self.heading = heading
        self.article_num = article_num
        self.blocks: List[Block] = blocks or []

    @property
    def text(self) -> str:
        return "\n".join(b.text for b in self.blocks)


class Parsed:
    def __init__(self, source: str, fmt: str, title: str, blocks: List[Block], anchors: Dict[str, str], clauses: List[Clause], chars: int):
        self.source = source
        self.fmt = fmt
        self.title = title
        self.blocks = blocks
        self.anchors = anchors
        self.clauses = clauses
        self.chars = chars


def _clean(text: str) -> str:
    text = (text or "").replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", text).strip()




_REVISED_EXAMPLES = {
    "LCR003": "（一）甲乙双方自用工之日起依法参加社会保险。甲方按规定为乙方办理社会保险登记，缴纳单位应缴部分；乙方个人应缴部分由甲方依法代扣代缴。",
    "HFR014": "甲方自用工之日起依法为乙方办理社会保险登记并缴纳社会保险费，乙方个人承担部分由甲方依法代扣代缴；不得以补贴替代社会保险，试用期不影响社会保险的依法缴纳。",
    "LCR004": "（二）乙方的初始工作地点为：北京市____区（具体办公地址：__________）。因生产经营需要调整工作地点的，按同城合理调整与跨区域重大变更分别处理；跨城市或明显扩大通勤半径的调整，双方协商一致并书面确认。",
    "LCR005": "（一）甲方对乙方实行标准工时工作制。乙方每日工作时间不超过8小时，每周工作时间不超过40小时，每周至少休息一日。加班应履行申请、审批、确认和记录程序；甲方实际安排、要求或事后确认加班的，依法认定并支付加班工资或安排补休。",
    "HFR001": "（一）经劳动行政部门批准对乙方所在岗位实行综合计算工时工作制的，按批准文件载明的岗位、周期及甲方依法制定并公示的排班制度执行；未经批准，乙方适用标准工时工作制，超出标准工作时间的部分依法支付加班工资。",
    "HFR013": "（一）乙方应服从甲方依法制定并公示的排班、轮班安排；排班周期为____，乙方每周至少休息一日，夜班/值班津贴或调休按甲方依法制定并公示的制度执行，加班按申请、审批与记录程序认定并依法支付加班工资。",
    "LCR006": "（一）乙方月工资标准为人民币__________元/月，其中基本工资为人民币__________元/月；绩效工资、奖金、提成等按照甲方依法制定并公示的薪酬绩效制度核算。（二）甲方每月____日前以货币形式支付乙方上一工资周期工资。",
    "LCR008": "（一）双方约定试用期为____个月（不超过法定上限），自____年__月__日起至____年__月__日止，试用期包含在劳动合同期限内。（三）乙方试用期工资为人民币__________元/月，不低于本单位相同岗位最低档工资或者本合同约定工资的百分之八十，并不得低于用人单位所在地的最低工资标准。",
    "LCR010": "（二）因乙方故意或者重大过失给甲方造成实际损失的，乙方应依法承担赔偿责任；赔偿范围以实际损失为限，甲方就损失金额、因果关系及乙方过错承担举证责任。除专项培训服务期和竞业限制外，双方不约定由乙方承担违约金；甲方不收取押金、保证金、服装费等财物。",
    "LCR011": "乙方同时与其他用人单位建立劳动关系的，对完成甲方工作任务造成严重影响，或者经甲方提出后拒不改正的，甲方可以依法解除劳动合同；乙方不能胜任工作的，经培训或者调整工作岗位仍不能胜任的，甲方提前三十日书面通知或额外支付一个月工资后依法解除，并依法支付经济补偿。",
    "HFR005": "（四）乙方不能胜任工作，经过培训或者调整工作岗位，仍不能胜任工作的，甲方提前三十日以书面形式通知乙方本人或者额外支付乙方一个月工资后，可以解除劳动合同，并依法支付经济补偿。",
    "HFR002": "（一）甲方依据依法制定并公示的绩效制度对乙方进行考核，考核指标应客观、可量化并向乙方告知，考核结果经复核程序确认；依据考核结果调整岗位或薪酬的，双方协商一致并书面变更。（四）乙方对绩效考核结果有异议的，可在收到通知后五个工作日内书面申诉，甲方应核查并书面反馈。",
    "HFR003": "（一）甲方依法制定和修改员工手册、薪酬绩效、考勤、奖惩等规章制度，经职工代表大会或者全体职工讨论，与工会或者职工代表平等协商确定，并通过书面签收、培训、办公系统或电子邮件等方式向乙方公示或告知；乙方确认已阅读、理解并遵守依法有效的规章制度。",
    "HFR004": "（一）乙方对考核结果或处分有异议的，可在收到通知后五个工作日内向甲方书面申诉，甲方应组织复核并书面反馈；逾期未申诉不影响乙方依法申请劳动仲裁、提起诉讼或主张其他法定权利。",
    "HFR006": "（一）乙方严重失职、营私舞弊给甲方造成重大损害的，甲方可依法解除劳动合同。重大损害以直接经济损失人民币__________元以上、且与乙方过错行为具有因果关系为标准，并应经调查核实、听取乙方陈述申辩后认定。",
    "HFR007": "（三）乙方未按照约定办理工作交接给甲方造成实际损失的，应依法承担赔偿责任，赔偿范围以实际损失为限，由甲方承担举证责任；甲方不得以未办理工作交接为由拒绝支付或者克扣乙方工资。",
    "HFR008": "（二）因乙方故意或者重大过失给甲方造成实际损失的，乙方应依法承担赔偿责任；赔偿范围以实际损失为限，由甲方就损失金额、因果关系及乙方过错承担举证责任。",
    "HFR009": "（七）甲方违法解除或者终止本合同的，应当依照《劳动合同法》第八十七条规定的经济补偿标准的二倍向乙方支付赔偿金；经济补偿按《劳动合同法》第四十七条规定的标准计算。",
    "HFR010": "（二）甲方按月向乙方提供工资清单；乙方对工资金额有异议的，可在收到后五个工作日内向甲方提出，甲方应核查并书面反馈；逾期未提出异议不视为放弃依法主张劳动报酬的权利。",
    "HFR011": "双方因履行本合同发生争议的，应协商解决；协商不成的，可以依法向有管辖权的劳动人事争议仲裁委员会申请仲裁；对仲裁裁决不服的，可以依法向人民法院提起诉讼。",
    "HFR012": "乙方执业资格、上岗证等失效、被暂停或未延续的，甲方应及时核查原因；因乙方过错且可补正的，给予合理补正期限；非因乙方过错或补正期满仍未取得的，甲方可依法与乙方协商调岗、培训或适用非过失性解除程序，依法处理期间工资待遇。",
    "HFR015": "乙方因资格异常、考核不合格等情形需暂停上岗、待岗或停止排班的，甲方应书面说明理由并听取乙方陈述申辩，明确合理期限、期间工资待遇（按法律规定或依法制定并公示的制度执行，不低于当地最低工资/生活费标准）及培训、调岗或恢复上岗条件。",
    "LCR012": "（一）乙方确认本合同载明的有效通讯地址、联系电话和电子邮箱为甲方发送劳动关系管理相关通知、文件、文书的有效送达方式。（二）乙方联系方式发生变更的，应自变更之日起3个工作日内书面通知甲方；未及时通知的，甲方按原确认信息发送即视为送达。（四）上述地址同时作为劳动争议仲裁、诉讼文书的送达地址。",
    "LCR013": "（四）本合同自甲乙双方签字（盖章）之日起生效；双方签署日期不一致的，以最后一方签署日期为准。",
    "LCR014": "（一）乙方属于高级管理人员、高级技术人员或者其他负有保密义务的人员，双方可依法约定竞业限制；竞业限制期限自劳动合同解除或终止之日起计算，最长不超过二年。（三）竞业限制期限内，甲方按月向乙方支付经济补偿，标准为乙方离职前十二个月平均工资的30%，且不低于劳动合同履行地最低工资标准，于每月____日前支付。",
    "LCR015": "（一）乙方对因履行工作职责知悉的甲方商业秘密及其他保密信息承担保密义务。保密信息包括技术方案、源代码、经营数据、客户名单、报价资料等；已公开、乙方合法持有或独立开发的信息不属于保密信息。（五）乙方违反保密义务给甲方造成损失的，应依法承担赔偿责任。",
    "LCR009": "双方按《中华人民共和国民法典》及现行有效的劳动法律法规执行本合同；规章制度与法律法规相抵触的，以法律法规为准。",
}


def fallback_revised_text(rule_id: str, title: str) -> str:
    base = _REVISED_EXAMPLES.get(rule_id, "")
    if rule_id == "LCR004" and "全国" in title:
        return "（二）乙方的初始工作地点为：北京市____区（具体办公地址：__________）；甲方在合理业务区域内安排乙方出差、驻场支持的，乙方应予配合；跨城市长期调动应协商一致并书面确认。"
    if rule_id == "LCR004" and ("单方" in title or "调整" in title):
        return "（三）因生产经营需要、组织架构调整或乙方工作能力、绩效表现等原因调整乙方工作岗位或工作地点的，应遵循合理性原则：同城范围内、同职级或同序列、职责相近且不明显降低劳动条件和薪酬待遇的合理调整，甲方可依据依法制定并公示的规章制度提前通知乙方后实施；跨城市或明显扩大通勤半径、明显降低薪酬待遇或劳动条件的，双方协商一致并书面确认。"
    if rule_id == "LCR008" and "低于" in title:
        return "（三）乙方试用期工资为人民币__________元/月，不低于本单位相同岗位最低档工资或者本合同约定工资的百分之八十，并不得低于用人单位所在地的最低工资标准。"
    if rule_id == "LCR014" and "范围" in title:
        return "（二）竞业限制范围为与甲方存在竞争关系且经营同类业务的__________区域内企业；乙方不得入职前述竞争方或为其提供服务，亦不得自营或与他人合营同类业务。"
    if rule_id == "LCR014" and "期限" in title:
        return "（一）竞业限制期限自劳动合同解除或终止之日起计算，最长不超过二年；具体期限以双方另行签署的《竞业限制协议》为准。"
    if rule_id == "LCR015" and "违约金" in title:
        return "（五）乙方违反保密义务给甲方造成损失的，应依法承担赔偿责任；赔偿范围可包括直接损失、可得利益损失及合理维权费用，以实际损失为基础。"
    return base


def _split_name_value(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"^名称[：:]\s*", "", s)
    s = re.split(r"[，,；;]\s*(?:统一社会信用代码|法定代表人|住所|地址|联系人|电话|联系电话|注册地址|经营地|身份证|户籍|通讯地址)|（以下简称|\(以下简称", s)[0].strip()
    s = re.sub(r"[（(]\s*(?:盖章|签字|签章|公章|以下简称[^）)]*)\s*[）)]", "", s).strip()
    return s


def _is_noise(t: str) -> bool:
    t = t.strip()
    return (not t) or bool(_PAGE_RE.match(t)) or bool(re.fullmatch(r"[-—–]?\s*\d{1,3}\s*[-—–]?", t))


def cn_to_int(text: str) -> Optional[int]:
    if text is None:
        return None
    s = text.strip()
    if s.isdigit():
        return int(s)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000}
    total, num = 0, 0
    for ch in s:
        if ch in digits:
            num = digits[ch]
        elif ch in units:
            total += (num or 1) * units[ch]
            num = 0
        else:
            return None
    return total + num


def _parse_docx(path: Path):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    blocks: List[Block] = []
    anchors: Dict[str, str] = {}
    p_index = 0
    t_index = 0
    title = path.stem
    first = True
    for child in list(doc.element.body.iterchildren()):
        if child.tag == qn("w:p"):
            p_index += 1
            text = _clean(Paragraph(child, doc).text)
            if not text:
                continue
            pid = "p%d" % p_index
            anchors[pid] = text
            if first:
                first = False
                if len(text) <= 60 and not re.match(r"^(?:甲方|乙方|合同编号|编号|劳动合同$)", text):
                    title = text
                elif text in ("劳动合同", "劳动合同书"):
                    title = text
            if _is_noise(text):
                continue
            blocks.append(Block(pid, text, "paragraph"))
        elif child.tag == qn("w:tbl"):
            t_index += 1
            rows = child.findall("./" + qn("w:tr"))
            for r_idx, tr in enumerate(rows, start=1):
                tcs = tr.findall("./" + qn("w:tc"))
                cells: List[str] = []
                for c_idx, tc in enumerate(tcs, start=1):
                    for cp_idx, pel in enumerate(tc.findall("./" + qn("w:p")), start=1):
                        txt = _clean(Paragraph(pel, doc).text)
                        if not txt:
                            continue
                        cpid = "t%dr%dc%dp%d" % (t_index, r_idx, c_idx, cp_idx)
                        anchors[cpid] = txt
                        cells.append(txt)
                if cells:
                    row_text = " | ".join(cells)
                    if _is_noise(row_text):
                        continue
                    rid = "t%dr%d" % (t_index, r_idx)
                    anchors.setdefault(rid, row_text)
                    blocks.append(Block(rid, row_text, "table_row"))
    return blocks, anchors, title


def _parse_plain(path: Path):
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise RuntimeError("无法解码文本文件（已尝试 UTF-8 / GB18030）")
    blocks: List[Block] = []
    anchors: Dict[str, str] = {}
    n = 0
    title = path.stem
    first = True
    for raw_line in text.splitlines():
        line = _clean(raw_line)
        if not line or _is_noise(line):
            continue
        n += 1
        pid = "b%d" % n
        anchors[pid] = line
        if first:
            first = False
            if len(line) <= 40:
                title = line
        blocks.append(Block(pid, line, "text_line"))
    return blocks, anchors, title


def _heading_rest(rest: str) -> str:
    rest = (rest or "").strip(" 、.．:：")
    return rest if len(rest) <= 24 and not rest.endswith("。") else ""


def split_clauses(blocks: List[Block]) -> List[Clause]:
    def finalize(clauses: List[Clause]) -> List[Clause]:
        out = []
        for c in clauses:
            c.blocks = [b for b in c.blocks if b.text.strip()]
            if c.blocks:
                out.append(c)
        return out

    mode = None
    if any(_ARTICLE_RE.match(b.text) for b in blocks):
        mode = "article"
    elif any(_CHAPTER_RE.match(b.text) for b in blocks):
        mode = "chapter"
    elif any(_CN_HEAD_RE.match(b.text) and len(b.text) <= 40 for b in blocks):
        mode = "cn"
    elif sum(1 for b in blocks if _NUM_HEAD_RE.match(b.text) and len(b.text) <= 40) >= 2:
        mode = "num"
    if mode is None:
        return [Clause("C%02d" % i, "段落 %d" % i, None, [b]) for i, b in enumerate(blocks, start=1)]
    clauses: List[Clause] = []
    current: Optional[Clause] = None
    preamble: List[Block] = []
    for b in blocks:
        is_head = False
        if mode == "article":
            is_head = bool(_ARTICLE_RE.match(b.text))
        elif mode == "chapter":
            is_head = bool(_CHAPTER_RE.match(b.text))
        elif mode == "cn":
            is_head = bool(_CN_HEAD_RE.match(b.text) and len(b.text) <= 40)
        elif mode == "num":
            is_head = bool(_NUM_HEAD_RE.match(b.text) and len(b.text) <= 40)
        if is_head:
            if current is not None:
                clauses.append(current)
            art_num = None
            heading = b.text
            if mode == "article":
                m = _ARTICLE_RE.match(b.text)
                art_num = cn_to_int(m.group(1))
                title = _heading_rest(m.group(2) or "")
                if title:
                    heading = "第%s条 %s" % (m.group(1), title)
            current = Clause("", heading, art_num, [b])
            # attach following sub-heading lines like "1.1" to this clause automatically as non-head
        elif current is None:
            preamble.append(b)
        else:
            current.blocks.append(b)
    if current is not None:
        clauses.append(current)
    out: List[Clause] = []
    if preamble:
        out.append(Clause("C00", "首部/前言", None, preamble))
    for i, c in enumerate(clauses, start=1):
        c.cid = "C%02d" % i
        out.append(c)
    return finalize(out)


def parse_input(path: Path) -> Parsed:
    if not path.exists():
        raise FileNotFoundError("输入文件不存在: %s" % path)
    suffix = path.suffix.lower()
    if suffix == ".docx":
        blocks, anchors, title = _parse_docx(path)
        fmt = "docx"
    elif suffix in (".txt", ".md", ".markdown"):
        blocks, anchors, title = _parse_plain(path)
        fmt = "text"
    elif suffix == ".doc":
        raise RuntimeError("不支持旧 .doc 二进制格式：请用 Word/WPS 另存为 .docx 后重试")
    elif suffix == ".pdf":
        raise RuntimeError("劳动合同批注需要 docx 原件；PDF 请先转为 .docx 或提供 .docx 后再审查")
    else:
        raise RuntimeError("不支持的文件类型: %s（支持 .docx/.txt/.md）" % suffix)
    if not blocks:
        raise RuntimeError("未提取到任何文本：请确认文件非空白且为可复制文本的 .docx")
    clauses = split_clauses(blocks)
    return Parsed(str(path), fmt, title, blocks, anchors, clauses, sum(len(b.text) for b in blocks))


# ---------------------------------------------------------------------------
# 审查器
# ---------------------------------------------------------------------------
_PLACEHOLDER_RE = re.compile(r"^[\s_＿\-—–.。，,;；/／]*$|^[（(]\s*[）)]$|^[_＿]{2,}$|^待填(?:写)?$|^【\s*】$|^\[\s*\]$")
_PLACEHOLDER_ANY_RE = re.compile(r"_{2,}|＿{2,}|（\s{0,4}）|\(\s{0,4}\)|\[\s{0,4}\]|【\s{0,4}】|待填|待补充|请填写|TODO|TBD|×××")
_SENT_SPLIT_RE = re.compile(r"[。；;\n]")


def _sentence_bounds(text: str, start: int, end: int) -> Tuple[int, int]:
    left = max(text.rfind("。", 0, start), text.rfind("；", 0, start), text.rfind("\n", 0, start))
    left = 0 if left < 0 else left + 1
    rights = [i for i in (text.find("。", end), text.find("；", end), text.find("\n", end)) if i >= 0]
    right = min(rights) + 1 if rights else len(text)
    return left, right


def _quote(text: str, start: int, end: int, max_len: int = 160) -> str:
    left, right = _sentence_bounds(text, start, end)
    q = text[left:right].strip()
    if len(q) > max_len:
        s = max(left, start - 30)
        e = min(right, end + 50)
        q = ("…" if s > left else "") + text[s:e].strip() + ("…" if e < right else "")
    return q


def _sent(text: str, start: int) -> str:
    left, right = _sentence_bounds(text, start, start + 1)
    return text[left:right]


class Reviewer:
    def __init__(self, parsed: Parsed, party: str = "甲方", industry: str = "", today: Optional[_dt.date] = None):
        self.p = parsed
        self.party = party
        self.industry = industry
        self.today = today or _dt.date.today()
        self.issues: List[Dict[str, Any]] = []
        self.pending: List[Dict[str, str]] = []
        self.checks: Dict[str, Any] = {}
        self._seen: set = set()
        self.all_text = "\n".join(b.text for b in parsed.blocks)

    # ---- helpers ----
    def _seen_key(self, rule_id: str, title: str, quote: str) -> Tuple[str, str, str]:
        return (rule_id, title, re.sub(r"\s+", "", quote)[:30])

    def add(self, rule_id: str, level: str, category: str, title: str, explanation: str, suggestion: str,
            *, clause: Optional[Clause] = None, block: Optional[Block] = None, quote: str = "",
            revised_text: str = "", legal_basis: str = "", negotiation: str = "", confidence: str = "中",
            source: str = "deterministic", clause_position: Optional[str] = None,
            paragraph_id: Optional[str] = None, risk_message: str = "", risk_analysis: str = "",
            clause_title: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if level not in LEVELS:
            level = "中"
        q = quote or (block.text[:140] if block else "")
        key = self._seen_key(rule_id, title, q)
        if key in self._seen:
            return None
        self._seen.add(key)
        pos = clause_position if clause_position is not None else (clause.heading if clause else "全文")
        pid = paragraph_id if paragraph_id is not None else (block.pid if block else None)
        ct = clause_title or category
        issue = {
            "issue_id": "",
            "rule_id": rule_id,
            "clause_title": ct,
            "clause_position": pos,
            "paragraph_id": pid,
            "risk_level": level,
            "risk_type": category,
            "original_excerpt": q,
            "risk_title": title,
            "risk_message": risk_message or title,
            "risk_analysis": risk_analysis or explanation,
            "revision_suggestion": suggestion,
            "revised_text_example": revised_text or (fallback_revised_text(rule_id, title) if source == "deterministic" else ""),
            "comment_title": title[:28],
            "comment_author": AUTHOR,
            "legal_basis": legal_basis,
            "negotiation": negotiation or NEGOTIATION[level],
            "confidence": confidence,
            "source": source,
        }
        self.issues.append(issue)
        return issue

    def pending_add(self, item: str, note: str, clause: Optional[Clause] = None) -> None:
        for p in self.pending:
            if p["item"] == item and p["note"] == note:
                return
        self.pending.append({"item": item, "note": note, "clause_position": clause.heading if clause else "首部/全文"})

    def field(self, label_pattern: str) -> Tuple[str, str, Optional[Clause], Optional[Block]]:
        """返回 (status, raw_value, clause, block)。status: missing / blank / filled。"""
        rx = re.compile(r"(?:" + label_pattern + r")\s*[：:]\s*(.*)$")
        rx_any = re.compile(r"(?:" + label_pattern + r")\s*[：:]")
        for clause in self.p.clauses:
            for block in clause.blocks:
                m = rx.search(block.text)
                if m:
                    val = (m.group(1) or "").strip()
                    if not val or _PLACEHOLDER_RE.match(val):
                        return "blank", val, clause, block
                    return "filled", val, clause, block
        # label exists without colon (e.g. table cell)
        for clause in self.p.clauses:
            for block in clause.blocks:
                if rx_any.search(block.text):
                    return "blank", "", clause, block
        return "missing", "", None, None

    @staticmethod
    def is_heading(block: Block) -> bool:
        t = block.text.strip()
        if _ARTICLE_RE.match(t) and len(t) <= 30:
            return True
        if _CHAPTER_RE.match(t) and len(t) <= 24:
            return True
        if (_CN_HEAD_RE.match(t) or _NUM_HEAD_RE.match(t)) and len(t) <= 24:
            return True
        return False

    def iter_blocks(self):
        for clause in self.p.clauses:
            for block in clause.blocks:
                yield clause, block

    def iter_body_blocks(self):
        for clause in self.p.clauses:
            for block in clause.blocks:
                if not self.is_heading(block):
                    yield clause, block

    def matches(self, pattern: str, flags: int = 0):
        rx = re.compile(pattern, flags)
        for clause, block in self.iter_body_blocks():
            for m in rx.finditer(block.text):
                yield clause, block, m

    def first_match(self, pattern: str, flags: int = 0):
        for clause, block, m in self.matches(pattern, flags):
            return clause, block, m
        return None

    # ---- LCR001 主体信息 ----
    def check_subjects(self) -> None:
        # 甲方
        a_name_pat = r"^甲方(?:[（(][^）)]{0,10}[）)])?\s*(?:名称)?"
        status, val, c, b = self.field(a_name_pat)
        if status == "missing":
            self.add("LCR001", "高", "主体信息", "未设置甲方（用人单位）名称栏位",
                     "合同首部未出现“甲方（用人单位）名称”或“甲方：”栏位，用人单位主体身份无法识别，将影响合同成立、送达与争议主体认定。",
                     "在首部补全甲方全称（与营业执照一致）、统一社会信用代码、注册地址、法定代表人或主要负责人、联系电话，并核对与落款盖章主体一致。",
                     legal_basis="《劳动合同法》第十七条（用人单位名称、住所和法定代表人或主要负责人）", confidence="高")
        elif status == "blank":
            self.pending_add("甲方（用人单位）名称待填", "签署前填写与营业执照一致的单位全称并核验。", c)
        # 统一社会信用代码
        status, val, c, b = self.field(r"统一社会信用代码")
        if status == "missing":
            self.add("LCR001", "高", "主体信息", "用人单位信息缺失统一社会信用代码",
                     "合同未设置或未载明甲方统一社会信用代码。主体识别信息不足，发生争议时可能影响主体确认、送达及执行；用人单位信息应完整、可识别。",
                     "在甲方信息栏补设并填写“统一社会信用代码：XXXXXXXXXXXXXXXXXX”，与营业执照核对一致。",
                     legal_basis="《劳动合同法》第十七条；《民法典》第四百七十条（当事人名称和住所）", confidence="高")
        elif status == "blank":
            self.pending_add("甲方统一社会信用代码待填", "签署前按营业执照填写并核对。", c)
        for pat, label, lvl in [
            (r"(?:甲方法定代表人(?:或主要负责人)?|法定代表人(?:或主要负责人)?)", "法定代表人或主要负责人", "高"),
            (r"(?:甲方[^：:\n]{0,6}?)?(?:注册地址|住所|注册地)", "注册地址/住所", "中"),
            (r"(?:甲方(?:联系)?电话|联系电话)", "联系电话", "低"),
        ]:
            status, val, c, b = self.field(pat)
            if status == "missing":
                self.add("LCR001", lvl, "主体信息", "用人单位信息缺项：未设置%s栏位" % label,
                         "甲方信息未设置“%s”，成稿中无法识别或联系用人单位，可能影响用工主体认定与文书送达。" % label,
                         "补设“%s：__________”栏位，签署前填齐并核对与营业执照一致。" % label,
                         legal_basis="《劳动合同法》第十七条；《民法典》第四百七十条", confidence="中")
            elif status == "blank":
                self.pending_add("甲方%s待填" % label, "签署前补齐并核对与营业执照/登记信息一致。", c)
        # 乙方
        b_name_pat = r"^乙方(?:[（(][^）)]{0,10}[）)])?\s*(?:姓名)?"
        status, val, c, b = self.field(b_name_pat)
        if status == "missing":
            self.add("LCR001", "高", "主体信息", "未设置乙方（劳动者）姓名栏位",
                     "合同未设置劳动者姓名栏位，劳动者身份无法识别，影响合同主体明确与履行。",
                     "在首部补设“乙方（劳动者）姓名：__________”及身份证件号码、住址、联系方式等主体信息。",
                     legal_basis="《劳动合同法》第十七条（劳动者姓名、住址和居民身份证或其他有效身份证件号码）", confidence="高")
        elif status == "blank":
            self.pending_add("乙方（劳动者）姓名待填", "签署前填写真实姓名并核验身份证件原件。", c)
        for pat, label, lvl, note in [
            (r"(?:身份证号码(?:/护照号码/其他有效身份证件号码)?|身份证号|证件号码)", "身份证号码/有效身份证件号码", "高", "填写与证件一致，并核对原件、留存复印件。"),
            (r"(?:户籍地址|户籍所在地|住址)", "户籍地址/住址", "中", "按身份证件或户籍证明填写。"),
            (r"(?:有效通讯地址|通讯地址|联系地址)", "有效通讯地址", "高", "填写劳动者可实际收件的地址，与送达条款衔接。"),
            (r"(?:联系电话|手机号码|手机号|移动电话)", "联系电话", "高", "填写本人常用手机号。"),
            (r"(?:电子邮箱|电子信箱|邮箱|E-?mail)", "电子邮箱", "高", "填写常用邮箱，用于电子送达与制度告知留痕。"),
            (r"紧急联系人(?![关系电话])", "紧急联系人", "高", "填写紧急联系人姓名并取得其同意。"),
            (r"紧急联系人关系|与紧急联系人关系", "紧急联系人关系", "高", "填写与劳动者关系。"),
            (r"紧急联系人电话|紧急联系人联系方式|紧急联系电话", "紧急联系人电话", "高", "填写紧急联系人有效电话。"),
        ]:
            status, val, c, b = self.field(pat)
            if status == "missing":
                self.add("LCR001", lvl, "主体信息", "劳动者主体信息缺项：未设置%s栏位" % label,
                         "合同未设置劳动者“%s”字段。该信息属于主体识别、送达或紧急联络的必备信息；成稿缺失将导致主体信息不完整，增加通知送达与争议处理成本。" % label,
                         "在乙方信息栏补设“%s：__________”，签署前填写并核对。" % label,
                         legal_basis="《劳动合同法》第十七条；《民法典》第四百七十条；《个人信息保护法》第六条（最小必要）", confidence="高")
            elif status == "blank":
                self.pending_add("乙方%s待填" % label, note, c)
        # 名称/主体一致性
        def collect_names(role_re: str) -> List[Tuple[str, Clause, Block]]:
            if role == "甲方":
                rx = re.compile(r"^甲方(?:[（(][^）)]{0,10}[）)])?\s*(?:名称)?\s*[：:]\s*(.+)$")
            else:
                rx = re.compile(r"^乙方(?:[（(][^）)]{0,10}[）)])?\s*(?:姓名)?\s*[：:]\s*(.+)$")
            out = []
            for clause, block in self.iter_blocks():
                m = rx.match(block.text)
                if not m:
                    continue
                v = m.group(1).strip()
                v = _split_name_value(v)
                if v and not _PLACEHOLDER_RE.match(v):
                    out.append((v, clause, block))
            return out

        for role, patt in [("甲方", r"甲方"), ("乙方", r"乙方")]:
            entries = collect_names(patt)
            if entries:
                distinct: List[str] = []
                for v, _, _ in entries:
                    vv = re.sub(r"[（(]\s*(?:盖章|签字|签章|公章)\s*[）)]", "", v).strip()
                    if len(vv) < 2:
                        continue
                    if all(vv != d and vv not in d and d not in vv for d in distinct):
                        distinct.append(vv)
                reduced = [d for d in distinct if not any(d != o and d in o for o in distinct)]
                if len(reduced) >= 2:
                    v0, c0, b0 = next((e for e in entries if e[0] in reduced[0] or reduced[0] in e[0]), entries[0])
                    self.add("LCR001", "高", "主体信息", "%s名称前后不一致，可能存在多个不同表述" % role,
                             "%s名称在合同中出现不同表述：%s。主体名称不一致可能导致签约/用工主体、送达对象或争议被申请人认定产生争议。" % (role, " / ".join("“%s”" % r for r in reduced[:3])),
                             "以营业执照或身份证件记载的姓名为准，统一首部、正文、落款及附件中的主体表述；简称应在首次出现时定义并全文一致。",
                             clause=c0, block=b0, quote=b0.text[:150],
                             legal_basis="《劳动合同法》第十七条；《民法典》第四百七十条", confidence="中")
        # 合同非劳动合同提示（如标题明显为劳务/实习/合作）
        title_text = self.p.title + "\n" + "\n".join(b.text for b in self.p.blocks[:6])
        if re.search(r"劳务合同|劳务协议|实习协议|合作协议|外包协议|返聘协议", title_text) and not re.search(r"劳动合同", title_text):
            self.checks["non_labor_contract"] = True
        else:
            self.checks["non_labor_contract"] = False

    # ---- LCR007/LCR008 期限与试用期 ----
    def check_term_probation(self) -> None:
        term_clause, term_block, term_m = None, None, None
        for clause, block, m in self.matches(r"固定期限|无固定期限|以完成一定工作任务为期限"):
            if re.search(r"劳动合同期限|合同期限|期限类型|合同类型|本合同(?:为|属于)", _sent(block.text, m.start())) or re.search(r"固定期限|无固定期限|以完成一定工作任务为期限", block.text):
                term_clause, term_block, term_m = clause, block, m
                break
        term_text = term_block.text if term_block else ""
        # 优先取“本合同期限/合同期限”块
        for clause, block in self.iter_blocks():
            if re.search(r"(?:劳动合同期限|合同期限|期限类型|合同类型)[^。；]{0,18}?(?:固定期限|无固定期限|以完成一定工作任务为期限)", block.text):
                term_clause, term_block = clause, block
                break
        if term_block is None:
            status, val, c, b = self.field(r"(?:劳动合同期限|合同期限|期限类型|合同类型|本合同期限)")
            if status == "blank":
                self.pending_add("劳动合同期限类型及起止日期待填", "签署前选择固定期限/无固定期限/以完成一定工作任务为期限，并填写起止日期。", c)
            else:
                self.add("LCR007", "高", "劳动合同期限", "未明确约定劳动合同期限类型及起止日期",
                         "合同未约定固定期限、无固定期限或以完成一定工作任务为期限，也未载明起止日期。期限属于劳动合同必备条款，缺失将导致合同何时终止、试用期上限、续订及经济补偿等无法确定。",
                         "明确合同期限类型：固定期限的写明起止日期；无固定期限的写明起始日；以完成一定工作任务为期限的写明工作任务与完成标准。",
                         legal_basis="《劳动合同法》第十七条（劳动合同期限）；第十九条（试用期与合同期限的对应关系）", confidence="高")
            return
        term_kind = "fixed" if "固定期限" in term_block.text and "无固定期限" not in term_block.text else ("open" if "无固定期限" in term_block.text else ("task" if "以完成一定工作任务为期限" in term_block.text else ""))
        if not term_kind:
            term_kind = "fixed" if "固定期限" in term_block.text else ("open" if "无固定期限" in term_block.text else "task")
        # 解析起止日期
        dm = None
        date_re = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
        dates = date_re.findall(term_clause.text if term_clause else term_block.text)
        start_d = end_d = None
        if len(dates) >= 2:
            try:
                start_d = _dt.date(int(dates[0][0]), int(dates[0][1]), int(dates[0][2]))
                end_d = _dt.date(int(dates[1][0]), int(dates[1][1]), int(dates[1][2]))
            except ValueError:
                pass
        # 期限占位（模板空白）
        if re.search(r"自\s*_{2,}\s*年\s*_{1,2}\s*月\s*_{1,2}\s*日|_{2,}年_{1,2}月_{1,2}日", term_clause.text if term_clause else term_block.text):
            self.pending_add("劳动合同起止日期待填", "签署前填写具体起止日期；固定期限到期前应评估续签或无固定期限触发节点。", term_clause)
        elif term_kind in ("fixed", "task") and start_d is None and term_m is not None:
            # 未找到日期不强行判缺失（可能表格/其他写法），写确认事项
            self.pending_add("劳动合同期限起止日期未自动识别", "请人工核对合同期限条款是否写明具体起止日期。", term_clause)
        # 试用期
        trial_block = None
        trial_clause = None
        for clause, block in self.iter_blocks():
            if re.search(r"试用期", block.text) and not re.search(r"不(?:设|约定|得约定)试用期|不得约定试用期", block.text):
                if re.search(r"(?:试用期(?:为|期限为|：|:)?\s*(?:\d+|[一二两三四五六七八九十]+)\s*个月)|(?:试用期自\s*\d{4}\s*年)|(?:试用期[^。；]{0,20}?(?:待定|另行约定|从入职之日起))", block.text):
                    trial_block, trial_clause = block, clause
                    break
        if trial_block is None:
            # 有“试用期”字样但只是说“不设试用期”/“试用期包含在...”
            return
        if re.search(r"试用期(?:自|：|:)?\s*_{2,}|试用期(?:为|期限为)?\s*[（(]\s*[）)]|试用期[^。；]{0,8}?：\s*_{2,}", trial_block.text):
            self.pending_add("试用期期限/起止日期待填", "签署前填写试用期起止或月数，并核对不超过法定上限。", trial_clause)
        tm = re.search(r"试用期(?:为|期限为|：|:)?\s*(\d+|[一二两三四五六七八九十]+)\s*个月", trial_block.text)
        trial_months: Optional[float] = None
        if tm:
            trial_months = float(cn_to_int(tm.group(1)) or 0) or None
        else:
            td = date_re.findall(trial_block.text)
            if len(td) >= 2:
                try:
                    a = _dt.date(int(td[0][0]), int(td[0][1]), int(td[0][2]))
                    z = _dt.date(int(td[1][0]), int(td[1][1]), int(td[1][2]))
                    trial_months = max(0.1, round((z - a).days / 30.4375, 1))
                except ValueError:
                    pass
            elif re.search(r"试用期[^。；]{0,12}?(?:至|到)\s*_{2,}", trial_block.text) or re.search(r"转正|试用期考核", trial_block.text):
                if re.search(r"试用期[^。；]{0,25}?_{2,}", trial_block.text):
                    self.pending_add("试用期期限待填", "签署前明确试用期起止日期或月数。", trial_clause)
        if trial_months is not None:
            # 法定上限
            cap = 6
            if term_kind == "task":
                cap = 0
            elif term_kind == "fixed":
                if start_d and end_d:
                    days = (end_d - start_d).days
                    if days < 3 * 30:
                        cap = 0
                    elif days < 365:
                        cap = 1
                    elif days < 3 * 365:
                        cap = 2
                    else:
                        cap = 6
                else:
                    ym = re.search(r"(\d+|[一二两三四五六七八九十]+)\s*年", term_block.text)
                    years = float(cn_to_int(ym.group(1)) or 0) if ym else 0
                    if years <= 0:
                        cap = 6
                    elif years < 1:
                        cap = 1
                    elif years < 3:
                        cap = 2
                    else:
                        cap = 6
            # 取审批/试用期期限
            if term_kind == "task":
                self.add("LCR008", "中", "试用期", "以完成一定工作任务为期限的劳动合同不得约定试用期",
                         "合同类型为以完成一定工作任务为期限，但仍约定试用期 %s 个月。法律规定以完成一定工作任务为期限的劳动合同不得约定试用期，该约定存在违法风险。" % ("%.4g" % trial_months),
                         "删除试用期约定；如确需考察，可通过录用条件、任务验收标准与过程考核管理。",
                         clause=trial_clause, block=trial_block, quote=_quote(trial_block.text, tm.start() if tm else 0, tm.end() if tm else len(trial_block.text[:40])),
                         legal_basis="《劳动合同法》第十九条第三款（以完成一定工作任务为期限的劳动合同或者劳动合同期限不满三个月的，不得约定试用期）", confidence="高")
            elif cap == 0:
                self.add("LCR008", "中", "试用期", "劳动合同期限不满三个月，不得约定试用期",
                         "固定期限合同期限折算不足三个月，但约定了试用期 %s 个月。劳动合同期限不满三个月的不得约定试用期。" % ("%.4g" % trial_months),
                         "删除试用期约定，或与劳动者协商将合同期限调整为三个月以上并依法约定试用期。",
                         clause=trial_clause, block=trial_block, quote=_quote(trial_block.text, tm.start() if tm else 0, tm.end() if tm else len(trial_block.text[:40])),
                         legal_basis="《劳动合同法》第十九条第三款", confidence="高")
            elif trial_months > cap:
                self.add("LCR008", "中", "试用期", "约定试用期 %.4g 个月，超过法定上限 %d 个月" % (trial_months, cap),
                         "本合同期限对应试用期法定上限为 %d 个月，而合同约定试用期 %.4g 个月。超过法定上限的部分无效，且违法约定试用期已经履行的，可能面临按转正工资标准支付赔偿金的风险。" % (cap, trial_months),
                         "将试用期调整为不超过 %d 个月；同步调整试用期起止日期、试用期工资与转正考核时间节点。" % cap,
                         clause=trial_clause, block=trial_block, quote=_quote(trial_block.text, tm.start() if tm else 0, tm.end() if tm else len(trial_block.text[:40])),
                         legal_basis="《劳动合同法》第十九条（劳动合同期限三个月以上不满一年的，试用期不得超过一个月；一年以上不满三年的，不得超过二个月；三年以上固定期限和无固定期限的，不得超过六个月）", confidence="高")
        # 试用期工资与转正工资
        trial_sal = None
        reg_sal = None
        sal_rx = re.compile(r"(?:试用期工资|试用期月工资|试用期工资标准)[^。；\d]{0,16}?(?:人民币)?\s*([0-9][0-9,，]*(?:\.[0-9]+)?)\s*元")
        m = sal_rx.search(self.all_text)
        if m:
            try:
                trial_sal = float(m.group(1).replace(",", "").replace("，", ""))
            except ValueError:
                pass
        reg_rx = re.compile(r"(?:月工资(?:标准)?|工资标准|基本工资|月薪)[^。；\d]{0,16}?(?:人民币)?\s*([0-9][0-9,，]*(?:\.[0-9]+)?)\s*元")
        for block in self.p.blocks:
            if "试用期" in block.text and "元/月" not in block.text:
                continue
            mm = reg_rx.search(block.text)
            if mm and "试用期" not in block.text[: mm.start()]:
                try:
                    reg_sal = float(mm.group(1).replace(",", "").replace("，", ""))
                    break
                except ValueError:
                    pass
        if reg_sal is None:
            # 可能是 “月工资标准为人民币__________元” 占位
            pass
        if trial_sal is not None and reg_sal is not None and trial_sal < reg_sal * 0.8 - 0.01:
            self.add("LCR008", "中", "试用期", "试用期工资低于约定工资的 80%",
                     "合同约定试用期工资 %s 元、转正月工资 %s 元，试用期工资约为转正工资的 %.1f%%，低于法律规定的“不得低于本单位相同岗位最低档工资或者劳动合同约定工资的百分之八十”标准。" % ("{:,.2f}".format(trial_sal), "{:,.2f}".format(reg_sal), trial_sal / reg_sal * 100),
                     "将试用期工资提高至不低于转正工资的 80%，且不低于用人单位所在地最低工资标准；同步核对工资表与个税、社保缴费基数。",
                     clause=trial_clause, block=trial_block or term_block, quote=(trial_block.text[:150] if trial_block else ""),
                     legal_basis="《劳动合同法》第二十条（劳动者在试用期的工资不得低于本单位相同岗位最低档工资或者劳动合同约定工资的百分之八十，并不得低于用人单位所在地的最低工资标准）", confidence="中")

    # ---- LCR003 / HFR014 社会保险 ----
    def check_social_insurance(self) -> None:
        if not re.search(r"社会保险|社保|五险", self.all_text):
            status, val, c, b = self.field(r"(?:社会保险|社保)")
            if status == "blank":
                self.pending_add("社会保险缴纳安排待填", "签署前明确自用工之日起依法缴纳社会保险及个人部分代扣代缴。", c)
            else:
                self.add("LCR003", "高", "社会保险", "未约定社会保险缴纳义务",
                         "合同未约定为劳动者缴纳社会保险。依法参加社会保险、缴纳社会保险费是用人单位和劳动者的法定义务，属于劳动合同必备条款；缺失将由用人单位承担补缴、滞纳金及工伤等待遇风险。",
                         "增加条款：甲乙双方自用工之日起依法参加社会保险，甲方按规定为乙方办理参保并缴纳单位部分，乙方个人承担部分由甲方依法代扣代缴。",
                         legal_basis="《劳动合同法》第十七条（社会保险）；《社会保险法》第四条、第五十八条、第六十条", confidence="高")
        illegal = [
            (r"(?:不|未|不予|不为|不为乙方|不替乙方)(?:缴纳|办理|参加|购买)[^。；]{0,8}?(?:社会保险|社保|五险)", "约定不缴纳社会保险"),
            (r"(?:乙方)?(?:自愿)?(?:放弃|不参加|不要求)[^。；]{0,8}?(?:社会保险|社保|五险)", "约定劳动者放弃社会保险"),
            (r"(?:社会保险|社保|五险)[^。；]{0,12}?(?:由|自行由)[^。；]{0,6}?乙方(?:自行)?(?:承担|缴纳|购买)", "将社保全部转由劳动者承担"),
            (r"(?:以|用)[^。；]{0,10}?(?:现金|工资)?补贴(?:替代|代替|折抵)[^。；]{0,8}?(?:社会保险|社保)", "以补贴替代社保"),
            (r"(?:试用期(?:满|结束)?(?:后|再)?|转正后|入职满[^。；]{0,8}?后|转正月)[^。；]{0,12}?(?:方|再|才|开始)?(?:办理|缴纳|购买|参保)[^。；]{0,10}?(?:社会保险|社保|五险)", "社保缴纳起算晚于用工之日（试用期/转正后才缴）"),
            (r"(?:试用期|培训期|试岗期)(?:期间)?[^。；]{0,15}?(?:不缴|不交|不办理|不参加|无需缴纳)[^。；]{0,8}?(?:社会保险|社保)", "试用期/培训期不缴社保"),
        ]
        for pat, why in illegal:
            for clause, block, m in self.matches(pat):
                sent = _sent(block.text, m.start())
                if why == "约定不缴纳社会保险" and re.search(r"试用期|转正", sent):
                    continue  # 由 HFR014 专门命中，避免同一句重复
                self.add("HFR014" if ("试用" in why or "转正" in why) else "LCR003", "高", "社会保险", why,
                         "合同约定“%s”。社会保险缴纳义务为法定义务，不能通过约定排除或延后至试用期/转正后；该类约定无效，用人单位仍须补缴并可能承担滞纳金、工伤待遇及经济补偿风险。" % sent[:80],
                         "删除该约定，改为：甲方自用工之日起依法为乙方办理社会保险登记并缴纳社会保险费，乙方个人承担部分由甲方依法代扣代缴；不得以补贴替代社保，不得约定试用期不缴。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《社会保险法》第四条、第五十八条、第六十条；《劳动合同法》第十七条、第三十八条（未依法缴纳社会保险费劳动者可解除并主张经济补偿）", confidence="高")
        # 起算口径歧义
        for clause, block, m in self.matches(r"入职(?:后)?\s*(\d+|[一二三四五六七八九十]+)\s*(?:日|天|个工作日)内[^。；]{0,16}?(?:办理|申请)[^。；]{0,12}?(?:参保|社会保险登记|社保)"):
            if not re.search(r"自用工之日起|用工之日起|缴纳|缴费", block.text):
                self.add("LCR003", "中", "社会保险", "社保“入职后若干日内办理”的起算口径不明",
                         "条款仅写“入职后%s日内办理参保手续”，未写明自用工之日起缴纳社会保险费，可能被理解为试用期或入职满一定期限后才开始缴费，容易引发补缴与争议。" % m.group(1),
                         "改为：甲方自用工之日起依法为乙方缴纳社会保险费，并按规定在用工之日起三十日内办理社会保险登记；明确乙方个人承担部分由甲方代扣代缴。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《社会保险法》第五十八条（用人单位应当自用工之日起三十日内为其职工向社会保险经办机构申请办理社会保险登记）；《劳动合同法》第十七条", confidence="高")
        # 工伤自担
        for clause, block, m in self.matches(r"(?:工伤|职业病)[^。；]{0,20}?(?:由乙方自行承担|乙方自行负责|甲方不承担|与甲方无关|由乙方负责)"):
            self.add("LCR003", "高", "社会保险", "约定工伤/职业病责任由劳动者自行承担",
                     "工伤与职业病待遇属于法定保障，用人单位依法承担工伤保险责任；约定“由乙方自行承担/与甲方无关”不能免除法定责任，且可能引发劳动监察与赔偿争议。",
                     "删除该约定；明确依法参加工伤保险，发生工伤按《工伤保险条例》处理。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《社会保险法》第三十三条、第三十八条至第四十一条；《工伤保险条例》第二条、第六十二条", confidence="高")

    # ---- LCR004 工作内容与地点 ----
    def check_work_location(self) -> None:
        # 岗位
        po = self.field(r"(?:工作岗位|岗位名称|工作内容|职位)")
        if po[0] == "blank":
            self.pending_add("工作岗位/工作内容待填", "签署前填写岗位名称、部门与主要职责，或明确岗位说明书作为附件。", po[2])
        elif po[0] == "missing" and not re.search(r"工作岗位|岗位名称|工作内容|职位|职务", self.all_text):
            self.add("LCR004", "高", "工作内容和工作地点", "未约定工作内容和工作岗位",
                     "合同未约定劳动者的工作岗位、工作任务或职责范围。工作内容属于劳动合同必备条款，缺失将导致调岗、考核、解除等管理行为缺乏合同依据。",
                     "增加工作岗位、所属部门、主要职责与工作成果要求；可附岗位说明书/录用条件作为附件并明确其效力。",
                     legal_basis="《劳动合同法》第十七条（工作内容和工作地点）；第三十五条（变更劳动合同应协商一致并采用书面形式）", confidence="高")
        lo = self.field(r"(?:工作地点|工作地址|工作区域|办公地点)")
        if lo[0] == "blank":
            self.pending_add("工作地点待填", "签署前填写相对明确的工作城市/区域/办公地点；多地点或外派场景应明确范围。", lo[2])
        elif lo[0] == "missing" and not re.search(r"工作地点|工作地址|工作区域", self.all_text):
            self.add("LCR004", "高", "工作内容和工作地点", "未约定工作地点",
                     "合同未约定工作地点。工作地点是劳动合同必备条款，缺失可能导致劳动者主张在任意地点履行或用人单位调地缺乏依据。",
                     "补充初始工作地点（城市/行政区/办公地址）；如存在多地点或外派，约定合理区域范围、调动程序与支持安排。",
                     legal_basis="《劳动合同法》第十七条（工作内容和工作地点）", confidence="高")
        for clause, block, m in self.matches(r"(?:工作地点|工作地址|工作区域)[^。；]{0,20}?(?:全国|全国各地|项目所在地|公司(?:安排|指定)的?地点|甲方(?:安排|指定)的?地点|任意地点|不限地点|根据公司需要确定)"):
            self.add("LCR004", "高", "工作内容和工作地点", "工作地点约定为“全国/项目所在地/公司指定地点”，范围过宽",
                     "将工作地点约定为“%s”，缺乏可合理预期的地域范围。仲裁与审判实践中可能被认定为约定不明或用人单位借此不合理调动，调岗调地仍需遵循合理性原则；若劳动者拒绝异地调动，用人单位管理易陷入被动。" % m.group(0)[:60],
                     "将工作地点明确到具体城市/行政区或合理业务区域（如“北京市海淀区及甲方在该市的其他办公场所”）；跨城市或项目派驻应另行约定条件、提前通知程序、期限、费用/差旅安排及返岗机制。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第十七条、第三十五条；《劳动合同法实施条例》第十四条（工作地点约定不明按实际履行地点确定）", confidence="中")
        for clause, block, m in self.matches(r"(?:甲方|公司)?(?:有权|可以)[^。；]{0,28}?(?:单方|随时|自行|任意)?(?:调整|变更|调动)(?:乙方)?(?:的)?(?:工作地点|工作岗位|岗位|工作内容|工作部门)"):
            sent = _sent(block.text, m.start())
            if re.search(r"协商一致|协商并书面|书面确认|合理性|同城|同职级|同序列|明显降低", sent):
                continue
            self.add("LCR004", "高", "工作内容和工作地点", "赋予甲方单方、无边界调岗调地权",
                     "条款“%s”未限定调整事由、合理性边界、协商或通知程序。单方任意调岗、跨城市调动可能被认定为变相变更劳动合同或迫使劳动者离职，劳动者可主张违法解除赔偿或要求继续履行原合同；也是高频败诉点。" % sent[:80],
                     "改为区分合理调整与重大变更：同城、同职级/同序列、职责相近且不明显降低劳动条件和薪酬的，可依据依法制定并公示的制度通知实施；跨城市、明显扩大通勤、明显降薪或岗位性质实质变化的，应协商一致并书面确认。同时限定调整事由（生产经营需要、组织架构调整、能力/绩效等）与合理性原则。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第三十五条（变更劳动合同应协商一致并采用书面形式）；《劳动合同法》第十七条", confidence="高")

    # ---- LCR005 / HFR001 / HFR013 工时 ----
    def check_hours(self) -> None:
        if not re.search(r"标准工时|综合计算工时|不定时工作制|工作时间|工时制度|每日工作|每周工作", self.all_text):
            status, val, c, b = self.field(r"(?:工时制度|工作时间|工时)")
            if status == "blank":
                self.pending_add("工时制度及工作时间待填", "签署前明确工时制度（标准/综合计算/不定时）及每日、每周工作时间或排班规则。", c)
            else:
                self.add("LCR005", "高", "工作时间和休息休假", "未约定工时制度及工作时间",
                         "合同未约定工时制度、每日/每周工作时间或休息安排。工时与休息休假属于劳动合同必备条款；缺失将导致加班认定、加班费计算及休息权保障缺乏依据。",
                         "明确实行标准工时制（每日不超过8小时、每周不超过40小时）或经依法批准的综合计算工时/不定时工作制；约定休息日、法定节假日、年休假及加班审批/认定规则。",
                         legal_basis="《劳动合同法》第十七条（工作时间和休息休假）；《劳动法》第三十六条、第三十八条、第四十一条、第四十四条", confidence="高")
        for clause, block, m in self.matches(r"(?:综合计算工时|不定时工作制|不定时工时)"):
            ct = clause.text
            if not re.search(r"批准|审批|许可|劳动行政部门|劳动保障行政部门", ct):
                self.add("HFR001", "高", "工作时间和休息休假", "约定综合计算工时/不定时工作制但未以行政审批为前提",
                         "合同约定或拟适用“%s”，但所在条款未写明经劳动行政部门批准及适用岗位、执行周期。特殊工时须经审批并限定岗位范围，未经审批直接适用，超出标准工时的部分仍可能被认定为加班，用人单位需补付加班费并面临行政处罚。" % m.group(0),
                         "改为：甲方经劳动行政部门批准对乙方岗位实行综合计算工时/不定时工作制的，按批准文件及依法制定并公示的制度执行；未获批准的，按标准工时制执行并依法支付加班费。明确适用的岗位、计算周期、排班与休息安排。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动法》第三十九条；《关于企业实行不定时工作制和综合计算工时工作制的审批办法》（劳部发〔1994〕503号）", confidence="高")
        # 轮班夜班
        for clause, block, m in self.matches(r"(?:服从|接受|须按|应服从)[^。；]{0,16}?(?:排班|轮班|夜班|值班|倒班|临时调班)|(?:轮班|夜班|值班|倒班)[^。；]{0,12}?(?:安排|工作制|津贴)"):
            ct = clause.text
            if not re.search(r"周期|休息日|休息时间|调休|加班费|加班认定|补偿|排班表|轮班周期", ct):
                self.add("HFR013", "中", "工作时间和休息休假", "轮班/夜班/值班安排缺少周期、休息调休或加班认定规则",
                         "条款要求乙方服从排班/轮班/夜班/值班，但未说明排班周期、休息日安排、夜班或值班补偿口径、调休规则与加班认定程序。发生加班费或休息权争议时，用人单位难以举证已依法安排休息或补偿。" % (),
                         "补充排班周期、每月休息天数、夜班/值班津贴或调休规则、加班申请与确认程序；对综合计算工时或不定时岗位写明经审批后适用，并将排班制度依法公示或告知乙方。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动法》第三十六条、第三十八条、第四十一条、第四十四条；《劳动合同法》第四条、第十七条", confidence="中")
        for clause, block, m in self.matches(r"每月休息(?:[0-3]|四)天|月休(?:[0-3]|四)天|单休(?:制)?"):
            self.add("LCR005", "中", "工作时间和休息休假", "休息休假安排可能不足（单休/月休偏少）",
                     "条款约定“%s”。在标准工时制下，用人单位应保证劳动者每周至少休息一日且每周工作时间不超过40小时；单休或月休天数偏少时，超出部分需依法认定为加班并支付加班费或安排补休。" % m.group(0),
                     "核对每日/每周工时：如每周工作超过40小时，调整排班或依法支付加班费/安排补休；明确休息日、法定节假日及带薪年休假安排。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动法》第三十六条、第三十八条、第四十一条、第四十四条；《国务院关于职工工作时间的规定》第三条", confidence="中")

    # ---- LCR006 劳动报酬 ----
    def check_remuneration(self) -> None:
        if not re.search(r"劳动报酬|工资|薪酬|薪资", self.all_text):
            self.add("LCR006", "高", "劳动报酬", "未约定劳动报酬",
                     "合同未约定工资标准、支付周期或支付方式。劳动报酬属于劳动合同必备条款，缺失时按集体合同/同工同酬/最低工资等规则确定，用人单位将失去薪酬约定主动权并易引发争议。",
                     "增加劳动报酬条款：工资结构、月工资标准、支付日期与方式、绩效/提成/奖金计算依据、加班工资基数、试用期工资及代扣代缴事项。",
                     legal_basis="《劳动合同法》第十七条（劳动报酬）；第三十条（用人单位应当按照劳动合同约定和国家规定及时足额支付劳动报酬）", confidence="高")
        for pat, lvl, title, expl, sug, rule in [
            (r"(?:工资|劳动报酬|薪酬)(?:中)?(?:已|已经)?(?:包含|包括)[^。；]{0,12}?加班(?:费|工资)?", "高", "工资已包含加班费/加班费包含在工资中",
             "条款约定工资已包含加班费或不再另付加班费。该约定可能规避法定加班工资支付义务，若实际存在加班，仍可能被认定需补足加班费，并引发劳动监察风险。",
             "删除“工资已包含加班费”的表述；明确正常工作时间工资与加班工资分别计算，加班工资基数按依法制定并公示的薪酬制度或当地规定确定；确有加班的依法支付或安排补休。", "LCR006"),
            (r"(?:不再|无需|无须|不)(?:另(?:行)?|再)?支付[^。；]{0,8}?加班(?:费|工资)?", "高", "约定不支付加班费",
             "条款约定不支付加班费，违反加班工资的强制性规定；即使约定“自愿加班”或“包干”，法定加班工资仍可能被支持，并可能被劳动监察责令补发。",
             "删除该表述；明确依法安排补休或支付加班工资；如需实行特殊工时，须依法申请审批并限定适用岗位。", "LCR006"),
            (r"(?:押|压)\s*\d+\s*(?:个月|天)\s*工资|(?:年底|年终|项目(?:结束|完成)后)[^。；]{0,15}?(?:一次性)?(?:结算|支付|发放)(?:工资|薪酬|报酬)", "中", "工资支付周期/压工资风险",
             "条款约定压工资、押金式扣留或年底/项目结束后一次性结算工资，可能违反工资应按月足额支付的规定，导致拖欠工资、劳动者被迫解除并主张经济补偿的风险。",
             "改为按月以货币形式支付工资，明确每月发薪日；绩效、提成、年终奖等浮动部分单独约定计算口径、确认周期与发放时间，不得以“年底统一结算”替代正常工资支付。", "LCR006"),
            (r"(?:绩效(?:工资|奖金)?|提成|奖金)[^。；]{0,20}?(?:由甲方(?:单方)?(?:决定|确定|核定)|以甲方(?:最终)?解释为准|甲方有权(?:随时)?调整|不设标准|另行通知)", "中", "绩效/奖金/提成由甲方单方决定或标准不明",
             "条款将绩效、奖金或提成的计算与发放交由甲方单方决定，缺少明确标准、考核程序或计算口径。发生争议时，该部分可能被认定为工资组成部分，用人单位需承担举证责任；也可能因排除劳动者主要权利而受质疑。",
             "明确绩效/提成/奖金的计算基数、比例、考核指标、统计与发放周期、发放条件及调整机制，并衔接依法制定并公示的薪酬绩效制度；避免“由甲方单方决定”“以甲方解释为准”。", "LCR006"),
        ]:
            for clause, block, m in self.matches(pat):
                self.add(rule, lvl, "劳动报酬", title, expl,
                         sug, clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动合同法》第三十条、第三十一条；《劳动法》第四十四条、第五十条（工资应当以货币形式按月支付给劳动者本人，不得克扣或者无故拖欠）", confidence="高" if lvl == "高" else "中")
        for clause, block, m in self.matches(r"(?:以|按)(?:月)?(?:基本)?工资[^。；]{0,15}?为(?:加班(?:工资)?)?基数"):
            self.add("LCR006", "低", "劳动报酬", "加班工资基数直接写死为月工资，可能固化计算标准",
                     "条款将加班工资基数直接约定为具体月工资数额（“%s”）。该约定在后续调薪、岗位变动或绩效占比变化时可能固化加班费计算标准，增加加班费争议与成本；且低于当地最低工资时应以最低工资为基数。" % m.group(0),
                     "不在劳动合同中写死加班工资基数；改为按依法制定并公示的薪酬/考勤/加班审批制度及当地规定确定正常工作时间工资作为基数，并明确工资构成。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动法》第四十四条；《工资支付暂行规定》第十三条", confidence="中")
        # 支付日期缺失/空白
        paydate_field = self.field(r"(?:工资支付日期|发薪日|支付日期|工资发放日)")
        if paydate_field[0] == "blank":
            self.pending_add("工资支付日期/发薪日待填", "签署前填写每月发薪日（遇节假日顺延或提前的安排一并明确）。", paydate_field[2])
        elif not re.search(r"每月[^。；]{0,8}?日(?:前|之前)?[^。；]{0,12}?(?:支付|发放)|(?:于)?每月\s*_{1,8}\s*日(?:前|之前)?[^。；]{0,12}?(?:支付|发放)|发薪日|支付周期", self.all_text):
            self.add("LCR006", "中", "劳动报酬", "未明确工资支付日期/支付周期",
                     "合同未明确工资支付日期（或支付周期）。工资应按月以货币形式支付，未约定发薪日易导致延迟支付争议及“未及时足额支付”被迫解除风险。",
                     "增加：甲方每月____日前以货币/银行转账方式支付乙方上一工资周期工资；如遇法定节假日或休息日，可提前至最近工作日支付。",
                     clause=None, block=None, quote="", legal_basis="《劳动法》第五十条；《劳动合同法》第三十条；《工资支付暂行规定》第七条", confidence="中")
        # 工资金额空白
        sal_field = self.field(r"(?:月工资标准|工资标准|月工资|基本工资|月薪)")
        if sal_field[0] == "blank":
            self.pending_add("工资金额待填", "签署前填写明确的月工资数额及构成，不得留空或仅写“面议”。", sal_field[2])
        elif sal_field[0] == "missing" and not re.search(r"\d[\d,，]*(?:\.\d+)?\s*元|工资结构|工资标准|月工资", self.all_text):
            self.add("LCR006", "高", "劳动报酬", "未明确工资金额或计算方式",
                     "合同未载明具体工资金额、计算方式或工资结构。薪酬属于核心必备条款，模糊约定将导致按同工同酬/最低工资标准确定，并增加加班费、经济补偿基数争议。",
                     "明确工资结构（基本工资、岗位工资、绩效等）及月工资标准；计件/提成/年薪制写明计算方式与依据文件；不得仅写“面议”“按公司制度”。",
                     clause=None, block=None, quote="", legal_basis="《劳动合同法》第十七条、第十八条（劳动报酬约定不明确的补充确定规则）", confidence="高")

    # ---- LCR010 违约责任 ----
    def check_breach(self) -> None:
        for pat, lvl, title, expl, sug in [
            (r"(?:收取|交纳|缴纳|交付|提供|收取乙方)[^。；]{0,12}?(?:押金|风险抵押金|服装费|入职费|担保金|保证金)|(?:押金|风险抵押金|服装费|入职费|担保金)[^。；]{0,10}?(?:元|人民币)", "高", "向劳动者收取押金、保证金、服装费等",
             "合同约定向劳动者收取押金、保证金、服装费、入职费或担保金。用人单位招用劳动者，不得要求劳动者提供担保或者以其他名义向劳动者收取财物，该约定违法，可能被责令退还并处罚款。",
             "删除收取押金/保证金/服装费/培训费/入职费的约定；工装、设备等按甲方依法制定并公示的制度管理，离职时按约定归还。"),
            (r"(?:迟到|早退|旷工|请假|未打卡|漏打卡)[^。；]{0,20}?(?:罚款|扣(?:除|发|减)?\s*(?:人民币)?\d+\s*元|按[^。；]{0,8}?倍扣)|(?:处以|给予)[^。；]{0,10}?罚款", "中", "对劳动者设定罚款/扣工资条款",
             "合同对迟到、早退、旷工等设定罚款或固定金额扣工资。用人单位不享有对劳动者的罚款权，直接“罚款”或从工资中扣款缺乏法律依据；因劳动者过错造成经济损失的，可按实际损失依法主张赔偿，并保留程序与证据。",
             "删除“罚款”表述；改为依法制定并公示的绩效考核、考勤管理与纪律处分制度；因劳动者本人原因造成经济损失的，约定按实际损失依法赔偿，每月扣除部分不超过当月工资的20%且剩余工资不低于当地最低工资标准。"),
            (r"未提前(?:三十|30)\s*日[^。；]{0,15}?(?:通知|提出|书面)[^。；]{0,25}?(?:违约金|赔偿(?:金)?\s*(?:人民币)?\d|支付[^。；]{0,10}?个月工资)", "高", "约定劳动者未提前通知离职的违约金/固定赔偿",
             "合同约定劳动者未提前30日通知离职即需支付违约金或固定赔偿。除专项培训服务期和竞业限制两种法定情形外，用人单位不得与劳动者约定由劳动者承担违约金；以“赔偿”名义约定固定金额亦可能被认定为变相违约金而不获支持。",
             "删除违约金/固定赔偿约定；如劳动者未提前通知离职造成实际损失，约定按实际损失依法承担赔偿责任并明确损失举证；同时保留依法追偿的权利。"),
            (r"(?:旷工|无故旷工|连续旷工)[^。；]{0,15}?(?:视为|按|属于)?[^。；]{0,8}?自动离职[^。；]{0,20}?(?:不予结算|不支付|扣发|没收)[^。；]{0,8}?(?:工资|报酬)", "高", "旷工即视为自动离职并扣发工资",
             "条款约定旷工即视为自动离职并扣发工资。劳动关系解除需依法通知并说明理由，“自动离职”不当然产生解除效力；以旷工为由扣发已提供劳动对应的工资缺乏依据。",
             "删除“自动离职+扣发工资”约定；按依法制定并公示的考勤与奖惩制度处理旷工：可依严重违纪程度依法解除并通知工会，但应依法结算已提供劳动对应的工资。"),
            (r"(?:因乙方(?:故意或重大过失)?(?:原因)?)?[^。；]{0,10}?损失[^。；]{0,15}?(?:按|照)?(?:双倍|三倍|二倍|2倍|3倍|两倍)[^。；]{0,8}?(?:赔偿|承担|计算)|(?:赔偿|承担)[^。；]{0,10}?(?:不低于|至少|最低)(?:人民币)?\d[\d,，]*\s*元", "中", "约定固定倍数/最低金额赔偿，脱离实际损失",
             "条款约定按损失的双倍/三倍或固定最低金额赔偿，未以实际损失、过错程度和因果关系为基础。此类约定可能被认定为变相违约金或惩罚性条款而不获支持，也容易引发争议。",
             "改为：因乙方故意或重大过失给甲方造成实际损失的，应依法承担赔偿责任；赔偿范围以实际损失为限，甲方承担举证责任，并保留依法制定并公示的制度与程序。"),
        ]:
            for clause, block, m in self.matches(pat):
                quote = _quote(block.text, m.start(), m.end())
                self.add("LCR010", lvl, "违约责任", title, expl, sug, clause=clause, block=block, quote=quote,
                         revised_text="",
                         legal_basis="《劳动合同法》第九条（不得要求提供担保或以其他名义收取财物）、第二十五条（除服务期与竞业限制外不得约定由劳动者承担违约金）、第九十条（劳动者违反本法规定解除劳动合同或违反保密义务/竞业限制给用人单位造成损失的应承担赔偿责任）；《工资支付暂行规定》第十六条", confidence="高" if lvl == "高" else "中")
        # 试用期/培训费 reimbursement
        for clause, block, m in self.matches(r"(?:试用期(?:内)?(?:离职|辞职|解除)[^。；]{0,18}?(?:培训费|服装费|招聘费|更衣费)|(?:培训费|服装费|招聘费)[^。；]{0,15}?(?:从工资中扣除|由乙方承担))"):
            self.add("LCR010", "中", "违约责任", "约定试用期离职或离职时由劳动者承担培训费/服装费/招聘费",
                     "条款约定劳动者在试用期离职或离职时承担培训费、服装费、招聘费或从工资中扣除。用人单位仅可就专项培训费用约定服务期违约金（且不超过实际培训费用及未履行部分分摊），一般入职培训、招聘费用不得转由劳动者承担。",
                     "删除一般培训费、服装费、招聘费由劳动者承担的约定；如提供专项培训并约定服务期，另行签订培训服务期协议，违约金不超过实际培训费用及未履行部分分摊额。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第二十二条、第二十五条；《工资支付暂行规定》第十五条、第十六条", confidence="高")

    # ---- LCR011 / HFR005 / HFR009 解除 ----
    def check_termination(self) -> None:
        for clause, block, m in self.matches(r"(?:兼职|双重劳动关系|与其他(?:用人)?单位(?:建立|存在)?劳动关系)[^。；]{0,30}?(?:一经发现|一旦发现|立即|当然|自动|直接)[^。；]{0,10}?(?:解除|终止|辞退)"):
            self.add("LCR011", "高", "劳动合同解除、变更、终止", "约定兼职/双重劳动关系一经发现即解除",
                     "条款将劳动者兼职或与其他单位建立劳动关系约定为“一经发现即解除”，未限定为“对完成本单位工作任务造成严重影响”或“经用人单位提出拒不改正”。超出法定即时解除情形，可能构成违法解除并承担赔偿金。",
                     "改为：乙方同时与其他用人单位建立劳动关系，对完成甲方工作任务造成严重影响，或者经甲方提出后拒不改正的，甲方可依法解除劳动合同。并保留依法制定并公示的兼职申报/利益冲突制度。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第三十九条第（四）项、第四十八条、第八十七条（违法解除赔偿金）", confidence="高")
        for clause, block, m in self.matches(r"(?:不胜任(?:工作)?|不能胜任(?:工作)?|绩效(?:考核)?(?:不合格|不达标|不称职)|末位淘汰|考核末位)[^。；]{0,30}?(?:严重违纪|严重违反|即时解除|直接解除|立即解除|解除(?:劳动)?合同|辞退)"):
            sent = _sent(block.text, m.start())
            if re.search(r"不(?:直接|得|以|将|作为|视为|认定|构成)|并非|不得[^。；]{0,6}(?:认定|作为|视为)", sent):
                continue
            if re.search(r"经培训或者调整工作岗位后?仍不能胜任|经培训或调岗后仍不能胜任|仍不能胜任", sent) and not re.search(r"严重违纪|严重违反|直接解除|立即解除", sent):
                continue
            self.add("HFR005", "高", "劳动合同解除、变更、终止", "将不胜任工作/绩效不合格直接包装为严重违纪或即时解除",
                     "条款“%s”未区分“不能胜任工作”的非过失性解除路径（需经培训或调岗，仍不能胜任的，提前30日书面通知或额外支付一个月工资并支付经济补偿）与严重违纪的即时解除路径。直接以绩效不合格/不胜任解除，构成违法解除的风险极高。" % sent[:90],
                     "删除将不胜任/绩效不合格/末位淘汰直接列为严重违纪或即时解除的表述；按《劳动合同法》第四十条第二项执行：先培训或调岗，仍不能胜任的提前30日通知或额外支付一个月工资，并依法支付经济补偿；绩效制度应经民主程序制定并公示，考核指标客观且保留申诉复核。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四十条第（二）项、第四十六条、第四十七条、第四十八条、第八十七条；《劳动合同法实施条例》第十九条", confidence="高")
        for clause, block, m in self.matches(r"(?:怀孕|孕期|产期|哺乳期|女职工三期)[^。；]{0,25}?(?:解除|辞退|终止|降薪|调岗|不续签)"):
            sent = _sent(block.text, m.start())
            if re.search(r"不得|禁止|依法保护|保护", sent) and not re.search(r"可以|有权|直接|立即", sent):
                continue
            self.add("LCR011", "高", "劳动合同解除、变更、终止", "对孕期/产期/哺乳期女职工约定解除、降薪或调岗",
                     "条款“%s”涉及对“三期”女职工的解除、降薪、调岗或不续签。法律对孕期、产期、哺乳期女职工实行特殊保护，用人单位不得依据无过失性辞退或经济性裁员解除，合同期满应顺延至相应情形消失；违法解除需支付赔偿金或恢复劳动关系。" % sent[:90],
                     "删除该表述；按法定特殊保护执行：三期女职工合同期满顺延，确需调整岗位应与女职工协商一致并书面确认，不得降低工资待遇。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四十二条、第四十五条；《女职工劳动保护特别规定》第五条、第六条", confidence="高")
        for clause, block, m in self.matches(r"违法解除[^。；]{0,30}?(?:赔偿(?:金)?|补偿)[^。；]{0,25}?(?:按|依据|根据|按照)(?:本(?:合同|协议)|双方(?:另行)?约定|公司(?:的)?(?:制度|规定)|内部(?:规定|制度))"):
            ct = clause.text
            if re.search(r"法定|法律规定|依法支付|依照法律规定", ct):
                continue
            self.add("HFR009", "中", "劳动合同解除、变更、终止", "违法解除/终止赔偿金约定按协议或内部标准确定",
                     "条款将甲方违法解除或终止劳动合同的赔偿金约定为“按本合同/双方另行约定/公司制度”确定。违法解除赔偿金为法定标准（经济补偿标准的二倍），不得通过约定或内部制度降低；该类约定可能被认定无效，并仍按法定标准支付。" % (),
                     "删除该约定，改为：甲方违反法律规定解除或者终止劳动合同的，应当依照《劳动合同法》第八十七条、第四十七条规定的经济补偿标准的二倍向乙方支付赔偿金。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四十七条、第四十八条、第八十七条（违法解除赔偿金为经济补偿标准的二倍）", confidence="高")
        for clause, block, m in self.matches(r"未(?:办理|完成)?(?:工作)?交接[^。；]{0,25}?(?:拒付|暂扣|扣发|不发|缓发|不予支付|取消)[^。；]{0,10}?(?:工资|报酬|经济补偿)"):
            self.add("LCR011", "高", "劳动合同解除、变更、终止", "以未办理工作交接为由拒付/扣发工资或经济补偿",
                     "条款约定未办理交接即可拒付、扣发工资或经济补偿。工资是劳动者已提供劳动的对价，不得以未交接为由拒付；经济补偿应在办结工作交接时支付，但不得以此为由全部拒付或长期拖延。该约定可能构成克扣工资并引发被迫解除或监察投诉。",
                     "改为：乙方应按约定办理工作交接；甲方依法结算工资，经济补偿在乙方按照约定办结工作交接时支付；因未交接造成的实际损失，甲方可依法另行主张赔偿并承担举证责任。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第五十条（工资结清、经济补偿支付与交接）、第三十条；《工资支付暂行规定》第九条；《劳动合同法》第八十九条（未出具解除/终止证明造成损害的赔偿）", confidence="高")

    # ---- HFR002 绩效考核 ----
    def check_performance(self) -> None:
        for clause, block, m in self.matches(r"(?:绩效(?:考核)?(?:结果|不合格|不达标)?|考核(?:结果|不合格)?)[^。；]{0,30}?(?:调岗|调整岗位|降薪|降低薪酬|调整薪酬|调整工资|解除(?:劳动)?合同|辞退)|(?:绩效(?:考核)?(?:结果|不合格|不达标)?|考核(?:结果|不合格)?)[^。；]{0,22}?(?:作为|视为|认定为)[^。；]{0,10}?(?:不胜任(?:工作)?|不能胜任)"):
            sent = _sent(block.text, m.start())
            if re.search(r"不(?:直接|得|以|将|作为|视为|认定|构成)|并非|不得[^。；]{0,6}(?:认定|作为|视为)", sent):
                continue
            if re.search(r"协商一致|经培训|经调整工作岗位后|仍不能胜任", sent) and not re.search(r"直接|即可", sent):
                continue
            self.add("HFR002", "高", "绩效考核与调岗调薪", "绩效考核结果直接作为调岗、降薪或认定不胜任依据",
                     "条款“%s”将绩效考核结果直接作为调岗、降薪或认定不胜任工作的依据，但未说明绩效制度经民主程序制定并公示告知、考核指标客观可量化、员工有申诉复核权、调岗降薪的合理性边界。发生争议时，用人单位对考核结果的合法性、合理性及“不能胜任”承担举证责任，败诉风险高。" % sent[:95],
                     "改为：甲方依据依法制定并公示的绩效制度对乙方进行考核，考核指标应客观、可量化并向乙方告知；考核结果须经复核/申诉程序确认；确需依据考核结果调整岗位或薪酬的，应与乙方协商一致并书面变更；以不能胜任工作解除的，须先经培训或调岗，仍不能胜任时依法提前30日通知或额外支付一个月工资并支付经济补偿。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四条（规章制度民主程序与公示告知）、第三十五条（变更劳动合同协商一致）、第四十条第（二）项；《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》第四十四条", confidence="高")

    # ---- HFR003 / HFR004 / HFR006 / HFR007 / HFR008 / HFR010 / HFR011 / HFR012 / HFR015 ----
    def check_hfr(self) -> None:
        # HFR003 规章制度
        hfr003_specific = False
        for clause, block, m in self.matches(r"(?:无论|不论)[^。；]{0,15}?(?:是否)?(?:主动)?查阅[^。；]{0,18}?(?:约束|有效|遵守)|(?:员工|乙方)?自行查阅[^。；]{0,18}?(?:未查阅|未阅读|不知悉)[^。；]{0,12}?不影响|(?:一经)?(?:发布|公布|下发)(?:即|便)?(?:生效|有效|具有约束力)|(?:未查阅|未阅读)[^。；]{0,10}?(?:不构成|不影响)[^。；]{0,12}?(?:效力|约束力)"):
            hfr003_specific = True
            self.add("HFR003", "高", "规章制度", "以“发布即生效/员工自行查阅”替代公示告知义务",
                     "条款“%s”将规章制度生效或约束力建立在“发布即生效”“员工自行查阅、未查阅不影响效力”之上，将告知义务转嫁给劳动者。未依法公示或告知的规章制度不能作为用工管理依据，据此处分、解除或扣款可能被认定违法。" % _sent(block.text, m.start())[:90],
                     "删除“发布即生效/自行查阅”表述；明确制度经民主程序制定后，通过签收、培训、邮件、办公系统等合理方式公示或告知乙方，并保留签收与培训记录；乙方确认已阅读并遵守依法有效的规章制度。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四条（直接涉及劳动者切身利益的规章制度应经民主程序制定并公示或告知劳动者）；《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》第五十条", confidence="高")
        rules_ref = re.search(r"员工手册|规章制度|奖惩制度|考勤制度|培训考核制度|薪酬(?:绩效)?制度|人事制度", self.all_text)
        notice = re.search(r"公示|告知|签收|已阅读|民主程序|职工(?:代表)?大会|全体职工讨论", self.all_text)
        if rules_ref and not notice and not hfr003_specific:
            # find first block referencing rules as basis
            for clause, block, m in self.matches(r"规章制度|员工手册|奖惩制度|考勤制度|培训考核制度|薪酬(?:绩效)?制度"):
                sent = _sent(block.text, m.start())
                if not re.search(r"遵守|按照|依据|根据|违反|处分|解除|扣|考核|调岗|降薪|停岗|排班|培训", sent):
                    continue
                self.add("HFR003", "高", "规章制度", "以员工手册/规章制度作为管理依据，但全文未约定依法制定、公示或告知",
                         "合同多处引用“%s”作为遵守、处分、考核、调岗、解除或扣款依据，但全文未写明规章制度经民主程序制定并向劳动者公示或告知、由乙方签收确认。未经法定程序制定并公示的制度不能作为审理劳动争议案件的依据，据此管理易被认定违法。" % m.group(0),
                         "增加条款：甲方依法制定和修改员工手册、薪酬绩效、考勤、奖惩等规章制度，经职工代表大会或全体职工讨论、与工会或职工代表平等协商确定，并通过签收、培训、邮件或办公系统等方式向乙方公示或告知；乙方确认已阅读、理解并遵守依法有效的规章制度。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动合同法》第四条；《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》第五十条", confidence="高")
                break
        # HFR004 申诉逾期视为确认
        for clause, block, m in self.matches(r"(?:申诉|异议|提出异议|复核申请)[^。；]{0,20}?(?:\d+|[一二两三四五六七八九十]+)\s*(?:个工作日|日|天)内[^。；]{0,25}?(?:逾期|未提出|未申诉)[^。；]{0,15}?(?:视为|视同)(?:确认|认可|同意|无异议|放弃)"):
            if re.search(r"不影响[^。；]{0,20}?(?:仲裁|诉讼|依法主张|法定权利)", clause.text):
                continue
            self.add("HFR004", "中", "规章制度与权益", "内部申诉期限逾期即视为确认，可能排除劳动者法定救济权",
                     "条款“%s”约定劳动者对考核、处分或处置不认可须在短期内申诉，逾期视为确认或不得再异议，且未说明不影响其依法申请劳动仲裁、提起诉讼的权利。该类约定可能因排除劳动者法定权利而不产生约束力，也会削弱内部申诉程序的公信力。" % _sent(block.text, m.start())[:95],
                     "改为：乙方对考核结果或处分有异议的，可在收到通知后____个工作日内向甲方提出书面申诉，甲方应组织复核并书面反馈；逾期未申诉不影响乙方依法申请劳动仲裁或提起诉讼的权利。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四条；《劳动争议调解仲裁法》第二条、第二十七条；《民法典》第四百九十七条（排除对方主要权利的格式条款无效）", confidence="中")
        # HFR006 严重损失标准过低/过宽
        for clause, block, m in self.matches(r"(?:严重损失|重大损害|重大损失|严重损害)[^。；]{0,18}?(?:(?:人民币)?[1-9]\d{0,3}\s*元以下|[1-9]\d{0,3}\s*元(?:以上)?即|包括[^。；]{0,25}?(?:名誉|投诉|客户流失))|(?:造成|导致)[^。；]{0,10}?(?:经济)?损失[^。；]{0,6}?(?:人民币)?[1-9]\d{0,3}\s*元[^。；]{0,12}?(?:即|视为|属于|构成)[^。；]{0,8}?(?:严重|重大)"):
            self.add("HFR006", "中", "规章制度与权益", "“严重损失/重大损害”标准过低或过宽",
                     "条款“%s”以较低金额、间接损失或宽泛标准（如名誉影响、客户投诉）直接认定严重损失或严重违纪，缺少责任程度、证据标准和认定程序。据此解除劳动合同，法院/仲裁机构可能认定标准不合理、解除违法，用人单位需支付赔偿金。" % _sent(block.text, m.start())[:95],
                     "明确“重大损害/严重损失”的认定标准：以直接经济损失金额（结合企业规模合理确定，不宜过低）、责任程度、主观过错、证据标准及调查认定程序为依据；排除单纯名誉、投诉等不确定标准；保留乙方陈述申辩与工会程序。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第三十九条第（二）（三）项、第四条；《劳动合同法实施条例》第十九条", confidence="中")
        # HFR007 离职交接固定倍数
        for clause, block, m in self.matches(r"(?:未(?:办理|完成)?(?:工作)?交接|交接(?:不完整|未完成|不清)|拒不交接|不予交接)(?:[^。；]{0,30}?(?:赔偿|支付|承担)[^。；]{0,20}?(?:[一二两三四五六七八九十\d]+\s*倍|\d+\s*个月(?:平均)?工资|固定金额|\d+\s*万元)|[^。；]{0,25}?(?:[一二两三四五六七八九十\d]+\s*倍(?:的)?(?:月)?(?:平均)?工资|[一二两三四五六七八九十\d]+\s*倍|\d+\s*个月(?:平均)?工资|\d+\s*万元)[^。；]{0,12}?(?:赔偿|支付|承担))"):
            self.add("HFR007", "高", "离职交接与赔偿", "离职交接设定固定倍数/固定金额赔偿或惩罚性赔偿",
                     "条款“%s”对未办理或未完整交接约定固定倍数、固定金额或数月工资的赔偿，脱离实际损失、过错与因果关系。该约定可能被认定为变相违约金或惩罚性条款而不获支持，反而影响甲方就实际损失依法索赔。",
                     "删除固定倍数/固定金额赔偿；改为：乙方未按约定办理工作交接给甲方造成实际损失的，应依法承担赔偿责任（以实际损失为限并由甲方举证）；同时可约定暂缓出具离职证明/支付经济补偿的合法程序边界（不得扣发工资）。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第二十五条、第九十条；《民法典》第五百八十四条、第五百八十五条（违约金以实际损失为基础）", confidence="高")
        # HFR008 固定区间赔偿/变相违约金
        for clause, block, m in self.matches(r"(?:损失(?:无法|难以|不能)确定|无法确定损失|损失金额难以确定)[^。；]{0,30}?(?:按|赔偿|支付|承担)[^。；]{0,20}?(?:\d+\s*[-~至—–]\s*\d+\s*万|\d+\s*万元|固定金额)|(?:赔偿|承担)[^。；]{0,12}?(?:人民币)?\d+\s*[-~至—–]\s*\d+\s*万元(?:的)?(?:违约金|赔偿)?[^。；]{0,15}?(?:损失|交接|违纪|泄密|离职)"):
            self.add("HFR008", "高", "离职交接与赔偿", "约定固定区间赔偿/最低赔偿金额，属于变相违约金",
                     "条款“%s”在损失无法确定时按固定区间（如 1–10 万元）或固定金额赔偿，未以实际损失、过错和因果关系为基础。该约定可能被认定为变相违约金而不获支持，并可能被劳动者主张为排除其权利的格式条款。" % _sent(block.text, m.start())[:95],
                     "删除固定区间/固定金额赔偿；改为按实际损失赔偿，由甲方就损失金额、因果关系及乙方过错承担举证责任；确有需要可约定赔偿计算方式（如按直接损失据实结算），但不得设定最低赔偿额或惩罚性赔偿。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第二十五条、第九十条；《民法典》第五百八十四条、第五百八十五条", confidence="高")
        # HFR010 工资异议逾期视为认可
        for clause, block, m in self.matches(r"(?:工资(?:条|单)?|工资明细|结算单|考勤(?:记录|表)?|提成(?:结算)?单)[^。；]{0,25}?(?:\d+|[一二两三四五六七八九十]+)\s*(?:个工作日|日|天)内[^。；]{0,20}?(?:未|没有|未提出|未书面)[^。；]{0,10}?(?:异议|提出异议)[^。；]{0,15}?(?:视为|视同)(?:认可|确认|同意|无异议)"):
            if re.search(r"不影响[^。；]{0,20}?(?:仲裁|诉讼|依法主张)", clause.text):
                continue
            self.add("HFR010", "中", "劳动报酬", "工资/考勤/提成异议逾期即视为认可",
                     "条款“%s”约定劳动者收到工资条、结算单或考勤记录后若干日内未书面异议即视为认可，且未保留其依法主张工资、加班费、提成差额的权利。该约定可能因限制劳动者法定请求权而不产生约束力，也会加重甲方在工资支付与考勤记录上的举证责任。" % _sent(block.text, m.start())[:95],
                     "改为：甲方按月向乙方提供工资清单；乙方对工资金额有异议的，可在收到后____个工作日内向甲方人力资源部门提出，甲方应核查并书面反馈；逾期未提出异议不视为放弃依法主张劳动报酬的权利。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第三十条；《劳动争议调解仲裁法》第二十七条（劳动报酬争议仲裁时效）；《工资支付暂行规定》第六条（工资清单）", confidence="中")
        # HFR011 劳动争议解决机构错误
        for clause, block, m in self.matches(r"调解委员会[^。；]{0,15}?(?:申请)?仲裁|(?:直接)?向人民法院[^。；]{0,12}?申请[^。；]{0,6}?劳动(?:争议)?仲裁|劳动(?:争议)?仲裁委员会[^。；]{0,10}?起诉"):
            self.add("HFR011", "低", "劳动争议处理", "劳动争议解决机构或程序表述错误",
                     "条款“%s”对劳动争议处理机构/程序的表述不准确。劳动争议实行“协商—调解—劳动人事争议仲裁—人民法院诉讼”的前置仲裁程序，仲裁由劳动人事争议仲裁委员会受理，不应写成向调解委员会申请仲裁或直接向法院申请劳动仲裁。" % _sent(block.text, m.start())[:90],
                     "改为：双方因履行本合同发生争议的，应协商解决；协商不成的，可依法向有管辖权的劳动人事争议仲裁委员会申请仲裁；对仲裁裁决不服的，可依法向人民法院提起诉讼。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动争议调解仲裁法》第五条、第十七条（劳动争议仲裁委员会）、第四十七条、第四十八条", confidence="高")
        # HFR012 持证上岗资格失效直接解除
        for clause, block, m in self.matches(r"(?:执业证书|资格证书|上岗证|健康证|驾驶证|保安证|特种作业(?:操作)?证|从业资格|注册资格|执业资格|资质证书|营业执照|授权)[^。；]{0,25}?(?:失效|吊销|过期|未延续|未通过|被撤销|暂停|注销|被限制|取消)[^。；]{0,35}?(?:直接|立即|自动|当然|有权)?[^。；]{0,8}?(?:解除|终止|辞退|视为自动离职|按严重违纪|停发工资|不再支付工资)"):
            ct = clause.text
            if re.search(r"补正|限期|培训|调岗|调整(?:工作)?岗位|协商|非过失性|依法解除", ct) and not re.search(r"直接解除|立即解除|自动解除|按严重违纪", ct):
                continue
            self.add("HFR012", "高", "特殊岗位与持证上岗", "持证上岗资格失效直接解除/处分/停发工资",
                     "条款“%s”将执业证书、资格证、上岗证等失效、被暂停或未延续直接等同于严重违纪、即时解除或停发工资，未区分劳动者过错、是否限期补正、能否调岗培训及非过失性解除程序。资格异常原因可能不可归责于劳动者，直接解除构成违法解除风险高。" % _sent(block.text, m.start())[:95],
                     "改为分层处理：资格失效/异常时及时通知乙方并核查原因；因乙方过错且可补正的，给予合理补正期限；非因乙方过错或期限内未补正的，可协商调岗、培训或依法适用非过失性解除程序；暂停上岗期间的工资待遇及期限依法依制度明确，不得直接按严重违纪解除或停发工资。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第三十五条、第四十条第（二）（三）项、第四十八条、第八十七条；《劳动合同法》第四条", confidence="高")
        # HFR015 暂停上岗
        for clause, block, m in self.matches(r"(?:停岗|待岗|暂停上岗|停止排班|暂停授权|取消上岗资格|停止工作|离岗待查)"):
            ct = clause.text
            if re.search(r"期限|工资|工资待遇|生活费|培训|调岗|复核|调查|申辩|制度", ct):
                continue
            sent = _sent(block.text, m.start())
            if re.match(r"^(?:本合同)?(?:解除|终止)", sent):
                continue
            self.add("HFR015", "中", "特殊岗位与持岗上岗", "暂停上岗/停岗/待岗缺少适用条件、程序或期间待遇",
                     "条款“%s”约定甲方可暂停乙方上岗、停岗、待岗、停止排班或暂停授权，但未说明适用情形、调查/复核程序、期限、期间工资待遇及培训或调岗安排。该安排直接影响劳动者劳动报酬与工作权，缺乏边界时易被认定为变相降薪或违法解除的铺垫。" % sent[:95],
                     "补充：暂停上岗/待岗的适用情形与调查复核程序（听取乙方陈述申辩）、合理期限、期间工资待遇（按法律规定或依法制定并公示的制度执行，不低于当地最低工资/生活费标准）、以及培训、调岗或恢复上岗的条件；不得以停岗变相解除或长期停发工资。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动合同法》第四条、第三十五条；《工资支付暂行规定》第十二条（非因劳动者原因停工停产的工资支付）；《劳动法》第五十条", confidence="中")
        # 加班审批排除
        for clause, block, m in self.matches(r"未经(?:甲方)?(?:书面)?(?:审批|批准|同意)[^。；]{0,20}?(?:不(?:视为|认定|计算|支付)|不算|不属于|不当然认定)[^。；]{0,10}?加班(?:工资)?"):
            sent = _sent(block.text, m.start())
            if re.search(r"甲方(?:实际)?安排|事后确认|依法认定|甲方安排", sent):
                continue
            self.add("LCR005", "中", "工作时间与加班", "“未经审批不视为加班”排除了甲方实际安排或确认的加班",
                     "条款“%s”将未经审批的延时工作一律排除在加班之外。若甲方实际安排、要求或事后确认了加班，即使未履行审批手续，仍可能被认定为加班；该绝对化表述可能被认定无效，并增加加班费败诉风险。" % sent[:90],
                     "改为：加班应履行申请、审批、确认和记录程序；未经甲方安排、批准或事后确认的延时工作，不当然认定为加班；但甲方实际安排、要求或事后确认加班的，应依法认定并支付加班工资或安排补休。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《劳动法》第四十一条、第四十四条；《工资支付暂行规定》第十三条；《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》第四十二条", confidence="中")

    # ---- LCR009 法律引用 / LCR012 送达 / LCR013 生效 / LCR014 竞业 / LCR015 保密 ----
    def check_misc(self) -> None:
        # LCR009
        for clause, block, m in self.matches(r"《(?:中华人民共和国)?(?:经济合同法|合同法|民法通则|侵权责任法|物权法|担保法|婚姻法|继承法)》"):
            self.add("LCR009", "低", "法律引用", "引用已废止法律（%s）" % m.group(0),
                     "合同引用“%s”，该法已随《民法典》施行而废止。引用失效法律会影响合同条款的解释与适用，亦可能被质疑文本未经更新。" % m.group(0),
                     "更新为《中华人民共和国民法典》及现行有效的劳动法律法规；核对所引条文序号与内容。",
                     clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                     legal_basis="《中华人民共和国民法典》第一千二百六十条（施行与废止）", confidence="高")
        # LCR015 保密
        if not re.search(r"保密|商业秘密|保密信息", self.all_text):
            self.add("LCR015", "中", "保密条款", "未约定保密条款",
                     "合同未约定保密义务。对涉及技术信息、客户资料、经营数据或员工接触商业秘密的岗位，缺少保密约定将导致保密范围、期限与违约责任缺乏合同依据，发生泄密时维权举证困难（商业秘密的法定保护仍可主张，但举证要求更高）。",
                     "增加保密条款：明确保密信息范围（技术信息、经营信息、客户信息等）、保密期限（在职期间及离职后合理期间，商业秘密可至公开为止）、使用限制、例外情形、返还销毁及违约责任（按实际损失赔偿）。",
                     clause=None, block=None, quote="", legal_basis="《劳动合同法》第二十三条（保密义务与竞业限制）；《反不正当竞争法》第九条（商业秘密）", confidence="中")
        else:
            conf_blocks = [(c, b) for c, b in self.iter_body_blocks() if re.search(r"保密|商业秘密|保密信息", b.text)]
            if conf_blocks and not re.search(r"商业秘密|技术信息|经营信息|客户(?:信息|名单|资料)|技术资料|保密信息|保密范围|保密内容|下列信息|如下信息", "\n".join(b.text for _, b in conf_blocks)):
                c0, b0 = conf_blocks[0]
                m0 = re.search(r"保密|商业秘密", b0.text)
                self.add("LCR015", "中", "保密条款", "保密范围不明确",
                         "条款仅笼统提及保密义务，未界定保密信息范围、秘密等级、知悉人员或信息载体。发生争议时难以证明某项信息属于保密信息，也难以为员工划定行为边界。" % (),
                         "以列举+概括方式明确保密信息范围（技术方案、源代码、经营数据、客户名单、报价、薪酬等）及不属于保密信息的情形（已公开、合法持有、独立开发、依法披露），并约定返还/销毁与违约责任。",
                         clause=c0, block=b0, quote=_quote(b0.text, m0.start() if m0 else 0, m0.end() if m0 else 10),
                         legal_basis="《劳动合同法》第二十三条；《反不正当竞争法》第九条、第十七条", confidence="中")
            for clause, block, m in self.matches(r"违反[^。；]{0,10}?保密(?:义务|约定)?[^。；]{0,22}?(?:支付|承担|赔付|给予)[^。；]{0,12}?违约金"):
                self.add("LCR015", "中", "保密条款", "为保密义务约定违约金，可能不获支持",
                         "条款“%s”对违反保密义务约定违约金。《劳动合同法》第二十五条除服务期和竞业限制外，不允许约定由劳动者承担违约金；法院可能不予支持该违约金请求，建议以实际损失赔偿为主，并可约定损失计算参考因素。" % _sent(block.text, m.start())[:90],
                         "改为：乙方违反保密义务给甲方造成损失的，应依法承担赔偿责任；赔偿范围可包括直接损失、可得利益损失及合理维权费用（以实际损失为基础），并明确损失举证与计算方式。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动合同法》第二十五条、第九十条；《反不正当竞争法》第十七条", confidence="中")
        # LCR014 竞业限制
        nc_blocks = []
        for c, b in self.iter_body_blocks():
            if "竞业限制" not in b.text:
                continue
            if "竞业限制" in c.heading or re.search(r"竞业限制(?:期限|义务|补偿|违约金)|(?:经济)?补偿[^。；]{0,15}?竞业限制|竞业限制[^。；]{0,20}?(?:不得从事|不得入职|不得自营)", b.text):
                nc_blocks.append((c, b))
        if nc_blocks:
            nc_clauses = []
            for c, _ in nc_blocks:
                if c not in nc_clauses:
                    nc_clauses.append(c)
            nc_all = "\n".join(c.text for c in nc_clauses)
            c0, b0 = nc_blocks[0]
            m0 = re.search(r"竞业限制", b0.text)
            if re.search(r"(?:无需|无须|不支付|不再支付|不予支付|放弃)[^。；]{0,10}?(?:经济)?补偿", nc_all) or not re.search(r"(?:经济)?补偿", nc_all):
                self.add("LCR014", "中", "竞业限制", "约定竞业限制但未约定经济补偿或约定无需补偿",
                         "合同约定劳动者承担竞业限制义务，但未约定经济补偿金额、支付时间或约定无需支付补偿。竞业限制以用人单位按月给予经济补偿为对价；未约定补偿的，劳动者履行后可要求按法定标准（离职前十二个月平均工资的30%，且不低于当地最低工资）支付；用人单位三个月未支付的，劳动者可请求解除竞业限制约定。" if re.search(r"(?:无需|不支付|放弃)", nc_all) else "合同约定竞业限制，但未约定经济补偿金额与支付时间。缺少补偿对价将影响竞业限制条款的效力与执行力，劳动者亦可在用人单位三个月未支付补偿后请求解除。",
                         "明确竞业限制的人员范围（高级管理人员、高级技术人员和其他负有保密义务的人员）、行业/地域范围、期限（不超过二年）、经济补偿标准（建议不低于离职前十二个月平均工资的30%且不低于当地最低工资）、按月支付时间与方式、违约责任，以及甲方启动/解除竞业限制的通知机制。",
                         clause=c0, block=b0, quote=_quote(b0.text, m0.start() if m0 else 0, m0.end() if m0 else 10),
                         legal_basis="《劳动合同法》第二十三条、第二十四条；《最高人民法院关于审理劳动争议案件适用法律问题的解释（一）》第三十六条至第三十九条", confidence="中")
            for clause, block, m in self.matches(r"竞业限制[^。；]{0,30}?(?:全国|全球|所有行业|任何行业|全部行业|不限地域|不限范围)"):
                self.add("LCR014", "中", "竞业限制", "竞业限制范围约定过宽（全国/全球/所有行业）",
                         "条款“%s”将竞业限制范围扩张至全国/全球或所有行业，未与劳动者实际接触的商业秘密、经营区域和岗位职责相匹配。范围明显过宽可能被认定超出合理必要限度而不予支持或酌减。" % _sent(block.text, m.start())[:90],
                         "限缩为与乙方实际知悉的商业秘密和经营区域相适应的行业、地域与竞争业务范围，并列明竞争企业/业务清单或界定标准；期限不超过二年。",
                         clause=clause, block=block, quote=_quote(block.text, m.start(), m.end()),
                         legal_basis="《劳动合同法》第二十四条（竞业限制的人员范围、范围与期限不得超过二年）", confidence="中")
            ym = re.search(r"(?:竞业限制|竞业禁止)[^。；]{0,50}?([三四五六七八九]|\d+)\s*年|([三四五六七八九]|\d+)\s*年[^。；]{0,30}?(?:竞业限制|竞业禁止)", nc_all)
            if ym:
                raw_y = ym.group(1) or ym.group(2)
                yr = cn_to_int(raw_y) if raw_y else None
                if yr and yr > 2:
                    self.add("LCR014", "中", "竞业限制", "竞业限制期限超过法定上限二年（约定约%s年）" % raw_y,
                             "条款约定竞业限制期限约%s年，超过《劳动合同法》第二十四条规定的最长二年。超过二年的部分无效，但约定过长仍会增加劳动者异议与条款整体被质疑的风险，并可能影响补偿支付安排。" % raw_y,
                             "将竞业限制期限调整为不超过二年（自劳动合同解除或终止之日起计算），并明确起止日期与补偿支付期间。",
                             clause=c0, block=b0, quote=b0.text[:150],
                             legal_basis="《劳动合同法》第二十四条（竞业限制期限不得超过二年）", confidence="高")
        # LCR012 送达
        if not re.search(r"送达|通知与送达|文书送达", self.all_text):
            self.add("LCR012", "低", "文书送达", "未约定文书送达条款",
                     "合同未约定通知与文书送达地址、方式及送达生效规则。解除、调岗、催告、制度告知等文书若无法有效送达，相关管理行为可能被认定未生效；约定送达地址亦有助于仲裁/诉讼文书送达。",
                     "增加送达条款：确认通讯地址、手机、电子邮箱；约定当面、邮寄、电子邮件/短信等送达方式及视为送达情形；明确地址变更通知义务（如变更后3日内书面告知），并约定劳动仲裁/诉讼文书按确认地址送达。",
                     clause=None, block=None, quote="", legal_basis="《劳动合同法》第五十条；《民法典》第一百三十七条、第四百六十五条；《民事诉讼法》关于送达与确认送达地址的规定", confidence="低")
        else:
            for clause, block, m in self.matches(r"送达[^。；]{0,40}?"):
                break
            if not re.search(r"变更[^。；]{0,25}?(?:通知|告知|书面)", self.all_text):
                c, b, m = next(((c, b, re.search(r"送达", b.text)) for c, b in self.iter_body_blocks() if re.search(r"送达", b.text)), (None, None, None))
                self.add("LCR012", "低", "文书送达", "送达条款未约定联系方式变更的通知义务",
                         "合同约定了送达方式，但未约定劳动者通讯地址、电话、电子邮箱变更时的通知义务及未通知的后果。劳动者变更联系方式后，甲方按原地址送达可能被认定未有效送达，增加管理风险。" % (),
                         "补充：乙方通讯地址、联系电话、电子邮箱等信息变更的，应自变更之日起3个工作日内书面通知甲方；未及时通知的，甲方按原确认信息发送即视为履行送达义务。",
                         clause=c, block=b, quote=_quote(b.text, m.start(), m.end()) if (b is not None and m) else "",
                         legal_basis="《民法典》第一百三十七条；《民事诉讼法》关于送达的规定", confidence="低")
            if not re.search(r"电子邮箱|电子邮件|邮箱", "\n".join(b.text for c, b in self.iter_body_blocks() if "送达" in b.text)):
                c, b, m = next(((c, b, re.search(r"送达", b.text)) for c, b in self.iter_body_blocks() if re.search(r"送达", b.text)), (None, None, None))
                self.add("LCR012", "低", "文书送达", "送达条款未明确电子邮箱/电子送达方式",
                         "合同送达条款未明确电子邮箱、短信或即时通讯等电子送达方式。对规章制度告知、工资清单、考勤确认等日常文书，缺少电子送达途径会增加纸质送达成本与举证难度。" % (),
                         "在送达条款中列明乙方确认的电子邮箱、手机号码及甲方企业邮箱/办公系统，约定通过上述方式发送即视为送达，并保留发送记录。",
                         clause=c, block=b, quote=_quote(b.text, m.start(), m.end()) if (b is not None and m) else "",
                         legal_basis="《民法典》第一百三十七条；《电子签名法》第十三条、第十四条（可靠的电子签名/数据电文）", confidence="低")
        # LCR013 生效
        if not re.search(r"签字|盖章|签章|生效", self.all_text):
            self.add("LCR013", "高", "合同生效", "未约定合同生效条件与签署要求",
                     "合同未约定生效条件、签字/盖章要求或签署日期。生效时间不明将影响劳动关系起算、工资社保起始及试用期计算。",
                     "增加：本合同自甲乙双方签字（盖章）之日起生效；双方签字盖章日期不一致的，以最后一方签署日期为准；并设骑缝签章。",
                     clause=None, block=None, quote="", legal_basis="《劳动合同法》第十六条（劳动合同由用人单位与劳动者协商一致，并经双方签字或者盖章生效）；《民法典》第四百九十条、第五百零二条", confidence="中")
        # pending: 签字日期 / 其他空白
        for pat, item, note in [
            (r"(?:签订|签署|签字)日期", "签订/签署日期待填", "签署时当场填写并核对与用工起始日、合同生效日的衔接。"),
            (r"^(?:甲方|乙方)[^：:\n]{0,12}[：:]\s*$", "签署栏待签章", "签署时由法定代表人或授权代表签字并加盖公章/合同专用章，核对授权与用印审批。"),
        ]:
            status, val, c, b = self.field(pat)
            if status == "blank":
                self.pending_add(item, note, c)
        # generic placeholders not yet captured
        if _PLACEHOLDER_ANY_RE.search(self.all_text) and not self.pending:
            self.pending_add("合同存在待填写空白/占位内容", "签署前逐项补齐主体、期限、岗位、地点、薪酬等空白栏位，并复核全文一致性。")

    # ---- EXTRA / 扩展风险 ----
    def merge_extra(self, extra: Any) -> int:
        items = extra.get("issues") if isinstance(extra, dict) else extra
        if not isinstance(items, list):
            raise ValueError("--extra 需为 issues 数组，或包含 issues 数组的对象")
        n_ext = sum(1 for i in self.issues if i["source"] == "analyst")
        added = 0
        for it in items:
            if not isinstance(it, dict):
                continue
            lvl = str(it.get("risk_level") or it.get("level") or "中").strip()
            lvl = {"高": "高", "中": "中", "低": "低", "HIGH": "高", "MEDIUM": "中", "LOW": "低", "P0": "高", "P1": "中", "P2": "低", "高风险": "高", "中风险": "中", "低风险": "低"}.get(lvl.upper() if lvl.isascii() else lvl, lvl if lvl in LEVELS else "中")
            q = str(it.get("original_excerpt") or it.get("quote") or "")
            pos = str(it.get("clause_position") or it.get("location") or "")
            clause = None
            if pos:
                for c in self.p.clauses:
                    if pos in c.heading or c.heading in pos or (c.heading.split(" ")[0] and c.heading.split(" ")[0] in pos):
                        clause = c
                        break
                if clause is None:
                    am = re.search(r"第\s*([" + _CN_NUM + r"\d]+)\s*条", pos)
                    if am:
                        num = cn_to_int(am.group(1))
                        clause = next((c for c in self.p.clauses if c.article_num == num), None)
            block = None
            pid = it.get("paragraph_id")
            if clause is not None:
                if pid:
                    block = next((b for b in clause.blocks if b.pid == pid), None)
                if block is None and q:
                    block = next((b for b in clause.blocks if q[:14] in b.text or q in b.text), None)
            if block is None and q:
                for c in self.p.clauses:
                    for b in c.blocks:
                        if q[:14] in b.text or q in b.text:
                            clause, block = c, b
                            break
                    if block is not None:
                        break
            if block is None and clause is not None and clause.blocks:
                block = clause.blocks[0]
            rule_id = str(it.get("rule_id") or "").strip()
            if not rule_id:
                n_ext += 1
                rule_id = "EXTENDED-%02d" % n_ext
            added += 1
            self.add(
                rule_id=rule_id, level=lvl, category=str(it.get("risk_type") or it.get("category") or "扩展风险"),
                title=str(it.get("risk_title") or it.get("title") or "审查人补充风险"),
                explanation=str(it.get("risk_analysis") or it.get("explanation") or it.get("risk_message") or ""),
                suggestion=str(it.get("revision_suggestion") or it.get("suggestion") or ""),
                clause=clause, block=block, quote=q or (block.text[:140] if block else ""),
                revised_text=str(it.get("revised_text_example") or it.get("revised_text") or ""),
                legal_basis=str(it.get("legal_basis") or ""),
                negotiation=str(it.get("negotiation") or ""),
                confidence=str(it.get("confidence") or "中"),
                source="analyst",
                clause_position=pos or (clause.heading if clause else "全文"),
                paragraph_id=pid or (block.pid if block else None),
                risk_message=str(it.get("risk_message") or it.get("risk_title") or it.get("title") or ""),
                risk_analysis=str(it.get("risk_analysis") or it.get("explanation") or ""),
                clause_title=str(it.get("clause_title") or it.get("category") or "扩展风险"),
            )
        return added

    # ---- 运行全部 ----
    def run(self, extra: Any = None) -> Dict[str, Any]:
        self.check_subjects()
        self.check_term_probation()
        self.check_social_insurance()
        self.check_work_location()
        self.check_hours()
        self.check_remuneration()
        self.check_breach()
        self.check_termination()
        self.check_performance()
        self.check_hfr()
        self.check_misc()
        extra_added = self.merge_extra(extra) if extra is not None else 0
        clause_order = {c.cid: i for i, c in enumerate(self.p.clauses)}
        # 按合同原文条款顺序排列；同一位置保持规则检查顺序（高→中→低不重排，保留原文顺序）
        self.issues.sort(key=lambda x: (clause_order.get(self._issue_clause_cid(x), 999), LEVEL_ORDER.get(x["risk_level"], 9)))
        for i, it in enumerate(self.issues, start=1):
            it["issue_id"] = "R%03d" % i
        counts = {k: sum(1 for x in self.issues if x["risk_level"] == k) for k in LEVELS}
        overall = "高" if counts["高"] else ("中" if counts["中"] else "低")
        return {
            "meta": {
                "engine_version": ENGINE_VERSION,
                "title": self.p.title,
                "source": self.p.source,
                "format": self.p.fmt,
                "reviewed_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "today": self.today.isoformat(),
                "party": self.party,
                "industry": self.industry or "未明确",
                "overall_risk": overall,
                "analyst_issues": extra_added,
                "disclaimer": "本报告基于所提供的劳动合同文本及审查日有效的中国大陆劳动法律法规作出，为合规审查意见与修改建议，不构成正式法律意见；涉及大规模裁员、集体协商、工伤/职业病、劳动争议诉讼或地方特殊口径的，请由执业律师复核。",
            },
            "checks": self.checks,
            "pending_items": self.pending,
            "issues": self.issues,
        }

    def _issue_clause_cid(self, issue: Dict[str, Any]) -> str:
        pos = issue.get("clause_position") or ""
        for c in self.p.clauses:
            if c.heading == pos:
                return c.cid
        return ""


# ---------------------------------------------------------------------------
# Markdown 报告
# ---------------------------------------------------------------------------
def _cell(text: Any) -> str:
    s = "" if text is None else str(text)
    return s.replace("|", "\\|").replace("\n", " ").replace("<br>", " ").replace("<br/>", " ").replace("<br />", " ").strip()


def _shorten(text: str, limit: int = 80) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _enterprise_advice(meta: Dict[str, Any], issues: List[Dict[str, Any]]) -> List[str]:
    tips = [
        "员工分类适配模板：按岗位性质（销售、技术研发、高管、医疗、工厂/门店、驻外外派）与用工形态（全日制、非全日制、劳务外包、实习、返聘）使用不同强化条款，避免用一份通用模板覆盖全部人员。",
        "合同期限与续签台账：建立固定期限合同到期提醒（到期前 30–60 日评估续签），并监控连续订立二次固定期限合同、连续工作满十年等无固定期限触发节点，避免逾期未续签形成事实劳动关系。",
        "规章制度三前提：涉及劳动者切身利益的制度须经民主程序制定、向劳动者公示或告知并保留签收/培训记录，再作为考核、处分、调岗、解除依据。",
        "地点与岗位弹性：在合同中明确初始工作地点与合理业务区域、调岗调地的合理性与协商边界；跨城市或外派应事先约定条件、期限、通知程序及差旅/驻外支持口径。",
        "离职交接与送达留痕：交接清单化、书面签收；解除/终止通知与经济补偿支付留痕；送达条款与员工信息变更登记联动，仲裁/诉讼送达地址确认书随入职材料签署。",
        "特殊岗位与持证管理：建立资格证书/上岗证/健康证等台账及到期提醒，资格异常时按“核查原因—限期补正—培训/调岗—依法处理”程序执行，避免直接按严重违纪解除。",
    ]
    if meta.get("party") == "乙方":
        tips.append("乙方（劳动者）视角：重点核对试用期、工资构成与发薪日、工时与加班、社保缴纳基数与起始月、竞业限制补偿、违约金/赔偿条款是否合法；签署前保留合同原件、工资条、考勤与工作沟通记录。")
    return tips


def _negotiation_advice(meta: Dict[str, Any], issues: List[Dict[str, Any]]) -> List[str]:
    highs = [i for i in issues if i["risk_level"] == "高"]
    mids = [i for i in issues if i["risk_level"] == "中"]
    lows = [i for i in issues if i["risk_level"] == "低"]
    party = meta.get("party", "甲方")
    adv: List[str] = []
    if party == "乙方":
        adv.append("必须争取删除或收窄（红线）：%s。涉及社保不缴/试用期不缴、押金罚款、违法违约金、违法解除赔偿按内部约定、固定倍数赔偿等违反强制性规定的条款，应要求删除并改为法定表述；不改不建议签署。" % ("；".join(i["rule_id"] + " " + i["risk_title"] for i in highs[:4]) if highs else "优先核对高风险项"))
        adv.append("可接受或可交换：竞业限制范围/补偿、绩效与提成规则、送达方式、轮岗/外派安排等，如对方在补偿标准（如竞业补偿不低于离职前12个月平均工资30%–50%）、范围限缩、程序保障上让步，可考虑接受；接受前应换取书面明确与制度公示。")
        adv.append("签署前动作：保留劳动合同原件（用人单位盖章、双方签字）、确认工资标准与发薪日写入合同、索要规章制度/员工手册签收件、核对社保公积金参保起始月、保留招聘承诺与岗位说明。")
    elif party in ("均势", "中立", "neutral"):
        adv.append("平衡型建议：优先修复违反强制性规定的条款（社保、押金罚款、违法违约金、违法解除赔偿），对双方违约责任、解除权、竞业限制补偿与范围作对称性设计，避免一方权利明显失衡。")
        adv.append("签署动作：双方对关键条款逐条确认并书面留痕；空白项补齐后再签署；对制度公示、岗位说明与考核标准共同确认。")
    else:
        adv.append("必须坚持的红线（不得让步）：%s。上述条款违法或无效风险高，即使对方以“员工同意”“行业惯例”要求保留，也应修改为法定表述；不得以现金补贴替代社保、不得试用期不缴社保、不得约定一般性违约金或固定倍数赔偿。" % ("；".join(i["rule_id"] + " " + i["risk_title"] for i in highs[:4]) if highs else "核对高风险项；本次未判定高风险事项仍应按法定底线执行"))
        adv.append("可谈判/可让步的边界：竞业限制范围与补偿（在法定底线内可按岗位敏感性协商，但不得低于法定补偿标准）、绩效与提成发放周期、外派/调岗的支持安排（按依法制定并公示的制度或双方协商，不得写成无条件的硬性福利义务）、送达方式与申诉程序。让步应换取劳动者对考核标准、岗位职责说明、竞业范围或保密范围的书面确认。")
        adv.append("签署前要补的留痕：①主体与紧急联系人信息补齐并核验身份证件；②岗位说明书/录用条件/绩效考核表由劳动者签收；③员工手册与规章制度公示、培训、签收记录；④工资结构、发薪日与扣款规则书面确认；⑤特殊岗位资格证照复印件与到期核验；⑥竞业限制启动/解除通知模板与补偿支付记录。")
        adv.append("模板管理：建议按岗位出台差异化模板并每年由法务/外部律师复核一次，结合最新地方裁审口径更新；对空白模板先完成合规修订再启用，避免“先发后补”。")
    if mids:
        adv.append("中风险项处置顺序：优先处理直接影响败诉风险与现金流的事项（如社保起算、试用期上限/工资、工时排班与加班认定、绩效考核调岗、工资支付日期、保密/竞业补偿），再处理程序性事项（送达、申诉、制度公示）。")
    if lows:
        adv.append("低风险项可作为定稿完善一并处理（送达、法律引用、争议解决机构表述等），不单独作为拒绝签署理由。")
    return adv


def render_markdown(result: Dict[str, Any], attachments: Optional[Dict[str, str]] = None) -> str:
    meta = result["meta"]
    issues = result["issues"]
    pending = result.get("pending_items") or []
    counts = {k: sum(1 for i in issues if i["risk_level"] == k) for k in LEVELS}
    overall = meta.get("overall_risk") or ("高" if counts["高"] else ("中" if counts["中"] else "低"))
    L: List[str] = []
    L.append("# 劳动合同审查报告")
    L.append("")
    L.append("> 适用范围：中国大陆劳动合同（全日制）。本报告基于所提供的合同文本及审查日有效的法律法规作出，为合规审查与修改建议，不构成正式法律意见；涉及集体裁员、工伤/职业病、劳动争议诉讼或地方特殊口径的，请由执业律师复核。")
    L.append("")
    L.append("## 一、核心结论")
    L.append("")
    L.append("| 项目 | 内容 |")
    L.append("| --- | --- |")
    L.append("| 合同名称 | %s |" % _cell(meta.get("title")))
    L.append("| 审查日期 | %s |" % _cell(meta.get("today")))
    L.append("| 审查立场 | %s |" % _cell(meta.get("party")))
    L.append("| 行业类型 | %s |" % _cell(meta.get("industry") or "未明确"))
    L.append("| 整体风险等级 | %s |" % LEVEL_TAG[overall])
    L.append("")
    if counts["高"]:
        verdict = "不建议按现状签署；应先完成全部高风险项修改，再签署或启用。"
    elif counts["中"]:
        verdict = "完成中风险项修改或取得书面确认后可签署；低风险项可在定稿时一并完善。"
    else:
        verdict = "未发现明确风险点，可按现状签署；签署前请补齐待确认事项并保留盖章原件。"
    L.append("**一句话结论**：%s" % verdict)
    L.append("")
    top = sorted(issues, key=lambda i: (LEVEL_ORDER.get(i["risk_level"], 9), 0))[:5]
    if top:
        L.append("**关键风险摘要**：%s" % "；".join("%s %s（%s，%s）" % (i["issue_id"], i["risk_title"], LEVEL_TAG[i["risk_level"]], i["clause_position"]) for i in top))
        L.append("")
    L.append("风险统计：高风险 %d 项、中风险 %d 项、低风险 %d 项；另有待确认/待填事项 %d 项。" % (counts["高"], counts["中"], counts["低"], len(pending)))
    L.append("")
    L.append("## 二、关键风险（精简版）")
    L.append("")
    if issues:
        L.append("| 编号 | 等级 | 风险要点 | 条款位置 |")
        L.append("| --- | --- | --- | --- |")
        for it in sorted(issues, key=lambda x: (LEVEL_ORDER.get(x["risk_level"], 9), 0))[:10]:
            L.append("| %s | %s | %s | %s |" % (it["issue_id"], LEVEL_TAG[it["risk_level"]], _cell(it["risk_title"]), _cell(it["clause_position"])))
        L.append("")
        L.append("（仅列前 10 项，完整明细按合同条款顺序见第三节。）")
    else:
        L.append("脚本未命中风险点；请结合审查范围完成语义复核，并确认待确认事项。")
    L.append("")
    L.append("## 三、完整审查明细")
    L.append("")
    L.append("### 1. 按合同条款顺序的风险问题")
    L.append("")
    if not issues:
        L.append("未发现规则命中的风险点。请确认：合同文本是否完整、附件/岗位说明书/薪酬制度是否已一并提供、是否存在扩展风险（如岗位特殊要求、行业监管口径）。")
        L.append("")
    for idx, it in enumerate(issues, start=1):
        L.append("#### 风险 %d｜%s｜%s" % (idx, LEVEL_TAG[it["risk_level"]], it["risk_title"]))
        L.append("")
        L.append("| 项目 | 内容 |")
        L.append("| --- | --- |")
        L.append("| 规则编号 | %s |" % _cell(it["rule_id"]))
        L.append("| 条款主题 | %s |" % _cell(it.get("clause_title") or it.get("risk_type")))
        L.append("| 风险等级 | %s |" % LEVEL_TAG[it["risk_level"]])
        L.append("| 原文位置 | %s |" % _cell(it["clause_position"]))
        L.append("| 原文摘要 | %s |" % _cell(it["original_excerpt"] or "（缺失性风险：全文未检测到，详见风险说明）"))
        L.append("| 风险说明 | %s |" % _cell(it["risk_analysis"] or it["risk_message"]))
        L.append("| 修改建议 | %s |" % _cell(it["revision_suggestion"]))
        if it.get("revised_text_example"):
            L.append("| 修改后文本示例 | %s |" % _cell(it["revised_text_example"]))
        if it.get("legal_basis"):
            L.append("| 法律依据 | %s |" % _cell(it["legal_basis"]))
        L.append("| 谈判边界 | %s |" % _cell(it.get("negotiation") or NEGOTIATION[it["risk_level"]]))
        L.append("| 来源/置信度 | %s / %s |" % ("规则引擎" if it.get("source") == "deterministic" else "审查人补充", _cell(it.get("confidence") or "中")))
        L.append("")
    L.append("### 2. 整体修改建议")
    L.append("")
    if counts["高"]:
        L.append("1. **先处理高风险项**：%s。这些条款涉及法定强制性规定或高频败诉点，应在签署/启用前完成修改，并由法务复核修改稿。" % "；".join(i["risk_title"] for i in issues if i["risk_level"] == "高")[:300])
    if counts["中"]:
        L.append("2. **再处理中风险项**：%s。建议按“主体与期限—薪酬与工时—考核与解除—保密竞业”顺序逐条修订，保持前后条款与附件一致。" % "；".join(i["risk_title"] for i in issues if i["risk_level"] == "中")[:300])
    if counts["低"] or not issues:
        L.append("3. **完善规范性事项**：补齐送达、法律引用、争议解决机构表述等细节；对空白模板先完成合规修订再启用，避免“带病”签署。")
    L.append("4. **联动核对**：修改期限、试用期、薪酬、岗位或竞业条款时，同步核对试用期上限、工资支付、解除条件、送达与附件；修改后建议重新运行一次审查，确认无新增矛盾。")
    L.append("5. **留痕管理**：所有修改以书面修订稿/补充协议确认并由双方签收；录用条件、岗位说明书、绩效考核表、员工手册签收记录与劳动合同一并归档。")
    L.append("")
    L.append("### 3. 谈判与签署建议")
    L.append("")
    for line in _negotiation_advice(meta, issues):
        L.append("- %s" % line)
    L.append("")
    L.append("## 四、其他合规提示")
    L.append("")
    for line in _enterprise_advice(meta, issues):
        L.append("- %s" % line)
    L.append("- **审查边界**：本报告仅基于所提供的合同文本，未核查未提供的附件、员工手册、薪酬制度、考勤记录、社保缴纳记录、资格证照与既有劳动争议；不包含税务、股权激励、竞业限制专项协议、劳务派遣/外包合规等专项意见。")
    L.append("- **个人数据保护**：合同中的身份证号、住址、紧急联系人等信息属于个人信息，收集与使用应遵循最小必要原则并履行告知同意；本报告及批注版请按内部保密制度管理，避免无关扩散。")
    L.append("")
    L.append("## 五、需用户确认或文本无法确定事项")
    L.append("")
    L.append("| 审查项 | 注意事项 |")
    L.append("| --- | --- |")
    if pending:
        for p in pending:
            L.append("| %s | %s |" % (_cell(p["item"]), _cell(p["note"])))
    else:
        L.append("| 无自动识别的空白待填项 | 仍请人工核对：主体信息、合同期限、岗位地点、工时、工资金额、发薪日、试用期、签署日期、附件与制度签收。 |")
    L.append("| 附件与配套文件 | 本报告仅审合同正文；请确认岗位说明书、录用条件、员工手册/规章制度、绩效考核制度、培训服务期协议、竞业限制协议、保密协议、送达地址确认书等配套文件是否齐备并已签收，其内容不得与正文冲突。 |")
    L.append("| 行业/地方口径 | 行业类型为“%s”；如涉及综合计算工时/不定时工作制审批、最低工资标准、社保公积金基数、竞业限制补偿地方口径等，请结合所在地最新规定与审批文件核对。 |" % _cell(meta.get("industry") or "未明确"))
    L.append("")
    L.append("## 六、附件下载")
    L.append("")
    L.append("| 文件 | 说明 |")
    L.append("| --- | --- |")
    if attachments:
        for name, desc in attachments.items():
            L.append("| %s | %s |" % (_cell(name), _cell(desc)))
    else:
        L.append("| 未提供 | 仅在生成对应文件后列示实际文件名与路径。 |")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Word 报告
# ---------------------------------------------------------------------------
def _set_font(run, size: float = 10.5, bold: bool = False, color=None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "宋体")
    if color:
        run.font.color.rgb = RGBColor(*color)


def write_docx_report(result: Dict[str, Any], output: Path, attachments: Optional[Dict[str, str]] = None) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Cm

    meta = result["meta"]
    issues = result["issues"]
    pending = result.get("pending_items") or []
    counts = {k: sum(1 for i in issues if i["risk_level"] == k) for k in LEVELS}
    overall = meta.get("overall_risk") or ("高" if counts["高"] else ("中" if counts["中"] else "低"))
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(2.2)
        sec.bottom_margin = Cm(2.2)
        sec.left_margin = Cm(2.3)
        sec.right_margin = Cm(2.3)
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(10.5)

    def para(text="", bold=False, size=10.5, color=None, align=None, after=4):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.line_spacing = 1.25
        if align is not None:
            p.alignment = align
        r = p.add_run(text)
        _set_font(r, size=size, bold=bold, color=color)
        return p

    def heading(text, level=1):
        p = doc.add_heading(level=level)
        r = p.add_run(text)
        _set_font(r, size=16 if level == 1 else 12.5, bold=True, color=(0x1F, 0x3A, 0x5F) if level == 1 else (0x2E, 0x54, 0x7A))
        p.paragraph_format.space_before = Pt(10 if level == 1 else 8)
        p.paragraph_format.space_after = Pt(5)
        return p

    def two_col_table(rows: List[Tuple[str, str]], bold_first: bool = True, size: float = 9.5) -> None:
        table = doc.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        for k, v in rows:
            cells = table.add_row().cells
            cells[0].width = Cm(3.1)
            cells[1].width = Cm(13.5)
            r0 = cells[0].paragraphs[0].add_run(k)
            _set_font(r0, size=size, bold=bold_first)
            r1 = cells[1].paragraphs[0].add_run(v)
            _set_font(r1, size=size)

    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = t.add_run("劳动合同审查报告")
    _set_font(tr, size=20, bold=True)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub.add_run(meta.get("title", ""))
    _set_font(sr, size=11, color=(0x55, 0x55, 0x55))
    para("适用范围：中国大陆劳动合同（全日制）。本报告为合规审查与修改建议，不构成正式法律意见；重大事项请由执业律师复核。", size=9, color=(0x66, 0x66, 0x66), after=8)

    heading("一、核心结论", 1)
    if counts["高"]:
        verdict = "不建议按现状签署；应先完成全部高风险项修改，再签署或启用。"
    elif counts["中"]:
        verdict = "完成中风险项修改或取得书面确认后可签署；低风险项可在定稿时一并完善。"
    else:
        verdict = "未发现明确风险点，可按现状签署；签署前请补齐待确认事项并保留盖章原件。"
    two_col_table([
        ("合同名称", str(meta.get("title"))),
        ("审查日期", str(meta.get("today"))),
        ("审查立场", str(meta.get("party"))),
        ("行业类型", str(meta.get("industry") or "未明确")),
        ("整体风险等级", LEVEL_TAG[overall]),
        ("一句话结论", verdict),
        ("风险统计", "高风险 %d 项、中风险 %d 项、低风险 %d 项；另有待确认/待填事项 %d 项。" % (counts["高"], counts["中"], counts["低"], len(pending))),
    ])
    top = sorted(issues, key=lambda i: LEVEL_ORDER.get(i["risk_level"], 9))[:5]
    if top:
        para("关键风险摘要：" + "；".join("%s %s（%s，%s）" % (i["issue_id"], i["risk_title"], LEVEL_TAG[i["risk_level"]], i["clause_position"]) for i in top), size=9.5)

    heading("二、关键风险（精简版）", 1)
    if issues:
        kt = doc.add_table(rows=1, cols=4)
        kt.style = "Table Grid"
        for i, h in enumerate(["编号", "等级", "风险要点", "条款位置"]):
            r = kt.rows[0].cells[i].paragraphs[0].add_run(h)
            _set_font(r, size=9.5, bold=True)
        for it in sorted(issues, key=lambda x: LEVEL_ORDER.get(x["risk_level"], 9))[:10]:
            cells = kt.add_row().cells
            for i, val in enumerate([it["issue_id"], LEVEL_TAG[it["risk_level"]], it["risk_title"], it["clause_position"]]):
                r = cells[i].paragraphs[0].add_run(val)
                _set_font(r, size=9)
    else:
        para("脚本未命中风险点；请结合审查范围完成语义复核，并确认待确认事项。")

    heading("三、完整审查明细", 1)
    heading("1. 按合同条款顺序的风险问题", 2)
    if not issues:
        para("未发现规则命中的风险点。请确认合同文本完整性、附件与配套制度、是否存在扩展风险。")
    for idx, it in enumerate(issues, start=1):
        color = {"高": (0xB0, 0x1C, 0x1C), "中": (0xB4, 0x6A, 0x00), "低": (0x2B, 0x5C, 0x8A)}.get(it["risk_level"], (0, 0, 0))
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(3)
        hr = hp.add_run("风险 %d｜%s｜%s" % (idx, LEVEL_TAG[it["risk_level"]], it["risk_title"]))
        _set_font(hr, size=11.5, bold=True, color=color)
        rows = [
            ("规则编号", str(it["rule_id"])),
            ("条款主题", str(it.get("clause_title") or it.get("risk_type"))),
            ("风险等级", LEVEL_TAG[it["risk_level"]]),
            ("原文位置", str(it["clause_position"])),
            ("原文摘要", str(it["original_excerpt"] or "（缺失性风险：全文未检测到，详见风险说明）")),
            ("风险说明", str(it["risk_analysis"] or it["risk_message"])),
            ("修改建议", str(it["revision_suggestion"])),
        ]
        if it.get("revised_text_example"):
            rows.append(("修改后文本示例", str(it["revised_text_example"])))
        if it.get("legal_basis"):
            rows.append(("法律依据", str(it["legal_basis"])))
        rows.append(("谈判边界", str(it.get("negotiation") or NEGOTIATION[it["risk_level"]])))
        rows.append(("来源/置信度", "%s / %s" % ("规则引擎" if it.get("source") == "deterministic" else "审查人补充", it.get("confidence") or "中")))
        two_col_table(rows, size=9)
    heading("2. 整体修改建议", 2)
    if counts["高"]:
        para("先处理高风险项：" + "；".join(i["risk_title"] for i in issues if i["risk_level"] == "高")[:320] + "。应在签署/启用前完成修改并由法务复核。", size=9.5)
    if counts["中"]:
        para("再处理中风险项：" + "；".join(i["risk_title"] for i in issues if i["risk_level"] == "中")[:320] + "。建议按“主体与期限—薪酬与工时—考核与解除—保密竞业”顺序修订，保持前后条款与附件一致。", size=9.5)
    para("完善规范性事项并联动核对：修改期限、试用期、薪酬、岗位或竞业条款时同步核对试用期上限、工资支付、解除条件、送达与附件；修改后建议重新审查。所有修改以书面修订稿/补充协议确认并签收留痕。", size=9.5)
    heading("3. 谈判与签署建议", 2)
    for line in _negotiation_advice(meta, issues):
        para("• " + line, size=9.5, after=2)

    heading("四、其他合规提示", 1)
    for line in _enterprise_advice(meta, issues):
        para("• " + line, size=9.5, after=2)
    para("• 审查边界：仅基于所提供的合同文本，未核查未提供的附件、员工手册、薪酬制度、考勤记录、社保缴纳记录、资格证照与既有劳动争议；不包含税务、股权激励、竞业限制专项协议、劳务派遣/外包合规等专项意见。", size=9.5, after=2)
    para("• 个人数据保护：合同中的身份证号、住址、紧急联系人等信息属于个人信息，请按内部保密制度管理，避免无关扩散。", size=9.5, after=2)

    heading("五、需用户确认或文本无法确定事项", 1)
    pt = doc.add_table(rows=1, cols=2)
    pt.style = "Table Grid"
    for i, h in enumerate(["审查项", "注意事项"]):
        r = pt.rows[0].cells[i].paragraphs[0].add_run(h)
        _set_font(r, size=9.5, bold=True)
    rows_p = [(p["item"], p["note"]) for p in pending] or [("无自动识别的空白待填项", "仍请人工核对：主体信息、合同期限、岗位地点、工时、工资金额、发薪日、试用期、签署日期、附件与制度签收。")]
    rows_p.append(("附件与配套文件", "本报告仅审合同正文；请确认岗位说明书、录用条件、员工手册/规章制度、绩效考核制度、培训服务期协议、竞业限制协议、保密协议、送达地址确认书等配套文件齐备并已签收，且不与正文冲突。"))
    rows_p.append(("行业/地方口径", "行业类型为“%s”；如涉及综合计算工时/不定时工作制审批、最低工资、社保公积金基数、竞业限制补偿地方口径等，请结合所在地最新规定与审批文件核对。" % (meta.get("industry") or "未明确")))
    for a, b in rows_p:
        cells = pt.add_row().cells
        r0 = cells[0].paragraphs[0].add_run(a)
        _set_font(r0, size=9)
        r1 = cells[1].paragraphs[0].add_run(b)
        _set_font(r1, size=9)

    heading("六、附件下载", 1)
    at = doc.add_table(rows=1, cols=2)
    at.style = "Table Grid"
    for i, h in enumerate(["文件", "说明"]):
        r = at.rows[0].cells[i].paragraphs[0].add_run(h)
        _set_font(r, size=9.5, bold=True)
    if attachments:
        for name, desc in attachments.items():
            cells = at.add_row().cells
            r0 = cells[0].paragraphs[0].add_run(name)
            _set_font(r0, size=9)
            r1 = cells[1].paragraphs[0].add_run(desc)
            _set_font(r1, size=9)
    else:
        cells = at.add_row().cells
        r0 = cells[0].paragraphs[0].add_run("未提供")
        _set_font(r0, size=9)
        r1 = cells[1].paragraphs[0].add_run("仅在生成对应文件后列示实际文件名与路径。")
        _set_font(r1, size=9)
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))


# ---------------------------------------------------------------------------
# 批注
# ---------------------------------------------------------------------------
def _resolve_anchor(pid: Optional[str], excerpt: str, parsed: Parsed) -> Optional[str]:
    if pid and pid in parsed.anchors and (not excerpt or excerpt in parsed.anchors[pid]):
        if not re.fullmatch(r"t\d+r\d+", pid):
            return pid
    if pid and re.fullmatch(r"t\d+r\d+", pid):
        for cpid, txt in parsed.anchors.items():
            if cpid.startswith(pid + "c") and excerpt and excerpt in txt:
                return cpid
    if excerpt:
        cands = [p for p, t in parsed.anchors.items() if excerpt in t and not re.fullmatch(r"t\d+r\d+", p)]
        if len(cands) == 1:
            return cands[0]
        # try normalized whitespace / shorter prefixes
        norm = re.sub(r"\s+", "", excerpt)
        cands = [p for p, t in parsed.anchors.items() if norm and norm[:24] in re.sub(r"\s+", "", t) and not re.fullmatch(r"t\d+r\d+", p)]
        if len(cands) == 1:
            return cands[0]
    if pid and pid in parsed.anchors:
        return pid
    return None


def comment_body(issue: Dict[str, Any]) -> str:
    lines = ["【风险等级】%s" % LEVEL_TAG.get(issue["risk_level"], issue["risk_level"])]
    msg = (issue.get("risk_message") or "").strip()
    ana = (issue.get("risk_analysis") or "").strip()
    if msg and ana and msg != ana:
        note = msg + " " + ana
    else:
        note = ana or msg
    if note:
        lines.append("【风险说明】%s" % note)
    if issue.get("revision_suggestion"):
        lines.append("【修改建议】%s" % issue["revision_suggestion"])
    if issue.get("revised_text_example"):
        lines.append("【修改后文本示例】%s" % issue["revised_text_example"])
    return "\n".join(lines)


def annotate_docx(document: Path, issues: List[Dict[str, Any]], output: Path) -> Tuple[int, int, str, List[str]]:
    parsed = parse_input(document)
    comments: List[CommentPayload] = []
    warnings: List[str] = []
    skipped = 0
    for idx, it in enumerate(issues, start=1):
        if it.get("_skip_annotation"):
            skipped += 1
            continue
        anchor = _resolve_anchor(it.get("paragraph_id"), it.get("original_excerpt") or "", parsed)
        if not anchor:
            skipped += 1
            warnings.append("%s %s：未定位到原文段落，已跳过批注" % (it.get("issue_id") or ("#%d" % idx), it.get("risk_title") or it.get("rule_id") or ""))
            continue
        comments.append(CommentPayload(
            paragraph_id=anchor,
            excerpt=(it.get("original_excerpt") or "")[:120],
            body=comment_body(it),
            author=it.get("comment_author") or AUTHOR,
            comment_title=it.get("comment_title") or it.get("risk_title") or "劳动合同审查意见",
        ))
    if not comments:
        return 0, skipped, "no_annotation_needed", warnings
    res = export_docx_with_comments(document, output, comments)
    return res.applied_count, skipped + res.skipped_count, res.status, warnings


# ---------------------------------------------------------------------------
# JSON / CLI
# ---------------------------------------------------------------------------
def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_stem(name: str) -> str:
    base = Path(name).stem if name else "labor"
    safe = "".join(ch if (ch.isalnum() or ch in "._-" or "\u4e00" <= ch <= "\u9fff") else "_" for ch in base)
    return safe.strip("_") or "labor"


def cmd_review(args: argparse.Namespace) -> int:
    source = Path(args.input)
    parsed = parse_input(source)
    try:
        today = _dt.date.fromisoformat(args.today) if args.today else _dt.date.today()
    except ValueError:
        print("错误：--today 需为 YYYY-MM-DD", file=sys.stderr)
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
    reviewer = Reviewer(parsed, args.party, args.industry or "", today)
    result = reviewer.run(extra)
    if args.title:
        result["meta"]["title"] = args.title
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(args.name or result["meta"]["title"])
    md_path = out_dir / (stem + "_report.md")
    docx_path = out_dir / (stem + "_report.docx")
    review_json_path = out_dir / (stem + "_review.json")
    issues_path = out_dir / (stem + "_issues.json")
    ann_path = out_dir / (stem + "_annotated.docx")
    attachments: Dict[str, str] = {}
    attachments["%s_report.md" % stem] = "劳动合同审查报告（Markdown，完整正文）"
    if not args.no_docx_report:
        attachments["%s_report.docx" % stem] = "劳动合同审查报告（Word）"
    attachment_rows_md = dict(attachments)
    # annotate first so we know whether to list it
    annotate_status = None
    annotate_msg = ""
    applied = skipped = 0
    warnings: List[str] = []
    if args.annotate:
        if parsed.fmt != "docx":
            annotate_msg = "提示：批注版仅支持 .docx 原件，当前为 %s，已跳过批注（报告仍交付）。" % parsed.fmt
        else:
            try:
                applied, skipped, status, warnings = annotate_docx(source, result["issues"], ann_path)
                if applied:
                    attachments[ann_path.name] = "劳动合同批注版（仅批注，不改原文，无修订痕迹；写入 %d 条，跳过 %d 条）" % (applied, skipped)
                else:
                    annotate_msg = "提示：未生成批注版（无命中风险或未定位到原文锚点）。"
            except Exception as exc:
                annotate_msg = "提示：批注版生成失败（%s），Markdown/Word 报告仍可交付。" % exc
    attachments["%s_review.json" % stem] = "结构化审查结果（含 issues、待确认事项、报告正文）"
    attachments["%s_issues.json" % stem] = "风险项 JSON（可配合 annotate 子命令生成批注版）"
    md = render_markdown(result, attachments)
    md_path.write_text(md, encoding="utf-8")
    result["report_markdown"] = md
    _write_json(review_json_path, result)
    _write_json(issues_path, result["issues"])
    docx_ok = False
    if not args.no_docx_report:
        try:
            write_docx_report(result, docx_path, attachments)
            docx_ok = True
        except Exception as exc:
            annotate_msg += (" " if annotate_msg else "") + "提示：Word 报告生成失败（%s），已交付 Markdown/JSON。" % exc
    counts = {k: sum(1 for i in result["issues"] if i["risk_level"] == k) for k in LEVELS}
    lines = [
        "劳动合同审查完成：%s（立场：%s，整体风险：%s）" % (result["meta"]["title"], result["meta"]["party"], LEVEL_TAG[result["meta"]["overall_risk"]]),
        "识别风险 %d 项：高风险 %d / 中风险 %d / 低风险 %d；待确认/待填事项 %d 项；审查人补充 %d 项。" % (len(result["issues"]), counts["高"], counts["中"], counts["低"], len(result["pending_items"]), result["meta"]["analyst_issues"]),
    ]
    if counts["高"]:
        lines.append("必须优先处理：" + "；".join("%s %s" % (i["issue_id"], i["risk_title"]) for i in result["issues"] if i["risk_level"] == "高")[:300])
    lines.append("Markdown 报告：%s" % md_path)
    if docx_ok:
        lines.append("Word 报告：%s" % docx_path)
    lines.append("结构化结果：%s" % review_json_path)
    lines.append("风险项 JSON：%s" % issues_path)
    if args.annotate and applied:
        lines.append("批注版：%s（写入 %d 条，跳过 %d 条）" % (ann_path, applied, skipped))
    if annotate_msg:
        lines.append(annotate_msg)
    for w in warnings:
        lines.append("批注警告：" + w)
    print("\n".join(lines))
    return 0


def cmd_annotate(args: argparse.Namespace) -> int:
    document = Path(args.document)
    issues_path = Path(args.issues_json)
    if not document.is_file():
        print("错误：docx 原件不存在: %s" % args.document, file=sys.stderr)
        return 2
    if not issues_path.is_file():
        print("错误：issues JSON 不存在: %s" % args.issues_json, file=sys.stderr)
        return 2
    raw = json.loads(issues_path.read_text(encoding="utf-8-sig"))
    issues = raw.get("issues", raw) if isinstance(raw, dict) else raw
    if not isinstance(issues, list):
        print("错误：issues JSON 需为数组或 {issues:[...]}", file=sys.stderr)
        return 2
    issues = [i for i in issues if isinstance(i, dict)]
    if not issues:
        print("合同无风险，无需生成批注版。")
        return 0
    output = Path(args.output) if args.output else document.with_name("%s-批注版-%s.docx" % (document.stem, _dt.date.today().strftime("%Y%m%d")))
    try:
        applied, skipped, status, warnings = annotate_docx(document, issues, output)
    except Exception as exc:
        print("错误：批注版生成失败：%s" % exc, file=sys.stderr)
        return 1
    for w in warnings:
        print("警告：" + w, file=sys.stderr)
    if not applied:
        print("批注版生成失败：存在风险项但未定位到可挂载段落（status=%s）。" % status, file=sys.stderr)
        return 1
    print("批注版已生成：%s（写入 %d 条，跳过 %d 条）" % (output, applied, skipped))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    rp = Path(args.review_json)
    if not rp.is_file():
        print("错误：review JSON 不存在: %s" % args.review_json, file=sys.stderr)
        return 2
    try:
        result = json.loads(rp.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        print("错误：review JSON 解析失败：%s" % exc, file=sys.stderr)
        return 2
    if not isinstance(result, dict) or not isinstance(result.get("issues"), list):
        print("错误：review JSON 缺少 issues 数组", file=sys.stderr)
        return 2
    issues = [i for i in result["issues"] if isinstance(i, dict)]
    for i, it in enumerate(issues, start=1):
        lvl = str(it.get("risk_level") or "中").strip()
        it["risk_level"] = {"高风险": "高", "中风险": "中", "低风险": "低", "P0": "高", "P1": "中", "P2": "低", "HIGH": "高", "MEDIUM": "中", "LOW": "低", "高": "高", "中": "中", "低": "低"}.get(lvl, lvl if lvl in LEVELS else "中")
        it.setdefault("issue_id", "R%03d" % i)
        it.setdefault("risk_title", "审查意见")
        it.setdefault("risk_message", it["risk_title"])
        it.setdefault("risk_analysis", "")
        it.setdefault("revision_suggestion", "")
        it.setdefault("original_excerpt", "")
        it.setdefault("clause_position", "全文")
        it.setdefault("rule_id", "EXTENDED")
        it.setdefault("source", "analyst")
        it.setdefault("confidence", "中")
        it.setdefault("negotiation", NEGOTIATION[it["risk_level"]])
    for i, it in enumerate(issues, start=1):
        it["issue_id"] = "R%03d" % i
    result["issues"] = issues
    counts = {k: sum(1 for i in issues if i["risk_level"] == k) for k in LEVELS}
    result.setdefault("meta", {})["overall_risk"] = "高" if counts["高"] else ("中" if counts["中"] else "低")
    result.setdefault("pending_items", [])
    out_dir = Path(args.output_dir) if args.output_dir else rp.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(args.name or result["meta"].get("title") or rp.stem.replace("_review", ""))
    attachments = {
        "%s_report.md" % stem: "劳动合同审查报告（Markdown）",
        "%s_report.docx" % stem: "劳动合同审查报告（Word）",
        "%s_review.json" % stem: "结构化审查结果",
        "%s_issues.json" % stem: "风险项 JSON",
    }
    applied = skipped = 0
    ann_path = out_dir / (stem + "_annotated.docx")
    msg = ""
    if args.annotate and args.document:
        doc = Path(args.document)
        if not doc.is_file():
            msg = "提示：--document 不存在，未生成批注版。"
        else:
            try:
                applied, skipped, status, warnings = annotate_docx(doc, issues, ann_path)
                if applied:
                    attachments[ann_path.name] = "劳动合同批注版（仅批注，不改原文；写入 %d 条，跳过 %d 条）" % (applied, skipped)
                else:
                    msg = "提示：未生成批注版（无命中风险或未定位到锚点）。"
                    for w in warnings:
                        msg += " " + w
            except Exception as exc:
                msg = "提示：批注版生成失败（%s）。" % exc
    md = render_markdown(result, attachments)
    md_path = out_dir / (stem + "_report.md")
    md_path.write_text(md, encoding="utf-8")
    result["report_markdown"] = md
    _write_json(out_dir / (stem + "_review.json"), result)
    _write_json(out_dir / (stem + "_issues.json"), issues)
    lines = ["重渲染完成：%s（高风险 %d / 中风险 %d / 低风险 %d）" % (result["meta"].get("title"), counts["高"], counts["中"], counts["低"]), "Markdown 报告：%s" % md_path]
    if not args.no_docx_report:
        docx_path = out_dir / (stem + "_report.docx")
        try:
            write_docx_report(result, docx_path, attachments)
            lines.append("Word 报告：%s" % docx_path)
        except Exception as exc:
            lines.append("提示：Word 报告生成失败（%s）。" % exc)
    if applied:
        lines.append("批注版：%s（写入 %d 条，跳过 %d 条）" % (ann_path, applied, skipped))
    if msg:
        lines.append(msg)
    print("\n".join(lines))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="labor_review.py", description="中国大陆劳动合同审查：解析 docx/txt → LCR/HFR 规则检查 → Markdown/Word 报告与可选 docx 批注版。")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("review", help="完整审查（解析+规则+报告+可选批注）")
    p.add_argument("--input", "-i", required=True, help="劳动合同文件（.docx/.txt/.md）")
    p.add_argument("--output-dir", "-o", default="labor_review_output", help="输出目录（默认 labor_review_output）")
    p.add_argument("--party", default="甲方", choices=["甲方", "乙方", "均势", "中立"], help="审查立场（默认 甲方/用人单位）")
    p.add_argument("--industry", default="", help="行业类型（可选，如 互联网/制造/医疗/零售）")
    p.add_argument("--today", default=None, help="审查基准日 YYYY-MM-DD（默认系统日期）")
    p.add_argument("--extra", default=None, help="审查人补充 issues JSON（数组或 {issues:[...]}）")
    p.add_argument("--annotate", action="store_true", help="对 docx 原件生成批注版（仅批注，不改原文；默认 <stem>_annotated.docx）")
    p.add_argument("--no-docx-report", action="store_true", help="不生成 Word 审查报告")
    p.add_argument("--name", default=None, help="输出文件名前缀")
    p.add_argument("--title", default=None, help="覆盖报告中的合同名称")
    p.set_defaults(func=cmd_review)

    p2 = sub.add_parser("annotate", help="根据 issues JSON 在原 docx 上生成批注版")
    p2.add_argument("--document", "-d", required=True, help="原始 docx 路径")
    p2.add_argument("--issues-json", "-i", required=True, help="issues JSON（review/annotate 生成的 *_issues.json 或数组）")
    p2.add_argument("--output", "-o", default=None, help="批注版输出路径（默认 原文件名-批注版-YYYYMMDD.docx）")
    p2.set_defaults(func=cmd_annotate)

    p3 = sub.add_parser("render", help="对人工修订后的 review JSON 重新渲染报告/批注")
    p3.add_argument("--review-json", "-r", required=True, help="*_review.json（可人工增删改 issues）")
    p3.add_argument("--output-dir", "-o", default=None, help="输出目录（默认与 review JSON 同目录）")
    p3.add_argument("--document", "-d", default=None, help="原始 docx（--annotate 时需要）")
    p3.add_argument("--annotate", action="store_true", help="生成批注版（需 --document）")
    p3.add_argument("--no-docx-report", action="store_true", help="不生成 Word 报告")
    p3.add_argument("--name", default=None, help="输出文件名前缀")
    p3.set_defaults(func=cmd_render)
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

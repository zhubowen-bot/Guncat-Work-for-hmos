#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中国大陆劳动合同起草与 DOCX 生成 CLI。

用法（先 extract_skill_assets("labor-contract")，脚本位于 .skills/labor-contract/scripts/）：
  python3 .skills/labor-contract/scripts/labor_generate.py generate --term fixed --position tech --out-dir out/
  python3 .skills/labor-contract/scripts/labor_generate.py generate --term open --position executive --salary 30000 --payday 10 --start 2026-01-01 --out-dir out/
  python3 .skills/labor-contract/scripts/labor_generate.py generate --term task --position general --task-name "新零售数据中台项目" --out-dir out/
  python3 .skills/labor-contract/scripts/labor_generate.py docx --input 已确认劳动合同.md --output out/劳动合同.docx

输出：
  <out-dir>/<name>.md    策略判断卡 + 完整合同正文 + 已重点处理事项 + 待补充字段清单
  <out-dir>/<name>.docx  仅合同正文（标题、主体信息、条款、签署区），关键条款标题与待填占位符高亮
  <out-dir>/<name>_meta.json  仅非敏感结构字段（合同类型/岗位/期限/试用期/竞业/工时/地区/发薪日/条款数）与策略判断卡；不含原始命令行参数、当事人、证件号、薪资或日期原文

边界：仅生成中国大陆标准劳动合同；不编造主体、证件、日期、工资等事实，缺失值统一用占位符；不生成劳务/实习/外包/返聘协议；不含股权激励计划、专项培训协议、竞业限制协议正文（以另行签署协议承接，竞业限制基础条款可选用）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
    from docx.oxml.ns import qn
    from docx.shared import Pt
except ImportError as exc:  # pragma: no cover
    raise SystemExit("缺少依赖 python-docx（随包环境应已提供）: %s" % exc)

PH = "__________"
DATE_PH = "____年__月__日"

POSITIONS: Dict[str, Dict[str, Any]] = {
    "general": {"label": "通用版", "risk": "较低", "noncompete": False},
    "sales": {"label": "销售岗强化版", "risk": "中等", "noncompete": True},
    "tech": {"label": "技术岗强化版", "risk": "中等", "noncompete": True},
    "executive": {"label": "高管岗强化版", "risk": "中高", "noncompete": True},
    "medical": {"label": "医疗岗强化版", "risk": "中高", "noncompete": False},
    "factory": {"label": "工厂/门店岗强化版", "risk": "中高", "noncompete": False},
    "field": {"label": "驻外/外派岗强化版", "risk": "中等", "noncompete": False},
}

TERM_LABELS = {"fixed": "固定期限劳动合同", "open": "无固定期限劳动合同", "task": "以完成一定工作任务为期限的劳动合同"}


def _parse_date(s: Optional[str]) -> Optional[_dt.date]:
    if not s:
        return None
    try:
        return _dt.date.fromisoformat(s.strip())
    except ValueError:
        raise ValueError("日期需为 YYYY-MM-DD 格式: %s" % s)


def _add_years(d: _dt.date, years: int) -> _dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, month=2, day=28)


def _add_months(d: _dt.date, months: int) -> _dt.date:
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    leap = (y % 4 == 0 and y % 100 != 0) or y % 400 == 0
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return _dt.date(y, m, min(d.day, days))


def _fmt_date(d: Optional[_dt.date]) -> str:
    return d.strftime("%Y年%m月%d日") if d else DATE_PH


def _trial_cap(term: str, years: float) -> int:
    if term == "task":
        return 0
    if term == "open":
        return 6
    if years < 0.25:
        return 0
    if years < 1:
        return 1
    if years < 3:
        return 2
    return 6


def _resolve_trial(term: str, years: float, requested: Optional[int], no_trial: bool, warnings: List[str]) -> int:
    cap = _trial_cap(term, years)
    if term == "task":
        if requested and requested > 0:
            warnings.append("以完成一定工作任务为期限的劳动合同不得约定试用期，已忽略 --trial %d。" % requested)
        return 0
    if no_trial:
        return 0
    if requested is None:
        if cap == 0:
            return 0
        return min(3 if cap >= 6 else (2 if cap >= 2 else 1), cap)
    if requested <= 0:
        return 0
    if requested > cap:
        warnings.append("试用期 %d 个月超过当前合同期限的法定上限 %d 个月，已按上限调整为 %d 个月。" % (requested, cap, cap))
        return cap
    return requested


def _money(raw: Optional[str], default: str = PH) -> str:
    if not raw:
        return default
    s = str(raw).strip().replace(",", "").replace("，", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", s):
        return str(raw).strip()
    return s[:-2] if s.endswith(".0") else s


def build_contract(args: argparse.Namespace) -> Tuple[List[Tuple[str, List[str]]], Dict[str, Any], List[str]]:
    warnings: List[str] = []
    term = args.term
    pos = args.position
    pinfo = POSITIONS[pos]
    years = float(args.years) if args.years else 3.0
    if term != "fixed":
        years = 0.0
    start = _parse_date(args.start)
    end = _parse_date(args.end)
    if term == "fixed" and start and not end:
        if years == int(years):
            end = _add_years(start, int(years)) - _dt.timedelta(days=1)
        else:
            end = _add_months(start, int(round(years * 12))) - _dt.timedelta(days=1)
    if term == "fixed" and years <= 0:
        raise ValueError("--years 需大于 0")
    trial = _resolve_trial(term, years, args.trial, args.no_trial, warnings)
    trial_start = start if (trial > 0 and start and term in ("fixed", "open")) else None
    trial_end = _add_months(trial_start, trial) - _dt.timedelta(days=1) if trial_start else None
    if args.no_noncompete:
        noncompete = False
    elif args.noncompete:
        noncompete = True
    else:
        noncompete = bool(pinfo["noncompete"])
    if noncompete and pos not in ("executive", "tech", "sales"):
        warnings.append("竞业限制仅适用于高级管理人员、高级技术人员和其他负有保密义务的人员；当前岗位为%s，请确认人员确属法定适用范围后再保留。" % pinfo["label"])
    a = {
        "name": args.party_a or PH, "code": args.party_a_code or PH, "address": args.party_a_address or PH,
        "legal": args.party_a_legal or PH, "phone": args.party_a_phone or PH,
    }
    b = {
        "name": args.party_b or PH, "id": args.party_b_id or PH, "hukou": args.party_b_hukou or PH,
        "address": args.party_b_address or PH, "phone": args.party_b_phone or PH, "email": args.party_b_email or PH,
        "emergency": args.emergency_contact or PH, "relation": args.emergency_relation or PH, "emergency_phone": args.emergency_phone or PH,
    }
    position_name = args.position_name or PH
    department = args.department or PH
    location = args.location or PH
    salary = _money(args.salary)
    salary_basic = _money(args.salary_basic, salary if args.salary and not args.salary_basic else PH)
    trial_salary = _money(args.trial_salary)
    payday = str(args.payday).strip() if args.payday else "____"
    region = args.region or "中国大陆境内"
    work_hours = args.work_hours

    modules: List[Tuple[str, List[str]]] = []

    modules.append(("主体资格与录用确认", [
        "（一）甲方确认其系依法设立并有效存续的用人单位，具备订立和履行本合同的用工主体资格；乙方确认其已达到法定就业年龄，具备完全民事行为能力和履行岗位职责所需的身体条件、技能水平、任职资格及相应证照（如适用）。",
        "（二）乙方确认其向甲方提供的个人身份信息、学历学位、工作经历、资格证书、离职证明及与岗位履行直接相关的健康状况等材料真实、完整、有效，并同意甲方在用工管理必要范围内核验。因乙方提供虚假信息或隐瞒与订立合同直接相关的重要事实，致使甲方在违背真实意思的情况下订立或变更本合同的，甲方有权依法处理。",
        "（三）甲方已向乙方如实告知工作内容、工作条件、工作地点、职业危害、安全生产状况、劳动报酬以及乙方要求了解的其他情况。甲方通过书面签收、培训或办公系统等方式向乙方公示或告知《员工手册》、岗位说明书及依法制定或修改的薪酬绩效、考勤、奖惩等规章制度，乙方应予以签收确认；经依法公示或告知的规章制度对乙方具有约束力。",
    ]))

    term_lines: List[str] = []
    if term == "fixed":
        term_lines.append("（一）本合同为固定期限劳动合同。合同期限自%s起至%s止，共计%s年。" % (_fmt_date(start), _fmt_date(end), "%g" % years))
        term_lines.append("（二）甲乙双方自用工之日起建立劳动关系。本合同期限届满前，双方可协商续订劳动合同；符合法律规定的，甲方应与乙方订立无固定期限劳动合同。")
    elif term == "open":
        term_lines.append("（一）本合同为无固定期限劳动合同，自%s起至依法解除或者终止时止。" % _fmt_date(start))
        term_lines.append("（二）甲乙双方自用工之日起建立劳动关系。")
    else:
        task_name = args.task_name or PH
        term_lines.append("（一）本合同为以完成一定工作任务为期限的劳动合同，自%s起至%s工作任务完成时止。" % (_fmt_date(start), task_name))
        term_lines.append("（二）前述工作任务的完成标准为：任务成果经甲方验收合格并出具书面完成确认。工作任务完成时，本合同依法终止；甲方应依法向乙方出具终止劳动合同证明并办理相关手续。")
        term_lines.append("（三）甲乙双方自用工之日起建立劳动关系。")
    modules.append(("合同期限", term_lines))

    if trial > 0:
        modules.append(("试用期与录用条件", [
            "（一）双方约定试用期为%d个月，自%s起至%s止。试用期包含在劳动合同期限内。" % (trial, _fmt_date(trial_start), _fmt_date(trial_end)),
            "（二）乙方的录用条件包括：符合招聘岗位要求的学历、专业、工作经验、技能及资格证书；提交的入职材料真实、完整、有效；能够胜任岗位职责并完成试用期考核指标；遵守甲方依法制定并公示或告知的规章制度；以及岗位说明书、招聘启事或《录用条件确认书》载明的其他条件。甲方应在试用期届满前对乙方进行考核，并将考核结果告知乙方。",
            "（三）乙方试用期工资为人民币%s元/月，不低于本单位相同岗位最低档工资或者本合同约定工资的百分之八十，并不得低于用人单位所在地的最低工资标准。" % trial_salary,
            "（四）乙方在试用期内被证明不符合录用条件的，甲方可以依法解除劳动合同，并向乙方说明理由。",
            "（五）乙方在试用期内提前三日通知甲方，可以解除劳动合同。",
        ]))

    modules.append(("工作内容和工作地点", [
        "（一）乙方的工作岗位为：%s，所属部门为：%s。乙方应按照甲方依法制定并公示或告知的岗位说明书、工作规范、绩效要求及甲方合理安排，按时、保质、保量完成工作任务，接受甲方的日常管理、考核与监督。" % (position_name, department),
        "（二）乙方的初始工作地点为：%s。" % location,
        "（三）因生产经营需要、组织架构调整、业务发展变化、岗位职责变化、乙方工作能力或绩效表现、客观情况发生重大变化等原因，甲方需要调整乙方工作岗位、工作内容、汇报关系或工作地点的，应当遵循合理性原则，不得违反法律法规的强制性规定。对同城范围内、同职级或同序列、职责相近且不明显降低乙方劳动条件和薪酬待遇的合理调整，甲方可依据依法制定并公示或告知的规章制度提前通知乙方后实施；对跨城市或明显扩大通勤半径、明显降低乙方薪酬待遇或劳动条件、岗位性质或职责核心内容发生实质变化等重大调整，甲乙双方应协商一致并采用书面形式确认。",
        "（四）因生产经营需要，乙方应配合甲方安排的与岗位职责相关的合理出差、临时驻场或项目支持；涉及长期外派、异地驻点的，双方另行书面约定派驻地点、期限、汇报机制、返岗安排及差旅、住宿等费用标准。",
    ]))

    if work_hours == "standard":
        hour_lines = [
            "（一）甲方对乙方实行标准工时工作制。乙方每日工作时间不超过8小时，每周工作时间不超过40小时，每周至少休息一日。具体上下班时间及休息日按甲方依法制定并公示或告知的考勤与作息制度执行。",
            "（二）甲方不得强迫或者变相强迫乙方加班。甲方因工作需要安排乙方延长工作时间或在休息日、法定节假日工作的，应依法安排补休或支付加班工资。",
            "（三）加班应履行申请、审批、确认和记录程序。加班时长可根据考勤记录、审批记录、排班记录、值班记录或其他依法有效的工作记录统计确认；未经甲方安排、批准或事后确认的延时工作，不当然认定为加班；甲方实际安排、要求或事后确认加班的，依法认定并支付加班工资或安排补休。",
            "（四）乙方依法享有法定节假日、带薪年休假、婚丧假、产假/陪产假、病假等休息休假权利，具体按国家、地方规定及甲方依法制定并公示或告知的制度执行。",
        ]
    elif work_hours == "comprehensive":
        hour_lines = [
            "（一）甲方经劳动行政部门批准，对乙方所在岗位实行综合计算工时工作制，计算周期为%s，具体以批准的岗位范围、周期及甲方依法制定并公示或告知的排班制度执行。" % (args.hours_period or "月"),
            "（二）在综合计算周期内，乙方总实际工作时间超过法定标准工作时间的部分，甲方依法支付加班工资；法定休假日安排乙方工作的，依法支付不低于工资300%的加班工资。",
            "（三）甲方应采取适当方式保障乙方休息休假权利；未经劳动行政部门批准，乙方不适用综合计算工时工作制，按标准工时制执行。",
            "（四）加班应履行申请、审批、确认和记录程序；甲方实际安排、要求或事后确认加班的，依法认定并支付加班工资或安排补休。",
        ]
    else:
        hour_lines = [
            "（一）甲方经劳动行政部门批准，对乙方所在岗位实行不定时工作制，具体以批准文件及甲方依法制定并公示或告知的制度执行。",
            "（二）实行不定时工作制的，甲方应采取适当方式保障乙方休息休假权利；法定节假日工作的工资支付按国家及当地有关规定执行。",
            "（三）未经劳动行政部门批准，乙方不适用不定时工作制，按标准工时制执行。",
            "（四）加班应履行申请、审批、确认和记录程序；甲方实际安排、要求或事后确认加班的，依法认定并支付加班工资或安排补休。",
        ]
    modules.append(("工作时间和休息休假", hour_lines))

    modules.append(("劳动报酬", [
        "（一）乙方的工资结构为：基本工资、岗位工资、绩效工资及其他津贴补贴、奖金（如有）。乙方月工资标准为人民币%s元/月，其中基本工资为人民币%s元/月；绩效工资、奖金、津贴补贴等按照甲方依法制定并公示或告知的薪酬绩效制度及考核结果执行。" % (salary, salary_basic),
        "（二）甲方于每月%s日前以货币形式（银行转账）支付乙方上一工资周期的工资。如遇法定节假日或休息日，可提前至最近的工作日支付。" % payday,
        "（三）甲方依法从乙方工资中代扣代缴个人所得税、社会保险费个人承担部分及住房公积金个人承担部分；法律法规规定或双方另有合法约定的，甲方可依法进行相应扣缴。除法定情形外，甲方不得克扣或者无故拖欠乙方工资。",
        "（四）甲方安排乙方加班的，应依法安排补休或支付加班工资；加班工资计算基数按依法制定并公示的薪酬制度及国家、当地有关规定确定。",
        "（五）乙方的绩效工资、提成、津贴补贴、年终奖及其他浮动薪酬（如有），按照甲方依法制定并公示或告知的薪酬绩效制度、销售提成制度或奖金规则核算；相关制度应明确计算口径、考核指标、统计周期与发放条件。",
    ]))

    modules.append(("社会保险和福利待遇", [
        "（一）甲乙双方按照国家和地方有关规定，自用工之日起依法参加社会保险。甲方按规定为乙方办理社会保险登记，缴纳单位应缴部分；乙方个人应缴部分由甲方依法代扣代缴。",
        "（二）甲乙双方按照住房公积金管理规定依法缴存住房公积金，乙方应缴存部分由甲方代扣代缴。",
        "（三）乙方因工负伤或者患职业病的，按国家工伤保险有关规定享受待遇；乙方患病或非因工负伤的，按国家和地方有关规定及甲方依法制定并公示或告知的制度执行。",
        "（四）甲方可根据经营情况依法为乙方提供补充商业保险、年度体检、节日福利等福利待遇，具体以甲方依法制定并公示或告知的制度为准。",
    ]))

    modules.append(("劳动保护、劳动条件和职业危害防护", [
        "（一）甲方为乙方提供符合国家规定的劳动安全卫生条件和必要的劳动防护用品，对乙方进行劳动安全卫生教育，防止劳动过程中的事故，减少职业危害。",
        "（二）乙方应严格遵守安全操作规程，不违章作业；乙方对甲方管理人员违章指挥、强令冒险作业，有权拒绝执行。",
        "（三）乙方从事接触职业病危害作业的，甲方应依法如实告知职业危害及防护措施，组织上岗前、在岗期间和离岗时的职业健康检查，并将检查结果如实告知乙方；相关费用由甲方依法承担。",
        "（四）甲方依法落实女职工、未成年工特殊劳动保护规定；乙方应如实告知与履行岗位职责直接相关的健康状况。",
    ]))

    modules.append(("保密义务", [
        "（一）乙方在劳动关系存续期间及劳动关系终止或解除后，对因履行工作职责而知悉、接触或持有的甲方商业秘密及其他保密信息承担保密义务。保密信息包括但不限于：技术方案、源代码、算法模型、数据库、技术文档、研发记录、经营计划、财务资料、客户与供应商信息、报价与招投标资料、营销策略、内部管理制度、薪酬数据及其他甲方标明或依性质应保密的信息。",
        "（二）下列信息不属于保密信息：乙方在接触前已合法持有并能提供证明的信息；非因乙方原因已进入公有领域或可从公开渠道合法获得的信息；乙方独立开发且未使用甲方保密信息的信息；依照法律规定或有权机关要求披露的信息（乙方应在法律允许范围内及时通知甲方）。",
        "（三）未经甲方书面同意，乙方不得复制、摘录、拍摄、下载、披露、转让、许可他人使用或用于与甲方业务无关的目的。",
        "（四）乙方应在离职时按甲方要求返还或删除其保管、控制或留存的保密信息载体。",
        "（五）乙方违反保密义务给甲方造成损失的，应依法承担赔偿责任；甲方有权依法要求乙方停止侵害并采取补救措施。",
    ]))

    modules.append(("知识产权", [
        "（一）乙方在履行工作职责或者主要利用甲方物质技术条件、资源、数据或商业秘密所完成的发明创造、实用新型、外观设计、作品、计算机软件、算法模型、技术方案、设计文档、数据库、技术秘密及其他智力成果（以下统称“职务成果”），除法律另有规定外，知识产权及相关权益归甲方所有。乙方应依法配合甲方办理专利申请、著作权登记、软件著作权登记等手续，并签署相关权属确认文件。",
        "（二）乙方作为职务成果的发明人或作者，依法享有署名权等人身权利；甲方同意在专利申请、软件著作权登记等文件中依法载明乙方姓名。乙方同意甲方有权对职务成果进行修改、改进、许可、转让及商业化使用。",
        "（三）乙方在入职前已有或独立于本职工作形成的知识产权，应事先书面告知甲方并附权属证明；未告知的，视为与职务成果无关，但乙方不得在履行职务过程中未经许可使用第三方或前用人单位的保密信息、知识产权。",
        "（四）乙方不得在职务成果中未经授权使用开源代码、第三方素材或未取得许可的工具；因乙方违反前述义务导致甲方侵权的，乙方应依法承担相应责任。",
        "（五）乙方离职后，仍应配合甲方处理与职务成果相关的权属登记、专利答辩、权利转移等手续。",
    ]))

    modules.append(("培训与服务期", [
        "（一）甲方为乙方提供专项培训费用，对其进行专业技术培训的，双方可根据实际情况另行签订《培训服务期协议》，约定培训内容、费用、服务期起止、违约责任及费用分摊方式。",
        "（二）服务期违约金不得超过甲方实际提供的培训费用，且不得超过服务期尚未履行部分所应分摊的培训费用。",
        "（三）服务期长于劳动合同期限的，劳动合同续延至服务期满，双方另有约定的除外。",
    ]))

    if noncompete:
        modules.append(("竞业限制", [
            "（一）乙方属于高级管理人员、高级技术人员或者其他负有保密义务的人员，双方可依法约定竞业限制。竞业限制期限自劳动合同解除或终止之日起计算，最长不超过二年；具体期限以甲方在乙方离职前书面确认或双方另行签署的《竞业限制协议》为准；甲方未作出确认且未另行签署协议的，乙方不负竞业限制义务。",
            "（二）竞业限制范围为：与甲方及其关联方存在竞争关系的%s区域内企业或业务；乙方不得入职或为前述竞争方提供服务，亦不得自营或与他人合营同类业务。" % region,
            "（三）在竞业限制期限内，甲方按月向乙方支付经济补偿，标准为乙方离职前十二个月平均工资的30%，且不低于劳动合同履行地最低工资标准；补偿于每月____日前支付至乙方确认的银行账户，具体以《竞业限制协议》为准。",
            "（四）甲方有权在乙方离职前或竞业限制期限内书面通知解除竞业限制义务；解除后甲方按法律规定支付已履行期间的经济补偿，并依法额外支付三个月的竞业限制经济补偿后不再支付。",
            "（五）乙方违反竞业限制约定的，应依法承担违约责任，返还原已领取的竞业限制补偿；违约金及损失赔偿以《竞业限制协议》约定或法律规定为准，违约金不足以弥补甲方损失的，乙方应依法补足。",
        ]))

    modules.append(("规章制度与合同变更", [
        "（一）甲方依法制定和修改员工手册、薪酬绩效、考勤休假、奖惩、保密、信息安全、安全生产等直接涉及乙方切身利益的规章制度，应当经职工代表大会或者全体职工讨论，提出方案和意见，与工会或者职工代表平等协商确定，并通过书面签收、培训、办公系统、电子邮件等合理方式向乙方公示或告知。经依法制定并公示或告知的规章制度对乙方具有约束力。",
        "（二）乙方应遵守依法有效的规章制度；规章制度与本合同约定不一致的，以法律法规及双方书面约定为准；甲方后续修订制度不得违反法律法规及本合同的核心约定。",
        "（三）甲乙双方协商一致，可以书面形式变更本合同约定的内容。甲方因生产经营需要、组织架构调整、业务变化、法律法规变化或客观情况发生重大变化需调整乙方岗位、工作地点、考核方式等的，按本合同关于工作内容和工作地点的约定区分合理调整与重大变更处理。",
        "（四）乙方对绩效考核结果、处分或薪资核算有异议的，可在收到通知或工资清单后五个工作日内向甲方人力资源部门提出书面申诉，甲方应核查并书面反馈；逾期未申诉不影响乙方依法申请劳动仲裁、提起诉讼或主张其他法定权利的权利。",
    ]))

    modules.append(("劳动合同的解除、终止与经济补偿", [
        "（一）甲乙双方协商一致，可以解除本合同。",
        "（二）乙方提前三十日以书面形式通知甲方，可以解除劳动合同；乙方在试用期内提前三日通知甲方，可以解除劳动合同。",
        "（三）乙方有下列情形之一的，甲方可以依法解除劳动合同：1．在试用期间被证明不符合录用条件的；2．严重违反甲方依法制定并公示或告知的规章制度的；3．严重失职、营私舞弊，给甲方造成重大损害的；4．同时与其他用人单位建立劳动关系，对完成甲方工作任务造成严重影响，或者经甲方提出后拒不改正的；5．以欺诈、胁迫手段或乘人之危，使甲方在违背真实意思的情况下订立或变更本合同，致使合同无效的；6．被依法追究刑事责任的；7．法律、行政法规规定的其他情形。",
        "（四）有下列情形之一的，甲方提前三十日以书面形式通知乙方本人或者额外支付乙方一个月工资后，可以解除劳动合同：1．乙方患病或者非因工负伤，在规定的医疗期满后不能从事原工作，也不能从事由甲方另行安排的工作的；2．乙方不能胜任工作，经过培训或者调整工作岗位，仍不能胜任工作的；3．劳动合同订立时所依据的客观情况发生重大变化，致使劳动合同无法履行，经甲乙双方协商未能就变更劳动合同内容达成协议的。",
        "（五）有下列情形之一的，本合同终止：1．本合同期满的；2．乙方开始依法享受基本养老保险待遇的；3．乙方死亡，或者被人民法院宣告死亡或者宣告失踪的；4．甲方被依法宣告破产的；5．甲方被吊销营业执照、责令关闭、撤销或者甲方决定提前解散的；6．法律、行政法规规定的其他情形。",
        "（六）乙方有《劳动合同法》第四十二条规定情形的，本合同期满应依法顺延至相应情形消失时终止；甲方不得依据本条第（四）项解除劳动合同，法律另有规定的除外。",
        "（七）甲方依法解除或终止本合同的，应当向乙方出具解除或者终止劳动合同的证明，并在十五日内为乙方办理档案和社会保险关系转移手续；依法应当支付经济补偿的，按《劳动合同法》第四十七条规定的标准支付；违法解除或终止的，按第八十七条规定的经济补偿标准的二倍支付赔偿金。",
        "（八）乙方应当按照双方约定，办理工作交接；甲方依法应支付的经济补偿在乙方按照约定办结工作交接时支付。",
    ]))

    modules.append(("违约责任与损失赔偿", [
        "（一）甲乙双方应按照本合同约定全面履行各自义务。任何一方违反本合同约定，应依法承担继续履行、采取补救措施或者赔偿损失等违约责任。",
        "（二）因乙方故意或者重大过失违反本合同约定、依法有效的规章制度、岗位职责或保密义务，给甲方造成实际损失的，乙方应依法承担赔偿责任；赔偿范围以甲方实际遭受的直接损失为限，甲方应就损失金额、因果关系及乙方过错承担举证责任。",
        "（三）乙方违反保密义务或者竞业限制约定的，按照本合同保密条款、竞业限制条款及双方另行签署的协议处理。",
        "（四）除专项培训服务期和竞业限制情形外，甲乙双方不得约定由乙方承担违约金；甲方不得以罚款、押金、保证金或者其他名义向乙方收取财物或克扣工资。",
    ]))

    modules.append(("离职交接", [
        "（一）本合同解除或者终止时，乙方应当按照甲方要求及时办理工作交接手续，妥善移交其经办、保管或使用的工作文件、资料、设备、工卡、印章、账号权限、客户信息、技术资料及其他属于甲方的财物，并配合完成未结事项的说明、业务衔接及权限交还。",
        "（二）乙方应保证移交内容真实、完整，不得隐匿、截留、删除、转移、复制或擅自保留与甲方经营管理、技术研发、客户资源、财务信息及其他业务相关的资料和数据。",
        "（三）乙方未按照约定办理工作交接给甲方造成实际损失的，应依法承担赔偿责任，赔偿范围以实际损失为限，由甲方承担举证责任；甲方不得以未办理工作交接为由拒绝支付或者克扣乙方工资。",
        "（四）甲方应当在解除或者终止劳动合同时出具解除或者终止劳动合同的证明，并依法办理档案和社会保险关系转移手续；乙方应配合提供相关材料。",
    ]))

    modules.append(("文书送达", [
        "（一）乙方确认本合同载明的有效通讯地址、联系电话和电子邮箱为甲方发送与劳动关系管理相关的通知、文件、文书的有效送达方式，包括但不限于录用、考勤管理、薪酬绩效、岗位调整、奖惩处理、培训通知、规章制度告知、解除或终止劳动合同通知等。",
        "（二）乙方的通讯地址、联系电话、电子邮箱等信息发生变更的，应当自变更之日起3个工作日内书面通知甲方。乙方未及时通知的，甲方按照本合同载明的信息发送相关通知、文件、文书的，视为已履行送达义务，由此产生的后果由乙方自行承担。",
        "（三）甲方可以通过专人递交、邮寄、短信、电子邮件、企业微信、办公系统或其他合理方式向乙方送达与劳动关系管理相关的通知、文件、文书。以上述方式发出且能够证明已发送至乙方确认的联系方式的，视为甲方已履行相应送达义务。",
        "（四）双方确认上述通讯地址同时作为劳动争议仲裁、诉讼相关文书的送达地址，并同意按法律规定签署送达地址确认书。",
    ]))

    if pos == "sales":
        modules.append(("销售岗位特别约定", [
            "（一）薪酬与提成：乙方薪酬可采用基本工资、绩效工资与销售提成相结合的结构。销售提成按照甲方依法制定并公示或告知的销售提成制度核算，明确提成基数、比例、回款条件、统计周期与发放时间。",
            "（二）回款与冲减：销售提成、项目奖金等以有效订单、实际回款及客户签收为依据；发生退货、退款、坏账或折让的，已计发提成按制度相应冲减或在后续提成中调整，但甲方不得以模糊标准否定已明确承诺且已符合发放条件的劳动报酬。",
            "（三）客户资源：乙方在履行职务过程中开发、维护的客户信息、销售渠道与业务资料归甲方所有；乙方应按甲方要求录入客户管理系统并办理交接，不得私自留存、复制或带走。",
            "（四）廉洁与合规：乙方应遵守甲方依法制定并公示或告知的廉洁从业与反商业贿赂制度，不得收受回扣、不得向客户或第三方行贿；违反的，甲方可依法依制度处理，构成犯罪的依法移送。",
            "（五）工作区域与出差：乙方的工作区域或业务范围为%s；乙方应接受与销售职责相关的合理出差、客户拜访与短期驻场安排，差旅费用按甲方依法制定并公示的差旅报销制度执行。" % (args.region or PH),
        ]))
    elif pos == "tech":
        modules.append(("技术岗位特别约定", [
            "（一）职务成果与开源合规：乙方在履行工作职责或主要利用甲方资源完成的代码、算法、模型、文档、技术方案等职务成果归甲方所有；乙方不得在交付成果中未经授权引入开源代码或第三方组件。确需使用的，应事先书面报备并经甲方审核，遵守相应开源许可证义务，不侵犯第三方知识产权。",
            "（二）背景知识产权：乙方在入职前已有或独立完成的成果，应事先书面告知并附权属证明；乙方保证履行职务不侵犯前用人单位或第三方知识产权。",
            "（三）保密与数据安全：乙方应遵守甲方保密与信息安全制度，妥善保管开发账号、密钥与源代码，不得私自外传、上传至公网或用于个人项目；不得在系统中设置后门、未授权远程控制或擅自留存数据。",
            "（四）设备与资料：甲方为乙方配备的电脑、移动设备、开发环境及账号权限仅限工作使用；乙方离职时应完整移交源代码、文档、测试数据、账号权限及设备。",
            "（五）竞业限制：对接触甲方核心技术秘密的乙方，甲方可按本合同竞业限制条款或另行签署的《竞业限制协议》依法约定竞业限制并支付经济补偿。",
        ]))
    elif pos == "executive":
        modules.append(("高级管理人员特别约定", [
            "（一）忠实与勤勉：乙方作为高级管理人员，应遵守法律、行政法规和公司章程，对甲方负有忠实义务和勤勉义务，不得利用职权收受贿赂或其他非法收入，不得侵占甲方财产，不得挪用甲方资金或擅自对外提供担保。",
            "（二）关联交易与利益冲突：乙方及其近亲属与甲方发生关联交易的，应事先向甲方董事会/股东会（或有权机构）书面报告并履行审批程序；乙方不得利用职务便利为自己或他人谋取属于甲方的商业机会，不得自营或为他人经营与甲方同类的业务，法律另有规定的除外。",
            "（三）绩效与任期：乙方的任期、绩效考核、薪酬与激励按甲方有权机构决议及依法制定并公示或告知的制度执行；乙方绩效不合格或不能胜任的，按本合同及法律规定处理，不直接以绩效不合格认定为严重违纪。",
            "（四）离任审计与交接：乙方离任时应配合甲方进行离任审计与工作交接，移交印章、证照、合同、财务资料、账号权限及未了结事项；离任后仍应遵守保密义务与依法约定的竞业限制义务。",
            "（五）股权激励：乙方如获授甲方股权/期权激励的，按甲方依法制定的激励计划及双方另行签署的授予协议执行，与本合同劳动关系相互独立。",
        ]))
    elif pos == "medical":
        modules.append(("医疗岗位特别约定", [
            "（一）执业资质：乙方应持续具备履行岗位职责所需的执业资格、职称或上岗资质，并按甲方要求办理执业注册/变更手续；资质失效、被暂停或未延续的，按本合同及法律规定处理，甲方应及时核查原因并给予合理补正、培训或调岗安排，不直接以严重违纪解除。",
            "（二）依法执业与医疗质量：乙方应遵守医疗卫生法律法规、诊疗规范与甲方依法制定并公示的医疗质量安全制度，保护患者隐私与个人信息，不得泄露患者病历、健康信息。",
            "（三）值班与排班：乙方应接受与医疗岗位相适应的值班、轮班、急诊或节假日排班安排；甲方依法制定并公示排班周期、休息调休与加班认定规则，保障乙方休息休假权利并依法支付加班工资或安排补休。",
            "（四）职业防护与健康：甲方为乙方提供必要的防护用品、感染防控培训与职业健康检查；乙方应遵守院感防控与职业暴露处置流程。",
            "（五）继续教育：甲方支持乙方参加继续教育与培训，相关费用与培训服务期按甲方依法制定并公示的制度或双方签署的培训服务期协议执行。",
        ]))
    elif pos == "factory":
        modules.append(("工厂/门店岗位特别约定", [
            "（一）排班与生产安排：甲方根据生产经营需要依法制定并公示排班制度；乙方应遵守排班、交接班与生产纪律。实行综合计算工时或不定时工作制的岗位，须经劳动行政部门批准后执行；加班按法律规定支付加班工资或安排补休。",
            "（二）安全生产：乙方应严格遵守安全操作规程和设备操作规范，正确佩戴和使用劳动防护用品，不违章作业；发现事故隐患应及时报告。",
            "（三）职业危害防护：乙方从事接触职业病危害作业的，甲方依法告知职业危害及后果，组织职业健康检查并提供防护设施；乙方应配合职业健康检查。",
            "（四）生产纪律与财物管理：乙方应爱护甲方设备、工具与物料，不得擅自携带、转移或私拿甲方财物；造成实际损失的，按本合同及依法制定并公示的制度处理。",
            "（五）门店/仓储岗位：涉及门店收银、库存或仓储管理的，乙方应按甲方制度履行盘点、交接与账务核对义务，不得私自收款、截留货款或篡改库存数据。",
        ]))
    elif pos == "field":
        modules.append(("驻外/外派特别约定", [
            "（一）派驻安排：乙方同意根据岗位职责和业务需要，接受甲方安排的驻外、异地派驻或项目支持。派驻地点为：%s；派驻期限为：%s；甲方应合理确定派驻地点、期限、汇报机制、返岗安排及差旅报销标准。" % (args.field_location or PH, args.field_duration or "__________（如：自____年__月__日起至____年__月__日止）"),
            "（二）工作地点范围：乙方的工作区域为%s；甲方在合理区域内安排乙方开展业务、出差、驻场支持的，乙方应予配合；跨区域长期调动按本合同关于工作内容和工作地点的约定履行重大变更程序。" % (args.region or PH),
            "（三）驻外支持：乙方派驻期间的差旅、住宿、通讯等费用按照甲方依法制定并公示的差旅及驻外管理制度执行；驻外补贴、探亲安排等按制度或双方书面约定执行，不构成法定义务以外的无条件承诺。",
            "（四）汇报与考勤：乙方派驻期间应按甲方要求提交工作计划与工作报告，通过甲方指定方式完成考勤；甲方应关注乙方工作与生活安全，发生紧急情况时乙方应及时报告。",
            "（五）返岗安排：派驻期满或项目结束后，乙方应按甲方通知返回原岗位或同区域相近岗位；确需调整岗位或工作地点的，按本合同关于工作内容和工作地点的约定处理。",
        ]))

    modules.append(("其他约定", [
        "（一）本合同未尽事宜，按国家、地方有关法律法规及甲方依法制定并公示或告知的规章制度执行；规章制度与本合同不一致的，以法律法规及双方书面约定为准。",
        "（二）本合同附件为本合同不可分割的组成部分，与本合同具有同等法律效力；附件包括：岗位说明书、录用条件确认书、《员工手册》签收页、薪酬绩效制度告知页、保密协议（如有）、竞业限制协议（如有）、培训服务期协议（如有）。",
        "（三）本合同一式两份，甲乙双方各执一份，具有同等法律效力。",
        "（四）本合同自甲乙双方签字（盖章）之日起生效；双方签署日期不一致的，以最后一方签署日期为准。",
    ]))

    meta = {
        "term": term, "term_label": TERM_LABELS[term], "position": pos, "position_label": pinfo["label"],
        "years": years, "start": start.isoformat() if start else None, "end": end.isoformat() if end else None,
        "trial_months": trial, "noncompete": noncompete, "work_hours": work_hours,
        "warnings": warnings, "region": region,
        "party_a": a, "party_b": b, "salary": salary, "trial_salary": trial_salary,
        "salary_basic": salary_basic, "payday": payday, "position_name": position_name,
        "department": department, "location": location,
        "article_count": len(modules),
    }
    return modules, meta, warnings


def strategy_card(meta: Dict[str, Any]) -> str:
    term = meta["term"]
    pinfo = POSITIONS[meta["position"]]
    trial = meta["trial_months"]
    nc = meta["noncompete"]
    if trial > 0:
        trial_text = "是，建议 %d 个月（当前合同期限适用法定上限 %d 个月，建议不顶格约定）" % (trial, _trial_cap(term, meta["years"]))
    elif term == "task":
        trial_text = "否（以完成一定工作任务为期限的劳动合同不得约定试用期）"
    else:
        trial_text = "否（不约定试用期，降低试用期考核与解除举证风险）"
    if nc:
        nc_text = "是，对接触核心商业秘密/客户资源的岗位启动；期限不超过二年，按月支付经济补偿（建议不低于离职前12个月平均工资的30%且不低于当地最低工资）"
    else:
        nc_text = "否，该岗位暂不纳入竞业限制人员范围；如后续接触核心商业秘密，可另行签署专项《竞业限制协议》"
    lines = [
        "> **推荐合同类型**：%s" % TERM_LABELS[term],
        "> **是否建议试用期**：%s" % trial_text,
        "> **是否建议竞业限制**：%s" % nc_text,
        "> **用工风险等级**：%s" % pinfo["risk"],
        "> **推荐模板版本**：%s" % pinfo["label"],
    ]
    return "\n".join(lines)


def _cn_num(n: int) -> str:
    cn = "零一二三四五六七八九十"
    if n <= 10:
        return cn[n]
    if n < 20:
        return "十" + cn[n - 10]
    if n < 100:
        return cn[n // 10] + "十" + (cn[n % 10] if n % 10 else "")
    return str(n)


def render_markdown(modules: List[Tuple[str, List[str]]], meta: Dict[str, Any], args: argparse.Namespace) -> str:
    a, b = meta["party_a"], meta["party_b"]
    L: List[str] = []
    L.append(strategy_card(meta))
    L.append("")
    if meta["warnings"]:
        L.append("> **生成提示**：" + "；".join(meta["warnings"]))
        L.append("")
    L.append("# 劳动合同")
    L.append("")
    L.append("### 甲方（用人单位）信息")
    L.append("")
    L.append("- 甲方（用人单位）名称：%s" % a["name"])
    L.append("- 统一社会信用代码：%s" % a["code"])
    L.append("- 注册地址：%s" % a["address"])
    L.append("- 经营地（如有）：%s" % (args.party_a_business_address or PH))
    L.append("- 法定代表人或主要负责人：%s" % a["legal"])
    L.append("- 联系电话：%s" % a["phone"])
    L.append("")
    L.append("### 乙方（劳动者）信息")
    L.append("")
    L.append("- 乙方（劳动者）姓名：%s" % b["name"])
    L.append("- 身份证号码/护照号码/其他有效身份证件号码：%s" % b["id"])
    L.append("- 户籍地址：%s" % b["hukou"])
    L.append("- 有效通讯地址：%s" % b["address"])
    L.append("- 联系电话：%s" % b["phone"])
    L.append("- 电子邮箱：%s" % b["email"])
    L.append("- 紧急联系人：%s" % b["emergency"])
    L.append("- 紧急联系人关系：%s" % b["relation"])
    L.append("- 紧急联系人电话：%s" % b["emergency_phone"])
    L.append("")
    for idx, (title, lines) in enumerate(modules, start=1):
        L.append("## 第%s条 %s" % (_cn_num(idx), title))
        L.append("")
        for line in lines:
            L.append(line)
            L.append("")
    L.append("甲方（盖章）：%s" % (a["name"] if args.party_a else PH))
    L.append("")
    L.append("法定代表人或授权代表：%s" % (args.party_a_legal or PH))
    L.append("")
    L.append("乙方（签字）：%s" % (b["name"] if args.party_b else PH))
    L.append("")
    L.append("签订日期：%s" % _fmt_date(_parse_date(args.sign_date) if args.sign_date else None))
    L.append("")
    handled = [
        "合同期限类型、起止日期及续订/终止安排（固定期限/无固定期限/以完成一定工作任务为期限）",
        "试用期期限与法定上限、试用期工资不低于约定工资80%且不低于最低工资、录用条件与考核告知",
        "工作内容、工作地点与调岗调地边界（区分合理调整与重大变更）",
        "工时制度（标准/综合计算/不定时）、加班审批例外、休息休假与排班规则",
        "工资结构、月工资标准、发薪日、绩效/提成依据、加班工资基数原则与代扣代缴",
        "自用工之日起依法缴纳社会保险，不得以补贴替代或试用期不缴",
        "保密范围、期限、例外、返还销毁与实际损失赔偿",
        "职务成果知识产权归属、署名权与开源合规、背景知识产权",
        "专项培训服务期与违约金上限（不超过培训费用及未履行部分分摊）",
        "竞业限制（如适用）：人员范围、地域、期限不超过二年、经济补偿、解除与违约责任",
        "规章制度民主程序与公示告知、合同变更书面化、申诉不影响法定救济",
        "解除/终止法定情形、经济补偿与违法解除赔偿金依法执行、离职证明与社保转移",
        "违约责任以实际损失为限、不约定一般性违约金、不收取押金或罚款、不以未交接拒付工资",
        "文书送达地址/电子送达/变更通知与仲裁诉讼送达衔接、劳动争议仲裁前置",
    ]
    if meta["position"] != "general":
        handled.append("%s专项强化条款（岗位职责与风险场景）" % POSITIONS[meta["position"]]["label"])
    L.append("【已重点处理以下用工风险相关条款】")
    L.append("")
    for h in handled:
        L.append("- " + h)
    L.append("")
    L.append("## 待补充字段和可选条款确认清单")
    L.append("")
    L.append("- **主体信息**：甲方名称、统一社会信用代码、注册地址、经营地、法定代表人或主要负责人、联系电话；乙方姓名、身份证件号码、户籍地址、有效通讯地址、联系电话、电子邮箱、紧急联系人、关系及电话。")
    L.append("- **期限与试用期**：合同起止日期（或起始日/工作任务名称）；试用期起止日期（如约定）；签约日期与用印审批。")
    L.append("- **岗位与薪酬**：岗位名称、所属部门、工作地点、月工资标准、基本工资、试用期工资、发薪日、绩效/提成制度及签收。")
    if meta["noncompete"]:
        L.append("- **竞业限制**：适用人员确认、补偿支付日、支付账户、竞业范围（行业/地域）、启动及解除通知模板；建议另行签署《竞业限制协议》细化。")
    if meta["work_hours"] != "standard":
        L.append("- **特殊工时**：综合计算工时/不定时工作制须先取得劳动行政部门批准（明确岗位、周期），未获批前按标准工时执行。")
    if meta["position"] in ("factory", "medical", "field"):
        L.append("- **岗位专项**：职业危害告知与体检、资格证书/资质台账、派驻地点/期限/差旅与驻外制度等按实际岗位补齐。")
    L.append("- **配套文件**：岗位说明书、录用条件确认书、员工手册/规章制度签收、绩效考核表、保密协议、培训服务期协议、竞业限制协议、送达地址确认书（按需）。")
    L.append("")
    L.append("## 导出说明")
    L.append("")
    L.append("- 本文件包含策略判断卡与完整合同；生成的 DOCX 仅包含合同正文（不含策略卡、已处理事项与待补充清单）。")
    L.append("- 修改正式合同正文后，可用 `python3 .skills/labor-contract/scripts/labor_generate.py docx --input <确认稿.md> --output out/劳动合同.docx` 重新生成 Word。")
    L.append("- 待填占位符以 `__________`、`____年__月__日` 表示；签署前用最终信息替换并删除本说明。")
    L.append("")
    return "\n".join(L)


TITLE_RE = re.compile(r"^劳动合同(?:（.*?）)?$")
MARKDOWN_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
CHAPTER_RE = re.compile(r"^(第[一二三四五六七八九十百]+[章节条]|[一二三四五六七八九十]+、).+")
ARTICLE_RE = re.compile(r"^第[一二三四五六七八九十百]+条\s*.+")
MARKDOWN_BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
MARKDOWN_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)(.*?)(?<!\*)\*(?!\*)")
MARKDOWN_CODE_RE = re.compile(r"`([^`]*)§")
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
PLACEHOLDER_RE = re.compile(r"(人民币_{2,}元/月|第_{2,}种|_{2,}年_{2,}月_{2,}日|（\s*）|_{2,})")
KEY_CLAUSE_KEYWORDS = ("试用期", "劳动报酬", "保密", "知识产权", "竞业限制", "离职交接", "文书送达")
CONTRACT_START_RE = re.compile(r"^(?:#+\s*)?劳动合同(?:（.*?）)?$")
EXCLUDED_SECTION_MARKERS = ("【已重点处理以下用工风险相关条款】", "待补充字段和可选条款确认清单", "待补充字段", "可选条款确认清单", "导出说明", "DOCX 生成选择")
EMPTY_FIELD_RE = re.compile(r"(?P<label>[^\s：:]{1,30}[为是]：)\s*(?P<punct>[，。；])")
EMPTY_VALUE_AFTER_COLON_RE = re.compile(r"(?P<label>[^\s：:\n]{1,30}：)\s*(?P<punct>[，。；])")
EMPTY_TRAILING_COLON_RE = re.compile(r"(?m)^((?:[-*+]\s+|•\s*)?[^：:\n]{1,40}[：:])[ \t]*$")
LABEL_PREFIXES = ("甲方（用人单位）", "乙方（劳动者）", "名称", "统一社会信用代码", "注册地址", "经营地", "法定代表人", "联系电话", "姓名", "身份证号码", "户籍地址", "有效通讯地址", "电子邮箱", "紧急联系人", "签订日期", "日期：")


def set_run_font(run, size: int = 11, bold: bool = False, highlight=None) -> None:
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.bold = bold
    if highlight is not None:
        run.font.highlight_color = highlight
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "宋体")


def set_paragraph_spacing(paragraph, before: float = 0, after: float = 6, line: float = 1.25) -> None:
    paragraph.paragraph_format.space_before = Pt(before)
    paragraph.paragraph_format.space_after = Pt(after)
    paragraph.paragraph_format.line_spacing = line


def set_document_defaults(document: Document) -> None:
    section = document.sections[0]
    section.top_margin = Pt(72)
    section.bottom_margin = Pt(72)
    section.left_margin = Pt(72)
    section.right_margin = Pt(72)
    styles = document.styles
    normal = styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(11)
    rpr = normal._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "宋体")
    for style_name in ("Heading 1", "Heading 2", "Heading 3"):
        style = styles[style_name]
        style.font.name = "Times New Roman"
        rpr = style._element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), "宋体")
        style.font.bold = True


def add_title(document: Document, text: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_paragraph_spacing(paragraph, before=0, after=14, line=1.2)
    run = paragraph.add_run(text)
    set_run_font(run, size=18, bold=True)


def add_heading(document: Document, text: str, level: int) -> None:
    paragraph = document.add_paragraph()
    set_paragraph_spacing(paragraph, before=8, after=6, line=1.2)
    paragraph.style = document.styles["Heading %d" % min(level, 3)]
    run = paragraph.add_run(text)
    highlight = WD_COLOR_INDEX.BRIGHT_GREEN if is_key_clause_heading(text) else None
    set_run_font(run, size=14 if level == 1 else 12, bold=True, highlight=highlight)


def clean_markdown_inline(text: str) -> str:
    cleaned = text.strip()
    previous = None
    while cleaned != previous:
        previous = cleaned
        cleaned = MARKDOWN_LINK_RE.sub(r"\1", cleaned)
        cleaned = MARKDOWN_CODE_RE.sub(r"\1", cleaned)
        cleaned = MARKDOWN_BOLD_RE.sub(r"\1", cleaned)
        cleaned = MARKDOWN_ITALIC_RE.sub(r"\1", cleaned)
    return cleaned


def is_key_clause_heading(text: str) -> bool:
    return any(keyword in text for keyword in KEY_CLAUSE_KEYWORDS)


def split_label_and_value(text: str) -> Optional[Tuple[str, str]]:
    if "：" not in text:
        return None
    label, value = text.split("：", 1)
    label = label.strip()
    value = value.lstrip()
    if not any(label.startswith(prefix) for prefix in LABEL_PREFIXES):
        return None
    return label + "：", value


def add_placeholder_aware_run(paragraph, text: str, *, bold: bool = False, size: int = 11) -> None:
    start = 0
    for match in PLACEHOLDER_RE.finditer(text):
        if match.start() > start:
            run = paragraph.add_run(text[start:match.start()])
            set_run_font(run, size=size, bold=bold)
        run = paragraph.add_run(match.group(0))
        set_run_font(run, size=size, bold=bold, highlight=WD_COLOR_INDEX.YELLOW)
        start = match.end()
    if start < len(text):
        run = paragraph.add_run(text[start:])
        set_run_font(run, size=size, bold=bold)


def add_segmented_runs(paragraph, text: str, *, default_size: int = 11) -> None:
    label_split = split_label_and_value(text)
    if label_split:
        label, value = label_split
        run = paragraph.add_run(label)
        set_run_font(run, size=default_size, bold=True)
        if value:
            add_placeholder_aware_run(paragraph, value, size=default_size)
        return
    add_placeholder_aware_run(paragraph, text, size=default_size)


def normalize_input(text: str) -> List[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return [line.rstrip() for line in normalized.split("\n")]


def repair_empty_placeholders(text: str) -> str:
    def replace_empty_field(match: re.Match) -> str:
        return "%s__________%s" % (match.group("label"), match.group("punct"))
    repaired = EMPTY_FIELD_RE.sub(replace_empty_field, text)
    repaired = EMPTY_VALUE_AFTER_COLON_RE.sub(replace_empty_field, repaired)
    repaired = EMPTY_TRAILING_COLON_RE.sub(lambda m: m.group(1) + "__PLACEHOLDER__", repaired)
    repaired = repaired.replace("__PLACEHOLDER__", "__________")
    return repaired


def extract_contract_text(text: str) -> str:
    lines = normalize_input(text)
    if not lines:
        return ""
    start_idx = 0
    for idx, raw_line in enumerate(lines):
        if CONTRACT_START_RE.match(raw_line.strip()):
            start_idx = idx
            break
    trimmed = lines[start_idx:]
    end_idx = len(trimmed)
    for idx, raw_line in enumerate(trimmed):
        line = clean_markdown_inline(raw_line.strip())
        if any(line.startswith(marker) for marker in EXCLUDED_SECTION_MARKERS):
            end_idx = idx
            break
    contract_lines = trimmed[:end_idx]
    while contract_lines and not contract_lines[-1].strip():
        contract_lines.pop()
    return repair_empty_placeholders("\n".join(contract_lines).strip())


def write_docx(text: str, output_path: Path) -> None:
    document = Document()
    set_document_defaults(document)
    lines = normalize_input(text)
    previous_blank = True
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            previous_blank = True
            continue
        m = MARKDOWN_HEADING_RE.match(line)
        if m:
            heading_level = len(m.group(1))
            heading_text = clean_markdown_inline(m.group(2))
            if TITLE_RE.match(heading_text):
                add_title(document, heading_text)
            else:
                add_heading(document, heading_text, min(heading_level, 3))
            previous_blank = False
            continue
        line = clean_markdown_inline(line)
        if line.startswith("- "):
            line = "• " + line[2:].strip()
        if TITLE_RE.match(line) and previous_blank:
            add_title(document, line)
        elif CHAPTER_RE.match(line) or ARTICLE_RE.match(line):
            add_heading(document, line, 2)
        elif line.startswith(("甲方（盖章）", "乙方（签字）", "法定代表人或授权代表", "签订日期：", "日期：")):
            paragraph = document.add_paragraph()
            set_paragraph_spacing(paragraph, before=2, after=4, line=1.2)
            add_segmented_runs(paragraph, line, default_size=11)
        else:
            paragraph = document.add_paragraph()
            set_paragraph_spacing(paragraph)
            add_segmented_runs(paragraph, line)
        previous_blank = False
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output_path))


def cmd_generate(args: argparse.Namespace) -> int:
    modules, meta, warnings = build_contract(args)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = args.name or ("劳动合同_" + POSITIONS[args.position]["label"].replace("/", "_"))
    safe = "".join(ch if (ch.isalnum() or ch in "._-" or "\u4e00" <= ch <= "\u9fff") else "_" for ch in name).strip("_") or "劳动合同"
    md = render_markdown(modules, meta, args)
    md_path = out_dir / (safe + ".md")
    md_path.write_text(md, encoding="utf-8")
    meta_out = out_dir / (safe + "_meta.json")
    # 元数据只留合同字段与策略卡；不再重复写原始命令行 args（避免敏感字段二次落盘，也减少泄漏面）。
    # _meta.json 只写非敏感结构字段与策略卡；当事人、证件号、薪资、日期原文只进入合同 Markdown/DOCX 交付物，不二次落到元数据。
    meta_public = {k: meta[k] for k in ("term", "term_label", "position", "position_label", "years",
                                      "trial_months", "noncompete", "work_hours", "region", "payday",
                                      "article_count")}
    meta_out.write_text(json.dumps({"meta": meta_public, "strategy": strategy_card(meta)}, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["劳动合同已生成（%s / %s）：%d 条条款，试用期 %d 个月，竞业限制：%s。" % (meta["term_label"], meta["position_label"], meta["article_count"], meta["trial_months"], "含" if meta["noncompete"] else "不含")]
    for w in warnings:
        lines.append("提示：" + w)
    lines.append("预览与合同正文（Markdown）：%s" % md_path)
    if not args.no_docx:
        docx_path = out_dir / (safe + ".docx")
        contract_text = extract_contract_text(md)
        if not contract_text:
            print("错误：未能从生成的文本中提取合同正文", file=sys.stderr)
            return 1
        write_docx(contract_text, docx_path)
        lines.append("合同 DOCX（仅合同正文，不含策略卡）：%s" % docx_path)
    lines.append("结构字段与策略卡：%s" % meta_out)
    print("\n".join(lines))
    return 0


def cmd_docx(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if not src.is_file():
        print("错误：输入文件不存在: %s" % args.input, file=sys.stderr)
        return 2
    text = src.read_text(encoding="utf-8-sig")
    contract_text = extract_contract_text(text)
    if not contract_text:
        print("错误：未在输入中识别到合同正文（需包含“# 劳动合同”标题行）", file=sys.stderr)
        return 1
    n = len(re.findall(r"^#{2,3}\s+", contract_text, flags=re.M))
    out = Path(args.output)
    write_docx(contract_text, out)
    print("DOCX 已生成：%s（%d 个章节/条款标题，正文 %d 字符；仅合同正文）" % (out, n, len(contract_text)))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="labor_generate.py", description="中国大陆劳动合同起草与 DOCX 生成（固定期限/无固定期限/以完成一定工作任务为期限；通用/销售/技术/高管/医疗/工厂门店/驻外外派强化版）。")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("generate", help="生成劳动合同（Markdown 预览 + DOCX）")
    p.add_argument("--term", choices=["fixed", "open", "task"], default="fixed", help="合同期限类型：fixed 固定期限（默认）/ open 无固定期限 / task 以完成一定工作任务为期限")
    p.add_argument("--position", choices=list(POSITIONS.keys()), default="general", help="岗位强化模板：general/sales/tech/executive/medical/factory/field")
    p.add_argument("--out-dir", "-o", default="labor_contract_output", help="输出目录（默认 labor_contract_output）")
    p.add_argument("--name", default=None, help="输出文件名（不含扩展名；默认 劳动合同_<模板版本>）")
    p.add_argument("--years", type=float, default=3, help="固定期限合同年数（默认 3；仅在 --term fixed 时生效；支持 0.5 等小数）")
    p.add_argument("--start", default=None, help="合同起始日 YYYY-MM-DD（未提供则留占位符）")
    p.add_argument("--end", default=None, help="合同终止日 YYYY-MM-DD（固定期限；未提供且给了 --start 时按 --years 自动计算）")
    p.add_argument("--task-name", default=None, help="以完成一定工作任务为期限时的工作任务名称/内容")
    p.add_argument("--trial", type=int, default=None, help="试用期月数（省略=按期限自动建议且不超过法定上限；0=不约定；超过上限按上限调整并提示）")
    p.add_argument("--no-trial", action="store_true", help="不约定试用期")
    p.add_argument("--noncompete", action="store_true", help="强制加入竞业限制条款（仅对法定适用人员）")
    p.add_argument("--no-noncompete", action="store_true", help="不加入竞业限制条款（即使岗位默认建议）")
    p.add_argument("--work-hours", choices=["standard", "comprehensive", "irregular"], default="standard", help="工时制度（comprehensive/irregular 需已取得劳动行政部门批准）")
    p.add_argument("--hours-period", default="月", help="综合计算工时周期（周/月/季/年，默认 月）")
    p.add_argument("--region", default=None, help="业务区域/竞业限制地域（如 北京市、华东地区）")
    p.add_argument("--field-location", default=None, help="驻外/外派岗位的派驻地点（未提供则占位符）")
    p.add_argument("--field-duration", default=None, help="驻外/外派岗位的派驻期限（如 自2026年1月1日起至2027年1月1日止；未提供则占位符）")
    p.add_argument("--position-name", default=None, help="岗位名称（未提供则占位符）")
    p.add_argument("--department", default=None, help="所属部门（未提供则占位符）")
    p.add_argument("--location", default=None, help="初始工作地点（未提供则占位符）")
    p.add_argument("--salary", default=None, help="月工资标准（元，仅数字；如 12000）")
    p.add_argument("--salary-basic", default=None, help="基本工资（元；未提供时若给了 --salary 则同月工资，否则占位符）")
    p.add_argument("--trial-salary", default=None, help="试用期工资（元；未提供则占位符）")
    p.add_argument("--payday", default=None, help="每月发薪日（如 10；未提供则占位符）")
    p.add_argument("--party-a", default=None, help="甲方（用人单位）名称")
    p.add_argument("--party-a-code", default=None, help="甲方统一社会信用代码")
    p.add_argument("--party-a-address", default=None, help="甲方注册地址")
    p.add_argument("--party-a-business-address", default=None, help="甲方经营地（如有）")
    p.add_argument("--party-a-legal", default=None, help="甲方法定代表人或主要负责人")
    p.add_argument("--party-a-phone", default=None, help="甲方联系电话")
    p.add_argument("--party-b", default=None, help="乙方（劳动者）姓名")
    p.add_argument("--party-b-id", default=None, help="乙方身份证件号码")
    p.add_argument("--party-b-hukou", default=None, help="乙方户籍地址")
    p.add_argument("--party-b-address", default=None, help="乙方有效通讯地址")
    p.add_argument("--party-b-phone", default=None, help="乙方联系电话")
    p.add_argument("--party-b-email", default=None, help="乙方电子邮箱")
    p.add_argument("--emergency-contact", default=None, help="紧急联系人")
    p.add_argument("--emergency-relation", default=None, help="紧急联系人关系")
    p.add_argument("--emergency-phone", default=None, help="紧急联系人电话")
    p.add_argument("--sign-date", default=None, help="签订日期 YYYY-MM-DD（未提供则占位符）")
    p.add_argument("--industry", default=None, help="行业类型（用于策略提示，不影响条款）")
    p.add_argument("--no-docx", action="store_true", help="仅生成 Markdown，不生成 DOCX")
    p.set_defaults(func=cmd_generate)

    p2 = sub.add_parser("docx", help="把已确认的合同 Markdown 转换为 DOCX（仅合同正文）")
    p2.add_argument("--input", "-i", required=True, help="UTF-8 文本/Markdown（以“# 劳动合同”开始为正文）")
    p2.add_argument("--output", "-o", required=True, help="输出 .docx 路径")
    p2.set_defaults(func=cmd_docx)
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

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Guncat Skills v2 法务技能回归测试：contract-review / labor-contract / patent-drafting。

运行：
  python3 -m unittest discover -s test/skills-harness -p 'legal_skills_test.py' -v
  python3 test/skills-harness/legal_skills_test.py

只依赖随包 python-docx / pypdf / 标准库；全部输入为测试内生成的合成样例，不联网、不使用真实个人/商业信息。
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
sys.dont_write_bytecode = True
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
CONTRACT_DIR = SKILLS / "contract-review"
LABOR_DIR = SKILLS / "labor-contract"
PATENT_DIR = SKILLS / "patent-drafting"
CONTRACT_CLI = CONTRACT_DIR / "scripts" / "contract_review.py"
LABOR_REVIEW = LABOR_DIR / "scripts" / "labor_review.py"
LABOR_GEN = LABOR_DIR / "scripts" / "labor_generate.py"
PATENT_CLI = PATENT_DIR / "scripts" / "patent_build.py"

sys.path.insert(0, str(ROOT / "test" / "skills-harness"))


def run(script: Path, args, timeout: int = 120):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(script)] + [str(a) for a in args],
        capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env,
    )


def make_docx(path: Path, paragraphs) -> Path:
    from docx import Document
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    doc.save(str(path))
    return path


def docx_paragraph_texts(path: Path):
    from docx import Document
    return [p.text for p in Document(str(path)).paragraphs]


def comment_count(path: Path) -> int:
    with zipfile.ZipFile(str(path)) as z:
        if "word/comments.xml" not in z.namelist():
            return 0
        xml = z.read("word/comments.xml").decode("utf-8")
    return len(re.findall(r"<w:comment\b", xml))


def minimal_pdf(path: Path, text: str = "Service Agreement") -> Path:
    """生成只含一行 ASCII 文本的极小 PDF（用于验证 pypdf 文本层解析路径）。"""
    content_stream = ("BT /F1 12 Tf 72 720 Td (" + text + ") Tj ET").encode("ascii")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content_stream)).encode("ascii") + b" >>\nstream\n" + content_stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += str(i).encode("ascii") + b" 0 obj\n" + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 " + str(len(objs) + 1).encode("ascii") + b"\n0000000000 65535 f \n"
    for off in offsets[1:]:
        out += ("%010d 00000 n \n" % off).encode("ascii")
    out += b"trailer\n<< /Size " + str(len(objs) + 1).encode("ascii") + b" /Root 1 0 R >>\nstartxref\n" + str(xref_pos).encode("ascii") + b"\n%%EOF\n"
    path.write_bytes(bytes(out))
    return path


CONTRACT_PARAS = [
    "软件定制开发合同",
    "合同编号：HT-2026-018",
    "甲方（委托方）：北京星河科技有限公司",
    "统一社会信用代码：91110108MA01ABCD1X",
    "住所：北京市海淀区中关村大街1号",
    "乙方（受托方）：上海云帆软件有限公司",
    "统一社会信用代码：91310115MA1K2XYZ3B",
    "住所：上海市浦东新区张江路88号",
    "鉴于甲方拟委托乙方开发零售数据中台系统，双方经友好协商，订立本合同。",
    "第一条 项目内容",
    "1.1 乙方为甲方定制开发零售数据中台系统，包含数据采集、清洗、指标计算与可视化看板，具体功能清单见附件一《需求规格说明书》。",
    "1.2 乙方应于2026年3月31日前完成开发并交付源代码、部署文档及测试报告。",
    "第二条 合同价款与支付",
    "2.1 合同总价为人民币（大写）壹佰贰拾万元整（¥1,200,000.00），该价款为含税价，增值税税率6%。",
    "2.2 付款方式：合同签订后5个工作日内，甲方支付预付款30%；项目验收合格后支付40%；质保期满后支付10%。",
    "2.3 甲方付款前，乙方应开具等额增值税专用发票。",
    "2.4 乙方逾期交付的，每逾期一日，按合同总价的0.5%向甲方支付违约金。",
    "第三条 交付与验收",
    "3.1 甲方应在收到乙方交付成果后10个工作日内完成验收。",
    "3.2 甲方逾期未提出异议的，视为验收合格。",
    "3.3 验收合格后，甲方不得再对软件质量提出异议。",
    "第四条 知识产权",
    "4.1 本项目形成的全部源代码、文档、设计成果等知识产权归乙方所有。",
    "4.2 甲方对项目成果享有永久、免费的使用权。",
    "第五条 保密",
    "5.1 双方对在合作中知悉的对方商业秘密承担永久保密义务。",
    "5.2 违反保密义务的一方应赔偿对方因此遭受的全部损失。",
    "第六条 违约责任",
    "6.1 甲方逾期付款的，每日按应付未付款项的0.1%支付违约金。",
    "6.2 甲方违约的，应承担一切法律责任并赔偿乙方全部损失。",
    "6.3 乙方不承担任何间接损失赔偿责任。",
    "6.4 甲方有权随时单方解除本合同，无需承担任何责任。",
    "第七条 争议解决",
    "7.1 因本合同发生的争议，双方应协商解决；协商不成的，提交上海仲裁委员会仲裁，或向乙方所在地人民法院提起诉讼。",
    "第八条 其他",
    "8.1 本合同自双方签字盖章之日起生效，有效期自2025年1月1日起至2025年12月31日止。",
    "8.2 本合同一式两份，双方各执一份。",
    "甲方（盖章）：北京星河科技有限公司",
    "法定代表人或授权代表：__________",
    "乙方（盖章）：上海云帆软件有限公司",
    "法定代表人或授权代表：__________",
    "签订日期：____年__月__日",
]


# ===========================================================================
# 1. contract-review
# ===========================================================================
class ContractReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="legal_contract_test_"))
        cls.docx = make_docx(cls.tmp / "contract.docx", CONTRACT_PARAS)
        cls.out = cls.tmp / "out_a"
        cls.proc = run(CONTRACT_CLI, ["review", "--input", cls.docx, "--party", "甲方", "--today", "2026-12-24",
                                      "--output-dir", cls.out, "--annotate"])
        cls.result = json.loads((cls.out / "软件定制开发合同_findings.json").read_text(encoding="utf-8"))
        cls.by_rule = {}
        for f in cls.result["findings"]:
            cls.by_rule.setdefault(f["rule_id"], []).append(f)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_help_and_parse(self):
        h = run(CONTRACT_CLI, ["--help"])
        self.assertEqual(h.returncode, 0)
        self.assertIn("review", h.stdout)
        out = self.tmp / "parsed.json"
        p = run(CONTRACT_CLI, ["parse", "--input", self.docx, "--output", out])
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["format"], "docx")
        self.assertEqual(data["meta"]["title"], "软件定制开发合同")
        headings = [c["heading"] for c in data["clauses"]]
        self.assertEqual(headings[0], "首部/前言")
        self.assertEqual(len([h for h in headings if h.startswith("第")]), 8)
        self.assertIn("第二条 合同价款与支付", headings)

    def test_review_outputs_and_report(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertTrue((self.out / "软件定制开发合同_审查报告.md").is_file())
        self.assertTrue((self.out / "软件定制开发合同_审查报告.docx").is_file())
        self.assertTrue((self.out / "软件定制开发合同_findings.json").is_file())
        self.assertTrue((self.out / "软件定制开发合同_clauses.json").is_file())
        md = (self.out / "软件定制开发合同_审查报告.md").read_text(encoding="utf-8")
        for heading in ["# 合同审查报告", "## 一、审查概况", "## 二、结论与风险矩阵", "## 三、审查意见明细",
                        "## 四、确定性事实与结构核验", "## 五、立场闸门过滤清单", "## 六、审查范围、边界与人工复核提示"]:
            self.assertIn(heading, md)
        self.assertIn("分期付款比例合计不等于 100%", md)
        from docx import Document
        d = Document(str(self.out / "软件定制开发合同_审查报告.docx"))
        self.assertGreaterEqual(len(d.tables), 8)
        self.assertTrue(any("合同审查报告" in p.text for p in d.paragraphs))

    def test_deterministic_amounts_dates_refs(self):
        checks = self.result["checks"]
        self.assertEqual(checks["amounts"]["total"], 1200000.0)
        self.assertEqual(checks["amounts"]["total_upper"], 1200000.0)
        self.assertEqual(checks["amounts"]["percent_sum"], 80.0)
        self.assertIn("A-3", self.by_rule)
        self.assertEqual(self.by_rule["A-3"][0]["level"], "P0")
        self.assertIn("A-7", self.by_rule)
        self.assertEqual(self.by_rule["A-7"][0]["level"], "P0")
        self.assertIn("2025-12-31", self.by_rule["A-7"][0]["explanation"])
        self.assertEqual(checks["dates"]["ranges"][0]["start"], "2025-01-01")
        self.assertEqual(checks["dates"]["ranges"][0]["end"], "2025-12-31")
        # 大写正确时不应误报 A-1
        self.assertNotIn("A-1", self.by_rule)
        self.assertEqual(checks["parties"]["甲方"], "北京星河科技有限公司")
        self.assertEqual(checks["parties"]["乙方"], "上海云帆软件有限公司")
        # 引用核验：条款 1-8 存在；无错误交叉引用
        self.assertTrue(checks["cross_refs"]["available"])
        self.assertEqual(checks["cross_refs"]["existing_articles"], list(range(1, 9)))
        self.assertNotIn("A-8", self.by_rule)

    def test_direction_gate_party_a(self):
        rules = set(self.by_rule)
        # 我方（甲方）承担的风险应保留
        self.assertIn("R-IP-OWNERSHIP-OTHER", rules)
        self.assertIn("R-ACCEPTANCE-DEEMED", rules)
        self.assertIn("R-UNLIMITED-LIAB", rules)
        self.assertEqual(len(self.by_rule["R-UNLIMITED-LIAB"]), 1, "仅 6.2 为无限责任；6.4 '无需承担' 不应误报")
        self.assertNotIn("无需承担", self.by_rule["R-UNLIMITED-LIAB"][0]["quote"])
        # 对我方有利/中性：对方逾期违约金、我方随时解除、我方免责 → 不进入 findings，记入闸门丢弃
        self.assertNotIn("R-TERMINATE-ANYTIME-OTHER", rules)
        self.assertNotIn("R-EXEMPT-ALL-OTHER", rules)
        overdue_quotes = [f["quote"] for f in self.by_rule.get("R-OVERDUE-HIGH", [])]
        self.assertTrue(all("乙方逾期交付" not in q for q in overdue_quotes))
        self.assertTrue(any("甲方逾期付款" in q for q in overdue_quotes))
        discarded = {g["rule_id"] for g in self.result["gate_discarded"]}
        self.assertIn("R-TERMINATE-ANYTIME-OTHER", discarded)
        self.assertIn("R-OVERDUE-HIGH", discarded)
        self.assertEqual(self.result["meta"]["party"], "甲方")
        # 仲裁机构已正确写明，不应误报 R-ARB-INSTITUTION；仲裁+诉讼并存应命中
        self.assertIn("C-15", rules)
        self.assertNotIn("R-ARB-INSTITUTION", rules)
        # 管辖在乙方且甲方为原告/被告风险 → 保留
        self.assertIn("R-JURISDICTION-OTHER", rules)
        # 永久保密（always）与占位符聚合
        self.assertIn("R-CONF-PERPETUAL", rules)
        self.assertIn("C-19", rules)
        self.assertEqual(self.result["checks"]["vacancy"]["count"], 3)

    def test_party_b_flips_direction(self):
        out_b = self.tmp / "out_b"
        proc = run(CONTRACT_CLI, ["review", "--input", self.docx, "--party", "乙方", "--today", "2026-12-24", "--output-dir", out_b])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads((out_b / "软件定制开发合同_findings.json").read_text(encoding="utf-8"))
        by_rule = {}
        for f in res["findings"]:
            by_rule.setdefault(f["rule_id"], []).append(f)
        rules = set(by_rule)
        self.assertEqual(res["meta"]["party"], "乙方")
        # 乙方立场：对方（甲方）随时解除、免责、逾期付款高违约金均构成风险
        self.assertIn("R-TERMINATE-ANYTIME-OTHER", rules)
        self.assertIn("R-TERMINATE-NO-LIAB-OTHER", rules)
        self.assertIn("R-OVERDUE-HIGH", rules)
        self.assertTrue(any("0.5%" in f["quote"] or "0.5%" in f["explanation"] for f in by_rule["R-OVERDUE-HIGH"]))
        # 乙方有利条款：IP 归乙方、验收视为合格（对卖方有利）→ 不提示，应有闸门记录
        self.assertNotIn("R-IP-OWNERSHIP-OTHER", rules)
        self.assertNotIn("R-ACCEPTANCE-DEEMED", rules)
        discarded = {g["rule_id"] for g in res["gate_discarded"]}
        self.assertIn("R-IP-OWNERSHIP-OTHER", discarded)
        self.assertIn("R-ACCEPTANCE-DEEMED", discarded)
        self.assertIn("R-JURISDICTION-OTHER", discarded)
        # 乙方对我方（甲方侧）违约金：无限责任规则对象为甲方 → 丢弃
        self.assertNotIn("R-UNLIMITED-LIAB", rules)

    def test_uppercase_lowercase_mismatch(self):
        txt = self.tmp / "amount_mismatch.txt"
        txt.write_text("\n".join([
            "技术开发合同",
            "甲方：北京甲科技有限公司",
            "乙方：上海乙软件有限公司",
            "第一条 合同价款",
            "合同总价为人民币（大写）壹佰万元整（¥1,200,000.00），含税价。",
            "第二条 付款方式",
            "合同签订后支付30%，验收合格后支付60%，质保期满支付10%。",
            "第三条 合同期限",
            "本合同自2026年1月1日起至2026年12月31日止。",
            "第四条 违约责任",
            "任何一方违约的，应赔偿守约方实际损失。",
            "第五条 争议解决",
            "双方协商不成的，提交北京仲裁委员会仲裁。",
        ]), encoding="utf-8")
        out = self.tmp / "out_mismatch"
        proc = run(CONTRACT_CLI, ["review", "--input", txt, "--today", "2026-12-24", "--output-dir", out, "--no-docx-report"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(next(out.glob("*_findings.json")).read_text(encoding="utf-8"))
        a1 = [f for f in res["findings"] if f["rule_id"] == "A-1"]
        self.assertEqual(len(a1), 1, res["findings"])
        self.assertEqual(a1[0]["level"], "P0")
        self.assertIn("1,000,000", a1[0]["explanation"])
        self.assertIn("1,200,000", a1[0]["explanation"])
        # 不应误报比例合计（30+60+10=100）
        self.assertNotIn("A-3", [f["rule_id"] for f in res["findings"]])
        # 合规仲裁机构名称不应误报
        self.assertNotIn("R-ARB-INSTITUTION", [f["rule_id"] for f in res["findings"]])

    def test_installment_sum_crossref_missing_ip_subject(self):
        txt = self.tmp / "service.txt"
        txt.write_text("\n".join([
            "软件开发服务合同",
            "甲方：北京甲科技有限公司",
            "乙方：上海乙软件有限公司",
            "第一条 服务内容",
            "乙方为甲方定制开发客户管理软件系统并提供部署服务。",
            "第二条 合同价款",
            "合同总价为人民币500000元。",
            "第三条 付款方式",
            "甲方支付首付款人民币200000元；验收合格后支付人民币200000元。",
            "第四条 违约责任",
            "甲方逾期付款的，按合同总价的30%向乙方支付违约金。具体付款节点详见第99条。",
            "第五条 生效与期限",
            "本合同自双方签字盖章之日起生效，自2026年1月1日起至2026年12月31日止。",
            "甲方（盖章）：北京甲科技有限公司",
            "乙方（盖章）：上海乙软件有限公司",
        ]), encoding="utf-8")
        out = self.tmp / "out_service"
        proc = run(CONTRACT_CLI, ["review", "--input", txt, "--today", "2026-12-24", "--output-dir", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(next(out.glob("*_findings.json")).read_text(encoding="utf-8"))
        rules = {f["rule_id"]: f for f in res["findings"]}
        self.assertIn("A-2", rules)
        self.assertEqual(rules["A-2"]["level"], "P0")
        self.assertIn("100,000", rules["A-2"]["explanation"])
        self.assertIn("A-8", rules)
        self.assertEqual(rules["A-8"]["level"], "P1")
        self.assertIn("第99条", rules["A-8"]["title"])
        self.assertIn("R-BREACH-30", rules)
        self.assertEqual(rules["R-BREACH-30"]["level"], "P1")
        # 涉开发但无 IP 条款 → C-13；无保密/争议解决/通知 → P2 缺失
        self.assertIn("C-13", rules)
        self.assertIn("C-14", rules)
        self.assertIn("C-23", rules)
        self.assertIn("C-24", rules)
        self.assertEqual(rules["C-13"]["level"], "P1")
        self.assertEqual(rules["C-14"]["level"], "P2")
        self.assertNotIn("A-1", rules)

    def test_subject_name_inconsistency(self):
        txt = self.tmp / "subject.txt"
        txt.write_text("\n".join([
            "咨询服务合同",
            "甲方：北京甲科技有限公司（以下简称甲方）",
            "乙方：上海乙咨询有限公司",
            "第一条 服务内容",
            "乙方为甲方提供管理咨询服务。",
            "第二条 合同价款",
            "合同总价为人民币100000元（大写：壹拾万元整），含税价，乙方开具增值税专用发票。",
            "第三条 期限",
            "本合同自2026年1月1日起至2026年12月31日止。",
            "第四条 违约责任",
            "任何一方违约应赔偿对方实际损失。",
            "第五条 争议解决",
            "协商不成的，向甲方所在地人民法院提起诉讼。",
            "甲方（盖章）：北京乙科技有限公司",
            "乙方（盖章）：上海乙咨询有限公司",
        ]), encoding="utf-8")
        out = self.tmp / "out_subject"
        proc = run(CONTRACT_CLI, ["review", "--input", txt, "--today", "2026-12-24", "--output-dir", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(next(out.glob("*_findings.json")).read_text(encoding="utf-8"))
        a10 = [f for f in res["findings"] if f["rule_id"] == "A-10"]
        self.assertTrue(a10, res["findings"])
        self.assertIn("甲方", a10[0]["explanation"])
        self.assertNotIn("乙方名称", a10[0]["title"])

    def test_analyst_extra_merge_and_annotated(self):
        extra = [{
            "rule_id": "RL-35", "level": "P1", "category": "违约责任",
            "title": "审查人补充：乙方逾期交付未约定违约金",
            "clause_position": "第六条 违约责任",
            "quote": "6.1 甲方逾期付款的，每日按应付未付款项的0.1%支付违约金。",
            "explanation": "全文仅约定甲方逾期付款违约金，未对乙方逾期交付设置违约责任，甲方只能主张法定损失赔偿，举证成本更高。",
            "suggestion": "增加乙方逾期交付违约金（每日按合同总价 0.05%，上限合同总价 10%）及逾期超过30日的解除权。",
            "revised_text": "乙方逾期交付的，每逾期一日按合同总价的0.05%支付违约金，累计不超过合同总价的10%。",
            "negotiation": "核心商业条件：优先争取",
            "legal_basis": "《中华人民共和国民法典》第五百七十七条、第五百八十四条",
            "confidence": "高",
        }, {
            "level": "P2", "category": "形式", "title": "审查人补充：合同编号填写完整",
            "clause_position": "首部/前言", "quote": "合同编号：HT-2026-018",
            "explanation": "合同编号已填写，建议与内部合同台账一致。", "suggestion": "登记合同台账并核对编号。",
        }]
        ep = self.tmp / "analyst_findings.json"
        ep.write_text(json.dumps(extra, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "out_extra"
        proc = run(CONTRACT_CLI, ["review", "--input", self.docx, "--party", "甲方", "--today", "2026-12-24",
                                  "--output-dir", out, "--extra", ep, "--annotate"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads((out / "软件定制开发合同_findings.json").read_text(encoding="utf-8"))
        self.assertEqual(res["meta"]["analyst_findings"], 2)
        analyst = [f for f in res["findings"] if f["source"] == "analyst"]
        self.assertEqual(len(analyst), 2)
        self.assertEqual({f["rule_id"] for f in analyst}, {"RL-35", "ANALYST"})
        self.assertEqual(res["summary"]["counts"]["P0"] + res["summary"]["counts"]["P1"] + res["summary"]["counts"]["P2"], res["summary"]["total"])
        md = (out / "软件定制开发合同_审查报告.md").read_text(encoding="utf-8")
        self.assertIn("审查人补充：乙方逾期交付未约定违约金", md)
        self.assertIn("审查人补充：合同编号填写完整", md)
        ann = out / "软件定制开发合同_批注版.docx"
        self.assertTrue(ann.is_file())
        expected = sum(1 for f in res["findings"] if f["level"] in ("P0", "P1"))
        self.assertEqual(comment_count(ann), expected, "批注数应等于 P0+P1 且全部可定位")
        self.assertEqual(docx_paragraph_texts(ann), CONTRACT_PARAS, "批注版不得修改原文段落文本")

    def test_annotated_docx_structure(self):
        proc = run(CONTRACT_CLI, ["review", "--input", self.docx, "--party", "甲方", "--today", "2026-12-24",
                                  "--output-dir", self.tmp / "out_ann", "--annotate"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ann = self.tmp / "out_ann" / "软件定制开发合同_批注版.docx"
        self.assertTrue(ann.is_file())
        with zipfile.ZipFile(str(ann)) as z:
            names = z.namelist()
            self.assertIn("word/comments.xml", names)
            xml = z.read("word/comments.xml").decode("utf-8")
            self.assertIn("合同审查助手", xml)
            self.assertIn("【风险等级】", xml)
            self.assertIn("【修改建议】", xml)
            doc_xml = z.read("word/document.xml").decode("utf-8")
            self.assertIn("commentRangeStart", doc_xml)
            self.assertIn("commentReference", doc_xml)
        res = json.loads((self.tmp / "out_ann" / "软件定制开发合同_findings.json").read_text(encoding="utf-8"))
        expected = sum(1 for f in res["findings"] if f["level"] in ("P0", "P1"))
        self.assertEqual(comment_count(ann), expected)
        self.assertEqual(docx_paragraph_texts(ann), CONTRACT_PARAS)
        # 原件未被修改
        self.assertFalse((self.docx.parent / "软件定制开发合同_批注版.docx").exists())

    def test_pdf_parse_and_review(self):
        pdf = minimal_pdf(self.tmp / "service.pdf", "Service Agreement between Party A and Party B")
        out = self.tmp / "out_pdf"
        proc = run(CONTRACT_CLI, ["review", "--input", pdf, "--output-dir", out, "--no-docx-report", "--annotate"])
        # 纯英文小样本可解析；缺中文条款关键词会触发缺失项，但不崩溃
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("批注版仅支持 .docx", proc.stdout)
        res = json.loads(next(out.glob("*_findings.json")).read_text(encoding="utf-8"))
        self.assertEqual(res["meta"]["format"], "pdf")
        self.assertTrue(res["checks"]["completeness"])

    def test_render_after_edit(self):
        out_src = self.tmp / "out_render_src"
        proc = run(CONTRACT_CLI, ["review", "--input", self.docx, "--party", "甲方", "--today", "2026-12-24",
                                  "--output-dir", out_src, "--no-docx-report"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        fj = out_src / "软件定制开发合同_findings.json"
        data = json.loads(fj.read_text(encoding="utf-8"))
        removed = None
        for i, f in enumerate(data["findings"]):
            if f["level"] == "P2":
                removed = data["findings"].pop(i)
                break
        self.assertIsNotNone(removed)
        fj.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        out2 = self.tmp / "out_render2"
        proc2 = run(CONTRACT_CLI, ["render", "--findings", fj, "--source", self.docx, "--output-dir", out2, "--annotate"])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        res = json.loads((out2 / "软件定制开发合同_findings.json").read_text(encoding="utf-8"))
        self.assertEqual(len(res["findings"]), len(data["findings"]))
        self.assertEqual([f["id"] for f in res["findings"]], ["F%03d" % i for i in range(1, len(res["findings"]) + 1)])
        self.assertTrue((out2 / "软件定制开发合同_审查报告.md").is_file())
        self.assertTrue((out2 / "软件定制开发合同_批注版.docx").is_file())
        self.assertEqual(comment_count(out2 / "软件定制开发合同_批注版.docx"),
                         sum(1 for f in res["findings"] if f["level"] in ("P0", "P1")))


# ===========================================================================
# 2. labor-contract（审查）
# ===========================================================================
LABOR_RISK_PARAS = [
    "劳动合同",
    "甲方（用人单位）名称：北京星河科技有限公司",
    "统一社会信用代码：91110108MA01ABCD1X",
    "注册地址：北京市海淀区中关村大街1号",
    "法定代表人或主要负责人：张伟",
    "联系电话：010-88886666",
    "乙方（劳动者）姓名：李明",
    "身份证号码：110101199001011234",
    "户籍地址：北京市东城区某街道1号",
    "有效通讯地址：北京市朝阳区某路2号",
    "联系电话：13800138000",
    "电子邮箱：liming@example.com",
    "紧急联系人：李华",
    "紧急联系人关系：父子",
    "紧急联系人电话：13900139000",
    "第一条 劳动合同期限",
    "本合同为固定期限劳动合同，自2026年1月1日起至2028年12月31日止，共计3年。",
    "第二条 试用期",
    "试用期为6个月，试用期工资为人民币6000元/月。",
    "第三条 工作内容和工作地点",
    "乙方的工作岗位为：软件工程师。工作地点为：全国范围。甲方有权根据生产经营需要随时调整乙方的工作岗位和工作地点。",
    "第四条 工作时间和休息休假",
    "乙方实行综合计算工时工作制。乙方须服从甲方排班、轮班和夜班安排。",
    "第五条 劳动报酬",
    "乙方月工资标准为人民币10000元，工资已包含加班费。甲方每月10日前支付工资。",
    "第六条 社会保险",
    "乙方试用期内不缴纳社会保险，转正后由甲方为乙方办理社会保险。",
    "第七条 保密与竞业限制",
    "乙方应保守甲方商业秘密。乙方离职后2年内不得从事同行业工作，竞业限制范围为全国所有行业。",
    "第八条 规章制度与考核",
    "乙方确认无论是否查阅员工手册，均受其约束。绩效考核不合格的，甲方可直接调岗、降薪或解除劳动合同。",
    "第九条 违约责任",
    "乙方未提前30日通知离职的，应支付违约金人民币20000元。乙方未办理工作交接的，应按月工资的3倍向甲方赔偿。",
    "第十条 合同解除",
    "乙方同时与其他单位建立劳动关系的，一经发现即解除劳动合同。",
    "第十一条 文书送达",
    "甲方可通过邮寄、电子邮件方式向乙方送达相关文件。",
    "第十二条 其他",
    "本合同自双方签字盖章之日起生效。本合同一式两份，甲乙双方各执一份。",
    "甲方（盖章）：北京星河科技有限公司",
    "乙方（签字）：__________",
    "签订日期：2026年1月1日",
]


class LaborReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="legal_labor_test_"))
        cls.docx = make_docx(cls.tmp / "labor.docx", LABOR_RISK_PARAS)
        cls.out = cls.tmp / "out"
        cls.proc = run(LABOR_REVIEW, ["review", "--input", cls.docx, "--party", "甲方", "--today", "2026-12-24",
                                      "--output-dir", cls.out, "--annotate"])
        cls.review = json.loads((cls.out / "劳动合同_review.json").read_text(encoding="utf-8"))
        cls.by_rule = {}
        for it in cls.review["issues"]:
            cls.by_rule.setdefault(it["rule_id"], []).append(it)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_help(self):
        for cli in (LABOR_REVIEW, LABOR_GEN):
            h = run(cli, ["--help"])
            self.assertEqual(h.returncode, 0)
            self.assertIn("usage", h.stdout.lower())

    def test_rule_hits(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        rules = set(self.by_rule)
        expected = {"LCR008", "LCR004", "HFR001", "HFR013", "LCR006", "HFR014", "LCR014",
                    "HFR005", "HFR002", "HFR003", "LCR010", "LCR011", "LCR012"}
        for r in expected:
            self.assertIn(r, rules, "缺少规则命中 %s；实际 %s" % (r, sorted(rules)))
        # 不应误报：乙方名称一致性（签字行占位符/岗位句不得当主体名称）；仲裁机构等不适用
        self.assertNotIn("LCR001", rules, "乙方名称一致性误报：%s" % self.by_rule.get("LCR001"))
        # HFR003 同一合同只保留特定命中一条（不再叠加全局未公示命中）
        self.assertEqual(len(self.by_rule["HFR003"]), 1)
        # 高/中/低等级
        self.assertEqual(self.by_rule["HFR014"][0]["risk_level"], "高")
        self.assertEqual(self.by_rule["LCR008"][0]["risk_level"], "中")
        self.assertEqual(self.by_rule["LCR012"][0]["risk_level"], "低")
        self.assertEqual(self.by_rule["LCR014"][0]["risk_level"], "中")
        self.assertEqual(len(self.by_rule["LCR014"]), 2, "竞业缺少补偿与范围过宽应分别成项")
        # 原文摘录来自合同
        for it in self.review["issues"]:
            self.assertTrue(it["clause_position"])
            self.assertTrue(it["original_excerpt"])
            self.assertTrue(it["risk_analysis"])
            self.assertTrue(it["revision_suggestion"])
        self.assertIn("违约金人民币20000元", self.by_rule["LCR010"][0]["original_excerpt"])
        self.assertIn("试用期内不缴纳社会保险", self.by_rule["HFR014"][0]["original_excerpt"])
        self.assertIn("工作地点为：全国范围", self.by_rule["LCR004"][0]["original_excerpt"])
        self.assertTrue(any("全国所有行业" in i["original_excerpt"] for i in self.by_rule["LCR014"]))
        self.assertEqual(self.review["meta"]["overall_risk"], "高")
        # 待确认事项不应把已填字段算入
        self.assertLessEqual(len(self.review["pending_items"]), 2)

    def test_report_contract(self):
        md = (self.out / "劳动合同_report.md").read_text(encoding="utf-8")
        self.assertTrue(md.startswith("# 劳动合同审查报告"))
        for heading in ["## 一、核心结论", "## 二、关键风险（精简版）", "## 三、完整审查明细", "### 1. 按合同条款顺序的风险问题",
                        "### 2. 整体修改建议", "### 3. 谈判与签署建议", "## 四、其他合规提示",
                        "## 五、需用户确认或文本无法确定事项", "## 六、附件下载"]:
            self.assertIn(heading, md)
        # 风险卡片为两列表格
        self.assertIn("| 项目 | 内容 |", md)
        self.assertIn("| 规则编号 | HFR014 |", md)
        self.assertIn("| 修改后文本示例 |", md) if any(i["revised_text_example"] for i in self.review["issues"]) else None
        # 完整明细按合同条款顺序：LCR008（第二条）应在 HFR001（第四条）之前，HFR014（第六条）在 HFR003（第八条）之前
        pos = {rid: md.index("| 规则编号 | %s |" % rid) for rid in ["LCR008", "HFR001", "HFR014", "HFR003", "LCR011"]}
        self.assertEqual(list(pos.values()), sorted(pos.values()), "风险卡片应按合同条款原文顺序排列")
        # 谈判建议至少 2 条并偏甲方立场
        advice = md.split("### 3. 谈判与签署建议")[1].split("## 四、")[0]
        bullets = [l for l in advice.splitlines() if l.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 2)
        self.assertTrue(any("红线" in b or "不得让步" in b for b in bullets))
        # 附件表列出实际生成的批注版
        self.assertIn("劳动合同_annotated.docx", md)
        self.assertIn("劳动合同_report.docx", md)
        # DOCX 报告可打开
        from docx import Document
        d = Document(str(self.out / "劳动合同_report.docx"))
        self.assertGreater(len(d.tables), 10)
        self.assertTrue(any("劳动合同审查报告" in p.text for p in d.paragraphs))

    def test_annotated_docx(self):
        ann = self.out / "劳动合同_annotated.docx"
        self.assertTrue(ann.is_file())
        n = len(self.review["issues"])
        self.assertEqual(comment_count(ann), n, "所有 issues 均定位到原文并写入批注")
        texts = docx_paragraph_texts(ann)
        self.assertEqual(texts, LABOR_RISK_PARAS, "批注版不得改动原文文本/段落")
        with zipfile.ZipFile(str(ann)) as z:
            xml = z.read("word/comments.xml").decode("utf-8")
            self.assertIn("劳动合同审查助手", xml)
            self.assertIn("【风险等级】高风险", xml)
            self.assertIn("【修改说明】" if False else "【风险说明】", xml)
            self.assertIn("【修改建议】", xml)
            doc_xml = z.read("word/document.xml").decode("utf-8")
            self.assertIn("commentRangeStart", doc_xml)
            self.assertIn("commentReference", doc_xml)
        # 原始文件不被覆盖/修改
        self.assertEqual(docx_paragraph_texts(self.docx), LABOR_RISK_PARAS)

    def test_extra_merge_and_render(self):
        extra = [{
            "risk_level": "中", "risk_type": "扩展风险",
            "risk_title": "审查人补充：未约定解除劳动合同的经济补偿计算与支付节点",
            "clause_position": "第十条 合同解除",
            "original_excerpt": "乙方同时与其他单位建立劳动关系的，一经发现即解除劳动合同。",
            "risk_message": "未约定经济补偿与结算节点。",
            "risk_analysis": "解除时若未依法结算工资、出具离职证明并支付经济补偿，易引发仲裁与加付赔偿风险。",
            "revision_suggestion": "补充解除时工资结算、离职证明、档案社保转移与经济补偿支付节点（办结交接时支付）。",
            "revised_text_example": "甲方依法应当支付经济补偿的，在乙方按照约定办结工作交接时支付；甲方应在解除或终止时出具证明并办理档案和社会保险关系转移手续。",
            "legal_basis": "《劳动合同法》第五十条、第四十七条",
            "confidence": "中",
        }]
        ep = self.tmp / "analyst_issues.json"
        ep.write_text(json.dumps(extra, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "out_extra"
        proc = run(LABOR_REVIEW, ["review", "--input", self.docx, "--party", "甲方", "--output-dir", out,
                                  "--extra", ep, "--annotate"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads((out / "劳动合同_review.json").read_text(encoding="utf-8"))
        self.assertEqual(res["meta"]["analyst_issues"], 1)
        analyst = [i for i in res["issues"] if i["source"] == "analyst"]
        self.assertEqual(len(analyst), 1)
        self.assertEqual(analyst[0]["rule_id"], "EXTENDED-01")
        self.assertEqual(len(res["issues"]), len(self.review["issues"]) + 1)
        self.assertIn(analyst[0]["issue_id"], [i["issue_id"] for i in res["issues"]])
        md = (out / "劳动合同_report.md").read_text(encoding="utf-8")
        self.assertIn("审查人补充：未约定解除劳动合同的经济补偿计算与支付节点", md)
        self.assertEqual(comment_count(out / "劳动合同_annotated.docx"), len(res["issues"]))
        # render 子命令：从修改后的 review JSON 重出报告
        out2 = self.tmp / "out_render"
        proc2 = run(LABOR_REVIEW, ["render", "--review-json", out / "劳动合同_review.json", "--document", self.docx,
                                   "--annotate", "--output-dir", out2])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertTrue((out2 / "劳动合同_report.md").is_file())
        self.assertTrue((out2 / "劳动合同_report.docx").is_file())
        self.assertTrue((out2 / "劳动合同_annotated.docx").is_file())

    def test_annotate_subcommand(self):
        out = self.tmp / "ann_only.docx"
        proc = run(LABOR_REVIEW, ["annotate", "--document", self.docx,
                                  "--issues-json", self.out / "劳动合同_issues.json", "--output", out])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(comment_count(out), len(self.review["issues"]))
        self.assertEqual(docx_paragraph_texts(out), LABOR_RISK_PARAS)

    def test_hfr_coverage_second_contract(self):
        p = self.tmp / "labor_risk2.txt"
        p.write_text("\n".join([
            "劳动合同",
            "甲方（用人单位）名称：北京星河科技有限公司",
            "统一社会信用代码：91110108MA01ABCD1X",
            "注册地址：北京市海淀区中关村大街1号",
            "法定代表人或主要负责人：张伟",
            "联系电话：010-88886666",
            "乙方（劳动者）姓名：小明",
            "身份证号码：110101199001011234",
            "户籍地址：北京市东城区某街道1号",
            "有效通讯地址：北京市朝阳区某路2号",
            "联系电话：13800138000",
            "电子邮箱：x@example.com",
            "紧急联系人：李华",
            "紧急联系人关系：父子",
            "紧急联系人电话：13900139000",
            "第一条 合同期限",
            "本合同为固定期限劳动合同，自2026年1月1日起至2026年12月31日止。",
            "第二条 工作内容和工作地点",
            "乙方工作岗位为：操作工。工作地点为：北京市大兴区。",
            "第三条 工作时间和休息休假",
            "甲方实行标准工时制，每日工作8小时，每周工作40小时。",
            "第四条 劳动报酬",
            "乙方月工资标准为人民币8000元。乙方确认收到工资条后5日内未提出书面异议的，视为认可。",
            "第五条 社会保险",
            "甲方于入职后30日内为乙方办理参保手续。",
            "第六条 保密",
            "乙方应保守甲方商业秘密。乙方违反保密义务的，应支付违约金人民币50000元。",
            "第七条 规章制度与解除",
            "乙方考评不合格或不能胜任的，属于严重违纪，甲方可立即解除劳动合同。",
            "乙方连续旷工3日视为自动离职，甲方可扣发当月工资。",
            "第八条 持证与停岗",
            "乙方上岗证失效或被暂停的，甲方可直接解除劳动合同。甲方可对乙方停岗、待岗。",
            "第九条 损失赔偿",
            "乙方造成甲方损失1000元以上即视为重大损害。乙方未办理工作交接的，应按月工资的3倍赔偿。损失无法确定时，乙方按1-10万元赔偿。甲方违法解除本合同的，赔偿金按本合同约定执行。",
            "第十条 送达与争议",
            "甲方可通过邮寄方式送达。劳动争议，乙方可向调解委员会申请仲裁。",
            "第十一条 其他",
            "本合同自双方签字盖章之日起生效。本合同引用《合同法》相关规定。",
        ]), encoding="utf-8")
        out = self.tmp / "out_risk2"
        proc = run(LABOR_REVIEW, ["review", "--input", p, "--output-dir", out, "--today", "2026-12-24"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads((out / "劳动合同_review.json").read_text(encoding="utf-8"))
        by_rule = {}
        for it in res["issues"]:
            by_rule.setdefault(it["rule_id"], []).append(it)
        expected = {"HFR010", "LCR003", "LCR015", "LCR010", "HFR005", "HFR012", "HFR015", "HFR007",
                    "HFR008", "HFR009", "HFR006", "HFR011", "LCR012", "LCR009", "LCR006"}
        for r in expected:
            self.assertIn(r, by_rule, "缺少规则命中 %s；实际 %s" % (r, sorted(by_rule)))
        # 社保仅写“入职后30日内办理参保手续”→ 中风险起算歧义，不直接定未缴/高风险
        self.assertEqual(by_rule["LCR003"][0]["risk_level"], "中")
        self.assertNotIn("HFR014", by_rule)
        # 固定倍数赔偿（月工资3倍）与固定区间(1-10万元)分别命中
        self.assertEqual(by_rule["HFR007"][0]["risk_level"], "高")
        self.assertIn("3倍", by_rule["HFR007"][0]["original_excerpt"])
        self.assertEqual(by_rule["HFR008"][0]["risk_level"], "高")
        self.assertIn("1-10万元", by_rule["HFR008"][0]["original_excerpt"])
        # 每项确定性命中均有修改后文本示例、法律依据、谈判边界
        for it in res["issues"]:
            self.assertTrue(it["revised_text_example"], "%s 缺少修改后文本示例" % it["rule_id"])
            self.assertTrue(it["legal_basis"], "%s 缺少法律依据" % it["rule_id"])
            self.assertTrue(it["negotiation"])
        report = (out / "劳动合同_report.md").read_text(encoding="utf-8")
        self.assertIn("| 修改后文本示例 |", report)
        self.assertIn("劳动争议，乙方可向调解委员会申请仲裁", report)



# ===========================================================================
# 3. labor-contract（生成 + 端到端）
# ===========================================================================
FULL_FACTS = [
    "--party-a", "北京星河科技有限公司", "--party-a-code", "91110108MA01ABCD1X",
    "--party-a-address", "北京市海淀区中关村大街1号", "--party-a-legal", "张伟", "--party-a-phone", "010-88886666",
    "--party-b", "李明", "--party-b-id", "110101199001011234", "--party-b-hukou", "北京市东城区某街道1号",
    "--party-b-address", "北京市朝阳区某路2号", "--party-b-phone", "13800138000", "--party-b-email", "liming@example.com",
    "--emergency-contact", "李华", "--emergency-relation", "父子", "--emergency-phone", "13900139000",
    "--position-name", "高级软件工程师", "--department", "研发中心", "--location", "北京市海淀区",
    "--salary", "20000", "--trial-salary", "18000", "--payday", "10", "--region", "北京市",
]


class LaborGenerateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="legal_laborgen_test_"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _gen(self, name, args):
        out = self.tmp / name
        proc = run(LABOR_GEN, ["generate"] + list(args) + ["--out-dir", out, "--name", "劳动合同"])
        return proc, out

    def test_generate_full_and_review_clean(self):
        proc, out = self._gen("tech", ["--term", "fixed", "--position", "tech", "--years", "3", "--trial", "2",
                                       "--start", "2026-01-01", "--sign-date", "2026-01-01"] + FULL_FACTS)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        md = (out / "劳动合同.md").read_text(encoding="utf-8")
        for field in ["**推荐合同类型**", "**是否建议试用期**", "**是否建议竞业限制**", "**用工风险等级**", "**推荐模板版本**"]:
            self.assertIn(field, md)
        self.assertIn("固定期限劳动合同", md)
        self.assertIn("技术岗强化版", md)
        self.assertIn("合同期限自2026年01月01日起至2028年12月31日止，共计3年", md)
        self.assertIn("试用期为2个月", md)
        self.assertIn("职务成果", md)
        self.assertIn("开源", md)
        self.assertIn("# 劳动合同", md)
        self.assertIn("【已重点处理以下用工风险相关条款】", md)
        docx = out / "劳动合同.docx"
        self.assertTrue(docx.is_file())
        from docx import Document
        d = Document(str(docx))
        text = "\n".join(p.text for p in d.paragraphs)
        self.assertNotIn("推荐合同类型", text, "DOCX 合同正文不应包含策略卡")
        self.assertNotIn("【已重点处理", text)
        self.assertIn("劳动合同", d.paragraphs[0].text)
        headings = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
        self.assertGreaterEqual(len(headings), 19)
        self.assertTrue(any("竞业限制" in h for h in headings))
        # 高亮：关键条款标题绿色、占位符黄色
        green = yellow = 0
        from docx.enum.text import WD_COLOR_INDEX
        for p in d.paragraphs:
            for r in p.runs:
                if r.font.highlight_color == WD_COLOR_INDEX.BRIGHT_GREEN:
                    green += 1
                if r.font.highlight_color == WD_COLOR_INDEX.YELLOW:
                    yellow += 1
        self.assertGreaterEqual(green, 4)
        self.assertGreaterEqual(yellow, 1)
        # 生成后自检：基线 0 风险
        rv = run(LABOR_REVIEW, ["review", "--input", docx, "--party", "甲方", "--today", "2026-12-24",
                                "--output-dir", out / "review"])
        self.assertEqual(rv.returncode, 0, rv.stderr)
        res = json.loads((out / "review" / "劳动合同_review.json").read_text(encoding="utf-8"))
        self.assertEqual(res["issues"], [], "合规生成的合同基线应为 0 风险：%s" % [(i["rule_id"], i["risk_title"]) for i in res["issues"]])
        self.assertEqual(res["meta"]["overall_risk"], "低")
        self.assertIn("未发现规则命中的风险点", (out / "review" / "劳动合同_report.md").read_text(encoding="utf-8"))

    def test_blank_template_not_risks(self):
        proc, out = self._gen("blank", ["--term", "fixed", "--position", "general"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        md = (out / "劳动合同.md").read_text(encoding="utf-8")
        self.assertIn("通用版", md)
        self.assertIn("__________", md)
        rv = run(LABOR_REVIEW, ["review", "--input", out / "劳动合同.docx", "--party", "甲方", "--output-dir", out / "review", "--annotate"])
        self.assertEqual(rv.returncode, 0, rv.stderr)
        res = json.loads((out / "review" / "劳动合同_review.json").read_text(encoding="utf-8"))
        self.assertEqual(res["issues"], [], "空白模板待填栏位不应输出为风险：%s" % [(i["rule_id"], i["risk_title"], i["original_excerpt"]) for i in res["issues"]])
        self.assertGreaterEqual(len(res["pending_items"]), 10)
        self.assertIn("待填", "\n".join(p["item"] for p in res["pending_items"]))
        self.assertFalse((out / "review" / "劳动合同_annotated.docx").exists(), "无风险不应生成批注版")
        self.assertIn("未生成批注版", rv.stdout)
        report = (out / "review" / "劳动合同_report.md").read_text(encoding="utf-8")
        self.assertIn("待确认", report)
        self.assertIn("需用户确认或文本无法确定事项", report)

    def test_trial_clamp_and_task_basis(self):
        proc, out = self._gen("clamp", ["--term", "fixed", "--years", "1", "--trial", "6", "--position", "general"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("按上限调整为 2 个月", proc.stdout)
        md = (out / "劳动合同.md").read_text(encoding="utf-8")
        self.assertIn("试用期为2个月", md)
        self.assertIn("已按上限调整为 2 个月", md)
        # 以完成一定工作任务为期限：不得约定试用期
        proc2, out2 = self._gen("task", ["--term", "task", "--task-name", "新零售数据中台项目", "--trial", "3", "--position", "general"])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("不得约定试用期", proc2.stdout)
        md2 = (out2 / "劳动合同.md").read_text(encoding="utf-8")
        self.assertIn("以完成一定工作任务为期限的劳动合同", md2)
        self.assertIn("新零售数据中台项目", md2)
        self.assertNotIn("## 第三条 试用期与录用条件", md2)
        self.assertIn("**是否建议试用期**：否", md2)
        rv = run(LABOR_REVIEW, ["review", "--input", out2 / "劳动合同.docx", "--today", "2026-12-24", "--output-dir", out2 / "review"])
        self.assertEqual(rv.returncode, 0, rv.stderr)
        res = json.loads((out2 / "review" / "劳动合同_review.json").read_text(encoding="utf-8"))
        self.assertEqual(res["issues"], [])

    def test_open_term_and_positions(self):
        cases = {
            "sales": ("销售岗位特别约定", ["销售提成", "回款"]),
            "tech": ("技术岗位特别约定", ["开源", "职务成果"]),
            "executive": ("高级管理人员特别约定", ["忠实义务", "关联交易"]),
            "medical": ("医疗岗位特别约定", ["执业资格", "患者"]),
            "factory": ("工厂/门店岗位特别约定", ["安全生产", "职业危害"]),
            "field": ("驻外/外派特别约定", ["派驻", "返岗"]),
            "general": (None, ["通用版"]),
        }
        for pos, (module, keywords) in cases.items():
            proc, out = self._gen("pos_" + pos, ["--term", "open" if pos == "general" else "fixed", "--position", pos,
                                                 "--years", "3", "--start", "2026-01-01", "--trial", "2"] if pos != "general" else
                                  ["--term", "open", "--position", pos, "--start", "2026-01-01"])
            self.assertEqual(proc.returncode, 0, "%s: %s" % (pos, proc.stderr))
            md = (out / "劳动合同.md").read_text(encoding="utf-8")
            if module:
                self.assertIn(module, md, pos)
            for kw in keywords:
                self.assertIn(kw, md, "%s 缺少 %s" % (pos, kw))
            if pos in ("sales", "tech", "executive"):
                self.assertIn("竞业限制", md, pos)
            rv = run(LABOR_REVIEW, ["review", "--input", out / "劳动合同.docx", "--today", "2026-12-24", "--output-dir", out / "review"])
            self.assertEqual(rv.returncode, 0, rv.stderr)
            res = json.loads((out / "review" / "劳动合同_review.json").read_text(encoding="utf-8"))
            self.assertEqual(res["issues"], [], "%s 岗位生成稿出现风险：%s" % (pos, [(i["rule_id"], i["risk_title"]) for i in res["issues"]]))
        # 无固定期限 + 通用版
        md = (self.tmp / "pos_general" / "劳动合同.md").read_text(encoding="utf-8")
        self.assertIn("无固定期限劳动合同", md)
        self.assertIn("通用版", md)
        # 通用版默认不纳入竞业限制条款（仅在违约责任/其他条款中提及“竞业限制”字样）
        self.assertNotIn("（一）乙方属于高级管理人员、高级技术人员或者其他负有保密义务的人员", md)

    def test_work_hours_variants(self):
        for mode, expect in [("standard", "标准工时工作制"), ("comprehensive", "综合计算工时工作制"), ("irregular", "不定时工作制")]:
            proc, out = self._gen("hours_" + mode, ["--term", "fixed", "--position", "factory", "--work-hours", mode,
                                                    "--hours-period", "季", "--start", "2026-01-01", "--trial", "2"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            md = (out / "劳动合同.md").read_text(encoding="utf-8")
            self.assertIn(expect, md)
            self.assertIn("劳动行政部门批准", md)
            rv = run(LABOR_REVIEW, ["review", "--input", out / "劳动合同.docx", "--today", "2026-12-24", "--output-dir", out / "review"])
            res = json.loads((out / "review" / "劳动合同_review.json").read_text(encoding="utf-8"))
            self.assertEqual(res["issues"], [], "%s: %s" % (mode, [(i["rule_id"], i["risk_title"]) for i in res["issues"]]))

    def test_docx_subcommand_and_placeholder_repair(self):
        proc, out = self._gen("conv", ["--term", "fixed", "--position", "general", "--no-docx"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        md = (out / "劳动合同.md").read_text(encoding="utf-8")
        # 人为制造空字段，验证 docx 子命令自动补占位符
        md = md.replace("甲方（用人单位）名称：__________", "甲方（用人单位）名称：")
        edited = out / "edited.md"
        edited.write_text(md, encoding="utf-8")
        target = out / "converted.docx"
        p = run(LABOR_GEN, ["docx", "--input", edited, "--output", target])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(target.is_file())
        text = "\n".join(docx_paragraph_texts(target))
        self.assertIn("甲方（用人单位）名称：__________", text)
        self.assertNotIn("推荐合同类型", text)
        self.assertNotIn("待补充字段", text)
        self.assertNotIn("导出说明", text)
        self.assertEqual(docx_paragraph_texts(target)[0], "劳动合同")
        # 输入不存在/无合同标题
        bad = run(LABOR_GEN, ["docx", "--input", out / "missing.md", "--output", out / "x.docx"])
        self.assertNotEqual(bad.returncode, 0)

    def test_meta_and_strategy_fields(self):
        proc, out = self._gen("meta", ["--term", "fixed", "--position", "executive", "--start", "2026-01-01", "--salary", "30000"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        meta = json.loads((out / "劳动合同_meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["meta"]["term"], "fixed")
        self.assertEqual(meta["meta"]["position"], "executive")
        self.assertEqual(meta["meta"]["trial_months"], 3)
        self.assertTrue(meta["meta"]["noncompete"])
        for field in ["推荐合同类型", "是否建议试用期", "是否建议竞业限制", "用工风险等级", "推荐模板版本"]:
            self.assertIn(field, meta["strategy"])
        md = (out / "劳动合同.md").read_text(encoding="utf-8")
        self.assertIn("高管岗强化版", md)
        self.assertIn("中高", md)


# ===========================================================================
# 4. patent-drafting
# ===========================================================================
class PatentDraftingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="legal_patent_test_"))
        spec = importlib.util.spec_from_file_location("patent_build_under_test", str(PATENT_CLI))
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        cls.valid_draft = cls.mod._SELFTEST_DRAFT_OK

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_help(self):
        h = run(PATENT_CLI, ["--help"])
        self.assertEqual(h.returncode, 0)
        self.assertIn("build", h.stdout)

    def test_selftest(self):
        p = run(PATENT_CLI, ["selftest"])
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("SELFTEST: PASS", p.stdout)

    def test_build_valid_sample_generates_docx(self):
        draft = self.tmp / "draft.md"
        draft.write_text(self.valid_draft, encoding="utf-8")
        out = self.tmp / "out_ok"
        p = run(PATENT_CLI, ["build", "--draft", draft, "--out", out])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        last = [l for l in p.stdout.splitlines() if l.strip()][-1]
        self.assertIn("PATENT_BUILD: PASS", last)
        self.assertIn("检查=20项通过", last)
        docx = list(out.glob("*.docx"))
        self.assertEqual(len(docx), 1)
        # 用 python-docx 验证生成物可被主流库读取
        from docx import Document
        d = Document(str(docx[0]))
        text = "\n".join(p.text for p in d.paragraphs)
        for kw in ["审阅说明", "说明书摘要", "权利要求书", "说明书", "螺纹紧固垫片", "防松齿纹"]:
            self.assertIn(kw, text)
        # 历史快照 + 无修稿报告
        self.assertTrue((out / "history").is_dir())
        self.assertTrue(list((out / "history").glob("draft-*.md")))
        self.assertFalse((out / "修稿报告.md").exists())
        # 生成物含原始 OOXML 必需部件
        with zipfile.ZipFile(str(docx[0])) as z:
            names = z.namelist()
            for part in ["[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"]:
                self.assertIn(part, names)

    def test_build_invalid_draft_fails_with_report(self):
        bad = self.valid_draft.replace("- 附图状态: 无\n", "")
        bad = bad.replace("现有螺纹连接在振动环境下容易松动，普通平垫片缺乏防松结构。",
                          "有鉴于此，提出本申请。现有螺纹连接在振动环境下容易松动，普通平垫片缺乏防松结构。")
        draft = self.tmp / "draft_bad.md"
        draft.write_text(bad, encoding="utf-8")
        out = self.tmp / "out_bad"
        p = run(PATENT_CLI, ["build", "--draft", draft, "--out", out])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("PATENT_BUILD: FAIL", p.stdout)
        report = out / "修稿报告.md"
        self.assertTrue(report.is_file())
        text = report.read_text(encoding="utf-8")
        self.assertIn("必须修改", text)
        self.assertIn("【C1】", text)
        self.assertIn("【C7】", text)
        self.assertFalse(list(out.glob("*.docx")))

    def test_utility_model_method_claim_fails(self):
        bad = self.valid_draft.replace(
            "1. 一种螺纹紧固垫片，包括垫片本体，其特征在于，所述垫片本体的表面设有防松齿纹。",
            "1. 一种螺纹紧固垫片，包括垫片本体，其特征在于，所述垫片本体通过以下步骤制备：S1、冲压成型；S2、热处理。",
        )
        draft = self.tmp / "draft_method.md"
        draft.write_text(bad, encoding="utf-8")
        out = self.tmp / "out_method"
        p = run(PATENT_CLI, ["build", "--draft", draft, "--out", out])
        self.assertNotEqual(p.returncode, 0)
        report = (out / "修稿报告.md").read_text(encoding="utf-8")
        self.assertIn("PATENT_BUILD: FAIL", p.stdout)
        self.assertIn("【C4】", report)

    def test_internal_terms_redline_and_non_utf8(self):
        bad = self.valid_draft.replace("本文件为内部自测样例，本次未包含检索和侵权分析。",
                                       "本 skill 的职责范围不包含检索，详见 draft.md。")
        draft = self.tmp / "draft_terms.md"
        draft.write_text(bad, encoding="utf-8")
        out = self.tmp / "out_terms"
        p = run(PATENT_CLI, ["build", "--draft", draft, "--out", out])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("PATENT_BUILD: FAIL", p.stdout)
        self.assertIn("【C13】", (out / "修稿报告.md").read_text(encoding="utf-8"))
        # 非 UTF-8 输入：明确 FAIL，不生成乱码 docx
        gbk = self.tmp / "draft_gbk.md"
        gbk.write_bytes(self.valid_draft.encode("gbk"))
        out2 = self.tmp / "out_gbk"
        p2 = run(PATENT_CLI, ["build", "--draft", gbk, "--out", out2])
        self.assertNotEqual(p2.returncode, 0)
        self.assertIn("PATENT_BUILD: FAIL", p2.stdout)
        self.assertIn("UTF-8", (out2 / "修稿报告.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

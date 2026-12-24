#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""resume_lint.py — 简历内容与 ATS 友好性检查（Markdown / TXT / DOCX）。

用法:
  python3 .skills/resume-helper/scripts/resume_lint.py resume.md
  python3 .skills/resume-helper/scripts/resume_lint.py resume.docx --format json
  python3 .skills/resume-helper/scripts/resume_lint.py resume.md --jd jd.txt --keywords "Python,SQL,数据分析"
  python3 .skills/resume-helper/scripts/resume_lint.py resume.md --strict --max-chars 2600

检查项（启发式，不替代人工判断）:
  * 联系方式、姓名、求职意向、教育/经历/项目/技能章节是否可识别；
  * 占位符残留（[待补充]/XX/待填写等）、敏感信息（身份证号/银行卡/住址）；
  * 经历描述：量化指标缺失提醒、弱动词开头（负责/参与/协助…）、主观评价词；
  * 日期：时间倒序、起止有效性、格式统一、至今是否只用于最近一段；
  * ATS 风险：表格、图片、分栏、页眉页脚（仅 DOCX 可检测结构项）；字数过长/过短；
  * 岗位关键词覆盖：--keywords 显式词表，或 --jd 自动抽取英文技能词 + 内置中文词表（启发式）。

边界: 不判断经历真伪、不生成内容、不估算页数、不评估面试通过率；不联网。
      缺少数值时只提醒，不编造数字；`--format json` 的 issues[].code 可用于自动化。
退出码: 0 无错误（默认警告不阻断）；1 存在错误，或 --strict 下存在警告；2 参数/读取错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):  # Windows 重定向/管道下输出 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── 章节关键词 ─────────────────────────────────────────────────────────────────
SECTION_KEYWORDS = [
    ("education", ["教育背景", "教育经历", "学历背景", "education"]),
    ("internship", ["实习经历", "实习经验", "internship", "internships"]),
    ("project", ["项目经验", "项目经历", "项目实践", "projects", "project experience"]),
    ("work", ["工作经历", "工作经验", "职业经历", "work experience", "professional experience", "experience"]),
    ("skills", ["专业技能", "技能清单", "技能特长", "技能", "skills", "technical skills"]),
    ("intention", ["求职意向", "应聘岗位", "目标岗位", "求职目标", "求职方向", "意向岗位", "job intention", "objective"]),
    ("summary", ["自我评价", "个人总结", "个人简介", "个人优势", "summary", "profile"]),
    ("honors", ["荣誉奖项", "获奖情况", "证书资质", "证书", "荣誉", "awards", "certifications"]),
    ("campus", ["校园经历", "社团经历", "社会实践", "校园活动", "campus"]),
    ("other", ["其他亮点", "开源贡献", "附加信息", "其他"]),
]
EXP_CANONS = ("work", "internship", "project", "campus")
DATED_CANONS = ("education", "work", "internship", "project", "campus")

PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}[- ]?\d{7,8}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ID_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)")
BANK_RE = re.compile(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)")
SENSITIVE_LABEL_RE = re.compile(r"(家庭住址|现住址|详细住址|通讯地址|身份证号|身份证号码|银行卡号|婚育状况)")
PLACEHOLDER_RE = re.compile(r"\[待补充[^\]]*\]|【待补充[^】]*】|\[待填写[^\]]*\]|\bTODO\b|\bTBD\b|待补充|待填写|请填写|(?<![A-Za-z])[Xx]{2,}(?![A-Za-z])|某某(?:公司|大学|学院|单位|项目|学校)")
BULLET_RE = re.compile(r"^[-*•·▪]\s+")
WEAK_VERBS = ("负责", "参与", "协助", "帮助", "配合", "跟进", "从事", "做了", "进行")
SUBJECTIVE_WORDS = ["优秀的", "热情", "认真负责", "积极主动", "吃苦耐劳", "责任心强", "有责任心", "沟通能力强", "学习能力强", "踏实肯干", "较强的", "富有激情", "勤恳", "良好的沟通"]
INTENTION_RE = re.compile(r"(求职意向|应聘岗位|目标岗位|求职目标|求职方向|意向岗位)\s*[：:]\s*\S+")

# 日期范围：2022.06 - 2024.03 / 2022年6月—至今 / 2022/06 ~ 2024/03
DATE_RANGE_RE = re.compile(
    r"(?P<sy>(?:19|20)\d{2})\s*(?P<sf>[.\-/年])\s*(?P<sm>\d{1,2})?\s*月?\s*(?:-|–|—|~|～|至|到|to)\s*"
    r"(?P<end>至今|现在|今|present|now|(?P<ey>(?:19|20)\d{2})\s*(?P<ef>[.\-/年])\s*(?P<em>\d{1,2})?\s*月?)",
    re.I,
)
YEAR_RANGE_RE = re.compile(r"(?P<sy>(?:19|20)\d{2})\s*(?:-|–|—|~|～|至|到|to)\s*(?P<end>至今|现在|present|now|(?P<ey>(?:19|20)\d{2}))", re.I)

# JD 自动抽取时忽略的通用英文词
JD_STOPWORDS = {
    "and", "or", "the", "to", "of", "in", "on", "for", "with", "a", "an", "is", "are", "be", "as", "at", "by", "from",
    "we", "you", "your", "our", "team", "teams", "experience", "experiences", "skill", "skills", "ability", "able", "work", "working",
    "strong", "good", "plus", "etc", "years", "year", "based", "using", "use", "used", "including", "include", "preferred", "required",
    "requirement", "requirements", "responsibility", "responsibilities", "job", "description", "company", "candidate", "candidates", "will",
    "can", "may", "well", "more", "than", "that", "this", "these", "those", "have", "has", "had", "not", "but", "also", "into",
    "about", "across", "within", "while", "who", "what", "when", "where", "how", "all", "any", "other", "such", "per", "new",
    "role", "position", "positions", "looking", "join", "help", "make", "build", "building", "design", "designing", "develop", "developing",
    "manage", "managing", "support", "supporting", "ensure", "drive", "driving", "lead", "leading", "own", "owning", "deliver", "delivering",
    "you'll", "we're", "it's", "don't", "need", "want", "like", "one", "two", "three", "etc.",
}
CN_KEYWORDS = [
    "项目管理", "数据分析", "数据可视化", "用户增长", "用户运营", "内容运营", "活动运营", "产品设计", "需求分析", "原型设计",
    "竞品分析", "市场调研", "商业分析", "财务分析", "预算管理", "风险控制", "团队管理", "跨部门协作", "沟通协调", "客户关系",
    "商务谈判", "供应链", "采购", "质量管理", "流程优化", "自动化", "软件测试", "运维", "网络安全", "机器学习",
    "深度学习", "自然语言处理", "计算机视觉", "大模型", "前端开发", "后端开发", "全栈", "微服务", "分布式", "高并发",
    "云原生", "容器", "数据库", "性能优化", "架构设计", "敏捷开发", "招聘", "培训", "绩效考核", "薪酬",
    "劳动关系", "行政", "公文写作", "新媒体", "短视频", "直播", "电商", "物流", "客户服务", "解决方案",
    "投标", "合同管理", "法务", "合规", "政策研究", "行业研究", "战略规划", "经营分析", "审计", "税务",
    "会计", "成本控制", "投融资", "证券", "保险", "课程设计", "教学", "科研", "论文", "实验",
    "临床", "护理", "生产管理", "工艺", "设备管理", "安全管理", "环保", "Excel", "SQL", "Python",
]


class LintError(Exception):
    """可读的输入错误。"""


def _add(issues, severity: str, code: str, message: str, suggestion: str = "", line: int | None = None) -> None:
    item = {"severity": severity, "code": code, "message": message, "suggestion": suggestion}
    if line is not None:
        item["line"] = line
    issues.append(item)


def strip_inline(text: str) -> str:
    s = (text or "").strip()
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: m.group(1) if m.group(1).strip() == m.group(2).strip() else f"{m.group(1)}（{m.group(2)}）", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return s.strip()


def canonical_section(title: str) -> str | None:
    t = strip_inline(title).strip().strip("：:").strip()
    if not t:
        return None
    low = t.lower()
    for canon, kws in SECTION_KEYWORDS:
        for kw in kws:
            k = kw.lower()
            if low == k or (k in low and len(low) <= len(k) + 10):
                return canon
    return None


def is_plain_heading(text: str) -> bool:
    if not (2 <= len(text) <= 24):
        return False
    if re.search(r"[。；，,;：:]", text) or "|" in text:
        return False
    if DATE_RANGE_RE.search(text):
        return False
    return canonical_section(text) is not None


def parse_resume(text: str, is_markdown: bool):
    intro, sections = [], []
    current = None
    name_found = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s:
            continue
        if is_markdown and re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            continue
        md = re.match(r"^(#{1,6})\s+(.*)$", s) if is_markdown else None
        if md:
            level = len(md.group(1))
            title = strip_inline(md.group(2)).strip()
            if not title:
                continue
            if level == 1 and not name_found and not sections:
                name_found = True
                intro.append({"text": title, "raw": s, "line": lineno, "bullet": False, "kind": "name"})
                continue
            current = {"title": title, "canonical": canonical_section(title) or "other", "line": lineno, "lines": []}
            sections.append(current)
            continue
        bullet = bool(BULLET_RE.match(s))
        plain = strip_inline(s)
        if not bullet and is_plain_heading(plain):
            current = {"title": plain.strip("：:"), "canonical": canonical_section(plain), "line": lineno, "lines": []}
            sections.append(current)
            continue
        entry = {"raw": s, "text": plain, "bullet": bullet, "line": lineno}
        if current is None:
            entry["kind"] = "intro"
            intro.append(entry)
        else:
            current["lines"].append(entry)
    return intro, sections


def read_resume(path: Path):
    """返回 (text, is_markdown, docx_meta)。"""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            from docx import Document
            from docx.oxml.ns import qn
        except Exception as exc:  # noqa: BLE001
            raise LintError("读取 DOCX 需要 python-docx（随包环境应可用）") from exc
        try:
            doc = Document(str(path))
        except Exception as exc:  # noqa: BLE001
            raise LintError(f"无法读取 DOCX（文件损坏或格式不支持）: {exc}") from exc
        lines = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                lines.append(" | ".join(cells))
        header_footer = any(
            p.text.strip() for sec in doc.sections for p in (list(sec.header.paragraphs) + list(sec.footer.paragraphs))
        )
        multicolumn = False
        for sec in doc.sections:
            cols = sec._sectPr.find(qn("w:cols"))
            if cols is not None:
                try:
                    if int(cols.get(qn("w:num")) or "1") > 1:
                        multicolumn = True
                except ValueError:
                    pass
        try:
            images = len(doc.inline_shapes)
        except Exception:  # noqa: BLE001
            images = 0
        meta = {"tables": len(doc.tables), "images": images, "header_footer": header_footer, "multicolumn": multicolumn}
        return "\n".join(lines), False, meta
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LintError("简历文本不是 UTF-8 编码；请另存为 UTF-8（Markdown/TXT）或 .docx") from exc
    except Exception as exc:  # noqa: BLE001
        raise LintError(f"无法读取文件: {exc}") from exc
    return text, suffix in (".md", ".markdown"), {"tables": 0, "images": 0, "header_footer": False, "multicolumn": False}


def _fmt_num(n: int) -> str:
    return str(n)


def parse_date_records(sections):
    records = []
    for s_idx, section in enumerate(sections):
        if section["canonical"] not in DATED_CANONS:
            continue
        for entry in section["lines"]:
            text = entry["text"]
            m = DATE_RANGE_RE.search(text)
            fmt = None
            if m:
                sy = int(m.group("sy"))
                sm = int(m.group("sm")) if m.group("sm") else 1
                sf = m.group("sf")
                fmt = {"年": "cn", ".": "dot", "/": "slash", "-": "dash"}.get(sf, sf)
                end_raw = m.group("end")
                if m.group("ey"):
                    ey = int(m.group("ey"))
                    em = int(m.group("em")) if m.group("em") else 1
                    end = ey * 12 + em
                else:
                    end = None  # 至今/present
                start = sy * 12 + sm
            else:
                m2 = YEAR_RANGE_RE.search(text)
                if not m2:
                    continue
                sy = int(m2.group("sy"))
                start = sy * 12 + 1
                end = int(m2.group("ey")) * 12 + 1 if m2.group("ey") else None
                fmt = "year"
            records.append({
                "section": section["title"], "canonical": section["canonical"], "line": entry["line"],
                "text": text, "start": start, "end": end, "fmt": fmt, "has_present": end is None,
            })
    return records


def check_dates(sections, issues):
    records = parse_date_records(sections)
    fmt_labels = {"dot": "YYYY.MM", "dash": "YYYY-MM", "cn": "YYYY年M月", "slash": "YYYY/MM", "year": "YYYY"}
    fmts = []
    for r in records:
        if r["fmt"] not in fmts:
            fmts.append(r["fmt"])
    if len(fmts) > 1:
        _add(issues, "warning", "date_format_mixed", f"日期格式不统一：检测到 {'、'.join(fmt_labels.get(f, f) for f in fmts)}；建议统一为“YYYY.MM - YYYY.MM”", "全篇统一一种日期格式与连接符，如 2022.06 - 2024.03、2022.06 - 至今")
    by_section = {}
    for r in records:
        by_section.setdefault(r["canonical"] + "|" + r["section"], []).append(r)
    for key, recs in by_section.items():
        prev = None
        for idx, r in enumerate(recs):
            if r["end"] is not None and r["end"] < r["start"]:
                _add(issues, "warning", "date_invalid", f"“{r['section']}”第 {r['line']} 行日期结束早于开始：“{r['text'][:36]}”", "核对起止年月，确保结束时间不早于开始时间", r["line"])
            if prev is not None and r["start"] > prev["start"]:
                _add(issues, "warning", "date_order", f"“{r['section']}”日期未按时间倒序：第 {r['line']} 行“{r['text'][:36]}”起始时间晚于上一条第 {prev['line']} 行；应把更新的经历排在前面", "各章节内按开始时间从近到远排列（最近的经历在最上）", r["line"])
            if r["has_present"] and idx < len(recs) - 1:
                _add(issues, "warning", "date_present_order", f"“{r['section']}”第 {r['line']} 行使用了“至今”，但后面仍有带结束日期的经历", "“至今/现在”只用于最近一段经历，并排在章节最前", r["line"])
            prev = r
    return records


def is_quantified(text: str) -> bool:
    if re.search(r"[0-9０-９]", text):
        return True
    if any(sym in text for sym in ("%", "％", "倍", "翻番")):
        return True
    return re.search(r"[一二两三四五六七八九十百千万亿]+(?:人|个|项|天|小时|周|个月|年|次|家|所|篇|套|台|名|位|万|亿)", text) is not None


def check_achievements(sections, issues):
    stats = {"achievements": 0, "quantified": 0, "unquantified": 0}
    unquantified, weak, vague = [], [], []
    for section in sections:
        if section["canonical"] not in EXP_CANONS:
            continue
        lines = section["lines"]
        bullets = [l for l in lines if l["bullet"]]
        if bullets:
            targets = bullets
        else:
            targets = [
                l for l in lines
                if not DATE_RANGE_RE.search(l["text"]) and not YEAR_RANGE_RE.search(l["text"])
                and len(l["text"]) >= 10 and not l["text"].endswith(("：", ":"))
                and not l["text"].startswith(("技术栈", "工具", "项目链接", "个人贡献"))
            ]
        for entry in targets:
            text = strip_inline(entry["text"])
            text = re.sub(r"^[-*•·▪]\s*", "", text).strip()
            if not text:
                continue
            stats["achievements"] += 1
            if is_quantified(text):
                stats["quantified"] += 1
            else:
                stats["unquantified"] += 1
                unquantified.append((entry["line"], section["title"], text))
            for verb in WEAK_VERBS:
                if text.startswith(verb):
                    weak.append((entry["line"], section["title"], verb, text))
                    break
            if "熟悉" in text:
                vague.append((entry["line"], text))
    if unquantified:
        shown = "；".join(f"第 {ln} 行“{t[:30]}”" for ln, _, t in unquantified[:5])
        more = f" 等共 {len(unquantified)} 条" if len(unquantified) > 5 else ""
        _add(issues, "warning", "unquantified", f"经历描述缺少量化结果或规模数据：{shown}{more}", "尽量补充可核验的数字、比例、规模、时长或成本变化；没有数据时用 [待补充：量化结果] 交给用户补充，禁止编造", unquantified[0][0])
    if weak:
        shown = "；".join(f"第 {ln} 行以“{v}”开头“{t[:26]}”" for ln, _, v, t in weak[:5])
        more = f" 等共 {len(weak)} 条" if len(weak) > 5 else ""
        _add(issues, "warning", "weak_verb", f"经历描述使用弱动词/被动职责开头：{shown}{more}", "改为“主导/设计/搭建/优化/推动/实现/定位并解决”等体现个人动作的动词，并写出结果", weak[0][0])
    if vague:
        _add(issues, "info", "vague_skill", f"出现“熟悉”类模糊技能表述（如第 {vague[0][0]} 行）；建议按 精通/熟练/掌握/了解 分层并用项目证据支撑", "技能清单分层级，且只写面试能展开讲的项", vague[0][0])
    return stats


def extract_keywords(jd_text: str) -> list[str]:
    found: list[str] = []
    ascii_tokens = re.findall(r"[A-Za-z][A-Za-z0-9+#./_-]{1,}", jd_text)
    counts: dict[str, int] = {}
    display: dict[str, str] = {}
    for tok in ascii_tokens:
        clean = tok.strip(".,;:()[]{}\"'/-").strip()
        if len(clean) < 2 or len(clean) > 24:
            continue
        low = clean.lower()
        if low in JD_STOPWORDS or low.isdigit():
            continue
        if not re.search(r"[a-z]", low):
            continue
        counts[low] = counts.get(low, 0) + 1
        display.setdefault(low, clean)
    ranked = sorted(counts, key=lambda k: (-counts[k], k))[:20]
    for low in ranked:
        found.append(display[low])
    for term in CN_KEYWORDS:
        if term in jd_text and term not in found:
            found.append(term)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="简历内容与 ATS 友好性检查（占位符/联系方式/日期倒序/量化提醒/弱动词/关键词覆盖）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例:\n"
                "  python3 .skills/resume-helper/scripts/resume_lint.py resume.md\n"
                "  python3 .skills/resume-helper/scripts/resume_lint.py resume.docx --format json --strict\n"
                "  python3 .skills/resume-helper/scripts/resume_lint.py resume.md --jd jd.txt --keywords \"Python,SQL,数据分析\"\n"),
    )
    parser.add_argument("resume", help="简历文件：.md / .markdown / .txt / .docx")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="输出格式（默认 markdown）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（退出码 1）")
    parser.add_argument("--max-chars", type=int, default=2600, help="建议最大字数（不含空白；默认 2600，约 1–2 页中文简历；仅提醒，不估算页数）")
    parser.add_argument("--jd", default="", help="岗位 JD 文本文件（UTF-8）；自动抽取英文技能词并匹配内置中文词表（启发式）")
    parser.add_argument("--keywords", default="", help="显式岗位关键词，逗号/分号分隔；缺失时报 warning")
    args = parser.parse_args(argv)

    path = Path(args.resume)
    if not path.is_file():
        print(f"[错误] 找不到简历文件: {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() not in (".md", ".markdown", ".txt", ".docx"):
        print(f"[错误] 不支持的简历格式 {path.suffix!r}；支持 .md/.markdown/.txt/.docx（.pdf 请先用文档解析工具提取文本或另存为 .docx）", file=sys.stderr)
        return 2
    try:
        text, is_markdown, docx_meta = read_resume(path)
    except LintError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    if not text.strip():
        print("[错误] 简历内容为空；请检查文件是否为空白文档", file=sys.stderr)
        return 2

    issues: list[dict] = []
    intro, sections = parse_resume(text, is_markdown)
    canon_set = {s["canonical"] for s in sections}
    full_text = "\n".join([e["text"] for e in intro] + [l["text"] for s in sections for l in s["lines"]])
    compact = re.sub(r"\s+", "", full_text)
    chars = len(compact)

    # 1) 基本信息 / 联系方式 / 求职意向
    if not intro and not sections:
        _add(issues, "warning", "missing_name", "未识别到姓名或基本信息；简历开头应有姓名与联系方式", "首行写姓名，下一行写手机、邮箱（可加城市/求职意向）")
    elif not intro:
        _add(issues, "warning", "missing_name", "未识别到个人信息区（姓名/联系方式）；请确认简历开头包含姓名、手机、邮箱", "首行写姓名，下一行写手机、邮箱")
    phone_m = PHONE_RE.search(full_text)
    email_m = EMAIL_RE.search(full_text)
    if not phone_m:
        _add(issues, "error", "missing_phone", "未检测到手机号或固定电话；HR 无法联系", "在个人信息区写清手机号（如 138-0000-0000 或 13800000000），并核对无误")
    if not email_m:
        _add(issues, "warning", "missing_email", "未检测到电子邮箱；专业邮箱是投递与 ATS 的常用联系方式", "补充常用邮箱，建议使用姓名拼音类专业邮箱")
    has_intention = "intention" in canon_set or INTENTION_RE.search(full_text) is not None or any("意向" in s["title"] for s in sections)
    if not has_intention:
        _add(issues, "warning", "missing_intention", "未识别到求职意向/目标岗位；简历需针对具体岗位定制", "在开头或“求职意向”章节写明目标岗位（与 JD 岗位名称一致）")
    if intro:
        name_entry = next((e for e in intro if e.get("kind") == "name"), intro[0])
        name_text = name_entry["text"]
        if not name_text or PHONE_RE.search(name_text) or EMAIL_RE.search(name_text) or len(name_text) > 30:
            _add(issues, "warning", "missing_name", "未识别到清晰的姓名行", "首行单独写姓名，联系方式另起一行")

    # 2) 占位符 / 敏感信息
    placeholder_hits = []
    sensitive_hits = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        plain = strip_inline(raw)
        for m in PLACEHOLDER_RE.finditer(plain):
            placeholder_hits.append((lineno, m.group(0)))
        for m in SENSITIVE_LABEL_RE.finditer(plain):
            sensitive_hits.append((lineno, m.group(0)))
    if placeholder_hits:
        tokens = []
        for ln, tok in placeholder_hits:
            if tok not in tokens:
                tokens.append(tok)
        shown = "、".join(tokens[:8])
        _add(issues, "warning", "placeholder", f"仍有占位符/待补充内容（共 {len(placeholder_hits)} 处）：{shown}；第 {placeholder_hits[0][0]} 行起", "补齐真实信息后再投递；确实暂缺的写明 [待补充：具体字段] 并提醒用户确认，不要带入正式投递版", placeholder_hits[0][0])
    if ID_RE.search(full_text):
        _add(issues, "error", "sensitive_id", "检测到疑似身份证号（18 位）；简历不应包含身份证号等敏感证件信息", "删除身份证号；入职背调阶段再按需提供")
    bank_m = BANK_RE.search(full_text)
    if bank_m and not ID_RE.search(bank_m.group(0)):
        _add(issues, "warning", "sensitive_bank", "检测到疑似银行卡号/长串账号；简历不应包含银行卡号等财务敏感信息", "删除银行卡号/账号等敏感信息")
    if sensitive_hits:
        labels = []
        for _, label in sensitive_hits:
            if label not in labels:
                labels.append(label)
        _add(issues, "warning", "sensitive_personal", f"出现敏感信息字段：{'、'.join(labels)}；建议删除或仅保留城市/意向等必要信息", "简历只保留姓名、手机、邮箱、城市（可选）、求职意向；不写身份证号、家庭住址、银行卡号、婚育状况")

    # 3) 结构与 ATS
    if "education" not in canon_set:
        _add(issues, "warning", "missing_section", "未识别到教育背景章节；ATS 与 HR 均期望看到标准章节名", "增加“教育背景/教育经历”章节（学校、专业、学历、时间；应届生可写相关课程/荣誉）")
    if not any(c in canon_set for c in EXP_CANONS):
        _add(issues, "warning", "missing_section", "未识别到工作/实习/项目经历章节；简历缺少经历主体", "增加“工作经历”“实习经历”或“项目经验”章节，用动词+行动+结果描述")
    if "skills" not in canon_set:
        _add(issues, "warning", "missing_section", "未识别到技能章节；ATS 难以提取技能关键词", "增加“专业技能”章节，按语言/框架/工具/业务能力分类，分层级描述")
    if docx_meta.get("tables"):
        _add(issues, "warning", "ats_table", f"DOCX 中检测到 {docx_meta['tables']} 个表格；部分 ATS 解析表格会乱序或丢失内容", "改为单栏纯段落排版；如需对齐日期用制表位而非表格")
    if docx_meta.get("images"):
        _add(issues, "warning", "ats_image", f"DOCX 中检测到 {docx_meta['images']} 个图片/图形对象；ATS 可能无法读取，关键信息须以文字呈现", "删除照片/图标/图表；关键技能与成果用文字写出")
    if docx_meta.get("multicolumn"):
        _add(issues, "warning", "ats_multicolumn", "DOCX 使用了多栏排版；ATS 常按单栏线性顺序解析，易造成内容错位", "改为单栏布局")
    if docx_meta.get("header_footer"):
        _add(issues, "warning", "ats_header_footer", "页眉/页脚含文字；部分 ATS 不读取页眉页脚", "不要将姓名、联系方式或关键经历放在页眉页脚")
    if is_markdown:
        if re.search(r"<table\b|\|\s*:?-{2,}", text, re.I):
            _add(issues, "warning", "ats_table", "Markdown 中检测到表格；部分 ATS/导出链路会打乱表格内容", "改为单栏列表，日期与职位放在同一行")
        if re.search(r"!\[[^\]]*\]\(", text) or re.search(r"<img\b", text, re.I):
            _add(issues, "warning", "ats_image", "检测到图片/图标引用；ATS 无法解析图片内容", "关键信息以文字呈现，删除装饰性图片")
        if re.search(r"<div\b|<section\b|<style\b", text, re.I):
            _add(issues, "warning", "nonstandard_markup", "简历中出现 HTML 结构标签；纯文本 ATS 或 Word 导出可能异常", "使用标准 Markdown 标题/列表语法")

    # 4) 字数与长度
    if chars > args.max_chars:
        _add(issues, "warning", "too_long", f"简历正文约 {chars} 字（不含空白），超过建议上限 {args.max_chars} 字；内容可能过密（未做页数估算）", "精简到与岗位最相关的 1–2 页内容量：删次要经历、合并同类技能、压缩职责描述，每条经历保留 2–4 条成果")
    elif chars < 180:
        _add(issues, "warning", "too_short", f"简历正文约 {chars} 字（不含空白），内容偏少", "补充教育/项目/实习/技能中与岗位相关的细节与量化成果")

    # 5) 日期与经历描述
    records = check_dates(sections, issues)
    ach_stats = check_achievements(sections, issues)
    if "熟悉" in full_text and not any(x["code"] == "vague_skill" for x in issues):
        vague_line = next((no for no, raw in enumerate(text.splitlines(), 1) if "熟悉" in raw), None)
        _add(issues, "info", "vague_skill", "出现“熟悉”类模糊技能表述；建议按 精通/熟练/掌握/了解 分层，并用项目经历证明", "技能清单分层级，且只写面试能展开讲的项；避免无法验证的“熟悉”", vague_line)

    # 6) 主观评价词 / 模糊表达
    subjective = [w for w in SUBJECTIVE_WORDS if w in full_text]
    if subjective:
        _add(issues, "warning", "subjective_words", f"检测到主观评价词：{'、'.join(subjective)}；缺少事实支撑，HR 难以核验", "删除或改为可核验的事实与结果（用数字、规模和具体行动替代形容词）")
    if re.search(r"(精通|熟练掌握).{0,4}[，,、].{0,4}(精通|熟练掌握)", full_text):
        pass

    # 7) 岗位关键词覆盖
    explicit: list[str] = []
    if args.keywords:
        explicit = [k.strip() for k in re.split(r"[,，;；]", args.keywords) if k.strip()]
    auto: list[str] = []
    jd_source = False
    if args.jd:
        jd_path = Path(args.jd)
        if not jd_path.is_file():
            print(f"[错误] 找不到 JD 文件: {jd_path}", file=sys.stderr)
            return 2
        try:
            jd_text = jd_path.read_text(encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001
            print(f"[错误] 无法读取 JD 文件: {exc}", file=sys.stderr)
            return 2
        auto = extract_keywords(jd_text)
        jd_source = True
    resume_low = full_text.lower()
    matched, missing_explicit, missing_auto = [], [], []
    for kw in explicit:
        if kw.lower() in resume_low:
            if kw not in matched:
                matched.append(kw)
        elif kw not in missing_explicit:
            missing_explicit.append(kw)
    for kw in auto:
        if kw.lower() in resume_low:
            if kw not in matched:
                matched.append(kw)
        elif kw not in missing_auto:
            missing_auto.append(kw)
    if missing_explicit:
        _add(issues, "warning", "keyword_missing", f"显式岗位关键词未在简历中体现：{'、'.join(missing_explicit)}", "如确有相关经历，请在技能/项目/经历中自然植入并给出证据；不相关或不会的不要硬写")
    if missing_auto:
        _add(issues, "info", "keyword_missing", f"从 JD 自动抽取的关键词未在简历中出现（启发式）：{'、'.join(missing_auto[:20])}", "对照 JD 判断哪些是硬性要求；确有证据的补充到对应经历/技能中，避免关键词堆砌")
    if args.jd and not auto:
        _add(issues, "info", "keyword_empty", "未能从 JD 中自动抽取关键词（JD 可能过短或为纯中文）；可用 --keywords 显式指定", "例如：--keywords \"Python,SQL,数据分析,项目管理\"")

    # 汇总
    errors = sum(1 for x in issues if x["severity"] == "error")
    warnings = sum(1 for x in issues if x["severity"] == "warning")
    infos = sum(1 for x in issues if x["severity"] == "info")
    stats = {
        "chars": chars, "sections": len(sections), "date_ranges": len(records),
        "achievements": ach_stats["achievements"], "quantified": ach_stats["quantified"], "unquantified": ach_stats["unquantified"],
        "placeholder_hits": len(placeholder_hits),
    }
    result = {
        "file": str(path),
        "ok": errors == 0,
        "summary": {"errors": errors, "warnings": warnings, "infos": infos},
        "stats": stats,
        "sections": [{"title": s["title"], "canonical": s["canonical"], "line": s["line"]} for s in sections],
        "keywords": {"source": ("explicit+jd" if explicit and jd_source else "explicit" if explicit else "jd" if jd_source else "none"), "matched": matched, "missing_explicit": missing_explicit, "missing_auto": missing_auto},
        "issues": issues,
    }

    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(result, args.strict))
    if errors > 0:
        return 1
    if args.strict and warnings > 0:
        return 1
    return 0


def render_markdown(result: dict, strict: bool = False) -> str:
    s = result["summary"]
    st = result["stats"]
    lines = [
        "# 简历内容检查报告",
        "",
        f"- 文件：{result['file']}",
        f"- 结果：错误 {s['errors']} | 警告 {s['warnings']} | 提示 {s['infos']}" + ("（--strict：警告也视为失败）" if strict else ""),
        f"- 规模：正文约 {st['chars']} 字（不含空白）| 章节 {st['sections']} 个 | 经历描述 {st['achievements']} 条（含量化 {st['quantified']} 条）| 日期区间 {st['date_ranges']} 个",
        "- 边界：本检查为文本/结构启发式，不判断经历真伪、不估算页数、不评估录用概率；量化/措辞/关键词需结合目标岗位人工复核。",
        "",
    ]
    kw = result["keywords"]
    if kw["source"] != "none":
        lines += ["## 岗位关键词覆盖", ""]
        lines.append(f"- 已覆盖（{len(kw['matched'])}）：{'、'.join(kw['matched']) if kw['matched'] else '（无）'}")
        missing = kw["missing_explicit"] + [k for k in kw["missing_auto"] if k not in kw["missing_explicit"]]
        lines.append(f"- 未覆盖（{len(missing)}）：{'、'.join(missing) if missing else '（无）'}")
        if kw["missing_auto"]:
            lines.append("- 说明：JD 自动抽取为启发式（英文技能词 + 内置中文词表）；未覆盖不代表必补，请对照岗位硬性要求判断。")
        lines.append("")
    grouped = {"error": [], "warning": [], "info": []}
    for item in result["issues"]:
        grouped[item["severity"]].append(item)
    labels = {"error": "错误", "warning": "警告", "info": "提示"}
    lines += ["## 问题清单", ""]
    if not result["issues"]:
        lines += ["未发现错误、警告或提示。投递前仍建议人工校对事实、联系方式与目标岗位匹配度。", ""]
    else:
        for sev in ("error", "warning", "info"):
            items = grouped[sev]
            if not items:
                continue
            lines.append(f"### {labels[sev]}（{len(items)}）")
            lines.append("")
            for item in items:
                where = f"第 {item['line']} 行：" if item.get("line") else ""
                suggestion = f" 建议：{item['suggestion']}" if item.get("suggestion") else ""
                lines.append(f"- `[{item['code']}]` {where}{item['message']}{suggestion}")
            lines.append("")
    lines += [
        "## 已检查项",
        "",
        "- 基本信息与联系方式（手机、邮箱、求职意向、姓名）；教育/工作或实习/项目/技能章节可识别性。",
        "- 占位符残留（[待补充]/XX/待填写等）；敏感信息（身份证号、银行卡号、住址类字段）。",
        "- 经历描述量化提醒、弱动词开头、主观评价词；“熟悉”类模糊技能提示。",
        "- 日期倒序、起止有效性、格式统一、“至今”位置。",
        "- ATS 结构风险（表格/图片/多栏/页眉页脚；Markdown 中的 HTML/表格/图片）；字数上限提醒。",
        "- 岗位关键词覆盖（--keywords 显式词表；--jd 自动抽取英文词 + 内置中文词表）。",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())

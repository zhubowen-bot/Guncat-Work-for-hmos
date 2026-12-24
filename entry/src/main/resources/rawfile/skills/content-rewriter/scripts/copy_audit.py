#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""copy_audit.py — 改写保真审计 + 多平台分发包检查（纯标准库，离线，不修改输入）。

两个子命令:
  rewrite  比较原文与改后文本：字数比例/目标字数、数字漂移、URL/邮箱丢失、
           保留术语、bigram 重合度 → 改表达是否真的改了、有没有新增/遗漏事实线索。
  package  检查标准分发包 Markdown：必备章节/平台模块、小红书/公众号/微博/短视频/知乎
           平台限制、模板占位符、平台正文绝对化/承诺性用语、平台数字是否见于母稿资产卡、
           大章节分隔等。

用法:
  python3 copy_audit.py rewrite --source 原文.md --output 改后.md --mode rewrite
  python3 copy_audit.py rewrite --source 原文.md --output 改后.md --mode shrink --target-chars 300
  python3 copy_audit.py rewrite --source 原文.md --output 改后.md --mode style --keep-term "术语A"
  python3 copy_audit.py package --file 分发包.md
  python3 copy_audit.py package --file 分发包.md --format json --strict

说明: 脚本只给候选与清单，不能判断语义等价、立场偏移、注水质量、事实真伪与合规结论；
      警告必须人工逐条判断（引用、平台惯例、用户指定等可在“统一发布检查”说明后保留）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

VERSION = "1.0.0"
BT = chr(96)
CJK = "[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]"


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def read_text(path):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"找不到文件：{path}")
    try:
        return p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path} 不是 UTF-8 文本：{exc}")


def count_chars(text):
    """非空白字符数（含标点；用于中文字数/比例）。"""
    return len(re.sub(r"\s+", "", text))


def extract_numbers(text):
    """提取数字 token（去掉千分位逗号；全角转半角）。返回 Counter。"""
    t = unicodedata.normalize("NFKC", text)
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    rx = re.compile(r"(?<![A-Za-z0-9.])(?:\d+(?:\.\d+)?)(?:%|％)?(?![A-Za-z0-9])")
    out = Counter()
    for m in rx.finditer(t):
        out[m.group(0)] += 1
    return out


def extract_urls(text):
    urls = set(re.findall(r"https?://[^\s)\]>\"'，。；、]+", text))
    emails = set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
    return urls, emails


def bigram_set(text):
    """字符 bigram 集合（仅保留中英文与数字，忽略空白与标点）。"""
    chars = re.findall(CJK + r"|[A-Za-z0-9]", text)
    return set(zip(chars, chars[1:]))


def bigram_jaccard(a, b):
    sa, sb = bigram_set(a), bigram_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def shorten(s, n=24):
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------------------
# rewrite 子命令
# ---------------------------------------------------------------------------
MODE_RANGES = {
    "rewrite": (0.80, 1.20, "80%–120%（表达改变、篇幅相近）"),
    "expand": (1.25, 3.20, "1.25–3.2 倍（默认 1.5–2 倍；详细展开 2–3 倍）"),
    "shrink": (0.30, 0.80, "30%–80%（默认 50%–60%；大幅压缩 30%–40%）"),
    "style": (0.75, 1.25, "75%–125%（只改表达层，篇幅相近）"),
}


def audit_rewrite(source_text, output_text, mode="rewrite", target_chars=None, tolerance=0.10, keep_terms=None):
    keep_terms = list(keep_terms or [])
    warnings = []
    infos = []

    def warn(code, msg):
        warnings.append({"code": code, "message": msg})

    def info(code, msg):
        infos.append({"code": code, "message": msg})

    sc, oc = count_chars(source_text), count_chars(output_text)
    ratio = (oc / sc) if sc else 0.0
    lo, hi, label = MODE_RANGES[mode]
    if target_chars:
        low = target_chars * (1 - tolerance)
        high = target_chars * (1 + tolerance)
        target_ok = low <= oc <= high
        if not target_ok:
            warn("LENGTH-TARGET", f"改后 {oc} 字，未达到目标 {target_chars} 字（容差 ±{int(tolerance*100)}%：{low:.0f}–{high:.0f} 字）")
    else:
        target_ok = lo <= ratio <= hi
        if not target_ok:
            warn("LENGTH-MODE", f"改后/原文 = {ratio:.2f}（{oc}/{sc} 字），超出 {mode} 模式建议范围 {label}")

    # 数字漂移
    sn, on = extract_numbers(source_text), extract_numbers(output_text)
    added = sorted(set(on) - set(sn), key=lambda x: (len(x), x))
    dropped = sorted(set(sn) - set(on), key=lambda x: (len(x), x))
    if added:
        warn("NUM-ADDED", "改后出现原文没有的数字：" + "、".join(added) + "（若为序号/用户补充可说明；否则可能编造或漂移）")
    if dropped:
        sev = "info" if mode == "shrink" else "warn"
        msg = "原文数字未出现在改后文本：" + "、".join(dropped) + ("（缩写允许省略，但关键数据需保留）" if mode == "shrink" else "（核对是否误删关键数据）")
        if sev == "info":
            info("NUM-DROPPED", msg)
        else:
            warn("NUM-DROPPED", msg)

    # URL / 邮箱
    su, se = extract_urls(source_text)
    ou, oe = extract_urls(output_text)
    lost_urls = sorted(su - ou)
    lost_emails = sorted(se - oe)
    if lost_urls:
        (info if mode == "shrink" else warn)("URL-LOST", "原文链接未保留：" + "、".join(shorten(u, 60) for u in lost_urls))
    if lost_emails:
        (info if mode == "shrink" else warn)("EMAIL-LOST", "原文邮箱未保留：" + "、".join(lost_emails))
    new_urls = sorted(ou - su)
    if new_urls:
        warn("URL-ADDED", "改后新增原文没有的链接：" + "、".join(shorten(u, 60) for u in new_urls))

    # 保留术语
    term_report = []
    for term in keep_terms:
        in_src = term in source_text
        in_out = term in output_text
        term_report.append({"term": term, "in_source": in_src, "in_output": in_out})
        if not in_out:
            warn("TERM-MISSING", f"保留术语缺失：{term}" + ("" if in_src else "（原文中也未找到，请确认是否为要保留的原文术语）"))
        elif not in_src:
            info("TERM-NEW", f"术语 {term} 原文本没有，改后新增（确认是用户要求或原文同义表达）")

    # 重合度
    overlap = None
    if mode in ("rewrite", "style"):
        overlap = round(bigram_jaccard(source_text, output_text), 3)
        limit = 0.90 if mode == "rewrite" else 0.92
        if overlap > limit:
            warn("OVERLAP-HIGH", f"字符 bigram 重合度 {overlap:.3f} 偏高（>{limit}）：表达可能几乎没变，需要重写句式/开头/段落组织，而不是只换个别词")
    elif mode in ("expand", "shrink"):
        overlap = round(bigram_jaccard(source_text, output_text), 3)

    return {
        "mode": mode,
        "source_chars": sc,
        "output_chars": oc,
        "ratio": round(ratio, 3),
        "target_chars": target_chars,
        "target_ok": bool(target_ok),
        "expected": label,
        "numbers": {"source_unique": len(sn), "output_unique": len(on), "added": added, "dropped": dropped},
        "urls": {"lost": lost_urls, "added": new_urls, "emails_lost": lost_emails},
        "terms": term_report,
        "bigram_overlap": overlap,
        "warnings": warnings,
        "infos": infos,
        "verdict": "pass" if not warnings else "needs_review",
    }


def run_rewrite(args):
    try:
        src = read_text(args.source)
        out = read_text(args.output)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if not src.strip() or not out.strip():
        print("错误：原文或改后文本为空。", file=sys.stderr)
        return 2
    if args.mode not in MODE_RANGES:
        print(f"错误：未知 --mode {args.mode}；可选：{', '.join(MODE_RANGES)}", file=sys.stderr)
        return 2
    if args.target_chars is not None and args.target_chars <= 0:
        print("错误：--target-chars 必须为正整数。", file=sys.stderr)
        return 2
    if not (0 < args.tolerance < 1):
        print("错误：--tolerance 需在 0 与 1 之间（默认 0.1）。", file=sys.stderr)
        return 2

    res = audit_rewrite(src, out, mode=args.mode, target_chars=args.target_chars,
                        tolerance=args.tolerance, keep_terms=args.keep_term)
    res = {"tool": "copy_audit.py", "version": VERSION, "command": "rewrite",
           "source": args.source, "output": args.output, **res}

    if args.format == "json":
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"改写保真审计｜mode={args.mode}｜{args.source} → {args.output}")
        print(f"字数: 原文 {res['source_chars']} → 改后 {res['output_chars']}（比例 {res['ratio']:.2f}）{'✅' if res['target_ok'] else '❌'} {res['expected']}")
        if res["target_chars"]:
            print(f"目标字数: {res['target_chars']} ± {int(args.tolerance*100)}%")
        nm = res["numbers"]
        print(f"数字: 原文 {nm['source_unique']} 种 / 改后 {nm['output_unique']} 种" + (f"｜新增: {'、'.join(nm['added'])}" if nm["added"] else "｜无新增") + (f"｜遗漏: {'、'.join(nm['dropped'])}" if nm["dropped"] else "｜无遗漏"))
        if res["bigram_overlap"] is not None:
            print(f"字符 bigram 重合度: {res['bigram_overlap']:.3f}")
        if res["terms"]:
            print("保留术语: " + "｜".join(f"{t['term']} {'✅' if t['in_output'] else '❌'}" for t in res["terms"]))
        if res["urls"]["lost"] or res["urls"]["added"]:
            print(f"链接: 丢失 {len(res['urls']['lost'])}｜新增 {len(res['urls']['added'])}")
        for i in res["infos"]:
            print(f"[提示] {i['code']} {i['message']}")
        if res["warnings"]:
            print(f"警告 {len(res['warnings'])} 条（逐条判断）：")
            for wmsg in res["warnings"]:
                print(f"  [警告] {wmsg['code']} {wmsg['message']}")
        else:
            print("警告 0 条。仍请通读原文对照：语义/立场/注水/新增观点无法由脚本判断。")
        print("结论: " + ("通过（脚本层）" if res["verdict"] == "pass" else "需人工复核警告项"))

    if args.strict and res["warnings"]:
        return 1
    return 0
# ---------------------------------------------------------------------------
# package 子命令：解析
# ---------------------------------------------------------------------------
PLATFORM_NAMES = {
    "xhs": "小红书", "wechat": "公众号", "shortvideo": "短视频", "weibo": "微博", "zhihu": "知乎",
    "moments": "朋友圈", "toutiao": "头条", "bilibili": "B站", "linkedin": "LinkedIn", "other": "未识别平台",
}
PLATFORM_SECS = {"xhs", "wechat", "shortvideo", "weibo", "zhihu", "moments", "toutiao", "bilibili", "linkedin"}


def classify_section(title):
    t = re.sub(r"^[一二三四五六七八九十百0-9]+\s*[、.．)]\s*", "", title).strip()
    if "母稿" in t:
        return "mother"
    if "策略" in t or "总览" in t:
        return "strategy"
    if "小红书" in t:
        return "xhs"
    if "公众号" in t or "微信公众" in t:
        return "wechat"
    if "短视频" in t or "抖音" in t or "视频号" in t:
        return "shortvideo"
    if "微博" in t:
        return "weibo"
    if "知乎" in t:
        return "zhihu"
    if "朋友圈" in t:
        return "moments"
    if "头条" in t:
        return "toutiao"
    if "B站" in t or "bilibili" in t.lower() or "哔哩" in t:
        return "bilibili"
    if "领英" in t or "linkedin" in t.lower():
        return "linkedin"
    if "发布检查" in t or "统一发布" in t or "自检" in t:
        return "check"
    return "other"


def classify_module(title):
    t = title.strip()
    if "分镜" in t:
        return "storyboard"
    if "口播" in t:
        return "oral"
    if "配图" in t or "视觉" in t:
        return "visual"
    if "标题" in t or "封面文案" in t:
        return "title"
    if "策略" in t or "创意" in t:
        return "strategy"
    if "互动" in t:
        return "interaction"
    if "正文" in t or "文案" in t or "回答" in t:
        return "body"
    if "来源" in t or "参考" in t:
        return "refs"
    if "声明" in t:
        return "disclosure"
    return "other"


def parse_sections(text):
    lines = text.split("\n")
    sections = []
    cur = None
    in_fence = False
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith(BT * 3) or s.startswith("~~~"):
            in_fence = not in_fence
            if cur is not None:
                cur["lines"].append(ln)
            continue
        if not in_fence:
            m = re.match(r"^##\s+(.+?)\s*$", ln)
            if m:
                cur = {"title": m.group(1).strip(), "line": i + 1, "kind": classify_section(m.group(1)), "lines": []}
                sections.append(cur)
                continue
        if cur is not None:
            cur["lines"].append(ln)
    for sec in sections:
        modules = []
        curm = None
        in_fence = False
        for j, ln in enumerate(sec["lines"]):
            s = ln.strip()
            if s.startswith(BT * 3) or s.startswith("~~~"):
                in_fence = not in_fence
                if curm is not None:
                    curm["lines"].append(ln)
                continue
            if not in_fence:
                m = re.match(r"^###\s+(.+?)\s*$", ln)
                if m:
                    curm = {"title": m.group(1).strip(), "kind": classify_module(m.group(1)), "line": sec["line"] + j + 1, "lines": []}
                    modules.append(curm)
                    continue
            if curm is not None:
                curm["lines"].append(ln)
        sec["modules"] = modules
        sec["raw"] = "\n".join(sec["lines"]).strip("\n")
    return sections


def mod_raw(mod):
    return "\n".join(mod["lines"])


def md_lines(raw):
    lines = []
    in_fence = False
    for ln in raw.split("\n"):
        s = ln.strip()
        if s.startswith(BT * 3) or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not s:
            continue
        if s.startswith("|") or s.startswith("!["):
            continue
        s = re.sub(r"^>\s?", "", s)
        s = re.sub(r"^#{1,6}\s+", "", s)
        s = re.sub(r"^[-*+•]\s+", "", s)
        s = re.sub(r"^\d+[.)、]\s+", "", s)
        s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
        s = s.replace("**", "").replace("__", "").replace(BT, "")
        s = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", s)
        lines.append(s)
    return lines


def plain_text(raw):
    return "\n".join(md_lines(raw)).strip()


def count_plain(raw):
    return count_chars(plain_text(raw))


def clean_title(s):
    s = re.sub(r"^>\s?", "", str(s)).strip()
    s = re.sub(r"^(?:[-*+•]|\d+[.、)])\s+", "", s)
    s = s.replace("**", "").strip()
    s = re.sub(r"^(?:主标题|备选标题\s*\d*|标题\s*\d*|平台标题\s*\d*|视频标题\s*\d*|封面文案\s*\d*|备选\s*[A-Za-z0-9一二三四五六七八九十]+)\s*[：:]\s*", "", s)
    s = s.strip().strip("「」“”\"'").strip()
    return s


TITLE_LABEL_RE = re.compile(
    r"^(?:[-*+•]\s*)?(?:\*\*)?(主标题|备选标题\s*\d*|平台标题\s*\d*|视频标题\s*\d*|标题\s*\d*|封面文案\s*\d*|文案\s*\d*|备选\s*[A-Za-z0-9一二三四五六七八九十]+)(?:\*\*)?\s*[：:]\s*(.+)$"
)


def parse_labeled(raw):
    entries = []
    for ln in raw.split("\n"):
        s = re.sub(r"^>\s?", "", ln.strip())
        if not s or s.startswith(BT * 3) or s.startswith("~~~") or s.startswith("|") or s.startswith("#"):
            continue
        m = TITLE_LABEL_RE.match(s)
        if m:
            label = re.sub(r"\s+", "", m.group(1))
            val = clean_title(m.group(2))
            if val:
                entries.append((label, val))
    return entries


def bullet_lines(raw):
    out = []
    for ln in raw.split("\n"):
        s = re.sub(r"^>\s?", "", ln.strip())
        if not s or s.startswith(("#", "|", "![", BT * 3, "~~~")):
            continue
        if re.match(r"^(?:[-*+•]|\d+[.、)])\s+", s):
            out.append(s)
        elif not re.match(r"^[（(].*[)）]$", s) and not s.startswith("摘要") and not TITLE_LABEL_RE.match(s):
            # 纯文本行也当作候选（标题模块里常见一行一个标题）
            out.append(s)
    return out


def collect_xhs_titles(sec):
    titles = []
    for m in sec["modules"]:
        if m["kind"] != "title":
            continue
        raw = mod_raw(m)
        for label, val in parse_labeled(raw):
            titles.append(val)
        for ln in bullet_lines(raw):
            if TITLE_LABEL_RE.match(ln):
                continue
            if ln.strip().startswith("备选标题"):
                # “备选标题：A / B” 分隔写法
                body = re.sub(r"^[-*+•\s]*备选标题\s*[：:]\s*", "", ln)
                parts = [p.strip() for p in re.split(r"\s*[｜|/]\s*", body) if p.strip()]
                if len(parts) > 1:
                    titles.extend(clean_title(p) for p in parts)
                continue
            v = clean_title(ln)
            if v and len(v) >= 2:
                titles.append(v)
    return titles


def residue_issues(raw, allow_h4=False):
    issues = []
    has_bold = "**" in raw.replace("**", "", 0) and "**" in raw
    if "**" in raw:
        issues.append("含 Markdown 加粗 **")
    for ln in raw.split("\n"):
        s = ln.strip()
        if re.match(r"^#{1,6}\s+", s):
            if allow_h4 and s.startswith("#### "):
                continue
            issues.append("含 Markdown 标题 " + s.split()[0])
            break
    for ln in raw.split("\n"):
        s = ln.strip()
        if s.startswith("|") and s.endswith("|") and s.count("|") >= 2:
            issues.append("含 Markdown 表格")
            break
    return issues


PLACEHOLDER_RE = re.compile(
    r"\{\{[^}\n]{1,40}\}\}|(?:^|\s)(TODO|TBD|XXX)(?=\s|$)|【待填】|（待填）|\[待填\]|此处填写|Lorem ipsum|<[^<>\s][^<>\n]{0,40}>"
)
ABS_RE = re.compile(
    r"最好|最佳|最强|最大|最高|最低|最便宜|最先进|最专业|最权威|最受欢迎|"
    r"第一(?:名|品牌|梯队|选择|推荐|大品牌)|(?:行业|全国|全球|全网|世界|销量|口碑|排名)第一|"
    r"唯一(?:选择|官方|授权|认证|正品|指定|一家)|顶级|国家级|世界级|"
    r"绝对(?:安全|有效|放心|可靠|领先|第一|不会|没有|可以)|100%|百分百|"
    r"保证(?:有效|成功|收益|效果|治愈|通过)|必然(?:有效|成功|带来)|立刻见效|立竿见影|"
    r"永久(?:有效|保持|使用|不变)|彻底(?:解决|根治|消除|治愈)|根治|包治|零风险|无副作用|稳赚|躺赚|史上最|全网最"
)


def extract_fact_numbers(text):
    """提取需要核对的事实数字：两位以上、含小数/百分号、或 ≥10。"""
    out = set()
    for tok, _ in extract_numbers(text).items():
        t = tok.rstrip("%％")
        digits = re.sub(r"[^0-9]", "", t)
        if not digits:
            continue
        try:
            val = float(t)
        except ValueError:
            continue
        if len(digits) >= 2 or "%" in tok or "." in t or val >= 10:
            out.add(tok)
    return out


def parse_storyboard(raw):
    rows = []
    for ln in raw.split("\n"):
        s = ln.strip()
        if s.startswith("|") and s.endswith("|") and s.count("|") >= 3:
            rows.append([c.strip() for c in s.strip("|").split("|")])
    if len(rows) < 2:
        return None, None
    header = rows[0]
    data = []
    for r in rows[1:]:
        if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in r if c):
            continue
        if any(c for c in r):
            data.append(r)
    return header, data


def expected_shots(dur):
    if 13 <= dur <= 18:
        return (4, 6, "15s 约 4–6 镜")
    if 25 <= dur <= 35:
        return (7, 10, "30s 约 7–10 镜")
    if 50 <= dur <= 70:
        return (12, 18, "60s 约 12–18 镜")
    if 80 <= dur <= 100:
        return (18, 24, "90s 约 18–24 镜")
    if dur <= 0:
        return None
    return (max(3, round(dur / 8)), max(4, round(dur / 2.5)), "按约 3–8 秒/镜估算")


# ---------------------------------------------------------------------------
# package 子命令：平台检查
# ---------------------------------------------------------------------------
def _number_drift(name, raw, mother_numbers, add, line):
    if not mother_numbers:
        add("info", name, "NUM-DRIFT", "母稿资产卡未提取到事实数字，跳过平台数字漂移核对", line)
        return
    text = re.sub(r"#[^\s#]+", "", plain_text(raw))
    nums = extract_fact_numbers(text)
    unknown = sorted(nums - mother_numbers, key=lambda x: (len(x), x))
    for num in unknown[:12]:
        add("warn", name, "NUM-DRIFT", f"数字「{num}」未见于母稿资产卡（确认是否新增事实；若是，补进资产卡并注明来源）", line)
    if len(unknown) > 12:
        add("info", name, "NUM-DRIFT", f"另有 {len(unknown) - 12} 个数字未见于资产卡未逐条列出", line)


def _check_xhs(sec, add, metrics, mother_numbers):
    name = "xhs"
    title_mods = [m for m in sec["modules"] if m["kind"] == "title"]
    body_mods = [m for m in sec["modules"] if m["kind"] == "body"]
    titles = collect_xhs_titles(sec)
    if not title_mods:
        add("error", name, "MODULE", "缺少「标题备选」模块（### 1. 标题备选）", sec["line"])
    elif not titles:
        add("warn", name, "TITLE", "标题备选为空", title_mods[0]["line"])
    else:
        if len(titles) < 3 or len(titles) > 5:
            add("warn", name, "TITLE-COUNT", f"标题备选建议 3–5 个（当前 {len(titles)} 个）", title_mods[0]["line"])
        for t in titles:
            n = len(t)
            if n > 20:
                add("warn", name, "TITLE-LEN", f"标题超 20 字（{n} 字）：{shorten(t, 30)}", title_mods[0]["line"])
            elif n < 4:
                add("info", name, "TITLE-SHORT", f"标题仅 {n} 字，确认信息量：{t}", title_mods[0]["line"])
    if not body_mods:
        add("error", name, "MODULE", "缺少「正文」模块（### 2. 正文）", sec["line"])
        metrics[name] = {"titles": len(titles), "body_chars": 0}
        return
    braw = "\n".join(mod_raw(m) for m in body_mods)
    btxt = plain_text(braw)
    chars = count_chars(btxt)
    tags = [t for t in re.findall(r"#[^\s#]+", btxt) if len(t) > 1]
    if chars > 1000:
        add("warn", name, "BODY-LEN", f"正文 {chars} 字，超过小红书 1000 字常见上限（建议 500–800）", body_mods[0]["line"])
    elif chars < 150:
        add("warn", name, "BODY-LEN", f"正文仅 {chars} 字，过短（建议 500–800）", body_mods[0]["line"])
    elif chars < 400:
        add("info", name, "BODY-LEN", f"正文 {chars} 字，偏短（建议 500–800）", body_mods[0]["line"])
    if len(tags) < 3 or len(tags) > 8:
        add("warn", name, "TAGS", f"话题标签建议 3–6 个（当前 {len(tags)} 个）", body_mods[0]["line"])
    for issue in residue_issues(braw, allow_h4=False):
        add("warn", name, "MARKDOWN", f"小红书正文{issue}；发布时应为纯文本", body_mods[0]["line"])
    _number_drift(name, braw, mother_numbers, add, body_mods[0]["line"])
    metrics[name] = {
        "titles": len(titles),
        "max_title_len": max([len(t) for t in titles], default=0),
        "body_chars": chars,
        "tags": len(tags),
    }


def _check_wechat(sec, add, metrics, mother_numbers):
    name = "wechat"
    title_mods = [m for m in sec["modules"] if m["kind"] == "title"]
    body_mods = [m for m in sec["modules"] if m["kind"] == "body"]
    main, alt = [], []
    summary = None
    for m in title_mods:
        raw = mod_raw(m)
        sm = re.search(r"摘要\s*[：:]\s*([^\n]+)", raw)
        if sm and summary is None:
            summary = clean_title(sm.group(1))
        if "备选" in m["title"]:
            for label, val in parse_labeled(raw):
                parts = re.split(r"\s*[；;｜|]\s*", val) if ("备选" in label and re.search(r"[；;｜|]", val)) else [val]
                alt.extend(clean_title(p) for p in parts if clean_title(p))
            for ln in bullet_lines(raw):
                if TITLE_LABEL_RE.match(ln):
                    continue
                v = clean_title(ln)
                if v and len(v) >= 2:
                    alt.append(v)
            continue
        entries = parse_labeled(raw)
        got = False
        for label, val in entries:
            got = True
            if "摘要" in label or "封面" in label:
                continue
            if "备选" in label:
                parts = re.split(r"\s*[；;｜|]\s*", val) if re.search(r"[；;｜|]", val) else [val]
                alt.extend(clean_title(p) for p in parts if clean_title(p))
            elif "标题" in label:
                main.append(val)
        if not got:
            for ln in bullet_lines(raw):
                s = re.sub(r"^>\s?", "", ln).strip()
                if re.match(r"^(?:[-*+•]\s*)?摘要", s):
                    continue
                v = clean_title(s)
                if v and len(v) >= 2:
                    if not main:
                        main.append(v)
                    else:
                        alt.append(v)
    if not title_mods:
        add("error", name, "MODULE", "缺少「标题与摘要」模块（### 1. 标题与摘要）", sec["line"])
    else:
        if not main:
            add("warn", name, "TITLE", "缺少主标题（标题：…）", title_mods[0]["line"])
        else:
            for t in main:
                if len(t) > 64:
                    add("warn", name, "TITLE-LEN", f"主标题超 64 字（{len(t)} 字）：{shorten(t, 30)}", title_mods[0]["line"])
                elif len(t) > 32:
                    add("info", name, "TITLE-LEN", f"主标题 {len(t)} 字，建议 15–32 字更利传播", title_mods[0]["line"])
        if alt and (len(alt) < 2 or len(alt) > 4):
            add("info", name, "ALT-TITLE", f"备选标题建议 2–4 个（当前 {len(alt)} 个）", title_mods[0]["line"])
        if not summary:
            add("warn", name, "SUMMARY", "缺少摘要（建议 ≤120 字，写清读完能得到什么）", title_mods[0]["line"])
        elif len(summary) > 120:
            add("warn", name, "SUMMARY", f"摘要 {len(summary)} 字，超过 120 字（分享卡片会被截断）", title_mods[0]["line"])
        elif len(summary) < 15:
            add("info", name, "SUMMARY", f"摘要仅 {len(summary)} 字，可能信息不足", title_mods[0]["line"])
    if not body_mods:
        add("error", name, "MODULE", "缺少「正文」模块（### 2. 正文）", sec["line"])
        metrics[name] = {"main_titles": len(main), "summary_len": len(summary or ""), "body_chars": 0}
        return
    braw = "\n".join(mod_raw(m) for m in body_mods)
    chars = count_plain(braw)
    if chars < 1000:
        add("warn", name, "BODY-LEN", f"正文仅 {chars} 字，过短（建议 1500–3000 字完整成文）", body_mods[0]["line"])
    elif chars > 6000:
        add("warn", name, "BODY-LEN", f"正文 {chars} 字，过长（建议 1500–3000；超过 6000 考虑拆分或精简）", body_mods[0]["line"])
    elif chars < 1500:
        add("info", name, "BODY-LEN", f"正文 {chars} 字，略短于建议区间 1500–3000 字", body_mods[0]["line"])
    elif chars > 3000:
        add("info", name, "BODY-LEN", f"正文 {chars} 字，略长于建议区间 1500–3000 字（长文可接受，检查节奏）", body_mods[0]["line"])
    for issue in residue_issues(braw, allow_h4=True):
        add("warn", name, "MARKDOWN", f"公众号正文{issue}；正文应为纯文本（仅 #### 小标题可用）", body_mods[0]["line"])
    _number_drift(name, braw, mother_numbers, add, body_mods[0]["line"])
    metrics[name] = {
        "main_titles": len(main),
        "max_main_title_len": max([len(t) for t in main], default=0),
        "alt_titles": len(alt),
        "summary_len": len(summary or ""),
        "body_chars": chars,
    }


def _check_weibo(sec, add, metrics, mother_numbers):
    name = "weibo"
    body_mods = [m for m in sec["modules"] if m["kind"] == "body"]
    if not body_mods:
        add("error", name, "MODULE", "缺少「微博正文」模块（### 1. 微博正文）", sec["line"])
        metrics[name] = {"mode": "none", "items": 0, "chars": 0, "max_item_chars": 0, "topics": 0}
        return
    raw = "\n".join(mod_raw(m) for m in body_mods)
    item_re = re.compile(r"^\s*(\d+)[.、)]\s+(.*)$")
    items = []
    cur = None
    in_fence = False
    for ln in raw.split("\n"):
        s = ln.strip()
        if s.startswith(BT * 3) or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not s:
            if cur is not None:
                cur.append("")
            continue
        m = item_re.match(s)
        if m and not in_fence:
            if cur is not None:
                items.append("\n".join(cur))
            cur = [m.group(2)]
        else:
            if cur is None:
                cur = []
            cur.append(s)
    if cur is not None:
        items.append("\n".join(cur))
    items = [plain_text(x) for x in items if plain_text(x).strip()]
    multi = len(items) >= 2
    plain_all = plain_text(raw)
    if multi:
        counts = [count_chars(x) for x in items]
        maxc = max(counts)
        chars = sum(counts)
        if maxc > 2000:
            add("warn", name, "LEN", f"连发中有单条 {maxc} 字，超过 2000 字上限", body_mods[0]["line"])
        elif maxc > 600:
            add("info", name, "LEN", f"连发单条最长 {maxc} 字，建议每条 140–300 字更利阅读", body_mods[0]["line"])
    else:
        chars = count_chars(plain_all)
        maxc = chars
        if chars > 2000:
            add("warn", name, "LEN", f"微博正文 {chars} 字，超过 2000 字（建议 140–300 字，核心信息放前 140 字）", body_mods[0]["line"])
        elif chars > 600:
            add("info", name, "LEN", f"微博正文 {chars} 字，偏长（建议 140–300 字；前 140 字需含核心）", body_mods[0]["line"])
    if chars < 20:
        add("warn", name, "LEN", f"微博正文仅 {chars} 字，过短", body_mods[0]["line"])
    topics = re.findall(r"#[^#\s]{1,30}#", plain_all)
    if len(topics) < 1 or len(topics) > 3:
        add("warn", name, "TOPICS", f"话题标签 #话题# 建议 1–3 个（当前 {len(topics)} 个）", body_mods[0]["line"])
    for issue in residue_issues(raw, allow_h4=False):
        add("warn", name, "MARKDOWN", f"微博正文{issue}；微博正文应为纯文本", body_mods[0]["line"])
    _number_drift(name, raw, mother_numbers, add, body_mods[0]["line"])
    metrics[name] = {
        "mode": "multi" if multi else "single",
        "items": len(items) if multi else 1,
        "chars": chars,
        "max_item_chars": maxc,
        "topics": len(topics),
    }


def _collect_sv_titles(sec):
    platform, cover = [], []
    for m in sec["modules"]:
        if m["kind"] != "title":
            continue
        raw = mod_raw(m)
        for label, val in parse_labeled(raw):
            if "封面" in label:
                cover.append(val)
            elif "标题" in label:
                platform.append(val)
        for ln in bullet_lines(raw):
            if TITLE_LABEL_RE.match(ln):
                continue
            s = re.sub(r"^>\s?", "", ln).strip()
            v = clean_title(s)
            if v and len(v) >= 2:
                platform.append(v)
    return platform, cover


def _check_shortvideo(sec, add, metrics, mother_numbers):
    name = "shortvideo"
    title_mods = [m for m in sec["modules"] if m["kind"] == "title"]
    platform, cover = _collect_sv_titles(sec)
    if not title_mods:
        add("warn", name, "MODULE", "缺少「标题与封面文案」模块（### 1. 标题与封面文案）", sec["line"])
    else:
        if not platform:
            add("warn", name, "TITLE", "缺少平台标题备选（平台标题：…）", title_mods[0]["line"])
        else:
            if len(platform) < 3 or len(platform) > 5:
                add("warn", name, "TITLE-COUNT", f"平台标题建议 3–5 个（当前 {len(platform)} 个）", title_mods[0]["line"])
            for t in platform:
                if len(t) > 55:
                    add("warn", name, "TITLE-LEN", f"平台标题超 55 字（{len(t)} 字）：{shorten(t, 30)}", title_mods[0]["line"])
        if not cover:
            add("warn", name, "COVER", "缺少封面文案（封面文案：…，建议 1–3 个，单个 ≤20 字）", title_mods[0]["line"])
        else:
            if len(cover) > 3:
                add("warn", name, "COVER", f"封面文案建议 1–3 个（当前 {len(cover)} 个）", title_mods[0]["line"])
            for c in cover:
                if len(c) > 20:
                    add("warn", name, "COVER-LEN", f"封面文案超 20 字（{len(c)} 字）：{shorten(c, 24)}", title_mods[0]["line"])

    story_mods = [m for m in sec["modules"] if m["kind"] == "storyboard"]
    oral_mods = [m for m in sec["modules"] if m["kind"] == "oral"]
    shot_info = {"cols": 0, "rows": 0, "duration_s": 0, "mode": "none"}
    if story_mods:
        raw = "\n".join(mod_raw(m) for m in story_mods)
        header, data = parse_storyboard(raw)
        if header is None:
            add("warn", name, "STORYBOARD", "分镜表未识别到 Markdown 管道表格（7 列：镜号/时长/景别/机位/画面内容/台词/音效花字）", story_mods[0]["line"])
        else:
            cols = len(header)
            rows = len(data)
            shot_info["cols"] = cols
            shot_info["rows"] = rows
            shot_info["mode"] = "storyboard"
            if cols != 7:
                add("warn", name, "STORYBOARD", f"分镜表为 {cols} 列（应为 7 列：镜号/时长/景别/机位/画面内容/台词/音效花字）", story_mods[0]["line"])
            missing = []
            for req in ("镜号", "时长", "景别", "机位", "画面", "台词"):
                if not any(req in h for h in header):
                    missing.append(req)
            if not any(("音效" in h or "花字" in h) for h in header):
                missing.append("音效/花字")
            if missing:
                add("warn", name, "STORYBOARD", "分镜表表头缺少列：" + "、".join(missing), story_mods[0]["line"])
            if rows < 3:
                add("warn", name, "STORYBOARD", f"分镜表仅 {rows} 行镜头，过少；确认是否为完整可拍脚本", story_mods[0]["line"])
            dur_idx = next((i for i, h in enumerate(header) if "时长" in h), -1)
            durations = []
            if dur_idx >= 0:
                for r in data:
                    if dur_idx < len(r):
                        dm = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|S|秒)", r[dur_idx])
                        if dm:
                            durations.append(float(dm.group(1)))
            total = sum(durations)
            shot_info["duration_s"] = round(total, 1)
            if not durations:
                add("info", name, "STORYBOARD", "未从「时长」列解析出总时长；请用 3s / 5秒 这类写法，便于核对镜头数", story_mods[0]["line"])
            else:
                if len(durations) < rows:
                    add("info", name, "STORYBOARD", f"{rows} 行镜头中仅 {len(durations)} 行解析出时长，确认格式", story_mods[0]["line"])
                exp = expected_shots(total)
                if exp and (rows < exp[0] or rows > exp[1]):
                    add("warn", name, "STORYBOARD", f"镜头数 {rows} 与总时长约 {total:.0f}s 不匹配（参考：{exp[2]}）", story_mods[0]["line"])
    elif oral_mods:
        raw = "\n".join(mod_raw(m) for m in oral_mods)
        chars = count_plain(raw)
        shot_info["mode"] = "oral"
        shot_info["rows"] = 1
        shot_info["oral_chars"] = chars
        if chars < 80:
            add("warn", name, "ORAL", f"口播稿仅 {chars} 字，过短；确认是否可拍", oral_mods[0]["line"])
        else:
            add("info", name, "ORAL", "使用口播稿替代分镜表；确认每段含时长/画面提示，或改用 7 列分镜表", oral_mods[0]["line"])
    else:
        add("warn", name, "STORYBOARD", "缺少「分镜表」或「口播稿」模块（### 3. 分镜表）", sec["line"])

    # 创意策略存在性
    if not any(m["kind"] == "strategy" for m in sec["modules"]):
        add("info", name, "STRATEGY", "未找到「创意策略」模块（建议写清创意切入/前 3 秒钩子/情绪弧线/视觉关键词）", sec["line"])

    metrics[name] = {
        "platform_titles": len(platform),
        "max_title_len": max([len(t) for t in platform], default=0),
        "cover_titles": len(cover),
        "max_cover_len": max([len(c) for c in cover], default=0),
        "storyboard": shot_info,
    }


def _check_zhihu(sec, add, metrics, mother_numbers):
    name = "zhihu"
    title_mods = [m for m in sec["modules"] if m["kind"] == "title"]
    body_mods = [m for m in sec["modules"] if m["kind"] == "body"]
    titles = collect_xhs_titles(sec) if title_mods else []
    if not title_mods:
        add("warn", name, "MODULE", "缺少「标题」模块（### 1. 标题）", sec["line"])
    elif not titles:
        add("warn", name, "TITLE", "标题为空", title_mods[0]["line"])
    else:
        for t in titles:
            if len(t) > 80:
                add("warn", name, "TITLE-LEN", f"标题 {len(t)} 字，偏长（建议 ≤60 字）：{shorten(t, 30)}", title_mods[0]["line"])
            elif len(t) > 60:
                add("info", name, "TITLE-LEN", f"标题 {len(t)} 字，建议 ≤60 字", title_mods[0]["line"])
    if not body_mods:
        add("error", name, "MODULE", "缺少「正文」模块（### 2. 正文）", sec["line"])
        metrics[name] = {"titles": len(titles), "body_chars": 0}
        return
    braw = "\n".join(mod_raw(m) for m in body_mods)
    chars = count_plain(braw)
    if chars < 500:
        add("warn", name, "BODY-LEN", f"正文仅 {chars} 字，过短（知乎建议 1500–4000 字）", body_mods[0]["line"])
    elif chars < 800:
        add("warn", name, "BODY-LEN", f"正文 {chars} 字，偏短（知乎建议 1500–4000 字）", body_mods[0]["line"])
    elif chars < 1500:
        add("info", name, "BODY-LEN", f"正文 {chars} 字，略短于建议区间 1500–4000 字", body_mods[0]["line"])
    elif chars > 8000:
        add("info", name, "BODY-LEN", f"正文 {chars} 字，较长（知乎长回答可接受，检查节奏与信息密度）", body_mods[0]["line"])
    for issue in residue_issues(braw, allow_h4=True):
        add("warn", name, "MARKDOWN", f"知乎正文{issue}；正文应为纯文本（仅 #### 小标题可用）", body_mods[0]["line"])
    _number_drift(name, braw, mother_numbers, add, body_mods[0]["line"])
    metrics[name] = {"titles": len(titles), "body_chars": chars}


def _check_moments(sec, add, metrics, mother_numbers):
    name = "moments"
    mods = [m for m in sec["modules"] if m["kind"] in ("body", "title", "other")]
    raw = "\n".join(mod_raw(m) for m in mods) if mods else sec["raw"]
    chars = count_plain(raw)
    if chars < 10:
        add("warn", name, "BODY", "朋友圈文案为空或过短", sec["line"])
    elif chars > 300:
        add("info", name, "BODY-LEN", f"朋友圈文案 {chars} 字，偏长；建议前 6 行（约 120 字）内表达完核心", sec["line"])
    _number_drift(name, raw, mother_numbers, add, sec["line"])
    metrics[name] = {"chars": chars}


def _check_light(sec, kind, add, metrics, mother_numbers):
    name = kind
    title_mods = [m for m in sec["modules"] if m["kind"] == "title"]
    body_mods = [m for m in sec["modules"] if m["kind"] in ("body", "oral")]
    if not title_mods and not body_mods:
        add("warn", name, "MODULE", "未识别到核心模块（标题/正文/文案）；请按 platform-zhihu-and-others.md 快速卡补充，或人工核对", sec["line"])
        metrics[name] = {"body_chars": 0}
        return
    braw = "\n".join(mod_raw(m) for m in body_mods) if body_mods else ""
    chars = count_plain(braw) if braw else 0
    if braw:
        _number_drift(name, braw, mother_numbers, add, body_mods[0]["line"])
    metrics[name] = {"titles": len(title_mods), "body_chars": chars}


# ---------------------------------------------------------------------------
# package 子命令：总检查
# ---------------------------------------------------------------------------
def check_package(text):
    sections = parse_sections(text)
    issues = []
    metrics = {}

    def add(level, platform, rule, message, line=None):
        issues.append({"level": level, "platform": platform, "rule": rule, "message": message, "line": line})

    by_kind = {}
    for sec in sections:
        by_kind.setdefault(sec["kind"], []).append(sec)
    for kind, secs in by_kind.items():
        if len(secs) > 1 and (kind in PLATFORM_SECS or kind in ("mother", "strategy", "check")):
            add("warn", PLATFORM_NAMES.get(kind, kind), "DUP-SECTION", f"同类章节出现 {len(secs)} 次（「{secs[0]['title']}」等）；同一章节/平台只应出现一次", secs[1]["line"])

    mother_sec = by_kind.get("mother", [None])[0]
    mother_numbers = set()
    if mother_sec is None:
        add("error", "结构", "MISSING-MOTHER", "缺少「母稿资产卡」大章节（## 一、母稿资产卡）")
    else:
        mraw = mother_sec["raw"]
        if count_chars(plain_text(mraw)) < 30:
            add("warn", "结构", "MOTHER-THIN", "母稿资产卡内容过少；至少写清原文主题/核心主线/关键信息/必须保留/风险与待确认", mother_sec["line"])
        missing_fields = [f for f in ("原文主题", "核心主线", "关键信息", "必须保留") if f not in mraw]
        if len(missing_fields) >= 2:
            add("warn", "结构", "MOTHER-FIELDS", "母稿资产卡字段不完整，缺少：" + "、".join(missing_fields), mother_sec["line"])
        mother_numbers = extract_fact_numbers(plain_text(mraw))

    strategy_sec = by_kind.get("strategy", [None])[0]
    if strategy_sec is None:
        add("warn", "结构", "MISSING-STRATEGY", "缺少「分发策略总览」大章节（## 二、分发策略总览）")
    elif count_chars(re.sub(r"[|\-\s]", "", strategy_sec["raw"])) < 20:
        add("warn", "结构", "STRATEGY-THIN", "分发策略总览内容过少；至少列出平台/角色/切口/成品模块/优先级", strategy_sec["line"])

    check_sec = by_kind.get("check", [None])[0]
    if check_sec is None:
        add("warn", "结构", "MISSING-CHECK", "缺少「统一发布检查」大章节（文末）")
    elif count_chars(re.sub(r"[|\-\s]", "", check_sec["raw"])) < 20:
        add("warn", "结构", "CHECK-THIN", "统一发布检查内容过少；需写清事实边界/合规/平台核对/一致性/待确认/配图说明", check_sec["line"])

    platform_secs = [s for s in sections if s["kind"] in PLATFORM_SECS]
    for sec in platform_secs:
        k = sec["kind"]
        if k == "xhs":
            _check_xhs(sec, add, metrics, mother_numbers)
        elif k == "wechat":
            _check_wechat(sec, add, metrics, mother_numbers)
        elif k == "shortvideo":
            _check_shortvideo(sec, add, metrics, mother_numbers)
        elif k == "weibo":
            _check_weibo(sec, add, metrics, mother_numbers)
        elif k == "zhihu":
            _check_zhihu(sec, add, metrics, mother_numbers)
        elif k == "moments":
            _check_moments(sec, add, metrics, mother_numbers)
        elif k in ("toutiao", "bilibili", "linkedin"):
            _check_light(sec, k, add, metrics, mother_numbers)
    if not platform_secs:
        add("error", "结构", "NO-PLATFORM", "未找到任何平台版本章节（如 ## 三、小红书版本）；分发包至少包含一个平台")
    unknown = [s for s in sections if s["kind"] == "other"]
    for s in unknown:
        add("info", "结构", "UNKNOWN-SECTION", f"未识别的章节「## {s['title']}」；脚本不检查，请人工核对（若为其它平台，可命名含平台名）", s["line"])

    # 章节分隔
    for idx in range(1, len(sections)):
        prev, sec = sections[idx - 1], sections[idx]
        last = next((l.strip() for l in reversed(prev["lines"]) if l.strip()), "")
        if last != "---":
            add("warn", PLATFORM_NAMES.get(sec["kind"], sec["kind"]), "SEPARATOR", f"大章节「## {sec['title']}」前缺少独立一行 --- 分隔（排版 SSOT）", sec["line"])

    # 占位符与模板说明
    raw_lines = text.split("\n")
    placeholder_count = 0
    for i, ln in enumerate(raw_lines, start=1):
        if "使用说明（交付前删除" in ln or "交付前删除本行" in ln:
            add("warn", "格式", "TEMPLATE-NOTE", "模板说明块未删除；交付前删除使用说明", i)
        for m in PLACEHOLDER_RE.finditer(ln):
            tok = m.group(0)
            if re.match(r"^</?(?:br|p|div|span|strong|em|a|img|b|i|ul|ol|li|h[1-6]|table|tr|td)\b", tok, re.I):
                continue
            placeholder_count += 1
            if placeholder_count <= 30:
                add("warn", "格式", "PLACEHOLDER", f"疑似未替换占位符「{shorten(tok, 30)}」；交付稿不得残留", i)

    # 平台成品绝对化/承诺性用语
    sec_kind = None
    in_fence = False
    abs_count = 0
    for i, ln in enumerate(raw_lines, start=1):
        s = ln.strip()
        if s.startswith(BT * 3) or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^##\s+(.+?)\s*$", ln)
        if m:
            sec_kind = classify_section(m.group(1))
            continue
        if sec_kind not in PLATFORM_SECS:
            continue
        if re.match(r"^###\s+", s):
            continue
        for am in ABS_RE.finditer(ln):
            abs_count += 1
            if abs_count <= 30:
                add("warn", PLATFORM_NAMES.get(sec_kind, sec_kind), "ABSOLUTE", f"绝对化/承诺性用语候选「{am.group(0)}」：有据可查的排名/数据需写来源、时间与范围，否则降级或删除。— {shorten(s, 40)}", i)

    counts = {"error": 0, "warn": 0, "info": 0}
    for it in issues:
        counts[it["level"]] = counts.get(it["level"], 0) + 1
    issue_order = {"error": 0, "warn": 1, "info": 2}
    issues_sorted = sorted(enumerate(issues), key=lambda x: (issue_order.get(x[1]["level"], 9), x[1]["line"] or 0, x[0]))
    issues_sorted = [it for _, it in issues_sorted]
    verdict = "pass" if counts["error"] == 0 and counts["warn"] == 0 else "needs_review"
    return {
        "tool": "copy_audit.py",
        "version": VERSION,
        "command": "package",
        "sections": [{"title": s["title"], "kind": s["kind"], "line": s["line"]} for s in sections],
        "platforms": [s["kind"] for s in platform_secs],
        "summary": counts,
        "verdict": verdict,
        "metrics": metrics,
        "issues": issues_sorted,
        "notes": [
            "脚本只检查结构、平台常见限制、占位符、绝对化候选与数字漂移；不能判断语义等价、事实真伪、立场偏移、注水质量或合规结论。",
            "警告必须逐条人工判断：引用原文、平台惯例、用户指定等可在“统一发布检查”说明后保留。",
            "平台字数/标题上限为常见实践锚点，平台规则变化时以官方最新规则为准。",
        ],
    }


def run_package(args):
    try:
        text = read_text(args.file)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if not text.strip():
        print("错误：分发包文件为空。", file=sys.stderr)
        return 2
    res = check_package(text)
    res["file"] = args.file

    if args.format == "json":
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        sm = res["summary"]
        print(f"分发包审计｜{args.file}")
        print(f"结论: " + ("✅ 通过（脚本层）" if res["verdict"] == "pass" else f"⚠️ 需复核（error {sm['error']}｜warn {sm['warn']}｜info {sm['info']}）"))
        print("识别章节: " + " → ".join(f"{s['title']}[{s['kind']}]" for s in res["sections"]) if res["sections"] else "识别章节: 无")
        if res["metrics"]:
            print("平台指标:")
            for k, m in res["metrics"].items():
                nm = PLATFORM_NAMES.get(k, k)
                if k == "xhs":
                    print(f"  [{nm}] 标题 {m['titles']} 个（最长 {m['max_title_len']} 字）｜正文 {m['body_chars']} 字｜话题标签 {m['tags']} 个")
                elif k == "wechat":
                    print(f"  [{nm}] 主标题 {m['main_titles']} 个（最长 {m.get('max_main_title_len', 0)} 字）｜备选标题 {m.get('alt_titles', 0)} 个｜摘要 {m['summary_len']} 字｜正文 {m['body_chars']} 字")
                elif k == "shortvideo":
                    sb = m["storyboard"]
                    if sb["mode"] == "storyboard":
                        print(f"  [{nm}] 平台标题 {m['platform_titles']} 个（最长 {m['max_title_len']} 字）｜封面文案 {m['cover_titles']} 个（最长 {m['max_cover_len']} 字）｜分镜 {sb['rows']} 镜｜{sb['cols']} 列｜总时长约 {sb['duration_s']}s")
                    elif sb["mode"] == "oral":
                        print(f"  [{nm}] 平台标题 {m['platform_titles']} 个｜封面文案 {m['cover_titles']} 个｜口播稿 {sb.get('oral_chars', 0)} 字（未用分镜表）")
                    else:
                        print(f"  [{nm}] 平台标题 {m['platform_titles']} 个｜封面文案 {m['cover_titles']} 个｜无分镜/口播")
                elif k == "weibo":
                    print(f"  [{nm}] {'连发 ' + str(m['items']) + ' 条' if m.get('mode') == 'multi' else '单条'}｜共 {m['chars']} 字（单条最长 {m['max_item_chars']} 字）｜话题 {m['topics']} 个")
                elif k == "zhihu":
                    print(f"  [{nm}] 标题 {m['titles']} 个｜正文 {m['body_chars']} 字")
                elif k == "moments":
                    print(f"  [{nm}] 文案 {m['chars']} 字")
                else:
                    print(f"  [{nm}] 标题模块 {m.get('titles', 0)} 个｜正文 {m.get('body_chars', 0)} 字")
        errs = [it for it in res["issues"] if it["level"] == "error"]
        warns = [it for it in res["issues"] if it["level"] == "warn"]
        infos = [it for it in res["issues"] if it["level"] == "info"]
        if errs:
            print(f"错误 {len(errs)} 条（必须修）：")
            for it in errs:
                print(f"  [错误] {it['platform']} {it['rule']}｜{it['message']}" + (f"（L{it['line']}）" if it.get("line") else ""))
        if warns:
            print(f"警告 {len(warns)} 条（逐条判断/修）：")
            for it in warns:
                print(f"  [警告] {it['platform']} {it['rule']}｜{it['message']}" + (f"（L{it['line']}）" if it.get("line") else ""))
        if infos and not args.quiet_info:
            print(f"提示 {len(infos)} 条（参考）：")
            for it in infos[:12]:
                print(f"  [提示] {it['platform']} {it['rule']}｜{it['message']}" + (f"（L{it['line']}）" if it.get("line") else ""))
            if len(infos) > 12:
                print(f"  …… 另有 {len(infos) - 12} 条提示未显示（--format json 查看全部）")
        print("注: 脚本只报候选与清单；语义/事实/合规结论仍需人工复核。")

    if args.strict and (res["summary"]["error"] or res["summary"]["warn"]):
        return 1
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="copy_audit.py",
        description="改写保真审计 + 多平台分发包检查（纯标准库、离线、只读输入、不自动改写）。",
        epilog="示例: python3 copy_audit.py rewrite --source a.md --output b.md --mode rewrite；python3 copy_audit.py package --file 分发包.md --strict",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    rw = sub.add_parser("rewrite", help="比较原文与改后文本（字数比例/数字漂移/术语/重合度）")
    rw.add_argument("--source", "-s", required=True, help="原文文件（UTF-8）")
    rw.add_argument("--output", "-o", required=True, help="改后文本文件（UTF-8）")
    rw.add_argument("--mode", choices=list(MODE_RANGES.keys()), default="rewrite", help="操作类型：rewrite/expand/shrink/style，默认 rewrite")
    rw.add_argument("--target-chars", type=int, default=None, help="目标字数（用户指定“压缩到 N 字/扩到 N 字”时传）；给了就优先按目标±tolerance 检查")
    rw.add_argument("--tolerance", type=float, default=0.10, help="目标字数容差比例，默认 0.10（±10%%）")
    rw.add_argument("--keep-term", action="append", default=[], help="必须保留的术语/专名，可重复传多次")
    rw.add_argument("--format", choices=["text", "json"], default="text", help="输出格式，默认 text")
    rw.add_argument("--strict", action="store_true", help="有警告时退出码 1（默认 0）")

    pk = sub.add_parser("package", help="检查标准分发包 Markdown 的结构、平台限制、合规候选与数字漂移")
    pk.add_argument("--file", "-f", required=True, help="分发包 Markdown 文件（UTF-8）")
    pk.add_argument("--format", choices=["text", "json"], default="text", help="输出格式，默认 text")
    pk.add_argument("--strict", action="store_true", help="有 error/warn 时退出码 1（默认 0）")
    pk.add_argument("--quiet-info", action="store_true", help="text 输出不显示 info 提示")

    args = parser.parse_args(argv)
    if args.cmd == "rewrite":
        return run_rewrite(args)
    if args.cmd == "package":
        return run_package(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())

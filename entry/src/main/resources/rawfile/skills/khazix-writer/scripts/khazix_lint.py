#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""khazix_lint.py — 卡兹克长文 L1 硬规则 + L2 文风机械自检（只检查，不改写）。

用法:
  python3 khazix_lint.py article.md
  python3 khazix_lint.py article.md --format json --min-severity medium
  python3 khazix_lint.py article.md --fail-on high

检查范围:
  L1 硬规则：禁用词 / 禁用标点（冒号、破折号、双引号）/ 结构套话 / 非标题行小标题 /
             连续 bullet / 大段加粗 / 空泛工具名 / 假设性例子（需人工核实）
  L2 机械信号：口语化表达数量、短句独立成段、疑问句、情绪标点、句长节奏、连续等长句
  L3/L4（内容深度、文化升维、温度、独特性、心流）无法机械判断，必须人工按 SKILL.md 与
  references/qa-checklist.md 审阅。脚本只读文件，不修改任何内容，不访问网络。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

VERSION = "1.0.0"
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}
BT = chr(96)
CJK = "[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]"


# ---------------------------------------------------------------------------
# 规则表
# ---------------------------------------------------------------------------
# L1 禁用词：(id, 模式, 替换建议)
BANNED_WORDS = [
    ("L1-1", r"说白了", "换成「坦率的讲 / 其实就是」或直接说"),
    ("L1-1", r"意味着什么", "换成「那结果会怎样呢」或直接说结果"),
    ("L1-1", r"这意味着", "直接说结果，或换「所以」"),
    ("L1-1", r"本质上", "换成「说到底 / 其实」"),
    ("L1-1", r"换句话说", "换成「你想想看 / 也就是说」或直接重说"),
    ("L1-1", r"不可否认", "删掉，换正面陈述"),
    ("L1-1", r"综上所述", "换成具体回扣句或直接删"),
    ("L1-1", r"总的来说", "换成具体回扣句或直接删"),
    ("L1-1", r"值得注意的是", "删掉，直接说"),
    ("L1-1", r"不难发现", "删掉，直接说"),
    ("L1-1", r"让我们来看看", "删掉，直接开始"),
    ("L1-1", r"接下来让我们", "删掉，直接开始"),
    ("L1-1", r"接下来[，,]?\s*让我们", "删掉，直接开始"),
    ("L1-1", r"在当今[^。！？\n]{0,18}的(?:时代|社会|世界|背景)", "换成具体事件、场景或时间切入"),
    ("L1-1", r"随着[^。！？\n]{1,20}的(?:不断|快速|迅猛|飞速|持续)?(?:发展|进步|普及|兴起|演进)", "删掉宏大开场，从具体的事切入"),
    ("L1-1", r"近年来[，,]", "删掉套话开头，直接给事实"),
]

# 标点禁令
COLON_ZH_RE = re.compile(r"：")
COLON_ASCII_RE = re.compile(r"(?<!\d):(?!\d)(?!/)")  # URL 已 mask；排除时间 12:30
DASH_RE = re.compile(r"——|—")
DQUOTE_RE = re.compile('["\u201c\u201d]')

# 空泛工具名
VAGUE_TOOL_RE = re.compile(
    r"(?:AI|人工智能|大模型)\s*(?:工具|产品|软件|应用)|某个模型|某款模型|某个大模型|相关技术|某款产品|某些工具|某个平台|某平台|某个\s*AI|某AI|某款\s*AI"
)
# 假设性例子（需核实）
HYPOTHETICAL_RE = re.compile(
    r"(?:比如有一次|举个例子[，,]?\s*有一次|有一次我|我有个朋友|我认识一个人|我身边有个朋友|之前有个朋友|我有个同事|我身边有个人|曾经有一次)"
)
# 教科书开头（第一段）
TEXTBOOK_OPEN_RE = re.compile(
    r"^(?:在当今|随着[^。！？\n]{1,20}的(?:不断|快速|迅猛)?(?:发展|进步|普及)|近年来[，,]|在这个[^。！？\n]{0,14}的时代|今天想和大家|大家好[，,!！]|众所周知)"
)
# 情绪标点
EMOTION_PUNCT_RE = re.compile(r"。。。|？？？|= =|！！|\.\.\.|…{2,}")

# 推荐口语化表达词表（分组，按出现去重计数）
COLLOQUIAL_GROUPS = {
    "转场": [
        "坦率的讲", "坦率地说", "说真的", "我是真的觉得", "反正我觉得", "怎么说呢", "其实吧",
        "你想想看", "我跟你说", "回到", "这块需要注意", "顺着上面", "说实话", "说到这个",
        "反正", "坦白讲", "老实说", "回到这个", "再聊聊", "顺着上面的",
    ],
    "判断": [
        "我有时候觉得", "我一直觉得", "这话听着", "我自己的感受是", "我始终坚信", "我觉得挺",
        "我觉得", "我认为", "我是觉得", "我一直认为", "我真心觉得", "我个人的感受",
    ],
    "承认自嘲": [
        "我也还在摸索", "我也不确定", "踩过坑", "愚钝如我", "还没完全跑通", "还差得远",
        "还不成熟", "我自己也", "可能有些想法", "说实话我也不确定", "我也没跑通",
        "不一定对", "仅供参考", "我先说", "我承认", "说实话",
    ],
    "情绪": [
        "太爽了", "我当时就愣住了", "愣住了", "想想就觉得兴奋", "被震撼到了", "震撼", "有点懵",
        "太离谱了", "整不会了", "无语凝噎", "鬼使神差", "你敢信", "卧槽", "牛逼", "离谱",
        "太特么", "太他么", "一声叹息", "鼻子一酸", "头皮发麻", "兴奋", "哈哈哈哈",
    ],
    "拉近距离": [
        "很多朋友可能不知道", "可能有小伙伴", "你如果关注", "大家也都知道", "屏幕前的你",
        "你相信我", "你也可以回想", "你可能", "你有没有", "你有没有想过", "各位",
    ],
    "口癖": [
        "这玩意", "不是哥们", "我寻思", "有个屁", "比较骚", "特么", "尼玛", "他妈的",
        "啥的", "咋", "咋办", "挺", "贼", "巨", "真就", "就挺", "这么个事",
    ],
}


def mask_code_and_urls(text):
    """把围栏代码块、行内代码、Markdown 链接目标、裸 URL 替换成等长空白（保留偏移与行号）。"""
    out = list(text)
    lines = text.splitlines(keepends=True)
    pos = 0
    in_fence = False
    for ln in lines:
        stripped = ln.lstrip()
        if stripped.startswith("~~~") or stripped.startswith(BT * 3):
            in_fence = not in_fence
            for i in range(pos, pos + len(ln)):
                if out[i] not in "\r\n":
                    out[i] = " "
        elif in_fence:
            for i in range(pos, pos + len(ln)):
                if out[i] not in "\r\n":
                    out[i] = " "
        pos += len(ln)
    masked = "".join(out)
    masked = re.sub(r"https?://[^\s)]+", lambda m: " " * len(m.group(0)), masked)
    masked = re.sub(r"\]\([^)\n]*\)", lambda m: "]" + " " * (len(m.group(0)) - 1), masked)
    masked = re.sub(BT + "[^" + BT + "\\n]+" + BT, lambda m: " " * len(m.group(0)), masked)
    return masked


class LineIndex:
    def __init__(self, text):
        self.text = text
        self.lines = text.splitlines()
        self.starts = []
        off = 0
        for ln in text.splitlines(keepends=True):
            self.starts.append(off)
            off += len(ln)
        if not self.starts:
            self.starts = [0]

    def locate(self, pos):
        lo, hi = 0, len(self.starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1, pos - self.starts[lo] + 1

    def excerpt(self, line, width=76):
        if line < 1 or line > len(self.lines):
            return ""
        s = self.lines[line - 1].strip()
        return s if len(s) <= width else s[: width - 1] + "…"


def pstdev(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs))


def is_content_line(ln):
    s = ln.strip()
    if not s:
        return False
    if s.startswith("|"):
        return False
    if s.startswith("---"):
        return False
    if s.startswith("!["):
        return False
    return True
# ---------------------------------------------------------------------------
# 核心检查
# ---------------------------------------------------------------------------
def lint(text, title_lines=1):
    masked = mask_code_and_urls(text)
    li = LineIndex(masked)
    lines = masked.splitlines()
    hits = []
    notes = []

    def add(layer, rule, name, severity, pos, match, advice, excerpt_line=None):
        line, col = li.locate(pos) if pos is not None else (excerpt_line or 1, 1)
        m = match if match is not None else ""
        if len(m) > 64:
            m = m[:63] + "…"
        hits.append({
            "layer": layer, "rule": rule, "name": name, "severity": severity,
            "line": line, "col": col, "match": m,
            "excerpt": li.excerpt(excerpt_line or line),
            "advice": advice, "offset": pos if pos is not None else 0,
        })

    nonempty_idx = [i for i, ln in enumerate(lines) if ln.strip()]
    first_idx = nonempty_idx[0] if nonempty_idx else 0

    # ---------- 标题 / 正文起止 ----------
    heading_idx = []
    heading_re = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
    for i, ln in enumerate(lines):
        m = heading_re.match(ln)
        if m:
            heading_idx.append((i, len(m.group(1)), m.group(2)))
    allowed_titles = set()
    for i, level, title in heading_idx[:title_lines]:
        if i == first_idx or all(not lines[j].strip() for j in range(first_idx, i)):
            allowed_titles.add(i)

    def first_body_idx():
        for i in nonempty_idx:
            if i in allowed_titles:
                continue
            return i
        return first_idx

    body_start = first_body_idx()

    # ---------- L1-1 禁用词 ----------
    for rule, pat, advice in BANNED_WORDS:
        rx = re.compile(pat)
        cnt = 0
        for m in rx.finditer(masked):
            cnt += 1
            if cnt > 20:
                break
            add("L1", rule, "禁用词", "high", m.start(), m.group(0), advice)

    # 首先…其次…最后 / 首先…其次
    for m in re.finditer(r"首先[，,、：:]?[^。！？\n]{0,40}[。；;，,\n][^。！？\n]{0,80}?其次", masked):
        add("L1", "L1-1", "禁用词（首先…其次…）", "high", m.start(), "首先…其次…", "用自然的转场或逻辑连接替代；不要用首先/其次/最后搭骨架。")

    # ---------- L1-2 禁用标点 ----------
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        if ln.lstrip().startswith("|"):
            continue
        base = li.starts[i]
        # 冒号（全角 + 半角；标题也检查）
        for m in COLON_ZH_RE.finditer(ln):
            add("L1", "L1-2", "禁用标点（冒号）", "high", base + m.start(), "：", "用逗号、句号替代，或改写句子去掉冒号；引用/代码/数据原文可登记豁免。")
        for m in COLON_ASCII_RE.finditer(ln):
            if heading_re.match(ln) and re.match(r"^#{1,6}\s", ln):
                pass
            add("L1", "L1-2", "禁用标点（英文冒号）", "high", base + m.start(), ":", "英文冒号同样不用；用逗号/句号或改写。")
        # 破折号
        for m in DASH_RE.finditer(ln):
            add("L1", "L1-2", "禁用标点（破折号）", "high", base + m.start(), m.group(0), "改用逗号或句号；不要用破折号做插入语或强调。")
        # 双引号（中文弯引号 + 英文直引号）
        for m in DQUOTE_RE.finditer(ln):
            add("L1", "L1-2", "禁用标点（双引号）", "high", base + m.start(), m.group(0), "引用或强调用「」或直接不加引号；英文引用同理。")

    # ---------- L1-3 结构套话 ----------
    # 小标题（除首行标题与分条方法论豁免）
    for i, level, title in heading_idx:
        if i in allowed_titles:
            continue
        add("L1", "L1-3", "正文小标题", "high", li.starts[i], "#" * level + " " + title,
            "除分条方法论外不要小标题；改成口语化转场句（说到这个/回到 xxx 这块）；分条方法论用文中数字编号，不用 markdown 标题。")

    # bullet 列表
    bullet_re = re.compile(r"^[ \t]*(?:[-*+•]|\d+[.、)])\s+\S")
    bullet_idx = [i for i, ln in enumerate(lines) if bullet_re.match(ln)]
    if bullet_idx:
        runs = []
        cur = [bullet_idx[0]]
        for i in bullet_idx[1:]:
            if i == cur[-1] + 1:
                cur.append(i)
            else:
                runs.append(cur)
                cur = [i]
        runs.append(cur)
        for run in runs:
            if len(run) >= 4:
                add("L1", "L1-3", "连续 bullet 列表", "high", li.starts[run[0]], f"连续 {len(run)} 条 bullet",
                    "超过 3 条的 bullet 改成自然段；卡兹克靠节奏与转场推进，不靠清单。")
        if len(bullet_idx) >= 4 and not any(len(r) >= 4 for r in runs):
            add("L1", "L1-3", "bullet 过多", "high", li.starts[bullet_idx[0]], f"全文 {len(bullet_idx)} 条 bullet",
                "合并成自然段或用文中数字编号（分条方法论）；不要用 markdown 列表罗列观点。")
        elif len(bullet_idx) <= 3:
            add("L2", "L2-STRUCT", "少量 bullet 列表", "low", li.starts[bullet_idx[0]], f"bullet ×{len(bullet_idx)}",
                "确认是否为必要并列项（如步骤/参数）；观点尽量写成段落。")

    # 加粗
    bold_re = re.compile(r"\*\*([^*\n]{1,300})\*\*")
    bolds = list(bold_re.finditer(masked))
    big_bolds = [b for b in bolds if len(b.group(1)) >= 50]
    if big_bolds:
        for b in big_bolds[:8]:
            add("L1", "L1-3", "大段加粗", "high", b.start(), b.group(1)[:40],
                "加粗只留极少数关键句；超过两行/50 字的加粗一律取消。")
    if len(bolds) >= 4:
        add("L2", "L2-BOLD", "加粗偏多", "medium", bolds[0].start(), f"加粗 ×{len(bolds)}",
            "通篇加粗建议 ≤3 处；去掉装饰性加粗，让文字自己有力。")
    elif len(bolds) >= 1 and not big_bolds:
        add("L2", "L2-BOLD", "少量加粗", "low", bolds[0].start(), f"加粗 ×{len(bolds)}",
            "确认每处加粗都有必要；卡兹克极少加粗。")

    # 教科书开头
    if body_start < len(lines):
        body_ln = lines[body_start].strip()
        m = TEXTBOOK_OPEN_RE.match(body_ln)
        if m:
            add("L1", "L1-3", "教科书式开头", "high", li.starts[body_start] + (len(lines[body_start]) - len(lines[body_start].lstrip())), m.group(0),
                "删掉宏大开场；从具体、当下的事件/场景/荒诞事实/好奇心切入（故事是这样的 / 最近这两天…）。")

    # ---------- L1-4 空泛工具名 ----------
    for m in VAGUE_TOOL_RE.finditer(masked):
        sev = "high" if re.search(r"某个|某款|某平台|相关技术|某些", m.group(0)) else "medium"
        add("L1", "L1-4", "空泛工具名", sev, m.start(), m.group(0),
            "写具体产品/模型名（Claude Code、Codex、Deepseek…以真实素材为准）；「各种 AI 工具」这类泛称不作主角。")

    # ---------- L1-5 假设性例子 ----------
    for m in HYPOTHETICAL_RE.finditer(masked):
        add("L1", "L1-5", "假设性例子（需核实）", "medium", m.start(), m.group(0),
            "确认是用户真实素材；若是编的，改成真实发生的细节或明确的假设句（如果是我，我大概会…），或向用户要素材。")

    # ---------- L2 风格信号 ----------
    body_region = masked
    # 句子长度
    texts = []
    for i, ln in enumerate(lines):
        if i in allowed_titles or heading_re.match(ln) or ln.lstrip().startswith("|") or ln.lstrip().startswith("!"):
            continue
        texts.append((li.starts[i], ln))
    sents = []
    for base, ln in texts:
        for m in re.finditer(r"[^。！？!?；;\n]+[。！？!?；;]?", ln):
            raw = m.group(0)
            clean = re.sub(r"[\s#*_>~\-\[\]()【】「」“”\"'—…·|]", "", raw)
            if len(clean) >= 2:
                sents.append((base + m.start(), len(clean)))
    slens = [n for _, n in sents]
    scv = None
    avg_sl = 0.0
    if len(slens) >= 2:
        mu = sum(slens) / len(slens)
        avg_sl = mu
        if mu > 0:
            scv = pstdev(slens) / mu
    if len(slens) >= 10 and scv is not None:
        if scv < 0.18:
            add("L2", "L2-RHYTHM", "句长高度均匀", "medium", sents[0][0], f"句长变异系数 {scv:.2f}",
                "插入 3–8 字短句，拆长句、合并碎句，让节奏有起伏；读出声检查。")
        elif scv < 0.25:
            add("L2", "L2-RHYTHM", "句长变化不足", "medium", sents[0][0], f"句长变异系数 {scv:.2f}",
                "长短句交错：短句落地，然后放一个愿意把话说完的长句。")
    # 连续 3 句以上长度相近
    runs = []
    if len(sents) >= 3:
        run_start = 0
        for k in range(1, len(sents)):
            prev = sents[k - 1][1]
            cur = sents[k][1]
            if prev > 0 and abs(cur - prev) / prev <= 0.18:
                continue
            if k - run_start >= 3:
                runs.append((run_start, k))
            run_start = k
        if len(sents) - run_start >= 3:
            runs.append((run_start, len(sents)))
    if runs:
        add("L2", "L2-RHYTHM", "连续等长句", "medium", sents[runs[0][0]][0], f"{len(runs)} 处连续 ≥3 句长度相近",
            "在连续等长句中间打断：拆出一句 3–8 字的短句，或把其中一句改成反问/独立成段。")

    # 段落与短句独立成段
    paras = []
    cur = []
    for i, ln in enumerate(lines):
        if not ln.strip():
            if cur:
                paras.append(cur)
                cur = []
        else:
            cur.append(i)
    if cur:
        paras.append(cur)

    def clean_len(s):
        return len(re.sub(r"[\s#*_>~\-\[\]()【】「」“”\"'-—…·|]", "", s))

    short_paras = []
    paragraph_count = 0
    for p in paras:
        if any(i in allowed_titles for i in p):
            continue
        if all(heading_re.match(lines[i]) or lines[i].lstrip().startswith("|") or lines[i].lstrip().startswith("!") for i in p):
            continue
        if any(bullet_re.match(lines[i]) for i in p):
            continue
        text_p = "".join(lines[i].strip() for i in p)
        n = clean_len(text_p)
        if n < 4:
            continue
        paragraph_count += 1
        if n <= 14 and len(p) <= 2:
            short_paras.append((li.starts[p[0]], text_p[:16]))

    chars = len(re.sub(r"\s+", "", masked))
    if chars >= 2500 and len(short_paras) < 3:
        add("L2", "L2-BREAK", "短句独立成段不足", "medium", sents[0][0] if sents else 0, f"{len(short_paras)} 处（长文建议 ≥3）",
            "在情绪高点/转折点用 3–8 字短句独立成段制造停顿；同时减少每段 3–4 句的整齐段长。")
    elif chars >= 1000 and len(short_paras) < 1:
        add("L2", "L2-BREAK", "缺少句式断裂", "low", sents[0][0] if sents else 0, "0 处短句独立成段",
            "至少放一两处极短句独立成段（如「还真挺离谱。」），制造停顿重量。")

    # 疑问句
    q_count = len(re.findall(r"[？?]", masked))
    if q_count == 0 and chars >= 1000:
        add("L2", "L2-QUESTION", "没有疑问句", "medium", 0, "疑问句 ×0",
            "用一两个真问题做节奏的刹车和转向（为啥…呢？/听着很难理解对吧？），注意别每段都问。")
    elif q_count == 0:
        add("L2", "L2-QUESTION", "没有疑问句", "low", 0, "疑问句 ×0", "可考虑用一个真问题做转折或设问。")

    # 情绪标点
    emo = list(EMOTION_PUNCT_RE.finditer(masked))
    if not emo:
        add("L2", "L2-EMOTION", "缺少情绪标点", "medium", 0, "情绪标点 ×0",
            "至少在真实情绪节点用一次「。。。」或「？？？」或「= =」；不要每段都加。")
    elif len(emo) > 15:
        add("L2", "L2-EMOTION", "情绪标点偏多", "low", emo[0].start(), f"情绪标点 ×{len(emo)}",
            "情绪标点是调料；检查是否每段都在用，保留真正有情绪的重音。")

    # 口语化表达
    by_group = {}
    all_matched = {}
    for group, phrases in COLLOQUIAL_GROUPS.items():
        alt = "|".join(re.escape(p) for p in sorted(phrases, key=len, reverse=True))
        rx = re.compile(alt)
        found = []
        for m in rx.finditer(masked):
            w = m.group(0)
            if w not in found:
                found.append(w)
            all_matched.setdefault(w, {"group": group, "offset": m.start()})
        by_group[group] = found
    colloquial_total = len(all_matched)
    if chars >= 1000 and colloquial_total < 8:
        first_off = next((v["offset"] for v in all_matched.values()), 0)
        add("L2", "L2-COLLOQ", "口语化表达偏少", "medium", first_off, f"{colloquial_total} 个不同表达（目标 8–10）",
            "自然加入转场/判断/自嘲/情绪/拉近距离的口语表达；别硬塞，先看哪段的语气最像报告。")
    if not by_group.get("承认自嘲"):
        add("L2", "L2-COLLOQ", "缺少自嘲或承认不足", "medium", 0, "承认自嘲类 ×0",
            "至少一处真实的自嘲/承认不确定/承认还没跑通（如「我也不确定」「我也还在摸索」）。")
    if not by_group.get("情绪"):
        add("L2", "L2-COLLOQ", "缺少情绪表达", "low", 0, "情绪类 ×0",
            "在真实情绪节点用体感记忆或直白情绪词（「我当时就愣住了」「太离谱了」），不要知识性描述。")
    if not by_group.get("拉近距离"):
        add("L2", "L2-COLLOQ", "缺少读者直呼/拉近距离", "low", 0, "拉近距离类 ×0",
            "关键节点可直接对读者说话（「屏幕前的你」「你想想看」），不必通篇用。")

    # 排序 / 汇总
    hits.sort(key=lambda h: (h["line"], h["col"], -SEVERITY_ORDER[h["severity"]], h["rule"]))
    l1 = [h for h in hits if h["layer"] == "L1"]
    l2 = [h for h in hits if h["layer"] == "L2"]
    summary = {"high": 0, "medium": 0, "low": 0}
    for h in hits:
        summary[h["severity"]] += 1
    stats = {
        "chars_nonspace": chars,
        "paragraphs": paragraph_count,
        "sentences": len(sents),
        "avg_sentence_len": round(avg_sl, 1),
        "sentence_len_cv": round(scv, 3) if scv is not None else None,
        "short_standalone_paragraphs": len(short_paras),
        "question_marks": q_count,
        "emotion_punct": len(emo),
        "headings": len(heading_idx),
        "bullets": len(bullet_idx),
        "bold_spans": len(bolds),
        "dash_count": len(DASH_RE.findall(masked)),
        "colon_count": len(COLON_ZH_RE.findall(masked)) + len(COLON_ASCII_RE.findall(masked)),
        "double_quotes": len(DQUOTE_RE.findall(masked)),
        "colloquial_distinct": colloquial_total,
    }
    result = {
        "tool": "khazix_lint.py",
        "version": VERSION,
        "l1": {"pass": not any(h["severity"] == "high" for h in l1),
               "hard_fail": sum(1 for h in l1 if h["severity"] == "high"),
               "review": sum(1 for h in l1 if h["severity"] == "medium")},
        "l2": {"pass": not any(h["severity"] in ("high", "medium") for h in l2),
               "warnings": sum(1 for h in l2 if h["severity"] in ("high", "medium")),
               "info": sum(1 for h in l2 if h["severity"] == "low")},
        "summary": summary,
        "stats": stats,
        "colloquial": {"total_distinct": colloquial_total, "target": "8-10", "by_group": by_group},
        "hits": [{k: v for k, v in h.items() if k != "offset"} for h in hits],
        "notes": [
            "脚本只做 L1/L2 机械检查，不能判断温度感、独特性、心流、文化升维是否自然、例证是否真实——L3/L4 必须人工按 qa-checklist.md 审阅。",
            "引用/代码/数据原文中的标点与禁用词可登记豁免；其余命中必须修复。",
            "忽略代码块、行内代码、URL 与 Markdown 链接目标；不修改输入文件。",
        ],
    }
    return result


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------
def hit_line(h):
    return f"[{SEVERITY_LABEL[h['severity']]}] L{h['line']}:{h['col']} {h['rule']} {h['name']}｜命中「{h['match']}」"


def render_text(res, src, min_sev, max_hits, show_stats=True):
    out = []
    out.append(f"卡兹克文风自检（只报问题，不改写）｜{src}")
    l1, l2 = res["l1"], res["l2"]
    mark1 = "✅ 通过" if l1["pass"] else f"❌ {l1['hard_fail']} 处硬伤需修"
    extra1 = f"（另有 {l1['review']} 处需人工核实/豁免）" if l1["review"] else ""
    mark2 = "✅ 通过" if l2["pass"] else f"⚠️ {l2['warnings']} 项待处理"
    extra2 = f"（另有 {l2['info']} 条低优先提示）" if l2["info"] else ""
    out.append(f"L1 硬规则: {mark1}{extra1}")
    out.append(f"L2 风格信号: {mark2}{extra2}")
    st = res["stats"]
    if show_stats:
        cv = "—" if st["sentence_len_cv"] is None else f"{st['sentence_len_cv']:.2f}"
        out.append(
            "统计: 字数 {chars}｜段 {paras}｜句 {sents}｜平均句长 {avg}（变异 {cv}）｜短句独立成段 {sp}｜疑问句 {q}｜情绪标点 {e}｜"
            "口语表达 {coll} 个不同表达（目标 8–10）｜标题 {hd}｜bullet {bl}｜加粗 {bd}｜破折号 {dash}｜冒号 {colon}｜双引号 {dq}".format(
                chars=st["chars_nonspace"], paras=st["paragraphs"], sents=st["sentences"], avg=st["avg_sentence_len"], cv=cv,
                sp=st["short_standalone_paragraphs"], q=st["question_marks"], e=st["emotion_punct"],
                coll=st["colloquial_distinct"], hd=st["headings"], bl=st["bullets"], bd=st["bold_spans"],
                dash=st["dash_count"], colon=st["colon_count"], dq=st["double_quotes"],
            )
        )
        by = res["colloquial"]["by_group"]
        out.append("口语化命中: " + "｜".join(f"{g} {len(v)}" for g, v in by.items()))
    out.append("")
    shown = 0
    target_total = sum(1 for h in res["hits"] if SEVERITY_ORDER[h["severity"]] >= SEVERITY_ORDER[min_sev])
    for h in res["hits"]:
        if SEVERITY_ORDER[h["severity"]] < SEVERITY_ORDER[min_sev]:
            continue
        if shown >= max_hits:
            break
        shown += 1
        out.append(hit_line(h))
        if h["excerpt"]:
            out.append(f"      原文: {h['excerpt']}")
        out.append(f"      建议: {h['advice']}")
    if shown == 0:
        out.append("机械项没有待处理命中。L3 内容深度 / L4 活人感仍需人工通读检查。")
    elif shown < target_total:
        out.append(f"…… 还有更多命中未显示（--max-hits 当前 {max_hits}）；可调整参数或用 --format json 查看全部。")
    out.append("")
    out.extend("注: " + n for n in res["notes"])
    return "\n".join(out)


def render_markdown(res, src, min_sev, max_hits, show_stats=True):
    l1, l2 = res["l1"], res["l2"]
    out = [f"# 卡兹克文风自检报告｜{src}", ""]
    out.append(f"- L1 硬规则：{'✅ 通过' if l1['pass'] else '❌ ' + str(l1['hard_fail']) + ' 处硬伤'}（需人工核实/豁免 {l1['review']} 处）")
    out.append(f"- L2 风格信号：{'✅ 通过' if l2['pass'] else '⚠️ ' + str(l2['warnings']) + ' 项待处理'}（低优先提示 {l2['info']} 条）")
    st = res["stats"]
    if show_stats:
        out.append(f"- 统计：字数 {st['chars_nonspace']}｜段 {st['paragraphs']}｜句 {st['sentences']}｜平均句长 {st['avg_sentence_len']}（变异 {st['sentence_len_cv']}）｜短句独立成段 {st['short_standalone_paragraphs']}｜疑问句 {st['question_marks']}｜情绪标点 {st['emotion_punct']}｜口语表达 {st['colloquial_distinct']} 个｜标题 {st['headings']}｜bullet {st['bullets']}｜加粗 {st['bold_spans']}")
    out += ["", "| 位置 | 严重度 | 规则 | 命中 | 建议 |", "| --- | --- | --- | --- | --- |"]
    shown = 0
    for h in res["hits"]:
        if SEVERITY_ORDER[h["severity"]] < SEVERITY_ORDER[min_sev]:
            continue
        if shown >= max_hits:
            break
        shown += 1
        m = h["match"].replace("|", "\\|")
        a = h["advice"].replace("|", "\\|")
        out.append(f"| L{h['line']}:{h['col']} | {SEVERITY_LABEL[h['severity']]} | {h['rule']} {h['name']} | {m} | {a} |")
    if shown == 0:
        out.append("| — | — | — | 机械项无待处理命中 | L3/L4 仍需人工通读 |")
    out += ["", "> " + " ".join(res["notes"])]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="khazix_lint.py",
        description="卡兹克长文 L1 硬规则 + L2 文风机械自检：只报告位置与建议，不自动改写、不修改输入。",
        epilog="示例: python3 khazix_lint.py article.md --min-severity medium --format text",
    )
    parser.add_argument("file", nargs="?", default="-", help="待检查文章（UTF-8 Markdown/纯文本）；'-' 从 stdin 读取")
    parser.add_argument("--format", choices=["text", "json", "markdown"], default="text", help="输出格式，默认 text")
    parser.add_argument("--min-severity", choices=["low", "medium", "high"], default="low", help="只显示不低于该严重度的命中，默认 low")
    parser.add_argument("--max-hits", type=int, default=80, help="最多显示的命中数，默认 80")
    parser.add_argument("--fail-on", choices=["none", "high", "medium"], default="none", help="有命中达到该严重度时退出码 1；默认 none")
    parser.add_argument("--title-lines", type=int, default=1, help="允许开头作为文章标题的 markdown 标题行数，默认 1")
    parser.add_argument("--no-stats", action="store_true", help="不输出统计")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    args = parser.parse_args(argv)

    if args.file == "-":
        text = sys.stdin.read()
        src = "<stdin>"
    else:
        p = Path(args.file)
        if not p.is_file():
            print(f"错误：找不到文件：{args.file}", file=sys.stderr)
            return 2
        try:
            text = p.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            print(f"错误：{args.file} 不是 UTF-8 文本（{exc}）。请先转 UTF-8。", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"错误：无法读取 {args.file}：{exc}", file=sys.stderr)
            return 2
        src = args.file

    if not text.strip():
        print("错误：输入为空，没有可检查的文章。", file=sys.stderr)
        return 2
    if args.max_hits < 1:
        print("错误：--max-hits 必须 ≥ 1。", file=sys.stderr)
        return 2

    res = lint(text, title_lines=max(0, args.title_lines))
    filtered = [h for h in res["hits"] if SEVERITY_ORDER[h["severity"]] >= SEVERITY_ORDER[args.min_severity]]
    payload = dict(res)
    payload["filtered_total"] = len(filtered)
    payload["hits"] = filtered[: args.max_hits]
    payload["truncated"] = len(filtered) > args.max_hits

    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif args.format == "markdown":
        print(render_markdown(payload, src, args.min_severity, args.max_hits, show_stats=not args.no_stats))
    else:
        print(render_text(payload, src, args.min_severity, args.max_hits, show_stats=not args.no_stats))

    if args.fail_on != "none":
        threshold = SEVERITY_ORDER[args.fail_on]
        if any(SEVERITY_ORDER[h["severity"]] >= threshold for h in res["hits"]):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

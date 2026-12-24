#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_trace_scan.py — 中英文 AI 写作痕迹候选扫描器（只定位，不自动改写）。

用法:
  python3 ai_trace_scan.py draft.md
  python3 ai_trace_scan.py draft.md --format json --min-severity medium
  python3 ai_trace_scan.py draft.md --fail-on high        # 有 high 命中时退出码 1
  cat draft.md | python3 ai_trace_scan.py - --lang zh

设计原则:
  * 纯标准库、离线、不修改输入文件、不访问网络。
  * 只报告“值得回看的位置”（行/列/片段/模式/严重度/建议方向）；命中是候选，不是判决。
  * 表层的词表、标点、句式、密度、句长/段长分布可以机械定位；语义空泛、论证单薄、
    结构模板化、虚假体验仍需按 SKILL.md 人工判断。脚本不会替你做决定。
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "1.0.0"
SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}
CJK_RANGE = "[\u4e00-\u9fff]"
BT = chr(96)


@dataclass(frozen=True)
class Pattern:
    pid: str
    name: str
    severity: str
    category: str
    langs: tuple
    regex: str
    advice: str
    max_hits: int = 12


@dataclass
class Hit:
    line: int
    col: int
    pid: str
    name: str
    severity: str
    category: str
    match: str
    excerpt: str
    advice: str
    offset: int = field(default=0, compare=False, repr=False)


# ---------------------------------------------------------------------------
# 模式库：中文
# ---------------------------------------------------------------------------
ZH_PATTERNS = [
    Pattern("ZH-C1", "意义膨胀", "high", "content", ("zh",),
            r"(?:标志着|见证了|彰显了|彰显出|折射出|凸显了|具有(?:重要|深远|里程碑)(?:的)?意义|具有里程碑意义|奠定了(?:坚实|重要)?(?:的)?基础|注入(?:了)?(?:新|强劲|源源不断的?)?(?:活力|动能|动力)|开启(?:了)?(?:新|崭新)(?:的)?(?:篇章|征程|时代)|写下(?:了)?浓墨重彩|生动注脚|不可磨灭(?:的)?印记|里程碑式|划时代|关键转折点|反映了更广泛的|是[^。！？\n]{0,10}(?:的)?(?:生动)?(?:见证|缩影|写照))",
            "删除意义膨胀，只留谁在何时做了什么、结果是什么；不要换成另一种夸法。"),
    Pattern("ZH-C2", "知名度/权威背书", "medium", "content", ("zh",),
            r"(?:被(?:多家|各大|众多)?(?:媒体|主流媒体|权威媒体)(?:广泛)?报道|在业内享有(?:盛誉|很高的?声誉)|获得(?:业界|用户|市场)(?:的)?(?:一致)?好评|深受(?:用户|消费者|客户)(?:的)?(?:喜爱|青睐)|与多家(?:头部|知名|世界500强)企业(?:达成|建立)(?:合作|战略合作)|活跃(?:于|在)各大社交平台)",
            "用具体媒体/年份/观点或实际结果替代笼统背书；没有来源就删。"),
    Pattern("ZH-C3", "句尾肤浅分析（彰显/体现/象征…）", "high", "content", ("zh",),
            r"[，,]\s*(?:彰显了?|凸显了?|体现了?|折射出?|象征着?|诠释了?|谱写了?|书写了?)[^。！？\n]{0,30}",
            "删掉句尾意义尾巴；若因果重要，拆成独立句写清机制或证据。"),
    Pattern("ZH-C3b", "句尾“为…提供/注入/确保”尾巴", "medium", "content", ("zh",),
            r"[，,]\s*(?:为[^，。！？\n]{1,18}(?:提供|注入|带来|奠定|搭建|创造)(?:了|出)?[^。！？\n]{1,25}|确保[^。！？\n]{1,20}|助力[^。！？\n]{1,20}|赋能[^。！？\n]{1,20})",
            "删掉套话尾巴；把真实结果（数字、变化、谁受益）写出来。"),
    Pattern("ZH-C4", "宣传/广告式语言", "medium", "content", ("zh",),
            r"(?:令人叹为观止|叹为观止|震撼人心|充满活力|文化底蕴(?:深厚|浓厚)?|瑰宝|熠熠生辉|璀璨|独特魅力|耳目一新|完美融合|无缝(?:衔接|体验|对接|融合)?|极致(?:体验|追求)?|匠心(?:打造|独运)|颠覆想象|一站式(?:解决|服务)|全方位(?:覆盖|提升)|无与伦比|堪称一绝|美轮美奂|流连忘返|不可错过|震撼来袭|燃爆|封神)",
            "换成可观察的事实、数字、对比或具体场景；不能核实的评价删掉。"),
    Pattern("ZH-T1", "翻译腔（英文句法直译）", "medium", "translationese", ("zh",),
            r"(?:这是一个[^。！？\n]{0,18}的(?:旅程|时代|故事|机会|时刻)|在[^。！？\n]{1,12}的道路上|为我们提供了[^。！？\n]{0,14}(?:机会|窗口|平台)|从[^。！？\n]{1,8}的角度来看|真正令人兴奋的是|无法夸大|让我们(?:一起)?深入(?:了解|探讨))",
            "英文句法直译：还原中文动词与主语，直接说事；对照 references/patterns-zh.md 第 3.3 节。"),
    Pattern("ZH-C5", "模糊归因 / 据说体", "medium", "content", ("zh",),
            r"(?:专家(?:认为|表示|指出|建议)|业内人士(?:指出|认为|表示)|行业(?:报告|数据)(?:显示|表明)|研究(?:表明|显示|发现)|(?:权威)?数据(?:显示|表明)|有分析(?:指出|认为)|不少人(?:认为|表示)|很多人都(?:说|认为)|网友(?:纷纷表示|直呼)|大家都知道|众所周知|据说|相关人士(?:透露|表示)|分析人士(?:指出|认为))",
            "补具名来源（机构+年份+报告/论文名）；找不到就改成作者经验或事实陈述，或降级为待确认。"),
    Pattern("ZH-C6", "公式化“挑战与展望”", "high", "content", ("zh",),
            r"(?:尽管(?:面临|存在|有着)?[^。！？\n]{0,16}挑战[^。！？\n]{0,30}(?:但|然而|不过)|尽管有这些挑战|挑战与机遇并存|机遇与挑战并存|未来展望|展望未来|在肯定(?:成绩|成效)的同时|困难与希望同在)",
            "删掉“先列困难再强行乐观”；具体说谁遇到什么限制、代价、条件。"),
    Pattern("ZH-C7", "通用积极结尾", "high", "content", ("zh",),
            r"(?:未来(?:可期|值得期待|一片光明|充满希望)|前景(?:广阔|光明|可期)|让我们(?:一起|共同|携手)[^。！？\n]{0,20}|相信在不久的将来|迈向(?:新|更高|更加)[^。！？\n]{0,10}(?:台阶|阶段|高度)|开启(?:新|崭新)(?:的)?(?:篇章|征程|时代)|大有可为|未来已来|共同书写[^。！？\n]{0,20}|续写[^。！？\n]{0,16}新篇章|一起向未来|拭目以待)",
            "用具体下一步、时间点、条件或回扣开头场景收尾；删掉无信息量的正能量。"),
    Pattern("ZH-L1", "AI 高频词/商务黑话", "low", "language", ("zh",),
            r"(?:此外|至关重要|深入探讨|深入剖析|深入洞察|赋能|助力|抓手|闭环|生态闭环|生态位|链路|深耕|破局|跃迁|新范式|底层逻辑|价值锚点|持续发力|精准发力|全面赋能|深度赋能|有机结合|深度融合|广泛关注|高度重视|战略高度|顶层设计|长效机制|全方位|多维度|深层次|颠覆性|革命性|前所未有|史无前例|极大(?:提升|增强|改善|提高)|显著(?:提升|增强|改善|提高)|有效地(?:提升|解决|促进)|进一步(?:提升|加强|推动))",
            "换普通词或删；成簇出现时整段重写，不要只做同义词替换。"),
    Pattern("ZH-L2", "系动词回避 / 比喻式判断", "medium", "language", ("zh",),
            r"(?:作为[^，。！？\n]{0,12}(?:的)?(?:象征|标志|代表|平台|窗口|桥梁|载体|纽带|缩影|注脚)|充当(?:着)?[^，。！？\n]{0,8}(?:角色|作用)|扮演(?:着)?[^，。！？\n]{0,8}(?:角色|作用)|堪称[^，。！？\n]{0,10}(?:典范|标杆|样板)|无疑是[^，。！？\n]{0,10}(?:最|一|典范|标杆))",
            "用“是/有/做”直接说；删掉比喻外壳。"),
    Pattern("ZH-L3", "否定式排比（不是…而是…）", "high", "language", ("zh",),
            r"(?:(?:不是|并非|不只是|不仅仅是|不仅是|不单是|不仅仅)[^。！？\n]{1,30}(?:而是|更是)[^。！？\n]{0,30}|与其说[^。！？\n]{1,20}不如说[^。！？\n]{0,30})",
            "直接陈述正面判断；确有对照信息时最多保留一次并写清差别。"),
    Pattern("ZH-L3c", "口语对举（不是A，是B）", "low", "language", ("zh",),
            r"(?:不是|并非)[^。！？\n]{1,20}[，,]是[^。！？\n]{1,20}",
            "弱信号：口语里常用，单独一次不必改；成簇出现或出现在正式文体时，改为直接陈述。"),
    Pattern("ZH-L3b", "递进排比（不仅…而且/更…）", "medium", "language", ("zh",),
            r"(?:不仅|不光|不只)[^。！？\n]{1,20}(?:而且|更是|更|还)[^。！？\n]{0,25}",
            "拆排比；只保留真正需要的递进。"),
    Pattern("ZH-L4", "三段式/多项排比", "medium", "language", ("zh",),
            r"(?:既[^。！？\n]{1,15}又[^。！？\n]{1,15}还[^。！？\n]{0,15}|一是[^。！？\n]{1,25}[；;，,]\s*二是[^。！？\n]{1,25}[；;，,]\s*三是|首先[^。！？\n]{1,30}[；;，,。]\s*其次[^。！？\n]{1,30}[；;，,。]\s*(?:最后|再次|最终))",
            "保留真实项数；两项就两项，四项就四项；拆成轻重不同的句子。"),
    Pattern("ZH-L6", "虚假范围（从…到…，从…到…）", "medium", "language", ("zh",),
            r"(?:从[^，。！？\n]{1,14}到[^，。！？\n]{1,14}[，,]\s*从[^，。！？\n]{1,14}到[^，。！？\n]{1,14}|无论是?[^，。！？\n]{1,15}还是[^，。！？\n]{1,15}[，,]\s*(?:都|均))",
            "直接列具体项；删掉不构成真实谱系的“从 X 到 Y”。"),
    Pattern("ZH-L7", "过度限定", "medium", "language", ("zh",),
            r"(?:可能(?:会)?(?:或许|也许|大概)|或许(?:可能|会)|也许(?:可能|会)|在某种程度上(?:可能|或许|也许)|在一定程度上(?:可能|或许|也许)|有可能(?:会)?(?:可以)?|似乎(?:可能|好像)|大概(?:可能|或许)|倾向于认为|大致可以说)",
            "只留一层确定度；必要限定（医疗/法律/金融/风险）保留一个，不要删成绝对句。"),
    Pattern("ZH-L8", "填充短语 / 套话衔接", "medium", "language", ("zh",),
            r"(?:为了实现这一目标|由于[^。！？\n]{1,15}的事实|在这个时间(?:点|节点)|在[^。！？\n]{1,15}的背景下|众所周知|不难发现|由此可见|毋庸置疑|显而易见|不可否认|值得注意的是|需要(?:注意|指出)的是|在很大程度上|从某种意义上(?:说|讲)|换句话说|换言之|总而言之|综上所述|总的来说|简而言之|归根结底|一言以蔽之|让我们(?:一起)?(?:来)?(?:看看|探讨|了解|回顾|走进)|接下来(?:让我们|我们|我将)|下面(?:让我们|我来|我们)|以下是[^。！？\n]{0,10}|有以下(?:几个|几点|方面)|首先[，,、：:]|其次[，,、：:]|最后[，,、：:]|一方面[，,]|另一方面[，,])",
            "删掉或换最短等价表达；用真实的逻辑词（但/所以/麻烦的是/更关键的是）。先分清“填充衔接”与“必要限定”。"),
    Pattern("ZH-OPEN", "宏大/时代开场", "medium", "content", ("zh",),
            r"(?:在(?:当今|如今|当前|这个|这样一个)[^。！？\n]{0,18}(?:时代|社会|世界|背景|大环境|浪潮)|随着[^。！？\n]{1,20}的(?:不断|快速|迅猛|飞速|持续)?(?:发展|进步|变化|普及|兴起|深入|演进)|近年来[，,]|在[^。！？\n]{1,12}的今天)",
            "如果出现在开头：删掉，直接从具体事件/场景/冲突/反常识事实切入。"),
    Pattern("ZH-S3", "内联标题垂直列表", "medium", "structure", ("any",),
            r"^[ \t]*(?:[-*+•]|\d+[.、)])\s*\*\*[^*\n]{2,24}\*\*\s*[：:][^\n]*",
            "合并为自然段；确实并列时改成短句，或小标题+段落。"),
    Pattern("ZH-S8", "中文正文夹英文直引号", "low", "style", ("zh",),
            r'"[^"\n]{1,40}' + CJK_RANGE + r'[^"\n]{0,40}"',
            "中文正文建议用全角引号“”；英文引用保持英文引号。弱信号，视排版语境处理。"),
]
# ---------------------------------------------------------------------------
# 模式库：英文
# ---------------------------------------------------------------------------
EN_PATTERNS = [
    Pattern("EN-C1", "意义膨胀 / 宏大叙事", "high", "content", ("en",),
            r"\b(?:is a testament(?: to)?|a testament to|pivotal (?:moment|role|juncture)|key turning point|evolving landscape|indelible (?:mark|impression)|deeply rooted in|underscores? (?:its|the) (?:importance|significance|role)|highlights? (?:its|the) (?:importance|significance|role)|reflects? (?:a )?broader|symbolizing (?:its|the) (?:ongoing|enduring)|setting the stage for|contributes? to the broader|in the annals of|marks? a (?:pivotal|significant|historic) (?:moment|milestone)|stands? as a (?:testament|reminder|symbol)|serves? as a (?:testament|reminder|symbol))\b",
            "Cut the significance claim; state who did what, when, and what changed."),
    Pattern("EN-C2", "知名度/权威背书", "medium", "content", ("en",),
            r"\b(?:independent coverage|active social media presence|has been (?:featured|cited|covered) in|written by a leading expert|widely cited|acclaimed by|recognized by (?:leading|industry) (?:experts|publications|organizations)|a leading voice in)\b",
            "Replace prestige listing with a specific source, year and claim; or delete."),
    Pattern("EN-C3", "句尾 -ing 肤浅分析", "high", "content", ("en",),
            r",\s*(?:highlighting|underscoring|emphasizing|ensuring|reflecting|symbolizing|showcasing|contributing to|cultivating|fostering|encompassing|allowing|enabling|demonstrating|illustrating|reinforcing|signaling|paving the way for)\b[^.\n]{0,80}",
            "Delete the participle tail; if the causal link matters, make it a separate sentence with evidence."),
    Pattern("EN-C4", "宣传/广告式语言", "medium", "content", ("en",),
            r"\b(?:boasts?|breathtaking|stunning|must-visit|nestled (?:in|within)|in the heart of|groundbreaking|renowned|world-class|unparalleled|seamless(?:ly)?|cutting-edge|state-of-the-art|vibrant|natural beauty|commitment to excellence|game-chang(?:er|ing)|revolutionary|unlock(?:s|ing)? (?:the )?(?:potential|power)|elevate (?:your|the) experience|transformative|awe-inspiring|picturesque|iconic)\b",
            "Swap evaluation for observable facts, numbers, comparisons, or a concrete scene."),
    Pattern("EN-C5", "模糊归因", "medium", "content", ("en",),
            r"\b(?:[Ee]xperts (?:believe|argue|say|suggest|agree|warn)|[Ii]ndustry reports? (?:show|suggest|indicate)|[Oo]bservers have (?:cited|noted)|[Ss]ome critics argue|[Ss]everal (?:sources|publications|studies) (?:suggest|show|indicate)|[Ss]tudies show|[Rr]esearch (?:shows|suggests|indicates)|[Ii]t is widely (?:believed|known|recognized)|[Mm]any (?:people|experts) (?:say|believe)|according to sources|analysts say)\b",
            "Name the source (institution + year + report/paper); otherwise attribute to the author or state it as fact, or mark to verify."),
    Pattern("EN-C6", "公式化“挑战与展望”", "high", "content", ("en",),
            r"\b(?:[Dd]espite (?:its|these|the|ongoing|current) [^.\n]{0,40}challenges|despite these challenges|Future Outlook|Challenges and Legacy|continues? to thrive|Looking ahead,|while challenges remain|challenges and opportunities coexist)\b",
            "Replace the pivot with specifics: who bears what cost, what limit applies, what the condition is."),
    Pattern("EN-C7", "通用积极结尾", "high", "content", ("en",),
            r"\b(?:future looks bright|exciting times lie ahead|journey toward excellence|major step in the right direction|represents? a new chapter|poised for (?:success|growth)|well-positioned to|bright future|paving the way for a better tomorrow|only time will tell)\b",
            "End with a concrete next step, date, condition, or a plain judgment; cut the uplift."),
    Pattern("EN-L1", "AI 高频词 / 黑话", "low", "language", ("en",),
            r"\b(?:Additionally|Moreover|Furthermore|delve(?:s|d)?|crucial(?:ly)?|pivotal|showcase(?:s|d|ing)?|tapestry|testament|underscor(?:e|es|ed|ing)|vibrant|foster(?:s|ed|ing)?|garner(?:s|ed|ing)?|interplay|intricate|holistic|meticulous(?:ly)?|multifaceted|paradigm|synergy|leverag(?:e|es|ed|ing)|realm|unlock(?:s|ing|ed)?|elevate(?:s|d|ing)?|seamless(?:ly)?|transformative|game-chang(?:er|ing)|cutting-edge|state-of-the-art|world-class|unparalleled)\b",
            "Swap for a plain word or delete. Single hits are weak signals; clusters are the real tell."),
    Pattern("EN-L2", "系动词回避 / 花式动词", "low", "language", ("en",),
            r"\b(?:serves? as|stands? as|functions? as|acts? as|marks? a (?:shift|milestone|turning)|represents? a (?:shift|new|major)|boasts?|features? (?:a|an|four|three|two) )\b",
            "Use is/are/has or a concrete verb; delete the ornament."),
    Pattern("EN-L3", "否定式排比", "high", "language", ("en",),
            r"\b(?:not (?:just|only|merely|simply) [^.\n]{1,45}? but(?: also)?|it'?s not (?:just )?about [^.\n]{1,45}?[,;]\s*it'?s|it is not (?:just )?about [^.\n]{1,45}?[,;]\s*it is)\b",
            "State the positive claim directly; keep at most one genuine contrast."),
    Pattern("EN-L6", "虚假范围（from X to Y）", "medium", "language", ("en",),
            r"\bfrom [^.\n]{1,45} to [^.\n]{1,45},\s*from [^.\n]{1,45} to [^.\n]{1,45}\b",
            "List the specific items instead of a sweeping range."),
    Pattern("EN-L7", "过度限定", "medium", "language", ("en",),
            r"\b(?:could potentially|might possibly|may perhaps|it (?:could|can) be argued that|to some extent|it seems that [^.\n]{0,30} may|somewhat [^.\n]{0,20} possibly|it is possible that [^.\n]{0,30} might)\b",
            "Keep one qualifier where the evidence warrants; drop stacked hedges."),
    Pattern("EN-L8", "填充短语 / 套话衔接", "medium", "language", ("en",),
            r"\b(?:in order to (?:achieve|do|make|address|ensure|help|improve)|due to the fact that|at this point in time|in the event that|has the ability to|it is important to note|it is worth noting|in today'?s [^.\n]{0,25}(?:world|era|landscape|digital age)|with the (?:rapid )?(?:development|advancement|rise|growth) of|let'?s (?:take a look|delve|explore|dive)|in conclusion|to sum up|at the end of the day|when it comes to|a wide range of|plays? a (?:crucial|vital|key|pivotal) role|the fact of the matter is|needless to say|first and foremost|last but not least)\b",
            "Delete or use the shortest equivalent; prefer real logical connectors."),
    Pattern("EN-OPEN", "宏大/时代开场", "medium", "content", ("en",),
            r"\b(?:In today'?s [^.\n]{0,30}(?:world|era|landscape|age)|In the (?:modern|digital|fast-paced|ever-changing) [^.\n]{0,25}(?:era|world|age)|Since the dawn of|Throughout history|In recent years,|As technology continues to (?:evolve|advance|shape))\b",
            "If this is the opening: cut it and start with a concrete event, scene, conflict or counter-intuitive fact."),
    Pattern("EN-A1", "聊天机器人交流痕迹", "high", "communication", ("en",),
            r"\b(?:I hope this helps|Of course!|Certainly!|You'?re absolutely right|Would you like(?: me to)?|Let me know if you(?:'d| would) like|Here(?:'s| is) an overview|Feel free to (?:ask|reach out)|Happy to help|I'?d be happy to)\b",
            "Delete the chat framing; start and end like the published piece."),
    Pattern("EN-A2", "知识截止免责 / AI 自称", "high", "communication", ("en",),
            r"\b(?:as of my last (?:training|knowledge)|up to my last training update|based on (?:the )?available information|I (?:cannot|can'?t|do not|don'?t) (?:access|have access to) (?:real-time|the latest|current)|As an AI(?: language model)?|my knowledge (?:cutoff|is limited to)|While specific details (?:are|is) (?:limited|scarce|not extensively documented))\b",
            "Remove the model disclaimer from published copy; verify the fact or state the specific evidence gap."),
    Pattern("EN-A3", "谄媚/讨好语气", "medium", "communication", ("en",),
            r"\b(?:Great question|You'?re absolutely right|That'?s an excellent point|What a (?:great|thoughtful) (?:question|point|take)|You make a (?:great|excellent|valid) point)\b",
            "Delete flattery; engage with the argument."),
]

ALL_PATTERNS = ZH_PATTERNS + EN_PATTERNS

# 共享动态信号（不依赖具体词表）
BOLD_RE = re.compile(r"\*\*[^*\n]{1,60}\*\*")
EMOJI_CLASS = (
    "[" + chr(0x1F300) + "-" + chr(0x1FAFF)
    + chr(0x2600) + "-" + chr(0x27BF)
    + chr(0x2B00) + "-" + chr(0x2BFF)
    + chr(0xFE0F) + chr(0x200D) + "]"
)
EMOJI_RE = re.compile(EMOJI_CLASS)
EMOJI_LINE_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?:[-*+•][ \t]*)?(?:" + EMOJI_CLASS + chr(0xFE0F) + r"?[ \t]*)+"
)
LIST_LINE_RE = re.compile(r"^[ \t]*(?:[-*+•]|\d+[.、)])\s+\S")
HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)\s*#*\s*$", re.M)
TABLE_LINE_RE = re.compile(r"^[ \t]*\|")
CONNECTIVE_ZH_RE = re.compile(r"^[ \t]*(?:此外|同时|另外|然而|因此|所以|但是|而且|不仅如此|值得一提的是|值得注意的是|总的来说|综上|由此可见|首先|其次|最后)[，,、：:]?")
ORDINAL_ZH_RE = re.compile(r"(?:首先|其次|再次|最后|第一|第二|第三|第四|第五)[，,、：:]")
EN_SENT_STARTER_RE = re.compile(r"(?:^|[.!?]\s+)(?:Additionally|Moreover|Furthermore|However|Therefore|Consequently|In addition|Meanwhile|Notably|Importantly|Ultimately|Overall)\b")
YOU_RE = re.compile(r"[你您]")
EN_YOU_RE = re.compile(r"\b(?:you|your|yours)\b", re.I)
CURLY_EN_RE = re.compile("[" + chr(0x201C) + chr(0x201D) + chr(0x2018) + chr(0x2019) + "]")
EXCLAIM_RE = re.compile(r"[！!]")
TRIPLE_EN_RE = re.compile(r"\b[A-Za-z][A-Za-z-]+, [A-Za-z][A-Za-z-]+, and [A-Za-z][A-Za-z-]+\b")


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def mask_code(text):
    """把围栏代码块、行内代码替换为等长空白（保留换行与偏移），避免扫描代码。"""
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
    masked = re.sub(BT + "[^" + BT + "\\n]+" + BT, lambda m: " " * len(m.group(0)), masked)
    return masked


def detect_lang(text):
    cjk = len(re.findall(CJK_RANGE, text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk == 0:
        return "en"
    if cjk >= 50:
        return "zh"
    if latin == 0:
        return "zh"
    return "zh" if cjk * 5 >= latin else "en"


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
        idx = bisect.bisect_right(self.starts, pos) - 1
        idx = max(0, min(idx, len(self.starts) - 1))
        return idx + 1, pos - self.starts[idx] + 1

    def excerpt(self, line, width=88):
        if line < 1 or line > len(self.lines):
            return ""
        s = self.lines[line - 1].strip()
        return s if len(s) <= width else s[: width - 1] + "…"


def add_hit(hits, li, start, end, p, severity=None, match=None, advice=None):
    line, col = li.locate(start)
    m = match if match is not None else li.text[start:end].strip()
    if len(m) > 60:
        m = m[:59] + "…"
    hits.append(Hit(line=line, col=col, pid=p.pid, name=p.name,
                    severity=severity or p.severity, category=p.category,
                    match=m, excerpt=li.excerpt(line), advice=advice or p.advice, offset=start))


def pstdev(xs):
    if len(xs) < 2:
        return 0.0
    mu = sum(xs) / len(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs))


def cv(xs):
    if len(xs) < 2:
        return None
    mu = sum(xs) / len(xs)
    if mu <= 0:
        return None
    return pstdev(xs) / mu


def split_paragraphs(masked):
    """返回 [(起始偏移, 段落文本)]，跳过空段落。"""
    out = []
    for m in re.finditer(r"(?:[^\n]*\S[^\n]*(?:\n|$))+", masked):
        block = m.group(0)
        if not block.strip():
            continue
        out.append((m.start(), block.strip("\n")))
    return out


def sentence_lengths(masked, lang):
    text = re.sub(r"^[ \t]{0,3}#{1,6}[ \t]+.*$", "", masked, flags=re.M)
    text = re.sub(r"^[ \t]*\|.*$", "", text, flags=re.M)
    if lang == "en":
        parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    else:
        parts = re.split(r"[。！？!?]+|\n+", text)
    lens = []
    for p in parts:
        s = re.sub(r"[\s#*_>~\-\[\]()【】「」“”\"'—…·|]", "", p)
        if len(s) >= 2:
            lens.append(float(len(s)))
    return lens


def paragraph_lengths(masked, lang):
    lens = []
    for _, block in split_paragraphs(masked):
        lines = [ln for ln in block.splitlines()
                 if not re.match(r"^[ \t]{0,3}#{1,6}[ \t]", ln)
                 and not TABLE_LINE_RE.match(ln)
                 and not ln.strip().startswith("!")]
        if not lines:
            continue
        s = " ".join(lines)
        s = re.sub(r"[\s#*_>~\-\[\]()【】「」“”\"'—…·|]", "", s)
        if len(s) >= 4:
            lens.append(float(len(s)))
    return lens
# ---------------------------------------------------------------------------
# 核心扫描
# ---------------------------------------------------------------------------
def scan(text, lang="auto"):
    if lang == "auto":
        lang = detect_lang(text)
    masked = mask_code(text)
    li = LineIndex(masked)
    hits = []
    notes = []

    active = [p for p in ALL_PATTERNS if lang in p.langs or "any" in p.langs]
    for p in active:
        rx = re.compile(p.regex, re.M)
        n = 0
        seen = set()
        for m in rx.finditer(masked):
            if m.start() == m.end():
                continue
            if (m.start(), m.end()) in seen:
                continue
            seen.add((m.start(), m.end()))
            n += 1
            if n > p.max_hits:
                break
            add_hit(hits, li, m.start(), m.end(), p)
            if p.pid in ("ZH-OPEN", "EN-OPEN"):
                hits[-1].severity = "high" if m.start() <= 180 else "medium"
        if n > p.max_hits:
            notes.append(f"{p.pid} {p.name} 命中超过 {p.max_hits} 处，仅列出前 {p.max_hits} 处。")

    # 开头/结尾位置加权（通用）
    nonempty = [ln for ln in masked.splitlines() if ln.strip()]
    if nonempty:
        first_line_no = masked.splitlines().index(nonempty[0]) + 1
        for h in hits:
            if h.pid in ("ZH-OPEN", "EN-OPEN") and h.line == first_line_no:
                h.severity = "high"
                h.advice = "开头即宏大叙事：删掉，直接从具体事件/场景/冲突/反常识事实切入。"
        tail_start = max(0, len(masked) - 160)
        for h in hits:
            if h.pid in ("ZH-C7", "EN-C7") and h.offset >= tail_start:
                h.severity = "high"

    chars = len(re.sub(r"\s+", "", masked))
    cjk_chars = len(re.findall(CJK_RANGE, masked))
    latin_words = len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", masked))

    # ---- 动态/密度信号 ----
    lines = masked.splitlines()
    content_lines = [ln for ln in lines if ln.strip()]

    def synth(pid, name, sev, cat, pos, match, advice):
        line, col = li.locate(pos)
        hits.append(Hit(line=line, col=col, pid=pid, name=name, severity=sev, category=cat,
                        match=match, excerpt=li.excerpt(line), advice=advice, offset=pos))

    # 破折号
    dash_rx = re.compile(r"——|—|(?<!\w)--(?!\w)")
    dashes = list(dash_rx.finditer(masked))
    dc = len(dashes)
    if dc >= 1:
        dens = dc / max(chars, 1) * 1000
        sev = "high" if (dc >= 4 or dens >= 4.0) else ("medium" if dc >= 2 else "low")
        p = Pattern("DYN-DASH", "破折号密度", sev, "style", ("any",), "", "成串破折号是强 AI 风格信号：改用逗号、句号或括号，只保留真正有力的一处。")
        add_hit(hits, li, dashes[0].start(), dashes[0].end(), p, severity=sev, match=f"破折号 ×{dc}（{dens:.1f}/千字）")

    # 粗体
    bolds = list(BOLD_RE.finditer(masked))
    bc = len(bolds)
    if bc >= 3:
        dens = bc / max(chars, 1) * 1000
        sev = "high" if (bc >= 10 or dens >= 8.0) else "medium"
        p = Pattern("DYN-BOLD", "粗体堆砌", sev, "style", ("any",), "", "只保留关键数字/结论的加粗；其余去粗体，避免每段都有加粗。")
        add_hit(hits, li, bolds[0].start(), bolds[0].end(), p, severity=sev, match=f"加粗 ×{bc}（{dens:.1f}/千字）")

    # emoji
    emojis = list(EMOJI_RE.finditer(masked))
    emoji_lines = [m for m in EMOJI_LINE_RE.finditer(masked) if m.group(0).strip()]
    if len(emojis) >= 3 or len(emoji_lines) >= 2:
        pos = emojis[0].start() if emojis else emoji_lines[0].start()
        sev = "high" if (len(emojis) >= 12 or len(emoji_lines) >= 5) else "medium"
        p = Pattern("DYN-EMOJI", "emoji 机械装饰", sev, "style", ("any",), "", "删掉非内容性 emoji；社媒确有平台习惯时少量、自然使用，不要每条/每段均匀一个。")
        add_hit(hits, li, pos, pos + 1, p, severity=sev, match=f"emoji ×{len(emojis)}，行首/标题装饰 {len(emoji_lines)} 行")

    # 列表占比
    list_lines = [ln for ln in content_lines if LIST_LINE_RE.match(ln)]
    if content_lines:
        ratio = len(list_lines) / len(content_lines)
        if len(list_lines) >= 5 and ratio >= 0.35:
            first_ln = next((i for i, ln in enumerate(lines) if LIST_LINE_RE.match(ln)), 0)
            pos = li.starts[first_ln] if first_ln < len(li.starts) else 0
            sev = "high" if ratio >= 0.6 else "medium"
            p = Pattern("DYN-LIST", "列表/清单过载", sev, "structure", ("any",), "", "只有并列项和步骤才用列表；观点、论证、叙事合并成自然段。")
            synth(p.pid, p.name, sev, p.category, pos, f"列表行 {len(list_lines)}/{len(content_lines)}（{ratio:.0%}）", p.advice)

    # 句长 / 段长节奏
    slens = sentence_lengths(masked, lang)
    plens = paragraph_lengths(masked, lang)
    scv = cv(slens)
    pcv = cv(plens)
    if len(slens) >= 8 and scv is not None:
        if scv < 0.15:
            p = Pattern("DYN-RHYTHM-S", "句长高度均匀", "high", "structure", ("any",), "", "长短句严重失衡：插入 3–8 字短句，拆长句、合并碎句；读出声检查。")
            synth(p.pid, p.name, p.severity, p.category, 0, f"句长变异系数 {scv:.2f}（{len(slens)} 句，均值 {sum(slens)/len(slens):.1f}）", p.advice)
        elif scv < 0.25:
            p = Pattern("DYN-RHYTHM-S", "句长偏均匀", "medium", "structure", ("any",), "", "句长变化不足：让短句落地，再放一个愿意把话说完的长句。")
            synth(p.pid, p.name, p.severity, p.category, 0, f"句长变异系数 {scv:.2f}（{len(slens)} 句，均值 {sum(slens)/len(slens):.1f}）", p.advice)
    if len(plens) >= 4 and pcv is not None and pcv < 0.2:
        p = Pattern("DYN-RHYTHM-P", "段落长度过于整齐", "low", "structure", ("any",), "", "允许一句成段与五句成段并存；重点可独立成段，但不必每段等长。")
        synth(p.pid, p.name, p.severity, p.category, 0, f"段长变异系数 {pcv:.2f}（{len(plens)} 段，均值 {sum(plens)/len(plens):.0f} 字）", p.advice)

    # AI 高频词成簇
    ai_hits = [h for h in hits if h.pid in ("ZH-L1", "EN-L1")]
    if lang == "zh":
        dens_ai = len(ai_hits) / max(chars, 1) * 1000
        cluster_trigger = len(ai_hits) >= 6 and dens_ai >= 4.0
    else:
        dens_ai = len(ai_hits) / max(latin_words, 1) * 1000
        cluster_trigger = len(ai_hits) >= 8 and dens_ai >= 8.0
    if cluster_trigger:
        pos = ai_hits[0].offset
        p = Pattern("DYN-VOCAB", "AI 高频词成簇", "medium", "language", ("any",), "", "黑话/大词集中出现：整段用普通词重写，不是逐个替换。")
        synth(p.pid, p.name, p.severity, p.category, pos, f"高频词 ×{len(ai_hits)}", p.advice)

    # 段首连接词 / 机械序号
    if lang == "zh":
        conn = [m for m in CONNECTIVE_ZH_RE.finditer(masked) if m.group(0).strip()]
        if len(conn) >= 3:
            p = Pattern("DYN-CONN", "段首/句首连接词依赖", "medium", "language", ("any",), "", "删掉机械衔接；用真实逻辑（转折、因果、让步）推进，同一连接词相邻三句最多一次。")
            add_hit(hits, li, conn[0].start(), conn[0].end(), p, severity=p.severity, match=f"句首连接词/序号 ×{len(conn)}")
        ords = list(ORDINAL_ZH_RE.finditer(masked))
        if len(ords) >= 3:
            p = Pattern("DYN-ORD", "机械序号成串", "medium", "structure", ("any",), "", "小标题/段落不用“首先其次最后/第一第二第三”硬切；写成有信息量的过渡或具体判断。")
            add_hit(hits, li, ords[0].start(), ords[0].end(), p, severity=p.severity, match=f"序数/连接词 ×{len(ords)}")
    else:
        conn = list(EN_SENT_STARTER_RE.finditer(masked))
        if len(conn) >= 3:
            p = Pattern("DYN-CONN", "sentence-opening connectives", "medium", "language", ("any",), "", "Drop mechanical sentence-opening connectives; let real logic carry the transition.")
            add_hit(hits, li, conn[0].start(), conn[0].end(), p, severity=p.severity, match=f"opening connectives ×{len(conn)}")
        triples = list(TRIPLE_EN_RE.finditer(masked))
        if len(triples) >= 4:
            p = Pattern("DYN-TRIPLE", "rule-of-three 偏多", "low", "language", ("any",), "", "Check whether each three-item list is real; drop the padding item or break the pattern.")
            add_hit(hits, li, triples[0].start(), triples[0].end(), p, severity=p.severity, match=f"X, Y, and Z ×{len(triples)}")

    # 第二人称密度 / 标点
    if lang == "zh":
        you = list(YOU_RE.finditer(masked))
        if len(you) >= 8 and len(you) / max(chars, 1) * 1000 >= 20:
            p = Pattern("DYN-YOU", "第二人称密集", "low", "style", ("any",), "", "报告/观点稿优先客观主语；社媒稿“你”可保留，但避免每段同一个问句。")
            add_hit(hits, li, you[0].start(), you[0].end(), p, severity=p.severity, match=f"你/您 ×{len(you)}（{len(you)/max(chars,1)*1000:.1f}/千字）")
        excl = list(EXCLAIM_RE.finditer(masked))
        if len(excl) >= 5:
            p = Pattern("DYN-EXCL", "感叹号密集", "low", "style", ("any",), "", "情绪靠事实与措辞，不靠标点；删到关键处 1–2 个。")
            add_hit(hits, li, excl[0].start(), excl[0].end(), p, severity=p.severity, match=f"感叹号 ×{len(excl)}")
        halfp = list(re.finditer(CJK_RANGE + r"[,.;:]" + CJK_RANGE, masked))
        if len(halfp) >= 3:
            p = Pattern("DYN-PUNCT", "中文夹半角标点", "low", "style", ("any",), "", "中文正文统一全角标点（，。；：）；英文/数字内部按英文规范。")
            add_hit(hits, li, halfp[0].start(), halfp[0].end(), p, severity=p.severity, match=f"中文间半角标点 ×{len(halfp)}")
    else:
        you = list(EN_YOU_RE.finditer(masked))
        if len(you) >= 10 and len(you) / max(latin_words, 1) * 1000 >= 25:
            p = Pattern("DYN-YOU", "second-person density", "low", "style", ("any",), "", "Reports and essays usually prefer real subjects (market, data, team); keep 'you' for actual direct address.")
            add_hit(hits, li, you[0].start(), you[0].end(), p, severity=p.severity, match=f"you/your ×{len(you)}")
        curly = list(CURLY_EN_RE.finditer(masked))
        if len(curly) >= 2:
            p = Pattern("DYN-QUOTE", "curly quotation marks (weak signal)", "low", "style", ("any",), "", "Weak signal only: use straight quotes if the author's tools/publication do; ignore in typeset copy. Chinese full-width curly quotes are correct.")
            add_hit(hits, li, curly[0].start(), curly[0].end(), p, severity=p.severity, match=f"curly quotes ×{len(curly)}")

        # 英文标题 Title Case
        for hm in HEADING_RE.finditer(masked):
            title = hm.group(1).strip()
            words = re.findall(r"[A-Za-z][A-Za-z'-]+", title)
            if len(words) >= 4:
                caps = sum(1 for w in words if w[0].isupper())
                if caps / len(words) >= 0.75 and not all(w.isupper() for w in words):
                    p = Pattern("EN-S1", "标题 Title Case", "medium", "style", ("en",), "", "Use sentence case for standard prose headings unless house style requires title case.", max_hits=12)
                    add_hit(hits, li, hm.start(1), hm.end(1), p, severity="medium", match=title)

    # 去重（同位置同 pid 仅一条）
    dedup = {}
    for h in hits:
        key = (h.line, h.pid)
        if key not in dedup or SEVERITY_ORDER[h.severity] > SEVERITY_ORDER[dedup[key].severity]:
            dedup[key] = h
    hits = sorted(dedup.values(), key=lambda h: (h.line, h.col, -SEVERITY_ORDER[h.severity], h.pid))

    stats = {
        "chars_nonspace": chars,
        "cjk_chars": cjk_chars,
        "latin_words": latin_words,
        "paragraphs": len(plens),
        "sentences": len(slens),
        "avg_sentence_len": round(sum(slens) / len(slens), 1) if slens else 0,
        "sentence_len_cv": round(scv, 3) if scv is not None else None,
        "avg_paragraph_len": round(sum(plens) / len(plens), 1) if plens else 0,
        "paragraph_len_cv": round(pcv, 3) if pcv is not None else None,
        "dash_count": dc,
        "em_dash_per_1000": round(dc / max(chars, 1) * 1000, 2),
        "bold_count": bc,
        "emoji_count": len(emojis),
        "emoji_leading_lines": len(emoji_lines),
        "list_lines": len(list_lines),
        "content_lines": len(content_lines),
        "list_line_ratio": round(len(list_lines) / len(content_lines), 3) if content_lines else 0,
        "heading_count": len(HEADING_RE.findall(masked)),
        "question_marks": len(re.findall(r"[？?]", masked)),
        "ai_vocab_hits": len(ai_hits),
    }

    notes.append("扫描器只做表层候选定位；语义空泛、论证单薄、结构模板化、虚假体验仍需人工判断。")
    notes.append("命中不等于必须修改：专业术语、必要限定、合法修辞和作者个人风格可保留。")
    notes.append("忽略代码块与行内代码；不改写、不修改输入文件。")

    summary = {"high": 0, "medium": 0, "low": 0}
    for h in hits:
        summary[h.severity] = summary.get(h.severity, 0) + 1
    return {
        "tool": "ai_trace_scan.py",
        "version": VERSION,
        "lang": lang,
        "summary": summary,
        "total_hits": len(hits),
        "stats": stats,
        "hits": [
            {
                "line": h.line, "col": h.col, "id": h.pid, "name": h.name,
                "severity": h.severity, "category": h.category,
                "match": h.match, "excerpt": h.excerpt, "advice": h.advice,
            }
            for h in hits
        ],
        "notes": notes,
    }
# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------
def render_text(res, src, min_sev, max_hits, show_stats=True):
    s = res["summary"]
    lang_label = {"zh": "中文", "en": "英文"}.get(res["lang"], res["lang"])
    out = []
    out.append(f"AI 痕迹扫描（候选命中，需结合语境判断）｜{src}｜语言: {lang_label}")
    out.append(f"风险概览: 高 {s.get('high', 0)} ｜ 中 {s.get('medium', 0)} ｜ 低 {s.get('low', 0)} ｜ 共 {res['total_hits']} 处候选（已显示严重度 ≥ {SEVERITY_LABEL.get(min_sev, min_sev)}）")
    st = res["stats"]
    if show_stats:
        cv_s = "—" if st["sentence_len_cv"] is None else f"{st['sentence_len_cv']:.2f}"
        cv_p = "—" if st["paragraph_len_cv"] is None else f"{st['paragraph_len_cv']:.2f}"
        out.append(
            "节奏统计: 字数 {chars}｜段 {paras}｜句 {sents}｜平均句长 {avg:.1f}，句长变异 {scv}｜"
            "平均段长 {avgp:.0f} 字，段长变异 {pcv}｜破折号 {dc}（{dper}/千字）｜加粗 {bc}｜emoji {ec}"
            "｜列表行 {ll}/{cl}（{lr:.0%}）｜AI 高频词 {av}｜标题 {hc}｜问号 {qm}".format(
                chars=st["chars_nonspace"], paras=st["paragraphs"], sents=st["sentences"],
                avg=st["avg_sentence_len"], scv=cv_s, avgp=st["avg_paragraph_len"], pcv=cv_p,
                dc=st["dash_count"], dper=st["em_dash_per_1000"], bc=st["bold_count"], ec=st["emoji_count"],
                ll=st["list_lines"], cl=st["content_lines"], lr=st["list_line_ratio"],
                av=st["ai_vocab_hits"], hc=st["heading_count"], qm=st["question_marks"],
            )
        )
    out.append("")
    shown = 0
    for h in res["hits"]:
        if SEVERITY_ORDER[h["severity"]] < SEVERITY_ORDER[min_sev]:
            continue
        if shown >= max_hits:
            break
        shown += 1
        out.append(f"[{SEVERITY_LABEL[h['severity']]}] L{h['line']}:{h['col']} {h['id']} {h['name']}｜命中「{h['match']}」")
        if h["excerpt"]:
            out.append(f"      原文: {h['excerpt']}")
        out.append(f"      建议: {h['advice']}")
    total_target = sum(1 for h in res["hits"] if SEVERITY_ORDER[h["severity"]] >= SEVERITY_ORDER[min_sev])
    if shown == 0:
        out.append("在所选严重度下没有候选命中。仍请按 SKILL.md 人工检查语义空泛、论证单薄、结构模板化等问题。")
    elif shown < total_target:
        out.append(f"…… 还有更多候选未显示（--max-hits 当前 {max_hits}）；可调整参数或用 --format json 查看全部。")
    out.append("")
    out.extend("注: " + n for n in res["notes"])
    return "\n".join(out)


def render_markdown(res, src, min_sev, max_hits, show_stats=True):
    s = res["summary"]
    out = []
    out.append(f"# AI 痕迹扫描报告｜{src}")
    out.append("")
    out.append(f"- 语言：{res['lang']}｜严重度：高 {s.get('high', 0)} / 中 {s.get('medium', 0)} / 低 {s.get('low', 0)}｜候选 {res['total_hits']} 处")
    st = res["stats"]
    if show_stats:
        out.append(f"- 节奏：{st['sentences']} 句，平均句长 {st['avg_sentence_len']}，句长变异 {st['sentence_len_cv']}；{st['paragraphs']} 段，段长变异 {st['paragraph_len_cv']}；破折号 {st['dash_count']}；加粗 {st['bold_count']}；emoji {st['emoji_count']}；列表占比 {st['list_line_ratio']:.0%}；AI 高频词 {st['ai_vocab_hits']}")
    out.append("")
    out.append("| 位置 | 严重度 | 模式 | 命中 | 建议 |")
    out.append("| --- | --- | --- | --- | --- |")
    shown = 0
    for h in res["hits"]:
        if SEVERITY_ORDER[h["severity"]] < SEVERITY_ORDER[min_sev]:
            continue
        if shown >= max_hits:
            break
        shown += 1
        m = h["match"].replace("|", "\\|")
        a = h["advice"].replace("|", "\\|")
        out.append(f"| L{h['line']}:{h['col']} | {SEVERITY_LABEL[h['severity']]} | {h['id']} {h['name']} | {m} | {a} |")
    if shown == 0:
        out.append("| — | — | — | 在所选严重度下无候选命中 | 仍需按 SKILL.md 人工检查语义/结构问题 |")
    out.append("")
    out.append("> " + " ".join(res["notes"]))
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ai_trace_scan.py",
        description="中英文 AI 写作文风候选扫描器：只定位（行/列/片段/模式/严重度/建议），不自动改写、不修改输入。",
        epilog="示例: python3 ai_trace_scan.py draft.md --lang zh --format text --min-severity medium",
    )
    parser.add_argument("file", nargs="?", default="-", help="待扫描文件（.md/.txt 等 UTF-8）；'-' 表示从 stdin 读取")
    parser.add_argument("--lang", choices=["auto", "zh", "en"], default="auto", help="语言，默认 auto（按中文字符占比判断）")
    parser.add_argument("--format", choices=["text", "json", "markdown"], default="text", help="输出格式，默认 text")
    parser.add_argument("--min-severity", choices=["low", "medium", "high"], default="low", help="只显示不低于该严重度的命中，默认 low")
    parser.add_argument("--fail-on", choices=["none", "high", "medium"], default="none", help="出现不低于该严重度的命中时退出码为 1；默认 none（始终 0）")
    parser.add_argument("--max-hits", type=int, default=60, help="报告中最多显示的命中数，默认 60")
    parser.add_argument("--no-stats", action="store_true", help="不输出节奏统计")
    parser.add_argument("--list-patterns", action="store_true", help="列出所有模式 ID 与说明后退出")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    args = parser.parse_args(argv)

    if args.list_patterns:
        print("ID       SEV     CATEGORY      NAME")
        for p in ALL_PATTERNS:
            print(f"{p.pid:<8} {p.severity:<7} {p.category:<13} {p.name}")
        return 0

    if args.file == "-":
        try:
            text = sys.stdin.read()
        except Exception as exc:  # pragma: no cover
            print(f"错误：读取 stdin 失败：{exc}", file=sys.stderr)
            return 2
        src = "<stdin>"
    else:
        path = Path(args.file)
        if not path.is_file():
            print(f"错误：找不到文件：{args.file}", file=sys.stderr)
            return 2
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            print(f"错误：{args.file} 不是 UTF-8 文本（{exc}）。请先转成 UTF-8。", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"错误：无法读取 {args.file}：{exc}", file=sys.stderr)
            return 2
        src = args.file

    if not text.strip():
        print("错误：输入为空，没有可扫描的文本。", file=sys.stderr)
        return 2
    if args.max_hits < 1:
        print("错误：--max-hits 必须 ≥ 1。", file=sys.stderr)
        return 2

    res = scan(text, lang=args.lang)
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

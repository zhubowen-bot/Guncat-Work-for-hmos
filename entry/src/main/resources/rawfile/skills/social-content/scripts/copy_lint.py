#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""社媒文案发布前检查（social-content 随包脚本，离线、仅标准库）。

检查“可直接发布的标题 + 正文/文案 + 话题标签 + CTA”是否满足目标平台的硬限制，
并给出字数、话题数、CTA、Markdown 残留、疑似绝对化/保证性表述等提示。
它是启发式自检：不替代事实核查、平台最新规则核对与人工复核，也不判断内容好坏。

用法：
  python3 copy_lint.py --platform xhs --input xhs.md
  python3 copy_lint.py --platform wechat --input draft.md --json
  python3 copy_lint.py --platform weibo --body "正文…… #话题#"
  python3 copy_lint.py --platform moments --input moments.txt --strict

输入文件约定：
  - 有独立标题的平台（小红书/公众号/抖音/B站）：文件首个非空行可为 `# 标题` 或 `标题：...`；
    其余为正文。也可用 --title 传入标题、--input/--body 只给正文（--title 优先，文件不再拆标题）。
  - 无独立标题的平台（微博/朋友圈/视频号/X/LinkedIn）：整段文本都是正文；不要传 --title。
  - 正文请放“最终要复制发布的内容”，不要带“方案说明/备选/分析”。

平台键：xhs 小红书｜wechat 微信公众号｜weibo 微博｜douyin 抖音｜shipinhao 视频号
        bilibili B站｜moments 微信朋友圈｜linkedin LinkedIn｜x X (Twitter)

计数口径：按 Python 字符数统计（含标点、emoji、话题标签与换行；标题不计入正文；
          组合 emoji 可能按多个码点计数，偏保守）。
退出码：0 通过（--strict 时警告也算未通过）；1 未通过（有 ERROR，或 --strict 且有 WARN）；
        2 参数/读写错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


class UserError(ValueError):
    """用法或读写错误：CLI 打印可读信息并以退出码 2 结束。"""


# 规则说明：
#   title_mode: required=必须有独立标题；none=无独立标题字段（首句即钩子，全部计入正文）。
#   title_hard / body_hard: 平台硬限制或本技能强约束（超过即 ERROR）。
#   *_advice: 经验建议区间（超出仅 WARN，不阻断）。
#   hashtags: (最少, 最多) 建议数量（超出仅 WARN）；None 表示该平台不靠 # 话题分发。
#   hashtag_style: plain=#话题；wrapped=#话题#（微博）。
#   cta: 是否要求明确的行动引导或互动问题（缺失仅 WARN）。
PLATFORMS: dict[str, dict] = {
    "xhs": {
        "label": "小红书",
        "title_mode": "required",
        "title_hard": 20,
        "title_advice": (8, 20),
        "body_hard": 1000,
        "body_advice": (300, 800),
        "hashtags": (3, 8),
        "hashtag_style": "plain",
        "cta": True,
    },
    "wechat": {
        "label": "微信公众号",
        "title_mode": "required",
        "title_hard": 64,
        "title_advice": (15, 25),
        "body_hard": None,
        "body_scope_max": 3000,
        "body_advice": (1500, 2500),
        "hashtags": None,
        "hashtag_style": "plain",
        "cta": True,
    },
    "weibo": {
        "label": "微博",
        "title_mode": "none",
        "title_hard": None,
        "title_advice": None,
        "body_hard": 2000,
        "body_advice": (40, 300),
        "hashtags": (1, 3),
        "hashtag_style": "wrapped",
        "cta": True,
    },
    "douyin": {
        "label": "抖音",
        "title_mode": "required",
        "title_hard": None,
        "title_advice": (8, 55),
        "body_hard": None,
        "body_advice": (120, 900),
        "hashtags": (2, 5),
        "hashtag_style": "plain",
        "cta": True,
    },
    "shipinhao": {
        "label": "视频号",
        "title_mode": "none",
        "title_hard": None,
        "title_advice": None,
        "body_hard": None,
        "body_advice": (40, 800),
        "hashtags": (3, 5),
        "hashtag_style": "plain",
        "cta": True,
    },
    "bilibili": {
        "label": "B站",
        "title_mode": "required",
        "title_hard": 80,
        "title_advice": (10, 30),
        "body_hard": None,
        "body_advice": (50, 2000),
        "hashtags": (3, 5),
        "hashtag_style": "plain",
        "cta": True,
    },
    "moments": {
        "label": "微信朋友圈",
        "title_mode": "none",
        "title_hard": None,
        "title_advice": None,
        "body_hard": None,
        "body_advice": (20, 140),
        "hashtags": None,
        "hashtag_style": "plain",
        "cta": False,
    },
    "linkedin": {
        "label": "LinkedIn",
        "title_mode": "none",
        "title_hard": None,
        "title_advice": None,
        "body_hard": 3000,
        "body_advice": (300, 1300),
        "hashtags": (3, 5),
        "hashtag_style": "plain",
        "cta": True,
    },
    "x": {
        "label": "X (Twitter)",
        "title_mode": "none",
        "title_hard": None,
        "title_advice": None,
        "body_hard": 280,
        "body_advice": (40, 280),
        "hashtags": (1, 2),
        "hashtag_style": "plain",
        "cta": False,
    },
}

CTA_PATTERNS = [
    r"收藏", r"关注", r"评论", r"留言", r"点赞", r"转发", r"分享", r"私信", r"点击",
    r"扫码", r"预约", r"下单", r"购买", r"报名", r"领取", r"进群", r"咨询", r"告诉我",
    r"聊聊", r"你怎么看", r"你的看法", r"一起", r"试试", r"评论区", r"扣1", r"扣「",
    r"滴滴", r"蹲一个", r"主页", r"链接", r"下滑", r"往下看", r"👇", r"👉", r"⬇", r"↓",
]
CTA_RE = re.compile("|".join(CTA_PATTERNS))

# 疑似绝对化/保证性表述：仅作线索，命中不等于违规结论（如客观可证的第一名、品牌名等需人工复核）。
BANNED_PATTERNS: list[tuple[str, str]] = [
    (r"最好|最佳|最优|最强|最便宜|最低价|最高级|最先进|最领先|最有效|最安全|最健康|最专业|最权威|最顶级|最极致|最完美", "最高级表述"),
    (r"全网最|史上最|全球最|全国最|世界最", "绝对化范围"),
    (r"行业第一|销量第一|排名第一|全国第一|全球第一|第一品牌|第一选择|TOP\s*1|No\.?\s*1|销量冠军", "排名/领先宣称"),
    (r"绝对|顶级|极致|完美|万能|唯一", "绝对化用语"),
    (r"100%|百分之百|百分百", "保证性数字"),
    (r"国家级|世界级|全球领先|行业领先|遥遥领先", "无法证明的领先宣称"),
    (r"包治|根治|药到病除|无副作用|永不|终身|零风险|稳赚不赔|保本|保收益|躺赚|暴富|立竿见影|立即见效|马上见效", "保证性功效/收益承诺"),
]
BANNED_COMPILED = [(re.compile(p), why) for p, why in BANNED_PATTERNS]

MARKDOWN_PATTERNS: list[tuple[str, str]] = [
    (r"(?m)^#{1,6}\s+\S", "Markdown 标题 (# )"),
    (r"\*\*[^*\n]+\*\*", "加粗语法 **"),
    (r"(?m)^\s*\|.*\|\s*$", "Markdown 表格"),
    (r"```", "代码块围栏"),
    (r"(?m)^>\s", "引用符号 >"),
]
MARKDOWN_COMPILED = [(re.compile(p), label) for p, label in MARKDOWN_PATTERNS]


def _utf8_streams() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover
            pass


def normalize_text(text: str) -> str:
    """去 BOM、统一换行、去首尾空行；保留段落内空行。"""
    s = str(text).replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    return s.strip("\n")


def count_hashtags(text: str, style: str = "plain") -> list[str]:
    """提取话题标签：plain 统计 #话题（兼容 #话题# 与 #话题[话题]#）；wrapped 只统计成对的 #话题#。"""
    if not text:
        return []
    if style == "wrapped":
        return [m.strip() for m in re.findall(r"#([^#\s]+)#", text) if m.strip()]
    out: list[str] = []
    for raw in re.findall(r"#([^\s#]+)", text):
        token = raw.strip().rstrip("，。！？、；：,.!?;:）)】」』\"'")
        if token:
            out.append(token)
    return out


def parse_draft(platform: str, raw: str | None, title_override: str | None, body_override: str | None) -> tuple[str | None, str]:
    """从文件文本或 --title/--body 得到 (title, body)。规则见模块 docstring。"""
    rules = PLATFORMS[platform]
    has_title_field = rules["title_mode"] != "none"
    if raw is not None and body_override is not None:
        raise UserError("--input 与 --body 不能同时使用：请二选一（文件放最终发布文本，或直接用 --body 传文本）。")
    if title_override is not None and not has_title_field:
        raise UserError(f"{rules['label']}没有独立标题字段：请把标题/首句写进正文，不要传 --title。")
    if body_override is not None:
        return (title_override.strip() if title_override is not None else None), normalize_text(body_override)
    if raw is None:
        raise UserError("缺少输入：请用 --input 读取文件（支持 - 读标准输入），或用 --body 直接传入文本。")
    text = normalize_text(raw)
    if title_override is not None:
        return title_override.strip(), text
    if has_title_field:
        lines = text.split("\n")
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            first = line.strip()
            m = re.match(r"^#\s+(.+)$", first) or re.match(r"^标题\s*[:：]\s*(.+)$", first)
            if m:
                return m.group(1).strip(), "\n".join(lines[i + 1:]).strip("\n")
            break
    return None, text


def _check(checks: list[dict], cid: str, status: str, message: str, **extra) -> None:
    item = {"id": cid, "status": status, "message": message}
    item.update(extra)
    checks.append(item)


def lint_copy(platform: str, title: str | None, body: str | None) -> dict:
    """对单个平台的发布文案做启发式检查；返回结构化报告（不抛异常，除未知平台）。"""
    if platform not in PLATFORMS:
        raise UserError(f"未知平台：{platform!r}；可选：{', '.join(PLATFORMS)}")
    rules = PLATFORMS[platform]
    label = rules["label"]
    title_clean = (title or "").strip()
    body_clean = (body or "").strip()
    checks: list[dict] = []

    # ---- 标题 ----
    title_chars: int | None = None
    if rules["title_mode"] == "required":
        if not title_clean:
            _check(checks, "title.missing", "ERROR", "缺少标题：请用 --title 传入标题，或让文件首个非空行为 `# 标题` / `标题：...`。")
        else:
            title_chars = len(title_clean)
            hard = rules.get("title_hard")
            lo, hi = rules["title_advice"]
            if hard is not None and title_chars > hard:
                _check(checks, "title.length", "ERROR", f"标题 {title_chars} 字，超过{label}硬限制 {hard} 字，请压缩到 {lo}–{hi} 字。", value=title_chars, limit=hard)
            elif title_chars > hi:
                extra = f"（平台硬限制 {hard} 字）" if hard is not None else ""
                _check(checks, "title.length", "WARN", f"标题 {title_chars} 字，高于建议上限 {hi} 字{extra}，信息流/分享场景可能被截断。", value=title_chars, limit=hi)
            elif title_chars < lo:
                _check(checks, "title.length", "WARN", f"标题仅 {title_chars} 字，低于建议下限 {lo} 字，可能缺少关键词或利益点。", value=title_chars, limit=lo)
            else:
                _check(checks, "title.length", "PASS", f"标题 {title_chars} 字，在建议区间 {lo}–{hi} 字内。", value=title_chars, limit=hard)
    else:
        if title_clean:
            _check(checks, "title.unsupported", "ERROR", f"{label}没有独立标题字段：请把标题/首句写进正文，不要单独传标题。")

    # ---- 正文 ----
    body_chars = len(body_clean)
    if not body_clean:
        _check(checks, "body.missing", "ERROR", "正文为空：请提供要发布的正文/文案。")
    else:
        hard = rules.get("body_hard")
        lo, hi = rules["body_advice"]
        if hard is not None and body_chars > hard:
            _check(checks, "body.length", "ERROR", f"正文 {body_chars} 字，超过{label}硬限制 {hard} 字，请删减或拆分；话题标签也计入正文字数。", value=body_chars, limit=hard)
        elif body_chars > hi:
            _check(checks, "body.advice", "WARN", f"正文 {body_chars} 字，高于建议上限 {hi} 字（建议区间 {lo}–{hi} 字）。", value=body_chars, limit=hi)
        elif body_chars < lo:
            _check(checks, "body.advice", "WARN", f"正文仅 {body_chars} 字，低于建议下限 {lo} 字（建议区间 {lo}–{hi} 字），信息量可能不足。", value=body_chars, limit=lo)
        else:
            _check(checks, "body.length", "PASS", f"正文 {body_chars} 字，在建议区间 {lo}–{hi} 字内。", value=body_chars, limit=hard)
        scope_max = rules.get("body_scope_max")
        if scope_max is not None and body_chars > scope_max:
            _check(checks, "body.scope", "WARN", f"正文 {body_chars} 字，超过本技能建议范围 {scope_max} 字（非平台硬限制）：深度长文请改用长文技能或拆篇。", value=body_chars, limit=scope_max)

    # ---- 话题标签 ----
    hastags_n: int | None = None
    if rules.get("hashtags") is not None:
        tags = count_hashtags(body_clean, rules.get("hashtag_style", "plain"))
        hastags_n = len(tags)
        lo, hi = rules["hashtags"]
        if platform == "weibo" and hastags_n == 0:
            _check(checks, "hashtags.count", "WARN", f"未检测到话题标签：微博话题需用成对 #话题# 包裹（含首尾 #），建议 {lo}–{hi} 个，并混合大话题与精准话题。", value=0)
        elif hastags_n < lo:
            hint = "（微博话题需用 #话题# 包裹）" if platform == "weibo" else ""
            _check(checks, "hashtags.count", "WARN", f"话题标签 {hastags_n} 个，少于建议 {lo}–{hi} 个{hint}；建议混合大话题与精准长尾话题。", value=hastags_n, limit=lo)
        elif hastags_n > hi:
            _check(checks, "hashtags.count", "WARN", f"话题标签 {hastags_n} 个，多于建议 {lo}–{hi} 个，可能分散推荐或不专业，建议精选。", value=hastags_n, limit=hi)
        else:
            _check(checks, "hashtags.count", "PASS", f"话题标签 {hastags_n} 个，在建议区间 {lo}–{hi} 个内。", value=hastags_n)

    # ---- CTA ----
    cta_hit = bool(CTA_RE.search(body_clean)) or ("？" in body_clean[-100:] or "?" in body_clean[-100:])
    if rules.get("cta"):
        if cta_hit:
            _check(checks, "cta", "PASS", "检测到行动引导/互动提问；请确认全文只有 1 个主 CTA，且动作具体。")
        else:
            _check(checks, "cta", "WARN", "未检测到明确 CTA：建议结尾给出一个具体行动（评论/收藏/关注/私信/点击/预约等），或用开放问题收尾；每条只保留 1 个主 CTA。")

    # ---- Markdown 残留 ----
    md_hits: list[str] = []
    scan = (title_clean + "\n" + body_clean) if title_clean else body_clean
    for pat, md_label in MARKDOWN_COMPILED:
        if pat.search(scan):
            md_hits.append(md_label)
    if md_hits:
        _check(checks, "markdown.artifacts", "WARN", f"发布版出现 Markdown 痕迹：{'、'.join(md_hits)}。直接复制发布前请去掉，或确认目标编辑器会正确渲染。", value=md_hits)
    else:
        _check(checks, "markdown.artifacts", "PASS", "未发现 Markdown 标题/加粗/表格/代码块/引用残留。")

    # ---- 疑似绝对化/保证性表述 ----
    hits: list[str] = []
    reasons: list[str] = []
    for pat, why in BANNED_COMPILED:
        for m in pat.finditer(scan):
            term = m.group(0)
            if term not in hits:
                hits.append(term)
                reasons.append(f"{term}（{why}）")
    if hits:
        _check(checks, "banned.words", "WARN", f"疑似绝对化/保证性表述：{'；'.join(reasons)}。仅为线索，需结合语境、证据与现行广告法/平台规则复核（客观可证或品牌名等不必然违规）。", value=hits)
    else:
        _check(checks, "banned.words", "PASS", "未命中常见绝对化/保证性词表；仍需人工核对事实与特殊行业规则。")

    # ---- 平台专属提醒 ----
    if platform == "xhs":
        if re.search(r"https?://|www\.", body_clean):
            _check(checks, "platform.xhs.links", "WARN", "正文含外部链接：小红书正文对外链/站外导流较敏感，建议改为站内引导（主页/店铺/评论置顶）并核实当前平台规则。")
    if platform == "weibo" and body_clean and body_chars > 140:
        _check(checks, "platform.weibo.fold", "WARN", f"正文 {body_chars} 字 > 140 字：信息流中超过约 140 字会折叠，核心信息应在前 140 字内说完。", value=body_chars, limit=140)
    if platform == "moments" and body_clean:
        lines = [ln for ln in body_clean.split("\n") if ln.strip()]
        if len(lines) > 6:
            _check(checks, "platform.moments.lines", "WARN", f"正文共 {len(lines)} 行 > 6 行：朋友圈超过约 6 行会折叠为“全文”，核心信息应放在前 6 行。", value=len(lines), limit=6)
        elif body_chars > 140:
            _check(checks, "platform.moments.fold", "WARN", f"正文 {body_chars} 字 > 约 140 字：可能被折叠，请确认核心信息已在前 6 行表达完整。", value=body_chars, limit=140)

    errors = [c for c in checks if c["status"] == "ERROR"]
    warnings = [c for c in checks if c["status"] == "WARN"]
    report = {
        "platform": platform,
        "label": label,
        "ok": not errors,
        "checks": checks,
        "errors": [c["message"] for c in errors],
        "warnings": [c["message"] for c in warnings],
        "stats": {
            "title_chars": title_chars,
            "body_chars": body_chars,
            "body_lines": len([ln for ln in body_clean.split("\n") if ln.strip()]) if body_clean else 0,
            "hashtags": hastags_n,
            "cta_detected": cta_hit,
            "banned_terms": hits,
            "markdown_artifacts": md_hits,
        },
    }
    return report


def render_text(report: dict, *, strict: bool = False) -> str:
    lines: list[str] = []
    lines.append(f"平台：{report['label']}（{report['platform']}）｜文案发布前检查")
    lines.append("")
    for c in report["checks"]:
        mark = {"PASS": "[PASS]", "WARN": "[WARN]", "ERROR": "[ERROR]"}[c["status"]]
        lines.append(f"{mark} {c['message']}")
    lines.append("")
    st = report["stats"]
    parts = [f"正文 {st['body_chars']} 字"]
    if st["title_chars"] is not None:
        parts.insert(0, f"标题 {st['title_chars']} 字")
    if st["hashtags"] is not None:
        parts.append(f"话题 {st['hashtags']} 个")
    parts.append(f"正文 {st['body_lines']} 行")
    lines.append("统计：" + "｜".join(parts))
    n_err, n_warn = len(report["errors"]), len(report["warnings"])
    passed = report["ok"] and not (strict and n_warn)
    if passed:
        lines.append(f"结论：通过（{n_err} 错误 / {n_warn} 警告）" + ("；严格模式已开启" if strict else ""))
    else:
        reason = "存在错误" if not report["ok"] else "严格模式下警告视为未通过"
        lines.append(f"结论：未通过（{n_err} 错误 / {n_warn} 警告；{reason}）")
    lines.append("")
    lines.append("说明：本检查为启发式自检（字数、话题、CTA、Markdown 残留、疑似绝对化词），不替代平台最新规则、事实核查、广告合规审查与人工复核。")
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    platform_help = "｜".join(f"{k}={v['label']}" for k, v in PLATFORMS.items())
    parser = argparse.ArgumentParser(
        prog="copy_lint.py",
        description="社媒文案发布前检查：平台字数硬限制、建议区间、话题数、CTA、Markdown 残留、疑似绝对化/保证性表述。离线、仅标准库；启发式自检，不替代事实核查与人工复核。",
        epilog=(
            "支持平台：" + platform_help + "\n\n"
            "输入规则：\n"
            "  - 小红书/公众号/抖音/B站：需要独立标题；文件首个非空行写 `# 标题` 或 `标题：...`，其余为正文；\n"
            "    或用 --title 传标题，--input/--body 只放正文。\n"
            "  - 微博/朋友圈/视频号/X/LinkedIn：整段文本都是正文，不要传 --title。\n"
            "  - 正文放最终要复制发布的内容（不要带方案说明/备选/分析）。\n\n"
            "示例：\n"
            "  python3 copy_lint.py --platform xhs --input xhs.md\n"
            "  python3 copy_lint.py --platform xhs --title \"3 个复盘模板，下班前 10 分钟搞定\" --body \"...正文... #职场干货 #复盘\"\n"
            "  python3 copy_lint.py --platform weibo --input weibo.txt --json\n"
            "  python3 copy_lint.py --platform moments --input moments.txt --strict\n"
            "  cat draft.md | python3 copy_lint.py --platform wechat --input -\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--platform", required=True, choices=list(PLATFORMS), help="目标平台键（见下方列表）")
    parser.add_argument("--input", help="发布文案文件路径（UTF-8）；用 - 读取标准输入")
    parser.add_argument("--title", help="标题覆盖/直接传入（仅小红书/公众号/抖音/B站可用；与 --input 同用时文件按纯正文处理）")
    parser.add_argument("--body", help="直接传入正文文本（与 --input 二选一）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    parser.add_argument("--strict", action="store_true", help="严格模式：任何 WARN 也返回退出码 1")
    return parser


def main(argv: list[str] | None = None) -> int:
    _utf8_streams()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        raw: str | None = None
        if args.input is not None:
            if args.input == "-":
                raw = sys.stdin.read()
            else:
                p = Path(args.input)
                if not p.is_file():
                    raise UserError(f"找不到输入文件：{args.input}")
                raw = p.read_text(encoding="utf-8-sig")
        title, body = parse_draft(args.platform, raw, args.title, args.body)
        report = lint_copy(args.platform, title, body)
        if args.json:
            out = dict(report)
            out["strict"] = bool(args.strict)
            out["passed"] = bool(report["ok"] and not (args.strict and report["warnings"]))
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(render_text(report, strict=args.strict))
        if report["ok"] and not (args.strict and report["warnings"]):
            return 0
        return 1
    except UserError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误：读写文件失败：{exc}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print(f"错误：输入文件不是有效的 UTF-8 文本：{exc}", file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

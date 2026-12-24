#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Guncat design-system 工具：离线检索内置品牌参考、提取 token、生成/校验 DESIGN.md、计算对比度。

子命令:
  list       列出 68 个品牌参考（可按分类/关键词筛选）
  search     按中文/英文气质、行业或品牌关键词检索并排序
  show       查看某个品牌的摘要、色板、字体或指定章节
  tokens     把品牌色板导出为 CSS 变量或 JSON（用于落地 HTML）
  scaffold   基于品牌参考生成项目 DESIGN.md 骨架（含 token 表与对比度基线）
  validate   校验 DESIGN.md 的章节、token 覆盖与 guncat-contrast 对比度基线
  contrast   计算 WCAG 2.x 对比度（支持 --fg/--bg 或 --pair 名称=前景,背景）

示例:
  python3 design_system.py list --category 金融
  python3 design_system.py search 暗色 科技感 --limit 3
  python3 design_system.py show stripe --section 4
  python3 design_system.py tokens stripe --format css
  python3 design_system.py scaffold --brand stripe --project "Acme Pay" --out DESIGN.md
  python3 design_system.py validate DESIGN.md --strict
  python3 design_system.py contrast --pair "正文=#061b31,#ffffff" --pair "次要=#64748d,#ffffff"

说明: 仅用标准库；不访问网络；输出 UTF-8；相对路径基于当前工作目录（工作区）。
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
BRAND_DIR = SKILL_ROOT / "references" / "brands"
CATALOG_FILE = SKILL_ROOT / "references" / "brand-catalog.md"
BT = chr(96)  # 反引号，用于解析 Markdown 行内代码与生成代码围栏

REQUIRED_SECTIONS = [
    ("theme", "视觉主题与氛围"),
    ("colors", "色彩体系与角色"),
    ("typography", "字体排印"),
    ("components", "组件样式"),
    ("layout", "布局与间距"),
    ("depth", "深度层级与阴影"),
    ("do", "Do's and Don'ts 设计护栏"),
    ("responsive", "响应式行为"),
    ("prompt", "Agent 落地指南"),
]
OPTIONAL_SECTIONS = [("motion", "动效与交互")]

# 中文/英文气质词 → 同义检索词（用于 search 子命令，离线可用）
SYNONYMS = {
    "暗色": ["暗色", "深色", "dark", "black", "night", "void", "noir"],
    "深色": ["暗色", "深色", "dark", "black", "night", "void", "noir"],
    "科技": ["科技", "tech", "technology", "developer", "futuristic", "engineering", "digital"],
    "科技感": ["科技", "tech", "technology", "developer", "futuristic", "engineering", "digital"],
    "未来": ["未来", "futuristic", "future", "sci-fi", "space", "frontier"],
    "未来感": ["未来", "futuristic", "future", "sci-fi", "space", "frontier"],
    "极简": ["极简", "minimal", "minimalist", "clean", "monochrome", "restraint", "precise"],
    "简约": ["极简", "简约", "minimal", "clean", "simple", "monochrome"],
    "高端": ["高端", "premium", "luxury", "elegant", "editorial", "refined", "expensive"],
    "奢华": ["奢华", "高端", "luxury", "premium", "opulent", "exclusive"],
    "优雅": ["优雅", "elegant", "refined", "premium", "editorial", "graceful"],
    "温暖": ["温暖", "warm", "friendly", "soft", "cream", "terracotta", "ivory"],
    "友好": ["友好", "friendly", "warm", "playful", "approachable", "rounded"],
    "活泼": ["活泼", "playful", "vibrant", "colorful", "lively", "fun", "friendly"],
    "多彩": ["多彩", "colorful", "vibrant", "playful", "multi"],
    "渐变": ["渐变", "gradient", "vibrant", "glow", "colorful"],
    "圆角": ["圆角", "rounded", "radius", "pill", "soft", "friendly"],
    "柔和": ["柔和", "soft", "subtle", "gentle", "muted"],
    "黑白": ["黑白", "monochrome", "black", "white", "grayscale", "greyscale"],
    "单色": ["单色", "monochrome", "black", "white", "minimal"],
    "红": ["红", "red", "crimson", "signal"],
    "橙": ["橙", "orange", "terracotta", "amber", "warm"],
    "黄": ["黄", "yellow", "gold", "amber"],
    "绿": ["绿", "green", "emerald", "lime", "mint"],
    "蓝": ["蓝", "blue", "navy", "cobalt", "azure"],
    "紫": ["紫", "purple", "violet", "indigo", "lavender"],
    "金融": ["金融", "fintech", "finance", "banking", "payment", "支付", "trading"],
    "支付": ["支付", "payment", "checkout", "fintech", "billing", "stripe"],
    "银行": ["银行", "banking", "fintech", "finance", "bank"],
    "交易": ["交易", "trading", "exchange", "market", "crypto"],
    "加密": ["加密", "crypto", "web3", "blockchain", "token", "exchange"],
    "数据": ["数据", "data", "dashboard", "analytics", "dense", "metrics", "table"],
    "数据密集": ["数据", "data", "dashboard", "dense", "metrics", "density"],
    "仪表盘": ["仪表盘", "dashboard", "analytics", "monitoring", "metrics", "panel"],
    "开发者": ["开发者", "developer", "devtools", "dev", "engineering", "code", "sdk", "api"],
    "开发工具": ["开发者", "developer", "devtools", "code", "editor", "ide", "cli"],
    "文档": ["文档", "docs", "documentation", "knowledge", "reading", "reference"],
    "博客": ["博客", "blog", "editorial", "writing", "article", "content"],
    "媒体": ["媒体", "media", "editorial", "news", "magazine", "publication"],
    "编辑": ["编辑", "editorial", "magazine", "news", "newspaper", "typography"],
    "杂志": ["杂志", "magazine", "editorial", "print", "newspaper", "publication"],
    "报纸": ["报纸", "newspaper", "editorial", "print", "news"],
    "企业": ["企业", "enterprise", "b2b", "corporate", "institutional", "business"],
    "saas": ["saas", "b2b", "platform", "software", "product", "tool"],
    "效率": ["效率", "productivity", "tool", "workspace", "saas", "workflow"],
    "协作": ["协作", "collaboration", "workspace", "team", "canvas", "whiteboard"],
    "音乐": ["音乐", "music", "audio", "sound", "streaming", "spotify"],
    "音频": ["音频", "audio", "music", "sound", "voice", "waveform"],
    "视频": ["视频", "video", "film", "cinematic", "media", "runway"],
    "电影": ["电影", "cinematic", "film", "dramatic", "theatrical", "cinema"],
    "电影感": ["电影", "cinematic", "film", "dramatic", "theatrical", "cinema"],
    "游戏": ["游戏", "gaming", "game", "playstation", "console", "entertainment"],
    "电商": ["电商", "ecommerce", "retail", "shop", "shopify", "commerce"],
    "零售": ["零售", "retail", "ecommerce", "shop", "brand", "store"],
    "汽车": ["汽车", "automotive", "car", "vehicle", "auto", "mobility"],
    "航天": ["航天", "space", "aerospace", "rocket", "frontier"],
    "旅行": ["旅行", "travel", "booking", "stay", "airbnb", "hospitality"],
    "医疗": ["医疗", "health", "medical", "clinical", "care"],
    "教育": ["教育", "education", "learning", "course", "teaching"],
    "新闻": ["新闻", "news", "editorial", "journalism", "media"],
    "设计": ["设计", "design", "creative", "tool", "portfolio", "studio"],
    "创意": ["创意", "creative", "agency", "studio", "art", "expressive"],
    "终端": ["终端", "terminal", "cli", "monospace", "developer", "command"],
    "代码": ["代码", "code", "developer", "editor", "monospace", "syntax"],
    "衬线": ["衬线", "serif", "editorial", "literary", "print", "book"],
    "等宽": ["等宽", "monospace", "mono", "terminal", "code"],
    "奶油": ["奶油", "cream", "warm", "ivory", "paper", "oat"],
    "黑": ["黑", "black", "dark", "monochrome", "noir"],
    "白": ["白", "white", "light", "clean", "paper"],
    "彩色": ["彩色", "colorful", "vibrant", "playful", "rainbow"],
    "大胆": ["大胆", "bold", "brutalist", "loud", "striking", "expressive"],
    "复古": ["复古", "retro", "vintage", "nostalgic", "classic"],
    "手作": ["手作", "handmade", "organic", "craft", "textured"],
    "有机": ["有机", "organic", "natural", "earthy", "soft"],
    "自然": ["自然", "nature", "organic", "earthy", "green"],
    "力量": ["力量", "power", "energy", "bold", "performance", "muscular"],
    "速度": ["速度", "speed", "racing", "performance", "fast"],
    "家居": ["家居", "furniture", "home", "interior", "lifestyle"],
    "健康": ["健康", "health", "wellness", "fitness", "care"],
}

MUTED_HINTS = ("muted", "subtle", "secondary", "tertiary", "disabled", "placeholder", "caption", "hint", "whisper", "dust", "faded", "low-contrast")


class DesignSystemError(Exception):
    """可读的业务错误（CLI 转成退出码 2）。"""


def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 颜色与对比度（纯函数）
# ---------------------------------------------------------------------------

NAMED_COLORS = {
    "black": (0, 0, 0, 1.0), "white": (255, 255, 255, 1.0), "transparent": (0, 0, 0, 0.0),
    "red": (255, 0, 0, 1.0), "green": (0, 128, 0, 1.0), "blue": (0, 0, 255, 1.0),
    "gray": (128, 128, 128, 1.0), "grey": (128, 128, 128, 1.0), "silver": (192, 192, 192, 1.0),
    "navy": (0, 0, 128, 1.0), "teal": (0, 128, 128, 1.0), "orange": (255, 165, 0, 1.0),
    "purple": (128, 0, 128, 1.0), "maroon": (128, 0, 0, 1.0), "olive": (128, 128, 0, 1.0),
    "yellow": (255, 255, 0, 1.0), "lime": (0, 255, 0, 1.0), "aqua": (0, 255, 255, 1.0),
    "fuchsia": (255, 0, 255, 1.0), "cyan": (0, 255, 255, 1.0), "magenta": (255, 0, 255, 1.0),
}


def parse_color(value: str):
    """解析 CSS 颜色为 (r, g, b, a)，r/g/b 为 0-255 浮点，a 为 0-1；失败抛 ValueError。"""
    if not isinstance(value, str):
        raise ValueError("颜色必须是字符串")
    s = value.strip().lower()
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
        if len(h) == 8:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16) / 255.0)
        raise ValueError("HEX 颜色必须是 3/4/6/8 位: %r" % value)
    m = re.match(r"^rgba?\((.+)\)$", s)
    if m:
        inner = m.group(1).replace("/", " ").replace(",", " ")
        parts = [p for p in inner.split() if p]
        if len(parts) not in (3, 4):
            raise ValueError("rgb()/rgba() 需要 3 或 4 个分量: %r" % value)
        rgb = []
        for p in parts[:3]:
            if p.endswith("%"):
                rgb.append(max(0.0, min(255.0, float(p[:-1]) * 2.55)))
            else:
                rgb.append(max(0.0, min(255.0, float(p))))
        alpha = 1.0
        if len(parts) == 4:
            a = parts[3]
            alpha = max(0.0, min(1.0, float(a[:-1]) / 100.0 if a.endswith("%") else float(a)))
        return (rgb[0], rgb[1], rgb[2], alpha)
    raise ValueError("无法解析颜色（支持 #hex / rgb() / rgba() / 常见色名）: %r" % value)


def composite_over(fg, bg):
    """把可能带透明度的 fg 合成到不透明背景 bg 上，返回不透明 (r,g,b,1)。"""
    a = fg[3]
    if a >= 1.0:
        return (fg[0], fg[1], fg[2], 1.0)
    return (
        fg[0] * a + bg[0] * (1 - a),
        fg[1] * a + bg[1] * (1 - a),
        fg[2] * a + bg[2] * (1 - a),
        1.0,
    )


def relative_luminance(rgb):
    """WCAG 2.x 相对亮度。rgb 为 0-255 的 (r,g,b[,a])。"""
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2])


def contrast_ratio(fg, bg):
    """返回 fg 与 bg 的 WCAG 对比度（1-21）；支持带 alpha 的颜色（按白底/互为背景合成）。"""
    f = parse_color(fg) if isinstance(fg, str) else tuple(fg)
    b = parse_color(bg) if isinstance(bg, str) else tuple(bg)
    if b[3] < 1.0:
        b = composite_over(b, (255.0, 255.0, 255.0, 1.0))
    if f[3] < 1.0:
        f = composite_over(f, b)
    l1, l2 = relative_luminance(f), relative_luminance(b)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def grade_contrast(ratio, level="normal"):
    """返回 (AA 是否通过, AAA 是否通过)；level: normal / large / ui。"""
    if level == "normal":
        return ratio + 1e-9 >= 4.5, ratio + 1e-9 >= 7.0
    return ratio + 1e-9 >= 3.0, ratio + 1e-9 >= 4.5


def parse_pair_spec(spec: str):
    """解析 '名称=#fg,#bg' 或 '#fg,#bg' → (name, fg, bg)。"""
    name = ""
    body = spec.strip()
    if "=" in body:
        name, body = body.split("=", 1)
        name = name.strip()
    parts = [p.strip() for p in body.split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError("--pair 格式应为 名称=前景,背景（如 正文=#111111,#ffffff）: %r" % spec)
    return (name or "pair", parts[0], parts[1])


# ---------------------------------------------------------------------------
# 品牌目录与参考文件解析
# ---------------------------------------------------------------------------

def _clean_md(text: str) -> str:
    text = re.sub(BT + r"([^" + BT + r"]*)" + BT, r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    return text.strip()


def load_catalog() -> dict:
    """解析 references/brand-catalog.md 中的分类表，返回 {brand_id: entry}（保持文件顺序）。"""
    if not CATALOG_FILE.is_file():
        raise DesignSystemError("找不到品牌目录: %s" % CATALOG_FILE)
    text = CATALOG_FILE.read_text(encoding="utf-8")
    entries = {}
    category = None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            category = m.group(1).strip()
            continue
        if not category or not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        if re.fullmatch(r"[-:\s]+", cells[0]) or cells[0] in ("品牌", "Brand", "名称"):
            continue
        m = re.search(BT + r"([a-z0-9][a-z0-9.\-]+)" + BT, cells[1])
        if not m:
            continue
        bid = m.group(1)
        entries[bid] = {
            "id": bid,
            "name": _clean_md(cells[0]),
            "category": category,
            "style": _clean_md(cells[2]),
            "scenarios": _clean_md(cells[3]),
            "file": "references/brands/%s.md" % bid,
        }
    if not entries:
        raise DesignSystemError("品牌目录为空或格式无法解析: %s" % CATALOG_FILE)
    return entries


def brand_path(brand_id: str) -> Path:
    return BRAND_DIR / ("%s.md" % brand_id)


def read_brand(brand_id: str) -> str:
    p = brand_path(brand_id)
    if not p.is_file():
        raise DesignSystemError("品牌参考文件不存在: references/brands/%s.md" % brand_id)
    return p.read_text(encoding="utf-8")


def split_sections(md: str):
    """按二级标题 '## ' 切分，返回 [(title, body)]。"""
    parts = re.split(r"^##\s+(.+?)\s*$", md, flags=re.M)
    out = []
    for i in range(1, len(parts), 2):
        out.append((parts[i].strip(), parts[i + 1].strip()))
    return out


def split_h3(body: str):
    """按三级标题 '### ' 切分，返回 [(title, content)]。"""
    parts = re.split(r"^###\s+(.+?)\s*$", body, flags=re.M)
    return [(parts[i].strip(), parts[i + 1].strip()) for i in range(1, len(parts), 2)]


def classify_heading(title: str):
    """把章节标题映射到规范 key（theme/colors/typography/components/layout/depth/motion/do/responsive/prompt/extra）。"""
    t = re.sub(r"^\s*\d+[.、)]\s*", "", title).strip().lower()
    if any(k in t for k in ("do's and don", "do and don", "dos and don", "do / don", "do & don", "do's & don", "设计护栏", "护栏", "应做与不应", "禁忌", "设计禁区", "do/don't")):
        return "do"
    if any(k in t for k in ("visual theme", "atmosphere", "视觉主题", "主题与氛围", "氛围")):
        return "theme"
    if any(k in t for k in ("color palette", "colour palette", "colors", "色彩", "色板", "颜色体系", "配色")):
        return "colors"
    if any(k in t for k in ("typography", "字体", "排印", "排版")):
        return "typography"
    if any(k in t for k in ("component", "组件")):
        return "components"
    if any(k in t for k in ("layout", "布局", "间距", "栅格")):
        return "layout"
    if any(k in t for k in ("depth", "elevation", "shadow", "阴影", "深度", "层级")):
        return "depth"
    if any(k in t for k in ("motion", "动效", "动画", "interaction", "交互")):
        return "motion"
    if any(k in t for k in ("responsive", "响应式", "断点")):
        return "responsive"
    if any(k in t for k in ("agent prompt", "prompt guide", "提示指南", "落地指南", "agent 指南", "agent指南", "实施指南", "直接可用")):
        return "prompt"
    return "extra"


def find_section(sections, key):
    for title, body in sections:
        if classify_heading(title) == key:
            return title, body
    return None, ""


def extract_palette(color_body: str):
    """从 Color Palette & Roles 章节提取 [{'name','hex','role'}]（只取 HEX 项；rgba/var 不导出）。"""
    items = []
    pattern = re.compile(r"^\s*[-*]\s+\*\*(.+?)\*\*\s*\(\s*" + BT + r"(#[0-9A-Fa-f]{3,8})" + BT + r"(?:\s*/\s*" + BT + r"(#[0-9A-Fa-f]{3,8})" + BT + r")?\s*\)\s*[:：]?\s*(.*)$", re.M)
    for m in pattern.finditer(color_body):
        name = m.group(1).strip()
        role = m.group(4).strip()
        items.append({"name": name, "hex": m.group(2).strip(), "role": role})
        if m.group(3):
            items.append({"name": name + " (alt)", "hex": m.group(3).strip(), "role": role})
    if len(items) < 2:
        for m in re.finditer(r"\*\*(.+?)\*\*[^\n]*?" + BT + r"(#[0-9A-Fa-f]{3,8})" + BT, color_body):
            name, hexv = m.group(1).strip(), m.group(2).strip()
            if any(it["name"] == name and it["hex"].lower() == hexv.lower() for it in items):
                continue
            items.append({"name": name, "hex": hexv, "role": ""})
    if not items:
        for hexv in re.findall(BT + r"(#[0-9A-Fa-f]{3,8})" + BT, color_body):
            if not any(it["hex"].lower() == hexv.lower() for it in items):
                items.append({"name": "Color %d" % (len(items) + 1), "hex": hexv, "role": ""})
    seen = set()
    out = []
    for it in items:
        k = (it["name"].lower(), it["hex"].lower())
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def slugify(name: str, fallback: str = "color") -> str:
    s = name.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "c-" + s
    return s


def palette_tokens(palette):
    """把色板转为 CSS token 列表 [{'var','value','name','role'}]。"""
    out, used = [], {}
    for it in palette:
        base = slugify(it["name"], "color-%d" % (len(out) + 1))
        var = "--color-" + base
        if var in used:
            used[var] += 1
            var = "%s-%d" % (var, used[var])
        else:
            used[var] = 1
        out.append({"var": var, "value": it["hex"], "name": it["name"], "role": it.get("role", "")})
    return out


def _sub_block(body: str, keywords):
    """返回 body 中第一个标题包含任一 keyword 的 ### 子块 (title, content)；找不到返回 ('', '')。"""
    for title, content in split_h3(body):
        tl = title.lower()
        if any(k.lower() in tl for k in keywords):
            return title, content
    return "", ""


def _first_table(text: str):
    lines = [l.rstrip() for l in text.splitlines()]
    table = []
    for line in lines:
        if line.strip().startswith("|"):
            table.append(line)
        elif table:
            break
    return "\n".join(table)


def _bullets(text: str, limit: int = 20):
    out = []
    for m in re.finditer(r"^\s*[-*]\s+(.+?)\s*$", text, re.M):
        item = m.group(1).strip()
        if item and item not in out:
            out.append(item)
        if len(out) >= limit:
            break
    return out


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    nl = cut.rfind("\n")
    if nl > limit * 0.5:
        cut = cut[:nl]
    return cut.rstrip() + "\n…（完整内容见品牌参考对应章节）"


def extract_typography(typo_body: str):
    """返回 (fonts_block, hierarchy_table)。"""
    ftitle, fonts = _sub_block(typo_body, ["font family", "font:", "typeface", "fonts", "font "])
    if not fonts:
        blocks = split_h3(typo_body)
        if blocks:
            ftitle, fonts = blocks[0]
        else:
            fonts = typo_body
    fonts_text = ("### %s\n%s" % (ftitle, fonts.strip())) if ftitle else fonts.strip()
    htitle, hier = _sub_block(typo_body, ["hierarchy", "type scale", "scale"])
    table = _first_table(hier) if hier else ""
    if not table:
        table = _first_table(typo_body)
    return _clip(fonts_text, 1600), table


def extract_layout_blocks(layout_body: str):
    """返回 (spacing_text, grid_text, radius_text)。"""
    blocks = []
    for keys, limit in ((["spacing"], 900), (["grid", "container", "max width", "max-width"], 500), (["radius"], 700)):
        title, content = _sub_block(layout_body, keys)
        if not content:
            hits = [l.strip() for l in layout_body.splitlines()
                    if any(k in l.lower() for k in keys) and l.strip() and not l.strip().startswith("|")]
            blocks.append(_clip("\n".join(hits[:8]), limit))
        else:
            blocks.append(_clip("### %s\n%s" % (title, content.strip()), limit))
    return tuple(blocks)


def extract_depth(depth_body: str):
    """提取层级/阴影表的表格或关键行。"""
    head = re.split(r"^###\s", depth_body, maxsplit=1, flags=re.M)[0].strip()
    table = _first_table(head)
    if table:
        return _clip(table, 1400)
    hits = []
    for l in depth_body.splitlines():
        s = l.strip()
        if s and re.search(r"rgba?\(|box-shadow|shadow|inset", s, re.I) and s not in hits:
            hits.append(s)
        if len(hits) >= 8:
            break
    return _clip("\n".join(hits), 1000)


def extract_guardrails(do_body: str):
    """返回 (do_items, dont_items)。"""
    do_items, dont_items = [], []
    for title, content in split_h3(do_body):
        tl = title.strip().lower()
        items = [re.sub(r"\s+", " ", b.strip()) for b in re.findall(r"^\s*[-*]\s+(.+)$", content, re.M)]
        head_tl = tl.split(":")[0].strip()
        if head_tl.startswith("don") or head_tl.startswith("禁") or head_tl.startswith("不可") or head_tl.startswith("不要"):
            if not items:
                m = re.match(r"^(?:don['’]?t|don’t|禁|不可|不要)\s*[:：]\s*(.+)$", title, re.I)
                items = [m.group(1).strip()] if m else []
            dont_items.extend(items)
        elif tl.startswith("do") or tl.startswith("应") or tl.startswith("必须"):
            if not items:
                m = re.match(r"^(?:do|应|必须)\s*[:：]\s*(.+)$", title, re.I)
                items = [m.group(1).strip()] if m else []
            do_items.extend(items)
    if not do_items and not dont_items:
        m = re.search(r"\*\*Do(?:'s)?\*\*\s*[:：]?\s*\n((?:\s*[-*].+\n?)+)", do_body)
        if m:
            do_items = re.findall(r"^\s*[-*]\s+(.+)$", m.group(1), re.M)
        m = re.search(r"\*\*Don['’]?t(?:'s)?\*\*\s*[:：]?\s*\n((?:\s*[-*].+\n?)+)", do_body)
        if m:
            dont_items = re.findall(r"^\s*[-*]\s+(.+)$", m.group(1), re.M)
    do_items = [re.sub(r"\s+", " ", x).strip() for x in do_items if x.strip()]
    dont_items = [re.sub(r"\s+", " ", x).strip() for x in dont_items if x.strip()]
    return do_items[:12], dont_items[:12]


def _is_muted(hay: str) -> bool:
    return any(k in hay for k in MUTED_HINTS)


def pick_contrast_pairs(palette):
    """从品牌色板中保守挑选 1-3 对可验证的前景/背景组合，返回 [{'name','fg','bg','min'}]。"""
    usable = []
    for it in palette:
        try:
            c = parse_color(it["hex"])
        except ValueError:
            continue
        if c[3] < 0.95:
            continue
        usable.append((it, c))
    if len(usable) < 2:
        return []

    def bg_score(it):
        hay = (it["name"] + " " + it.get("role", "")).lower()
        score = 0
        if "page background" in hay or "page bg" in hay:
            score += 6
        if "canvas" in hay:
            score += 5
        if re.search(r"\bpage\b", hay):
            score += 3
        if "background" in hay or "底" in hay:
            score += 2
        if "surface" in hay:
            score += 1
        if any(k in it["name"].lower() for k in ("background", "canvas", "page", "base", "paper", "void", "shell")):
            score += 2
        if any(k in hay for k in ("border", "shadow", "gradient", "overlay", "badge", "hover", "disabled", "focus", "placeholder")):
            score -= 4
        return score

    bg_candidates = sorted(usable, key=lambda p: (-bg_score(p[0]), usable.index(p)))
    bg = bg_candidates[0][0]

    def text_score(it):
        hay = (it["name"] + " " + it.get("role", "")).lower()
        if _is_muted(hay):
            return -10
        score = 0
        if any(k in it["name"].lower() for k in ("text", "heading", "headline", "body", "ink", "foreground", "copy", "title", "content", "字")):
            score += 4
        if any(k in hay for k in ("text color", "heading", "headline", "body text", "primary text", "正文", "标题", "ink", "foreground")):
            score += 3
        if any(k in it["name"].lower() for k in ("primary", "main")):
            score += 1
        if any(k in hay for k in ("accent", "link", "success", "error", "warning", "brand", "cta", "button", "badge", "border", "shadow", "icon", "decorat", "gradient")):
            score -= 3
        return score

    pairs, used_fg = [], set()
    text_candidates = sorted([p for p in usable if p[0]["hex"].lower() != bg["hex"].lower()],
                             key=lambda p: (-text_score(p[0]), usable.index(p)))
    for it, c in text_candidates[:8]:
        if it["hex"].lower() in used_fg:
            continue
        ratio = contrast_ratio(it["hex"], bg["hex"])
        if ratio + 1e-9 >= 4.5:
            pairs.append({"name": "%s / %s" % (it["name"], bg["name"]), "fg": it["hex"], "bg": bg["hex"], "min": 4.5})
            used_fg.add(it["hex"].lower())
        elif ratio + 1e-9 >= 3.0 and len(pairs) < 2:
            pairs.append({"name": "%s / %s（仅大字或 UI 图形）" % (it["name"], bg["name"]), "fg": it["hex"], "bg": bg["hex"], "min": 3.0})
            used_fg.add(it["hex"].lower())
        if len(pairs) >= 3:
            break
    if not pairs:
        best = None
        for it, c in usable:
            if it["hex"].lower() == bg["hex"].lower():
                continue
            ratio = contrast_ratio(it["hex"], bg["hex"])
            if best is None or ratio > best[0]:
                best = (ratio, it)
        if best and best[0] + 1e-9 >= 3.0:
            it = best[1]
            pairs.append({"name": "%s / %s" % (it["name"], bg["name"]), "fg": it["hex"], "bg": bg["hex"], "min": 4.5 if best[0] >= 4.5 else 3.0})
    return pairs


def analyze_brand(brand_id: str, catalog=None):
    """返回品牌的结构化分析结果（供 show / tokens / scaffold 复用）。"""
    catalog = catalog if catalog is not None else load_catalog()
    if brand_id not in catalog:
        raise DesignSystemError("未知品牌 id: %r" % brand_id)
    meta = dict(catalog[brand_id])
    md = read_brand(brand_id)
    sections = split_sections(md)
    theme_title, theme_body = find_section(sections, "theme")
    color_title, color_body = find_section(sections, "colors")
    typo_title, typo_body = find_section(sections, "typography")
    comp_title, comp_body = find_section(sections, "components")
    layout_title, layout_body = find_section(sections, "layout")
    depth_title, depth_body = find_section(sections, "depth")
    do_title, do_body = find_section(sections, "do")
    resp_title, resp_body = find_section(sections, "responsive")
    prompt_title, prompt_body = find_section(sections, "prompt")
    extras = [(t, b) for t, b in sections if classify_heading(t) == "extra"]
    palette = extract_palette(color_body)
    fonts_text, hierarchy = extract_typography(typo_body)
    spacing_text, grid_text, radius_text = extract_layout_blocks(layout_body)
    depth_text = extract_depth(depth_body)
    if not depth_text:
        # 少数品牌（如 webflow）把 Shadows 写在 §2 或其他章节；从全文回退抓取真实阴影值
        hits = []
        for line in md.splitlines():
            s = line.strip()
            if s and re.search(r"rgba?\([^)]*\)\s*\d+px|box-shadow|shadow", s, re.I) and s not in hits:
                hits.append(s)
            if len(hits) >= 6:
                break
        depth_text = _clip("\n".join(hits), 1000)
    do_items, dont_items = extract_guardrails(do_body)
    comp_headings = [t for t, _ in split_h3(comp_body)][:10]
    theme_paras = [p.strip() for p in re.split(r"\n\s*\n", theme_body) if p.strip()]
    first_para = theme_paras[0] if theme_paras else ""
    key_chars = _bullets(theme_body, limit=8)
    return {
        "meta": meta,
        "sections": sections,
        "theme": {"title": theme_title, "first_para": first_para, "key_chars": key_chars},
        "colors": {"title": color_title, "body": color_body, "palette": palette},
        "typography": {"title": typo_title, "fonts": fonts_text, "hierarchy": hierarchy},
        "components": {"title": comp_title, "body": comp_body, "headings": comp_headings},
        "layout": {"title": layout_title, "spacing": spacing_text, "grid": grid_text, "radius": radius_text},
        "depth": {"title": depth_title, "text": depth_text},
        "guardrails": {"title": do_title, "do": do_items, "dont": dont_items},
        "responsive": {"title": resp_title, "body": resp_body},
        "prompt": {"title": prompt_title, "body": prompt_body},
        "extras": extras,
    }


def resolve_brand(query: str, catalog) -> str:
    q = (query or "").strip().lower()
    if not q:
        raise DesignSystemError("品牌名不能为空")
    if q in catalog:
        return q
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    nq = norm(q)
    for bid, e in catalog.items():
        if norm(bid) == nq or norm(e["name"]) == nq:
            return bid
    matches = [bid for bid in catalog if bid.startswith(q) or norm(catalog[bid]["name"]).startswith(nq)]
    if len(matches) == 1:
        return matches[0]
    matches = [bid for bid in catalog if q in bid or q in norm(catalog[bid]["name"])]
    if len(matches) == 1:
        return matches[0]
    close = difflib.get_close_matches(q, list(catalog.keys()) + [e["name"] for e in catalog.values()], n=5, cutoff=0.4)
    hint = (" 你是不是想找: " + ", ".join(dict.fromkeys(close))) if close else " 可运行 list 查看全部品牌。"
    raise DesignSystemError("找不到品牌 %r。%s" % (query, hint))


def read_workspace_file(path: str) -> Path:
    """限制输入为工作区（cwd）内的相对路径。"""
    if not path or not isinstance(path, str):
        raise DesignSystemError("路径不能为空")
    p = Path(path)
    if p.is_absolute() or any(part == ".." for part in p.parts):
        raise DesignSystemError("路径必须是工作区内的相对路径（不允许绝对路径或 ..）: %r" % path)
    return p


# ---------------------------------------------------------------------------
# search 打分
# ---------------------------------------------------------------------------

def _expand_query(tokens):
    """返回 [(原词, [候选词...])]。"""
    out = []
    for tok in tokens:
        low = tok.lower().strip()
        if not low:
            continue
        alts = [low]
        for k, vals in SYNONYMS.items():
            kl = k.lower()
            if low == kl or low in kl or kl in low:
                for v in vals:
                    if v.lower() not in alts:
                        alts.append(v.lower())
            if low != kl and kl in low and kl not in alts:
                alts.append(kl)
        out.append((low, alts))
    return out


def _tokenize(query: str):
    raw = re.split(r"[\s,，、;；/|+]+", (query or "").strip())
    return [t for t in raw if t]


def search_brands(query: str, catalog, limit: int = 5, category: str = ""):
    """离线打分检索；返回 [{'id','name','category','style','scenarios','score','matched'}]。"""
    tokens = _expand_query(_tokenize(query))
    if not tokens:
        raise DesignSystemError("搜索关键词不能为空（示例: search 暗色 科技感）")
    results = []
    cat_filter = (category or "").strip().lower()
    for bid, e in catalog.items():
        if cat_filter and cat_filter not in e["category"].lower() and cat_filter not in bid.lower():
            continue
        name_l = e["name"].lower()
        id_l = bid.lower()
        style_l = e["style"].lower()
        scen_l = e["scenarios"].lower()
        cat_l = e["category"].lower()
        try:
            content_l = read_brand(bid).lower()
        except DesignSystemError:
            content_l = ""
        score = 0
        matched = []
        for low, alts in tokens:
            best = 0.0
            for i, alt in enumerate(alts):
                weight = 1.0 if i == 0 else 0.75
                s = 0.0
                if alt == id_l or alt == name_l:
                    s = 12.0
                elif alt in name_l:
                    s = 8.0
                elif alt in style_l:
                    s = 6.0
                elif alt in scen_l:
                    s = 5.0
                elif alt in cat_l:
                    s = 4.0
                elif alt in content_l:
                    s = min(2.0, 0.5 + content_l.count(alt) * 0.25)
                s *= weight
                if s > best:
                    best = s
            if best > 0:
                score += best
                matched.append(low)
        if score > 0:
            results.append({
                "id": bid, "name": e["name"], "category": e["category"], "style": e["style"],
                "scenarios": e["scenarios"], "score": round(score, 2), "matched": matched,
            })
    results.sort(key=lambda r: (-r["score"], r["id"]))
    return results[: max(0, limit)]


# ---------------------------------------------------------------------------
# scaffold / validate
# ---------------------------------------------------------------------------

def _md_escape_cell(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("|", "\\|")).strip()


def _code_span(text: str) -> str:
    return BT + text.replace(BT, "'") + BT


def build_design_md(brand_id: str, project: str, brief: str = "", catalog=None) -> str:
    """基于品牌参考生成项目 DESIGN.md 骨架（中文结构 + 自动提取的真实 token）。"""
    a = analyze_brand(brand_id, catalog)
    e = a["meta"]
    project = (project or "").strip() or ("%s 风格项目" % e["name"])
    palette = a["colors"]["palette"]
    tokens = palette_tokens(palette)
    pairs = pick_contrast_pairs(palette)
    ref = "references/brands/%s.md" % brand_id
    lines = []
    A = lines.append
    Q = BT  # 行内代码

    A("# %s 设计规范（DESIGN.md）" % project)
    A("")
    A("> 灵感来源：**%s**（%s，%s）。本文件由 %sdesign_system.py scaffold%s 生成，是 **%s** 的唯一设计事实源。" % (e["name"], _code_span(brand_id), e["category"], Q, Q, project))
    A("> 使用边界：只提取可迁移的规则（色板、字体角色、间距、圆角、层级、组件约束与设计护栏），**不复制**原品牌的商标、Logo、专有字体文件、摄影素材或整站版式；正文中的品牌名仅作为风格参照。")
    A("> 深读参考：%s%s%s（随 design-system 技能解压；用 %sshow %s --section N%s 查看单章）。" % (Q, ref, Q, Q, brand_id, Q))
    A("")
    A("## 0. 项目上下文与使用契约")
    A("")
    A("- 项目：**%s**。默认场景：%s。" % (project, e["scenarios"] or "通用界面"))
    if brief.strip():
        A("- 项目 brief：%s" % re.sub(r"\s+", " ", brief.strip()))
    A("- 气质基线：%s。" % e["style"])
    A("- **唯一事实源**：页面中的颜色、字体角色、字号、间距、圆角、阴影与动效只能取自本文件，或由本文件 token 派生；新增/变更先改本文件再改页面。")
    A("- **落地路径**：先按 §1 确定版式方向与签名元素 → 用 §2 的 %s--color-*%s 建立 %s:root%s → 套 §3–§7 的排印、间距、圆角、阴影、动效 → 按 §8 护栏自检 → 用 §9 的断点做响应式 → 以 §10 清单验收。" % (Q, Q, Q, Q))
    A("- **字体策略**：参考中的品牌专有字体只作为角色名与气质依据；实际落地使用参考给出的开源替代/系统 fallback，不下载、不分发未授权字体文件。")
    A("")

    A("## 1. 视觉主题与氛围")
    A("")
    first = a["theme"]["first_para"]
    if first:
        A(_clip(first, 900))
        A("")
    if a["theme"]["key_chars"]:
        A("**关键特征（摘自参考）：**")
        A("")
        for b in a["theme"]["key_chars"]:
            A("- %s" % b)
        A("")
    A("**本项目落地：** 把上述气质收敛为一条主线（一个签名元素 + 一套克制的配色与字体层级），先服务「%s」场景；不要把参考网站的版式或图片原样搬来。" % (e["scenarios"] or project))
    A("")

    A("## 2. 色彩体系与角色")
    A("")
    A("### 2.1 Token 速查（落地必须使用这些命名与色值）")
    A("")
    A("| CSS Token | 色值 | 来源名称 | 角色 |")
    A("|---|---|---|---|")
    for t in tokens:
        A("| %s | %s | %s | %s |" % (_code_span(t["var"]), _code_span(t["value"]), _md_escape_cell(t["name"]), _md_escape_cell(_clip(t["role"], 150).replace("\n", " "))))
    A("")
    A("> 用法：%s--color-*%s 是原始色板；页面中通过 %s:root { --color-xxx: #hex; }%s 引用，再派生 %s--surface%s、%s--text%s、%s--border%s 等语义别名，但不得引入本表之外的新 HEX（中性色/透明叠加除外）。" % (Q, Q, Q, Q, Q, Q, Q, Q, Q, Q))
    A("")
    A("### 2.2 对比度基线（guncat-contrast）")
    A("")
    A(BT * 3 + "guncat-contrast")
    A(json.dumps(pairs, ensure_ascii=False, indent=2))
    A(BT * 3)
    A("")
    if pairs:
        A("> 上表由工具按色板名称保守挑选并已验算 ≥ 声明的最低对比度；未列入的组合在页面中使用前先运行：%spython3 .skills/design-system/scripts/design_system.py contrast --pair \"名称=前景,背景\"%s。" % (Q, Q))
    else:
        A("> 未能从色板自动挑出可验证的前景/背景组合；请手工挑选正文色与背景色并用 %scontrast%s 子命令验算后补入上表。" % (Q, Q))
    A("> 红线：正文 ≥ 4.5:1；≥ 24px 常规或 ≥ 18.66px 粗体的大字 ≥ 3:1；低对比的品牌色只用于装饰、大字或图形，不用于正文与小字号。")
    A("")

    A("## 3. 字体排印")
    A("")
    A("### 3.1 字体角色与替代策略")
    A("")
    if a["typography"]["fonts"]:
        A(_clip(a["typography"]["fonts"], 1800))
    else:
        A("- 参考未提供结构化字体段；按品牌参考 §3 的 Primary / Fallback 设定字体角色与回退栈。")
    A("")
    A("**落地替代**：品牌专有字体不随项目分发。标题/正文/等宽/强调各有角色；CJK 页面必须补中文 fallback（如 \"PingFang SC\", \"Microsoft YaHei\", \"Noto Sans SC\"），并保留英文参考中的开源替代与 sans-serif / serif / monospace 终止项。CSS 必须写完整 fallback 栈，外部字体加载失败时页面仍成立。")
    A("")
    A("### 3.2 字号与层级（参考）")
    A("")
    if a["typography"]["hierarchy"]:
        A(_clip(a["typography"]["hierarchy"], 2400))
    else:
        A("> 参考未提供层级表；按 §3.1 的字体角色设定 1.25–1.33 的模数比例，正文 16px、行高 1.5–1.7。")
    A("")
    A("**落地纪律**：桌面大字号必须用 %sclamp()%s 收敛到移动端（如 %sclamp(2rem, 5vw + 1rem, 4.5rem)%s）；正文不小于 14px（中文建议 15–17px，行高 1.6–1.8）；数据表格数字启用 %sfont-variant-numeric: tabular-nums%s；展示字重/字距严格按参考，不用 %sfont-weight: 700%s 到处救场。" % (Q, Q, Q, Q, Q, Q, Q, Q))
    A("")

    A("## 4. 组件样式")
    A("")
    if a["components"]["headings"]:
        A("**参考覆盖的组件清单（逐项到 %s%s%s §4 核对具体值）：** %s。" % (Q, ref, Q, "、".join(a["components"]["headings"])))
        A("")
    A("| 组件 | 本项目落地要求 |")
    A("|---|---|")
    A("| 主按钮 | 使用 §2 中已验证 ≥ 4.5:1 的 CTA 配色；圆角/内边距/字重取自 §5 与参考 §4；hover 变深或抬升一级阴影，不改变尺寸布局 |")
    A("| 次按钮 / 幽灵按钮 | 与主按钮同高同圆角；描边用 §2 色板或语义边框色；hover/focus 有可见反馈 |")
    A("| 卡片 / 容器 | 表面色、边框、圆角、阴影按 §2/§5/§6；静态卡片优先边框或表面色差，不滥用阴影 |")
    A("| 输入框 / 表单 | 使用 §2 的文本与边框 token；label 与输入框关联；focus-visible 有 2px 高对比焦点环；错误信息文字+图标双编码 |")
    A("| 导航 | 桌面横向、移动端折叠；当前项有 %saria-current%s；不隐藏核心 CTA；滚动吸顶不加厚重阴影 |" % (Q, Q))
    A("| 徽章 / 标签 / 提示 | 小字号必须满足 ≥ 4.5:1 或仅作装饰；颜色语义一致（成功/警告/错误不混用） |")
    A("")
    A("**交互状态红线**：每个可交互控件实现 default / hover / focus-visible / active / disabled；点击目标 ≥ 44×44px；焦点样式不可用 %soutline: none%s 抹掉；按钮文案用动词，点击后结果与文案一致；不制作无行为的僵尸按钮。具体按钮色值、圆角、内边距、边框与 hover 规则以 %s%s%s §4 为准，与本文件 token 冲突时以 §2/§5/§6 为准。" % (Q, Q, Q, ref, Q))
    A("")

    A("## 5. 布局与间距")
    A("")
    if a["layout"]["spacing"]:
        A("**间距（摘自参考）：**")
        A("")
        A(a["layout"]["spacing"])
        A("")
    else:
        A("**间距基线**：以 4px 或 8px 为基准步进（4/8/12/16/24/32/48/64/96px）；区块间距大于组内间距，组内间距大于元素内边距。")
        A("")
    if a["layout"]["grid"]:
        A("**栅格与容器（摘自参考）：**")
        A("")
        A(a["layout"]["grid"])
        A("")
    else:
        A("**栅格基线**：内容容器 %smax-width%s 约 1120–1280px，两侧 %spadding-inline: clamp(16px, 4vw, 48px)%s；桌面 12 列 / 平板 8 列 / 手机 4 列；卡片组 4 张用 2×2 或 1×4，不留 3+1。" % (Q, Q, Q, Q))
        A("")
    if a["layout"]["radius"]:
        A("**圆角（摘自参考）：**")
        A("")
        A(a["layout"]["radius"])
        A("")
    else:
        A("**圆角基线**：按钮/输入 6–8px、卡片 12–16px、弹层 16–20px、胶囊 999px；同一层级共用同一圆角，不混用无关圆角值。")
        A("")
    A("**落地纪律**：留白用于分组与呼吸，不用于填空；页面各区块在视觉上均衡（禁止单侧堆积/上重下空/大面积无内容留白）；窄屏单列时保持同样的阅读顺序；表格窄屏横向滚动并显式给出列宽。")
    A("")

    A("## 6. 深度与层级（阴影）")
    A("")
    if a["depth"]["text"]:
        A("**阴影 / 层级（摘自参考）：**")
        A("")
        A(a["depth"]["text"])
        A("")
    else:
        A("**层级基线**：以表面色差与边框区分 0–1 级；hover/浮层用 1–2 层柔和阴影（如 %s0 1px 2px rgba(0,0,0,.06), 0 8px 24px rgba(0,0,0,.08)%s）；模态用更高一级阴影 + 遮罩。" % (Q, Q))
        A("")
    A("**落地纪律**：阴影颜色与品牌色相呼应（参考中的阴影色/透明度优先），不要用纯黑 %srgba(0,0,0,.5)%s 重阴影；只给真实抬升的元素（悬浮卡、下拉、模态、吸顶条）加阴影；不做彩色发光描边、毛玻璃堆叠；focus ring 用实线高对比描边而非阴影。" % (Q, Q))
    A("")

    A("## 7. 动效与交互（Motion & Interaction）")
    A("")
    motion_extra = None
    for t, b in a["extras"]:
        if any(k in t.lower() for k in ("motion", "interaction", "animation", "动效", "交互")):
            motion_extra = (t, b)
            break
    if motion_extra:
        A("**参考中的交互与动效（摘自 %s%s%s）：**" % (Q, motion_extra[0], Q))
        A("")
        A(_clip(motion_extra[1], 1200))
        A("")
    A("**本项目动效基线：**")
    A("")
    A("- 微交互（hover / focus / press / 展开）：120–200ms，%sease-out%s 或 %scubic-bezier(0.22, 1, 0.36, 1)%s；只在用户动作后触发。" % (Q, Q, Q, Q))
    A("- 入场 / 揭示：400–600ms，逐项 stagger 40–80ms；每页最多 1–2 个动效锚点（如 hero 入场 + 一段滚动叙事），不做全站 fade-in-up。")
    A("- 动效必须读出状态变化（接近、展开、完成、选中），而不是永久自转/漂浮；数字滚动只在讲一次增长时使用。")
    A("- 只动画 %stransform%s 与 %sopacity%s；%swill-change%s 仅临时使用，动画结束移除。" % (Q, Q, Q, Q, Q, Q))
    A("- 必须实现 %s@media (prefers-reduced-motion: reduce)%s：关闭位移/缩放/视差/自动播放，直接呈现终态，不隐藏内容。" % (Q, Q))
    A("- 音频/视频只在用户手势后播放，并提供明显的暂停/静音入口；不做自动播放与音乐可视化屏保。")
    A("")

    A("## 8. Do's and Don'ts（设计护栏）")
    A("")
    A("### Do（必须）")
    A("")
    for item in a["guardrails"]["do"]:
        A("- " + _clip(item, 320))
    for item in [
        "页面中的色值、字号、间距、圆角、阴影与动效只取本文件 §2–§7；新增或例外先改本文件。",
        "以 1 个主强调色驱动 CTA / 链接 / 选中态；语义色（成功/警告/错误）不混用。",
        "所有正文与标题组合先过对比度（§2.2 或用 contrast 实测）；关键信息不能只靠颜色区分。",
        "每个页面交付前跑 design_system.py validate DESIGN.md --strict 与 html 静态校验，并由用户在真实浏览器目检响应式与交互。",
    ]:
        A("- " + item)
    A("")
    A("### Don't（禁止）")
    A("")
    for item in a["guardrails"]["dont"]:
        A("- " + _clip(item, 320))
    for item in [
        "不要直接搬运参考品牌的 Logo、商标、专有字体文件、摄影素材或整站版式；不要声称页面是品牌官方出品。",
        "不要把多个品牌风格混进同一条产品线；不要在没有记录的情况下引入色板外的 HEX 或第二套字体。",
        "不要用低对比浅灰做正文、不要用纯装饰渐变/毛玻璃/发光描边充当层级，不要给静态卡片堆厚阴影。",
        "不要做无行为的僵尸按钮或链接；不要自动播放音频；不要省略 prefers-reduced-motion 与 :focus-visible。",
    ]:
        A("- " + item)
    A("")

    A("## 9. 响应式行为")
    A("")
    resp_body = a["responsive"]["body"]
    if resp_body.strip():
        A("**参考断点与折叠策略（摘自 %s%s%s）：**" % (Q, ref, Q))
        A("")
        A(_clip(resp_body, 1300))
        A("")
    A("**本项目响应式基线：**")
    A("")
    A("- 断点：移动 < 640px / 平板 640–1024px / 桌面 1024–1280px / 大屏 > 1280px（若参考给出具体断点，以参考为准）。")
    A("- 移动优先：先写单列流，再用 %smin-width%s 媒体查询扩展为 2/3 列；窄屏不出现横向滚动（表格与代码块除外，滚动容器内可横向滚动并保持可读）。" % (Q, Q))
    A("- 触控目标 ≥ 44×44px；正文不缩到 14px 以下；大显示字号用 %sclamp()%s 收敛，字号层级保持比例而非等比缩放。" % (Q, Q))
    A("- 导航在窄屏折叠，但核心 CTA 始终可达；图表在窄屏改为纵向堆叠或减少刻度，不能出现坐标轴重叠/空图。")
    A("- 不靠 %sdisplay: none%s 隐藏核心内容来「适配」；用 %smax-width: 100%%%s、%smin-width: 0%s 防网格溢出；长词与 URL 允许 %soverflow-wrap: anywhere%s。" % (Q, Q, Q, Q, Q, Q, Q, Q))
    A("")

    other_extras = [(t, b) for t, b in a["extras"] if motion_extra is None or t != motion_extra[0]]
    if other_extras:
        A("## 附录：品牌参考补充章节")
        A("")
        for t, b in other_extras:
            A("### %s" % t)
            A("")
            A(_clip(b, 1100))
            A("")

    A("## 10. Agent 落地指南（Prompt Guide）")
    A("")
    A("### 10.1 速查")
    A("")
    A("- 色板：见 §2.1 的 %s--color-*%s；文本/背景组合见 §2.2（已验算）。" % (Q, Q))
    A("- 字体：见 §3.1；标题/正文/代码/数据各用明确角色，CJK 必须补中文 fallback。")
    A("- 圆角与阴影：见 §5 / §6；动效：见 §7；护栏：见 §8；断点：见 §9。")
    A("")
    A("### 10.2 生成页面时的固定动作")
    A("")
    A("1. 先读本文件 §1–§2，写下一句话的视觉方向与所用 token 清单（%s--color-*%s、字体角色、圆角/阴影级别）。" % (Q, Q))
    A("2. 手写单文件 HTML：%s<style>%s 开头放 %s:root%s token；只使用本文件列出的色值/角色；不引入外部 CSS/JS 强依赖。" % (Q, Q, Q, Q))
    A("3. 组件实现 default / hover / focus-visible / active / disabled；加入 %s@media (prefers-reduced-motion: reduce)%s 与窄屏断点。" % (Q, Q))
    A("4. 自检：%spython3 .skills/html/scripts/check_html.py <page.html> --strict%s；对比度 %spython3 .skills/design-system/scripts/design_system.py contrast --pair \"正文=#fg,#bg\"%s；由用户在浏览器目检（本环境无浏览器/截图能力）。" % (Q, Q, Q, Q))
    A("")
    A("### 10.3 参考深读")
    A("")
    A("- 品牌参考原文：%s%s%s（§1 氛围、§2 完整色板与渐变/阴影色、§3 字体与层级、§4 组件明细、§5 间距/圆角、§6 层级、§7 护栏、§9 现成 Prompt 示例）。" % (Q, ref, Q))
    A("- 需要换品牌或做组合时：%spython3 .skills/design-system/scripts/design_system.py search <气质或行业>%s；组合规则见 references/design-md-format.md 的「品牌组合」段。" % (Q, Q))
    A("")
    return "\n".join(lines).rstrip() + "\n"


def validate_design(text: str, strict: bool = False, min_colors: int = 2):
    """校验 DESIGN.md；返回 {'errors': [...], 'warnings': [...], 'stats': {...}, 'ok': bool}。"""
    errors, warnings = [], []

    def err(rule, msg):
        errors.append({"rule": rule, "message": msg})

    def warn(rule, msg):
        warnings.append({"rule": rule, "message": msg})

    if not text or not text.strip():
        err("empty", "文件为空")
        return {"errors": errors, "warnings": warnings, "stats": {}, "ok": False}
    chars = len(text)
    if chars < 800:
        err("too-short", "内容过短（%d 字符）：不像可落地的设计规范" % chars)
    elif chars < 2500:
        warn("thin", "内容偏薄（%d 字符）：确保各章节不是占位" % chars)

    h2 = [(m.group(1).strip(), m.start()) for m in re.finditer(r"^##\s+(.+?)\s*$", text, re.M)]
    found = {}
    for title, _ in h2:
        key = classify_heading(title)
        if key != "extra" and key not in found:
            found[key] = title
    if len(found) < 3:
        err("structure", "未识别到设计规范章节结构（需要 ## 二级标题，如：视觉主题 / 色彩体系 / 字体排印 / 组件 / 布局 / 阴影 / 护栏 / 响应式 / Agent 指南）")
    for key, label in REQUIRED_SECTIONS:
        if key not in found:
            warn("missing-section", "缺少「%s」章节（建议补齐，便于 Agent 执行）" % label)
    for key, label in OPTIONAL_SECTIONS:
        if key not in found:
            warn("missing-motion", "未找到「%s」章节；交互与动效时长/缓动/降级建议写入规范" % label)

    hexes = []
    for m in re.finditer(r"#[0-9A-Fa-f]{3,8}\b", text):
        tok = m.group(0)
        if len(tok) - 1 in (3, 4, 6, 8):
            hexes.append(tok)
    unique_hex = sorted(set(h.lower() for h in hexes))
    if len(unique_hex) < min_colors:
        err("colors", "有效 HEX 色值仅 %d 个（至少需要 %d 个）" % (len(unique_hex), min_colors))
    for m in re.finditer(r"#[0-9A-Fa-f]{5}\b|#[0-9A-Fa-f]{7}\b", text):
        warn("bad-hex", "疑似非法 HEX（5/7 位）: %s" % m.group(0))

    checks = [
        ("typography", "字体排印", r"font-family|字体|typeface|字族|Font\b"),
        ("spacing", "间距", r"spacing|间距|padding|gap|留白"),
        ("radius", "圆角", r"border-radius|圆角|\bradius\b"),
        ("shadow", "阴影/层级", r"box-shadow|阴影|shadow|elevation|层级"),
        ("motion", "动效", r"transition|animation|动效|motion|duration|\d+\s*ms|动画"),
        ("components", "组件", r"button|按钮|组件|component"),
        ("responsive", "响应式/断点", r"@media|breakpoint|断点|响应式|移动端"),
    ]
    for rule, label, pat in checks:
        if not re.search(pat, text, re.I):
            warn("missing-token", "未发现%s相关规则（%s）" % (label, rule))

    if not re.search(r"#[0-9A-Fa-f]{6}\b", text):
        warn("no-6hex", "没有 6 位 HEX 色值；请确认色板是完整可落地的")

    contrast_pairs = []
    blocks = re.findall(BT * 3 + r"guncat-contrast\s*\n(.*?)" + BT * 3, text, re.S)
    if not blocks:
        warn("no-contrast-block", "未发现 " + BT * 3 + "guncat-contrast" + BT * 3 + " 对比度基线块（建议为标题/正文与背景声明已确认的组合）")
    for bi, block in enumerate(blocks, 1):
        try:
            data = json.loads(block.strip())
        except Exception as exc:
            err("contrast-json", "第 %d 个 guncat-contrast 块不是合法 JSON: %s" % (bi, exc))
            continue
        if isinstance(data, dict) and "pairs" in data:
            data = data["pairs"]
        if not isinstance(data, list):
            err("contrast-json", "第 %d 个 guncat-contrast 块应为组合数组或 {\"pairs\": [...]}" % bi)
            continue
        for pi, item in enumerate(data, 1):
            if not isinstance(item, dict) or "fg" not in item or "bg" not in item:
                err("contrast-item", "第 %d 组缺少 fg/bg: %r" % (pi, item))
                continue
            name = str(item.get("name") or "pair %d" % pi)
            try:
                min_ratio = float(item.get("min", 4.5))
            except (TypeError, ValueError):
                err("contrast-item", "「%s」min 不是数字: %r" % (name, item.get("min")))
                continue
            try:
                ratio = contrast_ratio(str(item["fg"]), str(item["bg"]))
            except ValueError as exc:
                err("contrast-color", "「%s」%s" % (name, exc))
                continue
            contrast_pairs.append({"name": name, "fg": item["fg"], "bg": item["bg"], "min": min_ratio, "ratio": round(ratio, 2)})
            if min_ratio < 3.0:
                warn("contrast-min", "「%s」声明的最低对比度 %.2f < 3.0，低于 WCAG 大字/图形底线" % (name, min_ratio))
            if ratio + 1e-9 < min_ratio:
                err("contrast", "「%s」%s on %s = %.2f:1，低于声明最低 %.2f:1" % (name, item["fg"], item["bg"], ratio, min_ratio))

    ok = not errors and not (strict and warnings)
    stats = {
        "chars": chars,
        "sections": found,
        "hex_count": len(unique_hex),
        "hex_colors": unique_hex[:40],
        "contrast_pairs": contrast_pairs,
        "errors": len(errors),
        "warnings": len(warnings),
    }
    return {"errors": errors, "warnings": warnings, "stats": stats, "ok": ok}


# ---------------------------------------------------------------------------
# CLI 命令
# ---------------------------------------------------------------------------

def cmd_list(args):
    catalog = load_catalog()
    cat_filter = (args.category or "").strip().lower()
    entries = list(catalog.values())
    if cat_filter:
        entries = [e for e in entries if cat_filter in e["category"].lower() or cat_filter in e["id"]]
    missing_files = [e["id"] for e in entries if not brand_path(e["id"]).is_file()]
    if args.json:
        print(json.dumps({"count": len(entries), "total": len(catalog), "brands": entries, "missing_files": missing_files}, ensure_ascii=False, indent=2))
        return 0
    if not entries:
        print("没有匹配的品牌；可去掉 --category 查看全部。")
        return 0
    groups = {}
    for e in entries:
        groups.setdefault(e["category"], []).append(e)
    for cat, items in groups.items():
        print("\n[%s] (%d)" % (cat, len(items)))
        for e in items:
            print("  %-16s %s — %s" % (e["id"], e["name"], e["style"]))
    print("\n共 %d 个品牌（全部 %d）。用法: search <关键词> / show <id> / scaffold --brand <id> --project <名称>" % (len(entries), len(catalog)))
    if missing_files:
        print("警告: 以下品牌缺少参考文件: " + ", ".join(missing_files), file=sys.stderr)
    return 0


def cmd_search(args):
    catalog = load_catalog()
    query = " ".join(args.query)
    results = search_brands(query, catalog, limit=args.limit, category=args.category)
    if args.json:
        print(json.dumps({"query": query, "count": len(results), "results": results}, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print("没有匹配「%s」的品牌。可换更具体的气质/行业词（如 暗色 科技 / 温暖 圆角 / 金融 支付），或运行 list 查看全部。" % query)
        return 0
    print("查询: %s（前 %d 个匹配）" % (query, len(results)))
    for i, r in enumerate(results, 1):
        print("%d. %s（%s）[%s] 匹配: %s" % (i, r["name"], r["id"], r["category"], "、".join(r["matched"])))
        print("   风格: %s" % r["style"])
        print("   适用: %s" % r["scenarios"])
    print("\n下一步: show <id> 看色板/字体；scaffold --brand <id> --project <名称> 生成 DESIGN.md。")
    return 0


def cmd_show(args):
    catalog = load_catalog()
    bid = resolve_brand(args.brand, catalog)
    a = analyze_brand(bid, catalog)
    meta = a["meta"]
    sections = a["sections"]
    if args.section:
        key = str(args.section).strip()
        hit = None
        for i, (title, body) in enumerate(sections, 1):
            if key.isdigit() and int(key) == i:
                hit = (title, body)
                break
            if not key.isdigit() and key.lower() in title.lower():
                hit = (title, body)
                break
        if not hit:
            print("找不到章节 %r。可用章节:" % args.section, file=sys.stderr)
            for i, (title, _) in enumerate(sections, 1):
                print("  %d. %s" % (i, title), file=sys.stderr)
            return 2
        print("## %s\n\n%s" % (hit[0], hit[1]))
        return 0
    if args.json:
        payload = {
            "meta": meta,
            "file": meta["file"],
            "sections": [t for t, _ in sections],
            "palette": a["colors"]["palette"],
            "fonts_block": a["typography"]["fonts"],
            "hierarchy_table": a["typography"]["hierarchy"],
            "spacing": a["layout"]["spacing"],
            "radius": a["layout"]["radius"],
            "depth": a["depth"]["text"],
            "do": a["guardrails"]["do"],
            "dont": a["guardrails"]["dont"],
            "contrast_candidates": pick_contrast_pairs(a["colors"]["palette"]),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print("%s（%s）｜%s" % (meta["name"], bid, meta["category"]))
    print("风格: %s" % meta["style"])
    print("适用: %s" % meta["scenarios"])
    print("参考文件: %s" % meta["file"])
    print("\n色板（%d 个 HEX 项）:" % len(a["colors"]["palette"]))
    for it in a["colors"]["palette"][:16]:
        role_text = re.sub(r"\s+", " ", (it["role"] or "").strip())
        if len(role_text) > 76:
            role_text = role_text[:76].rstrip() + "…"
        role = (" — " + role_text) if role_text else ""
        print("  %-20s %s%s" % (it["name"], it["hex"], role))
    if len(a["colors"]["palette"]) > 16:
        print("  … 其余 %d 项见 --section 2 或参考文件" % (len(a["colors"]["palette"]) - 16))
    print("\n字体 / 替代（摘自参考 §3）:")
    for line in a["typography"]["fonts"].splitlines()[:8]:
        print("  " + line.strip())
    print("\nDo（%d 条）/ Don't（%d 条）；组件章节: %s" % (len(a["guardrails"]["do"]), len(a["guardrails"]["dont"]), "、".join(a["components"]["headings"][:6]) or "见参考 §4"))
    print("\n下一步: show %s --section 4 | tokens %s --format css | scaffold --brand %s --project <名称>" % (bid, bid, bid))
    return 0


def cmd_tokens(args):
    catalog = load_catalog()
    bid = resolve_brand(args.brand, catalog)
    a = analyze_brand(bid, catalog)
    palette = a["colors"]["palette"]
    if not palette:
        raise DesignSystemError("品牌 %s 未提取到 HEX 色板；请直接查看参考文件 §2" % bid)
    tokens = palette_tokens(palette)
    if args.format == "json":
        print(json.dumps({"brand": bid, "name": a["meta"]["name"], "tokens": tokens}, ensure_ascii=False, indent=2))
        return 0
    if not re.match(r"^[a-z][a-z0-9-]*$", args.prefix or "color"):
        raise DesignSystemError("--prefix 只能用小写字母/数字/连字符，且以字母开头")
    print("/* 提取自 references/brands/%s.md §2；落地时放进 :root，并保留 DESIGN.md 的字体/间距/圆角/阴影规则 */" % bid)
    print(":root {")
    for t in tokens:
        var = t["var"]
        if args.prefix and args.prefix != "color":
            var = var.replace("--color-", "--" + args.prefix + "-", 1)
        print("  %s: %s; /* %s */" % (var, t["value"], t["name"].replace("*/", "")))
    print("}")
    return 0


def cmd_scaffold(args):
    catalog = load_catalog()
    bid = resolve_brand(args.brand, catalog)
    out = read_workspace_file(args.out)
    if out.exists() and not args.force:
        raise DesignSystemError("目标 %s 已存在。确认覆盖请加 --force，或换 --out 指定其它文件名。" % out)
    md = build_design_md(bid, args.project, args.brief or "", catalog)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8", newline="\n")
    res = validate_design(md, strict=False)
    st = res["stats"]
    print("已生成 %s（%d 字符，%d 个 HEX token，%d 个章节，%d 组对比度基线）" % (out, st.get("chars", 0), st.get("hex_count", 0), len(st.get("sections", {})), len(st.get("contrast_pairs", []))))
    if res["warnings"]:
        print("提示 %d 条：" % len(res["warnings"]))
        for w in res["warnings"][:6]:
            print("  - " + w["message"])
    if res["errors"]:
        print("错误 %d 条（请检查生成的规范）：" % len(res["errors"]))
        for e in res["errors"]:
            print("  - " + e["message"])
        return 1
    print("下一步: 阅读 %s 并按项目 brief 精修；然后运行 validate %s --strict。" % (out, out))
    return 0


def cmd_validate(args):
    p = read_workspace_file(args.file)
    if not p.is_file():
        raise DesignSystemError("文件不存在: %s" % args.file)
    text = p.read_text(encoding="utf-8")
    res = validate_design(text, strict=args.strict, min_colors=args.min_colors)
    if args.json:
        print(json.dumps({"file": str(p), **res}, ensure_ascii=False, indent=2))
    else:
        for w in res["warnings"]:
            print("[WARN ] %s: %s" % (w["rule"], w["message"]))
        for e in res["errors"]:
            print("[ERROR] %s: %s" % (e["rule"], e["message"]))
        st = res["stats"]
        if st:
            print("\n%s | %d 字符 | %d 个 HEX | 章节 %d | 对比度校验 %d 组" % (p, st.get("chars", 0), st.get("hex_count", 0), len(st.get("sections", {})), len(st.get("contrast_pairs", []))))
            for pair in st.get("contrast_pairs", []):
                print("  %-32s %s on %s = %.2f:1（要求 ≥ %.2f）%s" % (pair["name"], pair["fg"], pair["bg"], pair["ratio"], pair["min"], "✓" if pair["ratio"] + 1e-9 >= pair["min"] else "✗"))
        print("结果: %s（错误 %d，警告 %d）" % ("通过" if res["ok"] else "未通过", len(res["errors"]), len(res["warnings"])))
    if res["errors"]:
        return 1
    if args.strict and res["warnings"]:
        return 1
    return 0


def cmd_contrast(args):
    specs = []
    if args.fg or args.bg:
        if not (args.fg and args.bg):
            raise DesignSystemError("--fg 与 --bg 必须同时提供")
        specs.append(("自定义组合", args.fg, args.bg, args.min_ratio))
    for spec in args.pair or []:
        try:
            name, fg, bg = parse_pair_spec(spec)
        except ValueError as exc:
            raise DesignSystemError(str(exc))
        specs.append((name, fg, bg, args.min_ratio))
    if not specs:
        raise DesignSystemError("至少提供 --fg/--bg，或用 --pair \"名称=前景,背景\"（可重复）")
    level = "large" if args.large else ("ui" if args.ui else "normal")
    results = []
    all_ok = True
    for name, fg, bg, custom_min in specs:
        try:
            ratio = contrast_ratio(fg, bg)
        except ValueError as exc:
            raise DesignSystemError("「%s」%s" % (name, exc))
        aa, aaa = grade_contrast(ratio, level)
        if custom_min is not None:
            req = float(custom_min)
            passed = ratio + 1e-9 >= req
        else:
            req = 3.0 if level in ("large", "ui") else 4.5
            passed = aa
        all_ok = all_ok and passed
        results.append({
            "name": name, "fg": fg, "bg": bg, "ratio": round(ratio, 2),
            "requirement": req, "pass": passed, "aa": aa, "aaa": aaa, "level": level,
        })
    if args.json:
        print(json.dumps({"level": level, "all_pass": all_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        print("WCAG 2.x 对比度检查（%s）" % {"normal": "正常正文：AA ≥ 4.5，AAA ≥ 7.0", "large": "大字：AA ≥ 3.0，AAA ≥ 4.5", "ui": "UI 图形：AA ≥ 3.0，AAA ≥ 4.5"}[level])
        for r in results:
            print("  [%s] %-24s %s on %s = %.2f:1（要求 ≥ %.2f；AA %s / AAA %s）" % (
                "PASS" if r["pass"] else "FAIL", r["name"], r["fg"], r["bg"], r["ratio"], r["requirement"],
                "✓" if r["aa"] else "✗", "✓" if r["aaa"] else "✗"))
        print("结果: %s" % ("全部通过" if all_ok else "存在未达标组合，请调整前景/背景或仅用于大字/装饰"))
    return 0 if all_ok else 1


def build_parser():
    p = argparse.ArgumentParser(
        prog="design_system.py",
        description="Guncat design-system：离线检索 68 个品牌参考、提取 token、生成/校验 DESIGN.md、计算对比度。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="所有路径相对当前工作区；不访问网络。先 extract_skill_assets('design-system')，再运行 python3 .skills/design-system/scripts/design_system.py <子命令> --help。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("list", help="列出品牌（可按分类/关键词筛选）")
    sp.add_argument("--category", default="", help="按分类或 id 子串过滤，如 金融 / 媒体 / 开发者")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("search", help="按气质/行业/关键词检索品牌（离线打分）")
    sp.add_argument("query", nargs="+", help="关键词，如: 暗色 科技感 / 金融 支付 / 温暖 圆角")
    sp.add_argument("--category", default="", help="限定分类或 id 子串")
    sp.add_argument("--limit", type=int, default=5, help="返回数量（默认 5）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("show", help="查看品牌摘要、色板、字体或指定章节")
    sp.add_argument("brand", help="品牌 id 或名称（如 stripe / linear / mistral）")
    sp.add_argument("--section", default="", help="输出指定章节：序号（1-9）或标题关键词（如 4 / Do / Typography）")
    sp.add_argument("--json", action="store_true", help="输出结构化 JSON")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("tokens", help="导出品牌色板为 CSS :root 变量或 JSON")
    sp.add_argument("brand", help="品牌 id 或名称")
    sp.add_argument("--format", choices=["css", "json"], default="css", help="输出格式（默认 css）")
    sp.add_argument("--prefix", default="color", help="CSS 变量前缀（默认 color → --color-*）")
    sp.set_defaults(func=cmd_tokens)

    sp = sub.add_parser("scaffold", help="基于品牌参考生成项目 DESIGN.md 骨架")
    sp.add_argument("--brand", required=True, help="灵感品牌 id 或名称")
    sp.add_argument("--project", default="", help="项目/产品名称")
    sp.add_argument("--brief", default="", help="一句话项目 brief（受众/场景/气质），写入规范")
    sp.add_argument("--out", default="DESIGN.md", help="输出文件（相对工作区，默认 DESIGN.md）")
    sp.add_argument("--force", action="store_true", help="允许覆盖已存在的输出文件")
    sp.set_defaults(func=cmd_scaffold)

    sp = sub.add_parser("validate", help="校验 DESIGN.md 章节、token 覆盖与对比度基线")
    sp.add_argument("file", help="DESIGN.md 路径（相对工作区）")
    sp.add_argument("--strict", action="store_true", help="警告也视为失败")
    sp.add_argument("--min-colors", type=int, default=2, help="最少有效 HEX 色值数（默认 2）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("contrast", help="计算 WCAG 2.x 对比度")
    sp.add_argument("--fg", default="", help="前景色（#hex / rgb() / rgba() / 色名）")
    sp.add_argument("--bg", default="", help="背景色")
    sp.add_argument("--pair", action="append", default=[], help="名称=前景,背景（可重复），如 正文=#111111,#ffffff")
    sp.add_argument("--large", action="store_true", help="大字阈值：AA ≥ 3.0，AAA ≥ 4.5")
    sp.add_argument("--ui", action="store_true", help="UI 图形/控件阈值：AA ≥ 3.0，AAA ≥ 4.5")
    sp.add_argument("--min-ratio", type=float, default=None, help="自定义最低对比度（覆盖默认阈值）")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp.set_defaults(func=cmd_contrast)
    return p


def main(argv=None) -> int:
    _utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except DesignSystemError as exc:
        print("错误: %s" % exc, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())

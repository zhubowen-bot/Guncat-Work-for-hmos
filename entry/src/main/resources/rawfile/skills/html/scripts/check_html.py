#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单文件 HTML 离线静态自检（不运行浏览器，不截图）。

检查：
  1) 单文件自包含：禁止外链 CSS/JS、@import、远程 CSS/图片/字体 URL；允许 <a href="https://..."> 普通超链接。
  2) 本地资源：相对路径引用的图片/图标/媒体文件必须真实存在；禁止绝对路径。
  3) 结构与无障碍：doctype / lang / title / viewport / favicon；img alt；重复 id；锚点目标；
     表单控件 label；标题层级；<main>；emoji；target=_blank 的 rel。
  4) 交互真实性：疑似僵尸按钮/占位链接（静态启发式，可能误报，需人工确认）。
  5) 动效与性能：prefers-reduced-motion、:focus-visible、@media、内联体积、超大 base64。
  6) 语法：CSS 花括号平衡；内联 JS 用本机 node 的 vm.Script 编译检查（不执行代码、不落盘；找不到 node 时跳过并给出提示）。

用法:
  python3 check_html.py <page.html> [--strict] [--json] [--no-js-check] [--max-mb 20]

退出码: 0 通过（--strict 下无警告）；1 有 ERROR（或 --strict 下有警告）；2 文件不可读/参数错误。

说明: 本脚本不能替代浏览器渲染验收；视觉、交互、字体、真实移动端表现请让用户在浏览器中目检。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP_SCHEMES = ("data:", "blob:", "about:", "javascript:", "mailto:", "tel:", "sms:", "file:")
EXTERNAL_RE = re.compile(r"^(?:https?:)?//", re.I)
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u26FF\u2705\u274C\u2B50\uFE0F]")
RESOURCE_TAGS = {
    "img": ["src", "srcset"],
    "source": ["src", "srcset"],
    "video": ["src", "poster"],
    "audio": ["src"],
    "track": ["src"],
    "video_poster": [],
    "iframe": ["src"],
    "embed": ["src"],
    "object": ["data"],
    "input": ["src"],
    "image": ["href", "xlink:href"],
    "use": ["href", "xlink:href"],
}
JS_NON_CODE_TYPES = {"application/json", "application/ld+json", "importmap", "text/template", "text/html", "text/plain"}


class Collector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []          # (tag, attrs dict, line)
        self.text_chunks = []   # (text, line)
        self.styles = []        # (content, base_line)
        self.scripts = []       # (attrs dict, content, base_line)
        self._mode = None
        self._buf = []
        self._attrs = {}
        self._base_line = 1

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        d = {}
        for k, v in attrs:
            d.setdefault(k.lower(), v if v is not None else "")
        line = self.getpos()[0]
        self.tags.append((t, d, line))
        if t == "style":
            self._mode = "style"
            self._buf = []
            self._base_line = line
        elif t == "script":
            self._mode = "script"
            self._buf = []
            self._attrs = d
            self._base_line = line

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "style" and self._mode == "style":
            self.styles.append(("".join(self._buf), self._base_line))
            self._mode = None
            self._buf = []
        elif t == "script" and self._mode == "script":
            self.scripts.append((self._attrs, "".join(self._buf), self._base_line))
            self._mode = None
            self._buf = []
            self._attrs = {}

    def handle_data(self, data):
        if self._mode in ("style", "script"):
            self._buf.append(data)
        else:
            self.text_chunks.append((data, self.getpos()[0]))


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _strip_css_noise(css: str) -> str:
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    return css


def _readable_node_error(stderr: str) -> str:
    lines = [l.strip() for l in (stderr or "").splitlines() if l.strip()]
    keep = [l for l in lines if re.search(r"SyntaxError|ReferenceError|Error:|Unexpected|Invalid", l)]
    if keep:
        return "；".join(keep[:2])[:240]
    return (lines[-1] if lines else "未知语法错误")[:240]


def audit_html(path: Path, strict: bool = False, js_check: bool = True, max_mb: float = 20.0):
    errors, warnings = [], []

    def add(level, rule, message, line=None):
        item = {"level": level, "rule": rule, "message": message}
        if line:
            item["line"] = int(line)
        (errors if level == "error" else warnings).append(item)

    def err(rule, message, line=None):
        add("error", rule, message, line)

    def warn(rule, message, line=None):
        add("warn", rule, message, line)

    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {"file": str(path), "ok": False, "errors": [{"level": "error", "rule": "file", "message": "文件不存在"}], "warnings": [], "stats": {}}
    except UnicodeDecodeError as exc:
        return {"file": str(path), "ok": False, "errors": [{"level": "error", "rule": "encoding", "message": "不是合法 UTF-8 文本: %s" % exc}], "warnings": [], "stats": {}}
    except OSError as exc:
        return {"file": str(path), "ok": False, "errors": [{"level": "error", "rule": "file", "message": "读取失败: %s" % exc}], "warnings": [], "stats": {}}

    text = raw
    size_bytes = len(raw.encode("utf-8", errors="replace"))
    base_dir = path.resolve().parent
    stats = {"bytes": size_bytes, "chars": len(text)}

    if not text.strip():
        err("empty", "HTML 文件为空")
        return {"file": str(path), "ok": False, "errors": errors, "warnings": warnings, "stats": stats}

    if size_bytes > max_mb * 1024 * 1024:
        err("size", "文件 %.2f MB 超过上限 %.1f MB，考虑拆分或压缩素材" % (size_bytes / 1048576.0, max_mb))
    elif size_bytes > 2 * 1024 * 1024:
        warn("size", "文件 %.2f MB 偏大，首屏解析与打开速度可能受影响" % (size_bytes / 1048576.0))

    # ---------- 基础结构 ----------
    if not re.match(r"^\s*<!doctype\s+html", text, re.I):
        err("doctype", "缺少 <!DOCTYPE html>（在文件第一行声明）")

    parser = Collector()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:  # HTMLParser 对畸形内容较宽容；保底
        err("html-syntax", "HTML 解析异常: %s" % exc)

    tags = parser.tags
    tag_names = [t for t, _, _ in tags]
    stats["tags"] = len(tags)
    stats["style_blocks"] = len(parser.styles)
    stats["script_blocks"] = len(parser.scripts)

    html_tag = next(((t, d, ln) for t, d, ln in tags if t == "html"), None)
    if html_tag is None:
        warn("html-lang", "未找到 <html> 根元素")
    else:
        lang = (html_tag[1].get("lang") or "").strip()
        if not lang:
            warn("html-lang", "<html> 缺少 lang 属性（如 lang=\"zh-CN\"）", html_tag[2])

    title_m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    if not title_m or not re.sub(r"\s+", " ", title_m.group(1)).strip():
        err("title", "缺少非空 <title>")
    else:
        stats["title"] = re.sub(r"\s+", " ", title_m.group(1)).strip()[:120]

    meta_tags = [(d, ln) for t, d, ln in tags if t == "meta"]
    charset_ok = False
    viewport = None
    for d, ln in meta_tags:
        if d.get("charset"):
            charset_ok = True
            if d["charset"].strip().lower() not in ("utf-8", "utf8"):
                warn("charset", "charset 建议使用 UTF-8（当前 %s）" % d["charset"], ln)
        if (d.get("name") or "").strip().lower() == "viewport":
            viewport = (d.get("content") or "", ln)
    if not charset_ok:
        warn("charset", "建议在 <head> 顶部声明 <meta charset=\"utf-8\">")
    if viewport is None:
        err("viewport", "缺少 <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">，页面在手机上会以桌面宽度缩放")
    elif "width=device-width" not in viewport[0].replace(" ", "").lower():
        warn("viewport", "viewport 建议包含 width=device-width（当前: %s）" % viewport[0], viewport[1])

    link_tags = [(d, ln) for t, d, ln in tags if t == "link"]
    has_icon = any("icon" in (d.get("rel") or "").lower() for d, _ in link_tags)
    if not has_icon:
        warn("favicon", "缺少 favicon：建议内联 SVG data URI（<link rel=\"icon\" href=\"data:image/svg+xml,...\">）或相对 assets/ 路径")
    has_media = any(re.search(r"@media\b", c) for c, _ in parser.styles)
    stats["media_queries"] = len(re.findall(r"@media\b", "\n".join(c for c, _ in parser.styles)))

    # ---------- 资源引用收集 ----------
    css_text = "\n".join(c for c, _ in parser.styles)
    for t, d, ln in tags:
        if d.get("style"):
            css_text += "\n" + d["style"]
    if "@media" not in css_text and not has_media:
        warn("responsive", "未发现 @media 查询：确认布局用流式/网格/clamp 适配窄屏，或在浏览器中检查移动端")

    asset_refs = []  # (url, context, line, mandatory_exists)
    for t, d, ln in tags:
        if t == "script" and d.get("src"):
            err("external-resource", "<script src=\"%s\">：单文件页面不应外链脚本（内联 JS 或删除该依赖）" % d["src"], ln)
            asset_refs.append((d["src"], "script src", ln, False))
            continue
        if t == "link":
            rel = (d.get("rel") or "").lower()
            href = d.get("href")
            if "stylesheet" in rel:
                err("external-resource", "<link rel=\"stylesheet\" href=\"%s\">：单文件页面不应外链 CSS（改为内联 <style>）" % (href or ""), ln)
                if href:
                    asset_refs.append((href, "link stylesheet", ln, False))
                continue
            if any(k in rel for k in ("preload", "modulepreload", "manifest")) and href:
                err("external-resource", "<link rel=\"%s\" href=\"%s\">：引入额外资源依赖，破坏单文件自包含" % (rel, href), ln)
                asset_refs.append((href, "link " + rel, ln, False))
                continue
            if "icon" in rel and href:
                asset_refs.append((href, "link icon", ln, True))
                continue
        if t in RESOURCE_TAGS:
            for attr in RESOURCE_TAGS[t]:
                v = d.get(attr)
                if not v:
                    continue
                if attr == "srcset":
                    if "data:" in v:
                        continue
                    for part in v.split(","):
                        u = part.strip().split()
                        if u:
                            asset_refs.append((u[0], t + " srcset", ln, True))
                else:
                    asset_refs.append((v, "%s %s" % (t, attr), ln, True))
        if t == "a" and d.get("href") is None:
            warn("zombie-link", "<a> 缺少 href，可能成为不可点击的僵尸入口", ln)
        if t in ("div", "span", "li", "section") and any(k.startswith("on") and k != "onload" for k in d):
            if not (d.get("role") in ("button", "tab", "link") and d.get("tabindex") is not None):
                warn("clickable-div", "<%s> 绑定了点击事件但不是可聚焦语义元素：需要 role + tabindex + 键盘处理，或改用 <button>/<a>" % t, ln)

    def check_url(url, context, line, must_exist=True, css=False):
        u = (url or "").strip().strip("'\"")
        if not u:
            return
        low = u.lower()
        if low.startswith(SKIP_SCHEMES):
            if low.startswith("javascript:") and context not in ("a href",):
                warn("js-url", "资源 URL 使用 javascript:（%s）" % context, line)
            return
        if u.startswith("#"):
            return
        if EXTERNAL_RE.match(u):
            if context.startswith("a "):
                return
            if css:
                err("remote-css-url", "CSS 引用了远程资源 %s：离线打开会失效，请下载到 assets/ 或以 CSS/SVG 内联绘制" % u[:120], line)
            else:
                err("external-resource", "%s 引用远程资源 %s：单文件应离线自包含，请下载到 assets/ 后改用相对路径（或改成内联 SVG/CSS 绘制）" % (context, u[:120]), line)
            return
        if low.startswith(("mailto:", "tel:")):
            return
        parts = urlsplit(u)
        p = unquote(parts.path)
        if not p or p == ".":
            return
        if p.startswith("/") or p.startswith("\\") or re.match(r"^[A-Za-z]:[\\/]", p):
            err("absolute-path", "%s 使用了绝对/根路径 %s：在 file:// 或换目录后会失效，改成相对 HTML 的相对路径" % (context, u), line)
            return
        target = (base_dir / p)
        try:
            exists = target.exists()
        except OSError:
            exists = False
        if must_exist and not exists:
            err("missing-asset", "%s 引用的本地文件不存在: %s（相对 %s）" % (context, u, base_dir.name), line)

    for url, context, ln, must in asset_refs:
        check_url(url, context, ln, must)

    # CSS url() / @import
    css_blocks = list(parser.styles) + [(d.get("style", ""), ln) for t, d, ln in tags if d.get("style")]
    for content, base_line in css_blocks:
        clean = _strip_css_noise(content)
        for m in re.finditer(r"@import\b", clean, re.I):
            err("css-import", "禁止 @import：拆分的 CSS 破坏单文件自包含（请内联到 <style>）", base_line + clean.count("\n", 0, m.start()))
        for m in re.finditer(r"url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s'\"]+))\s*\)", clean, re.I):
            u = (m.group(1) or m.group(2) or m.group(3) or "").strip()
            if not u or u.startswith("#") or u.lower().startswith("data:"):
                continue
            ln = base_line + clean.count("\n", 0, m.start())
            check_url(u, "CSS url()", ln, True, css=True)
        opens, closes = clean.count("{"), clean.count("}")
        if opens != closes:
            err("css-syntax", "CSS 花括号不平衡（{ %d 个 / } %d 个）：检查 <style> 或 style 属性" % (opens, closes), base_line)

    # ---------- 图片 / 表单 / 链接 / 标题 ----------
    label_for = set()
    for t, d, ln in tags:
        if t == "label" and d.get("for"):
            label_for.add(d["for"].strip())
    ids = {}
    all_ids = set()
    for t, d, ln in tags:
        v = (d.get("id") or "").strip()
        if not v:
            continue
        if v in ids:
            err("duplicate-id", "id 重复: \"%s\"（首次出现于第 %d 行）" % (v, ids[v]), ln)
        else:
            ids[v] = ln
        all_ids.add(v)

    img_count = 0
    for t, d, ln in tags:
        if t == "img":
            img_count += 1
            if "alt" not in d:
                err("img-alt", "<img> 缺少 alt（信息图写描述；纯装饰图写 alt=\"\"）", ln)
            if not (d.get("width") and d.get("height")) and "aspect-ratio" not in (d.get("style") or "").lower():
                warn("img-dimensions", "<img> 建议声明 width/height 或 style=\"aspect-ratio:...\"，避免加载时布局抖动", ln)
            if d.get("loading") == "lazy" and d.get("fetchpriority") == "high":
                warn("img-loading", "首屏主图不要同时 loading=\"lazy\" 与 fetchpriority=\"high\"", ln)
        if t in ("input", "select", "textarea"):
            typ = (d.get("type") or "text").lower()
            if t == "input" and typ in ("hidden", "submit", "reset", "button", "image"):
                pass
            else:
                iid = (d.get("id") or "").strip()
                labelled = bool((iid and iid in label_for) or d.get("aria-label") or d.get("aria-labelledby") or d.get("title"))
                if not labelled:
                    warn("input-label", "<%s> 缺少关联 label / aria-label（id 供 <label for> 关联，或加 aria-label）" % t, ln)
        if t == "video":
            if d.get("autoplay") is not None and d.get("muted") is None:
                err("video-autoplay", "<video autoplay> 必须加 muted（否则多数浏览器会拒绝自动播放）", ln)
        if t == "audio" and d.get("autoplay") is not None:
            err("audio-autoplay", "<audio autoplay>：音频必须由用户手势触发，禁止自动播放", ln)
        if t == "a":
            href = d.get("href")
            if href is not None:
                hv = href.strip()
                if hv == "" or hv == "#" or re.match(r"^javascript:\s*(void\(0\)|;|:)?\s*;?$", hv, re.I):
                    warn("zombie-link", "<a href=\"%s\"> 是占位链接：要么给真实目标/行为，要么改成 <button> 或无链接文本" % (hv or ""), ln)
                elif hv.startswith("#") and not hv.startswith("#/"):
                    target = hv[1:]
                    if target and target not in all_ids:
                        warn("anchor-target", "页内锚点 %s 找不到对应 id（或由 JS 动态生成需确认）" % hv, ln)
                if (d.get("target") or "") == "_blank" and "noopener" not in (d.get("rel") or "").lower() and "noreferrer" not in (d.get("rel") or "").lower():
                    warn("target-blank", "<a target=\"_blank\"> 建议加 rel=\"noopener noreferrer\"", ln)

    # 僵尸按钮：静态启发式
    js_all = "\n".join(content for attrs, content, _ in parser.scripts)
    for t, d, ln in tags:
        if t != "button":
            continue
        if any(k.startswith("on") for k in d):
            continue
        if (d.get("type") or "").lower() in ("submit", "reset"):
            continue
        refs = [d.get(k, "").strip() for k in ("id", "name")]
        refs += [v.strip() for k, v in d.items() if k.startswith("data-")]
        refs = [r for r in refs if r]
        hit = any(r in js_all for r in refs)
        if not hit:
            for c in (d.get("class") or "").split():
                if c and (("." + c) in js_all or ("'" + c + "'") in js_all or ('"' + c + '"') in js_all):
                    hit = True
                    break
        if not hit:
            warn("zombie-button", "<button> 未发现可静态确认的事件绑定（无 id/onclick/type 且脚本未引用其 id/class/data-*）：确认它是真按钮，或在脚本中绑定", ln)

    headings = [(int(t[1]), ln) for t, d, ln in tags if re.match(r"^h[1-6]$", t)]
    h1s = [x for x in headings if x[0] == 1]
    if not headings:
        warn("heading", "页面没有任何 <h1>-<h6> 标题：信息层级对读屏与扫描不友好")
    else:
        if len(h1s) == 0:
            warn("heading", "缺少 <h1>：建议有一个主标题")
        elif len(h1s) > 1:
            warn("heading", "有 %d 个 <h1>：通常只保留一个主标题（其余降为 h2）" % len(h1s), h1s[1][1])
        prev = None
        for lvl, ln in headings:
            if prev is not None and lvl > prev + 1:
                warn("heading", "标题层级跳跃 h%d → h%d：按顺序降级（h1→h2→h3）" % (prev, lvl), ln)
            prev = lvl
    if not any(t == "main" or (t == "div" and d.get("role") == "main") for t, d, _ in tags):
        warn("landmark", "缺少 <main> 主内容地标：建议用 <main> 包裹主内容，提升读屏与键盘导航")

    # emoji（只看可见文本）
    emoji_hits = []
    for chunk, ln in parser.text_chunks:
        for m in EMOJI_RE.finditer(chunk):
            emoji_hits.append((m.group(0), ln))
    if emoji_hits:
        sample = " ".join(sorted(set(e for e, _ in emoji_hits))[:6])
        warn("emoji", "可见文本含 emoji（%s，共 %d 处）：按规范改用内联 SVG 图标或删除" % (sample, len(emoji_hits)), emoji_hits[0][1])

    # ---------- 动效 / 焦点 / 性能 ----------
    css_clean_all = _strip_css_noise(css_text)
    has_motion = bool(re.search(r"@keyframes|animation(?:-name)?\s*:|transition\s*:", css_clean_all)) or bool(re.search(r"requestAnimationFrame|IntersectionObserver|\.animate\s*\(", js_all))
    has_reduced = "prefers-reduced-motion" in css_text or "prefers-reduced-motion" in js_all
    if has_motion and not has_reduced:
        warn("reduced-motion", "检测到动效但未发现 prefers-reduced-motion 降级：为动画/位移/视差加 @media (prefers-reduced-motion: reduce) 直接呈现终态")
    if "outline:none" in css_clean_all.replace(" ", "") or "outline:0" in css_clean_all.replace(" ", ""):
        if ":focus-visible" not in css_clean_all:
            warn("focus-ring", "CSS 移除了 outline 但未见 :focus-visible 替代焦点样式")
    elif ":focus-visible" not in css_clean_all:
        warn("focus-ring", "未发现 :focus-visible 焦点样式：键盘用户需要清晰可见的焦点环")
    inline_css_bytes = sum(len(c.encode("utf-8")) for c, _ in parser.styles)
    inline_js_bytes = sum(len(c.encode("utf-8")) for _, c, _ in parser.scripts)
    stats["inline_css_bytes"] = inline_css_bytes
    stats["inline_js_bytes"] = inline_js_bytes
    if inline_css_bytes + inline_js_bytes > 500 * 1024:
        warn("large-inline", "内联 CSS+JS 约 %.0f KB 偏大：拆分为片段注释组织，或精简无用样式/脚本" % ((inline_css_bytes + inline_js_bytes) / 1024.0))
    stats["images"] = img_count
    for m in re.finditer(r"data:[a-z]+/[a-z0-9.+-]+;base64,([A-Za-z0-9+/=]+)", text, re.I):
        if len(m.group(1)) > 400_000:
            warn("large-base64", "存在超过 400KB 的内联 base64 资源（第 %d 行附近）：优先压缩或改用相对 assets/ 文件" % _line_of(text, m.start()))

    # ---------- 内联 JS 检查 ----------
    code_scripts = []
    for attrs, content, base_line in parser.scripts:
        if attrs.get("src"):
            continue
        typ = (attrs.get("type") or "").strip().lower()
        if typ in JS_NON_CODE_TYPES:
            continue
        if typ == "module":
            warn("module-script", "内联 <script type=\"module\">：file:// 直接打开时模块脚本可能受 CORS 限制，单文件原型建议用普通脚本", base_line)
        if content.strip():
            code_scripts.append((content, base_line))
    stats["inline_scripts"] = len(code_scripts)
    js_joined = "\n".join(c for c, _ in code_scripts)
    if re.search(r"\bfetch\s*\(|XMLHttpRequest", js_joined):
        warn("js-fetch", "内联脚本使用 fetch/XHR：file:// 打开时读取本地数据文件会被浏览器拒绝；固定数据应内联，或由用户选择文件输入")
    for m in re.finditer(r"https?://[^\s'\"<>)]+", js_joined):
        warn("js-remote-url", "内联脚本包含外部 URL %s：确认不是运行必需依赖（本环境默认离线交付）" % m.group(0)[:100])
        break
    if re.search(r"\bdocument\.write\s*\(", js_joined):
        warn("js-document-write", "内联脚本使用 document.write：可能覆盖文档或阻塞解析，建议改用 DOM API")
    if re.search(r"\beval\s*\(", js_joined):
        warn("js-eval", "内联脚本使用 eval：避免动态求值，改用显式对象/函数映射")

    js_checked = 0
    js_skipped_reason = ""
    if js_check and code_scripts:
        node = shutil.which("node")
        if not node:
            js_skipped_reason = "未找到 node，跳过内联 JS 语法检查（在浏览器中确认控制台无报错）"
            warn("js-check-skipped", js_skipped_reason)
        else:
            # 用 node 的 vm.Script 只编译不执行，代码经 stdin 传入，不落盘、不执行页面脚本
            node_probe = (
                "const fs=require('fs'),vm=require('vm');"
                "const src=fs.readFileSync(0,'utf8');"
                "try{new vm.Script(src,{filename:'inline-script.js'});}"
                "catch(e){console.error(e.name+': '+e.message);process.exit(1);}"
            )
            for i, (content, base_line) in enumerate(code_scripts, 1):
                try:
                    proc = subprocess.run([node, "-e", node_probe], input=content, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
                except Exception as exc:
                    warn("js-check-failed", "node 语法检查执行失败（%s），跳过第 %d 段脚本语法检查" % (exc, i))
                    js_skipped_reason = "node 语法检查执行失败"
                    continue
                js_checked += 1
                if proc.returncode != 0:
                    err("js-syntax", "第 %d 段内联脚本（<script> 起于第 %d 行附近）语法错误: %s" % (i, base_line, _readable_node_error(proc.stderr)), base_line)
    elif js_check and not code_scripts:
        js_checked = 0
    stats["js_checked"] = js_checked
    if js_checked == 0 and code_scripts and not js_skipped_reason:
        stats["js_checked"] = 0
    if js_skipped_reason:
        stats["js_skipped_reason"] = js_skipped_reason

    ok = not errors and not (strict and warnings)
    return {
        "file": str(path),
        "ok": ok,
        "strict": strict,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
        "note": "本脚本只做静态检查，不运行浏览器；渲染、交互、字体与真实移动端效果请由用户在浏览器中目检。",
    }


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        prog="check_html.py",
        description="单文件 HTML 离线静态自检（自包含/资源/无障碍/动效/内联 JS 语法）。不运行浏览器、不截图。",
        epilog="示例: python3 check_html.py index.html --strict；解释性 JSON: --json；跳过 JS 语法检查: --no-js-check",
    )
    parser.add_argument("file", help="HTML 文件路径（相对工作区或绝对路径）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（适合交付前把关）")
    parser.add_argument("--json", action="store_true", help="输出 JSON（便于程序处理）")
    parser.add_argument("--no-js-check", action="store_true", help="跳过内联 JS 语法检查（node vm.Script 编译）")
    parser.add_argument("--max-mb", type=float, default=20.0, help="单文件体积上限，默认 20 MB")
    args = parser.parse_args(argv)
    path = Path(args.file)
    res = audit_html(path, strict=args.strict, js_check=not args.no_js_check, max_mb=args.max_mb)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        st = res.get("stats", {})
        if res.get("errors") and res["errors"][0].get("rule") in ("file", "encoding"):
            for e in res["errors"]:
                print("[ERROR] %s: %s" % (e["rule"], e["message"]))
            return 2
        print("HTML 静态自检: %s（%.1f KB，%d 标签，内联 style %d / script %d）" % (args.file, st.get("bytes", 0) / 1024.0, st.get("tags", 0), st.get("style_blocks", 0), st.get("script_blocks", 0)))
        for e in res["errors"]:
            loc = (" (第 %d 行)" % e["line"]) if e.get("line") else ""
            print("[ERROR] %s%s: %s" % (e["rule"], loc, e["message"]))
        for w in res["warnings"]:
            loc = (" (第 %d 行)" % w["line"]) if w.get("line") else ""
            print("[WARN ] %s%s: %s" % (w["rule"], loc, w["message"]))
        print("\n统计: 图片 %d | 内联 CSS %.1f KB | 内联 JS %.1f KB | JS 语法检查 %d 段%s" % (
            st.get("images", 0), st.get("inline_css_bytes", 0) / 1024.0, st.get("inline_js_bytes", 0) / 1024.0, st.get("js_checked", 0),
            ("（%s）" % st["js_skipped_reason"]) if st.get("js_skipped_reason") else ""))
        if res["ok"]:
            verdict = "通过" + ("（含 %d 条警告，--strict 未通过）" % len(res["warnings"]) if res["warnings"] else "")
            print("结果: %s" % verdict)
        else:
            print("结果: 未通过（ERROR %d，WARN %d）" % (len(res["errors"]), len(res["warnings"])))
        print("说明: 仅静态检查；浏览器渲染、交互、字体与移动端真机效果需人工目检。")
    if res.get("errors"):
        return 1
    if args.strict and res.get("warnings"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Guncat Skills v2 工具链：校验 rawfile/skills 并生成 ArkTS 技能目录。

用法:
  python3 tooling/skills.py check [--allow-incomplete] [--json]
  python3 tooling/skills.py build [--allow-incomplete] [--check]
  python3 tooling/skills.py list

事实源: entry/src/main/resources/rawfile/skills/<id>/SKILL.md 的 frontmatter
生成物: entry/src/main/ets/common/SkillCatalog.ts（纯数据，不手改）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import yaml
except Exception as exc:  # pragma: no cover
    print(f"[skills] 需要 PyYAML: {exc}", file=sys.stderr)
    sys.exit(2)

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "skills"
CATALOG_TS = ROOT / "entry" / "src" / "main" / "ets" / "common" / "SkillCatalog.ts"
CATALOG_MD = ROOT / "docs" / "SKILLS_CATALOG.md"

CATEGORIES = {
    "office": "办公文档",
    "data": "数据与可视化",
    "research": "研究与情报",
    "academic": "学术",
    "legal": "法律合规",
    "writing": "内容与营销",
    "design": "设计与前端",
    "business": "商业与职场",
    "engineering": "工程与 AI",
    "meta": "元技能",
}
INTERACTIVE_IDS = {"docx", "xlsx", "ppt", "svg"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
BANNED_DIRS = {"__MACOSX", ".git", "node_modules", "__pycache__"}
BANNED_FILES = {".DS_Store", "Thumbs.db"}
SKILL_TARGET_MIN_CHARS = 4000
SKILL_TARGET_CHARS = 16000
SKILL_HARD_CHARS = 22000
DESC_MIN_CHARS = 20
DESC_MAX_CHARS = 320
SUSPICIOUS_PATTERNS = [
    ("transform_file", "旧数据管道 DSL；数据任务应改用 run_python/脚本"),
    ("run_js", "旧 JS 沙箱；技能不应依赖"),
    ("search_web", "旧工具名；应写联网搜索/web_fetch"),
    ("lark-cli", "平台专用 CLI，本环境不可用"),
    ("dws ", "钉钉 dws CLI，本环境不可用"),
    ("__MACOSX", "macOS 压缩垃圾"),
]


class Issue:
    def __init__(self, level: str, path: str, message: str):
        self.level = level
        self.path = path
        self.message = message

    def as_dict(self) -> dict:
        return {"level": self.level, "path": self.path, "message": self.message}


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def parse_frontmatter(raw: str):
    """返回 (meta, body, error)。只接受首行 --- 的 YAML frontmatter。"""
    if not raw.startswith("---"):
        return None, raw, "缺少 YAML frontmatter（文件必须以 --- 开始）"
    m = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", raw, re.S)
    if not m:
        return None, raw, "frontmatter 未正确闭合（需要两行 ---）"
    try:
        meta = yaml.safe_load(m.group(1))
    except Exception as exc:
        return None, raw, f"frontmatter YAML 解析失败: {exc}"
    if not isinstance(meta, dict):
        return None, raw, "frontmatter 必须是 YAML 映射"
    return meta, raw[m.end():], None


def norm_desc(value) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value).strip()


def inspect_skill(skill_dir: Path) -> dict:
    """解析并校验一个技能目录；返回 {entry, issues}。"""
    issues: list[Issue] = []
    sid = skill_dir.name
    rel = str(skill_dir.relative_to(ROOT)).replace("\\", "/")
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return {"entry": None, "issues": [Issue("error", rel, "缺少 SKILL.md")]}
    raw = read_text(skill_md)
    meta, body, err = parse_frontmatter(raw)
    if err:
        return {"entry": None, "issues": [Issue("error", f"{rel}/SKILL.md", err)]}
    assert meta is not None
    name = str(meta.get("name", "")).strip()
    description = norm_desc(meta.get("description", ""))
    if name != sid:
        issues.append(Issue("error", f"{rel}/SKILL.md", f"name({name!r}) 必须等于目录名 {sid!r}"))
    if not NAME_RE.match(name or ""):
        issues.append(Issue("error", f"{rel}/SKILL.md", "name 只能用小写字母/数字/连字符，1-64 字符"))
    if not description:
        issues.append(Issue("error", f"{rel}/SKILL.md", "缺少 description"))
    elif len(description) < DESC_MIN_CHARS:
        issues.append(Issue("warn", f"{rel}/SKILL.md", f"description 过短（{len(description)} 字符），触发线索可能不足"))
    elif len(description) > DESC_MAX_CHARS:
        issues.append(Issue("warn", f"{rel}/SKILL.md", f"description 过长（{len(description)} 字符 > {DESC_MAX_CHARS}），建议压缩到 1-2 句"))
    if len(raw) > SKILL_HARD_CHARS:
        issues.append(Issue("error", f"{rel}/SKILL.md", f"SKILL.md {len(raw)} 字符，超过硬上限 {SKILL_HARD_CHARS}；请拆分到 references"))
    elif len(raw) > SKILL_TARGET_CHARS:
        issues.append(Issue("warn", f"{rel}/SKILL.md", f"SKILL.md {len(raw)} 字符，超过建议上限 {SKILL_TARGET_CHARS}，优先精简或拆分"))
    elif len(raw) < SKILL_TARGET_MIN_CHARS:
        issues.append(Issue("warn", f"{rel}/SKILL.md", f"SKILL.md 仅 {len(raw)} 字符，低于目标下限 {SKILL_TARGET_MIN_CHARS}，可能过于单薄；补充硬规则/流程或拆分 references"))
    if len(body.strip()) < 400:
        issues.append(Issue("warn", f"{rel}/SKILL.md", "正文过短（<400 字符），可能只是目录/占位"))

    guncat = ((meta.get("metadata") or {}).get("guncat") if isinstance(meta.get("metadata"), dict) else None) or {}
    if not isinstance(guncat, dict):
        guncat = {}
        issues.append(Issue("error", f"{rel}/SKILL.md", "metadata.guncat 必须是映射"))
    category = str(guncat.get("category", "")).strip()
    if category not in CATEGORIES:
        issues.append(Issue("error", f"{rel}/SKILL.md", f"metadata.guncat.category 非法: {category!r}；允许: {'/'.join(CATEGORIES)}"))
    interactive = guncat.get("interactive", False)
    if not isinstance(interactive, bool):
        issues.append(Issue("error", f"{rel}/SKILL.md", "metadata.guncat.interactive 必须是布尔值"))
        interactive = False
    if interactive and sid not in INTERACTIVE_IDS:
        issues.append(Issue("error", f"{rel}/SKILL.md", f"只有 {sorted(INTERACTIVE_IDS)} 可设 interactive: true"))
    if sid in INTERACTIVE_IDS and not interactive:
        issues.append(Issue("warn", f"{rel}/SKILL.md", f"{sid} 应设 interactive: true（交互模式导出文件需要）"))
    title = str(guncat.get("title", "") or sid).strip() or sid
    if guncat.get("title") is not None and not isinstance(guncat.get("title"), str):
        issues.append(Issue("error", f"{rel}/SKILL.md", "metadata.guncat.title 必须是字符串"))
    raw_resources = guncat.get("resources", {})
    if raw_resources is None:
        raw_resources = {}
    if not isinstance(raw_resources, dict):
        issues.append(Issue("error", f"{rel}/SKILL.md", "metadata.guncat.resources 必须是 文件路径→说明 的映射"))
        raw_resources = {}
    resources: list[tuple[str, str]] = []
    seen: set[str] = set()
    for rpath, rdesc in raw_resources.items():
        rpath_s = str(rpath).strip().replace("\\", "/")
        rdesc_s = norm_desc(rdesc) if isinstance(rdesc, str) else ""
        if not rpath_s or rpath_s.startswith("/") or ".." in Path(rpath_s).parts:
            issues.append(Issue("error", f"{rel}/SKILL.md", f"资源路径不安全: {rpath!r}"))
            continue
        if rpath_s == "SKILL.md":
            issues.append(Issue("error", f"{rel}/SKILL.md", "resources 不要列 SKILL.md 自身"))
            continue
        if rpath_s in seen:
            issues.append(Issue("error", f"{rel}/SKILL.md", f"资源重复登记: {rpath_s}"))
            continue
        seen.add(rpath_s)
        target = skill_dir / rpath_s
        if not target.is_file():
            issues.append(Issue("error", f"{rel}/SKILL.md", f"resources 列出的文件不存在: {rpath_s}"))
            continue
        if not rdesc_s:
            issues.append(Issue("warn", f"{rel}/SKILL.md", f"资源缺少用途说明: {rpath_s}"))
        resources.append((rpath_s, rdesc_s))

    actual: list[str] = []
    for p in sorted(skill_dir.rglob("*")):
        if p.is_dir():
            continue
        r = str(p.relative_to(skill_dir)).replace("\\", "/")
        if r == "SKILL.md":
            continue
        if any(part in BANNED_DIRS for part in p.relative_to(skill_dir).parts) or p.name in BANNED_FILES or p.suffix in (".pyc", ".pyo"):
            issues.append(Issue("error", f"{rel}/{r}", "不应随技能打包的垃圾/缓存文件"))
            continue
        actual.append(r)
        if r not in seen:
            issues.append(Issue("error", f"{rel}/{r}", "文件未在 metadata.guncat.resources 登记（load_skill 白名单需要）"))
    actual_set = set(actual)
    for rpath, _ in resources:
        if rpath not in actual_set:
            issues.append(Issue("error", f"{rel}/{rpath}", "登记了但目录中不存在"))
    # 文本引用与可疑平台残留（仅警告：skill-creator 等可能作为反例提及）
    for pat, why in SUSPICIOUS_PATTERNS:
        if pat in raw:
            issues.append(Issue("warn", f"{rel}/SKILL.md", f"包含 {pat!r}（{why}）"))
    for p in sorted(skill_dir.rglob("*.md")):
        if p.name == "SKILL.md" and p.parent == skill_dir:
            continue
        t = read_text(p)
        for pat, why in SUSPICIOUS_PATTERNS:
            if pat in t:
                issues.append(Issue("warn", f"{rel}/{p.relative_to(skill_dir)}", f"包含 {pat!r}（{why}）"))

    entry = {
        "id": sid,
        "name": title,
        "description": description,
        "category": category,
        "interactive": bool(interactive),
        "files": [{"file": f, "desc": d} for f, d in resources],
        "chars": len(raw),
        "resource_count": len(resources),
    }
    return {"entry": entry, "issues": issues}


def scan(allow_incomplete: bool = False):
    entries: list[dict] = []
    issues: list[Issue] = []
    if not SKILLS_DIR.is_dir():
        return entries, [Issue("error", str(SKILLS_DIR), "skills 目录不存在")]
    for child in sorted(SKILLS_DIR.iterdir(), key=lambda p: p.name):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in BANNED_DIRS:
            continue
        res = inspect_skill(child)
        issues.extend(res["issues"])
        if res["entry"] is not None:
            has_error = any(i.level == "error" for i in res["issues"])
            if allow_incomplete and has_error:
                continue
            entries.append(res["entry"])
    # 顶层散落文件检查
    for p in sorted(SKILLS_DIR.iterdir()):
        if p.is_file() and p.name not in (".gitkeep",):
            issues.append(Issue("warn", str(p.relative_to(ROOT)), "skills 根目录不应有散落文件（旧路由索引/CATALOG 等应清理）"))
    return entries, issues


def ts_class(entries: list[dict]) -> str:
    def j(value) -> str:
        return json.dumps(value, ensure_ascii=False)
    lines: list[str] = []
    lines.append("// AUTO-GENERATED by tooling/skills.py build. DO NOT EDIT BY HAND.")
    lines.append("// 事实源: entry/src/main/resources/rawfile/skills/<id>/SKILL.md frontmatter + 资源清单。")
    lines.append("// 修改技能后运行: python3 tooling/skills.py build")
    lines.append("")
    lines.append("export class SkillCatalogFile {")
    lines.append("  file: string;")
    lines.append("  desc: string;")
    lines.append("  constructor(file: string, desc: string) {")
    lines.append("    this.file = file;")
    lines.append("    this.desc = desc;")
    lines.append("  }")
    lines.append("}")
    lines.append("")
    lines.append("export class SkillCatalogEntry {")
    lines.append("  id: string;")
    lines.append("  name: string;")
    lines.append("  description: string;")
    lines.append("  category: string;")
    lines.append("  interactive: boolean;")
    lines.append("  files: SkillCatalogFile[];")
    lines.append("  constructor(id: string, name: string, description: string, category: string, interactive: boolean, files: SkillCatalogFile[]) {")
    lines.append("    this.id = id;")
    lines.append("    this.name = name;")
    lines.append("    this.description = description;")
    lines.append("    this.category = category;")
    lines.append("    this.interactive = interactive;")
    lines.append("    this.files = files;")
    lines.append("  }")
    lines.append("}")
    lines.append("")
    lines.append("export const SKILL_CATALOG: SkillCatalogEntry[] = [")
    for e in entries:
        lines.append("  new SkillCatalogEntry(")
        lines.append(f"    {j(e['id'])},")
        lines.append(f"    {j(e['name'])},")
        lines.append(f"    {j(e['description'])},")
        lines.append(f"    {j(e['category'])},")
        lines.append("    " + ("true" if e["interactive"] else "false") + ",")
        lines.append("    [")
        for f in e["files"]:
            lines.append(f"      new SkillCatalogFile({j(f['file'])}, {j(f['desc'])}),")
        lines.append("    ]")
        lines.append("  ),")
    lines.append("];")
    lines.append("")
    lines.append("export function skillCatalogCategoryLabel(category: string): string {")
    for k, v in CATEGORIES.items():
        lines.append(f"  if (category === {j(k)}) return {j(v)};")
    lines.append("  return category;")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def md_catalog(entries: list[dict]) -> str:
    lines: list[str] = []
    total_chars = sum(e["chars"] for e in entries)
    total_res = sum(e["resource_count"] for e in entries)
    lines.append("# 技能目录（自动生成）")
    lines.append("")
    lines.append("> 本文件由 `python3 tooling/skills.py build` 从 `entry/src/main/resources/rawfile/skills/<id>/SKILL.md` 的 frontmatter 与资源清单生成，**不要手改**。")
    lines.append("> 架构与编写规范见 [Skills v2 架构](architecture/skills.md)；新增/修改技能后运行 `check --strict` 与 `build`。")
    lines.append("")
    lines.append(f"当前共 **{len(entries)}** 支技能、**{total_res}** 个随包资源，SKILL.md 正文合计 **{total_chars:,}** 字符。")
    lines.append("")
    lines.append("| 类别 | 数量 | 代表能力 |")
    lines.append("| --- | ---: | --- |")
    for cat, label in CATEGORIES.items():
        xs = [e for e in entries if e["category"] == cat]
        if not xs:
            continue
        lines.append(f"| {label}（`{cat}`） | {len(xs)} | " + "、".join(e["name"] for e in xs) + " |")
    lines.append("")
    for cat, label in CATEGORIES.items():
        xs = [e for e in entries if e["category"] == cat]
        if not xs:
            continue
        lines.append(f"## {label}（{cat}）")
        lines.append("")
        lines.append("| 技能 | 名称 | 触发语义 | 资源 | 正文字符 |")
        lines.append("| --- | --- | --- | ---: | ---: |")
        for e in xs:
            link = f"../entry/src/main/resources/rawfile/skills/{e['id']}/SKILL.md"
            n_scripts = sum(1 for f in e["files"] if f["file"].endswith((".py", ".sh")))
            res = str(e["resource_count"])
            if n_scripts:
                res += f"（脚本 {n_scripts}）"
            desc = e["description"].replace("|", "\\|")
            lines.append(f"| [`{e['id']}`]({link}) | {e['name']} | {desc} | {res} | {e['chars']} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def print_issues(issues: list[Issue], as_json: bool = False):
    if as_json:
        print(json.dumps([i.as_dict() for i in issues], ensure_ascii=False, indent=2))
        return
    for i in issues:
        mark = "ERROR" if i.level == "error" else "WARN "
        print(f"[{mark}] {i.path}: {i.message}")


def cmd_check(args) -> int:
    entries, issues = scan(args.allow_incomplete)
    errors = [i for i in issues if i.level == "error"]
    warns = [i for i in issues if i.level == "warn"]
    if args.json:
        print(json.dumps({"entries": entries, "issues": [i.as_dict() for i in issues]}, ensure_ascii=False, indent=2))
    else:
        print_issues(issues)
        total_chars = sum(e["chars"] for e in entries)
        total_files = sum(e["resource_count"] for e in entries)
        print(f"\n技能 {len(entries)} 个 | 资源 {total_files} 个 | SKILL.md 合计 {total_chars} 字符")
        if not args.json:
            for e in entries:
                print(f"  {e['id']:<28} {e['category']:<11} {e['chars']:>5} chars  {e['resource_count']:>2} res  {e['name']}")
        print(f"错误 {len(errors)} | 警告 {len(warns)}")
    if errors:
        return 1
    if args.strict and warns:
        return 1
    return 0


def cmd_build(args) -> int:
    entries, issues = scan(args.allow_incomplete)
    errors = [i for i in issues if i.level == "error"]
    if errors and not args.allow_incomplete:
        print_issues(errors)
        print(f"\n构建中止：{len(errors)} 个错误。先修复再运行 build。", file=sys.stderr)
        return 1
    if errors and args.allow_incomplete:
        print(f"开发模式：跳过 {len(errors)} 个错误（--allow-incomplete），仅生成 {len(entries)} 个有效技能", file=sys.stderr)
    content = ts_class(entries)
    md = md_catalog(entries)
    if args.check:
        ok = True
        old = CATALOG_TS.read_text(encoding="utf-8") if CATALOG_TS.exists() else ""
        if old != content:
            print("SkillCatalog.ts 已过期，请运行: python3 tooling/skills.py build", file=sys.stderr)
            ok = False
        old_md = CATALOG_MD.read_text(encoding="utf-8") if CATALOG_MD.exists() else ""
        if old_md != md:
            print("docs/SKILLS_CATALOG.md 已过期，请运行: python3 tooling/skills.py build", file=sys.stderr)
            ok = False
        if not ok:
            return 1
        print(f"生成物已是最新（{len(entries)} 个技能）")
        return 0
    CATALOG_TS.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_TS.write_text(content, encoding="utf-8", newline="\n")
    CATALOG_MD.parent.mkdir(parents=True, exist_ok=True)
    CATALOG_MD.write_text(md, encoding="utf-8", newline="\n")
    print(f"已生成 {CATALOG_TS.relative_to(ROOT)} 与 {CATALOG_MD.relative_to(ROOT)}: {len(entries)} 个技能，{sum(e['resource_count'] for e in entries)} 个资源")
    return 0


def cmd_list(args) -> int:
    entries, issues = scan(args.allow_incomplete)
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(e["category"], []).append(e)
    for cat in CATEGORIES:
        xs = by_cat.get(cat, [])
        if not xs:
            continue
        print(f"\n[{cat}] {CATEGORIES[cat]} ({len(xs)})")
        for e in xs:
            print(f"  {e['id']:<28} {e['chars']:>5}c {e['resource_count']:>2}res  {e['name']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Guncat Skills v2 校验/目录生成工具")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("check", "build", "list"):
        p = sub.add_parser(name)
        p.add_argument("--allow-incomplete", action="store_true", help="开发期忽略有错误的技能目录")
        p.add_argument("--json", action="store_true")
        p.add_argument("--strict", action="store_true", help="check: 警告也视为失败")
        p.add_argument("--check", action="store_true", help="build: 只检查生成物是否最新，不写入")
    args = parser.parse_args()
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "build":
        return cmd_build(args)
    if args.cmd == "list":
        return cmd_list(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())

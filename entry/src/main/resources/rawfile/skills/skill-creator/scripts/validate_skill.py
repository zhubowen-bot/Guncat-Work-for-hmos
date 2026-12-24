#!/usr/bin/env python3
"""Guncat Skills v2 技能校验器（自包含，只依赖标准库 + PyYAML）。

校验一个技能目录（或 skills 根目录下的全部技能）：
- frontmatter：name / description / metadata.guncat.category / interactive / resources；
- 资源清单：登记的文件必须存在，目录内文件必须全部登记，不得携带平台垃圾或附属文档；
- 长度：SKILL.md 目标 4,000–16,000 字符（硬上限 22,000）；单份 references 建议 <= 20,000 字符；
- 禁用项：旧工具名、平台专用 CLI/SDK、浏览器自动化依赖；脚手架 TODO 占位；
- 结构：Markdown 相对链接存在、每个资源在 SKILL.md 中被提及、Python 脚本可编译。

与仓库 tooling/skills.py 的规则同源；最终入库以 `python3 tooling/skills.py check` 为准。
本脚本只读、不联网、不修改任何文件，不依赖仓库其他文件。

用法:
  python3 validate_skill.py <skill-dir | skills-root> [--strict] [--json]

示例:
  python3 .skills/skill-creator/scripts/validate_skill.py entry/src/main/resources/rawfile/skills/skill-creator
  python3 .skills/skill-creator/scripts/validate_skill.py <临时技能目录> --strict
  python3 .skills/skill-creator/scripts/validate_skill.py entry/src/main/resources/rawfile/skills --json

退出码: 0 通过（--strict 时要求零警告）；1 存在错误或 strict 下存在警告；2 用法/环境错误。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote

try:
    import yaml
except Exception as exc:  # pragma: no cover
    print(f"validate_skill: 需要 PyYAML（随包环境自带）: {exc}", file=sys.stderr)
    raise SystemExit(2)

CATEGORIES = {
    "office", "data", "research", "academic", "legal",
    "writing", "design", "business", "engineering", "meta",
}
INTERACTIVE_IDS = {"docx", "xlsx", "ppt", "svg"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

BANNED_DIRS = {"__MACOSX", ".git", "node_modules", "__pycache__", ".pytest_cache"}
BANNED_FILES = {".DS_Store", "Thumbs.db", "_meta.json"}
AUX_ROOT_FILES = {
    "README.md", "CHANGELOG.md", "QUICK_REFERENCE.md", "INSTALLATION_GUIDE.md",
    "ROUTING.md", "LICENSE.txt", "license.txt",
}

SKILL_TARGET_MIN = 4000
SKILL_TARGET_MAX = 16000
SKILL_HARD_MAX = 22000
REF_SOFT_MAX = 20000
DESC_MIN = 20
DESC_MAX = 320
DESC_REC_MIN = 80
DESC_REC_MAX = 220
BODY_MIN = 400

TEXT_SUFFIXES = {".md", ".py", ".sh", ".txt", ".json", ".yaml", ".yml"}
TODO_RE = re.compile(r"\bTODO\b|待填写|待补充")

# 文本中明确禁止的旧工具名与平台依赖（validate_skill.py 自身作为规则表除外）。
BANNED_TEXT_PATTERNS = [
    (r"\btransform_file\b", "旧数据管道 DSL 工具；改用 run_python 或技能脚本"),
    (r"\brun_js\b", "旧 JS 沙箱；技能不应依赖"),
    (r"\bsearch_web\b", "旧搜索工具名；改写「联网搜索（服务端优先，本机 local_web_search 兜底）/ web_fetch」"),
    (r"lark[-_]cli\b", "飞书/Lark 平台 CLI，本环境不可用"),
    (r"lark_oapi", "飞书/Lark SDK，本环境不可用"),
    (r"\bimport\s+lark\b", "飞书/Lark SDK，本环境不可用"),
    (r"(?<![A-Za-z0-9_])dws(?![A-Za-z0-9_])", "钉钉 dws CLI，本环境不可用"),
    (r"\bmcp__", "平台 MCP 工具名，本环境不可用"),
    (r"\bbrowser_use\b|\bbrowser-use\b", "浏览器自动化依赖，本环境不可用"),
    (r"\bplaywright\b|\bselenium\b", "浏览器自动化依赖，本环境不可用"),
    (r"\bPyPDF2\b", "旧 PDF 库；改用随包的 pypdf"),
    (r"\bwin32com\b|\bpywin32\b", "Windows COM 依赖，本环境不可用"),
]
BANNED_TEXT_COMPILED = [(re.compile(p), why) for p, why in BANNED_TEXT_PATTERNS]
SCAN_EXCLUDE_NAMES = {"validate_skill.py"}

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")


class Issue:
    def __init__(self, level: str, path: str, message: str, line: int | None = None):
        self.level = level
        self.path = path
        self.message = message
        self.line = line

    def as_dict(self) -> dict:
        d = {"level": self.level, "path": self.path, "message": self.message}
        if self.line is not None:
            d["line"] = self.line
        return d


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def parse_frontmatter(raw: str):
    """返回 (meta, body, error)。只接受文件首行 --- 开始的 YAML frontmatter。"""
    if not raw.startswith("---"):
        return None, raw, "缺少 YAML frontmatter（文件首行必须是 ---）"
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


def _strip_fences(text: str) -> str:
    """把围栏代码块替换成空行，保留行号，避免把示例代码里的链接/标签当成正文。"""
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def _check_links(skill_dir: Path, rel: str, text: str) -> list[Issue]:
    issues: list[Issue] = []
    stripped = _strip_fences(text)
    root = skill_dir.resolve()
    for lineno, line in enumerate(stripped.splitlines(), 1):
        for m in LINK_RE.finditer(line):
            target = m.group(1).strip()
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1].strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "#", "data:", "tel:")):
                continue
            clean = unquote(target.split("#", 1)[0]).strip()
            if not clean:
                continue
            if clean.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", clean):
                issues.append(Issue("warn", rel, f"Markdown 链接使用了绝对路径: {target}；改用相对技能目录的路径", lineno))
                continue
            resolved = ((skill_dir / rel).parent / clean).resolve()
            try:
                inside = resolved.relative_to(root)
            except ValueError:
                issues.append(Issue("warn", rel, f"Markdown 链接指向技能目录外: {target}", lineno))
                continue
            if not resolved.is_file():
                issues.append(Issue("error", rel, f"Markdown 链接目标不存在: {target}", lineno))
            elif inside.as_posix() != "SKILL.md" and not (skill_dir / inside.as_posix()).is_file():
                issues.append(Issue("error", rel, f"Markdown 链接目标不可读: {target}", lineno))
    return issues


def inspect_skill(
    skill_dir: Path,
    *,
    max_skill_chars: int = SKILL_HARD_MAX,
    ref_soft_max: int = REF_SOFT_MAX,
) -> tuple[dict, list[Issue]]:
    issues: list[Issue] = []
    sid = skill_dir.name

    def add(level: str, path: str, message: str, line: int | None = None) -> None:
        issues.append(Issue(level, path, message, line))

    def summary(chars: int = 0, resources: int = 0, body_chars: int = 0) -> dict:
        errors = sum(1 for i in issues if i.level == "error")
        warnings = sum(1 for i in issues if i.level == "warn")
        return {
            "id": sid,
            "path": str(skill_dir),
            "chars": chars,
            "body_chars": body_chars,
            "resources": resources,
            "errors": errors,
            "warnings": warnings,
            "issues": [i.as_dict() for i in issues],
        }

    if not skill_dir.is_dir():
        add("error", ".", "技能路径不是目录")
        return summary(), issues

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        add("error", "SKILL.md", "缺少 SKILL.md（技能唯一入口）")
        return summary(), issues
    try:
        raw = read_text(skill_md)
    except UnicodeDecodeError as exc:
        add("error", "SKILL.md", f"不是有效的 UTF-8 文本: {exc}")
        return summary(chars=skill_md.stat().st_size), issues
    except OSError as exc:
        add("error", "SKILL.md", f"无法读取: {exc}")
        return summary(), issues

    meta, body, err = parse_frontmatter(raw)
    if err:
        add("error", "SKILL.md", err)
        return summary(chars=len(raw), body_chars=len(body.strip())), issues
    assert meta is not None

    # ---- 顶层与名称/描述 ----
    for key in meta:
        if key not in {"name", "description", "metadata"}:
            add("warn", "SKILL.md", f"frontmatter 顶层字段 {key!r} 不属于 Guncat 规范（仅 name/description/metadata）")
    name = str(meta.get("name", "")).strip()
    description = norm_desc(meta.get("description", ""))
    if name != sid:
        add("error", "SKILL.md", f"name({name!r}) 必须等于目录名 {sid!r}")
    if not NAME_RE.match(name or ""):
        add("error", "SKILL.md", "name 只能用小写字母/数字/连字符，1-64 字符，且以字母或数字开头")
    if not description:
        add("error", "SKILL.md", "缺少 description")
    else:
        n = len(description)
        if n < DESC_MIN:
            add("warn", "SKILL.md", f"description 过短（{n} 字符，建议 {DESC_REC_MIN}–{DESC_REC_MAX}），触发线索可能不足")
        elif n > DESC_MAX:
            add("warn", "SKILL.md", f"description 过长（{n} 字符 > {DESC_MAX}），压到 1-2 句")
        elif n < DESC_REC_MIN:
            add("warn", "SKILL.md", f"description 偏短（{n} 字符，建议 {DESC_REC_MIN}–{DESC_REC_MAX}）")
        elif n > DESC_REC_MAX:
            add("warn", "SKILL.md", f"description 偏长（{n} 字符，建议 {DESC_REC_MAX} 以内）")

    # ---- SKILL.md 长度 ----
    if len(raw) > max_skill_chars:
        add("error", "SKILL.md", f"SKILL.md {len(raw)} 字符，超过硬上限 {max_skill_chars}；把细节拆到 references/")
    elif len(raw) > SKILL_TARGET_MAX:
        add("warn", "SKILL.md", f"SKILL.md {len(raw)} 字符，超过建议上限 {SKILL_TARGET_MAX}，优先精简或拆分")
    elif len(raw) < SKILL_TARGET_MIN:
        add("warn", "SKILL.md", f"SKILL.md 仅 {len(raw)} 字符，低于目标下限 {SKILL_TARGET_MIN}，可能仍是模板或过于单薄")
    if len(body.strip()) < BODY_MIN:
        add("warn", "SKILL.md", f"正文仅 {len(body.strip())} 字符（<{BODY_MIN}），可能只是占位")

    # ---- metadata.guncat ----
    metadata = meta.get("metadata")
    if not isinstance(metadata, dict):
        add("error", "SKILL.md", "缺少 metadata.guncat（category/interactive/resources）")
        guncat = {}
    else:
        for key in metadata:
            if key != "guncat":
                add("warn", "SKILL.md", f"metadata.{key} 不属于 Guncat 规范（仅 metadata.guncat）")
        guncat = metadata.get("guncat")
        if not isinstance(guncat, dict):
            add("error", "SKILL.md", "metadata.guncat 必须是映射")
            guncat = {}
    for key in guncat:
        if key not in {"category", "interactive", "resources", "title"}:
            add("warn", "SKILL.md", f"metadata.guncat.{key} 不是已知字段（category/interactive/resources/title）")

    category = str(guncat.get("category", "")).strip()
    if category not in CATEGORIES:
        add("error", "SKILL.md", f"metadata.guncat.category 非法: {category!r}；允许: {'/'.join(sorted(CATEGORIES))}")
    interactive = guncat.get("interactive", False)
    if not isinstance(interactive, bool):
        add("error", "SKILL.md", "metadata.guncat.interactive 必须是布尔值 true/false")
        interactive = False
    if interactive and sid not in INTERACTIVE_IDS:
        add("error", "SKILL.md", f"只有 {sorted(INTERACTIVE_IDS)} 可设 interactive: true")
    if sid in INTERACTIVE_IDS and not interactive:
        add("warn", "SKILL.md", f"{sid} 应设 interactive: true（交互模式导出文件需要）")
    if guncat.get("title") is not None and not isinstance(guncat.get("title"), str):
        add("error", "SKILL.md", "metadata.guncat.title 必须是字符串")

    # ---- resources 映射 ----
    raw_resources = guncat.get("resources", {})
    if raw_resources is None:
        raw_resources = {}
    if not isinstance(raw_resources, dict):
        add("error", "SKILL.md", "metadata.guncat.resources 必须是 文件路径→用途说明 的映射")
        raw_resources = {}
    resources: list[tuple[str, str]] = []
    seen: set[str] = set()
    targets: dict[str, Path] = {}
    for rpath, rdesc in raw_resources.items():
        rpath_s = str(rpath).strip().replace("\\", "/")
        rdesc_s = norm_desc(rdesc) if isinstance(rdesc, str) else ""
        if not rpath_s or rpath_s.startswith("/") or ".." in Path(rpath_s).parts or re.match(r"^[A-Za-z]:", rpath_s):
            add("error", "SKILL.md", f"资源路径不安全: {rpath!r}")
            continue
        if rpath_s == "SKILL.md":
            add("error", "SKILL.md", "resources 不要列 SKILL.md 自身")
            continue
        if rpath_s in seen:
            add("error", "SKILL.md", f"资源重复登记: {rpath_s}")
            continue
        seen.add(rpath_s)
        if not isinstance(rdesc, str) or not rdesc_s:
            add("warn", "SKILL.md", f"资源缺少用途说明: {rpath_s}")
        target = skill_dir / rpath_s
        if not target.is_file():
            add("error", f"{rpath_s}", f"resources 列出的文件不存在: {rpath_s}")
            continue
        targets[rpath_s] = target
        resources.append((rpath_s, rdesc_s))

    # ---- 遍历目录 ----
    actual: list[str] = []
    banned_in_actual: set[str] = set()
    for root, dirs, names in os.walk(skill_dir):
        rootp = Path(root)
        for d in sorted(dirs):
            if d in BANNED_DIRS or d == "agents":
                rel_dir = (rootp / d).relative_to(skill_dir).as_posix()
                why = "旧的 agents/ 平台元数据目录；Guncat 改为 frontmatter" if d == "agents" else "不应随技能打包的缓存/VCS/压缩垃圾目录"
                add("error", f"{rel_dir}/", why)
        dirs[:] = sorted(d for d in dirs if d not in BANNED_DIRS and d != "agents")
        for fname in sorted(names):
            p = rootp / fname
            rel = p.relative_to(skill_dir).as_posix()
            if rel == "SKILL.md":
                continue
            if p.is_symlink():
                add("error", rel, "技能内不应包含符号链接/重解析点")
                banned_in_actual.add(rel)
                continue
            suffix = p.suffix.lower()
            if fname in BANNED_FILES or suffix in {".pyc", ".pyo"} or fname == "openai.yaml":
                add("error", rel, "不应随技能打包的平台/缓存/元数据文件")
                banned_in_actual.add(rel)
                continue
            if suffix in {".zip", ".skill"}:
                add("error", rel, "技能以目录交付，不打包 zip/.skill")
                banned_in_actual.add(rel)
                continue
            if "/" not in rel and fname in AUX_ROOT_FILES:
                add("error", rel, "技能根目录不应放 README/CHANGELOG 等附属文档；内容并入 SKILL.md 或 references/")
            actual.append(rel)
            if rel not in seen:
                add("error", rel, "文件未在 metadata.guncat.resources 登记（load_skill 白名单需要）")
                continue
            # 资源文本质检
            if suffix in TEXT_SUFFIXES:
                try:
                    text = read_text(p)
                except UnicodeDecodeError as exc:
                    add("error", rel, f"不是有效的 UTF-8 文本: {exc}")
                    continue
                except OSError as exc:
                    add("error", rel, f"无法读取: {exc}")
                    continue
                if suffix == ".md":
                    for lineno, line in enumerate(text.splitlines(), 1):
                        if TODO_RE.search(line):
                            add("warn", rel, "含脚手架占位（TODO/待填写）；完成前替换或删除", lineno)
                            break
                    if rel != "SKILL.md":
                        if len(text) > ref_soft_max:
                            add("warn", rel, f"{len(text)} 字符，超过单份参考建议上限 {ref_soft_max}；按主题拆分")
                        issues.extend(_check_links(skill_dir, rel, text))
                if suffix == ".py" and fname not in SCAN_EXCLUDE_NAMES:
                    try:
                        compile(text, str(p), "exec")
                    except SyntaxError as exc:
                        add("error", rel, f"Python 语法错误: {exc.msg} (line {exc.lineno})", exc.lineno)
                if fname not in SCAN_EXCLUDE_NAMES:
                    for pat, why in BANNED_TEXT_COMPILED:
                        for lineno, line in enumerate(text.splitlines(), 1):
                            if pat.search(line):
                                add("error", rel, f"禁用项 {pat.pattern!r}：{why}", lineno)
                                break

    actual_set = set(actual) | banned_in_actual
    for rpath in seen:
        if rpath in targets and rpath not in actual_set:
            add("error", rpath, "登记了但目录中不存在或不是可用文件")
    for rpath in actual:
        if rpath in seen:
            # 资源必须在 SKILL.md 正文中被提及（frontmatter 里的登记本身不算）
            base = rpath.rsplit("/", 1)[-1]
            if rpath not in body and base not in body:
                add("warn", "SKILL.md", f"资源未在 SKILL.md 正文中提及: {rpath}（写明何时读取/运行）")

    # ---- SKILL.md 文本扫描 ----
    if len(raw) > 0:
        for lineno, line in enumerate(raw.splitlines(), 1):
            if TODO_RE.search(line):
                add("warn", "SKILL.md", "含脚手架占位（TODO/待填写）；完成前替换或删除", lineno)
                break
        for pat, why in BANNED_TEXT_COMPILED:
            for lineno, line in enumerate(raw.splitlines(), 1):
                if pat.search(line):
                    add("error", "SKILL.md", f"禁用项 {pat.pattern!r}：{why}", lineno)
                    break
    issues.extend(_check_links(skill_dir, "SKILL.md", raw))

    return summary(chars=len(raw), resources=len(resources), body_chars=len(body.strip())), issues


def validate_path(path: str | Path, *, strict: bool = False, max_skill_chars: int = SKILL_HARD_MAX) -> dict:
    p = Path(path)
    if not p.exists():
        return {"ok": False, "strict": strict, "skills": [], "errors": 1, "warnings": 0, "fatal": f"路径不存在: {path}"}
    if p.is_file():
        return {"ok": False, "strict": strict, "skills": [], "errors": 1, "warnings": 0, "fatal": f"需要技能目录，不是文件: {path}"}
    if (p / "SKILL.md").is_file():
        dirs = [p]
    else:
        dirs = [
            c for c in sorted(p.iterdir(), key=lambda x: x.name)
            if c.is_dir() and not c.name.startswith(".") and (c / "SKILL.md").is_file()
        ]
        if not dirs:
            return {"ok": False, "strict": strict, "skills": [], "errors": 1, "warnings": 0,
                    "fatal": f"未找到技能目录（需要 <dir>/SKILL.md 或包含技能子目录的 skills 根）: {path}"}
    skills: list[dict] = []
    for d in dirs:
        s, iss = inspect_skill(d, max_skill_chars=max_skill_chars)
        # 重新计算，确保与 issues 一致
        s["errors"] = sum(1 for i in iss if i.level == "error")
        s["warnings"] = sum(1 for i in iss if i.level == "warn")
        s["issues"] = [i.as_dict() for i in iss]
        skills.append(s)
    errors = sum(s["errors"] for s in skills)
    warnings = sum(s["warnings"] for s in skills)
    ok = errors == 0 and not (strict and warnings > 0)
    return {"ok": ok, "strict": strict, "skills": skills, "errors": errors, "warnings": warnings}


def render_report(report: dict) -> str:
    lines: list[str] = []
    if report.get("fatal"):
        lines.append(f"[ERROR] {report['fatal']}")
        lines.append("校验未通过：错误 1，警告 0")
        return "\n".join(lines)
    for s in report["skills"]:
        for issue in s["issues"]:
            mark = "ERROR" if issue["level"] == "error" else "WARN "
            loc = f"{s['id']}/{issue['path']}"
            if issue.get("line"):
                loc += f":{issue['line']}"
            lines.append(f"[{mark}] {loc}: {issue['message']}")
        lines.append(
            f"技能 {s['id']}: 错误 {s['errors']} | 警告 {s['warnings']} | SKILL.md {s['chars']} 字符 | 资源 {s['resources']} 个"
        )
    verdict = "通过" if report["ok"] else "未通过"
    lines.append(f"校验{verdict}：技能 {len(report['skills'])} 个，错误 {report['errors']}，警告 {report['warnings']}（strict={report['strict']}）")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="validate_skill.py",
        description="校验 Guncat Skills v2 技能目录的 frontmatter、资源清单、长度、禁用项与链接。",
        epilog=(
            "示例:\n"
            "  python3 validate_skill.py entry/src/main/resources/rawfile/skills/skill-creator\n"
            "  python3 validate_skill.py <临时技能目录> --strict\n"
            "  python3 validate_skill.py entry/src/main/resources/rawfile/skills --json"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("path", help="技能目录（含 SKILL.md）或 skills 根目录（校验其下全部技能）")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（交付前/CI 推荐）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告（含每条问题与统计）")
    parser.add_argument("--max-skill-chars", type=int, default=SKILL_HARD_MAX, help=f"SKILL.md 硬上限，默认 {SKILL_HARD_MAX}")
    args = parser.parse_args(argv)
    if args.max_skill_chars < SKILL_TARGET_MAX:
        parser.error("--max-skill-chars 不能低于建议上限 16000")
    report = validate_path(args.path, strict=args.strict, max_skill_chars=args.max_skill_chars)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

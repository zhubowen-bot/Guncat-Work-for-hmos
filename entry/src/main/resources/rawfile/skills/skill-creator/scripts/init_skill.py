#!/usr/bin/env python3
"""初始化一个符合 Guncat Skills v2 规范的技能目录。

生成内容：
- <path>/<name>/SKILL.md：带合法 frontmatter（name / description / metadata.guncat）与带 TODO 的工作流脚手架；
- 按 --resources 创建并登记占位资源：references/domain-notes.md、scripts/helper.py、assets/template.md；
- 创建后自动调用同目录 validate_skill.py 自检（占位 TODO 只算警告，非 strict 下通过）。

规范要点：
- 默认输出到仓库 entry/src/main/resources/rawfile/skills/（可用 --path 指向任意目录/临时目录）；
- 只创建新目录，拒绝覆盖已存在的技能；不生成 agents/openai.yaml 等旧平台元数据；
- category 必填；只有 docx/xlsx/ppt/svg 可以 --interactive。

用法:
  python3 init_skill.py <skill-name> --category <cat> [--path DIR] [--description TEXT]
                        [--interactive] [--resources references,scripts,assets]

示例:
  python3 .skills/skill-creator/scripts/init_skill.py invoice-reconcile --category office \\
      --description "当用户要对账、核对发票与流水差异时使用。覆盖匹配、差异归因与调整建议；不用于记账凭证录入。" \\
      --resources references,scripts
  python3 init_skill.py demo-skill --category meta --path /tmp/skills

退出码: 0 创建成功且自检无错误；1 已创建但自检发现错误；2 参数/路径错误。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
CATEGORIES = (
    "office", "data", "research", "academic", "legal",
    "writing", "design", "business", "engineering", "meta",
)
INTERACTIVE_IDS = {"docx", "xlsx", "ppt", "svg"}
DEFAULT_SKILLS_PATH = "entry/src/main/resources/rawfile/skills"
RESOURCE_ORDER = ("references", "scripts", "assets")
DEFAULT_DESCRIPTION = "TODO：用 1-2 句写清「做什么 + 何时触发 + 边界」；替换本段后运行 validate_skill.py 自检。"
RESOURCE_DESC = "TODO：一句话说明用途与何时读取/运行"

PLACEHOLDER_FILES = {
    "references": (
        "references/domain-notes.md",
        """# 领域参考（脚手架）

TODO：把这里替换为模型不会天然知道的规则、口径、清单或模板。每份参考只服务一个主题，建议不超过 20,000 字符。

- 何时读取：TODO
- 核心规则 / 公式 / 字段：TODO
- 常见失败与边界：TODO
""",
    ),
    "scripts": (
        "scripts/helper.py",
        '''#!/usr/bin/env python3
"""占位脚本：替换为确定性逻辑；保留 --help、可读错误信息与工作区相对路径。"""

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="TODO：一句话说明脚本用途")
    parser.add_argument("input", nargs="?", help="TODO：输入文件（工作区相对路径）")
    args = parser.parse_args()
    print("TODO: implement this helper", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
''',
    ),
    "assets": (
        "assets/template.md",
        """# 交付模板（脚手架）

TODO：放会被复制、填写或交付给用户的模板/素材；不要写模型操作说明。

## 标题

- 字段：TODO
""",
    ),
}


def render_skill_md(name: str, desc: str, category: str, interactive: bool, resources: list[str]) -> str:
    res_lines: list[str] = []
    if resources:
        res_lines.append("    resources:")
        for rpath in resources:
            res_lines.append(f"      {rpath}: {json.dumps(RESOURCE_DESC, ensure_ascii=False)}")
    else:
        res_lines.append("    resources: {}")
    front = "\n".join(
        [
            "---",
            f"name: {name}",
            "description: >-",
            f"  {desc}",
            "metadata:",
            "  guncat:",
            f"    category: {category}",
            f"    interactive: {'true' if interactive else 'false'}",
            *res_lines,
            "---",
        ]
    )
    if resources:
        nav = "\n".join(
            f"- [{rpath.rsplit('/', 1)[-1]}]({rpath})：TODO：写清何时读取/运行/使用这份资源。"
            for rpath in resources
        )
    else:
        nav = "当前没有额外资源。需要领域细节、确定性脚本或交付模板时，再新增 references/、scripts/ 或 assets/，并同步登记到 frontmatter 的 metadata.guncat.resources。"
    body = f"""
# {name}

TODO：把本文件写到 4,000–16,000 字符（硬上限 22,000）。只保留模型不会天然做对的流程、领域硬约束、可执行清单与验收；细节移到 references/。完成后删除所有 TODO。

## 何时使用

- 触发：TODO：写出用户会说的具体请求、任务对象与触发词。
- 不适用：TODO：列出相似但不应触发的任务，或交给其他技能的边界。

## 工作流

1. TODO：先读哪些输入、需要哪些前置确认。
2. TODO：核心步骤与决策分支；哪一步必须用脚本/计算而不是心算。
3. TODO：停止条件与失败时的降级路径。

## 工具与脚本

只写本环境真实可用的工具：read_file / write_file / edit / run_python / shell / 联网搜索（服务端优先，本机 local_web_search 兜底）/ web_fetch。不要依赖旧数据管道、旧 JS 沙箱、平台专用 CLI、浏览器自动化或 MCP 服务。

TODO：说明何时用 run_python 做确定性计算、何时用技能自带脚本（先 extract_skill_assets("{name}") 释放到 .skills/{name}/）。

## 输出与验收

TODO：交付格式、必含字段/文件、可复算的验收标准，以及最常见的失败模式。

## 参考文件导航

{nav}
"""
    return front + "\n" + body.lstrip("\n")


def parse_resources(raw: str | None) -> list[str]:
    if not raw:
        return []
    items: list[str] = []
    for part in raw.replace(" ", ",").split(","):
        part = part.strip().strip("/")
        if not part:
            continue
        if part == "all":
            items.extend(RESOURCE_ORDER)
        elif part in RESOURCE_ORDER:
            items.append(part)
        else:
            raise ValueError(f"未知资源类型 {part!r}；可选: {', '.join(RESOURCE_ORDER)} 或 all")
    seen: set[str] = set()
    ordered: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def run_validator(target: Path) -> int:
    validator = Path(__file__).resolve().with_name("validate_skill.py")
    if not validator.is_file():
        print("提示：未找到同目录 validate_skill.py，跳过自检；请稍后手动校验。")
        return 0
    try:
        spec = importlib.util.spec_from_file_location("_guncat_validate_skill", validator)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        report = mod.validate_path(target)
        print(mod.render_report(report))
        return 0 if report["ok"] else 1
    except Exception as exc:  # 自检失败不应抹掉已创建的文件
        print(f"提示：自检执行失败（{exc}）；可稍后手动运行 validate_skill.py {target}")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="init_skill.py",
        description="初始化一个符合 Guncat Skills v2 规范的技能目录（SKILL.md + 可选资源脚手架）。",
        epilog=(
            "示例:\n"
            "  python3 init_skill.py invoice-reconcile --category office --resources references,scripts\n"
            "  python3 init_skill.py demo-skill --category meta --path /tmp/skills --resources references\n"
            "  python3 init_skill.py chart-style --category design --description \"当用户要统一图表风格时使用。……\""
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("name", help="技能 id（小写字母/数字/连字符，1-64 字符），也是目录名")
    parser.add_argument("--path", default=DEFAULT_SKILLS_PATH, help=f"技能根目录，默认 {DEFAULT_SKILLS_PATH}（相对当前工作区）")
    parser.add_argument("--category", required=True, choices=list(CATEGORIES), help="metadata.guncat.category（必填）")
    parser.add_argument("--description", default=None, help="description：做什么 + 何时触发 + 边界（建议 80–220 字符）")
    parser.add_argument("--interactive", action="store_true", help="仅 docx/xlsx/ppt/svg 可设的 interactive: true")
    parser.add_argument("--resources", default="", help="要创建的占位资源，逗号分隔：references,scripts,assets 或 all；默认不创建")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    name = args.name.strip()
    if not NAME_RE.match(name):
        print(f"错误：技能名 {args.name!r} 不合法；只能用小写字母/数字/连字符，1-64 字符，且以字母或数字开头。", file=sys.stderr)
        return 2
    if args.interactive and name not in INTERACTIVE_IDS:
        print(f"错误：只有 {', '.join(sorted(INTERACTIVE_IDS))} 可以设 --interactive；{name} 应保持 interactive: false。", file=sys.stderr)
        return 2
    try:
        chosen = parse_resources(args.resources)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    desc = re.sub(r"\s+", " ", args.description).strip() if args.description else DEFAULT_DESCRIPTION
    if not desc:
        desc = DEFAULT_DESCRIPTION

    root = Path(args.path)
    target = root / name
    if target.exists():
        print(f"错误：技能目录已存在，拒绝覆盖: {target}\n     修改已有技能请直接编辑；新建请换一个技能 id。", file=sys.stderr)
        return 2
    try:
        target.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        print(f"错误：无法创建目录 {target}: {exc}", file=sys.stderr)
        return 2

    resource_paths: list[str] = []
    created: list[str] = ["SKILL.md"]
    try:
        (target / "SKILL.md").write_text(
            render_skill_md(name, desc, args.category, bool(args.interactive), []),
            encoding="utf-8",
            newline="\n",
        )
        # 先创建资源文件，再把它们写进 frontmatter
        pending: list[tuple[str, str]] = []
        for kind in chosen:
            rel, body = PLACEHOLDER_FILES[kind]
            pending.append((rel, body))
        for rel, body in pending:
            resource_paths.append(rel)
        (target / "SKILL.md").write_text(
            render_skill_md(name, desc, args.category, bool(args.interactive), resource_paths),
            encoding="utf-8",
            newline="\n",
        )
        for rel, body in pending:
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(body, encoding="utf-8", newline="\n")
            created.append(rel)
    except OSError as exc:
        print(f"错误：写入技能文件失败: {exc}；已创建部分文件位于 {target}，请检查后手动清理。", file=sys.stderr)
        return 2

    print(f"已创建技能目录: {target}")
    for rel in created:
        print(f"  - {rel}")
    if args.description is None:
        print("提示：未提供 --description，已写入 TODO 占位，请替换为 1-2 句触发描述（建议 80–220 字符）。")
    elif not (80 <= len(desc) <= 220):
        print(f"提示：description 当前 {len(desc)} 字符；建议控制在 80–220 字符（硬上限 320）。")
    print("下一步：填写 SKILL.md 与资源占位 → 删除 TODO → extract_skill_assets 验证脚本 → validate_skill.py <dir> --strict")
    print("— 自检结果 —")
    return run_validator(target)


if __name__ == "__main__":
    sys.exit(main())

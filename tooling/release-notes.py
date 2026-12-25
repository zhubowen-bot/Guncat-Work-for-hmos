#!/usr/bin/env python3
"""同步并校验应用内更新日志的随包发布说明。

用法:
    python3 tooling/release-notes.py --sync
    python3 tooling/release-notes.py --check
    python3 tooling/release-notes.py

事实源: docs/releases/*.md
随包副本: entry/src/main/resources/rawfile/releases/*.md
固定顺序清单: entry/src/main/ets/common/ReleaseNotes.ts

--sync 只原样复制文件并清理多余副本，不决定展示顺序；
--check 校验副本字节一致、无遗漏/多余文件，以及固定清单覆盖全部发布说明。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "docs" / "releases"
RAW_DIR = ROOT / "entry" / "src" / "main" / "resources" / "rawfile" / "releases"
MANIFEST = ROOT / "entry" / "src" / "main" / "ets" / "common" / "ReleaseNotes.ts"
MANIFEST_ENTRY_RE = re.compile(
    r"new\s+ReleaseNoteItem\(\s*['\"]releases/([^'\"]+\.md)['\"]\s*,",
    re.M,
)


def source_files() -> list[Path]:
    return list(SOURCE_DIR.glob("*.md"))


def sync() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    sources = source_files()
    source_names = {path.name for path in sources}
    for source in sources:
        (RAW_DIR / source.name).write_bytes(source.read_bytes())
    for raw in RAW_DIR.glob("*.md"):
        if raw.name not in source_names:
            raw.unlink()
    print(
        f"[release-notes] 已同步 {len(sources)} 篇发布说明到 "
        f"{RAW_DIR.relative_to(ROOT)}；展示顺序仍由 ReleaseNotes.ts 手工维护。"
    )
    return 0


def check() -> int:
    errors: list[str] = []
    sources = source_files()
    source_names = {path.name for path in sources}

    if not sources:
        errors.append("docs/releases/ 下没有发布说明")
    if not RAW_DIR.is_dir():
        errors.append(f"缺少随包目录 {RAW_DIR.relative_to(ROOT)}")
    else:
        raw_names = {path.name for path in RAW_DIR.glob("*.md")}
        for missing in sorted(source_names - raw_names):
            errors.append(f"随包目录缺少 {missing}")
        for extra in sorted(raw_names - source_names):
            errors.append(f"随包目录存在多余文件 {extra}")
        for source in sources:
            raw = RAW_DIR / source.name
            if raw.is_file() and raw.read_bytes() != source.read_bytes():
                errors.append(f"随包副本与源文件不一致: {source.name}")

    if not MANIFEST.is_file():
        errors.append(f"缺少固定顺序清单 {MANIFEST.relative_to(ROOT)}")
    else:
        manifest_text = MANIFEST.read_text(encoding="utf-8")
        entries = MANIFEST_ENTRY_RE.findall(manifest_text)
        seen: set[str] = set()
        for name in entries:
            if name in seen:
                errors.append(f"固定顺序清单重复登记 {name}")
            seen.add(name)
            if name not in source_names:
                errors.append(f"固定顺序清单登记了不存在的发布说明 {name}")
        for missing in sorted(source_names - seen):
            errors.append(f"固定顺序清单遗漏 {missing}")
        if not entries:
            errors.append("固定顺序清单没有登记任何发布说明")

    if errors:
        for error in errors:
            print(f"[release-notes] FAIL: {error}", file=sys.stderr)
        return 1
    print(
        f"[release-notes] PASS: {len(sources)} 篇发布说明已随包，"
        "内容一致且固定顺序清单覆盖完整。"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="同步并校验应用内更新日志")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync", action="store_true", help="原样复制 docs/releases/*.md")
    mode.add_argument("--check", action="store_true", help="检查副本与固定清单是否完整一致")
    args = parser.parse_args()
    if args.sync:
        return sync()
    return check()


if __name__ == "__main__":
    sys.exit(main())

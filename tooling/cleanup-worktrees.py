#!/usr/bin/env python3
"""安全清理已经并入 main 的历史 Git worktree。

用法:
    python3 tooling/cleanup-worktrees.py
    python3 tooling/cleanup-worktrees.py --apply
    python3 tooling/cleanup-worktrees.py --apply --min-age-hours 72

默认只演练，传入 --apply 才删除。脚本只处理仓库 `.tmp/worktrees/` 中已在
Git 注册的 worktree，并要求工作区干净、分支头不等于 main、分支头已并入
main、未锁定且最近提交早于保留时长。脚本不使用 --force，不删除本地分支，
也不处理未注册目录。
"""

from __future__ import annotations

import argparse
import dataclasses
import pathlib
import subprocess
import sys
import time
from typing import Sequence

ROOT = pathlib.Path(__file__).resolve().parent.parent


@dataclasses.dataclass(frozen=True)
class Worktree:
    path: pathlib.Path
    head: str
    branch: str | None
    locked: bool = False
    prunable: bool = False


@dataclasses.dataclass(frozen=True)
class Candidate:
    worktree: Worktree
    age_hours: float | None
    reason: str
    eligible: bool
    inspection_failed: bool = False


def reconfigure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def run_git(root: pathlib.Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    command = ["git", "-C", str(root), "-c", "core.longpaths=true", *args]
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("执行 Git 失败: %s" % exc) from exc
    if check and proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "exit %d" % proc.returncode
        raise RuntimeError("执行 Git 失败: %s" % detail)
    return proc


def parse_worktrees(output: str) -> list[Worktree]:
    records: list[Worktree] = []
    current: dict[str, object] = {}

    def flush() -> None:
        if not current:
            return
        path_value = current.get("path")
        head_value = current.get("head")
        if not isinstance(path_value, pathlib.Path) or not isinstance(head_value, str):
            current.clear()
            return
        branch_value = current.get("branch")
        records.append(
            Worktree(
                path=path_value,
                head=head_value,
                branch=branch_value if isinstance(branch_value, str) else None,
                locked=bool(current.get("locked", False)),
                prunable=bool(current.get("prunable", False)),
            )
        )
        current.clear()

    for line in output.splitlines():
        if not line.strip():
            flush()
            continue
        key, _, value = line.partition(" ")
        if key == "worktree":
            current["path"] = pathlib.Path(value)
        elif key == "HEAD":
            current["head"] = value
        elif key == "branch":
            current["branch"] = value.removeprefix("refs/heads/")
        elif key == "locked":
            current["locked"] = True
        elif key == "prunable":
            current["prunable"] = True
    flush()
    return records


def is_inside(path: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        relative = path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return bool(relative.parts)


def is_ancestor(root: pathlib.Path, ancestor: str, descendant: str) -> bool:
    proc = run_git(root, "merge-base", "--is-ancestor", ancestor, descendant, check=False)
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    detail = proc.stderr.strip() or proc.stdout.strip() or "exit %d" % proc.returncode
    raise RuntimeError("无法判断提交关系: %s" % detail)


def classify(
    root: pathlib.Path,
    worktree_base: pathlib.Path,
    worktree: Worktree,
    main_oid: str,
    min_age_hours: float,
    now: float,
) -> Candidate:
    if not is_inside(worktree.path, worktree_base):
        return Candidate(worktree, None, "不在 .tmp/worktrees 内", False)
    if worktree.locked:
        return Candidate(worktree, None, "worktree 已锁定", False)
    if worktree.prunable:
        return Candidate(worktree, None, "worktree 记录可 prune", False)
    if worktree.branch is None:
        return Candidate(worktree, None, "处于 detached HEAD", False)
    if worktree.head == main_oid:
        return Candidate(worktree, None, "与 main 指向同一提交", False)
    if not is_ancestor(root, worktree.head, main_oid):
        return Candidate(worktree, None, "分支尚未并入 main", False)

    status = run_git(root, "-C", str(worktree.path), "status", "--porcelain=v1", "--untracked-files=normal")
    if status.stdout.strip():
        return Candidate(worktree, None, "存在未提交或未跟踪改动", False)

    timestamp = run_git(root, "show", "-s", "--format=%ct", worktree.head).stdout.strip()
    if not timestamp:
        return Candidate(worktree, None, "无法读取最新提交时间", False)
    age_seconds = max(0.0, now - float(timestamp))
    age_hours = age_seconds / 3600.0
    if age_hours < min_age_hours:
        return Candidate(
            worktree,
            age_hours,
            "最近提交距今 %.1f 小时，短于保留期 %.1f 小时" % (age_hours, min_age_hours),
            False,
        )
    return Candidate(
        worktree,
        age_hours,
        "分支已并入 main，工作区干净，最近提交距今 %.1f 小时" % age_hours,
        True,
    )


def display_name(worktree: Worktree) -> str:
    return worktree.path.name


def cleanup(
    repo_root: pathlib.Path,
    min_age_hours: float,
    apply: bool,
    now: float | None = None,
) -> int:
    root = repo_root.resolve()
    worktree_base = root / ".tmp" / "worktrees"
    if not worktree_base.is_dir():
        print("未发现 %s，无需清理。" % worktree_base)
        return 0

    main_oid = run_git(root, "rev-parse", "--verify", "refs/heads/main").stdout.strip()
    worktrees = parse_worktrees(run_git(root, "worktree", "list", "--porcelain").stdout)
    registered = {item.path.resolve() for item in worktrees}
    current_time = time.time() if now is None else now
    candidates: list[Candidate] = []
    failed = 0

    for worktree in worktrees:
        if worktree.path.resolve() == root:
            continue
        if is_inside(worktree.path, worktree_base):
            try:
                candidate = classify(
                    root,
                    worktree_base,
                    worktree,
                    main_oid,
                    min_age_hours,
                    current_time,
                )
            except RuntimeError as exc:
                candidate = Candidate(worktree, None, "检查失败：%s" % exc, False, True)
            candidates.append(candidate)

    unregistered = 0
    for child in worktree_base.iterdir():
        if child.is_dir() and child.resolve() not in registered:
            unregistered += 1
            print("保留 %s：未在 Git worktree 注册，不自动处理" % child.name)

    eligible = 0
    removed = 0
    preserved = 0
    for candidate in candidates:
        worktree = candidate.worktree
        name = display_name(worktree)
        if not candidate.eligible:
            preserved += 1
            if candidate.inspection_failed:
                failed += 1
                print("保留 %s：%s" % (name, candidate.reason), file=sys.stderr)
            else:
                print("保留 %s：%s" % (name, candidate.reason))
            continue
        eligible += 1
        if not apply:
            print("演练可清理 %s（%s）：%s" % (name, worktree.branch, candidate.reason))
            continue
        proc = run_git(
            root,
            "worktree",
            "remove",
            str(worktree.path),
            check=False,
        )
        if proc.returncode == 0:
            removed += 1
            print("已清理 %s（%s）：%s" % (name, worktree.branch, candidate.reason))
        else:
            failed += 1
            detail = proc.stderr.strip() or proc.stdout.strip() or "exit %d" % proc.returncode
            print("清理失败 %s：%s" % (name, detail), file=sys.stderr)

    print(
        "清理完成：可清理候选 %d，已删除 %d，演练未删 %d，未满足条件 %d，未注册保留 %d，失败 %d。"
        % (
            eligible,
            removed,
            eligible - removed - failed if not apply else 0,
            preserved,
            unregistered,
            failed,
        )
    )
    if not apply and eligible:
        print("当前仅演练；确认后加 --apply 执行清理。")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="安全清理已经并入 main 的历史 Git worktree。",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="实际删除候选目录；默认只演练",
    )
    parser.add_argument(
        "--min-age-hours",
        type=float,
        default=24.0,
        metavar="HOURS",
        help="最近提交需早于该小时数才允许清理（默认 24）",
    )
    return parser


def main(argv: Sequence[str] | None = None, repo_root: pathlib.Path | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.min_age_hours < 0:
        parser.error("--min-age-hours 不能为负数")
    return cleanup(
        ROOT if repo_root is None else repo_root,
        min_age_hours=args.min_age_hours,
        apply=args.apply,
    )


if __name__ == "__main__":
    reconfigure_streams()
    sys.exit(main())

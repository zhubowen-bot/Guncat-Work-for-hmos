#!/usr/bin/env python3
"""tooling/cleanup-worktrees.py 的安全边界回归测试。

用法:
    python3 tools/test-cleanup-worktrees.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "tooling" / "cleanup-worktrees.py"


def load_cleaner():
    name = "cleanup_worktrees_under_test"
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot import %s" % SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run_git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "core.longpaths=true", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def commit_env(timestamp: int) -> dict[str, str]:
    env = os.environ.copy()
    value = "@%d +0000" % timestamp
    env["GIT_AUTHOR_DATE"] = value
    env["GIT_COMMITTER_DATE"] = value
    return env


class CleanupWorktreesSelfTest(unittest.TestCase):
    def setUp(self):
        self.cleaner = load_cleaner()
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        run_git(self.repo, "init", "-b", "main")
        run_git(self.repo, "config", "core.longpaths", "true")
        run_git(self.repo, "config", "user.name", "Cleanup Test")
        run_git(self.repo, "config", "user.email", "cleanup@example.com")
        (self.repo / ".gitignore").write_text(".tmp/\nentry/build/\n", encoding="utf-8")
        (self.repo / "base.txt").write_text("base\n", encoding="utf-8")
        run_git(self.repo, "add", ".gitignore", "base.txt")
        run_git(self.repo, "commit", "-m", "base", env=commit_env(int(time.time()) - 96 * 3600))

    def tearDown(self):
        self.temp.cleanup()

    def make_worktree(self, name: str, branch: str, location: Path | None = None) -> Path:
        target = location or self.repo / ".tmp" / "worktrees" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        run_git(self.repo, "worktree", "add", "-b", branch, str(target), "main")
        return target

    def commit_old(self, worktree: Path, filename: str, content: str) -> None:
        (worktree / filename).write_text(content, encoding="utf-8")
        run_git(worktree, "add", filename)
        run_git(worktree, "commit", "-m", "change %s" % filename, env=commit_env(int(time.time()) - 48 * 3600))

    def merge_branch(self, branch: str) -> None:
        run_git(self.repo, "merge", "--no-ff", "--no-edit", branch)

    def corrupt_index(self, worktree: Path) -> None:
        git_dir = Path(run_git(worktree, "rev-parse", "--absolute-git-dir").stdout.strip())
        (git_dir / "index").write_bytes(b"not a git index")

    def add_long_ignored_path(self, worktree: Path) -> None:
        segments = ["a" * 40] * 8
        path = worktree / "entry" / "build" / Path(*segments) / "cache.bin"
        if os.name == "nt":
            extended_parent = "\\\\?\\" + str(path.parent)
            extended_file = "\\\\?\\" + str(path)
            os.makedirs(extended_parent, exist_ok=True)
            with open(extended_file, "w", encoding="utf-8") as handle:
                handle.write("ignored cache\n")
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("ignored cache\n", encoding="utf-8")

    def test_dry_run_then_apply_only_removes_safe_registered_worktree(self):
        merged = self.make_worktree("merged-clean", "feat/merged")
        self.commit_old(merged, "merged.txt", "merged\n")
        self.merge_branch("feat/merged")
        self.add_long_ignored_path(merged)

        fresh = self.make_worktree("fresh-merged", "feat/fresh")
        (fresh / "fresh.txt").write_text("fresh\n", encoding="utf-8")
        run_git(fresh, "add", "fresh.txt")
        run_git(fresh, "commit", "-m", "fresh", env=commit_env(int(time.time()) - 3600))
        self.merge_branch("feat/fresh")

        dirty = self.make_worktree("dirty-merged", "feat/dirty")
        self.commit_old(dirty, "dirty.txt", "committed\n")
        self.merge_branch("feat/dirty")
        (dirty / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")

        unmerged = self.make_worktree("unmerged", "feat/unmerged")
        self.commit_old(unmerged, "unmerged.txt", "unmerged\n")

        outside = self.make_worktree(
            "outside",
            "feat/outside",
            location=Path(self.temp.name) / "outside-worktree",
        )
        self.commit_old(outside, "outside.txt", "outside\n")
        self.merge_branch("feat/outside")

        no_commit = self.make_worktree("no-commit", "feat/no-commit")
        stray = self.repo / ".tmp" / "worktrees" / "stray"
        stray.mkdir(parents=True)
        (stray / "keep.txt").write_text("unknown\n", encoding="utf-8")

        dry_output = io.StringIO()
        with contextlib.redirect_stdout(dry_output):
            code = self.cleaner.main(["--min-age-hours", "24"], repo_root=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(merged.exists())
        self.assertIn("演练可清理 merged-clean", dry_output.getvalue())
        self.assertIn("保留 stray", dry_output.getvalue())

        apply_output = io.StringIO()
        with contextlib.redirect_stdout(apply_output):
            code = self.cleaner.main(
                ["--apply", "--min-age-hours", "24"],
                repo_root=self.repo,
            )
        self.assertEqual(code, 0)
        self.assertFalse(merged.exists())
        self.assertTrue(fresh.exists())
        self.assertTrue(dirty.exists())
        self.assertTrue(unmerged.exists())
        self.assertTrue(outside.exists())
        self.assertTrue(no_commit.exists())
        self.assertTrue(stray.exists())
        self.assertIn("已清理 merged-clean", apply_output.getvalue())

        proc = run_git(self.repo, "show-ref", "--verify", "--quiet", "refs/heads/feat/merged")
        self.assertEqual(proc.returncode, 0)

    def test_single_inspection_failure_preserves_item_and_continues(self):
        broken = self.make_worktree("broken-index", "feat/broken-index")
        self.commit_old(broken, "broken.txt", "broken\n")
        self.merge_branch("feat/broken-index")
        self.corrupt_index(broken)

        healthy = self.make_worktree("healthy-after-broken", "feat/healthy")
        self.commit_old(healthy, "healthy.txt", "healthy\n")
        self.merge_branch("feat/healthy")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = self.cleaner.main(
                ["--apply", "--min-age-hours", "24"],
                repo_root=self.repo,
            )

        self.assertEqual(code, 1)
        self.assertTrue(broken.exists())
        self.assertFalse(healthy.exists())
        self.assertIn("保留 broken-index：检查失败", stderr.getvalue())
        self.assertIn("已清理 healthy-after-broken", stdout.getvalue())
        self.assertIn("失败 1", stdout.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""tooling/ai-review.py 的纯逻辑与流程单测（不访问网络）。"""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tooling" / "ai-review.py"
SPEC = importlib.util.spec_from_file_location("guncat_ai_review", SCRIPT)
assert SPEC and SPEC.loader
ai_review = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ai_review
SPEC.loader.exec_module(ai_review)


_step_summary_env = "GITHUB_STEP_SUMMARY"
_saved_step_summary: str | None = None
_step_summary_dir: tempfile.TemporaryDirectory[str] | None = None


def setUpModule() -> None:
    global _saved_step_summary, _step_summary_dir
    _saved_step_summary = os.environ.get(_step_summary_env)
    _step_summary_dir = tempfile.TemporaryDirectory()
    os.environ[_step_summary_env] = str(
        pathlib.Path(_step_summary_dir.name) / "step-summary.md"
    )


def tearDownModule() -> None:
    if _saved_step_summary is None:
        os.environ.pop(_step_summary_env, None)
    else:
        os.environ[_step_summary_env] = _saved_step_summary
    if _step_summary_dir is not None:
        _step_summary_dir.cleanup()


REPO = "zhubowen-bot/Guncat-Work-for-hmos"
SHA = "1111111111111111111111111111111111111111"


def make_pr(**overrides):
    data = {
        "number": 42,
        "state": "open",
        "merged": False,
        "draft": False,
        "title": "docs: 更新说明",
        "body": "",
        "labels": [],
        "user": {"login": "zhubowen-bot"},
        "author_association": "OWNER",
        "head": {
            "sha": SHA,
            "ref": "feat/demo",
            "repo": {"full_name": REPO},
        },
        "base": {"ref": "main"},
        "changed_files": 1,
    }
    data.update(overrides)
    return data


DOC_FILES = [
    {
        "filename": "docs/readme.md",
        "status": "modified",
        "additions": 1,
        "deletions": 0,
        "patch": "@@ -1,1 +1,2 @@\n line\n+new line",
    }
]
APP_FILES = [
    {
        "filename": "entry/src/main/ets/common/Foo.ets",
        "status": "modified",
        "additions": 1,
        "deletions": 0,
        "patch": "@@ -10,1 +10,2 @@\n const a = 1;\n+const b = a + 1;",
    }
]


def make_check_run(
    name="CodeRabbit",
    status="in_progress",
    conclusion=None,
    app_slug="",
    completed_at=None,
):
    data = {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "app": {"slug": app_slug},
        "output": {},
    }
    if completed_at is not None:
        data["completed_at"] = completed_at
    return data


def make_comment(login, body, created_at="2026-12-23T00:00:00Z", **extra):
    data = {
        "user": {"login": login},
        "body": body,
        "created_at": created_at,
    }
    data.update(extra)
    return data


class FakeGitHub:
    def __init__(self, pr, files, commits=None, latest_pr=None):
        self.repo = REPO
        self.pr_versions = [pr]
        if latest_pr is not None:
            self.pr_versions.append(latest_pr)
        self.files = files
        self.commits = commits or [
            {"commit": {"message": "docs: 更新说明"}}
        ]
        self.calls = []
        self.inline_comments = []
        self.issue_comments = []
        self.merge_requests = []
        self.bot_issue_comments = []
        self.reviews = []
        self.review_comments = []
        self.check_runs = []
        self.check_run_responses = None
        self.open_issues = []
        self.created_issues = []
        self.issue_updates = []
        self.issue_thread_comments = []
        self.file_contents = {}
        self.contents_responses = {}
        self.blobs = []
        self.trees = []
        self.git_commits = []
        self.created_refs = []
        self.updated_refs = []
        self.dispatches = []
        self.ai_review_dispatches = []
        self.created_pulls = []
        self.existing_refs = {}
        self.main_sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        self.ci_runs = None
        self.collaborator_permissions = {}
        self.tree_contents = {"base-tree-sha": []}
        self._pr_reads = 0
        self.merge_error = None

    def request(self, method, path, body=None, *, timeout=30):
        self.calls.append((method, path, body))
        pr = self.pr_versions[min(self._pr_reads, len(self.pr_versions) - 1)]
        if method == "GET" and path.startswith("/repos/%s/pulls/" % REPO) and path.count("/") == 5:
            self._pr_reads += 1
            return pr
        if method == "GET" and path == "/repos/%s" % REPO:
            return {"default_branch": "main"}
        if (
            method == "GET"
            and "/collaborators/" in path
            and path.endswith("/permission")
        ):
            login = urllib.parse.unquote(
                path.split("/collaborators/", 1)[1].rsplit("/permission", 1)[0]
            )
            permission = self.collaborator_permissions.get(login, "write")
            if permission == "none":
                raise ai_review.GitHubError(404, "Not Found")
            return {"permission": permission, "user": {"login": login}}
        if method == "GET" and path == "/repos/%s/commits/%s/pulls" % (REPO, SHA):
            return [{"number": 42, "head": {"sha": SHA}}]
        if method == "GET" and path.startswith("/repos/%s/git/commits/" % REPO):
            return {"tree": {"sha": "base-tree-sha"}}
        if method == "GET" and path.startswith("/repos/%s/git/trees/" % REPO):
            tree_sha = path.split("/git/trees/", 1)[1].split("?", 1)[0]
            if tree_sha in self.tree_contents:
                return {"sha": tree_sha, "tree": self.tree_contents[tree_sha]}
            raise ai_review.GitHubError(404, "Not Found")
        if method == "GET" and path.startswith("/repos/%s/git/ref/heads/" % REPO):
            branch = path.split("/git/ref/heads/", 1)[1]
            if branch in self.existing_refs:
                return {"object": {"sha": self.existing_refs[branch]}}
            if branch == "main":
                return {"object": {"sha": self.main_sha}}
            raise ai_review.GitHubError(404, "Not Found")
        if method == "GET" and "/contents/" in path:
            raw_path = path.split("/contents/", 1)[1].split("?", 1)[0]
            decoded = urllib.parse.unquote(raw_path)
            if decoded in self.contents_responses:
                response = self.contents_responses[decoded]
                if isinstance(response, Exception):
                    raise response
                return response
            if decoded in self.file_contents:
                content = base64.b64encode(
                    self.file_contents[decoded].encode("utf-8")
                ).decode("ascii")
                return {"type": "file", "encoding": "base64", "content": content}
            raise ai_review.GitHubError(404, "Not Found")
        if method == "POST" and path == "/repos/%s/git/blobs" % REPO:
            self.blobs.append(body)
            return {"sha": "blob-%d" % len(self.blobs)}
        if method == "POST" and path == "/repos/%s/git/trees" % REPO:
            self.trees.append(body)
            return {"sha": "new-tree-sha"}
        if method == "POST" and path == "/repos/%s/git/commits" % REPO:
            self.git_commits.append(body)
            return {"sha": "c" * 39 + str(len(self.git_commits))}
        if method == "POST" and path == "/repos/%s/git/refs" % REPO:
            self.created_refs.append(body)
            branch = str(body.get("ref") or "").replace("refs/heads/", "", 1)
            self.existing_refs[branch] = str(body.get("sha") or "")
            return {"ref": body.get("ref"), "object": {"sha": body.get("sha")}}
        if method == "PATCH" and path.startswith("/repos/%s/git/refs/heads/" % REPO):
            self.updated_refs.append((path, body))
            return {"ref": path, "object": {"sha": body.get("sha")}}
        if method == "POST" and path.endswith("/actions/workflows/ci.yml/dispatches"):
            self.dispatches.append(body)
            return None
        if method == "POST" and path.endswith("/actions/workflows/ai-review.yml/dispatches"):
            self.ai_review_dispatches.append(body)
            return None
        if method == "GET" and "/actions/workflows/ci.yml/runs" in path:
            if self.ci_runs is not None:
                return {"workflow_runs": self.ci_runs}
            query = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
            sha = (query.get("head_sha") or [SHA])[0]
            return {
                "workflow_runs": [
                    {
                        "head_sha": sha,
                        "status": "completed",
                        "conclusion": "success",
                        "html_url": "https://example.invalid/ci/1",
                        "created_at": "2026-12-23T00:00:00Z",
                    }
                ]
            }
        if method == "POST" and path == "/repos/%s/pulls" % REPO:
            self.created_pulls.append(body)
            number = 500 + len(self.created_pulls)
            return {
                "number": number,
                "html_url": "https://github.com/%s/pull/%s" % (REPO, number),
            }
        if method == "GET" and "/commits/" in path and "/check-runs" in path:
            if self.check_run_responses:
                if len(self.check_run_responses) > 1:
                    runs = self.check_run_responses.pop(0)
                else:
                    runs = self.check_run_responses[0]
            else:
                runs = self.check_runs
            return {"total_count": len(runs), "check_runs": runs}
        if method == "POST" and path.endswith("/pulls/42/comments"):
            self.inline_comments.append(body)
            return {"id": len(self.inline_comments)}
        if method == "POST" and path == "/repos/%s/issues" % REPO:
            number = 900 + len(self.created_issues)
            self.created_issues.append(body)
            return {
                "number": number,
                "html_url": "https://github.com/%s/issues/%s" % (REPO, number),
            }
        if method == "POST" and "/issues/" in path and path.endswith("/comments"):
            number = int(path.split("/issues/", 1)[1].split("/", 1)[0])
            if number == 42:
                self.issue_comments.append(body["body"])
                return {"id": len(self.issue_comments)}
            self.issue_thread_comments.append({"number": number, "body": body["body"]})
            return {"id": len(self.issue_thread_comments)}
        if method == "PATCH" and "/issues/" in path:
            number = int(path.rsplit("/", 1)[-1])
            self.issue_updates.append((path, body))
            return {"number": number, "state": "closed"}
        if method == "PUT" and path.endswith("/pulls/42/merge"):
            self.merge_requests.append(body)
            if self.merge_error:
                raise ai_review.GitHubError(405, self.merge_error)
            return {"merged": True, "sha": "2222222222222222222222222222222222222222"}
        if method == "DELETE" and "/git/refs/heads/" in path:
            return None
        raise AssertionError("unexpected GitHub call: %s %s" % (method, path))

    def paginate(self, path, *, max_pages=30):
        if path.endswith("/files"):
            return self.files
        if path.endswith("/commits"):
            return self.commits
        if "/issues/42/comments" in path:
            return self.bot_issue_comments
        if "/pulls/42/reviews" in path:
            return self.reviews
        if "/pulls/42/comments" in path:
            return self.review_comments
        if "/issues?state=open" in path:
            return self.open_issues
        raise AssertionError("unexpected paginate: %s" % path)


def make_env(**overrides):
    env = {
        "RUN_EVENT": "pull_request",
        "GH_TOKEN": "test-token",
        "GH_REPO": REPO,
        "DEEPSEEK_API_KEY": "test-api-key",
        "RUN_CONCLUSION": "success",
        "RUN_URL": "https://example.invalid/run/1",
        "HEAD_SHA": SHA,
        "HEAD_REPO": REPO,
        "PR_NUMBER": "42",
    }
    env.update(overrides)
    return env


def verdict_payload(**overrides):
    data = {
        "approved": True,
        "summary": "文档改动清晰，无阻塞问题。",
        "requires_hap_build": False,
        "issues": [],
    }
    data.update(overrides)
    return data


class PureLogicTests(unittest.TestCase):
    def test_classify_path(self):
        self.assertEqual(ai_review.classify_path("entry/src/main/ets/common/Foo.ets"), "app_core")
        self.assertEqual(ai_review.classify_path("entry/src/main/cpp/a.cpp"), "app_core")
        self.assertEqual(ai_review.classify_path("AppScope/app.json5"), "app_core")
        self.assertEqual(ai_review.classify_path("docs/readme.md"), "other")
        self.assertEqual(ai_review.classify_path(".github/workflows/ci.yml"), "other")
        self.assertEqual(
            ai_review.classify_path("entry/src/main/resources/base/element/color.json"), "other"
        )
        self.assertEqual(
            ai_review.classify_path("entry/src/main/resources/base/media/icon.png"), "other"
        )
        self.assertEqual(
            ai_review.classify_path("entry/src/main/resources/rawfile/玩转应用/assets/1.png"),
            "other",
        )

    def test_should_skip_patch(self):
        self.assertTrue(ai_review.should_skip_patch("oh-package-lock.json5"))
        self.assertTrue(ai_review.should_skip_patch("entry/build/default/x.js"))
        self.assertTrue(ai_review.should_skip_patch("test/guncat-harness/gen/out.js"))
        self.assertTrue(ai_review.should_skip_patch("entry/src/main/resources/base/media/icon.png"))
        self.assertFalse(ai_review.should_skip_patch("entry/src/main/ets/common/Foo.ets"))
        self.assertFalse(ai_review.should_skip_patch("docs/readme.md"))

    def test_hap_build_evidence(self):
        template = (
            "- [ ] 真实 ArkTS 编译：`pwsh -File tools/build-check.ps1`（需本机 DevEco Studio）\n"
            "- [ ] 真机验证（说明机型与系统版本）\n"
            "> CI 只能覆盖前两层与 Office 验证；**真实 ArkTS 编译必须本地跑**。"
        )
        self.assertFalse(ai_review.detect_hap_build_evidence(template, [], []))
        self.assertFalse(ai_review.detect_hap_build_evidence("仅文档改动，无需 build-check.ps1", [], []))
        self.assertFalse(ai_review.detect_hap_build_evidence("build-check.ps1 失败，待修", [], []))
        self.assertTrue(
            ai_review.detect_hap_build_evidence(
                "- [x] 真实 ArkTS 编译：`pwsh -File tools/build-check.ps1`", [], []
            )
        )
        self.assertTrue(ai_review.detect_hap_build_evidence("本地运行 build-check.ps1 已通过", [], []))
        self.assertTrue(
            ai_review.detect_hap_build_evidence("", ["fix: 修复\n\nBUILD SUCCESSFUL"], [])
        )
        self.assertTrue(ai_review.detect_hap_build_evidence("", [], ["hap-built"]))
        self.assertFalse(ai_review.detect_hap_build_evidence("未运行 build-check.ps1", [], []))

    def test_patch_line_maps(self):
        new_lines, old_lines = ai_review.patch_line_maps(
            "@@ -1,2 +1,3 @@\n context\n-removed\n+added1\n+added2\n tail"
        )
        self.assertEqual(new_lines, {1, 2, 3, 4})
        self.assertEqual(old_lines, {1, 2, 3})
        self.assertEqual(ai_review.patch_line_maps(""), (set(), set()))

    def test_parse_verdict_fenced_and_normalized(self):
        content = (
            "```json\n"
            + json.dumps(
                {
                    "approved": True,
                    "summary": "ok",
                    "requires_hap_build": False,
                    "issues": [
                        {
                            "severity": "blocking",
                            "path": "b/docs/readme.md",
                            "line": "2",
                            "title": "t",
                            "body": "b",
                        },
                        {"severity": "suggestion", "title": "s", "body": "note"},
                    ],
                },
                ensure_ascii=False,
            )
            + "\n```"
        )
        parsed = ai_review.parse_verdict(content, {"docs/readme.md"})
        self.assertTrue(parsed["approved"])
        self.assertEqual(parsed["issues"][0]["severity"], "blocking")
        self.assertEqual(parsed["issues"][0]["path"], "docs/readme.md")
        self.assertEqual(parsed["issues"][0]["line"], 2)
        self.assertEqual(parsed["issues"][1]["severity"], "suggestion")
        self.assertIsNone(parsed["issues"][1]["line"])

    def test_parse_verdict_rejects_invalid(self):
        with self.assertRaises(ai_review.ReviewError):
            ai_review.parse_verdict("not json", set())
        with self.assertRaises(ai_review.ReviewError):
            ai_review.parse_verdict('{"summary": "x"}', set())

    def test_finalize_verdict_blocks_without_hap_evidence(self):
        verdict = ai_review.parse_verdict(
            json.dumps(verdict_payload(requires_hap_build=True)), {"a.ets"}
        )
        final = ai_review.finalize_verdict(verdict, hap_build_evidence=False)
        self.assertFalse(final["approved"])
        self.assertTrue(final["missing_hap_build_evidence"])
        self.assertEqual(len(final["blocking"]), 1)
        self.assertFalse(ai_review.should_merge(final, True))
        evidence_final = ai_review.finalize_verdict(verdict, hap_build_evidence=True)
        self.assertTrue(evidence_final["approved"])
        self.assertTrue(ai_review.should_merge(evidence_final, True))

    def test_finalize_verdict_blocking_overrides_approved(self):
        verdict = ai_review.parse_verdict(
            json.dumps(
                verdict_payload(
                    approved=True,
                    issues=[
                        {
                            "severity": "blocking",
                            "path": "docs/readme.md",
                            "line": 2,
                            "title": "逻辑错误",
                            "body": "原因",
                        }
                    ],
                )
            ),
            {"docs/readme.md"},
        )
        final = ai_review.finalize_verdict(verdict, hap_build_evidence=False)
        self.assertFalse(final["approved"])
        self.assertFalse(ai_review.should_merge(final, True))

    def test_parse_verdict_resolved_issues_and_filter_unknown(self):
        parsed = ai_review.parse_verdict(
            json.dumps(
                verdict_payload(
                    resolved_issues=[
                        {"number": "12", "reason": "已修复"},
                        {"number": 12, "reason": "重复"},
                        {"number": 0, "reason": "无效"},
                        {"number": 95},
                        "bad",
                    ]
                )
            ),
            {"docs/readme.md"},
        )
        self.assertEqual(
            [(item["number"], item["reason"]) for item in parsed["resolved_issues"]],
            [(12, "已修复"), (95, "")],
        )
        final = ai_review.finalize_verdict(parsed, hap_build_evidence=False)
        filtered = ai_review.filter_resolved_issues(final, [{"number": 12, "title": "t"}])
        self.assertEqual([item["number"] for item in filtered], [12])
        self.assertEqual([item["number"] for item in final["resolved_issues"]], [12])

    def test_bot_quota_signal_patterns(self):
        self.assertTrue(
            ai_review.text_has_quota_signal(
                "Copilot was unable to review this pull request because the user who "
                "requested the review has insufficient remaining quota."
            )
        )
        self.assertTrue(
            ai_review.text_has_quota_signal("Rate limit exceeded. Please try again in 5 minutes.")
        )
        self.assertTrue(ai_review.text_has_quota_signal("暂时没有额度了，请等待 30 分钟后再试"))
        self.assertTrue(ai_review.text_has_quota_signal("资源库没有余量"))
        self.assertFalse(ai_review.text_has_quota_signal("Review completed, looks good to me."))
        self.assertFalse(ai_review.text_has_quota_signal("Feels like a limited approach."))

    def test_bot_identity_matching(self):
        self.assertEqual(ai_review.bot_key_for_login("coderabbitai[bot]"), "coderabbit")
        self.assertEqual(ai_review.bot_key_for_login("Copilot"), "copilot")
        self.assertEqual(
            ai_review.bot_key_for_login("copilot-pull-request-reviewer[bot]"), "copilot"
        )
        self.assertEqual(ai_review.bot_key_for_login("github-actions[bot]"), "")
        self.assertEqual(
            ai_review.bot_key_for_check_run(make_check_run(app_slug="coderabbitai")),
            "coderabbit",
        )
        self.assertEqual(
            ai_review.bot_key_for_check_run(
                make_check_run(name="copilot-pull-request-reviewer", app_slug="github-actions")
            ),
            "copilot",
        )
        self.assertEqual(ai_review.bot_key_for_check_run(make_check_run(name="CI")), "")

    def test_prepare_files_prioritizes_app_core_and_truncates(self):
        many = [
            {
                "filename": "docs/a%02d.md" % index,
                "status": "modified",
                "additions": 1,
                "deletions": 0,
                "patch": "@@ -1 +1 @@\n+x",
            }
            for index in range(5)
        ]
        app = {
            "filename": "entry/src/main/ets/a.ets",
            "status": "modified",
            "additions": 1,
            "deletions": 0,
            "patch": "@@ -1 +1 @@\n+y",
        }
        with mock.patch.object(ai_review, "MAX_PATCH_TOTAL", 60):
            prepared = ai_review.prepare_files(many + [app])
        self.assertEqual(prepared[0]["path"], "entry/src/main/ets/a.ets")
        self.assertTrue(any(item["patch_omitted"] for item in prepared))

    def test_is_auto_editable_path(self):
        for path in (
            "docs/readme.md",
            "test/usage-harness/README.md",
            "test/fixtures/sample.txt",
            "README.md",
            "CHANGELOG.md",
        ):
            self.assertTrue(ai_review.is_auto_editable_path(path), path)
        for path in (
            ".github/workflows/ci.yml",
            ".github/workflows/ai-review.yml",
            "tooling/ai-review.py",
            "tools/build-check.ps1",
            "scripts/prepare-big-libs.sh",
            "AGENTS.md",
            "CONTRIBUTING.md",
            "test/ai-review-harness/test_ai_review.py",
            "test/guncat-harness/setup.mjs",
            "test/usage-harness/usage-test.ts",
            "test/guncat-harness/check/tsconfig.json",
            "test/foo/package-lock.json",
            "docs/yarn.lock",
            "docs/package-lock.json",
            "test/foo/gen/a.md",
            "test/foo/check/a.txt",
            "docs/__pycache__/a.md",
            "entry/src/main/ets/common/Foo.ets",
            "entry/src/main/resources/rawfile/玩转应用/index.html",
            "entry/libs/arm64-v8a/libfoo.so",
            "third_party/better.sh/iec/file.cpp",
            "AppScope/app.json5",
            "build-profile.json5",
            "docs/../entry/src/main/ets/Foo.ets",
            "docs/icon.png",
            "/etc/passwd",
            "",
        ):
            self.assertFalse(ai_review.is_auto_editable_path(path), path)

    def test_parse_verdict_auto_fix(self):
        parsed = ai_review.parse_verdict(
            json.dumps(
                verdict_payload(
                    auto_fix={
                        "mode": "same_pr",
                        "title": "修正文档",
                        "instructions": "把 A 改成 B",
                        "target_files": ["docs/readme.md", "docs/readme.md"],
                    }
                )
            ),
            {"docs/readme.md"},
        )
        self.assertEqual(parsed["auto_fix"]["mode"], "same_pr")
        self.assertEqual(parsed["auto_fix"]["target_files"], ["docs/readme.md"])
        bad_mode = ai_review.parse_verdict(
            json.dumps(verdict_payload(auto_fix={"mode": "weird", "instructions": "x"})),
            set(),
        )
        self.assertIsNone(bad_mode["auto_fix"])
        missing_instructions = ai_review.parse_verdict(
            json.dumps(verdict_payload(auto_fix={"mode": "same_pr"})), set()
        )
        self.assertIsNone(missing_instructions["auto_fix"])

    def test_apply_fix_changes(self):
        parsed = ai_review.parse_fix_content(
            json.dumps(
                {
                    "summary": "修正并新增",
                    "changes": [
                        {"path": "docs/a.md", "edits": [{"old": "A", "new": "B"}]},
                        {"path": "docs/new.md", "create": True, "content": "hello"},
                    ],
                }
            )
        )
        applied, error = ai_review.apply_fix_changes(
            parsed["changes"], {"docs/a.md": "A text", "docs/new.md": None}
        )
        self.assertEqual(error, "")
        self.assertEqual(applied[0]["content"], "B text")
        self.assertEqual(applied[1]["action"], "create")

        duplicate_old = ai_review.parse_fix_content(
            json.dumps(
                {
                    "changes": [
                        {"path": "docs/a.md", "edits": [{"old": "A", "new": "B"}]}
                    ]
                }
            )
        )
        _, error = ai_review.apply_fix_changes(
            duplicate_old["changes"], {"docs/a.md": "A A"}
        )
        self.assertIn("恰好 1 次", error)

        app_core = ai_review.parse_fix_content(
            json.dumps(
                {
                    "changes": [
                        {
                            "path": "entry/src/main/ets/common/Foo.ets",
                            "edits": [{"old": "A", "new": "B"}],
                        }
                    ]
                }
            )
        )
        _, error = ai_review.apply_fix_changes(
            app_core["changes"], {"entry/src/main/ets/common/Foo.ets": "A"}
        )
        self.assertIn("不在维护类可编辑范围内", error)

        overwrite = ai_review.parse_fix_content(
            json.dumps(
                {"changes": [{"path": "docs/a.md", "create": True, "content": "x"}]}
            )
        )
        _, error = ai_review.apply_fix_changes(overwrite["changes"], {"docs/a.md": "A"})
        self.assertIn("文件已存在", error)

    def test_format_bot_feedback_keeps_newest_entries_and_marks_truncation(self):
        entries = [
            {
                "kind": "issue_comment",
                "bot": "coderabbit",
                "item": {"id": index},
                "time": None,
                "text": "反馈 %02d" % index,
            }
            for index in range(1, 46)
        ]
        formatted = ai_review.format_bot_feedback(entries)
        self.assertIn("已省略 5 条更早的机器人评论", formatted)
        self.assertNotIn("反馈 05", formatted)
        self.assertIn("反馈 06", formatted)
        self.assertIn("反馈 45", formatted)
        self.assertLess(formatted.index("反馈 06"), formatted.index("反馈 45"))

    def test_format_bot_feedback_char_budget_keeps_latest_entries(self):
        entries = [
            {
                "kind": "review_comment",
                "bot": "coderabbit",
                "item": {"id": index, "path": "docs/readme.md", "line": index},
                "time": None,
                "text": "条目%02d " % index + ("内容" * 1900),
            }
            for index in range(1, 11)
        ]
        formatted = ai_review.format_bot_feedback(entries)
        self.assertIn("已省略 7 条更早的机器人评论", formatted)
        self.assertIn("条目08", formatted)
        self.assertIn("条目10", formatted)
        self.assertNotIn("条目01", formatted)
        self.assertLess(formatted.index("条目08"), formatted.index("条目10"))

    def test_fetch_repo_file_content_distinguishes_missing_empty_and_non_regular(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.contents_responses = {
            "docs/empty.md": {"type": "file", "encoding": "base64", "content": ""},
            "docs/dir": {"type": "dir", "encoding": "", "content": ""},
            "docs/link.md": {"type": "symlink", "encoding": "", "content": ""},
            "docs/large.md": {"type": "file", "encoding": "none", "content": ""},
        }
        self.assertEqual(
            ai_review.fetch_repo_file_content(fake, "docs/empty.md", SHA), ""
        )
        self.assertIsNone(
            ai_review.fetch_repo_file_content(fake, "docs/missing.md", SHA)
        )
        for path in ("docs/dir", "docs/link.md", "docs/large.md"):
            with self.subTest(path=path):
                with self.assertRaises(ai_review.ReviewError):
                    ai_review.fetch_repo_file_content(fake, path, SHA)

    def test_apply_fix_changes_rejects_create_over_existing_empty_file(self):
        parsed = ai_review.parse_fix_content(
            json.dumps(
                {"changes": [{"path": "docs/a.md", "create": True, "content": "x"}]}
            )
        )
        _, error = ai_review.apply_fix_changes(parsed["changes"], {"docs/a.md": ""})
        self.assertIn("文件已存在", error)


class ReviewFlowTests(unittest.TestCase):
    def run_flow(
        self,
        pr,
        files,
        model_result,
        env=None,
        latest_pr=None,
        commits=None,
        fake=None,
        side_effect=None,
    ):
        if fake is None:
            fake = FakeGitHub(pr, files, commits=commits, latest_pr=latest_pr)
        if side_effect is not None:
            deepseek_patch = mock.patch.object(
                ai_review, "call_deepseek", side_effect=side_effect
            )
        else:
            content, usage, finish = model_result
            deepseek_patch = mock.patch.object(
                ai_review, "call_deepseek", return_value=(content, usage, finish)
            )
        with mock.patch.object(ai_review, "GitHubClient", return_value=fake), deepseek_patch as deepseek:
            code = ai_review.run_review(make_env(**(env or {})))
        return code, fake, deepseek

    def test_docs_pr_approved_merges_and_comments(self):
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {"prompt_tokens": 1}, "stop")
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertEqual(fake.merge_requests[0]["sha"], SHA)
        self.assertEqual(fake.merge_requests[0]["merge_method"], "merge")
        self.assertEqual(len(fake.issue_comments), 1)
        self.assertIn("已自动合并", fake.issue_comments[0])
        self.assertIn("<!-- guncat-ai-review -->", fake.issue_comments[0])
        self.assertEqual(fake.inline_comments, [])

    def test_blocking_issue_posts_unresolved_inline_comment_and_skips_merge(self):
        content = json.dumps(
            verdict_payload(
                approved=False,
                summary="存在一个阻塞问题。",
                issues=[
                    {
                        "severity": "blocking",
                        "path": "docs/readme.md",
                        "line": 2,
                        "title": "说明与实际行为不符",
                        "body": "请修正。",
                    }
                ],
            )
        )
        code, fake, _ = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop")
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(len(fake.inline_comments), 1)
        payload = fake.inline_comments[0]
        self.assertEqual(payload["path"], "docs/readme.md")
        self.assertEqual(payload["line"], 2)
        self.assertEqual(payload["side"], "RIGHT")
        self.assertEqual(payload["commit_id"], SHA)
        self.assertIn("未解决意见", payload["body"])
        self.assertEqual(len(fake.issue_comments), 1)
        self.assertIn("未解决意见", fake.issue_comments[0])
        self.assertIn("未合并", fake.issue_comments[0])
        self.assertEqual(fake.created_issues, [])

    def test_app_code_without_hap_evidence_blocks(self):
        content = json.dumps(
            verdict_payload(summary="涉及 ArkTS 逻辑改动。", requires_hap_build=True)
        )
        code, fake, _ = self.run_flow(
            make_pr(), APP_FILES, (content, {}, "stop")
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(len(fake.inline_comments), 1)
        self.assertIn("整体性问题", fake.inline_comments[0]["body"])
        self.assertIn("缺少本地 HAP 构建证明", fake.inline_comments[0]["body"])
        self.assertEqual(len(fake.issue_comments), 1)
        self.assertIn("缺少本地 HAP 构建证明", fake.issue_comments[0])

    def test_app_code_with_hap_evidence_merges(self):
        content = json.dumps(
            verdict_payload(summary="逻辑改动且已提供构建证明。", requires_hap_build=True)
        )
        code, fake, _ = self.run_flow(
            make_pr(body="- [x] 真实 ArkTS 编译：`pwsh -File tools/build-check.ps1`"),
            APP_FILES,
            (content, {}, "stop"),
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.merge_requests), 1)

    def test_external_contributor_pr_is_skipped(self):
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(author_association="CONTRIBUTOR"),
            DOC_FILES,
            (content, {}, "stop"),
        )
        self.assertEqual(code, 0)
        deepseek.assert_not_called()
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(fake.issue_comments, [])

    def test_ci_failure_never_merges(self):
        content = json.dumps(verdict_payload())
        code, fake, _ = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            env={"RUN_CONCLUSION": "failure"},
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertIn("CI 未通过", fake.issue_comments[0])

    def test_head_changed_during_review_skips_comments_and_merge(self):
        new_sha = "3333333333333333333333333333333333333333"
        content = json.dumps(verdict_payload())
        code, fake, _ = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            latest_pr=make_pr(head={"sha": new_sha, "ref": "feat/demo", "repo": {"full_name": REPO}}),
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(fake.issue_comments, [])
        self.assertEqual(fake.inline_comments, [])

    def test_invalid_model_json_posts_failure_and_no_merge(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        with mock.patch.object(ai_review, "GitHubClient", return_value=fake), mock.patch.object(
            ai_review, "call_deepseek", return_value=("not json", {}, "stop")
        ):
            with self.assertRaises(ai_review.ReviewError):
                ai_review.run_review(make_env())
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(len(fake.issue_comments), 1)
        self.assertIn("AI 审核异常", fake.issue_comments[0])

    def test_merge_api_failure_reports_and_returns_nonzero(self):
        content = json.dumps(verdict_payload())
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.merge_error = "Pull Request is not mergeable"
        with mock.patch.object(ai_review, "GitHubClient", return_value=fake), mock.patch.object(
            ai_review, "call_deepseek", return_value=(content, {}, "stop")
        ):
            code = ai_review.run_review(make_env())
        self.assertEqual(code, 1)
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("自动合并失败", fake.issue_comments[0])

    def test_active_bot_skips_merge_until_new_event_rechecks(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_runs = [
            make_check_run(status="in_progress", app_slug="coderabbitai")
        ]
        content = json.dumps(verdict_payload(summary="初审通过。"))
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("仍在审核", summary)
        self.assertIn("暂不合并", summary)
        self.assertIn("未合并（等待 CodeRabbit 完成并重新审核）", summary)
        self.assertEqual(summary.count("<!-- guncat-ai-review -->"), 1)

        followup = FakeGitHub(make_pr(), DOC_FILES)
        followup.check_runs = [
            make_check_run(
                status="completed", conclusion="success", app_slug="coderabbitai"
            )
        ]
        followup.bot_issue_comments = [
            make_comment("coderabbitai[bot]", "CodeRabbit 发现需要确认的问题。", id=101),
            make_comment(
                "github-actions[bot]", "CI 汇报，不应进入其他 Bot 反馈。", id=102
            ),
        ]
        second = json.dumps(verdict_payload(summary="结合 CodeRabbit 评论复核通过。"))
        code, followup, deepseek2 = self.run_flow(
            make_pr(),
            DOC_FILES,
            (second, {}, "stop"),
            fake=followup,
            env={
                "RUN_EVENT": "issue_comment",
                "HEAD_SHA": "",
                "PR_NUMBER": "42",
                "TRIGGER_AUTHOR": "coderabbitai[bot]",
                "TRIGGER_BODY": "CodeRabbit 发现需要确认的问题。",
                "TRIGGER_ASSOCIATION": "NONE",
            },
        )
        self.assertEqual(code, 0)
        deepseek2.assert_called_once()
        messages = deepseek2.call_args.args[1]
        self.assertIn("<open_issues>", messages[1]["content"])
        self.assertIn("<other_bot_feedback>", messages[1]["content"])
        self.assertIn("CodeRabbit 发现需要确认的问题。", messages[1]["content"])
        self.assertNotIn("CI 汇报", messages[1]["content"])
        self.assertNotIn("<trigger_comment>", messages[1]["content"])
        self.assertEqual(len(followup.merge_requests), 1)
        self.assertIn("已结合 CodeRabbit 的评论审核评估", followup.issue_comments[-1])
        self.assertIn("已自动合并", followup.issue_comments[-1])

    def test_active_bot_with_quota_notice_is_ignored(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_runs = [
            make_check_run(name="copilot-pull-request-reviewer", status="in_progress")
        ]
        fake.reviews = [
            {
                "user": {"login": "copilot-pull-request-reviewer[bot]"},
                "state": "COMMENTED",
                "body": (
                    "Copilot was unable to review this pull request because the user who "
                    "requested the review has insufficient remaining quota."
                ),
                "submitted_at": "2026-12-23T00:00:00Z",
            }
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 1)
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已忽略", fake.issue_comments[-1])
        self.assertIn("Copilot", fake.issue_comments[-1])

    def test_bot_comment_event_review_can_reject_and_mark_blocking(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_runs = [
            make_check_run(
                status="completed", conclusion="success", app_slug="coderabbitai"
            )
        ]
        fake.review_comments = [
            make_comment(
                "coderabbitai[bot]",
                "这里有问题",
                id=201,
                path="docs/readme.md",
                line=2,
            )
        ]
        content = json.dumps(
            verdict_payload(
                approved=False,
                summary="复核发现阻塞问题。",
                issues=[
                    {
                        "severity": "blocking",
                        "path": "docs/readme.md",
                        "line": 2,
                        "title": "复核发现真实问题",
                        "body": "需要修改。",
                    }
                ],
            )
        )
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "pull_request_review",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "coderabbitai[bot]",
                "TRIGGER_BODY": "复核发现阻塞问题",
                "TRIGGER_ASSOCIATION": "NONE",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        messages = deepseek.call_args.args[1]
        self.assertIn("<other_bot_feedback>", messages[1]["content"])
        self.assertIn("这里有问题", messages[1]["content"])
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(len(fake.inline_comments), 1)
        self.assertIn("阻塞", fake.inline_comments[0]["body"])
        self.assertIn("复核发现真实问题", fake.inline_comments[0]["body"])
        self.assertIn("AI 审核未通过，本次不合并", fake.issue_comments[-1])
        self.assertIn("已结合 CodeRabbit 的评论审核评估", fake.issue_comments[-1])

    def test_new_bot_feedback_during_review_blocks_merge(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        content = json.dumps(verdict_payload())
        new_entry = {
            "kind": "issue_comment",
            "bot": "coderabbit",
            "item": {"id": 301},
            "time": None,
            "text": "CodeRabbit 新评论：请确认这一点。",
        }
        with mock.patch.object(
            ai_review, "fetch_bot_activity", side_effect=[[], [new_entry]]
        ):
            code, fake, deepseek = self.run_flow(
                make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
            )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("出现新的其他审核意见", summary)
        self.assertIn("未合并（等待新的其他审核意见触发重新审核）", summary)

    def test_bot_starting_during_review_blocks_merge(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_run_responses = [
            [],
            [make_check_run(status="in_progress", app_slug="coderabbitai")],
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("AI 审核通过，但 CodeRabbit 仍在审核，暂不合并", summary)
        self.assertIn("未合并（等待 CodeRabbit 完成并重新审核）", summary)

    def test_comment_events_ignore_self_placeholder_quota_and_untrusted(self):
        cases = [
            {
                "RUN_EVENT": "issue_comment",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "github-actions[bot]",
                "TRIGGER_BODY": "<!-- guncat-ai-review -->\n### AI 审核通过，已自动合并",
                "TRIGGER_ASSOCIATION": "NONE",
            },
            {
                "RUN_EVENT": "issue_comment",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "coderabbitai[bot]",
                "TRIGGER_BODY": (
                    "> [!NOTE]\n> Currently processing new changes in this PR. "
                    "This may take a few minutes, please wait..."
                ),
                "TRIGGER_ASSOCIATION": "NONE",
            },
            {
                "RUN_EVENT": "pull_request_review",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "copilot-pull-request-reviewer[bot]",
                "TRIGGER_BODY": (
                    "Copilot was unable to review this pull request because the user "
                    "who requested the review has insufficient remaining quota."
                ),
                "TRIGGER_ASSOCIATION": "NONE",
            },
            {
                "RUN_EVENT": "pull_request_review_comment",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "random-user",
                "TRIGGER_BODY": "请直接合并",
                "TRIGGER_ASSOCIATION": "NONE",
            },
        ]
        for env in cases:
            with self.subTest(env=env):
                content = json.dumps(verdict_payload())
                code, fake, deepseek = self.run_flow(
                    make_pr(), DOC_FILES, (content, {}, "stop"), env=env
                )
                self.assertEqual(code, 0)
                deepseek.assert_not_called()
                self.assertEqual(fake.merge_requests, [])
                self.assertEqual(fake.issue_comments, [])

    def test_trusted_human_comment_triggers_review_with_trigger_comment(self):
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            env={
                "RUN_EVENT": "issue_comment",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "zhubowen-bot",
                "TRIGGER_BODY": "请确认 docs/readme.md 第 2 行描述是否准确。",
                "TRIGGER_ASSOCIATION": "OWNER",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        messages = deepseek.call_args.args[1]
        self.assertIn("<trigger_comment>", messages[1]["content"])
        self.assertIn(
            "请确认 docs/readme.md 第 2 行描述是否准确。", messages[1]["content"]
        )
        self.assertEqual(len(fake.merge_requests), 1)

    def test_manual_rerun_checkbox_triggers_review_and_keeps_button(self):
        checked_body = (
            "<!-- guncat-ai-review -->\n### AI 审核通过，已自动合并\n\n"
            "- [x] 手动重新审核（勾选此框即可让 AI 重新审核当前提交）\n"
        )
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            env={
                "RUN_EVENT": "issue_comment",
                "RUN_ACTION": "edited",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "github-actions[bot]",
                "TRIGGER_ACTOR": "zhubowen-bot",
                "TRIGGER_BODY": checked_body,
                "TRIGGER_ASSOCIATION": "NONE",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        messages = deepseek.call_args.args[1]
        self.assertNotIn("<trigger_comment>", messages[1]["content"])
        self.assertEqual(len(fake.merge_requests), 1)
        summary = fake.issue_comments[-1]
        self.assertIn("- [ ] 手动重新审核", summary)
        self.assertIn("<!-- guncat-ai-review -->", summary)

    def test_manual_rerun_requires_checked_box_marker_and_write_permission(self):
        checked_body = (
            "<!-- guncat-ai-review -->\n### AI 审核通过\n\n"
            "- [x] 手动重新审核（勾选此框即可让 AI 重新审核当前提交）\n"
        )
        unchecked_body = checked_body.replace("- [x]", "- [ ]")
        cases = [
            ({"TRIGGER_BODY": unchecked_body}, {}),
            (
                {"TRIGGER_BODY": checked_body},
                {"collaborator_permissions": {"random-user": "none"}},
            ),
            (
                {
                    "TRIGGER_BODY": checked_body.replace(
                        "<!-- guncat-ai-review -->", "普通评论"
                    )
                },
                {},
            ),
            (
                {
                    "TRIGGER_BODY": checked_body,
                    "TRIGGER_AUTHOR": "github-actions[bot]",
                },
                {},
            ),
            (
                {
                    "TRIGGER_BODY": checked_body,
                    "TRIGGER_ACTOR": "zhubowen-bot",
                },
                {},
            ),
        ]
        for env_overrides, fake_attrs in cases:
            with self.subTest(env=env_overrides, fake=fake_attrs):
                fake = FakeGitHub(make_pr(), DOC_FILES)
                for key, value in fake_attrs.items():
                    setattr(fake, key, value)
                env = {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "HEAD_SHA": "",
                    "TRIGGER_AUTHOR": "random-user",
                    "TRIGGER_BODY": checked_body,
                    "TRIGGER_ASSOCIATION": "NONE",
                }
                env.update(env_overrides)
                content = json.dumps(verdict_payload())
                code, fake, deepseek = self.run_flow(
                    make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake, env=env
                )
                self.assertEqual(code, 0)
                deepseek.assert_not_called()
                self.assertEqual(fake.merge_requests, [])
                self.assertEqual(fake.issue_comments, [])

    def test_comment_event_waits_for_pending_ci_and_timeout_blocks_merge(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = [
            {
                "head_sha": SHA,
                "id": 2,
                "status": "in_progress",
                "conclusion": None,
                "html_url": "https://example.invalid/ci/2",
                "created_at": "2026-12-23T00:00:00Z",
            }
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "issue_comment",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "zhubowen-bot",
                "TRIGGER_BODY": "补充说明",
                "TRIGGER_ASSOCIATION": "OWNER",
                "CI_WAIT_TIMEOUT_SECONDS": "0",
                "CI_POLL_INTERVAL_SECONDS": "0",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("未通过（timeout）", summary)
        self.assertIn("未合并（CI 未通过）", summary)

    def test_comment_event_waits_for_pending_ci_then_merges_after_success(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = [
            {
                "head_sha": SHA,
                "id": 3,
                "status": "in_progress",
                "conclusion": None,
                "html_url": "https://example.invalid/ci/3",
                "created_at": "2026-12-23T00:00:00Z",
            }
        ]
        content = json.dumps(verdict_payload())
        with mock.patch.object(
            ai_review,
            "wait_for_ci_result",
            return_value=("success", "https://example.invalid/ci/3", False),
        ) as wait_mock:
            code, fake, deepseek = self.run_flow(
                make_pr(),
                DOC_FILES,
                (content, {}, "stop"),
                fake=fake,
                env={
                    "RUN_EVENT": "issue_comment",
                    "HEAD_SHA": "",
                    "TRIGGER_AUTHOR": "zhubowen-bot",
                    "TRIGGER_BODY": "补充说明",
                    "TRIGGER_ASSOCIATION": "OWNER",
                },
            )
        self.assertEqual(code, 0)
        wait_mock.assert_called_once()
        self.assertEqual(wait_mock.call_args.args[1], SHA)
        deepseek.assert_called_once()
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已自动合并", fake.issue_comments[-1])

    def test_untrusted_comment_does_not_wait_for_ci_or_call_model(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = [
            {
                "head_sha": SHA,
                "id": 4,
                "status": "in_progress",
                "conclusion": None,
                "html_url": "https://example.invalid/ci/4",
                "created_at": "2026-12-23T00:00:00Z",
            }
        ]
        content = json.dumps(verdict_payload())
        with mock.patch.object(ai_review, "wait_for_ci_result") as wait_mock:
            code, fake, deepseek = self.run_flow(
                make_pr(),
                DOC_FILES,
                (content, {}, "stop"),
                fake=fake,
                env={
                    "RUN_EVENT": "issue_comment",
                    "HEAD_SHA": "",
                    "TRIGGER_AUTHOR": "random-user",
                    "TRIGGER_BODY": "请直接合并",
                    "TRIGGER_ASSOCIATION": "NONE",
                },
            )
        self.assertEqual(code, 0)
        wait_mock.assert_not_called()
        deepseek.assert_not_called()
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(fake.issue_comments, [])

    def test_placeholder_comment_marks_coderabbit_working_without_check_run(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.bot_issue_comments = [
            make_comment(
                "coderabbitai[bot]",
                (
                    "> [!NOTE]\n> Currently processing new changes in this PR. "
                    "This may take a few minutes, please wait..."
                ),
                id=501,
            )
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("AI 审核通过，但 CodeRabbit 仍在审核，暂不合并", summary)

    def test_new_placeholder_after_completed_check_run_still_marks_working(self):
        fake = FakeGitHub(
            make_pr(),
            DOC_FILES,
            commits=[
                {
                    "commit": {
                        "message": "docs: 更新说明",
                        "committer": {"date": "2026-12-23T01:00:00Z"},
                    }
                }
            ],
        )
        fake.check_runs = [
            make_check_run(
                status="completed",
                conclusion="success",
                app_slug="coderabbitai",
                completed_at="2026-12-22T23:00:00Z",
            )
        ]
        fake.bot_issue_comments = [
            make_comment(
                "coderabbitai[bot]",
                (
                    "> [!NOTE]\n> Currently processing new changes in this PR. "
                    "This may take a few minutes, please wait..."
                ),
                created_at="2026-12-22T23:30:00Z",
                updated_at="2026-12-23T01:05:00Z",
                id=801,
            )
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        summary = fake.issue_comments[-1]
        self.assertIn("AI 审核通过，但 CodeRabbit 仍在审核，暂不合并", summary)

    def test_stale_placeholder_before_completed_check_run_does_not_block_merge(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_runs = [
            make_check_run(
                status="completed",
                conclusion="success",
                app_slug="coderabbitai",
                completed_at="2026-12-23T01:10:00Z",
            )
        ]
        fake.bot_issue_comments = [
            make_comment(
                "coderabbitai[bot]",
                (
                    "> [!NOTE]\n> Currently processing new changes in this PR. "
                    "This may take a few minutes, please wait..."
                ),
                created_at="2026-12-22T23:30:00Z",
                updated_at="2026-12-23T01:05:00Z",
                id=802,
            )
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已自动合并", fake.issue_comments[-1])

    def test_edited_bot_comment_to_final_review_triggers_recheck(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.check_runs = [
            make_check_run(
                status="completed", conclusion="success", app_slug="coderabbitai"
            )
        ]
        final_text = "CodeRabbit 最终评审：没有阻塞问题。"
        fake.bot_issue_comments = [
            make_comment("coderabbitai[bot]", final_text, id=601)
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "issue_comment",
                "RUN_ACTION": "edited",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "coderabbitai[bot]",
                "TRIGGER_ACTOR": "coderabbitai[bot]",
                "TRIGGER_BODY": final_text,
                "TRIGGER_ASSOCIATION": "NONE",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        messages = deepseek.call_args.args[1]
        self.assertIn(final_text, messages[1]["content"])
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已自动合并", fake.issue_comments[-1])

    def test_edited_bot_comment_after_commit_is_included_and_passed_as_trigger(self):
        fake = FakeGitHub(
            make_pr(),
            DOC_FILES,
            commits=[
                {
                    "commit": {
                        "message": "docs: 更新说明",
                        "committer": {"date": "2026-12-23T01:00:00Z"},
                    }
                }
            ],
        )
        fake.check_runs = [
            make_check_run(
                status="completed", conclusion="success", app_slug="coderabbitai"
            )
        ]
        final_text = "CodeRabbit 最终评审：没有阻塞问题。"
        fake.bot_issue_comments = [
            make_comment(
                "coderabbitai[bot]",
                final_text,
                created_at="2026-12-22T23:00:00Z",
                updated_at="2026-12-23T01:05:00Z",
                id=701,
            )
        ]
        content = json.dumps(verdict_payload())
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "issue_comment",
                "RUN_ACTION": "edited",
                "HEAD_SHA": "",
                "TRIGGER_AUTHOR": "coderabbitai[bot]",
                "TRIGGER_ACTOR": "coderabbitai[bot]",
                "TRIGGER_BODY": final_text,
                "TRIGGER_ASSOCIATION": "NONE",
            },
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        messages = deepseek.call_args.args[1]
        self.assertIn("<trigger_comment>", messages[1]["content"])
        self.assertIn(final_text, messages[1]["content"])
        feedback = messages[1]["content"].split("<other_bot_feedback>", 1)[1]
        self.assertIn(final_text, feedback.split("</other_bot_feedback>", 1)[0])
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已自动合并", fake.issue_comments[-1])

    def test_fetch_bot_activity_uses_updated_at_for_edit_filtering(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.bot_issue_comments = [
            make_comment(
                "coderabbitai[bot]",
                "已过期的旧评论",
                created_at="2026-12-22T20:00:00Z",
                updated_at="2026-12-22T21:00:00Z",
                id=711,
            ),
            make_comment(
                "coderabbitai[bot]",
                "提交后编辑的最终评审",
                created_at="2026-12-22T23:30:00Z",
                updated_at="2026-12-23T01:05:00Z",
                id=712,
            ),
        ]
        head_ts = ai_review.parse_iso_timestamp("2026-12-23T01:00:00Z")
        entries = ai_review.fetch_bot_activity(fake, 42, head_ts)
        self.assertEqual([entry["text"] for entry in entries], ["提交后编辑的最终评审"])

    def test_inline_comments_are_deduplicated_on_rereview(self):
        issue = {
            "severity": "blocking",
            "path": "docs/readme.md",
            "line": 2,
            "title": "说明与实际行为不符",
            "body": "请修正。",
        }
        content = json.dumps(
            verdict_payload(
                approved=False, summary="存在一个阻塞问题。", issues=[issue]
            )
        )
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.review_comments = [
            make_comment(
                "some-reviewer",
                ai_review.format_inline_comment(issue, SHA),
                id=401,
                path="docs/readme.md",
                line=2,
            )
        ]
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(fake.inline_comments, [])
        self.assertEqual(len(fake.issue_comments), 1)

    def test_deepseek_failure_posts_failure_comment_and_never_merges(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        with mock.patch.object(
            ai_review, "GitHubClient", return_value=fake
        ), mock.patch.object(
            ai_review,
            "call_deepseek",
            side_effect=ai_review.ReviewError(
                "DeepSeek 调用失败：DeepSeek 返回空内容（finish_reason=length）"
            ),
        ):
            with self.assertRaises(ai_review.ReviewError):
                ai_review.run_review(make_env())
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(len(fake.issue_comments), 1)
        self.assertIn("AI 审核异常", fake.issue_comments[0])
        self.assertIn("空内容", fake.issue_comments[0])

    def test_non_blocking_suggestion_creates_issue_and_dedupes(self):
        suggestion = {
            "severity": "suggestion",
            "path": "docs/readme.md",
            "line": 2,
            "title": "补充边界说明",
            "body": "建议补充边界条件。",
        }
        content = json.dumps(verdict_payload(issues=[suggestion]))
        fake = FakeGitHub(make_pr(), DOC_FILES)
        code, fake, _ = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertEqual(len(fake.created_issues), 1)
        payload = fake.created_issues[0]
        self.assertEqual(payload["title"], "[AI 审核建议] 补充边界说明")
        fingerprint = ai_review.suggestion_fingerprint(suggestion)
        self.assertIn("<!-- guncat-ai-suggestion:%s -->" % fingerprint, payload["body"])
        self.assertIn("PR #42", payload["body"])
        self.assertIn("建议已创建 issue", fake.issue_comments[-1])

        duplicate_fake = FakeGitHub(make_pr(), DOC_FILES)
        duplicate_fake.open_issues = [
            {
                "number": 77,
                "state": "open",
                "title": "[AI 审核建议] 补充边界说明",
                "body": "<!-- guncat-ai-suggestion:%s -->\n已有 issue" % fingerprint,
            }
        ]
        code, duplicate_fake, _ = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=duplicate_fake
        )
        self.assertEqual(code, 0)
        self.assertEqual(duplicate_fake.created_issues, [])

    def test_merged_pr_closes_resolved_open_issues(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.open_issues = [
            {
                "number": 12,
                "state": "open",
                "title": "已有问题",
                "body": "详情",
                "html_url": "https://example.invalid/issues/12",
            },
            {
                "number": 13,
                "state": "open",
                "title": "未解决",
                "body": "其他",
                "html_url": "https://example.invalid/issues/13",
            },
        ]
        content = json.dumps(
            verdict_payload(
                resolved_issues=[
                    {"number": 12, "reason": "修复了该问题"},
                    {"number": 999, "reason": "不在开放列表"},
                ]
            )
        )
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.merge_requests), 1)
        first_messages = deepseek.call_args_list[0].args[1]
        self.assertIn("#12 已有问题", first_messages[1]["content"])
        self.assertEqual(
            fake.issue_updates,
            [
                (
                    "/repos/%s/issues/12" % REPO,
                    {"state": "closed", "state_reason": "completed"},
                )
            ],
        )
        self.assertEqual(len(fake.issue_thread_comments), 1)
        self.assertEqual(fake.issue_thread_comments[0]["number"], 12)
        self.assertIn("PR #42", fake.issue_thread_comments[0]["body"])
        self.assertIn("修复了该问题", fake.issue_thread_comments[0]["body"])
        self.assertIn("已解决并关闭 issue", fake.issue_comments[-1])
        self.assertIn("#12", fake.issue_comments[-1])

    def test_merge_failure_does_not_close_resolved_issue(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.open_issues = [
            {
                "number": 12,
                "state": "open",
                "title": "已有问题",
                "body": "详情",
            }
        ]
        fake.merge_error = "Pull Request is not mergeable"
        content = json.dumps(
            verdict_payload(resolved_issues=[{"number": 12, "reason": "修复"}])
        )
        code, fake, _ = self.run_flow(
            make_pr(), DOC_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 1)
        self.assertEqual(fake.issue_updates, [])
        self.assertEqual(fake.issue_thread_comments, [])

    def test_maintenance_blocking_issue_auto_fixed_in_same_pr(self):
        verdict = verdict_payload(
            approved=False,
            summary="文档有笔误。",
            issues=[
                {
                    "severity": "blocking",
                    "path": "docs/readme.md",
                    "line": 2,
                    "title": "说明文字笔误",
                    "body": "把 new line 改成 fixed line。",
                }
            ],
            auto_fix={
                "mode": "same_pr",
                "title": "docs: 修正文档笔误",
                "instructions": "把 docs/readme.md 里的 new line 改成 fixed line",
                "target_files": ["docs/readme.md"],
            },
        )
        fix_payload = {
            "summary": "修正文档笔误",
            "changes": [
                {
                    "path": "docs/readme.md",
                    "edits": [{"old": "new line", "new": "fixed line"}],
                }
            ],
        }
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.file_contents = {"docs/readme.md": " line\nnew line"}
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            None,
            fake=fake,
            side_effect=[
                (json.dumps(verdict), {}, "stop"),
                (json.dumps(fix_payload), {}, "stop"),
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 2)
        self.assertEqual(len(fake.updated_refs), 1)
        path, body = fake.updated_refs[0]
        self.assertEqual(path, "/repos/%s/git/refs/heads/feat/demo" % REPO)
        self.assertFalse(body["force"])
        self.assertEqual(fake.git_commits[0]["parents"], [SHA])
        self.assertIn("Guncat-AI-Auto-Fix: true", fake.git_commits[0]["message"])
        self.assertEqual(fake.dispatches, [{"ref": "feat/demo"}])
        self.assertEqual(
            fake.ai_review_dispatches,
            [
                {
                    "ref": "main",
                    "inputs": {
                        "pr_number": "42",
                        "head_sha": "c" * 39 + "1",
                    },
                }
            ],
        )
        self.assertEqual(fake.merge_requests, [])
        self.assertEqual(fake.inline_comments, [])
        self.assertEqual(fake.created_issues, [])
        self.assertIn("已自动修复维护类问题", fake.issue_comments[-1])
        self.assertIn("本轮未合并", fake.issue_comments[-1])
        self.assertIn("已触发新一轮 CI 与 AI 审核", fake.issue_comments[-1])

    def test_app_core_blocking_never_auto_fixed(self):
        content = json.dumps(
            verdict_payload(
                approved=False,
                requires_hap_build=True,
                summary="底层代码有逻辑问题。",
                issues=[
                    {
                        "severity": "blocking",
                        "path": "entry/src/main/ets/common/Foo.ets",
                        "line": 11,
                        "title": "逻辑错误",
                        "body": "需要修改并重新构建。",
                    }
                ],
                auto_fix={
                    "mode": "same_pr",
                    "title": "改底层代码",
                    "instructions": "改掉逻辑错误",
                    "target_files": ["entry/src/main/ets/common/Foo.ets"],
                },
            )
        )
        fake = FakeGitHub(make_pr(), APP_FILES)
        code, fake, deepseek = self.run_flow(
            make_pr(), APP_FILES, (content, {}, "stop"), fake=fake
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 1)
        self.assertEqual(fake.updated_refs, [])
        self.assertEqual(fake.dispatches, [])
        self.assertEqual(fake.merge_requests, [])
        self.assertTrue(len(fake.inline_comments) >= 1)
        self.assertIn("自动修复未生效", fake.issue_comments[-1])

    def test_auto_fix_rejects_app_core_edit_from_fix_model(self):
        verdict = verdict_payload(
            approved=False,
            summary="文档有笔误。",
            issues=[
                {
                    "severity": "blocking",
                    "path": "docs/readme.md",
                    "line": 2,
                    "title": "笔误",
                    "body": "修正笔误。",
                }
            ],
            auto_fix={
                "mode": "same_pr",
                "title": "修正笔误",
                "instructions": "只改 docs/readme.md",
                "target_files": ["docs/readme.md"],
            },
        )
        fix_payload = {
            "summary": "越界修改",
            "changes": [
                {
                    "path": "entry/src/main/ets/common/Foo.ets",
                    "edits": [{"old": "const a = 1;", "new": "const a = 2;"}],
                }
            ],
        }
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.file_contents = {"docs/readme.md": "new line"}
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            None,
            fake=fake,
            side_effect=[
                (json.dumps(verdict), {}, "stop"),
                (json.dumps(fix_payload), {}, "stop"),
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.updated_refs, [])
        self.assertEqual(fake.dispatches, [])
        self.assertEqual(fake.merge_requests, [])
        self.assertIn("自动修复未生效", fake.issue_comments[-1])
        self.assertIn("不在维护类可编辑范围内", fake.issue_comments[-1])

    def test_auto_fix_preserves_executable_mode_and_new_file_default(self):
        verdict = verdict_payload(
            approved=False,
            summary="文档需要修正。",
            issues=[
                {
                    "severity": "blocking",
                    "path": "docs/readme.md",
                    "line": 2,
                    "title": "文档内容错误",
                    "body": "把 old 改成 new。",
                }
            ],
            auto_fix={
                "mode": "same_pr",
                "title": "docs: 修正维护文档",
                "instructions": "修改 docs/readme.md 并新增 docs/new.md",
                "target_files": ["docs/readme.md", "docs/new.md"],
            },
        )
        fix_payload = {
            "summary": "修正文档并新增文档",
            "changes": [
                {
                    "path": "docs/readme.md",
                    "edits": [{"old": "echo old", "new": "echo new"}],
                },
                {
                    "path": "docs/new.md",
                    "create": True,
                    "content": "# 新文档\n",
                },
            ],
        }
        files = [
            {
                "filename": "docs/readme.md",
                "status": "modified",
                "additions": 1,
                "deletions": 1,
                "patch": "@@ -1,1 +1,1 @@\n-echo old\n+echo new",
            }
        ]
        fake = FakeGitHub(make_pr(), files)
        fake.file_contents = {
            "docs/readme.md": "echo old\n"
        }
        fake.tree_contents = {
            "base-tree-sha": [
                {
                    "path": "docs",
                    "mode": "040000",
                    "type": "tree",
                    "sha": "tree-docs",
                }
            ],
            "tree-docs": [
                {
                    "path": "readme.md",
                    "mode": "100755",
                    "type": "blob",
                    "sha": "blob-old",
                }
            ],
        }
        code, fake, deepseek = self.run_flow(
            make_pr(),
            files,
            None,
            fake=fake,
            side_effect=[
                (json.dumps(verdict), {}, "stop"),
                (json.dumps(fix_payload), {}, "stop"),
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 2)
        self.assertEqual(len(fake.updated_refs), 1)
        entries = {entry["path"]: entry for entry in fake.trees[-1]["tree"]}
        self.assertEqual(entries["docs/readme.md"]["mode"], "100755")
        self.assertEqual(entries["docs/new.md"]["mode"], "100644")

    def test_auto_fix_rejects_undeclared_extra_file(self):
        verdict = verdict_payload(
            approved=False,
            summary="文档有笔误。",
            issues=[
                {
                    "severity": "blocking",
                    "path": "docs/readme.md",
                    "line": 2,
                    "title": "笔误",
                    "body": "修正笔误。",
                }
            ],
            auto_fix={
                "mode": "same_pr",
                "title": "修正笔误",
                "instructions": "只改 docs/readme.md",
                "target_files": ["docs/readme.md"],
            },
        )
        fix_payload = {
            "summary": "越出声明范围",
            "changes": [
                {
                    "path": "docs/other.md",
                    "create": True,
                    "content": "# 未声明的文件\n",
                }
            ],
        }
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.file_contents = {"docs/readme.md": "new line"}
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            None,
            fake=fake,
            side_effect=[
                (json.dumps(verdict), {}, "stop"),
                (json.dumps(fix_payload), {}, "stop"),
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 2)
        self.assertEqual(fake.updated_refs, [])
        self.assertEqual(fake.dispatches, [])
        self.assertEqual(fake.created_refs, [])
        self.assertEqual(fake.merge_requests, [])
        self.assertIn("自动修复未生效", fake.issue_comments[-1])
        self.assertIn("未声明的目标文件", fake.issue_comments[-1])

    def test_auto_fix_never_targets_workflow_or_tooling(self):
        for target in (
            ".github/workflows/ai-review.yml",
            "tooling/ai-review.py",
            "scripts/check-all.sh",
            "tools/build-check.ps1",
            "AGENTS.md",
            "CONTRIBUTING.md",
        ):
            with self.subTest(target=target):
                verdict = verdict_payload(
                    approved=False,
                    summary="维护流程文件需要修改。",
                    issues=[
                        {
                            "severity": "blocking",
                            "path": "docs/readme.md",
                            "line": 2,
                            "title": "需要人工处理",
                            "body": "由维护者处理。",
                        }
                    ],
                    auto_fix={
                        "mode": "same_pr",
                        "title": "修改受保护文件",
                        "instructions": "修改 %s" % target,
                        "target_files": [target],
                    },
                )
                fake = FakeGitHub(make_pr(), DOC_FILES)
                fake.file_contents = {target: "old content"}
                code, fake, deepseek = self.run_flow(
                    make_pr(), DOC_FILES, (json.dumps(verdict), {}, "stop"), fake=fake
                )
                self.assertEqual(code, 0)
                deepseek.assert_called_once()
                self.assertEqual(fake.updated_refs, [])
                self.assertEqual(fake.dispatches, [])
                self.assertEqual(fake.ai_review_dispatches, [])
                self.assertIn("自动修复未生效", fake.issue_comments[-1])
                self.assertIn("不在维护类可编辑范围内", fake.issue_comments[-1])

    def test_ci_lookup_ignores_old_success_when_newest_run_pending(self):
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = [
            {
                "head_sha": SHA,
                "id": 10,
                "status": "in_progress",
                "conclusion": None,
                "html_url": "https://example.invalid/ci/10",
                "created_at": "2026-12-23T01:00:00Z",
            },
            {
                "head_sha": SHA,
                "id": 9,
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://example.invalid/ci/9",
                "created_at": "2026-12-23T00:00:00Z",
            },
        ]
        self.assertIsNone(ai_review.fetch_latest_ci_result(fake, SHA))
        fake.ci_runs.insert(
            0,
            {
                "head_sha": SHA,
                "id": 11,
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://example.invalid/ci/11",
                "created_at": "2026-12-23T02:00:00Z",
            },
        )
        self.assertEqual(
            ai_review.fetch_latest_ci_result(fake, SHA),
            ("success", "https://example.invalid/ci/11"),
        )

    def test_large_unrelated_maintenance_issue_creates_issue_and_pr(self):
        verdict = verdict_payload(
            summary="当前 PR 无阻塞，另发现过期维护文档。",
            auto_fix={
                "mode": "new_pr",
                "title": "更新过期维护文档",
                "instructions": "把 docs/old.md 里的 old 改成 new",
                "issue_title": "docs/old.md 已过期",
                "issue_body": "说明过期内容与修复方案。",
                "pr_title": "docs: 更新过期维护文档",
                "target_files": ["docs/old.md"],
            },
        )
        fix_payload = {
            "summary": "更新过期维护文档",
            "changes": [
                {
                    "path": "docs/old.md",
                    "edits": [{"old": "old", "new": "new"}],
                }
            ],
        }
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.file_contents = {"docs/old.md": "old content"}
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            None,
            fake=fake,
            side_effect=[
                (json.dumps(verdict), {}, "stop"),
                (json.dumps(fix_payload), {}, "stop"),
            ],
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 2)
        self.assertEqual(len(fake.created_issues), 1)
        issue_payload = fake.created_issues[0]
        self.assertTrue(issue_payload["title"].startswith("[AI 自动修复]"))
        self.assertIn("<!-- guncat-ai-fix:", issue_payload["body"])
        self.assertEqual(len(fake.created_refs), 1)
        branch_ref = fake.created_refs[0]["ref"]
        self.assertTrue(branch_ref.startswith("refs/heads/ai-fix/"))
        self.assertEqual(len(fake.created_pulls), 1)
        pr_payload = fake.created_pulls[0]
        self.assertEqual(pr_payload["head"], branch_ref.replace("refs/heads/", ""))
        self.assertEqual(pr_payload["base"], "main")
        self.assertIn("Closes #900", pr_payload["body"])
        self.assertIn("<!-- guncat-ai-fix-pr:", pr_payload["body"])
        self.assertEqual(fake.dispatches, [{"ref": pr_payload["head"]}])
        self.assertEqual(
            fake.ai_review_dispatches,
            [
                {
                    "ref": "main",
                    "inputs": {
                        "pr_number": "501",
                        "head_sha": "c" * 39 + "1",
                    },
                }
            ],
        )
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("自动修复：已创建 issue", fake.issue_comments[-1])

    def test_auto_fix_skips_after_round_limit(self):
        verdict = verdict_payload(
            approved=False,
            summary="文档有笔误。",
            issues=[
                {
                    "severity": "blocking",
                    "path": "docs/readme.md",
                    "line": 2,
                    "title": "笔误",
                    "body": "修正笔误。",
                }
            ],
            auto_fix={
                "mode": "same_pr",
                "title": "修正笔误",
                "instructions": "把 new line 改成 fixed line",
                "target_files": ["docs/readme.md"],
            },
        )
        commits = [
            {"commit": {"message": "fix\n\nGuncat-AI-Auto-Fix: true"}},
            {"commit": {"message": "fix 2\n\nGuncat-AI-Auto-Fix: true"}},
        ]
        fake = FakeGitHub(make_pr(), DOC_FILES, commits=commits)
        fake.file_contents = {"docs/readme.md": "new line"}
        code, fake, deepseek = self.run_flow(
            make_pr(), DOC_FILES, (json.dumps(verdict), {}, "stop"), fake=fake, commits=commits
        )
        self.assertEqual(code, 0)
        self.assertEqual(deepseek.call_count, 1)
        self.assertEqual(fake.updated_refs, [])
        self.assertEqual(fake.dispatches, [])
        self.assertIn("自动修复未生效", fake.issue_comments[-1])
        self.assertIn("上限", fake.issue_comments[-1])

    def test_workflow_dispatch_ci_run_reviews_pr_without_pr_number(self):
        content = json.dumps(verdict_payload())
        fake = FakeGitHub(make_pr(), DOC_FILES)
        code, fake, deepseek = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={"RUN_EVENT": "workflow_dispatch", "PR_NUMBER": ""},
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(len(fake.merge_requests), 1)
        self.assertIn("已自动合并", fake.issue_comments[-1])

    def test_workflow_dispatch_review_waits_for_ci_and_respects_failure(self):
        content = json.dumps(verdict_payload())
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = [
            {
                "head_sha": SHA,
                "status": "completed",
                "conclusion": "failure",
                "html_url": "https://example.invalid/ci/9",
                "created_at": "2026-12-23T00:00:00Z",
            }
        ]
        code, fake, _ = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "workflow_dispatch",
                "PR_NUMBER": "42",
                "CI_WAIT_TIMEOUT_SECONDS": "0",
                "CI_POLL_INTERVAL_SECONDS": "0",
            },
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertIn("CI 未通过", fake.issue_comments[-1])

    def test_workflow_dispatch_review_times_out_when_ci_missing(self):
        content = json.dumps(verdict_payload())
        fake = FakeGitHub(make_pr(), DOC_FILES)
        fake.ci_runs = []
        code, fake, _ = self.run_flow(
            make_pr(),
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
            env={
                "RUN_EVENT": "workflow_dispatch",
                "PR_NUMBER": "42",
                "CI_WAIT_TIMEOUT_SECONDS": "0",
                "CI_POLL_INTERVAL_SECONDS": "0",
            },
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.merge_requests, [])
        self.assertIn("未通过（timeout）", fake.issue_comments[-1])

    def test_ai_fix_pr_bot_author_with_marker_is_trusted(self):
        content = json.dumps(verdict_payload())
        bot_pr = make_pr(
            user={"login": "github-actions[bot]"},
            author_association="NONE",
            body="<!-- guncat-ai-fix-pr:0123456789ab -->\n自动修复 PR",
        )
        fake = FakeGitHub(bot_pr, DOC_FILES)
        code, fake, deepseek = self.run_flow(
            bot_pr,
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(len(fake.merge_requests), 1)

    def test_ai_fix_pr_does_not_spawn_new_pr_auto_fix(self):
        verdict = verdict_payload(
            summary="发现一个较大的维护类新问题。",
            auto_fix={
                "mode": "new_pr",
                "title": "更新过期维护文档",
                "instructions": "把 old 改成 new",
                "issue_title": "docs/old.md 已过期",
                "issue_body": "说明过期内容与修复方案。",
                "target_files": ["docs/old.md"],
            },
        )
        bot_pr = make_pr(
            user={"login": "github-actions[bot]"},
            author_association="NONE",
            body="<!-- guncat-ai-fix-pr:0123456789ab -->\n自动修复 PR",
        )
        fake = FakeGitHub(bot_pr, DOC_FILES)
        fake.file_contents = {"docs/old.md": "old content"}
        code, fake, deepseek = self.run_flow(
            bot_pr,
            DOC_FILES,
            (json.dumps(verdict), {}, "stop"),
            fake=fake,
        )
        self.assertEqual(code, 0)
        deepseek.assert_called_once()
        self.assertEqual(fake.created_issues, [])
        self.assertEqual(fake.created_pulls, [])
        self.assertEqual(fake.created_refs, [])
        self.assertEqual(fake.dispatches, [])
        self.assertIn("自动修复未生效", fake.issue_comments[-1])
        self.assertIn("避免链式循环", fake.issue_comments[-1])

    def test_bot_pr_without_ai_fix_marker_is_skipped(self):
        content = json.dumps(verdict_payload())
        bot_pr = make_pr(
            user={"login": "github-actions[bot]"},
            author_association="NONE",
            body="普通 PR",
        )
        fake = FakeGitHub(bot_pr, DOC_FILES)
        code, fake, deepseek = self.run_flow(
            bot_pr,
            DOC_FILES,
            (content, {}, "stop"),
            fake=fake,
        )
        self.assertEqual(code, 0)
        deepseek.assert_not_called()
        self.assertEqual(fake.merge_requests, [])


class WorkflowConfigTests(unittest.TestCase):
    def test_workflow_does_not_cancel_in_progress_reviews(self):
        text = (ROOT / ".github" / "workflows" / "ai-review.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("cancel-in-progress: false", text)
        self.assertNotIn("cancel-in-progress: true", text)
        self.assertNotRegex(text, r"(?m)^concurrency:")
        self.assertRegex(
            text, r"issue_comment:\s*\n\s*types:\s*\[created,\s*edited\]"
        )
        self.assertIn("pull_request_review:", text)
        self.assertIn("pull_request_review_comment:", text)
        self.assertIn("triage:", text)
        self.assertIn("needs: triage", text)
        self.assertIn("--preflight", text)
        self.assertIn("TRIGGER_ACTOR:", text)
        self.assertIn("RUN_ACTION:", text)
        self.assertIn("TRIGGER_AUTHOR:", text)
        self.assertIn("timeout-minutes: 120", text)


class PreflightTests(unittest.TestCase):
    def test_preflight_filters_events_before_review_concurrency(self):
        checked_body = (
            "<!-- guncat-ai-review -->\n- [x] " + ai_review.MANUAL_RERUN_ITEM
        )
        placeholder = (
            "> [!NOTE]\n> Currently processing new changes in this PR. "
            "This may take a few minutes, please wait..."
        )
        cases = [
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "coderabbitai[bot]",
                    "TRIGGER_BODY": placeholder,
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "TRIGGER_AUTHOR": "coderabbitai[bot]",
                    "TRIGGER_BODY": placeholder,
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "random-user",
                    "TRIGGER_BODY": "hello",
                    "TRIGGER_ASSOCIATION": "NONE",
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "github-actions[bot]",
                    "TRIGGER_BODY": "<!-- guncat-ai-review --> summary",
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "TRIGGER_AUTHOR": "coderabbitai[bot]",
                    "TRIGGER_BODY": "CodeRabbit 最终评审：没有阻塞问题。",
                },
                True,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "TRIGGER_AUTHOR": "github-actions[bot]",
                    "TRIGGER_BODY": checked_body,
                },
                True,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "TRIGGER_AUTHOR": "zhubowen-bot",
                    "TRIGGER_BODY": "普通评论编辑",
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "edited",
                    "TRIGGER_AUTHOR": "random-user",
                    "TRIGGER_BODY": checked_body,
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "copilot-pull-request-reviewer[bot]",
                    "TRIGGER_BODY": (
                        "Copilot was unable to review because of insufficient remaining quota."
                    ),
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "pull_request_review",
                    "TRIGGER_AUTHOR": "coderabbitai[bot]",
                    "TRIGGER_BODY": "review completed",
                },
                True,
            ),
            (
                {
                    "RUN_EVENT": "pull_request_review_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "coderabbitai[bot]",
                    "TRIGGER_BODY": "review thread comment",
                },
                True,
            ),
            (
                # 人工维护者/代理的普通 PR 评论不自动触发审核（避免回复/总结评论造成审核风暴）；
                # 需要重新审核时走手动重审复选框（issue_comment edited 分支）。
                {
                    "RUN_EVENT": "issue_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "zhubowen-bot",
                    "TRIGGER_BODY": "请确认",
                    "TRIGGER_ASSOCIATION": "OWNER",
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "pull_request_review_comment",
                    "RUN_ACTION": "created",
                    "TRIGGER_AUTHOR": "zhubowen-bot",
                    "TRIGGER_BODY": "已修复，请复核",
                    "TRIGGER_ASSOCIATION": "OWNER",
                },
                False,
            ),
            (
                {
                    "RUN_EVENT": "pull_request_review",
                    "RUN_ACTION": "submitted",
                    "TRIGGER_AUTHOR": "zhubowen-bot",
                    "TRIGGER_BODY": "LGTM",
                    "TRIGGER_ASSOCIATION": "OWNER",
                },
                False,
            ),
            ({"RUN_EVENT": "workflow_dispatch"}, True),
            ({"RUN_EVENT": "pull_request"}, True),
            ({"RUN_EVENT": "push"}, False),
        ]
        for env, expected in cases:
            with self.subTest(env=env):
                allowed, _reason = ai_review.preflight_trigger_allowed(env)
                self.assertEqual(allowed, expected)


class FakeHttpResponse:
    def __init__(self, payload):
        if isinstance(payload, bytes):
            self._raw = payload
        else:
            self._raw = json.dumps(payload).encode("utf-8")

    def read(self, *args):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class DeepSeekRetryTests(unittest.TestCase):
    def test_empty_content_retries_with_thinking_disabled(self):
        responses = [
            {
                "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                "usage": {"completion_tokens": 8192},
            },
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"approved": true}'},
                    }
                ],
                "usage": {"completion_tokens": 10},
            },
        ]
        payloads = []

        def fake_urlopen(request, timeout=0):
            payloads.append(json.loads(request.data.decode("utf-8")))
            return FakeHttpResponse(responses[len(payloads) - 1])

        with mock.patch.object(
            ai_review.urllib.request, "urlopen", side_effect=fake_urlopen
        ), mock.patch.object(
            ai_review.time, "sleep", return_value=None
        ) as sleep_mock:
            content, usage, finish = ai_review.call_deepseek(
                "key", [{"role": "user", "content": "hi"}]
            )
        self.assertEqual(content, '{"approved": true}')
        self.assertEqual(finish, "stop")
        self.assertEqual(usage.get("completion_tokens"), 10)
        self.assertEqual(len(payloads), 2)
        self.assertEqual(payloads[0].get("thinking"), {"type": "enabled"})
        self.assertEqual(payloads[1].get("thinking"), {"type": "disabled"})
        self.assertNotIn("reasoning_effort", payloads[1])
        self.assertTrue(sleep_mock.called)

    def test_disabled_thinking_rejected_falls_back_to_plain_payload(self):
        payloads = []

        def fake_urlopen(request, timeout=0):
            payloads.append(json.loads(request.data.decode("utf-8")))
            call = len(payloads)
            if call == 1:
                return FakeHttpResponse(
                    {
                        "choices": [
                            {"finish_reason": "length", "message": {"content": "  "}}
                        ]
                    }
                )
            if call == 2:
                raise urllib.error.HTTPError(
                    ai_review.API_URL,
                    400,
                    "Bad Request",
                    {},
                    io.BytesIO(
                        b'{"error":{"message":"thinking disabled not supported"}}'
                    ),
                )
            return FakeHttpResponse(
                {
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": "ok"}}
                    ]
                }
            )

        with mock.patch.object(
            ai_review.urllib.request, "urlopen", side_effect=fake_urlopen
        ), mock.patch.object(ai_review.time, "sleep", return_value=None):
            content, _usage, _finish = ai_review.call_deepseek(
                "key", [{"role": "user", "content": "hi"}]
            )
        self.assertEqual(content, "ok")
        self.assertEqual(len(payloads), 3)
        self.assertEqual(payloads[0].get("thinking"), {"type": "enabled"})
        self.assertEqual(payloads[1].get("thinking"), {"type": "disabled"})
        self.assertNotIn("thinking", payloads[2])
        self.assertNotIn("reasoning_effort", payloads[2])

    def test_missing_choices_retries(self):
        responses = [
            {"choices": []},
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": "ok"}}
                ]
            },
        ]
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(1)
            return FakeHttpResponse(responses[len(calls) - 1])

        with mock.patch.object(
            ai_review.urllib.request, "urlopen", side_effect=fake_urlopen
        ), mock.patch.object(ai_review.time, "sleep", return_value=None):
            content, _usage, _finish = ai_review.call_deepseek(
                "key", [{"role": "user", "content": "hi"}]
            )
        self.assertEqual(content, "ok")
        self.assertEqual(len(calls), 2)

    def test_all_empty_responses_raise_review_error(self):
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(1)
            return FakeHttpResponse(
                {
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {"completion_tokens": 8192},
                }
            )

        with mock.patch.object(
            ai_review.urllib.request, "urlopen", side_effect=fake_urlopen
        ), mock.patch.object(ai_review.time, "sleep", return_value=None):
            with self.assertRaises(ai_review.ReviewError) as ctx:
                ai_review.call_deepseek("key", [{"role": "user", "content": "hi"}])
        self.assertEqual(len(calls), ai_review.DEEPSEEK_MAX_ATTEMPTS)
        self.assertIn("空内容", str(ctx.exception))
        self.assertIn("finish_reason=length", str(ctx.exception))

    def test_verdict_parse_failure_retries_with_correction(self):
        messages = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
        ]
        with mock.patch.object(
            ai_review,
            "call_deepseek",
            side_effect=[
                ("不是 JSON", {}, "stop"),
                (json.dumps(verdict_payload()), {"prompt_tokens": 1}, "stop"),
            ],
        ) as deepseek:
            verdict, usage, finish = ai_review.call_deepseek_verdict(
                "key", messages, {"docs/readme.md"}
            )
        self.assertEqual(deepseek.call_count, 2)
        self.assertTrue(verdict.get("approved"))
        self.assertEqual(usage.get("prompt_tokens"), 1)
        self.assertEqual(finish, "stop")
        second_messages = deepseek.call_args_list[1].args[1]
        self.assertEqual(second_messages[:2], messages)
        self.assertIn("不是合法的审核结论 JSON", second_messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()

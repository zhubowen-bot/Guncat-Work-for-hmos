#!/usr/bin/env python3
"""tooling/ai-review.py 的纯逻辑与流程单测（不访问网络）。"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import unittest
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
        self._pr_reads = 0
        self.merge_error = None

    def request(self, method, path, body=None, *, timeout=30):
        self.calls.append((method, path, body))
        pr = self.pr_versions[min(self._pr_reads, len(self.pr_versions) - 1)]
        if method == "GET" and path.startswith("/repos/%s/pulls/" % REPO) and path.count("/") == 5:
            self._pr_reads += 1
            return pr
        if method == "POST" and path.endswith("/pulls/42/comments"):
            self.inline_comments.append(body)
            return {"id": len(self.inline_comments)}
        if method == "POST" and path.endswith("/issues/42/comments"):
            self.issue_comments.append(body["body"])
            return {"id": len(self.issue_comments)}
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


class ReviewFlowTests(unittest.TestCase):
    def run_flow(self, pr, files, model_result, env=None, latest_pr=None, commits=None):
        fake = FakeGitHub(pr, files, commits=commits, latest_pr=latest_pr)
        content, usage, finish = model_result
        with mock.patch.object(ai_review, "GitHubClient", return_value=fake), mock.patch.object(
            ai_review, "call_deepseek", return_value=(content, usage, finish)
        ) as deepseek:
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


if __name__ == "__main__":
    unittest.main()

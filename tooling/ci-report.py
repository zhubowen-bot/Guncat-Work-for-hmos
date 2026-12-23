#!/usr/bin/env python3
"""汇总 CI 工作流各 job / step 结果，以 github-actions[bot] 身份在 PR 下发表评论。

由 .github/workflows/ci.yml 的 report job 调用；也可本地离线预览：
    python3 tooling/ci-report.py --dry-run                 # 查询当前运行并只打印，不发评论
    python3 tooling/ci-report.py --jobs-file jobs.json --dry-run

环境变量（GitHub Actions 自动注入）:
    GH_TOKEN / GITHUB_TOKEN   评论与查询 Actions jobs 用的令牌
    GH_REPO                   仓库 owner/name
    RUN_ID                    当前 Actions run id（查询 jobs 明细）
    RUN_URL                   本次运行详情链接
    EVENT_NAME / PR_NUMBER    事件名与 PR 编号（仅同仓库 pull_request 发评论）
    HEAD_REPO                  PR 来源仓库（与 GH_REPO 不一致即 fork PR，只写 step summary）
    HEAD_SHA                   本次检查提交
    REF_NAME / REF_TYPE        tag 推送时传给 version-check.py --tag
    GITHUB_STEP_SUMMARY       写入 Actions 运行摘要

退出码: 0 成功生成汇报（即使检查失败也返回 0，失败项由评论呈现）；1 API / 环境错误。
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORT_JOB_NAME = "CI 检查汇报（Bot）"
MARKER = "<!-- guncat-ci-bot -->"
JOB_ORDER = [
    "版本号一致性守护",
    "纯逻辑回归 + 类型检查",
    "py_runner 宿主协议测试",
    "Office 生成器离线验证",
]
NON_CHECK_STEPS = {
    "Set up job",
    "Complete job",
    "还原大体积随包库",
    "安装构建依赖",
    "安装 Python 校验依赖",
    "清掉已提交的旧产物",
    "失败时保留生成物以便排查",
}
STATUS_TEXT = {
    "success": "通过",
    "failure": "失败",
    "cancelled": "取消",
    "skipped": "跳过",
    "neutral": "中性",
    "timed_out": "超时",
    "action_required": "需处理",
    "in_progress": "进行中",
    "queued": "排队中",
    "pending": "等待中",
}
FAILED_STATES = {"failure", "timed_out", "action_required"}


def reconfigure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def status_text(state: str | None) -> str:
    value = state or "unknown"
    return STATUS_TEXT.get(value, value)


def read_version() -> str:
    try:
        text = (ROOT / "AppScope" / "app.json5").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "?"
    match = re.search(r'"versionName"\s*:\s*"([^"]+)"', text)
    return match.group(1) if match else "?"


def read_sha() -> str:
    sha = os.environ.get("HEAD_SHA", "").strip()
    if sha:
        return sha
    try:
        output = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT),
            text=True,
            encoding="utf-8",
            errors="replace",
            stderr=subprocess.DEVNULL,
        ).strip()
        return output or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def version_check_output() -> str:
    command = [sys.executable, str(ROOT / "tooling" / "version-check.py"), "--strict"]
    if os.environ.get("REF_TYPE") == "tag" and os.environ.get("REF_NAME"):
        command.extend(["--tag", os.environ["REF_NAME"]])
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run(
            command,
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "version-check.py 运行失败: %s" % exc
    output = "\n".join(part.strip() for part in (proc.stdout, proc.stderr) if part.strip())
    return output or "（无输出）"


def api_headers(token: str) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "guncat-ci-report",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    return headers


def fetch_jobs(args: argparse.Namespace) -> list[dict]:
    if args.jobs_file:
        raw = json.loads(pathlib.Path(args.jobs_file).read_text(encoding="utf-8"))
        return raw.get("jobs", []) if isinstance(raw, dict) else raw
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    run_id = os.environ.get("RUN_ID", "").strip()
    if not repo or not run_id:
        raise RuntimeError("缺少 GH_REPO 或 RUN_ID，无法查询 Actions jobs")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = api_headers(token)
    jobs: list[dict] = []
    for page in range(1, 11):
        url = (
            "https://api.github.com/repos/%s/actions/runs/%s/jobs?per_page=100&page=%d"
            % (repo, run_id, page)
        )
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError("查询 Actions jobs 失败（HTTP %s）: %s" % (exc.code, detail)) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("无法访问 GitHub API: %s" % exc.reason) from exc
        batch = data.get("jobs", [])
        jobs.extend(batch)
        if len(batch) < 100:
            break
    return jobs


def check_steps(job: dict) -> list[dict]:
    steps = []
    for step in job.get("steps") or []:
        name = step.get("name", "")
        if name in NON_CHECK_STEPS:
            continue
        if name.startswith("Run actions/") or name.startswith("Post Run actions/"):
            continue
        steps.append(step)
    steps.sort(key=lambda item: item.get("number", 0))
    return steps


def normalize_jobs(raw_jobs: list[dict]) -> list[dict]:
    jobs = [job for job in raw_jobs if job.get("name") != REPORT_JOB_NAME]
    order = {name: index for index, name in enumerate(JOB_ORDER)}
    jobs.sort(
        key=lambda job: (
            order.get(job.get("name", ""), len(order)),
            job.get("started_at") or "",
            job.get("name") or "",
        )
    )
    return jobs


def build_report(
    jobs: list[dict],
    *,
    sha: str,
    version: str,
    version_output: str,
    run_url: str,
) -> str:
    checks: list[dict] = []
    for job in jobs:
        checks.extend(check_steps(job))
    total = len(checks)
    passed = sum(1 for step in checks if step.get("conclusion") == "success")
    failed = sum(1 for step in checks if (step.get("conclusion") or "") in FAILED_STATES)
    other = total - passed - failed
    failed_jobs = [job for job in jobs if (job.get("conclusion") or "") in FAILED_STATES]
    if not failed_jobs and failed == 0:
        title = "CI 检查汇报：全部通过"
    else:
        problem_count = len(failed_jobs) if failed_jobs else max(1, failed)
        title = "CI 检查汇报：发现 %d 项未通过或异常" % problem_count

    lines = [MARKER, "### " + title, ""]
    subtitle_parts = [
        "检查提交 <code>" + (sha[:7] or "?") + "</code>",
        "版本 <code>" + version + "</code>",
    ]
    if run_url:
        subtitle_parts.append('<a href="' + run_url + '">查看运行详情</a>')
    lines.append("<sub>" + " · ".join(subtitle_parts) + "</sub>")
    lines.append("")
    lines.append(
        "**汇总**：%d 项检查，通过 %d / 失败 %d / 其他 %d"
        % (total, passed, failed, other)
    )
    lines.append("")

    for job in jobs:
        state = job.get("conclusion") or job.get("status") or "unknown"
        lines.append("- **%s** — %s" % (job.get("name", "未命名 job"), status_text(state)))
        steps = check_steps(job)
        if steps:
            for step in steps:
                step_state = step.get("conclusion") or step.get("status") or "unknown"
                lines.append("  - %s：%s" % (step.get("name", "?"), status_text(step_state)))
        elif state == "skipped":
            lines.append("  - （该事件下跳过）")
        else:
            lines.append("  - （无步骤明细）")

    if version_output:
        lines.extend(
            [
                "",
                "<details><summary>版本号同步点明细（tooling/version-check.py）</summary>",
                "",
                "```text",
                version_output,
                "```",
                "",
                "</details>",
            ]
        )
    lines.extend(["", "<sub>由 CI 工作流自动生成（github-actions[bot]）</sub>"])
    return "\n".join(lines)


def post_comment(repo: str, pr: str, body: str, token: str) -> dict:
    url = "https://api.github.com/repos/%s/issues/%s/comments" % (repo, pr)
    request = urllib.request.Request(
        url,
        data=json.dumps({"body": body}).encode("utf-8"),
        headers=api_headers(token),
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8") or "null")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="汇总 CI 检查结果并生成 Bot 汇报评论。")
    parser.add_argument("--dry-run", action="store_true", help="只生成汇报并打印，不发布 PR 评论")
    parser.add_argument("--jobs-file", help="从本地 JSON 文件读取 Actions jobs 列表（离线测试用）")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    reconfigure_streams()
    args = parse_args(argv)
    try:
        raw_jobs = fetch_jobs(args)
    except (RuntimeError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    jobs = normalize_jobs(raw_jobs)
    body = build_report(
        jobs,
        sha=read_sha(),
        version=read_version(),
        version_output=version_check_output(),
        run_url=os.environ.get("RUN_URL", "").strip(),
    )
    print(body)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(body + "\n")

    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    pr = os.environ.get("PR_NUMBER", "").strip()
    event = os.environ.get("EVENT_NAME", "").strip()
    head_repo = os.environ.get("HEAD_REPO", "").strip()
    same_repo = bool(head_repo and repo and head_repo.lower() == repo.lower())
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""

    if event == "pull_request" and pr and same_repo:
        if args.dry_run:
            print("[dry-run] 将向 %s#%s 发布 CI 汇报评论" % (repo, pr), file=sys.stderr)
        elif not token:
            print("缺少 GH_TOKEN，跳过发布 PR 评论", file=sys.stderr)
            return 1
        else:
            try:
                created = post_comment(repo, pr, body, token)
            except (urllib.error.HTTPError, urllib.error.URLError, OSError) as exc:
                print("发表 PR 评论失败: %s" % exc, file=sys.stderr)
                return 1
            print("created comment #%s on PR #%s" % (created.get("id"), pr))
    elif event == "pull_request" and pr and not same_repo:
        print("fork PR 只读令牌，不发布评论；完整结果已写入 step summary", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())

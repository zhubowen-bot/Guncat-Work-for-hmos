#!/usr/bin/env python3
"""开工前查重：找出仓库里可能与当前任务重叠的开放 PR 与开放 issue。

用法:
    python3 tooling/pr-overlap.py --query "版本号 一致性"
    python3 tooling/pr-overlap.py --query "日志 崩溃" --path entry/src/main/ets/Foo.ets
    python3 tooling/pr-overlap.py --all-open
    python3 tooling/pr-overlap.py --query "worktree" --strict --json

匹配依据:
- 关键词: 在开放 PR 的标题、正文、分支名、标签，以及开放 issue 的标题、正文、标签里匹配；
- 文件: --path 指定的文件或目录（缺省取当前分支相对 origin/main 的改动文件）与开放 PR 的改动文件比对；
- 默认排除同仓库同分支（当前分支）自己对应的开放 PR（--include-self 可关闭）；fork 的同名分支不会被误排除。

退出码:
- 0: 未发现可能重叠的开放项（或未传 --strict）；
- 2: --strict 且发现可能重叠的开放项；
- 1: 参数、仓库识别或网络请求失败。

注意: 脚本只做机械匹配，语义相近的问题仍需通读 --all-open 的开放 PR 列表确认。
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
API_ROOT = "https://api.github.com"
GITHUB_URL_RE = re.compile(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$")


def reconfigure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def run_git(*args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def detect_repo() -> str | None:
    remotes = [run_git("remote", "get-url", "origin"), run_git("config", "--get", "remote.origin.url")]
    for remote in remotes:
        if not remote:
            continue
        match = GITHUB_URL_RE.search(remote)
        if match:
            return f"{match.group(1)}/{match.group(2)}"
    return None


def get_token() -> str | None:
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip() or None
    return None


def api_get(path: str, headers: dict[str, str]):
    url = path if path.startswith("http") else f"{API_ROOT}{path}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        if exc.code in (403, 429) and "rate limit" in detail.lower():
            raise RuntimeError(
                f"GitHub API 限流（HTTP {exc.code}），请设置 GITHUB_TOKEN 或稍后重试: {detail}"
            ) from exc
        raise RuntimeError(f"GitHub API 请求失败（HTTP {exc.code}）: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法访问 GitHub API: {exc.reason}") from exc


def get_paged(path: str, headers: dict[str, str], max_pages: int = 10) -> list[dict]:
    items: list[dict] = []
    for page in range(1, max_pages + 1):
        sep = "&" if "?" in path else "?"
        batch = api_get(f"{path}{sep}per_page=100&page={page}", headers)
        if not isinstance(batch, list):
            raise RuntimeError("GitHub API 返回了非列表结果")
        items.extend(batch)
        if len(batch) < 100:
            break
    return items


def split_terms(values: list[str]) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for value in values:
        for term in re.split(r"[\s,，、;；]+", value.strip()):
            key = term.lower()
            if term and key not in seen:
                seen.add(key)
                terms.append(term)
    return terms


def normalize_path(value: str) -> str:
    path = value.replace("\\", "/").strip()
    while path.startswith("./"):
        path = path[2:]
    return path.rstrip("/")


def changed_files() -> list[str]:
    output = run_git("diff", "--name-only", "origin/main...HEAD")
    return [normalize_path(line) for line in output.splitlines() if line.strip()]


def current_branch() -> str:
    branch = run_git("rev-parse", "--abbrev-ref", "HEAD")
    return "" if branch == "HEAD" else branch


def keyword_hits(terms: list[str], *texts: str | None) -> list[str]:
    haystack = "\n".join(text or "" for text in texts).lower()
    return [term for term in terms if term.lower() in haystack]


def overlap_files(paths: list[str], pr_files: list[str]) -> list[str]:
    overlaps: set[str] = set()
    for target in paths:
        prefix = target + "/"
        for changed in pr_files:
            if changed == target or changed.startswith(prefix):
                overlaps.add(changed)
    return sorted(overlaps)


def label_text(item: dict) -> str:
    return " ".join(label.get("name", "") for label in item.get("labels") or [])


def pull_files(repo: str, number: int, headers: dict[str, str]) -> list[str]:
    # GitHub PR files API 最多返回 3000 个文件（30 页 × 100），逐页取到不足 100 条为止
    files = get_paged(f"/repos/{repo}/pulls/{number}/files", headers, max_pages=30)
    return [entry.get("filename", "") for entry in files if entry.get("filename")]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="开工前查重：找出可能与当前任务重叠的开放 PR 与开放 issue。",
    )
    parser.add_argument("keywords", nargs="*", help="关键词（多个词可用空格分隔）")
    parser.add_argument("-q", "--query", action="append", default=[], help="关键词字符串，可重复传入")
    parser.add_argument(
        "--path",
        action="append",
        default=[],
        help="预计改动的文件或目录，可重复传入；缺省取当前分支相对 origin/main 的改动文件",
    )
    parser.add_argument("--repo", help="owner/name；缺省从 git remote origin 识别")
    parser.add_argument("--all-open", action="store_true", help="列出全部开放 PR 与 issue")
    parser.add_argument("--include-self", action="store_true", help="不排除当前分支自己的 PR")
    parser.add_argument("--strict", action="store_true", help="发现可能重叠项时以退出码 2 结束")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    reconfigure_streams()
    args = build_parser().parse_args(argv)
    repo = (args.repo or detect_repo() or "").strip().strip("/")
    if "/" not in repo:
        print("无法识别 GitHub 仓库，请用 --repo owner/name 指定。", file=sys.stderr)
        return 1

    terms = split_terms(list(args.keywords) + list(args.query))
    paths = [normalize_path(item) for item in args.path if normalize_path(item)]
    derived_paths = False
    if not paths and not args.all_open:
        paths = changed_files()
        derived_paths = bool(paths)

    token = get_token()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "guncat-pr-overlap",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        open_prs = get_paged(f"/repos/{repo}/pulls?state=open", headers)
        open_issues_raw = get_paged(f"/repos/{repo}/issues?state=open", headers, max_pages=5)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    open_issues = [item for item in open_issues_raw if "pull_request" not in item]

    branch = current_branch()
    excluded_self: list[int] = []
    pr_summaries: list[dict] = []
    pr_matches: list[dict] = []
    for pr in open_prs:
        number = int(pr["number"])
        head_ref = (pr.get("head") or {}).get("ref", "")
        head_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name", "")
        summary = {
            "number": number,
            "title": pr.get("title") or "",
            "branch": head_ref,
            "author": (pr.get("user") or {}).get("login", ""),
            "draft": bool(pr.get("draft")),
            "updated_at": pr.get("updated_at") or "",
            "url": pr.get("html_url") or "",
        }
        pr_summaries.append(summary)
        if (
            not args.include_self
            and branch
            and head_ref == branch
            and head_repo.lower() == repo.lower()
        ):
            excluded_self.append(number)
            continue

        hits = keyword_hits(terms, summary["title"], pr.get("body"), head_ref, label_text(pr))
        overlaps: list[str] = []
        if paths:
            try:
                overlaps = overlap_files(paths, pull_files(repo, number, headers))
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return 1
        if hits or overlaps:
            pr_matches.append(
                {
                    **summary,
                    "keyword_hits": hits,
                    "overlap_files": overlaps,
                    "score": len(hits) * 10 + len(overlaps),
                }
            )
    pr_matches.sort(key=lambda item: (-item["score"], item["number"]))

    issue_summaries: list[dict] = []
    issue_matches: list[dict] = []
    for issue in open_issues:
        number = int(issue["number"])
        summary = {
            "number": number,
            "title": issue.get("title") or "",
            "author": (issue.get("user") or {}).get("login", ""),
            "updated_at": issue.get("updated_at") or "",
            "url": issue.get("html_url") or "",
        }
        issue_summaries.append(summary)
        hits = keyword_hits(terms, summary["title"], issue.get("body"), label_text(issue))
        if hits:
            issue_matches.append({**summary, "keyword_hits": hits, "score": len(hits)})
    issue_matches.sort(key=lambda item: (-item["score"], item["number"]))

    show_all = args.all_open or (not terms and not paths)
    result = {
        "repo": repo,
        "branch": branch,
        "excluded_self_prs": excluded_self,
        "keywords": terms,
        "paths": paths,
        "derived_paths": derived_paths,
        "open_pr_count": len(pr_summaries),
        "open_issue_count": len(issue_summaries),
        "pr_matches": pr_matches,
        "issue_matches": issue_matches,
        "open_prs": pr_summaries,
        "open_issues": issue_summaries,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"仓库: {repo}")
        print(f"关键词: {'、'.join(terms) if terms else '（未提供）'}")
        if paths:
            label = "比对文件（当前分支改动）" if derived_paths else "比对文件"
            print(f"{label}: {'、'.join(paths)}")
        print(f"开放 PR: {len(pr_summaries)} 个 | 开放 issue: {len(issue_summaries)} 个")
        if excluded_self:
            print(f"已排除当前分支 {branch} 对应的开放 PR: #{'、#'.join(str(n) for n in excluded_self)}")

        if show_all:
            if not terms and not paths:
                print("\n未提供关键词或 --path，以下列出全部开放项供逐条核对：")
            print(f"\n全部开放 PR（{len(pr_summaries)}）:")
            for item in pr_summaries:
                draft = " [draft]" if item["draft"] else ""
                print(f"  #{item['number']}{draft} {item['title']}  （分支 {item['branch']}，作者 {item['author']}）")
                print(f"       {item['url']}")
            if not pr_summaries:
                print("  无")
            print(f"\n全部开放 issue（{len(issue_summaries)}）:")
            for item in issue_summaries[:50]:
                print(f"  #{item['number']} {item['title']}  （作者 {item['author']}）")
                print(f"       {item['url']}")
            if not issue_summaries:
                print("  无")
            elif len(issue_summaries) > 50:
                print(f"  ……其余 {len(issue_summaries) - 50} 条从略，可用 --json 查看")

        print(f"\n可能重叠的开放 PR（{len(pr_matches)}）:")
        for item in pr_matches:
            draft = " [draft]" if item["draft"] else ""
            print(f"  #{item['number']}{draft} {item['title']}")
            print(f"       分支: {item['branch']} | 作者: {item['author']} | 更新: {item['updated_at'][:10]}")
            if item["keyword_hits"]:
                print(f"       命中关键词: {'、'.join(item['keyword_hits'])}")
            if item["overlap_files"]:
                print(f"       重叠文件: {'、'.join(item['overlap_files'])}")
            print(f"       {item['url']}")
        if not pr_matches:
            print("  无")

        print(f"\n可能重叠的开放 issue（{len(issue_matches)}）:")
        for item in issue_matches:
            print(f"  #{item['number']} {item['title']}  （命中: {'、'.join(item['keyword_hits'])}）")
            print(f"       {item['url']}")
        if not issue_matches:
            print("  无")

        if pr_matches or issue_matches:
            print(
                f"\n结论: 发现 {len(pr_matches) + len(issue_matches)} 个可能重叠的开放项，"
                "请先核对标题、正文与 diff，确认是否需要在已有 PR 上协作。"
            )
        elif terms or paths:
            print("\n结论: 未发现机械匹配的开放项；语义相近的问题仍建议用 --all-open 通读一遍。")
        else:
            print("\n结论: 请通读上面的开放项列表，确认没有相同或相似的修复。")

    if args.strict and (pr_matches or issue_matches):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""检查版本号各同步点是否一致（防止只改了其中几处）。

用法:
    python3 tooling/version-check.py              # 只报告
    python3 tooling/version-check.py --strict     # 有不一致返回 1（CI / 打包门槛用）
    python3 tooling/version-check.py --tag v7.3.0 # 额外校验 release tag 与 versionName 一致

基准是 `AppScope/app.json5` 的 `versionName`，核对 `AGENTS.md` §3 列出的同步点：
versionCode 公式、`Constants.APP_VERSION`、README / README_EN 的版本徽章与当前版本行、
更新记录里的版本范围、「玩转应用」首页 hero-sub 与维护指南「本次修订」、
`docs/guides/device-verification.md` 的「应用版本」、`CHANGELOG.md` 顶部版本小节。
versionCode 默认按 `major*100 + minor*10 + patch` 计算；需要偏离公式时，在
`tooling/version-code-overrides.json` 的 `overrides` 里登记 `"versionName": versionCode`，
本地与 CI 共用这份显式覆盖。
CI 在 push tag `v*` 时会自动校验 tag。
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

APP_JSON5 = ROOT / "AppScope/app.json5"
OVERRIDES = ROOT / "tooling/version-code-overrides.json"
CONSTANTS = ROOT / "entry/src/main/ets/common/Constants.ts"
README = ROOT / "README.md"
README_EN = ROOT / "README_EN.md"
CHANGELOG = ROOT / "CHANGELOG.md"
GUIDE_HTML = ROOT / "entry/src/main/resources/rawfile/玩转应用/index.html"
MAINTAIN_GUIDE = ROOT / "entry/src/main/resources/rawfile/玩转应用/维护指南.md"
DEVICE_VERIFICATION = ROOT / "docs/guides/device-verification.md"

VERSION_RE = r"(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)"


def rel(path: pathlib.Path) -> str:
    return path.relative_to(ROOT).as_posix()


def find(path: pathlib.Path, pattern: str, label: str):
    """在文件里按正则取第一个捕获组；文件缺失或匹配不到返回 (None, 问题说明)。"""
    if not path.is_file():
        return None, "缺少文件 %s" % rel(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(pattern, text, re.M)
    if not match:
        return None, "%s 里找不到%s" % (rel(path), label)
    return match.group(1), None


def load_overrides():
    """读取 versionName -> versionCode 的显式覆盖；文件不存在时返回空表。"""
    overrides = {}
    problems = []
    if not OVERRIDES.is_file():
        return overrides, problems
    try:
        data = json.loads(OVERRIDES.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, ["%s 解析失败: %s" % (rel(OVERRIDES), exc)]
    raw = data.get("overrides", data) if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}, ["%s 的 overrides 必须是 {\"versionName\": versionCode} 对象" % rel(OVERRIDES)]
    for name, code in raw.items():
        if name.startswith("_"):
            continue
        if not isinstance(name, str) or not isinstance(code, int) or isinstance(code, bool):
            problems.append("%s: %r -> %r 无效（versionName 为字符串，versionCode 为整数）"
                            % (rel(OVERRIDES), name, code))
            continue
        overrides[name] = code
    return overrides, problems


def main() -> int:
    strict = "--strict" in sys.argv
    tag = None
    if "--tag" in sys.argv:
        idx = sys.argv.index("--tag")
        if idx + 1 >= len(sys.argv):
            print("--tag 需要一个参数，例如 --tag v7.3.0")
            return 2
        tag = sys.argv[idx + 1]
    elif os.environ.get("GITHUB_REF_TYPE") == "tag":
        tag = os.environ.get("GITHUB_REF_NAME") or None
    elif os.environ.get("GITHUB_REF", "").startswith("refs/tags/"):
        tag = os.environ["GITHUB_REF"].split("refs/tags/", 1)[1]

    problems: list[str] = []
    rows: list[tuple[str, str, bool]] = []
    overrides, override_problems = load_overrides()
    problems.extend(override_problems)

    version_code_raw, err = find(APP_JSON5, r'"versionCode"\s*:\s*(\d+)', " versionCode")
    if err:
        problems.append(err)
    version, err = find(APP_JSON5, r'"versionName"\s*:\s*"([^"]+)"', " versionName")
    if err:
        problems.append(err)
    if not version:
        print("无法读取基准版本 AppScope/app.json5 的 versionName，检查终止")
        for item in problems:
            print("  -", item)
        return 1 if strict else 0

    print("版本基准: %s (versionCode %s, 来自 %s)"
          % (version, version_code_raw or "?", rel(APP_JSON5)))

    def record(label: str, actual: str | None, err: str | None, expected: str) -> None:
        if err:
            problems.append(err)
            return
        value = actual or ""
        rows.append((label, value, value == expected))
        if value != expected:
            problems.append("%s: 实际 %s，应为 %s" % (label, value, expected))

    def check_text(path: pathlib.Path, pattern: str, what: str, expected: str) -> None:
        actual, err = find(path, pattern, what)
        record("%s: %s" % (rel(path), what), actual, err, expected)

    # 1. versionCode：默认 major*100 + minor*10 + patch；有显式覆盖时以覆盖为准
    if version_code_raw is not None:
        match = re.match(r"^(\d+)\.(\d+)\.(\d+)", version)
        if version in overrides:
            expected_code = overrides[version]
            basis = "显式覆盖 %s" % rel(OVERRIDES)
        elif match:
            expected_code = (int(match.group(1)) * 100
                             + int(match.group(2)) * 10
                             + int(match.group(3)))
            basis = "公式 major*100+minor*10+patch"
        else:
            expected_code = None
            problems.append("%s: versionName %s 不是 major.minor.patch 形式，且 %s 里没有显式覆盖"
                            % (rel(APP_JSON5), version, rel(OVERRIDES)))
        if expected_code is not None:
            same = int(version_code_raw) == expected_code
            rows.append(("versionCode 校验（%s）" % basis, version_code_raw, same))
            if not same:
                problems.append("%s: versionCode %s 与 versionName %s 不匹配（按%s应为 %d）"
                                % (rel(APP_JSON5), version_code_raw, version, basis, expected_code))

    # 2. 应用内版本常量
    check_text(CONSTANTS, r"APP_VERSION\s*:\s*string\s*=\s*['\"]([^'\"]+)['\"]", "APP_VERSION", version)

    # 3. README / README_EN：版本徽章、当前版本行、更新记录表版本范围
    badge_pattern = r"img\.shields\.io/badge/version-(.+?)-blue\)"
    check_text(README, badge_pattern, "版本徽章", version)
    check_text(README, r"当前应用版本：\s*`([^`]+)`", "当前应用版本", version)
    check_text(README, r"4\.2\.0\s*→\s*" + VERSION_RE, "更新记录版本范围", version)

    check_text(README_EN, badge_pattern, "version badge", version)
    check_text(README_EN, r"Current app version:\s*`([^`]+)`", "Current app version", version)
    check_text(README_EN, r"from\s+4\.2\.0\s+to\s+" + VERSION_RE, "changelog version range", version)

    # 4. 「玩转应用」首页 hero-sub：Version X.Y.Z (versionCode_N)
    if not GUIDE_HTML.is_file():
        problems.append("缺少文件 %s" % rel(GUIDE_HTML))
    else:
        text = GUIDE_HTML.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'class="[^"]*hero-sub[^"]*"[^>]*>\s*Version\s+([^\s<(]+)\s*\((\d+)_\d+\)', text)
        if not match:
            problems.append("%s 里找不到 hero-sub（应形如 Version %s (%s_1)）"
                            % (rel(GUIDE_HTML), version, version_code_raw or "versionCode"))
        else:
            hero_version, hero_code = match.group(1), match.group(2)
            version_ok = hero_version == version
            code_ok = version_code_raw is None or hero_code == version_code_raw
            rows.append(("%s: hero-sub" % rel(GUIDE_HTML),
                         "%s (%s)" % (hero_version, hero_code), version_ok and code_ok))
            if not version_ok:
                problems.append("%s: hero-sub 版本 %s，应为 %s"
                                % (rel(GUIDE_HTML), hero_version, version))
            if not code_ok:
                problems.append("%s: hero-sub versionCode %s，应为 %s"
                                % (rel(GUIDE_HTML), hero_code, version_code_raw))

    # 5. 玩转应用维护指南的「本次修订」
    check_text(MAINTAIN_GUIDE, r"^##\s*本次修订（Version\s+" + VERSION_RE, "本次修订版本", version)

    # 6. 真机验证文档的当前版本
    check_text(DEVICE_VERIFICATION, r"应用版本\s+" + VERSION_RE, "应用版本", version)

    # 7. CHANGELOG 顶部版本小节：允许「未发布」；否则必须是当前版本
    if not CHANGELOG.is_file():
        problems.append("缺少文件 %s" % rel(CHANGELOG))
    else:
        text = CHANGELOG.read_text(encoding="utf-8", errors="replace")
        top = re.search(r"^##\s+(.+?)\s*$", text, re.M)
        if not top:
            problems.append("%s 里找不到版本小节（## ...）" % rel(CHANGELOG))
        else:
            heading = top.group(1)
            if heading == "未发布":
                rows.append(("%s: 顶部小节" % rel(CHANGELOG), "未发布", True))
                following = re.search(r"^##\s+(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)",
                                      text[top.end():], re.M)
                if not following:
                    problems.append("%s: 「## 未发布」下面找不到已发布的版本小节" % rel(CHANGELOG))
                else:
                    same = following.group(1) == version
                    rows.append(("%s: 未发布下方最近的版本" % rel(CHANGELOG),
                                 following.group(1), same))
                    if not same:
                        problems.append("%s: 「## 未发布」下面最近的版本是 %s，应与当前版本 %s 一致"
                                        % (rel(CHANGELOG), following.group(1), version))
            else:
                match = re.match(r"^(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)", heading)
                if not match:
                    problems.append("%s: 顶部小节标题「## %s」既不是「未发布」也不是版本号"
                                    % (rel(CHANGELOG), heading))
                else:
                    same = match.group(1) == version
                    rows.append(("%s: 顶部版本小节" % rel(CHANGELOG), match.group(1), same))
                    if not same:
                        problems.append("%s: 顶部版本小节 %s，应为 %s"
                                        % (rel(CHANGELOG), match.group(1), version))

    # 8. release tag（--tag 或 CI 的 tag 触发）
    if tag is not None:
        normalized = tag[1:] if tag.startswith("v") else tag
        same = normalized == version
        rows.append(("release tag", tag, same))
        if not same:
            problems.append("release tag %s 与应用版本 %s 不一致（发版前先同步版本号再打 tag）"
                            % (tag, version))

    for label, value, ok in rows:
        print("  %s %s = %s" % ("OK  " if ok else "FAIL", label, value))
    if not problems:
        print("版本号同步点全部一致")
        return 0
    print("发现 %d 个问题:" % len(problems))
    for item in problems:
        print("  -", item)
    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main())

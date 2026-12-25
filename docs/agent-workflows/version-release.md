# 版本与发布

本文仅在用户明确要求发布某个版本、同步版本号，或任务确实命中三端同步条件时使用。默认不升版本。

## 默认规则

- 无人明确说“发布 x.y.z”或“同步版本号到 x.y.z”时，版本不变。
- `CHANGELOG.md` 顶部用 `## 未发布` 收当前开发周期内容，不自编版本号。
- 不为补齐 CHANGELOG 而修改 `AppScope/app.json5`、`Constants.APP_VERSION` 或 README 徽章。

## 明确升版

先确定目标版本号与 versionCode：7.x 按 `major * 100 + minor * 10 + patch` 递增，例如 `7.2.0 -> 720`。用户明确给出值优先。偏离公式须在 `tooling/version-code-overrides.json` 的 `overrides` 登记 `"versionName": versionCode`；本地与 CI 共用这份可审计覆盖。

同步以下位置：

| 位置 | 同步内容 |
| --- | --- |
| `AppScope/app.json5` | `versionName`、`versionCode` |
| `entry/src/main/ets/common/Constants.ts` | `APP_VERSION` |
| `README.md` | 版本徽章、当前应用版本行、更新记录表格版本范围 |
| `README_EN.md` | 同上（英文） |
| `entry/src/main/resources/rawfile/玩转应用/index.html` | 首页 `hero-sub`、新功能入口、新版本子页 |
| `entry/src/main/resources/rawfile/玩转应用/维护指南.md` | 版本页记录与本次修订说明 |
| `CHANGELOG.md` | `## 未发布` 改为 `## X.Y.Z（YYYY-MM-DD）` |
| `docs/guides/device-verification.md` | “应用版本 X.Y.Z”等当前版本引用 |
| `docs/architecture/background-keepalive.md` | “适用版本”等与当前版本绑定的说明（仅相关时） |

`docs/releases/` 与 `docs/ALIGNMENT_STATUS.md` 属于三端发布材料，不在单仓库同步范围，只有满足下一节条件时才处理。

同步后在仓库搜索旧版本号与旧 versionCode，确认没有遗漏，再运行一致性检查（CI 与 `tools/build-check.ps1` 也会运行）：

```bash
rg -n "<旧版本号>|<旧 versionCode>" --glob '!entry/build/**' --glob '!third_party/**'
python3 tooling/version-check.py --strict
```

历史发布说明（如 `docs/releases/v6.x.md`、`v7.0.0.md`）与 `CHANGELOG.md` 已发布的旧版本小节保持原样。

## 三端同步

`docs/releases/`、`docs/ALIGNMENT_STATUS.md` 与跨平台发布说明描述 PC、Android、HarmonyOS 三端状态，不能由鸿蒙单仓库推断。必须同时满足以下条件才修改：

1. 上级目录存在 `../Guncat-Work-for-hmos`、`../Guncat-Work-for-android`、`../Guncat-Work-for-pc`；
2. 改动在三端均已实现或确认，或用户明确要求三端对齐；
3. 已读另两仓库当前版本、`CHANGELOG.md`、发布说明与实际功能状态。

缺仓库或只改鸿蒙版时，不动这两处，并汇报“三端文档未动，因只有当前仓库改动”。

三端同步时，以三个仓库实际状态为准，不把鸿蒙细节套到 PC/Android。发布说明的平台差异、产物表和版本号分别核对；未实现写“—”，不补想象。`docs/ALIGNMENT_STATUS.md` 的日期、三端版本和差异项按另两仓库现状修改；三仓库分别提交，不在一个仓库假装三端都改完。

## 发布说明写作

- 发布说明只写本版带给用户的功能、行为与边界，保持产品语气；不标注任务指令、写作来源、内容继承关系或需求背景。
- 平台范围在「本次更新一览」表格下方的图例说明之后，用一句自然的话统一交代，例如“未特别注明时同时适用于 Windows、Android 与 HarmonyOS”；后文不再反复写“三端”，只在平台专属、能力或形态有差异时点名平台。
- 历史预览版继续作为独立记录保留在更新日志中；正式版正文不写“预览内容已并入”“仅某端预览”等归档说明。

## 应用内更新日志

设置 →「系统」→「更新日志」展示 `docs/releases/` 的全部发布说明。`docs/releases/` 与当前应用版本没有强对应关系，不按 `Constants.APP_VERSION` 过滤；`8.0.0` 可以同时有 `8.0.0-preview`、`8.0.0-alpha` 等独立发布说明。

每次新增、修改、重命名或删除 `docs/releases/*.md`，同步执行：

1. 运行 `python3 tooling/release-notes.py --sync`，把源文件原样复制到 `entry/src/main/resources/rawfile/releases/`，并清理多余副本。`docs/releases/` 是唯一事实源，不只手改随包副本。
2. 手工维护 `entry/src/main/ets/common/ReleaseNotes.ts` 的 `RELEASE_NOTES`：为新文件补条目，删除已移除文件的条目，文件改名时同步改路径与标题。
3. 运行 `python3 tooling/release-notes.py --check`。脚本只校验内容一致、无缺漏/多余文件和清单覆盖完整，不生成或推断顺序。

顺序规则：

- 数组顺序就是界面从上到下的顺序，始终从新到旧。
- 顺序必须写死在 `RELEASE_NOTES` 中，禁止用文件名、版本号、日期或 `.sort()` 自动排序。
- 版本后缀不按字典序判断。`7.0.0-alpha` 是 `7.0.0` 的后续版本，因此在列表中必须位于 `7.0.0` 上方；其他不符合直觉的后缀同样按实际发布顺序手工插入。

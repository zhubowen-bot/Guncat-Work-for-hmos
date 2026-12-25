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

# 文档同步

文档是交付物。改代码前找对应文档，改完立即回写，不等发版。

## 改动类型与常同步位置

| 改动类型             | 通常需要同步                                                                                                    |
| ---------------- | --------------------------------------------------------------------------------------------------------- |
| 用户可见功能、设置项、交互变化  | `README.md`、`README_EN.md`、`docs/features.md`、`docs/guides/usage.md`；发版时按 [“玩转应用”页面](app-tour-page.md) 处理 |
| 架构、运行时、数据流       | `docs/architecture/` 对应文档                                                                                 |
| shell、Python、原生库 | `docs/architecture/release-checklist.md`、`docs/guides/device-verification.md`、相关 Python 文档                |
| 界面截图、示意图         | `docs/images/`；玩转应用配图放 `entry/src/main/resources/rawfile/玩转应用/assets/`                                    |
| 版本号、发布物          | 按 [版本与发布](version-release.md) 的完整清单同步                                                                     |
| 三端发布说明、三端对照      | `docs/releases/`、`docs/ALIGNMENT_STATUS.md`；仅在 [版本与发布](version-release.md) 的三端条件满足时处理                     |
| 应用内更新日志          | 每次增删改 `docs/releases/*.md`：同步 `rawfile/releases/` 并手工维护 `common/ReleaseNotes.ts`；规则见 [版本与发布](version-release.md#应用内更新日志) |
| 协作流程             | `CONTRIBUTING.md`、`AGENTS.md`、`docs/architecture/release-checklist.md`，以及命中的 `docs/agent-workflows/` 文档   |

## README 中英文必须同步

修改 `README.md` 时必须同步修改 `README_EN.md`，反过来也一样。两版保持相同章节结构、信息粒度、重点顺序和精简程度，不能只更新其中一版，也不能一版扩写成详细版、另一版留成摘要版。完成前对照两版差异，确认双方覆盖一致。

## 内容要求

- 行为描述与代码一致；不留下“旧版本这样做”的过期段落，除非明确标为历史。
- 修改术语、入口名或文件名时，用旧词全仓搜索，连同文档、注释和提示词一起更新。
- 中文文档用中文，`README_EN.md` 用英文，代码注释沿用现有语言。
- 改完运行 `python tooling/docs-check.py --strict`；坏链会让 CI 失败。纯文档任务同样按此检查。

## README 只写用户关心的结果

`README.md` 与 `README_EN.md` 是门面，不是实现说明或验收清单。新增功能不要把本版细节原样堆入，以免淹没重点：

- 只回答用户三问：能得到什么、在哪用、有何边界。内部实现方式、项目数量与清单、样式细节、逐文件改动流水账一律不写。
- 不写 goal/schedule 等内部工具名，不写提示词档位与上游智能体的逐项映射，不写组件数量区间（如 8～14 个），不写卡片描边、阴影、圆角、间距、布局，不写指标单位排版、图表留缝。
- 不写 CI/Bot 工作流实现细节，例如 `workflow_run` 触发、令牌权限、artifact、步骤明细、脚本内联或检查项清单。需要说明时写进 `docs/features.md`、`docs/architecture/` 或 `docs/prompts/`，README 只留概述和链接。
- 不写草稿/会话生命周期、模式固化时机、工作区迁移、旧数据合并、UTD 类型匹配或入口兼容策略等实现与交互细节。即使这些改动修复了严重缺陷或支撑了重要功能，也只在功能、使用或架构文档中说明；README 不因修复重要就把它提升为能力卖点。
- 不重复。同一件事不在简介、形态对比、能力概览等章节反复讲，不新开与现有章节高度重合的整节。新增前通读现有章节，能并入就近段落就并入。
- 克制修辞。少用粗体、破折号堆叠、感叹号和口语化形容，语气参照 `docs/features.md` 的平实写法。
- 档位用列表，不展开逐档差异；名称与入口足够，具体适配和提示词差异交给对应文档。

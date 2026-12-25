# AGENTS.md

本文件是仓库 AI 协作规则的入口，只负责场景路由，不重复具体流程。先判断当前任务属于哪些场景，再阅读命中的外部文档和它们引用的共享规则；不要一次加载整个 `docs/agent-workflows/`。

用户当次明确要求优先于仓库默认流程，例如“只修改文件，不提交、不建 PR”。场景文档之间的共用规则放在共享文档中，避免同一句话在多处漂移。

## 仓库速览

- HarmonyOS 原生应用，使用 ArkTS/ArkUI，入口模块为 `entry`。
- 应用代码在 `entry/src/main/ets/`；随包资源在 `entry/src/main/resources/rawfile/`，包含“玩转应用”、技能文档和智能体提示词。
- 设备内原生执行核在 `third_party/bettersh/iec/`，作为 `iec` 模块参与构建。
- 测试与离线验证在 `test/`；项目文档在 `docs/`。
- HAP 构建门槛是 `tools/build-check.ps1`，调用本机 DevEco Studio 的 hvigor 打包。

## 使用方法

1. 任何产生文件改动的任务，先读 [任务生命周期](docs/agent-workflows/task-lifecycle.md)，再按下方路由读场景文档。
2. 同时命中多个场景时全部阅读。例如“新增功能并提 PR”要读新增功能、文档同步、CHANGELOG、构建判定和 GitHub 协作文档。
3. 场景文档引用的共享文档按需继续阅读。只读排查和无文件改动的问答不套用提交、推送与 PR 流程。
4. 没有完全匹配的场景时，选最接近的主场景并补读相关 `docs/`；仍不确定时先读 `README.md`、`CONTRIBUTING.md` 和任务对应架构文档，不猜流程。

## 场景路由

| 当前任务                                  | 先读文档                                                      |
| ------------------------------------- | --------------------------------------------------------- |
| 提交、推送、开/更新 PR、查重、同步上游、处理评审线程、合并 PR    | [GitHub 提交与 PR](docs/agent-workflows/github-pr.md)        |
| 只修改 `CHANGELOG.md`，或在其他任务中判断是否记录更新    | [更新日志](docs/agent-workflows/changelog.md)                 |
| 用户明确要求升版本号、发布版本，或处理三端发布材料             | [版本与发布](docs/agent-workflows/version-release.md)          |
| 新增用户可感知的应用功能、设置项、交互或工作模式能力            | [新增应用功能](docs/agent-workflows/new-feature.md)             |
| 修复应用 bug，尤其是根因不明、跨模块或涉及运行时/数据流的大型排障   | [应用缺陷修复](docs/agent-workflows/app-bugfix.md)              |
| 只改文档、规则、注释、提示词或技能文档，不改变应用行为           | [仅修改文档](docs/agent-workflows/docs-only.md)                |
| 只微调图标、颜色、字号、间距、圆角、样式或界面文案，不改逻辑        | [小幅视觉与文字调整](docs/agent-workflows/small-visual-copy.md)    |
| 修改“玩转应用”首页、版本体验页、营销文案或配图              | [“玩转应用”页面](docs/agent-workflows/app-tour-page.md)         |
| 判断是否必须构建 HAP、排查构建失败，或首次在 worktree 构建  | [HAP 构建与验证](docs/agent-workflows/build-verification.md)   |
| 用户可见功能完成后同步 README、功能/使用/架构文档，或判断文档落点 | [文档同步](docs/agent-workflows/docs-sync.md)                 |
| 所有应用代码改动的通用底线：图标、性能与内存、上下文预算          | [应用开发底线](docs/agent-workflows/implementation-baseline.md) |

## 共享规则关系

- [任务生命周期](docs/agent-workflows/task-lifecycle.md) 是所有文件改动任务的公共主线，负责开工、实现、验证、交付和汇报。
- GitHub 协作、更新日志、版本发布、文档同步、HAP 构建和应用开发底线由多个场景共同引用；修改这些规则时只改共享文档。
- 场景文档补充该场景特有的步骤、边界和文档落点，不重复共享规则。若两处表述冲突，以更具体的场景文档为准，并同步修正共享文档或路由。
- 修改协作规则时，先更新最具体的规则文档，再检查是否需要调整本文件的路由；除非是全局优先级，否则不要把详细规则重新写回本文件。
- 沉淀新经验时只写触发条件、步骤方法、判定与卡点；细节进对应场景文档，本文件只加新路由或全局边界，不复述事故过程。
- 任务请求模板在 [docs/templates/task-request.md](docs/templates/task-request.md)；通用默认值与字段说明见 [任务生命周期](docs/agent-workflows/task-lifecycle.md)。

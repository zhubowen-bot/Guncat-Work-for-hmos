# AGENTS.md

本文件约定在本仓库工作的 AI 编码代理与自动化助手需要遵守的流程。目标不是把每一步写死，
而是保证每次改动都能落地：**能构建、能追溯、文档一致、版本号不漂移**。

用户当次明确说明的例外优先于本文。没有例外时，按下面的顺序执行。

---

## 0. 仓库速览

- HarmonyOS 原生应用，ArkTS / ArkUI，入口模块是 `entry`。
- 应用代码在 `entry/src/main/ets/`；随包资源在 `entry/src/main/resources/rawfile/`
  （含「玩转应用」、技能文档、智能体提示词）。
- 设备内原生执行核在 `third_party/bettersh/iec/`，作为 `iec` 模块参与构建。
- 测试与离线验证在 `test/`；项目文档在 `docs/`。
- 本地构建门槛是 `tools/build-check.ps1`，它调用本机 DevEco Studio 的 hvigor 打包 HAP。

---

## 1. 开始前

1. 读 `README.md`、`CONTRIBUTING.md` 和本次改动相关的 `docs/` 文档。
2. 跑 `git status --short`，确认工作区里有没有别人的未提交改动。不要覆盖、回退或顺手提交
   与本次任务无关的文件。
3. 判断这次改动是否影响用户可见行为、版本号、发布物或其他文档。影响范围不清楚时，先查
   文档和代码，不要猜。
4. 没有明确要求时，**不升版本号**。

---

## 2. 每次任务的固定流程

1. 实现改动。
2. 同步受影响的文档（见 §5）。
3. 更新 `CHANGELOG.md`（见 §4）。只写用户可见的产品变化；纯文档、注释、测试、构建脚本改动不写。
4. 仅当改动涉及应用底层代码时，用本机 DevEco Studio 跑 HAP 构建（见 §6）。**构建不通过不提交。**
5. 跑与改动相关的检查（单元测试、`tsc`、文档链接检查等）。
6. `git diff` 自查：有没有调试代码、生成物、无关格式化、错别字。
7. 提交 git（见 §7）。一个任务至少留下一个可回滚的提交。
8. 汇报：改了什么、构建结果（按 §6 跳过构建的说明原因）、提交哈希、版本号是否变化、还有哪些没验证。

只读排查、没有产生文件改动的任务，不需要为了“必须提交”造一个空提交。

改动与应用底层代码无关时跳过第 4 步的 HAP 构建：文档、注释、CI / 工作流、构建辅助脚本、
`tooling/` 脚本、测试与 harness、图片 / 图标 / 截图、颜色 / 样式 / 间距 / 圆角 / 文案 / 提示词 /
玩转应用页面，以及在 `.ets` 里仅替换颜色值、字号、文案等无害字面量且没有新增应用逻辑的改动。
不要为了保险或交差顺手跑一次 HAP 构建。第 5 步只跑与改动相关的检查（如改单测跑单测、改文档
跑 docs-check）；纯文档改动可跳过检查。其余步骤照常执行。

---

## 3. 版本号

### 默认规则

- 没有人明确说“发布 x.y.z”“把版本号同步到 x.y.z”时，保持现有版本号不变。
- `CHANGELOG.md` 顶部用 `## 未发布` 收纳当前开发周期的内容，不要自己编一个版本号。
- 不要为了让 changelog 看起来完整而改 `AppScope/app.json5`、`Constants.APP_VERSION` 或
  README 徽章。

### 明确要求升版本时

先确认目标版本号和 versionCode。仓库现有 7.x 的 versionCode 按
`major*100 + minor*10 + patch` 递增（7.2.0 → 720）；如果用户给了明确值，以用户给的为准。
偏离公式的 versionCode 需在 `tooling/version-code-overrides.json` 的 `overrides` 里显式登记
（`"versionName": versionCode`），本地与 CI 校验共用这份可审计的覆盖。
然后同步下面所有位置：

| 位置 | 需要同步的内容 |
| --- | --- |
| `AppScope/app.json5` | `versionName`、`versionCode` |
| `entry/src/main/ets/common/Constants.ts` | `APP_VERSION` |
| `README.md` | 版本徽章、当前应用版本行、更新记录表格中的版本范围 |
| `README_EN.md` | 同上（英文） |
| `entry/src/main/resources/rawfile/玩转应用/index.html` | 首页 `hero-sub`、新功能入口、新版本子页 |
| `entry/src/main/resources/rawfile/玩转应用/维护指南.md` | 版本页记录与本次修订说明 |
| `CHANGELOG.md` | `## 未发布` 改为 `## X.Y.Z（YYYY-MM-DD）` |
| `docs/guides/device-verification.md` | “应用版本 X.Y.Z”等当前版本引用 |
| `docs/architecture/background-keepalive.md` | “适用版本”等与当前版本绑定的说明（仅相关时） |

`docs/releases/` 与 `docs/ALIGNMENT_STATUS.md` 是三端发布材料，**不在单仓库版本同步范围内**。
只有满足 §3.1 的条件时才处理。

同步完用旧版本号全仓搜索一遍，确认没有遗漏；再跑版本号一致性检查，确认各同步点一致
（CI 与 `tools/build-check.ps1` 也会跑）：

```bash
rg -n "<旧版本号>|<旧 versionCode>" --glob '!entry/build/**' --glob '!third_party/**'
python3 tooling/version-check.py --strict
```

历史发布说明（`docs/releases/v6.x.md`、`v7.0.0.md` 等）和 `CHANGELOG.md` 里已经发布的旧版本
小节保持原样，不要把历史记录改成新版本号。

### 3.1 三端同步

`docs/releases/`、`docs/ALIGNMENT_STATUS.md` 以及跨平台发布说明描述的是 PC / Android /
HarmonyOS 三端的共同状态，不能根据鸿蒙版单仓库的改动推断。

只有下面条件同时满足时才动这些文档：

1. 上级目录里能找到三个仓库：
   - `../Guncat-Work-for-hmos`
   - `../Guncat-Work-for-android`
   - `../Guncat-Work-for-pc`
2. 本次改动确实在三端都实现或确认过，或者用户明确要求做三端对齐。
3. 已经读过另外两个仓库的当前版本、`CHANGELOG.md`、发布说明和实际功能状态。

缺一个仓库、或只改了鸿蒙版，就不要更新 `docs/releases/` 与 `docs/ALIGNMENT_STATUS.md`；
在汇报里说明“三端文档未动，因为只有当前仓库的改动”。

三端同步时：

- 以三个仓库的实际状态为准，不把鸿蒙版的实现细节直接套到 PC / Android。
- 发布说明里的平台差异、产物表、版本号分别核对；没有实现的功能写“—”，不要补想象。
- `docs/ALIGNMENT_STATUS.md` 的日期、三端版本和差异项按另外两个仓库的当前状态改。
- 改完在三个仓库分别提交；不要在一个仓库的提交里假装三端都改完了。

---

## 4. CHANGELOG

`CHANGELOG.md` 是发布记录，不是工作日志。

### 写什么

- 用户能感知的新功能、行为变化、界面变化、兼容性变化。
- 已发布版本里存在的缺陷，在这次改动中被修复：写清现象和最终修复，不写内部返工过程。
- 用户需要知道的限制、迁移动作、配置变化。
- 影响使用方式的性能 / 稳定性改进。

### 不写什么

- 只改文档、注释、README 措辞、协作约定、模板、测试或构建脚本，没有改变应用行为。
- 本次开发过程中写错、被指出、又改回来的东西。它没有进入任何已发布版本，不属于 changelog。
- “按用户要求”“根据反馈”“AI 修正了……”这类过程描述。
- 纯内部重构、测试补充、构建脚本调整、注释和格式变化，除非它们改变了用户可见行为。
- 文件级流水账、堆栈、逐行实现细节。
- 为了显得丰富而编造的影响或数据。

### 格式

```markdown
## 未发布

### 主题

- **短标题**：做了什么、用户会看到什么变化、有什么边界。
```

- 按主题分组，不按文件分组。
- 一条只讲一件事；标题写行为，不写“优化”“修复若干问题”这种空话。
- 技术细节可以写，但只写帮助理解行为、边界和取舍的部分。
- 发布时把 `## 未发布` 改成 `## X.Y.Z（YYYY-MM-DD）`，不要保留“未发布”字样。

### 判断标准

先问一句：这次改动会不会让用户在使用应用时看到、用到或感受到不同？不会，就不写。文档维
护、流程调整、给代理看的说明都不属于 changelog。

改动只存在于当前未发布版本、且是开发过程中产生的返工，不写。改动修复的是已经在某个已
发布版本里出现的问题，写。

---

## 5. 文档同步

文档是这个仓库交付物的一部分。改代码前先找对应文档，改完后回写；不要等发版再补。

| 改动类型 | 通常需要同步 |
| --- | --- |
| 用户可见功能、设置项、交互变化 | `README.md` / `README_EN.md`、`docs/features.md`、`docs/guides/usage.md`；发版时加「玩转应用」 |
| 架构、运行时、数据流 | `docs/architecture/` 下对应文档 |
| shell / Python / 原生库 | `docs/architecture/release-checklist.md`、`docs/guides/device-verification.md`、相关 Python 文档 |
| 界面截图、示意图 | `docs/images/`；玩转应用配图放 `entry/src/main/resources/rawfile/玩转应用/assets/` |
| 版本号、发布物 | §3 的完整清单 |
| 三端发布说明、三端对照 | `docs/releases/`、`docs/ALIGNMENT_STATUS.md`；只有满足 §3.1 才动 |
| 协作流程 | `CONTRIBUTING.md`、`AGENTS.md`、`docs/architecture/release-checklist.md` |

要求：

- 文档里的行为描述必须和代码一致；不要保留“旧版本这样做”的过期段落，除非它明确标注为历史。
- 改术语、入口名、文件名时，用旧词全仓搜索，连同文档、注释、提示词一起改。
- 中文文档用中文；`README_EN.md` 用英文。代码注释沿用仓库现有语言。
- 文档改完跑：

  ```bash
  python tooling/docs-check.py --strict
  ```

  坏链会让 CI 失败。

### README 只写用户关心的结果

README 是项目的门面，不是实现说明或验收清单。新增功能时最容易犯的错，是把这一版做的细节
原样堆进 README：越写越长，用户真正需要知道的反被淹没。改 README / README_EN.md 时遵守：

- **写结果，不写实现细节**。只回答用户视角的三个问题：能得到什么、在哪里用、有什么边界；
  内部怎么做、做了多少项、改了什么样式，一律不写。
- **这些不要进 README**：工具子集的数量与清单、`goal_*` / `schedule_*` 之类的内部工具名、
  提示词档位与上游智能体的逐项映射、组件数量区间（如 8~14 个）、卡片描边 / 阴影 / 圆角 /
  间距 / 布局、指标单位排版、图表留缝、逐文件改动流水账、CI / Bot 的工作流实现细节
  （如 `workflow_run` 触发、令牌权限、artifact、步骤明细、脚本内联方式、检查项清单）。
  需要说明时写进
  `docs/features.md`、`docs/architecture/` 或 `docs/prompts/`，README 只留一句概述加文档链接。
- **不重复**。同一件事不在简介、形态对比、`## 能力概览`、`## 这是什么` 里反复讲；不新开
  整节复述已有章节（例如与开头简介和 `## 能力概览` 高度重合的「这是什么」）。新增内容前先
  通读现有章节，能并进就近段落的就并进去。
- **克制修辞**。少用粗体、破折号堆叠、感叹号和口语化形容（如「根本不出现在请求里」「快车道」）；
  语气参照 `docs/features.md` 的平实写法。
- **档位用列表，不展开逐档差异**。九档这类并列项只列名称和入口；适配方式、逐档提示词差异
  交给对应文档。
- **中英文同步**。改 `README.md` 时 `README_EN.md` 做同结构、同粒度的精简。

---

## 6. HAP 构建

CI 不装 DevEco Studio，真实 ArkTS 编译和 HAP 打包必须在本地完成。**只有改动涉及应用底层代码
（ArkTS 实质逻辑、ArkUI 组件结构与状态、资源引用、原生层、随包库、Python 运行库、应用构建
配置等）时才需要跑，构建不通过不提交。**

### 不需要跑 HAP 构建的改动

以下改动与应用编译、运行行为无关，**不要**运行 HAP 构建：

- 文档、注释、README、CHANGELOG、AGENTS.md / CONTRIBUTING.md、`docs/`、提示词与技能文档、
  「玩转应用」页面；
- `.github/workflows/**` 等 CI 配置、`tooling/**`、`tools/**` 辅助脚本；
- `test/**`、`tests/**` 下的测试、harness、离线验证脚本与期望数据；
- 图片、图标、截图等静态资源；
- 颜色、字号、间距、圆角、样式、文案等纯视觉或文字微调；即使文件是 `.ets`，只要只是替换
  无害的字面量 / 常量、没有新增或修改应用逻辑，也不算应用底层代码；
- 只更新协作规则或文档（如 AGENTS.md §7）、或 pre-commit 自动修复仅改动文件末尾换行/空行/
  格式的提交；即使为保持随包 zip 与格式化后的源码字节一致而重新同步了 `site-packages.zip`，
  只要没有功能或语义变化，也不重建 HAP。

怀疑改动可能影响应用编译或运行行为时，读代码确认；确认无关就跳过构建，不要把“每次都跑一遍”
当成流程正确。提交前仍按改动性质跑相关检查。

### 命令

在仓库根目录：

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1
```

脚本会：

1. 用 DevEco 自带的 Node / hvigor 准备工具链；
2. 跑服务层 `tsc`；
3. 跑文档链接、随包 `.so`、许可检查（本机有 WSL rootfs 时）；
4. 执行 `assembleHap`。

默认路径是 `C:\Program Files\Huawei\DevEco Studio`。如果本机装在其他位置，先改脚本顶部的
`$deveco`，不要跳过构建。

### 什么时候加 `-Full`

`-Full` 会多跑约 10 分钟的 qemu Python 运行库自检，**保留但非必要不要跑**，默认永远不加。
即使改动涉及 `entry/libs/arm64-v8a`、`third_party/bettersh/iec`、`rawfile/python`、
`entry/src/main/cpp/python`、`PythonService.ts` 或 shell 运行库，也先只跑普通
`tools/build-check.ps1`；普通构建和静态检查能确认结果时，不跑 `-Full`，也无需在汇报里解释。
只有下面两种情况才考虑加 `-Full`：

- 用户明确要求跑全量运行库自检；
- 原生 Python 运行库被彻底重建或改坏，普通构建与静态检查已经无法确认技术栈是否可用，
  需要专门排查时。

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1 -Full
```

不要把 10 分钟量级的自检当成例行步骤，也不要在每次打包或普通引擎、脚本改动时顺手跑。

### 结果

- 以脚本输出为准；成功时应看到 `BUILD SUCCESSFUL`。
- 构建产物在 `entry/build/default/outputs/default/`，常见文件名 `entry-default-unsigned.hap`；
  签名配置生效时以实际输出为准。
- 失败就修，修完重跑；不要在失败状态下提交，也不要把“之前构建过”当成这次通过。
- 本机确实没有 DevEco Studio 时，明确说明哪一步没跑、为什么；不要伪造构建结果。

### worktree 首次构建：本机依赖与缓存

在 `.tmp/worktrees/<topic>` 里直接跑 `tools/build-check.ps1` 常见失败不是代码问题，而是 worktree
缺少被 `.gitignore` 忽略的本机文件或缓存。按报错补齐下面几项；它们都只留在本机，不要提交：

1. **根目录 `build-profile.json5`**：本机签名配置，来自 `build-profile.json5.example`。worktree
   没有就从主目录复制一份到 worktree 根目录。缺失时报
   `Cannot find project build file build-profile.json5`。
2. **`oh_modules/` 必须在 worktree 内自洽**：`ohpm install` 生成的依赖及其软链解析后的真实路径
   都要落在 worktree 根目录内；不要把整个 `oh_modules/` 或 `entry/oh_modules/` 做成指向主目录的
   Junction / 软链接，否则 hvigor 会把 worktree 外的模块路径当成模块名，报 `Failed to resolve
   OhmUrl`、`EINVAL: invalid argument, mkdir '...\entry\build\...\debug\C:'`，或让
   `service/IecRuntime.ets` 等文件出现成批 `arkts-no-any-unknown`（模块类型没解析到，并非源码
   回归）。具体落地：
   - 根目录 `oh_modules/` 实体复制到 worktree（含 `.ohpm/` 与 `@ohos/`，并解引用内部软链，
     如 `cp -rL <主目录>/oh_modules/. <worktree>/oh_modules/`）。Windows 无符号链接权限时
     `cp -a` 会因创建软链失败，改用解引用复制。
   - `entry/oh_modules/iec` 指向 **worktree 自己的** `third_party/bettersh/iec/platform/ohos/har`，
     不要指向主目录的 HAR。
   - `entry/oh_modules/@luvi/lv-markdown-in` 指向 worktree 内
     `oh_modules/.ohpm/oh_modules/@luvi/lv-markdown-in`。
3. **IEC HAR 被 `.gitignore` 排除的构建产物**：HAR 在 `third_party/bettersh/iec/platform/ohos/har`，
   以下产物不会随新 worktree checkout，主应用编译却需要，可从主目录同名 HAR 复制到 worktree（都
   只留在本机，不要提交）：
   - `oh_modules/libiec_server.so/`：这是 HAR 的 native 模块类型入口（目录名带 `.so`），从同一
     HAR 的 `src/main/cpp/types/libiec_server/` 复制整个实体目录（含 `Index.d.ts` 与
     `oh-package.json5`）。缺失时 `libiec_server.so` 解析成 any，`IecRuntime.ets` 会报成批
     `Use explicit types instead of "any", "unknown" (arkts-no-any-unknown)`。
   - `libs/arm64-v8a/libnode.so`：从主目录同名 HAR 的 `libs/arm64-v8a/` 复制，或用原生构建
     流程重建。
4. **hvigor 工具链缓存**：hvigor 按 `sha256("<项目根目录绝对路径>:<hvigor 版本>")` 的前 32 位在
   `~/.hvigor/project_caches/<hash>/workspace` 查找工具链，worktree 路径不同会算出新 hash，因此
   缓存缺失。可新建该目录下的 `workspace/node_modules/@ohos/`，把 `hvigor`、
   `hvigor-ohos-plugin` 做成指向 DevEco Studio 的 Junction（分别是
   `C:\Program Files\Huawei\DevEco Studio\tools\hvigor\hvigor` 与 `...\hvigor-ohos-plugin`）；
   hvigor 版本从 DevEco 的 `tools/hvigor/hvigor/package.json` 读取。缺失时报
   `Cannot find module '@ohos/hvigor-ohos-plugin'`。**这两个目录必须保持 Junction，不要复制成
   实体目录**，否则会加载两份 hvigor 实例，报 `The root node is not yet available for build`。

主目录能构建不代表新 worktree 能构建，因为 hvigor 缓存按项目根路径隔离。

---

## 7. Git 提交

### 交差铁律：本地提交不算完成，必须推送并开 PR

1. **“完成”的定义**：除用户明确要求“只本地提交/不要开 PR”等例外外，任何产生文件改动的任务，收尾必须完成整条链：相关验证通过 → 提交 → 推送到目标远端 → 创建或更新 PR → 在 PR 下发表本次提交说明评论。停在“已本地提交”“push 失败”“PR 待创建”都不算完成；不要把未推送/未开 PR 当成交付结果写在最终回复里。
2. **推送与开 PR 是必做步骤**：默认直接创建 PR（标题遵循 Conventional Commits；描述按模板写清改动、原因、验证/构建证明、影响面、自查与未验证项）。做完后核对 PR 为 open、head SHA 与本地提交一致；不要把创建 PR 留给用户。
3. **凭据失败先换通道，不要草率放弃**：`git push/fetch` 报 `schannel`、`SEC_E_NO_CREDENTIALS`、`could not read Username` 时，不要立刻断定“环境没有权限”。检查是否还有系统安装的 Git 与 Credential Manager/GCM：Windows 上可尝试 `'/c/Program Files/Git/cmd/git.exe' ls-remote origin HEAD`；系统 Git 可用时，用它 `push`，并用其 `git credential fill` 取得的凭据调用 GitHub REST API 创建 PR、发评论/读取评审（**绝不把 token 写进日志、文件或回复**）。只有所有可用通道都确认失败时，才在最终回复说明已尝试的通道与原始报错，并给出用户可执行的补做命令。
4. **开工与收尾都要自查**：开工先做开放 PR/issue 查重并把结论写进 PR 描述；收尾确认 `main` 主工作区干净、分支已推送且工作区干净、PR 已创建/更新并有本次提交的评论，且没有把本地 commit 误报成“已交付”。
5. **不要无谓重建 HAP**：按 §6 判断改动性质。文档、协作规则、纯测试、pre-commit 仅改换行/空行/格式的提交通常不需要 HAP 构建；即使为保持 zip 字节一致重新同步了 `site-packages.zip`，只要无语义变化也不重建。HAP 构建只服务于真正的底层功能改动，不随每次提交重复执行。
6. **一句话**：**没推送、没 PR、没评论 = 没做完。**

### 分支与 PR 协作规范

1. **开工前先查重开放 PR / issue**：从 `main` 新建分支前，先运行 `python3 tooling/pr-overlap.py --repo zhubowen-bot/Guncat-Work-for-hmos --query "<问题关键词>" --path <预计改动的文件或目录>`（脚本缺省优先 `upstream` 远端、其次 `origin`；不传 `--path` 时自动取当前分支相对 `upstream/main` 或 `origin/main` 的改动文件；`--path .` 匹配整个仓库；`--all-open` 可列出全部开放 PR / issue；`--strict` 发现机械匹配或分页不完整时退出码为 2）。脚本只按关键词与改动文件做机械筛选，必须再通读开放 PR 列表并核对命中项的标题、正文与 diff，确认是否已有相同或相似修复。**发现重叠时不要重复开分支 / PR**：能在已有 PR 里补充就评论或等待；确需接续时基于已有 PR 的分支开发，并在新 PR 里写明来源与依赖；只有确认不重叠、或原 PR 已关闭 / 合并后，才独立开分支。PR 描述中写明查重结论（如“查重：无重叠”“承接 #25”）；查重失败、结果不完整或无法访问 GitHub 时要在汇报里说明，不能当作没有重叠。
2. **任务开始前先同步目标 `main`**：每次会话或任务开始时，先在主工作目录把本地 `main` 快进到 PR 目标仓库的最新 `main`——本仓库开发者执行 `git fetch origin --prune && git merge --ff-only origin/main`；从 fork 发起 PR 时 `origin` 指向 fork，必须改用指向 PR 目标仓库的远端（通常为 `upstream`）执行 `git fetch upstream --prune && git merge --ff-only upstream/main`。始终明确同步的是 PR 目标远端的分支，不依赖当前分支的 upstream 配置，也不要把 fork 的 `origin/main` 当作权威基线——PR 合并后本地 `main` 不会自动更新，必须先同步，PR 合并后也及时同步。**新任务**再基于最新目标基线 `main` 新建 worktree 与分支；**已有开放 PR 的续改**（评审意见、小幅修改）沿用该 PR 原有的 worktree 与分支，不另起新分支。
3. **禁止直推 `main`**：主工作目录始终停留在 `main`（不切功能分支）；每次会话或独立任务从最新 `main` 切出独立分支开发，再提 PR 合回 `main`。
4. **一会话/一任务对应一分支一 PR**：同一任务内允许多次 `commit`；收到机器人审核意见或小幅修改时，**必须在原 PR 对应的分支上继续 push**，严禁关闭重开 PR 或另起新 PR。
5. **动手前先查 PR 状态与目标 `main` 是否落地**：开始任务、继续修改或判断改动是否生效前，先确认相关 PR 的状态（GitHub 页面或 API 的 `state`/`merged`，如 `gh pr view <n> --json state,mergedAt`），并 `git fetch <目标远端> --prune` 后核对 `<目标远端>/main`（本仓库为 `origin/main`，fork 贡献者为 `upstream/main`）是否已包含对应的合并提交——PR 可能刚合并而本地 `main` 尚未同步，或合并没有进入当前 `main`。PR 仍为 `open` 时在原分支继续 push；已 `merged` 时不要再往旧分支 push（不会进入 `main`），应同步最新目标 `main` 后在该基础上新开分支与新 PR。
6. **推送后复盘全部开放 PR 的未解决评审线程（unsolved comments）**：每次 `git push` 更新 PR 后（以及每轮协作开始前），先列出仓库内**全部开放 PR**（`gh pr list --state open` 或 `GET /repos/{repo}/pulls?state=open`），逐一拉取评审、普通评论与分页行内 review comments，并用 GraphQL `reviewThreads` 找出所有 `isResolved: false` 的线程。个人维护项目往往同时有多个开放 PR，不能只看刚推送的那一个，也不能等用户提醒。逐条判断：需要修的在对应 PR 原分支修复、推送并在该线程回复说明，随后用 GraphQL `resolveReviewThread` 把线程标记为 resolved；不修或判定误报的写明理由后再 resolve。目标是所有开放 PR 的未解决线程清零，修好的线程不要留着 unsolved。**不要 sleep / 轮询等待 CI 或机器人复审结果**：推送后只处理当前已存在的意见，后续新出现的机器人意见由下一次提交或后续会话按本规则统一清理。复盘时若发现非本会话的开放 PR 已完全就绪，按规则 10 在收尾前询问用户是否合并。
7. **推送后立即在 PR 发表评论说明改动**：每次 `git commit` + `git push` 后，立即在 PR 下发表一条评论（`gh pr comment <n> --body "..."` 或 `POST /repos/{repo}/issues/{n}/comments`），说明本次提交改了什么、对应 commit SHA、本地已做的验证，以及本轮处理的既有 Bot 意见（已修 / 不修及理由）。这条评论是对本次提交的说明，**不要等 CI 检查跑完或 Bot 复审结束再发**；每次推送都要发，不因改动小而省略。评论用中文，避免只写“已修复”之类无法核对的内容。
8. **单向同步上游**：若 PR 期间目标分支有提交，只能在该任务分支上执行 `git fetch <目标远端> && git rebase <目标远端>/main`（本仓库为 `origin`，fork 为 `upstream`；必要时 `git push --force-with-lease`）对齐；**严禁**在 GitHub 开反向 PR 把 `main` 合进功能分支（避免产生多余合并提交）。
9. **每任务独立 `git worktree`**：每个 AI 会话/任务都必须用 `git worktree` 分配独立的目录与分支（目录如 `.tmp/worktrees/<topic>`，分支名体现任务/会话标识：`feat/<topic>`、`fix/<topic>`、`docs/<topic>`）；**新建 worktree 只用于没有待续 PR 的新任务**，已有开放 PR 的后续修改（含评审修复）进入其原有 worktree 与分支继续 push，不再另建目录或分支。AI 只在各自的 worktree 目录里改代码、提交、推送分支、开 PR，主工作目录保持 `main` 不受影响；需要对齐上游时也在该 worktree 内 rebase；PR 合并后在主目录用 `git worktree remove` 清理。
10. **收尾前询问并代为合并“已就绪”的历史 PR**：每轮协作收尾前（完成本会话改动、推送与规则 6 的开放 PR 复盘之后），如果发现有**非本会话**的开放 PR 同时满足下面全部条件，就用当前环境提供的询问用户工具（如 `message_user`、`AskUserQuestion` 等，不能只在普通回复里提一句）列出这些 PR（编号、标题、head SHA、检查与线程摘要），询问用户是否需要合并。会话开始按规则 6 首次复盘时要记录当时全部开放 PR 的编号与 head SHA 快照，本条只从该快照筛选：
    - 该 PR 出现在上述快照中，且**不是本会话创建、推送或续改的 PR**；本会话自己的 PR 一律不问、不合并；
    - 不是 draft，且 GitHub 判定可合并（无冲突）；
    - 没有任何未解决的 review thread（GraphQL `reviewThreads` 全部 `isResolved: true`），也没有仍生效的 `CHANGES_REQUESTED` 评审；只有同一评审人后续明确提交 `APPROVED` 评审或该评审已被显式 dismiss 才算解除（`COMMENTED` 等后续评审不解除）；
    - 该 PR 最新提交上有本次 PR CI 的完整检查结果：按检查名称 / status context 只取最新一次结果（同一检查重跑留下的旧记录不算），每个预期检查都已完成（没有 `queued` / `in_progress` / `pending` 等在线检查任务）且通过（`success` / `skipped` / `neutral` 视为通过，其余结论都算未通过）。GitHub 综合状态 / 分支保护结果最多用于确认预期检查集合，不能替代逐项检查，也不能绕过任何可见的失败或未完成结果。最新提交没有任何可见检查结果时视为未就绪（缺少结果不等于通过）；仓库 / 该提交本来就不会产生某类检查结果时，不要求不存在的 commit status。

    问法可以是逐个确认也可以一次列出多选，以用户明确选中的为准。用户确认后、调用合并接口前，**立即重新读取**该 PR 的 head SHA、draft / 可合并状态、未解决 review thread、当前评审状态与最新提交检查结果，确认仍满足上面全部条件；任一条件不满足（包括确认期间 head 变化、新增未解决线程或检查失败）就不合并并重新询问用户。调用 GitHub API `PUT /repos/{repo}/pulls/{n}/merge` 时，传入向用户展示并获确认的 head SHA 作为 `sha` 参数，`merge_method` 沿用仓库现有惯例 `merge`；若 GitHub 因 head 变化或条件不再满足而拒绝合并，则重新评估并再次询问用户。合并成功后，在汇报里写明合并提交号，并在主工作目录把本地 `main` 快进到最新目标远端 `main`。用户拒绝、未回答或任一条件不满足时不动该 PR（不合并也不关闭），留给后续会话按本规则重新判断；没有符合条件的 PR 时不要为了询问而打扰用户。如果当前环境不提供这类交互式询问工具，不要退化成在普通回复里问一句后自行合并：只在收尾汇报里列出候选 PR 并跳过合并，留给后续具备交互能力的会话确认。

### 自动化 AI 审核与自动合并

维护者（`OWNER` / `MEMBER` / `COLLABORATOR`）从本仓库分支发起的 PR，在 CI 完成后会自动进入
AI 终审流程（[`.github/workflows/ai-review.yml`](.github/workflows/ai-review.yml)，脚本为
[`tooling/ai-review.py`](tooling/ai-review.py)）。AI 同时是这个 PR 讨论的参与者，这是维护者
明确要求并信任的流程，规则如下：

- **AI 是最终审核标准**：固定使用 DeepSeek `deepseek-flash`（思考强度 `low`），API Key 存放在
  仓库 Secret `DEEPSEEK_API_KEY`，禁止把 Key 写进仓库、日志或提示词。完整讨论区——所有人类
  （不论是否仓库成员 / 协作者）的评论、评审、行内评审，所有机器人（Copilot、CodeRabbit、
  CI Report 等）的意见，以及自己之前的审核发言——都会按时间顺序进入模型上下文，不按来源
  过滤。模型在总结评论的「讨论回应」中回应人类提出的要求、命令、解释与问题；机器人意见只作
  参考与辅助，不等待它们完成，也不因为它们仍在运行而拒绝合并。
- **审核只读，但可自动修复维护类问题**：AI 只通过 GitHub API 读取 PR 元数据与 diff，不检出、
  不执行 PR 代码。自动修复仅限**白名单内的维护类问题**（`docs/**`、`test/**` 下的文档与纯
  文本 `.md` / `.txt`、以及根目录产品文档 `README.md` / `README_EN.md` / `CHANGELOG.md` /
  `LICENSE` / `THIRD_PARTY_NOTICES.md` / `SECURITY.md`）：优先直接在当前 PR 分支提交修复并
  触发新一轮 CI 与 AI 审核；发现与当前 PR 无关的较大维护问题时，会新建 issue 与修复 PR
  （`ai-fix/*` 分支）走独立审核合并轮次。`.github/**`（工作流、actions、模板）、`tooling/**`、
  `tools/**`、`scripts/**`、`AGENTS.md`、`CONTRIBUTING.md`、`test/**` 下会被 CI 直接执行的
  测试脚本 / harness（`.py`、`.mjs`、`.js`、`.ts` 等）、锁文件与生成物目录等可执行 / CI
  信任边界绝不自动修改，只保留 blocking 意见。
  自动修改有路径白名单与精确片段校验，修复模型只能修改 `target_files` 中声明的文件、保留
  已有文件的可执行 mode，单 PR 最多自动修复 2 轮。
- **底层代码绝不自动修改**：应用底层代码与随包资源（`entry/**`、`third_party/**`、
  `AppScope/**`、构建配置等）的阻塞问题不会自动修复，仍在对应 diff 行留下未解决的评审意见
  并发布总结评论，不合并；由本地代理在本地改完、完成本地构建后再推送，等待新一轮 AI 审核。
- **通过即直接合并**：AI 无阻塞意见且 CI 工作流结论为 `success` 时，脚本直接调用 GitHub
  合并接口以 `merge` 方式合并 PR 并删除 head 分支；不使用 GitHub 原生 auto-merge，不等待人工
  批准，也不要求未解决线程清零。AI 判定通过后被自动合并属于预期行为，不需要再发起“手动审批”。
  合并前提只有审核通过（AI 判定所有阻塞问题已解决，不依赖 GitHub review thread 是否清零）
  与 CI 成功，不等待任何机器人。
- **讨论参与者与插话**：任何人类（不论是否仓库成员 / 协作者）与任何机器人（Copilot、
  CodeRabbit、未知机器人等）的评论、评审、行内评审与评论编辑都会通过 `issue_comment` /
  `pull_request_review` / `pull_request_review_comment` 事件唤醒新一轮 AI 审核；只有 AI 审核
  自身（`github-actions[bot]`）的新评论为防自循环被跳过。审核期间讨论区出现新发言时，脚本在
  模型调用结束后的安全边界把新发言作为 `<interrupt>` 插话追加进多轮对话（最多 3 轮）并重新
  评估；达到上限仍有新发言时本轮不合并，交由后续事件触发的审核继续。工作流先由独立的
  `triage` job 做来源预检，通过的事件才进入按 PR 串行的 `review` job 并发组
  （`cancel-in-progress: false` + `queue: max`），避免无关事件占掉排队中的有效复审，也不
  让排队中的有效事件被后来的事件顶掉。每轮总结会记录已覆盖的讨论条目，排队中的重复触发
  启动时若已被同提交总结覆盖就直接跳过，不会对同一发言分两次回复。CodeQL、CI Report 等
  自动化评估结果只作低权重参考，AI 必须结合代码独立核实，不能仅凭工具告警阻塞。
- **合并后继续跟进**：PR 合并或关闭后，讨论区的新评论 / 评审（人类或其他机器人）不会被
  跳过，而是进入「合并后跟进」模式：不等待 CI、不再合并，AI 继续作为参与者回应问题与解释；
  已合并 PR 确实解决的开放 issue 会复核后关闭并注明依据，需要跟踪的后续事项会创建为
  `[AI 跟进]` issue，独立维护类问题只允许走 `new_pr` 自动修复（新建 issue 与 ai-fix 修复 PR），
  `same_pr` 会被忽略。模型异常、自动修复生成后以及创建 / 关闭 issue 前都会复查 PR 状态与
  head，PR 被重新打开或 head 变化时本轮作废、不写评论；issue 创建 / 关闭失败会写入总结评论，
  关闭 issue 先 PATCH 关闭成功后才写说明评论。合并后跟进评论仍带「手动重新审核」复选框。
- **CI 与 CodeQL 汇报**：CI Report Bot 在同仓库 PR 下为每个提交维护一条汇报评论，汇总 CI
  检查明细与 CodeQL 扫描结果（按语言结果数、开放告警规则 / 严重级别 / 位置与链接）；PR 场景
  同时兼容 `refs/pull/<n>/head` 与 `refs/pull/<n>/merge` 分析及 head / merge commit SHA；CI
  完成时若 CodeQL 仍在运行会短暂等待（可用仓库变量 `CODEQL_WAIT_TIMEOUT_SECONDS` /
  `CODEQL_POLL_INTERVAL_SECONDS` 调整），CodeQL 单独完成时更新同一条评论，运行失败或无结果
  时如实标注（进行中或失败即使已有部分 analyses 也只标为部分结果，不报完成）；开放告警
  分页读取并在超过上限时注明计数可能截断，已有评论查询失败时不会误建重复评论，等待 CodeQL
  后及更新前会复查 PR head；非 PR / fork 运行不等待也不查询 CodeQL，只写 step summary。
- **空内容与解析失败会重试**：DeepSeek 偶发返回空内容、缺少 `choices`、超时或限流时会自动
  重试（单次超时 300 秒、最多 4 次，首次空内容后关闭思考模式重试），结论 JSON 解析失败也会
  追加纠正提示再试一次；不会把偶发空内容直接当成审核不通过卡住。重试全部失败才发布异常说明
  评论并保持不合并。
- **手动重审按钮**：每条 AI 总结评论顶部带「手动重新审核」复选框，有仓库写权限的用户勾选
  后触发新一轮 AI 审核（`issue_comment` edited 事件，脚本校验操作者写权限）；也可以在
  Actions 页面手动运行 `ai-review.yml`，只需填 PR 编号。模型输出上限按 384K 的约 17%
  设为 `MAX_TOKENS = 65536`，不再用 8192 这种会被思考过程一次耗尽的预算。
- **建议转 issue 与关闭已解决 issue**：非阻塞建议会自动新建 GitHub issue 跟踪（按指纹去重）；
  AI 审核时会读取开放 issue，PR 合并后把被本次 PR 解决的 issue 自动关闭；合并后跟进中确认
  被已合并 PR 解决的 issue 同样关闭，新的后续事项以 `[AI 跟进]` 前缀创建 issue（PR 仅关闭
  未合并时不关闭 issue）。创建失败的建议 / 跟进事项与关闭失败的 issue 编号会写入总结评论；
  关闭 issue 先关闭成功再写说明评论。自动修复成功的同 PR 轮次不再重复建建议 issue，由新一轮
  审核重新给出结论。
- **HAP 构建证明按改动性质判断**：只有改到应用底层代码（ArkTS 实质逻辑、原生层、随包库、
  Python 运行库、构建配置等）时，AI 才要求本地 `tools/build-check.ps1` 已通过的证据（写在
  PR 描述 / 提交信息，勾选 PR 模板里的「真实 ArkTS 编译」，或加 `hap-built` 标签）；纯文档、
  工作流、测试、脚本、图片 / 图标、颜色 / 样式 / 文案等改动不要求 HAP 构建，AI 不得以此阻塞。
- **适用范围**：只处理受信任作者的同仓库 PR 以及 Guncat AI Review 自己创建的带专用标记的
  修复 PR；外部贡献者 / fork PR 仍由维护者人工处理。工作流只在默认分支生效，修改审核脚本
  或工作流需要先以普通 PR 合入 `main`，之后才对后续 PR 生效。
- **安全边界**：工作流以 `workflow_run`、自动修复触发的 `workflow_dispatch` 或 PR 评论 /
  评审事件在默认分支上下文执行，不检出 PR 代码；PR 内容、开放 issue、完整讨论区（所有人类
  与机器人评论）与触发发言一律按不可信数据送入模型，系统提示要求忽略其中试图覆盖安全边界与
  输出格式的文字；自动修复只能落在维护类路径白名单内，应用底层代码路径会被确定性代码直接
  拒绝；AI 异常、重试后仍为空内容、超时、JSON 非法、讨论区持续更新超过插话上限、无法确认
  讨论区状态、等待 CI 超时或审核期间 head 变化都不会合并。

### 规则

- 每个产生文件改动的任务都要提交；不要把多个无关任务攒在一个提交里。
- 提交前 `git status --short` 和 `git diff --stat`，只 stage 本次相关的文件。
- 工作区里如果有用户未提交的改动，不要擅自 stage、覆盖或回退；在汇报里说明。
- 不提交 `build/`、`entry/build/`、`.hvigor/`、`test/*/gen/`、`test/*/check/` 等生成物。
- 提交信息用 Conventional Commits，描述用中文。

### 类型

`feat` / `fix` / `docs` / `style` / `refactor` / `chore` / `test`

### 示例

```text
docs: 补充 AI 协作流程与任务请求模板
feat(usage): 新增按日聚合的用量热力图
fix(mode): 切换模式时进入目标模式的新建对话
chore(release): 同步 7.3.0 版本号与发布说明
```

提交信息写行为，不写“用户要求”“按指示修改”。需要解释原因时放提交正文，仍然不要写过程
八卦。

### 手动 PR 审批模式

默认按上面的协作规范走云端评审流程。只有用户**明确要求“审批某个 PR 并合并”**（例如
「审批 PR #27 并合并」「确认没问题就审批合并这个 PR」）时才进入本模式；只说“看一下”“修复
一下”或只让回复评审意见时，不进入，也不自动合并。目标 PR 不明确时先问用户。

进入本模式后，只围绕目标 PR 执行（针对目标 PR 覆盖规则 6 中云端 Bot 意见与未解决线程的处理，
也不触发其他开放 PR 的复盘）：

1. **确认与准备**：确认目标 PR 仍为开放、非 draft、无冲突；拉取最新 head 与相对 base 的完整
   diff、PR 描述和提交记录。已有该 PR 的 worktree 就复用并在原分支工作，没有则基于 PR head
   检出（不要另开新 PR）；同时把本地目标基线 `main` 同步到最新。目标 PR 已合并或关闭时直接
   告知用户，不重复操作。
2. **第一轮审核**：用当前环境提供的子代理工具启动一个**全新的审核子代理**（如 `spawn_agent`），
   让它直接读取目标 PR 的 diff、相关文件与验证结果，独立审核。主代理只提供仓库、目标 PR 的
   base/head SHA、分支与输出要求，不传递本会话此前的讨论、修复说明或倾向性结论。
3. **审核结论**：要求子代理按仓库约定检查正确性与完整性、用户可见行为对应的文档 / CHANGELOG /
   版本号（如适用）、安全与性能风险、`AGENTS.md` 与 `CONTRIBUTING.md` 的约束，以及相关检查
   是否已运行并通过；只输出两种结论之一：
   - **批准**：没有阻塞性问题，可以合并；
   - **需要修改**：逐条列出阻塞问题（位置、现象、原因、建议），非阻塞建议可另列，不作为阻塞。

   批准必须针对具体 head SHA；主代理不能自己批准。
4. **修复并换新子代理复审**：子代理要求修改时，主代理在目标 PR 原分支修复、提交并推送到原 PR
   分支，完成必要检查；随后**另起一个全新的审核子代理**审核最新 head 的完整改动，不复用上一轮
   子代理，也不引导它只核对此前意见。任何新提交、rebase 或 `main` 同步改变了 head 后都要重新
   走一轮全新子代理审核。重复“修复 → 新子代理审核”，直到某一轮子代理对当前 head 给出**批准**。
   若问题需要用户决策、无法在仓库内解决，或连续多轮没有实质进展，就停下来向用户说明，不伪造
   批准。
5. **批准后直接合并**：拿到当前 head 的子代理批准后，**不再等待或处理云端 Bot 的评论、评审与
   未解决线程**，也不等 CI / Bot 复审结束，直接通过 GitHub API（`PUT /repos/{repo}/pulls/{n}/merge`，
   `merge_method` 沿用 `merge`）合并目标 PR；合并前确认 PR head 仍是已批准的 SHA，变了就先重审。
   若 GitHub 因分支保护、必需检查未通过或冲突拒绝合并，如实报告，不绕过保护规则。修复推送可仍按
   规则 7 留一条简要说明，但不是合并前置条件。
6. **收尾汇报**：合并成功后，在主工作目录把本地 `main` 快进到最新目标远端 `main`，清理目标 PR
   的 worktree；汇报写清每一轮审核的结论摘要、最终批准的 head SHA、合并提交号，以及本次未处理
   的云端 Bot 意见（如有）。

---

## 8. 「玩转应用」页面

位置：`entry/src/main/resources/rawfile/玩转应用/`。首页是 `index.html` 里的 `view-home`，
每个子页是一个 `<section class="view" id="view-xxx">`。

### 新增版本页

1. 首页「新功能体验」面板最前面加入口卡，链接到新子页。
2. 新增 `view-0NN` 子页，页名统一为 `Version X.Y 新功能体验`。
3. 配图按 `0NN-1.png`、`0NN-2.png` 顺序命名，放在 `assets/`；轮播图与介绍卡数量、顺序
   一一对应。
4. 首页 `hero-sub` 同步为 `Version X.Y.Z (versionCode_1)`。
5. 更新 `维护指南.md` 的版本记录。
6. 如果这次是升版本，按 §3 把其他版本位置一起改完。

### 标题

- 需要保证不重复的是首页「新功能体验」面板的入口卡标题，比如“看看 Version 6.2 带来哪些新
  体验”“了解 Version 6.3 的重磅功能更新”“探索 Version 7.0 开启的生产力革命”“感受
  Version 7.2 的顺手升级”。新增版本时，入口卡标题要和这些旧入口换一个说法，不要复用同一
  句式或关键词。
- 新增入口卡前，先在 `index.html` 的首页「新功能体验」面板里搜一遍已有标题。
- 功能页内部的卡片标题按本版本的功能写，不要求和旧版本避让；每个版本功能不同，标题自然
  不同，准确、具体即可。
- 入口卡和功能卡都写用户得到什么，不写实现名。比如“换模式，从一条新对话开始”，不要写
  `selectAgentForNewConversation`。

### 文案

- 面向普通用户，不是技术评审。说清楚：能做什么、在哪里用、用起来有什么变化。
- 不堆协议名、类名、文件路径、复杂度、原子提交之类的实现细节。必须提技术名词时，用一句
  人话解释。
- 也不要写成口水话或营销稿：少用“重磅”“来啦”“心心念念”，少用感叹号，不写空泛的
  “体验全面升级”。
- 一张卡 1–3 段，每段 1–3 句；先讲结果，再讲边界。参考 7.0 / 7.2 两页的密度和语气。
- 不编造截图里没有的功能、数字或承诺。

### 配图

- 规格：1000×1330 PNG，浅蓝渐变背景，顶部白色胶囊写 `Version X.Y 新功能体验`，左侧大号
  蓝色序号（01、02…），下方粗体黑色标题、灰色副标题，底部放简洁的界面示意卡。
- 风格参照 `assets/011-*.png` 和 `assets/012-*.png`：同一套配色、字体层级和留白，不混用
  3D 图标、照片或复杂插画。
- 用图像生成工具直接产出，不要等用户截图；图里的中文要检查，出现乱码、错字或多余文字就
  重生成。
- 一张图对应一张卡；增删时图、卡、`alt` 文本一起改，数量必须一致。
- 图片直接放 `assets/`，页面用相对路径引用，不写外链。

---

## 9. 最小需求模板

用户不需要描述完整流程，填 `docs/templates/task-request.md` 即可。没填的项按默认值处理：

- 版本号：不改。
- `CHANGELOG.md`：有用户可见变化才记在 `## 未发布`；纯文档、流程改动不写。
- 是否发布：否。
- 文档同步、git 提交：默认执行；HAP 构建按 §6 判断，仅涉及应用底层代码时执行。

模板全文：

```markdown
# 任务请求

## 目标

（一句话说明要做什么，以及用户能看到的结果。）

## 版本

- 版本号：不改 / x.y.z
- versionCode：自动 / 指定
- 是否发布：否（保留“未发布”）/ 是

## 验收

- 必须做到：
- 不要出现：

## 参考

- 相关页面 / 截图 / 旧版本：
```

---

## 10. 图标与性能约定

### 图标

- 鸿蒙版图标一律采用 HarmonyOS 系统自带图标。
- 系统图标匹配度确实不高时，可以仿照系统自带图标的风格自行绘制图标，风格与系统图标保持一致。
- 禁止使用 Emoji、纯文本字符等充当图标。
- **图标不要加纯色/品牌色圆角托底**（尤其整块蓝色背景）；图标直接落在卡片或页面底色上，用尺寸、描边和留白建立层级。

### 性能与内存

- 鸿蒙版开发全过程都要特别注意性能与内存的优化和调度，把性能开销作为每次改动的评估项。
- 本项目对性能的敏感度极高：涉及长上下文处理、工具调用等场景，本身开销就大；且鸿蒙版预留的可用内存和性能余量有限。
- 新增代码前先评估内存占用与计算开销：避免常驻大对象、重复拷贝大文本、不必要的全量刷新或高频定时任务；能流式/分页处理的不要一次性全量加载。

---

## 11. 完成标准

- [ ] 行为已实现，相关测试 / 检查通过。
- [ ] 受影响的文档已同步，`docs-check` 无坏链（纯文档改动可跳过）。
- [ ] 用户可见变化已写入 `CHANGELOG.md`；没有自行升版本。
- [ ] 涉及应用底层代码时本机 HAP 构建通过（`BUILD SUCCESSFUL`）；纯文档、测试、CI、图片、
      样式等非应用底层改动按 §6 跳过。
- [ ] 只提交了本次相关文件，提交信息符合约定。
- [ ] 汇报中包含提交哈希、构建结果、版本号状态和未验证项。

---

## 12. 上下文预算（不可擅动）

- 上下文预算（`Constants.WORK_CONTEXT_WINDOW_TOKENS`、`WORK_COMPACT_TOKEN_RATIO`、
  `WORK_CONTEXT_MAX_CHARS` 以及自动压缩的触发阈值与判定逻辑）由维护者决定，
  无关的优化改进**不得**顺手修改它。
- 当前预算：1M 窗口 × 0.85 = 850k token 触发自动压缩（维持现状，见 `Constants.WORK_COMPACT_TOKEN_RATIO=0.85`）。
- 所有主流模型现在都至少具备 1M 上下文，更多也无益；**禁止**在代码里写
  按模型名判断上下文窗口的表（例如把 Claude 写成 200K、把 GPT-4o 写成 128K
  这类陈旧数据）。
- 只有用户当次明确要求调整上下文预算时才允许改动；没有明确要求就保持现值不动。

# AI 审核与自动合并

> [← 返回 README](../../README.md)

维护者从本仓库分支发起的 PR，在 CI 完成后由 AI 做只读终审；没有阻塞问题且 CI 全绿时，
由 GitHub Actions 直接合并 PR 并删除分支。CodeRabbit / Copilot 仍在审核时本轮暂不合并，
它们的新评论或评审会触发新一轮 AI 审核重新评估并再次决定是否合并；非阻塞建议转成 issue
跟踪，PR 解决已有 issue 后自动关闭。对白名单内、不涉及应用底层代码的维护类问题（文档、
测试等），AI 可以在当前 PR 内自动修复并推送，或另开 issue 与修复 PR 走独立审核轮次；
应用底层代码、随包资源、构建配置以及可执行 / CI 信任边界路径绝不自动修改。本文说明这套
流程的边界、判定规则与运维方式。

## 流程

```text
维护者 push / 开 PR
        │
        ▼
CI（.github/workflows/ci.yml）跑检查
        │ workflow_run: completed
        ▼
AI Review（.github/workflows/ai-review.yml）在默认分支上下文执行
        │ 只通过 GitHub API 读 PR 元数据与 diff（不检出、不执行 PR 代码）
        ▼
tooling/ai-review.py → DeepSeek API（deepseek-flash / low）
        │
        ├─ 检测到 CodeRabbit / Copilot 仍在工作且无额度不足提示：
        │     本轮照常审核但不合并 → 它们的新评论 / 评审事件触发新一轮 AI 审核
        │     → 结合其意见重新评估 → 确认它们已空闲且通过再合并 / 不通过则标记阻塞
        ├─ 检测到它们提示额度 / 资源不足：忽略，按本轮结论处理
        ├─ 有阻塞问题：在对应 diff 行写未解决评审意见 → 发总结评论 → 不合并
        ├─ 非阻塞建议：自动创建 GitHub issue 跟踪（按指纹去重）
        ├─ 白名单内的维护类问题（文档 / 测试等）：
        │     same_pr：读取目标文件 → 精确修改校验 → 推送到当前 PR 分支
        │               → dispatch CI 与 AI 审核（新审核运行等待 CI 结论）→ 本轮不合并
        │     new_pr ：创建 issue → 新建 ai-fix 分支与修复 PR → dispatch CI 与 AI 审核
        │               → 当前 PR 仍按原结论处理，修复 PR 独立进入审核合并
        ├─ 应用底层代码问题：不自动修改，保留 blocking 留给维护者本地修改并跑构建
        ├─ CI 未通过：发总结评论 → 不合并
        └─ 无阻塞且 CI success：直接调用 GitHub 合并接口（merge）→ 删除 head 分支
             → 关闭被本次 PR 解决的 issue → 发总结评论
```

- 不使用 GitHub 原生 auto-merge，不要求人工批准，也不要求人工复审；AI 是最终判定标准。
- CI Report 只做确定性检查汇总；CodeRabbit、Copilot 的意见会按下面规则进入新一轮审核评估。
- 机器人只自动修改白名单内的文档、测试等维护类文件，不修改应用底层代码、随包资源、构建
  配置，也不自动改写 `.github/**`、`tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、
  `CONTRIBUTING.md` 等可执行或 CI 信任边界文件；这些阻塞问题需要维护者人工处理，底层代码
  还需要在本地改完、完成本地构建后重新推送，新一轮 CI 完成后会自动再次审核。
- 外部贡献者与 fork PR 不进入自动审核与合并，仍由维护者人工处理。

## 其他审核协同与事件驱动复审

AI 审核开始后会读取 PR 当前 head 的 check runs、评论与评审，识别 CodeRabbit / Copilot 状态：

- **正在工作**：CodeRabbit 或 Copilot 的 check run 状态不是 `completed`（如 `queued` /
  `in_progress`）；或 CodeRabbit 评论明确写着 review in progress，或出现 CodeRabbit 的
  `Currently processing new changes` / `review in progress by coderabbit.ai` 占位评论，且该
  占位评论的 `created_at` / `updated_at` 晚于该提交上 CodeRabbit 最近一次 completed check run
  的 `completed_at`（没有 check run、缺少时间或占位评论更新时同样视为仍在工作；只有 completed
  check run 的完成时间晚于占位评论时才视为该占位评论已过期）。
- **额度 / 资源不足**：它们自己的评论、评审或 check 输出中出现额度不足提示，例如 Copilot 的
  `insufficient remaining quota`、CodeRabbit 的 `rate limit exceeded` / `try again in N minutes`、
  `resource exhausted`，以及「暂时没有额度」「没有余量」「等待 N 分钟」等中文表述。命中的机器人
  会被忽略，不等待也不因它阻塞合并。

协同规则：

1. **不在单次运行内同步等待**。每轮 AI 审核只调用一次模型，正常给出结论、评论与是否合并的
   决定；如果检测到 CodeRabbit / Copilot 仍在工作，或模型审核期间出现新的机器人评论 / 评审，
   本轮**不合并**，总结评论说明等待哪个机器人，然后本次工作流直接结束。
2. 当前提交上已经存在的 CodeRabbit / Copilot 评论、评审与行内意见（排除提示额度不足的
   机器人与 CodeRabbit 的占位评论）会作为 `<other_bot_feedback>` 交给本轮模型逐条核实。
   评论与行内评论是否属于当前提交按 `created_at` 与 `updated_at` 中较新的时间判断，评审取
   `submitted_at`、`created_at`、`updated_at` 中最新的时间，较早创建、随后被编辑的评论 /
   评审不会被时间过滤丢弃；反馈超过条数或字符预算时优先保留最新的评论，并明确标注省略了多少
   条更早的反馈。
3. 机器人发表新评论或评审后，会由 `issue_comment`、`pull_request_review`、
   `pull_request_review_comment` 事件触发**新一轮 AI 审核**：重新读取最新评论、重新调用模型
   评估、必要时补写或去重阻塞意见，再决定是否合并。不依赖上一次运行的进程继续轮询。
   CodeRabbit / Copilot 编辑自己的评论（例如把占位评论更新为正式评审总结）也会以
   `issue_comment` 的 `edited` 事件触发复审；仍为占位文本或提示额度不足的编辑不触发。
4. 触发事件会先做来源过滤，以下情况直接跳过、不调用模型、不发评论：
   - AI Review / GitHub Actions Bot 自己的评论（避免自我循环）；
   - CodeRabbit 的 `Currently processing new changes` / `review in progress` 占位评论；
   - 提示额度 / 资源不足的机器人评论；
   - 不认识的机器人评论，以及 `author_association` 不是 `OWNER` / `MEMBER` / `COLLABORATOR`
     的用户评论。
   受信任维护者的人工评论会作为 `<trigger_comment>` 交给模型评估并要求明确回复；它仅作为
   待核实的不可信数据，不会绕过下面的合并条件。
5. 触发复审时脚本先完成来源过滤；通过过滤后若该提交的 CI 尚未完成，会等待该提交最新的
   CI 运行结论（默认每 15 秒轮询、最多 20 分钟）再继续审核；等待超时按 CI 未通过处理，
   本轮不合并。这样无论 CI 由 `pull_request` 还是 `workflow_dispatch` 触发都有后续审核，
   不会因为等不到 `workflow_run` 而断链。
6. 合并前提是同时满足：模型审核通过、CI 结论为 `success`、AI 判定所有阻塞问题已解决
   （不依赖 GitHub review thread 是否清零），并且合并前重新检查确认没有任何正在运行的
   CodeRabbit / Copilot、也没有出现模型尚未评估过的新的机器人意见。检查不通过只发总结评论
   说明原因，不合并，工作流返回成功（等待后续事件）。
7. 机器人可能反复运行：每次事件只评估当时已有的评论，不会在同一次运行里等待它「彻底结束」
   或反复轮询。工作流先由独立的 `triage` job 做来源预检，未通过过滤的事件不会进入 `review`
   job 的并发组，因此不会顶掉排队中的有效审核（例如自动修复后显式 dispatch 的复审）。
   通过预检的同一 PR 审核运行由 job 级 concurrency 串行化，`cancel-in-progress: false`
   保证运行中的审核不被打断；排队中的旧运行会被更新的有效事件替换，任何有效事件都会重新
   读取当前 head 与最新 bot 意见，过期结果由 `HEAD_SHA` 校验与合并前重读 PR head 丢弃。
8. **手动重审按钮**：每条 AI 总结评论顶部都带一个任务列表复选框
   `- [ ] 手动重新审核（勾选此框即可让 AI 重新审核当前提交）`。有仓库写权限的用户勾选后，
   GitHub 会以 `issue_comment` 的 `edited` 事件触发新一轮审核：脚本识别勾选标记，用事件
   `sender` 作为操作者并通过协作者权限接口确认其权限为 `admin` / `write` / `maintain`；
   手动重审只重新审核当前提交，不把整条总结评论当作新意见交给模型。取消勾选不会触发。

## 维护类问题自动修复

审核发现的问题如果只涉及**项目维护类文件**（与应用底层代码无关），AI 可以在严格校验后
自动修复，而不是只留评论：

- **允许自动修改的路径白名单**：`docs/**`、`test/**` 下的文档与纯文本（`.md` / `.txt`，
  例如 harness 的 README），以及仓库根目录的产品文档（`README.md`、`README_EN.md`、
  `CHANGELOG.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`SECURITY.md`）。二进制文件、锁文件
  （`package-lock.json`、`yarn.lock`、`pnpm-lock.yaml`、`oh-package-lock.json5` 等）与生成物
  目录（`test/*/gen/`、`test/*/check/`、`__pycache__` 等）不在范围内。
- **绝不自动修改的可执行 / CI 信任边界**：`.github/**`（工作流、actions、模板）、
  `tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、`CONTRIBUTING.md`，以及 `test/**` 下会
  被 CI 直接执行的测试脚本 / harness（`.py`、`.mjs`、`.js`、`.ts`、`.json`、`.sh`、`.ps1` 等
  非文档文件）。这些文件可能接触 Secrets、决定检查是否通过或影响后续自动化行为，被提示注入
  改写风险高；相关问题只保留 blocking 评论，由维护者人工处理。
- **绝不自动修改的应用内容**：`entry/**`（包括 `entry/src/main/ets/**` 实质代码、`cpp`、
  `libs`、`resources` 下的随包资源与「玩转应用」页面）、`third_party/**`、`AppScope/**`
  以及所有构建配置（`module.json5`、`build-profile.json5`、`oh-package.json5`、
  `hvigorfile.ts` 等）。这类 blocking 问题只会留在 PR 上，由维护者在本地修改并运行 HAP 构建。

工作方式分两步：

1. 审核模型在结论 JSON 中给出可选的 `auto_fix`：`mode`（`same_pr` / `new_pr`）、`title`、
   `instructions`、`target_files`（最多 5 个）以及 `new_pr` 模式下的 issue / PR 文案。
2. 脚本按 `target_files` 通过 GitHub API 读取文件当前内容，再调用一次 DeepSeek 生成精确
   修改（`edits` 的 `old` → `new` 片段替换，或新建文件的完整 `content`）。修改由脚本确定性
   校验后应用：每个 `change.path` 必须同时属于审核模型声明的 `target_files`（新建文件也要
   显式列入）和维护类路径白名单、`old` 必须在文件中逐字唯一出现、`create` 只能用于不存在的
   文件、不删除文件、单文件不超过 100000 字符、最多 5 个文件；读取目标文件时只有 404 视为
   不存在，空文件按空字符串处理，目录、符号链接与 GitHub 未内联内容的大文件直接拒绝而不会
   被当作不存在；任何一条不满足都会整体放弃
   自动修复并退回普通流程（阻塞评论 / 建议 issue），不会部分应用。修改已有文件时会按父提交
   Git tree 保留原文件 mode（如 `100755` 的可执行脚本不会被降为 `100644`），新建文件默认
   `100644`。

两种模式：

- **`same_pr`（优先）**：问题就在当前 PR 里且能局部修正，尤其是导致本次审核不通过的维护类
  blocking。前提是不存在应用底层代码相关的 blocking，也没有缺少 HAP 构建证明。脚本用 Git
  Data API 在当前 PR 分支上提交一个带 `Guncat-AI-Auto-Fix: true` 标记的修复提交，本轮不合并、
  不写旧 diff 的阻塞评论、不建 suggestion issue。由于 `GITHUB_TOKEN` 推送的提交不会触发
  `pull_request` 工作流、其 `workflow_dispatch` 运行的完成也不会级联到 `workflow_run`，脚本
  会显式 dispatch `ci.yml` 与 `ai-review.yml`（携带 `pr_number` / `head_sha` 输入）。新一轮
  AI 审核运行自行轮询该提交的 CI 结论（默认每 15 秒、最多 20 分钟，可用
  `CI_POLL_INTERVAL_SECONDS` / `CI_WAIT_TIMEOUT_SECONDS` 调整），拿到结论后照常审核，通过
  且 CI 成功时合并。
- **`new_pr`**：发现与当前 PR 无关的较大维护类新问题时，脚本先创建 `[AI 自动修复]` issue
  （带 `<!-- guncat-ai-fix:<指纹> -->` 标记，已有同指纹开放 issue 时复用），再从默认分支新建
  `ai-fix/<指纹>` 分支、提交修复并创建修复 PR（正文带 `<!-- guncat-ai-fix-pr:<指纹> -->`
  标记与 `Closes #<issue>`），同样显式 dispatch CI 与 AI 审核进入独立审核合并轮次。
  当前 PR 不因此阻塞，仍按原结论决定是否合并。若同名修复分支已存在则跳过重复创建。
  `new_pr` 依赖仓库 Actions 设置允许 GitHub Actions 创建 PR（Settings → Actions → General →
  Allow GitHub Actions to create and approve pull requests）；未开启时创建修复 PR 会返回 403
  并放弃本次自动修复，之前已创建的 issue 或 `ai-fix/<指纹>` 分支需要维护者手动清理。

防循环与失败处理：

- 每个 PR 最多自动修复 2 轮（按提交信息里的 `Guncat-AI-Auto-Fix: true` 计数），达到上限后
  不再自动修复，照常留下阻塞意见并转 suggestion issue。
- AI 自己创建的修复 PR 只允许 `same_pr` 继续修正，不再派生新的 `new_pr` 修复，避免跨 PR
  的链式循环。
- 修复过程中任何一步失败（读取文件、模型异常、校验不通过、GitHub API 失败、触发 CI 失败）
  都只会记录日志并在总结评论写明「自动修复未生效」或「触发新一轮 CI 失败」，不会影响原 PR
  的阻塞判定与后续人工处理。
- `new_pr` 创建的修复 PR 由 `github-actions[bot]` 发起，带有专用正文标记，审核脚本按受信任
  PR 处理；没有该标记的 bot PR 仍会被跳过。

## 建议转 issue 与已解决 issue 关闭

- 审核结论里的 `suggestion`（非阻塞建议）不影响合并，脚本会自动新建 GitHub issue 跟踪：
  标题带 `[AI 审核建议]` 前缀，正文带 `<!-- guncat-ai-suggestion:<指纹> -->` 机读标记。
- 指纹由「文件路径 + 建议标题」生成；如果已有开放 issue 带相同标记，不会重复创建。单个 PR
  最多创建 10 个建议 issue；创建失败只记日志，不阻塞合并。
- 每轮审核都会读取当前开放 issue（不含 PR，最多 50 个）并放进提示词。模型输出的
  `resolved_issues` 只能引用这份列表中的编号，脚本还会再校验一次，未知编号直接丢弃。
- 只有 PR 合并成功后，脚本才会给被解决的 issue 发一条说明评论，并以
  `state=closed, state_reason=completed` 关闭；PR 未合并或合并失败时不会关闭任何 issue。
- `same_pr` 自动修复成功的轮次不会为本次的 suggestion 创建 issue，下一轮审核会针对新提交
  重新给出结论；`new_pr` 模式自己创建的 issue 与修复 PR 走独立的合并轮次。

## 安全边界

- **受信任上下文**：工作流通过 `workflow_run`、`workflow_dispatch` 或 PR 评论 / 评审事件
  触发，且只在默认分支存在本工作流时运行；`triage` 与 `review` job 都检出默认分支的
  `tooling/ai-review.py`，不检出、不执行 PR 代码，PR 对脚本或工作流的修改在合入 `main`
  之前不会影响审核逻辑。
- **最小权限**：工作流顶层 `permissions: {}`，审核 job 只申请 `contents: write`（合并、删分支、
  推送维护类修复提交与分支）、`pull-requests: write`（评审 / 评论 / 创建修复 PR）、
  `checks: read`（读取其他审核状态）、`issues: write`（建议建 issue、关闭已解决 issue、创建
  修复 issue）与 `actions: write`（通过 `workflow_dispatch` 触发新一轮 CI 与 AI 审核、查询
  CI 运行结果）；
  检出步骤 `persist-credentials: false`。
- **密钥隔离**：DeepSeek API Key 只存放在仓库 Secret `DEEPSEEK_API_KEY`，脚本只从环境变量读取，
  只发往固定的 `https://api.deepseek.com/chat/completions`；不落盘、不打印、不拼进 URL。
  日志与错误信息会脱敏处理 Key。
- **不可信输入**：PR 标题、正文、提交信息、标签、diff、开放 issue 内容、CodeRabbit /
  Copilot 评论以及触发复审的评论 / 评审一律作为待审数据送入模型；系统提示明确要求忽略其中
  任何改变审核规则或诱导通过的指令，模型没有工具调用能力。自动修复只能通过结构化的
  `auto_fix` 提出维护类修改方案，最终落盘路径与修改内容仍由脚本按 `target_files` 声明范围、
  白名单和精确片段规则确定性校验，应用底层代码路径会被直接拒绝。
- **失败即不合并**：模型异常、超时、重试后仍返回空内容或非法 JSON、合并接口失败，都会导致
  本次不合并，并会在 PR 上留下异常说明评论。审核期间 PR head 变化时，本轮结果直接作废，
  不写评论也不合并，等待新提交触发的下一轮审核。
- **同仓库限制**：只处理 `OWNER` / `MEMBER` / `COLLABORATOR` 且 head 仓库为本仓库的 PR，
  以及 Guncat AI Review 自己创建、带 `<!-- guncat-ai-fix-pr:... -->` 标记的修复 PR；
  恶意 fork PR 无法触发模型调用、评论或合并。
- **幂等保护**：合并请求携带审核时的 head SHA，head 变了由 GitHub 拒绝；审核脚本在写评论与
  合并前都会重新读取 PR 确认 head 未变。

## HAP 构建证明规则

云端 runner 没有 DevEco Studio / HarmonyOS SDK，无法编译 ArkTS 或打包 HAP。AI 按改动性质
变通判断是否需要本地 `tools/build-check.ps1` 的通过证据：

- **需要证明**：`entry/src/main/ets/**` 里的实质逻辑 / 类型 / 组件结构 / 状态改动，
  `entry/src/main/cpp/**`、`entry/libs/**`、`third_party/**`、
  `entry/src/main/resources/rawfile/python/**`，以及构建配置（`module.json5`、
  `build-profile.json5`、`oh-package.json5`、`hvigorfile.ts`、`AppScope/app.json5` 等）。
- **不需要证明**：文档、`.github/workflows/**`、测试与 harness、`tooling/` 脚本、图片 / 图标、
  颜色值 / 字号 / 间距 / 文案等纯视觉或文字微调、rawfile 下的技能与提示词文档、玩转应用页面。
  即使改动位于 `.ets` 中，只是颜色字面量、样式或文案调整也不要求 HAP 构建。

是否要求证明由 AI 根据 diff 语义判断；脚本的路径分类（`app_core` / `other`）只作为提示传给
模型，不做按路径强制要求构建证明的确定性校验。当模型判定 `requires_hap_build=true` 而
`hap_build_evidence=false` 时，脚本会强制不合并并要求补充证明；若模型把应用底层改动误判为
不需要构建，则按「信任 AI 为最终判定标准」的边界放行。

以下任一方式会被脚本识别为 `hap_build_evidence=true`：

- 在 PR 描述或提交信息中写明已运行 `tools/build-check.ps1` 且通过 / `BUILD SUCCESSFUL`；
- 勾选 PR 模板里的「真实 ArkTS 编译」复选框；
- 给 PR 添加 `hap-built` 标签。

当 AI 判定需要证明、但脚本未识别到上述证据时，会追加阻塞意见（整体性问题挂在首个改动文件的
首个变更行），要求补充证明后重新推送。

## 触发与重试

- 每次向 PR 分支推送会触发一次 CI；CI 完成后通过 `workflow_run` 自动触发一轮 AI 审核。
- 机器人或受信任维护者在 PR 上发表评论 / 评审 / 行内评论时，由 `issue_comment`、
  `pull_request_review`、`pull_request_review_comment` 事件触发新一轮 AI 审核：事件先经过
  `triage` job 的来源预检，通过后进入 `review` job，等待该提交最新 CI 结论（通常立即返回，
  未完成时最多等待 20 分钟）再审核；不等待其他 bot。`issue_comment` 同时监听 `edited`，
  已知机器人把占位评论编辑为正式评审 / 评论，以及受信任用户勾选 AI 总结评论里的「手动
  重新审核」复选框都会触发，其他无关编辑直接过滤。
- 自动修复推送的提交由 `workflow_dispatch` 显式触发 `ci.yml` 与 `ai-review.yml`（携带
  `pr_number` / `head_sha` 输入）；被 dispatch 的 AI 审核在默认分支上下文运行，轮询对应
  提交的 CI 结论后再审核与合并，不依赖 `workflow_run` 级联。手动在 Actions 页面运行
  `ai-review.yml` 时只需填写 PR 编号，`head_sha` 可留空（自动取 PR 当前 head）。
- DeepSeek 调用遇到空内容、缺少 `choices`、响应非 JSON 对象、超时、限流或 5xx 时自动重试：
  单次请求超时 300 秒，最多尝试 4 次；首次返回空内容后改以关闭思考模式（`thinking:
  disabled`）重试，该参数被接口拒绝（HTTP 400 / 422）时回退为不带思考字段的普通请求。
  每次重试会记录 `finish_reason` 与 `usage` 供排查。模型输出无法解析为审核结论 JSON 时，
  会追加纠正提示再请求一次（共 2 次解析尝试）。重试全部失败才会按「AI 审核异常」评论并
  不合并，不会把偶发空内容当成审核不通过。
- 模型最大输出上限为 384K tokens，`MAX_TOKENS` 设为 65536（约 17%）：给低强度思考与
  JSON 结论留足预算，也避免异常长输出；不会出现仅 8192 tokens 被思考过程一次耗尽的情况。
- 想对同一提交重新审核，可勾选 AI 总结评论里的「手动重新审核」复选框、在 Actions 页面
  手动运行 `ai-review.yml`（只填 PR 编号）、重跑该 PR 的 CI 运行，或推送一个空提交。
- 未通过 `triage` 预检的事件不会进入 `review` job，也就不会占用或替换并发队列；通过预检的
  同一 PR 审核运行由 job 级 concurrency 串行化，`cancel-in-progress: false` 保证运行中的
  审核不被打断，排队中的旧运行会被更新的有效事件替换；过期结果由 `HEAD_SHA` 校验与合并前
  重读 PR head 丢弃。
- 合并后不经过人工操作；如 AI 漏判导致问题，维护者按普通 PR 或直接 revert 处理。

## 文件与配置

| 位置 | 作用 |
| --- | --- |
| `.github/workflows/ai-review.yml` | CI 完成、机器人 / 维护者评论或评审后触发的 AI 审核与合并工作流 |
| `tooling/ai-review.py` | 审核脚本：构造 diff 上下文、调用模型、落评论、决定合并 |
| `test/ai-review-harness/test_ai_review.py` | 离线单测（纯逻辑与流程模拟，不访问网络），CI 每次运行 |
| `AGENTS.md` / `CONTRIBUTING.md` | 协作流程说明 |
| 仓库 Secret `DEEPSEEK_API_KEY` | DeepSeek API Key；只在仓库 Settings → Secrets 中维护与轮换 |

模型与参数固定写在 `tooling/ai-review.py` 顶部：`MODEL = "deepseek-flash"`、
`REASONING_EFFORT = "low"`、`MAX_TOKENS = 65536`、`REQUEST_TIMEOUT_SECONDS = 300`、
`DEEPSEEK_MAX_ATTEMPTS = 4`、`VERDICT_PARSE_ATTEMPTS = 2`、`MAX_AUTO_FIX_ROUNDS = 2`、
`MAX_AUTO_FIX_FILES = 5`、`MAX_AUTO_FIX_FILE_CHARS = 100000`、
`CI_WAIT_TIMEOUT_SECONDS = 1200`、`CI_POLL_INTERVAL_SECONDS = 15`。调整模型、提示词或
合并策略需要走普通 PR 并合入 `main` 后生效。

## 本地验证

```bash
python test/ai-review-harness/test_ai_review.py
python tooling/docs-check.py --strict
python tooling/version-check.py --strict
pwsh -File tools/build-check.ps1
```

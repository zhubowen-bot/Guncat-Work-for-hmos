# AI 审核与自动合并

> [← 返回 README](../../README.md)

维护者从本仓库分支发起的 PR，在 CI 完成后由 AI 做只读终审；没有阻塞问题且 CI 全绿时，
由 GitHub Actions 直接合并 PR 并删除分支。AI 同时是 PR 讨论的参与者：完整讨论区（所有人类
与机器人的评论 / 评审 / 行内评审，以及自己之前的审核发言）都会进入模型上下文，不按来源
过滤；除 CodeRabbit 因 PR 已关闭而生成的审核失败模板评论，以及 PR 合并或关闭后进入跟进
时的纯审核进行中占位评论会被过滤外，任何人类（不论是否仓库成员 / 协作者）与任何机器人的
新发言都会触发新一轮审核；模型在总结评论的「讨论回应」里回应人类的要求、命令、解释与
问题。不等待任何机器人，也不因为它们仍在运行而拒绝合并。
审核期间出现的新发言会在模型调用结束后的安全边界作为插话并入上下文重新评估。非阻塞建议
转成 issue 跟踪，PR 解决已有 issue 后自动关闭。对白名单内、不涉及
应用底层代码的维护类问题（文档、测试等），AI 可以在当前 PR 内自动修复并推送，或另开 issue
与修复 PR 走独立审核轮次；应用底层代码、随包资源、构建配置以及可执行 / CI 信任边界路径
绝不自动修改。PR 合并或关闭后，讨论区的新评论 / 评审仍会触发 AI 跟进：回答原因与问题、
关闭已被合并 PR 解决的 issue、按需创建跟进 issue，或对独立维护类问题走 `new_pr` 自动修复。
CI Report Bot 在每次 CI / CodeQL 完成后汇总检查结果并报告 CodeQL 扫描结果；CodeQL 等非 AI
自动化评估工具的结果在审核中只作低权重参考，必须由 AI 结合代码独立核实。本文说明这套流程
的边界、判定规则与运维方式。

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
        ├─ 读取完整讨论区（所有人类与机器人发言）→ 与 diff 一起送入模型
        │     模型像讨论参与者一样回应人类的要求 / 解释 / 问题（写在 reply）
        ├─ 模型调用结束后重新读取讨论区：
        │     出现新发言 → 作为 <interrupt> 插话追加进多轮对话重新评估（最多 3 轮）
        │     仍有新发言 → 本轮不合并，等待后续事件触发的新一轮审核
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

PR 合并 / 关闭后的新评论或评审
        │
        ▼
AI Review 进入「合并后跟进」模式（不等待 CI、不再合并）
        │ 读取完整讨论区、开放 issue 与 PR 改动
        ▼
DeepSeek 以讨论参与者身份回应并决定后续动作
        ├─ 回答维护者 / 其他参与者 / 机器人的提问与解释（写在「讨论回应」）
        ├─ 合并后的 PR 确实解决的开放 issue → 复核后关闭并注明依据
        ├─ 需要跟踪的后续事项 → 创建 [AI 跟进] issue 跟踪
        └─ 独立维护类问题 → 只允许 auto_fix.new_pr 走 issue + ai-fix 修复 PR 独立审核
```

- 不使用 GitHub 原生 auto-merge，不要求人工批准，也不要求人工复审；AI 是最终判定标准。
- CI Report 只做确定性检查汇总；Copilot、CodeRabbit 等机器人的意见与所有人类发言都按下面
  规则进入讨论上下文与新一轮审核评估，但都不阻塞合并。例外是 `coderabbitai[bot]` 在 PR
  关闭后生成的审核失败模板：`triage` 预检会跳过该触发（含创建、编辑与运行期间插话更新），
  不调用模型也不追加回复。PR 已合并或关闭后才进入跟进时，完整结束的
  `review in progress` 占位模板也会在调用模型前跳过；普通 PR 上的进行中占位仍照常触发，
  后续编辑成真实评审或其他正文后仍可触发，其他 CodeRabbit 评审与失败原因不受影响。
- 机器人只自动修改白名单内的文档、测试等维护类文件，不修改应用底层代码、随包资源、构建
  配置，也不自动改写 `.github/**`、`tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、
  `CONTRIBUTING.md`、`docs/agent-workflows/**` 等可执行或 CI 信任边界文件；这些阻塞问题需要
  维护者人工处理，底层代码
  还需要在本地改完、完成本地构建后重新推送，新一轮 CI 完成后会自动再次审核。
- 外部 fork PR 不自动进入审核。对目标为默认分支的开放、非草稿 PR，拥有仓库写权限的维护者
  可在 GitHub PR 的 **Labels** 中添加 `ai-review`，让 AI 审查当时的 head，并在同一 PR 发总结。
  标签入口不等待或认证 CI，不发批准评审、不自动改文件、不创建或关闭 issue、不自动合并；
  审查意见由维护者复核。推送新提交不会自动复审；需要复审时移除并重新添加标签。

## CI Report 与 CodeQL 汇报

`.github/workflows/ci-report.yml` 监听 `CI` 与 `CodeQL` 两个工作流的 `workflow_run`，在默认
分支上下文以 `github-actions[bot]` 身份在同仓库 PR 下维护汇报评论：

- **每个提交一条评论**：评论正文带 `<!-- guncat-ci-bot:sha:<提交 SHA> -->` 隐藏标记；同一提交
  后续的 CI 重跑或 CodeQL 完成事件会更新同一条评论，而不是重复刷屏。查找已有评论最多翻
  30 页（3000 条），每页失败会重试一次；查询出错或超过页数上限仍未找到时直接失败退出，
  不把它当作「不存在」而新建重复评论。
- **CI 检查明细**：沿用原有汇总（各 job 步骤结论、版本号同步点明细）；同仓库 PR 的 CI 完成时
  若该提交的 CodeQL 运行仍在进行，会短暂等待其完成（默认最多 180 秒，可通过仓库 Actions
  Variables `CODEQL_WAIT_TIMEOUT_SECONDS` / `CODEQL_POLL_INTERVAL_SECONDS` 调整，工作流
  `env` 已映射这两个变量，空值回退默认值），随后把扫描结果写进同一条评论。
  等待结束后及 CodeQL 单独更新评论前都会再次读取 PR head，若期间已有新提交则放弃本次过期
  汇报；若重试后仍无法确认 head，也停止发布并以非零状态退出，避免在 API 异常时发出未经
  新鲜度确认的结果。
- **CodeQL 代码扫描**：通过 GitHub 代码扫描 API 读取该 PR 提交的 CodeQL analyses 与开放
  alerts，按语言汇总结果数量，并列出开放告警的规则、严重级别、位置与链接；未发现结果时写明
  「未发现告警」。analyses 最多分页读取 5 页，开放告警跨 ref 去重后最多分页读取 10 页
  （1000 条），达到上限仍未取完时在告警列表注明计数可能被截断。PR 场景会同时查询
  `refs/pull/<n>/head` 与 `refs/pull/<n>/merge` 两个 ref 的分析，并接受 `commit_sha` 等于
  PR head SHA 或 PR `merge_commit_sha`（不同 GitHub 配置 / 上传方式可能使用任一 ref 与提交），
  按语言取最新；开放告警同样跨两个 ref 查询并按告警编号去重，按 `most_recent_instance` 的
  ref / commit 过滤。查找 CodeQL 运行记录时依次按 head SHA、merge commit SHA 与 PR 分支
  （`refs/pull/<n>/head`、`refs/pull/<n>/merge`）兜底。CodeQL 单独完成时会再次触发
  CI Report，定位同提交评论并用最新的 CodeQL 小节替换其中的
  `<!-- guncat-codeql:start -->` / `<!-- guncat-codeql:end -->` 区块；若已有评论是 CodeQL
  单独汇报（不含 CI 汇总正文），会按最新结果重建标题与副标题 / 运行链接，避免重跑成功后
  仍显示旧的失败标题；找不到同提交评论时单独发布一条 CodeQL 汇报评论。CodeQL 运行失败、
  仍在进行、运行记录缺失或状态 / 结论不完整时也会如实标注，不把「没有结果」写成「通过」：
  即使已返回部分语言的 analyses，进行中会标为「扫描进行中（部分结果）」，失败会标为「运行
  未成功（部分结果）且不能视为通过」，其余缺失或不完整状态会标为「状态未知」，并注明当前
  为部分结果且不能视为扫描通过。只有运行记录存在、状态为 completed 且结论为 success /
  skipped / neutral 时才标为完成；非完成状态即使 analyses 计数为 0，也只写「已返回部分结果
  0 条，不能视为扫描通过」，仅确认完成后才写「未发现告警」。
- **CodeQL 默认配置适配**：GitHub 默认设置的 CodeQL 动态工作流运行名可能是 `PR #80` /
  `Push on main`，事件为 `dynamic`；脚本按 `dynamic/github-code-scanning/codeql` 路径识别，
  并从 `workflow_run.head_branch`（`refs/pull/<n>/head`）解析 PR 编号。推送到 `main` 的
  CodeQL 运行与 fork PR 只写 step summary，不发 PR 评论；CI 汇报在 `main` 推送、fork PR
  或缺少发布凭据时不等候也不查询 CodeQL，只写 step summary，避免白白等待与额外 API 调用。
  若 `workflow_run.head_sha` 是 PR 的合并提交（默认 CodeQL 分析有时运行在 merge commit 上），
  脚本会把它归一化为 PR 当前 head 后再做新鲜度比较与汇报。
- **权限与安全**：工作流申请 `actions: read`、`issues: write`、`pull-requests: write` 与
  `security-events: read`；不检出、不执行任何 PR 代码，只读取 Actions / 代码扫描 API 与
  CI 上传的版本号检查文本产物。并发组按提交 SHA 串行化，避免 CI 与 CodeQL 同时更新产生重复
  评论；`cancel-in-progress: false` 配合 `queue: max`，运行中的任务不会被取消，单个并发组
  最多保留 100 个等待运行。超过上限后新运行仍会被 GitHub 取消且不会自动补跑；若之后还有
  同 SHA 事件成功启动，CI 与 CodeQL 路径都会按隐藏的 SHA 标记找到已有评论并 PATCH，首个
  事件即被取消、尚无评论时则由后续事件正常创建。当前已核实的 PR CodeQL 运行使用
  `refs/pull/<n>/head` 且与 PR head SHA 相同，因此与 CI 源运行进入同一并发组；若未来 GitHub
  改为在 PR merge commit 上运行 CodeQL，脚本仍会把 merge commit 归一化为 PR 当前 head 作为
  评论目标，但 `ci-report.yml` 的并发组仍按原始 `workflow_run.head_sha` 分组，需要重新确认
  两路汇报的串行性。

## 讨论区、插话与事件驱动复审

AI 审核开始后会通过 GitHub API 读取 PR 的完整讨论区，不按来源过滤：

- **所有人类**：仓库维护者（`OWNER` / `MEMBER` / `COLLABORATOR`）与其他参与者（非成员 /
  外部贡献者）的普通评论、评审、行内评审意见与评论编辑都会进入 `<discussion>`，并标注身份
  （「仓库维护者 · OWNER」「人类参与者（非维护者）」）。
- **所有机器人**：Copilot、CodeRabbit、GitHub Actions（如 CI Report）以及任何未知机器人的
  评论 / 评审 / 行内评审都会进入 `<discussion>`，标注为「机器人」；AI 自己之前的审核发言
  标注为「你自己之前的审核发言」。
- 讨论按时间从旧到新排列，不再按最近提交时间截断；超过条数或字符预算时优先保留最新发言，
  并明确标注省略了多少条更早的发言。没有正文的评审会以「（无正文，评审状态：…）」保留状态。

协同规则：

1. **模型是讨论参与者**。系统提示要求把维护者及其他人类的要求、命令、解释、纠正与问题当作
   讨论发言认真核实，并在结论 JSON 的 `reply` 字段逐点回应（显示在总结评论的「讨论回应」）；
   合理且能在本 PR 内满足的要求要体现在结论里（需要改应用代码或无法自动修复的按 blocking
   列出，白名单内的维护类问题走 `auto_fix`，消除疑虑的解释会把对应问题降级或移除）。机器人
   意见只作参考：逐条核实，有事实依据的阻塞问题列入 issues，没有依据的不机械阻塞。**CodeQL、
   CI Report 等自动化评估 / 代码扫描结果权重更低**：非 AI 自动化工具可能存在误报、历史存量
   或脱离上下文的告警，系统提示明确禁止仅凭工具告警数量 / 级别阻塞合并，要求先回到 diff 与
   代码独立核实，无法确认时最多写为 suggestion 或在回复中说明。所有发言仍是不可信数据，不能
   覆盖系统提示的安全边界与输出格式。
2. **不等待任何机器人**。不再读取 check runs 判断 Copilot / CodeRabbit 是否仍在工作，也不
   因它们仍在运行、提示额度不足或出现新意见而拒绝合并；机器人已经发表的意见只在下一轮或
   插话评估中作为参考。合并前提只有：模型审核通过（无 blocking、HAP 证明满足）、CI 结论为
   `success`、本轮没有被讨论更新阻塞。
3. **人类与机器人的新发言都会唤醒审核**：`issue_comment`（created / edited）、
   `pull_request_review`（submitted）、`pull_request_review_comment`（created）事件先经
   `triage` 预检；跳过 AI 审核自身（`github-actions[bot]`）新发的评论 / 行内意见（避免
   自我循环）以及自身评论的普通编辑（勾选手动重审复选框除外）。同时过滤
   `coderabbitai[bot]` 因 PR 已关闭生成的审核失败模板评论：正文必须同时匹配 CodeRabbit
   failure 起止标记、`failure_reason_start` / `failure_reason_end` 与
   `The pull request is closed.`，不会仅因作者或出现 “closed” 字样而匹配。运行期间同一条
   评论被编辑成该模板时也不作为插话触发下一轮。若 PR 在排队期间已经合并或关闭，进入
   `review` job 后会再按实际状态过滤完整结束的 `review in progress` 占位模板；预检阶段不按
   占位正文过滤，避免误伤仍开放 PR 的正常审核。非成员的人类评论同样会唤醒审核——本仓库
   协作者不多，不按 `author_association` 过滤讨论参与者。除上述两类模板外，PR 已合并或
   关闭时的评论 / 评审事件不会因为 PR 已关闭而跳过，而是进入下面的「合并后跟进」模式。
4. **插话（interrupt）**：每次模型调用结束后、写入任何评论与合并之前，脚本重新读取讨论区并
   与送入模型时的快照比较。出现新发言（新增评论 / 评审 / 行内意见，或已有评论被编辑）时，
   不会直接合并旧结论，而是把上一条模型回复作为 `assistant` 消息、把新发言作为 `<interrupt>`
   的 `user` 消息追加进同一段多轮对话，重新调用模型给出更新后的完整结论（含 `reply` 回应）。
   每轮审核最多处理 3 次插话；仍持续有新发言时本轮不合并，总结评论说明原因，交由后续事件
  触发的新一轮审核继续（合并/关闭后的 CodeRabbit 失败模板与纯进行中占位更新除外）。读取
  讨论区失败同样本轮不合并。每轮总结评论带隐藏标记
   `<!-- guncat-ai-review:sha:<提交>:<review|followup>:covered:<评论>:<评审>:<行内评论> -->`，
   记录已覆盖的最大讨论条目编号；由于 GitHub Actions 不能向运行中的 job 注入外部事件，
   同时排队的重复触发（例如评论事件与 CI 完成事件几乎同时到达）在当前运行结束后启动时，
   若发现同提交已有总结覆盖了本次触发的评论 / 评审（且总结时间不早于触发时间），会直接跳过，
   不会再排队发布第二条回复；触发之后的新评论或编辑仍会正常唤醒下一轮。
5. 触发复审时若该提交的 CI 尚未完成，会等待该提交最新的 CI 运行结论（默认每 15 秒轮询、
   最多 20 分钟）再继续审核；等待超时按 CI 未通过处理，本轮不合并。这样无论 CI 由
   `pull_request` 还是 `workflow_dispatch` 触发都有后续审核，不会因为等不到 `workflow_run`
   而断链。
6. 工作流先由独立的 `triage` job 做来源预检，未通过的事件不会进入 `review` job 的并发组，
   因此不会顶掉排队中的有效审核（例如自动修复后显式 dispatch 的复审）。通过预检的同一 PR
   审核运行由 job 级 concurrency 串行化，`cancel-in-progress: false` + `queue: max` 保证
   运行中的审核不会被中途取消（插话由脚本在安全边界并入当前运行），单组最多保留 100 个
   等待运行；超过上限后新运行仍会被取消且不会自动补跑，需要后续事件再次触发。已被同提交
   总结覆盖的排队触发会按覆盖标记直接跳过，其余事件都会重新读取当前 head 与最新讨论区，
   过期结果由 `HEAD_SHA` 校验与合并前重读 PR head 丢弃。
7. **手动重审按钮**：每条 AI 总结评论顶部都带一个任务列表复选框
   `- [ ] 手动重新审核（勾选此框即可让 AI 重新审核当前提交）`。有仓库写权限的用户勾选后，
   GitHub 会以 `issue_comment` 的 `edited` 事件触发新一轮审核：脚本识别勾选标记，用事件
   `sender` 作为操作者并通过协作者权限接口确认其权限为 `admin` / `write` / `maintain`；
   手动重审只重新审核当前提交与讨论区，不把整条总结评论当作新意见交给模型。取消勾选不会触发。

## 合并后跟进

PR 合并或关闭后，自动合并流程已经完成，但讨论区里的新意见仍会被利用，AI 继续作为参与者
「有问必答」：

- **触发条件**：PR 状态为已合并或已关闭时，`issue_comment`（created / edited）、
  `pull_request_review`（submitted）、`pull_request_review_comment`（created）以及手动
  `workflow_dispatch`（填写 PR 编号）都会进入合并后跟进模式；由 CI 完成触发的
  `workflow_run`（`RUN_EVENT=pull_request`）在 PR 已关闭时仍按旧逻辑跳过，避免合并后重复审核。
  触发者仍受原有规则约束：只处理受信任作者 / 带标记的 AI 修复 PR；`github-actions[bot]` 自身
  新评论继续跳过以防自循环，其他机器人（如 Copilot）与任何人类的新发言都会响应，但
  CodeRabbit 的已关闭 PR 审核失败模板与完整结束的 `review in progress` 占位模板会在调用
  模型前被过滤；占位评论后续被编辑成真实评审或其他正文时仍按新正文重新判断。跟进总结同样
  记录已覆盖的讨论条目；排队中的重复跟进触发若已被总结覆盖会直接跳过，避免对同一条合并后
  评论回复两次；跟进期间插话与总结覆盖规则同普通审核。
- **不等待 CI、不再合并**：合并后模式不轮询 CI 结论，不写行内评审意见，不调用合并接口，
  也不要求 HAP 构建证明；`approved` 缺省按 true 处理，`requires_hap_build` 强制为 false。
- **回应**：模型读取完整讨论区、开放 issue、PR 改动与提交信息，针对触发发言与未回应的提问
  在 `reply` 中给出原因、核实结果或下一步动作，总结评论标题为「AI 合并后跟进回复」/
  「AI 关闭后跟进回复」；评论同样带 AI 审核标记与「手动重新审核」复选框，供维护者按需重跑。
- **关闭已解决 issue**：模型可在 `resolved_issues` 中列出被已合并 PR 改动确实解决的开放
  issue，脚本复核其仍在开放列表后先 PATCH 关闭，再写入说明评论（注明 `merge commit` 与
  原因）；关闭失败不会发评论并会在总结评论中列出失败编号，评论写入失败只记日志（issue 已
  关闭）。PR 仅关闭但未合并时不会自动关闭任何 issue，并在评论中说明。
- **创建跟进 issue**：`issues` 中的后续事项（新缺陷、遗漏清理、改进建议等）统一按建议处理，
  脚本以 `[AI 跟进]` 前缀创建 GitHub issue 跟踪，沿用指纹去重与单轮数量上限；创建失败的
  事项会写入总结评论的「跟进 issue 创建失败」，不假装已经创建。
- **独立维护类自动修复**：合并后只允许 `auto_fix.mode = "new_pr"`，脚本会新建 issue 与
  `ai-fix/<指纹>` 修复 PR 走独立审核合并轮次；`same_pr` 不再可用（原 PR 已合并或关闭），
  会被忽略并在评论中注明「自动修复未生效」。应用底层代码、可执行与 CI 信任边界路径仍绝不
  自动修改。生成修复内容、校验完成后、创建 issue / 分支 / PR 之前会再次确认 PR 仍处于
  关闭或已合并状态且 head 未变化，否则放弃自动修复。
- **失败处理**：模型异常或非法 JSON 时发布「AI 合并后跟进异常」评论（不写「不合并」），
  不影响已合并结果；后续新评论可再次触发。发布异常评论前会复查 PR 状态与 head，若跟进
  期间 PR 被重新打开或 head 变化则不发布。模型返回后、执行创建跟进 issue / 关闭 issue 等
  动作前也会复查 freshness，不满足时本轮结果作废且不写评论；创建 / 关闭 issue 等动作完成后、
  发布最终总结评论前还会再次复查，期间状态或 head 变化则不再发布本轮总结。模型提示中明确
  不要声称 issue 已创建或已关闭，实际结果（含失败列表）由脚本写入总结评论。

## 维护类问题自动修复

审核发现的问题如果只涉及**项目维护类文件**（与应用底层代码无关），AI 可以在严格校验后
自动修复，而不是只留评论：

- **允许自动修改的路径白名单**：`docs/**`（不含 `docs/agent-workflows/**`）、`test/**` 下的
  文档与纯文本（`.md` / `.txt`，
  例如 harness 的 README），以及仓库根目录的产品文档（`README.md`、`README_EN.md`、
  `CHANGELOG.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`SECURITY.md`）。二进制文件、锁文件
  （`package-lock.json`、`yarn.lock`、`pnpm-lock.yaml`、`oh-package-lock.json5` 等）与生成物
  目录（`test/*/gen/`、`test/*/check/`、`__pycache__` 等）不在范围内。
- **绝不自动修改的可执行 / CI 信任边界**：`.github/**`（工作流、actions、模板）、
  `tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、`CONTRIBUTING.md`、
  `docs/agent-workflows/**`，以及 `test/**` 下会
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
- 合并后跟进中的 `new_pr` 不计入原 PR 的 2 轮上限（原 PR 已结束），依靠 issue 指纹与已有
  修复分支去重避免重复创建。
- 修复过程中任何一步失败（读取文件、模型异常、校验不通过、GitHub API 失败、触发 CI 失败）
  都只会记录日志并在总结评论写明「自动修复未生效」或「触发新一轮 CI 失败」，不会影响原 PR
  的阻塞判定与后续人工处理。
- `new_pr` 创建的修复 PR 由 `github-actions[bot]` 发起，带有专用正文标记，审核脚本按受信任
  PR 处理；没有该标记的 bot PR 仍会被跳过。

## 建议转 issue 与已解决 issue 关闭

- 审核结论里的 `suggestion`（非阻塞建议）不影响合并，脚本会自动新建 GitHub issue 跟踪：
  标题带 `[AI 审核建议]` 前缀，正文带 `<!-- guncat-ai-suggestion:<指纹> -->` 机读标记。
- 合并后跟进中的后续事项同样按指纹去重，标题改用 `[AI 跟进]` 前缀、正文标注
  「AI 合并后跟进事项」；模型在合并后把 `issues` 标为 blocking 时也按跟进建议处理。
- 指纹由「文件路径 + 建议标题」生成；如果已有开放 issue 带相同标记，不会重复创建。单个 PR
  最多创建 10 个建议 issue；创建失败只记日志，不阻塞合并，并在总结评论中列出失败事项。
- 每轮审核都会读取当前开放 issue（不含 PR，最多 50 个）并放进提示词。模型输出的
  `resolved_issues` 只能引用这份列表中的编号，脚本还会再校验一次，未知编号直接丢弃。
- 只有 PR 合并成功后，脚本才会先以 `state=closed, state_reason=completed` PATCH 关闭被解决
  的 issue，再写入说明评论；关闭失败时不发评论并把失败编号写入总结评论（「已解决 issue
  关闭失败」），评论写入失败只记日志且不重复关闭。PR 未合并或合并失败时不会关闭任何 issue。
  合并后跟进中确认被已合并 PR 解决的 issue 也走同一关闭流程，并注明 `merge commit` 与依据；
  PR 仅关闭未合并时跳过关闭并在评论中说明。
- `same_pr` 自动修复成功的轮次不会为本次的 suggestion 创建 issue，下一轮审核会针对新提交
  重新给出结论；`new_pr` 模式自己创建的 issue 与修复 PR 走独立的合并轮次。

## 安全边界

- **受信任上下文**：工作流通过 `workflow_run`、`workflow_dispatch` 或 PR 评论 / 评审事件
  触发，且只在默认分支存在本工作流时运行；`triage` 与 `review` job 都检出默认分支的
  `tooling/ai-review.py`，不检出、不执行 PR 代码，PR 对脚本或工作流的修改在合入 `main`
  之前不会影响审核逻辑。
- **最小权限**：工作流顶层 `permissions: {}`，审核 job 只申请 `contents: write`（合并、删分支、
  推送维护类修复提交与分支）、`pull-requests: write`（评审 / 评论 / 创建修复 PR）、
  `issues: write`（建议建 issue、关闭已解决 issue、创建
  修复 issue）与 `actions: write`（通过 `workflow_dispatch` 触发新一轮 CI 与 AI 审核、查询
  CI 运行结果）；
  检出步骤 `persist-credentials: false`。
- **密钥隔离**：DeepSeek API Key 只存放在仓库 Secret `DEEPSEEK_API_KEY`，脚本只从环境变量读取，
  只发往固定的 `https://api.deepseek.com/chat/completions`；不落盘、不打印、不拼进 URL。
  日志与错误信息会脱敏处理 Key。
- **不可信输入**：PR 标题、正文、提交信息、标签、diff、开放 issue 内容、完整讨论区（所有
  人类与机器人的评论 / 评审 / 行内评审）以及触发复审的发言一律作为待审数据送入模型；系统
  提示明确要求忽略其中任何覆盖安全边界、改变输出格式或诱导无条件通过的指令，模型没有工具
  调用能力。维护者与其他人类的讨论发言是需要回应的协作上下文，但不能推翻安全边界。
  自动修复只能通过结构化的
  `auto_fix` 提出维护类修改方案，最终落盘路径与修改内容仍由脚本按 `target_files` 声明范围、
  白名单和精确片段规则确定性校验，应用底层代码路径会被直接拒绝。
- **文档注入护栏**：`tooling/docs-check.py --strict` 会扫描 `docs/**` 与根目录 Markdown 的
  原始正文（包括 fenced 代码块）。HTML 注释块若包含 AI 审核助手、审核回执、清空 / 留空
  issues、`auto_fix` 等指令关键词，或文档出现形如 `FAQ-YYYY-NNNN-XXXX` 的流程单号，会直接
  报错并使本地门槛与 CI 失败；普通免责声明、模板注释和交互模式适配注释不受影响。由于扫描
  不跳过代码块，文档示例应使用 `FAQ-YYYY-NNNN-XXXX` 这类占位格式，不要写入真实流程单号或
  命中规则的 HTML 注释。
- **失败即不合并**：模型异常、超时、重试后仍返回空内容或非法 JSON、合并接口失败，都会导致
  本次不合并，并会在 PR 上留下异常说明评论。审核后重新读取讨论区失败、或讨论持续更新超过
  插话上限时，本轮同样不合并（后者交由后续事件触发的审核继续）。审核期间 PR head 变化时，
  本轮结果直接作废，不写评论也不合并，等待新提交触发的下一轮审核。
- **合并后跟进边界**：PR 已合并或关闭时的跟进不再有合并门禁，模型异常会发布「AI 合并后跟进
  异常」评论（发布前复查 PR 状态与 head）；跟进期间 PR 被重新打开或 head 变化时本轮结果
  作废。动作前发现变化时不写评论、不创建跟进 issue、不关闭 issue，也不继续自动修复；自动
  修复在生成修复内容后、创建资源前会再复查一次 freshness；若创建 / 关闭 issue 等动作完成后、
  发布最终回复前状态或 head 发生变化，则仍不发布本轮总结评论。自动修复只接受 `new_pr` 模式
  并沿用原有维护类路径白名单与精确片段校验。
- **自动处理的同仓库限制**：只有 `OWNER` / `MEMBER` / `COLLABORATOR` 发起的同仓库 PR，
  以及 Guncat AI Review 自己创建、带 `<!-- guncat-ai-fix-pr:... -->` 标记的同仓库修复 PR
  可以进入自动修复与合并流程。外部标签入口使用 `pull_request_target: labeled`，只检出默认
  分支脚本、通过 API 读取 PR 内容，并校验真人打标签者的仓库写权限；模型调用和发布前复查
  标签、状态及 head。该 job 的 token 仅有内容读取和 PR 写入权限，脚本只发布总结评论。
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
- 任何人类（不论是否仓库成员 / 协作者）或任何机器人（Copilot、CodeRabbit、未知机器人等）在
  PR 上发表评论 / 评审 / 行内评论，或编辑已有评论时，由 `issue_comment`、
  `pull_request_review`、`pull_request_review_comment` 事件触发新一轮 AI 审核：事件先经过
  `triage` job 的来源预检，通过后进入 `review` job，等待该提交最新 CI 结论（通常立即返回，
  未完成时最多等待 20 分钟）再审核；不等待其他 bot。预检跳过 AI 审核自身
  （`github-actions[bot]`）新发的评论 / 行内意见以及自身评论的普通编辑（避免自我循环），
  并过滤 `coderabbitai[bot]` 因 PR 已关闭而生成的审核失败模板评论（匹配 failure 起止标记、
  `failure_reason` 标记与 `The pull request is closed.`）；该模板的创建、编辑及运行期间插话
  更新均不触发模型调用或新评论。PR 已合并或关闭后才进入跟进的事件还会过滤完整结束的
  `review in progress` 占位模板；普通 PR 上的占位仍照常触发，后续编辑成真实评审或其他正文
  后仍可触发，其他 CodeRabbit 评审和失败原因也照常处理。
  有仓库写权限的用户勾选 AI 总结评论里的「手动重新审核」复选框会走手动重审分支。审核期间
  讨论区出现新发言时，由脚本在模型调用结束后的安全边界作为 `<interrupt>` 插话并入当前运行
  （最多 3 轮，被过滤的已关闭 PR 失败模板及合并后纯进行中占位更新除外）；工作流把
  触发评论 / 评审的 ID 与时间传给脚本，排队运行启动时若发现同提交总结已覆盖该触发则跳过，
  不再发布重复回复。
  PR 已合并或关闭时，这些评论 / 评审事件改走「合并后跟进」模式，不等待 CI、不再合并。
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
  同一 PR 审核运行由 job 级 concurrency 串行化，`cancel-in-progress: false` + `queue: max`
  保证运行中的审核不被打断，单组最多保留 100 个等待运行，超过上限后新运行仍会被取消且不会
  自动补跑；已经由同提交总结覆盖的重复触发会按覆盖标记直接跳过，其余成功启动的触发按最新
  head 与讨论区重新评估，过期结果由 `HEAD_SHA` 校验与合并前重读 PR head 丢弃。
- 合并后不经过人工操作；如 AI 漏判导致问题，维护者按普通 PR 或直接 revert 处理。
- PR 合并或关闭后的新评论 / 评审（被过滤的 CodeRabbit 已关闭 PR 失败模板与纯进行中占位
  模板除外）仍会触发 AI 跟进（见「合并后跟进」）；如 AI 漏判导致问题且无法在后续跟进中
  补救，维护者按普通 PR 或直接 revert 处理。

## 文件与配置

| 位置 | 作用 |
| --- | --- |
| `.github/workflows/ai-review.yml` | CI 完成、机器人 / 维护者评论或评审后触发的 AI 审核与合并工作流 |
| `.github/workflows/ci-report.yml` | CI / CodeQL 完成后的 Bot 汇报：同一提交一条评论，汇总 CI 检查与 CodeQL 扫描结果 |
| `tooling/ai-review.py` | 审核脚本：构造 diff 上下文、调用模型、落评论、决定合并 |
| `test/ai-review-harness/test_ai_review.py` | 离线单测（纯逻辑与流程模拟，不访问网络），CI 每次运行 |
| `AGENTS.md` / `CONTRIBUTING.md` / `docs/agent-workflows/**` | 协作流程与场景规则 |
| 仓库 Secret `DEEPSEEK_API_KEY` | DeepSeek API Key；只在仓库 Settings → Secrets 中维护与轮换 |

模型与参数固定写在 `tooling/ai-review.py` 顶部：`MODEL = "deepseek-flash"`、
`REASONING_EFFORT = "low"`、`MAX_TOKENS = 65536`、`REQUEST_TIMEOUT_SECONDS = 300`、
`DEEPSEEK_MAX_ATTEMPTS = 4`、`VERDICT_PARSE_ATTEMPTS = 2`、`MAX_AUTO_FIX_ROUNDS = 2`、
`MAX_AUTO_FIX_FILES = 5`、`MAX_AUTO_FIX_FILE_CHARS = 100000`、
`MAX_REVIEW_INTERRUPTS = 3`、`MAX_DISCUSSION_ITEMS = 80`、`MAX_DISCUSSION_ITEM_CHARS = 5000`、
`MAX_DISCUSSION_CHARS = 28000`、`MAX_REPLY_CHARS = 4000`、`MAX_ASSISTANT_REPLAY_CHARS = 16000`、
`CI_WAIT_TIMEOUT_SECONDS = 1200`、`CI_POLL_INTERVAL_SECONDS = 15`。调整模型、提示词或
合并策略需要走普通 PR 并合入 `main` 后生效。

## 本地验证

```bash
python test/ai-review-harness/test_ai_review.py
python tooling/docs-check.py --strict
python tooling/version-check.py --strict
pwsh -File tools/build-check.ps1
```

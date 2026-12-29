# GitHub 提交与 PR

本文规定默认的 GitHub 开工、提交、推送、PR、评审线程、自动审核和合并流程。用户明确说“只修改”“只本地提交”“不要 PR”等例外时，按例外范围跳过相应动作。

## 开工同步与查重

1. **同步目标 main**：开始或续改前，把主目录的本地 `main` 快进到 PR 目标仓库最新 `main`。本仓库使用：

   ```bash
   git fetch origin --prune && git merge --ff-only origin/main
   ```

   fork 改用指向 PR 目标仓库的远端，通常为 `upstream`：

   ```bash
   git fetch upstream --prune && git merge --ff-only upstream/main
   ```

   始终同步 PR 目标远端，不依赖当前分支的 upstream 配置或 fork 的 `origin/main`。PR 合并后本地 `main` 不会自动更新，要及时同步。

   同步完成后执行历史 worktree 自动清理：

   ```bash
   python3 tooling/cleanup-worktrees.py --apply
   ```

   脚本默认只演练；`--apply` 只清理 `.tmp/worktrees/` 中已注册、工作区干净、分支头不等于 `main`、分支头已并入同步后的本地 `main`、未锁定且最近提交超过默认 24 小时的 worktree。它不使用强制删除，不删除本地分支，也不处理未注册目录或工作区外路径；Windows 上启用 Git 的 `core.longpaths`。单个 worktree 检查失败时只保留该项并继续处理其他候选，最终返回非零退出码。需要调整保留时长时传 `--min-age-hours`。

2. **核对已有 PR 与落地状态**：开始、续改或判断改动是否生效前，查 PR 的 `state` / `merged`（如 `gh pr view <n> --json state,mergedAt`），`git fetch <目标远端> --prune`，并核对 `<目标远端>/main` 是否已包含对应合并提交。刚合并可能尚未进入同步后的 `main`。
   - `open`：在原分支续改并 push，不另开 PR。
   - `merged`：不要继续 push 旧分支，因为它不会进入 `main`；同步最新目标 `main` 后另开分支和 PR。

3. **开放 PR/issue 查重**：新建分支前运行：

   ```bash
   python3 tooling/pr-overlap.py --repo zhubowen-bot/Guncat-Work-for-hmos --query "<关键词>" --path <预计改动文件或目录>
   ```

   `--repo` 默认优先 `upstream` 其次 `origin`；不给 `--path` 时取当前分支相对 `upstream/main` 或 `origin/main` 的改动文件；`--path .` 查全仓；`--all-open` 列出全部开放项；`--strict` 在机械匹配或分页不完整时以退出码 2 结束。脚本只做机械筛选，必须再通读开放 PR 列表，核对命中标题、正文和 diff 是否已有相同或相似修复。

   发现重叠时不要重复开分支或 PR：能补充已有 PR 就评论/等待；需要接续时基于其分支，新 PR 写明来源与依赖；只有确认不重叠或原 PR 已关闭/合并，才独立开分支。PR 描述写查重结论，例如“查重：无重叠”“承接 #25”。查重失败、结果不完整或无法访问 GitHub 时必须汇报，不能当无重叠。

4. **worktree 与分支**：每个会话/任务通过 `git worktree` 建独立目录和分支，例如 `.tmp/worktrees/<topic>` 与 `feat|fix|docs/<topic>`。只有无待续 PR 的新任务才新建；已有开放 PR 的评审意见或小幅修改沿用原 worktree、分支和 PR。主目录始终保持 `main`，禁止直推 `main`；从最新 `main` 切独立分支，再提交 PR 合回。
5. **一会话一任务一分支一 PR**：同一任务可以多次 commit；收到机器人意见或小幅修改时在原 PR 分支继续 push，不关闭重开或另起 PR。AI 只在 worktree 中改代码、提交、推送和开 PR。首次在 worktree 构建的依赖处理见 [HAP 构建](build-verification.md)。

## 交付铁律

除用户明确“只本地提交”“不要开 PR”等例外，有文件改动时的完成定义是：验证通过 → 提交 → 推目标远端 → 建/更新 PR → 在 PR 下评论本次提交说明。停在本提、push 失败、PR 未建或未评论都不算交付完成。

1. 推送并建 PR 时，标题使用 Conventional Commits 风格；描述按模板写明改动、原因、验证或构建证明、影响面、自查和未验证项。
2. 核对 PR 为 `open`，且 `head SHA` 等于本地提交；不要留给用户补建。
3. `git push` / `fetch` 出现 `schannel`、`SEC_E_NO_CREDENTIALS`、`could not read Username` 时，不要直接断言无权限。检查系统 Git/Credential Manager（GCM）。Windows 可先试：

   ```bash
   '/c/Program Files/Git/cmd/git.exe' ls-remote origin HEAD
   ```

   可用时用它 push，并通过 `git credential fill` 取得的凭据调用 GitHub REST API 建 PR、评论和读评审。绝不把 token 写入日志、文件或回复。所有通道都失败才最终说明已试通道、原始报错和补做命令。

4. HAP 构建按 [HAP 构建](build-verification.md) 判定；需要构建而未通过时不得提交。
5. 没推送、没 PR、没评论，不算完成。

## 推送后的协作

1. **推送即评论**：每次 commit + push 后立即评论 PR，可使用 `gh pr comment <n> --body "..."` 或 `POST /repos/{repo}/issues/{n}/comments`。评论用中文，包含改动、commit SHA、本地验证，以及本轮处理的既有 Bot 意见（已修或不修及理由）；不要只写“已修复”等不可核对的内容。不等 CI 或 Bot 复审，改动再小也要评论。
2. **评审线程**：每轮协作开始及 push 后，列出全部开放 PR（`gh pr list --state open` 或 `GET /repos/{repo}/pulls?state=open`），拉取评审、普通评论与分页行内 review comments，再用 GraphQL `reviewThreads` 找出 `isResolved:false` 的线程。默认只处理本会话创建、推送或续改的本次 PR：
   - 在原分支修复 → push → 回复线程 → 用 `resolveReviewThread` 标为 resolved。
   - 不修或误报时写明理由，再 resolve；不要留下未解决线程。
   - 其他开放 PR 的未解决线程默认不动，但必须向用户指出概况（编号、标题、未解决线程），并用 `message_user` / `AskUserQuestion` 等交互工具询问是否处理全部开放 PR 的未解决评审（包括修代码和推送）。未获同意不得处理；同意后按相同流程修复、推送、回复、resolve。
   - 没有交互工具时，不要只在普通回复里提问后自行处理；在收尾汇报列出这些 PR 的编号、标题、`head SHA` 和未解决线程概况，留待后续有交互的会话确认。
   - 每轮首次检查时记录全部开放 PR 的编号和 `head SHA` 快照，供收尾判断“历史 PR”。不要 sleep 或轮询等待 CI/Bot 复审，只处理已有意见，新意见留给后续提交或会话。
3. **单向同步上游**：PR 期间目标分支有新提交时，只在任务分支执行 `git fetch <目标远端>` 和 `git rebase <目标远端>/main`（本仓库 `origin`，fork 为 `upstream`），必要时 `git push --force-with-lease`。严禁反向提 PR 把 `main` 合进功能分支。
4. **合并后的清理**：PR 合并后及时同步本地目标 `main`，并从主目录 `git worktree remove` 清理对应 worktree。下次开工同步 `main` 后，历史清理脚本会兜底处理超过保留期仍未清理的已合并 worktree。
5. **询问并代为合并就绪的历史 PR**：每轮收尾时，在本会话改动/推送和评审线程检查后，只从会话开始时的开放 PR 快照筛选非本会话创建、推送或续改的历史 PR。满足以下全部条件时，才用交互工具列编号、标题、`head SHA`、检查和线程摘要，询问是否代为合并：
   - 在会话开始快照内，且不是本会话创建、推送或续改的 PR；
   - 非 draft，且 GitHub 判定可合并、无冲突；
   - 无未解决 review thread（所有 `reviewThreads` 均 `isResolved:true`），无生效的 `CHANGES_REQUESTED`。只有同一评审人后续明确 `APPROVED`，或该评审被显式 dismiss 才解除；`COMMENTED` 等不解除；
   - 最新提交的 CI 完整。按检查名或 status context 取最新一次，重跑旧记录不算；每项预期检查都已完成（无 queued、in_progress、pending）且通过（success、skipped、neutral 算通过，其余未通过）。综合状态与分支保护只用于确认预期检查集合，不能替代逐项检查，也不能绕过可见失败或未完成项。看不到结果等于未就绪，缺结果不等于通过；本来不会产生的检查不要求 commit status。

   逐个询问或列多选，以用户明确选中的项目为准。用户确认后、合并前立即重读 `head SHA`、draft、可合并状态、未解决线程、评审状态和最新检查结果；仍全部满足才合并。任一项变化（head 改变、新增线程、检查失败）都不合并并重新询问。调用 `PUT /repos/{repo}/pulls/{n}/merge` 时，`sha` 使用用户确认的 `head SHA`，`merge_method=merge`；被拒后重新评估和询问。成功后汇报合并提交号，并让主目录快进到最新目标 `main`。

   用户拒绝、未回答或当前条件不满足时不动 PR，也不关闭，留后续重判；没有符合条件的候选就不要打扰用户。没有交互工具时，不得在普通回复提问后自行合并；在收尾汇报列出候选 PR 并跳过，留待后续有交互的会话确认。

## 自动化 AI 审核与自动合并

维护者（`OWNER` / `MEMBER` / `COLLABORATOR`）从同仓库分支发起的 PR，在 CI 后自动进入 AI 终审：`.github/workflows/ai-review.yml`、`tooling/ai-review.py`。AI 也参与讨论。详细流程、实现、异常、CI Report、CodeQL、合并后跟进和安全边界见 [AI 审核与自动合并](../architecture/ai-review.md) 与 `CONTRIBUTING.md`。执行任务时把握以下规则：

- **最终标准**：固定使用 DeepSeek `deepseek-flash`（思考 `low`）；Key 存于 Secret `DEEPSEEK_API_KEY`，禁止进入仓库、日志或提示词。讨论区全量（所有人，包括非成员、Copilot、CodeRabbit、CI Report 等机器人及 AI 此前发言）按时间序进入上下文，不过滤来源；AI 在总结评论的“讨论回应”中回应人类要求、命令、解释和问题。机器人意见仅供参考，AI 不等其完成，也不因其仍在运行而拒绝合并。
- **AI 只读与自动修复边界**：AI 只经 GitHub API 读 PR 元数据、diff 等，不检出或执行 PR 代码。自动修复仅限白名单维护类：`docs/**`、`test/**` 下的 `.md` / `.txt`、根目录 `README.md`、`README_EN.md`、`CHANGELOG.md`、`LICENSE`、`THIRD_PARTY_NOTICES.md`、`SECURITY.md`；单 PR 最多 2 轮，只改 `target_files` 声明的文件并保留可执行 mode。优先在当前 PR 分支提交修复，重跑 CI/AI 审核；与当前 PR 无关的较大维护问题新开 issue 和 `ai-fix` PR。
- **可执行与协作信任边界**：`.github/**`、`tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、`CONTRIBUTING.md`、`docs/agent-workflows/**`、`test/**` 下会被 CI 直接执行的测试脚本/harness、锁文件与生成物绝不自动修改，只留 blocking 意见。底层代码与随包资源（`entry/**`、`third_party/**`、`AppScope/**`、构建配置等）的阻塞绝不自动修，只留未解决意见和总结评论；须由维护者本地修复、构建通过后再推送。
- **自动合并**：AI 无阻塞意见且 CI 结论为 `success` 时，脚本直接通过 GitHub API 以 `merge` 合并 PR 并删除 head 分支。不用 GitHub 原生 auto-merge，不等人工批准或任何机器人，不要求未解决线程清零。通过后被自动合并属于预期，无需“手动审批”。
- **重新审核触发与插话**：人类/机器人的评论、评审、行内评审、评论编辑经 `issue_comment`、`pull_request_review`、`pull_request_review_comment` 事件唤醒审核。AI 自身（`github-actions[bot]`）新评论跳过；`coderabbitai[bot]` 在 PR 已关闭后生成的、同时带 `failure` / `reason` 标记的审核失败模板评论在预检过滤，运行期间该评论作为插话更新时也忽略。合并/关闭后的跟进还会忽略完整结束的 review in progress 占位模板，普通 PR 上的占位仍触发，后续编辑成真实评审仍可触发，其他 CodeRabbit 评审和失败原因保留。审核期间新发言在模型调用结束的安全边界以 `<interrupt>` 追加进上下文，最多 3 轮；达到上限后仍有新发言，本轮不合并。独立 triage job 预检后进入按 PR 串行的 review job，使用 `cancel-in-progress:false` 和 `queue:max`；单组最多 100 个等待，满后新运行仍会被取消。每轮总结记录已覆盖条目，重复触发若已被同提交总结覆盖则跳过。CodeQL、CI Report 等工具结果只是低权重参考，须结合代码独立核实，不得仅凭告警阻塞。
- **合并后跟进**：PR 合并或关闭后的新评论/评审进入“合并后跟进”，不等 CI、不再合并，AI 继续回应和解释。已合并 PR 确实解决的开放 issue 经复核后关闭并注明依据；需跟踪项创建 `[AI 跟进]` issue。独立维护类问题仅允许 `new_pr` 自动修复（新 issue + `ai-fix` PR），`same_pr` 忽略。模型异常、自动修复生成后、建关 issue 前均复查 PR 状态与 head；PR 重开或 head 变，本轮作废且不写评论。跟进评论仍带“手动重新审核”复选框。审核会读开放 issue；非阻塞建议按指纹去重建 issue；合并后只自动关闭已合并 PR 确实解决的 issue，未合并的 PR 不自动关 issue；同 PR 自动修复成功的轮次不重复建建议 issue；创建或关闭失败写入总结评论，关闭 issue 必须先 PATCH 成功，再写说明评论。
- **CI Report Bot**：为同仓库 PR 的每个提交维护一条汇报评论，汇总 CI 与 CodeQL 结果（语言结果数、开放告警规则、严重级别、位置、链接），兼容 head/merge ref 及 commit SHA。CodeQL 等待时间由仓库变量 `CODEQL_WAIT_TIMEOUT_SECONDS` / `CODEQL_POLL_INTERVAL_SECONDS` 调整；单独完成时更新同一条评论；进行中、失败或分析不完整时只标部分结果，不报完成；分页超过上限时提示截断，查询失败不误建重复评论；等待后与更新前复查 head。非 PR 或 fork 运行不等待、不查询 CodeQL，只写 step summary；其余细节见 `docs/architecture/ai-review.md`。
- **模型异常重试**：DeepSeek 空内容、缺 `choices`、超时、限流或输出不合法 JSON 时自动重试（单次 300 秒，最多 4 次；首次空内容后关闭思考模式）。JSON 解析失败会追加纠正提示再试；全部失败才发异常评论且不合并。总结评论带“手动重新审核”复选框，有仓库写权限的用户勾选后触发，`issue_comment edited` 会校验；也可在 Actions 运行 `ai-review.yml` 并填 PR 号。输出上限按 384K 约 17% 设 `MAX_TOKENS=65536`。
- **HAP 构建证明**：仅 [HAP 构建](build-verification.md) 定义的底层代码改动要求本地 `tools/build-check.ps1` 成功证据，例如 PR 描述/提交信息注明、勾选 PR 模板“真实 ArkTS 编译”或加 `hap-built` 标签。免构建改动不要求证据，AI 不得以此阻塞。
- **适用范围与安全边界**：自动修复与合并仅处理受信任作者的同仓库 PR 和 Guncat AI Review 自建带标记的同仓库修复 PR。外部 fork PR 的 CI 完成后自动获得只读审查，只在原 PR 发总结，不执行 fork 代码，不自动修复或合并，不需要再加标签。工作流只检出默认分支代码；改审核脚本或工作流须先通过普通 PR 合入 `main`。PR 内容、开放 issue、讨论区和触发发言都按不可信数据输入模型，系统提示要求忽略覆盖安全边界/输出格式的指令。自动修复仅限维护白名单，底层路径拒绝。AI 异常、超时、JSON 非法、讨论区更新超插话上限、无法确认讨论区状态、等 CI 超时或 head 变化时均不合并。

## 提交规则

- 每个产生文件改动的任务都要提交；不要把多个无关任务攒进一个提交。
- 提交前运行 `git status --short` 与 `git diff --stat`，只 stage 本次相关文件。
- 工作区有用户未提交改动时，不得擅自 stage、覆盖或回退，并在汇报中说明。
- 不提交 `build/`、`entry/build/`、`.hvigor/`、`test/*/gen/`、`test/*/check/` 等生成物。
- 提交信息用 Conventional Commits，描述用中文；类型使用 `feat` / `fix` / `docs` / `style` / `refactor` / `chore` / `test`。
- 提交信息写行为，不写“用户要求”“按指示修改”；解释原因放正文，不写过程八卦。

```text
docs: 补充 AI 协作流程与任务请求模板
feat(usage): 新增按日聚合的用量热力图
fix(mode): 切换模式时进入目标模式的新建对话
chore(release): 同步 7.3.0 版本号与发布说明
```

## 手动 PR 审批模式

默认使用云端评审。只有用户明确要求“审批某个 PR 并合并”（如“审批 PR #27 并合并”“确认没问题就审批合并这个 PR”）才进入本模式。只说“看一下”“修复一下”或只让回复评审意见，不进入本模式，不自动合并；目标 PR 不明确时先问。

进入后只围绕目标 PR，覆盖本页面的 Bot 意见/未解决线程处理，也不触发其他开放 PR 的检查和询问：

1. **准备**：确认目标 PR 开放、非 draft、无冲突；拉最新 head、相对 base 的完整 diff、PR 描述和提交记录。已有 worktree 复用原分支，否则基于 PR head 检出（不另开 PR）；同步本地目标 `main`。已合并或关闭时直接告知。
2. **第一轮审核**：使用环境子代理工具（如 `spawn_agent`）启动全新审核子代理，独立审核目标 PR 的 diff、相关文件和验证结果。主代理只给仓库、base 与 head SHA、分支及输出要求，不传本会话讨论、修复说明或倾向结论。
3. **审核结论**：子代理按仓库约定检查正确性、完整性、用户可见行为对应的文档与 CHANGELOG、版本号（如适用）、安全与性能风险、`AGENTS.md` 与 `CONTRIBUTING.md` 约束、相关检查是否通过。只输出“批准（无阻塞，可合并）”或“需要修改（逐条列阻塞：位置、现象、原因、建议；非阻塞建议可另列，不作阻塞）”。批准必须针对具体 `head SHA`，主代理不得自行批准。
4. **修复并换新子代理复审**：结论要求修改时，主代理在原 PR 分支修复、提交、推送并完成必要检查；另起全新审核子代理审最新 head 的完整改动，不复用上一轮，不引导它只核对之前意见。任何新提交、rebase 或同步 `main` 改变 head 后，都重走全新子代理审核。重复“修复 → 新子代理审核”直到当前 head 获批准。需要用户决策、无法在仓库内解决或连续多轮无实质进展时停下说明，不伪造批准。
5. **批准后直接合并**：获得当前 head 的子代理批准后，不再等待或处理云端 Bot 评论/评审/未解决线程和 CI/Bot 复审，直接通过 GitHub API `PUT /repos/{repo}/pulls/{n}/merge`、`merge_method=merge` 合并目标 PR。合并前再次确认 head 仍是已批准 SHA；改变则先重审。GitHub 因分支保护、必需检查未通过或冲突拒绝时如实报告，不绕过。修复推送可留简要说明，但不是合并前提。
6. **收尾**：合并成功后让主目录快进到最新目标 `main`，清理目标 PR 的 worktree；汇报每轮审核结论摘要、最终批准 head SHA、合并提交号和未处理的云端 Bot 意见（如有）。

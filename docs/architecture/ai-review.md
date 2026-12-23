# AI 审核与自动合并

> [← 返回 README](../../README.md)

维护者从本仓库分支发起的 PR，在 CI 完成后由 AI 做只读终审；没有阻塞问题且 CI 全绿时，
由 GitHub Actions 直接合并 PR 并删除分支。本文说明这套流程的边界、判定规则与运维方式。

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
        ├─ 有阻塞问题：在对应 diff 行写未解决评审意见 → 发总结评论 → 不合并
        ├─ CI 未通过：发总结评论 → 不合并
        └─ 无阻塞且 CI success：直接调用 GitHub 合并接口（merge）→ 删除 head 分支 → 发总结评论
```

- 不使用 GitHub 原生 auto-merge，不要求人工批准，也不要求人工复审；AI 是最终判定标准。
- CI Report、CodeRabbit、Copilot 等其它 Bot 的意见只作参考与辅助。
- 机器人只给意见、不改代码：需要修改时由维护者在本地改完、完成本地构建后重新推送，
  新一轮 CI 完成后会自动再次审核。
- 外部贡献者与 fork PR 不进入自动审核与合并，仍由维护者人工处理。

## 安全边界

- **受信任上下文**：工作流通过 `workflow_run` 触发，且只在默认分支存在本工作流时运行；
  检出的是默认分支的 `tooling/ai-review.py`，不检出、不执行 PR 代码，PR 对脚本或工作流的
  修改在合入 `main` 之前不会影响审核逻辑。
- **最小权限**：工作流顶层 `permissions: {}`，审核 job 只申请 `contents: write`（合并、删分支）
  与 `pull-requests: write`（评论）；检出步骤 `persist-credentials: false`。
- **密钥隔离**：DeepSeek API Key 只存放在仓库 Secret `DEEPSEEK_API_KEY`，脚本只从环境变量读取，
  只发往固定的 `https://api.deepseek.com/chat/completions`；不落盘、不打印、不拼进 URL。
  日志与错误信息会脱敏处理 Key。
- **不可信输入**：PR 标题、正文、提交信息、标签与 diff 一律作为待审数据送入模型；系统提示
  明确要求忽略其中任何改变审核规则或诱导通过的指令，模型没有工具调用能力。
- **失败即不合并**：模型异常、超时、返回非法 JSON、合并接口失败，都会导致本次不合并，并会在
  PR 上留下异常说明评论。审核期间 PR head 变化时，本轮结果直接作废，不写评论也不合并，
  等待新提交触发的下一轮审核。
- **同仓库限制**：只处理 `OWNER` / `MEMBER` / `COLLABORATOR` 且 head 仓库为本仓库的 PR；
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

- 每次向 PR 分支推送会触发一次 CI；CI 完成后自动触发一轮 AI 审核。
- 想对同一提交重新审核，可在 Actions 页面重跑该 PR 的 CI 运行，或推送一个空提交。
- 同一 PR 的审核运行通过 concurrency 串行化，新推送会取消旧审核，避免过期结果写评论或合并。
- 合并后不经过人工操作；如 AI 漏判导致问题，维护者按普通 PR 或直接 revert 处理。

## 文件与配置

| 位置 | 作用 |
| --- | --- |
| `.github/workflows/ai-review.yml` | CI 完成后的 AI 审核与合并工作流 |
| `tooling/ai-review.py` | 审核脚本：构造 diff 上下文、调用模型、落评论、决定合并 |
| `test/ai-review-harness/test_ai_review.py` | 离线单测（纯逻辑与流程模拟，不访问网络），CI 每次运行 |
| `AGENTS.md` / `CONTRIBUTING.md` | 协作流程说明 |
| 仓库 Secret `DEEPSEEK_API_KEY` | DeepSeek API Key；只在仓库 Settings → Secrets 中维护与轮换 |

模型与参数固定写在 `tooling/ai-review.py` 顶部：`MODEL = "deepseek-flash"`、
`REASONING_EFFORT = "low"`。调整模型、提示词或合并策略需要走普通 PR 并合入 `main` 后生效。

## 本地验证

```bash
python test/ai-review-harness/test_ai_review.py
python tooling/docs-check.py --strict
python tooling/version-check.py --strict
pwsh -File tools/build-check.ps1
```

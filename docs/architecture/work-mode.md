# 工作模式架构与维护指南

> [← 返回 README](../../README.md)


工作模式是独立的 Agent 执行环境：一个虚拟智能体 + 一个每会话独立的沙箱工作区 + 一个多轮工具调用循环。本节面向维护者，说明各模块职责、数据流与扩展方法。

> **维护文档地图**（改哪块看哪份）：
>
> - 本文档——架构、工具/技能/PPT 三套系统的设计与扩展步骤；
> - [Agent 上下文压缩与持久化](context-compaction.md)——检查点模型、模型窗口投影、自动/手动压缩、失效回退与 `/compact` 命令；
> - `docs/ITERATION_LOG.md`——Agent Loop 核心层逐轮改动与验证记录（R1–R79）；
> - `docs/BACKLOG.md`——当前待办与已完成的审计维度；
> - `docs/PORT_NOTES.md`——dsh 移植对照与后续核心层迭代说明；
> - `test/pptx-harness/README.md`——PPT 生成器与 CSV 写入器的离线验证环境（Node 构建 + python-pptx 校验 + PNG 目检），改 `export/` 下任何文件后必跑；
> - `entry/src/main/resources/rawfile/skills/`——**模型看到的** Agent Skills v2：平铺的 `SKILL.md`（frontmatter + 专家手册）+ `references/` + `scripts/` + `assets/`；目录由 frontmatter 经 `tooling/skills.py build` 生成到 `SkillCatalog.ts`，不再有手写注册表与主/分支路由。`list_skills` 看按类别分组的目录，`load_skill` 读正文/参考，`extract_skill_assets` 释放脚本/模板到工作区 `.skills/<id>/`；详见 [Skills v2](skills.md) 与 [SKILLS_CATALOG](../SKILLS_CATALOG.md)。

## 1. 身份与会话模型

- **虚拟智能体**：`Constants.WORK_AGENT_ID = 'work'`。启动时由 `ChatViewModel.buildWorkAgent()` 注入智能体列表**第二位**（交互模式之后）；`AgentDrawerView` 将其拆为独立的「Agent引擎（推荐）」分组展示在「聊天引擎」标题上方，`DswSidebar` 则归入「引擎」分组，与聊天智能体**平行**展示（对 `id === 'work'` 特判渲染 🛠 徽标）。
- **进入/退出**：侧边栏点击「工作模式」= `selectAgent('work')`；点击任意真实智能体即退出（`lastChatAgentId` 记录最近使用的真实智能体，供工具行的工作模式胶囊退出时回切）。
- **会话绑定**：已开始对话的 `Conversation.mode` 固定为 `'chat' | 'work' | 'interactive'`，工作会话 `agentId` 为 `'work'`。空消息会话是全应用唯一的统一草稿：工作模式入口只把草稿待定归属改成 `work`，首次发送后才固化，不另建会话、不搬工作区。删除工作会话会同步清理沙箱工作区目录。
- **开关差异**：进入工作模式强制开启深度思考（工具行不显示该开关）；联网搜索保留（服务端搜索工具与客户端函数工具并存下发）；上传/拍照直接进入工作区而非聊天附件。
- **文件入口**（与交互模式同一条口径，门禁是 `agentLoopMode`）：上传 / 拍照 → 只落工作区；系统分享或打开方式 → 任意文件按 URI 直接写入工作区，不经过附件大小上限或二进制预解析，图片另暂存一份附件供切回聊天模式使用。非图片文件进入未发送的统一草稿时会自动把待定模式设为工作模式，重启后保留。详见[交互模式架构 · 文件入口](interactive-mode.md#11-文件入口工作区是唯一去处与工作模式同一条口径)。
- **持久化**：会话 JSON 保存 `mode`、`Message.toolCalls`（`ToolCallRecord[]`，含调用参数/结果/耗时，重启后据此还原时间线与完整历史）与 `context`（模型上下文检查点、usage 锚点）。压缩只重写发送给模型的窗口，不删除 `Conversation.messages`；检查点投影与失效规则见[Agent 上下文压缩与持久化](context-compaction.md)。会话存档（`filesDir/guncat_conversations.json`）与工作区文件本体都存沙箱 `filesDir`，不进 Preferences；存档每 800ms 合并写，采用「主文件 + `.bak` + `.tmp`」三段式，切后台 / 停止生成 / 退出前强制刷盘。
- **文件管理入口**：窄屏抽屉在「新建对话」与「表格提取」之间、宽屏侧栏在「新建会话」下方（折叠后为文件夹图标）提供「文件管理」，按历史对话列出非空工作区（根目录无条目时不在主列表显示，只过滤这一层）并进入目录浏览；支持页内文本（前 128 KB）/ 常用图片预览、系统预览与打开方式兜底、重命名、删除（二次确认）、单文件 / 文件夹 / 整工作区 ZIP 导出、分享、上传和新建文件夹。所有写操作直接作用于对应的 `filesDir/workspaces/<convId>/` 目录；改名/删除会清理旧路径的 `FileObservation` 登记并作废 `listWorkspaceTree` 的 800ms 文件树快照，`ChatPage.onPageShow()` 与页面内的改动都会触发 `ChatViewModel.refreshWorkspace(true)`，因此历史对话与文件管理页始终看到同一份文件与索引。

## 2. Agent Loop（`ChatViewModel.executeWorkLoop`）

```text
for step in 1..WORK_MAX_STEPS(200, 防失控保险):
  1. 新建一条 assistant 消息（本轮的思考/工具/文本都挂在它上面）
  2. 预算检查: 超 85 万 token(1M×0.85, usage 锚定)时先无模型修剪早期工具结果,
     仍超预算再生成状态摘要与持久化检查点（仅成功摘要才安装模型窗口）
  3. 追加「运行时上下文」快照(日期+文件树+任务清单)到历史末尾(内容未变则不追加)
  4. AgentLoopService.runTurnWithRetry(三协议流式请求, 含工具定义;
     429/5xx/网络传输/空响应自动指数退避重试)
  5. 无工具调用 → 本轮即最终回答，结束
  6. 有工具调用 → 连续只读调用并发执行（含静态判定为只读的 `shell` 命令）、其余逐个执行（WorkToolRunner），结果写回 ToolCallRecord
     - 变更类工具执行后刷新工作区文件列表
     - view_image 成功后注入一条携带图片的多模态 user 消息（仅内存）：本地图读原始字节，DeepSeek 端点下一轮请求前优先上传 Files API 并只留 file_id；URL 模式直接透传链接
  7. 本轮(assistant + 工具结果)进入请求历史，继续下一轮
```

- **循环驱动引擎（默认启用）**：`WORK_USE_DRIVER_LOOP=true`，`executeWorkLoop` 先分派到 `executeWorkLoopDriver`，由 `WorkLoopDriverBridge.runWithStep` + `runDriverStep` 驱动循环级状态机/计划器；旧 `executeWorkLoop` 保留可回退（改回 `false` 即可）。
- **每轮一条消息**是时间线 UI 的数据基础：消息列表天然按「思考→工具→正文」时序排列，不再复用单条大消息。
- **上下文压缩与续接**：保持现有 `1M × 0.85` token 与 2M 字符预算，不按模型名分档。超预算或请求直接报上下文超限时，先确定性修剪早期工具结果，仍不足再复用主请求前缀生成状态摘要；摘要与 `CompactionRetention` 保留的用户原话、最近消息后缀共同构成下一次模型请求，完整 UI 历史不删除。成功后安装并持久化检查点与边界指纹；重启、继续任务或切换模型时先验证检查点，损坏或前缀已改写则回退完整历史。已知 usage 随匹配的模型/服务商持久化为预算锚点，不匹配时退回保守估算。空闲时发送 `/compact` 走离线手动压缩；生成中发送则作为命令项进入与普通插话共用的 FIFO 安全边界队列，在当前流式或工具回合完整结束后压缩活动窗口，并让后续步骤继续使用新窗口；命令本身不进入模型消息，非中止失败保留原历史并继续任务。完整流程、字段和容错约束统一维护在[Agent 上下文压缩与持久化](context-compaction.md)。
- **前缀缓存设计**：系统提示词全静态（构建一次不再变）；日期/文件树/任务清单以「运行时上下文」快照 user 消息追加到历史末尾、且仅在内容变化时追加；检查点有效时只投影“摘要 + 保留原话 + 后缀”，校验失败才回退完整历史，因此上下文压缩是受控的窗口重建，不会把不匹配的旧摘要直接拼到新前缀后。相邻两轮请求尽量共享逐字节相同前缀，模型侧 KV 缓存可跨轮命中，写文件后也只有末尾一小段需要重算。图片输入按 `file_id` / URL / base64 三态在首次进入请求前一次定型，同一 `LoopMessage` 后续工具轮不重复上传；旧会话历史附件只在本轮活跃窗口内一次性补传并回写/持久化 `fileId` 与 `fileUploadTried`，之后不再改写前缀。DeepSeek 官方端点的 Anthropic 兼容请求从首轮起固定携带 `anthropic-beta: files-api-2025-04-14`，避免纯文本轮切到首次带图轮时请求头从无到有变化。
- **项目指令自动载入（对齐 Codex 的 AGENTS.md 发现/预算语义）**：每个模型轮次前，`WorkFileService.loadProjectInstructions()` 按 `AGENTS.md → CLAUDE.md → GUNCAT.md` 选工作区根目录第一个非空文本文件，最多读取 96KB，`ProjectInstructions` 统一换行、去 BOM、按 24000 字符裁剪，再作为独立的【项目指令】user 消息追加；只有正文/来源变化才追加，不随文件树快照重复复制。它不修改静态系统提示词，所以仍保持 KV 缓存前缀稳定。渲染块明确写出「最新取代旧指令」、来源与「项目约定不是权限」，并保留 `read_file` 续读截断部分的入口。
- **中断**：`stopStreaming()` 同时调用 `ChatService.abort()` 与 `AgentLoopService.abort()`；中断轮若无产出则移除消息，否则追加「⏹ 任务已手动停止」。
- **步数保险**：`WORK_MAX_STEPS(200)` 仅作为失控保护（防止工具调用死循环持续消耗），正常长任务触不到；触发后在最后一条消息标注「发送“继续”可接着执行」。
- **用户插话（steering，对齐 dsh 的 next-step 注入）**：任务执行中用户再发一条消息**不打断任务**，而是进 `SteerQueue`（`common/SteerQueue.ts`）排队；只在**轮边界**注入 ——
  ① 本轮工具结果全部落地、assistant 收尾之后，作为 `【用户补充】` 进下一轮请求；
  ② 本轮已经决定收尾、但队列里还有插话时，计划器返回 `WorkLoopStep.STEER` 让驱动再跑一轮（收尾竞态另由 `WORK_STEER_TAIL_ROUNDS` 兜底），否则这条补充会挂在时间线上却没人回应。
  任何在途工具/流式输出都不会被切断，`tool_calls` 与 `tool_result` 的协议配对也不会被拆散。执行中点发送该走哪条路（正常发送 / 插话 / 提示等待）由 `SendRoute.decide()` 一处判定。

## 2.1 核心层纯逻辑迭代（R13–R80，维护者看这里）

6.1 之后对 Agent Loop 核心层做了系统性迭代，把“可决策、可测试”的部分抽成 `common/` 纯逻辑模块，运行期只做 IO 注入。改循环逻辑先看这批文件：

- **决策/编排层**：`ToolScheduler`（调度分组 + `SchedulerSummary` 统计）、`ShellCommandPolicy`（只读 shell 命令静态判定，对齐 Codex 只读/写入分类：白名单命令 + 管道逐段判定，重定向/命令替换/变量展开/分号/`&&`/`||`/子 shell/写选项一律按写入串行）、`RepeatDetector`（重复防护）、`LoopDecisions`（快照去重/溢出压缩/max_tokens/无效步判定）、`ProjectInstructions`（项目指令优先级/预算/安全边界）、`CompactionRetention`（压缩时用户原话保留）、`ContextCheckpoint`（检查点、usage 锚点、投影校验与预算估算）、`SlashCommand`（命令目录、筛选与精确调用解析）、`WorkLoopPlanner`（单轮 TOOL/FINISH/ABORT/COMPACT/STEER + `describe` 可读描述）、`WorkLoopSimulator`（全循环回归）、`WorkLoopDriver`（循环主体纯驱动：状态机+计划器+重试/压缩回调）、`SteerQueue` + `SendRoute`（插话队列 + 执行中发送路由，只在轮边界注入）、`WorkLoopDriverBridge` + `LoopTurnInfoMapper` + `WorkLoopStepInfoBuilder`（真实循环接入桥梁/单步信息纯构造）、`WorkLoopStateMachine`（idle/running/paused/awaiting_user/aborting）。
- **协议层**：`LLMProtocol`（协议/端点单一事实源）、`ToolDefAdapter`（三协议工具形态）、`SSEProtocolAdapter` + `SSEAdapterFactory`（SSE 解析统一流水线，工作/聊天共用）。
- **错误/重试**：`RetryPolicy`（指数退避+jitter+retry-after 独立封顶 60s+可重试 kind）、`RetryAfterParser`（Retry-After 头解析）、`ToolRetryPolicy`（工具级重试）、`HttpErrorClassifier`（状态码 → 分类/文案，408/425→transport、409→server）、`HttpTimeouts`（按请求体放大 connectTimeout + 传输错误人话化）、`LoopError`（显式 `retryable`/`userMessage`，纯层可单测）。
- **插件/技能**：`ToolRegistry`（工具+技能元数据单一事实源）、`PluginManifestLoader`（manifest 解析/apply/unload）、`PluginHotLoader`（rawfile 热加载/reloadAll）、`PluginToolExecutor`（插件工具声明式实现注册）、`SkillDirectoryFormatter`（技能目录 full_index/trigger_only A/B）。
- **可观测**：`LoopMetrics`（重试/压缩/max_tokens 计数）、`SessionLogAggregator`（协议维度 + 工具延迟 p50/p90/p99 + 跨会话聚合）、`PromptBudget`（token 预算估算）。
- **测试**：`test/guncat-harness` 的纯逻辑用例覆盖上述模块；改 `common/` 后跑 `node setup.mjs && node test-core.mjs`，再 `node check-setup.mjs && tsc -p check/tsconfig.json`，最后 `assembleHap` 真机构建。

## 2.2 网络中断与自动重试（对齐安卓版，2026-10）

手机网络上"偶发断流"不是异常而是常态（切 Wi-Fi/蜂窝、代理抖动、网关掐连接）。目标是**不把一次抖动变成一次任务失败**，同时不做会放大故障的傻重试。

| 层 | 行为 |
| --- | --- |
| 分类 | `LoopError.kind` 决定能不能重试：`rate_limit / server / transport / empty` 重试；`auth / http / protocol` 直接上抛。**注意**：`runTurn` 的兜底 `catch` 必须原样上抛 `LoopError` —— 无条件重包成 `protocol` 会让整套重试静默失效（安卓版真事故）。 |
| 终止事件 | 三协议都要求收到终止事件才算完整结束：Completions `finish_reason` 或 `[DONE]`、Anthropic `message_stop` 或 `message_delta.delta.stop_reason`、Responses `response.completed` / `response.incomplete`。没收到 = 半截流 = `transport` 错误，绝不冒充"正常说完"。 |
| 等待 | 指数退避 500ms → 8s + ±20% jitter；服务端 `Retry-After` 单独封顶 **60s**（不被 8s 退避截断），否则 429 让你等 20s 时只等 8s 等于白撞一次。重试预算：工作模式 **5** 次、聊天模式 **3** 次，辅助请求（界面补救/会话标题）1~2 次。 |
| 状态码 | `HttpErrorClassifier`：401/403→auth（不重试）、429→rate_limit、408/425→transport、409→server、其余 4xx→http（不重试）、5xx→server。 |
| 大请求体 | `connectTimeout` 按请求体放大：≤256KB 维持 30s，超出按约 100KB/s 给上传留预算，封顶 180s。否则 `view_image` 的 base64 大图会在慢速上传途中被 30s 掐断，重试又带同一张图 → 连卡五次。 |
| 图片 | 每次请求前 `prepareLoopImages` 统一处理：已有 `file_id` 或 http(s) URL 直接引用；本地原始字节/历史 data URL 在 DeepSeek 官方端点（`LLMProtocol.supportsFilesApi`）优先上传 Files API，成功后释放原始字节并只留 `file_id`，上传失败或非 DeepSeek 才回退 Base64。Anthropic Messages 引用 file_id 时自动带 `anthropic-beta: files-api-2025-04-14`。`transport / empty` 失败后，重试前仍会把剩余内联图片从循环历史摘掉并说明原因，让模型按需重新 `view_image`；429/5xx 与图片无关，不动视觉上下文。 |
| 半截输出 | 重试前清掉上一次已流出的正文/思考/未完成工具行（避免"旧半截 + 新全文"），并用**临时 toast** 提示"…正在自动重试(第 n 次)…"。提示刻意不写进正文：正文里的字会永久留在消息里，也会污染下一轮的上下文。错误标注统一 `【请求失败】…`，不带 emoji。 |
| 不该重试 | 用户主动停止（`abortSignal`）、鉴权/参数错误、内容审查/协议事件错误、上下文超限（走压缩重试，不是网络重试）。 |

每轮改动与验证记录在 `docs/ITERATION_LOG.md`；当前待办见 `docs/BACKLOG.md`；dsh 移植对照见 `docs/PORT_NOTES.md`。

## 3. 工具系统（49 个）

分发链：`ChatViewModel` → `WorkToolRunner.execute()`（.ets 入口）→ Office 生成/parse_document/PPT/transform_file 就地实现，其余委托 `WorkFileService.executeTool()`（.ts），6.1 新增工具由 `HarnessTools.dispatch()`（.ts）兜底。

| 工具                                                      | 实现位置                                                                        | 说明                                                                                                                                                                                                 |
| ------------------------------------------------------- | --------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `todo_write`                                            | WorkFileService.toolTodoWrite                                               | 任务清单写入 `.todo.json`，支持数组/内嵌 JSON 字符串两种传参                                                                                                                                                           |
| `select_artifacts`                                      | WorkFileService.toolSelectArtifacts                                         | 模型在最终总结前显式选定产物卡片展示的最终文件：校验路径真实存在且为文件（最多 50 个），整体替换卡片清单，空数组表示不展示；产物汇总优先按该清单输出，旧会话无调用时回退按写文件工具汇总 |
| `list_files`                                            | WorkFileService.toolList                                                    | 递归列目录，目录优先排序，含大小                                                                                                                                                                                   |
| `read_file`                                             | WorkFileService.toolRead                                                    | 文本直读；`.docx/.xlsx/.pptx`→OfficeReader，`.pdf`→PdfTextExtractor                                                                                                                                      |
| `write_file` / `append_file`                            | WorkFileService.toolWrite                                                   | 覆盖/追加写文本（512KB 上限，自动建父目录）                                                                                                                                                                          |
| `delete_file` / `create_dir` / `move_file`              | WorkFileService.toolDelete/toolMkdir/toolMove                               | 递归删除/建目录/移动（moveFileSync/moveDirSync）                                                                                                                                                              |
| `search_files`                                          | WorkFileService.toolSearch                                                  | 文本类文件大小写不敏感子串搜索，带行号；`glob` 参数按文件名过滤（`*`/`?`，逗号分隔多模式），目录仍递归                                                                                                                                         |
| `view_image`                                            | WorkFileService.toolViewImage                                               | 本地图传原始字节（≤8MB，超限压 JPEG 兜底），或传公网 http(s) `url`（≤8192 字符）直接交由模型服务端读取；由循环注入下一条多模态消息，文件统一由 `prepareLoopImages` 处理                                                                                                  |
| `download_file`                                         | WorkToolRunner.toolDownloadFile                                             | http(s) 文件下载进工作区（≤20MB；类型嗅探 + html 告警；自动命名或指定 path）                                                                                                                                                |
| `parse_document`                                        | WorkToolRunner.toolParseDocument                                            | PDF 完整文本（本地，3 倍输出上限）                                                                                                                                                                               |
| `search_pdf` / `pdf_to_images`                          | WorkToolRunner.toolSearchPdf / toolPdfToImages                              | PDF 文字层关键词搜索（页码 + 摘录，≤50 处）；扫描件/纯图片 PDF 按页渲染成图片存入 `pdf_images/<文件名>/`，再交给 `view_image` 逐张查看                                                                                                  |
| `write_docx`                                            | WorkToolRunner.toolWriteDocx → DocxBuilder.buildFromMarkdown/buildDocxBytes | **Doc JSON / doc 文件 / Markdown → Word**（详见下节；可带 title/style；图片走工作区/data URL/http，svg 自动栅格化）                                                                                                        |
| `read_docx`                                             | WorkToolRunner.toolReadDocx → DocxImporter.import                           | .docx → Doc JSON 源（自家文件无损还原，外来近似导入；word/media 图片抽取到 docx_images/）                                                                                                                                  |
| `edit_docx`                                             | WorkToolRunner.toolEditDocx → DocxImporter + DocOps + DocxBuilder           | 读回→应用操作（改标题/改样式/增删改移块/全文替换）→重建（外来文件先备份）                                                                                                                                                            |
| `write_xlsx`                                            | WorkToolRunner.toolWriteXlsx → XlsxBuilder.buildXlsxBytes                   | **Workbook JSON / workbook 文件 / Markdown·CSV·TSV → Excel**（详见下节；多工作表/表头/公式/数字格式/列宽/冻结窗格，可带 name/style）                                                                                             |
| `read_xlsx`                                             | WorkToolRunner.toolReadXlsx → XlsxImporter.import                           | .xlsx → Workbook JSON 源（自家文件无损还原，外来近似导入：数值/文本/公式还原）                                                                                                                                                |
| `edit_xlsx`                                             | WorkToolRunner.toolEditXlsx → XlsxImporter + XlsxOps + XlsxBuilder          | 读回→应用操作（改名/加删移表/增删改行/改单元格/全文替换）→重建（外来文件先备份）                                                                                                                                                        |
| `write_csv`                                             | WorkToolRunner.toolWriteCsv → CsvWriter.buildCsvBytes                       | Markdown 表格/CSV/TSV→CSV（RFC 4180 转义，默认 UTF-8 BOM；输入解析走 CsvParser，引号字段正确处理）                                                                                                                         |
| `transform_file` | WorkToolRunner.toolTransformFile → DataPipeline | **旧版兼容**：本地数据管道（受限 DSL，≤2MB/10 万行/30 步）。新任务统一用 `run_python`（pandas/csv/openpyxl）或 `data-analysis` 等技能脚本；不再有 `data` 技能 |
| `write_pptx`                                            | WorkToolRunner.toolWritePptx → PptxBuilder.buildPptxBytes                   | **Deck JSON / deck 文件 / outline 大纲 → PPT**（详见下节）                                                                                                                                                   |
| `read_ppt`                                              | WorkToolRunner.toolReadPpt → PptxImporter.import                            | .pptx → Deck JSON 源（自家文件无损还原，外来近似导入）                                                                                                                                                               |
| `edit_ppt`                                              | WorkToolRunner.toolEditPpt → PptxImporter + DeckOps + PptxBuilder           | 读回→应用操作→重建（外来文件先备份）                                                                                                                                                                                |
| `write_svg`                                             | WorkToolRunner.toolWriteSvg → SvgUtil                                       | SVG 源码→工作区 .svg + 栅格化 PNG 预览；xmlns/禁 script 校验，缺 width/height 自动按 viewBox 补齐（实机引擎必需），解码失败报精确诊断                                                                                                     |
| `list_skills` / `load_skill` / `extract_skill_assets` | WorkFileService.dispatchTool → WorkSkillService | 技能目录、按需加载与资源释放：`list_skills` 返回按类别分组的紧凑目录；`load_skill` 读 SKILL.md 或白名单文本资源；`extract_skill_assets` 把 resources 幂等释放到工作区 `.skills/<id>/`（供 `shell`/`run_python` 运行脚本）。目录来自生成的 `SkillCatalog.ts`，详见 [Skills v2](skills.md) |
| `glob`                                                  | HarnessTools.toolGlob → FileSearchCore                                      | glob 模式按路径找文件（`**`/`*`/`?`/`{a,b}`/`[...]`，顶层逗号不破坏 `{}` 分支），返回相对路径与大小（≤500 个）                                                                                                                      |
| `grep`                                                  | HarnessTools.toolGrep → FileSearchCore                                      | 正则搜索文本文件内容，返回 `文件:行号: 内容`（≤200 命中；支持 glob 文件名过滤与 ignore_case，非法正则明确报错）                                                                                                                             |
| `edit`                                                  | HarnessTools.toolEdit → DiffUtil                                            | 逐字符唯一匹配替换（多处匹配拒绝，`replace_all` 全替）；结果附行级 diff hunks（meta 随会话持久化，UI 渲染 diff 卡片）                                                                                                                     |
| `str_replace_editor`                                    | HarnessTools.toolEdit                                                       | view/create/str_replace/insert 四命令编辑器（view 复用 read_file 行分页；insert 在指定行后插入）                                                                                                                        |
| `web_fetch`                                             | HarnessTools.toolWebFetch → WebFetchService                                 | GET ≤2MB 抓取网页/接口原文；HTML 剥离为可读文本（去 script/style/注释、块级标签转行、实体解码），JSON/文本原样返回（超长截断标注）                                                                                                                 |
| `local_web_search` / `record_search`                    | WorkFileService.toolSearchWeb → LocalWebSearch / toolRecordSearch           | **本机兜底联网搜索**（手机直连搜索引擎；默认走服务端 `web_search`，仅服务端不可用/无结果/用户要求时调用，旧名 `search_web` 仍可分发）+ 把服务端搜索的结论登记进 `.searches.md` 以便追溯                                                                         |
| `ask_user_question`                                     | HarnessTools.toolAskUser → AskUserBridge                                    | 暂停执行等待用户作答；UI 问题卡片（单选/多选 + 文字补充，统一由「提交」发送）；5 分钟未答按取消收场，循环中断即全部落定                                                                                                                                   |
| `schedule_create` / `schedule_list` / `schedule_delete` | HarnessTools → ScheduleService                                              | 会话内定时提醒（`.schedule.json` 持久化；一次性 `after_seconds` 或循环 `every_seconds`≥300 秒）；到期注入用户消息自动唤醒，任务执行中走插话通道                                                                                                |
| `goal_create` / `goal_get` / `goal_update`              | HarnessTools → GoalService                                                  | 会话自主目标（`.goal.json`），随运行时快照注入；`bump_round` 计轮，达轮次上限自动暂停                                                                                                                                            |
| `subagent`                                              | HarnessTools → SubagentService（经 `WorkFileService.subagentHook` 注入）         | 进程内子代理：与主任务共享工作区、独立上下文（工具面排除 subagent/ask_user/schedule/goal/todo_write），≤40 步；可并行派发（全局上限 4），每个子代理默认获得独立产出目录 `subagents/sa_<时间戳>_<序号>/`（可用 `output_dir` 指定），可读全工作区、写入自动重定向到该目录，最终报告作为工具结果交还并标注产出目录 |
| `session_search`                                        | HarnessTools.toolSessionSearch → SessionLogService                          | 检索会话事件日志（JSONL），找回被上下文压缩掉的历史细节                                                                                                                                                                     |
| `run_js`（旧版兼容） | HarnessTools → JsCodeService → 原生 `libguncatjs.so`（JSVM-API） | **旧版设备内 JS 沙箱**：工作模式中由 `run_python` 取代；交互模式仍用它做轻量算术。保留用于旧会话兼容；详见下节 |
| `shell`                                                 | HarnessTools → IecShellService → `IecRuntime`（IEC exec 服务）            | **设备内原生执行**（mksh + toybox/libarchive/git/dropbear/node，命令是 HarmonyOS `.so`，fork 后直接跑）：工作目录就是本会话工作区（同一文件系统，与 `read_file` 同 inode）；无虚拟机、无冷启动，单条命令 0.2~1.5 秒；最多 8 条并发。详见 [iec-runtime.md](iec-runtime.md)                                                  |
| `run_python`                                            | HarnessTools → PythonService → 原生 `libguncatpy.so` + CPython 3.12           | **原生 CPython**：应用进程内直接执行，无指令仿真，接近原生速度；工作区同一份目录，可直接 `open("data/a.csv")`；无 shell、运行期不能 pip install（网络与 ssl 可用）；默认 30s、上限 180s。详见 [native-python.md](native-python.md) |

路径安全：所有工具路径经 `resolveSafe()` 校验——拒绝绝对路径、盘符与 `..` 穿越，只能在 `filesDir/workspaces/<convId>/` 内操作。
`run_js` 的输入/输出同样走 `resolveSafe()`：脚本本身没有文件系统能力，进出只能经由 ArkTS 侧这层校验。
`shell` 不走文件工具的 `resolveSafe()`：`cwd` 仍由 `IecShellService` 校验为工作区内的相对路径（拒绝 `/` 开头与 `..`），
命令本身运行在应用沙箱内的 IEC sysroot 中，能访问 sysroot 与本会话工作区；应用没有系统存储权限，
看不到手机其它应用或公共目录，也没有对外监听端口。

## 3.0 Office Studio v4（当前正式生成路径）

正式 PPT / Word / Excel 由技能 + Python 构建脚本 + 随包 `guncat_office` 生成，不再要求模型填旧版 JSON DSL：

- **架构、打包、验证**：[Office Studio v4 架构](office-studio.md)。源码在 `tooling/python/local-pkgs/guncat_office/`，随包进 `rawfile/python/site-packages.zip`（`tooling/python/sync-local-pkgs.py` 幂等同步；`vendor-pure.sh` 重新 vendor 时也会带上）；`Constants.WORK_PY_RUNTIME_REV` 已递增触发旧安装重新释放。
- **技能**：`rawfile/skills/{ppt,docx,xlsx}/SKILL.md` + `reference/*.md`（按需加载）。`load_skill(id)` 返回 `SKILL.md` + 资源索引；`load_skill(id, file)` 读白名单内的指定 reference；旧版一次性全量 `loadBundle` 已移除。技能走独立预算：单文件 `WORK_SKILL_MAX_CHARS=32,000`、结果 `WORK_SKILL_RESULT_MAX_CHARS=36,000`（主循环与子代理一致），不再按 12k 截断。
- **正式工具链**：`load_skill` → `write_file` 写构建脚本/素材 → `run_python` / `shell` 执行 → `view_image` 看联系表/逐页预览 → 改脚本重跑 → `select_artifacts` 登记最终 .pptx/.docx/.xlsx。产物原生可编辑，不内嵌 deck.json/doc.json/workbook.json。
- **动效**：PPT 由 `ppt_motion` 写原生 OOXML transition/timing（Morph + fallback、入场/强调/退场、过冲曲线、自动换片）；`motion.py` 生成程序化动态 GIF/纹理。Word/Excel 不做动画。
- **AI 生成标识**：由设置 →「系统」→「AI生成标识」子页内的开关统一控制，默认关闭；关闭时 Office Studio 与旧版 `write_*` 构建器、SVG/PNG、界面角标、复制与导出均不写入任何显式或隐式标识，打开后才按既有方式写入（详见 [Office Studio 架构](office-studio.md)）。
- **旧版路径**：`write_pptx/read_ppt/edit_ppt`、`write_docx/read_docx/edit_docx`、`write_xlsx/read_xlsx/edit_xlsx` 与 `export/*` 导出器保留为快速草稿和旧 JSON 文件兼容；它们不认识 `guncat_office` 产物，技能与工具描述均明确“改构建脚本重跑”。下面 3.1–3.2 只描述旧版管线。

## 3.1 PPT 旧版生成链路（Deck JSON 中间层，保留兼容）

设计对齐 open-kimi-ppt-skill 的 PPTD 思想：**AI 可编辑的中间层与导出器分离**。AI 永远只面向 Deck JSON 这一层——"生成 PPT"= 写 Deck → 渲染；"编辑 PPT"= 还原 Deck → 应用算子 → 重建。导出器不认识 prompt，只认识 Deck 结构，因此行为完全确定、可离线测试。

```text
write_pptx ──┐                                     ┌─ write_pptx(重建 pptx)
deck JSON ───┼→ PptxBuilder(渲染 13 种版式)→ .pptx │
             │    └─ 内嵌 docProps/deck.json 源    │
read_ppt  ───┤                                    └─ edit_ppt(DeckOps 应用操作后重建)
             └─→ PptxImporter(内嵌源无损还原 / 外来 XML 近似导入)
```

### 模块职责与公开 API（entry/src/main/ets/export/）

| 文件                 | 职责                                                                                          | 关键公开成员                                                                                                                                                                       |
| ------------------ | ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DeckModel.ets`    | 中间层模型 + JSON 解析校验 + 编辑算子（**纯逻辑，无 Kit API**）                                                 | `Deck/DeckSlide/DeckBullet/DeckChart/DeckTable/DeckElement/DeckBackground`、`DeckParser.parse`、`DeckOutline.parse`（旧大纲兼容）、`DeckOps.apply`、`DECK_LAYOUTS`、`DECK_MAX_SLIDES`    |
| `PptxThemes.ets`   | 8 套主题预设 + 语义色/十六进制色解析（**纯逻辑**）                                                              | `PptxThemes.resolve`（Deck→ThemeColors）、`resolveColor(colors, spec, fallback)`（primary/accent/bg/surface/title/body/sub/faint/onPrimary/white/dark/light 或 hex）、`ThemeColors` |
| `PptxCharts.ets`   | 图表 part XML（bar/line/area/pie/doughnut，数据内嵌 numCache/strCache，**纯逻辑**）                      | `PptxCharts.buildXml(chart, colors)`                                                                                                                                         |
| `PptxImage.ets`    | 图片引用解析：工作区相对路径 / data URL / http(s)，mime 嗅探 + PNG/JPEG/GIF/BMP 尺寸探测                         | `PptxImage.resolve(src, workspaceRoot)` → `PptxImagePart`                                                                                                                    |
| `PptxBuilder.ets`  | Deck → pptx 全部件渲染（两遍式：先解析图片/图表，再逐页渲染）                                                       | `PptxBuilder.buildPptxBytes(deck, resolveImage)`；另定义 `PptxImagePart`/`ImageResolver`（类型在此，避免 PptxBuilder→PptxImage 的编译期依赖）                                                   |
| `PptxImporter.ets` | pptx → Deck：优先读内嵌 `docProps/deck.json`（无损），否则解析 slide XML 为 custom 版式（文本/表格/图片位置保留，图表转占位说明） | `PptxImporter.import(absPath, cacheDir)` → `PptxImportResult{deck, embedded, slideCount}`                                                                                    |

**依赖方向**（`.ets` 不得被 `.ts` 导入）：`DeckModel ← PptxThemes/PptxCharts/PptxBuilder`；`PptxBuilder ← WorkToolRunner.ets`；`PptxImage → WorkFileService.ts`（仅 `resolveSafe`，方向合法）；无环。新文件加入前先画这张图。

**SVG 自动栅格化**：`WorkToolRunner.imageResolver` 对 `.svg` 源文件按 1024px 宽经设备图片引擎栅格化为 PNG 再进入渲染管线——`write_svg` 的产物可被 `write_pptx` 直接引用（配合 svg 技能的绘制规范），无需手工转格式。

### Deck JSON 契约（改字段必同步的三处）

旧版完整字段文档（原 `reference/deck-dsl.md`）已随 V4 重做移除；历史版本见 git 历史。旧版 Deck 结构的权威实现在 `DeckModel.ets`，仅用于兼容工具；改动旧字段时仍需同步模型、测试与历史说明：

1. `DeckModel.ets`（解析 + 校验：`parseSlide`/`validateSlide` 的报错文案要带页码、说清缺什么，供 AI 自纠错）；
2. 旧版字段说明（当前技能正式路径为 `rawfile/skills/ppt/reference/studio-api.md`；旧 Deck 仅保留兼容，不再作为技能主线）；
3. `test/pptx-harness/test-build.mjs`（样例覆盖该字段，负例覆盖新校验）。

结构概览：顶层 `{title, theme, themeOverride{8 色槽}, slides[]}`；页上限 `DECK_MAX_SLIDES(80)`；页公共字段 `{layout, title, subtitle, notes, background{color|image, fit, overlay}}`；13 种版式各有专属字段（bullets / columns / image / table / chart / elements / text/author / imageSide…）；limits：表格 ≤20 行、单图 ≤10MB（`WORK_PPT_IMAGE_MAX_BYTES`）、整册 ≤40 图（`WORK_PPT_MAX_IMAGES`）。

### pptx 部件与关系编号约定（改 PptxBuilder 前必读）

- 每页 rels：`rId1` 固定 = slideLayout；其后**按 media → chart 顺序**依次分配 rId2…；`renderChart`/背景图/`renderCustom` 里的 rId 都是按这个规则**算出来的**（`'rId' + (2 + mediaParts.length)`），新增消耗关系的元素时保持同一算法。
- 图表全局编号在**首遍扫描**时分配（`ctx.chartNos`），`[Content_Types].xml` 与 slide rels 共用同一序号——不要在渲染期再数一遍。
- 备注页 `ppt/notesSlides/`：notesMaster **恒定存在**（与是否有备注无关），presentation rels 结构因此稳定；notesSlide 的 rels 反向引用所属 slide 的编号。
- 内嵌源 `docProps/deck.json`（Override application/json）是 `read_ppt`/`edit_ppt` 无损往返的关键，渲染改动不要动它；`renderSlide` 里它由 `JSON.stringify(deck)` 直接生成。
- 备注页 rels 的 `../slides/slideN.xml` 反向引用要传对页码（`notesSlideRelsXml(i + 1)`）。

### 深色背景自动反白（对比度红线）

`isDarkBg(slide, colors)`：背景图 + `overlay ≥ 0.3`，或背景色亮度 < 0.55 → 判定深色底。判定后：

- **页面文字**（标题/要点/图注/页码）走 `TextScheme`（`renderSlide` 计算一次传给各版式渲染器），反白为 FFFFFF / E2E8F0 / A9B6C6 / 7E8CA0；
- **图表**走 `lightened(colors)` 副本：轴刻度、图例、数据标签变浅，**系列色板不变**；
- **表格单元格**永远用主题 `bg`/`surface` 填充 + 主题 `body` 文字——填充跟随主题而非页面底色，任意主题×任意页面底色组合都可读（曾因此返工，勿改回硬编码 FFFFFF）。

新写版式渲染器时，文字颜色**一律取 `ts`（TextScheme）而非 `colors`**，这是上面规则的落地姿势。

### 扩展指南

**加新版式**（4 处）：

1. `DeckModel.DECK_LAYOUTS` 注册名字 → `parseSlide` 加字段解析 → `validateSlide` 加必备字段校验（error 信息含页码）；
2. `PptxBuilder.renderSlide` 的 switch 加分支 → 新写 `renderXxx(slide, …, ts, …)`：几何常量放文件头（EMU，1pt=12700），文字用 `ts`，装饰用 `colors.primary/accent`；
3. `test/pptx-harness/test-build.mjs` 的 fullDeck 加样例页 → 跑完整验证链（下文）；
4. 同步技能文档：`deck-dsl.md` 字段表 + `SKILL.md` 版式速查表。

**加主题**：`PptxThemes.preset()` 加分支（primary/accent/bg/surface/title/body/sub/faint/onPrimary/dark + series 6 色板）→ `themes.md` 加一行。未知主题名回退 brand-blue（勿抛错，模型会自行修正）。

**加图表类型**：`PptxCharts.buildXml` 加分支。注意 OOXML 的 `CT_*Ser` 子元素顺序是 `idx→order→tx→spPr→marker→dLbls→cat→val`，`dLblPos` 仅 bar/line/pie 支持（doughnut 不支持，勿加）→ 同步 `deck-dsl.md`。

### 验证闭环（改完生成器必跑，命令见 test/pptx-harness/README.md）

```bash
node setup.mjs && node test-build.mjs        # 全版式/多主题/编辑算子/负例构建 → gen/out_*.pptx
python validate.py gen\out_all.pptx …        # zip CRC/全部件 XML/关系一致/content-types/python-pptx
python deep-check.py                         # python-pptx 读图表数据 + 内嵌源往返
node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json   # 服务层类型检查
```

视觉自检（装了 PowerPoint 的机器）：`export-png.ps1` 导出 PNG 后逐页目检——重点看文字出界、深色页反白、图表标签可读、表格对比度（历史上 3 个视觉 bug 全是这三类）。

## 3.2 Word 旧版生成链路（Doc JSON 中间层，保留兼容）

与 PPT 同构：**AI 可编辑的中间层与导出器分离**。"生成 Word"= 写 Doc JSON → 渲染；"编辑 Word"= 还原 Doc → 应用算子 → 重建。导出器只认识 Doc 结构，不认 prompt，行为确定、可离线测试。

```text
write_docx ──┐                                   ┌─ write_docx(重建 docx)
doc JSON ────┼→ DocxBuilder(渲染)→ .docx         │
             │    └─ 内嵌 docProps/doc.json 源   │
read_docx ───┤                                  └─ edit_docx(DocOps 应用操作后重建)
             └─→ DocxImporter(内嵌源无损还原 / 外来 XML 近似导入 + word/media 图片抽取)
```

### 模块职责与公开 API（entry/src/main/ets/export/）

| 文件                 | 职责                                                                                                  | 关键公开成员                                                                                                                         |
| ------------------ | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `DocModel.ets`     | 中间层模型 + JSON 解析校验 + Markdown 转换 + 编辑算子（**纯逻辑，无 Kit API**）                                           | `Doc/DocBlock/DocListItem`、`DOC_STYLES`、`DocStylePalette.of(style)`、`DocParser.parse`、`MdToDoc.convert`、`DocOps.apply`         |
| `DocxBuilder.ets`  | Doc → docx 全部件渲染（两遍式：先解析图片，再逐块渲染；内嵌 doc.json 源）                                                     | `DocxBuilder.buildDocxBytes(doc, resolveImage)`、`buildFromMarkdown(md, title, resolveImage)`、`DocxImagePart`                   |
| `DocxImporter.ets` | docx → Doc：优先读内嵌 `docProps/doc.json`（无损），否则解析 document.xml（标题/列表/表格/图片，图片抽取到 `docx_images/<base>/`） | `DocxImporter.import(absPath, cacheDir, imageOutDir, imageOutRelBase)` → `DocxImportResult{doc, embedded, blockCount, images}` |

**依赖方向**：`DocModel ← DocxBuilder`；`DocxBuilder/DocxImporter ← WorkToolRunner.ets`；与 PPT 管线互不依赖（共用 MarkdownParser/OmmlConverter/XmlUtil/ZipWriter）。新文件加入前先画这张图。

**排版与图片**：styles.xml 里 H1→H6 为 22→12pt 黑体加粗、按主题配色（default/academic/minimal 三套），正文默认 12pt 宋体、1.5 倍行距；图片块与行内图片都支持工作区路径/data URL/http，svg 自动栅格化，单图 ≤10MB、整篇 ≤40 图（`WORK_DOC_*` 常量）；表格带题注与表头底纹。

### Doc JSON 契约（改字段必同步的三处）

旧版完整字段文档（原 `reference/doc-dsl.md`）已随 V4 重做移除；历史版本见 git 历史。旧版 Doc 结构的权威实现在 `DocModel.ets`，仅用于兼容工具。改动旧字段时同步：

1. `DocModel.ets`（解析 + 校验：报错文案带块序号、说清缺什么，供 AI 自纠错）；
2. 旧版字段说明（当前技能正式路径为 `rawfile/skills/docx/reference/studio-api.md`；旧 Doc 仅保留兼容）；
3. `test/docx-harness/test-build.mjs`（样例覆盖该字段，负例覆盖新校验）。

结构概览：顶层 `{title, subtitle, author, date, style, cover, toc, blocks[]}`；块上限 `WORK_DOC_MAX_BLOCKS(400)`；块类型 `heading(1~6)/paragraph/list(有序无序)/table/image/quote/code/divider/pagebreak`；行内支持 `**加粗** *斜体* \`代码\` [链接](url) $公式$ ![](内联图)`；limits：表格 ≤20 列/500 行、单图 ≤10MB、整篇 ≤40 图。

### 验证闭环（改完生成器必跑，命令见 test/docx-harness/README.md）

```bash
python makepng.py > png.b64
node setup.mjs && node test-build.mjs          # 全块类型/封面目录/markdown 路径/编辑算子/外来导入/负例
python validate.py gen\out_all.docx …          # zip CRC/全部件 XML/关系一致/样式字号分级/python-docx/图片嵌入
python deep-check.py gen\out_all.docx …        # 内嵌 doc.json 往返 + 正文/表格/图片/H1 顺序核验
node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json   # 服务层类型检查(pptx-harness)
```

视觉自检（装了 Word/WPS 的机器）：打开 `gen/out_all.docx` 检查封面、标题分级、图片与表格排版。

### Excel 旧版管线（Workbook JSON 中间层，保留兼容）

设计对齐 PPT/Word：**AI 可编辑的中间层与导出器分离**。AI 永远只面向 Workbook JSON 这一层——"生成 Excel"= 写 Workbook → 渲染；"编辑 Excel"= 还原 Workbook → 应用算子 → 重建。导出器不认识 prompt，只认识 Workbook 结构，行为确定、可离线测试。

```text
write_xlsx ──┐                                   ┌─ write_xlsx(重建 xlsx)
workbook JSON ┼→ XlsxBuilder(渲染)→ .xlsx        │
             │    └─ 内嵌 docProps/workbook.json │
read_xlsx ───┤                                  └─ edit_xlsx(XlsxOps 应用操作后重建)
             └─→ XlsxImporter(内嵌源无损还原 / 外来 XML 近似导入)
```

### 模块职责与公开 API（entry/src/main/ets/export/）

| 文件                 | 职责                                                                                                                | 关键公开成员                                                                                                                             |
| ------------------ | ----------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `XlsxModel.ets`    | 中间层模型 + Workbook JSON 解析校验 + Markdown/CSV/TSV 转换 + 编辑算子（**纯逻辑，无 Kit API**）                                        | `XlsxWorkbook/XlsxSheet/XlsxCell`、`XLSX_STYLES`、`XlsxStylePalette.of(style)`、`XlsxParser.parse`、`MdToXlsx.convert`、`XlsxOps.apply` |
| `XlsxBuilder.ets`  | Workbook → xlsx 全部件渲染（多工作表/表头加粗底纹三主题/`=公式`/数字格式/列宽/冻结窗格；内嵌 workbook.json 源）                                       | `XlsxBuilder.buildXlsxBytes(workbook)`                                                                                             |
| `XlsxImporter.ets` | xlsx → Workbook：优先读内嵌 `docProps/workbook.json`（无损），否则解析 workbook.xml+rels+sharedStrings+各 sheet（数字/文本/公式/列宽/冻结窗格） | `XlsxImporter.import(absPath, cacheDir)` → `XlsxImportResult{workbook, embedded, sheetCount, rowCount}`                            |

**依赖方向**：`XlsxModel ← XlsxBuilder`；`XlsxBuilder/XlsxImporter ← WorkToolRunner.ets`；与 PPT/Word 管线互不依赖（共用 XmlUtil/ZipWriter；XlsxModel 复用 CsvParser 做 table 文本解析）。`XlsxExporter.buildXlsxFromRows` 仍由 transform_file 的 XLSX 输出使用，保持单表无格式语义。

**表格能力**：`workbook` 源支持多工作表（≤20）、表头加粗底纹（default/academic/minimal）、公式（单元格值以 `=` 开头，如 `"=SUM(B2:B9)"`，跨表 `"=假设!B2"`）、每列数字格式（`money` ¥千分位两位小数 / `int` / `percent` 0.0% / `year` / `date` / `number` / `text`）、列宽 1~255、冻结窗格（`freeze: "A2"`）；数据行矩形约束（≤1000 行/60 列，`WORK_XLSX_*` 常量）。**公式优先**：派生值（合计/同比/占比）必须写成公式而非硬编码数字——数字格式与负数/零值显示约定（金额负数括号 `(¥1,234.00)`、零值 `-`）吸收自 MiniMax 的 xlsx 参考技能，模型操作指南见 `load_skill("xlsx")`。

### Workbook JSON 契约（改字段必同步的三处）

旧版完整字段文档（原 `reference/workbook-dsl.md`）已随 V4 重做移除；历史版本见 git 历史。旧版 Workbook 结构的权威实现在 `XlsxModel.ets`，仅用于兼容工具。改动旧字段时同步：

1. `XlsxModel.ets`（解析 + 校验：报错文案带表名/行/列号，供 AI 自纠错）；
2. 旧版字段说明（当前技能正式路径为 `rawfile/skills/xlsx/reference/studio-api.md`；旧 Workbook 仅保留兼容）；
3. `test/xlsx-harness/test-build.mjs`（样例覆盖该字段，负例覆盖新校验）。

结构概览：顶层 `{name, style, sheets[]}`；每 sheet `{name, headers?, rows, colWidths?, freeze?, formats?}`；单元格值 = 数字 | 字符串 | `"=公式"`。`read_xlsx` 读回：自家文件无损（内嵌源）；外来 xlsx 近似导入（表顺序/数值/文本/公式还原，样式与合并细节丢失），`edit_xlsx` 对外来文件重建前自动备份 `*_原版备份.xlsx`。

### 验证闭环（改完生成器必跑，命令见 test/xlsx-harness/README.md）

```bash
node setup.mjs && node test-build.mjs          # 多表/公式/格式/列宽/冻结 + markdown 路径 + 编辑算子 + 外来导入 + 负例
python validate.py gen\out_all.xlsx …          # zip CRC/全部件 XML/关系一致/openpyxl/表头加粗/公式/数字格式/冻结窗格/列宽
python deep-check.py gen\out_all.xlsx …        # 内嵌 workbook.json 往返 + 逐格核验(含公式)
node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json   # 服务层类型检查(pptx-harness)
```

视觉自检（装了 Excel/WPS 的机器）：打开 `gen/out_all.xlsx` 检查表头底纹、金额格式、公式联动（改 B2 看 D2 重算）与冻结窗格。

## 3.3 技能系统（Skills v2：Agent Skills + 可执行资产）

技能 = `rawfile/skills/<id>/` 下的标准 Agent Skill 目录：`SKILL.md`（frontmatter + 专家工作手册）+ `references/`（按需加载的深度资料）+ `scripts/`（可执行 Python 脚本）+ `assets/`（模板/样例/样式）。它解决的核心问题是：**领域硬规则、专业流程、可执行校验与专用工具**不应全部塞进静态系统提示词，也不该靠模型"觉得自己会"来保证质量；技能按需加载，脚本按需释放运行。

v2 已把旧的"主 Skill → 分支 Skill"两层路由、`ROUTE_INDEX.md`/`ROUTING.md`、手写 1000 行 `registry()` 与"命中即加载/未加载即违规"口号全部移除。完整架构、frontmatter 规范、长度预算、脚本约定与安全边界见 **[Skills v2 架构](skills.md)**；逐技能目录见 [docs/SKILLS_CATALOG.md](../SKILLS_CATALOG.md)。这里只保留维护者最常用的速查：

### 3.3.1 目录与元数据

```text
entry/src/main/resources/rawfile/skills/
├── docx/ SKILL.md + reference/*.md           # 办公核心（Office Studio v4）
├── data-analysis/ SKILL.md + references/ + scripts/ + assets/
├── paper-reader/ ...
├── skill-creator/ ...
└── …                                          # 全部平铺；不再有嵌套主/分支路由
```

每个 `SKILL.md` 的 frontmatter 是唯一事实源：

```yaml
---
name: <目录名，小写连字符>
description: <做什么 + 何时触发 + 不适用边界，80–220 中文字符>
metadata:
  guncat:
    title: <展示名>
    category: office|data|research|academic|legal|writing|design|business|engineering|meta
    interactive: false          # 只有 docx/xlsx/ppt/svg 为 true
    resources:                  # 除 SKILL.md 外所有文件都要登记
      references/xxx.md: <用途>
      scripts/xxx.py: <用途>
---
```

`SkillCatalog.ts` 由 `python3 tooling/skills.py build` 从 frontmatter + 实际文件生成，**不要手改**；`python3 tooling/skills.py check --strict` 校验目录名、类别、资源清单、长度预算（SKILL.md 目标 4,000–16,000 字符，硬上限 22,000；过短与过长都会告警）、垃圾文件与过期工具名。新增技能不再改 `WorkSkillService`：写好目录 → check → build → 测试，即完成注册。

### 3.3.2 加载链路与预算

```text
系统提示词「技能库」（full_index：按类别分组的紧凑目录，每支一行；静态、KV 缓存友好）
  → 模型判断命中 → load_skill(id)                 → SKILL.md 正文 + 资源索引
  → 需要深入      → load_skill(id, file)           → 白名单中的文本资源
  → 需要脚本/模板 → extract_skill_assets(id)       → 释放到工作区 .skills/<id>/
  → shell: python3 .skills/<id>/scripts/xxx.py --help → 执行 → 预览/校验 → select_artifacts
```

- `list_skills`/系统目录：按类别分组，含触发语义与资源数量；不再列每个文件名，避免目录膨胀。
- `load_skill(id)`：读取 `SKILL.md` 并附资源索引；`load_skill(id, file)` 只允许 `SKILL.md` 或 `metadata.guncat.resources` 登记的文本资源；二进制资源提示改用 `extract_skill_assets`。
- `extract_skill_assets(name)`：把该技能 `resources` 全部文件幂等释放到工作区 `.skills/<id>/`（自动建目录、同名覆盖、只认 catalog 中存在的技能与文件）；脚本运行前先调用，不自动执行任何代码。
- **长度预算（1M 上下文适配）**：`WORK_SKILL_MAX_CHARS = 32,000`（单文件读取上限）、`WORK_SKILL_RESULT_MAX_CHARS = 36,000`（`load_skill` 结果送回上限；`SkillRuntime.resultLimit` 统一供 `ChatViewModel.applyToolResult` 与 `SubagentService.capResult` 使用）；其余工具仍走 `WORK_RESULT_MAX_CHARS = 12,000` 与 spill。SKILL.md 正文建议 4–16k，references 单文件建议 ≤20k（个别品牌参考最长约 30k），大参考优先拆主题。
- 技能使用口径：目录是"有专门工作流/脚本时值得先读"的增强，不是必须打卡的形式；命中时优先遵循技能里的硬约束、步骤与验收，未覆盖处用模型判断补齐并如实说明。

### 3.3.3 旧技能/旧工具的处置

- 旧 `data` 技能（`transform_file` DSL）删除，由 `data-analysis` 等 Python/pandas 技能取代；`transform_file` 与 `run_js` 仅保留为旧会话/交互模式兼容工具，不再是工作模式数据处理主线。
- 旧路由层（5 个主 Skill、`ROUTE_INDEX.md`、`ROUTING.md`）删除；分支技能平铺为独立 id，或按最新参考重写/合并。
- 保留的旧高专业壁垒技能（Office Studio 四支、`law`、`translation`、`questionnaire`、`llm-eval`、`research-proposal`、`academic-writing`、`marketing-material-review` 等）已补 v2 frontmatter 并接受新校验；过时/重复/平台绑定的旧目录已删或重写。详见 [重建报告](../SKILLS_V2_REBUILD_REPORT.md)。

### 3.3.4 维护规则

1. 只改 `rawfile/skills/<id>/` 与 `tooling/skills.py` 生成物；不再改 `WorkSkillService.registry()`/`skillPath()`。
2. 新增脚本必须离线可跑、只用随包库/标准库、有 `--help`、用工作区相对路径，并在主机或设备上至少实测一个真实样例；设备特有依赖无法在主机实测的须在报告标注。
3. 技能与工具实现同步演进：工具签名/行为变化时同步对应技能的说明与脚本；`check` 的过期工具名警告要清零或说明理由。
4. 标准 frontmatter（`name`/`description`/`metadata`）保持跨 Agent 可移植；整目录拷入支持 Agent Skills 的框架即可被识别，脚本/资源部分按本项目的 `extract_skill_assets` 约定使用。
5. 文档：每次技能增删在 `docs/SKILLS_CATALOG.md`、`docs/SKILLS_V2_REBUILD_REPORT.md`、`docs/features.md` 与 `CHANGELOG.md` 同步；纯技能内容改动仍需过 `docs-check`。

## 3.4 run_js：设备内 JS 执行沙箱（JSVM-API，旧版兼容）

（历史背景：早期工作模式没有 shell/终端/PTC，确定性加工只能靠固定工具。）`run_js` 用 **JSVM-API**（`libjsvm.so`，NDK C 接口，API 11 起可用，syscap `SystemCapability.ArkCompiler.JSVM`）在应用内嵌一个标准 JS 引擎，补上"写几行代码算一下"的通用能力——日期/数值/单位换算、正则清洗、JSON 重塑与合并、统计汇总、算法试算，以及程序化批量生成结构化数据（产出 JSON 再交给 `write_docx`/`write_xlsx`/`write_pptx` 成文）。

**链路**：`HarnessTools.dispatch('run_js')` → `JsCodeService.run()`（.ts）→ 原生 `libguncatjs.so`（`entry/src/main/cpp`）→ JSVM 引擎实例。

- ArkTS 侧（`JsCodeService.ts`）：参数校验、输入文件预载（`resolveSafe` + 文本/二进制判定）、输出落盘、超时放弃、结果渲染。
- Native 侧（`jsvm_sandbox.cpp` + `napi_init.cpp`）：每次执行新建 VM + 上下文 → 注入沙箱 → 编译执行 → 取完成值 → 逆序销毁；执行跑在 Node-API 异步任务（worker 线程）上。

**沙箱能力**（每次执行都是全新引擎实例，脚本之间无状态残留）：

| JS 侧                                              | 说明                                                                                                    |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `inputs["路径"]` / `read("路径")`                     | 只读输入（`files` 参数预载：≤6 个、单个 ≤512KB、合计 ≤1MB）；键名去掉 `./` 前缀并折叠重复斜杠，结果里会列出实际键名；没传 `files` 时 `read()` 直接报错提示 |
| `write("路径", 内容)`                                 | 声明输出；**执行成功才落盘**，且路径再经 `resolveSafe()` 校验                                                             |
| `console.log/info/warn/error/debug`、`print`、`log` | 收集为 stdout（≤64KB，单行 ≤8KB）                                                                             |
| 返回值                                               | 脚本最后一条表达式的完成值（同 eval 语义）；对象/数组以 JSON 返回，字符串原样输出                                                       |
| 其他内建                                              | 标准 V8 内建（JSON/Math/Date/RegExp/Map/Set/Intl…）；**无网络、无文件系统、无模块加载**（JSVM 不支持 ES Module）                 |

**设计要点**：

- **文件进出必须显式**：原生侧不做任何路径判断，所有路径一律由 ArkTS 侧 `resolveSafe()` 校验后再读写——工作区边界只有一处实现，JS 本身拿不到逃逸能力。
- **每次新建引擎实例**：脚本之间无状态残留，单个脚本写坏引擎也不影响下一次。
- **执行放异步任务**：JS 是同步阻塞的，放 UI 线程会直接卡死界面（官方文档明确 `execute` 不可中断、不支持异步）。
- **超时只能"放弃等待"**：JSVM-API 没有 `TerminateExecution` 一类接口，`while(true)` 无法从外部终止。ArkTS 侧用 `Promise.race` 式等待：超时先把错误交还模型，那段代码仍在后台线程里跑；累计 `WORK_JS_MAX_ABANDONED`(2) 次后本会话停用 `run_js`（宁可在这一步降级，也不能让应用持续满核耗电）。**排查超时先看死循环与循环规模。**
- **资源上限**：VM 堆 256MB（`JSVM_CreateVMOptions.maxOldGenerationSize`）、源码 ≤128KB、单文件输出 ≤512KB（对齐 `WORK_WRITE_MAX_BYTES`）、输出总量 ≤4MB、≤16 个文件；所有上限在 native 侧再做一次收敛（越界取边界值），参数被滥用也不会突破边界。**堆是硬边界**：一次性生成超大数组/字符串触顶会直接终止进程，脚本要按块处理而不是把整份数据展开成一个巨大结构。

**维护注意（native 部分）**：

- 官方规范必须照做，否则会崩：`OH_JSVM_Init` 全进程只成功一次（重复调用返回 `JSVM_GENERIC_FAILURE`＝"已初始化"，属正常）；Scope 必须逆序关闭（HandleScope → EnvScope → VMScope → DestroyEnv → DestroyVM）；`JSVM_Value` 只能在 HandleScope 内创建、Scope 关闭后不可再用；`JSVM_CallbackStruct` 生命周期必须长于 `JSVM_Env`（本实现用文件级静态对象）；每次 JSVM-API 失败都要清理挂起异常，否则污染后续调用。
- `JSVM_CreateVMOptions` 的堆参数不被接受时会自动退回默认配置（不让工具因堆设置失败而完全不可用）。
- 新增 ABI 需同步 `entry/build-profile.json5` 的 `externalNativeOptions.abiFilters`（当前 `arm64-v8a` / `x86_64`，与项目其它原生依赖一致）。
- `libguncatjs.so` 依赖系统库 `libjsvm.so`（API 11 起随系统提供，不随 HAP 打包）。ArkTS 侧用的是静态 `import`（与官方样例一致），因此**若目标设备缺这个系统库，原生模块加载失败会连带影响工作模式启动**；要彻底隔离可改为在调用点用动态 `import()`。
- 改动 native 后**必须走实机构建**：`hvigor assembleHap` 会驱动 CMake/Ninja 编译并打包 `libs/<abi>/libguncatjs.so`；Node 侧 `test/guncat-harness` 只能做类型级检查（`libguncatjs.so` 由 `jsvm-shim.ts` 桩替代）。
- 真机自检：`run_js` 返回 `1+1 → 2`；`write()` 的产出能在工作区看到；语法错误/运行时异常返回可读报错（带 `run_js.js:行号`）；`while(true){}` 在超时后正常报错且界面不卡；`engineStatus()` 返回空串表示引擎可用（不可用时工具会直接给出原因）。

## 4. 新增工具的步骤（6 处）

1. `WorkFileService.toolDefs()`：登记工具 Schema（名称/描述/参数），这是模型看到的定义；`props0`/`props1`/`props2`/`props3` 构造属性表。
2. `WorkFileService.dispatchTool()`：加入分发分支（需要 `.ets` 能力时改在 `WorkToolRunner.execute()` 分发）。
3. 实现执行函数：返回 `ToolExecResult`（`ok`/`output`；`imageBytes`/`imageMime`/`imageName`、`imageUrl` 或旧形态 `imageDataUrl` 供 view_image 类工具注入视觉消息；请求前由循环优先上传 Files API 或透传 URL，失败才 base64）。
4. `AgentLoopService.buildWorkSystemPrompt()`：补充工具说明与使用纪律（保持逐字节静态；大段领域知识不要写这里——做成技能，见 3.3）。
5. 若会改变工作区内容，登记 `WorkFileService.isMutatingTool()`；纯只读工具登记 `isReadOnlyTool()`（可参与只读并发）。委托给 `HarnessTools` 的工具在 `HarnessTools.isMutating()/isReadOnly()` 登记。
6. `ChatBubbleView`：补 `toolIcon()` 与 `displayName()` 的 case（不补则回退通用扳手图标 + 原名）。
7. 需要原生能力时（如 `run_js`）：新建 `entry/src/main/cpp/{CMakeLists.txt,*.cpp}` + `types/lib<name>/index.d.ts`（+ `oh-package.json5`），在 `entry/build-profile.json5` 的 `externalNativeOptions` 里声明 CMake 路径与 `abiFilters`，ArkTS 侧 `import { … } from 'lib<name>.so'`。

> 涉及"教模型怎么用新工具"的内容（DSL 语法、格式规范、工作流），优先做成技能文档而不是堆进工具 description 或系统提示词——description 一句话说明用途即可，细节让模型 `load_skill` 自取。

## 5. 本地解析引擎与内存/主线程红线

**解析链**：`OfficeReader`（zlib.decompressFile 解包 OOXML → XML 文本节点抽取）、`PdfTextExtractor`（字节层对象表扫描 → ObjStm 顺序值展开 → 页面树资源继承 → ToUnicode CMap 映射 CJK → 内容流 `Tj/TJ` 解析 → 全流扫描兜底 + 诊断信息）、`Flate`（纯 TS DEFLATE/zlib 解压，SDK zlib 只有文件级 API）。

维护时必须守住三条红线（每条都有过线上事故）：

1. **禁止大字符串逐字符拼接**（`s += x` 循环 O(n²)）——曾把共享堆打爆（OOM）。大片段统一走 `bytesToString()`：字节拷入 UTF-16LE 缓冲后用 `util.TextDecoder` 一次性原生解码；`arrayBufferToBase64` 同样是全数值化生成 + 原生解码。
2. **重 CPU 解析必须分阶段让出主线程**——曾在兜底扫描全量解析字体流时触发 THREAD_BLOCK_6S appfreeze。`PdfTextExtractor` 用 `yieldNow()`（setTimeout 0）在对象表构建后、每页之间、兜底每个流之间让出；兜底扫描跳过字体/图片/超大流并做内容预检。
3. **所有片段转换必须设上限**：字典 64KB、ObjStm 2MB、CMap 1MB、内容流 4MB、单条文本解码 128KB、单行缓冲 100K 字符、整文件 16MB——防止异常/恶意文件打爆内存。

## 6. ArkTS 落地约束（踩过的坑）

- **`.ts` 不得 import `.ets`**（编译错误 10605999）。选扩展名前先画依赖方向：`ChatViewModel.ets` 需要引用 Office 生成/多模态等 `.ets` 模块，因此 ViewModel 本身必须是 `.ets`；`WorkFileService.ts` 只能依赖 `.ts`（ZipWriter 因此从 .ets 改成了 .ts）。
- **`.ets` 禁止匿名对象字面量类型**（arkts-no-obj-literals-as-types）。跨模块返回结构用命名类（如 `ParsedFileResult`、`ToolExecResult`）。
- **闭包不继承可空变量的收窄**：`let conv: X | null` 判空后，在 lambda 里仍可能报 possibly null——先落成非空局部量（如 `let emptyConv: Conversation = conv`）再进闭包。
- **目录列举 API 是 `listFileSync`**（该 SDK 无 `readdirSync`）；`mkdirSync(path, true)` 支持递归建目录。
- **import 必须置于文件最前**（注释除外），且所有 import 语句先于其他语句。
- **同一模块内标识符不得重名**（`CompileArkTS` 阶段报 `Cannot redeclare block-scoped variable`，`tsc` 却不报）：纯逻辑模块里多个函数各写一个 `let out` 就会编译失败——各函数用各自语义化的变量名。
- **`@State` 的观察是浅层的**：不要用 `@State` 持有一个自定义类实例并指望其**内部字段/嵌套数组**的变化触发刷新（`ForEach(this.x.items, ...)` 不会被观察到）。组件内派生的渲染数据一律用**数组/基本类型 `@State` + 整体重赋值**。真机事故：交互界面卡片因此停在骨架态，切走再切回会话（组件重建）才正常。
- **超长单行文本要显式换行**：JSON 等单行长文本必须 `WordBreak.BREAK_ALL` + 足够的 `maxHeight` + 可见滚动条，否则用户只能看到开头几行，误判"模型只写了这么多"。
- **不要在自动高度的容器里用 `height('100%')`**：交互界面的 `note`（提示条）早期用 `Row().height('100%')` 当左侧竖条，真机上被解析成几百 vp，把整条撑成一大片空白（文字只占两行）。**竖条改用 `border({ width: { left: 3 }, … })`**，高度完全由文字决定。只有父容器有显式高度时（进度条/柱状条的轨道）才可以用 `height('100%')`。
- PowerShell 管道改文件内容会把 UTF-8 按 GBK 重写导致中文乱码——修改源码一律用编辑工具，不用 shell 重写。

## 7. UI（Codex 式时间线）

- `ChatPage.buildWorkTimeline`：工作模式下整个会话渲染为**单容器时间线**——顶部唯一 🛠「工作模式」标识（含执行状态），下方按消息顺序排列：用户任务卡（品牌色）与 `WorkTurnView`。
- `WorkTurnView`（`@ObjectLink Message`）：CLI 式行内思考条（`图标 + 思考`，流式转圈 + 跑马灯，完成后标题缀「· 持续了几秒」占位文案，无底色）→ CLI 式行内工具行（`工具图标 + 短名 · 参数摘要 + 状态/耗时`，无底色块，点击展开参数与结果，展开区以左侧细竖线挂载）→ 正文（RichTextView）；思考/工具行带 16vp 水平边距，宽度与正文对齐；仅最终轮显示复制/导出/重新执行按钮；流式期间 33ms flush 定时器同步文本与步骤状态。
- 聊天模式完全沿用 `ChatBubbleView`（深度思考条同样为无底色行内样式），两条渲染路径互不影响。
- `WorkspaceBar`：工作区弹层（文件列表 + 上传/导出 zip/删除）；文件行按扩展名映射类别图标（`sys.symbol`：图片/表格/演示文稿/PDF/压缩包/代码/音视频等），未知类型回退通用文档图标。

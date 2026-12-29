# 交互模式架构（Intelligent UI）

> [← 返回 README](../../README.md)


交互模式不是第二套循环，而是**同一套 Agent Loop 的第二种交付形态**。维护时先记住这条边界：**循环、沙箱工作区、上下文压缩全部复用；按模式分叉的只有「系统提示词」「下发到请求里的工具面」与「正文渲染」三处。** 而分叉的重点是**纪律**（不是措辞微调）：工作模式是「多轮工具循环 + 长程交付」，交互模式是「默认零工具、一轮直出界面」—— 纪律既写进提示词，也**物理落实在下发的工具定义上**（见 [2.1](#21-工具面物理裁剪49--27)）。

## 1. 身份与会话模型

- **虚拟智能体**：`Constants.INTERACTIVE_AGENT_ID = 'interactive'`，由 `ChatViewModel.buildInteractiveAgent()` 注入 `agents` 列表**首位**（`ChatViewModel.restoreState()` 先 `unshift` 交互模式，再 `splice(1, 0)` 插入工作模式，所以分组里交互在上、工作在下）；`AgentDrawerView` 把它和工作模式一起归入「Agent引擎（推荐）」分组，`DswSidebar` 则归入「引擎」分组（`workAgents()` 判定两个 id）。
- **会话绑定**：`Conversation.mode = 'chat' | 'work' | 'interactive'`；已发送消息的历史会话继续固定 `agentId` 与模式。空消息会话是全应用唯一的统一草稿，`openDraftForAgent()` 只改待定 `agentId` / `mode`，不换会话 ID 或工作区；首次发送后归属才固化。启动时若已有草稿就保留其待定归属并打开，否则默认交互模式但不凭空创建，等用户新建、主动换挡、分享或首次发送。
- **界面跟随**：`ChatPage` 用 `vm.agentLoopMode`（work 或 interactive）代替原来的 `vm.workMode` 选择时间线、工作区面板、上传落盘路径等共享能力；只有文案类差异走 `loopModeTitle` / `loopModeHint` / `loopModeInputPlaceholder` / `loopModeEmptyDescription` / `loopToolLabel` 五个 getter。
- **深度思考**：与工作模式一致，进入即强制开启（工具行不显示该开关）；档位默认「**快速(Low)**」（`ChatViewModel.interactiveEffort`，存储键 `guncat_interactive_effort`），可在能力预设里切到均衡或关闭。
- **能力调度**：设置 →「能力」→「能力调度」选择交互模式提示词档位（九档，默认轻简；存储键 `guncat_interactive_tier`）。档位决定系统提示词主体、档位工具面与推荐思考强度，只影响交互模式；详见 [2.4](#24-能力调度九档位r77当前)。

### 1.1 文件入口：工作区是唯一去处（与工作模式同一条口径）

Agent Loop 模式（`work` 与 `interactive`）里**模型的文件入口是沙箱工作区，不是聊天附件**。三条入口都按这条口径走，门禁一律是 `vm.agentLoopMode`（**不是 `workMode`**——写成 `workMode` 时交互模式会掉进"附件分支"）：

| 入口 | 去向 | 实现 |
| --- | --- | --- |
| 工作区面板「上传」/ 输入框回形针 | 直接写工作区，不进附件区 | `ChatViewModel.uploadToWorkspace()`（`ChatPage.handleFileUpload()` 在 `agentLoopMode` 时改道到这里） |
| 输入框拍照按钮 | 直接写工作区，不进附件区 | `ChatViewModel.capturePhoto()` 的 `agentLoopMode` 分支（`saveUriFile`） |
| 系统分享 | 任意文件按 URI 异步直写工作区，不经附件大小上限或二进制预解析；图片另暂存一份附件 | `ChatViewModel.acceptSharedFiles()` → `syncSharedFileToWorkspace()` / `WorkFileService.saveUriFileDirect()` |

配套的四条不变式（改这块时不要破坏）：

1. **附件区在 Agent Loop 模式只保留图片退路**：非图片分享直接进工作区，不进入附件区；图片在直接落工作区后另读入附件区，保留“切回聊天模式后继续使用”的能力。`sendMessage()` 的 Agent Loop 分支不把 `pendingFiles` 变成 `Message.attachments`。
2. **发送前兜底同步**：分享到达时若还在聊天模式（没有工作区可用），文件只暂存；用户随后切到交互/工作模式直接发送时，`sendMessage()` 会先把它补写进当前会话的工作区（`syncStagedFilesToWorkspace`），写失败的留在附件区并提示，不静默丢弃。
3. **同一来源只落盘一次**：`ChatViewModel.workspaceSyncedSources`（`会话id\n源 uri → 工作区文件名`）挡住"分享到达同步一次 + 发送前兜底再同步一次"造成的重复副本。
4. **唯一草稿与旧数据合并**：只有 `messages.length === 0` 的会话是草稿。启动时 `consolidateEmptyDrafts()` 把旧版按智能体/模式留下的多条草稿合并到最新一条：`WorkFileService.mergeWorkspace()` 将各来源工作区条目搬入统一草稿，同名整体追加序号、不覆盖；合并失败的来源记录保留，下次启动继续。首次发送后消息数大于 0，模式随即固化，后续换挡不会修改历史会话。
5. **非图片自动采用工作模式**：系统分享或“打开方式”送入尚未发送的草稿时，只要文件中有任意非图片文件，就把草稿的待定归属改为 `work`；仍是同一个会话 ID 与工作区。待定归属在重启后保留；图片和已有消息的历史会话不触发自动切换。

### 1.2 输入命令：`/compact`

工作模式与交互模式共用输入框的斜杠命令面板；输入框最前面正处在尚未完成的 `/…` 命令片段时触发，与 `@` 工作区文件引用并存。候选由 `common/SlashCommand.ts` 统一登记，当前只有 `/compact` 一项：面板只显示中文标题「压缩上下文」与中文说明，不显示英文命令标签；协议值和选择后填入输入框的文本仍是 `/compact`，完整命令回填后不再继续提示补全。任务生成中也可展示候选并回填，点选只填入、不立即执行；用户发送后由 Agent Loop 路径按精确命令处理：空闲时直接压缩，生成中则作为命令项进入与普通插话共用的 FIFO 安全边界队列，等当前流式或工具回合完整结束后压缩活动窗口，并让后续步骤继续使用新窗口。命令不写成普通用户消息或模型补充文本；输入解析或语音监听期间不显示也不提交。聊天模式不支持该命令。手动压缩成功才替换后续模型请求使用的检查点，非中止的失败保留原历史并继续任务。完整约束见[Agent 上下文压缩与持久化](context-compaction.md)。

## 2. 提示词分叉

```text
ChatViewModel.executeWorkLoop(conv)
  → AgentLoopService.buildWorkSystemPromptFor(conv.mode, interactiveTier)
      mode === 'interactive' → buildInteractiveSystemPrompt(tier)   // 按档位缓存于 cachedInteractivePrompts
      mode === 'work'        → buildWorkSystemPrompt()
```

**当前（R77 能力调度）**：交互模式的系统提示词由 `InteractiveTierPrompt.assemble(tier, body, skills, toolIndex)` 统一组装，`tier` 来自设置页「能力调度」（默认轻简）。轻简档依旧是原来的快车道提示词（第 0 段 `PromptBuilder.interactivePrime()` + `GuncatUiPrompt.promptSection()` + 快车道底座 + `GuncatUiPrompt.INTERACTIVE_DUTY`，**组装结果与旧四段组装逐字节一致，有断言**）；其余八档在共享层之间插入一份**档位主体** `rawfile/interactive-tier-*.md`（原聊天引擎智能体的成熟提示词，逐字保留 + 少量适配）。分层、九档清单、组装顺序、工具面扩展与丰富度口径见 [2.4](#24-能力调度九档位r77当前) 与 [提示词适配说明](../prompts/interactive-tier-adaptation.md)。

**轻简档的历史设计（R75→R76）**：`buildInteractiveSystemPrompt()` = **`PromptBuilder.interactivePrime()`（最前方的一级标题「最高优先级 · 快」：身份 + 第一纪律 + 思考纪律）** + `GuncatUiPrompt.promptSection()`（guncat-ui lang 语法 + 组件清单 + **丰富度/组件选择优先级** + 交互闭环 + 输出顺序纪律 + 示例 + 反例）+ **快车道底座** `PromptBuilder.buildInteractive()`（工作区=素材区 + **裁剪后**工具名索引 + 真实数据纪律 + **极小技能索引**）+ `GuncatUiPrompt.INTERACTIVE_DUTY`（交付形态职责，收尾并给出回到开头的指针）。四段的**顺序由 `PromptBuilder.assembleInteractiveSystemPrompt()` 固定**（服务层只负责把四份文本传进去），拼接后**整体静态**、进程内缓存一次，KV 缓存前缀与工作模式同样逐字节稳定。能力调度上线后四段仍逐字节保留，只是外面多了一层档位组装。

**为什么纪律必须放在最前方**（R76）：交互模式的提示词里有 **8.3k 的组件清单**，而模型是**顺序读**的 —— "要快"原来写在底座的 85% 处，等于先让模型读完一整套语言契约才开始考虑纪律。现在把它抽成唯一的一级标题放在第 0 段，并写明"与下文任何内容冲突时以本节为准"：**先立规矩，再给语言能力**；同时 `INTERACTIVE_DUTY` 末尾保留一句指针（"速度与工具纪律以开头那一节为准"），首尾各出现一次、中间不复述。顺序本身有断言钉住（`assembleInteractiveSystemPrompt()` 放在纯逻辑层而不是服务层，就是为了能被 `test-core.mjs` 测到）。

**为什么不复用工作模式的提示词底座**（这是本节最需要维护者记住的一条）：`PromptBuilder.build()` 里的身份/四步法/工作流程/输出丰富性/交付前自检清单，全都是为「多轮工具循环 + 长程交付」写的——"复杂任务先用 `todo_write` 建清单""命中技能第一步必须 `load_skill`""交付前用 `list_files` 核验"。这些规则放在工作模式里是对的，放在交互模式里就变成模型**先跑一串和界面无关的工具调用**，用户干等一个本可以直接渲染的卡片。所以交互模式只保留四块底座：**身份（快）＋工作区（素材区，文件树已在运行时快照里）＋工具名索引（`PromptBuilder.buildToolNameIndex`，取的是裁剪后的工具面，与请求里真正下发的定义同源，只列名字不写用法规则）＋真实数据纪律**；行为约束集中成一句"默认零工具，工具是破例"。身份段里还带一段 **`# 思考纪律: 短`**：交付物是界面，**思考是纯延迟**，所以它只做三件事（定界面骨架 → 定数据来源 → 定标题与结论），并明确禁止在思考里复述界面语法与组件清单、先草拟正文、逐位心算数字、反复权衡"要不要再画一个图"，长度目标是几句话或几个短条目。此前这一侧没有任何思考预算——正文与工具纪律写得很紧，唯独推理过程没说长度，模型就把语法与组件清单在思考里重念一遍。界面的语言契约、丰富度、示例、反例仍全部来自 `GuncatUiPrompt`，两处不重复。实测提示词从 **36.7k 字符降到 22.8k 字符**（其中行为纪律段 15.6k → 1.7k），首答 TTFT 与输入 token 同步下降。

### 2.2 一条规则只留一个家（提示词精简，23.9k → 21.4k）

**交互模式提示词的真正体积**（R75 实测，14 段累加，共 **23865** 字符）：组件清单 `8297`（35%，76 个组件平均 106 字符/行 —— 就是签名 + 枚举取值，挤掉等于让模型猜参数）、RICHNESS `3462`、EXAMPLES `3068`、底座 `2473`（身份 1146 + 工作区 265 + 裁剪后工具面 872 + 真实数据 190）、ANTI_PATTERNS `1544`、INTERACTIVE_DUTY `1457`、SYNTAX `1231`、INTERACTION `1244`、STREAMING `444`、技能索引 `322`、PREAMBLE `323`。精简后 **21361**（组件清单占 39%）。

> 想要当前全文：`cd test/guncat-harness && node setup.mjs && node dump-interactive-tiers.mjs`，输出即九档的"结构一览 + 逐段全文"（`docs/prompts/interactive-tiers/`）并刷新轻简预览 `docs/interactive-prompt-preview.md`。旧的 `dump-interactive-prompt.mjs` 仅作旧格式对照保留。

**水不在组件清单里，在"同一条规则被写了好几遍"**。规则是逐轮真机反馈攒起来的，每加一轮就在最顺手的段落里再说一遍，于是：`入口按需给` 5 处、`不要重复数据` 3 处、`真实数据/绝不编造` 3 处、`$变量不自动展开` 2 处、`root 必须第一行` 3 处、`位置参数` 3 处。**代价不只是 token**：模型要在思考里把这些重复表述对齐，正是"思考冗长"的一部分。

所以定了一条维护规则 —— **一条规则只留一个解释最全的家，其余地方不再复述**：

| 规则 | 家 |
| --- | --- |
| 语法（root/位置参数/引用/表达式/`$变量`展开） | `SYNTAX` + 组件清单开头的两句 |
| 组件怎么选、丰富度分层配方 | `RICHNESS` |
| 行为纪律（快、零工具、思考预算、长程工具一律不用） | **最前方的一级标题** `interactivePrime()`（R76 起；末端只留指针） |
| 真实数据、绝不编造 | 底座 `interactiveTruth()` |
| 入口按需给 | `INTERACTION`（讲清何时给）+ `ANTI_PATTERNS`（给判定标准） |
| 交付形态（只有程序、往丰富靠） | `INTERACTIVE_DUTY` |

按这条规则做的三件事：**① `ANTI_PATTERNS` 只留"别处没说过的失败模式"**（JSON 当程序、代码围栏截断、组件名不在清单、数字带单位字符串、Markdown 写回答），把复述 SYNTAX/RICHNESS 的 7 条删掉或压成一行（1544 → 840）；**② `INTERACTIVE_DUTY` 收敛回"只讲交付形态"**，删掉入口/真实数据/文字怎么放/连续调参/mermaid 这些别处已有权威表述的条目（1457 → 650）；**③ `EXAMPLES` 的示例 1 与 `RICHNESS` 的"✅ 合格"示例本是同一个"季度销售复盘"程序**，只保留其中唯一示范的部分（分组柱状图 + 双 `Series`），KPI 三卡与表单由 `RICHNESS` 承担（3068 → 2205）。合计 **23865 → 21361 字符（−10.5%）**。

**不动的部分**：组件清单（能力）、`SYNTAX`（语言契约）、`RICHNESS` 优先级表（对抗"文字 + 表格"的主要抓手）、`EXAMPLES` 的 ❌/✅ 对照与另外两个示例（各是唯一示范）。

> **权衡**：没有评测集，这类删减只能靠"每条规则都还有唯一的权威表述"来保证不丢规则（并有断言钉住），**recency 上的重复reinforcement 是会变少的** —— 真机若发现某条老毛病复发，把那一句加回它最合适的家即可，不要重新铺到所有段落。

### 2.3 纪律前置：「快」是整段提示词第 0 段的一级标题（R76）

**问题**：精简之后，"快"这条第一纪律仍然待在**底座的 85% 处** —— 前面隔着 8.3k 的组件清单、3.5k 的丰富度、2.2k 的示例。模型是**顺序读**的：它先读完一整套语言契约，才开始看"默认零工具、思考要短"，等于纪律被放在了长上下文的尾部。

**做法**：把纪律整体抽成 `PromptBuilder.interactivePrime()`，由 `PromptBuilder.assembleInteractiveSystemPrompt()` 固定为**第 0 段**（服务层只传四份文本，顺序不在服务层）：

| 位置 | 段 | 内容 |
| --- | --- | --- |
| 第 0 段 | `interactivePrime()` | 唯一的一级标题 `# 最高优先级 · 快（本模式第一纪律）` + `> 本节与下文任何内容冲突时, 以本节为准。` + 身份一句话 + 零工具/破例四类/一律不用/不要 ask_user_question/导出简化流程 + `## 思考纪律: 短` |
| ② 起 | `GuncatUiPrompt.promptSection()` | 语言契约（语法/组件/丰富度/交互/示例/反例）—— **先立规矩，再给语言能力** |
| ⑩ 起 | 底座 `buildInteractive()` | 素材区 / 裁剪后工具面 / 真实数据 / 技能索引 |
| ⑭ | `INTERACTIVE_DUTY` | 交付形态 + 一句**回到开头的指针**（"速度与工具纪律以开头那一节为准"）|

配套的三点：

1. **底座不再重复纪律**：`interactiveIdentity()` 已删除，其内容全部上移；底座只剩工作区/工具面/真实数据/技能索引。
2. **尾段只留指针**：`INTERACTIVE_DUTY` 删掉"快"与"一律不用"清单（1544 那轮已先收敛一次，这里再 650 → 449），改成"见本文档最开头的「最高优先级 · 快」"。于是纪律**首尾各出现一次**（前端立规 + 末端收口），中间不复述 —— 既拿到开头的"宪法"位置，也保留尾部的 recency。
3. **顺序进断言**：`assembleInteractiveSystemPrompt()` 放在纯逻辑层（`common/PromptBuilder.ts`）而不是服务层，`test-core.mjs` 才能断言 `assembled.indexOf('# 最高优先级 · 快') === 0` 以及"快 → 契约 → 素材区 → 职责"的先后关系。**谁把 primer 挪走或让别的段插到它前面，测试立刻红。**

体量：21361 → **21287** 字符（移除 identity 1044、新增 prime 1171、DUTY 650 → 449）。本轮**不追求变小**，追求的是"纪律在模型读到语言契约之前就已经立下"。

### 2.4 能力调度：九档位（R77，当前）

**要解决的问题**：交互模式原来的提示词是 agent loop 架构工程师为"快"写的（默认零工具、一轮直出）；聊天引擎里另有一批由提示词工程师长期打磨的智能体提示词（轻简 / 效率 / 专家 / 经典 / 论文转换 / 法律检索 / 深度研究 / 信息筛滤 / LLM 评估），效果更成熟。随着聊天引擎逐步淘汰，这批提示词会闲置。能力调度把它们吸收成交互模式的可选**档位**：**提示词主体逐字保留、只做少量交付形态适配**，用户在设置里按任务复杂度挑档。

**入口**：设置 → 能力 → 能力调度（`SettingsPage` 的 `tier` 详情页，九档单选）；持久化键 `guncat_interactive_tier`；`ChatViewModel.interactiveTier` 是唯一状态源，下发给 `buildWorkSystemPromptFor(mode, tier)` 与 `toolDefsForMode(mode, webSearchEnabled, tier)`。切档会同时把交互模式思考强度调到该档推荐值（仍可在模型弹层手改）。

**九档**（`common/InteractiveTiers.ts`，顺序即设置页/导出文档顺序）：

| id | 名称 | 移植来源 | 档位主体（rawfile） | 默认思考 | 追加工具 |
| --- | --- | --- | --- | --- | --- |
| `lite` | 轻简 | 原交互模式提示词（逐字节复用） | — | low | — |
| `efficiency` | 效率 | `Guncat 3.0-Flash_prompt_ZH_CN.md` | `interactive-tier-efficiency.md` | low | `record_search` |
| `expert` | 专家 | `Guncat 3.0-Pro_prompt_ZH_CN.md` | `interactive-tier-expert.md` | high | `record_search` `todo_write` |
| `classic` | 经典 | `Guncat 2.5-lite _prompt.md` | `interactive-tier-classic.md` | high | `record_search` |
| `paper` | 论文转换 | `Guncat Cnvt-Paper_prompt.md` | `interactive-tier-paper.md` | low | — |
| `legal` | 法律检索 | `Guncat Srch-Law V1.0-prompt.md` | `interactive-tier-legal.md` | high | `record_search` `todo_write` |
| `research` | 深度研究 | `Guncat Srch-Research-prompt.md` | `interactive-tier-research.md` | high | `record_search` `todo_write` |
| `sift` | 信息筛滤 | `Guncat Srch-Sift-prompt.md` | `interactive-tier-sift.md` | high | `record_search` |
| `eval` | LLM评估 | `Guncat Eval-LLM_prompt.md` | `interactive-tier-eval.md` | high | `record_search` `todo_write` |

四个通用档位原始提示词有中英两版，档位统一用中文版（与交互模式环境语言一致）；英文版继续留给聊天引擎，不动。

**分层（哪些共用、哪些按档）** —— 这是改这块提示词前必须先看的一张表：

| 层 | 内容 | 谁提供 | 共用方式 |
| --- | --- | --- | --- |
| 档位声明 | 身份 + 第一纪律 + 工具面政策 + 思考政策 + 丰富度口径（唯一的一级标题） | `InteractiveTierPrompt.tierPrime()` | 每档不同；轻简 = 原 `interactivePrime()` |
| 界面语言契约 | guncat-ui 语法 / 组件清单 / 交互闭环 / 流式顺序 / 示例 / 反例 | `GuncatUiPrompt` | 全档共用 |
| 丰富度 | 选择优先级表 + 分层配方 + 数量口径 | `GuncatUiPrompt.richnessForTier()` | 结构全档共用；数量口径按档替换（轻简 8~14 够用、其余「越多越好」） |
| 档位主体 | 角色/思维链/执行模式/工具方法论/反幻觉/领域工作流/输出模板/知识库 | `rawfile/interactive-tier-*.md` | 每档一份（轻简无）；迁移时逐字保留 + 只在约定锚点加适配块 |
| 环境底座 | 工作区 / 本档工具面 / 真实数据纪律 / 技能索引 | `InteractiveTierPrompt.workspace()/tools()/truth()` | 全档共用；轻简=素材区口径，其余=素材区+产出区口径 |
| 职责收尾 | 程序之外不写文字 / 往丰富一侧 / 冲突裁决（最后解释权） | `InteractiveTierPrompt.duty()` | 全档共用；按档位名参数化 |

**组装顺序（`InteractiveTierPrompt.segments()` 单一事实源，段间空行）**：

1. ① 档位声明（必须第一段：模型顺序读，契约段有 8k+ 组件清单，纪律写后面等于没写）
2. ②~⑨ 界面语言契约（⑨ 反例清单收尾）
3. ⑩ 档位主体（轻简无）
4. ⑪~⑭ 环境底座（工作区 → 本档工具面 → 真实数据 → 技能索引）
5. ⑮ 起手式
6. ⑯ 交付形态职责（最后解释权）

**输出丰富度口径**：轻简保持原文「典型 8~14 个组件是常态，不是越多越好」；其余档位把这一段换成「组件与篇幅：越多越好，12~20+ 个组件是常态、不设上限，宁多勿少」——这是 Guncat 系列「输出丰富性原则」在交互模式下的计量方式（组件/卡片/图表/层数/内容长度，越丰富越好），选择优先级表与分层配方仍全档共用。八档还明确**长文与卡片并行**：原文字数与详尽度一字不删，但长文段落不计入组件数量，每 1~2 个主要小节至少配 1 个卡片块 / 图表 / 指标卡 / 可交互控件（整份界面 8~12 个以上）；参数、口径、维度、时间窗等自然可调的优先做成 `Form` / `Slider` / `SwitchGroup` / `RadioGroup` / `Select` / `Chips` / `OptionCards` 控件（仍只在确有真实动作时给入口）。

**工具面**：基础 27 个（见 2.1）不动；`InteractiveTiers.extraTools` 只在检索/多阶段档位追加 `record_search`（检索留痕到 `.searches.md`）与 `todo_write`（长流程清单）——**轻简档与论文转换档仍是 27 个**，物理裁剪的纪律不被破坏。`ToolRegistry.interactiveWhitelist(tier)` 是唯一入口。

**缓存与回退**：系统提示词按档位缓存在 `AgentLoopService.cachedInteractivePrompts[tier]`，`lastPromptBudget` 取最后一次组装结果；工具面缓存键是 (联网开关, 档位)。档位主体 md 由 `AgentLoader.loadInteractiveTierPrompts()` 在 `ChatViewModel.restoreState()` 里随 agents 一起读入内存；**某个档位文件缺失/为空时 `buildInteractiveSystemPrompt()` 回退轻简档**，不会交付一份没有业务主体的空壳提示词。

**导出与测试**：`test/guncat-harness/dump-interactive-tiers.mjs` 从真实模块 + rawfile 导出九档完整提示词到 `docs/prompts/interactive-tiers/`（并刷新轻简预览 `docs/interactive-prompt-preview.md`）；`test-core.mjs` 里新增的「能力调度」与「迁移」断言钉住：九档齐全/轻简逐字节复用/工具面只增不删/丰富度口径切换/组装顺序/迁移标题保留率/净增/无一级标题/无 TODO。适配说明见 [docs/prompts/interactive-tier-adaptation.md](../prompts/interactive-tier-adaptation.md)。

### 2.1 工具面物理裁剪（49 → 27）

**纪律挡不住"工具就摆在那儿"。** R69 那一轮只改了提示词——工具定义照旧 45 个全量下发，靠一句"默认零工具"约束模型。真机反馈是：模型仍然会顺手调 `todo_write` 建清单、`load_skill` 加载技能、甚至 `subagent` 派子代理——因为这些 schema 就摆在它的可用工具列表里，提示词里的"请不要用"和眼前的工具清单打的是对手仗。所以这一轮改成**物理裁剪**：`AgentLoopService.interactiveToolDefs()` 在下发前把工具定义过一遍 `ToolRegistry.filterInteractive()`，白名单**只留四类场景**（`common/ToolRegistry.ts` 的 `INTERACTIVE_TOOL_WHITELIST`）：

| 场景 | 保留的工具 |
|---|---|
| 读素材（用户上传的文件） | `list_files` `read_file` `search_files` `glob` `grep` `parse_document` `search_pdf` `pdf_to_images` `view_image` `read_docx` `read_xlsx` `read_ppt` |
| 算真实数字 | `run_js` `transform_file` |
| 核实外部事实 | `web_fetch` `local_web_search` |
| 出文件（用户明确要导出） | `write_file` `append_file` `create_dir` `write_csv` `write_svg` `write_docx` `write_xlsx` `write_pptx` `download_file` `list_skills` `load_skill` |

被裁掉的 22 个：`todo_write`、`goal_create` / `goal_get` / `goal_update`、`schedule_create` / `schedule_list` / `schedule_delete`、`subagent`、`session_search`、`ask_user_question`、`edit`、`str_replace_editor`、`delete_file`、`move_file`、`edit_docx` / `edit_xlsx` / `edit_ppt`、`record_search`、`shell`、`run_python`、`extract_skill_assets`（Skills v2 新增，释放脚本/模板不进入交互模式）。

维护这条边界要注意三件事：

1. **三个消费点必须取同一个返回值**。工具定义是请求前缀的一部分，`ChatViewModel.runStepWithOverflowRetry()`（主循环 + 溢出重试）与上下文压缩 `compactWorkHistoryIfNeeded()` → `summarizeHistory(..., toolOverrides)` 都传 `AgentLoopService.toolDefsForMode(loopMode, webSearchEnabled, interactiveTier)`；其中压缩请求刻意复用上一请求的完整前缀以命中 KV 缓存，工具面一旦不一致，整段前缀的缓存全部作废。`interactiveToolDefs()` 内部做了按 (联网开关, 档位) 分档的缓存，避免热路径上每轮重复过滤；第三个参数即档位 id（工作模式忽略）。
2. **新增工具默认不进交互模式**。白名单是**正表**：新工具想出现在交互模式，必须显式加进 `INTERACTIVE_TOOL_WHITELIST`（并同步这里的表格），否则默认只有工作模式看得到。这是有意的默认方向——交互模式的价值是快，不是能力全集。
   - **例外是能力调度档位**：`InteractiveTiers.extraTools` 允许在基础白名单之上按档追加（检索/多阶段档位的 `record_search` / `todo_write`），实现仍是"白名单 + 追加表"两处显式声明，不是放开全量。轻简档与论文转换档没有追加项。
3. **顺序不能变**。`filterInteractive()` 保持定义原有的物理顺序（只做过滤、不重排），否则相邻轮次的请求前缀会抖动。

同一口径也用在**技能段**上：`SkillDirectoryFormatter.interactiveIndex()`（只列 frontmatter `interactive: true` 的四支导出格式技能；不再保留硬编码 id 后备表，旧 `data` 已删）替代原来的整段技能目录 —— 交互模式的产出是界面，做界面不需要任何技能，只有"用户明确要产出 Word/Excel/PPT/SVG 文件"时才 `load_skill`。技能段自带标题与纪律，`PromptBuilder.buildInteractive()` 原样拼上、不再套一层"技能库"说明。

**回归护栏**（两组，`test/guncat-harness/test-core.mjs`）：

- **提示词纪律**："快车道底座不复用工作模式的行为纪律"——谁把 `# 工作流程` / `四步法` / `交付前自检清单` / `# 输出丰富性原则` 拼回交互模式，测试立刻变红；
- **工具面裁剪**："49 个工具只下发 27 个""保留四类场景""裁掉长程/维护/改稿/问询类""裁剪保持原有顺序""白名单里的工具都是真实工具名""技能段只列四支 interactive 格式技能"——谁把长程工具放回白名单，同样立刻变红。

**「丰富度」一节（`GuncatUiPrompt.RICHNESS`，约 3.3k 字符）是引导模型产出复杂界面的主要抓手**：只写"一段文字 + 一张表格"在语法上完全合法、但在体验上等于退回普通聊天，而这是模型最容易偷懒的地方，所以单独成段并给了强对照。它包含四块：

1. **组件选择优先级表**：每行「要表达的内容 → 优先用 → 不要退化成」。例如关键数字与同比用 `OverviewCardBlock` + `MetricIndicatorInline` 而不是写进句子；构成用 `PieChart`/`SingleStackedBarChart`、趋势用 `LineChart`/`AreaChart`、排名用 `HorizontalBarChart`、达成率用 `RadialChart`、多维对比用 `BarChart`/`RadarChart`，表格只用于"需要逐行精确核对"的场合且必须有看得懂的上层。
2. **分层配方**：抬头（`CardHeader`）→ 结论（指标卡/`Callout`）→ 可视化（图表/图片墙/`Steps`/`TagBlock`）→ 明细（`Table`/`EntityList`/`ListBlock`）→ 操作（`Form`/`OptionCards`/`Buttons`），**典型 8~14 个组件是常态**。
3. **防堆砌**：同一份数据不要原样说三遍——指标卡给总量与同比、图表给趋势与分布、表格给逐行明细，三者必须互补（这一条是为了避免"为了丰富而重复"走向另一个极端）。
4. **同一份数据的「不合格 vs 合格」对照**：❌ 只有 `TextContent` + `Table`；✅ 抬头/指标卡/折线/环形/明细表/表单分层组织。

**末尾的「入口」也改成按需给（同日第十五次）**：追问块组件下架后，模型仍然在每轮末尾挂一组按钮 —— 问它原因，它说是因为有一条硬性约定「每轮回答都要给下一步入口，且入口必须和当前数据直接相关」，于是它把这条当默认动作执行（给一个读文件的任务配「再读一次 / 追加一行再读」）。**问题出在规则本身，不是在组件**。所以把"每轮都要给"这条要求整体删掉，改成**按需给**：
- 语法段：`想引导下一步` → `只有确实存在「和当前数据直接相关、点一下就推进」的动作时才给入口`；
- 分层配方第 5 层 `操作层` → **`操作层(可选)`**（"大多数回答在明细层结束就够了，每轮硬塞收尾按钮 = 模板感"）；
- 丰富度优先级表：`| 下一步入口 |` → `| 需要用户操作时 |`，右列明写"每轮都硬塞一组收尾按钮"是反例；
- 反例清单：点名为"每轮都在末尾塞一组收尾按钮/入口"，并给出**判定标准**——不是"和内容相关"，而是"**用户大概率真会点它**"（"再读一次文件""把刚才的再跑一遍"这类一律不加）；
- `INTERACTIVE_DUTY` 第 4 条：`每轮都要给"下一步的入口"` → **`入口按需给，不按轮给`**；
- 示例 1 末尾补一句说明：示例里的 `tune*`（表单/按钮）是"确实存在换口径重算这个动作"才有的，**不是格式要求，不要照抄成每轮挂一组**；示例 2 标题改成"…+ 用户确实要推进时的动作按钮"。
- 断言：新增"全篇不再有'每轮都要给入口'的硬性要求"（同时在位的还有"追问块全篇不出现""组件清单里没有" "仍注册仍能解析"）。单测 500 → 501。

**追问块组件彻底下架（同日第十四次）**：`FollowUpBlock` / `FollowUpItem` 从提示词里连名字都不出现（`UiComp.promptHidden`，`promptSection()` 过滤），模型看不到就不会再生成；**组件本身照旧注册、照旧能解析与渲染**（历史消息与外部程序里的追问块仍然兼容 = 接口兜底）。

配套改动：`STREAMING` 里原来的"不要 6 个元素写成 20 个元素"改成"组件数量不是越少越好，8~14 个分层清晰是目标"；`ANTI_PATTERNS` 增加三条（偷懒的文字+表格组合、把结构化指标塞进正文、为丰富而重复数据）；`INTERACTIVE_DUTY` 增加"默认往丰富那一侧靠"；`REPAIR_SYSTEM`/`REPAIR_INSTRUCTION`（主回答没产出程序时的补救）也从"3~5 个元素"改为要求分层与图表。**共 17 条提示词断言**在 `test/guncat-harness/test-core.mjs` 里守住这些内容，避免以后改提示词时被无声删掉。

上下文压缩（`compactWorkHistoryIfNeeded`）在生成摘要与投影模型窗口时都会用**同一个 `loopMode`** 取系统提示词，并沿用该模式的工具面和档位，因此压缩/重启恢复后不会串模式。压缩成功后持久化的是检查点，完整界面历史仍保留在 `Conversation.messages`；后续请求由“摘要 + 保留的用户原话 + 边界后消息”投影，失效则回退完整历史，详见[Agent 上下文压缩与持久化](context-compaction.md)。

## 3. 语言：guncat-ui lang（模型看到的契约 = 我们解析的契约）

`common/GuncatUiLang.ts` 是**语言核心**（词法 → 语法 → 求值 → 围栏切分），`common/GuncatUiLibrary.ts` 是**组件库单一事实源**（组件名 / 分组 / 描述 / **位置参数表**）。同一张组件表同时驱动三件事：**系统提示词里的组件清单**、**解析阶段的参数映射与类型转换**、**渲染阶段的合法性判断**。三者共用一张表，「模型看到的」才等于「我们解析的」也等于「我们能画的」。

设计对齐参考项目 [open-intelligent-ui](https://github.com/thesysdev/openui) 的 OpenUI Lang（见 `docs/reference/openui-lang-spec.md`）：**按行语句 + 位置参数 + 可前向引用**。

```text
root = Card([header, lead, kpis, chart, detail, tune])      ← 第 1 行: 外壳先出现
header = CardHeader("季度销售复盘", "2024 Q1–Q4")
$metric = "revenue"                                          ← $变量 = 响应式绑定
lead = TextContent("全年营收 **1,284 万**, 同比增长 18.6%。")
kpis = OverviewCardBlock([kpi1, kpi2])                       ← 可前向引用: kpi1 下面才定义
chart = BarChart(["Q1","Q2"], [s1, s2], "grouped", "季度")
s1 = Series("2023", [241, 268])
tune = Form("tune", tuneBtn, [tuneField])
tuneField = FormControl("按哪个口径看?", RadioGroup("metric", [RadioItem("营收","","revenue")], "revenue", $metric))
tuneBtn = Buttons([Button("换口径重算", Action([@ToAssistant("按客户数口径重新分析")]), "primary")])
```

**语法规则**（提示词里逐条给出，模型照抄）

| 规则 | 说明 |
| --- | --- |
| 语句 | 每行 `标识符 = 表达式`；`root = Card([...])` 必须存在且写在第一行 |
| 参数 | **位置参数**（顺序即签名顺序）。写 `CardHeader("标题")`，**不能**写 `CardHeader(title: "标题")` |
| 表达式 | 字符串 / 数字 / `true`·`false` / `null` / 数组 `[...]` / 对象 `{键: 值}` / 组件调用 / 引用 |
| 引用 | 可前向引用（hoisting）；**每个定义出的标识符都必须被引用**，否则不会渲染 |
| 运算 | `+ - * / %`、`== != > < >= <=`、`&& \|\| !`、三元 `a ? b : c`、成员 `obj.f`、下标 `arr[0]` |
| 绑定 | `$变量 = 默认值`；把 `$变量` 传给控件的绑定参数即可双向绑定 |
| 内置函数 | `@Count @Sum @Avg @Min @Max @Round @Abs @Floor @Ceil @Len @Join @Upper @Lower @Pct @Coalesce @Filter @Sort`，以及 `@Each(arr, "item", 模板)` 逐项展开 |
| 动作 | `Action([@ToAssistant("文本"), @Set($x, 值), @Reset($x), @OpenUrl("https://…")])` |
| 注释 | `//` 或 `#` 行注释（会被剔除） |

组件库共 **78 个组件**，分 9 组：根与内容 / 布局 / 表格与数据 / 图表 / 指标与文本 / 卡片块 / 列表 / 表单 / 按钮与图标。渲染器为每个组件都给出原生 ArkUI 实现：

| 组 | 组件 |
| --- | --- |
| 根与内容 | `Card` `CardHeader` `TextContent` `MarkDownRenderer` `Callout` `TextCallout` `Summary` `Image` `ImageBlock` `ImageGallery` `CodeBlock` `Separator` `InlineHeader` `TagBlock` `Tag` `EntityList` |
| 布局 | `SectionBlock` `SectionItem` `Tabs` `TabItem` `Accordion` `AccordionItem` `Carousel` `Steps` `StepsItem` |
| 表格与数据 | `Table` `Col`（列式：每列自带一列数据） |
| 图表 | `BarChart` `LineChart` `AreaChart` `HorizontalBarChart` `PieChart` `RadialChart` `SingleStackedBarChart` `Series` `RadarChart` |
| 指标与文本 | `Text` `BoldText` `IconText` `ImageText` `MetricIndicatorInline` `MetricIndicatorWithStrikethrough` |
| 卡片块 | `SnippetCardBlock` `OverviewCardBlock` `ContextCardBlock` `CompositeCardBlock` `VisualCardBlock`（及各自 Item） |
| 列表 | `ListBlock` `ListItem` |
| 表单 | `Form` `FormControl` `Input` `TextArea` `Select` `SelectItem` `DatePicker` `Slider` `RadioGroup` `RadioItem` `CheckBoxGroup` `CheckBoxItem` `SwitchGroup` `SwitchItem` `Chips` `ChipItem` `OptionCards` `OptionCard` |
| 按钮与图标 | `Button` `Buttons` `IconButton` `Icon` |

**容错与限额**（`UiLimits`）：源码 ≤200k 字符、语句 ≤400、表达式嵌套 ≤24、数组 ≤600、子元素 ≤200、文案 ≤4000 字符、绑定 ≤64 个。

刻意"迁就"模型的写法（都是实践中真实出现的，曾导致卡片空壳或整块消失）：

| 模型写法 | 处理 |
| --- | --- |
| 输出被截断（最后一行没写完） | 未闭合的括号/字符串**自动补齐**（`UiAutoClose`），未写完的那条语句丢弃，**已写完的全部保留** |
| 引用了还没定义的变量 | 该值暂时为空，等定义流进来再出现（不报错、不中断） |
| 忘了写 `root` | 退回"第一个组件语句"当入口；**一个组件语句都没有**才判定为"界面残缺"并触发一次重新生成 |
| 参数写成键值 `CardHeader(title: "x")` | 位置参数才是契约；键值写法不被支持，模型会被提示词与反例清单纠正 |
| 用了没登记的组件名（`Chart` / `markdown` / `Card2`） | **丢弃该组件并记录诊断**（保留会渲染成莫名空卡片，更难排查）；界面底部可展开「诊断」看到具体名字 |
| 必需参数缺失 / 类型不符 | **不丢弃组件**：数字串转数字、单值包成数组、缺必需参数用安全默认值，并在诊断里记录（聊天场景里"少一个字段"远好于"整块消失"） |
| 语句里混入散文或垃圾行 | 不是 `标识符 = 表达式` 形态的行被静默跳过，其余语句照常渲染 |
| 同名语句写了两遍 | 后者覆盖前者（对齐参考实现） |
| 把程序写在 ` ```guncat-ui ` 或 ` ```openui-lang ` 围栏里 | 同样接受；其它语言的围栏（` ```json ` / ` ```python `）按普通 Markdown 代码块渲染 |

> 与参考实现的一处**有意偏离**：参考实现在必需参数缺失时**丢弃整个组件**（借 validation error 逼模型写对）。聊天场景里这会让用户直接看不到内容，所以这里改成"用安全默认值渲染 + 记录诊断"。

## 4. 渲染与流式成形

```text
assistant Message.content（整段界面程序，或 ```guncat-ui 围栏 + 前后正文）
  → GuncatUiParts.build(content, finalized)        // common/GuncatUiParts.ts
      ├─ TEXT 片段 → RichTextView（Markdown 渲染）
      └─ UI 片段   → GuncatUiView（@Prop programText + complete + truncated + locked + stateJson + onInteract）
```

- **从「一个 JSON 块」到「一段程序」**：旧实现用 ` ```guncat-ui ` + 严格 JSON 交付，一旦被输出上限截断就**整块作废**（只能靠额外的 JSON Output 请求重做）。改成按行语句后，截断只损失最后一条没写完的语句，**界面主体照常渲染**——"自动续写/重做"从主路径降级成兜底。
- **宽度约定**：`GuncatUiView` 的根容器左右各留 `edge()=16vp` 内边距，使界面里的**文字**与同一条消息的正文（RichTextView 的 16vp）左右对齐 —— 否则界面文字行宽会比正文更宽，观感像"溢出到气泡边缘"。**表格刻意不做通栏**（表头底色与每列文字都从最左侧开始，比正文宽出去就会显得"整块偏左/歪了"）；只有图表 / 图片 / 图片墙 / 轮播这类"本身没有左对齐文字"的组件在**顶层**时用 `bleed(topLevel)` 抵消这层内边距拿到通栏宽度，`renderNode(el, topLevel)` 的 `topLevel` 只在 root 的 Card 直接子项里为 `true`（嵌套在卡片里的同款组件不会被推出去）。脚注区（截断提示 / 诊断 / 原始输出）也补上同样的内边距以保持左对齐。
- **界面里的文字一律可长按自由复制**：卡片里的字是模型写出来的**内容**（标题 / 正文 / 表格单元 / 指标值 / 列表项 / 代码），用户常要把某一句摘出来用，所以 `GuncatUiView` 里每个**内容型** `Text` 都挂了 `.copyOption(CopyOptions.LocalDevice)` —— 官方语义是"长按文本会弹出文本选择菜单，可选中文本并进行复制、全选操作"（ArkUI 的 `Text` 默认是 `CopyOptions.None`，不挂就长按没反应，这也正是"卡片文字无法长按复制"的根因）。
  **唯一的例外是交互控件标签**：按钮 / 选项卡 / 单选多选药丸 / 下拉项 / 标签选项 / 折叠触发器 / 追问胶囊 / 行内动作 / 序号圆点。它们的**整块区域就是点击热区**，挂上选择能力会跟自己的点击事件抢手势（社区与真机都出现过"点 Text 区域没反应，只有长按弹复制"），所以这些行以行尾 `// copy-off: 原因` 显式豁免。当前统计：**内容型 53 处可复制 / 控件标签 20 处豁免**。
  这条纪律由源码级护栏 `test/guncat-harness/check-ui-copy.mjs` 守住（已接入 CI）：新增组件时漏挂 `copyOption`、或给点击热区误挂、或豁免没写原因，都会立刻失败——编译与单测都拦不住这种"某块字长按没反应"的静默回归。图表（`GuncatUiCharts.ets`）里的文字是坐标轴刻度与图例微标签（9~11fp、被自绘布局紧约束），**有意不纳入**：长按选区在那里既无可读性也容易和图表手势打架。
- **行内富文本（`**粗体**` / `` `行内代码` `` / `[文字](url)`）只由 `inlineRich()` 渲染，提示卡已接入**：行内标记拆成片段、用 `Flex({wrap:Wrap})` 承载，**不做完整 Markdown**（标题/列表/表格/代码块归 `MarkDownRenderer`）。它现在是 `TextContent.text` 与 **`Callout` / `TextCallout` 的标题与正文**共用的一条路径 —— 模型习惯在正文里写 `**强调**`，而纯 `Text` 会把星号原样显示（真机反馈：灰字正文里出现"你的描述\*\*在行为层面基本准确\*\*"），渲染端选择**容忍**这个习惯，而不是把标记当字面量展示。两个参数值得注意：`baseWeight`（普通片段的基准字重 —— 提示卡标题是 `Medium`、正文是 `Normal`，一个 `forceBold` 布尔表达不了）与 `lineH` 行高（传 0 = 跟随默认）。**`Flex` 承载的坑**：这里的"一行"是 Flex 的一行，行高取该行里最高的子项，所以 `lineHeight` 必须**逐个片段都设上**才生效。其余卡片（`CardHeader` 副标题 / `InlineHeader` 说明 / `ListItem` 副标题 / 表格单元 / 指标说明…）仍是纯文本渲染，同样会出现字面星号；要一次统一，得把实现从"`Flex` + 多个 `Text` 分段"改成"`Text` + `Span` 子组件"，那样 `maxLines` / 省略号 / `lineHeight` 全都能保留、长按选择还能跨片段。
- **ArkUI 刷新机制（踩过的坑，改代码前必读）**：ArkUI 的 `ForEach` 在重渲染时先比对新旧键值，**键值不变的项直接复用已有子组件、连 item builder 都不会重新执行**；而"绑定值变了 → 重新物化出新树"这件事（物化树存在普通字段 `this.root` 里，不是可观察状态）只能靠键值变化传下去。真机表现：点 `Chips` / 单选 / 多选后选中态不变，切到别的会话再切回来（组件被销毁重建）才显示正确。
  现在的键是**渲染指纹**：`GuncatUiLang.elementSignature(el, values)`（djb2 哈希，覆盖 `type` + 排序后的属性 + 递归进嵌套元素/数组；**绑定属性取实时值**，另把控件状态键的实时值也混进去——`Chips` 这类按 `name` 绑定的控件选中值只在 state 里，不进指纹就会复发"选中态不刷新"）。键 = `child.key + '#' + 指纹`，于是"内容真的变了"的项换键重建（实时刷新）、"内容没变"的项继续复用。
  **绑定值刷新机制（真机五轮才试透，改这里前务必读）**：值变化时重新物化出一棵**新树**（`root` 是 `@State`）。让界面跟上靠的是**值节点自己重画**，**不是**"换 ForEach 键 ⇒ 重建该项"——后者在这台设备上一直不可靠：`.id(rev)` 触发器、方法内读 @State、恒真 `if` 包住整棵树、`root` 改 `@State` + 顶层列表当场取新树、拖动链指纹快照，全都试过、全都没稳定生效。真正有效的是：
  - `live(el)`（视图内）：读一下 `sigTick` **登记依赖**（读取发生在属性/组件参数表达式里，这是被追踪的形态），再按 **key** 从 `this.root` 取**当前树里的那个元素**，找不到才退回过期对象；
  - 全视图 **234 处值读取**都包了 `this.live(...)`。于是拖动中每次节流刷新（`revalue()`：只换树 + `sigTick++`）就足以让指标卡/图表/列表行跟着变，而且**不重建任何 ForEach 项** ⇒ 正在拖的 Slider 不会被销毁，**不需要冻结/快照机制**（那套已删除）。
  - **前提（踩过）**：`GuncatUiLang.assignKeys` 必须覆盖**三种**装子元素的形状 —— `children` 列表、元素数组属性、**单元素属性**（如 `OverviewCardItem(top, bottom)` 的 top/bottom、`FormControl` 的 control）。漏了第三种就会出现一批 **key 为空的元素** ⇒ `live()` 按 key 定位不到 ⇒ 那些节点永远显示旧值（真机实测 19 个节点里 7 个空 key，也正是"拖动链时找得到时找不到"的原因）。
  - Record 里的值（`EntityList` 的行、`Table` 单元格）是 baked 在对象里的，闭包捕获的是旧对象，需要 `liveRow` / `liveCell` 按下标从当前树取。
  - **Slider 是唯一例外**：它自己绑定的 `value` **不进指纹**（常驻豁免，不是拖动期间才豁免——那样拖动开始的一瞬间键就变了，反而触发一次重建）。因为指纹是**递归**的，`value` 一进指纹，Slider 自己**和它每一层祖先项**（`FormControl` → `SectionItem` → `SectionBlock`…）的键都会随拖动变 → ForEach 重建那些项 → 正在拖的 Slider 被销毁、手势当场丢失（真机症状：能点选、不跟手）。它的显示值由 `live()` 负责。选择类控件（`Chips`/单选/多选）**不能**豁免，否则选中高亮不刷新。
  - 拖动收尾：`End`/`Click` → `finishDrag()`；真机上 `End` 不一定来，用**静默计时器**（`DRAG_IDLE_MS`=220ms 没有新的 `Moving` 即当松手）兜底。**不要**给 Slider 挂 `.onTouch` —— 那会插手触摸派发，表现为"只能点选、不跟手"。
  **两个 epoch 分工**：`rev` 由 `rebuild()`/`rematerialize()` 递增，被 `.id()` 读到 → 触发整组件重跑（各子项按指纹决定复用还是重建）；`sigTick` 由拖动中的 `revalue()` 递增（**只换值、不动 id**）→ 只让各子项重算指纹，冻结链上的键仍来自快照，于是"兄弟节点实时刷新"和"手势不被打断"可以同时成立。
  **拖动中的 Slider 要特殊处理**：指纹机制靠"键变 ⇒ 重建"生效，而拖动时它的 `value` 一直在变，直接算指纹会被重建、手势当场丢失。所以用 **`dragFreeze` 祖先链指纹快照**：`Begin` 时用 `GuncatUiLang.pathToKey()` 取"root → 被拖控件"整条链，把链上每个元素**当时的指纹**快照下来，拖动期间这些元素一律用快照当键——与拖动前**逐字节相同**，谁都不重建。注意不能实现成"命中就返回一个常量指纹"：那样键在 `Begin` 一瞬间就变了，照样重建（只是把丢失推迟一次刷新）；而只冻控件自己也不够，祖先指纹含子树，同级兄弟一变祖先就换键。收尾走 `finishDrag()`：清快照 + `rematerialize()`（`rev` 变 → 整树重跑，把拖动期间压住的变化一次刷出来）+ 回传状态。
  代价与兜底：① 拖动期间被冻结那条链**内部**依赖当前值的变化不会实时刷新（同级兄弟照常实时刷新），松手时补上；② 收尾不能依赖 `SliderChangeMode.End`（真机上不一定来），但**也不能给 Slider 挂 `.onTouch` 兜底** —— 真机实测那样会插手它的触摸派发，表现为"只能点选、不跟手"（拖不动）；改用**静默计时器**：拖动中每次 `Moving` 重新起表，超过 `DRAG_IDLE_MS`(220ms) 没有新的 `Moving` 就当作松手（`finishDrag` 幂等，一次手势只回传一次）；③ 拖动中的实时刷新按 80ms 节流，被冻结项里的 `Slider` 数值文案靠 `sliderValueText()` 读 `sigTick` 单独重画（ArkUI 的按元素依赖跟踪，同文件里折叠/选项卡也是这么工作的）；④ **安全检查**：若拖动开始时 `pathToKey()` 没找到"root → 控件"的链（树形超出预期），就**关闭拖动中的实时刷新**，退回"松手再刷"——宁可少刷，也不能因为冻结没生效而把正在拖的 Slider 重建掉。
- **ArkUI 布局挤压（踩过的坑）**：`Row` 里"固定尺寸元素 + `layoutWeight` 文本"时，固定尺寸那个元素的布局宽度**偶尔会被测成 0**，于是文本左移、和它叠在一起（真机截图：小圆底图标压在标题第一个字上）。因此凡是这种组合都做三重保险：① 固定尺寸元素加 `.flexShrink(0)` + `.constraintSize({minWidth, minHeight})`；② 间距不用 `Row({space})` 而是给文本列显式 `.margin({left})`；③ 图标类元素把这三条**封装在组件内部**（`GuncatUiIcon` / `GuncatUiChevron` / `GuncatUiIconBadge`），这样任何一处使用都自动带上，不必逐个调用点记得加。已加固的位置：`IconText`、`ImageText`、`Callout`、`ListBlock(variant=image)`、`SwitchGroup`、`EntityList`、`Slider` 标签行、图表图例圆点、有序列表序号圆点。`GuncatUiIconBadge` 现在只是无底色的图标位，不再绘制圆形或纯色底托。
- **图表绘制：`Path.commands` 是 px，其它属性是 vp（踩过的坑，改图表前必读）**：ArkUI 里 `Shape` 的**布局**（width/height）与 `strokeWidth` 等属性按 **vp**，而 `Path.commands` 路径命令按**物理像素 px**（[官方论坛确认](https://bbs.itying.com/topic/682aec1c062dc60098c28a3c)）。同一个组件里两套单位，混起来就会出现"比例全错"，三个真机症状都是它：
  - 折线图/饼图按 vp 写坐标 → 只画了约 1/3 大小、缩在左上角，盒子剩下大片空白（截图里"折线图太小、下面一大片空"）；
  - 径向图半径 28（vp 写法）= 28px，而环宽 8vp ≈ 26px → 描边比半径还粗，变成一个实心色块、百分比数字被挤出圆外；
  - 用 `viewPort` 缩放虽然能让图形尺寸对，但 `strokeWidth` 不跟着缩放 → 饼图画出 100vp 宽的巨型圆环被容器裁成半圆。
  现在的约定：
  - 几何计算**全部按 vp** 写（可读、可单测），只在**序列化成路径字符串**时统一乘 `UiChartGeom.unit`（= `vp2px(1)`，由 `GuncatUiChartUnit.ensure()` 在每个图表的 `aboutToAppear` 里设置）；`strokeWidth` 等属性保持 vp 原值，**不要乘**。
  - **不用 `viewPort`**：固定尺寸图表（饼/环/径向/雷达）用固定 vp 盒子 + 绝对坐标；宽度自适应的折线/面积图用 `onAreaChange` 量宽度（用"实测高度 ÷ 已知 vp 高度"自校准单位，所以不依赖 `Area` 报告的是 vp 还是 px），高度由 `chartHeight` 显式给（默认 160vp），不再用 `aspectRatio` 推导。
  - 饼图用**实心扇形** `wedgeAt`（不靠 strokeWidth 填满），环形用 `arcAt` 描边（半径取内外中线、环宽 = 描边宽度），径向用 `circleAt` 轨道 + `arcAt` 进度弧。
  - 几何计算集中在 `common/GuncatUiPaint.ts`（纯逻辑、可单测）：`linePath/areaPath/gridPaths/points` 接受 `UiBox`，另有 `arcAt/wedgeAt/circleAt`；`UiChartGeom.n()` 是唯一的单位换算点。
  - **图表文字不截断、环形图自适应排版**：所有数据标签（图例、饼环图例名称、柱状图/横向条/径向图标签、指标说明、卡片标题与副标题）都不再设 `maxLines` + `Ellipsis`，内容过长时完整换行。环形图由 `UiPieLayout.decide()` 按容器实测宽度与内容估算在三种布局间切换：`inline`（环形在左、图例在右，数值与百分比同一行）/ `split`（环形在左、图例在右，百分比与带单位的具体值分两行，给名称让出宽度）/ `below`（容器确实过窄才把图例移到环形下方整行展示）。`PieChart` 的 `unit` 为空时图例只显示百分比，有单位时显示带单位的具体值，环形中心合计同步显示单位。雷达图各维度名由 `UiChartGeom.radarLabelBoxes()` 按顶点方位贴在对应轴外侧（顶部居中、左右按边缘对齐），不再统一堆在图表下方一排。
- **本地调参不碰滚动位置**：界面回传分两类 —— `kind='action'`（要模型重算）会追加用户消息并滚到底部；`kind='state'`（拖动 / 勾选 / 填表）**既不整页刷新也不滚动**（`ChatViewModel.persistUiState()` 刻意不调 `notifyUIChange()`，`ChatPage` 也只在 `action` 时 `refreshTick++` / `scrollToBottomDelayed()`），否则用户在卡片里操作时页面会突然被拽到底部。
- **输出形态纪律**：提示词禁止模型在程序之外写文字（详见上文「交互模式」一节的同名条目），设计上只做提示词约束、**不在客户端删除模型已写出的文字**——那等于丢内容，而"内容凭空消失"是这个项目一直避免的体验。
- **渐进渲染**：客户端的 `GuncatUiParts.build()` 每次拿到新文本就重新解析并物化整棵树；`root = Card([...])` 第一行就让外壳出现，后续语句逐一补齐。未写完时 `complete=false`，控件置灰。
- **文本与非围栏程序共存**：`GuncatUiParts` 会先用组件库判断一段正文是不是"界面程序"（要求至少 2 行 `标识符 = 组件名(...)` 语句，或 1 行且形如 `root = ...`），是则把程序**之前**的引导语留作文本片段。这样"模型写了 1~2 句引导语 + 一段程序"和"整条消息就是程序"两种形态都能正确渲染。
- **普通回答必须照常显示**（历史事故）：`ChatBubbleView.buildAIContent()` 早期版本在"消息里没有 guncat-ui 围栏"时直接跳过整段渲染，导致聊天模式下**不含界面的回答正文一个字都不显示**。现在两个视图都保证：`GuncatUiParts.build()` **永远至少产出一个文本片段**，而**没有界面片段时视图主动把 `uiSegs` 清空**、走 `uiSegs.length === 0 → RichTextView` 的快车道（既显示正文，又不会边生成边闪，见下文"三条渲染路径"）。
- **输出被截断也能收场**：`GuncatUiParts.build(content, finalized)` 用 `finalized`（来自 `!isStreaming`）区分"还在写"与"写完了但没断开"：后者标记 `truncated`，界面底部显示「界面未写完，以上为已生成的部分」，不会永久转圈。
- **补救（兜底）**：一轮结束时若最后一条 assistant 消息**完全没有可渲染的界面**（`GuncatUiParts.needsRepair` = 文本像程序但 `root` 为空），主循环用 `AgentLoopService.generateUiProgram()` 发一次**不带工具、低推理档**的补救请求，要求模型重新输出一份完整程序；拿到后校验可用（`isUsableProgram`）再作为一条新消息追加（标注「（界面已重新生成）」）。最多 `UI_CONTINUE_MAX_ROUNDS = 2` 轮；补救也失败才回落到"文本续写"。**注意补救请求不再使用 `response_format: json_object`** —— JSON 模式会把模型逼进"一个 JSON 对象"的思维，反而写不出多语句结构。
- **原始输出与诊断随时可查**：界面底部有「查看原始输出」开关（有源码时始终可点开，强制按字符换行 + 可滚动）；解析产生过诊断（未知组件 / 缺参数）时额外给出「诊断 · N 条」折叠面板。用户能直接看到模型到底写了什么。
- **重建时机**：`WorkTurnView` / `ChatBubbleView` 在正文变化时才重建片段（内容相同直接返回，避免 33ms 空转）；`GuncatUiView` 用 `@Prop @Watch('onProgramChanged') programText` 接收源码——**传字符串而不是嵌套对象**（ArkUI 里字符串 @Prop 的变更通知最可靠，嵌套对象经 @Prop 深拷贝既慢又容易丢状态）。
- **三条渲染路径：纯文本必须走快车道**（闪烁事故的修复口径，改这里前必读）：
  - **没有界面程序片段（工作模式 / 聊天模式的普通回答）→ `uiSegs` 保持为空**，正文由**单个 `RichTextView`** 承载。这是快车道：组件实例始终是同一个，内容靠 `@Prop` 更新，三方库自带流式增量渲染，**生成过程中不闪**。
  - **有界面程序片段时**才走分段 `ForEach`。原因：`ForEach` 键不变的项**连 item builder 都不重跑**，所以卡片旁边那段文本必须靠换 key 才能跟上内容。
  - **纯文本绝不能走分段路径**：分段路径里文本片段的 `renderKey` 每次内容变化都要递增（那是卡片旁文本刷新所必需的），而 key 一变 `ForEach` 就销毁重建 `RichTextView` —— 每 33ms 一次，真机表现就是**工作模式/聊天模式纯文本"不停闪烁"**（同一个 33ms 节流定时器驱动，所以只在生成过程中闪）。这也是 `uiSegs.length === 0 → RichTextView` 那条分支唯一被真正走到的场景，**不要删**。
- **两类 key，两种刷新节奏**（都踩过坑）：
  - **文本片段**（仅指卡片前/后的正文）内容变化时递增它自己的 `renderKey` → 强制重建那个 `RichTextView`。否则真机上会出现"卡片后面的正文只显示一两个字，刷新后才完整"（该 `RichTextView` 是 `ForEach` 里的项，键不变 ⇒ item builder 不重跑 ⇒ `@Prop` 永远是旧片段的文本）。
  - **界面片段的 key 不含程序文本**，只含语义（`uiSegsShape()` = 每段类型 + 闭合 + 未完成）。若把源码拼进 key，等于流式期间每 33ms 销毁重建整块界面 → 闪烁 + 输入框失焦。同理，`GuncatUiView` 内部的 `ForEach` key 由**元素自身的稳定标识**（命名语句用变量名、匿名内联元素用位置）**加该子树的渲染指纹**组成（早期版本拼的是全局 `rev`，会把所有子项一起重建，见上文"ArkUI 刷新机制"）。
- **绑定值变化靠 `@State` 唤醒 + 指纹换键来传**：物化后的元素树存在普通字段 `this.root`（不是可观察状态），所以赋值给 `@State rev` / `sigTick` 把重渲染打起来；`itemKey()` / `wake()` 各读一下它们（只用于登记依赖、不进键值），重跑键函数时子项按新指纹决定"复用还是重建"。
- **收尾自愈**：真机上"流式结束 → 组件按已结束语义重建"这一步可能不触发（`@Watch` / 父组件属性更新在真机时间线里不可靠）。因此两个视图各自带一个 `startUiSettleTimer()`：每 250ms 采样消息正文，连续两次一致即视为产出结束，就地按 `finalized` 重建片段，8 秒超时兜底，`aboutToDisappear` 清理。**组件自己负责收尾，不依赖任何外部通知。**
- **维护须知**：组件内派生的渲染数据一律用数组/基本类型 `@State` 整体赋值；需要"强制重新渲染某个子组件"时用 key 变化，但 **key 必须绑定语义而不是刷新次数**。
- **界面归属**：交互模式走 `ChatPage.buildWorkTimeline()` → `WorkTurnView`（共享时间线，含思考/工具行），聊天模式走 `ChatBubbleView`，两条路径都接了 `GuncatUiView`（聊天模式下界面可本地调参，但"回传模型"的动作会提示需切到交互模式）。

- **回答底部固定「一句话总结」**：每份回答以 `Summary` 收尾（提示词要求 `root` `Card` 的最后一个元素是 `Summary("一句话结论")`），客户端在卡片流末尾渲染统一白底卡片（`sparkle` 图标 + 固定栏目标签「一句话总结」+ 正文，可长按复制）。流式完成或截断后若程序里没有 `Summary` 元素，`fallbackSummary()` 会从正文首段 / `Callout` 或 `CardHeader` 标题里取第一句兜底，保证每份回答下面都有一条总结。
- **卡片白底描边阴影**：卡片块（`OverviewCardBlock` / `ContextCardBlock` / `SnippetCardBlock` / `CompositeCardBlock` / `VisualCardBlock`）、提示卡 `Callout` 与 `SectionBlock` / `Accordion` / `Carousel` / `Form` 统一为白底（`app.color.surface`）+ 1vp 描边（`app.color.border`）+ 轻阴影（radius 10、offsetY 3），不再用灰色 `surface_secondary` 铺底。`Tabs` 整块（横向标签条 + 当前标签页正文）共用同一层外框（内边距左右 12 / 上 10 / 下 12），标出这组可切换内容的底边界，标签横向滚动与溢出的正文都限制在外框内。
- **卡片块两列 / 单列与窄格竖排**：`SnippetCardBlock` / `CompositeCardBlock` / `VisualCardBlock` / `ContextCardBlock` 的 `layout` 取 `grid`（默认两列）或 `list`（单列整行）；`OverviewCardBlock` 默认两列、`list` 单列整行，奇数项的最后一张自动占整行。两列窄格里的 `IconText` / `ImageText`（卡片顶部图标/文本）自动改为竖排（图标独占一行、文字占满整格）；`IconText` / `ImageText` 也可显式传 `layout="vertical"`。
- **指标单位与数值同行**：`MetricIndicatorInline` 的 `subtext` 作为单位 / 口径紧跟数值同一文本流（`Text` + `Span`），宽度不够才整体换行，不再把单位单独掉到下一行。
- **柱状图留缝**：`GuncatUiBarChart` 柱子宽度封顶 `MAX_BAR_W=32vp` 并居中，类别越多组间缝越窄但永不为 0（`groupGap()`：≤3 类 14、≤6 类 10、否则 6），多系列组内留 `barGap()`（4vp），柱底加 1vp 基线、类别标签单独一行与柱组等宽对齐；提示词建议 `BarChart` 只用于 ≤6 类、标签 1~4 字的对比，类别更多或名称更长改用 `HorizontalBarChart`。

## 5. 交互闭环（本地重算 + 回传模型）

界面上的交互分两类，这是整个功能的核心设计：

```text
A. 本地交互（不发请求, 界面立即重算）
   声明 $变量 → 把控件绑到它 → 用户拖动/点选
   → GuncatUiState.set() → GuncatUiLang.render(program, bindings) 重新物化整棵树
   → 表达式里的 $变量用新值重算（"金额 " + $amount + " 万" 立即更新）
   → GuncatUiEvent{kind:'state'} → 仅持久化绑定值, 不触发新一轮

B. 回传助手（发一条消息, 触发新一轮回答）
   Button/Action([@ToAssistant("按 30 天口径重算")]) 或表单提交
   → GuncatUiEvent{kind:'action', message, stateJson}
   → ChatBubbleView/WorkTurnView.onUiInteract(messageId, ev)
   → ChatViewModel.sendUiInteraction(messageId, ev)
       ├─ 先把最新绑定值写回该条消息（尾标记）——模型看到的是"设置 + 诉求"
       ├─ 校验 messageId === 最后一条 assistant 消息（历史界面已归档, 仅提示不发送）
       ├─ 循环空闲 → executeWorkLoop(conv) 立即重算并重出界面
       └─ 循环进行中 → 推入 workSteerQueue, 本轮工具结束后作为「用户补充」注入
```

- **表单提交**：`GuncatUiRuntime.formMessage()` 把每个 `FormControl` 的标签与当前值拼成逐项清单，套上「【交互界面回传】<界面标题>」前缀；提交按钮自己的 `@ToAssistant` 文本会接在后面（形如「… / - 口径 = customers / 换口径重算」）。
- **不写 action 的按钮**等价于把按钮文字发给助手（对齐参考实现）。
- **状态键的选择**：控件有绑定（`value` 传了 `$x`）就用 `$x` 作状态键，没有绑定则退回控件自身的 `name`；`GuncatUiRuntime.stateKeyOf()` 统一这个规则。
- **状态随消息持久化**：绑定值以 `]]>guncat-ui:state` + 一行 JSON 追加在消息正文末尾（对齐参考实现的 `]]>openui:context`）。`GuncatUiParts` / `plainSummary` 都会先把它拆掉，用户看不到它。
- **下一轮把它翻译成人话**：`ChatViewModel.assistantLoopContent()` 在拼装循环历史时把尾标记换成 `(用户在当前交互界面上的设置: 金额=45; 口径=customers。)`（标签取自 `FormControl.label` / `Slider.label`，所以模型看到的是用户看到的词）。**同时清掉尾标记本身**——它对模型是噪音。
- **置灰规则**：`vm.pendingUiMessageId` 给出「当前可交互的那条消息 id」，其余界面（历史轮次、执行中的中间态）`locked=true`；`GuncatUiView.interactive() = complete && !locked`，所有控件与按钮统一用它。

## 6. 扩展与维护入口

| 想改什么 | 改哪里 |
| --- | --- |
| 新增组件 | `common/GuncatUiLibrary.ts` 的 `definitions()` 加一条（名字/分组/描述/位置参数表）→ `views/GuncatUiView.ets` 的 `renderNode()` 加一个分发分支 + 对应 `@Builder`。**提示词会自动跟着变**（组件清单由这张表生成） |
| 调整语言语法 | `common/GuncatUiLang.ts`（`UiLexer` 词法 / `UiParser` 语法 / `GuncatUiMaterializer` 求值）+ `GuncatUiPrompt.SYNTAX`（给模型的语法说明），两者必须同步 |
| 调整界面文案 / 引导语 | `GuncatUiPrompt` 的 `SYNTAX` / `RICHNESS`（丰富度与组件选择优先级）/ `INTERACTION` / `STREAMING` / `EXAMPLES` / `ANTI_PATTERNS` / `INTERACTIVE_DUTY` |
| 新增图表 | `common/GuncatUiPaint.ts`（纯几何，可单测）+ `views/GuncatUiCharts.ets`（声明式 Shape/Path 或 Row/Column）→ 在 `GuncatUiLibrary` 登记并在 `GuncatUiView.buildChart()` 分发 |
| 新增控件 | `GuncatUiLibrary` 登记 + `views/GuncatUiView.ets` 的 `isControl()` / `buildControl()`；绑定参数用 `bind()` 登记（解析器会记录变量名，渲染器据此读写状态） |
| 新增图标 | `views/GuncatUiIcons.ets` 的 `symbol()` 映射表（统一用 HarmonyOS 系统 `SymbolGlyph` 单色矢量图标，名字取自 SDK `sysResource` 中确实存在的符号；禁止 emoji、Unicode 字形或纯文本符号充当图标，未知名称回退为中性圆点）。图标直接落在卡片/页面底色上，不加圆形或纯色底托；`GuncatUiChevron` 同样使用 `sys.symbol.chevron_up/down` |
| 交互模式专属文案 | `ChatViewModel` 的 `loopModeTitle` / `loopModeHint` / `loopInputPlaceholder` / `loopEmptyDescription` / `loopToolLabel` |
| 模式常量 | `Constants.INTERACTIVE_AGENT_ID` / `MODE_*` / `UI_BLOCK_LANG` / `UI_CONTINUE_MESSAGE` / `UI_CONTINUE_MAX_ROUNDS` |
| 交互模式能用哪些工具 | `common/ToolRegistry.ts` 的 `INTERACTIVE_TOOL_WHITELIST`（**正表**，新工具默认不进；改完同步本节 2.1 的表格与 `test-core.mjs` 的 49→27 断言）+ 按档位追加的 `InteractiveTiers.extraTools` |
| 新增/调整能力调度档位 | `common/InteractiveTiers.ts`（id/名称/来源/主体文件/默认思考/追加工具）→ 放一份 `rawfile/interactive-tier-<id>.md` 档位主体 → `test-core.mjs` 的「能力调度」断言 → 重跑导出脚本；档位主体适配规则见 [提示词适配说明](../prompts/interactive-tier-adaptation.md) |
| 改档位提示词（共享层） | `common/InteractiveTierPrompt.ts`（档位声明/底座/职责）与 `common/GuncatUiPrompt.ts`（界面契约/丰富度口径）；**不要**把共享规则抄进档位主体 md（那里只放原聊天引擎提示词与适配块） |
| 重新导出档位全文 | `cd test/guncat-harness && node setup.mjs && node dump-interactive-tiers.mjs` → `docs/prompts/interactive-tiers/` + `docs/interactive-prompt-preview.md` |
| 交互模式能用哪些技能 | 技能 frontmatter `metadata.guncat.interactive` → 生成的 `SkillCatalogEntry.interactive`；由 `SkillDirectoryFormatter.interactiveIndex()` 消费 |
| 想加一条提示词约束 | 先看本节 2.2 的"家"表 —— **加在它唯一的家里**，不要为了强调再铺一遍到其他段落（重复表述会变成模型的思考负担） |
| 想改"快"的纪律 | 只改 `PromptBuilder.interactivePrime()`（它固定在第 0 段）；**不要**把纪律再抄进底座或职责段 —— 顺序与唯一性都有断言钉住（见 2.3） |

> **回归护栏（三层，缺一不可）**
> 1. 纯逻辑单测：`cd test/guncat-harness && node setup.mjs && node test-core.mjs`（974 项，含 guncat-ui lang 的词法/语法/前向引用/流式补齐/绑定重算/`@Each`/内置函数/`Action`/片段切分/状态序列化/图表几何/组件库与提示词，以及交互模式提示词的**段序**（快在最前）、快车道纪律、思考纪律、单一家规则、工具面 49→27 的裁剪断言，以及**能力调度**的九档元数据/轻简逐字节复用/档位工具面只增不删/丰富度口径切换/档位组装顺序/档位主体迁移质量门）。
> 2. 服务层类型检查：`node check-setup.mjs && npx tsc -p check/tsconfig.json`。
> 3. **真实 ArkTS 编译**：`powershell -ExecutionPolicy Bypass -File tools/build-check.ps1`（调用 DevEco 自带的 hvigor）。
> 第 3 层不能省：ArkUI 有一批**只有编译器才知道**的规则——`@Builder` 方法体内不允许声明局部变量、自定义组件属性名不能与内置属性同名（`size` / `scale`）、`@Prop` 的 null 需要显式联合类型。这些在 node 侧 harness 里全都测不出来（harness 只覆盖 `common/**` 与 `service/**` 的纯 TS，不解析 `.ets`）。

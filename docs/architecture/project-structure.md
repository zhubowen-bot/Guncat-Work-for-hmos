# 项目结构

> [← 返回 README](../../README.md)


```text
entry/src/main/ets/
├── entryability/
│   └── EntryAbility.ets
├── pages/
│   ├── ChatPage.ets                # 主页：聊天 + Agent 模式时间线（工作/交互）+ 工作区面板接线
│   ├── SettingsPage.ets            # 独立设置页：模型/能力/声音/系统分组 + 二级详情（自动保存）
│   ├── DeepSeekGuidePage.ets       # 模型配置「配置指引」：DeepSeek 注册、API Key 创建与粘贴五步说明
│   ├── UsagePage.ets               # 用量与成本：账本汇总、53 周热力图、峰谷/额度、CSV 导出
│   ├── TableOcrPage.ets            # 表格提取插件
│   ├── LegalPage.ets               # 合规与许可：AI 生成标识说明、第三方组件、许可证原文
│   ├── ReleaseNotesPage.ets        # 更新日志：按固定顺序浏览随包发布说明
│   └── WorkspaceManagerPage.ets    # 文件管理页：按历史对话浏览 / 预览 / 重命名 / 导出 / 删除工作区文件
├── views/
│   ├── ChatBubbleView.ets          # 聊天气泡（含深度思考条 / 工具步骤时间线 / WorkStepFormat）
│   ├── WorkTurnView.ets            # Agent 模式时间线的单轮渲染（思考→工具→正文，无头像）
│   ├── GuncatUiView.ets            # 交互模式渲染器：把 guncat-ui lang 程序渲染为原生可交互组件
│   ├── GuncatUiCharts.ets          # 交互模式图表（柱/折线/面积/横向条/饼环/径向/雷达/堆叠条，标签完整换行不截断）
│   ├── GuncatUiIcons.ets           # 交互模式图标（HarmonyOS 系统 SymbolGlyph 单色矢量图标，无底托，禁止 emoji）
│   ├── WorkspaceBar.ets            # Agent 模式工作区面板（文件列表/上传/导出/清空）
│   ├── WorkArtifactsCard.ets       # 任务产物卡片（行级 diff、预览/分享）
│   ├── DetailsPanelView.ets        # 宽屏右侧详情：本轮统计、目标、工作区文件
│   ├── DswSidebar.ets              # 宽屏侧边栏（新建会话 / 文件管理 / Agent 分组 / 会话 / 用量 / 设置）
│   ├── AskUserCard.ets             # ask_user_question 的单选/多选/补充卡片
│   ├── PlayGuidePanel.ets          # 「玩转应用」页
│   ├── RichTextView.ets
│   ├── MessageInputView.ets        # 输入框：@ 工作区引用、/ 斜杠命令候选、选择填入与草稿
│   ├── AgentDrawerView.ets
│   ├── AboutPanel.ets
│   ├── FlyInLaunchView.ets
│   ├── ToastView.ets
│   ├── FilePreviewBar.ets
│   └── ImageLightbox.ets
├── viewmodel/
│   └── ChatViewModel.ets           # 聊天状态 + Agent Loop 驱动（工作/交互共用；检查点投影、自动/手动压缩与 usage 锚点）
├── service/
│   ├── ChatService.ts              # 三协议 SSE 流式（解析函数已导出供 AgentLoopService 复用）
│   ├── AgentLoopService.ts         # Agent Loop：三协议 tool-calling 单轮请求 + 按模式的系统提示词（静态, 缓存红线）
│   ├── WorkToolRunner.ets          # 工作模式工具统一分发入口（Office 生成/PPT 读写等 .ets 能力）
│   ├── WorkFileService.ts          # 沙箱工作区 + 文件类/技能类工具实现 + 工具 Schema（toolDefs）+ 文件管理入口操作
│   ├── IecRuntime.ets              # IEC 原生执行核接入：启服务、铺 launcher、并发上限、跑命令
│   ├── IecShellService.ets         # shell 工具实现（参数校验/环境/格式化/spill），挂在 HarnessTools 钩子上
│   ├── PythonService.ts            # run_python 工具：原生 CPython（libpython3.12.so）
│   ├── UsageMeter.ts               # 用量账本：逐请求归一化、按日/小时聚合、400 天/8 天裁剪、5s 防抖写盘
│   ├── UsageSettingsStore.ts       # 用量页配置与 DeepSeek 余额快照（Preferences）
│   ├── DeepSeekBalanceService.ts   # DeepSeek 余额手动刷新（仅对账）
│   ├── BackgroundTaskService.ets   # 短时/长时任务分层保活、落盘与取消监听
│   ├── LocalWebSearch.ts           # 设备内兜底联网搜索
│   ├── WebFetchService.ts          # web_fetch：抓取网页/接口原文并剥离 HTML
│   ├── SessionLogService.ts        # 会话事件日志（JSONL，session_search 数据源）
│   ├── SpillStore.ts               # 工具结果溢出暂存（.spill/）
│   ├── RawAsset.ts                 # rawfile 大资源分块释放（镜像 / Python 运行库）
│   ├── WorkSkillService.ts         # 技能注册表（registry）+ rawfile 技能文档加载（list/load）
│   ├── OfficeReader.ts             # docx/xlsx/pptx 本地文本抽取（zlib 解包 + XML 扫描）
│   ├── PdfTextExtractor.ts         # 本地 PDF 文本抽取（字节层对象表/页面树/ToUnicode/内容流）
│   ├── Flate.ts                    # 纯 TS 实现的 DEFLATE/zlib inflate（SDK zlib 仅文件级 API）
│   ├── MultimodalService.ts
│   ├── FileService.ts
│   ├── FileUploadService.ts
│   ├── AgentLoader.ts
│   ├── TableOcrService.ts
│   ├── TextReaderService.ets
│   ├── BackgroundReaderService.ets
│   └── VoiceInputService.ets
├── export/
│   ├── DocModel.ets                # Word 中间层：Doc JSON 解析/校验/MdToDoc/DocOps 编辑算子（纯逻辑）
│   ├── DocxBuilder.ets             # Doc→.docx 渲染（样式分级 22→12pt、图片嵌入、内嵌 docProps/doc.json 源）
│   ├── DocxImporter.ets            # .docx→Doc（自家文件内嵌源无损还原；外来近似导入 + word/media 图片抽取）
│   ├── DocxExporter.ets            # 对话一键导出入口（薄封装 DocxBuilder）
│   ├── XlsxExporter.ets            # 表格→xlsx（含 buildXlsxFromRows, transform_file 用）
│   ├── XlsxModel.ets               # Excel 中间层：Workbook JSON 解析/校验/MdToXlsx/XlsxOps 编辑算子（纯逻辑）
│   ├── XlsxBuilder.ets             # Workbook→.xlsx 渲染（多工作表/表头样式/公式/数字格式/列宽/冻结窗格/内嵌 workbook.json 源）
│   ├── XlsxImporter.ets            # .xlsx→Workbook（自家文件内嵌源无损还原；外来 XML 近似导入）
│   ├── CsvWriter.ts                # 行数据→CSV（RFC 4180 转义 + 可选 BOM, 纯逻辑）
│   ├── DeckModel.ets               # PPT 中间层：Deck JSON 解析/校验/编辑算子（纯逻辑, 无 Kit API）
│   ├── PptxThemes.ets              # 8 套主题预设 + 语义色解析（纯逻辑）
│   ├── PptxCharts.ets              # 图表 part XML（bar/line/area/pie/doughnut, 纯逻辑）
│   ├── PptxImage.ets               # 图片解析（工作区/data URL/http + 尺寸嗅探）
│   ├── PptxBuilder.ets             # Deck→pptx 渲染器（13 种版式/内嵌 deck 源/备注）
│   ├── PptxImporter.ets            # pptx→Deck（内嵌源无损还原 / 外来 XML 近似导入）
│   ├── OoxmlBuilder.ets / MarkdownParser.ets / OmmlConverter.ets / TableHtmlParser.ets / XmlUtil.ets
│   └── ZipWriter.ts                # STORE 方式 zip 写入器（.ts：供 TS 模块打包工作区复用）
├── data/
│   └── StorageManager.ts
├── model/
│   ├── Message.ts / Conversation.ts / Attachment.ts / ToolCallRecord.ts
│   ├── Agent.ts / ApiConfig.ts / ApiProfile.ts / MultimodalConfig.ts
│   └── ToolCatalog.ts (设置页只读目录) / UsageModels.ts (用量账本模型)
└── common/
    ├── Constants.ts / Types.ts / Utils.ts / MarkdownSanitizer.ts
    ├── ReleaseNotes.ts             # 设置页更新日志的固定顺序清单（手工维护，不自动排序）
    ├── GuncatUiLang.ts              # 交互模式语言核心：guncat-ui lang 词法/语法/求值/围栏切分
    ├── GuncatUiLibrary.ts           # 交互模式组件库单一事实源（签名/描述/位置参数表 → 提示词）
    ├── GuncatUiPrompt.ts            # 交互模式系统提示词（语法/组件选择优先级与丰富度/交互/流式顺序/示例/反例/模式职责）
    ├── GuncatUiRuntime.ts           # 交互模式运行时：$绑定状态 / Action 执行 / 状态尾标记与回传文案
    ├── GuncatUiPaint.ts             # 交互模式图表几何与数值格式化（纯逻辑，可单测）
    ├── CompactionRetention.ts       # 压缩时选择并保留用户原话
    ├── ContextCheckpoint.ts         # 上下文检查点、usage 锚点、前缀指纹与投影校验
    ├── SlashCommand.ts              # 斜杠命令目录、中文展示元数据、筛选与精确调用解析
    └── GuncatUiParts.ts             # 消息体切分：Markdown 文本片段 + guncat-ui 界面程序片段

entry/src/main/resources/rawfile/
├── agents.json + *_prompt*.md      # 聊天智能体定义与提示词
├── releases/                       # docs/releases/*.md 的随包原样副本（tooling/release-notes.py 同步）
└── skills/                         # Agent Skills v2：平铺目录 + frontmatter 单一事实源；见「3.3 技能系统」
    ├── docx/ xlsx/ ppt/            # Office Studio v4：SKILL.md + reference/*.md（interactive: true）
    ├── svg/                        # SVG 生图：SKILL.md + reference/*.md（interactive: true）
    ├── data-analysis/              # 数据分析：SKILL.md + references/ + scripts/ + assets/
    ├── data-report/ scientific-visualization/ financial-analysis/ experiment-data-analysis/
    ├── paper-reader/ paper-reviewer/ paper-rebuttal/ academic-writing/ reference-audit/ research-proposal/
    ├── contract-review/ labor-contract/ patent-drafting/ law/ translation/ marketing-material-review/
    ├── humanizer/ khazix-writer/ content-rewriter/ marketing-plan/ social-content/ …
    ├── html/ design-system/ …      # 设计与前端
    ├── deep-research/ industry-research/ questionnaire/ llm-eval/ research-lineage-map/ …
    ├── review-agent/ debugging/ prompt-engineering/ skill-creator/ …
    └── …/                          # 47 支；完整清单见 docs/SKILLS_CATALOG.md（由 frontmatter 生成）


test/
├── guncat-harness/                 # 纯逻辑单测 + 服务层 tsc + 界面文案护栏（含 SkillCatalog 一致性）
├── skills-harness/                 # 随包技能脚本的离线回归测试（Python unittest，主机可跑）
├── usage-harness/                  # 用量账本纯逻辑回归（北京时间/峰谷/归一化/聚合/CSV）
├── pptx-harness/                   # PPT/CSV/Word/Excel 服务层离线验证（Node 构建 + python 校验 + tsc 类型检查）
├── docx-harness/                   # Word 生成器/导入器离线验证（Node 构建 + python-docx 校验）
└── xlsx-harness/                   # Excel 生成器/导入器离线验证（Node 构建 + openpyxl 校验）
```

项目采用类似 MVVM 的分层方式：

- View：ArkUI 页面与组件。
- ViewModel：集中管理聊天、附件、配置、工作模式循环和持久化状态。
- Service：负责 SSE、Agent Loop、工具执行、本地文档解析、系统分享、TTS 和 ASR 等能力。
- Model：消息、对话、附件、工具调用记录、智能体及 API 配置模型。

> **扩展名即依赖规则**：ArkTS 禁止 `.ts` 文件导入 `.ets` 文件（`.ets` 可以导入 `.ts`）。新建/移动文件时先看依赖方向再定扩展名——需要被 `ChatViewModel.ets` / `WorkToolRunner.ets` 等 `.ets` 模块引用的能力（如 Office 生成、多模态）必须放在 `.ets`；纯逻辑工具（如 ZipWriter、PDF/Office 解析）放 `.ts` 即可被两侧复用。

## 数据流

```text
【聊天模式】
ChatService (SSE)
  → ChatViewModel
  → @Observed Message
  → @ObjectLink ChatBubbleView
  → RichTextView

【工作模式】每轮循环
用户任务 → ChatViewModel.executeWorkLoop
  → AgentLoopService.runTurn（三协议 SSE + 流式工具调用累积）
  → WorkToolRunner.execute → WorkFileService.executeTool
      → OfficeReader / PdfTextExtractor（读取）
      → DocxExporter / XlsxExporter（生成）
      → PptxBuilder / PptxImporter / PptxImage / DeckOps（PPT 写/读/编辑, 见「3.1」）
      → WorkSkillService（list_skills / load_skill, 见「3.3」）
  → 工具结果回填 ToolCallRecord → 按检查点投影下一轮模型窗口（摘要 + 保留原话 + 后缀）
  → 每轮一条 @Observed Message（思考/工具/文本）
  → ChatPage.buildWorkTimeline → WorkTurnView
```

## 核心组件

1. **ChatViewModel**

   - 管理对话列表、智能体选择、API 配置和输入状态。
   - 处理消息发送、流式响应、附件解析与重新生成。
   - 负责持久化存储和状态恢复。
   - 工作模式：`executeWorkLoop` 驱动 Agent 循环（每轮一条消息、工具执行、图片注入、上下文自动/手动压缩、检查点投影与 usage 锚点；循环主体默认由 `WorkLoopDriver` 驱动，见「2.1」）。

2. **ChatService**

   - 实现 SSE 流式通信和请求中断。
   - 支持 Chat Completions、Responses 与 Anthropic Messages 三种协议。
   - 解析增量回答并处理网络及服务端错误。

3. **AgentLoopService / WorkToolRunner / WorkFileService（工作模式三件套）**

   - `AgentLoopService`：单轮 LLM 请求——三协议请求体构建（含工具定义、图片消息）、流式工具调用累积、工作模式系统提示词。
   - `WorkToolRunner`：工具统一分发入口，实现需要 `.ets` 模块的能力（write_docx/xlsx/pptx、parse_document）。
   - `WorkFileService`：沙箱工作区全部文件操作、文件类工具实现、工具 Schema（`toolDefs()`）、工作区打包导出。

4. **MultimodalService**

   - 处理图片、文本、PDF 和 Office 文档。
   - 支持预解析、重试与并发控制。
   - 支持 Responses API 图片和文件直传。

5. **OfficeReader / PdfTextExtractor / Flate（本地解析引擎）**

   - `OfficeReader`：解包 OOXML 并按标签边界抽取 `w:t`/`a:t`/`sharedStrings` 文本。
   - `PdfTextExtractor`：字节层对象表 + ObjStm 展开 + 页面树资源继承 + ToUnicode CMap + 内容流文本。
   - `Flate`：纯 TS 的 DEFLATE/zlib 解压（SDK zlib 只有文件级 API，无法按缓冲区解压）。

6. **StorageManager**

   - 封装本地持久化：对话历史与 `Conversation.context`（上下文检查点、usage 锚点）同存沙箱文件 `filesDir/guncat_conversations.json`，800ms 合并写，主文件 + `.bak` + `.tmp` 三段式恢复；附件瘦身时保留顶层 `context`。配置/开关/朗读偏好存 Preferences，用量账本存 `filesDir/guncat_usage.json`。
   - 管理对话、配置、开关和朗读偏好。

7. **ContextCheckpoint / SlashCommand（上下文基础设施）**

   - `ContextCheckpointLogic` 负责前缀指纹、边界定位、检查点投影和基于服务端 usage 的预算估算；检查点损坏或前缀被改写时，`ChatViewModel` 回退完整历史。
   - `SlashCommandCatalog` / `SlashCommandParser` 分离 `/compact` 命令值与中文标题、说明，并处理输入匹配和选择填入；详细流程见[Agent 上下文压缩与持久化](context-compaction.md)。

8. **TextReaderService / BackgroundReaderService**

   - 查询和管理 CoreSpeechKit 音色。
   - 管理朗读、暂停、进度跳转与语速。
   - 通过 AVSession 和长时任务维持后台音频会话。

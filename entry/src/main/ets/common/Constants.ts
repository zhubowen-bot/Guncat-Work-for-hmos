export class Constants {
  // App info
  static readonly APP_NAME: string = 'Guncat Work';
  static readonly APP_VERSION: string = '8.0.0';
  // 检查更新: 公开链接用于未安装 AppTest 时兜底, Deep Linking 用于已安装时直达
  static readonly APP_TEST_PUBLIC_URL: string = 'https://appgallery.huawei.com/apptest/955nTWBlvx0';
  static readonly APP_TEST_DEEPLINK: string =
    'apptest://appgallery.huawei.com/apptest?inviteCode=955nTWBlvx0';

  // LocalStorage keys (统一存放在 Preferences 中, key 名字符串)
  static readonly LS_KEY_CONVERSATIONS: string = 'guncat_conversations';
  static readonly LS_KEY_API_CONFIG: string = 'guncat_api_config';
  static readonly LS_KEY_MULTIMODAL_CONFIG: string = 'guncat_mm_config';
  static readonly LS_KEY_API_PROFILES: string = 'guncat_api_profiles';
  static readonly LS_KEY_CURRENT_API_PROFILE_ID: string = 'guncat_current_api_profile';
  static readonly LS_KEY_THINKING_ENABLED: string = 'guncat_thinking_enabled';
  // 用量与成本页的用户参数(JSON: 汇率/月预算/OpenCode 套餐额度)与 DeepSeek 余额快照
  static readonly LS_KEY_USAGE_SETTINGS: string = 'guncat_usage_settings';
  static readonly LS_KEY_USAGE_BALANCE: string = 'guncat_usage_balance';
  // 本地内置联网搜索配置(JSON: 引擎选择 + 各引擎 API Key/BaseUrl), 与服务端联网搜索开关独立
  static readonly LS_KEY_LOCAL_SEARCH_CONFIG: string = 'guncat_local_search_config';
  // 工作模式的推理强度('max' / 'high' / 'low'), 作为 reasoning 强度参数下发
  static readonly LS_KEY_REASONING_EFFORT: string = 'guncat_reasoning_effort';
  // 交互模式的推理强度('high' / 'low' / 'off'): 与工作模式分开保存。
  // 交互模式要"快", 所以去掉 极高(max)、多了 关闭(off), 且默认档位是 low(见 ChatViewModel.interactiveEffort);
  // 两个模式各有各的档位, 互不影响。
  static readonly LS_KEY_INTERACTIVE_EFFORT: string = 'guncat_interactive_effort';
  // 交互模式「能力调度」档位 id('lite' / 'efficiency' / 'expert' / ...; 见 common/InteractiveTiers.ts)。
  // 档位决定交互模式的系统提示词主体与工具面; 未设置/脏值回退 light。
  static readonly LS_KEY_INTERACTIVE_TIER: string = 'guncat_interactive_tier';
  static readonly LS_KEY_WEB_SEARCH_ENABLED: string = 'guncat_web_search_enabled';
  static readonly LS_KEY_AUTO_READ_ENABLED: string = 'guncat_auto_read_enabled';
  // AI 生成标识总开关: 默认关闭(升级后也关闭); 打开后才在界面、复制文本和导出产物中
  // 写入显式/隐式 AI 标识。Python 侧通过 runtimeDir/aigc_mark.conf 读取同一开关。
  static readonly LS_KEY_AIGC_MARK_ENABLED: string = 'guncat_aigc_mark_enabled';
  // 个性化指令(JSON 数组: 每条含 id/名称/正文/生效范围/更新时间)。
  // 它们是用户长期偏好, 定时拼在系统提示词末尾, 不进会话存档。
  static readonly LS_KEY_PERSONAL_INSTRUCTIONS: string = 'guncat_personal_instructions';
  static readonly LS_KEY_CURRENT_AGENT_ID: string = 'guncat_current_agent';
  static readonly LS_KEY_CURRENT_CONV_ID: string = 'guncat_current_conv';
  // 表格识别页当前选择的配置 ('multimodal' / 'main'), 决定引用多模态解析还是主模型配置
  static readonly LS_KEY_TABLE_OCR_PROVIDER: string = 'table_ocr_provider';

  // API presets
  static readonly PRESET_OPENAI_COMPLETIONS_BASE_URL: string = 'https://api.openai.com/v1';
  static readonly PRESET_OPENAI_RESPONSES_BASE_URL: string = 'https://api.openai.com/v1';
  static readonly PRESET_ANTHROPIC_BASE_URL: string = 'https://api.anthropic.com/v1';

  // Default multimodal model
  static readonly DEFAULT_MM_BASE_URL: string = 'https://open.bigmodel.cn/api/paas/v4';
  static readonly DEFAULT_MM_MODEL: string = 'glm-4.6v-flash';

  // API endpoints
  static readonly CHAT_COMPLETIONS_PATH: string = '/chat/completions';
  static readonly RESPONSES_PATH: string = '/responses';
  static readonly MESSAGES_PATH: string = '/messages';
  static readonly ANTHROPIC_V1_MESSAGES_PATH: string = '/v1/messages';
  static readonly ANTHROPIC_DEEPSEEK_MESSAGES_PATH: string = '/anthropic/v1/messages';

  // 未在设置中填写 Max Tokens 时 Anthropic 协议默认下发的输出上限。
  // 取 128K 兼容输出上限较低的老模型(如 Qwen3.8-flash 等); 上限更大的模型
  // 可在设置中手动调高 Max Tokens。思考文本同样计入输出额度, 过低会截断回复。
  static readonly DEFAULT_MAX_OUTPUT_TOKENS: number = 128000;

  // SSE
  static readonly SSE_DONE_TOKEN: string = '[DONE]';
  static readonly SSE_DATA_PREFIX: string = 'data: ';

  // UI 限制
  static readonly MAX_INPUT_HEIGHT: number = 120;
  static readonly TOAST_DURATION_MS: number = 2200;
  // 流式期间持久化存档节流(全量序列化所有会话开销大, 高频调用会撑爆共享堆引发 OOM;
  // 常规持久化依赖工具步骤边界与流式结束/出错回调)
  static readonly STREAM_THROTTLE_MS: number = 5000;

  // 文件解析
  static readonly MAX_FILE_SIZE_MB: number = 20;
  static readonly MAX_FILE_PARSE_RETRY: number = 4;
  static readonly MAX_FILE_PARSE_RETRY_WAIT_MS: number = 800;
  static readonly FILE_PARSE_INTERLEAVE_MS: number = 200;

  // 会话持久化安全阈值(UTF-16 码元): Preferences 单值上限 16MB 字节,
  // 附件图片 base64 字节量超过该值即剥离, 防止序列化大字符串引发 OOM
  static readonly LS_CONVERSATIONS_SAFE_BYTES: number = 4 * 1024 * 1024;
  // 持久化时单条消息思考文本保留的末尾字符数(reasoning 是过程性内容, 无需全量落盘)
  static readonly REASONING_SAVE_MAX_CHARS: number = 20000;

  // ===== 工作模式 (Agent Loop + 沙箱工作区) =====
  // 工作模式虚拟智能体 id(与 agents.json 智能体平行, 注入在列表顶部)
  static readonly WORK_AGENT_ID: string = 'work';
  // 工作区根目录名(位于应用沙箱 filesDir 下, 按会话 id 分目录, 无需任何文件权限)
  static readonly WORKSPACE_ROOT_DIR: string = 'workspaces';
  // 任务清单文件(工作区根目录, 由 todo_write 工具维护)
  static readonly WORK_TODO_FILE: string = '.todo.json';
  // view_image 工具可读取的图片字节上限
  static readonly WORK_VIEW_IMAGE_MAX_BYTES: number = 8 * 1024 * 1024;
  // view_image 直接传网络图片 URL 时的长度上限(DeepSeek 视觉文档限制 8192 字符)
  static readonly WORK_VIEW_IMAGE_URL_MAX_CHARS: number = 8192;
  // view_image 的**兜底压缩**参数: 只在原图超过上面那个上限(否则根本没救了)时才启动,
  // 平时一律原样送原图 —— 固定压缩会把小字/表格压糊, 用户明确要求不要那么干。
  // 逐级降档: 先按 [边长, 质量] 试第一档, 仍超上限就继续降, 三档都不行才如实报错。
  static readonly WORK_VIEW_IMAGE_FALLBACK_EDGES: number[] = [2048, 1600, 1280];
  static readonly WORK_VIEW_IMAGE_FALLBACK_QUALITIES: number[] = [90, 82, 72];
  // 单次任务最多工具调用轮数(防失控保险: 防止工具调用死循环持续消耗, 正常长任务触不到)
  static readonly WORK_MAX_STEPS: number = 200;
  // read_file 单次读取上限(字节), 超出截断并提示
  static readonly WORK_READ_MAX_BYTES: number = 64 * 1024;
  // write/append_file 单次写入上限(字节)
  static readonly WORK_WRITE_MAX_BYTES: number = 512 * 1024;
  // 工具结果送回模型的字符上限
  static readonly WORK_RESULT_MAX_CHARS: number = 12000;
  // PDF 分页提取的默认页数(parse_document 的 page_count 默认值)
  static readonly WORK_PDF_PAGES_PER_CALL: number = 30;
  // PDF 转图的默认页数(pdf_to_images 的 page_count 默认值)
  static readonly WORK_PDF_RENDER_PAGES_PER_CALL: number = 10;
  // read_file 纯文本全量读取上限(字节), 行分页在该范围内进行
  static readonly WORK_READ_FULL_MAX_BYTES: number = 1024 * 1024;
  // read_file 单次返回的最大行数(字符预算另计, 防超长单行刷屏)
  static readonly WORK_READ_MAX_LINES: number = 600;
  // search_files 覆盖的 Office 文档(zip 容器)单文件大小上限
  static readonly WORK_SEARCH_OFFICE_MAX_BYTES: number = 20 * 1024 * 1024;
  // Office 抽取缓存单条文本的字符上限
  static readonly WORK_OFFICE_CACHE_MAX_CHARS: number = 2 * 1024 * 1024;
  // search_files 最大匹配条数
  static readonly WORK_SEARCH_MAX_MATCHES: number = 50;
  // search_files 单文件读取上限(字节)
  static readonly WORK_SEARCH_FILE_MAX_BYTES: number = 256 * 1024;
  // list_files 最大条目数与递归深度
  static readonly WORK_LIST_MAX_ENTRIES: number = 400;
  static readonly WORK_LIST_MAX_DEPTH: number = 6;
  // 上下文压缩时保留原样的最近消息条数(最近轮次对后续执行最关键, 不参与汇总)
  static readonly WORK_COMPACT_KEEP_MESSAGES: number = 12;
  // 上下文压缩摘要的最大字符数
  static readonly WORK_SUMMARY_MAX_CHARS: number = 2400;
  // 压缩后另行保留的原始用户要求: 单条与合计双限额, 防止摘要漏掉关键约束
  static readonly WORK_COMPACT_RETAIN_USER_MAX_CHARS: number = 16000;
  static readonly WORK_COMPACT_RETAIN_PER_MESSAGE_CHARS: number = 6000;
  // 深度思考条展开时工具结果的最大展示字符数
  static readonly WORK_STEP_DISPLAY_CHARS: number = 500;
  // LLM 请求自动重试次数(429/5xx/408/409/425/网络传输/流截断/空响应), 指数退避 500ms→8s+抖动;
  // 对齐安卓版: 3 → 5。手机网络抖动通常 1~2 次就恢复, 5 次以内足够, 再多用户会觉得"卡死"。
  static readonly WORK_LLM_RETRY_MAX: number = 5;
  // 聊天模式单轮流式请求的自动重试次数(聊天是一次性请求, 不必和长程任务一样多)
  static readonly CHAT_LLM_RETRY_MAX: number = 3;
  // 聊天模式本地联网搜索工具循环的最大搜索轮数(每轮可含多次 local_web_search 调用)。
  // 仅作防失控保险, 正常任务触不到; 对齐工作模式的宽松策略
  static readonly CHAT_SEARCH_MAX_ROUNDS: number = 50;
  // 模型上下文窗口 token 数(DeepSeek V4 系列 1M 级上下文; 超阈值自动压缩历史。
  // 预算优先用 API 返回的真实 prompt tokens 锚定, 无数据时按本会话实测字符→token 比例估算)
  // 注意: 上下文预算不得在无关优化里擅自改动(见 docs/agent-workflows/implementation-baseline.md)。
  static readonly WORK_CONTEXT_WINDOW_TOKENS: number = 1000000;
  // 压缩摘要请求自身遇到上下文超限时, 最多逐条丢弃多少条最旧历史后重试
  // (对齐 Codex: 压缩请求超限时移除最旧一项并继续压缩, 而不是直接回退整条裁剪)。
  static readonly WORK_COMPACT_OVERFLOW_MAX_DROPS: number = 8;
  // 触发上下文压缩的 token 占比(usage 锚定: 上一请求真实 prompt tokens 达阈值即压缩)
  static readonly WORK_COMPACT_TOKEN_RATIO: number = 0.85;
  // 请求历史的字符硬上限(内存安全阀): 即使模型声明 1M 上下文, 把数百万字符的
  // 历史 stringify 成请求体也会产生数倍峰值内存。超过该值时同样触发压缩/裁剪,
  // 避免低内存设备在构造请求阶段直接闪退。
  static readonly WORK_CONTEXT_MAX_CHARS: number = 2000000;
  // 压缩第一阶段(无模型参与)对早期工具结果的修剪阈值与头尾保留量
  static readonly WORK_PRUNE_RESULT_MAX_CHARS: number = 2500;
  static readonly WORK_PRUNE_KEEP_HEAD: number = 1200;
  static readonly WORK_PRUNE_KEEP_TAIL: number = 400;
  // 工具结果头尾保留式截断的尾部保留量(头部占 WORK_RESULT_MAX_CHARS 的其余额度)
  static readonly WORK_RESULT_KEEP_TAIL: number = 400;
  // PPT(Deck) 单张图片字节上限(工作区文件/data URL/http 下载共用)
  static readonly WORK_PPT_IMAGE_MAX_BYTES: number = 10 * 1024 * 1024;
  // PPT(Deck) 整册图片张数上限(去重后)
  static readonly WORK_PPT_MAX_IMAGES: number = 40;
  // Word(Doc) 单张图片字节上限(工作区文件/data URL/http 下载共用)
  static readonly WORK_DOC_IMAGE_MAX_BYTES: number = 10 * 1024 * 1024;
  // Word(Doc) 整篇图片张数上限(去重后)
  static readonly WORK_DOC_MAX_IMAGES: number = 40;
  // Word(Doc) 内容块(block)数量上限(含封面/目录占位)
  static readonly WORK_DOC_MAX_BLOCKS: number = 400;
  // Word(Doc) 表格列数/行数上限(防畸形表格撑爆内存)
  static readonly WORK_DOC_TABLE_MAX_COLS: number = 20;
  static readonly WORK_DOC_TABLE_MAX_ROWS: number = 500;
  // read_docx 外来文档抽取图片的单张/总数上限
  static readonly WORK_DOC_IMPORT_MAX_IMAGES: number = 40;
  // read_docx 导入单文档的解包/解析保护上限(与 Office 抽取同量级)
  static readonly WORK_DOC_IMPORT_MAX_BYTES: number = 20 * 1024 * 1024;
  // Excel(Workbook) 工作表数量上限
  static readonly WORK_XLSX_MAX_SHEETS: number = 20;
  // Excel(Workbook) 单表行数/列数上限(防畸形表撑爆内存)
  static readonly WORK_XLSX_MAX_ROWS: number = 1000;
  static readonly WORK_XLSX_MAX_COLS: number = 60;
  // read_xlsx/edit_xlsx 外来工作簿导入保护上限
  static readonly WORK_XLSX_IMPORT_MAX_ROWS: number = 5000;
  static readonly WORK_XLSX_IMPORT_MAX_COLS: number = 100;
  static readonly WORK_XLSX_IMPORT_MAX_BYTES: number = 20 * 1024 * 1024;
  // 技能单文件送入模型的字符上限：32,000（正文建议 4-16k、SKILL.md 硬上限 22k；可完整容纳最长品牌参考 29,849）
  static readonly WORK_SKILL_MAX_CHARS: number = 32000;
  // load_skill 结果(正文 + 资源索引 + 头)送回模型的总上限：36,000（主循环与子代理共用；高于通用工具结果上限）
  static readonly WORK_SKILL_RESULT_MAX_CHARS: number = 36000;
  // download_file 单文件下载字节上限
  static readonly WORK_DOWNLOAD_MAX_BYTES: number = 20 * 1024 * 1024;
  // write_svg 的 SVG 源码字符上限
  static readonly WORK_SVG_MAX_CHARS: number = 512 * 1024;
  // transform_file 输入文本字节上限(与 Office 抽取缓存同量级, 保证 UI 线程上求值可在数百毫秒内完成)
  static readonly WORK_TRANSFORM_INPUT_MAX_BYTES: number = 2 * 1024 * 1024;
  // transform_file 输入行数上限
  static readonly WORK_TRANSFORM_MAX_ROWS: number = 100000;
  // transform_file 管道步数上限
  static readonly WORK_TRANSFORM_MAX_STEPS: number = 30;
  // transform_file 预览行数
  static readonly WORK_TRANSFORM_PREVIEW_ROWS: number = 3;
  // transform_file 写盘字节上限(csv 之外的输出格式可能膨胀)
  static readonly WORK_TRANSFORM_OUTPUT_MAX_BYTES: number = 8 * 1024 * 1024;
  // transform_file xlsx 输出的行数上限(内存型构建, 超大表请用 csv)
  static readonly WORK_TRANSFORM_XLSX_MAX_ROWS: number = 50000;

  // ===== Guncat Work 6.4 交互模式 (Intelligent UI) =====
  // 交互模式虚拟智能体 id: 与 work 平行的第三个身份, 会话 mode 取 'interactive'。
  // 与工作模式共用 Agent Loop 与沙箱工作区, 但**行为纪律相反**(快车道):
  //   - 系统提示词不拼接工作模式的 build()(那套"建清单/先加载技能/反复核验/落盘成文"的纪律
  //     会变成一串无用工具调用), 改走 PromptBuilder.buildInteractive();
  //   - 工具面照旧与工作模式完全相同(同一份 ToolRegistry 定义), 但要求**默认零调用**;
  //   - 交付形态是一份 guncat-ui lang 界面程序, 由 GuncatUiView 原生渲染并回传用户操作。
  static readonly INTERACTIVE_AGENT_ID: string = 'interactive';
  // 会话模式字符串('chat' | 'work' | 'interactive')
  static readonly MODE_CHAT: string = 'chat';
  static readonly MODE_WORK: string = 'work';
  static readonly MODE_INTERACTIVE: string = 'interactive';
  // 界面围栏的语言标记(与 GuncatUiLang.FENCE_LANG 一致; 也接受 openui-lang)
  static readonly UI_BLOCK_LANG: string = 'guncat-ui';
  // 主回答没有产出可渲染界面时, 自动重新生成一次的兜底用户消息
  static readonly UI_CONTINUE_MESSAGE: string =
    '【系统】你的上一条回复没有产出可用的 guncat-ui 界面程序。请把结论与数据重新组织成一份完整的界面程序: 第一行必须是 root = Card([...]), 参数按位置传递, 每个定义的标识符都要被引用。';
  static readonly UI_CONTINUE_MAX_ROUNDS: number = 2;
  // forceJsonMode 专用请求未显式配置 max_tokens 时的默认输出上限
  // (协议层保留的能力: 交互模式已改用 guncat-ui lang, 不再走 JSON Output)
  static readonly DEFAULT_JSON_OUTPUT_TOKENS: number = 8000;

  // ===== Guncat Work 6.1 (DeepSeek Harness 移植) =====
  // 工具输出溢出暂存目录(工作区内, 不注入运行时快照文件树; 对齐 dsh 的 spill store)
  static readonly WORK_SPILL_DIR: string = '.spill';
  // 溢出截断后保留的头/尾字符量(头尾之间标注省略与完整结果定位)
  static readonly WORK_SPILL_HEAD_CHARS: number = 6000;
  static readonly WORK_SPILL_TAIL_CHARS: number = 600;
  // grep 工具: 最大命中数 / 单文件读取上限
  static readonly WORK_GREP_MAX_MATCHES: number = 200;
  static readonly WORK_GREP_FILE_MAX_BYTES: number = 1024 * 1024;
  // glob 工具: 返回路径数上限
  static readonly WORK_GLOB_MAX_FILES: number = 500;
  // edit 工具 diff 卡片上下文行数
  static readonly WORK_EDIT_CONTEXT_LINES: number = 3;
  // ===== 编辑前读取守卫(见 common/FileObservation) =====
  // 登记表容量上限(条数): 超出按最旧登记淘汰。被淘汰的代价只是那次编辑被拒后重新读一遍,
  // 不会改坏文件, 所以宁可粗保护也不做复杂 LRU。
  static readonly WORK_FS_OBSERVATION_MAX_ENTRIES: number = 2048;
  // 版本指纹里参与哈希的字节数(只取开头这么多)。指纹只回答「这段字节变过没有」,
  // 不承担完整性校验, 因此不必覆盖全文。
  static readonly WORK_FS_VERSION_HASH_BYTES: number = 8192;
  // ===== 用户消息里的 @文件引用(见 service/WorkspaceMentionService) =====
  // 单轮最多附上几份文件: @ 十份大文件等于一次性把整个工作区塞进上下文,
  // 超出预算的引用会在正文里写明「未附上」, 而不是静默少给。
  static readonly WORK_MENTION_MAX_FILES: number = 8;
  // 单个被引用文件的正文上限(字符)
  static readonly WORK_MENTION_MAX_FILE_CHARS: number = 24000;
  // 本轮所有引用正文的合计上限(字符)
  static readonly WORK_MENTION_TOTAL_MAX_CHARS: number = 60000;
  // ===== 工作区项目指令文件(AGENTS.md 一类) =====
  // 每轮只自动载入优先级最高的一个有效文件; 正文字符预算与工具结果上限同级,
  // 超长部分明确标注并保留 read_file 续读入口, 不把整份大文件塞进运行时快照。
  static readonly WORK_INSTRUCTION_FILES: string[] = ['AGENTS.md', 'CLAUDE.md', 'GUNCAT.md'];
  static readonly WORK_INSTRUCTION_MAX_CHARS: number = 24000;
  static readonly WORK_INSTRUCTION_MAX_BYTES: number = 96 * 1024;
  // web_fetch: 下载字节上限 / 送回模型字符上限
  static readonly WORK_WEBFETCH_MAX_BYTES: number = 2 * 1024 * 1024;
  static readonly WORK_WEBFETCH_MAX_CHARS: number = 24000;
  // schedule 工具: 单会话提醒数上限 / 循环提醒最小间隔(秒)
  static readonly WORK_SCHEDULE_MAX: number = 10;
  static readonly WORK_SCHEDULE_MIN_EVERY_SEC: number = 300;
  // subagent: 子代理最大步数 / 工具结果送回字符上限(复用 WORK_RESULT_MAX_CHARS)
  static readonly WORK_SUBAGENT_MAX_STEPS: number = 40;
  // 子代理工作区隔离: 未指定 output_dir 时自动分配 <前缀>/sa_<序号>/ 独立产出目录
  static readonly WORK_SUBAGENT_OUTPUT_DIR_PREFIX: string = 'subagents';
  // run_js 工具(JSVM-API 沙箱): 源码/输入文件/超时/输出 上限。
  // 说明: 沙箱输出文件最终仍走工作区写入, 单文件上限沿用 WORK_WRITE_MAX_BYTES。
  static readonly WORK_JS_MAX_CODE_BYTES: number = 128 * 1024;
  static readonly WORK_JS_MAX_INPUT_FILES: number = 6;
  static readonly WORK_JS_INPUT_FILE_MAX_BYTES: number = 512 * 1024;
  static readonly WORK_JS_INPUT_TOTAL_MAX_BYTES: number = 1024 * 1024;
  static readonly WORK_JS_DEFAULT_TIMEOUT_MS: number = 10000;
  static readonly WORK_JS_MAX_TIMEOUT_MS: number = 30000;
  static readonly WORK_JS_HEAP_MB: number = 256;
  static readonly WORK_JS_STDOUT_KB: number = 64;
  static readonly WORK_JS_MAX_OUTPUT_FILES: number = 16;
  static readonly WORK_JS_OUTPUT_TOTAL_KB: number = 4096;
  // 超时被放弃的执行(无法回收的线程)达到该数量后拒绝再执行, 避免持续耗电
  static readonly WORK_JS_MAX_ABANDONED: number = 2;
  // shell 工具(IEC 原生执行核: 命令是 HarmonyOS .so, fork 后直接跑, 无虚拟机)
  // 工具名集中在这里, 避免 service 之间互相 import 造成循环依赖
  static readonly WORK_SHELL_TOOL_NAME: string = 'shell';
  static readonly WORK_SHELL_DEFAULT_TIMEOUT_MS: number = 60000;
  static readonly WORK_SHELL_MAX_TIMEOUT_MS: number = 240000;
  // 单条命令正文 / stdin / 送回模型的输出 上限(输出超出部分落盘到工作区 .spill/)
  static readonly WORK_SHELL_MAX_COMMAND_BYTES: number = 64 * 1024;
  static readonly WORK_SHELL_MAX_STDIN_BYTES: number = 64 * 1024;
  static readonly WORK_SHELL_MAX_OUTPUT_BYTES: number = 60 * 1024;
  // 送回模型的输出字符上限(超出的完整内容拷进工作区 .spill/, 用 read_file 读回)
  static readonly WORK_SHELL_HEAD_CHARS: number = 20000;
  // shell 工具的执行护栏上限: 命令上限 + 输出读取余量
  static readonly WORK_SHELL_TOOL_TIMEOUT_MS: number = 360000;
  // run_python 工具(原生 CPython 3.12): 与 shell 共用工作区, 但跑在应用进程内的真解释器上
  static readonly WORK_PY_TOOL_NAME: string = 'run_python';
  // 运行库内容版本: 换 libpython / 标准库后要改这里, 触发重新释放
  static readonly WORK_PY_RUNTIME_REV: string = '2026-12-24-layout-clamp';
  static readonly WORK_PY_MAX_CODE_BYTES: number = 128 * 1024;
  static readonly WORK_PY_DEFAULT_TIMEOUT_MS: number = 30000;
  static readonly WORK_PY_MAX_TIMEOUT_MS: number = 180000;
  // 送回模型的输出字符上限(超出部分落盘到工作区 .spill/)
  static readonly WORK_PY_MAX_OUTPUT_CHARS: number = 20000;
  // 执行护栏: 覆盖"解释器超时 + 结果整理"
  static readonly WORK_PY_TOOL_TIMEOUT_MS: number = 200000;

  // 工具并发执行的滚动池大小(对齐 dsh 的 maxParallelToolCalls, 只作用于只读并行段)
  static readonly WORK_MAX_PARALLEL_TOOLS: number = 4;
  static readonly WORK_ALLOW_PARALLEL_TOOLS: boolean = true;
  // 子代理并行派发: 是否把 subagent 归入并行组 + 全局最大并发子代理数(与只读池一致取 4)
  static readonly WORK_ALLOW_PARALLEL_SUBAGENTS: boolean = true;
  static readonly WORK_MAX_PARALLEL_SUBAGENTS: number = 4;
  // 循环主体是否走 WorkLoopDriver 纯驱动(接入桥梁见 service/WorkLoopDriverBridge.ts):
  // 已切换为 true, 由驱动接管循环级状态机/计划器; 如需回退旧 executeWorkLoop 改回 false 即可
  static readonly WORK_USE_DRIVER_LOOP: boolean = true;
  // 插话兜底续跑上限: 循环已经决定收尾之后才到达的插话(收尾竞态), 最多再补几轮把它交给模型;
  // 正常路径不会走到这里(收尾前会先检查队列), 这个上限只防"用户不停插话"把循环拖成死循环
  static readonly WORK_STEER_TAIL_ROUNDS: number = 4;
  // 单次工具调用的兜底超时(ms): 兜住个别工具自身无超时控制的同步重活(如大 Office/PDF 处理),
  // 超时后返回 ERROR 结果并继续循环, 不无限期占住 Agent Loop。网络类工具自身超时更短。
  static readonly WORK_TOOL_TIMEOUT_MS: number = 180000;
  // 人工等待类工具(ask_user_question)的超时口径: **等的是人, 不是机器**。
  // 卡片在界面上的等待上限是 5 分钟; 外层护栏(上面那个 180s 默认值)比它短的话,
  // 第 3 分钟之后作答会落进一次已经结束的调用里 —— 卡片还挂着, 答案却被静默丢弃。
  // 所以护栏必须盖满「等待上限 + 余量」, 见 WorkFileService.ensureToolRegistry 的 setRuntimeConfig。
  static readonly WORK_ASK_WAIT_TIMEOUT_MS: number = 300000;
  static readonly WORK_ASK_TOOL_GUARD_TIMEOUT_MS: number = 360000;  // 300000 等待 + 60000 余量
  // System Prompt 工具目录模式(Prompt A/B): 'static_plus_dynamic'=静态手写目录+动态补充(默认);
  // 'dynamic_only'=完全用 ToolRegistry 自动生成的目录(供 A/B 对比)
  static readonly WORK_PROMPT_TOOL_DIRECTORY_MODE: string = 'static_plus_dynamic';
  // 技能目录模式: full_index(完整清单进提示词, 默认) / trigger_only(只留触发提示, 渐进披露)
  static readonly WORK_PROMPT_SKILL_DIRECTORY_MODE: string = 'full_index';
  // 会话事件日志(JSONL)目录(位于应用沙箱 filesDir 下, 与工作区平行)
  static readonly WORK_SESSIONS_DIR: string = 'sessions';
  // 事件日志中单条思考文本的截断上限(过程性内容)
  static readonly WORK_LOG_REASONING_CHARS: number = 2000;
  // 单个 diff 卡片最多的展示行数(超出折叠)
  static readonly WORK_DIFF_MAX_LINES: number = 400;
  // 手动停止一轮时追加到正文末尾的标注。
  // 生产者是 ChatViewModel.finalizeWorkTurn, 消费者是 WorkTurnView 的活动折叠栏
  // (据此把"已完成"显示成"已停止") —— 所以必须是同一份常量, 不要在两处各写一遍字面量。
  static readonly WORK_STOPPED_NOTE: string = '任务已手动停止';
}

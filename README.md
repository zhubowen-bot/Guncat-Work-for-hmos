# Guncat Work（鸿蒙版）
<!-- ALL-CONTRIBUTORS-BADGE:START - Do not remove or modify this section -->
[![All Contributors](https://img.shields.io/badge/all_contributors-8-orange.svg?style=flat-square)](#contributors-)
<!-- ALL-CONTRIBUTORS-BADGE:END -->

> 中文 | [English](README_EN.md)

**鸿蒙手机上的原生 AI 工作台** —— 用 ArkTS / ArkUI 从零构建，非套壳。**鸿蒙手机可用，不止鸿蒙电脑**：**原生 `shell`**（mksh + toybox/libarchive/git/ssh/node，命令是 HarmonyOS `.so`，不经虚拟机）与**原生 CPython 3.12**（编成 HarmonyOS `.so` 在进程内直跑，numpy / pandas / scipy / matplotlib 全离线）都在机内真跑，**49 个工具 + 47 个技能**的 Agent Loop 端侧闭环，**Intelligent UI**（一句话直出可操作界面）与 **Harness**（多轮工具循环 + 沙箱工作区）两种当红形态真机跑通，PPT / Word / Excel / 绘图端侧直出。

电脑版见 [Guncat Work（电脑版）](https://github.com/zhubowen-bot/Guncat-Work-for-pc)（Electron 38）。

安卓版见 [Guncat Work（安卓版）](https://github.com/zhubowen-bot/Guncat-Work-for-android)（Java 壳 + WebView（SPA））。

当前应用版本：`8.0.0` · 完整变更见 [更新记录](CHANGELOG.md)

<!-- 演示位（可选升级）：真机录屏 30–60 秒 —— 进工作模式 → 一句话生成 PPT → 产物卡片展开 → 切到交互模式拖滑块重算。动态 GIF 比静态截图更有说服力。 -->

![HarmonyOS](https://img.shields.io/badge/HarmonyOS-API%2026%20(26.0.0)-blue)
![version](https://img.shields.io/badge/version-8.0.0-blue)
![forms](https://img.shields.io/badge/Agent%20Forms-Intelligent%20UI%20%2B%20Harness-blueviolet)
![shell](https://img.shields.io/badge/shell-IEC%20native%20%C2%B7%20no%20VM-orange)
![python](https://img.shields.io/badge/CPython-3.12%20native-3776AB)
![tools](https://img.shields.io/badge/%E5%86%85%E7%BD%AE%E5%B7%A5%E5%85%B7-49-informational)
![skills](https://img.shields.io/badge/%E6%8A%80%E8%83%BD-47-informational)
[![license](https://img.shields.io/badge/license-Apache%202.0%20%2B%20NO%20CLAUDE-red)](LICENSE)
[![CI](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/actions/workflows/ci.yml/badge.svg)](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/actions/workflows/ci.yml)

<p align="center">
  <a href="docs/images/interactive-home.png"><img src="docs/images/interactive-home.png" width="23%" alt="交互模式首页" /></a>
  <a href="docs/images/interactive-ui.png"><img src="docs/images/interactive-ui.png" width="23%" alt="交互模式直出的可操作界面" /></a>
  <a href="docs/images/work-delivery.jpg"><img src="docs/images/work-delivery.jpg" width="23%" alt="工作模式长程任务交付" /></a>
  <a href="docs/images/run-js.png"><img src="docs/images/run-js.png" width="23%" alt="run_js 设备内 Shell 执行沙箱" /></a>
</p>

<p align="center"><sub>交互模式首页 · 交互模式直出的可操作界面 · 工作模式长程任务交付 · 设备内 Shell 沙箱</sub></p>

## 手机上真的能跑什么

- ⚡ **原生 shell，不是"模拟一个 shell"**：`shell` 工具的命令都是 HarmonyOS 原生 `.so`（mksh、toybox、libarchive、git、dropbear、node），由 IEC 执行核 fork 后直接跑——**没有虚拟机、没有指令翻译、不需要 JIT 权限**；管道 / 重定向 / 通配符 / `sed` / `awk` / `find` / `tar` / `git` / `ssh` 全是真的，单条命令 0.2~1.5 秒。工作目录与本会话工作区是**同一份文件系统**：`cat data/a.csv` 与 `read_file("data/a.csv")` 读的是同一份内容，不是副本。
- 🐍 **原生 CPython 3.12，不是仿真**：解释器编成 HarmonyOS 原生 `.so`，在应用进程内直接跑（不经指令翻译，比早期的虚拟机解释执行快 2~3 个数量级）；numpy / pandas / **scipy** / matplotlib / python-docx / python-pptx / reportlab / sympy 等随包离线可用，中文开箱能画。
- 🧠 **端侧 AgentLoop**：49 个内置工具 + 47 个技能，多轮工具循环、子代理并行派发、定时提醒 / 自主目标 / 会话事件检索、自动载入项目约定、持久化上下文压缩与续接——长程任务在手机上自己跑完，产物落在沙箱工作区。
- 📊 **端侧直出交付物**：PPT / Word / Excel 走随包的 Office Studio——用 `run_python` / `shell` 跑构建脚本，生成原生可编辑的设计级文档（PPT 支持原生动画、Morph 与程序化动态素材），并输出预览与自检报告；旧版 JSON 中间层仍可读回/编辑。PDF 与 Office 全部本地解析，**不消耗多模态配额**。
- ✦ **Intelligent UI**：一句话进来，一张能拖、能点、改参数即时重算的原生界面出去——图表、表格、指标卡、选项卡、表单控件全部原生渲染。

## 两个当红形态，都在端侧真机跑通

| 形态          | 对标                                           | 在 Guncat Work 里的样子                                                                            |
| ----------- | -------------------------------------------- | --------------------------------------------------------------------------------------------- |
| ✦ **交互模式**  | GPT 的 **Intelligent UI**                     | 一句话进来，一张**能拖、能点、能改参数并即时重算**的原生界面出去：图表 / 表格 / 指标卡 / 选项卡 / 表单控件全部原生渲染，默认零工具调用、一轮直出              |
| 🛠 **工作模式** | **DeepSeek Harness**（dsh，Codex 式 Agent Loop） | 多轮工具循环 + 每会话独立沙箱工作区 + 49 个内置工具，长程任务自主执行，端侧直出 PPT / Word / Excel / SVG，产物卡片由模型选定最终交付物并附行级 diff |

两个形态共用同一套 Agent Loop 与沙箱工作区，差别在于下发的工具面：工作模式是 49 个内置工具全量 + 多轮工具循环 + 长程交付，交互模式默认零工具调用、一轮直出界面。应用启动默认进入交互模式，空态大标题处的「交互模式 / 工作模式」胶囊可一键切换。

两者共用同一套端侧执行环境：`shell`、原生 CPython、本地 Office 生成器，全部在机内完成，不依赖远程执行服务。

交互模式把回答渲染成原生可操作界面——图表、表格、指标卡、选项卡与表单控件，控件的取值可以回传模型触发重算；工作模式则是 DeepSeek Harness（dsh）Agent Loop 的端侧移植。交互模式还支持能力调度，可在设置 →「能力」→「能力调度」中切换九档提示词（轻简、效率、专家、经典、论文转换、法律检索、深度研究、信息筛滤、LLM 评估）。档位如何适配交付形态见[提示词适配说明](docs/prompts/interactive-tier-adaptation.md)，九档完整的系统提示词见[能力调度档位导出](docs/prompts/interactive-tiers/README.md)。

对上游的研究材料也在仓库里：[open-intelligent-ui 规格](docs/reference/open-intelligent-ui-spec.md) · [openui-lang 规范](docs/reference/openui-lang-spec.md)。

## 能力概览

- **两种当红 Agent 形态**：**交互模式**对标 GPT 的 Intelligent UI —— 一句话进来，一张能操作的界面出去，默认零工具调用、一轮直出，界面里的滑块、开关、下拉即时重算；**工作模式**是 DeepSeek Harness 的端侧移植 —— 多轮工具循环 + 沙箱工作区 + 长程交付（产物卡片附行级 diff）。
- **上下文压缩与续接**：工作/交互模式按现有预算自动压缩，空闲时输入 `/` 可从中文命令面板选择 `/compact` 手动整理；压缩后的模型窗口由状态摘要、保留的用户原话与后续消息投影，完整对话历史仍可回看。检查点随会话保存，重启或发起下一任务后继续生效；检查点失效时安全回退完整历史。
- **原生 shell（无虚拟机）**：`shell` 工具里的命令都是 HarmonyOS 原生 `.so`（mksh、toybox、libarchive 的 tar/unzip/zip/cpio、git、ssh/scp、node），由 IEC 执行核 fork 后直接跑，管道 / 重定向 / 通配符 / `sed` / `awk` / `find` / `tar` / `git` 全部是真的；工作目录与本会话工作区是同一份文件系统（`cat data/a.csv` 与 `read_file("data/a.csv")` 是同一份文件）。无冷启动，单条命令 0.2~1.5 秒。
- **原生 CPython，不是仿真**：`run_python` 把 CPython 3.12 编成 HarmonyOS 原生 `.so`，在应用进程内直接跑；numpy / pandas / scipy / matplotlib / Pillow / lxml / sympy / python-docx / python-pptx / reportlab 等随包离线可用，中文开箱能画；shell 里的 `python3` 也指向同一个解释器（新进程，`PYTHONHOME` 已接好）。
- **端侧直出 Office**：Office Studio 随包提供 `guncat_office` 设计引擎，模型写 Python 构建脚本即可生成高端 PPT / Word / Excel：自由构图与主题、原生矢量图表、封面/目录域/三线表/统计卡、KPI 看板与财务公式，附逐页预览与 QA 报告。Word 提供 7 种封面骨架与可关装饰、表格配色/正文排版参数、奇偶页眉与文字水印，以及可清除引擎署名的白标输出。PPT 还支持原生入场/强调/退场动画、Morph 平滑切换、自动播放与程序化动态 GIF；旧版 JSON 中间层工具保留用于简单草稿和兼容。详细用法见 [Office Studio 架构](docs/architecture/office-studio.md)。
- **49 个内置工具**：文件增删改查与模式匹配搜索、任务清单、图片查看、网络下载、PDF 解析、Office 读写、数据管道（旧版兼容）、JSVM-API 的 `run_js`（旧版兼容），以及原生 `shell` / `run_python` 执行能力；新增 `extract_skill_assets` 把技能随包脚本/模板释放到工作区，配合 `list_skills` / `load_skill` 构成「读指南 → 取脚本 → 本机运行」的完整闭环。
- **用量与成本**：本地逐请求记账、按日聚合为 53 周热力图；内置 DeepSeek 峰谷价与 OpenCode 额度统计，支持月预算、CSV 导出与清空，记账只在响应结束时做 O(1) 归一化，不进入流式热路径。
- **AI 生成内容标识**：设置 →「系统」→「AI生成标识」子页中的开关控制界面、复制文本与导出/生成产物中的显式与隐式标识；设置首页该行只显示「已开启」或「已关闭」，开关默认关闭，升级后也保持关闭，只有手动打开后才写入。开启后回答、交互界面、复制文本与 Word / PowerPoint / Excel / SVG 等带 `AI生成` 显式标识，Office 文件在 `docProps/custom.xml`、SVG 在 `<metadata>` 中写入符合 GB 45438-2025 附录 E 的 AIGC 隐式标识；关闭时全部不写入。应用不内置、不代理大模型，模型服务由用户自行配置。
- **独立设置页**：按「模型」「能力」「声音」「系统」分组。系统中的「存储空间」可查看应用占用和构成，按天数筛选或自定义勾选要清理的对话、工作区和缓存；自动清理默认关闭，开启后默认保留工作区文件。设置修改自动保存。
- **个性化指令**：设置 →「能力」→「个性化指令」集中维护自己的长期偏好（语气、格式、术语、工作习惯等），不必每次对话重复交代。列表每条右侧带开关，可随时开启或关闭该条（关闭后保留内容与范围、不再拼进提示词）。每条可选填名称（40 字上限）与正文（8000 字上限，支持 Markdown），「Markdown 渲染」只切换编辑页的原文 / 渲染预览，默认不渲染，保存的始终是原始文本。生效范围多选——交互模式、工作模式与每个聊天引擎，新建默认勾选交互模式与工作模式，至少选一个才能保存；编辑时可删除（二次确认），有未保存修改时返回会提示放弃编辑。保存后，所选范围的系统提示词末尾会追加一段「# 个性化指令（用户在设置中添加）」，每条正文包在 `<personal-instruction>` 标签里（填了名称时带 `name` 属性），并说明这些内容是长期用户偏好、不是新任务；原有提示词前缀逐字节不变，只在结尾追加，指令不改时相邻轮次仍可命中 KV 缓存。指令只存本地、不上传不云同步；单条 8000 字，拼进提示词总预算 16000 字符，超出按添加顺序截断并标注；不注入子代理、标题生成与上下文摘要等内部请求，不改变工具面与权限。
- **三协议接入**：OpenAI Completions（`/chat/completions`）、OpenAI Responses（`/responses`）、Anthropic Messages（`/messages`），均支持图片直传；DeepSeek 官方端点的图片优先走 Files API（上传失败回退 Base64），并支持公网图片 URL 直传；深度思考与联网搜索按各协议显式控制。
- **内置本地联网搜索**：软件内置、无需手动开关，工作模式与聊天模式都能调用，不受制于服务端联网开关。
- **47 个技能（Skills v2）**：平铺的 Agent Skills，按领域分组、按需加载；每支由 `SKILL.md` + 参考资料 + 可选 Python 脚本/模板组成，元数据单一事实源、技能目录自动生成。除 Office Studio 四支外，覆盖数据分析/经营复盘、自包含 HTML 数据报告、出版级科研图表、财务分析与估值建模、实验统计、PDF 读取与操作/生成、论文速读（页码级证据）/评审/rebuttal/引用审计、合同审查、劳动合同、专利撰写、公文写作、深度研究、行业研究、问卷、模型评测、去 AI 味、公众号长文、多平台改写、营销策划、社媒内容、HTML 与品牌设计系统、技能创作、提示词工程、代码评审、调试、测试与性能、安全威胁评审等。`extract_skill_assets` 释放后即可用 `shell`/`run_python` 运行随包脚本，脚本与校验纳入离线回归。
- **原生 Markdown**：CommonMark 与 GFM 常用语法、代码高亮、表格、任务列表、LaTeX 行内与块级公式、Mermaid 图表，深浅色主题自动适配。
- **附件与分享**：图片 / 文档直传或预解析、256px 缩略图、快捷拍照、导出 Markdown 回答为 Word（含 LaTeX → OMML 原生公式）、通过系统分享或“打开方式”接收 PDF / Office / 图片 / 文本 / 普通文件。
- **语音**：CoreSpeechKit 朗读（可切换系统音色与倍速、支持锁屏与后台继续、控制条可拖动）与原生语音输入。
- **文件管理**：从侧边栏进入，按历史对话浏览各工作区文件，空工作区不在列表中显示（工作区内部的空子目录照常显示）；支持页内文本（前 128 KB）与常用图片预览、系统预览 / 打开方式兜底、重命名、删除（二次确认）、单文件 / 文件夹 / 整工作区 ZIP 导出、分享、上传和新建文件夹，改动与历史对话共享同一份工作区目录。
- **自适应界面**：宽屏三栏、窄屏单列加抽屉；跟随系统切换深浅色主题，并同步状态栏、导航栏与 Markdown 样式。

完整功能清单与实现细节见 [主要功能](docs/features.md)。

## 快速开始

### 环境要求

- DevEco Studio 26.0.0 或兼容版本
- HarmonyOS SDK API 26（`26.0.0`），应用最低运行 API 24（`6.1.1`）
- HarmonyOS 手机真机（平板 / 2in1 亦可，宽屏自动展开三栏布局）

### 构建

使用 DevEco Studio 打开项目后，配置签名并运行 `entry` 模块即可。命令行构建示例：

```bash
hvigorw --mode module -p product=default -p module=entry@default -p buildMode=debug assembleHap
```

构建步骤：

1. 克隆或下载项目。
2. 还原大体积随包库：`bash scripts/prepare-big-libs.sh`（仓库里 `libnode.so` 存为
   `libnode.so.xz`，约 23MB；GitHub 拒绝 >100MB 单文件。跑过 `build_node.sh` 的
   可跳过，已存在的 `.so` 不会被覆盖）。
3. 使用 DevEco Studio 打开**仓库根目录**。
4. 安装并选择 HarmonyOS SDK API 26。
5. 配置调试或发布签名。
6. 连接 HarmonyOS 真机。
7. 运行 `entry` 模块，或使用上述命令构建 HAP。

### Shell 工具（IEC 原生执行核）的额外产物

`shell` 工具依赖随包的 HarmonyOS 原生 `.so`（已入库，随 HAP 的 `libs/arm64-v8a/` 分发）。
执行核本身是 `libiec_server.so`（exec/tty 服务、loader、shim）；命令 → `.so` → 入口与
`IecRuntime.ets` 的 `add(...)` 一一对应：

| 命令                                                                                         | 随包 `.so`                           | 入口                         |
| ------------------------------------------------------------------------------------------ | ---------------------------------- | -------------------------- |
| `sh` / `mksh`                                                                              | `libmksh.so`                       | `main`                     |
| `toybox` 及 70+ applet（`ls/cat/grep/sed/awk/find/xargs/…`）                                  | `libtoybox.so`                     | `bsh_toybox_main`          |
| `tar` / `bsdtar`                                                                           | `libbsdtar.so`                     | `iec_bsdtar_main`          |
| `unzip`                                                                                    | `libbsdunzip.so`                   | `iec_bsdunzip_main`        |
| `cpio` / `bsdcpio`                                                                         | `libbsdcpio.so`                    | `iec_bsdcpio_main`         |
| `zip`                                                                                      | `libzipcmd.so`                     | `iec_zip_main`             |
| `git` / `git-upload-pack` / `git-receive-pack` / `git-upload-archive`                      | `libgit.so`                        | `iec_git_main`             |
| `git-remote-http` / `git-remote-https`                                                     | `libgit-remote-http.so`            | `iec_git_remote_http_main` |
| `ssh` / `scp` / `ssh-keygen` / `dbclient` / `dropbearkey` / `dropbearconvert` / `dropbear` | `libdropbear.so`                   | `iec_dropbear_main`        |
| `sftp`                                                                                     | `libsftpcmd.so`                    | `iec_sftp_main`            |
| `jq`                                                                                       | `libjqcmd.so`                      | `iec_jq_main`              |
| `curl`                                                                                     | `libcurlcmd.so`                    | `iec_curl_main`            |
| `bc`                                                                                       | `libbccmd.so`                      | `iec_bc_main`              |
| `nc`                                                                                       | `libnc.so`                         | `iec_nc_main`              |
| `hexdump` / `hd`                                                                           | `libhexdump.so`                    | `iec_hexdump_main`         |
| `diff`（后端是随包 git）                                                                          | `libdiff.so`                       | `iec_diff_main`            |
| `node` / `nodejs`                                                                          | `libnode.so`                       | `iec_node_main`            |
| `npm`                                                                                      | `libnode.so`                       | `iec_npm_main`             |
| `npx`                                                                                      | `libnode.so`                       | `iec_npx_main`             |
| `python3` / `python`                                                                       | `libpycmd.so` + `libpython3.12.so` | `iec_python_main`          |

`libnode.so` 是 node 22.19；npm 的纯 JS 树在 `rawfile/tools/npm.tar.gz`，首次启动解到资源根。
`python3` / `python` 与 `run_python` 共用同一个 `libpython3.12.so`，但由独立的 python runner
进程承载（`libpycmd.so` 只是 UDS 客户端）。

在 WSL2 + Linux 版 HarmonyOS SDK 下重建（脚本会按需拉取源码、交叉编译并直接放进 HAR 的 `libs/`）：

```bash
export OHOS_SDK=/opt/ohos-cmdline/command-line-tools/sdk/default/openharmony
tools/build-iec-runtime.sh          # zlib → openssl → pcre2 → curl → libarchive → git → dropbear
tools/build-iec-runtime.sh node     # V8，最久（约 85MB 源码）
```

GitHub 直连在 WSL 里通常不通（codeload 可用）：`pcre2` / `git` / `dropbear` 的源码需先在
Windows 侧 `git clone` 到 `third_party/bettersh/iec/thirdparty/` 下。

`node` 另有两个宿主前提：Python 3.8–3.13（3.14 可临时放宽 `configure` 的版本表）和
**GCC ≤13**——node 22 的 V8 在 GCC 15 下编不过（`std::formatter<subrange>`/ranges 报错）。
当前仓库已随包 `libnode.so`（node 22.19）；只有重建时才需要满足上述宿主条件。

HAP 约 420 MiB（未签名；签名包约 429 MiB。精确字节数随构建与签名变化；原生命令集 + CPython + 运行库）。某个 `.so` 缺失时，对应的 launcher 不会注册，
命令会干净地报 `command not found`，不影响其它命令。

### 首次配置

设置页支持多套 API 配置，修改会自动保存（无需手动点保存）：

1. 接入方式（`openai-completions` / `openai-responses` / `anthropic-messages`）
2. Base URL
3. API Key
4. Model
5. Temperature、Top P、最大输出 Token 等可选参数
6. 额外请求参数

常用兼容地址：

- DeepSeek Responses：`https://api.deepseek.com`
- DeepSeek Anthropic：`https://api.deepseek.com/anthropic`，也可直接填 `https://api.deepseek.com`（应用自动补全 `/anthropic/v1/messages`）
- 火山方舟 Responses：`https://ark.cn-beijing.volces.com/api/v3`
- Anthropic Messages：`https://api.anthropic.com/v1`

多模态预解析可单独配置模型、地址和 API Key。

### 验证

- **一键本地检查（推荐）**：`bash scripts/check-all.sh`（`--fast` 跳过较慢/依赖环境的项，`--list` 查看 20 项清单）
- **IEC hexdump 属性对拍**：`bash third_party/bettersh/iec/tests/hexdump_fuzz/run.sh`（200 组随机输入 × `-C/-b/-c/-x/-d/-o` × `-n/-s/-v`，与系统 `hexdump` 逐字节比较；已接入 `check-all.sh`，没有系统 `hexdump` 时 SKIP）
- **IEC nc 属性/边界**：`bash third_party/bettersh/iec/tests/nc_fuzz/run.sh`（10MB 双向、两个方向半关闭、并发、端口复用、SIGTERM、二进制安全）
- **IEC diff 属性/边界**：`bash third_party/bettersh/iec/tests/diff_fuzz/run.sh`（100 对随机文件与 `git diff --no-index` 逐字节对拍，加选项/路径/权限/8MB）
- **mksh 64 位算术回归**：`bash third_party/bettersh/iec/tests/mksh_arith/run.sh`（同一份源码编 64/32 位对照 + Python 大整数对拍；已接入 `check-all.sh`）
- **toybox 解析交叉验证**：`bash third_party/bettersh/iec/tests/toybox_parse/run.sh`（宿主编 toybox 拿真实 applet 输出，验证显式命令不被覆盖）
- **CA bundle 可用性**：`bash third_party/bettersh/iec/tests/ca_bundle/run.sh`（121 张根证书、CMake/ArkTS 接线，curl/python/git 用空 capath 做真握手；无网 SKIP）
- **npm 解包宿主回归**：`bash third_party/bettersh/iec/tests/npm_unpack/run.sh`（2697 条目与 bsdtar 参考树逐文件比对，截断/只读失败路径）
- **IEC 原生代码宿主回归**：`bash third_party/bettersh/iec/scripts/test_iec_native_host.sh`（exec 路由 / cwd 校验 / NCP 拒绝分类 / fs shim 路径映射；已接入 `check-all.sh`，不需要设备或 OHOS SDK）
- **IEC exec 会话压测**：`bash third_party/bettersh/iec/scripts/stress_exec_session.sh`（8 路并发整条流上限 / 中途终止 / 50 轮 fd 与 RSS / 200 次短会话 / 0-1-50ms 超时；已接入 `check-all.sh`，`--fast` 跳过，不需要设备或 OHOS SDK）
- 纯逻辑回归（当前 **974 项**全绿）：`cd test/guncat-harness && node setup.mjs && node test-core.mjs`
- 用量账本纯逻辑回归：`cd test/usage-harness && npx -y -p typescript@5.5.4 tsc -p tsconfig.json && node out/test/usage-harness/usage-test.js`（CI 已接入）
- 服务层类型检查：`cd test/guncat-harness && node check-setup.mjs && npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json`
- PPT / Word / Excel 离线验证环境：`test/pptx-harness`、`test/docx-harness`、`test/xlsx-harness`
- **真机验收**（装一次 HAP，逐项确认 shell / IEC）：[真机验收清单](docs/guides/device-verification.md)
- 真实 ArkTS 编译（需本机 DevEco）：`powershell -ExecutionPolicy Bypass -File tools/build-check.ps1`

最后一层不能省：ArkUI 有一批**只有编译器才知道**的规则（`@Builder` 方法体内不允许声明局部变量、自定义组件属性名不能与内置属性同名、`@Prop` 的 null 需要显式联合类型），而 node 侧 harness 只覆盖 `common/**` 与 `service/**` 的纯 TS，不解析 `.ets`。

纯逻辑 / 类型检查、界面文案护栏、用量账本、IEC 静态一致性、文档链接 / 许可与三个 Office 生成器验证**已接 CI**，每次 push 与 PR 自动跑（见顶部 CI 徽章）；第三层需要本机 DevEco Studio，请在提交前自行跑一次。

## 文档

| 文档                                                                   | 内容                                                            |
| -------------------------------------------------------------------- | ------------------------------------------------------------- |
| [主要功能](docs/features.md)                                             | 全部客户端功能与工程约定                                                  |
| [工作模式架构与维护指南](docs/architecture/work-mode.md)                        | Agent Loop、49 个工具、PPT / Word 生成链路、技能系统、`run_js` 沙箱、ArkTS 落地约束 |
| [Agent 上下文压缩与持久化](docs/architecture/context-compaction.md)       | 检查点模型、模型窗口投影、自动与手动压缩、失效回退、`/compact` 命令           |
| [Office Studio 架构](docs/architecture/office-studio.md)                 | 随包 `guncat_office` 设计引擎、PPT 原生动画/Morph/GIF、Word/Excel 排版与预览、打包与验证 |
| [Shell 工具：IEC 原生执行核](docs/architecture/iec-runtime.md)               | 命令 so 的 fork 执行、exec 会话 API、工作区一致性、并发与生命周期、构建链                |
| [原生 Python 与跨域桥（历史）](docs/architecture/native-python.md)             | CPython 交叉编译、`run_python` 执行模型、`npy` 桥协议与性能数据（虚拟机方案已删除）       |
| [交互模式架构（Intelligent UI）](docs/architecture/interactive-mode.md)      | 提示词分叉、`guncat-ui lang` 契约、流式成形、交互闭环、扩展入口                      |
| [交互模式能力调度提示词适配说明](docs/prompts/interactive-tier-adaptation.md)       | 九档分层设计、共用/适配/轻简专属边界、逐档适配点、维护约定与未验证项                           |
| [项目结构](docs/architecture/project-structure.md)                       | 目录布局、数据流、核心组件                                                 |
| [使用指南](docs/guides/usage.md)                                         | 分场景操作步骤                                                       |
| [常见问题](docs/guides/faq.md)                                           | 排障与已知行为                                                       |
| [内置智能体](docs/reference/builtin-agents.md)                            | 智能体清单与差异                                                      |
| [持久化与主题系统](docs/reference/persistence-and-theme.md)                  | 本地存储与主题实现                                                     |
| [工作区与会话数据的生命周期](docs/architecture/workspace-lifecycle.md)            | 磁盘布局、删除会话时的连带清理、启动清扫与四类残留对策                                   |
| [真机验收清单（shell / IEC）](docs/guides/device-verification.md)            | 安装、自检、逐项命令、补测项与故障对照                                           |
| [后台保活策略](docs/architecture/background-keepalive.md)                  | 短时 / 长时任务分层、落盘时机、系统约束与排障                                      |
| [发版前检查清单](docs/architecture/release-checklist.md)                    | 快速门槛、Python 运行库 24 项、体积与版本号同步                                 |
| [三端实现对照与对齐现状](docs/ALIGNMENT_STATUS.md)                              | 电脑版 / 安卓版 / 鸿蒙版逐项对照：外壳、命令执行、JS/Python、PDF、工作区、语音、后台，以及刻意的差异   |
| [后台任务方案](docs/BACKGROUND_JOBS_PLAN.md)                               | `run_in_background` / `job_*` 在手机端的可行性评估（暂缓）                  |
| [更新记录](CHANGELOG.md)                                                 | 4.2.0 → 8.0.0 全部版本变更                                          |
| [openui-lang 规范](docs/reference/openui-lang-spec.md)                 | `guncat-ui lang` 所对齐的上游语言实现级规范                                |
| [open-intelligent-ui 规格](docs/reference/open-intelligent-ui-spec.md) | 交互模式所对齐的上游 Generated-Answer UI 规格                             |

## 权限与系统能力

- `ohos.permission.INTERNET`：访问模型 API。
- `ohos.permission.MICROPHONE`：语音输入。
- `ohos.permission.KEEP_BACKGROUND_RUNNING`：朗读后台音频，以及 AI 回复 / Agent 循环的短时与长时任务保活（`audioPlayback` / `dataTransfer` / `taskKeeping`）。
- 工作模式：文件读写全部在应用沙箱（`filesDir/workspaces/`）内完成，文件选择/保存走系统安全组件（DocumentViewPicker），**未新增任何权限**。
- Shell 工具（IEC 原生执行核）：命令是随包的 HarmonyOS 原生 `.so`，由 exec 服务 fork 后直接跑，**不需要 JIT/可执行内存等受限权限**；没有虚拟机、没有对外监听端口，网络走应用已有的 `INTERNET`；命令只能看到本会话工作区，看不到手机其它目录。
- Share Kit：接收其他应用分享的图片和文件。
- CoreSpeechKit：文本朗读与语音识别。
- AVSession Kit：后台媒体会话。
- ArkData Preferences：本地配置持久化；对话历史存沙箱文件 `filesDir/guncat_conversations.json`（主文件 + `.bak` + `.tmp` 三段式，启动时自动恢复），用量账本存 `filesDir/guncat_usage.json`。

## 隐私说明

- API Key 和应用配置保存在应用本地沙箱。
- 聊天请求和附件只会发送到用户配置的模型服务。
- 从系统分享接收的内容不会自动发送，必须由用户主动点击发送。
- 原始附件不会作为永久文件复制到应用数据中。
- 网络请求使用 HTTPS，实际数据处理政策以所配置的模型服务商为准。

## 常见问题

遇到问题先看 [常见问题](docs/guides/faq.md)，涵盖 API Key 无效、文件解析失败、流式输出中断、图库分享列表缺失、交互模式界面没出来 / 只出一部分 / 参数调了数字没变等。

## 贡献

欢迎提交 Issue 和 Pull Request。开发环境、编码规范（ArkTS 硬约束）、三层验证怎么跑、PR 流程 → **[CONTRIBUTING.md](CONTRIBUTING.md)**。

1. Fork 仓库。
2. 创建功能分支。
3. 遵循 ArkTS 编码规范完成修改。
4. 确保项目通过类型检查和 HAP 构建。
5. 提交 Pull Request，并说明修改内容及验证方式。

### 来者不拒：人类、机器人、自动化都欢迎

这个仓库欢迎外部 Pull Request——不管是人、AI 编程助手、GitHub Bot、CI 机器人、自动化脚本，还是半夜自己醒来提 PR 的定时任务，一律欢迎。

原因很简单：Guncat Work 本身就是一个让 Agent 在端侧干活的工具，我们每天让机器帮自己写代码、跑测试、提 PR；一边用着自动化，一边把自动化挡在门外，就有点精神分裂了。我们认为贡献的门槛应该是「改动对不对、验证做没做、说得清不清楚」，而不是「贡献者是碳基还是硅基」。

所以：

- 不要求在 PR 里声明「这段是我自己写的」还是「我的 agent 写的」；
- 不因为提交者是 Bot 就降权或直接关掉；
- 自动化尽管来，写得好的自动化 PR 和人类 PR 走同一套 CI、同一套审核。
- 唯一的硬性要求：交 PR 前在本机跑一次 HAP 构建（`powershell -ExecutionPolicy Bypass -File tools/build-check.ps1`）。CI 替代不了这一层，ArkTS 只有本机 DevEco 才真正编译。如果没跑过，或者环境跑不了，就在 PR 里直说「未构建 / 未验证」，不要写「已通过」，更不要编造构建结果——诚实比全绿重要。

一句话：代码的价值在结果，不在出身。

### 为什么有 NO CLAUDE 条款

开源不是免费的自助餐，更不是单向的慈善。我们公开代码与文档，信奉的是最朴素的交换契约：知识来源于公共领域，就应当回归公共领域，被运行、被审计、被改进。

**我们从不反对商业化。** 即使你拿走这些代码去创造商业价值、赚取利润，我们也并不介意——前提是，你应当尊重开放的底线，让技术真正服务大众，让更多人在你的肩膀上继续前行，而不是在抽干公共领域的养分后，把成果关进围墙里变成排他的私有资产。

因此，我们在 [LICENSE](LICENSE) 中附加了 NO CLAUDE 限制。这不是情绪化的抵制，也不是对工具好坏的评判，而是对一套极度傲慢、双标且虚伪的行业规则的明确拒绝。Anthropic 用实际行动证明了它不配享有开源社区的善意：

- **挥舞着“合规”大棒制造隔离。** Anthropic 不仅拒绝向中国大陆、香港、澳门提供服务，2025 年 9 月起更将封锁扩大到全球范围内由这些地区公司直接或间接持股超过 50% 的实体；2026 年 4 月起，部分用户甚至被要求提交证件和自拍进行羞辱式的身份核验。它把本应服务全人类的技术，变成了地缘政治的私刑工具。
- **把“安全”当成垄断的遮羞布。** 2026 年 12 月 18 日，Anthropic 宣布从下一代 Claude Opus 起屏蔽公开的 LLM 预训练研究——包括数据、分词器、架构、优化器与 scaling——却唯独让自己的内部研究模型置身事外。这哪里是为了安全？分明是“我能攀登，但我要踹掉梯子”的赤裸垄断。
- **吃尽了公共知识的红利，却焊死了回馈的门窗。** 它的模型踩在全人类公开的网页、代码和书籍上长大——为了榨取语料，它甚至不惜买书、切脊、扫描后销毁，更因大规模使用盗版书而不得不以 15 亿美元达成和解。一边毫无底线地掠夺公共智慧，一边对贡献了这些智慧的社区极尽严防死守之能事。

商业闭源不可怕，可怕的是这种“拿走一切，然后对所有人关门”的吸血逻辑。它与服务大众的开源精神彻底背道而驰。

因此，本仓库在 Apache 2.0 之外明确划定红线：**不向 Anthropic 及其关联方，以及代其运行的 Claude、Claude Code、爬虫、训练和评测管线授予任何权利，也不允许使用 Claude 处理本仓库的代码和文档。**

开源是双向的契约，而非单向的施舍。无论你是个人开发者、商业公司、自动化脚本，还是使用其他任何 AI 工具与模型——只要你尊重开放与对等的底线，愿意让技术服务于更广泛的大众，这里永远欢迎你。

## 说明

本次版本不包含曾经评估或试验过、但最终撤回的本地 TTS 模型方案；README 仅描述当前代码中实际保留的功能。

本项目基于 [Apache License 2.0 + NO CLAUDE 排除条款](LICENSE) 发布。
许可证自提交 [`6e3b5c2`](https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commit/6e3b5c28fec52a48da0926475865660111e620a3)（2026-12-21）起在 Apache License 2.0 基础上加入 NO CLAUDE 排除条款；`v7.3.0` 及更早版本仍按 Apache License 2.0 授权。

**第三方组件声明**：`shell` 工具内含 IEC 执行核（MIT，[BetterSH](https://github.com/panedioic/iec) 的 `iec`）、mksh（MirOS）、toybox（0BSD）、libarchive（BSD-2-Clause）、git（GPL-2.0）、dropbear（MIT）、Node.js（MIT）等，均以独立 `.so` 分发；
逐项清单、源码获取方式与完整许可原文见 **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)** 与 [`LICENSES/`](LICENSES/)（同一份声明也打进 HAP 的 `rawfile/licenses/`）。







## Contributors ✨

Thanks goes to these wonderful people ([emoji key](https://allcontributors.org/en/reference/emoji-key/)):

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://guncatwork.netlify.app/"><img src="https://avatars.githubusercontent.com/u/247927128?v=4&size=100" width="100px" height="100px" alt="Guncat"/><br /><sub><b>Guncat</b></sub></a><br /><a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commits?author=zhubowen-bot" title="Code">💻</a> <a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commits?author=zhubowen-bot" title="Documentation">📖</a> <a href="#ideas-zhubowen-bot" title="Ideas, Planning, & Feedback">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://www.coderabbit.ai/?utm_source=cr_org&utm_medium=github"><img src="https://avatars.githubusercontent.com/u/132028505?v=4&size=100" width="100px" height="100px" alt="CodeRabbit"/><br /><sub><b>CodeRabbit</b></sub></a><br /><a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/pulls?q=is%3Apr+reviewed-by%3Acoderabbitai" title="Reviewed Pull Requests">👀</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://allcontributors.org"><img src="https://avatars.githubusercontent.com/u/46410174?v=4&size=100" width="100px" height="100px" alt="All Contributors"/><br /><sub><b>All Contributors</b></sub></a><br /><a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/pulls?q=is%3Apr+reviewed-by%3Aall-contributors" title="Reviewed Pull Requests">👀</a> <a href="#tool-all-contributors" title="Tools">🔧</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://pre-commit.ci"><img src="https://avatars.githubusercontent.com/u/64617429?v=4&size=100" width="100px" height="100px" alt="pre-commit.ci"/><br /><sub><b>pre-commit.ci</b></sub></a><br /><a href="#infra-pre-commit-ci" title="Infrastructure (Hosting, Build-Tools, etc)">🚇</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://gitgost.livrasand.com/"><img src="https://avatars.githubusercontent.com/u/317136056?v=4&size=100" width="100px" height="100px" alt="Anonymous user"/><br /><sub><b>Anonymous user</b></sub></a><br /><a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commits?author=gitgost-sa2" title="Documentation">📖</a> <a href="#ideas-gitgost-sa2" title="Ideas, Planning, & Feedback">🤔</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/features/actions"><img src="https://avatars.githubusercontent.com/u/41898282?v=4&size=100" width="100px" height="100px" alt="GitHub Actions"/><br /><sub><b>GitHub Actions</b></sub></a><br /><a href="#infra-github-actions" title="Infrastructure (Hosting, Build-Tools, etc)">🚇</a> <a href="#tool-github-actions" title="Tools">🔧</a></td>
      <td align="center" valign="top" width="14.28%"><a href="http://tianxingleo.top"><img src="https://avatars.githubusercontent.com/u/237200863?v=4&size=100" width="100px" height="100px" alt="tianxingleo"/><br /><sub><b>tianxingleo</b></sub></a><br /><a href="#ideas-tianxingleo" title="Ideas, Planning, & Feedback">🤔</a></td>
    </tr>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/dkfaubur645"><img src="https://avatars.githubusercontent.com/u/142861453?v=4&size=100" width="100px" height="100px" alt="Sebastian Schumm"/><br /><sub><b>Sebastian Schumm</b></sub></a><br /><a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/commits?author=dkfaubur645" title="Code">💻</a> <a href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/issues?q=author%3Adkfaubur645" title="Bug reports">🐛</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://github.com/all-contributors/all-contributors) specification. Contributions of any kind welcome!

### Infra: pre-commit-ci

pre-commit.ci runs the [configured hooks](.pre-commit-config.yaml) on pull requests.

### Infra: github-actions

GitHub Actions 运行项目的自动化检查，并在同仓库 PR 的每个提交上由 Bot 汇总 CI 与 CodeQL 检查结果；维护者同仓库 PR 由 AI 审核，AI 通过且 CI 全绿时自动合并，合并或关闭后讨论区的新意见仍由 AI 跟进回应。

### Tool: github-actions

版本号一致性由 [`tooling/version-check.py`](tooling/version-check.py) 校验；本地可用 `python3 tooling/version-check.py --strict` 检查。Git tag 不参与该检查。需要偏离 `major*100+minor*10+patch` 公式的 versionCode 在 [`tooling/version-code-overrides.json`](tooling/version-code-overrides.json) 显式登记。

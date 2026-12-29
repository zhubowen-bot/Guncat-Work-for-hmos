# 参与贡献

感谢你有兴趣参与。Guncat Work 是一个**端侧优先**的 HarmonyOS AI 客户端：模块化 Agent Loop 内核、三协议流式对话、48 个内置工具、32 个技能，以及在设备本地直出 PPT / Word / Excel 的生成器。

这个仓库对"改动是否可靠"的要求比较高——它做的事情（Agent 循环、文档生成、界面渲染）出错时很难靠肉眼发现，所以下面这套验证流程不是形式主义，**每一层都在拦真实发生过的事故**。

欢迎提交 Issue 和 Pull Request——人、AI 编程助手、GitHub Bot、CI 机器人、自动化脚本、定时任务都欢迎。不要求在 PR 里声明自己是人还是 agent，不因提交者是 Bot 就降权或直接关掉；看的是改动对不对、验证做没做、说得清不清楚。写得好的自动化 PR 和人类 PR 走同一套 CI、同一套审核。

唯一的硬性要求：交 PR 前在本机跑一次 HAP 构建（`pwsh -File tools/build-check.ps1`）；如果没跑过或环境跑不了，就在 PR 里直说「未构建 / 未验证」，不要写「已通过」，更不要编造构建结果——诚实比全绿重要。改动范围不同，审核对 HAP 构建证明的强制程度见下方「自动化 AI 审核与合并」中的本地 HAP 构建规则。

本项目采用 [Apache 2.0 + NO CLAUDE 排除条款](LICENSE)：不授权 Anthropic 及其关联方使用本仓库，也不允许用 Claude 处理本仓库的代码和文档；完整缘由见 [README · 为什么有 NO CLAUDE 条款](README.md#为什么有-no-claude-条款)。其他 AI 工具与模型不受此限，欢迎使用。

---

## 环境要求

- **DevEco Studio 26.0.0** 或兼容版本
- **HarmonyOS SDK API 26**（26.0.0），应用最低运行 API 24（6.1.1）
- **HarmonyOS 手机真机**（模拟器上 Preview Kit / Share Kit / CoreSpeechKit 等行为不一致）
- **Node.js ≥ 22.6**（harness 依赖原生 TypeScript strip；CI 用 Node 24）
- **Python 3.11+**，跑 Office 生成器验证时需 `python-docx`、`openpyxl`、`python-pptx`、`Pillow`

---

## 三层验证：为什么一层都不能省

### 第 1 层 · 纯逻辑单测（改 `common/` 必跑）

```bash
cd test/guncat-harness
node setup.mjs        # 把 entry/src/main/ets 下的纯逻辑模块移植为 Node 可运行的 .ts
node test-core.mjs    # 当前 978 项
```

覆盖 `PathMatcher` / `DiffUtil` / `EditCore` / `FileSearchCore` / `ToolRegistry` / `PromptBuilder` / `LoopDecisions` / `SSEProtocolAdapter` / `GuncatUiLang` 等纯逻辑，以及**大量提示词断言**；shell 工具结果正文拼装（`ShellResultFormat`：状态行/超时/信号/dropped/二进制/截断）也在这一层逐字回归。

### 第 2 层 · 服务层类型检查

```bash
cd test/guncat-harness
node check-setup.mjs                                              # 移植 + @kit.* 桩 → check/
npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json
```

### 第 2 层补充 · 源码级护栏（改 `views/` 下界面代码时看这条）

```bash
node test/guncat-harness/check-ui-copy.mjs
```

有些界面纪律**编译得过、单测也测不到**，漏了只表现为"真机上某块字没反应"。这类纪律用源码扫描守住：

- **`check-ui-copy.mjs`**：交互界面（`GuncatUiView.ets`）里每个**内容型** `Text` 都必须挂 `.copyOption(CopyOptions.LocalDevice)`（长按弹出文本选择菜单，可选中复制/全选），否则报错。**交互控件标签**（按钮 / 选项卡 / 单选多选药丸 / 下拉项 / 标签选项 / 折叠触发器 / 追问胶囊 / 行内动作 / 序号圆点）**必须豁免**——它们的整块区域就是点击热区，挂上选择能力会跟自己的点击事件抢手势——豁免的写法是行尾 `// copy-off: 原因`（原因不能为空）。新增组件时漏挂 `copyOption`，这条会立刻变红。

### 一键检查（本地 / CI 复用）

上面各层分散成多条命令，提交前建议直接跑一键入口：

```bash
bash scripts/check-all.sh          # 全量
bash scripts/check-all.sh --fast   # 跳过 soname / py_runner / IEC 命令集 / hexdump 属性对拍 / IEC exec 压测
bash scripts/check-all.sh --list   # 只看检查项清单
```

按顺序执行 20 项：纯逻辑单测（978 项）、服务层 `tsc`、界面文案可复制护栏、
Markdown 链接与审核注入护栏、应用内更新日志同步、随包许可、版本号一致性、共享库 soname、`py_runner` 宿主协议、
IEC 命令集宿主测试、IEC hexdump 属性对拍（200 组随机输入）、IEC nc 属性/边界、
IEC diff 属性/边界对拍、mksh 64 位算术回归、toybox applet 解析交叉验证、
IEC 原生代码宿主回归、IEC exec 会话压测、存在时才跑的 `tools/check-iec-libs.py`、
CA bundle 可用性（curl/python/git 真握手），以及 npm 解包宿主回归。

- 版本号一致性对应 `tooling/version-check.py`：以 `AppScope/app.json5` 的 `versionName` 为基准，
  核对 `Constants.APP_VERSION`、README 中英文的徽章 / 当前版本行 / 更新记录范围、玩转应用
  `hero-sub` 与维护指南「本次修订」、真机验证文档的「应用版本」、`CHANGELOG.md` 顶部小节，
  并校验 `versionCode`（默认公式，偏离时以 `tooling/version-code-overrides.json` 的显式覆盖为准）。
  Git tag 不参与版本号一致性校验。

- IEC 原生代码宿主回归对应
  `third_party/bettersh/iec/scripts/test_iec_native_host.sh`：在宿主编出
  `iec_server`，直接钉住 `ResolveKind` 的路由分类、cwd 无搜索权限必须拒绝、
  NCP 平台级拒绝分类，以及 fs shim 的绝对路径映射；不需要设备或 OHOS SDK。

- 单项失败不会中断后续项；每项打印 `==> 名称` 与耗时，末尾给出
  `SUMMARY: PASS=n FAIL=n SKIP=n`，有 FAIL 时整体非零退出。
- `--fast` 跳过的项计入 `SKIP`（不是失败）。
- 缺 Node / Python / 编译器、找不到 DevEco SDK 等环境依赖时会明确打印
  `跳过: 原因` 并继续，不会因缺依赖崩掉。
- soname 检查默认自动探测 DevEco / OHOS SDK 的 `native/llvm/bin`；也可手动指定
  `GUNCAT_LLVM_BIN=/path/to/native/llvm/bin`。WSL 里若只装了 Windows 版 DevEco，
  脚本会改用 GNU readelf 读取 ELF（Windows 的 `llvm-readelf.exe` 读不了 `/mnt` 路径）。

> **用量账本回归不在 `check-all.sh` 里**（它有独立的 CI job）。改 `entry/src/main/ets/common/Usage*`、
> `service/UsageMeter.ts` 或 `service/UsageSettingsStore.ts` 时单独跑：
>
> ```bash
> cd test/usage-harness
> npx -y -p typescript@5.5.4 tsc -p tsconfig.json
> node out/test/usage-harness/usage-test.js
> ```
>
> 覆盖北京时间归日、DeepSeek 峰谷与节假日、三协议 usage 归一化、OpenCode 字段、按日聚合 / 400 天裁剪 / CSV。

> 一键入口只覆盖宿主侧检查；第 3 层真实 ArkTS 编译仍需本机 DevEco，见下节。

### 第 3 层 · 真实 ArkTS 编译（**只有编译器才知道的规则**）

```bash
pwsh -File tools/build-check.ps1      # 调用 DevEco 自带的 hvigor，需本机装 DevEco Studio
```

前两层**测不出**这一层才能拦的东西：

- `@Builder` 方法体内不允许声明局部变量（只能写 UI 组件语法）
- 自定义组件的属性名不能与内置属性同名（`size` / `scale`）
- `@Prop` 的 null 需要显式联合类型

harness 只覆盖 `common/**` 与 `service/**` 的纯 TS，**不解析 `.ets`**。历史上这一层一次就拦下过 8 个编译错误。

> CI 能覆盖第 1、2 层和下面的 Office 验证；**第 3 层必须本地跑**——GitHub 托管 runner 上装不了 DevEco Studio + SDK + 签名。

如果本机没有 DevEco 环境、没跑成这一层，不要沉默也不要编：在 PR 里如实写「未构建 / 未验证」，让审核者和维护者知道缺口。诚实的「没跑」远好过伪造的「全绿」。

### Office 生成器离线验证（改 `entry/src/main/ets/export/` 下任何文件必跑）

三个生成器各自带一个在 PC 上运行的验证环境，不依赖 DevEco 与真机：

```bash
# Word
cd test/docx-harness && node setup.mjs && node test-build.mjs && \
  python validate.py gen/out_all.docx && python deep-check.py

# Excel
cd test/xlsx-harness && node setup.mjs && node test-build.mjs && \
  python validate.py gen/out_all.xlsx && python deep-check.py

# PowerPoint（生成器最复杂，步骤最多）
cd test/pptx-harness && python makepng.py > png.b64 && node setup.mjs && \
  node test-build.mjs && node test-transform.mjs && node test-csv-glob.mjs && \
  node test-svg.mjs && \
  python validate.py gen/out_all.pptx gen/out_dark.pptx gen/out_outline.pptx gen/out_edit.pptx && \
  python deep-check.py
```

`validate.py` 查 zip / XML 结构 / 关系一致 / content-types，并用 `python-docx` / `openpyxl` / `python-pptx` 真实打开；`deep-check.py` 进一步读图表数据与内嵌的 JSON 中间层，验证**往返一致**。

> 跑完 harness 后，`test/*/gen/` 与 `test/*/check/` 下的生成物会被重写。提交前请回退无关改动：
> `git checkout -- test/`，并删掉多出来的 `gen/out_*.pptx`。

---

## 编码规范

### 一、ArkTS 硬约束（违反即编译不过）

ArkTS 不是 TypeScript 的超集，它砍掉了大量动态特性。**最容易踩的**：

| 不支持 | 改用 |
| --- | --- |
| `any` / `unknown` | 显式指定类型 |
| `var` | `let` |
| 解构赋值、解构变量声明、解构参数 | 临时变量；参数逐个手动命名 |
| 对象字面量直接用作类型声明 | 显式声明 `class` / `interface` |
| 用对象字面量初始化 `any` / `Object` / `object`、带方法的类、带参构造的类、含 `readonly` 字段的类 | 让字面量对应到明确声明的类或接口 |
| 索引签名、`obj["field"]` 动态访问 | 在类里声明字段，用 `obj.field`；数组用下标 |
| 函数表达式、嵌套函数 | 箭头函数（lambda） |
| `Function.apply` / `call` / `bind` | 传统 OOP 的 `this` 语义 |
| 独立函数与静态方法中使用 `this` | `this` 只能出现在实例方法 |
| 全局作用域 / `globalThis` | 显式模块导出与导入 |
| `for...in` 遍历对象 | 数组用普通 `for`；对象布局编译期已知 |
| 生成器函数 | `async` / `await` |
| 构造函数中声明类字段 | 在类声明体内声明 |
| `as const`、条件类型别名、`infer`、交叉类型、映射类型 | 显式类型、继承、常规类 |
| `is` 运算符 | `instanceof`（必要时先 `as` 转换） |
| `typeof` 用于类型标注 | 显式类型声明 |
| `catch` 子句的类型标注 | 省略标注 |
| `#private` | `private` |
| TS 工具类型 | 仅 `Partial` / `Required` / `Readonly` / `Record` 可用 |
| `export =`、`require`、导入断言、UMD、模块名通配符 | 常规 `import` / `export` |
| `Symbol()`（`Symbol.iterator` 除外） | 避免使用 |

另外两条容易忽略的：

- **所有 `import` 必须写在文件最前面**，不能夹在其它语句之间。
- **展开运算符**只允许把数组（或派生自数组的类）展开到 rest 参数或数组字面量中，其余场景手动解包。

> 完整清单（约 70 条，含每条的理由与替代写法）见 [`docs/harmonyos-default.md`](docs/harmonyos-default.md)。

### 二、HarmonyOS API 与资源

- 优先使用官方 API / UI 组件 / 动画；**任何不确定的语法和 API 都不要猜**，先查华为开发者官方文档。
- 调用前确认 API Level 与设备支持情况、是否需要在文件头 `import`、是否需要在 `module.json5` 中配权限。
- UI 展示引用的常量应定义在 `resources` 里并用 `$r` 引用，不要直接写字面值。
- **新增颜色等资源要同时考虑深色主题**（深色下"看不见按钮"是这个项目踩过的坑）。
- 新增国际化字符串时，每种语言都要补上，避免遗漏。

### 三、ArkUI 的隐性规则

- **不要**在 `@Builder` 方法体内声明局部变量。
- 自定义组件的属性名不能与内置属性同名（`size`、`scale` 等）。
- `@Prop` 的 null 需要显式联合类型。
- 动画优先用声明式 UI + `@State` 驱动；复杂子组件的动画加 `renderGroup(true)`；**动画过程中不要频繁改** `width` / `height` / `padding` / `margin`。
- `ForEach` 的键值不变时 ArkUI 会直接复用子组件、**连 item builder 都不执行**——需要重建时必须把变化编进 key 里。

### 四、本项目的红线

- **提示词边界有断言守着。** 交互模式与工作模式共用同一套循环和工具，但**行为纪律相反**。把工作模式的段落（`# 工作流程` / `四步法` / `交付前自检清单` / `# 输出丰富性原则`）拼回交互模式，`test-core.mjs` 会立刻变红——这是有意设计的守门员，不要为了让某个 case 过关而放宽它。
- **改了 `common/**` 的纯逻辑，要同步补/改 `test/guncat-harness` 的断言。** 这个仓库的习惯是"修一处缺陷，加一组断言"。
- **交互界面里的内容文字必须可长按自由复制。** `GuncatUiView.ets` 里每个展示内容的 `Text` 都要挂 `.copyOption(CopyOptions.LocalDevice)`；只有"整块区域就是点击热区"的控件标签才豁免，且要写清 `// copy-off: 原因`。由 `check-ui-copy.mjs` 守着（见上文「第 2 层补充」）。
- **界面里的数字必须来自真实数据**（文件 / 工具结果 / 用户输入），不要在提示词或代码里编造。
- 运行时只使用应用沙箱（`filesDir/workspaces/`）与系统安全组件；**不要新增存储权限**。
- 改动原生层（`entry/src/main/cpp`）**必须实机构建**，Node 侧只能做类型级检查（原生模块在 Node 侧是桩）。

---

## 改哪块看哪份文档

| 你要改的东西 | 先读 |
| --- | --- |
| Agent Loop、工具系统、技能、`run_js`、图谱生成链路 | [工作模式架构与维护指南](docs/architecture/work-mode.md) |
| 交互模式、`guncat-ui lang` 语言契约、界面渲染 | [交互模式架构](docs/architecture/interactive-mode.md) |
| 目录布局、数据流、核心组件 | [项目结构](docs/architecture/project-structure.md) |
| 客户端功能全貌 | [主要功能](docs/features.md) |
| 设置页 / 用量与成本 / 工具目录 | [主要功能 · 设置与用量](docs/features.md#设置与用量72) |
| 后台保活、短时 / 长时任务 | [后台保活策略](docs/architecture/background-keepalive.md) |
| shell / IEC 真机验收 | [真机验收清单](docs/guides/device-verification.md) |
| 发版、体积、Python 运行库门槛 | [发版前检查清单](docs/architecture/release-checklist.md) |
| 版本变更史 | [更新记录](CHANGELOG.md) |
| 待办与规划 | [`docs/BACKLOG.md`](docs/BACKLOG.md) |
| Agent Loop 逐轮改动记录 | [`docs/ITERATION_LOG.md`](docs/ITERATION_LOG.md) |
| AI 代理协作约定 | [`AGENTS.md`](AGENTS.md)、[按场景协作规则](docs/agent-workflows/task-lifecycle.md) |
| 给 AI 的任务请求模板 | [`docs/templates/task-request.md`](docs/templates/task-request.md) |

---

## 提交与 PR 流程

1. Fork 仓库，从 `main` 创建功能分支。开工前先查重：`python3 tooling/pr-overlap.py --repo zhubowen-bot/Guncat-Work-for-hmos --query "<问题关键词>" --path <预计改动的文件>` 会搜索上游仓库的开放 PR 与 issue（加 `--all-open` 列出全部开放项），发现相同或相似的修复时先在已有 PR 里协作，不要重复开分支。同步与 rebase 以指向原仓库的 `upstream` 远端为准（如 `git fetch upstream --prune && git merge --ff-only upstream/main`、`git rebase upstream/main`）。
2. 使用 AI 代理时先读 [`AGENTS.md`](AGENTS.md)，任务描述可以直接套用[任务请求模板](docs/templates/task-request.md)。
3. 完成修改，跑通上面对应的验证层（PR 模板里有勾选项，**别勾没跑过的**）。改到应用底层代码时，按下方本地 HAP 构建规则在 PR 描述或提交信息里注明本机运行 `pwsh -File tools/build-check.ps1` 的结果；没跑过或环境跑不了就直说「未构建 / 未验证」，不要写「已通过」，更不能编造构建结果。
4. 提交，遵循下面的提交信息约定。
5. 发起 Pull Request，说明**改了什么、为什么、怎么验证的**；有 UI 改动请附前后截图。
6. 维护者明确要求“审批 PR #n 并合并”时，AI 代理按 [GitHub 提交与 PR · 手动 PR 审批模式](docs/agent-workflows/github-pr.md#手动-pr-审批模式)执行：每轮由全新的子代理独立审核，修复后换新子代理复审，直到子代理批准后直接合并，不再等待或处理云端 Bot 意见。

### 自动化 AI 审核与合并

维护者（`OWNER` / `MEMBER` / `COLLABORATOR`）从本仓库分支发起的 PR，在 CI 完成后会自动进入
AI 终审流程（[`.github/workflows/ai-review.yml`](.github/workflows/ai-review.yml)，审核逻辑在
[`tooling/ai-review.py`](tooling/ai-review.py)）：

- **审核**：AI 通过 GitHub API 读取 PR 元数据、diff、开放 issue 与完整讨论区（所有人类与
  机器人的评论 / 评审 / 行内评审，包括自己之前的审核发言，不按来源过滤），不检出、不执行
  PR 代码。模型固定为 DeepSeek `deepseek-flash`（思考强度 `low`），API Key 存放在仓库
  Secret `DEEPSEEK_API_KEY`。AI 同时是讨论参与者：人类（不论是否仓库成员 / 协作者）提出的
  要求、命令、解释与问题会在总结评论的「讨论回应」里逐点回应，并体现在结论中。
- **不通过**：有阻塞问题时，AI 在对应 diff 行留下**未解决的评审意见（unresolved review
  comment）**，并发布一条总结评论，本次不合并。若阻塞只涉及白名单内的维护类文件
  （`docs/**` 中除 `docs/agent-workflows/**` 外的文档、`test/**` 下的 `.md` / `.txt` 文档与
  根目录产品文档，与应用底层代码无关），
  AI 会优先直接在当前 PR 分支提交修复并触发新一轮 CI 与审核，而不是让你手动改；较大的、
  与当前 PR 无关的维护问题会另开 issue 与修复 PR 走独立审核合并流程。应用底层代码、随包
  资源，以及 `.github/**`、`tooling/**`、`tools/**`、`scripts/**`、`AGENTS.md`、
  `CONTRIBUTING.md`、`docs/agent-workflows/**`、`test/**` 下会被 CI 直接执行的测试脚本 /
  harness、锁文件与生成物等
  可执行 / CI 信任边界文件绝不自动修改，这类问题仍需你（或本地编码代理）人工修改，底层代码
  还要在本地完成 HAP 构建后重新推送。
- **通过并合并**：AI 无阻塞意见且 CI 工作流结论为 `success` 时，脚本直接调用 GitHub 合并接口以
  `merge` 方式合并 PR 并删除 head 分支，不使用 GitHub 原生 auto-merge，也不要求人工批准。
  AI 是最终判定标准；合并前提是审核通过、所有阻塞问题已由 AI 复核确认解决（不要求 GitHub
  未解决 review thread 清零）且 CI 成功。不等待任何机器人，也不会因为它们仍在审核而拒绝合并。
- **讨论参与与插话**：除下面说明的 CodeRabbit 已关闭 PR 审核失败模板及合并后纯进行中占位
  模板外，任何人类（不论是否仓库成员 / 协作者）与任何机器人（Copilot、CodeRabbit、未知
  机器人等）的评论、评审、行内评审与评论编辑都会触发新一轮 AI 审核；AI 审核自身
  （`github-actions[bot]`）的新评论为防自循环被跳过。预检会过滤 `coderabbitai[bot]` 在 PR
  关闭后生成的审核失败模板评论（需同时匹配 failure 起止标记、`failure_reason` 标记与
  `The pull request is closed.` 原因）。合并或关闭后进入跟进路径时，还会过滤完整结束的
  `review in progress` 占位模板；普通 PR 上的占位仍会触发，后续编辑成真实评审或其他正文后
  仍可触发，其他失败原因也不受影响。运行期间同一条评论被编辑成上述被忽略模板时同样不作为
  插话。机器人（Copilot、CodeRabbit 等）的意见只作参考，AI 会逐条核实但不等它们完成；
  CodeQL、CI Report 等自动化评估结果的权重更低，AI 必须结合代码独立核实，不会仅凭工具告警
  阻塞。审核期间讨论区出现新发言时，脚本会在模型调用结束后的安全边界把新发言作为
  `<interrupt>` 插话插入多轮上下文
  （最多 3 轮）重新评估；如果讨论持续更新超过上限，本轮不合并，等待后续事件触发的审核继续。
  每轮总结会记录已覆盖的讨论条目，排队中的重复触发若已被同提交总结覆盖会直接跳过，不会对
  同一条发言分两次回复；工作流并发组使用 `cancel-in-progress: false` + `queue: max`，运行中
  的任务不会被取消，单个并发组最多保留 100 个等待运行；超过上限时新运行仍会被取消且不会
  自动补跑，后续事件若成功启动，AI 审核仍按覆盖标记去重，CI Report 仍按同提交 SHA 标记复用
  并更新已有评论。
- **合并后继续跟进**：PR 合并或关闭后，讨论区的新评论 / 评审（人类或其他机器人，以及上述
  CodeRabbit 已关闭 PR 失败模板与纯进行中占位模板除外）不会被跳过，AI 会进入「合并后跟进」
  模式：不等待 CI、不再合并，像参与者一样回答原因与问题；
  已合并 PR 确实解决的开放 issue 会复核后关闭并注明依据，需要跟踪的后续事项会创建为
  `[AI 跟进]` issue，独立维护类问题可走 `new_pr` 自动修复（新建 issue 与修复 PR 独立审核）。
  模型异常或执行跟进动作前会复查 PR 状态与 head，PR 被重新打开或 head 变化时本轮结果作废、
  不写评论；创建 / 关闭 issue 等动作完成后、发布最终回复前还会再次复查，期间状态或 head
  变化则不再发布本轮总结评论。issue 创建 / 关闭失败会写入总结评论，关闭 issue 先关闭成功
  再写说明评论。合并后跟进评论同样带「手动重新审核」复选框。
- **模型偶发异常会重试**：DeepSeek 返回空内容、缺少 `choices`、超时、限流或输出不是合法审核
  JSON 时会自动重试（必要时关闭思考模式），不会把偶发空内容直接当成审核不通过。
- **手动重审**：每条 AI 审核总结评论顶部都有「手动重新审核」复选框，勾选即可触发新一轮审核；
  也可以在 Actions 页面手动运行 `ai-review.yml` 并填写 PR 编号（`head_sha` 留空自动取当前
  head），或重跑该 PR 的 CI 运行。
- **建议转 issue**：非阻塞 `suggestion` 会由 AI 自动新建 GitHub issue 跟踪（相同指纹不重复）；
  审核时也会读取开放 issue，PR 合并后自动关闭被本次 PR 解决的 issue；合并后跟进中确认解决
  的 issue 同样会关闭，新的后续事项以 `[AI 跟进]` 前缀创建 issue（PR 仅关闭未合并时不自动
  关闭 issue）。创建或关闭失败会写进总结评论；关闭 issue 先 PATCH 关闭成功后再写说明评论。
  自动修复成功的同 PR 轮次不会重复建建议 issue，由新一轮审核重新给出结论。
- **CI 与 CodeQL 汇报**：CI Report Bot 在同仓库 PR 下为每个提交维护一条汇总评论，包含 CI
  检查明细与 CodeQL 扫描结果（按语言结果数、开放告警的规则 / 严重级别 / 位置与链接）；CI
  完成时若 CodeQL 仍在运行会短暂等待（可用仓库变量 `CODEQL_WAIT_TIMEOUT_SECONDS` /
  `CODEQL_POLL_INTERVAL_SECONDS` 调整），CodeQL 单独完成时更新同一条评论；PR 分析同时兼容
  head 与 merge ref 以及 head / merge commit SHA，CodeQL-only 评论重跑成功会刷新标题与
  运行链接，进行中、失败或运行记录 / 状态 / 结论不完整时只展示部分结果而不报完成，非完成
  状态下结果为 0 也不会写成「未发现告警」，开放告警分页读取并在截断时提示，查找评论失败或
  超页时不会误建重复评论，等待后及更新前会复查 PR head，head 变化时跳过过期汇报、重试后
  仍无法确认 head 时失败退出且不发布；非 PR / fork 运行不等待或查询 CodeQL，只写 step
  summary。
- **本地 HAP 构建**：云端 runner 没有 DevEco Studio / HarmonyOS SDK。只有改到应用底层代码
  （ArkTS 实质逻辑、原生层、随包库、Python 运行库、构建配置等）时，AI 才要求本地 HAP 构建
  证明：在 PR 描述或提交信息里注明已运行 `pwsh -File tools/build-check.ps1` 且
  `BUILD SUCCESSFUL`（或在 PR 勾选模板里的「真实 ArkTS 编译」、加 `hap-built` 标签）。纯文档、
  工作流、测试、脚本、图片 / 图标、颜色 / 样式 / 文案等非应用底层改动，AI 不会要求 HAP 构建。
- **范围**：目标为默认分支的开放、非草稿 fork PR 在 GitHub CI 跑完后自动获得只读 AI 审核，
  不需要额外加标签。若 GitHub 要求批准贡献者的 CI，沿用该批准。结果发回原 PR，不自动修复或合并。
  对审核脚本或工作流的改动合入 `main` 后才生效。

安全边界、HAP 构建证明规则、触发重试与本地验证方式详见
[AI 审核与自动合并](docs/architecture/ai-review.md)。

### 提交信息约定

仓库使用 Conventional Commits，描述用中文：

```
feat(interactive): 界面块被输出上限截断时自动续写
fix(mode): 换挡时深色滑块不再先闪在旧档位 —— 点击即落选中态 + 去掉过渡动画
docs: 拆分 README 为门面 + docs/ 深水区
chore(harness): 同步 ported Constants
```

- 类型：`feat` / `fix` / `docs` / `style` / `refactor` / `chore` / `test`
- `scope` 用模块名（`interactive` / `mode` / `sidebar` / `harness` / `export` 等）
- 描述写清**行为变化**，真机缺陷建议带上根因，例如上面那条 `fix(mode)`。

---

## 行为准则

- 讨论对事不对人；技术分歧用证据（日志、截图、最小复现）说话。
- 提 Issue 前先看一眼[常见问题](docs/guides/faq.md)与现有 Issue。
- 一个人维护的项目，回复可能不快，但每条都会看。

# HAP 构建与验证

本文规定何时必须在本机构建 HAP，以及 worktree 首次构建所需的本机依赖。本文不替代场景文档；是否构建只看改动是否真正影响应用编译或运行行为。

## 需要构建的范围

CI 不安装 DevEco Studio，真实 ArkTS 编译与 HAP 打包必须本地完成。改动涉及应用底层代码时运行构建：ArkTS 实质逻辑、ArkUI 组件结构与状态、资源引用、原生层、随包库、Python 运行库、应用构建配置等。构建不通过不得提交。

## 不需要构建的范围

以下改动与应用编译或运行行为无关，不要运行 HAP 构建：

- 文档、注释、README、CHANGELOG、`AGENTS.md`、`CONTRIBUTING.md`、`docs/`、提示词与技能文档、“玩转应用”页面；
- `.github/workflows/**` 等 CI 配置，`tooling/**`、`tools/**` 辅助脚本；
- `test/**`、`tests/**` 下的测试、harness、离线验证脚本与期望数据；
- 图片、图标、截图等静态资源；
- 颜色、字号、间距、圆角、样式、文案等纯视觉或文字微调；即使位于 `.ets` 文件，只要仅替换无害字面量或常量、未新增或修改应用逻辑，也无需构建；
- 只更新协作规则或文档，或 pre-commit 只修复文件末尾换行、空行、格式；即使为保持随包 zip 与格式化后源码字节一致而重新同步 `site-packages.zip`，只要没有功能或语义变化，也不重建 HAP。

疑影响编译或运行行为时先读代码确认；无关就跳过，不要“为保险”每次构建。提交前仍按改动性质运行相关检查。

## 标准构建

在仓库根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1
```

脚本依次使用 DevEco 自带 Node/hvigor 准备工具链、检查服务层 tsc、检查文档链接/随包 `.so`/许可（本机有 WSL rootfs 时），最后执行 `assembleHap`。默认 DevEco 路径为 `C:\Program Files\Huawei\DevEco Studio`；装在别处先改脚本顶部 `$deveco`，不要跳过构建。

## `-Full` 的边界

`-Full` 会额外运行约 10 分钟的 qemu Python 运行库自检。默认永不加，勿当例行步骤，也不要在打包、普通引擎或脚本改动时顺手加。涉及 `entry/libs/arm64-v8a`、`third_party/bettersh/iec`、`rawfile/python`、`entry/src/main/cpp/python`、`PythonService.ts` 或 shell 运行库时，也先只跑标准构建；能确认时不必运行 `-Full`。

只有两种考虑才运行 `-Full`：

- 用户明确要求全量自检；
- 原生 Python 运行库被彻底重建或改坏，标准构建与静态检查无法确认技术栈可用，需专门排查。

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1 -Full
```

## 结果判定

- 以脚本输出为准，成功应见 `BUILD SUCCESSFUL`。
- 产物位于 `entry/build/default/outputs/default/`，常见为 `entry-default-unsigned.hap`；签名生效时以实际输出为准。
- 失败就修，修完重跑；失败状态不提交，不把“之前构建过”当本次通过。
- 本机确无 DevEco Studio 时，明确说明哪一步未跑及原因，不伪造结果。

## worktree 首次构建

在 `.tmp/worktrees/<topic>` 直接构建时，常见失败来自未随新 worktree 检出的本机文件与缓存。按报错补齐，以下内容只留本机，不提交：

1. **签名配置**：根目录 `build-profile.json5` 不随仓库分发，缺失会报 `Cannot find project build file build-profile.json5`。只做编译验证时复制 `build-profile.json5.example`，使用空 `signingConfigs` 产出未签名 HAP；需要签名产物时才配置本机证书，并确保签名配置的 `bundleName` 与当前 `AppScope/app.json5` 一致。不要直接复制主目录中属于其他 `bundleName` 的签名配置，否则会在 `SignHap` 报 `The bundleName in app.json5/hvigorfile.ts does not match ... SigningConfigs`。
2. **oh_modules 自洽**：根目录 `oh_modules/` 与依赖软链必须位于 worktree 内。不要把整个 `oh_modules/` 或 `entry/oh_modules/` 做成指向主目录的 Junction/软链，否则 hvigor 会把 worktree 外模块路径当模块名，出现 `Failed to resolve OhmUrl`、`EINVAL`，或让 `service/IecRuntime.ets` 成批报 `arkts-no-any-unknown`。
   - 将主目录根 `oh_modules/` 实体复制到 worktree，包含 `.ohpm/` 与 `@ohos/`，并解引用内部软链，例如 `cp -rL <主目录>/oh_modules/. <worktree>/oh_modules/`。Windows 没有符号链接权限时不要强行 `cp -a`，改用解引用复制。
   - `entry/oh_modules/iec` 指向 worktree 自己的 `third_party/bettersh/iec/platform/ohos/har`，不指向主目录 HAR。
   - `entry/oh_modules/@luvi/lv-markdown-in` 指向 worktree 内 `oh_modules/.ohpm/oh_modules/@luvi/lv-markdown-in`。
3. **IEC HAR 的忽略产物**：HAR 位于 `third_party/bettersh/iec/platform/ohos/har`。以下产物不随新 worktree 检出，应用编译仍需要，可从主目录同名 HAR 复制，只留本机：
   - `oh_modules/libiec_server.so/` 是 HAR 的 native 模块类型入口（目录名带 `.so`），从同一 HAR 的 `src/main/cpp/types/libiec_server/` 复制整个实体目录，包含 `Index.d.ts` 与 `oh-package.json5`。缺失时模块被解析为 any，`IecRuntime.ets` 会成批报 `Use explicit types instead of "any", "unknown"`。
   - `libs/arm64-v8a/libnode.so` 从主目录同名 HAR 的 `libs/arm64-v8a/` 复制，或按原生构建流程重建。
4. **hvigor 工具链缓存**：hvigor 按 `sha256("<真实项目根目录>:<hvigor版本>")` 前 32 位在 `~/.hvigor/project_caches/<hash>/workspace` 查找工具链。worktree 路径不同会得到新 hash，不能复用其他项目的 workspace。`tools/build-check.ps1` 从脚本位置定位仓库根，可从任意工作目录调用；它会计算当前项目的 hash，并在该 workspace 的 `node_modules/@ohos/` 下把 `hvigor`、`hvigor-ohos-plugin` 建成指向 DevEco Studio 对应目录的 Junction。两者必须保持 Junction，不能复制或留下旧脚本拷贝的实体目录，否则加载两份 hvigor 实例会报 `The root node is not yet available for build`；脚本发现实体目录或错误目标时会要求删除后重试。若仍报 `Cannot find module '@ohos/hvigor-ohos-plugin'`，先核对 hash 是否来自当前项目根路径与 DevEco 的 `tools/hvigor/hvigor/package.json` 版本，再检查该 workspace 的 Junction。

主目录能构建不代表新 worktree 能构建，因为 hvigor 缓存按项目根路径隔离。

## 失败定位

1. 先看失败阶段：服务层 `tsc`、静态检查、CMake、ArkTS 编译、`PackageHap` 或 `SignHap`。只处理当前失败阶段，不用重跑全量自检。
2. 找不到 `@ohos/hvigor-ohos-plugin` 或缺 workspace：修复当前项目 hash 对应的工具链缓存，不拿已有 workspace 顶替。
3. `SignHap` 报 `bundleName` 不匹配：改用未签名示例配置做编译验证，或生成与当前 `AppScope/app.json5` 一致的签名配置；不要绕过分支保护或伪造签名结果。
4. 本地依赖、缓存、签名配置只留在 worktree，不提交；修复后从仓库根目录重跑 `tools/build-check.ps1`，以输出 `BUILD SUCCESSFUL` 为准。

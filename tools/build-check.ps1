# ArkTS 真实编译校验(使用 DevEco 自带 hvigor 工具链)
#
# 为什么需要它: 项目里的 node 侧 harness(test/guncat-harness)只能验证纯逻辑模块,
# 覆盖不到 .ets 视图/页面/视图模型。ArkUI 有一批"只有编译器才知道"的规则, 例如:
#   - @Builder 方法体内不允许声明局部变量(只能写 UI 组件语法);
#   - 自定义组件的属性名不能与内置属性同名(如 size / scale);
#   - @Prop 类型必须可赋值(null 需要显式联合类型)。
# 这个脚本跑一次真实编译, 把这些错误在提交前拦下来。
#
# 用法(可在任意目录调用):
#   powershell -ExecutionPolicy Bypass -File tools/build-check.ps1
#   (装了 PowerShell 7 也可以用: pwsh -File tools/build-check.ps1)
# 注意: 本脚本含中文注释, 必须以 UTF-8 with BOM 保存, 否则 Windows PowerShell 5.1
# 会按 ANSI 解析, 报出与真实原因无关的语法错(BadExpression)。
#
# 前置条件: 已安装 DevEco Studio(默认路径 C:\Program Files\Huawei\DevEco Studio)。
# 首次运行会在 ~/.hvigor/project_caches/<hash>/workspace 下准备 hvigor 依赖。
$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $repoRoot

$deveco = 'C:\Program Files\Huawei\DevEco Studio'
if (-not (Test-Path $deveco)) {
  Write-Error "未找到 DevEco Studio: $deveco"
  exit 2
}

$env:DEVECO_SDK_HOME = Join-Path $deveco 'sdk'
# 必须用 DevEco 自带的 node(18): 系统里的新版 node 会让 hvigor 的
# rmdirSync(recursive) 调用报错(ERR_INVALID_ARG_VALUE)。
$node = Join-Path $deveco 'tools\node\node.exe'

$wrapper = Join-Path $deveco 'tools\hvigor\bin\hvigorw.js'
# 先让 wrapper 准备好 workspace(它首次会报缺 node_modules, 这是预期的)
& $node $wrapper --version 2>&1 | Out-Null

$cacheRoot = Join-Path $env:USERPROFILE '.hvigor\project_caches'
$hvigorVersion = (Get-Content (Join-Path $deveco 'tools\hvigor\hvigor\package.json') -Raw | ConvertFrom-Json).version
$hashInput = "${repoRoot}:$hvigorVersion"
$sha256 = [System.Security.Cryptography.SHA256]::Create()
try {
  $hashBytes = [System.Text.Encoding]::UTF8.GetBytes($hashInput)
  $projectHash = ([System.BitConverter]::ToString($sha256.ComputeHash($hashBytes)) -replace '-', '').ToLowerInvariant()
} finally {
  $sha256.Dispose()
}
$workspace = Join-Path (Join-Path $cacheRoot $projectHash.Substring(0, 32)) 'workspace'

# hvigor 按真实项目根路径与版本定位 workspace；复用的是当前项目的缓存，
# 不能拿其他项目缓存顶替。工具包只在当前 workspace 建 Junction，避免复制后加载两份 hvigor。
$bundled = Join-Path $deveco 'tools\hvigor'
$ohosDir = Join-Path $workspace 'node_modules\@ohos'
New-Item -ItemType Directory -Force -Path $ohosDir | Out-Null
foreach ($pkg in @('hvigor', 'hvigor-ohos-plugin')) {
  $dst = Join-Path $ohosDir $pkg
  $existing = Get-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue
  if ($null -eq $existing) {
    New-Item -ItemType Junction -Path $dst -Target (Join-Path $bundled $pkg) | Out-Null
    continue
  }
  if ($existing.LinkType -ne 'Junction') {
    Write-Error "hvigor 工具目录不是 Junction: $dst。删除该目录后重试"
    exit 2
  }
  $targets = @($existing.Target)
  if ($targets.Count -eq 0) {
    Write-Error "hvigor Junction 缺少目标: $dst。删除该目录后重试"
    exit 2
  }
  $actualTarget = ([string]$targets[0]).TrimEnd('\')
  $expectedTarget = (Join-Path $bundled $pkg).TrimEnd('\')
  if (-not [string]::Equals($actualTarget, $expectedTarget, [System.StringComparison]::OrdinalIgnoreCase)) {
    Write-Error "hvigor Junction 指向错误: $dst -> $actualTarget。删除该目录后重试"
    exit 2
  }
}

# 直接调用 workspace 里的 hvigor: 外层 wrapper 会因 workspace 校验路径不一致而误报 ENOENT
$hvigor = Join-Path $ohosDir 'hvigor\bin\hvigor.js'

# ===== 快速门槛(每次都跑, 合起来几秒钟) =====
# 只做静态检查: 文档坏链 / 随包 .so 依赖闭合 / 许可覆盖。
# 这三项不需要设备、不需要 qemu, 却能拦住真机上最致命的两类问题(soname 缺失、缺 DT_NEEDED)。
#
# 慢的"24 项运行库自检"要 qemu 跑一遍完整 Python 栈(约 10 分钟), 保留但非必要不跑:
#     bash tooling/python/run-verify-stack.sh          (或本脚本加 -Full)
# 约定: 默认永远不跑; 只有用户明确要求, 或原生 Python 运行库被彻底重建/改坏需要排查时才加 -Full。
$full = ($args -contains '-Full') -or ($args -contains '-WithPythonStack')
# 不要用 Test-Path '\\wsl$\...' 探测: 访问 root 家目录会 Access denied 并中断脚本。
# 直接让 WSL 自己 test -d, 看退出码。
$hasRootfs = $false
try {
  & wsl -d Ubuntu -u root -- test -d /root/alpine-a64 2>$null | Out-Null
  $hasRootfs = ($LASTEXITCODE -eq 0)
} catch {
  $hasRootfs = $false
}
# ===== 服务层类型检查（与 CI 完全一致，约 3 秒）=====
# CI 会跑 `node check-setup.mjs && npx tsc -p check/tsconfig.json`；本地不跑的话，
# 就会出现"本地构建通过、GitHub 报 TS2339"这种来回（真踩过：fileIo.statSync(...).isFile 在
# harness 的类型桩里不存在）。放在这里把它挡在推送之前。
Write-Host '== 服务层类型检查(tsc) =='
$npx = Get-Command npx -ErrorAction SilentlyContinue
if ($null -ne $npx) {
  Push-Location (Join-Path $repoRoot 'test\guncat-harness')
  try {
    & node check-setup.mjs 2>&1 | Out-Null
    & npx -y -p typescript@5.5.4 tsc -p check/tsconfig.json 2>&1 | Select-Object -Last 8
    if ($LASTEXITCODE -ne 0) {
      Write-Error "服务层类型检查失败(exit $LASTEXITCODE) —— 修好再打包/推送"
      exit 7
    }
  } finally {
    Pop-Location
  }
} else {
  Write-Host '   （未找到 npx，跳过类型检查）'
}

if ($hasRootfs) {
  $here = $repoRoot
  $drive = $here.Substring(0, 1).ToLower()
  $wslPath = '/mnt/' + $drive + ($here.Substring(2) -replace '\\', '/')
  Write-Host '== 技能目录校验与目录生成物同步 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/skills.py check --strict && python3 tooling/skills.py build --check" 2>&1 | Select-Object -Last 6
  if ($LASTEXITCODE -ne 0) {
    Write-Error "技能目录校验失败或生成物过期(exit $LASTEXITCODE) —— 运行 python3 tooling/skills.py check/build 后重试"
    exit 9
  }
  Write-Host '== 文档相对链接检查 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/docs-check.py --strict" 2>&1 | Select-Object -Last 4
  if ($LASTEXITCODE -ne 0) {
    Write-Error "文档里有坏链(exit $LASTEXITCODE) —— 修好再打包"
    exit 4
  }
  Write-Host '== 应用内更新日志同步检查 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/release-notes.py --check" 2>&1 | Select-Object -Last 4
  if ($LASTEXITCODE -ne 0) {
    Write-Error "应用内更新日志与 docs/releases 不同步(exit $LASTEXITCODE) —— 运行 tooling/release-notes.py --sync 并检查 ReleaseNotes.ts"
    exit 10
  }
  Write-Host '== 原生库依赖闭合检查 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/python/check-sonames.py --strict" 2>&1 | Select-Object -Last 5
  if ($LASTEXITCODE -ne 0) {
    Write-Error "随包 .so 依赖不闭合(exit $LASTEXITCODE) —— 补 soname 或重新链接"
    exit 6
  }
  Write-Host '== 第三方许可覆盖检查 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/license-check.py --strict" 2>&1 | Select-Object -Last 4
  if ($LASTEXITCODE -ne 0) {
    Write-Error "有随包组件缺少许可声明(exit $LASTEXITCODE) —— 补 THIRD_PARTY_NOTICES.md"
    exit 5
  }
  Write-Host '== 版本号一致性检查 =='
  & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && python3 tooling/version-check.py --strict" 2>&1 | Select-Object -Last 6
  if ($LASTEXITCODE -ne 0) {
    Write-Error "版本号同步点不一致(exit $LASTEXITCODE) —— 按 docs/agent-workflows/version-release.md 同步后再打包" -ErrorAction Continue
    exit 8
  }

  if ($full) {
    Write-Host '== 原生 Python 技术栈自检(24 项, 约 10 分钟; 非必要不跑) =='
    & wsl -d Ubuntu -u root -- bash -c "cd '$wslPath' && SSL_CERT_FILE='$wslPath/entry/src/main/resources/rawfile/python/cacert.pem' bash tooling/python/run-verify-stack.sh" 2>&1 | Select-Object -Last 10
    if ($LASTEXITCODE -ne 0) {
      Write-Error "Python 技术栈自检失败(exit $LASTEXITCODE) —— 先修好运行库再打包"
      exit 3
    }
  } else {
    Write-Host '== 已跳过 24 项运行库自检(非必要不跑; 仅运行库被彻底改坏排查时用 -Full) =='
  }
} else {
  Write-Host '== 跳过静态检查(未找到 WSL rootfs) =='
}

& $node $hvigor --mode module -p module=entry@default -p product=default assembleHap --no-daemon
exit $LASTEXITCODE

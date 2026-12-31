# One-command regression for the v8 context kernel:
#   1) port pure ArkTS-compatible kernel modules into test/context-kernel-v8/gen-prod
#   2) run all deterministic kernel/system validation suites
#   3) regenerate + run guncat harness core checks
#   4) run real ArkTS/HAP build gate (tools/build-check.ps1)
# Usage: powershell -ExecutionPolicy Bypass -File tools/context-kernel-check.ps1
param(
  [switch]$SkipBuild
)
$ErrorActionPreference = 'Continue'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $repoRoot
$node = 'C:\Program Files\nodejs\node.exe'
if (-not (Test-Path -LiteralPath $node)) {
  Write-Error "node not found: $node"
  exit 2
}

$tests = @(
  'test/context-kernel-v8/cache-prefix.test.mjs',
  'test/context-kernel-v8/files-api.test.mjs',
  'test/context-kernel-v8/summary-budget-fault.test.mjs',
  'test/context-kernel-v8/production-core.test.mjs',
  'test/context-kernel-v8/legacy-ingest.test.mjs',
  'test/context-kernel-v8/sql-persistence.test.mjs',
  'test/context-kernel-v8/live-sync.test.mjs',
  'test/context-kernel-v8/long-run.test.mjs',
  'test/context-kernel-v8/storage-archive.test.mjs',
  'test/context-kernel-v8/adversarial-fault.test.mjs',
  'test/context-kernel-v8/protocol-switch.test.mjs',
  'test/context-kernel-v8/fuzz-random.test.mjs',
  'test/context-kernel-v8/fuzz-attachments.test.mjs',
  'test/context-kernel-v8/protocol-golden.test.mjs'
)

$failed = @()
Write-Host '== port production kernel modules =='
& $node 'test/context-kernel-v8/port-production.mjs'
if ($LASTEXITCODE -ne 0) { $failed += 'port-production' }

Write-Host '== run v8 kernel/system validation suites (14 files) =='
$log = Join-Path $repoRoot 'test/context-kernel-v8/last-run.log'
$records = @()
foreach ($t in $tests) {
  Write-Host "--- $t"
  $out = & $node $t 2>&1
  $code = $LASTEXITCODE
  $out | ForEach-Object { Write-Host $_ }
  $records += "=== $t ==="
  $records += ($out | ForEach-Object { "$_" })
  if ($code -ne 0) { $failed += $t }
}
Set-Content -LiteralPath $log -Value $records -Encoding UTF8

Write-Host '== guncat harness: setup + core =='
Push-Location -LiteralPath (Join-Path $repoRoot 'test\guncat-harness')
try {
  & $node 'setup.mjs' *> $null
  $setupCode = $LASTEXITCODE
  if ($setupCode -ne 0) {
    Write-Host "FAILED: guncat-harness/setup.mjs (exit $setupCode)"
    $failed += 'guncat-harness/setup.mjs'
  }
  $harnessOut = & $node 'test-core.mjs' 2>&1
  $harnessCode = $LASTEXITCODE
  $summary = ($harnessOut | Select-String -Pattern 'passed=' | Select-Object -Last 1)
  Write-Host ($summary -join '')
  if ($harnessCode -ne 0 -or -not ($summary -join '').Contains('failed=0')) { $failed += 'guncat-harness/test-core.mjs' }
  $storageOut = & $node 'test-storage-review.mjs' 2>&1
  $storageCode = $LASTEXITCODE
  if ($storageCode -ne 0) {
    Write-Host ($storageOut | Select-Object -Last 20)
    $failed += 'guncat-harness/test-storage-review.mjs'
  }
} finally {
  Pop-Location
}

if (-not $SkipBuild) {
  Write-Host '== real ArkTS/HAP build gate (tools/build-check.ps1) =='
  $buildOut = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'tools/build-check.ps1' 2>&1
  $buildCode = $LASTEXITCODE
  $buildOut | Select-String -Pattern 'BUILD SUCCESSFUL|BUILD FAILED|ERROR:|坏链' | Select-Object -Last 20 | ForEach-Object { Write-Host "$_" }
  if ($buildCode -ne 0 -or -not (($buildOut -join "`n").Contains('BUILD SUCCESSFUL'))) { $failed += 'tools/build-check.ps1' }
}

if ($failed.Count -gt 0) {
  Write-Host ("FAILED: " + ($failed -join ', '))
  exit 1
}
Write-Host 'ALL CONTEXT KERNEL REGRESSIONS PASSED'
exit 0

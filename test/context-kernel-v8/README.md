# v8 Context Kernel — Independent Validation Engineering

This directory is **validation-only**. It does **not** modify `entry/src/main/ets/` production code, does not build the production kernel, and is not connected to UI/API code. It exists to prove/refute v8 architectural invariants with deterministic, adversary-controllable executable checks (per user authorization 2026-12-31).

## Run

One-command full regression (port + 14 kernel/system suites + guncat harness + ArkTS/HAP build):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/context-kernel-check.ps1
```


```bash
# Sandbox blocks node --test worker spawn (EPERM); run test files directly in-process.
# port-production copies pure ArkTS-compatible TS from entry/src/main/ets/context into gen-prod
# (gen-prod is generated and ignored; run port-production before executing these tests).
set -e
"C:/Program Files/nodejs/node.exe" test/context-kernel-v8/port-production.mjs
for f in test/context-kernel-v8/cache-prefix.test.mjs test/context-kernel-v8/files-api.test.mjs test/context-kernel-v8/summary-budget-fault.test.mjs test/context-kernel-v8/production-core.test.mjs test/context-kernel-v8/legacy-ingest.test.mjs test/context-kernel-v8/sql-persistence.test.mjs test/context-kernel-v8/live-sync.test.mjs test/context-kernel-v8/long-run.test.mjs test/context-kernel-v8/storage-archive.test.mjs test/context-kernel-v8/adversarial-fault.test.mjs test/context-kernel-v8/protocol-switch.test.mjs test/context-kernel-v8/fuzz-random.test.mjs test/context-kernel-v8/fuzz-attachments.test.mjs test/context-kernel-v8/protocol-golden.test.mjs; do "C:/Program Files/nodejs/node.exe" "$f" || exit 1; done
```

Node 25 built-in test runner; no external packages.

## Scope (first slice)

1. **Cache prefix byte stability (INV-CACHE1–4)** — cache is a first-class engineering requirement:
   - append-only turns/tool batches/host runtime snapshots keep previous request bytes as an exact prefix;
   - unchanged snapshots do not append; changed snapshots append at history tail only;
   - restart from persisted state reproduces byte-identical request;
   - in-place rewriting old history without compaction throws `CACHE_PREFIX_BROKEN`;
   - compaction/profile change requires explicit invalidation and records `cache_prefix_invalidated`.
2. **Files API attachments** (matching existing Guncat `prepareAttachmentFileIds`/`prepareLoopImages` behavior):
   - file_id resolved/uploaded once before first request and reused across turns/tool loops/restart (`uploadCalls` unchanged, `encodeCalls=0`);
   - all attachments retained in place (no recent-3 image dropping/marker);
   - upload failure/lack of Files API fixes immutable `base64_fallback` binding; later requests keep identical bytes;
   - public URLs direct; tool images uploaded via Files API and placed after their function_call_output.
3. **Free-text summary** (user decision: Codex-style, no rigid contract):
   - unstructured prose accepted; only basic checks (complete, normal finish reason, no tool calls, non-empty, output budget);
   - no sections/markers/citation/alias/hint constraints.
4. **Fixed 1M budget**: 1,000,000 hard budget, 850,000 auto-compact threshold, models below 1M unsupported (no small-window modes).
5. **Recovery baseline**: commit-unknown ledger recovery, crash-before-commit leaves state unchanged, restart reproduces request bytes.

## Current Status & Limits

- The independent model tests are **validation-only**; additionally `production-core.test.mjs` and `sql-persistence.test.mjs` import production pure TS from `entry/src/main/ets/context/` (ported to `gen-prod/`) and run against Node SQLite with real transactions. None of this is proof of real HarmonyOS RDB or real provider behavior. The production kernel is landed as pure/SQL/actor/service modules (`ContextTypes`, `ContextJson`, `ContextProjection`, `ContextSummary`, `ContextStateOps`, `ContextDeliveryOps`, `ContextDigest`, `ContextFork`, `ContextKernel`, `ContextSqlStore`, `ContextActor`, `ContextSessionService`, plus `ContextRdbDriver.ets` adapter) plus `ContextLoopProjection` (pure) and `service/ContextLoopBridge.ts` (LoopMessage adapter). They are now wired into the active `ChatViewModel` driver loop (with legacy builders only behind the unused non-driver loop). Runtime on device/simulator is still unverified.
- Not yet covered: real provider Files API API-shape tests, real tokenizer/usage calibration, real HarmonyOS RDB probes (`hdc list targets` currently empty), full compaction/fork/GC/CommitUnknown matrix, 240+ step no-note Oracle. These are next slices under design/33 (updated for v8).
- Results are recorded in `validation-report.md` after each run.

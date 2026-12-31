# v8 Validation Run Report — Slice 1 (2026-12-31)

Scope: independent executable validation model in `test/context-kernel-v8/` (not production kernel; no `entry/src/main/ets/` change).
Run command (sandbox blocks `node --test` worker spawn with EPERM; direct in-process execution):
```bash
for f in test/context-kernel-v8/*.test.mjs; do "C:/Program Files/nodejs/node.exe" "$f"; done
```
Result: **21/21 tests passed** (4 cache validation model + 3 Files API validation model + 4 summary/budget/fault validation model + 6 production pure kernel tests + **4 production SQL persistence/actor/session-service tests** using Node built-in SQLite with real transactions/rollback/commit-lost-response/ledger idempotency/reopen consistency, including full `initSession → acceptInput → prepareTurn → armAttempt → completeTurn(tool) → beginToolExecution → recordToolResult → prepareTurn → completeTurn → invalid compaction rejected → valid free-text compaction installed → reopen digest/prefix identical → continue append-only` flow through `ContextSessionService`); log in `last-run.log`.

Production pure modules landed (ArkTS-compatible TypeScript, no HarmonyOS imports): `ContextTypes.ts`, `ContextJson.ts`, `ContextProjection.ts` (lineage raw path + effective delivery), `ContextSummary.ts`, `ContextStateOps.ts`, `ContextDeliveryOps.ts` (input queue/item_delivery pending/sampled/excluded), `ContextDigest.ts` (deterministic state digest), `ContextFork.ts` (ForkThread-only: T1 archived, T2 derived checkpoint with M_T2/H_T2, shared immutable prefix, no future-branch leakage); `ContextKernel.ts` (production pure state machine: prepareTurn→armAttempt→completeTurn, tool batch begin/record/seal, requestCompaction→arm→recordCompactionResult with free-text basic gate/failure no-install, usage records, pending compaction cache invalidation automatically audited on next request); `ContextSqlStore.ts` (generic SQL persistence: full state commit/load roundtrip, txn_ledger ledger, post-digest, rollback/commit-lost simulation; Node SQLite driver validation); `ContextActor.ts` (single-writer command wrapper: ledger idempotency, commit-unknown reconciliation, reopen consistency); `ContextSessionService.ts` (production integration entry for CI/loop adapters: initSession/acceptInput/failInput/prepareTurn/armAttempt/completeTurn/beginToolExecution/recordToolResult/requestCompaction/recordCompactionResult/appendHostContext/forkThread/requestFrame*, every command submitted through ContextActor so invalidation is committed inside the kernel transaction); `ContextRdbDriver.ets` (HarmonyOS relationalStore adapter written against local SDK signatures: getRdbStoreSync/executeSync/querySqlSync/beginTransaction/commit/rollBack; not yet runtime-tested on device). exercised via `port-production.mjs` → `gen-prod/` (no production file modified by porting).

## What was proven in the validation model (not yet in production/RDB/real provider)

1. **Cache prefix stability (4/4)**:
   - append user/assistant/tool batch outputs keeps previous request framed bytes as exact prefix;
   - unchanged host snapshot doesn't append; changed runtime snapshot appends at history tail only;
   - restart from persisted state reproduces identical request bytes/hash;
   - in-place old history rewrite without compaction triggers `CACHE_PREFIX_BROKEN`;
   - compaction/profile change requires explicit invalidation and records `cache_prefix_invalidated`; append-only resumes after compaction.
   - Note discovered while validating: cache prefix is token/block-level framing, not raw JSON array bracket string; validation model uses canonical block frames + fixed header, so appending a block appends bytes. Production protocol projection must guarantee equivalent token-level prefix stability (no changing trailing wrappers/IDs/representation).
2. **Files API binding (3/3)**:
   - 5 images uploaded once before first request; later turn/tool loop/restart reuses file_id with zero new uploads and zero base64 encodes; all images retained (no recent-3 dropping/marker);
   - upload failure/no Files API fixes immutable base64_fallback; later requests identical bytes and no upload;
   - URL direct; tool image uploaded once, projected after its function_call_output, not between calls/outputs.
3. **Free-text summary basic gate (2/2)**:
   - unstructured prose accepted; rejects empty/complete=false/finish=length/toolCalls/overbudget only; no sections/markers/alias/hint requirements.
4. **Fixed 1M budget (1/1)**: 1,000,000 hard, 850,000 auto threshold, models <1M rejected (no small-window modes).
5. **Recovery baseline (1/1)**: commit-lost-response recovered from ledger; pre-commit crash leaves state/fingerprint unchanged and ledger absent; restart reproduces request bytes.
6. **Compaction free summary explicit invalidation (1/1)**.

## Limits / Not yet proven

- This validation model is not production ArkTS/RDB; storage transactions/fault injection are simplified; real HarmonyOS RDB T-list (WAL/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95) not run (hdc targets empty).
- Real provider Files API behavior (DeepSeek/Files upload response, file_id validity/lifetime, endpoint key scope, base64 fallback parity) not tested against live API; needs user-approved real usage samples later.
- Real tokenizer/window/cost calibration not done; 1M budget/threshold is fixed policy, actual usage measurement pending.
- Full compaction matrix (pending inputs, tool T_tail, fork atomic groups), 240+ step no-note Oracle, concurrency/fault matrix, GC/storage, multi-protocol golden are next slices under design/33 updated for v8.
- Production pure kernel modules + SQL/actor/service layer exist in `entry/src/main/ets/context/` (except `ContextRdbDriver.ets` which is the HarmonyOS adapter); they are NOT yet wired into `AgentLoopService`/`ChatViewModel` and the HAP build (`tools/build-check.ps1` tsc step still fails under sandbox npm EPERM). Note: `ContextProjection.buildRequestFrame` mutates audit state when a pending invalidation is consumed, so only kernel-command callers (prepareTurn inside an actor transaction) should persist it; read-only frame inspection must be treated as a view until the next committed prepareTurn.

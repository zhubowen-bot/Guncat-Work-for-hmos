# 设计 23 — 关系 Schema、命令转移表与恢复/GC 协议（v5 实现规格第一部）

时间：2026-12-31 UTC（Round 2）
状态：实现前规格候选；与 `design/22` 共同构成 v5 架构。未经独立对抗复审与宿主可执行模型验证前，不授权写 ArkTS 应用内核。
依据：`design/21`、`design/22`、`research/29-32`。
配套：`design/24`（WorkingState 输出契约、压缩 prompt、预算/投影算法）待写；本文件不重述逻辑目标。
**规范性修订**：`design/27-v5-spec-amendments-a.md` 关闭 `research/33` 的 P0/P1；本文件与 design/27 冲突处，以 design/27 为准（命令信封 actorEpoch/幂等与 effects=[]、确定性 ID、CommitUnknown 先恢复、PrepareSampling 归一化、compaction_jobs/attempts 新列、payload_refs、UTF-16、archived branch 受控追加等）。
**规范性修订 B（最高优先）**：`design/28-v5-spec-amendments-b.md` 关闭 `research/35` 残余（模型 authority 回显、原子子配额/容量、estimateProjectionUpperBound、预加载与继承 refs、payloadRefs 视图、内部 txn epoch、job 全终态 metrics、recovered_prepared 不计次、CommitUnknown 作废结果）；冲突处以 design/28 为准。

---

## 0. 范围与硬约束

本文件冻结：
1. 每会话 RDB store 的 schema（DDL）与 meta/catalog；
2. 所有命令的前置条件、事务 SQL 语义、后置条件、effects；
3. 启动/恢复/迁移/GC 算法；
4. 宿主机可执行模型必须实现的 StoreAdapter 接口与测试映射。

平台硬约束（来自 `research/29`，详见 `design/21`）：
- RDB `execute()` 仅接受 DDL/INSERT/UPDATE/DELETE/REPLACE 映射/PRAGMA；**不含 SELECT**（用 `querySql`）、不含 VACUUM；BEGIN/COMMIT/ROLLBACK 由 `Transaction` 对象管理。
- 不依赖外键（`PRAGMA foreign_keys` 默认 OFF、每连接配置、OpenHarmony 未开启）；完整性由 **PRIMARY KEY / UNIQUE / CHECK / NOT NULL + reducer 同事务校验** 保证。不使用 `INSERT OR REPLACE`（REPLACE 语义会静默删行/触发未知行为）。
- 单行 payload 保守阈值 ≤256KiB（UTF-8 字节）；超限外置不可变文件。
- 每 store 同时一个写事务；所有 SQL 经该会话 writer actor；事务内只做短 SQL。
- 不把 SQL `DELETE` 当物理擦除。

---

## 1. 约定

### 1.1 Store 布局

- 每会话权威库：`ctx_<conversationId>.db`（每会话独立加密 key；`encrypt:true` + `CryptoParam.encryptionKey` 由 HUKS/Asset 托管；`allowRebuild:false`；`isReadOnly:false` 仅正常模式）。
- 独立小库 `ctx_catalog.db`：会话目录/迁移版本/擦除墓碑，不含对话内容。
- 外部 spill 目录（每会话）：`<filesDir>/context_spill/<conversationId>/<payloadId>.<ext>`；文件不可变、唯一命名、不在应用内复用；写入在 DB 引用前完成（若 API 可用则 flush/fsync）；未被引用的孤儿文件由 GC 扫描清理。
- 所有 `created_at/updated_at/armed_at/...` 仅作审计，不参与排序/正确性；排序按 `commit_seq` / `seq` / `ordinal`。

### 1.2 事务封装与 actor 输入

以 `design/27 §1` 为唯一规范，摘要如下：
1. 信封 `CommandEnvelope {txnId, actorEpoch, type, payload}`；actor 对每个命令先校验 `actorEpoch == meta.writer_epoch`（不等 → `STALE_EPOCH`，不写业务行）。`payload_hash = sha256Hex(canonicalJson({type, payload}))`，排除 txnId/actorEpoch/nowMs/派生 id；重试同 txnId 必带相同 type/payload。
2. actor 开 `BEGIN IMMEDIATE` 事务，**事务内** `tx.querySql` 查 `txn_ledger`（读完立即 close）：命中同 hash → `rollback()`（不写任何行/不递增 state_version/不写 events），返回 `{result: storedResult, replayed:true, effects:[]}`；大结果（PrepareSampling/SummaryPromptSpec）只存小信封，返回对象从 committed view 确定性重建（不新建 attempt）；命中不同 hash → rollback + 独立审计事务 + 只读告警/TXN_CONFLICT。
3. 未命中 → 纯同步 reduce；**业务幂等检查最先做**（同键同内容 → replayed，不写 ledger/events/state_version/业务行，effects=[]；同键不同内容 → 冲突 rollback + 可选独立审计事务，effects=[]）。
4. 通过检查 → 执行 sqlOps + INSERT txn_ledger（commit_seq 自增）+ events + `conversation_state.state_version++` CAS；commit 成功才应用视图/回执/派发 effects（每条 `effectId=txnId:index`，dispatcher 进程内去重）。**任何 replayed/幂等/审计返回 effects=[]**；`SendRequest` 只在首次 committed 的 prepared→armed transition 派发；`StartToolCalls` 只在首次 committed 的 CompleteAttempt(含 calls) 派发。
5. commit 异常/未知 → **任何重开先抢新 epoch + RecoverStore**，然后才用 txn_ledger 回答“是否已提交”；**绝不从 ledger 重放 effects**（INV-C6）。send/tool 后续只由恢复后的 committed 状态决定（armed→delivery_unknown、executing→unknown/只读 aborted 等）。
6. 冲突/迟到的审计写入在业务事务 rollback 之后另开独立审计事务（写 ledger+events，不改业务表，effects=[]）；不得同事务写 event 再 rollback。
7. 只读返回（NO_WORK/BLOCKED_*）、幂等重放、冲突拒绝不递增 state_version；任何 SQL 错误/约束失败/0 行 CAS → 回滚该事务。
8. `txn_ledger.result_json` 只存 ≤4KiB 小信封（code/ids/counts）；events.payload_json/validation_json 单条 ≤16KiB（超出截断并注明；大原文另存 payload 表/引用）。

### 1.3 命令上下文

- `ActorContext { txnId, actorEpoch, nowMs, payloads: PreparedPayload[], preloadedText: Map<payloadId,string> }`（持久 id 由 txnId 确定性派生，见 §1.4）
- **PreparedPayload**（由 adapter/BlobStore 在事务前准备，纯数据）：`{id, kind, storage:'inline'|'external', text?:string, blob?:Uint8Array, externalPath?:string, contentHash, sizeBytes, preview?:string, fullPayloadId?:string, truncation?}`。
  - inline 文本/二进制 ≤256KiB UTF-8；超限由 adapter 先写外部文件，再以 external 描述入队（文件 durable 优先；孤儿文件由 GC 清理）。
  - reducer 可自行生成小型确定性系统 payload（aborted 结果、错误结果、系统占位），使用同步 `sha256Hex` 计算 contentHash。
  - 文本必须为 well-formed UTF-16（lone surrogate → E_SCHEMA）；长度/offset 以 UTF-16 code unit 计；quote 比较基于 JSON.parse 后的 JS 字符串；quoteHash = sha256Hex(utf8(quote))。
- `PreloadedText`：RecordCompactionOutput 等校验需要读取**所有相关 item/state 文本（inline 从 DB 行、external 从文件）**时，actor 在
  短只读事务/keyset 分页（≤500 行/页，ResultSet 立即 close）中读取并复制为纯对象，再进入写事务；键集合与资源上限见 `design/29 §5`（继承 refs 仅查元数据；新 refs 精确 quote）
  （超限 → BLOCKED_BUDGET）。预加载期间 actor 不交错处理其他命令；effect-gating 命令仍排队优先。缺失 external → E_REF_MISSING（已安装引用的缺失走只读 PROJECTION_UNAVAILABLE）。

### 1.4 哈希、规范 JSON、ID

- `sha256Hex`：同步纯实现（纯 TS/ArkTS 可用子集），标准测试向量；用于 `payload_hash`、`content_hash`、`quoteHash`、状态 digest。
- `canonicalJson`：仅用于命令 payload hash（键排序、无多余空格、安全整数/字符串/布尔/null/数组/对象；禁止 NaN/Infinity/非安全整数；不用于最终发射指纹——最终发射由协议层 JCS 负责）。
- ID：**持久 id 必须是 txnId 的确定性函数**：`prefix + '_' + sha256Hex(txnId + ':' + prefix + ':' + index).slice(0,24)`（attemptId/requestId/itemId/branchId/jobId/manifestId/batchId/workingStateId/recoveryId/gcRunId 同规则）；`nowMs` 不参与 ID/排序/hash。重试同 txnId → 相同 ids。
- `writer_epoch`：存 `meta('writer_epoch')`；actor 每次打开/恢复/句柄重开时以事务递增（`UPDATE meta ...` 或 INSERT 1）并写 txn_ledger/event；**所有命令（含 UI 命令与回调）信封携带 actorEpoch 并校验**；`branches.epoch` 在 v5 为不可变常量 1，不做 fencing（fencing 由 writer_epoch+actorEpoch 承担）。

---

## 2. Schema DDL（每会话 store，PRAGMA user_version = 1）

```sql
CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE txn_ledger (
  commit_seq INTEGER PRIMARY KEY AUTOINCREMENT,
  txn_id TEXT NOT NULL UNIQUE,
  command_type TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  actor_epoch INTEGER NOT NULL,
  result_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  txn_id TEXT NOT NULL,
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX idx_events_txn ON events(txn_id);

CREATE TABLE conversation_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  active_branch_id TEXT NOT NULL,
  run_generation INTEGER NOT NULL DEFAULT 0,
  active_run_id TEXT,
  compact_requested INTEGER NOT NULL DEFAULT 0 CHECK (compact_requested IN (0,1)),
  force_compact INTEGER NOT NULL DEFAULT 0 CHECK (force_compact IN (0,1)),
  compact_blocked INTEGER NOT NULL DEFAULT 0 CHECK (compact_blocked IN (0,1)),
  compact_fail_count INTEGER NOT NULL DEFAULT 0 CHECK (compact_fail_count >= 0),
  capacity_fail_count INTEGER NOT NULL DEFAULT 0 CHECK (capacity_fail_count >= 0),
  capacity_blocked INTEGER NOT NULL DEFAULT 0 CHECK (capacity_blocked IN (0,1)),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','storage_pressure','readonly')),
  state_version INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE branches (
  id TEXT PRIMARY KEY,
  parent_branch_id TEXT,
  lineage_id TEXT NOT NULL,
  fork_seq INTEGER NOT NULL DEFAULT 0 CHECK (fork_seq >= 0),
  head_seq INTEGER NOT NULL DEFAULT 0 CHECK (head_seq >= 0),
  version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
  epoch INTEGER NOT NULL DEFAULT 1 CHECK (epoch >= 1),
  current_manifest_id TEXT,
  delivered_seq INTEGER NOT NULL DEFAULT 0 CHECK (delivered_seq >= 0),
  state TEXT NOT NULL CHECK (state IN ('active','archived')),
  created_at INTEGER NOT NULL,
  archived_at INTEGER
);
CREATE INDEX idx_branches_state ON branches(state);
CREATE INDEX idx_branches_lineage ON branches(lineage_id);

CREATE TABLE payloads (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  storage TEXT NOT NULL CHECK (storage IN ('inline','external')),
  text_body TEXT,
  blob_body BLOB,
  external_path TEXT,
  content_hash TEXT NOT NULL,
  size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
  preview TEXT,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE items (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('user_message','assistant_message','tool_result')),
  payload_id TEXT NOT NULL,
  meta_json TEXT NOT NULL,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE branch_items (
  branch_id TEXT NOT NULL,
  seq INTEGER NOT NULL CHECK (seq >= 1),
  item_id TEXT NOT NULL,
  PRIMARY KEY (branch_id, seq)
);
CREATE INDEX idx_branch_items_item ON branch_items(item_id);

CREATE TABLE inputs (
  id TEXT PRIMARY KEY,
  client_message_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_id TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('accepted','materialized','cancelled')),
  accepted_seq INTEGER NOT NULL UNIQUE CHECK (accepted_seq >= 1),
  materialized_branch_id TEXT,
  materialized_item_id TEXT,
  materialized_seq INTEGER,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (client_message_id)
);
CREATE INDEX idx_inputs_pending ON inputs(state, accepted_seq);

CREATE TABLE attempts (
  id TEXT PRIMARY KEY,
  request_id TEXT NOT NULL UNIQUE,
  branch_id TEXT NOT NULL,
  run_id TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('turn','compaction')),
  state TEXT NOT NULL CHECK (state IN (
    'prepared','armed','completed','failed_pre_send','failed_response',
    'delivery_unknown','cancelled_pre_send','cancelled_unknown',
    'abandoned','failed_validation','rejected'
  )),
  job_id TEXT,
  manifest_id TEXT,
  branch_epoch INTEGER NOT NULL,
  head_seq INTEGER NOT NULL CHECK (head_seq >= 0),
  materialized_input_ids_json TEXT,
  provider TEXT,
  model TEXT,
  protocol TEXT,
  wire_hash TEXT,
  semantic_hash TEXT,
  request_meta_json TEXT,
  arm_meta_json TEXT,
  response_id TEXT,
  response_hash TEXT,
  response_payload_id TEXT,
  usage_prompt INTEGER,
  usage_completion INTEGER,
  usage_cached INTEGER,
  usage_reasoning INTEGER,
  cost_micros INTEGER,
  price_version TEXT,
  duration_ms INTEGER,
  error_class TEXT,
  error_code TEXT,
  error_message TEXT,
  resolution TEXT,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  armed_at INTEGER,
  finished_at INTEGER
);
CREATE INDEX idx_attempts_state ON attempts(state, kind);
CREATE INDEX idx_attempts_branch ON attempts(branch_id, state);
CREATE INDEX idx_attempts_job ON attempts(job_id);
CREATE UNIQUE INDEX idx_attempts_response_unique ON attempts(response_id) WHERE response_id IS NOT NULL;

CREATE TABLE compaction_jobs (
  id TEXT PRIMARY KEY,
  branch_id TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('running','installed','failed','cancelled','stale')),
  base_manifest_id TEXT,
  base_epoch INTEGER NOT NULL,
  base_version INTEGER NOT NULL,
  head_seq_at_start INTEGER NOT NULL,
  covered_from_seq INTEGER NOT NULL CHECK (covered_from_seq >= 1),
  covered_through_seq INTEGER NOT NULL CHECK (covered_through_seq >= 1),
  attempt_id TEXT NOT NULL UNIQUE,
  retained_seqs_json TEXT,
  candidate_payload_id TEXT,
  validation_json TEXT,
  options_json TEXT NOT NULL DEFAULT '{}',
  metrics_json TEXT,
  prompt_version TEXT,
  prompt_hash TEXT,
  error_class TEXT,
  error_message TEXT,
  fail_count_before INTEGER NOT NULL DEFAULT 0,
  capacity_fail_before INTEGER NOT NULL DEFAULT 0,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  finished_at INTEGER
);
CREATE UNIQUE INDEX idx_jobs_one_running ON compaction_jobs(state) WHERE state = 'running';

CREATE TABLE working_states (
  id TEXT PRIMARY KEY,
  branch_id TEXT NOT NULL,
  created_by_job_id TEXT,
  parent_state_id TEXT,
  version INTEGER NOT NULL CHECK (version >= 1),
  payload_id TEXT NOT NULL,
  state_hash TEXT NOT NULL,
  user_quote_tokens INTEGER NOT NULL DEFAULT 0 CHECK (user_quote_tokens >= 0),
  host_tokens INTEGER NOT NULL DEFAULT 0 CHECK (host_tokens >= 0),
  model_tokens INTEGER NOT NULL DEFAULT 0 CHECK (model_tokens >= 0),
  total_tokens INTEGER NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (branch_id, version)
);

CREATE TABLE manifests (
  id TEXT PRIMARY KEY,
  seq INTEGER NOT NULL UNIQUE CHECK (seq >= 1),
  branch_id TEXT NOT NULL,
  parent_manifest_id TEXT,
  covered_through_seq INTEGER NOT NULL CHECK (covered_through_seq >= 1),
  working_state_id TEXT NOT NULL,
  summary_payload_id TEXT NOT NULL,
  retained_item_seqs_json TEXT NOT NULL,
  compaction_job_id TEXT NOT NULL UNIQUE,
  summary_model TEXT,
  summary_provider TEXT,
  quality TEXT NOT NULL CHECK (quality IN ('faithful','degraded')),
  metrics_json TEXT NOT NULL,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE tool_batches (
  id TEXT PRIMARY KEY,
  branch_id TEXT NOT NULL,
  attempt_id TEXT NOT NULL,
  run_id TEXT NOT NULL,
  assistant_item_id TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('open','sealed')),
  call_count INTEGER NOT NULL CHECK (call_count >= 1),
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  sealed_txn TEXT,
  sealed_at INTEGER
);
CREATE INDEX idx_tool_batches_open ON tool_batches(state, branch_id);

CREATE TABLE tool_calls (
  batch_id TEXT NOT NULL,
  call_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  branch_id TEXT NOT NULL,
  tool_name TEXT NOT NULL,
  args_payload_id TEXT NOT NULL,
  intent TEXT NOT NULL CHECK (intent IN ('read_only','idempotent_write','non_idempotent','unknown_side_effect')),
  state TEXT NOT NULL CHECK (state IN ('pending','executing','completed','aborted','unknown')),
  result_payload_id TEXT,
  full_result_payload_id TEXT,
  result_meta_json TEXT,
  result_hash TEXT,
  result_status TEXT CHECK (result_status IS NULL OR result_status IN (
    'completed','error','aborted_user_cancelled','aborted_not_started','aborted_readonly_interrupted',
    'unknown_resolved_success','unknown_resolved_failure','unknown_resolved_abandoned'
  )),
  resolved_by TEXT CHECK (resolved_by IS NULL OR resolved_by IN ('host','user')),
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  started_txn TEXT,
  started_at INTEGER,
  finished_txn TEXT,
  finished_at INTEGER,
  PRIMARY KEY (batch_id, call_id),
  UNIQUE (batch_id, ordinal)
);

CREATE TABLE blob_files (
  path TEXT PRIMARY KEY,
  payload_id TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('referenced','pending_delete','deleted')),
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  deleted_txn TEXT,
  deleted_at INTEGER
);

CREATE TABLE recovery_runs (
  id TEXT PRIMARY KEY,
  started_txn TEXT NOT NULL,
  actions_json TEXT NOT NULL,
  pre_digest TEXT,
  post_digest TEXT,
  finished_at INTEGER,
  actor_epoch INTEGER,
  created_at INTEGER NOT NULL
);

CREATE TABLE gc_runs (
  id TEXT PRIMARY KEY,
  base_state_version INTEGER NOT NULL,
  policy_version TEXT NOT NULL,
  roots_json TEXT NOT NULL,
  closure_digest TEXT NOT NULL,
  deleted_json TEXT NOT NULL,
  bytes_freed INTEGER NOT NULL CHECK (bytes_freed >= 0),
  skipped_json TEXT,
  state TEXT NOT NULL DEFAULT 'in_progress' CHECK (state IN ('in_progress','committed','failed')),
  completed_at INTEGER,
  created_txn TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE payload_refs (
  payload_id TEXT NOT NULL,
  owner_table TEXT NOT NULL,
  owner_key TEXT NOT NULL,
  kind TEXT NOT NULL,
  PRIMARY KEY (payload_id, owner_table, owner_key, kind)
);
CREATE INDEX idx_payload_refs_owner ON payload_refs(owner_table, owner_key);
```

### 2.1 meta 初始键

- `writer_epoch`（整数文本）
- `next_input_seq`（从 1 起）
- `next_manifest_seq`（从 1 起）
- `schema_version`（整数文本，与 `PRAGMA user_version` 保持一致）
- `last_recovery_id`（可选）
- `compaction_max_attempts`（整数文本；由 PrepareSampling 在 options 中归一化后写入 `[1,5]`，默认 2；FailAttempt/RecordCompactionOutput 使用该值判断是否置 compact_blocked）
- `capacity_max_attempts`（整数文本；默认 2，范围 [1,5]；容量类失败计数到该值置 capacity_blocked）
- `recover_attempt_seq`（整数文本；每次 RecoverStore 尝试递增；txnId=`internal:recover:<epoch>:<seq>`）

### 2.2 `ctx_catalog.db` DDL

```sql
CREATE TABLE catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE conversation_tombstones (
  conv_id TEXT PRIMARY KEY,
  store_name TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('deleting','erased')),
  erase_id TEXT NOT NULL,
  erase_epoch INTEGER NOT NULL,
  scope TEXT NOT NULL CHECK (scope IN ('conversation','branch')),
  reason TEXT,
  manifest_json TEXT NOT NULL,
  requested_at INTEGER NOT NULL,
  completed_at INTEGER
);
```

`manifest_json` 只含数量/字节/策略/审计缺口（auditGap 或 tombstone）/涉及派生副本类别，不含对话正文、摘要或引用原文。

---

## 3. 状态枚举与转换图

### 3.1 attempt

| from | 事件/命令 | to |
| --- | --- | --- |
| (none) | PrepareSampling（turn）/ 需要压缩（compaction） | prepared |
| prepared | SendArmed | armed |
| prepared | CancelRun / RollbackTo / RecoverySweep | cancelled_pre_send |
| prepared | FailAttempt(pre_send) | failed_pre_send |
| armed | CompleteAttempt(turn) | completed |
| armed | RecordCompactionOutput(valid) | completed |
| armed | RecordCompactionOutput(invalid) | failed_validation |
| armed | FailAttempt(pre_send) | failed_pre_send |
| armed | FailAttempt(response) | failed_response |
| armed | FailAttempt(unknown) | delivery_unknown |
| armed | CancelRun / RollbackTo | cancelled_unknown |
| armed（compaction） | CancelCompaction / RollbackTo | cancelled_unknown（job failed/cancelled） |
| armed（compaction） | RecordCompactionOutput 但 base CAS 失败 | rejected（job stale） |
| delivery_unknown / cancelled_unknown | ResolveDeliveryUnknown(abandon) | abandoned |
| delivery_unknown / cancelled_unknown | ResolveDeliveryUnknown(retry_consent) | abandoned(resolution=retry_consented) |
| completed | 重复 CompleteAttempt 同 responseHash | 幂等（不变） |
| 任意非 armed | 晚到响应（CompleteAttempt） | 不变；只写 late_response 事件审计 |
| failed_validation / rejected / failed_* / abandoned | 终态 | 终态 |

不存在的转换（必须拒绝并回滚）：
- prepared → completed / delivery_unknown；
- armed → prepared；
- completed → 任意；delivery_unknown → armed / completed；
- **任何时候 attempt 非 armed 不得产生 assistant 历史项**（除既有项；重复幂等返回）。

### 3.2 tool_call

| from | 命令/事件 | to |
| --- | --- | --- |
| (none) | CompleteAttempt 创建 | pending |
| pending | BeginToolExecution | executing |
| pending | CancelRun / RollbackTo / RecoverySweep | aborted |
| executing | RecordToolResult | completed |
| executing | CancelRun / RollbackTo（intent=read_only） | aborted |
| executing | CancelRun / RollbackTo（intent≠read_only） | unknown |
| executing | RecoverySweep（intent=read_only） | aborted |
| executing | RecoverySweep（intent≠read_only） | unknown |
| unknown | ResolveToolOutcome(success/failure) | completed（resolved_by=user） |
| unknown | ResolveToolOutcome(abandoned) | aborted |
| completed / aborted | 重复 RecordToolResult 同 result_hash | 幂等（不变）；不同 hash 拒绝记录冲突审计（不变） |

`command` 校验：tool state=executing 才能 RecordToolResult；unknown 只能 ResolveToolOutcome；pending 不可直接 completed。

### 3.3 tool_batch

- 创建于 assistant 响应事务（state=open）。
- 封口条件：所有 call state ∈ {completed, aborted}（无 pending/executing/unknown）。封口在让最后一个 call 进入 terminal 的同一事务中自动完成（SealToolBatch）。
- 封口后 batch state=sealed；禁止再改 call，禁止再追加结果；拒绝对 sealed batch 的 BeginToolExecution/RecordToolResult（除幂等返回）。

### 3.4 compaction_job

- `running`（创建）→ `installed`（RecordCompactionOutput 校验通过且 CAS 成功）。
- `running` → `failed`（传输失败、校验失败、assessment 失败、超重试上限保持失败）。
- `running` → `cancelled`（CancelCompaction / CancelRun? / rollback）；`running` → `stale`（安装时 base CAS 失败）。
- 终态不可变。

### 3.5 branch / input / conversation

- branch：新 branch active；原 active 在 RollbackTo 中变 archived（terminal）；archived 不可再 active。
- input：accepted → materialized（PrepareSampling）或 cancelled（CancelInput）；materialized/cancelled 终态。
- conversation_state.compact_requested/force_compact/compact_blocked/fail_count 由各命令按下面表格维护。

---

## 4. 命令规格（转移表）

记 `CS = conversation_state`（单行 id=1），`B = 当前 active branch`，`V = CommittedView`。所有事务末尾都执行：
`UPDATE conversation_state SET state_version = state_version + 1, updated_at = ? WHERE id = 1 AND state_version = :prev`（0 行 → 回滚 `STATE_CONFLICT`）。
下述“events”均同事务插入 `events(type, payload_json)`；所有命令写 `txn_ledger`。

### 4.1 AcceptInput

输入：`{clientMessageId, kind, payload: PreparedPayload}`（**不接受调用方 inputId**；inputId 由 txnId 确定性派生）；pre：业务幂等最先：`clientMessageId` 已存在则 payload hash 相同 → replayed 返回原 inputId（effects=[]），不同 → CLIENT_MESSAGE_CONFLICT（独立审计事务）；否则 `CS.status='active'`。
SQL：
1. INSERT payloads (id, kind, storage, text_body/blob_body/external_path, content_hash, size_bytes, preview, created_txn, created_at)。若 external：INSERT blob_files(path, payload_id, 'referenced', ...)。
2. seq = meta.next_input_seq；INSERT inputs(id, client_message_id, kind, payload_id, state='accepted', accepted_seq=seq, created_txn, created_at)。
3. UPDATE meta SET value=seq+1 WHERE key='next_input_seq'。
后置：input accepted 一次、payload 单份；返回 `{inputId, acceptedSeq}`。effects：UI 订阅刷新。
不变量：INV-M2、INV-B2(审计)、INV-C1/3。

### 4.2 CancelInput

输入 `{inputId}`；pre：input 存在且 `state='accepted'`（materialized → `ALREADY_MATERIALIZED`；cancelled → 幂等返回）。
SQL：`UPDATE inputs SET state='cancelled' WHERE id=? AND state='accepted'`（assert changes=1）。
后置：pending 不再计入；历史不变。

### 4.3 BeginRun

输入 `{runId}`；pre：`CS.status='active'`、`CS.active_run_id IS NULL`；无任何 `attempts.state IN ('prepared','armed','delivery_unknown','cancelled_unknown') AND kind='turn'`；无 `tool_batches.state='open'`；无 `tool_calls.state IN ('pending','executing','unknown')`（由前两者隐含，仍需断言）；无 `compaction_jobs.state='running'`；无 `compact_blocked=1`（若 compact_blocked，先 RequestCompaction retry）；**存在可做工作**：有 pending accepted 输入，或 active branch head 项 kind ∈ {user_message, tool_result}；否则返回 `NO_WORK`（不写状态）。
SQL：`UPDATE conversation_state SET active_run_id=:runId, run_generation=run_generation+1 WHERE id=1 AND active_run_id IS NULL AND state_version=:prev`（assert 1）。
后置：run_generation 单调+1；返回 `{runId, generation}`。

### 4.4 PrepareSampling

输入 `{options: SamplingOptions}`（options 由 orchestrator 提供；归一化与 defaults 按 `design/29 §1-§2`：Turn 分支不做 handoff-fit 校验；只有 needsCompact 建 job 时归一化 compaction options 并可能 E_OPTIONS_COMPACTION）。pre：`CS.status='active'`；`HasUnresolvedTurnDelivery == false`（kind='turn' 且 state IN ('prepared','armed','delivery_unknown','cancelled_unknown') 不存在）；`NoOpenWork == false`（无 open batch、无 tool_calls IN ('pending','executing','unknown')）；无 running compaction job。若 `compact_blocked=1` → 返回 `BLOCKED_COMPACTION_FAILED`；若 `capacity_blocked=1` 且 needsCompact → 返回 `BLOCKED_CAPACITY_RETRY_NEEDED`（均只读返回不写状态/不写 ledger）。**compaction kind 的 unknown 不阻塞**。

设 `B=active branch`，`M=current manifest`（可空），`covered= M? M.covered_through_seq : 0`，`head=B.head_seq`，`pending = inputs where state='accepted' order by accepted_seq`。

**分支 1：需要压缩**（`needsCompact = compact_requested==1 OR (active_run!=null AND (force_compact==1 OR estimateProjectionUpperBound(...) > threshold))`）。**统一用 `>`；空闲且无 compact_requested 时绝不因 estimate 自动启动压缩**（返回 `NO_WORK`）。estimate 使用 `design/29 §4` 的字段级上界 `estimateProjectionUpperBound`（Prepare 不读文本）。
- **仅在本分支**做 compaction options 归一化（design/29 §2.1）并写入 `meta.compaction_max_attempts`/`meta.capacity_max_attempts`；Turn 分支绝不因 handoff-fit E_OPTIONS 被阻断。
- base 容量检查（design/29 §2.2）：读 base manifest→working_states 行是否存在及 `user_quote_tokens/host_tokens/model_tokens/total_tokens`；行缺失 → 只读 `PROJECTION_UNAVAILABLE` 错误；**仅当 `user_quote_tokens > userQuoteCap` 或 `user_quote_tokens + min(host_tokens, hostCap) > stateAlloc`** → 只读返回 `BLOCKED_STATE_CAPACITY`（不建 job、不写 ledger、不计次、不置 blocked、保留 flags）；host/model 超 cap 由 validator 退役/retire 处理，不在此硬阻塞。
- `safeCut = chooseSafeCut(V, B, options)`（design/24 冻结算法；必须 ≥covered+1、≤head、合法边界）。若不存在（safeCut≤covered）：
  - 若 `compact_requested=1 AND active_run IS NULL AND force_compact=0 AND estimate <= threshold`：清 `compact_requested`（写事务+event compaction_noop）并返回 `NO_WORK`；否则返回 `BLOCKED_BUDGET`（保留 flags；只读返回不写 ledger/state_version）。
- 创建：`jobId`、`attemptId`、`requestId`（均由 txnId 确定性派生）；job 行 `{state:'running', branch_id:B.id, base_manifest_id:M?.id, base_epoch:B.epoch, base_version:B.version, head_seq_at_start:head, covered_from_seq:covered+1, covered_through_seq:safeCut, attempt_id:attemptId, fail_count_before:CS.compact_fail_count, capacity_fail_before:CS.capacity_fail_count, options_json:归一化 limits/budgets/summaryProfile/promptVersion/promptHash/policyVersion, metrics_json:{before 估算...}, prompt_version, prompt_hash, ...}`；attempt 行 `{kind:'compaction', state:'prepared', job_id:jobId, branch_id:B.id, branch_epoch:B.epoch, manifest_id:M?.id, head_seq:head, provider/model/protocol=归一化 summaryProfile, request_meta_json:{safeCut, covered, estimatorVersion, summaryProfile, limits...}}`；`meta.next_manifest_seq` 不变（安装时分配）。`options_json` 固化后 validator 只从 job 读取 limits/budgets，不接受调用方重传不同 options。
- **不物化 pending 输入、不改历史、不改 branches**。返回 `COMPACTION_REQUIRED{jobId, attemptId, summaryPromptSpec}`。
- 并发：唯一部分索引 `idx_jobs_one_running` + reducer 断言。

**分支 2：不压缩**：
- 若 `CS.active_run_id IS NULL`：若 `compact_requested=1`（仅当 estimate≤threshold/force=0 才可能到达此分支）→ 清 flag 后 `NO_WORK`；否则 `NO_WORK`（只读返回，不写 ledger）。
- 确定需要采样：active_run 存在且（`head` 项为 user_message 或 tool_result，或 pending 非空）。若 pending 为空且最后项为 assistant_message 且无 open batch → 没有可回答内容，返回 `NO_WORK`（不状态变化；orchestrator 应结束/重建 run）。
- 预算：`estimateProjectionUpperBound(...) ≤ threshold`（分支条件保证；使用 design/29 §4 上界）。若不满足 → `BLOCKED_BUDGET`；小窗口/大 tool schema 的普通 turn 仅受本条件与 Arm 硬门约束，不受 compaction handoff-fit 影响。
- 物化全部 pending（按 accepted_seq）：对每条：itemId=确定性派生 id(txnId,'item',i)；payload_id=input.payload_id；INSERT items(id,'user_message',payload_id, meta={v:1,inputId,sourceKind: input.kind}, created_txn, now)；在 branch 追加：`seq=B.head_seq+1+i`；INSERT branch_items；UPDATE inputs SET state='materialized', materialized_branch_id=B.id, materialized_item_id=itemId, materialized_seq=seq WHERE id=? AND state='accepted'（assert 1 每条）。
- 更新 `branch.head_seq = head + pending.length`、`branch.version = B.version + 1`（CAS `WHERE id=? AND version=B.version`；assert 1）。
- 创建 turn attempt：`{kind:'turn', state:'prepared', branch_id:B.id, run_id:CS.active_run_id, branch_epoch:B.epoch, manifest_id:M?.id, head_seq:newHead, materialized_input_ids_json:[...], provider/model/protocol/options, request_meta_json:{estimatorVersion, modelProfile:{provider,model,protocol,contextWindowTokens,maxOutputTokens,safetyTokens,autoCompactRatio}, estimatedPromptTokens, sectionBreakdown, thresholdTokens, pendingCount}}`。
- 返回 `REQUEST_PLAN{attemptId, projection: HistoryProjection, options}`（projection 定义见 design/24；含 payload 引用，模型文本由 orchestrator 读取外部 payload 后构建）。
- 后置：pending 全部 materialized；attempt prepared 恰好一个；INV-M1..4、INV-A1。

### 4.5 SendArmed（ArmAttempt）

输入 `{attemptId, wireHash, semanticHash, armMeta:{sectionBreakdown,prefixFingerprint,promptVersion?,promptHash?,usageExtra?}, actualEstimatedPromptTokens, actualBodyBytes}`（actual 值由 orchestrator 构造 FinalEmission 后按同一 estimatorVersion 估算；`armMeta` 写入 `attempts.arm_meta_json`，**不覆盖 Prepare 写入的 `request_meta_json`**）。
pre：attempt 存在（业务幂等最先检查）：若 `state='armed'` 且 wire_hash/semantic_hash 相同 → `replayed:true,effects:[]` 返回；若 armed 但 hash 不同 → `ARMED_CONFLICT`（审计事务）；否则必须 `state='prepared'`（非 prepared → NOT_PREPARED/审计）。**不得对已终态/非 prepared 派发 effects**。
- **预算硬门**：按 attempt.kind 取已记录 profile：turn 用 `request_meta_json.modelProfile`；compaction 用 `request_meta_json.summaryProfile`（含 summaryContextWindowTokens/summaryMaxOutputTokens/safetyTokens）。要求 `actualEstimatedPromptTokens + maxOutput + safetyTokens <= window`；否则返回 `ARM_BUDGET_EXCEEDED`，attempt 保持 prepared（orchestrator 调用 `FailAttempt(failureClass='pre_send')` 走 4.2 失败路径，不发送）。
- turn：`CS.active_run_id == attempt.run_id`；`B.state='active'`；`B.epoch == attempt.branch_epoch`；`B.current_manifest_id == attempt.manifest_id`（含 null 相等）；`B.head_seq == attempt.head_seq`；`CS.status='active'`。
- compaction：job 存在 `state='running' AND attempt_id=attemptId`；`B.state='active'`；`B.epoch==job.base_epoch`；`B.current_manifest_id==job.base_manifest_id`；`B.head_seq==job.head_seq_at_start`。
SQL：`UPDATE attempts SET state='armed', wire_hash=?, semantic_hash=?, arm_meta_json=?, armed_at=? WHERE id=? AND state='prepared'`（assert 1；arm_meta_json 内含 actualEstimatedPromptTokens/actualBodyBytes 供审计）。
后置：armed；返回 `{attemptId}`（首次 committed 的 prepared→armed transition 产生 `effects:[SendRequest(attempt)]`；重放/幂等返回 effects=[]）。orchestrator 发送 Arm 绑定的 FinalEmission 字节，不 re-serialize。**未 armed 前不得发送**（INV-A3）。

### 4.6 CompleteAttempt（turn）

输入 `{attemptId, responseId, responseHash, responsePayload: PreparedPayload, reasoningPayload?: PreparedPayload, toolCalls?: [{callId,name,argsPayload,intent}], usage?: {...}, durationMs}`。
pre（**业务幂等最先检查**，先于 armed/归属检查）：
- attempt 存在且 `kind='turn'`；
- 若 `state='completed'` 且 `response_hash == responseHash` → `replayed:true,effects:[]` 返回既有结果（不重复记账/不追加/不写 ledger/events/state_version）；若 completed 不同 hash → 业务 rollback + **独立审计事务** + `RESPONSE_CONFLICT`（不覆盖）；
- 若 `state != 'armed'` 且非 completed（cancelled_unknown/delivery_unknown/abandoned/failed_*）→ **独立 late_response 审计事务**（ledger+event，可选存 payload；不改 attempts/历史/水位），返回 `LATE_RESPONSE`（effects=[]）；
- 若 armed：`CS.active_run_id == attempt.run_id`；`B.state='active'`；`B.epoch == attempt.branch_epoch`；`B.current_manifest_id == attempt.manifest_id`；`B.head_seq == attempt.head_seq`；否则业务 rollback + 独立审计事务 + `OWNERSHIP_LOST`。
SQL（同事务）：
1. INSERT payloads（response text；reasoning 若有；args payloads），external 写 blob_files。
2. meta = `{v:1, attemptId, responseId, model, provider, protocol, reasoningBinding:{granularity, hash}|null, reasoningPayloadId?, toolCalls?:[{callId,name,argsPayloadId,intent}]}`；INSERT items(assistant_message, payload=responsePayload.id, meta_json)；`seq = B.head_seq+1`；INSERT branch_items；UPDATE branches SET head_seq=seq, version=version+1, delivered_seq=MAX(delivered_seq, attempt.head_seq) WHERE id=B.id AND version=B.version AND epoch=B.epoch AND head_seq=attempt.head_seq（assert 1）。注：delivered 覆盖的是本次请求包含的历史（attempt.head_seq），不包含新 assistant 项本身；由下一次成功响应覆盖。
3. 若 toolCalls 非空：`batchId=ids.new('batch')`；INSERT tool_batches(id,branch_id,attempt_id,run_id,assistant_item_id,state='open',call_count=N,...)；对每个 call ordinal 0..N-1 INSERT tool_calls(batch_id,call_id,ordinal,branch_id,tool_name,args_payload_id,intent,state='pending',created_txn,...)。校验 callId 批内唯一、N≥1、intent 合法；缺失 intent 默认 `unknown_side_effect`（由 adapter 补）。
4. `UPDATE attempts SET state='completed', response_id=?, response_hash=?, response_payload_id=?, usage_*=?, cost_micros=?, price_version=?, duration_ms=?, finished_at=? WHERE id=? AND state='armed'`（assert 1）。
5. 若无 toolCalls：`UPDATE conversation_state SET active_run_id=NULL WHERE id=1 AND active_run_id=attempt.run_id`（assert 1）；events `run_completed`。
6. events `attempt_completed` / `tool_batch_opened`（若有）。
后置：attempt completed；assistant item 恰一份；若有 calls，batch open 且全部 pending；无 calls 时 run 结束。
effects（仅首次 committed transition 派发）：若有 batch → `StartToolCalls(batchId)`；否则 `RunCompleted` + UI 更新；任何重放/迟到返回 effects=[]。

### 4.7 FailAttempt（turn 或 compaction）

输入 `{attemptId, failureClass:'pre_send'|'response'|'unknown', errorClass, errorCode?, errorMessage?, usage?, cost?, durationMs?, contextOverflow?:boolean}`。
pre（按 `design/27 §4.2`）：幂等键 `(attemptId, failureClass, errorClass, errorCode, contextOverflow)` 最先检查；已终态同签名 → replayed（effects=[]）；不同签名 → 独立审计事务 + LATE/CONFLICT。`failureClass='pre_send'` 允许 `state IN ('prepared','armed')`（prepared 确定未发）→ failed_pre_send；`failureClass='response'/'unknown'` 要求 `state='armed'` → failed_response/delivery_unknown。非 armed 的 response/unknown → 审计返回；不存在 `summary_delivery_unknown` 状态。
新状态：`pre_send→failed_pre_send`；`response→failed_response`；`unknown→delivery_unknown`。
SQL（同事务）：
1. UPDATE attempts SET state=新状态, error_class=?, error_code=?, error_message=?, usage/cost/duration, finished_at=? WHERE id=? AND state=:oldState（pre_send: oldState IN ('prepared','armed')；response/unknown: oldState='armed'；assert 1）。
2. 若 `kind='turn'`：UPDATE conversation_state SET active_run_id=NULL, force_compact=(force_compact OR contextOverflow) WHERE id=1 AND active_run_id=attempt.run_id（assert 1；若 contextOverflow 为真）。若 compaction：UPDATE compaction_jobs SET state='failed', error_class=?, error_message=?, metrics_json=?, finished_at=? WHERE id=job AND state='running'（assert 1；metrics 按 design/28 §8 含 before/install=false/reason/retryCount）；**计次规则按 design/28 §8**：prepared 的 pre_send（未发送）→不递增 compact_fail_count；armed 的传输失败/response/unknown → `CS.compact_fail_count = job.fail_count_before + 1`，达到 meta.compaction_max_attempts → `CS.compact_blocked=1`；保留 compact_requested/force_compact 供下次 Prepare 重试。**compaction 失败不改变 active_run_id**。
3. 失败不推进 delivered_seq、不追加历史、不改 pending 输入。
events `attempt_failed`（kind, state, error）。
effects：UI 错误/状态；若 contextOverflow → orchestrator 可重启新 run→Prepare；若 unknown → 阻塞，UI 显示裁决入口。

### 4.8 ResolveDeliveryUnknown

输入 `{attemptId, action:'abandon'|'retry_consent', note?, userId?}`；pre（幂等最先，design/27 §1.3）：attempt 已 `state='abandoned'` 且 `resolution==action` → `replayed:true,effects:[]` 返回；已 abandoned 但不同 resolution → 独立审计事务 + `ALREADY_RESOLVED`（不覆盖）；否则须 `state IN ('delivery_unknown','cancelled_unknown')`（否则 `NOT_UNKNOWN`）；kind 任意（turn 或 compaction；compaction unknown 也需显式裁决清理审计）。
SQL：`UPDATE attempts SET state='abandoned', resolution=?, finished_at=? WHERE id=? AND state IN ('delivery_unknown','cancelled_unknown')`（assert 1；note 仅写 event payload，不拼接到 error_message）。events `delivery_unknown_resolved`。不修改历史/delivered_seq；不自动创建新 attempt；不创建新 unknown。
effects：若 `retry_consent` → orchestrator 可 BeginRun + PrepareSampling（新 attempt）；`abandon` → UI 允许继续。

### 4.9 CancelRun

输入 `{reason?}`；pre：`CS.active_run_id IS NOT NULL` 或存在 turn attempt `state IN ('prepared','armed')` 或存在 `compaction_jobs.state='running'`（否则只读返回 `NO_ACTIVE_RUN`，不写 ledger；空闲手动压缩可用 CancelRun 或 CancelCompaction 取消）。
SQL（同事务，按顺序）：
1. turn attempts：prepared→cancelled_pre_send（finished_at）；armed→cancelled_unknown（error_class='cancelled'）；`UPDATE ... WHERE id=? AND state=...`（assert 1）。（若 attempt 属于旧 run? active run 只一个；处理所有 prepared/armed turn attempts 保险。）
2. 所有 `tool_batches.state='open'`：对其 calls：pending→aborted(reason='user_cancelled'，result_status='aborted_user_cancelled'，result payload 确定性创建，finished)；executing 且 intent='read_only'→aborted(reason='readonly_interrupted'，status='aborted_readonly_interrupted')；executing 其他→unknown(resolved_by=null，finished)；completed 保持。然后若 batch 无 pending/executing/unknown（全 completed/aborted）→ 封口（§4.12 的 seal 逻辑）。
3. 任何 running compaction job（如有）：job→cancelled，metrics_json（design/28 §8：before/installed=false/reason='cancelled'），finished；其 attempt：prepared→cancelled_pre_send；armed→cancelled_unknown（kind=compaction，不阻塞常规采样）；**清 compact_requested+force_compact；不碰 compact_blocked/fail_count**。
4. `UPDATE conversation_state SET active_run_id=NULL, compact_requested=0, force_compact=0 WHERE id=1 AND state_version=:prev`（assert 1；不强制 active_run_id=:runId，因为 prepared attempt 场景/规范化由前置断言保证；若 runId 非空则必须与 active_run_id 匹配）。
events `run_cancelled` + 明细；返回 cancel 摘要（unknown attempts/calls 列表）。
后置：无 prepared/armed turn attempt；unknown 仍阻塞；aborted 结果确定性；若 open batch 全 terminal 已封口。

### 4.10 RollbackTo

输入 `{forkSeq, reason?}`。
pre：`forkSeq ≥ 0 ∧ forkSeq ≤ B.head_seq`；合法边界：`forkSeq==0` 或 seq=forkSeq 的项：
- kind='user_message'；或
- kind='assistant_message' 且 meta.toolCalls 不存在/为空；或
- kind='tool_result' 且 meta.ordinal == (该 batch 的 call_count-1)（完整批次末尾）。
（实现上可直接查 item meta + tool_batches.call_count；不满足 → `ILLEGAL_FORK_BOUNDARY`。）
SQL（单事务全有全无）：
1. 若存在 active run/prepared/armed turn attempt/运行中 job/open batch：执行与 CancelRun 等价的取消子程序（§4.9 步骤 1-3），但**不清 compact_requested 等由步骤 4 统一处理**；armed turn attempt→cancelled_unknown 留在旧 branch；这可能在 rollback 后继续阻塞新 branch 采样直到用户裁决（INV-D2）。
2. 继承 manifest：`inherit = B.current_manifest_id 且 manifest.covered_through_seq ≤ forkSeq`（否则 null）。
3. `newBranchId = ids.new('branch')`；INSERT branches(id=newBranchId, parent_branch_id=B.id, lineage_id=B.lineage_id, fork_seq=forkSeq, head_seq=forkSeq, version=0, epoch=1, current_manifest_id=inherit, delivered_seq=0, state='active', created_at, archived_at=NULL)。
4. 逐条复制：对 view 中 branch B 的 seq 1..forkSeq，逐条 `INSERT INTO branch_items(branch_id,seq,item_id) VALUES(newBranchId, seq, itemId)`；随后同事务 `querySql SELECT COUNT(*) FROM branch_items WHERE branch_id=?`（读完立即 close）断言 == forkSeq（INSERT 返回 rowid 不能作行数校验；不使用 INSERT…SELECT）。
5. `UPDATE branches SET state='archived', version=version+1, archived_at=? WHERE id=B.id AND state='active' AND version=B.version`（assert 1）。
6. `UPDATE conversation_state SET active_branch_id=newBranchId, active_run_id=NULL, run_generation=run_generation+1, compact_requested=0, force_compact=0, compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0 WHERE id=1 AND state_version=:prev`（assert 1）。
events `rollback_applied`（old/new branch, forkSeq, inherited manifest, cancelled/unknown 清单, reason）。
后置：旧 branch 归档（仅允许为封闭其 open tool batch 而受控追加 tool_result，前缀 1..forkSeq 不可变；其它命令禁写）；新 branch 前缀同一 item id；fork 蓝图有效；未知仍阻塞；新 branch delivered_seq=0（首次成功 turn attempt 覆盖时推进）。
effects：UI 更新历史/提示副作用不回滚。

### 4.11 工具命令

**BeginToolExecution** `{batchId, callIds[]}`：
pre：batch open；每个 callId ∈ batch 且 `state='pending'`；callIds 非空且无重复（可分批开始）。
SQL：`UPDATE tool_calls SET state='executing', started_txn=?, started_at=? WHERE batch_id=? AND call_id=? AND state='pending'`（每个 assert 1）；events `tool_calls_started`。effects：无（orchestrator 在 commit 后执行工具）。

**RecordToolResult** `{batchId, callId, resultPayload: PreparedPayload, fullResultPayload?: PreparedPayload, resultHash, isError, meta}`：
pre（**幂等检查最先**，batch 是否 sealed 不影响幂等可达）：call 存在；若 call.state ∈ {completed, aborted}（含 batch 已 sealed）：
  - `result_hash == resultHash` → `replayed:true,effects:[]` 返回（不追加/不改/不写 ledger）；否则业务 rollback + 独立审计事务 + `RESULT_CONFLICT`（不覆盖）。
  - 否则 batch 必须 open 且 call.state='executing'，否则只读返回 `NOT_EXECUTING`/`BATCH_SEALED`（不写 ledger）。
SQL（同事务）：
1. INSERT payloads（visible result；full external payload 若提供）；external blob_files。
2. `UPDATE tool_calls SET state='completed', result_payload_id=?, full_result_payload_id=?, result_meta_json=?, result_hash=?, result_status=?, resolved_by='host', finished_txn=?, finished_at=? WHERE batch_id=? AND call_id=? AND state='executing'`（assert 1）。
3. 若 batch 所有 calls 均 terminal（completed/aborted）→ 封口子程序。
events `tool_result_recorded`（+sealed）。effects（仅首次 committed）：若本次使 batch 封口且 CS.active_run 非空且 run 仍属该 batch → `SamplingAvailable`；UI。重放 effects=[]。

**StopToolExecution?** 不需要。

**ResolveToolOutcome** `{batchId, callId, outcome:'success'|'failure'|'abandoned', resultPayload, note?}`：
pre（按 `design/27 §1.3`）：幂等键 `(batchId,callId,outcome,resultHash)` 最先检查：call 已 resolved_by='user' 且同 outcome/result_hash → `replayed:true,effects:[]`；已 resolved 但不同 → 独立审计事务 + `ALREADY_RESOLVED`。否则 batch open 且 call.state='unknown'。
SQL：INSERT payload；`UPDATE tool_calls SET state = (outcome=='abandoned'?'aborted':'completed'), result_payload_id=?, result_hash=?, result_status=(success?'unknown_resolved_success':failure?'unknown_resolved_failure':'unknown_resolved_abandoned'), resolved_by='user', finished_txn=?, finished_at=? WHERE batch_id=? AND call_id=? AND state='unknown'`（assert 1）；若全 terminal → 封口。events。

**封口子程序 SealToolBatch(batchId)**（同事务，仅当无 pending/executing/unknown）：
- 取 calls ORDER BY ordinal；对每个：itemId=ids.new('item')；meta={v:1,batchId,callId,ordinal,status:call.state,resultStatus,resolvedBy,fullResultPayloadId?}；INSERT items(kind='tool_result', payload_id=call.result_payload_id, meta_json)；seq=branch.head_seq+1；INSERT branch_items；branch head_seq=seq。
- 全部插入后 `UPDATE branches SET head_seq=:newHead, version=version+1 WHERE id=batch.branch_id AND version=:prevVersion`（assert 1）。注意：batch 的 branch 可能是 archived（旧 branch 上未决批次）：仍追加到该 branch 的历史，更新其 head_seq/version；这不改变 active branch/new branch。
- `UPDATE tool_batches SET state='sealed', sealed_txn=?, sealed_at=? WHERE id=? AND state='open'`（assert 1）；event `tool_batch_sealed`。
- 校验：新追加 seq 与当前 batch.branch_id head_seq 连续；若 branch 在等待并发写不可能（单 actor）。
- 结果 payload：completed 用 call.result_payload_id；aborted 用确定性 aborted payload（reason 文本）；unknown 不可能封口（无 unknown）。
- 不更新 delivered_seq（tool 结果不推进投递水位；下一次成功响应会覆盖它们）。

### 4.12 RequestCompaction / RetryCompaction

`RequestCompaction {mode:'manual'|'retry'}`：
pre：`status='active'`；manual 在 `compact_blocked=1` 时只读返回 `BLOCKED_COMPACTION_FAILED`（不写状态），不期望实际执行；retry 要求无 running compaction job 且无 prepared/armed compaction attempt。
- manual：设置 compact_requested=1（可接受于 active run 中/prepared/armed turn attempt 期间，作为下次安全点请求；不中断当前请求）。
- retry：清 `compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0`，设 `compact_requested=1`（用户显式重试）。
events（result/event 含设置后的 flags）。

### 4.13 RecordCompactionOutput

输入 `{jobId, attemptId, rawOutputPayload: PreparedPayload, responseHash: string, usage?, durationMs?, responseId?}`（`responseHash` 强制 = sha256Hex(rawOutputPayload 的字节)；不接受调用方预解析 candidateJson 替代 raw）。
**本节按 `design/27 §4.2` 执行**；validator 只从 `job.options_json` 读取归一化 limits/budgets/summaryProfile/promptVersion/promptHash，不信任调用方重传 options。
pre（**幂等检查最先于 job.state 检查**）：attempt 存在且 kind='compaction'；若 `state='completed' AND response_hash==responseHash` 或 `state='failed_validation' AND response_hash==responseHash` 或 `state='rejected' AND response_hash==responseHash`（即使 job 已终态）→ `replayed:true,effects:[]` 返回该次结果；若已记录 response_hash 但不同 → 业务 rollback + 独立审计事务 + `CONFLICT`。否则要求 job 存在 `state='running'` 且 `job.attempt_id=attemptId`，且 attempt 必须 `state='armed'`：
  - 若 `state='prepared'` → `NOT_ARMED`（记录审计事件，不改状态；summary 响应在发送前到达是协议错误）；
  - 若 terminal（cancelled_unknown/delivery_unknown/failed_*/rejected/abandoned）→ 写 late_response 审计事件，返回 `LATE_RESPONSE`（不改历史/manifest/job）；
  - 若 job 已终态（failed/cancelled/stale）→ 记录审计事件返回 `JOB_TERMINAL`。
- 校验 base（与校验/安装同一写事务）：job.branch active 且 `B.epoch==job.base_epoch` 且 `B.head_seq==job.head_seq_at_start` 且 `B.current_manifest_id==job.base_manifest_id`。若不符：事务内 `attempt.state='rejected'`、`response_hash=responseHash`、`response_payload_id=rawPayload`、job.state='stale'、finished、event `compaction_stale`、写 job.metrics；返回 `STALE`（不安装 WorkingState/manifest；raw output payload 保留审计）。
- 否则运行纯同步校验器 `validateCompactionCandidate(rawText, V, job, preloadedText)`（design/24 + design/28 §1-§5 + design/29 §2-§4 冻结规则；预加载在事务前完成，见 design/29 §5）。校验结果含 `reasons[]`、`workingStateSnapshot`（canonical JSON + stateHash）、`retainedSeqs[]`、`summaryText`、`metrics`、四类 token 计数（写入 working_states 新列）。
- 校验失败（design/28 §8 + design/29 §2.3）：事务内 INSERT raw payload（审计）；`UPDATE attempts SET state='failed_validation', response_id=?, response_hash=?, response_payload_id=?, error_class=?, error_message=?, finished_at=? WHERE id AND state='armed'`（assert 1）；`UPDATE compaction_jobs SET state='failed', validation_json=?, metrics_json=?, error_class=?, error_message=?, finished_at=? WHERE id AND state='running'`（assert 1）。**若错误集合全为容量类 {E_OVER_BUDGET,E_STATE_CAPACITY,E_TOO_LARGE} → error_class='capacity'、不递增 compact_fail_count/不置 compact_blocked，但 `CS.capacity_fail_count = job.capacity_fail_before + 1`（job 创建时记录），达到 meta.capacity_max_attempts → `CS.capacity_blocked=1`；保留 flags；返回 `CAPACITY_REJECTED`**（orchestrator 不得自动重试）。否则 error_class='validation'，`CS.compact_fail_count = job.fail_count_before+1`，若 `>= meta.compaction_max_attempts` → `compact_blocked=1`；events `compaction_failed_validation`；返回 `INVALID{reasons}`。
- 校验通过：事务内：
  1. INSERT payloads（working_state snapshot JSON、summary text、raw output optional）；INSERT working_states(id, branch_id=B.id, created_by_job_id=jobId, parent_state_id = base manifest? base manifest.working_state_id : NULL, version = parent version+1 or 1, payload_id, state_hash, **user_quote_tokens=validator 四列计数, host_tokens, model_tokens, total_tokens**, created_txn, now)。
  2. manifestId=ids.new('manifest'); manifestSeq=meta.next_manifest_seq; INSERT manifests(id, seq, branch_id=B.id, parent_manifest_id=job.base_manifest_id, covered_through_seq=job.covered_through_seq, working_state_id, summary_payload_id, retained_item_seqs_json, compaction_job_id=jobId, summary_model, summary_provider, quality='faithful', metrics_json, created_txn, now)；meta.next_manifest_seq++。
  3. `UPDATE branches SET current_manifest_id=manifestId, version=version+1 WHERE id=B.id AND version=B.version AND epoch=B.epoch AND head_seq=job.head_seq_at_start AND current_manifest_id IS job.base_manifest_id`（assert 1；null 比较用 `IS`）。
  4. `UPDATE attempts SET state='completed', response_id=?, response_hash=?, response_payload_id=?, usage/cost/duration, finished_at=? WHERE id=? AND state='armed'`（assert 1）。
  5. `UPDATE compaction_jobs SET state='installed', candidate_payload_id=workingStatePayloadId, validation_json=..., metrics_json=..., retained_seqs_json=?, finished_at=? WHERE id=? AND state='running'`（assert 1）。
  6. `UPDATE conversation_state SET compact_requested=0, force_compact=0, compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0 WHERE id=1`（CAS state_version）。
  注：SendArmed 将 promptVersion/promptHash/实际 summary prompt 估算写入 `attempts.arm_meta_json`（不覆盖 request_meta_json）；job.options_json 在 Prepare 时固化 promptVersion/promptHash/limits/budgets/summaryProfile。
  7. events `compaction_installed`（含 before/after estimates, retainedSeqs, metrics, manifestId, jobId, model/usage/cost/duration）。
- 后置：历史与 pending 输入不变；branch.current_manifest 更新；旧 manifest/WorkingState 仍在；INV-K1..K6。
- **不把 summary 文本或 WorkingState 写入 items**；不推进 delivered_seq。

### 4.14 CancelCompaction

输入 `{jobId}`；pre job running；attempt prepared→cancelled_pre_send；armed→cancelled_unknown；job→cancelled + metrics_json（design/28 §8）；finished；`CS.compact_requested=0, force_compact=0`（clear; fail_count 不变）；events。

### 4.15 GC / 回收（RunGc）

输入 `{policyVersion}`。actor 基于 committed view 计算（按 `design/27 §5.1`）：
1. 根集合 = 由保留 owner 行经 `payload_refs` 引用到的 payload ids。任何写入/更新引用 payload 的业务行（items.payload_id + meta_json 的 reasoningPayloadId/toolCalls[].argsPayloadId/fullResultPayloadId；inputs.payload_id；tool_calls.args_payload_id/result_payload_id/full_result_payload_id；attempts.response_payload_id/request_meta/arm_meta 引用；compaction_jobs 候选/raw；manifests/working_states/summary/retained；payload 内部 full 引用）必须同事务维护 payload_refs 行（owner_table/owner_key/kind）；不变量测试扫描全部引用列/JSON 路径必须能匹配 refs 行。
2. 保留策略（v1）：历史 items、inputs、manifests/working_states、attempts、tool_calls（含 sealed args/full result）、jobs、所有被已安装 manifest/WorkingState 引用的 payload 默认保留；可回收 = `payloads` 中在 payload_refs 无任何引用的 payload（孤儿/未物化 cancelled 输入 payload 等）与 policy 明确允许退役的临时对象；**不删任何有 refs 的 payload**。
3. 同一写事务：先算最终集合（校验引用后）；INSERT gc_runs（base_state_version, policy_version, roots_json, closure_digest, deleted_json, bytes_freed, skipped_json, state='in_progress', created_txn, now）；逐条/≤200 分块参数化 DELETE FROM payloads WHERE id=?（空列表跳过）；对每个 external payload：UPDATE blob_files SET state='pending_delete' WHERE payload_id=? AND state='referenced'；DELETE 前若发现仍被引用→该 id 不删，加入 skipped_json；更新 gc_runs state='committed', completed_at。
4. events `gc_run`；effects：`UnlinkBlobs(paths)`；orchestrator/适配器提交后 unlink 文件，成功则发 `MarkBlobDeleted {paths}` 命令（UPDATE blob_files SET state='deleted', deleted_txn, deleted_at WHERE path IN (...) AND state='pending_delete'）；失败则留在 pending_delete，下次重试/启动重试（幂等）。孤儿 spill 文件（不在 blob_files 中且不在任何未完成 allocation 列表）由适配器在 GC 时扫描候选并报告，由命令记录后提交后才可 unlink。
5. 若闭包计算预算超限/有引用不确定/存储压力 → 不删，返回 skipped；events。payloads 本身无 DELETING 列（行直接删除）；外部文件状态机由 blob_files (referenced→pending_delete→deleted) 承担；设计22 的 payload 生命周期措辞以本条为准。

### 4.16 MarkBlobDeleted

输入 `{paths[]}`；pre：每个 path 存在且 blob_files.state='pending_delete'（若已 deleted 幂等；不存在 ignore/冲突审计）。SQL：UPDATE 各 path SET state='deleted', deleted_txn=?, deleted_at=?；events。

### 4.17 RecoverStore（启动/句柄重开内部命令）

输入 `{actorEpoch, preDigest?}`；在单事务内按固定顺序（所有 attempt 状态只能取 DDL 合法 11 个枚举；不存在 summary_delivery_unknown）：
1. `UPDATE attempts SET state='failed_pre_send', error_class='recovered_prepared', finished_at=? WHERE kind='turn' AND state='prepared'`（rowcount 记审计）；
   `UPDATE attempts SET state='delivery_unknown', error_class='recovered_armed', finished_at=? WHERE kind='turn' AND state='armed'`；
   compaction prepared → cancelled_pre_send；compaction armed → delivery_unknown（error_class='recovered_summary_unknown'；job 随后 failed；**不阻塞 turn Prepare/BeginRun**）。
2. jobs running→failed（finished_at；若来自 compaction prepared → error_class='recovered_prepared'，**不递增 compact_fail_count、不置 compact_blocked**，保留 compact_requested/force_compact；若 armed → error_class='recovered_summary_unknown'，按传输失败计次并可能 blocked；若 attempt 已终态则 error_class='recovered'）；**所有 job 终态写 metrics_json（design/28 §8；含 before/retryCount/installed=false/reason）**。若 job running 但 attempt 已终态 → job failed 对应。
3. tool calls：`pending→aborted`（result_status='aborted_not_started'，创建确定性 aborted payload，finished）；`executing AND intent='read_only'→aborted`（'aborted_readonly_interrupted'）；`executing AND intent!='read_only'→unknown`（finished，finished_txn）。
4. 对每个 open batch：若所有 calls terminal（completed/aborted，无 pending/executing/unknown）→ 封口子程序（按 ordinal 追加）；若有 unknown → 保留 open（阻塞）。
5. `UPDATE conversation_state SET active_run_id=NULL WHERE id=1`（保持 compact_requested/force_compact；仅 armed-summary-unknown 的 job 在失败步骤递增 `CS.compact_fail_count=job.fail_count_before+1`，达到 meta.compaction_max_attempts → `compact_blocked=1`；recovered_prepared 不递增）。
6. 汇总 actions（哪些 attempt/call/job 改变，schema 见 design/27 §5.5）写 recovery_runs（id, started_txn, actions_json≤16KiB, pre_digest, post_digest, actor_epoch, finished_at, created_at）+ events；actions 为空时不写 recovery_runs 行（幂等二次启动无新行）。
7. `meta.writer_epoch` 已由 actor 在打开时递增并记录（单独事务或同一恢复事务；保证先递增后 sweep）。
8. 第二次启动 sweep 无动作时不写任何行。
注意：RecoverStore 是特殊命令，不需调用方传 payload；aborted payload 用同步哈希生成。post_digest = 对 committed view 规范摘要（各表计数+关键状态 hash），重复启动可比对。

### 4.18 隐私擦除（跨 store，不在单会话事务内）

1. catalog 事务：INSERT/UPSERT? 不用 REPLACE：若不存在 INSERT conversation_tombstones(state='deleting', erase_id, erase_epoch, scope='conversation', manifest_json, requested_at)；若已存在 deleting → 续作；若已 erased → 幂等返回。
2. 冻结并关闭该会话 actor/store（若打开）；重试关闭失败→保持 deleting，下次启动续作。
3. 销毁 HUKS/Asset 中该会话密钥（若已销毁→记录）；删除 DB 文件、-wal/-shm、备份、spill 目录、应用派生索引/缓存（由上层 hook 清理或标记错误重试）。
4. catalog 事务：UPDATE state='erased', completed_at WHERE conv_id=? AND state='deleting'。
5. 启动扫描 catalog state='deleting' → 续作 2-4；旧备份恢复前校验 tombstone，禁止复活。
失败/不支持加密时不得转成 SQL DELETE 宣称完成（见 design/22 §13.2）。

---

## 5. 启动、迁移与视图加载

### 5.1 打开 store（每会话）

1. `StoreRegistry` 用 convId 取/生成 storeName（`ctx_<convId>.db`），从 KeyStore/HUKS 取每会话 key；若 catalog 中该 conv 为 deleting/erased → 拒绝打开（执行擦除续作/拒绝复活）。
2. `getRdbStore(config{name, securityLevel, encrypt:true, cryptoParam, allowRebuild:false})`。
3. 读取 `PRAGMA user_version`（或 `store.version`）+ `sqlite_master` 表集合（querySql，读完 close），三态判据（design/27 §5.3）：
   - 无任何表且 user_version=0：初始化——**逐条 execute** 每个 `CREATE TABLE IF NOT EXISTS`/`CREATE INDEX IF NOT EXISTS`（execute 不支持多语句）；随后（若 DDL-in-tx 真机支持，单事务；否则两阶段逐条提交）seed meta（仅当 meta 为空）+ 初始化 `writer_epoch=0`（design/28 §7；打开后 claim 事务递增为 1）+ 根 branch（id 由初始化 txnId 确定性派生，lineage_id=同 id, fork_seq=0, head_seq=0, version=0, epoch=1, state='active', delivered_seq=0）+ conversation_state(id=1, active_branch_id=根, state_version=0, ...) + 写 txn_ledger（txn_id='internal:init:1:<derived>', actor_epoch=0）/event + `execute('PRAGMA user_version = 1')`；commit。**DDL-in-tx 未真机验证（T16）；必须实现两阶段 fallback 与三态检测**。
   - 表全部存在且 user_version∈{0,1}：若 user_version=0 且 seed 完整 → 补写 user_version=1+meta.schema_version；若 seed 为空 → seed；若 user_version=1 且 seed 缺失 → 只读 `SCHEMA_PARTIAL`；若部分表存在/缺失 → 只读 `SCHEMA_PARTIAL`（不 CREATE、不重建、不修复）。
   - user_version>CURRENT 或 meta.schema_version 与 user_version 不一致 → 只读 `SCHEMA_MISMATCH`/只读（以 user_version 为主）；不写。
4. `quick_check`（可配置频率）；失败→storage_error 只读。
5. 抢占 writer_epoch：`UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='writer_epoch'`（无则 INSERT 1）；读新 epoch；写 event `writer_epoch_claimed`（txn_ledger）。
6. 加载 committed view（querySql 参数化分页，ResultSet finally close；大 payload 不预载文本，仅元数据；需要时 `loadText(payloadId)`）。
7. 执行 RecoverStore 命令（§4.17）；重新加载/应用视图；校验不变量（§6）。
8. 若恢复中出现 error/stale 数据违反不变量 → 进入只读错误态（不修复历史/不删数据），UI 显示诊断。

### 5.2 句柄失效/后台恢复

- 捕获 14800014/14800015/14800011/14800024/14800048 等：按 design/22 §11 + design/27 §2 冻结→关闭→重开→抢新 writer_epoch→**RecoverStore**→重建视图；此后才用 txn_ledger 回答是否已提交，**不重放 effects**（INV-C6）。
- 不得把锁/忙当业务失败重发；`uncertain` 状态不得派发任何 effects。
- 后台冻结前尽量用短时任务保护关键 DB 操作；不假设后台压缩继续。

### 5.3 CommittedView 结构（宿主模型/ArkTS 共用）

由表加载的纯对象：
```
{
  conversation: {...CS},
  meta: {writerEpoch, nextInputSeq, nextManifestSeq, compactionMaxAttempts},
  branches: Map<id,Branch>,
  items: Map<id,ItemMeta>,          // 不含大文本
  branchItems: Map<branchId, {seq,itemId}[]>,
  payloadMeta: Map<id,{kind,storage,contentHash,sizeBytes,externalPath,preview}>,
  inputs: Map<id,Input>,
  attempts: Map<id,Attempt>,
  jobs: Map<id,CompactionJob>,
  workingStates: Map<id,WorkingStateRow>,
  manifests: Map<id,Manifest>,
  toolBatches: Map<id,ToolBatch>,
  toolCalls: Map<batchId, Map<callId,ToolCall>>,
  blobFiles: Map<path,BlobFile>,
  payloadRefs: Map<payloadId, Array<{ownerTable:string, ownerKey:string, kind:string}>>,  // design/28 §6：GC 闭包与引用校验来源
  lastCommitSeq: number,
  stateDigest(): string
}
```
- reducer 只读 view + 命令 + ctx；输出 row ops 列表。
- 数据量：长任务 items 可达数千；宿主模型全内存；ArkTS 视图可按 branch 分页/惰性，但 reducer 依赖的索引（head、pending、open jobs/batches、attempts 状态）需常驻。

---

## 6. 不变量校验清单（启动/每事务/测试）

宿主模型在**每个事务前后**运行 `checkInvariants(view, db)`，失败即测试失败（不自动修复）：

1. CS 恰一行；active_branch 存在且 state='active'；其他 branch state='archived'（新分支唯一 active）。
2. 每个 branch `branch_items` 的 seq 恰为 1..head_seq 连续，无洞/重复；head_seq 与 items 数一致；所有 item_id 存在于 items。
3. item 不可变：payload 存在；kind∈枚举；`user_message` 必有 meta.inputId 对应 input.state='materialized' 且 materialized_branch/item/seq 一致；`tool_result` 必有 meta.batchId/callId 对应 call terminal 且属于 sealed batch；assistant 带 calls 时对应 batch 行存在（open 或 sealed），calls 集合与 batch tool_calls 一致。
4. fork 合法性：任何 branch 的 `branch_items` 前缀与 parent branch 在 seq<=fork_seq 完全相同（item ids 逐项相等）；fork_seq≤parent.head_seq；fork 点不含悬空 calls（fork_seq 指向的 item 若 assistant 带 calls → 非法）。
5. inputs：client_message_id 唯一；state materialized ⇒ materialized item/branch/seq 有效且 item_meta.inputId 匹配；accepted 无 materialized 字段；accepted_seq 唯一递增。
6. attempts：request_id 唯一；`HasUnresolvedTurnDelivery`（kind='turn' 且 state IN (prepared,armed,delivery_unknown,cancelled_unknown)）至多一个且 prepared/armed 具匹配 CS.active_run_id；armed 必有 wire_hash/semantic_hash；completed turn 必有 response_hash/payload 且历史中存在同 attemptId 的 assistant item 恰一个；kind='turn' 的 delivery_unknown/cancelled_unknown 必阻塞采样（compaction 的 unknown 不阻塞）；failed_*/abandoned/cancelled_pre_send 不产生 assistant；response_id 非空唯一（provider 复用 responseId 场景另行 adapter 归一化并测试）。
7. delivered_seq ≤ 该 branch 最后一次成功 turn attempt 的 head_seq 的最大值（精确等于该 max，从 attempts 推导）；任何其他命令不修改它（回滚新 branch=0）。
8. tool_batches：state=open ⇔ 存在/可能有非 terminal call；state=sealed ⇔ 所有 call terminal 且每个 call 恰有一个对应 tool_result item，且这些 items 在 batch.branch_id 的历史中连续、按 ordinal 排序、位于 assistant item 之后；tool_result 数量=batch.call_count。
9. tool_calls：PK 唯一；ordinal 连续 0..N-1；state 与 result 字段一致（completed/aborted 必有 result_payload/result_hash；pending/executing/unknown 无 result_payload 除 unknown? unknown 无）；open batch 无 `state IN pending/executing` 且全 terminal 未封口（应由命令封口；若出现即不变量破坏）。
10. compaction_jobs：至多一个 running（部分唯一索引）；running 必有 attempt_id 且 attempt state∈{prepared,armed} kind=compaction；base 与 branch 当前状态一致（running 期间无 history append）；终态无 running；manifests 的 compaction_job_id 唯一。
11. manifests：seq 唯一；covered_through_seq ≥1 且 ≤ origin branch head_seq；parent chain 沿 lineage（祖先/父 branch 允许）且 covered 严格递增；manifest 的 retained_item_seqs 全在 covered 范围内、存在且属于引用 branch 前缀；当前 branch current_manifest 的 covered ≤ head；若 current_manifest 继承自祖先，则 covered ≤ fork_seq；working_state 行存在；state_hash 与 payload 文本一致（哈希可验）。
12. working_states：版本 (branch_id,version) 唯一；parent_state_id 指向前一版本（可跨祖先/父 branch，沿 lineage）；payload 存在；state_hash 匹配。
13. accepted-but-unmaterialized inputs 不被任何 manifest.covered_through 覆盖（它们无 materialized_seq）；每次 turn Prepare 后无 pending accepted 输入（全部 materialized/cancelled）在不变量层验证（除被阻塞未发送时）。
14. 无未终态 attempt/job/batch 引用不存在的 payload/item/branch；payload 引用计数一致（GC 删除后无悬挂引用）。
15. txn_ledger.txn_id 唯一；events.txn_id 均存在于 ledger（含 init/claim/recover/审计事务）；每个业务变更命令恰有一行 ledger；幂等/只读/冲突不写业务 ledger（冲突审计可另写）。
16. state_version 单调只增；所有 ledger 行 `actor_epoch <= meta.writer_epoch`（历史行保留旧 epoch；init=0/claim=新/recover/业务=当前）；当前命令信封 actorEpoch == meta.writer_epoch。
17. GC：每次 payload/blob 删除存在对应 gc_runs 记录；blob_files pending_delete 仅由 MarkBlobDeleted 转 deleted；无 referenced 文件缺失（若缺→证据 missing/只读，不删引用）。

---

## 7. 宿主可执行模型接口（下一步落地）

存在两个 StoreAdapter 实现同一接口（Node：node:sqlite 真实 SQLite；ArkTS：relationalStore）：
```
interface StoreAdapter {
  open(storeName, key?): Promise<void>;
  close(): Promise<void>;
  beginImmediate(): Promise<Txn>;
  // Txn
  execute(sql, args?): Promise<number|void>;   // 返回 changes/rowid
  querySql(sql, args?): Promise<Row[]>;        // host 同步包装为 Promise；ArkTS ResultSet 逐行读后立刻 close
  commit(): Promise<void>;
  rollback(): Promise<void>;
  integrityCheck(): Promise<string>;
  loadView(): Promise<CommittedView>;
  readPayloadText(id): Promise<string|null>;
  writeExternalFile(path, bytes): Promise<void>; // adapter 在事务外使用
  unlinkExternalFile(path): Promise<void>;
}
```
- **Node 模型不实现业务代码的独立第二套逻辑**：纯 reducer / 校验器 / 投影 / 预算 / 哈希 / 状态机都用 ArkTS 兼容子集编写，Node 通过现有 `test/guncat-harness` 的 `stripTypeScriptTypes` 加载同一源码文件；Node 只提供 StoreAdapter（node:sqlite）+ 故障注入/模型桩/时钟/ID 的测试驱动。
- 故障注入（Node）：在每条 SQL 执行前后、commit 前/后、commit 返回前模拟抛错/进程崩溃（用子进程或落盘后抛错的 adapter hook）；预写 txn_ledger 验证 CommitUnknown 裁决；磁盘满/Constraint 失败；外部文件缺失；重复启动恢复；随机命令序列与交错。
- 负对照用例必须包括：commit 前发请求（断言不发生）、未 armed 发送（不发生）、armed 后自动重发（禁止）、旧候选晚到安装（拒绝）、pending 输入被旧 manifest 覆盖（测试失败）、工具完成顺序写历史（测试失败）、重复回执覆盖（拒绝）、GC 删除根引用（测试失败）、rollback 跨多事务半生效（拒绝）、模型自报 supported（校验失败）。

---

## 8. 与 design/24 的接口（待冻结）

design/24 必须给出并冻结：
1. `SamplingOptions`/模型配置/`estimateTokens` 分段估算与校准锚点存储（attempt.request_meta_json 结构）。
2. `HistoryProjection` 结构：handoff packet 渲染格式、retained 顺序、suffix 项、payload 引用；协议适配器输入契约。
3. `chooseSafeCut` 确定性算法与 tail 保留策略。
4. WorkingState JSON Schema、摘要输出契约、引用/授权/availability 校验算法、stateHash 计算。
5. Compaction summary prompt（含输入分段/分块）、输出大小上限、`validateCompactionCandidate` 精确错误码与 metrics 字段。
6. 预算触发的阈值公式、pending 输入计入、上下文/计费账字段与反事实实验设计。

---

## 9. 遗留风险（本文件未关闭，供复审攻击）

1. PreparedPayload 外部文件写入与 DB 引用之间的崩溃窗口/孤儿清理（GC 扫描策略需与 blob_files 精确化）。
2. 单事务中批量 SQL 的规模上限（一次 Prepare 物化大量 pending 输入/一次封口大量 call）；需限制或分批（当前：每命令一事务；输入/工具数量通常小，需测试极端）。
3. RecoverySweep 与 writer_epoch 的分事务顺序（先 epoch 后 sweep；崩溃在两者之间 → 下次再 sweep，幂等；需测试）。
4. `RecordCompactionOutput` 校验需要外部 item 文本预加载；缺失时对候选引用应判 `missing` 拒绝/降级，细节在 design/24。
5. 归档 branch 的未决 tool batch 封口会更新归档 branch 的 head/version——是否允许（当前设计允许）；需复核 UI/审计语义。
6. `CancelRun` 处理所有 open batches（含其他 branch）是否符合语义，需测试确认。
7. schema/DDL 在 `createTransaction` 内创建表并设置 PRAGMA user_version 在 HarmonyOS 上的实际行为（真机验证）。
8. 校验器/哈希/JSON 解析在 ArkTS 上的性能与内存（大历史/WorkingState）。

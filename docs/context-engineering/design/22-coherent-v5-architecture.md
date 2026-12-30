# 设计 22 — 连贯的 v5 目标架构（RDB 事务内核）

> **[SUPERSEDED AS MAINLINE — 2026-12-31 Round 9]** v5 规则体系已被 `design/30-lean-v6-architecture.md` 收敛取代，不再作为主线或开工依据；本文及 design/23-29 保留作为反例、细节与历史资料。v6 采用 Codex 式不可变转录 + 精确 replacement_history 检查点 + host-owned 有界 RetainedContext + 最小副作用围栏，删除 WorkingState 巨型 validator/子配额/补丁修订网。

时间：2026-12-31 UTC
状态：架构候选稿（Round 1-2 起草中）。取代 `design/13-coherent-v4-architecture.md` 的存储/事务/保留章节；保留并简化其逻辑协议。不授权直接编码应用内核。
依据：`design/21-storage-route-decision.md`、`research/29`、`research/31`、`research/30`、`research/32`（子代理回稿后校订）、宿主 SQLite 探针 `evidence/lab/rdb_host_crash_probe.result.txt`。
**规范性修订**：`design/27-v5-spec-amendments-a.md` 关闭 `research/33` 的 P0/P1；与本文冲突处（effects 幂等、CommitUnknown 先恢复、WorkingState 生命周期/预算、PrepareSampling 条件、archived branch、availability v1、compaction 状态名、输出契约）以 design/27 为准。
**规范性修订 B（最高优先）**：`design/28-v5-spec-amendments-b.md` 关闭 `research/35` 残余（authority 回显、预算子配额、estimateProjectionUpperBound、预加载、payloadRefs、内部 txn epoch、job metrics、CommitUnknown 作废结果）；冲突处以 design/28 为准。
**规范性修订 C（最高优先）**：`design/29-v5-spec-amendments-c.md` 关闭 `research/37/39` 的 P1（Turn/Compaction options 分离、handoffMax/容量停机、working_states 四列、postDigest 作废判定、漂移清理）；冲突处以 design/29 为准。

---

## 0. 定位与文档效力

Guncat Work 的上下文子系统是独立的、可证明的长期工作记忆内核，不是 ViewModel 里的压缩函数集合。

- **权威存储**：**每会话一个 HarmonyOS RDB（SQLite，WAL + FULL 默认）store `ctx_<conversationId>.db`**，每 store 一个 writer actor/提交器；所有状态变更以该会话库的 RDB 事务提交（design/21 §3）。会话目录与擦除墓碑在独立的 `ctx_catalog.db`，不存对话内容。单会话故障/配额/加密/擦除的爆炸半径不跨会话；跨会话不共享对象或执行。
- **逻辑继承**：v4 的三序列、mailbox、工具批次屏障、DeliveryUnknown、分支/回滚、ReplacementManifest、WorkingMemory 权威边界、最终发射双哈希、三本账与验证要求继续成立；本文重写其载体并修正被 RDB 简化/暴露的部分。
- **作废**：自建 Journal 帧格式/CommitMarker/链哈希/段滚动/Merkle closure/RetentionManifest 删除授权/GCJ-1（design/21 §5）。
- 文档冲突时以本文 + `design/23`（schema/命令转移）+ `design/24`（WorkingState/压缩协议）为准；`research/29-32` 为证据与反例来源。

### 0.1 目标（不可缩减）

1. 数百步、数小时、多次压缩、进程重启、用户插话、模型或协议切换后，仍能继续同一工作：目标、硬约束、决策及原因、发现与证据、精确引用、产物位置、剩余步骤与下一步依赖不丢失。
2. 统一预算：上下文装配、工具输出、裁剪、摘要、持久化共享同一 token 账；减少重复灌入与无界输出；前缀稳定、缓存友好；能解释成本去向。
3. 可恢复、可审计：每次压缩/失败/回滚/恢复/裁剪/丢弃留下完整事实，能回答前后大小、节省、保留/丢弃、模型、耗时、调用与费用、安装的检查点、重启恢复是否一致。
4. 在失败与竞争条件下可证明：不变量、状态转移、保守失败路径、故障注入不损坏数据、对抗反例可复现。
5. 与 Codex 同级工程成熟度：架构完整、语义完整、正确性可证明、容错生产级、成本曲线可控、系统级验证、可观测可演进。

### 0.2 非目标（当前阶段）

- 直接开始应用内核编码；在 v5 复审 + 宿主可执行模型通过前，禁止改 `entry/src/main/ets/` 写入路径。
- 跨进程 exactly-once 模型投递；本设计默认单应用进程、主 Ability 的单一 Context、每会话单 store 单 writer actor；多 Ability/多进程写必须禁用或经 IPC 交给唯一 writer（见 §20 待验证）。
- 在缺少真机时宣称 HarmonyOS RDB 的进程强杀/后台冻结持久性已实测；只能标注“待真机”。
- 把 SQL `DELETE` 宣称为物理擦除（见 §13）。

---

## 1. 分层与所有权

```
UI / ChatViewModel
      │ 只发命令、只读已提交视图、订阅事件
      ▼
ContextKernel（entry 内独立模块；每会话一个实例/actor）
  ├─ Committer：单写者 FIFO 队列 + 纯同步 reduce + RDB 事务 + txn_ledger + effects 派发
  ├─ StateView：已提交内存投影（与 DB 一致；可重建）
  ├─ Recovery：启动恢复与不变量校验
  ├─ Projection：manifest/WorkingState/历史 → HistoryProjection
  ├─ Budget：上下文账/计费账/价值账/校准锚点
  ├─ WorkingState：宿主权威状态与候选校验
  └─ Compaction：安全切点、任务、候选生成、安装
      │ 接口（命令/视图/effects）
      ▼
Agent Orchestrator（原 AgentLoop / driver 的唯一收敛体）
  ├─ 执行 effects：构建并发送模型请求、运行工具、通知 UI
  └─ 把外部结果作为命令回投内核（attempt 完成/失败、工具结果、取消…）
      │
      ▼
Protocol Adapters（Completions / Responses / Anthropic）
  └─ HistoryProjection → ProtocolDraft → FinalEmission（双哈希）
      │
      ▼
ContextStore（每会话 RDB 适配器；Node 宿主用同接口的 SQLite 适配器）
StoreRegistry（按 conversationId 打开/关闭/迁移 store；catalog/墓碑）
```

所有权规则：

- **UI** 不拥有上下文状态，不直接改历史/检查点/manifest；只展示视图、提交命令。
- **Orchestrator** 不拥有上下文状态，不决定历史顺序/压缩安装/投递证明；只执行 effects 并回投结果。
- **协议适配器** 不拥有历史；只把已提交的 HistoryProjection 变成最终发射对象。
- **内核** 拥有全部持久状态与转移；**Store** 是唯一 SQL 执行者。
- **SINGLE-AUTHORITY**：每个会话的真实历史、WorkingState、manifest、mailbox、投递事实只存在于该会话 RDB；内存仅为已提交投影缓存；`ctx_catalog.db` 只作目录/墓碑。不得再以 `Conversation.context` 或 JSON 存档作为第二权威。
- **每个 writer actor 有持久 `writer_epoch`**：启动/恢复/从后台恢复时递增并抢占；旧 epoch 的迟到回调/旧 execution 被拒绝；多 Ability 不得各自打开写同一会话 store（单例 Registry 约束 + 运行时检测）。

---

## 2. 提交模型（Committer）

### 2.1 命令生命周期

```
submit(command) -> per-conversation actor queue
  reduce(committedView, command) -> Transition {
      sqlOps, eventDrafts, nextViewPatch, effects
  }
  RDB: createTransaction({transactionType: IMMEDIATE})
       execute sqlOps (参数化，事务对象，含 txn_ledger 行)
       commit()
  成功(Committed) -> 应用 nextViewPatch；回执调用方；派发 effects
  确定失败 -> rollback（若仍可）；不应用、不派发；返回失败
  Unknown -> 冻结 actor；重开库查 txn_ledger 裁决（§2.2）
```

- `reduce` 必须是纯同步函数；禁止在 reduce 内 await/网络/工具/读外部文件/读时钟做排序；时间戳仅作审计。
- 所有命令带唯一 `txnId`（= 原 commandId）；`txn_ledger.txn_id` 唯一 + `payload_hash`：重复提交同 txnId/同 hash 返回首次结果（不重复执行）；同 txnId/不同 hash = 冲突，拒绝并告警（不覆盖）。
- 每个写事务写一行 `txn_ledger`（`commit_seq` 自增 PK、`txn_id`、`command_type`、`payload_hash`、`actor_epoch`、结果摘要）和 1..N 条 `events`（同事务，按 `txn_id` 关联）。
- 关键状态更新用 CAS：`UPDATE ... WHERE id=? AND version=?`，changes 必须=1，否则整事务回滚并报告 `STATE_CONFLICT`（防御视图/DB 分叉）。
- 队列有界；满时返回 `BUSY`，上层退避；禁止丢命令、禁止绕过队列写库。
- 读：已提交内存视图（同步）或只读 SQL 查询；两者不得反向修改权威状态。
- 线性化点：reduce 在 actor 批次内基于 committed snapshot 完成裁决并进入同一提交事务；**commit 结果确认 Committed 是 UI accepted、发送、工具执行、manifest 安装、投影切换的唯一依据**。等待 commit 期间到来的命令排队，不得基于未提交状态做不可逆裁决。
- 合批（可选）：同一事务内只合并互相独立、可 all-or-none 接受的命令；有依赖/需独立失败的命令拆分；effect-gating 写（SendArmed、工具回执、Cancel/Rollback）优先于大任务。
- 所有 SQL 访问经该会话 actor；`RdbStore`/`Transaction` 对象不跨线程/任务共享；事务只做短 SQL，禁止事务内 await 外部工作；异常路径必须 rollback/close。

### 2.2 提交结果未知（Commit Outcome Unknown）

1. `commit()` 抛错/连接异常：冻结队列，store 状态 `uncertain`；不派发 effects；禁止新写/发送/工具/GC。
2. **任何重开先抢占新 `writer_epoch` 并执行 RecoverStore**（design/27 §2）；之后才用 `txn_ledger` 只回答“是否已提交”（存在且 payloadHash 相同=committed；不存在=未提交；不同=冲突只读/告警）。**禁止从 txn_ledger 重放任何外部 effects**（INV-C6）；调用方依据恢复后的 committed 状态决定后续，effects=[]。armed attempt 已转 delivery_unknown、executing tool 已转 unknown/只读 aborted、pending call 已 aborted→seal；不得再发送/启动它们。
3. 无法打开、完整性检查失败、查询失败 → `storage_error` 只读态 + UI 明示；禁止自动重试写、禁止清库重建；提供备份恢复/导出路径。
4. 恢复期不得再次执行同一命令；`txnId` 幂等兜底。禁止盲重试用新 txnId 重放已可能提交的业务命令（业务层唯一键：input.clientMessageId、attempt.requestId、tool(batch,call)、manifest/job id）。

不变量：
- **INV-C1**：命令要么完整提交并留痕，要么完全不生效；无半生效。
- **INV-C2**：`uncertain` 期间不派发外部副作用、不接新写。
- **INV-C3**：effects 只在首次 committed 事务成功后派发（每条 effectId=txnId:index，dispatcher 去重）；任何 replayed/幂等/审计返回 effects=[]；效果失败作为新命令回来，不回滚已提交事实。
- **INV-C6**：CommitUnknown 裁决后的动作/effects 只能来自恢复后的 committed 状态，不能来自 txn_ledger 重放（design/27 §1-§2）。
- **INV-C4**：`txn_ledger` 与业务行、events 同事务；重开/恢复先于账本查询；CommitUnknown 后 **任何重开先抢新 epoch + RecoverStore**，然后才用账本回答是否已提交；决不重放 effects。

### 2.3 副作用守卫

- 外部副作用只有模型请求发送与工具执行。各自先提交意图（attempt `SendArmed` / tool call `executing`），后派发。
- 发送前必须依次 durable：`prepared`（意图/物化/覆盖绑定）→ `SendArmed`（最终发射 hash 绑定）；未 armed 的 prepared 请求从未被授权发出，可安全重建；armed 后无响应（包括 armed 后、真正 send 前崩溃）一律 `DeliveryUnknown`，禁止自动重发。
- 崩溃在意图提交后、副作用前：保守当可能已发生（DeliveryUnknown / ToolOutcomeUnknown）。
- 崩溃在副作用后、结果提交前：同 unknown；结果可人工/外部确认。
- 任何派生失败不得删除/改写已提交历史；走失败/取消/未知命令。

---

## 3. 数据模型总览

详细 DDL 与转移见 `design/23-relational-schema-and-commands.md`。核心实体：

| 表 | 作用 |
| --- | --- |
| `meta` / `PRAGMA user_version` | schema 版本、`writer_epoch`、`next_input_seq`、迁移元数据 |
| `txn_ledger` | 每个写事务一行：`commit_seq` 自增 PK、`txn_id` 唯一、payloadHash、actor_epoch、结果摘要 |
| `events` | 审计事实（按 txn_id 关联；不凭到达顺序排序） |
| `conversation_state` | active_branch、run generation、active_run、compact_requested、force_compact、compact_blocked、status、state_version |
| `branches` | parent/lineage_id/fork_seq/head_seq/version/epoch/current_manifest/delivered_seq/state |
| `payloads` | 有界文本/二进制/外部 spill 引用（行内目标 ≤256KiB，绝不远接近 2MB 上限） |
| `items` | 不可变历史项；meta_json 存调用清单/协议绑定/来源 |
| `branch_items` | branch 内 `seq 1..head_seq` 连续历史链接；fork 复制前缀链接 |
| `inputs` | mailbox：clientMessageId 幂等；accepted/materialized/cancelled |
| `attempts` | 每次模型调用（turn/compaction）与投递事实、usage/cost/duration、覆盖范围 |
| `compaction_jobs` | 压缩任务、绑定、验证结果、失败计数 |
| `working_states` | 宿主权威 WorkingState 快照 |
| `manifests` | 已安装替换清单（覆盖前缀、共享工作状态、保留项、指标） |
| `tool_batches` / `tool_calls` | 工具批次屏障、执行意图、回执、封口（call_id 唯一、ordinal 唯一） |
| `blob_files` | 外部 spill 文件状态（referenced / pending_delete / deleted） |
| `ctx_catalog.db`（独立小库） | 会话目录、schema/擦除墓碑：convId、eraseState、时间、reason、审计摘要；不含对话内容 |
| `recovery_runs` / `gc_runs` | 恢复与丢弃审计 |

---

## 4. 会话、分支与真实历史

### 4.1 历史项（不可变）

`items.kind` 第一版：`user_message`、`assistant_message`、`tool_result`。

- `user_message`: payload=文本；meta={inputId, sourceKind}。
- `assistant_message`: payload=正文；meta={attemptId, model, provider, protocol, reasoningRef?, reasoningBinding (granularity+hash), toolCalls?[{callId,name,argsPayloadId,intent}]}。
- `tool_result`: payload=结果文本/摘要；meta={batchId, callId, ordinal, status:'completed'|'aborted'|'user_confirmed', resolvedBy}。
- 不可变：任何编辑/重生成/回滚都创建新 branch，不原地改 item。
- 内容只存 payload 一处；payload 受 2MB 约束，超限走外部 spill（见 §12.3）。

### 4.2 分支

- `branches` 行包含 `head_seq`、`version`、`epoch`、`current_manifest_id`、`delivered_seq`、`state(active|archived)`。
- `branch_items` 的 `seq` 对每个 branch 必须连续 `1..headSeq`。
- 追加历史项：`INSERT branch_items(seq=head+1)` + `UPDATE branches SET head_seq=head+1, version=version+1 WHERE id=? AND version=?`。
- Fork：在事务内逐条 `INSERT INTO branch_items(branch_id,seq,item_id) VALUES(newId,seq,itemId)`（seq 1..forkSeq），同事务 `querySql SELECT COUNT(*)` 校验==forkSeq；新 branch head=forkSeq，parent/old state=archived（archived 仅允许为封闭其 open tool batch 追加结果，其余命令禁写；design/27 §3.4）。
- 合法 fork 点：`forkSeq=0`；或前缀不留下悬空工具调用：
  - 最后一项 `user_message`（可重新生成/编辑前）；
  - 最后一项 `assistant_message` 且无 toolCalls（最终答复后）；
  - 最后一项 `tool_result` 且是该 batch 的最后一个结果（工具批次完整封闭后）。
  - 禁止切在 `assistant_message`（带 calls）与它后续结果之间，禁止切在结果列表中间留下不完整结果。
- 继承 manifest：若旧 branch 的当前 manifest 满足 `covered_through_seq <= forkSeq`，新 branch 可以引用它（其覆盖的前缀在新 branch 上逐字节相同，WorkingState 不依赖 fork 之后内容）；否则新 branch 无 manifest，以完整原始前缀为投影。

### 4.3 真实历史顺序

- assistant 带 calls：一次 `assistant_message` 项内含全部 calls（按模型输出顺序），随后创建 batch；工具结果在 `RecordToolResult/Seal` 后按 call ordinal 顺序追加为连续 `tool_result` 项。
- 合法顺序：`assistant(calls) -> result[0] ... result[N-1]`；下一条模型可见项只能是 batch 封闭后的结果或新物化的 user_message。
- 禁止：`C0 -> R0 -> C1 -> R1` 物理交错、完成回执直接进历史、投影重排真实历史来“修”工具对。

---

## 5. 输入 mailbox 与采样准备

### 5.1 接受输入

- `AcceptInput(convId, clientMessageId, kind, content)`：`(convId, clientMessageId)` 唯一；重复返回既有 inputId，不重复入队/事件。
- 输入持久化成功才算 accepted；UI 必须区分 accepted / materialized / delivered（由 attempts 覆盖证明）。
- 输入正文只存一次 payload。
- `CancelInput(inputId)`：仅 accepted 可取消；已物化不可取消（走回滚/编辑）。

### 5.2 物化规则（简化 v4 的直接指令通道）

- 物化只发生在 `PrepareSampling` 的同一事务中：把待处理 accepted 输入按 accepted 顺序追加为 `user_message` 历史项，更新 input 为 materialized。
- **全量选择**：待处理输入要么全部物化进本次请求，要么本次不发送（返回 `BLOCKED_BUDGET`，原因含 pendingInput；不设独立 `BLOCKED_PENDING_INPUT` 码）。禁止跳过第一条去发后面的输入，禁止发送时遗漏已 accepted 的用户约束。
- 物化后 input 全局只能 materialize 一次；回滚到它之前不会自动重新物化，用户重发必须新 clientMessageId/新 inputId。
- accepted 但未物化的输入在每次请求预算里必须计入；若预算不足，先触发压缩；压缩后仍装不下 → 阻塞并告知 UI（错误信息含 inputId/大小/原因），不静默丢弃。
- 取消/回滚不删除未物化 accepted 输入（它们尚未进入历史，仍会在新 branch 的下一次 Prepare 中物化）；只有显式 `CancelInput` 才取消。

### 5.3 `PrepareSampling` 决策

输入：`convId`、`SamplingOptions {provider, model, protocol, contextWindowTokens, maxOutputTokens, safetyTokens, autoCompactRatio, estimatorVersion}`。

前置（全部满足才可能继续）：
1. 会话 `status='active'`；
2. 无未裁决的 turn `delivery_unknown/cancelled_unknown`；
3. 无 `unknown` 工具调用或 open tool batch；
4. 无进行中的 compaction job；
5. 无 `prepared/armed` turn attempt；
6. 分支上 head 状态可继续：active_run 存在且（head 为 user_message 或 tool_result，或有待处理 accepted 输入），或（active_run 为空且 compact_requested=1 且可压缩）。

决策顺序（与 `design/23 §4.4` 逐条一致）：
1. 若 `compact_blocked=1` → 返回 `BLOCKED_COMPACTION_FAILED`。
2. 计算当前投影 + 待处理输入 + 系统/工具 schema 估算的 prompt token 与预算阈值（threshold = (window - maxOutput - safety) × autoCompactRatio）。**需要压缩的条件**：`compact_requested=1`，或 `active_run 非空 AND (force_compact=1 OR estimate > threshold)`。空闲且无 compact_requested 时不会仅因 estimate 自动启动压缩（返回 NO_WORK）。
   - 若存在可压缩的新前缀（`chooseSafeCut` 成功）→ 创建 compaction job + summary attempt（`prepared`），返回 `COMPACTION_REQUIRED(jobId, attemptId, SummaryPromptSpec)`；本命令不物化输入、不建 turn attempt。
   - 若无新前缀可压/摘要输入预算不足且 estimate 仍超阈值或 force_compact → 返回 `BLOCKED_BUDGET`，不发送；不得回退到固定字数硬切。手动压缩仅在 `active_run IS NULL` 且无新内容且不超预算时清除 `compact_requested` 并返回 `NO_WORK`（design/29 §1/§2）。
3. 若无 active_run 且无 pending 输入且无 compact_requested → `NO_WORK`。
4. 若无 active_run → 清除（已满足的）`compact_requested` 后 `NO_WORK`。
5. 否则：把全部 pending accepted 输入物化并追加进分支；创建 turn attempt `prepared`（记录 branch/epoch/manifest/head_seq = 物化后的 head、runId、modelProfile、投影/预算 breakdown、materialized input ids），返回 `REQUEST_PLAN(attemptId, projectionRef, options)`。
   - 物化与 attempt prepared 同事务：崩溃后要么都在历史里、要么都不在；prepared 永远未发送（安全）。
6. `BeginRun` 额外要求存在可做工作（pending accepted 输入，或 active branch head 项为 user_message/tool_result），否则 `NO_WORK`。

### 5.4 不变量

- **INV-M1**：turn attempt 的每次 Prepare 必须把全部 pending accepted 输入物化（或阻塞不发送）；不存在“发送了请求但遗漏已接受输入”。
- **INV-M2**：一个 input 最多物化一次；materialized 后永不自动再次物化。
- **INV-M3**：Prepare 的物化 + attempt prepared 原子；prepared attempt 未发送，恢复可直接作废（不产生 unknown）。
- **INV-M4**：物化不改写已有历史；只追加到当前 branch 尾部且满足 §4.3 顺序。

---

## 6. 模型请求与投递生命周斯

### 6.1 状态机（turn attempt）

```
prepared --SendArmed--> armed --CompleteAttempt(success)--> completed
                          │
                          ├--FailAttempt(pre_send)--> failed_pre_send
                          ├--FailAttempt(response)--> failed_response
                          ├--FailAttempt(unknown)--> delivery_unknown
                          └--Cancel/Rollback--> cancelled_unknown
prepared --Cancel/Rollback--> cancelled_pre_send
delivery_unknown/cancelled_unknown --ResolveDeliveryUnknown--> abandoned (+ resolution: retry_consented | abandoned)
```

- `SendArmed(attemptId, {wireHash, semanticHash, requestMeta})`（命令名 `ArmAttempt`）：pre `state='prepared'`，branch active、`branch.epoch == attempt.epoch`、`branch.current_manifest_id == attempt.manifest_id`、`branch.head_seq == attempt.head_seq`、run 仍 active 且 runId 匹配。提交后 state=`armed`、armed_at、hashes、requestMeta（不含完整请求体，或按预算可选存）。**`SendArmed` 必须在调用任何网络发送接口前已确认 Committed；未 armed 的 prepared 请求可安全重建发送（不推进 delivered_seq）；armed 后无论崩溃在真正 send 前还是响应前，均按 DeliveryUnknown。**
- 只有 armed 之后的 effects 才允许发送；发送的是 Arm 时绑定的最终发射字节。
- `CompleteAttempt(attemptId, ResponseEnvelope{responseId, responseHash, text, reasoning?, toolCalls[], usage, durationMs, ...})`：pre `state='armed'`（且为 turn attempt）。重复回调幂等：attempt 已 completed 且 `responseHash` 相同 → 原样返回，不重复追加/记账；responseHash 不同 → 拒绝并记录冲突审计。事务内：
  - 校验 run/branch 属主（armed 状态已由取消/回滚命令在竞争中改变；仍再校验）。
  - 存回复 payload；追加 `assistant_message` 项（含 toolCalls 定义、模型/协议/reasoningBinding）；若含 calls：创建 `tool_batches`(open) + `tool_calls`(pending, intent)；若不含 calls：run 结束（active_run=null）。
  - attempt→completed、`response_id`/`response_hash`、usage/cost/duration 写入；branch.delivered_seq = max(delivered_seq, attempt.head_seq)；branch.version++。
  - 事件与审计（usage、覆盖、tool batch）。
- `FailAttempt(attemptId, Failure)`（按 design/27 §4.2 + design/28/29）：
  - `pre_send`：旧 state 允许 prepared/armed（prepared 确定未发）→ state=failed_pre_send；turn 清 active_run；compaction job failed、prepared/未发送不计 fail_count（recovered_prepared 也不计）、保留 flags；不推进 delivered_seq。
  - `response`（收到服务端错误响应）或无工具执行的成功消费错误：state=failed_response；记录 usage（若有）；若错误为上下文超限 → `force_compact=1`；run 失败结束。
  - `unknown`（armed 后超时/断连/崩溃等无法证明未送达）：state=delivery_unknown；run 失败/挂起（active_run=null）；不推进 delivered_seq；阻塞后续采样。
  - 任何 armed 后没有明确服务端响应/明确未发出的错误，一律 unknown（fail-closed）。
- 晚到/旧 execution 响应：attempt 已不是 armed（cancelled_unknown/abandoned/failed）或 run/branch 不归属当前活动执行时，到达的完整响应只存审计（`late_response` 事件 + 可选 payload 引用 + usage），不追加历史、不推进 delivered_seq、不污染新 branch。
- `ResolveDeliveryUnknown(attemptId, action)`：pre state in (delivery_unknown, cancelled_unknown)。`abandon` → state=abandoned；`retry_consent` → state=abandoned + resolution=retry_consented（显式用户同意可能重复；内核不自动发，由 Orchestrator 开新 run/新 attempt，新 attemptId/requestId）。记录用户/证据引用。
- `BeginRun(convId, runId)`：pre active_run=null；无未裁决 blocker（delivery_unknown/cancelled_unknown、tool unknown、open batch、进行中 compaction）；设置 run_generation++、active_run=runId。

### 6.2 DeliveryUnknown 语义

- 只要存在未裁决 turn `delivery_unknown/cancelled_unknown`，禁止任何常规采样（INV-D1）。
- 不因 rollback/edit/branch 清除；rollback 创建新 branch 但 blocker 仍在，UI 同时展示“已回退”与“旧请求投递未知”。
- 默认禁止自动重发；不依赖 provider 幂等键。只有用户显式 `retry_consent` 才允许新 attempt（新 id）；记录用户确认。
- 未来 provider 幂等能力矩阵可作为优化，但不得成为正确性依赖。

### 6.3 不变量

- **INV-A1**：任何 turn attempt 非终态（prepared/armed/delivery_unknown/cancelled_unknown）至多一个；armed 才能产生历史 assistant。
- **INV-A2**：delivered_seq 只由成功完成 turn attempt 推进，且只推进到该 attempt 覆盖的 head_seq（取 max）；失败/取消/摘要/恢复不推进。
- **INV-A3**：armed 后未收到明确服务端结果不得进入 completed；未知必须显式裁决。
- **INV-D1**：存在未裁决 delivery unknown 时 CanSample=false。
- **INV-D2**：恢复/取消/rollback 不得为了解除一个未知自动重发请求或自动生成新 unknown。

### 6.4 Run 完成

- assistant 响应无 tool calls → 该 turn attempt 完成即 run 完成（active_run=null）。若此时有待处理 accepted 输入，由 Orchestrator 再 `BeginRun` + `PrepareSampling`。
- tool calls 批次封闭后，若 active_run 仍存在，Orchestrator 调 `PrepareSampling` 继续下一步。
- 恢复后 active_run 不复活；用户/Orchestrator 重新 BeginRun。

---

## 7. 工具批次屏障

### 7.1 执行意图与状态

- 工具调用在 assistant 响应事务中随 `tool_calls` 创建，state=`pending`，intent 由 Orchestrator 按工具定义提供：`read_only | idempotent_write | non_idempotent | unknown_side_effect`；缺失一律 `unknown_side_effect`。
- 提交成功后 effects `StartToolCalls(batchId)`；Orchestrator 先调 `BeginToolExecution(batchId, callIds)` 把待执行的 pending calls 置 `executing`（一事务）再实际调用。崩溃在 executing → 恢复按 §11 处理。
- 工具完成回执：`RecordToolResult(batchId, callId, {payload, resultHash, isError, meta})`（可每条一事务），只更新 `tool_calls` 事实与 payload，不追加历史。唯一键 `(batch_id, call_id)`；重复回执同 resultHash 幂等返回，不同 hash 冲突隔离（不覆盖、不追加），记录审计。
- 所有 call 都 terminal（completed/aborted，无 unknown）时，同一事务自动封口 `SealToolBatch`：按 call ordinal 追加全部 `tool_result` 项到当前 branch；batch→sealed；`tool_result` 的 payload 共用 call 结果 payload（不复制）。
- unknown call 未裁决前 batch 保持 open，不封口、不采样。
- `ResolveToolOutcome(batchId, callId, {outcome:'success'|'failure'|'abandoned', note?})`：仅 state=unknown；success/failure 生成宿主/用户署名结果 payload（文本 `resolved_by_user`+note），abandoned 生成确定性 aborted 结果；call→completed/aborted，resolved_by=user；若全部 terminal 同事务封口。

### 7.2 确定性 aborted 结果

- 运行时取消的 aborted 结果带稳定原因类别文本（如 `aborted:user_cancelled`、`aborted:not_started`、`aborted:readonly_interrupted`），原因细节进审计 meta；投影补齐缺失结果时使用确定性文本 `aborted`。两者不得混为同一事实。ID 使用确定性映射（如 `batchId + ':' + callId + ':aborted'`），禁止随机 ID、时间戳或恢复时重写（与 Codex 的运行时 abort 带原因文本、投影补齐才用纯 "aborted" 的区分一致）。
- 结果内容只存一份：call 回执/历史项引用同一 payload。

### 7.3 恢复与取消时的工具语义

- `CancelRun`/rollback：pending→aborted；executing 且 intent=`read_only`→aborted；executing 且其他 intent→unknown；completed 保持；若全部 terminal 自动封口；unknown 留下则 batch open，等用户裁决。
- 启动恢复（§11）：pending→aborted；executing read_only→aborted；executing 其他→unknown；completed 保持。若全部 terminal 自动封口。
- unknown 阻塞采样（INV-T1），直到 `ResolveToolOutcome`。

### 7.4 不变量

- **INV-T1**：存在 unknown call 或 open batch 的会话 CanSample=false（所有 branch；需要用户裁决）。
- **INV-T2**：真实历史中 tool_result 只在 batch 封口时按 call ordinal 一次追加；无重复、无完成顺序交错。
- **INV-T3**：aborted/unknown 结果确定性、可重放；不把 unknown 伪装成成功/失败。
- **INV-T4**：工具成功不等于验证通过（verification 只由宿主结构化事实/验证器/用户产生，见 §9）。

---

## 8. 压缩

### 8.1 触发与安全切点

- 触发：PrepareSampling 的预算估算超过阈值、`compact_requested`（用户 `/compact` 可任务运行中提交）、或 `force_compact`（provider 报上下文超限）。
- 压缩任务进行时阻塞新采样（单任务严格串行）；用户输入仍可 AcceptInput 入 mailbox。**pending accepted 输入不进入这次压缩覆盖范围、不被 manifest 记录为已覆盖；安装不改写 mailbox；压缩安装后的下一次 Prepare 必须先把全部 pending 输入物化为真实历史项再发送**（若预算不够则阻塞/再压缩）。这消除了“旧 WorkingState 吞掉生成期间新硬约束”的反例，同时保留 v4 的硬约束不被摘要吞没语义。
- 手动 `/compact` 在请求进行中接受，等当前响应/工具批次封闭后的下一个安全点执行，不等任务结束。
- 安全切点 `safeCut`：历史项 seq 边界，不得切开 assistant calls 与 results 批次，不跨越 open batch、不跨越未裁决 unknown、不跨越进行中 attempt/事务。由于压缩只在 CanSample 安全状态下创建任务，safeCut 取 `head_seq - tail_keep`（确定性尾部保留策略，至少保留最近一个完整回合或按预算），且 `safeCut > 当前 manifest.covered_through_seq` 才有新内容可压。
- 若 safeCut ≤ 当前覆盖但预算仍超 → 阻塞（`BLOCKED_BUDGET`），不得静默截断摘要/丢弃证据。

### 8.2 压缩任务与候选生成

- `PrepareSampling` 在需要压缩时同事务创建：
  - `compaction_jobs`(id, conv, branch_id, base_version, base_epoch, base_manifest_id, covered_from_seq, covered_through_seq, head_seq_at_start, state='running', fail_count)；
  - summary `attempts`(kind='compaction', state='prepared', …)；
  - 返回 `SummaryPromptSpec`：当前 WorkingState 快照 + 被覆盖范围 `(旧覆盖+1 .. safeCut]` 的原始历史项 + 保留项选择 + 输出 schema/约束 + 模型选项。
- Orchestrator 用协议适配器构建并 `SendArmed(summaryAttempt)`，发送；完成后调 `RecordCompactionOutput(jobId, attemptId, {rawOutput, responseHash, usage, duration, ...})`。摘要 attempt 同样必须 prepared→armed→终态；prepared 可经 `FailAttempt(pre_send)`/Cancel/Recovery 转 failed_pre_send/cancelled_pre_send；armed 无响应统一 `state='delivery_unknown'`（kind='compaction'，error_class='recovered_summary_unknown'；job failed；**不阻塞常规采样**，费用可能重复需审计；不存在 `summary_delivery_unknown` 状态）。
- 候选内容必须基于**原始历史项** + 上一份 WorkingState 更新；禁止“只把旧摘要再摘要”而丢失原始依据。若输入超出摘要模型上下文，按确定性分段（避免切在批次/引用中间），顺序折叠更新 WorkingState；每段都有原始项与状态版本；任一段失败则整个候选失败。
- 摘要输出契约（以 `design/24 §3` + `design/27 §3.1-3.2` 为准）：严格 JSON `{schemaVersion:1, atoms:[非宿主原子], retire:[{id,reason}], summary?}`；host atoms 由宿主合并（模型不得输出/修改/删除）；user_quote/model 继承原子必须保留（除非 authority=model 在 retire 中带理由退役）；引用精确子串 quote（UTF-16）；模型不得设置宿主权威字段/supportStatus/provenanceValid/verified。
- 宿主校验通过后，`RecordCompactionOutput` 同事务安装：
  - 写入新 `working_states` 快照（parent=上一份，version+1）；
  - 写入 `manifests`（branch, covered_through_seq, parent_manifest, working_state_id, summary_payload, retained_item_seqs, quality='faithful', metrics_json）；
  - 更新 branch.current_manifest_id、version++；attempt→completed；job→installed；清 compact_requested/force_compact/compact_blocked；
  - 历史 items 与 branch_items 不修改（压缩只换模型可见投影）。
- 安装 CAS 校验：job.branch active、branch.epoch==base_epoch、branch.head_seq==head_seq_at_start、branch.current_manifest_id==base_manifest_id、前缀 item 身份/内容 hash 与安全屏障状态未变；任一不符 → job→stale，不安装（候选作废但审计保留）。安装事务使用 `UPDATE branches ... WHERE id=? AND version=? AND epoch=? AND head_seq=?` 并断言 changes=1。
- 压缩期间前缀/blob/候选属于运行根，GC 不得回收；候选作废后才释放。
- 模型/协议切换：compaction 输出的是模型无关的 WorkingState + 摘要文本；同一任务中若用户在摘要生成期间切换目标模型/协议，manifest 的逻辑内容不因此失效，但下一次 Prepare 必须用新 profile 重新计算预算（可能立即触发再压缩）；已存 assistant 的 reasoning binding 按 §10 能力矩阵默认 unbound。摘要模型/供应商仅记录于 job/manifest 供审计。
- 失败路径：
  - 传输失败（pre_send/response/unknown）：attempt/job 记录；**armed** 的失败 `compact_fail_count++`（prepared/pre_send 未发送不计），`capacity` 类失败走独立 capacity_fail_count 不动 compact_fail_count；若 < 上限保留请求标志，下次 Prepare 重试；≥ 上限置 `compact_blocked=1` 或 `capacity_blocked=1`，返回 `BLOCKED_COMPACTION_FAILED`/`BLOCKED_CAPACITY_RETRY_NEEDED`，旧 manifest/历史完全不变；所有终态写 job.metrics_json（design/28 §8）。
  - 校验失败：同上失败计数，记录具体 schema/引用/继承错误；不得部分安装。
  - 用户 `RetryCompaction` 清 compact_blocked/fail_count；orchestrator 重新 BeginRun/Prepare。
  - 确定性降级（degraded manifest）不是默认路径：若实现，必须 `quality='degraded'`、明示保留/丢弃清单与原因、不得声称完整交接；首版可以只阻塞 + 明确错误。
- 取消：`CancelCompaction` 将 prepared summary attempt→cancelled_pre_send、armed→cancelled_unknown（kind=compaction，**不阻塞常规采样**；仅审计债务；job→cancelled + metrics（design/28 §8），清请求标志；旧状态不变。

### 8.3 安装后的投影与保留

- 模型可见投影 = 确定性渲染的 handoff packet（WorkingState + 摘要 + 保留的用户原话/固定约束，带引用）+ 历史后缀 `seq > covered_through_seq` 的原始项。
- `retained_item_seqs` 从被覆盖区间内按确定性策略选择（优先：最近用户消息、用户标记的硬约束、含证据关键片段；受统一预算限制；不得截断到语义残缺后仍标注为可执行硬约束；截断必须显式标记）。
- 连续压缩：新 manifest 的 parent 是当前 manifest；新范围从旧覆盖+1 到新 safeCut；WorkingState 从旧快照继续更新；保留项无重复；后缀由投影派生，不冻结 pendingRange。
- 历史永不因压缩删除/改写；压缩后 UI 完整历史仍从 items 展示。

### 8.4 不变量

- **INV-K1**：manifest 只能由校验通过的候选安装；安装失败/校验失败/传输失败/取消/陈旧候选均不改变历史与旧 manifest/WorkingState。
- **INV-K2**：一次至多一个运行中 compaction job；期间不产生新 turn attempt；手动压缩可在运行中排队但停在安全切点执行。
- **INV-K3**：新 manifest `covered_through_seq > parent.covered_through_seq` 且 ≤ safeCut ≤ head_seq；parent 链沿 lineage（祖先/父 branch 允许，design/27 §3.4）且版本连续。
- **INV-K4**：摘要输出不得成为历史项；压缩不推进 delivered_seq；不推进输入投递证明。
- **INV-K5**：WorkingState 中继承的硬约束/决策若被移除必须显式 superseded 并带理由与引用，否则校验失败。
- **INV-K6**：所有压缩任务（成功/失败/取消/陈旧/超长输出/校验失败）必须记录模型、usage、cost、时长、前后 token 估算、覆盖范围、保留/丢弃项、失败原因、是否安装 manifest。
- **INV-K7**：compaction job 运行期间安装事务必须以 base 元组 CAS；pending accepted 输入永远是独立运行根，不被覆盖、不被删除、不被任何 manifest 宣称为已交付。
- **INV-K8**：模型/协议切换不破坏已有 manifest 内容，但新 profile 必须重新评估预算与 reasoning binding；不得沿用未经能力证明的签名/加密状态。

---

## 9. WorkingState（宿主权威工作状态）

细节与 schema 见 `design/24`。核心：

### 9.1 家族与原子

家族：`objective, hardConstraints, decisions, findings, openQuestions, failedAttempts, artifacts, modifiedFiles, verifications, remainingSteps, nextSteps, acceptedInputs, superseded`。

每个原子：`{id, family, text, status(active|resolved|superseded|stale), authority, refs[], sourceEventId?, supersedes?, updatedAtVersion}`。
- `authority` 分级：`user_quote`（用户原文逐字引用）> `host`（宿主结构化事件/工具回执/确定性验证器/规则）> `model`（模型推断，带引用）。
- `input`/`hardConstraints` 的权威来源只能是用户原始事件（exact quote）或宿主规则；模型只能提议。
- `model` 原子不得声明 `verification=passed`、`supported`、用户授权或已完成。

### 9.2 引用与支持性

- refs：`{itemId, quote, quoteHash, offset?}`；引用必须指向允许范围（被覆盖项或继承状态中的引用）且 quote 必须是 item 内容中的精确子串（不做 NFC/trim 改变原文；换行保持）。
- `provenanceValid`：quote/hash/source 真实存在。
- `supportStatus` 仅宿主可产生；模型只能给 `model_unverified`；宿主结构化事实可给 `host_verified`（如验证器谓词/工具失败回执）；通用自然语言语义支持默认 `unverified`，除非人审；不得把真实引用等同于结论为真。
- `verified = provenanceValid && (supportAuthority == host/human/rule) && supportStatus == supported && evidence available`。
- evidence availability：`available|omitted|erased|missing`；降级同事务级联原子/验证状态；omitted/erased/missing 的证据不得渲染为可执行硬约束或已验证结论。

### 9.3 宿主确定性事实

- 宿主在工具回执/用户操作/验证结果产生时记录结构化事实（如 tool failure、文件变更、验证器结果），压缩时以 `host` 原子进入 WorkingState；模型不得覆盖或删除（只能引用/提议 supersede，由宿主裁决）。
- `modifiedFiles/artifacts` 等若无法从宿主回执确定性得到，只能作为模型推断（未验证）呈现，不得伪装成已确认产物。

### 9.4 不变量

- **INV-W1**：模型输出永远不能把 atom.authority 设为 host/user/human，不能产生 `supported`/`verified=passed`。
- **INV-W2**：所有 model atom 必须带通过宿主校验的 refs；无引用或引用失效的 claim 不得进入已安装 WorkingState（可标 `insufficient`/拒绝候选）。
- **INV-W3（v1 修订）**：v5 第一版不做 WorkingState availability 降级；被已安装 manifest/WorkingState 引用的 payload 是永久根，GC 永不删除；external 缺失/行缺失 → `PROJECTION_UNAVAILABLE` 只读恢复（不静默降级/不继续压缩）。未来引入降级时须独立表+同事务级联。
- **INV-W4**：WorkingState 只在压缩安装时更新；不在每个请求注入动态变化，保持前缀稳定。

---

## 10. 投影、协议发射与指纹

继承 v4 §12 并做主语调整：

- 内核产出 `HistoryProjection`（handoff packet 作为合成 user 角色消息置于投影前部 + retained 原话 + 后缀原始项；模型可见结构与 UI 完整历史分开）。
- 协议适配器把 HistoryProjection 渲染成 `ProtocolDraft`，经 `applyRuntimeFields -> applyExtraBody(policy) -> enforceProtectedInvariants -> validateProtocolShape -> finalizeCanonicalEmission`，得到 `FinalEmission`。
- `emissionWireHash = SHA256(实际 HTTP body 字节)`；`emissionSemanticHash = SHA256(JCS(最终发射对象))`。
- reasoning 绑定用 wire hash；usage 可比性用 semantic hash；不得互换。每条 assistant 存自己的 `ReasoningBinding`（默认 wire；semantic/provider_defined 需实测证据）；压缩替换前缀、切换协议/endpoint/provider 默认 unbound，按能力矩阵裁决。
- extraBody 默认白名单 + 受保护字段；非法 JSON 明确失败。callId 跨协议稳定；宿主生成用稳定确定性映射（如 `batchId:ordinal` / 确定性散列），禁止随机兜底。
- 投影只做协议必需的重排/展开（如 Anthropic tool_result 提升、同角色合并）并且必须验证工具对完整；不得在正常路径靠投影“修复”真实历史顺序。

---

## 11. 恢复协议（启动）

启动/恢复顺序（每会话 store 由 StoreRegistry 打开；catalog 记目录/墓碑）：
1. 打开该会话的 RDB store（`encrypt:true` + 每会话密钥；`allowRebuild:false`）；校验 `meta`/`PRAGMA user_version`；必要时在单一事务内迁移（失败回滚；禁止 allowRebuild）。未知更高版本 → 只读。
2. 检查完整性/结构不变量（可配置 quick_check）；失败 → 只读/storage_error，不自动清库。**注意：PRAGMA foreign_keys 默认 OFF 且每连接配置，OpenHarmony 源码未见开启 → 设计不依赖外键；所有引用完整性由应用同事务校验 + UNIQUE/CHECK/PK 约束保证。**
3. 抢占 `writer_epoch`（递增并提交），作废所有旧 execution/回调；然后运行恢复 sweep（一个事务，幂等）：
   - turn attempt `prepared` → `failed_pre_send`（未发送；历史中已物化输入保留）；
   - turn attempt `armed` → `delivery_unknown`（可能已发送；阻塞采样）；
  - compaction attempt `prepared` → cancelled_pre_send + job failed(error_class='recovered_prepared'，写 metrics，**不递增 compact_fail_count/不置 blocked**、保留 flags；design/28 §8)；
   - compaction attempt `armed` → `state='delivery_unknown'`（kind='compaction'，error_class='recovered_summary_unknown'；job failed；不阻塞常规采样；可下次重试压缩）。
   - tool calls `pending` → `aborted`；`executing` 且 intent=read_only → `aborted`；`executing` 其他 → `unknown`；`completed` 保持；
   - 若 batch 所有 calls terminal 且无 unknown → 自动封口（按 ordinal 追加 aborted 结果项，确定性）；
  - 所有 `running` compaction job（无 summary attempt 或尝试已终止）→ `failed`（或 stale），写 metrics，清进行中标记；prepared 恢复不计次，armed summary unknown 计次；保留 compact_requested/force_compact 以便后续重试；
   - active_run 清空（不复活）；run_generation 保持不变（旧回调因 runId/attemptId 不匹配被拒绝）；
   - 记录 `recovery_runs`（动作清单、涉及的 attempt/call/job、决策理由、恢复前后状态摘要 hash）并对每会话写事件。
4. 重建已提交视图（从表加载）；校验不变量（§17）；失败进入只读错误态。
5. 第二次启动在无新故障时 sweep 应为空（幂等证据）。
6. **同进程句柄失效/后台恢复**：遇到 14800014/14800015/14800011/写锁/连接异常等，不得当作业务失败或自动重发；冻结 actor→丢弃句柄→重开 store→抢占新 writer_epoch→执行与上面相同的恢复 sweep（armed→delivery_unknown、executing 非只读→unknown、prepared job→failed 等）→重建视图。旧 transport/tool 回调因 attempt/run/epoch 不归属只记审计，不写历史。
7. **后台冻结前**：应用应请求短时任务/让关键 DB 操作完成；不能假定进程常驻或后台压缩会继续。无真机前不宣称后台可靠性。

恢复原则：
- **INV-R1**：恢复只做保守裁决：未证明发送的 → unknown；未证明执行完的副作用 → unknown；无 unknown 的确定性 aborted 才自动封口。
- **INV-R2**：恢复不改写历史、不安装任何未安装 manifest、不推进 delivered_seq。
- **INV-R3**：恢复动作本身被持久化与审计；重复恢复不重复动作。
- **INV-R4**：恢复后内存视图必须等于 DB 事实；恢复前后 digest 可比较并记录。

---

## 12. 预算、成本与工具输出

### 12.1 三本账

- 上下文账：每次 attempt 记录 provider/model/protocol/shape、估算方式与分段 token（system、handoff、retained、suffix、tool schemas、pending inputs）、实际 body 长度、provider usage（prompt/completion/cached）；
- 计费账：每次 attempt（turn、compaction、重试、失败、unknown）记录 usage、cost、currency/priceVersion、duration；估算与实际分列；
- 价值账（第一版可选/影子）：记录验证通过数、引用验证数等；不得用“压缩次数”冒充价值。

### 12.2 token 估算与触发

- 不按固定字符硬切；按模型/协议配置 + 语言/内容分桶的字符→token 估算，使用 provider usage 校准锚点（按 provider×model×protocol×requestKind×contextSizeBand 分桶，仅用过去样本）。
- 预算阈值 `threshold = (contextWindow - maxOutput - safety) * autoCompactRatio`；缺配置时保守默认，但配置必须显式可审计。
- 估算器版本与锚点随 attempt 记录；缺 usage/中断/重试/协议切换样本不进普通比例更新。
- 流式响应中 provider usage 若在末尾返回，完成后写入 attempt；失败但有 usage 也记录。

### 12.3 工具输出与 payload 边界

- 工具结果入库前确定性裁剪：`toolInlineTokenBudget = min(8000, floor(0.15*effectiveWindow))`（options 可降低）；超过预算时保存 head/tail（各半、扣除截断标记估算）+ 明确截断标记 + 完整内容引用（full 一律 external spill），模型可见历史项只有有界摘要；完整内容仍可被审计/工具检索。
- 任何 payload 文本/二进制单行保守阈值 ≤256KiB（UTF-8 字节；远低于官方 2MB 建议上限）；超限写会话 spill 目录的不可变文件（写前 flush/fsync 若 API 可用），DB 只存相对路径、大小、hash、预览；**已安装 manifest/WorkingState 引用的 payload 为永久根不删；external spill 缺失/行缺失 → `PROJECTION_UNAVAILABLE` 只读恢复（v1 不做 availability 降级/不伪装存在）**（design/27 §3.1/design/28）。新候选引用缺失 → E_REF_MISSING。
- 外部 spill 文件在 DB 提交前写入；提交失败的文件由 GC 清理。DB 引用的文件不做自动覆盖；内容地址/唯一命名。
- 所有裁剪/丢弃必须写事件/审计（原因、前后大小、引用）。

### 12.4 缓存稳定

- 系统提示词、工具 schema 不由内核每轮改动；
- 压缩 packet 在两次压缩之间冻结；动态 WorkingState 不逐请求注入（INV-W4）；
- 历史只追加；协议适配器的同角色合并/工具展开必须确定性；压缩是唯一的前缀改写点，其事件记录可比较前后前缀指纹。
- 记录 prefix 指纹/缓存命中 token（provider 报告时）用于评估缓存收益；不虚构节省。

---

## 13. GC、裁剪、配额与隐私擦除

### 13.1 显式引用闭包与对象 ledger 的 GC

- 不使用外键 cascade / `INSERT OR REPLACE` / `NOT EXISTS` 作为删除授权（foreign_keys 默认 OFF；cascade 会静默删除仍被旧 checkpoint/audit/unknown 根引用的共享对象）。对象状态：`ACTIVE → RETIRED → DELETING → DELETED`；新引用只能指向 ACTIVE 对象。
- 删除授权只来自一次已提交的 GC 清单：在 actor 内做短期一致读/受控闭包计算（根集合 + 显式引用边表/查询，记录闭包摘要），同一写事务 CAS `base_commit_seq/state_version` 后写 `gc_runs`、把待删对象标 `DELETING`、删除 DB 行；外部 spill 文件 unlink 在提交后执行并记 `blob_files` 状态（pending_delete→deleted），崩溃后启动重放未完成 unlink（幂等）。
- 保护/运行根：所有活跃与归档 branch 的历史项、manifest/WorkingState/证据引用、accepted 未物化输入、进行中 compaction job 的前缀与候选、armed/delivery_unknown/cancelled_unknown attempts、open tool batches 与 call 回执/结果、recovery 审计保留、开销/导出需求、已分配但未引用 blob。候选作废/未知裁决前不得删其依赖对象。
- `gc_runs` 记录：runId、base_commit_seq、策略版本、闭包根集合/摘要、每个被删对象（payload id/hash/size/kind/引用）、释放字节、跳过/冲突原因、失败信息；任何删除无此审计 = 状态机错误。
- 删除 payload 同事务校验无任何 `payload_refs` 引用与被安装 WorkingState/历史引用；仍有引用 → 跳过并记录，不删除（v1 不做 availability 降级，见 INV-W3）。
- 配额计入 DB+WAL（默认上限 512MB，自动 checkpoint 100 页）+SHM+blob+备份；WAL 接近上限（14800047）先处理游标泄漏/空闲 checkpoint，再进入 `storage_pressure`；不关闭 synchronous、不无限调大 WAL、不在满盘时 VACUUM；压力下不静默裁证据/日志，只能阻塞/只读并提示归档导出。

### 13.2 隐私擦除（要求在设计中，实现后置但不可违背）

- SQL `DELETE` 只是逻辑删除，不能宣称物理擦除（WAL/SHM/空闲页/备份/`.db-compare` 等仍可能含内容；OpenHarmony 未配置 secure_delete、VACUUM 不在 execute 白名单）。默认完整会话擦除采用**每会话独立加密 store + 应用自持每会话密钥（HUKS/Asset 托管；`CryptoParam.encryptionKey`）+ 销毁密钥（crypto-erasure）**：
  - 在 `ctx_catalog.db` 先提交 `EraseManifest`（convId、范围、策略、审计缺口/转墓碑、数量/字节摘要、state='deleting'，不含敏感内容）；
  - 冻结/关闭该会话 writer actor 与句柄；销毁 HUKS/Asset 中该会话密钥；删除 `ctx_<convId>.db` 及其 -wal/-shm、所有备份副本、会话 spill 目录、应用内搜索/缓存/派生副本（由上层 hook 同步完成或记录待清理）；
  - catalog 写 `erased` 墓碑（convId、擦除时间、原因、策略、不可恢复证明摘要）；旧备份恢复前必须校验墓碑/eraseEpoch，禁止复活；
  - 崩溃在擦除中途：catalog `deleting` 状态使启动自动续作关闭/销毁密钥/删文件（幂等），完成后才转 `erased`；
  - 审计承诺：擦除前显式裁决审计承诺；范围外强审计根不变；被擦范围内审计转 tombstone 或记录 auditGap 并在 UI 明示；不得在强审计默认下静默留缺口。
- 单 branch 选择性擦除必须明示其他 branch 仍保留，不得声称会话级擦除。
- 文案只承诺“应用命名空间内已知副本已删除并阻止应用内复活”，不承诺取证级安全擦除。
- 若每会话密钥/加密配置在目标设备未通过验证，不得宣称擦除完成；只能阻塞/明示未支持，不得退化为 SQL DELETE 并声称已删除。

### 13.3 不变量

- **INV-G1**：任何删除必须有 `gc_runs` 或 `EraseManifest` 审计；未授权删除为状态机错误。
- **INV-G2**：删除/降级同事务；禁止跨事务先删后改依赖。
- **INV-G3**：配额/存储压力不得静默裁证据或改历史；降级/阻塞必须显式。

---

## 14. 模型/协议切换、回滚、编辑、分支

### 14.1 模型与协议切换

- PrepareSampling 每次带当前 provider/model/protocol；切换不改写历史项。已存 assistant 的 reasoning binding 按粒度（wire/semantic/provider_defined）在投影适配器裁决；默认跨协议/endpoint/provider unbound，清理不可移植签名/加密内容。
- 摘要模型可与主模型不同；manifest 记录摘要模型/provider 与 usage/cost；WorkingState 引用格式与模型无关。
- 协议能力矩阵（签名 thinking、encrypted reasoning、idempotency）必须实测证据或默认保守（不得静默沿用）。

### 14.2 回滚 / 编辑 / 重生成 / 分支

- 全部实现为“取消当前 run（按 §7/§6 语义）+ 从合法 fork 点创建新 branch（§4.2）+ 旧 branch archived”。
- `RollbackTo(convId, forkSeq)`：**单一事务全有或全无**；合法切点校验（按显式 item/seq 边界，禁止 numTurns/rowid/offset）；取消规则（prepared→cancelled_pre_send、armed→cancelled_unknown、工具按 §7.3）；创建 b2（复制前缀链接、lineage_id 继承根 lineage 或按语义命名空间）；若旧 manifest 覆盖 ≤forkSeq 可继承；否则无 manifest（原始前缀投影，下次压缩重建 WorkingState）；旧 branch state=archived；切换 active_branch=b2；run_generation++；CAS 检查 version 并断言；事件含 fork 原因、旧/新 branch、继承 manifest、取消/未知清单。失败则整事务回滚，不半回滚。不清 unknown、不改任何 branch 的 delivered_seq。
- `Edit/Regenerate` = RollbackTo + AcceptInput（新 clientMessageId）/ BeginRun；不存在原地改消息。
- 回滚只影响会话上下文；已执行的文件/命令/网络副作用不撤销；返回/事件含固定提示文案。
- 未裁决 delivery unknown / tool unknown 不因 rollback 消失，仍阻塞新采样直到用户裁决。
- 继承快照（覆盖 ≤forkSeq 的 manifest）的 atoms/refs/verification 仅在其 refs 指向 `forkSeq` 以内共享前缀 item 时保持有效；fork 之后的历史/attempt/tool batch/evidence/verification 不继承（只作旧 branch 审计）；不是“旧 branch 的全部证据都不继承”。所有事实/投递/evidence/verification/artifact/tool batch/attempt 带 branch_id（及 lineage_id），查询按 branch 命名空间，禁止“最新一行”替代。

---

## 15. 错误与降级矩阵（摘要，完整见 design/23/24）

| 场景 | 状态转移 | 历史 | 投影 | 后续 |
| --- | --- | --- | --- | --- |
| Commit 抛错 | uncertain→重开按 txn_ledger 裁决 | 未提交=不改；已提交=生效 | 同 DB | 失败或继续；无法判读→只读 |
| 请求 pre_send 失败 | failed_pre_send | 已物化输入保留 | 不变 | 新 run 重试 |
| 请求响应错误/上下文超限 | failed_response + force_compact | 不变 | 压缩后重试 | 新 run + Prepare |
| armed 后未知 | delivery_unknown | 不变 | 不变 | 阻塞；用户 abandon/retry_consent |
| 取消 armed | cancelled_unknown | 不变 | 不变 | 阻塞同 unknown |
| 工具 pending 崩溃/取消 | aborted→封口 | 追加 aborted 结果 | 正常 | 可继续/新 run |
| 工具 unknown | batch open | 不追加结果 | 阻塞 | 用户裁决后封口 |
| 摘要输出无效 | job failed | 不变 | 旧 manifest | 重试/阻塞；不静默降级 |
| 压缩时 rollback/取消 | job stale/cancelled | 不变 | 新/旧 branch 各自投影 | 需要时重新压缩 |
| 存储错误/损坏 | storage_error | 只读 | 最后一次可验证状态 | 备份恢复/导出，不重建清库 |
| 配额不足 | storage_pressure | 不改/不删 | 正常或只读 | 提示清理/导出，不静默裁证据 |

---

## 16. 审计与可观测（事件即事实）

- 每命令写 `txn_ledger`（txnId、commit_seq、type、payloadHash、actor_epoch、结果/错误摘要、时间）与 `events`（seq、txnId、type、payload：转移前后关键值、引用、原因、覆盖/预算/usage 摘要）。
- 必可回答：
  - 压缩：前后 token/字符估算与实际 usage、节省、覆盖项、保留项、丢弃/降级项及原因、摘要模型/provider、耗时、费用、manifest/job id、校验结果；
  - 失败/取消/未知：状态、时间、attemptId、谁裁决、证据；
  - 恢复：启动扫描发现的状态、裁决动作、前后 digest、恢复耗时；
  - 裁剪/丢弃：payload id/hash/大小、原因、引用闭包、gc_run；
  - 模型调用/费用：每次 attempt 的 provider/model/protocol/usage/cache/cost/duration；
  - 投递：每个 input 的 accepted/materialized/attempt/delivered 证明链。
- UI 诊断视图从事件/表查询（只读），不依赖模型叙述猜测系统发生了什么。

---

## 17. 核心不变量总表（v5 第一版）

| 编号 | 不变量 |
| --- | --- |
| INV-C1 | 命令全有或全无；无半生效 |
| INV-C2 | uncertain 期间无新写、无副作用 |
| INV-C3 | effects 仅在提交成功后派发；效果失败不回滚已提交事实 |
| INV-C4 | txn_ledger 与业务行/events 同事务；CommitUnknown 后先重开/epoch/RecoverStore 再查账本回答是否已提交；决不重放 effects（INV-C6）；同 txnId 不同 payloadHash 冲突拒绝 |
| INV-C5 | 保持 writer_epoch/fencing；旧 execution/旧 epoch 回调只审计不写历史；句柄失效重开执行恢复 sweep |
| INV-C6 | CommitUnknown 后的动作/effects 只来自恢复后的 committed 状态，禁止从 txn_ledger 重放 effects |
| INV-H1 | 每 branch `branch_items.seq` 连续 1..head；items 不可变、payload 单份 |
| INV-H2 | 合法 fork 点不产生悬空工具调用/不完整批次 |
| INV-H3 | 真实历史顺序 assistant(calls)→results(ordinal)；results 只在封口追加 |
| INV-M1 | 每次 turn Prepare 要么物化全部 pending accepted 输入，要么阻塞不发送 |
| INV-M2 | 一个 input 最多物化一次；已物化不自动重物化 |
| INV-M3 | 物化+attempt prepared 原子；prepared 未发送可安全作废 |
| INV-A1 | 每会话至多一个非终态 turn attempt；只有 armed 才能完成并产生 assistant |
| INV-A2 | delivered_seq 只由成功 turn attempt 推进，取 max(head) |
| INV-A3 | armed 后无明确结果不得 completed；unknown 必须显式裁决 |
| INV-A4 | 重复响应/重复工具回执同 hash 幂等，不同 hash 冲突隔离，不重复追加/记账 |
| INV-D1 | 存在未裁决 turn delivery unknown 时 CanSample=false |
| INV-D2 | 恢复/取消/回滚不自动重发、不自动解除未知 |
| INV-T1 | 存在 unknown call 或 open batch 时会话 CanSample=false |
| INV-T2 | 工具结果只在封口按 call ordinal 写入历史一次 |
| INV-T3 | aborted/unknown 结果确定性、不伪装成功/失败 |
| INV-T4 | 工具成功≠验证通过 |
| INV-K1 | manifest 仅由校验通过的候选安装；失败路径不改历史/旧 manifest/WorkingState |
| INV-K2 | 同时至多一个 compaction job；期间不产生 turn attempt |
| INV-K3 | 新 manifest 覆盖严格递增、≤safeCut；parent 沿 lineage 连续（可跨祖先/父 branch 继承） |
| INV-K4 | 压缩不产生历史项、不推进 delivered_seq/输入投递证明 |
| INV-K5 | 继承硬约束/决策不可静默删除；需显式 supersede+理由+引用 |
| INV-K6 | 所有压缩任务记录完整审计（前后大小/模型/usage/cost/耗时/保留丢弃/结果） |
| INV-K7 | job 运行期安装以 base 元组 CAS；pending 输入不受 manifest 覆盖/不丢弃；前缀/候选在生成期为运行根 |
| INV-W1 | 模型不能生成 host/user/human 权威、supported、verified=passed |
| INV-W2 | model atom 必须带通过校验的精确引用 |
| INV-W3 | evidence availability 降级与依赖 claim/verification 降级同事务 |
| INV-W4 | WorkingState 只在压缩安装时更新；不逐请求注入动态状态 |
| INV-G1 | 删除必须有 gc_run/EraseManifest 审计 |
| INV-G2 | 删除/降级同事务 |
| INV-G3 | 配额/存储压力不静默裁证据 |
| INV-G4 | 行内 payload 阈值 ≤256KiB，大对象外置 blob 先 durable 后引用；对象状态机防退役后再引用；外部 unlink 提交后幂等 |
| INV-G5 | 隐私擦除默认整会话加密 store + 密钥销毁 + 删除全部副本 + catalog 墓碑；不得以 SQL DELETE 宣称擦除 |
| INV-R1 | 恢复保守裁决；无 unknown 的确定性 aborted 才自动封口 |
| INV-R2 | 恢复不改写历史、不安装未安装 manifest、不推进 delivered_seq |
| INV-R3 | 恢复动作持久化且幂等 |
| INV-R4 | 恢复后内存视图=DB 事实；前后 digest 可比较记录 |
| INV-R5 | 启动/重开会话 store 抢占新 writer_epoch；armed/executing 无回执按未知；不自动发送/执行 |
| INV-B1 | 预算阈值由模型配置+校准计算，不按固定字符硬切 |
| INV-B2 | 每次模型调用（含失败/摘要/重试/unknown）都入账 |

---

## 18. 验证体系（宿主优先、系统级）

六类全部需要可执行证据（详见后续 `design/25`/`research`）：

1. **宿主可执行状态机模型**：Node + `node:sqlite`（真实 SQLite WAL/FULL），实现与 ArkTS 内核同源的纯 reducer/投影/WorkingState 校验/SQL 适配器接口；确定性 ModelStub、ClockStub、IdGenerator。
2. **状态机与并发交错**：随机/枚举命令序列，含输入到达时机（prepared/armed/响应中/工具 open/压缩中）、旧回调晚到、取消、rollback、模型/协议切换、重复请求；模型检查所有 INV-*。
3. **持久化断点与故障注入**：在每条 SQL 执行前后/commit 前后/重开前后注入崩溃与错误；模拟 commit 已生效但返回错误（通过预写后抛错/重开查询）；模拟磁盘满、损坏、缺 spill 文件；重复恢复幂等；验证不损坏、不半生效、不自动重发。
4. **长程仿真**：240+ 步（> WORK_MAX_STEPS=200）、≥10 次压缩、多次重启、大工具输出、连续有损/超长/无效摘要、插话、取消、回滚续跑、跨协议切换；验证目标/约束/决策/证据/产物/步骤不丢失。
5. **确定性模型桩与负对照**：摘要幻觉（真引用错结论）、截断例外、引用悬空、超长输出、非法 JSON、继承原子被删、模型自报 supported/verified、回滚复活、全量保留作弊；负对照必须按预期失败/被拒绝。
6. **成本反事实**：no_compaction / deterministic_prune / faithful_summary / lossy_summary / working_state_budgeted 对比净收益、缓存前缀命中、预算漏判率；数据来自可审计模拟与后续真实 provider 锚点；未测不得宣称省钱。

同源要求：纯 reducer/校验/投影用 ArkTS 兼容子集编写，Node 通过现有 harness 的 `stripTypeScriptTypes` 加载真实源码；Node SQLite 适配器与 HarmonyOS RDB 适配器实现同一 Store 接口、共用 SQL 文本；ArkTS 侧编译/构建与设备实测补足。向量（ID 生成、引用校验、预算计算、迁移）Node/ArkTS 同源一致。

阶段门槛（进入应用内核实现前）：
- v5 + design/23/24 完成并通过至少两轮独立对抗审查；
- 宿主可执行模型全部 INV 检查通过，故障注入/长程/负对照有实际运行结果；
- 已知 P0 反例清零或明确写入阻塞项；
- 未通过则继续设计与模型验证，不写 ArkTS 内核。
- 真机门槛（来自 `research/29` T01–T30，未满足前设计只能标注“宿主验证/待真机”）：进程强杀/掉电后的 commit 保留与回滚；SQLite 版本与 WAL-reset bug 修复状态；14800024/14800015/14800048/14800047/14800011 触发映射；单行 2MB/8MB 字符串边界；PRAGMA foreign_keys/secure_delete 默认；每会话加密与密钥销毁；迁移/备份恢复/rekey 中断；WAL 512MB/100 页 checkpoint/ResultSet 泄漏；每命令事务 P50/P95/P99 与耗电。

---

## 19. 迁移与集成（高层，后续细化）

- 第一步：在独立模块实现纯 reducer + Store 接口 + Node SQLite 适配器（宿主模型）并通过验证；ArkTS RDB 适配器随后实现。
- 第二步：唯一收敛 AgentLoop（删除双循环分支），通过 Kernel 命令驱动；旧 `ContextCheckpoint` 摘要契约作为迁移期资产，不再作为权威；旧 JSON 会话存档保留用于 UI 展示/导入。
- 第三步：会话级 legacy/shadow/v5 开关；v5 会话在空闲且已提交时切换；旧档只读保留；禁止双写/混跑；影子对拍只证明保守子集等价，不替代状态机/故障注入证明。
- 迁移具体入口、行号、UI 改造边界依赖 `research/32` 回稿后定稿；禁止在本文件未冻结前改应用代码。
- 旧档导入：一次性把现有 `Conversation` 的 user/assistant 历史转为 v5 branch_items（工具调用/结果按可用信息映射；导入结果标记 origin=legacy，不伪造缺失证据）；导入在单事务完成并写事件；旧档不改。

---

## 20. 真机与未决清单

1. HarmonyOS RDB 进程强杀/后台冻结下的提交持久性、未提交回滚、WAL 恢复（真机）；SQLite 版本与 WAL-reset bug（3.7.0–3.51.2，3.51.3 修复）在目标设备是否包含修复。
2. `createTransaction` IMMEDIATE 行为、错误码（14800024/14800015/14800048）、2s busy 超时、单 store 单 Ability 约束与运行时强制；4 个事务对象上限。
3. 单行 2MB 实际读取边界/8MB 字符串截断、WAL 默认上限 512MB/自动 checkpoint 100 页/14800047 与长任务写入量、ResultSet 释放纪律、5000 行查询分页。
4. RDB 加密（每会话自持 key）/备份/恢复/rekey/删除、`VACUUM`/checkpoint 不可用（execute 白名单）、隐私擦除物理残留验证（真机）。
5. 每命令一事务的延迟/耗电/吞吐；长任务压缩调用对响应时间的影响（真机基准）。
6. 三 provider 的 reasoning/encrypted 内容跨协议可移植性、幂等能力（真实端点实测）。
7. token 估算校准与反事实成本（真实模型用量样本）。
8. 现有双循环/UI 迁移的真实业务不中断验证（build + harness + 真机）。
9. WorkingState 引用校验/渲染在 ArkTS 性能与内存；超长摘要/超长状态边界。
10. 外部 spill 文件在崩溃/配额/擦除下的行为（真机 fileIo 语义）。
11. `PRAGMA foreign_keys`/`secure_delete` 默认值、`quick_check` 性能、DDL-in-transaction 与 HandleSchemaDDL/RestartConns 交互（真机）。

---

## 21. Codex 同级定位与 Guncat 增强的边界（诚实声明）

依据 `research/30`（Codex 最新 main `cfbdbdcc`）：

- **Codex 已有、我们同构吸收的语义**：四层分离（模型可见历史/带外元数据/持久记录/压缩检查点）；latest checkpoint 不回退；prefix 压缩 + 后缀；投递水位只由常规响应推进；pending 输入不被摘要覆盖；工具结果按调用顺序写入；fork/revert 以边界为单位且不回滚外部副作用；服务端 usage 锚定与缓存命中。
- **Codex 没有、Guncat 为移动端更强保证自选增加的机制**（必须如实标为 Guncat 增强，不得称为“Codex 同款”）：持久化 `SendArmed`/`DeliveryUnknown`/`CancelledUnknown`；工具 `execution intent`/`ToolOutcomeUnknown`/批次封口；结构化 WorkingState 与引用/支持性校验；显式 GC 闭包与每会话加密擦除。前两者是对 provider 幂等/外部副作用未知的保守增强，后者是对工作记忆语义与移动端隐私的增强。
- Codex 的 `"aborted"`+UUIDv5 只用于投影补齐缺失输出；运行时取消产生带原因的正常结果。本设计区分二者。
- Codex 的 JSONL flush 不等同 fsync，且压缩安装存在 live/persist 非原子窗口；本设计用 RDB 单事务安装更强，但不能把该更强保证反写成 Codex 现状。
- 与 Codex 同级=同层级的工程能力与可证明性（架构、语义、事务、恢复、预算、验证、可观测），不是功能名称逐项相同；Guncat 的增强必须同样用故障注入/负对照证明，不能只写在文档里。

在这些关闭前，只能报告“宿主模型已验证/设计已评审”，不得宣称已达到 Codex 同级或真机可靠。

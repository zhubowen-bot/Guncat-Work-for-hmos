# 70 — 工作记忆保证方案：宿主执行证据台账（针对 240+ 不写 note 风险，提案；未批准不开工）

时间：2026-12-31 UTC（Round 26）
性质：设计提案，供用户/红队裁决；不改代码、不改 v7 主契约（除非用户/后续轮次采纳）。
背景：v7.12 §3.6 新增结构化摘要契约后可校验摘要格式/引用存在性，但**摘要仍是模型生成文本**；`working_note` 仍依赖模型主动调用 `save_note`。design/33 §6.3 的“240+ 步不写 note” Oracle 预计会暴露：失败尝试、已修改文件、验证结果、未验证问题无法被 host 保证。Codex research/69 也证实其摘要只是四要点自由文本、无结构校验；Codex 靠完整 rollout/工具状态/工作区恢复，而 Guncat 需要显式设计证据层。

## 1. 可选方案对比

| 方案 | 模型配合需求 | 能保证什么 | 风险/成本 |
|---|---|---|---|
| A. 现状：摘要自由文本 + 模型 save_note + 用户显式 pin | 高（需模型自觉写对） | 显式 pin 用户约束；其余依赖模型 | 240+ 不写 note 很可能失败；不能声称语义完整 |
| B. **宿主执行证据台账 execution_ledger（推荐增强）** | 无（自动从工具调用/结果元数据派生） | 失败/中止工具调用、改/建文件（若 adapter 提供 targetPaths）、已观察产物；不含模型主观决策理由 | 需工具回执/目标路径；旧工具无回执时只能覆盖部分，须标 `incomplete`；token 预算/渲染规则新面 |
| C. 工具结构化回执改造（adapter） | 无（工具/宿主提供） | targetPaths、exitCode、verificationOutcome、artifact hash；可驱动 `verified_fact/artifact_hint` | 需改 Guncat 工具层（未授权）；不能覆盖所有 shell 副作用，只能记录声明的/tool 报告的事实 |
| D. 自动抽取用户硬约束 pin | 无 | 普通用户消息自动不丢 | 误 pin/漏 pin 语义风险高；需要规则+UI 确认；不建议无产品裁决自动启用 |

## 2. 推荐设计：`execution_ledger`（host-owned，v1 最小可行）

### 2.1 数据来源与 schema（提案）
- `execution_ledger(entry_id PK, owner_thread_id, call_uid, tool_name, args_summary, result_status, error_class, abort_reason, target_paths_json, verification_outcome TEXT('pass'|'fail'|'unknown'), artifact_paths_json, result_payload_id, created_txn, created_seq, derived_from_items_hash)`；不可变追加；派生自 `tool_calls`/`items.function_call_output`/`result_meta_json`。
- **字段来源诚实**：`tool_name`、`call_uid`、`result_status`、`error_class/abort_reason` 来自内核 `tool_calls`（已有）；`args_summary` 取 args payload 的前 160 UTF-16 字符（仅摘要文本，不替代 args 原文）；`target_paths`、`artifact_paths`、`verification_outcome` 优先来自工具结果 `result_meta_json`（新增适配器字段 `targetPaths[]`、`artifactPaths[]`、`verificationOutcome`）；**若现有 Guncat 工具未提供，则字段为 null/空，并标 `adapter_fields_missing=true`**（不得猜测路径或验证结果；edit diff/select_artifact 的 meta 可被未来 adapter 解析，但 v1 不硬编码解析业务工具）。
- `aborted/unknown` 调用总是入台账（有 tool_name/args-summary/abort_reason），不需要 adapter；这自动兜底“失败尝试”不靠模型。
- 有 `result_status=error` 或 `state=aborted/unknown` 的条目优先保留；`verification_outcome` pass/fail 条目优先保留；artifact 条目按路径去重保留最近一次操作（modified/created）。

### 2.2 渲染与预算
- 每次压缩安装时从当前 prefix **和已存在台账中 active 条目**（按 owner_thread，fork 前缀过滤）构建 `execution_digest` 文本，**作为 M_new 的固定节**（在 pinned 之后、普通 facts 之前）或独立 Host 项（v7 无 host items，放 M_new 最合适；host 派生不可被模型改写）。格式：
  ```
  [EXECUTION LEDGER (host-derived; incomplete if adapter fields missing)]
  failures:
  - call=<callUid> tool=<name> status=error|aborted|unknown reason=<abort_reason/error_class> args="<160 chars>"
  files:
  - path=<relpath> last=modified|created|read by=<tool> call=<callUid>
  verification:
  - result=<pass|fail> call=<callUid> tool=<name> (only if adapter provided)
  ```
- 预算：`executionBudget = min(floor(0.08*hardWindow), 4000)` tokens；超出按优先级：未解决失败/阻塞 → verification fail → 最近 modified/created artifacts → 其他；被截断时写 `incomplete.execution_ledger=true` + `ledger_evicted_ids`（fact_events 或 event/checkpoint audit，不进 retained_facts family 也可只入 M 审计字段）；**pinned 不受影响**；M_new 总预算仍受 §4 限制，execution digest 计入 M_new token 预算（pinnedTokens 之外同 memoryBudget 或独立 profile budget；提案独立 `executionLedgerBudget` 字段进 profile? 建议固定函数，不改 profile_hash 除非字段加入）。
- 渲染不含完整工具输出（仍由 live 截断/raw_tail/full payload 保存）；只给定位/证据摘要；模型可从 transcript raw_tail/R_user 读原文；被压缩掉的原文仍可经会话检索工具（若存在）或审计查询，但主模型不可见；execution ledger 保留关键定位（callUid/tool/path），足够继续工作。

### 2.3 fork/压缩/清理
- 压缩安装时：新 M_new 的 execution_digest 从当前 thread **所有相关台账条目**（或 prefix+raw_tail 中尚未被 digest 覆盖？避免每次重复增长）：**采用“active ledger projection”**——台账全量保留在 DB，渲染时取当前 thread 最近 N 个未解决失败 + 最近 artifacts（按路径最后状态）+ verification outcomes；不依赖摘要是否提及；因此多次压缩后失败/文件仍在（直到被解决/路径更新/条目被显式标注 resolved？v1 只保留最近 N，标记 incomplete 当超出；可未来加 resolved）。
- fork：T2 按 prefix 过滤台账条目（call 所在 item 属于 T2 prefix）；owner_thread 复制新 entry_id 或派生投影，T1 保持不变；T1 archived 只读。**若不实现复制，T2 至少从 T2 可见 items 重新派生台账**（需保留 item→call 关系）。
- CleanupOldCheckpoints 不删 execution_ledger 行（审计/当前投影依赖）；随 thread 归档/整会话擦除；计入 storage 预算；stateDigest 是否纳入：建议纳入 `execution_ledger` 行（entry_id/call_uid/status/derived hash）以便恢复一致；或标为可派生派生视图不纳入 digest（若完全可由 items/tool_calls 重建，则无需持久表，压缩时现场计算；但需要 adapter 字段已存在 result_meta_json，也可现场取，表可省——**简化选项：不新增表，压缩时从 tool_calls+result_meta_json+items 现场计算 execution_digest（只读派生）**，fork/恢复天然一致，无额外 GC/digest。推荐先采用**现场派生**，不新增持久表；只有性能需要时才落表。)
- **修正：v1 建议派生而非持久化**——`buildExecutionDigest(thread, E, facts)` 在压缩安装事务内或预检阶段从 committed `tool_calls/result_meta_json/items` 查询（按 thread line host prefix；≤最近 N 条）生成文本，写入 M_new payload；checkpoint audit 记录 `execution_digest_hash/entry_count/incomplete`；无新表/新 GC/新 stateDigest 字段（payloads/audit 已有）——实现简单且不会与工具表漂移。

### 2.4 仍不能保证的项（诚实）
- 决策理由、主观发现、下一步计划仍无法由工具元数据自动推导 → 需摘要契约（模型生成）+ save_note（模型自愿）+ 用户 pin；240+ no-note Oracle 对这些项可能仍失败；如果要求绝对保证，需要模型侧强制结构化输出（每步要求模型返回 note？会增加输出成本/协议约束—另立产品决策）或宿主规划器（复杂）。
- 验证结果：只有工具 adapter 给出 `verificationOutcome` 才能自动保证 pass/fail；否则只能保留命令/输出与 `[unverified]` 标记，不能声称已验证。shell 任意命令的副作用/文件修改无法全部自动追踪（除非 adapter/文件观察层提供）。
- 隐私/安全：execution ledger 的 args_summary 可能含敏感参数（路径/命令）；与 transcript 一样受每会话加密/storage 规则约束；摘要文本脱敏策略需产品确认。

## 3. 建议决策顺序

1. **先采纳 v7.12 §3.6 SummaryContract**（结构+引用校验，失败不安装、usage/审计完整）——已写入。
2. **推荐采纳 §2.1/2.2 派生 execution_digest（不建新表）**：无模型配合即可兜底 failed/aborted calls 与（有 adapter 字段时）artifact/verification；对现有 Guncat 工具，v1 至少可自动保留失败/取消调用列表与 args 摘要（来自 tool_calls），artifact targetPaths 需 adapter 字段，验证结果标 unknown。把 `execution_digest` 作为 M_new 固定节，纳入 memoryBudget 或独立小预算；需产品/用户确认（复杂度小、无新表）。
3. 若 240+ no-note Oracle 仍失败（决策/发现/下一步），再决定：(a) 工具 adapter 回执改造（应用代码，未授权）；(b) 每步强制结构化 handoff 输出/协议约束；(c) 接受这些项由摘要模型生成 + Oracle 评估，不承诺绝对保证。
4. 以上均需在用户许可后加入 design/33 验证矩阵与执行测试；当前仍是提案，不自动开工/不自动改 Guncat 工具代码。

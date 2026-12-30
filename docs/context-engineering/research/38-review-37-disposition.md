# 38 — 对 research/37 复核的处置表（Round 5 修订 C）

对象：`research/37-recheck-35-closure.md`（P1-A..H 等）
规范性修订：`design/29-v5-spec-amendments-c.md`；同步修改 design/22/23/24/25/28、README。
状态：待 `v5-spec-attack` 复核；复核通过后进入宿主可执行模型（核心状态机/effects/恢复可并行）。

| Finding | 处置 | 位置 |
| --- | --- | --- |
| P1-A 全局 E_OPTIONS 误伤 turn | Turn 采样不做 handoff-fit 校验；只在 needsCompact 分支归一并可能 E_OPTIONS_COMPACTION；turn 仅 estimate≤threshold 与 Arm 硬门 | design/29 §1；design/23 §4.4；design/24 §5.1；design/22 §5.3 |
| P1-B Prepare base 容量拿不到文本 | working_states 新增 user_quote_tokens/host_tokens/model_tokens/total_tokens 四列，安装时写；Prepare 只读四列做容量检查，不读文本/不预加载 | design/29 §2.2；design/23 DDL/§4.4；design/24 §3.2 |
| P1-C 容量失败无限重试 | conversation_state 增 capacity_fail_count/capacity_blocked；容量类失败 job.error_class='capacity' 递增 capacity_fail_count（不动 compact_fail_count/compact_blocked），达 meta.capacity_max_attempts(默认2)→capacity_blocked=1；Prepare 返回 BLOCKED_CAPACITY_RETRY_NEEDED；orchestrator 收到 CAPACITY_REJECTED 不得自动重试；RequestCompaction retry/RollbackTo/成功安装清零 | design/29 §2.3；design/23 DDL/§4.4/§4.13/§4.12 |
| P1-D 容量上限/默认配置/inputReserve/长约束 | summaryMaxOutput=min(summaryModelMaxOutput,0.5*summaryContext,16384)；handoffDefault 自动夹到 min(0.3eff,12000,(avail-1024)/1.12, threshold-system-tools-256)；handoff<1024→E_OPTIONS_COMPACTION；userQuoteCap 显式产品容量（默认≤2400 tokens/handoff12000；提高 handoff 可扩）超则 BLOCKED_STATE_CAPACITY 提示提高/归档、不静默截断；prompt 要求长约束拆连续 verbatim 段覆盖所有约束句，无法完整表达须在 findings 明示，不声称自动语义完整 | design/29 §2.1/§2.4 |
| P1-E refs CJK 低估 | quoteDisplayChars=60（CJK 最坏 60 tokens/ref）；perModelAtomBudget=120+2*60+24=264；modelCap=0.45*stateAlloc → maxAtoms=floor(modelCap/264)（stateAlloc6000→10）；host perAtom=80+1*60+24=164、hostCap=0.15*stateAlloc → maxHostTotal=5/perFamily=2；stateJsonTokens+summary+512≤summaryMaxOutputTokens 仍独立硬门 | design/29 §3；design/24 step2/step7/§3.4 |
| P1-F 公式字段错误 | working_state_id→workingStates.get(...).payload_id；retained 由 retained_item_seqs_json {seq,itemId}→branchItems→items→payload_id 解析；行缺失→overall PROJECTION_UNAVAILABLE 只读而非低估；24 §5.1 同步 | design/29 §4；design/24 §5.1 |
| P1-G CommitUnknown 误伤 RecordCompactionOutput | ledger result 小信封记录 attempt/job stateAfter；恢复后状态相同→返回原结果（installed/failed_validation/stale 重建原结果）；仅状态被 RecoverStore 改写→INVALIDATED/RECOVERED_REQUIRES_NEW_RUN | design/29 §5 |
| P1-H 漂移簇 | 24: prompt 必含 authority:"model"、limits 10/2/120/480/60/2/5；删旧句 L116；错误码加 E_STATE_CAPACITY/E_OPTIONS_COMPACTION；§4/§5 引用 design/29；删 tailKeepTokens/旧 estimateProjection/问句；§6 pending 单列；§8 更新。23: DDL 新列/meta recover_attempt_seq/capacity_max_attempts；init writer_epoch=0；#16 历史≤当前；§4.4/§4.13 引 design/29。22: 删问号、手动清 flag 限 active_run NULL、tool budget 公式、§12.3 更新。25: threshold `>`、payloadRefs 字段、删 TODO。28: top 覆盖声明、§7/§9 由 29 覆盖。已跑漂移 grep（旧串仅剩否定/作废说明语境） | design/29 §6/§7；design/22/23/24/25/28 已改 |

## 新增回归（design/29 §8）
P1-A 小窗口 turn 成功；P1-B 四列容量检查；P1-C 连续容量失败停机/Retry 清零；P1-D handoff 自动夹取/容量阻塞；P1-E CJK refs/10 atoms；P1-F 字段解析 fuzz；P1-G installed 结果经 CommitUnknown 重建；P1-H 漂移 grep 空。

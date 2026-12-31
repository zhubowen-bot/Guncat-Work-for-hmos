# 40 — 对 research/39 的处置表（Round 6 收口）

对象：`research/39-recheck-37-closure.md`
修订：`design/29`（修订 C 收口）+ `design/23/24/22/25/28` 同步。

| Finding | 处置 | 位置 |
| --- | --- | --- |
| P1-B partial：硬阻塞含 total/host、四列未写 | 只硬阻塞不可退役 base：`user_quote_tokens > userQuoteCap` 或 `user_quote+min(host,hostCap) > stateAlloc`；host/model 超 cap 由宿主退役/模型 retire 在 validator 处理。§4.13 step1 INSERT working_states 显式写四列（validator 计算）。§4.4 base 行缺失→PROJECTION_UNAVAILABLE 只读。 | design/29 §2.2；design/23 §4.4/§4.13；design/24 §3.2 |
| P1-C partial：job 不写 capacity_fail_before、retry/rollback/install 不清 capacity | §4.4 job INSERT 加 `capacity_fail_before:CS.capacity_fail_count`；§4.12 retry 清 capacity_blocked/capacity_fail_count；§4.13 step6 安装清 capacity_blocked/capacity_fail_count；§4.10 step6 RollbackTo 清两者；容量失败按 job.capacity_fail_before+1 递增。 | design/23 §4.4/§4.10/§4.12/§4.13；design/29 §2.3 |
| P1-D partial：handoff≤handoffDefault 与“可提高”矛盾、硬顶 16384 | 定义 handoffMax=min(0.45eff,24000,floor((availSummaryOut-1024)/1.12),threshold-system-tools-256)；handoffDefault=min(0.30eff,12000,handoffMax)；options handoff 允许 1024..handoffMax；availSummaryOut=options.summaryMaxOutputTokens ?? min(modelMax,0.5*summaryContext,32768)（可显式上调至 32768/模型上限）；floor 后复验 1.12/1.0 关系直至满足或 <1024→E_OPTIONS_COMPACTION；UI 文案：提高 handoff（在 handoffMax 内）/换更大窗口或输出模型/回滚归档。 | design/29 §2.1；design/24 §5.1 |
| P1-G partial：postDigest 需覆盖 active_run_id/tool_calls | txn_ledger.result_json 记录 `postDigest=sha256(canonicalJson(affectedStateAfter))`；affected_digest_v1 至少含 state_version/active_run_id/run_generation、attempt 状态/hash/resolution、job+manifest、batch+本事务触达 calls 的 state/result_hash、input/rollback 行；恢复后重算比较：相同返回原结果（installed/failed_validation/stale 等），不同→INVALIDATED（BeginRun 清 active_run、BeginToolExecution 置 aborted/unknown 均会不同）。新增三条回归向量。 | design/29 §5 |
| P1-H partial 漂移 | 24：host 2/5、L129 E_OPTIONS→（保留 E_OPTIONS_COMPACTION 语境）、L302 引 design/29；22：FailAttempt prepared pre_send、fail_count 区分 prepared/capacity/armed、recovery prepared 写 metrics 不计次、spill 缺失 PROJECTION_UNAVAILABLE、顶部 C 声明；25：estimateProjection→estimateProjectionUpperBound、§7#4 标记已冻结；28：顶部覆盖声明 + §2/§3/§7/§9 标题下加“已由 29 覆盖/作废”（旧正文仅作历史，不再作为实现依据）。 | design/22/23/24/25/28/29 已改 |

剩余 P2（非阻塞）：旧句残留（历史引述/否定语境）、catalog 单写者/备份恢复入口、P2-34 等，见 design/29 §6/§7 与 research/33 §5；进入宿主模型第一版前不再阻塞，实现时保留接口占位。

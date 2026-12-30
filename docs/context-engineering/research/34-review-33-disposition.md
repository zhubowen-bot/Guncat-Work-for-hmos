# 34 — 对 research/33 的处置表（Round 3 修订 A）

时间：2026-12-31 UTC
对象：`research/33-adversarial-v5-schema-review.md`（P0 ×5、P1 ×36、P2 ×35）
处置文件：`design/27-v5-spec-amendments-a.md`（规范性修订）；同步修改 `design/22`、`design/23`、`design/24`、`design/25`。
状态：待独立复核（已请 `v5-spec-attack` 复核关闭情况；其复核结果另记）。

## P0（全部声称已关闭，待复核）

| Finding | 处置 | 位置 |
| --- | --- | --- |
| P0-1 幂等重放仍派发 effects | 规范：任何 replayed/幂等/审计返回 effects=[]；首次 committed transition 才带 effects，effectId 去重；SendRequest/StartToolCalls 只在首次 committed transition；业务幂等检查最先 | design/27 §1.1-1.3；design/23 §1.2、§4.5/4.6/4.11/4.13；design/22 §2.1/INV-C3 |
| P0-2 CommitUnknown 与恢复 sweep 冲突 | 任何重开先抢占新 writer_epoch + RecoverStore；之后账本只回答是否提交，禁止从 ledger 重放 effects；INV-C6；prepared 未发送安全重建链写明 | design/27 §2；design/22 §2.2/§11/INV-C4/C6；design/23 §1.2、§5.2 |
| P0-3 WorkingState 活性锁死 | host atoms 宿主持有/自动合并/上限退役；model atoms `retire` 列表；输出契约 `{schemaVersion,atoms,retire,summary}`；maxAtoms/summaryMaxOutput/stateAlloc 联动公式（stateAlloc 0.50，maxAtoms≈stateAlloc/perAtomBudget，默认约18；summaryMaxOutput = clamp(2*stateAlloc+summaryAlloc+1024,4096,16384) 且反推上限） | design/27 §3.1-3.3；design/24 §2.3/§3.1/§3.2/§5.1 |
| P0-4 长用户硬约束不可表达 | `maxUserQuoteTokens` 独立（默认480）不受 maxAtomTextTokens(120) 限制；长消息可拆多条连续 verbatim user_quote；hardConstraints/objective 只允许 user_quote 或 host；retained 优先包含 user_quote 引用消息，约束原文在 atom 永久保存 | design/27 §3.1-3.2；design/24 §3.2 step5 |
| P0-5 预算默认互超 | 可加总分配：state 0.50 / summary 0.12 / retained 0.25 / template余量13%；state+summary 实际大小确定后以 handoff−state−summary−模板实测重算 retained；final gate 作为断言；options 归一化校验 system+schemas+handoff+256≤threshold | design/27 §3.3；design/24 §3.2 step7、§4.2、§5.1 |

## P1 处置摘要（关闭/部分/延后）

| P1 | 处置 | 位置 |
| --- | --- | --- |
| P1-1 PrepareSampling 条件/≥>不一致 | 统一伪代码（`needsCompact`，统一 `>`）；manual idle 无 safeCut 时 estimate≤threshold/force=0→清 flag NO_WORK，否则 BLOCKED_BUDGET；blocked 下 manual 返回 BLOCKED_COMPACTION_FAILED | design/27 §4.1；design/23 §4.4；design/22 §5.3 |
| P1-2 CancelRun 与 idle job | CancelRun pre 包含 running job；CancelRun/CancelCompaction 均可取消 running job；同步 22/23 | design/27 §4.3；design/23 §4.9 |
| P1-3 compaction unknown 是否阻塞 | 明确阻塞集合仅 kind='turn' 的 4 态；compaction unknown 不阻塞、为审计债务、可随时 Resolve | design/27 §4.1/§4.2；design/22 §8.2/§11 |
| P1-4 summary_delivery_unknown 非法状态 | 删除该名称，统一 attempts.state='delivery_unknown' + kind + error_class；CHECK 枚举保持 11 值 | design/27 §2；design/22 §8.2/§11；design/23 §4.17 |
| P1-5 Prepare/BeginRun 阻塞枚举 | 抽出 HasUnresolvedTurnDelivery（turn 四态）与 NoOpenWork，Prepare/BeginRun/不变量 #6 统一引用 | design/27 §4.1；design/23 §4.4/§6 |
| P1-6 幂等读写在事务/视图位置 | 事务内 querySql 查 ledger，命中同 hash rollback 只读返回；业务键幂等不写 ledger/events/state_version；state_version 仅真实变更递增 | design/27 §1.2；design/23 §1.2 |
| P1-7 REQUEST_PLAN/SummaryPromptSpec 进 ledger 体积 | ledger.result_json ≤4KiB 小信封；大对象从 committed attempt/job 行重建，绝不新建 attempt | design/27 §1.4；design/23 §1.2 |
| P1-8 Arm COALESCE 覆盖 Prepare 元数据 | 新增 attempts.arm_meta_json；Arm 只更新 arm_meta_json；request_meta_json 保持 Prepare 内容；删除 requestId 冗余可选 | design/27 §4.2；design/23 DDL/§4.5 |
| P1-9 compaction arm 前失败/窗口 | FailAttempt(pre_send) 允许 prepared/armed；compaction 用 summaryProfile 窗口/输出预算；Arm 失败→FailAttempt(pre_send) job failed/fail_count/flags 保留 | design/27 §4.2；design/23 §4.5/§4.7 |
| P1-10 availability 失效锁死 | v1 不做 availability 降级：已安装引用 payload 永久根不删；external 缺失→PROJECTION_UNAVAILABLE 只读；INV-W3/22 §9.2 改写 | design/27 §3.1；design/22 §9.2/§13.1 |
| P1-11 继承 manifest/parent/证据措辞 | parent 链沿 lineage 可跨祖先/父 branch；version=parent+1；继承快照 refs 仅共享前缀内有效，fork 后证据不继承 | design/27 §3.4；design/22 §14.2/INV-K3；design/23 §6#11/#12 |
| P1-12 GC 根漏 JSON 引用列 | 新增 payload_refs 表，所有 payload 引用同事务登记；GC 以 refs 闭包为准；不变量扫描所有引用路径 | design/27 §5.1；design/23 DDL/§4.15 |
| P1-13 保留策略/512MB | 明确 v1 不自动删历史/审计，可配置软配额+storage_pressure 状态命令；超限阻塞/提示导出，不静默裁；归档导出后退役为后续版本 | design/27 §5.2 |
| P1-14 预算公式不一致/options 无校验 | 统一 0.50/0.12/0.25/template；删除0.65/0.7；options 归一化校验 E_OPTIONS；maxAtoms/maxHost/summaryMaxOutput 联动 | design/27 §3.3；design/24 §5.1 |
| P1-15 chooseSafeCut/validator 预加载 | Prepare 用 sizeBytes 上界（ceil(size/2)+8，含 inline）；validator 预加载所有相关 inline+external 文本，短只读分页事务，actor 不交错，超限 BLOCKED_BUDGET | design/27 §3.5/§4.1；design/24 §4.1 |
| P1-16 sealed 后同 hash 幂等/冲突审计 | 幂等检查先于 batch open/job state；冲突业务 rollback + 独立审计事务（写 ledger/event, effects=[]） | design/27 §1.3；design/23 §4.11 |
| P1-17 重复回执幂等键 | FailAttempt/ResolveToolOutcome/ResolveDeliveryUnknown/RecordCompactionOutput 幂等键与比较域冻结；responseHash 强制=sha256(raw) | design/27 §1.3 |
| P1-18 epoch fencing 落点 | 全部命令信封 actorEpoch，actor 校验；writer_epoch 递增；branches.epoch 声明为常量1不承担 fencing；persistent id 由 txnId 派生 | design/27 §1.1；design/23 §1.3/1.4 |
| P1-19 job 缺 limits/prompt/metrics 列 | compaction_jobs 增 options_json/metrics_json/prompt_version/prompt_hash；attempt_id UNIQUE；attempts 增 arm_meta_json；validator 只读 job.options_json；所有终态写 metrics | design/27 §4.2；design/23 DDL/§4.13 |
| P1-20 INSERT…SELECT rowcount | Rollback fork 改为逐条 INSERT + 同事务 SELECT COUNT(*) 校验；DDL 逐条 execute；INSERT 返回 rowid 不作 changes | design/27 §4.3/§5.3；design/23 §4.10/§5.1 |
| P1-21 初始化三态/DDL 事务 | 三态判据（全无/全有/user_version 不一致/部分→只读）；CREATE IF NOT EXISTS 幂等；两阶段 fallback；T16 真机门槛；schema_version 冲突只读 | design/27 §5.3；design/23 §5.1 |
| P1-22 payload_hash/内部 txn | payload_hash = {type,payload} 排除 txnId/epoch/now/派生id；重试同 payload；持久 id=派生(txnId,prefix,index)；内部命令 txnId/epoch 规则 | design/27 §1.1；design/23 §1.2/1.4 |
| P1-23 prepared 安全重发链 | 新增 CommitUnknown 后/取消后的重建链；FailAttempt 不允许 prepared response/unknown；pre_send 允许 prepared；统一 22/15 矩阵 | design/27 §2/§4.2；design/22 §6.1 |
| P1-24 archived branch 封口 | 明确受控可追加：仅 seal/ResolveToolOutcome/RecoverStore 为 open batch 追加 tool_result；前缀 1..forkSeq 不可变；其余命令禁写；22 措辞改写 | design/27 §3.4；design/22 §14.2；design/23 §4.11 |
| P1-25 RequestCompaction blocked/running retry | manual blocked 返回 BLOCKED_COMPACTION_FAILED；retry pre 无 running job/无 prepared/armed compaction attempt；清计数冲突处理；Set flags event | design/27 §4.3；design/23 §4.12 |
| P1-26 输出契约 22/24 不一致 | 22 §8.2 改为引用 design/24 §3 + design/27 §3.2 `{schemaVersion,atoms,retire,summary}` | design/22 §8.2 |
| P1-27 host atom 缺省矛盾 | 唯一：host atoms 由宿主继承/合并/退役，模型不得输出；E_BASE_ATOM_DROPPED 只对非宿主；全处统一 | design/27 §3.1；design/24 §2.3/§3.1/§3.2/§3.4 |
| P1-28 hardConstraints model 不可达 | 冻结：hardConstraints/objective 只允许 user_quote/host；模型提议放 findings/decisions；删除“继承 model hardConstraints” | design/27 §3.1；design/24 §3.2 step5 |
| P1-29 审计列/唯一约束 | DDL 增补 recovery_runs.finished_at/actor_epoch, gc_runs state/completed_at, inputs accepted_seq UNIQUE, manifests covered>=1, attempts response_id 唯一部分索引, attempts.job_id 索引, jobs attempt_id UNIQUE；payload_refs；recovery actions schema | design/27 §5.4；design/23 DDL |
| P1-30 metrics/查询字段/events 上限 | compaction_jobs.metrics_json 所有终态；before/after 定义（pending 单列不计 saved）；events/validation 16KiB、ledger result 4KiB 上限；retryCount 来源 | design/27 §1.4/§4.2；design/23 §4.13 |
| P1-31 RecordCompactionOutput 事务/预加载/raw 统一 | 预加载在事务前、校验+baseCAS+安装/失败同一写事务；只接受 rawOutputPayload（无 candidateJson）；raw 保留所有终态；responseHash 强制；幂等最先 | design/27 §4.2/§3.5；design/23 §4.13 |
| P1-34 UTF-16/lone surrogate/offset | 统一 UTF-16 code unit；拒绝 lone surrogate；offset=indexOf；quoteHash utf8；prompt 明示从解码文本复制 | design/27 §3.5 |
| P1-35 external上界/校准/safety | 证明与前提写入；sizeBytes=文本UTF-8字节；est_v1 最坏 0.5 token/byte；safety 默认10% window；cal_v1 冻结 | design/27 §3.3/§3.5；design/25 §2 |
| P1-36 output 幂等/job-attempt 归属/attempt_id 唯一 | 幂等前面；jobs.attempt_id UNIQUE+索引；attempts.job_id 索引；responseId 唯一处理 | design/27 §1.3/§5.4；design/23 DDL/§4.13 |

## P2 已记录/延后

P2-1 retained 最小阈值删除（design/27 §5.5）；P2-2 tailKeepTokens 未使用（记待清理）；P2-3 错误码重叠（design/27 §7）；P2-4 limits 从 job 读取并记录；P2-5 tool_result meta 统一 completed/aborted+resolvedBy；P2-6 AUTOINCREMENT 说明保留；P2-7 IN 分块/空集；P2-8 比较规则与 SELECT 事务；P2-9 fn(29) 规则；P2-10 分页/ResultSet；P2-11 ledger 覆盖所有 events（含审计/init/claim/recover）；P2-12 recovery actions schema/stateDigest 规范（design/27 §5.5）；P2-13 摘要算法向量（后续）；P2-14 wire 开销由 safety/actual 兜底；P2-15 working_states 跨 branch 允许；P2-16 candidate_payload_id 命名；P2-17 run_generation 仅审计；P2-18 inherited manifest origin 不要求 branch_id 相等；P2-19 CancelRun 归属断言；P2-20 只读返回不写 ledger；P2-21 版本常量表后续；P2-22 catalog 属于 P1 边界：由 StoreRegistry 全局单 actor 串行写，catalog 初始化/迁移待冻结（登记）；P2-23 inputs.kind 枚举 sourceKind=kind（design/27 §5.5）；P2-24 status 转移与 storage_pressure 命令（design/27 §5.2）；P2-25 summaryModel 缺省回退主模型并写 summaryProfile；P2-26 pricing 后续；P2-27 审计时钟说明；P2-28 空 recovery 不写行；P2-29 delivered 语义文案；P2-30 blocked 复位；P2-31 RecoverStore CS 文字已改为确定语句；P2-32 工具预算 min(8000,0.15eff) + full 一律 external；P2-33 payloads 行直接删除、blob_files 承担外部状态机；P2-34 gc_runs deleted_json schema（后续）；P2-35 blob path 相对 spill 目录/不得越界。

## 待复核

已发送给 `v5-spec-attack` 复核上述关闭；复核结果写入本文件末尾（若下一轮返回）。

# 36 — 对 research/35 复核的处置表（Round 4 修订 B）

对象：`research/35-recheck-33-closure.md`（P0-N1 + P1-N1..N5 等）
规范性修订：`design/28-v5-spec-amendments-b.md`；同步修改 `design/22/23/24/25`、`README.md`。
状态：待 `v5-spec-attack` 复核关闭。

| Finding | 处置 | 位置 |
| --- | --- | --- |
| 新 P0-N1 继承 user_quote 无合法回显 | 模型输出所有 atom（含继承 user_quote/model）统一写 authority="model"；继承原子不可变比较仅 {family,text,refs}（不含 authority）；宿主保留 base.authority/support/provenance；新 atom 仍按 exact quote 升级；prompt 明示；第2次压缩正/负向量 | design/28 §1；design/24 §3.1/§3.2 step3/step5 |
| P1-15 预加载键集/继承 refs 复核/不交错 | 继承 refs 仅查 itemId 在本 prefix、seq≤safeCut、payload 元数据存在，不重读旧文本不重验 quote；新 refs 做精确 quote 校验，文本预加载；预加载键集明确（base state/summary + range items 全部 + seq≤safeCut 全部 user_message + host 元数据）；actor 串行不交错，资源上限 4MiB/BLOCKED_BUDGET | design/28 §5；design/24 §3.2 step4 |
| P1-12 payloadRefs 视图/meta 引用格式 | CommittedView 增 payloadRefs；request_meta/arm_meta 用 payloadRefs:[{payloadId,kind}] 结构化字段并同事务登记；不变量递归扫描 *PayloadId 必须能找到 refs 行 | design/28 §6；design/23 §5.3 |
| P1-22 内部 txn/epoch/不变量#16 | init: txnId=internal:init:1:<derived>, actor_epoch=0, writer_epoch=0；claim: txnId=internal:claim:<newEpoch>, actor_epoch=newEpoch；recover: internal:recover:<epoch>:<seq>, actor_epoch=epoch；不变量改为历史 ledger actor_epoch ≤ 当前 meta.writer_epoch、当前信封 == 当前 | design/28 §7 |
| P1-30 job 全终态 metrics | FailAttempt(compaction)、CancelRun/CancelCompaction、RecordCompactionOutput(invalid/stale/installed)、RecoverStore 均写 job.metrics_json（before/after|null/retryCount/installed/reason/errorClass/usage/cost/duration）；schema 列已具 | design/28 §8；design/23 §4.7/§4.9/§4.13/§4.14/§4.17 |
| P1-N5 recovered_prepared 不计次 | RecoverStore 对 prepared compaction job：failed error_class='recovered_prepared'、metrics、不递增 compact_fail_count/不 blocked、保留 flags；armed summary unknown 才计次；prepared turn 不受影响 | design/28 §8；design/23 §4.17 |
| P1-27 旧句矛盾 | design/24 §2.3 删除“输出缺 host id→E_BASE_ATOM_DROPPED”；host atoms 不输出、宿主合并 | design/24 §2.3（已改）；design/28 §10 |
| P1-17 ResolveDeliveryUnknown 幂等 | pre 幂等最先：(attemptId,action) 已 abandoned 同 resolution→replayed effects=[]；不同→独立审计 + ALREADY_RESOLVED；删 error_message 拼接 | design/28 §10；design/23 §4.8（已改） |
| P1-N1 user_quote 容量/stateAlloc/summaryMaxOutput 冲突 | 预算 v2：stateAlloc 内 userQuoteCap=.40*stateAlloc、hostCap=.20、modelCap=.40；base 不可退役超 cap → Prepare 只读 BLOCKED_STATE_CAPACITY（不建 job/不写 ledger/不计次/不 blocked）；候选容量类错误不递增 fail_count；取消 maxUserQuoteAtoms 固定上限，受 userQuoteCap+maxQuoteChars 约束；summaryMaxOutput 不足 2*stateAlloc+summaryAlloc+1024 → E_OPTIONS，禁止挤占不可退役 base | design/28 §2；design/24 §3.2 step7/§5.1 |
| P1-N2 maxAtoms/refs 最坏预算 | quote 渲染显示前120 UTF-16 code units（完整 quote 存 JSON）；同时校验 stateRenderTokens ≤ stateAlloc/子配额与 stateJsonTokens+summary+512 ≤ summaryMaxOutputTokens；perModelAtomBudget=120+2*60+24=264；maxAtoms=clamp(floor(modelCap/264),2,32)（stateAlloc6000→9）；maxRefsPerAtom=2；maxHostAtomsPerFamily=3/Total=6 | design/28 §3；design/24 §2.3/§3.2 step2/step7 |
| P1-N3 estimateProjectionUpperBound 字段公式 | 明确定义 U(textSizeBytes)=ceil(bytes/2)+8；逐项列出 system/toolSchemas/模板/state/summary/retained/suffix items/pending/8 overhead；所有 Prepare 预算、chooseSafeCut 输入预算、base 容量估算使用同一式 | design/28 §4；design/24 §4.1/§5.1 |
| P1-N4 CommitUnknown 作废重建 | 若账本命中但业务对象被 RecoverStore 终态/作废，返回 INVALIDATED/RECOVERED_REQUIRES_NEW_RUN，不重建 REQUEST_PLAN/SummaryPromptSpec；orchestrator 新 BeginRun/Prepare；仅恢复后仍有效对象可只读重建 | design/28 §9 |
| P2 漂移 | design/24 数值/阈值/old min4096 已同步；design/25 ≥→>（阈值比较）、cal_v1/TODO 清理；design/27 option_json/prompt_version 字段与 DDL 对齐；prompt 需含 authority:"model"；AcceptInput 不接受 inputId；gc_runs.state in_progress/committed；tailKeepTokens 删除；design/23 §4.8 同步 | design/28 §10；design/23/24/25 已改（部分记待实现时对齐） |

## 新回归向量（design/28 §11）

1. 第 2 次压缩 user_quote 回显（authority=model 成功、最终 authority 仍 user_quote）。
2. 长约束容量/stateAlloc/summaryMaxOutput：E_OPTIONS、BLOCKED_STATE_CAPACITY（不计次）、capacity 失败不计次、300-token 约束连续3次压缩保留。
3. maxAtoms 最坏预算与 quote 显示截断（stateAlloc 6000→maxAtoms 9；9 atoms +1 拒绝；stateJson+summary≤summaryMaxOutput）。
4. estimateProjectionUpperBound fuzz 1000 例 ≥ 真实渲染 token。
5. 预加载继承 refs（旧 external 不读、新范围外 ref 拒绝、base 缺 payload 元数据 E_REF_MISSING/只读）。
6. payloadRefs 登记/GC 根/dangling/未登记 *PayloadId 被不变量发现。
7. 内部 txn epoch（init 0/claim 新/recover 当前；历史 ≤ 当前）。
8. job metrics 全终态必填；recovered_prepared 不计次。
9. CommitUnknown 已提交 Prepare 被恢复作废 → INVALIDATED 不返回 plan。
10. 漂移检查（160/6、0.65/0.7、≥ threshold、summary_delivery_unknown 等空）。

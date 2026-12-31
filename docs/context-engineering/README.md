# Guncat Work 上下文工程研究档案

本目录是 Guncat Work 长期 Agent 工作记忆／上下文子系统的研究与设计档案。原始资料来自上一阶段 Codex 可视化目录
`C:\Users\a1519\.codex\visualizations\2026\12\30\01a2c630-7dcb-74d0-9595-cbabbfec1323`，已完整复制到工作树
`docs/context-engineering/` 下；原始目录未删除。

> **当前状态（2026-12-31，v8 初稿已落地 PR #217）**：现行架构为 `design/34-v8-decision-aligned-architecture.md`，已落地实现、验证入口与交接见 `design/35-v8-implementation-status-and-handoff.md`；生产内核位于 `entry/src/main/ets/context/`，已接入 `ChatViewModel` 活跃驱动循环，独立验证工程位于 `test/context-kernel-v8/`，一键回归 `tools/context-kernel-check.ps1`（port + 内核/系统测试 + harness + 真实 ArkTS/HAP 构建）。`entry/src/main/ets/context/ContextCompression.ts`/`ContextCheckpoint.ts` 旧六节契约与 JSON 检查点仅作历史资料保留，活跃路径不再调用。
>
> 下方“当前状态（2026-12-30）”及 `design/22–32`、`research/*`、`design/33` 为**历史研究资料**，保留原文不删；其中描述的阶段状态（未授权/未开工/v6 候选等）不代表当前实现状态。

## 历史状态（2026-12-30，接续轮；仅作资料）

- 阶段：**架构重设与自证（不开工）**。用户 Round 7 明确叫停开工：宿主模型文件 `test/context-kernel-v5/` 已全部删除，不创建生产/验证代码。Round 8-9 直接深读 Codex 源码后形成 **Lean v6 架构方向（design/30）**，取代 v5（design/22-29）作为主线候选；v5/22-29 保留作反例与细节资料。见 `research/41-readiness-audit.md`、`research/42-codex-core-deep-read-and-v6-direction.md`。
- 工作树：`refactor/context-engineering`。候选实现检查点 `b08e26d` 仅作取证材料，不是验收基线。
- 存储路线：`design/21-storage-route-decision.md` 已裁决采用**每会话独立 HarmonyOS RDB/SQLite store + 单写者 actor +
  `txn_ledger` + 显式闭包 GC + 每会话加密/密钥销毁擦除**，放弃自建帧日志（design/13 §9/§10 作废）。
- `design/22-coherent-v5-architecture.md` 是 v5 总体架构候选稿（已纳入 `research/29-32` 的硬规则与纠错）。
- `design/23-relational-schema-and-commands.md`：每会话 RDB 完整 DDL、状态枚举、全部命令转移表、CAS/SQL 模板、启动恢复/GC/擦除协议、不变量校验清单、StoreAdapter 接口。
- `design/24-working-state-compaction-projection.md`：WorkingState 规范、模型输出契约、`validateCompactionCandidate` 校验顺序与错误码、`chooseSafeCut`/retained/`HistoryProjection` 渲染、`est_v1` 估算与预算。
- `design/25-budget-cost-and-calibration.md`：上下文/计费/价值三账、`cal_v1` 校准、压缩净收益公式、反事实成本实验与审计回答映射。
- `design/26-verification-matrix-and-host-model.md`：L0-L5 验证矩阵、确定性场景、故障注入点、长程/反事实门槛、协议 golden、进入内核实现前的验收条件与宿主模型实施顺序。
- 独立对抗审查 `research/33` → 修订 A `design/27` → 复核 `research/35` → 修订 B `design/28`（关闭 P0-N1）→ 复核 `research/37` → 修订 C `design/29` → 复核 `research/39` → Round 6 收口（research/40）。**Round 7 用户叫停开工**：当前规格仍是“待实现前再审视”的候选，不是开工许可；自审见 `research/41-readiness-audit.md`——需先做 Codex 深读与架构收敛，不再用补丁式修订自我认证。
- `design/13-coherent-v4-architecture.md` 是上一阶段主线候选（v4，自建 Journal 路线），已标注 superseded，正文保留。

## 目录

| 路径 | 内容 |
| --- | --- |
| `design/` | 目标架构演进稿（00-12 已被上一阶段标为 superseded；13 为 v4 主线候选；18-20 为并行稿/收敛与成本稿） |
| `research/` | 源码取证、对照研究、对抗审查、协议证明、迁移与验证设计、阶段交接 |
| `research/27-stage-conclusion-handoff.md` | 上一阶段交接报告（最新） |
| `research/26-handoff-to-next-model.md` | 上一阶段前序交接报告 |
| `research/29-rdb-platform-evidence.md` | 本轮：HarmonyOS RDB/SQLite 事务地基证据 |
| `research/30-codex-context-evidence.md` | 本轮：Codex 上下文源码机制独立核验 |
| `research/31-adversarial-v4-rdb.md` | 本轮：v4 迁移到 RDB 的对抗反例与硬规则 |
| `research/32-guncat-integration-forensics.md` | 本轮：目标工作树现有调用链、存储与测试载体取证 |
| `research/33-rdb-host-probe.md`（待写） | 宿主 SQLite 探针说明；当前结果见 `evidence/lab/rdb_host_crash_probe.result.txt` |
| `design/21-storage-route-decision.md` | 存储路线裁决（RDB 取代自建 Journal；含证据、提交协议、去留清单、待验证项） |
| `design/22-coherent-v5-architecture.md` | v5 总体架构候选（RDB 事务内核、状态机、压缩/WorkingState、恢复、GC/擦除、验证） |
| `design/23-relational-schema-and-commands.md` | v5 关系 schema/命令转移/恢复/GC 规格 |
| `design/24-working-state-compaction-projection.md` | v5 WorkingState/压缩校验/投影/估算规格 |
| `design/25-budget-cost-and-calibration.md` | v5 三本账/校准/反事实成本规格 |
| `design/26-verification-matrix-and-host-model.md` | v5 系统级验证矩阵与验收门槛 |
| `design/27-v5-spec-amendments-a.md` | **规范性修订 A**：关闭 research/33 的 P0/P1（冲突时以此为准） |
| `design/28-v5-spec-amendments-b.md` | **规范性修订 B（最高优先）**：关闭 research/35 的 P0-N1/P1-N1..N5/P1-15 等 |
| `design/29-v5-spec-amendments-c.md` | **规范性修订 C（最高优先）**：关闭 research/37 的 P1-A..H（Turn/Compaction options 分离、预算 v3、容量停机、estimate 公式、CommitUnknown 作废、漂移清理） |
| `research/33-adversarial-v5-schema-review.md` | v5 规格对抗审查（P0×5、P1×36、P2×35 及 14 条测试向量） |
| `research/34-review-33-disposition.md` | 对 33 的逐条处置表 |
| `research/35-recheck-33-closure.md` | 对 34 处置的独立复核（1 新 P0 + 6 残余 P1） |
| `research/37-recheck-35-closure.md` | 对修订 B 的独立复核（无新 P0；P1-A..H） |
| `research/38-review-37-disposition.md` | 对 37 的逐条处置表 |
| `research/39-recheck-37-closure.md` | 对修订 C 的独立复核（无 P0；P1-B/C/D/G/H partial） |
| `research/40-review-39-disposition.md` | Round 6 对 39 的收口处置表 |
| `research/41-readiness-audit.md` | **Round 7 自审与停手记录**：为何删除 host model 文件、当前证据缺口、Codex 源码直接核对、架构结构性批评与下一步 |
| `research/42-codex-core-deep-read-and-v6-direction.md` | **Round 8 主线直接深读 Codex 源码 + v6 精简架构方向**（四层分离/CompactedItem replacement_history/RetainedContext/输入队列/工具/回滚/rollout reconstruction 对照 v5 过度设计） |
| `design/30-lean-v6-architecture.md` | **Lean v6 主线候选**：不可变转录 + 精确 replacement_history 检查点 + host-owned bounded RetainedContext + 最小输入/副作用围栏；取代 v5 作为主线；待反例与验证，未开工 |
| `design/31-lean-v6-precise-architecture.md` | **Lean v6 精确规范（v6.1，现行主线候选）**：补齐 thread_state/CAS、投影显式向量顺序、suffix 边界、fork 继承/raw 展开、replacement 唯一构造、pending 两类、Memory Facts 预算与 pinned 约束、模型协议切换、token 估算与 usage 分层、审计读模型、CommitUnknown 恢复协议；回应 research/43 的 P0/P1，仍待复审与验证，未开工 |
| `design/32-lean-v6-precise-architecture-v62.md` | **SUPERSEDED BY design/34 v8**：v7.11 基础/细节保留；v7.12–v7.15 SummaryContract、recentImageUserTurns、hostLatestBlock 前置、小窗口阈值被用户否决；保留作反例/工程细节 |
| `design/34-v8-decision-aligned-architecture.md` | **v8 用户裁决对齐主线（现行）**：缓存前缀逐字节稳定为第一不变量（INV-CACHE1–4）；Files API file_id 首请求前持久绑定、无 base64 落库、无 recent-3 图片裁剪；摘要回 Codex 式自由文本+基本校验（废弃 SummaryContract）；运行时快照/项目说明仅变化时追加历史末尾（保留现有缓存友好做法）；硬约束显式 pin、模型自觉 notes+摘要（否决 execution ledger）；Fork-only；256MB/保留8；固定 1M 预算不支持小窗口；验证工程已获许可 |
| `design/33-validation-system-design.md` | **可执行验证体系设计（只设计、不建代码）**：验证 harness、确定性模型桩、故障注入断点矩阵、并发交错、300 步长程/语义 oracle/240+ 不写 note oracle、协议切换 golden、token 校准与反事实、性能/真机 RDB T 清单、再开工证据门控 |
| `research/73-v7-14-adversarial-review.md` | 红队对 v7.14 复审：P0=0，6 条摘要契约技术 P1（§3.2 COMPACTION_REQUEST 回归删除、§3.4 旧公式/旧 plan、纯 marker 证据被误拒、4 字符/taskComplete 绕过、factAlias 多跳/身份未定、plan facts active/projected 冲突）+ §11 门禁；v7.15 据此修订 |
| `research/72-v7-13-adversarial-review.md` | 红队对 v7.13 复审：P0=0，6 条摘要契约技术 P1（近空 goal/next_steps 绕过与 step6 冲突、effectiveSummaryMaxOutput 多名字/公式不统一、hint 未闭合/预算三套、旧 fact 多跳 fork/superseded 无映射、512 下限不足 32 pinned 长 ID、facts 冻结/安装驱逐悬挂引用）+ §11 门禁；v7.14 据此修订，并修正主线自查发现的 superseded 事件方向错误 |
| `research/71-v7-12-adversarial-review.md` | 红队对 v7.12 复审：P0=0，10 条摘要契约技术 P1（raw payload 无 ref 闭包、全空摘要通过、旧引用/pinned raw_tail 误拒、输出下限缺、hint 不入 plan/digest、sections 256KiB、错误码枚举、fork 三列、路径语法不可判定）+ §11 门禁；v7.13 据此修订 |
| `research/70-execution-ledger-proposal.md` | 240+ 不写 working_note 风险的工作记忆方案提案：推荐派生 execution_digest（失败/abort 调用自动兜底、adapter targetPaths/verificationOutcome 可选、无新表/新 GC）；诚实列出决策/发现/下一步仍需 summary/notes/oracle；待用户裁决 |
| `research/69-codex-summary-contract-and-tests-evidence.md` | Codex 摘要 prompt/SUMMARY_PREFIX 源码取证 + compaction 测试清单（core/src/compact_tests.rs、core/tests/suite/compact.rs、compact_resume_fork.rs）：Codex 仅四要点自由文本无结构校验；列出 v7/design33 需补的失败/重启/连续压缩/切模型/推理 token 等测试与差异（超长 user 截断/hooks） |
| `research/43-v6-adversarial-review.md` | 红队对 Lean v6 方向稿的独立反例攻击（6 P0 + 13 P1 + 9 P2；非通过证书） |
| `research/44-codex-turn-tools-revert-evidence.md` | Codex turn 请求构造/工具顺序/revert/阈值/RetainedContext 真实定位的只读源码取证（662 行） |
| `research/45-v6-self-attack-notes.md` | 主线对 v6 的自我攻击（checkpoint 顺序语义/fork sequence/回滚工作记忆/notes 可靠性等结构性缺口） |
| `research/46-v6-corrections-from-codex44.md` | 44 号取证对 design/30 的纠错（RetainedContext 不是主模型记忆；pending 顺序；revert/阈值/工具批次为 Guncat 增强等） |
| `research/59-v7-evidence-matrix.md` | v7.4 开工前证据矩阵（逐条六/七条标准：已证/未证/阻塞项；红队循环 43→61 共 14 轮 P0 收敛 6→0、61 后仅剩 §11 门禁 P1；不等于执行证明；诚实结论当前无开工自信） |
| `research/62-codex-remote-worldstate-scope-evidence.md` | 只读 Codex remote compaction/WorldState/rollout pagination/legacy ThreadRolledBack/多模态推理取证（388 行）：opaque remote 可排除、文件级 rollout 可排除但需最小读分页、legacy 可排除但条件明确、WorldState 全套可延后但最小 host context 必须纳入；usage-on-response/摘要降级/fork/revert 差距 |
| `research/61-v7-3-adversarial-review.md` | 红队对 v7.3（design/32）复审：P0=0；仅 1 条 P1 属 §11 用户/证据门禁，无新的非门禁技术性 P0/P1；核实 research/59 诚实性与 hdc 证据；v7.4 仅同步 P2 文字/版本 |
| `research/65-v7-7-adversarial-review.md` | 红队对 v7.7 复审：P0=0，13 条技术 P1（旧 4.5.2 双版本、组原子未落 §2.3/3.4/6、RecordToolResult 无附件、compaction fingerprint 缺 host、host tail 破坏推理前缀、host 预算未入 windowEstimate、BLOCKED_REASONING 缺契约、snapshot payload 无 payload_refs、thread_version 缺 delivery、usage_observations 无入口、RecordCompaction 幂等顺序、spill 预算公式缺 .spill、host 渲染未绑定 rendered text）；v7.8 据此修订 |
| `research/68-v7-10-adversarial-review.md` | 红队对 v7.10 复核：**P0=0、技术性 P1=0**；仅剩 §11 门禁 P1-68-1 + P2 清理；确认 67 的 staging payload_refs/stateDigest 与 sealToolBatch 全路径修复关闭 |
| `research/67-v7-9-adversarial-review.md` | 红队对 v7.9 复审：P0=0，2 条技术 P1（staging payload 无 payload_refs/Cleanup 可回收丢图；CancelRun/ResolveToolOutcome 封口未消费 staging）+ §11 门禁 + P2；v7.10 据此修订 |
| `research/66-v7-8-adversarial-review.md` | 红队对 v7.8 复审：P0=0，5 条技术 P1（INV-RC1 旧句残留、CompleteAttempt 未应用 usageObservations、projectVisible blocks/estimateProjection 重复计数、BLOCKED 契约缺 Arm/Record/UpdateHost/Fork、RecordToolResult 附件无 staging + soft/hard 问号/双 flag）+ §11 门禁；v7.9 据此修订 |
| `research/64-v7-6-adversarial-review.md` | 红队对 v7.6 复审：P0=0，18 条技术 P1（effectiveDelivery、附件原子组、图片策略/为什么旧图丢组、profile 缺字段、tool image、marker 假可达、UpdateHostContext 可插工具中间、host 三协议位置、synthetic/host 重叠、system_context 物化冲突、reasoning 哈希未定义、Anthropic 阻塞、分页 seq 冲突、H_replay 伪 item、迟到 usage 漏计、流式 usage 覆盖、摘要缺完整校验、spill 预算冲突）+ §11 门禁 + P2；v7.7 据此修订 |
| `research/63-guncat-context-callchain-evidence.md` | 只读实查 Guncat 现有上下文/压缩调用链：buildWorkLoopMessages/compactWorkHistoryIfNeeded 全在 ChatViewModel；Conversation JSON 合并写 + 无 RDB txn；固定 1M/0.85/2M chars/16000 字符保留/12 keep；自动失败兜底裁剪；多模态/思考签名/合成前缀/spill 接入缺口（→ v7.5 §4.5） |
| `research/60-v7-2-adversarial-review.md` | 红队对 v7.2（design/32）复审：P0=0，2 个 P1（freed_bytes 两套口径、§11 门禁）+ 残余 P2；核对 research/59 证据矩阵诚实但滞后并指出 hdc/PATH 证据需补；v7.3 据此修订 |
| `research/58-v7-1-adversarial-review.md` | 红队对 v7.1（design/32）复审：P0=0，2 个 P1（Cleanup 重选 pending_delete/deleted 破坏 gc_run_id 幂等与 freed 归集、§11 门禁）+ 残余 P2；v7.2 据此修订 |
| `research/57-v7-0-adversarial-review.md` | 红队对 v7.0（design/32）复审：P0=0，3 个 P1（M_T2 pinned 未覆盖 AskUser 源、ResumeGc 已 deleted id 破坏幂等重试、§11 门禁）+ 残余 P2；v7.1 据此修订 |
| `research/56-v6-9-adversarial-review.md` | 红队对 v6.9（design/32）复审：P0=0，3 个 P1（AskAnswer 无法被 Pin/R_user 保留、INV-G1 残留、§11 门禁）+ 残余 P2；v7.0 据此修订 |
| `research/55-v6-8-adversarial-review.md` | 红队对 v6.8（design/32）复审：P0=0，3 个 P1（§8 残留“及其 payload”短语、verified_answer 未覆盖、§11 门禁）+ 残余 P2；v6.9 据此修订 |
| `research/54-guncat-tool-receipts-evidence.md` | Guncat 工具回执/FileObservation 实查：ToolExecResult.meta 仅 edit diff/select_artifact artifacts，无通用 verified_fact/artifact_hint 回执；FileObservation 进程内 Map 非持久证据 |
| `research/53-v6-7-adversarial-review.md` | 红队对 v6.7（design/32）复审：P0=0，3 个 P1（§8 Cleanup 旧文本矛盾、ResumeGc 未入 readonly 允许矩阵、§11 门禁）+ 残余 P2；v6.8 据此修订 |
| `research/52-v6-6-adversarial-review.md` | 红队对 v6.6（design/32）复审：P0=0，2 个 P1（external GC 与 RecoverStore 单事务/postDigest 冲突、§11 门禁）+ 残余 P2；v6.7 据此修订 |
| `research/51-v6-5-adversarial-review.md` | 红队对 v6.5（design/32）复审：P0=0，3 个 P1（§5 BeginRun 旧 hasWork、external GC 未落 §7、§11 门禁）+ 残余 P2；v6.6 据此修订 |
| `research/50-v6-4-adversarial-review.md` | 红队对 v6.4（design/32）复审：1 个新 P0（after_item user_message sampled → hasWork 假→NO_WORK）+ 3 P1（M_T2 pinned 重复、corruption readonly 被 Refresh 清掉、§11 门禁）；v6.5 据此修订 |
| `research/49-v6-3-adversarial-review.md` | 红队对 v6.3（design/32 @2ff5bd7）复审：2 个新 P0 + 7 个 P1（fork T2 初始化、无前缀真值表/flags 死锁、compaction digest、postDigest 时点、缺列/gc_runs、readonly 矩阵、pinned 重复、AcceptInput 并发）；v6.4 据此修订 |
| `research/48-v6-2-adversarial-review.md` | 红队对 v6.2（design/32）复审：5 个新 P0 + 10 个 P1；确认 mechanics 落地但命令/尾块/fork/单段摘要/stateDigest 等仍未闭合；v6.3 据此修订 |
| `research/47-v6-precise-adversarial-review.md` | 红队对 v6.1（design/31）复审：5 个新 P0 + 12 个 P1；确认 43 的 P0-1/2/4 核心已关；仍阻塞开工 |
| `evidence/lab/` | 宿主验证实验（当前含 Node 内置 SQLite 的真实崩溃/CAS/写锁探针与结果） |
| `ocla.txt` / `ocla.html`、`cookbook_evidence.md` | 上一阶段保留的参考资料 |
| `evidence_review.py`、`test_evidence_review.py` | 上一阶段保留的证据复核脚本 |

## 阅读顺序

1. `research/27-stage-conclusion-handoff.md`（上一阶段结论与禁止回退的裁决）
2. `design/13-coherent-v4-architecture.md`（v4 全套逻辑设计；存储协议章节将被 v5 替换）
3. `research/29-rdb-platform-evidence.md`、`evidence/lab/rdb_host_crash_probe.result.txt`（存储地基证据）
4. `research/31-adversarial-v4-rdb.md`（迁移反例与硬规则）
5. `research/30-codex-context-evidence.md`、`research/32-guncat-integration-forensics.md`（对照与集成接缝）
6. 下一步产生的存储决策记录与 v5 架构（见目录新增文件）

## 约束

- 所有历史文档保留，可标 `superseded`，不删除。
- 当前不修改主工作区 `docs/goal-objective.md`，不触碰 PR，不推送。
- 研究文档中的源码行号以工作树 `refactor/context-engineering` 为准。

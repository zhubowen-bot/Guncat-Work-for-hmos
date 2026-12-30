# 26 — 给下一模型的交接报告

> **[已过时但保留作史料 — 2026-12-31]** 本文所述“design/13 为唯一主线、未迁入仓库 docs、禁止任何代码/提交”等状态已被后续轮次取代。现行入口见 `design/21-storage-route-decision.md`、`design/22-coherent-v5-architecture.md` 与 `README.md`；原始资料已复制入工作树 `docs/context-engineering/`。

时间：2026-12-30 UTC
性质：用户要求停止当前模型并交接；本文不是完成声明。
目标：继续 `C:\Users\a1519\.codex\attachments\ba1dc99a-87df-4cf7-bbc9-5aad793a4345\goal-objective.md` 所描述的 Codex 同级移动端长期工作记忆/上下文子系统工程。

## 0. 先读这个

用户已明确叫停当前模型，原因是“老是出乱子”。下一模型接手后应先复核，不要默认本轮改动都正确。

当前仍处用户要求的**调研、设计、对抗审查阶段**：

- 不写内核；
- 不建代码目录；
- 不改 Guncat 仓库；
- 不构建；
- 不提交；
- 不标记 goal complete/blocked。

目标 worktree：

`C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\.tmp\worktrees\context-engineering`

分支 `refactor/context-engineering`，HEAD `b08e26d`，交接时工作树干净。主工作区 `main` 有未跟踪 `docs/goals/`，不要误提交。

设计产物根目录：

`C:\Users\a1519\.codex\visualizations\2026\12\30\01a2c630-7dcb-74d0-9595-cbabbfec1323\`

所有研究文档必须保留，可以标 `superseded`，不要删除。用户以后要把它们汇总到工作区 `docs/`，但当前不要改仓库。

## 1. 当前主线与文档效力

唯一主架构候选：

`design/13-coherent-v4-architecture.md`

效力规则：

- `design/13` 是当前主线；
- `design/00-12` 已被改成 `.superseded`，保留，不得实现；
- `design/18-coherent-v4-architecture.md` 是并行代理越权创建的冲突主线，已标为历史合并稿；其正文仍残留错误工具顺序、旧迁移行号和旧向量状态，不能作为实现依据；
- `design/19-dual-loop-convergence.md`、`design/20-cost-validation-design.md` 有价值，核心已并入 13；
- `research/13-22` 是主线的详细证明和反例来源，但并非每篇都与 13 完全一致；
- `research/23-adversarial-v4-round2.md` 和 `24-journal-v1-vector-report.md` 尚不存在，不能假装已完成；
- `research/25-working-memory-support-verifier.md` 已存在，长度约 42KB，但来源状态混乱：相关子代理曾报 model capacity，文件却在目录中出现。下一模型必须先审查其内容和写入时间，不能直接采信。

## 2. 本轮实际已经成功落盘的改动

以下 patch 已成功执行：

### 2.1 `design/13-coherent-v4-architecture.md`

已补入：

- 文档效力：`design/18` 降级；`research/13-22`；`research/19` 已按目标 worktree 重取证。
- §4.3：`sampledThrough` 改为按 branch 命名空间的投递事实水位；`BranchDeliveryState{branchId, lineageId, materializedThrough, sampledCoverage[]}`；`InputSampled` 带 `branchId/lineageId/projectionEpoch`；`INV-X4..X6`。
- §5.4.1：DeliveryUnknown 与 ToolOutcomeUnknown 分域；工具 terminal 不推出 CanSample；默认先裁决 DeliveryUnknown 再裁决 ToolOutcomeUnknown；`CancelledUnknown`；`INV-X1..X3`。
- §7.4：availability 前置约束表；supported ⇒ provenanceValid ∧ available；verification=passed ⇒ 必需 evidence available ∧ supported；availability 降级与 claim/verification 同事务；`INV-X7..X9`。
- §10.2：RetentionManifest 绑定 `journalGeneration`；`sealRetentionBarrier()`；逻辑直接后继语义；屏障后改根则作废；代次规则；`INV-X10/X12`。
- §10.8：擦除与强审计组合裁决；`auditPolicyAfterErase`；`auditGap`；完整会话擦除；`INV-X11`。
- §15：Journal V0 状态更新为“已修正并通过独立 Node 校验”；V1 未完成前禁止真实文件 IO 接线。
- §17：增加“INV-X1..X12 已回写但仍需第二轮复审”。

注意：`INV-X12` 出现在 §10.2、`INV-X11` 出现在 §10.8，编号顺序看起来不自然但语义无冲突；下一模型可在复审后整理。

### 2.2 `research/20-adversarial-v4-review.md`

已改：

- 文首改为“历史审查对象 design/18；当前效力对象 design/13 + research/13–22”；
- 明确 P0/P1 已回写 13，但不是复审通过；
- `BranchDeliveryState` 补齐 `lineageId`；
- 文末改为“对 design/13 的回写状态”，列出 `INV-X1..X12` 对应章节。

### 2.3 `research/21-maturity-assessment-v4.md`

已改：

- 对象改为 `research/13-22`；
- 迁移评分从 4/10 更新为 7/10，理由为 19 已按目标 worktree 重取证；
- 明确第一轮 P0/P1 已回写，第二轮复审/V1/支持性验证器仍在进行；
- 增加 V0 已通过独立 Node 校验、ArkTS 双端一致性未完成；
- 实现前门槛更新。

### 2.4 工具顺序冲突修正

已改：

- `research/13-unified-input-arbitration.md`：`ToolResultRecorded` 改为 `ToolExecutionCompleted` 只进事实层，`ToolBatchSealed` 后按 call 序生成真实历史 result；
- `research/15-tool-sampling-barrier.md`：`INV-T3` 改为 assistant + calls[] 先持久化、封口后 results[]；必测反例改为 `assistant -> C0 -> C1 -> R0 -> R1`；
- `research/19-migration-verification-architecture.md`：工具屏障门槛改为 `assistant -> C0 -> C1 -> R0 -> R1`。

## 3. 本轮尝试但未成功落盘的改动

一次多文件 patch 因 `research/14` 出现多个 update hunk 被 `apply_patch` 整体拒绝。**以下内容没有落盘**：

### 3.1 `research/14-persistence-root-closure.md`

仍未修正：

- §4.3 仍写“`H` 与清单事务之间不得插入其他事务”，未补主线已采用的“closure 屏障内不得改变根集合；屏障前事务可推进 H；逻辑直接后继”解释；
- §4.5 仍未补 `RetentionManifest` 绑定 `journalGeneration`、旧代次不授权新代次删除、新代次 baseline 必须有新清单或可验证 closure；
- §9.1 后仍未补 `auditPolicyAfterErase`、`auditGap`、先审计后擦除/只读规则。

### 3.2 `research/16-delivery-unknown-rollback-branch.md`

仍未补：

- `BranchDeliveryState{branchId, lineageId, materializedThrough, sampledCoverage[]}`；
- branch 级投递证明规则；
- rollback 不改变任何 branch sampledThrough；
- `reDeliveryForbidden` 全局 inputId 语义。

### 3.3 `research/19-migration-verification-architecture.md` 的向量状态

19 中仍有过期文字：

- 约第 25 行仍说旧 `gen_vectors.js` 不一致，未补“当前 V0 已修正”；
- §3.7 仍写“先修正 gen_vectors.js”；
- §5 第 3 条仍写“gen_vectors.js 未修正前禁止接真实 IO”。

这些必须改成“V0 已修正并通过独立 Node 校验；V1 未完成/双端不一致前禁止真实 IO”。

## 4. 关键架构裁决，不能回退

1. **统一事实入口，不统一物化 FIFO**：`ingressSeq/mailboxSequence/historySequence` 分域；工具回执、控制命令、宿主事实不进 mailbox。
2. **工具批次屏障**：真实历史唯一顺序为 `assistant -> call[0] -> ... -> call[N-1] -> result[0] -> ... -> result[N-1]`；`C0->R0->C1->R1` 只能是逻辑配对视图。`ToolExecutionCompleted` 只进事实层；`ToolBatchSealed` 是唯一模型历史 result 追加点。
3. **DeliveryUnknown**：`SamplingIntent` 发送前持久化；只有开始发送后、响应未记录才进入 DeliveryUnknown；默认禁止自动重发；rollback/edit/branch 不清除，必须独立 `ResolveDeliveryUnknown`。
4. **WorkingMemory**：宿主权威，模型只提交 delta；`provenanceValid` 与 `supportStatus` 分离；`supported` 只能由宿主结构化事件、确定性验证器、受限规则引擎或人审产生；availability 是 supported/verified 的前置。
5. **Journal**：数据帧 + 独立 CommitMarker；CommitMarker 占 seq、参与链、同段事务；坏帧即停，后续隔离；坏尾先隔离再 append；CommitUnknown 停止新 seq、发请求、GC/截断。
6. **持久根**：认证根 + 语义根 + 运行根求强引用传递闭包；RetentionManifest 是普通 GC 唯一删除授权；`baseSeq/baseChainHash` 取 seal 时实际前驱；closure 扫描与 seal 必须在同一同步 reducer 屏障；默认仅同会话 blob 去重；隐私擦除默认跨整个 conversation。
7. **最终发射**：`HistoryProjection -> ProtocolDraft -> FinalEmission`；`emissionWireHash` 用于 reasoning 绑定；`emissionSemanticHash` 用于 usage 可比性；每条 assistant 保存自己的 `ReasoningBinding`，默认 `wire`；extraBody 默认白名单 + 受保护字段；callId/aborted result 使用固定 namespace UUIDv5。

## 5. 向量状态

已修正：

- `research/gen_17_vectors.js`
- `research/17-journal-vectors.json`

旧文件保留：

- `research/gen_17_vectors.js.superseded`
- `research/gen_vectors.js`（旧规则，只作研究资料）

独立 Node 校验曾通过：

```json
{
  "full64Chain1": true,
  "full64Chain2": true,
  "payloadHashMatches": true,
  "recordSeqs": [1],
  "chainAnchorIsGenesis": true
}
```

当前是 V0 最小 16 case。V1 尚未补齐。至少需要：

- 多记录事务 payloadHash；
- group commit 的 B.chainAnchor 绑定 A CommitMarker；
- 段头 baseSeq/baseAnchor/writerEpoch；
- 整事务段滚动；
- 坏帧后仍有完整提交帧必须停扫；
- 同 seq 分叉；
- 同 txnId 不同 payload；
- CommitMarker txnId 不匹配；
- txnIndex 不连续；
- 非法 recordType；
- flags != 0；
- payloadBytes 超限/非安全整数；
- 非法 UTF-16、孤立 surrogate、重复键、键序错误、非安全整数；
- 旧字节残留；
- 目录项/段头损坏；
- CommitUnknown 裁决；
- 快照 appliedSeq/appliedChainHash 绑定；
- RetentionManifest 实际前驱直接后继。

V1 全部完成且 Node/ArkTS 双端一致前，禁止进入真实文件 IO 接线。

## 6. 子代理事故与状态

此前有代理越权创建 `design/18-20` 并把 `design/00-12` 改名 `.superseded`，所有代理均否认。

本轮已下发严格写入边界。随后：

- `adversary_round2_v4`：曾运行，交接时已 interrupt；`research/23` 未生成。
- `journal_v1_vectors` / `journal_v1_vectors_v2`：均因 `Selected model is at capacity` errored；V1 文件未生成。
- `support_verifier_design` / `support_verifier_v2`：均报 model capacity；但 `research/25-working-memory-support-verifier.md` 意外存在，约 42KB，时间 22:39:08。必须先审查来源和内容，不得直接采信。

下一模型若使用子代理：

- 明确它是 `/root` 的子代理，不是主代理；
- 只允许写指定新文件；
- 禁止改 `design/`、仓库、重命名、删除；
- 完成后必须回报主线；
- 主线要双向同步，及时 interrupt 失用途任务；
- 不要让子代理自行宣布主线或完成。

## 7. 目标现场取证结论

`research/19-migration-verification-architecture.md` 已重写，唯一取证根是目标 worktree：

- `executeWorkLoop` 3421；
- `executeWorkLoopDriver` 3925；
- `runDriverStep` 4159；
- 已有 `RunOwnership{serial, signal, convId}`，是进程内所有权资产，缺 `journalSeq/inputRevision/rollbackEpoch/projectionEpoch` 和跨重启语义；
- 压缩已有“双确认持久化后才换窗、失败回滚 previous、校验 stillOwns”雏形，但 `flushConversations` 不是事务回执；
- checkpoint 已是 v2：128 位四通道指纹、六节结构契约、`summaryRaw`、metrics、超长不截断；不是旧 32 位 FNV；
- `SteerQueue` 只合并紧邻重复 `/compact`，仍是内存 FIFO；
- 目标 `test/guncat-harness` 已有 `setup.mjs`、`test-core.mjs`、`test-storage-review.mjs`，可编译真实 `.ets` 私有方法；
- 三构建器行号：Completions 1347、Responses 1456、Anthropic 1555。

主工作区只在 19 的 §8 作为非目标现场对照。

## 8. 下一模型建议的立即顺序

1. 先审查 `research/25` 是否可信，不要直接合并。
2. 补完第 3 节列出的未落盘 patch：`research/14`、`16`、19 的向量状态。
3. 做 `design/13` 与 `research/13-22` 全量一致性扫描，重点搜：
   - `C0,R0,C1,R1` 是否仍被当成真实历史；
   - `ToolResultRecorded` 是否仍直接进历史；
   - `gen_vectors.js` 是否仍被描述为“未修正”；
   - `design/18` 是否仍被引用为主线；
   - `pendingRange`、统一 FIFO、单帧自提交是否被正面采用。
4. 对 `design/13` 做第二轮独立对抗审查，重点攻击刚补的 `INV-X1..X12` 是否引入新矛盾，输出 `research/23`。
5. 补 V1 Journal 扩展向量，输出 `24`、生成器与 JSON；独立校验函数不得复用生成函数。
6. 审查/重写 WorkingMemory 支持性验证器，解决通用自然语言 support 判定的最弱环节。
7. 更新 `research/21` 的成熟度评估，明确哪些是已落盘、哪些只是设计、哪些有执行证据。
8. 最后向用户汇报成熟度、健壮性、完善度、不足和进入实现前必须完成的验证。

## 9. 当前成熟度判断

仍只能称为：**架构骨架较完整、关键协议基本成形、仍存在未闭合矛盾和零系统级实测证据的设计候选**。

不能宣称：

- 已达到 Codex 工程成熟度；
- 已具备同等容错；
- 已证明长时工作记忆可靠；
- 已有同等测试体系；
- 已有同等成本曲线。

最大风险：

- WorkingMemory 通用自然语言 support 判定；
- 移动端 fsync/扫描/隐私代次成本；
- provider 幂等与 reasoning 可移植性实测；
- 反事实成本与长程能力实验缺失；
- 双循环迁移复杂度；
- 尚无状态机模型检查、故障注入、长程仿真、协议 golden 的实际执行结果；
- 文档一致性仍靠人工扫描维持，本轮就实际抓到了工具顺序和向量状态的过期/互斥条款。

## 10. 当前 git 状态

交接时目标 worktree：

```
## refactor/context-engineering
```\n+
无已修改、无未跟踪。未提交、未构建、未开 PR。

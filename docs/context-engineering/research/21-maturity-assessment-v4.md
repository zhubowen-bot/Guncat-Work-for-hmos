# 21 — 当前架构成熟度、健壮性、完善度评估（v4）

时间：2026-12-30 UTC
性质：阶段评估，不是完成声明。
对象：`design/13-coherent-v4-architecture.md`、`research/13-22`。
边界：本轮未实现、未建代码目录、未构建、未提交。

## 0. 一句话结论

当前架构已经从“围绕压缩函数补防线”推进到“有统一事实层、投递证明、工具屏障、持久根和最终发射边界的系统设计”，但**仍不是可宣布 Codex 同级的成熟内核，也不是可以直接编码的冻结架构**。

第一轮对抗审查发现的 4 个 P0 级自相矛盾和 6 个 P1 组合问题已经回写主线；本轮主线一致性扫描又发现并修正了 `research/15/19` 中残留的工具交错历史条款。第二轮独立对抗复审、V1 扩展向量和支持性验证器设计正在进行。

## 1. 分项评分

评分只表示“进入实现前的设计成熟度”，不是运行质量评分。

| 维度 | 评分 | 判断 |
|---|---:|---|
| 架构分层与所有权 | 8/10 | 八层边界、单写者、宿主权威 WorkingMemory 已清楚；仍需防止实现时回流到 ViewModel |
| 真实历史/投递语义 | 7/10 | 三序列、双水位、DeliveryUnknown、工具屏障已成形；pending directive 的投递与互斥刚补齐，待复审 |
| 工具批次与协议发射 | 7/10 | 修复了 call/result 顺序矛盾；最终发射对象、双指纹、extraBody 合并已明确；provider 能力仍待实测 |
| 持久化提交协议 | 8/10 | CommitMarker、链、段、坏尾、CommitUnknown、同源向量要求明确；真实 ArkTS/文件语义未验证 |
| 持久根/GC/隐私 | 7/10 | 传递闭包、RetentionManifest、语义闭包、代次擦除已成形；移动端扫描/擦除成本和跨 branch 组合仍高风险 |
| WorkingMemory 语义 | 6/10 | provenance/support 分离、宿主权限、accepted directive 已明确；通用自然语言支持性判定仍是最弱环节 |
| rollback/branch/恢复 | 7/10 | 双水位、真实轮次边界、分支隔离、外部副作用不回滚已明确；DeliveryUnknown 与 rollback 组合刚补裁决 |
| 成本与缓存 | 5/10 | 三账、双指纹、预算原则明确；缺真实反事实实验、净收益校准、长程成本曲线 |
| 迁移设计 | 7/10 | 19 号已按目标 worktree 重取证，双循环、RunOwnership、v2 checkpoint、harness 和三构建器行号已纠正；仍待独立复核 |
| 系统级验证 | 5/10 | 验证矩阵较完整；但尚无任何状态机模型检查、故障注入、长程仿真、协议 golden 实际执行 |
| 可观测/审计 | 7/10 | 事实事件、成本、保留/丢弃、恢复一致性方向完整；审计投影与强根冲突还需实现验证 |
| Codex 同级证明 | 3/10 | 目前是设计对照，不是同级证明；缺实测、缺反例收敛历史、缺长期运行证据 |

## 2. 已基本闭合的设计点

这些不是“已实现”，而是“有明确协议、反例和默认裁决，可进入下一轮审查”。

1. **统一事实入口，不统一物化 FIFO**：`ingressSeq/mailboxSequence/historySequence` 分域。
2. **工具真实历史顺序**：assistant 全部 calls 先持久化，封口后按 call 序追加全部 results；协议发射是原子区间展开，不是投影重排。
3. **独立 CommitMarker**：数据帧不自提交；坏尾停止扫描；前缀提交；同段事务。
4. **DeliveryUnknown**：SamplingIntent 先行；可能已发默认不自动重发；sampledThrough 只由成功常规响应推进。
5. **rollback/edit/regenerate/branch**：真实轮次边界、双水位、分支隔离、外部副作用不回滚。
6. **RetentionManifest**：传递闭包、直接后继、先清单后删除、语义闭包复用。
7. **最终发射对象**：HistoryProjection -> ProtocolDraft -> FinalEmission；wire/semantic 双哈希；extraBody 受保护。
8. **accepted-but-unmaterialized 硬约束**：独立 pending family + DirectiveDelivery + 物化互斥。

## 3. 有条件闭合

这些设计方向正确，但依赖明确的实现前条件。

### 3.1 工具批次屏障

条件：

- `ToolExecutionCompleted` 与 `ToolBatchSealed` 职责严格拆分；
- 真实历史顺序统一为 `assistant -> calls[] -> results[]`；
- 完成回执不进入模型历史；
- 非幂等/未知副作用工具崩溃进入 ToolOutcomeUnknown。

风险：如果实现者继续把 `ToolResultRecorded` 直接追加真实历史，会立即破坏屏障。`research/13/15/19` 的残留交错条款已在本轮一致性扫描中修正，后续必须由同一组不变量驱动状态机和测试。

### 3.2 持久根闭合

条件：

- closure 扫描与 seal 在同一同步 reducer 屏障；
- base 取 seal 时实际前驱；
- 清单直接后继语义在 group commit 下仍成立；
- CommitUnknown 事务及引用进入运行根。

风险：移动端全量扫描和分页 Merkle closure 的实现复杂度高，容易因成本压力而放宽证明。

### 3.3 隐私擦除

条件：

- 默认跨整个 conversation；
- 擦除意图同时是审计策略变更；
- 覆盖 branch、checkpoint、snapshot、audit、search、cache；
- 防复活 tombstone。

风险：净化新代次的一致性构造很难；如果无法构造，只能只读，不能假装成功。

### 3.4 reasoning 绑定

条件：

- 默认 wire 粒度；
- provider 明确支持才用 semantic/provider_defined；
- 跨协议/endpoint/provider 默认 unbound。

风险：wire 粒度可能过度失效，semantic 粒度可能不安全；必须靠真实 provider 探测。

## 4. 仍未闭合的关键问题

### P0/P1 设计问题已回写，待第二轮复审

`20-adversarial-v4-review.md` 提出的 10 项已经回写 `design/13`，但仍需独立复审确认没有引入新矛盾：

1. 工具真实历史顺序；
2. 完成回执/封口职责；
3. DirectiveDelivery 与物化互斥；
4. supportStatus 宿主权限；
5. DeliveryUnknown 与 rollback；
6. RetentionManifest 直接后继；
7. reasoning 绑定粒度；
8. 隐私擦除跨 branch；
9. 擦除意图与审计根；
10. shadow 对拍边界。

### 迁移取证已返工，待复核

19 号初稿曾误读主工作区，现已重写为目标 worktree 唯一取证根。当前状态：

- `executeWorkLoop` 3421、`executeWorkLoopDriver` 3925、`runDriverStep` 4159；
- `RunOwnership{serial, signal, convId}` 是进程内所有权资产，缺持久事实版本；
- 压缩已有双确认安装和失败回滚，但 `flushConversations` 不是事务回执；
- checkpoint 已是 v2 128 位四通道指纹，不是旧 32 位 FNV；
- 目标 `test/guncat-harness` 可编译真实 `.ets` 私有方法。

这些结论仍待主线独立复核，主工作区只在 19 的 §8 作非目标现场对照。

### WorkingMemory 支持性判定

这是最弱环节。

即使 `supportStatus=supported` 只能由宿主/验证器/人审产生，仍然没有解决：

- 通用自然语言 claim 的验证器如何构造；
- 规则引擎覆盖范围；
- 哪些 claim 必须人审；
- 误判 supported 后的爆炸半径；
- 反例如何持续进入回归。

在没有可证伪验证器之前，通用自然语言 finding 应默认 `unknown/insufficient`，不能轻易升级为 supported。

### 成本与能力曲线

当前只有原则，没有数据：

- 没有反事实四臂实验；
- 没有长程 token/费用曲线；
- 没有 cache hit/invalidation 实测；
- 没有 WorkingMemory 净收益校准；
- 没有移动端 fsync/扫描/擦除成本数据。

因此不能宣称“成本得到有效控制”，只能说“成本可被记录和解释的架构已设计”。

### 验证完全未执行

当前没有：

- 状态机模型检查结果；
- 确定性模型桩长程仿真；
- 故障注入结果；
- 三协议 golden；
- Journal 的 ArkTS 消费和 Node/ArkTS 双端一致性；
- 真实 provider 幂等/reasoning 探测。

已有但不足以宣称系统验证：

- `research/gen_17_vectors.js` 已修正完整 64B header 链和 CommitMarker 长度前缀 payloadHash；
- `17-journal-vectors.json` V0 最小 16 case 已通过独立 Node 校验；
- V1 扩展向量仍在补齐，V0 通过不等于真实文件 IO 或 ArkTS 一致性通过。

设计上的“必测反例”不等于测试已经存在。

## 5. 移动端成本风险

### 高风险

1. **fsync 频率**：每个事务独立 fsync 可能拖垮交互延迟；group commit 需要批量窗口和背压策略实测。
2. **Closure 扫描**：全量强引用图、分页 Merkle closure、审计强根可能造成启动/截断卡顿。
3. **隐私代次切换**：净化新日志 + 全派生副本清理 + 防复活，是重 I/O 操作。
4. **全量 canonicalization**：FinalEmission 每次全量 JCS + wire hash 对大请求可能过贵。
5. **强审计**：未投影事实强根会放大存储保留，和移动端配额冲突。

### 中风险

1. 同会话 blob 去重的哈希计算；
2. 大工具结果 spill 与引用；
3. 240+ 步长程仿真的宿主执行成本；
4. 证据 quote/hash 校验和 support 状态重算。

### 目前不能采用的做法

- 为性能跳过 closure 证明；
- 为省 fsync 恢复单帧自提交；
- 为省空间静默删恢复根；
- 为避免扫描把 missing 改成 omitted；
- 为简化实现把语义指纹当 wire 绑定。

## 6. 健壮性评价

### 强于原实现的地方

- 状态所有权明确；
- 提交点明确；
- 失败路径保守；
- 旧结果晚到、取消、恢复、回滚进入同一状态机；
- 工具对不依赖投影补救；
- 证据可解析性和审计根有协议；
- 跨协议 reasoning 默认不串线。

### 仍脆弱的地方

- 设计文档多，互相一致性刚靠人工审查维持；
- 多个关键协议尚未有可执行模型；
- 取证曾出现现场错误，说明流程质量控制仍需加强；
- 真实移动端平台语义未知；
- provider 行为未知；
- 支持性判定最弱；
- 迁移路径尚未基于目标 worktree 复核。

## 7. 是否达到“实现前定稿”

结论：**没有。**

进入实现前至少要完成：

1. 19 号按目标 worktree 返工已完成，仍待独立复核；
2. 20 号 P0/P1 修订后的第二轮独立对抗审查；
3. v4 与 13-22 的一致性扫描，消除互斥定义；本轮已修正 13/15/19 的工具顺序冲突，仍需全量复扫；
4. Journal V0 生成器已修订并通过独立 Node 校验；V1 扩展向量和 Node/ArkTS 同源消费仍待完成；
5. 三协议 final-emission golden 的输入/输出规范冻结；
6. WorkingMemory 支持性判定的可证伪验证器方案；
7. 反事实成本实验设计细化到可执行脚本；
8. 移动端 IO/fsync/扫描的基准计划和通过阈值。

## 8. 与 Codex 同级的真实差距

目前能说的是“参考 Codex 的真实机制，补齐了多个关键抽象”。

不能说：

- 已达到 Codex 工程成熟度；
- 已具备同等容错；
- 已证明长时工作记忆可靠；
- 已有同等测试体系；
- 已有同等成本曲线。

真正同级需要：

- 可执行状态机和故障注入长期运行；
- 真实移动端平台语义验证；
- 真实 provider 矩阵；
- 长程反事实能力/成本数据；
- 多轮独立对抗审查后仍无 P0；
- 实现、文档、事件协议、测试共同演进。

## 9. 总体评价

当前方案已经明显强于原始六节摘要 + checkpoint 的补丁式架构，具备继续推进的价值。

但成熟度应评价为：**“架构骨架较完整、关键协议基本成形、仍存在未闭合矛盾和零实测证据的设计候选”。**

现在最正确的动作不是写内核，而是继续做：

- 目标现场取证纠偏；
- 第二轮对抗审查；
- 可执行验证设计；
- 成本与平台实测方案；
- 统一主文档与研究稿的一致性收敛。

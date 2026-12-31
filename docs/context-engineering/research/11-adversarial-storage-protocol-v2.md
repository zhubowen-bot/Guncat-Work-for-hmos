# 对抗审查：v2 存储、恢复与三协议投影

时间：2026-12-30 UTC
性质：只读快速审查；不修改仓库，不写实现。
对象：`design/02-target-architecture-v2.md`、`03-journal-frame-and-commit.md`、`06-projection-and-protocol.md`，对照 Guncat 三协议构建器和 Codex rollout/compaction 恢复源码。

## 最终判定

**现稿不能原样进入实现；以下是 7 个 P0 阻断项。** 关闭方式不需要继续设计发散：把下列条款直接写入格式、恢复算法和测试门槛。P0 全部有测试后即可进入实现。

最重要的三条：

1. 显式 `CommitMarker` 与“单帧自提交”并存，必须删除后者；否则两个恢复实现会对同一日志给出不同事实集。
2. `snapshot.appliedSeq`、段截断、blob GC、隐私擦除和未物化 mailbox 目前没有共同的持久根集合；按现稿实现可能让已提交事实悬空。
3. `RollbackApplied {numTurns}` 不足以跨 checkpoint/压缩正确回滚；Codex 的实现证明 rollback 作用于“真实用户轮次边界及其附属状态”，不是简单回退版本号。

---

## P0-1：提交帧、短写、旧字节与段滚动没有唯一裁决

### 冲突条款

- `03 §3.3`：所有数据帧 `txnLast=0`，提交帧独立；单条事实也必须“数据帧 + 提交帧”。
- `03 §5.2` 与 `02 §2.1/§6.2`：仍允许 `txnIndex=0, txnLast=1` 单帧自提交。
- `02 §2.1` 用 `prevHash/payloadHash`，`03` 帧尾实际是 `chainHash`；`03 §5.1` 又把提交帧称作 `txnLast 帧`，没有明确它是否也占 `seq`、是否计入下一帧 `chainHash`。

### 最小断点反例

1. 数据帧完整写入、第一次 fsync 成功，提交帧只写入前半个 header。
2. 恢复实现 A 按 §3.3 判定“无完整 CommitMarker，事务作废”；实现 B 按 §5.2 发现唯一数据帧 `txnLast=1`，判定已提交。
3. 同一日志得到两个不同 `stateHash`，违反 `INV-P8`。

旧扇区/短写交错：

1. 新段写入时短写，进程崩溃；文件尾部残留上一次使用留下的完整旧帧。
2. 扫描器只按 magic/CRC/连续 seq 接受帧，可能把旧帧当成本次追加。
3. 若提交帧不绑定精确 `recordSeqs + chainAnchor`，候选数据还可能被错误事务认领。

### 必须写入实现的条款

- 删除 `03 §5.2` 和 `02` 中所有单帧自提交语义。**唯一提交条件**是：完整 `TxnCommitted` 帧存在，且其 `txnId/recordSeqs/payloadHash/chainAnchor` 与同事务数据帧及前一已提交链头全部匹配。
- 提交帧也是普通帧：占独立 `seq`，参与下一帧 `chainHash`；明确 `chainHash = SHA256(prevChainHash || header || payload)` 的初始值和跨段锚点。
- `recordSeqs` 必须精确等于本事务数据帧 seq 列表；数据帧的 `txnId/txnIndex/txnLast` 只作结构检查，不单独产生提交语义。
- 数据帧与提交帧必须同段；段尾空间不足时，整事务滚到新段，禁止跨段事务。
- 遇到坏帧即停止该段；后续字节只进隔离区，禁止“跳过坏帧继续找提交帧”。
- `CommitUnknown` 的裁决只能基于上述提交条件；禁止重试同一 `txnId` 覆盖旧字节，禁止回滚 live 后再写旧值。

### 故障注入

- 数据帧/提交帧 header、payload、chainHash 分别截断在 1/2/N 字节。
- 数据 fsync 成功、提交帧 write 成功但 fsync 返回错误；提交帧完整但目录项未持久化。
- 段尾注入旧完整帧、旧提交帧、同 txnId 不同 recordSeqs、同 seq 不同 payload。
- 8 MiB 边界连续写入，使事务恰好跨段；验证构造期拒绝而非恢复期猜测。

---

## P0-2：`snapshot.appliedSeq` 与物理损坏回退缺少连续性证明

### 最小反例

1. checkpoint C100 已提交；随后 compaction C150 提交。
2. 快照任务读取了 C100 状态，却因错误并发把 `appliedSeq=150` 写入快照，且 `stateHash` 对这份错误状态自洽。
3. 恢复按“最大合法 appliedSeq”接受快照并从 151 回放，C150 永久跳过。

`stateHash` 只能证明快照内容没坏，不能证明它确实是 `appliedSeq` 对应状态。

物理损坏回退也有同构问题：

1. 最新 C150 payload 损坏；旧 C100 的 `rollbackEpoch` 恰好仍等于当前值。
2. C100 的 `prefixHash/baseAppendSeq` 能接上一段 suffix，但中间缺失的是另一个非压缩事务或用户编辑。
3. 只凭 epoch 和“能接上”就回退，会把 C100 之后已经改变的历史错误复活。

### 必须写入实现的条款

- 快照必须绑定 `{journalId, appliedSeq, appliedChainHash, stateHash}`，其中 `appliedChainHash` 是 appliedSeq 处已提交链头。
- 快照生成必须基于同一不可变状态读取；写入前复核当前 journal 链头，恢复时若 `appliedChainHash` 不属于保留下来的链锚点集合，快照不得作为回放起点。
- 快照与 journal 截断必须共享一个原子“保留清单/manifest”：先持久快照及链锚点，再删段；缺锚点时从更早快照或 seq 0 恢复。
- 物理损坏回退旧 checkpoint 必须同时满足：
  - checkpoint 的 `baseAppendSeq/baseChainHash` 与真实历史前缀一致；
  - suffix 从该 checkpoint 的 `coveredThroughSeq + 1` 连续到当前已提交链头；
  - 区间内每个事务的 `prevChainHash/recordSeqs/txnId` 连续；
  - 区间没有 `RollbackApplied/SessionDeleted/resetVersion` 变化；
  - suffix 的最后状态能导出当前 `historyVersion/inputRevision/projectionEpoch/sampledThrough`。
- 任一条件不能证明，禁止“最近可用 checkpoint + 看起来能接上的 suffix”，进入语义重建/只读恢复。
- Codex 的 `select_input_compaction` 只选择带完整 replacement 和 resume 元数据的最新 compaction（`codex-rs/core/src/session/rollout_reconstruction.rs:68`），不是“任选旧 checkpoint 拼接”；应保留这一保守边界。

### 故障注入

- 快照状态停在 seq 100、appliedSeq 写成 150；stateHash 自身合法。
- 快照 appliedSeq 所指段已删、链锚点缺失；快照 rename 成功但目录 fsync 失败。
- 最新 checkpoint payload bit 损坏，suffix 中分别插入普通 append、rollback、protocol switch、缺事务。
- 只有 epoch 相同但 baseChainHash 不同的伪造 suffix，必须拒绝回退。

---

## P0-3：blob/段/隐私 GC 没有统一根集合，已提交事实可能悬空

### 最小反例

1. compaction C150 的 manifest 引用旧段的 retained/suffix item 和 blob B。
2. 快照覆盖到 seq 160，但只记录当前 replacement 的直接引用，未记录旧 checkpoint、恢复候选、未物化 mailbox 的引用。
3. GC 删除“当前快照未引用”的旧段和 B；随后 C160 损坏或 rollback，需要恢复 C150/suffix，物化失败。

隐私删除的反向风险同样成立：只删当前快照和当前 blob，旧 segment、旧快照、`.tmp`、审计投影和内容寻址 blob 仍保留明文；或者误删仍被其他未删除会话/checkpoint 引用的同 hash blob。

### 必须写入实现的条款

- GC 根集合必须至少包含：
  - 所有可回退 checkpoint/manifest；
  - 最新有效快照及其保留的链锚点；
  - 未完成/CommitUnknown 事务；
  - 未物化、未取消、未过期 `InputAccepted`；
  - 当前保留策略要求保留的 segment；
  - 审计投影所需的待投影记录。
- “无未完成事务且快照已越过引用 seq”不是充分条件；必须证明对象不被上述任一根引用，且对应段的链锚点仍可恢复。
- 删除顺序固定为：先写并 fsync 新保留清单/快照，再删 segment/blob；崩溃后按清单重试，禁止先删后补记录。
- blob 丢失不能只写事件后继续：先进入只读恢复；只有从其他持久根重建该 blob 才能重新开放写入。
- 隐私擦除必须枚举所有代次和派生副本，使用独立 erase manifest 跟踪完成状态；普通截断不得冒充擦除。

### 故障注入

- 当前 replacement 不引用、旧 checkpoint 仍引用的 blob/segment，在快照后执行 GC。
- blob rename 后日志未提交；日志提交后 blob 内容损坏；同 hash blob 被两个根引用后只删一个根。
- 删除 manifest 写入/fsync 后、实际 unlink 前后崩溃；隐私擦除中途重启。

---

## P0-4：`InputAccepted/InputMaterialized/InputSampled` 尚不是可恢复事务

### 最小反例

1. `InputAccepted` 已持久化，尚未物化；压缩只保存 `pendingRange={from,to}`。
2. 快照覆盖该 accepted 记录所在段，截断条件只看 appliedSeq，段被删。
3. 恢复后真实历史没有该输入，mailbox 也没有内容；用户已看到“已发送”，事实却永久丢失。

请求在途崩溃：

1. 请求已实际发出并覆盖 accepted input I，但响应未记录。
2. 崩溃恢复不推进 sampledThrough，I 又成为 pending，自动重试。
3. 服务端可能已经处理 I；系统无法证明“未送达”，却按“未投递”再次发送。

### 必须写入实现的条款

- `InputAccepted` 是持久根，至少包含 `acceptedId、完整内容或内容 blob、queueOrder、inputRevision、acceptedTxn、state=accepted|materialized|cancelled`。
- `InputSampled` 只能引用成功物化且进入真实历史的 acceptedId/historySequence；不得直接推进到只有 accepted 的 seq。
- `InputMaterialized` 必须与真实历史的 sequence 分配、history envelope 写入在同一事务；重复恢复按 `acceptedId` 幂等，只能产生一个 historySequence。
- 内容只认一个权威来源。`InputAccepted` 与 `HistoryAppended` 可以引用同一内容 blob，禁止两份可独立修改的正文。
- 请求发出前持久化 `{requestId, coveredAcceptedIds, coveredMaxSequence, projectionHash, requestFingerprint}`；崩溃后进入 `DeliveryUnknown`。
- `DeliveryUnknown` 禁止自动重发；要么由用户确认重试，要么使用服务端可验证的幂等键。没有响应记录就不得声称已投递。
- rollback/编辑必须同时写 accepted tombstone/cancel，阻止旧 accepted 后续物化。
- **删除 `ReplacementManifest.pendingRange` 的恢复权威地位**。保留时只能作审计提示；实际 pending 必须由 accepted/materialized/cancelled/tombstone/sampled 状态派生。
- “压缩只压安全前缀、cut 后原序 suffix”可以保留，但 cut 必须同时界定真实历史和 mailbox，且 accepted 未物化部分永远越过 cut 保留。

### 故障注入

- accepted 后、materialize 前崩溃；materialize 数据帧后、提交帧前崩溃。
- accepted 所在段被快照/GC 截断；同一 accepted 恢复两次。
- 请求已发出、响应未记录；请求记录提交但发送失败；CommitUnknown 后恢复。
- 压缩 cut 后到达 accepted；rollback 后旧 accepted 再次物化。

---

## P0-5：`RollbackApplied {numTurns}` 不能跨 checkpoint 正确恢复

### 最小反例

1. 用户轮次 U1 被 compaction C1 压入 replacement，U2 在 suffix。
2. rollback 一个用户轮次，目标不是删除 C1，而是移除 U2，并恢复 C1 中仍有效的 U1。
3. 若只记录 `numTurns=1` 并在当前窗口删最后一条用户消息，可能删掉 suffix 里的合成上下文或 assistant，留下 C1 的错误摘要；若按 resetVersion 禁止 C1，又会丢掉 U1。

Codex 的实现分两层处理：反向重建时按真实用户轮次边界跳过 segment，随后在历史中执行 `drop_last_n_user_turns`（`codex-rs/core/src/session/rollout_reconstruction.rs:400`、`643`）；其 `drop_last_n_user_turns` 还同步处理 pre-turn context、retained context、review history 和附属 assistant/tool 项（`codex-rs/core/src/context_manager/history.rs:1214`）。

### 必须写入实现的条款

- rollback 记录必须包含 `rollbackId、firstRemovedAcceptedId/historySequence、removedTurnIds、baseAppendSeq、baseChainHash、resultStateHash、projectionEpoch`，不能只有 `numTurns`。
- 恢复时先在真实历史上计算同一用户轮次边界，再决定哪些 checkpoint/suffix 存活；禁止直接对 replacement 的展示顺序执行“删最后 N 条”。
- checkpoint 是否存活由其覆盖区间与 rollback 边界的关系决定，不能由 `rollbackEpoch` 单独决定。
- 同一事务必须写 accepted tombstone、InputSampled 修正、WorkingState 修正、协议绑定失效和审计事件。
- sampledThrough 不得因 rollback 静默回退后造成已送达输入重复物化；必须明确区分“历史可见水位”和“已投递事实水位”。

### 故障注入

- rollback 分别落在 replacement 内、replacement 与 suffix 之间、未物化 accepted、带工具调用的一轮。
- rollback 提交后、审计投影前崩溃；同一 rollback 恢复两次。
- 连续两次 rollback 后再压缩，验证结果与一次性按最终边界计算一致。

---

## P0-6：WorkingState 的原子性只做到“同事务”，没有做到“可恢复真实”

### 最小反例

1. C1 的 WorkingState 有 `verified finding`，evidence 指向原始工具输出 blob B。
2. C2 基于 C1 重写 WorkingState，保留该 finding，却把 B 从新 manifest 的引用中遗漏。
3. C1/C2 与各自 manifest 都是原子提交，schema/hash 均合法；GC 后证据悬空，恢复只能得到一个“已验证”但不可复核的声明。

### 必须写入实现的条款

- `CompactionCommitted` 原子包含 replacement manifest、WorkingState、summary、投递裁决、协议绑定；缺一不可安装。
- 每条 active/verified WorkingState 条目的 evidence 必须能解析到保留下来的真实历史、blob、工作区 digest 或用户原文；悬空则候选拒绝，或降级 `unverified/inferred`，不能带病安装。
- 连续压缩必须继承旧 evidence 的持久引用；禁止只引用上一份 summary。
- `supersededBy` 必须指向有效条目；`remainingSteps/failedAttempts/openQuestions` 的删除必须有可验证原因。
- 恢复时对当前 WorkingState 重做引用闭合检查；失败只影响该 WorkingState/checkpoint 的可用性，不得伪造“已验证”。

### 故障注入

- WorkingState 与 replacement 一半缺失、hash 合法但 evidence ID 不存在。
- 连续 10 次压缩后随机删除旧 evidence；验证候选拒绝或降级。
- GC 删除被 WorkingState 间接引用的 blob；恢复后不得仍标记 `verified`。

---

## P0-7：双指纹尚未绑定真实发射字节，现有三协议构建器不能直接复用

### 最小反例

1. 对 `ProjectedMessage` 计算 `reasoningBindingPrefixHash`。
2. `build*Body` 最后执行 `mergeExtraBody`，而 `extraBody` 可覆盖 `messages/input/system/instructions/tools/thinking`（`entry/src/main/ets/service/AgentLoopService.ts:1686`）。
3. 实际发出的前缀已改变，指纹仍对应合并前对象；Anthropic/Responses 的签名裁决基于错误前缀。

Anthropic 还有构建器级变形：相邻同角色消息会被合并，tool result 被提升为 user block（`AgentLoopService.ts:1454`、`1627`）。因此“envelope 前缀链相同”不推出“最终 HTTP body 前缀相同”。

工具配对也有反例：缺失 call id 时当前构建器使用 `Date.now()+Math.random()` 兜底（`entry/src/main/ets/service/ToolCallStream.ts:228`），重启/重试后 call/result 身份可能变化，违反稳定配对。

### 必须写入实现的条款

- 每个协议先生成**最终发射对象**，再做规范化序列化和指纹；`extraBody` 必须先合并，或被限制为不可覆盖受保护字段。指纹对象必须是实际发送对象，不能是发送前 DTO。
- 前缀链按协议分别定义：`h[0]` 覆盖 endpointClass、model、协议参数、system/instructions、工具 schema；`h[i]=H(h[i-1], emission[i])`。
- `emission[i]` 必须包含最终 role/content parts、tool call id/name/args、result id/body、实际发射的 reasoning/thinking/redacted/encrypted 字段及顺序。
- Anthropic 的同角色合并、`tool_result` 提升必须在指纹前完成；Completions 的 system 首消息、Responses 的 instructions 和 reasoning item 插入也必须在指纹前完成。
- 每条 assistant 保存自己的 `reasoningBindingPrefixHash`，不能只保存整请求哈希；`usageRequestFingerprint` 继续与它分离。
- callId 只能来自稳定事实 ID 或 `uuidv5(pairId + ":aborted")`；禁止随机兜底进入可恢复投影。
- Responses encrypted item 不跨协议转换；跨协议/跨 endpoint class 默认不可回传，只有明确能力矩阵允许时才保留。
- 切换协议或 epoch 后，非法字段只从投影隐藏，不改真实历史；禁止把旧签名翻译成新协议状态。

### 故障注入

- `extraBody` 分别覆盖 system/messages/tools/thinking；指纹必须反映实际发射。
- Anthropic 三条相邻 user、assistant 多 tool_use、tool_result 合并；压缩前后只允许合法前缀复用。
- 三协议间六种切换方向、官方/兼容端点切换、重启/重试后 callId 一致。
- Responses encrypted item 跨 epoch、跨 endpoint class；不得因“ encrypted ”字样无条件回传。

---

## 必须保留的 5 条不变量

1. **提交原子性**：一个事务只有完整且精确匹配的 CommitMarker 才能生效；同一磁盘状态重复恢复得到同一 stateHash。
2. **持久根闭合**：快照、段截断、blob GC、隐私擦除和未物化 mailbox 共享同一根集合；任何已提交/待恢复事实的引用不得悬空。
3. **投递与回滚一致**：accepted 只物化一次，sampled 只由常规响应推进；rollback 同时裁决真实历史、mailbox、水位和 WorkingState。
4. **恢复连续性**：checkpoint + suffix 只有在 base/appendSeq/chainHash/状态版本全部连续时才可回放；live 与恢复后的 Projection 必须逐字节一致。
5. **实际发射绑定**：三协议指纹只对最终 HTTP 发射对象计算；工具配对身份稳定，reasoning/签名只在当前协议和前缀合法时投影。

## 实现前最小验收门槛

- 上述每个断点至少有一条自动化故障注入；恢复测试必须比较完整 `stateHash`、historySequence、accepted 状态、WorkingState 引用和最终请求体。
- 同一组字节级测试向量同时跑 Node harness 与 ArkTS 实现，覆盖 canonical JSON、短写、提交帧、跨段锚点和三协议最终发射对象。
- 任一 P0 用例失败，不得以“后续修复”为由安装新 checkpoint、开放写入或宣称压缩/投递成功。

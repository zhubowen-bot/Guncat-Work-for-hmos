# v2.1 并发、投递与恢复对抗审查

时间：2026-12-30 UTC
性质：只读对抗审查；未修改 Guncat 仓库。对照 `ChatViewModel.ets`、`SteerQueue.ts`、`StorageManager.ts`、现有 harness 与 02/03/04 设计稿。

## 总结论

**v2.1 原文不能直接实现。** `pending/suffix` 分区重排、冻结的 `pendingRange`、未闭合的 `coveredMaxSequence`、缺少单写程序列协议，会分别造成因果倒置、工具对拆散、错误推进投递水位、并发事务丢事实。

可以进入实现，但必须先按本文改成以下模型，不再继续扩展设计范围：

1. 用户/系统输入先以 `InputAccepted` 持久化到独立 mailbox，**不立即进入真实历史，不分配 `historySequence/appendSeq`**；UI 通过独立 `uiOrder` 展示。
2. 每次常规采样前，由同步 reducer 执行 `PrepareSampling`：按 mailbox 的 `acceptanceSeq` 选择本次确实会发送的输入，原子提交 `InputMaterialized + HistoryAppended`；随后只读生成 `RequestPlan`。
3. 压缩只替换 `safeCut` 之前的规范历史；`safeCut` 之后的所有记录按日志原序作为 suffix 重放，mailbox 独立跨压缩。禁止 `pending -> suffix` 的分类拼接。
4. 每会话一个 `JournalSequencer`：事务帧连续、单写者分配 `seq/prevHash/chainHash`；reducer 同步线性化，磁盘/网络 effect 在外。
5. `InputSampled` 只确认本次请求明确覆盖的输入；崩溃重试按 **at-least-once** 处理，不宣称跨进程 exactly-once。

若只做文档替换而不落这五条状态机约束，仍应判定为否决。

---

## P0-1：`pending -> suffix` 不是保序投影，会反转因果并拆散工具对

**判定：架构问题。** 02 §2.3 的固定顺序与 §3.1“安装时自动把新条目纳入 suffix/pending”不能同时成立。

### 最小交错 A：晚到响应被排到插话之后

初始真实历史只有 `U0(seq=1)`，`sampledThrough=0`。请求 R1 已发出，覆盖 seq=1。

| 时刻 | 事件 | v2.1 结果 |
|---|---|---|
| t1 | 用户插话 U1；提交 `HistoryAppended(U1, seq=2)+InputQueued` | U1 是 pending |
| t2 | R1 响应晚到；同事务追加 `A1(seq=3)`、`InputSampled(through=1)` | A1 是已投递 suffix |
| t3 | 压缩物化 | `summary -> pending[U1] -> suffix[A1]` |

A1 生成时没有看到 U1，正确顺序必须是 `U0 -> A1 -> U1`。v2.1 却让 A1 看起来像对 U1 的回答。

### 最小交错 B：用户插话插入 tool_call 与 result 中间

初始：`U0(seq=1)`、`A0(tool_call C0, seq=2)`，`sampledThrough=2`，工具 C0 正在执行。

1. t1：用户插话 U1，追加为 seq=3，pending。
2. t2：工具结果 T0 追加为 seq=4，已投递 suffix；retained 含 A0。
3. t3：按固定顺序物化为 `retained[A0] -> pending[U1] -> suffix[T0]`。

得到 `A0(tool_use) -> U1(user) -> T0(tool_result)`，同时违反因果序和工具配对原子性。现有 `SteerQueue.ts` 刻意只在工具结果全部落地后注入插话，恰好是在避免这类拆对。

### 必须替换的条款

- 删除 02 §2.3/§3.4 的 `pending` 与 `suffix` 两个分类字段及固定拼接顺序。
- `ReplacementManifest` 改为只描述 `safeCut` 前的替换前缀；`suffix` 定义为 **journal 中 `safeCut` 之后到当前末尾的原序记录**，不是按水位筛选的 refs。
- `safeCut` 必须同时满足：前缀投递状态为 proven 或 legacy_assumed；不切开 tool pair；不切开进行中的 sampling/materialization 事务。
- `InputAccepted` 不进规范历史，因此压缩期间到达的插话天然不会进入 replacement，也不会被摘要。
- UI 顺序由 `acceptanceSeq/uiOrder` 独立物化；不要复用模型历史顺序，否则 A1 晚到时用户已发送的 U1 会在界面上跳位。

---

## P0-2：冻结 `pendingRange` 遇上后续 `InputSampled`，既会重复投递，也没有确定恢复结果

**判定：架构 + 恢复协议问题。** 02 §2.3 的 manifest 同时冻结 `pendingRange` 和 `sampledThroughSequence`，但 03 §7 没有规定后续 `InputSampled` 如何改写已提交 replacement。

### 最小交错

初始 `sampledThrough=2`，U3(seq=3)、U4(seq=4) 未投递；候选 M 的 `pendingRange=(2,4]`。

1. t1：常规请求覆盖 U3/U4；响应事务提交 `A(seq=7)+InputSampled(through=4)`。
2. t2：候选 M 随后提交，manifest 仍是 `pendingRange=(2,4], sampledThrough=2`。
3. t3：恢复或物化 M。

两种实现都错：

- 忠实使用 manifest：U3/U4 再次进入 pending，下一次请求重复投递；
- 使用 journal 当前水位 4 过滤 pending：避免了重复，但已提交 manifest 的物化结果随实现分叉，`stateHash`、suffix/retained 边界和预算均不确定。

“安装时自动扩展 `pendingRange.toInclusiveSeq`”只处理新增 append，不能处理 pending 因 `InputSampled` 而**收缩/转正**，所以不是修补方案。

### 必须替换的条款

- mailbox 条目只有 `accepted -> materialized -> sampled/cancelled/orphaned` 状态；`InputSampled` 引用 `inputId` 或 materialization ID，不反向改写 replacement。
- `HistoryAppended` 只在 `PrepareSampling` 中产生；已物化输入若尚未被成功响应覆盖，本来就在 `safeCut` 后的原序 suffix 中，无需 pending 重分类。
- 删除 `pendingRange` 的自动扩展语义。恢复只按 journal 顺序重放，物化函数不得读取“当前全局水位”偷偷修补旧 manifest。

---

## P0-3：`coveredMaxSequence` 缺少前缀封闭条件；多输入覆盖会产生空洞确认

**判定：投递协议未闭合。** 02 §3.3 只说覆盖本次请求包含的输入，没有证明“所有 sequence 小于等于 coveredMax 的输入都在请求中”。一旦投影跳过任何输入，单个最大值会把空洞标记成已投递。

### 可复现空洞

构造一个合法投影：请求包含 input seq=1、2、4，但 seq=3 因预算裁剪、孤儿归一化或迁移尾部策略未进入最终序列化请求。响应成功后提交：

```
InputSampled { through: coveredMaxSequence = 4 }
```

结果是 seq=3 从未送达，却被水位 4 覆盖；后续 pending 计算永久漏掉它。压缩摘要输入若丢弃过最旧 pending，再以最大 seq 记账，也会触发同一问题。

### 必须替换的条款

二选一，推荐前者：

1. `SamplingCoverage { requestId, executionId, inputIds[], materializedIds[], throughSequence }`，其中 `throughSequence` 只能推进到**连续已覆盖前缀**；非连续覆盖逐项记录，不能用一个 max 跨洞。
2. 若坚持只用标量，必须把 `INV-COVER-PREFIX-CLOSED` 写成投影前置条件：请求未包含任一 `sequence <= coveredMax` 的输入时，禁止生成该计划；否则拒绝请求。

另外，`InputSampled` 必须带 `responseId + executionId + requestFingerprint`，并与 assistant envelope、usage 在同一事务；旧 execution、失败、取消、重试、摘要和空响应以外的异常路径均不得推进。空成功响应只能确认其实际覆盖集合。

---

## P0-4：CommitInFlight 与普通 append 没有单写程序列协议，`appendSeq` 无法实现或恢复

**判定：架构问题；现有代码也有同型风险。** 02 §3.1 允许普通 append 不使压缩候选失效，但 03 §5 没有规定并发 effect 如何分配帧序号、链哈希和事务连续区间。

### 最小交错

压缩 C 基于 `baseAppendSeq=10`，开始写盘；期间普通 append A 到达。

| 写入顺序 | 后果 |
|---|---|
| A 与 C 都按旧快照构造 `seq/prevHash` | 同 seq 或断链；恢复停止，已提交事务可能一起作废 |
| A 先提交，C 后提交 | C 提交时当前 appendSeq=11；若按当前状态校验 `baseCAS`，恢复会拒绝 C；若接受，又必须重放 A |
| C 先提交，A 后提交 | 只有 A 作为 C 的后继原序重放才正确；v2.1 的固定 pending/suffix 做不到 |
| C 的 fsync 结果未知，仍接受 A | A 的投影基底不确定；恢复后可能与执行时语义不同 |

02 的 `JournalRecord` 字段中根本没有 `appendSeq`，§3.1 却把它放进 CAS；03 也没有快照/回放如何恢复该值。当前实现可作为迁移反例：`StorageManager.writePending()` 在 `writeInFlight` 时直接返回 false，而 `flushConversations()` 不等待后续 `writeAgain`（`StorageManager.ts:90-124`），布尔值不能充当事务回执。

### 必须写入状态机的条款

1. 每会话一个 `JournalSequencer`，事务批次是唯一序列化单位：一个事务的所有数据帧和提交帧必须连续，禁止跨事务交错。
2. `seq`、`appendSeq`、`prevHash/chainHash` 在**入队线性化时**由单写者分配，不能在异步 effect 完成后各自分配。
3. reducer 的同步命令顺序决定事务顺序；effect 只能回报 `CommitSucceeded/CommitFailed/CommitUnknown`，不得重入修改当前 reduce。
4. `appendSeq` 必须是持久化字段：明确它是否只计规范历史 append、rollback/edit 是否推进、快照如何恢复；否则从 CAS 删除。
5. `CommitUnknown` 期间暂停该会话后续规范历史写入；先恢复裁决。安全前缀模型下，普通 append 可以并发准备，但是否并发落盘由单写者决定。

---

## P0-5：`CommitUnknown` 的恢复目标写错，且“已提交未安装”与 04 的等价不变量冲突

**判定：架构 + 测试缺口。**

03 §3.3 已要求显式 `TxnCommitted`，但 §5.2 又保留“单帧 `txnIndex=0,txnLast=1` 即提交”；§5.4 也仍用 `txnLast` 裁决。两套提交判定必须删成一套。

### 最小交错

1. 压缩事务 C 的提交帧完整落盘，fsync 返回成功。
2. 进程在 `Installed` 前崩溃；崩溃前最后一次 live projection 仍是旧窗口。
3. 重启后按 03 §7 回放完整事务，会应用 C。
4. 这违反 04 §4.4“恢复后投影必须等于崩溃前最后一次 Installed”，但符合“已提交事实优先”。

因此错误的是 04 的不变量，不是恢复应用 C。**Committed 才是事实，Installed 只是可重建缓存。**

另一个必须补的断点：若发现坏尾/不完整事务，不能直接在其后追加新事务；03 的扫描遇坏帧即停止，后续事务永远不可见。必须先截断或滚动隔离该尾部，再写 `RecoveryPerformed`。

### 必须替换的条款

- 唯一提交点：属于该 txn 的 `TxnCommitted` 帧完整、CRC/hash/recordSeqs/chain 校验通过。数据帧完整不等于提交。
- 恢复目标改为：**按 journal 顺序应用全部已提交事务后的投影**。`ProjectionInstalled` 如需记录，只是观测事件，不能限制恢复。
- 进程内 `CommitUnknown`：冻结该会话写入并扫描日志；有合法提交帧则补 apply，无则作废。不得直接回滚成未提交，也不得重试同一 txn。
- 恢复发现坏尾时，先原子地截断/隔离坏尾，再允许新 append；重复恢复必须得到同一 `stateHash`。
- 03 §7 校验 compaction 的 `baseCAS` 时必须针对其**历史基准点**并重放后继事务，不能拿恢复后的当前 appendSeq 直接判 stale；否则 live 已 rebase 安装的压缩会在重启后被错误invalidate。

---

## P0-6：`inputRevision` 单独不能隔离编辑/删除与旧 run；mailbox 归属也未定义

**判定：架构问题。** 02 §3.2 要求所有回调校验 `inputRevision`，但没有规定“用户破坏性动作”和“旧回调提交”谁先线性化，也没有规定旧 run 的未物化插话如何处理。

### 最小交错

1. run R1（`executionId=7,inputRevision=3`）的工具 T 正在执行。
2. 用户编辑/重生成，事务 E 把 `inputRevision` 增至 4；同时新 run R2 启动。
3. T 的完成回调晚到，携带 `(executionId=7,inputRevision=3)`。

若只在 effect 发起时校验、完成事务不再同步校验，T 会写入新历史；若直接丢弃 T，而 E 后历史仍保留对应 tool_call，又必须有且仅有一个确定性的 aborted result。若 R1 的 mailbox 条目默认带入 R2，还会在用户不知情时把旧插话发给新任务。

### 必须写入状态机的条款

- 所有完成命令在同步 reducer 内重新校验 `{conversationId, executionId, runGeneration, inputRevision, resetVersion}`；effect 开始时的校验不作数。
- 编辑、删除、重生成、回滚必须在**一个同步命令**内：推进 revision、使旧 execution 失效、取消其待提交回调、推进必要的 projection epoch。
- 每个 mailbox 条目带 `inputRevision/acceptanceSeq/state`。破坏性动作把旧 revision 的未物化条目标为 `orphaned`：UI 可见、不得采样、不得静默删除；是否重发由用户决定。
- JournalSequencer 对已入队但尚未提交的旧 execution 事务做同样 fence；已经排在破坏性事务之前提交的事实属于旧基底，由编辑/回滚事件在其上变换。
- `executionId` 是进程内 fence；`recover()` 必须递增持久化 `runGeneration` 并清空 live run ownership，防止恢复前回调继续写入。
- 工具调用若仍留在规范历史，旧结果被拒后必须由投影生成稳定 ID 的 `aborted` result；若调用已被编辑删除，结果只进审计，不进规范历史。

---

## P0-7：legacy 基线条款互相矛盾，且不能复用 `InputSampled`

**判定：架构问题。** 02 §2.2 写“缺失 metadata 的旧导入项按未投递处理”，§8 又写“最后一个完整 turn 建 `legacy_assumed` 基线”。若按前者实现，旧会话仍会全部成为 pending，重现迁移死锁。

### 必须替换的条款

- 迁移事务写独立的 `LegacyDeliveryBaselined { throughSequence, confidence: legacy_assumed, ruleVersion }`，**不得伪造 `InputSampled`**。
- 每项投递状态至少区分 `proven / legacy_assumed / unknown / pending`；`legacy_assumed` 前缀允许摘要和确定性降级，但事件必须记录 `legacy_assumed_compacted/legacy_degraded`。
- 只有末尾不完整 turn、空工具结果、明显中断尾部保持 pending；正常新消息不推进 `inputRevision`，避免首次压缩活锁。
- 断网且 assumed 前缀超预算时，只允许对 assumed 前缀做确定性裁剪，保留最后 N 个完整 turn 与 pending 尾部；不得把首次网络请求当成唯一水位推进机会。
- §2.2 的“缺失 metadata 一律未投递”改为“未经过 legacy baseline 裁决前为 unknown；baseline 事务后按其状态投影”。

---

## mailbox/安全前缀模型的新边界

### 能消除的问题

- **因果倒置**：canonical 顺序就是 materialization 的 journal 顺序；请求在途时只写 mailbox，响应先落 canonical，下一次采样再物化插话。
- **pending 重分类/重复**：没有冻结 pendingRange；`InputSampled` 只推进投递证明，不改 replacement。
- **普通插话导致压缩活锁**：append 只发生在 safeCut 之后，不使候选失效；压缩事务与后继 append 由单写者定序。
- **工具结果与插话顺序**：工具执行期间 U 只在 mailbox；T 先按工具因果位置落 canonical，下一次 `PrepareSampling` 再物化 U，得到 `A(call) -> T(result) -> U`，不拆对。

### 不能消除、必须显式接受的反例

**跨进程 exactly-once 不可能。** 最小交错：

1. `PrepareSampling` 已物化 U，请求已发出；
2. 服务端已处理，进程在 `recordModelResponse` 提交前崩溃；
3. 恢复看到 U 未被成功响应覆盖，重试只能再次发送。

因此必须记录 `SamplingAttempt { requestId, inputIds, requestFingerprint }`，支持 provider 幂等键时复用同一 key；否则明确 at-least-once、记录重复风险。UI 按 `inputId` 去重只能避免双气泡，不能避免模型看到两次。**不得用 `InputDispatched` 冒充 `InputSampled`。**

另一个边界：若长期没有成功响应，`safeCut` 可能停在 0。此时禁止摘要未投递 canonical 输入；应报上下文/投递阻塞并保留原文，不能借压缩“假装送达”。legacy assumed 是唯一可压缩的未 proven 前缀。

---

## 对现有代码与测试的判定

- **不是现有内核代码 bug**：上述 P0 主要是 v2.1 目标架构缺陷；当前仓库尚无 `ContextKernel/JournalStore`。
- **迁移时必须替换的现有语义**：
  - `steerWork()` 先入内存 `workSteerQueue`、再 `conv.messages.push()` 和 fire-and-forget `persistConversations()`（`ChatViewModel.ets:2646-2654`），不满足“先持久化再采样”。
  - `executeWorkLoopDriver()` 启动即 `workSteerQueue.clear()`（`ChatViewModel.ets:3856-3857`）；mailbox 模型下不得清除未物化输入。
  - `StorageManager.flushConversations()` 的布尔值不是提交回执，`writeInFlight` 时直接 false 且不等待 `writeAgain`（`StorageManager.ts:69-124`）。
  - `compactWorkHistoryIfNeeded()` 在 await 后直接 `messages.splice(...)`（`ChatViewModel.ets:4712-4717`）；新内核禁止 effect 直接改 live，只能投递完成命令。
- **测试缺口**：现有 `test-core.mjs` 主要验证 `SteerQueue` FIFO 和驱动状态机，`test-storage-review.mjs` 验证压缩写失败回滚与 flush 布尔传播；没有 journal 交错、CommitUnknown、恢复等价、旧 execution fence、legacy baseline 的模型检查。以下用例应作为实现门槛，而不是实现后再补。

---

## 必须进入模型检查的用例

| ID | 最小模型/交错 | 必须成立的断言 |
|---|---|---|
| MC-01 | R1 在途 -> U accepted/materialized 前后交错 -> A1 晚到 -> 压缩 | canonical/model 顺序为 `U0,A1,U1`；不得出现 `U1,A1` |
| MC-02 | `A(call)` 后 U accepted，再 T(result)，再 PrepareSampling | 顺序为 `A,T,U`；任一投影中 call/result 都相邻且一一对应 |
| MC-03 | 候选 safeCut=k 后连续 append、工具结果、响应、InputSampled，再提交/恢复 | 无论提交先后，恢复均等于按 journal 全序重放；post-cut 内容原序保留 |
| MC-04 | 压缩 CommitInFlight 时普通 append；分别让两者先获得 sequencer | 无同 seq、无断链、无事务帧交错；append 不丢 |
| MC-05 | CommitUnknown：提交帧完整/缺失/半帧/fsync 报错四种裁决 | 已提交必应用且只应用一次；未提交不生效；裁决前无后续写入 |
| MC-06 | 压缩已提交未 Installed 即崩溃；快照分别停在压缩前/后 | 恢复结果都等于“全部已提交事务投影”，不是崩溃前 live Installed |
| MC-07 | 坏尾后尝试新 append，再崩溃恢复 | 坏尾先被截断/隔离；新事务可恢复；重复恢复 stateHash 相同 |
| MC-08 | 请求覆盖多个 input；投影故意排除中间 seq；成功响应 | 不存在空洞确认；未覆盖 input 仍待投递；水位只推进连续前缀 |
| MC-09 | PrepareSampling 后、发送前崩溃；发送后响应前崩溃 | 前者不重复物化；后者明确 at-least-once，不伪造 sampled |
| MC-10 | 工具在途时 edit/regenerate/delete；旧回调在 E 前后完成 | E 前提交者成为编辑基底；E 后旧 execution 一律拒写；mailbox 旧条目 orphaned |
| MC-11 | 旧 execution 的 tool result 被拒，但 tool_call 仍存在 | 投影恰有一个稳定 ID 的 aborted result；跨恢复 ID 不变 |
| MC-12 | 2MB legacy 会话、断网、末尾完整 turn + 中断尾部 | assumed 前缀可降级/摘要；尾部 pending 不丢；首次投影不超预算；恢复幂等 |
| MC-13 | U1 accepted -> `/compact` -> U2 accepted；压缩期间工具结果到达 | 控制与文本按 acceptanceSeq 执行；压缩不吞 mailbox；结果顺序不拆工具对 |
| MC-14 | 连续 200 步、多次压缩、取消、恢复、切换模型/协议 | live 与 replay 一致；无孤儿工具对；工作状态证据引用仍可解析 |

---

## 实现时必须保留的 5 条不变量

1. **INV-J1 单一全序**：每会话事务帧连续、提交原子；`seq/appendSeq/hash` 由单写者按线性化顺序分配；恢复只认唯一 CommitMarker。
2. **INV-H1 历史保序**：canonical 历史顺序等于 materialization journal 顺序；压缩只替换 safeCut 前缀，post-cut 与 mailbox 永不按水位重排。
3. **INV-D1 投递不伪证**：只有成功常规响应能在同一事务推进实际覆盖集合；连续水位不得跨洞；崩溃重试按 at-least-once 处理。
4. **INV-F1 完成命令可围栏**：所有异步完成在同步 reducer 内校验 execution/runGeneration/inputRevision/resetVersion；破坏性动作原子取消旧 run 并隔离旧 mailbox。
5. **INV-R1 恢复即事实重放**：Committed 优先于 Installed；恢复按 journal 全序应用已提交事务，坏尾先隔离，live/replay/重复恢复得到同一 `stateHash`。

**最终判定：可以停止调研并进入重实现，但上述 P0 条款必须直接成为状态机和模型检查的一部分；按 v2.1 原文的 `pending/suffix + pendingRange + coveredMaxSequence` 编码会返工。**

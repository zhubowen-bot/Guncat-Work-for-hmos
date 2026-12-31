# 14 — 持久根闭合、保留清单与隐私擦除协议

时间：2026-12-30 UTC
性质：只读设计与对抗推导；不修改 Guncat 仓库，不实现，不授权编码。
对象：`design/12` §7/§12，design/01、02、03、05、07、08、11，research/04、11、12。
结论：**v3 的“根集合枚举 + 先写保留清单再删除”方向正确，但还不是可实现协议。** 必须补齐根权威、引用闭包、保留清单提交屏障、段截断、证据可用性、隐私代次切换和配额失败语义。本文给出候选闭合协议；若后续被反例推翻，应替换本文而不是补丁式保留。

---

## 0. 总结论

1. **唯一事实认证器是已提交事务及其精确 CommitMarker。** 审计 JSONL、UI 快照、会话列表、检索索引、文件存在性、引用计数表都不是事实根。
2. **根不是“当前快照直接引用的对象”，而是从一组有保留理由的权威根出发，沿强引用边求得的传递闭包。** WorkingState、evidence、mailbox、分支、rollback、verification、artifact、审计水位都必须入图。
3. **普通 GC 的删除授权只能来自已提交 RetentionManifest。** 清单在 sequencer 的无交错屏障上生成，绑定 `journalId/baseSeq/baseChainHash/rootPolicy/closureHash`，先提交并 fsync，后删除。
4. **段截断是特殊的根迁移，不是普通删文件。** 只有当已提交快照覆盖段尾、链锚点连续、快照的完整语义闭包已保留，并且新保留清单已提交，才能删除旧段。快照只保存 `retentionManifestId + closureRootHash`，复用分页 Merkle closure，不内联全量引用。
5. **证据 availability 是提交化状态，不是 GC 后的解释。** `available -> omitted` 必须先提交降级裁决；`erased/missing` 必须级联降级 claims；不能删完再把悬空称为 omitted。
6. **隐私擦除不是 append 一条 SessionDeleted，也不是普通 GC。** 追加日志与“物理消除历史明文”存在根本冲突；选择性擦除必须建立净化后的新日志代次，完整会话擦除必须删除全部派生副本并保留最小防复活墓碑。默认文案只承诺应用命名空间内副本已删除，不承诺 Flash 取证级擦除。
7. **空间不足时允许阻塞，不允许借 GC 猜。** 无法证明对象无根引用时进入只读/存储压力状态；不得静默裁证据、截日志或伪造擦除成功。
8. **工具批次若设原子屏障，只能是“采样/物化屏障”，不能是“结果持久化屏障”。** 已完成的工具副作用必须逐项尽快提交；崩溃恢复对未完成项补稳定 aborted result。
9. **默认审计为强保证，跨会话物理去重默认关闭。** `best_effort` 审计必须显式配置并由 UI 明示；跨会话 blob 去重是可选项，开启后才需要全局租约和跨会话根闭包。

---

## 1. v3 仍未闭合的七个反例

### 1.1 当前快照不引用，不等于对象无根

当前 replacement 不引用旧 blob B，但一个仍可回退的 checkpoint、分支分叉点或历史 WorkingState 引用 B。按“当前快照未引用即删”会破坏回退、分支或证据复核。

### 1.2 保留清单自身没有权威代次

若先写一份清单 L，再并发提交引用旧对象 O 的事务 T，随后按 L 删除，可能把 T 的合法引用删掉。必须规定清单的 `baseSeq`、提交屏障和后继事务引用规则。

### 1.3 快照覆盖 seq，不等于覆盖语义根

快照 S 覆盖到 seq=160，但遗漏 C150 的 WorkingState evidence。S 的 `stateHash` 可以自洽，段也可以“安全截断”，随后 evidence 悬空。截断前必须验证快照的**语义引用闭包**，而非只验证 appliedSeq/stateHash。

### 1.4 审计水位可以被伪造

审计文件尚未 fsync，却把 `appliedAuditSeq` 推进；随后截断事实段，审计缺事件且无法重建。审计水位必须由可恢复的投影回执产生，且回执只能确认已持久化投影。

### 1.5 普通删除与隐私擦除目标相反

普通 GC 追求保留必要事实；隐私擦除要求消除指定内容及其派生副本。把 `SessionDeleted` 留在 append-only 日志里，会让旧 segment、快照、`.tmp`、审计行和 blob 中的原文继续存在。

### 1.6 引用计数表不是根

崩溃可能使“日志已提交、计数未加”或“计数已减、对象未删”。计数和增量 ref index 只能作加速结构，必须能由清单和后继日志重建；冲突时以对象图和 CommitMarker 为准。

### 1.7 工具批次原子化会放大副作用不确定性

若一个批次有五个工具，三个已执行并产生外部副作用，却因“等全部结果到齐才提交”而崩溃，恢复既不能安全重放，也不能声称未执行。原子屏障若跨持久化边界，会把上下文问题扩大成外部副作用问题。

---

## 2. 术语与对象全集

### 2.1 物理对象

持久层只管理以下对象；未列入者不得私自成为长期事实源。

| 类型 | 作用 | 是否可作权威根 | 说明 |
|---|---|---|---|
| `JournalSegment` | 保存帧、事务、CommitMarker | 是，受代次与截断协议约束 | 唯一事实载体 |
| `CommitMarker` | 认证一个事务 | 是 | 必须精确绑定 recordSeqs/payloadHash/chainAnchor |
| `Snapshot` | 加速恢复 | 条件是 | 未被截断依赖时可删；被保留清单绑定后成为恢复根 |
| `RetentionManifest` | 授权保留/删除集合 | 是 | 必须自身已提交、完整、可校验 |
| `Blob` | 大正文、媒体、摘要、WorkingState 等内容寻址对象 | 否，是被引用对象 | 默认仅会话内物理去重；跨会话去重为可选项，开启时按全局引用闭包管理 |
| `MailboxContent` | InputAccepted 的唯一正文 | 否，是被引用对象 | 可内联或 blob 化，但只能有一个权威正文 |
| `AuditProjection` | 审计 JSONL/检索投影 | 永否 | 可丢失重建；其持久水位可成为事实 |
| `UiMaterialization` | UI/会话列表/搜索索引 | 永否 | 可删可重建，不参与事实裁决 |
| `QuarantineObject` | 坏尾、坏帧、未知事务隔离物 | 恢复期是 | 裁决前禁止 GC |
| `StagingObject` | 临时文件、待提交 blob、待切换擦除代次 | 活跃事务期是 | 不得被普通 GC 抢跑 |
| `EraseManifest/Tombstone` | 隐私擦除进度与防复活 | 是 | 不含被擦除原文 |
| `ExternalLocator` | 工作区文件、URI、外部产物 | 不归本 GC 删除 | availability 需单独探测，不能冒充已保留 blob |

### 2.2 逻辑引用

引用必须带类型、目标、强度和版本：

```text
ObjectRef {
  objectKind
  objectId                 // 内容寻址 hash 或稳定逻辑 ID
  expectedHash?            // 强引用必须有；外部对象可为版本/摘要
  expectedVersion?
  strength: strong | weak | audit_only
  role: history | mailbox | summary | working_memory | evidence |
        | checkpoint | protocol | verification | artifact | audit | recovery
  sourceSeq?               // 产生该引用的已提交事务
  branchId?, lineageId?, rollbackEpoch?
}
```

- `strong`：目标缺失或 hash 不符会使当前恢复、回放、验证或声明的能力不成立。
- `weak`：只用于导航/优化；缺失必须显式降级，不能影响事实恢复。
- `audit_only`：只表达审计需求；若产品承诺审计完整，它在对应审计水位前必须按强引用保留。

**禁止把一个 JSON 中出现过的所有字符串都当引用。** 每个记录类型必须有确定性的 `extractRefs(record)`；未知字段、未知 record type、未知 schema version 一律使 GC 停止，而不是忽略后删除。

### 2.3 强引用图

节点是物理对象和必要逻辑对象；边由 `extractRefs` 产生。至少包含：

```text
JournalSegment -> committed txns -> records
Snapshot -> appliedChainAnchor + materialized state refs
ReplacementManifest -> prefix/summary/retained/suffix/protocol refs
ReplacementManifest -> WorkingMemorySnapshot
WorkingMemorySnapshot -> acceptedInputs / evidence / artifacts / verification
Evidence -> source history item / source blob / external locator
MailboxEntry -> contentRef
Checkpoint/Branch -> fork point / replacement / rollback lineage
RetentionManifest -> roots / chain anchors / snapshots / closure pages
AuditCursor -> not-yet-projected committed records
EraseManifest -> sanitized generation / tombstones / pending physical deletions
```

`HistoryItemEnvelope`、tool pair、turn boundary、WorkingState entry 可以是逻辑节点；其物理落点由 segment 或 blob 引用解析。逻辑 ID 存在不等于物理对象存在。

---

## 3. 根权威与根集合

### 3.1 三层根，避免把缓存当事实

#### A. 认证根（决定“哪些事实存在”）

- 当前 `journalId`、当前日志代次和活跃段；
- 所有尚未被合法截断的已提交事务；
- 当前有效 CommitMarker 链头及保留的链锚点；
- 未裁决 `CommitUnknown`、坏尾隔离记录；
- 当前有效 `RetentionManifest`；
- 活跃 `EraseManifest` 与防复活 tombstone。

认证根由恢复协议决定，不能由普通 GC 自行缩减。

#### B. 语义根（决定“哪些能力必须仍然成立”）

- 当前已安装 replacement 及其完整强引用闭包；
- 当前 replacement、每个活跃分支最近 1 个满足连续性证明的可回退 checkpoint、当前分支分叉点；branch 默认保留到用户删除；
- 当前及上述恢复目标所需的 WorkingMemory、evidence、verification、artifact；
- 未物化、未取消的 `InputAccepted`；已物化但未投递的真实历史后缀；
- `DeliveryUnknown` 及其请求覆盖、投影、协议指纹；
- 当前协议绑定、工具配对、resume 元数据；
- 默认强审计模式下，所有 `seq > appliedAuditSeq` 的已提交事实；`best_effort` 模式必须显式配置、持久化审计缺口区间并由 UI 明示；
- 用户显式 pin、保留策略尚未过期的对象；rollback tombstone/accepted tombstone，直到任何旧 checkpoint/branch 都不能复活该状态。

#### C. 运行根（决定“哪些临时对象不能抢删”）

- 已登记且未完成的 blob allocation/staging intent；
- 正在写入或 fsync 的事务；
- 等待恢复裁决的坏尾/隔离对象；
- 正在执行的隐私擦除代次；
- 跨会话 blob GC 的全局租约与未完成删除清单。

UI 快照、会话列表、搜索缓存不是语义根。它们可以为了性能保留，但不得挤占事实对象的保留预算。

### 3.2 根集合的精确形式

```text
RootSet(H) = {
  AuthenticatedRoots(H),
  SemanticRoots(materialize(H), retentionPolicy),
  OperationalRoots(H)
}

Closure(H) = leastFixedPoint(
  RootSet(H),
  refs = union(extractStrongRefs(object)) for object in refs
)
```

`H` 必须是一个已提交事务边界。只扫描“当前内存状态”不算；必须能由 `baseSeq/baseChainHash` 重放得到同一 RootSet。

### 3.3 缺根判定

- 任一强引用目标不存在、hash 不符、版本不符：不是“无引用”，而是 `DanglingStrongRef`。
- 发现悬空强引用：停止安装新快照/checkpoint、停止 GC、停止段截断，进入只读恢复。
- 可以从其他保留根重建目标时，先重建并校验；不能重建时保留故障事实，相关 claim 降级 `missing/unverified`，但不得自动开放写后宣称完整。
- `weak/audit_only` 缺失可以降级；但若该对象承载产品承诺的审计完整性，则必须先有显式、已提交的策略变更。

---

## 4. RetentionManifest：删除授权的唯一来源

### 4.1 为什么必须有清单

“先持久化保留清单，再删除对象”不能只是一次临时写文件。清单必须回答：

- 它基于哪条已提交链头？
- 它保留了哪些根、哪些传递引用、哪些链锚点？
- 哪些对象被明确退役？
- 清单是否已提交？
- 崩溃后如何继续或证明未开始删除？

因此清单本身进入同一事务顺序，并由 CommitMarker 认证。

### 4.2 Schema

```text
RetentionManifest {
  schemaVersion
  manifestId
  generation                  // 单调；只用于诊断，不单独作权威
  journalId
  journalGeneration           // 隐私擦除会切换
  baseSeq                     // 构建闭包时最后已提交 seq
  baseChainHash
  previousManifestId?
  retentionPolicyHash
  eraseEpoch

  roots: RootDescriptor[]      // 为什么保留，而非只有对象 ID
  chainAnchors: ChainAnchor[]
  retainedSnapshots: SnapshotRef[]
  retainedSegments: SegmentRange[]
  retainedCheckpoints: CheckpointRef[]
  retainedBranches: BranchRef[]
  mailboxRoots: InputId[]
  deliveryUnknownRoots: RequestId[]
  auditRoots: AuditCursor[]
  operationalRoots: AllocationId[]

  closureScheme: 'merkle-page-v1'
  closure: ClosurePageRef[]    // 按 objectKind/objectId 排序，含 strong refs 摘要
  closureHash                 // closureRoot；快照只引用此根和 manifestId
  objectCount
  logicalBytes

  retiredObjects: ObjectRef[]  // 明确允许删除；必须与 closure 不相交
  retiredSegments: SegmentRef[]
  firstRetainedSeq

  auditProjectionReceipts: ProjectionReceipt[]
  createdAt
}
```

`RootDescriptor` 至少有 `rootKind/rootId/reason/policyVersion/sourceSeq`。`closure` 可以分页并形成哈希树；逻辑上是一份完整清单，不能只保存 Bloom filter 或引用计数。

分页 closure 是快照、GC、段截断复用的同一份权威对象图摘要。Snapshot 只保存 `retentionManifestId + closureRootHash (+ appliedSeq/appliedChainHash/stateHash)`，不内联全量引用；缺 closure page 或根哈希不符时，快照不得作为回放/截断根。

### 4.3 提交屏障算法

```text
planRetention():
  require recoveryHealthy && no CommitUnknown && no badTail && no activeErase
  acquire sequencerExclusive
  H = currentCommittedSeq
  state = replayCertifiedState(H)
  roots = deriveRootSet(state, policy, operationalIntents)
  closure = computeStrongClosure(roots)
  require closureComplete(closure)       // 缺任一强引用即失败

  stage required snapshot/closure pages/missing root migrations
  fsync all staged objects

  M = buildManifest(baseSeq=H, baseChainHash=chainHashAt(H),
                    roots, closure, retired=complementWithinOwnedStore)
  require disjoint(M.closure, M.retiredObjects)
  txn = appendDurable(records=[RetentionManifestCommitted(M)])
  require txn.commitMarker.valid
  install M as currentRetentionManifest
  release sequencerExclusive
  return M
```

关键约束：

1. `H` 与清单事务之间不得插入其他事务。清单事务是 seal 时实际前驱 `H` 的直接后继。
   - closure 扫描与 seal 必须处于同一同步 reducer 屏障；
   - 扫描期间任何新事务入队，清单作废并重新扫描；
   - 禁止混用“扫描时链头”和“提交时链头”；
   - group commit 中清单仍是队尾事务，直接前驱是队尾前一事务的 CommitMarker。
2. 清单提交后才允许按 `retiredObjects/retiredSegments` 删除。
3. 清单提交后的新事务只能引用“`H` 时已可达对象”或“已登记的新对象”。若实现允许其他来源，必须在提交前把目标重新加入根集合。
4. 删除器在 unlink 前仍应检查后继 ref delta；发现新引用则跳过并记录，绝不为了完成清单而删除。
5. 清单只授权删除其明确列出的 `retired*`；未列出对象默认保留。
6. `retiredObjects` 可以是空集。空间紧张不是放宽证明的理由。

### 4.4 崩溃后的清单裁决

| 磁盘状态 | 裁决 |
|---|---|
| 清单数据完整但无 CommitMarker | 未授权删除；可隔离/重建，禁止按其 retired 列表删除 |
| CommitMarker 完整且精确匹配 | 删除已授权；恢复可继续执行 retired 列表 |
| CommitMarker 存在但清单对象缺失/损坏 | 严重持久故障；停止 GC 与截断，进入只读恢复 |
| 清单已提交、尚未删除 | 保留闭包，执行或重试退役 |
| 删除进行中 | 按清单继续；已删对象不得重新成为根 |
| 新事务引用了本应退役对象 | 协议违反；立即停止删除，从日志重建 ref index |
| 清单 baseChainHash 不属于保留链 | 清单不可用；停止 GC，尝试从事实日志重建 |

### 4.5 清单代次与回退

- 同一时刻只有一个“当前删除授权清单”。旧清单可以保留作审计，但其引用闭包不自动成为根，否则永远无法 GC。
- 若产品要求保留回退快照，必须把这些快照及其闭包显式列入当前 roots。
- 新清单提交前，旧清单及其所需对象必须保留；提交后，旧清单独有对象才可退役。
- 当前清单损坏时，不能悄悄拿旧清单授权新的删除。是否回退到旧恢复点，由快照/链连续性协议裁决。

---

## 5. 引用闭包算法

### 5.1 全量重建

全量重建只用于迁移、损坏恢复和周期性校验：

```text
rebuildClosure(H):
  roots = deriveRootSet(replay(H))
  queue = roots
  seen = {}
  while queue not empty:
    id = queue.pop()
    require ownedOrExternal(id)
    if id in seen: continue
    obj = loadMetadataAndVerifyIdentity(id)
    require obj exists or explicitExternalAvailabilityState
    refs = extractStrongRefs(obj)
    require schemaKnown(obj)
    seen[id] = digest(refs)
    queue.push(refs)
  return canonicalSort(seen)
```

正确性规则不设“扫描超时后继续删”。超时只能中止本次 GC。

### 5.2 增量维护

每次事务提交时，由同一 reducer 计算：

```text
RefDelta {
  txnId, seq, chainHash
  addedLogicalRefs[]
  removedLogicalRefs[]
  addedObjects[]             // 本事务新登记对象
  retiredObjects[]           // 只表示逻辑不可达候选，不等于可删
}
```

- ref delta 是派生加速结构；其哈希可写入审计事件，但不是删除授权。
- 当前清单闭包 + `(baseSeq, H]` 的 ref delta 可重建 `Closure(H)`。
- delta 缺损、schema 未知或与记录重算不一致时，回退到全量重建；重建完成前不删。
- 引用计数只作快速否定：计数为零也不能单独授权删除；计数非零必须保守保留。

### 5.3 特殊对象的引用规则

**WorkingState**

- 当前 WorkingState 的每个 active/verified 条目、其 evidence、accepted input、artifact、verification、supersession 均入图。
- `superseded` 条目是否保留由回退/审计策略决定；仍被可回退 checkpoint 引用时必须保留。
- 模型 delta 原始输出若被审计策略要求，引用其 blob；否则不自动成为根。

**Evidence**

- `sourceItemId` 是逻辑定位，不是物理存在证明；还必须解析到 segment/blob/snapshot/external locator。
- `quote` 本身若在 WorkingState 中保存，就是派生明文副本，隐私擦除必须覆盖。
- `summary_excerpt` 和审计 JSONL 行不能反向充当原始 evidence。

**Mailbox**

- `InputAccepted` 的 contentRef 是强根，直到 materialized/cancelled/tombstoned 且对应状态被认证快照覆盖。
- materialized 后正文只保留一份；HistoryAppended 只引用 inputId/contentRef，禁止复制。
- accepted-but-unmaterialized 的必要约束投影引用 inputId/contentHash/mailboxSequence，不复制可独立修改的正文。

**Branch/rollback**

- branch 的 fork point、lineage、replacement、WorkingState、协议绑定是根。
- rollback tombstone/accepted tombstone 必须保留到任何旧 checkpoint/branch 都不能复活该状态之后。
- 仅“当前 epoch 不同”不是物理删除证明；若旧分支仍可恢复，它仍是根。

**Audit**

- 对承诺完整审计的会话，所有 `seq > appliedAuditSeq` 的事实是强根。
- `appliedAuditSeq` 只能在审计投影已 fsync 后推进，并与投影文件 digest 绑定。
- 审计 JSONL 本身永不是 evidence 或事实根；它只是可校验的派生副本。

---

## 6. Blob 提交、共享与删除

### 6.1 单会话提交顺序

```text
stageBlob(content):
  id = allocationId; register operational root
  write temp; fsync(temp)
  verify bytes/hash/size
  rename temp -> unreferenced blob path
  fsync blob directory
  return BlobRef

commitReferencingTxn(blobRefs, records):
  require every blob durable and hash-valid
  append data frames + CommitMarker
  fsync journal
  clear operational allocation root only after commit outcome is durable/known
```

- 日志提交后 blob 才对语义状态可见。
- 崩溃留下无引用 blob：先排除活跃 allocation/CommitUnknown/erase，再作为 GC 候选。
- 日志提交后发现 blob 丢失：持久完整性故障；只读恢复，不能只写事件后继续。

### 6.2 跨会话去重（可选，默认关闭）

默认采用**会话内内容寻址和会话内物理去重**：同一会话内相同 hash 共享物理 blob，不同会话即使内容相同也各自持有副本。引用 hash 仍用于完整性校验，但不等于跨会话物理去重。这个默认避免全局租约、跨会话隐私联动和移动端全局扫描。

只有用户/产品策略显式开启跨会话去重时，才启用以下全局协议：

同一 hash blob 可被多个会话引用，但删除需要全局租约：

1. 各会话清单提供引用摘要；
2. 全局 GC 取 `blobStoreEpoch` 租约；
3. 只删除“所有存活会话当前清单均未引用、无 operational root、无 erase/恢复任务”的对象；
4. 删除清单先持久化，再 unlink；
5. 删除后提交全局完成回执。

单会话隐私擦除只能移除自己的引用；若其他会话仍合法引用同一密文/对象，不能破坏其他会话。若产品要求按内容全局擦除，必须扩大擦除范围并让用户知情。

### 6.3 unlink 顺序

普通 GC 的顺序：

1. 新清单已提交；
2. 复核待删对象不在当前闭包、无后继新引用、无活跃 intent；
3. 删除 blob/派生投影/旧段；
4. fsync 相关目录；
5. 提交 `RetentionApplied` 回执。

回执不是删除授权；它只用于诊断和避免重复工作。崩溃后按已提交清单重试。

---

## 7. 段滚动与截断

### 7.1 可截断条件

待删段 `[firstSeq,lastSeq]` 必须同时满足：

1. `lastSeq <= S.appliedSeq`，且 S 是已提交、hash/chain 校验通过的快照；
2. S 的 `appliedChainHash` 属于当前保留链；
3. S 引用的 RetentionManifest 分页 Merkle closure 完整，包含 WorkingState/evidence/mailbox/branch/rollback/protocol/audit roots；快照只存 `retentionManifestId/closureRootHash`，缺页或根哈希不符即禁止截断；
4. 当前 RetentionManifest 明确把 S 列为恢复根，并列出 `retiredSegments`；
5. `firstRetainedSeq` 之后的链能从保留锚点连续验证；
6. 待删段不含当前清单自身、活跃坏尾、CommitUnknown、未完成擦除；
7. 至少保留当前活跃段和恢复所需最小尾部；
8. 新清单已提交。

### 7.2 快照先行的根迁移

当旧段含 evidence 原始正文、而当前 WorkingState 仍引用它时，有两个合法选择：

- 把旧段列入 retainedSegments；或
- 把 evidence 迁移到独立 blob/证据归档，提交新的 WorkingState 引用与 availability 状态，再截断旧段。

禁止只把 sourceItemId 留在新快照里，然后删除原始 envelope。

### 7.3 坏尾先隔离

发现坏帧后：

1. 停止该会话 append 与 GC；
2. 将坏尾所在段/后续字节隔离，记录隔离对象 hash 和起点；
3. 裁决 CommitUnknown；
4. 提交 `RecoveryPerformed`，修复活跃写入点；
5. 才能新 append 或执行保留计划。

“跳过坏帧继续找后面的 CommitMarker”禁止。

---

## 8. Evidence availability 与 tombstone

### 8.1 状态

```text
EvidenceAvailability =
  | { state: 'available', canonicalHash, sourceVersion, locator }
  | { state: 'omitted', reason: 'budget'|'retention', locator?, originalHash? }
  | { state: 'erased', reason: 'privacy'|'session_delete', tombstoneId }
  | { state: 'missing', reason: 'gc_bug'|'corruption'|'dangling', detectedAt }
```

状态变化是事实事务，不是读取失败后的临时文案。

### 8.2 状态转移

- `available -> omitted`：仅由显式保留策略触发。先提交 WorkingState 降级：相关 verified/support 失效，保存 locator/originalHash 和原因；新清单再把正文列为 retired。
- `available -> erased`：只能由隐私擦除协议触发；清除 quote/派生正文/可恢复副本，并级联 claims。
- `available -> missing`：发现非预期丢失；立即持久故障、只读恢复、停止 GC。不得为了继续运行改写成 omitted。
- `omitted/erased/missing -> available`：只有重新取得并验证原始来源后，通过新事务恢复；不能由模型声明恢复。

### 8.3 Tombstone

最小 tombstone：

```text
EvidenceTombstone {
  tombstoneId
  scopeId
  evidenceLogicalId       // 若本身敏感则使用不可逆伪onymous ID
  reason
  sourceVersion?
  eraseEpoch
  createdAt
}
```

- 不保存原文、quote、可恢复 blob 引用；是否保存原 hash 由隐私策略决定。
- 只要仍有 retained claim/checkpoint 指向该 evidence，tombstone 就是强根。
- 所有相关 claim 必须 `erased/unknown`，verification 不得继续 passed。
- tombstone 自身到期删除前，必须证明没有旧 checkpoint/branch/备份可复活它。

---

## 9. 隐私擦除协议

### 9.1 擦除范围

擦除请求必须明确 scope：

- 单条输入/证据；
- 单个 branch/turn；
- 整个会话；
- 会话及其工作区、审计、附件、缓存；
- 跨会话共享内容的全局擦除。

范围不清时先问用户，不自行扩大或缩小。

默认隐私域是整个 conversation，不是当前 branch。擦除必须覆盖所有 branch、checkpoint、snapshot、audit、search index、UI cache、tmp/bak/quarantine/spill。只有用户显式选择单 branch 擦除时，才允许缩小范围；此时必须明示其他 branch 仍保留，且不得宣称会话级擦除。

擦除意图本身是审计策略变更事务：将范围内审计承诺转为 `erased_tombstone`，记录不可恢复证明；范围外强审计根保持不变。

### 9.2 为什么必须切换日志代次

对已写入 append-only segment 的正文，追加删除标记不会消除明文。选择性擦除需要构造“不含被擦除内容的净化状态”，完整会话擦除则需要删除全部代次。

引入 `journalGeneration` 与原子活跃代次指针；普通 append 不切换代次，隐私擦除切换。

### 9.3 选择性擦除算法

```text
eraseSelective(scope):
  require no CommitUnknown/badTail
  acquire sequencerExclusive; block reads that would expose scope where feasible
  E = commit EraseManifest{scopeId, eraseEpoch+1, state:'prepared'} in old generation

  build sanitized state at H:
    replay old state
    remove/redact scoped content and all derived quotes/summaries/indexes
    cascade WorkingState/evidence/verification/artifact/protocol/mailbox/branch
    create minimal tombstones
  write required blobs/snapshot/new baseline to new journalGeneration
  commit new generation baseline, containing EraseManifest state:'baseline_committed'
  fsync new generation and directory

  atomically switch active generation pointer to new generation
  fsync pointer directory

  retire old generation for read/write
  delete old segments, old snapshots, old blobs, audit projections,
         UI/search materializations, temp/quarantine/staging copies
  fsync directories
  commit EraseCompleted in new generation
```

净化后的新基线必须保持工具配对、真实历史顺序、投递水位和分支语义；不能为了擦除一句话留下无法恢复的半状态。若无法构造一致净化状态，则进入只读并请求用户选择更大范围（如整个会话）擦除。

跨 branch 规则：

1. 默认擦除域为整个 conversation；净化新代次必须同时覆盖所有 branch lineage、checkpoint、snapshot、audit、search、cache；
2. 单 branch 擦除必须显式 scope，且只清理该 branch 派生副本；其他 branch 保留时必须向用户明示；
3. 擦除意图事务同时把范围内审计承诺转为 `erased_tombstone`，范围外强审计根不变；
4. rollback 不自动清除 DeliveryUnknown；相关请求覆盖、投影、协议指纹和审计引用保留到独立 `ResolveDeliveryUnknown` 裁决。

### 9.4 完整会话擦除

1. 提交/持久化全局擦除意图，生成 `eraseId` 与防复活 tombstone。
2. 停止该会话所有读写、后台任务、审计投影和共享 GC。
3. 枚举全部代次：journal、snapshot、blob、mailbox、audit、UI/search、`.tmp/.bak`、quarantine、spill、附件缓存、工作区（若在 scope 内）。
4. 删除或按平台能力安全擦除；跨会话共享对象按 6.2 裁决。
5. 从会话列表和全局索引移除。
6. 持久化 `EraseCompleted`；只保留最小 tombstone，防止旧临时文件/备份被重新导入。

### 9.5 崩溃裁决

| 断点 | 恢复动作 |
|---|---|
| prepared 后、新基线提交前 | 旧代次仍权威；继续构造净化代次，不开放普通写入 |
| 新基线已提交、指针未切换 | 新代次可验证则切换；否则重建/只读 |
| 指针已切换、旧代次未删 | 以新代次运行，继续删除旧代次 |
| 删除旧代次中途 | 按 EraseManifest 继续，禁止旧代次重新挂载 |
| 审计/缓存删除失败 | 擦除未完成；持续重试并如实报告 |
| 防复活 tombstone 丢失 | 严重故障；不得导入来源不明的旧文件 |

### 9.6 “安全擦除”的诚实边界

Flash 上反复覆写/unlink 不等于可靠的物理不可恢复。若产品承诺安全擦除，必须采用每隐私域独立数据密钥的加密存储，并将“销毁密钥 + 删除密文”作为擦除完成条件；否则只能报告“应用命名空间内副本已删除”，不能宣称取证级擦除。

**当前默认文案**只能是“应用命名空间内已知副本已删除，已阻止应用内旧副本复活”。只有先实现隐私域密钥销毁，并且用户显式选择相应擦除等级，UI/文档才可升级为取证级承诺。

---

## 10. 配额、保留压力与只读恢复

### 10.1 空间预算

每次 staging 前检查：

```text
required = stagedBytes + journalReserve + snapshotReserve
         + recoveryScratchReserve + manifestReserve
available = freeBytes - protectedReserve
```

- `protectedReserve` 至少容纳一次坏尾隔离、一次最小恢复和擦除 tombstone。
- 先执行已经由已提交清单授权的 retired 删除，再重试原事务。
- 不因空间压力把强证据改为 omitted；策略降级本身需要用户/策略授权和事务提交。

### 10.2 进入只读的条件

- 强引用悬空或 blob 丢失；
- 当前清单/快照/链锚点损坏且无法从保留事实重建；
- CommitUnknown/坏尾未裁决；
- 审计完整性要求保留但空间不足以继续；
- 擦除状态无法裁决；
- 连续 GC/截断失败且剩余空间低于保护 reserve。

默认保留的 branch、用户 pin、最近 1 个可回退 checkpoint 和分支分叉点不得因超预算被静默删除；只能提示用户选择保留范围或进入只读。

只读模式仍允许导出、删除整个会话、查看恢复报告；禁止新模型采样、工具副作用、压缩安装、GC 删除和“跳过错误继续写”。

### 10.3 配额反例

为了写入新消息而删除最后一个可恢复快照，随后新事务失败，会把“空间不足”升级成“历史不可恢复”。因此**恢复根优先于新写入**。

---

## 11. 移动端扫描与写入成本上界

以下是正确性协议的调度预算，不是允许超时后继续删：

| 操作 | 上界/策略 |
|---|---|
| 普通 append | O(本事务 refs)；禁止全库扫描、禁止遍历 blob 正文 |
| 增量闭包 | O(清单后事务数 + 变化 refs)；只读记录元数据 |
| 单次 GC 计划 | 最多处理一个 sequencer 屏障内的 `H`；工作量超预算则中止，不删 |
| 增量扫描触发点 | 未压缩事实日志达到 8 MiB 或达到实现设定记录数时，优先做快照/清单，不无限累计 delta |
| 清单表示 | 按 kind/id 排序分页 + 哈希树；禁止把全部引用拼成一个巨型 JSON 常驻内存 |
| 内容校验 | 写入时全量 hash；恢复默认校验身份/hash 元数据，周期性后台 scrub 才读正文 |
| 文件句柄 | 复用现有有界句柄策略；GC 不得长期占满前台写入所需句柄 |
| 后台维护 | 可分片、可取消；取消只留下未提交计划或已授权待删集，不留下半授权状态 |
| 删除吞吐 | 每批记录进度；崩溃后按清单续删，不重复计算根 |

若增量日志已超过可扫描预算，先在屏障上生成快照和完整清单；不能因为“扫不完”就截断或漏扫。

---

## 12. 与工具原子屏障的关系

### 12.1 相容部分

“同一 assistant 工具批次的所有结果落定前，不开始下一次常规采样”可以作为逻辑屏障：

- `safeCut` 不切开批次；
- 批次内 call/result 作为一个原子因果区间；
- 用户插话可以先 accepted，但不物化到工具对中间；
- 压缩只覆盖批次完成且投递证明闭合的前缀。

### 12.2 冲突部分

若“原子屏障”要求所有工具结果必须放进同一个持久化事务，或全部完成前任何结果都不提交，则不采纳：

- 已执行工具可能有不可逆外部副作用；
- 延迟持久化会扩大崩溃后的重放不确定窗口；
- 大工具输出会让事务和移动端内存膨胀。

正确协议是：**每个工具结果独立尽快提交事实；采样屏障只等待批次全部 terminal。** terminal 包括 success/error/timeout/cancelled/aborted。崩溃恢复对未完成 call 生成稳定 ID 的 aborted result，然后再开放采样。

持久根必须保留整个未闭合批次的 calls、已完成 results、mailbox accepted 输入和相关 blob；只有批次闭合且后续 replacement/快照稳定后，才能按普通根规则退役。

---

## 13. 不变量

1. **INV-PR-1 认证唯一**：对象是否属于事实状态，只能由已提交事务和合法恢复代次裁决。
2. **INV-PR-2 闭包保留**：任何被当前根强可达的对象，不得被普通 GC 删除。
3. **INV-PR-3 清单先于删除**：没有精确覆盖待删对象的已提交清单，不得 unlink。
4. **INV-PR-4 后继安全**：清单提交后的新引用必须指向清单闭包内对象或新登记对象。
5. **INV-PR-5 截断有根**：段截断必须有已提交快照、完整语义闭包和连续链锚点。
6. **INV-PR-6 审计非权威**：审计/UI/检索投影不得成为事实、证据或删除授权。
7. **INV-PR-7 缺引用即故障**：强引用缺失不得解释为正常省略。
8. **INV-PR-8 证据状态先裁决**：availability 降级先于物理删除；missing 不得伪装成 omitted。
9. **INV-PR-9 擦除无派生残留**：隐私擦除必须覆盖所有代次和派生副本，并防旧副本复活。
10. **INV-PR-10 空间不牺牲可恢复性**：配额压力不得删除最后恢复根。
11. **INV-PR-11 工具事实先于采样屏障**：工具结果持久化不等待批次全部完成。
12. **INV-PR-12 扫描不完不删除**：维护预算耗尽只能中止 GC，不能放宽证明。

---

## 14. 故障注入矩阵

| # | 断点/攻击 | 必须结果 |
|---|---|---|
| 1 | blob rename 后、日志提交前崩溃 | blob 不可见；无活跃 intent/CommitUnknown 后方可 GC |
| 2 | 日志 CommitMarker 已提交、blob 缺失 | 只读恢复；相关 claim 不得 verified |
| 3 | 清单数据完整、无 CommitMarker | 不得按其 retired 列表删除 |
| 4 | 清单已提交、尚未删除任何对象 | 闭包完整；恢复后可安全执行退役 |
| 5 | 清单提交后、部分 blob unlink 后崩溃 | 按同一清单续删；不得重新挂载已删对象 |
| 6 | 清单提交后新事务引用旧对象 | 新对象必在闭包；若不在则停止 GC 并重建索引 |
| 7 | 旧 checkpoint 独有 blob 被当前 replacement 遗漏 | 该 checkpoint 仍是根时必须保留；否则不得宣称可回退 |
| 8 | 快照 appliedSeq 正确但 evidence 闭包缺失 | 禁止截断；快照不可作为根迁移依据 |
| 9 | 快照 stateHash 自洽但 appliedChainHash 错误 | 拒绝作为回放起点 |
| 10 | 审计文件未 fsync 却推进 appliedAuditSeq | 禁止；水位必须绑定持久投影回执 |
| 11 | 审计投影长期落后、空间耗尽 | 停止截断并进入存储压力/只读；不得静默丢审计 |
| 12 | accepted-but-unmaterialized 输入所在段被截断 | 必须失败；InputAccepted 内容是强根 |
| 13 | rollback 后旧 checkpoint 引用已移除事实 | 按 branch/rollback 根策略保留或先显式退役，禁止复活 |
| 14 | 可选跨会话去重：共享 blob 只剩一个根，另一会话删除 | 仍有根则保留；全局清单原子裁决；默认仅同会话去重 |
| 15 | 坏尾存在时执行 GC/append | 必须先隔离并裁决，禁止跳过坏帧 |
| 16 | CommitUnknown 存在时执行 GC | 禁止；先裁决提交事实 |
| 17 | `available -> omitted` 尚未提交就删除正文 | 协议违反；必须先降级 claims/support |
| 18 | 删除后才发现 evidence 缺失 | 标记 missing + 持久故障，不得补写 omitted 掩盖 |
| 19 | 隐私擦除 prepared 后崩溃 | 继续擦除，不开放普通写 |
| 20 | 新净化代次已提交、指针未切换 | 验证后切换；旧代次不得重新成为活跃 |
| 21 | 指针切换后、旧代次删除前崩溃 | 新代次启动，继续删除旧代次 |
| 22 | 擦除遗漏审计 JSONL/UI 缓存/search 索引 | 擦除不得报告完成；恢复后继续清理 |
| 23 | 旧 `.tmp/.bak` 在擦除后被导入 | 防复活 tombstone 必须阻止 |
| 24 | 空间不足且只剩恢复根可删 | 拒绝删除，进入只读/存储压力 |
| 25 | 工具批次部分结果已提交、进程崩溃 | 保留已完成副作用事实；补稳定 aborted result 后再采样 |
| 26 | 工具批次未全部完成就 safeCut | 拒绝；逻辑采样屏障未闭合 |
| 27 | ref delta 损坏但引用计数看似正常 | 停止 GC，按清单+日志重建；计数不作权威 |
| 28 | 未知 schema/record type 出现在待扫描日志 | 停止 GC/截断，禁止忽略未知引用 |
| 29 | 当前清单损坏、旧清单仍完整 | 不得用旧清单授权新删除；进入恢复裁决 |
| 30 | 删除目录项后目录 fsync 失败 | 保持清单未应用状态，恢复后按实际存在性幂等续做 |

---

## 15. 对 design/12 的精确修订建议

1. §7.2 从“共享统一根集合”升级为：**认证根 + 语义根 + 运行根，强引用传递闭包；审计/UI 永不作事实根。**
2. §7.2 的“先持久化保留清单”升级为：**清单是 H 的直接后继事务，精确绑定 baseSeq/baseChainHash/closureHash/retiredObjects，CommitMarker 后才授权删除。**
3. §7.3 快照除 `appliedSeq/appliedChainHash/stateHash` 外，只保存 `retentionManifestId/closureRootHash`，复用分页 Merkle closure，不内联全量引用。
4. §7.4 恢复目标仍是全部已提交事务；若发生隐私代次切换，则目标是当前合法代次中的全部已提交事务。
5. §5.4 的 evidence availability 状态必须由事务产生；missing 触发只读恢复，不得与 omitted 混用。
6. §7.2 增加会话内 blob 闭包、配额只读语义、扫描预算耗尽即中止；跨会话去重默认关闭，可选开启时才需要全局租约。
7. §3/§4 明确工具批次是逻辑采样屏障，不是持久化事务屏障。
8. §7.5 rollback 的 tombstone/branch lineage 必须进入根闭包，直到旧 checkpoint 无法复活。
9. 隐私擦除从“删除旧段与 blob”升级为“净化新代次 + 原子切换 + 全派生副本清理 + 防复活 tombstone”；默认只承诺应用命名空间内副本已删除。

## 16. 主线裁决：默认策略与用户确认边界

以下裁决已由主线接受，后续统一架构文档应直接采用。编号冲突由主线统一处理，本文不自行改名。

### 16.1 建议默认，不需要每次询问用户

| 议题 | 默认策略 |
|---|---|
| 审计完整性 | `strong`：未持久投影事实是强根；长期审计故障阻塞截断，必要时只读 |
| 可回退 checkpoint | 每个活跃分支保留最近 1 个满足连续性证明的可回退 checkpoint |
| Branch | 默认保留到用户删除；超预算只提示或只读，不静默删除 |
| 语义闭包 | 复用 RetentionManifest 分页 Merkle closure；快照只存 `manifestId/closureRootHash` |
| Blob 去重 | 默认仅同会话物理去重；引用 hash 始终用于完整性校验 |
| 安全擦除文案 | 只承诺应用命名空间内已知副本删除和应用内防复活 |
| 工具批次 | 逻辑采样屏障；结果逐项持久化，崩溃按工具副作用类别裁决 |
| 配额与扫描 | 空间或扫描预算不足时停止 GC/截断，保留恢复根并进入只读/提示 |

这些是工程默认，不等于可以绕过用户知情。涉及数据保留能力、审计完整性和存储占用的变化，应在状态页或设置中如实展示。

### 16.2 必须用户显式选择/确认

1. 将审计从 `strong` 降为 `best_effort`。必须 UI 明示可能出现永久审计缺口，并持久化缺口区间；不得默认开启。
2. 开启跨会话物理 blob 去重。必须先说明跨会话保留联动和隐私影响，并接受全局租约协议；默认关闭。
3. 承诺取证级安全擦除。必须先实现每隐私域密钥销毁，且由用户选择相应擦除等级；未实现前不得出现该文案。
4. 扩大隐私擦除范围。单条/分支/会话/工作区/跨会话共享内容范围不清时，先问用户，不自行扩大。
5. 删除用户 pin、默认 branch、最近可回退 checkpoint 或分支分叉点。超预算时只能请求选择或只读，不能静默删除。
6. 以存储压力为由把 `available` 证据降为 `omitted`。这属于保留能力和审计能力降级，必须有显式策略授权；默认保留并阻塞写入。

### 16.3 不再作为开放架构问题

- RetentionManifest 是普通 GC 的唯一删除授权。
- 审计 JSONL、UI/search 投影、引用计数表永不作事实根。
- 快照通过 closure root 复用 RetentionManifest，不另造一套全量闭包格式。
- 工具批次不是持久化事务屏障。
- 未经用户确认，不启用跨会话去重、弱审计或取证级擦除文案。

**最终判定：只有把“根闭包 + 清单提交屏障 + 截断根迁移 + availability 状态机 + 隐私代次切换”作为一个协议实现，持久根才算闭合。只增加 GC roots 枚举或只在删除前写一份普通 JSON 清单，仍会在崩溃、回滚、证据和隐私交错下丢事实或留明文。**

# 17. ArkTS 可兼容的 Journal 帧格式与提交协议

时间：2026-12-30 UTC
状态：设计冻结候选；只读调研/设计产物，不授权实现、不修改仓库、不构建、不提交。
对象：收敛 `design/03`、`design/01`、`design/12`、`design/11`、`research/11` 中关于日志帧、提交点、段、快照、恢复与持久根的条款。
优先级：本文与 `design/12` 冲突时，以本文更具体条款为候选修订；主线审查后必须回写 `design/12`，不得由实现者自行选择旧条款。

## 0. 结论先行

本协议采用“每会话单写者、分段只追加、事务帧连续、独立 CommitMarker 认证、哈希链跨段延续、坏尾停止扫描、物理封存后才继续追加”。

必须同时冻结以下 12 条，缺一不可实现：

1. **唯一提交条件**是完整 CommitMarker 帧通过结构、CRC、链、txnId、recordSeqs、payloadHash、chainAnchor 全部校验。数据帧永不自提交；删除 `design/03 §5.2` 的单帧自提交。
2. CommitMarker 是普通帧：占独立 `seq`，参与自身及后继 `chainHash`；它不是文件尾注，也不是可跳过的索引。
3. `seq` 从 1 开始，每个数据帧和 CommitMarker 都加一；会话内跨段连续。已提交事务在顺序上必为提交序列的前缀。
4. 数据帧与 CommitMarker 必须同段；事务放不下当前段剩余空间时，整事务滚动到新段，禁止跨段事务。
5. 扫描遇到第一个坏帧、坏 CommitMarker 或 seq/chain 不连续即停止；后续字节只隔离，禁止跳过坏帧寻找后面的提交帧。
6. 短写、部分写后异常、fsync/close/目录同步错误、锁丢失都可能留下“已提交但未确认”的事务；一律进入 `CommitUnknown`，只靠日志裁决，禁止复用 txnId 重试或直接回滚 live。
7. 恢复后的第一次 append 前，必须把已提交末尾之后的尾部截断或改名隔离，并持久化隔离/保留清单；不能在旧字节后直接续写。
8. 段头绑定 `journalId/segmentId/baseSeq/baseAnchor/writerEpoch`；跨段锚点是上一段最后一个有效帧的 `chainHash`（正常滚动时等于已提交链头）。
9. 快照必须绑定 `{journalId, appliedSeq, appliedChainHash, stateHash}`；`appliedSeq` 必须是 CommitMarker 的 seq，`appliedChainHash` 必须命中保留的链锚点集合。
10. 快照、段截断、blob GC、mailbox、checkpoint、WorkingState/evidence、审计投影、隐私擦除共享保留根；先持久化并认证新保留清单，再删除任何对象。
11. 每会话只有一个 `JournalSequencer` 分配事务顺序、seq、txn 起始链锚点与帧字节；I/O effect 只写已封好的字节，不得分配序号或补事务语义。
12. Node harness 与 ArkTS 必须消费同一份 `17-journal-vectors.json`；canonical JSON、CRC32、SHA-256、短写、跨段、旧字节、坏帧、半提交任一不一致，都不得进入真实文件 IO 接线。

本文不承诺跨进程 exactly-once，不把 CRC/哈希链当安全认证，不把“文件 write 返回成功”当持久化成功。

## 1. 适用范围、威胁模型与非目标

### 1.1 要证明的性质

- **P1 提交原子性**：任意写入阶段中断后，一个事务要么全部记录生效，要么全部不生效。
- **P2 唯一裁决**：同一组持久字节、同一协议版本，Node 与 ArkTS 恢复得到同一 `stateHash/appliedSeq/appliedChainHash`。
- **P3 前缀提交**：已提交事务序列是 sequencer 分配顺序的连续前缀；不存在后事务已提交而前事务未提交。
- **P4 坏尾隔离**：坏帧之后的完整事务也不被提升；已提交事实不被坏尾污染。
- **P5 引用闭合**：任何已提交或待恢复事实引用的段、blob、mailbox、证据、链锚点，在 GC/截断/擦除后仍可解析，或该事实被显式裁决失效。
- **P6 恢复幂等**：同一磁盘状态重复恢复，语义事实和 `stateHash` 相同；恢复动作本身不伪造业务事实。

### 1.2 故障模型

必须覆盖：短写、write 后异常、fsync 前后断电/进程终止、close 错误、目录项未持久化、rename 新旧不确定、文件/目录 fsync 不可用、旧扇区残留完整帧、段尾恰好放不下事务、恢复中再次崩溃、锁丢失/旧 writer 晚到、快照与日志并发、blob 丢失、审计投影半行。

不假设存储介质会主动报错；坏数据可能“看起来完整”。不假设系统时间单调；`tsMillis` 只用于审计，不参与顺序和提交判定。不假设 CRC 能抵抗恶意构造；它是损坏检测，不是安全边界。

### 1.3 非目标

- 不做跨进程 exactly-once 投递；投递仍是 at-least-once，`DeliveryUnknown` 由上层保守处理。
- 不要求无限保留全部历史；隐私擦除后允许只保留擦除证明和锚点。
- 不把审计 JSONL 当权威事实；审计投影可落后、可重建。
- 当前阶段不选择 ArkTS 加密/压缩封装；帧 payload 的压缩必须作为独立版本能力，不能在 v2 隐式启用。

## 2. 身份、文件与代次

### 2.1 目录布局

```
ctx/<convId>/
  journal.json                  # journalId、当前 epoch、活跃段等可重建提示
  journal-000001.log           # segmentId = 1
  journal-000002.log
  snapshots/
    snapshot-<appliedSeq>-<digest>.json
  retention/
    retention-<generation>.json
    erase-<eraseId>.json
  blobs/<sha256前2位>/<sha256>
  quarantine/
    <segmentId>-<offset>-<reason>.bin
  audit.jsonl                   # 派生投影，非权威
```

`convId` 是路径参数，不是帧内自描述授权。打开时必须验证 journal 内 `convId` 与目录一致；不一致则拒绝写入。

### 2.2 `journal.json`

canonical JSON，原子替换（临时文件 -> fsync -> rename -> 目录 fsync，若支持）：

```json
{
  "schemaVersion": 1,
  "format": "gctx-journal",
  "journalId": "32位小写hex，创建时随机128bit",
  "convId": "字符串",
  "createdAt": 0,
  "segmentMaxBytes": 8388608,
  "activeSegmentId": 1,
  "writerEpoch": 1,
  "cleanClose": false,
  "lastCommittedSeq": 0,
  "lastCommittedChainHash": "创世锚点hex",
  "durability": { "fileFsync": true, "dirFsync": false, "renameAtomic": true, "crossProcessLock": false }
}
```

- `lastCommitted*` 是启动提示，不是提交权威；与日志扫描冲突时，日志中的已提交前缀胜出，但 `journalId/writerEpoch/activeSegmentId` 的冲突必须进入只读恢复，禁止静默改写。
- `journal.json` 丢失可从段头重建同一 `journalId`；没有任何段时才允许新建 journal。
- `cleanClose` 只影响启动快路径，不影响正确性。异常启动必须扫描活跃段尾部。

### 2.3 创世锚点

```
journalGenesis = SHA256(
  UTF8("Guncat.ContextJournal.Genesis.v2") ||
  u32be(convIdBytes.length) || convIdBytes ||
  journalIdBytes(16)
)
```

- `journalGenesis` 是 seq=1 之前的 `prevChainHash`。
- 禁止使用全零锚点作为生产创世锚点；全零只允许出现在测试向量或显式 `null` 字段中。
- 同一 `journalId` 不得跨 convId 复用。

## 3. 段头格式（Segment Header v1）

每段固定 256 字节，创建时一次性写入并 fsync；之后只追加帧。段头不计入帧 seq，但通过 `baseSeq/baseAnchor` 绑定链。

```
offset size field
0      4    magic = "GSEG" (47 53 45 47)
4      2    segmentFormat = 1 (u16 LE)
6      2    headerBytes = 256 (u16 LE)
8      8    segmentId (u64 LE, 从 1 递增)
16     8    baseSeq (u64 LE, 本段第一个帧应使用的 seq)
24     16   journalId
40     32   baseAnchor (本段第一个帧之前的 prevChainHash)
72     8    writerEpoch (u64 LE, 从 1 递增)
80     8    createdAtMillis (u64 LE, 仅审计)
88     4    convIdBytes (u32 LE, 1..128)
92     C    convIdBytes (UTF-8)
92+C   pad  零填充至 252
252    4    headerCrc32 = CRC32(bytes[0..251])
```

约束：

- `segmentId=1` 时 `baseSeq=1`、`baseAnchor=journalGenesis`。
- 非空段之后的新段：`baseSeq = 上一段最后一个有效帧 seq + 1`；`baseAnchor = 上一段最后一个有效帧 chainHash`。正常滚动只发生在前一事务已提交之后，因此等于已提交链头。
- 空段（只有段头）不推进 seq/链；后续段必须沿用该空段的 `baseSeq/baseAnchor`，并允许复用/截断该空段而不是制造歧义。
- 段内所有帧隐式继承段头的 `journalId/segmentId/writerEpoch`；帧头不重复存储。
- 段头 CRC 失败、journalId 不符、convId 不符、baseSeq/baseAnchor 不符、epoch 倒退：该段及其后段不得参与提交扫描。

## 4. 帧格式 v2

### 4.1 字节布局

```
offset  size  field
0       4     magic = 0x47435458 ("GCTX")
4       2     frameVersion = 2 (u16 LE)
6       2     headerBytes = 64 (u16 LE)
8       8     seq (u64 LE)
16      8     payloadBytes (u64 LE)
24      8     tsMillis (u64 LE, 仅审计)
32      4     headerCrc32 (u32 LE, 覆盖 bytes[0..31])
36      4     payloadCrc32 (u32 LE, 覆盖 payload 全部字节)
40      16    txnId
56      4     txnIndex (u32 LE)
60      1     txnLast (u8, 数据帧=0, CommitMarker=1)
61      1     recordType (u8, 数据=1..254, CommitMarker=255)
62      2     flags (u16 LE, v2 必须为 0)
64      N     payload (GCJ-1 canonical JSON 的 UTF-8 字节)
64+N    32    chainHash
```

- `headerCrc32` 不覆盖自身及之后字段；`payloadCrc32` 不覆盖帧头或 chainHash。
- `chainHash` 不写入 CRC 字段，不参与自身计算。
- `payloadBytes=0` 时 payloadCrc32 固定为 `0x00000000`；业务 schema 可进一步禁止空 payload。
- 所有多字节整数小端；`u64` 字段值必须 `<= 2^53-1`，否则 writer 拒绝、reader 判坏帧。该上限是 ArkTS `number` 精确整数边界，不是“建议”。

### 4.2 哈希链

```
chainHash = SHA256(
  prevChainHash(32 bytes) ||
  header(64 bytes, 含 magic..flags) ||
  payload(N bytes)
)
```

- `prevChainHash`：段内为物理上一帧的 chainHash；本段第一帧为段头 `baseAnchor`。
- 覆盖完整 64 字节头，明确包含 `headerCrc32/payloadCrc32/txnId/txnIndex/txnLast/recordType/flags`；不包含帧尾 chainHash。
- 物理上一帧可以是未提交数据帧；提交语义仍只由 CommitMarker 产生。
- 哈希链证明“字节序列连续”，不证明业务授权；业务合法性由记录 schema、状态机和保留根校验。

### 4.3 CRC32 变体

冻结为 **CRC-32/ISO-HDLC**（常见 zlib `crc32`）：

- polynomial reflected `0xEDB88320`，init `0xFFFFFFFF`，refin/refout=true，xorout `0xFFFFFFFF`。
- 检查向量：`CRC32("123456789") = 0xCBF43926`。
- 禁止改用 CRC-32C；二者检查值不同（`CRC32C("123456789") = 0xE3069283`）。

### 4.4 txnId

- 128 bit 随机值，canonical hex 为 32 个小写字符。
- 只要求全局唯一，不承担顺序；禁止由 seq 派生，禁止在 `CommitUnknown` 后复用。
- 业务幂等使用独立 `clientMutationId/clientMessageId/responseId`，不能依赖 txnId 重试去重。

## 5. Canonical JSON（GCJ-1）

不直接采用完整 RFC 8785，原因是 ArkTS 侧浮点格式化和非法 UTF-16 处理难以保证一致。v2 采用受限 canonical JSON：

### 5.1 词法规则

- 顶层必须是对象；无空白、无尾逗号、无注释。
- 对象键只允许 ASCII `[A-Za-z0-9_.-]`，按 UTF-8 字节字典序升序；重复键拒绝。
- 字符串必须可编码为合法 UTF-8；孤立 surrogate 拒绝。用户原文不做 NFC/NFKC、不做 trim、不改换行。
- 字符串只转义 `"`、`\` 和 U+0000..U+001F；统一写成 `\u00xx`（小写十六进制），不使用 `\b\t\n\f\r` 短形式，不转义 `/`，不转义非 ASCII。
- 数组保序；布尔只允许 `true/false`；`null` 只允许 schema 明确可空字段。

### 5.2 数字规则

- JSON 中只允许 `0..2^53-1` 的整数；禁止负数、浮点、指数、`-0`、前导零。
- `seq/payloadBytes/tsMillis/txnIndex` 等二进制字段按定长 LE 编解码；JSON 中若出现对应语义值，统一用十进制字符串。
- **冻结选择**：CommitMarker 的 `recordSeqs` 使用 JSON 整数数组，但每个元素必须 `<= 2^53-1`；所有可能超过安全整数的字段（如未来游标、外部 offset）使用十进制字符串。
- 哈希、txnId、journalId 一律小写 hex；blob 引用一律 `{ "sha256": "<64hex>", "bytes": <safe int>, "mime": "..." }`。

### 5.3 Schema 与版本

- 每种 `recordType` 有独立 schema，定义必填字段、类型、枚举、最大长度、是否允许未知字段。
- v2 默认拒绝未知字段；新增字段必须提升 `frameVersion` 或定义显式扩展记录，不允许 reader 忽略后仍计算同一 payloadHash。
- 存储的 payload 字节就是 hash/CRC 的输入；reader 校验后如需重序列化，必须逐字节相等，否则判坏帧。

## 6. 事务与 CommitMarker

### 6.1 数据帧结构规则

一个事务有 `n >= 1` 条数据记录：

- `txnId` 全部相同；`txnIndex = 0..n-1` 连续；`txnLast=0`；`recordType ∈ 1..254`。
- 数据帧 seq 连续，且物理上连续，中间不得插入其他事务帧。
- 单条业务事实也必须编码为“一条数据帧 + 一条 CommitMarker”。

### 6.2 CommitMarker 帧

- `recordType=255`，`txnLast=1`，`txnIndex=n`，`txnId` 与数据帧相同。
- payload 是 GCJ-1 对象，字段严格为：

```json
{
  "chainAnchor": "事务第一条数据帧之前的已提交链头，64hex",
  "payloadHash": "64hex",
  "recordSeqs": [1, 2],
  "txnId": "32hex"
}
```

`payloadHash` 不是简单拼接 payload，避免长度歧义：

```
payloadHash = SHA256(
  u32be(n) ||
  repeat n times (
    u64le(seq) || u8(recordType) || u64le(payloadBytes) || payloadBytes
  )
)
```

校验时必须重算并同时满足：

1. `recordSeqs` 精确等于本事务数据帧 seq 列表，长度 `n`，无洞、无重复、无额外 seq。
2. `payloadHash` 精确匹配上述帧类型、长度和 payload 字节。
3. `chainAnchor` 等于本事务开始前的已提交链头；正常顺序下也等于第一条数据帧的 `prevChainHash`。
4. CommitMarker 自身的 `prevChainHash` 等于最后一条数据帧的 `chainHash`。
5. CommitMarker 的 `txnId/txnIndex/txnLast/recordType` 符合上述固定值。

任一条件失败：该 CommitMarker 是坏帧，扫描停止；其“认领”的数据帧全部不生效。

### 6.3 提交点

事务的逻辑提交点不是“数据写完”，也不是“fsync 返回”，而是：**完整 CommitMarker 字节成为持久日志中已提交前缀的一部分**。实现只能通过恢复扫描确认这一点；在线路径用成功 fsync 作为提交回执的保守证据。

- `write` 成功只表示字节交给系统；`fsync` 成功才允许发 `Committed` 回执。
- `fsync` 成功但进程随后崩溃，事务仍按日志恢复；回执丢失不影响事实。
- `fsync` 返回错误，禁止解释为“未提交”；进入 `CommitUnknown`。

### 6.4 为什么删除单帧自提交

若允许 `txnIndex=0, txnLast=1` 数据帧自提交，则“完整数据帧”和“完整 CommitMarker”会成为两个提交判据；同一坏尾可能被两个恢复实现判成不同事实集。显式 CommitMarker 才能同时绑定记录集合、payload 和链锚点，并让业务数据帧保持纯粹。

## 7. JournalSequencer 与线性化点

### 7.1 所有权

每会话一个同步、无 await 的 `JournalSequencer`，是唯一可分配以下字段的组件：

- `txnOrder`（单调事务顺序）
- `txnId`
- 每帧 `seq`
- `chainAnchor` 与各帧 `chainHash`
- 目标 `segmentId`、段滚动决策
- 事务帧字节与提交回执内容

I/O effect 只接收不可变 `SealedTxn {txnId, txnOrder, segmentId, firstSeq, lastSeq, framesBytes, commitMarkerChainHash}`，不得修改任何字节或补序号。

### 7.2 同步线性化步骤

```
seal(command, records):
  assert writerState == Healthy
  assert no CommitUnknown
  assert records satisfy schema and tool-batch/mailbox ordering
  bytes = canonicalEncode(records)
  assert bytes.length <= MAX_TXN_BYTES
  if activeSegment remaining < bytes.length + COMMIT_MARKER_BYTES:
      rollSegment()          # 新段头先持久；仍在同一同步步骤决定
  assign txnId/txnOrder/seq/chainAnchor
  frames = buildDataFrames + buildCommitMarker
  appendQueue.push(SealedTxn)
  return {txnId, firstSeq, lastSeq}   # 只是预留，不是提交回执
```

- 线性化点是 sequencer 将 `SealedTxn` 放入唯一 append 队列的时刻；此后事务顺序不可变。
- 队列满时同步返回背压，禁止丢帧、禁止让调用方自行写日志。
- 压缩候选的 CAS 校验、事务帧构造、入队必须在同一同步 reducer 段完成，中间不能插入其他命令。

### 7.3 写者状态

```
Healthy -> Appending -> Syncing -> Healthy
    |          |           |
    |          +-----------+--> CommitUnknown -> Recovering -> Healthy
    +--> ReadOnly(原因)
```

- `CommitUnknown` 期间停止分配新 seq、停止投影发请求、停止 GC/截断；只允许恢复。
- `ReadOnly` 可浏览已提交投影，但禁止 append、快照替换、GC 和隐私擦除。

## 8. Append、group commit 与背压

### 8.1 单事务两阶段写

普通路径（大事务或需要降低尾部不确定性的事务）：

```
append(txn):
  writeAll(dataFrames)
  fsync(file)                 # 数据屏障，可选
  writeAll(commitMarkerFrame)
  fsync(file)                 # 提交屏障，必须
  return CommitReceipt
```

数据 fsync 不是原子性必需，只用于减少“提交帧已持久而数据未持久”的恢复不确定性；无论是否执行，提交判据不变。

### 8.2 Group commit

多个已封口事务可以共享一次 write/fsync，但不能共享 CommitMarker：

```
batch = concat(txnA.frames, txnB.frames, txnC.frames)
writeAll(batch)
fsync(file)
ack A, B, C（各自独立 CommitReceipt）
```

规则：

- batch 仍按 `txnOrder` 连续；不得把 B 的数据帧插到 A 的 CommitMarker 前。
- 每个事务保留独立 `txnId/recordSeqs/payloadHash/chainAnchor`。
- **链锚点连续封口**：batch 中第 k 个事务的 `chainAnchor` 必须是第 k-1 个事务 CommitMarker 的 `chainHash`；即使共享一次 write/fsync，也必须按事务顺序连续构造链，禁止所有事务共用批次开始前的锚点。若 B 的锚点误用批次前锚点，B 的 CommitMarker 校验失败，整批不得确认。
- 一次 fsync 覆盖整个 batch 后，batch 中所有完整事务都可确认；若 write/fsync 结果不确定，batch 中**所有可能涉及的 txn** 都进入 `CommitUnknown`，不能只挑一个。
- 若短写停在 B 的数据帧，A 的 CommitMarker 完整则 A 已提交，B 未提交；若短写破坏 A 的 CommitMarker，则 A、B、C 均不得提交，即使 C 的字节完整。
- 回执包含 `txnId/txnOrder/firstSeq/commitSeq/lastSeq/chainHash/segmentId/durableLevel/fsyncMs`；UI 的线性化顺序必须按 `txnOrder/commitSeq`，不能按回执到达顺序。

### 8.3 短写与写异常

`writeAll` 必须循环处理短写。每次 write 返回后校验实际写入字节数：

- `n == len`：继续。
- `0 < n < len`：继续写剩余部分；这是正常短写，不立即判坏。
- `n <= 0` 或抛异常：写者进入 `Faulted`，停止后续写；若本事务已开始写字节，则进入 `CommitUnknown`。
- 禁止在异常后复用本事务尾部继续补写，禁止把剩余帧交给下一次 append。

任何写/同步错误后，活跃段都视为可能有洞或部分帧；恢复前不得再写。

### 8.4 上限与背压

| 常量 | 建议冻结值 | 语义 |
|---|---:|---|
| `MAX_RECORD_PAYLOAD_BYTES` | 256 KiB | 超出必须 blob 化，禁止巨型 JSON 帧 |
| `MAX_TXN_BYTES` | 1 MiB | 含数据帧、CommitMarker、帧头尾；构造期拒绝 |
| `MAX_TXN_RECORDS` | 256 | 超出拆成有业务屏障的多个事务 |
| `SEGMENT_MAX_BYTES` | 8 MiB | 含段头；达到前滚动 |
| `MAX_FRAMES_PER_SEGMENT` | 100,000 | 防 seq/帧数异常 |
| `MAX_PENDING_TXNS` | 64 | append 队列背压 |
| `MAX_PENDING_BYTES` | 8 MiB | append 队列背压 |
| `MAX_QUARANTINED_BYTES_PER_SEGMENT` | 16 MiB | 超出转只读，禁止无限隔离 |

事务在空段仍放不下：直接拒绝，不进入 `CommitUnknown`，因为尚未写字节。

## 9. 段滚动、封存与旧字节

### 9.1 滚动协议

```
roll(nextTxnBytes):
  if nextTxnBytes > SEGMENT_MAX_BYTES - 256: reject
  newSegmentId = active.segmentId + 1
  write segment header {baseSeq=nextSeq, baseAnchor=currentChainHead, writerEpoch}
  fsync(new file)
  fsync(directory) if supported
  atomically update journal.json activeSegmentId
  active = new segment
```

- 先持久新段头，再写事务帧。
- 若更新 `journal.json` 失败但新段头已写：进入恢复，不得继续写；恢复可按段头重建提示。
- 正常滚动只发生在前一事务提交之后，因此 `baseAnchor` 是已提交链头。

### 9.2 短写后的尾部作废

活跃段一旦发生不确定写错误，不允许“修好后接着写”。二选一：

1. **截断**：恢复确认 `committedOffset` 后，将文件截到该偏移，fsync 文件；再写隔离/恢复记录。
2. **滚动**：若不能截断或截断语义不可信，创建新段，`baseSeq=committedSeq+1`、`baseAnchor=committedChainHash`；旧段从活跃集合移除并标记隔离。

无论哪种，都必须先持久化保留/隔离清单，再允许新 append；否则旧尾可能在崩溃后重新成为候选。

### 9.3 旧完整帧与同 seq 冲突

- 新文件创建必须 `CREATE_NEW`；同名段存在且非空时禁止覆盖，取 `maxSegmentId+1`。
- 段内只接受从 `committedOffset` 开始、seq/chain 连续的字节；`committedOffset` 之后的完整旧帧也属于尾部，必须隔离。
- 同一 `txnId` 不同 payload、同一 seq 不同 payload、同一 CommitMarker 不同 recordSeqs：一律按“当前扫描位置的第一条链分叉”处理，停止扫描并隔离；禁止择优、合并或按 txnId 去重。
- 跨段出现相同 segmentId 或 baseSeq/baseAnchor 重叠：后段隔离，进入只读告警。

### 9.4 多 writer fencing

正确性基线是**单应用进程、单 Ability 实例、每会话单 writer**。跨进程/多实例不是默认能力。

- 获取写权：原子创建锁对象；若平台提供 OS 文件锁，必须使用。锁内容含 `ownerId/pid/writerEpoch/heartbeat`。
- 新 writer 必须先恢复旧尾、封存旧段，再将 `writerEpoch+1` 持久化到 `journal.json`，然后创建带新 epoch 的段。
- 任何写前/写后发现锁丢失、epoch 变化、活跃段被替换、文件大小非本 writer 预期：立即停止写入并进入 `CommitUnknown/ReadOnly`。
- 旧 writer 只能持有旧段 fd；handoff 后旧段已封存，其晚到字节位于隔离偏移之后，不得被扫描。
- **如果平台既没有 OS 文件锁，也不能证明原子创建/截断/rename 语义，则多进程写必须禁用**；只能单进程写，其他实例只读。不能用“心跳没过期”宣称严格 fencing。

## 10. 恢复算法

### 10.1 输入与输出

```
recover(convId) -> RecoveryReport {
  journalId, stateHash, appliedSeq, appliedChainHash,
  committedTxns, discardedCandidates[], quarantinedTails[],
  snapshotUsed?, readOnly, decisions[], durabilityLevel
}
```

恢复必须持恢复锁，且全程禁止并发 append/GC/快照。

### 10.2 扫描伪代码

```
recover(convId):
  meta = load journal.json (可缺失)
  segments = list journal-*.log, validate headers, sort by segmentId
  assert all segment headers journalId/convId consistent
  choose snapshot S (optional) only if:
      S.journalId matches && S.digest/stateHash valid
      && S.appliedChainHash in retainedChainAnchors
      && S.appliedSeq is a CommitMarker boundary
      && segment containing S.appliedSeq+1 can link to S.appliedChainHash
  if S valid: state = S.state; prev = S.appliedChainHash; expectedSeq = S.appliedSeq+1
  else:        state = genesis; prev = journalGenesis; expectedSeq = 1

  committedOffset = segmentStartOffset(expectedSeq)
  pending = null
  for segment in segments from expectedSeq's segment:
      verify segment baseSeq/baseAnchor against (expectedSeq, prev)
      offset = 256
      while offset < file.length:
          frame = tryDecode(segment, offset)
          if frame incomplete or bad magic/version/flags/length/headerCrc/payloadCrc:
              stopAll("bad-frame", segment, offset); break
          if frame.seq != expectedSeq: stopAll("seq-gap", segment, offset); break
          if frame.chainHash != SHA256(prev || frame.header || frame.payload):
              stopAll("bad-chain", segment, offset); break

          if frame.recordType == 255:
              if pending == null or frame.txnLast != 1 or frame.txnIndex != pending.n
                 or frame.txnId != pending.txnId or invalidCommitPayload:
                  stopAll("bad-commit", segment, offset); break
              verify pending.recordSeqs/payloadHash/chainAnchor
              if any mismatch: stopAll("bad-commit-binding", segment, offset); break
              applyTxn(state, pending)
              committedSeq = frame.seq
              committedChain = frame.chainHash
              committedOffset = offset + frame.totalBytes
              prev = frame.chainHash; expectedSeq++
              pending = null
          else:
              if frame.txnLast != 0 or frame.recordType == 0:
                  stopAll("bad-data-frame", segment, offset); break
              if pending == null:
                  if frame.txnIndex != 0: stopAll("bad-txn-index", segment, offset); break
                  pending = newTxn(frame.txnId, chainAnchorAtTxnStart)
              else if frame.txnId != pending.txnId or frame.txnIndex != pending.n:
                  stopAll("interleaved-txn", segment, offset); break
              pending.add(frame)
              prev = frame.chainHash; expectedSeq++
          offset += frame.totalBytes
      if stopAll: break
      if segment has no valid frame: expected segment anchor/seq stays; continue
      if pending != null: stopAll("cross-segment-txn", segment, offset); break

  persist quarantine/retention decision for bytes after committedOffset and all later segments
  stateHash = canonicalHash(state)
  write RecoveryPerformed (only after tail physically sealed)
  return report
```

说明：

- `chainAnchorAtTxnStart` 是本事务第一条数据帧之前的**已提交链头**，不是任意前帧；由于 sequencer 禁止交错，正常情况下二者相等。
- 扫描到 CommitMarker 后才 apply，保证未提交数据不污染状态。
- `stopAll` 后不得继续扫描后续段；后续段即使完整也只隔离。
- 若 `pending != null` 到段尾，判跨段事务，整事务作废；这不是合法编码。

### 10.3 物理损坏与逻辑未提交的区分

| 观察 | 分类 | 后续 |
|---|---|---|
| 长度不足、magic/version 错、CRC 错 | 物理坏尾/坏帧 | 若在已提交末尾之后，隔离后可继续；若覆盖已提交区间，只读 |
| 帧完整但 seq/chain 不连续 | 坏链或旧字节 | 停止，隔离；若声称在已提交前缀内，只读 |
| 数据帧完整、无 CommitMarker | 逻辑未提交候选 | 作废并隔离，不 apply |
| CommitMarker 完整但绑定字段不符 | 协议违规/坏提交 | 作废，停止，告警；禁止按数据帧猜提交 |
| 数据帧 + CommitMarker 全合法 | 已提交 | 即使没有 ack 也 apply |
| 后续段完整但前序段坏尾 | 不可达候选 | 全部隔离，禁止提升 |

### 10.4 恢复后封尾

- 已提交末尾之后的字节是候选/坏尾；必须截断或改名隔离，并持久化隔离清单。
- 隔离清单至少含 `segmentId/fromOffset/toOffset/reason/sha256/quarantinedAt/recoveryTxnId`。
- 只有封尾完成，`JournalSequencer` 才能从 `committedSeq+1` 重新分配；`txnOrder` 从已提交事务数继续。

### 10.5 幂等

- 同一磁盘状态重复恢复，`stateHash/appliedSeq/appliedChainHash` 相同。
- 恢复事件可以重复，但必须带相同 `recoveryInputHash`（段清单 + committedOffset + 裁决），不得产生不同业务事实。
- 恢复不推进 `sampledThrough`，不自动重发 `DeliveryUnknown`。

## 11. CommitUnknown 状态机

### 11.1 触发条件

任一条件成立即进入：

- 已开始写事务后 write/fsync/close 异常或短写无法继续；
- fsync 成功与否未知、进程在回执前崩溃恢复；
- 锁丢失、epoch 改变、活跃段被替换；
- 快照/保留清单提交结果不确定且影响后续写安全。

### 11.2 状态

```
Healthy
  -> CommitInFlight(txnId, firstSeq, commitSeq)
  -> CommitUnknown(txnId, reason, observedAt)     # 同步，停止新写入
  -> Recovering(recoveryInputHash)
       -> Committed(receipt)     # 合法 CommitMarker 存在
       -> Aborted(reason)        # 无合法 CommitMarker 且尾部已封存
       -> ReadOnly(reason)      # 无法安全裁决
```

约束：

- `CommitUnknown` 只能由 `recover` 离开；定时器、UI 取消、网络重试都不能裁决。
- 不回滚已安装的 live 状态；在线路径本来就只在回执后 apply，若发现 live 超前于日志，进入只读并记录 mismatch。
- 不复用原 txnId 重试，不覆盖旧字节。业务层若在 `Aborted` 后仍需执行，必须重新走命令校验，使用新 txnId 和原业务幂等键。
- UI 在裁决前显示“提交状态待恢复”，不得显示成功或失败；可继续只读浏览。

### 11.3 裁决表

| 扫描结果 | 裁决 | live/后续 |
|---|---|---|
| 合法 CommitMarker 存在 | Committed | 补 apply、补回执事件，再开放写入 |
| 无 CommitMarker，数据帧完整 | Aborted | 丢弃候选，live 保持已提交状态 |
| CommitMarker 存在但绑定不符 | Aborted + 协议告警 | 隔离；若影响已提交前缀则 ReadOnly |
| 坏帧位于该事务之前 | ReadOnly | 不能越过坏帧裁决本事务 |
| IO/锁错误无法扫描 | CommitUnknown 保持 | 只读或等待下次恢复 |

### 11.4 与持久根的关系

- `CommitUnknown` 事务引用的数据帧、blob、mailbox、工具结果都是运行根；裁决前禁止 GC。
- 裁决为 `Aborted` 后，先提交保留清单更新，再释放这些根。

## 12. 工具批屏障（Tool Batch Barrier）

一次模型响应中的全部 tool call 必须先持久化；任何工具结果都不得先于调用事实落盘；同一批次的真实历史顺序固定为 assistant -> calls[] -> results[]；批封存前不得开始下一次常规采样。工具可以并发执行，但执行回执与模型历史分域，且**完成结果必须各自尽快提交，不能等整批到齐才持久化**。

### 12.1 记录

- assistant 响应事务内写 `HistoryAppended(assistant)`，payload 含 `toolBatch: {batchId, callIds[], callCount}`。`callIds` 顺序就是模型给出的工具调用顺序。
- 每个 call 开始执行前写 `ToolExecutionIntent`，含 `idempotency: read_only|idempotent_write|non_idempotent|unknown_side_effect` 和 `inputHash`。
- 工具完成回执 `ToolExecutionCompleted` 可按完成顺序持久化，含 `batchId/callId/hostOutcome/resultRef/resultHash`；它引用同一结果 blob，不复制正文。
- 模型真实历史中的 `ToolResultAppended` 必须按 `callIds` 顺序写入，但位于全部 call 之后，含 `{batchId, callIndex, callId, resultBlobRef, interrupted}`。
- 全部结果持久化后，独立事务写 `ToolBatchSealed {batchId, callIds[], resultSeqs[], abortedCount, recovered}`。

### 12.2 Sequencer 规则

1. `callIds` 所在 assistant 事务未提交前，拒绝任何该批结果。
2. 同一批次必须先提交全部 call，再提交任何 result；真实历史顺序固定为 `assistant -> call[0..n-1] -> result[0..n-1]`。
3. `callIndex=k` 的历史结果入队前，全部 call 与 `0..k-1` 的 result 必须已提交；并发完成的后续结果在内存等待，不占 seq。
3. 完成回执可以先于历史结果提交；两者都引用同一 `resultRef/resultHash`，不得产生两份可独立修改的正文。
4. `ToolBatchSealed` 必须最后提交；`PrepareSampling` 前置条件是所有已规划 batch 均 sealed。
5. 取消/中断不删除已提交结果；缺失结果用 `interrupted=true` 的合成结果补齐，再 seal。
6. 恢复发现已提交 assistant 调用批但无 seal：先恢复已提交结果，再为缺失调用写 `interrupted=true` 结果并提交 `ToolBatchSealed{recovered:true}`，然后才允许采样。
7. `safeCut` 不得跨越 open batch；batch 封口后可整体压缩，摘要必须记录工具 outcome 和关键证据。

### 12.3 外部副作用未知

- `non_idempotent/unknown_side_effect` 工具 intent 已提交但无完成回执：进入 `ToolOutcomeUnknown`，禁止自动重跑。
- `read_only` 工具可按策略重跑，但必须同一 `inputHash` 且只产生一个历史 result。
- `ToolOutcomeUnknown` 的 UI 裁决与 `DeliveryUnknown` 对称：人工核对、标记成功/失败或放弃；裁决是新事实，不改写 intent。

### 12.4 与投递的关系

`ToolBatchSealed` 是本地历史屏障，不推进 `sampledThrough`；`sampledThrough` 仍只由成功常规响应推进。它只保证模型下一次看到的工具对完整且有序。

## 13. 快照与一致性读取

### 13.1 快照信封

```
SnapshotBody {
  schemaVersion, convId, journalId, snapshotId,
  appliedSeq, appliedChainHash, stateHash,
  semanticClosureHash, writerEpoch, createdAt,
  stateEncoding: "gcj-1",
  state: { conversationProjection, checkpointIndex, workingMemory, mailbox, delivery, protocol, budget }
}
snapshotDigest = SHA256(canonicalBytes(SnapshotBody))
file = SnapshotBody || u32be(digestBytes=32) || digest
```

- `appliedSeq` 必须是某事务 CommitMarker 的 seq；`appliedChainHash` 是该 CommitMarker 的 chainHash。
- `stateHash = SHA256(canonicalBytes(state))`；它只证明状态自洽，不证明对应 appliedSeq。
- `semanticClosureHash` 绑定该快照所依赖的强引用闭包摘要；只有 appliedSeq/stateHash 自洽但闭包缺失，不得作为截断或回放根。
- `snapshotId = uuidv5(journalId, appliedSeq || appliedChainHash || stateHash)`，避免同 seq 不同状态互相覆盖。

### 13.2 并发快照协议

```
createSnapshot():
  at sequencer linearization point:
      S = committedSeq; H = committedChainHash
      stateRef = immutableStateRef(S)      # COW/持久结构，或同步复制
      pin retention root {S,H,stateRefRoots}
  serialize stateRef asynchronously while appends continue
  write temp -> fsync -> rename -> fsync dir
  persist new retention manifest referencing snapshot and anchor(S,H)
  only then release old snapshot/segment pins
```

- 快照不必等于“最新链头”；允许落后，但必须对应真实已提交边界且锚点被保留。
- 若序列化期间发生截断/GC，pin 阻止删除 S 所需段与锚点。
- 若快照写失败，释放 pin，旧快照继续有效；不得写半截快照指针。

### 13.3 接受条件

恢复接受快照必须同时满足：

1. journalId/convId 匹配；
2. digest/stateHash 校验通过；
3. `appliedChainHash` 存在于当前有效保留清单的链锚点集合；
4. 从 `appliedSeq+1` 开始的段/帧能连续接到该锚点；缺失则回退更早快照或 seq 0，若保留清单声称应存在则进入只读；
5. 快照 state 中的 checkpoint/WorkingState/mailbox 引用全部能解析；否则该快照不可用，但不得伪造“已验证”。

### 13.4 DeliveryUnknown 的保留根与裁决

- `DeliveryUnknown` 是持久事实，不是临时状态；其 `SamplingIntent`、覆盖集合、投影 hash、请求指纹和关联 mailbox/历史区间必须进入语义根。
- 它不推进 `sampledThrough`，不自动重试，不因 rollback/edit/branch 自动清除。
- 只有 `ResolveDeliveryUnknown{retry_with_new_attempt | retry_with_same_idempotency_key | abandon_delivery | mark_manually_confirmed}` 能改变其状态；该裁决本身是一个已提交事务。
- `retry_with_new_attempt` 生成新 `requestId/attemptId`，原 unknown 保留审计；覆盖集合不得跨洞确认。
- `retry_with_same_idempotency_key` 仅当 provider 能力矩阵明确支持时可用；兼容端点默认按不支持处理。
- rollback 后 UI 必须同时展示“当前 branch 已回退”和“旧请求投递未知”；是否允许新采样由该裁决决定。

### 13.5 隐私擦除跨 branch 与审计策略变更

- 默认擦除作用域是整个 `conversation`，不是当前 branch；必须覆盖所有 branch、checkpoint、snapshot、audit、search index、UI cache。
- 若用户明确选择单 branch 擦除，必须显示“其他 branch 仍保留”，不得宣称会话级擦除。
- 擦除意图本身必须是审计策略变更事务：明确范围；将范围内审计承诺转为 `erased_tombstone`；记录不可恢复证明；范围外强审计根不变；UI 明示擦除后的审计能力变化。
- 净化新代次必须同时裁决所有 branch lineage；无法构造一致净化状态时进入只读，请用户扩大范围。

## 14. 保留根、截断与删除（与 research/14 的接口）

持久根采用 14 号文档的闭合协议：认证根 + 语义根 + 运行根，沿强引用求传递闭包。审计 JSONL、UI 物化、检索索引永不是事实根。

### 14.1 RetentionManifest 是直接后继事务

保留清单不是普通 JSON 文件，而是 sequencer 屏障上的事务：

```
planRetention():
  require recoveryHealthy && no CommitUnknown && no badTail && no activeErase
  acquire sequencerExclusive
  H = currentCommittedSeq
  Hhash = currentCommittedChainHash
  roots = deriveRootSet(state, policy, operationalIntents)
  closure = computeStrongClosure(roots)
  require closureComplete(closure)
  stage required snapshot/closure pages/missing root migrations; fsync
  txn = sealAndAppend([RetentionManifestCommitted(M)])
  # seal 时 actualPredecessor 必须仍是 (H,Hhash)；否则不得复用本次 closure
  require txn.commitMarker.valid
  install M as currentRetentionManifest
```

清单至少含 `journalId/generation/baseSeq/baseChainHash/previousManifestHash/rootPolicy/chainAnchors/retainedSegments/retainedSnapshots/retainedCheckpoints/mailboxRoots/auditRoots/closureHash/retiredObjects/retiredSegments/pendingErase`。`retiredObjects` 必须与闭包不相交；未列出对象默认保留。

**直接后继的精确含义是“seal 时实际前驱”，不是“扫描开始时链头”：**

1. closure 扫描、`baseSeq/baseChainHash` 填充、清单事务 seal 必须在同一个无 await reducer 屏障内完成；屏障内不得插入其他事务。
2. 若扫描期间已有事务入队，必须把这些事务纳入同一屏障并重算 closure；不能把清单插入队尾却仍使用旧 `baseSeq/baseChainHash`。
3. 若无法在屏障内完成重算，清单作废，释放屏障后重新扫描；禁止复用旧 closure。
4. group commit 中每个事务仍有独立 CommitMarker；清单作为队尾事务时，其直接前驱是队尾前一事务的 CommitMarker，而不是批次开始前的链头。
5. 审计/隔离清单也遵循同一规则：坏尾隔离授权、保留清单、擦除代次切换都必须基于 seal 时实际前驱。

### 14.2 删除与截断规则

- 只有已提交且精确匹配 CommitMarker 的清单才授权删除；清单数据完整但无 CommitMarker，不得按其 retired 列表删除。
- 删除顺序：先提交新清单 -> fsync -> 再 unlink segment/blob/snapshot -> 崩溃按清单续删。
- 段截断是根迁移：待删段必须被已提交快照覆盖、语义闭包完整、链锚点连续、当前清单明确列出；至少保留最近完整段。
- 链锚点是独立持久对象，普通 GC 不得删除仍被任一有效快照/回退候选引用的锚点。
- `CommitUnknown`、坏尾、open 工具批次、未物化 mailbox、待审计记录都是运行/语义根，裁决前禁止截断和 GC。

### 14.3 Evidence availability 与隐私擦除

- `available -> omitted` 必须先提交降级裁决，再物理删除；`missing` 不得伪装成 `omitted`，发现非预期丢失进入只读。
- 隐私擦除与普通 GC 分离：选择性擦除建立不含原文的净化新日志代次，完整会话擦除删除全部代次和派生副本。
- 擦除 intent 一旦持久化，恢复不得从旧根复活待擦除内容；共享 hash blob 只有在所有根释放后才删。
- Flash 上 unlink/覆写不等于取证级擦除；没有密钥销毁能力时只能报告“应用命名空间内副本已删除”。

### 14.4 配额失败语义

空间不足时允许阻塞，不允许借 GC 猜。恢复根优先于新写入；无法证明对象无根引用、扫描预算耗尽或擦除状态无法裁决时，进入只读/存储压力状态。

## 15. ArkTS / Node 能力矩阵与降级语义

| 能力 | 协议需求 | ArkTS 证据/风险 | 不可用时降级 |
|---|---|---|---|
| 顺序 write + 返回写入长度 | 必须 | `fileIo.writeSync` 返回 number，仓库 `StorageManager.ts:127-145` 已做短写循环 | 若返回语义不明则禁止写，ReadOnly |
| 文件 fsync | 提交回执必须 | `fileIo.fsyncSync` 有先例 `RetainedWorkspaces.ts:20-22`；需实测延迟 | `D1-Volatile`：不得宣称持久提交，关键事务拒绝 |
| 目录 fsync | 创建段/快照/清单需要 | 尚未证明支持 | `D2-ProcessCrash`：只承诺进程崩溃一致，断电可能丢目录项 |
| 原子 rename | 快照/清单切换需要 | `renameSync` 大量使用；覆盖已存在目标语义待实测 | 用不可变新文件 + 原子清单切换；仍不确定则禁止 GC/快照替换 |
| truncate | 坏尾封存优先 | 需验证 API 与 fd 位置语义 | 不可用则滚动新段 + 隔离清单；滚动也不安全则 ReadOnly |
| 跨进程文件锁 | 多实例写需要 | 暂未证明有 flock/fcntl | 禁用多进程写；其他实例只读 |
| CSPRNG/UUID | txnId/journalId | 需平台能力 | 不可用则用持久化计数器 + 启动随机种子的哈希链，不得复用 txnId |
| SHA-256/CRC32 | 必须 | 需纯 ArkTS 实现并跑向量 | 任一不一致禁止接线 |
| UTF-8 编解码 | 必须 | ArkTS 字符串是 UTF-16，孤立 surrogate 风险 | 严格编解码器，拒绝非法序列；禁止依赖平台 JSON.stringify 作为 canonical |

### 15.1 持久性等级

- `D3-PowerLoss`：文件 fsync + 目录 fsync + 原子 rename + 跨进程 fencing 全部验证。
- `D2-ProcessCrash`：文件 fsync 可用，目录 fsync/rename 部分不可用；进程崩溃可恢复，断电可能丢新目录项。
- `D1-Volatile`：无文件 fsync；只允许测试/显式降级，不得宣称持久提交。
- `D0-ReadOnly`：写、同步、封存任一能力不足。

回执、事件、UI 都必须带 `durableLevel`；`D2/D1` 不能静默冒充 `D3`。

## 16. 故障矩阵

| # | 断点/攻击 | 期望裁决 | 后续动作 |
|---|---|---|---|
| 1 | 数据帧 header 写 1/2/N 字节 | 坏尾，事务不生效 | 隔离，前序事务有效 |
| 2 | 数据帧 payload 写一半 | payloadCrc/长度失败 | 事务作废 |
| 3 | 数据帧完整，CommitMarker 未写 | 逻辑未提交 | 作废 |
| 4 | CommitMarker header/payload/chainHash 各截断 | 坏提交，事务不生效 | 后续完整事务也不得提升 |
| 5 | 数据 fsync 成功，CommitMarker 写完 fsync 报错 | CommitUnknown | 扫描裁决，禁止重试同 txnId |
| 6 | CommitMarker fsync 成功，回执丢失 | 已提交 | 补 apply/回执 |
| 7 | group commit 短写在 B 数据帧 | A 提交，B/C 不提交 | 隔离 B 尾部 |
| 8 | group commit 短写破坏 A CommitMarker | A/B/C 全不提交 | 停止扫描 |
| 9 | 段尾注入旧完整数据帧 | 旧尾候选 | 隔离，不认领 |
| 10 | 旧完整 CommitMarker 拼接新数据 | chainAnchor/recordSeqs 不符 | 坏提交，停止 |
| 11 | 同 txnId 不同 payload | 链分叉 | 停止隔离，禁止去重择优 |
| 12 | 同 seq 不同 payload | seq/chain 冲突 | 停止隔离 |
| 13 | 事务恰好跨 8 MiB 边界 | 构造期整体滚动 | 不得出现跨段事务 |
| 14 | 新段头写完即崩溃 | 空段 | 沿用 baseSeq/baseAnchor，可截断复用 |
| 15 | 新段头 fsync 后目录未 fsync，断电 | 新段可能缺失 | 旧段仍可恢复；按实际段集合裁决 |
| 16 | 坏尾隔离前尝试 append | 协议拒绝 | 必须先封尾 |
| 17 | 截断失败后继续写 | 禁止 | 滚动新段或 ReadOnly |
| 18 | 快照 appliedSeq=150 但状态停在 100 | stateHash 自洽但链锚点不符 | 拒绝快照，回退 |
| 19 | 快照 rename 成功，目录 fsync 失败 | 新旧快照均可能 | 按 digest+锚点选择 |
| 20 | 快照 appliedSeq 对应段被删且锚点缺失 | 不可作为回放起点 | 更早快照/seq0；若清单声称应存在则只读 |
| 21 | 当前 replacement 不引用、旧 checkpoint 引用 blob，GC | 引用闭包必须保留 | 否则拒绝 GC |
| 22 | 日志提交后 blob 丢失 | 严重错误 | ReadOnly，禁止继续写 |
| 23 | blob 写完日志未提交 | 不可见候选 | GC 候选 |
| 24 | accepted 后、materialize 前崩溃 | mailbox 保留 | 下次采样物化 |
| 25 | materialize 数据帧后、CommitMarker 前崩溃 | 未物化 | accepted 保留，不生成 historySequence |
| 26 | 请求已发出、响应未记录 | DeliveryUnknown | 禁止自动重发 |
| 27 | rollback 后旧 accepted 晚到 | tombstone 生效 | 不得复活 |
| 28 | 压缩事务完整但 manifest 缺 WorkingState | 事务已提交、语义非法 | CheckpointInvalidated + DegradedRebuild，不回退旧 replacement |
| 29 | 审计投影写一半 | 派生坏行 | 隔离，事实不受影响 |
| 30 | 恢复中再次崩溃 | 幂等重放 | 同一 stateHash |
| 31 | 隐私擦除中途重启 | 继续擦除 | 禁止从旧根复活明文 |
| 32 | 旧 writer 晚到写旧段 | 位于封存偏移之后 | 忽略/隔离；检测并发写则 ReadOnly |
| 33 | 工具结果先于调用到达 sequencer | 拒绝 | 保证调用事务先提交 |
| 34 | 工具结果完成顺序倒置 | 按 callIndex 缓冲 | 不占 seq，不乱序落盘 |
| 35 | 批未 seal 时请求采样 | 拒绝 | 先补齐结果并 seal |
| 36 | CommitUnknown 期间执行 GC/截断 | 禁止 | 先裁决并更新清单 |
| 37 | RetentionManifest 数据完整但无 CommitMarker | 未授权删除 | 禁止按 retired 列表 unlink |
| 38 | group commit 中 B.chainAnchor 误用批次前锚点 | 封口校验失败 | 实现必须拒绝该 SealedTxn |

## 17. 不变量与模型检查接口

### 17.1 帧/事务不变量

- `INV-J1`：已提交事务的 CommitMarker 必完整存在且七项绑定全通过。
- `INV-J2`：已提交事务是 txnOrder 前缀；不存在洞。
- `INV-J3`：任意数据帧不单独改变状态；只有 applyTxn 能改。
- `INV-J4`：事务所有帧同 segmentId，txnIndex 连续，seq 连续。
- `INV-J5`：坏帧之后没有事实生效。
- `INV-J6`：重复恢复 `stateHash/appliedSeq/appliedChainHash` 相同。
- `INV-J7`：新 append 之前，活跃段物理末尾等于已提交末尾；不存在未隔离尾部。
- `INV-J8`：group commit 中第 k 个事务的 `chainAnchor` 等于第 k-1 个事务 CommitMarker 的 chainHash。

### 17.2 根与快照不变量

- `INV-R1`：有效快照的 appliedChainHash 必在当前保留锚点集合。
- `INV-R2`：任一已提交/待恢复事实的引用闭包不被 GC 删除。
- `INV-R3`：保留清单先于对象删除持久化；清单是链头直接后继。
- `INV-R4`：截断不越过有效快照 appliedSeq，且不删最近完整段。
- `INV-R5`：擦除 intent 后，待擦除内容不被普通恢复根复活。
- `INV-R6`：`CommitUnknown` 事务及其引用在裁决前属于运行根，禁止 GC/截断。

### 17.3 顺序/投递不变量

- `INV-O1`：工具调用事务先于任何结果；结果按 callIndex；seal 先于下一次采样。
- `INV-O2`：sampledThrough 只由成功常规响应推进。
- `INV-O3`：真实历史顺序即提交顺序，投影不按 pending 重排。
- `INV-O4`：accepted 内容只存一份，materialize 幂等。

### 17.4 可直接转模型检查的动作

`SealTxn, WritePartial, WriteAll, FsyncOk, FsyncFail, RollSegment, Crash, Recover, QuarantineTail, CreateSnapshot, CommitRetention, DeleteObject, LoseLock, OldWriterWrite, ToolResultReady, SealToolBatch, PrepareSampling`。

模型变量至少包括：`segmentId/baseSeq/baseAnchor/writerEpoch/committedSeq/committedChain/expectedSeq/pendingTxn/tailOffset/retentionGeneration/snapshotAnchors/durableLevel`。

## 18. 测试向量

机器可读向量见同目录 `17-journal-vectors.json`；Node 与 ArkTS 必须逐字节比对。

### 18.1 向量 1：CRC32

- `CRC32("123456789") = cbf43926`。
- payload `{"convId":"c1","kind":"user","text":"hello"}` 的 UTF-8 字节长度 44，CRC32 = `13e629e8`，SHA-256 = `e4f017a43223ace10337cc47225ad2fd55fafb9c144fce24cccb586cdd94bb43`。

### 18.2 向量 2：两帧事务

- journalId = `000102030405060708090a0b0c0d0e0f`，convId=`c1`，测试用创世锚点为 32 字节 `00..00`（仅测试）。
- 数据帧：seq=1，txnIndex=0，txnLast=0，recordType=10，ts=1767100000000，payload 为向量 1 的 JSON。
- CommitMarker：seq=2，txnIndex=1，txnLast=1，recordType=255，ts=1767100000001，payload 见 vectors 文件。
- `chain1 = e3a1d0808fabc40fe14df9802f4324a0cbcc5442429730b43e9cea127315d6e9`
- `chain2 = bbe620e7d698577779801a9f862f73c0979db8e8cec4be1939898aa666e4a467`

### 18.3 负向量

vectors 文件同时给出以下变异及期望扫描结果：

- payload bit flip；header CRC 字段 flip；payloadCrc flip；chainHash flip。
- 在 frame1 的 1、31、32、63、64、64+N、64+N+31 字节处截断。
- CommitMarker 的 `recordSeqs` 改为 `[1,3]`、`payloadHash` 改一位、`chainAnchor` 改为全零、`txnId` 改为另一值。
- 在 frame2 后拼接同 txnId 不同 payload 的 frame3；期望“frame2 已提交，frame3 起隔离”。
- 在 committedOffset 后拼接完整旧事务；期望隔离，不得 apply。
- 段头 baseAnchor 改为另一值；期望整段拒绝。

### 18.4 Canonicalization 分域

GCJ-1 只用于 journal payload。协议最终发射对象的 `usageRequestFingerprint/reasoningBindingPrefixHash/finalEmissionHash` 必须使用 18 号文档定义的独立 canonicalization（JCS + NFC 规则），禁止直接复用 GCJ-1 计算发射指纹；两者可以共享 SHA-256 原语，不能共享序列化语义。

## 19. 对 design/12 的回写清单

主线审查后必须同步：

1. `design/12 §7.1` 增加本文帧版本、GCJ-1、CRC32、链覆盖范围、seq 上限。
2. `design/12 §7.2` 明确 RetentionManifest 是链头直接后继事务、链锚点对象与擦除优先规则。
3. `design/12 §7.3` 快照接受条件增加 `appliedChainHash ∈ retainedChainAnchors`、`semanticClosureHash` 和 appliedSeq 必须为 CommitMarker。
4. `design/12 §7.4` 增加“恢复后先封尾再 append”“坏 CommitMarker 等同坏帧停止扫描”“CommitUnknown 期间禁止 GC/截断”。
5. `design/12 §6` 增加 JournalSequencer 独占序号/链/帧字节、group commit 连续链锚点、工具批屏障。
6. `design/03` 标记为被本文取代：删除 §5.2 单帧自提交，修订 §5.1 的 `txnLast 帧` 称呼与提交回执。

## 20. 仍需实测但不得阻塞设计冻结的事项

- ArkTS `fsyncSync` 在真实设备的延迟/耗电分布，决定默认 group commit 窗口；不得改变提交判据。
- 目录 fsync、truncate、rename 覆盖语义、跨进程锁的真实能力；决定 `durableLevel` 和多实例写是否开放。
- 大事务 1 MiB、段 8 MiB 对启动回放时间的影响；可调整常量，但必须全协议一致并保留向量。
- 快照序列化采用 COW 还是同步复制；只影响实现，不影响本文一致性条件。

这些实测只改变能力等级和性能参数，不得放宽 P1-P6、INV-J/R/O。

# 22 — Journal 向量审查与修正记录

时间：2026-12-30 UTC
性质：设计期验证记录，不是内核实现。
对象：`research/gen_vectors.js`、`gen_17_vectors.js`、`gen_17_vectors.js.superseded`、`17-journal-vectors.json`、`17-journal-format-commit-protocol.md`。

## 0. 结论

原 `17-journal-vectors.json` 不能作为 golden。审查发现三个实质偏差：

1. `chainHash` 仍按旧版只覆盖 header 前 32 字节；
2. CommitMarker 的 `payloadHash` 仍是单条 payload 的裸 SHA-256，不是 17 规定的长度前缀编码；
3. 向量没有显式区分生产 genesis 与测试全零锚点。

现已重写 `gen_17_vectors.js`，重新生成 `17-journal-vectors.json`，并用独立 Node 校验通过。

## 1. 原问题

### 1.1 chainHash 覆盖错误

原生成器从 `gen_vectors.js` 通过 `eval` 复用旧 `chain()`：

```js
crypto.createHash('sha256')
  .update(Buffer.concat([prev, h.subarray(0, 32), payload]))
  .digest()
```

但 `17 §4.2` 规定：

```
chainHash = SHA256(prevChainHash || header(64 bytes) || payload)
```

独立校验结果：

- 旧向量 `storedChain1` 匹配 32B header 规则；
- 不匹配完整 64B header 规则；
- `storedChain2` 同样只匹配 32B 规则。

### 1.2 CommitMarker payloadHash 编码错误

原向量使用：

```js
payloadHash = sha256(payload)
```

但 `17 §6.2` 规定：

```
payloadHash = SHA256(
  u32be(n) ||
  repeat n times (
    u64le(seq) || u8(recordType) || u64le(payloadBytes) || payloadBytes
  )
)
```

独立校验结果：

- 17 规定的编码结果为 `c5a7842ca720da8bdb4c0859a784b329d995c649f6157b18764b1b02eec9cd66`；
- 原向量使用 `e4f017a4...`，即裸 payload SHA-256；
- 因此原 CommitMarker 即使字节完整，也不能作为 17 的合法提交标记。

### 1.3 测试锚点与生产锚点混淆风险

原向量使用 `Buffer.alloc(32)` 全零 genesis，且没有在输出中声明这只是测试锚点。

`17 §2.3` 允许全零出现在测试向量，但禁止生产使用。向量必须显式声明，避免实现者照抄。

## 2. 修正内容

### 2.1 生成器

`gen_17_vectors.js` 现在自包含实现：

- CRC-32/ISO-HDLC；
- 完整 64B header；
- `chainHash = SHA256(prev || full64Header || payload)`；
- CommitMarker 长度前缀 `payloadHash`；
- 显式 `productionGenesis` 规则；
- 测试 `genesis` 只用于正/负向量。

### 2.2 向量输出

`17-journal-vectors.json` 更新为：

- `version: 2`；
- `chain: sha256(prev || full64Header || payload)`；
- `commitPayloadHash: sha256(u32be(n) || repeat(u64le(seq)||u8(recordType)||u64le(payloadBytes)||payload))`；
- `productionGenesis: SHA256(Guncat.ContextJournal.Genesis.v2 || convId || journalId)`。

共 16 个 case，覆盖：

- 基础双帧提交；
- 1/31/32/63/64/payload 中/尾部截断；
- payload bit flip；
- header CRC flip；
- payload CRC flip；
- chain tail flip；
- `recordSeqs` 绑定错误；
- `payloadHash` 绑定错误；
- `chainAnchor` 绑定错误；
- 已提交帧之后的 stale frame 隔离。

## 3. 独立校验结果

已运行独立 Node 校验，不复用生成器函数：

```json
{
  "version": 2,
  "chainRule": "sha256(prev || full64Header || payload)",
  "full64Chain1": true,
  "full64Chain2": true,
  "payloadHashMatches": true,
  "recordSeqs": [1],
  "chainAnchorIsGenesis": true
}
```

## 4. 仍需补的向量

当前 16 个 case 只是最小集，不足以进入实现。至少还要补：

1. 多记录事务（n>1）的 `payloadHash`；
2. group commit 中 B.chainAnchor 绑定 A 的 CommitMarker；
3. 段头 baseSeq/baseAnchor/writerEpoch；
4. 事务放不下当前段时整事务滚动；
5. 坏帧后仍有完整提交帧，必须停止扫描；
6. 同 seq 不同 payload 的分叉；
7. 同一 txnId 不同 payload；
8. CommitMarker `txnId` 不匹配；
9. `txnIndex` 不连续；
10. `recordType` 非法；
11. `flags != 0`；
12. `payloadBytes` 超限/超过安全整数；
13. 非法 UTF-16、孤立 surrogate、重复键、键序错误、非安全整数；
14. 旧字节残留；
15. 目录项/段头损坏；
16. CommitUnknown 的裁决向量；
17. 快照 appliedSeq/appliedChainHash 绑定；
18. RetentionManifest 作为实际前驱直接后继。

## 5. 对实现门槛的影响

`research/19` 的“向量双端一致门槛”现在应拆成两级：

- V0：当前 16 case 最小向量双端一致；
- V1：上述扩展向量全部双端一致。

**只有 V1 通过，才允许进入真实文件 IO 接线。** V0 通过只能说明基础帧编码一致。

## 6. 现状判定

当前 `gen_17_vectors.js` 和 `17-journal-vectors.json` 已与 17 的完整 header 链和 CommitMarker payloadHash 规则对齐。

但 Node/ArkTS 双端消费、扩展故障向量和真实文件 IO 尚未完成，因此仍不能宣称 Journal 协议已被验证。

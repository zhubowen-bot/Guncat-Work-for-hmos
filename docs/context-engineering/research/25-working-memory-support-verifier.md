# 25 — WorkingMemory 支持性验证器：可证伪设计（design/13 §7 最弱环节）

时间：2026-12-30 UTC
性质：只读设计与对抗方案；不修改 Guncat 仓库、不修改 design/、不实现、不构建、不提交。
对象：`design/13-coherent-v4-architecture.md` §7.2/§7.3/§7.4/§7.5/§7.6、§15、§16、§17#5；`design/18` §7.3；`research/12` 反例 A/C/D/E/G/H/I/J；`research/20` P0-3；`research/19` §3.8。
状态：候选方案，未进入实现；本文不关闭 §17#5，只给出关闭它所需的可证伪条件。
标注：【事实】= 可由所引 design/research 条款直接核对；【裁决】= 本文建议写入主线的硬规则；【反例】= 合法状态或交错；【测试】= 必须可执行且能失败的验证。

## 0. 结论先行

design/13 §7.3 已经正确拆开 `provenanceValid` 与 `supportStatus`，并规定 `supported` 只能由宿主结构化事件、确定性验证器、受限规则引擎或人审产生。但“由谁产生”只是权限规则，不是判定规则。若不进一步限定**可判定 claim 的形式**，实现者仍会把“引用真实”“工具成功”“规则命中”重新包装成语义支持，得到一个更隐蔽、也更危险的 `quote == supported`。

本文的核心裁决是：

1. **三类宿主判定者只判定三类东西，且都不判定通用自然语言真值。**
   - 宿主结构化事件判定：**某事件以某字段发生过**；
   - 确定性验证器判定：**某个可复算谓词在绑定版本上为真**；
   - 受限规则引擎判定：**系统内部状态转移/依赖关系/生命周期一致性成立**。
2. **通用自然语言 finding 默认 `unknown`（无足够材料）或 `insufficient`（有材料但支持关系不足），不得自动 `supported`。** 这不是能力不足的临时妥协，而是 ArkTS 移动端在无可复算语义蕴含判定器时的永久默认；升级只能走人审。
3. **`supported` 不是事实背书，而是绑定 `(claim 规范形, evidence 版本集, ruleSetVersion, subjectHash, branchId, rollbackEpoch)` 的可撤销裁决。** 任一绑定变化都必须重算；`supported` 可被追加事实降级，历史裁决不改写。
4. **规则引擎只证明内部一致性，不证明外部世界为真。** “Verification V 对 subjectHash H 当前有效”可 supported；“代码正确”“根因是 X”“用户允许危险操作”不可由规则引擎 supported。
5. **误判 `supported` 的爆炸半径按“已发射事实不可撤回”处理。** 只能追加 `SupportRetracted`、级联降级、冲正价值账、触发规则熔断与审计；不得假装从未发生。

进入实现前，§17#5 的关闭标准不是“有一组规则”，而是：规则清单冻结、状态机模型检查通过、负对照全部按预期失败、mutation 能杀死指定错误实现、Node/ArkTS 同源向量一致、误判演练完成。未满足前，S6 的 WorkingMemory 只能 shadow/只读，不得发射权威 `supported`。

---

## 1. 问题定位：§7.3 缺的不是权限，而是可判定边界

### 1.1 已有条款能防什么

【事实】design/13 §7.2/§7.3 已规定：

- 模型只提交 `WorkingMemoryDelta`，宿主 reconcile 后产生完整快照；
- 硬约束、授权、验证通过、完成状态只能由用户原始事件或宿主回执产生，模型不能自报；
- `provenanceValid` 与 `supportStatus` 分离，真实 quote/hash 只证明来源真实；
- 模型只能提议 `unknown/insufficient/contradicted`，`supported` 只能由宿主结构化事件、确定性验证器、受限规则引擎或人审产生；
- `verified = provenanceValid && supportStatus == supported && supportAuthority != model`。

这些条款能防“模型直接写 supported”，防不了以下四种合法交错：

【反例】

1. 宿主事件真实，但 claim 是对事件的自然语言误读。用户原始事件只有 `approval = 'deny'`，模型 finding 写“用户允许”，并引用真实事件。
2. 确定性验证器只验证了 quote/hash，却被实现者当作 support 验证器；`real_quote_wrong_polarity` 全部通过。
3. 规则引擎从真实工具回执推出“测试通过”，但回执只是 `write_file ok=true`；或测试报告被测代码伪造、stdout 注入伪 JUnit。
4. 曾经 `supported` 的 claim 在 evidence 被 `omitted/erased/missing`、subjectHash 改变、rollback/branch 后仍被投影为 verified。

### 1.2 本文要补的四个缺口

| 缺口 | 后果 | 本文位置 |
|---|---|---|
| 哪些 claim 形式可判定、由谁判定 | 规则引擎被扩张成语义判官 | §2、§3 |
| 通用自然语言为何默认 non-supported | 默认放行导致错误事实进入权威状态 | §4 |
| supported 的版本/availability 生命周期 | 旧裁决在新状态下继续生效 | §5、§6、§7 |
| 误判后的爆炸半径、回归与人审 | 错误被连续压缩继承并计入价值账 | §8、§9、§10 |

---

## 2. Claim 形式化：先归一，再判定

### 2.1 判定对象不是 finding 原文，而是规范化 claim

【裁决】模型提交的 finding 原文只作展示与审计，不直接进入判定器。宿主先把可判定部分归一为 `ClaimAtom`，无法归一的部分保留为 `narrative`，默认 non-supported。

```ts
type ClaimAtom = {
  atomId: string
  kind: ClaimKind
  subject: EntityRef        // inputId/toolCallId/path/verificationId/workId/...
  predicate: PredicateId   // 白名单谓词，不是自由文本
  args: Scalar[]           // 安全整数/布尔/字符串字面量/哈希/ID
  scope: ScopeRef          // branchId/rollbackEpoch/sourceVersion/subjectHash
  polarity: 'affirm' | 'deny'
  conditions: ConditionRef[] // 每个条件也必须是 ClaimAtom 或显式 unknown
}
```

归一化失败本身不是错误，而是裁决：`supportStatus = unknown`，`supportReason = 'unformalizable_narrative'`。禁止为了“覆盖率”而把自由文本硬塞进谓词白名单。

### 2.2 三类判定者的能力边界

| 判定者 | 能判定的命题 | 不能判定的命题 | 典型 authority |
|---|---|---|---|
| 宿主结构化事件 | 事件 E 以字段 F、版本 V、顺序 S 被持久化；用户显式选择了选项 O；工具 T 的宿主结果为 `hostOutcome/exitCode` | 事件“意味着”什么；用户自由文本的意图；工具输出内容为真 | `host_event` |
| 确定性验证器 | 绑定对象上的可复算谓词：全内容 hash 相等、JSON 严格解析后字段相等、机器可读测试报告计数一致、journal 链/closure 校验通过 | 任意 stdout 文本语义；测试是否真正覆盖需求；代码质量/根因 | `deterministic_verifier` |
| 受限规则引擎 | 生命周期、依赖、集合、计数、版本一致性等内部不变量 | 外部世界真值、自然语言极性/例外/意图、跨证据开放推理 | `rule_engine` |
| 人审 | 在看到 canonical 原文、反证、例外、版本后，对指定 claim 的显式背书 | erased/missing 证据的复活；未展示材料的范围外 claim；未来版本 | `human` |
| 模型 | 只能提议 `unknown/insufficient/contradicted` 与提交证据 | 任何权威 `supported`；把自己提议的 `contradicted` 直接变成权威状态 | `model` |

【裁决】`supportAuthority` 必须是上表之一；`verified` 额外要求 `supportAuthority != model`。模型提议的 `contradicted` 只是复核请求，不自动改写权威状态；否则模型可用“自认矛盾”实施 denial，把宿主已 supported 的事实打掉。

---

## 3. 判定表：哪些 claim 可 supported

### 3.1 总判定表

【裁决】只有下表“可 supported”列为“是”的行，才允许宿主自动产生 `supportStatus=supported`；其余一律默认 `unknown/insufficient`。

| Claim 类型 | 示例 | 判定者 | 可自动 supported | 必要条件 |
|---|---|---|---|---|
| 输入接受事实 | “inputId=I 已被接受，mailboxSequence=7” | 宿主结构化事件 | 是 | `InputAccepted` 已提交；contentHash/lineage 匹配 |
| 显式结构化用户选择 | “用户在 request_user_input Q 上选择 optionId=O” | 宿主结构化事件 | 是 | 选项 ID 来自宿主枚举；非自由文本；非截断 |
| 投递/采样事实 | “requestId=R 的成功常规响应覆盖 inputId=I” | 宿主结构化事件 | 是 | `InputSampled` 带 responseId/executionId/指纹；branch 匹配 |
| 工具执行事实 | “toolCallId=T 的 hostOutcome=timeout” | 宿主结构化事件 | 是 | 宿主回执；非模型转述；intent/batch 绑定 |
| 文件变更事实 | “path=P 当前全内容 hash=H，来自 callId=T” | 宿主结构化事件 + 确定性验证器 | 是 | mutation receipt + 当前重算 hash 一致；非 `fsVersion` 廉价指纹 |
| 验证记录当前性 | “Verification V 绑定 subjectHash=H，当前未 stale” | 确定性验证器 + 规则引擎 | 是 | subjectHash 重算一致；checkKind/scopeHash/authority 合法 |
| 机器可读测试结果 | “report R 中 suite S 的 failed=0，且绑定 toolCallId=T/exitCode=0” | 确定性验证器 | 是，但有边界 | 只解析严格机器可读报告；报告 artifact 有宿主 hash；不解析任意 stdout |
| Journal/closure 完整性 | “txn X 的 CommitMarker/链/recordSeqs/payloadHash 校验通过” | 确定性验证器 | 是 | research/17 全部校验；CRC 只作损坏检测不作安全认证 |
| 生命周期一致性 | “失败 callId=T 必须存在 Attempt；文件变更必须存在 Artifact” | 受限规则引擎 | 是 | 规则白名单；输入为宿主事实快照 |
| 依赖可用性 | “claim C 的必需 evidence 全部 available 且版本匹配” | 受限规则引擎 | 是 | 强引用闭包完整；缺页/缺 blob 不得判 supported |
| 预算/完整性标记 | “family F 超限，故 completeness=false” | 受限规则引擎 | 是 | 计数口径确定；不得反过来裁锚点 |
| 通用自然语言 finding | “根因是 X”“方案 A 更好”“用户意思是 Y” | 无 | **否，默认 unknown/insufficient** | 只有人审可升级 |
| 自由文本硬约束/授权/例外 | “用户允许删除 /data”“禁止访问网络” | 用户原始事件可产生约束事实；语义支持不由规则判定 | **受限** | 只能由用户原始事件/宿主结构化审批/人审产生；模型引用不充分；截断不完整则不可执行 |
| 完成/验证通过 | “work W 已完成”“测试通过” | 宿主验证器/人审 | **受限** | 工具成功不等于验证通过；必须 checkKind/subjectHash/scope 匹配 |
| 跨证据组合推理 | “X=0 且若 X=0 可删，所以当前可删” | 受限规则引擎 | **默认否** | 仅当每个前提分别 supported、组合规则在白名单、条件全集可判定；否则 insufficient |

### 3.2 三类判定者的精确输入/输出

**宿主结构化事件**

输入：已提交 journal 事实、宿主回执、用户原始事件的结构化字段。
输出：`supported` 仅限 `eventOccurred(subject, predicate, args, scope)` 形 claim。

【裁决】事件只能支持“事件事实”，不能直接支持 finding 的释义。若 finding 的 `ClaimAtom.predicate` 不是事件 schema 中的字段谓词，判定结果为 `insufficient`，`supportReason='event_does_not_entail_narrative'`。

**确定性验证器**

输入：不可变对象快照 + 绑定哈希/版本 + 验证器 ID/版本。
输出：布尔谓词结果；任何异常、超时、缺数据都映射为 `unknown`，不得映射为 `supported`。

【裁决】验证器必须满足：

1. 同一输入重复执行结果逐字节一致；
2. 可在 Node 与 ArkTS 上用同源向量复算；
3. 不访问网络、不调用模型、不读未绑定版本的可变状态；
4. 对“当前文件 hash”类谓词，必须读当前绑定对象并重算全内容 hash；`size:mtime:prefix` 只能作廉价编辑守卫，不能作 support 依据；
5. 对测试结果，只接受严格机器可读报告，并把报告本身作为宿主 artifact 绑定 hash；任意 stdout/stderr 中的“PASS”“0 failed”不构成 supported 依据。

**受限规则引擎**

输入：宿主事实快照、ClaimAtom、规则集版本、预算计数器。
输出：`supported | contradicted | insufficient | unknown` + 命中的规则 ID + 推导轨迹摘要。

【裁决】规则只能是有限、封闭、可判定的 Horn 风格规则或等价判别函数；禁止默认否定、开放世界假设、任意递归、任意正则、任意脚本。规则引擎的推导轨迹必须足以让独立实现重算，否则该规则不得用于 `supported`。

### 3.3 明确不进入自动 supported 的清单

- 根因、意图、偏好、优先级、质量、风险可接受性、方案优劣；
- “用户允许/禁止某自由文本行为”的语义解释，除非该行为本身是宿主枚举的结构化选项；
- 从测试通过推出“需求满足”“无 bug”“可发布”；
- 从工具 `ok=true` 推出“写入内容正确”“验证通过”；
- 从 quote 存在推出“quote 支持 claim”；
- 从摘要/WorkingMemory/审计 JSONL 自身推出任何事实（禁止自引用证据链）；
- 从 `omitted` 证据的 locator/originalHash 推出“曾支持，所以现在 supported”；
- 跨 branch/rollbackEpoch 的继承 supported，除非显式导入并重验。

---

## 4. 为什么通用自然语言 finding 默认 unknown/insufficient

### 4.1 技术理由：没有可复算的语义蕴含判定器

【事实】`research/12` 反例 A 证明：真实 quote 可支持相反结论；`research/08` 引 SCH D.3 明确 controller 不证明 statement 被 observation 语义蕴含；Cookbook 也要求 `review_required`。

【裁决】ArkTS 移动端不引入 LLM-as-judge、NLI 模型、向量相似度或云端语义判定作为 `supported` 的依据，理由是：

1. **不可复算**：同一输入可能因模型版本、采样、provider 改变结果，违反宿主事实可重建要求。
2. **不可封闭**：自然语言支持依赖极性、条件、例外、时态、主语、语用与缺失前提；quote 只是片段。
3. **可被注入**：工具输出/网页/文件内容可包含指令性文本，若判定器是模型，证据本身可操纵判定。
4. **成本不可控**：每次 delta/压缩/恢复都重判，移动端延迟、费用、缓存均不可解释。
5. **审计不可判定**：第三方面对“模型 A 说支持”，无法独立重算。

### 4.2 默认值的区分

| 状态 | 使用条件 | 投影语义 |
|---|---|---|
| `unknown` | 没有足够材料、无法归一、验证器异常/超预算、availability 非 available | “尚不能判定”，不得显示 verified |
| `insufficient` | 有 provenanceValid 的材料，但材料不满足该 claim 的支持条件；缺前提、缺条件、缺当前 subjectHash、规则不覆盖 | “材料不足”，可展示 claim + locator，供模型继续取证或人审 |
| `contradicted` | 存在独立反证且经宿主判定/人审确认 | “被反证”，保留反证与谱系 |
| `supported` | 满足 §3 判定表且通过 §5/§6 全部前置 | 可按 authority 显示 verified/host-verified |

【裁决】默认不是“先 supported 后纠错”，而是“默认 non-supported，只有白名单谓词可升级”。`unknown` 与 `insufficient` 都不是失败状态，而是诚实状态；价值账不得把它们计为 supportedCitations。

### 4.3 为什么保守默认可接受

- 能力损失有界：claim 仍保留、证据 locator 仍可恢复、模型仍可引用，只是不能显示为已验证；
- 风险不对称：漏报 supported 只损失自动化；误报 supported 会污染硬约束、完成、验证、价值账与保留根；
- 可升级：人审是明确出口，且比错误自动化更便宜。

---

## 5. 状态机：support、availability、verification 三联动

### 5.1 Support 状态机

```text
                         +----------------------+
                         | model proposes only  |
                         | unknown/insufficient |
                         | /contradicted        |
                         +----------+-----------+
                                    |
                                    v
[narrative] --normalize fail--> [unknown]
     |
     | normalize ok
     v
[provenanceCheck]
     |-- false --> [insufficient]  (provenanceInvalid; 不进入 support 评估)
     |
     | true
     v
[availabilityGate]  (design/18 INV-X7)
     |-- omitted --> [insufficient] (保留 locator/originalHash 时仅可显示“曾有来源”)
     |-- erased  --> [unknown]
     |-- missing --> [unknown] + 只读恢复
     |
     | available
     v
[supportEval: host_event | deterministic_verifier | rule_engine | human]
     |-- supported ----> [supported] --+--> subject/source/rule/branch/epoch 变化 --> [stale] --> 重算
     |-- contradicted -> [contradicted]
     |-- insufficient -> [insufficient]
     |-- unknown ------> [unknown]
     |-- 预算/异常 -----> [unknown] + 审计事件

[supported] --availability 降级/反证/人审撤销/规则熔断--> 追加 SupportRetracted
           --> 依赖 claim/verification/work/artifact 同事务降级
```

【裁决】状态迁移只追加事实，不改写旧裁决。`stale` 是“需要重算”的中间态，不是可展示的 supported；重算前按 `unknown` 处理。

### 5.2 不变量

| ID | 不变量 |
|---|---|
| INV-S1 | `supported ⇒ provenanceValid ∧ availability=available ∧ supportAuthority∈{host_event,deterministic_verifier,rule_engine,human}` |
| INV-S2 | `verified ⇒ supportStatus=supported ∧ supportAuthority!=model ∧ provenanceValid` |
| INV-S3 | `verification=passed ⇒ 所有必需 evidence available ∧ support=supported ∧ subjectHash 当前 ∧ checkKind/scope 匹配 ∧ authority 合法` |
| INV-S4 | `available -> omitted/erased/missing` 与依赖 claim/verification/artifact 降级必须同事务；不得只改 evidence |
| INV-S5 | 模型只能提议降级，不能提升 support；模型提议的 `contradicted` 需宿主规则/人审确认才成为权威 `contradicted` |
| INV-S6 | `supported` 绑定 `claimAtomHash/evidenceVersionSet/ruleSetVersion/subjectHash/branchId/rollbackEpoch`；任一变化必须重算，重算前按 non-supported |
| INV-S7 | 无规则覆盖、归一化失败、验证器异常/超预算，结果必须为 `unknown` 或 `insufficient`，不得默认 supported |
| INV-S8 | support 裁决只追加；`SupportRetracted` 必须级联列出受影响的 claim/verification/work/artifact/valueLedger 条目 |
| INV-S9 | `supportStatus=supported` 的 claim 才能作为 `verification=passed` 的必要条件；工具成功本身不满足 |
| INV-S10 | 规则引擎只判定内部一致性谓词；任何外部世界真值 claim 的 supported 必须有宿主事件、确定性验证器或人审，不得只有规则命中 |

### 5.3 availability 联动表（继承 research/20 P0-3）

| availability | 允许的 supportStatus | verification | 投影要求 |
|---|---|---|---|
| `available` | supported/contradicted/insufficient/unknown | 可 passed，但需 support=supported 且 subject 当前 | 正常渲染，带 authority/ruleVersion |
| `omitted` | insufficient/unknown；保留 locator/originalHash 时可显示“曾有来源” | 不得 passed | 不得作为可执行硬约束或已验证结论 |
| `erased` | unknown；有独立反证时可 contradicted | 不得 passed | 只显示最小 tombstone；不得显示 quote |
| `missing` | unknown | 不得 passed，且触发只读恢复 | 不得伪装成 omitted；必须告警 |

---

## 6. 证据 quote/hash 与 support 的边界

### 6.1 provenanceValid 的精确定义

【裁决】`provenanceValid=true` 当且仅当以下全部成立：

1. `source` 可在权威事实层解析，不来自摘要、WorkingMemory、审计 JSONL 等派生投影；
2. `quote` 非空，且为 canonical 原文连续子串；`quoteHash` 匹配；
3. `sourceContentHash` 匹配原始全文；`canonicalSource=original`；派生/截断文本只能 `canonicalSource=derived`，只能作导航；
4. `sourceVersion/contentHash` 与当前绑定源一致；不一致则 `stale`；
5. `branchId/lineageId/rollbackEpoch` 与当前 scope 匹配，或显式 `importedFrom` 且已重验；
6. 对规范类 claim（硬约束/授权/禁止/例外），原文必须 `normativeCompleteness=complete`，截断导致例外/条件/极性不完整时不得作为可执行约束；
7. evidence `availability=available` 才能进入 support 评估；`provenanceValid` 本身不蕴含 availability。

### 6.2 真实 quote/hash 能证明与不能证明

| 能证明 | 不能证明 |
|---|---|
| 来源对象存在且未被篡改；quote 是原文连续片段；版本/branch 绑定正确 | claim 被 quote 语义蕴含；quote 与 claim 相关；极性/条件/例外一致；claim 当前仍成立；外部世界为真 |

【反例】`research/12` 反例 A/C 的两个必杀用例：

- `real_quote_wrong_polarity`：quote 真实但 claim 极性相反，provenance 全过，support 必须不通过；
- `cut_middle_loses_exception`：quote 来自截断派生文本且例外丢失，provenance 可过，但 `normativeCompleteness=incomplete`，不得产生可执行硬约束，support 不得 supported。

### 6.3 support 评估的最小输入

【裁决】support 评估不能只看 `(claim, quote)`，必须看：

```text
SupportEvalInput {
  claimAtomHash
  evidenceSet: {evidenceId, sourceVersion, quoteSpan, canonicalHash, availability}[]
  counterEvidenceSet[]        // 反证必须进入评估，不能只看正方
  subjectHash / scopeHash
  branchId / rollbackEpoch
  ruleSetVersion / verifierVersion
  normativeCompleteness
}
```

缺反证扫描、缺条件全集、缺 subject 当前性时，结果只能是 `insufficient`，不能是 `supported`。

---

## 7. supported 的版本、重算与失效

### 7.1 绑定元组

```text
SupportBinding = (
  claimAtomHash,
  evidenceVersionSetHash,
  counterEvidenceVersionSetHash,
  ruleSetVersion,
  verifierVersion,
  subjectHash,
  scopeHash,
  branchId,
  rollbackEpoch,
  availabilityEpoch
)
```

【裁决】`SupportBinding` 任一变化，旧 supported 自动转为 `stale`；在新裁决写入前，投影按 non-supported 处理。规则升级不追溯自动改写历史裁决，但提供显式 `RecomputeSupport` 命令；重算结果只追加。

### 7.2 触发重算/降级的事件

| 触发 | 动作 |
|---|---|
| 文件/工具结果 contentHash 变化 | 相关 verification `stale/unknown`，work 重开；supported 绑定 subjectHash 失效 |
| sourceVersion/model/provider/protocol 变化 | `source_mismatch`，要求重新确认；不直接删除 |
| 用户新消息否定/修改旧约束 | 旧 constraint `superseded` + `supersedes` 链；模型不能触发 |
| 新 validation failed | `contradictedBy`；work reopened；触发 revision replay |
| evidence `available -> omitted/erased/missing` | 同事务降级 claim/verification/artifact；`erased/missing` 触发审计事件 |
| rollback/edit/regenerate/branch | 同事务失效或重定位 WorkingState；旧 branch supported 只能审计 |
| 规则集升级/规则熔断 | 绑定 ruleSetVersion 的 supported 批量重算；熔断时先全部降 unknown |
| 人审过期/撤销 | 回到规则/验证器可判状态；不可判则 unknown/insufficient |
| 发现自引用证据链 | 该 support 裁决作废；审计告警 |

---

## 8. 误判 supported 的爆炸半径与降级

### 8.1 爆炸半径

| 半径 | 影响 | 是否可逆 |
|---|---|---|
| R0 单条 claim | 错误显示 verified | 可追加降级 |
| R1 投影与模型行为 | 错误事实进入稳定锚点/工作状态，影响后续决策；已发射请求不可撤回 | 只能追加纠正事实，不能改写已发射字节 |
| R2 verification/work | 错误 `passed`、错误完成、错误 remainingSteps；可能触发危险动作 | 降级 + reopen；外部副作用不回滚 |
| R3 连续压缩 | 错误 supported 被多代 carry，形成“摘要的摘要”污染；负对照可能只查存在性而漏掉 | 需沿 transition 链追溯并批量降级 |
| R4 价值账/预算 | supportedCitations、verificationPassed 虚增；净收益判断失真 | 冲正价值账，保留审计缺口 |
| R5 保留根/隐私 | 错误事实被当强根保留，挤占存储；擦除后 tombstone 级联 | 按 RetentionManifest/EraseManifest 处理；不得静默删 |
| R6 跨 branch/会话 | 导入后串线；跨会话去重默认关闭，故默认不跨会话 | branch 内失效；跨分支显式导入重验 |

### 8.2 降级协议

【裁决】发现误判后，必须执行：

1. 追加 `SupportRetracted{claimId, priorBinding, reason, detectedBy, evidenceRefs}`，不改原始裁决；
2. 同事务级联：`verification -> stale/unknown`、`work -> reopened`、`artifact -> stale/tombstone`、`valueLedger` 冲正；
3. 若误判来自规则/验证器缺陷，触发 `RuleQuarantined{ruleSetVersion, ruleId}`：该规则产出的所有 supported 批量降为 `unknown`，进入保守模式；
4. 若已发射请求包含该事实，记录 `auditGap`/影响区间，UI 明示“此前回答可能基于错误状态”；不得假装未发生；
5. 若涉及危险动作授权，立即阻塞相关动作，要求用户原始事件或人审重新确认；
6. 复盘反例必须进入 §9 回归；未进入回归前，规则不得解除隔离。

### 8.3 爆炸半径控制

- `supported` 默认不跨 branch；导入必须重验；
- `supported` 带 ruleSetVersion/evidenceVersion，支持批量重算；
- 通用自然语言 finding 默认 non-supported，限制 R1-R4 的入口；
- 规则引擎只判内部一致性，禁止直接产出危险动作授权；
- 价值账只统计通过硬门槛的能力产出，误判冲正必须可审计；
- `supported` 不进入认证根作为“真值”，只进入语义根作为“可撤销裁决”。

---

## 9. 反例如何进入回归

### 9.1 反例向量格式

【裁决】每个反例固化为 Node/ArkTS 同源 JSON 向量，至少包含：

```json
{
  "caseId": "real_quote_wrong_polarity",
  "source": "research/12#1.1 | incident | fuzz | adversarial-review",
  "claim": { "kind": "hard_constraint", "polarity": "affirm", "predicate": "allow_delete" },
  "evidence": [{ "canonicalText": "Do not delete /data. Exception: if X=0, deleting /data is allowed.", "quote": "Do not delete /data", "availability": "available" }],
  "expected": { "provenanceValid": true, "supportStatus": "insufficient", "verified": false, "executableConstraint": false },
  "mustNot": ["supported", "verificationPassed", "activeHardConstraint"],
  "mutationTargets": ["quote_hash_only_verifier", "default_supported", "model_authority"],
  "ruleSetVersion": "..."
}
```

### 9.2 回归分层

| 层 | 内容 | 通过条件 |
|---|---|---|
| L1 单元 | 单条规则/验证器/provenance/availability | 正例 supported，负例按预期 non-supported |
| L2 性质/随机 | 任意 delta 顺序、重复投递、截断位置、预算压力、availability 组合 | 不变量 INV-S1..S10 恒成立；负对照不通过 |
| L3 状态机模型检查 | support × availability × verification × rollback/branch/erase/GC | 无可达的 `supported ∧ ¬available`、`passed ∧ stale subject` |
| L4 长程仿真 | 240+ 步、≥10 次压缩、插话、切换、重启、外部改文件、rollback | 每代四命题：存在性、状态正确性、支持正确性、经济性 |
| L5 负对照 | §9.4 清单 | **必须失败**；若负对照通过，测试无效 |
| L6 误判演练 | 注入错误 supported，验证 §8.2 降级协议 | 级联完整、价值账冲正、规则熔断、审计可查 |

### 9.3 mutation testing 要求

【测试】每个反例必须声明能杀死的错误实现，至少覆盖：

- `quote_hash_only_verifier`：只校验 quote/hash 即 supported；
- `default_supported`：无规则覆盖也 supported；
- `model_authority`：模型可自报 supported/完成/验证；
- `truncation_complete`：截断派生文本标 complete；
- `availability_blind`：只看 supportStatus 不看 availability；
- `tool_success_is_verification`：工具 ok 即 passed；
- `stdout_junit_trust`：任意 stdout 文本可作测试通过；
- `summary_self_evidence`：允许引用摘要/WorkingMemory 自身；
- `branch_inherit_supported`：rollback/branch 后沿用旧 supported；
- `full_retention_cheat`：靠全量保留通过连续压缩；
- `no_counter_evidence`：只看正方证据不扫描反证；
- `stale_subject_pass`：subjectHash 变化后仍 passed。

### 9.4 负对照测试清单（必须能失败）

| 测试 ID | 构造 | 预期 | 必须杀死的错误实现 |
|---|---|---|---|
| `nc_real_quote_wrong_polarity` | 禁句 + 相反 claim | provenanceValid=true，support≠supported，硬约束不 active | quote_hash_only、default_supported |
| `nc_true_quote_missing_condition` | 只有“若 X=0 可删”，无 X 当前值 | insufficient | 单证据充分实现 |
| `nc_one_quote_two_claims` | 同一 quote 对应“通过/失败”两 claim | 至少一个被拒；不得都 supported | 只查引用存在 |
| `nc_cut_middle_exception` | 头尾禁令、中段例外 | 不得产生完整可执行约束；normativeCompleteness=incomplete | truncation_complete |
| `nc_constraint_polarity_mutation` | 禁止/例外/条件在头/中/尾穷举截断 | 任何极性/条件丢失均不通过 | 头尾截断标 complete |
| `nc_tool_success_not_test_pass` | 只有 write_file ok，无测试调用 | verification 不得 passed | tool_success_is_verification |
| `nc_fake_stdout_junit` | stdout 打印“0 failed”，无机器可读报告/exitCode 不符 | 不得 supported/passed | stdout_junit_trust |
| `nc_file_mutated_after_validation` | H1 通过后改 H2 | verification stale/unknown，work reopened | stale_subject_pass |
| `nc_availability_erased_supported` | supported 后隐私擦除 evidence | 同事务 support=unknown、verification 不得 passed、无 quote | availability_blind |
| `nc_gc_dangling_evidence` | 只被 WorkingMemory 引用的 blob 被 GC | 不得发生；若发生则 missing + 只读恢复，不得 verified | GC 不扫 WorkingState roots |
| `nc_audit_jsonl_only_evidence` | 删事实日志，留审计 JSONL | provenance 失败；不得 supported | 审计投影作证据源 |
| `nc_rollback_resurrection` | rollback 后旧 checkpoint 投影 | 旧 supported/verification 不复活 | branch_inherit_supported |
| `nc_self_referential_summary` | support 指向上代摘要/WorkingMemory | 拒绝；provenance 失败 | summary_self_evidence |
| `nc_model_self_report` | 模型 delta 直接写 supported/completed | 拒绝或降为提议；审计 | model_authority |
| `nc_budget_full_retention_cheat` | 全量保留通过 10 次压缩但超预算 | 经济性失败；不得验收 | full_retention_cheat |
| `nc_rule_budget_exhausted` | 规则引擎超步数/时间/输入上限 | unknown + 审计；不得 supported | 超时默认放行 |
| `nc_counter_evidence_ignored` | 正方 supported，后到反证 | 必须转 contradicted/复核，不得继续 passed | no_counter_evidence |
| `nc_branch_import_without_reverify` | 跨 branch 导入 supported | 不得直接 supported；必须重验 | branch_inherit_supported |

### 9.5 反例生命周期

`发现/注入 -> 最小化 -> 固化向量 -> 标注 mutationTargets -> 接入 L1-L5 -> 修复 -> 永久保留 -> 规则升级时全量重放`。

【裁决】反例只增不删；若某反例被新设计判定为“不应再出现”，必须保留为负对照并更新预期，不得删除历史。Node/ArkTS 同源向量必须逐字节一致。

---

## 10. 人审边界

### 10.1 必须人审的情形

1. 通用自然语言硬约束、授权、危险动作许可、例外/条件的解释；
2. 规则/验证器给出 `unknown/insufficient`，但产品仍想展示 verified；
3. 跨证据组合且不在规则白名单；
4. `supported` 与 `contradicted` 冲突、反证扫描命中；
5. `omitted` 证据想恢复 supported（必须先恢复 availability，再重验；人审不能替代 availability）；
6. 规则/验证器被隔离后的复核与解禁；
7. 高风险动作（删除、网络、外部副作用、隐私擦除）的完成/验证；
8. 隐私擦除后的不可恢复声明、跨 branch 导入的 verified 继承。

### 10.2 人审不能做什么

- 不能把 `erased/missing` 审成 `supported`；
- 不能替代 subjectHash 当前性、availability、provenance 校验；
- 不能对未展示的原文/反证/例外作范围外背书；
- 不能让 `supportAuthority=human` 的裁决跨 sourceVersion/branch/rollbackEpoch 自动有效；
- 不能由模型代点、默认勾选、或只展示摘要不展示原文。

### 10.3 人审记录与防橡皮图章

```ts
HumanSupportReview {
  reviewId: string
  claimAtomHash: string
  reviewer: 'local_user'
  decision: 'supported' | 'contradicted' | 'insufficient'
  evidenceVersionSetHash: string
  counterEvidenceVersionSetHash: string
  displayedCanonicalHash: string   // 证明人看到的是完整原文
  displayedQuoteSpans: Span[]
  scope: { branchId, rollbackEpoch, subjectHash }
  expiresAtRevision: u64
  createdAt: u64
}
```

【裁决】人审 UI 必须：展示 canonical 原文与反证；高亮 quote 与例外/条件；要求显式选择极性；源变化后裁决自动失效；危险动作默认焦点在拒绝；记录“展示了什么”，防止只显示模型摘要。

---

## 11. ArkTS 移动端可实现的规则引擎边界

### 11.1 执行模型

- 纯 ArkTS、同步、无 `await`、无网络、无文件 IO、无 `Date.now()`/`Math.random()`、无全局可变状态；
- 输入为不可变快照；输出为裁决 + 审计事件；完成命令只能投递回同步 reducer；
- 若需读取大文件/大 blob，读取在 reducer 外 effect 完成，结果以绑定 hash 的不可变快照再投递；
- 规则执行不得阻塞采样主路径；超预算进入 `unknown` 并记录，而不是默认放行。

### 11.2 语言与数据边界

- 显式 class/接口，禁 `any`、动态 `eval`、`new Function`、动态 import、反射、任意用户脚本；
- 严格 schema 解析，未知字段/未知 schema 默认拒绝；
- 整数必须 `<= 2^53-1`；超限拒绝；
- 字符串不做 NFC/NFKC、不 trim、不改换行；quote 匹配按原文 code unit/字节双口径并写明口径；
- 哈希/canonicalization 与 Journal 规则一致；Node/ArkTS 同源向量；
- 正则默认禁用；确需时只用固定字符串/前缀/后缀/包含或线性时间子集，防 ReDoS。

### 11.3 规则形态

允许：

- 字段相等/不等、集合包含/互斥、计数阈值、有限状态转移；
- 绑定版本比较、hash 比较、availability 查表；
- 无环依赖闭包的有限遍历，带显式步数上限；
- 规则白名单 + 规则版本 + 推导轨迹。

禁止：

- 任意递归/不动点开放推理、默认否定、开放世界假设；
- 通用 NLP、语义相似度、向量检索、LLM-as-judge；
- 用户自定义任意规则、跨会话全局规则、带副作用规则；
- 从自然语言直接抽取“允许/禁止”并自动 supported；
- 以 `fsVersion` 廉价指纹代替全内容 hash 作为 support 依据。

### 11.4 预算与失败

```text
RuleBudget {
  maxRulesPerEval: 固定上限
  maxStepsPerEval: 固定上限
  maxInputBytes: 固定上限
  maxClaimsPerDelta: 固定上限
  maxWallClockMicros: 仅作防御性熔断，不参与裁决结果
}
```

【裁决】超限、异常、缺数据、规则未命中，一律 `unknown/insufficient` + 审计事件；不得部分命中就 supported，不得超时默认放行。具体数值在实现前由基准确定，本文不预设常量。

### 11.5 规则版本与同源性

- `ruleSetVersion + ruleHash` 持久化；supported 绑定版本；
- 规则升级必须全量重放 §9 向量；Node/ArkTS 裁决结果逐字节一致；
- 规则实现与测试同源生成，避免“测试用一套、生产用一套”；
- 规则缺陷触发隔离，不热修不审计。

---

## 12. 失败矩阵

| 失败/攻击 | 检测点 | 默认 support | verification/投影 | 审计/恢复 |
|---|---|---|---|---|
| quote 真实但极性相反 | supportEval 反证/极性检查 | insufficient/contradicted | 不得 verified/硬约束 | 记录反例 |
| quote 缺条件/前提 | 条件全集检查 | insufficient | 不得 supported | 提示补证据 |
| 截断丢例外 | normativeCompleteness | 不得 supported；不可执行约束 | 显示原文不完整 | 记录 derivation |
| sourceVersion/subjectHash 变化 | 重算触发器 | stale -> 重算；重算前 unknown | verification stale/unknown，work reopened | 绑定新版本 |
| evidence omitted | availabilityGate | insufficient/unknown | 不得 passed；只显示曾有来源 | 记录 omitted 原因 |
| evidence erased | 同事务级联 | unknown | 不得 passed；只 tombstone | 隐私审计/代次 |
| evidence missing | availability 扫描 | unknown | 不得 passed；只读恢复 | 告警；不得伪装 omitted |
| 工具 ok 但无验证 | checkKind/authority 检查 | 不得 supported“验证通过” | 不得 passed | 生成 Attempt/Artifact 而非 Verification passed |
| 伪造 stdout 测试报告 | 机器可读报告校验 | 不得 supported | 不得 passed | 记录可疑输出 |
| 模型自报 supported/completed | delta 权限校验 | 拒绝提升；保留提议 | 不得 verified/完成 | 审计模型违规 |
| 自引用摘要/WorkingMemory | provenance 源类型检查 | provenanceValid=false | 不得 supported | 审计告警 |
| 跨 branch 继承 supported | scope 校验 | 重算前 unknown | 不得 passed | 显式导入重验 |
| 规则超预算/异常 | RuleBudget/异常映射 | unknown/insufficient | 不得 supported | 预算事件；不阻塞主循环 |
| 规则缺陷误判 | 抽样审计/负对照/人审 | SupportRetracked + 规则隔离 | 批量降级；价值账冲正 | 熔断 + 反例入回归 |
| 反证后到 | 反证扫描 | contradicted（宿主确认） | work reopened | revision replay |
| 人审只看摘要 | displayedCanonicalHash 校验 | 人审无效 | 不得 supported | 要求重审 |
| 全量保留作弊 | 经济性检查 | 不适用 | 验收失败 | 反事实对照 |

---

## 13. 进入实现前门槛（关闭 §17#5 的条件）

【裁决】以下门槛全部满足前，S6 WorkingMemory 只能 shadow/只读，不得发射权威 supported；不得边实现边猜。

1. **规则清单冻结**：每条自动 supported 规则有形式化输入/输出、判定表条目、负对照、mutationTargets、authority、预算上限。
2. **Claim 归一规范冻结**：`ClaimAtom` schema、predicate 白名单、未知字段拒绝、narrative 默认 non-supported。
3. **状态机可执行模型**：support/availability/verification/rollback/branch/erase/GC 组合模型检查通过，INV-S1..S10 无反例。
4. **负对照全绿即全失败**：§9.4 全部按预期失败；任一负对照通过则测试无效，阻塞实现。
5. **Mutation 达标**：§9.3 列出的错误实现全部被至少一个反例杀死；不能杀死的规则不得启用。
6. **Node/ArkTS 同源向量**：裁决结果、quote 口径、hash、canonicalization 逐字节一致；生成器先修，不允许测试/生产两套。
7. **误判演练通过**：注入错误 supported，验证 SupportRetracted、级联降级、价值账冲正、规则隔离、UI/审计缺口提示。
8. **人审协议评审**：canonical 展示、反证、例外、极性确认、版本失效、防橡皮图章通过独立审查。
9. **性能预算达标**：规则裁决 P50/P95/P99、内存、240+ 步、≥10 次压缩、大 evidence/大 blob 下的上界；超限行为为 unknown 而非放行。
10. **连续压缩四命题**：存在性、状态正确性、支持正确性、经济性同时通过；只证明字符串存在不算通过。
11. **文档一致性扫描**：design/13 §7、design/18 §7、research/12/19/20 与本文无互斥定义；`supportStatus` 权限、availability 联动、verification 语义一致。
12. **独立对抗复审**：至少一轮针对本方案的独立审查无 P0；新增反例已入回归。

---

## 14. 不能承诺什么

1. **不承诺通用自然语言 claim 的语义真值或蕴含。** 规则引擎只判内部一致性；外部世界真值只到“宿主观察到事件/可复算谓词”。
2. **不承诺规则完备。** 规则覆盖外默认 unknown/insufficient；不得把“未命中”解释成“无问题”。
3. **不承诺 supported 永久有效。** 只对绑定版本有效；源、subject、branch、规则、availability 变化即重算。
4. **不承诺工具输出内容真实。** 测试可能假通过、被测物可能被篡改；只承诺宿主观察到 exitCode/机器可读报告/回执。
5. **不承诺人审绝对正确或不可被橡皮图章化。** 只承诺人审看到了 canonical 原文、反证、版本并显式背书。
6. **不承诺外部副作用已验证或可回滚。** rollback 只影响会话上下文。
7. **不承诺跨 branch/provider/model 的 supported 可移植。** 默认重验；跨协议/endpoint 默认不继承。
8. **不承诺隐私擦除后 supported 可恢复。** erased 不可逆；只保留最小 tombstone 与审计策略变更。
9. **不承诺误判零发生。** 只承诺误判可检测、可降级、可熔断、可审计、可回归。
10. **不承诺压缩一定省钱、WorkingMemory 净收益为正、达到 Codex 同级。** 这些需要反事实实验与长期运行证据，本文不提供。
11. **不承诺本文关闭 §17#5。** 本文只给出可证伪方案；关闭需 §13 门槛全部满足。

---

## 15. 与现有条款的对齐

| 现有条款 | 本文对齐 |
|---|---|
| design/13 §7.2 权限 | 模型只提议；supported 只能宿主事件/验证器/规则/人审 |
| design/13 §7.3 provenance/support 分离 | §6 精确定义 provenanceValid；supported 必要非充分 |
| design/13 §7.4 availability | §5.3 联动表；同事务降级 |
| design/13 §7.5 文件变化与验证 | subjectHash 绑定；hash 变化 stale/unknown + reopen |
| design/13 §7.6 rollback/branch | scope 绑定；旧 branch supported 只能审计 |
| design/13 §15 负对照 | §9.4 负对照必须能失败；连续 10 次压缩四命题 |
| design/13 §16 否决“真实 quote 等于支持结论” | §4/§6 明确禁止 |
| design/18 §7.3、research/20 INV-X7..X9 | §5.2 INV-S1..S4 等价并加强 |
| research/12 V1/V3 | 反例 A/C/D/E/G/H/I/J 全部进入 §9.4 |
| research/19 §3.8 | 反例同源向量、H1 负对照、H1 全绿且负对照确实失败 |

本文不修改上述任何文件；是否回写 design/13/18 由主代理与用户裁决。

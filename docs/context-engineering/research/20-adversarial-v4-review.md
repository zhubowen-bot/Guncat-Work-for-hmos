# 20 — v4 交叉对抗审查：四个组合反例与修订条款

时间：2026-12-30 UTC
性质：只读对抗设计；不修改仓库、不实现、不构建。
历史审查对象：`design/18-coherent-v4-architecture.md` 与当时的 research/13–17。
当前效力对象：`design/13-coherent-v4-architecture.md` 与 research/13–22。
结论：v4 主干成立，但以下四个交叉点必须补成硬规则，否则实现时会在屏障、水位、证据有效性、保留授权四处出系统级错误。
回写状态：本文 P0/P1 已于 2026-12-30 回写 `design/13`，并补入 `INV-X1..X12`；这不是实现或复审通过，第二轮独立对抗审查仍必须确认组合闭合。

---

## P0-1：DeliveryUnknown × 工具屏障

### 反例

1. 常规请求 R 已发送，覆盖到 `sampledThrough=10`。
2. 模型响应 A 到达，包含 tool call C；响应事务已提交，A 推进 `sampledThrough`。
3. 工具 C 开始执行，批次 open。
4. 用户插话 U accepted。
5. 工具 C 的执行进程崩溃/结果未知，恢复为 `ToolOutcomeUnknown`。
6. 同时，下一次常规采样请求 R2 的 `SamplingIntent` 已提交且可能已发送，响应未记录，恢复为 `DeliveryUnknown`。

此时若只写“open batch 禁止采样”“DeliveryUnknown 禁止自动重发”，系统会停在两个状态都未决。更危险的是实现者可能为了“恢复继续”而先封口工具、再自动重发 R2，导致重复投递或重复外部副作用。

### 裁决

1. **DeliveryUnknown 与 ToolOutcomeUnknown 分域**：前者是模型请求投递未知，后者是工具副作用未知。二者都阻塞常规采样，但解除条件不同。
2. **工具批次封口不等于采样准入**：即使所有 call 都有 terminal result（含 aborted/unknown），只要存在未裁决 `DeliveryUnknown`，`PrepareSampling` 仍必须阻塞。
3. **DeliveryUnknown 期间禁止自动重发，也禁止自动推进工具批次状态**：工具回执可以继续独立提交；但不得由“为了继续”而把未知工具标成成功/失败。
4. **用户裁决顺序**：先裁决 DeliveryUnknown（重试/放弃/人工确认），再裁决 ToolOutcomeUnknown；若工具结果会影响是否重试模型请求，UI 必须串联展示，不得让用户在不知情下连点。
5. **取消语义**：`CancelRun` 若发生在请求可能已发之后，产生 `CancelledUnknown`；同时工具批次按取消规则封口。两者都未决时，不开放新常规采样。
6. **safeCut**：不得跨越 DeliveryUnknown 覆盖的输入，也不得跨越 open batch；二者同时存在时取更保守边界。

### 新增不变量

- `INV-X1`：存在未裁决 DeliveryUnknown/CancelledUnknown 时，禁止任何常规采样，无论工具批次是否已封口。
- `INV-X2`：工具批次 terminal 不推出 CanSample；CanSample 是合取条件。
- `INV-X3`：恢复流程不得为了解除一个未知而自动制造另一个未知。

---

## P0-2：rollback × sampledThrough

### 反例

1. 旧 branch 上 `sampledThrough=100`。
2. rollback 到第 50 个真实用户轮次，当前 branch `visibleHistoryThrough=40`。
3. 新 branch 继续追加到 `historySequence=60`。
4. 若实现者用 `sampledThrough=100` 判断“60 之前都已投递”，可能把新 branch 的 41–60 当成已投递；若回退 `sampledThrough=40`，又可能把旧 branch 已投递输入重新物化。

### 裁决
+
+1. **sampledThrough 是“投递事实”水位，不是 branch 可见性水位；它只增不减，且不参与新 branch 的覆盖判定。**
+2. 新 branch 的投递证明必须按 branch 维度记录：`BranchDeliveryState{branchId, lineageId, materializedThrough, sampledCoverage[]}`。旧 branch 的 sampledThrough 只作审计事实。
+3. `InputSampled` 必须带 `branchId/lineageId/projectionEpoch`；旧 branch 的响应不能推进新 branch 的投递证明。
+4. 新 branch 的 `sampledThrough` 语义改为“该 branch 上成功常规响应覆盖的连续前缀”；跨 branch 比较时只能比较事实，不得继承数值。
+5. `reDeliveryForbidden` 按 inputId 全局生效：旧 branch 已 sampled 的输入，即使用户带到新 branch，也必须创建新 inputId，不得复用旧投递证明。
+6. `visibleHistoryThrough` 只能由 branch 投影推进/回退；`sampledThrough` 只能由成功常规响应推进。
+
+### 新增不变量
+
+- `INV-X4`：投递证明按 branch 命名空间；旧 branch 响应不推进新 branch。
+- `INV-X5`：rollback 不改变任何 branch 的 sampledThrough；只改变 visibleHistoryThrough。
+- `INV-X6`：同一 inputId 全局禁止重复投递；用户重新发送必须新 inputId。
+
+---
+
+## P0-3：WorkingMemory support × availability
+
+### 反例
+
+一条 finding：
+
+```text
+provenanceValid = true
+supportStatus = supported
+evidence.availability = erased
+verification = passed
+```
+
+若投影只渲染 `supportStatus` 和 verification，模型会继续把已擦除证据支持的结论当已验证事实。更糟的是，隐私擦除只删了 quote，却没把 claim 降级。
+
+### 裁决
+
+1. **availability 是 supportStatus 的前置约束**：
+
+| availability | 允许的 supportStatus | verification |
+|---|---|---|
+| available | supported/contradicted/insufficient/unknown | 可 passed，但需 support=supported |
+| omitted | insufficient/unknown（保留 locator/originalHash 时可显示“曾支持”） | 不得 passed |
+| erased | unknown（或 contradicted 若有独立反证） | 不得 passed |
+| missing | unknown | 不得 passed，且触发只读恢复 |
+
+2. `supportStatus=supported` 必须蕴含 `provenanceValid=true` 且 `availability=available`；否则是状态机错误，不是展示问题。
+3. `available -> omitted/erased/missing` 的事务必须同事务降级所有依赖 claim/verification/artifact；不得只改 evidence 状态。
+4. `omitted` 若保留 locator/originalHash，只能渲染“曾有来源，当前不可见”，不能渲染成可执行硬约束或已验证结论。
+5. WorkingMemory 投影必须把 availability 作为渲染输入；UI/模型上下文都不得省略。
+
+### 新增不变量
+
+- `INV-X7`：supported ⇒ provenanceValid ∧ available。
+- `INV-X8`：verification=passed ⇒ 所有必需 evidence available ∧ support=supported。
+- `INV-X9`：availability 降级与 claim/verification 降级同事务。
+
+---
+
+## P1-4：RetentionManifest × 审计 × 隐私
+
+### 反例 A：清单后继争用
+
+`planRetention` 要求清单事务是 `H` 的直接后继。与此同时，审计投影回执、EraseManifest(prepared) 都可能需要提交。若它们插入到 H 与清单之间，清单不再是直接后继，只能重算；高并发下可能反复失败。
+
+### 裁决 A
+
+1. **RetentionManifest 的“直接后继”是相对于其 closure 计算屏障 H 的逻辑后继，不是物理上不能有任何事务插入。** 但若 H 之后有任何事务改变了根集合或引用，清单必须作废并重算。
+2. 为减少争用，sequencer 提供 `sealRetentionBarrier()`：在同一同步 reducer 段内冻结根集合、计算 closure、构造清单并入队；其他事务只能排在清单之后。
+3. 审计回执、EraseManifest、普通 append 都可以在清单前提交；它们会推进 H，清单基于新的 H 重算。若在屏障后到达，排到清单后。
+4. 清单提交后，审计回执若引用被退役对象，必须只引用仍在闭包内的对象；否则先重建清单。
+
+### 反例 B：强审计与隐私擦除互相死锁
+
+强审计要求 `seq > appliedAuditSeq` 的事实是强根；隐私擦除要求删除旧代次明文。若审计投影尚未覆盖旧代次，擦除无法推进；若擦除先删，审计永久缺口。
+
+### 裁决 B
+
+1. **隐私擦除是审计策略的显式变更，不是普通保留操作。** EraseManifest 必须同时声明 `auditPolicyAfterErase`。
+2. 选择性擦除时，被擦除范围对应的审计承诺转为 `erased_tombstone`；未被擦除范围的强审计根保持不变。
+3. 擦除 prepared 提交后，旧代次审计投影可以停止；但必须在 EraseManifest 中记录 `auditGap{fromSeq,toSeq,reason:'privacy_erase',eraseId}`，且 UI 明示。
+4. 若产品要求“擦除后仍完整审计”，则必须先完成审计投影并验证，再进入擦除；否则进入只读，不能静默删。
+5. 完整会话擦除：审计随会话一起删除，只保留最小 tombstone；不存在“会话没了但审计强根还在”的状态。
+
+### 反例 C：清单与擦除代次切换
+
+清单基于旧代次 H；擦除切换到新代次。旧清单不能授权新代次删除，新代次 baseline 必须自带新清单。
+
+### 裁决 C
+
+1. `RetentionManifest` 绑定 `journalGeneration`；代次切换后旧清单只作审计，不授权新代次删除。
+2. 新代次 baseline 必须包含新 `RetentionManifest` 或显式继承可验证的 closure；否则新代次只读，禁止 GC/截断。
+3. 擦除完成后，旧代次对象按 EraseManifest 删除，不按普通 RetentionManifest 删除；两者授权域不混用。
+
+### 新增不变量
+
+- `INV-X10`：RetentionManifest 的 closure 屏障内根集合不变；屏障后事务若改根，清单作废重算。
+- `INV-X11`：隐私擦除必须显式裁决审计承诺；不得在强审计默认下静默留下缺口。
+- `INV-X12`：RetentionManifest 绑定 journalGeneration；跨代次不授权删除。
+
+---
+
## 对 design/13 的回写状态

1. §5.4.1 已增加 `INV-X1..X3` 与 DeliveryUnknown/ToolOutcomeUnknown 分域。
2. §4.3 已增加 branch 级投递命名空间与 `INV-X4..X6`。
3. §7.4 已增加 availability 前置约束表与 `INV-X7..X9`。
4. §10.2/§10.8 已增加清单屏障、审计策略变更、代次绑定与 `INV-X10..X12`。

这些修订不改变 v4 主干，只把交叉处从“各自成立”补成“组合成立”。是否真正组合成立，由 `research/23-adversarial-v4-round2.md` 独立复审，不以本文自述为准。

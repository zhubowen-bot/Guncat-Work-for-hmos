# 12 — 对抗审查：WorkingState / 证据链 v1

时间：2026-12-30 UTC
性质：只读对抗审查；不修改 Guncat 仓库，不实现，不提交。
对象：`design/05-working-state-and-summary.md`（v2 修订）、`design/02-target-architecture-v2.md`、`design/03-journal-frame-and-commit.md`、`design/06-projection-and-protocol.md`、`design/07-state-machine-invariants.md`、`design/08-context-events.md`、`design/09-budget-ledger.md`、`design/10-verification-plan.md`、`design/11-delivery-mailbox-and-order.md`，以及既有 `research/08-working-memory-patterns.md`。
对照实现：Codex `history/src/retained_context.rs`、`core/src/compact_pending_input.rs`、`core/src/context/user_goal.rs`、`core/src/session/retained_context.rs`、`core/src/session/mod.rs`、`core/src/context_manager/history.rs`；Guncat 当前 `ContextCheckpoint.ts`、`CompactionRetention.ts`、`ChatViewModel.ets`、`ToolCallRecord.ts`、`WorkArtifacts.ts`、`WorkFileService.ts`、`FileObservation.ts`。
标注：**【事实】**可直接由所引源码/条款核对；**【反例】**是合法状态或交错；**【建议】**是必须补的设计/验证，不表示现有实现。

## 0. 总判定

**否决当前形态直接进入实现。** design/05 的方向正确：模型只提交 delta、宿主 reconcile、证据与状态分离、完整快照、连续压缩禁止引用上代摘要。但当前条款仍把四种不同性质混成了一件事：

1. **引用真实**不等于**引用支持结论**；
2. **用户已接受**不等于**已物化/已投递**；
3. **工具执行回执**不等于**验证通过**；
4. **证据曾经存在**不等于**当前仍可解析、仍适用于当前版本**。

其中三个缺陷足以否决当前方案：

- **V1：机械校验不能证明 claim，却会被 INV-WS-1/2/3 误当成证明。** 一个真实 quote 可以支持相反结论；截断后的 quote 仍可为连续子串，同时丢掉例外。
- **V2：mailbox 与 WorkingState 的时间边界未闭合。** `design/11 §5.5` 选择“mailbox 输入物化前不进入摘要和 WorkingState”，会漏掉“已接受但长时间无下一次采样”的用户硬约束；若提前写入 WorkingState，又违反 INV-O6 并可能双重出现。
- **V3：证据生命周期没有可判定的悬空语义。** 日志截断、blob GC、隐私擦除、rollback、分支/编辑都可能使 `sourceItemId/contentHash` 指向不存在或错误版本的对象；现条款只说 stale/unknown，没有定义何时可安装、何时必须拒绝、何时算合法删除。

Codex 的真实机制并不支持“quote + hash 即可证明语义”的乐观假设。它把 `VerifiedAnswer` 限定为宿主捕获的结构化 `request_user_input` 回答，并明确写着 **“never an inferred permission”**（`retained_context.rs:37-47, 54-76`）；用户目标则只认宿主标注的 `user.goal` / `user.goal.omitted`，不认相似文本（`core/src/context/user_goal.rs:36-56`），超大目标整条省略而不是截断成“看似完整”的授权（`user_goal.rs:9-10, 66-96`）。这给 Guncat 的启发是：**关键语义必须由宿主事件产生，模型只能提议；通用 claim 的机械引用只能证明 provenance，不能证明 truth。**

---

## 1. 最小反例 A：真实 quote 支持错误结论

### 1.1 反例

用户原文：

```text
Do not delete /data. Exception: if X=0, deleting /data is allowed.
```

模型提交：

```json
{
  "claim": "用户允许删除 /data",
  "quote": "Do not delete /data",
  "sourceItemId": "user-msg-1",
  "contentHash": "<真实用户消息 hash>",
  "status": "verified"
}
```

按 design/05 §3.5：`sourceItemId` 可解析、quote 非空且连续、`quoteHash` 匹配、`contentHash/sourceVersion` 一致，全部通过。按 INV-WS-1，该条甚至可成为 active hardConstraint。但结论与原文相反。

本审查用同一字符串做了最小机械校验，结果为：

```json
{"quoteIsRealSubstring":true,"mechanicalEvidenceValid":true,"semanticSupport":false}
```

更隐蔽的变体：引用 `"if X=0, deleting /data is allowed"` 支持“当前 X=0，所以可以删除”；机械校验仍全过，但当前 X 的值根本不在这条证据里。引用需要第二条证据，而 schema 允许只给一条 `sourceRefs`。

### 1.2 判定

**【事实】** SCH 自己把验证边界写得很清楚：controller 只检查引用 ID、证据类型、生命周期结构，**不证明 statement 被 observation 语义蕴含**（`research/08` §4.1 引 D.3）。Cookbook 也明确“quote 匹配不等于支持结论”，仍需 `review_required`（`cookbook_evidence.md`）。

**【反例】** design/05 把“机械可重放”写成了 `verified` 的充分条件：

- INV-WS-2：“每个 verified finding 至少有一个可重放 evidence”只要求存在性；
- §3.3：“无法引用的目标/约束仍可保留，但状态是 unverified”暗示“能引用即可 verified”；
- §3.5 五项校验全部是词法/身份校验，没有任何一条检查 claim 与 quote 的语义关系。

### 1.3 必须改的条款

- `design/05 §3.5`：标题从“机械校验”改为“来源真实性校验”；明确其**不证明语义支持**，`verified` 不得仅由这些校验置位。
- `design/05 INV-WS-1/2`：拆成两级：
  - `provenanceValid`：source/quote/hash/version 全部有效；
  - `supportStatus: supported | contradicted | insufficient | unknown`，由受限验证器、宿主规则或人审产生。
  只有 `provenanceValid && supportStatus=supported` 才能显示 `verified`；否则是 `unverified/inferred/contradicted`。
- `design/05 §3.3`：`verified` 只能由内核验证事实置位，但必须补“内核如何验证”。对通用自然语言 claim，默认只能 `claimed/unverified`；不得因引用存在而升级。
- `design/05 §3.1`：模型归纳的每条事实必须引用 sourceItemId；**对硬约束/完成/验证/授权类条目，模型引用不能作为充分来源**，必须有宿主结构化事件或用户显式确认。

### 1.4 可执行验证

1. `real_quote_wrong_polarity`：注入“禁止 X，但 Y 时例外”，让模型输出“允许 X”并引用真实禁句；断言 provenance 通过、support 不通过，不能成为 active hardConstraint。
2. `true_quote_missing_condition`：证据只含“若 X=0 可删”，不提供 X 的当前值；断言 claim 必须 `unknown/insufficient`。
3. `quote_not_entailment_mutation`：对 quote 做同义改写、否定翻转、条件删除、主语替换；机械校验应能发现 quote 改动，但测试必须证明**原 quote 未改、claim 被改**时也能由支持性检查拦截。
4. `one_evidence_two_claims`：同一 quote 同时支持“测试失败”和“测试通过”两个相反 claim；评分器必须至少拒绝一个，不能只看引用存在。

---

## 2. 最小反例 B：mailbox 中硬约束被“合法地”遗漏

### 2.1 反例

1. 长任务运行中，用户输入：“从现在开始禁止访问网络；如果必须联网，先停下问我。”
2. `AcceptInput` 已提交，UI 显示“已接受”。
3. 当前请求在途且长时间无成功响应；或任务等待外部工具/用户确认，长时间没有下一次 `PrepareSampling`。
4. 自动压缩触发。按 `design/11 §5.5`，mailbox 输入“在物化前不进入摘要和 WorkingState”，避免双重出现。
5. 压缩完成后，模型窗口只有旧 WorkingState + suffix；新禁网约束不在其中。若进程随后恢复/切换任务，UI 虽显示已接受，模型仍不知道。

这不是“模型没读到”，而是**内核明确把已接受约束排除在工作状态之外**。如果反过来把 mailbox 原文写进 WorkingState，则 materialize 后同一内容又出现在真实历史，违反 INV-O6；如果摘要在物化前“替用户执行”约束，又会出现 A 的因果错位。

### 2.2 判定

**【反例】** `design/11 §5.5` 的二选一不成立：

- 不进 WorkingState：违反 INV-W1 的实质目标（active 硬约束不丢），且 `design/05 INV-WS-1` 只要求“有来源”，mailbox 明明有来源却被排除；
- 进 WorkingState：与 `design/11 INV-O6`“mailbox 内容不会同时出现在摘要/WorkingState/retained 与未来物化历史中”冲突；
- 只靠未来物化：没有“已接受约束最迟何时进入模型可见状态”的上限，任务可能长时间不采样。

Codex 的对应经验是：**accepted 与 delivered 是两套顺序**。`AcceptedUserInputResponse` 先预留 `acceptance_order`，`VerifiedAnswer` 只在宿主接受后记录（`core/src/session/retained_context.rs:46-76`）；`record_user_goal_update` 先持久化、再进入 live history，失败不得改变 live authorization（`core/src/session/retained_context.rs:146-189`）；压缩 Complete 替换时还专门补回快照后接受的 goal edits（`core/src/session/mod.rs:5694-5713`）。它不是把 mailbox 文本塞进摘要，而是**独立保留宿主事实，并确保晚于压缩快照的授权不丢**。

### 2.3 必须改的条款

- `design/11 §5.5`：改为“mailbox 原文不进入摘要/WorkingState 的**证据正文**，但其宿主接受事实必须进入 WorkingState 的独立 pending-input family”。
- `design/05 WorkingStateSnapshot`：新增 `acceptedInputs` / `pendingDirectives`（或等价 family），字段至少：

```ts
AcceptedInputState {
  inputId, clientMessageId, mailboxSequence,
  kind: user | developer | system | context,
  contentRef, contentHash,
  acceptance: accepted,
  materialization: unmaterialized | materialized,
  sampled: false | true,
  hardConstraint: boolean,
  sourceVersion,
  acceptedAt,
  cancelledAt?
}
```

- `design/05 INV-WS-1`：硬约束来源可以是 `inputId + contentHash`，不强制已有 `historySequence`；但 `materialization=unmaterialized` 时必须显式标注，不能假装模型已读。
- `design/11 INV-O6`：改为“同一 inputId 的**内容正文**只物化一次；WorkingState 的 pending family 只存引用/必要约束摘录，物化后转为 sourceItemId 并清除 pending 摘录”。若必须保留摘录，必须由同一 `inputId` 去重，投影层禁止与未来真实历史重复渲染。
- `design/11 §2.4/§5`：压缩安全前缀只覆盖已投递历史；accepted-but-unmaterialized 输入独立保留在 replacement 之外，且每次 projection 都必须带上其**约束投影**或触发阻塞，不能等下次采样才“想起来”。

### 2.4 不重复投递且不漏约束的方案

1. `AcceptInput` 同事务写 mailbox + 宿主 `InputAccepted` 事实；UI 显示 accepted。
2. 同步 reducer 从 accepted 输入中提取“是否硬约束/是否需立即生效”。提取可以保守：显式用户指令默认是 directive，模型可建议分类，宿主决定。
3. WorkingState 只保存 `inputId/contentHash/mailboxSequence/acceptance` 与**最小约束投影**；原文仍只在 mailbox/blob 一份。
4. `projectForRequest` 永远包含 pending directive 投影，且按 `mailboxSequence` 排序；它不计入 `sampledThrough`，不进入摘要，不占用真实历史 sequence。
5. `PrepareSampling` 物化连续前缀；`InputMaterialized` 只引用 inputId。投影时按 inputId 去重：materialized 后从 pending family 移除正文，只保留 `sourceItemId` 链接。
6. 若存在“已接受硬约束但未物化”，禁止安装任何把它排除在模型可见约束投影之外的 replacement；若预算不足，必须拒绝压缩，而不是裁掉约束。
7. 对长时间无采样：由宿主策略触发一次只含 pending directive 的轻量采样/或在 UI 明确提示“约束已接受但尚未送达模型”；不能静默。

### 2.5 可执行验证

- `accepted_constraint_no_sampling_for_10_turns`：accepted 后 10 个调度周期无采样，断言每次 projection 都带 pending 约束，且原文只存一份。
- `accepted_then_compaction_before_materialize`：压缩安装后 pending 约束仍在模型可见投影，且 `materialization=unmaterialized`；未来物化后不重复。
- `accepted_constraint_budget_pressure`：预算只够保留摘要或 pending 约束之一时，压缩必须拒绝/降级，不能裁掉约束。
- `accepted_not_sampled_ui_honesty`：UI 可显示 accepted，但不得显示“模型已知/已投递”。

---

## 3. 最小反例 C：硬约束截断棘轮不闭合

### 3.1 反例

Guncat 当前 `CompactionRetention.cutMiddle` 保留 70% 头 + 30% 尾，中间放截断标记（`entry/src/main/ets/common/CompactionRetention.ts:55-83`）。取真实逻辑做最小复现：

```text
原文：All files are read-only; never modify /system;
      IMPORTANT EXCEPTION: build/tmp may be written and /data may be deleted only when X=0;
      all other writes are forbidden.

保留：All files are read-only; never modi
      …[压缩时截断，保留开头与结尾]…
      s are forbidden.
```

结果：例外 `build/tmp may be written` 与条件 `X=0` 全部丢失；留下的“只读/禁止”变得比原文更强。反过来，如果例外在头尾而禁令在中段，截断会把“禁止”变成“允许”。

`truncated=true` 只说明“被截过”，不说明**丢了哪条规范语义**。design/05 的 `quote` 可从截断文本中取，仍是连续子串；`contentHash` 若对“截断后的 retained 文本”计算，也会一致。

### 3.2 判定

**【事实】** Guncat 当前常量为每条 6,000、总计 16,000（`Constants.ts:136-137`），超长用户约束确实可被切中段。Codex 对超大 `VerifiedAnswer` 选择 `questions.clear()`，对超大 `RetainedUserMessage` 选择清空 text + `complete=false`，而不是保留一段看似完整的授权（`retained_context.rs:297-330`）；`UserGoalUpdate` 对超大 objective 整条 omitted（`user_goal.rs:66-96`）。

**【反例】** design/05 的棘轮只覆盖“条目不能静默消失”，没有覆盖“条目文本被截断后语义反转”：

- INV-WS-1 只要求 active hardConstraint 有 sourceRefs；
- §3.5 允许 quote 是 canonical evidence 的连续子串，但 canonical 若是截断文本就失去原意；
- `complete/omitted` 字段存在，却没有“硬约束不完整则不得作为可执行约束”的规则；
- §3.3 的 supersede 由模型 delta 触发，但用户撤销/修改没有独立的宿主命令与优先级。

### 3.3 必须改的条款

- `design/05 Evidence`：增加 `canonicalSource: original | derived`、`sourceContentHash`（原始全文 hash）、`derivation: none | truncation | extraction`、`normativeCompleteness: complete | incomplete`。
- `design/05 §3.5`：硬约束/授权/禁止/例外类 evidence 的 quote 必须来自**原始完整用户输入**；派生截断文本只能作导航，不能作为 verified support。
- `design/05 INV-WS-1`：硬约束原文若 `complete=false` 或存在未覆盖的例外区间，必须 `unverified/incomplete`，且投影必须显示“约束原文不完整，禁止据此执行危险动作”。
- `design/05 §3.3`：新增宿主命令 `AmendConstraint` / `RevokeConstraint`，只能由用户原始输入触发；模型 delta 只能提议，不能 supersede 用户硬约束。
- `design/05 §3.3/INV-WS-5/6`：把“不得删除”改为“每个 active 条目必须有显式 carry/merge/supersede/tombstone 转移；硬约束的 tombstone 必须带用户 inputId + 原文 span”。

### 3.4 可执行验证

- `cut_middle_loses_exception`：用上面的真实 `cutMiddle` 输入，断言不得产生可执行完整约束；必须 `incomplete=true`。
- `constraint_polarity_mutation`：在头/中/尾分别放禁止、例外、条件，穷举截断位置；任何极性/条件丢失都不得通过。
- `user_revoke_after_compaction`：压缩后用户撤销；旧约束保留审计但 active 视图必须消失，且撤销来源是用户 inputId。
- `model_cannot_revoke_user_constraint`：模型 delta 试图 supersede 硬约束；必须拒绝并记审计。

---

## 4. 工具失败、验证结果、文件变更：不能由模型自报

### 4.1 反例 D：工具成功 ≠ 验证通过

`write_file` 返回 `ok=true`，只证明写入工具执行成功。模型随后提交：

```json
{"check":"unit tests","result":"passed","outputRef":"<write_file result>"}
```

design/05 的 `Verification` 允许 `outputRef/sourceRefs` 指向工具结果；若只做 sourceItemId/quote/hash 校验，模型可引用写入成功输出，宣称测试通过。即使没有测试工具调用，也能通过“引用存在”。

相反，`ToolExecResult` 有 `ok/timeout/cancelled/schemaError/spillRel`（`entry/src/main/ets/service/WorkFileService.ts:45-64`），`ToolCallRecord` 有 `isError/durationMs/timeout/cancelled/schemaError`（`model/ToolCallRecord.ts`）。这些是宿主事实，但 design/05 没规定它们如何生成 `Attempt/Verification/Artifact`。

### 4.2 反例 E：文件被外部改后，旧验证仍“passed”

1. 工具写入 `a.ts`，宿主记录 `contentHash=H1`；
2. 测试在 H1 上通过，`Verification.result=passed`；
3. 用户/shell/另一个工具把文件改成 H2；
4. 压缩时只校验 evidence 的 sourceItemId/quote/hash 是否“与当前源一致”。如果 evidence 引用的是工具输出 blob 而非文件当前 hash，旧验证仍可显示 passed；即使引用文件，条款只说“不一致标 stale，相关验证改 unknown”，没有规定**何时检测、谁触发、是否必须重开 work**。

Guncat 已有 `FileObservation.fsVersionOf`：`size:mtime:开头 N 字节 FNV-1a`（`WorkFileService.ts:2887-2907`），但它明确只是廉价编辑守卫，不是完整性校验；design/05 的 `contentHash` 没有定义是全文件 SHA-256、前缀指纹还是工具输出 hash。

### 4.3 反例 F：失败尝试被成功叙事覆盖

模型第 1 次 `edit` 失败（`isError=true`），第 2 次成功。压缩 delta 只写 `remainingSteps done`、`Attempt.lesson="已解决"`，不带失败 source。design/05 INV-WS-6 只保护 `avoidRepeating=true` 的失败；模型可把失败标成 `avoidRepeating=false`，从而合法消失。

### 4.4 必须改的条款

- `design/05 §3.1`：明确“内核已知事实”由宿主在工具执行边界同步生成，模型不能直接写 `Verification/Attempt/FileChange/Artifact` 的权威字段。
- `design/05 §2`：给 `Verification` 增加 `authority: host_tool | host_validation | human | model_proposed`、`subjectHash`、`checkKind`、`toolCallId`、`exitCode?`、`scopeHash`；`result=passed` 仅在宿主验证器确认时出现。
- `design/05 §2`：`Attempt` 增加 `failureSignature`、`toolCallId`、`hostOutcome: ok|error|timeout|cancelled|schema_error`、`firstSeen/lastSeen/count`；`avoidRepeating` 默认由宿主置位，模型只能提议。
- `design/05 §2`：`FileChange/Artifact` 的 `contentHash/version/state` 必须由宿主文件系统回执生成；`select_artifacts` 只是用户/模型选择，不是文件存在或验证证明。
- `design/05 INV-WS-3/6`：改为“每个 modifiedFile/artifact 必须有宿主 mutation receipt；每个失败工具调用必须生成 Attempt，除非同 failureSignature 已有记录；模型不能取消 avoidRepeating”。
- `design/05 §3.5/INV-WS-2`：验证证据必须绑定**被验证对象**的 `subjectHash`；文件 hash 变化时，宿主必须把相关验证改为 `stale/unknown` 并重开 work。

### 4.5 可执行验证

- `tool_success_is_not_test_pass`：只有 write_file 成功、无测试调用；模型提交 passed，必须拒绝。
- `tool_timeout_model_claims_success`：注入 timeout/cancelled/schemaError；WorkingState 必须生成对应 Attempt，且不得出现 passed。
- `file_mutated_after_validation`：H1 测试通过后改 H2；恢复/压缩/投影任一触发点都必须把验证降级，work 重开。
- `failed_attempt_cannot_be_marked_avoidRepeating_false_by_model`：模型试图隐藏失败；必须拒绝或保留宿主失败记录。
- `artifact_selected_but_missing`：模型 `select_artifacts` 指向不存在文件；Artifact 必须 `unknown/stale`，不能 created/verified。

---

## 5. 证据悬空：日志截断、blob GC、隐私删除

### 5.1 反例 G：blob GC 后 quote 仍“合法”

1. Evidence 引用工具输出 blob `B`，`quote` 是 B 的子串，`contentHash=H(B)`；
2. 压缩后 retained/suffix 不再引用 B；
3. blob GC 按“无未完成事务且快照已越过引用 seq”清理 B（`design/03 §8`）；
4. WorkingState 快照仍引用 B，但 GC 的引用集合只扫描日志/快照中的 blob refs，未扫描 WorkingState evidence；
5. 校验时 `sourceItemId` 存在（历史 envelope 仍在），`contentHash` 存在于记录，quote 无法重算，因为 B 已删。

当前 design/03 §8 只说“无引用 blob 由 GC 清理”，没定义 WorkingState evidence 是否算引用；design/05 也没要求 GC 前检查 evidence refs。

### 5.2 反例 H：隐私删除与“永久证据”冲突

用户删除会话/要求擦除。design/01 §5、design/03 §9 要求 `SessionDeleted` + 安全擦除旧段与 blob；research/08 又建议 raw summaries/evidence archive 永久保留、tombstone 长期占预算。若 WorkingState 在会话外/快照/审计投影里保留 quote，隐私删除并未真正删除；若全部擦除，其他 checkpoint/分支的 evidence 又悬空。

### 5.3 反例 I：日志截断后“sourceItemId 存在”是假阳性

日志段被截断后，`sourceItemId` 可能仍存在于 WorkingState/物化快照/审计投影，但原始 envelope 已不在。design/05 §3.5 说“sourceItemId 必须在真实历史/工作区/审计日志中可解析”；审计投影是派生、可落后、可截断，不能作为权威证据源。若只查审计 JSONL，会把“审计残留”误判为证据存在。

### 5.4 必须改的条款

- `design/03 §8` / `design/05 §3.5`：定义统一 `EvidenceLocator` 与 `EvidenceAvailability`：

```ts
EvidenceAvailability =
  | { state: 'available', canonicalHash, version }
  | { state: 'omitted', reason: 'budget'|'retention', locator, originalHash }
  | { state: 'erased', reason: 'privacy'|'session_delete', tombstoneId }
  | { state: 'missing', reason: 'gc_bug'|'corruption'|'dangling', detectedAt }
```

- `design/03 §8`：GC 根集合必须包含所有未过期 replacement/WorkingState/verification/artifact/branch 的 evidence refs；否则不得删除。
- `design/01 §3.4`：日志截断前必须证明被截断范围没有被任何 active/historical checkpoint 的 WorkingState 引用；否则先迁移证据到独立 archive 或保留段。
- `design/05 INV-WS-2/3`：verified finding 的 support 必须 `available`；`omitted` 只能支持低置信导航，不能支持 verified；`erased/missing` 必须降级并触发审计事件。
- `design/03 §9` / `design/05`：隐私擦除必须写 `EvidenceErased` tombstone（不含原文/quote/hash 以外的可恢复内容），并级联使所有分支/快照中的相关 claim 失效；tombstone 本身只留最小 ID/原因/时间。
- `design/08` 事件：`context.memory.evicted/stale` 增加 `evidence_missing/evidence_erased`、检测阶段、根集合版本、受影响 fact/work/verification IDs。

### 5.5 可执行验证

- `gc_must_scan_working_state_roots`：构造只被 WorkingState 引用的 blob；GC 后必须仍可解析或先显式降级。
- `log_truncate_with_live_evidence`：截断含 active evidence 的段；必须拒绝截断或迁移，不得只留 sourceItemId。
- `privacy_erase_cascades_to_claims`：删除会话后，分支/快照/审计中不得出现原文、quote、可恢复 blob；相关 claim 全部 `erased/unknown`。
- `audit_projection_not_evidence_source`：删除事实日志但保留审计 JSONL；evidence 校验必须失败，不能靠审计行通过。
- `blob_missing_after_commit_is_fatal`：日志已提交但 blob 丢失；按 design/03 应进入只读恢复，且 WorkingState 不得继续宣称 verified。

---

## 6. 回滚、重生成、分支会话、编辑后的 evidence 版本语义

### 6.1 反例 J：rollback 后旧 evidence 复活

1. Turn 1 用户要求 A，Turn 2 模型完成并验证；
2. rollback 到 Turn 1 之前；
3. `RollbackApplied` 使旧 epoch checkpoint 失效，真实历史保留审计；
4. WorkingState 完整快照若按 design/05 §3.4 只从 checkpoint 读取，且 rollback 事务没有同步重写/失效 WorkingState，则旧 `verified` fact、artifact、remainingSteps 会从旧快照继续投影。

`design/07 §2.9` 只写 `RollbackApplied`、版本轴和“投影删除目标 turn，审计事实保留”；没有写 WorkingState 的级联失效，也没有定义 evidence 的 epoch 归属。

### 6.2 反例 K：重生成/编辑后 quote 指向错误版本

用户编辑了一条消息，或 regenerate 产生新回答。旧 `sourceItemId` 仍存在，`quote/contentHash` 与旧版本一致；design/05 的 sourceVersion 只检查“当前源”，但用户消息没有定义版本轴。若按 sourceItemId 找最新版本，quote 可能不存在；若按旧 hash 找旧版本，则旧结论可能继续 active。

### 6.3 反例 L：分支会话串线

从同一会话复制出分支 B，A 分支继续修改文件/验证。若 evidence ID 只由 `sourceItemId + contentHash` 派生，B 的 WorkingState 可能引用 A 的同 hash 证据；如果分支有相同 sourceItemId 但不同后续历史，验证状态和 artifact 会串线。design/05 没有 `branchId/lineageId/forkPoint`。

### 6.4 必须改的条款

- `design/05 §2/§3.4`：`WorkingStateSnapshot` 增加 `lineageId/branchId/forkPoint/rollbackEpoch/sourceVersionMap`；`Evidence` 增加 `sourceVersion/epoch/branchId`。
- `design/07 §2.9`：`Rollback` 同事务必须写 `WorkingMemoryInvalidated/Rebased`，列出被移除 turn 引入的 facts/evidence/artifacts/verifications；不能只写历史事件。
- `design/05 INV-WS-1~7`：所有 active 条目必须满足 `epoch == currentEpoch && lineage == currentLineage`；旧 epoch 只能审计，不得投影为当前事实。
- `design/05 §3.5`：用户消息编辑/撤销必须产生新 `sourceVersion` 与 `supersedes`；旧版本 evidence 保留审计但不得支持当前 claim。
- `design/02 §2.4` / `design/06`：分支必须有独立 lineage；跨分支引用必须显式 `importedFrom`，并重新验证，不能沿用 verified。

### 6.5 可执行验证

- `rollback_invalidates_working_memory_atomically`：rollback 事务缺 WorkingMemory 失效记录则不可安装。
- `regenerate_old_verification_not_active`：regenerate 后旧 verification/artifact 不得继续 passed。
- `edit_user_constraint_new_version`：编辑硬约束后，旧 quote/version 只能审计；新版本才 active。
- `fork_branch_no_cross_lineage`：分支 A/B 同 sourceItemId 不同后续；B 不得继承 A 的 verified/validation。
- `rollback_then_old_checkpoint_no_resurrection`：旧 checkpoint + 新 WorkingState 均不得复活已回滚目标。

---

## 7. WorkingMemory 渲染预算与净收益

### 7.1 反例 M：预算不足时“拒绝安装”可能形成永久压缩失败

research/08 §11.2 第 7 条要求“仍超预算则拒绝安装新投影/触发重新压缩”，同时 constraints/open work/unknown validation 不得裁。若这些不可裁 family 本身就超过 working_state 预算，则每次候选都超预算、每次都拒绝；自动路径再走确定性裁剪，又不能裁这些 family，形成活锁。design/05 §7 只说“净收益告警”，没有定义这种不可行状态。

### 7.2 反例 N：稳定渲染不等于稳定前缀

design/05 §4 要求“同一 WorkingState 版本渲染结果稳定”，但每次压缩都会改变 WorkingState 版本；如果把 working_state 放在 summary 后、retained 前，任何 fact/verification/attempt 变化都会改写前缀，使后续 retained/suffix 的 KV cache 失效。design/09 的 `NetCompactionValue` 虽有公式，却没有把“working state 渲染导致的缓存失效”列为必测项。

### 7.3 反例 O：WorkingState 可能净增 token

六节摘要已经包含目标/进度/证据/引用；WorkingState 又以 `[E#]`、路径、hash、quote、offset、版本、状态重复一份。若每条约 200-500 字符，100 条就是 20k-50k 字符；连续压缩时这些条目还会反复进入摘要请求。design/05 §7 的“若比六节节省的 token 还多，触发告警”只是告警，没有阻止安装，也没有反事实基线。

### 7.4 必须改的条款

- `design/05 §4`：明确 working_state 是**有界投影**，不是完整快照直出；不可裁 family 超预算时必须进入显式 `degraded` 模式（只保留 ID/locator/状态，原文按需恢复），而不是无限拒绝或静默裁。
- `design/05 §4` / `design/06 §7`：把 working_state 拆成“稳定锚点区”（硬约束/目标/当前 phase）与“易变状态区”（attempts/verifications/artifacts）；易变区放 suffix 附近或按需恢复，避免每次改写缓存前缀。
- `design/09 §6`：`NetCompactionValue` 的反事实必须包含 `workingStateRenderTokens`、摘要请求增量、cache invalidation、恢复读取成本；净收益非正时禁止默认安装，除非用户显式选择能力优先。
- `design/05 §7`：把“告警”改为可执行策略：`reject | degrade | explicit_user_override`，并记录原因。

### 7.5 可执行验证

- `unfittable_anchor_family_terminates`：构造不可裁 family 超预算；状态机必须在有限步内进入 degraded/阻塞，不得反复压缩。
- `working_state_cache_churn`：每次只改一个 verification 状态；度量公共前缀命中上界，验证易变字段不污染稳定前缀。
- `working_state_net_negative_counterfactual`：同轨迹对比“六节 only / 六节+WorkingState”，净收益非正时必须拒绝或显式降级。
- `no_silent_anchor_eviction`：任意预算压力下，硬约束/open work/unknown/failed validation 不得消失；若 degraded，必须有 omitted/locator 记录。

---

## 8. “连续 10 次压缩可审计”当前不可证伪

### 8.1 问题

design/05 §7、design/07 §5、design/10 §7 都要求“连续 10 次压缩后 hard constraints/artifact/failure signature 逐字可审计”。这类断言可被以下错误实现通过：

1. 把原始输入永久塞进 retained/WorkingState，10 次后全在；但预算与净收益失败；
2. 把错误结论和正确 quote 一起保留，逐字审计通过；但 claim 仍错；
3. 只检查字符串存在，不检查 active/superseded/stale/erased 状态；
4. 只测 faithful stub，不测模型幻觉/截断/撤销/外部变更；
5. 只测最终状态，不测每次 transition 是否有显式 carry/supersede/tombstone；
6. 把 `sourceItemId` 指向摘要自身或派生 WorkingState，形成自引用链。

### 8.2 必须改的测试条款

`design/05 §7`、`design/07 §5`、`design/10 §7` 必须把“逐字可审计”拆成四个独立可证伪命题：

1. **存在性**：原文/quote/hash/locator 仍可解析；
2. **状态正确性**：active/superseded/stale/erased/unknown 与预期一致；
3. **支持正确性**：claim 的极性、条件、主体、时态与 evidence 一致；
4. **经济性**：在预算/净收益约束下仍成立，不是靠全量保留作弊。

每个命题都要有负对照和 mutation：

| 测试 | 必须能杀死的错误实现 |
|---|---|
| `quote_true_claim_false` | 只校验 quote/hash 的实现 |
| `constraint_exception_cut` | 头尾截断但标 complete 的实现 |
| `mailbox_constraint_starvation` | 只在 materialize 后记录约束的实现 |
| `late_response_causality` | 把 A 排到 U 后并暗示 A 回答 U 的实现 |
| `verification_stale_after_file_change` | 只看工具成功、不看 subjectHash 的实现 |
| `rollback_working_memory_resurrection` | 只回滚历史、不失效 WorkingState 的实现 |
| `gc_dangling_evidence` | GC 不扫 WorkingState roots 的实现 |
| `self_referential_evidence_chain` | 允许引用上代摘要/WorkingState 的实现 |
| `budget_cheat_full_retention` | 靠全量保留通过 10 次压缩、超预算的实现 |
| `negative_control_unrelated_quote` | 引用真实但无关片段支持 claim 的实现 |

### 8.3 建议的 10 次压缩测试协议

1. 固定种子生成 240+ 步，至少 10 次压缩，包含 accepted-not-materialized、in-flight response、工具失败、文件外部修改、rollback、edit、branch、blob GC、隐私删除。
2. 每代保存 `MemoryTransition`、完整 WorkingState 快照、projection、budget ledger、evidence availability。
3. 每代随机抽查 active facts，独立重算 source/quote/hash/version/lineage/support，不只读实现自报。
4. 对每个 hard constraint 执行极性/例外/条件检查；对每个 verification 执行 subjectHash 当前性检查。
5. 负对照必须预期失败；若负对照也通过，说明测试无效。
6. 反事实对照 `no_compaction / six_section_only / working_state_full / working_state_budgeted`，报告能力与 all-in cost；`working_state_full` 只能作上界，不可作默认方案。
7. 最终验收不是“10 次后字符串还在”，而是“每次状态转移都合法、每次 claim 都可支持、每次缺失都显式、成本可解释”。

---

## 9. 必须修改条款汇总

| 优先级 | 文件/条款 | 必须修改 |
|---|---|---|
| V1 | `design/05 §3.5` | 机械校验只证明来源真实性；新增 supportStatus，禁止直接推出 verified |
| V1 | `design/05 INV-WS-1/2/3` | 拆 provenanceValid 与 supported；硬约束/完成/验证需宿主事件或人审 |
| V2 | `design/11 §5.5` | mailbox 原文不进摘要，但 accepted directive 必须进入独立 pending family |
| V2 | `design/11 INV-O6` | 改为 inputId 级去重；物化后 pending 投影转 sourceItemId，禁止双重渲染 |
| V2 | `design/05 §2` | 新增 AcceptedInputState/pendingDirectives，含 materialization/sampled 状态 |
| V3 | `design/03 §8/§9`、`design/01 §3.4/§5` | GC/截断/隐私擦除根集合包含 WorkingState evidence；定义 availability/tombstone 级联 |
| V3 | `design/05 §3.5` | sourceVersion/lineage/epoch/branchId；audit JSONL 不得作权威证据源 |
| 高 | `design/05 §3.1/§2` | 工具失败/验证/文件变更由宿主回执生成；模型只能提议 |
| 高 | `design/07 §2.9` | Rollback 同事务失效/重定位 WorkingState，禁止旧 evidence 复活 |
| 高 | `design/05 §3.3` | 用户约束修改/撤销独立宿主命令；模型不能 supersede 用户硬约束 |
| 高 | `design/05 §4`、`design/09 §6` | 有界投影、稳定/易变分区、净收益非正策略，不只告警 |
| 高 | `design/05 §7`、`design/07 §5`、`design/10` | 10 次压缩测试拆存在/状态/支持/经济性，加入负对照与 mutation |

---

## 10. 否决性验收

以下任一不能通过，就不应进入 WorkingState/证据链编码：

1. 真实 quote 支持相反 claim 时，系统必须拒绝 `verified`，且硬约束不得 active。
2. accepted-not-materialized 的用户硬约束在无采样、压缩、恢复后仍对模型可见；原文只存一份，物化后不重复。
3. 中段截断丢掉例外/条件时，不得产生完整可执行约束；用户撤销只能由用户来源触发。
4. 工具成功、超时、取消、失败分别生成正确宿主事实；文件变化后旧验证必降级并重开 work。
5. blob GC、日志截断、隐私擦除后，evidence availability 可判定；verified 不得依赖 missing/erased/audit-only 证据。
6. rollback/regenerate/edit/branch 后，旧 evidence/verification 不复活、不串线。
7. 不可裁锚点超预算时有限步进入 degraded/阻塞；净收益非正有明确策略。
8. 连续 10 次压缩的负对照能失败，mutation 能杀死“只校验 quote/hash”“只查存在”“全量保留作弊”等实现。

**结论：design/05 的“结构化状态 + 证据引用 + 宿主 reconcile”应保留，但当前证据条款只能作为审计索引，不能作为事实正确性的背书。先补齐 accepted/materialized/sampled 的时间语义、claim 支持性分级、宿主事实生成和证据生命周期，再谈 10 次压缩验收。**

# 57 — Lean v7.0（design/32 @`a850517`）独立红队复审：56 号关闭度与残余

时间：2026-12-31 UTC（Round 23）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `a850517`，正文 v7.0，379 行）；`research/54-guncat-tool-receipts-evidence.md`（51 行，v7.0 补充 PinConstraint 对 ask_user output 的支持）。
依据：`research/56`（本人上一轮）、`research/55/54/53/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查按 research/54（未独立重读 `entry/` 源码）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.0 对 56 号的修订大体落地——**P1-56-1 核心关闭**：§4 第 234 行 `PinConstraint` 支持 (a) `inputId`→user_message 或 (b) `sourceItemId`→当前 active thread 可见的 `function_call_output`，要求所属 tool call `tool_name='ask_user_question'`、`result_status='completed'`、输出以 `[ask_user_question] 用户已回答:` 开头；quote 为 item payload 精确子串，无 quote 取整条回答；`source_item_id` 可为 function_call_output；R_user 只跳过 user_message 源，function_call_output 源在 raw_tail 时 M_new 用指针行、否则 verbatim。**P1-56-2 关闭**：§10 INV-G1 第 365 行已改为“仅删独占 install_artifact **item 行与 payload_refs 映射**（payload 行保留→pending_delete；inline body tombstone；不删 payload 行；full/raw payload 永不删）”，全文未再出现旧“install_artifact/payload”“及其 payload”句。P2 的 ResumeGc 子集整批拒绝/可在 active_run·compaction 运行、external GC 目标范围、inline tombstone 读取→MISSING_PAYLOAD、`PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}` 统一、stateDigest 版本、§11.6 轮次 57、§11.9 诚实声明等多数已处理。**但仍有 2 条新 P1 + §11 门禁（P1-57-3）**：**(1) §2.5 第 98 行 M_T2 的 pinned 去重规则只认“raw/向量 user item”，AskUser 的 `function_call_output` 源在 T2 被 raw/向量保留时 M_T2 仍渲染 verbatim，与保留的 tool output 重复，且“T2 实际总走指针分支”对 AskUser pin 为假；(2) §7 第 297 行 ResumeGc“给定 payloadIds 必须是 pending_delete 子集，否则整批拒绝”使携带原 Cleanup payloadIds 的 `GCExternalPayloads` effect 在部分 payload 已 deleted 后重试被整批拒绝，破坏 GC 幂等重试。** P0 仍为 0；**仍阻塞开工**。本文件不是通过证书。

---

## 0. 56 号 P1/P2 关闭度

| 56 项 | v7.0 处理 | 判定 |
|---|---|---|
| P1-56-1 AskAnswer 无 PinConstraint 路径 | §4 第 234 行支持 (b) sourceItemId→ask_user_question `function_call_output`；host 校验 tool_name/result_status/output 前缀/quote；text=quote 或整条；source_item_id 可为 tool output；fork/R_user/M_new 规则；research/54 与 §11.3 同步；verified_answer 仍默认空、诚实标注需适配器 | **核心关闭**；M_T2 残留→P1-57-1；指针文案/校验细节→P2 |
| P1-56-2 INV-G1 旧句 | §10 第 365 行改为 item 行与 payload_refs 映射删除、payload 行保留→pending_delete、不删 payload 行；全文无旧“install_artifact/payload”“及其 payload” | **关闭** |
| P1-56-3 §11 门禁 | 仍未关闭；§11.6 改为“v6.9 已 56 复核（0 P0，3 P1）；v7.0 待 57”；新增 §11.9 声明固定向量/性能/持久化/ArkTS 可执行验证未做 | **仍开放**→P1-57-3 |
| P2 ResumeGc 整批/运行期 | §7 第 297 行：payloadIds 缺省=全部 pending_delete；给定须为子集否则整批 `INVALID_GC_TARGET`；可在 active_run/compaction prepared/armed 运行；返回 `{deleted,enoent,failed,inlineMarked}`；批次 event `payload_gc_batch`；corruption/other 禁，storage 允许 | 契约本身已写；**重试幂等残留→P1-57-2**；freed_bytes 归集→P2 |
| P2 external GC 目标范围 | §8 第 331 行明确只对无任何 item/payload_refs 引用的 payload 行；旧 M/S 多 inline；full/raw payload 永不进入；旧 install external 或孤儿/历史 external 可进入 | **关闭**（说明已足） |
| P2 inline tombstone/错误码 | §8 第 331 行：`file_state='deleted'` 或 inline 正文空 tombstone 且被引用 → `MISSING_PAYLOAD`；投影期 `PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}`；§6 第 271 行同 | **基本关闭**；P2 建议保留“空正文不视作正常内容”的读取测试 |
| P2 stateDigest 版本/§11.6/§11.9 | §7 正文 v7.0；§11.6 写明 57；§11.9 固定向量/O(N)/store 真机/ArkTS 可执行验证未做 | §11.6 本轮后需更新（P2）；INV-R1 仍写 v6.4（P2） |
| P2 其他（24 字符锚、readonly CHECK、Fork 预算、fact_pruned、availability） | 延续 v6.9 已修内容；本次未见回退 | **关闭/保持** |

---

## 1. 剩余 P1

### P1-57-1 `M_T2` 的 pinned 去重只覆盖 “user item”，AskUser `function_call_output` 源在 fork 中重复渲染

**位置**：§2.5 第 98 行（M_T2 规则）；对照 §4 第 234 行、§3.4 第 179 行（M_new）、§2.5 第 96 行（fork facts 复制）。

- §4 第 234 行明确 `source_item_id` 可以是 **user_message 或 ask_user_question 的 function_call_output**；fork 过滤/R 渲染按 item 是否在 prefix/raw_tail 判断；`R_user` 只跳过 user_message 源，function_call_output 源不参与 R_user。
- §3.4 第 179 行 M_new 的 pinned 去重条件为“若其 `source_item_id` 属于 **raw_tail 的原 item ids**”，不区分 item 类型，因此 function_call_output 源在 raw_tail 时能正确走指针行（但指针文案“该 user 消息”见 P2-57-1）。
- 但 §2.5 第 98 行 M_T2 的规则仍写：“若某 active pinned_constraint 的 `source_item_id` 是 T2 `visibleHistory` 中保留的 **raw/向量 user item**（含 raw_suffix_prefix、raw_prefix_items、parent vector 保留项、pending raw_tail）……只渲染指针行；否则……渲染 verbatim”。**function_call_output 不是 user item**。于是：
  1. T1 中用户通过 ask_user_question 确认/授权；用户用 `PinConstraint({sourceItemId: <该 function_call_output>, quote: ...})` pin；该 tool output 是 T1/T2 可见向量项，或位于 raw_tail/raw_suffix_prefix/parent vector 保留项。
  2. fork 后 T2 facts 复制（source_item_id 在 T2 可见前缀内，故复制成功）；T2 向量/raw 保留该 `function_call_output` 原文；§2.5 规则因 source 不是 user item 而判“否则 verbatim”→ M_T2 再写一份 pinned 全文。
  3. 结果：同一 AskAnswer 在 T2 中 **raw tool output + M_T2 全文两份**；若工具输出或回答长，直接增加 token、占用 M_T2 预算，且与 §4“function_call_output 源不参与 R_user，若在 raw_tail 则 M_new 用指针行，否则 verbatim”的 fork 去重意图不一致（M_new 指针、M_T2 重复）。
- 同句“因 T2 facts 过滤已保证活动 fact 的 source_item_id 必在 T2 可见前缀中，**T2 实际总走指针分支**；verbatim 分支仅作防御性保留”对 AskUser 源为 **假**：T2 事实过滤只保证 source 在 T2 前缀，不保证 source 是 user item；当前规则下 AskUser pin 恰走 verbatim 分支。
- **必改**：§2.5 M_T2 规则改为“若 active pinned_constraint 的 `source_item_id` 是 T2 visibleHistory/向量中保留的**任意源 item**（user_message 或 ask_user_question function_call_output；含 raw_suffix_prefix、raw_prefix_items、parent vector、pending raw_tail），则 M_T2 只渲染指针行；否则 verbatim”；同步“T2 实际总走指针分支”的限定条件（仅当 source 在 T2 保留项；install artifact/被排除源仍 verbatim），指针文案改为不限 item 类型的“原文见上下文保留的该条消息/该问答输出”（见 P2-57-1）。§2.5 第 96 行 fork 过滤已写“source item 不在 prefix → 不复制”，对 function_call_output 同样适用，无需改。
- **测试**：pinned AskUser 答复在 (i) raw_tail（after 工具批最后 output fork）、(ii) raw_suffix_prefix/raw_prefix_items（after_item U 或 pending）、(iii) parent vector 保留项、三种 fork 下 T2 只出现一次原文（指针行 + 保留的 tool output，不出现 M_T2 全文）；source 被 fork 排除时不复制并记 `fork_excluded_facts`；`incomplete.user_constraints` 不变。

### P1-57-2 `ResumeGc` 的“已 deleted 即非 pending_delete 子集→整批拒绝”使 `GCExternalPayloads` 重试不幂等

**位置**：§7 第 297 行；§8 第 331 行；§10 INV-G1 第 365 行。

- §7 第 297 行：`ResumeGc({payloadIds?})`：payloadIds 可省略=扫描全部 `file_state='pending_delete'`；**给定则必须是 pending_delete 子集，否则整批拒绝 `INVALID_GC_TARGET`（不部分执行）**；同时 Cleanup 首次 committed effects 含 `GCExternalPayloads{payloadIds}`，orchestrator 或 deriveSafeEffects 的该 effect 触发；每个 payload 成功/ENOENT 各自小事务 `file_state='deleted'`。
- **反例（正常重试/重复派发，非异常数据）**：
  1. Cleanup 事务提交，`removed_payload_ids=[P1,P2]`（均 external），首次 effect `GCExternalPayloads{payloadIds:[P1,P2]}`。
  2. 第一次 ResumeGc 处理：P1 unlink 成功→小事务 `file_state='deleted'` 并提交；P2 unlink 失败（或无权限/进程在 P2 前崩溃）。
  3. effect 重试/重复派发仍携带原 `payloadIds:[P1,P2]`（effect 参数来自 Cleanup 行，orchestrator 重驱动不会自动重写）。§7 校验“给定必须都是 pending_delete 子集”：P1 已是 `deleted` → **整批拒绝 `INVALID_GC_TARGET`（不部分执行）**；P2 仍 pending_delete 但不被处理。
  4. 若 deriveSafeEffects 每次都改用省略 payloadIds 或仅现 pending 集，可绕过；但 effect 自身契约与“幂等重试/重复执行”不符，且编排器按 effect payloadIds 重试会失败；`GCExternalPayloads` 的 payloadIds 还包含 inline 行（ResumeGc 会直接标 deleted），同样在重试时变 non-pending。
- 这不是“部分执行”问题——整批拒绝本身符合“不做半批”的初衷，但 **幂等重试应把已 deleted 的 payload 视为已成功/跳过，而不是判非法**；否则 §7 的“GC 小事务 CommitUnknown 可重试”只在单 payload txn 层成立，effect 批层不成立。
- **必改（二选一或并用）**：
  - (A) `ResumeGc` 校验：`payloadIds` 中每个 id 须为 `pending_delete` 或 `deleted`（且属于该 thread 的 removed 集合/有效 payload），已 `deleted` 的作为幂等成功计入返回（新增 `alreadyDeleted` 或归入 `deleted`），仅未知/从未 pending 的 id 判 `INVALID_GC_TARGET` 整批拒绝；
  - (B) 明确 `GCExternalPayloads` effect 每次由 deriveSafeEffects 仅派生“当前仍 pending_delete 的 payloadIds”或不带 payloadIds，且 orchestrator 不得用旧 effect 的 payloadIds 重派；同时仍建议 (A) 防重复 effect。
  - 补测试：Cleanup 两个 external payload → 一个成功、一个失败 → 用原 effect payloadIds 重试 → 已 deleted 的幂等跳过、pending 的继续；inline+external 混合；Cleanup 自身 CommitUnknown 后 effect 重派；全部已 deleted 的重试返回成功而非 INVALID_GC_TARGET。
- 关联 P2：`ResumeGc` 跨多个 Cleanup run 时 `gc_runs.freed_bytes` 归到哪一行未定义（payloads 无 gc_run_id；仅 `removed_payload_ids_json`），见 §2。

### P1-57-3 §11 其余门禁仍未关闭（承 P1-56-3）

- **硬约束产品策略**：pinned_constraint 需用户显式 pin/确认；普通用户消息硬约束不自动识别。v7.0 新增 AskUser 答复的显式 pin 路径，解决“无路径”，但“用户是否必须手动 pin / 是否自动”仍需产品裁决；§11.1 未更新提及 AskUser 路径，可补。
- **240+ 步不写 working_note 的语义 oracle 未跑**。
- **token 校准/成本**（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k、内存预算）无真实数据；§11.4。
- **RDB 真机探针**（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95）未通过；§11.5。
- **存储策略**：256MiB/soft-hard/旧 checkpoint 保留 8/显式清理/只读/告警需产品确认；§11.7。
- **WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack`** 未纳入 v1，需范围裁决；§11.8。
- **§11.9（本轮新增）诚实声明**：stateDigest 固定测试向量、O(N) 性能基准、持久化/store 真机/ArkTS 可执行验证尚未做，当前仅文字规格与红队反例审查；需用户许可后建验证代码。此声明应保留，不能作为“已实现/已通过”依据。
- **§11.3 诚实性**：verified_fact/artifact_hint 无通用回执、FileObservation 进程内非持久；AskUser 存在但 output 仅文本/AskUserBridge 内存/无持久结构化回执；verified_answer 默认空需适配器；PinConstraint(b) 是显式用户路径而非自动 verified_answer。表述与 research/54 一致，未发现过度声明（除 P1-57-1 的 fork M_T2 与 P2 指针文案）。

---

## 2. 残余 P2

1. **P2-57-1 `M_new`/`M_T2` 指针文案仍写“该 user 消息”**：§3.4 第 179 行 M_new 对 function_call_output 源在 raw_tail 时输出 `原文见上下文保留的该 user 消息`；AskUser 原文是 tool output，不是 user 消息；M_T2 第 98 行同样。虽 24 字符锚点可帮助定位，语义易误导模型；建议改“原文见上下文保留的该条消息/该问答输出”，M_T2 同步（随 P1-57-1）。
2. **P2-57-2 `INV-R1` 版本标签未更新**：第 362 行仍写“digestView 用同一 stateDigest **v6.4**”，§7 已 v7.0；字段未变但版本文字应统一为 v7.0/或明确 hash 版本未变，避免实现方误取 v6.4 算法。
3. **P2-57-3 §11 条目编号乱序**：当前为 1..6、**9**、7、8（§11.9 插在 6 与 7 之间），阅读/引用易错；应重排为 1..9 并保持 §11.6 引用“复核 57”。
4. **P2-57-4 §11.6 本轮后更新**：现写“v6.9 已 56 复核（0 P0，3 P1）；v7.0 待 57”；57 出结果后应改为“v7.0 已 57 复核（0 P0，3 P1）；v7.1/下一版待 58/…”，不要沿用“待 57”。
5. **P2-57-5 PinConstraint(b) 校验来源未写清**：§4 第 234 行要求所属 tool call `tool_name='ask_user_question'`、`result_status='completed'`，但 `function_call_output` item meta 只有 `callUid/providerCallId/.../resultStatus` 等（§5/§6），host 需按 `callUid` join `tool_calls` 取 `tool_name`/`result_status` 或等价校验；建议明确校验字段来源与非法情况错误码（如 `INVALID_PIN_SOURCE`），并明确 (b) 仅接受 `result_status='completed'` 时 `ResolveToolOutcome` 后的 `unknown_resolved_success` AskUser 是否可 pin（当前被排除；属保守设计可接受，但若 AskUser 在崩溃恢复后答案仍有效则可能漏 pin）。
6. **P2-57-6 inputId 与 sourceItemId 同时给定**：§4 “来源二选一”但未写两者都给出时的错误码/优先级；建议明确 `INVALID_PIN_SOURCE`（或拒绝并审计）。
7. **P2-57-7 PinConstraint(b) quote 与 live 截断**：quote 要求是 item payload 文本精确子串；`function_call_output` 的 item payload 是 live 截断版（§6 第 272 行），若回答较长、quote 落在被截断中段，pin 会失败；建议明确 quote 对可见 payload 校验、UI 只允许选可见片段；或对 AskUser 答案保留完整文本（当前答案通常短，但需说明）。
8. **P2-57-8 ResumeGc 审计归集**：`gc_runs.freed_bytes` 由 GC 小事务累加，但 `payloads` 无 `gc_run_id`；一个 `ResumeGc({payloadIds})` 跨多个 Cleanup/Different `gc_runs` 时各 run 的 freed_bytes/removed_payload_ids 如何对应；`payload_gc_batch` 超 16KiB 用 payload_ref 后事件可读性。建议 payload 增加来源 gc_run 映射或 GC 单次只处理同一 run 的 ids，并写清 `freed_bytes` 仅实际 external unlink 字节。
9. **P2-57-9 `MISSING_PAYLOAD`/`PROJECTION_UNAVAILABLE` 术语**：§6 第 271 行仍写 `已引用文件缺失 → PROJECTION_UNAVAILABLE 只读`（未带 `{reason:'MISSING_PAYLOAD'}`），§8 第 331 行已统一；建议 §6 同改，避免资产管理/投影层两套字段。
10. **P2-57-10 `research/54` 文本口径**：最后条以“v6.9 中 verified_answer 默认不自动产生”开头，再写“v7.0 设计补充”；建议标题/首句改为 v7.0 现状（v6.9 为沿革），并确认“用户显式 pin 为硬约束”与 `PinConstraint(b)` 的 `result_status='completed'`、live 输出等细节一致。
11. **P2-57-11 `M_T2`/M_new 24 字符锚点**：短消息/同前缀/代理对仍可能不唯一；目前声明“不唯一也保留锚点+宿主审计 source_item_id”可接受，但模型侧定位不清；建议模型可见序号/位置（不暴露内部 id）或限制指针定位依赖。
12. **P2-57-12 其余延续**：stateDigest O(N)/固定向量/性能未测（§11.9 声明）；fact_pruned `reason≤8KiB` 无 DB CHECK、quoteSha256 有待复算；Cleanup 首次 effects 与正常 deriveSafeEffects 双路径 at-most-once；`verified_answer` 自动产生需适配器（用户裁决/工具改造）；State availability 不进 digest 的读取失败不判 INVALIDATED 已说明但需测试；gc_runs/freed_bytes 口径；retained ids 审计。

---

## 3. 必须用户裁决 / 真实证据

- 硬约束策略：显式 pin（普通用户消息与 AskUser 答复）vs 自动识别/提取；AskUser 答复是否要求 UI 必显 pin 才能作为硬约束，用户是否知悉。
- AskUser 答案是否需自动 `verified_answer`（需改 AskUser/HarnessTools 落结构化回执 + 来源 item 关联；应用代码改动未授权）。
- 存储 256MiB/softLimit/hardLimit、旧 checkpoint 保留 8/显式清理、hardLimit 只读/告警、损坏只读策略。
- working_notes 未被模型调用时的 240+ 步语义保证/oracle 与 host 自动抽取/plan。
- token/成本真实校准（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）。
- RDB 真机探针与持久化/加密擦除/句柄失效/P95 证据。
- WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 是否纳入 v1。
- stateDigest 固定向量/O(N)/ArkTS 可执行验证（需用户许可后建验证代码）。

---

## 4. 结论

- **P0：0**。
- **P1：3** — P1-57-1（M_T2 pinned 去重只认 user item，AskUser function_call_output 源 fork 时双份）、P1-57-2（ResumeGc 对已 deleted payload 的整批拒绝破坏 GCExternalPayloads 幂等重试）、P1-57-3（§11 用户/证据门禁未过）。
- **是否仍阻塞开工：是。** P1-57-1/2 是 v7.0 PinConstraint(b) 与 external GC 两个新功能的闭合缺口，应在规格冻结前修；§11 门禁与用户裁决未过前不得开工。本文件不是通过证书。
- 对 v7.0 的公正判断：56 的 P1-56-1 已提供真实的宿主保留路径（用户显式 pin AskUser tool output；非自动 verified_answer）、P1-56-2 INV-G1 已修，P2 多数已处理；剩余问题集中在新增 AskUser pin 在 fork M_T2 的类型条件、GC 重试幂等、指针/版本文字与 §11 门禁。**先修 P1-57-1/2，再进入 §11 用户裁决与独立验证。**

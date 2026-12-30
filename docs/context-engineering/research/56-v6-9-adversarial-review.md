# 56 — Lean v6.9（design/32 @`688db4e`）独立红队复审：55 号关闭度与残余

时间：2026-12-31 UTC（Round 22）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `688db4e`，正文 v6.9，378 行）；`research/54-guncat-tool-receipts-evidence.md`（51 行，含 ask_user_question 补充）。
依据：`research/55`（本人上一轮）、`research/54/53/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v6.9 对 55 号的修订基本落地——**P1-55-1 的 §8 主段已关闭**（删“及其 payload”；install_artifact item 只删 item 行/payload_refs 映射，payload 行保留→pending_delete；removed_payload_ids 明确为保留行 id 集，含 inline/external；inline 正文 tombstone；ResumeGc 唯一外部删除；RecoverStore 不重试；file_state/external_path 排除 stateDigest）；**P1-55-2 已关闭**（§4/§11.3 + research/54 增补 `ask_user_question`：存在但 output 仅文本、AskUserBridge 内存、无持久结构化回执；verified_answer/verified_fact/artifact_hint 默认都不自动产生；需适配器）；P2 的 readonly 双向 CHECK、24 字符锚点 fallback、ForkThread 预算同源、retained ids 统一、fact_pruned reason≤8KiB 代码检查、ResumeGc 契约/inlineMarked/批次事件、freed_bytes 口径、inline pending_delete、MISSING_PAYLOAD→PROJECTION_UNAVAILABLE{reason} 层级、§11.6 轮次 56 等已处理。

**但仍有 2 条 P1 + §11 门禁（P1-56-3）**：
- **P1-56-1**：`ask_user_question` 的回答是 **tool output**（`function_call_output`），不是 `user_message`；**`PinConstraint` 只能指向 `inputId` 物化的 user_message**，`R_user` 只取 user_message；`verified_answer` v1 默认空。因此 **AskUser 的用户答复（含权限/确认）在压缩后只能靠模型自愿 `save_note` 或摘要**，无法被 pin 保留。`research/54` 第 44 行与 §11.3 “working_note + pinned + R_user 承担语义”对 AskAnswer 而言 **`PinConstraint` 路径不成立**（overclaim）；需允许 PinConstraint/适配器落 AskAnswer 或明确 v1 不保证。
- **P1-56-2**：**INV-G1（§10 第 365 行）仍写“仅删独占 install_artifact/payload”**，与 §8/§2.4 的“payload 行不随 Cleanup 删除、只 pending_delete”残留旧矛盾（P1-55-1 只改了 §8，未同步不变量）。
- **P0 为 0**；**仍阻塞开工**。本文件不是通过证书。

---

## 0. 55 号 P1/P2 关闭度

| 55 项 | v6.9 处理 | 判定 |
|---|---|---|
| P1-55-1 §8 残留“及其 payload” | §8 第 331 行删“及其 payload”，明确只删 item 行+payload_refs 映射，payload 行不随 Cleanup 删除（inline 正文 tombstone）；`removed_payload_ids` 是仍保留行 id 集（含 inline/external）；ResumeGc 唯一外删；RecoverStore 不重试；file_state/external_path 排除 digest；`MISSING_PAYLOAD`/`PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}` 层级 | **§8 主段关闭**；**INV-G1 残留“install_artifact/payload”** → P1-56-2 |
| P1-55-2 verified_answer/ask_user_question | §4/§11.3 更新：`ask_user_question` 存在（HarnessTools.toolAskUser + AskUserBridge），answer 仅格式化进 result.output、AskUserBridge 内存、无持久结构化回执/来源 item；v1 verified_answer/verified_fact/artifact_hint 默认不自动产生；research/54 增补 | **关闭（诚实性）**；但 AskAnswer 的保留路径缺口 → P1-56-1 |
| P1-55-3 §11 | 仍列 §11.1-5/7/8；§11.6 改为“v6.8 已 55 复核（0 P0，3 P1）；v6.9 修订待红队复核 56” | **未关闭** → P1-56-3 |
| P2-55-1 stateDigest 性能/固定向量 | 未变；O(N) | 记录（P2-56-1） |
| P2-55-2 freed_bytes | §7/§8：freed_bytes=0 初始；ResumeGc 只累加实际 unlink external；ENOENT 0；inline 0 | **关闭**（边界见 P2-56-2） |
| P2-55-3 §11.6 轮次 | 改为 56（v6.8 已 55、v6.9 待 56） | **关闭**（本 56 后更新） |
| P2-55-4 24 字符锚点 | §4/§3.4 增加 fallback：“原文<24 或不唯一，仍保留锚点+宿主审计 source_item_id，不向模型暴露内部 id” | **部分**：模型可读性/歧义仍在（P2-56-3） |
| P2-55-5 fact_pruned | §8：reason 代码强制 ≤8KiB；refs `{itemId,quoteSha256}` 哈希；≤8KiB | **关闭**（审计复算见 P2-56-4） |
| P2-55-6 Cleanup/derive 双路径 | §7 第 285 行正常/postRecovery 均可补发 GCExternalPayloads（非 corruption/other）；ResumeGc 幂等/ledger | **基本关闭**（同批 at-most-once 测试 P2-56-5） |
| P2-55-7 ResumeGc 契约 | §7 第 297 行：payloadIds? 省略=全部 pending_delete；给定须子集，否则忽略+审计；不要求 active_run 空；受 readonly_cause；返回 `{deleted,enoent,failed,inlineMarked}`；批次 `payload_gc_batch` ≤16KiB/ref；inline 直接标 deleted；external unlink/ENOENT/failed；小事务 ledger/CommitUnknown | **关闭**（细节 P2-56-6） |
| P2-55-8 MISSING_PAYLOAD/PROJECTION_UNAVAILABLE | 引用读取 `MISSING_PAYLOAD`；投影期 `PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}` 只读并审计；§8 第 331；§6 第 271 仍 `PROJECTION_UNAVAILABLE` | **基本关闭**（统一错误码/术语见 P2-56-7） |
| P2-55-9 verified_answer | §4/§11.3 + research/54；诚实 | **关闭**（AskAnswer 保留缺口见 P1-56-1） |
| P2-55-10 inline pending_delete | §7：storage='inline' 不 unlink，直接小事务标 deleted，freed_bytes 0 | **关闭** |
| P2-55-11 external GC 目标 | §8 仍说 M/S 多为 inline、full payload 永不删；external GC 只针对无引用 external payload；未完全说明哪类 external 进 pending_delete | 部分（P2-56-8） |
| P2-55-12 availability 不进 digest | §7/§8 明确；`file_state/external_path` 排除 stateDigest；缺失层级 | **关闭** |
| P2-55-13 readonly_cause 双向 CHECK | §1 第 22 行 `CHECK((status='active' AND cause IS NULL) OR (status='readonly' AND cause IS NOT NULL))` | **关闭** |
| P2-55-14 retained ids | §2.4/§3.4 统一“replacement 向量全部 item ids（含 M/S/旧 summary/raw_tail；fork 派生向量全部）” | **关闭** |
| P2-55-15 stateDigest 固定向量 | 未做 | 记录（P2-56-1） |
| P2-55-16 scope/audit | 未变 | 记录（P2-56-9） |
| P2-55-17 Cleanup 保留 summary refs | §8 写明 summary_item_id 仍被保留 checkpoint 引用则保留；payload_refs 闭包 | **关闭** |
| P2-55-18 corruption/other ResumeGc | §7/§8 第 329 拒绝 ResumeGc/unlink；storage readonly 允许 | **关闭** |
| P2-55-19 fact_pruned reason | 代码强制；refs hash；审计 | **基本关闭**（P2-56-4） |
| P2-55-20 fact_events reason 大小 | 代码强制 ≤8KiB；无 DB CHECK | 记录（P2-56-4） |

---

## 1. 剩余 P1

### P1-56-1 `ask_user_question` 的答复是 tool output，不能走 `PinConstraint`/`R_user`；v1 `verified_answer` 默认空 → 用户确认/权限在压缩后只靠模型自愿 `save_note` 或摘要

- **前置状态**：Guncat `ask_user_question` 来源见 research/54 补充：`toolAskUser`（HarnessTools.ts:527-554）经 `AskUserBridge` 得到 `AskAnswer{selections,note}`，把答案格式化进 `ToolExecResult.output`；`meta` 空、无持久结构化回执、无 tool result item 的 source 关联；AskUserBridge 是进程级静态 Map（pending/resolvers/timers）。`verified_answer` v1 默认不自动产生（§4/§11.3）；`PinConstraint({inputId,quote})` 必须指向**当前 active thread 中该 input 物化的 user_message item**（§4 第 234 行）；`R_user` 只取 `kind='user_message'`；`save_note` 是模型自愿调用。
- **触发**：用户通过 `ask_user_question` 回答关键确认/权限/范围（例如“是否允许删除该产物/是否按方案 B/是否覆盖文件”）；随后发生压缩、重启或多次压缩；模型没有主动 `save_note`（或只写早期 note），摘要未保留该问答。
- **问题**：
  1. **AskAnswer 不是 user_message**：它是 assistant tool call 对应的 `function_call_output`（`function_call_output` item），`item_delivery` 也不为它建行（只对 user_message input）；**`PinConstraint` 无法 pin 它（要求 inputId/user_message）**；**`R_user` 不保留它**。`verified_answer` 默认空；因此用户确认/权限在压缩后**没有宿主保证的保留路径**，只有 `save_note`（模型自愿）或摘要自由文本（不保证）。这与 `verified_answer` 的设计目的（“宿主验证的用户 Q/A，never inferred permission”）直接冲突。
  2. **research/54 与 §11.3 的表述过度**：research/54 补充第 44 行“用户约束/答复只能由显式 `PinConstraint` 或模型 `save_note` 持久为 Memory Facts”——对 AskAnswer 而言 `PinConstraint` 路径**不存在**（非 user_message/无 inputId）；§11.3 “working_note + pinned + R_user 承担语义”也把 pinned 当作 AskAnswer 的兜底，但 pinned 只能用户消息。唯一真实路径是模型 `save_note`（且需 quote 精确子串命中 tool output，模型不一定写）。
  3. **P1-52-1/55 的 R_user/pinned 讨论**均以 user_message 为对象；AskUser Answer 是 tool output，未被任何保留族覆盖；v1 语义完整性对此类“用户硬确认”有缺口。
- **必须修订（二选一）**：
  - (A) **扩大 PinConstraint 目标**：允许 `PinConstraint` 指向 `ask_user_question` 的 tool result item（`function_call_output`）及/或 AskUserBridge 产生的 `user_answer` item；为 AskAnswer 建 `item_delivery`? 不必要，可只作为 pinned source；PinConstraint 从 tool output 的 `AskAnswer` 结构/文本 + `call_id` 解析出 Q/A，host 校验来源 item/quote；或
  - (B) **新增 `record_user_answer` 适配器**：toolAskUser 在返回 result 的同时（或后续 hook）把 `AskAnswer` 以结构化 user_message/host item 写入 transcript（含 source tool result id），使 `verified_answer` 可自动产生、`PinConstraint`/`R_user` 可用；需工具层/AgentLoop 改造（应用代码，未授权）。
  - 若两者都不做，则 §11.3/§4 必须**明确 v1 不保证 AskUser 答复保留**：ask_user_question 的回答只在当前 transcript 的 tool output 中，压缩后仅由摘要/模型 note 覆盖；用户关键确认必须通过普通消息/显式 pin（且 pin 只针对 user_message）；research/54 第 44 行纠正。
  - 补测试：ask_user_question 回答→不写 note→压缩→检查 Memory Facts/可见历史是否仍含答案；PinConstraint 指向 AskAnswer 应成功（若选 A）或明确拒绝（若选 B 不做）；压缩后用户权限不丢失。
- 备注：research/54 对 `verified_answer` 默认空的结论是诚实的；**问题在保留/使用路径**：v1 一边说 verified_answer 不自动产生，一边说工作记忆由 working_note+pinned+R_user 承担，但 AskAnswer 三者都不覆盖（notes 仅模型自愿）。

### P1-56-2 `INV-G1`（§10 第 365 行）仍残留“仅删独占 install_artifact/payload”旧句，与 §8 Cleanup 口径矛盾

- **前置状态**：§8 第 331 行已改成“install_artifact item 删除时只删 item 行与 payload_refs 映射，payload 行不随 Cleanup 删除；payload 行按 (a)(b) 进入 pending_delete；removed_payload_ids 是仍保留行 id 集（含 inline/external）”；§11 P1-55-1 已关；但 §10 第 365 行 INV-G1 仍写：“CleanupOldCheckpoints 保留当前+最近8 full，parent 置 NULL+checkpoint_pruned，**仅删独占 install_artifact/payload** + 非 active 未被快照引用 facts（tombstone+fact_pruned），…”。
- **触发**：实现者/审计按不变量复核 Cleanup 删除范围；P1-55-1 的“全文件无残留旧句”验收。
- **问题**：“install_artifact/payload”表示删除 payload 行，与 §8 的 payload 行保留→pending_delete/ResumeGc 相反；`removed_payload_ids`/GC 语义再次混淆。INV-G1 是冻结不变量，属规范正文，不是普通摘要。
- **修订**：INV-G1 改为“仅删独占 install_artifact **item 行与 payload_refs 映射**；payload 行保留并置 pending_delete（inline 正文 tombstone）；ResumeGc 唯一外删；full/raw payload 永不删”；全文 grep 残留“install_artifact/payload”“删 payload”“RecoverStore 重试 unlink”“file_state 入 stateDigest”。
- 说明：这是 P1-55-1 只改 §8 未同步 §10 的残留；§8 主段本身已正确。

### P1-56-3 §11 其余门禁仍未关闭（同 48-55）

- §11.1 硬约束产品策略（显式 pin vs 自动抽取；AskUser 答复是否需 product rule/pin）；§11.2 240+ 步不写 note oracle；§11.3 已实查 Guncat（verified_answer/fact/hint 默认空；AskUser 无结构化回执）；§11.4 token 校准/真实 provider usage/成本；§11.5 RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；§11.7 存储 256MiB/soft-hard/清理 8/只读策略；§11.8 WorldState/remote/legacy 范围；§11.6 已更新为“v6.8 已 55 复核（0 P0，3 P1）；v6.9 修订待红队复核 56”，本轮 56 后应更新。
- 仍未关闭；即使 P1-56-1/2 修完，仍需用户裁决 + 真机/真实数据证据 + 独立可执行验证才可谈开工。

---

## 2. 残余 P2

- **P2-56-1 stateDigest 性能/O(N)/固定向量**：每 commit/恢复计算 items/payloads/refs/facts/attempts/tool_calls；240+ 步 P95 预算；固定向量/canonicalJson 跨实现测试未做。
- **P2-56-2 `gc_runs.freed_bytes` 边界**：ResumeGc 实际 unlink external 字节；ENOENT 0；inline 0；`gc_runs` 初始 0 后续累计；多 payload/GC 重试时是否重复累加（ledger+UPDATE 条件）；审计“承诺释放 vs 实际释放”；`freed_bytes` 未在 `gc_runs` 更新事务/ledger 规则中详述。
- **P2-56-3 24 字符 UTF-16 锚点 fallback**：原文<24 或不唯一时“仍保留锚点+宿主审计 source_item_id，不向模型暴露内部 id”——宿主审计可定位，但**模型**仍只有模糊锚点；若多 user 消息共享相同 24 字符前缀，模型可能匹配错误；建议可见序号/消息位置/长度等更强但非内部 id 的锚点，或保留 verbatim+去重；实测。
- **P2-56-4 `fact_pruned` reason 审计**：`quoteSha256` 需固定 hash 输入/规范化；`refs[].itemId` 是 item id（审计/宿主可查，模型不可见）；reason ≤8KiB 仅代码强制（无 DB CHECK）；`fact_events.reason`/`gc_runs` 一致性/复算测试。
- **P2-56-5 Cleanup 首次 effects 与正常 deriveSafeEffects 双路径**：正常提交首次 effects 含 GCExternalPayloads；orchestrator 每次 submit 后正常路径 derive 也会补发；ResumeGc 幂等/`internal:gc` ledger 防重；但同批 `payload_gc_batch`/event/effectId 幂等/at-most-once 未详细测试；Cleanup 未提交/回滚不得派发。
- **P2-56-6 ResumeGc 细节**：`payloadIds` 子集外“忽略并审计”是整批忽略还是部分忽略；批次 `payload_gc_batch` 的 payloadId 列表/failed 重试；inlineMarked 与 payload_gc_result 重复；`payloadIds` 为空数组=？`ResumeGc` 受 `active_run` 不要求为空，但能否在 armed/compaction prepared 时运行（只读 GC 应可）；与 `GCExternalPayloads` effect 的 payloadIds 关系。
- **P2-56-7 错误码/术语**：§8 第 331 “引用读取遇缺失 `MISSING_PAYLOAD`；投影期 `PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}`”；§6 第 271 只写 `PROJECTION_UNAVAILABLE`；§9/§10 旧术语；统一层级/用户可见语义/是否只读（引用读取 vs 投影）。
- **P2-56-8 external GC 真实目标/空转**：§8 仍说旧 checkpoint 清理的 M/S 多为 inline、full transcript payload 永不删；external payload 中哪些会失去所有引用而进 `removed_payload_ids`（如旧 install_artifact 外部化、非 raw 的 external）？若无，external GC 协议空转；`GCExternalPayloads` 空集/`freed_bytes=0`；需说明或调整 Cleanup 范围。
- **P2-56-9 `stateDigest` 排除 availability 的恢复一致性**：file_state/external_path 不入 digest；文件缺失 `MISSING_PAYLOAD`/只读；§9 恢复一致性 = digest+visible/sampled/delivery；应显式写 availability 不在 digest、由读取/GC 审计；MISSING_PAYLOAD 的只读路径/恢复入口。
- **P2-56-10 fork budget / M_T2 anchor / pinned**：§2.3 第 71 行估算同源已写；`M_T2` 指针 fallback 同 M_new；`pinnedTokens`；okay；仍建议测试。
- **P2-56-11 Cleanup inline tombstone 的 `content_hash`**：inline 正文清空但 `content_hash`/`size_bytes` 保持原值；`stateDigest` 含 content_hash/size；旧 payload 行无引用；审计内容不可读但 hash 与原文一致；GC/读取遇到 tombstone 应 `MISSING_PAYLOAD`，而非把空正文当正常内容；需检查 payload 读取路径。
- **P2-56-12 retained_item_ids/gc 审计/`gc_runs` 细列**：`retained=replacement向量全部 ids` 已统一；但 `gc_runs.removed_payload_ids` 是 pending_delete 行集（含 inline/external）；`freed_bytes` 只 external；审计“removed”不是“已删除”；§9 读模型需说明。
- **P2-56-13 `§11.3` 的 working_note+pinned+R_user 对 AskAnswer 的覆盖**（P1-56-1）；`verified_answer` 需适配器；`research/54` 的 `PinConstraint` 表述待纠正。
- **P2-56-14 `readonly_cause` / `ResumeGc` / `RefreshStorageStatus`**：storage readonly 允许 ResumeGc/Refresh；corruption/other 拒绝 ResumeGc；§8 第 329 拒绝清单已加；`ResumeGc` 在 `storage_pressure`/active 下运行；`ResumeGc` 是否允许在 corruption 以外 other 的只读不；okay。
- **P2-56-15 `M_new`/`M_T2` 24 锚点**（P2-56-3）；`pinnedTokens` 指针按实际；okay。
- **P2-56-16 §11.6/版本/范围/审计遗留**：§11.6 本轮后更新；§11.8 scope；§9 price_book/recovery/events/gc_runs；stateDigest 固定向量。

---

## 3. 是否仍阻塞开工 / 必须用户裁决项

**是，仍阻塞。** P0 为 0；55 号的 P1-55-1 §8 主段、P1-55-2 已关闭；但 **P1-56-1（AskUser 答案保留路径/研究 54 与 §11.3 过度声明）** 是真实语义缺口（用户确认/权限压缩后可能只靠摘要/模型 note）；**P1-56-2（INV-G1 残留“install_artifact/payload”旧句）** 是 P1-55-1 未清完的文本矛盾；**P1-56-3（§11 门禁）** 仍未过。**不能把“P0 已 0”当开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P1-56-1** 明确 AskUser Answer 的保留路径：允许 `PinConstraint` 指向 ask_user_question tool result（或新增 user_answer item/适配器），让 `verified_answer` 可生成；或明确 v1 不保证 AskUser 答复保留、需用户通过普通消息重新表达/pin；纠正 research/54 第 44 行与 §11.3 “pin 可承担”的表述；补 ask_user→压缩→无 note 的保留测试。
2. **P1-56-2** 修 INV-G1：仅删独占 install_artifact item 行+payload_refs 映射；payload 行保留→pending_delete；ResumeGc 唯一 unlink；full/raw payload 永不删；全文 grep 旧句。
3. **P1-56-3 §11** 未关闭门禁：
   - 硬约束产品策略（pin vs 自动识别；AskUser 答复如何保留/是否需 pin）需用户裁决；
   - working_notes 不写 note 的 240+ 步 oracle；
   - token/成本真实校准；
   - RDB 真机探针（WAL-reset/强杀掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95/后台冻结/多 Ability）；
   - 存储 256MiB/soft-hard/旧 checkpoint 保留 8/只读/清理策略；
   - WorldState/remote/legacy 是否纳入 v1；
   - Guncat AskUser/工具回执是否改造（应用代码，未授权）。
4. **P2 建议随规格修**：24 字符锚点 fallback / 模型可读性（P2-56-3）；外部 GC 真实目标（P2-56-8）；inline tombstone 读取语义（P2-56-11）；`gc_runs.freed_bytes`/removed 语义（P2-56-2/12）；ResumeGc 细节（P2-56-6）；错误码层级（P2-56-7）；stateDigest 固定向量/性能（P2-56-1）；fact_pruned 复算（P2-56-4）；Cleanup/derive 幂等（P2-56-5）；§11.6 状态更新（P2-56-16）。

### 必须用户裁决/真实证据项（同 §11）

- 硬约束：显式 pin 保护 vs 自动抽取所有硬约束；若自动需规则/UI/提取器+预算。
- 存储：256MiB 默认、soft/hard、旧 checkpoint 保留 8、hardLimit 只读、Cleanup 例外、corruption 只读；用户是否接受。
- working_notes 语义保证（oracle 失败则 host 自动抽取/plan）。
- AskUser/verified_answer/verified_fact/artifact_hint 的 Guncat 工具回执能力与是否改造（research/54 已实查：ask_user_question 存在但无结构化回执；verified_fact/artifact_hint 无通用契约；改造属应用代码，未授权）。
- token/成本真实 provider 数据与反事实。
- RDB 真机探针通过前不得开工生产实现。
- WorldState/remote/legacy 范围确认。

### 可延后/验证阶段

- 残余 P2（GC 统计/账本、ResumeGc 细节、锚点 fallback、fact_pruned 审计、stateDigest 固定向量/性能、审计/price_book 细节、§11.6 更新等）。
- 240+ 步长程仿真、故障注入、三协议 golden、成本反事实、真机 T 清单（RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理 UI、payload GC 优化、legacy 导入、remote/WorldState、缓存前缀优化、summary staging。

---

## 4. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 v6.9 378 行、research/54 51 行，并对照 55/53/52/51/50/49/48/44/47；Codex 采用 `260a94b360` 与 research/44，不核对最新 main。
- Guncat 工具回执/AskUser 证据按 research/54（含补充）采信；未独立重读 `entry/` 源码。research/54 对 verified_fact/artifact_hint 无通用回执、FileObservation 进程内、ask_user_question 仅 output/内存 bridge 的结论与 §11.3 一致；但其“PinConstraint 可持久 AskAnswer”的表述与 §4 PinConstraint 仅 user_message 的范围冲突（P1-56-1）。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、用户对硬约束/存储/只读/清理的产品裁决。这些证据不能由文字审查替代；本文件不是开工许可。
- 对 v6.9 的公正判断：55 的 P1-55-1 §8 主段、P1-55-2（verified_answer/facts 默认空、ask_user 实查）已修；P2 多数已处理（Cleanup/ResumeGc/stateDigest/inline/error 层级/锚点 fallback/双向 CHECK/Fork 预算/retained/fact_pruned/freed_bytes/§11.6）。剩余 **P0 0、P1 3（AskAnswer 保留路径+research/54 表述、INV-G1 残留旧句、§11 门禁）**；**P1-56-1/2 与 §11 门禁/用户裁决通过前仍不得开工**。

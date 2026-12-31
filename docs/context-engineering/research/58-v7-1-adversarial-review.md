# 58 — Lean v7.1（design/32 @`b37b970`）独立红队复审：57 号关闭度与新反例

时间：2026-12-31 UTC（Round 24）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `b37b970`，正文 v7.1，379 行）；`research/54-guncat-tool-receipts-evidence.md`（51 行，v7.0+ 措辞）；`README.md` 版本条目。
依据：`research/57`（本人上一轮）、`research/56/55/54/53/52/51/50/49/48/47`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查按 research/54（未独立重读 `entry/` 源码）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.1 对 57 号的两条 P1 已按核心修正——**P1-57-1 关闭**（§2.5 第 98 行 M_T2 pinned 指针覆盖 T2 visibleHistory 中保留的任意 raw/向量源 item：`user_message` 或 `ask_user_question` 的 `function_call_output`，含 raw_suffix_prefix、raw_prefix_items、parent vector、pending raw_tail；指针文案改“该条消息/问答输出”；§3.4 第 179 行 M_new 同步泛化；R_user 只跳过 user_message 源、function_call_output 源不进 R_user 的指针/verbatim 分支一致）；**P1-57-2 核心关闭**（§7 第 297 行 ResumeGc：给定 payloadIds 中 `deleted` 幂等成功跳过、`pending_delete` 处理、`referenced`/其他/行不存在整批 `INVALID_GC_TARGET`；新增 `payloads.gc_run_id` 归集 `gc_runs.freed_bytes`，跨多个 gc_run 按 payload.gc_run_id 累加；§1 明确 gc_run_id 不纳入 stateDigest）。P2 多数处理：INV-R1 改 stateDigest v7.1；PinConstraint(b) 的 callUid join/result_status/不接受 unknown_resolved_success/双源 INVALID_PIN_SOURCE/截断可见 payload 校验；§11 编号与 §11.6；M_new/M_T2 文案；research/54 v7.0+；§6 `PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}`。**但发现 1 条新 P1（P1-58-1）**：§8 Cleanup 的 `removed_payload_ids` 仍按“不再被任何 item/payload_refs 引用”的 payload 行集选取，未限定仅 `file_state='referenced'`；这会重复包含 `pending_delete`/已 `deleted` 的行，将 deleted 重新标回 pending_delete、覆盖 gc_run_id，破坏 ResumeGc deleted 幂等与 freed_bytes 归集，并使 `removed_payload_ids` 随每次 Cleanup 累积历史 deleted 行。另有 **P1-58-2（§11 门禁未过）**。**P0 为 0；仍阻塞开工**。本文件不是通过证书。

---

## 0. 57 号 P1/P2 关闭度

| 57 项 | v7.1 处理 | 判定 |
|---|---|---|
| P1-57-1 M_T2 只覆盖 user item | §2.5 第 98 行改为 T2 visibleHistory 中保留的任意 raw/向量源 item（user_message 或 ask_user_question function_call_output；含 raw_suffix_prefix/raw_prefix_items/parent vector/pending raw_tail）→指针，否则 verbatim；文案“该条消息/问答输出”；§3.4 M_new 同步；§4/R_user 只跳过 user_message 源一致；pinnedTokens 按实际渲染（指针/verbatim）口径保持 | **关闭** |
| P1-57-2 ResumeGc deleted 幂等 | §7 第 297 行 given payloadIds：deleted→幂等跳过；pending_delete→处理；referenced/其他/行不存在→整批 `INVALID_GC_TARGET`；`payloads.gc_run_id` 在 Cleanup 标记时写入，ResumeGc 按 gc_run_id 累加 freed_bytes，§1 声明 gc_run_id 不进 stateDigest | 本次反例已修；**但 Cleanup 仍可重复选取 pending/deleted 行覆盖 gc_run_id→P1-58-1** |
| P1-57-3 §11 门禁 | 仍未关闭；§11 重排为 1..9；§11.6 写“v7.0 已 57 复核（0 P0，3 P1）；v7.1 待 58”；§11.9 仍在 8 之后 | **仍开放**→P1-58-2 |
| P2 INV-R1 版本 | 第 362 行改为“同一 stateDigest **v7.1**”；§7 标题 v7.1 | **关闭** |
| P2 PinConstraint(b) 校验 | §4 第 234 行：callUid join tool_calls 得 tool_name/result_status；不接受 `unknown_resolved_success`/事后 Resolve；双源给出或都不给→`INVALID_PIN_SOURCE`；quote 精确匹配可见存储 payload（live 截断只校验可见文本）；`PIN_QUOTE_NOT_FOUND`；无 quote 取整条 | **关闭**；错误码清单/§11.3 同步见 P2 |
| P2 §11 编号/§11.6 | 9 已移到 8 之后；6 已更新到“v7.1 待 58”；§11.9 声明固定向量/O(N)/store 真机/ArkTS 可执行验证未做 | 编号关闭；§11.6 本轮后需更新（P2） |
| P2 指针文案/§6/research 54 | M_new/M_T2 改“该条消息/问答输出”；§6 第 271 行现为 `PROJECTION_UNAVAILABLE{reason:'MISSING_PAYLOAD'}` 并注明读路径 `MISSING_PAYLOAD`；research/54 末条改“v7.0+ 中” | 基本关闭；research/54 标题仍“对 v6.8 §11.3”（P2） |
| P2 24 字符锚点/其余 | 24 字符 UTF-16 锚点与不唯一时保留锚点+宿主审计的规则沿用；`PinConstraint` 边界多数明确 | **残余 P2/P1-58-1** |

---

## 1. 剩余 P1

### P1-58-1 Cleanup 仍可重选 pending_delete/已 deleted 的 payload 行，覆盖 gc_run_id 并使 ResumeGc 幂等/freed_bytes 归集失真

**位置**：§8 第 331 行 (b) 段；§7 第 297 行；§1 第 38 行 `payloads.gc_run_id`；§10 INV-G1 第 365 行。

- **现行文本**：§8 第 331 行 (b)：“对不再被任何 item/payload_refs 引用的 payload 行集 `removed_payload_ids`（是仍保留的 payload 行 id 集合，不是已删除行；含 inline/external），只把其 `file_state='pending_delete'`，不 unlink；写 gc_runs(committed, removed_payload_ids, freed_bytes=0)。” §1 第 38 行：“`gc_run_id` 在 Cleanup 标记 pending_delete 时写入，ResumeGc 据此累加对应 gc_runs.freed_bytes。”
- **反例 A（deleted 被 Cleanup 复活）**：
  1. Cleanup C1 将 payload P 标 `pending_delete`，`gc_run_id=G1`，`removed_payload_ids=[P]`，写 `gc_runs G1(freed_bytes=0)`。
  2. ResumeGc 成功 unlink P 并置 `file_state='deleted'`，`G1.freed_bytes += size(P)`。P 行保留（§8 要求不删 payload 行），无 item/payload_refs 引用。
  3. 之后任意一次 `CleanupOldCheckpoints` C2 按 (b) 重新计算“不再被任何 item/payload_refs 引用的 payload 行集”：P 已被 `deleted`、无引用，仍属于该行集。C2 将 P **重新写入 `removed_payload_ids` 并把 `file_state` 从 `deleted` 改回 `pending_delete`**、`gc_run_id=G2`，写 `G2(freed_bytes=0)`。
  4. 随后 ResumeGc 处理 P（此时是 pending_delete，不触发 deleted 幂等分支）；external 文件不存在→ENOENT→再置 deleted、G2.freed_bytes+=0。每次 Cleanup 都会再次选中 P；`removed_payload_ids` 被所有历史 deleted payload 填满，`gc_runs` 行/审计无限累积，`GCExternalPayloads{payloadIds}` 反复携带所有历史 payload。
- **反例 B（pending_delete 被重标，freed_bytes 归错 gc_run）**：
  1. C1 将外部 payload P、Q 标 pending_delete，`gc_run_id=G1`，`removed_payload_ids=[P,Q]`。
  2. 在 ResumeGc 之前又运行 Cleanup C2：P、Q 仍无引用且为 pending_delete，按 (b) 再次包含；C2 覆盖 `gc_run_id=G2`，写 `G2.removed_payload_ids=[P,Q], freed_bytes=0`；G1 仍保留 `removed_payload_ids=[P,Q]`。
  3. ResumeGc 成功 unlink 后按 `payload.gc_run_id=G2` 累加：`G2.freed_bytes=size(P)+size(Q)`，`G1.freed_bytes=0`。两行 `gc_runs` 都声称 removed P、Q，但只有 G2 计 freed；G1 的 removed/freed 不一致，freed_bytes 归属最后写入的 Cleanup 而非首次标记它的 run。
- **反例 C（部分成功重试与 Cleanup 交错）**：C1 标记 P、Q（G1）；ResumeGc 将 P deleted（G1.freed+=size(P)），Q 失败仍 pending；C2 重选 P（deleted→pending）与 Q（pending），覆盖 gc_run_id=G2；重试原 G1 effect `payloadIds:[P,Q]`：P 现为 pending（不是 deleted，不能幂等跳过）、Q pending；ResumeGc 对 P ENOENT→G2 加 0、Q 成功→G2 加 size(Q)（不是 G1）。**deleted 幂等分支被 Cleanup 重新标 pending 绕过，原 effect 重试仍“成功”但归集错位。**
- 这与 §7“ResumeGc 对 deleted 幂等跳过、部分成功重试不失败”以及 `gc_run_id` 按首次 Cleanup 归集的设计目标直接冲突；根因是 Cleanup (b) 未限定**本次 Cleanup 新变为无引用的 `file_state='referenced'` 行**，而按所有无引用行选取。
- **必改**：
  - 明确 `removed_payload_ids` 仅为**本次清理由 `file_state='referenced'`（且有引用变无引用，或至少本次首次成为待删）转为 `pending_delete` 的 payload 行**；Cleanup 不得读取/重标 `file_state='pending_delete'` 或 `'deleted'` 的行；只有此类新 pending 行写 `gc_run_id=本 gc_run_id`；已 pending 行的 `gc_run_id` 保持不变（由已有/deriveSafeEffects/无参 ResumeGc 处理）；已 deleted 行保持 deleted、不再进入 `removed_payload_ids`。
  - 若产品要求 Cleanup 必须覆盖所有无引用行，则至少：(i) 仅将 `referenced` 行改为 `pending_delete` 并赋值 gc_run_id；(ii) `deleted` 永不改回；(iii) `removed_payload_ids` 只记本轮新标行（或单列 `observed_unreferenced_payload_ids` 审计且不改变行/不重复累计）；(iv) 定义 gc_run_id 为首次标记者且仅 Cleanup 在 NULL 时写入。
  - 建议加约束/校验：`file_state='pending_delete' ⇒ gc_run_id IS NOT NULL`（新写入路径），`deleted` 不可回退（或仅显式恢复命令）；`gc_runs.removed_payload_ids_json` 不随历史 deleted 增长。
  - 补测试：C1→ResumeGc 成功→C2：C2 `removed_payload_ids` 不含已 deleted P，P 仍 deleted，G1.freed 正确、G2 不出现 P；C1→C2→ResumeGc：P 仅归集到首次 G1（或明确仅最新一次），C1/C2 removed 不重复；C1→部分成功→C2→重试原 effect：deleted 分支不被 C2 改写、freed 与 removed 一致；重复 Cleanup 后 `removed_payload_ids` 规模不随历史 deleted 行增长。

### P1-58-2 §11 其余门禁仍未关闭（承 P1-57-3）

- **硬约束产品策略**：显式 pin（普通 user 消息 + AskUser 显式 pin）vs 自动识别；AskUser 答复是否必须用户手动 pin 才作硬约束；§11.1 仍只写普通用户消息不自动识别，未提 AskUser 路径。
- **240+ 步不写 working_note 语义 oracle** 未跑；若失败需 host 自动抽取/plan。
- **token/成本真实校准**（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）无真实数据；§11.4。
- **RDB 真机探针**（WAL-reset、强杀/掉电、2MB/512MB、加密擦除、DDL-in-tx、句柄失效、P95）未通过；§11.5。
- **存储策略**（256MiB/soft-hard、旧 checkpoint 保留 8、硬上限只读/告警、损坏只读）需产品确认；§11.7。
- **WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack`** 范围未裁决；§11.8。
- **§11.9 诚实声明**：stateDigest 固定测试向量、O(N) 性能基准、持久化/store 真机/ArkTS 可执行验证尚未做；需用户许可后建验证代码。保留此声明，不能据此认为已实现/已通过。
- **§11.3 诚实性**：verified_fact/artifact_hint 无通用回执、FileObservation 进程内非持久；AskUser answer 仅 output 文本/AskUserBridge 内存；verified_answer 默认空需适配器；PinConstraint(b) 是显式用户路径而非自动 verified_answer；与 research/54 一致。仅 §11.3 对 PinConstraint(b) 的校验描述仍简写“tool_name/output 前缀/精确 quote”（未提 `callUid join`/`result_status` 拒绝 unknown_resolved_success/`INVALID_PIN_SOURCE`/`PIN_QUOTE_NOT_FOUND`），属 P2 同步。

---

## 2. 残余 P2

1. **P2-58-1 ResumeGc 对 skipped `deleted` 的返回计数**：契约返回 `{deleted,enoent,failed,inlineMarked}`，未说明已 deleted 跳过计入 `deleted`、另设计数还是不出现在返回；orchestrator/测试无法判断幂等跳过是否成功。建议明确（如计入 `alreadyDeleted` 或 `deleted` 并说明）。
2. **P2-58-2 `gc_run_id` 可空/无 CHECK**：`payloads.gc_run_id TEXT NULL`；若 pending_delete 行由旧路径/迁移/异常路径产生且 gc_run_id 为 NULL，ResumeGc `WHERE gc_run_id=payload.gc_run_id` 更新 0 行，freed_bytes 丢失且无审计。建议新写入路径保证 pending_delete 必填，或 NULL 时写 events/审计并归入显式 gc_run。
3. **P2-58-3 freed_bytes 在 unlink 成功但 GC 小事务 CommitUnknown 后重试会少计**：小事务未提交则文件已删，重开 unlink 得 ENOENT、加 0；已释放字节未归集。若契约要求 `freed_bytes` 准确，应在 unlink 前读取 size 并记入 ledger/恢复/小事务；或明确 freed_bytes 仅“GC 确认删除的字节”，允许 undercount 并审计。
4. **P2-58-4 `gc_run_id` 排除未在 §7 排除清单/INV-G1 明列**：§1 第 38 行声明不进 stateDigest，§7 payloads 对象也不含；但 §7 第 317 行排除清单与 INV-G1 仍只写 `file_state/external_path`，建议并列 `gc_run_id` 避免实现方漏排除。
5. **P2-58-5 §11.1/§11.3 同步**：§11.1 未提 AskUser 显式 pin；§11.3 未提 result_status/callUid 拒绝 unknown_resolved_success/双源 INVALID_PIN_SOURCE/可见截断 quote/PIN_QUOTE_NOT_FOUND；建议与 §4 对齐。
6. **P2-58-6 `unknown_resolved_success` 的 AskUser 答案无法 pin**：§4 明确不接受“unknown_resolved_success/用户事后 Resolve 文本”；若 AskUser 在崩溃/恢复后结果最终为 unknown_resolved_success，其答复虽在 transcript 但无 `PinConstraint` 路径、verified_answer 默认空，成为硬约束只能走摘要/note。当前是保守策略，建议在 §4/§11.3 说明此限制或允许经用户显式确认转 pin（需产品裁决）。
7. **P2-58-7 错误码未入册**：`INVALID_PIN_SOURCE`、`PIN_QUOTE_NOT_FOUND`、`INVALID_GC_TARGET` 未在统一命令错误码/响应表列出（若存在）；建议集中列明与幂等/审计要求。
8. **P2-58-8 research/54 标题仍“对 v6.8 §11.3”**：正文已改“v7.0+ 中”，标题未改；另 §11.3 引用 research/54 的实查范围仍以 v6.8 为标题，属元数据不一致。
9. **P2-58-9 §11.6 本轮后更新**：现写“v7.0 已 57；v7.1 待 58”；58 出结果后应更新为“v7.1 已 58 复核（0 P0，2 P1）；下一版待 59/…”；不要沿用“待 58”。
10. **P2-58-10 24 字符 UTF-16 锚点**：同前缀/短消息/代理对仍不唯一；现声明不唯一时保留锚点+宿主审计，可接受，但模型侧无法唯一定位；可考虑模型可见序号/位置（不暴露内部 id）。
11. **P2-58-11 其余延续**：`stateDigest` O(N)/固定向量/性能未测（§11.9）；fact_pruned `reason≤8KiB` 无 DB CHECK、quoteSha256 待复算；Cleanup 首次 effects 与正常 deriveSafeEffects 双路径 at-most-once；`gc_runs.freed_bytes`/`removed_payload_ids` 语义需随 P1-58-1 重写；orphan external 扫描命令/审计未与 ResumeGc 统一；payload `gc_run_id` 列迁移/旧行处理；retained ids/审计遗留。

---

## 3. 必须用户裁决 / 真实证据

- 硬约束产品策略：普通用户消息与 AskUser 答复均需显式 pin/确认 vs 自动识别/提取；AskUser 答复是否必须 UI 显式 pin、用户是否知悉“自动 verified_answer 为空”。
- 是否改造 AskUser/HarnessTools 以自动生成 `verified_answer` 的结构化回执/来源关联；是否接受 `unknown_resolved_success` 的 AskUser 答案不可 pin。
- 存储 256MiB/softLimit/hardLimit、旧 checkpoint 保留 8/显式清理、hardLimit 只读/告警、损坏只读；Cleanup 是否仅清理本次新无引用 payload（P1-58-1 选项）。
- working_notes 未被模型调用时的 240+ 步语义保证/oracle。
- token/成本真实校准（provider usage 样本、安全余量、autoCompactRatio 0.80/5%/recent 20k/内存预算）。
- RDB 真机探针/持久化/加密擦除/句柄失效/P95。
- WorldState/remote opaque compaction/rollout pagination/legacy `ThreadRolledBack` 是否纳入 v1。
- stateDigest 固定向量/O(N)/ArkTS 可执行验证（需用户许可后建验证代码）。

---

## 4. 结论

- **P0：0**。
- **P1：2** — P1-58-1（Cleanup 重选 pending_delete/deleted payload、覆盖 gc_run_id，破坏 deleted 幂等/freed 归集并使 removed_payload_ids 累积）、P1-58-2（§11 用户/证据门禁未过）。
- **是否仍阻塞开工：是。** P1-58-1 是 v7.1 `gc_run_id`/ResumeGc 幂等与 §8 Cleanup 范围的新矛盾，应在规格冻结前修；§11 门禁与用户裁决未过前不得开工。本文件不是通过证书。
- 对 v7.1 的公正判断：57 的 P1-57-1（M_T2 任意源 item 指针/文案）与 P1-57-2（ResumeGc deleted 幂等 + gc_run_id 归集）主体已真实修正，P2 多数处理；剩余问题集中在 Cleanup 的 `removed_payload_ids` 选取范围/`gc_run_id` 首次归属、若干 GC 审计细节与 §11 门禁。**先修 P1-58-1，再进入 §11 用户裁决与独立验证。**

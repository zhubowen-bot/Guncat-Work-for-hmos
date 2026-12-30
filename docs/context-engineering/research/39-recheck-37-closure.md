# 39 — research/37 关闭复核（Round 5 修订 C）

时间：2026-12-31 UTC
复核者：独立对抗审查子代理（`v5-spec-attack`）
复核对象：`design/29-v5-spec-amendments-c.md`（135 行）、`research/38-review-37-disposition.md`，以及同步后的 `design/22`（674）、`design/23`（836）、`design/24`（374）、`design/25`（185）、`design/28`（183）。
口径：`design/29` 为最高优先规范；冲突处以 29 为准。本复核仍分**规范层**（29 是否解决 37 的 P1-A..H）与**实现层**（22/23/24/25/28 是否真正同步、按 23 的 SQL 实现是否仍然生效）。

## 0. 结论

**无 P0。** P1-A/E/F **closed**；P1-B/C/D/G/H **partial**（不是再发现新死循环，而是：29 规范本身有 1 处硬门矛盾（P1-D）、1 处硬阻塞过严（P1-B）；23 的命令 SQL 漏写 29 新增的列/计数（P1-B/C 的落地缺口）；P1-G 的 stateAfter 比较集合不全；24/22/25 又残留若干旧句）。**P1-G 之前的核心状态机/effects/恢复无阻塞，可并行开工；但 validator/base 容量检查/prompt/预算在下列 P1-B/C/D/G/H 落地前不要冻结宿主模型实现。**

| 项 | 判定 | 摘要 |
| --- | --- | --- |
| P1-A 全局 E_OPTIONS 误伤 turn | **closed** | 29 §1 + 23 §4.4 L511/516/527 + 24 §5.1 L295：Turn 不做 handoff-fit；仅 needsCompact 归一并可能 `E_OPTIONS_COMPACTION`；turn 仅 estimate>threshold 与 Arm 硬门；小窗口/大 schema 普通采样可成功。 |
| P1-B Prepare base 容量拿不到文本 | **partial** | 四列已设计（29 §2.2；23 DDL L261-264；23 §4.4 L517 读）。**残余 1（规范过严）**：硬阻塞条件含 `total_tokens > stateAlloc` 与 `host_tokens > hostCap`，但 model atoms 可 `retire`、host atoms 宿主可退役 → 切到更小 handoff/窗口（如 12000→8000）时 base total 因可退役 model 超 stateAlloc 即永久 `BLOCKED_STATE_CAPACITY`，候选本可通过 retire 合法安装。**残余 2（23 落地缺失）**：23 §4.13 安装 INSERT working_states（L660）未写 `user_quote_tokens/host_tokens/model_tokens/total_tokens` → 列默认 0 → Prepare 容量检查恒不触发（P1-H 同步项）。 |
| P1-C 容量失败无限重试 | **partial** | 29 §2.3 完整（capacity_fail_count/capacity_blocked/capacity_fail_before/retry清零/安装清零/orchestrator 规则；23 DDL L106-107/246/385 已有列、L658 有失败计数、L511 有 blocked 返回）。**但 23 落地缺 3 处**：① §4.4 L520 job 插入未写 `capacity_fail_before:CS.capacity_fail_count`（仅 `fail_count_before`）→ 每次新 job 该列为 DEFAULT 0 → `capacity_fail_count=0+1=1` 永远到不了 2 → `capacity_blocked` 永不置位，无限重试仍在；② §4.12 retry 未清 `capacity_blocked/capacity_fail_count`（29 要求清）；③ §4.13 step6 安装、§4.10 step6 RollbackTo 未清 capacity 计数/blocked。按 23 SQL 实现则 P1-C 未关闭。 |
| P1-D 容量上限/默认/inputReserve | **partial** | handoffDefault 自动夹取、`inputReserve` 删除、4096→2742 自动降、容量上限产品明文、长约束 prompt 诚实边界均已写入（29 §2.1/§2.4；24 §5.1 L295）。**残余矛盾**：29 §2.1 L37 `require 1024 <= handoff <= handoffDefault` 与 L47/24 L295“可在 options 显式提高 handoff 直至窗口/输出模型允许的上限”直接冲突——handoffDefault 已是 min(…,12000,(avail−1024)/1.12,…)，options 只能 ≤ 它，也就是**永远无法提高**；于是 userQuoteCap 默认≤2400、硬顶≤~2743（avail≤16384 固有限制），产品提示“提高 handoff/换更大窗口或输出模型”在现公式下不可兑现。另外 handoffDefault 先 floor 再乘 1.12 可能边界差 1 token，应按实际 stateAlloc/summaryAlloc 复算一次。 |
| P1-E refs CJK 低估 | **closed** | 29 §3：quoteDisplayChars=60（CJK 最坏 60 tokens/ref）→ perModelAtomBudget=120+2×60+24=264；modelCap=0.45×stateAlloc=2700 → maxAtoms=10；host 80+1×60+24=164、hostCap=900 → maxHostTotal=5/perFamily=2；24 L137/158/176 同步。残余 P2：24 L109/L156 仍写 host 3/6（与 L176 的 2/5 冲突）；host atom 文本超 80 tokens 的处置未定义。 |
| P1-F 公式字段错误 | **closed** | 29 §4：`workingStates.get(manifest.working_state_id).payload_id` → payloadMeta；`retained_item_seqs_json` 经 branchItems→items→payload_id 解析；行缺失→PROJECTION_UNAVAILABLE 不静默低估；24 §5.1 L301 同步。残余 P2：23 §4.4 没写 base manifest 指向的 working_states 行缺失时返回 PROJECTION_UNAVAILABLE 的只读分支；28 §4 旧字段仍在（被顶部 29 覆盖声明覆盖）。 |
| P1-G CommitUnknown 作废 | **partial** | 29 §5 用 ledger 小信封 `*StateAfter` 对比恢复后状态：RecordCompactionOutput 的 installed/failed_validation/stale 恢复不改写→返回原结果；Prepare/SendArmed 被改→INVALIDATED；核心误伤已修。**残余**：信封列举 `attemptStateAfter/jobStateAfter/manifestId/batchStateAfter?...`，但恢复会改写的状态还包括 `conversation_state.active_run_id`（BeginRun 提交后被 RecoverStore 清空）与 **tool_calls.state**（BeginToolExecution 提交为 executing，恢复改 aborted/unknown；batch 仍 open 故 batchStateAfter 相同）。若这两类不写入 stateAfter，BeginRun/BeginToolExecution 在 CommitUnknown+恢复后会被判“相同→返回成功”，orchestrator 可能视 run 仍 active 或去执行已被判 unknown 的工具。须逐命令枚举被修改状态。 |
| P1-H 漂移簇 | **partial** | 24 已同步大部分（L117 删旧句、L163 错误码含 E_STATE_CAPACITY/E_OPTIONS_COMPACTION、L168 prompt 含 authority:"model"、L176 limits 10/2/…60/2/5、L199/L207/L258/L295/L301/L342/L371 已改）；23 已加列/键/init/#16/§4.4。**仍未同步**：见 §3 清单（23 三处 SQL 漏写、24 L109/L156/L129/L302、22 L259/349/431/469 及 §6.1/§11/§12.3、25 L43/§7#4、28 正文旧公式）。29 §7 的漂移 grep 实际不为空（28 L58 `inputReserve`、L78 旧 9 等，被顶部覆盖声明覆盖但检索会命中）。 |

---

## 1. 必须在"冻结 validator/prompt/预算"前修（P1）

### 1.1 P1-B 修正：容量硬阻塞只应基于不可退役 base
29 §2.2 L55：`user_quote_tokens > userQuoteCap OR host_tokens > hostCap OR total_tokens > stateAlloc → BLOCKED_STATE_CAPACITY`。
**反例**：base manifest 在 handoff=12000（stateAlloc 6000）安装：user_quote_tokens=1500、host_tokens=450、model_tokens=3000、total_tokens≈5400。用户换用摘要模型/窗口使 handoff 自动夹到 8000（stateAlloc 4000；userQuoteCap 1600、hostCap 600、modelCap 1800）。`user_quote 1500≤1600`、`host 450≤600`，但 `total_tokens 5400 > 4000` → 按 29 永久 `BLOCKED_STATE_CAPACITY`；而模型可通过 `retire` 退役 ≥1200 tokens 的 model atom 使候选合法（模型原子可全部 retire；host 原子超 cap 由宿主退役）。同理 `host_tokens > hostCap` 时宿主退役本可解决，却被硬阻塞。
**修**：硬阻塞只判 `user_quote_tokens > userQuoteCap`（user_quote 不可退役的唯一 base）；`host_tokens > hostCap` 由 validator 的 host 退役处理；`total_tokens > stateAlloc` 不作为 Prepare 硬门，而由 validator 在候选（含 retire/退役后的最终快照）上判 `stateRenderTokens ≤ stateAlloc`（超则 E_STATE_CAPACITY 走容量计数）。或计算 `baseIrreducible = user_quote_tokens + min(host_tokens, hostCap)` 判断。同时补 23 §4.13 L660 安装 INSERT 的四列值（`user_quote_tokens,host_tokens,model_tokens,total_tokens` ← validator 返回值），否则列默认 0，检查恒不触发。

### 1.2 P1-C 修正：23 三处 capacity 落地
- 23 §4.4 L520 job INSERT 加 `capacity_fail_before: CS.capacity_fail_count`。
- 23 §4.12 retry：`SET compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0, compact_requested=1`。
- 23 §4.13 install step6：`SET compact_requested=0, force_compact=0, compact_blocked=0, compact_fail_count=0, capacity_blocked=0, capacity_fail_count=0`。
- 23 §4.10 RollbackTo step6：加 `capacity_blocked=0, capacity_fail_count=0`。
（29 §2.3 已规范要求；不补则按 23 实现 P1-C 失效：计数恒 1、blocked 永不置、retry 不清。）

### 1.3 P1-D 修正：解掉 `handoff <= handoffDefault` 与"可提高 handoff"的矛盾
二选一：
- (a) 允许 options 把 handoff 提到物理上限：`handoffMax = min(floor(0.30*effectiveWindow), 12000?, floor((availSummaryOut-1024)/1.12), threshold - system - tools - 256)`；默认 `handoffDefault=handoffMax`；`require 1024 <= handoff <= handoffMax`（去掉 `<= handoffDefault` 等同义重复或把 default 与 max 区分，如窗口/输出允许时 12000 不是硬帽）。并说明 userQuoteCap 最大 = 0.40×0.50×handoffMax ≈ 2743（若 availSummaryOut 恒≤16384）。
- (b) 保留 `handoff <= handoffDefault`：删除“可在 options 显式提高 handoff”及“提高 handoff”UI 建议，改为“user_quote 容量硬顶 ~2400 tokens（默认）/归档或回滚/换会话”；否则 `BLOCKED_STATE_CAPACITY` 的 UI 指引不可兑现。
另：`handoffDefault` floor 后再验 `2*stateAlloc+summaryAlloc+1024 ≤ availSummaryOut`，若因取整差 1 则递减 1–2；`userQuoteCap` 若 <480 时 `maxUserQuoteTokens=min(480,userQuoteCap)` 已写。

### 1.4 P1-G 修正：逐命令 stateAfter 覆盖全部可被恢复改写的状态
在 29 §5 明确 `result_json` 信封必需字段集合：
`attemptStateAfter`, `jobStateAfter`, `batchStateAfter`, **`callStatesAfter`（batchId→callId→state）**, **`activeRunIdAfter`**（BeginRun/FailAttempt/CompleteAttempt/CancelRun/Rollback/Recover 相关）, `manifestId/branchCurrentManifestAfter`, `inputStateAfter`（AcceptInput/CancelInput）等；比较规则 = 对信封中实际记录的每个状态与恢复后 DB 值逐一比较；任一不同 → INVALIDATED。
特别补：BeginRun（active_run_id 被 RecoverStore 清空）、BeginToolExecution（calls executing→aborted/unknown）、CompleteAttempt 无 calls（active_run 清空由 CompleteAttempt 自己已写，Recover 后仍 null 相同；有 calls 时 batch/calls 改变由 batchStateAfter/callStatesAfter 捕获）。测试：BeginRun/tool 的 CommitUnknown 注入。

### 1.5 P1-H 需要清掉的残余（机械）
- **24**：L109 与 L156 仍 `maxHostAtomsPerFamily=3 / maxHostAtomsTotal=6`（与 L176/29 的 2/5 冲突）；L129 `E_OPTIONS`（应 `E_OPTIONS_COMPACTION`）；L38 “authority 一旦创建不可变”旧措辞；L302 仍引 `design/27 §3.5`（可改 `design/29`）。
- **22**：L259 FailAttempt `pre_send` 仍旧“传输层证明从未发出”；L349 “传输失败…fail_count++” 未区分 prepared 不计次/容量独立计数；L431 compaction prepared→job failed 未写 `recovered_prepared` 不计次；L469 “spill 缺失→证据 unavailable” 与 v1 `PROJECTION_UNAVAILABLE` 只读冲突；§6.1/§11/§12.3 仍未同步 27/28/29；顶部未加“修订 C”声明（仅 A/B）。
- **25**：L43 仍用旧函数名 `estimateProjection`（应 `estimateProjectionUpperBound`）；§7#4 仍“summary 默认需冻结”过期（29 §2.1 已冻结）。
- **28**：正文 §2/§3/§4/§7/§9 仍是 B 版旧公式（L58 `inputReserve`、L78 9 atoms、L163 旧 120 code unit）；顶部有覆盖声明可接受，但 29 §7 声称漂移 grep 空实际不为空；建议正文加“作废，见 29”或直接改。
- **29 §7** 漂移脚本：把 `inputReserve`、`perModelAtomBudget.*9`、`三次` 等也纳入，并在 28 上也跑。

---

## 2. 可并行、不阻塞宿主模型第一版（P2 / 不影响正确性）

1. 24 L109/L156 旧 host 上限（属 §1.5）。
2. 29 §2.2 `baseIrreducible` 未定义（`working_states` 四列中无此列）；建议明确只用 user_quote_tokens；或加 `base_irreducible_tokens`。
3. 23 §4.4 缺 base working_states 行缺失 → `PROJECTION_UNAVAILABLE` 只读分支（29 §2.2 有；F 残余）。
4. host atom 文本超过 `maxHostAtomTextTokens=80` 的处置（截断/拒绝/不计入 host cap）未定义；template 文本长度需有界。
5. `summaryMaxOutputTokens` 若 options 覆盖 >16384：`availSummaryOut` 恒 min(…,16384) 则不能 >16384；29 §2.1 行 31 写“options 可用更小值覆盖”只小不大——如产品确需增大需显式开放并重算 handoffMax。
6. `BLOCKED_CAPACITY_RETRY_NEEDED` 与 manual `RequestCompaction`：capacity_blocked=1 时 manual 应返回同一码（现仅 compact_blocked 处理）；`BeginRun` 不拦 capacity_blocked 可接受。
7. `capacity_fail_count` 只在 `RecordCompactionOutput` 容量失败路径递增；若未来别处产生容量失败需统一。
8. 24 §3.4 prompt 长约束句与 29 §2.4 对齐（现已一致）；retained 截断标记与 working_states 四列口径（render vs raw）需在 validator 实现注释中固定。
9. 28 顶部覆盖声明已够；若要 grep 空需清正文（§1.5）。

---

## 3. 逐项关闭表（相对 37）

| 37 项 | 状态 | 处置位置 |
| --- | --- | --- |
| P1-A | **closed** | 29 §1；23 §4.4 L511/516/527；24 §5.1 L295 |
| P1-B | **partial** | 29 §2.2；23 DDL L261-264、§4.4 L517；缺 23 安装四列写入；硬阻塞 total/host 过严 |
| P1-C | **partial** | 29 §2.3；23 DDL/§4.4 L511/§4.13 L658；缺 job.capacity_fail_before、retry/install/rollback 清零 |
| P1-D | **partial** | 29 §2.1 L31-49、§2.4；`handoff<=handoffDefault` 与“可提高 handoff”矛盾；上限~2743 |
| P1-E | **closed** | 29 §3；24 L137/158/176；残 L109/L156 漂移 |
| P1-F | **closed** | 29 §4；24 L301；残 23 缺 PROJECTION_UNAVAILABLE 分支 |
| P1-G | **partial** | 29 §5（RecordCompactionOutput 正确）；stateAfter 缺 callStates/activeRunId |
| P1-H | **partial** | 24 大部已改；23 三处 SQL；22/25/28 残余 |

## 4. 是否还有阻塞宿主模型第一版的 P0/P1

- **P0：无。** P0-N1/P0-1/2/5 上轮已关；P0-3/4 由子配额+确定性阻塞+容量独立计数处理（P1-C 的 23 落地缺口只是让容量失败仍无限重试，不是数据破坏；按 29 规范实现则关）。
- **冻结 validator/prompt/预算之前必须修（P1）**：**P1-B**（只对 user_quote 硬阻塞 + 23 写四列）、**P1-C**（23 写 capacity_fail_before 与 3 处清零）、**P1-D**（handoff 上限矛盾；明确容量硬顶/自动夹取取整）、**P1-G**（stateAfter 补 callStates/activeRunId）、**P1-H**（23 三处 + 24 L109/L156 + 22/25 旧句）。这些都是小改动、可一次 Round 6 清完。
- **可并行（无需等）**：`txn_ledger`/actor/effects 幂等/CommitUnknown 先恢复（P0-1/2 已关）、RecoverStore、工具批次/取消/回滚/分支、payload_refs/GC 表结构、projection 渲染结构、测试框架与故障注入；**P1-A closed**，小窗口 turn 已可正常建模。P1-E/F 已关，可写 validator 的限值与公式；仅 P1-B/C/G/H 改动会影响 validator 的 base 检查/容量字段/result 信封/23 SQL，本轮 6 项落地后即可冻结实现。

## 5. 建议 Round 6（小、机械、可一次完成）

1. 29 §2.2 硬阻塞改 `user_quote_tokens > userQuoteCap`（或 baseIrreducible），`total/host` 交由 validator；23 §4.13 L660 INSERT 写四列。
2. 23 §4.4 加 `capacity_fail_before`；§4.12/§4.13 step6/§4.10 step6 清 `capacity_blocked/capacity_fail_count`（按 29 §2.3）。
3. 29 §2.1 二选一解 handoff 上限矛盾；定义 handoffMax/default；UI 容量文案与实际可达 cap 一致；floor 取整复验。
4. 29 §5 逐命令 stateAfter 字段表（加 `callStatesAfter`、`activeRunIdAfter`）；补 BeginRun/BeginToolExecution CommitUnknown 向量。
5. 清 P1-H 残余（24 L109/L156/L129/L302；22 L259/349/431/469 与 §6.1/§11/§12.3 或加“以 29 为准”逐条标注；25 L43/§7#4；28 正文旧公式或作废标注）；重跑漂移 grep 到空。
6. 宿主模型回归：29 §8 的 8 条 + 新增：base total 含可退役 model 时换小 handoff 应允许（retire 后安装，不 BLOCKED）；BeginRun/BeginToolExecution CommitUnknown 返回 INVALIDATED；capacity 2 次→blocked→retry 清→成功。

---

*复核基于 2026-12-31 上述行号快照。核心架构与不变量已连续三轮收敛，本轮无 P0；剩余均为可机械收口的 P1/P2。*

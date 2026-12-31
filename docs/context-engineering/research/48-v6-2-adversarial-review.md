# 48 — Lean v6.2（design/32）独立红队复审：47 号 P0/P1 关闭度与新反例

时间：2026-12-31 UTC（Round 15）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（revision `3fa91a0d...`，291 行）
依据：本人 `research/47`、`research/43`、`research/44`、`research/29`、`design/21`、Codex HEAD `260a94b360` 抽查。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：design/32 对 47 的核心修正是真实有效的——**47 P0-31-2（异步两阶段）、P0-31-3（单次 generation/字段）、P0-31-4（items 不可变 + item_delivery per-thread + 父 archived）、P0-31-5 的大部分（逐 edge 路径、before/after 边界、事实复制、在飞 fork 阻塞）已落地**；T_tail 的简单工具尾、abandon 覆盖全部 covered_input_ids（仅 INV）、abort_reason、EndRun、deriveSafeEffects、0.80/5% 阈值、Memory Facts 上限/snapshot/note_kind/fact_events、存储默认 256MiB 都已写入。但**仍有 5 条 P0、10 条 P1**：其中 P0-32-1（输入/取消/未知裁决整节缺失）、P0-32-2（T_tail 仍只认尾部）、P0-32-3（fork 派生 checkpoint 把 M_T2 放末尾 + raw 展开对祖先目标过取）、P0-32-4（单段摘要窗口死锁）、P0-32-5（stateDigest 定义消失）会直接导致常见路径不可实现或错误。**仍阻塞开工**，建议出 design/33 精确修订，不建议现在写代码。

---

## 0. 47 号 P0/P1 逐条复核

| 47 项 | design/32 处理 | 判定 |
|---|---|---|
| P0-31-1 工具尾保留/NO_WORK | §3.4 T_tail；向量末尾；T_tail 纳入摘要输入；hasWork 改 unansweredToolBatchAtTail | **部分关闭**：简单尾已修；尾被 pending user 遮蔽 / P 排在 T_tail 前 / 不含 reasoning → P0-32-2 |
| P0-31-2 异步压缩两阶段/`running` | §3.1 Prepare 返回 COMPACTION_REQUEST/TURN_PLAN/NO_WORK/BLOCKED；Arm→RecordCompactionResult 安装；状态枚举无 running；CanSample 查 prepared/armed | **核心关闭**；但输入/取消/Resolve 整节缺失（P0-32-1），`delivery_unknown` 不在枚举 |
| P0-31-3 单次 CAS/schema | 单次 `generation=generation+1`；`base_checkpoint_id`/`carried`/`covered ids`/`request_digest` 已加列；schema 字段基本齐 | **基本关闭**；CAS WHERE 缺 `head_sequence=:baseHead`、request_digest 两套定义（P1-32-1）；stateDigest 缺失（P0-32-5） |
| P0-31-4 items 不可变/跨 fork 共享 | `item_delivery(thread,item)`；inputs 不随交付改变；T1 archived；fork 复制前缀 delivery 行 | **基本关闭**；`inputs` 无 owner、pending accepted 跨 fork 归属未定（P1-32-3）；working_note source 缺失（P1-32-4） |
| P0-31-5 fork 路径/cut/记忆/在飞 | `pathRawItems` 逐 edge；before/after；T1 archived；facts 过滤+复制+incomplete；ForkThread 前置安全边界 | **部分关闭**：M_T2 置尾使 regenerate/工具尾 NO_WORK；raw 展开对祖先目标过取；边界 before user 对 regenerate 不适用 → P0-32-3/P1-32-3 |
| P1-31-1 Run 生命周期 | CompleteAttempt 无 calls 清 active_run；EndRun；FailAttempt/Cancel/Recover 清 | **基本关闭**；RecoverStore 无条件清 active_run + CommitUnknown 封口后无 SamplingAvailable（P1-32-2） |
| P1-31-2 Abandon 覆盖全部 covered | 仅 INV-I1 写“abandon 排除 covered_input_ids 中所有仍 pending”；`ResolveDeliveryUnknown` 命令/状态转移仍缺失（见 P0-32-1） | **未关闭**（只有不变量，无命令） |
| P1-31-3 abort_reason/稳定 ID/call_id | `abort_reason` 列；sha256 稳定 payload/item ID；`call_uid=batch:ordinal`；provider_call_id 不跨 batch 唯一；迟到结果审计 | **关闭** |
| P1-31-4 已提交未派发 effects | `deriveSafeEffects` + RecoverStore 封口/不自动启动工具 | **大部分关闭**；RecoverStore 清 active_run 使 sealed outputs 无 SamplingAvailable；无关 CommitUnknown 结束活跃 run（P1-32-2） |
| P1-31-5 阈值/grace | 0.80/5%；threshold 默认 < hard；grace_remaining；compactions_in_run；max 2；示例 | **大部分关闭**；小窗口仍 threshold==hard（P1-32-7）；单段摘要窗口死锁（P0-32-4） |
| P1-31-6 跨模型/协议 | profile/request_digest 绑定 Arm；projectVisible 纯函数；切换缓存失效；prepared→STALE；armed 阻止改配置 | **大部分关闭**；request_digest 定义冲突、ExcludeInput/内存事实在 armed 阶段未重验（P1-32-1/P1-32-8） |
| P1-31-7 Memory Facts 上限/snapshot | per-family 8、total 64、pinned 32、snapshot≤16KiB、note_kind、fact_events、fork 复制 | **基本关闭**；working_note source_item_id 未定义（§2.5 要求全部带 source）；user_directive 准入；copied 事件 active 派生（P1-32-4） |
| P1-31-8 §12 未关闭项 | 仍在 §11.1-5/7：硬约束产品、notes oracle、verified 回执、token 校准、真机探针、存储默认/只读 | **未关闭**（诚实列为阻塞） |
| P1-31-9 Fork in-flight/父 archived | T1 archived/closed、ForkThread 阻塞 in-flight、active_run null | **关闭**（M_T2 置尾等残余见 P0-32-3） |
| P1-31-10 存储预算 | 默认 256MiB、soft 0.8/hard、写死策略、240+ 模型、Cleanup | **部分关闭**：softLimit 置 `status='storage_pressure'` 后 Prepare/CanSample 要求 active → 与“任务可继续”矛盾（P1-32-5） |
| P1-31-11 schema/审计 | price_book 表、events.payload_ref、recovery_runs.txn_id、fact_events、price 键 | **大部分关闭**；stateDigest/digestView 定义消失（P0-32-5） |
| P1-31-12 摘要分段/命令边界 | 改为单段摘要（不 chunk），超 summaryWindow→BLOCKED_SUMMARY_WINDOW；RecordCompactionResult 唯一安装 | **未关闭**：单段+默认 summaryWindow 在小/中窗口阈值附近阻塞（P0-32-4） |

---

## 1. 剩余 P0（阻塞；必须先修订）

### P0-32-1 输入/交付/取消/未知裁决整节在 design/32 缺失；`ResolveDeliveryUnknown`、`AcceptInput`、`CancelRun` 状态、`delivery_unknown` 均无定义

- **前置状态**：`outbound_attempts.state`（§1.10）允许 prepared/armed/finished/failed_pre_send/failed_response/failed_validation/rejected/unknown/abandoned/cancelled_pre_send/cancelled_unknown，**无 `delivery_unknown`**；`FailAttempt`（第 137 行）却写“unknown→delivery_unknown（turn 阻塞采样）”；`INV-I1`（第 272 行）写“abandon 排除 covered_input_ids 中所有仍 pending 的 item；retry_consent 新 attempt”，但全文档 grep 不到 `ResolveDeliveryUnknown`、`AcceptInput`；`CancelInput`/`ExcludeInput` 仅第 30 行一句；`CancelRun` 仅第 190 行“清 active_run_id”与第 207 行工具映射；`abandoned` 状态无任何命令会设置。
- **触发**：任何 armed turn 响应丢失/崩溃（`FailAttempt(unknown)` 或 RecoverStore armed→unknown）；或用户 CancelRun 一个 prepared/armed turn/compaction；或用户选择 abandon/retry_consent。
- **问题**：
  1. `CanSample`（第 191 行）/`PrepareSampling`（第 100/106 行）把 `unknown`/`cancelled_unknown` 当作阻塞；但**没有 `ResolveDeliveryUnknown` 命令**把它们转成 `abandoned` 或新 attempt。`FailAttempt` 产生 unknown 后，系统只能永久 `BLOCKED_UNRESOLVED_TURN_ATTEMPT`，直到手工改库——崩溃恢复后最常见的 armed 场景即卡死。
  2. `delivery_unknown` 不是合法 state；若把 FailAttempt 的 `delivery_unknown` 映射为 `unknown`，仍需 Resolve；若新增 `delivery_unknown`，CanSample/枚举/Recovery 都要改。
  3. `CancelRun` 对 armed turn/compaction 的转换未写：若只清 active_run 不转 attempt，attempt 仍 armed，随后 Prepare 被 `BLOCKED_UNRESOLVED_TURN_ATTEMPT` 永久阻塞；若转 `cancelled_unknown`，同样缺 Resolve；若转 abandoned，缺命令。prepared turn 也无 `cancelled_pre_send` 转换。`compaction prepared/armed` 的 cancel 转换同样缺失。
  4. abandon/retry_consent 的 `covered_input_ids` 语义只在不变量里；`inputs` 行状态（accepted/materialized/cancelled）不随排除；`item_delivery` excluded 由谁、在哪个事务、对哪些 item 写，未定义。47 P1-31-2 实际未关闭。
- **必须修订**：补回并更新设计/31 §4 的输入/投递节（明确非 v5）：`AcceptInput`（幂等、acceptance_order）、`CancelInput`（accepted→cancelled）、`ExcludeInput`（item_delivery pending→excluded，仅当前 active thread）、`CancelRun`（turn prepared→cancelled_pre_send、armed→cancelled_unknown、compaction 同理、工具按 §6；清 active_run 但不删 inputs/items）、`ResolveDeliveryUnknown(attemptId,{action:'abandon'|'retry_consent'})`：attempt 必须 unknown/cancelled_unknown → abandoned；abandon **把 covered_input_ids 中全部仍 pending 的 item_delivery 置 excluded**；retry_consent 保留 pending、新 requestId；记录 resolution/审计；`delivery_unknown` 与 `unknown` 二选一并统一枚举；补“armed 崩溃→重启→Resolve→新 turn”“CancelRun prepared/armed”“abandon 后旧 pending 不再重发”测试。

### P0-32-2 T_tail 仍只认 E 的尾部、P_pending 固定排在 T_tail 前、且不含 reasoning → 47 P0-31-1 未完全关闭

- **前置状态**：工具批已封口，outputs 在 E；`active_run` 仍为 R。一个 pending accepted 的用户消息 U 在工具批之后被物化（例如 tool seal 后首次 Prepare 物化 U 并创建 turn attempt，但该 attempt 收到服务端错误 `failed_response`，`FailAttempt` 清 active_run；U 仍是 `item_delivery pending`，位于 outputs 之后、E 的尾部）。或更一般：E 中最后一批未回答 tool outputs 之后又出现了 pending user items。
- **触发**：`windowEstimate > threshold` 或手动 `/compact`，`buildReplacement` 执行。
- **问题**：
  1. §3.4 第 148 行 `unansweredToolTail(E)` 只在 **“E 尾是 function_call_output（或连续 outputs）”** 时成立；上述 E 尾是 pending user U，T_tail 为空。outputs 只进入摘要模型的自由文本输入，**不进入 replacement 向量，也不在 P（仅 user_message）/R（仅 user）** → 工具结果原文被丢；虽然 E 尾是 U 使 `hasWork` 为真（不会 NO_WORK），但模型只看到摘要，精确文件内容/报错/行号丢失。
  2. 即使把检测改成“E 中最后一组未回答工具批”，第 155 行固定顺序 `[M]+R_user+[S]+P_pending+T_tail` 会把 **位于 outputs 之后的 P 排到 assistant calls/outputs 之前**，把原时间序 outputs→U 反转成 U→assistant calls/outputs；模型看到的 tool call/output 配对仍然存在，但用户插话位置错位，可能把先前的用户消息误当工具调用前的指令。
  3. T_tail 定义只含 `assistant message + function_call + function_call_output`，**不含 `reasoning` 项**（第 26 行 schema 有 reasoning 种类）。若最新工具调用 assistant 回合含 reasoning，压缩后该 reasoning 被丢；对要求回传 reasoning/encrypted 的协议（或依赖 reasoning 的后续工具调用），可能破坏协议或丢上下文。T_tail 名为“原样”，实际不完整。
  4. 若未回答工具批之后被 **fork**（允许 `after 完整工具批最后 output`），fork 派生向量把 M_T2 放最后（见 P0-32-3），T_tail 被 M 遮住，T2 也 NO_WORK。
- **必须修订**：把“未回答工具批”定义为 **E 中最后一组 assistant calls + 其全部 outputs、且其后没有 assistant 响应**（不要求位于 E 尾）；T_tail 取该组全部原始 items（含 reasoning/assistant message/function_call/全部 outputs），按原投影顺序；P_pending 中若 item 的原位置在 T_tail 之后，应排在 T_tail 之后（或按原 seq/投影顺序合并，不只固定 P 前）；`unansweredToolBatchAtTail`/`hasWork` 同步改为查找该组；补“tool 封口→物化 U→failed_response→压缩”“先 tool outputs 后用户插话”“reasoning+tool calls 压缩”三组测试。

### P0-32-3 Fork 派生 checkpoint 把 M_T2 放末尾，且 raw 展开对祖先目标过取 → 47 P0-31-5 未完全关闭

- **前置状态 A（继承路径尾部遮蔽）**：T1 在 checkpoint C 之后有 suffix user U（seq=12）；用户 `ForkThread({boundary:{kind:'after_item', item_id:U}})` 做 regenerate（或 `before/after assistant final` 后仍留未回答工具批）；按 §2.4 第 75/81 行，T2 派生向量 = `parent.replacement_ids（过滤 excluded、去旧 M_C） + raw_suffix_prefix（含 U / 工具 items） + [M_T2]`，**M_T2 永远是最后一个 item**；`installed_through=M_T2.seq`。
- **触发**：T2 首次 `BeginRun/PrepareSampling`。
- **问题**：
  1. `visibleHistory(T2)` 尾项是 `M_T2`（memory_context），不是 U/tool output；`hasWork = pendingAcceptedInputs>0 OR visibleTailIsUserMessage(E) OR unansweredToolBatchAtTail(E)`（第 116 行）全为假 → 返回 `NO_WORK`，`BeginRun` 虽因“visibleHistory 有 user_message”启动，Prepare 又 NO_WORK/EndRun。**regenerate 分支不会对保留下来的 U 重新生成回答；工具尾分支不会回答 outputs**；用户必须再发一条新消息（旧 U 会保留并和新消息一起送），分支语义错。
  2. 常规 `buildReplacement` 把 `M_new` 放 **最前**（第 155 行）；fork 派生 checkpoint 把 `M_T2` 放 **最后**（第 75/79/81 行），两种投影形状不一致；M 在末尾还会遮住 `T_tail` 与 user 尾，使 `hasWork`/`unansweredToolBatchAtTail` 失效，缓存也不稳定。这是新引入的确定性问题，不是风格。
  3. **前置状态 B（raw 展开祖先目标过取）**：T0 有 seq 1..10，T1 在 C=5 fork（T1 base=5，T1 自有 6..8）；T1 当前 checkpoint C 已安装（如 installed_through=8），向量保留了一条 **T0 的 user item seq=3**；用户对 T0 seq3 做 `before_item`（编辑）或 `after_item`。按 §2.4 第 78 行 `raw_prefix_items = pathRawItems(T1, cut=T1 target raw seq 之前)`；`pathRawItems(T1, cut)` 对祖先 T0 仍按其 edge cut `T1.fork_cut=5` 取段（不是 target cut），于是 `before_item(T0 seq3)` 的 raw prefix = **T0 1..5**（包含 target 之后的 T0 4,5），`after_item` 同样多取 4,5；`fork_cut_sequence=5`。T2 因此包含用户已切掉的 T0 4,5（可能是旧 user/assistant 消息），分支不是可见前缀。
  4. T2 的 `sampled_through_sequence`/`base_sequence` 在 fork 事务中未写（`thread_state` 表无默认），raw 路径 `base_sequence` 是否等于 `fork_cut_sequence` 未确认；仅影响审计/派生 consistency，见 P2。
- **必须修订**：
  - 继承/raw 派生向量统一把 **M_T2 放最前**（与常规 `[M]+R+S+P+T_tail` 一致：`[M_T2] + parent.replacement_ids.filter(kind!='memory_context') + raw_suffix_prefix`；raw 路径 `[M_T2] + raw_prefix_items`）；或把 `hasWork`/T_tail 检测改为按“最后非 install_artifact item”计算；二者至少做一项并测试。
  - raw 展开不能只用 `pathRawItems(T1, cut=target raw seq)` 的 leaf cut：对 **祖先拥有的目标 item**，应取“沿路径到 target 所在 thread 的边 cut=target seq，之前的边按各自 C_N，后代为空”的 raw 前缀；或更简单：从 `visible prefix` 的 item ids 反查其 raw path 位置（`pathRawItems` 按 item id 边界截断）。排除 install_artifact；验证 T0 1..5 / T1 6..8 / T2 再 fork 的向量。
  - 补“fork after U regenerate”“fork after tool outputs”“fork before/after 祖先 item（T0 seq3）”三组用例；并在 §2.3 允许边界里补 `after_item user_message`/`before_item assistant` 的 regenerate 说明（当前只写 before user（编辑/重生成））。

### P0-32-4 单段摘要 + 默认 `summaryWindow=当前主模型窗口`：32k/128k 阈值附近易 `BLOCKED_SUMMARY_WINDOW`，无分段/回退出口

- **前置状态**：`summaryContextWindowTokens` 未配置 → 第 101 行“默认当前模型 contextWindow”；主模型 32k（maxOutput 4k, safety 1.6k）：`hardWindow=26.4k`, `threshold=25.6k`；E 估计到 threshold 25.6k（已含旧 M/最近内容）；当前 Memory Facts 渲染额外约 2k（pinned 1k + notes 1k），summary 固定 prompt/overhead 约 0.5k；`summaryMaxOutputTokens` 4k。第 158 行摘要输入 = E 完整投影 + memory facts 渲染；第 101 行要求 `summaryPromptEstimate + summaryMaxOutputTokens <= summaryWindow`。
- **触发**：自动阈值触发（`needsCompact=true`）或手动 `/compact`，CreateCompaction 前置检查。
- **问题**：上述数字下 `summaryPromptEstimate≈25.6+2+0.5=28.1k`，`+4k=32.1k > 32k` → `BLOCKED_SUMMARY_WINDOW`，不创建 attempt；`needsCompact` 仍为真、`windowEstimate(≈25.6+2)>threshold` 且无 grace（未安装），`Prepare` 既不压缩也不发 TURN_PLAN → **任务卡在阈值，无法继续**。128k（E 102.4k + memory 15k + prompt 1k + maxOut 8k =126.4k，接近/超 128k）同样可能；1M 因余量大通常可。design/32 已删除 47 所要求的 chunking（第 246 行“summary 单段由 §3.2 限制”），又没有默认更大的 summary model/window 或缩小覆盖范围/降级出口，形成确定性/高概率死锁。summary 输入与 E 都含密码/约束等大块，内存事实渲染重复 old M 更放大；`summaryWindow` 可配置但默认就是主窗口。
- **必须修订**：给出小/中窗口可收敛的默认策略：①默认 summary 模型/窗口大于主窗口（例如至少 `threshold + memoryBudget + maxOut + promptMargin`），并在 profile 校验；或②保留受控分段摘要（staging 表/中间摘要文本/每段 usage）并允许在 summaryWindow 内处理；或③明确在 summaryWindow 不足时先缩覆盖范围/只压一部分（保留 T_tail/最近 user），不直接 BLOCKED；并给 32k/64k/128k 的具体数值与测试，保证 `Prepare` 在阈值处至少有一条可执行路径。`BLOCKED_SUMMARY_WINDOW` 不能成为默认 32k/128k 的常态。

### P0-32-5 `stateDigest`/`digestView` 定义在 design/32 中消失，CommitUnknown 的 `postDigest` 比较不可实现

- **前置状态**：§7 第 215 行 txn_ledger 存 `resultDigest?/postDigest?`（≤4KiB）；第 227 行“取 stored postDigest 与当前 `digestView(view)` 比较”；§10 INV-R1 同；`recovery_runs.pre_digest/post_digest`；**全文档 grep 不到 `stateDigest`/`digestView` 的定义或字段集合**。design/31 §9 原有 `stateDigest v1` 定义（conversation_state/threads/thread_state/items 元数据/checkpoints/inputs/outbound_attempts/tool_batches/tool_calls/retained_facts/payload 计数），design/32 标 superseded 且未重述；第 7 行只说未重述细节“不自动沿用 v5”，未说保留 design/31。
- **触发**：任何 CommitUnknown 的提交/恢复裁决；recovery 审计。
- **问题**：没有字段集合、canonicalJson 规则、是否包含 item_delivery/inputs/facts/events/tool outputs、是否含正文/version 的约定；实现无法计算 `postDigest`，也无法判断“恢复前后相同/INVALIDATED”；`recovery_runs.pre/post_digest` 与审计“恢复一致性”无定义。47 P1-31-4 的 effects 关闭依赖 postDigest 分支；此定义缺失使其无法验证。
- **必须修订**：恢复并更新 stateDigest v1 定义（必须包含 item_delivery 按 thread、inputs、retained_facts/fact_events 的 active 摘要、tool abort_reason/result_hash、checkpoint 当前指针、presence/version；明确不含正文/remote payload；给出 canonical 顺序/哈希/测试固定向量）；`result_json` 的 `postDigest` 生成与 `digestView` 同一规范；`recovery_runs.pre/post_digest` 记录；补“CommitUnknown same/different”测试。

---

## 2. 剩余 P1（开工前必须处理或明确接受）

### P1-32-1 安装 CAS 的 WHERE 缺 `head_sequence=:baseHead`；`request_digest` 两套定义；armed 阶段可见/事实变更未复验

- §3.4 第 160-161 行安装 SQL 的 `WHERE` 仅 `generation=:baseGen AND current_checkpoint_id IS :baseCp AND status='active'`；INV-P3（第 265 行）与 §3.3 第 125 行都要求 `head=baseHead`。应在 UPDATE 加 `AND head_sequence=:baseHead`，否则 INV 与实现不一致（单写者目前可能靠前置检查，但 CAS 契约不成立）。
- `request_digest` 定义冲突：§3.1 第 101 行 compaction = `sha256(profile + visible item ids + memorySnapshot + promptVersion)`；§5 第 193 行 = `sha256(profile_fields + active_thread_id + visible item ids + covered ids + pending accepted ids)`（不含 memorySnapshot，含 pending/active_thread/covered）；§3.3 第 125 行 Arm 校验的是 `(profile_hash, visible projection hash, covered ids)`。同一字段三种公式，无法实现 Arm/STALE_PLAN 判定。
- 压缩 attempt armed 后、RecordCompactionResult 前，`ExcludeInput` 可改 item_delivery（可见前缀变化但 head/generation 不变），`PinConstraint`/`SaveNote` 可改 memory；§3.4 用安装时的 E/当前 Memory Facts 重建，而摘要 prompt 是 Arm 前构建的；No requestDigest/visible hash 复验。要么这些命令在 armed compaction 时阻塞/使 attempt STALE_PLAN，要么定义安装前重算/重摘要；不允许“摘要基于旧 E，向量按新 E”静默混装。
- 另：`ArmAttempt` 对 compaction 的 `actual + maxOutput + safety <= contextWindow` 用 summary profile/window，但 `actual` 估算与 §3.1 promptSpec 是否同源（E 完整投影 + memory）未写；由 committed 行重建可能大于 Prepare 估算。
- 修订：加 head CAS；统一 request_digest 公式（建议包含 profile_hash、thread、visible prefix hash、covered ids、memory_snapshot hash、promptVersion）；明确 Exclude/Pin/SaveNote 在 armed compaction 期间的规则；复核 Arm 预算。

### P1-32-2 `deriveSafeEffects`/RecoverStore 仍会吞掉“已提交但封口后应继续”的 run；无关 CommitUnknown 会清 active_run

- 第 230 行 RecoverStore 无条件 `active_run_id=NULL`（及第 232 行）；第 218/220 行 `deriveSafeEffects` 只在“run 仍 active”时给 `SamplingAvailable`。若 `RecordToolResult` 的最后回执事务已提交（batch sealed）但 `SamplingAvailable` 未派发，CommitUnknown 后 RecoverStore 清 active_run，batch 已 sealed、T_tail 在 E 尾；`deriveSafeEffects` 无法给出 SamplingAvailable（run 已不 active），orchestrator 只收到 `UI_RunStateChanged`，不会对已封口 outputs 自动开新 run/Prepare → 模型不再回答工具结果，直到用户最终操作。`AcceptInput` 等无关命令 CommitUnknown 也会杀当前 run（RecoverStore 清 active_run），即使原事务已提交且 run 本可继续。
- 第 219 行“tool_batch open + attempt finished + calls pending + no executed_txn → RecoverStore aborted”对 normal path 也成立（CommitAttempt 提交后、StartToolCalls 派发前），但 normal path 仍派发 StartToolCalls；deriveSafeEffects 不能从状态本身区分“恢复/未知”和“正常待派发”。要明确它的调用上下文/flag，否则可能重复启动或误把正常提交的 pending calls 当恢复而 abort。
- 修订：RecoverStore 仅在需要时清 active_run（例如由 committed 状态判断 run 是否仍可继续；或在 Run 被取消/错误时保留 marker）；`deriveSafeEffects` 增加“sealed batch + T_tail + 无 active_run，但 run 处于可继续状态 → SamplingAvailable/自动 BeginRun”的规则；无关 CommitUnknown 不应终止 run，或明确这是产品选择并给 UI 恢复入口；deriveSafeEffects 的 normal/recovery 限定写清；补 CommitUnknown 于 `RecordToolResult`/`CompleteAttempt`/`AcceptInput` 的测试。

### P1-32-3 fork 语义残余：regenerate 边界、pending accepted 输入、T2 水位/初值

- 第 2.3 行“允许 before user_message（编辑/重生成）”：编辑 U 是 before U；regenerate 回答应是 **包含 U（after U / before assistant answer）**。按字面 before U 做重生成会把 U 一起丢掉；`after_item` 通用但未列入允许清单。补 `after_item user_message` / `before_item assistant` 规则，并给 `ForkThread` 的调用映射。
- `inputs` 仍是全局表（无 owner_thread_id）；ForkThread 前置未检查、事务未处理 **accepted 未物化输入**。T1 归档后这些输入会在 T2 下一次 Prepare 被物化（归 T2）还是应取消/归 T1，未定义；若队列 input 是 T1 的待发插话，可能被带进分支。明确：accept 时记录 owner/thread，fork 时按策略 cancelled 或迁移。
- fork 事务（第 67 行）未写 T2 `thread_state.sampled_through_sequence`、`base_sequence`（raw 路径）初值/`generation`；`thread_state` 表无默认；T2 recovery/审计可能读到 NULL 或 0，与已复制 sampled items 不一致。补 `sampled=max(prefix sampled item seq/0)`、`base=fork_cut_sequence`、`generation=0`。
- §2.4 第 81 行旧 M 过滤/注入 M_T2 与第 75 行 order 需与 P0-32-3 一并修；T2 `M_T2` 的 seq、`installed_through`、head/next 已写，但 M 位置决定 tail/TT 判定。

### P1-32-4 Memory Facts 残余：working_note 无 source_item_id、user_directive 准入、fact_events active 派生、pinned>32

- **working_note**：§2.5 第 87 行要求“所有 pinned/user_directive/verified_fact/artifact_hint/working_note 均带 source_item_id 且其在 prefix”；但 `save_note({note_kind,text,refs,supersedesFactId})`（§4 第 170 行）**没有 source_item_id**，`retained_facts` 列可空。若按表插入 NULL，fork 规则把 note 全部排除（notes 不进 T2）；若取 refs[0] 为 source，需写明。建议 `source_item_id = refs[0].itemId` 并要求 refs 非空，fork 校验 refs 全在前缀。
- **user_directive**：family 存在、R_user 跳过其 source、fork 复制，但 §4 的“Host facts”没有 `user_directive` 的准入命令/触发规则（谁、何时、从哪条消息、quote 如何选）；family 可能永空或实现自创。补 Pin/Directive 命令语义或明确 v1 不自动创建。
- **fact_events active 派生**：`active=无 retired/excluded/superseded 事件且未被 related 取代`。`copied` 事件带 `related_fact_id=copied_from`（原 fact）；若“被 related 取代”不区分 event_type，新 copied fact 会被误判不 active。必须限定只有 `superseded` 的 `related_fact_id` 才算取代；`retired/excluded` 的 related 语义说明。`assistant_commitment` 声称独立预算但被并入 other 的 8/64 与 memoryBudget；要么独立或删“独立”。
- **pinned>32/33rd**：超过 32 条 pin 的 `PinConstraint` 是拒绝（UI 提示）还是 evict？`pinnedTokens>hardConstraintBudget` 已在 install/Prepare 拦截；条数 32 应同 PinConstraint 拦截；未写。
- **旧事实行/事件**：`retained_facts` 追加式 + `fact_events` 无 GC；240+ 步多次 supersede/retire 后行数/DB 增长进存储预算（§8 模型未计）；旧 checkpoint 清理不清理 facts。给上限/清理策略（至少计入预算）。
- 补 1000 短 note/重复 supersede/fork notes/pinned 33 测试。

### P1-32-5 存储 softLimit 与 `status='storage_pressure'` 自相矛盾；清理旧 checkpoint 的父引用未处理

- 第 241-242 行：`softLimit` → `conversation_state.status='storage_pressure'`；禁止新压缩安装与大 external；**“允许继续小写入/读取/导出/清理”**，工具结果过大时“任务可继续但不声称完整证据”。但 `PrepareSampling` 前置（第 106 行）要求 `status active`；`CanSample`（第 191 行）要求 `conversation.status='active'`；`BeginRun`（第 188 行）同样。于是达到 softLimit 后 **所有 Prepare/采样/工具结果后的下一请求都被阻塞**，任务无法继续，与“任务可继续”直接矛盾；且“禁止新的压缩安装”会让本就超阈值的上下文无法压缩下降。要么 `storage_pressure` 不阻断 Prepare/CanSample（只禁大 external/压缩），要么明确 soft=停止任务并修正文案/预期；两者不能并存。
- 第 244 行 `CleanupOldCheckpoints`：旧 checkpoint 可被当前/派生 checkpoint 的 `parent_checkpoint_id` 引用（fork 派生 T2 的 parent=T1 C），保留“当前+最近8个”是否按 thread/lineage 含父链？删除旧 checkpoint 行会让 `parent_checkpoint_id` 悬空、`parent_checkpoint_id` 审计链断；旧 summary/M install_artifact 若仍被当前向量引用（如 fork 继承的 parent summary）不可删，规则只说“保留当前向量引用”，未写检查 parent 引用/审计保留。补引用闭包/拒绝条件。
- 默认 256MiB/soft 0.8/hard 只读/旧 checkpoint 保留 8 已在 §11.7 列为待产品确认；仍阻塞。

### P1-32-6 `visibleHistory` 无 checkpoint 的公式未排除 install_artifact，与 INV-P4 冲突；latest-only invalid 恢复会重复旧 summary/M

- 第 60 行：无 checkpoint 时 `visible = pathRawItems(T)`；`pathRawItems`（第 54 行）没有排除 `install_artifact=true`。第 266 行 INV-P4 又说“Restoring latest-only（无效→pathRawItems 排除 install_artifact，不回退旧 checkpoint）”。当当前 checkpoint 缺失/损坏/被 latest-only 判定无效，而 transcript 中仍有旧安装的 `compaction_summary`/`memory_context`（install_artifact=true）时，按第 60 行 raw 回放会把旧 summary/M 当普通项送给模型 → 与原始摘要内容重复、且可能再次摘要；违反 latest-only 的目的。
- 根 thread 首次压缩前无安装 artifact，故正常新会话看不出来；恢复/损坏路径会暴露。修复：无 checkpoint 一律 `pathRawItems(T)` 过滤 `install_artifact=true`；或 latest-only invalid 时把 current checkpoint pointer 清空并走“raw replay excluding install artifacts”；写“旧 C 损坏后重启”测试。

### P1-32-7 小窗口仍 threshold==hardWindow，grace 不可达；“默认严格小于”不成立

- 第 107 行“threshold≤hardWindow 且默认严格小于（保证 grace 区存在）”。反例：16k 窗口、maxOut 4k：safety=max(1024, floor(0.05*16k)=819)=1024；hard=16k-4k-1.024k=10.976k；0.8*16k=13.107k → threshold=10.976k=hard；grace 条件 `threshold < windowEstimate <= hardWindow` 为空。8k 窗口同样 threshold=hard（5.12k）。32k 若 maxOut=8k：hard=32-8-1.6=22.4k；0.8*32=25.6k → threshold=hard；32k/maxOut4k 才 strict（25.6<26.4）。所以“默认严格小于”只对“大窗口/小 maxOut”成立；移动端 8k/16k 或 32k+8k 输出时 grace 不存在。
- 若产品保证至少 32k/maxOut4k 且 `autoCompactLimit` 可按模型设，则把该前提写入 profile/支持矩阵；否则 grace 对小窗口是死分支，应允许 threshold < hard 的强制配置或删除对 grace 的依赖。另 `grace_remaining` 在压缩后设 1，只在 `threshold<estimate<=hard` 使用；对 threshold==hard 永远不会被消费；要明确。
- 非阻塞性：建议给 8k/16k/32k/64k/128k/1M × maxOut 4k/8k 表格，逐项标 grace 可达/阈值=hard。

### P1-32-8 跨模型/协议：request_digest/profile 在 armed 后变更的约束未落 schema/命令；ExcludeInput/内存事实未定

- 第 195 行“armed 不允许更改配置直到 attempt 结束/取消/unknown”只是文字，无 `ArmAttempt` 后的配置变更命令/校验（`CompleteAttempt` 按 attempt 的 profile 解析；若 API 直接改 profile，下一次 Prepare 用新 profile 创建 attempt，旧的仍 armed；`CanSample` 阻塞；旧响应按旧模型入账；需明确阻断/审计）。
- `request_digest` 公式冲突（P1-32-1）；`projectionFingerprint` 只有描述，无字段/记录表；`profile_hash` 未在 attempt 列（`profile_json` 有）；Arm 校验“config/projection change”需要确定哈希定义。
- `summary` 模型 profile 与主 profile 切换的关系（summaryContextWindowTokens 变更、summaryModel provider）在 armed 中；`summaryWindow` 默认主窗口导致 P0-32-4。
- 修订：profile 变更加命令/版本（或 `ArmAttempt` 后任何 profile 变更令 attempt STALE_PLAN）；把 `profile_hash`/`projection_fingerprint` 纳入 attempt/audit；统一 request_digest；补 A→B 在 prepared/armed 切换测试。

### P1-32-9 `R_user` 超预算最新 user 复制为 `host_context`（`install_artifact=false`）的 seq/顺序/后续生命周期未定义

- 第 149 行：最新 user message 若 > recentUserBudget 但 ≤ hardWindow，“将其完整原文作为一个新的 host_context item（source=host, install_artifact=false, meta.source_item_id=原 item）放入 R_user”。但 §3.4 第 153 行只为 `M_new`/`S_new` 分配新 seq；该 host_context item 若为新 item，何时分配 seq、放在 R_user 哪个位置、是否计入 `installed_through`、是否进 `pathRawItems`/fork 均未写。
- 因 `install_artifact=false`，它会在 `pathRawItems`/raw 展开/fork 中作为 raw item 出现；下一次压缩的 R_user 只选 `kind='user_message'`，不会选该 `host_context`，P 只 pending，T_tail 不选 → 该副本在下一向量中被静默丢弃（原始 user item 仍在 transcript；若仍超 budget 会再复制一份；旧副本残留成 raw 证据/可能被 fork 带入）。`source=host` 的新 item 是否破坏“user 原话”语义/重复计数也需说明。
- 修订：明确复制 item 的创建 seq/位置/kind 与 `install_artifact`（建议 `install_artifact=true` 或专门 `retained_user_copy` 标志，避免 raw/fork 重复）；后续压缩按 `meta.source_item_id` 识别并视为 R_user 候选；或不要复制 item，直接放宽 R_user 对这一条的预算并保留原 item id；补超 big user message 连续两次压缩测试。

### P1-32-10 §11 自己仍列未关闭的产品/证据项（阻塞开工）

- 硬约束产品策略（显式 pin vs 自动识别）、240+ 步不写 note 的 oracle、verified_fact/artifact_hint 的 Guncat 工具回执实查、token 校准/真实 provider usage、RDB 真机探针（WAL-reset/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）、存储 256MiB/soft/hard/清理 8 个/只读策略、WorldState/remote/legacy 范围（§11.1-8）：全部**尚未关闭**，design/32 也诚实列为阻塞。47 的 P1-31-8 未关闭。这些不是实现期细节，尤其 RDB 真机探针与用户产品裁决是开工前门禁。

---

## 3. 残余 P2（不阻塞算法方向，但需记录）

- `thread_state.sampled_through_sequence` 在 fork 事务中的初值未写（见 P1-32-3）；raw 路径 `base_sequence` 是否等于 `fork_cut_sequence` 只在公式里隐含；`T2` `generation=0` 未列。
- `fact_events` active 派生对 `copied`/`related_fact_id` 的歧义（P1-32-4）；`pinned_constraint` 第 33 条 pin 的拒绝行为；旧 facts/fact_events 无 GC（计入存储预算）。
- `EndRun` 前置未检查 `compaction` prepared/armed（可清 active_run 但压缩还在）；`BeginRun` 工作判定“visibleHistory 有 user_message”过宽（Old user 可让空 run 启动后 NO_WORK/EndRun；可接受但明确）；`deriveSafeEffects` 在 normal path 可能重复发 `SamplingAvailable`（幂等/去重需定义）。
- `CleanupOldCheckpoints` 与 `parent_checkpoint_id` 引用、旧 install_artifact 当前向量引用、审计保留（P1-32-5）。
- `writer_epoch` 每次打开/重开递增导致旧排队命令全部 STALE（需重取 epoch）；单实例 lease/多 Ability 仍“待实现前定”；`claim` 事务自身 CommitUnknown 的递归处理未写。
- `T_tail` 不含 reasoning（P0-32-2 子项）；`function_call_output` live 截断预算 `min(8000, 0.10*hardWindow)` 与工具/模型适配未校准。
- `fork_excluded_facts` 只 cap 64 于 snapshot；实际 excluded 更多时审计 event 容量/查询；`memory_snapshot≤16KiB` 在 pinned 32+active64+evicted64+fork_excluded64 下接近上限，需按真实 JSON 复核。
- `T2` `M_T2` 放末尾的缓存/前缀问题（P0-32-3 统一放前后消失）。
- `price_book` 币种/单位/推理计价/缓存写入计价的取整规则未定义；`usage_records.cost` 与 checkpoint cost 一致性；`events` 超 16KiB payload_ref 的 JSON 形状。
- `ForkThread` 的 `fork_cut_sequence` 对 raw 路径（祖先目标）与 base/next 的赋值公式未写进事务清单；`fork_cut_item_id` 用目标/边界 item 的语义需与 before/after 对齐。
- 47 的 `P0-31-2` 虽已修异步，但 `RecordCompactionResult` 的 `response_hash` 在失败容量路径是否落库、`failed_validation` 幂等重试、`RequestCompaction(manual)` 在 active_run 已 armed 时的排队语义等还需表级测试。
- 存储 1MB×240 工具输出触发 soft 后“任务可继续”与 `status` 矛盾（P1-32-5）；默认 256MiB/只读策略待用户确认。
- `run` 结束时 `compactions_in_run` 重置/保留（第 120 行保留到 run 结束/BeginRun 重置 0）需明确 EndRun/Cancel 是否清零。

---

## 4. 是否仍阻塞开工

**是，仍阻塞。** 47 的核心 P0 大多已关闭，但 design/32 新引入/暴露 5 条 P0；即便暂不看新 P0，§11.1-5/7 的产品/证据门禁（硬约束、notes oracle、verified 回执、token 校准、RDB 真机、存储默认）也仍未通过，design/32 自己列为阻塞。**不能把“47 P0 关闭”当成开工许可；本文件不是通过证书。**

### 阻塞开工（规格冻结/用户许可前）

1. **P0-32-1** 补回输入/投递/取消/Resolve 整节；`ResolveDeliveryUnknown`、`AcceptInput`、`CancelRun` 状态转换、`delivery_unknown` 枚举统一；abandon 覆盖全部 covered pending；否则 unknown/cancelled 永久阻塞。
2. **P0-32-2** T_tail 改为“任意位置最后一组未回答工具批”，含 reasoning，P 顺序按原投影；修 `hasWork`；否则 47 P0-31-1 在失败/插话路径仍丢工具结果。
3. **P0-32-3** fork 派生向量 M_T2 放最前（或 hasWork 忽略 install artifacts）；raw 展开按 target item 逐 edge 截断；否则 regenerate/工具尾 fork NO_WORK、祖先目标分支过取。
4. **P0-32-4** 摘要窗口：默认 summary 模型更大窗口/分段/缩覆盖，保证 32k/128k 阈值处可压缩；否则 `BLOCKED_SUMMARY_WINDOW` 死锁。
5. **P0-32-5** 恢复 `stateDigest`/`digestView` 定义并纳入 item_delivery/inputs/facts 等；否则 CommitUnknown 不可判定。
6. **P1-32-1..10** 全部，尤其 P1-32-1（CAS head/request_digest）、P1-32-2（effects/active_run）、P1-32-4（notes source）、P1-32-5（softLimit 状态矛盾）、P1-32-6（无 checkpoint 回放旧 artifact）、P1-32-9（超 big user 复制）。
7. **§11 未关闭项**：硬约束产品裁决、notes oracle、verified_fact 回执实查、token/usage 真实校准、RDB 真机探针、存储默认/只读/清理、WorldState/remote 范围。

### 可延后（规格冻结后/验证阶段）

- 残余 P2 的字段/审计细节（T2 sampled、fork base、fact_events copied 语义、EndRun compaction、Cleanup parent 引用、writer_epoch/lease、price_book 取整、events payload_ref 形状等）。
- 240+ 步仿真、三协议 golden、故障注入、成本反事实、真机 T 清单（是验证阶段门禁，不是可跳过；RDB 探针应在写生产实现前）。
- 旧 checkpoint 清理/导出 UI、payload GC 优化、legacy `ThreadRolledBack` 导入、WorldState/remote opaque compaction、pagination（明确 v1 范围）。
- 缓存/前缀指纹优化、live 截断常数校准、summary 分段 staging（若选 P0-32-4 的分段方案则按要求实现）。

### 一句话给主线

**先补 P0-32-1（没有 ResolveDeliveryUnknown/CancelRun，unknown 即永久卡死）与 P0-32-4（32k/128k 单段摘要窗口），再把 T_tail 从“尾项”改成“最后未回答工具批”并修 fork 的 M_T2 位置/raw 祖先边界（P0-32-2/3），最后恢复 stateDigest（P0-32-5）。这四条不闭合，design/32 仍不能进入开工。**

---

## 5. 边界

- 仅新增本文件；未改其他文件、未构建、未提交。已通读 design/32 291 行并对照 47/43/44；Codex 采用 HEAD `260a94b360` 与 research/44 取证，未核对最新 main。
- 未验证：ArkTS/RDB 实际行为、真机探针、真实 provider usage/tokenizer、Guncat 工具结构化回执（§11.3）、用户对硬约束/存储/只读/清理的产品裁决。证词/源码对照不能替代这些证据；本文件不是开工许可。
- 本文件不是对 design/32 的否定：47 的多数修正已真实落地（T_tail 简单尾、异步两阶段、单次 generation、item_delivery/父 archived、abort_reason、EndRun、deriveSafeEffects、0.8/5%、Memory Facts 上限、存储/审计表）；但剩余 5 P0 与 10 P1 是当前文本下的反例，必须先修订再谈验证/开工。

# 43 — Lean v6 独立红队反例审查

时间：2026-12-31 UTC（Round 10）
审查对象：`design/30-lean-v6-architecture.md`（revision `e962b496...`，270 行）
审查立场：独立红队、反方；不是主线代理，不做实现，不给通过证书。
证据根：本机 Codex checkout `C:/Users/a1519/Documents/GitHub/codex`，HEAD `260a94b360`（2026-12-22，与 design/30 声明一致）；`research/29`、`research/31`、`design/21`、`research/41`、`research/42`；只读对照源码。主线的 `research/45-v6-self-attack-notes.md` 已在本审查完成前出现，本文独立成稿，并对 45 的部分修正建议给出反例（见 P0-2）。

**结论先行**：v6 的四层分离、精确 replacement 向量、每会话 RDB、`latest-only`、显式 `incomplete` 方向是真实的简化，比 v5 更容易讲清。但当前 `design/30` 仍是方向稿，不是可冻结规格：**6 条 P0 反例直接使“可见历史顺序 / 后缀 / fork / 向量构造 / 安装 CAS / 恢复水位”没有唯一可实现语义**，其中 P0-1/P0-2/P0-3/P0-6 是必然产生重复或回退的确定性反例，不是“边界待测”。另有 13 条 P1（含 4 条与 Codex 源码对照不实、2 条用户硬要求未闭合）与 9 条 P2。**不具备开工条件。**

---

## 1. 先给两个最小反例（P0-1 / P0-2 共用）

设 thread T1 原始 items：

| seq | 内容 | 状态 |
|---|---|---|
| 5 | A：用户约束（被 `user_constraints` 或拿到的 `retained item` 保留） | 已采样 |
| 45 | P：已物化但未采样的用户输入（前一次请求失败/取消后遗留；`sampled_through=40`） | 未采样 |
| 1..44,46..50 | 其他已覆盖历史（含被压缩丢弃的 tool 输出/assistant 消息） | 已扫描 |

压缩安装时：`covered_through_sequence=50`（base head）；新建 summary item `S`，按 §3/§6.2 通过 transcript append 得到 `history_sequence=51`；新建 host context items `H=52..54`。按 §6.2 的 Codex 式插入规则，向量位置应为 `[A(5), S(51), P(45)]`（summary 在第一条 pending 之前）；若按 §6.2 第一行公式 `[S]+pending+...` 则是 `[S(51), A(5), P(45)]`。无论哪一种，**向量中 S 的 sequence（51）都大于 P（45）**。

**反例 1（顺序）**：§4 与 §6.3 说有效历史是“祖先前缀 + 本 thread 后缀，按 `history_sequence` 排序 / checkpoint vector + 后续 items 按 `history_sequence`”。对上述向量按 seq 排序必得 `[A(5), P(45), S(51)]`——**summary 落在 pending 之后**，P 被当成 summary 之前的旧输入。§6.2 的“pending 永远在 summary 之后”、INV-I1、Codex `insert_summary` 全部被破坏。若坚持 seq 排序，则 summary 不能作为安装时新建的 item；若要 summary 先于 pending，则必须允许投影顺序 ≠ seq 顺序，INV-T1 的“给定有效路径连续”也必须改写。**这两条规则不能同时成立。**

**反例 2（后缀）**：恢复时按 §6.3“checkpoint replacement vector + 后续 transcript items（by history_sequence）”。若后缀取 `seq > covered_through(50)`，则 `S(51)`、`H(52..54)` 再次被追加（它们已 在 vector 内），**每次恢复都重复 summary 与 host items**；若后缀取 `seq > sampled_through(40)`，连 `P(45)` 也重复；若后缀取“有效 head（54）之后”，则 checkpoint 并未存储 `installed_through/visible_suffix_from=54`，而安装 CAS 只检查 `head_sequence >= covered_through_sequence`（§3 第 5 条 SQL）。`research/45` 第 17 条建议“后缀起点 `seq > covered_through_sequence`”——**该建议本身仍会重复 S/H/P**，必须改为“安装完成时已消耗的 raw seq 水位（含安装新增的 summary/host items）”并排除 vector 内 id。证明：恢复后断言 `visible == replacement_item_ids + [thread items with seq > installed_through and id not in vector]`；当前设计无法写出该断言。

---

## 2. P0 反例（阻塞；必须先改写规格）

### P0-1 可见历史顺序存在两套互斥规则，summary 必然错位

- **前置状态**：见上表（压缩前缀中保留项 + 已物化未采样输入 + 安装时新建 summary）。
- **触发**：安装后首次投影、恢复、下一次压缩、fork 后的 `effectiveItems` 任一读取方。
- **问题**：
  1. `history_sequence` 定义为“thread-local append 单调分配”，因此安装时新建的 summary/host items 必然取得大于所有既有项的 seq；而投影要求 summary 位于 pending 之前（Codex `insert_summary`）。**按 seq 排序 = 把 summary 排到 pending 之后**（见反例 1）。
  2. §6.2 同一节里，向量公式写 `[summary_item] + pending_mail_items + 其他 host context items`（summary 最前），插入规则写“summary 在第一条 pending 之前”，证据句又写“summary 插在第一条 pending 之后？见下”（原文自带问号），而 Codex 实际是 summary 在末尾（无 pending）/插在 pending 之前（有 pending）。**三套位置并存**。
  3. 若向量位置固定而 `effectiveItems` 全局按 seq 排序，则 fork 前缀/后缀解析（§4）与 checkpoint 安装投影（§6.3）对同一 thread 给出不同列表；§11 INV-T4 的“模型可见历史 = active checkpoint replacement vector + 后续 items（按 history_sequence）”本身就无法表达 pending 的插入。
- **必须修订**：明确唯一规则，建议（与 Codex 一致）：**投影顺序 = `checkpoint.replacement_item_ids_json` 的显式数组顺序（位置权威）+ 后缀按 raw append 顺序追加**；`history_sequence` 仅作不可变身份/审计/水位，不再用于对模型可见历史整体排序；`covered_through_sequence`/`sampled_through_sequence` 与“投影位置”分离。写出 INV-CP1（向量内顺序即投影顺序）、INV-CP2（序不做全局 sort），并给出上述 5/45/51 反例的测试向量。否则实现者只能在“重复 pending”与“summary 错位”中选一个。

### P0-2 后缀边界未定义；按当前文字恢复必重复（含 45 的建议）

- **前置状态**：同反例 2；`covered_through_sequence` 只覆盖压缩前缀（50），summary/host items 是安装新增（51..54），pending P 的 seq 在 covered 前（45）。
- **触发**：启动/重开/句柄恢复走 latest-only 路径；或下一次 `Prepare` 构造“有效历史”。
- **问题**：
  - checkpoint 行有 `covered_through_sequence`、`base_generation`，但**没有 `installed_through_sequence` / `base_head_sequence` / `visible_suffix_from_sequence`**；§6.3 只写“replacement vector + 后续 transcript items（by history_sequence，排除被 fork/rollback 丢弃）”。
  - checkpoint 内必然含有 seq > covered 的项：summary、host context items；pending 也可能 > covered（若未被本次覆盖）。按 seq 后缀会把它们再取一次（重复）；按 sampled 后缀会再取 pending（重复）；按“此次安装后新追加”又没有字段可定位。CAS 查询 `head_sequence>=covered_through_sequence` 只能证明“前缀仍存在”，不能证明“后缀从哪里开始”。
  - 反向情形：若把 `covered_through` 抬到安装 head（54）来“覆盖”summary/host items，则 CAS 的 `base_head >= covered` 不成立（base head=50），且“covered 前缀”语义被污染；`pending P(45)` 与 `A(5)` 仍在 vector 中，仍需显式排除。
  - 下一次压缩时若输入用“有效历史”而不是 raw，`covered_through` 到底取 raw head 还是投影位置没有定义；两种取值下一条 checkpoint 的向量都会不同。
- **必须修订**：checkpoint 增列并冻结 `base_head_sequence`（本次扫描的 raw head）与 `installed_through_sequence`（安装事务内所有新增 item 的最大 seq，含 summary/host items），后缀定义为 **本 thread raw items `seq > installed_through_sequence` 且 id 不在 `replacement_item_ids_json`**；或使用单调 `thread_state.head_sequence` 在安装时快照。**明确纠正 `research/45` 第 17 条**：`seq > covered_through` 不是充分条件，会重复 S/H/P。必须给出恢复等式与“连续两次压缩/恢复后无重复”测试。

### P0-3 压缩安装后 fork：旧 summary 与原始压缩内容并存；“精确前缀”不成立

- **前置状态**：T1 raw items 1..10；第 1 次压缩 C1 安装，新建 summary `S=11`；随后正常对话：user `U=12`、assistant `A=13`（或工具批）；当前 active checkpoint C1 仍有效。
- **触发**：用户在最近 user message（seq 12）做编辑/重生成/分支（最常见路径），`fork_cut=12`；按 §10/§4 创建 T2，`new thread 不继承旧 checkpoint，从完整前缀开始`。
- **问题**：
  1. 若前缀按 §4 的 raw 语义（“沿 parent 链到 fork_cut 前缀 + 本 thread seq>fork_cut 的 items”），T2 初始有效历史 = **raw 1..11（含已压缩掉的 1..10 原文）+ S(11)**；而 S 正是对 1..10 的摘要。**T2 同时看到原始内容与其摘要**，长度近似加倍，语义重复；随后首次采样才触发压缩，可能直接超窗。
  2. S 是 install 时写入 transcript 的 canonical item，**不是 checkpoint 行的私有字段**；“不继承 checkpoint”只丢弃了 C1 行，丢不掉已落进 transcript 的 S。
  3. 若“前缀”改读 effective 语义（T1 当前可见历史 `[A(5), S(11), ...]`），则 T2 必须继承 C1 的 replacement 向量（至少其落在切点前的前缀）；这与“v1 不继承 checkpoint”矛盾。两种读法至少有一种错，§4 的“新 fork 初始有效历史是精确前缀”在任一读法下都没有定义清楚（raw 1..11 不是 T1 effective 列表的前缀；effective 前缀则需要向量继承）。
  4. 对 `fork_cut` 落在压缩前缀内（如 user seq 5）：T2 = raw 1..5；这不是 parent effective 历史的精确前缀，而是“把被压缩的原文重新展开”。Codex 对切点早于 compaction 安装点也做 raw 展开（`thread_rollout_truncation.rs` 保留 raw prefix；`rollout_reconstruction.rs` 仅对前缀里**存在**的 Compacted 应用替换）；但切点晚于安装点时，Codex 的前缀里包含 Compacted 记录，`select_input_compaction` 会应用 C1 的 replacement（自包含的完整 items），因此**不会出现 v6 的双份**。v6 用“item id 引用 + transcript 独立表 + 不继承 checkpoint”把这个自包含性丢了。
- **必须修订**：二选一并写死：
  - (A) **有效前缀语义**：fork 取 parent effective 历史中切点之前的部分；若 parent 的最新合法 checkpoint 的 `installed_through_sequence <= fork_cut`（等价于向量完全在 prefix 内），T2 继承该 checkpoint（至少继承 replacement 向量；新 thread 以它为首个 checkpoint 基础），否则 raw 展开 + 显式标注“uncompressed re-expansion”；并定义 `fork_cut` 与 checkpoint 安装点的关系。
  - (B) **raw 语义**：T2 从 raw prefix 重放，但**必须把 ancestor 的 `compaction_summary`/install-created host items 从 fork 有效历史中排除**（不可删除，只标记“replaced-only artifact”），并明确这是“重新展开”而非精确前缀；同时给出 20k/64k 等 token 上限或拒绝策略。
  - 另外必须定义 T2 的 **retained facts/notes 过滤重建**（哪些 `retained_facts` 继续有效、哪些 source item 在切点后、incomplete 标志），见 P1-2/P1-3。
- **Codex 证据**：`core/src/thread_rollout_truncation.rs:1-110`（raw prefix/rollback 后 user 边界）；`core/src/session/rollout_reconstruction.rs:68-97, 560-660`（只有最新可绑定 compaction 应用 replacement，且 `replacement_history` 是内嵌完整 items）；`core/src/session/mod.rs:5680-5740`（保存 `replacement_history: Some(replacement_history)` 含全部装配项）。

### P0-4 replacement 向量没有唯一构造算法：summary 位置、pending 语义、连续压缩去重、摘要链全部未闭合

- **前置状态**：C1 的向量包含 `S1`、未采样 pending `P`、host context 渲染项 `H`；或者第二次压缩 C2 需要基于 C1 之后的历史。
- **触发**：第二次安装；或普通用户输入被 C1 压缩但尚未采样；或摘要输入超窗需要分段。
- **问题**（逐条都是可实现的歧义，不是措辞）：
  1. **位置三套**：§6.2 第 156 行 `[summary]+pending+host`；第 157 行“summary 插在第一条 pending 之后？见下”；第 162 行“summary 放在第一条 pending 之前”；第 163 行又把“被压缩前缀中 retained 的 item 引用”放在 summary 之后。Codex 实际是 `build_compacted_history` 把 summary 追加在末尾，有 pending 时才 pop 出来插到 pending 之前（`core/src/compact.rs:755-892, 428-465`）；**v6 第 156 行的“summary 永远最前”与 Codex 不一致**，第 163 行的 retained 顺序也与 Codex 不一致。规格里出现“？”不可交付。
  2. **pending 概念混用**：§5.1（第 116-118 行）在压缩触发时“不物化输入（pending 仍留队列）”——这些 accepted 输入**没有 item、没有 history_sequence**，不可能进入 replacement 向量；§6.2（第 157、161-163 行）又把“pending_mail_items”当向量成员，并讨论其 history_sequence。实际存在的第二类“已物化未采样” item（失败/取消后遗留）才有 seq。**两类必须分开定义**，否则要么提前物化（违反 §5.1 及摘要插入规则），要么向量里根本没有 §6.2 描述的对象。
  3. **沿用 Codex 不成立**：`core/src/compact_pending_input.rs:12-29` 的 `pending_mail_sequence`/`is_retained_pending_mail` **只匹配 `ResponseItem::AgentMessage`**（且 ≤10k tokens），不是所有 user 输入；v6 把它泛化为“pending inputs / 未采样输入”，且没有 10k token 上限。普通未采样 user message 在 Codex 里走的是现场 history / 20k 用户消息保留预算，**不是 pending-mail 规则**。这是一处明确的源码误读（见第 5 节对照）。
  4. **连续压缩去重缺失**：C2 构建若从“当前有效历史/旧向量中的 retained items”取材料，旧向量已含 `P`（未采样）与旧 `H`、旧 `S1`；若 C2 再按“pending items”追加一次 `P`、按“host context items”渲染一次 `H`，就出现 **P 双份 / H 双份 / S1 与 S2 双份**。Codex 的做法是显式 `new_history.retain(|item| !is_retained_pending_mail(item, first))` 后再从最终 compactor input 追加 pending（`compact.rs:437-449`）；v6 全文没有等价删除/去重步骤，只写了结果断言“不重复、不丢”。
  5. **摘要链断裂或自相矛盾**：§6.1 第 150 行“输入给摘要模型：由当前有效历史（**或**上次 checkpoint 后的 suffix）+ RetainedContext + pending”；紧接着“**禁止摘要的摘要**：新摘要基于上一次 checkpoint 之后的原始 items + RetainedContext”。按后一句字面，C2 的输入不含 S1；那么 S1 里已写入、但未进 retained facts 的“决策/失败尝试/剩余步骤”在 C2 会被丢弃（**第二次压缩即失忆**）。按前一句“当前有效历史”则含 S1，即允许 summary-of-summary；两者必须选一并写清“必须同时输入原始 suffix + 旧 summary + retained facts”，否则每次压缩都重置上一段工作记忆。
  6. **host context 项的旧渲染未定义**：每次安装新建 host context items（如 user_constraints/working_notes 渲染）；旧渲染项已固化在旧向量中。C2 若“保留前缀中 retained 的 item 引用”会把它当普通保留项留下，再新建一份 → 重复；若丢弃，哪些可丢、按什么 id 识别（`kind=host_context`? `source=install`?）没有规则。Codex 每次重新 `assemble_initial_context` 生成 prefix/context，旧上下文项被丢弃（`session/mod.rs:5714-5745`）；v6 没有对应代数。
- **必须修订**：给出与 Codex 对齐的伪代码/SQL 级构建算法，至少包含：(a) 输入集合 = 旧 summary 文本 + retained facts + C1 之后 raw suffix + pending 分类 + 最近保留项；(b) 明确 summary 位置（无 pending 时末尾；有 pending 时 pending 第一条之前）与 retained 项顺序；(c) 旧 summary/旧 host-render/旧 pending 的剔除规则；(d) 按 id 去重与长度上限；(e) 分段摘要时中间结果存放（不能丢）与“旧 summary + 新 raw”的合并规则；(f) 写出 `replacement_item_ids_json` 的完整步骤。没有该算法，P0-1/P0-2 无法收敛，P0-3 的 fork 也无法判断。
- **Codex 证据**：`core/src/compact.rs:428-497, 640-700, 755-892`；`core/src/compact_remote_v2.rs:634-800`；`core/src/compact_pending_input.rs:1-49`。

### P0-5 安装/恢复依赖的 `active_state`、`head_sequence`、`generation`、thread 级水位在表集中不存在

- **前置状态**：§3 的表集只有 `meta(key,value)`、`threads(branch_id,parent_branch_id,fork_cut_item_id,fork_reason,created_at,closed_at)`、`items`、`checkpoints`、`inputs`、…；`meta` 的键是全局 `active_branch_id`、`next_history_seq`、`next_input_seq`、`run_generation`。
- **触发**：安装事务（§3 第 5 条 SQL / §6.3 第 1 步）、`latest-only` 指针查询、`Prepare` 计算有效 head、恢复时读取 `sampled_through`、fork 后分配新 thread 的 seq。
- **问题**：
  - §3 第 5 条的安装 CAS 直接写 `UPDATE active_state SET current_checkpoint_id=?, generation=generation+1 WHERE thread_id=? AND generation=? AND current_checkpoint_id IS ? AND head_sequence>=covered_through_sequence`；**`active_state` 不在表集**，`generation`/`current_checkpoint_id`/`head_sequence` 也没有任何表定义。`threads` 没有 head/generation/pointer；`checkpoints` 只有 `base_generation`。
  - `meta` 是全局 key/value，无法同时承载 T1/T2 各自的 `next_history_seq`、`sampled_through_sequence`、checkpoint 指针、generation、head；fork 后 T2 用全局 `next_history_seq` 会得到与 T1 不同的 seq 起点，且 `UNIQUE(thread_id, history_sequence)` 与“有效路径连续”都取决于 T2 从 `fork_cut+1` 开始，这一点未写。
  - CAS 缺少“thread 仍 active / 不是已 cancelled/fork 掉的旧 thread / run 归属”的 SQL 条件；§6.3 用文字补，但 SQL 没有，且单写者内 pre-check 与事务之间没有给出证明（虽然有 actor 串行）。
  - `items` 引用 id 的 owner 是祖先 thread；`threads` 只有 `fork_cut_item_id`，没有 `fork_cut_sequence`、`base_sequence`、`thread_segments` 的实际表/算法（§4 说“v1 可由 effectiveItems 缓存/索引”）。
- **必须修订**：新增/明确 per-thread state（建议 `thread_state(thread_id PK, base_sequence, head_sequence, next_history_sequence, sampled_through_sequence, generation, current_checkpoint_id, active)` 或等效列），安装 CAS 针对该行并检查 `meta.active_branch_id`；checkpoint 增 `base_head_sequence`/`installed_through_sequence`；`threads` 增 `base_sequence`/`fork_cut_sequence`；定义 fork 后 T2 新 seq 从 `fork_cut+1` 开始（T1/T2 可同 seq 不同 item，解析只按 `thread_id`+lineage 段，不跨 lineage 按 seq 全局找）。给出 SQL 与 `changes==1` 断言。否则 P0-2/P0-6 无从实现。

### P0-6 恢复时从 checkpoint 取 `sampled_through` 会回退，已采样输入被重新当成 pending

- **前置状态**：C1 安装于 `sampled_through=10`（checkpoint 行按 §6.2 第 164 行保存 `sampled_through_sequence=10`）；C1 向量为 `[S(11), ...]`；C1 安装后一个常规 turn：新 user `U=12` 物化、请求覆盖 head、Successful `CompleteAttempt` 把 thread 水位推进到 `sampled=12`；随后进程被杀/重开。checkpoint 行是审计不可变，仍为 10。
- **触发**：恢复按 §6.3 第 175 行“sampled_through 恢复”（从 C1，而不是 thread 当前值）。
- **问题**：
  - 恢复到 10 后，`pending_mail_sequence` 认为 `seq>10` 的用户输入都是 pending；`U=12` 是 C1 的 suffix item（不在 C1 向量中），下一次压缩会按 pending 规则把它从原文移到新 summary 之后（与 summary 已覆盖它的语义重复），或错误延长“未投递”状态；水位回退违反 INV-I2 单调。若用户不触发压缩而直接继续，`Prepare` 的覆盖/水位计算也会基于旧值。
  - 即使恢复改为“取 thread 当前值”，checkpoint 中 `sampled` 的用途与权威仍不明确：§5.3 说它是“thread/effective-history 投影水位”，§6.2 又要求必须存进 checkpoint；两者必须定权威与合并规则。
  - Codex 不会回退：`sampled_through_sequence` 附在每个 item 的 metadata 上；`checkpoint_sampling` 只给向量首项盖当前值，后缀 item 在后续 `record()` 中携带更高值；恢复的 `sampled_through()` 取所有 item 的 **max**（`core/src/context_manager/sampling.rs:40-72`，`history.rs:814/837/1069`）。v6 用“checkpoint 快照 + 单标量”丢掉了这个 max 语义。
- **必须修订**：`thread_state.sampled_through_sequence` 为唯一权威、只增；恢复值 = `max(thread_state, checkpoint.carried, 所有有效 item 的 metadata)`；checkpoint 内的 `sampled` 仅审计/校验；`CompleteAttempt` 在同一事务更新 `thread_state` 与 attempt/coverage；明确 `sampled_through`（输入水位）与 `covered_through`（raw 覆盖范围）不同名不同义；写测试“安装→成功→崩溃→恢复→再压缩不重复”。

---

## 3. P1 反例（高概率错误/硬要求未证；开工前必须处理或明确接受）

### P1-1 “沿用 Codex RetainedContext”是失实的：Codex 的 RetainedContext 不是模型长期记忆

- **前置状态**：design/30 §2/§7/§12 把 6 族 `RetainedContext`（`user_constraints`/`verified_answers`/`verified_facts`/`working_notes`/`assistant_commitments`/`artifact_hints`）作为“Codex 式”的宿主有界长期工作记忆，并由“消费方渲染到模型可见项”。
- **触发**：任何“这些家族、上限、语义已被 Codex 证明”的架构论证。
- **问题（源码事实）**：HEAD `260a94b` 的 `history/src/retained_context.rs:228-253` 字段只有 `accepted_file_audio`、`verified_answers`（来自 `request_user_input` 工具的原始 Q/A）、`user_messages`、`assistant_messages`（独立预算）、`message_retention`、`sender_deliveries`。**没有** `user_constraints`、`verified_facts`、`working_notes`、`artifact_hints`；`verified_answers` 不是任意“用户 Q/A”；`user_messages` 是原始文本快照、不是按约束筛选。core 中搜索到的消费者是 `agent/control/user_authorization.rs`、`root_handoff.rs`、`guardian_root_evidence.rs`（授权/guardian/root handoff），**未找到把 RetainedContext 渲染进常规模型 prompt 的路径**；模块注释也说 “rendering is a consumer concern”。Codex 常规模型的长期连续性来自 `build_compacted_history` 的 retained client items（`RETAINED_MESSAGE_TOKEN_BUDGET=64_000`）+ 最近 user messages（20k tokens）+ summary + pending mail，而不是 RetainedContext。
- **必须修订/证据**：把 6 族改写为“v6 自创机制（4 族全新）”，需要独立证明其准入、提取、渲染、token 预算、质量；若要引用 Codex，只保留“宿主所有 + bounded + acceptance-order 驱逐 + incomplete”作为思想来源，不能再写成“沿用 Codex RetainedContext 工程常数”。`research/42` 的对照表也把 `user/assistant messages、verified answers、sender deliveries` 当成了 v6 的 6 族来源，需同步纠正以免误导实现。

### P1-2 硬约束可被驱逐/清空/漏采；8 条/64KiB/16KiB 不足以保证“跨压缩硬约束不丢”

- **前置状态**：长任务第 1 轮用户说“只允许改 `docs/`，禁止修改 `entry/` 源码”；没有显式 pin（“按标记/规则/显式 pin 选中”规则未定义），或用户未手动 pin。
- **触发**：后续 8 轮各新增一条用户约束/指令（安全、目录、语言、格式、测试、依赖、提交、性能…），`user_constraints` 达到 8 条；再下一条按 acceptance_order 驱逐第 1 条；或单条约束消息 >16KiB（粘贴长规范）。
- **问题**：
  - 第 1 条硬约束被驱逐后只有 `incomplete=true`；设计明确说“不静默声称完整”，但**不阻止**模型在后续 500 步中改 `entry/`。摘要模型可能遗漏该约束（自由文本、无强制字段）；`working_notes` 是模型自愿写，更不保证。用户的“硬约束”要求没有实现，只实现了“丢时告知”。
  - 16KiB 上限：Codex `RetainedUserMessage::bound` 是**超过 16KiB 就把 `text` 置空 + `complete=false`**（`retained_context.rs:298-310`），不是保留一个语义完整的前缀；v6 第 191 行“不截断到语义残缺仍标可执行”与它引用的机制相反。长约束消息（如整份规范）按“verbatim 原话”无法保留。
  - “按优先级保留最新/关键用户约束”的**优先级函数未定义**；“关键”无判据；`incomplete` 的 UI 提示是事后告警，不是不变量。
- **必须修订**：将硬约束与一般用户消息分开：约束必须由用户显式 pin / host 可验证规则进入“不可驱逐集”，超预算则拒绝采样并明确要求用户删减/提高预算（而不是驱逐后继续）；或明确产品接受“可丢失并告警”，但这直接违反任务目标，不能以“incomplete 诚实”代替。单条 >16KiB 的处理（拒绝并提示拆分 / 多段存储 / 摘要 + 原文引用）必须选一种；`incomplete` 必须在投影/摘要/UI 三处出现并进入验收。补充 240+ 步、超 8 条约束、单条 >16KiB 的测试 oracle。

### P1-3 `working_notes` 依赖模型主动写入，决策/原因/失败尝试/剩余步骤仍可能丢失；“无 JSON 校验”使质量不可证

- **前置状态**：模型在关键步骤没有调用 `save_note`（或只写早期决策、不更新；或写了过期/错误 note 未 supersede）；摘要模型自由文本省略“为什么这样做/试过什么失败/下一步”。
- **触发**：多次压缩、模型/协议切换、长程。
- **问题**：
  - §7 把“agent 在关键点显式写入/更新小笔记”称为“关键工程改进”，但**没有强制机制**：系统 prompt 不保证模型调用；工具调用失败/被截断；没有 host 在步骤边界自动记录决策；`save_note` 的 quote ≤480 只证明来源子串存在，不证明语义真值；`authority=model_note` 默认 unverified，但投影可能被模型当成既有结论。
  - 模型可能 supersede 自己的旧 note，但**不能删除 host facts**；错误 note 长期驻留；与 `verified_facts` 冲突时无合并规则。`artifact_hints` 靠工具回执结构化（Guncat 现有工具是否有可靠结构化回执未证）；无结构化回执时又退回 model_note。
  - 摘要自由文本无结构化/无校验，用户要求“决策及原因/关键发现与证据/剩余步骤/未来步骤”是否实际保留没有 oracle。`research/41` 已指出 v5 的模型 JSON 服从率未测；v6 把问题改成“模型主动写 note 的服从率”，同样未测，只是换了形式。
- **必须修订/证据**：定义“决策/失败尝试/剩余步骤”的强制载体（host 在步骤边界从事件流自动生成，或对 plan/todo 工具的宿主侧状态，或至少是必须调用的 note 工具并检测缺失）；给出 240+ 步、模型桩**不调用 save_note** 的长程 oracle，检查硬约束/决策/下一步是否保留；若失败，v6 的“强要求”不成立。不能把“模型应该会写”当证明。

### P1-4 Retained facts 无聚合 token 预算；6×64KiB 在中小窗口可单独超窗

- **前置状态**：6 族都接近 8 条/64KiB（按 JSON 序列化；中文 3 bytes/char，64KiB≈2.1 万汉字，约 2 万+ tokens；六族约 12 万 tokens；ASCII 也约 9.6 万 tokens）；压缩安装时把它们全部渲染为 host context items 并放进 replacement。
- **触发**：32k/64k/128k 窗口的移动模型；用户约束/notes/verified facts 填满；紧接着安装。
- **问题**：设计只对“摘要模型输入预算（prompt estimate + maxOutput ≤ summaryWindow）”做检查（§6.1 第 151 行），**没有检查最终 replacement 向量 + retained 渲染 + pending + summary 是否 ≤ 模型窗口**；所有 6 族都是模型可见项，autocompact 阈值无法阻止安装出一个超窗向量（安装后首请求直接硬门失败/provider overflow，再触发压缩，循环）。`64KiB` 是 Codex 对 **review ledger** 的 JSON 字节预算，不是给模型 prompt 的预算；v6 把用途换了却没有换预算模型。
- **必须修订**：增加聚合 token/字节预算（按窗口/模型，含 safety），安装时计算向量总 token，超限时按固定优先级（硬约束 > verified facts > notes > assistant commitments > artifact hints?）处理或拒绝安装；明确 8/64KB/16KB 是字节还是序列化后 JSON 字节；给出 32k/64k/128k/1M 窗口下的最坏填充测试。

### P1-5 未保留“最近普通用户消息”和 pinned items：Codex 的 20k/64k 保留预算被遗漏

- **前置状态**：C1 压缩前缀包含最近 15 轮普通 user 消息（如“现在修这个失败用例”“不要用 X 方案”“输出用英文，但注释保留中文”），它们既不是显式 pin 的约束，也不在 `user_constraints`（host 若只按显式标记/规则选取）；模型没写 working_notes。
- **触发**：C1 安装后，后续请求只看到 summary + retained facts/notes；这些普通 user 消息不在向量里。
- **问题**：Codex `build_compacted_history` 用 `retained_client_items`（64k token 预算，pinned）和 `annotated_user_messages`（20k token 预算，逐条从最新向前）**逐字保留最近用户消息**（`compact.rs:755-892`、`compact_remote_v2.rs:634-700`）。v6 §6.2 第 163 行写“被压缩前缀中 retained 的 item 引用（Codex retained_context 决定哪些 user/assistant message 保留）”——**机制名错误**：决定保留的是 `build_compacted_history`/`retained_client_items` 的预算算法，不是 RetainedContext；而且 v6 没有把 20k 最近消息和 64k pinned 项写进 §6.2 的构造。普通“最近意图/修正”只能寄希望于摘要模型保留，摘要一旦模糊，模型行为漂移。
- **必须修订**：明确是否采用 Codex 的“最近 user messages（20k）+ pinned items（64k）”保留；若采用，给出选择和排序算法、与 pending/summary 的位置、token 预算；若不采用，给出替代的最近意图保留机制并证明。不能以“retained_context 决定”含糊带过。

### P1-6 token 重算不是 provider 精确值；“replacement_history 精确内容”仍未覆盖 tools/system/协议/截断投影

- **前置状态**：C1 安装后，§5.3/§8 用 `replacement_history` 的“精确内容”重算窗口 token（base instructions + items + tools schemas），用于下一次 auto-compact 阈值与硬门；下一次请求实际 prompt 由协议适配器从 Transcript 投影重建。
- **触发**：压缩后第一次发送；模型/协议切换；工具 schema 变化；live 截断生效；1M 窗口 vs 小窗口。
- **问题**：
  - Codex `recompute_token_usage` 不是 provider usage：`session/mod.rs:6712-6760` 调 `history.estimate_token_count_with_base_instructions`，后者是 `approx_token_count` 字节启发式（约 4B/token，图像另算），只统计 base instructions + 当前 history items；工具声明只有作为 history item `ResponseItem::AdditionalTools` 存在时才计入（`history.rs:1006-1010, 1080-1105, 1576-1585`）；provider 侧 system prompt、chat template、工具包装、cache write、协议差异不在其中；recompute 还把 `last_token_usage` 覆盖为估算值（input/cached=0）。v6 自己存真实 usage 记录是好的，但阈值/硬门如果继续用 `token_info.last_token_usage` 就会被估算覆盖，必须区分“真实 usage 记录”与“当前窗口估算”。
  - v6 的 transcript items 存**完整** payload，live 投影才截断（§3 第 3 条、§5.4）。重算若按 replacement 内完整内容，会高估；若按截断投影，则必须重跑同样的 projection（依赖 `window`/options/协议），且需记录“用于估算的投影 hash/阈值”。设计没有说用哪一种；两种会给出不同的压缩触发。
  - “base instructions + tools schemas”不在 replacement vector 的构造定义里（§6.2 只列 summary/retained/pending/host items）；若它们作为 host context items，切换模型/工具集时旧 item 是 immutable 的，重算用新 schema 还是旧 item？`meta_json` 协议绑定如何处理？均未定义。
  - 发送门 `est_v1` 的 10% safety 对 CJK/长 tool schema/1M 窗口是否足够，未校准；无 usage 时只许标 unknown，不能当 0（§8 对记录说对了，但阈值计算未定）。
- **必须修订**：明确三个量各不相同并分别存储：provider `usage`（真实、可缺）、`projectedPromptEstimate`（用于当前发送的估算，必须说明包含 base instructions + tool schema + items + protocol wrapper 的哪几项、是否用截断投影）、`token_info` 的更新规则；重算后不要把 `last_token_usage` 与真实 usage 混在一个槽；给出与真实 provider usage 的校准误差目标与测试。1M 窗口下 ratio/预留/工具 schema 常量需实测，不能沿用拍脑袋 0.85/0.90。

### P1-7 auto-compact 阈值无收敛出口：压缩后仍超阈值/硬窗会循环；force_compact 没有 “发送一次/继续缩小/显式容量错误” 分支

- **前置状态**：窗口 32k，threshold=0.85×32k=27.2k；C1 安装后 replacement 向量（summary + 8+8 条 retained + pending + host items）估算 30k；或发送前 `estimatedPromptTokens + maxOutput + safety > window`。
- **触发**：下一次 `PrepareSampling`；或 provider 返回 context overflow → `force_compact`。
- **问题**：
  - §6.1 第 146 行触发“常规请求前窗口预估 > auto_compact threshold”；§5.1 第 117 行“若预估触发压缩…先创建 compaction attempt…不物化输入”。若压缩安装后的向量**仍**高于 threshold，下一次 Prepare 再次触发压缩；若高于硬窗，摘要请求本身可能也无法满足 `prompt estimate + maxOutput ≤ summaryWindow`。设计没有“安装后允许发送一次（因为估算偏保守）”“若压缩不能把向量降到阈值以下则停止并报 capacity/storage 错”“压缩后是否重新检查窗口”的状态与上限，**可能死循环/无限压缩**。v5 的 `compact_blocked/capacity_blocked` 被明确删除（§12），但没有给出替代出口。
  - `force_compact`（provider overflow）与普通阈值压缩是否都受同一 safe 条件约束？若当前已 armed/unknown 或工具 open，无法压缩时如何失败/告知？若上下文超限来自工具结果（system/tool schema 不可压缩），compaction 不解决问题，重试仍 overflow；没有“移除/截断工具输出 / 缩 retained / 拒绝”的出口。
  - 摘要模型窗口可能小于主模型（摘要输入预算 ≤ summaryWindow）；summary output 预算与主窗口自动阈值独立；`research/41` 已指出多类参数未校准。大窗口（1M）下 0.85/0.90 与输出预留的选择没有公式/证据。
- **必须修订**：写出 `PrepareSampling` 的完整决策树与不变量：`canSendAfterInstall`、一次“post-compact grace”发送、`maxCompactionAttemptsPerTurn`、无法收敛时的明确错误/只读/缩减方向（先缩什么）；给出阈值公式与“真实 usage 缺失时”的保守值；测试 32k/128k/1M、超大工具 schema、多次连续 force_compact。

### P1-8 工具/请求的封口、取消、Resolve、aborted ID、full payload 外置缺少可编码规则

- **前置状态**：assistant 响应含 2 个 tool calls（call1 completed，call2 executing 非只读/或 pending）；或 CancelRun 在 last RecordToolResult 与 response 到达之间；或进程崩溃在 external full payload 文件已写、DB 引用未写；或 `unknown` 等待 Resolve。
- **触发**：`RecordToolResult` 最后一笔、`CancelRun`、`RecoverStore`、`ResolveToolOutcome`、旧回调迟到；恢复时重新封口；legacy 数据无 output。
- **问题**：
  - `ResolveToolOutcome` 的输入/输出未定义：允许 resolved 为 `completed`/`aborted`/`unknown_acked` 哪些值？若用户/外部确认 completed，结果 payload/id/status 由谁提供？若 aborted，结果文本是什么？是否影响 `sampled_through`/下一次请求？未写。
  - aborted 结果 ID/文本/`history_sequence` 没有确定性规则。v5 `research/31` R-INV-15 明确要求稳定 ID（UUIDv5，不随机/不 Date.now）、seal 事务按 ordinal 追加并给显式 seq；v6 只说“确定性 `\"aborted\"` + deterministic id”，没有算法输入（batch/call/reason/schemaVersion）、没有“seal 路径与 legacy 投影补齐必须生成同一 id”的约束。若崩溃在 seal 事务前/中、恢复重试，或投影补写与真实封口各生成一次，会出现双 output/不匹配 id；后续压缩向量可能引用其一。`tool_calls` 只有 `call_id PK...`（复合主键/ordinal/唯一键未写清），没有 `tool_batches` 表却处处用 `batch_id`/“open batch”。
  - 取消/完成竞态：单写 actor FIFO 决定顺序，但“已 armed 的请求在服务端产生响应，同时用户取消”归 `cancelled_unknown`，迟到响应只审计；若响应先完成（`finished` + 已写 assistant/calls），随后 CancelRun 到达，工具 pending→aborted、封口；若工具 started 后取消，非只读→unknown 阻塞。规则散落 §5.2/§5.4/§10，未合成状态机；“cancelled_unknown 是否阻塞下一次 Prepare”未明确（§5.1 只说“未裁决 turn unknown”）。用户点击停止后若要发新消息，是否必须 Resolve、Resolve 的 UI/语义未写。
  - 工具 unknown 与 DeliveryUnknown 组合：同一时刻可能一个 turn unknown + 一个工具 batch unknown（来自不同 attempt/run）；必须两者都解决才可采样；Resolve 一个不能清另一个；压缩安全条件也须同时检查。v6 没有 `INV-X1` 的合取查询/状态图，只有文字“unknown 阻塞”。
  - full payload：外置文件在 DB 引用提交前写；崩溃在两者之间会留下**未登记孤儿**（v5 R-INV-06/R-INV-18 要求 allocation 运行根/ledger；v6 删掉了 allocation/运行根）；“GC 仅清无引用孤儿”如何发现未登记文件、如何与隐私擦除/备份协同未写。`payload_refs` 由谁维护、何时清、只读缺失时如何区分“未写/已损坏”未写。payload 行内目标 ≤256KiB、完整文本/工具输出永久 external，与单行 2MB、WAL 512MB 一起计入容量（见 P1-12）。
  - `executing` 提交后才执行、但 crash 在提交后执行前：非只读会按 unknown 处理，永久阻塞直到人工 Resolve；这是可接受的保守性，但必须写清“可能从未执行”的文案与 resolve 选项。`read_only` 中途取消标 `aborted(readonly_interrupted)` 但工具仍可能返回真实结果；晚到只审计——可接受，但投影里 aborted 文本要与真实结果区分（已写）。
- **必须修订**：给出 `tool_calls`/batch 的 DDL（联合主键/唯一键/ordinal/terminal 判定）、`ResolveToolOutcome` 的输入 schema 与状态转移表、稳定 aborted ID 算法与封口/投影共用规则、CancelRun×CompleteAttempt×RecordToolResult×RecoverStore 的仲裁表、`canSample = no delivery unknown ∧ no tool unknown ∧ no open batch ∧ no armed attempt ∧ ...` 的合取查询、payload 外置写入/登记/GC/缺失协议。可用 v5 的最小部分，但必须把语义写全，不能只留“同 v5”。

### P1-9 `DeliveryUnknown` 选择 abandon 后，已物化的用户输入仍在 transcript，下一次采样会重发；`sampled_through` 单标量无法表达排除洞

- **前置状态**：用户发送 `U1=seq 11`（“删除 build 产物/提交”类指令）；`Prepare` 物化 U1、`prepared`→`armed` 发送；响应丢失/崩溃。恢复 `U1` 仍为未采样（`sampled=10`）；用户看到 unknown 对话框，选择 **abandon（不再重试）**，随后发送 `U2=seq 12`。
- **触发**：下一次 `PrepareSampling` 物化 U2、创建新 attempt，覆盖当前有效 head（含 U1）。
- **问题**：
  - v6 的 `inputs` 状态只有 `accepted|materialized|sampled|cancelled`，`U1` 已 materialized；`abandon` 没有把 U1 标为“不再投递/从后续请求排除”的字段或规则。下一请求会连同 U1 一起发给模型：若服务端其实已收到并执行了指令，模型再次收到同一指令（重复/二次副作用风险）；若用户 abandon 是因为“我不想再让它做这件事”，模型仍会看到并可能执行。
  - 若选 `retry_consent`，用旧 U1 重试（不重新 materialize）会重复发送；设计说“Resolve 后可新 attempt”，但没有“不得再次物化 U1 / 复用同一 item”的规则；`Prepare` 会把“pending accepted queue”与“已物化未采样 items”混在一起（见 P0-4）。
  - 若想排除 U1，又要求 `sampled_through` 单调连续；单标量无法跳过 seq 11 再覆盖 12（R-INV-13 的“连续前缀、不跨洞”）。需要每个 input 的 delivery state/coverage 区间，或“hole”语义。
  - `cancelled_unknown` 同理；`cancelled_pre_send`（确定未发出）则应重发，规则要区分。
- **必须修订**：给 `inputs`/item 元数据增加 `delivery_excluded / redelivery_forbidden` 状态；定义 abandon/cancel 后：U1 不进入后续模型投影（但保留审计/不可删）、也不计入 sampled 的连续水位；或明确“abandon 仍会重发”的语义与 UI 警告（不推荐）。`sampled_through` 改为按 input 的连续 coverage 区间或 per-item sampled 标志，不跨排除项；`Prepare` 对 U1/U2 的物化/复用做去重。补“armed→崩溃→abandon→新输入”和“abandon 后原响应迟到”两个测试。

### P1-10 跨模型/协议切换与 host context / base instructions / tool schema 重渲染未定义

- **前置状态**：T1 在模型 A/协议 P1 下压缩安装 C1；`replacement_item_ids` 含：summary（A 生成）、reasoning/encrypted/extra 协议绑定项、`host context items`（旧 system/base instructions/工具声明/notes）、retained items；随后用户切到模型 B/协议 P2（用户要求“跨模型/协议切换”）。或仅工具集/工具 schema 变化。
- **触发**：下一次 `PrepareSampling` / 恢复 / 压缩重算。
- **问题**：
  - checkpoint 只“记录” model/provider/protocol/window（§3 第 4 条），安装 CAS（§6.3 第 1 步、§3 第 5 条 SQL）**不校验**它们；C1 在 B 下直接复用。协议绑定项（`meta_json` 的 protocol 绑定 encrypted reasoning/extra/function call ids）在 B 下可能无效/不可解码；summary 由 A 生成、token/格式可能在 B 下不理想；A 的 `token_info`/auto threshold 不适用 B。
  - Codex 的 replacement_history 在每次压缩时用当前 `assemble_initial_context` 重新生成 initial context/world state（`compact.rs:94-125`、`session/mod.rs:5714-5745`），所以模型/工具/system 变化会重渲染；v6 的向量只含安装时的 host context items，immutable；新模型/协议要重渲染则需新增/替换 host items，但没有“旧 host item 剔除/新 host item 位置/`source=install`”规则（同 P0-4 第 6 点）。
  - `base instructions`、`tool schemas`、`system prompt` 是否在 transcript/向量中没定义：不在 → 估算/审计/CAS 绑定不完整；在 → 模型切换如何替换 immutable item / 如何保证 provider 实际看到的是新版本？Codex 的 `replace_annotated_history` 还会处理 `reference_context_item`、guardian、world state baseline、`turn_attribution` 等（`rollout_reconstruction.rs:568-710`），v6 全部没有。
  - 缓存友好/prefix fingerprint 在模型/协议切换后失效；v6 没有 cache-invalidation 规则或 fingerprint schema（§8 只一句）。
- **必须修订**：定义“模型/协议/工具注册表/endpoint 变化”对 checkpoint 的绑定与处理：哪些变化允许热切换（重渲染 base/system/tools 为新 host context items 并重算/重绑），哪些强制作废旧候选/重新压缩/新建 thread；`meta_json` 中各协议项在异构模型下的丢弃/转换规则；`emission/semantic hash` 与 usage 归属；跨模型三协议 golden 测试；至少把“用户明确要求跨模型/协议切换”作为 P0/P1 验收项，而不是空白。

### P1-11 CommitUnknown / RecoverStore / txn_ledger / epoch fencing 仍不足（含 4KiB 与“返回原结果”冲突）

- **前置状态**：任一写事务 commit 返回错误/连接异常（可能是未提交、可能已提交）；`txn_ledger` 行按 §3 第 10 条“小信封 ≤4KiB”；`postDigest` 用于判断结果是否被恢复改写。
- **触发**：`CompleteAttempt` / `RecordToolResult` / 安装事务 CommitUnknown；重开后的 `RecoverStore`；重复提交；后台恢复/旧回调。
- **问题**：
  - `txn_ledger.result_json ≤ 4KiB` 与“重复提交幂等返回**原结果**”（§9、R-06）冲突：`PrepareSampling` 的 `RequestPlan`、安装结果、封口结果可能 >4KiB（replacement ids/DSL、items 列表）；若账本只存截断结果，重复请求拿不到原结果；若只存 hash，则不能“返回原结果”除非从业务行重算（重算结果是否等价未证）。必须明确存完整结果的 payload 引用，或只承诺“返回等价摘要+结果 hash”。
  - §9 顺序“冻结→丢弃句柄→重开→抢新 epoch→RecoverStore→再查 txn_ledger 回答是否已提交”：RecoverStore 本身会写（armed→unknown、tools、seal、recovery_runs/events），且这些写事务也可能 CommitUnknown；未知事务的裁决尚未完成时先做恢复改写，可能出现“已提交但被恢复改写”与“未提交但恢复动作基于旧状态”的混合，`postDigest` 与“原结果”的判定依赖集合不明确。例：`RecordToolResult` 的 commit 实际成功（DB 已 completed）但返回错误；RecoverStore 在随后封口并写入 outputs；原命令结果摘要与恢复后的 digest 不同 → 调用方得到 `INVALIDATED`，即使命令确已提交；上层重试同一 command 是返回 replayed 还是冲突，未写。另：若未知事务是安装事务且已提交，RecoverStore 看到新 checkpoint；若未提交，只看到旧指针且 compaction attempt 仍 armed → 标 unknown；两种路径的 postDigest 与返回结果未给表。`RecoverStore` 自身写事务的 commit unknown 没有递归处理协议（“第二次无新故障不写动作”只覆盖成功重开）。
  - `writer_epoch`/actorEpoch：`meta.writer_epoch` 存在，但 `outbound_attempts`、`tool_calls` 没有 `actor_epoch`/`attempt_seq` 字段；“旧回调按 thread/run/attempt id + writer_epoch/actorEpoch 拒绝”的 `actorEpoch` 不在表里；没有 lease 过期/新 epoch 获取的 CAS 定义（research/31 R-INV-26 要求 writer lease + epoch）；后台冻结/多 Ability 只“禁用/经 IPC”，没有经过何种检测/拒绝路径。
  - RecoverStore 与 txn_ledger 的查询顺序、postDigest 的字段集合、`recovery_runs.pre_digest/post_digest` 的 hash 算法、幂等判定“第二次无新故障不写动作”的判据（按 recovery id? epoch? 动作集为空?）未写；`recovery_runs.id` 生成未写。`CommitUnknown` 时 `RecoverStore` 会看到“未知的、仍 prepared 的 attempt”吗？prepared→failed_pre_send，但输入仍 materialized；后续重采样规则见 P0-4/P1-9。
- **必须修订**：写全 CommitUnknown 恢复协议的命令级状态表（包括 recovery 自身写事务 unknown 的处理）、ledger 结果存储/长度分层、postDigest 字段与算法、epoch/lease/fencing 字段与 SQL、迟到回调拒绝路径；用故障注入（每个写命令在 commit 前/后、重开前后、恢复中崩溃）验证“不重放外部副作用、不丢 accepted、不误标 finished”。

### P1-12 存储增长与 RDB 平台证据：full transcript + full payload + 旧 checkpoint 永久保留，无 VACUUM/无自动删除，WAL 512MB/2MB/2s 下“数百步数小时”不可宣称

- **前置状态**：每会话 RDB（WAL+FULL，autocheckpoint 100 页=400KB；WAL 上限 512MB；单行建议 ≤2MB、超限可能插入成功读取失败；单字符串 8MB 截断；`execute` 白名单无 SELECT/VACUUM；外键关闭；写/事务等待 2s；无 auto_vacuum/VACUUM）。v6：transcript items 永久、完整 tool payload 外置永久、旧 checkpoint 保留审计、retained snapshot 每次压缩、events/txn_ledger 每事务。
- **触发**：240+ 步、多次压缩、每次工具输出 10–200KB 或更大、多次 fork/回滚、长时间运行。
- **问题**：
  - DB + external payload 总量随工具调用/压缩次数单调增长，**没有正常 GC、没有 transcript 删除、没有 VACUUM 入口**；§9 只写“WAL 接近 512MB/写错误→storage_pressure/只读，不静默裁证据”。到只读即**无法继续同一任务**，与“数百步数小时继续工作”直接冲突。WAL 增长还会被长读/未关闭 ResultSet 放大（research/29 §2.2/§4）；v6 没有“读路径用短读事务/立刻关 ResultSet”的条款。
  - retained snapshot：6×64KiB + JSON 包装 ≈ >384KiB；若按 §3 第 4/6 条“存于 checkpoint 或 retained_snapshots”，单行可能 >256KiB 目标、接近/超过 2MB 读风险的余量不足（尤其再加 replacement ids、usage JSON、metrics）。旧 checkpoint 永不删除 → 每次压缩复制 ~0.4MB；几十次压缩就十几 MB/会话。
  - 安装事务在一个事务里写 summary + host items（最多数十项）+ inputs + retained snapshot（0.4MB）+ checkpoint + attempt + events + recovery metrics；虽不是 2s 执行上限（2s 是获取连接等待，不是事务时长），但唯一写连接被占、WAL 不能及时 checkpoint；写等待 2s 下其他命令 14800024/14800048；没有给出事务行数/字节上限与拆批（v5 有 200–1000 行经验值，v6 未写）。
  - `execute` 不支持 SELECT：事务内校验/构建向量需用 `tx.querySql`（design/21 说明）；v6 §9 只写“纯同步 reducer + SQL ops”，未写查询走 `querySql`、ResultSet 必须 close、不能把多表读放到事务外；若按“reducer 已有一致视图”预计算，需定义视图与 DB 一致性的重建路径（尤其 CommitUnknown）。
  - 平台证据缺口仍在（design/21 已列、v6 §13 只泛称“真机探针”）：OpenHarmony 定制 SQLite 的 WAL-reset bug（3.7.0–3.51.2，3.51.3 修复；OH 版本/回移未知）；commit 返回后进程强杀/掉电是否保留在 HarmonyOS 未实测；后台冻结/多 Ability/加密 key 生命周期/2MB 行/8MB 截断/14800047/14800048 真机码；没有 T02/T03/T15 探针通过之前，不能把 WAL+FULL 当已证明。
- **必须修订**：给出 240+ 步/10+ 次压缩/多工具输出的**最坏字节与 token 预算**（DB、WAL、SHM、payload、备份、temp 合计），明确超限前策略（可删哪些旧 checkpoint/审计/工具 payload、保留哪些证据根；或产品接受只读并明确这是任务终止）；评估把 retained snapshot 外置/分块、checkpoint 行瘦身、`payload_refs` 闭包；写事务行/字节上限与拆事务规则；真机探针清单与通过标准（不通过则不得开工）。`research/29` 已给出“2MB 不能当可用预算/每会话 DB 只增不减”的结论，v6 没有新增应对。

### P1-13 “审计可回答用户列出的全部问题”目前是断言，不是查询模型

- **前置状态**：用户要求可审计回答：压缩前后、保留/丢弃、模型、耗时、费用、检查点、恢复一致性；§8 第 202 行称“审计可回答用户列出的全部问题”，§3 第 4/9/10 条分散列字段。
- **触发**：审计 UI/导出/事后复核。
- **问题**：
  - 没有 `events` 类型清单、`checkpoint` 的 retained/evicted/dropped 项 id 列表/计数/原因、`replacement_item_ids_json` 之外的“丢弃了哪些 item”查询（可由 raw prefix − vector 推导，但须定义 covered 边界/摘要覆盖/是否含 pending）；`before_estimated_tokens`/`after_estimated_tokens` 是估算不是 provider usage；`usage_json/cost_micros/price_version` 只“记录”；**没有价格表/price_version 来源/缓存与 reasoning 计价/工具成本**；provider 未返回 usage 时只能 unknown，无法给出费用；`compaction_metrics` “可并入 checkpoint 行/审计事件”没有最终 schema。
  - `events.payload_json` 大小/保留/擦除策略未写；`txn_ledger`/`events`/`recovery_runs` 与 audit 导出未定义；`incomplete`/evicted/“不静默”的 UI/投影呈现没有输出契约。
- **必须修订**：定义 audit 读模型与查询：每次压缩的 `model/provider/protocol/usage/cost(price_version)/duration/attempt_id/checkpoint_id/covered range/retained ids/dropped ids/incomplete flags/eviction reasons`；估算 vs 真实 usage 分列；价格表版本与缺失处理；“恢复一致性”指什么（pre/post digest、恢复动作、恢复后 checkpoint）；用 240+ 步场景逐条回答用户问题。否则不能宣称满足审计要求。

---

## 4. P2 反例（可延后，但应记录）

- **P2-1 fork 后 seq 命名空间**：`meta.next_history_seq` 全局、`threads` 无 `base_sequence`/`fork_cut_sequence`；T2 不继承 seq 起点会与 T1 的 seq 冲突/解析错；若都从 1 开始，`UNIQUE(thread_id, history_sequence)` 允许但 `seq>fork_cut` 规则错。必须按 P0-5 一并修。
- **P2-2 `retained_facts` 的 `status`/`superseded_by` 用 UPDATE**：与“事实/裁决追加式、禁止无审计 UPDATE/REPLACE 不可变行”（research/31 R-INV-25）冲突；supersede 应新增行/事件，旧行保留并可查；`retained_snapshots` 也要能审计每次 supersede。
- **P2-3 `inputs.cancelled` 没有对应命令**：已 accepted 未物化的输入如何取消/删除？已物化未采样的输入能否“取消”但 item 不可删（应走 P1-9 的排除）；UI 排队消息撤回语义未写。
- **P2-4 工具 `intent` 由宿主分类**：`read_only`/`idempotent_write`/`non_idempotent`/`unknown_side_effect` 的分类表、默认值、工具升级/参数改变后是否重分类、MCP/动态工具未写；误标 read_only 会在崩溃后自动重跑副作用工具，破坏最小围栏。建议默认 `unknown_side_effect`，只对显式白名单 read-only。
- **P2-5 live 截断策略**：`min(8000, 0.15*window)` 是拍出的常数，head/tail 截断可能刚好切掉错误堆栈/关键行；1M 窗口反而固定 8000；截断阈值随模型切换变化会改变投影/前缀缓存与估算；full payload 的引用展示/审计可达性未定义。需按任务/工具类型与真实数据校准，或只做“完整优先、超窗才缩”。
- **P2-6 摘要分段/多次压缩安装**：§6.1 说“分块/分段顺序更新摘要文本（或多次压缩安装）”；分段中间摘要文本存哪里、是否形成 checkpoint、每次分段 usage/cost/attempt 如何审计、崩溃后是否重做、与“禁止摘要的摘要”的关系（见 P0-4 第 5 点）未定义。
- **P2-7 `events.payload_json`/`meta_json` 大小与保留**：未给上限、索引、擦除/GC 规则；与 2MB 行限制、WAL 512MB、审计需求冲突。
- **P2-8 “约 10 张表”不实/规格精度**：实际列出 `meta, threads, items, checkpoints, inputs, retained_facts, retained_snapshots, outbound_attempts, tool_calls, usage_records/compaction_metrics, events, txn_ledger, payloads, payload_refs, recovery_runs` ≈ 15 张（再加缺失的 thread_state/active_state），且没有 DDL、索引、命令清单、状态机、迁移/legacy 导入、三协议适配器说明。`research/41` 的批评“实现前应有精确表/状态机；v6 是方向稿”仍然成立，不能以“约 10 张”掩盖。
- **P2-9 产品/UI 边界未裁决**：超 8 条约束/64KiB 时“提示新建会话/提高上限”（§7 第 82、189 行）与“不静默完整”是产品选择，不是架构可自证的；需要用户明确接受（否则升级 P0/P1）。`incomplete` 的展示文案、Resolve 对话框、存储压力只读后的导出/恢复入口均未写。

---

## 5. 与 Codex 源码的逐项对照（HEAD `260a94b360`）

| design/30 声称 | Codex 源码事实 | 判定 |
|---|---|---|
| pending 插入“沿用 `compact_pending_input.rs`”；pending 输入/其他保留输入保持在 summary 之后 | `pending_mail_sequence`/`is_retained_pending_mail` **只匹配 `ResponseItem::AgentMessage`**，且 ≤10k tokens；普通未采样 user 消息不走此规则。`insert_summary` 在第一条 `seq>=first_pending` 的保留项之前插入，无 pending 则追加末尾；`compact.rs:437-464` 先 pop summary、`retain(!is_retained_pending_mail)`、从最终 compactor input 追加 pending、按 seq 排序、截断，再 `insert_summary` | **过度泛化 + 漏去重/10k 上限**；必须区分 AgentMessage 式 pending mail 与 user 输入 |
| summary 在向量最前（§6.2 第 156 行） | `build_compacted_history` 把 summary **push 到末尾**；只有存在 pending 时才 pop 并插到 pending 之前；同时保留 pinned client items（64k token）+ 最近 user messages（20k token） | **与源码相反**；v6 还漏了最近 user 消息 20k 保留 |
| “Codex `retained_context` 决定哪些 user/assistant message 保留” | 不是。`build_compacted_history`/`retained_client_items`/`annotated_user_messages` 决定；`RetainedContext` 是 guard/review/authorization ledger（`verified_answers` 仅来自 `request_user_input`；`user_messages`/`assistant_messages`/`sender_deliveries`/`accepted_file_audio`），在 core 未见常规 prompt 渲染路径 | **机制误读**；6 族中 4 族为 v6 新发明 |
| latest-only：最新检查点缺字段→全量回放，不回退旧 | correct：`select_input_compaction` 取最新 Compacted；`replacement_history`/`window_number`/`resume_metadata` 缺 → None。但“最新”是**回滚后仍存活 segment** 的最新（`rollout_reconstruction.rs:128-180, 360-460`）；若最新在回滚段内，用更旧 surviving checkpoint。v6 以“rollback=新 thread”回避该点，但 legacy 导入的 `ThreadRolledBack` 仍需定义 | **部分一致**；legacy 路径未闭合 |
| checkpoint 存精确 `replacement_history` | correct，且是**内嵌完整 items**（含 initial context prefix/world state/retained user msgs/summary/pending），不是 id 引用 + 外部 transcript 表；每次压缩用当前 `assemble_initial_context` 重新生成 prefix/context | v6 改成 id 引用后，fork/模型切换/回信自包含性需重新证明（P0-3/P1-10） |
| `recompute_token_usage` 用 replacement 精确内容重算（base instructions + items + tools schemas） | `session/mod.rs:6712-6760` 用 `estimate_token_count_with_base_instructions`（byte heuristic，4B/token 近似 + 图像估算）；只统计 base instructions + history items；工具声明仅当 `ResponseItem::AdditionalTools` 已记录为 item；不覆盖 provider system/chat template/cache；并把 `token_info.last_token_usage` 覆盖为估算（input/cached=0）。**不是精确 token，也不是 provider usage** | **“精确内容/精确 tokens”表述过度**；须标明启发式与覆盖范围 |
| `sampled_through` 只由常规成功请求推进、压缩携带不推进 | correct（`SamplingProgress` / `StepContext` / checkpoint）。但 Codex 把 `sampled_through_sequence` 附在 item metadata 上，恢复取 max；checkpoint 首项只盖旧值，后缀 item 带更新值；v6 用 checkpoint 快照单标量会回退（P0-6） | **语义一致、载体不一致**；需 max/权威规则 |
| `RetainedContext` 常数 8/64KB/16KB 沿用 | 常数正确，但 (a) 针对 JSON-serialized records in `VecDeque`；(b) `RetainedUserMessage::bound` 超 16KiB 是 **清空 text + complete=false**；(c) `MAX_FAMILY_RECORDS` 只约束单族，assistant 独立预算；`accepted_file_audio`/`sender_deliveries` 另有规则；(d) 不是正常模型 prompt 预算 | 常数可引用为**工程起点**，但不能直接当“模型-visible 工作记忆 8/64KB/16KB 已证明” |
| 工具 aborted/封口与 Codex 一致 | Codex 有 `FuturesOrdered`/`AbortedToolOutput`/`ToolDispatchError`、`ToolCallRuntime`；v6 未给 aborted 稳定 ID 算法/Resolve 语义；v5 R-INV-15 的 UUIDv5 要求被删 | “与 Codex 一致”只覆盖顺序意图，不覆盖可编码细节 |
| fork/rollback 只创建新 thread、无 rollback marker；legacy 才能模拟 ThreadRolledBack | Codex rollback 是 rollout 内 `ThreadRolledBack` + `drop_last_n_user_turns`；fork 取 raw prefix 并在副本写 `InterruptedTurnHistoryMarker`/`TurnAborted`；fork 前缀保留 Compacted 记录并可由 reconstruction 应用（自包含） | v6 新 thread 方案更简单，但 legacy/import 及“fork after install”必须按 P0-3 重做 |

---

## 6. v6 是否真的比 v5 更工程最优 / 是否又堆规则 / 是否漏用户要求

1. **真简化部分**（应保留）：去掉 11 类 model-authored WorkingState + validator + manifests + branch_items 复制 + 多级子配额；以精确 replacement + host bounded facts + 最小 attempt/tool intent 为主；明确“不宣称省成本”。方向正确。
2. **但“表数/规则数”并未如宣称缩小**：约 15 张表而非 10；新增 6 族 host facts（其中 4 族为全新，需准入/提取/渲染/驱逐/审计）、`save_note` 工具与引用校验、retained snapshot 持久化、per-thread 多轴水位（base/head/next/sampled/generation/pointer）、pending 三类语义、9 态 attempt、工具 unknown/resolve/seal、fork/legacy 路径。v5 的“规则堆叠”被转移成**未写清的宿主语义与模型服从性假设**，不是消失。v5 至少把状态/字段写全；v6 目前在这些关键路径上比 v5 更不精确，有“第二次重写”的风险。
3. **成本/质量仍未证**：v6 的“无模型 JSON 校验”确实减少 validator 失败面，但把正确性押在 (a) 自由文本摘要质量、(b) 模型主动写 notes、(c) host 能正确提取 constraints/facts/artifacts。三者都没有长程数据；`research/41` 的“没有真实 usage / 反事实 / 240+ 步 / 故障注入”结论没有变化。v6 第 205 行诚实地说不宣称节省，值得保留；但在用户问“token 成本得到有效控制”时，当前仍是机制设计而非结果。
4. **用户明确要求覆盖检查**：
   - 可审计回答压缩前后/保留丢弃/模型/耗时/费用/检查点/恢复一致性：字段碎片化，审计读模型未定义（P1-13）；费用价格源缺失。
   - 跨模型/协议切换：空白（P1-10）。
   - 进程重启：有 latest-only 意图，但 P0-2/P0-6/P1-11 使恢复不闭合。
   - 插话（steer）：输入可在 armed turn 期间 accept，但“下一采样点”是 turn 边界还是工具批后没有定义；如果只在 `Prepare`（新 turn）物化，长工具批期间无法插话；若在工具批后 `Prepare` 物化，需写明 `run` 内新 attempt、pending 顺序、`sampled_through`；当前 §5.2 只有“无 calls，run 结束”，没有工具批后再次 Prepare 的规则（P1-8/新增缺口）。
   - 取消：`cancelled_unknown` 是否阻塞、abandon 后重发（P1-9）、取消与完成竞态（P1-8）。
   - 回滚/分支：P0-3 + fork retained facts。
   - 长程多轮：约束驱逐（P1-2）、最近消息保留缺失（P1-5）、retained 总量（P1-4）、存储增长（P1-12）。
5. **结论**：v6 是“更好的方向 + 更少的显式规则表”，但当前**不是更可实现的规格**；在 P0-1..P0-6 与 P1-2/3/7/9/10/12 未写清前，不能以“比 v5 简洁”作为开工理由。需要一份 design/31（或 v6 精确版）把上述算法/表/状态机/不变量补齐，再进入用户许可的可执行验证。

---

## 7. 阻塞开工清单 vs 可延后清单

### 阻塞开工（必须先修订规格或取得明确产品裁决/证据）

1. **P0-1 + P0-2**：冻结“投影顺序 / 后缀边界 / 安装水位”三件事，写出 INV-CP1..3 与测试向量（含 5/45/51 反例）。这是所有恢复/压缩/向量引用正确性的地基。
2. **P0-3**：冻结 fork 前缀语义（effective vs raw）、是否继承落在 prefix 内的 checkpoint、summary/install host items 的排除或重放、fork 后 retained facts/notes 的过滤重建。不要保留“新 thread 不继承 checkpoint + raw prefix”的现状。
3. **P0-4**：给出 replacement 向量的唯一构建算法（summary 位置、pending 两类、旧向量/旧 host 渲染/旧 summary 的剔除、连续压缩去重、分段摘要的中间文本、长度上限），并对齐/纠正 Codex 引用。
4. **P0-5**：补 `thread_state`（或等效列）、`threads` 的 base/fork_cut seq、`checkpoints` 的 `base_head/installed_through`；给出安装 CAS SQL、`changes==1`、active branch/run 校验、fork 后 seq 起点。
5. **P0-6**：定 `sampled_through`/`covered_through` 的权威与 max 规则、恢复不回退、安装/成功响应事务的更新点。
6. **P1-9**：abandon/cancel 后已物化输入是否排除、如何不跨洞（coverage 不是单标量）；否则“放弃重试”仍会重发用户指令，属安全/正确性缺口。
7. **P1-8**：工具 unknown/Resolve/封口/aborted 稳定 ID/`batch`/payload 外置登记的精确规则（可裁到最小，但不能只写“同 v5”）。
8. **P1-2 + P1-3**：硬约束不丢与 working notes/摘要质量的**可验收机制**；至少先取得用户对“驱逐 + incomplete 告警可接受”或“必须不丢”的明确裁决；把 240+ 步 oracle 定义出来。若用户要求硬约束绝不丢，P1-2 升为 P0。
9. **P1-7 + P1-6**：auto-compact 的收敛出口（post-install grace / 最大尝试 / 容量错误）、真实 usage vs 估算的分层、`force_compact` 与 context overflow 的失败矩阵。否则会循环压缩或无法发送。
10. **P1-10**：跨模型/协议/工具集切换的绑定、重渲染/重绑/失效规则（用户明确要求）；不能默认为空。
11. **P1-11 + P1-12**：CommitUnknown/RecoverStore/ledger（≤4KiB vs 原结果）的完整状态表；RDB 真机探针（WAL-reset bug、commit 后强杀/掉电、WAL 512MB、2MB 行、2s 等待、加密/擦除）通过标准与 240+ 步存储预算。这是“能否在 HarmonyOS 上成立”的开工前证据，不是实现细节。
12. **P1-13**：审计读模型与价格/usage 来源定义（可与实现并行，但必须在规格里；若用户把“可审计回答全部问题”视为硬门槛，则阻塞）。

### 可延后（规格冻结后/验证阶段/实现期）

- P2-1..P2-9 大部分：seq 命名空间细节可并入 P0-5；`retained_facts` 追加式 supersede 可在表冻结时修；`inputs.cancelled`、tool intent 分类表、live 截断常数、分段摘要存储细节、events 限制、迁移/legacy 导入、UI/Resolve 对话框文案、audit UI 等可在实现/验证期完善（但表字段/不变量不要留到实现时临时决定）。
- 成本反事实实验、真实 provider usage 校准、240+ 步长程仿真、10 次压缩/故障注入/三协议 golden/真机探针：可列为验证阶段（但它们是“开工后仍必须做”的门禁，不是“可以跳过”；特别是 P1-12 的平台探针应在写生产实现前做）。
- 缓存优化/prefix fingerprint、payload GC 优化、旧 checkpoint 清理/compaction 存储策略、legacy import 完整兼容：可后续迭代，但 v1 必须给出“超限只读”的产品接受与容量预算，否则不能算闭合。

---

## 8. 本审查的边界

- 未修改任何其他文件；未构建、未提交、未运行应用；只新增本文件。
- 未逐行验证：`outbound_attempts` 的 9 个状态在 ArkTS/RDB 下的全部错误码路径、HUKS/Asset 真机行为、SQLite WAL-reset 在 OH 定制版本的修复状态、真实 provider 的 usage/缓存/tokenizer 差异。这些是“需要真机/真实数据”的证据项，不能由本文字审查代替；design/30 也不应把它们当成已确定事实。
- 本文件是反例与修订清单，不是“通过证书”，也不是对 v6 方向的否定；可保留的部分（四层分离、精确向量、每会话 RDB、latest-only 意图、host bounded facts 思想、诚实 incomplete、不宣称省成本）应在修订版中保留，但必须按上述 P0/P1 重写为可编码规格。

# 45 — 主线对 Lean v6 的自我攻击（红队返回前）

时间：2026-12-31 UTC（Round 10）
对象：`design/30-lean-v6-architecture.md`
性质：主线自己构造的反例/缺口，不是通过证书；等待 `research/43-v6-adversarial-review.md`、`research/44-codex-turn-tools-revert-evidence.md` 合并复核。

## 1. Checkpoint replacement_history 的顺序与 history_sequence 语义混淆（严重）

**问题**：`design/30 §6.2` 同时写了“replacement = [summary] + pending_mail_items”“summary 插在 pending mail 之前”，又写“有效历史 = checkpoint replacement vector + 后续 transcript items（按 history_sequence 排序）”。若 summary 是安装时新建 item，其 `history_sequence` 必然大于既有 pending item 的 sequence；按 sequence 排序会把 summary 排到 pending 后面——与 Codex `insert_summary` 在 vector 中把 summary 插到第一个 `history_sequence >= first_pending_seq` 的保留项**之前**矛盾。

**Codex 实证**：`core/src/compact_pending_input.rs:insert_summary` 先按 `history_sequence` 找 pending 第一项的位置，再把 summary 插入 vector 的该位置之前；vector 顺序是显式的，不能再用 history_sequence 全排序覆盖它。`codex-rs/core/src/compact.rs:430-471` 也是先重排 pending 再 insert summary。

**必须修订**：
- Transcript item 的 `history_sequence` 只表示 append 顺序/带外 metadata（we need stable identity and sampled watermark）；**模型可见投影顺序由 checkpoint.replacement_item_ids_json 的显式数组决定**，后缀再追加 `history_sequence > covered_through_sequence` 且不在 vector 中的 items（按 sequence）。
- summary item 允许作为 checkpoint 安装时新增的 item（分配新的历史 sequence 仅作偶数识别/审计），其投影位置由 replacement vector 决定（置于第一条未采样保留项之前）。
- 下一次压缩对 pending 的判定必须按**有效投影序**（vector order）中的 `history_sequence` 比较（pending = seq > sampled_through），`insert_summary` 用该投影索引找第一条 pending 再插入，而不是对全部 items 按 history_sequence 重新排序。
- 需要明确 `covered_through_sequence` 与 vector 内 items 的关系：vector 可包含 sequence 在 covered 前后不同范围的 retained instrument/pending items；后缀起点为 `seq > covered_through_sequence`（或更准确：被本次或前次 checkpoint 覆盖后，尚未进入 vector 的新 items 由 `base_head_sequence` 界定）。需要一个明确字段（如 `checkpoint.installed_at_head_sequence` / `visible_suffix_from_seq`）避免把 vector 内 sequence 大于 covered 的 pending items 当后缀重复追加。
- 结论：design/30 §6.2 的文字当前不闭合，必须重写并给出具体 invariant（INV-CP1..）。这是我目前发现 v6 的第一个实质性反例。

## 2. Fork 后 history_sequence 命名空间与 thread 归属未完全定义

**问题**：`design/30 §4` 说“本 thread seq>fork_cut 的 items”+“按 history_sequence 排序”，但没有明说新 thread 的 `meta.next_history_seq` 必须从 `fork_cut+1` 继续，以及同一 root lineage 中父子 thread 可能存在相同的 sequence 值（父 thread 在 fork 后继续写时）但互不进入对方有效历史。
**反例**：thread A seq 1..10；fork at 5 → thread B 需从 6 开始写；若 B 的 next_history_seq 未继承/未指定从 6，写 1.. 会与 A 的 prefix seq 重复；若 A 继续 append 到 6,7..，B 也 append 6,7..，两条 thread 同 seq 不同 item，则任何以 `(thread_id, history_sequence)` 为唯一定位 item 的 checkpoint replacement 引用/有效历史解析都会错。
**必须修订**：明确每个 thread 有 `base_sequence`（= fork_cut）且自己的新 items seq 从 fork_cut+1 分配；items 主键 `item_id`，唯一约束改为 `(owner_thread_id, history_sequence)`；有效历史路径解析仅沿 `thread_segments`/parent prefix 取本题段，不全局按 seq 查询；checkpoint 引用 item_id（不是 seq），suffix 起点用本 thread 的 `visible_suffix_from_sequence` 或在 lineage 上计算；`sampled_through_sequence` 是有效投影序水位而不是全局 seq。需给出完整解析算法和测试。
**影响**：不修则 fork + 继续写 + checkpoint 恢复必错。

## 3. “fork 新 thread 不继承 checkpoint”的代价与正确性未证明

**问题**：新 thread 从完整 raw prefix 开始，旧 checkpoint 不继承；若 fork 发生在第 100 次压缩之后，prefix 数万 items 重新触发压缩。虽然正确性简单，但成本曲线可能出现“一次回滚后整段历史重压”抖动，且旧 checkpoint 的 retained_context/working notes 是否全部丢弃？用户要求回滚续跑不丢工作状态；如果新 branch 丢弃 retained notes/host facts（属于旧的 checkpoint），用户回滚到之前点再继续时，之前的决策/约束记忆会瞬间消失。
**必须裁决**：fork/revert 时从有效前缀重建 retained_context（只保留与 fork 前缀内 item 引用一致且未依存于 fork 后 item 的 facts/notes；或全部以 item 证明过滤），不能全部丢弃；checkpoint 不继承但 retained/notes 可 filter-rebuild + `incomplete` 标识。需要精确规则与测试（fork 后硬约束/决策 note 仍存在或明确标 incomplete）。
**影响**：不修则回滚/分支会导致工作记忆丢失，违反用户目标。

## 4. working_notes 依赖模型主动写入——可靠性未证明

**问题**：v6 取消压缩时模型重写 WorkingState，改为 agent 在关键点显式调用 `working_notes` 工具。但模型可能在长程中忘记写、写错、只写早期决策不更新；摘要模型自由文本也可能丢决策/失败尝试。host verified facts 只能覆盖工具/文件/验证的结构化事实；“决策及原因/关键发现/下一步”仍可能丢失。
**必须证明或修订**：
- 可选考虑：orchestrator 在步骤边界自动生成/更新 notes 的机制（但又是模型输出，需边界）；或在摘要 prompt 中要求保留这些并匹配 notes；或把 plan/todo 工具接入为 host facts（如果 Guncat 已有/计划）。
- 至少设计验证：长程 240+ 步里模型桩不调用 notes 时，系统是否仍可用 summary+retained user/assistant 保留关键决策？如果 oracle 失败，说明 v6 的强要求不成立，需要 host 侧机制。
- 不能以“模型应该会写”当证明。

## 5. Checkpoint 精确 replacement 向量的构建/存储成本与不可变引用规则未详

- 每次压缩 replacement vector 引用 item ids；多次压缩后 vector 含旧 summary item（已安装 checkpoint 的 summary 是新 item）与外层 retained items；旧 items 永久保留 → 存储会随每次压缩累积 summary/host items，需 GC 策略/字节预算；虽然 small，但无界压缩次数（数百次）需核算。
- `replacement_item_ids_json` 若包含被上一次 checkpoint summary item 引用/替换的项，replacement 构建必须基于“当前有效历史投影”，不是原始 transcript 全部 items；需要精确算法 + 检查点链维护。
- `latest-only` 检查点损坏→全量回放 transcript：若此前 transcript items 包含被 rollback/fork 丢弃的历史？回放必须沿 lineage/active thread 有效 prefix，不能扫全部 rows；需定义。

## 6. 恢复/事务细节不足

- v6 是方向性文档，尚未给出精确的命令/状态转移/SQL/CAS/invariant 级规范；要证明“每写入阶段中断都能判断”需要像 v5 一样的精确表与恢复矩阵——但要保持更简单，不能回到堆叠。
- outbound_attempts 的 `armed` 后成功响应与 `unknown` 裁决、工具 unknown 与请求 unknown 组合、Cancel 与响应并发的顺序仍未精确定义（可参考 v5 的最小部分，而不是全部照搬）。
- postDigest 受恢复影响的字段范围、CommitUnknown 重建结果、epoch fencing 需在 v6 精确化。

## 7. Token/成本证明仍为零

- v6 的 `recompute_token_usage` 是本地估算（Codex 也如此），与真实 provider prompt usage/cached tokens/tool schema/协议展开有差异；没有真实 usage 校准与反事实实验。v6 简化了预算，但“token 成本真的得到有效控制”依然需要真实数据/长程实验证明；设计阶段只能声明机制。
- 1M 窗口 vs 小窗口、摘要模型输出小、tool schema 很大、多协议切换、上下文超限错误等阈值还需公式/常数验证。

## 8. Codex 对照仍有未证/待补

- 需要 `research/44` 补齐 turn 请求构造、工具顺序、revert、auto-compact 阈值、RetainedContext admission/渲染；design/30 中有些断言（pending 顺序、latest-only、RetainedContext 上限）已由主线读到，其他（tool batch 写入时机、revert 实现、world state）待 44 核验。
- design/30 说“无 branch_items 复制表、thread_segments ranges 解析”尚未写成精确数据结构与算法（只有方向），不能算闭合设计。

## 9. 结论（对自己的判断）

design/30 方向比 v5 简洁、贴近 Codex，但**当前文本还不是可冻结架构**：至少 §1 checkpoint 顺序/sequence 语义、§2 fork 编号、§3 fork retained 工作记忆、§4 working_notes 可靠性、§5 构建成本、§6 恢复精确度是结构性缺口；需根据红队 `research/43` 与 44 合并修订为 design/31（v6 精确版），再继续反例循环。仍**不具备开工自信**，不写代码。

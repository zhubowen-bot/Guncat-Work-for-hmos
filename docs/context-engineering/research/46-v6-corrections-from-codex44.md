# 46 — Codex 44 号取证对 v6/design 30 的纠错与待修订清单

时间：2026-12-31（Round 11）
来源：`research/44-codex-turn-tools-revert-evidence.md`（主线已抽查：`retained_context.rs` 明确 model-invisible host-only；`compact_pending_input.rs::insert_summary` 把 summary 插在第一条 `history_sequence>=first_pending` 的保留项之前；`revert_thread.rs` 用新 rollout + `replace_rollout_path_if_current` CAS）。
性质：对 `design/30` 的修正输入；待 `research/43-v6-adversarial-review.md` 回来后合并为 v6 精确版（design/31）。

## 1. 必须纠正的 Codex 对照错误

1. **`RetainedContext` 不是主模型工作记忆**：`history/src/retained_context.rs:168` 注释明确 “Sparse, model-invisible updates. Only the host may produce these records.”；它用于 guardian/worker root authorization/handoff 的审阅与授权证据，**不直接进入主模型压缩后的历史**。因此 design/30 把 Codex RetainedContext 当作主模型长期工作记忆是错误的；Guncat 若要模型可见的约束/事实/笔记，必须设计一个独立的 **model-visible Memory Facts/Notes 投影层（Guncat 增强）**，不要称其为 Codex RetainedContext。
2. **Pending summary 顺序**：Codex `insert_summary` 的实际顺序是“保留的 pre-pending 项（如 active context）→ summary → pending mail 及其后保留项”；summary 在第一条 `history_sequence>=first_pending` 的保留项**之前**，不是总在开头，也不是在 pending 之后。`design/30 §6.2` 的“summary 插在第一条 pending 之后？”错误，须改成精确规则；`pending` 特指 `AgentMessage` 且 `seq>sampled_through`、token≤10_000，不是泛化所有 user input。
3. **`sampled_through` 推进时机**：Codex 在常规请求任一模型输出项记录时就带上该序列号，不等到整个 `response.completed`；design/30 的“仅完整成功响应才推进”是更严格的 Guncat 选择，应标注为 Guncat 增强而非 Codex 现状（我们可保留更严格的语义，但必须说明）。
4. **工具批次状态机是 Guncat 增强**：Codex 没有持久 `tool_batches/tool_calls` 状态机、没有“全部调用终止后同一事务封口”、没有只读/非幂等 unknown 分类；它靠内存 `FuturesOrdered` 收集结果 + 响应结束后按调用顺序写 rollout + `parallel_execution` 锁。design/30 的持久工具批次/unknown 应明确为 Guncat 移动端增强，最小化实现并用反例证明。
5. **阈值/截断不是 Codex 现状**：Codex 用模型目录 `truncation_policy`（默认 Bytes(10_000) ×1.2 allowance）与 `history_truncation_token_limit`；auto-compact 阈值 `min(config limit, context_window*0.9)`，硬上限 `context_window*effective_context_window_percent/100`（默认 95%）+ fallback buffer。design/30 的 `min(8000,0.15*window)` 和“有效窗口×比例”是简化设计，不能写成 Codex 源码事实；应改为可配置策略并标注 Guncat 设定。
6. **`thread/revert` 不等于新 thread**：Codex `thread/revert` 只支持分页线程，保持同一 thread id，停止旧运行并排空后新建不可变 rollout 文件（经 `history_base` 保留前缀），对 SQLite `rollout_path` 做 CAS 切换，旧文件保留；不撤销外部副作用。v6 的“所有 rollback 创建新 thread”是 Guncat 简化，需诚实标注；或采用 Codex 式同 thread + 新 rollout/检查点指针切换以保持兼容语义。
7. **`ThreadRolledBack` 在当前 HEAD 不是运行时生产路径**：只在回放/迁移/fork 边界/测试出现；当前运行时回退是 `thread/revert`；`drop_last_n_user_turns` 按指令边界和 acceptance order 裁剪并联动回滚 retained context（授权证据）。
8. **模型请求装配**：每步复制 ContextManager 快照→归一化/媒体投影→与 top_level instructions/工具 schema 组成 Prompt；基础指令与工具在 Responses 构造时放顶层/前缀项，不混入历史；世界状态模型可见部分作为普通 ResponseItem 写历史，快照另存 WorldState。v6 要区分 canonical history 与 static instructions/tool schemas，不要把 system prompt 计入历史 items。
9. **工具输出截断**：live history 在记录时按模型目录策略截断，rollout 保留完整 payload；完整 payload 永不删（good）。
10. **检查点安装无 CAS**：Codex 锁内改 live state 后追加 rollout（依赖内存锁/顺序）；v6 的 RDB 事务+指针 CAS+txn_ledger 是 Guncat 必要增强，需自己证明而非说是 Codex 同款。
11. **工具/abort**：运行时 cancel 文本是 `"aborted before dispatch"` / `"aborted by user after {secs}"`（带真实 call_id、新 ID）；投影补齐 `"aborted"` + 确定性 UUIDv5 只发生在 prompt 副本 normalize_history，不写 rollout。v6 要区分运行时 abort 与投影补齐事实。
12. **WorldState**：Codex 有独立 WorldState 快照/渲染与 resume/rollout replay；v6 目前没建模，需确认 Guncat 是否需要（环境/文件状态影响提示）。

## 2. 对 design/30 的修订方向（合并 43/45/46）

1. 把“RetainedContext”改名/拆分为两层：
   - **Core**：Codex-style Transcript + ReplacementCheckpoint（exact replacement vector + summary + host context items + pending insertion order）+ InputQueue/sampled watermarks。
   - **Guncat 增强 A（model-visible Memory Facts）**：host-owned bounded facts（user_constraints, verified_facts, verified_answers, working_notes tool, artifact hints）渲染成 replacement_history 中的 host context item；带 per-family incomplete flags；不是 Codex RetainedContext，也不宣称 Codex 已有。
   - **Guncat 增强 B（authorization/review evidence）**：可后续选择保留 Codex 式 model-invisible RetainedContext（若需要 guardian/授权），但与主模型工作记忆分开，v6 第一版可不做。
2. 显式定义 checkpoint replacement vector 投影顺序与 history_sequence 分离（见 research/45 §1）：vector 显式顺序；summary 插入到第一条未采样 pending 项之前；定义 `visible_suffix_from_sequence`/head coverage；明确后续压缩如何在 vector 顺序中找 pending；见 45 §1。
3. 明确 fork/sequence 命名空间（45 §2）和 fork 时 Memory Facts filter/rebuild + incomplete（45 §3）。
4. 标注所有 Guncat 增强（outbound attempts、tool batches/unknown、Memory Facts/notes、RDB txn/CAS/postDigest、per-session encryption erase）为新增设计，逐项最小化并从 Codex 源码对照中剥离“Codex 同款”措辞。
5. 其他见 44 的 tool/attempt/token 阈值与测试清单。

## 3. 状态

仍不开工；待 `research/43-v6-adversarial-review.md` 回来合并为 design/31（v6 精确规范），再自我攻击/验证。

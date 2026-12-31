# 08 — Structured Working Memory / Evidence Chain / Artifact Tracking Patterns

时间：2026-12-30 UTC
性质：只读外部与本仓取证 + 设计建议；**不修改任何仓库，不据本文直接编码**。
范围：成熟 agent 系统的结构化工作记忆、证据链、产物追踪、连续压缩下的保留/淘汰/失效/验证，以及 plan/todo/artifact 跨压缩持久化。
读者：Guncat HarmonyOS 上下文内核设计者。

## 0. 结论先行

**事实**：Codex、DeepSeek Harness、Guncat 当前实现、SCH 论文、OpenAI Cookbook 的共同教训不是“把摘要写得更好”，而是把四种东西分开：

1. **当前语义状态**：目标、约束、事实/假设、工作项生命周期、阶段；
2. **支撑证据**：原始 action/observation、用户原话、验证输出、文件/产物定位；
3. **模型可见投影**：每轮实际发给模型的 state + pending + recovered evidence + recent tail；
4. **宿主权威记录**：事件、替换记录、checkpoint、投递水位、预算、审计元数据。

**判断**：Guncat 当前 `guncat_state_summary_v2` 六节是强格式约束，但仍把“状态、证据、引用、下一步”都压进一段模型摘要。连续多次压缩后，无法回答“这个结论由哪条原始证据支持、证据是否还在、是否被后续验证推翻、产物在哪里、哪些内容被裁剪”。这不是文案问题，而是缺少宿主持有的 typed working state 和 append-only evidence archive。

**建议**：新增 `WorkingMemory` 作为宿主权威状态，六节摘要降级为它的**派生渲染视图**，不再承担唯一事实源职责。任何压缩都不得直接覆盖 evidence；只能推进 state revision、写入 replacement record、更新可见性。所有淘汰必须显式标记 incomplete/omitted，所有模型提议的状态变更必须经宿主确定性校验。

---

## 1. 来源与证据分级

### 1.1 一手来源（本地源码/文档，事实）

| 来源 | 精确位置 | 用途 |
|---|---|---|
| Codex 本地压缩提示词 | `C:\Users\a1519\Documents\GitHub\codex\codex-rs\prompts\templates\compact\prompt.md` | 通用 handoff 四要素 |
| Codex 摘要前缀 | `...\prompts\templates\compact\summary_prefix.md` | “另一个模型摘要”交接框架 |
| Codex 本地压缩 | `...\core\src\compact.rs:73, 150-646, 648-888` | 保留、摘要安装、pending input、overflow、analytics |
| Codex pending input | `...\core\src\compact_pending_input.rs:10-49` | 未投递邮件保留与摘要插入位置 |
| Codex remote v2 保留 | `...\core\src\compact_remote_v2.rs:634-805, 1305-1307` | 跨窗口 pin、预算内 newest-first 保留 |
| Codex 宿主保留上下文 | `...\history\src\retained_context.rs:1-55, 220-259, 259-330, 340-835` | bounded families、完整度标记、恢复/回滚 |
| Codex 历史/笔记恢复工具 | `...\ext\history-notes\src\requests.rs:21-229`、`tools.rs:89-99`、`extension.rs:31-33,113-157` | 模型按需恢复、私有笔记、分页与截断声明 |
| Codex update_plan | `...\protocol\src\plan_tool.rs`、`prompts\src\update_plan_instructions.rs`、`core\src\context\world_state\collaboration_mode.rs:32-51` | 计划是工具调用状态，不是压缩摘要 |
| DeepSeek Harness 摘要 | `C:\Users\a1519\Documents\GitHub\deepseek-harness\packages\compaction\compaction-basic\src\summarizer.ts:62-109, 271-308` | checkpoint 框架、旧摘要合并、KV 前缀复用 |
| DeepSeek Harness 事务 | `...\compaction-basic\src\region.ts:47-110, 289-374, 440-490, 582-806` | shadow seqs、稳定面、事务事件、必须更小 |
| DeepSeek tool-result pruner | `...\packages\compaction\compaction-tool-result-pruner\` | 确定性裁剪与 shadow-price 事件 |
| DeepSeek todo | `...\packages\todo\tool-todo\src\index.ts:1-10, 142-178, 232-249`、`types.ts:14-46`、`reminder.ts:20-162` | 整体快照、投影、turn 清理、陈旧提醒 |
| DeepSeek goal | `...\packages\goal\goal\src\domain.ts:23-66`、`fold.ts:104-295`、`...\packages\goal\tool-goal\src\authority.ts` | revision/CAS/tombstone/完成权威 |
| DeepSeek session reference | `...\packages\context\session-reference\src\projection.ts:25-163`、`spill.ts:12-58`、`index.ts:303-395` | 跨会话证据、截断通知、full snapshot spill |
| Guncat 现状设计 | `C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\docs\architecture\context-compaction.md:9-137` | 三层模型、checkpoint v1、保留预算 |
| Guncat v1 checkpoint | `...\entry\src\main\ets\common\ContextCheckpoint.ts:7-71, 146-235` | 摘要+边界+指纹+保留原话 |
| Guncat v2 摘要契约 | `...\.tmp\worktrees\context-engineering\entry\src\main\ets\common\ContextCompression.ts:9-55, 69-247, 269-432` | 六节、严格校验、原始摘要与指标 |
| Guncat 原话保留 | `...\entry\src\main\ets\common\CompactionRetention.ts:4-90` | 16K/6K、头尾截断 |
| Guncat Android 产物 | `C:\Users\a1519\Documents\GitHub\Guncat-Work-for-android\src\core\common\WorkArtifacts.ts:1-146` | 从变更工具调用派生文件、显式 select_artifacts |
| Guncat Android 预算 | `...\Guncat-Work-for-android\src\core\common\ContextBudget.ts:54-159` | 三级预算、summaryEndIndex、尾部保留 |

### 1.2 公开资料（事实；本地留存副本）

| 资料 | URL / 本地副本 | 关键内容 |
|---|---|---|
| SCH: Semantic Context Handoff with On-Demand Evidence for Long-Horizon Agents, arXiv:2611.24357v1 | `https://arxiv.org/abs/2611.24357`、`https://arxiv.org/html/2611.24357`；本地 `ocla.html` / `ocla.txt` | state–evidence separation、support/lineage、稀疏 delta、revision-aware recovery |
| OpenAI Cookbook: Use memory and compaction to review evidence across agent runs | `https://developers.openai.com/cookbook/examples/agents_sdk/evidence_review/readme.md`；本地 `cookbook_evidence.md` | 严格记忆枚举、compaction session、证据引用校验 |
| Cookbook 示例源码 | `https://github.com/openai/openai-cookbook/tree/c6dd79e761bb205199be524ae3247336d445f2f8/examples/agents_sdk/evidence_review`；本地 `evidence_review.py`、`test_evidence_review.py` | `extra="forbid"`、逐条 source + 连续原文 quote、unknown、checkpoint 测试 |

### 1.3 本文标注约定

- **【事实】** = 可在上述来源中直接核对的行为、字段或约束。
- **【推断】** = 从事实归纳出的失效机理，不是某项目的明示声明。
- **【建议】** = 面向 Guncat 的设计主张，不是已有实现，不应被当作“成熟项目都这么做”。

---

## 2. 成熟模式一：宿主保留的结构化事实，不依赖模型摘要

### 2.1 Codex `RetainedContext`：最直接的可借鉴先例

**【事实】** `history/src/retained_context.rs` 文件头明确写着：这些是“Bounded host-owned facts outside the model's compaction contract”；checkpoint 与实时记录使用同一套准入规则，渲染只是消费者。

核心结构：

- `RetainedUserMessage { turn_id, message_id, text, complete, origin, phase }`（`:50-65`）。`complete=false` 表示证据不完整，而不是“有一段不完整授权”。
- `VerifiedAnswer { turn_id, call_id, questions }`，注释强调“host-verified user reply, never an inferred permission”（`:37-47`）。
- `DeliveredAssistantMessage`、`AcceptedFileAudio` 分属不同 family（`:167-188`），助手上下文有独立预算，不能挤掉用户限制。
- `RetainedContext` 是**模型不可见**、随 compaction checkpoint 一起持久化的稀疏快照（`:220-253`）。
- 每 family 上限 `MAX_FAMILY_RECORDS = 8`、`MAX_RECORD_BYTES = 16_384`、`MAX_FAMILY_BYTES = 65_536`（`:32-34`）。
- `bound_family_with_limit` 先按 acceptance order 排序，再按记录数和序列化字节数裁剪；发生驱逐时设置 `*_incomplete = true`（`:263-295`）。
- 超大单条记录不是保留截断正文，而是清空文本、标 `complete=false`、截断相关 ID（`:297-330`）；`AcceptedFileAudio` 超限则整条省略，且“IDs must never be truncated”（`:322-329`）。
- `restore()` 明确“Restoring a saved thread must not bypass the live storage limits”，并重新 bound 所有 family（`:733-798`）。
- `rollback()` 按 acceptance order/turn/message 边界清理，无法精确证明时设置 `user_messages_incomplete`（`:808-833`）。

**【推断】** 这套设计的关键不是“保留 8 条”，而是三个性质：宿主拥有、模型不可见、丢失可观测。它把“记忆是否完整”从模型自述变成了宿主可验证状态。

### 2.2 对 Guncat 的直接含义

Guncat 当前 `ContextCheckpoint.retained` 只有 `messageId/content/originalChars/truncated`（`CompactionRetention.ts:4-24`）。它有截断记录，但没有：

- 证据 family 分类与独立预算；
- `complete/incomplete` 的 family 级事实；
- acceptance order 与投递水位；
- 主持校验过的授权/回答语义；
- 从 checkpoint 恢复时重新施加预算的逻辑。

**【建议】** 不要扩张现有 `retained` 字段来冒充 working memory；应建立独立的 `WorkingMemoryStore`，由宿主在用户消息、工具结果、验证结果、产物写入时同步记录，压缩只引用其 revision。

---

## 3. 成熟模式二：压缩是替换，不是“摘要的摘要”

### 3.1 Codex 本地压缩

**【事实】**

- `COMPACT_USER_MESSAGE_MAX_TOKENS = 20_000`（`compact.rs:73`）。
- `build_compacted_history_with_limit` 先选显式 pin，再从新到旧遍历真实 user messages，按剩余 token 预算保留；已 pin 的 user 不重复扣预算；非纯文本内容不做“伪文本重建”，超预算时保留文本投影并标记 `mark_retained_sources_incomplete`（`compact.rs:768-874`）。
- 旧 summary 被 `is_summary_message` 识别；`annotated_user_messages` 排除 summary（`compact.rs:648-676`）。新历史末尾追加新的 `CompactionSummary`（`compact.rs:875-887`），初始 context 插到最后真实 user/summary 之前（`compact.rs:704-753`）。
- 压缩期间若 context overflow，删除最旧 item 并重试，理由是保持 prefix cache、保留近期消息（`compact.rs:385-393`）。
- pending mail：`pending_mail_sequence` 找 `history_sequence > sampled_through` 的首个 agent message；`is_retained_pending_mail` 对 ≤10K token 的未投递消息保留；`insert_summary` 把摘要放在 pending mail **之前**，避免摘要假装已经回应未投递输入（`compact_pending_input.rs:10-49`）。
- `CompactionAnalyticsAttempt` 记录 before/after context tokens、summary tokens、cached tokens、duration、status 等（`compact.rs:502-595`）。

**【事实】** Codex 的通用 compact prompt 只有四项：progress/decisions、constraints、next steps、critical data/references（`prompt.md`）。`summary_prefix.md` 明确告诉接手模型“另一模型摘要，可访问其工具状态”。

**【推断】** Codex 并未靠 prompt 保证工作记忆完整；真正的防退化来自 host retained context、真实 user 保留、pending mail、replacement history、投递证明和恢复工具。摘要只是交接索引。

### 3.2 DeepSeek Harness：事务化 shadow，而非破坏性替换

**【事实】**

- `summarizer.ts:62-67` 用 `<compacted-summary>` + `<recent-messages>` 框架；`:88` 要求旧摘要“preserve facts that are still true and merge newer information instead of copying it forward”。
- summarization request 复用对话前缀以命中 KV cache；遇到 `max-tokens` 失败；拒绝图片输出（`:293-308`）。
- `region.ts` 把压缩记录为 `compaction/start` → `compaction/summary` → 替换 user message → `compaction/end`。summary event 携带 `shadowedRange`、`shadowedSeqs`、`omittedSeqs`、`toolResultLimits`、`shadowedTokenCount`、`provider/model/maxTokens/usage/rawOutput/llmStreamCall`（`:47-96, 735-780`）。
- `shadowedRange` 是 surface-position span，允许 start > end；`shadowedSeqs` 是被遮蔽的真实 session seq（`:440-490`）。
- 稳定面检查：`whole-surface` / `selected-span`；变化抛 `SurfaceChangedError`（`:80, 110, 289-374, 694-722`）。
- 结果必须严格小于被遮蔽内容，否则报 `manual compaction could not produce a smaller summary`（`:374, 676`）。
- 预算不足时先尝试 tool-result limits，再省略最旧 seq（`withOldestOmitted`，`:582-633`），且把 omittedSeqs 写入 summary event。

**【推断】** DeepSeek 的防失忆关键不是 `<compacted-summary>` 标签，而是：原始 seq 不丢、shadow 关系可审计、压缩前后均有版本校验、缩减是事务性事件。对 Guncat 的等价物应是 `replacement record` + `shadowedItemIds` + `omitted ranges` + `prefix/version CAS`，而非只存最终 summary。

### 3.3 Guncat 已有但未闭合的部分

**【事实】**

- 主仓 v1 `ContextCheckpoint` 仅存 `version/id/trigger/summary/coveredThroughMessageId/coveredMessageCount/prefixFingerprint/retained/model/provider`（`ContextCheckpoint.ts:7-71`）。
- worktree v2 `CompactionSummaryContract` 有 begin/end markers、六节固定标题、严格错误码：`model_output_limit`、`unexpected_tool_call`、`missing_end_marker`、`duplicate_marker`、`invalid_marker_order`、`outer_text`、`empty_summary`、`unexpected_code_fence`、`leading_section_text`、`unexpected_heading`、`invalid_heading_order`、`missing_section`、`empty_section`（`ContextCompression.ts:72-247`）。
- `CompactionSummaryResult` 保留 `rawText/rawChars/finishReason/errorCode`，`ContextCompactionMetrics` 记录 before/after、prune、summary model attempts、cache/cost、fallback trims、duration（`ContextCompression.ts:34-55, 269-305`）。
- 架构文档要求摘要“发现与证据（区分已验证、推断、未验证）”，但安装时又把摘要截到 `WORK_SUMMARY_MAX_CHARS`（`context-compaction.md:83`）；设计稿已明确“用户已明确禁止”固定字符上限（`design/00-target-architecture-v1.md:244-251`）。

**【推断】** v2 的强校验能保证“六节都在”，不能保证“事实有证据、证据可恢复、结论仍成立”。这恰好对应 `00-guncat-as-is.md` 第 4.9 条：“摘要契约强但语义弱”。

---

## 4. 成熟模式三：状态与证据分离，证据可按需重入

### 4.1 SCH 的核心表示

**【事实】** SCH（arXiv:2611.24357）把每轮 handoff 定义为 `C_t = [x, S_t, P_t, R_t]`：系统/任务指令、当前语义状态、待处理新证据、恢复出的历史证据。模型同轮输出稀疏 delta `Δ_t` 和动作 `a_t`；确定性 controller 计算 `S_{t+1} = V(S_t, Δ_t, L_t)`，执行动作，存 `e_t = (t, a_t, o_t)` 到 append-only archive `L_t`（正文 §3、§3.1–3.2）。

语义状态包括：constraints、active facts、open work、completed/blocked work、current phase（附录 D.1）。事实概念形式：

```
f = (id, kind, scope, statement, support)
support ⊆ dom(L)
```

其中 support 是直接引用证据；work item 另有 lineage。附录 D.1 强调：这样“unverified hypothesis, observed repository fact, verified edit remain distinguishable”。

**【事实】** 证据验证边界（D.3）：

- controller 检查引用 ID 是否存在、证据类型是否满足转移要求、生命周期结构是否合法；
- 这些检查**不证明**模型写的 statement 被 observation 语义蕴含；
- 核心不变量：`z ∈ S_t ⇒ the provenance needed to revise z remains addressable in L_t`。

**【事实】** acknowledgement 只改可见性不改存储：ack 后 `e_i ∉ P_{t+1}` 但 `e_i ∈ L_{t+1}`（D.4）。即“evidence may leave prompt ⇏ evidence is destroyed”。

### 4.2 Revision-aware recovery

**【事实】**（正文 §3.3、D.5）：

- 普通 continuation：active facts/open/blocked work 的 direct support + lineage 可重放；
- 显式 revision：新失败与可修订状态冲突，或模型 delta 撤销事实/重开已完成工作；此时 completed-work provenance 也进入候选；
- orphan retrieval：仅针对“源码检查类动作”，且需共享至少一个 active path 或至少两个 active retrieval terms；这是词法、接口特定规则，不推断新根因；
- recent tail：最多 3 个已 ack 的近期 evidence steps，排除 pending 与已通过 state/safety 选中的记录；
- 全局 replay step cap、support/lineage/recent/orphan 配额、去重后限额、审计元数据均由 controller 持有。

**【事实】** 实验配置：semantic-state cap 12,000 chars、historical replay cap 12,000 chars、global replay-step cap 12、safety/recent/orphan caps 6/3/4、revision-replay cap 6、anti-overresearch threshold 12 inspections（附录 E.1）。

**【事实】** 主结果：受控 150-task 研究 80.0%→86.9% Pass@1，完整系统相对最强基线少 43% tokens、41% wall-clock（摘要/§4）。机制审计：83/150 任务出现显式 revision，平均每任务 4.60 次；重放旧证据平均年龄 18.48 steps，95.6% 的重放证据 >3 steps（表 8）。

**【推断】** 对移动端最关键的可借鉴点不是完整 SCH 算法，而是：**让状态携带 support/lineage ID；证据离开 prompt 后仍可按这些 ID 回到原始记录**。没有这层，连续压缩只能做“叙事保真”，不能做“可修订保真”。

### 4.3 OpenAI Cookbook：严格记忆 + 证据引用校验

**【事实】**

- 可复用 memory 是严格枚举：只允许 `questions_first` / `chronological`，`ConfigDict(extra="forbid")`；应用明确拒绝额外字段，把 case details/free-form instructions 排除在可复用记忆外（`evidence_review.py:45-47`；`cookbook_evidence.md:65`）。
- `Finding` 必须有 `source` 和 `quote`；校验 `finding.source` 属于已知 source、`quote` 非空、且 `quote in documents[source]`（`evidence_review.py:50-52, 153-164`）。
- 状态包含 `unknown`，缺失事件不得推断（`evidence_review.py:62-63, 164`；cookbook 明确“The document gives no answer. Expected ... unknown”）。
- 使用 `OpenAIResponsesCompactionSession` + `run_compaction({"force": True})`；测试断言 compaction item 替换前序 items，最终输入含 checkpoint 和新 batch（`evidence_review.py:116-144`；`cookbook_evidence.md:81-97`）。
- 文章同时警告：quote 匹配不等于支持结论，文件仍需 `review_required`（`cookbook_evidence.md:103`）。

**【推断】** 这是“证据链验证”的低成本底线：引用必须能定位、引文必须是原文连续子串、未知必须能表达。SCH 负责更深的状态/证据一致性，Cookbook 负责可机械执行的引用真实性。

---

## 5. 成熟模式四：按需恢复工具，而非把一切塞回摘要

**【事实】** Codex `ext/history-notes` 提供模型可见但私有的恢复工具：

- `history.list_windows` / `history.list_items` / `history.read_item` / `history.search_contents`，使用 opaque window/item IDs、cursor 分页、`offset_chars`、`limit_chars`、`max_chars_per_item`；响应有 `content_incomplete`/`truncated_content`，提示用 `read_item` 取全文（`requests.rs:21, 81-156`；`responses.rs:48-57`；`tools.rs:89-99`）。
- `notes.list_files_by_prefix` / `notes.read_file` / `notes.search_contents` / `notes.append_to_file` / `notes.write_file`；虚拟路径、单文件 ≤1,000,000 UTF-8 bytes、跨 agent 路径规则、读写后 listings/search 最终一致（`requests.rs:25, 182-229`）。
- thread hint 注入 `PromptSlot::ContextWindow`；`MAX_THREAD_HINT_BYTES = 4_000`、`MAX_NOTE_CONTENT_BYTES = 16_000`，超限或失败则不注入（`extension.rs:31-33, 113-157`）。
- 工具说明要求模型“Use it silently to continue the task”，不得向用户披露工具、路径、存储机制或私有内容（`requests.rs:21,25`）。

**【事实】** DeepSeek `session-reference` 对跨会话引用采用类似“有界预览 + 明确省略事实 + 全量 spill locator”：`prepareReferenceOmission` 在 `truncated` 时保存完整投影到 spill store，inline notice 带 `capturedThroughSeq` 与 `fullSnapshot`；存储未配置/保存失败也有明确状态（`spill.ts:12-58`）。`retainReferencedSession` 在预算内先删最旧非 checkpoint，再截断最长消息（`projection.ts:75-163`）。

**【建议】** Guncat 已有 session JSONL、`.spill/`、workspace 文件和 `session_search`（`00-guncat-as-is.md` 第 1 节与入口表）。应优先把它们提升为 working memory 的证据后端，提供按 `evidenceId` 读取、按 path/term 搜索、截断偏移读取，而不是先造新的“记忆模型”。模型可见工具要小而明确；宿主内部检索可复用现有存储。

---

## 6. 成熟模式五：plan / goal / todo / artifact 是宿主投影，不是摘要段落

### 6.1 Codex

**【事实】** `update_plan` 是工具；`update_plan_enabled` 控制协作模式中的计划提示（`core/src/context/world_state/collaboration_mode.rs:32-51`、`config/mod.rs:1261, 3052`）。计划状态通过会话中的工具调用及其结果呈现；在已检查的 compaction 代码中，未发现对 `update_plan` 的专用保留分支。压缩后计划是否保留，取决于它是否落入真实 user/retained/pending 或被摘要复述。

**【推断】** 这是一种风险：如果计划只存在于工具调用里，而压缩把工具调用折叠进 summary，计划身份、状态和完成条件都可能退化成叙述。Guncat 不应复制这个弱点。

### 6.2 DeepSeek Harness

**【事实】**

- `todo/write` 是 whole-list snapshot；每次调用 append 到 session，replay last-write-wins，UI 从 session events 渲染（`todo/tool-todo/src/index.ts:1-10, 232-249`）。
- `todos` 是 `SessionProjectionSummaryExcluded`，即不进入摘要投影；`turn/start` 清空当前投影，`turn/end` 保留完成清单可见（`index.ts:142-178`）。注释明确“log-only, never derived model history”（summary handoff）。
- `todo-reminder` 是独立 projection/injection：记录未完成 todos、距离上次 anchor 的 assistant message 数，周期性注入提醒，且要求“Keep this maintenance note out of the response to the user”（`reminder.ts:20-30, 56-162`）。
- `GoalSnapshot` 有 `id/revision/objective/phase/blockedReason/maxGoalRounds`；变更以 `goal/change` 全快照事件写入，fold 校验严格字段、正整数 revision、blockedReason 只有 code/message、禁止修改 objective/maxGoalRounds、CAS 要求精确 `revision+1`；clear 使用 `{id, revision}` tombstone（`goal/src/domain.ts:23-66`、`fold.ts:104-127, 180-295`）。
- `tool-goal/authority.ts` 把“完成权威”与直接人类输入或精确 goal round 绑定，避免模型仅凭叙述宣布完成（summary handoff 中已核实）。

### 6.3 Guncat Android artifact

**【事实】** `WorkArtifacts.ts` 从工作模式消息里的工具调用派生“生成/改动文件”；优先使用模型最后一次 `select_artifacts` 显式清单，否则回退到 `MUTATING_TOOLS` 的路径提取；合并 diff 元数据；这是 UI 汇总逻辑，不是模型上下文记忆（`WorkArtifacts.ts:1-15, 40-146`）。

**【推断】** artifact 目前解决的是“给用户看哪些文件”，不是“让模型跨压缩知道产物及其验证状态”。后者需要把 artifact 变成带 evidenceId、content hash/version、创建/修改动作、验证状态的持久记录。

---

## 7. 为什么连续压缩会退化为模糊叙事

**【推断】** 综合以上来源，可归纳为六个可验证的退化机制：

1. **状态自足幻觉**：摘要把“当前解释”写成完整世界，后续模型无法区分 observed fact / hypothesis / verified edit。SCH D.1 明确反对这种 self-sufficient state。
2. **证据不可寻址**：摘要只留结论，不留 support/lineage；旧 observation 一旦离开窗口，修订时无从恢复。
3. **摘要的摘要漂移**：每代摘要都改写前代措辞；DeepSeek 只能要求“merge facts still true”，但若无原始 shadow/seq 与宿主状态，无法检测改写损失。
4. **静默截断**：固定字符上限、head/tail cut、token 预算驱逐把“缺失”伪装成“完整”。Codex/DeepSeek 都以 incomplete/omitted 显式标记；Guncat 的 `truncated` 只覆盖单条用户原话。
5. **投递错位**：压缩期间新输入被摘要“提前回应”或被裁掉。Codex 用 `sampled_through` + pending mail 顺序避免。
6. **计划/产物脱离状态**：plan/todo/artifact 只在工具历史或 UI 派生中，压缩后失去身份、状态、完成条件与验证证据。

**【建议】** Guncat 的验收不应再是“六节齐全、摘要更短”，而应是：跨 N 次压缩后，给定任一 state item，能机械回答：

- 原始证据 ID 是什么？是否仍存在？是否被裁过？
- 该结论是 observed / inferred / verified / superseded 哪一种？
- 哪个后续证据支持/推翻它？当前 revision 是多少？
- 关联 work item 状态是什么？谁有权标记完成？
- 关联 artifact 的路径、版本/哈希、验证状态是什么？

---

## 8. 推荐架构：WorkingMemory 与 EvidenceArchive 分离

### 8.1 所有权划分

| 对象 | 权威所有者 | 是否模型可见 | 是否跨压缩持久 | 说明 |
|---|---|---|---|---|
| `WorkingMemory` | 宿主 ContextKernel | 仅投影可见 | 是 | 当前目标/约束/事实/假设/工作项/阶段/验证/引用 |
| `EvidenceArchive` | 宿主（复用 session JSONL、`.spill/`、workspace、tool records） | 仅按需投影 | 是 | append-only，原始 action/observation/quote/hash |
| `WorkingMemoryDelta` | 模型提议、宿主校验 | 输入 | 审计留存 | 稀疏变更；不可直接改权威状态 |
| `ReplacementRecord` | 宿主 | 间接 | 是 | 本次模型窗口完整替换、shadow 范围、omitted、预算 |
| `SummaryArtifact` | 宿主保存模型原文+规范化 | 是 | 是 | 六节摘要是派生交接视图，不是事实源 |
| `PlanProjection` / `ArtifactProjection` | 宿主 | 按需投影 | 是 | 从事件/状态派生，不依赖摘要 |

### 8.2 模型可见与宿主保留的边界

**【建议】模型只应看到：**

1. 规范化 `WorkingMemory` 投影（有预算、有 revision、有 completeness 标记）；
2. `pending evidence`（尚未 ack/处理的新证据）；
3. 按 support/lineage/revision 恢复的证据摘录（带 evidenceId、截断/偏移信息）；
4. 最近原文 tail；
5. 当前 plan/todo/artifact 的必要投影。

**【建议】宿主必须保留但不直接塞给模型：**

- 全量 evidence archive、raw summaries、每次 delta 的原始输出与校验结果；
- replacement records、checkpoint chain、delivery/sampled watermarks、history/version CAS；
- 所有预算分项、驱逐/省略/截断事实、模型/provider/protocol 绑定；
- plan/todo/artifact 的事件日志、revision/tombstone、验证状态与来源；
- 审计索引：superseded facts、contradiction flags、verification status、raw summary hash。

### 8.3 与现有目标架构的关系

**【建议】** 本文是 `design/00-target-architecture-v1.md` 的补充而非替代。目标架构已有 `HistoryItemEnvelope`、`ReplacementRecord`、`CheckpointChain`、`ProtocolBinding`、预算账本、提交协议、恢复重建。本文补齐其中缺失的 `SummaryArtifact.semantic payload`：**WorkingMemory + EvidenceRef + 状态转移校验**。连续压缩时，下一代 replacement 必须基于上一代 replacement 构造，但 WorkingMemory 的 support/lineage 指向原始 evidence，不允许指向“上一代摘要中的某句话”。

---

## 9. 建议的 Guncat `WorkingMemory` ArkTS schema

> **【建议】** 以下为设计草案，用于讨论和测试建模，不是现有代码。命名遵循 ArkTS 现有 class/JSON 风格；落地时需服从 `implementation-baseline.md` 与构建约束。

### 9.1 顶层

```ts
export type WorkingMemoryPhase = 'inspect' | 'implement' | 'verify' | 'submit' | 'blocked';
export type TruthStatus = 'observed' | 'inferred' | 'verified' | 'superseded' | 'retracted';
export type WorkStatus = 'open' | 'in_progress' | 'blocked' | 'completed' | 'reopened';
export type EvidenceKind =
  | 'user_message' | 'assistant_message' | 'tool_call' | 'tool_result'
  | 'file_snapshot' | 'diff' | 'command_output' | 'validation'
  | 'artifact' | 'external_reference' | 'summary_excerpt';

export class EvidenceRef {
  evidenceId: string = '';
  kind: EvidenceKind = 'tool_result';
  sourceItemId: string = '';
  sourceMessageId: string = '';
  turnId: string = '';
  seq: number = 0;
  path: string = '';
  uri: string = '';
  contentHash: string = '';
  sourceVersion: string = '';
  quote: string = '';
  quoteHash: string = '';
  offsetChars: number = 0;
  limitChars: number = 0;
  complete: boolean = true;
  omitted: boolean = false;
  createdAt: number = 0;
}

export class WorkingFact {
  id: string = '';
  kind: 'constraint' | 'fact' | 'hypothesis' | 'root_cause' | 'decision' |
        'edit' | 'verification' | 'open_question' = 'fact';
  scope: string = '';
  statement: string = '';
  status: TruthStatus = 'observed';
  confidence: 'low' | 'medium' | 'high' | 'unknown' = 'unknown';
  support: EvidenceRef[] = [];
  lineage: EvidenceRef[] = [];
  supersedes: string[] = [];
  contradictedBy: string[] = [];
  verificationStatus: 'not_required' | 'pending' | 'passed' | 'failed' | 'unknown' = 'unknown';
  verifiedBy: EvidenceRef[] = [];
  firstSeenRevision: number = 0;
  lastConfirmedRevision: number = 0;
  expiresAtRevision: number = 0;
  sourceHash: string = '';
  tombstone: boolean = false;
}

export class WorkItem {
  id: string = '';
  title: string = '';
  status: WorkStatus = 'open';
  parentId: string = '';
  acceptanceCriteria: string[] = [];
  support: EvidenceRef[] = [];
  lineage: EvidenceRef[] = [];
  blockedReasonCode: string = '';
  blockedReasonMessage: string = '';
  completionEvidence: EvidenceRef[] = [];
  completionAuthority: 'human' | 'goal_round' | 'host_validation' | 'model_proposed' = 'model_proposed';
  reopenedBy: string = '';
  revision: number = 0;
  tombstone: boolean = false;
}

export class AttemptRecord {
  id: string = '';
  workItemId: string = '';
  hypothesisId: string = '';
  actionSummary: string = '';
  result: 'succeeded' | 'failed' | 'partial' | 'unknown' = 'unknown';
  failureSignature: string = '';
  evidence: EvidenceRef[] = [];
  artifactIds: string[] = [];
  supersededByAttemptId: string = '';
}

export class ArtifactRecord {
  id: string = '';
  path: string = '';
  kind: 'created' | 'modified' | 'deleted' | 'generated' | 'selected' = 'modified';
  sourceCallId: string = '';
  sourceEvidence: EvidenceRef[] = [];
  contentHash: string = '';
  sizeBytes: number = 0;
  version: number = 0;
  selectedByUser: boolean = false;
  selectedByModel: boolean = false;
  validationStatus: 'unverified' | 'passed' | 'failed' | 'stale' = 'unverified';
  validationEvidence: EvidenceRef[] = [];
  supersedesArtifactId: string = '';
  tombstone: boolean = false;
}

export class ValidationRecord {
  id: string = '';
  workItemId: string = '';
  artifactId: string = '';
  command: string = '';
  expected: string = '';
  observed: string = '';
  status: 'passed' | 'failed' | 'blocked' | 'unknown' = 'unknown';
  evidence: EvidenceRef[] = [];
  runAt: number = 0;
  revision: number = 0;
}

export class WorkingMemoryCompleteness {
  factsComplete: boolean = true;
  workItemsComplete: boolean = true;
  artifactsComplete: boolean = true;
  evidenceComplete: boolean = true;
  evictedFactCount: number = 0;
  evictedWorkCount: number = 0;
  evictedEvidenceCount: number = 0;
  omittedSeqs: number[] = [];
  notes: string[] = [];
}

export class WorkingMemory {
  schemaVersion: number = 1;
  memoryId: string = '';
  conversationId: string = '';
  revision: number = 0;
  baseHistoryVersion: number = 0;
  phase: WorkingMemoryPhase = 'inspect';
  objective: string = '';
  constraints: WorkingFact[] = [];
  facts: WorkingFact[] = [];
  workItems: WorkItem[] = [];
  attempts: AttemptRecord[] = [];
  artifacts: ArtifactRecord[] = [];
  validations: ValidationRecord[] = [];
  references: EvidenceRef[] = [];
  nextActions: string[] = [];
  completeness: WorkingMemoryCompleteness = new WorkingMemoryCompleteness();
  rawSummaryArtifactIds: string[] = [];
  updatedAt: number = 0;
}
```

### 9.2 模型输出只允许是 delta

```ts
export type WorkingMemoryOp =
  | { op: 'add_fact'; fact: WorkingFact }
  | { op: 'revise_fact'; id: string; expectedRevision: number; patch: Object }
  | { op: 'drop_fact'; id: string; expectedRevision: number; reason: string }
  | { op: 'set_phase'; phase: WorkingMemoryPhase }
  | { op: 'open_work'; item: WorkItem }
  | { op: 'update_work'; id: string; expectedRevision: number; patch: Object }
  | { op: 'complete_work'; id: string; expectedRevision: number; evidence: EvidenceRef[] }
  | { op: 'reopen_work'; id: string; expectedRevision: number; reason: string; evidence: EvidenceRef[] }
  | { op: 'record_attempt'; attempt: AttemptRecord }
  | { op: 'record_artifact'; artifact: ArtifactRecord }
  | { op: 'record_validation'; validation: ValidationRecord }
  | { op: 'set_next_actions'; actions: string[] }
  | { op: 'ack_evidence'; evidenceIds: string[] };

export class WorkingMemoryDelta {
  baseMemoryRevision: number = 0;
  baseHistoryVersion: number = 0;
  ops: WorkingMemoryOp[] = [];
  rawText: string = '';
  model: string = '';
  provider: string = '';
  protocol: string = '';
  createdAt: number = 0;
}
```

**【建议】** `WorkingMemory` 是权威物化视图；模型只提交 `WorkingMemoryDelta`。宿主执行确定性 `reconcile(memory, delta, evidenceIndex)`，返回 `acceptedOps/rejectedOps/partialReasons`，任何 rejected op 都不得静默消失。

---

## 10. 合并规则：稀疏 delta + 全快照，双轨并存

### 10.1 为什么两者都要

- **【事实】** SCH 用 sparse delta 降低重复生成与意外改写，controller 仍持有物化状态（§3.1、D.2）。
- **【事实】** DeepSeek todo/goal 用 whole-snapshot 事件简化 replay/CAS：todo last-write-wins；goal `goal/change` full snapshot + revision+1。
- **【建议】** Guncat 采用：**模型提交稀疏 delta；宿主在每个 checkpoint 持久完整 `WorkingMemorySnapshot`**。前者省 token、保留因果；后者保证崩溃恢复、回滚、迁移和跨版本校验不必重放所有 delta。

### 10.2 确定性 reconcile 顺序

**【建议】** 每次只在一个同步状态迁移段内按固定顺序应用，跨 await 的异步准备不得持有可变引用：

1. 校验 `baseMemoryRevision === current.revision`，否则整批 stale；可选择仅重放无冲突 op，但必须记录 `stale_base`。
2. 校验 `baseHistoryVersion`/prefix fingerprint；不匹配则拒绝安装，不改写当前状态。
3. 逐 op 做结构校验：ID 存在性、字段枚举、字符串规范化、数组去重、禁止未知字段（对齐 cookbook `extra="forbid"`）。
4. 解析 `EvidenceRef`：必须能定位到 `EvidenceArchive` 的 canonical record；校验 `contentHash/sourceVersion/quote`。
5. 执行生命周期转移：open→in_progress→completed/blocked/reopened；非法转移拒绝。
6. 完成/验证类转移要求相应证据类别：diff/edit 才能完成 edit work，validation passed 才能完成 verification work（对齐 SCH D.3）。
7. 应用事实新增/修订：新事实取代旧事实时写 `supersedes`，旧事实 `status=superseded` 且保留，不物理删除。
8. 矛盾处理：若新验证与 active fact 冲突，标记 `contradictedBy`、触发 revision recovery，不直接抹掉旧事实。
9. 预算 bound：超限按第 11 节规则驱逐，并更新 `completeness`。
10. `revision++`，生成完整快照，写 `WorkingMemoryEvent` 与 `ReplacementRecord`，一次性提交。

### 10.3 幂等与重复投递

**【建议】**

- 每个 op 带 `opId`（实现时补入 union 外层 envelope），宿主记录 `appliedOpIds`；重复 op 幂等忽略，但仍返回已应用结果。
- 用户消息、工具结果、验证结果以 `sourceItemId + contentHash` 去重；同一 source 的重放不得产生新 fact/work item。
- `ack_evidence` 只改可见性，不删 archive；重复 ack 幂等。
- `complete_work`/`record_validation` 以 `workItemId + validation evidence hash` 去重，防止重试制造多个完成事实。

### 10.4 全快照与六节摘要的关系

**【建议】** 每次 checkpoint 保存：

```
WorkingMemorySnapshot {
  memory: WorkingMemory
  renderedSummary: string        // guncat_state_summary_v2，派生
  rawSummary: string             // 模型原始输出，审计
  summaryValidation: ...         // 复用 v2 严格校验
  replacementRecordId: string
}
```

恢复时优先用 `memory` 重建模型可见状态；`renderedSummary` 只作为兼容/交接文本。六节摘要中的每条关键结论应能通过 `factId/evidenceId` 对齐到 `memory`，无法对齐的句子标记 `unbound_narrative`，不得作为后续事实引用。

---

## 11. 保留与淘汰规则

### 11.1 分层预算

**【建议】** 不要只设一个总字符上限。按 family 独立预算，借鉴 Codex 的 `MAX_FAMILY_RECORDS/BYTES` 与 assistant/user 分账：

| Family | 默认保留策略 | 超限行为 |
|---|---|---|
| constraints / objective | 永久保留，除非用户显式修改/删除 | 不得被普通预算驱逐；冲突时保留多版本并标记 |
| verified answers / 显式授权 | 独立 family，优先于 assistant 文本 | 超限标 `verifiedAnswersComplete=false`，绝不推断授权 |
| active facts / hypotheses | 按 revision、support、work 关联、最近确认排序 | 驱逐旧/低价值项，保留 tombstone/计数 |
| open/blocked work | 全部保留；blocked 带原因 | 不得静默删除；完成项可转冷但仍可寻址 |
| completed work | 保留状态 + completion evidence；正文可转冷 | 仅在 lineage/support 可寻址时移出热状态 |
| attempts / failures | 保留 failureSignature、结果、证据 ID | 重复尝试合并；不得只留成功叙事 |
| artifacts | 保留 path/hash/version/validation；内容转冷 | 删除只写 tombstone；不因摘要缺失而消失 |
| validations | 保留最近与当前 work 相关；历史可归档 | 不得把 failed/unknown 压成 passed |
| raw summaries | 永久保留原文与 hash | 不参与热预算，存审计区 |
| evidence archive | append-only；按存储预算归档 | 不因模型上下文预算删除；只改可见性 |

### 11.2 热状态驱逐顺序

**【建议】** 当 WorkingMemory 投影超预算时，严格按以下顺序，且每一步都记账：

1. 先移除 `ack` 且无 active support/lineage 引用的 pending 投影（不删 archive）。
2. 压缩可重建的 evidence excerpt：保留 evidenceId、path、hash、quote、offset，不保留大段原文。
3. 合并重复 attempts：同 `failureSignature` 只留首次、最近、最终状态。
4. 将 completed work 的详细 lineage 转冷，只留 support 摘要与 locator。
5. 驱逐最久未确认且无 open work 引用的 `inferred` facts；保留 tombstone。
6. 截断单条超大 statement：必须保留 `complete=false` 与原文 evidence locator，禁止只留头尾却标 complete。
7. 仍超预算则拒绝安装新投影/触发重新压缩，不能静默裁掉 constraints、open work、未验证问题、failed validations。

### 11.3 不得淘汰的锚点

**【建议】** 以下内容有 `isAlwaysRetained` 等价语义：

- 用户最新且未完成的明确要求、硬约束、禁止事项；
- 所有 open/blocked work 的 acceptance criteria 与 blocked reason；
- 当前 phase 与所有未决 `open_question`；
- 最近一次失败验证及与其矛盾的 active facts；
- 所有 `unknown` 验证状态（防“没验证”变“已验证”）；
- 未投递 pending input（必须在 summary 之后、按原顺序保留）；
- 当前模型/provider/protocol 绑定、history/version/delivery watermarks。

---

## 12. 失效规则：source hash / version / expiry / tombstone

**【建议】** 每条 fact/artifact/validation 都必须能回答“何时不再可信”。

### 12.1 失效触发

| 触发 | 失效对象 | 动作 |
|---|---|---|
| 源文件/工具结果 `contentHash` 变化 | 引用它的 facts、artifacts、validations | 标记 `stale`；相关验证改 `unknown`；保留旧 evidence |
| `sourceVersion` / model / provider / protocol 变化 | 依赖该来源的结论与预算锚点 | 标记 `source_mismatch`；要求重新确认，不直接删除 |
| 用户新消息否定/修改旧约束 | 旧 constraint/fact | `superseded` + `supersedes` 链；保留原文 |
| 新 validation failed | 被验证的 edit/root_cause/work completion | `contradictedBy`；work `reopened`；触发 revision replay |
| artifact 被修改/删除 | 旧 ArtifactRecord、验证 | 旧 artifact `tombstone` 或 `supersededByArtifactId`；验证 `stale` |
| work 被 reopen | 原 completed 状态 | `reopenedBy`；completion evidence 保留；禁止继续宣称完成 |
| 证据被预算驱逐/截断 | 依赖该证据且无其他 support 的 fact | `verificationStatus=unknown`、`complete=false`；禁止高置信陈述 |
| 超过 `expiresAtRevision` | 时效性强的环境事实 | 标记 `expired`；下次使用需重新验证 |
| checkpoint/restore 发现缺失 | family 完整性 | `completeness=false`；模型投影必须带“历史不完整”声明 |

### 12.2 tombstone 语义

**【建议】** 借鉴 DeepSeek goal clear 的 `{id, revision}` tombstone：

- 删除不是从数组消失，而是写入 `tombstone=true`、递增 revision；
- tombstone 仍占少量热预算，直到所有引用它的 replacement/checkpoint 都已过期；
- 恢复/重放时 tombstone 优先于旧 add/update，避免“已删除目标/工作项复活”；
- artifact 删除同理，防止旧摘要把已删文件当现有产物。

### 12.3 连续压缩中的证据链

**【建议】** 每次压缩生成一条不可变 `MemoryTransition`：

```ts
export class MemoryTransition {
  transitionId: string = '';
  fromMemoryRevision: number = 0;
  toMemoryRevision: number = 0;
  fromReplacementId: string = '';
  toReplacementId: string = '';
  shadowedEvidenceIds: string[] = [];
  omittedSeqs: number[] = [];
  retainedEvidenceIds: string[] = [];
  recoveredEvidenceIds: string[] = [];
  supersededFactIds: string[] = [];
  contradictionIds: string[] = [];
  rawSummaryArtifactId: string = '';
  validationReportId: string = '';
  createdAt: number = 0;
}
```

约束：

1. `fromReplacementId` 必须等于当前已提交 replacement；否则 CAS 失败。
2. `shadowedEvidenceIds` 与 `omittedSeqs` 必须覆盖本次离开模型窗口的所有原始项；不允许“摘要里提了一句”但无记录。
3. 每个被 shadow 的 active fact，必须有 support/lineage 指向仍可寻址 evidence；否则该 fact 不得保持 `verified`。
4. 新摘要只能引用当前 memory revision 与 evidence IDs；禁止引用“上一段摘要”作为事实来源。
5. 下一代 transition 必须以 `toReplacementId` 为 base；这样形成可审计链：`R0 → R1 → R2 …`，而不是 `summary(summary(summary))`。
6. 原始 summary 与 raw delta 永久留档；即使不进入模型上下文，也可用于审计、回归测试和重建。

---

## 13. 验证规则：从“格式正确”升级到“证据一致”

### 13.1 机械校验（每次 delta / checkpoint 必跑）

**【建议】**

1. **Provenance existence**：所有 `support/lineage/verifiedBy/completionEvidence` 的 `evidenceId` 必须存在于 archive；不存在则拒绝 op，或降级 fact 为 `inferred` 并标 `provenance_missing`。
2. **Quote substring**：`EvidenceRef.quote` 必须是非空且为对应 canonical evidence 文本的连续子串；同时校验 `quoteHash`。对应 cookbook `finding.quote not in documents[source]`。
3. **Source hash/version**：`contentHash/sourceVersion` 与当前源一致；不一致标 `stale`，不得标 `verified`。
4. **State–evidence separation**：`WorkingFact.statement` 不得作为 evidence；`evidence.kind` 不能是模型自述；`summary_excerpt` 只能作导航，不能作 verified support。
5. **Completeness**：任何 family 被裁剪/截断/恢复缺失，必须反映到 `WorkingMemoryCompleteness`；模型投影必须带显式 incomplete 标记。
6. **No silent truncation**：所有截断记录 `originalChars/keptChars/omittedChars/offset/limit`；没有这些字段的截断视为校验失败。
7. **Lifecycle**：work 状态转移合法；completion/verification 必须有相应证据类别；`completionAuthority` 不得为 `model_proposed` 时直接标完成（除非策略明确允许）。
8. **Contradiction**：新 validation failed 与 active verified fact 冲突时，必须产生 contradiction 记录并 reopen 相关 work；不得只改摘要措辞。
9. **Unknown preservation**：证据不足时必须能输出 `unknown`；禁止从“文档未提及”推断“未发生”。
10. **Budget honesty**：投影 chars/tokens 分项之和 + request overhead ≤ 预算账本；超限必须有明确 omitted/evicted 记录。

### 13.2 校验结果对象

```ts
export class MemoryValidationReport {
  reportId: string = '';
  memoryRevision: number = 0;
  acceptedOps: number = 0;
  rejectedOps: number = 0;
  warnings: string[] = [];
  errors: string[] = [];
  missingEvidenceIds: string[] = [];
  staleEvidenceIds: string[] = [];
  unboundNarrativeCount: number = 0;
  incompleteFamilies: string[] = [];
  contradictionCount: number = 0;
  projectionChars: number = 0;
  projectionTokens: number = 0;
  budgetOk: boolean = false;
  createdAt: number = 0;
}
```

**【建议】** report 与 `MemoryTransition` 一起持久化。没有 report 的 checkpoint 不得标记为已提交事实。

### 13.3 六节摘要的增强校验

**【建议】** 保留现有 `CompactionSummaryContract` 的全部格式校验，并增加语义对齐校验：

- `objective` ↔ `WorkingMemory.objective/constraints`；
- `progress` ↔ workItems 状态；
- `decisions` ↔ `kind=decision/root_cause` 且带 support；
- `evidence` ↔ validations/evidence refs，区分 observed/inferred/verified/unknown；
- `references` ↔ artifacts/references，路径必须可定位；
- `next_steps` ↔ open work/nextActions，不允许只写第一条。

无法对齐的句子保留在 `rawSummary`，但标记 `unbound_narrative`，且后续不得被当作已验证事实。

---

## 14. 防污染审计与纠错

### 14.1 原始摘要与原始 delta 必须留档

**【事实】** Guncat v2 已保留 `rawText/rawChars`（`ContextCompression.ts:34-43`），DeepSeek summary event 保留 `rawOutput`（`region.ts`）。

**【建议】** 扩展为 append-only `SummaryAuditStore`：

- 每次摘要/delta 的 raw、normalized、validation report、model/provider/protocol、prompt hash、input replacement id；
- raw 内容不进入热上下文，但可按 ID 审计与回放；
- 发现解析错误时，能从 raw 重新 reconcile，而不是让错误摘要继续污染后续状态。

### 14.2 superseded facts 与 contradiction

**【建议】**

- 事实修订不覆盖：旧 fact `status=superseded`，`supersedes/supersededBy` 双向可查。
- 矛盾不静默：新证据与旧 verified fact 冲突时写 `contradictedBy`，并触发 revision recovery；旧事实保留到矛盾解决。
- 模型投影默认只展示当前 active facts；审计视图可展示完整事实谱系。

### 14.3 verification status

**【建议】** `verificationStatus` 是宿主字段，模型只能提议。宿主依据 validation evidence 设置 `passed/failed/stale/unknown`。模型文本中的“已验证/应该没问题/测试通过”不得直接改该字段。

### 14.4 污染检测与纠错流程

**【建议】**

1. 每次恢复/压缩后跑一致性审计：随机抽样 active facts，检查 support 是否存在、quote 是否仍匹配、source hash 是否变化。
2. 发现 `verified` 但 support 缺失/过期 → 降级 `inferred` + `verificationStatus=unknown` + 记录审计事件。
3. 发现摘要有未绑定叙事 → 标记 `unbound_narrative`，不进入下一轮事实投影。
4. 发现 artifact 路径不存在/hash 变化 → `ArtifactRecord.tombstone/stale`，相关 work reopen。
5. 提供手动/自动“重建 working memory”：从最近完整快照 + 后续 replacement/evidence 重放；必要时从原始历史重新 reconcile。
6. 审计结果进入 `ContextEvents`，与压缩 metrics 一起展示；不能只有 debug 字符串。

---

## 15. Plan / Todo / Artifact 跨压缩持久化

### 15.1 Plan / Todo

**【建议】** 采用 DeepSeek 的“事件日志 + 投影”而非摘要段落：

- 工具层保留 `todo/write` whole-list snapshot；每次调用 append `PlanEvent`，投影 last-write-wins。
- 计划项必须有稳定 `workItemId`、acceptance criteria、状态、可选 parent；不要照搬“无 stable identity”的简化（DeepSeek todo 明确 entries 无稳定身份，但 Guncat 的证据链需要稳定 ID）。
- `turn/start` 清理热投影不等于删除历史；跨压缩恢复时从事件重放当前计划。
- 计划完成权威：模型只能提议，宿主根据 validation/human/goal-round 规则确认。
- 若模型长时间未更新且存在 unfinished work，注入 bounded reminder；提醒本身是独立上下文片段，不是用户可见回复。

### 15.2 Artifact

**【建议】** 把 Android `WorkArtifacts` 的派生逻辑升级为持久 `ArtifactRecord`：

- 从每次 mutating tool call 生成/更新 artifact，记录 `sourceCallId`、`contentHash`、`version`、`kind`；
- `select_artifacts` 写 `selectedByModel`，用户选择写 `selectedByUser`；显式选择优先于路径猜测；
- artifact 与 `WorkItem`、`ValidationRecord` 关联；验证通过后才能把相关 work 标完成；
- 文件删除/覆盖产生 tombstone/supersession，防止旧摘要复活；
- UI 仍可从投影渲染，但模型跨压缩看到的是 artifact 记录 + 验证状态 + locator，而不是“之前改了一些文件”的叙述。

### 15.3 与六节摘要的接口

**【建议】** 摘要的 `progress/evidence/references/next_steps` 从 plan/artifact/validation 投影生成，而不是反向从摘要解析计划。模型可以提议更新，但权威状态在宿主投影。

---

## 16. 验证方法与测试矩阵

**【建议】** 先设计测试再实现。除现有 `test-core` 局部断言外，至少增加以下模型/故障注入测试。

### 16.1 单元：schema 与 reconcile

- 合法/非法 delta：未知字段、未知 evidenceId、重复 ID、非法生命周期、stale revision、重复 opId 幂等。
- quote 不是连续子串、hash 不匹配、sourceVersion 变化 → 拒绝或降级。
- completion 无 edit/validation evidence → 拒绝完成；model_proposed 不能直接完成。
- tombstone 后旧 add/update 重放不复活。
- 超大单条记录：不保留“看似完整”的截断正文；`complete=false` 且 locator 可用。

### 16.2 属性/随机测试

- 任意顺序应用 delta 与重复投递，最终 `WorkingMemory` 只依赖 op 集合与顺序规则，不依赖网络重试次数。
- 任意 family 超预算：completeness 必为 false；constraints/open work/unknown validation 不被驱逐。
- 任意 evidence 截断：原文 locator 可恢复；投影中不存在无标记截断。

### 16.3 连续压缩仿真（核心）

- 构造 200+ 步、≥5 次压缩、含插话/取消/模型切换/协议切换/进程重启。
- 每代断言：目标/硬约束/决策/证据/产物/下一步可恢复；任一 active fact 的 support 可定位。
- 注入“早期文件检查 → 形成假设 → 完成工作 → 后期验证失败”剧本，断言 revision replay 能找回早期 evidence，且旧 root cause 被 superseded/reopened。
- 断言不存在 `summary of summary` 事实引用：所有 support 指向原始 evidence，而非摘要文本。
- 对照：仅六节摘要 vs 六节 + WorkingMemory/EvidenceArchive，比较事实可恢复率、错误完成率、证据定位成功率、token 成本。

### 16.4 崩溃与恢复

- 在 `reconcile` 前、快照写入前、replacement 提交前、摘要渲染后、投递水位推进前后分别注入崩溃。
- 恢复判定只能是“已提交事实 / 作废候选 / 未知”；重复恢复结果一致。
- 从 checkpoint 恢复时重新施加 family 预算，不绕过 live limits（对齐 Codex `restore()`）。

### 16.5 审计与可观测

- 每次压缩有 `MemoryTransition` + `MemoryValidationReport` + 分项预算。
- 能查询：哪些 facts 被 supersede、哪些 evidence 被省略、哪些 family incomplete、哪些 artifacts stale。
- 指标至少含：before/after tokens、summary tokens、retained/evicted/omitted counts、validation failures、recovery replay count、cache/cost、duration。

---

## 17. 反模式：明确不建议照搬

1. **只加强摘要提示词**：Codex prompt 只有四条，真正保真在宿主状态/投递/恢复。
2. **把 WorkingMemory 做成模型可随意改写的自由文本**：必须有 host reconcile、schema、revision、evidence validation。
3. **把证据摘要当证据**：`summary_excerpt` 不能作 verified support；quote 必须是 canonical 原文。
4. **静默截断**：任何 fixed char cap、head/tail cut、预算驱逐都要显式 complete/omitted/evicted。
5. **压缩时先破坏性 prune live history**：DeepSeek 用 shadow，Codex 用 replacement；Guncat 设计稿已列为不采纳。
6. **计划只存在工具调用里**：Codex 的弱点，Guncat 应用事件+投影保证跨压缩。
7. **只保留成功路径**：失败尝试、blocked reason、unknown 状态必须保留，否则后续会重复踩坑。
8. **把 artifact 当 UI 卡片**：必须持久化 hash/version/validation/tombstone。
9. **模型自评完成**：completion/verification authority 必须由宿主规则或人确认。
10. **照搬 SCH 全量算法到移动端**：先实现 support/lineage、ack visibility、revision replay 的最小闭环；orphan retrieval 可先做 path/term 的确定性简化。

---

## 18. 建议落地顺序（供后续设计，不是编码指令）

1. **先补证据身份**：为现有 user/tool/validation/artifact 记录分配稳定 `evidenceId`、contentHash、sourceVersion；这是所有上层状态的前提。
2. **再补宿主 WorkingMemory 快照**：先只支持 constraints/facts/workItems/validations/artifacts 五类，跑通 delta + full snapshot + transition。
3. **把六节摘要改为派生渲染**：保留 v2 校验与 raw 审计；新增语义对齐校验。
4. **接入 replacement/投递/CAS**：WorkingMemory revision 与 history version、sampledThrough、prefix fingerprint 同事务推进。
5. **加入 revision recovery**：先支持 support/lineage 直接重放 + completed-work provenance；orphan retrieval 后置。
6. **最后统一 plan/todo/artifact 投影**：替换 UI 派生与摘要复述，形成跨压缩一致的用户可见状态。

---

## 附录 A：关键事实速查

| 主题 | 事实 | 来源 |
|---|---|---|
| Codex host facts | 模型不可见、随 checkpoint 持久化、family 预算、incomplete 标记 | `history/src/retained_context.rs:1-55, 220-295` |
| Codex user 保留 | 20K token，newest-first；超预算文本投影并标 incomplete | `core/src/compact.rs:73, 768-874` |
| Codex pending | summary 插在未投递 mail 前，未投递不丢 | `core/src/compact_pending_input.rs:10-49` |
| DeepSeek shadow | 原始 seq 保留、事务事件、稳定面 CAS、必须更小 | `compaction-basic/src/region.ts:47-110, 676-780` |
| DeepSeek todo/goal | whole-list snapshot、summary-excluded 投影、goal revision/tombstone | `tool-todo/src/index.ts:142-178`、`goal/src/fold.ts:104-295` |
| SCH state/evidence | `f=(id,kind,scope,statement,support)`；ack 改可见性不删存储 | arXiv:2611.24357 §3、D.1-D.4 |
| SCH revision | completed-work provenance 在显式 revision 时可重放；证据可寻址不变量 | arXiv:2611.24357 §3.3、D.5 |
| Cookbook 证据 | 严格枚举 memory；source+连续 quote；unknown；checkpoint 测试 | `evidence_review.py:45-63, 116-164` |
| Guncat v2 | 六节严格格式，raw/指标已有，但语义引用未闭合 | `ContextCompression.ts:69-247, 269-432` |
| Guncat v1 | summary+boundary+fingerprint+retained 原话 | `ContextCheckpoint.ts:7-71` |

## 附录 B：未完成/边界

- 未在本地找到 Claude Code 的公开 compaction 实现目录；本文未对其作事实性断言。
- SCH 的 arXiv 页面为 2026-11 版本；本文引用其 HTML/本地副本，未独立复现实验。
- DeepSeek `packages/goal/tool-goal/src/authority.ts` 文件存在；其完成权威细节沿用前序取证结论，落地前仍应补读逐行实现。
- 本文 schema 是设计建议，需结合 ArkTS 严格类型、主存档体积、写入放大、现有 WorkLoopDriver 接线顺序再裁剪；尤其要回答 `design/00-target-architecture-v1.md` 第 13 节开放问题。

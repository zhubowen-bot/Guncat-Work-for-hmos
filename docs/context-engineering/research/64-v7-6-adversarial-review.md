# 64 — Lean v7.6（design/32 @`5d62fee`；含 v7.5/v7.6）独立红队复审：多模态/推理/合成前缀/spill、Host Context、分页、usage-on-response

时间：2026-12-31 UTC（Round 27）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `5d62fee`，正文 v7.6，503 行）；`design/33-validation-system-design.md`（195 行）；`research/62-codex-remote-worldstate-scope-evidence.md`（388 行）；`research/63-guncat-context-callchain-evidence.md`（97 行）。
依据：`research/61`（本人上一轮）、`60/59/58/57/56/55/54/53/52/51/50/49/48/47/43`、`research/29`、`design/21`；Codex HEAD `260a94b360` 抽查；Guncat 实查按 research/63（未独立重读 `entry/` 源码）。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.5/v7.6 的 §4.5–4.8 是**大段新设计**，不是对已验证 v7.3 的小补丁；本轮构造出多项新的技术性 P1，**P0 仍为 0，但技术性 P1 多条 + §11 门禁未过，仍阻塞开工**。最关键的六组是：
1. **新 item（attachment/host_context）没有 item_delivery，现有 visibleHistory/raw/fork 过滤按 item_delivery 写**，根无 checkpoint 时附件/宿主 item 可能被过滤或把 excluded parent 的附件留成孤儿；
2. **附件组未被 fork/cut 边界当作原子单元**：`after_item user_message` 丢附件；若把附件纳入又会让 `visibleTailIsUserMessage`/hasWork 判 NO_WORK；`cutIndex` 可把父 user 与附件切到 S_new 两边；`R_user` 还会因图片超过 `recentImageUserTurns` 整组丢掉旧用户原文（与“旧图只发 marker”矛盾）；`recentImageUserTurns` 还不在 profile 字段/hash/INV-S1；
3. **Host Context 生命周期不闭合**：`UpdateHostContext` 可在 open tool batch（turn attempt 已 finished）时插入 host item，把 host block 夹在 assistant calls 与 function_calls outputs 之间，破坏 T_tail/协议顺序；`project_instructions`/skills 同时被 `composeBaseContext` 与 §4.6 host_context 声称拥有；`AcceptInput(kind='system_context')` 与 §3.2/TURN_PLAN 的物化规则直接冲突；host 块在 Anthropic/Completions 的“原位置/host role/T_tail”无法按文本实现；`H_replay` 是模型可见内容却不进 visibleItemIds/request_digest/projectVisible 接口；
4. **推理绑定没有可执行定义**（binding 三 hash、currentBindingPrefixHash 的输入/规范化/生产时机未定义）；opaque 失效后仍声称 T_tail 工具调用可用，对 Anthropic official 扩展思考+tool_use 不成立；
5. **读分页算法与 visibleHistory 顺序冲突**：visible 按向量序 `[M,H,R_user(old seq),S,tail]` 但 next 只取 `history_sequence > lastSequence`，会跳过 R_user 或重复高 seq 项；timeline 按 item id 反向 keyset 无定义顺序；
6. **usage-on-response 与命令分支持续冲突**：CompleteAttempt 对迟到/旧 epoch/旧 generation“审计不写”违反 §4.8/INV-B1；部分流 usage 与“一行/attempt、不覆盖”会丢最终 usage；RecordCompactionResult 无完整响应校验（截断摘要可安装），无 prepared/非 armed 响应分支，失败分支未持久化 response_hash。另 `spill` 预算与 §8 usageBytes 包含范围冲突，§11.8(a) 所借“完整响应”结构校验未落地。

**P0：0。技术性 P1：18 条（P1-64-1..18）；门禁 P1：1 条（P1-64-19）。全部未关闭前仍阻塞开工。本文件不是通过证书。**

---

## 0. v7.3/61 遗留与文档状态

- v7.4 的 `gc_run_id` 文字同步基本完成（§1/§7/§8/§10 多处已含 gc_run_id）；**但 INV-G1 末句仍写“stateDigest 排除 file_state/external_path 故……”漏 `gc_run_id`**（第 482 行），P2 文字残留，见 §2。
- §11.6 第 493 行已写“v7.3 已 61 复核：0 P0；v7.4 仅 P2 同步；v7.5/v7.6 待红队复核”；本轮 64 后应更新为“v7.5/v7.6 已 64 复核：0 P0，N 个技术性 P1 + §11 门禁；待 v7.7/下一版”，并保留未开工。
- `design/33` 目标仍写 v7.5 待合并，映射表只覆盖旧 INV-P1..G1，未覆盖 v7.5 的 MM1/RC1/SP1、v7.6 的 HC1/RD1/usage-on-response；见 §2 P2。
- `research/62`/`research/63` 的证据被 v7.6 §11.8 大体正确吸收（remote opaque 可排除、文件级 rollout 排除但读分页要补、legacy 有条件排除、WorldState 仅全套延后/最小 host 纳入）；但下方技术 P1 表明“吸收”尚未闭合。

---

## 1. 技术性 P1（逐项反例）

### P1-64-1 新 item 无 `item_delivery`，但 visibleHistory/raw/fork 的分支过滤仍按 `item_delivery` 定义；根无 checkpoint 时可见性与 excluded 父附件均错误

**位置**：§1 表 6 第 28 行（只对 user_message 建行）；§4.5.1 第 256 行（attachment 不建 item_delivery、可见性跟 parent）；§4.6.1 第 301/303 行（host_context 不建 item_delivery）；§2.2 第 60–62 行；INV-P1 第 462 行。

- 第 28 行只对 `user_message` 建立 `item_delivery`；第 256 行明确 attachment 不建；host_context 也不建（第 301/303、INV-HC1）。
- 但 §2.2 的唯一公式：
  - 向量侧（第 60 行）：过滤 `item_delivery(T,item).state='excluded'`；
  - suffix 侧（第 61 行）：`item_delivery(T).state != 'excluded'`；
  - 无 checkpoint（第 62 行）：`pathRawItems(T)` 过滤 `install_artifact=false` 且 `item_delivery(T).state != 'excluded'`。
- **反例 A（根无 checkpoint 的附件/宿主项）**：用户输入 U（seq1）+ image A（seq2），根 thread 尚无 checkpoint；A 无 item_delivery 行。若按 SQL 三值逻辑 `NULL != 'excluded'` → NULL/不满足，`visibleHistory` 第 62 行会**过滤掉 A**（以及 host_context item），模型从一开始就看不到图片/宿主上下文；若实现把“无行”默认非 excluded，则后缀侧（`!=`）与向量侧（`='excluded'`）语义不同，FAQ 没有唯一结果。
- **反例 B（父 excluded）**：U 被 ExcludeInput 置 excluded；A 无 delivery 行。按“无行即非 excluded”A 仍留在 vector/suffix，`visibleHistory` 得到孤儿 attachment；§4.5.1 却说“parent excluded→attachment 投影跳过”，`visibleHistory`/`covered_visible_item_ids`/fork/cut 仍含它；`projectVisible` 跳过但 `request_digest` 的 visibleItemIds 含 A，WYSIWYG/覆盖不一致。若实现按“无行即排除”，则 parent 正常时 A 又不可见（反例 A）。
- **包含 host_context**：UpdateHostContext 追加的 host item 也无 delivery；根无 checkpoint 时按第 62 行会被同样的 NULL 过滤；与 §4.6.2 “可见 host block”冲突。
- **必改**：定义 `effective_delivery(T,item)`：attachment = 父 user_message 的 delivery（无父/父不在 = excluded）；host_context = 永远非 excluded；或为 attachment 建同步 delivery 行（并随 parent 状态更新）。§2.2/INV-P1/raw_prefix_items/raw_tail/`fork`/`R_user` 全部改用 effective_delivery；不要依赖 SQL `NULL != 'excluded'`。补根无 checkpoint、vector、suffix、excluded parent、host 五类测试。

### P1-64-2 附件组不是 cut/fork 原子单元：`after_item user_message` 丢附件；补回后 hasWork/visibleTail 又判 NO_WORK；cutIndex 可把父文本与附件切到 S_new 两侧

**位置**：§2.3 第 68–72 行（fork boundary/prefix）；§3.4 第 171–175 行（cutIndex）；第 181 行（R_user group）；第 188–189 行（vector 顺序）；第 258/261 行；§3.2 第 132 行 `visibleTailIsUserMessage`/`hasWork`；INV-C2 第 469 行。

- **反例 A（after_item user_message 丢图）**：E = `[U(seq1), A(seq2), assistant_final(seq3)]`，A 为 U 的 image attachment。`ForkThread(after_item U)` 的 prefix = E 中 U 及之前 = `[U]`（第 71 行“after 目标本身及之前”）；A 紧接 U 之后，不在 prefix。T2 向量 `[M_T2, U]`；A 既不复制也不在 raw_tail。模型在新分支重生成时收到“分析这张图”却无图；用户原附件数据/语义丢失。
- **反例 B（若按常理把 A 纳入 after_item U）**：T2 E 尾为 A（kind='attachment'，不是 user_message）；`visibleTailIsUserMessage(E)` 要求最后一个 item 是 `kind='user_message'`（第 132 行）→ false；父 U 的 delivery 复制为 sampled（已成功 turn）→ E 中无 pending user、pendingAccepted=0、无工具尾 → **hasWork=false → BeginRun/Prepare NO_WORK，重生成不可执行**。因此按现行规则，带附件的 `after_item user_message` 重生成**无论是否复制附件都坏**。
- **反例 C（压缩 cut 切裂）**：E = `[U(seq10, sampled), A(seq11), assistant_final(seq12), ...]`；`cutIndex` 合法范围为 1..earliestProtected（无 tool/pending 时），**没有“不得切在 user 与其附件之间”的规则**；取 cutIndex=11（prefix=[..U]，raw_tail 从 A 开始）是合法。R_user 只看到 prefix 中的 U（A 不在 prefix，第 181 行“若在 prefix 中有 attachment”不成立），U 进 R_user；A 留在 raw_tail；向量顺序为 `[M,H,R_user U,S_new,A,...]`：父 U 与附件 A 被 S_new 隔开，projectVisible 无法“同一 parent 文本+附件保持同一 user turn”；A 还不在 prefix 里，其 `recentImageUserTurns` 计数/图片 mark 均错位。
- **必改**：把 `user_turn = parent user_message + 其全部 attachment（ordinal）` 作为原子单元：Fork `after_item user_message` prefix 包含整组；`before_item user` 不含旧组；cutIndex 禁止落在组内；R_user 选中父时把组内附件一并保留（即使附件刚越过 cut 也应以组为单位处理）；`raw_tail`/`raw_tail'`、`dropped_item_ids` 按组；`visibleTailIsUserMessage` 忽略末尾属于最后 user 的 attachment group（或改为 `trailingUserTurn`）。补 after_item U+图、cut 在 U/A 间、组被预算整组丢弃、hasWork 重生成测试。

### P1-64-3 `R_user` 规则“组超出 recentImageUserTurns 就整组丢”与“旧图只发 marker、保留用户文本”直接矛盾

**位置**：§4.5.1 第 258 行 vs 第 261 行；§3.4 第 181 行。

- 第 258 行：只当父 user 属于最近 N 条 user turn 时发图；更早的图片只投影为文本 marker，**用户文本与元数据保留**。
- 第 261 行：“若某组**超出 recentImageUserTurns** 或在 projectedTokens 预检中放不下，按 §3.4 **从最老用户组开始丢该组（用户消息+附件一起丢并记 dropped/incomplete）**。”
- **反例**：prefix 有 4 个 user turn U1..U4，每组各 1 张图，`recentImageUserTurns=3`，R_user 预算充足。按第 258 行，U1 应保留原文、U1 图片发 marker；按第 261 行，U1 组“超出 recentImageUserTurns”必须整组丢弃（含用户原文）——两个规则对同一状态产生不同向量/dropped 集；后者还会**为了省图片 token 丢掉用户文本**，违反“用户原话永不截断/旧图 marker 可保留”的目标。若“超出”指“图片被 marker 不是组丢弃”，则文本自相矛盾，必须改写。
- **次级问题**：“最近 N 条 user turn”以“当前投影顺序”E 还是安装后向量（含 raw_tail、S_new、被 R_user 丢组后的新顺序）计算未定义；R_user 选择本身改变最近 N 集合（循环依赖）。例：E 有 U1..U4，cut 后 raw_tail 含 U4，R_user 候选 U1..U3；若 recent N 按 E，U1 是第 4 近→marker；若按最终向量且 U1 被丢，U2 变成第 3 近→发图，选组与投影互相依赖。
- **必改**：删除“组超出 recentImageUserTurns 即丢组”；旧图仅按 `projectVisible` 发 marker，R_user 预算按投影后 token（marker 文本或含图 token）计算，仅预算放不下时丢最老组；“最近 N 条 user turn”明确定义为**安装后最终向量**的投影顺序并一次算出，或与选组同轮迭代到固定点；补 4 组图、raw_tail 新 user、marker 预算测试。

### P1-64-4 `profile.recentImageUserTurns` 是 profile 字段却不在 profile 精确字段/profile_hash/INV-S1，改值不会 STALE/Arm 失配

**位置**：§4.5.1 第 258 行（“profile.recentImageUserTurns（默认 3，profile 字段）”）；§3.2 第 116 行 profile 精确字段、第 117 行 digest 公式；§10 INV-S1 第 475 行；§4.5.3 第 275 行。

- 第 116 行“profile 精确字段”列了 supportsImages/imageTokenEstimate/reasoningReplayPolicy/base/synthetic hashes，**没有 recentImageUserTurns**；第 117 行 `profile_hash=sha256(canonicalJson(profile))`，如果 profile 真是“精确字段”则该值不在 hash；INV-S1 的切换字段清单也没有。
- **反例**：Prepare(turn) 时 `recentImageUserTurns=3`，向量包含 3 张图；在 Arm 前 UI/config 改为 1（或 0）且其他 profile 字段不变。profile_hash 不变、visibleItemIds 不变、request_digest 不变 → Arm 不 STALE；实际投影变为 1 张图+2 marker，`windowEstimate`/`imageTokenEstimateUsed`/request bytes 与 Prepare plan 不一致；若反向改为 3，则 Prepare 的估算不足可能导致 Arm 后超 hardWindow/预算。`projection_report`/request_digest 无法检测。
- 同一问题也适用于已有 `toolOutputInlineBudgetTokens`（§6 称 profile 可配置，但第 116 行精确字段列表未含）：改截断预算不改变 profile_hash/digest，却改变投影文本/token。
- **必改**：把 `recentImageUserTurns`（以及 toolOutputInlineBudgetTokens/任何影响投影的配置）加入 profile 精确字段、profile_hash、INV-S1 与 Arm 重算；若要“switch forbidden while armed”，与 profile 切换规则一致；补 Prepare→改值→Arm 应 STALE、windowEstimate/projection_report 一致测试。

### P1-64-5 工具图片（view_image/`source:'tool_image'`）无法表示：attachment 只允许 AcceptInput 与 parent user_message 创建

**位置**：§4.5.1 第 255 行（meta source 包含 `tool_image`）、第 256 行（只能 AcceptInput、parentItemId、随父 user）；INV-MM1 第 476 行（“attachment item 只能由 AcceptInput 与 parent user_message 同事务创建”）；§6 RecordToolResult 第 267 行（只写 visible/full text payload）；research/63 第 97/82 行（当前 `view_image` 会返回图片附件）。

- Guncat 现有 `view_image`/工具结果可带图片；research/63 §6.1 明确这是长程图片任务（pdf_to_images→view_image）的链路。v7.5 的 `attachment` 虽然 meta 列了 `source:'tool_image'`，但第 256 行/INV-MM1 规定只能由 AcceptInput 与 parent user_message 同事务创建；`parentItemId` 必填且应为 user id；`RecordToolResult` 只有文本 payload、无附件创建/无 parent user。
- **反例**：模型调用 `view_image` 返回 image；`RecordToolResult` 只能写文本 `function_call_output`（或若塞入一个 attachment，则没有 parent user_message、meta 不合规；若挂在 assistant/tool 输出下，visibleHistory/`item_delivery`/投影无规则）。结果：模型要么看不到工具图片，要么只能看到文本 marker；`source:'tool_image'` 是不可达分支；§4.5.1 的“所有图片统一附件”未覆盖工具结果。
- **必改**：二选一并写清——(A) 允许 `attachment` 以 `parentItemId=function_call_output`/tool batch call 为父，定义工具结果图片的多模态 part、可见性跟随 tool output、batch sealing、投影预算/摘要 manifest、三协议形状；或 (B) v1 明确取消 `view_image`/工具图片能力，更新 §11.8/§11.10、UI/工具面与 scope；不能保留 `tool_image` 枚举却无创建/投影路径。

### P1-64-6 旧图 marker 声称“可被模型用 read_file/ payload id 找回”，但模型没有按 payloadId 读取的模型工具；上传图无 workspaceRelPath 时不可找回

**位置**：§4.5.1 第 258 行 marker 文本；§4.7 第 333 行 `ReadPayload(payload_id...)` 是读模型 API；§4.5.4/§5 tools；research/63（模型工具 read_file 仅工作区）。

- 第 258 行：更早图片只发 `[image omitted: attachment <id> (原图保留在会话/工作区路径 <workspaceRelPath或payloadId>...)]`，并称“可被模型用 read_file 找回；workspace 文件不存在时 marker 仍可经 payload id 查询”。
- **反例**：用户 upload 一张图片（`workspaceRelPath` 可选/通常无），超过最近 N 条后投影为 marker，只有 `payloadId`；Agent 的模型工具是 `read_file`（工作区路径）等，没有以 payloadId 读会话 external payload 的模型工具；`ReadPayload`（§4.7）是读 API（UI/审计/调用方），未定义为模型 tool，也不在 profile/tool schema。模型 `read_file("<payloadId>")` 找不到该路径；原图对模型永久不可读，直到用户再上传/主机外恢复。
- 对 `supportsImages=false`/file 不支持 part 的 marker 同样：只有 marker 无模型可读路径。
- **必改**：要么新增模型工具 `read_attachment/read_image(payloadId/attachmentId)` 并纳入 toolRegistryHash/profile/windowEstimate/安全边界（这是新工具能力，需用户/产品许可）；要么把每张输入图持久化到受控 workspace 路径并写入 marker、保证模型 read_file 可用；或诚实地把 marker 改为“原图已从本请求省略；如需请重新上传/由宿主提供”，消去“可找回”承诺。补 upload 无路径、workspace 文件删除、supportsImages=false 的模型端测试。

### P1-64-7 `UpdateHostContext` 允许在 open tool batch（turn attempt 已 finished）期间运行，会把 host_context item 插入 assistant calls 与 outputs 之间，破坏 T_tail/工具协议顺序

**位置**：§4.6.1 第 304 行“无 turn/compaction in-flight 安全边界”；§3.5 第 229 行 UpdateHostContext 前置（只禁 turn state prepared/armed/delivery_unknown/cancelled_unknown、compaction prepared/armed，**未禁 open tool batch / calls pending/executing/unknown**）；§3.4 第 168 行 T_tail；§6 第 267 行 RecordToolResult 封口；INV-C2 第 469 行。

- **反例**：BeginRun → Prepare(turn) → Arm → provider 返回 toolCalls → `CompleteAttempt` 成功：turn attempt state='finished'，assistant_message（calls）已写入，tool_batches open、tool_calls pending，active_run 仍存在、尚未 `StartToolCalls`/`BeginToolExecution`。此时 host 调用 `UpdateHostContext({runtime_snapshot:...})`：pre 中无 prepared/armed turn、无 prepared/armed compaction，条件全过；它追加 host_context item（seq=next）并更新 head。之后 StartToolCalls/RecordToolResult 按 ordinal 追加 function_call_output items：E 顺序变成 `[assistant calls, host_context, function_call_output1, ...]`。
- 这直接违反 T_tail 第 168 行“最后一个含 calls 的 assistant 响应块（含 reasoning/assistant/function_call 到该批全部 outputs）”；“中间若含其他项则取连续块”会使 T_tail 在 host 处截断（丢 outputs）或使 calls/outputs 不连续；第 172 行“不切开 assistant calls 与其 outputs 对”的前提被破坏；三个协议中 tool_use/function_call 后紧跟 tool_result/function_call_output 的配对也可能被 host block 隔断（Anthropic 的 tool_result 必须在对应 tool_use 之后的下一条 user/tool result block 中；插入 host/system 中间会 400 或改变配对）。压缩时 raw_tail' 去 host 虽可恢复连续，但运行中/未压缩请求已破坏；且 UpdateHostContext 修改 head 后工具执行/封口仍继续，thread_state/工具批次契约未定义。
- 同理会话中 `UpdateHostContext` 在 calls executing 时也可执行（只查 attempt，不查 tool batch），host item 可插入 calls 与 outputs 间。
- **必改**：UpdateHostContext 前置增加“无 open tool_batch、无 tool_calls pending/executing/unknown”，即 host 变更只能在完整 tool round 封口后安全边界（或 host 更新进入 pending buffer，待 batch sealed 后单事务追加）；若要允许运行中 host 变更，必须定义 host item 放置策略且不得插入 T_tail（但 T_tail 后又有 pending user 等，仍应简单禁止）。补 calls→host→outputs 交错、三协议 golden、T_tail/cut、head CAS 测试。

### P1-64-8 Host Context 在 Driver/Protocol 的“原位置渲染/不得伪装用户”与三协议角色能力冲突；Anthropic/Completions 没有 host role，`host role text block` 不是合法协议角色

**位置**：§4.6.2 第 308 行（Responses developer/system；Anthropic/Completions “放入 system/developer 前缀片段或带明确 label 的 host 角色文本块”）；§4.6.1 第 301 行（host item 在原 transcript 位置追加）；§4.6.2 第 309 行（历史旧块全部按原位置保留）；§4.5.3 第 275 行（合成前缀）；§11.15 第 503 行（归类待验证）。

- Responses 有 developer/system 文本 block；**Anthropic Messages API 只有 user/assistant 消息和顶层 system（string/文本块数组），没有 host 角色，也不允许在消息序列中间插入 system/developer 块**；Completions 的 system/developer 虽可在 messages 中，但“host 角色”并非标准角色。**把 host_context 放到顶层 system 前缀**会使所有旧 host 块都位于对话最前，**不是“按其原 transcript 位置”**（若同一 channel 多次更新，旧块与新块顺序/插入位置与原文位置不同）；若为了按序塞进 messages 就只能是 user/assistant 文本，**违反“不得伪装成用户指令”**或变成 assistant 说话。
- **反例**：Anthropic 主模型；E=[U1, assistant A1, host H1(channel runtime_snapshot seq1), U2, assistant A2, host H2(seq2)]。H1/H2 必须“原位置渲染、带 channel/seq、不得伪装用户指令”。Anthropic 顶层 system 可在 system text blocks 中放 H1/H2（但不在原位置，且后续 H2 更新后重排/缓存前缀可能全变）；若放 messages 中则无合法 role；若转成 user text 则违反“不得伪装用户指令”。`projectVisible` 纯函数/协议适配器没有唯一输出，三种选择对 `windowEstimate`/cache prefix/`T_tail`/request bytes 不同；`host context` 与 `T_tail` 顺序也不一致。
- **必改**：定义三协议各自的**精确 host block 形状**：例如 Anthropic 把 host blocks 作为顶层 system 数组的固定有序文本块（明确这不保持中间位置、仅按 channel/seq 顺序；old blocks 保留在 system 前缀），Completions 用 system/developer 消息（若 mid 允许则限定位置），Responses 用 developer；若无法在中间插入，则 host 变更只能在安全边界且规定在首部或尾部；`projection_report` 记录最终 wire shape；补三协议 golden/缓存前缀/T_tail/旧块保留测试。当前“按适配器支持”+“host 角色文本块”不是可执行规范。

### P1-64-9 合成前缀与 Host Context 双重重叠：`composeBaseContext.syntheticHostContext` 声称包含 `ProjectInstructions`/技能注入，而 §4.6 又把 project_instructions/skills_manifest 归 host_context；同一内容两份或归属无定论

**位置**：§4.5.3 第 275 行（`composeBaseContext` → `syntheticHostContext`（GuncatUiPrompt/ProjectInstructions/技能注入等））；§4.5.3 第 276 行（这些内容永不写 transcript、hash 入 profile）；§4.6.1 第 302 行（project_instructions/skills_manifest channels）；§4.6.4 第 323–325 行（stateful 项目指令/技能索引走 host_context；UI/业务迁移到 UpdateHostContext）；§11.15 第 503 行（归类待 red-team/验证）。

- **反例**：项目 `AGENTS.md` 变更。按 §4.5.3，`composeBaseContext(profileSnapshot)` 的 `syntheticHostContext` 改变 → `syntheticPrefixHash`/`profile_hash` 改变；同时 host 按 §4.6.4 调 `UpdateHostContext(channel='project_instructions', text=新的AGENTS)`，追加 host snapshot/item；模型请求同时包含 **system 中的 ProjectInstructions（synthetic）** 与 **transcript 中的 host project_instructions blocks**（两份可能不同步）；两处 token 双计；若 host 更新先于/后于 synthetic 快照，`profile_hash`/visibleItemIds 哪个是最新不一致。反之若将 ProjectInstructions 从 synthetic 移除，则 §4.5.3 文本/`composeBaseContext` 定义错误；若从 host 移除，则 §4.6/§11.8/§11.12 全部错。
- `skillsSnapshot`/技能注入（synthetic）与 `skills_manifest`/技能索引（host）同样重叠；`GuncatUiPrompt` 与 `app_system_context` 边界；`mode/workspace` 在 compose 与 host 文件树/环境说明也交叉。
- **必改**：给出一张唯一归属表：for each 注入项（base instructions、Guncat UI prompt、ProjectInstructions、skills definitions、skills manifest、environment notes、app system context、mode/tier/webSearch）→唯一 owner（synthetic profile hash vs host_context snapshot vs tool schema/profile），明确是否进 transcript/是否进 profile_hash/更新命令/压缩/fork 行为；§4.5.3 的 synthetic 列表删除 host 项或 §4.6 删除重复项；`INV-SP1`/`INV-HC1`/§11.15 同步；补 AGENTS/skills 变更双写/单写测试。

### P1-64-10 `AcceptInput(kind='system_context')` 的 host_context 物化与 §3.2/TURN_PLAN/§3.5 的“item + item_delivery + 全量物化”规则直接冲突；仅有 system_context 时 hasWork/空 turn 未定义

**位置**：§4.6.1 第 303 行（不再物化普通 user_message/pinned；走 host snapshot；不建 item_delivery；`materialized_item_id` 指向 host item **或合并**到 app_system_context；channel `app_system_context:<inputId>`？；input.state=materialized）；§3.2 第 130 行 hasWork、第 134 行 TURN_PLAN “物化全部 pending accepted 输入（item + item_delivery pending + input materialized）”；§3.5 第 209 行 AcceptInput 一般规则；§3.2 第 111 行（TURN_PLAN）；§1 表 7。

- **反例 A（物化规则矛盾）**：`AcceptInput({kind:'system_context', payload:'...'})` accepted。下一次 Prepare 走 TURN_PLAN 第 134 行：按 §3.2/§3.5，它必须创建 item + `item_delivery` pending + input materialized；但 §4.6.1 说 system_context **不物化为 user_message、不建 item_delivery**，只写 host snapshot + host_context item。同一 Prepare 不可能同时满足两套规则；若按 §3.2 实现则 system_context 变成普通 user 消息（违反 §4.6.1/INV-HC1），若按 §4.6.1 实现则 §3.2/§3.5/INV-I1 的“全量物化 + item_delivery”公式被破坏。
- **反例 B（空 turn / 无工作）**：无 active_run，先 `AcceptInput(system_context)`；`pendingAcceptedInputs>0` → `hasWork=true`（第 132 行）→ `BeginRun` 可成功；Prepare 在物化前/后判定 hasWork 的时点未定。若物化后判定：E 只有 host_context item（不是 user_message），无 pending user，无工具尾 → hasWork=false → NO_WORK；但 input 已被 materialization 写为 materialized、host snapshot/item 已追加，留下“已物化但没有 turn”的状态；若物化前判定：TURN_PLAN 被创建，模型收到只有 host block、没有用户消息/问题的请求（可能生成无意义回答）。此外 `covered_input_ids` 含 system_context input，`CompleteAttempt` 只把 `covered_input_ids` 中 parent user 的 item 置 sampled（system_context 无 delivery）；`sampled_through_sequence` 更新语义不明。
- **反例 C（channel 未定义）**：“channel=`app_system_context`”与“每个 input 一个 `app_system_context:<inputId>`（按 acceptance order 渲染）；**或**合并到 app_system_context 快照？”含两个问号/或；H_new 聚合“每 channel 固定序”只有固定 5 个，动态 `<inputId>` 的排序、快照 seq（每动态 channel 从 1 起？）、H_T2/复制/更新、RemoveInput 都未定义。
- **必改**：在 §3.2/§3.5/§4.6.1/INV-I1 同时定义 system_context 的**唯一**物化算法（建议：不建 item_delivery/user_message；单独 host snapshot + host item；不算 pending user work，不单独触发 TURN_PLAN，等下一次 user turn/UpdateHostContext 安全边界物化）；明确 `channel` 是固定 `app_system_context`（合并最新/按seq）还是 `app_system_context:<inputId>`（独立），排序/替换/删除/H_new/H_T2/GC；补仅 system_context、与 user 并发、compaction 安装期间接受、hasWork/sampled 测试。

### P1-64-11 推理 binding 哈希没有可执行定义：三 hash 的输入/规范化/生产时机/比较关系未定义，无法确定 opaque 何时可回传

**位置**：§4.5.2 第 265–269 行；INV-RC1 第 477 行；§3.2 第 117 行 digest；§4.5.3 第 275 行。

- 第 265 行 meta.binding=`{profileHash, baseContextHash, prefixProjectionHash}`；第 267 行 `currentBindingPrefixHash = 当前 profile 的 base/synthetic/system/tools 前缀 + 该项之前所有投影项的规范化摘要`；第 268 行条件为“`meta.binding` 存在且 **`profileHash` 与 `currentBindingPrefixHash` 均匹配**”；**只比较 profileHash + currentBindingPrefixHash，未使用 `baseContextHash`/`prefixProjectionHash`**；三者字段名与比较变量不对应。
- 没有定义：(a) `profileHash` 是 `profile_hash` 还是 `composeBaseContext` 的 base/synthetic hash？(b) `baseContextHash`、`prefixProjectionHash` 各自 canonicalJson 输入/顺序/是否含 images/附件 marker/host blocks/opaque/`provider_call_id` 映射/tool schema；(c) “规范化摘要”是 semantic 文本、wire bytes 还是 JSON hash？(d) 谁在何时计算并写入 `meta.binding`：Producer 在 `CompleteAttempt` 写 reasoning item 时，必须保存**该次 armed 请求实际前缀**的 hash；但 CompleteAttempt 没有 armInfo/prefix hash 字段，当前 `request_digest`/`projection_fingerprint` 也不含 binding 三 hash；(e) 请求构造替换 `provider_call_id` 每协议可能改变前缀，hash 用哪套；(f) `profileHash`/`prefixProjectionHash` 变化与 `profile_hash`/`visibleItemIds` 的关系。
- **反例**：同一 visibleItemIds + profile_hash，但 `recentImageUserTurns` 从 3 变 1（未进 profile，见 P1-64-4）或 host block 投影 adapter 不同 → currentBindingPrefixHash 实际 wire 前缀不同，但 profileHash/current hash 按未定义算法可能相同；opaque 被回传导致 400。反之 live tool loop 的 prefix 在加入 reasoning 项前后是“该项之前所有投影项”，CompleteAttempt 若用响应后的 committed 视图计算（包含刚写入的 reasoning item/assistant message）会与下一请求的“该项之前”不同，opaque 永远不匹配。
- **必改**：给出 canonicalJson 公式与字段清单（base instructions、syntheticHostContext、system prompt、tool schemas、provider_call_id mapping、该项前全部 projected block 的 wire 规范化/文本+image/host 标记；host/attachments 的 hash 或 id+content_hash）；定义唯一生产者（Arm 时记录 attempt prefix hash/emission hash；CompleteAttempt 从 attempt/Arm 写入 reasoning meta.binding，不得用响应后新视图）；比较哪几个字段；将 binding 纳入 `request_digest`/`projection_fingerprint` 或至少审计；三协议 golden/切模型/压缩 T_tail 测试。

### P1-64-12 opaque 失效后“T_tail 的 assistant calls/outputs 仍精确保留、工具调用可用”对 Anthropic 官方 extended thinking + tool_use 不成立；丢弃签名/思考块再回传 tool_use 可能 400

**位置**：§4.5.2 第 268–270 行（Anthropic 有签名 thinking block/官方对无签名历史 thinking 拒绝；T_tail 内 opaque 失效则丢弃 opaque，但 assistant calls/outputs 仍精确保留、工具调用可用）；INV-RC1 第 477 行；§4.5.2 第 271 行（切模型/压缩后 T_tail 测试）。

- **反例**：Anthropic 主模型 + extended thinking；assistant 响应含 `thinking{signature}` + `tool_use`；某次 fork/compression/new attempt（或切 profile）使 binding 失效。按第 270 行，`projectVisible` 只丢弃 opaque（thinking block/signature），保留 assistant message 的 `tool_use` 与 T_tail 的 outputs，下一请求仍带该 assistant tool_use 后续工具结果。Anthropic 官方对 extended thinking 的 tool use 要求历史 assistant 的 thinking block（含 signature）原样回传；丢弃/无签名 thinking 后继续 tool_use 会被拒（设计第 269 行已承认官方对无签名 thinking 拒绝）。**“calls/outputs 精确保留”≠“工具调用可用”**：在本场景下要么 400，要么被迫不得继续该 T_tail。
- 同理，Responses encrypted reasoning 失效后只保留 function_call 也许可用，但 encrypted reasoning item 与 tool call 的绑定/删除规则未写；DeepSeek reasoning_content 回传规则也未按 provider 精确；设计以“协议适配器决定”带过。
- **必改**：逐协议给出 opaque 失效时 T_tail 的可回放矩阵：Anthropic official 若签名不可用 → 不得静默丢弃后继续 tool_use；必须返回 `BLOCKED`/要求新 turn/取消工具/重建 prefix（或明确重发为新 assistant 响应需用户确认），或对该 provider 禁止压缩/切换跨过带签名的工具尾；Responses/DeepSeek 分别列出保留/删除的 item 与可继续条件；补真实 API/协议 golden + 切模型/压缩 T_tail 负向测试。当前“工具调用可用”是 overclaim。

### P1-64-13 可见分页按 `history_sequence > lastSequence` 无法跟随 visibleHistory 的向量顺序；timeline 的“item id 反向 keyset”也无定义顺序

**位置**：§4.7 第 333–334 行；§2.2 第 60–63 行（投影顺序永远为数组顺序，绝不按 history_sequence 重排 replacement 内项）；INV-RD1 第 480 行。

- §2.2 明确 visible = `[M_new, H_new, R_user(old), S_new, raw_tail]` 的**向量顺序**，且第 63 行禁止按 history_sequence 重排；但 §4.7 `ReadItemsPage(view='visible')` 的 `next` **只取 `history_sequence > lastSequence`**，cursor 只存 `lastItemId,lastSequence`。
- **反例**：压缩后向量 `[M(seq110), H(seq111), R_user U1(seq5), R_user U2(seq20), S(seq112), raw_tail U3(seq113)]`。
  - limit=2：第一页返回 M(110), H(111)，`lastSequence=111`；下一页 `history_sequence > 111` 返回 S(112), U3(113)，**U1(5), U2(20) 永久跳过**。
  - limit=4：第一页返回 M,H,U1(5),U2(20)，lastSequence=20；下一页 `>20` 在 visible 向量中命中 H(111), S(112), U3(113)，**H 重复返回**（若按 id 去重则仍漏/错位）。
  - `before_sequence`/`after_sequence` 同样无法按向量位置翻页。
- `ReadTimelinePage` 按 `before_item_id` 的“item id 反向 keyset”：item id 是 `it_<sha256>`（随机内容/LSN 派生），**不是按时间/历史顺序单调**；没有定义 `before_item_id` 的位置键（history_sequence? owner path? vector index?），无法知道“before”。`items_revision` 的 state_version/head/checkpoint 是全局；archived T1 的读取仍会因 active T2 的 state_version 变化而 `STALE_CURSOR`（若传 expected_state_version），不满足“T1 冻结仍可分页”。
- **必改**：visible 分页 cursor 用**(stateVersion, vectorIndex / segment+position, lastItemId)** 或不透明快照位置（replacement 数组 index、suffix 位置、raw_tail index），不得按 seq；raw 用 path edge/seq keyset；timeline 定义 items 顺序键（history/vector/edge position）与 before 键；`ReadItemsPage` 的 stateVersion 可按 thread 维度（archived 冻结不随其他 thread 变）或明确 expected 语义；补压缩向量/多 R_user/raw_tail/fork/archived 分页测试。

### P1-64-14 `H_replay` 是模型可见块却不进 visibleHistory/visibleItemIds/request_digest/projection_fingerprint，`projectVisible(E,profile)` 入参只有 E；且“置向量前”与“追加”自相矛盾

**位置**：§4.6.3 第 316 行；§2.2 第 58–62 行 visibleHistory；§3.2 第 117 行 digest；§4.5.2 第 266 行 `projectVisible(E,profile,projectionContext)`；INV-P1/INV-RD1/HC1。

- 第 316 行规定 raw 回放（T2 fork 快照复制后 latest checkpoint 损坏/缺失，或仅存于 H_new 的最新 snapshot）要“渲染每 channel 最新快照为临时 H_replay 块（只读视图不建 item，置于向量前）”，后句又写“raw 回放视图 = pathRawItems … **追加**只读 H_replay 块”。**前 vs 后**两种顺序；`H_replay` 没有 item_id，不进 `visibleHistory(T)`（公式只返回 items），不计入 `visibleItemIds`、`covered_visible_item_ids_json`、`projection_fingerprint`、`request_digest`（第 117 行）；`projectVisible(E,profile)` 的 E 里也没有它。于是：
  - `projectVisible` 要从何处取得 H_replay 内容/如何排序/如何估算/如何写 `hostContextIncluded`/`projection_report` 均未定义；若通过额外参数 snapshotContext，则 `request_digest`/`projection_fingerprint` 不包含该参数的内容 hash（T2 snapshots 内容），两个可见投影可能共享同一 digest（至少 digest 不是完整投影的函数），Arm 重算也无法发现 H_replay 变化。
  - 反例：T2 fork 复制 snapshots 后 checkpoint 损坏 → raw 回放 pathRawItems(T2)（fork 过滤旧 host raw、install H_T2 被过滤）无 host items；H_replay 由 T2 snapshots 生成。`visibleHistory(T2)` 不含 H_replay；`projection_fingerprint(T2)` 只用 prefix raw ids + memory + profile_hash；若同一 T2 的 latest snapshot 内容/seq 不同（例如测试/恢复/未来 host 写 snapshot 无 raw item 的路径）或不同快照来源的 raw 重建，digest 相同；WYSIWYG/审计无法证明模型实际收到的 host block。
  - `ReadItemsPage(visible)` 也不返回 H_replay；UI/审计无法看到 raw 回放中的模型可见 host block（与“可重建 UI/审计链”矛盾）。
- **必改**：将 H_replay 定义为**确定性虚拟 item**（virtual item id = hash(threadId,channel,seq,content_hash)、kind=host_context/source=install? 只读）并入 `visibleHistory` 的 raw 回放列表/顺序（置于 pathRawItems 前或后统一）；或把 snapshot content hashes 显式纳入 `projection_fingerprint`/`request_digest` 并让 `projectVisible` 接受 snapshot context；明确 H_replay 顺序（前/后）、label、预算、`hostContextIncluded`、`ReadItemsPage` 呈现、`covered_visible`/`request_digest`/备份恢复；补 T2 fork+损坏 checkpoint 的 digest/Arm/WYSIWYG 测试。

### P1-64-15 `CompleteAttempt` 的“迟到/旧 epoch/旧 generation 审计不写”与 §4.8/INV-B1“任何收到 provider 响应（即使 STALE/未 armed）必须写 usage_records”直接矛盾

**位置**：§3.3 第 145/150 行；§4.8 第 344/347 行；INV-B1 第 481 行。

- 第 344 行：任何收到 provider 响应（完整/部分/错误但带 usage）的 attempt，无论校验失败、计划过期 STALE、容量失败、安装失败、**状态不是 armed**，都必须写入 `usage_records`；第 481 行同样“含 STALE/未安装”；第 145 行非 armed 迟到响应也要写 usage。
- 但第 150 行：CompleteAttempt “任何 CommitUnknown 走 §8；**迟到/旧 epoch/旧 generation 审计不写**”。若 provider 已返回（如响应在 actor epoch 变化/旧 generation 后到达），这是收到 provider 响应；按 §4.8/INV-B1 必须写 usage；第 150 行却说不写——计费/审计丢失。`FailAttempt` 对旧 generation 也没有响应 usage 分支；`RecordCompactionResult` STALE 分支写了 usage，但 CompleteAttempt 不写，规则不一致。
- **反例**：attempt A armed；响应在 `writer_epoch` 递增后到达，CompleteAttempt 旧 epoch 分支“审计不写”；provider 已计费 prompt/completion，usage_records 无行；`usage-on-response` 对账少一次调用。
- **必改**：明确旧 epoch/旧 generation/迟到 `response` 仍必须写 `usage_records`（以 attempt_id 幂等；写 `late_response`/旧 epoch 审计 event，不写历史/不改状态）；若无法写（store 只读/corruption）明确失败返回/审计；`FailAttempt` 旧 generation 同样；更新 INV-B1/§4.8/§3.3 一致。补旧 epoch、旧 generation、旧 attempt、late response 带 usage 测试。

### P1-64-16 “一行/attempt、已存在不覆盖”与“完整或部分流/错误都可带 usage”冲突：部分流 usage 先写，最终响应 usage 无法更新，丢 completion/cost

**位置**：§4.8 第 344–347 行；§3.3 第 145/148、FailAttempt 第 152 行；§1 表 18 `usage_records(attempt_id PK...)`。

- 第 344 行要求“任何收到 provider 响应（完整或**部分**/错误但带 usage）”都写 usage_records；第 345 行说“usage_records 一行/attempt；不覆盖旧 usage”；`CompleteAttempt` 非 armed 第 145 行“不覆盖已有同 attempt usage，冲突审计”；`usage_records` 以 attempt_id 为主键。
- **反例（Anthropic 流式）**：`message_start` 携带 input tokens usage（部分/起始），内核按第 344 行写 `usage_records(attempt, prompt=N, completion=NULL)`；随后 `message_delta`/最终 `message_stop` 携带最终 output tokens 与 completion usage，`CompleteAttempt` 到达；同 attempt 已有 usage 行，规则“不覆盖旧 usage/冲突审计” → 最终 output/completion/cost 不写入，只保留部分 usage；若把部分流当作“错误响应”写，同理。若 partial 无 usage 仅是文本，不写；但 Anthropic/OpenAI 流式 usage 恰可能分阶段到达。`FailAttempt` 的 response 分支与 `RecordCompactionResult` 也可先写部分 usage 再收到最终/重试。
- 反向：“任何部分带 usage”也可能是重复 chunk 的临时累计；不覆盖使得无法表达最终值。
- **必改**：定义 usage 的阶段/合并语义：要么 `usage_records` 允许同一 attempt 的 **terminal 更新/合并**（partial 行 `usage_source='stream_partial'`、terminal 原子替换/补全；成本以 terminal 为准；idempotency hash 区分），要么明确只在**最终/终止响应**写 usage，部分流只记 event 不占唯一行；`CompleteAttempt` 不可 armed/晚到（P1-64-15）与 `FailAttempt`/`RecordCompactionResult` 分支一致；补 Anthropic/OpenAI 分段 usage、error partial、重复 chunk、retry 新 attempt、cost/duration 对账测试。当前 one-row/no-overwrite + partial 必写无法同时成立。

### P1-64-17 `RecordCompactionResult` 缺“完整响应”结构校验（截断摘要可安装）、无非 armed/迟到响应 usage 分支、失败分支未持久化 response_hash（幂等不成立），与 §11.8(a) 所借结构校验矛盾

**位置**：§3.3 第 156–161 行；§4.8 第 344/347 行；§11.8(a) 第 495 行（“借用 Codex 的结构校验（完整响应/单结果）与 usage-on-response”）；INV-C1/INV-B1。

- **完整响应缺失**：RecordCompactionResult 的成功/失败校验只有 `responseText` 非空、估算 ≤ summary_max_output_tokens（第 161 行）；命令签名（第 155 行）没有 `completed/finishReason/responseCompleted` 等字段；输入没有检查流是否完整结束。**反例**：provider 流中途断线，已产出部分 summary 文本（非空、长度在 limit 内），调用方以该部分文本调用 RecordCompactionResult；命令按第 161 行通过并安装 checkpoint，旧 prefix 被压缩成截断摘要，历史丢失且 `responseText` 看似有效。§11.8(a) 明确要“完整响应/单结果”，但 §3.3 无该规则/字段/测试。CompleteAttempt 同样只要求 text/toolCalls 等，没有 `finishReason`/截断检测（部分 assistant 文本可能被当完整 assistant 写入）。
- **非 armed/迟到响应缺失**：§4.8 第 344 行包含“状态不是 armed”；RecordCompactionResult 只有 `pre: attempt state='armed'`（第 160 行），没有 prepared/rejected/finished 的迟到响应分支/usage 写入/返回码；一个在 prepared（未发）或已 rejected 后收到的响应（带 usage）如果走 RecordCompactionResult，会在 pre 之前没有定义应写 usage；只有 STALE/INVALID 两分支“写 usage（若带 usage）”。`CompleteAttempt` 有非 armed late 分支，compaction 没有，规则不对称。
- **失败分支幂等**：第 156 行幂等最先要求 `attempt state in (finished, failed_validation, rejected)` 且 `response_hash 相同` 才 replay；但第 160–161 行 STALE→`rejected`、INVALID→`failed_validation` 的“事务内 attempt→rejected/failed_validation + event + 写 usage + 返回”没有规定把 `response_hash`/response_id/responseText 存回 attempt（或存哪列）；若 `response_hash` 仍 NULL，重复调用同一失败响应不会命中 replay，可能被当新冲突；不同响应也可能无稳定审计。第 160 行 STALE 分支即使 attempt 已 rejected/finished? pre state armed? 幂等最先；边界。
- **失败/容量分支 usage 原子性**：成功安装“同一事务写 usage_records”；容量失败时 `attempt→failed_validation` 不安装（第 162 行附近）；§4.8 说失败分支必须先落 usage 再返回/不能因失败丢 usage；若 usage 与失败的安装尝试同事务回滚，需单独提交/顺序；未明确。
- **必改**：命令响应结构增加 `completed/finishReason` 并要求 provider 终止事件/完整响应；不完整→failed_validation(响应未完成，记 usage) 不安装；`CompleteAttempt` 同样校验；RecordCompactionResult 定义所有状态（armed/prepared/rejected/finished）的迟到/非 armed 响应 usage 处理；STALE/INVALID/容量失败分支持久化 response_hash/response_id（供幂等审计）并确保 usage 写入独立/不被安装回滚；`RecordCompactionResult` 成功写 usage idempotency；补截断流、无 finish、prepared late response、重复失败响应、容量失败 usage 测试。

### P1-64-18 `.spill` 工作区文件是否计入存储预算与 §8 `usageBytes` 定义冲突；不计则 hardLimit 可被 `.spill` 绕过，计则 §8 公式/Refresh 缺项

**位置**：§4.5.4 第 282 行（“内核存储预算测量包含 workspace 文件（由 adapter 统计）”，`.spill` 永不被 Cleanup/ResumeGc 删）；§8 第 439 行 `usageBytes = DB+WAL+SHM+external payloads+备份+temp`；第 441 行 storage 策略；§11.7/§11.8。

- 第 282 行说存储预算测量包含 workspace 文件（含 `.spill`）；§8 第 439 行唯一 `usageBytes` 公式没有 workspace/`.spill` 项（只有 DB/WAL/SHM/external payloads/备份/temp）；`external payloads` 是内核每会话 payload 目录，不是工作区 `.spill` 文件。
- **反例**：工具结果 500MB 写工作区 `.spill/`（按第 282 行是可选派生，永不删）。若按 §8 公式不计 workspace，`usageBytes` 不增长、soft/hard 不触发、RefreshStorageStatus 不置 readonly，工具可无限写 `.spill` 绕过 256MiB 预算；若按第 282 行由 adapter 计入，§8 公式/Refresh/`storage_pressure`/Cleanup 后重测的字节口径缺少该项，`usageBytes` 不一致；且 `.spill` 从不被清理，hardLimit 下无回收出路（只能用户删/擦除），与 Cleanup 释放空间恢复 active 目标冲突。
- 另 `workspace` 还有用户其他文件，是否都计入“每会话 storageBudgetBytes”未定义（是 `.spill` 专用还是整个 workspace 文件树？workspace 根共享、可能非本会话所有）；`spillRel` 大小统计、重复 count；`freed_bytes` 永不统计 workspace 删除。
- **必改**：明确存储预算是否包含工作区 `.spill`（建议只把本会话相关 `.spill` 纳入独立 quota 或明确排除并说明不受会话预算约束）；若包含，更新 §8 `usageBytes` 公式、adapter 统计、Refresh、hard/soft 策略、Cleanup/ResumeGc 可回收项（`.spill` 仍不删则需独立清理权限/用户操作）及测试；若排除，修改 §4.5.4 并定义 `.spill` 上限/告警/清理策略。补 500MB `.spill`、soft/hard、Cleanup 重测、用户删 `.spill` 测试。

### P1-64-19 §11 门禁未关闭（承 61/60；门禁 P1，含新增 v7.5/v7.6 裁决）

- 硬约束 pin vs 自动识别（普通 user_message + AskUser pin、`unknown_resolved_success` 不可 pin）；240+ 步不写 working_note oracle；token/成本真实校准；RDB 真机探针（WAL-reset/强杀/掉电/2MB/512MB/加密擦除/DDL-in-tx/句柄失效/P95）；256MiB/soft-hard/保留 8/只读策略；WorldState/remote/legacy 范围已重写但 fork/revert、host channels、summary 降级（§11.9–15）需产品裁决；stateDigest 固定向量/O(N)/ArkTS 可执行验证未做。
- 新增：§11.10（v7.5 多模态/附件/推理/合成前缀/spill 未经复核/执行验证；最近 3 图策略、manifest 摘要、`recentImageUserTurns`/`imageTokenEstimate` 默认/真实多模态计费、三协议 part 形状、opaque 重放需用户确认+验证；旧 JSON 迁移未定）；§11.12（最小 host context channels/更新时机/24k 截断/compactForm/工具面变化）；§11.13（摘要输入降级 A/B）；§11.14（UI 分页迁移）；§11.15（synthetic/host 边界归类）。这些均为产品/验证门禁，且上述 P1 表明当前设计还不具备可执行规格。
- §11.6 本轮后应更新为 v7.5/v7.6 已 64 复核结果；`§11.8(e)` 与 §11.11 重复（P2）。

---

## 2. 残余 P2

1. **P2-64-1 `H_T2` 的 `dropped_item_ids_json` 自相矛盾**：第 83/88 行说记录 parent 向量/raw_suffix/raw_prefix 中被过滤的旧 host_context ids，紧接第 84/89 行派生 checkpoint 行又写 `dropped_item_ids_json='[]'`；二选一并同步审计。
2. **P2-64-2 `H_T2` 聚合体大小/per-channel 规则缺失**：H_new 在 >256KiB 时按 channel 拆多个 H_new_i（第 315 行）；fork 的 H_T2 只规定单个 `seq=C+2`（第 82/88/317 行），未规定 >256KiB 拆分/seq/installed_through；大 host context 时 H_T2 与 H_new 结构不一致。
3. **P2-64-3 fork 复制 T1 最新 snapshots 而非按当前工作区重渲染**：§2.4/§4.6.3 第 82/317 行复制 T1 snapshots；research/62 B2 建议 fork 时按当前工作区重新渲染进 T2；T2 可能继承过期 runtime_snapshot/文件树，需 host 另行 UpdateHostContext 才刷新；产品需确认。
4. **P2-64-4 Cleanup 的 install_artifact 删除范围仍写 `（summary/memory_context）`**（§8 第 441 行）：H_new/H_T2 同为 `kind='host_context', install_artifact=true`，§3.4 第 201 行明确旧 H_new/H_T2 也需在无引用时清理；§8 括号未含 host_context，可能永不删旧 H install item/payload；审计/存储遗漏。
5. **P2-64-5 `H_replay` 顺序/检测/可读性**：第 316 行同段“置于向量前”与“追加只读 H_replay 块”矛盾；`seq 没有对应 raw host item` 的比较规则（snapshot seq vs host item meta seq，尤其 fork seq 重置 1）未形式化；`ReadItemsPage(visible)` 不返回 H_replay（若按 P1-64-14 虚拟化需同步）。
6. **P2-64-6 Host channels 细节**：`UpdateHostContext` text/payloadRef 均为 null 的“清空 channel”语义未定义；snapshot 正常路径未写 `payload_refs`（仅 fork 说加引用）；`host_context_snapshots` channel 无枚举/CHECK，`app_system_context:<inputId>` 动态通道的 H_new 固定序/复制/清理未定义；`project_instructions` 24k host 截断（第 302 行）与“保持完整或 BLOCKED，不静默截断/不得截断”（第 310 行）口径需统一（显式 truncated 是否允许）。
7. **P2-64-7 旧 host 指令在压缩后丢失**：摘要输入排除旧 host_context 正文（第 311 行），H_new 只含最新快照；旧 project_instructions/environment 中不存在的独特指令仅留在 raw（raw_tail' 移除、prefix 不保留）与 dropped 审计，模型压缩后不再可见；这是“最新权威”取舍，需产品确认并明示（不可恢复 vs 可从 raw/审计取回）。
8. **P2-64-8 分页其余细节**：`ReadItemsPage` `before_sequence`/`after_sequence` 语义、cursor 无 expected_state_version 时的旧 cursor 保护、`state_version` 全局导致 archived 分页受影响、visible flags（excluded/installArtifact）如何返回已过滤项、`ReadPayload` 无权限/偏移单位（UTF-16/bytes）/tombstone 行为；`ReadTimelinePage` 以 item id 反向 keyset 若按 P1-64-13 修正需同步。
9. **P2-64-9 usage 细节**：RecordCompactionResult STALE/INVALID 分支“写 usage（若带 usage）” vs §4.8/INV-B1 缺 usage 记 unknown 的措辞；STALE/INVALID 分支是否确把 response_hash/response_id 写入 attempt；容量失败/安装失败时 usage 与安装事务回滚边界；CompleteAttempt kind INVALID_KIND/compaction 响应误投是否写 usage；`FailAttempt` response 无 usage 是否写 unknown；`usage_records` 的 `kind`/`thread_id` 与 outbound_attempts cost/duration 分数一致。
10. **P2-64-10 `H_new`/H_T2` 与 host snapshot payload 引用**：H_new 聚合 payload 是否 payload_refs；fork 共享 snapshot payload 的 payload_refs（第 82 行有，UpdateHostContext 第 229 行无）；snapshot payload 被 Cleanup 引用闭包是否算（raw host item 永存所以通常有 item 引用，但 fork/异常路径需明确）。
11. **P2-64-11 合成/归属/文档**：`research/62` 建议的“host 变化 fresh render”未落；`design/33` 目标 v7.5、映射仅旧 INV-P1..G1，不含 MM1/RC1/SP1/HC1/RD1/usage；§11.8(e) 与 §11.11 都写 fork/revert，重复；§11.10/§11.6 本轮后未更新；INV-G1 末句仍漏 gc_run_id；§11.8(a) “完整响应”未在命令实现（P1-64-17）。
12. **P2-64-12 多模态/附件小项**：attachment `items.source` 未指定（user/tool?）、`ephemeral` 无任何语义、`originalPath`/工作区外路径的安全边界、`imageTokenEstimate` 单一标量对分辨率差异、`projection_report_json ≤16KiB` 对大量图片/unbound ids 的截断/审计、`recentImageUserTurns` 计数“user turn”vs user_message、pending accepted 带附件时 compaction projectedTokens 是否含图片 token（第 9 步只说估算文本）、`profile` 缺 `toolOutputInlineBudgetTokens` 已在 P1-64-4 提。
13. **P2-64-13 读模型与审计**：`ReadItemsPage` `H_replay` 虚拟项、`ReadUsageSummary`/`ReadEventsPage` 无 cursor 详述；`ReadItemsPage(visible)` 的 `installArtifact` flags 与 `visibleHistory` 返回 install items（M/H/S）语义；`items_revision` 归因；旧 conversation JSON 迁移（§4.5.5/§11.14）仍未设计。

---

## 3. §11.8 范围、design/33 与 research 62/63 一致性核查

- **§11.8 范围重写大体诚实且与 research/62 一致**：
  - (a) remote opaque compaction 排除：合理；明确不接受服务器 opaque Compaction 作为 replacement 权威；**但“借用完整响应/单结果结构校验”未在 §3.3 落地**（P1-64-17）；仅“本地文本摘要”与 summaryProfile 一致。
  - (b) Codex 文件级 rollout pagination/history_base 不照搬、v1 用 RDB+items/checkpoints+最小 keyset：方向合理；**§4.7 keyset 算法不可用**（P1-64-13）。
  - (c) legacy ThreadRolledBack 不导入，未来导入前置条件：合理；research/63 确认 Guncat UI JSON 无该 marker，支持“旧 Guncat 迁移不受影响”；未发现过度声明。
  - (d) Codex 全套 WorldState 延后、最小 host context 纳入：与 research/62 B2 一致，方向正确；**§4.6 当前实现存在 P1-64-7/8/9/10/14、P1-64-1 等**，尚不能称完整。
  - (e) 只支持 ForkThread、无 ActivateThread、同 thread revert 需另立设计：产品决定，已与 §11.11 重复（P2），但不夸大。
- **design/33**：明确只写验证设计、不建代码；原则/故障注入/三协议/真机探针与 v7.6 方向一致。**但目标写 v7.5（待合并），不覆盖 MM1/RC1/SP1/HC1/RD1/使用 usage-on-response 的新增验证点**；无直接冲突，属验证矩阵滞后（P2）；v7.6 开工前需先更新映射（尤其附件组、host T_tail、分页向量、usage 部分流/截断响应）。
- **research/62**：对 remote opaque、rollout pagination、legacy ThreadRolledBack、WorldState 的结论被合理吸收；**fork 时按当前工作区重渲染 host context** 的建议被 v7.6 改为复制 T1 最新快照（P2-64-3）。
- **research/63**：`view_image`/工具图片、签名重放、合成前缀、.spill 缺口被写入 §4.5，但对应设计仍有 P1-64-5/6/8/11/12/18；属于“写了章节但未闭合”，不能作为执行验证依据。

---

## 4. 必须用户裁决 / 产品决策（含新项）

- **多模态/附件**：`recentImageUserTurns` 默认 3、`imageTokenEstimate` 默认、三协议图片/文件 part 精确形状；旧图只 marker 的接受度；marker 是否提供模型可读的 payload 工具（还是只保留 workspace 路径/要求重新上传）；`view_image`/工具图片是否支持（或 v1 禁用并修改 scope/tool 面）；`source='tool_image'`、`ephemeral`、`originalPath` 安全语义；摘要只发 attachment manifest 的产品接受度。
- **Host Context**：v1 host channels/更新时机/刷新策略；`project_instructions` 24k 截断与“不得静默截断”的关系；`runtime_snapshot` compactForm；fork 时是否重渲染当前工作区（research/62）还是复制最新 T1 快照；旧 host 指令在压缩后仅保留 latest 是否接受；host 块在三协议的精确位置/角色（是否允许移到 system 前缀，缓存/审计如何）；`AcceptInput(system_context)` 的 channel 合并/独立与是否触发 turn；synthetic 与 host 的归属表（P1-64-9/§11.15）。
- **合成前缀/推理**：合成前缀当前含 ProjectInstructions/技能 vs host 的归属；`profileHash/baseContextHash/prefixProjectionHash` 公式与 producer；Anthropic official 扩展思考 + tool_use 下 opaque 失效的阻塞/重试策略；DeepSeek/Responses 的文本/密文回放策略；`reasoningReplayPolicy` 默认；`projection_report` 上限与审计。
- **读分页/迁移**：§4.7 API 的最终形状（vector position/opaque cursor/timeline 顺序）；archived 游标；旧 `guncat_conversations.json`/UI 迁移设计与验证；是否需 `ReadPayload` 权限/审计。
- **usage-on-response**：部分流/多次 usage 的合并/覆盖/只终态记账策略；STALE/旧 epoch/旧 generation 计费范围；`freed`? 不；无 usage→unknown；Compaction 截断/未完成响应是否允许安装（应与 §11.8(a) 一致）；错误响应 cost/duration 记账。
- **§11.8 范围**：remote opaque 排除、legacy ThreadRolledBack 排除条件、最小 host 纳入/全套 WorldState 延后、Fork-only/无 ActivateThread、summaryInputPolicy A/B（§11.13）、`host` 与 synthetic 归属（§11.15）；research/62 B1-B5 中 B3/B4/B5 仍未闭环。
- 既有：硬约束策略/AskUser pin/`unknown_resolved_success`；working_notes 240+ oracle；token/成本真实校准；RDB 真机探针（当前无连接设备）；存储 256MiB/soft-hard/保留 8/只读；stateDigest 固定向量/O(N)/ArkTS 可执行验证（需创建验证代码许可）。

---

## 5. 结论

- **P0：0**（未发现会让整个内核无法启动/静默毁坏全量数据的 P0；但有多条 P1 会在具体路径丢附件/用户文本/计费/上下文或使 UI 读模型错位）。
- **技术性 P1：18 条（P1-64-1..18）**：新 item 可见性/无 delivery、附件组原子性/切裂/旧图组丢弃、`recentImageUserTurns` profile/digest 缺失、工具图片不可表示、旧图 marker 假可找回、Host Update 插进 T_tail、Host 协议角色/位置、synthetic/host 双归属、system_context 物化冲突、推理 binding hash 未定义、Anthropic T_tail opaque 回放、visible 分页 seq 错序、H_replay 不在可见/digest/接口、CompleteAttempt 旧 epoch 不记 usage、部分流 usage 丢终值、RecordCompactionResult 完整响应/非 armed/幂等失败、.spill 预算口径冲突。
- **门禁 P1：1 条（P1-64-19）**：§11 用户/证据门禁未过（含 v7.5/v7.6 新增 §11.10–15 裁决）。
- **是否仍阻塞开工：是，且阻塞源从 v7.3 的“仅门禁 + P2”重新变为“技术性 P1 多条 + 门禁”。** v7.5/v7.6 新增面尚是未验证规格；在修完 P1-64-1..18、更新 §11.6/§11.10/§11.15 与 design/33 映射、并获用户对多模态/host/分页/usage/§11.8 范围及验证工程许可前，不得开工。**本文件不是通过证书。**

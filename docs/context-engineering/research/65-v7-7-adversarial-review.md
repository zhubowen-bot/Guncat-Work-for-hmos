# 65 — Lean v7.7（design/32 @`799fe74`）独立红队复审：64 号关闭度与新反例

时间：2026-12-31 UTC（Round 28）
审查对象：`design/32-lean-v6-precise-architecture-v62.md`（HEAD `799fe74`，正文 v7.7，546 行）；`design/33-validation-system-design.md`（201 行）；`research/62`、`research/63`、`research/64`。
立场：独立红队反方；不实现；**不给通过证书**。仅新建本文件，不改其他文件、不构建、不提交。

**结论先行**：v7.7 对 64 的修订方向正确（effectiveDelivery、user/tool 附件组、tool 图片通过 RecordToolResult、旧图诚实 marker、R_user 不因旧图丢组、`recentImageUserTurns`/`toolOutputInlineBudgetTokens` 入 profile、Host 改 snapshot 权威+尾部块、synthetic/host 分类、system_context 废弃、binding 四项、ordinal 分页、usage_observations、spill 声明等均已见）。**但 v7.7 引入了 13 条新的技术性 P1 + 1 条门禁 P1**，最严重的是：
1. **旧 §4.5.2 整节没有删除**（第 286–294 行）与 v7.7 新 §4.5.2 并存，旧/新绑定公式与“opaque 失效后 calls/outputs 仍可用”直接冲突；INV-RC1 也同时保留新旧两句。
2. **§4.5.1 声称的原子组规则没有进入 §2.3 fork 与 §3.4 cutIndex/earliestProtectedIndex 的实际算法**：§2.3 仍只按目标 item 切、§3.4 仍只保护 T_tail/P_pending，附件组仍会被切裂/丢失。
3. **Host Context 重设计在预算/指纹/旧推理/GC 上不闭合**：`windowEstimate`/`projectVisible`/`projectedTokens` 仍没有 hostLatestBlock 的入参/项；hostLatestBlock 放在历史尾部使旧 reasoning 的实际 provider 前缀位置改变而 binding 只存 hostFingerprint/排除 host block，导致复用错误或过度阻断；host snapshot payload 不在 payload_refs/Cleanup 闭包；`thread_version` 漏 item_delivery。
4. **`RecordToolResult` 命令契约（§6）没有 attachments 参数/封口写 tool 附件**，§4.5.1 的 tool image 路径不可执行。
5. **usage_observations 没有写入命令/接口**（CompleteAttempt/RecordCompactionResult 只有 final response，无 stream observations 入口）；`RecordCompactionResult` 的完整校验排在“幂等最先”之前且仍保留旧“attempt_id 一行/不覆盖”句。
6. **§3.1 compaction `projection_fingerprint` 与 INV-C1 仍是不含 host_context_fingerprint 的旧公式**，与 §3.2/§4.6.2/§5 冲突；**§8 的 Refresh `usageBytes` 公式仍不含 `.spill`**，尽管前句/§4.5.4 声称包含。
7. **`BLOCKED_REASONING_UNBOUND` 未进入 Prepare/Arm/RecordCompactionResult 的返回码/状态契约**。

**P0：0。技术性 P1：13 条（P1-65-1..13）；门禁 P1：1 条（P1-65-14）。仍阻塞开工。本文件不是通过证书。**

---

## 0. 64 号主要关闭度（简要）

- **已真实修正**：effectiveDelivery（user 附件跟父、tool 附件恒 visible，§2.2 定义；但 see P2）；user/tool 附件元数据与 userTurnGroup/toolOutputGroup/toolBatchGroup 语义（§4.5.1）；`recentImageUserTurns` 按最终 visible 排名、旧图诚实 marker、不因旧图丢用户组（§4.5.1/§3.4）；`recentImageUserTurns`/`toolOutputInlineBudgetTokens`/`thinkingEnabled`/`requiresOpaqueOnToolReplay`/`hostContextPlacement` 入 profile 精确字段（§3.2 第 116 行）；`RecordToolResult` 设计 tool 图片（但 §6 未同步，P1-65-3）；Host Context 改为 snapshot 权威+hostLatestBlock、不建 host items/H_new/H_T2/H_replay、UpdateHostContext 阻断 open tool batch、只插 snapshot/event、不改 head（§4.6）；synthetic 不再含 projectInstructions/skills manifest（§4.5.3/§4.6.4）；`AcceptInput(system_context)` 废弃（P1-64-10 的物化冲突消除）；binding 四项公式（§4.5.2 新）；ordinal visible/raw 分页与 thread_version（但漏 item_delivery，P1-65-9）；usage_observations 表（但无写入命令，P1-65-10）；完整响应字段（但 RecordCompaction 幂等顺序/旧 usage 句未清，P1-65-11）；spill 预算声明（但 Refresh 公式漏，P1-65-12）。
- **未真实关闭/回归**：P1-65-1（旧 §4.5.2/INV-RC1 残留）、P1-65-2（§2.3/§3.4 未更新组规则）、P1-65-3（§6 RecordToolResult）、P1-65-4（§3.1/INV-C1 旧 fingerprint）、P1-65-5（host 尾块/旧推理）、P1-65-6（host 预算/入参）、P1-65-7（BLOCKED 返回契约）、P1-65-8（host snapshot GC 引用闭包）、P1-65-9（thread_version）、P1-65-10（usage observation 写入）、P1-65-11（RecordCompaction 幂等/usage 句）、P1-65-12（spill 公式）、P1-65-13（host 渲染截断/指纹）、P1-65-14（§11 门禁）。

---

## 1. 技术性 P1

### P1-65-1 旧 §4.5.2 整节未删，与新 §4.5.2/INV-RC1 形成两套绑定公式与两套 opaque 回放策略

**位置**：新 §4.5.2 第 268–284 行；**残留旧 §4.5.2 第 286–294 行**；INV-RC1 第 520 行；§3.3 第 143–150 行。

- 文档在“### 4.5.2 推理项与绑定（…v7.7 唯一公式）”之后，又有一个同名“### 4.5.2 推理项与绑定（reasoning items / opaque fields）”（第 286 行），内容为旧 v7.6：`binding:{profileHash, baseContextHash, prefixProjectionHash}`、`currentBindingPrefixHash`、只比较 `profileHash` 与 `currentBindingPrefixHash`、失效原因 `prefix_changed|cross_profile|from_history`，以及第 293 行“opaque 丢弃后 **assistant calls/outputs 仍精确保留，工具调用可用**”。新节则是四 hash（profile/base/host/priorProjection）、Arm `requestPrefixProjectionHash`、`requiresOpaque`→`BLOCKED_REASONING_UNBOUND`、不得仅剥 opaque 继续。
- **INV-RC1** 第 520 行也同时含新句（binding 四项、BLOCKED）与旧句（“opaque 仅在 profile_hash+当前前缀投影哈希…一致时回传”“T_tail … opaque 失效只按规则剥离并审计”）。实现者按旧节/旧句会得到不同 `meta.binding` 字段、不同比较键（`prefixProjectionHash` vs `priorProjectionHash`）、不同失效行为（旧节没有 BLOCKED，仍宣称 calls 可用）。
- **反例**：一个读取第 289–293 行的实现，用 `profileHash + currentBindingPrefixHash` 比较；按新公式保存的 `priorProjectionHash` 字段/含 host 的 hash 永远不匹配或匹配错；an Anthropic tool_use 的 opaque 失效后，旧节允许“剥 opaque 后 calls/outputs 继续”，新节要求 `BLOCKED_REASONING_UNBOUND`。同一输入两种输出。
- **必改**：删除旧 §4.5.2 第 286–294 行；从 INV-RC1 删除旧句；全文 grep `prefixProjectionHash`/`currentBindingPrefixHash`/“工具调用可用”确保只保留 v7.7 唯一版本；补“只读第 4.5.2 章节的规范唯一性”检查。

### P1-65-2 原子组规则只在 §4.5.1/INV-MM1 宣称，§2.3 Fork 边界与 §3.4 cutIndex/earliestProtectedIndex 的实际算法未更新

**位置**：§2.3 第 67–73 行（Fork 边界）；§3.4 第 168–176 行（T_tail/earliestProtectedIndex/可选 cutIndex）；§4.5.1 第 258 行；INV-C2/INV-MM1；对照 §4.5.1 的 userTurnGroup/toolOutputGroup/toolBatchGroup。

- §4.5.1 明确：“cutIndex 合法边界不得落在任何组内部（必须位于组边界；earliestProtectedIndex 调整为不可切开组的起始 index；若 prefix 最后一项是 user_message，必须包含其全部附件）；Fork before_item user 排除整组；after_item user 包含整组附件；after_item 最后 function_call_output 包含该批所有 output attachments；禁止目标为 attachment”。
- 但 **§2.3 第 69–71 行仍是旧规则**：`after_item user_message` “前缀含目标 U”；`after_item 完整工具批最后一个 function_call_output` “前缀含完整批次”；`prefix = … after 目标本身及之前 / before 目标之前`。没有任何“包含该 user 的全部附件 / 包含该批所有 output attachments / 禁止组内/attachment 目标”的句子。**按 §2.3 的 `after_item user_message`，prefix 只到 U，A 紧随 U 之后被排除**；`after_item` 完整工具批最后一个 output 也同理不含其后的 output attachments。
- **§3.4 第 168–176 行仍只有**：T_tail 从最后一个含 tool calls 的 assistant 块（新句含 output attachments）到 outputs/attachments；`P_pending_items` 只列 user_message；`earliestProtectedIndex = min(T_tail start, P_pending first)`；可选 cutIndex 只要求“不切开 assistant calls 与其 outputs 对 / 不切 T_tail/P_pending / prefix≥1 non-install raw”；**没有 userTurnGroup/toolOutputGroup/toolBatchGroup 的边界保护，也没有“prefix 末项 user 必须含全部附件”**。
- **反例 A（fork after_item U 丢图）**：E=`[U(1), A(2), assistant_final(3)]`，A 为 U 的 image。按 §2.3，`ForkThread(after_item U)` prefix=`[U]`、T2 向量=`[M_T2,U]`，A 不在 prefix/raw_tail；图片丢失。
- **反例 B（after_item 工具批丢 tool image）**：E=`[assistant calls(10), output O(11), toolAttachment T(12), final(13)]`，`after_item last output O` prefix 按 §2.3 含 O 不含 T；T 不在 prefix；tool image 丢失。按 §4.5.1 应含输出及该批所有 attachments；两节冲突。
- **反例 C（cut 切裂 user+附件）**：U（sampled）seq10、A seq11、assistant_final seq12；`cutIndex=11` 满足 §3.4 全部条件（无 calls 对、无 T_tail/P_pending、prefix 含 U 非空），于是 prefix=[…U]、raw_tail 从 A 开始；R_user 看到 U（A 不在 prefix 不保留），A 在 raw_tail；向量 `[M,R_user U,S_new,A,...]`，父文本与附件被 S_new 隔开；§4.5.1 声称的“cut 必须包含 A”被 §3.4 允许。
- **反例 D（cut 切裂 output/tool attachment）**：batch 已由后续 assistant final 结束后 T_tail 为空，P_pending 无；`cutIndex` 可落在 output O 与其 attachment T 之间（§3.4 只保护“calls/outputs 对”，未保护 output/attachment/整批组）；T 进 raw_tail，O 进 prefix；工具图与其 output 分离。
- **必改**：把 §4.5.1 的组规则写进 **§2.3**（before/after 边界、attachment 不可为 target、after user 含整组、after output 含该批所有 output attachments、`INVALID_FORK_BOUNDARY`）与 **§3.4**（合法 cut 枚举、`earliestProtectedIndex`/prefix 末尾校验、不得切组内、T_tail/toolBatchGroup 关系）；在 `§2.4` 的 raw_prefix/继承路径按组处理；补上述四个反例测试（P1 声明与算法同源）。

### P1-65-3 `RecordToolResult` 的 §6 命令契约没有 `attachments` 参数/封口创建 tool 附件；§4.5.1 的 tool image 路径不可执行

**位置**：§4.5.1 第 257 行（`RecordToolResult(batchId,callUid,{... attachments?:[{kind:'image',mime,name,bytes/fullPayload}]})`，封口按 ordinal 创建 attachment）；§6 第 419 行（`RecordToolResult(batchId, callUid, {visiblePayload/fullPayload/hash/isError/meta})`，封口只追加 function_call_output）；§3.3/§8 readonly RecordToolResult 描述；INV-TC1/INV-MM1。

- §4.5.1 规定 tool 图片走 `RecordToolResult`，在封口写 output item 时按 ordinal 紧随每个 output 创建 attachment（parentKind=`tool_output`、parentItemId=output item id）、`tool_calls.result_meta_json` 记 attachment ids；无父拒绝 `INVALID_ATTACHMENT`。
- **§6 第 419 行仍是旧命令**：参数没有 attachments，封口只追加 `function_call_output` items；`item meta={batchId,callUid,providerCallId,ordinal,status,resultStatus,resolvedBy,full_payload_id}` 无 attachment 字段；没有创建 attachment 的步骤、没有 parent output id 与 attachments 的 seq 规则、没有 attachment 的 payload_refs/内容寻址/大小、没有 idempotency（重复同 hash 的 RecordToolResult 是否重复建 attachment？）、没有 all terminal 封口前 attachments 校验。
- §8 允许 hardLimit 下 `RecordToolResult` 只写行内 live 结果、禁止新 external full payload；tool image 附件必须是 external payload（§4.5.1）；**hardLimit/readonly 下 tool 图片附件创建无规则**（拒绝？丢弃？降级？`fullPayloadOmittedByStorage`？）；`ResolveToolOutcome`/aborted batch 无 attachments。
- **反例**：工具 `view_image` 返回 image；`RecordToolResult` 按 §6 实现不接收 attachments，无法创建任何 attachment；按 §4.5.1 实现则 command schema 不接受该参数/`tool_calls.result_meta_json` 未定义。两个章节不能同时实现。
- **必改**：在 §6 正式扩展 `RecordToolResult` 参数与封口事务：attachments 字段、逐 output 的 parentItemId 生成/ordinal/seq、item id 确定性、payloads/external（或 soft/hard 限制下的降级/拒绝）、`result_meta_json` 更新、幂等/冲突（result_hash 同则不重复建附件）、aborted/unknown late result 行为、工具批组/T_tail/ReadPayload/完整 payload 映射；同步 §8 readonly、INV-TC1/INV-MM1、§11.8；补 view_image/多 output/attachments 混排/重复调用/readonly 测试。

### P1-65-4 压缩 attempt 的 `projection_fingerprint` 与 INV-C1 仍是不含 `host_context_fingerprint` 的旧公式，与 §3.2/§4.6.2/§5 冲突

**位置**：§3.1 第 110 行（Prepare compaction 显式 `projection_fingerprint=sha256(canonicalJson({threadId:T, visibleItemIds:plan.prefixItemIds, memoryFactIds:plan.memoryFactIds, profile_hash}))`）；§3.2 第 117 行（含 host_context_fingerprint）；§4.6.2 第 343 行；§5 第 408 行；INV-C1 第 511 行（仍写“projection_fingerprint 用 prefixItemIds+memoryFactIds+profile_hash”）。

- §3.2/§4.6.2/§5 规定 `projection_fingerprint` 必须加入 `host_context_fingerprint`；但 §3.1 compaction 创建时明确使用旧四字段（无 host）；INV-C1 也仍写旧三字段。
- **反例**：T1 snapshots 非空（host_context_fingerprint=H），Prepare compaction 按 §3.1 计算 `FP_old=...({threadId,prefix,memory,profile_hash})` 写入 attempt；ArmAttempt 按 §3.2/§5 当前公式重算 `FP_new=...({...,host_context_fingerprint})` → `FP_old≠FP_new` → **所有带 host snapshots 的 compaction attempt 永远 STALE_PLAN**；若 Arm 也按 §3.1 旧公式，则 host snapshot 变化不会使 prepared attempt STALE（虽 UpdateHost 主张阻断 prepared，但二重防线失效）。
- **必改**：§3.1 的 `projection_fingerprint` 显式写入 host_context_fingerprint（与 §3.2 完全同式）；INV-C1 同步；在 Prepare/ Arm 都使用同一个公式函数（另可加静态单元测试：compaction attempt.projection_fingerprint 由 §3.2 公式重算相等）。同时核对 §3.1 compaction `request_digest`（现只写“§3.2唯一公式”，但同句还有旧指纹；确保 request 也含 host fingerprint）。

### P1-65-5 hostLatestBlock 放在可见历史尾部，使旧 reasoning 的实际 provider 前缀位置与 binding 不符；同时 hostContextFingerprint 进入 binding 会过度失效旧 opaque

**位置**：§4.5.2 第 275 行（`priorProjectionHash = {profileHash, baseContextHash, hostContextFingerprint, blocksBeforeAssistantTurn}`，`blocksBeforeAssistantTurn` **不含规则插入的 hostLatestBlock**，host 变化由 hostContextFingerprint 覆盖）；§4.6.2 第 331/343 行（hostLatestBlock 追加在 visibleHistory 之后）；§4.5.2 第 278–283 行；INV-RC1。

- 请求组成 `baseContext + visibleHistory + hostLatestBlock`（§4.6.2）。对一次**新 assistant 响应**：hostLatestBlock 在 visibleHistory 之后、assistant 之前；所以新 reasoning 的 provider 实际前缀包含 hostLatestBlock（位于尾部）。v7.7 的 `blocksBeforeAssistantTurn` 却**排除 hostLatestBlock**，改用 `hostContextFingerprint` 代替。
- 进入下一请求：该 assistant 与其 tool outputs 已进入 visibleHistory；hostLatestBlock 仍被追加在整个历史之后 → **旧 assistant 的 reasoning 现在在 hostLatestBlock 之前**，它实际 provider 前缀中不再有 hostLatestBlock（而生成时 hostLatestBlock 在其前）。
- **反例（Anthropic/Responses 前缀绑定）**：Request 1: `H0 + hostBlock(seq1, fp F1) + assistant(reasoning R1 with signature)`；Request 2 after tool output: `H0 + assistant(R1,tool_use) + output + hostBlock(seq1, F1) + ...`。用旧 R1 的 opaque 时，`projectVisible` 重算：`profileHash/baseContextHash/hostContextFingerprint(F1)/priorProjectionHash(blocksBefore=H0)` **全等**（host 没变、blocksBefore 不变），于是按 §4.5.2 规则 1 **回传 R1 的 opaque**；但 request 2 中 R1 前面的实际消息无 hostBlock（hostBlock 在输出后），与生成时 `H0+hostBlock` 前缀不同 → 签名/前缀绑定失效，官方 API 400 或错误复用。
- **反向**：若 host snapshot 从 F1 更新到 F2（UpdateHostContext 在 batch sealed 后允许），`hostContextFingerprint` 变 → 旧 R1 被规则 2 判 `host_changed`/失效；若 `requiresOpaqueOnToolReplay=true` → `BLOCKED_REASONING_UNBOUND`，**尽管新 hostBlock 在 outputs 之后、位于旧 R1 之后，旧 R1 的实际前缀（H0 + 旧 host? 见上）若按尾部位置并不含新 hostBlock**。结果：每次 runtime_snapshot/todo 更新都会阻断 Anthropic 工具续跑；而即使不更新，hostBlock 位置移动本身也破坏旧签名。
- 根因：**host block 作为 tail user/developer 消息被放在“每次请求的末尾”，它在生成时位于新 assistant 之前，重放时位于旧 assistant 之后**；`priorProjectionHash` 把它排除、只用 hostFingerprint，因此 hash 匹配不代表实际 provider 前缀匹配。**binding 必须对 reason 前的实际 wire 前缀（含 host block 的位置）负责**（或把 host block 放到所有历史的稳定前缀/系统前部，位置不移动，但 host 变化会使全部前置缓存/opaque 失效——需重新权衡）。
- **必改**：定义 host block 的位置语义与 opaque 绑定：若保留 tail，则必须承认“任何 hostLatestBlock 在请求中存在时，历史 reasoning 的语境位置已改变，不能按 hostFingerprint 全等回传旧 opaque”；或把 host block 移入固定前缀（base/system）并将它纳入 baseContextHash/prefixProjectionHash，明确 host 更新使全部旧 opaque 失效/需 BLOCKED；或为“旧 reasoning 的前缀”单独构造不含 host 的稳定前缀并证明 provider 签名不依赖 host block（不成立）。补 Request1→Request2（host 不变）、Request1→更新 host→Request2、工具多轮、三协议 golden/真实 API 测试。当前实现会按错误条件把无效签名当有效。

### P1-65-6 `windowEstimate`/`projectVisible`/`estimateProjection`/安装 `projectedTokens` 仍无 hostLatestBlock 的入参/项，与 §4.6.2 的 host token 预算冲突

**位置**：§3.2 第 118 行 `windowEstimate = estimateProjection(E, currentPendingAcceptedInputs, profile)`；§5 第 399 行 windowEstimate 输入/breakdown（base+tools+wrapper+projectVisible items+pending，**无 host**）；§3.4 第 193 行 `projectedTokens = estimateProjection(vector + pending 输入估算文本)`（**无 host**）；§5 第 409 行 `projectVisible(E, profile)`；§4.6.2 第 311/331/344 行（要求 hostLatestBlock 计入 windowEstimate/purge/安装预检/Arm 预算）；INV-HC1。

- §4.6.2 新增 hostLatestBlock 并声称 `windowEstimate` 必须含 `host` breakdown、压缩/安装 projectedTokens 含 hostLatestBlock、Arm actual 含它；但所有核心公式/函数签名仍是旧版：
  - `windowEstimate` 入参只有 E、pending、profile，没有 active thread snapshots/host block；`needsCompact`/threshold 使用它 → host 文本（project_instructions 24k+runtime 文件树）不参与触发压缩/硬窗判断；
  - `estimateProjection` 输入列表（§5）没有 host tokens/host breakdown；`projectVisible(E,profile)` 也没有 snapshot 参数（旧 §4.5.2 有 `projectionContext` 但仍无定义 host）；纯函数无法从 E 得到 hostLatestBlock；
  - §3.4 安装预检 `projectedTokens` 只传 vector+pending，未加 hostLatestBlock；可安装一个 vector+pending≤hard、但实际请求加 host 后 >hard 的 checkpoint；之后 Prepare `windowEstimate` 也不含 host，继续放行；Arm 若按 actual 硬门拒绝，则反复 STALE/ARM_BUDGET_EXCEEDED（或若 Arm 也漏 host，则真实请求超窗）。
  - `projection_fingerprint`/request_digest 含 host_context_fingerprint，但 `windowEstimate` 本身不是 host 的函数；`host_context_fingerprint` 覆盖 snapshot content，不覆盖实际渲染 tokens（见 P1-65-13）。
- **反例**：`project_instructions` 外部 payload 24k 字符 ≈ 8k tokens、runtime snapshot ≈ 3k；可见历史+pending 估算 25.5k，hardWindow=28k；按旧 `windowEstimate` 25.5k<threshold/≤hard，不压缩/安装通过；加 host 后实际 36.5k>hard，provider 4xx 或 Arm 失败。`windowEstimate` 26k 与 threshold 22k 不及时压缩；`projectedTokens` 安装判断也错误。
- **必改**：把 hostLatestBlock（或 snapshot context）显式加入 `projectVisible(visibleHistory, hostSnapshots, profile)`、`estimateProjection(..., hostBlock)`/`windowEstimate`、§5 breakdown（host）、§3.2 needsCompact、§3.4 step 9 `projectedTokens`、Arm hard gate、Prepare 预估/ `blocked` 判断；`windowEstimate` 成为 host_context_fingerprint 的显式函数；同步 `§3.1`/`INV-C1`/`INV-HC1`（P1-65-4）；补 host 大文本/压缩安装/Arm/threshold 反例。

### P1-65-7 `BLOCKED_REASONING_UNBOUND` 未进入 §3.1/§3.2/§3.3 的命令返回码与状态契约；安装预检“保持状态 vs failed_validation/rejected”也冲突

**位置**：§4.5.2 第 280–283 行（`projectVisible` 返回 BLOCKED；Prepare/Arm/RecordCompactionResult 安装预检命中即阻塞/不安装/不发送；保持旧 checkpoint/attempt 状态；若 compaction armed 响应→仍写 usage，attempt→failed_validation/rejected）；§3.1 第 108–111 行 BLOCKED code 列表；§3.2 第 115 行前置/阻塞；§3.3 ArmAttempt 第 141 行/RecordCompactionResult 第 156–162 行返回；§3.5 Preview。

- §3.1 PrepareSampling 的 `BLOCKED{code}` 枚举/说明中没有 `BLOCKED_REASONING_UNBOUND`；§3.2 前置只列 unresolved turn/tool work/compaction/capacity/memory/summary/storage；§3.3 ArmAttempt 返回只列 `NOT_PREPARED/ARM_BUDGET_EXCEEDED/STALE_PLAN`；RecordCompactionResult 返回只列 `INSTALLED/STALE/INVALID/FAILED_VALIDATION/capacity`，**没有 BLOCKED_REASONING_UNBOUND**。§3.3 仍写“Prepared→Failed_Pre_Send/重 Prepare”“RecordCompactionResult 单事务安装”等。
- §4.5.2 要求“**projectVisible 返回 BLOCKED_REASONING_UNBOUND**”，但 `projectVisible(E,profile)`/`estimateProjection` 的类型/调用方没有错误返回协议；`windowEstimate` 若内部调用它抛错，§3.2 决策树/`needsCompact` 未定义如何转成 `BLOCKED`；`Prepare` 是否在阻塞 pre 之前/之后计算？`RecordCompactionResult` 安装预检命中时是 `rejected` 还是 `failed_validation`、`error_code` 为何、attempt 哪一步落 usage、是否保持 response_hash、是否可同 hash replayed？
- **反例**：Anthropic official + `requiresOpaqueOnToolReplay=true`，T_tail opaque 失效；用户调 `Prepare`。按 §4.5.2 必须返回 `BLOCKED_REASONING_UNBOUND`；但 §3.1 返回码没有该值，实现者可能走 `BLOCKED_CONTEXT_CAPACITY`/抛异常/创建 attempt 后 Arm 才失败；`windowEstimate`/needsCompact 路径未定义。若走 RecordCompactionResult：§4.5.2 同句既说“保持旧 checkpoint/attempt 状态”，又说“attempt→failed_validation/rejected”，实现无法同时满足；`§4.8` 的失败分支/usage/response_hash 规则也未指定该 error_code。
- **必改**：在 §3.1 `BLOCKED{code}` 枚举/§3.2 前置/§3.3 Arm 返回/RecordCompactionResult 返回中正式加入 `BLOCKED_REASONING_UNBOUND`（及 error_code）；定义 `projectVisible`/`estimateProjection`/`windowEstimate` 的错误/阻塞返回如何传播到 Prepare/needsCompact/Pre-TURN_PLAN；定义 Arm 命中时 attempt 保持 prepared（还是 rejected）、RecordCompactionResult 命中时 attempt→failed_validation/rejected、usage/response_hash 写入、幂等/重复调用、是否可 Clear/新 attempt；统一 §4.5.2 第 282 行的“保持旧状态”与“attempt→failed_validation/rejected”；同步 design/33 测试映射。

### P1-65-8 host_context_snapshots 的 payload 不在 `payload_refs`/Cleanup 引用闭包内（v7.7 移除 host items 后），Cleanup 会把最新 host 快照 payload 当孤儿标记 pending_delete/GC

**位置**：§4.6.1 第 324/327 行（UpdateHostContext 只插 snapshot+event，**不建 items/不建 item_delivery**，未提 payload_refs）；§4.6.3 第 356 行（“payload 引用闭包保护 snapshot payloads”）；§8 第 481 行 Cleanup（only payloads with no item/payload_refs reference）；§1.22 host_context_snapshots；§2.4 第 83 行（fork 时倒是“payload_ref 共享并加 payload_refs 引用”）。

- v7.7 不再创建 host_context items/H_new，所以**正常 thread 的 host snapshot payload 唯一引用是 `host_context_snapshots` 行**；但 `UpdateHostContext` 没有规定写 `payload_refs` 行（owner_table/owner_key/kind），而 §8 Cleanup 选择 payload 的闭包只检查 **item/payload_refs**（不检查 `host_context_snapshots` 表）。fork 路径第 83 行才明确加 payload_refs，反证正常路径漏了。
- **反例**：UpdateHostContext(runtime_snapshot, external payload P；或 inline payload P) 生成 snapshot S1(payload_ref=P)，无 item、无 payload_refs；CleanupOldCheckpoints 运行：P file_state='referenced'，无 item/payload_refs 引用 → 被选入 removed_payload_ids→pending_delete；ResumeGc 删 P/清 inline 正文 tombstone；`ReadHostContext`/hostLatestBlock 再读 P → `MISSING_PAYLOAD`；最新 host snapshot 丢失（虽然 snapshot 行还在）。§4.6.3 的“payload 引用闭包保护”没有实现条件。
- **必改**：UpdateHostContext（及任何 snapshot 插入）同事务写 `payload_refs` 行（如 owner_table='host_context_snapshots', owner_key=snapshot_id, kind='host_context'）；或 §8 Cleanup 引用闭包至少包括 host_context_snapshots；`host_context_fingerprint`/ReadHostContext/模型 hostLatestBlock 依赖的 payload 永不进入 pending_delete；fork 复制/共享引用与 Cleanup 记审计；补 UpdateHostContext→Cleanup→ResumeGc→ReadHostContext/hostLatestBlock 的 inline/external 测试。注意 v7.7 的 hostLatestBlock 是每次请求渲染，若 P 被 GC 则整请求失败。

### P1-65-9 `thread_version` 不含 item_delivery，ExcludeInput/abandon 改变 visible 顺序/内容却不触发 STALE_CURSOR

**位置**：§4.7 第 371 行 `thread_version = sha256Hex(canonicalJson({thread_id, generation, head_sequence, next_history_sequence, current_checkpoint_id, sampled_through_sequence}))`；§4.7 第 375 行 visible 按 `visibleItemIds` 切片；§3.5 ExcludeInput/ResolveDeliveryUnknown abandon；§2.2 effectiveDelivery。

- `thread_version` 只含 thread_state 的 generation/head/next/current_checkpoint/sampled；**`item_delivery` 的 per-item 状态不在其中**。`ExcludeInput` 将某 pending user 的 `item_delivery.state` 置 excluded，**不改变** generation/head/next/current_checkpoint/sampled_through（同时 parent excluded 使该 user 及其 attachment group 从 `visibleHistory`/`visibleItemIds` 消失）。`ResolveDeliveryUnknown(abandon)` 同样将 pending input 置 excluded，不改上述字段。`CancelInput`（accepted→cancelled，未物化）不影响 visible；但 Exclude/abandon 会。
- **反例**：visible 列表 `[U1,U2,A2,U3,U4,...]`；第一页 offset=0, limit=2 返回 U1,U2（cursor threadVersion=V）；用户 ExcludeInput U2（pending）；U2+A2 从 visible 消失；thread_version 仍=V（无 head/next/sampled 变）；第二页带 cursor.threadVersion=V/offset=2 返回按新列表 `[U1,U3,U4,...]` 的 index 2 = U4 → **U3 被跳过**；或 UI 仍认为 U2 在页内。`ReadTimelinePage` 的 group ordinal 同样变化而 thread_version 不变 → group 边界/编号错位；`ReadItemsPage(raw)` 的 effectiveDelivery flags 也变化但 version 不变。
- 另 `thread_version` 不含 per-item item_delivery sampled 变化（CompleteAttempt 可能同时改 head/next/sampled，通常捕获；但 `ResolveToolOutcome`/abandon 的 excluded 不一定）；`UpdateHostContext` 不改变 visible items 而只改变 host，`ReadHostContext` 单独；可不纳入 threadVersion。
- **必改**：`thread_version` 至少加入 thread 的 item_delivery 状态摘要（按(thread_id,item_id)排序的 `{item_id,state}`，或 effectiveDelivery-visible id 列表 hash；或单独 `visible_revision`/`items_revision` 包含 item_delivery）；ExcludeInput/abandon/任何 delivery 变更增加 version；`ReadItemsPage`/`ReadTimelinePage` cursor 用该版本；补 ExcludeInput/abandon 后翻页/STALE 测试、raw flags 版本测试、archived T1 稳定测试。

### P1-65-10 `usage_observations` 表与“流式 partial/final 不丢不双计”没有写入命令/接口（CompleteAttempt/RecordCompactionResult 只有 final response，无 observations 入参）

**位置**：§4.8 第 385–388 行（usage_observations 追加，source provider_stream/final/error；流式观察更新）；§1.18 usage_observations；§3.3 CompleteAttempt 第 143/145/148 行、FailAttempt 第 152 行、RecordCompactionResult 第 155–162 行签名。

- §4.8 规定 `usage_observations(attempt_id, seq, source='provider_stream'|'provider_final'|'provider_error', ...)` 追加，`usage_records` 由观察汇总；明确“message_start 输入→final 输出合并/替换”“若只有 partial（流断）保留 partial 汇总”。
- **但没有任何命令/函数接受 partial stream usage**：`CompleteAttempt(attemptId, response{..., usage, ...})` 只有一次 response（final/complete 或 complete=false）；`RecordCompactionResult(... usage ...)` 只有一次；`FailAttempt(... usage?)` 一次；没有 `ObserveUsage/RecordUsageObservation(attemptId, {source:'provider_stream', prompt_tokens, ...})` 或响应中的 `usageObservations[]`；`CompleteAttempt` 非 armed/迟到分支也只说“写 usage_observations + usage_records”，但输入只有一个 usage，如何产生多条 seq/partial 观察未定义。Orchestrator/stream adapter 没有合法入口写 provider_stream 观察。
- **反例**：Anthropic 流 `message_start` 带 input usage（partial），`message_delta` 带 output usage（final），`message_stop` 完成；stream 处理层无法调任何命令写入第一条 `provider_stream` 观察；等 CompleteAttempt 时只有 final usage（或 complete=false 丢 final），不能实现“partial 汇总/流断 incomplete_usage”；若 CompleteAttempt 只能写一条 observation，`usage_observations` 的 seq/stream 追加表是死结构；若实现私造内部入口，违反命令/幂等/审计契约。
- `usage_records` 更新“同一 attempt 合法单调观察可更新”和“旧 RecordCompactionResult usage-on-response 一行/不覆盖”也有冲突（见 P1-65-11）；`usage_observations` 是否在 stateDigest 排除清单（§7 只列 usage_records）也需明确。
- **必改**：定义公开/内部命令（如 `ObserveUsage(attemptId,{seq,source,usage,responseHash?,isFinal})`）或把 `usageObservations[]` 纳入 Complete/Record 的响应；定义 seq 生成/唯一性、partial→final 合并/替换/字段缺失保留、responseHash 绑定、错误/冲突、幂等、事务原子性、写入权限（旧 epoch/迟到也写）、`usage_records` 重算 cost 时机；同步 §3.3/§4.8/§1/§7/§10/design33；补流式 partial/final/断流/重复 chunk/错误 usage 测试。

### P1-65-11 `RecordCompactionResult` 的“幂等最先”与“完整响应校验最先”顺序冲突；仍保留旧“usage 一行/不覆盖”句；且无 prepared/非 armed 的显式分支

**位置**：§3.3 第 156–161 行；§4.8 第 385–388 行；§3.3 CompleteAttempt 第 145/150 行；INV-B1。

- 第 156 行第一个 bullet 是 **完整响应校验**：“若不满足→attempt→failed_validation、持久化 response_hash、写 usage_records/observation、event，不安装”；**第二个 bullet 才是“幂等最先：attempt 已终态（finished/failed_validation/rejected/abandoned/cancelled_*）且 response_hash 相同→replayed effects=[]（不重复 usage）”**。若同一失败响应（如 `complete=false`/`finishReason='length'`/`responseText` 过长）被重复调用 RecordCompactionResult：第一 bullet 在幂等判断之前又执行一次完整校验、再次 attempt→failed_validation/写 usage/observation/event；幂等分支永远到不了或至少重复副作用。这与“幂等最先”/“重复同 hash 不得重复计费”直接冲突。
- 第 160 行：“**usage-on-response**：… 在返回前写入 usage_records（**attempt_id 一行；已存在同 attempt 则冲突审计不覆盖**；重试新 attempt）”——与 §4.8 的“usage_observations 追加；usage_records 为当前汇总，同 attempt 合法流式观察可更新（message_start 输入→final 输出合并/替换；final 重算 cost 一次）”直接冲突；在 RecordCompactionResult 内仍执行“一行/不覆盖”，会丢 final/partial 更新。
- RecordCompactionResult 的第一 bullet 校验/usage、第二 bullet 幂等、第三 bullet usage、第四 bullet pre armed；**没有对 attempt 状态为 `prepared`（未 armed 却收到响应）或非当前 thread/旧 epoch 的显式分支**。§4.8 第 389 行说 prepared 响应也要审计+usage；§3.3 RecordCompactionResult 未定义此时返回码/是否改 failed_validation/是否写 response_hash，若 pre 只接受 armed，可能直接拒绝且不写 usage。
- **必改**：把幂等判断提到所有校验/状态变更/usage 之前（同 attempt 同 response_hash 且已终态→立即 replay，无任何新增 observation/event/usage）；仅非终态/不同 hash 才进入完整响应校验/usage；删除 RecordCompactionResult 旧“attempt_id 一行/已存在不覆盖”句，统一引用 §4.8 的 observations 汇总；补 prepared/非 armed/旧 epoch/迟到 response 分支（返回码、attempt 状态/response_hash、usage 写、是否保持 prepared）；补重复失败响应、幂等/冲突、partial+final、容量失败 usage 原子性测试。

### P1-65-12 `.spill` 计入预算只在 §8 第一句和 §4.5.4，`RefreshStorageStatus` 的 `usageBytes = DB+WAL+SHM+external+备份+temp` 公式仍不含 `.spill`

**位置**：§8 第 477 行（storageBudgetBytes 计 `.spill`）与第 482 行（`usageBytes = DB+WAL+SHM+external payloads+备份+temp`，无 `.spill`）；§4.5.4 第 305 行（明确包含 `.spill`、adapter 统计入 meta）；§4.6? 无；§11.7。

- 第 477 行新加“+每会话工作区 `.spill/` 文件（v7.7 P1-64-18）”；但第 482 行唯一 `RefreshStorageStatus` 的 `usageBytes` 公式仍是旧五项，未含 `.spill`。`softLimit/hardLimit`、`storage_pressure`、`readonly` 实际由 Refresh 的 usageBytes 比较得出；`meta.storage_usage_json` 若只按该公式也会漏。
- **反例**：工具写 500MB `.spill`；第一句称计入预算；Refresh 公式不计→`usageBytes` 不增长、soft/hard 不触发、status 仍 active；工具可继续写 `.spill` 绕过 256MiB hardLimit。若 adapter 按 §4.5.4 把 `.spill` 计入，Refresh 公式/`meta.storage_usage_json`/Cleanup 重测/审计字段与 §8 不一致，`usageBytes` 无法对账。
- **必改**：把 `usageBytes = DB+WAL+SHM+external payloads+备份+temp + 本会话工作区 .spill 文件字节` 明确写入 §8 第 482 行（及 meta.storage_usage_json 定义、adapter 统计口径、Refresh/Arm/Prepare 使用同一函数）；明确 `.spill` 是否按每会话/共享 workspace 计、孤立/旧 `.spill` 记录、用户删除后 Refresh 恢复 active 的条件；Cleanup/ResumeGc 不删但可 audit；补 500MB spill→hardLimit/readonly→用户删除→Refresh 恢复、soft 写拒绝测试。

### P1-65-13 `host_context_fingerprint` 不绑定实际渲染的 `hostLatestBlock`（truncated/compactForm、content_hash 前 12 位/label），且 snapshots 表无 truncated/compactForm 字段

**位置**：§4.6.2 第 332–345 行（hostLatestBlock 固定格式含 `truncated=<bool>`、hash 前 12 位；host_context_fingerprint 仅 `[{channel,seq,content_hash}]`；预算挤压允许 runtime_snapshot `compactForm`/逐段截断并标 truncated）；§1.22 host_context_snapshots（无 truncated/compact_form/original_length 列）；§4.6.1 第 326 行（project_instructions 24k 显式 `truncated:true`+原文长度；原文 external）；§3.2/§5 digest。

- `hostLatestBlock` 是实际模型字节，包含各 channel 的渲染后 value、`seq`、`hash前12位`、`truncated=<bool>`；预算挤压时 runtime_snapshot 可按 host 提供的 `compactForm`/逐段截断（retained truncated 标记）。但：
  - `host_context_fingerprint` 只哈希 snapshot 的原始 `content_hash`、seq、channel；**不哈希渲染后的 value/truncated 标记/compactForm**；
  - `host_context_snapshots` 表只有 content_hash/payload_ref/copied_from；**没有 truncated/original_length/compact_form 列**，`hostLatestBlock` 格式要求的 `truncated` 标志/compactForm 从何而来、重启后如何一致渲染、project_instructions 截断标志/原长如何恢复都未定义。
- **反例**：同一 snapshot `runtime_snapshot` content hash H；投影预算充足时用完整 value（truncated=false）；预算紧时按 `compactForm`/截断成不同文本（truncated=true）——`host_context_fingerprint`、`projection_fingerprint`、`request_digest` 完全相同，但模型收到的 hostLatestBlock 字节不同；`projection_report` 只记 tokens，没有 hash；`Arm` 无法检测/审计 WYSIWYG；Restart 后无 `truncated`/compactForm 字段，可能按错误标志渲染。`project_instructions` 的 `truncated:true` + original length 同样无存储字段（host 是否把标志写进 payload 文本？未规定）。
- **必改**：在 host_context_snapshots 增加/明确 `truncated`, `original_chars/bytes`, `compact_form`（或把渲染后文本作为新 snapshot/payload 内容并由 content_hash 覆盖）；`host_context_fingerprint` 使用**渲染后的 hostLatestBlock 的规范化哈希**（或同时包含 snapshot content_hash + compactForm/truncated policy hash）；`request_digest`/`projection_fingerprint`/Arm/`projection_report` 绑定渲染后 hash；定义 compactForm 选择与预算 squeezing 的确定性、重启渲染一致性；补完整/截断/compactForm/重启 golden 与 digest 测试。

### P1-65-14 §11 门禁未关闭（含新增 §11.10–15；承 64/61）

- 硬约束产品策略（显式 pin vs 自动；`unknown_resolved_success` 不可 pin）；240+ 步不写 working_note oracle；token/成本真实校准；RDB 真机探针；存储 256MiB/soft-hard/保留 8/只读；WorldState/remote/legacy 范围；stateDigest 固定向量/O(N)/持久化/ArkTS 可执行验证（需许可建代码）。
- v7.5/v7.6 新增 §11.10–15：多模态默认/`recentImageUserTurns`/`imageTokenEstimate`/三协议 part/摘要 manifest、旧图 marker 与工具图片能力、`view_image` 支持或禁用；Host channels/刷新/24k 截断/compactForm/Host context 与 synthetic 边界；摘要输入降级 A/B；UI 分页迁移；Fork/revert 产品语义。v7.7 的“AcceptInput system_context 废弃/UpdateHostContext 迁移”也需产品/迁移确认。
- §11.6 现“v7.7 待 65”；本轮后应更新为“v7.5/v7.6 已 64 复核（18 技术 P1）；v7.7 已 65 复核（13 技术 P1 + §11 门禁）；待下一版”；`§11.10` 的“v7.5 未复核”改为 v7.7 状态；仍明确未开工。

---

## 2. 残余 P2

1. **P2-65-1 `visibleHistory`/`raw_tail` 顶部公式仍用旧 `item_delivery`，靠后置 effectiveDelivery 句覆盖**：§2.2 第 59–61 行、§3.4 第 185 行“过滤 item_delivery excluded”未替换为 effectiveDelivery；实现若按公式字面（SQL NULL）会过滤 tool/user 附件/无 delivery 项。建议直接改写公式。
2. **P2-65-2 §2.4 第 90 行注仍写“hasWork 判定（尾 user_message / unansweredToolCycle）”**，未含附件尾随组；P2 文本。
3. **P2-65-3 `INV-S1` 仍只列 base/synthetic/toolRegistry/supportsImages/imageTokenEstimate/reasoningReplayPolicy**，未含 `recentImageUserTurns/toolOutputInlineBudgetTokens/thinkingEnabled/requiresOpaqueOnToolReplay/hostContextPlacement`；profile 第 116 行已含，同步即可。
4. **P2-65-4 `INV-C1` 仍写旧 `projection_fingerprint 用 prefixItemIds+memoryFactIds+profile_hash`**；与 P1-65-4 同步（若 P1 修后仍应改）。
5. **P2-65-5 `R_user` 图片排名公式 off-by-one**：第 259 行“最终向量中位于其后的 user_message 数 + 已选较新 R_user 用户数”=0 表示最新；“排名 ≤ N”若 1-based 应 `1+countAfter+selectedNewer`；当前 N=3 可能把第 4 近图算入。需明确 0/1-based 并给公式。
6. **P2-65-6 `tail_user_text` 用 user 角色承载 hostLatestBlock**（Anthropic/Completions）：§4.6.2 第 339 行明确追加 user 角色消息，甚至并入前一 user message；与“不得伪装成用户指令”/user turn 语义冲突；模型可能把 host 当作用户最新指令，且 host 更新会改变“最后 user 消息”字节/缓存。需产品确认或限制为 developer/system（若协议不可用则 BLOCKED/仅支持 tail_developer）。
7. **P2-65-7 `host_context_snapshots` 缺 truncated/compactForm/original_length**（已列 P1-65-13；字段层）；`UpdateHostContext` text|null/payloadRef|null 的“清空 channel”语义仍未定义；hard/readonly 返回码未明确。
8. **P2-65-8 `hostLatestBlock` 与摘要/压缩 attempt**：§4.6.2 说每个 attempt 请求含 hostLatestBlock；§4.6.3/§3.4 说摘要输入不含；`request_digest`/`projection_fingerprint`（§3.2）对 compaction 也含 host_context_fingerprint，但 summary request 不含 host block；需明确 compaction attempt 是否把 host fingerprint 纳入 digest/Arm（否则 host 变更无意义地改变 summary digest 或不得纳入）。
9. **P2-65-9 分页残余**：`ReadItemsPage(raw)` 文本“不含 install_artifact? raw 视图返回全部 raw items 含 install artifacts 标记”带问号；`ReadTimelinePage` `beforeGroupOrdinal` 与“最新 group=0 递增”方向需明确（before=更早=更大 ordinal?）；`ReadHostContext`“除非分页参数”但未列分页参数；`expected_thread_version` 省略时旧 cursor 是否仍校验 cursor.threadVersion；`ReadPayload` external 是加密文件（`每会话加密 payload 目录`）时 `offsetBytes` 是密文还是明文、如何 byte-seek/UTF-8 解码须定义。
10. **P2-65-10 usage 细节**：`usage_observations` 未列入 §7 stateDigest 排除清单（audit-only 应排除）；`observation seq` 生成/最大重试/乱序 partial 规则；`CompleteAttempt` 非 armed 仍写“若 response 带 usage”，无 usage 时应写 unknown；`FailAttempt` response 仍“带 usage”才写，§4.8 无 usage 也应写 unknown；RecordCompactionResult STALE/INVALID “写 usage（若带 usage）”同理；`RecordCompactionResult` `finishReason='stop'` 对 Anthropic `end_turn` 需 adapter 规范；CompleteAttempt `complete=false` 时 attempt 状态/error_code 未写；`usage_records` cost 重算“final 一次”与冲突 hash 处理边界。
11. **P2-65-11 `RecordCompactionResult` values/concurrency**：STALE/INVALID/容量失败时 attempt→failed_validation/rejected 与 response_hash 持久化；容量失败 usage 与安装回滚事务边界；`RecordCompactionResult` terminal idempotency 依赖 response_hash；`complete=false`/finishReason 校验在终态 replay 前需按 P1-65-11 调整。
12. **P2-65-12 design/33**：已补 MM1/RC1/SP1/HC1/RD1/usage 映射（方向正确），但**分析方法/测试需覆盖新的 hostLatestBlock 位置与旧推理、hostContextFingerprint 渲染/截断、usage_observations 写入、thread_version item_delivery、spill 公式**；design/33 本身仍是“未建代码”，不是证据。
13. **P2-65-13 文档/版本**：`§11.8` 仍称“v7.6 重写”、`§11.8(e)` 与 §11.11 重复；§11.6/§11.10 旧状态；§3.2 `profile` 字段已增但 §5/§6/§11 未全同步；`§4.5.2` 旧节（P1-65-1）；README/research 更新待查；`§2.4` note old。
14. **P2-65-14 `spill`**：`.spill` 计入预算但 Cleanup/ResumeGc 不删、hardLimit 下由工具执行器禁写；现有/历史 `.spill` 与多会话/共享 workspace 归属、`meta.storage_usage_json` 清理后恢复、审计事件/警告未定义；`ReadPayload` 不读 `.spill`（模型 read_file 另行），full payload 与 .spill 去重/预算双计（external full 也在 256MiB、.spill 同样计入同一预算，是否“双计”同一份完整数据：完整 external full payload + `.spill` 两份字节同时计入；§4.5.4 说 `.spill` 是可选派生，但预算会双计，需说明/去重）。**注意**：工具输出会同时存 external full payload 和 workspace .spill（同内容两份），`usageBytes` 包含 external payloads + .spill → 同一结果双倍计费；`freed_bytes` 只 internal external；需明确是否接受双份/避免双写。
15. **P2-65-15 other**：`usage_observations` 外键/索引；host snapshot payload_refs 正常路径（P1-65-8）；ReadHostContext 历史分页；attachment `ephemeral/originalPath` 安全；image rank/工具图片 token；`§11.8` scope 未提 hostLatestBlock 预算/尾部影响。

---

## 3. §11.8 / design 33 / research 62-63 核查

- **§11.8 范围重写仍大体诚实**：remote opaque 排除、文件级 rollout 不照搬+ordinal 读分页、legacy 有条件排除、WorldState 全套延后/最小 host 纳入、仅 ForkThread；与 research/62 一致。**但**（a）结构校验现在有 `complete/finishReason` 字段，形式落地；`RecordCompactionResult` 的幂等顺序/旧 usage 句仍有 P1-65-11；（b）read 分页已改 ordinal，但 thread_version 漏 item_delivery（P1-65-9）；（d）host snapshot 方案仍需 P1-65-5/6/7/8/13 修订；§11.8 未提 hostLatestBlock 对 opaque/预算的影响。
- **design/33** 已更新目标 v7.7，并新增 MM1/RC1/SP1/HC1/RD1/使用映射，方向正确；但“验证设计”不能替代执行，且映射需纳入 P1-65 新反例（旧 §4.5.2 双版本、host block 位置/旧推理、host snapshot GC、usage_observations 写入、thread_version item_delivery、spill 公式）。
- **research/62** fork 时“按当前工作区重新渲染 host context”仍未完全体现：v7.7 复制 T1 最新 snapshots；host 可在 T2 UpdateHostContext 刷新，但初始 H 是 T1 快照（P2）。
- **research/63** `view_image`/签名/spill 已写入 v7.7，但 tool image 的 §6 契约缺口（P1-65-3）仍使“写了章节”≠可执行。

---

## 4. 必须用户裁决 / 产品决策

- 多模态：`recentImageUserTurns`/`imageTokenEstimate`/`toolOutputInlineBudgetTokens` 默认、旧图 marker 诚实策略/是否需模型可读 payload 工具、`view_image` 工具图片（必须改 §6/工具面）还是 v1 禁用、三协议 tool image part 形状、摘要只发 manifest、`ephemeral/originalPath` 安全、图片预算与 published tool schema。
- Host Context：v1 channels、刷新时机、project_instructions 24k 截断与“不得静默截断”取舍；**hostLatestBlock 放尾部 vs 系统/固定前置**（与推理 opaque/缓存前缀/旧签名的取舍）**必须架构+产品决策**；`tail_user_text` 用 user 角色是否接受；fork 是否按当前工作区重渲染而非复制 T1 snapshots；host snapshot payload_refs/GC；`AcceptInput(system_context)` 废弃后的旧调用/迁移；host 预算（windowEstimate/projectedTokens）纳入后对 threshold/压缩的影响。
- 推理：Anthropic official 扩展思考+tool_use 的 `requiresOpaqueOnToolReplay`、host/前缀变化时 `BLOCKED_REASONING_UNBOUND` 的用户体验（改 profile/新会话/重试）；三协议 opaque 回放/文本策略；`thinkingEnabled` 默认、`reasoningReplayPolicy` 默认；`hostContextFingerprint` 在旧 reasoning binding 中是否保留（P1-65-5）。
- 读分页：`thread_version` 是否包含 item_delivery（应含）；timeline group ordinal 方向；raw 视图 install flags；`ReadPayload` external 加密/字节偏移；`ReadHostContext` 历史/最新；旧 UI 迁移。
- usage：`usage_observations` 写入接口/流式 adapter 协议；partial→final 合并/缺失字段保留/成本重算；`RecordCompactionResult` 幂等/完整响应校验顺序；finishReason 规范化（Anthropic end_turn vs stop）；complete=false/STALE/非 armed/旧 epoch 的审计与 attempt 状态；无 usage unknown。
- spill：`.spill` 与 external full payload 是否双份存储/双计预算；`.spill` 计入 `usageBytes` 后的 hardLimit/清理/恢复；`read_file`/MISSING 语义。
- 既有：硬约束策略、AskUser pin/`unknown_resolved_success`、working_notes 240+ oracle、token/成本真实校准、RDB 真机探针（旧设备/权限）、存储 256MiB/soft-hard/保留 8/只读、stateDigest 固定向量/O(N)/ArkTS 验证代码许可；§11.8 范围/Fork-only/摘要降级 A/B/§11.10-15。

---

## 5. 结论

- **P0：0**（未发现使整内核无法启动/全量数据静默损毁的 P0）。
- **技术性 P1：13 条（P1-65-1..13）**：旧 §4.5.2/INV-RC1 双版本；原子组规则未入 §2.3/§3.4；§6 RecordToolResult 缺 attachments；compaction fingerprint/INV-C1 漏 host；hostLatestBlock 尾部与旧 reasoning 绑定/overinvalidate；host token 未入 windowEstimate/projectVisible/projectedTokens；BLOCKED_REASONING_UNBOUND 未入返回/状态契约；host snapshot payload 未入 payload_refs/Cleanup 闭包；thread_version 漏 item_delivery；usage_observations 无写入命令；RecordCompactionResult 幂等顺序/旧 usage 行/非 armed；spill Refresh 公式漏 `.spill`；host 渲染截断/compactForm 未入指纹/表。
- **门禁 P1：1 条（P1-65-14）**：§11 用户/证据门禁（含 §11.10–15）未过。
- **是否仍阻塞开工：是。** 64 的多项已修，但上述 13 条技术性 P1（尤其旧/新 §4.5.2 双版本、§2.3/§3.4 组规则缺失、RecordToolResult §6 未更新、Host 预算/旧推理/GC、usage observation 无入口、RecordCompaction 幂等/usage 矛盾、thread_version、spill 公式）必须在规格冻结前修；§11 门禁与用户裁决未过。**本文件不是通过证书，不建议现在开工。**

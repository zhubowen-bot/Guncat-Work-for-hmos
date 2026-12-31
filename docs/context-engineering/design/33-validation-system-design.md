> **[已被 v8 落地实现取代 — 设计/历史资料，2026-12-31 更新]** 本文件写于 Round 24；当时尚未获授权。随后用户已授权并已落地 v8 生产内核初稿与独立验证工程（见 `design/34`、`design/35`、`test/context-kernel-v8/`）。SummaryContract 专属测试/§9f–i 已废弃；v8 验证按缓存前缀逐字节稳定、Files API 绑定、自由文本摘要、固定 1M 预算、状态机/故障注入/长程仿真实施。以下原文作为验证体系设计资料保留，**不再代表当前授权状态或实现状态**。

# 设计 33 — 可执行验证体系设计（历史设计稿）

时间：2026-12-31 UTC（Round 24）
性质：历史验证工程设计文档（当时停在设计阶段；当前实现与验证状态见 `design/35`）。
目标对象：`design/32-lean-v6-precise-architecture-v62.md`（v7.15）与 `research/59-v7-evidence-matrix.md`。
核心原则：**测试的目的不是证明正常路径能跑，而是主动寻找使架构失效的反例；每个不变量至少有一个“违反它时应被检测/拒绝”的负向用例；故障注入应覆盖每个持久化断点；确定性可复现；验证器/Oracle 不得与实现共享同一套可信假设。**

---

## 1. 验证架构（与生产实现隔离）

```
┌─────────────────────────────────────────────────────────────┐
│ Validation Harness（独立于 entry/src/main/ets 生产内核）       │
│  - Scenario Driver：脚本化用户输入/插话/取消/工具结果/进程动作   │
│  - Deterministic Model Stub：按脚本返回响应/usage/错误/流中断    │
│  - Storage Adapter：真实 SQLite/RDB 适配器或等价事务存储适配器   │
│  - Fault Injector：在指定 SQL/commit/IO 边界注入失败/掉线/延迟   │
│  - Scheduler：确定性交错（种子）或模型检查器遍历                  │
│  - Oracle Checker：从 committed 状态/审计日志重算业务语义         │
│  - Invariant Monitor：每命令前后断言不变量/无静默降级             │
└─────────────────────────────────────────────────────────────┘
```

- 验证工程建议位置（用户许可后决定）：`docs/context-engineering/validation/` 或仓库既有 `test/` 下的新目录；不得混入生产代码，不引用 UI。
- Storage Adapter 两层：
  1. **L1 事务存储抽象**：与 v7.4 SQL ops/ledger 语义一一对应，确定性快注入（可模拟 commit 前/后丢失响应、句柄失效、WAL 错误码）。
  2. **L2 真机 RDB 探针**：真实 HarmonyOS RDB/SQLite（`entry` 外或测试模块）执行 research/29 T 清单；L1 通过不能替代 L2。
- Deterministic Model Stub：给定 attempt/requestDigest 返回确定性结果，包含：正常 assistant 文本/工具调用、reasoning、usage(prompt/completion/cached/reasoning，或缺失)、错误码（context overflow/429/5xx/中止）、流式中途断开、tool_calls 多调用顺序、分协议形态（Completions/Responses/Anthropic）；绝不调用真实网络（除校准阶段显式标明）。
- Oracle Checker 必须从**committed 存储/透明事件**独立重建：可见历史投影、覆盖关系、预算/usage、work memory 关键项，而不是读取内核内存对象直接断言“相等”。

---

## 2. 不变量 → 测试映射（每个信号至少 1 正 + 1 负）

> 不变量编号对应 design/32 §10（INV-P1..P5、M1、C1..C3、I1、A1、TC1、R1、S1、B1、G1）。

| 不变量 | 正向场景 | 负向/反例场景（应被拒绝、阻塞或恢复而不损坏） | Oracle/证据 |
|---|---|---|---|
| INV-P1 visibleHistory 公式 | checkpoint 向量数组序 + suffix；含旧 summary/新 raw 混合 | 人为把数组按 seq 重排（应检测差异/失败）；excluded item 不应出现；无 checkpoint/损坏 raw 回放过滤 install_artifact | 独立 projector 从 DB 行重建 id 列表逐项比对 |
| INV-P2 路径/fork 初始化 | 父 T0 1..10，fork cut5，子 6..8 再 fork；raw 展开；祖先目标 before/after | T2 缺 status/current_checkpoint/M_T2 install_artifact 的构造应校验失败；父 seq>fork_cut 不得出现在子路径；fork 预算超限应 BLOCK 且 T1 不变 | 遍历 lineage 校验段；断言无父未来项；DB 事务后 fork 结构字段完整 |
| INV-P3 安装 CAS | generation/currentCheckpoint/head 正确的成功安装 | 并发/旧 generation/旧 head/旧 checkpoint 安装应 changes≠1 拒绝；双 generation 加法应被检测；失败不产生新 checkpoint/M/S 残留 | 在提交前后比对 thread_state/checkpoint 行数；注入并发命令（Prepare 后 Exclude/Pin/输入/配置变更） |
| INV-P4 去重/恢复 | 连续 C1→U→C2；latest 损坏 raw 回放 | latest-checkpoint 损坏/缺失：不得回退旧 checkpoint；不得重复旧 summary/M；损坏恢复事件审计 | 可见投影 id 无重复；回放不含 install_artifact |
| INV-P5 fork 语义/事实 | cut 在向量内部、suffix、祖先 item；Memory Facts 前缀过滤复制/incomplete | 未来分支的 source/ref 事实不得进 T2；T2 M_T2 字段/位置；pinned source 在 raw 项用指针非重复；fork 前置有 in-flight 时拒绝 | 检查 T2 facts 的 source_item/refs 属于 prefix；T1 只读；M_T2 指针 |
| INV-M1 Memory Facts | pinned 正常/AskUser output pin；33rd pin 拒绝；eviction/incomplete；compaction in-flight 拒绝 SaveNote/Pin/Exclude；pinned+system+tools+tail 超窗 BLOCK | 第 33 条 pin 应拒绝不驱逐；伪造/越界 quote 应 `PIN_QUOTE_NOT_FOUND`；双源/无源 `INVALID_PIN_SOURCE`；unknown_resolved_success 不可 pin；超预算不静默截断 pinned | 事实行/fact_events/投影 M_new；错误码精确断言 |
| INV-C1 压缩两阶段/digest | 正常 Prepare→COMPACTION_REQUEST→Arm→RecordCompactionResult；turn CompleteAttempt；STALE profile/plan 拒绝；compaction unknown 不阻塞常规采样 | 同/两套 digest 公式不一致；Arm 用主 profile 代替 summaryProfile；plan 变更/事实变化应 STALE/拒绝；compaction attempt missing covered_* 应失败 | attempt 行列值等于独立公式计算值；事件/checkpoint 插入原子性 |
| INV-C2 工具尾/工单 | 工具封口后物化 U→failed_response→压缩；reasoning+tool calls；after_item U regenerate | 旧实现只看 E 尾会丢 outputs→测试应抓出；M_new 放尾导致 NO_WORK→应失败；pending 在 outputs 后应保持原序 | 投影序列断言 outputs/P 相对顺序；hasWork 真值表测试；TURN_PLAN vs NO_WORK |
| INV-C3 阈值/无前缀真值表 | 32k/maxOut8k/safety 计算；grace 一次；no-prefix ≤hard TURN_PLAN+清 flag；force IRREDUCIBLE_FORCE+Clear；>hard BLOCK；idle manual NO_WORK+清 flag | threshold==hard 的旧公式；flags 永久卡死；SUMMARY_WINDOW 误报在无前缀；grace 重复消费；compactions_in_run 在无前缀分支误阻塞 | 独立预算函数 + 逐分支返回码/flag 断言；连续 Prepare 循环检测不永久阻塞 |
| INV-I1 输入/交付 | AcceptInput 幂等/运行中排队；CancelInput；ExcludeInput；abandon/retry；covered_input_ids 全量排除；Compaction prepared/armed 时 AcceptInput 排队与安装重算 | 同 clientMessageId 冲突；重发旧输入；abandon 仅排除首次物化项；安装前新输入导致超硬窗应 failed_validation 不安装；canSample 洞错误 | input/item_delivery 全表断言；attempt covered ids；不丢不重 |
| INV-A1 run/effects | BeginRun/Prepare/CompleteAttempt/FailAttempt/CancelRun/EndRun/RecoverStore；deriveSafeEffects 正常/恢复 | delivery_unknown 不清 active_run；RecoverStore 清 active_run（旧 bug）应失败；CommitUnknown 后自动启动工具/发送应永不发生；sealed batch 恢复后 SamplingAvailable | 状态机轨迹断言；effects/effectId 只执行一次；postRecovery 只派生安全集合 |
| INV-TC1 工具 | 多工具 ordinal 顺序、并发执行但结果按 ordinal 封口；call_uid 主键；unknown Resolve；abort_reason/id 稳定派生；迟到结果审计不改状态 | provider_call_id 跨 batch 不唯一；unknown 直接当成功；并发结果乱序写历史；abort payload id 不稳定 | 工具表/输出 item 顺序/id hash；Resolve 幂等；迟到结果事件 |
| INV-R1 CommitUnknown | 每个事务注入 commit 响应丢失→重开查 ledger→RecoverStore→postDigest 比较；已提交 same/different；uncommitted COMMIT_FAILED；RecoverStore 幂等 | postDigest 在旧视图/pre-ops 计算（应失败）；RecoverStore 二次启动重复动作；同 txnId 重试不幂等；GC 维护使无关事务 INVALIDATED（应不发生） | 独立重建 digest 公式；ledger/recovery_runs/gc 状态断言 |
| INV-S1 切换/投影 | 三协议切换/同协议换模型/toolRegistryHash 变更/思考签名剥离；cache prefix 失效记录；旧 checkpoint 文本复用 | Arm 后配置变更 PAST STALE（应拒绝）；armed 时切换被拒；projectVisible 非纯函数/泄露旧协议字段；request_digest 不匹配 | 三协议 golden 请求体哈希；projectionFingerprint/requestDigest 重算 |
| INV-B1 token/usage | usage_records 每调用一行（成功/失败/retry/unknown）；provider usage 缺失 null；price_book 计费或 cost null；windowEstimate breakdown | 把估算写进 provider usage；重复计费；缓存 token 计费错；预算参数校准超差（校准阶段） | 独立计费公式对账；usage 行数与调用数一致 |
| INV-G1 存储/GC/擦除 | soft/hard/readonly_cause；Cleanup referenced-only；ResumeGc 幂等/ENOENT/partial/commit unknown；inline tombstone 读 MISSING_PAYLOAD；per-session 加密擦除/崩溃续作 | Cleanup 重选 pending/deleted；ResumeGc 已 deleted 被 INVALID；freed_bytes 两套口径；corruption readonly 被 Refresh 清；free bytes 多计/少计 | 全量状态/文件系统/GC 行断言；fault 注入每个步骤 |
| INV-MM1 多模态/附件（v7.5/v7.7） | user 附件随父物化/effectiveDelivery；tool 输出附件封口；原子组 cut/fork 不切开；recentImageUserTurns 按最终 visible 排名，旧图 marker（不假称可达）+不丢用户组；supportsImages=false；图片预算计入硬门 | 父 excluded 后附件不可见；cut 在 U/A 间应被拒绝；after_item user 不含附件应失败；旧图应保留文本+marker；tool 图片插 calls/outputs 间应失败；无效 workspace path marker 不得声称可读 | 投影块/组边界/marker/预算 breakdown/错误码 |
| INV-RC1 推理绑定（v7.7） | 四项 hash（profile/base/host/priorProjection）全等时回传 opaque；任何变化记录 unbound 并剥离；requiresOpaqueOnToolReplay=true 时返回 BLOCKED_REASONING_UNBOUND（Prepare/Arm/安装预检） | 旧签名/加密思考在切模型/压缩后仍回传应被检测；Anthropic official 扩展思考 tool_use 在 opaque 失效时仍发送应失败；绑定 hash 用错/漏 hostContextFingerprint 应失败 | 三协议请求 golden + meta.binding/重算 hash 断言 |
| INV-SP1 合成前缀/spill（v7.5/v7.7） | base/UI/mode/tool schema 只进 profile，not transcript；hash 变化使 Arm STALE/armed 拒切换；host channels 不双写；`.spill` 计入 usageBytes、Cleanup/ResumeGc 不删、hard 下禁新写；full payload 权威保真 | 同一项目指令同时出现在 synthetic 与 host snapshot 应被检测；profile change 不 STALE 应失败；`.spill` 绕过 hardLimit 应检测；截断版冒充 full payload 应失败 | profile hash/composeBaseContext/存储测量/GC 文件状态 |
| INV-HC1 Host Context（v7.7） | snapshots 单调/最新权威；UpdateHostContext 在 prepared/armed/open tool 时 BLOCKED_HOST_CONTEXT_IN_FLIGHT；不建 item/delivery/不改 head；请求尾部 hostLatestBlock + fingerprint 进 digest；压缩不建 host item；raw/损坏/fork/重启都由 snapshots 渲染；fork 复制 T2 snapshots；预算挤压顺序与 project_instructions 不静默截断 | 旧 v7.6 host items/H_new/H_T2 构造应视为不存在/不合法；UpdateHostContext 在有 open tool batch 时成功应失败；host snapshot 变化后旧 prepared Arm 应 STALE；压缩后最新 host 丢失应失败；project_instructions 被截断却标 truncated=false 应失败 | 请求字节 golden + snapshots 表 + stateDigest + fork/压缩/损坏恢复 |
| INV-RD1 读分页（v7.7） | visible/raw 按 ordinal 分页、timeline 按 group ordinal；thread_version 绑定；ReadPayload 字节分页；archived T1 thread_version 稳定；不混入 fork 其他分支 | 用 history_sequence>lastSequence 的旧实现在向量序反例（M110/H? -> U5/S112）应漏/重；thread_version 变化仍接受旧 cursor 应 STALE_CURSOR；ReadPayload 切多字节 UTF-8 应检测 | 分页 golden 全量拼接 = visible 列表；cursor STALE 测试 |
| Usage-on-response（§4.8） | 任意收到 provider 响应（成功/失败/STALE/容量失败/非 armed/旧 epoch/迟到/partial 流）写 usage_observations+汇总 usage_records；流式 input/final 不丢不双计；完整响应校验失败不安装且写 response_hash/usage | 非 armed/旧 epoch 响应漏 usage 应失败；旧实现 attempt_id PK 覆盖 final 导致丢 completion 应失败；complete=false/截断摘要安装应失败；重复同 hash 不得重复计费 | usage_observations 全事件聚合 = usage_records；attempt/cost/audit |

---

## 3. 确定性模型桩协议（摘要）

请求对象（验证桩接口设计，不锁语言）：
```
ModelScript {
  protocol: 'openai-completions' | 'openai-responses' | 'anthropic-messages'
  responsesByDigest?: Map<string, ScriptedTurn[]>   // 按 request_digest/seq 匹配
  default?: ScriptedTurn
  usage: { prompt, completion, cached?, reasoning? } | null
  failure?: { at:'connect'|'headers'|'stream-mid'|'complete', errorClass, contextOverflow? }
}
ScriptedTurn {
  text?: string
  reasoning?: string
  toolCalls?: {name,argsJson,ordinal}[]
  finishReason?: 'stop'|'length'|'tool_calls'|'aborted'
  stream?: { chunks: string[]; disconnectAfter?: number }
  delayMs?: number
}
```
- 摘要模型与主模型可分别脚本：summaryProfile 有独立 contextWindow/summaryMaxOutput；测试 prefix 选择（软窗口 vs 硬窗口、摘要输出长度）。
- 模型桩必须记录每次实际发送的请求（字节/规范化），作为“不得重复灌入/前缀稳定/预算”反事实证据。

---

## 4. 故障注入断点矩阵（每个持久化阶段）

对每个写事务（Prepare/TURN_PLAN/Arm/CompleteAttempt/RecordCompactionResult/FailAttempt/CancelRun/ResolveDeliveryUnknown/AcceptInput/ExcludeInput/RecordToolResult/BeginToolExecution/RecoverStore/ForkThread/CleanupOldCheckpoints/ResumeGc/RefreshStorageStatus/EraseConversation/SetProfile）：

1. reduce/幂等检查之后、SQL ops 之前崩溃 → 无任何业务变化；
2. SQL ops 执行中/部分行写入但未 commit → 回滚，重开无痕（用真实事务或适配器模拟）；
3. commit 完成但响应丢失（CommitUnknown）→ 重开查 ledger → postDigest 相同 → 返回等价结果；不重发网络/工具；
4. commit 完成、响应丢失且为非幂等外部动作（StartToolCalls/SendRequest 首次 effects 未派发）→ CommitUnknown 不自动重发；恢复路径按 RecoverStore/abandoned 安全封口；正常提交则 effects 恰好一次；
5. commit 后 effects 派发前崩溃 → deriveSafeEffects 仅补安全 UI/Sampling/GC，不重放 SendRequest/StartToolCalls；
6. RecoverStore 自身 commit 未知/崩溃/重复调用 → ledger 查重幂等，recovery_runs 不重复；
7. GC 各阶段：Cleanup commit 前/后；unlink 前/后；GC 小事务 commit 前/后/响应丢失；ENOENT；权限失败；corruption readonly 下禁删；
8. WAL/SQLite 错误码注入：SQLITE_BUSY/14800024/14800048/14800047/14800011/句柄失效，重开/重试/no silent damage；
9. 进程在任意时刻被杀/重启（模拟“进程死亡点”注入）→ 重启后重放重建，状态等于最近 committed 点（除恢复保守裁决）。

每个注入点必须有“前置状态 → 注入 → 预期提交/回滚/恢复后状态 → 审计证据”的四元组；未覆盖断点按 bug 记录。

---

## 5. 并发/交错与状态空间

- **确定性调度**：所有外部输入/模型响应/工具结果/取消/回执进入 actor 队列，记录 `(cmd, actorEpoch, txnId)` 顺序；用固定种子生成交错序列，回放失败的种子。
- **关键交错（必须显式用例）**：
  1. compaction(prepared)→ 用户插话 AcceptInput → compaction(armed/RecordCompactionResult) → 安装 projectedTokens 重算/new_input_capacity；
  2. compaction(prepared/armed) 与 ExcludeInput/Pin/SaveNote 互斥（BLOCKED_COMPACTION_IN_FLIGHT）；
  3. RecordToolResult 封口提交与 CommitUnknown、CancelRun 竞争；迟到 provider result 与 ResolveToolOutcome；
  4. armed turn 响应超时/FailAttempt unknown 与用户 CancelRun/Resolve/新输入；
  5. ForkThread 与 active_run/prepared/armed/unknown/open tool/compaction in-flight 竞争（必须 BLOCKED_FORK_IN_FLIGHT）；
  6. 旧 epoch/旧 generation 的命令晚到/旧运行结果（STALE，不写）；
  7. 同一 clientMessageId 重试/并发（幂等 replayed effects=[]）；同一 txnId 重试；
  8. CleanupOldCheckpoints 与 ResumeGc/RefreshStorageStatus/接受输入并发（单 actor 串行语义）；
  9. profile/model/protocol 切换与 prepared/armed attempt 竞争（STALE_PLAN/拒绝切换）。
- **模型检查（可选但优先）**：把状态机抽象为小域（2 threads、3 items、2 attempts、2 batches）做穷举/随机 walk，断言 INV 全部成立；任何反例生成最小复现脚本。

---

## 6. 长程仿真与语义 Oracle

### 6.1 长程场景脚本（>=300 步，确定性）
- 阶段：初始目标/任务分解 → 读文件/验证 → 写文件/工具失败重试 → 用户插话修改约束 → 手动 /compact（运行中）→ 工具封口后压缩 → 模型/协议切换（Completions→Responses→Anthropic）→ 进程重启（多个断点）→ 取消/重试/unknown 裁决 → fork 编辑/重生成 → 多轮自动压缩（≥5 次 checkpoint 滚动）→ 工具输出超长/.spill → 图片/附件（若 v7.5 纳入）→ 存储 soft/hard/清理/恢复；
- 每一步断言：不变量 + 当前窗口预算 ≤ hardWindow；测试断言不静默丢 pending/excluded 语义、不重复投递、不丢未回答工具输出。

### 6.2 Work-memory Oracle（独立于内核的“标准答案”）
为脚本构造“任务世界事实台账”（外部 ground truth）：
- 当前目标；硬约束（显式 pinned 的原文/来源）；已作决策及原因；关键发现/证据（精确引用）；实际产物路径+hash（经真实文件系统验证）；剩余步骤/下一步依赖；失败尝试；已修改文件；验证结果；
- 每个任务步骤在 ground truth 与模型实际可见上下文（`projectVisible` + M/summary/raw_tail）之间做覆盖检查：
  - **硬约束**：每个显式 pinned 约束的文本/引用必须在模型可见 context 中（M_new/ M_T2 / raw 指针/ verbatim）；
  - **用户原文**：最近/保留用户消息的精确引用；未验证问题不得因换页消失；
  - **决策/发现/失败/下一步**：取决于 working_note 路径；因此单独有 6.3 的 no-note oracle；
  - **产物/验证结果**：一旦 v1 的 verified_* 默认空，Oracle 只能验证“可恢复证据（原始工具输出/文件仍在）+ 模型可见 context 中引用的完整性”，不能声称 verified_fact 自动生成。
- 评分不是单一“摘要像不像”，而是**可回答性检查**：从模型可见上下文构造查询，验证是否能找到标准答案（精确来源/引用 id），并记录每类 token 占比。

### 6.3 240+ 步“不写 working_note”的 Gold Oracle（核心风险）
- 模型桩配置为**从不调用 save_note**（也不 pin 额外 fact），执行 300 步含多次压缩；
- 在每次压缩后检查 ground truth 的以下项是否仍可回答/保留在模型可见窗口/摘要中：失败尝试、已修改文件、验证结果、下一步依赖、未验证问题；
- 预期：v7.4 设计下这些只能靠 free-text summary + raw_tail/R_user 保留，**很可能不满足**；测试结果必须如实记录为失败（不得调宽 Oracle/改评分器）。若失败，触发架构修订（host 侧强制抽取/plan/自动记录机制），不得靠提示词“模型应该写 note”替代证明。
- 该 oracle 的通过与否直接决定开工：**未通过前不能声称语义完整**。

### 6.4 协议切换 Golden
- 同一脚本在 Completions/Responses/Anthropic 三种协议下运行；校验每种协议请求体（system/developer/tool schema 不混入历史；tool calls/output 配对与顺序；reasoning/signature 规则；工具结果截断）；
- 切换协议/模型窗口后：`profile_hash/projection_fingerprint/request_digest` 变化；prepared→STALE；armed→拒绝切换；旧 checkpoint 文本可复用但按新 profile 重投影/估算；必要时新压缩；
- 前缀稳定：在同一 profile 的连续两步之间，历史前缀字节应保持不变（除压缩安装那一跳），并记录 cache 命中假设/失效原因。

---

## 7. 成本/Token 校准与反事实

- **离线校准**：收集/使用经允许的真实 provider usage 样本（不伪造），拟合 `est_v1` 偏差；记录不同模型/协议/内容类型（中文/代码/图片/工具 JSON）的偏差与安全余量；验证 `threshold/hardWindow/safety` 在 32k/64k/128k/1M 窗口与 maxOut 4k/8k/16k 下不出现 `threshold==hardWindow`/无 grace（除显式配置 limit≥hard）/无法压缩。
- **在线账本对账**：每次调用 `usage_records` 与该次 provider 响应一致；`cost_micros` 按 `price_book` 重算；缺失 usage 不填假数。
- **预算 breakdown**：每次投影输出 `system/tools/handoff(M+S)/raw_tail/R_user/pending/overhead` token 估算；压缩安装记录 before/after breakdown、retained/dropped/evicted/incomplete。
- **成本反事实**：同一确定性任务脚本跑 A（无压缩/固定截断基线）vs B（v7 内核）；记录总 prompt tokens、调用数、压缩次数、实际完成步骤数/质量 Oracle；输出“每成功步骤 token 成本/压缩收益/缓存命中变化”，而不是只报省了多少钱。
- 在真实数据不足时，结果标 `calibration_status=uncalibrated`，不能宣称成本可控。

---

## 8. 性能与资源基准

- stateDigest O(N) 每 commit 开销：N=100/1k/10k items 的耗时、P95；大历史稳定。
- commit/Prepare/RecordCompactionResult/Arm 延迟 P50/P95；单事务行数/字节上限遵守情况。
- 存储曲线：300 步仿真后的 DB/WAL/SHM/external/备份大小、旧 checkpoint GC 后释放量（账面 vs 实际磁盘）。
- 模型可见窗口 token/字符分布、工具输出占比、重复灌入率；cache 前缀稳定率。
- 真机：冷启动/恢复时间、后台冻结/唤醒、多会话、多 Ability/lease（若 v1 范围）。

---

## 9. 真机 RDB 探针（research/29 T 清单；开工前必须通过）

在 HarmonyOS 真机/可用模拟器执行并记录设备型号、OS/SQLite 版本、结果：
1. 设备 SQLite 版本、WAL-reset bug 区间（3.7–3.51.2）与修复（3.51.3）确认；
2. commit 返回后强杀/掉电持久性（WAL/FULL 默认、SYNC 行为）；未提交回滚；
3. 2MB/8MB 单行/字符串边界、512MB WAL 上限、100 页 checkpoint；
4. 错误码/行为：14800024/14800048/14800047/14800011、SQLITE_BUSY/2s、4 事务对象限制；
5. DDL-in-tx/user_version、execute 白名单（无 SELECT/VACUUM）、外键 OFF、多语句行为；
6. 每会话自定义加密/key 销毁（HUKS/Asset）、数据库/WAL/SHM/备份/external 擦除与崩溃续作；
7. 句柄失效恢复、重开/ledger 查询/CommitUnknown 流程真实可行；
8. ResultSet 立即 close、5000 行分页、内存/CPU；
9. 性能 P50/P95/P99：打开/事务/Prepare/安装/恢复/GC/清理；
10. 后台冻结/多 Ability/单实例 lease 探测与处理。
当前证据：`hdc.exe` 绝对路径存在但 `list targets` 返回 `[Empty]`；无设备结果，该项未通过。

## 9b. v7.8 新增反例回归要求（来自 red-team 65）

- hostLatestBlock 在 baseContext 后、visibleHistory 前：验证同一条 reasoning 在生成与下一请求回放时四项 binding 全等、host 更新后失效并按协议处理（含官方 Anthropic requiresOpaqueOnToolReplay 返回 BLOCKED_REASONING_UNBOUND）；host snapshot payload 通过 payload_refs 保护，Cleanup/ResumeGc 不使其 MISSING。
- 旧 §4.5.2 清理回归：静态检查/文档 grep 不含旧 prefixProjectionHash/currentBindingPrefixHash；唯一公式 §4.5.2。
- 组原子：after_item user 含全部 attachments；before_item user 排除整组；after_item 最后 output 含该批全部 tool attachments；cutIndex 不切开 U/A、output/attachment、工具批；tool image 经 RecordToolResult 封口创建，aborted/unknown 不建附件。
- 投影预算：hostLatestBlock 进入 windowEstimate/projectedTokens/Arm/安装 precheck；host block 若导致超硬窗应 BLOCKED_CONTEXT_CAPACITY，不截断 host。
- ReadItemsPage visible/raw ordinal+thread_version（含 item_delivery hash）分页：ExcludeInput/abandon 后旧 cursor STALE；全量拼接等于 visible 列表；ReadTimeline group ordinal 方向验证。
- usage_observations：ObserveUsage 流式 partial（message_start 输入）→ provider_final 合并重算一次；重复 rawUsageHash 幂等；RecordCompactionResult complete=false/非 stop/toolCalls/超长/STALE/容量失败均不得安装，但必须持久化 response_hash 与 usage；同响应重复调用 replayed 不重复计费；prepared/非 armed 迟到响应 only usage+event。
- `.spill` 计入 storage usageBytes：500MB .spill 触发 soft/hard；Cleanup/ResumeGc 不删 .spill；hardLimit 下工具新写拒绝并 fullPayloadOmittedByStorage 审计。


## 9c. v7.9 新增反例回归（来自 red-team 66）
- 单实例绑定/不变量：INV-RC1 不含旧两项比较/“剥离后工具可用”句；旧 4.5.2 不存在。
- CompleteAttempt/FailAttempt 批 usageObservations 与单 usage 等价且同 rawUsageHash 幂等；complete=false 不写完成历史但仍入账；FailAttempt 无单 usage 但有 observations 时也不漏。
- windowEstimate 单次加总：baseBlocks+hostBlock+historyBlocks+pending 各计一次；构造 base6k/host3k/visible15k/pending1k 场景断言 total=25k 不重复；projectVisible 只返回 historyBlocks；projectedTokens 复用 estimateProjection。
- BLOCKED_REASONING_UNBOUND/PROJECTION_UNAVAILABLE：Prepare/Arm/Record/UpdateHost/Fork 全入口返回/失败分支一致；Arm 保持 prepared 不发请求；Record 已收响应→failed_validation(error_code)+response_hash+usage；UpdateHost/Fork 不写状态。
- RecordToolResult staging：call1 图片完成、call2 仍 executing 时崩溃→恢复后封口从 tool_attachment_staging 重建 attachment；aborted/unknown 无附件；storage_pressure soft 与 hard/readonly 下省略 external 只写 `attachmentOmittedByStorage=true` mark/文本，无 staging/item，`fullPayloadOmittedByStorage` 仅文本 full payload。


## 9d. v7.10 新增反例回归（来自 red-team 67）
- staging 保护：call1 tool image 完成但 batch open（call2 executing）→CleanupOldCheckpoints/ResumeGc 不得删其 external payload（payload_refs owner_table='tool_attachment_staging'）；随后 call2 完成或取消封口可重建 attachment 并读取成功；aborted/unknown 不消费 staging/不建附件。
- sealToolBatch 多路径：RecordToolResult、CancelRun、ResolveToolOutcome（success/failure/abandoned）、RecoverStore、Cancel→Resolve、RecoverStore→Resolve、多 completed calls 带 tool images 时封口结果一致（outputs+attachments 按 ordinal，staging consumed_txn，幂等不再建）；重复封口无重复。
- 幂等先于 observations：同 response_hash 重试携带新 usageObservations/usage 不得再入账；同 rawUsageHash 跨入口幂等；partial 在 final 之后不覆盖；RecordCompactionResult STALE/容量失败/非 armed/迟到分支 usage/response_hash 持久化。
- stateDigest 含 tool_attachment_staging（consumed 布尔）；旧 v7_state_digest_4 固定向量测试。


## 9e. 红队 68 后状态（v7.10/v7.11）
- v7.10 经 red-team 68 复核：P0=0、非门禁技术性 P1=0；仅剩 §11 门禁 P1。v7.11 仅 P2 字段/重复文本清理（FailAttempt responseHash、usage_observations.ignored_partial、RecordCompaction 幂等唯一顺序、sealToolBatch 旧句、工具 sha256 必需等）。
- 后续任何验证实施前必须补齐 §11 门禁的用户裁决与真机/真实数据；本文件仍为只设计、不建代码。


## 9f. v7.12 摘要契约与 Codex 测试补齐（research/69）

- **SummaryContract 校验用例**：缺/多 BEGIN/END、END 后有多余文本、fenced code 包裹、section 缺失/重复/乱序、section 只有空白、非允许占位、引用不存在 `[item:id]`/`[fact:id]`、findings 无任何 evidence marker、artifacts 含绝对路径/`..`、output 估算 > summaryMaxOutputTokens、`finishReason=length` 截断、toolCalls 非空——全部必须 invalid 且不安装、持久化 response_hash/raw payload/usage/events，旧历史/facts/flags 不变；同 response_hash 重复→replayed 不重复计费；新 attempt 由新 Prepare 生成且 compactions_in_run 受限；`lastSummaryValidationErrors` 出现在重试 prompt 但 plan/items 不变。
- **schema/审计**：checkpoint summary_format/summary_sections_json/summary_raw_payload_id 写入且 stateDigest 含之；summary_raw_payload 可从 payload store 读取；旧 checkpoint（无 summary_format）不得出现在 v7 全新库测试；summary markers 只在 raw payload；S_new 不含 markers 只含规范 sections。
- **Codex 测试补充到矩阵**（research/69 §2）：compaction 失败/重启保留 history+usage；连续两次压缩/压缩→resume→fork 保留历史视图；切小窗口模型/恢复触发压缩与 hash 变更、失败回退；压缩中中断网络保留 prompt；多轮 auto compact limit；加密/未报告 reasoning token 预算；global/project instructions 在压缩/切模型/恢复后刷新；`manual_compact_twice_preserves_latest_user_messages` 映射 R_user/raw_tail 连续压缩。
- **差异确认**：Codex 会截断超长用户消息，v7 不截断（需产品确认）；Codex 无 pre/post-compaction hooks，v7 v1 不做 hooks。
- **execution_digest 提案（research/70）**：若采纳，测试 240+ no-note Oracle、失败/中止/产物/验证台账的派生/预算/截断 incomplete/fork/恢复；目前仅提案，未进 v7 契约。


## 9g. v7.13 摘要契约修订回归（来自 red-team 71）
- 全空摘要回归：goal=none 必须 invalid；next_steps=none invalid；next_steps=task complete 但 decisions/findings/artifacts 均 none 必须 invalid；其他节 none 白名单允许但不得全空。
- 引用 universe：旧 summary 含已压缩掉/退休引用的重写/拒绝；[fact:old] 在 retired/fork 改号后必须解析到新 active id；pinned source 在 raw_tail 时 `[item:<source>]` 通过 constraints 校验并能引用；constraints 漏任一 active pinned→missing_pinned_ref。
- 路径/行语法：file/artifact relpath 绝对路径/反斜杠/盘符/`..`/空段/超 512/换行/`]` 均 invalid；findings/artifacts/references 行缺 marker invalid；code fence invalid；CRLF/尾空白/空行规范化确定；raw markers vs summaryText/S_new 单一公式。
- 预算/大小/hint：summaryMaxOutputTokens<512 或 effectiveSummaryMaxOutput 超 8192 下限/上限处理；raw/summaryText/sections>256KiB invalid；重试 hint 进入 plan_json/planHash/request_digest/summaryPromptEstimate；hint 超窗省略或 BLOCKED；不悄悄添加 prompt；compactions_in_run/idle manual 计数语义与无自动循环。
- fork 三列：继承复制 summary_format/sections/raw payload id 并写 payload_refs（T2 checkpoint）；raw 派生三列 NULL；stateDigest v5 确定。
- Cleanup 闭包：checkpoint summary_raw_payload_id、失败 attempt response_payload_id、S_new payload 的 payload_refs 保护后 Cleanup/ResumeGc 不 MISSING；ReadAuditCompaction 可读 raw/sections/validation errors。
- 错误码枚举：summary_contract_invalid:<firstCode> 进入 Record error_code；STALE 优先于契约 invalid；firstCode 顺序按 §3.6.2；重放同 response_hash 不重复 usage。


## 9h. v7.14 摘要契约第二轮回归（来自 red-team 72）
- 近空绕过：goal/next_steps 写 `- none observed.`/`[unverified]`/`.`/`-`/`ok` 均必须 invalid；task complete 时 decisions/findings/artifacts 仅 `[unverified]`/`-` 必须 invalid；合法无 findings 的 `- none observed` 不得被 step6 marker 规则误拒（none 行豁免 marker 检查）；non-canonical none（带句点）→placeholder_not_allowed；canonical none 与其他内容混用 invalid。
- 单一输出变量：`summaryMaxOutputTokens(plan)=min(profile ??8192, floor(0.15*window), 8192)`；profile 131072/1M→8192；profile 200→BLOCKED_SUMMARY_WINDOW；32k/8192→4800；checkpoint/Arm/Record/§4.8 全部同值；动态 `minSummaryOutputTokens=512+requiredPinnedRefTokens`，32 pinned 长 id 场景按计算下限阻断或要求更大输出。
- hint 闭合：hint 来源仅同 base_checkpoint/generation/head 的最新 failed_validation summary_contract_invalid attempt；有 hint 先算 `summaryPromptEstimate`（含 hint+alias）与 maxOutput；放不下则确定性省略 hint 重算，再放不下→BLOCKED_SUMMARY_WINDOW；plan_json/planHash/request_digest 覆盖 hint/alias 差异；同一输入只有一种选择。
- factAliasMap：supersede f1→f2、fork 多跳 f1→f2→f3、fork 后再 supersede 等场景 prompt 给出 old→active 映射；模型写 active id 通过、写旧 id 拒绝、alias null 必须省略/`[unverified]`；`fact_events('superseded', fact_id=new, related_fact_id=old)` 方向正确。
- facts 冻结/驱逐：compaction prepared/armed 时任何 fact 创建/修改（含 host verified facts）都 BLOCKED；Record 前 active fact ids 集须等于 plan.memoryFactIds（变则 STALE）；安装预检禁止驱逐 summaryText 引用的 citedFactIds；驱逐其他 facts 后仍超→failed_validation(summary_fact_evicted/capacity) 不安装。
- 错误码/顺序：`too_long`（输出 est > plan.summaryMaxOutputTokens）在 validator 之前，不归 summary_contract_invalid；validator 只返回结构/引用/字节 `too_large`；STALE 先于 complete/contract；raw payload payload_refs 生命周期/Cleanup 删除 checkpoint refs 但保留 attempt refs/items refs；ReadAuditCompaction 可读失败完整 reasons/summary 字段。


## 9i. v7.15 摘要契约第三轮回归（来自 red-team 73）
- §3.1 COMPACTION_REQUEST 恢复：编号 1..4 完整；attempt/plan/profile_hash/projection_fingerprint/request_digest/compactions_in_run/promptSpec 重建均可执行；无悬空引用。
- 单一输出公式：profile 9000/1M 场景 plan.summaryMaxOutputTokens=8192（硬帽生效，est=8500 输出→too_long 不得绕过）；profile 200→BLOCKED_SUMMARY_WINDOW(contract_min)；32k→4800；§3.2/3.3/3.4/3.6/4.8/checkpoint 同值。
- 纯 marker 合法行：references 全 `- [item:id]`/`- [fact:id]`/`- [artifact:path]` 通过；findings `- [item:it_1]` 通过；constraints 纯 pinned `[fact:id]` 通过；`[unverified]` 仅行为合法 evidence 但不算 task-complete 实质依据。
- 近空绕过：goal `1234`/`test`/`abcd`/`[unverified]`/`[foobar]`/`- none observed.` 全部 invalid；next_steps `test`/纯数字 invalid；`- task complete` 被正确识别（去 bullet 后比较 `task complete`），此时 decisions/findings/artifacts 需真实依据（纯 `[unverified]`/纯 none 不算）。
- factAlias：supersede f1→f2、多跳 fork f1→f2→f3、fork 后 supersede、old 仍 active(identity)、old 退休(null) 场景 prompt 给 old→current/NONE；alias 超过 256→factAliasTruncated=true 且未列旧 id 不可引用；validator 只允许 plan.memoryFactIds。
- plan facts：activeFactIds（全部 active 冻结，Record STALE 要求当前集相等）vs memoryFactIds（预算内 projected/允许引用）分离；evictedPlannedFactIds 安装成功时退休 fact_events；citedFactIds 禁止驱逐；若额外容量驱逐未引用 facts 仍超→failed_validation 不安装；安装后 M_new 包含全部 citedFactIds；无 dangling fact 引用。
- hint 单一来源/UTF8 hash/确定性省略 summaryCorrectionOmitted；同一输入只有一种 plan/prompt/预算结果。


---

## 10. 验收/再开工判据（证据门控，不可由自评替代）

要声称“有开工自信”，至少同时满足：
1. **设计门**：v7.x 红队审查无未关闭的非门禁 P0/P1；§11 产品裁决项由用户明确拍板或明确接受风险/范围；
2. **执行门**：上述不变量负向用例全部能被测试捕获；故障注入断点矩阵全部有自动化用例；连续压缩/300 步长程仿真/协议切换 golden/并发交错（模型检查或确定性种子）通过且无静默降级；
3. **语义门**：6.2/6.3 Oracle 通过（特别 240+ 不写 note 的 oracle 必须有明确通过/失败结论；若失败需架构修订后再验）；
4. **成本门**：真实/允许的 provider usage 校准完成，预算/账本对账与反事实数据齐全；
5. **真机门**：第 9 节 T 清单在目标设备通过并归档；
6. **治理门**：测试代码、Oracle、验证器与生产实现职责分离（不能自己改评分器）；失败用例固化为回归；全部证据可复跑/可审计。

任何一项未满足 → 不开工；本设计不授权创建验证代码目录；需用户明确许可后从“验证工程 L1 + 确定性模型桩”开始实施，生产内核实现仍后置。

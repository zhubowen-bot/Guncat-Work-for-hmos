# v8 上下文内核实现现状与交接（design/35）

状态日期：2026-12-31。分支 `refactor/context-engineering`。本文件记录**已落地实现、已证明不变量、已知缺陷/取舍与下一步**，供后续接手者直接继续，不需要重读全部调研。

## 1. 架构现状

内核生产代码位于 `entry/src/main/ets/context/`（纯 ArkTS 兼容 TS，除 `.ets` 适配器）：

| 模块 | 职责 |
| --- | --- |
| `ContextTypes.ts` | 会话状态、线程、item、checkpoint、附件/绑定、输入/投递、attempt、工具批、预算账本、压缩记录、显式钉住约束、事件/失效记录 |
| `ContextJson.ts` | canonical JSON（稳定排序键） |
| `ContextProjection.ts` | profileHash/endpointKey/bindingKey；`composeFrame` 纯请求帧组合；`buildRequestFrame` 缓存前缀守卫；lineage raw path + effective delivery；附件媒体块（file_id/url/base64_fallback） |
| `ContextSummary.ts` | 自由文本摘要基本闸门（complete/finishReason/无工具/非空/输出预算）；固定 1M 硬上限/850k 阈值；`BudgetLedger` 保守校准；`SummaryInputTrim` 摘要输入溢出裁剪策略 |
| `ContextStateOps.ts` | 追加消息/工具调用/输出/附件/绑定；host 快照变化才尾部追加；压缩安装（保留 active 显式钉住约束渲染、归档原始 item、8 个检查点保留、单调 seq） |
| `ContextDeliveryOps.ts` | 输入队列（accepted → materialized/cancelled）、item_delivery（pending/sampled/excluded）、附件跟随父消息 |
| `ContextDigest.ts` | 确定性状态摘要 v2（item 内容摘要缓存，仅新/变更 item 重新哈希） |
| `ContextFork.ts` | ForkThread-only：T1 封存只读、T2 派生 checkpoint 共享前缀、无未来分支泄漏 |
| `ContextKernel.ts` | 回合 `prepareTurn→armAttempt→completeTurn`、工具批 `begin/record/abort/seal`、两阶段压缩 `requestCompaction→arm→recordCompactionResult`、失败释放、重启恢复、预算账本、压缩审计 |
| `ContextSqlStore.ts` | 通用 SQL 驱动层：schema、事务提交/加载、`txn_ledger`、归档 append-only `archived_items`、显式 purge、增量写入（items 新/变更、attempts/tool_batches/budget dirty、usage/events/invalidations/compaction 追加） |
| `ContextActor.ts` | 单写者事务命令封装：ledger 幂等/replay、提交异常对账、失败回滚重载、256MB hard 只读门控、损坏/重启恢复 |
| `ContextRdbDriver.ets` | HarmonyOS `relationalStore` 适配（同步 API，已通过真实 ArkTS 编译，未真机运行） |
| `ContextConversationHost.ets` | 每会话宿主：RDB+actor+session service、幂等旧历史导入、二进制附件文件存储、端点重绑、存储报告、显式归档清理、host 快照去重、LoopMessage 投影重建 |
| `ContextSessionService.ts` | 生产命令入口（每条命令走 actor 事务）：初始化、输入、prepare/arm/complete、工具、压缩安装、profile 同步、旧历史导入、附件绑定、钉住/取消、归档清理关联、重启恢复、frame 查询 |
| `ContextLoopProjection.ts` | 内核可见历史 → 协议中立消息（reasoning/签名/reasoningItems、调用+输出按 callUid 配对、附件模式、受保护上下文） |
| `service/ContextLoopBridge.ts` | 协议中立消息 → 现有 `LoopMessage[]`；摘要输入溢出裁剪包装（保护 pinned/summary/host 聚合） |
| `service/ContextProfileFactory.ts` | 从 `ApiConfig`、静态系统提示、工具面哈希构造 `ContextProfile` |

活跃调用链：`ChatViewModel.executeWorkLoopDriver` 只通过 `ContextConversationHost` 构建模型历史与落库；旧非驱动循环、旧 `compactWorkHistoryIfNeeded`/`pruneOldToolResults`/`buildWorkLoopMessages`/`dropThinkingSignatures`/`workHistoryOverBudget` 已删除；`AgentLoopService` 旧六节 `summarizeHistory` 已删除。`conv.messages`/`conv.contextState` 仅保留为 UI 展示与兼容 usage 锚点。

## 2. 关键不变量（测试锁定）

1. **缓存前缀**：相邻请求 framed bytes 只能尾部追加；非追加变化必须有显式失效记录（`compaction` / `profile_change`）或 pending invalidation；重启/重开 actor 后 frame 逐字节一致；原地改历史直接 `CACHE_PREFIX_BROKEN`。
2. **Files API/附件**：首请求前按 endpointKey 绑定且不可变；DeepSeek 官方上传一次拿 file_id 复用；URL 直传；失败/不支持固定 `base64_fallback`；DB/transcript 不存 base64；工具图跟随其 `function_call_output`；无 recent-3 图片裁剪。
3. **端点/协议切换**：同 endpointKey 换模型复用绑定；换端点缺绑定显式失败；host `ensureEndpointBindings` 以 URL 复用或附件文件存储二进制重传/兜底；旧 `file_id` 无二进制会明确 `ATTACHMENT_REBIND_BINARY_MISSING`。
4. **压缩**：自由文本摘要只做基本闸门；失败/取消/校验拒绝不改历史；安装后只保留当前+最近 7 个检查点（8 个）；压缩安装自动渲染 active 显式钉住约束；摘要请求溢出只对输入副本按 20% 丢最旧非受保护消息（最多 8 轮）；记录 `droppedSummaryMessages`。
5. **输入/并发**：accepted 输入跨工具批/压缩在途保留，压缩不丢失；压缩候选/回合计划在历史被并发修改后 `STALE_PLAN` 拒绝；晚到工具结果/重复 arm/重复压缩安装拒绝；重复恢复幂等；程序重启后未完成 attempt 放弃、未封口工具批按 completed 保结果/其余标 unknown 并封口。
6. **预算与审计**：固定 1M/850k；最近 provider usage 保守校准（低估按比例上调、上限 4x，绝不高估式压低）；attempt 级预算账本；每次压缩安装/拒绝都有 `CompactionRecord`（前后估算、节省、模型、prompt/completion、摘要字符、耗时、触发器、丢弃数、拒绝码）与事件。
7. **存储与证据（按会话）**：默认 256MB 上限、90% 软警告、hard 只读（当前为每会话内核状态 + 该会话附件目录的配额，非全 App 跨会话汇总；全 App 配额需要后续跨会话汇总）（拒绝新 turn/input/导入/fork，允许压缩/恢复/在途封口/unpin）；原始 item 压缩时移入 append-only `archived_items`（不自动删除）；显式 purge 保留最新 N 并维护计数/字节/单调 `archivedSeqMax`；旧检查点元数据裁剪但证据仍可检索。
8. **事务**：每条命令单事务；逐语句 SQL 故障注入（压缩安装全部 30+ 写语句）均完整回滚、无 ledger/归档/检查点泄漏，重试同 txn 与参考执行逐字节一致；提交成功但响应丢失从 ledger 对账恢复。

## 3. 用户界面/命令

- `/storage`：对话框展示存储占用/软硬阈值、活跃/归档/检查点、压缩安装拒绝计数、最近最多 6 条压缩明细（前后 tokens、节省、摘要输入输出、耗时、模型、丢弃数、拒绝码）与 active 钉住项列表。
- `/purge-archive` 预览（对话框，明确不可恢复但保留上下文/检查点/钉住），`/purge-archive-confirm` 显式确认清空归档并报告释放与存储状态；执行中拒绝。
- 工作/交互任务卡：用户消息“钉住/已钉住”按钮，调用内核 `pinItem/unpinItem`（sourceKind `user_message`，sourceMessageId=消息 id，文本=消息正文）。
- `ask_user_question` 展开工具行：按钮文案根据内核 active pin 动态显示“钉住回答”/“已钉住（点击取消）”（通过 `WorkTurnView.pinnedAskKeys` + `ChatViewModel.pinnedAskAnswerKeys()`），以 `ask_user_question` 来源钉住/取消钉住工具回答文本，toast 反馈结果。

## 4. 验证入口（无真机依赖）

一键回归（端口化生产纯逻辑 + 14 个内核/系统测试 + harness setup/core + 真实 ArkTS/HAP 构建）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/context-kernel-check.ps1
```

独立内核/系统验证在 `test/context-kernel-v8/`（单个验证文件也可直接运行）：

```bash
"C:/Program Files/nodejs/node.exe" test/context-kernel-v8/port-production.mjs
for f in test/context-kernel-v8/cache-prefix.test.mjs \
  test/context-kernel-v8/files-api.test.mjs \
  test/context-kernel-v8/summary-budget-fault.test.mjs \
  test/context-kernel-v8/production-core.test.mjs \
  test/context-kernel-v8/legacy-ingest.test.mjs \
  test/context-kernel-v8/sql-persistence.test.mjs \
  test/context-kernel-v8/live-sync.test.mjs \
  test/context-kernel-v8/long-run.test.mjs \
  test/context-kernel-v8/storage-archive.test.mjs \
  test/context-kernel-v8/adversarial-fault.test.mjs \
  test/context-kernel-v8/protocol-switch.test.mjs \
  test/context-kernel-v8/fuzz-random.test.mjs \
  test/context-kernel-v8/fuzz-attachments.test.mjs \
  test/context-kernel-v8/protocol-golden.test.mjs; do "C:/Program Files/nodejs/node.exe" "$f"; done
```

当前一键脚本实测通过（42/42 内核/系统测试 + harness 1084/0 + BUILD SUCCESSFUL）（包含 300 步长程仿真、逐语句故障注入、协议端点切换、附件/清理多 seed fuzz、真实协议桥接+构造黄金测试）。仓库 harness `test/guncat-harness/test-core.mjs` 为 **1084/0**；真实构建 `powershell -ExecutionPolicy Bypass -File tools/build-check.ps1` → `BUILD SUCCESSFUL`。最新验证报告见 `test/context-kernel-v8/validation-report.md` 与 `last-run.log`。

## 5. 已知 Caveat / 未完成

- **Anthropic 相邻同角色合并**：`buildAnthropicBody` 会把相邻 user 消息合并（强制角色交替兼容）。新增 user 尾块（host 快照/插话/提醒）紧邻已有 user 消息时，合并后旧内容作为 token/块前缀仍保留、更早消息完全一致，但 JSON 字节末尾封闭符变化；落在最后合并消息上的**字节级**缓存断点不命中，更早断点有效。Completions/Responses 无此问题。是否需要改协议适配需产品/缓存取舍决策。
- **后续阶段（非本初稿范围）**：真机/模拟器运行、视觉/手势验收、RDB 实机性能由后续负责；本阶段交付初稿实现 + 真实 ArkTS 编译 + 确定性内核/协议/故障/协议体验证。
- **旧 usage anchor**：`conv.contextState.usage` 仍由 `recordWorkUsage` 写入供 UI/兼容；旧压缩遥测路径（`appendCompactionTelemetry` 等）已删，`ContextCompression/ContextCheckpoint` 旧文件保留作资料但活跃路径不再调用。
- **归档与附件清理**：附件二进制按会话隔离存储（`filesDir/context_attachments/<safeConvId>/<sha256>.bin`）；显式 purge 会在清 SQL 归档证据后删除本会话不再被活跃 item 或剩余归档证据引用的二进制文件，并返回 `removedAttachmentFiles`；`/purge-archive-confirm` 报告含文件数。注意旧版本无落盘数据/无正式发布库，不做旧扁平目录迁移。没有自动附件配额 GC（只有显式 purge 删除），现有 StorageSpacePage 仍针对旧工作区/会话文件。
- **摘要溢出网络重试路径**：`ChatViewModel.kernelCompactIfNeeded` 的重试循环与 `isContextOverflow` 分类只经 ArkTS 编译与纯裁剪策略测试，未用模拟 provider 端到端跑通。
- **Fuzz 规模**：固定种子/2 种子，未在 CI 固化；更多 seed、hard-limit→purge→继续、附件大对象、真机时序未覆盖。
- **ask_user_question 钉住**：按钮已按内核 active pin 显示“已钉住（点击取消）”；工具输出 item 匹配失败时仅按文本+key 钉住。
- **历史兼容**：旧 JSON contextState checkpoint 不再参与模型投影（旧会话原始消息全量导入内核）；旧检查点元数据可能被忽略。

## 6. 下一步（建议顺序）

1. 决策 Anthropic 邻接合并缓存适配策略；如需字节级稳定，评估尾块拆分为独立消息对兼容端点的影响。
2. 全 App 跨会话统一配额汇总（当前 256MB 门控按会话计算），以及清理/配额面板对附件目录的展示。
3. 后续阶段：真机/模拟器验证 `ContextRdbDriver`、事务性能与 UI 视觉/手势验收（本阶段不阻塞交付初稿）。
4. 已固化 `tools/context-kernel-check.ps1` 一键回归（14 个验证文件 + harness + HAP 构建）；后续扩展多 seed fuzz 与摘要溢出端到端桩。
5. 迁移旧 usage anchor/UI 遥测到内核账本后删除旧字段依赖；补独立审计页替代 dialog 长文本。

## 7. 相关文档

- `docs/context-engineering/design/34-v8-decision-aligned-architecture.md`：v8 决策对齐架构（含 INV-CACHE1–4、Files API、自由摘要、固定 1M、fork-only、storage 政策）。
- `docs/context-engineering/research/75-user-decisions-filesapi-cache-evidence.md`、`research/76-existing-vs-v8-architecture-comparison.md`：用户裁决与旧实现取证/保留项。
- `test/context-kernel-v8/validation-report.md`：全部验证结果、故障注入/协议切换/长程仿真发现与 caveat。

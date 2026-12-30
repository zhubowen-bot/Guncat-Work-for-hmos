# 设计 19：双循环收敛与迁移顺序

时间：2026-12-30 UTC
性质：只读源码取证 + 迁移设计；不修改仓库、不构建、不授权编码。
对象：`ChatViewModel.executeWorkLoop/executeWorkLoopDriver/runDriverStep/runStepWithOverflowRetry`、`WorkLoopDriver`、`WorkLoopDriverBridge`、`WorkLoopSimulator`、`Constants.WORK_USE_DRIVER_LOOP`、压缩/持久化路径。

## 1. 结论

当前不是“新旧两个内核”，而是**同一个状态所有权上的两份循环编排**：

- `executeWorkLoop()` 在 `ChatViewModel.ets:3421`，`WORK_USE_DRIVER_LOOP` 为真时直接转 `executeWorkLoopDriver()`（`:3426-3427`）。
- `executeWorkLoopDriver()` 在 `:3925`，通过 `WorkLoopDriverBridge.runWithStep` 把 `runDriverStep` 交给 `WorkLoopDriver.run`。
- 两条路径都先 `buildWorkLoopMessages(conv)`，都对 `conv.messages` 原地 push `turnMsg`，都调用 `persistConversations()` / `runStepWithOverflowRetry()` / `finalizeWorkTurn()`，收尾都 `flushConversations()`。
- 差异主要在 driver 包装、UI continuation、`tailSteerRounds` 补跑、`driver_step` 指标。

因此迁移重点不是“选哪套循环”，而是**把状态所有权和副作用从 ChatViewModel 抽到内核**。双循环收敛只是前置清理，不是最终目标。

## 2. 现状取证

### 2.1 入口与开关

| 位置 | 作用 |
|---|---|
| `Constants.ts:325` | `WORK_USE_DRIVER_LOOP = true` |
| `ChatViewModel.ets:3421` | `executeWorkLoop` 入口 |
| `ChatViewModel.ets:3426` | 开关分流到 driver 版 |
| `ChatViewModel.ets:3925` | `executeWorkLoopDriver` |
| `ChatViewModel.ets:4159` | `runDriverStep` |
| `ChatViewModel.ets:4572` | `runStepWithOverflowRetry` |
| `WorkLoopDriverBridge.ts:17` | `runWithStep` 适配器 |
| `WorkLoopDriver.ts:42` | 纯逻辑循环主体 |
| `WorkLoopSimulator.ts:17` | 测试用纯编排模拟器 |

`executeWorkLoop` 的调用方包括发送、重试、继续等路径（如 `:2589`、`:2756`、`:2994`、`:5651`），都先改 `conv.messages` 再启动循环。

### 2.2 状态所有权

两条路径共享：

- `conv.messages`：UI 历史与真实历史的混合载体；
- 单个 `LoopMessage[] messages`：模型 live window；
- `workSteerQueue`：纯内存 FIFO；
- `isStreaming/runningConvId/abortSignal/streamTarget` 等全局字段；
- `contextState.checkpoint`：压缩投影状态；
- `lastWorkPromptTokens/Chars`：usage 锚点。

`AgentLoopService` 是无状态请求执行器；`StorageManager` 只持有“最新数组引用”；`SessionLogService` 是 fire-and-forget JSONL；`ContextCheckpointLogic.project` 是展示顺序上的覆盖点定位。

### 2.3 持久化不是事务

`persistConversations()` 只是 `StorageManager.saveConversations` 的 800ms 合并写；`flushConversations()` 返回 boolean，不是提交回执。压缩安装当前是“先写 checkpoint + 会话存档，成功再 splice live window，失败回滚 previous checkpoint”，这是现有好语义，应迁成 manifest 事务。

### 2.4 当前缺失

代码中不存在 `sampledThrough`、`InputAccepted`、`InputMaterialized`、`DeliveryUnknown`、`CommitMarker`、journal。`regenerateMessage` 直接改 UI 数组；`generateMessageId` 随机；工具 abort/空结果修复无稳定 namespace。

## 3. 收敛目标

### 3.1 唯一驱动

最终只保留一个生产驱动入口：

```text
ChatViewModel / UI
    -> ContextKernel.command(...)
    -> WorkLoopDriver (唯一生产循环)
        -> PrepareSampling
        -> AgentLoopService (单轮请求执行)
        -> ToolBatchBarrier
        -> RecordModelResponse
```

`WorkLoopSimulator` 只保留为测试 oracle，与 `WorkLoopDriver` 做决策序列等价测试，不承载生产状态。

### 3.2 开关退役

`WORK_USE_DRIVER_LOOP` 只允许作为短期迁移开关。必须同时满足以下条件才可删除：

1. 旧 `executeWorkLoop` 路径已改为薄壳或删除；
2. 双读对照在固定场景下差异为 0，或差异全部归类为已接受的旧缺陷；
3. 生产路径全部经过 `WorkLoopDriver`；
4. 测试不再引用旧路径。

## 4. 分阶段迁移顺序

每阶段必须可回滚到上一稳定构建；旧存档只读兼容；禁止混用被否决方案。

### 阶段 A：冻结双循环，建立差分基线

- 冻结新增循环逻辑；只修正确性缺陷。
- 建立 `WorkLoopSimulator` vs `WorkLoopDriver` 的等价测试基线。
- 给两条生产路径打同一套 trace：step、action、reason、messages hash、tool call/result 顺序。
- 产出：双读对照报告，差异分类。

### 阶段 B：收敛到唯一驱动入口

- `executeWorkLoop` 改为薄壳，直接调用 driver 版；旧循环主体删除或标记不可达。
- UI continuation、`tailSteerRounds` 作为 driver 外层策略保留，但必须通过显式 hook/策略对象，不再复制循环。
- `WORK_USE_DRIVER_LOOP` 变为常量真或删除。
- 删除条件：连续一个验证周期无旧路径差异；无调用方依赖旧路径。

### 阶段 C：引入 JournalSequencer / CommitMarker 单写者

- 所有持久化事实先进入日志；`conv.messages` 和 checkpoint 变为投影。
- `persistConversations/flushConversations` 不再是事实提交点，只保留为迁移期 UI 存档。
- 先让 journal 承载 accepted/response/tool/compaction 事实，再切换读路径。

### 阶段 D：InputAccepted / mailbox / PrepareSampling

- `SteerQueue` 保留 UI 语义，但 accepted 必须持久化。
- 发送路径改为 `AcceptInput` -> `PrepareSampling` -> 请求。
- 现有 `conv.messages` 仍作为 UI 投影，模型窗口从真实历史派生。

### 阶段 E：工具批次屏障

- call 先持久化；执行回执独立提交；封口按 call 顺序入史。
- 现有 `turnMsg.toolCalls` 改为投影；工具结果不再直接拼进 UI 消息后就当事实。

### 阶段 F：checkpoint -> ReplacementManifest

- 现有“先持久化再替换窗口”语义迁成 manifest 事务。
- `ContextCheckpointLogic.project` 的 suffixStartIndex 语义退役，改为真实历史原序派生。

### 阶段 G：WorkingMemory

- 从六节摘要升级到宿主权威 WorkingMemory；模型只提交 delta。
- accepted 未物化硬约束通过 pending directive 投影。

### 阶段 H：rollback/branch/DeliveryUnknown 与旧数据迁移

- 最后引入 DeliveryUnknown、rollback/edit/regenerate/branch。
- 旧 checkpoint 写 `LegacyDeliveryBaselined`，不伪造 InputSampled。

## 5. 双读对照规则

双读只用于迁移验证，不是长期架构。

### 5.1 对照对象

- 旧路径：`conv.messages` + `LoopMessage[]` 投影。
- 新路径：真实历史 + replacement 投影。

### 5.2 差异分类

| 类别 | 处理 |
|---|---|
| 顺序差异（pending/suffix、工具对） | 新路径必须正确；旧路径差异记为已修缺陷 |
| 投递状态差异 | 新路径必须有明确状态；旧路径无状态不视为一致 |
| 内容差异 | 必须是同一 contentRef；否则失败 |
| 预算差异 | 允许估算口径不同，但真实发射对象必须一致 |
| 成本差异 | 记录并解释，不要求相等 |

### 5.3 退出条件

- 固定场景差异为 0；
- 故障注入场景差异全部可解释；
- 生产读路径已切到新内核；
- 旧投影代码进入删除清单。

## 6. 不允许的迁移方式

- 不允许长期保留 `WORK_USE_DRIVER_LOOP` 作为双实现开关。
- 不允许新内核继续以 `conv.messages` 为事实源。
- 不允许用 UI 投影顺序反推真实历史。
- 不允许把 `flushConversations()` 当提交点。
- 不允许在迁移期复活 `pending=seq>sampledThrough`、投影重排、单帧自提交。
- 不允许为了“业务不中断”保留旧格式而牺牲正确性。

## 7. 当前 worktree 候选改动的处置

`b08e26d` 是上一轮 wip checkpoint，包含 16 个已修改文件和 2 个未跟踪文件。评估结论：

- 可保留为迁移期参考：六节摘要契约、完整性校验、遥测字段、CAS/指纹思路、分块日志读取。
- 必须替换：以 `conv.messages` 为事实源、checkpoint 作为压缩真相、随机 message/call ID、无事务回执的持久化、UI 数组式 regenerate。
- 不得作为最终架构验收；后续实现可以覆盖或删除。

## 8. 验证

1. `WorkLoopDriver` vs `WorkLoopSimulator` 决策序列等价。
2. 旧/新投影在固定轨迹上的差异分类报告。
3. 迁移每阶段可回滚构建。
4. 旧存档只读兼容测试；不要求旧格式继续写入。
5. 故障注入：迁移中断、旧 checkpoint 损坏、journal 坏尾、双路径切换。

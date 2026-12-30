# Guncat 上下文工程：现状取证基线

时间：2026-12-30 UTC
性质：只读取证，非实现；用于后续多轮设计与反驳。

## 1. 当前实现不是内核，而是 ViewModel 内的事务补丁

- ChatViewModel.ets 5707 行，承担自动压缩、手动压缩、检查点安装、usage 锚点、安全边界队列、运行所有权、写盘确认与回滚。
- ContextCheckpoint/ContextCompression/CompactionRetention/SteerQueue 是纯逻辑模块，但只提供数据结构与局部算法，不拥有生命周期。
- 状态分布：Conversation.contextState（checkpoint+usage）、ViewModel 私有 lastWorkPromptTokens/Chars、LoopMessage[] 局部变量、StorageManager 静态写队列、SessionLogService JSONL。
- 后果：同一“模型可见上下文”没有单一事实源；实时窗口、重建窗口、落盘候选、日志记录可能各不相同。

## 2. 关键状态与所有权（待逐行核实）

| 状态 | 所有者 | 可变性 | 持久化 | 生命周期 |
|---|---|---|---|---|
| Conversation.messages | Conversation | 可改（编辑/重生成/工具修补） | guncat_conversations.json | 会话 |
| Conversation.contextState.checkpoint | Conversation | 替换/清空 | 同上 | 随会话 |
| contextState.usage | Conversation/VM | 每轮覆盖/清空 | 同上 | 最近成功请求 |
| lastWorkPromptTokens/Chars | ChatViewModel | 每轮覆盖 | 否 | VM/任务 |
| live LoopMessage[] | executeWorkLoop 局部 | 压缩时 splice 替换 | 否 | 单任务 |
| workSteerQueue | ChatViewModel | 入队/drain/clear | 否 | 单任务 |
| activeRun/abortSignal/runningConvId | ChatViewModel | begin/stop | 否 | 单任务 |
| StorageManager pending/latest/writeInFlight | StorageManager 静态 | 合并写 | 文件 | 进程 |
| sessions/<id>.jsonl | SessionLogService | append | 文件 | 会话 |

## 3. 当前压缩主流程（ChatViewModel.compactWorkHistoryIfNeeded）

1. 计算触发；手动/force/自动。
2. 自动路径先 pruneOldToolResults（改写 live LoopMessage[]，且立即 clearWorkUsageAnchor 触发持久化）。
3. 计算 boundaryId/expectedPrefixFingerprint（基于 conv.messages 与旧 checkpoint）。
4. summarizeHistory 在深拷贝 LoopMessage[] 上请求模型；返回 CompactionSummaryResult（不抛异常）。
5. 成功后取 retained（从完整 UI 历史按 sourceMessageId 重新取原文）、构造 rebuilt = [system, summary, retained..., kept...]。
6. rebuilt 超预算时裁 kept 尾部；仍超预算则拒绝。
7. createCheckpoint(CAS expectedPrefixFingerprint) → 写 conv.contextState.checkpoint → usage=null → persistConversations() → flushConversations()。
8. 仅 flush 确认后替换 live LoopMessage[]；否则回滚 checkpoint/usage/锚点并再次 persist+flush。
9. 自动路径若摘要失败，对 live messages 做确定性裁剪并插入说明；手动路径失败不裁剪。

## 4. 已识别的结构性缺陷（不是 bug 清单，而是架构缺陷）

1. **没有独立上下文内核**：压缩所有权、预算、持久化状态寄生在 ChatViewModel 与单次调用中。
2. **没有真实历史/模型可见上下文分离**：LoopMessage[] 是临时投影，却承担“真实工作历史”的职责；压缩直接 splice 它。
3. **没有替换记录**：checkpoint 只存摘要和指纹，不存“替换后的完整模型窗口”；恢复时重新拼装，无法证明与实时窗口一致。
4. **投递语义缺失**：没有 history_sequence / sampled_through；无法区分“已进入模型请求”和“仅存在于历史”；压缩期间新输入只能靠局部队列与 sourceMessageId 猜测。
5. **CAS 只有前缀指纹**：没有 history_version；后台压缩/多入口并发无法统一判定过期。
6. **保留集不是语义结构**：用户原话只有 messageId/content/originalChars/truncated；没有来源、优先级、覆盖范围、是否已投递、是否可重建。
7. **持久化提交协议不闭合**：StorageManager 的 writeStore 是整库写入，flush 只返回布尔；调用方无法区分“已提交事实/作废候选/未知”；失败回滚再次写同一份内存状态。
8. **压缩不是原子事务**：prune 在摘要前已改 live history 并清 usage；手动路径先修补中断工具，失败再恢复；中途崩溃会留下半压缩状态。
9. **摘要契约强但语义弱**：六节齐全不等于工作记忆完整；没有证据引用链、未验证问题、产物位置、失败尝试的结构化约束。
10. **预算不是统一账本**：字符/锚点估算/工具修剪/摘要/保留各算各的；请求开销估算后加；无法回答每类内容成本。
11. **工具输出处理是破坏性的**：pruneOldToolResults 直接改 LoopMessage，且与 UI 存档中的 ToolCallRecord 不是同一对象；重建时又可能不一致。
12. **恢复不可审计**：没有 context replacement journal；只有 checkpoint metrics；崩溃后无法重建“压缩前/后/安装了哪个/恢复是否一致”。
13. **测试主要是局部断言**：test-core 1082 条、storage-review 含 VM 方法抽取测试，但没有状态机模型、故障注入、崩溃断点、长程多轮仿真。
14. **模型/协议切换**：usage 锚点按 provider/model/protocol 失效，但摘要、保留、前缀、reasoning 状态没有完整的迁移语义。

## 5. 必须沿真实调用链接入的入口（改造范围）

- executeWorkLoop / executeWorkLoopDriver / runDriverStep / runStepWithOverflowRetry
- compactCurrentConversation（离线手动）
- queueCompactAtSafeBoundary + consumePendingSteerActions（生成中手动）
- buildWorkLoopMessages（启动/每轮重建）
- recordWorkUsage / loadWorkUsageAnchor / clearWorkUsageAnchor
- appendRuntimeSnapshotIfNeeded
- stopActiveWork / sendMessage / steerWork / regenerate / edit / delete conversation
- StorageManager.load/save/flush/sanitize/capReasoning
- SessionLogService append/readAll/session_search
- HarnessTools session_search
- ChatPage/MessageInputView /compact 交互

## 6. 本轮结论

不能只修补现有 checkpoint。目标架构需要一个独立内核：真实历史账本 + 序列/投递证明 + 预算账本 + 压缩操作状态机 + 不可变替换记录 + 检查点链 + 单一写提交协议 + 可重建投影 + 事件事实流。旧 checkpoint 仅作为迁移输入，不作为新架构的边界。

# Guncat 持久化与崩溃一致性只读审计

审计对象：`C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\.tmp\worktrees\context-engineering`（context-engineering worktree）
审计方式：纯源码阅读 + git 状态只读查询；未修改任何文件。所有行号为审计时工作区文件行号。

---

## 0. 一句话结论

Guncat 当前持久化是“单文件全量快照 + 800ms 合并写 + tmp/bak 双副本轮转”，主存档 `guncat_conversations.json` 与会话 JSONL 日志之间**没有任何事务关联**；提交协议靠“文件能否解析”充当隐式 commit 判定，存在多处已知且可稳定复现的一致性窗口。崩溃时丢失最近 ≤800ms 的 UI 状态是设计内行为，但 `.tmp` 与 `.bak` 的优先级判定、fallback 原地写、双写无序、flush 返回值语义这四件事会让“静默丢数据/错数据”超出设计边界。

---

## 1. StorageManager 全部实现

文件：`entry/src/main/ets/data/StorageManager.ts`（820 行）。

### 1.1 总体结构

- 配置类小数据仍走 Preferences：`guncat_preferences`，经 `getPreferences()` 单例缓存（StorageManager.ts:15-22）。会话历史改为 `<filesDir>/guncat_conversations.json`（StorageManager.ts:1-2, 25, 48-50），原因注释明确：规避 Preferences 单值 16MB 上限。
- 会话存档是**全量数组快照**：每个 JSON 元素由 `Conversation.toJson()` 生成，不存在增量/分片/版本号/校验和/记录数等元数据。
- Preferences 写入路径均为 `put + flush`（如 StorageManager.ts:725-729, 763-770），失败直接抛异常，无重试；`clearLegacyConversations` 吞异常（416-424）。

### 1.2 写入合并（coalescing）

- `SAVE_COALESCE_MS = 800`（StorageManager.ts:34）。
- `saveConversations(context, convs)`（StorageManager.ts:52-66）只登记引用：`pendingContext/latestContext/pendingConversations/latestConversations` 均指向同一活数组（55-58），然后首个请求挂一个 800ms `setTimeout`，后续请求只更新引用、不重置定时器。语义是“首个脏请求后最多 800ms 落盘”，不是 trailing debounce。
- 保存的是**引用而非快照**：注释明示“稍后写盘时拿到的就是最新状态，不会写入过期快照”（53-54）。这意味着写盘期间若主线程有异步穿插修改 `convs`，序列化读到的是修改后的混合状态；但由于 `writeStore` 是同步调用（`fileIo.*Sync`），单线程下不会在序列化中途穿插修改，真正风险是“写盘开始前最后一刻的状态决定一切”，以及跨 await 的业务状态可能只被部分纳入。
- `writePending()`（StorageManager.ts:90-125）：
  - 若 `writeInFlight` 为真：置 `writeAgain = true` 并**立即返回 false**（91-95）。这是 flush 返回值语义的关键坑，见 1.4。
  - 取出 pending 后立即清空（96-99），`context/convs` 任一缺失返回 false（100-102）。
  - 同步执行 `writeStore`，异常被吞并置 false（110-113），`finally` 中若 `writeAgain || pendingConversations !== undefined` 则 `setTimeout(writePending, 0)` 再写一轮（115-122）。

### 1.3 temp/bak 机制

三条写路径：

1. `writeStore(context, convs)`（StorageManager.ts:152-218）——合并写主路径。
   - 逐会话序列化：先打开 `guncat_conversations.json.tmp`（TRUNC），写 `[`，循环写每个 `convs[i].toJson()`，逗号分隔，最后写 `]`（157-187）。`heavy`（附件内联字节 >4MB）时每个 item 先过 `sanitizeConversations`，再对每个 item 调 `capReasoning`（163, 171-177）。
   - 空数组走 `writeConversationsFile(context, '[]')`（157-159）。
   - 写失败：保留 `.tmp`，但若 `hasReadableCommittedStore(context)` 为真则删掉 `.tmp`（200-207）。即“有可信主/备副本时才清理未提交 tmp”。
   - `commitTempFile` 失败：同样按 `hasReadableCommittedStore` 决定是否删 `.tmp`（209-216）。

2. `writeConversationsFile(context, jsonStr)`（StorageManager.ts:430-473）——用于空数组、迁移、从 .bak 恢复。
   - 写 `.tmp` 完整字符串 → `commitTempFile` → 成功返回 true。
   - **commit 失败后还有“原地截断写主文件”的兜底**（454-470），成功则删 `.tmp`。这是最危险的一段：主文件被 TRUNC 后重写，若在 fallback 写到一半时崩溃，主文件就是半截 JSON；虽然 `.bak` 保留，但 load 的恢复顺序是“主存在但损坏→先试 `.bak`”（见 1.5），所以可恢复，但前提是 `.bak` 本身没在更早的提交里被覆盖/删除。

3. `commitTempFile(context, tmpPath)`（StorageManager.ts:477-529）——两阶段 rename：
   - 若主文件存在：先 `unlink(.bak)`，再 `rename(main → .bak)`；rename 失败则 `hasMain=false` 但继续（486-494）。
   - `rename(tmp → main)`；失败则尝试“若 main 存在先 unlink，再 rename”（495-509）。
   - 若最终 main 不存在且 `.bak` 存在，尝试 `rename(.bak → main)` 回滚（510-527）。
   - 返回 boolean。
   - 关键注释（426-429）：旧实现会在 rename 失败时先 unlink 主文件，进程在两步之间死亡会导致存档彻底消失；现实现保留 `.bak`。

辅助：`writeTextToFd`（127-150）循环处理短写，`n<=0` 判失败；`readTextFile`（570-585）用 `readTextSync`（注释说避免短读尾部 NUL 误判损坏）；`hasReadableCommittedStore`（531-550）把主或 `.bak` 能解析成数组视为“有可信副本”；`unlinkQuietly`（552-560）吞异常。

### 1.4 flush 返回值与失败语义

- `flushConversations(context?)`（StorageManager.ts:69-88）：补齐 pendingContext/pendingConversations（没有 pending 就用 latest 引用），清掉定时器，强制 `writePending()`。
- `writePending()` 返回 boolean：`true` 仅当 `writeStore` 成功（writeStore 的 true 仅当完整写入 + commit 成功）。但有三类“假阴性/假阳性”必须写进内核设计：
  - **并发写时直接返回 false 且没有写任何东西**：`writeInFlight` 真 → `writeAgain=true; return false`（91-95）。调用方如果把 false 解释为“本次未落盘”是正确语义；但 `flushConversations` 并不会等待这次在途写结束，也不会等 `writeAgain` 那一轮完成。
  - **异步排队也算 false**：`writeAgain` 触发的 `setTimeout(writePending, 0)` 结果无人接收。
  - **同步函数被 async 包装**：`writePending` 本身是同步 boolean；`flushConversations` 是 async，但 `await StorageManager.flushConversations()` 实际等到的是同步写完成（writeStore/commit 都同步），只有 writeInFlight 分支提前返回。因此压缩安装路径拿到的 `persisted` 在“有在途写”时为 false，会触发回滚路径（见 2.3），这是保守正确而非错误。
- `persistConversations()`（ChatViewModel.ts:5757-5768）**恒返回 true**（只要 context 非空且 saveConversations 不抛异常）；它只表示“已排队”，不表示已落盘。压缩安装把它命名为 `queued` 并与 `flushConversations()` 的 `persisted` 组合判断（ChatViewModel.ts:4965-4969），是正确的；但其他约 40 个调用点都忽略返回值，属于 fire-and-forget。
- 写失败不重试、不抛给业务，只 `console.error`（StorageManager.ts:107-113）；压缩路径是唯一显式消费 flush 结果并回滚内存状态的地方。

### 1.5 load 恢复

`loadConversations(context)`（StorageManager.ts:220-382），顺序如下：

1. 置 `loadOk=false`（223）。
2. 探测主文件、`.tmp`、`.bak` 存在性（225-241, 271-276）。
3. **只要 `.tmp` 存在且可解析，优先采用 `.tmp`**（246-265），且不比较 mtime（注释给的理由是 HarmonyOS mtime 秒级、800ms 合并写同秒）。解析失败则删除 `.tmp`。
4. 主文件非空且可解析 → 采用（267-309）。
5. `!trusted && !mainExists` 时再读一次 `.tmp`（314-326）——实际上第 3 步已处理 tmpExists，这里主要兜底探测竞态/第 3 步 tmp 为空串的情况。
6. `!trusted` 时读 `.bak` 并采用（327-339）。
7. `!trusted && mainExists && recoveredKind===''` 时最后再试 `.tmp`（340-354）。
8. 恢复动作（355-371）：
   - 从 tmp 恢复：调用 `commitTempFile` 提升 tmp（355-361），失败保留 tmp 下次再试。
   - 从 bak 恢复：**先 `unlink(main)`**（避免损坏主文件被转成 `.bak` 覆盖可用备份），再 `writeConversationsFile(context, recovered)` 重写主文件（362-366）。
   - 主文件正常：`unlink(.tmp)` 清残留（368-371）。
9. `loadOk = trusted && recoveredKind === '' && !legacyUnpersisted`（375）。只有“主文件直接读成功、未走任何恢复、且不是迁移未落盘”才为 true。它驱动启动清扫 `sweepOrphanData`（ChatViewModel.ts:805-823）、自动/手动存储清理（827, 901）和存储页清理（StorageSpacePage.ts:244）。
10. 首次无任何存档时从 Preferences 迁移旧 key（278-301）：写文件成功才 `clearLegacyConversations`；写失败置 `legacyUnpersisted=true`，本次仍用内存数据但 `loadOk=false`。

对“每个写入阶段中断”的判定含义：load 的“提交判定”完全等价于“某个候选文件存在且 `JSON.parse` 得数组”。它没有代次、没有校验和、没有记录数，**无法区分“上一轮完整提交”与“本轮完整写入但未 commit 的候选”**——只要 `.tmp` 解析成功就无条件优先，哪怕它只是刚写完、业务上尚未完成的状态（例如压缩安装前先落盘的候选）。这与 2.3 的压缩协议直接相关。

### 1.6 sanitize / capReasoning

- `capReasoning(arr)`（StorageManager.ts:591-623），对落盘副本（toJson 产出的新对象）原地修改：
  - `reasoning` 超过 `Constants.REASONING_SAVE_MAX_CHARS = 20000`（Constants.ts:86）→ 保留末尾 20000 字符并加 `…` 前缀（589-605）。即**头部思考永久丢失**。
  - `toolCalls[].argsJson` 长度 > 32768 → 替换为固定中文占位 JSON 字符串（610-618），原始参数永久丢失；且发生在 sanitizeMessage 之前，两条路径都会执行。
- `hasHeavyAttachments`（625-641）：所有附件 `dataUrl.length + thumbnail.length` 合计超过 `LS_CONVERSATIONS_SAFE_BYTES = 4MB`（Constants.ts:84）即判定 heavy。注意这是**字符数**而非实际字节数，且只统计附件，不统计正文/摘要。
- `sanitizeConversations`（643-672）：只在 heavy 时启用；重建会话对象，**只保留 `id/agentId/title/messages/createdAt/mode/context`**（656-668）。这意味着一旦触发 heavy，Conversation 上未来新增而未在 sanitize 列出的字段会静默丢失（当前 `context` 已补回，注释 664-668 说明此前丢过）。`sanitizeMessage`（674-721）保留白名单字段，附件被重建为仅 `name/parsedText/type/thumbnail:''/dataUrl:''/fileId/fileUploadTried`（681-692），即 **dataUrl 与 thumbnail 被清空**（图片本体不再内联，只有 Files API 可用时靠 fileId 引用），`toolCalls` 原样透传。
- 触发 sanitize 的阈值是“总量”，但 sanitize 是对**全部会话所有附件**统一剥离，不是只剥离超限部分；一次大附件就会让历史所有图片内联数据一次性从存档消失。

---

## 2. persist/flush 调用点与业务状态关系

### 2.1 入口与主路径

- `ChatViewModel.persistConversations()`（ChatViewModel.ts:5757-5768）：context 空返回 false；否则 `saveConversations` 排队，恒 true。
- `ChatViewModel.flushConversations()`（5770-5780）：直接透传 `StorageManager.flushConversations(context)`。
- 所有调用：`rg` 共 44 处 `persistConversations()`（不含定义），其中 40 处忽略返回值；3 处 `flushConversations()` 不等待（5459 流式错误、5479 流式完成、5597 停止生成），1 处页面生命周期 `ChatPage.ets:424` 不等待；`EntryAbility.ets:140`（onDestroy）、`EntryAbility.ets:201`（onBackground）、`BackgroundTaskService.ets:191,280` 均为 `.catch(()=>{})` 的 fire-and-forget。
- **业务语义**：绝大多数 persist 调用只是“把当前 `this.conversations` 活数组登记给合并写”，真正落盘发生在之后的 800ms 定时器、退出/切后台 flush、或下一次显式 flush。因此业务状态与磁盘状态的常态就是“最多落后 800ms + 一次全量序列化耗时”。

### 2.2 关键调用点分类（ChatViewModel.ets 行号）

| 类别 | 行号 | 业务动作 | 一致性要求 |
|---|---|---|---|
| 草稿/会话结构 | 610, 661, 754, 999, 1013, 5206, 5376, 5650 | 合并空草稿、改绑、创建、删除、重新回答 | 删除类尤其敏感：999 注释明确说明必须先把新数组交给合并写，否则定时器/切后台会把已删会话写回 |
| UI/绑定状态 | 2583, 2607, 2680, 2758, 2774, 2993, 3028 | 界面程序交互、插话入队、标题等 | 丢 ≤800ms 可接受，但插话是“已进 UI 历史 + 已入队”，若只丢盘而队列还在，重启后消息消失但本轮模型仍可能收到，属双写不一致 |
| 流式过程 | 3216, 3341, 3488, 3698, 3737, 3786, 3827, 3916, 4010, 4026, 4146, 4187, 4403, 4442, 4491, 4532, 4660 | 工具准备/结果、usage 锚点、轮次切换 | 工具步骤边界密集触发，合并写正是为此设计；但工具“已执行”与“结果已落盘”之间无顺序保证 |
| 压缩安装/回滚 | 4965-4966, 5000-5001 | 先排队再 flush，检查点与完整历史同盘确认后才替换 live window；失败则恢复旧 checkpoint/usage 再排队+flush | 见 2.3 |
| 立即 flush | 5459, 5479, 5597, ChatPage.ets:424 | 请求失败、流式结束、停止、页面隐藏 | 不等待结果，失败无感知 |

### 2.3 压缩安装路径的事务性（核心）

`compactWorkHistoryIfNeeded` 的成功分支（ChatViewModel.ts:4951-5005）：

1. `conv.contextState.checkpoint = checkpoint; conv.contextState.usage = null`（4959-4960）。
2. `queued = await persistConversations()`（4965）→ 只是把**包含新 checkpoint 的整份会话活数组**登记。
3. `persisted = await flushConversations()`（4966）→ 同步写出全量快照；若此时有 `writeInFlight`，flush 返回 false，即使本轮其实会随后被 `writeAgain` 写出。
4. `persisted && stillOwns` 才替换 `messages` 为摘要窗口、置 `outcome.compacted`（4972-4986）。否则恢复 `previousCheckpoint/previousUsage`、恢复 prompt 计数、手动路径恢复中断工具调用，然后 `persistConversations()` + `flushConversations()` 回滚（4987-5004）。

问题：

- **步骤 2 的“排队成功”与步骤 3 的“落盘成功”之间，磁盘上的主存档可能已经包含新 checkpoint，但 flush 因 writeInFlight 返回 false**。代码随后回滚内存并再 flush 一次；若第二次 flush 成功，磁盘是回滚后的旧状态，最终一致；若第二次 flush 也因 writeInFlight 返回 false（或进程在此窗口崩溃），磁盘可能保留“新 checkpoint 已安装”的候选而内存已回滚。下次启动会按主文件/tmp 中的 checkpoint 投影上下文，业务上却以为压缩未发生——出现“压缩其实生效了”的幻影。
- 即使 flush 返回 true，也只证明“包含新 checkpoint 的整份快照已 rename 成主文件”，不证明 `.bak` 里不是更旧且业务上对应的状态。两阶段提交在单文件内是原子的，但**业务提交点**（步骤 4 替换 live window）与磁盘提交点之间没有顺序标记，崩溃后只能靠“整份快照里 checkpoint 与 messages 的自洽性”间接推断；而 `locateCoveredIndex` 的指纹校验（ContextCheckpoint.ts:269-308）恰好提供了这种自洽校验：checkpoint 覆盖前缀指纹必须与 messages 前缀一致，否则回退完整历史。这是目前最接近“提交协议”的机制，但它只在**读取投影**时生效，且不区分“新 checkpoint + 旧 messages”与“旧 checkpoint + 新 messages”。
- 自动路径在持久化失败后还有确定性裁剪兜底（ChatViewModel.ts:5029-5056），该裁剪只改内存 `messages`，随后 `outcome.compacted/pruned` 触发后续持久化（5057 之后），没有单独事务；崩溃窗口内可能出现“磁盘保留未压缩全量、下次启动重新超预算再裁剪”或“裁剪后的 messages 与 checkpoint 不一致”。

### 2.4 删除与清扫路径

- `deleteConversation`（ChatViewModel.ts:979-1016）：先 `deleteConversationData`（删工作区 + 删日志，995），再改内存数组，随后两次 `persistConversations()`（999, 1013）刻意覆盖合并写引用，避免旧数组复活已删会话。
- `cleanStorageConversations`（899-939）：删除多个会话后 `persistConversations()` + **两次** `flushConversations()`（932-935），注释“再次提交使备份也不再保存已清理的历史”。这揭示 `.bak` 会保留刚删数据；两次 flush 才能让主与 bak 都更新（第一次 main→bak 把含被删会话的旧主转成 bak，第二次再把新主转 bak 覆盖）。
- `cleanStorageWorkspaces`（942-977）只动工作区与 RetainedWorkspaces 标记，不写会话存档。
- 启动清扫 `sweepOrphanData`（805-823）受 `conversationsLoadOk()` 保护，避免读档失败时按空列表删光工作区/日志。

---

## 3. 序列化字段与截断/裁剪行为

### 3.1 Conversation（`entry/src/main/ets/model/Conversation.ts`）

`toJson`（50-64）字段：`id, agentId, title, messages, createdAt, mode, context`。
`fromJson`（27-48）额外读取 `context` 到 `ConversationContextState`；`context` 是对象才解析，否则保持默认。

**落盘后会变形/丢失的字段**：

- `contextState` 只在 `toJson` 输出 `context` 键；`sanitizeConversations` 也是显式保留 `context`（StorageManager.ts:664-668）。但若未来新增 Conversation 字段而未同步 sanitize 白名单，heavy 路径会丢字段（结构性风险）。
- `contextState.checkpoint` 的 `summary/summaryRaw/summarySections/metrics/retained` 等无应用侧字符上限（ContextCheckpoint.ts:18-20），只受请求预算约束；但它们会整体进入全量快照，放大每次写入体积。
- `createdAt/mode` 有默认值兜底；`mode` 旧数据缺省 chat（12-13）。

### 3.2 Message（`entry/src/main/ets/model/Message.ts`）

`toJson`（90-116）：`id, role, content, displayContent, attachments, timestamp, reasoning, thinkingSignature, redactedThinking, reasoningItems, tokenSpeed, cacheHitRate, toolCalls`。

- `displayContent` 与 `content` 相同时写空串（105），`fromJson`（57-61）回退到 content。行为等价，不算丢数据；但若业务上刻意让两者相等又有语义差异，则无法表达。
- `reasoning` 超过 20000 字符时被 `capReasoning` 截成“… + 末尾 20000”（StorageManager.ts:602-605）。**头部丢失**，且这是不可逆的；注释称“原有行为，不丢会话”（176）。
- `thinkingSignature/redactedThinking/reasoningItems` 原样保存（Message.ts:109-111），是跨轮次回传思考的载体；但压缩安装成功后 `dropThinkingSignatures(messages)`（ChatViewModel.ts:4981）会清掉 live 窗口里的签名，随后这些被清掉的签名不会再落盘（因为消息已从 live 窗口移除，而完整 UI 历史是否已持久化取决于时序）。这是“已提交事实”与“模型可见窗口”分叉的一处。
- `tokenSpeed/cacheHitRate` 曾因 sanitize 白名单遗漏而永久丢失，现已补回（StorageManager.ts:715-718）。

### 3.3 ToolCallRecord（`entry/src/main/ets/model/ToolCallRecord.ts`）

持久化字段（65-78）：`id, name, argsJson, result, isError, durationMs, meta, timeout, cancelled, schemaError, traceId`。

明确**不持久化**：`preparing`（14-16）、`started`（17-18）、`argsChunks`（25-28）、`displaySummary/displaySummaryKey`（29-32）。

变形行为：

- `argsJson` > 32768 字符被替换为 `'{"_note":"早期调用参数体积过大, 已在存档中省略"}'`（StorageManager.ts:616-618）。重载后工具时间线仍显示调用，但参数不可恢复；`fromJson` 不标记“被省略”，调用方/模型只能看到占位 JSON。
- `result` 没有截断；`WORK_LOG_REASONING_CHARS=2000` 只作用于 SessionLog 的 assistant_message 事件（ChatViewModel.ts:3608-3610），不作用于主存档。
- `meta` 是结构化展示数据 JSON 字符串，原样保存；没有 schema 校验。

### 3.4 ConversationContextState / ContextCheckpoint（`entry/src/main/ets/common/ContextCheckpoint.ts`）

- `ConversationContextState`：`checkpoint` 与 `usage` 两个可空对象（161-184）。`toJson` 显式输出 null。
- `ContextCheckpoint` 字段（13-32）：`version, id, trigger, summary, summaryFormat, summaryRaw, summarySections, metrics, coveredThroughMessageId, coveredMessageCount, prefixFingerprint, retained, createdAt, beforeChars, afterChars, model, provider`。
- `fromJson` 用 `strictString/strictNumber` 兜底（113-126），`summarySections/metrics/retained` 只接受对象/数组元素（53-79）。**未知字段静默丢弃**；类型错误字段回退默认值，不报错。
- `ContextCheckpointLogic.fingerprintPrefix`（206-238）只覆盖“UI 存档稳定保留”的字段：`id/role/content/timestamp/attachments(name,type,parsedText,fileId)/toolCalls(id,name,result,isError)`。**刻意不含 reasoning、argsJson、displayContent、tokenSpeed/cacheHitRate、thinkingSignature 等**，因为落盘会裁剪（206-207 注释）。这保证了压缩裁剪后指纹仍稳定，但也意味着：如果两次提交之间只改了 reasoning/argsJson，指纹不变，checkpoint 仍会被判为有效。
- `locateCoveredIndex`（269-308）要求 v2 checkpoint 的 `summaryFormat/summaryRaw/summarySections` 完整并通过 `validateOutput` 重算 summary 一致；这是目前最强的“提交自洽性校验”，但它只验证 checkpoint 内部，不验证它与 SessionLog 的一致性。

---

## 4. SessionLogService JSONL

文件：`entry/src/main/ets/service/SessionLogService.ts`（244 行）。

### 4.1 append / fsync

- 路径：`<filesDir>/sessions/<logName(convId)>.jsonl`（40-43, 189-192），`logName` 把非 `[A-Za-z0-9_-]` 替换为 `_`。
- `append`（46-95）：
  - 句柄 LRU，最多 8 个（12-17, 56-58）；新文件才写 header（61-79）。header 判定是 `!access || size===0`。
  - 打开模式 `READ_WRITE | CREATE | APPEND`（67-68）；`writeLine` 直接 `fileIo.writeSync(fd, JSON.stringify(obj)+'\n')`（97-100）。
  - **没有 fsync/flush**：全仓库只有 `RetainedWorkspaces.ts:22` 调用 `fsyncSync`，SessionLog 与 StorageManager 均未调用。append 只保证进入内核页缓存，不保证掉电/内核 panic 后仍在盘上；进程崩溃（非系统掉电）通常仍由内核写回，但与主存档同样无 fsync。
  - **单行写入不校验短写**：`writeSync` 返回值被忽略（99）。磁盘满/配额下可能写出半行 JSON，后续 `readAll` 会得到坏行；读取侧没有任何容错。
  - 失败语义：catch 后只记 `lastWriteError`（88-94），不抛、不重试、不通知主流程；`getLastWriteError` 存在但调用方极少。
- 事件 payload 本身有截断：`assistant_message` 的 reasoning 截到 2000 字符（ChatViewModel.ts:3608-3610），toolCalls args 只留前 2000 字符（3601）；`tool_result` 的 result 不截断（3719-3731）。

### 4.2 读取与分页

- `readAll`（102-160）：按 64KB 分块 `readSync`，流式 UTF-8 解码（114-141），处理 BOM（130-134, 143-145）；读失败/不完整返回 `''`（125-127, 150-152, 157-159）。
- **没有分页 API**：虽然任务要求审计“读取分页”，但当前实现只有 `readAll` 全文读取，`READ_CHUNK_BYTES` 只是内部读缓冲，不是分页。调用方 `SessionLogSearch`（common/SessionLogSearch.ts）基于全文检索。日志无限增长，读取是 O(文件大小) 的全量内存字符串。
- `close`（163-187）：关句柄，可选删文件；`gcOrphans`（196-243）按 `logName` 归一化后与 live 列表比对删除孤儿日志。

### 4.3 与主存档的双写顺序、能否矛盾

典型一轮 work turn 的顺序（ChatViewModel.ts）：

1. `turn_start` append（3322）。
2. 模型返回后 `recordWorkUsage` → `conv.contextState.usage = anchor; persistConversations()`（3340-3341，排队）。
3. `assistant_message` append（3614）。
4. 工具执行：`applyToolResult` → `SessionLogService.append('tool_result')`（3731/3821）→ `persistConversations()`（3737/3827 等）。
5. `turn_end` append（3865/3892/4097/4124）。
6. `handleStreamDone` 或 stop/切后台触发 `flushConversations()`。

因此**日志 append 与主存档 persist 是两条独立通道**：

- 顺序上“先 append 日志，再 persist 主存档”在多数点成立，但主存档真正落盘可能发生在 append 之前（800ms 定时器），也可能在 append 之后；没有“日志先于主存档落盘”的强制屏障。注释声称“事件在写盘后才有资格进入后续请求”（SessionLogService.ts:3），但实际代码只是同步 write 到 fd，既无 fsync，也没有与主存档的顺序协议。
- **二者可以矛盾**：
  - 主存档包含某条 assistant/toolCalls 状态，但对应 JSONL 行因短写/丢页缓存而缺失或半行；
  - JSONL 有 `tool_result`/`turn_end`，但主存档仍是 800ms 前的旧快照（例如进程在 `append` 后、`flush` 前崩溃），重启后 UI 历史缺这一轮，而 `session_search` 能搜到它；
  - 主存档被 `.bak` 回退到更早代次，而 JSONL 保留后续事件（或反过来，日志被 `deleteConversationData` 删除而主存档删除尚未落盘，出现“主存档有会话、日志已删”）；
  - `gcOrphans` 以主存档 `conversations` 列表为 live 判定（ChatViewModel.ts:812-819），且受 `loadOk` 保护；但 `loadOk` 只表示“主文件直接读成功”，若主文件是旧代次（例如 tmp 未被采用、bak 回退被禁用清扫）则 `loadOk=false`，此时不清扫，产生孤儿日志；若主文件是“新 checkpoint 候选”而业务实际已回滚，`loadOk=true`，清扫可能删掉“只在被回滚状态里存在的会话”的日志/工作区。
- 读取侧无校验和/序号/会话代次，`readAll` 只是文本拼接；坏行会让整份日志在检索时不可用或部分不可用（取决于调用方解析）。

---

## 5. `.tmp`/`.bak` 残留与 git 状态异常

### 5.1 工作区内实际残留

- 递归搜索（排除 `.git/node_modules/oh_modules/.hvigor/build`）未找到任何运行时 `guncat_conversations.json*`。唯一 `.jsonl` 是技能资源 `entry/src/main/resources/rawfile/skills/reference-audit/assets/sample-references.jsonl` 及其构建副本，属于正常随包资源，不是会话日志。
- `.tmp/` 目录只含 `ui-redesign`（目录），与持久化 tmp 无关。
- 因此本 worktree 当前没有“设备侧残留”可直接取证；`.tmp/.bak` 的残留行为只能从代码与测试推断，测试 `test/guncat-harness/test-storage-review.mjs:840-875` 用假 fileIo 验证了“有可信主/备副本时删除失败 tmp、无副本时保留”的策略。

### 5.2 git 状态异常

`git status --porcelain` 显示 9 个文件同时处于 `D `（index 已删除）+ `??`（工作区又存在未跟踪）：

- `.tmp-als.diff`、`.tmp-cc.diff`、`.tmp-test.diff`、`.tmp-vm.diff`
- `test/guncat-harness/check-setup.log`、`setup.log`、`storage.log`、`test-core.log`、`tsc.log`

事实：

- 它们在 HEAD 仍被跟踪（`git ls-tree -r HEAD` 可见；最近提交 `b08e26d wip(context): checkpoint inherited compaction candidate before kernel rewrite`）。
- `.gitignore` 只忽略 `/.tmp/`、`**/.test`、`test/*/gen|check` 等，**没有忽略根目录 `.tmp-*` 或 `test/guncat-harness/*.log`**；`git check-ignore` 对两者均无输出。
- 现状是“暂存删除 + 未跟踪同名文件”：若直接 `git commit`，会把这些文件从版本库删除；若 `git add -A`，又会把本地生成物重新纳入。对持久化审计的意义：这些 `.tmp-*.diff` 和 `.log` 是**人工/脚本临时产物被误提交**的历史证据，说明仓库曾把临时文件当正式资产；与运行时 `guncat_conversations.json.tmp` 的“临时文件语义”同名但不同域，内核设计时应避免把“临时/候选”概念混用。
- 这些日志里 `storage.log`（1609 字节）、`test-core.log`（50KB）等是测试运行产物，`tsc.log` 为 0 字节；它们被跟踪意味着每次测试都制造脏 diff。

---

## 6. 新内核提交协议草案

目标：每个写入阶段中断后，恢复逻辑都能明确回答“哪些事实已提交、哪些只是作废候选”，且主存档与 JSONL 不再互相矛盾。以下为设计草案，不写代码。

### 6.1 核心原则

1. **单一事实源**：主存档是唯一提交权威；JSONL 只是主存档的派生审计流，或反过来由日志重建主存档（推荐前者，理由见风险）。任何派生数据都必须能通过主存档中的 `commitSeq` 判定有效性。
2. **显式提交标记**：候选文件永远不是“事实”，只有包含完整 commit trailer 且校验通过的代次才是事实。文件名不参与语义判定（`.tmp` 只是物理载体）。
3. **提交点唯一且原子**：一次业务事务（例如“安装 checkpoint + 替换上下文窗口”）对应一个 `commitSeq`；提交点定义为“新主文件 rename 完成 + 目录项持久化”。
4. **幂等恢复**：恢复只依赖磁盘上的代次集合与 commit trailer，不依赖“上次启动做到哪一步”的外部状态；同一磁盘状态重复恢复结果相同。
5. **代次 + 校验和**：每个代次有单调递增 `generation`、前代哈希 `prevCommitHash`、本代内容哈希 `payloadHash`、记录计数 `recordCount`、业务水位 `appliedLogSeq`。恢复时选“校验通过且 generation 最大”的代次，而不是“能 parse 的 tmp”。
6. **先日志后提交、提交后才生效**：业务状态变更先写意图日志（intent，含事务 ID 与预期 generation），再写候选主存档，再原子提交；提交成功后才允许修改内存 live window、发 `turn_end`、对外宣称成功。

### 6.2 记录格式

主存档改为“带 header/trailer 的快照容器”（不必换文件扩展名，但建议新文件名避免旧恢复逻辑误读）：

- Header：`magic`、`formatVersion`、`storeId`、`generation`、`createdAt`、`prevCommitHash`、`payloadBytes`、`payloadHash`、`recordCount`、`schemaVersion`。
- Payload：现有会话数组的规范化 JSON（或分块），但必须包含业务水位：`appliedLogSeq`（已吸收的 JSONL 事件序号）、`checkpointId`/`checkpointGeneration`（若有）、`conversationIds` 摘要。
- Trailer：`magicEnd`、`generation`、`payloadHash`、`recordCount`、`commitMarker`（固定常量 + 随机事务 ID）、`headerHash`。只有 header 与 trailer 都完整且一致，且 payloadHash 匹配，才是“已提交代次”。
- 候选文件：`<store>.g<generation>.tmp`；提交后 rename 为 `<store>.g<generation>. committed`（或主名），旧代次保留为 `<store>.g<generation-1>.bak`，保留最近 N=2 个已提交代次。

JSONL 记录增加统一信封：`seq`（会话内单调）、`eventId`、`ts`、`type`、`txnId`、`generation`（写入时主存档代次）、`prevEventHash`、`payloadHash`、`payload`。每行自校验；尾部半行/坏行按“该行及之后作废”处理，而不是整份日志不可用。

### 6.3 提交标记与判定

- 物理状态 → 逻辑状态映射：
  - 只有 `.tmp`、无 trailer：作废候选，恢复时忽略并可清理。
  - 有完整 trailer 且 payload 校验通过：已提交事实。
  - `.bak`：前已提交代次，仅在“主代次校验失败/缺失”时作为回退；回退必须生成新的 generation（不能把旧代次重新标成新事实）。
  - 主存在但 trailer 坏：视为未提交/损坏，禁止原地 TRUNC 修复；写一份新代次替换。
- 明确禁止现实现的两个行为：`load` 把“能 parse 的 tmp”当最新事实（StorageManager.ts:246-257）；`writeConversationsFile` 在 commit 失败后 TRUNC 主文件兜底（454-470）。

### 6.4 幂等恢复流程

1. 扫描所有代次文件，校验 header/trailer/hash/recordCount，得到“有效已提交代次集合”。
2. 选 generation 最大者为主；若并列或链断裂（`prevCommitHash` 对不上），按“链完整优先、generation 大优先”裁决；仍无法裁决则只读进入安全模式，禁止清扫/自动清理。
3. 读取该代次的 `appliedLogSeq`，JSONL 只回放 `seq > appliedLogSeq` 且 `generation` 不冲突的尾部事件；冲突事件进入隔离区（dead-letter），不自动应用。
4. 对每个未完成事务：有 intent 无 commit → 整个事务作废，主存档保持前代；有 commit 无业务生效标记 → 以主存档为准重放业务副作用（例如刷新上下文投影），保证最终一致。
5. 恢复动作本身也产生新代次（generation+1，记录 `recoveredFrom`），保证“恢复”不是改写历史。

### 6.5 与会话主存档的关系

- `Conversation.contextState.checkpoint` 与 `messages` 必须同代次原子落盘；checkpoint 的 `prefixFingerprint` 继续作为 payload 内部自洽校验，但升级为“提交前必须验证、恢复后再验证”。
- JSONL 的 `turn_start/assistant_message/tool_result/turn_end` 改为带 `txnId` 的事件组：一个 turn 一个事务；`turn_end` 是“该 turn 已进入主存档”的回执，必须由提交成功回调写入，而不是在提交前 append。
- `session_search` 只检索 `seq <= appliedLogSeq` 的事件，避免把未提交候选当事实。
- 主存档 `appliedLogSeq` 与 JSONL 尾部不一致时，以主存档为准；多余日志保留为审计孤儿，不反向修改主存档。

---

## 7. 必须做故障注入的断点矩阵

每行是一个必须注入的崩溃/失败点；“期望判定”指新协议下恢复必须得出的结论。

| # | 断点 | 当前代码位置 | 当前风险 | 新协议期望判定 |
|---|---|---|---|---|
| 1 | `.tmp` 打开/TRUNC 后、写 `[` 前 | StorageManager.ts:167-169 | 留下空 tmp；load 读到空串不采用，主文件正常时清 tmp | tmp 无 trailer → 作废候选 |
| 2 | 写入 payload 中途（含短写 n<=0） | 170-187, 137-145 | 半截 tmp；若主/备可信则删，否则保留待下次解析 | 无完整 trailer → 作废；不得替代主代次 |
| 3 | 写完 `]` 后、close 前 | 185-199 | 完整 tmp 但未 commit；现 load 会优先采用它 | 无 commit trailer → 作废（除非是显式提交流程的一部分） |
| 4 | `unlink(.bak)` 后、`rename(main→bak)` 前 | 487-489 | 旧 bak 丢失，主仍在 | 旧代次不可恢复但当前主仍有效；记录告警 |
| 5 | `rename(main→bak)` 后、`rename(tmp→main)` 前 | 489-496 | 主缺失、bak 是上一代、tmp 是新候选；现 load 优先 tmp | 按 trailer 判定：tmp 已提交则采用，否则用 bak |
| 6 | `rename(tmp→main)` 失败后的 unlink+重试之间 | 500-508 | 可能主被删、tmp 未就位 | 禁止 unlink 主；保留双代次，恢复选有效代次 |
| 7 | `commitTempFile` 失败后 fallback TRUNC 主文件 | 454-470 | 主文件被截断/半写；靠 bak 恢复 | **删除该路径**；改为写新代次 |
| 8 | 从 `.bak` 恢复时 `unlink(main)` 后、`writeConversationsFile` 前 | 362-366 | 主缺失，bak 仍在；写新主 | 恢复本身生成新代次；中断可重复 |
| 9 | 合并写定时器触发时进程死亡 | 62-65, 90-124 | 丢 ≤800ms 状态 | 允许丢失未提交意图；已提交代次不受影响 |
| 10 | `writeInFlight` 期间 flush 返回 false | 91-95, 69-88 | 压缩安装误判失败并进入回滚；回滚又可能 false | flush 必须等待/返回明确“排队中”状态；事务需串行化 |
| 11 | 压缩：新 checkpoint 入队后、flush 前崩溃 | 4959-4966 | 主文件可能含新 checkpoint，live window 未替换 | intent 无 commit → 作废；或 commit 已完成则恢复后重放 live 替换 |
| 12 | 压缩：flush 成功后、替换 messages 前崩溃 | 4972-4980 | 主存档新 checkpoint + 完整旧 messages（自洽，因 checkpoint 指纹覆盖前缀） | 视为已提交；启动按 checkpoint 投影，幂等 |
| 13 | 压缩：回滚 persist/flush 也失败 | 5000-5004 | 磁盘可能停在“新 checkpoint”而内存旧状态 | 以主存档代次为准；回滚必须是一个新事务，不可“再写一次旧值”碰运气 |
| 14 | JSONL append 短写/半行 | SessionLogService.ts:97-100 | 坏行污染检索；主存档可能已引用该事件 | 行级校验；坏行截断；`appliedLogSeq` 之前不得有坏行 |
| 15 | JSONL append 后、主存档 commit 前崩溃 | ChatViewModel.ts:3322/3614/3731 等 | 日志有事件、主存档无事实 | `seq > appliedLogSeq` 的事件不进入检索事实 |
| 16 | 主存档 commit 后、`turn_end` append 前崩溃 | 3865/3892 等 | 主存档有轮次、日志无 turn_end | 恢复时补写 turn_end（幂等 eventId） |
| 17 | 删除会话：删日志/工作区后、主存档落盘前崩溃 | 995-1013 | 主存档仍有会话、日志已删；或反之 | 删除是事务：intent → 删派生 → 提交主代次；恢复按主代次决定派生清理 |
| 18 | 清理历史：两次 flush 之间崩溃 | 932-935 | `.bak` 仍含已删会话，主已删 | 代次保留策略明确；隐私清理需“安全擦除”而非仅 rename |
| 19 | 启动 load 采用 tmp 后 commitTempFile 失败 | StorageManager.ts:355-361 | 每次启动重试；tmp 一直优先 | 恢复动作生成新代次；失败进入只读安全模式 |
| 20 | `loadOk` 误判导致清扫 | 375, ChatViewModel.ts:805-823 | 读档失败/回退时可能删工作区与日志；`loadOk=true` 但主是候选时也可能误删 | 清扫必须基于“有效已提交代次 + 恢复完成标记”，而不是布尔 loadOk |
| 21 | Preferences 迁移：写文件成功、清 Preferences 前崩溃 | StorageManager.ts:287-293 | 下次启动检测到主文件存在，不会重复迁移；Preferences 残留 | 迁移事务带 `migratedFrom` 标记；清理幂等 |
| 22 | `flushConversations` 在 `pendingConversations===undefined` 且 latest 存在时强制重写 | 81-86 | 可能把“已回滚的旧活数组”再次写成主文件，覆盖新状态 | 禁止用 latest 引用隐式提交；必须显式事务 |

---

## 8. 新内核持久化层接口草案与风险

### 8.1 接口草案（ArkTS 风格伪签名，仅设计）

`GenerationStore`（主存档）

- `open(context, storeId): StoreHandle`：扫描代次、校验、返回当前已提交代次 + 健康状态（`HEALTHY / RECOVERED / READ_ONLY / EMPTY`）。
- `beginTxn(baseGeneration, intent: TxnIntent): Txn`：显式事务；`TxnIntent` 含 `txnId`、`kind`（turn/compact/delete/cleanup/migrate）、`affectedConversationIds`、`expectedAppliedLogSeq`。
- `stageSnapshot(txn, payload: StorePayload): StagedGeneration`：写 `<store>.g<gen>.tmp`，计算 payloadHash/recordCount，fsync 文件。
- `commit(txn, staged): CommitResult`：写 trailer、fsync、原子 rename、fsync 目录；返回 `committedGeneration` 或明确失败原因。
- `abort(txn)`：标记候选作废；不删除唯一可用副本。
- `readCommitted(): StoreSnapshot`：只返回已提交代次；`readForRecovery()` 返回代次清单与裁决理由。
- `prune(retainCommitted: number, secureErase: boolean)`：显式保留策略；隐私清理可要求覆写/删除旧代次。

`SessionJournal`（JSONL）

- `append(txnId, type, payload): AppendReceipt`：分配 `seq`，写信封 + 行校验，fsync；失败必须抛给调用方，禁止静默。
- `appendCommitted(txnId, commitReceipt, type, payload)`：提交后回执事件（turn_end 等）。
- `readPage(convId, fromSeq, limit, maxBytes): JournalPage`：真正分页；返回 `entries`、`nextSeq`、`truncated`、`badTailFromSeq`。
- `seal(convId, appliedLogSeq)`：主存档提交后标记水位；`readCommittedPage` 只暴露 `seq <= appliedLogSeq`。
- `quarantineBadTail(convId, fromSeq)`：坏行隔离。

`ConsistencyCoordinator`（业务协调）

- `runTurnTxn(convId, fn): TurnResult`：封装“intent → 业务变更 → stage → commit → 生效 → appendCommitted”。
- `installCheckpoint(convId, candidate): CommitResult`：把 checkpoint 与 messages 的同一代次写入作为唯一成功条件；失败不修改 live window。
- `deleteConversation(convId): CommitResult`：主存档提交删除事实，再异步清理工作区/日志；恢复时按主代次补清。
- `recover(): RecoveryReport`：输出每个会话的“已提交事实/作废候选/隔离事件”清单，供启动清扫与 UI 提示使用。
- `canSweepOrphans(): boolean`：替代 `conversationsLoadOk()`，要求“主代次校验通过 + 无待恢复事务 + 非只读模式”。

### 8.2 主要风险

1. **迁移风险**：现网只有单文件 JSON，无代次/校验和。首次升级必须把现有主文件“追认为 generation 1”，并处理 `.tmp/.bak` 三选一；若追认错误，用户历史会倒退或重复。迁移本身必须是一个可恢复事务，且不能沿用“能 parse 就采用 tmp”的规则。
2. **体积与写放大**：全量快照 + 双代次保留会使磁盘占用接近翻倍；长历史的 4MB 附件 sanitize、20KB reasoning cap、32KB args cap 目前是隐式有损策略，新内核必须显式化为 schema 策略，否则换格式后行为漂移。
3. **fsync 成本与卡顿**：现实现刻意用同步 `writeSync` 且无 fsync，800ms 合并就是为了主线程让路。引入 fsync/目录 fsync 会显著增加切后台/停止生成的耗时，需要异步化、写队列与超时预算，否则可能重新引入“切后台卡死/被系统回收”。
4. **事务串行化**：当前 `writeInFlight` 直接返回 false 的语义会破坏压缩安装；新内核必须有真正的写队列与等待语义，且要处理 `flush` 重入、停止生成、onDestroy 的并发。
5. **双写一致性取舍**：若坚持“主存档为事实、JSONL 为派生”，则 `session_search` 在崩溃后会丢最近事件，需要产品接受；若坚持“日志先行可恢复”，则主存档要支持从日志重建，复杂度和隐私面都上升（日志含完整工具结果）。
6. **隐私与保留**：`.bak` 目前会让已删除会话在磁盘多留一代；清理页“两次 flush”只是覆盖 bak，不是安全擦除。新协议的代次保留若默认 2 份，等价于延长已删数据寿命，需要配合 secureErase 与保留策略说明。
7. **校验与兼容**：`ContextCheckpointLogic.fingerprintPrefix` 刻意不含会被裁剪的字段，这与“payloadHash 全量校验”是两层语义；不能互相替代。checkpoint 的 `locateCoveredIndex` 仍要保留，用于识别“代次内自洽但业务已过期”的摘要。
8. **测试与可观测性**：现有 harness 通过截取类源码 + 假 fileIo 做单测（`test-storage-review.mjs`），没有真实文件系统崩溃注入。新内核必须先有宿主机可跑的 fault-injection 层（在 fileIo/rename/fsync 边界打桩），否则断点矩阵无法落地。

### 8.3 与现实现的关键差异清单

- 用 commit trailer 取代“JSON.parse 成功即事实”。
- 废除 commit 失败后的原地 TRUNC fallback。
- `.tmp` 优先级从“存在且可解析”改为“属于当前有效代次且 trailer 完整”。
- `flush` 返回值从“本次同步写是否成功”改为“事务是否已提交”，并发时排队/等待而非 false。
- JSONL 从“静默 append”改为带 seq/hash/txnId/水位的可校验日志，且 `turn_end` 由提交回调写入。
- 清扫/自动清理的授权从 `loadOk` 布尔改为恢复报告 + 健康状态。

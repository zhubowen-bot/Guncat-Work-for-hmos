# 阶段交付结论与续接点

> **[已过时但保留作史料 — 2026-12-31]** 本文的“下一步固定入口（RDB vs Journal 对比、若 RDB 胜出再写 v5）”已由 Round 1 推进：裁决见 `design/21-storage-route-decision.md`，v5 总体见 `design/22-coherent-v5-architecture.md`，证据见 `research/29-32`。本文原文保留。

日期：2026-12-30

状态：按用户要求阶段性停下，等待会话配置调整。本文件只记录已完成的调研与结论，不表示架构已经批准或实现已经开始。

## 当前结论

1. `design/13-coherent-v4-architecture.md` 不能作为施工蓝图。独立对抗审查发现多项 P0 级矛盾：输入身份与投递发生未分离；发送线性化点缺失；摘要安装可能覆盖候选生成期间的新约束与新水位；工具未知副作用可能绕过采样门或只向模型暴露普通 `aborted`；分支、rollback 与 open tool batch 缺少闭合转移；RetentionManifest 的强根关系会导致旧对象永久不能被 GC；擦除顺序与活跃 manifest 生命周期互相冲突；直接用户指令被错误纳入“必须 supported”的事实判定；availability、provenance、currentness、verified 被混用。

2. 现有候选实现只能作为取证材料，不能作为新内核基线。已确认它同时存在旧内联循环与 driver 双路径、只存内存的 steer 队列、工具完成缺少所有权 fencing、压缩失败不能完整恢复 live window、checkpoint 仅覆盖部分字段、会话 JSON 写入无 fsync/目录项证明、`.tmp` 解析成功即成为隐式权威、每轮重开 200 步额度等问题；同时保留了摘要深拷贝、返回后边界复核、手工压缩失败不破坏性 fallback、短写检测等可借鉴经验。

3. Codex 的真实机制可借鉴的是状态分离与版本守卫，而不是“先安装后忽略写盘失败”：canonical rollout、运行态 history 与模型请求投影分离；压缩候选绑定 history version、prefix、模型与 auth owner；恢复只认最新有效 checkpoint；输入队列区分 accepted/started；fork/rollback/revert 有独立、可审计边界；后台压缩会因模型或历史版本变化失效。Codex 桌面实现依赖 Tokio、SQLite thread store、Unix durability 及 provider 扩展，不能机械移植到 HarmonyOS。

4. HarmonyOS RDB/SQLite 是比自建帧日志更有潜力的候选事务地基：其 WAL、FULL、事务、唯一约束、查询裁决与备份能力，可显著缩小自写 Journal/CommitMarker/坏尾恢复的证明面。但该方向目前只是候选，尚未完成正式比较、schema、不变量和故障模型审查，不能据此开工。

## 已确认的平台边界

- HarmonyOS SDK 提供文件 `fsync/fdatasync`，但未找到显式目录 fsync；文件同步不能证明新目录项或 rename 覆盖已持久。
- 没有真机时，不能宣称 D3 级目录项持久性，也不能依靠可解析 `.tmp`、扫描到 CommitMarker 或 API 存在来推断 durable commit。
- provider 的幂等键、晚到响应、重复计费与跨 provider reasoning 兼容性仍未实测；协议必须在不依赖这些假设时保持 fail-closed。

## 下一步固定入口

1. 新建独立的 RDB 事务内核与自建 Journal 方案对照，先写反例和可证明边界，不先写代码。
2. 若 RDB 胜出，重新形成 v5 架构，而不对 `design/13` 做局部缝补；把旧主线明确标为 superseded，原文保留。
3. 至少重新定义：AcceptedInput/DeliveryAttempt 分离、Emission commit 与 send-armed 崩溃边界、Branch/DAG、Outbox/lease/fencing、Tool Effect unknown、权威 WorkingMemory overlay 压缩、证据 scope 与 support、反向依赖索引、保留与隐私擦除状态机、统一预算账。
4. 用宿主真实 SQLite WAL/FULL 建立状态机、崩溃、并发和故障注入模型；实现门槛满足前继续禁止进入应用内核。

## 文档与工作区状态

- 目标 worktree：`C:\Users\a1519\Documents\GitHub\Guncat-Work-for-hmos\.tmp\worktrees\context-engineering`，分支 `refactor/context-engineering`，HEAD `b08e26dbbf0e03032896b8d1d098d07eaaf71b82`。
- 本轮三份只读审查均未修改目标 worktree；未运行构建、未提交、未把临时研究文档迁入仓库 `docs/`。
- 旧研究文档全部保留；是否将 `design/13` 标为 superseded 留待下一轮决定。

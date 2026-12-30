# 54 — Guncat 工具回执/FileObservation 实查：对 v6.8+ §11.3（verified_answer / verified_fact / artifact_hint）的源码证据

时间：2026-12-31 UTC（Round 20）
范围：只读 `entry/src/main/ets/`；不改应用代码，不构建。
目的：验证 design/32 §4/§11.3 的假设——Guncat 现有工具是否提供结构化回执/宿主 hook，能自动派生 `verified_fact` 与 `artifact_hint` Memory Facts。

## 结论（先说）

**没有通用的结构化回执契约，也没有持久化宿主 hook。**
- `ToolExecResult` 只有 `ok/output/image*/meta/timeout/cancelled/schemaError/spillRel`（`entry/src/main/ets/service/WorkFileService.ts:45-64`）。
- `meta` 是可选 JSON 字符串，仅在少数工具写入：
  - edit/write 类：`result.meta = JSON.stringify(diff.toJsonObject())`（`WorkFileService.ts:1415`、`:2204`）；
  - select_artifact：`result.meta = JSON.stringify({'artifacts': valid})`（`WorkFileService.ts:1937`）；
  - 插件结果透传 `r.meta = pr.meta`（`WorkToolRunner.ets:117`），无统一 schema/校验。
- `AgentLoopService` 只把 `meta` 当 UI 展示/快照字段保留（`AgentLoopService.ts:858` `copy.meta = source.meta`），未见按工具名解析回执生成“已验证事实”或“产物路径哈希”的宿主钩子。
- `FileObservation`（`entry/src/main/ets/common/FileObservation.ts`）是**进程内 Map**（`private static versions: Map<string,string>`），只做“编辑前必须读过且版本一致”的守卫，注释明确“纯逻辑, 不碰文件系统”；不是持久证据，重启即失，也不含文件哈希/绝对路径审计表。
- shell 工具提供 `.spill/iec-*.log` 的 `spillRel`（`WorkFileService.ts:60` 注释，`ToolExecResult` 字段），是完整输出落盘路径，可作为 external payload 来源，但不是结构化事实/产物回执。

## 对 v6.8 设计的裁决

1. `verified_fact` / `artifact_hint` 在 v1 **默认不自动产生**：没有可靠、统一、可验证的宿主导入源；若强行从自由文本 `output` 解析“已验证”，会把模型/工具的未验证陈述包装成已验证事实（违反语义完整性）。design/32 §4 的“若 Guncat 当前工具无结构化回执，则 verified_fact/artifact_hint 不自动产生（如实记录）”保留；`Families` 保留定义供未来工具改造/适配器启用。
2. `edit/write meta diff`、`select_artifact meta.artifacts` 可作为将来专用适配器的候选输入，但必须新增：
   - 工具名 + schemaVersion + 回执类型（例如 `artifact_receipt.v1{paths,sha256,workspaceRoot,createdAt}`）；
   - 宿主验证路径在 workspace 内、实际存在、hash 匹配（不能只信工具输出）；
   - 现有 `meta` 无 workspaceRoot/hash/存在性校验，且 select_artifact 的 paths 来自模型参数 `valid.join` 是否为实际存在文件需另行检查（源码此处 `valid` 来自校验后清单，但无 hash）。
3. `working_note` 仍是模型显式 `save_note`；`pinned_constraint` 仍是用户显式 pin；用户原文由 `R_user`/`raw_tail` 保留。这三类 + 未来工具回执适配器覆盖工作记忆语义。无适配器时不要把 verified_fact 展示为“已具备”。

## 证据位置

| 证据 | 位置 |
|---|---|
| ToolExecResult 字段（ok/output/meta/spillRel 等） | `entry/src/main/ets/service/WorkFileService.ts:45-64` |
| edit diff 写 meta | `WorkFileService.ts:1415`（及 `:2204` append/transform 路径） |
| select_artifact 写 meta.artifacts | `WorkFileService.ts:1937` |
| 插件 meta 透传 | `entry/src/main/ets/service/WorkToolRunner.ets:117` |
| AgentLoop 仅复制 meta | `entry/src/main/ets/service/AgentLoopService.ts:858` |
| FileObservation 进程内 Map | `entry/src/main/ets/common/FileObservation.ts:17-50`（`versions` Map; comment 纯逻辑） |
| spillRel 完整输出路径 | `WorkFileService.ts:60-62` |

## 仍未做/需用户裁决

- 是否改造 Guncat 工具层以产出统一 `artifact_receipt`/`verification_receipt`（属于应用代码改动，当前用户明确未授权开工；不在 docs 轮次实施）。
- `verified_fact` 的准入策略：没有工具回执时，是否允许用户显式确认生成 `verified_answer`/pin（`verified_answer` 来自 request_user_input 类工具 Q/A 的宿主捕获，现有工具是否存在此类工具尚未在本文核实；若不存在，则同样为空）。
- 未来启用 verified_fact/artifact_hint 前，需要用真实工具回执样本与对抗用例验证（伪路径、hash 不匹配、工作区外路径、重启后证据丢失）。

## 补充（Round 21）：`verified_answer` / `ask_user_question` 实查

- Guncat 有 `ask_user_question` 工具（`entry/src/main/ets/service/HarnessTools.ts:527-554` `toolAskUser`；`PromptBuilder.ts`/`AgentLoopService.ts` 工具说明；`AskUserBridge.ts` UI 桥）。
- 但 `toolAskUser` 只通过 `AskUserBridge.ask(...)` 等待 `AskAnswer{selections,note}`，随后把答案格式化到 `ToolExecResult.output` 字符串（`[ask_user_question] 用户已回答:\n问题:...\n选择:...\n补充:...`），`meta` 为空，不落持久结构化回执，也不直接关联 tool result item 的 source id。
- `AskUserBridge` 是进程级静态 Map（`pending/resolvers/timers`），不是持久证据；重启/取消丢失，答案通过 output 文本与会话记录进入转录。
- 结论：v7.0+ 中 `verified_answer` **默认不自动产生**（同 verified_fact/artifact_hint）；要自动创建，需在 AskUser/HarnessTools 捕获结构化 Q/A+来源 item 的适配器（属应用代码改动，未授权）。`ask_user_question` 的 Q/A 作为 tool output 进入 transcript（`function_call_output`，不是 `user_message`）。**v7.0 设计补充**：`PinConstraint({sourceItemId:<ask_user_question 的 function_call_output>, quote})` 允许将该 tool output 的精确子串显式 pin 为 `pinned_constraint`（宿主校验 tool_name/result_status/output 前缀/精确 quote）；在适配器实现前，自动 `verified_answer` 仍为空，最可靠路径是用户显式 pin 问答答复；模型 `save_note` 仅是可选的软路径，不能替代宿主保证。

# 35 — research/33 关闭复核（Round 3 修订 A）

时间：2026-12-31 UTC
复核者：独立对抗审查子代理（`v5-spec-attack`）
复核对象：`design/27-v5-spec-amendments-a.md`、`research/34-review-33-disposition.md`，以及同步后的 `design/22`（673 行）、`design/23`（824 行）、`design/24`（373 行）、`design/25`（185 行）。
口径：`design/27 §0` 声明“与 22-26 冲突处以 27 为准”。因此**规范层关闭**看 27+已同步的 23/24/22 文字；**实现层可执行**还要看 22/23/24 未被清掉的旧句是否会误导实现者。本复核两者分开记。

## 0. 结论

**不能签发“全部关闭”。**

1. **P0-1、P0-2：closed。** effects 幂等/一次派发、CommitUnknown 先恢复且禁止账本重放已写入 27 §1-2 与 22/23，并给了负对照。无残余阻断。
2. **P0-3、P0-4：partial。** 原始反例（160 atoms×160 tokens vs 4096 输出；host atom 只增不减；160-token 长约束不可表达）在规范上已被 retire/maxHost 上限/`maxUserQuoteTokens` 解决；但引入了新的活性洞：
   - **新 P0（实现层）**：**继承的 `user_quote` 原子在下一轮压缩无合法回显形式**（27 §3.2“atoms.authority 必须为 model” vs 24 §3.2 step3“继承 atom authority 必须与 base 相同”）。第一轮压缩一旦产生 objective/hardConstraints 的 user_quote atom，第二轮起候选必然 `E_IMMUTABLE_CHANGED`/被禁止 → 压缩永久失败。**这是阻塞宿主模型第一版的 P0。**
   - **P1**：`user_quote` 原子永久不可退役，却与 stateAlloc 固定预算、`summaryMaxOutputTokens` 反推 stateAlloc、`maxUserQuoteAtoms=8`、长约束拆分无覆盖要求相互作用；在常见摘要模型输出上限（4096/8192）或较多长约束下仍会永久 `E_OVER_BUDGET→compact_blocked`。
3. **P0-5：closed**（可加总分配 + state/summary 定后重算 retained + final gate 断言）。仅余 P2（模板/每条 retained 包装开销未显式计入 `templateTokens`）。
4. **P1：约 30 条 closed；4 条 partial/open（P1-12、P1-15、P1-22、P1-30）；2 条仅规范层关闭但 24/22 仍有旧句自相矛盾（P1-27、P1-17 的 23 §4.8 未同步）**。新引入 P1 见 §4（N1–N5）与 P2 文档漂移见 §5。

---

## 1. P0-1..5 逐条关闭判定

| P0 | 判定 | 证据（修订后） | 残余 / 备注 |
| --- | --- | --- | --- |
| P0-1 幂等重放仍派发 effects | **closed** | 27 §1.2 step 1-4、§1.3（表）、§1.3 末段；23 §1.2 L39-45、§4.5 L526/531、§4.6 L538-549、§4.7 L554、§4.11 L606-613、§4.13 L641；22 INV-C3 L113。任何 replayed/幂等/审计返回 `effects=[]`；`SendRequest` 仅首次 committed prepared→armed；`StartToolCalls` 仅首次 CompleteAttempt；冲突审计独立事务；`effectId=txnId:idx` 去重。 | 快照重放（CompleteAttempt/RecordToolResult/Resolve*）的“返回既有结果”重建来源未定义（P2-N3）。`SendArmed` 已 armed 同 hash 新 txnId 返回 replayed——正确。 |
| P0-2 CommitUnknown vs 恢复 sweep | **closed** | 27 §2 L73-83、INV-C6；22 §2.2 L106-114、INV-C3/C6；23 §1.2 L44-45、§5.2 L721。任何 commit 异常/句柄失效→冻结→重开→claim 新 epoch→**先 RecoverStore**→才查 ledger 回答是否提交；返回 `{committed, recovered:true, effects:[]}`；禁止账本重放 effects；prepared 重建链写明（27 §2 L85）。 | 小残余：已提交的 `PrepareSampling` 经恢复 sweep 会把刚建的 prepared attempt 改成 failed_pre_send；27 §2 step4 说“按 §1.4 重建结果给调用方”可能被实现成返回 REQUEST_PLAN（对已终态 attempt）——应返回状态/要求新 run（P2-N4）。 |
| P0-3 WorkingState 活性锁死 | **partial** | 27 §3.1（model `retire`、host 上限 6/12 与宿主退役、host 不再要求模型回显）、§3.3（stateAlloc=0.50·handoff；maxAtoms 联动；summaryMaxOutput 联动）；24 §2.3 L107、§3.1 L124、§3.2 L136-139/154。原始 160×160/4096 反例关闭。 | 新 P0-N1（继承 user_quote 回显矛盾）使 P0-3/P0-4 的修复路径本身不可执行；另 P1-N1（user_quote 永久原子容量）、P1-N2（maxAtoms 公式按 80 tokens/ref 低估，refs 实际可达 480 tokens/条；min clamp 6 可超小额 stateAlloc；“约 18”实算 15）。 |
| P0-4 长用户硬约束不可表达 | **partial** | 27 §3.1 L100-101、§3.2；24 §3.2 step5 L151（`maxUserQuoteTokens=480` 独立、hardConstraints/objective 仅 user_quote/host、可拆多条 verbatim）；24 §4.2 retained 优先 user_quote 引用消息。300-token 约束作为一条 user_quote 可表达。 | ① 与 P0-N1 叠加：user_quote 原子第二轮必须回显却无合法 authority → 该机制实际不可持续。② >480 tokens 需拆段，但 `maxUserQuoteAtoms=8`（27 §3.3 L138）且“不要求覆盖全文”→ >3840-token 的单个约束至多永存 8 段，余下部分可丢失且校验不报错。③ 永久 user_quote 总量无独立子预算、不可淘汰；与 stateAlloc/summary 反推下限冲突见 P1-N1。 |
| P0-5 默认预算互超 | **closed** | 27 §3.3 L131-147：0.50/0.12/0.25 + templateMargin≈13%；state≤stateAlloc、summary≤summaryAlloc、template≤templateMargin；retained 在 state+summary 实际定后以 `min(retainedAlloc, retainedRemaining)` 选择；final gate 断言；`>` 统一。 | P2：`templateTokens=estimate(renderPacketTemplateEmpty)` 不含每条 retained 的 `<user_message seq...>` 包装/截断标记的逐条开销（24 §4.2 L209 的“估算渲染 token”未明确含包装）；模板余量 1560 在 state/summary/retained 用满时须吸收全部逐条包装，属边界风险而非必现。 |

---

## 2. P1 逐条关闭状态（33 的 34 条编号）

| P1 | 状态 | 处置后位置 / 残余 |
| --- | --- | --- |
| P1-1 Prepare 条件/≥> | **closed（规范）** | 27 §4.1 L182-202、§4.1 L203；23 §4.4 L505-514；22 §5.3 L214-220。残余 P2 漂移：24 §5.1 L292 仍 `≥ threshold`；25 §1 L44 仍 `≥ threshold`；22 §5.3 手动“无新内容且不超预算→清 flag NO_WORK”未写 `active_run==null` 前置（27 要求），active run 下会与 27 的 BLOCKED_BUDGET 分歧；23 §4.4 L516 仍写旧 `estimateTokens` 名。 |
| P1-2 CancelRun 与 idle job | **closed** | 27 §4.3；23 §4.9 pre L571（含 `compaction_jobs.state='running'`），step3 L575。残余 P2：CAS 谓词仍写“不强制 active_run_id=:runId…若 runId 非空则必须匹配”，27 §4.3 也留“（或按 pre 分支断言）”，非唯一 SQL。 |
| P1-3 compaction unknown 不阻塞 | **closed** | 27 §4.1 L204、§4.2 L218；22 §8.2 L336、§11 L431；23 §4.9 L575、§4.17 L682，§6#6 L762。残余 P2：22 §8.2 L352 仍写“不阻塞常规采样？需记录；见 §8.4”（问号未清）；23 §4.14 未写非阻塞。 |
| P1-4 summary_delivery_unknown | **closed** | 27 §2 L87；22 L336/431 已删名；23 §4.17 L679；CHECK 仍 11 值无该名。 |
| P1-5 阻塞枚举 | **closed** | 27 §4.1 L173-175；23 §4.3 L495、§4.4 L501、§6#6 L762；22 §5.3/§6.3 INV-A1。`HasUnresolvedTurnDelivery` 四态共享。 |
| P1-6 幂等读写在事务/视图 | **closed** | 27 §1.2 L36-44；23 §1.2 L41-45；`state_version` 只真实变更递增；`CommittedView` 不缓存 ledger（27 §5.3 L261）。 |
| P1-7 REQUEST_PLAN/ledger | **closed** | 27 §1.4 L63-67（≤4KiB 信封；重建不新建 attempt）；23 §1.2 L44。残余 P2-N4：CommitUnknown 已提交 Prepare 经 sweep 后重建结果语义。 |
| P1-8 Arm 覆盖 Prepare meta | **closed** | 27 §4.2 L217、§5.4；23 DDL `arm_meta_json` L197、§4.5 L525-530（只更新 arm_meta_json）；25 仍写 request_meta 含 wireHash（P2 漂移）。 |
| P1-9 compaction arm 窗口/pre-arm 失败 | **closed** | 27 §4.2 L209-214；23 §4.5 L527、§4.7 L554。Arm 按 kind 取 summaryProfile；FailAttempt(pre_send) 允许 prepared；job failed/fail_count/保留 flags。 |
| P1-10 availability 失效锁死 | **closed** | 27 §3.1 L102（v1 不降级；已安装引用永久根；external 缺失→PROJECTION_UNAVAILABLE 只读）；22 §9.2 L404 INV-W3 改写。残余与 P1-15 相关：validator“继承 refs 仍复核”与预加载键集不匹配（见 P1-15）。 |
| P1-11 继承 manifest/parent/证据 | **closed** | 27 §3.4 L152-153；22 §14.2 L526、INV-K3 L365；23 §6#11 L767、#12 L768（允许祖先/父 branch）。 |
| P1-12 GC 根漏 JSON 引用 | **partial** | 27 §5.1 L230-245；23 DDL `payload_refs` L359-366、§4.15 L667-668。引用表/不变量扫描已定义。**残余（P1）**：23 §5.3 `CommittedView` L725-747 没有 `payloadRefs` 映射；§4.15 说“actor 基于 committed view 计算…由 payload_refs 引用到的 ids”，但 reducer 纯同步、不能事务内任意查询 → GC 闭包按现文字不可实现。需在 CommittedView 增 `payloadRefs`（或定义 GC 在读事务中算闭包后作为纯输入传入 reducer）。另 `attempts.request_meta_json/arm_meta 引用` 未给结构化格式。 |
| P1-13 GC/512MB | **closed（作为 v1 显式限制）** | 27 §5.2 L247-250：v1 不自动删历史/审计；quotaBytes 默认 256MB/session；Enter/ClearStoragePressure 内部命令；storage_pressure 下 AcceptInput/Prepare 返回 STORAGE_PRESSURE；其余允许。残余 P2：23 无 Enter/ClearStoragePressure 命令 spec（pre/post/effects）；quota 计量口径未给公式。 |
| P1-14 预算公式/options 校验 | **closed（规范）** | 27 §3.3 L122-147；24 §3.2 step7 L156、§5.1 L294。残余 P2 漂移：24 §3.2 step2 L136 仍 `maxAtomTextTokens=160`/`maxRefsPerAtom=6`（27 为 120/3）；24 §3.1 L127 仍旧 `min(4096, …)` 默认；24 §3.2 step1 L135 "约 18" 与公式实算 15 不符；24 §8 未决点 3/4 仍停留旧版。 |
| P1-15 chooseSafeCut/预加载 | **open（P1）** | 27 §3.5 L162 预加载键集 = base manifest state/summary + `safeCut` 范围 item 文本 + 全部 seq≤safeCut 的 **user_message** 文本 + host 派生元数据；但 24 §3.2 step4 L143-146 仍要求“**继承 atom 的 refs 仍复核可用性**、quote 精确子串、external 缺失→E_REF_MISSING”，且继承 refs 可在更早前缀。**反例**：上一轮 manifest 覆盖 1..20，某继承 model atom 的 ref 指向 seq 8 的 `assistant_message` 或 `tool_result`；下一 job 范围 21..30；预加载键集不含 seq 8 的非 user 项文本 → validator 无法复核（误报 E_REF_MISSING 或静默跳过复核，二者均违背某条文字）。需二选一并写死：预加载所有 base 非宿主 atom 的 ref item 文本（量小：≤maxAtoms×maxRefs+userQuote/host refs），或明确继承 refs 只校验 itemId 存在/seq≤safeCut，不重验 quote 文本（v1 永久根策略）。另 27 §3.5“预加载期间 actor 不交错命令”与 23 §1.3“effect-gating 命令仍排队优先”措辞冲突（是否允许打断预加载；若允许，快照一致性前提要写）。 |
| P1-16 sealed 幂等/冲突审计 | **closed** | 27 §1.3 L53/60；23 §4.11 L606-608（幂等先于 batch-open）、§4.6 L538-540（冲突独立审计）。 |
| P1-17 重复回执幂等键 | **closed（规范）** | 27 §1.3 L48-58 表（FailAttempt/ResolveToolOutcome/ResolveDeliveryUnknown/RecordCompactionOutput/SendArmed 签名与行为）。残余 P2：23 §4.8 L565-567 未同步签名/幂等（仍 `NOT_UNKNOWN`）；ResolveToolOutcome 输入的 `resultHash` 来源未写（宜=resultPayload.contentHash）；23 §4.7 只写签名含 errorCode（可空）。 |
| P1-18 epoch fencing | **closed（信封方案）** | 27 §1.1 L22-32；23 §1.1 L65、§1.4；`branches.epoch` 常量 1 已声明不承担 fencing。残余 P2：27 选择不增 attempts/tool_calls 执行 epoch 列；`CancelRun` 无 runId/generation，旧 UI/旧 execution 若取当前 epoch 重发仍可取消新 run（state guard 不覆盖）；建议 CancelRun 加可选 `runId` 并校验 generation。 |
| P1-19 job limits/prompt/metrics 列 | **closed** | 23 DDL `options_json/metrics_json/prompt_version/prompt_hash` L236-239、`attempt_id UNIQUE`；27 §4.2 L216-217、§5.4；validator 只读 job.options_json（23 §4.13 L640）。残余 P2：27 §4.2 写 `prompt_version/prompt_hash NOT NULL`，DDL 与 §5.4 ALTER 为可空；`options_json DEFAULT '{}'` 与“Prepare 固化”矛盾。 |
| P1-20 INSERT…SELECT rowcount | **closed** | 27 §4.3 L224；23 §4.10 L592（逐条 INSERT + 同事务 `SELECT COUNT(*)`）、§5.1 L710（逐条 execute）。 |
| P1-21 初始化三态 | **closed** | 27 §5.3 L254-258；23 §5.1 L709-712（三态 + 两阶段 fallback + T16 门槛）。残余 P2：两阶段 fallback 中途崩溃留下部分表→按三态只读 `SCHEMA_PARTIAL`，不可自愈（fail-closed，可接受但应在文案/UI 说明需人工重置）；`user_version=0 && seed 为空` 与 `user_version=1 && seed 缺失` 的判定边界仍略含糊。 |
| P1-22 payload_hash/内部 txn | **partial** | `payload_hash={type,payload}` 排除 txnId/epoch/now/派生 id（27 §1.1 L32）；持久 ID 派生公式（L31）；重试同 txnId 同 ID。**残余（P1）**：内部命令（init/claim/recover）的 txnId 命名规则与 actor_epoch 未定义——27 §1.1 L30 只说“actor 自己用当前 epoch 构造”，但 init 发生在 `writer_epoch` 递增之前（23 §5.1 L710 初始化 `writer_epoch=1` 并写 txn_ledger，L714 首次打开又 +1），init txn 的 `actor_epoch` 取 0 还是 1 未定；claim/recover 重试的 txnId 是否稳定（重开需新 ID 还是同 ID）未定；23 §6#16 L772 “actor_epoch 与 meta.writer_epoch 一致”字面仍不成立（历史行保留旧 epoch，应表述“提交当时一致，最新行=当前”）。 |
| P1-23 prepared 安全重发链 | **closed** | 27 §2 L85；27 §4.2 L209-212；22 §5.3/§15 基本一致（22 §6.1 仍旧——P2 漂移）。 |
| P1-24 archived branch 封口 | **closed** | 27 §3.4 L154；23 §4.11 L623、§4.10 L596；22 §4.2 L170、§14.2 L526。 |
| P1-25 RequestCompaction blocked/retry | **closed** | 27 §4.1 L203、§4.3；23 §4.12 L631-635。 |
| P1-26 输出契约 22/24 | **closed** | 22 §8.2 L338 已改为 `{schemaVersion,atoms,retire,summary}`；24 §3.1/§3.2；27 §3.2。 |
| P1-27 host atom 缺省矛盾 | **closed（规范）/ 24 旧句仍在** | 27 §3.1 L96-99、§3.2 L115-116；24 §3.1 L124-125、§3.2 step3 L139/step6 L154 已统一“host 不来自模型输出”。**残余 P2（但危险）**：24 §2.3 L115 仍写“模型不可删除/改写 host atom：输出中缺 id → E_BASE_ATOM_DROPPED”，与同文件 L107/L139 直接冲突；24 §7 负对照 #3 只涉及 hardConstraint（user_quote），无冲突。应删除 L115 旧句。 |
| P1-28 hardConstraints model 不可达 | **closed** | 27 §3.1 L100；24 §3.2 step5 L151（无 model hardConstraints/objective；提议放 findings/decisions）；24 §2.2 L96 仍旧措辞（“宿主改写为 user_quote…”），P2。 |
| P1-29 审计列/唯一约束 | **closed** | 23 DDL：`recovery_runs.finished_at/actor_epoch`、`gc_runs.state/completed_at`、`inputs.accepted_seq UNIQUE`、`manifests.covered>=1`、`attempts.response_id` 部分唯一索引、`attempts.job_id` 索引、`jobs.attempt_id UNIQUE`、`payload_refs` 均已并入；27 §5.4。残余 P2：`tool_batches.attempt_id` 仍无唯一/索引（CompleteAttempt 重放重建用）；`attempts.response_id` 唯一索引与 §6#6“provider 复用 responseId 另行归一化”需保证 adapter 归一化先于索引冲突。 |
| P1-30 metrics/审计/上限 | **partial** | 27 §1.4 L67（events/validation ≤16KiB、ledger ≤4KiB）；§4.2 L216（metrics_json 所有终态）；23 §4.13 L647/649/653/645 写入 metrics；24 §6。**残余（P1/P2）**：27 §4.2“所有终态（installed/failed_validation/stale/late）”未列 `cancelled` 与传输失败/recovery 失败；23 §4.7 L558（FailAttempt compaction 失败）不写 `metrics_json`；§4.14 CancelCompaction 不写；§4.9 step3 job cancelled 不写；§4.17 recovery job failed 不写。INV-K6 要求所有压缩任务（含取消/传输失败）留 before/after/原因/installed 审计——只能落到 events。另 24 §6 L341 仍写“before 为安装前投影的估算（含 pending 输入? 记录）”，27 已规定 pending 单列不计 saved，24 未同步（P2）。 |
| P1-31 RecordCompactionOutput 事务/预加载/raw | **closed** | 27 §4.2 L214-215、§3.5；23 §4.13 L639-647（raw only、responseHash 强制、幂等最先、同一写事务、stale 写 raw/response/metrics）。残余 P2：stale 分支未明写 INSERT raw payloads 行才设 response_payload_id；24 §3.3 L162 写 validation_json“不硬切正文”与 27 的 16KiB 截断冲突（27 优先）。 |
| P1-34 UTF-16/lone surrogate/offset | **closed** | 27 §3.5 L156-161；23 §1.3 L54-56；25 §2.1（code point）。残余 P2：24 §5.1 L296 仍写“遍历 UTF-16 码点”（与 code point 口径字面混淆）；24 §5.1 L300 旧 estimateProjection 说明未替换。 |
| P1-35 external 上界/校准/safety | **closed（规范）** | 27 §3.3 L141、§3.5 L163；25 §2.1 L68、§2.2 L83-84（safety 默认=10% window；cal_v1）。上界 `ceil(sizeBytes/2)+8` 对 est_v1 最坏 0.5 token/byte（ASCII 符号）+4 overhead 成立（前提：sizeBytes=文本 UTF-8 字节）。残余 P2：25 §2.1 L68 仍带“设计：…?…**将此规则补入 design/23**”待办语气；25 §7#4 仍列“summary 默认推导需冻结”（27 §3.3/§5.5 已冻结）。 |
| P1-36 output 幂等/job-attempt 归属 | **closed** | 27 §1.3 L56、§5.4；23 §4.13 L641（幂等先于 job.state）；`attempt_id UNIQUE`、`attempts.job_id` 索引。 |

---

## 3. 是否仍阻塞宿主模型第一版

**是。至少 1 个 P0（新引入）必须先修；另有约 6 个 P1 残余建议在宿主模型实现前冻结，否则模型会照规范实现出一个“第二轮压缩必失败”或“GC 无法计算”的状态机。**

### 3.1 新 P0-N1（必须修，阻塞宿主模型第一版）：继承 `user_quote` 原子在下一轮压缩没有合法输出形式

**矛盾三方文字（现稿）**：
- 27 §3.2 L116：“`atoms` 中 `authority` 必须为 `"model"`（模型提交值）；宿主按 3.1 对 objective/hardConstraints 升级为 user_quote。”
- 24 §3.1 L125：“`authority` 输出必须为 `model`（模型不得写 user_quote/host）”；24 §3.2 step3 L140：“inherited atom：family/text/**authority**/refs（canonical）必须与 base 相同 → 否则 `E_IMMUTABLE_CHANGED`。”
- 27 §3.1 L95：非宿主 atom（含 user_quote）必须由模型输出“逐字不可变字段一致”；24 §3.2 step5 L151 的升级只针对**新 atom**。

**反例（必然发生）**：第 1 次压缩，模型输出一条 `family='hardConstraints'`、`text === quote` 的用户原句 atom（`authority:"model"`）；校验通过，宿主按 step5 升级为 `authority='user_quote'` 写入 WorkingState/manifest。
第 2 次压缩，baseState 里该 atom 是 `user_quote`。模型必须把它放进 `atoms`（否则 `E_BASE_ATOM_DROPPED`；user_quote 不可 retire/supersede/改状态）。模型写 `authority:"user_quote"` → 违反 27 §3.2/24 §3.1“输出必须 model/不得写 user_quote” → `E_MODEL_FORBIDDEN_FIELD`（或按 27 §3.2 L115 的“禁止字段”列表——列表写的是 `authority='host'`，但 L116 明确 must be model）。模型写 `authority:"model"` → step3 比较 base `authority='user_quote'` ≠ `'model'` → `E_IMMUTABLE_CHANGED`。
**两条路都失败；且 `E_CONSTRAINT_NOT_QUOTE` 又阻止把它作为 model atom 留在 hardConstraints。** 于是只要 WorkingState 里存在任何 user_quote（objective 或 hardConstraints 第一条几乎必有），**此后每一次压缩的任何候选都会失败 → 两次后 `compact_blocked=1` → 长会话无法继续压缩**。这使 P0-4 的整个“user_quote 永久保留”修复不可用，也推翻 27 §3.3 L148 的活性声明。

**最小修订（必须冻结成唯一规则，建议方案）**：
1. 模型对**所有** atom（继承与新）提交时 `authority` 固定写 `"model"`；`authority` 不参与“继承不可变”比较（只比较 family/text/refs；status 按规则；supersedes/reason 按规则）。
2. 校验器先按 `id` 判定继承：`id ∈ base` 时以 `base.authority` 为最终 authority（user_quote 保持 user_quote；model 保持 model）；新 atom 按 step5 升级；host atom 不来自模型输出。
3. step3 的 `E_IMMUTABLE_CHANGED` 字段集改为 `{family, text, refs}`（authority 由宿主归一化，不可由模型改变）；step5 只对“新 atom”执行升级。
4. prompt 里补一句：“继承的 user_quote 原子原样回显 family/text/refs 与 status，authority 固定填 `model`，宿主保留其 user_quote 权威，不会降级”。
5. 负对照：第 1 次安装含 user_quote hardConstraint → 第 2 次压缩同 atom 正确回显并安装成功；把继承 user_quote 的 authority 写成 host 仍拒绝。
6. 同时修正 27 §3.2 L115 的禁字段列表与 24 §3.1 的“authority 必须 model（模型不得写 user_quote/host）”表述，使之与继承归一化一致（模型写 user_quote 对继承项可接受或拒绝，二者只能选一，建议统一要求始终写 model）。

### 3.2 仍需在宿主模型第一版前冻结的 P1 残余

| 编号 | 严重 | 问题 | 建议最小修订 |
| --- | --- | --- | --- |
| P1-N1（承 P0-3/4） | P1（长程必现） | **永久 user_quote 原子无容量上限/无淘汰，与固定 stateAlloc、summaryMaxOutput 反推 stateAlloc、maxUserQuoteAtoms=8 冲突。** 反例：handoff=12000、摘要模型 maxOutput=4096 → stateAlloc 上限 = floor((4096−1440−1024)/2)=816（27 §3.3 L140）；两条 480-token 的 user_quote 约束（960 + 渲染开销）即超 816，且 user_quote 不可 retire/supersede → 永久 `E_OVER_BUDGET` → 两次失败 `compact_blocked`。即使 stateAlloc=6000：8 条×480=3840 + host 上限 12 条 + 若干 model atom 亦可超 6000，且 base user_quote 无法压缩。另 >3840-token 的单约束需 >8 段，`maxUserQuoteAtoms=8` 截断且“不要求覆盖全文”。 | ① 在 stateAlloc 内设独立 `userQuoteAlloc`（如 0.35×stateAlloc）与 `hostAlloc`，`maxUserQuoteTokens/maxUserQuoteAtoms` 由它推导，maxAtoms 只分配剩余；② 固定 `stateAlloc` 下限或让 summaryMaxOutput 上限只触发 E_OPTIONS/下调 summaryAlloc+retained，不得把 committed 的不可退役 base state 挤到装不下（或在校验前算 `baseIrreducibleTokens`，超则返回确定性 `HARD_CONSTRAINT_OVERFLOW`/`BLOCKED_BUDGET` 且**不**消耗 fail_count、不置 compact_blocked）；③ 冻结长约束超限时的产品行为（拆段到上限→覆盖校验；或明确“超上限部分只留历史/retained 并 UI 明示”）；④ 27 §3.3 L140 “E_OPTIONS（或…调低 stateAlloc…取较小值）”二选一写成唯一流程。 |
| P1-N2（承 P0-3） | P1 | **maxAtoms 公式按 `maxRefsPerAtom*80` 计 refs，而 validator 允许每 ref quote 480 chars（CJK≈480 tokens）；每 atom 最坏 ≈120 + 3×480 + 渲染开销 ≈1600 tokens，15 个 atom 可达 ~24k >> stateAlloc 6000。** `maxHostAtomsTotal=12`、`maxUserQuoteAtoms=8` 未计入 maxAtoms；min clamp 6 在小 stateAlloc（如 816）下 6×120=720 + refs 已可超预算；24 §3.2 step1/§3.4 写“约 18”但公式=15。模型按 prompt 公布的 limits 填满仍 E_OVER_BUDGET → 消耗两次 fail → blocked。 | 用最坏真实值推导：`perAtom = maxAtomTextTokens + maxRefsPerAtom × refRenderTokenCap + renderOverhead`；要么把引用在 packet 中截断到固定预算（如 ≤80 tokens 渲染，保存完整 quote 于结构），要么 maxAtoms 按 480 tokens/ref 算并把 host/userQuote 子预算扣除；同步“约 18”数值与 prompt limits。 |
| P1-N3 | P1/P2 | **`estimateProjectionUpperBound` 无字段级定义。** 27/23 只说 item 用 `ceil(sizeBytes/2)+8`；Prepare 不能读文本时，当前 handoff（working_state/summary/retained）、suffix、pending、template、system/toolSchemas、messageOverhead 各怎样取上界未写（24 §5.1 L300 仍是旧 `estimateProjection` 说明，且 L292 `≥`）。 | 在 24 §5.1/27 §3.3 写一个逐项公式：handoff/state/summary/retained 用对应 payload `sizeBytes` 上界（或未读文本时 `max(stateAlloc,payloadUpper)`）、suffix/pending 用 item/input payload 上界、template 固定常量估算、system/toolSchemas 用 options、每条消息 +4；说明校准/安全余量只在 Arm 实测；给出与最终 gate 的一致性证明。 |
| P1-15（仍 open） | P1 | 预加载键集漏继承 refs 指向 covered_from 之前非 user 项；与“继承 refs 仍复核”冲突；预加载是否可被 effect-gating 命令打断措辞冲突。 | 见 §2 P1-15 行的两个二选一方案；二选一写入 27 §3.5 与 24 step4；预加载期间冻结“不交错”（建议）或写明“可被打断但 payload 不可变保证一致性”。 |
| P1-12 残余 | P1 | `CommittedView` 缺 `payloadRefs`，GC 闭包无法在纯 reducer 中计算；`attempts.request_meta/arm_meta` 的 payload 引用无结构格式。 | 23 §5.3 增 `payloadRefs`（及必要时 `ownersRetention`）；或把 GC 定义为读事务算好闭包后以纯数据传入 `RunGc`；把 request/arm meta 的 payload 引用限制为枚举字段或禁止其内嵌 payload id。 |
| P1-30 残余 | P1/P2 | cancelled/transport-failed/recovery-failed job 不写 `metrics_json`；27 §4.2“所有终态”列表未含 cancelled；23 §4.7/§4.9/§4.14/§4.17 未补 SQL。 | 在 FailAttempt(compaction)、CancelCompaction、CancelRun 的 job→cancelled、RecoverStore job→failed 处同事务补 `metrics_json`（before 取自 Prepare、after=null、retryCount、失败/取消原因、installed=false）；27 §4.2 改“所有终态（installed/failed_validation/failed/stale/cancelled/rejected/late）”。 |
| P1-22 残余 | P1/P2 | init/claim/recover 的 txnId 命名与 actor_epoch 未定义；invariant #16 字面不成立。 | 27 §1.1 增：`init:<schema>`、`claim:epoch:<newEpoch>`、`recover:epoch:<newEpoch>`（或重试复用同 id 的规则）；init txn actor_epoch=0/1 明确；23 §6#16 改为“每条 ledger.actor_epoch=提交时 meta.writer_epoch；最新行=当前”。 |
| P1-N5（接 recovery） | P1/P2 | RecoverStore 对 `prepared`（从未发送）的 compaction job 也 `fail_count=before+1`；两次“建 job 后崩溃”即 `compact_blocked=1`，与 22 §8.2“prepared 未发送可安全重试”及 fail_count 只记传输/校验失败不一致。 | 决定并写死：恢复取消 prepared job 不计数（推荐，因其未产生任何模型调用）；armed→delivery_unknown 计数；FailAttempt(pre_send)（Arm 门拒绝）是否计数也一并写清（建议计数并设上限或 E_OPTIONS 提前挡）。 |

### 3.3 新 P2 / 文档漂移（不阻塞，但建议冻结前清理）

| 编号 | 位置 | 问题 |
| --- | --- | --- |
| P2-N1 | 27 §1.2 L38；23 §1.2 L41；22 §2.1 | 同 txnId 不同 hash 的处置“只读/告警内存态”不唯一；建议只拒绝+告警（不置只读），否则一个客户端复用错误即可把整个会话置只读直到重启。 |
| P2-N2 | 24 §3.4 L166 | prompt 写“不输出支持性/权威字段”，但 schema 要求必填 `authority:"model"`；应改为“authority 固定填 model；不得输出 supportStatus/provenanceValid/verified 或 user_quote/host 权威”。 |
| P2-N3 | 27 §1.3 L51；23 §4.6/§4.11 | 业务键重放（新 txnId 同 responseHash / 同 resultHash）的“返回既有结果”重建来源未定义：CompleteAttempt 的 itemId/batchId 由原 txnId 派生，新 txnId 下须从 committed 行（items.meta.attemptId / tool_batches.attempt_id）反查；建议明确每命令 replay 结果 schema 与查询路径，并给 `tool_batches.attempt_id` 索引。 |
| P2-N4 | 27 §2 L77-82、§4.1；23 §4.17 | CommitUnknown 已提交 `PrepareSampling` 经 RecoverStore 后 attempt 变 failed_pre_send（或 cancellation），27 §2 step4 仍写“按 §1.4 重建结果”；应返回 `{committed:true, outcome:'prepared_attempt_recovered_failed', attemptId, requiresNewRun:true}`，不返回 REQUEST_PLAN；orchestrator 须走新 BeginRun→Prepare 链。 |
| P2-N5 | 27 §4.2 L216 vs 23 DDL L236-239/§5.4 | `prompt_version/prompt_hash` 27 要求 NOT NULL，DDL/ALTER 可空；`options_json` 有 `DEFAULT '{}'` 与“Prepare 固化”不一致；统一 NOT NULL 或文档改可空+断言。 |
| P2-N6 | 23 §4.1 L479 | 输入含 `inputId?`（调用方提供）与 27 §1.1“所有持久 id 由 txnId 派生”冲突；删去或明确“仅校验/忽略”。 |
| P2-N7 | 23 §4.15 L669 vs DDL L? | `gc_runs.state` DDL 默认 `'completed'`，命令写 `'in_progress'→'committed'`；取值/默认/CHECK 对齐。 |
| P2-N8 | 24 §4.3 L257 | Atom 渲染仍带未决问句（“quote 前80 chars?”/“完整 quote 会耗 token”）；渲染长度直接决定 refs 预算（P1-N2），必须冻结（建议：引用渲染固定上限如 120 字符 + 完整 quote 在结构/审计中；或完整 quote 并计入 per-atom 预算）。 |
| P2-N9 | 24 旧句 | §3.2 step2 L136 仍 160/6（27=120/3）；§3.1 L127 旧 min(4096,…)；§5.1 L292 仍 `≥`；§2.3 L115 host atom 缺失→E_BASE_ATOM_DROPPED（与 §3.2 矛盾）；§8 未决点 3/4 过期。删/同步。 |
| P2-N10 | 25 旧句 | §1 L44 `≥ threshold`；§2.1 L68 带“设计/待补入 23”TODO；§7#4 已由 27 冻结。同步。 |
| P2-N11 | 22 旧句 | §8.2 L352 “不阻塞常规采样？需记录”；§5.3 手动无新内容清 flag 未写 active_run==null（与 27 分歧）；§6.1 未同步 FailAttempt(pre_send) 允许 prepared、arm_meta、effects=[]（27 优先）；§11 未写“任何 commit 异常即重开+epoch+RecoverStore”（§2.2 已写）；§12.3/§9.2 仍“spill 缺失→证据 unavailable”（v1 应为只读 PROJECTION_UNAVAILABLE）。同步以免实现者按旧文。 |
| P2-N12 | 27 §3.2 L109 | `supersedes` 引用的 base 可“在 retire 中或 status=superseded”；retire 是移除不是取代，语义重叠；建议 supersedes 只能引用“未 retire 且本输出被标 superseded”的 base；retire 的 atom 不得被任何新 atom.supersedes 引用。 |
| P2-N13 | 23 §4.5/§4.7/§4.9/§4.14 | CancelRun 的 CS 更新/SQL 归属谓词仍带“若 runId 非空则必须匹配”的软措辞；CancelRun/CancelCompaction 清 flags 的精确组合与 27 §4.3 不一致处（CancelCompaction 条件性清 manual/overflow）需写 SQL/伪代码。 |
| P2-N14 | 23 §4.7 L558 / §4.17 L686 | 27 §4.2 说 compaction 失败写 metrics/原因；23 §4.7 未写 metrics_json；recovery fail_count 见 P1-N5。 |
| P2-N15 | 24 §6 L341-343；27 §4.2 L216 | `before` 是否含 pending：27 规定 pending 单列不计 saved，24 仍“含 pending 输入? 记录”；同步 before/after 定义并写进 metrics schema。 |

---

## 4. 建议的最小收口顺序（Round 4）

1. **P0-N1（必做）**：27 §3.1/§3.2 + 24 §3.1/§3.2 step3/step5 统一继承 `authority` 归一化与 `E_IMMUTABLE_CHANGED` 字段集；补第 2 次压缩回显 user_quote 的正/负向量。
2. **P1-N1/N2、P1-N3（预算与活性）**：在 27 §3.3 冻结 `userQuoteAlloc/hostAlloc`、maxAtoms 真实最坏公式、stateAlloc 下限与 summaryMaxOutput 唯一流程、`estimateProjectionUpperBound` 逐项公式；同步 24 §3.2/§4.2/§5.1；测试 4096/8192 摘要输出 + 6–8 条长约束 + 12 host atoms 的安装/续压。
3. **P1-15、P1-12 残余（可实现性）**：冻结继承 refs 复核策略与预加载键集；CommittedView 增 `payloadRefs`（或 GC 输入）。
4. **P1-22、P1-30、P1-N5（审计/幂等内部命令）**：internal txnId/epoch；cancelled/failed job metrics；recovery fail_count 规则。
5. **P2 清理**：按 §3.3 同步 22/23/24/25 旧句（尤其 24 §2.3 L115、§3.2 step2、§3.1 L127、24 §4.3 L257；27 §4.2 NOT NULL vs DDL；23 §4.8）。
6. 上述完成前：宿主模型**不应**按现 27+24 实现 validator（否则继承 user_quote 必挂、注入 4096 摘要模型会触发永久 blocked）。P0-1/P0-2/P0-5 与已关闭 P1 可以先进入模型实现与测试向量。

---

*复核基于 2026-12-31 上述行号快照；design/22-27 仍在并行编辑，若某条残余在最新稿已修，请以本表条目名（P0-N1、P1-N1…）逐项核对后关闭。*

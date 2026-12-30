# 设计 24 — WorkingState、压缩候选契约、投影与预算算法（v5 实现规格第二部）

时间：2026-12-31 UTC（Round 2）
状态：实现前规格候选；与 `design/22`、`design/23` 共同构成 v5。未经对抗复审与宿主模型验证前不授权写 ArkTS 应用内核。
依据：`design/22` §8-§13、`design/23`、`research/25`（支持性边界）、`research/30`（Codex 核验）。
**规范性修订**：`design/27-v5-spec-amendments-a.md §3/§4` 关闭 `research/33` 的 P0-3/4/5 与相关 P1；本文件与 design/27 冲突处（模型输出契约 `{schemaVersion,atoms,retire,summary}`、host atoms 由宿主合并/不要求模型输出、model atom retire、user_quote 长度分离、预算 0.50/0.12/0.25/模板余量、retained 在 state+summary 定后重算、maxAtoms/summaryMaxOutput 联动、availability v1 只读、UTF-16 单位）以 design/27 为准。
**规范性修订 B（最高优先）**：`design/28-v5-spec-amendments-b.md` 关闭 `research/35` 的 P0-N1/P1-N1..N5/P1-15；与本文或 design/27 冲突处（模型输出中所有 atom 写 `authority:"model"`、继承 atom 的 authority 由宿主保留 base、不可变比较仅 `{family,text,refs}`；预算子配额 userQuoteCap/hostCap/modelCap；maxAtomTextTokens=120/maxRefsPerAtom=2/maxAtoms 按 264 最坏预算；quote 渲染 120 code unit；estimateProjectionUpperBound 字段公式；预加载与继承 refs 规则；payloadRefs 视图）以 design/28 为准。
**规范性修订 C（最高优先）**：`design/29-v5-spec-amendments-c.md` 关闭 `research/37` 的 P1-A..H（Turn 与 Compaction options 校验分离、handoff 自动夹取、working_states 四列容量检查、容量失败独立计数/停机、quote 显示 60 code unit 与 maxAtoms 10/host 5、estimateProjectionUpperBound 字段修正、CommitUnknown 作废判定、跨文件漂移清理）；冲突处以 design/29 为准。

---

## 0. 范围

本文件冻结：
1. WorkingState 的规范 JSON 与权威/引用/支持性模型；
2. 摘要模型输出契约、prompt 输入结构、`validateCompactionCandidate` 的精确校验顺序与错误码；
3. `chooseSafeCut`、保留用户原话选择、`HistoryProjection` 渲染格式；
4. token 估算 v1、校准锚点推导、预算阈值与分段账；
5. 压缩/投影 metrics 字段与负对照清单。

不包含（`design/25` 后续）：完整计费账/价值账/反事实成本实验设计、Provider reasoning 能力矩阵实测、真机基准。

---

## 1. 通用约定

### 1.1 文本与哈希

- 原文不做 NFC/NFKC、不 trim、不改换行；引用校验使用原始 payload 文本逐字符比较（UTF-16 码元序列一致）。
- `sha256Hex(text)`：同步纯实现，UTF-8 编码后 SHA-256 小写 hex；Node/ArkTS 同源测试向量。
- `stateHash = sha256Hex(canonicalJson(finalSnapshot))`，`canonicalJson` 按键字典序、无空白、数组保持原顺序。
- `promptHash = sha256Hex(promptText)` 记录在 attempt.request_meta_json。
- quote 上限 `maxQuoteChars = 480`（UTF-16 码元）；超过的引用需拆成多条较短引用或改用摘要描述；**不是摘要硬截断，而是单条引用格式约束**。

### 1.2 ID 规则

- Model 提供的 atom.id：`^[a-z][a-z0-9_-]{2,63}$`；新 atom id 不得与 base state 中已有 id 冲突。
- Host 派生 atom id：`host:<sha256Hex(sourceEventKey + ':' + family + ':' + text).slice(0,16)>`（确定性；同源事实不重复）。
- Atom 的 `id/family/text/authority/refs/sourceEventId` 一旦创建不可变；状态更新用 `status/supersededBy/reason/updatedVersion`；内容变更必须新建 atom + supersedes。

---

## 2. WorkingState 规范

### 2.1 顶层结构

```json
{
  "schemaVersion": 1,
  "branchId": "<manifest 分支>",
  "createdByJobId": "<job>",
  "baseStateId": "<parent state or null>",
  "version": 3,
  "hostFactsVersion": 1,
  "families": {
    "objective": [],
    "hardConstraints": [],
    "decisions": [],
    "findings": [],
    "openQuestions": [],
    "failedAttempts": [],
    "artifacts": [],
    "modifiedFiles": [],
    "verifications": [],
    "remainingSteps": [],
    "nextSteps": []
  }
}
```

`branchId/createdByJobId/baseStateId/version` 由宿主机在安装快照时写入（模型输出只含 `schemaVersion`、`atoms`/families、可选 `summary`）；`stateHash` 覆盖最终完整快照（含宿主写入字段）。

### 2.2 Atom

```json
{
  "id": "a_obj_1",
  "family": "objective",
  "text": "为 HarmonyOS 实现长期上下文内核",
  "status": "active",
  "authority": "user_quote",
  "supportStatus": "supported",
  "provenanceValid": true,
  "refs": [
    {"itemId": "item-uuid", "quote": "为 HarmonyOS 实现长期上下文内核", "quoteHash": "<sha256>", "offset": 12}
  ],
  "sourceEventId": null,
  "supersedes": [],
  "supersededBy": null,
  "reason": null,
  "createdVersion": 3,
  "updatedVersion": 3
}
```

字段精确规则：
- `family` 枚举见 2.1；`status`: `active|resolved|superseded|stale`。
- `authority`: `user_quote|host|model`（模型提交时只能是 `model`；宿主改写为 `user_quote` 仅当新 atom 满足 §3.4 的 exact quote 条件；host 只能由宿主派生器产生）。
- `supportStatus`: `supported|contradicted|insufficient|unknown`。只有宿主可写成 `supported`；`user_quote` atom（text 与一个 user_message 的 quote 完全相等且 provenanceValid）→ `supported`；`host` atom → 由派生器声明（结构性事实为 `supported`，不确定为 `unknown/insufficient`）；`model` atom 恒为 `unknown`（可保留模型提议的 `contradicted/insufficient` 仅用作显示？第一版统一 `unknown`，模型可用 text 表达不确定性）。
- `provenanceValid`: 宿主计算（refs 非空、全部 item 存在/可用、quote 精确匹配、quoteHash 一致、quote 长度合法）；`model` atom 仍须 `provenanceValid=true` 才可安装（INV-W2）。
- `status`: 新建为 `active`；继承 atom 只能 `active→resolved`（仅 authority=model）或 `active→superseded`（仅 authority=model，且必须提供 `supersededBy` 新 atom id 与 `reason`）；host/user_quote atom 状态不可被模型改变。
- `supersedes`: 新 atom 可列出被它取代的 base atom ids；这些 base atom 必须在输出中为 `status='superseded'`、`supersededBy=新 atom id`、`reason` 非空；被 supersede 的 base atom 必须是 authority=model。
- `reason`: resolved/superseded 时必填（非空，≤ `maxReasonChars=400`）。
- `createdVersion`/`updatedVersion`: 宿主写入（继承 atom 的 updatedVersion 仅当 status 改变时变为新 version，否则保持）；模型不能设置。
- `sourceEventId`: 仅 host atom 必填；model/user_quote atom 必须为 null。

### 2.3 宿主派生事实（host atoms）

**v1 生命周期（design/27 §3.1 + design/28 §2 + design/29 §3）**：host atoms 完全由宿主拥有——模型输出**不得包含** host atoms（`authority='host'` 或 id 以 `host:` 开头 → E_HOST_ATOM_FORBIDDEN）；校验器自动继承 base host atoms、合并新派生 host atoms，并按每 family 上限 `maxHostAtomsPerFamily=2`/总上限 `maxHostAtomsTotal=5`（由 hostCap=0.15*stateAlloc 与 perHostAtomBudget=164 推导）按 source seq 新→旧保留；超出者由宿主退役并记 `retiredHostAtoms` 于 manifest metrics；新 verification 同 subject 取代旧 host atom；模型不能阻止 host 退役。model atoms 通过输出 `retire:[{id,reason}]` 退役（仅 authority=model），退役记录进 metrics；user_quote atoms 不可退役/修改/被 supersede。**不再有“输出缺 host id→E_BASE_ATOM_DROPPED”规则**——host atoms 不来自模型输出。

在 `RecordCompactionOutput` 校验前，宿主基于 committed view 计算本次范围 `(covered_from..safeCut]`（及必要元数据）的确定性事实 `HostFact[]`：
- `deriveHostAtoms(view, job)` 的输入只含已提交表：tool_calls（terminal）、tool_batches（sealed）、inputs、attempts（completed turn）与本范围 tool_result items。
- 第一版确定性规则（可版本化扩展 `hostFactsVersion`）：
  1. **失败工具**：本范围内 call.state∈{aborted,unknown} 或 result_status='error'，且其 tool_result item 位于范围 → `failedAttempts` host atom，text=`Tool <name> (callId=<id>) result: <result_status>`，ref = 该 tool_result item 的精确 quote（`quote = tool_result 的文本前缀 <=480 chars` 或整段若短）；若文本为空用摘要文本自引用？——要求 quote 非空且是文本精确子串，因此若结果文本为空，host atom 不建 refs? INV-W2 要求 refs；改为引用 assistant tool_call args? 复杂。第一版规则：仅当结果文本非空且可截取合法 quote 时生成 host atom；否则不生成（不伪造）。
  2. **结构化验证**：tool_call.result_meta_json 含 `verification:{passed:boolean, checkKind, subjectHash}` 且 result_status='completed' → `verifications` host atom（text 由固定模板，supportStatus=`passed?supported:contradicted`，ref 指向 result item quote；仅当可生成合法 quote）。
  3. 其他 family 第一版不自动派生；`modifiedFiles/artifacts` 只能来自工具契约扩展，后续版本增加 `tool_effects` 结构化字段（必须版本化并测试）。
- Host atoms：模型**不输出** host atoms（输出中出现 authority='host' 或 `host:` id → E_HOST_ATOM_FORBIDDEN）；宿主自动继承 base host atoms（同 id 保持 base 字段不变）、合并新派生 host atoms 并按上限退役；模型输出缺少 host id 不报错（无 E_BASE_ATOM_DROPPED 于 host）。
- 宿主派生器本身用纯函数 + 测试向量（Node/ArkTS 同源）。

---

## 3. 压缩候选契约与校验器

### 3.1 模型输出 JSON（strict）

- 顶层只允许 `schemaVersion`, `atoms`, `retire`, `summary`（未知字段 → E_UNKNOWN_FIELD；`retire` 适用于 base 中 authority='model' 的 atom，user_quote 不可退役/supersede/改状态；host atoms 完全由宿主继承/退役/合并，模型输出 host atom → E_HOST_ATOM_FORBIDDEN）。`atoms` 是**所有未退役的继承 user_quote/model atom + 新增候选**的列表；除 `retire` 外缺失任一继承非宿主 atom → E_BASE_ATOM_DROPPED。示例 atom：`{"id":"a_1","family":"hardConstraints","text":"不要删除旧文档","status":"active","authority":"model","refs":[{"itemId":"item-uuid","quote":"不要删除旧文档"}],"supersedes":[],"reason":null}`。
- **所有模型输出 atom（含继承 user_quote/model 的回显）的 `authority` 必须写 `"model"`**（design/28 §1）；宿主不得写/不输出 host atoms；继承 atom 的最终 authority 由宿主保持 base.authority（user_quote 不会降级）；新 atom 按 §3.2 step5 升级。不可变比较字段为 `{family,text,refs}`（不含 authority）。
- `refs` 只需 `itemId` + `quote`（offset/quoteHash 可省略，宿主计算并回填；若提供则必须匹配）。
- 输出大小上限：rawOutput 的估算 token 必须 ≤ `summaryMaxOutputTokens`（由 Prepare 归一化并写入 job.options_json；推导/校验见 design/28 §2；若摘要模型输出上限不足 `2*stateAlloc+summaryAlloc+1024` → 归一化 E_OPTIONS，不挤压不可退役 base）；state JSON 估算 + summary + 512 也须 ≤ summaryMaxOutputTokens；超过 → E_TOO_LARGE。
- 校验严格 JSON：先 trim 首尾空白；允许外层恰好一对 ```json/``` 围栏则剥离（记录 normalization='fence'），否则直接 parse；任何 parse 失败 → E_JSON。禁止尾随内容。

### 3.2 校验顺序（`validateCompactionCandidate`）

输入：`{candidateText, baseState(empty if none), baseManifest, job, branchItems, payloadTextById(preloaded), hostAtoms, limits(options)}`。
返回：`{ok:true, finalSnapshot, summaryText, stateHash, retainedSeqs, metrics, normalizedCandidate}` 或 `{ok:false, errors:[{code, path, detail}]}`。任一错误 → 整个候选失败（不部分安装）。

1. **解析与大小**：E_JSON / E_TOO_LARGE；顶层只允许 `schemaVersion, atoms, retire, summary`（未知字段 E_UNKNOWN_FIELD；模型禁止字段/ authority='host'/host: id → E_HOST_ATOM_FORBIDDEN/E_MODEL_FORBIDDEN_FIELD）；`schemaVersion!==1` → E_SCHEMA。`atoms`/`retire` 必须数组；limits 只从 `job.options_json`（Prepare 固化）读取。`maxAtoms` 按 design/29 §3 推导（默认 stateAlloc=6000 → modelCap=2700 → maxAtoms=10，而非旧 160/18/9）。
2. **基础 schema**：每个 atom 必填 id/family/text/status/authority/refs；字段类型；id 正则；family/status/authority 枚举（**authority 必须写 "model"**；参见 design/28 §1）；`maxAtomTextTokens` 仅约束 authority='model' 的 atom text，默认 120；user_quote 用 `maxUserQuoteTokens`（默认 480）与 `maxQuoteChars=480`；refs 数组 1..`maxRefsPerAtom`（默认 2）；reason 长度 ≤400。错误 E_SCHEMA/E_ATOM_TEXT_TOO_LONG/E_TOO_MANY_REFS/E_STATE_CAPACITY。
3. **ID 唯一与继承集合**：
   - 输出中 id 重复 → E_DUP_ID。
   - base atoms：**非宿主（user_quote/model）的每个 base id 必须出现在输出中，除非 authority='model' 且在 `retire:[{id,reason}]` 中**；缺失 → E_BASE_ATOM_DROPPED；user_quote 不得 retire/改状态/supersede。**host atoms 不来自模型输出**（模型出现 host atom → E_HOST_ATOM_FORBIDDEN）；宿主自动继承/合并/退役（步骤 6），不要求也不允许模型输出 host atoms。
   - inherited atom：不可变比较字段为 `{family,text,refs}`（**不含 authority**；模型对继承项也写 authority="model"，宿主最终保留 base.authority）必须与 base 相同 → 否则 E_IMMUTABLE_CHANGED；sourceEventId 不属模型字段，忽略/必须无。
   - inherited atom 的 status 检查：base status≠active → 输出必须相同（E_ILLEGAL_STATUS）；active→resolved 仅当 base.authority='model'；active→superseded 仅当 base.authority='model' 且 supersededBy 指向一个存在于输出的新 atom 且该新 atom.supersedes 包含 base.id、reason 非空（否则 E_ILLEGAL_SUPERSEDE/E_BAD_SUPERSEDE）。
   - 新 atom（id 不在 base 且非 host: 前缀）：authority 必须为 `model`；createdVersion/updatedVersion/sourceEventId/supportStatus/provenanceValid 不得出现在模型输出（出现 → E_MODEL_FORBIDDEN_FIELD）；`supersedes` 只能引用 base 中 authority='model' 的 ids；被引用 base 必须在 `retire` 或在本输出中 status='superseded' 且 supersededBy 指向该新 atom；`supersededBy` 新 atom 必须 null；`status` 新 atom 必须 `active`（E_ILLEGAL_STATUS）。
4. **引用校验**（design/28 §5）：继承 atom 的 refs 仅校验 itemId 在本 branch 前缀存在、seq ≤ safeCut（或对应共享前缀）、payload 元数据存在；不重读 covered_from 之前的文本、不重验 quote（已安装快照受信，缺失 payload 元数据 → E_REF_MISSING；已安装引用缺失走 PROJECTION_UNAVAILABLE 只读）。新 atom 的 refs 必须做精确 quote 校验，文本从预加载集读取（见 design/28 §5）：
   - 每个 ref：itemId 必须存在于本 branch 的 `branch_items` 且 seq ≤ safeCut；新 atom 的 ref item 必须在本次新范围 `[covered_from, safeCut]`（模型只看到该范围；继承 refs 可在更早前缀）；否则 E_REF_ITEM_INVALID。
   - payload 文本可用（inline 或 preloaded external；external 缺失 → E_REF_MISSING）。
   - `quote` 必须为 item payload 文本的精确子串；否则 E_REF_QUOTE_MISMATCH。
   - 若 item 是 tool_result（或 assistant？）取完整 payload 文本；若 payload 是截断后模型可见文本，则 quote 只能来自该可见文本（完整原文在 full_result payload；第一版引用校验以模型可见 payload 文本为范围；full payload 引用需显式字段，后续版本）。
   - 计算 quoteHash/offset 回填；refs 重复（同 itemId+quote）去重或拒绝 E_DUP_REF（选择拒绝更严格）。
5. **family/authority 约束**：
   - 新 atom 的 family='verifications' → E_VERIFICATION_MODEL。
   - 新 atom 的 family ∈ {objective, hardConstraints}：若 text 与引用中的某个 user_message（item.kind='user_message' 且 meta.sourceKind='user'）payload 的精确子串完全相等（即 text === quote）→ 宿主升级 `authority='user_quote', supportStatus='supported'`；否则 → E_CONSTRAINT_NOT_QUOTE（模型不得凭空写硬约束/目标；可放 findings/decisions）。**不存在 model-authority hardConstraints/objective**（design/27 §3.1）；`user_quote` atom 长度受独立 `maxUserQuoteTokens`（默认 480）与 `maxQuoteChars` 约束，不受 `maxAtomTextTokens`（默认 120，仅 model atom）限制。
   - family='decisions'：允许 model；若引用 user_message 且 text===quote 也升级 user_quote？决策通常由模型综合，保持 model 即可；只有 objective/hardConstraints 自动升级。
   - model atom 的 supportStatus 统一置 `unknown`（模型不能输出 supportStatus 字段）；provenanceValid=refs 全通过。
6. **宿主事实合并（design/27 §3.1 + design/28 §2 + design/29 §3）**：**模型输出不得含 host atoms**（出现 authority='host' 或 id 以 `host:` 开头 → E_HOST_ATOM_FORBIDDEN）；宿主自动继承 base host atoms 并合并本次新派生 `hostAtoms`（id 冲突 → E_DUP_ID），执行宿主退役（每 family 上限 maxHostAtomsPerFamily=2/总上限 maxHostAtomsTotal=5、按 source seq 新→旧；记录 retiredHostAtoms；同 subject 新 verification 取代旧）。base 中非宿主（user_quote/model）atom 缺失 → E_BASE_ATOM_DROPPED（除非 authority=model 且在 `retire` 中）；被 retire 的 model atom 不得同时出现在 atoms 中；user_quote 不可 retire/supersede/改状态。新 host atom refs 同样引用校验（无法生成合法 exact quote 则派生器不生成）。
7. **预算与大小**：
   - 预算以 `design/29 §2-§3` 为唯一规范：`stateAlloc=0.50*handoff`, `summaryAlloc=0.12*handoff`, `retainedAlloc=0.25*handoff`, `templateMargin=余量`；stateAlloc 内 `userQuoteCap=0.40*stateAlloc`, `hostCap=0.15*stateAlloc`, `modelCap=0.45*stateAlloc`；validator 只读 `job.options_json`。`stateRenderTokens ≤ stateAlloc` 且各子配额不超（否则 E_STATE_CAPACITY/E_OVER_BUDGET）；`stateJsonTokens+summaryTokens+512 ≤ summaryMaxOutputTokens` 且 raw ≤ summaryMaxOutputTokens（否则 E_TOO_LARGE）；summary 渲染 ≤ summaryAlloc。**先确定 state+summary 实际大小后，再以 `handoff - state - summary - 模板实测` 重算 retained 预算**。容量类错误 {E_OVER_BUDGET,E_STATE_CAPACITY,E_TOO_LARGE} 映射为 job error_class='capacity'、不递增 compact_fail_count、递增 `capacity_fail_count`（达到 meta.capacity_max_attempts → capacity_blocked=1；design/29 §2.3）；base 不可退役部分超 cap 在 Prepare 返回 BLOCKED_STATE_CAPACITY（只读、不建 job/不写 ledger/不计次/不 blocked 锁死）。通过安装时写 `working_states.user_quote_tokens/host_tokens/model_tokens/total_tokens` 四列供下次 Prepare 容量检查。
8. **成功输出**：写 `version = base? base.version+1 : 1`、`branchId`、`createdByJobId`、`baseStateId`；`stateHash`；`retainedSeqs`；`metrics`（见 §6）。

### 3.3 校验器输出错误码表

`E_JSON, E_SCHEMA, E_UNKNOWN_FIELD, E_TOO_LARGE, E_ATOM_TEXT_TOO_LONG, E_TOO_MANY_REFS, E_DUP_ID, E_DUP_REF, E_BASE_ATOM_DROPPED, E_IMMUTABLE_CHANGED, E_ILLEGAL_STATUS, E_ILLEGAL_SUPERSEDE, E_BAD_SUPERSEDE, E_MODEL_FORBIDDEN_FIELD, E_HOST_ATOM_FORBIDDEN, E_REF_EMPTY（空refs→E_SCHEMA/E_REF_EMPTY）, E_REF_ITEM_INVALID, E_REF_MISSING, E_REF_QUOTE_MISMATCH, E_VERIFICATION_MODEL, E_CONSTRAINT_NOT_QUOTE, E_OVER_BUDGET, E_STATE_CAPACITY, E_OPTIONS_COMPACTION`。
校验器返回全部 detect 到的错误（上限 32 条）并记录在 job.validation_json / attempt.error_message（截断显示错误细节，不在数据层硬切正文）。

### 3.4 压缩 prompt（`compaction_prompt_v1`）

- System 指令要点（纯文本模板，版本 hash 记录在 job/prompt）：你是工作记忆维护器；只根据提供的原始历史项与现有 WorkingState 更新状态；不得编造引用/事实；输出只能是符合 schema 的 JSON；保留继承非宿主原子（user_quote/model）；**每个 atom 必须写 `"authority":"model"`（回显继承 user_quote 也写 model，宿主会保留其 user_quote 权威）**；不要输出 host atoms / supportStatus / provenanceValid / verified；只有 base authority='model' 的原子可 supersede/resolved/retire；硬约束与目标用用户原文逐字引用（长约束拆连续 verbatim 段）；引用 quote 必须是从解码后文本复制的精确子串；遵守输出 token 预算；summary 是交接叙述。
- 输入为 JSON 文档（不拼接裸文本进行引用匹配，避免不可复制字符）：

```json
{
  "job": {"id":"...", "baseState": <base WorkingState or null>, "coveredFromSeq": 6, "coveredThroughSeq": 18, "branchId":"..."},
  "newItems": [{"itemId":"...", "seq":7, "kind":"user_message", "role":"user", "text":"..."} ...],
  "hostFacts": [<已由宿主确定的事实，只读参考；模型不要输出 host atom；不得与 host facts 矛盾>],
  "limits": {"maxAtoms":10, "maxRefsPerAtom":2, "maxAtomTextTokens":120, "maxUserQuoteTokens":480, "maxQuoteChars":480, "quoteDisplayChars":60, "maxHostAtomsPerFamily":2, "maxHostAtomsTotal":5, "summaryTokenBudget":..., "stateTokenBudget":..., "handoffTokenBudget":..., "summaryMaxOutputTokens":...},
  "hostFactsNote": "host facts are host-owned; do not output host atoms; only non-host atoms in atoms",
  "outputSchemaVersion": 1
}
```

- 输入预算：`estimateTokens(promptText) + summaryMaxOutputTokens ≤ summaryContextWindowTokens`（由 options 给出；默认与主模型窗口同/专用摘要模型配置）。`chooseSafeCut` 必须保证所选范围满足此输入预算，否则缩小 safeCut（见 §4.1）。
- 输入中的 tool_result 文本是模型可见（可能已截断）版本；如需完整原文，prompt 不含（full payload 只在审计/工具检索）；模型只能引用可见文本。
- 不进行“同一次 job 内多段摘要”：超出摘要输入预算时用 sequential compaction jobs（前一次安装后再压后一段），每个 job 独立 attempt/校验/审计；中间状态不安装（除非成功安装为真 manifest）——见 §4.1 算法。

---

## 4. 压缩策略、保留与投影

### 4.1 `chooseSafeCut(view, branch, options)` 确定性算法

前提：PrepareSampling 无 open batch / unknown attempt，分支历史均为完整批次；`head = branch.head_seq`；`covered = current manifest?.covered_through_seq ?? 0`。合法 cut 序列 `C = { seq ∈ [0..head] | seq 是可结束历史前缀的边界 }`：
- seq==0；或 seq 处 item 为 `user_message`；或 `assistant_message` 且 meta.toolCalls 为空；或 `tool_result` 且 meta.ordinal == 对应 batch.call_count-1。
- 候选 cut 必须 > covered。

`desiredCut`：若存在最后一个 `user_message` seq U 且 U-1 ∈ C 且 U-1 > covered，则 `desiredCut=U-1`（保留最近一轮用户交互为原始 suffix）；否则 `desiredCut=head`。

候选排序：先求 `F = { c ∈ C | covered < c ≤ head 且 renderPrompt(baseState, items(covered+1..c)) 估算 + summaryMaxOutputTokens ≤ summaryContextWindowTokens }`。若 `F` 为空 → `NO_CUT_FIT` → `BLOCKED_BUDGET`（不能因为输入超长而偷偷截断）。若 `F` 中存在 `c ≤ desiredCut` 的候选，取其中最大者；否则取 `F` 中最小者（理论上 desiredCut 本身合法且提示大小随 c 单调不减；此分支只处理 desiredCut 不可用/不合法时的确定性回退）。
摘要输入预算校核（design/29 §2/§4，保守上界、Prepare 不读文本）：`baseState` 由 base working_states 四列/token 估算（可空=0）+ `items(covered+1..c)` 每项使用 `U(meta)=ceil(sizeBytes/2)+8` 求和 + `summaryMaxOutputTokens` ≤ `summaryContextWindowTokens`；同时范围至少含 1 项。若 c==head 且预算容纳整个 suffix → 一次覆盖到 head（suffix 空）。orchestrator 构造实际 prompt 后若实测超窗 → `FailAttempt(pre_send)`（不走发送）。`tailKeepTokens` 已删除（死参数）。

说明：
- 普通 append 不会发生在 job running 期间（Prepare 阻塞新采样）；因此 `safeCut` 在 job 创建后不变；安装 CAS 仍校验 base 元组。
- 如果第一次 job 后投影仍超阈值（因为 suffix 大），下一次 Prepare 会在新 manifest（covered=c）基础上再选新 safeCut，覆盖后续段，直到投影拟合或到 head 无新前缀可压 → 若仍超 → BLOCKED_BUDGET（在 head 全被覆盖且状态/保留超预算，说明 WorkingState/保留本身超预算，需要更小 handoff 策略/人工介入，不能用硬截断）。

### 4.2 保留用户原话 `selectRetainedSeqs(view, branch, safeCut, finalSnapshot, retainedRemaining)`

- **预算 = retainedBudget = min(retainedAlloc, retainedRemaining)，retainedRemaining = handoffTokenBudget - 渲染后的 state - summary - 模板标签实测**（design/29 §2；先定 state+summary，再选 retained；不扩张；最终 packet 仍 ≤ handoff）。
- 候选：`branch_items` 中 seq ∈ [1..safeCut] 且 item.kind='user_message' 且 meta.sourceKind='user'（系统注入不算用户原话；可另列）。**优先级：被 finalSnapshot 中 user_quote atom 引用的消息最高（整条放入若预算允许；否则该消息的精确约束仍由 atom text/quote 原文保存），其次按 seq 新→旧。**
- 从最高优先级、最新向旧遍历；预算 `retainedBudget`：
  - 对每条 message，估算渲染 token；若 ≤ remaining → 加入 retained，remaining -= tokens；
  - 若单条 > remaining 且它是**最新一条**用户消息：按头尾保留（目标 remaining，扣除截断标记估算）并显式记录 `truncated:true`；标记 `[truncated: <n> chars omitted; full message stored in history item <id>]`。若不是最新一条且整条放不下 → 跳过（记录 dropped count）；不存在“最小阈值”条件（P2-1 删除）。
  - 截断后的 retained 文本在 packet 中明确标注截断；不得声称是完整硬约束。WorkingState 的硬约束应引用原始 item（items 仍完整存在于存储，payload 未删除）。
- 结果按 seq 升序存入 `manifests.retained_item_seqs_json`（数组对象 `{seq,itemId,truncated,keptTokens,originalTokens}`）。
- 选择完全由宿主确定性执行（模型不能增删 retained 列表）；manifest 安装时同事务写入。
- 旧 manifest 的 retained 不继承；每次按 1..safeCut 重新选择（同一策略版本下）。

### 4.3 `HistoryProjection` 与 handoff packet 渲染

`HistoryProjection`（内核返回给 orchestrator/协议适配器）：

```
{
  branchId, headSeq, manifestId|null, coveredThroughSeq,
  handoffPacket: null | {text, manifestId, tokensEstimate},
  suffix: [{seq, itemId, kind, payloadRef, meta}],   // seq > covered
  systemPrompt: 由 orchestrator/适配器按模式注入（内核不拥有静态系统提示词）
  payloadRefs: 需要 adapter 读取的 payload（inline 文本 or external 路径）
  stats: {sectionTokens, itemCounts, prefixFingerprint}
}
```

- 无 manifest：handoffPacket=null；suffix=全部 branch_items 1..head。
- 有 manifest：packet 文本由 `renderHandoffPacket(snapshot, summaryText, retainedItems)` 生成（确定性模板，见下）；suffix=seq > covered 的所有 items（原样，不冻结/不重排）。
- **handoff packet 作为模型上下文中一条合成的 `user` 角色消息**，位于系统提示之后、suffix 历史之前（OpenAI Completions/Responses/Anthropic 三协议一致；若 suffix 首项也是 user_message，由协议层按既有同角色合并规则处理，合并必须确定性并计入 emission 指纹；不得丢弃 packet 标签）。
- packet 固定结构（`renderHandoffPacket` 版本 `packet_v1`，hash 记录）：

```
<context_handoff version="1" manifestId="..." coveredThroughSeq="18">
<working_state authority="host-structured; see per-atom authority">
## objective
- [a_obj_1][user_quote|supported] 为 HarmonyOS 实现长期上下文内核
  ref item:abc "为 HarmonyOS 实现长期上下文内核"
## hardConstraints
...
## decisions / findings / openQuestions / failedAttempts / artifacts / modifiedFiles / verifications / remainingSteps / nextSteps
...
</working_state>
<retained_user_messages note="verbatim user messages within covered prefix; truncated messages are marked">
<user_message seq="3" itemId="..." >原话...</user_message>
...
</retained_user_messages>
<summary label="model-derived narrative; WorkingState atoms above are structurally checked">
...
</summary>
</context_handoff>
```

- Atom 渲染：每行固定格式 `- [<id>][<authority>|<supportStatus>|prov=<bool>|<status>] <text>`；有 refs 时下一行 `  ref <itemId> <JSON.stringify(quote 前 quoteDisplayChars=60 UTF-16 code units + 省略标记)> #<quoteHash 前8>`；完整 quote（≤480）仅存 WorkingState JSON 结构/payload（计入 stateJsonTokens）。确定性：渲染固定；同 packet 版本确定。
- packet 文本 token 估算必须 ≤ handoffTokenBudget 才能安装（§3.2 step 7）；否则候选失败。
- `prefixFingerprint`：对当前模型可见投影（packet 文本 + suffix item ids/content hashes）计算 `sha256`（用于缓存比较/审计）；attempt.request_meta_json 记录 `prefixFingerprint` 与 `emissionSemanticHash`。
- 明确：WorkingState 不逐请求更新；packet 冻结到下一次 manifest 安装；动态新增事实只通过 suffix 原始项进入上下文（保持前缀稳定）。

### 4.4 投影安全规则

- 投影只读已提交表；不修改历史；suffix 严格按 seq；retained items 不再在 suffix 重复出现（它们在 covered 内，不进入 suffix）。
- 若 manifest 引用的 working_state/summary payload 缺失（外部文件丢失/行缺失）→ 投影报 `PROJECTION_UNAVAILABLE`（只读恢复，不静默改用旧 manifest 或全量历史伪装正常）；UI 提示证据缺失。
- 回滚后继承 manifest 的条件：manifest.covered_through_seq ≤ fork_seq；否则新 branch current_manifest=null；旧的旧 manifest 不用于新 branch。
- 协议适配器收到 `HistoryProjection` 后做 `ProtocolDraft → FinalEmission`（design/22 §10）；内核不关心协议形态，但 `FinalEmission` 哈希/长度回填 `SendArmed`。

---

## 5. Token 估算与预算

### 5.1 `SamplingOptions` 规范（纯数据，orchestrator→内核）

```
{
  estimatorVersion: "est_v1",
  provider, model, protocol,
  contextWindowTokens, maxOutputTokens, safetyTokens,
  autoCompactRatio,                 // 默认 0.85（可配置，记录）
  systemPromptTokens,               // orchestrator 预估算的静态系统提示
  toolSchemaTokens,                 // orchestrator 预估算的工具 schema
  summaryProvider?, summaryModel?, summaryContextWindowTokens?, summaryMaxOutputTokens?,
  handoffTokenBudget?, retainedTokenBudget?, stateTokenBudget?, summaryTokenBudget?,
  maxAtoms?, maxRefsPerAtom?, maxAtomTextTokens?, maxQuoteChars?,
  compactionMaxAttempts?,           // 默认 2
  pricing?: {version, inputPerMillionMicros, outputPerMillionMicros, cachedInputPerMillionMicros?}
}
```

- `effectiveWindow = contextWindowTokens - maxOutputTokens - safetyTokens`。
- `threshold = floor(effectiveWindow * autoCompactRatio)`；估算 `>` threshold（统一）或 provider 报上下文超限（force_compact）或 manual request → 触发压缩。
- 默认预算推导（均可由 options 覆盖并记录）：
  - 以 `design/29 §2-§3` 为准：`effectiveWindow`、`threshold`、`safetyTokens` 默认同前；**仅 needsCompact 分支**计算 `handoffDefault=min(floor(0.30*effective),12000,floor((availSummaryOut-1024)/1.12),threshold-system-toolSchemas-256)`；`availSummaryOut=min(summaryModelMaxOutput,floor(0.50*summaryContextWindow),16384)`；`stateAlloc=0.50*handoff`、`summaryAlloc=0.12*handoff`、`retainedAlloc=0.25*handoff`、`templateMargin=余量`；子配额 `userQuoteCap=0.40*stateAlloc`、`hostCap=0.15*stateAlloc`、`modelCap=0.45*stateAlloc`；`maxAtoms=clamp(floor(modelCap/264),2,32)`（默认10）、`maxHostAtomsTotal=clamp(floor(hostCap/164),2,12)`（默认5）、`maxHostAtomsPerFamily=max(1,floor(total/2))`（默认2）；`summaryMaxOutputTokens=availSummaryOut`（无 inputReserve 循环）；handoff fit 校验仅在 compaction 分支（不满足 E_OPTIONS_COMPACTION），Turn 采样不受影响。
- 估算 `estimateTokens(text)`（`est_v1`）：
  - 遍历 UTF-16 码点：CJK/全角/kana/hangul 等每码点 1 token；ASCII 字母数字/空白按 4 码点 = 1 token；其他符号 1 码点 = 0.5 token；总和向上取整；再加固定 overhead（每条消息 +4 tokens）。确定性、纯同步、Node/ArkTS 同源。
- 外部 payload 在 Prepare（同步 reducer，不可读文件）的估算：`estimateExternalPayloadTokens(meta) = ceil(sizeBytes / 2) + 8`（UTF-8 最坏每字节 ≤1 token，/2 保守；CJK 常为 3 字节/token）。写请求后实际读取的外部文本若更大，由 provider usage/实际 body 长度审计；预算安全余量 `safetyTokens` 覆盖差额。packet/WorkingState/summary 均为 inline，不适用此近似。
- 请求估算分段（attempt.request_meta_json）：
  `{estimatorVersion, estimatedPromptTokens, breakdown:{system, handoff, retained, suffix, toolSchemas, pendingInputs, messageOverhead}, semanticHash?, prefixFingerprint, providerShape}`。
- `estimateProjectionUpperBound(view, branch, manifest, pendingInputs, options)`：**唯一**的 Prepare 同步估算函数，字段级公式见 `design/29 §4`（修正 working_state_id→workingStates.payload_id、retained_item_seqs 解析）；所有 item/state/summary/retained 文本用 `U(sizeBytes)=ceil(sizeBytes/2)+8` 上界；Prepared 不读任何文本/文件。精确渲染在 orchestrator 构造最终发射时读取实际文本；Arm 时记录 actual 估算/字节并用硬门校验（`actual + maxOutput + safety <= window`）。packet 文本 inline 生成（validator 拒绝超 256KiB）。
- 校准锚点：按 `design/25 §2.2`（`cal_v1`）执行；safetyTokens 默认 `max(1024, floor(0.10*contextWindowTokens))`；external/上界证明与 UTF-16 规则见 design/29 §4/§5。

### 5.2 预算与裁剪边界

- 工具结果入库前裁剪（adapter 在提交 `RecordToolResult`/`CompleteAttempt` 前准备 PreparedPayload）：
  - `toolInlineTokenBudget = min(8000, floor(0.15 * effectiveWindow))`（options 可降低但不高于上界）：结果文本估算 > 预算时，可见 payload = head + `\n[truncated <omittedChars> chars; full result ref payload:<fullPayloadId>]\n` + tail，head/tail 各分一半预算（扣除截断标记估算）；full payload **一律 external spill**（不内联双份大行）；meta 记录 `{truncated:true, fullPayloadId, originalTokens, keptTokens}`。
  - 模型输出正文/用户输入正文超 256KiB 走 external payload（不截断原文）；模型输出上限由 provider maxOutputTokens 约束。
- 压缩：输出超限/校验失败 → 失败路径（不部分安装）；不固定字数截断 summary/WorkingState。
- 历史/摘要/保留/工具输出/系统提示/工具 schema 全部计入统一估算；每次 attempt 记录前后估算与实际 usage。

---

## 6. Metrics 与审计字段（压缩/投影）

`manifests.metrics_json` / `compaction_jobs.validation_json` / event 记录：

```json
{
  "policyVersion": "compaction_policy_v1",
  "promptVersion": "compaction_prompt_v1",
  "promptHash": "...",
  "packetVersion": "packet_v1",
  "estimatorVersion": "est_v1",
  "before": {"projectedPromptTokens": 12345, "breakdown": {...}, "sectionTokens": {...}},
  "after":  {"projectedPromptTokens": 4567, "breakdown": {...}, "sectionTokens": {...}},
  "savedEstimatedTokens": 7778,
  "savedRatio": 0.63,
  "coveredFromSeq": 6, "coveredThroughSeq": 18,
  "newRangeItemCounts": {"user_message": 2, "assistant_message": 3, "tool_result": 5},
  "retained": [{"seq": 12, "itemId": "...", "truncated": false, "keptTokens": 45, "originalTokens": 45}],
  "droppedRetainedCandidates": 1,
  "summarizedItemCount": 10,
  "workingState": {"atomsTotal": 24, "atomsInherited": 20, "atomsNew": 4, "atomsSuperseded": 1, "atomsHost": 2},
  "retryCount": 0,
  "summaryModel": {"provider": "...", "model": "...", "usage": {"prompt": 1000, "completion": 300, "cached": 0}, "costMicros": 123, "priceVersion": "..."},
  "durationMs": 2345,
  "validation": {"ok": true, "normalization": "none", "warnings": []},
  "manifestId": "...", "jobId": "..."
}
```
- `before`/`after` 为安装前/后在**同一 manifest 覆盖范围**的投影估算（`before` 的 breakdown 单列 `pendingInputsTokens`；`savedEstimatedTokens` 只比较覆盖部分，不计 pending 输入；pending 输入不计入压缩收益）；`saved` 明确标 `estimated`；实际计费取 attempts.usage。
- `dropped` 语义：被覆盖但未保留为原始文本的项（摘要覆盖）；不表示物理删除；审计可追踪 covered range/retained list。
- 失败（校验/传输/超时/取消/陈旧）同样记录：错误码、尝试次数、usage/cost、是否安装=false、旧投影未变。

---

## 7. 负对照与测试用例（宿主模型必须包含）

1. `quote == true but wrong polarity`：真实引用“用户说不要删”被模型写成“用户允许删”且 quote 真——model atom 只能 unknown；不得成为 supported；若写成 hardConstraints 非 exact quote → E_CONSTRAINT_NOT_QUOTE。
2. `model_declares_supported`：输出 supportStatus/verified/provenanceValid/authority=host/user_quote → E_UNKNOWN_FIELD/E_MODEL_FORBIDDEN_FIELD；
3. `constraint_dropped`：候选缺少 base hardConstraint → E_BASE_ATOM_DROPPED；重写 text/refs → E_IMMUTABLE_CHANGED；
4. `supersede_user_constraint`：模型把 base user_quote atom 标 superseded → E_ILLEGAL_SUPERSEDE；
5. `hallucinated_ref`：itemId 不存在/超出范围/quote 非子串/quote 空 → 相应 E_REF_*；
6. `verification_claim`：模型新建 verifications atom → E_VERIFICATION_MODEL；
7. `oversized_state`：超过 stateTokenBudget/handoffTokenBudget → E_OVER_BUDGET；
8. `truncation_not_full`：retained 截断消息必须带 truncated 标记，不得被渲染为完整原文；
9. `summary_of_summary`：连续压缩必须处理原始 items（job covered range = 新范围），不得只输入旧 summary；测试新范围原始项进入 prompt；
10. `stale_install`：rollback/cancel 后旧 job 输出到达 → job stale/不安装、旧 manifest 仍在；
11. `pending_input_swallowed`：压缩运行期间接受新 accepted 输入，安装后下一次请求必须把该输入作为 user_message 原样出现（不丢、不被 manifest 覆盖）；
12. `budget_lie`：估算与实际 usage 偏离时采取保守策略；测试 saved 报告标 estimated；
13. `tool_output_unbounded`：超大工具结果必须裁剪 visible payload + external full payload；历史项大小有界；
14. `fake_compaction_savings`：压缩区间无新项时不得安装降低投影/伪造 saved。

---

## 8. 未决点（待 validate 与复审）

1. `estimateTokens` 的 `est_v1` 精确系数/分桶需以真实 provider usage 校准（design/25）；预算安全优先取高估。
2. Host facts 派生规则第一版较窄，后续工具契约扩展需版本化（`hostFactsVersion`）。
3. WorkingState 预算（maxAtoms=10/maxHost=5/quoteDisplay=60；userQuoteCap 默认 2400 tokens）需在宿主模型做压力测试；用户硬约束超 userQuoteCap 走确定性 `BLOCKED_STATE_CAPACITY` 并提示提高 handoff/窗口/归档（design/29 §2.1，产品容量明文，不静默截断）。
4. 摘要模型窗口/输出默认推导已冻结在 design/29 §2.1（handoff 自动夹取，availSummaryOut = min(summaryModelMaxOutput, 0.5*summaryContextWindow, 16384)）。
5. `chooseSafeCut` 在极端合法边界（history 只有一条超长 user message → 摘要 prompt 仍超预算）时返回 NO_CUT_FIT → BLOCKED_BUDGET；需 UI 降级/人工策略，不得硬切。
6. Protocol adapter 对合成 user packet + suffix 同角色合并的 exact 规则需在三协议 golden 中冻结（design/25/后续协议文档）。

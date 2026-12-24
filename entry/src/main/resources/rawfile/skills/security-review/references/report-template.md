# 报告模板与工作底稿规范

`SKILL.md` 第 9 步使用本文：先写底稿 `security_register.json` → 跑 `scripts/risk_score.py` → 按固定模板写报告 → 需要时同源生成 Word。

## 1. 报告固定结构

章节顺序与标题固定，不增删合并；某节无内容写“本次未发现 / 不适用”并说明原因，不留空。机器标识符（ID、JSON key、类别英文名、枚举值）保持英文；自然语言用简体中文。

```markdown
# 安全威胁评审报告 — {评审对象}

| 项目 | 内容 |
|------|------|
| 评审对象 / 版本 | {系统、功能、版本或设计稿日期} |
| 评审类型 | 设计级安全威胁评审（STRIDE） |
| 评审范围 | {in scope；out of scope 见 §3} |
| 评审材料 | {文件 1}；{文件 2}（含版本/日期） |
| 评审日期 | {YYYY-MM-DD} |
| 评审方法 | STRIDE 威胁建模 + 现有控制评估 + 合规/隐私基线检查（28 条） |
| 声明 | 仅基于所提供设计材料；未做代码扫描、渗透测试或实际攻击；不构成法律意见 |

## 1. 执行摘要与发布决策

**发布决策：{BLOCK | CONDITIONAL | PASS}**　·　有文档证据（direct）的威胁：{XX}%（{n}/{total}）　·　critical {n} / high {n} / medium {n} / low {n}

{决策导向的执行摘要，3–5 段或要点：}

- **整体判断**：{能不能上线/上线前必须解决什么；依据脚本决策与主要阻断/有条件项}
- **最重要的问题**：{问题 1，引用 T-NN/规则号}；{问题 2}；{问题 3}；{问题 4（可选）}；{问题 5（可选）}
- **首要行动**：{P0/P1 意见编号与一句话动作}
- **不确定性**：{主要 needs_confirmation 项及需补材料；哪些结论可能随材料更新变化}

> 决策由 `risk_score.py` 机械计算：BLOCK = 存在 critical 威胁 / P0 意见 / high 或 critical 级别规则 fail；CONDITIONAL = 存在 high 威胁 / P1 意见 / 其余 fail 或 partial；PASS = 均无。不得手改。

## 2. 风险态势统计

| 维度 | 分布 |
|---|---|
| 威胁严重度 | critical {n} · high {n} · medium {n} · low {n}（共 {n}） |
| 威胁类别（STRIDE） | S {n} · T {n} · R {n} · I {n} · D {n} · E {n} |
| 证据 | direct 覆盖威胁 {n}/{total}（{XX}%）；仅 inferred 的威胁 {n} 条（均 needs_confirmation） |
| 置信度 | confirmed {n} · likely {n} · needs_confirmation {n} |
| 合规（28 条） | pass {n} · partial {n} · fail {n} · na {n}（SD {n}/{12}，A {n}/{10}，PR {n}/{6} 已判定） |
| 整改意见 | P0 {n} · P1 {n} · P2 {n} · P3 {n}（共 {n}） |
| 结构化分析 | 威胁簇 {n} 个 · 攻击路径 {n} 条 |

{用 2–4 句解释分布的含义：风险集中在哪里、合规缺口集中在哪些包、证据薄弱项；不要只贴表。}

## 3. 评审范围、资产与数据地图

- **范围内**：{业务/组件/流程/环境}
- **范围外**：{明确不评的内容及原因；如“生产代码实现、渗透测试、第三方供应商内部系统”}
- **角色与信任级别**：{角色 → 权限/可见范围；含匿名访客、普通用户、管理员、运维、第三方、服务账号、Agent}
- **关键假设**：{来自材料或评审必需的前提；编号 A-01…}

### 3.1 资产与敏感数据清单

| 资产/数据 | 敏感级别 | 产生/来源 | 流经 | 存储与副本 | 保留期 | 可访问角色 | 共享/出境 |
|---|---|---|---|---|---|---|---|
| {凭证/密钥} | 极高 | {…} | {…} | {KMS/配置} | {…} | {…} | {…} |
| {个人/敏感个人信息} | 高 | {…} | {…} | {DB/对象桶/日志/备份/数仓/向量库/端侧} | {…} | {…} | {…} |
| {资金/业务记录} | 高 | {…} | {…} | {…} | {…} | {…} | {…} |

> 只写材料中存在的资产与数据；材料未说明的列写“未说明（待澄清）”，不要猜测。

### 3.2 材料索引（证据定位）

| 编号 | 材料/来源 | 版本或日期 | 本报告引用的章节 |
|---|---|---|---|
| S1 | {文件名/文档名} | {…} | sec-… |

## 4. 架构与数据流（DFD）

### 4.1 元素表

| ID | 名称 | 类型 | 信任边界 | 技术与暴露面 | 处理/存储的敏感数据 | 材料出处 |
|---|---|---|---|---|---|---|
| `E-01` | 员工 | external_entity | TB-01 公网/端侧 | 浏览器/App | 凭证、报销单 | S1 §1 |
| `P-01` | 报销 API | process | TB-02 应用区 | HTTPS，公网经网关 | 发票影像、身份证号 | S1 §3.1 |
| `DS-01` | 报销数据库 | data_store | TB-03 数据区 | PostgreSQL，内网 | 身份、银行账户、金额 | S1 §3.2 |

### 4.2 信任边界

| ID | 名称 | 说明 | 边界内/外 |
|---|---|---|---|
| `TB-01` | 公网/端侧 | … | 外：任意互联网主体；内：网关 |

### 4.3 数据流清单

| ID | 源 → 目标 | 内容 | 协议/方式 | 同步/异步 | 跨边界 | 身份与保护 |
|---|---|---|---|---|---|---|
| `DF-01` | `E-01` → `P-01` | 报销单、发票文件 | HTTPS 上传 | 同步 | TB-01→TB-02 | 企业 SSO 会话 + TLS |

### 4.4 数据流图（Mermaid）

```mermaid
flowchart LR
    subgraph TB_01["TB-01 公网/端侧"]
        E_01(["员工"])
        E_02(["财务审核员"])
    end
    subgraph TB_02["TB-02 应用区"]
        P_01["报销 API"]
        P_02["审批流服务"]
        P_03["票据助手 Agent"]
    end
    subgraph TB_03["TB-03 数据区"]
        DS_01[("报销数据库")]
        DS_02[("发票对象存储")]
    end
    E_01 -->|"提交报销单 HTTPS"| P_01
    P_01 -->|"读写报销/审批"| DS_01
    P_01 -->|"上传发票原件"| DS_02
    P_01 -->|"发起审批"| P_02
    P_03 -->|"读取发票/报销摘要"| DS_01
    P_03 -->|"生成导出文件"| DS_02
```

> Mermaid 书写规则：`flowchart LR`；外部实体 `E_01(["名称"])`、处理过程 `P_01["名称"]`、数据存储 `DS_01[("名称")]`；数据流 `源 -->|"名称"| 目标`；信任边界用 `subgraph TB_01["TB-01 名称"] … end`。节点 id 用字母+下划线数字（与正文 `E-01` 对应）；标签一律加双引号，内部双引号改单引号，去掉可能破坏语法的 `#`、`;`、反引号与 HTML；名称超过 24 字截断。只画材料里存在的元素与流；跨边界流必须出现在图中。

### 4.5 关键假设与待确认架构问题

- {A-01 …}
- {待澄清：…}

## 5. 威胁簇与攻击路径

### 5.1 威胁簇

| ID | 主题 | 最高严重度 | 共同弱点 | 关联威胁 | 影响元素 |
|---|---|---|---|---|---|
| `CL-01` | {…} | high | {…} | `T-01`, `T-03` | `P-01`, `DS-02` |

{每簇 1 段说明根因、影响范围与对应的整改主题；没有簇时写“本次未形成跨元素威胁簇”，并说明零散威胁已逐条处理。}

### 5.2 攻击路径

#### `AP-01` {攻击链标题}（{severity}，可行性 {feasibility}%）

{一句话概述：从哪进入、经过什么、最终影响。}

1. **{步骤 1 标题}**：{描述，只写能力/机制/前提，不写 payload}（`T-NN`）
2. **{步骤 2 标题}**：{描述}（`T-NN`、`T-NN`）
3. **{步骤 3（可选）}**：{描述}（`T-NN`）

**关键控制**：{阻断点 1（对应控制评估/整改意见）}；{阻断点 2}。

{没有形成多步链时写“本次材料未形成多步攻击路径”，并说明原因；不要硬凑。}

## 6. STRIDE 威胁模型（按元素 × 类别）

覆盖声明：{本次对 X 个元素、适用类别共 Y 格逐一检查；下表列出具体威胁 ID，无具体威胁的格写“已检查（无具体威胁）”或“不适用”并给出理由。}

### 6.1 `P-01` 报销 API（process）

- **Spoofing**：已检查（企业 SSO 服务端校验会话；未见具体威胁）
- **Tampering**：`T-03` 前端可控 `status`/`amount` 导致自批与改金额
- **Repudiation**：`T-05` 管理配置变更日志可被删除
- **Information Disclosure**：`T-01` 发票对象可被枚举读取；`T-06` 错误响应回显 SQL
- **Denial of Service**：`T-04` 票据助手调用无上限致成本失控
- **Elevation of Privilege**：`T-03`（自批）/ `T-02`（Agent 工具越权）

（每个元素一小节；每个适用类别一行；只列本元素关联的威胁 ID 与一句话；非适用类别不列或注明“不适用”。）

## 7. 风险登记表

| ID | 元素 | 类别 | 严重度 | L | I | Score | 置信度 | 证据 | 标题 |
|---|---|---|---|---|---|---|---|---|---|
| `T-01` | `DS-02` 发票对象存储 | Information Disclosure | **critical** | 5 | 5 | 25 | 95% confirmed | direct | 发票对象可通过可预测 URL 匿名读取 |

> 按 severity（critical→high→medium→low）再按 score 降序排列；ID 与排序一致。证据列写 `direct` / `inferred` / `mixed`。

## 8. 威胁详情

### `T-01` — {威胁标题}（{category}，{severity}，{score} 分）

- **关联元素**：`DS-02` 发票对象存储（data_store，TB-03 数据区）
- **场景**：{谁、已有权限、经哪条流/接口/配置、利用什么缺陷、做什么、后果；具体到组件与字段}
- **前置条件**：{网络位置、角色、交互、时机、配置前提；未知项标明}
- **影响**：{影响描述（impact_text），落到资产/数据规模/业务/资金/合规}
- **证据**：
  - `direct`｜`{source}`：“{原文摘录}”
  - `inferred`｜`{source}`：{推理依据与缺失点}
- **置信度**：{confidence}% · `{disposition}`
- **假设**：{A-…；无则“无”}
- **现有控制与残余风险**：{控制 → 有效性 → 剩余风险；对应 §9 与意见}
- **评分理由**：{引用 L/I 锚点 + 为何此分档；有 override 写原因}
- **关联整改**：{`OP-01`（P0）}

（每条威胁一小节，按 §7 顺序；unknown 字段写“材料未说明”，不省略、不编造。）

## 9. 现有控制评估与残余风险

| 控制（材料声称） | 出处 | 保护对象/威胁 | 强制点与覆盖 | 有效性 | 缺口 | 残余风险 |
|---|---|---|---|---|---|---|
| 对象存储使用随机文件名 | S1 §3.2 | T-01 | 仅命名随机，无读鉴权 | partial | URL 可枚举且无授权 | 任意员工/匿名仍可读他人发票 |

### 9.1 残余风险与接受建议

{按 critical/high 威胁或主题总结：修完哪些后剩余什么、哪些需补材料才能确认、建议谁接受与期限；不写“已降低”而不说剩下什么。}

## 10. 合规与隐私检查

**汇总**：pass {n} · partial {n} · fail {n} · na {n}（secure_design {…}/12；owasp_top10 {…}/10；privacy {…}/6）。{若存在 fail/partial，概括集中在哪些面。}

| 规则包 | 规则 | 级别 | 状态 | 差距 / 依据 | 整改建议 |
|---|---|---|---|---|---|
| secure_design | `SD-01` 外部入口服务端认证 | high | ✅ pass | {原文依据} | — |
| secure_design | `SD-02` 对象级与租户级授权 | high | ❌ fail | {缺什么，引用原文/缺失点} | {具体怎么补；与意见 OP-xx 对应} |
| secure_design | `SD-12` LLM/Agent 自主边界 | high | ➖ na | {确实不适用的原因} | — |

> 状态符号：✅ pass · ⚠️ partial · ❌ fail · ➖ na。28 条一条不能少；`fail`/`partial` 的 gap 与 recommendation 必须非空且与底稿一致；`na` 写原因；`pass` 写依据。状态定义、适用性顺序、级别与决策映射见 `references/compliance-and-privacy.md`。
>
> 隐私部分为设计级检查，不构成法律意见；{若涉及特定法域/敏感个人信息/跨境/未成年人：此处注明需法务或 DPO 复核的具体事项；不编造法条编号}。

## 11. 整改建议（按优先级 P0 → P3）

### 11.1 P0 — 阻断上线

#### `OP-01` [P0] `threat` `T-01` — critical

- **问题（Opinion）**：{一句话：什么缺陷、在哪、导致什么影响}
- **建议（Recommendation）**：{具体机制与不变量：改哪里、加什么、默认拒绝/失败关闭/最小权限等，可执行而非口号}
- **责任方（Owner hint）**：{后端 / 客户端 / 架构 / 安全 / 法务 / 数据平台}
- **验证步骤（Verification）**：
  1. {负面/滥用场景测试：输入、角色、预期拒绝或阻断结果}
  2. {补充检查：审计、监控、越权路径、回归}
- **验收标准（Acceptance criteria）**：
  - {可观察或可机器检查的标准，如“任意员工用他人报销单 ID 请求详情/附件均返回 404，且响应不含任何字段；批量/导出/搜索路径同样生效”}
- **关联**：`T-01`；`SD-02`（fail）；控制评估 §9。

### 11.2 P1 — 上线前修复

（同上格式；P2/P3 可列表汇总，但每条至少含 ref、问题、建议、责任方、验收要点。）

### 11.3 P2 / P3 — 尽快修复与待办

| 意见 ID | 优先级 | 关联 | 问题 | 建议 | 责任方 | 验收要点 |
|---|---|---|---|---|---|---|
| `OP-06` | P2 | `T-06` / `SD-09` | … | … | 后端 | … |

> 覆盖：每个 critical/high 威胁至少一条意见；每个 high/critical 级别规则的 fail 至少一条 P0 意见；fail/partial 的 recommendation 在 §10 与底稿中完整给出。P0 ↔ BLOCK 一致；意见编号建议 `OP-NN`。

## 12. 待澄清问题与假设

### 12.1 待澄清问题（open_questions）

1. {问题 + 为什么影响结论 + 希望补充什么材料（文档/配置/接口说明）}

### 12.2 假设（assumptions）

- {A-01：…；若不成立，影响的威胁/规则是 …}

## 13. 评审局限与后续建议

- 本报告是**设计级**评审：基于 {材料清单与版本}，未审代码实现、未做依赖扫描、未渗透测试、未验证真实配置；实现与设计不一致时结论可能变化。
- 证据覆盖：{XX}%；仅 inferred 的威胁 {n} 条，需补材料确认后才可定论；{列出主要待确认项}。
- 合规检查为基线自评，不是认证/法律意见；{法务/DPO 复核项}。
- 建议后续：{代码级安全评审/SAST/SCA/渗透测试/隐私影响评估/上线前配置核查}；修复后按意见验收并更新底稿复评（保留威胁 ID 可追溯）。

## 附录 A：STRIDE 覆盖矩阵

| 元素 | S | T | R | I | D | E |
|---|---|---|---|---|---|---|
| `E-01` 员工 | 已检查 | — | — | — | — | — |
| `P-01` 报销 API | 已检查 | `T-03` | `T-05` | `T-01`, `T-06` | `T-04` | `T-03` |

> “已检查”表示该适用类别已分析且无具体威胁（可在 §6 写一句理由）；“—”表示该元素类型不适用该类别或端侧等额外评估未触发；威胁 ID 填实际条目。

## 附录 B：脚本校验结果与统计

{粘贴 `risk_score.py --format markdown` 的汇总或列出：退出码、errors、warnings、发布决策、关键统计；若存在 warning 逐条说明处理/保留理由。}

## 附录 C：术语与缩写

| 术语 | 含义 |
|---|---|
| STRIDE | Spoofing / Tampering / Repudiation / Information Disclosure / Denial of Service / Elevation of Privilege |
| DFD | 数据流图（Data Flow Diagram） |
| BOLA/IDOR | 对象级/直接对象引用越权 |
| SSRF | 服务端请求伪造 |
| direct / inferred | 原文直引证据 / 推理证据 |
```

## 2. 各章节写作要求

- **执行摘要**：先结论后依据；只写 3–5 个最重要问题与首要行动，不在摘要里逐条复述 20 条威胁；提到编号、数量与证据覆盖率。BLOCK 时第一句说清“什么阻断上线”；CONDITIONAL 时说清上线前必须关闭的条件；PASS 时说明仍有哪些中低风险与假设。
- **数字一致**：所有统计与 §7 登记表、§10 合规表、底稿、脚本输出一致；严重度分布、证据覆盖率、pass/partial/fail/na 数量不得互相矛盾。
- **证据**：`quote` 与原文一致，可用省略号截断无关部分但不改关键限定词；推断证据写推理依据；不把模式库句子当原文。
- **控制**：不能只列“已有”控制；写清有效性、缺口与残余风险；`unknown` 不作为降级依据。
- **整改**：每条具体到机制与验收，避免“加强/注意/提升意识”；负面测试步骤应能直接变成测试用例；高风险动作的验收要可观察（状态码、字段缺失、审计记录、告警、审批步骤）。
- **攻击路径**：只写防御所需的步骤与前提，不写可复制载荷/命令；`threat_ids` 均在登记表存在。
- **合规**：`na` 是例外不是默认；`适用而文档未提及` 一律 fail；`pass` 要有依据；隐私需法务复核的写清楚。
- **不做的事**：不追加模板外的“总体评分/百分制安全分”；不编造 CVE、法条、实测数据；不把“未发现”写成“不存在”。

## 3. Word（`.docx`）交付

1. 以 Markdown 报告为唯一事实源；按 `docx` 技能用 `guncat_office` 生成（`run_python` 或 `shell` 均可），标题层级对应 Heading 1/2/3，表格保留表头。
2. Mermaid 图在 Word 中不要以源码形式当图：在“架构与数据流”保留元素表、信任边界表与数据流清单表（§4.3），并在原图位置写“DFD 图见 Markdown 版 §4.4；本节以流清单表呈现”，确保信息不丢。
3. 符号 ✅⚠️❌➖ 若字体不支持，改为文字 `pass / partial / fail / na`；不得改变状态。
4. 生成后按 `docx` 技能打开校验：标题、表格、中文与关键数字存在且可读；文件不是空壳。文件名与 Markdown 同主体：`安全威胁评审报告-{对象}.docx`。
5. 结论、数字、优先级必须与 Markdown 版及底稿一致；修改任一处后同步重生成并重跑脚本。

## 4. 工作底稿 JSON（`security_register.json`）

底稿是脚本输入与报告事实源。`python3 .skills/security-review/scripts/risk_score.py --example` 会打印一份完整可运行样例（企业报销审批系统），可直接拿来改。

### 4.1 结构

```json
{
  "title": "评审对象名称",
  "threats": [
    {
      "id": "T-01",
      "element": "DS-02 发票对象存储",
      "category": "Information Disclosure",
      "title": "发票对象可通过可预测 URL 匿名读取",
      "severity": "critical",
      "likelihood": 5,
      "impact": 5,
      "confidence": 95,
      "disposition": "confirmed",
      "override_reason": "",
      "scenario": "对象存储桶允许公共读且对象名由发票号+日期生成……",
      "precondition": "对象 URL 可被枚举；攻击者无需登录",
      "impact_text": "全量发票影像与身份证号泄露……",
      "evidence": [
        {"source": "S1 §3.2 对象存储", "quote": "发票原件以公共读方式存放，路径为 /invoices/{员工号}/{发票号}.pdf", "type": "direct"}
      ],
      "assumptions": ["对象名可从员工号与发票号推断"],
      "rationale": "L=5：公网匿名可读；I=5：全量敏感票据泄露；5×5=25 → critical",
      "existing_controls": "随机对象名（partial，未改变公共读）",
      "residual_risk": "即使改名，登录用户仍可遍历他人票据"
    }
  ],
  "compliance": [
    {"rule_id": "SD-01", "status": "pass", "gap": "", "recommendation": ""},
    {"rule_id": "SD-02", "status": "fail", "gap": "对象存储读接口未校验对象归属……", "recommendation": "对象读取统一经鉴权代理并校验归属；桶设为私有……"}
  ],
  "opinions": [
    {"priority": "P0", "ref_type": "threat", "ref_id": "T-01", "severity": "critical", "opinion": "……", "recommendation": "……", "owner_hint": "后端/架构", "verification_steps": ["……"], "acceptance_criteria": ["……"]}
  ],
  "attack_paths": [
    {"id": "AP-01", "title": "……", "severity": "high", "feasibility": 70, "threat_ids": ["T-03", "T-05"], "steps": [{"order": 1, "title": "……", "description": "……", "threat_ids": ["T-03"]}]}
  ],
  "clusters": [
    {"id": "CL-01", "title": "……", "severity": "critical", "common_weakness": "……", "threat_ids": ["T-01"], "affected_elements": ["DS-02"]}
  ]
}
```

> `compliance` 在实际底稿中必须包含全部 28 条（示例为节选）。`attack_paths`、`clusters`、`opinions`、`scenario` 等报告字段可省略或带全，脚本只强制校验下列规则；但报告所需的文本字段应写全，不要等写报告时再编。

### 4.2 脚本强制校验（errors，必须清零）

| 代码 | 检查 |
|---|---|
| 退出码 2（不输出校验 JSON） | 文件不可读、JSON 非法、未提供输入；错误打印到 stderr |
| `E-INPUT` / `E-TITLE` / `E-THREATS` / `E-COMPLIANCE` / `E-OPINIONS` / `E-PATHS` / `E-CLUSTERS` | 顶层不是对象、缺 `title`、各顶层字段类型错误 |
| `E-THREAT` / `E-THREAT-ID` / `E-THREAT-DUP-ID` | 威胁条目须为对象；`id` 形如 `T-01`（两位以上数字）；同一底稿内唯一 |
| `E-ELEMENT` / `E-THREAT-TITLE` / `E-CATEGORY` / `E-SEVERITY` | `element`、`title` 非空；`category` 为六类英文名之一；`severity` 为 critical/high/medium/low 之一 |
| `E-LEVEL` | `likelihood`、`impact` 为 1–5 的整数 |
| `E-OVERRIDE-REASON` / `E-DOWNGRADE` | 声明 severity 高于分档：须写非空 `override_reason`（否则 `E-OVERRIDE-REASON`）；低于分档：报 `E-DOWNGRADE`，须修正 L/I 或上调 |
| `E-CONFIDENCE` / `E-DISPOSITION` | `confidence` 为 0–100 整数；若提供 `disposition`，须与置信度分档一致（≥80 confirmed；60–79 likely；<60 needs_confirmation） |
| `E-EVIDENCE-NONE` / `E-EVIDENCE-FIELD` | 每条威胁至少 1 条证据；每条证据 `source`、`quote` 非空且 `type` ∈ direct/inferred |
| `E-INFERRED-CONFIDENCE` | 证据全为 `inferred` 时 `confidence` 必须 <60（且 disposition 为 needs_confirmation）；仅 inferred 不得标 confirmed/likely |
| `E-COMPLIANCE` / `E-COMPLIANCE-MISSING` / `E-COMPLIANCE-UNKNOWN` / `E-COMPLIANCE-DUP` | 合规条目须为对象；28 条规则逐一出现且仅一次；不允许未知规则号 |
| `E-COMPLIANCE-STATUS` | 状态 ∈ pass/partial/fail/na |
| `E-COMPLIANCE-GAP` | `fail`/`partial`/`na` 的 `gap` 非空（na 写不适用原因） |
| `E-COMPLIANCE-RECOMMENDATION` | `fail`/`partial` 的 `recommendation` 非空 |
| `E-OPINION` / `E-OPINION-PRIORITY` / `E-OPINION-REF-TYPE` / `E-OPINION-REF-MISSING` | 意见须为对象；优先级 ∈ P0–P3；`ref_type` ∈ threat/compliance；`ref_id` 必须在对应清单中存在 |
| `E-PATH` / `E-PATH-ID` / `E-PATH-DUP-ID` / `E-PATH-THREATS` / `E-PATH-REF` | 攻击路径须为对象；`id` 唯一且形如 AP-NN；`threat_ids` 至少 2 条且不重复、均存在 |
| `E-CLUSTER` / `E-CLUSTER-ID` / `E-CLUSTER-DUP-ID` / `E-CLUSTER-THREATS` / `E-CLUSTER-REF` | 威胁簇须为对象；`id` 唯一且形如 CL-NN；`threat_ids` 非空且均存在 |

警告（warnings，不阻断但需复核）：

- `W-OPINION-MISSING`：critical/high 威胁没有任何意见引用它（覆盖缺口）；
- `W-COMPLIANCE-OPINION-MISSING`：high/critical 级别规则的 `fail` 项没有任何意见引用它；
- `W-OVERRIDE`：某威胁 severity 高于 L×I 分档（确认 override_reason 合理）。

### 4.3 脚本输出字段

`--format json` 返回：`ok`（无 errors）、`title`、`decision`（BLOCK/CONDITIONAL/PASS）、`block_reasons[]`、`conditional_reasons[]`、`errors[]`、`warnings[]`（均 `{code, path, message}`）、`stats`（`threats`: total/by_severity/by_category、`evidence_coverage_pct`、`compliance`: total/by_status/by_pack、`opinions`: total/by_priority、`attack_paths`、`clusters`）、`derived_threats`（每条 `id`、`score`、`band`、`severity`、`override`）。`--format markdown` 输出可直接贴入报告 §2/附录 B 的“风险态势与发布决策（脚本汇总）”。`--format text` 为终端摘要。

### 4.4 退出码与修复顺序

- `0`：无错误（可有 warning）；`1`：存在校验错误（`--strict` 时 warning 也返回 1）；`2`：参数/输入文件/JSON 错误。
- 先修 errors（缺规则→补判；缺证据→补材料或降为 inferred/<60；定级不一致→改 L/I 或补 override_reason；悬空引用→对齐 ID）；再处理 warnings；然后重跑脚本，直到 `ok=true`，再用脚本决策与统计写报告。

## 5. 交付前一致性核对（脚本之外）

1. 报告 §1 决策/统计 == 脚本输出；§7 条数 == `stats.threats.total`；§10 状态计数 == `stats.compliance.by_status`；§11 意见数 == `stats.opinions.total`。
2. 每个 `T-NN` 在 §6/§7/§8 出现一致；每条 critical/high 有 §9 控制与残余风险、§11 意见；每个高/中风险 fail/partial 有 §10 建议。
3. 每条 STRIDE 适用格在附录 A 有“已检查”或威胁 ID；28 条合规在 §10 齐全。
4. 报告中的 `quote` 可在材料中找到；推断证据未被写成 direct；无完整密钥/PII。
5. Markdown 与 Word（如有）一致；文件已 `select_artifacts`；未验证项与法务复核项已写明。


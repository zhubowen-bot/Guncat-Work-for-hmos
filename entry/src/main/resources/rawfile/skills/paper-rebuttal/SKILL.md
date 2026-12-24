---
name: paper-rebuttal
description: >-
  以论文作者身份完成审稿 rebuttal 全流程：读取审稿意见与 PDF/LaTeX/DOCX/Markdown 论文，按 A/B/C/D 判定处置，实际修改论文源文件并维护可追溯修改日志，产出 point-by-point 的 rebuttal 或 response letter。适用于会议 rebuttal、期刊 major/minor revision、response to reviewers；不用于伪造审稿意见或代写论文。
metadata:
  guncat:
    title: 审稿意见回复（Rebuttal）
    category: academic
    interactive: false
    resources:
      references/comment-taxonomy.md: 审稿意见类型、A/B/C/D 判定条件与禁忌、严重度、整体关切与跨审稿人冲突处理
      references/rebuttal-writing-guide.md: 写作原则、三段式结构、语气红线、中英文句式库、字数分配与常见场景应对
      references/response-template.md: 会议 rebuttal 与期刊 response letter 的中英模板、修改日志与意见清单格式
      scripts/rebuttal_tracker.py: 审稿意见拆条、回复骨架、覆盖/处置/修改说明/日志/语气/字数检查的离线脚本
---

# Paper Rebuttal：以作者身份完成审稿意见回复

> 定位：作者侧 rebuttal 助手。先精读审稿意见，再带着问题读论文，逐条判定处置方式（回答 / 修改 / 礼貌反驳），完成必要修改并产出 point-by-point 回复。
> 成功标准：**每条意见都有实质回应、每处修改有据可查、每次承诺都能兑现、整体在 venue 限制内把最强证据送到审稿人眼前。**

---

## 1. 何时使用 / 不适用

**适用**：用户提供审稿意见（reviewer comments / reviews / meta-review）与论文（PDF、LaTeX 源码、DOCX、Markdown），需要分析意见、修改论文并撰写 rebuttal / response letter / author response；会议 rebuttal、期刊 major/minor revision、学位论文外审回复均可。

**不适用 / 拒绝**：伪造审稿意见或冒充审稿人；要求编造实验数据、伪造图表、虚假引用或夸大已做工作；代写整篇论文。遇到这类要求应拒绝并只提供真实、可核验的回应方式。用户只要求润色或翻译已有回复时，按其指定范围处理，不擅自改结论。

**输入不足时**：缺少审稿意见或论文无法回复；缺少论文附件时可先基于用户提供的正文/摘要工作并声明未核验处；用户未给 venue 要求时按通用规则，但**在开头声明假设**（如"按 1000 词限制拟稿，请以实际 venue 为准"）。

---

## 2. 输入读取与事实底稿

| 材料 | 读取方式（真实工具） |
|---|---|
| 审稿意见文本 / PDF / DOCX | 文本直接读；PDF 用 `parse_document`（或 `search_pdf` 定位）；扫描件 `pdf_to_images` + `view_image`；复杂排版 `parse_document` 按页核对 |
| 论文 PDF | `parse_document` 按页/按节读，`search_pdf` 定位公式、表号、数字；扫描件用 `pdf_to_images` + `view_image` |
| LaTeX 源码 | `read_file` 读主文件（`.tex`）与相关 section 文件；用 `grep` 找 `\label`、`Table`、`cite`；修改用 `edit` / `write_file` |
| Markdown / 纯文本 | `read_file`；修改用 `edit` / `write_file` |
| DOCX | `parse_document` 或 `read_docx` 读取；修改时加载 `docx` 技能（`guncat_office` / python-docx）保持样式；修改后回读核对 |
| 补充材料 / 代码 / 数据 | 按路径 `read_file` / `parse_document`；核实哪些实验结果真实可引用 |
| 辅助计算 / 文档生成 | `run_python` / `shell` 做小型校验（如检查 LaTeX 引用键、统计草稿字数）；正式 Word/Excel 用 `guncat_office` |

**先建事实底稿（内部或工作文件）**：论文标题与投稿编号；审稿人与分数/置信度；meta-review 核心关切；每条意见在论文中的对应位置（§/表/图/式/页/行）；论文已有的证据（数字、定理、附录）；明确哪些缺什么（缺方差、缺基线、缺消融）。**没有读完相关论文位置之前，不写任何回复。**

---

## 3. 工作流（严格按阶段，可回退）

### 阶段 0｜收集输入、约束与授权

- 确认输入齐备：全部审稿意见 + meta-review（如有）+ 论文源文件 + 补充材料；缺失时向用户列出缺口，或在合理假设下继续并声明。
- 提取 **venue 硬约束**：rebuttal 字数/字符上限、是否允许提交新实验/补充材料、是否可修改论文（camera-ready / revision 阶段）、回复语言、截止时间与格式（Markdown/PDF 提交框/期刊 response letter）。
- 确认 **修改权限**：用户是否允许直接修改论文源文件；不允许则只输出逐条修改建议与可直接替换的文本片段，不静默改文件。
- 不编造审稿人未说过的话；审稿意见引用必须忠实于原文（可删节，用 `[...]` 标注省略，不改语义）。

### 阶段 1｜拆解审稿意见，建立最小回复单元

- 用脚本辅助拆条：

  ```bash
  python3 .skills/paper-rebuttal/scripts/rebuttal_tracker.py extract --reviews reviews.md --output comments.json --checklist comment-checklist.md
  ```

  先 `extract_skill_assets("paper-rebuttal")` 释放脚本。脚本按 `Reviewer 1 / 审稿人 1 / R1` 等标题与编号条目拆条，输出 `comments.json`（含 ID、原话、待填字段）与可读清单。**脚本拆条是初稿**：多层编号、合并段落、表格型意见需人工核对，必要时直接编辑 `comments.json` 或手工建立清单。
- 每条意见归入一个**类型**（新颖性质疑 / 方法质疑 / 实验不足 / 结果质疑 / 理解与表述 / 文献遗漏 / 写作与格式 / 局限性 / 超范围要求）与**严重度**（Major / Minor / Question），详见 `references/comment-taxonomy.md`。
- 提取整体关注点：各审稿人评分与置信度、meta-review 首要关切、**被 ≥2 位审稿人重复提到的问题**（几乎必然是真实弱点，优先处理，通常在总述段与正文都回应）。meta-review 的关切必须在开头回应。

### 阶段 2｜带着意见读论文，逐条判定 A/B/C/D

先读论文相关章节与图表，再判定，**严禁未读论文就写回复**。判定标准与判定条件严格按 `references/comment-taxonomy.md`：

| 类别 | 何时用 | 处置 | 禁忌 |
|---|---|---|---|
| **A 可直接回答** | 论文已有明确答案、审稿人误解或未注意到 | 不改论文；回复中给出实质解释 + 精确位置（§/Page/Line/Eq./Table/Figure） | 只写"请见第 X 节"而不解释；对因表述不清导致的误读不顺手升级为 B |
| **B 需小修改** | 表述不清、术语不一致、缺引用、图表说明不足、笔误等，不改核心内容 | 直接改论文，记入日志；回复给"Change made" | 借 B 之名改核心结论/实验；改了不记录 |
| **C 需实质修改** | 缺关键实验/消融/基线/分析，或结论超出证据 | 先评估可行性与授权；能补的补做并更新论文+图表+结论；不能补的诚实说明+已有证据+future work，并弱化过强措辞 | 编造结果；承诺无法兑现的事；把"没做"写成"已有" |
| **D 意见不成立** | 同时满足：意见基于事实性错误 + 有硬证据（原文/文献）+ 反驳不会显得防御 | 礼貌反驳（认同合理内核 → 澄清事实 → 给证据/行动） | 说审稿人"错了/没读懂"；情绪化；无硬证据时硬刚（应降级 A 或升级 B） |

**判定纪律**：

- **审稿人优先假设**：默认意见多数合理；只有当证据充分时才反驳。拿不准时选"承认并澄清/修改"，而不是对抗。
- **C 类必须评估可行性**：现有数据/代码/算力能否在截止前完成？能否给出可验证的补充结果？若不能，回复结构 = 承认重要性 + 给出已有证据（部分回应）+ 明确限制与 future work + 修改 Limitation/结论措辞。**任何新实验/新分析/新引用必须由用户确认可做且确实做了**；未授权时列入待确认清单，不先写"已完成"。
- **D 类必须用户确认**（或至少有可核对的原文/文献硬证据）：列出"审稿人主张 vs 事实"的证据对照；若证据不足，降级为 A 类解释或 B 类澄清性修改。D 类回复先找可认同的部分，再澄清。
- **A↔B 的判断**：如果审稿人误解是因为论文写得不够醒目，除了回答，顺手把关键说明补进论文（升级为 B）往往更有效；如果只是审稿人漏看且论文已写得清楚，A 即可。
- **跨审稿人冲突**：两位审稿人要求相反（如"补更多实验"vs"篇幅太长"）时，分别回应、说明取舍依据（venue 限制、核心 claim、证据优先级），必要时在总述段说明整体权衡；不要在两封回复里自相矛盾。meta-review 优先级最高。
- **超出范围的请求**：礼貌说明本文聚焦与边界，给出可部分回应的内容或 future work，不攻击审稿人。

### 阶段 3｜制定修改计划与修改日志

在任何改动之前，先把每条 B/C 意见映射成具体修改动作：

| 意见 ID | 处置 | 位置 | 修改类型 | 具体改什么 | 需补实验/数据？ | 负责人/状态 |
|---|---|---|---|---|---|---|
| R1.1 | C | §4.2, Table 2 | 新增实验/统计 | 5 seeds 均值±方差 + 配对检验 | 有数据即可 | 待做 |
| R1.3 | B | §3.2 第 2 段 | 补定义 | 定义 λ 与取值范围 | 否 | 待做 |

- 优先处理 Major 与重复关切；**控制改动范围**：不要为每条 minor 重写全文，不要引入审稿人没要求的新 claim。
- 若同一根因导致多条意见，合并修改但回复中分别回应。
- 建立修改日志文件（`change-log.md` 或 `change-log.csv`），列：意见 ID / 修订稿位置 / 修改类型 / 修改内容摘要 / 修改前→修改后（可选）/ 时间或版本。**日志是 rebuttal 中 "Change made" 的唯一事实源**；没有真实发生的修改不写进日志。

### 阶段 4｜实际修改论文（仅 B/C，且用户授权）

- **LaTeX**：用 `edit` 精确替换或 `write_file` 改写受影响 section；保持术语、符号、编号、`\label` / `\ref` 一致；新增表/图后检查引用编号与交叉引用；如本机有可用 TeX 工具可编译检查，否则用 `grep` 自查括号/环境配对与引用键（用 `python3` 写小脚本检查 `\cite` 键是否存在、`\ref` 是否有对应 `\label`）。不要声称"已编译通过"除非确实编译了。
- **Markdown / 纯文本**：`edit` 精确修改；同步更新摘要/引言/结论/局限中的相关措辞；图表说明与原数据一致。
- **DOCX**：加载 `docx` 技能（`guncat_office` / python-docx）按样式修改；保留批注/高亮策略（如 venue 要求修订高亮）；改后回读关键段落核对未破坏版式与交叉引用。PDF 通常不能直接编辑：若只提供 PDF，明确说明产出的修改清单或新 Markdown/LaTeX 文本需要用户回填源文件，不谎称改了 PDF。
- **数据与实验**：只有真实运行/已有结果才能写入。新结果要更新正文数字、表格、摘要、结论、Limitations 等所有出现处；不要只改一处造成自相矛盾。
- 每次实质修改后更新修改日志；修改完成通读受影响章节，核对是否引入新矛盾（数字、符号、图表编号、claim 强度）。

### 阶段 5｜撰写 point-by-point 回复

先用脚本生成骨架：

```bash
python3 .skills/paper-rebuttal/scripts/rebuttal_tracker.py skeleton --comments comments.json --output rebuttal-draft.md --language en --title "Paper Title"
```

然后按 `references/response-template.md` 与 `references/rebuttal-writing-guide.md` 重写为最终稿（骨架只是结构，不保留占位符）：

- **开头**：感谢（一句）+ 回应 meta-review / 整体评价与主要关切 + 3–5 条主要修改（对应 Major 与补充实验）。不要通篇客套；meta-review 关切的回应必须靠前。
- **每位审稿人**：先一句回应其整体评价/分数；再逐条回复。
- **每条回复三段式**：
  1. 引用审稿人原话（或精确概括），保留原意；
  2. **Response**：结论先行——同意/部分同意/澄清；A 类给解释 + 精确位置；D 类给澄清 + 硬证据；B/C 类确认问题并给方案；
  3. **Change made**（仅 B/C）：修改位置 + 内容摘要 + 新结果/新数字，与修改日志完全一致。
- **语气**：感谢在前、对事不对人、每条必答、不防御、不夸大；已完成的修改用过去时（`We have added ...`），计划中的写 future work，不冒充已完成；不写 "obviously / clearly / the reviewer is wrong / infeasible" 等红线措辞。
- **篇幅**：Major 最长、Question 次之、Minor 最短；严格遵守 venue 字数上限（若超限，优先压缩 A 类解释与重复内容，不删条目、不删关键证据）。会议 rebuttal 若不改论文，则删除所有 "Change made" 与 Summary 表，以证据与澄清为主；若允许补充材料，写明 "see supplementary material, Section X" 并真实提供。
- **一致性**：回复中引用的表号/数字/修改位置必须与改后的论文一致；Summary of Changes 表与修改日志逐条一致；不同审稿人处对同一问题的说法一致。
- **语言**：回复语言与审稿意见一致（通常英文）；论文修改使用论文原语言；中文期刊/中文意见用中文（见指南第五节）。

### 阶段 6｜检查、交付与收尾

1. 用脚本做形式与一致性检查：

   ```bash
   python3 .skills/paper-rebuttal/scripts/rebuttal_tracker.py check --comments comments.json --response rebuttal.md --log change-log.md --venue-limit 1000
   python3 .skills/paper-rebuttal/scripts/rebuttal_tracker.py check --comments comments.json --response rebuttal.md --log change-log.md --json
   ```

   脚本核对：是否每条意见都有显式编号回复且非空；每条 A/B/C/D 是否合法；B/C 是否有修改说明且出现在修改日志；是否存在未替换占位符、直接指责/防御性措辞；开头是否致谢；字数是否超限（近似计数，最终以 venue 系统为准）；修改日志中是否有未知编号或 A/D 误记。**脚本不判断回复是否有说服力**；warning/error 逐条人工处理，不要为过检而删除必要内容。
2. 人工终检（见第 6 节验收清单）：逐条对照审稿意见与论文原文；核对所有数字/表号/页号；确认没有承诺未做之事；请用户复核 D 类措辞与 C 类未完成实验的表述。
3. 交付物：
   - `rebuttal.md`（或 `response-letter.md`，按 venue 命名）——主交付；
   - 修改后的论文源文件（如有修改；DOCX 时同时保留修改记录与高亮说明）；
   - `change-log.md`（修改日志，与回复中 Summary of Changes 同源）；
   - 可选：意见清单表 `comment-checklist.md` / `.csv`（或加载 `xlsx` 技能用 `guncat_office` 生成），封面信 cover letter（期刊 revision 常用）。
   - 交付前 `select_artifacts([...])`，并用 `read_file` / `parse_document` 回读关键文件确认无截断/乱码；最终回复用户列出文件路径、已完成/待用户确认的条目（尤其 C 类未完成实验、D 类反驳、新增引用）。
4. 若写入失败：保留完整 Markdown 回复并说明失败原因；不虚构文件路径或交付回执。

---

## 4. 常见场景速查

| 场景 | 做法 |
|---|---|
| 审稿人误解了方法设定 | 先承认表述可能不够清楚 → 澄清事实并给位置 → 顺手在论文中补充说明（升级 B 更稳） |
| 要求补新基线/新数据集/消融 | 能做则做并更新主表/结论/摘要+日志；不能做则诚实说明资源/时间限制 + 给已有部分证据 + 收窄 claim + future work |
| 要求与 [X] 对比或质疑新颖性 | 给对比表/机制差异 + 引用 [X] 具体设定；若确实接近，承认并突出真实增量，不强行辩称首创 |
| 两位审稿人要求矛盾 | 分别回应，说明权衡（venue 限制/核心 claim），必要时总述段说明；不在一处答应、另一处拒绝而不解释 |
| 分数低、整体评价负面 | 开头感谢并回应核心关切；优先解决 meta-review/重复问题；不要空泛求情或堆形容词；用新增证据与明确修改改变判断 |
| 审稿人提到伦理/诚信质疑 | 只回应可核查事实，提供证据/澄清；不情绪化；必要时建议联系 AC/编辑；不伪造合规材料 |
| 期刊 major revision | 逐条回复 + 修订稿高亮/clean 版本说明 + point-by-point + Summary of Changes；可附 cover letter；回复可较长但结构清晰 |
| 会议短 rebuttal（不改论文） | 删除 Change made / Summary 表；按"整体回应 → Major 逐条 → 其余简答"分配字数；只承诺可在讨论期/终稿兑现的事 |
| 审稿人要求做另一篇论文的工作 | 礼貌说明超出本文范围与原因，给可回应的部分或 future work，不攻击审稿人 |
| 用户只给 PDF 无源文件 | 产出逐条修改建议 + 可直接粘贴的修订段落；说明需用户在源文件中落实；不声称改了 PDF |

---

## 5. 硬性规则（违反任意一条即返工）

1. **不伪造**：不编造审稿人意见、实验结果、数据、图表、修改位置、页码、表号、引用；没做的实验不写"已完成"；不把计划时态写成已完成。
2. **修改可追溯**：每处 B/C 修改都有修改日志条目并对应意见 ID；回复中的 Change made 与日志/论文实际内容一致；不静默改动或夸大改动。
3. **每条必答**：禁止遗漏任何审稿人意见；相似意见可合并回复但须分别列出 ID 或明确交叉引用；不得只回 Major 忽略 Minor/Question。
4. **A/B/C/D 判定有据**：D 类须同时满足事实性错误 + 硬证据 + 不显防御；C 类须评估可行性并获用户确认（尤其新实验）；拿不准先问用户，不擅自替用户承诺。
5. **证据锚定**：任何声明落到具体位置（§/页/行/式/图表）或具体数据；"已修改"要能指出修改在哪；不空说"已充分说明"。
6. **语气红线**：不讽刺、不威胁、不指责审稿人个人、不说 "obviously / clearly / nonsense / the reviewer is wrong / 没读懂"；承认局限时真诚，不卑不亢。
7. **不夸大、不越界**：不把审稿人的合理批评包装成误解；不通过选择性引述歪曲审稿意见；不伪造同行评审流程（如私联审稿人、威胁 AC）。
8. **忠实引用**：引用审稿人原话可删节但不得改语义；引用文献/数据须真实可查；外部文献用 `web_fetch` / 联网搜索核实后再写。
9. **诚实说明限制**：无法补的实验、无法访问的数据、超出范围的要求，如实说明原因并给替代方案；不找借口，也不硬撑。
10. **遵守 venue 限制**：字数/格式/匿名/补充材料规则是硬约束；脚本计数仅为近似，最终以 venue 系统与官方要求为准；不确定时向用户确认。
11. **不泄露**：不把审稿意见、未发表稿件发到无关外部服务；回复中不暴露不应公开的身份/元数据（双盲期间）。
12. **不代写不端**：拒绝伪造数据、虚假引用、代写整篇论文或欺骗性回复。

---

## 6. 输出契约与验收

**主交付 `rebuttal.md` 结构**：

1. 标题 `Response to Reviewers`（中文：`审稿意见回复`）+ 论文信息 + 致谢与总述（回应 meta-review、主要修改 3–5 条）。
2. 按审稿人分节：每位先一句整体回应，再 `[R1.1] 主题` 逐条：引用块 → **Response** → **Change made**（仅 B/C）。
3. `Summary of Changes` 表：Comment / Location in Revision / Change（与修改日志一致；会议不改稿场景可省略）。
4. 结束语 + 署名。
5. 独立文件：`change-log.md`（意见 ID / 位置 / 修改类型 / 摘要 / 状态）；如修改论文则交付修改后的源文件。

**验收清单**：

- [ ] 所有审稿人、所有意见（含 meta-review 与 minor）都有显式回应；回复中的意见编号与 `comments.json` 一一对应。
- [ ] 每条 A/B/C/D 判定符合 `comment-taxonomy.md`；C 类已确认可行性/授权，未完成项已如实说明并弱化过强措辞；D 类有硬证据且措辞礼貌、用户已复核。
- [ ] 每处 B/C 修改真实发生在论文中（打开文件核对），并同时出现在修改日志与回复 Change made；数字/表号/章节位置前后一致。
- [ ] 没有编造数据、引用、修改或承诺；没有把"计划"写成"已完成"。
- [ ] `rebuttal_tracker.py check` 无 error（warning 已逐条处理）；字数在 venue 限制内（保留证据后仍超限则先与用户确认取舍）。
- [ ] 开头回应了 meta-review/整体关切；语气专业、不防御；语言与审稿意见一致。
- [ ] 交付文件可读、无占位符、无截断；已 `select_artifacts`，最终回复列出文件与待用户确认项。

---

## 7. 参考文件导航

- `references/comment-taxonomy.md`：**阶段 1/2 必读**。九类意见、A/B/C/D 判定条件与执行、禁忌、严重度、整体关切提取、跨审稿人冲突、常见审稿人画像、判定边界案例与填表模板。
- `references/rebuttal-writing-guide.md`：**阶段 5 必读**。写作原则、三段式、篇幅分配、语气红线、英文与中文句式库、各场景（新颖性/补实验/无法完成/方法误解/伦理/冲突/低分）应对、字数压缩与终检。
- `references/response-template.md`：**阶段 5/6 必读**。会议 rebuttal、期刊 response letter、中文回复模板、修改日志与意见清单模板、Summary of Changes 写法。
- `scripts/rebuttal_tracker.py`：离线拆条/骨架/检查脚本（`extract / skeleton / check`）。不读论文、不判断说服力；所有输出需人工核对。

---

## 8. 快速判定口诀

- **先读意见再读论文，先判定再动笔**；没有证据不写回复。
- **A 类要解释、B 类要落纸、C 类要真做或诚实说、D 类要硬证据且体面**。
- **能改就改，不能改就收窄 claim 并说明**；审稿人最反感的是"解释等于没改"和"承诺等于没做"。
- **Meta-review 是命题作文，重复关切是必答题**；Major 拿篇幅，Minor 拿速度。
- **Change made 是给审稿人核对的收据**：位置、内容、新数字，三样齐全。

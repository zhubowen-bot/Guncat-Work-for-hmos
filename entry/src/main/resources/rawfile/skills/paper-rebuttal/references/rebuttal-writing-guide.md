# Rebuttal 写作指南

供 `paper-rebuttal` 在阶段 5（撰写）与阶段 6（终检）加载。回复的目标不是"赢辩论"，而是让审稿人相信：**你认真读了意见、该改的改了、不能改的说清楚了、结论比之前更可信。**

---

## 一、写作原则

1. **感谢在前，实质在后**：开头感谢简短（一句），重点放在具体回应与新增证据；不要通篇客套或空泛表决心。
2. **结论先行**：每条回复第一句就回答"你接不接受、怎么处理"。审稿人时间有限，先让他看到答案，再看解释。
3. **每条必答**：所有意见（含 Minor、Question、meta-review）逐条回应；相似意见合并时，在每个提出者处都显式给出该 ID 的回应，必要时写 "see also our response to R2.1"。
4. **证据导向**：任何声明都要落到具体位置（章节/页/行/公式/图表编号）或具体数据（均值、方差、p 值、样本量）。新增结果给数字与表号，不只说"we added more experiments"。
5. **不防御、不夸大**：承认真实弱点；对合理批评先认同（"We agree..." / "We thank the reviewer for pointing out..."）再给方案；承诺只写确定能兑现的——已完成的修改写过去时，未完成的写 future work，不把计划写成已完成。
6. **时态区分**：已完成用 "We have revised/added/updated..." / "we now report..."；计划用 "we plan to / we will investigate in future work"；不要混用。
7. **具体可核对**：修改位置、表号、数字、新增行号越具体越可信；"we have thoroughly revised the paper" 这类空话没有信息量。
8. **一致**：对同一问题的说法在多位审稿人处、Summary of Changes、修改日志、论文正文中保持一致。

---

## 二、单条回复结构（三段式）

```
[R1.2] <主题词，如 "Difference from PromptAD">

> <审稿人原话或精确概括（可删节，用 [...] 标注省略，不改语义）>

**Response**: <结论先行。A 类：解释 + 原文位置；D 类：认同合理内核 + 澄清事实 + 硬证据；B/C 类：确认问题 + 具体方案/新结果。>

**Change made**: <仅 B/C 类。修改位置（§/Page/Table/Figure/Appendix）+ 内容摘要 + 新数字；与修改日志一致。>
```

**篇幅分配**：Major > Question > Minor。Major 通常 80–200 词；Minor 1–2 句；整体超字数时，优先压缩 A 类解释与重复客套，**不删条目、不删关键证据**。R1.1 示例：

> **Response**: We agree that the single-seed result is insufficient to support a general improvement claim. Following your suggestion, we ran all methods with five random seeds. The mean improvement on MVTec-AD is now 1.4 points with std 0.3 (paired t-test p < 0.01); on VisA it is 0.9 points with std 0.4, which we now report explicitly rather than claiming uniform gains.
>
> **Change made**: We replaced the single-run results in Table 2 (Section 4.2, Page 6) with mean ± std over five seeds and added paired significance tests; the Abstract and Section 1 now state the improvement as "1.4 points on MVTec-AD and 0.9 points on VisA (five seeds)" instead of "significant gains across benchmarks". The full per-seed results are in Appendix C.

---

## 三、语气红线

| 禁止 / 避免 | 替换为 |
|---|---|
| "The reviewer is wrong / misunderstood." | "We apologize for the ambiguity; we have clarified..." / "We respectfully clarify that..." |
| "This is impossible / infeasible." | "This requires resources beyond the revision period; within the revision period we provide ..., and a comprehensive study is planned as future work." |
| "Obviously / Clearly / It is well known." | 直接陈述依据与推理："As shown in Eq. (4), ..." |
| "The authors failed to..."（若你引用审稿人语可保留，自己写时） | "The paper does not report..." / "Section 4.1 omits..." |
| 重复审稿人的负面词（"weak", "trivial", "flawed"） | 中性概括："Regarding the concern on the limited empirical scope..." |
| "We completely disagree." | "We see the point differently and would like to clarify..." |
| "As we already said in the paper..."（不耐烦） | "We apologize that this was not stated clearly; in Section 3.2 ..." |
| "This is beyond the scope of this paper."（生硬拒绝） | "While X is valuable, our paper focuses on Y; we now discuss X as a limitation and future direction in §6." |
| 过度承诺："We will run all experiments on 10 datasets." | 只承诺已做或确定可做的；无法兑现的写 future work 并说明限制 |
| 求情 / 空洞："We really hope you can raise your score." | 用新增证据与明确修改改变判断；结尾可写 "We hope the revisions address your concerns." |

**其他注意**：

- 对审稿人的合理之处先认同再回应（哪怕只认同其中一点），避免全盘否定。
- 不揣测审稿人动机或水平；不讽刺；不居高临下。
- 遇到伦理/诚信质疑：只陈述可核查事实，提供证据，不与审稿人争辩；必要时说明会配合 AC/编辑。
- 双盲期间不在回复中泄露作者身份/机构/致谢等不应公开信息（除非 venue 允许非匿名 revision）。
- 不引用审稿人未给出的信息，不歪曲审稿意见原意；引用原文可删节但不改语义。

---

## 四、常用句式库（英文）

**开头致谢 / 总述**

- "We thank all reviewers for their constructive feedback. We have carefully revised the manuscript accordingly."
- "We are grateful for the recognition of [优点]. Below we address each concern in detail."
- "We especially thank the reviewers for raising [核心关切]; we have made [具体修改] to address it."

**整体回应**

- "We thank the reviewer for the positive assessment of [优点]. We agree that [核心关切] is important and have addressed it by [具体修改]."

**A 类（直接解释）**

- "We thank the reviewer for the question. X is in fact addressed in §Y (Page Z, Lines A–B): ..."
- "We apologize for not making this sufficiently clear. The key distinction is that ..."
- "The reviewer is right that [X]; in our setting, however, [clarification], as shown in Eq. (N) / Table M."
- "As reported in Table N (Section 4.2), ..."

**B 类（小修改）**

- "We agree and have revised §X accordingly. The revised text now reads: '...'"
- "We have added citations to [X, Y] and discussed their differences in §2 (Page P)."
- "We have added the definition of λ immediately after Eq. (2) in §3.2 (Page 4)."
- "We have expanded the Limitations section (§6) to discuss [限制]."

**C 类（实质修改 / 补实验）**

- "Following the suggestion, we conducted a new experiment on [dataset/setting]. The results (Table N, Page P) show that ..., which supports our claim."
- "We have added an ablation study on X (§Y, Table Z). Removing X degrades performance by N%, confirming its contribution."
- "We have replaced the single-seed results with mean ± std over five seeds (Table 2, Page 6). The gains remain significant (paired t-test, p < 0.01)."
- 无法完成时：
  - "A full study on X requires [reason: proprietary data / resources beyond the revision period / ...]. Within the revision period, we provide [已有证据] in §Y (Table Z), which partially addresses the concern."
  - "We now explicitly state this limitation in §6 and have revised the claims in the Abstract/§1 from '...' to '...' to avoid overstatement."
  - "We agree that a comprehensive evaluation of X is an important direction and plan to investigate it in future work."

**D 类（礼貌反驳）**

- "We respectfully clarify that ... Specifically, Eq. (N) assumes ..., which holds in our setting because ..."
- "While [cited work] is related, it differs in [aspect]: [X] targets ..., whereas our method addresses ... We have added this discussion to §X to prevent confusion."
- "We agree that [合理内核]; however, the experiment in Table N controls for ... and therefore ..."
- "We could not reproduce the claimed [X] under our setting; our Table 4 shows ..., and we have clarified the protocol in §4.1."

**收尾**

- "We hope the revisions address all concerns. We are happy to make further adjustments if needed."
- "We thank the reviewer again for the helpful suggestions, which have substantially improved the paper."

---

## 五、中文场景

中文期刊/学位论文/中文审稿意见时，回复用中文，结构与句式对应替换：

- 开头："感谢审稿专家的宝贵意见。我们已逐条修改，具体回复如下。"
- A 类："感谢您的提问。本文第 X 节（第 X 页第 X 段）已对此进行说明：……"
- B 类："感谢您的指正。我们已在修订稿第 X 节补充/修改了……，修订后表述为：'……'。"
- C 类："遵照您的建议，我们补充了 XX 实验，结果见修订稿表 N（第 X 页）。……" / "由于 XX 限制，短期内难以完成 XX 实验；我们在修订稿中提供了已有证据（第 X 节），并在第 X 节"研究局限"中说明，未来将……"
- D 类："感谢您的仔细审阅。经核对，此处可能存在误解：本文设定为……（见式 (N)），因此……。为避免歧义，我们已在修订稿第 X 节补充说明。"
- 语气：谦逊、直接、不卑不亢；避免"你错了""显然""众所周知"；不要过度自贬或空泛感谢。

---

## 六、各场景应对要点

| 场景 | 回复骨架（英文示例见第四节） | 关键动作 |
|---|---|---|
| 新颖性质疑 | 感谢 → 承认与该工作相关 → 说明本质差异（问题/机制/设定/证据）→ 给对比表/新讨论 | B 补相关工作差异；若确有增量局限，诚实定位贡献边界并突出真实价值 |
| 要求补新实验/新基线 | 认同重要性 → 说明已完成的新实验与结果（表号/数字）→ 更新 claim | C；先确认数据/算力/授权；结果真实才写；同步主表/摘要/结论 |
| 无法完成新实验 | 认同 → 说明不可行原因（数据/算力/时间/伦理）→ 给已有部分证据 → 收窄 claim → future work | C + B；修改 Limitations 与过强措辞；不要只写"future work"而不做任何修改 |
| 方法误解 | 感谢/致歉表述不清 → 澄清事实与位置 → 顺手在论文中补充说明 | 优先 B；不要只回 A 让审稿人重读 |
| 结果/统计质疑 | 直接回应数字与协议 → 补方差/显著性/逐数据集结果 → 修正过度概括 | C（补统计）或 A（解释协议）+ 必要时 B 改措辞 |
| 审稿人要求做另一篇论文工作 | 感谢 → 说明本文范围与理由 → 给可回应部分 → future work | 礼貌拒绝越界要求；不让回复显得敷衍；不攻击审稿人 |
| 分数低/总体负面 | 感谢 → 概括收到的核心关切 → 逐条给最强证据与修改 → 不空泛求情 | 优先 meta-review 与重复问题；用证据改变判断，不情绪化 |
| 多审稿人重复关切 | 各自给完整回答（或明确交叉引用）→ 同一修改/证据，保持一致 | 集中资源补一个最强证据，多处复用 |
| 审稿人之间要求冲突 | 分别回应 → 说明取舍依据（核心 claim/venue 限制/篇幅）→ 必要时总述段说明 | 不在一处答应、另一处拒绝而不解释；以 meta-review 为优先 |
| 伦理/诚信/合规质疑 | 只陈述可核查事实 → 提供证据/文件/澄清 → 说明会配合 AC/编辑 | 不对抗、不情绪化、不伪造；必要时建议走官方流程 |
| 期刊 major revision | 开头总述 + 逐条回复 + Summary of Changes + 修订稿高亮说明 | 可较长但结构清晰；cover letter 可附；逐条对应编辑意见 |
| 会议短 rebuttal（不改稿） | 删除 Change made/Summary 表 → 按整体回应 + Major 逐条 + 其余简答分配字数 | 只承诺可兑现之事；新实验写"preliminary results / supplementary"并真实提供 |

---

## 七、字数预算与压缩

1. **先确认上限**：venue 的 rebuttal 框通常按词/字符；期刊回复一般无硬上限但也有编辑耐心上限。脚本 `--venue-limit` 是近似计数（CJK 字符 + 英文词），最终以 venue 系统为准。
2. **预算分配建议**（会议短 rebuttal）：开头总述 10–15%；Major 每条 15–25%；其余意见合并简短回应；收尾 <5%。先保证每条都有实质回应，再增加证据细节。
3. **压缩顺序**：
   - 删除重复客套与"we have thoroughly revised"式空话；
   - 合并对同一修改的重复描述，用 "see R1.1" 交叉引用；
   - 把长解释移到论文/补充材料并在回复给位置（需真实可查）；
   - 缩短 Minor 回复为 1 句 + 位置；
   - **不删**：Major 的关键新数据、关键证据位置、对每条意见的明确态度、必要的限制说明。
4. **不要为了字数删掉诚实性**：无法完成的实验说明、对 claim 的收窄、D 类证据不能省；宁可精简A 类解释。

---

## 八、终检对照（写完回复后逐条过）

- [ ] 回复开头是否有一句致谢 + 对 meta-review/整体关切的回应 + 3–5 条主要修改？
- [ ] 每位审稿人、每条意见（含 minor/question）是否都有显式、非空、编号正确的回答？
- [ ] 每条是否"结论先行"？审稿人能否在第一句看到你接受/澄清/反驳的态度？
- [ ] A 类是否给了实质解释 + 精确位置（不只是"见 §X"）？
- [ ] B/C 类是否都有 "Change made"（位置 + 内容 + 新数字），并与修改日志、改后论文一致？
- [ ] C 类无法完成的：是否诚实说明原因 + 已有部分证据 + 收窄 claim/future work？有没有编造或过度承诺？
- [ ] D 类：三条件满足？先认同合理内核？有无"reviewer is wrong / obviously / 没读懂"等红线措辞？
- [ ] 是否回应了审稿人之间的冲突，并保持不同回复间事实一致？
- [ ] 有没有把计划写成已完成、把"我们会在 revision 做"写成"已做"？
- [ ] 没有直接引用审稿人负面词来刺激对方；语气专业、感谢适度、不过度自贬或求情。
- [ ] 语言与审稿意见一致；双盲信息未泄露；没有占位符（TODO / <...>）。
- [ ] 字数在上限内（`rebuttal_tracker.py check` 无 error/warning 未处理）；表号/页号/数字与修改后的论文逐条核对。
- [ ] D 类措辞与 C 类未完成实验的表述已请用户复核。

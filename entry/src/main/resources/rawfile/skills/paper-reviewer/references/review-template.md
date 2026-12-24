# Review Template：OpenReview 标准评审模板与写作规范

供 `paper-reviewer` 在 Step 7（撰写）与 Step 8（交付）加载。输出语言跟随论文语言：英文论文用英文模板，中文论文用中文模板；section 结构一致。用户或 venue 提供官方 form 时以官方为准。

---

## 一、标准模板（英文论文 → 英文 review）

```markdown
# Paper Review: <Paper Title>

**Venue / Track**: <e.g., ICLR 2027 submission; thematic track>  **Reviewer expertise**: <one line>
**Review scope**: <full paper + appendix; or: abstract/introduction only — incomplete manuscript>

## Summary
<3–5 sentences in your own words: the problem, the core idea/method, the main results.
Do not copy the abstract; do not evaluate here. Show the authors and AC that you understood the paper.>

## Strengths
<Ordered by importance; usually 3–5 items. Each = bold claim + paper evidence (section/table/figure/equation/number) + why it matters.>

1. **<Claim>.** <Evidence: "In Section 3.2 and Eq. (5), ...; Table 2 reports ... on X, outperforming ... by ...".> <Why it matters.>
2. ...

## Weaknesses
<Ordered by severity, major first. Each = problem + location/evidence + why it matters + actionable fix or validation experiment. Only evidence-backed issues; mark speculation explicitly.>

1. **<Problem>.** <Detailed evidence and impact.> <Suggested fix / what would change the judgment.>
2. ...

### Minor Comments
<Typos, notation, figure readability, missing non-critical references — with page/section/line. These do not materially affect the score.>

- <...>

## Questions to Authors
<Only questions whose answers would change the assessment; include the relevant section.>

1. <Question> (see Section 4.2)
2. ...

## Limitations
<Did the authors honestly discuss limitations? Are the limitations you found acknowledged? One short paragraph.>

## Overall Assessment
<One paragraph synthesizing the strengths and weaknesses, explicitly calibrated to the score anchors. Reference S/W numbers, e.g., "Given S1–S2 but W1–W2, ...".>

- **Score**: <1–10>
- **Confidence**: <1–5> — <one sentence why this confidence>
```

## 二、标准模板（中文论文 → 中文 review）

```markdown
# 论文评审：<论文标题>

**投稿载体/方向**：<会议/期刊/学位论文预审等>  **评审范围**：<全文+附录，或：仅摘要与引言，稿件不完整>

## 论文总结
<3–5 句用自己的话复述：要解决什么问题、核心方法/思路是什么、主要结果与结论。不抄摘要、不评价，让作者与 AC 确认你读懂了。>

## 优点
<按重要性排序，通常 3–5 条。每条 = 结论句 + 论文证据（章节/表/图/公式/数字）+ 为什么对领域有价值。>

1. **<结论句>。** <证据与阐述。>
2. ...

## 缺点
<按严重性排序，major 在前。每条 = 问题 + 位置/证据 + 为什么影响结论 + 可操作修复或验证建议。推测必须标注。>

1. **<问题>。** <证据与影响。> <修改建议。>
2. ...

### 次要问题
<笔误、排版、图表可读性、术语不统一、非关键引用缺失——给出页码/位置，不影响分数。>

## 向作者提问
<只问答案会改变评审判断的问题，注明相关章节。>

1. <问题>（见第 4.2 节）
2. ...

## 局限性
<作者是否如实讨论局限？你发现的局限是否已被承认？一两段即可。>

## 总体评价
<一段话综合优缺点，与评分锚点对齐，引用 S/W 编号解释为什么给这个分数。>

- **评分（Score）**：<1–10>
- **置信度（Confidence）**：<1–5> —— <一句说明原因>
```

---

## 三、逐节写作规范与示例

### Summary / 论文总结

- **只陈述、不评价、不抄摘要**。控制在约 150 词 / 250 字以内；包含"问题—核心想法—主要结果"三要素。
- 好例子：`This paper studies test-time adaptation under label shift. The authors propose a reweighting scheme that estimates the target label distribution from unlabeled test batches and corrects the classifier's logits accordingly. On three image-classification benchmarks, the method improves average accuracy by 2–4 points over the strongest baseline, with the largest gains when the shift is severe.`
- 差例子（禁止）：`The paper is interesting and well-written. It proposes a novel method and achieves SOTA results.`（无信息、无法证明读懂）
- 若材料不完整：在 Summary 末尾或顶部"评审范围"注明"Based only on the abstract and introduction; experiments and appendix were not provided, so the assessment below is provisional."

### Strengths / 优点

- 每条 = **结论句（加粗）+ 证据（位置/数字/机制）+ 价值说明**。
- 优先写实质性优点：新问题/新视角、非显然的技术洞察、严谨的证明、公平且全面的实验、对领域有复用价值的数据/系统/开源。
- "well-written / well-organized / interesting topic" 只能作为辅助或 minor，不单独占一条 major strength，除非写作确实罕见地清晰到影响理解。
- 好例子：`**The theoretical analysis is rigorous and complete.** All proofs are self-contained in Appendix A, and Theorem 3.1 explicitly states its assumptions, which are verified empirically in Section 5.2. This level of rigor makes the main guarantee trustworthy and directly usable by follow-up work.`
- 差例子（禁止）：`The paper is interesting and well organized.`（无证据、无信息量）
- 数量通常 3–5 条；若论文亮点确实少，写 2 条也诚实，不要为凑数写空洞赞美。

### Weaknesses / 缺点

- 每条 = **问题 + 证据位置/原文 + 影响 + 修复/验证建议**。
- 按严重性排序；通常 2–4 条 major，堆 10 条琐碎问题冒充严格是低质量审稿。
- 事实与推测分开：可确认的写 `Section 4.1 reports only one seed ...`；不确定的写 `I suspect the baseline was not tuned with the same budget, but the text does not specify; the authors should report ...`
- 批评对事不对人：用 `The paper claims X, but the evidence in Table 2 only supports Y`，不用 `The authors failed to ...` / `The authors clearly did not ...`。
- 每条都给出路：补实验、加基线/方差、改措辞、补定义、讨论适用范围、公开细节；确实无法在 revision 修复的，说明为什么它影响录用。
- 好例子：`**The central claim of a 5% improvement is not supported by the evidence.** The abstract and Section 1 claim a general improvement over strong baselines, but Table 2 reports a single seed on two datasets, and the largest gain (0.4%) is within the typically observed seed variance. The baseline was also run with default hyperparameters (Section 4.1), while the proposed method was tuned per dataset, so the comparison is not budget-matched. At minimum, the authors should report mean ± std over ≥3 seeds with a significance test, tune all methods under the same budget, and soften claims that are not supported across datasets.`
- 差例子（禁止）：`The experiments are not convincing.` / `The novelty is limited.`（无位置、无证据、无出路）

### Minor Comments / 次要问题

- 逐条给页码/位置：`p. 3, Eq. (2): subscript t is used for both time step and temperature — please disambiguate.` / `Figure 3: error bars are not defined in the caption.`
- 不显著影响分数；不要与 major 混排，也不要通过列 20 条 typo 显得严格。
- 若 minor 数量过多，挑代表性的 5–8 条即可，其余可写"similar notation issues appear in Appendix B"。

### Questions to Authors / 向作者提问

- 好问题标准：**答案会实质改变评审判断**，或能澄清导致误读的关键歧义。
- 覆盖 rebuttal 关键点：`Could you clarify whether the test set of Benchmark B was used during model selection (Section 4.2)? If so, the main comparison may be compromised.` / `How was the baseline tuned? If the same search budget was not used, can you provide budget-matched results?`
- 不问可以直接从文中查到的事（说明没读仔细）；不问"你为什么不做另一篇论文"。
- 数量 2–5 条，按重要性排序。

### Limitations / 局限性

- 评估作者是否诚实讨论：方法假设、数据范围、计算成本、伦理/社会影响、失败案例。
- 区分"作者已承认"与"你发现但作者未提"；后者可在 Weaknesses 展开，在 Limitations 里概括。
- 若作者有专门的 Limitations 小节且覆盖充分，直接肯定，不要为了凑字重复。

### Overall Assessment / 总体评价

- 一段话，明确综合判断：**最强贡献是什么、最重缺陷是什么、为什么落在这个分数档**。
- 必须引用前面列出的编号，如 `Given the solid empirical results (S1, S2) but the limited baseline fairness (W1) and missing significance testing (W2), I rate this paper 6: marginally above the acceptance threshold, provided the authors address W1 and W2 in revision.`
- Score 与 Confidence 用统一格式（见模板），Confidence 附一句原因。
- 若自认为判断有不确定处，写明是哪一部分（如"未逐行核验附录 A 的证明，因此对理论部分的把握有限"）。

---

## 四、锚点写法（证据定位）

以下任一形式可接受，优先使用最精确且你能确认的：

- 章节/小节：`Section 3.2`、`§4.1`、`第 3.2 节`
- 图表/公式/算法：`Table 2`、`Figure 3`、`Eq. (5)`、`Algorithm 1`、`表 2`、`图 3`、`式 (5)`
- 附录/定理：`Appendix A, Theorem 3.1`、`附录 B 的引理 2`
- 页码/行号（仅当你能从页码稳定定位时）：`p. 5, line 12`、`第 5 页第 2 段`
- 原文短句：`"significantly outperforms all baselines" (Abstract)`

**禁止**：编造页码/行号/表号；锚点与内容不符；一条 weakness 只写"the experiments"或"the method"而无位置。

---

## 五、语气规范

1. 专业、直接、建设性；不讽刺、不居高临下、不奉承、不情绪化。
2. 每条批评给作者留可执行的出路（补实验、加基线、澄清写法、公开代码、收窄结论）。
3. 遇到疑似学术诚信问题（抄袭、一稿多投、数据造假迹象、引用操纵），**只陈述可观察的事实证据**（如具体相似的位置/文本/数据异常），不下道德定论、不指控个人，并建议由 AC/程序委员会进一步处理。
4. 不使用威胁或施压性措辞（"must be rejected unless..."用作论证可以，但避免最后通牒式语气）。
5. 对作者付出的努力保持基本尊重；对论文的缺陷保持毫不含糊。
6. 避免绝对化断语：`This cannot work` → `Under the stated assumptions, this is unlikely to hold because ...`；`obviously` / `clearly` / `trivially wrong` 等词慎用。

**常见措辞替换**：

| 避免 | 改为 |
|---|---|
| The authors failed to ... | The paper does not report ... / The evidence in Table 2 only shows ... |
| This is wrong. | Eq. (4) appears incorrect because ... |
| The idea is not novel at all. | The paper does not distinguish its contribution from [X], which also ... |
| Obviously / Clearly | 直接陈述依据与推理 |
| I didn't understand ... | The definition of X in §2.1 is ambiguous; does it mean ...? |
| The paper is bad / weak. | The core claim in §1 is not supported by ... |

---

## 六、作者自查场景的附加交付（用户为作者或明确要求时）

在标准 review 之后追加（不要替代标准 review 的诚实打分）：

### 1. Actionable Revision Checklist / 修改清单

| 优先级 | 位置 | 问题（对应 W#） | 建议动作 | 验收标准 |
|---|---|---|---|---|
| P0 | Abstract, §1 | 主张强于证据（W1） | 把"显著优于所有基线"改为"...在 X 上平均提升 Y"；补 ≥3 seeds 方差与显著性 | 摘要每个数字对应表中结果与方差 |
| P1 | §4.1 | 基线调参预算未说明（W2） | 补调参空间/预算与同预算结果 | 重跑或补充预算说明 |

按 P0（影响录用）/P1（重要）/P2（打磨）排序；每条对应一个 weakness 编号与可验收的完成标准。需要 Excel 时加载 `xlsx` 技能，用 `run_python` + `guncat_office` 生成 `revision-checklist.xlsx`（列：优先级/位置/问题/建议/状态）。

### 2. Rebuttal 预判（用户要求时）

| Weakness | 作者最可能的反驳 | 该反驳是否成立（基于当前稿件） | 若我是审稿人，什么证据能改变我的判断 |
|---|---|---|---|
| W1 | "更多种子结果见补充" | 补充尚未提供/未在稿件 | ≥3 seeds 均值±方差 + 显著性，主表同步 |
| W2 | "基线默认超参已很强" | 未给出同预算证据 | 同预算调参后的对比表 |

若用户需要进一步准备回复，可加载 `paper-rebuttal` 技能。

### 3. 模拟多审稿人对比（用户要求时）

模拟 2–3 位不同倾向审稿人（严格的方法派 / 宽容的应用派 / 领域交叉派），每位独立给出完整 review 与分数；最后附一段"分歧来源与 AC 可能如何裁决"。注意：这是模拟练习，不冒充实审意见用于欺骗会议/期刊。

### 4. 审稿意见质量复核（用户要求时）

若用户提交的是他人写的 review 让人复核：检查其每条判断是否有证据锚点、分数是否与弱点自洽、是否有事实错误或越界指控，输出"保留/修正/删除"建议；不替你伪造新的匿名审稿意见。

---

## 七、不同 venue 的适配

- **NeurIPS / ICLR / ICML**：本模板直接适用；评分 1–10、Confidence 1–5 为常见形式。部分年份会拆分 Soundness/Presentation/Contribution 子项或要求 ethics 回答——若用户给出官方 form，逐项填写并映射到本模板的对应证据。
- **ACL ARR**：通常使用 Official Review 表单（Paper Summary / Strengths / Weaknesses / Comments / Soundness / Excitement / Reproducibility / Overall Assessment 等）。按官方字段输出；Soundness 1–4、Excitement 1–3 等刻度必须按官方定义，不套用 1–10。
- **计算机视觉/系统顶会**：除评分外常要求 Confidence、Ethics/Reproducibility checklist 或"请列出可复现性检查"；按官方问题回答，仍保持证据锚定。
- **期刊审稿**：通常包括 Summary、General Comments、Specific Comments、Major/Minor、Recommendation（Accept/Minor/Major/Reject）与 Confidential Comments to Editor。使用本模板时保留 Negative/Positive 分量与可操作修改建议；Recommendation 映射 release 档位（Minor Revision ≈ 6–7 且有可修问题；Major Revision ≈ 5–6 且需实质补充；Reject ≈ ≤4）。
- **学位论文预审/开题**：重点在问题意识、工作量、创新性、规范性与可完成性；按用户提供的评议表字段输出，可保留本模板结构。
- **短论文/Workshop**：标准略降（成果可信、贡献清楚即可），但不降低证据要求；明确说明所用标准。

---

## 八、交付格式

- **默认**：Markdown 文本/文件。用 `write_file` 保存为 `review-<short-title>.md`（或用户指定路径）；正文即 review 本身，便于直接粘贴 OpenReview。文件名避免空格与中文特殊字符。
- **Word**：用户要求 .docx 时，先加载 `docx` 技能，按其说明用 `run_python`/`shell` + `guncat_office` 生成；版式：标题、Summary、Strengths、Weaknesses、Minor Comments、Questions、Limitations、Overall Assessment、Score/Confidence；内容以 Markdown 定稿为准，生成后回读核对。
- **Excel**：修改清单/模拟对比表可加载 `xlsx` 技能用 `guncat_office` 生成。
- 交付前运行 `select_artifacts(paths)` 并以 `read_file` 回读关键段落确认无截断、乱码、Markdown 渲染错误。
- 最终回复给用户：文件路径 + 一句话核心判断（分数/置信度/最重要 2–3 个问题），不要把整篇 review 再贴一遍除非用户只要聊天输出。

---

## 九、快速成品示例（英文，节选；用于校准语气与密度）

> ## Summary
> This paper studies few-shot anomaly detection in industrial inspection. The authors introduce a component-aware prompt module that conditions a frozen vision encoder on normal reference images, and a calibration loss that aligns prompt embeddings with the normal distribution. On MVTec-AD and VisA, the method improves image-level AUROC by 0.8–1.6 points over the strongest prompt-based baseline in the 1-shot setting.
>
> ## Strengths
> 1. **The component-aware prompting idea is simple and effective in the low-shot regime.** Section 3.2 and Table 2 show consistent gains over PromptAD-style baselines on both datasets, including +1.6 AUROC on MVTec-AD at 1-shot, which is meaningful for inspection settings where defect images are scarce.
> 2. **The ablation in Table 4 isolates the contribution of each design.** Removing component-aware grouping or the calibration loss degrades AUROC by 0.9 and 1.3 points respectively under the same backbone and budget, which supports the design choices more convincingly than the main table alone.
>
> ## Weaknesses
> 1. **The variance across seeds is not reported, and the smallest gains are near the noise level.** Table 2 reports a single run; the 0.8-point improvement on VisA (Section 4.2) may not exceed seed variance. The authors should report mean ± std over at least three seeds and a paired significance test.
> 2. **The baseline tuning budget is unclear.** Section 4.1 says the proposed method uses a dataset-specific prompt length and learning rate, but does not state the search budget for PromptAD; without budget-matched comparison, the gains may reflect tuning effort. Please report the search spaces and results under equal budgets.
>
> ## Questions to Authors
> 1. Were the test sets of MVTec-AD and VisA ever used to select prompt length or the calibration temperature (Section 4.1–4.2)?
> 2. Do the gains persist in the 4-shot and 8-shot settings, and when using a different frozen backbone?
>
> ## Overall Assessment
> The component-aware prompt design is a useful, practical contribution (S1, S2). However, the main comparison currently lacks variance and budget-matched baselines (W1, W2), which weakens the strength of the empirical claim. I rate the paper 5: a promising approach that needs stronger evidence before it can be accepted.
>
> - **Score**: 5
> - **Confidence**: 4 — familiar with few-shot anomaly detection and the baselines, but I did not verify the reported numbers from released code.

> 注：以上为虚构的写作示范，不包含真实论文数据；实际评审必须基于用户提供的稿件取证，禁止照抄示例中的数字或结论。

---

## 十、交付前终检（对照 `review_check.py`）

- [ ] 必需 section 全部存在且非空：Summary / Strengths / Weaknesses / Questions / Overall Assessment（含 Score、Confidence）；有 Minor Comments 与 Limitations 更完整。
- [ ] 每条 Strengths/Weaknesses 至少一个锚点（Section/Table/Figure/Eq./Appendix/Page/定理/表/图/式/节/页 等）；脚本无 error。
- [ ] Score 在 1–10、Confidence 在 1–5；major weakness 多却给高分时脚本会提示，已回看并校准。
- [ ] 没有 `TODO`、`<...>` 占位符残留；没有编造数字/引用/页码。
- [ ] 语言与论文/用户一致；语气专业建设性；没有诚信指控越界。
- [ ] 交付文件可打开、无截断；文件名清晰；已调用 `select_artifacts`。
- [ ] 最终回复只给结论摘要与文件路径，不泄漏不必要的稿件全文。

# Response Letter 模板（会议 Rebuttal / 期刊 Revision / 中文回复）

供 `paper-rebuttal` 阶段 5 撰写、阶段 6 交付时使用。复制结构后按实际发现填充；占位符用 `<...>` 标出，**定稿不得残留 `<...>`、TODO、TBD**。回复语言与审稿意见一致（以下英文为主，中文模板见第四节）。

---

## 一、会议 Rebuttal 模板（英文；不改论文或 short rebuttal 场景）

适用于 ICLR/NeurIPS/ICML 等允许在讨论期回复、通常不改稿的场景。**删除所有 "Change made" 行与 Summary 表**；有新结果时可写 "New results" 并在补充材料真实提供。

```markdown
# Response to Reviewers — <Paper Title> (<Submission ID>)

We thank all reviewers for their constructive feedback. We especially thank the reviewers for raising <meta-review core concern / repeated concern>. In this response, we address each concern point by point. New experimental results are summarized below and provided in the supplementary material (Section <X>).

**Summary of new results**
- <新增结果 1：问题 → 结果/数字 → 支持什么；如 "5-seed variance: +1.4 ± 0.3 AUROC on MVTec-AD, paired t-test p < 0.01 (Table R1).">
- <新增结果 2>

---

## Reviewer 1 (Score: <5>, Confidence: <4>)

We thank the reviewer for the positive assessment of <优点> and for raising <核心关切>.

### [R1.1] <Topic — e.g., "Seed variance and significance">

> <Reviewer comment, verbatim or precisely summarized; use [...] for omissions.>

**Response**: <Answer first. Agree / partially agree / clarify. Give the new result or explanation with numbers and locations.>

<If new experiment: "We ran all methods with five seeds. Table R1 reports mean ± std; the improvement is +1.4 ± 0.3 on MVTec-AD (paired t-test p < 0.01) and +0.9 ± 0.4 on VisA.">

### [R1.2] <Topic>

> <Reviewer comment>

**Response**: <...>

### [R1.3] <Minor topic>

> <Reviewer comment>

**Response**: <One or two sentences + location, e.g., "We thank the reviewer for catching this; Section 3.2, Page 4 now defines λ and its range.">

---

## Reviewer 2 (Score: <6>, Confidence: <3>)

<One sentence acknowledging the overall assessment.>

### [R2.1] <Topic>

> <Reviewer comment>

**Response**: <...>

---

## Reviewer 3

<...>

---

We thank all reviewers again for their time and helpful comments. We are happy to provide any further clarifications or additional results during the discussion period.

Sincerely,
The Authors
```

**写作要点**：

- 开头 1–3 句总述：感谢 + 回应 meta-review/整体关切 + 列出 3–5 条最强的新结果/澄清；不要写成道歉信或求情信。
- 每条回复保留编号与主题词，审稿人可按编号核对；意见很多时按 Major 优先排序，但不要丢条目。
- 新数字必须真实，且说明数据来源/表号（如 "Table R1 in the supplementary material"）；若补充材料不能提交，就不要宣称有补充表。
- 结尾一句即可，不必重复感谢多次。

---

## 二、期刊 Response Letter 模板（英文；major/minor revision，有修改稿）

适用于期刊 revision / response to reviewers，通常需要同时提交修订稿（highlighted/clean）、point-by-point 回复、cover letter。

```markdown
# Response to Reviewers

**Manuscript**: <Title> (<Manuscript ID: <ID>>)
**Journal**: <Journal Name>
**Authors**: <Authors>

Dear Editor and Reviewers,

We thank the editor and all reviewers for their time and constructive comments on our manuscript. We have carefully revised the manuscript in response to all comments. Below we provide a point-by-point response; reviewer comments are shown in block quotes, and our responses and changes follow. All changes in the revised manuscript are highlighted in <blue / tracked changes>. A clean version and a marked version are included in the submission.

**Summary of major revisions**
1. <主要修改 1：补 5-seed 方差与显著性检验（§4.2, Table 2）>
2. <主要修改 2：新增 VisA 结果与讨论（§4.3, Table 5）>
3. <主要修改 3：补充与 PromptAD 的差异讨论（§2）与 Limitations（§6）>

---

## Reviewer 1

We thank Reviewer 1 for the careful reading and helpful suggestions, which have improved the manuscript.

### [R1.1] <Topic>

> <Reviewer comment, verbatim or precisely summarized.>

**Response**: <Conclusion first; explain the change or the evidence.>

**Changes in the revised manuscript**: <e.g., "We added five-seed mean ± std and paired significance tests to Table 2 (§4.2, Page 6). The Abstract and §1 now report results as '1.4 points on MVTec-AD and 0.9 points on VisA (five seeds)'.">

### [R1.2] <Topic>

> <Reviewer comment>

**Response**: <...>

**Changes in the revised manuscript**: <...>

---

## Reviewer 2

<...>

---

## Summary of Changes

| Comment | Location in Revised Manuscript | Change Made |
|---|---|---|
| R1.1 | §4.2, Table 2, Page 6 | Added five-seed mean ± std and paired t-test significance |
| R1.2 | §2, Page 3 | Added direct comparison and discussion of PromptAD |
| R1.3 | Figure 3, Page 7 | Enlarged figure and defined error bars |
| R2.1 | §4.1, Page 5 | Added hyperparameter search space and budget-matched results |
| R2.2 | §4.3, Table 5, Page 8 | Added VisA results and discussed the smaller gain |
| R2.3 | §3.2, Page 4 | Defined λ after Eq. (2) |

We hope the revised manuscript and our responses address all concerns. We would be happy to make further revisions if needed.

Sincerely,
<Authors on behalf of all authors>
```

**写作要点**：

- 期刊意见可能包含编辑（Editor）的独立意见：单独一节 `## Response to the Editor` 回应，不要混入 Reviewer 1。
- 高亮/修订模式需在实际稿件中真实体现（如 venue 要求）；回复里说明颜色/方式与位置。
- 每处修改对应一个 Change made，且与 Summary of Changes、修改日志三者一致。
- 新增引用需真实可查并核实文献信息（可用联网搜索 / `web_fetch` 核对）；回复中给完整引用。
- cover letter（可选，1 页）：致编辑 → 稿件标题/编号 → 主要修改摘要（3–5 条）→ 声明所有意见已逐条回应、无利益冲突/伦理合规 → 署名。

---

## 三、中文回复模板（中文期刊 / 学位论文外审）

```markdown
# 审稿意见回复

**论文题目**：<论文标题>
**投稿刊物/编号**：<期刊/会议/学位论文外审编号>
**作者**：<作者>

尊敬的编辑与各位审稿专家：

感谢各位专家对本文的认真审阅与宝贵意见。我们已逐条研读并在修订稿中作出相应修改，主要修改包括：
1. <主要修改 1，对应 meta-review 或重复关切，如"补充 5 次随机种子的均值±方差与配对显著性检验（第 4.2 节，表 2）">；
2. <主要修改 2，如"新增 VisA 数据集结果与讨论（第 4.3 节，表 5）">；
3. <主要修改 3，如"在第 2 节补充与 PromptAD 的差异讨论，在第 6 节补充研究局限">。

以下按审稿专家逐条回复，审稿意见以引用块给出，修改处标明修订稿位置。修订稿中修改内容以<蓝色/修订模式>标出。

---

## 审稿专家 1

感谢审稿专家的细致审阅与建设性意见。

### [R1.1] <意见主题词>

> <审稿意见原文或忠实概括>

**回复**：<结论先行：认同/部分认同/澄清。给出解释、数据与修订稿位置。>

**修改说明**：<仅 B/C 类：修订稿位置 + 修改内容 + 新数字；与修改日志一致。>

### [R1.2] <意见主题词>

> <审稿意见>

**回复**：<...>

---

## 审稿专家 2

<...>

---

## 修改汇总

| 意见编号 | 修订稿位置 | 修改内容 |
|---|---|---|
| R1.1 | 第 4.2 节，表 2，第 6 页 | 补充 5 次随机种子均值±方差与配对检验 |
| R1.2 | 第 2 节，第 3 页 | 补充与 PromptAD 的差异讨论 |
| R1.3 | 图 3，第 7 页 | 放大图幅并说明误差棒含义 |
| R2.1 | 第 4.1 节，第 5 页 | 补充超参搜索空间与同预算基线结果 |
| R2.2 | 第 4.3 节，表 5，第 8 页 | 新增 VisA 结果并讨论提升较小 |
| R2.3 | 第 3.2 节，第 4 页 | 在式 (2) 后补充 λ 定义与取值范围 |

再次感谢各位专家的宝贵意见。我们希望上述回复与修改能够回应各项关切，并愿意根据编辑与专家的进一步意见继续完善。

此致
敬礼！

<作者>
```

**中文场景注意**：

- 标题、章节名、编号保持全文统一（"审稿专家 1" vs "审稿人 1" 择一）。
- 行文谦逊但不过度自贬；避免"显然""众所周知""您说错了"；对不合理要求用"受限于……，本文暂聚焦于……，已在第 X 节研究局限中说明"。
- 中文回复也可用英文模板的结构（Response/Change made）以便多人协作，但语言保持中文。

---

## 四、修改日志模板（change-log.md，交付物之一）

与回复中的 Summary of Changes 同源；`rebuttal_tracker.py check --log` 通过识别意见编号（如 `R1.1`）核对覆盖。

```markdown
# Change Log — <Paper Title>（Revision <date/version>）

| 意见编号 | 处置 | 修订稿位置 | 修改类型 | 修改内容摘要（改前 → 改后） | 状态 |
|---|---|---|---|---|---|
| R1.1 | C | §4.2, Table 2, Page 6 | 新增实验/统计 | 单种子结果 → 5 seeds 均值±方差 + 配对 t 检验（p < 0.01）；摘要同步改为"1.4 points on MVTec-AD, 0.9 on VisA" | 已完成 |
| R1.2 | B | §2, Page 3 | 补充讨论 | 增加与 PromptAD 的机制差异与同预算对比（Table 3） | 已完成 |
| R1.3 | B | Figure 3, Page 7 | 图表修订 | 放大字号；图注说明误差棒为 5 seeds 95% CI | 已完成 |
| R2.1 | A | §4.1, Page 5（已有） | 无修改 | 回复引用搜索空间与预算说明；追加预算匹配结果表 | 无需改稿 |
| R2.2 | C | §4.3, Table 5, Page 8 | 新增实验 | 新增 VisA 结果；Limitations 说明提升较小 | 已完成 |
| R2.3 | B | §3.2, Page 4 | 补定义 | 在式 (2) 后定义 λ 及取值范围 | 已完成 |

说明：<列出 C 类未完成项、由用户确认的取舍、或仅计划在 future work 中完成的内容；不要把未完成写成已完成。>
```

**维护规则**：

- 每完成一处修改就追加/更新一行；位置写到可核对粒度（节/表/图/页）；数字与新稿一致。
- A/D 类无修改的不写日志（否则脚本会提示 `change_log_for_answered` 警告；若后来补了修改，应把处置升级为 B/C 并写日志）。
- C 类未完成项可在日志末尾"说明"或单独状态列标 `待确认/部分完成`，不要标 `已完成`。

---

## 五、意见清单（comment-checklist.md）与 `comments.json` 模板

`rebuttal_tracker.py extract --checklist` 会生成 Markdown 清单；如需手工整理，使用如下列：

```markdown
# 审稿意见清单

| ID | 审稿人 | 意见摘要（原文忠实概括） | 类型 | 严重度 | 判定 | 修改位置/备注 | 状态 |
|---|---|---|---|---|---|---|---|
| R1.1 | R1 | 主表仅单种子，未报方差 | 实验不足 | Major | C | §4.2 Table 2 / 日志 #1 | 已完成 |
| R1.2 | R1 | 与 PromptAD 差异不清 | 新颖性质疑 | Major | B | §2 第 3 段 / 日志 #2 | 已完成 |
```

与 `comments.json` 的对应关系：

- `comments[].id` 必须与回复中的 `[R1.1]` 编号、日志中的编号完全一致；脚本据此核对覆盖与日志。
- `disposition` 填 A/B/C/D；`severity` 填 Major/Minor/Question；`type` 用 taxonomy 的类型名；`notes` 可写修改位置/日志编号/待用户确认项。
- 脚本拆条后如发现漏条/错条，直接编辑 `comments.json` 增删改（保持 id 唯一），`skeleton` 与 `check` 会按新文件工作。

---

## 六、使用说明与常见错误

| 错误 | 修正 |
|---|---|
| 直接提交 `skeleton` 输出 | 骨架含 `<...>` 占位符，check 会报错；必须逐条写成真实回复与真实修改 |
| 回复里写 "Change made" 但没改论文/没写日志 | 先真实修改源文件并更新日志；check 会校验日志覆盖与回复标记 |
| 会议 rebuttal 也带 Change made / Summary 表 | 若不允许改稿，删除这些行与表；有新结果写 "new results in supplementary" 并真实提供 |
| 日志中保留 A/D 条目 | 删除或将该条升为 B/C（若确实顺手改了论文，处置应为 B） |
| 字数超限硬删证据 | 优先压缩重复客套、A 类解释、Minor 回复；保留每条意见的明确回应与关键证据 |
| 意见编号在回复/日志/清单中不一致 | 统一为 `R<审稿人>.<序号>`；改后跑 `check` |
| 用 `<Paper Title>` 等占位符未替换 | 提交前全文搜索 `<`、`TODO`、`TBD`；check 会报错 |
| 修改后的摘要/结论仍保留旧数字 | 通读受影响章节，全文同步新结果与新措辞 |

**最终交付清单**：`rebuttal.md` / `response-letter.md`（按 venue 命名，无占位符）、修订后的论文源文件（如已修改）、`change-log.md`、可选 `comment-checklist.md` 与 cover letter；`select_artifacts([...])` 后回读确认。

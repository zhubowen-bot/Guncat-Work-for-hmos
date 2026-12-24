# 多篇对比（comparison）

**何时做**：2–10 篇论文（`meta.mode="compare"`）。先各自完成 skim（必要时 deep），再按用户关注维度对齐。**禁止把多篇原文拼在一起喂给自己“总结”**——会超上下文、交叉污染页码与结论。

## 1. 对齐维度（dimensions）

用户给了关注点就映射成英文 key；没给就用默认 `method / data / results / limitations`（报告开头一句话说明）。常用维度：

| key | 抽取什么 | 去哪找 | 注意 |
|---|---|---|---|
| `research_question` | 要解决的问题与缺口 | Intro/Abstract | 同一领域不同表述要归一，但不要抹平差异 |
| `method` | 核心机制/流程/架构 | Method | 1–3 句，保留术语；细节可放 `architecture` |
| `architecture` | 模型/系统结构（若与 method 分开） | Method/Figure | 图里的结构若文本层没有，不要凭图猜 |
| `training` | 训练目标/优化/微调方式/RLHF 等 | Method/Experiments | 区分预训练/微调/对齐 |
| `data` / `dataset` | 数据来源、规模、构造、筛选 | Dataset/Experiments | 训练数据与评测数据分开写；数字要准确 |
| `evaluation` | 评测集/指标/协议 | Experiments | 指标全称与方向（越高越好？） |
| `results` | 关键定量结果与基线对比 | Results/Tables | 每条尽量 1 句+数字；设不同不可直接横比 |
| `baselines` | 对照方法/是否同预算 | Experiments | 公平性提醒 |
| `contributions` | 主要贡献/新意 | Intro | 可有你的判断（标明） |
| `limitations` | 作者承认的局限 + 关键风险 | Limitations/Discussion | 区分原文与推断 |
| `reproducibility` | 代码/数据/超参/算力披露 | 全文/附录 | “未报告”也是结论 |
| `cost` | 算力/数据/标注成本、效率 | Experiments/Limitations | 没报告写“未报告”，不估算成事实 |

维度数量建议 3–6 个；用户明确“我关心方法和数据，效果顺带”时以用户为准，可加 1 个你认为关键的维度，并说明。

## 2. 表格：严格 dimension-major

```json
"comparison": {
  "papers_labels": ["self-instruct", "lima"],
  "dimensions": ["method", "data", "results"],
  "table": [
    {
      "dimension": "method",
      "rows": {
        "self-instruct": {"content": "从 175 seed tasks 用 GPT-3 生成 52K instructions。", "provenance": {"page": 2, "section": "3 Method"}},
        "lima": {"content": "We curate 1,000 examples and fine-tune LLaMA 65B.", "provenance": {"page": 2, "section": "3 Method"}}
      }
    },
    {
      "dimension": "results",
      "rows": {
        "self-instruct": {"content": "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.", "provenance": {"page": 3, "section": "4 Experiments"}},
        "lima": {"content": "LIMA achieves 43% win rate against the baseline.", "provenance": {"page": 3, "section": "4 Results"}}
      }
    }
  ]
}
```

规则：
1. 外层数组每个元素是一个维度；`rows` 的 key 是论文 label（与 `papers[].label` 一致）。**禁止 paper-major**（每篇一行把所有维度塞进去）。
2. 每个非 `—` 的单元格必须有自己的 `provenance`（`page` + `section`）；该内容必须出现在所标页（strong 校验）。
3. 英文原句/关键短语 + 数字优先；中文概要用锚点。英文意译且无锚点会 `anchors_only` → flagged；数字缺失/错页 → removed 置 `—`。
4. 原文未报告/不适用 → `content: "—"` + `provenance: {}`，可在 `differences_narrative` 或对话里说明“未报告”，**不要猜**。
5. 不同论文设置不同（数据集/模型规模/指标）时：在单元格里保留设定（如“在 X 上”“3 个模型规模”），差异叙述里明确指出“不可直接横比”，不要拼成排行榜。
6. 若用户只要对比表、没有明确问题：仍建议写 `differences_narrative`（≥2 主题）与 `tldr`；不需要 `cross_paper_answer`。

## 3. differences_narrative（≥2 个主题）

```json
"differences_narrative": [
  {"theme": "数据来源与规模", "summary": "Self-Instruct 自举生成 52K 指令；LIMA 只精选 1,000 条人工样例。", "cite": {"self-instruct": [2], "lima": [2]}},
  {"theme": "监督信号", "summary": "LIMA 不使用强化学习；Self-Instruct 的重点在数据构造流程。", "cite": {"self-instruct": [1], "lima": [2]}}
]
```

- 好主题：围绕**分歧/取舍/演进**（规模 vs 质量、训练信号、评测设定、适用边界），不是逐篇复述摘要。
- 每条 `summary` 1–3 句，含至少一个具体对比点（数字/机制/设定）；`cite` 标注支撑页（label → 页码数组）。
- 2–4 个主题为宜；避免“两篇都很重要”的空话；也避免把“不同”说成“谁更好”而无证据。
- 若只有 2 篇且几乎相同，也可以写“共同点 + 一个关键差异”并说明。

## 4. synthesis_block（可选但推荐：画龙点睛）

当对比论文有方法/问题上的承继或对立时，加：

```json
"synthesis_block": {
  "research_lineage": "指令微调数据从大规模自举生成走向小规模高质量精选。",
  "method_evolution": [
    {"label": "S1", "year": 2022, "stage": "自举指令数据", "key_move": "175 seed tasks -> GPT-3 生成 -> 过滤 -> 52K", "rationale": "缓解人工标注指令数据成本高的问题。"}
  ],
  "key_disagreements": [
    {"topic": "数据规模 vs 数据质量", "positions": {"self-instruct": "规模优先，自举 52K", "lima": "质量优先，只选 1,000"}, "evidence_pages": {"self-instruct": 2, "lima": 2}}
  ],
  "consensus": ["指令数据的质量与多样性都会影响对齐效果。"],
  "open_questions": ["大规模自举数据与少量精选数据的最优组合是什么？"]
}
```

- `research_lineage`：2–3 句讲清“问题→方法→新问题”的脉络，只基于所读论文；
- `method_evolution`：每阶段 `{label, year, stage, key_move, rationale}`；年份必须来自论文/可靠信息，不确定就省略 `year` 或写“年份待考”，不编；
- `key_disagreements`：`{topic, positions: {label: 立场}, evidence_pages: {label: 页}}`；
- `consensus` 与 `open_questions` 各 1–3 条，立足所读论文，不外推成领域定论。

## 5. cross_paper_answer（带 specific_question 时）

```json
"cross_paper_answer": {
  "question": "两篇论文各自的核心结果是什么？",
  "answer": "Self-Instruct 用自举指令数据提升指令跟随；LIMA 用 1,000 条精选样例取得 43% 的胜率。",
  "per_paper_evidence": {
    "self-instruct": [{"excerpt": "On SuperNI, our method achieves 46.8 ROUGE-L, outperforming the baseline by 3.2 points.", "page": 3, "section": "4 Experiments"}],
    "lima": [{"excerpt": "LIMA achieves 43% win rate against the baseline.", "page": 3, "section": "4 Results"}]
  }
}
```

- `answer` 是对问题的综合回答，需分别落到每篇证据，不做平均化；不能把 A 篇的结论说成 B 篇的。
- `per_paper_evidence[label][]` 每条 `excerpt` 逐字英文原文 + `page` + `section`（strong 校验；编造/错页会从证据列表移除）；无证据的 label 可不列，但 `answer` 要说明“某篇未报告”。
- 问题若只与部分论文相关，明确 scope。

## 6. key_takeaways_for_user_direction（有研究方向时）

2–4 条可执行启示，综合多篇（不是逐篇复述 connection_points）；例如“若算力有限，优先复现少量精选用例的路线，并用 X 的评测对齐；若关注数据构造，自举+过滤的 Y 步骤更可迁移”。不写“都值得学习”。

## 7. 对比模式自检

1. 是否每篇都先独立 skim、有自己的页码与摘要卡？表格单元格是否都带独立 provenance？
2. 行是维度、列是论文？label 是否与 `papers[].label` 完全一致？`--papers` 顺序是否与 `papers[]` 一致？
3. 所有数字/英文引句是否来自对应论文所标页？有没有把两篇数字混写？
4. 不同设定是否避免直接横比？缺失项是否写 `—` 而不是猜？
5. 差异叙述是否 ≥2 个有信息量的主题、每个有 cite？综合回答是否逐字带页？
6. 跑 `verify_provenance.py --in-place`：移除的对比单元格是否已回原文补齐或接受 `—`？flagged 的英文意译/仅有锚点单元格是否在对话里说明？
7. 多篇报告是否生成 `tldr`、且 `meta.mode="compare"` / `depth_used` 含 `compare`？

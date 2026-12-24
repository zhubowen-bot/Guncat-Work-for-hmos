# 输出模板与填充示例（output-template）

交付物是**一个独立 Markdown 文件** `research-lineage-<slug>.md`（UTF-8），直接可在 GitHub / GitLab / VS Code / Typora / Obsidian / mermaid.live 渲染。语言跟随用户（默认中文；专名保留原文）。

## 1. 模板骨架

文件必须具有以下章节（标题可按用户语言微调，但语义齐全；校验器会检查推荐章节是否出现）：

1. `# {主题}谱系演进图（{起始年}–{截止年}）`
2. `> 一句话概览：{主线是什么；核心矛盾如何从早期难题演变为当前关注点}`（1–2 句，含年份口径说明如“按首次公开/发布年”）
3. `## 演进总图`：一个 `flowchart` Mermaid 图（节点 8–20 个；每条边“问题→解决”带标签；classDef 定义全）
   - 可选：`### 分支子图` 若干 flowchart（总览图+分支时用；节点 ID 全图唯一）
4. `## 关键节点明细`：5 列 Markdown 表：

   | 节点 | 年份 | 核心贡献 | 解决了什么问题 | 来源 |
   |---|---|---|---|---|
   | {工作名（与图 label 去括号年份后一致）} | {4 位年份或“年份待考”} | {一句话贡献 ≤40 字} | {具体回应/解决的前人难题 ≤40 字} | [{来源标题}]({一手 URL}) 或“年份待考” |

5. `## 演进阶段叙事`：按年代/阶段分 `### 第 N 阶段：{年代} · {阶段主题}`，每节 2–5 句：本阶段什么问题 → 谁做了什么 → 留下什么瓶颈（自然引出下一阶段）。
6. `## 时间线速览（可选）`：`timeline` 简版（`年份 : 事件`，升序；不替代主图）。
7. `## 参考资料`：`- [{来源标题}]({URL}) — {核实了什么：年份 / 继承关系 / 命名}`，只列真正用于核实的来源；不堆无关文献。

**图与表同源**：图中每个节点（label 去掉末尾年份/范围后）对应明细表同一行，反之亦然；年份一致；**不要图有表无、表有图无**。叙事中的节点名、年份、关系与图表一致。

## 2. 填充示例（主题：指令数据与对齐方法；2019–2023）

> 示例用于演示结构与措辞；其中节点/年份/来源按公开论文与官方信息整理，实际交付仍应对你写的每个节点用 Step 2 联网核实。示例中 8 个节点、7 条边、4 个 classDef，可直接保存为 `research-lineage-instruction-alignment.md` 并用校验器检查。

# 指令数据与对齐方法谱系演进图（2019–2023）

> 一句话概览：从“如何统一多任务/激发能力”到“如何低成本构造高质量指令与偏好数据”，主线矛盾由**能力获取**转向**对齐的数据效率与训练稳定性**。年份口径：按论文首次公开/发布年（arXiv v1 或正式发表年）。

## 演进总图

```mermaid
flowchart LR
  subgraph E1["2019–2021 · 预训练与指令微调起点"]
    direction TB
    T5["T5 (2019)"]:::pioneer
    GPT3["GPT-3 (2020)"]:::milestone
    FLAN["FLAN (2021)"]:::improve
  end
  subgraph E2["2022 · 指令数据与对齐分化"]
    direction TB
    CoT["Chain-of-Thought (CoT) (2022)"]:::branch
    InstructGPT["InstructGPT (2022)"]:::improve
    SelfInstruct["Self-Instruct (2022)"]:::milestone
  end
  subgraph E3["2023 · 数据效率与偏好优化"]
    direction TB
    LIMA["LIMA (2023)"]:::improve
    DPO["DPO (2023)"]:::improve
  end
  T5 -->|"多任务微调依赖人工设计任务格式与标注，难以零样本泛化"| FLAN
  GPT3 -->|"少样本提示有效，但复杂推理仍易出错"| CoT
  GPT3 -->|"输出不遵循用户意图，需要与人类偏好对齐"| InstructGPT
  FLAN -->|"指令微调依赖人工编写指令模板，成本高且难扩展"| SelfInstruct
  InstructGPT -->|"RLHF 需训练奖励模型与 PPO，流程复杂不稳定"| DPO
  SelfInstruct -->|"自举数据量大但质量参差，人工精选仍不可少"| LIMA
  LIMA -.->|"少而精的数据路线提示偏好优化也需重视数据质量"| DPO
  classDef pioneer fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
  classDef improve fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef branch fill:#ffedd5,stroke:#ea580c,color:#7c2d12
  classDef milestone fill:#fef9c3,stroke:#ca8a04,stroke-width:3px,color:#713f12
```

## 关键节点明细

| 节点 | 年份 | 核心贡献 | 解决了什么问题 | 来源 |
|---|---|---|---|---|
| T5 | 2019 | 统一文本到文本框架，把多任务改写为序列生成 | 多任务微调依赖各自任务头与人工格式 | [Exploring the Limits of Transfer Learning with a Unified Text-to-Text Transformer](https://arxiv.org/abs/1910.10683) |
| GPT-3 | 2020 | 175B 规模验证少样本/上下文学习 | 小模型在零样本/少样本任务上能力弱 | [Language Models are Few-Shot Learners](https://arxiv.org/abs/2005.14165) |
| FLAN | 2021 | 用自然语言指令微调多任务模型 | 模型零样本泛化弱，任务格式不统一 | [Finetuned Language Models Are Zero-Shot Learners](https://arxiv.org/abs/2109.01652) |
| Chain-of-Thought (CoT) | 2022 | 用推理链示例激发多步推理 | 直接提示下复杂推理正确率低 | [Chain-of-Thought Prompting Elicits Reasoning in Large Language Models](https://arxiv.org/abs/2201.11903) |
| InstructGPT | 2022 | 用人类反馈的 RLHF 做指令对齐 | GPT-3 输出不遵循用户意图、可能不真实/有害 | [Training language models to follow instructions with human feedback](https://arxiv.org/abs/2203.02155) |
| Self-Instruct | 2022 | 用少量种子任务让模型自举生成并过滤指令数据 | 指令微调依赖人工编写指令数据，成本高、难扩展 | [Self-Instruct: Aligning Language Models with Self-Generated Instructions](https://arxiv.org/abs/2212.10560) |
| LIMA | 2023 | 用 1,000 条精选样例微调验证数据效率路线 | 自举/大规模数据的质量与成本权衡，对齐是否必须依赖海量数据 | [LIMA: Less Is More for Alignment](https://arxiv.org/abs/2305.11206) |
| DPO | 2023 | 直接用偏好数据优化策略，无需显式奖励模型与 RL | RLHF 需奖励模型与 PPO，流程复杂、训练不稳定 | [Direct Preference Optimization: Your Language Model is Secretly a Reward Model](https://arxiv.org/abs/2305.18290) |

## 演进阶段叙事

### 第一阶段：2019–2021 · 从统一多任务格式到指令微调
T5 用统一文本到文本格式验证大规模多任务微调的迁移能力，但任务格式仍由人工设计；GPT-3 证明规模与上下文学习可让模型无需微调完成多任务，却对提示措辞敏感、输出不受用户意图约束。FLAN 把任务改写成自然语言指令做微调，显著改善零样本泛化，同时暴露了瓶颈：**高质量指令数据依赖人工构造，难以规模化**。

### 第二阶段：2022 · 两条路线分化——对齐与数据自举
一边，InstructGPT 用人类偏好反馈训练模型遵循指令，验证对齐可以显著改变输出行为，但 RLHF 需要训练奖励模型并跑 PPO，流程复杂且不稳定；另一边，Self-Instruct 让模型从少量种子任务自举生成指令数据并过滤，用数据构造流程回应“人工指令数据成本高”的问题。同期，CoT 作为提示侧的分支表明：复杂推理可被示例激发，但人工构造推理链示例的成本与覆盖仍有限。两条主线在此埋下“数据规模/质量 vs 训练流程复杂度”的下一阶段矛盾。

### 第三阶段：2023 · 数据效率与偏好优化
LIMA 用 1,000 条精选样例微调，提出“对齐可能更依赖少量高质量数据”的反直觉证据，直接回应 Self-Instruct 路线的规模与质量权衡；DPO 把偏好优化改写为一次分类式训练，回应 RLHF 的奖励模型与 PPO 复杂度问题。LIMA 的“少而精”路线也以旁支启发的形式提示 DPO 之后的工作：偏好数据的质量与覆盖同样不可忽视。

## 时间线速览（可选）

```mermaid
timeline
  title 指令数据与对齐方法演进（示例节选）
  2019 : T5 统一文本到文本框架
  2020 : GPT-3 展示少样本能力
  2021 : FLAN 提出指令微调
  2022 : InstructGPT 与 Self-Instruct 分化出对齐与数据两条路线
  2023 : LIMA 验证少量精选数据；DPO 简化偏好优化
```

## 参考资料

- [Exploring the Limits of Transfer Learning with a Unified Text-to-Text Transformer (T5)](https://arxiv.org/abs/1910.10683) — 核实 T5 年份（2019）与“统一文本到文本 + 多任务迁移”的贡献/问题。
- [Language Models are Few-Shot Learners (GPT-3)](https://arxiv.org/abs/2005.14165) — 核实 GPT-3 年份（2020）、175B 参数与少样本能力描述。
- [Finetuned Language Models Are Zero-Shot Learners (FLAN)](https://arxiv.org/abs/2109.01652) — 核实 FLAN 年份（2021）、指令微调设定与零样本泛化动机。
- [Chain-of-Thought Prompting Elicits Reasoning in Large Language Models](https://arxiv.org/abs/2201.11903) — 核实 CoT 年份（2022）与“推理链示例激发多步推理”的主张。
- [Training language models to follow instructions with human feedback (InstructGPT)](https://arxiv.org/abs/2203.02155) — 核实 InstructGPT 年份（2022）、RLHF 流程与对齐目标。
- [Self-Instruct: Aligning Language Models with Self-Generated Instructions](https://arxiv.org/abs/2212.10560) — 核实 Self-Instruct 年份（2022）与自举生成/过滤指令数据的动机。
- [LIMA: Less Is More for Alignment](https://arxiv.org/abs/2305.11206) — 核实 LIMA 年份（2023）、1,000 条精选样例与“少而精”主张。
- [Direct Preference Optimization: Your Language Model is Secretly a Reward Model](https://arxiv.org/abs/2305.18290) — 核实 DPO 年份（2023）、无显式奖励模型/RL 的偏好优化目标。

---

## 3. 写作要求（逐条检查）

1. **图与表同源**：图节点数 = 表行数；节点名去掉末尾年份/范围后与表第一列一致；年份一致。名称包含括号的（如 `Chain-of-Thought (CoT)`）表第一列与图 label 都保留相同写法，校验器才能匹配。
2. **“解决了什么问题”列禁止空话**：写具体瓶颈（“RLHF 需奖励模型与 PPO，流程复杂不稳定”），不要写“性能更好”“提升了效果”。它与边标签互相呼应（表里可更短）。
3. **“核心贡献”写工作本身做了什么**，不要写“提出新方法/有重要意义”；≤40 字。
4. **阶段叙事按问题链推进**：每节结尾落到本阶段遗留的瓶颈，下一节从这里开始；不要写成编年流水账或逐篇摘要拼接。每节 2–5 句，节点名与年份不变。
5. **年份口径统一并在概览里说明**：首次公开/发布年（arXiv v1、官方公告）或正式发表年；不要同一节点既写 2021（arXiv）又写 2022（会议）而不解释。多版本模型合并为节点时在来源或叙事中注明。
6. **未核实节点**：图 label 写“（年份待考）”，表年份写“年份待考”、来源列写“年份待考（未核实）”；交付时在回复里点名披露。不要为了通过校验器编年份或 URL。有“年份待考”时 `--strict` 会失败：可接受草稿时用非 strict 运行，保留 WARN 并披露。
7. **参考资料只列真正用于核实的来源**：每条写“核实了什么”；不堆无关文献；不写没打开过的链接。参考来源可以是 arXiv/官方博客/模型卡/会议页/综述。
8. **边标签与箭头语义一致**：直接改进 `-->`；重大范式 `==>`（≤3）；旁支启发 `-.->`。旁支不是“关系弱所以心虚”，而是确实非直接承继（如跨路线启发）。
9. **控制规模**：8–20 节点；超过 20 拆总览图 + 分支子图；小主题 6–7 个可接受并说明。不要塞入没有承继问题链的工作。
10. **渲染与校验**：交付前 `validate_mermaid.py <file> --strict`；ERROR=0；WARN 逐条处理或披露。文件用 UTF-8、写工作区；回复给路径、节点/边数、校验结果与未核实清单。

## 4. 交付前自检（对应 validate_mermaid.py）

- [ ] 围栏闭合；图类型 `flowchart`；每个 `subgraph` 有 `end`；标题/节点 label 全部双引号。
- [ ] 每个节点 label 含 4 位年份；边源年 ≤ 目标年；timeline 年份升序。
- [ ] 每条边有具体“问题→解决”标签，无“改进/引用/相关”等空泛词；未定义节点/未定义 classDef 为空。
- [ ] 明细表有年份/来源列，每行年份合法或“待考”；图-表节点/年份一致；无图有表无/表有图无（至少 0 WARN）。
- [ ] 推荐章节齐全（演进总图/关键节点明细/演进阶段叙事/参考资料）。
- [ ] 每个节点的年份、名称、承继关系已联网核实；未核实/争议已披露；无编造来源。

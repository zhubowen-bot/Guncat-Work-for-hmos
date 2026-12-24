# Mermaid 谱系图语法模式与高频坑

绘制研究谱系图前必读。目标：**一次写对**可被 GitHub / GitLab / VS Code / Typora / Obsidian / mermaid.live 直接渲染的 Mermaid，并让 `validate_mermaid.py --strict` 无 ERROR、无 WARN。本文示例仅示范格式与叙事，实际交付的年份/血缘/来源必须按 Step 2 联网核实。

## 1. 主图骨架（flowchart）

统一用 `flowchart`（不用旧式 `graph`）：
- 按年代/范式推进、节点少 → `flowchart LR`；
- 分支多、按年代纵向泳道 → `flowchart TD`（或 LR + 多个 subgraph）。
- 每个年代/阶段一个 `subgraph ID["标题"]`；必须有配对的 `end`；泳道内可写 `direction TB` 控制节点排布。

```mermaid
flowchart LR
  subgraph E1["2019–2021 · 问题浮现"]
    direction TB
    A["工作A (2019)"]:::pioneer
    B["工作B (2020)"]:::improve
  end
  subgraph E2["2022–2023 · 范式确立"]
    direction TB
    C["工作C (2022)"]:::milestone
    D["工作D (2023)"]:::improve
  end
  A -->|"具体说明了 A 的什么局限，B 如何解决"| B
  B -->|"B 留下的问题，C 如何回应"| C
  B -.->|"旁支启发：C 借鉴了 B 的思路但非直接改进"| D
  classDef pioneer fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a
  classDef improve fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef milestone fill:#fef9c3,stroke:#ca8a04,stroke-width:3px,color:#713f12
```

## 2. 节点规则

- **节点 ID**：只用字母、数字、下划线，如 `GPT3`、`InstructGPT`、`SelfInstruct`；**不得含空格、连字符、点号**（`GPT-3` 作 ID 会渲染失败；ID 用 `GPT3`，名称写 label `GPT-3 (2020)`）。
- **节点 label**：一律双引号包裹：`GPT3["GPT-3 (2020)"]`。label 内含 `()[]{}:;&#|`、中文、破折号/范围号（–）时引号必不可少。
- **年份进 label**：每个节点 label 末尾带 4 位年份，如 `LIMA["LIMA (2023)"]`；范围用 `GPT["GPT 系列 (2018–2020)"]`（年份区间内均视为一致）；未核实写 `X["X (年份待考)"]`（校验器 WARN，交付时披露）。
- **形状**：默认矩形 `["..."]`；范式开创可酌情用六边形 `{{"..."}}` 或圆角 `("...")`；全图形状语义保持一致，别为装饰混用。
- **每个 ID 只定义一次 label**；之后连边只写 ID；同名不同 label 会被校验器 WARN（后定义覆盖先定义，边可能连到意外节点）。
- **classDef 配色语义全图固定**（浅色底，适配亮色查看器）：

| 类名 | 语义 | 建议样式 |
|---|---|---|
| `pioneer` | 范式开创/问题首次被提出 | `fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#1e3a8a` |
| `improve` | 沿主线解决前人问题的改进 | `fill:#dcfce7,stroke:#16a34a,color:#14532d` |
| `branch` | 旁支路线/不同问题线 | `fill:#ffedd5,stroke:#ea580c,color:#7c2d12` |
| `milestone` | 公认里程碑（可与主线色二选一） | `fill:#fef9c3,stroke:#ca8a04,stroke-width:3px,color:#713f12` |

`classDef` 定义放图尾；用 `:::pioneer` 内联挂载或 `class A,B pioneer` 语句挂载。**每个用的类都要在图中定义**；否则 WARN（strict 失败）。

## 3. 演进边（“问题 → 解决”的载体）

| 语义 | 语法 | 示例 |
|---|---|---|
| 直接演进（解决了前人的具体问题） | `A -->|"问题/局限 → 如何解决"| B` | `GPT3 -->|"输出不遵循用户意图，需要与人类偏好对齐"| InstructGPT` |
| 范式确立/重大跃迁（全图 ≤3 条） | `A ==>|"确立新范式：..."| B` | 慎用粗箭头，避免每条边都是“重大突破” |
| 旁支启发/弱关联 | `A -.->|"启发：..."| B` | 虚线，必须写清“启发点”，不要拿它藏关系不足的边 |
| 无问题叙事（尽量不用） | `A --- B` | 校验器会报缺标签；谱系图边应有叙事 |

- **边标签统一写在竖线里并加双引号**：`A -->|"解决了什么问题"| B`；标签内不要出现 `|`（要表达“或”用“/”）；不要用内联 `A -- 文本 --> B`（校验器报错，渲染也不稳定）。
- 标签写作要求：**具体瓶颈/动词**，≥3 个字符；推荐模板：`<前驱局限> → <本工作做法>`、`解决了 <具体问题>`。禁止 `改进`、`引用`、`后续`、`影响`、`相关`、`提升性能` 等空话；校验器对空泛/过短标签 WARN。
- 方向与年份：**源节点年份 ≤ 目标节点年份**；同年可连（写清“同年回应/并行路线”）；源晚于目标 → 校验器 ERROR“年份倒置”。不要画时间倒流箭头。
- 链式简写 `A -->|"x"| B -->|"y"| C` 校验器支持；但为保证可读性，建议每行一条边。
- **不要用 `linkStyle`**（边索引从 0 按出现顺序计数，极易错位）；配色交给 classDef。
- 多前驱：一个节点可被多条边指向（如 DPO 可来自 InstructGPT 的直接改进 + 其他旁支启发），每条边写各自的问题/启发。
- 不要为了“图热闹”画边：只画你核实过的承继/启发；引用关系不等于承继（见 SKILL 硬规则 5）。

## 4. subgraph 与布局

- 语法：`subgraph E1["2019–2021 · 问题浮现"]` … `end`；标题含空格/中文/标点/破折号**必须加双引号**（不加会被校验器判 ERROR，也常导致渲染失败）。
- 每个 `subgraph` 一个 `end`；不要漏 `end`/多写 `end`；嵌套要成对。
- 泳道命名按年代（`2019–2020`）或范式（`预训练时代`、`对齐时代`）；节点多时按“问题阶段”分泳道比按年份逐年更清楚。
- 节点 >20 或明显多分支 → 拆成**总览图**（只放阶段/代表节点，3–5 个）+ **分支子图**（各分支详细节点）；总节点数仍建议 8–20；分支子图各自满足年份/边/classDef 规则。多个 flowchart 块的节点/边会合并做图标一致性检查，所以 ID 全图唯一、明细表仍以核心节点为准；若子图含表外节点，校验器会 WARN“图中节点未入表”，请把子图节点也补入明细表或把总览图节点数控制在表内。

## 5. 高频坑清单（按出现频率）

1. **label 未加引号**且含括号/冒号/`#`/`&`/中文标点 → 解析失败或截断。修复：所有 label 一律 `ID["..."]`。
2. **节点 ID 非法**：含空格、`-`、`.`。修复：纯 `[A-Za-z0-9_]`，名称只写在 label 里。
3. **subgraph 标题未加引号**：`subgraph 2019 年`、`subgraph E1[2019–2020 · 奠基]` 会失败；应写 `subgraph E1["2019–2020 · 奠基"]`。
4. **subgraph / end 不配对**：每个 `subgraph` 一个 `end`；嵌套逐层配平；校验器顺序配对，数量相等但错位也会 ERROR。
5. **同一节点 ID 重复定义且 label 不同**：后者覆盖前者，边连到意外节点；校验器 WARN。每个 ID 只定义一次。
6. **边标签里出现 `|`**：会截断标签；改用中文竖线“｜”或“/”。边标签必须 `A -->|"..."| B`。
7. **不用 linkStyle 索引**：容易数错边序；颜色统一用 classDef。
8. **中文/全角括号**：在双引号内安全；无引号时危险；统一加引号。
9. **注释**：用 `%% 注释`，不要写 `//` 或 `#`（会当语法）；注释行不参与解析。
10. **图过大**：单图 >20 节点拥挤；拆总览图 + 分支子图；一张图讲清一条主线。
11. **年份缺失/倒置**：图中缺年份或 A(2023) --> B(2020) → 校验器 ERROR；先核实年份，再定边方向。
12. **图/表名称不一致**：图里 `GPT-3 (2020)` 表里写 `GPT3` → 校验器无法匹配，WARN 图表不同步。表第一列名称与图 label 去掉年份后的部分保持一致（如都用 `GPT-3`）。
13. **内联边标签** `A -- text --> B`、`A -. text .-> B`：统一改写为 `A -->|"text"| B` / `A -.->|"text"| B`（校验器报 ERROR）。

## 6. timeline 备选简版

文末可选 `timeline` 速览（每行 `年份 : 事件`，年份升序；冒号两侧空格）：

```mermaid
timeline
  title 指令数据与对齐方法演进简史（示例节选）
  2019 : T5 统一文本到文本框架
  2020 : GPT-3 展示少样本能力
  2021 : FLAN 提出指令微调
  2022 : InstructGPT 与 Self-Instruct 分化出对齐与数据两条路线
  2023 : LIMA 验证少量精选数据；DPO 简化偏好优化
```

- timeline 不替代主图：它只是速览；主图才承载“问题→解决”的边。年份倒序/格式错会被校验器 ERROR。
- `timeline` 的 `title` 行不参与年份检查；事件行以 4 位年份开头。

## 7. 完整 8 节点主图示例（示例谱系：指令数据与对齐，2019–2023）

### 演进总图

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

> 含节点明细表、阶段叙事与参考资料的完整可校验示例见 output-template.md；把本图与表一起放入你的 Markdown 后即可用校验器检查。

## 8. 自检清单

- [ ] 所有节点 ID 仅 `[A-Za-z0-9_]`；所有 label 与 subgraph 标题加双引号；每个节点 label 含 4 位年份。
- [ ] 每条边 `A -->|"具体问题/解决"| B`（或 `==>` / `-.->` 且语义正确）；标签非空泛；源年 ≤ 目标年。
- [ ] `subgraph` / `end` 配平；`classDef` 已定义且类名拼写一致；未用 `linkStyle`。
- [ ] 图节点与明细表节点一一对应、年份一致；表的来源列有链接或“年份待考”。
- [ ] 运行 `validate_mermaid.py --strict` 通过（或有 WARN 已处理/披露）；无 ERROR。

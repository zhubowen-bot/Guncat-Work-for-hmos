# 阶段门禁、用户确认与子代理协议

本文件把 SKILL.md 的六阶段展开为可执行细节：每阶段产出什么、何时停下来问用户、有/无「subagent」工具时怎么并行、断点续传与合并规则。所有命令均在任务工作目录执行（脚本先释放到 `.skills/deep-research/`）；脚本与 schema 见 `outline-result-schema.md`。

## 0. 阶段门禁总表

| 阶段 | 必产出 | 进入下一阶段的条件 | 不过时怎么办 |
|---|---|---|---|
| 0 界定 | 研究简报（可写在对话/报告开头） | 核心问题可判断；范围/时间窗/基准日/输出形式明确 | 只问会改变对象或结论的 1-3 个问题；其余写假设 |
| 1 大纲 | `research_outline/<slug>/outline.json` | `validate_outline.py outline` 通过；用户确认（或用户说直接做） | 修 items/fields 再校验；不要让子代理猜字段 |
| 2 检索 | `results/<item_id>.json` 逐项落盘 + 来源台账 | 每个 item 都有结果文件；required 字段有来源或列入 uncertain；反证视角至少查过一轮 | 补搜/换查询/找官方；确实没有 → gaps |
| 3 综合 | 证据矩阵/冲突处理/反证/主结论 | 关键结论可回链；反证已检索；强结论有 S/A/B 支撑 | 降级措辞、补搜、或标“证据不足” |
| 4 校验 | 校验器 stdout 通过 | errors=0；warnings 已处理或在报告中说明 | 修 JSON 后重跑；不要手改报告绕过 |
| 5 编译交付 | 报告文件 + 来源清单 + select_artifacts | quality-gates 清单全过；引用/来源双向一致 | 只改受影响处并复核 |

## 1. 阶段 0：研究简报（复制填空，不必落盘）

```text
研究问题（可判断）：……
决策用途/读者：……（为什么现在问；谁会拿它做决定）
对象与边界：……（含/不含哪些产品、公司、地区、人群）
时间窗与基准日：…… 至 ……；as_of=YYYY-MM-DD
时效敏感度：🔴极高 / 🟡中等 / 🟢较低 —— 理由与可能已变化的关键实体：……
必须覆盖的维度（交付清单）：1) … 2) … 3) …
范围锁：用户明确不要/未要求的章节或格式：……
已知前提（待核验，不预设为真）：……
```

要点：
- 把“这行业怎么看”改写成可判断的问题（例：“2026 年国内 AI 编程助手在 20-200 人团队中，决定采购的关键差异是什么？”）。
- 记录用户前提中可能过时的部分（版本号、排名、政策状态），作为待核验命题；若官方最新状态与前提冲突，报告开头直接指出时间差。
- 交付清单逐项绑定章节；用户只要“某个维度/一张表”时，不要扩成完整报告。

## 2. 阶段 1：生成 outline 与确认

### 2.1 先想清楚再写 JSON
1. **items**：调研对象（产品/公司/技术路线/案例/政策文本）。3-12 个为宜；同质对象可合并，但对比结论依赖的头部对象不要漏。search 2-4 条“有哪些 + 遗漏”查询做校核（例如“2026 AI 编程助手 盘点 对比”只看作发现线索，须核对一手官网）。
2. **fields**：每个 item 要被回答的维度。按“基本信息 → 能力/机制 → 商业/数据 → 时效 → 风险/限制”设计；决定选型/判断的 2-4 个字段设为 required；纯补充字段 optional。字段描述要让子代理知道写到什么程度（`detail_level`: brief/standard/detailed）。
3. **execution**：`batch_size` 建议 2-3（同时运行的子代理/批次上限）；`items_per_agent` 建议 1（每个子代理只负责 1 个 item 时证据最扎实；item 很小可设 2）；`output_dir` 默认 `results`。
4. **output**：`format` 取 markdown/docx/html；`path` 写工作区相对路径，建议 `research_outline/<slug>/report.md`。

### 2.2 最小 outline.json 骨架
```json
{
  "schema_version": "1.0",
  "topic": "AI 编程助手团队选型",
  "research_question": "面向 20-200 人研发团队，2026 年主流 AI 编程助手在能力、定价与集成上的关键差异是什么？",
  "as_of": "2026-12-24",
  "scope": {"geography": "中国", "time_window": "2026-01 至 2026-12", "audience": "研发负责人"},
  "output": {"format": "markdown", "path": "research_outline/ai-coding/report.md"},
  "items": [
    {"id": "xingtu-code", "name": "星图 Code", "category": "IDE 原生助手", "description": "跨文件重构见长", "must_cover": true}
  ],
  "fields": [
    {"name": "positioning", "label": "产品定位", "category": "基本信息", "description": "一句话定位与差异化", "required": true, "detail_level": "brief"},
    {"name": "pricing", "label": "定价与商业模式", "category": "商业信息", "description": "计费单位、档位、有无私有化", "required": true, "detail_level": "standard"}
  ],
  "execution": {"output_dir": "results", "batch_size": 2, "items_per_agent": 1}
}
```

### 2.3 校验与确认
```bash
python3 .skills/deep-research/scripts/validate_outline.py outline --outline research_outline/ai-coding/outline.json --strict
```
- 通过后，用 6-10 行向用户展示：topic/问题、items 列表、字段（必填/可选）、时间窗与基准日、输出路径；请用户确认或增删。用户已明确“不用确认/直接做”则直接继续，并在报告写明边界假设。
- 用户追加 item/字段：直接改 outline.json（item.id、field.name 保持稳定；新增必填字段若已有 results 缺该字段，重跑对应 item 或把该字段设为 optional 并说明）。
- 若用户只做单对象/事实核查：可不生成 outline/results 文件，直接按阶段 2-3 + 快速核查模板输出；但不得跳过原文核验与不确定性标注。

## 3. 阶段 2：串行、分段与子代理

### 3.1 能力检测与决策
- 当前环境**没有** `/research` 斜杠命令、**没有**独立研究 agent 集群、**没有** task output，因此不要把流程写成“调用 /research-deep”“等待后台任务输出”。
- 若当前会话提供 `subagent` 工具：在 item 数 ≥3 或用户明确要求并行时，可按 `execution.batch_size` 分批（每批最多 batch_size 个子代理，每批返回并检查结果后再发下一批）。子代理是可选加速器；能力不可用、配额不足或用户不希望并行时，由当前代理按 item 串行执行，交付质量要求不变。
- 不要一次把全部 item 丢给一个子代理换取速度；也不要在没有落盘结果时只依赖子代理的自然语言总结。子代理必须写 `results/<item_id>.json` 并自检。
- 如果工具列表里找不到某工具名，不要假设它存在：改用本环境已有能力（如服务端搜索不可用 → 本机 `local_web_search` 兜底；仍不可用 → 告知用户检索受限，仅基于本地材料/用户文件）。相关工具名以会话实际提供为准。

### 3.2 子代理任务模板（按需填充）
```text
你是本次深度研究的一个检索子代理，只负责下面这一个 item。请实际联网检索、打开原文、写入结果 JSON，并运行校验器自检；不要编造，不要用记忆代替检索。

## 研究上下文
- 总问题：{research_question}
- 决策用途/读者：{audience}
- 范围：地理={geography}；时间窗={time_window}；基准日 as_of={as_of}
- 本 item：id={item.id}；name={item.name}；说明={item.description}
- 字段定义（逐字段填，key 必须完全一致）：
{fields_json_with_required_and_description}

## 工作方法
1. 先定位官方一手渠道（官网/官方文档/发布记录/官方仓库/政府或标准原文），用 web_fetch 打开原文；再看权威媒体/协会/学术/第三方；最后查反方与限制。
2. 每个 required 字段至少有一个 S/A/B 级来源支撑；C/D 级只作线索，不得进入 source_ids；AI 嫌疑内容直接排除。
3. 对关键数字/版本/日期核对至少 2 个独立来源或 1 官方一手 + 1 独立旁证；冲突写入 conflicts，反证写入 counter_evidence，查不到写入 gaps，确实无法核实的字段写入 uncertain。
4. 每条来源必须保存原文逐字引文 quote、定位锚点 locator（章节/页码/8-20 字可搜索短语）、访问日期 accessed_at。
5. 只写文件 results/{item.id}.json（完整路径：{output_dir}/{item.id}.json）；不写其他文件，不改 outline。

## 结果 JSON 契约
见 references/outline-result-schema.md；必须含 schema_version="1.0"、item_id、title、researched_at、fields、uncertain、sources、claims、conflicts、counter_evidence、gaps。
{schema_excerpt}

## 自检（必须实际运行）
python3 {validator_path} results --outline {outline_path} --results-dir {results_dir} --allow-missing-items --strict
若失败，修正 JSON 后再跑；不要修改校验器或 outline 来绕过错误。
完成后仅返回 10 行以内摘要：已完成 item、关键结论(带置信度)、最大分歧/反证、gaps、校验结果。
```

调用提示：向子代理提供**绝对或工作区相对路径**与当前任务目录；多个子代理并行时各自写不同 `item_id` 文件，避免写同一文件。子代理返回后由主代理统一复核：打开来源 URL/引文，检查 level/quote 是否真实，再合并。

### 3.3 串行执行时的节奏
每个 item 按同一模板的五步走（官方溯源 → 主题检索 → 反方/限制 → 写结果 → 校验）；每完成 1-2 个 item 检查一次进度，避免最后才发现字段无法覆盖。item 间发现新的关键对象时：可以追加 outline item（记录原因），不要静默塞进旧结果。

### 3.4 来源台帐（跨 item 复用/去重）
在主代理上下文维护（可简表）：
```text
id | 标题/发布机构 | 日期 | URL/本地文件 | 类型 | 等级 | 定位锚点 | 支撑字段 | 备注
```
- 同一来源跨 item 出现时，各结果文件可各自用本地 id（S1/S2…），主代理合并来源清单时按 URL/标题去重并重新编号到报告级 [S1]、[S2]。
- 不把付费/登录墙后的内容伪装成原文；只能访问公开摘要时标“仅摘要/未读全文”，不得写“已核实”或提取摘要未提供的细节。

### 3.5 断点续传
- 已存在且通过校验的 `results/<item_id>.json` 默认跳过；只有字段定义变化、来源过期或复核发现问题时才重做该 item。
- 进行中可跑 `validate_outline.py results --outline ... --results-dir results --allow-missing-items` 查看已完成项的 coverage 与 warnings；最终交付必须去掉 `--allow-missing-items`。
- 失败/超时的 item：不要留空壳 JSON；记录失败原因，重试一次换关键词/换工具后仍失败，则写 gaps/uncertain 并在报告标未完成项。

## 4. 阶段 3-4 的衔接
- 子代理结果只是“分项素材”，不能直接拼接成报告。主代理必须做：来源复核 → 去重合并 → 跨 item 对比/主题聚类 → 冲突与反证复核 → 主线/结论定稿。
- 若发现某条关键结论只有 C/D 级来源、AI 摘要、营销稿或单一匿名来源：回到阶段 2 找 S/A/B；找不到则降级为“待验证/未证实”，不得写进核心结论。
- 汇总校验：最终 `validate_outline.py results --strict` 的 warnings 包括缺 published_at、空 counter_evidence、C/D 线索源等，逐条修补或在报告“方法与局限”说明。

## 5. 阶段 5：报告编译
- 编译阶段不新增没有出现在 results/来源台账里的数字或引用；若发现缺口，回到阶段 2/4 补证或把该句降级为推断。
- 报告级引用编号与结果文件内 id 不必一致：主代理建立 `item.source_id → 报告 [S#]` 映射；同一 URL 去重；正文首次出现顺序即最终编号；完成后再核对来源清单与正文双向一致。
- 详细的报告模板、写法与交付格式见 `report-blueprint.md`。

## 6. 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| 字段数量看似够，但都是泛泛描述 | 字段描述太宽 / 没要求数字与原文 | 改 outline 字段（可度量、有边界），重跑受影响 item |
| 子代理只返回聊天总结、不写文件 | 模板没强调文件路径与自检 | 重新发任务，明确 output_path 与校验命令；不把聊天总结当结果 |
| 多个子代理同时“完成”但来源相同 | 都引用了同一篇 AI 综述/聚合稿 | 要求回源官方/一手；重复来源只保留一份并重新核验 |
| 最新状态写错/过时 | 用搜索摘要或旧文，未打开官方原文 | 官方渠道溯源 + 原文引用 + 发布/访问日期；历史信息隔离 |
| 结果校验反复失败 | 字段 key 拼错 / C/D 级来源被引用 / uncertain 漏填 | 看校验器具体 path 定位；修 JSON，不删检查项 |
| 轮次数膨胀 | 没有饱和判据 | 用 retrieval-playbook 的饱和条件停机；优先补缺口而非重复搜索 |
| 用户只要结论却输出长报告 | 没有范围锁 | 回阶段 0 逐条对照交付清单，删去未要求章节/格式 |
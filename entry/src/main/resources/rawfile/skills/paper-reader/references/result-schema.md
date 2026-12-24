# result.json 字段契约（paper-reader/2.0）

`result.json` 是唯一真源：`verify_provenance.py` 与 `render_report.py` 都只读它（及 `--papers` 的解析 JSON）。结构保持向后兼容的字段命名；v2 新增审计摘要 `provenance_summary`（由 `verify_provenance.py --in-place` 写入，不要手写）。

## 1. 输入契约（用户/模型意图 → result 映射）

| 维度 | 来源 | 写入 |
|---|---|---|
| mode | 论文数量 | 1 → `single`；2–10 → `compare` |
| depth_used | 上下文 | 仅论文 → `[skim]`；有研究方向 → +`guided`；有具体问题 → +`deep`；对比 → +`compare` |
| language | 用户语言 | 默认 `zh`；可 `en` / `bilingual`（仍保留页码纪律） |
| my_direction | 用户的话 | 用于 `connection_points` / `key_takeaways_for_user_direction`；不写进占位符替代用户笔记 |
| specific_question | 用户的话 | `deep_dive_answers[].question` / `cross_paper_answer.question` |
| compare_dimensions | 用户关注点 | `comparison.dimensions` 与 `table[].dimension` |
| 报告格式 | 用户要求/CP-8 | 不在 result 里；由 `render_report.py --format` 选择 |

## 2. 顶层字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema_version` | string | ✓ | `paper-reader/2.0` |
| `meta` | object | ✓ | 见 §3 |
| `tldr` | string | 单篇可省 | 整份报告一句话；对比模式建议写（单篇缺省时报告回退 `one_line_plain`） |
| `papers` | array | ✓ | 按输入顺序；每个元素见 §4 |
| `comparison` | object | compare 必填 | 见 §5；single 省略或 `{}` |
| `warnings` | array | 推荐 | 见 §6 |
| `provenance_summary` | object | 工具写入 | 由 `verify_provenance.py --in-place` 生成，见 §7；不要手写 |

## 3. meta

```json
"meta": {
  "mode": "compare",
  "depth_used": ["skim", "guided", "deep", "compare"],
  "language": "zh",
  "generated_at": "2026-12-24T20:00:00+09:00",
  "skill_version": "2.0.0"
}
```

- 审计/报告会再加 `confidence_degraded`（`--in-place` 写入）：`{is_degraded, reason, stats, high_ratio, failed_ratio, threshold, page_grounded_ratio, removed_claims_count, advice_zh}`。
- 不要写 `meta.paginated` 来代替每篇的 `papers[].paginated`；渲染逐篇取。

## 4. papers[] 元素

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `label` | string | ✓ | 英文小写 slug；与 `papers/<label>.json`、`--papers` 顺序、`comparison.papers_labels`/`rows` key 一致 |
| `title` | string|null | ✓ | 取 parsed `meta.title`；启发式不准可人工修正（展示用；引用/页码不受影响） |
| `authors` | string[] | 推荐 | 取 parsed `meta.authors`；空数组可 |
| `year` | int|null | 推荐 | 取 parsed `meta.year`；不确定 `null`，不编 |
| `venue` | string|null | 可选 | parsed 未识别则 `null` |
| `total_pages` | int|null | ✓ | 分页 PDF 为页数；未分页为 `null` |
| `paginated` | bool | ✓ | 分页 PDF `true`；paste/DOCX `false` |
| `source_path` | string | 可选 | 用户给的/工作区相对路径（展示用） |
| `source_type` | string | 可选 | `pdf_path` / `docx_path` / `pasted_text` / `arxiv` |
| `summary_card` | object | ✓ | 见 §4.1 |
| `recommended_questions` | array | ✓（skim） | `[{q, why}]`，2–4 条 |
| `connection_points` | array | guided 时 | 见 guided-connections.md |
| `deep_dive_answers` | array | deep 时 | 见 deep-dive.md |
| `peer_review` | object | 可选 | 见 deep-dive.md §5 |
| `references` | array | 推荐 | 可直接复制 parsed `references`（`[{idx, raw, page, year}]`）；仅定位线索 |
| `references_meta` | object | 推荐 | 复制 parsed `references_meta` |

### 4.1 summary_card

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `research_question` | string | ✓ | 问题+缺口，中文，含原文锚点 |
| `method` | string | ✓ | 机制/流程 |
| `dataset` | string | ✓ | 名称+规模+构造；未报告则说明 |
| `key_results` | string[] | ✓ | 2–4 条定量结果；每条必须逐字/含数字并可定位到页 |
| `contributions` | string | ✓ | 1–3 条具体贡献 |
| `limitations` | string | ✓ | 作者局限 + 可选“分析推断：…” |
| `method_formula` | string | 推荐 | 2–4 元素伪代数式 |
| `one_line_plain` | string | 推荐 | ≤40 字大白话 |
| `provenance_map` | object | ✓ | 见下 |

`provenance_map`：
- 标量字段：`{"page": int|null, "section": string|null}`；
- `key_results`：与数组**同长**的数组，每项一个 location；或共享一个含 `page` 的 dict（所有结果在同一页时可用，不推荐）；
- `method_formula`：`{"aggregate_pages": [int...], "section": "..."}`；
- `one_line_plain`：可选，通常 `{"page": 1, "section": "..."}`；
- 未分页输入：`page` 省略/`null`，只写 `section`；不能编页码。

### 4.2 connection_points[]

```json
{
  "type": "methodology_reusable",
  "insight": "本文的『自举 + 过滤』流程（p.2 · 3 Method）可迁移到你的数据构造管线……",
  "evidence_pages": [2, 3],
  "relevance_score": 0.86,
  "user_notes_placeholder": ""
}
```

- `type` ∈ `methodology_reusable / baseline_reference / gap_identified / data_overlap / novelty_related / theory_extension`；
- `evidence_pages` 是整数数组（真实页）；弱校验只查范围；**绝对不要预填用户笔记**；`relevance_score` 0–1。

### 4.3 deep_dive_answers[]

```json
{
  "question": "过滤是怎么做的？",
  "answer": "原文只说明会过滤低质量数据，没有给出完整过滤规则……",
  "original_excerpts": [
    {"text": "A filtering step removes low quality data before fine-tuning.", "page": 2, "section": "3 Method"}
  ],
  "critical_analysis": {
    "agree_with": ["数据质量过滤的方向合理。"],
    "question": ["过滤标准与人工校验比例未量化。"],
    "complement": ["可结合你方向的数据清洗规则做消融。"]
  }
}
```

- `original_excerpts[].text` 必须逐字；至少 1 条（原文未提及时可空，但 answer 要说明）；页码/章节必填。
- `critical_analysis` 三个 key 都为数组（可为空数组）。

### 4.4 peer_review（可选）

见 `deep-dive.md` §5：`{verdict, one_line, dimensions: [{dimension, score, comment}], major_concerns: [], questions_to_authors: []}`；`verdict` 用 7 枚举英文值（渲染器映射为中文）。

## 5. comparison（compare 模式）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `papers_labels` | string[] | ✓ | 与 `papers[].label` 顺序一致（渲染列顺序） |
| `dimensions` | string[] | ✓ | 维度 key，如 `["method","data","results"]` |
| `table` | array | ✓ | **dimension-major**：`[{dimension, rows: {label: {content, provenance}}}]` |
| `differences_narrative` | array | ✓（≥2） | `[{theme, summary, cite: {label: [pages]}}]` |
| `synthesis_block` | object | 推荐 | `research_lineage / method_evolution / key_disagreements / consensus / open_questions` |
| `cross_paper_answer` | object | 有 specific_question 时 | `{question, answer, per_paper_evidence: {label: [{excerpt, page, section}]}}` |
| `key_takeaways_for_user_direction` | string[] | 有研究方向时 | 2–4 条综合启示 |

- 单元格 `content` 为 `—`/空时审计跳过；被移除的单元格会变成 `content="—", removed=true`（报告显示“已移除”）。
- `per_paper_evidence` 的 key 用论文 label；找不到对应论文的 label（不在 `papers` 中）会导致 `no_paper_index`。

## 6. warnings[]

```json
{"level": "info", "code": "HEURISTIC_METADATA", "message": "标题/作者/年份/References 为启发式抽取，请人工核对。", "paper_label": "self-instruct", "affected_field": "meta"}
```

- `level`：`info` / `warning` / `error`；`paper_label`、`affected_field` 可选。
- 推荐 code：`HEURISTIC_METADATA`（元数据未核实）、`UNPAGINATED_INPUT`（粘贴/DOCX 无页码）、`EMPTY_PAGES`（部分页无文本）、`DOUBLE_COLUMN_EXTRACTION`（双栏串行可能）、`FIGURES_TEXT_ONLY`（图表数值无法从文本层确认）、`PEER_REVIEW_IS_ANALYSIS`、`REFERENCES_UNVERIFIED`、`REMOVED_CLAIMS`（可选：审计移除项在报告中已由 summary 展示）。

## 7. provenance_summary（由 verify --in-place 写入）

```json
{
  "total_claims": 21,
  "scored_claims": 19,
  "with_page_citation": 20,
  "ngram_match": {"high_confidence": 10, "medium_confidence": 9, "low_confidence": 0, "failed": 0},
  "hallucination_risk_flags": 0,
  "risk_distribution": {"low": 21, "medium": 0, "high": 0},
  "page_required": 19,
  "page_grounded": 19,
  "page_mismatch": 0,
  "page_missing": 0,
  "page_invalid": 0,
  "page_unknown": 0,
  "page_grounded_ratio": 1.0,
  "removed_claims": 0,
  "flagged_for_review": 0,
  "confidence_degraded": {"is_degraded": false, "reason": null, "stats": {"high": 10, "medium": 9, "low": 0, "failed": 0, "total": 19}, "high_ratio": 0.5263, "failed_ratio": 0.0, "threshold": 0.6, "page_grounded_ratio": 1.0, "removed_claims_count": 0, "advice_zh": null}
}
```

- 报告只读这份 summary + `meta.confidence_degraded`，不直接读 audit；所以**要生成报告前必须至少跑过一次 `verify_provenance.py --in-place`**，否则报告没有证据核验摘要/降级 banner。
- `removed_claims` 是“本次审计移除数”；上一次移除掉的单元格仍显示“已移除”，但第二次干净审计的 `removed_claims` 会归 0。历史细节看保存的 audit JSON。

## 8. 完整最小单篇示例

```json
{
  "schema_version": "paper-reader/2.0",
  "meta": {"mode": "single", "depth_used": ["skim", "deep"], "language": "zh", "generated_at": "2026-12-24T20:00:00+09:00", "skill_version": "2.0.0"},
  "papers": [
    {
      "label": "lima",
      "title": "LIMA: Less Is More for Alignment",
      "authors": [], "year": null, "venue": null,
      "total_pages": 3, "paginated": true, "source_path": "papers/lima.pdf",
      "summary_card": {
        "research_question": "LIMA 如何用 1,000 条精选样例实现对齐？",
        "method": "We curate 1,000 examples and fine-tune LLaMA 65B.",
        "dataset": "1,000 examples",
        "key_results": ["LIMA achieves 43% win rate against the baseline."],
        "contributions": "提出仅用 1,000 条精选样例微调 LLaMA 65B 的对齐方法。",
        "limitations": "No reinforcement learning is used in LIMA.",
        "provenance_map": {
          "research_question": {"page": 1, "section": "1 Introduction"},
          "method": {"page": 2, "section": "3 Method"},
          "dataset": {"page": 2, "section": "3 Method"},
          "key_results": [{"page": 3, "section": "4 Results"}],
          "contributions": {"page": 2, "section": "3 Method"},
          "limitations": {"page": 2, "section": "3 Method"}
        }
      },
      "recommended_questions": [{"q": "1,000 examples 是如何挑选的？", "why": "决定方法可复现性"}],
      "deep_dive_answers": [
        {
          "question": "LIMA 用了强化学习吗？",
          "answer": "没有，原文明确说明未使用 reinforcement learning。",
          "original_excerpts": [{"text": "No reinforcement learning is used in LIMA.", "page": 2, "section": "3 Method"}],
          "critical_analysis": {"agree_with": ["结论与原文一致。"], "question": [], "complement": []}
        }
      ]
    }
  ],
  "warnings": [{"level": "info", "code": "HEURISTIC_METADATA", "message": "标题/作者/年份为启发式抽取，请人工核对。"}]
}
```

> 注：示例仅为格式示范；其中 LIMA 的年份、作者等请从真实 parsed meta 带入。真实论文的 key_results 请用原文中确实出现的数字/句子。

## 9. 组装与校验规则（写 result 前对照）

1. `papers[].label` 唯一、非空、与 `papers/<label>.json` 一致；`--papers` 参数顺序与 `papers[]` 一致。
2. 每个 `key_results` 项在 `provenance_map.key_results` 有同下标项（除非共享 dict）；每条含原文数字；句子/短语出现在所标页。
3. `original_excerpts` 逐字复制；`page` 为整数；`section` 用 parsed 标题。
4. 所有 `page` 在 `1..total_pages`；未分页不写 page。
5. 对比表 dimension-major；`rows` key = label；`papers_labels` 顺序与 papers 一致；每格非 `—` 必须有 `provenance`。
6. 中文摘要字段有 page+section+英文/数字锚点；没有锚点时接受 flagged（不要为了让审计“全绿”而伪造锚点）。
7. 写完后运行 `verify_provenance.py --in-place`，再 `render_report.py`；报告生成前 summary 必须存在。
8. JSON 用 UTF-8、`ensure_ascii=False`、2 空格缩进；不写注释；文件写到 `paper-reader-output/<run>/result.json`。

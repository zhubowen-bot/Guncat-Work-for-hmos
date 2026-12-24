# Provenance 规则（页码级审计口径）

`verify_provenance.py` 的目标不是“判断论文说得对不对”，而是回答一个可机械复核的问题：

> 这条 claim 的文本/数字/专名，能否在它标注的那一页找到依据？找不到时，它实际出现在哪一页？

所有阈值都在脚本里实现；本文件解释口径、风险等级、自动移除与降级规则，便于你预测审计结果、修 claim、向用户解释。若脚本与本文不一致，以脚本为准并反馈修订。

## 1. 审计覆盖哪些 claim

| claim 类型 | 来源字段 | strength | 自动移除？ |
|---|---|---|---|
| `summary_card.research_question / method / dataset / contributions / limitations` | `summary_card.<field>` + `provenance_map.<field>` | medium | 否，只标记 |
| `summary_card.key_results` | `summary_card.key_results[i]` + `provenance_map.key_results[i]`（或共享 dict） | strong | 是 |
| `deep_dive.original_excerpts` | `deep_dive_answers[].original_excerpts[]` 的 `text/page/section` | strong | 是 |
| `connection_points.evidence_pages` | `connection_points[].evidence_pages[]` | weak | 否（只验页码合法） |
| `comparison.table.<dimension>` | `comparison.table[].rows[label]` 的 `content/provenance`（`—`/空跳过） | strong | 是（单元格置 —） |
| `comparison.cross_paper_answer` | `cross_paper_answer.per_paper_evidence[label][]` 的 `excerpt/text/page/section` | strong | 是（删该证据项） |

**不进入审计的字段**（分析或派生内容，不是“事实 claim”）：
- `method_formula`、`one_line_plain`、`recommended_questions`、`tldr`：派生摘要/建议，不逐字匹配；但事实仍应与摘要卡一致。
- `differences_narrative`、`synthesis_block`、`key_takeaways_for_user_direction`：综合分析与判断；其引用页码（`cite` / `evidence_pages`）供读者核对，不做 n-gram 校验；分析结论的证据应体现在对比表/摘录中。
- `peer_review`：审稿式分析，非事实抽取。
- `references`：启发式抽取的定位线索，不核实题录真伪；引用参考文献前请用户自行核对。

**weak** 只检查 `evidence_pages` 是否为合法整数页（1..total_pages）；未分页时不做页码判断。它不计入 n-gram 分布，也不决定降级。

## 2. 文本归一化与 token

1. Unicode NFKC，转小写。
2. 断词连字符拼接：字母数字之间的 `-` 后无论是否换行都去掉（`self-instruct → selfinstruct`，`representa-\ntion → representation`）。因此 `GPT-3` 归一化为 `gpt3`，`ROUGE-L` 为 `rougel`；claim 与原文按同一规则处理。
3. 非字母数字/下划线/汉字的字符视为分隔符（标点、括号、￥、%、&、— 等）。
4. 英文/数字按空白成 token；连续汉字按单字成 token（中英相邻自动切开）。
5. 对 token 序列生成 3-gram 与 5-gram 集合。claim 太短（<n 个 token）时该 n-gram 集合为空，命中率记 0，由短句覆盖/number/name 锚点兜底。

页级/全文级匹配值：
- `5gram_hit_ratio = |claim_5grams ∩ ctx_5grams| / |claim_5grams|`（0–1）
- `3gram_hit_ratio` 同理
- `token_containment = |claim 去重 token 中出现在 ctx 的比例|`（词袋，不看顺序）
- 数字/专名只做**集合存在性**：claim 中出现的每个数字/强专名是否都在 ctx 中出现；不在 → 缺失列表（`numbers_missing` / `names_missing`）。

## 3. 数字与专名锚点

**数字**（最硬的事实信号）：
- 正则提取 `\d+(?:[.,]\d+)*`，可选紧跟 `k/m/b` 后缀（不区分大小写）；百分号 `%` 不计入（`43%` 与 `43` 都记 `43`）；千分位逗号去掉（`1,000 → 1000`）；`52K → 52k`，`65B → 65b`。
- `GPT-3` 会同时贡献数字 `3` 与专名 `GPT-3`；`Section 3.2` 贡献 `3.2`。所以 page 上若没有 `3`（正文/标题/表格数字都没有）而 claim 写了 `GPT-3`，会报 `numbers_missing=["3"]`——这是真实的“该页没出现 GPT-3”。
- 数字缺失 → 无论文本多像，都判高风险的强信号；数字齐全 ≠ 结论正确，但数字不对一定有问题。

**强专名**（只收字面可定位的专名，避免普通句首词误伤）：
- 全大写缩写（长度≥2）：`GPT`、`BERT`、`LSTM`、`LLM`、`ROUGE-L`、`CIFAR-10`、`GPT-4`；
- 驼峰/内部大写：`Self-Instruct`、`LLaMA`、`RoBERTa`、`OpenAI`、`SuperNI`、`ImageNet`、`SQuAD`；
- 字母+数字型号：`T5`、`GPT-3`、`LLaMA-2`、`ResNet-50`。
- 不收：`Transformer`、`The`、`Large`、`self-generated`（全小写）等普通词。因此“Transformer 架构”本身不提供锚点——请保留页面上真实出现的术语/数字。
- 审计输出里的 `names_matched` / `names_missing` 是归一化后的小写形式（如 `gpt3`、`rougel`、`selfinstruct`），不是原文大小写；这是为了与断词/连字符归一保持一致。

**跨语言（中文 claim 对英文论文）**：
- 判定：claim 含 CJK 且全文 CJK 比例 <20%（英文论文）。
- 中文 token 与英文原文 3/5-gram 天然无法匹配，**不能因此当幻觉**；用数字 + 强专名锚点定位。
- 全文置信度修正：数字与专名全部命中时，锚点数 `anchors_matched = numbers_matched + names_matched`，≥2 → 至少 `medium`；=1 且原为 `failed` → `low`。有任何数字缺失或专名缺失 → 不提升。
- 页级判定见下节：数字缺失直接判 `"page_supported": false`（编造数字/错页）；数字齐全但专名缺失或没有锚点 → `"page_supported": null`（无法确认，不判错页）；数字与专名全在本页 → `"page_supported": true` + `page_evidence_kind: "anchors"`。

## 4. 全文置信度（ngram_match_confidence）

| 等级 | 条件 |
|---|---|
| `high` | `5gram_hit_ratio ≥ 0.6` 且无数字缺失 且无专名缺失 |
| `medium` | （`5gram_hit_ratio ≥ 0.3` 或 `3gram_hit_ratio ≥ 0.7`）且无数字缺失；或跨语言修正到 medium |
| `low` | `3gram_hit_ratio ≥ 0.4`；或跨语言 1 个锚点修正 |
| `failed` | 其余 |

- 审计覆盖全文：错页 claim 若原文全文确有该句，置信度仍可能是 `high`，但 `page_supported=false` → risk 高、被移除/标记。**看 risk 与 page_supported，不要只看 confidence。**
- 中文意译多落在 `failed`；若锚点齐全并定位到页，仍可能 `low/medium`，风险可以低。若既无意译匹配又无锚点 → `failed`，风险中（非高）。

## 5. 页级证据（page_supported）

对已分页文档（`meta.paginated=true`）且 claim 给了整数 page：
1. page 不在 `1..total_pages` → `page_in_range=false`, `page_supported=false`（risk 高）。
2. 取该页上下文（该页 blocks + 首页码在此页的 chapter 标题），重算 claim 的 5/3-gram、containment、数字/专名是否缺失。
3. 判定顺序：
   - **text_supported**：页内 5-gram 命中率 ≥ 0.45，或页内 3-gram 命中率 ≥ 0.75，或短句兜底（claim token ≤8 且 containment ≥0.8 且页内无数字/专名缺失）→ `page_supported=true`, `kind="text"`。
   - 否则若 **anchor_supported**（claim 至少有一个数字/专名锚点，且页内无任何缺失）→ `page_supported=true`, `kind="anchors"`。
   - 否则若 **跨语言** 且页内数字无缺失 → `page_supported=null`（例如把 Large Language Models 简写成 LLM，锚点对不上但数字没矛盾；也可能只是无锚点）。
   - 否则 → `page_supported=false`。
4. `found_pages`：当 `page_supported is not true` 时回查其余页（最多列 8 页）：
   - 非跨语言：另一页 5-gram ≥0.5 或 3-gram ≥0.8，或短句（≤8 token、containment ≥0.8、无数字缺失）；
   - 跨语言：claim 带数字且另一页数字/专名全命中且无缺失。
   用于区分“页码写错”（found_pages 非空）与“原文没有/被改写”（空）。
5. 未分页输入（pasted_text / DOCX）：**page 必须为空**。若 claim 写了任何 page（`3` / `"p.3"` 等），即使数值看似合法也视为编造页码：`page_in_range=false`、`page_supported=false` → high（strong removed / medium flagged，reason `page_invalid_for_unpaginated`；weak 记 `weak_page_invalid`）。若 page 为空 → 不做页级判定，`page_supported=null`，只看全文置信度。

## 6. 风险判定与动作

`hallucination_risk` ∈ `low / medium / high`；`action_taken` ∈ `kept / flagged / removed`。

**weak（仅证据页）**：page 越界或未分页输入仍给出证据页 → high + flagged（reason `weak_page_invalid`）；否则 low + kept。

**未分页输入（先查 page 是否为空，再按全文置信度）**：
| 条件 | risk | reason | 动作 |
|---|---|---|---|
| claim 给了 page（非空） | high | `page_invalid_for_unpaginated` | strong removed / medium flagged |
| page 为空 + confidence high / medium | low（section 不存在则 medium） | `ok` | kept / flagged |
| page 为空 + confidence low | medium | `paraphrase_needs_review` | flagged |
| page 为空 + confidence failed | high | `text_mismatch` | strong removed；medium flagged |

**已分页输入**（按顺序判断）：

| 条件 | risk | reason | 动作 |
|---|---|---|---|
| page 非法类型或越界 | high | `page_out_of_range` | strong removed / medium flagged |
| 没给 page（`claimed_page is None`） | strong: high；medium: medium | `page_missing` | strong removed / medium flagged |
| `page_supported=false` 且 `found_pages` 非空 | high | `page_mismatch` | strong removed / medium flagged |
| `page_supported=false` 且 `found_pages` 空 | high | `text_mismatch` | strong removed / medium flagged |
| `page_supported=null`（无锚点/专名缺） | strong: high；medium: medium | `unanchored_strong_claim` / `unanchored_claim` | strong removed / medium flagged |
| supported=true, kind=text，confidence high/medium | low（section 不存在则 medium） | `ok` | kept / flagged |
| supported=true, kind=text，confidence low/failed | 若数字/专名有缺失 → medium（`anchor_mismatch`）；否则 low（section 不存在则 medium） | `ok` / `anchor_mismatch` | kept / flagged |
| supported=true, kind=anchors，跨语言 | section 合法且锚点 ≥2 且无缺失 → low；否则 medium | `ok` / `anchors_only` | kept / flagged |
| supported=true, kind=anchors，非跨语言（英文意译只有锚点命中） | medium | `anchors_only` | flagged |

**自动移除只在 `strength=strong` 且 `risk=high` 时发生**；`medium`/`weak` 即使 risk=high 也只进 `flagged_for_user_review`。这样不会因为中文摘要没有锚点就删掉正确内容，但会把它列为待核对。

## 7. --in-place 具体行为

- `key_results`：删除对应下标的项；若 `provenance_map.key_results` 是与原数组同长的列表，同步删除同下标；若是共享 dict 则保持。
- `original_excerpts`：删除对应下标的摘录（保留 answer 文本；若全空，报告会提示无原文片段）。
- `comparison.table` 单元格：`content="—"`、`provenance={}`、`removed=true`、`removed_reason=...`（保留行列结构，报告显示“已移除”）。
- `cross_paper_answer.per_paper_evidence[label]`：删除对应证据项。
- 写回 `result.meta.confidence_degraded` 与 `result.provenance_summary`；不改动其它字段。
- 不加 `--in-place` 时 result.json 不被修改，只写 audit JSON；此时可加 `--fail-on-high` 让退出码为 2（有 removed 或 risk=high），适合流水线阻断。

## 8. confidence_degraded（整篇置信度降级）

按顺序取第一个命中的原因：
1. `claims_removed`：`removed_claims` 非空（有 strong claim 被移除）。
2. `page_evidence_insufficient`：有分页 claim（`page_evidence.required > 0`）且 `grounded_ratio < 0.60`。
3. `failed_count_exceeds`：`failed ≥ 3` 且 `failed / 计分总数 > 0.40`。

注意：
- `page_evidence.required` = 已分页文档里的 strong+medium claim 数；`grounded` = `page_supported=true` 的条数；另有 `mismatch`（false）、`missing`（无 page）、`invalid`（越界/非法）、`unknown`（null，多因无锚点）。
- **upstream 的 `high_ratio < 0.6` 不再单独触发降级**：中文改写论文的 high 天然少；我们以“页码证据覆盖”与“是否移除/多条失败”为准。`high_ratio` 仍会输出供参考。
- `stats` 只统计已计分 claim（strong + medium），不含 weak；`removed_claims_count` 是本次移除条数。
- `is_degraded=true` 意味着：报告顶部显示红色降级 banner（原因 + 页码证据覆盖 + 建议），对话也必须说明。修复后重跑，若不再命中任何原因则写回 `is_degraded=false`（旧 banner 会消失）。

## 9. audit JSON 字段速查

```json
{
  "audit_version": "2.0.0",
  "audit_timestamp": "2026-12-24T11:00:00+00:00",
  "total_claims_checked": 29,
  "breakdown": {"strong_checked": 16, "medium_checked": 10, "weak_skipped": 3},
  "match_distribution": {"high": 13, "medium": 9, "low": 1, "failed": 3},
  "risk_distribution": {"low": 21, "medium": 0, "high": 8},
  "page_evidence": {"required": 26, "grounded": 19, "mismatch": 6, "missing": 1, "invalid": 0, "unknown": 0, "grounded_ratio": 0.7308},
  "claims": [
    {
      "id": "c-007", "claim_type": "summary_card.key_results", "paper_label": "self-instruct",
      "claim_text": "Fabricated claim achieves 99.9 accuracy on ImageNet.",
      "claimed_location": {"page": 3, "section": "4 Experiments"},
      "strength": "strong", "ngram_match_confidence": "failed",
      "match_details": {
        "5gram_hit_ratio": 0.0, "3gram_hit_ratio": 0.0, "token_containment": 0.2,
        "numbers_matched": [], "numbers_missing": ["99.9"],
        "names_matched": [], "names_missing": ["imagenet"],
        "cross_language_paraphrase": false,
        "page_valid": true, "page_supported": false, "page_evidence_kind": null,
        "page_5gram_hit_ratio": 0.0, "page_3gram_hit_ratio": 0.0, "page_containment": 0.2,
        "page_numbers_missing": ["99.9"], "page_names_missing": ["imagenet"],
        "found_pages": [], "section_valid": true
      },
      "hallucination_risk": "high", "action_taken": "removed", "reason": "text_mismatch"
    }
  ],
  "removed_claims": [{"claim_id": "c-007", "claim_type": "summary_card.key_results", "paper_label": "self-instruct", "reason": "text_mismatch", "loc": {"page": 3, "section": "4 Experiments"}, "locator": {"kind": "key_result", "paper_pos": 0, "item_index": 2}, "claim_text": "..."}],
  "flagged_for_user_review": [{"claim_id": "c-015", "claim_type": "connection_points.evidence_pages", "paper_label": "self-instruct", "risk": "high", "reason": "weak_page_invalid"}],
  "confidence_degraded": {"is_degraded": true, "reason": "claims_removed", "stats": {"high": 13, "medium": 9, "low": 1, "failed": 3, "total": 26}, "high_ratio": 0.5, "failed_ratio": 0.1154, "threshold": 0.6, "page_grounded_ratio": 0.7308, "removed_claims_count": 7, "advice_zh": "..."}
}
```

（示例中的命中/缺失列表仅示意格式；实际以脚本输出为准。）

- `claims[].reason` 速查：`ok`、`page_mismatch`、`text_mismatch`、`page_missing`、`page_out_of_range`、`page_invalid_for_unpaginated`、`unanchored_strong_claim`、`unanchored_claim`、`anchors_only`、`anchor_mismatch`、`paraphrase_needs_review`、`weak_page_invalid`、`no_paper_index`。
- `no_paper_index`：`--papers` 数量/顺序与 `result.papers` 对不上（或 compare 单元格 label 找不到对应论文）。strong 会被移除；先修顺序/数量再跑。
- `match_details.found_pages` 只在 `page_supported is not true` 时计算，最多 8 页。
- `--in-place` 同时写 `result.provenance_summary`：`total_claims`、`scored_claims`、`with_page_citation`、`ngram_match`、`hallucination_risk_flags`、`risk_distribution`、`page_required`、`page_grounded`、`page_mismatch`、`page_missing`、`page_invalid`、`page_unknown`、`page_grounded_ratio`、`removed_claims`、`flagged_for_review`、`confidence_degraded`。报告只读这份 summary，不直接读 audit。

## 10. 审计不能证明什么（向用户诚实披露）

- **语义真伪**：n-gram/锚点只能证明“字面在原文出现过/数字与专名对得上”，不能证明你的推论合理或作者结论正确。
- **图表数值**：PDF 文本层没有的图中数字无法核对；不要把看图估读的数字写成 key_result 原文。
- **等价改写**：英文意译（非逐字）会被判 failed/low；中文改写靠锚点，可能 flagged。遇到合理改写：保留原句/关键术语在 claim 里，或接受“需人工核对”的标记。
- **参考文献真伪**：`references` 是启发式；不校验 DOI/作者/年份真伪。
- **PDF 物理页序**：`page` 是解析出的 PDF 第 N 页（从 1 开始，含封面/附录页）；若阅读器显示的页码不同，以 PDF 物理页为准并在报告中说明。扫描混合页/空页无法核对。
- **跨语言数字习惯**：`1,000` 归一为 `1000`；中文“一万”不会匹配 `10,000`；避免在 claim 中使用原文没有的数字表示法。
- **审计不到的分析**：differences_narrative、synthesis_block、peer_review 是分析；其事实依据应体现在已审计的摘录/表格中，读者仍需自行判断。

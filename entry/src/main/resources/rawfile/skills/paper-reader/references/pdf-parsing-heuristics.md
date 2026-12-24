# PDF / DOCX 解析机制与局限（parse_pdf.py）

`parse_pdf.py` 只做确定性文本抽取与启发式切分，不调用 LLM、不联网。它的输出是**页码证据链的地基**：页码来自 PDF 页序，章节/段落/题注/References 都是启发式，展示用但不保证完美。所有阈值/正则见脚本。

## 1. 三种输入

| 类型 | 依赖 | 页码 | 说明 |
|---|---|---|---|
| `.pdf` | `pypdf`（纯 Python，随包） | 有：1..N（PDF 物理页序） | 文本层抽取；全无文本 → exit 3 拒绝（不 OCR） |
| `.docx` | `python-docx`（随包） | 无：`page=null`，`paginated=false` | 段落拼为块，按标题启发式切章节；不伪造页 |
| 粘贴文本 | 无 | 无：`page=null`，`paginated=false` | `--text -` / `--text-file`；<50 字符拒绝；无分页信息 |

退出码：0 成功；1 参数/文件/解析异常；2 PDF 加密；3 无文本层（图像/扫描）；4 缺依赖库。

## 2. PDF 抽取流程

1. `PdfReader(path)`；检查 `is_encrypted`，尝试空密码解密，失败 → exit 2。
2. 逐页 `page.extract_text()`；某页为空时尝试 `extract_text(extraction_mode="layout")`（部分多栏/表格更可读）。仍为空则留空，并在 `meta.empty_pages` 记录。
3. 所有页都非空？否则 exit 3。**不做 OCR**：扫描件/纯图 PDF 请用户提供文本层 PDF 或粘贴文本。
4. 逐页去行首尾空白；处理断词连字符：英文行尾 `-` + 下一行小写开头 → 拼成一个词（`representa-` + `tion` → `representation`）。
5. 空白行只作为段落边界；pypdf 常常不输出空行 → 整页/整节常成为一个 block（这没问题，n-gram/锚点仍按整块+整页匹配；章节标题会切 block）。
6. 题注扫描：整行以 `Figure/Fig./图 + 数字` 或 `Table/表 + 数字` 开头 → 记入 `figures_and_tables`（type/id/page/caption），但**题注文本仍保留在 blocks 中**（图注里的数字可被检索到，许多结果数字只在题注/表格标题里）。
7. 元数据启发式（仅展示，不作引用依据）：
   - title：首页前几行中第一个 4–240 字、非 Abstract/arXiv/DOI 开头的行；
   - authors：前两页 1–5 行中含「首字母大写 单词 + 空格 + 首字母大写 单词」的行，按逗号/and/& 切分，去符号/数字；不保证准确；
   - year：前两页第一个 19xx/20xx 四位数（可能来自版权/引用年份）；
   - abstract：前两页 `abstract` 到 `introduction` 之间截 1800 字；
   - arxiv_id：`arXiv:XXXX.XXXXX`。
   这些字段**可能为空/错**；result 里照实复制，不据此判断论文年份/作者；需要可靠元数据时让用户确认或联网核实。
8. `pages` 摘要：`[{page, chars, blocks, empty}]` 便于定位空页/异常页。

## 3. 章节标题启发式（is_section_title）

- 整行（去空白后）等于已知关键词（大小写不敏感）：`Abstract`、`Introduction`、`Related Work`、`Background`、`Preliminaries`、`Method(s)`、`Approach`、`Methodology`、`Experiments`、`Experimental Setup`、`Evaluation`、`Results`、`Analysis`、`Ablation Study`、`Discussion`、`Conclusion(s)`、`Limitations`、`Future Work`、`References`、`Bibliography`、`Works Cited`、`Appendix/Appendices`、`Proofs`、`Acknowledg(e)ments`、`Ethics Statement`、`Reproducibility Statement`、`参考文献` 等；
- 编号开头：`1` / `3.2` / `3.2.1` / `A.` / `一、` + 空格 + 标题；且：
  - 标题首字母大写（或中文）；不能以小写开头；
  - 不含多句（`.!?;` + 空格 + 后文）；不以句末标点结尾；标题词数 ≤14；
  - 字母编号（`A.`/`B.`）仅接受关键词标题，或纯标题式短语（不含数字/逗号/分号），避免把参考文献条目当章节；
  - 中文数字编号直接接受。
- 标题行**不进入 blocks**，但 `sections[]` 记录 `id/title/first_page/last_page`；审计时章节标题也加入全文/该页文本索引（便于数字/专名锚定）。
- 标题被 pypdf 合并进正文（如 "`1 Introduction Large language models...`"）时可能识别失败 → 整段落到 `Unknown` 或上一节；此时 claim 的 section 可写实际解析到的上级/Unknown，或只用 page；**不要写一个 parsed JSON 中不存在的 section**（section_valid 会 false → risk 升为 medium）。

## 4. blocks 与页码

- block 字段：`block_id`（b-0001…）、`page`（PDF 页序；未分页为 null）、`section_id`、`section_title`、`text`。
- 切块规则：空行断块；识别为章节标题时 flush 当前块并开新节；页末 flush。块通常为“某页某节的一段/整节文本”，对按页引用友好。
- 首页标题/作者信息在第一个章节标题之前归 `section_title="Unknown"`、`section_id="s-unknown"`（或整篇无章节时归 `Document` / s-0）。
- 图表 caption 不会单独成 block；如果表格内容不在文本层（很多 PDF 的表格是线/图/嵌入图），你可能只能在题注里看到“Table 1: …”而没有单元格数字 → 不要编造表格里的数值；需要时 `pdf_to_images` + `view_image` 目视核对并在对话/警告中说明。
- 双栏 PDF：pypdf 纯文本抽取可能按行交错两栏（左栏一行、右栏一行），n-gram 仍可能命中但语义顺序乱；章节标题可能被拆断。**不要凭乱序文本重排成“原文逐字引句”**：优先挑能读通的句子做摘录；乱码严重时标 warning `DOUBLE_COLUMN_EXTRACTION` 并提示用户核对，必要时缩小到 Abstract/结论等单栏区。
- 公式/符号：pypdf 对数学字体可能输出乱码/丢字；不要把乱码当原文逐字摘录；无法确认公式时在 answer 里说明并忽略公式 claim。

## 5. References 启发式（定位线索，非题录）

- 找到标题匹配 `References/Bibliography/Works Cited/参考文献` 的 section；取该节 blocks 按行切。
- 编号模式 `[N]` / `(N)` / `N.` / `N)` 开新条目；无编号时首行若含年份+大写姓名+标点 → 作为第 1 条；后续行并入当前条。
- 每条输出 `idx/raw/page/year`（year 取括号或独立四位数 1900–2100）；无法完整解析 → `extracted:false` + `extraction_notes` 说明。
- 不保证编号连续、作者/标题正确、跨行拼接正确；**不要**据此写“该论文引用了 X（年份）”；只用于帮用户快速定位原文 References 页。重复/错误不阻塞主流程。

## 6. 已知局限与排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| exit 3（无文本层） | 扫描件、纯图 PDF、全部页图片 | 不做 OCR；请用户提供文本层 PDF / 粘贴关键段落；或让用户先 OCR 后再给 PDF |
| 部分页空（`empty_pages`） | 混合 PDF（图页/空白页） | 可以继续；这些页无法核对，结论别只依赖它们；告知用户 |
| 标题识别漏/错 | 标题与正文同行、特殊字号、非标准命名 | 依赖 page 做 provenance；section 写 parsed 里相近的真实标题或只写 page；不要编小节号 |
| 页码与读者看到的不同 | PDF 有封面/罗马数字页码/附录偏移 | `page` 是 PDF 物理第 N 页；在报告/回答里说明“按 PDF 页序”；勿混用印刷页码 |
| 数字粘连/缺失 | 连字、负号、上标、公式字体 | 以 `blocks` 文本为准；找不到的数值不要写进 key_results；可用 `search_pdf`/目视核对但不要猜 |
| 双栏串行 | 多栏排版 | 见 §4；必要时 warning + 人工核对 |
| 章节标题导致整页成一个大 block | pypdf 无空行 | 正常；用 `run_python` 按 section/页读文本；写 claim 时直接比对 block 文本 |
| DOCX 页码 | 无固定页码 | `page=null`、只写 section；报告显示“未分页” |
| 缓存读到旧内容 | 同路径 PDF 被替换但缓存未更新 | `--cache --force`？parse_pdf 无 force，删 `.paper-reader-cache/parse/<stem>-<hash>.json` 或省略 `--read-cache` 重新解析 |
| 解析很慢/内存 | 超大 PDF（书/数百页） | 本技能面向论文；>50 页提示非速读场景，建议拆分/选章节；不一次加载过多 |

## 7. 缓存（工作区内）

- `--cache`：写 `.paper-reader-cache/parse/<stem>-<sha1前8>.json`（可用 `--cache-dir` 改根目录）；同 input 路径重复解析可命中。
- `--read-cache`：若缓存存在直接输出缓存内容（不重新解析）；配合 `--out` 可复制到指定路径；命中会在 stderr 提示 `cache hit`。
- 缓存是同一工作区内的相对路径；不写 home；不缓存粘贴文本（源不同不应混用）；追问场景复用 parsed JSON 或 `--read-cache`。
- 缓存/解析 JSON 可能含论文全文；不要把它复制到用户未授权的位置；任务结束可按需保留供多轮追问。

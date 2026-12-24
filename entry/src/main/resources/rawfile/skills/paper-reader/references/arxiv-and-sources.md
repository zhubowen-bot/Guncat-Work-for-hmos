# arXiv 链接、TeX 源码与来源降级（arxiv-and-sources）

本技能默认只读用户给的本地文件或粘贴文本。**用户给了 arXiv 链接/ID 时**，可以用真实可用的联网工具获取论文；任何联网失败都要可降级、可解释，不编造论文内容。

## 1. 默认路径：arXiv → PDF → parse_pdf（页码 provenance 必走）

1. 从 URL/ID 归一出 arXiv ID：`https://arxiv.org/abs/2401.12345v2`、`https://arxiv.org/pdf/2401.12345.pdf`、`arXiv:2401.12345`、`2401.12345` → `2401.12345`（版本号保留与否见下）。
2. 用环境提供的下载工具把 PDF 存到工作区：
   - 优先 `download_file`（若可用）下载 `https://arxiv.org/pdf/<id>` 到 `paper-reader-output/<run>/downloads/<id>.pdf` 或 `papers/<slug>.pdf`；`web_fetch` 适合读 abs 页/元数据，不适合二进制 PDF（按工具能力选择）。
   - 下载失败（网络不可达/超时/403/返回 HTML）→ 不要重试到失控；告知用户并请其上传 PDF，或直接用已有本地 PDF；**没有 PDF 就不做带页码的阅读**。
   - 需要核对标题/作者/年份时，可联网搜索（服务端优先，本机 `local_web_search` 兜底）或 `web_fetch` 打开 `https://arxiv.org/abs/<id>`；核实到的年份/标题可写入 `warnings` 说明，但不要据此编造页码。
3. 用 `parse_pdf.py --input <pdf> --label <slug> --out papers/<slug>.json --pretty` 解析；后续完全按 SKILL 走。**页码证据来自这份 PDF**。

> 工具名以当前环境实际提供的为准：联网搜索（服务端优先，本机 `local_web_search` 兜底）/ `web_fetch` / `download_file`。不要假设某个搜索/下载工具一定存在；不可用就请用户提供文件。

## 2. 可选路径：TeX 源码（精确读公式/证明/符号）

用途：PDF 的公式/符号/表格抽取常乱码，TeX 源码可精确读到 `\begin{equation}`、宏定义、附录证明。**TeX 没有页码**：不能拿 TeX 行号/节号当 page；页码仍来自同一篇论文的 PDF 经 `parse_pdf.py` 解析。若没有 PDF，只做“不带页码的文本阅读”，在对话里说明无法给页码。

### 方式 A：脚本直接联网（仅在 arxiv.org 可达时）

```bash
python3 .skills/paper-reader/scripts/fetch_arxiv_tex.py 2401.12345
# 输出 JSON：{arxiv_id, entry_tex, pdf_path, cache_dir, manifest, stats}
# 默认缓存到工作区 .paper-reader-cache/arxiv/<id>/
# 同时下载 e-print 源码与 PDF（PDF 失败非致命，但后续页码证据需另外提供 PDF）
```

- 支持 `https://arxiv.org/abs/<id>`、`/pdf/<id>`、`/src/<id>`、`/e-print/<id>`、旧格式 `cs/0601001`；
- `--no-pdf` 跳过 PDF；`--force` 忽略缓存重下；`--cache-dir` 改缓存根；
- 输出缓存：`src.tar.gz`、`unpacked/`（源码树）、`source.pdf`、`manifest.json`（`entry_tex`/`pdf_path`/`stats.total_tex_lines`）。`entry_tex` 是含 `\documentclass` 的主文件（优先 `main.tex/paper.tex/article.tex/ms.tex/manuscript.tex`，否则按最短 preamble 选）。
- 网络失败/404/超时会在 stderr 输出 JSON 错误并退出 1 → 走 §3 降级；不要重复狂试（脚本内置 1.5s 间隔与 60MB 上限）。

### 方式 B：先用 `download_file` 下载源码包，再离线解包（推荐，网络工具不可控时）

1. `download_file` 下载 `https://arxiv.org/e-print/<id>`（或 `https://arxiv.org/src/<id>`）保存为 `paper-reader-output/<run>/downloads/<id>-src.tar.gz`（也支持单文件 `.tex.gz`）。
2. 运行：

   ```bash
   python3 .skills/paper-reader/scripts/fetch_arxiv_tex.py \
     --from-tar paper-reader-output/<run>/downloads/2401.12345-src.tar.gz \
     --arxiv-id 2401.12345 --pdf paper-reader-output/<run>/downloads/2401.12345.pdf
   ```

   输出 `entry_tex` 指向 `.paper-reader-cache/arxiv/<id>/unpacked/...`；`--pdf` 可选（已有 PDF 时一并放进缓存，便于 parse）。
3. 用 `read_file`/`grep`/`run_python` 读 `entry_tex` 及其 `\input` 的子文件（公式/证明/超参/附录细节）；把读到的**公式只用于解释机制**，写进 result 时仍用 PDF 页码指回对应页（公式在原论文中的页码通常可在 PDF 文本层看到或 nearby 段落确定；不确定就写 section，不写编造页码）。

### 安全与缓存

- `safe_extract_source` 拒绝 `..` 路径穿越、绝对路径、符号链接/硬链接/设备文件；单成员 >60MB 拒绝；只写入 `.paper-reader-cache/arxiv/<id>/unpacked/`；
- 缓存路径在工作区内；不写 home/系统目录；同一 ID 重复使用可复用缓存（`--force` 重下）；
- TeX 源码可能含 `\input{/etc/passwd}` 之类内容：`count_tex_lines` 只解析源码树内文件，不跟随树外路径；模型读 TeX 时只读缓存目录内文件，不执行任何 LaTeX 命令/脚本。

## 3. 降级顺序

| 情况 | 处理 |
|---|---|
| 用户给的是 arXiv 链接，但下载工具不可用/失败 | 请用户上传 PDF（或粘贴文本）；说明无法联网获取；不编内容 |
| 已拿到 PDF，TeX 获取失败 | 正常走 PDF 路径；公式可能乱码时标注限制，不猜 |
| 只有 TeX，没有 PDF | 可读源码回答机制/公式问题，但**不能给页码**；在对话里说明，result 里 `paginated=false`、`page=null`（用 section 定位）或等用户补 PDF 后再产出带页码的 result |
| arXiv 返回的是 HTML 错误页/登录页 | 不当作 PDF 解析；提示下载失败并询问用户提供文件 |
| 用户给的是 ACL Anthology/OpenReview/个人主页/博客等普通网页 | 本技能不做通用网页抓取；请用户自行下载 PDF 后喂入，或仅用 `web_fetch` 读取元数据/摘要作背景（不得把网页摘要当论文原文摘录/页码依据） |

## 4. 元数据核实建议（不强制）

- `parse_pdf.py` 的 title/authors/year 是启发式；arXiv 场景可在 `download_file`/`web_fetch` abs 页时顺手核对标题、作者、首次提交年（arXiv v1）与版本；把“年份/标题已从 abs 页核实”或“未核实”写进对话/`warnings`。
- 年份口径：首次公开年（arXiv v1）或正式发表年要统一说明；不确定就留 `null`，不猜。
- 不因“arXiv 上有”就自动引用；References 的题录需用户核对。

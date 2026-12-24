# 报告管线使用指南（装配、引用编号、校验与测算）

技能自带五个纯 Python 脚本（`scripts/`），全部只用标准库、不联网、不写工作区外、UTF-8 输出、支持 `--help` 与 `--json`（market_math / 管线脚本）；运行前先释放技能资源：

```text
extract_skill_assets("industry-research")  →  .skills/industry-research/scripts/
```

之后在**任务工作目录**用 `shell` 或 `run_python` 执行（命令中脚本路径用 `.skills/industry-research/scripts/…`）。脚本不会生成 `__pycache__`（入口已设置 dont_write_bytecode）。

## 1. 推荐的完整模式流程

```bash
# ① 在任务工作目录写六个分片（顺序见 report-blueprint）
#    parts/01-executive-summary.md … parts/06-commercialization-risk-refs.md

# ② 按需复算/记录测算（示例）
python3 .skills/industry-research/scripts/market_math.py cagr --start 420 --end 961 --years 5 --json
python3 .skills/industry-research/scripts/market_math.py scenarios --base 420 --years 5 --rates "乐观=25%,中性=18%,悲观=8%"

# ③ 分片阶段检查（任选，定位问题用）
python3 .skills/industry-research/scripts/validate_report.py --stage part --file parts/02-industry-definition-scale.md
python3 .skills/industry-research/scripts/validate_report.py --stage stage --parts-dir parts --strict

# ④ 装配并自动重排引用编号
python3 .skills/industry-research/scripts/assemble_report.py --parts-dir parts --output output/report.md

# ⑤ 整篇校验（交付闸门）
python3 .skills/industry-research/scripts/validate_report.py --stage final --file output/report.md --strict

# ⑥ 可选：单独检查/重排引用；或只拼接不重排
python3 .skills/industry-research/scripts/renumber_references.py --file output/report.md --check --json
python3 .skills/industry-research/scripts/renumber_references.py --file output/report.md
python3 .skills/industry-research/scripts/assemble_report.py --parts-dir parts --output output/report.md --no-renumber
```

- 默认路径：`--parts-dir parts`、`--output output/report.md`。脚本的写操作（assemble 输出、renumber 改写）会检查目标在当前工作目录内；不写工作区外。
- 六批按文件名排序拼接（01→06）；不要用其它排序；parts 目录只放六个固定文件（validate --stage stage 会拒绝多余 Markdown）。
- 装配输出后再改 `output/report.md` 会导致与 parts 不一致（下次装配被覆盖）；应改 parts 源文件后重新装配。只改 output 的临时修补须重跑 final 校验，并注意下次装配会丢失。

## 2. 各脚本行为与退出码

### 2.1 assemble_report.py
- 读 `--parts-dir` 下所有 `*.md`（升序）；拒绝空分片、无分片、输出与分片重合、输出越出工作区；
- 以空行拼接并去尾空白、补末尾换行，写 UTF-8；
- 默认调用 renumber_references：
  - 已按首现顺序：不改动，打印提示；
  - 首现乱序：重写 `[n]` 与参考文献顺序并规范相邻多引（保留免责声明原文与分隔线）；
  - 引用/参考文献不一致（缺条目、未被引用、编号重复/不可解析）：**保留已生成报告原文、不改引用**，stderr 打印警告并提示用 validate 拦截；退出码仍 0（报告已生成）。
- 参数：`--parts-dir` `--output` `--no-renumber` `--json`。退出码：0 生成成功；1 失败（无分片/读写/输出越界等）。
- `--json` 输出如 `{"ok": true, "output": "...", "parts": [...], "bytes": ..., "renumber": "renumbered|ordered|skipped|not_requested", "sources": N, "warning": ""}`。

### 2.2 renumber_references.py
- 输入报告须含 `## 参考文献` 与正文 `[n]`；解析正文引用首现顺序 → 旧号到新号映射 → 重写正文（跳过代码块/行内代码中的示例 `[n]`，不改 Markdown 链接/图片）→ 相邻多引升序去重 → 按新号重排参考文献 → 保留免责声明与原 `---` 分隔。
- 双向校验：正文引用的编号必须在参考文献存在；参考文献条目必须都被正文引用；重复编号/参考文献区无法归属的文本 → 报错且**不改写文件**。
- `--check`：只检查不改写；已有序退出 0，需要重排/不一致退出 1（可用于 CI/交付前）；`--json` 输出 `{"ok":..., "file":..., "sources":N, "ordered":bool, "changed":bool, "check":bool}`。
- 默认运行：需要重排时改写并退出 0；已有序不改动退出 0；错误退出 1。
- 注意：引用样式仅支持 `[n]` 数字引用（不支持脚注/上标 HTML/`[S1]` 字母编号——行业报告统一用数字）。正文若含 `[n](url)` 会被当作 Markdown 链接不视为引用；不要用 `[1]` 引用 markdown 链接文本。代码块内示例不受影响。

### 2.3 validate_report.py（真正的校验，不是只读文件）
三个阶段的检查项：

| 阶段 | 检查 |
|---|---|
| `part --file` | 该片非空/UTF-8；无占位符、原始 HTML、平台词、内部流程词（warning）；若是六批文件：批 1 恰有 1 个 H1、首行 H1、含「——」建议；批 2-6 不含 H1；含对应固定 H2（批 6 依次含五、风险提示、结语、参考文献）；批 2-5 与批 6 的第五章恰有 1 个 `### 回扣主线`；批 6 含免责声明标记。 |
| `stage --parts-dir` | parts 目录恰好包含六个固定文件（缺/多报错）；逐片执行 part 检查；把六片按序在内存拼接后执行 final 全量检查（能提前发现「回扣主线之后又有小节」「跨片引用首现乱序」「参考文献/免责声明问题」等）；不写文件。 |
| `final --file` | 非空；无占位符/原始 HTML/平台词；内部流程词 warning；恰有 1 个 H1 且首行、建议含「——」；H2 恰为固定 9 章且顺序正确、无额外 H2；5 个板块各恰有 1 个 `### 回扣主线`、有实际内容（≥10 非空字符）、且其后不得再出现任何小节；至少 1 个 Markdown 表格；有 T 信号编号（warning）与乐观/中性/悲观（warning）；无「本板块要证明的子命题」；正文引用存在、首现顺序 1..N、编号连续、相邻多引升序去重；参考文献连续 1..N、与正文引用双向一致、每条尽量含 URL/文件线索（缺则 warning）；免责声明存在且与标准原文逐字一致（仅允许首尾空白差异）；建议主标题含「——」（warning）。 |
- 参数：`--stage {part,stage,final}`；`--file`；`--parts-dir`（默认 parts）；`--output`（默认 output/report.md，final 省略 --file 时使用）；`--strict`（warning 视为失败）；`--json`（stdout 纯 JSON：`{stage, valid, strict, errors:[{path,line?,message}], warnings:[...], stats:{...}}`）。
- 退出码：0 通过（strict 时须无 warning）；1 校验失败或文件读取失败；2 用法错误（如 part 未给 --file）。
- 报错定位：`errors[].path/line/message` 中文可读；修受影响处后重跑（先 stage 后 final）。不要通过删检查项、改禁用词列表或手改 output 绕过；结构/引用问题修 parts 源文件，重新装配。

### 2.4 market_math.py（可复核计算）
子命令与公式见 `market-models.md`；`--help` 列出全部；每个子命令支持 `--json`。成功输出 `{"ok": true, "command": "...", ...}`；参数/输入错误输出 `{"ok": false, "command": "...", "error": "..."}`（若 --json）并以退出码 2 结束；文本模式错误打印到 stderr。
- 输入范围校验：CAGR start>0、years>0；份额 0–1/0–100%、合计≤100%；毛利率 0–100%（支持 0.45 或 45%）；price>0、权益>0 等；详见各子命令报错。
- 输出含 `formula` 字段与关键中间量（如 raw_product、各环节 share、ROE 分解），可直接抄入正文/脚注；数字四舍五入用于展示，**报告取整规则自定并全文一致**（如金额保留 1 位小数或整数，比率保留 1-2 位小数）。脚本输出与报告数字须能对上；若手算/取整不同，说明口径。

### 2.5 report_pipeline_common.py
共享常量/纯函数（固定章节、分片名、免责声明原文、引用解析、代码块屏蔽、排序合并等），由其它脚本导入；直接运行只显示帮助，不做任务。**不要修改此文件来放宽校验**；如需适配新章节模板，应同步修改所有相关脚本、样例与文档，并按变更流程评审。

## 3. 校验摘要怎么看 / 常见报错修复

| 报错/警告 | 原因 | 修复 |
|---|---|---|
| `缺少固定章节 ## 四、趋势研判与结构性机会` | H2 标题不一致/缺章/错字（含标点） | 严格照 report-blueprint §1 的 9 个标题；改分片源文件后重新装配 |
| `出现固定骨架之外的二级标题 ## …` | 用了 H2 写附录/其他章 | 改成 ###/#### 并入对应章节；唯一 H1/9 个 H2 |
| `章节「…」末尾缺少 ### 回扣主线` | 缺回扣/标题写成 ## 或 ####/错字 | 每章末尾补 `### 回扣主线` + 2-3 句自然行文；其后不要再有新小节 |
| `回扣主线为空或过短` | 只有标题无内容 | 写 2-3 句：总结本章→印证/限定主线→联动 T 信号 |
| `正文引用首现顺序错乱` | 首次出现不是 1,2,3… | 运行 renumber_references.py 或重新 assemble_report.py；不要手调 |
| `正文引用编号不连续` / `正文引用 [n] 在参考文献中没有对应条目` | 跳号/漏条目/编号错 | 检查引用与条目；补齐或重排；脚本不一致时会拒绝改写并报具体编号 |
| `参考文献 [n] 未被正文引用` | 凑数条目或正文引用被删 | 删除未用条目，或在正文补对应引用（确保确有支撑） |
| `相邻多引应升序且去重` | 写了 [4][2]/[2][2] | 改升序去重或重跑 renumber/assemble |
| `参考文献解析失败/无法归属` | 参考文献区有空行外的散落文字、条目前缺 `[n] `、续行不属于条目 | 每条以 `[n] ` 开头；只允许条目续行；水平分割线 `---` 后不要再写参考文献文字 |
| `缺少风险提示与免责声明` / `免责声明被修改` | 免责声明缺失/改了文字/位置错/多出内容 | 原样复制 report-blueprint §3.9 全文到参考文献后，前加 `---`；不要改标点/增删句 |
| `正文未检测到任何 [n] 引用` | 没有引用或引用写成 [S1]/脚注/链接 | 报告统一用 `[n]` 紧邻数据；补来源并核对 |
| `存在占位符/未完成标记` | TODO/TBD/XXX/{{…}}/待补充 等 | 写完或改成明确信息缺口（不得保留占位符）；`{{` 用于模板占位也会被拦 |
| `疑似原始 HTML/XML 标签` | 用了 br、div、span 等 | 改 Markdown 原生换行/引用/表格；删除内联样式 |
| `平台或旧工具标记` | 残留旧平台名/旧工具名 | 改为本环境真实工具/本地文件路径；报告正文不需要提工具名 |
| `未检测到 T1/T2…（warning）` | 没写 T 信号编号 | 4.4 用 T1/T2… 并让 4.7 情景/风险引用；strict 下需消除 |
| `未检测到三情景关键词（warning）` | 缺乐观/中性/悲观 | 4.7 写三档并给结果 |
| `参考文献 [n] 未包含可访问链接（warning）` | 条目不完整 | 补真实 URL/文件线索；无公开链接的数据库输入在来源说明单列披露 |
| assemble 打印「引用整理已跳过」 | 引用/参考文献不一致 | 按 stderr 提示修不符项，重新 assemble 或 renumber；final 校验会拦 |

## 4. 样例自测（技能自带资产）

`assets/sample/` 提供一套**全虚构**的六分片与已装配报告（产品/机构/数字/URL 均非真实，仅演示格式与脚本），可作为模板骨架参考，但不得把样例数据写入正式报告：

```bash
# 在技能目录（或释放后的 .skills/industry-research/）下：
cd assets/sample
python3 ../../scripts/validate_report.py --stage stage --parts-dir parts --strict
python3 ../../scripts/validate_report.py --stage final --file output/report.md --strict
python3 ../../scripts/renumber_references.py --file output/report.md --check
```

应全部通过（0 错误、0 警告），renumber --check 退出 0。修改样例练习：故意把某条引用写成 [4][2] 或把后出现的来源编成 [1] 前的新号，运行 assemble/validate 观察自动重排/报错，再恢复。

## 5. 交付格式补充
- **Word**：加载 `docx` 技能，用 `guncat_office` 将 `output/report.md` 结构转成 .docx（标题/段落/表格/引用块），命名如 `output/report.docx`；生成后用 `read_docx` 或 `parse_document` 回读核对关键章节、数字与引用未失；Markdown 仍是唯一事实源，最终改稿先改 parts→重新装配→再导出 Word。
- **HTML**：`write_file` 写自包含 HTML（或复用环境 HTML 模板/技能）；保留结论/表格/信号/情景/参考文献/免责声明；与 Markdown 同数字同口径；用浏览器不可用时至少读回文件核对结构并说明未预览。
- **交付**：`select_artifacts([...])` 发布最终报告（可附输出目录）；对话摘要含核心结论+路径+主要缺口/未验证项。
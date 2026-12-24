---
name: pdf
description: >-
  处理 PDF 时使用：读取/搜索/扫描件阅读、逐页提取校验，以及合并、拆分、抽取、旋转、水印、元数据、表单、Markdown 转 PDF。
  读取优先内置解析与视觉；确定性加工用随包 pypdf/reportlab 脚本并校验；不用于绕过加密或伪造扫描件。
metadata:
  guncat:
    title: PDF 处理与生成
    category: office
    interactive: false
    resources:
      references/reading-and-ocr.md: 读取路径、扫描件/OCR 边界、页码证据与提取校验
      references/operations-playbook.md: pdf_ops.py / pdf_create.py 子命令、配方与验收
      scripts/pdf_ops.py: pypdf 确定性工具（info/merge/split/extract/rotate/watermark/meta/fields/text/check）
      scripts/pdf_create.py: Markdown 转排版 PDF（reportlab，自动中文字体）
---

# PDF 处理与生成

PDF 任务先分清三件事：**读内容、改结构、造新文件**。读内容优先用内置工具（能利用视觉与页码）；改结构/生成用随包 Python 脚本，确定性操作不靠模型手算，也不靠“看起来没问题”。

## 何时用

- 读取/总结/抽取 PDF、定位某页某段、看扫描件或图表页；
- 合并、拆分、抽页、旋转、加水印、写元数据、填 AcroForm 表单；
- 把 Markdown 草稿生成一份可直接分发的排版 PDF；
- 校验 PDF 页数、是否加密、是否有文本层。

不适用：破解/绕过加密或 DRM；伪造签名/扫描件；需要 Word 级脚注、目录域、复杂分栏或版式保真的正式文档（优先 `docx` 技能生成 DOCX，再按用户要求转换）。

## 工具与脚本

- 读取：`parse_document`（按页文本）、`search_pdf`（关键词定位到页）、`pdf_to_images` + `view_image`（扫描件/版面/表格）。
- 脚本：先 `extract_skill_assets("pdf")`，再运行 `.skills/pdf/scripts/pdf_ops.py` / `pdf_create.py`；两者都有 `--help`。
- 环境：pypdf + reportlab + Pillow 已随包；**无 OCR 引擎、无 LibreOffice/浏览器/打印驱动**。不要声称已做 OCR、像素级渲染或表单客户端验证。

## 工作流 A：读 PDF（含扫描件）

1. `parse_document(path)` 读第一批，确认页数、文本密度、主题；按返回的下一页提示继续，不重复读同一页。
2. 需要定位：`search_pdf(path, query)` → 命中页码 → `parse_document(path, page=N)` 精读。
3. 没有文本层或明显是扫描件/图表/排版复杂：`pdf_to_images(path, page, page_count)` → `view_image` 逐页看；只读与任务相关的页。
4. 关键数字/条款回指页码；表格/金额/编号抽查或对照原图；模糊处标 `[不可辨认]`，不猜。
5. 需要批量导出文本时：`python3 .skills/pdf/scripts/pdf_ops.py text in.pdf -o out/text.json`；用 `info --verbose` 看每页文本长度与文本层覆盖。
6. 详细边界与校验见 `references/reading-and-ocr.md`。

## 工作流 B：检查与改结构

1. 先 `pdf_ops.py info in.pdf --verbose`（页数/加密/元数据/文本层）与 `check`；加密文件先请用户提供已解密副本。
2. 选操作：`merge` / `split` / `extract` / `rotate` / `watermark` / `meta` / `fields`。示例与参数见 `references/operations-playbook.md`。
3. 输出到新路径（默认不覆盖原件，如 `out/xxx.pdf`）；合并/拆页后 `check` 并抽查页序与页数。
4. 水印/表单是“尽力而为”：中文水印需可用 TTF（可用 `PDF_CJK_FONT` 指定）；AcroForm 填充后必须提示用户用阅读器核对，XFA/动态字段不保证。
5. 报告结果：输入输出路径、页数变化、哪些验证通过、哪些未验证。

## 工作流 C：生成排版 PDF

1. 先写 Markdown 正文（标题层级、段落、表格、列表、引用；避免超长表格/复杂嵌套），确认受众与版式目标。
2. `extract_skill_assets("pdf")` 后运行：
   `python3 .skills/pdf/scripts/pdf_create.py report.md -o out/report.pdf --title '报告标题' --page-numbers`
   可选 `--subtitle`、`--author`、`--font-size`、`--leading`、`--accent`、`--page-size`、`--margin`。
3. 创建后必须验证：`pdf_ops.py check out/report.pdf --require-text`；`text` 抽查中文/数字/表格无缺字；条件允许 `pdf_to_images` + `view_image` 看首页与表格页。
4. 检查封面/标题层级/表格宽度/分页是否合理；问题在 Markdown 或参数上修，不靠掩饰。
5. 轻量排版器能力边界见 playbook；正式长篇优先 `docx` 技能或用户模板，不要硬承诺 Word 级版式。

## 命令速查（释放后在 `.skills/pdf/scripts/`，脚本路径可按工作区位置调整）

| 目标 | 命令 |
| --- | --- |
| 页数/加密/文本层 | `python3 .skills/pdf/scripts/pdf_ops.py info in.pdf --verbose` |
| 合并 / 抽页 | `... merge a.pdf b.pdf -o out/merged.pdf`；`... extract in.pdf --pages 2-4,8 -o out/excerpt.pdf` |
| 拆分 / 旋转 | `... split in.pdf --each -o out/pages`；`... rotate in.pdf --degrees 90 --pages 2-3 -o out/rot.pdf` |
| 水印 / 元数据 | `... watermark in.pdf -o out/wm.pdf --text '内部资料' --opacity 0.12`；`... meta in.pdf -o out/meta.pdf --title '报告'` |
| 表单 / 文本 | `... fields form.pdf`；`... fields form.pdf --set name=张三 -o out/filled.pdf`；`... text in.pdf -o out/text.json` |
| 生成后校验 | `python3 .skills/pdf/scripts/pdf_ops.py check out/report.pdf --require-text` |

输出默认写到新路径（如 `out/`），不覆盖原件；合并、拆分或旋转后要抽查页序、页数与文本。水印不替代脱敏或权限控制，也不能阻止复制；AcroForm 填充后必须提示用户用 PDF 阅读器核对，XFA/动态字段或复杂计算字段不保证。更多配方见 `references/operations-playbook.md`。

## 常见故障与排障

- **文件已加密**：脚本不做解密/破解；请用户提供已解密副本或其授权工具处理的版本，不要声称已经读取内容。
- **没有文本层**：`check --require-text` 会失败，多为扫描件或纯图片 PDF；改用 `pdf_to_images` + `view_image` 逐页阅读，不要把无文本层说成已提取全文。
- **中文字体不可嵌入**：`pdf_create.py` 会遍历 `PDF_CJK_FONT`、设备系统字体与常见 TrueType 候选；含中日韩文字却找不到可嵌入 TTF 时默认报错退出（退出码 2，不会悄悄生成缺字 PDF），可设 `PDF_CJK_FONT` 指向可用 TTF/TTC，或在确认只输出英文时显式加 `--allow-helvetica-fallback`。`pdf_ops.py watermark` 遇到中文但无可嵌入字体也会直接报错，可改用英文水印或指定字体；生成后仍须用 `text` / `check --require-text` 抽查中文、数字、表格无缺字。
- **shell 的 python3 加载 pypdf 失败**：属于设备执行通道差异；PDF 脚本优先通过 `run_python` 运行（与随包 site-packages 同一解释器），或按报错切换通道，不要改用未随包的 PyPDF2，也不要因此声称 PDF 不可处理。
- **版式能力有限**：轻量生成器不支持脚注、目录域、复杂分栏、公式排版或精确定页；需要这些能力时改用 `docx` 技能或用户模板，不承诺 Word 级版式。

## 交付前自检

- [ ] 扫描件/文本层判断正确；没有把“无文本层”说成已提取全文。
- [ ] 关键结论/数字有页码或原页视觉依据；模糊处已标注。
- [ ] 改结构的输出为新文件，页数/页序/加密状态已用 `check`/抽查验证。
- [ ] 生成 PDF 已做 `check --require-text` + 文本抽查；中文无缺字、表格未溢出（至少静态检查/必要视觉检查）。
- [ ] 交付说明写明产物路径、实际做过的验证与未验证项（如阅读器渲染/动态表单）。

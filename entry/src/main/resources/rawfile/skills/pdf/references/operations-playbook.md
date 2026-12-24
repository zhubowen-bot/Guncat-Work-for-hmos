# PDF 操作手册（pdf_ops.py / pdf_create.py）

先释放技能资源：`extract_skill_assets("pdf")`，脚本位于 `.skills/pdf/scripts/`。以下命令均在 **工作区根目录** 运行，输入输出用相对路径。

## 1. pdf_ops.py 子命令

| 子命令 | 用途 | 示例 |
| --- | --- | --- |
| `info` | 页数/加密/元数据/每页文本长度/文本层覆盖 | `python3 .skills/pdf/scripts/pdf_ops.py info in.pdf --verbose` |
| `merge` | 按顺序合并多个 PDF（不保留书签/表单跨文件语义） | `... merge a.pdf b.pdf c.pdf -o out/merged.pdf` |
| `split` | 按范围拆分；`--each` 每页一个；`{i}`/`{page}` 命名 | `... split in.pdf --ranges '1-3;4-6' -o out/part_{i}.pdf` |
| `extract` | 抽取指定页成一个 PDF | `... extract in.pdf --pages 2-4,8 -o out/excerpt.pdf` |
| `rotate` | 旋转全部或指定页（90/180/270） | `... rotate in.pdf --degrees 90 --pages 2-3 -o out/rot.pdf` |
| `watermark` | 叠加文字水印；中文自动找 TTF（可用 `PDF_CJK_FONT` 指定）；`--opacity/--size/--angle` | `... watermark in.pdf -o out/wm.pdf --text '内部资料' --opacity 0.12` |
| `meta` | 写标题/作者/主题/关键词 | `... meta in.pdf -o out/meta.pdf --title '报告' --author 'XX'` |
| `fields` | 列出 AcroForm 字段；`--set key=value` 填充（可重复） | `... fields form.pdf`；`... fields form.pdf --set name=张三 -o out/filled.pdf` |
| `text` | 逐页文本导出 JSON/TXT | `... text in.pdf -o out/text.json` |
| `check` | 结构/页数/文本层检查；`--require-text` 无文本层时退出 3 | `... check in.pdf --require-text` |

### 常用配方向导

- **只要第 2–5 页**：`extract --pages 2-5`。
- **扫描件多页拆成单页图**：`pdf_to_images`；`split --each` 只拆 PDF，不替代渲染。
- **把已签/已审的附件并入主报告**：先 `info` 检查双方页数/加密，再 `merge`；合并后 `check` 并抽查页序。
- **给对外稿加内部水印**：先盖章测试 `--opacity 0.10–0.15`；水印不替代脱敏/权限控制，不能阻止复制。
- **填表**：先 `fields` 看字段名/类型；只填确认过的字段，输出后人工用 PDF 阅读器核对。XFA/动态表单或复杂计算字段可能不支持，应告知用户。
- **加密 PDF**：脚本不做解密/破解；请用户提供已解密副本或在其授权工具中处理。

## 2. pdf_create.py（Markdown → 排版 PDF）

`python3 .skills/pdf/scripts/pdf_create.py report.md -o out/report.pdf --title '标题' --subtitle '副标题' --author '作者' --page-numbers`

- 输入：Markdown 子集（`#`–`####` 标题、段落、`-`/`*` 列表、`1.` 有序列表、`>` 引用、围栏代码块、管道表格、`---` 分隔线、`**粗体**`/`*斜体*`/`行内代码`）。
- 中文字体：优先 `PDF_CJK_FONT`；其次设备 `/system/fonts` 的鸿蒙/Noto CJK TTF，Windows 微软雅黑/黑体/宋体，以及 Linux 文泉驿等 TrueType 候选；含中日韩文字但找不到可嵌入 TrueType 字体时默认报错退出（退出码 2，避免静默生成缺字 PDF）。只有显式传 `--allow-helvetica-fallback` 才回退 Helvetica 并打印告警（中文会缺字）；纯英文无字体时可直接用 Helvetica。生成后仍须用 `check --require-text` 与 `text` 抽查中文无缺字。
- 可选参数：`--font-size`（默认 10.5）、`--leading`（17）、`--accent '#1D4ED8'`、`--page-size A4|LETTER`、`--margin 20`（mm）。
- 这是轻量排版器，不是 Word/LibreOffice：不支持脚注、目录域、复杂分栏、公式排版、精确分页；正式长篇/复杂版式优先用 `docx` 技能生成 DOCX，或用户提供的模板/渲染链路。

## 3. 创建后验证

1. `pdf_ops.py info out/report.pdf --verbose`：页数、文本层、元数据。
2. `pdf_ops.py check out/report.pdf --require-text` 必须通过；扫描/纯图 PDF 不适用 --require-text。
3. `pdf_ops.py text out/report.pdf -o out/text.json` 抽查中文/表格/数字无缺字；条件允许用 `pdf_to_images` + `view_image` 看第一页与表格页。
4. 交付说明写清：已做结构/文本检查；视觉或客户端渲染未验证的部分要标注。

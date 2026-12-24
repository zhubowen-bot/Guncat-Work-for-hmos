# Office Studio v4：端侧高端 PPT / Word / Excel 生成架构

> 面向维护者。用户视角说明见 [docs/features.md](../features.md) 的 Office 相关章节；技能入口见
> `entry/src/main/resources/rawfile/skills/{ppt,docx,xlsx}/SKILL.md`。

## 1. 为什么重做

旧 Office 能力由 ArkTS 的 `DeckModel/DocModel/XlsxModel` + 少量手写 OOXML 导出器组成，通过
`write_pptx/write_docx/write_xlsx` 接受固定 JSON DSL。它能保证「文件能打开」，但天花板很低：

- PPT 只有 13 种固定版式与极窄的 `custom` 元素；字体写死、无真母版、无渐变/阴影、无动画/转场；
  `read_ppt/edit_ppt` 依赖内嵌 `docProps/deck.json`，外部模板仅近似导入。
- Word 只有 9 类块与固定样式；Excel 仅基础表头/公式/数字格式；都不可能达到现代 coding agent
  用 python-pptx/python-docx/XlsxWriter 直接排版的效果。
- V3 技能强制「一次全量加载 SKILL.md + 全部 reference」，但 `load_skill` 结果进入模型前会按
  `WORK_RESULT_MAX_CHARS=12000` 截断（头尾保留），实际只喂给模型约 6600 字符 + 定位提示；
  同时强制默认 20+ 页、每页装饰/配图、前置提问等规则违背内容密度与真实设计需要。

而且设备运行环境已经具备原生 shell 与 CPython 3.12（python-pptx 1.0.2、python-docx 1.2.0、
openpyxl 3.1.5、XlsxWriter 3.3.0、Pillow 11、lxml 5.3、numpy 2.1.3、matplotlib 3.9.2 等），
足以把「生成」从填模板升级为**代码驱动的设计工坊**。因此 v4 不是继续修补旧 DSL，而是重建
生成层，同时保留旧工具作为轻量/兼容路径。

## 2. 总体结构

```text
用户请求 / 许愿提示词
        │
        ▼
 技能（rawfile/skills/{ppt,docx,xlsx}/SKILL.md + reference/*.md）   ← 工作流、设计/动效/文体规则
        │  load_skill(id) 取 SKILL.md + 资源索引（独立预算：单文件 32,000 / 结果 36,000 字符，可完整送达）
        ▼
 模型通过 write_file 写构建脚本 + 素材；run_python / shell python3 执行
        │
        ▼
 guncat_office（随包进 rawfile/python/site-packages.zip）
   ├─ core.py      主题(13 套)/颜色/字体解析/文本测量/图像处理/联系表/AIGC 开关与盖章/QA 书写
   ├─ ppt.py       场景图 Deck/Slide/ShapeRef → python-pptx 原生对象 + Pillow 近似预览 + QA
   ├─ icons.py     70 个线性图标（Pillow 4x 超采样，缓存 PNG；非 emoji/外部字体）
   ├─ ppt_motion.py 原生 OOXML 时间线/转场编译器（Morph/fallback、缓动/过冲、自动换片、校验）
   ├─ motion.py    纯 Pillow+numpy 的程序化动态 GIF / 静态纹理（极光/光扫/粒子/流线/轨道/墨晕…）
   ├─ docx.py      真实 Word 样式/域/分节/页眉页脚/封面/统计卡/三线表/图表/预览/QA
   ├─ xlsx.py      XlsxWriter 原生工作簿：主题标题/KPI/原生图表/条件格式/验证/公式缓存/预览/QA
   └─ __init__.py  懒加载公开 API：Deck / Doc / Workbook / Theme
        │
        ├─→ 工作区 <name>.pptx / .docx / .xlsx（原生可编辑；AI 标识跟随应用设置开关，默认关闭）
        ├─→ preview/ 逐页 PNG、contact-sheet.png、*_qa_report.md/.json
        ▼
 view_image 逐页/联系表自检 → 修改脚本 → 重跑 → select_artifacts 登记最终成品
```

设计原则：

1. **所见即所改**：PPT 用场景图（同一套坐标/主题/字体同时驱动 pptx 与预览 PNG）；Word/Excel
   从各自 IR/数据模型渲染预览。模型先在预览里发现丑/挤/断行，再改脚本，不靠盲写。
2. **原生可编辑优先**：文字、形状、图片、表格、图表均为原生对象（或真实嵌入图），不把整页
   截图塞进 PPT/Word；动画作用在原生 shape id 上，Morph 作用在命名形状上。
3. **代码即源文件**：生成物由构建脚本重建；不再要求内部 DSL 承载所有版式，也不内嵌 deck/doc/
   workbook JSON。旧 `read_*/edit_*` 不适用于 v4 产物，技能与工具描述均已注明边界。
4. **设计知识在技能**：生成库只提供强 primitives 与质量校验，不锁死版式；叙事、配色、字体、
   构图、动效节奏、文体结构、反 AI 模板化规则在技能的 SKILL.md + reference 中沉淀。
5. **诚实校验**：设备内无 PowerPoint/Word/Excel/WPS 渲染器；预览为近似渲染，动画做 OOXML
   结构校验。交付说明必须区分「已做预览/结构检查」与「真实客户端播放/重算未验证」。

## 3. 技能与加载

- 三个办公技能在 `rawfile/skills/{ppt,docx,xlsx}/` 平铺为普通 Agent Skill：`SKILL.md` 的 frontmatter 里用 `metadata.guncat.resources` 登记全部 `reference/*.md`，经 `python3 tooling/skills.py build` 生成 `SkillCatalog.ts`；无需再手改 `WorkSkillService` 注册表。
- `load_skill(id)` 返回 `SKILL.md` + 资源索引；`load_skill(id, file)` 按需读 reference。每份文件建议 ≤20,000 字符；技能正文/资源走独立预算（`WORK_SKILL_MAX_CHARS = 32,000`、`WORK_SKILL_RESULT_MAX_CHARS = 36,000`，主循环与子代理统一），不再在 12k 处被通用工具截断。旧的 `loadBundle` 一次性全量返回已移除。
- 若后续给办公技能增加脚本/模板，放进 `scripts/` 或 `assets/` 并在 `resources` 登记；运行时先 `extract_skill_assets(id)` 释放到 `.skills/<id>/`。当前三支的正式路径仍是 `run_python`/`shell` + `guncat_office`。
- 三个 SKILL.md 都把 `run_python` / `shell python3` + `guncat_office` 定为正式交付路径，
  要求先看预览、读 QA、再 `select_artifacts`；并声明 `write_*` 旧工具仅为草稿/兼容。
- `run_python` / 工具目录 / 静态提示词（`PromptBuilder.ts`、`AgentLoopService.ts`、
  `WorkFileService.ts`、`HarnessTools.ts`）均增加了 Office Studio 指引；`write_pptx` 旧工具
  schema 补齐了 `outline/theme/title`（历史上描述有但 schema 漏掉）。

## 4. 运行时与打包

- 源码：`tooling/python/local-pkgs/guncat_office/`（纯 Python，无 C 扩展、无数据文件；字体复用
  `guncat_fonts`/系统字库，预览按主题字体名解析到最近的本地字体）。
- 随包：`entry/src/main/resources/rawfile/python/site-packages.zip` 内 `guncat_office/`；
  由 `tooling/python/sync-local-pkgs.py` 幂等同步（`--check` 只检查），`vendor-pure.sh` 重新
  vendor 时也会把 `local-pkgs/*/` 打进 zip。运行时 `site-packages.zip` 挂在 `PYTHONPATH`，
  `run_python` / shell 的 `python3` 均可直接 `import guncat_office`。
- `Constants.WORK_PY_RUNTIME_REV` 已递增，触发设备端重新释放 `site-packages.zip`，旧安装无需
  手动清缓存。
- 依赖均为已随包版本：python-pptx 1.0.2、python-docx 1.2.0、openpyxl 3.1.5、XlsxWriter 3.3.0、
  Pillow（设备 11 / 主机 13）、lxml、numpy（motion；主机无 numpy 时有 Pillow-only 回退）、
  `guncat_fonts`。不依赖浏览器、LibreOffice、ffmpeg、网络或 pip。
- 本地包同步后请确认 `python3 tooling/python/sync-local-pkgs.py --check` 通过。
- **AI 生成标识开关**：设置 →「系统」→「AI生成标识」子页内的开关默认关闭（升级后也保持关闭）。ArkTS 侧
  `AigcMark` 静态开关控制界面角标、复制/分享/导出副本、旧版 `write_*` 构建器与 SVG/PNG 预览；
  `ChatViewModel` 在恢复与切换设置时通过 `PythonService.writeAigcMarkConfig` 把同一取值写入
  `filesDir/python/aigc_mark.conf`，shell 还同时注入 `GUNCAT_AIGC_MARK`。`guncat_office.core.aigc_enabled()`
  按环境变量 → 配置文件 → 运行库目录顺序读取，`resolve_aigc()` 以总开关为最终裁决：关闭时
  `Deck` / `Doc` / `Workbook` 即使收到显式 `aigc=True` 也不写任何可见标识、属性字样、自定义属性或
  `AIGC` 字段；打开时沿用既有逻辑（默认写入，显式 `aigc=False` 可仅关闭单个产物）。技能文档
  已改为不手动传 `aigc`、不自行增删标识。

### Word 引擎可扩宽配置与能力边界

Word 引擎（`docx.py` + `docx_preview.py`）在保持既有默认视觉不变的前提下，把原先写死的部分
扩宽为可选参数：

- **白标与文档属性**：`Doc(brand=...)` 统一控制页眉右侧、封面署名、页脚兜底、图片替代文字与
  `docProps` 署名；`brand=""` / `False` 完全不写引擎指纹；`cover_brand` / `brand_doc` /
  `header_right` 可分别覆盖；`keywords` / `comments` / `last_modified_by` 可显式写入；
  `author` 存在时 `last_modified_by` 默认跟随作者。默认不传 `brand` 时仍输出原有署名。
- **封面**：保留 `editorial` / `dark` / `minimal` / `report` / `photo`，新增 `centered` /
  `poster`；`art=False` 关闭装饰母题（保留功能性版式线），或选 `rings` / `waves` / `dots` /
  `grid` / `diagonal`；`brand`、`title_size` / `subtitle_size` / `kicker_size`、`meta_columns`
  可控；`Theme.with_(cover_style=..., art=...)` 可作为文档默认。
- **正文与标题**：`line_spacing` / `space_after_pt` / `first_indent_chars` 控制正文默认排版，
  段落级参数继续优先；`h1_page_break` 改 H1 全局默认分页行为；预览分页器同步读取这些默认值。
- **表格**：`accent` / `border_color` / `row_fill` / `alt_fill` / `text_color` / `padding` /
  `line_spacing` 覆盖主题派生样式，写入器与预览一致；默认仍按主题派生。
- **页眉页脚与水印**：`even_odd_headers` 配合 `even_header_text` / `even_header_right` /
  `even_footer_text` 生成偶数页页眉页脚；`Doc.watermark()` 写入页眉 VML 文字水印并在预览叠加，
  默认不启用。
- **元数据修复**：保存后移除模板自带的空白 `docProps/thumbnail.jpeg` 及其关系/内容类型引用，
  并按正文回填 `app.xml` 的页数、字数、字符数、行数、段落数；不再出现 395×512 白图缩略图。
  后处理只解码需要改写的 XML 条目，媒体等其余条目按原 zip 元数据流式复制，不把整包读入内存。
- **排版参数安全范围**：`line_spacing` 下限 1.0，`space_after_pt` / `first_indent_chars` 下限 0；
  非有限值回退默认；段落级 `line_spacing`、`space_before_pt`、`space_after_pt`、`first_indent_pt`
  与表格级 `line_spacing` 同样收敛（`line_spacing` 下限 1.0，其余下限 0），写入器与预览分页器保持一致。
- **边界**：原生脚注/尾注、批注/修订/宏/内容控件、内嵌字体、多栏与按节横向、外来 docx 保真
  编辑仍未提供；多节结构仍为「封面节 + 正文节」。需要时在构建脚本侧绕开或交付说明中标注。

## 5. PPT 动效实现

- `ppt_motion.py` 借鉴 MIT 许可的 `player462/dsh-pptx-animation`（`pptx_anim_compiler.py`，
  Copyright (c) 2026 YG）的 OOXML 时序树与物理过冲曲线实现，并整理为库接口：
  `build_timing_xml/transition_xml/apply_motion/compile_pptx/read_animations/validate_motion`。
  保留的关键修复：`p:sld` 子元素顺序（cSld→clrMapOvr→transition→timing→extLst）、不写空
  timing、ctn@id 唯一、spid 存在性、Morph 用 `mc:AlternateContent` + `p159:morph` + fade
  fallback、`p14:dur` 与 `spd` 双写、grpId 与 bldLst 一致。
- `ppt.py` 在保存前调用 `apply_motion(prs, specs)`，把 `slide.anim(...)` 与 transition 规格写成
  原生动画/切换；`Deck.autoplay` 按时间线 + hold 计算 `advTm`。Morph 跨页连续依赖同名
  `!!name` 形状，技能 motion.md 强制「配对元素不加动画」。
- `motion.py` 提供程序化动态 GIF/静态纹理（极光、光扫、粒子、流线、轨道、墨晕、渐变网格、
  颗粒、等高线、半调），Pillow+numpy 实现无缝循环；作为 PPT 图片层嵌入，配合原生动画达到
  「动态视觉短片」效果。设备没有视频编码器，不生成 MP4；GIF 从进入页面即播放，重要交互
  状态仍由原生动画控制。
- 兼容性边界：Morph 需 PowerPoint 2019+/M365；WPS/旧客户端由 fallback fade 降级；完整真实
  播放需目标客户端确认。校验只覆盖 OOXML 结构与目标存在，不冒充播放验收。

## 6. 技能参考与来源

吸收/改写自以下来源的方法论与规则（不直接复制受限制的专有代码）：

- 参考的外部技能集合（覆盖 doubao / workbuddy / qwenwork / xiaoyiwork / chatgpt 等平台的公开技能）：qwenwork `pptx`/`docx`/`xlsx`、
  workbuddy `official_experts/plugins/{pptx,docx,xlsx}`、humanize-ppt-team（frontend-slides /
  guizang-ppt-skill / html-ppt / remotion-video-toolkit）、doubao `ppt`/`sheet`/`word`、
  xiaoyiwork `xiaoyi-{ppt,docx,xlsx}-win`、ChatGPT primary-runtime presentations/documents/
  spreadsheets 等的设计/内容/QA 方法论。
- MIT 代码/规则：`player462/dsh-pptx-animation`（原生动画编译器与 PITFALLS）、
  `Cennyk-learner/ppt-cinematic-animation`（电影感动画方法/审美/排版/动效分层思路）、
  minimax-docx 的 CJK 排版/样式参考（仅参考规则）。
- 许可与归属见 `THIRD_PARTY_NOTICES.md` 与源码头部。技能文档为原创重写/适配，不直接包含
  专有技能的整段原文。

## 7. 验证与回归

- 单元/集成：`tests/office-studio/`（ppt/docx/xlsx/motion）生成真实文件并做回读/结构/内容断言；
  `python3 tests/office-studio/run_all.py` 为全量回归，`--fast` 为 CI 快速门禁（按组并发：三引擎
  端到端、PPT 动效/形状、Excel 公式/图表、动效核心工厂、Word `TestDocAPI`；本地约 20 秒）。
  Word 的封面/主题/表格/图表/14 页示范报告、xlsx 示范工作簿、动效全套样例生成属于全量，
  放到夜间/手动 workflow（`.github/workflows/office-studio-full.yml`）或发版前本地运行。PR 的
  `ci.yml` 只跑 `--fast`。主机上以 `PYTHONPATH=tooling/python/local-pkgs:<office deps>` 运行；
  CI 依赖已含 python-pptx/python-docx/openpyxl/XlsxWriter/Pillow/lxml/numpy。
- 技能文档体量/围栏：`python3 test/pptx-harness/check-docs.py`（文件清单已更新为新 reference；
  旧技能移动后的部分历史路径不在本任务修复范围）。
- 回归旧能力：`node test-core.mjs`、各 harness、`tooling/version-check.py --strict`、
  `tooling/docs-check.py --strict`。
- 设备端真实 PowerPoint/WPS 播放、Word 域更新、Excel 重算/打开仍需真机/目标客户端人工验收；
  自动化只证明 preview/结构/回读层面。

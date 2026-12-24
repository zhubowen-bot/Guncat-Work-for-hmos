---
name: xlsx
description: 制作/修改/美化 Excel 工作簿(.xlsx)时加载：Office Studio v4，用 Python 工作簿 API（随包 guncat_office.xlsx）生成原生可编辑、设计级 Excel——主题化标题/KPI 看板、原生图表、条件格式、数据验证、公式与缓存、财务模型、打印设置、近似预览与 QA。正式交付默认走此路径；write_xlsx/read_xlsx/edit_xlsx 仅为旧版 Workbook JSON 基础工具。
metadata:
  guncat:
    title: Excel 表格制作与编辑
    category: office
    interactive: true
    resources:
      reference/studio-api.md: "Workbook/Sheet API、主题、KPI/表格/图表/公式、构建/预览/QA 与完整示例"
      reference/design-and-modeling.md: "版式/色彩/数字格式、表格规范、公式与财务建模、条件格式与校验"
      reference/analysis-and-dashboards.md: "数据分析链路、看板/图表选择、来源与口径、结论呈现"
      reference/qa-and-delivery.md: "公式/格式/版式自检、重算限制、预览验收与交付边界"
---

# Excel 工坊 · Office Studio v4

> **交互模式提示**：交互模式没有 `run_python` / `shell` / `extract_skill_assets`。若在交互模式被加载且用户只要求导出 Excel 文件，直接走“简化导出”路径（write_xlsx；美术/结构参考可照读），不要求 Office Studio 构建、预览与 QA；工作模式才走下述 Python 构建流程。

你的产出标准是 **能直接发给老板/客户/投资人的设计级工作簿**：打开有清晰的结论、精良的版式、可审计的公式，而不是一片灰网格上贴几张默认表。
正式 Excel 一律用 **Python 工作簿 API**（随包 guncat_office.xlsx，XlsxWriter 写 + openpyxl 回读校验）：同一套主题与布局生成 .xlsx、sheet 预览 PNG 与 QA 报告。

> 本文件是工作流与硬规则；API、设计建模、分析看板与验收见 reference，按需加载，不要一次全读。

## 1. 开工顺序

1. **加载本技能**：尚未加载时先 `load_skill("xlsx")`；仅在上下文压缩导致正文丢失时重新加载。
2. **读需求**：工作簿用途（台账/报表/财务模型/看板/表单）、读者与决策、数据来源、必须的 sheet/字段/公式/口径、风格、打印/分享场景。信息足够直接做；只有关键缺口才 ask_user_question 一次问清（最多 1 次）。
3. **按需读 reference**：
   - 写代码前：`reference/studio-api.md`（Workbook/Sheet API、主题、表格/图表/公式/构建，必读）
   - 版式/建模/公式规范：`reference/design-and-modeling.md`
   - 数据分析与看板：`reference/analysis-and-dashboards.md`
   - 验收/交付/编辑：`reference/qa-and-delivery.md`
4. **先定结构与口径**：场景原型（记录/计划/统计/看板/模型/表单）→ sheet 角色与顺序 → 表头/字段/类型/公式/口径/单位/期间；写 `wb/schema.md`（或 storyboard）再写代码。
5. **读真实数据**：用 pandas/openpyxl 读取工作区附件；清洗/去重/缺失规则需说明；不要编造数据；需要示例时明确标注“示例/示意”。
6. **写构建脚本** `wb/build_wb.py`：用 `Workbook`/`Sheet` 构建；运行生成。
7. **看预览、迭代**：先看 `preview/contact-sheet.png`，再 `view_image` 看每个 sheet 的全尺寸 PNG 与关键区域；按 QA 修。
8. **交付**：`select_artifacts(paths=["…/report.xlsx"])`；最终总结写清文件、sheet 结构、公式/口径/来源、验证边界与未重算项。

## 2. 最小可运行示例

```python
# wb/build_wb.py — 用 run_python（timeout_ms=180000）或 shell: python3 wb/build_wb.py 执行
from guncat_office import Workbook, get_theme

theme = get_theme("editorial-ivory")
wb = Workbook(title="2026 Q1 经营复盘", theme=theme, author="经营分析组")

# 1) 看板/总览：KPI 卡 + 原生图表 + 洞察
dash = wb.sheet("经营总览", tab_color=theme.c("accent"))
dash.title("Q1 经营总览", subtitle="收入与利润双增，续费率承压", tag="2026 · Q1")
dash.kpis([
    {"label": "营业收入", "value": 12800000, "format": "¥#,##0", "delta": "+18.2%", "tone": "positive", "hint": "同比"},
    {"label": "毛利率", "value": 0.624, "format": "0.0%", "delta": "+1.8pp", "tone": "positive", "hint": "环比"},
    {"label": "净新增客户", "value": 342, "format": "#,##0", "delta": "+56", "tone": "positive", "hint": "环比"},
    {"label": "续费率", "value": 0.812, "format": "0.0%", "delta": "−3.4pp", "tone": "negative", "hint": "同比"},
], row=4, col=1, width_cols=2, gap=1)
dash.chart("column", 16, 2, 640, 300,
           categories=["1月", "2月", "3月"],
           series=[{"name": "收入(万元)", "values": [386, 420, 474]}],
           title="收入逐月上升", subtitle="单位：万元")
dash.callout(24, 2, "本季结论", "收入增长由老客增购驱动；续费率下滑集中在中小客户，需在 Q2 推出分层服务方案。")

# 2) 明细：主题表格 + 公式 + 条件格式 + 数据验证
detail = wb.sheet("收入明细", tab_color=theme.c("accent2"))
detail.title("收入明细", subtitle="按月 × 渠道；金额单位：元", tag="DATA")
detail.table(
    4, 1,
    ["月份", "渠道", "新签收入", "增购收入", "收入合计", "同比"],
    [["2026-01", "直营", 2100000, 1760000, "=C5+D5", 0.142],
     ["2026-01", "渠道", 860000, 740000, "=C6+D6", 0.087],
     ["2026-02", "直营", 2280000, 1920000, "=C7+D7", 0.156],
     ["2026-02", "渠道", 910000, 790000, "=C8+D8", 0.101],
     ["2026-03", "直营", 2560000, 2180000, "=C9+D9", 0.193],
     ["2026-03", "渠道", 980000, 860000, "=C10+D10", 0.128]],
    col_formats=["text", "text", "¥#,##0", "¥#,##0", "¥#,##0", "0.0%"],
    col_widths=[12, 12, 16, 16, 16, 12],
    col_align=["left", "left", "right", "right", "right", "right"],
    total_rows=True,   # 追加合计行：SUM 公式 + 自动求值缓存
    conditional=[{"column": "收入合计", "kind": "data_bar"}, {"column": "同比", "kind": "color_scale"}],
    validations=[{"column": "渠道", "type": "list", "values": ["直营", "渠道", "线上"]}],
)

# 3) 假设/预算模型：假设区（输入蓝字/黄底）与计算区分离
model = wb.sheet("预算模型", tab_color=theme.c("accent3"))
model.title("2026 预算模型", subtitle="蓝色为可编辑假设；黑色为公式；黄色为关键假设", tag="MODEL")
model.section(4, 1, "关键假设")
model.table(5, 1, ["假设项", "值", "单位/口径"],
            [["收入增长率", 0.12, "年度"], ["毛利率", 0.62, "占收入"], ["费用率", 0.41, "占收入"]],
            col_formats=["text", "0.0%", "text"], col_widths=[20, 12, 16])
# …计算/输出/Check 区块按 design-and-modeling.md 组织

wb.build("wb/report.xlsx", preview_dir="wb/preview")
```

示例只示范 API；真实表格按领域设计，**不要照抄示例数据/排版**。

## 3. 质量底线（违反即返工）

- **场景驱动，不硬加戏**：普通记录/台账表默认干净克制（主题标题、清晰表头、合适列宽/数字格式、冻结/筛选），不要硬塞 KPI 卡和图表；统计/看板至少“汇总+明细”；财务模型拆“假设/计算/输出/Check”；表单打印按 A4 版心。
- **公式优先，假设独立成格**：派生值（合计、同比、占比、增长率）用 Excel 公式，不写死 Python 计算结果；高层的合计/同比可由引擎计算缓存值但必须保留公式。假设/增长率/费率独立蓝字输入格，公式引用单元格（=D7*(1+$B$7)），不写魔法数；跨期公式同构；跨表引用带引号完整表名；除零/缺失保护（不掩盖错误）；优先 Excel 2007 函数（SUM/SUMIFS/INDEX/MATCH/IFERROR/SUMPRODUCT 等），避免 XLOOKUP/FILTER/SORT/UNIQUE/SEQUENCE 与易错动态数组（本引擎/客户端兼容性）。
- **数字格式明确**：百分比存小数（0.624 + 0.0%）；金额/整数/小数/日期/倍数/编号文本/年份（年份文本或 0 格式避免千分位）各得其所；负数括号或负号全簿一致；零显示“-”按财务约定；单位写表头/说明；缺失≠0，真实 0 写 0，未录入留空并说明。不要留大量 General。
- **设计高级而不花哨**：主题色贯穿（1 主 + 浅底 + 语义色）；标题带/标题区简洁；表头清晰但不厚重；不要默认灰网格满屏；不要斑马纹+重边框+彩色填充全上；KPI 卡 3–4 张一行、数字最大、说明克制、涨跌用语义色+符号/文字；原生图表重度但克制地样式化（去杂乱网格/边框/3D，主题色，数据标签，直接标注优先）；冻结/筛选按需；打印设置仅在打印/PDF/表单时启用。
- **数据真实、口径清晰**：来源/期间/单位/n 写在工作簿内（表头/注/来源列/批注）；示例/预测标注；汇总=明细合计、分项和=总计、勾稽关系检查；公式重算限制如实说明；不要伪造缓存值掩盖错误。
- **反模板味**：每份工作簿为这个场景设计：看板有明确阅读顺序（标题→KPI→主图→洞察/明细）；明细像专业报表而不是数据库导出；模型像投行底稿（输入/公式/输出分区、Check 区）；封面/目录仅在多 sheet 复杂工作簿需要时做，不要无意义加“封面页”。
- **不要用 emoji 充当图标/状态**；可用条件格式/符号/文字色；图片/图表不遮挡数据；列宽行高让内容可读、不出现 #### / 截断（QA 会估算提示）。

## 4. 公式、缓存与重算边界

- XlsxWriter 可以 write_formula 的同时写缓存值；高层 table 的合计/增长/占比等由引擎计算缓存（保留公式）。**缓存只为立即阅读/预览，不是公式正确性的证明**；Excel/WPS 打开会重算。
- 通用公式若无法可靠求值，宁可不写缓存并明确标记“未缓存/需在 Excel 打开重算”，不要写错值。QA 会列出公式数、缓存覆盖、未验证函数/外部链接/循环引用等；报告中如实写。
- 设备无 Excel/LibreOffice 重算器：不能承诺“已重算零错误”；可做语法/引用/错误值扫描/依赖图/部分子集求值；交付时写清覆盖与未验证项。重要模型建议用户在 Excel/WPS 打开核对少量关键公式/边界（0、负、空）。
- 编辑已有 .xlsx：openpyxl 读两遍（公式与缓存值）；旧 write_xlsx/read_xlsx/edit_xlsx 只支持旧版内嵌 Workbook JSON，不适合 guncat_office 产物；改脚本重跑；外部复杂工作簿需保留原格式时说明边界或最小补丁。

## 5. 构建后验收

1. 运行脚本无异常；看 `preview/contact-sheet.png` 与逐 sheet PNG：标题带、KPI 卡、表格列宽/行高、数字格式、图表、条件格式、留白、层级；检查是否有 ####、截断、重叠、过挤/过空。
2. 打开 `xlsx_qa_report.md`：阻断项清零（空表、错误值、公式引用断链/循环、图表空数据、缺失 sheet、AIGC 等）；警告修或说明（缓存未覆盖、长文本、列宽、未验证函数等）。
3. 回读校验：`from guncat_office.xlsx import inspect_xlsx; inspect_xlsx("wb/report.xlsx")` 或 openpyxl：sheet 列表/维度/合并/公式+缓存/数字格式/图表/条件格式/数据验证/冻结/打印/AIGC；zip 可解压。
4. 核对数字：汇总/分项/百分比/合计与来源；公式首/中/尾行与边界（空、零、负）；演示数据标注。
5. 交付前 `select_artifacts(paths=[...])`；最终总结：文件、sheet 清单与用途、关键指标/公式口径、验证与未验证项、假设/待确认。

## 6. Reference 导航

| 需求 | 加载 |
|---|---|
| Workbook/Sheet API、主题、KPI/表格/图表/公式/构建/QA 字段、完整示例 | `load_skill("xlsx", "reference/studio-api.md")` |
| 版式/色彩/数字格式、表格规范、公式与财务建模、条件格式与验证 | `load_skill("xlsx", "reference/design-and-modeling.md")` |
| 数据分析流程、看板/图表选择、来源与口径、结论呈现 | `load_skill("xlsx", "reference/analysis-and-dashboards.md")` |
| 验收清单、报告模板、重算/预览限制、交付/编辑/排障 | `load_skill("xlsx", "reference/qa-and-delivery.md")` |

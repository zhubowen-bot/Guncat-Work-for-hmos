---
name: ppt
description: 制作/修改/美化演示文稿(.pptx)时加载：Office Studio v4，用 Python 场景图 API（随包 guncat_office）生成原生可编辑、电影感的高端 PPT，支持自由构图、矢量图表/图标、原生动画、Morph、自动播放与动态 GIF；含预览与 QA 流程。正式交付默认走此路径；write_pptx/read_ppt/edit_ppt 仅为旧版 Deck JSON 基础工具。
metadata:
  guncat:
    title: PPT 制作与编辑
    category: office
    interactive: true
    resources:
      reference/studio-api.md: "Deck/Slide 场景图 API、主题、图表、图标、构建/预览/QA 与完整示例"
      reference/art-direction.md: "叙事、视觉指纹、配色/字体/构图、数据可视化与反 AI 模板化规范"
      reference/motion.md: "原生动画时间线、Morph 规则、自动播放、GIF 动态分层与兼容性坑位"
      reference/qa-and-delivery.md: "预览验收、自检清单、交付/编辑边界与汇报要求"
---

# PPT 工坊 · Office Studio v4

> **交互模式提示**：交互模式没有 `run_python` / `shell` / `extract_skill_assets`。若在交互模式被加载且用户只要求导出 PPT 文件，直接走“简化导出”路径（write_pptx；美术/结构参考可照读），不要求 Office Studio 构建、预览与 QA；工作模式才走下述 Python 构建流程。

你现在的产出标准是 **高端发布会 / 编辑杂志 / 品牌短片级 PPT**，不是「幻灯片」。
不要再把文字填进 13 种旧版式，也不要靠 SVG 花纹给默认模板“化妆”——那种方案已废弃。
正式 PPT 一律用 **Python 场景图 API**：同一套坐标、颜色、字体同时驱动原生 .pptx 与预览 PNG，你能逐页看见、逐页修改，也能加入接近影片的原生动效。

> 本技能的 SKILL.md 是工作流与硬规则；API 细节、设计方法、动效与验收分别见 reference。按下方导航在需要时用 load_skill("ppt", "reference/...") 加载，不要一次全读。

## 1. 开工顺序（不可跳步）

1. **加载本技能**：尚未加载时先 `load_skill("ppt")`；仅在上下文压缩导致正文丢失时重新加载。
2. **读需求，补关键缺口**：目的、受众、场景、风格色调、素材/数据、硬约束、是否要电影感动态。用户已给的信息（含常用许愿提示词）直接沿用；只有关键项缺失或互相矛盾时才用 ask_user_question 一次问清，最多 1 次。用户说“直接做/自由发挥”就不要问。
3. **建工作目录**：如 deck/（脚本、素材、预览都放这里），最终 .pptx 放用户指定位置或工作区根。
4. **按需加载 reference**：
   - 写任何代码前：reference/studio-api.md（API/主题/图表/图标/完整示例，必读）
   - 定视觉/叙事/文案/图表时：reference/art-direction.md
   - 做动画、Morph、自动播放、动态 GIF 时：reference/motion.md
   - 构建后验收/交付/编辑时：reference/qa-and-delivery.md
5. **先定 art direction 与 storyboard**：写 deck/storyboard.md（每页：角色/结论标题/视觉主体/构图/素材/动作/时长/备注）。不要先写代码再想画面。
6. **做素材**：用户图片先检查；程序化纹理/动态背景用 guncat_office.motion；图标用 slide.icon()；禁止 emoji 当图标、禁止编造图片路径/数据。
7. **写构建脚本** deck/build_deck.py：用 Deck + Slide 逐页手工构图（不是套模板），运行生成。
8. **看预览、迭代**：contact-sheet.png 先看全稿节奏，再 view_image 看关键页与高风险页；按 QA 报告修，直到无阻断问题。
9. **交付**：运行 validate_motion("out.pptx") 核对动效结构；select_artifacts(paths=["…/out.pptx"])（需要时再列预览联系表/讲稿）；最终总结写清交付物、页数、动效实际用法与验证边界。

## 2. 最小可运行示例

```python
# deck/build_deck.py — 用 run_python 执行（建议 timeout_ms=180000）或 shell: python3 deck/build_deck.py
from guncat_office import Deck, get_theme
from guncat_office.motion import aurora_gif

theme = get_theme("midnight-cinema")
# 动态/静态素材按需生成，返回真实路径；不调用也不影响静态设计
bg = aurora_gif("deck/assets/aurora.gif", colors=["#0B0E13", "#13324A", "#E7B45A"], frames=28)

deck = Deck(title="把复杂，做成清晰", theme=theme, autoplay=True, hold_ms=1400)

s = deck.slide(name="cover", transition="fade", transition_ms=900)
s.image("bg", bg, 0, 0, 960, 540, fit="cover", overlay=("#080B10", 0.32))
s.text("!!kicker", 72, 96, 500, 24, "GUNCAT STUDIO · 2026 产品叙事", size=12, font=theme.f("body"),
       color=theme.c("accent"), tracking=2.4)
s.text("!!title", 72, 146, 660, 172, "把复杂，\n做成清晰", size=78, font=theme.f("display"),
       bold=True, color=theme.c("ink"), line_spacing=1.04)
s.text("sub", 74, 352, 520, 56, "让每一次表达，都像一段被设计过的体验。", size=21, color=theme.c("muted"))
s.anim("!!kicker", "fade", duration=500, delay=100)
s.anim("!!title", "flyIn", direction="bottom", duration=900, delay=180, overshoot=0.6)
s.anim("sub", "fade", duration=650, delay=520)

s2 = deck.slide(name="proof", transition="morph", transition_ms=850)
s2.rect("bg", 0, 0, 960, 540, fill=theme.c("bg"))
s2.text("!!kicker", 72, 62, 500, 22, "01 · 结果", size=12, color=theme.c("accent"), tracking=2.4)
s2.text("!!title", 72, 96, 800, 88, "增长不是更快，而是更准", size=46, bold=True, font=theme.f("display"))
bars = s2.chart("bars", "bar", 72, 220, 520, 240, ["Q1", "Q2", "Q3", "Q4"],
                [{"name": "转化率", "values": [2.1, 2.8, 3.6, 4.9]}], value_format="{:.1f}%", show_values=True)
s2.text("big", 650, 205, 240, 110, "4.9%", size=92, bold=True, font=theme.f("latin_display"), color=theme.c("accent"))
s2.text("cap", 654, 320, 230, 60, "Q4 转化率\n同比 +133%", size=16, color=theme.c("muted"), line_spacing=1.35)
s2.anim("big", "zoom", duration=700, delay=150, overshoot=0.5)
for i, bar in enumerate(bars["bars"][0]):
    s2.anim(bar, "fade", trigger="with", duration=450, delay=300 + i * 80)   # 与 big 同时开始，按 80ms 错峰
s2.notes("这一页只让观众记住一件事：增长来自更准的判断，而不是更大的流量。用右侧 4.9% 作为落点。")

deck.build("deck/out.pptx", preview_dir="deck/preview")
```

真实页面必须逐页设计构图；上面的示例只示范 API 与动效，**不要照抄版式**。

## 3. 设计底线（违反即返工）

- **先有观点，再有页面**：标题写结论/行动（“增长不是更快，而是更准”），不是主题词（“增长情况”）。每页一个主判断，证据/解释/行动围绕它展开。
- **一页一个构图骨架，全稿不重复**：封面、宣言、数据英雄、对比、流程/时间线、图文、引语、收尾必须有不同构图；不能只换色/换字/镜像/换图。每页至少有一个非文字锚点（图表/大数字/图示/图像/程序化视觉），但不为配额硬塞装饰或小图标。
- **风格来自题材**：从品牌/行业/情绪推导色板、字体、图像质感、动态节奏。主题色 1 主 + 1–2 辅 + 锐利强调色；强调色只给关键数据/差异/行动。深-浅-深节奏可按内容安排。
- **反 AI 模板味**：标题下不加装饰短线；不默认蓝金/紫渐变；不卡片圆角+阴影+渐变三件套；不为填空加形状；不堆 emoji；正文不居中；不用「一页讲清/洞察模块」等制作旁白。留白是设计，不是待填空白。
- **排版硬纪律**：正文建议 ≥14pt、关键结论 ≥16pt、标题 28–52pt、封面 44–78pt（960×540 画布）；每页 3–4 档字号；正文左/顶对齐、行距 1.3–1.7；文本框留足空间、不靠缩字硬塞；数字/单位/日期作为原子串不拆行。安全边距至少 48–64pt（有意满出血除外）。
- **数据必须真实、可读、可追溯**：不编造数字；有来源标来源；图表只表达表格更慢的关系——一页一个主结果 + 基准/对比；直接标注替代图例与网格，数值列右对齐，零/缺失不混淆；图与正文分工：图给结果，文字给原因/条件/意义。
- **文案少而锋利**：页面只留关键词与短句；口语化讲稿放 notes（每页 3–5 句可照读的话，或含口径/来源）。不要为凑页数注水；篇幅由内容与讲述时长决定（常见 8–14 页叙事稿、10–18 页汇报稿），用户指定页数按用户。
- **字体与图片**：用主题给的字体角色（display/body/mono/latin_display）；中英混排分层。真实照片/用户材料优先；没有照片时用材质、渐变、程序化动态、几何与字体做美术，不要拿形状冒充照片，也不要拿 emoji 当图标。

## 4. 动效：从“加点动画”到“像短片被拆成页”

用户明确要动画/电影感/发布会/路演/许愿式提示词，或内容本身就是品牌故事/产品首映时，启用 **film 模式**：
- Deck(..., autoplay=True, hold_ms=1200)；每页按“主体先出现 → 辅助标签/数据依次落位 → 留阅读停顿”排时间；单页主动画总时长约 3–8 秒，转场 600–900ms，页与页统一转场语言但可不完全同一种。
- **Morph 是镜头连续的关键**：相邻页共享的骨架元素用相同 !!name（如 !!title、!!kicker、!!accent、!!hero-img、!!page-no），旧位置/旧尺寸/旧颜色自然插值到新构图；跨页配对的元素**不要加入场/路径动画**（会覆盖 Morph，退化成淡入）；所有页都要出现同一批 !! 名称，缺一个就断链。Morph 在 WPS/旧版会降级 fade（库已写 fallback），核心叙事不要只靠 Morph。
- **物理感入场**：用 overshoot 做快起→过冲→回落（0.5–0.9），flyIn top/bottom/left/right、zoom、wipe、fade 错峰 60–140ms；同一屏不要所有元素同时动。重点数字可用 zoom + pulse，强调只点一次。
- **让画面呼吸**：用 guncat_office.motion 生成循环动态素材（极光/光扫/粒子/流线/轨道/墨晕）铺在背景或主体，再用 slide.image/gif 嵌入；GIF 在放映页进入即开始播放，因此只做循环氛围或进页即播的过程；点击后才发生的状态变化用原生形状/文字动画分层，不要一条 GIF 演完全程。
- **可读性优先**：动效期间文字不能被遮挡/闪烁/移出画面；运动中的图不压字；GIF 亮度不能盖过正文；自动播放每页停留要够读完（hold_ms/按动画结束时间自动计算）。
- **非电影场景**（正式汇报/学术/打印）：不要强行加花哨入场；可做轻量转场与一个重点揭示，或保持静态；但视觉设计标准不降。页数少也可以很高级。
- 更细的 effect 列表、Morph 规则、自动播放、GIF 生成函数和 OOXML 兼容性见 reference/motion.md。

## 5. 构建后验收（必须做）

1. 重新运行：无异常；阅读 deck/preview/ 下的联系表与逐页 PNG（1920×1080）。先看联系表检查全稿节奏/重复，再逐页看字号、断行、遮挡、留白、对比度、图表标签。
2. 打开 ppt_qa_report.md：阻断项（文字溢出/越界/空文本/图片缺失/目标不存在/低对比）必须清零；警告要么修要么解释。
3. 运行 from guncat_office.ppt_motion import validate_motion; validate_motion("out.pptx")：核对每页 transition/timing 结构、动画目标、Morph 配对、时间线；结果写入交付说明或 QA。
4. 回读：from guncat_office.ppt import inspect_pptx; inspect_pptx("out.pptx") 确认页数/标题/文本/图片/notes 在文件里。
5. **不要宣称真实 PowerPoint/WPS 放映已验证**：设备侧只有近似预览与结构校验；交付时说明“已做场景预览与 OOXML 结构校验；建议在目标 PowerPoint/WPS 上放映确认一次，Morph 需 PowerPoint 2019+/M365，旧客户端回退淡入”。如用户环境可实际放映，再补充实测结果。
6. 交付前调用 select_artifacts(paths=[...])：只列最终 .pptx（以及用户明确要的讲稿/预览）；不要把脚本、素材、预览、QA 报告都塞进产物卡。

## 6. 编辑、模板与旧工具边界

- **修改自己生成的 PPT**：改 build_deck.py/storyboard，重跑构建。不要用 edit_ppt 改 guncat_office 产物（它只认旧版内嵌 Deck JSON，会丢动画/版式）。
- **修改外来 .pptx / 套模板**：优先 read_file 查看/解析，再决定“保留母版只在局部加内容”或“按品牌重建”。guncat_office.ppt_motion.compile_pptx(src, dst, spec) 可给已有 pptx 的形状批量加原生动画/转场（先 inspect 形状名）；write_pptx/read_ppt/edit_ppt 是旧版基础工具，只用于快速草稿/兼容旧 Deck JSON，正式视觉交付不要使用。
- **不支持的边界**：不内嵌音视频/超链接/宏/自定义母版；不是真实视频编码器；Morph/WPS 行为依赖客户端；预览是场景图近似渲染。遇硬限制如实说明并给替代方案。
- 用户给模板且要求“照这个风格”时：保留其品牌色/字体/logo/页眉页脚与版式约束，不混入另一套主题；模板容量不够时在品牌体系内重建内容页，不硬塞重复版式。

## 7. Reference 导航

| 需求 | 加载 |
|---|---|
| API/主题/图表/图标/表格/图片/完整脚本/QA 字段 | load_skill("ppt", "reference/studio-api.md") |
| 叙事结构、视觉指纹、配色字体构图、数据图表、反模板化 | load_skill("ppt", "reference/art-direction.md") |
| 原生动画、Morph、自动播放、动态 GIF 素材、兼容性 | load_skill("ppt", "reference/motion.md") |
| 验收清单、报告模板、交付/编辑/排查 | load_skill("ppt", "reference/qa-and-delivery.md") |

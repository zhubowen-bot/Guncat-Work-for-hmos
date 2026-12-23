# studio-api · PPT 场景图 API 速查

> 模块：随包 guncat_office（位于 Python 运行库 site-packages，run_python / shell 里的 python3 都可直接 import）。画布：960×540 pt（16:9），原点左上；预览 1920×1080。所有元素是**原生可编辑**的 PowerPoint 形状/文本/图片/表格/图表。

## 1. 导入与主题

```python
from guncat_office import Deck, get_theme, list_themes, Theme, contrast_ratio, mix
print(list_themes())                 # [(name, label, mood), ...]
theme = get_theme("midnight-cinema") # 或直接传 Theme 对象给 Deck
# 在主题基础上改色/换字体（保留其余 token）：
theme = theme.with_(palette={"accent": "#F0C56A", "bg": "#090C11"},
                    fonts={"display": "Noto Serif CJK SC"})
theme.c("accent"); theme.c("bg"); theme.c("ink"); theme.c("muted"); theme.c("surface")
theme.f("display"); theme.f("body"); theme.f("mono"); theme.f("latin_display"); theme.f("latin_body")
```

主题 token：bg（背景）/surface/surface2/ink（主文字）/muted/faint/line/accent/accent2/accent3/positive/negative/warning/dark/light。字体角色：display/body/mono/latin_display/latin_body。预设列表见 art-direction.md；自定义色值支持 "#RRGGBB" 或 "RRGGBB"。

## 2. Deck

```python
deck = Deck(title="演示标题", theme="editorial-ivory" | Theme, author="", autoplay=False,
            hold_ms=1200, width=960, height=540)
s = deck.slide(name="cover", transition=None | "fade" | "push" | "wipe" | "morph" | {...},
               transition_ms=800, auto_ms=0, notes="", notes_title="")
deck.autoplay(default_transition="fade", hold_ms=1200)   # 也可构建前调用，为各页计算自动换片
result = deck.build("out.pptx", preview_dir="preview", qa=True, contact_sheet=True)
# 输出：out.pptx；preview/slide-01.png…；preview/contact-sheet.png；preview/ppt_qa_report.md/.json
# 返回 dict：pptx, pages/slides, previews, contact_sheet, qa_md, qa_json, warnings 等
report = deck.check()                 # 只做 QA，不写文件（结构与几何检查）
```

- transition 传字符串或字典，如 `{"effect":"morph","durationMs":850,"option":"byObject"}`、`{"effect":"push","durationMs":700}`；基础效果：fade/push/wipe/split/cover/wheel/cut 等。
- notes 会写入 PowerPoint 备注（演讲者视图可见）；每页建议 3–5 句可照读的话或口径/来源。
- AI 生成标识由应用设置「AI生成标识」统一控制（默认关闭）：不要手动传 aigc=True/False，也不要自行添加或删除标识。开关打开时 Deck 默认每页左下角加 7.5pt 低对比“AI生成”，并写 docProps/custom.xml 的 AIGC 属性（不要遮挡或删除）；关闭时产物不带任何显式或隐式标识。
- Deck 自动播放：`autoplay=True` 时构建会按动画时间线 + hold_ms 为每页设置自动换片。若希望手动点击，保持 autoplay=False 并在关键动画上 trigger="click"。
- **动画延迟语义**（重要）：`anim(target, effect='fade', trigger='after', delay=0, duration=500)` 中，`trigger='after'`（默认）在上一动画**结束**后 + delay 开始；`trigger='with'` 在上一动画**开始**时刻 + delay 同时开始；`trigger='click'` 开启新的点击幕，delay 从点击时刻起算。所以 `anim('sub','fade',delay=100)` 是接在上一动画之后 100ms，不是绝对时间轴；需要同屏错峰入场时，对后续元素用 `trigger='with'` + 递增 delay。`target` 可为返回的 ShapeRef、唯一 shape 名、shape id，或它们的列表。

## 3. Slide：文字、形状、图像

坐标/尺寸全部用 pt（数字）。name 是形状名（动画目标/Morph 用）；跨页配对用 `!!name`。同一页 name 必须唯一。

### 文字
```python
s.text(name, x, y, w, h, "文本，\n第二行", size=20, color=None, font=None, bold=False,
       italic=False, align="left", valign="top", line_spacing=1.18, tracking=0.0,
       opacity=1.0, fit=False)
s.rich(name, x, y, w, h, spans, size=20, color=None, font=None, ...)
# spans: [("普通文字 ", {"color": theme.c("muted")}), ("强调", {"color": theme.c("accent"), "bold": True}),
#         {"text": " 更多", "size": 16}]
```
- 返回 ShapeRef（可用于 anim target）；`font` 默认 theme.f("body")；标题传 theme.f("display")。
- `\n` 分段（有意断行请手动控制）；`align`: left/center/right/justify；`valign`: top/middle/bottom；tracking 单位 pt。
- fit=False 时保持指定字号，QA 会测量换行/溢出并警告；不要依赖自动缩字。长文请改短/加宽/拆页。
- 文本颜色默认 theme.c("ink")；副文 theme.c("muted")；强调 theme.c("accent")。

### 形状与线条
```python
s.rect(name, x, y, w, h, fill=None, line=None, line_width=0.75, radius=0, opacity=1.0,
       dash=None, gradient=None, gradient_angle=0, shadow=False)
s.round_rect(name, x, y, w, h, radius=18, ...)   # radius 为圆角半径 pt
s.pill(name, x, y, w, h, ...)                     # 胶囊/标签底色
s.ellipse(name, x, y, w, h, ...)                  # 圆/椭圆/环形底
s.line(name, x1, y1, x2, y2, color=None, width=1.0, dash=None,
       begin_arrow=False, end_arrow=False, opacity=1.0)
s.polygon(name, [(x,y), ...], fill=None, line=None, line_width=0.75, opacity=1.0)
s.polyline(name, [(x,y), ...], color=None, width=1.5, dash=None, opacity=1.0,
           close=False, fill=None, begin_arrow=False, end_arrow=False)
```
- fill 可传主题 token（"accent"）或 hex；line=None 表示无描边；`gradient=(色1, 色2[, 色3…])` 与 gradient_angle（度，0=左→右，90=上→下）生成原生渐变；`opacity` 0–1。
- shadow 默认 False；高级设计少用重阴影，需要层次用明暗/色块/透明度/细线。dash 如 "dash" / "dot"。
- 形状位置/尺寸同样支持 rotate 的只读？如需旋转，可在 rect/ellipse/图片参数里用 rotation=度（如版本支持，以实际函数签名为准）。
- 自由图示（流程/架构/时间线/漏斗）用 rect/line/polyline/ellipse/icon/arrow 组合；函数名随逻辑角色命名，便于逐项动画。

### 图标
```python
s.icon("target", x, y, size=28, color=theme.c("accent"), stroke=1.5, opacity=1.0)
```
内置 70 个线性图标（Pillow 高分辨率绘制 PNG，缓存复用，非 emoji、非外部字体）：arrow-right、arrow-up-right、arrow-down、trending-up、trending-down、target、lightbulb、bolt、chart-bar、chart-line、pie-chart、layers、grid、users、clock、calendar、check、x、plus、minus、star、sparkles、compass、map-pin、globe、shield、lock、key、search、filter、refresh、play、pause、book-open、file-text、message-circle、mail、link、download、upload、flag、award、rocket、heart、activity、cpu、database、cloud、flow、network、quote、eye 等（见 icons.py 的 ICONS 键；未知键会报错，试前可先 print(sorted(ICONS))）。

### 图像 / GIF
```python
s.image(name, "assets/hero.jpg", x, y, w, h, fit="cover", radius=0,
        grayscale=False, duotone=None, tint=None, overlay=None, blur=0, grain=0,
        border_color=None, border_px=0, opacity=1.0)
s.gif(name, "assets/aurora.gif", x=0, y=0, w=960, h=540, loop=True)
```
- 静态图按目标尺寸 2x 预处理（裁剪/圆角/duotone 等），输出到资源目录后嵌入；GIF 原样嵌入（预览取首帧）。fit: cover（默认，裁切铺满）/contain/stretch。
- duotone=(暗色, 亮色) 可把照片统一成主题双色调；tint=(色, 强度)；overlay=(色, 透明度) 用于压暗保证文字对比；grain 0–1 胶片颗粒；blur 可做氛围背景（如 6–14）。
- 图片路径必须是工作区真实存在的文件；网络图片先 download_file 下载；不要编造路径。不要拉伸人脸/产品；用 fit="cover" 并先裁到合理 focus。无真实素材时用 motion.py 生成材质/动态背景，而不是假造照片。
- GIF 进入页即播放；循环氛围用 GIF，交互因果用原生动画。

### 表格
```python
s.table(name, headers, rows, x, y, w, h, col_widths=None, font_size=12,
        header_fill=None, header_color=None, band=False, align=None, *,
        header_size=None, text_color=None, band_fill=None, body_fill=None,
        border_color=None, border_width=0.75, rule_color=None, rule_width=0.6,
        outer_border=False, header_height=None, row_height=None, row_heights=None,
        pad_x=7.0, pad_y=4.0, header_bold=True, first_col_bold=False,
        font=None, header_font=None, line_spacing=1.16)
```
原生可编辑表格；align 可为 ["left","right","center",...] 或单值；col_widths 为比例（和归一化）；表头底色默认主题 accent/深色，正文色自动对比；行数不宜 >8 行（超出拆页/用 hbar/关键行高亮）；表下加来源/口径小字。不要用表格当排版网格。

## 4. 图表（原生矢量，不是图片）

```python
res = s.chart(name, kind, x, y, w, h, categories, series,
              title=None, subtitle=None, show_values=True, value_format="{:.0f}",
              accent=None, text_color=None, grid=True, legend=True,
              max_value=None, min_value=None, stacked=False, donut_center=None,
              show_axis=True, show_category_labels=True, line_width=2.5, ...)
# kind: "bar"（竖柱）| "hbar"（横条）| "line" | "area" | "donut" | "pie"
# series: [{"name": "营收", "values": [..], "color": "#..."}, ...]
# 返回 dict，常见键：bars（按系列分组的 shape 名列表）、points（数据点/标记 shape 名）、
# labels、title、all（全部 shape 名）；可直接 s.anim(res["bars"][0][i], ...) 做逐条揭示。
```
- 返回 dict 的动画目标：`res['bars'][0]` 是第一个系列的各柱形状名列表（每个系列一个子列表）；`res['points'][0]`、`res['slices']`、`res['lines']`、`res['areas']`、`res['legend']` 等也可传给 `s.anim(...)`（列表会逐个添加动画；`series_shapes` 是嵌套列表，需按系列取子列表）。**`res` 的容器名（如 'bars'）不是形状名**，不能直接 `s.anim('bars', ...)`——会报 no shape named；请用返回值里的形状名。
- 图表由原生形状/线条/文本构成，可编辑、可逐项动画；不依赖 matplotlib/外部图片。默认主题色顺序 accent/accent2/accent3/ink；强调当前系列可在 series 里传 color。
- 设计要点：去掉杂乱网格/边框；数值标签按格式显示；大空格/组间留缝；长类别用 hbar；一页只讲一个主结果（可只画 1–2 个系列 + 参考线/标注）。`value_format` 如 "{:.1f}%"、"{:,.0f}"、"{:.2f}x"。
- donut/pie 支持 `donut_center="4.9%"` 大字；类别 ≤5 个；细小占比合并“其他”。不要用 3D/阴影/花哨渐变图。
- 如引擎还提供便捷方法（chart_bar 等）可直接用；以实际 docstring 为准，先 `help(Slide.chart)` 或检查 res 键。

## 5. 动画 / 转场（摘要，详见 motion.md）

```python
s.anim(target, effect="fade", trigger="after", delay=0, duration=500, **kw)
# trigger: "after"（默认，上一动画后自动开始）| "with"（同时）| "click"（新点击幕）
# effect: fade/flyIn/zoom/wipe/appear/pulse/grow/spin/fadeOut/...；kw: direction="bottom",
#         overshoot=0.65, repeatCount=..., motionPath="M 0 0 L 0.2 0 E", paragraph=0
s.transition("morph", duration_ms=850)  # 或构建时 deck.slide(transition=...)
```
同名 `!!` 用于 Morph 跨页配对，不要对配对元素加 anim。构建会调用 ppt_motion.apply_motion 写入。

## 6. 构建、预览、QA 与检查工具

```python
res = deck.build("deck/out.pptx", preview_dir="deck/preview", qa=True, contact_sheet=True)
print(res.keys()); print(res.get("warnings"))
from guncat_office.ppt import inspect_pptx
info = inspect_pptx("deck/out.pptx")     # 页数、每页标题/文本/形状/图片/notes 等
from guncat_office.ppt_motion import validate_motion, read_animations, compile_pptx
report = validate_motion("deck/out.pptx")   # 动效/转场/目标/Morph 配对/顺序检查
```
- `build` 生成逐页 PNG（1920×1080）、contact-sheet.png（建议先看）、qa_md/qa_json。返回 dict 的键名以实际实现为准；先 `print(res)`。
- QA 检查：页数/形状数/空文本/越界/文本溢出行数/低对比/重复名称/缺失资源/动画目标/缺失 notes/图表数据长度等。Critical 为阻断，必须修；Warning 需解释或修。近似检查不是真实 PowerPoint 渲染。
- 预览是场景图同一套颜色/字体/坐标渲染的近似图；真实客户端可能因字体度量/行距略偏。把 contact-sheet、关键页大图都看了再交付。

## 7. 一个更完整的可改脚本（示例骨架，按页面替换内容）

```python
from guncat_office import Deck, get_theme
from guncat_office.motion import aurora_gif
import os
os.makedirs("deck/assets", exist_ok=True)
theme = get_theme("editorial-ivory")
bg = aurora_gif("deck/assets/aurora.gif", colors=["#F4EFE5", "#E5D4C1", "#C94B2E"], frames=28)
deck = Deck(title="为什么是现在", theme=theme, autoplay=True, hold_ms=1300)

# 1) 封面：左文右图/色块，非对称
s = deck.slide(name="cover", transition="fade", transition_ms=800)
s.rect("left", 0, 0, 540, 540, fill=theme.c("bg"))
s.image("art", bg, 500, 0, 460, 540, fit="cover", overlay=(theme.c("bg"), 0.18))
s.text("!!kicker", 64, 80, 400, 22, "FIELD NOTES · 01", size=11, font=theme.f("mono"), color=theme.c("accent"), tracking=2.2)
s.text("!!title", 64, 142, 470, 200, "为什么\n是现在", size=82, bold=True, font=theme.f("display"), color=theme.c("ink"), line_spacing=1.02)
s.text("sub", 66, 372, 380, 60, "一个关于时机、选择与长期主义的判断。", size=19, color=theme.c("muted"))
s.text("meta", 66, 486, 380, 18, "2026 · 策略叙事", size=10, font=theme.f("mono"), color=theme.c("faint"))
s.anim("!!kicker", "fade", duration=450, delay=80)
s.anim("!!title", "flyIn", direction="bottom", duration=850, delay=100, overshoot=0.65)
s.anim("sub", "fade", duration=600, delay=380)

# 2) 数据英雄：大数字 + 图表/注释；沿用 !!kicker/!!title 做 Morph 连续
s2 = deck.slide(name="proof", transition="morph", transition_ms=850)
s2.rect("bg", 0, 0, 960, 540, fill=theme.c("surface"))
s2.rect("band", 0, 0, 320, 540, fill=theme.c("accent"))
s2.text("!!kicker", 64, 66, 220, 22, "FIELD NOTES · 02", size=11, font=theme.f("mono"), color=theme.c("light"), tracking=2.2)
s2.text("hero-num", 52, 150, 240, 150, "3.6×", size=108, bold=True, font=theme.f("latin_display"), color=theme.c("light"))
s2.text("hero-cap", 64, 315, 220, 70, "同样投入下\n交付速度提升", size=18, color=theme.c("light"), line_spacing=1.35)
s2.text("!!title", 372, 78, 520, 100, "更少等待，\n更多可能", size=48, bold=True, font=theme.f("display"), color=theme.c("ink"), line_spacing=1.1)
res = s2.chart("bars", "hbar", 372, 224, 500, 190, ["人工校对", "跨团队等待", "返工重做"],
               [{"name": "耗时占比", "values": [46, 34, 20]}], value_format="{:.0f}%", show_values=True)
s2.text("note", 372, 448, 500, 36, "示意数据 · 以真实业务口径替换", size=10, font=theme.f("mono"), color=theme.c("muted"))
s2.anim("hero-num", "zoom", duration=650, delay=120, overshoot=0.5)
s2.anim("hero-num", "pulse", duration=420, delay=780)
for i, bar in enumerate(res["bars"][0]):
    s2.anim(bar, "fade", trigger="with", duration=450, delay=280 + i * 80)
s2.notes("先把问题钉在时间成本上，再用 3.6 倍的结果制造反差。这里的数字是示意，正式交付前必须替换成用户真实数据并标注口径。")

deck.build("deck/out.pptx", preview_dir="deck/preview")
```

## 8. 常见问题

- **中文变方块**：用主题字体或常见中文字体名；见 core.resolve_font。
- **文字溢出/标签挤**：改短文案、加宽框/拆页；图表改 hbar/减类别；不要缩字到 8pt。QA 会给出估算行数。
- **GIF 太大**：减小尺寸/frames/fps 或只在 1–2 关键页用；整册 25–35MB 内。
- **自动换片太快/太慢**：调 hold_ms 或单页 auto_ms；看 QA/validate_motion 的结束时间。
- **修改**：改构建脚本重跑；guncat_office 产物不要交给旧 edit_*；外部文件旧 read/edit 仅作草稿/兼容。

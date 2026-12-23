# 动效：把“翻页”编成镜头

> 配合 SKILL.md 与 studio-api.md 使用。PPT 动效不是装饰，而是这一页的信息如何被看见：先设计每拍让观众看懂什么，再选效果。
> 结构校验只能证明 OOXML 成立；真实播放以目标 PowerPoint/WPS 为准，交付时要如实说明验证边界。

## 1. 能力边界与三条路线

`guncat_office` 在设备内生成原生 .pptx 后，通过 OOXML 写入：
- **页面切换 transition**：fade / push / wipe / split / cover / wheel 等基础 ECMA-376 效果；**Morph（平滑切换）** 通过 mc:AlternateContent + p159:morph + p14:dur 写入，并提供 fade fallback。Morph 需要 PowerPoint 2019+/Microsoft 365；WPS/旧版会降级为淡入。
- **元素动画 timing**：appear、fade、flyIn、wipe、splitIn、bounce、flipIn、zoom；强调 pulse、spin、grow、teeter；退场 disappear、fadeOut、flyOut、wipeOut、shrink、zoomOut；运动路径 motionPath。每个效果支持 trigger（onClick/withPrev/afterPrev）、delayMs、durationMs、direction、repeatCount、accelerate/decelerate；入场支持 overshoot 自定义回弹曲线。
- **自动播放**：Deck(autoplay=True) 后，每页 transition 带 advClick="0" + advTm（按动画总时长 + hold_ms 自动算），PowerPoint 放映时像短片自动推进。要演讲者手动点，关闭 autoplay（逐条设置 trigger="click" 或保持手动翻页）。
- **动态 GIF 分层**：用 guncat_office.motion 生成循环/进入即播的动态素材，用 slide.image/slide.gif 嵌入；PowerPoint 放映时会播放 GIF。GIF 从进入该页就开始走，不等待点击，所以：**持续氛围（光流/粒子/呼吸/流动纹理）用循环 GIF；点击后才发生的因果过程用原生形状/文字动画分层**，不要用一条 GIF 演完整个交互。
- **不是视频编码器**：不能生成 MP4/音频；用户要成片时，交付 .pptx（可自动播放，可在 PowerPoint/WPS 导出视频），说明这一边界，不伪造视频文件。

## 2. 节拍设计（先分镜，后调参数）

每个 film 页面写一行：**进入 → 第一拍 → 第二拍 → 落点停住 → 自动/点击进入下一页**。
- 进页 0–1.2s：背景/主体/标题先建立视觉锚点；不要所有元素同时出现。
- 每拍只给眼睛**一个**落点；主动作 500–900ms，次要标签 300–500ms；同组错峰 60–140ms（hero 可 100–160ms）。
- 一个页面主动画总时长 3–8s；之后至少留 1.2–2.5s 阅读停顿（hold_ms / 动画时间 + hold）。数据页留 2–4s。
- 转场与内容一致：Morph 用于“同一个对象连续变化/从全局到细节”；fade 用于情绪/时间切换；push/wipe 用于方向性推进（左→右表示前进，上下表示层级/时间）；不要每页换一种转场。
- 一页少效果多节奏：3–6 条动画足够；重复同一种入场会廉价。重要数字/结论只强调一次（pulse/grow 一次），不要持续闪烁。
- 阅读期间不要持续位移/缩放主体；氛围 GIF 可以持续呼吸，但低对比、低速度、避开文字区域。

## 3. 原生动画 API 速查

```python
# 延迟语义：trigger="after"（默认）在上一动画结束后 + delay 开始；trigger="with" 在上一动画开始时刻 + delay 同时开始；trigger="click" 开新点击幕，delay 从点击时刻起算。
# 想让多元素同屏错峰入场：后续元素用 trigger="with" + 递增 delay（不要用 after 否则变成排队）。
s.anim("kicker", "fade", duration=450, delay=80)
s.anim("title", "flyIn", trigger="with", direction="bottom", duration=900, delay=160, overshoot=0.65)
s.anim("underline", "wipe", trigger="with", direction="left", duration=700, delay=260)
s.anim("big-number", "zoom", trigger="with", duration=650, delay=420, overshoot=0.5)
s.anim("big-number", "pulse", duration=500, delay=600)   # 强调；接在上一动画之后
# 图表：通过 chart() 返回值拿形状名（容器名 'bars' 不是形状名）；逐柱同屏错峰：
res = s.chart("bars", "bar", 72, 220, 520, 240, ["Q1", "Q2", "Q3", "Q4"],
              [{"name": "转化率", "values": [2.1, 2.8, 3.6, 4.9]}])
for i, bar in enumerate(res["bars"][0]):
    s.anim(bar, "fade", trigger="with", duration=420, delay=300 + i * 80)
# 新的一幕需要点击才开始：给这一组第一条加 trigger="click"
s.anim("evidence", "fade", trigger="click", duration=500)
s.anim("evidence-note", "fade", duration=450, delay=120)
# 同时开始（不等待上一条结束）：
s.anim("card-a", "flyIn", trigger="with", direction="left", duration=600)
# 退场：
s.anim("old-bg", "fadeOut", duration=600)
```

- target 可以是 Slide 方法返回的 ShapeRef、shape 名称，或图表返回的成员；名称必须唯一（QA 会查）。Morph 配对用 !! 前缀名。
- effect 名（兼容别名）：appear / fade / flyIn / wipe / splitIn / bounce / flipIn / zoom / pulse / spin / grow / teeter / disappear / fadeOut / flyOut / wipeOut / shrink / zoomOut / motionPath；direction 支持 top/bottom/left/right（spin 可用 "ccw"/"reverse" 反向；motionPath 用 motionPath="M 0 0 L 0.2 0 E" 相对位移）。
- overshoot 只对 flyIn/fade/zoom/appear 的位移/缩放生效；curve 可选 back（默认，快起→过冲→回落）、inBack（先蓄力反冲再冲出）、inOutBack（两端弹性）、inCubic（自由落体）、quint（强减速无过冲）、cubic、bounce；强度 0.5–1.0 自然，1.5+ 夸张；不要整页 bounce。
- repeatCount 可用于氛围形状的脉冲/旋转（如 repeatCount="indefinite" 或次数），但注意持续动画会延长自动换片计算；更推荐用 GIF 做无缝循环。
- 文字可以按段（paragraph）入场：anim(..., paragraph=0)；不建议用 charRange（兼容性差，库会告警）。

## 4. Morph：跨页连续镜头的硬规则

Morph 是“像电影镜头推拉/元素迁移”的核心，但只按**形状名**匹配。规则：
1. 相邻两页共享的元素使用**完全相同的 `!!name`**（如 `!!title`、`!!kicker`、`!!accent`、`!!hero-image`、`!!page-no`）；普通名字不会被强制配对，`!!` 前缀强制同名匹配。
2. **跨页配对的元素不要加入场/路径/强调动画**。Morph 与入场动画会抢同一组位置/透明度属性，结果看起来只是普通淡入。要动的内容，让它在非配对的新元素上做动画；配对的骨架只改位置/尺寸/颜色/旋转。
3. 配对要成套：如果第 1 页有 `!!title`、`!!kicker`、`!!accent`，第 2、3 页也要有同名对象；缺一个就断链，观众会看到“跳一下”。可以把它放到画面外/极低透明度位置来隐去，但不要删除。
4. 设计连续运动的“轨道”：例如同一套 `!!rail1..N` 标题条，每页把当前项放在焦点位，其他项排到上下/左右；或同一张 `!!hero-image` 在封面是小画框，在内页放大铺满并保持主体位置；或同一个 `!!accent` 色块从标题旁的小条变成整页色带。
5. Morph 只做增强，不做唯一手段：Web/WPS/旧版会 fallback fade；关键信息不能依赖 Morph 才能表达。相邻页若有基础转场（fade）也成立。
6. 复杂逐字/按词 Morph 在多数版本会静默降级；默认 byObject（库默认）。
7. 用 transition={"effect":"morph","durationMs":850} 或 slide.transition(...)；durationMs 写入 p14:dur，同时根据 duration 设置 spd（slow/med/fast）。需要自动换片时设置 auto_ms 或 Deck 自动计算。
8. 使用 `validate_motion("out.pptx")` 检查：transition 节点位置/数量、Morph 相邻页 !! 名称配对、动画目标是否存在、时间线总时长；但最终仍以目标 PowerPoint 放映为准。

## 5. 自动播放（film 模式）

```python
deck = Deck(title="...", theme="midnight-cinema", autoplay=True, hold_ms=1400)
s = deck.slide(name="cover", transition="fade", transition_ms=900)
...
s.anim(...)
# 构建时 Deck 会按动画时间线计算每页 advTm；也可手动传 auto_ms=6500 覆盖单页
deck.build("out.pptx", preview_dir="preview")
```

- 自动播放 = 每页 `p:transition advClick="0" advTm="毫秒"`；PowerPoint 放映选择“使用计时/自动”后按此推进；WPS 多数版本支持基础 advTm，Morph 视版本。
- 页面若带 **点击触发** 的动画（trigger="click"），自动换片不会替你点击，观众会停在那一拍直到点击/超时；film 模式默认让所有主动画 after/with 自动串联。需要“讲者点一下讲一层”的交互式汇报，用 autoplay=False + trigger="click" 分组。
- 计算逻辑：每页最后动画结束时间 + hold_ms；最小约 2500ms；GIF 不会延长占位；手动 auto_ms 优先。
- 交付 film deck 时在最终说明写“已设置自动换片与原生动画；PowerPoint 请用放映模式/使用计时查看，WPS 兼容性以实际版本为准”。

## 6. 动态素材：guncat_office.motion

所有函数纯 Pillow+numpy（设备）；保存 GIF/PNG 到给定路径，返回路径。默认 960×540 / 24–36 帧、无缝循环、适配 16:9 全幅；覆盖全屏时用 image(name, path, 0,0,960,540, fit="cover", overlay=(暗色,0.15–0.45)) 保证文字可读。先试 1 个素材确认大小与观感，再批量生成；整册 GIF 总大小建议 ≤ 25–35MB，单 GIF 尽量 <3MB。

| 函数 | 观感 / 适用 |
|---|---|
| aurora_gif(out, colors=[...], ...) | 极光/流体色彩缓慢流动；科技发布会封面、章节页、深色底 |
| light_sweep_gif(out, ...) | 斜向/横向光带扫过；产品揭示、金属/高端质感、转场辅助 |
| particles_gif(out, ...) | 星尘/粒子缓漂（循环）；夜空、数据/未来、颁奖 |
| flow_lines_gif(out, ...) | 流动等高线/波纹；能源、地理、金融曲线、技术机制 |
| orbit_gif(out, ...) | 轨道/环旋转；平台/生态/连接、AI/航天 |
| ink_bloom_gif(out, ...) | 墨晕/有机色团扩散；人文、艺术、美妆、自然 |
| mesh_png(out, ...) | 渐变网格静态背景（低噪、多层径向色） |
| grain_png(out, ...) | 纸纹/胶片颗粒叠加（可做全页纹理 + 低透明度） |
| topo_png(out, ...) | 静态等高线/地形纹理 |
| halftone_png(out, ...) | 半调网点/印刷质感 |

调用前 `help(函数)` 或看 README/源码首段确认参数名；常用参数：out, colors, width, height, frames, fps, seed。生成后 `view_image` 看首帧（或看 GIF 首帧的预览 PNG）；GIF 帧数/大小用 Pillow 检查。

**GIF 使用注意**：
- 从进入幻灯片页起就播放，不等待点击/出现；循环氛围用 loop；单次过程（如光扫一次）设 loop=False 可只播一次（部分版本循环策略不同，重要状态变化仍用原生动画层）。
- GIF 是图片层，不能逐元素动画；要随主体运动的标注/文字用原生对象叠在上层并单独 anim。
- 不要让 GIF 盖住文字；置于底层并加 overlay/暗角；如做局部光斑，生成透明/黑底叠加图（若 motion 不支持透明背景，用深色底 + cover 或 Pillow 处理）。
- 文件体积：帧数多/尺寸大迅速膨胀；先用小尺寸/少帧，再按需提高；预览联系表只取首帧即可，不影响 pptx 内嵌动态。

## 7. 五个可复用的电影感配方（全部原生动画 + GIF）

1. **开场光扫**：全幅 aurora/light_sweep GIF + 暗 overlay；kicker fade 先入；title 两行先后 flyIn bottom（overshoot 0.7，延迟 100/120ms）；一条细线/色块 wipe 从左展开；页码/署名最后 fade；转场 Morph 到内页（共用 !!title/!!kicker/!!accent）。
2. **从全局推入细节**：封面 `!!hero-img` 占右半，内页同图放大铺满并压暗；`!!hero-img` 不加入场动画仅靠 Morph 插值；内页新标注/引线/数字用 fade + zoom 错峰出现；Morph 时长 900ms。
3. **数据揭示**：标题先落；大数字 zoom（overshoot 0.5）+ 同组 pulse 一次；柱/折线/环形图按系列 fade 或逐个擦除（如果图表返回 bars，逐条 wipe/fade 错峰 80ms）；注释在数据后 150ms fade；最后来源小字。不要给每条柱子同时加 bounce。
4. **对比转场**：旧状态先完整呈现；click 后新状态色块/图片 wipe 覆盖或淡入，旧标签 fadeOut，新标签 after 落位；用一个贯穿的 `!!accent` 色条 Morph 从旧位置滑到新位置表达“改变”。
5. **收尾回响**：回扣封面构图（共享 !!title/!!kicker/!!accent），主视觉 GIF 减速/变暗（可用静态图/不同 GIF），只剩一句行动 + 署名；最后一条 fade 后长 hold；不要停在空泛“谢谢”。

## 8. 兼容性与自检清单

- **写在库里的不变量**（由 ppt_motion 保证）：p:sld 子元素顺序 cSld→clrMapOvr→transition→timing→extLst；不写空 timing；cTn@id 页内唯一；spTgt@spid 必须指向本页真实形状；transition 每页最多一个；Morph 用 AlternateContent/Fallback。
- **库不能保证的**：真实客户端的 Morph/overshoot 表现、GIF 播放策略、自动换片在用户 WPS 版本的行为、字体替换造成的断行/溢出。交付说明必须诚实。
- **自检**：`from guncat_office.ppt_motion import validate_motion; report = validate_motion("out.pptx")`；阅读 warnings；确认角色名唯一、!! 配对连续、动画目标存在、每页时间线合理；`inspect_pptx` 回读内容；预览 PNG 检查静态构图；用 view_image 看动画前后关键帧无法从静态图得到——至少检查动画清单/时间线，并告知用户建议实际放映确认。
- **不要用动画掩盖烂构图**：遮住动画后页面仍然好看、层级清晰、有焦点，才算设计成立。

## 9. 进阶：给已有 pptx 加动画

若用户给一份现成 .pptx 要求“动起来/加转场”，保留其原生形状与内容，用：
```python
from guncat_office.ppt_motion import compile_pptx, read_animations
from guncat_office.ppt import inspect_pptx
print(inspect_pptx("input.pptx"))   # 查每页 shape 名称/id
spec = {"defaults": {"durationMs": 520, "direction": "bottom"},
        "slides": {"1": {"transition": {"effect": "morph", "durationMs": 850, "advanceAfterMs": 6000},
                         "animations": [{"target": "标题", "effect": "fade", "trigger": "afterPrev", "durationMs": 600}]}}}
compile_pptx("input.pptx", "animated.pptx", spec)
```
（也可用 apply_motion(prs, slide_specs) 在自建 Deck 里注入；target 支持 shape id、name 或 {"text": "..."}。）对外来文件先备份；保留未改内容；写清改动了哪些页；不要静默破坏原有母版/动画（compile 会替换该页 timing/transition，若要保留原动画则不要对它编译）。

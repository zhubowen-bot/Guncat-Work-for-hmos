---
name: design-system
description: >-
  当用户要用某个品牌气质设计界面、需要生成或应用 DESIGN.md 设计规范、挑选或组合设计系统，或要从 68 个品牌参考中提取色彩、字体、间距、圆角、阴影与动效规则时使用。覆盖品牌检索、规范骨架生成、对比度校验与 HTML 落地；不照抄品牌 Logo、专有字体或整站素材，不安装外部依赖。
metadata:
  guncat:
    title: 品牌设计系统 DESIGN.md
    category: design
    interactive: false
    resources:
      "references/design-md-format.md": "DESIGN.md 的 11 章格式、token 派生、对比度基线、品牌选择/组合与反照抄落地规范"
      "references/brand-catalog.md": "68 个品牌目录：分类、风格描述、适用场景与使用方式"
      "references/brands/claude.md": "Claude 品牌参考：温暖赤陶色调，干净编辑式布局（适用：AI 产品、对话界面）"
      "references/brands/cohere.md": "Cohere 品牌参考：鲜艳渐变，数据丰富的仪表盘美学（适用：企业 AI 平台、数据面板）"
      "references/brands/elevenlabs.md": "ElevenLabs 品牌参考：暗色电影感 UI，音频波形美学（适用：音频/语音产品、媒体工具）"
      "references/brands/minimax.md": "Minimax 品牌参考：大胆暗色界面，霓虹点缀（适用：AI 模型平台、深色科技产品）"
      "references/brands/mistral.ai.md": "Mistral AI 品牌参考：法式工程极简，紫色调（适用：AI/ML 平台、技术产品）"
      "references/brands/ollama.md": "Ollama 品牌参考：终端优先，单色简约（适用：CLI 工具、本地化产品）"
      "references/brands/opencode.ai.md": "OpenCode AI 品牌参考：开发者中心暗色主题（适用：编码平台、开发者工具）"
      "references/brands/replicate.md": "Replicate 品牌参考：干净白色画布，代码优先（适用：API 平台、ML 工具）"
      "references/brands/runwayml.md": "RunwayML 品牌参考：电影感暗色 UI，媒体丰富布局（适用：视频/创意工具、媒体平台）"
      "references/brands/together.ai.md": "Together AI 品牌参考：技术蓝图风格设计（适用：AI 基础设施、技术平台）"
      "references/brands/voltagent.md": "VoltAgent 品牌参考：虚空黑画布，翡翠绿点缀，终端原生（适用：Agent 框架、开发者工具）"
      "references/brands/x.ai.md": "xAI 品牌参考：极简单色，未来主义极简（适用：AI 实验室、前沿科技）"
      "references/brands/cursor.md": "Cursor 品牌参考：流畅暗色界面，渐变点缀（适用：代码编辑器、AI 开发工具）"
      "references/brands/expo.md": "Expo 品牌参考：暗色主题，紧凑字间距，代码中心（适用：移动开发平台、React Native）"
      "references/brands/lovable.md": "Lovable 品牌参考：活泼渐变，友好开发美学（适用：AI 全栈构建器、低代码平台）"
      "references/brands/raycast.md": "Raycast 品牌参考：流畅暗色铬，鲜艳渐变点缀（适用：效率工具、启动器）"
      "references/brands/superhuman.md": "Superhuman 品牌参考：高端暗色 UI，键盘优先，紫色光晕（适用：邮件客户端、高端效率工具）"
      "references/brands/vercel.md": "Vercel 品牌参考：黑白精确，Geist 字体（适用：前端部署、开发者平台）"
      "references/brands/warp.md": "Warp 品牌参考：现代终端，暗色 IDE 风格，块状命令 UI（适用：终端工具、CLI 产品）"
      "references/brands/clickhouse.md": "ClickHouse 品牌参考：黄色点缀，技术文档风格（适用：数据库产品、分析工具）"
      "references/brands/composio.md": "Composio 品牌参考：现代暗色，彩色集成图标（适用：集成平台、工具编排）"
      "references/brands/hashicorp.md": "HashiCorp 品牌参考：企业级干净，黑白（适用：基础设施工具、企业产品）"
      "references/brands/mongodb.md": "MongoDB 品牌参考：绿叶品牌，开发者文档聚焦（适用：数据库产品、开发者文档）"
      "references/brands/posthog.md": "PostHog 品牌参考：活泼刺猬品牌，开发者友好暗色 UI（适用：产品分析、开发者工具）"
      "references/brands/sanity.md": "Sanity 品牌参考：红色点缀，内容优先编辑布局（适用：CMS、内容管理平台）"
      "references/brands/sentry.md": "Sentry 品牌参考：暗色仪表盘，数据密集，粉紫点缀（适用：监控工具、错误追踪）"
      "references/brands/supabase.md": "Supabase 品牌参考：暗色翡翠主题，代码优先（适用：BaaS 平台、开源工具）"
      "references/brands/cal.md": "Cal.com 品牌参考：干净中性 UI，开发者导向简约（适用：日程工具、预约系统）"
      "references/brands/intercom.md": "Intercom 品牌参考：友好蓝色调，对话式 UI 模式（适用：客服系统、消息平台）"
      "references/brands/linear.app.md": "Linear 品牌参考：极致极简，精确紫色点缀（适用：项目管理、工程师工具）"
      "references/brands/mintlify.md": "Mintlify 品牌参考：干净绿色点缀，阅读优化（适用：文档平台、知识库）"
      "references/brands/notion.md": "Notion 品牌参考：温暖极简，衬线标题，柔和表面（适用：知识库、协作工具、笔记）"
      "references/brands/resend.md": "Resend 品牌参考：极简暗色主题，等宽字体点缀（适用：邮件 API、开发者工具）"
      "references/brands/zapier.md": "Zapier 品牌参考：温暖橙色，友好插画驱动（适用：自动化平台、集成工具）"
      "references/brands/airtable.md": "Airtable 品牌参考：多彩友好，结构化数据美学（适用：数据管理、表格工具）"
      "references/brands/clay.md": "Clay 品牌参考：有机形状，柔和渐变，艺术指导布局（适用：创意机构、设计作品集）"
      "references/brands/figma.md": "Figma 品牌参考：鲜艳多色，活泼又专业（适用：设计工具、协作平台）"
      "references/brands/framer.md": "Framer 品牌参考：大胆黑蓝，动效优先，设计前沿（适用：网站构建器、设计工具）"
      "references/brands/miro.md": "Miro 品牌参考：明亮黄色点缀，无限画布美学（适用：协作白板、头脑风暴）"
      "references/brands/webflow.md": "Webflow 品牌参考：蓝色点缀，精致营销网站美学（适用：可视化建站、营销页面）"
      "references/brands/binance.md": "Binance 品牌参考：大胆币安黄配单色，交易大厅紧迫感（适用：交易平台、加密产品）"
      "references/brands/coinbase.md": "Coinbase 品牌参考：干净蓝色身份，信任聚焦，机构感（适用：金融产品、合规平台）"
      "references/brands/kraken.md": "Kraken 品牌参考：紫色点缀暗色 UI，数据密集仪表盘（适用：交易平台、数据面板）"
      "references/brands/mastercard.md": "Mastercard 品牌参考：暖奶油编辑风，大圆角与圆形影像，信号橙点缀，轨道弧线（适用：支付品牌、会员运营、高端金融展示）"
      "references/brands/revolut.md": "Revolut 品牌参考：流畅暗色界面，渐变卡片，金融科技精确（适用：数字银行、金融 App）"
      "references/brands/stripe.md": "Stripe 品牌参考：标志性紫色渐变，font-weight 300 优雅（适用：支付页面、SaaS 定价页）"
      "references/brands/wise.md": "Wise 品牌参考：明亮绿色点缀，友好清晰（适用：转账工具、国际化产品）"
      "references/brands/airbnb.md": "Airbnb 品牌参考：温暖珊瑚色调，摄影驱动，圆角 UI（适用：旅行市场、预订平台）"
      "references/brands/meta.md": "Meta 品牌参考：摄影优先，二元明暗表面，Meta 蓝 CTA（适用：科技零售、品牌展示）"
      "references/brands/nike.md": "Nike 品牌参考：单色 UI，大写 Futura，全出血摄影（适用：运动品牌、产品展示）"
      "references/brands/shopify.md": "Shopify 品牌参考：暗色优先电影感，霓虹绿点缀，超轻展示字体（适用：电商平台、商家工具）"
      "references/brands/apple.md": "Apple 品牌参考：高端留白，SF Pro 字体，电影感图片（适用：消费电子、高端产品展示）"
      "references/brands/ibm.md": "IBM 品牌参考：Carbon 设计系统，结构化蓝色调（适用：企业技术、B2B 产品）"
      "references/brands/nvidia.md": "NVIDIA 品牌参考：绿黑能量感，技术力量美学（适用：GPU/硬件产品、技术平台）"
      "references/brands/pinterest.md": "Pinterest 品牌参考：红色点缀，瀑布流网格，图片优先（适用：图片社区、灵感收集）"
      "references/brands/playstation.md": "PlayStation 品牌参考：三表面通道布局，青色悬停缩放交互（适用：游戏平台、娱乐产品）"
      "references/brands/spacex.md": "SpaceX 品牌参考：极简黑白，全出血图片，未来感（适用：航天科技、前沿产品）"
      "references/brands/spotify.md": "Spotify 品牌参考：鲜艳绿配暗色，粗体字，专辑封面驱动（适用：音乐/媒体产品、内容平台）"
      "references/brands/theverge.md": "The Verge 品牌参考：酸性薄荷和紫外线点缀，Manuka 展示字体（适用：科技媒体、编辑内容）"
      "references/brands/uber.md": "Uber 品牌参考：大胆黑白，紧凑字体，都市能量（适用：出行平台、本地服务）"
      "references/brands/vodafone.md": "Vodafone 品牌参考：醒目品牌红，广播级大字排版，三表面编辑布局（适用：电信/消费品牌、企业官网、投资者页面）"
      "references/brands/wired.md": "WIRED 品牌参考：纸白报纸密度，定制衬线体，墨蓝链接（适用：科技杂志、长文阅读）"
      "references/brands/bmw.md": "BMW 品牌参考：暗色高端表面，精确德国工程美学（适用：豪华品牌、汽车展示）"
      "references/brands/bugatti.md": "Bugatti 品牌参考：电影黑画布，单色严肃，纪念碑式展示字体（适用：超豪华品牌、限量产品）"
      "references/brands/ferrari.md": "Ferrari 品牌参考：明暗对比编辑风，法拉利红极致留白（适用：奢侈品牌、高端展示）"
      "references/brands/lamborghini.md": "Lamborghini 品牌参考：纯黑教堂感，金色点缀，LamboType 定制字体（适用：超跑品牌、极致奢华）"
      "references/brands/renault.md": "Renault 品牌参考：鲜艳极光渐变，NouvelR 专属字体，零圆角按钮（适用：汽车品牌、法式设计）"
      "references/brands/tesla.md": "Tesla 品牌参考：极致减法，电影感全视口摄影，Universal Sans（适用：电动车、科技产品、极简展示）"
      "scripts/design_system.py": "离线 CLI：list/search/show/tokens/scaffold/validate/contrast（python3 ... --help）"
---

# 品牌设计系统（DESIGN.md）

把「想要某个品牌的高级感」翻译成**项目自己的、可执行、可验证**的设计规范，再落到 HTML/界面。

- **交付物**：项目根目录的 `DESIGN.md`（色彩/字体/间距/圆角/阴影/组件/动效/Do-Don't/响应式/Agent 指南），以及按需生成的单文件 HTML（配合 `html` 技能）。
- **本质**：不是复制一份品牌官网，而是提取**可迁移的规则**，用开源替代字体、自有内容与合规素材重建。

## 何时用 / 不适用

| 用 | 不用 |
|---|---|
| 「做一个像 Stripe / Linear / Airbnb 的页面」「暗色科技感官网」 | 只改现有页面的一个文案/小样式 → 直接改 HTML |
| 「生成 DESIGN.md / 设计规范 / Design Tokens」 | 后端接口、数据库、账号系统、部署发布 |
| 「帮我选个设计系统」「把两个品牌风格结合」 | 要求使用品牌官方 Logo/专有字体/原站图片或宣称官方出品 → 明确拒绝并说明边界 |
| 「按这份 DESIGN.md 做页面」「检查页面是否符合规范」 | 需要真实截图/浏览器渲染验收 → 本环境无浏览器，交付后由用户浏览器目检 |

## 必须先守住的边界（硬规则）

1. **风格转译 ≠ 照抄**：只用可迁移规则（色板角色、字体层级、间距/圆角/阴影尺度、组件状态、护栏）；**不得**复制品牌 Logo、商标、专有字体文件、原站图片/视频/插画/图标或整站版式；不把品牌名写进页面标题/页脚暗示官方关系；交付说明写明「风格灵感来源，非官方出品」。
2. **唯一事实源**：页面里的色值、字体角色、字号、间距、圆角、阴影、动效必须来自 DESIGN.md，或由其 token 派生；页面里发现缺失值 → 先改 DESIGN.md 并重验，再改页面。
3. **专有字体不落地**：品牌参考里的 sohne-var/Manuka/NouvelR 等专有字体只作为角色与气质依据；实际使用参考中的开源替代 + 系统 fallback + CJK 中文栈；**不**把外部字体 CDN 作为唯一来源、不下载/分发未授权字体。
4. **先验算再落地**：正文与背景 ≥ 4.5:1；大字（≥24px 常规或 ≥18.66px 粗体）与 UI 图形 ≥ 3:1；低对比品牌色只做装饰/大字，不做正文与小字。所有关键组合写进 `guncat-contrast` 块或用 `contrast` 实测。
5. **默认一个主品牌，组合上限 2 个（一主一辅）**：组合必须写清主/辅与取舍，不能两套完整规范硬拼；冲突按「可访问性 > 主参考 > 个人喜好」裁决并记录。
6. **不安装外部脚本/包**：所有步骤用本地文件 + 随包 Python（仅标准库）完成；不用 npx/npm/外部 CLI/在线生成器。本技能自带品牌资料全部离线，无需联网。
7. **不假装验收**：脚本只做静态/规则/对比度校验；渲染、字体加载、交互与真实移动端效果必须由用户在浏览器目检，交付时如实标注「未自动验证」。

## 工具入口（第一步：解压资源）

调用 `extract_skill_assets('design-system')`，技能目录释放到工作区 `.skills/design-system/`；之后在 `shell`/`run_python` 中运行：

```bash
python3 .skills/design-system/scripts/design_system.py <子命令> [参数]
```

| 子命令 | 用途 | 示例 |
|---|---|---|
| `list` | 列出全部 68 个品牌（可按分类/id 过滤） | `... list --category 金融` |
| `search` | 按中文气质/行业/品牌词离线打分检索 | `... search 暗色 科技感 --limit 5` |
| `show` | 摘要（色板/字体/Do/Don't）；`--section N` 看原文；`--json` | `... show stripe --section 4` |
| `tokens` | 导出品牌色板为 `--color-*` CSS 变量 / JSON | `... tokens stripe --format css` |
| `scaffold` | 生成项目 DESIGN.md 骨架（真实 token + 对比度基线） | `... scaffold --brand stripe --project "Acme Pay" --out DESIGN.md` |
| `validate` | 校验章节/token 覆盖/对比度声明 | `... validate DESIGN.md --strict` |
| `contrast` | WCAG 2.x 对比度（单组或 `--pair` 多组） | `... contrast --pair "正文=#061b31,#ffffff"` |

可用 `--help` 查完整参数；脚本不联网、输出 UTF-8；路径参数相对当前工作区（不允许绝对路径或 `..`）。退出码：0 成功/通过；1 校验或对比度未通过；2 参数/路径/业务错误（错误信息可读）。

## 工作流

### Step 1 — 明确需求，选择品牌（决策树）

1. **用户给了品牌名/参考链接** → `show <brand>` 解析（支持名称模糊匹配：`stripe`、`linear`→`linear.app`、`mistral`→`mistral.ai`、`xAI`）。若用户同时有自家品牌规范/Logo/色板/brief → **以用户资产为准**，参考品牌只作辅助，不覆盖自家规范。
2. **用户描述气质或行业**（「暗色科技感」「温暖友好」「金融但不要蓝」「高端汽车」）→ 运行 `search <关键词...>`（多个词用空格分隔，中文/英文/品牌名皆可），从结果中挑 **2–3 个候选**给用户：每个一行写清「风格差异 + 适合什么 + 代表主色/字体气质」，让用户选或确认；用户说「你直接定」才自作主张。
3. **模糊需求**（「帮我选个设计系统」「看起来高级就行」）→ 最多问 2–3 个关键问题：产品类型/受众、亮暗偏好、是否已有品牌色或素材；已有方向就默认亮色、保守中性，不要反复追问。
4. **没有合适品牌** → 用 `list` 浏览 68 个；或用「提炼型」自创（见 `references/design-md-format.md` §6.2）：从 2–3 个参考各取一个原则，自己写完整 token 并逐项验算，不把多份完整规范装进同一 DESIGN.md。
5. **项目根已有 DESIGN.md** → 先读它并告知将更新/覆盖哪些内容，得到确认再写入；`scaffold` 默认不覆盖已存在文件（需显式 `--force`）。不要擅自重置用户既有规范。

**常用选型速查**（最终以 `search` 结果与用户偏好为准；完整表见 `references/brand-catalog.md`）：

| 气质/行业 | 可先看 |
|---|---|
| 暗色科技、开发者工具 | Linear、Cursor、Vercel、Supabase、Raycast、Sentry、Warp、Resend |
| 高端编辑、奢华、汽车 | Apple、Ferrari、BMW、Lamborghini、Bugatti、Mastercard、Vodafone、The Verge |
| 温暖亲和、圆角、友好 | Airbnb、Notion、Claude、Zapier、Cal.com、Intercom、Lovable |
| 金融支付、信任、机构感 | Stripe、Coinbase、Revolut、Wise、Mastercard、Binance |
| 数据密集、仪表盘、监控 | Sentry、Kraken、PostHog、Cohere、IBM、Airtable |
| 开发者文档、阅读优化 | Mintlify、HashiCorp、ClickHouse、MongoDB、Notion |
| 活泼多彩、创意工具 | Figma、Framer、Spotify、Miro、Webflow、Lovable |
| 极简黑白、克制的未来感 | Vercel、SpaceX、Linear、Uber、Nike、xAI |

### Step 2 — 深读品牌参考（只读需要的部分）

`show <id> --json` 取结构化摘要；`show <id> --section 4` 看组件原文；需要完整规则时直接 `read_file` 技能内的 `references/brands/<id>.md`。优先看：

- §1 Visual Theme → 提炼 1 个**签名元素**（如 Stripe 的轻字重 + 蓝调多层阴影、Mastercard 的大圆角与轨道弧线、Linear 的极致吞吐感），不要整站模仿版式；
- §2 Color Palette → 哪些是页面/表面、哪些是文字、哪些只是装饰/阴影/渐变；只有适合文字与背景的组合才进对比度基线；
- §3 Typography → 字体角色、字重/字距/行高与字号层级，以及参考给出的开源替代与 fallback；
- §4 Components、§5 Layout/Radius、§6 Depth → 直接可用的尺寸/圆角/阴影值；
- §7 Do's and Don'ts（部分品牌缺失）→ 品牌护栏；§9 的 prompt 示例只作参考，不要原样当页面。

### Step 3 — 生成或编写 DESIGN.md

**快速路径（推荐）**：

```bash
python3 .skills/design-system/scripts/design_system.py scaffold \
  --brand <id> --project "<项目名>" \
  --brief "<面向谁、什么场景、什么气质、已有品牌资产>" \
  --out DESIGN.md
```

`scaffold` 会按 `references/design-md-format.md` 生成 11 章中文规范：§1 氛围摘录、§2 **真实色板 token 表 + 已验算对比度块**、§3 字体角色/替代提示 + 字号层级表、§4 组件清单与交互红线、§5 间距/栅格/圆角摘录、§6 阴影/层级、§7 动效基线、§8 品牌 Do/Don't + 项目护栏、§9 响应式、§10 Agent 指南；通常 8k–19k 字符。**它只是骨架**，交付前必须人工精修：

1. **§0/§1**：把 brief 写成项目定位 + 一个签名元素；参考摘录保留但标明出处，不要把英文整段当页面文案。
2. **§2**：删掉与项目无关或低对比的色；确认对比度块里的组合确实用于文字/背景（scaffold 按名称启发式挑 1–3 组，可能把 accent/语义色当作候选，需人工复核角色）；未测组合用 `contrast` 实测后补/改。
3. **§3**：把专有字体全部替换为开源/系统栈，补 CJK fallback（如 `"PingFang SC", "Microsoft YaHei", "Noto Sans SC"`）；桌面超大字号写进 `clamp()` 规则。
4. **§4**：按项目真实组件增删行；为主按钮/主链接写明取哪个已验证配色；每类交互组件保留五态要求。
5. **组合品牌**：按 `references/design-md-format.md` §6.2 改写 §0「主参考/辅参考/取舍」，只保留一个主强调色与一套字体角色，组合后的对比度重新验算。
6. 若用户给了自家规范/品牌色：以自家 token 为准写 DESIGN.md，参考品牌只保留可迁移的版式/动效/组件原则；不要硬套参考品牌色。

手写亦可：按 `references/design-md-format.md` §2 的章节表与 §9 最小模板写；每章都要有**可执行值或规则**，不要只写「高级、简洁、留白」这类空话。

### Step 4 — 校验规范（必做）

```bash
extract_skill_assets('design-system')   # 已解压可跳过
python3 .skills/design-system/scripts/design_system.py validate DESIGN.md --strict
# 或程序化读取：
python3 .skills/design-system/scripts/design_system.py validate DESIGN.md --json
```

- `validate` 检查：9 个必需章节（theme/colors/typography/components/layout/depth/do/responsive/prompt）+ 动效为建议项；有效 HEX 数量；字体/间距/圆角/阴影/动效/组件/响应式覆盖；`guncat-contrast` JSON 合法性与每组实测比值。`--strict` 下警告也失败。
- 新组合/微调颜色：`... contrast --pair "正文=#061b31,#ffffff" --pair "次级=#64748d,#ffffff"`；大字加 `--large`，UI 图形加 `--ui`；自定义门槛 `--min-ratio 4.5`。失败退出码 1。
- 不确定字号是否算大字：按 WCAG「≥24px 常规或 ≥18.66px 粗体」才可用 3:1；中文小字/说明/表单提示一律按 4.5:1。
- 校验通过 ≠ 好看/好读：还要过 Step 6 的目检清单；`validate` 不检查品牌资产盗用、审美与实际渲染。

### Step 5 — 应用到 HTML / 界面

先按 `html` 技能搭页面（`extract_skill_assets('html')` → 读其 SKILL.md）；DESIGN.md 负责「长什么样」，html 技能负责「怎么手写单文件、自检与交付」。固定顺序：

1. 写「视觉方向 + 本次用到的 token 清单」；不要先写代码再补规范。
2. `tokens <id> --format css` 导出原始色板粘到 `:root`（或按 DESIGN.md §2.1 手写），再派生语义别名（`--surface-page`、`--text-body`、`--accent`、`--border-default`、`--focus-ring` 等）；不得引入 §2.1 之外的新 HEX（中性色/透明叠加除外）。
3. 布局/间距/圆角/阴影取 §5/§6；字体角色取 §3；组件实现 default/hover/focus-visible/active/disabled 五态，触控 ≥ 44px，focus 环 2px 高对比；动效按 §7（微交互 120–200ms、入场 400–600ms、每页 1–2 个锚点）并写 `@media (prefers-reduced-motion: reduce)`。
4. 响应式按 §9 断点（默认移动 <640 / 平板 640–1024 / 桌面 1024–1280 / 大屏 >1280），大字号 `clamp()`，窄屏不横向溢出。
5. 单文件 HTML：内联 CSS/JS；不引外部 CSS/JS/字体 CDN 强依赖；不引用未授权品牌图片/Logo/字体；数据/文案如为示例须标注。
6. 自检：`python3 .skills/html/scripts/check_html.py <page>.html --strict`；回看 DESIGN.md §8 逐条勾；最后请用户在浏览器打开（桌面/手机宽）目检，交付说明写清未自动验证项。

页面示例（Stripe 风格 token 起步，实际以 DESIGN.md 为准）：

```css
:root {
  --color-stripe-purple: #533afd;   /* 主 CTA / link（白底 5.9:1，可作正文） */
  --color-deep-navy: #061b31;        /* 标题 */
  --color-pure-white: #ffffff;       /* 页面底色 */
  --color-body-slate: #64748d;       /* 正文次级（白底 4.75:1，仅 ≥16px 正文） */
  --color-border-default: #e5edf5;   /* 边框（非文字，不做正文） */
  --accent: var(--color-stripe-purple);
  --focus-ring: var(--color-stripe-purple);
}
```

### Step 6 — 验收与交付

- 规范侧：`validate DESIGN.md --strict` 通过（或如实列出未消除的警告及原因）；对比度全部实测；专有字体已替换；品牌资产零复制。
- 页面侧：`check_html.py --strict` 通过；用户在浏览器目检响应式/焦点/动效/reduced-motion；不声称「已截图验证」。
- 交付说明：DESIGN.md 路径；灵感品牌与「非官方」声明；用到的关键 token/字体替代；已测对比度；未验证项（真实字体渲染、移动端真机、浏览器兼容等）。最终回复简洁（不倾倒长代码与整篇规范），给出打开方式与下一步建议。
- 修改已有规范：先 `read_file` 读当前 DESIGN.md 与相关页面；小改直接改 token 并同步页面；大改先说明影响面（改 DESIGN.md → token → 页面 → 重新 validate/contrast/check_html）。不要凭记忆重写用户文件。

## 品牌参考资产说明

- 全部 68 个品牌在 `references/brands/<id>.md`（与 `references/brand-catalog.md` 一一对应，含 Mastercard、Vodafone；清单由 `list --json` 可机读核对）。原文为英文社区分析，保留完整深度供深读；不是品牌官方规范。
- 每个品牌文件约 4k–30k 字符（个别超过 20k 字符，按原文完整保留，便于查阅完整 token 与组件细节）；日常用 `show --json`/`--section` 按需读取，不必整篇塞入上下文。
- 所有资源均在 frontmatter 的 `metadata.guncat.resources` 登记；`load_skill('design-system', '<path>')` 读取，`extract_skill_assets('design-system')` 一次释放。
- 品牌资料会随上游更新；不要自行编造未在文件中的品牌色/字体名。发现参考文件缺失/损坏：以 `list` 的 `missing_files` 与报错为准，告知用户，不要猜测补写。

## 参考文件导航

| 文件 | 何时读 |
|---|---|
| `references/brand-catalog.md` | 选型/浏览：68 品牌按行业分类、风格、适用场景；使用边界 |
| `references/design-md-format.md` | 写/改/校验 DESIGN.md：11 章结构、token 命名与派生、对比度基线、品牌选择/组合、反照抄红线、落地与失败模式 |
| `references/brands/<id>.md` | 深读单个品牌：§1 氛围、§2 完整色板（含 rgba/渐变/阴影色）、§3 字体层级、§4 组件、§5 间距/圆角、§6 层级、§7 护栏、§9 Prompt 示例 |
| `scripts/design_system.py` | 上述全部 CLI；`--help` / 子命令 `--help` |

## 常见反模式（出现即返工）

| 反模式 | 为什么错 | 正确做法 |
|---|---|---|
| 把品牌官网版式/文案/图片整套搬来 | 照抄且常侵权；页面失去项目自身任务 | 只取可迁移规则 + 签名元素；自有内容与构图 |
| 把品牌 Logo/专有字体文件放进页面或 CSS | 商标/字体授权风险 | 用文字标 + 开源替代/系统栈；不声称官方 |
| 一份规范混 2 个以上强品牌 | 色彩/字体/圆角哲学打架，成品像拼贴 | 一主一辅上限；提炼型重写 token 并验算 |
| DESIGN.md 写一套、页面用另一套（含自造灰/黑/圆角） | 规范漂移，无法验收 | 页面 CSS 只引用 DESIGN.md token；改动先回写规范 |
| 只写「现代、简洁、高级、留白」 | 空话不可执行，Agent 只能瞎猜 | 每章给具体值/范围/规则/状态/示例 |
| 把低对比品牌色/浅灰做正文或按钮文字 | 可读性/合规失败 | `contrast` 实测；低对比色仅装饰/大字；加深或用深色文字 |
| 引 Google Fonts 等在线字体作唯一字体来源 | 离线/隐私/加载失败即破版 | 开源可自托管或系统字体栈 + 完整 fallback + 中文栈 |
| 声称「已截图验证/移动端完美」 | 本环境无浏览器/截图，无法核实 | 如实写「静态校验通过，渲染待用户浏览器目检」 |
| 未经确认覆盖项目已有 DESIGN.md | 丢失用户既有规范 | 先读、说明影响、确认后再写；必要时备份旧版 |
| 用 npm/npx/外部安装脚本 | 本环境不可用且引入供应链风险 | 仅用随包 68 份本地参考 + 标准库脚本 |

# 品牌设计参考目录

68 个品牌的设计语言参考（社区整理的设计分析，非品牌官方规范）。每个品牌对应一份本地离线文件：`references/brands/<brand_id>.md`，包含 9 大章节（视觉主题、色板、字体、组件、布局、层级、Do/Don't、响应式、Agent Prompt）+ 本技能补充的动效/交互规范。

## 使用方式

- 检索：`python3 .skills/design-system/scripts/design_system.py search 暗色 科技感`（中文气质/行业词离线打分）
- 查看：`show stripe` 看摘要与色板；`show stripe --section 4` 看组件原文
- 导出 token：`tokens stripe --format css` → `:root { --color-* }`
- 生成项目规范：`scaffold --brand stripe --project "Acme Pay" --out DESIGN.md`
- 校验规范：`validate DESIGN.md --strict`；对比度：`contrast --pair "正文=#fg,#bg"`

## 边界（先读）

1. **参考不等于官方规范**：品牌名称、商标、Logo、专有字体、图片与版式归各自权利人所有；本目录仅用于学习与风格转译，不得把参考中的品牌资产复制进交付物，也不得声称页面由该品牌官方出品。
2. **提取规则，不照抄页面**：可迁移的是色板角色、字体层级、间距/圆角/阴影尺度、组件状态与设计护栏；落地时用 open-source/系统 fallback 替代专有字体，用项目自己的内容与版式重建。
3. **一个项目一条主线**：默认只选 1 个主品牌参考；需要组合时按 `references/design-md-format.md` 的「品牌组合」段拆分主/辅角色并记录取舍。
4. **落地优先用中文规范**：品牌原文为英文，`scaffold` 会生成中文结构 + 自动提取的真实 token + 对比度基线；以生成后的 `DESIGN.md` 作为项目唯一事实源，并按其 §10 自检。

## AI & LLM 平台

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Claude | `claude` | 温暖赤陶色调，干净编辑式布局 | AI 产品、对话界面 |
| Cohere | `cohere` | 鲜艳渐变，数据丰富的仪表盘美学 | 企业 AI 平台、数据面板 |
| ElevenLabs | `elevenlabs` | 暗色电影感 UI，音频波形美学 | 音频/语音产品、媒体工具 |
| Minimax | `minimax` | 大胆暗色界面，霓虹点缀 | AI 模型平台、深色科技产品 |
| Mistral AI | `mistral.ai` | 法式工程极简，紫色调 | AI/ML 平台、技术产品 |
| Ollama | `ollama` | 终端优先，单色简约 | CLI 工具、本地化产品 |
| OpenCode AI | `opencode.ai` | 开发者中心暗色主题 | 编码平台、开发者工具 |
| Replicate | `replicate` | 干净白色画布，代码优先 | API 平台、ML 工具 |
| RunwayML | `runwayml` | 电影感暗色 UI，媒体丰富布局 | 视频/创意工具、媒体平台 |
| Together AI | `together.ai` | 技术蓝图风格设计 | AI 基础设施、技术平台 |
| VoltAgent | `voltagent` | 虚空黑画布，翡翠绿点缀，终端原生 | Agent 框架、开发者工具 |
| xAI | `x.ai` | 极简单色，未来主义极简 | AI 实验室、前沿科技 |

## 开发工具 & IDE

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Cursor | `cursor` | 流畅暗色界面，渐变点缀 | 代码编辑器、AI 开发工具 |
| Expo | `expo` | 暗色主题，紧凑字间距，代码中心 | 移动开发平台、React Native |
| Lovable | `lovable` | 活泼渐变，友好开发美学 | AI 全栈构建器、低代码平台 |
| Raycast | `raycast` | 流畅暗色铬，鲜艳渐变点缀 | 效率工具、启动器 |
| Superhuman | `superhuman` | 高端暗色 UI，键盘优先，紫色光晕 | 邮件客户端、高端效率工具 |
| Vercel | `vercel` | 黑白精确，Geist 字体 | 前端部署、开发者平台 |
| Warp | `warp` | 现代终端，暗色 IDE 风格，块状命令 UI | 终端工具、CLI 产品 |

## 后端、数据库 & DevOps

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| ClickHouse | `clickhouse` | 黄色点缀，技术文档风格 | 数据库产品、分析工具 |
| Composio | `composio` | 现代暗色，彩色集成图标 | 集成平台、工具编排 |
| HashiCorp | `hashicorp` | 企业级干净，黑白 | 基础设施工具、企业产品 |
| MongoDB | `mongodb` | 绿叶品牌，开发者文档聚焦 | 数据库产品、开发者文档 |
| PostHog | `posthog` | 活泼刺猬品牌，开发者友好暗色 UI | 产品分析、开发者工具 |
| Sanity | `sanity` | 红色点缀，内容优先编辑布局 | CMS、内容管理平台 |
| Sentry | `sentry` | 暗色仪表盘，数据密集，粉紫点缀 | 监控工具、错误追踪 |
| Supabase | `supabase` | 暗色翡翠主题，代码优先 | BaaS 平台、开源工具 |

## 效率 & SaaS

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Cal.com | `cal` | 干净中性 UI，开发者导向简约 | 日程工具、预约系统 |
| Intercom | `intercom` | 友好蓝色调，对话式 UI 模式 | 客服系统、消息平台 |
| Linear | `linear.app` | 极致极简，精确紫色点缀 | 项目管理、工程师工具 |
| Mintlify | `mintlify` | 干净绿色点缀，阅读优化 | 文档平台、知识库 |
| Notion | `notion` | 温暖极简，衬线标题，柔和表面 | 知识库、协作工具、笔记 |
| Resend | `resend` | 极简暗色主题，等宽字体点缀 | 邮件 API、开发者工具 |
| Zapier | `zapier` | 温暖橙色，友好插画驱动 | 自动化平台、集成工具 |

## 设计 & 创意工具

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Airtable | `airtable` | 多彩友好，结构化数据美学 | 数据管理、表格工具 |
| Clay | `clay` | 有机形状，柔和渐变，艺术指导布局 | 创意机构、设计作品集 |
| Figma | `figma` | 鲜艳多色，活泼又专业 | 设计工具、协作平台 |
| Framer | `framer` | 大胆黑蓝，动效优先，设计前沿 | 网站构建器、设计工具 |
| Miro | `miro` | 明亮黄色点缀，无限画布美学 | 协作白板、头脑风暴 |
| Webflow | `webflow` | 蓝色点缀，精致营销网站美学 | 可视化建站、营销页面 |

## 金融科技 & 支付

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Binance | `binance` | 大胆币安黄配单色，交易大厅紧迫感 | 交易平台、加密产品 |
| Coinbase | `coinbase` | 干净蓝色身份，信任聚焦，机构感 | 金融产品、合规平台 |
| Kraken | `kraken` | 紫色点缀暗色 UI，数据密集仪表盘 | 交易平台、数据面板 |
| Mastercard | `mastercard` | 暖奶油编辑风，大圆角与圆形影像，信号橙点缀，轨道弧线 | 支付品牌、会员运营、高端金融展示 |
| Revolut | `revolut` | 流畅暗色界面，渐变卡片，金融科技精确 | 数字银行、金融 App |
| Stripe | `stripe` | 标志性紫色渐变，font-weight 300 优雅 | 支付页面、SaaS 定价页 |
| Wise | `wise` | 明亮绿色点缀，友好清晰 | 转账工具、国际化产品 |

## 电商 & 零售

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Airbnb | `airbnb` | 温暖珊瑚色调，摄影驱动，圆角 UI | 旅行市场、预订平台 |
| Meta | `meta` | 摄影优先，二元明暗表面，Meta 蓝 CTA | 科技零售、品牌展示 |
| Nike | `nike` | 单色 UI，大写 Futura，全出血摄影 | 运动品牌、产品展示 |
| Shopify | `shopify` | 暗色优先电影感，霓虹绿点缀，超轻展示字体 | 电商平台、商家工具 |

## 媒体 & 消费科技

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| Apple | `apple` | 高端留白，SF Pro 字体，电影感图片 | 消费电子、高端产品展示 |
| IBM | `ibm` | Carbon 设计系统，结构化蓝色调 | 企业技术、B2B 产品 |
| NVIDIA | `nvidia` | 绿黑能量感，技术力量美学 | GPU/硬件产品、技术平台 |
| Pinterest | `pinterest` | 红色点缀，瀑布流网格，图片优先 | 图片社区、灵感收集 |
| PlayStation | `playstation` | 三表面通道布局，青色悬停缩放交互 | 游戏平台、娱乐产品 |
| SpaceX | `spacex` | 极简黑白，全出血图片，未来感 | 航天科技、前沿产品 |
| Spotify | `spotify` | 鲜艳绿配暗色，粗体字，专辑封面驱动 | 音乐/媒体产品、内容平台 |
| The Verge | `theverge` | 酸性薄荷和紫外线点缀，Manuka 展示字体 | 科技媒体、编辑内容 |
| Uber | `uber` | 大胆黑白，紧凑字体，都市能量 | 出行平台、本地服务 |
| Vodafone | `vodafone` | 醒目品牌红，广播级大字排版，三表面编辑布局 | 电信/消费品牌、企业官网、投资者页面 |
| WIRED | `wired` | 纸白报纸密度，定制衬线体，墨蓝链接 | 科技杂志、长文阅读 |

## 汽车

| 品牌 | brand_id | 风格描述 | 适用场景 |
|------|----------|---------|---------|
| BMW | `bmw` | 暗色高端表面，精确德国工程美学 | 豪华品牌、汽车展示 |
| Bugatti | `bugatti` | 电影黑画布，单色严肃，纪念碑式展示字体 | 超豪华品牌、限量产品 |
| Ferrari | `ferrari` | 明暗对比编辑风，法拉利红极致留白 | 奢侈品牌、高端展示 |
| Lamborghini | `lamborghini` | 纯黑教堂感，金色点缀，LamboType 定制字体 | 超跑品牌、极致奢华 |
| Renault | `renault` | 鲜艳极光渐变，NouvelR 专属字体，零圆角按钮 | 汽车品牌、法式设计 |
| Tesla | `tesla` | 极致减法，电影感全视口摄影，Universal Sans | 电动车、科技产品、极简展示 |

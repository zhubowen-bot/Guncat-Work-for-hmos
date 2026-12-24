# AGENTS.md

本文件约定本仓库AI编码代理/自动化助手流程:每次改动可落地(能构建/可追溯/文档一致/版本号不漂移).用户当次明确例外优先,否则按序执行.

## 0. 仓库速览

- HarmonyOS原生应用(ArkTS/ArkUI),入口模块entry.
- 代码entry/src/main/ets/;随包资源entry/src/main/resources/rawfile/(含"玩转应用"/技能文档/智能体提示词).
- 设备内原生执行核third_party/bettersh/iec/,作iec模块参与构建.
- 测试/离线验证test/;文档docs/.
- 构建门槛tools/build-check.ps1(调本机DevEco Studio的hvigor打HAP).

## 1. 开始前(动手前必做)

有文件改动时,动手前按序:

1. 读README.md/CONTRIBUTING.md及相关docs/.
2. git status --short查他人未提交改动;勿覆盖/回退/顺手提交无关文件.
3. 同步目标main:主目录快进本地main到PR目标仓库最新main.本仓库:git fetch origin --prune && git merge --ff-only origin/main;fork改用指向PR目标仓库的远端(通常upstream):git fetch upstream --prune && git merge --ff-only upstream/main.始终同步PR目标远端,勿依赖当前分支upstream配置或fork的origin/main;PR合并后本地main不自动更新,须及时同步.
4. 核对PR状态与目标main落地:开始/续改/判断生效前查PR state/merged(如gh pr view <n> --json state,mergedAt),git fetch <目标远端> --prune,核对<目标远端>/main(本仓库origin/main,fork upstream/main)含对应合并提交(可能刚合并未同步/未进main).open:原分支续push;merged:勿push旧分支(不进main),同步最新目标main后新开分支/PR.
5. 开放PR/issue查重:新建分支前跑python3 tooling/pr-overlap.py --repo zhubowen-bot/Guncat-Work-for-hmos --query "<关键词>" --path <预计改动文件/目录>(缺省优先upstream其次origin;无--path取当前分支相对upstream/main或origin/main改动文件;--path .全仓;--all-open列全部PR/issue;--strict机械匹配或分页不完整时退出码2).脚本仅机械筛选,须通读开放PR列表核对命中标题/正文/diff是否已有相同/相似修复.重叠勿重复开分支/PR:能补充已有PR则评论/等待;接续须基于其分支,新PR写来源/依赖;确认不重叠或原PR已关闭/合并才独立开分支.PR描述写查重结论(如"查重:无重叠""承接#25");查重失败/不完整/无法访问GitHub须汇报,不得当无重叠.
6. 建worktree与分支:每会话/任务用git worktree建独立目录/分支(如.tmp/worktrees/<topic>,分支feat|fix|docs/<topic>);新建仅用于无待续PR的新任务,已有开放PR续改(评审意见/小幅修改)沿用原worktree/分支,不另建目录/分支/PR.主目录始终在main,禁直推main;从最新main切独立分支再提PR合回.一会话/一任务一分支一PR,可多次commit;收到机器人意见/小幅修改须在原PR分支续push,禁关闭重开或另起PR.AI只在worktree改代码/提交/推送/开PR.
7. 判断改动是否影响用户可见行为/版本号/发布物/其他文档;不清先查文档/代码,不猜.无明确要求不升版本号.

## 2. 每次任务固定流程

1. 按§1开工(读文档/查status/同步main/核对PR/查重/建worktree).
2. 实现;同步受影响文档(§5);更新CHANGELOG.md(§4,仅用户可见变化;纯文档/注释/测试/构建脚本不写).
3. 按§6判定HAP构建(需要时本机跑,不通过不提交).
4. 仅跑改动相关检查(单测/tsc/docs-check等);纯文档可跳过.
5. git diff自查:调试代码/生成物/无关格式化/错别字.
6. 提交git(§7),每任务至少一个可回滚提交.
7. 按§7推送交付:推目标远端->建/更新PR(open且head SHA=本地提交)->PR评论说明本次提交;除用户明确"只本地提交/不要开PR"等例外,齐全才算完成(定义见§7).
8. 推送后按§7处理本次PR未解决评审线程;其他开放PR线程按§7向用户指出并询问.
9. 汇报:改动/构建结果(§6跳过须说明原因)/提交哈希/PR链接与评论/版本号变化/未验证项.

只读排查/无文件改动不造空提交;其余照常.

## 3. 版本号

### 默认规则

- 无人明确"发布x.y.z""同步版本号到x.y.z"时版本不变.
- CHANGELOG.md顶部用## 未发布收当前开发周期内容,不自编版本号.
- 不为changelog完整改AppScope/app.json5/Constants.APP_VERSION/README徽章.

### 明确要求升版本时

先定目标版本号与versionCode:7.x按major*100+minor*10+patch递增(7.2.0->720),用户明确值优先.偏离公式须在tooling/version-code-overrides.json的overrides登记("versionName": versionCode),本地与CI共用该可审计覆盖.同步全部位置:

|位置|同步内容|
|---|---|
|AppScope/app.json5|versionName,versionCode|
|entry/src/main/ets/common/Constants.ts|APP_VERSION|
|README.md|版本徽章,当前应用版本行,更新记录表格版本范围|
|README_EN.md|同上(英文)|
|entry/src/main/resources/rawfile/玩转应用/index.html|首页hero-sub,新功能入口,新版本子页|
|entry/src/main/resources/rawfile/玩转应用/维护指南.md|版本页记录与本次修订说明|
|CHANGELOG.md|## 未发布改## X.Y.Z(YYYY-MM-DD)|
|docs/guides/device-verification.md|"应用版本X.Y.Z"等当前版本引用|
|docs/architecture/background-keepalive.md|"适用版本"等与当前版本绑定说明(仅相关时)|

docs/releases/与docs/ALIGNMENT_STATUS.md属三端发布材料,不在单仓库同步范围,仅§3.1才处理.

同步后旧版本号全仓搜索确认无遗漏,再跑一致性检查(CI与tools/build-check.ps1也跑):

```bash
rg -n "<旧版本号>|<旧 versionCode>" --glob '!entry/build/**' --glob '!third_party/**'
python3 tooling/version-check.py --strict
```

历史发布说明(docs/releases/v6.x.md,v7.0.0.md等)与CHANGELOG.md已发布旧版本小节保持原样.

### 3.1 三端同步

docs/releases/,docs/ALIGNMENT_STATUS.md与跨平台发布说明描述PC/Android/HarmonyOS三端状态,不能由鸿蒙单仓库推断.同时满足才动:

1. 上级目录有../Guncat-Work-for-hmos,../Guncat-Work-for-android,../Guncat-Work-for-pc;
2. 改动三端均实现/确认,或用户明确要求三端对齐;
3. 已读另两仓库当前版本,CHANGELOG.md,发布说明与实际功能状态.

缺仓库或只改鸿蒙版:不动这两处,汇报"三端文档未动,因只有当前仓库改动".

三端同步:以三仓库实际状态为准,不把鸿蒙细节套PC/Android;发布说明平台差异/产物表/版本号分别核对,未实现写"—",不补想象;docs/ALIGNMENT_STATUS.md日期/三端版本/差异项按另两仓库现状改;三仓库分别提交,不在一仓库提交假装三端都改完.

## 4. CHANGELOG

CHANGELOG.md是发布记录,非工作日志.

### 写什么

- 用户可感知的新功能,行为/界面/兼容性变化.
- 已发布版本缺陷此次被修复:写清现象与最终修复,不写返工过程.
- 用户需知的限制/迁移动作/配置变化.
- 影响使用方式的性能/稳定性改进.

### 不写什么

- 仅文档/注释/README措辞/协作约定/模板/测试/构建脚本改动,未改应用行为.
- 本次开发写错又被改回:未进任何已发布版本,不属changelog.
- "按用户要求""根据反馈""AI修正了……"等过程描述.
- 纯内部重构/测试补充/构建脚本调整/注释格式变化,除非改变用户可见行为.
- 文件级流水账/堆栈/逐行实现细节;为显得丰富编造的影响/数据.

### 格式

```markdown
## 未发布

### 主题

- **短标题**:做了什么,用户会看到什么变化,有什么边界.
```

- 按主题不按文件分组;一条一件事,标题写行为,不写"优化""修复若干问题"等空话.
- 技术细节可写,只写助理解行为/边界/取舍的部分.
- 发布时## 未发布改## X.Y.Z(YYYY-MM-DD),不留"未发布".

### 判断标准

改动让用户使用时看到/用到/感受到不同才写;文档维护/流程调整/给代理的说明不属changelog.仅当前未发布版本内的开发返工不写;修复已发布版本问题则写.

## 5. 文档同步

文档是交付物.改代码前找对应文档,改完回写,不等发版.

|改动类型|通常需要同步|
|---|---|
|用户可见功能/设置项/交互变化|README.md/README_EN.md,docs/features.md,docs/guides/usage.md;发版时加"玩转应用"|
|架构/运行时/数据流|docs/architecture/对应文档|
|shell/Python/原生库|docs/architecture/release-checklist.md,docs/guides/device-verification.md,相关Python文档|
|界面截图/示意图|docs/images/;玩转应用配图放entry/src/main/resources/rawfile/玩转应用/assets/|
|版本号/发布物|§3完整清单|
|三端发布说明/三端对照|docs/releases/,docs/ALIGNMENT_STATUS.md;仅§3.1才动|
|协作流程|CONTRIBUTING.md,AGENTS.md,docs/architecture/release-checklist.md|

要求:

- 行为描述与代码一致;不留"旧版本这样做"过期段落,除非标注历史.
- 改术语/入口名/文件名时用旧词全仓搜索,连同文档/注释/提示词改.
- 中文文档用中文,README_EN.md用英文,代码注释沿用现有语言.
- 改完跑python tooling/docs-check.py --strict;坏链会让CI失败.

### README只写用户关心的结果

README是门面,非实现说明/验收清单;新增功能勿把本版细节原样堆入,以免淹没重点.改README.md/README_EN.md遵守:

- 写结果不写实现细节:只答用户三问——能得到什么/在哪用/有何边界;内部怎么做/做了多少项/改了什么样式一律不写.
- 不进README:工具子集数量与清单,goal_*/schedule_*等内部工具名,提示词档位与上游智能体逐项映射,组件数量区间(如8~14个),卡片描边/阴影/圆角/间距/布局,指标单位排版,图表留缝,逐文件改动流水账,CI/Bot工作流实现细节(workflow_run触发/令牌权限/artifact/步骤明细/脚本内联/检查项清单).需说明时写docs/features.md,docs/architecture/或docs/prompts/,README只留概述+链接.
- 不重复:同一件事不在简介/形态对比/## 能力概览/## 这是什么反复讲;不新开整节复述已有章节(如与开头简介/## 能力概览高度重合的"这是什么").新增前通读现有章节,能并入就近段落则并入.
- 克制修辞:少用粗体/破折号堆叠/感叹号/口语化形容(如"根本不出现在请求里""快车道");语气参照docs/features.md平实写法.
- 档位用列表不展开逐档差异:九档等并列项只列名称与入口;适配方式/逐档提示词差异交对应文档.
- 中英文同步:改README.md时README_EN.md同结构同粒度精简.

## 6. HAP构建

CI不装DevEco Studio,真实ArkTS编译与HAP打包须本地完成.仅改动涉及应用底层代码(ArkTS实质逻辑/ArkUI组件结构与状态/资源引用/原生层/随包库/Python运行库/应用构建配置等)才需跑,构建不通过不提交.

### 不需要跑HAP构建的改动(唯一清单,其余章节引用本节)

以下改动与应用编译/运行行为无关,不要跑HAP构建:

- 文档/注释/README/CHANGELOG/AGENTS.md/CONTRIBUTING.md/docs/提示词与技能文档/"玩转应用"页面;
- .github/workflows/**等CI配置,tooling/**,tools/**辅助脚本;
- test/**,tests/**下测试/harness/离线验证脚本与期望数据;
- 图片/图标/截图等静态资源;
- 颜色/字号/间距/圆角/样式/文案等纯视觉/文字微调;即使.ets文件,只要仅替换无害字面量/常量,未新增或修改应用逻辑,也不属底层代码;
- 只更新协作规则或文档(如AGENTS.md §7),或pre-commit自动修复仅改文件末尾换行/空行/格式的提交;即使为保持随包zip与格式化后源码字节一致而重新同步site-packages.zip,只要无功能/语义变化也不重建HAP.

疑影响编译/运行行为先读代码确认;无关就跳过,勿无谓重建/每次必跑/为保险或交差顺手构建.提交前仍按改动性质跑相关检查.

### 命令

仓库根目录:

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1
```

脚本:1.DevEco自带Node/hvigor准备工具链;2.服务层tsc;3.文档链接/随包.so/许可检查(本机有WSL rootfs时);4.assembleHap.默认路径C:\Program Files\Huawei\DevEco Studio;装在别处先改脚本顶部$deveco,不跳过构建.

### 什么时候加-Full

-Full多跑约10分钟qemu Python运行库自检,保留但非必要不跑,默认永不加;勿当例行步骤或在打包/普通引擎/脚本改动时顺手跑.涉及entry/libs/arm64-v8a,third_party/bettersh/iec,rawfile/python,entry/src/main/cpp/python,PythonService.ts或shell运行库也先只跑普通tools/build-check.ps1;能确认时不跑-Full,无需解释.仅两种考虑:用户明确要求全量自检;原生Python运行库被彻底重建/改坏,普通构建与静态检查无法确认技术栈可用需专门排查.

```powershell
powershell -ExecutionPolicy Bypass -File tools/build-check.ps1 -Full
```

### 结果

- 以脚本输出为准;成功应见BUILD SUCCESSFUL.
- 产物在entry/build/default/outputs/default/,常见entry-default-unsigned.hap;签名生效时以实际输出为准.
- 失败就修,修完重跑;失败状态不提交,不把"之前构建过"当这次通过.
- 本机确无DevEco Studio时,明确说明哪步没跑/为什么;不伪造构建结果.

### worktree首次构建:本机依赖与缓存

在.tmp/worktrees/<topic>直接跑tools/build-check.ps1常见失败多因缺.gitignore忽略的本机文件/缓存.按报错补齐(只留本机,不提交):

1. 根目录build-profile.json5:本机签名配置,来自build-profile.json5.example;缺失从主目录复制到worktree根目录,报错Cannot find project build file build-profile.json5.
2. oh_modules/须worktree内自洽:ohpm install依赖及软链真实路径均须在worktree根内.勿把整个oh_modules/或entry/oh_modules/做成指向主目录的Junction/软链,否则hvigor把worktree外模块路径当模块名,报Failed to resolve OhmUrl/EINVAL: invalid argument, mkdir '...\entry\build\...\debug\C:',或让service/IecRuntime.ets等成批arkts-no-any-unknown(模块类型未解析,非源码回归).落地:
   - 根目录oh_modules/实体复制到worktree(含.ohpm/与@ohos/,解引用内部软链,如cp -rL <主目录>/oh_modules/. <worktree>/oh_modules/);Windows无符号链接权限时cp -a建软链失败,改用解引用复制.
   - entry/oh_modules/iec指向worktree自己的third_party/bettersh/iec/platform/ohos/har,不指向主目录HAR.
   - entry/oh_modules/@luvi/lv-markdown-in指向worktree内oh_modules/.ohpm/oh_modules/@luvi/lv-markdown-in.
3. IEC HAR被.gitignore排除的构建产物:HAR在third_party/bettersh/iec/platform/ohos/har,以下产物不随新worktree checkout但主应用编译需要,可从主目录同名HAR复制(只留本机,不提交):
   - oh_modules/libiec_server.so/:HAR的native模块类型入口(目录名带.so),从同一HAR的src/main/cpp/types/libiec_server/复制整个实体目录(含Index.d.ts与oh-package.json5);缺失时libiec_server.so解析为any,IecRuntime.ets报成批Use explicit types instead of "any", "unknown" (arkts-no-any-unknown).
   - libs/arm64-v8a/libnode.so:从主目录同名HAR的libs/arm64-v8a/复制,或用原生构建流程重建.
4. hvigor工具链缓存:hvigor按sha256("<项目根目录绝对路径>:<hvigor版本>")前32位在~/.hvigor/project_caches/<hash>/workspace查工具链,worktree路径不同算出新hash致缓存缺失.新建workspace/node_modules/@ohos/,把hvigor,hvigor-ohos-plugin做成指向DevEco Studio的Junction(C:\Program Files\Huawei\DevEco Studio\tools\hvigor\hvigor与...\hvigor-ohos-plugin);hvigor版本读自DevEco tools/hvigor/hvigor/package.json.缺失报Cannot find module '@ohos/hvigor-ohos-plugin'.两者须保持Junction勿复制,否则加载两份hvigor实例,报The root node is not yet available for build.

主目录能构建不代表新worktree能构建(hvigor缓存按项目根路径隔离).

## 7. Git提交与PR

### 交差铁律:本地提交不算完成,必须推送并开PR

1. 完成定义:除用户明确"只本地提交/不要开PR"等例外,有文件改动须:验证通过->提交->推目标远端->建/更新PR->PR下发本次提交说明评论;停于本地提交/push失败/PR未建/未评论均不算,勿当交付结果.
2. 推送并开PR:默认直接建PR(标题Conventional Commits;描述按模板写改动/原因/验证或构建证明/影响面/自查/未验证项),核对PR open且head SHA=本地提交;勿留给用户.
3. 凭据失败先换通道:git push/fetch报schannel/SEC_E_NO_CREDENTIALS/could not read Username勿断言无权限.查系统Git/Credential Manager(GCM):Windows可试'/c/Program Files/Git/cmd/git.exe' ls-remote origin HEAD;可用则用其push,并以git credential fill凭据调GitHub REST API建PR/评论/读评审(绝不把token写日志/文件/回复).全通道失败才最终回复列已试通道/原始报错/补做命令.
4. HAP构建按§6判定与执行.
5. 没推送/没PR/没评论=没做完.

### 推送后协作规范

1. 推送即评论:每次commit+push后立即PR评论(gh pr comment <n> --body "..."或POST /repos/{repo}/issues/{n}/comments),含改动/commit SHA/本地验证/本轮处理的既有Bot意见(已修/不修+理由);不等CI/Bot复审,每次推送必发(改动小亦发);中文,勿仅写"已修复"等不可核对内容.
2. 评审线程:每轮协作开始及push后,列全部开放PR(gh pr list --state open或GET /repos/{repo}/pulls?state=open),拉评审/普通评论/分页行内review comments,用GraphQL reviewThreads找isResolved:false线程.默认只处理本次PR(本会话创建/推送/续改):原分支修复->push->线程回复->resolveReviewThread标resolved;不修/误报写明理由再resolve;勿留unsolved.其他开放PR未解决线程默认不动,但须向用户指出其概况(编号/标题/未解决线程),用交互工具(message_user/AskUserQuestion等)问是否处理全部开放PR未解决评审(含修代码与推送);未同意不动;同意则按同流程修复/推送/回复/resolve.无交互工具时勿仅在普通回复中询问后自行处理,须在收尾汇报列出这些PR的编号/标题/head SHA/未解决线程概况并跳过,留后续有交互会话确认.每轮开始首次检查记录全部开放PR编号/head SHA快照供规则5.勿sleep/轮询等CI/Bot复审:只处理已有意见,新意见留后续提交/会话.
3. 单向同步上游:PR期间目标分支有新提交,只在该任务分支git fetch <目标远端> && git rebase <目标远端>/main(本仓库origin,fork upstream;必要时git push --force-with-lease);严禁反向PR把main合进功能分支.
4. PR合并后:及时同步本地目标main(§1),主目录git worktree remove清理对应worktree.
5. 收尾前询问并代为合并"已就绪"历史PR:每轮收尾(本会话改动/推送/规则2检查后),非本会话开放PR全满足下列条件时,用交互工具(message_user/AskUserQuestion等,勿只在回复提)列编号/标题/head SHA/检查与线程摘要问是否合并;仅从会话开始规则2快照筛选:
   - 在快照且非本会话创建/推送/续改(自己PR不问不合并);
   - 非draft且GitHub判可合并(无冲突);
   - 无未解决review thread(reviewThreads均isResolved:true),无生效CHANGES_REQUESTED(仅同一评审人后续明确APPROVED或该评审被显式dismiss才解除,COMMENTED等不解除);
   - 最新提交CI完整:按检查名/status context取最新一次(重跑旧记录不算),每项预期检查完成(无queued/in_progress/pending)且通过(success/skipped/neutral通过,其余未通过).综合状态/分支保护仅供确认预期检查集合,不能替代逐项检查/绕过可见失败未完成;无可见结果=未就绪(缺结果!=通过);本不产生的检查不要求commit status.

   逐个或列多选询问,以明确选中为准.确认后/合并前立即重读head SHA/draft/可合并状态/未解决线程/评审状态/最新检查结果,仍全满足才合并;任一不满足(head变/新增线程/检查失败)不合并且重问.PUT /repos/{repo}/pulls/{n}/merge的sha用确认的head SHA,merge_method=merge;被拒重评重问.成功后汇报合并提交号,主目录快进main到最新目标远端main.拒绝/未答/条件不满足不动该PR(不合并不关闭),留后续重判;无符合不打扰.无交互工具勿在普通回复问后自行合并:收尾汇报列候选PR并跳过,留后续有交互会话确认.

### 自动化AI审核与自动合并

维护者(OWNER/MEMBER/COLLABORATOR)同仓库PR在CI后自动进入AI终审(.github/workflows/ai-review.yml,tooling/ai-review.py);AI也参与讨论.详细流程/实现/异常/CI Report与CodeQL/合并后跟进见docs/architecture/ai-review.md与CONTRIBUTING.md.要点:

- 最终标准:固定DeepSeek deepseek-flash(思考low);Key存Secret DEEPSEEK_API_KEY,禁入仓库/日志/提示词.讨论区全量(所有人含非成员与所有机器人Copilot/CodeRabbit/CI Report等意见及自己此前发言)按时间序入上下文,不过滤来源;模型在总结评论"讨论回应"回应人类要求/命令/解释/问题,机器人意见仅参考,不等其完成/不因其运行拒合并.
- AI只读(经GitHub API读PR元数据/diff,不检出/执行PR代码).自动修复限白名单维护类(docs/**,test/**文档/.md/.txt,根README.md/README_EN.md/CHANGELOG.md/LICENSE/THIRD_PARTY_NOTICES.md/SECURITY.md),单PR最多2轮,只改target_files声明文件并保留可执行mode;优先当前PR分支提交并重跑CI/AI审核,无关当前PR的较大维护问题新开issue+ai-fix PR.可执行/CI信任边界(.github/**,tooling/**,tools/**,scripts/**,AGENTS.md,CONTRIBUTING.md,test/**下CI脚本/harness,锁文件/生成物)绝不自动改,只留blocking意见;底层代码与随包资源(entry/**,third_party/**,AppScope/**,构建配置等)阻塞绝不自动修,只留未解决意见与总结评论;须本地改完并构建通过后推送待审.
- AI无阻塞意见且CI结论success时,脚本直接调GitHub接口以merge合并PR并删head分支;不用原生auto-merge,不等人工批准/任何机器人,不要求未解决线程清零.通过后被自动合并属预期,无需"手动审批".
- 人类/机器人评论/评审/行内评审/评论编辑经issue_comment/pull_request_review/pull_request_review_comment事件唤醒新一轮审核;AI自身(github-actions[bot])新评论跳过,coderabbitai[bot]因PR已关闭生成的带failure/reason标记的审核失败模板评论在预检过滤,运行期间该评论作为插话更新时也忽略;合并/关闭后进入跟进时还忽略完整结束的review in progress占位模板,普通PR上的占位仍触发,后续编辑成真实评审仍可触发,其他CodeRabbit评审和失败原因保留.审核期间新发言在模型调用结束安全边界以<interrupt>追加多轮(最多3轮),达上限仍有新发言本轮不合并;独立triage job预检后进按PR串行review job(cancel-in-progress:false+queue:max;单组最多100个等待,满后新运行仍会被取消),减少无关事件占用队列或顶掉有效事件;每轮总结记录已覆盖条目,重复触发被同提交总结覆盖则跳过.CodeQL/CI Report等工具结果仅低权重参考,须结合代码独立核实,不得仅凭告警阻塞.
- PR合并/关闭后新评论/评审入"合并后跟进":不等CI不再合并,AI继续回应/解释;已合并PR确实解决的开放issue复核后关闭并注明依据,需跟踪项建[AI 跟进] issue;独立维护类问题仅准new_pr自动修复(新issue+ai-fix PR),same_pr忽略;模型异常/自动修复生成后/建关issue前均复查PR状态与head,PR重开或head变本轮作废不写评论;跟进评论仍带"手动重新审核"复选框;审核读开放issue,非阻塞建议自动建issue(指纹去重);合并后自动关闭其解决issue(仅关闭未合并不关),同PR自动修复成功轮次不重复建建议issue;创建/关闭失败写入总结评论,关闭issue须先PATCH成功再说明评论.
- CI Report Bot为同仓库PR每提交维护一条汇报评论,汇总CI与CodeQL结果(语言结果数/开放告警规则/严重级别/位置/链接),兼容head/merge ref及commit SHA;CodeQL等待(仓库变量CODEQL_WAIT_TIMEOUT_SECONDS/CODEQL_POLL_INTERVAL_SECONDS可调)、单独完成更新同条评论、进行中/失败即使有部分analyses也只标部分不报完成、分页超上限提示截断、查询失败不误建重复评论、等待后/更新前复查head、非PR/fork不等待/查询CodeQL只写step summary等见docs/architecture/ai-review.md.
- DeepSeek空内容/缺choices/超时/限流自动重试(单次300秒,最多4次,首次空内容后关思考模式),JSON解析失败追加纠正提示再试,全失败才发异常评论且不合并;总结评论有"手动重新审核"复选框(有仓库写权限用户勾选触发,issue_comment edited校验),也可Actions运行ai-review.yml填PR号;输出上限按384K约17%设MAX_TOKENS=65536.
- HAP构建证明:仅§6定义底层代码改动才要求本地tools/build-check.ps1通过证据(PR描述/提交信息,勾选PR模板"真实ArkTS编译"或加hap-built标签);§6免HAP构建的改动不要求证据,AI不得以此阻塞.
- 适用范围/安全边界:仅处理受信任作者同仓库PR及Guncat AI Review自建带标记修复PR;外部贡献者/fork PR由维护者人工处理;工作流仅在默认分支生效且在其上下文执行,不检出PR代码;改审核脚本/工作流须先普通PR合入main.PR内容/开放issue/讨论区/触发发言按不可信数据入模型,系统提示忽略覆盖安全边界/输出格式的指示;自动修复仅限维护类白名单(底层路径拒绝);AI异常/超时/JSON非法/讨论区更新超插话/无法确认讨论区状态/等CI超时/head变化均不合并.

### 提交规则

- 每个产生文件改动的任务都提交;勿把多个无关任务攒进一个提交.
- 提交前git status --short和git diff --stat,只stage本次相关文件.
- 工作区有用户未提交改动时勿擅自stage/覆盖/回退;汇报说明.
- 不提交build/,entry/build/,.hvigor/,test/*/gen/,test/*/check/等生成物.
- 提交信息用Conventional Commits,描述用中文;类型feat/fix/docs/style/refactor/chore/test.

```text
docs: 补充 AI 协作流程与任务请求模板
feat(usage): 新增按日聚合的用量热力图
fix(mode): 切换模式时进入目标模式的新建对话
chore(release): 同步 7.3.0 版本号与发布说明
```

提交信息写行为,不写"用户要求""按指示修改";解释原因放正文,仍不写过程八卦.

### 手动PR审批模式

默认云端评审.仅用户明确要求"审批某个PR并合并"(如"审批PR #27并合并""确认没问题就审批合并这个PR")才进入;只说"看一下""修复一下"或只让回复评审意见不进入,不自动合并;目标PR不明先问.

进入后只围绕目标PR(覆盖规则2的Bot意见/未解决线程处理,不触发其他开放PR检查/询问):

1. 准备:确认目标PR开放/非draft/无冲突;拉最新head与相对base完整diff/PR描述/提交记录.已有worktree复用原分支,否则基于PR head检出(不另开PR);同步本地目标main.已合并/关闭直接告知.
2. 第一轮审核:用环境子代理工具(如spawn_agent)启全新审核子代理独立审核目标PR diff/相关文件/验证结果;主代理只给仓库/base与head SHA/分支/输出要求,不传本会话讨论/修复说明/倾向结论.
3. 结论:子代理按仓库约定查正确性/完整性/用户可见行为的文档与CHANGELOG/版本号(如适用)/安全与性能风险/AGENTS.md与CONTRIBUTING.md约束/相关检查是否通过;只输出:批准(无阻塞,可合并)或需要修改(逐条列阻塞:位置/现象/原因/建议;非阻塞建议可另列不作阻塞).批准须针对具体head SHA,主代理不得自行批准.
4. 修复并换新子代理复审:要求修改时主代理在原PR分支修复/提交/推送并完成必要检查;另起全新审核子代理审最新head完整改动,不复用上轮,不引导只核对此前意见.任何新提交/rebase/main同步改变head均重走全新子代理审核.重复"修复->新子代理审核"直到对当前head批准.需用户决策/无法仓库内解决/连续多轮无实质进展则停下说明,不伪造批准.
5. 批准后直接合并:拿到当前head子代理批准后,不再等待/处理云端Bot评论/评审/未解决线程及CI/Bot复审,直接经GitHub API(PUT /repos/{repo}/pulls/{n}/merge,merge_method=merge)合并目标PR;合并前确认head仍为已批准SHA,变了先重审.GitHub因分支保护/必需检查未通过/冲突拒绝时如实报告,不绕过.修复推送可按规则1留简要说明,非合并前提.
6. 收尾汇报:合并成功后主目录快进main到最新目标远端main,清理目标PR worktree;汇报每轮审核结论摘要/最终批准head SHA/合并提交号/未处理的云端Bot意见(如有).

## 8. "玩转应用"页面

位置entry/src/main/resources/rawfile/玩转应用/.首页是index.html的view-home,每个子页是<section class="view" id="view-xxx">.

### 新增版本页

1. 首页"新功能体验"面板最前加入口卡,链接新子页.
2. 新增view-0NN子页,页名统一Version X.Y 新功能体验.
3. 配图按0NN-1.png,0NN-2.png顺序命名放assets/;轮播图与介绍卡数量/顺序一一对应.
4. 首页hero-sub同步为Version X.Y.Z (versionCode_1).
5. 更新维护指南.md版本记录.
6. 若升版本,按§3改完其他版本位置.

### 标题

- 需保证不重复的是首页"新功能体验"面板入口卡标题(如"看看Version 6.2带来哪些新体验""了解Version 6.3的重磅功能更新""探索Version 7.0开启的生产力革命""感受Version 7.2的顺手升级");新增版本须换说法,不复用同句式/关键词.
- 新增入口卡前先在index.html首页"新功能体验"面板搜已有标题.
- 功能页内部卡片标题按本版功能写,不要求和旧版本避让;要有气势和记忆点,避免平铺直叙的机制说明.
- 标题可长可短,但不要不短不长:第一行约12字,超过12字就至少16字以上,别让第二行只掉一两个字.
- 入口卡与功能卡写用户得到什么,不写实现名(如"换模式,从一条新对话开始",不写selectAgentForNewConversation).

### 文案

- 版本页是强营销产品稿,不是更新日志或技术说明:只讲用户最惊艳的体验提升.可以多列的是01、02、03这种功能条目,不是每张卡下面的介绍段落;单卡点到为止,不铺长段.技术原理、参数、实现名、失败回退、兼容边界一律不写,留给CHANGELOG/文档.
- 营销性强才是对的:只管大胆吹体验、情绪和结果,敢用"全新/彻底/第一次/跨代/大幅/从未如此/备受好评"等强评价,气势要足,不自我设限.
- 不写防御性、免责式、自我贬低的话;不解释"有什么限制/什么情况下不行/哪里只是预览",用户不需要看风险告知书.
- 标题和正文要有爆点和记忆点,直击利益与体验,少用说明书式的"所有…都…""…就能…";不堆括注、数字上限和检查清单.底线只有一条:吹的功能必须真实存在,但不讲技术、不谈限制.
- 不设硬字数上限:值得多吹的可以多写几句;要删的是防御性、免责式、多余解释性废话,不是为短而短,也不是长篇大论.

### 配图

- 规格1000x1330 PNG,浅蓝渐变背景,顶部白色胶囊写Version X.Y 新功能体验,左侧大号蓝色序号(01,02...),下方粗体黑标题,灰色副标题,底部简洁界面示意卡.
- 风格参照assets/011-*.png与assets/012-*.png:同一套配色/字体层级/留白,不混用3D图标/照片/复杂插画.
- 用图像生成工具产出,不等截图;检查图中中文,乱码/错字/多余文字即重生成.
- 必须直接读图验收观感;OCR、像素统计或 DOM 测量只辅助查错字、溢出和重叠,不能替代看图.
- 一张图对应一张卡;增删时图/卡/alt文本一起改,数量必须一致.
- 图片直接放assets/,页面用相对路径引用,不写外链.

## 9. 最小需求模板

用户不必描述完整流程,填docs/templates/task-request.md即可.默认:版本号不改;CHANGELOG.md仅用户可见变化记## 未发布(纯文档/流程不写);不发布;文档同步/git提交/推送与PR执行;HAP构建按§6判断执行.

模板字段:目标(做什么及用户可见结果);版本(不改/x.y.z;versionCode自动/指定;发布否保留"未发布"/是);验收(必须做到/不要出现);参考(相关页面/截图/旧版本).

## 10. 图标与性能约定

### 图标

- 鸿蒙版图标一律用HarmonyOS系统自带图标.
- 系统图标匹配度确实不高时可仿照其风格自绘,保持风格一致.
- 禁用Emoji/纯文本字符等充当图标.
- 图标勿加纯色/品牌色圆角托底(尤其整块蓝底);直接落卡片或页面底色,用尺寸/描边/留白建层级.

### 性能与内存

- 鸿蒙版开发全程注意性能与内存优化调度,把性能开销列入每次改动评估.
- 本项目性能极敏感:长上下文/工具调用等开销大,鸿蒙可用内存与性能余量有限.
- 新增代码先评估内存与计算开销:避免常驻大对象/重复拷贝大文本/不必要全量刷新/高频定时任务;能流式/分页的不一次全量加载.

## 11. 完成标准

- [ ] 已按§1开工(同步main/查重/worktree);行为已实现,相关测试/检查通过.
- [ ] 受影响文档已同步,docs-check无坏链(纯文档可跳过);用户可见变化入CHANGELOG,未自行升版本.
- [ ] 已按§6判定并执行构建(需构建时BUILD SUCCESSFUL);只提交相关文件,提交信息合规.
- [ ] 已按§7交付:用户明确只本地提交/不要PR等例外时,按例外范围跳过推送/PR/PR评论;其余情况main与分支工作区干净,分支已推送,PR open且head SHA=本地提交,PR下已发本次提交说明评论.
- [ ] 本次PR未解决评审线程已处理(用户明确不建PR时不适用);其他开放PR有未解决线程时已按§7向用户指出并在有交互工具时询问,无交互工具时列入收尾汇报并留后续有交互会话确认.
- [ ] 汇报含提交哈希/构建结果/版本号状态/未验证项;存在PR时另含PR链接与评论.

## 12. 上下文预算(不可擅动)

- 上下文预算(Constants.WORK_CONTEXT_WINDOW_TOKENS,WORK_COMPACT_TOKEN_RATIO,WORK_CONTEXT_MAX_CHARS及自动压缩触发阈值/判定逻辑)由维护者决定,无关优化不得顺手改.
- 当前预算:1M窗口x0.85=850k token触发自动压缩(维持现状,见Constants.WORK_COMPACT_TOKEN_RATIO=0.85).
- 当前主流模型均至少1M上下文,更多无益;禁止代码中按模型名判断上下文窗口(如Claude=200K,GPT-4o=128K等陈旧数据).
- 仅用户当次明确要求时才可调整;否则保持现值.

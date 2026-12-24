---
name: performance-engineering
description: >-
  当用户要解释或优化可测量的性能指标（延迟、吞吐、CPU、内存、I/O、启动、扩展性），或要建立可重复基线、profile、压测与回归守卫时使用。流程为冻结 workload→基线→定位机制→单变量改动→复测→回归报告；不用于无指标的功能调试或纯代码评审。
metadata:
  guncat:
    title: 性能诊断与优化
    category: engineering
    interactive: false
    resources:
      references/measurement-and-statistics.md: 指标口径、workload/基线冻结、冷热稳态、统计噪声与 bootstrap 判定、基准偏差
      references/profiling-and-diagnosis.md: 症状到证据路由、cProfile/tracemalloc/resource/Node/数据库等定位手段、竞争假设与瓶颈机制
      references/optimization-patterns.md: 通用/后端/前端/数据库/Python/Node/ArkTS 优化模式、单变量纪律、缓存并发批处理陷阱与反模式
      references/report-and-regression.md: 语义 oracle、A/B 实验合同、ACCEPT/REJECT/RESTORE/REMEASURE 裁决、回归守卫与交付报告模板
      references/stack-playbooks.md: Python/Node/服务/前端/数据库/SQLite/ArkTS 的实测命令、最小基准模板与各栈反例
      scripts/bench_stats.py: 纯标准库基准统计脚本（median/p95/MAD、冷热拆分、确定性 bootstrap 对比、JSON/Markdown、回归退出码）
---

# Performance Engineering（性能诊断与优化）

**先量后改，证据定强度。** 性能工作的产物不是“我觉得这样更快”，而是一条可复核的证据链：**基线 → 假设/机制 → 单变量改动 → 同合同复测 → 回归守卫/未验证项**。没有可比测量就不承诺收益；源码能证明的语义差异（少一次拷贝、少一次查询）可以直接指出，但不要换算成“提升 X%”。本环境无 GUI、无浏览器、无 pip/npm 安装；用现有 shell、`run_python`、标准库与项目自带工具取证，缺工具时降级并标注边界。

## 何时使用 / 不适用 / 分工

- **使用**：用户问“为什么慢/内存为何涨/启动为何慢/吞吐上不去/能否更快/优化是否有效/如何 profile 或压测”；或明确要求建立可重复 benchmark、性能基线、性能回归守卫；或需要在保持行为的前提下做有度量的优化。
- **不适用**：无性能指标的产品故障定位（崩溃、错误结果、测试失败）→ `debugging`；只读代码评审（不测量、不要优化）→ `review-agent`；单纯编写单元测试 → `test-engineering`（性能优化后的行为回归测试可沿用项目测试框架，本技能负责性能实验与守卫）；无工作负载的架构选型/容量规划只能给假设与实验方案，不冒充实测。
- **权限**：用户只要分析/解释/方案 → 保持只读，交付证据、假设与实验计划，不改生产代码。用户要求优化或比较候选 → 可改授权范围内的代码与必要的测试/基准/守卫文件；不改无关逻辑、依赖、锁文件、CI 配置（需单独授权）；不安装工具；不 commit/push（除非明确授权）。先读 README/CONTRIBUTING/AGENTS，记录 `git status --short` 与 revision（`git rev-parse --short HEAD`），既有未提交改动不得算作本轮成果，也不得回退。

## 硬规则

1. **没有基线不改性能。** 先冻结 workload 与测量合同并取得可重复基线，再改代码。无法建立可比基线时只做诊断/假设/实验方案，不实施“盲优化”。
2. **指标绑定 workload 与边界。** 一次对比只声明一个主指标、方向、单位、计时边界；冷启动、热/稳态、混合场景分开建模，不能互相替代；微基准、组件、端到端分层报告，微基准收益不外推到端到端。
3. **单变量。** 一轮只改变一个作用机制；同时换数据结构又加缓存只能得到组合差异，不能归因到其中任一段。每个候选写清：消除哪项成本、可能改变哪些行为、哪些 workload 下无效或退化、如何回退。
4. **正确性先于性能。** 候选必须保持公开契约（结果、顺序、错误、状态、副作用、并发/缓存语义）；先跑行为回归/oracle，再做性能比较。性能收益不能抵消正确性退化；“更快”若靠少干活（跳过校验、降低精度、改变输出、把工作移出计时边界）是作弊。
5. **Profile 只定位，不预测收益。** 热点占比决定调查优先级；不要写成“该函数占 35% CPU，所以端到端可提速 35%”。最终 A/B 比较关闭 profiler、日志采样等额外诊断。
6. **如实统计。** 重复测量、保留原始样本与执行顺序；报告 n、中位数、p95、MAD/离散范围；不用单次最佳值、均值或事后挑出的样本宣称改善；点估计不等于置信区间。噪声大于差异时判“不确定/重测”，不降级成“略快”。用工具算区间（本技能 `bench_stats.py` 的确定性 bootstrap），不手算/编造。
7. **门槛预登记。** 改善门槛、退化预算、主指标与 guards 在采样前确定并写进实验合同；不得看结果后挑一个刚好通过的门槛。零门槛（`threshold_pct=0`）即使脚本输出 improved，也只能表述为“区间整体为正/未见退化”的弱证据并附提醒，不能当正式提升结论。
8. **不伪造、不外推。** 未运行写“未实测”；工具/环境不允许写清限制。结论只覆盖已测 workload、配置、硬件与测量边界；源码存在/配置启用/运行观测是三种不同强度证据，不能越级。
9. **资源与安全。** 基准数据、产物、缓存放临时目录或仓库外并清理；不压生产/共享服务，不用真实凭据或敏感数据做基准；不把敏感内容写进报告；压测设置进程/时间上限，先小后大。

## 工作流（按用户需要停在对应完成边界）

先选主模式，避免为简单请求虚构整套实验：

| 模式 | 目标 | 完成边界 |
|---|---|---|
| `explain` | 解释已有 benchmark/profile/trace/指标 | 核对 artifact 来源、有效性与口径，说明含义、scope 与不能推出的结论 |
| `establish-baseline` | 建立可重复测量 | workload、环境、命令、原始样本、冷热口径与漂移检查闭合 |
| `diagnose` | 定位限制机制 | 运行证据命中机制，至少一个替代解释被判别性观测裁决 |
| `optimize` | 验证并采用候选 | 基线 + 语义 oracle + 单变量 A/B 原始样本 + 统计判定 + guards + 恢复点 |
| `guard` | 建立回归守卫 | 指标、workload、oracle、门槛来源、失败动作闭合且已实测其红/绿路径 |

### 1. 冻结问题

把用户语言改写成可测问题，但保留原话与验收目标：目标路径（入口/内部边界/期望方向）、revision/构建产物、workload、环境（硬件/配额/runtime/依赖/配置/缓存）、主指标与方向/单位/计时边界、必须保持的 oracle 与 guards、门槛来源、权限。未知项标 `unknown`，不要填“典型值”；缺失项会改变实验含义时先查仓库/artifacts，仍不可得就设计条件化实验。相关细节见 [measurement-and-statistics.md](references/measurement-and-statistics.md)。

### 2. 闭合真实路径

从测量入口沿真实调用/数据/状态流追到成本发生点，再回到用户可观察结果：确认运行时选择、配置、feature gate、依赖版本使目标实现真正生效；区分每次独立输入、累计输入、共享状态、流式增量；记录 fast path/fallback/重试/缓存/批处理/并发；把成本绑定到具体操作（计算、分配、复制、序列化、锁等待、排队、I/O、远端依赖）；估计局部成本能解释的端到端上限，但不把上限当收益。

- 读代码给定位：`path:symbol:line` 与决定性代码行；不要分析不存在的机制，不要把同名接口/相邻实现/测试替身当成目标实现。
- 证据强度：源码存在 → 可达候选；配置/注册 → 可能启用；运行 artifact → 观测 workload 真正命中它。三者不可互相替代。

### 3. 建立基线

写一个可重复的 benchmark 或回放脚本，固定：输入/数据快照/seed、状态初始化与重置、预热、冷/热/稳态口径、并发与时长、计时边界（setup/teardown/诊断在不在内）、运行顺序。保存原始样本（每个样本一个值，保留顺序）、命令、环境指纹、退出状态。用独立运行单元（独立进程/独立调用），同一循环里取多个读数通常不算独立样本；测量器自身不能饱和或扭曲被测对象。Python 常用 `time.perf_counter_ns`/`process_time`、`tracemalloc`、`resource.getrusage`、`cProfile`；命令与模板见 [stack-playbooks.md](references/stack-playbooks.md)。冷/热、漂移与统计详见 [measurement-and-statistics.md](references/measurement-and-statistics.md)。

### 4. 定位限制机制

按症状选首轮指标与证据，不凭直觉猜热点：

| 症状 | 首轮指标/证据 | 常见混淆 |
|---|---|---|
| CPU 高、吞吐受限 | CPU 时间、每请求 CPU、cProfile/采样调用树 | 频率缩放、预热/JIT、采样开销 |
| CPU 不高、延迟高 | wall 时间、锁等待、I/O、队列、off-CPU | 限流、连接池、空闲/重试、外部依赖 |
| 内存涨/GC 压力 | RSS、heap 保留、分配率、GC 暂停、对象增长 | 分配器保留、正常缓存增长、页缓存 |
| 磁盘/网络慢 | 字节数、IOPS、等待、重试、系统调用 | 压缩 CPU、远端依赖、连接复用 |
| 数据库慢 | 查询次数/时长、扫描行、plan、锁等待 | 缓存命中掩盖、数据规模、统计信息 |
| 启动慢 | 冷启动到可交互/首次输出；import、初始化、扫描、资源加载 | 页缓存、开发/生产构建、预热状态 |
| 扩展性差/尾延迟 | 随并发/数据量的曲线、拐点、p95/p99、饱和度 | 生成器先饱和、采样偏差、排队遗漏 |

- 至少列 **两个机制上不同的假设**：触发条件 → 机制 → 目标指标影响 → 证据 → 最强替代解释 → 互斥预测 → 判别性观测 → 混淆因素 → 端到端上限。优先做能让两个假设给出不同结果的实验。
- 工具细节（cProfile/pstats、tracemalloc 差分、resource、`/proc`/cgroup、Node `--cpu-prof`/`--heap-prof`/`--trace-gc`、SQLite `EXPLAIN QUERY PLAN`、浏览器指标分解与无 GUI 替代）见 [profiling-and-diagnosis.md](references/profiling-and-diagnosis.md)。
- 定位证据只支持“瓶颈机制是 X（在 workload Y 下）”；是否值得改、能带来多少端到端收益仍由 A/B 决定。若观测未命中预测机制，记录并回到假设，不硬凑归因。

### 5. 设计候选（仅 `optimize` 或用户要求比较候选）

每个候选只消除一个已观测到的成本；对照 [optimization-patterns.md](references/optimization-patterns.md) 选优先级：先消除浪费（重复计算、不必要 I/O/拷贝/查询）→ 算法/数据结构 → 缓存/批处理/合并 → 并发/并行 → 底层/扩容；在高占比成本未动前不做常数级微优化。先列出候选触碰的语义面与判别反例（空、单项、重复/别名、顺序、边界、错误/部分结果、缓存失效、并发交错、配置输出），用权威契约写 oracle/回归测试并确认：基线通过、错误候选失败、等价副本通过；再进入性能测量。候选自身的行为快照不能当预期。

### 6. 单变量 A/B 复测

1. 记录候选 diff、revision 与恢复点（`git stash`/`git diff` 保存到临时文件或明确回退方式；不改无关文件）。
2. 先跑行为回归/oracle（含错误路径），失败立即回退，不测性能。
3. 关闭 profiler/调试日志/采样；按预登记计划交替运行 baseline 与 candidate（如 ABAB/BCBC 或每轮随机顺序），每侧独立进程/调用；保存全部原始样本与顺序，不静默剔除“慢样本”（剔除规则须预先定义并保留原值与原因）。
4. 用统计工具比较：`bench_stats.py` 计算中位数、p95、MAD、冷/热拆分与 bootstrap 区间。判定：改善区间下界与点估计都越过预登记门槛（正式结论要求正门槛 >0；`threshold_pct=0` 时脚本虽可标 improved，但仅表示区间整体为正的弱证据）才说 improved；退化区间下界与点估计都超过允许预算则 regressed；否则 inconclusive/remeasure。
5. 检查 guards：p95/尾延迟、内存/分配、I/O、错误率、下游负载、启动时间等，不能被主指标收益抵消。环境漂移/生成器饱和/样本独立性存疑 → 重测（REMEASURE），不硬判。
6. 不达标：如实记录 REJECT 与证据；已应用的退化立即回退（RESTORE）。不要靠换指标、缩范围、挑样本挽救候选。

**`bench_stats.py` 用法**（先释放技能资产；脚本只做统计，不运行 benchmark）：

```bash
extract_skill_assets("performance-engineering")
python3 .skills/performance-engineering/scripts/bench_stats.py --help
# 输入：单侧 samples 列表 / 单侧对象 / 完整对比对象（baseline+candidate）
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --format markdown
# 两侧分别保存时（每侧为列表或 {"label","samples","warmup"}）
python3 .skills/performance-engineering/scripts/bench_stats.py --baseline base.json --candidate cand.json --metric latency_ms --unit ms --direction lower --threshold-pct 5 --warmup 3 --format json --output bench-report.json
# CI 守卫：候选显著退化超过预算时退出码 1；数据/用法错误退出码 2
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --fail-on-regression --max-regression-pct 3
```

输入对象字段：`metric`、`unit`、`direction`（`lower` 越低越好 / `higher` 越高越好）、`threshold_pct`（改善门槛 %，≥0）、`max_regression_pct`（允许退化预算 %，≥0）、`baseline`/`candidate`（各含 `label`、`samples`（非负有限数字数组）、`warmup`（丢弃前 N 个预热样本，默认 0））。`cold` = 全部原始样本，`warm` = 丢弃 warmup 后的稳态样本，对比用 warm。输出含每侧冷/热 `n`/`median`/`p95`/`mad`/`min`/`max`/`mean`、中位数与 p95 的改善量/百分比及 95% 百分位 bootstrap 区间、`verdict`（`improved`/`regressed`/`inconclusive`/`insufficient_samples`/`point_estimate_only`）与 `notes`。区间为确定性重采样（默认 2000 次、seed 0），小样本只作描述性参考——脚本给的是统计辅助，不是外推保证。

### 7. 回归守卫（`guard` 或接受候选后）

把已验证的 workload、oracle、guards、测量边界与门槛固化为可执行守卫：性能基准命令或测试（项目已有框架优先，如 `unittest`/pytest/JS test script）、预算阈值（延迟 p95 上限、内存峰值、启动时间、查询次数、bundle 大小）、失败动作（非零退出/报告）。守卫设计要点：同机器同环境对比基线；噪声大时用多次重复的中位数/分位 + 允许退化预算，不锁死单次绝对毫秒；记录阈值来源与重新校准条件；守卫自身要自检（注入一个已知退化确认会红，正常代码保持绿）；不把性能守卫做成 flaky 后靠 retry 掩盖。细节与模板见 [report-and-regression.md](references/report-and-regression.md)。

### 8. 交付

先给用户要的成品和决定性依据：短任务一段话（结论、关键数字、证据定位、外推限制），完整优化给“基线 → 假设/机制 → 改动 → 复测 → 回归守卫/未验证”报告；不堆过程话术，不留半截表格。报告必须包含：revision/构建、workload 与环境、命令、原始样本位置、n 与分布/区间、oracle 与 guards 结果、回退条件与未验证项。模板、裁决状态（`ACCEPT`/`REJECT`/`RESTORE`/`REMEASURE`/`EVIDENCE_REQUIRED` 等）与好坏例见 [report-and-regression.md](references/report-and-regression.md)。

## 反模式速查

| 反模式 | 为什么坏 | 改成 |
|---|---|---|
| 没基线就改、改完凭感觉说快了 | 无法归因，可能更慢 | 先冻结 workload 与基线，再单变量 A/B |
| 只跑一次/只报最好一次/只报均值 | 噪声与尾延迟被掩盖 | 多次重复、保留全部样本、报 n/中位数/p95/MAD/区间 |
| 热点占比直接当收益 | 局部占比≠端到端可省时间 | profile 只定位，收益由同合同 A/B 测 |
| 一轮同时改算法+缓存+并发 | 组合差异无法归因 | 每轮一个机制，分开测量 |
| 微优化局部常数，大头没动 | 收益被噪声淹没、浪费预算 | 先消除高占比浪费与算法/IO 瓶颈 |
| 用更少工作换“更快” | 行为/精度/错误处理退化 | 正确性 oracle + guards；同语义比较 |
| 为达标挑指标/挑样本/事后定门槛 | 结果不可信 | 预登记主指标、门槛、剔除规则；保留原始样本 |
| 缓存无失效/无上界/无隔离 | 脏数据、内存涨、串租户 | 定义 key/失效/上界/并发与错误路径，先用回归证明语义 |
| 并发/批处理不设背压与上限 | 下游过载、尾延迟炸、内存涨 | 有界队列/并发上限/重试退避，测错误率与下游 |
| 小输入/热循环基准外推真实负载 | 低估分布/冷启动/IO/GC 成本 | 代表性 workload + 冷热分开 + 端到端 |
| 生产观测不做脱敏/不限窗口 | 泄露敏感数据、影响线上 | 固定窗口/采样率/资源上限，脱敏，优先测试/回放环境 |
| 把测试替身上的收益当真实收益 | 替身无真实 I/O/并发成本 | 标明边界；端到端复核 |

各栈具体反例（Python GIL/向量化小输入/全局缓存；Node 同步阻塞/JIT/开发构建；浏览器 lab/RUM；数据库空库/缓存命中/写放大；ArkTS 长上下文/大对象拷贝/全量刷新）见 [optimization-patterns.md](references/optimization-patterns.md) 与 [stack-playbooks.md](references/stack-playbooks.md)。

## 参考导航

- [measurement-and-statistics.md](references/measurement-and-statistics.md)：指标定义与边界、workload/基线冻结、冷热稳态、统计噪声/重复测量/bootstrap 与判定规则、基准偏差清单、`bench_stats.py` schema 与示例。定义实验与复测前必读。
- [profiling-and-diagnosis.md](references/profiling-and-diagnosis.md)：症状→证据路由、Python/Node/系统/数据库/前端的定位工具与替代、采样与火焰图替代、热点机制分类、竞争假设、profile 误读与安全。定位瓶颈前读。
- [optimization-patterns.md](references/optimization-patterns.md)：通用决策与优先级、后端/前端/数据库/Python/Node/ArkTS 优化模式、缓存/并发/批处理正确性陷阱、微优化与基准偏差反模式。设计候选前读。
- [report-and-regression.md](references/report-and-regression.md)：语义 oracle 与判别反例、A/B 实验合同、裁决状态与顺序、回归守卫设计、报告模板与好坏例、未验证时如何交付。复测与交付前读。
- [stack-playbooks.md](references/stack-playbooks.md)：Python/Node/服务压测/前端/数据库(SQLite 等)/ArkTS 的实测命令、可运行的最小基准与 A/B 驱动模板、各栈常见陷阱。动手写基准或 profile 时读对应小节。
- [scripts/bench_stats.py](scripts/bench_stats.py)：纯标准库统计脚本，`--help` 查看全部参数；输入用工作区相对路径（或只读绝对路径），`--output` 只允许工作区内相对路径（拒绝绝对/越界路径），不访问网络。

## 完成标准

□ 模式与完成边界明确（explain/baseline/diagnose/optimize/guard），没有超出用户需要的流程
□ 目标 revision、workload、环境、主指标/方向/单位/计时边界、oracle/guards、门槛来源已记录；未知项标 unknown
□ `optimize`：基线可重放 + 语义 oracle 通过 + 单变量 diff + 同合同 A/B 原始样本 + 统计区间判定 + guards + 回退点
□ 无 profiler 时已用可用工具/替代证据并标限制；profile 未混入最终计时
□ 结论只覆盖已测范围；未验证/外推限制写清；未运行项标“未实测”
□ 报告可让另一位工程师重放；原始样本/命令/环境未丢失
□ 改动只在授权路径；临时产物/进程/服务已清理；未回退他人改动

# Profile 与瓶颈机制定位

定位瓶颈前读本文件。目标：用**运行证据**区分限制机制与替代解释，而不是从源码猜热点。两条纪律：**profile 只定位**（最终比较关闭诊断）；**热点占比不是收益预测**。本环境无 GUI/火焰图工具，不假设 `perf`/`py-spy`/`flamegraph`/`clinic` 存在；用随包标准库、系统可读文件与项目已有工具，缺什么就说明限制。

## 1. 症状 → 首轮指标 → 证据

服务路径先看 RED（Rate 吞吐、Errors 错误率、Duration 延迟分位）；资源路径先看 USE（Utilization 利用率、Saturation 饱和/排队、Errors 错误）。利用率只有连接到等待、排队或目标指标时才构成瓶颈证据。

| 症状 | 首轮指标 | 定位 artifact/手段 | 主要混淆/替代解释 |
|---|---|---|---|
| CPU 高、吞吐受限 | CPU user+sys、每请求 CPU、利用率 | CPU profile/调用树（Python cProfile、Node `--cpu-prof`）、热点函数源码 | 频率缩放/降频、JIT/预热、采样/插桩开销、背景任务 |
| CPU 不高、延迟高 | wall 时间、等待分解、锁/队列/I/O | 分段计时埋点、off-CPU、锁等待、系统调用、连接池/队列深度 | 限流/超时重试、外部依赖、空闲/连接建立、GC |
| 内存涨/GC 压力 | RSS、peak RSS、Python heap、分配率、GC 暂停 | `tracemalloc` 快照差分、`resource.getrusage`、`gc` 统计、Node `--heap-prof`/`--trace-gc` | 分配器保留、正常缓存增长、页缓存、对象生命周期未结束 |
| 磁盘/网络 | 吞吐、等待、IOPS、系统调用次数、重试 | 分段计时、`/proc` 读计数、日志计时、抓包/回环基准 | 压缩/序列化 CPU、远端依赖、连接复用、页缓存 |
| 数据库 | 查询次数/时长、扫描行、plan、锁等待 | `EXPLAIN QUERY PLAN`/`EXPLAIN ANALYZE`、慢查询、查询计数、N+1 计数 | 缓存命中掩盖、数据规模/统计信息、连接池排队 |
| 启动 | 冷启动到就绪/首次输出；分阶段耗时 | 阶段埋点（import/初始化/扫描/读资源/首帧）、fresh process 计时 | 页缓存、开发/生产构建、JIT/预热、预热过的全局状态 |
| 扩展性/尾延迟 | 随并发/数据量曲线、p95/p99、饱和度 | 多档 N 的 A/B、吞吐-并发曲线、队列/最老等待、fan-out 分解 | 生成器先饱和、采样偏差、时钟、遗漏排队时间 |
| 前端交互（无浏览器时） | bundle 体积、渲染次数、长任务、瀑布请求 | 若桌面有 DevTools/Performance 才做 lab；本环境用产物体积/静态分析/项目测试里的 render count、Performance API 脚本（若运行环境有） | lab vs RUM、开发 vs 生产构建、网络/设备差异、缓存策略 |

**先判类型**：CPU-bound（计算/分配/GC/序列化）→ 要 CPU profile/每 op CPU；I/O-bound 或锁/等待型 → CPU 不高但 wall 高，要分段 wall 时间、并发/队列/锁/外部延迟；内存型 → 看留存/分配/RSS 而非 CPU；启动型 → 阶段分解与 fresh process。类型判断错了，后面全错。

## 2. 可用工具与命令

### 2.1 Python（标准库，本环境可用）

**粗定位：分段 wall 计时**

```python
import time
t0 = time.perf_counter()
load_input()
t1 = time.perf_counter()
result = process(data)
t2 = time.perf_counter()
save(result)
t3 = time.perf_counter()
print(f"load={t1-t0:.4f}s process={t2-t1:.4f}s save={t3-t2:.4f}s total={t3-t0:.4f}s")
```

- `perf_counter()` 是最细粒度 wall 计时；`perf_counter_ns()` 避免浮点舍入；`process_time()` 看本进程 CPU（不含 sleep/等待）；`time.time()` 不适合测短间隔（受墙钟调整影响）。
- 埋点只用于定位；最终比较关闭或保持两侧同口径，且把埋点开销计入合同。

**cProfile + pstats（确定性插桩，适合 Python 函数级 CPU/调用次数定位）**

```bash
python3 -m cProfile -o /tmp/prof.out -s cumulative your_script.py --args ...
python3 - <<'PY'
import pstats
p = pstats.Stats('/tmp/prof.out')
p.strip_dirs().sort_stats('cumulative').print_stats(25)
p.sort_stats('tottime').print_stats(15)
p.print_callers('slow_function')
PY
```

- `tottime` = 函数自身耗时（不含子调用），`cumtime` = 含子调用的累计耗时；先看 `tottime` 找真正干活的热点，再用 `cumtime`/调用者看上下文；`ncalls` 异常大（如循环里重复计算/重复 I/O）是重要信号。
- cProfile 是插桩，开销可能很大且扭曲短函数/递归/异步；它统计 Python 层调用，**看不到**原生扩展内部、Sleep/锁等待/I/O 阻塞（这些体现在 wall 时间而非 CPU 时间）。原生/等待热点用系统采样（若有 `perf`/`py-spy`）或分段 wall 埋点。
- 可在代码里用 `cProfile.Profile()` + `enable()/disable()` 只包住目标段，并用 `stats.dump_stats(path)` 保存到临时目录。

**tracemalloc（Python 分配/留存）**

```python
import tracemalloc, gc

tracemalloc.start()
snap1 = tracemalloc.take_snapshot()
run_workload()                      # 重复稳态操作
gc.collect()
snap2 = tracemalloc.take_snapshot()
for stat in snap2.compare_to(snap1, "lineno")[:15]:
    print(stat)                     # 差异行：新分配/增长
cur, peak = tracemalloc.get_traced_memory()
print(f"current={cur/1e6:.2f}MB peak={peak/1e6:.2f}MB")
tracemalloc.stop()
```

- 区分“总分配量（分配率/GC 压力）”与“留存（snapshot 差分后仍增长）”；tracemalloc 只跟踪 Python 分配，不含原生扩展/缓冲区/RSS 其他部分。
- 长跑泄漏：每轮迭代后 `gc.collect()` + 取快照，比较多轮趋势与 top 增长行；同时观察 `resource.getrusage(...).ru_maxrss`（Linux KiB / macOS bytes，注意单位）确认 RSS 是否也涨。
- 不要把 tracemalloc 开着跑最终计时（开销大）。

**resource / gc / 系统信息**

```python
import resource, gc, os
ru = resource.getrusage(resource.RUSAGE_SELF)
print("user", ru.ru_utime, "sys", ru.ru_stime, "maxrss", ru.ru_maxrss)  # maxrss 单位随平台
print("gc counts", gc.get_count(), "stats", gc.get_stats()[:2])
# 只能读到的系统信息：/proc/<pid>/status、/proc/<pid>/stat、cgroup 限额等（存在才读）
```

- `ru_maxrss` 是峰值 RSS（不是当前值）；需要当前 RSS 可在 Linux 读 `/proc/self/status` 的 `VmRSS`，或周期性采样。
- `gc` 回调/统计可看 GC 次数与暂停（`gc.callbacks` 记录 start/stop 时间差），注意回调自身开销。
- 容器 CPU 配额看 cgroup（如 `/sys/fs/cgroup/cpu.max`、`/sys/fs/cgroup/memory.max` 存在才读）；多核与配额会影响并发扩展性。

**异步/线程/等待**

- `asyncio`：用事件循环 debug/慢回调日志（`loop.slow_callback_duration`）、分段 `perf_counter` 埋点、`asyncio.wait_for` 保护；不要用 cProfile 的 CPU 时间解释 await 等待。
- 线程：`threading.enumerate()` 数量、`sys._current_frames()` 抓栈粗看阻塞位置（`faulthandler.dump_traceback_later` 可定时 dump 所有线程栈，标准库）。GIL 下纯 Python CPU-bound 多线程不并行，需用多进程或原生扩展；先确认是 CPU-bound 还是 I/O-bound。

**timeit / `%time` 的正确用法**：`timeit` 只用于微基准；它默认自动选重复次数并取平均/最佳，但不控制预热/GC/输入规模/噪声，不要单独作为结论；写清楚 `number`、重复次数、statement 是否包含构造、结果是否被使用。IPython 的 `%time`/`%timeit` 仅在当前环境确有 IPython 时作粗看，不假设其存在（用 `run_python` 时通常没有）；它们同样不能替代多轮独立样本。需要严肃比较时用自写 driver + `bench_stats.py`（多轮、交错、原始样本）。

### 2.2 Node / V8（仅当 node 与项目工具存在）

```bash
node --version
node --cpu-prof --cpu-prof-dir=/tmp/cpuprof app.js          # 生成 .cpuprofile（Chrome DevTools 格式；可读 JSON 聚合）
node --heap-prof --heap-prof-dir=/tmp/heapprof app.js
node --trace-gc app.js 2> /tmp/gc.log
```

- `.cpuprofile` 是 JSON（nodes 带 `hitCount`、timeDeltas 等），没有 GUI 时可用 `run_python` 解析聚合 top 自耗时节点；`--cpu-prof` 是采样精确度有限，仅定位。
- event-loop 延迟：`const { monitorEventLoopDelay } = require('node:perf_hooks'); const h = monitorEventLoopDelay({ resolution: 10 }); h.enable(); ... h.disable(); console.log(h.percentile(95))`；同步长任务/同步 I/O 会阻塞 event loop。
- 内存：`process.memoryUsage()`（rss/heapUsed/external/arrayBuffers）；heap snapshot 体积大，本环境谨慎生成；`--expose-gc` 强制 GC 属于实验条件，不代表默认运行语义。
- 计时：`performance.now()`（high resolution）/`process.hrtime.bigint()`；微基准要预热让 JIT 稳定；区分冷启动（fresh process）与热稳态（同进程预热后）；开发模式与生产构建不同；`--cpu-prof`/`--trace-gc` 不进入最终无诊断计时。

### 2.3 系统/外部工具（存在才用，不安装）

- `perf`/`py-spy`/`strace`/`/usr/bin/time -v`/`ps`/`top`/`vmstat`/`iostat` 可能不存在；先 `command -v perf py-spy strace time` 检查。有采样 profiler 时优先用采样（开销低、含原生/等待）定位；没有就用 cProfile/分段 wall/计数器/系统文件。
- 火焰图：折叠栈（folded stacks）+ `flamegraph.pl` 或自写 SVG 绘图；无工具时用 cProfile 调用树/pstats 排序 + 分段计时代替，报告中说明“无采样火焰图，基于确定性插桩/分段计时定位”。
- 只读系统信息，不改系统配置/不 kill 他人进程/不压共享机器。

### 2.4 数据库（SQLite 等）

- SQLite（Python 标准库自带）：`sqlite3` 连接；`EXPLAIN QUERY PLAN SELECT ...` 看是否全表扫描（`SCAN table`）还是走索引（`SEARCH table USING INDEX`）；Python `sqlite3.Connection.set_trace_callback` 记录实际执行的 SQL 次数（定位 N+1）；用 `time.perf_counter` 包住查询；构造足够大的数据集（小库全表扫描也很快，测不出问题）；`ANALYZE` 后再对比计划；索引实验要同时测写放大与存储。
- PostgreSQL/MySQL 若环境有 CLI/驱动：`EXPLAIN (ANALYZE, BUFFERS)`、慢查询日志、`pg_stat_statements`、锁等待视图；记录数据规模、统计信息、缓存命中。没有服务就只做查询计数/代码路径分析，并标未实测。

### 2.5 前端/浏览器（按环境能力）

- 本环境通常无浏览器/GUI：不能声称跑了 Lighthouse/DevTools。可做的替代：产物体积分析（读构建产物/导入依赖图）、源码级重渲染/长任务风险审查、项目已有 jsdom/测试环境里的 render 计数（若有）、`PerformanceObserver`/Web Vitals 埋点代码（若目标运行时有浏览器）。Lab（固定浏览器/throttling/viewport/production build）结论只覆盖实验配置；真实用户结论需 RUM 或等价线上观测；LCP 分解资源发现/TTFB/加载/渲染，INP 分解输入延迟/处理/呈现，CLS 看布局变更来源。
- bundle size/Lighthouse 分数只形成候选，目标页面用户指标负责裁决。

## 3. 采样、插桩与火焰图替代

- **确定性插桩（cProfile/计时埋点）**：记录每次调用，精确但开销大、扭曲调用频率与短函数；适合找“谁被调用很多/累计时间在哪”。
- **采样（py-spy/perf/--cpu-prof）**：按频率抓栈，开销小、较真实，含原生/部分等待；样本少时冷门热点可能漏掉；采样率/时长要够。
- 火焰图读法：宽度=样本占比，不是收益；顶部函数自身耗时；调用链上下关系；不要只盯某函数宽度，要结合调用者/替代解释。无 GUI 时可将 `--cpu-prof` 或 cProfile 输出聚合为“函数自身时间/累计时间/调用次数”表，等价于定位视图。
- **不要混用**：定位时开的 profiler/详细日志/GC 日志，在最终 A/B 计时中关闭；若必须开（生产观测），两侧同口径并报告影响。
- **采样偏差**：采样间隔漏掉短时突发；JIT/预热使前段样本不代表稳态；I/O 等待可能不在 CPU 采样中；信号/异步栈不完整。用多种证据交叉（CPU profile + wall 分段 + 计数器）。

## 4. 热点机制分类（把现象连到机制）

| 类别 | 典型机制 | 判别证据 | 候选方向 |
|---|---|---|---|
| CPU 计算 | 复杂度高、重复计算、正则回溯、字符串拼接、循环内属性查找/序列化 | cProfile tottime 高、调用次数异常、不同 N 的耗时曲线 | 算法/结构、去重/缓存、预编译、批量/向量化（注意小输入） |
| 分配/GC | 循环内建大对象、临时列表/字符串、boxing、拷贝 | tracemalloc 分配/留存、GC 次数/暂停、每 op 分配字节 | 复用缓冲、生成器/流式、就地操作、减少拷贝；对象池有生命周期风险 |
| 内存泄漏/增长 | 全局缓存无上界、监听器/订阅未移除、闭包持有、任务未取消、结果累积 | 多轮快照增长 top 行、对象数/监听器计数、RSS 趋势、GC 后仍涨 | 清理订阅/任务、弱引用/有界缓存、分页/流式、明确 TTL/淘汰 |
| I/O 与外部 | N+1 查询、逐条写入、未批处理、同步阻塞、小包往返、DNS/TLS/连接建立、无连接复用 | 查询/系统调用计数随 N 增长、分段 wall 在 I/O 占比、调用 trace | 批量/合并、缓存热数据（带失效）、连接复用、并发 I/O（有界）、分页/懒加载 |
| 锁/排队/并发 | 锁竞争、线程池/队列饱和、过度并发、上下文切换、GIL | CPU 不高但 wall 高、锁等待/队列深度、线程利用率、async 慢回调 | 缩小临界区、分段锁/无锁、有界并发/背压、进程/原生扩展绕开 GIL（计 IPC） |
| 序列化/编解码 | 重复 JSON 序列化、大对象深拷贝、base64、压缩耗 CPU | 分段计时、调用次数、payload 大小 | 只序列化一次/字段裁剪、流式、紧凑格式（评估兼容） |
| 启动/初始化 | import 重、eager 扫描/加载大资源、构建客户端/连接池、插件注册 | fresh process 阶段埋点、import 时间、I/O 读字节 | 延迟加载/懒初始化、预编译、裁剪依赖、并行初始化（注意顺序/错误） |
| 数据库 | 全表扫描/缺索引、返回多余列/行、排序/临时表、锁等待、统计信息过期、N+1 | EXPLAIN 计划、扫描行数、查询次数、数据规模变化 | 索引/覆盖索引、只取所需、批量/join/预取、keyset 分页、计划与统计信息、缓存（有失效） |
| 前端 | 重渲染、长任务阻塞主线程、大 bundle/瀑布请求、布局抖动、图片/字体、未缓存 | render 次数/长任务/bundle 分析/请求瀑布（若无浏览器则静态） | 状态粒度/memo/虚拟列表/代码分割/懒加载/缓存/切片/Worker |

**从证据到机制**：热点函数只是“成本发生地”；问“为什么这里贵”（输入规模、重复次数、算法、数据结构、竞争、等待）。如果观测到 tottime 高但调用次数正常，可能是算法/常数/原生内部；如果 wait 高而 CPU 低，找阻塞点而不是加 CPU 优化。

## 5. 竞争假设与判别实验

不要从第一个热点直接跳到方案。为同一症状至少写两个机制上不同的解释：

```yaml
hypothesis:
  trigger:                # 什么输入/状态下触发
  mechanism:              # 成本如何产生（计算/分配/等待/排队/重试…）
  target_effect:          # 预期影响哪个主指标、方向与量级上限
  evidence_for:           # 已观察到的 artifact/定位（path:symbol 或测量）
  strongest_alternative:  # 最强替代解释（如：不是算法慢，是下游/GC/锁）
  exclusive_prediction:   # 两假设给出不同结果的预测
  falsifying_observation: # 什么观测会推翻本假设
  confounders:            # 频率/负载/缓存/JIT/数据规模/采样开销
  end_to_end_ceiling:     # 局部成本最多能解释的端到端比例（不是收益预测）
```

**判别实验举例**：

- CPU-bound vs I/O-bound：同 workload 下 CPU 利用率高/每 op CPU 时间随 N 增长 → CPU；CPU 低而 wall 高、线程/队列在等 → 锁/I/O。对单线程 vs 多线程/多进程扩展性做对比。
- 算法复杂度 vs 常数：测 N、2N、4N 的耗时比；线性/线性对数/平方曲线区分；若只是常数大，看热点内部循环/序列化/拷贝。
- GC/分配 vs 计算：对比减少临时分配的候选或开/关 GC 的实验（仅诊断，不作为最终方案）；看 tracemalloc/GC 暂停。
- 缓存命中 vs 真实计算：冷/热缓存分别测；若只热缓存快，瓶颈是冷路径或 I/O。
- 锁竞争 vs 下游慢：减少并发/加下游延迟看曲线；看锁等待/队列 vs 下游 span。
- 数据库缺索引 vs 应用层慢：EXPLAIN 计划 + 把查询单独计时 + 数据规模变化；加索引在副本上验证。

**证据强度纪律**：源码存在只说明可达候选；配置/注册只说明可能启用；运行 artifact 才说明观测 workload 命中了它。没有命中证据的热点只是假设，不能写成“已确认瓶颈”。观测未命中预测 → 记 `REJECT_HYPOTHESIS`，回到假设表。

## 6. Profile 误读与安全

- **占比不是收益**：某函数占 35% CPU → 即便完全消除，端到端上限也只有该成本在关键路径上的贡献（还受并行/等待/Amdahl 限制）；实际收益由同合同 A/B 测。
- **CPU profile 看不到等待**：sleep/锁/网络/IO 在 cProfile 里可能显示为调用者累计但自身时间不高；用 wall 分段/等待指标。
- **插桩扭曲**：cProfile 对短函数/递归/异步开销显著；不要用 cProfile 下的总时间与无 profiler 计时混比。
- **采样偏差/预热**：前段 JIT/import/缓存冷；按需丢弃预热并说明；采样时长不足会漏突发。
- **多线程/GIL**：cProfile 与 GIL 交互复杂；定位多线程用线程栈 dump/锁/队列指标。
- **环境变化**：频率、温度、共享负载、页缓存、下游状态都可能让两次 profile 不同；交替与重复、记录环境。
- **生产观测安全**：先固定窗口、采样率、资源上限、敏感字段、保留/删除、联系人、停止条件；需明确授权；敏感数据脱敏（凭据、认证头、请求正文中的个人信息、用户标识、trace baggage）但保留稳定 selector 关联；优先测试/回放环境；不要在共享生产上做 A/B 压测。
- **无 profiler 时**：用分段 wall 计时、调用/查询/分配计数器、微基准隔离、N 档规模曲线、开关/二分实验；把结论标为“基于计时/计数推断”，并说明未做原生采样。

## 7. 完成判据

- `explain`：准确解释已有 artifact、核对数字、交代来源未知项与外推限制即可；不为解释展开整套实验。
- `diagnose`：首要机制与最强替代解释都有证据；给出判别性观测及其结果；记录观测影响、权限与未命中项；不把 profile 占比换算为收益。
- 任何情况下：读到的目标对象与用户点名入口一致（`path:symbol:line`）；不分析代码中不存在的机制；无命中的“热点”降级为待测假设。

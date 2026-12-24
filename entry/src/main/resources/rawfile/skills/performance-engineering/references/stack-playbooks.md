# 各技术栈实测手册与模板

动手写基准、profile 或压测脚本时读对应小节。所有命令都先确认环境真实可用（`command -v` / `--version` / `import`），不安装缺失工具；本环境：Python 3 + 标准库、`node`（若存在）、`shell`（mksh+toybox）、`git`，无浏览器/GUI/DevEco/包安装/数据库服务承诺。时间预算：`run_python` 默认 30s、最大 180s；`shell` 默认 60s、最大 240s（长基准分段运行或后台作业并轮询）。

## 1. Python 实测速查

### 1.1 环境指纹与计时

```bash
python3 --version
python3 -c "import platform, os; print(platform.platform()); print('cpus', os.cpu_count())"
# 记录 cgroup 配额（存在才读）
for f in /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max; do [ -r "$f" ] && echo "$f: $(cat "$f")"; done
```

```python
import time, statistics
# 单次/分段 wall 计时（定位）
t0 = time.perf_counter_ns()
out = work()
t1 = time.perf_counter_ns()
print({"work_ms": (t1 - t0) / 1e6, "checksum": checksum(out)})   # 使用结果，防优化消除
```

### 1.2 可运行的最小 A/B 驱动（独立子进程 + 交替顺序 + 原始样本 JSON）

思路：把“待测工作”放独立脚本，每个样本跑一个新进程（冷状态可控），驱动脚本交替 A/B 并把原始样本输出为 JSON；然后交给 `bench_stats.py` 比较。下面是一个自包含示例（可复制到临时目录运行；把 `work` 换成真实被测入口）：

```python
# bench_driver.py —— 用法: python3 bench_driver.py --samples 12 --warmup 2 --output bench.json
import argparse, json, os, platform, random, statistics, subprocess, sys, time

def run_once(mode: str) -> dict:
    """一个独立样本：新进程执行；返回 wall ms 与自报结果校验和。"""
    code = (
        "import time, json;"
        "t0=time.perf_counter_ns();"
        "acc=sum(i*i for i in range(200_000));"   # ← 替换为真实 workload / 调用被测入口
        "t1=time.perf_counter_ns();"
        "print(json.dumps({'ms':(t1-t0)/1e6,'checksum':acc}))"
    )
    cp = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    return json.loads(cp.stdout.strip())

def main() -> int:
    ap = argparse.ArgumentParser(description="交替 A/B 基准驱动示例")
    ap.add_argument("--samples", type=int, default=12, help="每侧有效样本数")
    ap.add_argument("--warmup", type=int, default=2, help="每侧预热样本数（不计入 warm）")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--output", default="bench.json")
    args = ap.parse_args()
    rng = random.Random(args.seed)
    raw = {"A": [], "B": []}
    checks = {"A": set(), "B": set()}
    total = args.samples + args.warmup
    for i in range(total):
        order = ["A", "B"]
        rng.shuffle(order)                  # 每轮随机先后，保留实际顺序
        for mode in order:
            r = run_once(mode)
            raw[mode].append(round(r["ms"], 6))
            checks[mode].add(r["checksum"])
        print(f"round {i+1}/{total} done", file=sys.stderr)
    if any(len(v) != 1 for v in checks.values()):
        raise SystemExit("oracle 失败：同一侧不同样本的 checksum 不一致")
    if checks["A"] != checks["B"]:
        raise SystemExit("oracle 失败：A/B 结果不一致，不能比较性能")
    doc = {
        "metric": "wall_ms", "unit": "ms", "direction": "lower",
        "threshold_pct": 5.0, "max_regression_pct": 2.0,
        "baseline": {"label": "A", "samples": raw["A"], "warmup": args.warmup},
        "candidate": {"label": "B", "samples": raw["B"], "warmup": args.warmup},
        "env": {"python": platform.python_version(), "platform": platform.platform(), "cpus": os.cpu_count()},
        "order_note": "每轮随机 A/B 先后；原始样本按采集顺序保留",
    }
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"wrote {args.output}: A/B 各 {len(raw['A'])} raw samples ({args.warmup} warmup)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
```

```bash
python3 bench_driver.py --samples 12 --warmup 2 --output bench.json
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --format markdown
```

说明：示例只测 Python 层工作与进程内计算，进程启动/导入成本不计入样本（计时在子进程内）；若要测端到端含启动，把计时移到父进程 `subprocess.run` 外侧并单独说明；若要测冷启动，每样本新进程且不要预热。校验和即最小 oracle（两侧结果一致才可比）。把驱动、原始样本与报告放临时/工作区约定目录，清理缓存产物。

### 1.3 cProfile / tracemalloc / resource 片段

```python
import cProfile, pstats, io, tracemalloc, resource, gc

# 1) 仅包住目标段
pr = cProfile.Profile(); pr.enable()
result = workload()
pr.disable()
s = io.StringIO(); pstats.Stats(pr, stream=s).sort_stats("tottime").print_stats(15)
print(s.getvalue())

# 2) 分配/留存
tracemalloc.start()
run_once(); gc.collect(); s1 = tracemalloc.take_snapshot()
for _ in range(5): run_once()
gc.collect(); s2 = tracemalloc.take_snapshot()
for stat in s2.compare_to(s1, "lineno")[:10]: print(stat)   # 增长行
print("peak_bytes", tracemalloc.get_traced_memory()[1]); tracemalloc.stop()

# 3) CPU / 峰值 RSS
ru = resource.getrusage(resource.RUSAGE_SELF)
print("user_s", ru.ru_utime, "sys_s", ru.ru_stime, "maxrss_raw", ru.ru_maxrss)
```

### 1.4 Python 常见陷阱

- 用 `time.time()` 测毫秒级耗时（墙钟调整/分辨率）；用 `timeit` 单次结果当结论；未预热/JIT 无关但 import、缓存、GC 仍影响。
- `timeit` 的 statement 里构造输入被算入/或结果被常量折叠；数组类库小输入时启动/转换成本超过收益。
- 纯 Python CPU-bound 多线程受 GIL 限制（I/O-bound 才可能受益）；进程方案要计启动、IPC、序列化、内存与 worker 生命周期；小任务并行反而更慢。
- `gc.disable()`/调阈值是全局且可能内存涨；只在定位阶段实验，不作为默认方案。
- `lru_cache` 无 `maxsize`、缓存失败结果/可变对象、key 漏掉外部状态（配置/租户/时间）；测试间全局缓存泄漏。
- `tracemalloc`/cProfile 开着跑计时会严重扭曲；cProfile 看不到 I/O 等待与原生扩展内部。
- 用 `shell` 跑长基准时注意超时与后台输出；分段/分轮保存原始样本，不丢中间结果。

## 2. Node 实测速查（node 存在且项目依赖就绪时）

```bash
node --version
node --cpu-prof --cpu-prof-dir=/tmp/cpuprof bench.mjs
node --heap-prof --heap-prof-dir=/tmp/heapprof bench.mjs
node --trace-gc bench.mjs 2> /tmp/gc.log
```

```javascript
// bench.mjs —— 微基准片段（https://nodejs.org/api/perf_hooks.html）
import { performance } from "node:perf_hooks";
import { monitorEventLoopDelay } from "node:perf_hooks";

const h = monitorEventLoopDelay({ resolution: 10 }); h.enable();
function work(n) { let acc = 0; for (let i = 0; i < n; i++) acc += (i * 2654435761) >>> 0; return acc; }
const samples = [];
let check = 0;
for (let i = 0; i < 5; i++) work(50_000);          // 预热（JIT）
for (let i = 0; i < 15; i++) {
  const t0 = performance.now();
  check ^= work(50_000);                            // 使用结果，防死代码消除
  samples.push(performance.now() - t0);
}
h.disable();
console.log(JSON.stringify({ check, samples: samples.map(x => +x.toFixed(4)), el_p95_ms: +(h.percentile(95) / 1e6).toFixed(3) }));
```

- 每个样本独立进程：把 `bench.mjs` 拆成“跑一次输出一个值”的脚本，由外层 Python/shell 驱动交替 A/B（同 §1.2 思路）；把样本数组喂给 `bench_stats.py`（`--input` 需按脚本 schema 组装 JSON）。
- `--cpu-prof` 产物是 JSON，可用 `run_python` 读 `nodes` 聚合 `hitCount`/自耗时；没有 GUI 也能定位 top 函数。
- Node 常见陷阱：开发模式/未压缩代码当生产；module/global 缓存、连接池、JIT 预热跨样本泄漏（明确稳态合同或每样本新进程）；同步长任务阻塞 event loop → 看 event-loop delay/p99，不仅看 CPU profile；`worker_threads` 计启动与序列化；只看单函数 CPU 忽略 I/O 等待；容器 CPU 配额。

## 3. 服务/后端压测（自写负载发生，不依赖外部压测 CLI）

本环境不保证 `wrk`/`hey`/`ab`/`k6`；用 Python 标准库 `http.server` + `urllib.request`/`http.client` + `concurrent.futures` 或 asyncio 写小型负载驱动；不要压共享/生产服务，只压本机临时启动的测试服务并设上限。

```python
# load_probe.py —— 最小闭环探测（示意；按目标协议替换 request）
import concurrent.futures, json, statistics, time, urllib.request

URL = "http://127.0.0.1:PORT/health"           # 本机临时服务；不要指向共享/生产
def one(_):
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(URL, timeout=5) as r:
            r.read(); return (time.perf_counter() - t0) * 1000, r.status
    except Exception as e:
        return (time.perf_counter() - t0) * 1000, type(e).__name__

def run(concurrency, total):
    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        rows = list(ex.map(one, range(total)))
    wall = time.perf_counter() - t0
    lat = sorted(r[0] for r in rows); errs = sum(1 for r in rows if r[1] != 200)
    q = lambda p: lat[min(len(lat)-1, int((len(lat)-1)*p))]
    return {"concurrency": concurrency, "total": total, "throughput_rps": round(total/wall, 2),
            "p50_ms": round(q(.5), 3), "p95_ms": round(q(.95), 3), "max_ms": round(lat[-1], 3),
            "errors": errs, "error_rate": round(errs/total, 4), "wall_s": round(wall, 3)}

if __name__ == "__main__":
    out = [run(c, 200) for c in (1, 4, 16, 64)]     # 并发梯度找拐点；先小后大
    print(json.dumps(out, ensure_ascii=False, indent=2))
```

**要点**：

- 先测生成器自身上限（空请求/回环）与 CPU/内存；生成器饱和时测得的“服务吞吐”是假的；固定到达率（open-loop）与固定并发（closed-loop）含义不同，报告写清。
- 并发梯度：吞吐随并发上升后平台/下降 → 记录拐点、p95/p99 与错误率；队列/最老等待/连接池/下游压力作为 guards；Little's law 粗算 `L = λW`（并发 ≈ 吞吐 × 平均延迟）只作一致性检查，不替代测量。
- 计时边界：客户端测的端到端包含网络/序列化/连接建立（首请求冷连接单列）；服务端处理时间另测；报告两者并说明。
- 压测脚本先在本机临时服务验证流程；保留每档原始延迟样本（或分位+直方图），错误/超时单独统计，不能只报成功请求的平均值。
- 不把本机回环/单机的绝对吞吐外推到生产；不跑无限时长；设置总请求/并发/时间上限并清理进程。

## 4. 数据库实测（SQLite 标准库可直接跑）

```python
import sqlite3, time, json, os, tempfile
db = os.path.join(tempfile.gettempdir(), "bench.sqlite")
if os.path.exists(db): os.remove(db)
con = sqlite3.connect(db)
con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, ts INTEGER NOT NULL, amount REAL NOT NULL)")
rows = [(i, i % 500, "click" if i % 3 else "buy", 1_700_000_000 + i, (i % 100) / 10) for i in range(100_000)]
with con:
    con.executemany("INSERT INTO events (id, user_id, kind, ts, amount) VALUES (?,?,?,?,?)", rows)
con.execute("ANALYZE")

def timed(sql, params=()):
    t0 = time.perf_counter()
    out = con.execute(sql, params).fetchall()
    return (time.perf_counter() - t0) * 1000, len(out)

print("plan before:", con.execute("EXPLAIN QUERY PLAN SELECT count(*) FROM events WHERE user_id = ? AND kind = ?", (7, "buy")).fetchall())
ms, n = timed("SELECT count(*) FROM events WHERE user_id = ? AND kind = ?", (7, "buy"))
print(json.dumps({"query": "filter_by_user_kind", "ms": round(ms, 3), "rows": n}))
con.execute("CREATE INDEX idx_events_user_kind ON events(user_id, kind)")
con.execute("ANALYZE")
print("plan after:", con.execute("EXPLAIN QUERY PLAN SELECT count(*) FROM events WHERE user_id = ? AND kind = ?", (7, "buy")).fetchall())
ms2, n2 = timed("SELECT count(*) FROM events WHERE user_id = ? AND kind = ?", (7, "buy"))
print(json.dumps({"query": "filter_by_user_kind", "ms": round(ms2, 3), "rows": n2}))
# N+1 计数：用 set_trace_callback 记录实际执行 SQL 次数
log = []; con.set_trace_callback(lambda s: log.append(s))
for uid in range(20): con.execute("SELECT * FROM events WHERE user_id = ? LIMIT 5", (uid,)).fetchall()
con.set_trace_callback(None); print("SQL executions for 20 lookups:", len(log))
con.close()
```

- 数据规模要接近目标（10 万行只是示例）；小库全表扫描也快，测不出索引价值。索引要同时测读收益、写放大（insert/update 耗时）、存储（索引大小）与迁移/构建时间。
- N+1：用 `set_trace_callback` 记录执行次数，随 N 增长则证实；`EXPLAIN QUERY PLAN` 看 `SCAN`/`SEARCH ... USING INDEX`；`ANALYZE` 更新统计信息后再看计划。
- 真实服务（Postgres/MySQL）存在时：`EXPLAIN (ANALYZE, BUFFERS)`、慢查询日志、锁等待、连接池；不存在时只做查询计数/代码路径分析并标“未连真实数据库”。
- 反例：空库/缓存命中测“优化”；只测读不测写；只加索引不看写放大/存储；在共享数据库上压测；把测试库绝对 QPS 外推生产。

## 5. 前端/浏览器实测（环境有浏览器/Node 测试环境时；否则静态分析）

- **有桌面浏览器时**（人工/DevTools/自动化）：固定 production build、设备/视口/网络 throttling/缓存策略/登录态；用 Performance 面板/PerformanceObserver 看 LCP、INP、CLS、长任务、请求瀑布；Lighthouse 只作候选，不用总分裁决；Lab 结论不外推真实用户；RUM 需线上埋点与采样口径。
- **本环境通常无浏览器**：不声称跑了 Lighthouse/DevTools。可做：
  - bundle/产物体积：若项目已构建（`dist/`/`build/` 存在），用 `run_python` 统计文件字节与 gzip 后大小（`gzip.compress`）；对比改动前后；记录构建模式。没有构建产物就只做依赖/导入面分析并标未测。
  - 渲染次数：若项目已有 jsdom/React Testing Library/Vue Test Utils 等已安装测试环境，写既有框架的 render-count 测试（计入项目测试，不安装新包）；否则静态分析状态更新范围、key、memo/依赖数组、列表全量重建风险。
  - 长任务/主线程：静态找大循环、同步解析/排序、导入时大计算；给出设备/浏览器上要测的指标与埋点方案（PerformanceObserver longtask、LCP/INP/CLS）。
- 常见反例：开发构建对比；只测热缓存首屏；把 render 次数减少换算成 INP 收益；为了 bundle 缩小延迟加载关键路径导致 LCP/交互变差；只看 Lighthouse 总分。

## 6. ArkTS / HarmonyOS（本项目）

- 本环境无 DevEco/hvigor/真机/模拟器：不能实编译/实跑 ArkTS 性能测试。交付分三层：
  1. **静态成本审查**（可做）：`read_file`/`grep` 找热点路径的重复拷贝/大字符串拼接、全量刷新、常驻大对象/无界缓存、高频定时器、同步初始化/大资源加载、串行重复 I/O；给 `path:symbol:line` 与机制解释。
  2. **等价逻辑微基准**（可做但标明不等价）：把纯算法/数据规模关系（如 O(N) vs O(N²)、不同拼接/去重策略、序列化体积）抽成 Python/Node 小探针测量方向性；报告写“算法推演/微基准，不等于 ArkTS 实测”，不得把 Python 毫秒数说成设备耗时。
  3. **设备端实测方案**（需设备/DevEco 时执行）：阶段埋点（启动/首屏/提示词构建/工具调用/渲染）、`Date.now()`/`performance.now()`（若 ArkTS 运行时提供，按可用 API 为准）或 hilog 计时、fresh 进程冷启动 vs 预热、内存/对象计数、长上下文长度分档（短/中/长）、设备/系统版本/负载指纹；渲染/帧耗时用 DevEco Profiler/Frame 工具（若可用）。命令与任务名以仓库/DevEco 版本为准，不编造 `hvigorw` 子命令。
- 本项目关注点：长上下文与工具调用开销大、设备内存/性能余量有限——优先减少重复大文本拷贝、全量刷新、常驻大对象、无界缓存、高频定时任务；能流式/分页的不全量加载。**不擅自改维护者设定的上下文预算等硬参数**（仓库 AGENTS §12），如认为需调整应单独提出由维护者决定。
- 交付：改动 + 静态证据 + 候选的收益需设备复核的指标/埋点方案 + 未验证项。

## 7. 把样本交给 `bench_stats.py`（各栈通用）

1. 采集：每侧一个有序样本数组（单位统一、非负）；记录 warmup 个数、实际运行顺序、环境指纹、oracle 结果（两侧结果一致才可比）。
2. 组装 JSON（示例见 SKILL.md / [measurement-and-statistics.md](measurement-and-statistics.md)）；`--input` 单文件或 `--baseline`+`--candidate` 两文件都可以。
3. 运行：

```bash
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --format markdown
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --format json --output bench-report.json
# 作为守卫（候选显著退化超过预算时退出码 1）
python3 .skills/performance-engineering/scripts/bench_stats.py --input bench.json --max-regression-pct 3 --fail-on-regression
```

4. 把 Markdown/JSON 结论与原始样本路径写进报告；门槛、seed 与剔除规则来自采样前的实验合同，不按结果临时改。

## 8. 环境不可用时的降级清单

| 需要 | 不可用时 | 可做替代（并标注限制） |
|---|---|---|
| pytest / Jest / Vitest | 未安装（不能装） | 标准库 unittest / node:test（若 node 可用）/ 直接 `run_python` 脚本；或只交付测试并标未运行 |
| perf / py-spy / 火焰图 | 不存在 | cProfile+pstats、分段 wall 计时、tracemalloc、resource、/proc、计数 |
| wrk / hey / ab | 不存在 | 自写 Python/Node 负载驱动（小规模、本机临时服务、设上限） |
| Chrome DevTools / Lighthouse | 无浏览器/GUI | 产物静态体积分析/已有测试环境的 render 计数；给 lab/RUM 方案并标未测 |
| PostgreSQL/MySQL 服务 | 未运行/无驱动 | SQLite 等价查询计划/计数实验；或代码路径分析；标“未连真实数据库” |
| DevEco / 真机 | 无 | 静态审查 + 等价逻辑微基准 + 设备埋点方案；标“未实测/需设备复核” |
| 安装新工具 | 禁止 | 不安装；记录缺失工具/限制；不伪造数据或命令输出 |

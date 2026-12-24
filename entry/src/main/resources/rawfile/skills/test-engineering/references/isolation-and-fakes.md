# 隔离、替身与确定性

测试失败的一大来源不是产品逻辑，而是时间、随机、网络、文件、环境、共享状态和并发。涉及外部依赖、时间、随机、全局状态、资源、异步、并发或不稳定测试时读本文件。目标：相同输入独立运行得到相同结果，失败可复现，替身不伪装实现。

## 1. 确定性清单

| 来源 | 风险 | 做法 |
|---|---|---|
| 时间 | `now()`/`Date.now()`/时区/DST/边界时刻导致偶发失败或跨天 | 注入时钟（`clock` 参数/可替换 provider）或框架 fake timer；固定时区（如 `TZ=UTC` + `timezone.utc`）；测试固定时刻与跨日/闰年/月末边界；断言基于注入时间，不读真实 now |
| 随机 | 未固定 seed、UUID、洗牌、采样导致间歇失败 | 注入固定 seed 的 `random.Random(seed)`/`Math.random` 替身/`crypto` 替身；或注入 id 生成器；把失败 seed 固化为回归样本 |
| 网络 | 真实外网/第三方 API 慢、限流、需凭据、结果漂移 | 单测不访问真实网络；在 HTTP client / transport / fetch 边界注入 fake，返回固定响应（含 4xx/5xx/超时/畸形体）；确需本地回环用临时端口并清理，不用共享固定端口 |
| 文件/数据库 | 写仓库工作区、依赖 cwd、残留文件、并行冲突、绝对路径 | 每例独立临时目录（`tmp_path`/`tempfile.TemporaryDirectory`/`mkdtemp`）并在 teardown 清理；临时 SQLite 用 `:memory:` 或临时文件；不依赖当前工作目录；不写真实用户目录；显式 UTF-8 |
| 环境变量/config | 全局污染、本机差异、并行测试相互影响 | 每例保存并在 teardown 恢复（`monkeypatch.setenv` / `addCleanup` / `try-finally`）；不依赖开发者本机 env；显式设置 locale/时区/特征开关 |
| 全局/单例/缓存 | 上例状态泄漏、顺序依赖 | 每例重置或新建实例；缓存/注册表/连接池提供 reset 或独立实例；测试顺序打乱后应仍绿 |
| 进程/句柄/线程/任务 | 泄漏、挂起、文件锁、端口占用 | teardown 释放文件/连接/子进程/定时器/订阅；等待线程/任务退出（join/await）；不遗留后台任务 |
| 外部服务/SDK | 不可控、需凭据、计费/副作用 | 在最低可注入点替换为 Fake/Stub；记录契约需要的调用；不触碰真实账号/生产数据 |
| 不可逆操作 | 删数据、发消息、扣款、发版 | 永不真实执行；替身记录意图并断言调用参数/次数；或用事务回滚/沙箱 |

原则：**每个测试自己设置并清理自己的世界**。不要依赖执行顺序；不要用模块级可变全局保存测试数据；不要因为本机能跑就依赖本机已有文件/服务/凭据。

## 2. 替身层次：选最轻的方案

按 `真实依赖 → Fake → Stub → Spy → Mock` 选择：

- **真实依赖**：快速、确定、内存内、无外部副作用的领域计算保持真实（解析器、纯函数、状态机、校验规则）。不要为了“纯粹”把领域逻辑也替掉。
- **Fake**：可工作的轻量替代（内存仓库、假时钟、临时 SQLite、内存文件系统）。优先于 Stub/Mock。
- **Stub**：只返回预设值的替身（固定响应、固定时钟）。
- **Spy**：包住真实实现、记录调用（契约要求验证交互时用）。
- **Mock**：预设期望并验证调用（最重、最脆，只用于交互本身就是契约的地方）。

替换点选在**最低可注入点**：网络、数据库、文件系统、进程、SDK、时钟、随机源、不可逆操作。不要替换被测领域逻辑；不要 mock 被测对象自身；不要为了测试给每行加一个可 mock 的私有钩子——优先在公开入口的依赖边界注入。

## 3. 替身契约

替身前先对齐真实依赖的契约；替身只实现被测路径读取的部分，其余显式失败（避免“替身什么都能返回”掩盖调用错误）。

| 项目 | 必须保持 |
|---|---|
| 查找与调用 | 真实注入点，以及同步、异步、流或回调形态；参数签名与返回形态一致 |
| 输入 | 本场景需要观察的参数、上下文和值；参数类型/可空性/顺序 |
| 输出 | 成功、空、部分结果、错误、超时与真实类型一致（如返回 `Result`/`{data, error}`/Promise reject/throws） |
| 数据与状态 | 被测路径读取的字段，以及写入、事务、缓存变化；ID/版本/时间字段可预期 |
| 轨迹 | 契约要求的次数、顺序、参数与失败后的下游行为；**只断言契约要求的交互** |

- 契约允许不同角色或数据来源时，用可区分的对象和值取证，避免替身把“资源管理器与获取的对象”“局部量与总量”固定成同一个。
- 相同协议尽量用一个可配置替身覆盖成功/失败/空/部分/超时；不为每个断言维护多套夹具。
- **失败协议**：同时返回数据与错误的接口，在错误时返回可识别的污染结果（如 `{"id": "LEAKED", ...}`），断言错误 + 结果未泄漏/未写入 + 下游停止。空/零数据伴随错误与污染数据伴随错误都可能是合法分区时，用参数化保留两者，防止错误处理依赖数据真值。抛异常、Promise reject、回调 error 保持各自真实形态。
- 错误身份：完整错误对象/chain 属于契约时，替身抛出同一对象或保留原始 cause，不只抛同类型新错误。
- **替身与真实漂移**：替身只编码契约，不复制实现细节；真实依赖升级/行为变化时同步检查替身；关键接缝用少量集成测试/契约测试校准替身。

## 4. 反 mock 过拟合

| 症状 | 为什么坏 | 改成 |
|---|---|---|
| 断言私有方法/内部 helper 被调用 | 重构即碎，测的是实现不是行为 | 通过公开入口断言可观察结果/状态/输出 |
| 断言日志文案、内部调用顺序、缓存 key 细节 | 无契约依据的耦合 | 只断言契约规定的稳定语义；日志若属契约用专门断言 |
| 被测对象内部再 `vi.mock`/`patch` 自己的模块 | 测了桩，真实逻辑没运行 | 只替外部边界；领域逻辑保持真实 |
| 所有依赖都 mock 成“永远成功” | 永远绿，错误路径与集成错误漏网 | 至少覆盖依赖失败/空/部分结果，核心接缝加集成测试 |
| mock 返回什么就断言什么 | 同义反复 | 断言被测代码对返回值的处理（转换、状态、错误传播） |
| 替身行为与真实实现不一致（如真实返回 404，替身返回空对象） | 测试通过但线上错 | 替身对齐真实契约；关键路径用真实依赖/契约测试校准 |
| 大量 `verify` 锁死交互 | 合法重构会红 | 只验证契约要求的调用次数/参数/停止点 |

判断标准：**把被测实现换成行为等价的另一份实现（例如重命名私有函数、改变内部步骤顺序但外部结果一致），测试应仍绿；把外部可观察结果改错，测试应红。**

## 5. 异步、并发与时序

- **不用固定 sleep 猜测完成**。等待真实完成信号：事件/条件变量/barrier/channel/deferred（gate）/框架的 `waitFor`/`findBy*`；或注入 fake timer 精确推进。
- 需要观察“进行中”状态时：等“已进入”的信号（如 Fake 的 `entered` 事件/返回的 gate），断言外层仍 pending，再释放 gate，`await` 最终结果以及任务退出/清理。
- 只需最终结果时直接 `await`，不要额外加门控和 `setImmediate`；`setImmediate`/一次微任务让出只代表让出到特定阶段，不能当作“所有异步工作已排空”，也不能替代阶段信号。
- JS 定时器：用项目 fake timer（`jest.useFakeTimers`/`vi.useFakeTimers`）；推进后清空 pending timers 并在 teardown 恢复真实计时器；`vi.advanceTimersByTimeAsync` 用于 async 定时器。
- Python 异步：`asyncio.wait_for` 加超时防挂死（超时仅用于失败保护），通过 `asyncio.Event` 协调；`unittest.IsolatedAsyncioTestCase` 或 `asyncio.run`；后台任务在 teardown `cancel` + `await`。
- 线程/进程：用 `threading.Event`/`Barrier`/`queue.Queue` 同步；join 线程并检查异常；不用 `time.sleep` 等线程“应该完成”；共享可变状态加锁或用队列；并发测试断言不变量（最终计数、无重复、无泄漏），不依赖调度顺序。
- 超时测试：注入可控时钟/Fake，不真实等待；若必须真实超时，缩短到可接受且留足余量并标注。
- 并发单测尽量少而精：竞态/超卖/重复副作用用可控 gate 构造交错，而不是靠开 100 个线程碰运气；真正的并发压力放集成/压测。
- 连接/资源：每例创建独立实例，teardown 关闭；不共享连接/游标/临时文件。

## 6. 不稳定（flaky）测试的处理

出现“有时绿有时红”时，不要加 retry/加大 sleep 掩盖。按顺序排查：

1. **保存证据**：原始命令、环境（Python/Node 版本、OS、时区、env）、seed、失败信息、是否单跑/全套差异、失败率。
2. **时间**：读真实 now/依赖当前日期/时区/DST/超时太短/固定 sleep。
3. **随机**：未固定 seed、UUID、哈希顺序、并发调度。
4. **顺序与共享状态**：模块级缓存/单例/数据库/文件/环境变量残留；交换/打乱顺序复现；单跑绿全套红通常此因。
5. **资源与端口**：固定端口/固定临时路径/未关闭句柄/文件锁/并行测试冲突。
6. **未等待的任务**：异步未 await、回调/定时器/线程未结束、teardown 太早或太晚。
7. **真实竞态**：产品代码的 race 或测试用真实时序碰运气；把交错变成可控 gate 或修产品（需授权）。
8. **外部环境**：网络、时钟同步、CI 机器负载、共享服务；单测应消除真实外部依赖。

把根因变成可控条件后，用**原命令**连续/重复运行（如 20–50 次）验证稳定；有限重复只用于测量失败率与复验，不是靠重跑换来一次绿。若仍无法稳定：不要静默 retry/skip；降级为隔离的集成测试或标注为已知 flaky 并给出根因证据与影响。

## 7. 常用片段

**Python：临时目录 + 固定种子 + 环境恢复 + patch 正确位置**

```python
import os, random, tempfile, unittest
from pathlib import Path
from unittest import mock

class TestPriceService(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "prices.json"
        self.rng = random.Random(1234)          # 固定 seed
        self._env = os.environ.get("PRICE_TZ")
        os.environ["PRICE_TZ"] = "UTC"
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self._env is None:
            os.environ.pop("PRICE_TZ", None)
        else:
            os.environ["PRICE_TZ"] = self._env

    def test_retry_uses_injected_clock_and_stops_after_three_attempts(self):
        clock = FakeClock(start=1000.0)
        # patch 被测代码实际查找名称的位置：prices.clock，而不是 time.time
        with mock.patch("prices.clock", clock), \
             mock.patch("prices.load_gateway", side_effect=[TimeoutError("t1"), TimeoutError("t2"), GatewayOk(42)]) as gw:
            result = prices.fetch_with_retry(gateway=gw, retries=3, clock=clock)
        self.assertEqual(result.value, 42)
        self.assertEqual(gw.call_count, 3)
        self.assertEqual(clock.now(), 1000.0 + 1 + 2)   # 退避由注入时钟驱动
```

- `mock.patch` 目标必须是“被测模块查找该名字的位置”（`prices.clock`/`prices.load_gateway`）；patch 定义处（`time.time`）常常无效。
- 用 `with`/装饰器/fixture 自动恢复；`monkeypatch.setattr`/`setenv` 由 pytest 自动回滚；`addCleanup` 在 unittest 中保证清理。
- 异常/生成器/上下文管理器要驱动完整生命周期：`with` 退出、`gen.close()`、异常路径的清理与 `__exit__` 参数；管理器返回独立对象时，用角色可区分的对象验证“使用进入返回值、清理仍走管理器”。

**JavaScript/TypeScript：fake timers + gate，不 sleep**

```typescript
it("aborts in-flight request when the gate rejects", async () => {
  const entered = deferred<void>();
  const release = deferred<Response>();
  const gateway = { fetch: vi.fn(async () => { entered.resolve(); return release.promise; }) };
  const pending = loadProfile(7, { gateway, timeoutMs: 50 }); // 使用 fake timers
  await entered.promise;                 // 确认已进入依赖调用
  vi.advanceTimersByTime(50);            // 触发超时
  await expect(pending).rejects.toMatchObject({ code: "timeout" });
  expect(gateway.fetch).toHaveBeenCalledTimes(1);   // 契约：超时后不重试
});
```

- `jest.useFakeTimers()` / `vi.useFakeTimers()` 后在 `afterEach` 恢复（`jest.useRealTimers()`/`vi.useRealTimers()`），并 `jest.clearAllTimers()`/`vi.clearAllTimers()`。
- `jest.restoreAllMocks()` / `vi.restoreAllMocks()` 恢复 spy；模块 mock 用 `jest.mock`（提升到文件顶部）或 `vi.mock`，注意 ESM/CJS 与 import 前生效。
- `deferred` 自己实现（`let resolve!: (v: T) => void; const promise = new Promise<T>(r => { resolve = r; })`），不要依赖测试库自动提供。

**Python 并发 gate（不靠 sleep 碰运气）**

```python
import threading

def test_concurrent_deposit_does_not_lose_updates():
    account = Account(balance=0)
    entered = threading.Event()
    release = threading.Event()
    def slow_balance():          # 注入点在 repository，不在 Account 内部
        entered.set()
        release.wait(timeout=2)
        return 0
    repo = FakeRepo(on_read=slow_balance)
    t1 = threading.Thread(target=lambda: account.deposit(10, repo))
    t2 = threading.Thread(target=lambda: account.deposit(20, repo))
    t1.start(); t2.start()
    assert entered.wait(timeout=2)
    release.set()
    t1.join(timeout=2); t2.join(timeout=2)
    assert account.balance == 30
```

真实生产实现若不通过注入点协作，这个测试可能仍绿（假绿）——并发不变量要用能真正触发交错的 seam，或标注为集成/压力场景。

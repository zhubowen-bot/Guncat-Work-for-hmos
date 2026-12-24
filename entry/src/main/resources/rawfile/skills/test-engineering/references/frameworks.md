# 框架与测试发现（按项目实际选择）

写测试前先确认项目用哪套 runner 与约定。**仓库证据优先**：不要因为熟悉 pytest/Jest 就给一个纯 unittest 的项目引入新依赖，也不要假设本环境装了 pytest、Jest、Vitest 或 DevEco。本文件给出常见框架的最小可用片段与坑；最终以项目的配置文件、锁文件、邻近测试和 CI 为准。

## 0. 发现流程（先做，不要跳过）

1. 读仓库规则：README、CONTRIBUTING、AGENTS 里关于测试/构建/目录的约定。
2. 找测试入口：Python 看 `pyproject.toml`、`pytest.ini`、`tox.ini`、`setup.cfg`、`requirements*.txt`、`tests/` 或 `*_test.py`/`test_*.py`；JS/TS 看 `package.json` 的 `scripts` 与 `devDependencies`、lockfile、`jest.config.*`/`vitest.config.*`/`*.test.ts`；HarmonyOS 看 `oh-package.json5`、`build-profile.json5`、`entry/src/test`、`entry/src/ohosTest`、`hvigorfile.ts`。
3. 读 1–2 个邻近测试，照抄其 import、断言库、fixture、命名、异步写法；读一个最像目标的已有测试比读十篇文档有用。
4. 记录：工作目录、runner 可执行路径、原生命令、过滤方式、如何确认测试被发现（执行数量/测试名）。
5. 检查 runner 是否真实可用：

```bash
python3 -m pytest --version          # 仅当项目环境已安装；失败则不要 pip install
python3 -m unittest --help           # 标准库，总是可用
node --version                       # 仅说明 node 在；npm 包仍需项目已安装
test -d node_modules && echo "deps present"
```

本环境不能 `pip install`/`npm install`；缺 runner 时不要装依赖、不要伪称运行过。改用随包可运行的方式（标准库 `unittest`、`run_python` 小片段、已有 `node_modules` 的 `node --test`）验证能验证的部分，并明确写“已编写未运行/无法执行”。

## 1. Python：unittest（标准库，优先用于无第三方依赖的项目）

**命令**

```bash
python3 -m unittest -v                          # 发现当前目录（需包结构/路径正确）
python3 -m unittest tests.test_pricing -v       # 模块
python3 -m unittest tests.test_pricing.TestPricing.test_rejects_negative -v   # 单个 case
python3 -m unittest discover -s tests -p '*_test.py' -v                      # 显式发现规则
```

在 `run_python` 中直接调用 `unittest.main(argv=[...], exit=False)` 只适合小片段；完整套件用 `shell` 跑并记录退出码。

**片段**

```python
import json, tempfile, unittest
from pathlib import Path
from unittest import mock

class TestImportInvoice(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_reads_rows_and_keeps_order(self):
        src = self.dir / "in.csv"
        src.write_text("id,amount\n2,10\n1,20\n", encoding="utf-8")
        rows = parse_invoice(src)
        self.assertEqual([r.id for r in rows], [2, 1])
        self.assertEqual(rows[1].amount, Decimal("20"))

    def test_rejects_missing_file_with_stable_code(self):
        with self.assertRaises(InvoiceError) as ctx:
            parse_invoice(self.dir / "missing.csv")
        self.assertEqual(ctx.exception.code, "file_not_found")

    def test_partial_parse_reports_bad_rows(self):
        src = self.dir / "in.csv"
        src.write_text("id,amount\n1,abc\n2,5\n", encoding="utf-8")
        result = parse_invoice(src, on_error="collect")
        self.assertEqual([r.id for r in result.rows], [2])
        self.assertEqual([(e.row, e.code) for e in result.errors], [(2, "invalid_amount")])

    def test_retry_zero_first_then_fail(self):
        seen = []
        def gateway(attempt):
            seen.append(attempt)
            raise TimeoutError(f"attempt {attempt}")
        with mock.patch("billing.gateway", side_effect=gateway):
            with self.assertRaises(BillingTimeout):
                billing.charge(order_id=7, max_attempts=3)
        self.assertEqual(seen, [1, 2, 3])        # 停止点与尝试次数

    def test_uses_injected_clock(self):
        clock = mock.Mock(now=lambda: 1_700_000_000.0)
        with mock.patch("billing.clock", clock):
            self.assertEqual(billing.is_expired(expires_at=1_699_999_999.0), True)
            self.assertEqual(billing.is_expired(expires_at=1_700_000_001.0), False)

if __name__ == "__main__":
    unittest.main()
```

**要点与坑**

- `assertEqual` / `assertRaises` / `assertAlmostEqual` / `assertCountEqual` / `assertLogs` 优先于 `assertTrue`；`subTest` 用于参数化且保留每个样本的失败定位。
- `addCleanup` 按 LIFO 执行，即使测试失败也会清理；`setUpClass` 的共享状态如果可变，每例需重置。
- `mock.patch("billing.clock")` 必须指向**被测模块查找名字的位置**；`patch("time.time")` 经常无效或影响全局。用 `side_effect=[...]` 给出可控结果序列；用 `wraps=` 包真实实现做 Spy。
- `AsyncMock` / `IsolatedAsyncioTestCase` 用于 async；生成器与 context manager 要驱动完整生命周期（`with`、`gen.close()`、异常路径）。
- 用 `PYTHONDONTWRITEBYTECODE=1` 或事后清理 `__pycache__`；pytest 缓存 `.pytest_cache` 放仓库外/清理。
- 当前仓库的 `test/skills-harness/*_test.py` 就是标准库 `unittest` 风格，可直接参考其 `run_cli` 辅助与临时目录做法。

## 2. Python：pytest（仅当项目环境已安装）

**命令**

```bash
python3 -m pytest -q                                   # 全套
python3 -m pytest -q tests/test_pricing.py             # 文件
python3 -m pytest -q tests/test_pricing.py::TestPricing::test_negative -vv  # 单 case
python3 -m pytest -q -k "retry and not slow"           # 名称过滤
python3 -m pytest --collect-only -q                    # 只确认发现（执行数）
```

pytest 未安装时 `python3 -m pytest` 会报 `No module named pytest`：不要 `pip install`，改用 `unittest`/直接脚本并在交付说明。

**片段**

```python
import pytest

@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0", 0), ("1", 1), ("99", 99)],
    ids=["zero", "one", "upper"],
)
def test_parse_count_accepts_decimal(raw, expected):
    assert parse_count(raw) == expected

@pytest.mark.parametrize("raw", ["", "-1", "1.5", "abc"])
def test_parse_count_rejects_invalid(raw):
    with pytest.raises(InvalidCount) as exc:
        parse_count(raw)
    assert exc.value.code == "invalid_count"

def test_writes_report_to_tmp(tmp_path):
    out = tmp_path / "report.json"
    write_report(out, rows=[Row(id=1, amount=2)])
    assert json.loads(out.read_text(encoding="utf-8")) == {"rows": [{"id": 1, "amount": 2}]}

def test_uses_monkeypatched_env(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_MODE", "test")
    monkeypatch.setattr("billing.clock", FakeClock(1000.0))
    assert config_from_env().mode == "test"
```

**要点与坑**

- `tmp_path`、`monkeypatch`、`capsys`、`caplog` 由 pytest 自动清理；不要在测试里手写 `os.environ[...] =` 不恢复。
- `pytest.raises(..., match=...)` 的 match 是正则，只锁定稳定语义，不锁整段文案/堆栈。
- `@pytest.mark.asyncio`/`anyio` 需要项目已有对应插件；没有时用 `asyncio.run(...)` 或 `unittest.IsolatedAsyncioTestCase`。
- 覆盖率：仅当 `pytest-cov`/`coverage` 已安装时用；否则见 [coverage-and-mutation.md](coverage-and-mutation.md) 的标准库替代。
- 不要用 `pytest.ini`/`conftest.py` 的修改来绕开收集问题；配置变更需授权。

## 3. JavaScript / TypeScript：先确认 runner

读 `package.json`：

```json
{
  "scripts": { "test": "vitest run", "test:unit": "jest" },
  "devDependencies": { "vitest": "^2.0.0" }
}
```

- 用项目声明的包管理器与脚本（`npm test -- ...`/`pnpm test`/`yarn test`/`npx vitest run ...`），从拥有目标代码的 package/workspace 目录运行；不要跨包乱用根配置。
- 本环境无 node 包安装：仅当 `node_modules` 已存在（或项目自带可执行文件）时才可能实跑；否则写测试并标注“已编写未运行”，或用 `node --test`（Node 内置）验证不依赖第三方包的纯 JS 逻辑。

### 3.1 Jest（项目已安装时）

```bash
npx jest path/to/file.test.ts -t "retry stops after success" --runInBand
npx jest path/to/file.test.ts --listTests       # 确认发现
```

```typescript
import { describe, it, expect, jest, beforeEach, afterEach } from "@jest/globals";

describe("retryCharge", () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });
  afterEach(() => {
    jest.clearAllTimers();
    jest.useRealTimers();
    jest.restoreAllMocks();
  });

  it("stops after the third failure and surfaces the last error", async () => {
    const gateway = jest.fn()
      .mockRejectedValueOnce(new TimeoutError("t1"))
      .mockRejectedValueOnce(new TimeoutError("t2"))
      .mockRejectedValueOnce(new TimeoutError("t3"));
    const p = charge(orderId(7), { gateway, maxAttempts: 3 });
    const settled = expect(p).rejects.toMatchObject({ code: "timeout" });
    await jest.advanceTimersByTimeAsync(1_000 + 2_000);
    await settled;
    expect(gateway).toHaveBeenCalledTimes(3);
  });

  it("does not retry after success", async () => {
    const gateway = jest.fn()
      .mockRejectedValueOnce(new TimeoutError("t1"))
      .mockResolvedValueOnce({ receiptId: "r-1" });
    const p = charge(orderId(7), { gateway, maxAttempts: 3 });
    await jest.advanceTimersByTimeAsync(1_000);
    await expect(p).resolves.toEqual({ receiptId: "r-1" });
    expect(gateway).toHaveBeenCalledTimes(2);
  });

  it("rejects a negative amount", async () => {
    await expect(charge(orderId(7), { gateway: jest.fn(), amount: -1 }))
      .rejects.toThrow(InvalidAmount);
  });
});
```

**Jest 坑**：`jest.mock` 被提升到文件顶部，工厂不能引用外部变量（除非 `mock` 前缀变量）；ESM 项目需 `--experimental-vm-modules` 或项目配置，别硬套 CJS 写法；`jest.useFakeTimers()` 后 `await` 真实 Promise 可能不推进，用 `advanceTimersByTimeAsync`/`runAllTimersAsync`；`jest.restoreAllMocks` 只恢复 `spyOn`，`jest.clearAllMocks` 只清调用记录，按需组合。

### 3.2 Vitest（项目已安装时）

```bash
npx vitest run path/to/file.test.ts -t "retry stops after success"
npx vitest list path/to/file.test.ts        # 视版本；或用 run 输出确认发现
```

```typescript
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

describe("retryCharge", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.restoreAllMocks(); });

  it("does not retry after success", async () => {
    const gateway = vi.fn()
      .mockRejectedValueOnce(new TimeoutError("t1"))
      .mockResolvedValueOnce({ receiptId: "r-1" });
    const p = charge(orderId(7), { gateway, maxAttempts: 3 });
    await vi.advanceTimersByTimeAsync(1_000);
    await expect(p).resolves.toEqual({ receiptId: "r-1" });
    expect(gateway).toHaveBeenCalledTimes(2);
  });

  it("rejects invalid amount with a stable code", async () => {
    await expect(charge(orderId(7), { gateway: vi.fn(), amount: -1 }))
      .rejects.toMatchObject({ code: "invalid_amount" });
  });
});
```

**Vitest 坑**：`vi.mock` 同样提升；默认 ESM；`vi.spyOn(obj, "method")` 恢复用 `mockRestore` 或 `vi.restoreAllMocks()`；伪定时器与真实 `fetch`/网络互斥，测试里不要依赖真实网络；`vi.useFakeTimers({ toFake: ["Date", "setTimeout"] })` 按需只伪造成分。

### 3.3 Node 内置 `node:test`（无需安装第三方包）

```bash
node --test test/amount.test.mjs
node --test --test-name-pattern "rejects negative" test/amount.test.mjs
```

```javascript
import test from "node:test";
import assert from "node:assert/strict";

test("parseAmount returns integer cents", () => {
  assert.equal(parseAmount("12.5"), 1250);
});

test("parseAmount rejects negative values", () => {
  assert.throws(() => parseAmount("-1"), (err) => err.code === "negative_amount");
});

test("retry stops after success", async () => {
  const calls = [];
  const gateway = async (attempt) => {
    calls.push(attempt);
    if (attempt === 1) throw new TimeoutError("t1");
    return { receiptId: "r-1" };
  };
  // sleep 注入成立即返回，避免真实等待；退避策略由测试控制
  const result = await withRetry(gateway, { maxAttempts: 3, sleep: async () => {} });
  assert.deepEqual(result, { receiptId: "r-1" });
  assert.equal(calls.length, 2);        // 失败后成功即停止，不再多试一次
});
```

把重试等待注入成立即返回的 `sleep`，就不需要真实定时器或固定 sleep；若要验证退避时长，注入记录参数的 fake sleep 并断言序列。`node:test` 的 mock/timer API 随 Node 版本变化（Node 20+ 有 `mock.timers`），使用前先 `node --version` 并查本机 `node:test` 文档，不照搬。

**JS/TS 通用**：`toBe` 是 Object.is，`toEqual` 深比较，`toStrictEqual` 还比较类型/多余 undefined 属性——对象断言优先 `toEqual`/`toStrictEqual`；异步错误用 `await expect(p).rejects...` 或 `await assert.rejects(p, ...)`，不要 `try { await p } catch {}` 吞掉；不要 `setTimeout(..., 100)` 等结果；不要断言内部私有函数调用；ESM/CJS、路径别名（`@/`）与模块 mock 必须按项目配置。

## 4. ArkTS / HarmonyOS 单元测试（以仓库实际工具链为准）

**重要限制**：本环境没有 DevEco Studio/hvigor/真机/模拟器，不能实际运行 ArkTS 单元测试。交付 ArkTS 测试时必须标“已编写未运行”，并做能做的静态核对：imports 路径与导出一致、类型显式（ArkTS 禁止隐式 `any`/`unknown`、禁止无类型对象字面量、禁止解构赋值等，遵守仓库 `arkts-no-*` 约束）、异步/Promise 断言形态、测试在 `List.test.ets` 或测试入口中注册。不要在交付中声称“ArkTS 测试通过”。

**常见结构（先核对仓库）**

- 本地单元测试（不依赖设备 UI，运行较快）：`entry/src/test/`，常见 `List.test.ets`（导入各 `*.test.ets`）与 `LocalUnit.test.ets`；`oh-package.json5` 的 `devDependencies` 通常含 `@ohos/hypium`（部分项目另有 `@ohos/hamock`）。
- 设备/仪器测试：`entry/src/ohosTest/ets/test/`（`List.test.ets`、`Ability.test.ets` 等），依赖 `@ohos/hypium` 与 `UiTest`/`AbilityDelegator`，需要设备/模拟器，不在本技能默认范围。
- 运行方式：DevEco Studio 测试运行器或项目配置的 hvigor 测试任务；不同版本任务名/参数不同，以仓库 README/CI/构建脚本或 `hvigorw tasks` 输出为准。不要编造 `hvigorw test` 之类的命令。

**Hypium 风格片段（以仓库已用的 `@ohos/hypium` 版本与邻近测试为准）**

```typescript
import { describe, it, expect, beforeEach } from '@ohos/hypium';
// 路径按仓库实际目录调整：测试位于 entry/src/test/ 时通常相对到 ../main/ets/...
import { RetryPolicy } from '../main/ets/service/RetryPolicy';

export default function retryPolicyTest() {
  describe('retryPolicy', () => {
    let policy: RetryPolicy;

    beforeEach(() => {
      policy = new RetryPolicy(3, 100);
    });

    it('stops_after_success', 0, () => {
      expect(policy.shouldRetry(1, true)).assertFalse();
      expect(policy.shouldRetry(2, true)).assertFalse();
    });

    it('retries_until_third_failure', 0, () => {
      expect(policy.shouldRetry(1, false)).assertTrue();
      expect(policy.shouldRetry(2, false)).assertTrue();
      expect(policy.shouldRetry(3, false)).assertFalse();
    });

    it('rejects_invalid_max_attempts', 0, () => {
      expect(() => new RetryPolicy(0, 100)).assertThrowError('maxAttempts must be >= 1');
    });

    it('awaits_async_result', 0, async () => {
      const result: number = await Promise.resolve(42);
      expect(result).assertEqual(42);
    });
  });
}
```

- 常见断言方法名：`assertEqual`、`assertTrue`、`assertFalse`、`assertNull`、`assertUndefined`、`assertContain`、`assertThrowError`、`assertPromiseIsResolved`、`assertPromiseIsRejected`（具体可用集合以项目 `@ohos/hypium` 版本类型声明为准，先在 `oh_modules`/`node_modules` 或 `@ohos/hypium` 的 `.d.ts` 里核对；不要盲写不存在的 matcher）。
- 异步用例可 `async () => { ... }` 或在回调末尾调用 `done()`（版本支持时）；不要在 `it` 回调里启动异步却不返回/不 await/不 `done`，否则测试会“永远绿”。
- 依赖替换：优先对被测类注入接口/依赖（构造函数参数、方法参数、`@ohos/hamock` 若仓库已用）；不要 mock 被测类自身；静态导入的模块函数可用项目已有的 mock 方案，使用前确认仓库版本支持。
- 纯逻辑优先抽到不依赖 `@ohos` 运行时的模块（便于单测与静态检查）；需要 UI/Ability/驱动器的行为放 `ohosTest` 并标设备依赖。
- 本环境可做的替代验证：把等价纯逻辑用 `run_python`/`node` 写独立探针验证算法/边界推演，但只能标为“算法推演”，不能代替 ArkTS 编译运行证据；最好同时做静态检查（`read_file` 逐行核对类型、导入导出、分支与断言）。

## 5. 运行证据与失败归类

- **被发现**的证据：输出里出现目标测试名；报告显示该 case；或框架报告非零执行数量。退出码 0 但执行数为 0 → `not_discovered`。
- 扩大顺序：目标 case → 测试文件 → 包/模块 → 受影响工作区；全仓测试服从项目规则或用户要求（慢/需外部服务的套件可注明未跑原因）。
- 记录：命令、cwd、退出码、通过/失败/跳过数量、关键失败输出；多轮保持命令与环境可比。
- 失败分类：`behavior_failure` / `test_failure` / `environment_block` / `not_discovered` / `flaky`；从第一条因果错误修，最多三轮。
- 跳过必须显式且有理由（缺设备/缺可选依赖）；交付中列出跳过数量与原因，不能把 skipped 当 passed。
- 缓存/报告/临时产物使用仓库外目录或清理：`__pycache__`、`.pytest_cache`、`coverage.*`、`htmlcov/`、`node_modules/.cache` 等；不改 `.gitignore` 来掩盖生成物（需授权）。

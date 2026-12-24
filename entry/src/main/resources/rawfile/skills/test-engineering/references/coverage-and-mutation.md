# 覆盖率与变异：用缺口发现遗漏，用变异证明区分力

用户要求“提升覆盖率”、或需要判断测试是否充分时读本文件。先记住两句话：**覆盖率只说明哪些代码被执行过，不说明断言抓住了错误；变异只说明测试能杀死哪些被注入的错，不说明没有遗漏。** 两者都服务于契约，而不是代替契约。

## 1. 覆盖率口径（先对齐，再报数）

| 口径 | 含义 | 常见盲区 |
|---|---|---|
| 行/语句覆盖率（line/statement） | 至少执行过一次的行/语句 | 只执行了分支的一部分仍算覆盖；无断言也算 |
| 分支覆盖率（branch） | if/else、三元、短路 `&&` 与逻辑或、switch 各分支 | 默认值/异常分支、短路右值、循环 0 次/多次 |
| 函数/方法覆盖率（function） | 函数至少被调用一次 | 调用了但没断言结果 |
| 条件/路径覆盖率 | 组合条件或路径 | 工具少见；不要手工伪造数字 |
| diff 覆盖率 | 本次变更行/分支被覆盖的比例 | 对“提升现有代码覆盖率”不适用；适合评审新改动 |

- **报数必须带口径**：工具与命令、行/分支/函数三项、统计范围（文件/包/全仓）、排除项（生成的代码、迁移脚本、测试本身、显式排除的防御分支）、before/after。不同工具/口径的数字不可直接比较。
- 覆盖率是**发现遗漏的探针**：未覆盖行里哪些是契约重要路径（异常、失败回滚、空输入、边界等号、重试停止、缓存失效）？优先补这些，而不是先把容易的行刷到 100%。
- 不为覆盖率写无断言测试（只调用不断言），不删分支/加 `# pragma: no cover`/`/* istanbul ignore */`/`@pytest.mark.skip` 来美化数字，除非有依据证明该分支不可达/仅平台防御——并在报告里说明。
- 用户只要求“提升覆盖率”时：先跑基线覆盖率并记录 before；补有契约依据的代表性测试；复跑 after；报告差异与仍未覆盖及原因。

## 2. 工具与命令（有则用，没有就降级，不安装）

**Python**

```bash
# 项目已有 coverage.py 时（依赖已安装才可用）
python3 -m coverage run -m unittest discover -s tests -p '*_test.py'
python3 -m coverage report -m --include='src/*'
python3 -m coverage html -d /tmp/cov-html      # 产物放仓库外

# 项目已有 pytest-cov 时
python3 -m pytest --cov=src --cov-branch --cov-report=term-missing

# 未安装 coverage 时的标准库替代（只给行级粗略计数，口径不同，必须注明）
# 先建覆盖输出目录；tests 需要是可导入的包（有 __init__.py）或按项目实际布局调整。
# 注意用长选项 --module：trace 的 -m 是 --missing（不是 module），写成 -m 会把 unittest 当文件执行并报错。
mkdir -p /tmp/trace-cov
PYTHONPATH=. python3 -m trace --count --summary -C /tmp/trace-cov --module unittest discover -s tests -p '*_test.py'
```

- 上述形态已在本机验证（测试文件按 `*_test.py` 命名，如 `tests/pricing_test.py`）：输出“Ran 2 tests … OK”与 `pricing.cover` 行计数。`-p` 必须匹配实际测试文件命名——本仓库 harness 用 `*_test.py`，pytest 习惯常用 `test_*.py`；命名不匹配时 unittest 会静默输出“Ran 0 tests / NO TESTS RAN”，这是收集失败不是覆盖率 0%，必须换 pattern 或检查 `__init__.py`/`sys.path` 后重跑。若用 `unittest.main()` 的独立脚本入口，它会把 trace 自己的参数当 unittest 参数解析（同样 0 tests），改为显式 TestLoader 或 `unittest.main(argv=[sys.argv[0]])`。
- `coverage run` 前确认 `coverage` 可 import（`python3 -c "import coverage"`）；不可用时不安装，改用 `trace` 或 `sys.settrace` 小脚本做粗粒度“哪些行/函数被走到”的观察，并在报告标“标准库 trace 行覆盖，非 branch coverage”。
- `sys.settrace` 轻量示例（放临时脚本，不写仓库）：

```python
import sys, io, contextlib, unittest, os
sys.path.insert(0, os.getcwd())          # 让当前工作区下的 tests 包可被 discover 导入
executed = set()
def tracer(frame, event, arg):
    if event == "line" and frame.f_code.co_filename.endswith("pricing.py"):
        executed.add(frame.f_lineno)
    return tracer

loader = unittest.TestLoader()
suite = loader.discover("tests", pattern="*_test.py")
sys.settrace(tracer)
with contextlib.redirect_stdout(io.StringIO()):
    result = unittest.TextTestRunner(verbosity=0).run(suite)
sys.settrace(None)
print("executed lines:", sorted(executed), "ok:", result.wasSuccessful(), "tests:", result.testsRun)
if result.testsRun == 0:   # 先排除收集失败，再谈覆盖率（pattern 需匹配测试文件命名）
    raise SystemExit("not_discovered: 0 tests ran；检查 pattern（*_test.py / test_*.py）与 sys.path")
```

  本机已验证：测试文件命名为 `tests/pricing_test.py` 时输出 `executed lines: [2, 3, 4] ok: True tests: 2`；若用 `test_pricing.py` 而 pattern 仍是 `*_test.py`，就会得到 `tests: 0`——此时停止，不要报告覆盖率。该脚本只能说明“行被执行”，还会被多线程/异步/异常退出干扰；用来找明显未触碰的函数/分支，不要当精确覆盖率。

**JavaScript / TypeScript**（仅项目已装时）

```bash
npx vitest run --coverage               # 需要 @vitest/coverage-v8 等已安装
npx jest --coverage --collectCoverageFrom='src/**/*.ts' path/to/file.test.ts
npx c8 node --test test/amount.test.mjs # 需要 c8 已安装
```

未安装覆盖率工具时不安装、不伪造百分比；可用人工阅读测试与源码对照、`node --test` 执行确认、或输出“未测覆盖率”。关注 `--coverageProvider` 与 include 范围，避免只统计被 import 的文件造成虚高。

**ArkTS / HarmonyOS**：覆盖率依赖 DevEco/hvigor 的插桩与测试运行器；本环境不可用，不要编造数字。可做静态核对：目标分支是否都有对应测试用例（人工映射表），交付标“未测覆盖率/未运行”。

## 3. 读缺口：从“未覆盖”到“该补什么”

1. 列出未覆盖的行/分支/函数，按**契约重要性**排序，不按行号顺序：
   - 错误处理与失败后状态（catch、rollback、cleanup、错误映射）；
   - 边界判断的另一侧（`<=` 的等号分支、空集合、缺失字段）；
   - 重试/停止/取消路径；
   - 缓存命中/失效/过期；
   - 权限/租户/限额判断；
   - 序列化/编码/时区/精度；
   - 公开 API 的默认参数与可选分支。
2. 对每个缺口问：这是契约行为、防御性不可达、还是历史遗留/平台代码？
   - 契约行为 → 补一个“设置与断言不同”的代表测试（同一轨迹已在别处覆盖则不必重复）。
   - 防御性不可达（如类型系统已保证、仅平台不支持的分支）→ 记录原因，不强行测；如工具支持排除，用最小排除并写明依据。
   - 需要真实集成才能到达（真实 DB/HTTP/设备）→ 放集成测试并标注环境，或用替身精确模拟该失败。
3. 补测试时优先验证**断言质量**：新覆盖的行是否有具体断言？如果只是让行被执行而没有任何断言能因该行出错而失败，它仍然可能“假绿”。
4. 复跑同一命令比较 before/after；报告口径变化与新增覆盖的分支/行；不要拿“总行数变多”来掩盖比例变化。

## 4. 变异测试思路

变异 = 在**代码副本**里故意引入一个小错误，运行测试，看测试是否失败（killed）。它回答“如果实现在这里错了，我的测试抓得住吗”。

### 4.1 手工变异清单（低成本、按需）

一次只改一处，改完还原；用仓库外副本或 `git diff` 核对原仓库未被污染。优先对本次新增/修改的关键逻辑与高风险分支做。

| 类别 | 变异示例 | 应被哪类断言抓住 |
|---|---|---|
| 算术/比较 | `+`→`-`、`*`→`/`、`<`↔`<=`、`>`↔`>=`、`==`↔`!=` | 边界两侧、精确结果 |
| 布尔/条件 | `and`↔`or`、取反、删掉校验条件 | 负例、非法输入 |
| 返回值 | `return x`→`return None`/`0`/`[]`/旧值；交换两个返回字段 | 完整结果/顺序 |
| 错误处理 | 吞掉异常（`except: pass`）、错误类型/码改错、返回部分结果不清空、错误后继续执行 | 错误身份、污染检查、停止点 |
| 状态/副作用 | 删掉写入/清理/缓存失效/通知、更新两次、更新到错误 key | 状态断言、调用次数、相邻键保持 |
| 循环/重试 | 提前返回、多循环一次、成功后继续重试、上限 off-by-one | 尝试次数、停止点、边界 |
| 顺序 | 排序去掉/反转、并发完成顺序假设 | 顺序契约/不变量 |
| 空值 | null/空集合/缺失字段改为默认值 | 空与缺失分区 |
| 时间/精度 | 舍入方式改变、时区处理改变、边界时刻 `<`↔`<=` | 精度/边界断言 |

**判定**：测试变红 = killed（好）；仍绿 = survived。对 survived 要么补一条有契约依据的断言（不要只断言实现），要么确认它是等价变异（不改变任何可观察行为）并记录理由。不要为了杀等价变异写脆断言。

### 4.2 工具化变异（仅当项目已有）

- Python：`mutmut`、`cosmic-ray`；JS/TS：`Stryker`/`@stryker-mutator/core`。先确认项目依赖/配置里已有，不要安装；按项目命令运行，只对本次改动相关文件/函数做，限制时间预算，产物放仓库外。
- 报告口径：mutation score = killed / (killed + survived)（按工具定义，注意 no-coverage/ignored 的归类）；同时列出存活变异与对应位置、是补测、等价还是暂不处理。分数只作方向，不能替代契约评审或覆盖率缺口分析。
- 没有工具时用手工变异清单挑 5–10 个关键变异即可；不要为了“看起来充分”批量制造重复变异。

## 5. 假绿识别清单（“通过”也可能是假的）

| 假绿来源 | 现象 | 验证/修正 |
|---|---|---|
| 没被发现 | 退出码 0，但执行数 0；文件不匹配 testMatch/pattern | `--collect-only`/`--listTests`/输出计数；核对发现规则 |
| 测试被跳过/静默排除 | skipped/xfail/pending 数量异常；条件跳过在 CI 总成立 | 检查 skip 原因；交付列出 skipped；不要 `skip` 掉失败测试 |
| 断言被吞 | 异步测试没 await/没 done；断言在 try/catch 或回调里没冒泡 | 让测试返回/await Promise；只包被测调用；故意断言 false 确认会红 |
| 只测了桩 | mock 返回什么就断言什么；被测逻辑未执行 | 替身只替外部边界；加真实逻辑路径/集成校准 |
| 断言太弱 | 只断言非空/长度/truthy/“被调用了” | 具体结果、字段、错误、状态、次数 |
| 异常测试太宽 | `assertRaises(Exception)` 把断言错误也当预期异常 | 精确异常类型/码；把断言移出 with 块 |
| 环境分支不同 | 测试走 mock/fallback，生产走另一分支；feature flag/OS 差异 | 覆盖真实启用的分支；配置显式固定 |
| 随机偶然过 | 无固定 seed 或依赖数据恰好满足 | 固定 seed/确定性输入；边界样本 |
| 只跑了新测试 | 新测试绿，旧测试因行为变化失败 | 跑文件→模块→受影响回归 |
| 构建/编译产物过期 | 跑的是旧产物/缓存 | 清缓存或使用项目原生命令重跑；记录 revision |
| 断言自身不变 | 用被测函数算期望；快照盲更新 | 期望来自独立 oracle/契约常量；快照 diff 要人工审 |

## 6. 覆盖率提升工作流（可直接执行）

1. **基线**：确认 runner 与覆盖率工具可用性；跑一次 before 覆盖率并记录命令/口径/数字；保存到仓库外。
2. **缺口排序**：导出未覆盖行/分支清单（`term-missing`/`lcov`/`html` 打开看，或 `trace` 输出），按契约重要性映射到行为表。
3. **补测试**：优先错误路径、边界另一侧、状态/重试停止、缓存失效；每个新测试写清契约依据与预期错误实现；遵循 [test-design.md](test-design.md) 与 [isolation-and-fakes.md](isolation-and-fakes.md)。
4. **验证区分力**：对新测试做一次轻量变异（翻转对应条件/删状态更新），确认变红；记录结果。
5. **复跑**：同口径 after 覆盖率；确认新测试被收集、旧测试未回归、无新增 skip。
6. **交付**：before/after 与口径、补了哪些契约、仍缺哪些与原因（不可达/需集成/暂不处理）、变异自检结果、未验证项；不要把覆盖率数字单独当质量结论。

## 7. 反模式速查

- 用“覆盖率 95%”推断“测试可靠”——不成立；看断言与变异。
- 为了 100% 给 getter/构造器/防御分支写只调用不断言的测试。
- 用 `pragma: no cover`/`istanbul ignore`/`skip` 让数字好看。
- 只测行执行不断言；断言写死实现细节来“杀变异”。
- 工具不在环境里却写出“coverage 98%”的报告；不同口径的数字混比。
- 手工变异改了原仓库代码后忘记还原/核对 diff；或用等价变异存活来声称测试强。
- 只对新增测试跑覆盖率，不看所属模块旧测试是否回归。

# 原生 Python（run_python）与跨域桥（npy）

> **历史文档**：本文记录 7.0.0 时期"QEMU VM + 原生 Python"的测量与设计。7.0.0-alpha 起 shell
> 已改为 IEC 原生执行核（无虚拟机），`npy` 跨域桥随 VM 一并移除；shell 里的 `python3`
> 直接指向同一个 `libpython3.12.so`。当前架构见 [iec-runtime.md](iec-runtime.md)。

> 起因：实机测量发现，VM（QEMU TCI 解释执行）里的 Python / awk / sh 比原生慢 **2~3 个数量级**。
> 同一台机器上的对照实验（`tooling/linux-vm/bench.sh`，已随虚拟机方案删除）显示 TCI 比 JIT 慢 5–23×，
> 说明惩罚在**指令仿真层**，与语言无关。既然 JIT 权限拿不到，就换一条路：**把解释器编译成
> HarmonyOS 原生 `.so`，在应用进程内直接跑**（AOT），彻底绕开仿真。

---

## 1. 两个东西，一个解释器

| 能力 | 谁在跑 | 用在哪 |
| --- | --- | --- |
| `run_python` 工具 | 应用进程内的 CPython 3.12（`libpython3.12.so`） | AI 直接写 Python 算/处理数据 —— 默认路径 |
| `npy` 命令（VM 内） | **同一个**原生解释器（经 9p 通道转发） | 已经在 shell 管道里，需要中间插一段 Python |

两者共用同一个工作区目录（`filesDir/workspaces/<会话>`），所以文件互通，不需要拷贝。

## 2. 目录与数据交换

```
宿主(ArkTS/Native)                          VM(Alpine, QEMU TCI)
  filesDir/workspaces/<会话>  ──virtio-9p──►  /mnt/workspaces/<会话>
        ▲                                        │ bind mount
        │                                        ▼
        │                                    /workspace   ← 两边同一批 inode
  PythonService.run(code)                        │
        │                                        ├─ python3 …（VM 内的，慢）
        └────────────────────────────────────────┴─ npy …（转发到宿主，原生速度）
```

* `run_python` 的 `workDir` 直接就是工作区绝对路径，脚本里写 `open("data/a.csv")` 与 `read_file("data/a.csv")` 是同一份文件。
* `npy` 的 cwd 由它自己解析成**相对 `/workspace`** 的路径传给宿主，宿主拼回同一份目录。

## 3. npy 的协议（复用 shell 的命令通道）

```
VM:  npy [-c 代码 | 脚本.py] [参数…]
      └─ 写 ipc/<会话>/call/<id>/{code,argv,cwd,timeout,stdin,ready}
宿主: LinuxShellService.waitGuest 在等外层任务的同时轮询 call/：
      └─ PythonService.exec() → 写 ipc/<会话>/out/<id>/{stdout,stderr,code,done}
VM:  shim 读回结果 → 打印 stdout/stderr → exit <code>
```

要点：

* **嵌套而非阻塞**：宿主在等 shell 任务时顺手服务 `npy`，不需要第二个线程或新协议。
* **ready 最后写**、**done 最后写**：两边都以这两个标记判断"请求/结果完整"。
* **路径翻译**：`cwd` 说相对路径；`/workspace/...` 的绝对路径不跨域（原生侧看不到 VM 的根）。
* **超时**：客人侧 `NPY_TIMEOUT`（默认 30s）兜等待，宿主侧按 `timeout` 文件给解释器超时。

实测（宿主 JIT，端到端含 9p 往返）：单次 `npy -c 'pass'` 约 **134 ms**；同样的事在 VM 里
`python3 -c pass` 是 **3.1 s**（≈23×）。

## 4. 原生 CPython 的构建

```bash
TOOL_HOME=/opt/ohos-cmdline/command-line-tools \
BUILD_PYTHON=/opt/py312/bin/python3.12 \
bash tooling/python/build-cpython-ohos.sh
```

产物（已在仓库里，HAP 直接打包）：

| 产物 | 位置 | 大小 |
| --- | --- | --- |
| `libpython3.12.so` | `entry/libs/arm64-v8a/` | 5.8 MB |
| `python312.zip`（纯 Python 标准库，**不压缩存储**） | `entry/src/main/resources/rawfile/python/` | 9.6 MB |
| 51 个 C 扩展（`_json.cpython-312-aarch64-linux-gnu.so` 等） | `entry/libs/arm64-v8a/` | 3.5 MB |
| `libz.so`（zlib 1.3.1，供 `zlib`/`binascii` 扩展链接） | 同上 | 90 KB |

两个踩过的坑，脚本里已经处理：

1. CPython 的 `config.sub` 不认 `aarch64-linux-ohos` → 用 `--host=aarch64-linux-gnu` +
   编译器包装器把 `--print-multiarch` 对齐成 `aarch64-linux-gnu`（编译目标仍是 OHOS）。
2. 标准库 zip 必须 **`zip -0` 存储**：zipimport 解压依赖 zlib 扩展模块，而它是应用 lib 目录里的 `.so`，
   启动早期加载失败会让解释器起不来。存储模式还省掉每个模块的 inflate，HAP 自身是 zip 会再压一次。

**必须让扩展显式 `DT_NEEDED` libpython**：设备上扩展是 dlopen 加载的，若只 `NEEDED libc.so`，
`PyModuleDef_Init` 这类符号只能去全局作用域找，而鸿蒙上找不到（实机报
`Error relocating … math…so: PyModuleDef_Init: symbol not found`）。构建脚本因此改写
`BLDSHARED` 追加 `-lpython3.12`，并把 libpython 的 SONAME 规范成 `libpython3.12.so`；
加载器会先装 libpython 再直接绑定符号 —— 和 `libqemu` 找 `libslirp.so.0` 是同一条路径。

关掉的扩展：`_ssl`/`_hashlib`（无 OpenSSL）、`_sqlite3`、`_ctypes`（无 libffi）、`_locale`、
`curses`/`readline`/`_tkinter`、`_bz2`/`_lzma`、`_uuid`、`_multiprocessing` 等
（后续已按 §6.1 与 [python-third-party.md](python-third-party.md) 补回 `_ssl`/`_hashlib`/`_sqlite3`/
`_bz2`/`_lzma`/`_multiprocessing`，这里的清单是最初那版的裁剪结果）。
`json`/`csv`/`decimal`/`zlib`/`hashlib`（无 OpenSSL 部分）/`math`/`statistics` 等都可用。

## 5. 运行期布局与释放

首次调用 `run_python`（或 VM 里首次 `npy`）时，把 rawfile 释放到 `filesDir/python/`：

```
filesDir/python/lib/python3.12/python312.zip   ← 标准库（zipimport 直接读）
<应用 lib 目录>/libpython3.12.so                ← 解释器
<应用 lib 目录>/libz.so                         ← zlib
<应用 lib 目录>/*.cpython-312-*.so              ← C 扩展（运行期并进 PYTHONPATH）
```

为什么扩展不放 rawfile 而要放进 `libs/`：**设备上只有应用 lib 目录里的 `.so` 允许 `dlopen`**，
数据目录里的 ELF 会被 linker/沙箱拒绝（QEMU 的 `.so` 一直放在这里也是同一个原因）。
应用 lib 目录的绝对路径不需要写死 —— native 侧用 `dladdr(Py_Initialize)` 反查 libpython 落在哪，
再把它追加进 `PYTHONPATH`。

解释器启动参数（native 侧 `setenv` 后 `Py_Initialize()`）：

```
PYTHONHOME   = filesDir/python
PYTHONPATH   = filesDir/python/lib/python3.12/python312.zip:<应用 lib 目录>
PYTHONUTF8=1  PYTHONDONTWRITEBYTECODE=1  PYTHONNOUSERSITE=1
```

释放由 `filesDir/python/.version`（`versionCode` + `WORK_PY_RUNTIME_REV`）判定，换运行库只需改常量。

### 5.1 三层布局（2026-10 起）

| 层 | 位置 | 内容 | 为什么要分层 |
| --- | --- | --- | --- |
| 应用 lib | `entry/libs/arm64-v8a/` | `libpython3.12.so` + 所有 C 扩展 `.so` + 依赖库(zlib/ssl/sqlite/numpy/pandas/PIL/matplotlib/lxml/Crypto…) | **设备上只有这里能被 dlopen** |
| 数据目录 zip | `<base>/python/lib/python3.12/{python312,site-packages}.zip` | 标准库、纯 Python 三方库 | zipimport 读得到，省空间 |
| 数据目录普通文件 | `<base>/python/lib/python3.12/{extras/,fonts/,cacert.pem}` | numpy/pandas/PIL/matplotlib/lxml/Crypto 的 `.py`、中文字体、CA 证书 | hvigor 打包时**会丢掉 libs 里的 `.py`**；字体/证书用 `os.path` 定位，zip 里拿不到 |

`sitecustomize.py` 负责把两层缝起来：把应用 lib 目录接进扩展搜索路径(`sys.meta_path` 末尾的
finders)、导出 `GUNCAT_PY_LIBDIR` 给 PyCryptodome 这类用 ctypes 按路径加载的库、
并在启动时装上中文字体钩子(`import matplotlib` 即自动注册思源黑体)。

## 6. 执行模型与限制

* **单实例、串行、但对 UI 异步**：native 侧有 `g_running`/`g_busy` 前置判定，ArkTS 侧还有 promise
  链；两个调用不会同时进解释器。NAPI 入口本身是 `napi_async_work`：参数解析在 JS 线程完成，Python
  在专属 runner 线程执行，JS/UI 线程只等待 Promise。长 `import` / 计算期间界面仍可滚动、点按、
  查看日志，不会把主线程卡住。超时后被"放弃等待"的任务没结束之前，新调用**直接拒绝**（不排队，
  避免把 CPU 烧满），任务一结束自动恢复 —— 不需要重启应用。
* **globals 隔离 + 进程级状态回滚**：每次执行用全新 dict；除此之外每次调用前后对 `sys.path` /
  `os.environ` / `warnings.filters` / logging 根级别与 handler / `random`（重新播种）/ numpy 打印
  选项与 `seterr` 做快照与回滚。解释器常驻不能让上一轮的副作用漏到下一轮（实机复现过：
  `random.seed(12345)` 后下一轮首个 `random()` 就是该种子的首值、`warnings.simplefilter("ignore")`
  会一直吞警告、`sys.path.append(...)` 会改变后续模块解析）。`sys.modules` 的 import 缓存**故意
  保留** —— 这是常驻解释器的全部性能来源。
* **stdout/stderr 捕获**：不再用 `io.StringIO`（它没有 `.buffer`，`fileno()` 抛
  `UnsupportedOperation`，而 `os.write(1, …)` 会直接漏到宿主进程的 stdout）。现在把 fd 1/2
  `dup2` 到 scratch 里的真实文件，`sys.stdout/sys.stderr` 换成包着 fd 的 `TextIOWrapper`：
  `print` / `sys.stdout.buffer.write` / `sys.stdout.fileno()` / `os.write(1, …)` 四条路径都落进
  同一份输出，顺序自然。`dup` 失败时回退到 StringIO。
* **超时**：启动器用 `ast` 给循环注入截止检查（`while` 逐轮、`for` 每 256 轮），到点抛
  `TimeoutError('run_python 超时(ast-deadline)')`；阻塞在 C 调用里的无法中断，宿主按"放弃等待"处理。
* **fork 可以，exec 不行**：`os.fork()` 可用（`guncat_mp` 就靠它），`subprocess` 只能直接 exec
  单个程序（没有 shell）；`multiprocessing` 只支持 fork 上下文 —— `spawn`/`forkserver` 要重新 exec
  解释器，而设备上的解释器是 `.so`、没有可执行体（`sys.executable` 为空），现在会**明确抛
  RuntimeError**（早先是静默 `exitcode=255`，`start()`/`join()` 都不报错）；`Queue`/`Pool`/`Lock`
  要 `/dev/shm`（沙箱里没有），用 `guncat_mp`。
* **网络**：`ssl` / `_hashlib` 与 `cacert.pem` 随包，`requests` / `urllib` 的 https 可用。
* **第三方包**：numpy / pandas / scipy / Pillow / matplotlib / lxml / PyCryptodome 等已随包
  （见 §6.1）；运行期不能 `pip install`。
* **解释器安装树只读**：`sys.prefix` 下的文件由审计钩子（`sys.addaudithook`）保护，
  `open(..., "w")` / `os.mkdir` / `os.remove` / `os.chmod` 等一律 `PermissionError`。那棵树是
  **此后每一次调用、每一个会话**都会 import 的代码，写进去等于持久代码注入（实机验证过：
  往 `sys.prefix` 写文件是成功的）。

## 6.1 标准库可用性（实机口径）

| 可用 | 说明 |
| --- | --- |
| 全部**纯 Python** 模块 | `json`/`csv`/`re`/`statistics`/`fractions`/`pathlib`/`argparse`/`logging`/`difflib`/`shutil`/`typing`/`dataclasses`/`textwrap`/`glob`/`traceback`… |
| C 扩展 | `_json` `_csv` `zlib` `binascii` `math` `cmath` `_struct` `array` `_datetime` `_random` `_statistics` `_socket` `select` `mmap` `_decimal` `_elementtree` `pyexpat` `unicodedata` `_md5` `_sha1` `_sha2` `_sha3` `_blake2` `_posixsubprocess` `_queue` `_pickle` `_heapq` `_bisect` `_asyncio` `_contextvars` `fcntl` `termios` `resource` `grp` `syslog` |

`hashlib` 没有 OpenSSL 后端，但会走 `_md5`/`_sha*`/`_blake2` 这些内置实现，`md5`/`sha256` 等**可用**。

| 不可用 | 原因 |
| --- | --- |
| `ctypes` | 未编 libffi |
| `curses` / `readline` / `tkinter` / `_locale` / `dbm.gnu` | 依赖库或窗口系统，沙箱里用不上 |
| `multiprocessing` 的 `Queue`/`Pool`/`Lock`、`spawn`/`forkserver` | 需要 `/dev/shm` 或重新 exec 解释器；`fork` 上下文与 `guncat_mp` 可用（见 §6） |

> 2026-10 补充：`sqlite3`（SQLite 3.45.3）、`ssl`/`_hashlib`（OpenSSL 3.0.15）、`bz2`（bzip2 1.0.8）、
> `lzma`（xz 5.4.6）已通过 [`build-native-deps.sh`](../../tooling/python/build-native-deps.sh) 交叉编译进来，
> 依赖库随包放在 `entry/libs/arm64-v8a/`（`libssl.so.3` / `libcrypto.so.3` / `libsqlite3.so` / `libbz2.so` / `liblzma.so.5`），
> 扩展通过 `DT_NEEDED` 找它们。`hashlib.pbkdf2_hmac` / `scrypt` 也随之可用。

### 6.2 超时: 为什么不是"发信号打断"

先说结论: **绝不能用信号去打断解释器**。实机做过 7 次对照实验(timeout_ms=1000~1500 对 3~10 秒的任务):

| 现象 | 次数 | 机制 |
| --- | --- | --- |
| 超时被完全忽略, 任务跑满设计时长 | 5 | 应用进程里 SIGINT 的处置是 `SIG_IGN`, 信号直接丢弃 |
| 到点**直接闪退** | 2 | 同一时刻 SIGINT 是 `SIG_DFL`, 信号一到进程就被杀 |

上一版用 `pthread_kill(运行线程, SIGINT)`, 在桌面 Linux 上 100% 成功(POC 验证过), 但在鸿蒙应用进程里
信号处置不由我们掌控 —— 等于把进程生死交给了一个不可控的信号。另外两条路也实测不通:
`PyErr_SetInterrupt()` 只在 CPython 认定的 main thread 上生效(跨线程会被丢弃, 日志里那句
`Signal 2 ignored due to race condition` 就是它), `PyThreadState_SetAsyncExc()` 恒返回 0。

现在的方案是**两层, 全在可控范围内**:

1. **硬截止(AST 注入)**: 执行前用 `ast` 给**所有 while 循环**的循环体首行、以及 `for` 循环的循环体插入
   `if __guncat_deadline and __guncat_now() > __guncat_deadline: raise TimeoutError('run_python 超时(ast-deadline)')`。
   纯 Python 层, 不可能伤到进程。实测 `while True` 在 1.5 秒时准点抛出。
2. **软超时(宿主侧)**: 宿主等 `timeout_ms + 1.5s` 仍没结束, 就放弃等待并返回"超时(未中断, 任务仍在后台运行)"。
   覆盖 AST 管不到的情况(超长 `for`、阻塞在 C 调用里)。

**覆盖范围(实机验证过的边界)**:

| 写法 | 硬截止 | 行为 |
| --- | --- | --- |
| `while True:` / `while 1:` | ✅ | 到点抛 `TimeoutError('run_python 超时(ast-deadline)')`, 可被用户 `try/except` 接住, 通道保持可用 |
| `while <条件式>:`(如 `while time.time()-t0 < 2:`) | ✅ | 同上 |
| `for i in range(N):` | ✅ | 每 256 轮用循环变量取模看表（每轮只多一次位运算, 微循环 +42%、真实逐行处理约 +5%） |
| `for x in <其它可迭代>` | ✅ | 包一层生成器, 每 256 项看表 |

`for` 循环用**采样**: range 循环每轮只做一次 `i & 255`(约 30ns), 每 256 轮才真正看表一次;
其它可迭代对象包一层生成器, 每 256 项看表。掩码是常量, 所以 8191 与 255 的**每轮开销完全一样**;
取小值是因为循环体慢时(比如每轮 5ms)采样间隔会被放大 —— 8192 轮要等 40 秒才看表, 等于没有超时。实测 500 万次 range 循环 320ms → 453ms(+42%),
遍历 100 万元素列表 49ms → 103ms; 真实工作负载(CSV 逐行、字符串处理)里循环体本身是微秒级, 开销可忽略。

**性能边界(实测, 不是缺陷)**: 会话首次调用约有 2 倍冷态开销(缺页 + CPU 升频), 之后进入稳态;
连续满载 3 秒后移动端 TDP 降频约 14%(1500³ 矩阵乘前段 100ms → 后段 114ms)。设 `timeout_ms` 时
按实测耗时的 **1.2 倍**留余量。

**熔断策略**: 软超时后, 只要那个任务还在跑, `run_python` 就**直接拒绝**(不排队); 任务一结束
(`g_busy` 归零)自动恢复。同时最多允许 **2 个**未回收任务挂着(只计软超时 —— 硬超时是干净回收的,
不计数), 超过就暂时拒绝新调用, 等它们结束。**没有「永久停用」**: 早先按 `timedOut` 记账, 两次正常
的 `TimeoutError` 就把整个会话的 Python 锁死(只能重启应用), 这个缺陷已修掉。

执行本身固定在一个**专属线程**上(第一次调用时创建, 由它 `Py_Initialize`, 之后所有调用都投递给它) ——
解释器的线程态、GIL 记录都绑在初始化它的线程上, NAPI 回调落在别的线程会出各种怪问题。

**为什么 NAPI 入口必须是异步的**: 早先 `runPython` 是同步 NAPI 函数, ArkTS 调用它时 UI 线程会
一直等 `DispatchToRunner` 的 condition_variable。实测一次 `import numpy/pandas/scipy` 就让主线程
阻塞超过 6 秒, 系统 `FreezeDetector` 按 `THREAD_BLOCK_6S` 记录 `APP_FREEZE` 并杀掉进程 ——
用户看到的就是"冻屏一下, 然后应用直接消失", 不是 Python 自己崩。现在执行放在
`napi_async_work` 的 worker 上, 完成后再回 JS 线程 resolve, UI 线程全程不等待。

runner 线程还会把 nice 值调低一档(`setpriority(PRIO_PROCESS, 0, 5)`), 让主线程/渲染/输入在
CPU 满载时仍能优先调度; 耗时超过 1 秒的调用结束后会尝试 `malloc_trim(0)`(glibc 有, musl
没有, 缺失时无副作用), 把已释放的堆页尽量还给系统。

## 6.3 内存(进程被杀是 SIGKILL, 捕获不到)

* **常驻成本**: 解释器不重启, 已经 import 的库就一直占着 —— 全库(numpy/pandas/scipy/
  matplotlib/PIL/docx/openpyxl/requests/lxml)加载后本进程 RSS 约 **1.1~1.2 GB**, `VmHWM` 同一量级。
  这是常驻换来的速度的代价, 不是泄漏。
* **每次调用会释放用户命名空间**: `exec` 用的 dict 挂在 `__main__._globals` 上, 早先要等**下一次**
  调用才被替换 —— 上一次脚本里 400 MB 的数组会一直占着 RSS(实测对象确实还活着)。现在
  `finally` 里 `_globals.clear()`, 并且只在本次 RSS > 400 MB 时才 `gc.collect()`(避免空调用白付开销)。
* **内存提醒**: 调用前后读 `/proc/self/status` + `/proc/meminfo`(不 import psutil); 满足任一条就提醒:
  系统可用 < 2 GB、本进程 RSS > 1.5 GB、本次调用把 `VmHWM` 顶高 > 512 MB。提醒放在工具结果最前面
  (单独字段, 不混进 stderr/error), 同时写 hilog。
  已知失败时会附 `mem rss=... peak=... avail=... (kB)`。
* **为什么不做硬配额**: `setrlimit` 是**进程级**的, 会一起约束 ArkTS 线程, 值给错就换成另一种崩法;
  真正能挡住 SIGKILL 的只有"解释器跑在子进程里", 那是重写执行架构的事。现在走"可观测 + 提醒"。

## 7. 排障信号

`run_python`/`npy` 失败时，返回值里会带**运行库诊断**（native 侧在启动器没写出结果时用最小脚本再探一次）：

```
Python 启动器没有产出结果(rc=-1, 兜底诊断 rc=0)
—— 运行库诊断 ——
mini version=3.12.15 ...
mini prefix=/data/storage/el2/base/files/python
mini path=/data/storage/el2/base/files/python/lib/python3.12/python312.zip
mini path=/data/app/el1/bundle/.../libs/arm64
mini import _json=FAIL ModuleNotFoundError("No module named '_json'")
```

- `path(runtime-added)=...` → 这一条不是环境配置，而是**用户代码在运行期改出来的**（诊断用启动快照,
  不会再把上一轮调用的脏 `sys.path` 当成环境信息）；
- `import _json=FAIL ... cannot open shared object file` → 扩展模块没随包/没加载（见 §5 的 libs 目录）；
- `import zlib=FAIL ... libz.so` → 少了 `libz.so`；
- 若看到 `rc=0` 且 meta/stdout/diag **全是空的** → 启动器没拿到路径（历史 bug：CPython 在
  `Py_Initialize` 时快照 `os.environ`，native 之后 `setenv` 传路径 Python 侧读不到；现已改成把
  路径直接渲染进启动器源码）；
- 连 `mini` 都没有 → 解释器初始化后就不可用，优先查 `PYTHONHOME` 里的 zip 是否存在。

## 8. 验证

| 测试 | 覆盖 | 结果 |
| --- | --- | --- |
| [`launcher-test.py`](../../tooling/python/launcher-test.py) | **43 项**启动器回归(桌面 CPython 直接跑模板): 输出捕获(含 fd 级 `os.write`/`buffer`/`fileno`)、跨调用状态隔离、超时(while/for)、只读守卫、spawn 守卫、用户命名空间释放、MPLCONFIGDIR、内存提示、诊断 | Windows 42/42、Linux 43/43(无 numpy 时跳过 2 项) |
| `run_python` 长任务不冻屏(真机) | `run_python` 执行 `import time; time.sleep(8); print("ok")`，同时拖动界面/开关侧栏 | 8 秒内界面仍可交互，结果正常返回；hilog 无 `THREAD_BLOCK_6S` / `APP_FREEZE` |
| [`verify-python-stack.py`](../../tooling/python/verify-python-stack.py) | **24 项**技术栈自检: 标准库(sqlite3/ssl/压缩/hash)、ctypes、numpy、pandas、scipy、Pillow、matplotlib、**中文渲染**、qrcode、lxml、regex、bs4、PyCryptodome、docx/pptx/xlsxwriter、sympy、psutil、requests+certifi、openpyxl/yaml/jinja2、multiprocessing/guncat_mp、reportlab、watchdog | 24/24 通过 |
| [`run-verify-stack.sh`](../../tooling/python/run-verify-stack.sh) | **按真机布局**组装环境(qemu): extras 解压到临时目录、libs 只给 `.so`、`PYTHONPATH=stdlib:site-packages:extras:libs` | 同上 |
| [`build-python-stack.sh`](../../tooling/python/build-python-stack.sh) | 12 个阶段全量重建(幂等) | 可一键重建 |
| `npy-test.sh`（`tooling/linux-vm/`，已删除） | guest 脚本: 安装、数值、stdin、argv、管道进 jq、退出码、相对路径、子目录、异常、往返开销 | 12 项全过 |
| `smoke-test.sh`（`tooling/linux-vm/`，已删除） | VM 引导、9p 一致性、cwd、超时、Python/pip/jq、npy 存在 | 18 项全过 |
| `test/guncat-harness` | 工具目录、交互模式、超时/熔断、卡片路由、缺库提示等源码级守卫 | **760 项全过** |

**打包门槛**: `tools/build-check.ps1` 在调 hvigor 之前先跑快速门槛（服务层 `tsc` + 文档链接 / soname / 许可），
加 `-Full` 或 `-WithPythonStack` 时再跑这 24 项自检，失败即中止(exit 3)，避免带着坏掉的运行库出包。
本机无 WSL/rootfs 时自动跳过；该自检约 10 分钟，保留但**非必要不跑**——只有用户明确要求，
或原生 Python 运行库被彻底重建/改坏、普通构建无法确认时，才显式加 `-Full` 排查。

真机性能数字仍待补（原位对比表见 §6.2 的微基准）；`run_python` 的绝对值应接近原生
（手机上 `sum(range(200000))` 预期 < 30 ms，对比 VM 的 1.65 s）。

# -*- coding: utf-8 -*-
"""运行 Office Studio 引擎回归测试（需要随包同款 Python 依赖）。

用法：
    python3 tests/office-studio/run_all.py           # 全量回归（本地/夜间）
    python3 tests/office-studio/run_all.py --fast    # CI 快速门禁（分组并发）

CI 每次 PR 只跑 --fast：三引擎端到端、PPT 动效/形状、Excel 公式/图表、动效素材核心，以及
Word TestDocAPI；耗时的 Word 封面/主题/表格/图表/14 页示范报告、xlsx 示范工作簿、动效全套样例
放到全量（夜间/手动 workflow 或发版前本地），避免每个 PR 白等数分钟。
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

# 快速门禁：按组并发，组内串行（共享产物的 test_motion / test_ppt_motion 放同组）。
# 每组是 [(测试文件名, unittest 额外参数), ...]。
FAST_GROUPS = [
    [('test_aigc_switch.py', []), ('test_ppt.py', []), ('test_docx.py', ['TestDocAPI'])],
    [('test_motion.py', ['TestCatalog', 'TestAnimatedFactories', 'TestStaticFactories', 'TestPathAndDispatch']),
     ('test_ppt_motion.py', [])],
    [('test_integration.py', []),
     ('test_xlsx.py', ['TestFormulaEngine', 'TestDisplayFormatsAndColors', 'TestQAAudit',
                       'TestChartsAndConditionalPreview', 'TestCoverPrintAndHelpers', 'TestWorkbookCore'])],
]


def _label(name: str, args: list[str]) -> str:
    return name + ((' ' + ' '.join(args)) if args else '')


def _run_target(t: Path, args: list[str], env: dict[str, str]):
    cmd = [sys.executable, str(t)] + list(args)
    r = subprocess.run(cmd, cwd=str(ROOT), env=env, text=True, capture_output=True)
    return t.name, list(args), r.returncode, r.stdout, r.stderr


def main() -> int:
    fast = '--fast' in sys.argv[1:]
    available = sorted(HERE.glob('test_*.py'))
    if not available:
        print('no test_*.py found in', HERE)
        return 1
    env = os.environ.copy()
    pkgs = str(ROOT / 'tooling' / 'python' / 'local-pkgs')
    env['PYTHONPATH'] = pkgs + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    failed: list[str] = []
    if fast:
        print('MODE: fast (CI gate, grouped parallel); heavy Word visual/demo tests run in full mode', flush=True)
        groups = [[(HERE / name, args) for name, args in grp if (HERE / name).is_file()] for grp in FAST_GROUPS]
        groups = [g for g in groups if g]
        workers = len(groups)
        results: dict[str, tuple[int, str, str]] = {}
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [pool.submit(_run_group, grp, env) for grp in groups]
            for fut in futs:
                for name, args, rc, out, err in fut.result():
                    key = _label(name, args)
                    results[key] = (rc, out, err)
        for grp in groups:
            for t, args in grp:
                key = _label(t.name, args)
                rc, out, err = results[key]
                print('\n=== ' + key + ' ===', flush=True)
                if out:
                    print(out.rstrip())
                if err:
                    print(err.rstrip())
                if rc != 0:
                    failed.append(key)
                print('--- ' + ('PASS' if rc == 0 else 'FAIL') + ' ' + key + ' (exit %d)' % rc, flush=True)
        labels = [_label(t.name, args) for grp in groups for t, args in grp]
    else:
        print('MODE: full', flush=True)
        labels = []
        for t in available:
            key = _label(t.name, [])
            labels.append(key)
            print('\n=== ' + key + ' ===', flush=True)
            r = subprocess.run([sys.executable, str(t)], cwd=str(ROOT), env=env)
            if r.returncode != 0:
                failed.append(key)
    print('\n=== summary ===')
    for label in labels:
        print(('FAIL ' if label in failed else 'PASS ') + label)
    return 1 if failed else 0


def _run_group(group, env):
    return [_run_target(t, args, env) for t, args in group]


if __name__ == '__main__':
    raise SystemExit(main())

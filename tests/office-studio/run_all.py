# -*- coding: utf-8 -*-
"""运行 Office Studio 的全部端侧引擎回归测试（需要随包同款 Python 依赖）。

用法：python3 tests/office-studio/run_all.py
CI 中在 `python -m pip install ... XlsxWriter numpy` 之后运行；测试脚本自身也会把
`tooling/python/local-pkgs` 加入 sys.path，因此无需先安装 guncat_office。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main() -> int:
    tests = sorted(HERE.glob('test_*.py'))
    if not tests:
        print('no test_*.py found in', HERE)
        return 1
    env = os.environ.copy()
    pkgs = str(ROOT / 'tooling' / 'python' / 'local-pkgs')
    env['PYTHONPATH'] = pkgs + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    failed = []
    for t in tests:
        print('\n=== ' + t.name + ' ===', flush=True)
        r = subprocess.run([sys.executable, str(t)], cwd=str(ROOT), env=env)
        if r.returncode != 0:
            failed.append(t.name)
    print('\n=== summary ===')
    for t in tests:
        print(('FAIL ' if t.name in failed else 'PASS ') + t.name)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""运行 Office Studio 引擎回归测试（需要随包同款 Python 依赖）。

用法：
    python3 tests/office-studio/run_all.py           # 全量回归（本地/夜间）
    python3 tests/office-studio/run_all.py --fast    # CI 快速门禁

CI 每次 PR 只跑 --fast：三引擎端到端、PPT 动效/形状、Excel 公式/图表、动效素材，以及
Word 的 TestDocAPI/TestSimpleBuild；耗时的 Word 封面/主题/表格/图表/14 页示范报告视觉回归
放到 --full（夜间/手动 workflow 或发版前本地），避免每个 PR 白等数分钟。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

# 测试文件名 -> 额外传给 unittest 的用例/类名；[] 表示整文件
FAST_TARGETS = [
    ('test_docx.py', ['TestDocAPI', 'TestSimpleBuild']),
    ('test_integration.py', []),
    ('test_motion.py', []),
    ('test_ppt.py', []),
    ('test_ppt_motion.py', []),
    ('test_xlsx.py', []),
]


def main() -> int:
    fast = '--fast' in sys.argv[1:]
    available = sorted(HERE.glob('test_*.py'))
    if not available:
        print('no test_*.py found in', HERE)
        return 1
    if fast:
        targets = [(HERE / name, args) for name, args in FAST_TARGETS if (HERE / name).is_file()]
        print('MODE: fast (CI gate); heavy Word cover/theme/table/chart/demo tests run in full mode')
    else:
        targets = [(p, []) for p in available]
        print('MODE: full')
    env = os.environ.copy()
    pkgs = str(ROOT / 'tooling' / 'python' / 'local-pkgs')
    env['PYTHONPATH'] = pkgs + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    failed = []
    for t, args in targets:
        label = t.name + ((' ' + ' '.join(args)) if args else '')
        print('\n=== ' + label + ' ===', flush=True)
        r = subprocess.run([sys.executable, str(t)] + list(args), cwd=str(ROOT), env=env)
        if r.returncode != 0:
            failed.append(label)
    print('\n=== summary ===')
    for t, args in targets:
        label = t.name + ((' ' + ' '.join(args)) if args else '')
        print(('FAIL ' if label in failed else 'PASS ') + label)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())

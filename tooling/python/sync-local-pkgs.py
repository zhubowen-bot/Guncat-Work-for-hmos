# -*- coding: utf-8 -*-
"""把 tooling/python/local-pkgs/ 下的本地模块同步进随包 site-packages.zip。

用法：python3 tooling/python/sync-local-pkgs.py [--check]
  --check  只检查 zip 是否与源文件一致，不写入。
"""
import hashlib
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'tooling' / 'python' / 'local-pkgs'
ZIP = ROOT / 'entry' / 'src' / 'main' / 'resources' / 'rawfile' / 'python' / 'site-packages.zip'


def wanted_files():
    files = {}
    for p in sorted(SRC.glob('*.py')):
        if p.name == 'sitecustomize.py':
            continue
        files[p.name] = p.read_bytes()
    for p in sorted(SRC.rglob('*')):
        if not p.is_file() or p.suffix not in ('.py', '.json', '.md', '.txt'):
            continue
        rel = p.relative_to(SRC).as_posix()
        top = rel.split('/')[0]
        if top in ('__pycache__',):
            continue
        if top.endswith('.py'):
            continue
        if top == 'guncat_office':
            files[rel] = p.read_bytes()
    return files


def main():
    check = '--check' in sys.argv
    files = wanted_files()
    with zipfile.ZipFile(ZIP, 'r') as z:
        infos = z.infolist()
        existing = {i.filename: z.read(i.filename) for i in infos if not i.is_dir()}
    # 先移除旧的本地模块（根 .py 与 guncat_office/ 目录）
    local_tops = {p.name for p in SRC.glob('*.py') if p.name != 'sitecustomize.py'}
    local_tops.add('guncat_office')
    kept_names = []
    for i in infos:
        if i.is_dir():
            continue
        top = i.filename.split('/')[0]
        if top in local_tops:
            continue
        kept_names.append(i.filename)
    changed = []
    for name, data in files.items():
        if existing.get(name) != data:
            changed.append(name)
    removed = [n for n in existing if n not in kept_names and n not in files]
    if check:
        if changed or removed:
            print('OUT OF SYNC:', ', '.join(sorted(changed + removed)[:20]))
            sys.exit(1)
        print('site-packages.zip local packages in sync (%d files)' % len(files))
        return
    tmp = ZIP.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_STORED) as zout:
        for name in kept_names:
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zout.writestr(zi, existing[name])
        for name in sorted(files):
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zout.writestr(zi, files[name])
    os.replace(tmp, ZIP)
    print('synced %d local files into site-packages.zip (changed %d, removed %d)' % (len(files), len(changed), len(removed)))
    for n in sorted(changed):
        print('  +', n)


if __name__ == '__main__':
    main()

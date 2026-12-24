#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_arxiv_tex.py — 获取 arXiv TeX 源码（可选 PDF 回退），用于精读公式/证明细节。

两条路径：
  1) 在线：给 arXiv URL 或 ID，脚本自行下载 e-print 源码 + PDF 到工作区缓存。
     仅在需要精读公式/证明且本机可访问 arxiv.org 时使用；失败可降级到 PDF（parse_pdf.py）。
  2) 离线：先用 download_file / 浏览器把 e-print 压缩包（https://arxiv.org/e-print/<id>）
     或任意本地 .tar.gz / .tex.gz 存到工作区，再用 --from-tar 解包定位入口；
     已有 PDF 可用 --pdf 一并放进缓存供 parse_pdf.py 做页码映射。

缓存默认在工作区内：.paper-reader-cache/arxiv/<id>/
  src.tar.gz   unpacked/（TeX 源树）   source.pdf（用于页码 provenance）   manifest.json

用法：
  python3 fetch_arxiv_tex.py 2401.12345
  python3 fetch_arxiv_tex.py https://arxiv.org/abs/2401.12345 --no-pdf
  python3 fetch_arxiv_tex.py --from-tar paper-source.tar.gz --arxiv-id 2401.12345 --pdf paper.pdf
  python3 fetch_arxiv_tex.py --help

退出码：0 成功；1 下载/解包/定位失败（stderr 输出 JSON 错误）。
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import sys
import tarfile
import time
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

__version__ = "2.0.0"
DEFAULT_CACHE_ROOT = Path(".paper-reader-cache") / "arxiv"
USER_AGENT = f"paper-reader/{__version__} (arxiv-fetch)"
RATE_LIMIT_SEC = 1.5
MAX_DOWNLOAD_MB = 60

RE_NEW_ID = re.compile(r"^(\d{4}\.\d{4,5})(v\d+)?$")
RE_OLD_ID = re.compile(r"^([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?$")
RE_ABS_URL = re.compile(r"arxiv\.org/(?:abs|pdf|src|e-print)/([^\s?#]+?)(?:\.pdf)?(?:[?#].*)?$", re.IGNORECASE)


def normalize_id(raw: str, keep_version: bool = False) -> str:
    """把 arXiv URL / ID 规范化为 ID；失败抛 ValueError。"""
    s = (raw or "").strip()
    if s.lower().startswith("arxiv:"):
        s = s[len("arxiv:"):].strip()
    if s.startswith("http"):
        m = RE_ABS_URL.search(s)
        if not m:
            raise ValueError(f"无法从 URL 提取 arXiv ID: {raw}")
        s = m.group(1)
    m_new = RE_NEW_ID.match(s)
    if m_new:
        return m_new.group(1) + (m_new.group(2) if keep_version and m_new.group(2) else "")
    m_old = RE_OLD_ID.match(s)
    if m_old:
        return m_old.group(1) + (m_old.group(2) if keep_version and m_old.group(2) else "")
    raise ValueError(f"无效的 arXiv ID 或 URL: {raw}")


def cache_dir_for(arxiv_id: str, cache_root: Optional[Path] = None) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", arxiv_id) or "local"
    return (cache_root or DEFAULT_CACHE_ROOT) / safe


def _download(url: str, dest: Path, *, timeout: int = 60) -> int:
    """下载 URL 到 dest；限制大小，异常抛 IOError。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310 - 仅 arxiv.org 固定地址
            data = resp.read(MAX_DOWNLOAD_MB * 1024 * 1024 + 1)
    except HTTPError as e:
        raise IOError(f"HTTP {e.code} 下载失败: {url}") from e
    except URLError as e:
        raise IOError(f"网络不可达（DNS/连接失败）: {e}") from e
    except OSError as e:
        raise IOError(f"下载失败: {e}") from e
    if len(data) > MAX_DOWNLOAD_MB * 1024 * 1024:
        raise IOError(f"下载内容超过 {MAX_DOWNLOAD_MB}MB 上限: {url}")
    if not data:
        raise IOError(f"下载内容为空: {url}")
    dest.write_bytes(data)
    return len(data)


def safe_extract_source(archive: Path, dest: Path) -> None:
    """安全解包 arXiv 源码：拒绝 .. / 绝对路径 / 符号链接与硬链接；兼容单文件 .tex.gz。"""
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    if dest_resolved.exists() and any(dest.iterdir()):
        return
    try:
        with tarfile.open(archive, "r:*") as tf:
            for member in tf.getmembers():
                name = member.name.replace("\\", "/")
                if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                    raise IOError(f"拒绝不安全的 tar 成员（绝对路径）: {member.name}")
                target = (dest / name).resolve()
                try:
                    target.relative_to(dest_resolved)
                except ValueError as e:
                    raise IOError(f"拒绝不安全的 tar 成员（路径穿越）: {member.name}") from e
                if member.isdev() or member.issym() or member.islnk():
                    continue
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    continue
                if member.size > MAX_DOWNLOAD_MB * 1024 * 1024:
                    raise IOError(f"tar 成员过大: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        return
    except tarfile.ReadError:
        pass
    # 不是 tar：尝试按 gzip 单 tex 解压
    try:
        with gzip.open(archive, "rb") as gz:
            data = gz.read(MAX_DOWNLOAD_MB * 1024 * 1024 + 1)
        if len(data) > MAX_DOWNLOAD_MB * 1024 * 1024:
            raise IOError("gzip 内容过大")
        text = data.decode("utf-8", errors="ignore")
        if "\\documentclass" not in text:
            raise IOError("gzip 内容不是 LaTeX 源码（缺少 \\documentclass）")
        (dest / "main.tex").write_bytes(data)
    except (OSError, EOFError) as e:
        raise IOError(f"源码压缩包既不是可读 tar，也不是 gzip LaTeX：{type(e).__name__}: {e}") from e


TEX_ENTRY_CANDIDATES = ["main.tex", "paper.tex", "article.tex", "ms.tex", "manuscript.tex"]


def _contains_documentclass(p: Path) -> bool:
    try:
        head = p.read_text(encoding="utf-8", errors="ignore")[:8000]
    except Exception:  # noqa: BLE001
        return False
    return "\\documentclass" in head


def find_tex_entry(unpacked: Path, arxiv_id: str) -> Optional[Path]:
    """定位含 \\documentclass 的主 tex；优先常见命名，其次 {id}.tex，再按 preamble 最短选。"""
    for name in TEX_ENTRY_CANDIDATES:
        p = unpacked / name
        if p.is_file() and _contains_documentclass(p):
            return p
    id_variants = [arxiv_id.replace("/", "_"), arxiv_id.split("/")[-1]]
    for vid in id_variants:
        p = unpacked / f"{vid}.tex"
        if p.is_file() and _contains_documentclass(p):
            return p
    candidates = [p for p in unpacked.rglob("*.tex") if _contains_documentclass(p)]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        def preamble_len(p: Path) -> int:
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:  # noqa: BLE001
                return 10**9
            idx = txt.find("\\begin{document}")
            return idx if idx > 0 else len(txt)

        candidates.sort(key=preamble_len)
        return candidates[0]
    return None


def count_tex_lines(entry: Path, max_depth: int = 5) -> int:
    """统计 main + \\input/\\include 递归后的总行数（不内联展开）。"""
    seen: set[Path] = set()
    total = 0

    def _walk(p: Path, depth: int) -> None:
        nonlocal total
        if depth > max_depth or p in seen or not p.is_file():
            return
        seen.add(p)
        try:
            lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:  # noqa: BLE001
            return
        total += len(lines)
        inputs = re.findall(r"\\(?:input|include|subfile)\{([^}]+)\}", "\n".join(lines))
        for raw in inputs:
            child = raw.strip()
            if not child.endswith(".tex"):
                child += ".tex"
            child_path = (p.parent / child).resolve()
            # 不允许跳出源树
            try:
                child_path.relative_to(entry.parent.resolve())
            except ValueError:
                continue
            _walk(child_path, depth + 1)

    _walk(entry, 0)
    return total


def build_manifest(
    arxiv_id: str,
    cache: Path,
    entry: Optional[Path],
    pdf: Optional[Path],
    stats: dict,
    source: str = "network",
) -> Path:
    manifest = {
        "arxiv_id": arxiv_id,
        "version": __version__,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": source,
        "cache_dir": str(cache),
        "tex_entry": entry.relative_to(cache).as_posix() if entry else None,
        "pdf_path": pdf.relative_to(cache).as_posix() if pdf else None,
        "stats": stats,
        "abs_url": f"https://arxiv.org/abs/{arxiv_id}",
        "note": "TeX 用于精确读取公式/证明；页码 provenance 必须用同一篇论文的 PDF 经 parse_pdf.py 建立。",
    }
    out = cache / "manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def fetch_arxiv(raw_input: str, *, keep_pdf: bool = True, force: bool = False, cache_root: Optional[Path] = None) -> dict:
    """在线下载 + 解包 + 定位入口 + 生成 manifest。"""
    arxiv_id = normalize_id(raw_input)
    cache = cache_dir_for(arxiv_id, cache_root)
    cache.mkdir(parents=True, exist_ok=True)
    src_url = f"https://arxiv.org/src/{arxiv_id}"
    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    src_path = cache / "src.tar.gz"
    pdf_path = cache / "source.pdf"
    unpacked = cache / "unpacked"
    stats = {"tex_bytes": 0, "pdf_bytes": 0, "total_tex_lines": 0, "from_cache": False}

    if src_path.exists() and not force and src_path.stat().st_size > 0:
        stats["from_cache"] = True
        stats["tex_bytes"] = src_path.stat().st_size
    else:
        stats["tex_bytes"] = _download(src_url, src_path)
        time.sleep(RATE_LIMIT_SEC)

    if force and unpacked.exists():
        shutil.rmtree(unpacked)
    safe_extract_source(src_path, unpacked)
    entry = find_tex_entry(unpacked, arxiv_id)
    if entry is None:
        raise IOError(f"ARXIV_TEX_ENTRY_NOT_FOUND: 无法定位 {arxiv_id} 的 main.tex，请直接走 PDF 路径")
    stats["total_tex_lines"] = count_tex_lines(entry)

    pdf_final: Optional[Path] = None
    if keep_pdf:
        if pdf_path.exists() and not force and pdf_path.stat().st_size > 0:
            pdf_final = pdf_path
            stats["pdf_bytes"] = pdf_path.stat().st_size
        else:
            try:
                stats["pdf_bytes"] = _download(pdf_url, pdf_path)
                pdf_final = pdf_path
            except IOError:
                pdf_final = None  # PDF 失败非致命；TeX 仍可读，但页码 provenance 需用户另行提供 PDF

    manifest = build_manifest(arxiv_id, cache, entry, pdf_final, stats, source="network")
    return {
        "arxiv_id": arxiv_id,
        "entry_tex": str(entry),
        "pdf_path": str(pdf_final) if pdf_final else None,
        "cache_dir": str(cache),
        "manifest": str(manifest),
        "stats": stats,
    }


def fetch_from_tar(
    tar_path: Path,
    *,
    arxiv_id: str = "local",
    pdf_path: Optional[Path] = None,
    cache_root: Optional[Path] = None,
    force: bool = False,
) -> dict:
    """离线：从本地已下载的源码包解包；可选附本地 PDF。"""
    if not tar_path.exists():
        raise IOError(f"源码包不存在: {tar_path}")
    cache = cache_dir_for(arxiv_id, cache_root)
    cache.mkdir(parents=True, exist_ok=True)
    src_path = cache / "src.tar.gz"
    unpacked = cache / "unpacked"
    if (not src_path.exists() or force) and tar_path.resolve() != src_path.resolve():
        shutil.copyfile(tar_path, src_path)
    if force and unpacked.exists():
        shutil.rmtree(unpacked)
    safe_extract_source(src_path, unpacked)
    entry = find_tex_entry(unpacked, arxiv_id)
    if entry is None:
        raise IOError("ARXIV_TEX_ENTRY_NOT_FOUND: 源码包中找不到含 \\documentclass 的主 tex 文件")
    stats = {
        "tex_bytes": src_path.stat().st_size,
        "pdf_bytes": 0,
        "total_tex_lines": count_tex_lines(entry),
        "from_cache": False,
    }
    pdf_final: Optional[Path] = None
    if pdf_path is not None:
        if not pdf_path.exists():
            raise IOError(f"PDF 不存在: {pdf_path}")
        target = cache / "source.pdf"
        if pdf_path.resolve() != target.resolve():
            shutil.copyfile(pdf_path, target)
        pdf_final = target
        stats["pdf_bytes"] = target.stat().st_size
    manifest = build_manifest(arxiv_id, cache, entry, pdf_final, stats, source="local-tar")
    return {
        "arxiv_id": arxiv_id,
        "entry_tex": str(entry),
        "pdf_path": str(pdf_final) if pdf_final else None,
        "cache_dir": str(cache),
        "manifest": str(manifest),
        "stats": stats,
    }


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="fetch_arxiv_tex",
        description="Fetch arXiv TeX source (+ PDF for page mapping) into a workspace cache, or unpack a locally downloaded source archive.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 fetch_arxiv_tex.py 2401.12345\n"
            "  python3 fetch_arxiv_tex.py https://arxiv.org/abs/2401.12345 --no-pdf\n"
            "  python3 fetch_arxiv_tex.py --from-tar source.tar.gz --arxiv-id 2401.12345 --pdf paper.pdf\n"
        ),
    )
    ap.add_argument("input", nargs="?", help="arXiv URL or ID (network mode)")
    ap.add_argument("--from-tar", default=None, help="Offline mode: local arXiv source archive (.tar.gz / .tex.gz)")
    ap.add_argument("--arxiv-id", default="local", help="arXiv ID label for offline cache dir (default: local)")
    ap.add_argument("--pdf", default=None, help="Offline mode: local PDF to pair with the source archive")
    ap.add_argument("--cache-dir", default=None, help="Cache root (default: .paper-reader-cache/arxiv)")
    ap.add_argument("--no-pdf", action="store_true", help="Network mode: skip PDF download (not recommended: page provenance needs the PDF)")
    ap.add_argument("--force", action="store_true", help="Ignore existing cache, download/extract again")
    args = ap.parse_args(argv)

    cache_root = Path(args.cache_dir).expanduser() if args.cache_dir else None
    try:
        if args.from_tar:
            result = fetch_from_tar(
                Path(args.from_tar).expanduser(),
                arxiv_id=args.arxiv_id,
                pdf_path=Path(args.pdf).expanduser() if args.pdf else None,
                cache_root=cache_root,
                force=args.force,
            )
        else:
            if not args.input:
                ap.error("需要 arXiv URL/ID，或使用 --from-tar 离线模式")
            result = fetch_arxiv(args.input, keep_pdf=not args.no_pdf, force=args.force, cache_root=cache_root)
    except Exception as e:  # noqa: BLE001
        err = {"error": e.__class__.__name__, "message": str(e)}
        print(json.dumps(err, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

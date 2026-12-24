#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""parse_pdf.py — 论文 PDF / DOCX / 粘贴文本 → 页码可追溯的结构化 JSON（paper-reader v2）。

只依赖随包可用库：
  - PDF: pypdf（纯 Python，离线）
  - DOCX: python-docx（离线；DOCX 无固定页码，page 一律为 null）
  - 粘贴文本：零依赖

核心输出（供 verify_provenance.py / render_report.py 消费）：
  meta / pages / sections / blocks / figures_and_tables / references / references_meta

用法：
  python3 parse_pdf.py --input paper.pdf --label self-instruct --out papers/self-instruct.json --pretty
  python3 parse_pdf.py --text - --out paper.json --pretty < paper.txt
  python3 parse_pdf.py --text-file notes.txt --out paper.json --pretty
  python3 parse_pdf.py --input paper.pdf --cache --label paper        # 写 .paper-reader-cache/parse/
  python3 parse_pdf.py --input paper.pdf --read-cache --out paper.json  # 追问时复用缓存

退出码：
  0 成功
  1 文件不存在 / 参数错误 / 解析失败
  2 PDF 已加密
  3 PDF 无文本层（图像型/扫描件；本技能不做 OCR）
  4 缺少依赖库（pypdf / python-docx）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

SCRIPT_VERSION = "2.0.0"
DEFAULT_CACHE_DIR = Path(".paper-reader-cache") / "parse"

# ============================================================
# 1. 章节标题 / 页眉页脚 / 图表题注 启发式
# ============================================================

SECTION_KEYWORDS = [
    "Abstract", "Introduction", "Related Work", "Related Works", "Background",
    "Preliminaries", "Problem Formulation", "Problem Setup", "Method", "Methods",
    "Approach", "Methodology", "Materials and Methods", "Experiments",
    "Experimental Setup", "Experimental Results", "Evaluation", "Results",
    "Analysis", "Ablation Study", "Ablations", "Discussion", "Conclusion",
    "Conclusions", "Limitations", "Future Work", "References", "Bibliography",
    "Works Cited", "Appendix", "Appendices", "Technical Appendices", "Proofs",
    "Acknowledgments", "Acknowledgements", "Ethics Statement", "Reproducibility Statement",
    "参考文献",
]
SECTION_KEYWORDS_LC = {k.lower() for k in SECTION_KEYWORDS}

# 编号开头：1 / 3.2 / 3.2.1 / A. / 一、
SECTION_NUMBER_RE = re.compile(
    r"^\s*((?:\d{1,2}(?:\.\d{1,2}){0,2})|(?:[A-Z]\.)|(?:[一二三四五六七八九十]+[、．.]))\s+(.{2,90}?)\s*$"
)

FIGURE_CAPTION_RE = re.compile(r"^\s*(?:Figure|Fig\.?|图)\s*\d+\s*[:：.]?\s*(.{0,200})", re.IGNORECASE)
TABLE_CAPTION_RE = re.compile(r"^\s*(?:Table|表)\s*\d+\s*[:：.]?\s*(.{0,200})", re.IGNORECASE)

HEADER_FOOTER_RE = re.compile(
    r"^(?:\s*\d+\s*|\s*Page\s+\d+\s+(?:of|/)\s+\d+\s*|\S+@\S+\.\S+)\s*$",
    re.IGNORECASE,
)


def is_section_title(line: str) -> Optional[str]:
    """若整行像章节标题则返回标题；否则 None。编号标题要求像标题（非句子）。"""
    stripped = line.strip()
    if not stripped or len(stripped) > 100:
        return None
    lc = stripped.lower()
    if lc in SECTION_KEYWORDS_LC:
        return stripped

    m = SECTION_NUMBER_RE.match(stripped)
    if m:
        num, title = m.group(1).strip(), m.group(2).strip()
        if not title:
            return None
        # 字母编号（A. / B.）容易和参考文献条目混淆：只接受关键词或纯标题式短语
        if re.fullmatch(r"[A-Z]\.", num) and title.lower() not in SECTION_KEYWORDS_LC:
            if re.search(r"[0-9,;]", title):
                return None
        # 中文编号
        if re.match(r"^[一二三四五六七八九十]+[、．.]$", num):
            return stripped
        first = title[0]
        if first.islower():
            return None
        if len(title.split()) > 14:
            return None
        if re.search(r"[.!?;。！？；]\s+\S", title):  # 多句正文
            return None
        if title.endswith((".", "。", "!", "！", "?", "？", ";", "；", ",", "，")):
            return None
        if not re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", title):
            return None
        return stripped

    # 无编号但形如 "3 Method"（数字与关键词之间有空格，上面正则已覆盖；这里兜底）
    parts = stripped.split(None, 1)
    if len(parts) == 2 and parts[0].rstrip(".").isdigit():
        if parts[1].strip().lower() in SECTION_KEYWORDS_LC:
            return stripped
    return None


def is_header_footer(line: str, page_width_chars: int = 120) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return bool(HEADER_FOOTER_RE.match(stripped))


# ============================================================
# 2. PDF 解析（pypdf）
# ============================================================


def parse_pdf_via_pypdf(path: Path) -> dict[str, Any]:
    try:
        import logging

        import pypdf
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover - 设备随包库应包含
        raise ImportError("pypdf 未安装（本技能依赖随包 pypdf；请检查 Python 运行库）") from e
    # pypdf 对个别损坏对象会写大量 warning 日志，保持 stderr 干净
    logging.getLogger("pypdf").setLevel(logging.ERROR)

    try:
        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            try:
                result = reader.decrypt("")
                if result == 0:
                    raise PermissionError("PDF_ENCRYPTED")
            except PermissionError:
                raise
            except Exception as e:  # noqa: BLE001
                raise PermissionError("PDF_ENCRYPTED") from e
        pages_text: list[str] = []
        for page in reader.pages:
            text = ""
            try:
                text = page.extract_text() or ""
            except Exception:  # noqa: BLE001
                text = ""
            if not text.strip():
                # 备用：布局模式（对部分多栏/表格 PDF 更可读；仍取不到文本则作罢）
                try:
                    text = page.extract_text(extraction_mode="layout") or ""
                except Exception:  # noqa: BLE001
                    text = ""
            pages_text.append(text)
    except PermissionError:
        raise
    except Exception as e:  # noqa: BLE001
        msg = str(e).lower()
        if "password" in msg or "encrypt" in msg:
            raise PermissionError("PDF_ENCRYPTED") from e
        raise RuntimeError(f"PDF_PARSE_FAILED: {type(e).__name__}: {e}") from e

    result = _build_result_from_pages(pages_text, source_type="pdf_path", original_path=str(path))
    result["meta"]["parser"] = f"pypdf {getattr(pypdf, '__version__', '?')}"
    return result


# ============================================================
# 3. DOCX 解析（无固定页码 → page=None，不伪造页码）
# ============================================================


def parse_docx(path: Path) -> dict[str, Any]:
    try:
        from docx import Document  # type: ignore
    except ImportError as e:
        raise ImportError("python-docx 未安装（本技能依赖随包 python-docx）") from e

    try:
        doc = Document(str(path))
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"DOCX_PARSE_FAILED: {type(e).__name__}: {e}") from e
    if not paragraphs:
        raise RuntimeError("DOCX_EMPTY: 未提取到任何段落文本")

    # 用空行分隔段落，单页伪容器但 page_is_null=True：产出 page=null 的节/块
    result = _build_result_from_pages(
        ["\n\n".join(paragraphs)],
        source_type="docx_path",
        original_path=str(path),
        page_is_null=True,
    )
    result["meta"]["page_note"] = "DOCX 无固定页码：所有 block.page=null，引用请写 section，不要编造页码。"
    return result


# ============================================================
# 4. 粘贴文本解析（无分页信息）
# ============================================================


def parse_pasted_text(text: str) -> dict[str, Any]:
    if len(text.strip()) < 50:
        raise ValueError("粘贴文本过短（< 50 字符）。请提供至少一段完整正文（建议 ≥ 200 字），并保留章节标题行。")
    result = _build_result_from_pages(
        [text],
        source_type="pasted_text",
        original_path="",
        page_is_null=True,
    )
    result["meta"]["page_note"] = "粘贴文本无分页信息：所有 block.page=null；引用只能写 section，不能编造页码。"
    return result


# ============================================================
# 5. 通用构建：pages_text → 结构化 JSON
# ============================================================


def _extract_meta(pages_text: list[str]) -> dict[str, Any]:
    """从首页/前两页启发式抽取标题 / 作者 / 年份 / 摘要；仅作展示元数据，不作证据。"""
    head = "\n".join(t for t in pages_text[:2] if t)
    lines = [ln.strip() for ln in head.splitlines() if ln.strip() and not is_header_footer(ln)]

    title = ""
    for ln in lines[:4]:
        if 4 <= len(ln) <= 240 and not ln.lower().startswith(("abstract", "arxiv:", "doi:")):
            title = ln
            break
    if not title and lines:
        title = lines[0][:240]

    year_match = re.search(r"\b(19|20)\d{2}\b", head)
    year = int(year_match.group(0)) if year_match else None

    abstract = ""
    head_lc = head.lower()
    if "abstract" in head_lc:
        idx = head_lc.index("abstract")
        tail = head[idx + len("abstract"):].lstrip(" :：.\n\r")
        stop = len(tail)
        for kw in ("introduction", "1. introduction", "1 introduction", "1. introduction"):
            i2 = tail.lower().find(kw)
            if 0 < i2 < stop:
                stop = i2
        abstract = tail[: min(stop, 1800)].strip()

    authors: list[str] = []
    for ln in lines[1:6]:
        if "@" in ln or len(ln) > 240 or "http" in ln.lower():
            continue
        if re.search(r"[A-Z][a-z]+\s+[A-Z][a-z]+", ln):
            parts = re.split(r"[,，;；]|\sand\s|&", ln)
            cleaned = [p.strip(" *†‡0123456789.") for p in parts]
            cleaned = [a for a in cleaned if 2 < len(a) < 60]
            if cleaned:
                authors = cleaned[:12]
                break

    arxiv_match = re.search(r"arXiv:\s*(\d{4}\.\d{4,5}(?:v\d+)?)", head, re.IGNORECASE)
    return {
        "title": title,
        "authors": authors,
        "year": year,
        "venue": None,
        "abstract": abstract,
        "arxiv_id": arxiv_match.group(1) if arxiv_match else None,
    }


def _prepare_lines(page_text: str) -> list[str]:
    """按行整理一页文本：去行尾空白、合并断词连字符（如 representa-\\ntion）、保留空行作为段落边界。"""
    text = (page_text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
    merged: list[str] = []
    for raw_line in text.split("\n"):
        s = raw_line.strip()
        if not s:
            if merged and merged[-1] != "":
                merged.append("")
            continue
        if (
            merged
            and merged[-1].endswith("-")
            and re.search(r"[A-Za-z]-$", merged[-1])
            and s[0].islower()
        ):
            merged[-1] = merged[-1][:-1] + s
        else:
            merged.append(s)
    return merged


def _build_result_from_pages(
    pages_text: list[str],
    *,
    source_type: str,
    original_path: str,
    page_is_null: bool = False,
) -> dict[str, Any]:
    non_empty = [t for t in (pages_text or []) if t and t.strip()]
    if not non_empty and source_type == "pdf_path":
        raise RuntimeError("PDF_IMAGE_LAYER_ONLY")

    meta = _extract_meta(pages_text)
    meta.update(
        {
            "total_pages": None if page_is_null else len(pages_text),
            "source_type": source_type,
            "original_path": original_path,
            "paginated": not page_is_null,
            "empty_pages": [i for i, t in enumerate(pages_text, start=1) if not (t or "").strip()] if not page_is_null else [],
        }
    )

    sections: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []
    pages_summary: list[dict[str, Any]] = []

    current_section_id: Optional[str] = None
    current_section_title: Optional[str] = None
    block_counter = 0
    fig_counter = 0
    tab_counter = 0
    buf: list[str] = []
    page_num: Optional[int] = None

    def flush() -> None:
        nonlocal buf, block_counter
        if not buf:
            return
        text = "\n".join(buf).strip()
        buf = []
        if not text:
            return
        block_counter += 1
        blocks.append(
            {
                "block_id": f"b-{block_counter:04d}",
                "page": page_num,
                "section_id": current_section_id or "s-unknown",
                "section_title": current_section_title or "Unknown",
                "text": text,
            }
        )
        if current_section_id and page_num is not None:
            for sec in reversed(sections):
                if sec["id"] == current_section_id:
                    sec["last_page"] = page_num
                    break

    for page_idx, raw in enumerate(pages_text, start=1):
        page_num = None if page_is_null else page_idx
        lines = _prepare_lines(raw or "")
        start_block_count = len(blocks)

        # 题注扫描（题注仍保留在 blocks 中，避免图注里的结果数字不可检索）
        for line in lines:
            s = line.strip()
            if not s:
                continue
            fm = FIGURE_CAPTION_RE.match(s)
            if fm:
                fig_counter += 1
                figures_and_tables.append(
                    {"type": "figure", "id": f"fig-{fig_counter}", "page": page_num, "caption": s}
                )
                continue
            tm = TABLE_CAPTION_RE.match(s)
            if tm:
                tab_counter += 1
                figures_and_tables.append(
                    {"type": "table", "id": f"tab-{tab_counter}", "page": page_num, "caption": s}
                )

        for line in lines:
            s = line.strip()
            if not s:
                flush()
                continue
            if is_header_footer(s):
                continue
            title = is_section_title(s)
            if title:
                flush()
                section_id = f"s-{len(sections)}"
                sections.append(
                    {
                        "id": section_id,
                        "title": title,
                        "first_page": page_num if page_num is not None else 1,
                        "last_page": page_num if page_num is not None else 1,
                    }
                )
                current_section_id = section_id
                current_section_title = title
                continue
            buf.append(s)
        flush()
        pages_summary.append(
            {
                "page": page_num,
                "chars": len(raw or ""),
                "blocks": len(blocks) - start_block_count,
                "empty": not bool((raw or "").strip()),
            }
        )

    if not sections:
        sections.append(
            {
                "id": "s-0",
                "title": "Document",
                "first_page": 1,
                "last_page": len(pages_text) if not page_is_null else 1,
            }
        )
        for b in blocks:
            b["section_id"] = "s-0"
            b["section_title"] = "Document"

    references, references_meta = _extract_references(sections, blocks)

    return {
        "parse_version": SCRIPT_VERSION,
        "meta": meta,
        "pages": pages_summary,
        "sections": sections,
        "blocks": blocks,
        "figures_and_tables": figures_and_tables,
        "references": references,
        "references_meta": references_meta,
    }


# ============================================================
# 5.5 References / Bibliography 启发式抽取
# ============================================================

REFERENCES_SECTION_RE = re.compile(
    r"^\s*(?:\d{1,2}\s*[.\)]\s*)?(references|bibliography|works\s+cited|参考文献)\s*$",
    re.IGNORECASE,
)
REF_NUMBERED_RE = re.compile(r"^\s*(?:\[(\d+)\]|\((\d+)\)|(\d+)\s*[.\)])\s+")
REF_YEAR_RE = re.compile(r"\((\d{4}[a-z]?)\)|(?<![\d-])(\d{4})(?![\d-])")


def _is_references_section(section: dict[str, Any]) -> bool:
    title = (section.get("title") or "").strip()
    return bool(REFERENCES_SECTION_RE.match(title))


def _extract_references(
    sections: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    notes: list[str] = []
    ref_section = next((s for s in sections if _is_references_section(s)), None)
    meta: dict[str, Any] = {
        "extracted": False,
        "section_title": None,
        "section_pages": None,
        "extraction_notes": notes,
        "rule_version": "v2.0-heuristic",
    }
    if ref_section is None:
        notes.append("未发现 References / Bibliography 段；常见原因：综述/扫描件/启发式未命中标题")
        return [], meta

    sec_id = ref_section["id"]
    ref_blocks = [b for b in blocks if b.get("section_id") == sec_id]
    if not ref_blocks:
        notes.append("References 段定位到了，但 blocks 里没有内容（可能解析丢失）")
        return [], meta

    lines_with_pages: list[tuple[str, Optional[int]]] = []
    for b in ref_blocks:
        for ln in (b.get("text") or "").splitlines():
            lines_with_pages.append((ln, b.get("page")))

    references: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None

    for line, page in lines_with_pages:
        stripped = line.strip()
        if not stripped:
            continue
        m = REF_NUMBERED_RE.match(stripped)
        if m:
            if current is not None:
                references.append(_finalize_reference(current))
            idx_str = next((g for g in m.groups() if g is not None), None)
            try:
                idx = int(idx_str) if idx_str else len(references) + 1
            except (TypeError, ValueError):
                idx = len(references) + 1
            current = {"idx": idx, "raw_lines": [REF_NUMBERED_RE.sub("", stripped, count=1)], "page": page}
        else:
            if current is None:
                if not references and _looks_like_reference_line(stripped):
                    current = {"idx": 1, "raw_lines": [stripped], "page": page}
            else:
                current["raw_lines"].append(stripped)

    if current is not None:
        references.append(_finalize_reference(current))

    meta["extracted"] = bool(references)
    meta["section_title"] = ref_section.get("title")
    meta["section_pages"] = [ref_section.get("first_page"), ref_section.get("last_page")]
    if not references:
        notes.append("References 段定位到了，但启发式未能切分条目（脚注式/行内式格式）")
    else:
        notes.append(f"启发式抽取 {len(references)} 条（仅作定位线索，非可靠题录；请勿据此编造引用）")
    return references, meta


def _finalize_reference(item: dict[str, Any]) -> dict[str, Any]:
    raw = " ".join(item["raw_lines"]).strip()
    raw = re.sub(r"\s+", " ", raw)
    year_match = REF_YEAR_RE.search(raw)
    year: Optional[int] = None
    if year_match:
        token = next((g for g in year_match.groups() if g is not None), None)
        if token:
            digits = re.sub(r"[^\d]", "", token)
            if digits:
                try:
                    y = int(digits[:4])
                    if 1900 <= y <= 2100:
                        year = y
                except ValueError:
                    pass
    return {"idx": item["idx"], "raw": raw, "page": item.get("page"), "year": year}


def _looks_like_reference_line(line: str) -> bool:
    if not REF_YEAR_RE.search(line):
        return False
    if not re.search(r"\b[A-Z][a-zA-Z]+\b", line):
        return False
    return "." in line or "," in line


# ============================================================
# 6. 缓存路径（工作区相对，不写 home）
# ============================================================


def default_cache_path_for(source_label: str, cache_dir: Optional[str] = None) -> Path:
    root = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
    h = hashlib.sha1(source_label.encode("utf-8")).hexdigest()[:8]
    stem = Path(source_label).stem if source_label else "pasted"
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", stem)[:60] or "paper"
    return root / f"{safe}-{h}.json"


# ============================================================
# 7. CLI
# ============================================================


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Parse paper PDF/DOCX/pasted text into page-anchored structured JSON (paper-reader).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python3 parse_pdf.py --input paper.pdf --label paper --out papers/paper.json --pretty\n"
            "  python3 parse_pdf.py --text - --out paper.json --pretty < paper.txt\n"
            "  python3 parse_pdf.py --help\n"
        ),
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", "-i", type=str, help="Path to .pdf or .docx")
    group.add_argument("--text", "-t", type=str, help="Paste text directly; use '-' to read from stdin")
    group.add_argument("--text-file", type=str, help="Read pasted text from a UTF-8 .txt/.md file")
    parser.add_argument("--out", "-o", type=str, default="-", help="Output JSON path; '-' for stdout (default)")
    parser.add_argument("--label", type=str, default=None, help="Paper label stored in meta.label (must match result.json papers[].label)")
    parser.add_argument("--cache", action="store_true", help="Write parse JSON to .paper-reader-cache/parse/<stem>-<hash>.json")
    parser.add_argument("--read-cache", action="store_true", help="Reuse cached parse JSON when present (fast follow-up)")
    parser.add_argument("--cache-dir", type=str, default=None, help="Cache directory (default: .paper-reader-cache/parse)")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON with indent=2")
    args = parser.parse_args(argv)

    text_source: Optional[str] = args.text if args.text is not None else None
    if args.text_file:
        tp = Path(args.text_file).expanduser()
        if not tp.exists():
            _err(f"text file not found: {tp}")
            return 1
        try:
            text_source = tp.read_text(encoding="utf-8")
        except OSError as e:
            _err(f"无法读取 text file: {e}")
            return 1

    source_label = args.input or (
        f"pasted:{hashlib.sha1((text_source or '').encode('utf-8')).hexdigest()[:8]}" if text_source is not None else "pasted"
    )

    if args.read_cache and args.input:
        cache_hit_path = default_cache_path_for(args.input, args.cache_dir)
        if cache_hit_path.exists():
            try:
                cached = cache_hit_path.read_text(encoding="utf-8")
                if args.out == "-" and not args.cache:
                    sys.stdout.write(cached + ("\n" if not cached.endswith("\n") else ""))
                else:
                    out_path = cache_hit_path if args.cache else Path(args.out).expanduser()
                    if out_path != cache_hit_path:
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_text(cached, encoding="utf-8")
                _err(f"cache hit: {cache_hit_path}（跳过重新解析）")
                return 0
            except OSError as e:
                _err(f"cache 读取失败 ({e})，回退到重新解析")

    try:
        if args.input:
            path = Path(args.input).expanduser()
            if not path.exists():
                _err(f"文件不存在: {path}")
                return 1
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                try:
                    result = parse_pdf_via_pypdf(path)
                except PermissionError:
                    _err("PDF 已加密，无法解析。请先解密或导出文本后重试。")
                    return 2
                except RuntimeError as e:
                    if str(e) == "PDF_IMAGE_LAYER_ONLY":
                        _err("PDF 无文本层（扫描件或纯图像 PDF）。本技能不做 OCR：请提供文本层 PDF，或粘贴关键段落。")
                        return 3
                    _err(str(e))
                    return 1
                except ImportError as e:
                    _err(str(e))
                    return 4
            elif suffix == ".docx":
                try:
                    result = parse_docx(path)
                except ImportError as e:
                    _err(str(e))
                    return 4
                except RuntimeError as e:
                    _err(str(e))
                    return 1
            else:
                _err(f"不支持的文件后缀: {suffix}（仅支持 .pdf / .docx；纯文本请用 --text 或 --text-file）")
                return 1
        else:
            if text_source == "-":
                text_source = sys.stdin.read()
            try:
                result = parse_pasted_text(text_source or "")
            except ValueError as e:
                _err(str(e))
                return 1
    except Exception as e:  # noqa: BLE001
        _err(f"解析异常: {type(e).__name__}: {e}")
        return 1

    if args.label:
        result["meta"]["label"] = args.label

    output = json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None)

    if args.cache:
        out_path = default_cache_path_for(source_label, args.cache_dir)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        _err(f"已写入 cache: {out_path}")
    elif args.out == "-":
        sys.stdout.write(output + "\n")
    else:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        _err(f"已写入: {out_path}")
    return 0


def _err(msg: str) -> None:
    sys.stderr.write(f"[parse_pdf] {msg}\n")


if __name__ == "__main__":
    sys.exit(main())

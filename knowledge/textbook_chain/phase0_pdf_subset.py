"""Phase 0：按页码范围从 PDF 导出子 PDF（1-based 页码，与读者习惯一致）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from knowledge.textbook_chain.paths import TEXTBOOK_WORK


def parse_pages_spec(spec: str, page_count: int) -> list[int]:
    """
    解析页码表达式，返回 **0-based** 升序不重复索引。

    - 使用 **1-based** 页码：``10-200`` 表示第 10 页到第 200 页（含）。
    - 支持逗号分隔：``1,3,5-10``。
    """
    spec = spec.strip()
    if not spec:
        raise ValueError("pages 表达式为空")
    if page_count <= 0:
        raise ValueError("PDF 页数为 0")

    seen: set[int] = set()
    for raw_token in spec.split(","):
        token = raw_token.strip()
        if not token:
            continue
        if "-" in token:
            parts = token.split("-", 1)
            if len(parts) != 2:
                raise ValueError(f"无效范围: {token!r}")
            start_1 = int(parts[0].strip())
            end_1 = int(parts[1].strip())
            if start_1 > end_1:
                start_1, end_1 = end_1, start_1
            for p1 in range(start_1, end_1 + 1):
                if p1 < 1 or p1 > page_count:
                    raise ValueError(f"页码 {p1} 超出范围 [1, {page_count}]")
                seen.add(p1 - 1)
        else:
            p1 = int(token)
            if p1 < 1 or p1 > page_count:
                raise ValueError(f"页码 {p1} 超出范围 [1, {page_count}]")
            seen.add(p1 - 1)

    if not seen:
        raise ValueError("未解析到任何页码")
    return sorted(seen)


def _safe_filename_fragment(spec: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", spec.strip())
    return s[:80] if len(s) > 80 else s


def run_subset_pdf(
    pdf_path: Path,
    *,
    repo_root: Path,
    pages_spec: str,
    stem: str,
    output_path: Optional[Path] = None,
) -> Path:
    """
    将选中页导出为单份 PDF。

    默认输出：``data/processed/textbooks/work/<stem>_p<spec>.pdf``。
    """
    try:
        import fitz  # PyMuPDF
    except ImportError as e:
        raise ImportError("需要安装 PyMuPDF：pip install pymupdf") from e

    pdf_path = pdf_path.expanduser().resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    src = fitz.open(pdf_path)
    try:
        n = len(src)
        indices = parse_pages_spec(pages_spec, n)
        out_doc = fitz.open()
        try:
            for i in indices:
                out_doc.insert_pdf(src, from_page=i, to_page=i)
            if output_path is None:
                work = (repo_root / TEXTBOOK_WORK).resolve()
                work.mkdir(parents=True, exist_ok=True)
                frag = _safe_filename_fragment(pages_spec)
                output_path = work / f"{stem}_p{frag}.pdf"
            else:
                output_path = output_path.expanduser().resolve()
                output_path.parent.mkdir(parents=True, exist_ok=True)
            out_doc.save(str(output_path))
        finally:
            out_doc.close()
    finally:
        src.close()

    print(f"已导出 {len(indices)} 页 → {output_path}")
    return output_path

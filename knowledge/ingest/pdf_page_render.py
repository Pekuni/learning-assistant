"""Render each page of a PDF to a full-page PNG for slide-style indexing.

Output layout (default)::

    {mineru_out_dir}/{pdf_stem}/pages/page_000.png
    {mineru_out_dir}/{pdf_stem}/pages/page_001.png
    ...
    {mineru_out_dir}/{pdf_stem}/page_index.json

Page indices are **0-based** in filenames and in ``page_index.json`` (``page_idx``).

Requires PyMuPDF (``pip install pymupdf``).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def render_pdf_pages_to_png(
    pdf_path: Path,
    output_base: Optional[Path] = None,
    dpi: float = 150.0,
    pages_subdir: str = "pages",
    filename_pattern: str = "page_{idx:03d}.png",
    output_stem: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Rasterize each PDF page to one PNG (full page).

    Args:
        pdf_path: Path to the source PDF.
        output_base: Directory that will contain ``{stem}/pages/``. If None, uses
            parent of pdf_path / "_mineru_out" / stem (i.e. alongside MinerU output).
        dpi: Render resolution (72 = PDF point space baseline).
        pages_subdir: Subfolder name under ``{stem}/`` for PNG files.
        filename_pattern: Format string with ``idx`` for zero-based page index.
        output_stem: 若指定，用作 ``output_base/<stem>/`` 目录名；否则用 PDF 文件名（不含后缀）。

    Returns:
        Summary dict with keys: pdf_path, stem, output_dir, page_count, page_index_path, pages.
    """
    try:
        import fitz  # PyMuPDF
    except ImportError as e:
        raise ImportError(
            "需要安装 PyMuPDF：pip install pymupdf"
        ) from e

    pdf_path = Path(pdf_path).resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF 不存在: {pdf_path}")
    stem = (output_stem or "").strip() or pdf_path.stem

    if output_base is None:
        output_base = pdf_path.parent / "_mineru_out" / stem
    else:
        output_base = Path(output_base) / stem

    pages_dir = output_base / pages_subdir
    pages_dir.mkdir(parents=True, exist_ok=True)

    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)

    doc = fitz.open(pdf_path)
    page_count = len(doc)
    entries: List[Dict[str, Any]] = []

    try:
        for i in range(page_count):
            page = doc[i]
            pix = page.get_pixmap(matrix=mat, alpha=False)
            fname = filename_pattern.format(idx=i)
            out_file = pages_dir / fname
            pix.save(str(out_file))
            rel = f"{pages_subdir}/{fname}".replace("\\", "/")
            entries.append({
                "page_idx": i,
                "filename": fname,
                "relative_path": rel,
            })
            logger.debug("Wrote %s", out_file)
    finally:
        doc.close()

    index_payload = {
        "source_pdf": pdf_path.name,
        "source_pdf_absolute": str(pdf_path),
        "dpi": dpi,
        "page_count": page_count,
        "pages": entries,
    }
    index_path = output_base / "page_index.json"
    index_path.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Rendered %d pages to %s", page_count, pages_dir)

    return {
        "pdf_path": str(pdf_path),
        "stem": stem,
        "output_dir": str(output_base),
        "pages_dir": str(pages_dir),
        "page_count": page_count,
        "page_index_path": str(index_path),
        "pages": entries,
    }

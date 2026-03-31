"""Phase 0：将讲义 PDF 渲染为页图。

实现委托给 `knowledge.ingest.pdf_page_render`（`render_pdf_pages_to_png`），供多处复用。
默认输出：`{repo_root}/data/processed/ppt/<PDF 文件名不含后缀>/pages/page_XXX.png`（页码 **0 基**，与 `page_index.json` 一致）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from knowledge.ingest.enriched_locations import DATA_PROCESSED_PPT
from knowledge.ingest.pdf_page_render import render_pdf_pages_to_png


def run_render_pdf_to_pages(
    pdf_path: Path,
    *,
    repo_root: Path,
    output_base: Path | None = None,
    dpi: float = 150.0,
    filename_pattern: str = "page_{idx:03d}.png",
    output_stem: str | None = None,
) -> dict[str, Any]:
    """
    将 PDF 每页渲染为 PNG。

    Args:
        pdf_path: 源 PDF（绝对路径或已解析路径）。
        repo_root: 项目根目录。
        output_base: 存放「按 stem 分子目录」的根目录；默认 ``data/processed/ppt``，
            最终页图目录为 ``output_base/<stem>/pages/``。
        dpi: 渲染分辨率。
        filename_pattern: 含 ``{idx}`` 的格式串，``idx`` 为从 0 起的页序号（与现有 scaffold 一致宜用 ``page_{idx:03d}.png``）。
        output_stem: 写入 ``output_base/<stem>/`` 的目录名；省略则用 PDF 文件名 stem。

    Returns:
        ``render_pdf_pages_to_png`` 返回的摘要 dict（含 ``pages_dir``、``page_count`` 等）。
    """
    pdf_path = Path(pdf_path).expanduser().resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    base = output_base if output_base is not None else (repo_root / DATA_PROCESSED_PPT)
    base = Path(base).expanduser().resolve()

    return render_pdf_pages_to_png(
        pdf_path,
        output_base=base,
        dpi=dpi,
        filename_pattern=filename_pattern,
        output_stem=output_stem,
    )

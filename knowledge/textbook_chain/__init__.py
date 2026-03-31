"""教科书 PDF → MinerU md → 图注 → 完整 md（complete）。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from knowledge.textbook_chain.phase0_pdf_subset import run_subset_pdf
from knowledge.textbook_chain.phase1_mineru import run_mineru_for_textbook
from knowledge.textbook_chain.phase2_image_caption import run_caption_images
from knowledge.textbook_chain.phase3_md_inline import run_inline_md
from knowledge.textbook_chain.sync_clean_result import copy_cleaned_book_json


def run_md_pipeline(
    pdf_path: Path,
    *,
    repo_root: Path,
    stem: str,
    pages_spec: Optional[str] = None,
    caption_limit: Optional[int] = None,
    caption_resume: bool = False,
    caption_force: bool = False,
    max_retries: int = 5,
    use_local_mineru: bool = False,
    mineru_page_ranges: Optional[str] = None,
    caption_context_lines: Optional[int] = None,
) -> Path:
    """
    串联：可选 subset PDF → MinerU → caption-images → inline-md。
    返回 ``complete/<stem>-Complete.md`` 路径。
    """
    doc_pdf = pdf_path.expanduser().resolve()
    if pages_spec:
        doc_pdf = run_subset_pdf(
            doc_pdf,
            repo_root=repo_root,
            pages_spec=pages_spec.strip(),
            stem=stem,
        )
    # 已用 subset 切页时不必再传云端 page_ranges
    page_ranges = None if pages_spec else (mineru_page_ranges.strip() if mineru_page_ranges else None)
    run_mineru_for_textbook(
        doc_pdf,
        repo_root=repo_root,
        output_stem=stem,
        page_ranges=page_ranges,
        use_local_cli=use_local_mineru,
    )
    ccb = cca = None
    if caption_context_lines is not None:
        ccb = cca = max(0, int(caption_context_lines))
    run_caption_images(
        repo_root=repo_root,
        stem=stem,
        limit=caption_limit,
        resume=caption_resume,
        force=caption_force,
        max_retries=max_retries,
        context_lines_before=ccb,
        context_lines_after=cca,
    )
    return run_inline_md(repo_root=repo_root, stem=stem)


__all__ = [
    "run_subset_pdf",
    "run_mineru_for_textbook",
    "run_caption_images",
    "run_inline_md",
    "run_md_pipeline",
    "copy_cleaned_book_json",
]

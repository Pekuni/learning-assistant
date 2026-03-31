"""讲义链：可选 render-pdf（phase0）→ scaffold → vision →（可选 sync-alignment）→ llm。"""

from __future__ import annotations

from pathlib import Path

from knowledge.config import Config, get_config

from knowledge.lecture_chain.phase0_render_pdf import run_render_pdf_to_pages
from knowledge.lecture_chain.phase1_scaffold import run_scaffold
from knowledge.lecture_chain.phase2_sync import run_sync_alignment
from knowledge.lecture_chain.phase2_vision import run_vision_phase
from knowledge.lecture_chain.phase3_llm import run_llm_phase
from knowledge.lecture_chain.batch_from_raw import run_batch_from_raw


def run_all(
    enriched_path: Path,
    *,
    alignment_path: Path | None = None,
    repo_root: Path | None = None,
    config: Config | None = None,
    context_pages: int = 0,
    vision_limit: int | None = None,
    vision_resume: bool = False,
    vision_force: bool = False,
    llm_limit: int | None = None,
    llm_resume: bool = False,
    max_retries: int = 5,
) -> Path:
    """在已有 scaffold 后的 enriched 上顺序执行：vision →（可选）sync → llm。"""
    cfg = config or get_config()
    root = Path(repo_root) if repo_root else cfg.project_root
    p = enriched_path.expanduser().resolve()

    run_vision_phase(
        p,
        repo_root=root,
        config=cfg,
        limit=vision_limit,
        resume=vision_resume,
        max_retries=max_retries,
        force=vision_force,
    )
    if alignment_path is not None:
        ap = alignment_path.expanduser()
        if not ap.is_absolute():
            ap = (root / ap).resolve()
        else:
            ap = ap.resolve()
        run_sync_alignment(p, ap, repo_root=root, config=cfg)
    run_llm_phase(
        p,
        repo_root=root,
        config=cfg,
        context_pages=context_pages,
        limit=llm_limit,
        resume=llm_resume,
        max_retries=max_retries,
    )
    return p


__all__ = [
    "run_render_pdf_to_pages",
    "run_scaffold",
    "run_vision_phase",
    "run_sync_alignment",
    "run_llm_phase",
    "run_all",
    "run_batch_from_raw",
]

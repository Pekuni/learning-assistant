"""
批量处理 ``data/raw/ppt`` 下的 PDF：render-pdf → scaffold → vision → llm（无字稿对齐）。

用于一键发现新增讲义并跑通 lecture_chain 主流程。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.ingest.enriched_locations import DATA_PROCESSED_PPT, DATA_RAW_PPT, default_scaffold_enriched_path
from knowledge.lecture_chain.phase0_render_pdf import run_render_pdf_to_pages
from knowledge.lecture_chain.phase1_scaffold import run_scaffold


def discover_pdfs(raw_root: Path, *, recursive: bool) -> list[Path]:
    if not raw_root.is_dir():
        return []
    if recursive:
        return sorted({p.resolve() for p in raw_root.rglob("*.pdf") if p.is_file()})
    return sorted(p.resolve() for p in raw_root.glob("*.pdf") if p.is_file())


def assign_lecture_stems(pdfs: list[Path], raw_root: Path) -> dict[Path, str]:
    """为每个 PDF 分配唯一的 ``lecture_stem``（作 ``processed/ppt/<stem>/`` 目录名）。"""
    raw_root = raw_root.resolve()
    stem_owner: dict[str, Path] = {}
    out: dict[Path, str] = {}
    # 浅层路径优先，避免子目录中同名 PDF 抢走顶层应得的短 stem（如先处理 foo.pdf 再处理 a/foo.pdf）
    for pdf in sorted(
        pdfs,
        key=lambda p: (len(p.resolve().relative_to(raw_root).parts), str(p).lower()),
    ):
        rel = pdf.relative_to(raw_root)
        candidates: list[str] = [pdf.stem]
        if rel.parent != Path("."):
            candidates.append(
                str(rel.with_suffix("")).replace("\\", "__").replace("/", "__")
            )
        chosen: str | None = None
        for cand in candidates:
            if cand not in stem_owner:
                chosen = cand
                break
        if chosen is None:
            i = 0
            while True:
                cand = f"{pdf.stem}__{i}"
                if cand not in stem_owner:
                    chosen = cand
                    break
                i += 1
        stem_owner[chosen] = pdf
        out[pdf] = chosen
    return out


def expected_enriched_path(repo_root: Path, lecture_stem: str) -> Path:
    return default_scaffold_enriched_path(repo_root, lecture_stem)


def run_batch_from_raw(
    repo_root: Path,
    *,
    raw_relative: Path | None = None,
    recursive: bool = False,
    dry_run: bool = False,
    force: bool = False,
    dpi: float = 150.0,
    context_pages: int = 0,
    continue_on_error: bool = True,
    vision_resume: bool = False,
    llm_resume: bool = False,
    vision_force: bool = False,
    max_retries: int = 5,
    config: Config | None = None,
) -> int:
    """
    Returns:
        0 全部成功或无待处理；1 有失败项。
    """
    cfg = config or get_config()
    root = Path(repo_root).resolve()
    raw_root = (root / (raw_relative or DATA_RAW_PPT)).resolve()

    pdfs = discover_pdfs(raw_root, recursive=recursive)
    if not pdfs:
        print(f"未在 {raw_root} 下找到 PDF（recursive={recursive}）。")
        return 0

    stems = assign_lecture_stems(pdfs, raw_root)
    todo: list[tuple[Path, str]] = []
    skipped: list[tuple[Path, str, str]] = []

    for pdf in pdfs:
        stem = stems[pdf]
        enriched = expected_enriched_path(root, stem)
        if enriched.is_file() and not force:
            skipped.append((pdf, stem, "已存在 enriched，跳过（可用 --force 重跑）"))
            continue
        todo.append((pdf, stem))

    print(f"扫描目录: {raw_root}（共 {len(pdfs)} 个 PDF）")
    for pdf, stem in todo:
        print(f"  [待处理] {pdf.name} → lecture_stem={stem}")
    for pdf, stem, reason in skipped:
        print(f"  [跳过] {pdf.name} → {stem}: {reason}")

    if dry_run:
        print("（dry-run，未执行 render / scaffold / vision / llm）")
        return 0

    if not todo:
        print("没有需要处理的 PDF。")
        return 0

    from knowledge.lecture_chain import run_all  # 延迟导入，避免与 __init__ 循环依赖

    ppt_base = root / DATA_PROCESSED_PPT
    ppt_base.mkdir(parents=True, exist_ok=True)

    failed = 0
    for pdf, lecture_stem in todo:
        print("\n" + "=" * 60)
        print(f"处理: {pdf}")
        print(f"lecture_stem: {lecture_stem}")
        try:
            summary: dict[str, Any] = run_render_pdf_to_pages(
                pdf,
                repo_root=root,
                output_base=ppt_base,
                dpi=dpi,
                output_stem=lecture_stem,
            )
            pages_dir = Path(summary["pages_dir"])
            print(f"  已渲染 {summary['page_count']} 页 → {pages_dir}")

            out_enriched = run_scaffold(
                repo_root=root,
                lecture_stem=lecture_stem,
                pages_dir=pages_dir,
                output_path=default_scaffold_enriched_path(root, lecture_stem),
                source_alignment=None,
            )
            print(f"  scaffold: {out_enriched}")

            run_all(
                out_enriched,
                alignment_path=None,
                repo_root=root,
                config=cfg,
                context_pages=max(0, int(context_pages)),
                vision_resume=vision_resume,
                vision_force=vision_force,
                llm_resume=llm_resume,
                max_retries=max(1, int(max_retries)),
            )
            print(f"  完成: {out_enriched}")
        except Exception as e:
            failed += 1
            print(f"  失败: {e}", file=sys.stderr)
            traceback.print_exc()
            if not continue_on_error:
                return 1

    if failed:
        print(f"\n结束：{failed}/{len(todo)} 个失败。")
        return 1
    print(f"\n全部完成（{len(todo)} 个讲义）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    """独立脚本入口（可选）。"""
    import argparse

    p = argparse.ArgumentParser(
        description="扫描 data/raw/ppt 下 PDF，对新增项执行 render-pdf → scaffold → vision → llm（跳过字稿对齐）",
    )
    p.add_argument("--repo-root", type=str, default=None, help="项目根目录，默认从 knowledge 包推断")
    p.add_argument(
        "--raw-dir",
        type=str,
        default=str(DATA_RAW_PPT),
        help=f"原始 PDF 目录（相对 repo-root），默认 {DATA_RAW_PPT.as_posix()}",
    )
    p.add_argument(
        "--recursive",
        action="store_true",
        help="递归扫描子目录中的 *.pdf（默认仅当前目录）",
    )
    p.add_argument("--dry-run", action="store_true", help="只列出待处理/跳过，不执行")
    p.add_argument("--force", action="store_true", help="即使已有 enriched 也重跑全流程")
    p.add_argument("--dpi", type=float, default=150.0)
    p.add_argument("--context-pages", type=int, default=0)
    p.add_argument("--fail-fast", action="store_true", help="遇错即停止（默认继续处理后续 PDF）")
    p.add_argument("--vision-resume", action="store_true")
    p.add_argument("--llm-resume", action="store_true")
    p.add_argument("--vision-force", action="store_true")
    p.add_argument("--max-retries", type=int, default=5)
    args = p.parse_args(argv)

    from knowledge.config import get_config

    cfg = get_config()
    root = Path(args.repo_root).resolve() if args.repo_root else cfg.project_root
    raw_rel = Path(args.raw_dir)
    return run_batch_from_raw(
        root,
        raw_relative=raw_rel,
        recursive=args.recursive,
        dry_run=args.dry_run,
        force=args.force,
        dpi=float(args.dpi),
        context_pages=int(args.context_pages),
        continue_on_error=not args.fail_fast,
        vision_resume=args.vision_resume,
        llm_resume=args.llm_resume,
        vision_force=args.vision_force,
        max_retries=max(1, int(args.max_retries)),
        config=cfg,
    )


if __name__ == "__main__":
    raise SystemExit(main())

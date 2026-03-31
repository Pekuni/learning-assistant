"""按 pages 目录生成 enriched 模板（全 pending，无视觉、无字稿）。

输出即讲义 **统一 schema** 的首版实例，默认写入 ``data/processed/ppt/<stem>/<stem>.enriched.json``；
与分页图同目录，不依赖字稿对齐。
"""

from __future__ import annotations

import re
from pathlib import Path

from knowledge.lecture_chain.io_utils import atomic_write_json, posix_rel
from knowledge.lecture_chain.schema import new_empty_item, new_payload

_PAGE_RE = re.compile(r"^page_(\d+)\.(png|jpg|jpeg|webp)$", re.IGNORECASE)


def list_page_files(pages_dir: Path) -> list[tuple[int, str]]:
    """返回 (page_idx, filename) 按 page_idx 排序。"""
    out: list[tuple[int, str]] = []
    for p in sorted(pages_dir.iterdir()):
        if not p.is_file():
            continue
        m = _PAGE_RE.match(p.name)
        if not m:
            continue
        out.append((int(m.group(1)), p.name))
    out.sort(key=lambda x: x[0])
    return out


def run_scaffold(
    *,
    repo_root: Path,
    lecture_stem: str,
    pages_dir: Path,
    output_path: Path,
    source_alignment: str | None = None,
) -> Path:
    pages_dir = pages_dir.resolve()
    if not pages_dir.is_dir():
        raise FileNotADirectoryError(pages_dir)

    pages_dir_rel = posix_rel(repo_root, pages_dir)
    items = []
    for page_idx, fn in list_page_files(pages_dir):
        rel = f"{pages_dir_rel}/{fn}"
        items.append(new_empty_item(page_idx, rel))

    if not items:
        raise FileNotFoundError(f"{pages_dir} 下未找到 page_*.png（或 jpg/webp）")

    src_align = source_alignment
    if src_align:
        src_align = src_align.replace("\\", "/")

    payload = new_payload(
        lecture_stem=lecture_stem,
        pages_dir_relative=pages_dir_rel,
        source_alignment=src_align,
        items=items,
        pipeline_stage="scaffold",
    )
    output_path = output_path.resolve()
    atomic_write_json(output_path, payload)
    print(f"已写入 {output_path.relative_to(repo_root)}，共 {len(items)} 页，transcript_status=pending")
    return output_path

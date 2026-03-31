"""从 alignment v2 同步 raw_annotation 并重算 transcript_status（pending → ok/partial/missing/skipped）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.lecture_chain.io_utils import atomic_write_json, merge_items_by_page, posix_rel
from knowledge.lecture_chain.schema import infer_transcript_status_from_annotation


def load_alignment(alignment_path: Path) -> dict[str, Any]:
    return json.loads(alignment_path.read_text(encoding="utf-8"))


def _alignment_pages_index(alignment: dict[str, Any]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for pm in alignment.get("pages") or []:
        try:
            idx = int(pm["page_idx"])
        except (KeyError, TypeError, ValueError):
            continue
        out[idx] = pm
    return out


def run_sync_alignment(
    enriched_path: Path,
    alignment_path: Path,
    *,
    repo_root: Path | None = None,
    config: Config | None = None,
) -> Path:
    cfg = config or get_config()
    root = Path(repo_root) if repo_root else cfg.project_root
    enriched_path = enriched_path.expanduser().resolve()
    alignment_path = alignment_path.expanduser().resolve()
    if not enriched_path.is_file():
        raise FileNotFoundError(enriched_path)
    if not alignment_path.is_file():
        raise FileNotFoundError(alignment_path)

    al = load_alignment(alignment_path)
    if int(al.get("version", 0)) != 2:
        raise ValueError(f"仅支持 alignment version 2，当前 version={al.get('version')!r}")

    data = json.loads(enriched_path.read_text(encoding="utf-8"))
    items = list(data.get("items") or [])
    by_idx: dict[int, dict[str, Any]] = {int(x["page_idx"]): dict(x) for x in items}
    pages_by_idx = _alignment_pages_index(al)

    data["source_alignment"] = posix_rel(root, alignment_path)
    if not data.get("lecture_stem"):
        data["lecture_stem"] = str(al.get("lecture_stem", ""))
    pdir = str(al.get("pages_dir_relative") or data.get("pages_dir_relative") or "").replace("\\", "/")
    if pdir:
        data["pages_dir_relative"] = pdir

    n = 0
    for page_idx, pm in sorted(pages_by_idx.items()):
        if page_idx not in by_idx:
            continue
        raw = (pm.get("annotation") or "") if isinstance(pm.get("annotation"), str) else ""
        item = by_idx[page_idx]
        item["raw_annotation"] = raw
        item["transcript_status"] = infer_transcript_status_from_annotation(pm)
        by_idx[page_idx] = item
        n += 1

    data["items"] = merge_items_by_page(list(by_idx.values()))
    data["pipeline_stage"] = "alignment_synced"
    atomic_write_json(enriched_path, data)
    print(f"已从 alignment 同步 {n} 页 → {enriched_path.relative_to(root)}")
    return enriched_path

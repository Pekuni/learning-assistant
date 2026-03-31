"""
增量写入：向 Chroma 追加叶子（与可选 RAPTOR），并合并 cleaned_chunks.json / bm25_chunks.json。
勿直接调用 run_index_structured(仅新块)，否则会覆盖 BM25 全量文件。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import List, Optional

from knowledge.config import Config, get_config
from knowledge.index.bm25_store import _bm25_chunks_path, load_bm25_chunks
from knowledge.index.pipeline import structured_chunks_to_leaf_documents
from knowledge.index.store import add_documents
from knowledge.ingest.pipeline import invalidate_chunk_cache


def _processed_dir(config: Optional[Config] = None) -> Path:
    cfg = config or get_config()
    d = cfg.data_dir / "processed"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _merge_cleaned_chunks_file(new_chunks: List[dict], config: Optional[Config] = None) -> None:
    cfg = config or get_config()
    path = _processed_dir(cfg) / "cleaned_chunks.json"
    existing: List[dict] = []
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            existing = raw if isinstance(raw, list) else []
        except Exception:
            existing = []
    if existing and path.is_file():
        bak = path.with_suffix(".json.bak")
        try:
            shutil.copy2(path, bak)
        except OSError:
            pass
    merged = existing + new_chunks
    path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")


def _merge_bm25_rows(new_chunks: List[dict], config: Optional[Config] = None) -> None:
    cfg = config or get_config()
    path = _bm25_chunks_path(cfg)
    rows = load_bm25_chunks(config=cfg)
    seen = {r.get("chunk_id") for r in rows if r.get("chunk_id")}
    for ch in new_chunks:
        meta = ch.get("metadata") or {}
        chunk_id = meta.get("chunk_id", "")
        if not chunk_id or chunk_id in seen:
            continue
        seen.add(chunk_id)
        rows.append({
            "chunk_id": chunk_id,
            "centext": ch.get("centext") or "",
            "H1": ch.get("H1") or "",
            "H2": ch.get("H2") or "",
            "H3": ch.get("H3") or "",
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def append_structured_chunks_to_index(
    new_chunks: List[dict],
    *,
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    show_progress: bool = False,
    config: Optional[Config] = None,
    with_raptor: bool = True,
) -> dict:
    """
    追加结构化块到向量库并合并磁盘侧缓存。

    Returns:
        dict with keys: n_leaves, n_raptor, n_bm25_rows (approximate total after merge)
    """
    cfg = config or get_config()
    if not new_chunks:
        return {"n_leaves": 0, "n_raptor": 0, "n_bm25_rows": 0}

    persist_path = Path(persist_dir or cfg.chroma_dir)
    leaf_docs = structured_chunks_to_leaf_documents(new_chunks)
    n_leaves = add_documents(
        documents=leaf_docs,
        persist_directory=persist_path,
        collection_name=collection_name,
        show_progress=show_progress,
        config=cfg,
    )
    n_raptor = 0
    if with_raptor:
        try:
            from knowledge.index.raptor import build_raptor_and_add_to_chroma

            n_raptor = build_raptor_and_add_to_chroma(
                new_chunks,
                persist_directory=persist_path,
                collection_name=collection_name,
                show_progress=show_progress,
                config=cfg,
            )
        except ImportError:
            pass

    _merge_cleaned_chunks_file(new_chunks, config=cfg)
    _merge_bm25_rows(new_chunks, config=cfg)
    invalidate_chunk_cache()

    bm25_total = len(load_bm25_chunks(config=cfg))
    return {
        "n_leaves": n_leaves,
        "n_raptor": n_raptor,
        "n_bm25_rows": bm25_total,
    }

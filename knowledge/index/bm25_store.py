# BM25: persist chunk_id + centext (and optional metadata) for Retrieve to rebuild BM25 index.
import json
from pathlib import Path
from typing import List, Optional

from knowledge.config import Config, get_config
from knowledge.schema.chunk_v1 import resolve_corpus


def _bm25_chunks_path(config: Optional[Config] = None) -> Path:
    cfg = config or get_config()
    out_dir = cfg.data_dir / "processed"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / "bm25_chunks.json"


def build_and_persist_bm25(
    structured_chunks: List[dict],
    config: Optional[Config] = None,
) -> None:
    """
    Persist chunk_id and centext (and H1/H2/H3) to data/processed/bm25_chunks.json.
    Retrieve loads this to build BM25 index and to resolve chunk_id -> centext.
    """
    if not structured_chunks:
        return
    cfg = config or get_config()
    path = _bm25_chunks_path(cfg)
    rows = []
    for ch in structured_chunks:
        meta = ch.get("metadata") or {}
        chunk_id = meta.get("chunk_id", "")
        centext = ch.get("centext") or ""
        description = ch.get("description") or ""
        source_file = ch.get("source_file") or meta.get("source_file") or ""
        reference_text = " ".join(
            part
            for part in [
                ch.get("H1") or "",
                ch.get("H2") or "",
                ch.get("H3") or "",
                description,
                source_file,
                centext,
            ]
            if part
        )
        rows.append({
            "chunk_id": chunk_id,
            "centext": centext,
            "description": description,
            "source_file": source_file,
            "reference_text": reference_text,
            "H1": ch.get("H1") or "",
            "H2": ch.get("H2") or "",
            "H3": ch.get("H3") or "",
            "corpus": resolve_corpus(ch),
        })
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def load_bm25_chunks(config: Optional[Config] = None) -> List[dict]:
    """Load persisted bm25_chunks.json; return list of {chunk_id, centext, H1, H2, H3}."""
    cfg = config or get_config()
    path = _bm25_chunks_path(cfg)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

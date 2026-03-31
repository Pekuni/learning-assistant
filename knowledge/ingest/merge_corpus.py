"""从 ``corpus/textbook`` + ``corpus/lecture`` 合并为根目录 ``cleaned_chunks.json``；兼容旧路径。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, List, Optional

from knowledge.config import Config, get_config
from knowledge.ingest.corpus_paths import corpus_lecture_dir, corpus_textbook_dir
from knowledge.ingest.pipeline import invalidate_chunk_cache


def _load_json_list(path: Path) -> List[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _has_any_shard_file(proc: Path) -> bool:
    tb = corpus_textbook_dir(proc)
    if tb.is_dir() and any(tb.glob("cleaned_*.json")):
        return True
    le = corpus_lecture_dir(proc)
    if le.is_dir() and any(p.suffix == ".json" and p.is_file() for p in le.iterdir()):
        return True
    legacy = proc / "textbooks" / "chunks"
    if legacy.is_dir() and any(legacy.glob("cleaned_*.json")):
        return True
    by_book = proc / "by_book"
    if by_book.is_dir() and any(by_book.glob("cleaned_*.json")):
        return True
    return False


def _collect_textbook_shards(proc: Path) -> tuple[List[dict[str, Any]], list[Path]]:
    """优先 ``corpus/textbook/cleaned_*.json``，否则 ``textbooks/chunks``、``by_book``。"""
    seen_paths: list[Path] = []
    out: List[dict[str, Any]] = []
    tb = corpus_textbook_dir(proc)
    if tb.is_dir():
        for p in sorted(tb.glob("cleaned_*.json")):
            chunk = _load_json_list(p)
            if chunk:
                out.extend(chunk)
                seen_paths.append(p)
    if out:
        return out, seen_paths

    legacy = proc / "textbooks" / "chunks"
    if legacy.is_dir():
        for p in sorted(legacy.glob("cleaned_*.json")):
            chunk = _load_json_list(p)
            if chunk:
                out.extend(chunk)
                seen_paths.append(p)
    if out:
        return out, seen_paths

    by_book = proc / "by_book"
    if by_book.is_dir():
        for p in sorted(by_book.glob("cleaned_*.json")):
            chunk = _load_json_list(p)
            if chunk:
                out.extend(chunk)
                seen_paths.append(p)
    return out, seen_paths


def _collect_lecture_shards(proc: Path) -> tuple[List[dict[str, Any]], list[Path]]:
    out: List[dict[str, Any]] = []
    seen_paths: list[Path] = []
    le = corpus_lecture_dir(proc)
    if not le.is_dir():
        return out, seen_paths
    for p in sorted(le.glob("*.json")):
        if p.name.startswith("split_"):
            continue
        chunk = _load_json_list(p)
        if chunk:
            out.extend(chunk)
            seen_paths.append(p)
    return out, seen_paths


def merge_corpus(
    *,
    processed_dir: Optional[Path] = None,
    config: Optional[Config] = None,
) -> tuple[Path, int, int, int]:
    """
    将课本分书 JSON 与讲义分 enriched JSON 合并为 ``data/processed/cleaned_chunks.json``。

    课本来源（按优先级）：``corpus/textbook/cleaned_*.json`` → ``textbooks/chunks/cleaned_*.json`` → ``by_book/cleaned_*.json``。
    讲义来源：``corpus/lecture/*.json``。

    返回 (cleaned_chunks 路径, 课本条数, 讲义条数, 总条数)。
    """
    cfg = config or get_config()
    proc = Path(processed_dir) if processed_dir else (cfg.data_dir / "processed")
    proc.mkdir(parents=True, exist_ok=True)

    tb_chunks, _tb_src = _collect_textbook_shards(proc)
    le_chunks, _le_src = _collect_lecture_shards(proc)
    n_tb = len(tb_chunks)
    n_le = len(le_chunks)
    merged = tb_chunks + le_chunks

    if not merged and not _has_any_shard_file(proc):
        raise FileNotFoundError(
            "未找到可合并的语料：请在 corpus/textbook/ 放置 cleaned_<book_id>.json，"
            "在 corpus/lecture/ 放置讲义导出，或使用旧版 textbooks/chunks、by_book。"
        )

    out = proc / "cleaned_chunks.json"
    out.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    invalidate_chunk_cache()
    try:
        from knowledge.retrieve.search import invalidate_bm25_cache

        invalidate_bm25_cache()
    except Exception:
        pass
    return out, n_tb, n_le, len(merged)

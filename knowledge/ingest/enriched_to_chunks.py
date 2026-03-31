# Enriched lecture JSON -> structured chunks (same shape as cleaned_chunks.json).
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.ingest.corpus_paths import corpus_lecture_dir
from knowledge.ingest.enriched_locations import iter_enriched_json_paths
from knowledge.schema.chunk_v1 import CORPUS_LECTURE_SLIDE


def _repo_root(config: Config | None = None) -> Path:
    return (config or get_config()).project_root


def _first_line_summary(text: str, max_len: int = 200) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    line = t.split("\n", 1)[0].strip("# ").strip()
    return (line[:max_len] + "…") if len(line) > max_len else line


def enriched_json_to_structured_chunks(
    data: dict[str, Any],
    *,
    enriched_id: str,
    config: Config | None = None,
) -> list[dict[str, Any]]:
    """
    将单份 enriched JSON（version/items）转为与课本一致的 structured chunk 列表。
    image_relative_path 写入 metadata.slide_image_path（相对仓库根，POSIX）。

    **RAG 正文**：``centext`` 与 ``description`` 仅使用 ``slide_description``（幻灯片视觉摘要），
    不包含清洗口述与教学讲解，避免 PPT 块在向量索引里被冗长复述稀释。
    无 ``slide_description`` 的页不产生 chunk。
    """
    lecture_stem = str(data.get("lecture_stem") or enriched_id).strip()
    items = data.get("items") or []
    out: list[dict[str, Any]] = []
    for it in items:
        try:
            page_idx = int(it.get("page_idx", 0))
        except (TypeError, ValueError):
            page_idx = 0
        slide_desc = (it.get("slide_description") or "").strip()
        centext = slide_desc
        if not centext:
            continue
        img = (it.get("image_relative_path") or "").strip().replace("\\", "/")
        description = _first_line_summary(slide_desc) or f"{lecture_stem} 第{page_idx + 1}页"
        chunk_id = str(uuid.uuid4())
        block_id = f"enriched_{enriched_id}_p{page_idx}"
        ts = it.get("transcript_status")
        meta: dict[str, Any] = {
            "chunk_id": chunk_id,
            "corpus": CORPUS_LECTURE_SLIDE,
            "slide_image_path": img,
            "slide_number": page_idx + 1,
            "lecture_stem": lecture_stem,
            "page_idx": page_idx,
            "enriched_id": enriched_id,
            "source_type": "lecture_enriched",
        }
        if isinstance(ts, str) and ts:
            meta["transcript_status"] = ts
        out.append({
            "H1": lecture_stem,
            "H2": f"第 {page_idx + 1} 页",
            "H3": "",
            "metadata": meta,
            "centext": centext,
            "description": description,
            "artifacts": {"pseudocode": "", "major_equation": ""},
            "source_file": f"{enriched_id}.enriched.json",
            "block_id": block_id,
            "sub_index": 0,
            "sub_total": 1,
        })
    return out


def load_enriched_file(path: Path) -> tuple[str, dict[str, Any]]:
    path = path.resolve()
    name = path.name
    if not name.endswith(".enriched.json"):
        raise ValueError(f"expected *.enriched.json, got {name}")
    enriched_id = name[: -len(".enriched.json")]
    if re.search(r'[<>:"/\\|?*\x00]', enriched_id) or ".." in enriched_id:
        raise ValueError("invalid enriched_id from filename")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("enriched file must be a JSON object")
    return enriched_id, data


def iter_enriched_chunk_batches(
    enriched_dir: Path | None = None,
    config: Config | None = None,
) -> list[tuple[str, list[dict[str, Any]]]]:
    """枚举 enriched 文件，返回 [(enriched_id, chunks), ...]。

    ``enriched_dir`` 为 None 时：合并 ``data/processed/ppt/**/*.enriched.json`` 与 ``data/transcripts/enriched``（按 id 去重，同 id 以 ``processed/ppt`` 为准，与 ``enriched_locations`` 一致）。
    指定目录时：对该目录 ``rglob('*.enriched.json')``。
    """
    cfg = config or get_config()
    root = _repo_root(cfg)
    if enriched_dir is not None:
        d = Path(enriched_dir)
        if not d.is_absolute():
            d = root / d
        d = d.resolve()
        if not d.is_dir():
            return []
        paths = sorted(d.rglob("*.enriched.json"))
    else:
        paths = iter_enriched_json_paths(root)
    batches: list[tuple[str, list[dict[str, Any]]]] = []
    for p in paths:
        try:
            eid, data = load_enriched_file(p)
            chunks = enriched_json_to_structured_chunks(data, enriched_id=eid, config=cfg)
        except Exception:
            continue
        if chunks:
            batches.append((eid, chunks))
    return batches


def all_enriched_structured_chunks(
    enriched_dir: Path | None = None,
    config: Config | None = None,
) -> list[dict[str, Any]]:
    flat: list[dict[str, Any]] = []
    for _, chs in iter_enriched_chunk_batches(enriched_dir=enriched_dir, config=config):
        flat.extend(chs)
    return flat


def merge_lecture_chunks_into_cleaned_file(
    *,
    processed_dir: Path | None = None,
    enriched_dir: Path | None = None,
    replace_existing_lecture: bool = True,
    config: Config | None = None,
) -> tuple[int, int, Path]:
    """
    读取 data/processed/cleaned_chunks.json，合并讲义块后写回。
    replace_existing_lecture=True 时先移除 metadata.corpus==lecture_slide 的旧条，再追加新 enriched 导出。
    返回 (保留课本条数, 新讲义条数, cleaned_path)。
    """
    cfg = config or get_config()
    proc = Path(processed_dir) if processed_dir else (cfg.data_dir / "processed")
    proc.mkdir(parents=True, exist_ok=True)
    cleaned_path = proc / "cleaned_chunks.json"
    existing: list[dict[str, Any]] = []
    if cleaned_path.is_file():
        try:
            raw = json.loads(cleaned_path.read_text(encoding="utf-8"))
            existing = raw if isinstance(raw, list) else []
        except Exception:
            existing = []
    if replace_existing_lecture:
        existing = [
            ch
            for ch in existing
            if (ch.get("metadata") or {}).get("corpus") != CORPUS_LECTURE_SLIDE
        ]
    lecture_chunks = all_enriched_structured_chunks(enriched_dir=enriched_dir, config=cfg)
    n_keep = len(existing)
    merged = existing + lecture_chunks
    cleaned_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    from knowledge.ingest.pipeline import invalidate_chunk_cache
    from knowledge.retrieve.search import invalidate_bm25_cache

    invalidate_chunk_cache()
    invalidate_bm25_cache()
    return n_keep, len(lecture_chunks), cleaned_path


def export_enriched_lecture_shards(
    *,
    processed_dir: Path | None = None,
    enriched_dir: Path | None = None,
    config: Config | None = None,
) -> tuple[Path, int, int]:
    """
    将各 enriched 转成的 structured chunk 列表写入 ``corpus/lecture/<enriched_id>.json``。
    返回 (lecture 目录, 写出文件数, 总 chunk 条数)。
    """
    cfg = config or get_config()
    proc = Path(processed_dir) if processed_dir else (cfg.data_dir / "processed")
    le_dir = corpus_lecture_dir(proc)
    le_dir.mkdir(parents=True, exist_ok=True)

    batches = iter_enriched_chunk_batches(enriched_dir=enriched_dir, config=cfg)
    n_files = 0
    n_chunks = 0
    for eid, chunks in batches:
        if not chunks:
            continue
        out = le_dir / f"{eid}.json"
        out.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        n_files += 1
        n_chunks += len(chunks)
    return le_dir, n_files, n_chunks

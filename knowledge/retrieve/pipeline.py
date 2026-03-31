# Retrieve pipeline: run_retrieve(query, k) -> List[Document], run_retrieve_hybrid for vector+BM25.
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain_core.documents import Document

from knowledge.config import Config, get_config
from knowledge.ingest import get_cleaned_chunks_by_id
from knowledge.retrieve.search import search, search_hybrid, search_hybrid_with_scores, search_with_scores


def _enrich_docs_with_full_chunk(docs: List[Document], config: Optional[Config] = None) -> None:
    """根据 chunk_id 从 cleaned_chunks.json 补全 metadata：description, major_equation, pseudocode（公式/伪代码）。"""
    if not docs:
        return
    chunk_map = get_cleaned_chunks_by_id(config=config)
    if not chunk_map:
        return
    for doc in docs:
        cid = doc.metadata.get("chunk_id")
        if not cid:
            continue
        full = chunk_map.get(cid)
        if not full:
            continue
        doc.metadata["description"] = full.get("description") or ""
        arts = full.get("artifacts") or {}
        doc.metadata["major_equation"] = arts.get("major_equation") or ""
        doc.metadata["pseudocode"] = arts.get("pseudocode") or ""
        if not doc.metadata.get("centext") and full.get("centext"):
            doc.metadata["centext"] = full["centext"]
        fm = full.get("metadata") or {}
        if fm.get("slide_image_path") and not doc.metadata.get("slide_image_path"):
            doc.metadata["slide_image_path"] = fm["slide_image_path"]
        if fm.get("corpus") and not doc.metadata.get("corpus"):
            doc.metadata["corpus"] = fm["corpus"]
        if fm.get("slide_number") is not None and doc.metadata.get("slide_number") is None:
            doc.metadata["slide_number"] = fm["slide_number"]


def run_retrieve(
    query: str,
    k: Optional[int] = None,
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    config: Optional[Config] = None,
    corpus: Optional[str] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> List:
    """Retrieve Top-k documents for query (vector only). Returns list of Document (metadata 含 description/公式/伪代码 when available)."""
    cfg = config or get_config()
    k = k or cfg.rag_top_k
    fm: Dict[str, Any] = dict(filter_metadata or {})
    if corpus:
        fm["corpus"] = corpus
    use_fm: Optional[Dict[str, Any]] = fm if fm else None
    docs = search(
        query,
        k=k,
        persist_directory=Path(persist_dir or cfg.chroma_dir),
        collection_name=collection_name,
        filter_metadata=use_fm,
        config=cfg,
    )
    _enrich_docs_with_full_chunk(docs, config=cfg)
    return docs


def run_retrieve_hybrid(
    query: str,
    k: Optional[int] = None,
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    config: Optional[Config] = None,
    corpus: Optional[str] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> List:
    """Retrieve Top-k using vector + BM25, RRF merge. Returns list of Document with centext + description/公式/伪代码 when available."""
    cfg = config or get_config()
    k = k or cfg.rag_top_k
    fm: Dict[str, Any] = dict(filter_metadata or {})
    if corpus:
        fm["corpus"] = corpus
    use_fm: Optional[Dict[str, Any]] = fm if fm else None
    docs = search_hybrid(
        query,
        k=k,
        persist_directory=Path(persist_dir or cfg.chroma_dir),
        collection_name=collection_name,
        config=cfg,
        filter_metadata=use_fm,
    )
    _enrich_docs_with_full_chunk(docs, config=cfg)
    return docs


def _doc_to_result_item(
    doc: Any,
    rank: int,
    score: float,
    score_label: str,
    chunk_map: Optional[Dict[str, dict]] = None,
    score_vector_rrf: Optional[float] = None,
    score_bm25_rrf: Optional[float] = None,
) -> Dict[str, Any]:
    content = doc.metadata.get("centext") or doc.page_content or ""
    description = doc.metadata.get("description") or ""
    major_equation = doc.metadata.get("major_equation") or ""
    pseudocode = doc.metadata.get("pseudocode") or ""
    full: Dict[str, Any] = {}
    if chunk_map and doc.metadata.get("chunk_id"):
        full = chunk_map.get(doc.metadata["chunk_id"]) or {}
        if not description:
            description = full.get("description") or ""
        if not major_equation:
            major_equation = (full.get("artifacts") or {}).get("major_equation") or ""
        if not pseudocode:
            pseudocode = (full.get("artifacts") or {}).get("pseudocode") or ""
        if not content and full.get("centext"):
            content = full["centext"]
    fmeta = full.get("metadata") or {}
    corpus_val = doc.metadata.get("corpus") or fmeta.get("corpus") or ""
    slide_image_path = doc.metadata.get("slide_image_path") or fmeta.get("slide_image_path") or ""
    slide_image_url = f"/{slide_image_path}" if slide_image_path else None
    slide_number = doc.metadata.get("slide_number")
    if slide_number is None and fmeta.get("slide_number") is not None:
        slide_number = fmeta.get("slide_number")
    parts = []
    if description:
        parts.append("【摘要】\n" + description)
    parts.append("【正文】\n" + content)
    if major_equation:
        parts.append("【公式】\n" + major_equation)
    if pseudocode:
        parts.append("【伪代码】\n" + pseudocode)
    content_full = "\n\n".join(parts)
    source_type = doc.metadata.get("source_type") or fmeta.get("source_type", "markdown")

    out: Dict[str, Any] = {
        "rank": rank,
        "score": score,
        "score_label": score_label,
        "chunk_id": doc.metadata.get("chunk_id", ""),
        "type": doc.metadata.get("type", "leaf"),
        "corpus": corpus_val,
        "source_type": source_type,
        "H1": doc.metadata.get("H1", ""),
        "H2": doc.metadata.get("H2", ""),
        "H3": doc.metadata.get("H3", ""),
        "source_file": doc.metadata.get("source_file", "") or full.get("source_file", ""),
        "slide_number": slide_number,
        "slide_image_url": slide_image_url,
        "description": description,
        "major_equation": major_equation,
        "pseudocode": pseudocode,
        "content_preview": content_full[:500] + ("..." if len(content_full) > 500 else ""),
        "content_full": content_full,
    }
    if score_vector_rrf is not None:
        out["score_vector_rrf"] = score_vector_rrf
    if score_bm25_rrf is not None:
        out["score_bm25_rrf"] = score_bm25_rrf
    return out


def run_retrieve_detailed(
    query: str,
    k: Optional[int] = None,
    hybrid: bool = False,
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    config: Optional[Config] = None,
    corpus: Optional[str] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    执行检索并返回详细信息，供可视化界面使用。
    返回: { retrieval_mode, top_k, time_seconds, filter_metadata, results: [ ... ] }
    """
    cfg = config or get_config()
    k = k or cfg.rag_top_k
    persist_path = Path(persist_dir or cfg.chroma_dir)
    chunk_map = get_cleaned_chunks_by_id(config=cfg)
    fm: Dict[str, Any] = dict(filter_metadata or {})
    if corpus:
        fm["corpus"] = corpus
    use_fm: Optional[Dict[str, Any]] = fm if fm else None
    t0 = time.perf_counter()
    if hybrid:
        pairs = search_hybrid_with_scores(
            query,
            k=k,
            persist_directory=persist_path,
            collection_name=collection_name,
            config=cfg,
            filter_metadata=use_fm,
        )
        score_label = "RRF 分数"
        results = [
            _doc_to_result_item(
                doc, rank + 1, tot, score_label, chunk_map,
                score_vector_rrf=vec, score_bm25_rrf=bm,
            )
            for rank, (doc, tot, vec, bm) in enumerate(pairs)
        ]
    else:
        pairs = search_with_scores(
            query,
            k=k,
            persist_directory=persist_path,
            collection_name=collection_name,
            filter_metadata=use_fm,
            config=cfg,
        )
        score_label = "相关度(1/(1+距离))"
        results = []
        for rank, (doc, distance) in enumerate(pairs):
            relevance = 1.0 / (1.0 + float(distance)) if distance is not None else 0.0
            results.append(_doc_to_result_item(doc, rank + 1, relevance, score_label, chunk_map))
    elapsed = time.perf_counter() - t0
    mode = "hybrid（向量+BM25）" if hybrid else "vector（仅向量）"
    if use_fm:
        mode += " + metadata 过滤"
    return {
        "retrieval_mode": mode,
        "top_k": k,
        "time_seconds": round(elapsed, 4),
        "query": query,
        "filter_metadata": use_fm,
        "results": results,
    }


def search_knowledge(
    query: str,
    k: int | None = None,
    hybrid: bool = True,
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    config: Optional[Config] = None,
    corpus: Optional[str] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    对外暴露的检索函数，供其他模块（如 nanobot 工具）直接调用。

    - 默认使用混合检索（向量 + BM25 + RAPTOR 重排）。
    - corpus / filter_metadata：向量侧 Chroma 过滤；hybrid 时 BM25 侧按 corpus 过滤命中。
    - 返回结构与 run_retrieve_detailed 一致，适合序列化为 JSON 给 LLM 使用。
    """
    return run_retrieve_detailed(
        query=query,
        k=k,
        hybrid=hybrid,
        persist_dir=persist_dir,
        collection_name=collection_name,
        config=config,
        corpus=corpus,
        filter_metadata=filter_metadata,
    )

# Retrieve: similarity_search, search_with_scores, optional filter, search_hybrid (vector + BM25).
import re as _re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.documents import Document

from knowledge.config import Config, get_config
from knowledge.index.store import get_vector_store

DEFAULT_COLLECTION_NAME = "knowledge"
RRF_K = 60  # RRF constant: score = 1 / (RRF_K + rank)

_REFERENCE_LABEL_ALIASES: dict[str, tuple[str, ...]] = {
    "exercise": ("\u7ec3\u4e60", "\u4e60\u9898", "exercise"),
    "example": ("\u4f8b", "\u4f8b\u9898", "example"),
    "theorem": ("\u5b9a\u7406", "theorem"),
    "lemma": ("\u5f15\u7406", "lemma"),
    "corollary": ("\u63a8\u8bba", "corollary"),
    "definition": ("\u5b9a\u4e49", "definition"),
    "algorithm": ("\u7b97\u6cd5", "algorithm"),
    "figure": ("\u56fe", "figure"),
    "table": ("\u8868", "table"),
    "proposition": ("\u547d\u9898", "proposition"),
    "formula": ("\u516c\u5f0f", "equation", "formula"),
}
_REFERENCE_LABEL_TO_CANONICAL = {
    alias.lower(): canonical
    for canonical, aliases in _REFERENCE_LABEL_ALIASES.items()
    for alias in aliases
}
_PRECISE_REF_PATTERN = _re.compile(
    r"(?P<label>"
    r"\u7ec3\u4e60|\u4e60\u9898|\u4f8b\u9898|\u4f8b|\u5b9a\u7406|\u5f15\u7406|\u63a8\u8bba|"
    r"\u516c\u5f0f|\u56fe|\u8868|\u7b97\u6cd5|\u5b9a\u4e49|\u547d\u9898|"
    r"Exercise|Example|Theorem|Lemma|Definition|Algorithm|Figure|Table|"
    r"Proposition|Corollary|Equation|Formula"
    r")\s*\(?\s*(?P<number>\d+(?:\.\d+)*)\s*\)?",
    _re.IGNORECASE,
)


def _normalize_reference_text(text: str) -> str:
    normalized = (text or "").lower()
    normalized = normalized.replace("\uff08", "(").replace("\uff09", ")")
    return _re.sub(r"\s+", "", normalized)


def _has_precise_reference(query: str) -> bool:
    """Detect if query targets a specific numbered item."""
    return bool(_PRECISE_REF_PATTERN.search(query or ""))


def _extract_precise_references(query: str) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in _PRECISE_REF_PATTERN.finditer(query or ""):
        raw_label = (match.group("label") or "").lower()
        number = match.group("number") or ""
        canonical = _REFERENCE_LABEL_TO_CANONICAL.get(raw_label)
        key = (canonical or raw_label, number)
        if canonical and number and key not in seen:
            seen.add(key)
            refs.append(key)
    return refs


def _reference_variants(query: str) -> list[str]:
    variants: list[str] = []
    seen: set[str] = set()
    for canonical, number in _extract_precise_references(query):
        labels = _REFERENCE_LABEL_ALIASES.get(canonical, (canonical,))
        for label in labels:
            candidates = [f"{label}{number}", f"{label} {number}"]
            if canonical == "formula":
                candidates.extend([f"{label}({number})", f"{label} ({number})"])
            for candidate in candidates:
                normalized = _normalize_reference_text(candidate)
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    variants.append(candidate)
    return variants


def _metadata_matches_filter(metadata: dict[str, Any], filter_metadata: Optional[Dict[str, Any]]) -> bool:
    if not filter_metadata:
        return True
    for key, expected in filter_metadata.items():
        if metadata.get(key) != expected:
            return False
    return True


def _build_exact_match_doc(chunk: dict) -> Document | None:
    meta = chunk.get("metadata") or {}
    chunk_id = meta.get("chunk_id")
    if not chunk_id:
        return None
    doc_meta = {
        "chunk_id": chunk_id,
        "type": meta.get("type") or "leaf",
        "corpus": meta.get("corpus") or chunk.get("corpus") or "textbook",
        "source_type": meta.get("source_type") or chunk.get("source_type") or "",
        "source_file": chunk.get("source_file") or meta.get("source_file") or "",
        "description": chunk.get("description") or "",
        "H1": chunk.get("H1") or "",
        "H2": chunk.get("H2") or "",
        "H3": chunk.get("H3") or "",
        "centext": chunk.get("centext") or "",
    }
    return Document(page_content=doc_meta["centext"], metadata=doc_meta)


def _exact_reference_docs(
    query: str,
    config: Config,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> list[Document]:
    variants = _reference_variants(query)
    if not variants:
        return []

    from knowledge.ingest.pipeline import get_cleaned_chunks_by_id

    chunk_map = get_cleaned_chunks_by_id(config=config)
    normalized_variants = [_normalize_reference_text(variant) for variant in variants]
    docs: list[Document] = []
    seen_chunk_ids: set[str] = set()
    for chunk in chunk_map.values():
        doc = _build_exact_match_doc(chunk)
        if doc is None:
            continue
        if not _metadata_matches_filter(doc.metadata, filter_metadata):
            continue
        fields = [
            chunk.get("centext") or "",
            chunk.get("description") or "",
            chunk.get("H1") or "",
            chunk.get("H2") or "",
            chunk.get("H3") or "",
            chunk.get("source_file") or (chunk.get("metadata") or {}).get("source_file") or "",
        ]
        normalized_haystack = _normalize_reference_text(" ".join(fields))
        if any(needle in normalized_haystack for needle in normalized_variants):
            cid = doc.metadata["chunk_id"]
            if cid not in seen_chunk_ids:
                seen_chunk_ids.add(cid)
                docs.append(doc)
    return docs


# ---------------------------------------------------------------------------
# Basic vector search
# ---------------------------------------------------------------------------


def search(
    query: str,
    k: int = 4,
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    filter_metadata: Optional[dict] = None,
    config: Optional[Config] = None,
) -> List[Document]:
    """Return Top-k documents for query. Returns [] on error."""
    try:
        store = get_vector_store(
            persist_directory=persist_directory,
            collection_name=collection_name,
            config=config or get_config(),
        )
        if filter_metadata:
            return store.similarity_search(query, k=k, filter=filter_metadata)
        return store.similarity_search(query, k=k)
    except Exception:
        return []


def search_with_scores(
    query: str,
    k: int = 4,
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    filter_metadata: Optional[dict] = None,
    config: Optional[Config] = None,
) -> List[Tuple[Document, float]]:
    """Return Top-k (Document, distance) for query. Higher distance = less similar."""
    try:
        store = get_vector_store(
            persist_directory=persist_directory,
            collection_name=collection_name,
            config=config or get_config(),
        )
        if filter_metadata:
            return store.similarity_search_with_score(query, k=k, filter=filter_metadata)
        return store.similarity_search_with_score(query, k=k)
    except Exception:
        return []


def search_summaries(
    query: str,
    k: int = 5,
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    config: Optional[Config] = None,
) -> List[Document]:
    """Retrieve only chunks with type=summary."""
    return search(
        query,
        k=k,
        persist_directory=persist_directory,
        collection_name=collection_name,
        filter_metadata={"type": "summary"},
        config=config,
    )


# ---------------------------------------------------------------------------
# BM25 with thread-safe cache
# ---------------------------------------------------------------------------


def _jieba_tokenizer(text: str) -> List[str]:
    """Chinese-aware tokenizer using jieba + keeps digits/punctuation as separate tokens."""
    import re

    try:
        import jieba

        tokens = list(jieba.cut(text))
    except ImportError:
        tokens = text.split()
    result = []
    for token in tokens:
        parts = re.findall(r"[\u4e00-\u9fff]+|[a-zA-Z]+|[\d.]+|[^\s\u4e00-\u9fffa-zA-Z\d]+", token)
        result.extend(parts if parts else [token])
    return [tok for tok in result if tok.strip()]


_bm25_lock = threading.Lock()
_bm25_cache: Optional[Tuple[Any, dict]] = None


def _bm25_retriever_and_chunk_map(config: Optional[Config] = None) -> Tuple[Optional[Any], dict]:
    """Load bm25_chunks, build BM25Retriever and chunk_id -> centext map."""
    global _bm25_cache
    if _bm25_cache is not None:
        return _bm25_cache

    with _bm25_lock:
        if _bm25_cache is not None:
            return _bm25_cache

        from knowledge.index.bm25_store import load_bm25_chunks

        rows = load_bm25_chunks(config)
        if not rows:
            _bm25_cache = (None, {})
            return _bm25_cache

        id_to_centext = {row["chunk_id"]: row.get("centext", "") for row in rows}
        try:
            from langchain_community.retrievers import BM25Retriever

            docs = [
                Document(
                    page_content=row.get("reference_text") or row.get("centext", ""),
                    metadata={
                        "chunk_id": row["chunk_id"],
                        "H1": row.get("H1", ""),
                        "H2": row.get("H2", ""),
                        "H3": row.get("H3", ""),
                        "description": row.get("description", ""),
                        "source_file": row.get("source_file", ""),
                        "corpus": row.get("corpus") or "textbook",
                    },
                )
                for row in rows
            ]
            retriever = BM25Retriever.from_documents(docs, preprocess_func=_jieba_tokenizer)
            _bm25_cache = (retriever, id_to_centext)
        except ImportError:
            _bm25_cache = (None, id_to_centext)

        return _bm25_cache


def invalidate_bm25_cache() -> None:
    """Clear the BM25 cache (call after re-indexing the knowledge base)."""
    global _bm25_cache
    with _bm25_lock:
        _bm25_cache = None


# ---------------------------------------------------------------------------
# Hybrid search core: shared RRF merge logic
# ---------------------------------------------------------------------------


def _rrf_merge(
    query: str,
    k: int,
    persist_directory: Path,
    collection_name: str,
    config: Config,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> List[Tuple[Document, float, float, float]]:
    """Core RRF merge of vector + BM25 results."""
    precise = _has_precise_reference(query)
    bm25_weight = 3.0 if precise else 1.0
    exact_weight = 8.0 if precise else 0.0

    vec_pairs = search_with_scores(
        query,
        k=k * 2,
        persist_directory=persist_directory,
        collection_name=collection_name,
        filter_metadata=filter_metadata,
        config=config,
    )
    retriever, id_to_centext = _bm25_retriever_and_chunk_map(config)
    exact_docs = _exact_reference_docs(query, config, filter_metadata=filter_metadata)[:k] if precise else []

    bm25_docs: List[Document] = []
    if retriever:
        try:
            bm25_docs = retriever.invoke(query)[: k * 4]
        except Exception:
            pass
    want_corpus = (filter_metadata or {}).get("corpus") if filter_metadata else None
    if want_corpus and bm25_docs:
        bm25_docs = [doc for doc in bm25_docs if doc.metadata.get("corpus") == want_corpus][: k * 2]
    else:
        bm25_docs = bm25_docs[: k * 2]

    score_and_doc: dict[str, list[Any]] = {}

    for rank, (doc, _) in enumerate(vec_pairs):
        cid = doc.metadata.get("chunk_id") or f"vec_{doc.metadata.get('type', 'leaf')}_{rank}"
        score = 1.0 / (RRF_K + rank)
        centext = doc.metadata.get("centext") or id_to_centext.get(doc.metadata.get("chunk_id", ""), "")
        if doc.metadata.get("type") == "raptor_node":
            centext = doc.page_content
        meta = dict(doc.metadata)
        meta["centext"] = centext or doc.page_content
        merged_doc = Document(page_content=doc.page_content, metadata=meta)
        if cid not in score_and_doc:
            score_and_doc[cid] = [score, score, 0.0, merged_doc]
        else:
            score_and_doc[cid][0] += score
            score_and_doc[cid][1] += score

    exact_match_ids: list[str] = []
    for rank, doc in enumerate(exact_docs):
        cid = doc.metadata.get("chunk_id", "")
        if not cid:
            continue
        exact_match_ids.append(cid)
        score = exact_weight / (RRF_K + rank)
        centext = doc.metadata.get("centext") or doc.page_content or id_to_centext.get(cid, "")
        meta = dict(doc.metadata)
        meta["centext"] = centext
        merged_doc = Document(page_content=doc.page_content or centext, metadata=meta)
        if cid not in score_and_doc:
            score_and_doc[cid] = [score, 0.0, score, merged_doc]
        else:
            score_and_doc[cid][0] += score
            score_and_doc[cid][2] += score

    bm25_top1_cid: Optional[str] = None
    for rank, doc in enumerate(bm25_docs):
        cid = doc.metadata.get("chunk_id", "")
        if not cid:
            continue
        if rank == 0:
            bm25_top1_cid = cid
        score = bm25_weight / (RRF_K + rank)
        centext = doc.metadata.get("centext") or id_to_centext.get(cid, "") or doc.page_content
        meta = dict(doc.metadata)
        meta["centext"] = centext
        merged_doc = Document(page_content=doc.page_content, metadata=meta)
        if cid not in score_and_doc:
            score_and_doc[cid] = [score, 0.0, score, merged_doc]
        else:
            score_and_doc[cid][0] += score
            score_and_doc[cid][2] += score

    sorted_items = sorted(score_and_doc.values(), key=lambda item: -item[0])
    results = [(item[3], item[0], item[1], item[2]) for item in sorted_items[:k]]

    protected_exact_ids: set[str] = {
        doc.metadata.get("chunk_id", "")
        for doc, _, _, _ in results
        if doc.metadata.get("chunk_id") in exact_match_ids
    }
    for cid in exact_match_ids:
        if cid in protected_exact_ids or cid not in score_and_doc or not results:
            continue
        replacement_idx = next(
            (
                idx
                for idx in range(len(results) - 1, -1, -1)
                if results[idx][0].metadata.get("chunk_id") not in protected_exact_ids
            ),
            None,
        )
        if replacement_idx is None:
            break
        entry = score_and_doc[cid]
        results[replacement_idx] = (entry[3], entry[0], entry[1], entry[2])
        protected_exact_ids.add(cid)

    if precise and bm25_top1_cid and bm25_top1_cid in score_and_doc and results:
        out_cids = {doc.metadata.get("chunk_id") for doc, _, _, _ in results}
        if bm25_top1_cid not in out_cids:
            replacement_idx = next(
                (
                    idx
                    for idx in range(len(results) - 1, -1, -1)
                    if results[idx][0].metadata.get("chunk_id") not in protected_exact_ids
                ),
                len(results) - 1,
            )
            entry = score_and_doc[bm25_top1_cid]
            results[replacement_idx] = (entry[3], entry[0], entry[1], entry[2])

    return results


# ---------------------------------------------------------------------------
# Public hybrid APIs (thin wrappers around _rrf_merge)
# ---------------------------------------------------------------------------


def search_hybrid(
    query: str,
    k: int = 4,
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    config: Optional[Config] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> List[Document]:
    """Vector + BM25 hybrid search with RRF merge, returns Documents."""
    cfg = config or get_config()
    persist_path = Path(persist_directory or cfg.chroma_dir)
    results = _rrf_merge(query, k, persist_path, collection_name, cfg, filter_metadata=filter_metadata)
    docs_out = [doc for doc, _, _, _ in results]
    from knowledge.retrieve.rerank import rerank as do_rerank

    return do_rerank(docs_out, query, top_k=k)


def search_hybrid_with_scores(
    query: str,
    k: int = 4,
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    config: Optional[Config] = None,
    filter_metadata: Optional[Dict[str, Any]] = None,
) -> List[Tuple[Document, float, float, float]]:
    """Hybrid search returning (Document, total_rrf, vector_rrf, bm25_rrf)."""
    cfg = config or get_config()
    persist_path = Path(persist_directory or cfg.chroma_dir)
    return _rrf_merge(query, k, persist_path, collection_name, cfg, filter_metadata=filter_metadata)

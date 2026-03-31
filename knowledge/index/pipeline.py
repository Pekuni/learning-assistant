# Index pipeline: embed chunks and write to Chroma.
# run_index_structured: leaves (centext+description) -> Chroma, then RAPTOR, then BM25.
from pathlib import Path
from typing import List, Optional

from langchain_core.documents import Document

from knowledge.config import Config, get_config
from knowledge.index.store import add_documents
from knowledge.schema.chunk_v1 import chunk_to_embedding_text, resolve_corpus


def structured_chunks_to_leaf_documents(structured_chunks: List[dict]) -> List[Document]:
    """
    Build one Document per structured chunk for vector index.
    page_content = chunk_to_embedding_text (章节+摘要+正文，不含路径).
    metadata 含 corpus、chunk_id、幻灯片路径等。
    """
    docs: List[Document] = []
    for ch in structured_chunks:
        ctx = ch.get("centext") or ""
        page_content = chunk_to_embedding_text(ch) or ctx
        meta = ch.get("metadata") or {}
        chunk_id = meta.get("chunk_id", "")
        corpus = resolve_corpus(ch)
        metadata = {
            "chunk_id": chunk_id,
            "type": "leaf",
            "corpus": corpus,
            "H1": ch.get("H1") or "",
            "H2": ch.get("H2") or "",
            "H3": ch.get("H3") or "",
            "centext": ctx,
            "source_type": meta.get("source_type", "markdown"),
        }
        if meta.get("slide_number") is not None:
            metadata["slide_number"] = meta["slide_number"]
        if meta.get("slide_image_path"):
            metadata["slide_image_path"] = meta["slide_image_path"]
        if meta.get("page_number") is not None:
            metadata["page_number"] = meta["page_number"]
        if "source_file" in ch:
            metadata["source_file"] = ch["source_file"]
        else:
            for k, v in meta.items():
                if k == "source_file":
                    metadata["source_file"] = v
                    break
        if ch.get("block_id") is not None:
            metadata["block_id"] = ch["block_id"]
            metadata["sub_index"] = ch.get("sub_index", 0)
            metadata["sub_total"] = ch.get("sub_total", 1)
        for mk in (
            "course_id",
            "material_job_id",
            "material_kind",
            "material_source_filename",
            "lecture_stem",
            "page_idx",
            "enriched_id",
        ):
            if mk in meta:
                metadata[mk] = meta[mk]
        docs.append(Document(page_content=page_content, metadata=metadata))
    return docs


def run_index(
    chunks: List[Document],
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    show_progress: bool = False,
    config: Optional[Config] = None,
) -> int:
    """
    Write chunks to vector store (Chroma). Returns number of documents written.
    """
    cfg = config or get_config()
    return add_documents(
        documents=chunks,
        persist_directory=Path(persist_dir or cfg.chroma_dir),
        collection_name=collection_name,
        show_progress=show_progress,
        config=cfg,
    )


def run_index_structured(
    structured_chunks: List[dict],
    persist_dir: Optional[Path] = None,
    collection_name: str = "knowledge",
    show_progress: bool = False,
    config: Optional[Config] = None,
) -> int:
    """
    Full index pipeline: leaf docs (centext+description) -> Chroma, RAPTOR nodes -> Chroma, BM25 index.
    Returns total documents written to Chroma (leaves + RAPTOR nodes).
    """
    cfg = config or get_config()
    persist_path = Path(persist_dir or cfg.chroma_dir)
    leaf_docs = structured_chunks_to_leaf_documents(structured_chunks)
    n = add_documents(
        documents=leaf_docs,
        persist_directory=persist_path,
        collection_name=collection_name,
        show_progress=show_progress,
        config=cfg,
    )
    try:
        from knowledge.index.raptor import build_raptor_and_add_to_chroma
        n_raptor = build_raptor_and_add_to_chroma(
            structured_chunks,
            persist_directory=persist_path,
            collection_name=collection_name,
            show_progress=show_progress,
            config=cfg,
        )
        n += n_raptor
    except ImportError:
        pass
    try:
        from knowledge.index.bm25_store import build_and_persist_bm25
        from knowledge.retrieve.search import invalidate_bm25_cache

        build_and_persist_bm25(structured_chunks, config=cfg)
        invalidate_bm25_cache()
    except ImportError:
        pass
    return n

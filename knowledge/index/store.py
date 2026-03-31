# Vector store: Chroma get/create, add_documents.
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from langchain_core.documents import Document
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import ZhipuAIEmbeddings

from knowledge.config import Config, get_config

DEFAULT_COLLECTION_NAME = "knowledge"

# Module-level cache: (persist_dir_str, collection_name) -> Chroma instance.
# Avoids re-creating ZhipuAIEmbeddings + Chroma on every query.
_vector_store_cache: Dict[Tuple[str, str], Chroma] = {}


def get_vector_store(
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    config: Optional[Config] = None,
) -> Chroma:
    """Get or create Chroma vector store with ZhipuAI embedding.

    The store instance is cached per (persist_directory, collection_name) so
    ZhipuAIEmbeddings and the Chroma client are only built once per process.
    """
    cfg = config or get_config()
    persist_dir = Path(persist_directory or cfg.chroma_dir)
    cache_key = (str(persist_dir.resolve()), collection_name)

    if cache_key in _vector_store_cache:
        return _vector_store_cache[cache_key]

    persist_dir.mkdir(parents=True, exist_ok=True)
    embedding = ZhipuAIEmbeddings(
        api_key=cfg.zhipuai_api_key,
        model=cfg.embedding_model,
    )
    store = Chroma(
        persist_directory=str(persist_dir),
        embedding_function=embedding,
        collection_name=collection_name,
    )
    _vector_store_cache[cache_key] = store
    return store


def invalidate_vector_store_cache() -> None:
    """Clear the vector store cache (call after re-indexing)."""
    _vector_store_cache.clear()


def add_documents(
    documents: List[Document],
    persist_directory: Optional[Path] = None,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    batch_size: Optional[int] = None,
    show_progress: bool = False,
    config: Optional[Config] = None,
) -> int:
    """
    Add documents to Chroma in batches (ZhipuAI limit per request).
    Returns total number of documents added.
    """
    if not documents:
        return 0
    cfg = config or get_config()
    batch_size = batch_size or cfg.embed_batch_size
    store = get_vector_store(
        persist_directory=persist_directory,
        collection_name=collection_name,
        config=cfg,
    )
    total = 0
    it = range(0, len(documents), batch_size)
    if show_progress:
        try:
            from tqdm import tqdm
            it = tqdm(it, total=(len(documents) + batch_size - 1) // batch_size, desc="写入向量库", unit="批")
        except ImportError:
            pass
    for i in it:
        batch = documents[i : i + batch_size]
        store.add_documents(batch)
        total += len(batch)
    return total

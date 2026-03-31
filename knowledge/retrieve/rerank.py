# Rerank extension point: apply cross-encoder or LTR to retrieved docs before returning.
# Current: no-op (pass-through). Replace with real reranker when needed.
from typing import List

from langchain_core.documents import Document


def rerank(docs: List[Document], query: str, top_k: int = -1) -> List[Document]:
    """
    Rerank retrieved documents by relevance to query.
    Placeholder: returns docs unchanged. Can be replaced with cross-encoder or LTR.
    top_k: return at most this many; -1 means return all.
    """
    if top_k <= 0:
        return docs
    return docs[:top_k]

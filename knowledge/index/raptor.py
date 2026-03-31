# RAPTOR: cluster by description embeddings, LLM summarization, add summary nodes to Chroma.
from pathlib import Path
from typing import List, Optional

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from knowledge.config import Config, get_config
from knowledge.index.embedding import embed_documents
from knowledge.index.store import add_documents
from knowledge.schema.chunk_v1 import resolve_corpus

RAPTOR_SUMMARY_PROMPT = """你是一个教材摘要专家。下面是一组段落摘要（description），请用一段话概括它们的共同主题与要点，保持简洁、信息量足。只输出这一段摘要，不要其他说明。

段落摘要列表：
{texts}
"""


def _cluster_descriptions(
    descriptions: List[str],
    embeddings: List[List[float]],
    n_clusters: Optional[int] = None,
) -> List[int]:
    """Assign cluster index per item. Uses K-Means."""
    import math
    n = len(embeddings)
    if n <= 1:
        return [0] * n
    try:
        from sklearn.cluster import KMeans
    except ImportError:
        return [0] * n
    k = n_clusters or max(1, min(int(math.sqrt(n)), n))
    k = min(k, n)
    if k <= 1:
        return [0] * n
    km = KMeans(n_clusters=k, random_state=42, n_init=10)
    labels = km.fit_predict(embeddings)
    return labels.tolist()


def _summarize_descriptions(descriptions: List[str], config: Optional[Config] = None) -> str:
    """Use LLM to summarize a list of description strings."""
    cfg = config or get_config()
    llm = ChatOpenAI(
        model=cfg.model_name,
        openai_api_key=cfg.openai_api_key,
        openai_api_base=cfg.openai_api_base,
        temperature=0.2,
    )
    combined = "\n".join(f"- {d.strip()}" for d in descriptions if (d or "").strip())
    if not combined.strip():
        return ""
    prompt = RAPTOR_SUMMARY_PROMPT.format(texts=combined[:8000])
    try:
        response = llm.invoke([
            SystemMessage(content="只输出一段摘要，不要其他内容。"),
            HumanMessage(content=prompt),
        ])
        raw = getattr(response, "content", None) or str(response)
        return (raw or "").strip()[:4000]
    except Exception:
        return combined[:2000]


def build_raptor_and_add_to_chroma(
    structured_chunks: List[dict],
    persist_directory: Optional[Path] = None,
    collection_name: str = "knowledge",
    show_progress: bool = False,
    config: Optional[Config] = None,
) -> int:
    """
    Build one level of RAPTOR: embed descriptions -> cluster -> LLM summarize each cluster -> add summary docs to Chroma.
    Returns number of RAPTOR nodes added.
    """
    cfg = config or get_config()
    if not structured_chunks:
        return 0
    descriptions = [ch.get("description") or "" for ch in structured_chunks]
    # 智谱等 API 不接受空字符串，空摘要用占位符
    placeholder = "无摘要"
    texts_for_embed = [d.strip() if (d or "").strip() else placeholder for d in descriptions]
    embeddings = embed_documents(texts_for_embed, config=cfg)
    labels = _cluster_descriptions(descriptions, embeddings)
    n_clusters = max(labels) + 1 if labels else 0
    if n_clusters <= 0:
        return 0
    raptor_docs: List[Document] = []
    for cid in range(n_clusters):
        indices = [i for i, L in enumerate(labels) if L == cid]
        cluster_descs = [descriptions[i] for i in indices]
        summary = _summarize_descriptions(cluster_descs, config=cfg)
        if not summary.strip():
            summary = " ".join(d.strip() for d in cluster_descs[:5])[:2000]
        first_leaf = structured_chunks[indices[0]]
        meta = {
            "type": "raptor_node",
            "level": 0,
            "cluster_id": str(cid),
            "n_leaves": len(indices),
            "corpus": resolve_corpus(first_leaf),
        }
        raptor_docs.append(Document(page_content=summary, metadata=meta))
    if not raptor_docs:
        return 0
    n = add_documents(
        documents=raptor_docs,
        persist_directory=Path(persist_directory or cfg.chroma_dir),
        collection_name=collection_name,
        show_progress=show_progress,
        config=cfg,
    )
    return n

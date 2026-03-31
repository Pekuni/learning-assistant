# Embedding: ZhipuAI with batch size limit (e.g. 64).
from typing import List, Optional

from knowledge.config import Config, get_config


def get_embedding_model(config: Optional[Config] = None):
    """Return ZhipuAI embeddings instance. Requires ZHIPUAI_API_KEY."""
    cfg = config or get_config()
    from langchain_community.embeddings import ZhipuAIEmbeddings
    return ZhipuAIEmbeddings(
        api_key=cfg.zhipuai_api_key,
        model=cfg.embedding_model,
    )


def embed_documents(
    texts: List[str],
    batch_size: Optional[int] = None,
    config: Optional[Config] = None,
) -> List[List[float]]:
    """Embed texts in batches. Returns list of embedding vectors."""
    cfg = config or get_config()
    batch_size = batch_size or cfg.embed_batch_size
    model = get_embedding_model(config=cfg)
    out: List[List[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        out.extend(model.embed_documents(batch))
    return out

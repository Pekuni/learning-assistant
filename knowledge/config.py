# Knowledge package config: paths, API keys, chunk/embed params from env.
# Does not depend on nanobot or assignment.
import os
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _repo_root() -> Path:
    """Default root: parent of knowledge package (learning_assistant/)."""
    return Path(__file__).resolve().parent.parent


class Config:
    """Env-based config for RAG pipeline. All paths use pathlib."""

    def __init__(self, project_root: Optional[Path] = None) -> None:
        self._root = Path(project_root) if project_root else _repo_root()

    @property
    def project_root(self) -> Path:
        return self._root

    @property
    def data_dir(self) -> Path:
        path = os.getenv("KNOWLEDGE_DATA_DIR", "")
        return Path(path) if path else self._root / "data"

    @property
    def docs_dir(self) -> Path:
        """Document directory: .md and .pdf/.ppt (default data/pdfs or DATA_DIR/docs)."""
        path = os.getenv("PDF_DATA_DIR", "") or os.getenv("KNOWLEDGE_DOCS_DIR", "")
        return Path(path) if path else self.data_dir / "pdfs"

    @property
    def mineru_out_dir(self) -> Path:
        path = os.getenv("MINERU_OUTPUT_DIR", "")
        return Path(path) if path else self.docs_dir / "_mineru_out"

    @property
    def chroma_dir(self) -> Path:
        path = os.getenv("CHROMA_DB_DIR", "") or os.getenv("KNOWLEDGE_CHROMA_DIR", "")
        return Path(path) if path else self.data_dir / "vector_db"

    @property
    def zhipuai_api_key(self) -> str:
        return os.getenv("ZHIPUAI_API_KEY", "")

    @property
    def openai_api_base(self) -> str:
        url = os.getenv("OPENAI_API_BASE", "") or os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com")
        return (url or "https://api.deepseek.com").strip()

    @property
    def openai_api_key(self) -> str:
        return os.getenv("OPENAI_API_KEY", "") or os.getenv("DEEPSEEK_API_KEY", "")

    @property
    def model_name(self) -> str:
        return os.getenv("MODEL_NAME", "deepseek-chat")

    @property
    def cleaner_model(self) -> str:
        """LLM for chunk cleaning; defaults to model_name."""
        return os.getenv("CLEANER_MODEL", "") or self.model_name

    @property
    def embedding_model(self) -> str:
        return os.getenv("EMBEDDING_MODEL", "embedding-3")

    @property
    def chunk_size(self) -> int:
        return int(os.getenv("CHUNK_SIZE", "1000"))

    @property
    def chunk_overlap(self) -> int:
        return int(os.getenv("CHUNK_OVERLAP", "200"))

    @property
    def rag_top_k(self) -> int:
        return int(os.getenv("RAG_TOP_K", "4"))

    @property
    def embed_batch_size(self) -> int:
        return int(os.getenv("KNOWLEDGE_EMBED_BATCH_SIZE", "64"))

    @property
    def sub_chunk_max_chars(self) -> int:
        """大块内子块最大字符数，0 表示不子块切分。"""
        return int(os.getenv("SUB_CHUNK_MAX_CHARS", "0"))

    @property
    def sub_chunk_overlap(self) -> int:
        """大块内子块重叠字符数。"""
        return int(os.getenv("SUB_CHUNK_OVERLAP", "150"))


_default_config: Optional[Config] = None


def get_config(project_root: Optional[Path] = None) -> Config:
    global _default_config
    if _default_config is None:
        _default_config = Config(project_root)
    return _default_config

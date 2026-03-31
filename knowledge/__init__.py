# Standalone RAG package: ingest -> index -> retrieve -> generate.
from knowledge.config import Config, get_config
from knowledge.ingest import run_ingest
from knowledge.index import run_index
from knowledge.retrieve import run_retrieve
from knowledge.generate import run_generate

__all__ = [
    "Config",
    "get_config",
    "run_ingest",
    "run_index",
    "run_retrieve",
    "run_generate",
]
"""Knowledge tools: query domain-specific RAG index."""

import json
from typing import Any

from nanobot.agent.tools.base import Tool


class KnowledgeQueryTool(Tool):
    """Query the local knowledge RAG index (vector + BM25 + RAPTOR)."""

    @property
    def name(self) -> str:
        return "knowledge_query"

    @property
    def description(self) -> str:
        return (
            "从本地知识库（向量 + BM25 + RAPTOR）中检索与问题最相关的内容，"
            "返回包含摘要、正文、公式、伪代码、corpus、幻灯片图 URL（若有）等的 JSON。"
            "可选 corpus 限定资料类型：textbook、lecture_slide、assignment、notice、paper、code。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "要检索的问题或查询语句（中文或英文均可）",
                },
                "top_k": {
                    "type": "integer",
                    "description": "返回的文档块数量（1-20），默认使用配置中的 RAG_TOP_K",
                    "minimum": 1,
                    "maximum": 20,
                },
                "mode": {
                    "type": "string",
                    "description": "检索模式：hybrid=向量+BM25+RRF（指定 corpus 时仍会用 BM25，但会按 corpus 过滤 BM25 命中），vector=仅向量检索",
                    "enum": ["hybrid", "vector"],
                },
                "corpus": {
                    "type": "string",
                    "description": "可选。限定语料分区，如 textbook、lecture_slide、assignment、notice、paper、code；与 Chroma metadata.corpus 一致。",
                },
            },
            "required": ["query"],
        }

    async def execute(
        self,
        query: str,
        top_k: int | None = None,
        mode: str = "hybrid",
        corpus: str = "",
        **_: Any,
    ) -> str:
        """
        Execute knowledge retrieval and return JSON string.

        Runs in a thread pool so that the synchronous Chroma/BM25 calls don't
        block the asyncio event loop (important for multi-student web serving).

        The JSON structure matches knowledge.retrieve.pipeline.run_retrieve_detailed:
        {
          "retrieval_mode": "...",
          "top_k": int,
          "time_seconds": float,
          "query": str,
          "results": [ { ... } ]
        }
        """
        import asyncio

        try:
            from knowledge.retrieve.pipeline import search_knowledge

            hybrid = mode != "vector"
            corpus_kw = (corpus or "").strip() or None
            result = await asyncio.to_thread(
                search_knowledge,
                query=query,
                k=top_k,
                hybrid=hybrid,
                corpus=corpus_kw,
            )
            return json.dumps(result, ensure_ascii=False)
        except Exception as e:
            return json.dumps(
                {
                    "error": str(e),
                    "query": query,
                    "source": "knowledge",
                },
                ensure_ascii=False,
            )


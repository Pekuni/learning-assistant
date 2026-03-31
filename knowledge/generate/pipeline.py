# Generate pipeline: query + docs -> LLM -> answer + sources.
from typing import List, Optional, Tuple, Any

from langchain_core.documents import Document

from knowledge.config import Config, get_config
from knowledge.generate.prompts import build_context, format_source, build_messages_for_llm


def _get_llm(config: Optional[Config] = None):
    """Build ChatOpenAI from config."""
    cfg = config or get_config()
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(
        model=cfg.model_name,
        openai_api_key=cfg.openai_api_key,
        openai_api_base=cfg.openai_api_base,
        temperature=0.3,
    )


def run_generate(
    query: str,
    docs: List[Document],
    llm: Optional[Any] = None,
    config: Optional[Config] = None,
) -> Tuple[str, List[str]]:
    """
    Build context from docs, call LLM, format answer with sources.
    Returns (answer_text, list_of_source_strings).
    """
    if not docs:
        return "暂无相关课程资料，无法基于资料回答。", []
    cfg = config or get_config()
    context = build_context(docs)
    sources = list(dict.fromkeys(format_source(d) for d in docs))
    messages = build_messages_for_llm(context, query)
    model = llm or _get_llm(config=cfg)
    if hasattr(model, "invoke"):
        from langchain_core.messages import HumanMessage, SystemMessage
        lc_messages = [
            SystemMessage(content=messages[0]["content"]),
            HumanMessage(content=messages[1]["content"]),
        ]
        response = model.invoke(lc_messages)
    else:
        response = model.chat(messages)
    answer = getattr(response, "content", None) or str(response)
    answer = (answer or "").strip()
    sources_line = "Source: " + "; ".join(sorted(sources))
    if sources_line not in answer:
        answer = answer.rstrip() + "\n\n" + sources_line
    return answer, sources


def run_generate_with_langchain(
    query: str,
    docs: List[Document],
    llm: Optional[Any] = None,
    config: Optional[Config] = None,
) -> Tuple[str, List[str]]:
    """Same as run_generate but uses LangChain prompt chain if llm has bind/invoke."""
    return run_generate(query=query, docs=docs, llm=llm, config=config)

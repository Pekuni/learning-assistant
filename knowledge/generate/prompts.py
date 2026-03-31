# System prompt, context template, and source formatting.
from pathlib import Path
from typing import List

from langchain_core.documents import Document


SYSTEM_ROLE = (
    "你是一位课程助教。请根据下面提供的课程资料片段回答学生问题。"
    "回答要准确、简洁，并紧扣资料内容。不要编造资料中未出现的内容。"
)

CONTEXT_TEMPLATE = "【课程资料】\n{context}"

USER_TEMPLATE = "学生问题：{question}"


def format_source(doc: Document) -> str:
    """从 Document metadata 生成引用字符串：文件名 + 页码/章节。"""
    name = doc.metadata.get("source_file") or doc.metadata.get("source", "unknown")
    if isinstance(name, Path):
        name = str(name) if hasattr(name, "name") else name.name
    parts = [str(name)]
    if doc.metadata.get("page") is not None:
        parts.append(f"page {doc.metadata['page']}")
    for key in ("Header 1", "Header 2", "Header 3", "H1", "H2", "H3"):
        if doc.metadata.get(key):
            parts.append(doc.metadata[key])
    if len(parts) == 1:
        return parts[0]
    return ", ".join(str(p) for p in parts if p is not None)


def build_context(docs: List[Document]) -> str:
    """
    Build context string from docs: [source] + 摘要 + 正文 + 公式 + 伪代码（完整块，便于答公式类问题）。
    """
    parts = []
    for d in docs:
        ref = format_source(d)
        text = (d.metadata.get("centext") or d.page_content or "").strip()
        desc = (d.metadata.get("description") or "").strip()
        eq = (d.metadata.get("major_equation") or "").strip()
        pc = (d.metadata.get("pseudocode") or "").strip()
        block_parts = [f"[{ref}]"]
        if desc:
            block_parts.append("摘要：" + desc)
        block_parts.append("正文：" + text)
        if eq:
            block_parts.append("公式：\n" + eq)
        if pc:
            block_parts.append("伪代码：\n" + pc)
        parts.append("\n".join(block_parts))
    return "\n\n---\n\n".join(parts)


def build_messages_for_llm(context: str, question: str) -> List[dict]:
    """Return messages list for OpenAI-style chat (system + user)."""
    return [
        {"role": "system", "content": SYSTEM_ROLE + "\n\n" + CONTEXT_TEMPLATE.format(context=context)},
        {"role": "user", "content": USER_TEMPLATE.format(question=question)},
    ]

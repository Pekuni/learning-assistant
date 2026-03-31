# Structured chunk v1: corpus labels, embedding text, and defaults for RAG pipeline.
from __future__ import annotations

from typing import Any

# Agent / filter 使用同一套枚举字符串
CORPUS_TEXTBOOK = "textbook"
CORPUS_LECTURE_SLIDE = "lecture_slide"
CORPUS_ASSIGNMENT = "assignment"
CORPUS_NOTICE = "notice"
CORPUS_PAPER = "paper"
CORPUS_CODE = "code"

CORPUS_VALUES = frozenset({
    CORPUS_TEXTBOOK,
    CORPUS_LECTURE_SLIDE,
    CORPUS_ASSIGNMENT,
    CORPUS_NOTICE,
    CORPUS_PAPER,
    CORPUS_CODE,
})

# 教师上传等外部枚举 -> 统一 corpus
_MATERIAL_KIND_MAP = {
    "pdf_book": CORPUS_TEXTBOOK,
    "pdf_slides": CORPUS_LECTURE_SLIDE,
}


def resolve_corpus(chunk: dict[str, Any]) -> str:
    """
    从 structured chunk 解析 corpus（Chroma / BM25 / 过滤 共用）。
    兼容旧数据：无标记时，有幻灯片路径视为讲义，否则课本。
    """
    meta = chunk.get("metadata") or {}
    c = (meta.get("corpus") or "").strip()
    if c in CORPUS_VALUES:
        return c
    mk = (meta.get("material_kind") or "").strip()
    if mk in CORPUS_VALUES:
        return mk
    if mk in _MATERIAL_KIND_MAP:
        return _MATERIAL_KIND_MAP[mk]
    if meta.get("slide_image_path"):
        return CORPUS_LECTURE_SLIDE
    return CORPUS_TEXTBOOK


def chunk_to_embedding_text(chunk: dict[str, Any]) -> str:
    """
    仅用于向量嵌入的文本：章节语境 + 摘要 + 正文；不含路径、chunk_id。
    """
    h2 = (chunk.get("H2") or "").strip()
    h3 = (chunk.get("H3") or "").strip()
    heading = " / ".join(x for x in (h2, h3) if x)
    desc = (chunk.get("description") or "").strip()
    ctx = (chunk.get("centext") or "").strip()
    parts: list[str] = []
    if heading:
        parts.append("【章节】" + heading)
    if desc:
        parts.append("【摘要】" + desc)
    if ctx:
        parts.append("【正文】" + ctx)
    return "\n".join(parts) if parts else ""

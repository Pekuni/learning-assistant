# Chunking: Markdown by headers (# / ## / ###) then recursive split for long blocks.
import warnings
from pathlib import Path
from typing import List

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_text_splitters.markdown import MarkdownHeaderTextSplitter

HEADERS_TO_SPLIT_ON = [
    ("#", "Header 1"),
    ("##", "Header 2"),
    ("###", "Header 3"),
]


def chunk_markdown(
    text: str,
    source_file: str,
    chunk_size: int,
    chunk_overlap: int,
) -> List[Document]:
    """
    Split markdown: first by headers, then recursive split for blocks longer than chunk_size.
    Preserves metadata: source_file, Header 1/2/3.
    """
    if not (text or "").strip():
        return []
    header_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=HEADERS_TO_SPLIT_ON)
    recursive_splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
    )
    try:
        header_docs = header_splitter.split_text(text)
    except Exception as e:
        warnings.warn(f"Header 切分失败，改用纯 Recursive 切分: {e}", UserWarning)
        header_docs = [Document(page_content=text, metadata={"source_file": source_file})]
    result: List[Document] = []
    for doc in header_docs:
        meta = dict(doc.metadata)
        meta["source_file"] = source_file
        doc.metadata = meta
        if len(doc.page_content) <= chunk_size:
            result.append(doc)
            continue
        sub_chunks = recursive_splitter.split_documents([doc])
        for sub in sub_chunks:
            sub.metadata.update(meta)
            result.append(sub)
    return result


def chunk_markdown_file(
    md_path: Path,
    chunk_size: int,
    chunk_overlap: int,
) -> List[Document]:
    """Load a single .md file and return chunked documents."""
    from knowledge.ingest.loaders import load_markdown_text

    text = load_markdown_text(md_path)
    if not text.strip():
        return []
    return chunk_markdown(
        text,
        source_file=md_path.name,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

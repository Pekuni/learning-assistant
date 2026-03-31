# Ingest pipeline: collect docs from docs_dir -> chunk -> return List[Document].
# Path B: run_ingest_with_llm_clean returns List[dict] (structured chunks, cleaned_chunks.json shape).
import json
from pathlib import Path
from typing import List, Optional, Union

from langchain_core.documents import Document

from knowledge.config import Config, get_config
from knowledge.ingest.chunkers import chunk_markdown_file
from knowledge.ingest.cleaners import LLMChunkCleaner, split_block_into_sub_chunks
from knowledge.ingest.loaders import convert_to_md, load_markdown_text, load_pdf_fallback
from knowledge.ingest.corpus_paths import corpus_textbook_dir
from knowledge.schema.chunk_v1 import CORPUS_TEXTBOOK

# 延迟导入避免循环：merge_books 依赖本模块的 invalidate
def _sanitize_book_id(book_id: str) -> str:
    from knowledge.ingest.merge_books import sanitize_book_id

    return sanitize_book_id(book_id)


def _tag_source_book_id(chunk_result: dict, book_id: Optional[str]) -> None:
    bid = (book_id or "").strip()
    if not bid:
        return
    sid = _sanitize_book_id(bid)
    chunk_result.setdefault("metadata", {})["source_book_id"] = sid


def _ensure_textbook_corpus(chunk_result: dict) -> None:
    md = chunk_result.setdefault("metadata", {})
    if not (md.get("corpus") or "").strip():
        md["corpus"] = CORPUS_TEXTBOOK


def run_ingest(
    docs_dir: Optional[Path] = None,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    mineru_out_dir: Optional[Path] = None,
    use_mineru: bool = True,
    show_progress: bool = False,
    config: Optional[Config] = None,
) -> List[Document]:
    """
    Load documents from docs_dir: .md directly; .pdf/.ppt try MinerU then PyPDF fallback.
    Chunk with header + recursive split. Returns list of Documents (no embedding/index).
    """
    cfg = config or get_config()
    docs_dir = Path(docs_dir or cfg.docs_dir)
    chunk_size = chunk_size or cfg.chunk_size
    chunk_overlap = chunk_overlap or cfg.chunk_overlap
    mineru_out = Path(mineru_out_dir or cfg.mineru_out_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    mineru_out.mkdir(parents=True, exist_ok=True)

    # Collect .md paths: direct .md + converted from pdf/ppt
    md_files: List[Path] = list(docs_dir.glob("*.md"))
    successfully_converted_stems: set = set()
    if use_mineru:
        for ext in ["*.pdf", "*.ppt", "*.pptx"]:
            for path in sorted(docs_dir.glob(ext)):
                converted = convert_to_md(path, mineru_out)
                if converted:
                    successfully_converted_stems.add(path.stem)
                    md_files.extend(converted)

    # Dedupe by resolve()
    seen: set = set()
    unique_md: List[Path] = []
    for p in sorted(md_files, key=lambda x: (x.parent.name, x.name)):
        key = p.resolve()
        if key not in seen:
            seen.add(key)
            unique_md.append(p)

    all_docs: List[Document] = []
    iterator = unique_md
    if show_progress:
        try:
            from tqdm import tqdm
            iterator = tqdm(unique_md, desc="Markdown 分块", unit="文件")
        except ImportError:
            pass
    for md_path in iterator:
        if md_path.is_file():
            all_docs.extend(chunk_markdown_file(md_path, chunk_size, chunk_overlap))

    # PDF fallback for those not converted by MinerU
    fallback_pdfs = [p for p in sorted(docs_dir.glob("*.pdf")) if p.stem not in successfully_converted_stems]
    if show_progress and fallback_pdfs:
        try:
            from tqdm import tqdm
            fallback_pdfs = list(tqdm(fallback_pdfs, desc="PDF 回退", unit="文件"))
        except ImportError:
            pass
    for pdf_path in fallback_pdfs:
        all_docs.extend(load_pdf_fallback(pdf_path, chunk_size, chunk_overlap))

    return all_docs


def run_ingest_with_llm_clean(
    docs_dir: Optional[Path] = None,
    mineru_out_dir: Optional[Path] = None,
    use_mineru: bool = True,
    show_progress: bool = False,
    config: Optional[Config] = None,
    save_to_processed: bool = False,
    sub_chunk_max_chars: Optional[int] = None,
    sub_chunk_overlap: Optional[int] = None,
    book_id: Optional[str] = None,
) -> List[dict]:
    """
    Load .md from docs_dir (same collection as run_ingest: direct .md + MinerU conversion).
    Pre-split by headers only (大块), 若 sub_chunk_max_chars > 0 则大块内再按长度切子块，再对每块/子块 LLM 清洗。
    Returns List[dict]: H1, H2, H3, metadata (chunk_id, 可选 block_id/sub_index/sub_total), centext, description, artifacts.
    When save_to_processed=True, writes: split_chunks.json, cleaned_chunks.json.
    """
    cfg = config or get_config()
    sub_max = sub_chunk_max_chars if sub_chunk_max_chars is not None else cfg.sub_chunk_max_chars
    sub_overlap = sub_chunk_overlap if sub_chunk_overlap is not None else cfg.sub_chunk_overlap
    docs_dir = Path(docs_dir or cfg.docs_dir)
    mineru_out = Path(mineru_out_dir or cfg.mineru_out_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    mineru_out.mkdir(parents=True, exist_ok=True)

    md_files: List[Path] = list(docs_dir.glob("*.md"))
    successfully_converted_stems: set = set()
    if use_mineru:
        for ext in ["*.pdf", "*.ppt", "*.pptx"]:
            for path in sorted(docs_dir.glob(ext)):
                converted = convert_to_md(path, mineru_out)
                if converted:
                    successfully_converted_stems.add(path.stem)
                    md_files.extend(converted)

    seen: set = set()
    unique_md: List[Path] = []
    for p in sorted(md_files, key=lambda x: (x.parent.name, x.name)):
        key = p.resolve()
        if key not in seen:
            seen.add(key)
            unique_md.append(p)

    processed_dir = cfg.data_dir / "processed" if save_to_processed else None
    if processed_dir is not None:
        processed_dir.mkdir(parents=True, exist_ok=True)

    cleaner = LLMChunkCleaner(config=cfg)
    all_chunks: List[dict] = []
    all_split_chunks: List[dict] = []  # 规则切块结果，供检查
    file_iterator = unique_md
    if show_progress:
        try:
            from tqdm import tqdm
            file_iterator = tqdm(unique_md, desc="LLM 清洗", unit="文件")
        except ImportError:
            pass
    for md_path in file_iterator:
        if not md_path.is_file():
            continue
        text = load_markdown_text(md_path)
        if not text.strip():
            continue
        docs = cleaner.pre_split(text)
        # 展平为 (meta, content) 列表：大块或大块内子块
        work_items: List[tuple] = []
        for block_index, doc in enumerate(docs):
            meta = dict(doc.metadata)
            meta["source_file"] = md_path.name
            block_id = f"{md_path.stem}_{meta.get('H1','')}_{meta.get('H2','')}_{meta.get('H3','')}_{block_index}"
            if sub_max > 0 and len(doc.page_content) > sub_max:
                sub_texts = split_block_into_sub_chunks(doc.page_content, sub_max, sub_overlap)
                for sub_i, sub_text in enumerate(sub_texts):
                    m = dict(meta)
                    m["block_id"] = block_id
                    m["sub_index"] = sub_i
                    m["sub_total"] = len(sub_texts)
                    work_items.append((m, sub_text))
                    if processed_dir is not None:
                        all_split_chunks.append({
                            "content": sub_text,
                            "H1": m.get("H1", ""),
                            "H2": m.get("H2", ""),
                            "H3": m.get("H3", ""),
                            "source_file": md_path.name,
                            "block_id": block_id,
                            "sub_index": sub_i,
                            "sub_total": len(sub_texts),
                        })
            else:
                work_items.append((meta, doc.page_content))
                if processed_dir is not None:
                    all_split_chunks.append({
                        "content": doc.page_content,
                        "H1": meta.get("H1", ""),
                        "H2": meta.get("H2", ""),
                        "H3": meta.get("H3", ""),
                        "source_file": md_path.name,
                    })
        chunk_iterator = work_items
        if show_progress:
            try:
                from tqdm import tqdm
                chunk_iterator = tqdm(work_items, desc="  块", unit="块", leave=False)
            except ImportError:
                pass
        for meta, content in chunk_iterator:
            chunk_result = cleaner.process_chunk(content, meta)
            chunk_result["source_file"] = meta.get("source_file", md_path.name)
            if meta.get("block_id") is not None:
                chunk_result["block_id"] = meta["block_id"]
                chunk_result["sub_index"] = meta["sub_index"]
                chunk_result["sub_total"] = meta["sub_total"]
            _ensure_textbook_corpus(chunk_result)
            _tag_source_book_id(chunk_result, book_id)
            all_chunks.append(chunk_result)

    # PDF fallback when MinerU is unavailable: PyPDFLoader + pseudo-Markdown (per-page ## headers)
    fallback_pdfs = [p for p in sorted(docs_dir.glob("*.pdf")) if p.stem not in successfully_converted_stems]
    for pdf_path in fallback_pdfs:
        try:
            from langchain_community.document_loaders import PyPDFLoader
        except ImportError:
            break
        loader = PyPDFLoader(str(pdf_path))
        page_docs = loader.load()
        if not page_docs:
            continue
        lines = [f"# {pdf_path.stem}\n"]
        for i, d in enumerate(page_docs):
            lines.append(f"\n## Page {i + 1}\n\n{d.page_content}\n")
        text = "".join(lines)
        if not text.strip():
            continue
        docs = cleaner.pre_split(text)
        work_items: List[tuple] = []
        for block_index, doc in enumerate(docs):
            meta = dict(doc.metadata)
            meta["source_file"] = pdf_path.name
            block_id = f"{pdf_path.stem}_{meta.get('H1', '')}_{meta.get('H2', '')}_{meta.get('H3', '')}_{block_index}"
            if sub_max > 0 and len(doc.page_content) > sub_max:
                sub_texts = split_block_into_sub_chunks(doc.page_content, sub_max, sub_overlap)
                for sub_i, sub_text in enumerate(sub_texts):
                    m = dict(meta)
                    m["block_id"] = block_id
                    m["sub_index"] = sub_i
                    m["sub_total"] = len(sub_texts)
                    work_items.append((m, sub_text))
                    if processed_dir is not None:
                        all_split_chunks.append({
                            "content": sub_text,
                            "H1": m.get("H1", ""),
                            "H2": m.get("H2", ""),
                            "H3": m.get("H3", ""),
                            "source_file": pdf_path.name,
                            "block_id": block_id,
                            "sub_index": sub_i,
                            "sub_total": len(sub_texts),
                        })
            else:
                work_items.append((meta, doc.page_content))
                if processed_dir is not None:
                    all_split_chunks.append({
                        "content": doc.page_content,
                        "H1": meta.get("H1", ""),
                        "H2": meta.get("H2", ""),
                        "H3": meta.get("H3", ""),
                        "source_file": pdf_path.name,
                    })
        for meta, content in work_items:
            chunk_result = cleaner.process_chunk(content, meta)
            chunk_result["source_file"] = meta.get("source_file", pdf_path.name)
            if meta.get("block_id") is not None:
                chunk_result["block_id"] = meta["block_id"]
                chunk_result["sub_index"] = meta["sub_index"]
                chunk_result["sub_total"] = meta["sub_total"]
            _ensure_textbook_corpus(chunk_result)
            _tag_source_book_id(chunk_result, book_id)
            all_chunks.append(chunk_result)

    if save_to_processed and all_split_chunks:
        bid = (book_id or "").strip()
        if bid:
            sid = _sanitize_book_id(bid)
            book_chunks = corpus_textbook_dir(processed_dir)
            book_chunks.mkdir(parents=True, exist_ok=True)
            split_path = book_chunks / f"split_{sid}.json"
        else:
            split_path = processed_dir / "split_chunks.json"
        split_path.write_text(json.dumps(all_split_chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        if show_progress:
            print(f"已写入（规则切块）: {split_path}")
    if save_to_processed and all_chunks:
        bid = (book_id or "").strip()
        if bid:
            sid = _sanitize_book_id(bid)
            book_chunks = corpus_textbook_dir(processed_dir)
            book_chunks.mkdir(parents=True, exist_ok=True)
            cleaned_path = book_chunks / f"cleaned_{sid}.json"
        else:
            cleaned_path = processed_dir / "cleaned_chunks.json"
        cleaned_path.write_text(json.dumps(all_chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        if show_progress:
            print(f"已写入（大模型清洗）: {cleaned_path}")
    return all_chunks


# Module-level caches to avoid repeated disk I/O on every query.
_cleaned_chunks_cache: Optional[List[dict]] = None
_chunk_id_map_cache: Optional[dict] = None


def load_cleaned_chunks_from_processed(
    processed_dir: Optional[Path] = None,
    config: Optional[Config] = None,
) -> List[dict]:
    """
    从 data/processed/cleaned_chunks.json 读取大模型清洗后的结构化块，供后续建索引等流程使用。
    结果缓存在内存中，只在首次调用时读磁盘。调用 invalidate_chunk_cache() 可清除缓存。
    """
    global _cleaned_chunks_cache
    if _cleaned_chunks_cache is not None:
        return _cleaned_chunks_cache

    cfg = config or get_config()
    dir_path = Path(processed_dir or cfg.data_dir / "processed")
    path = dir_path / "cleaned_chunks.json"
    if not path.is_file():
        _cleaned_chunks_cache = []
        return _cleaned_chunks_cache
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        _cleaned_chunks_cache = data if isinstance(data, list) else []
    except Exception:
        _cleaned_chunks_cache = []
    return _cleaned_chunks_cache


def get_cleaned_chunks_by_id(
    processed_dir: Optional[Path] = None,
    config: Optional[Config] = None,
) -> dict:
    """
    从 data/processed/cleaned_chunks.json 加载 chunk_id -> 完整块（含 description、centext、artifacts）。
    供检索结果补全、生成上下文使用。结果缓存在内存中。
    """
    global _chunk_id_map_cache
    if _chunk_id_map_cache is not None:
        return _chunk_id_map_cache

    chunks = load_cleaned_chunks_from_processed(processed_dir=processed_dir, config=config)
    out = {}
    for ch in chunks:
        cid = (ch.get("metadata") or {}).get("chunk_id")
        if cid:
            out[cid] = ch
    _chunk_id_map_cache = out
    return _chunk_id_map_cache


def invalidate_chunk_cache() -> None:
    """清除 cleaned_chunks 内存缓存（重新建索引后调用）。"""
    global _cleaned_chunks_cache, _chunk_id_map_cache
    _cleaned_chunks_cache = None
    _chunk_id_map_cache = None

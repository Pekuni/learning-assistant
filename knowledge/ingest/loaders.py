# Load documents: .md direct read; .pdf/.ppt via MinerU or PyPDF fallback.
import subprocess
import sys
import warnings
from pathlib import Path
from typing import List, Optional

from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document


def convert_to_md(
    file_path: Path,
    mineru_out_dir: Path,
    *,
    output_stem: Optional[str] = None,
    mineru_timeout: Optional[int] = 120,
    mineru_stream_output: bool = False,
) -> List[Path]:
    """
    Call magic-pdf to convert PDF/PPT to Markdown.
    Returns list of generated .md paths, or [] on failure.

    output_stem:
        MinerU 输出子目录名；默认用 ``file_path.stem``（便于子集 PDF 仍写入固定书名的 `_mineru_out/<stem>/``）。
    mineru_stream_output:
        为 True 时 MinerU 的 stdout/stderr 直接打到当前终端（便于观察进度）；失败时无法附带 stderr 片段。
    """
    file_path = file_path.resolve()
    if not file_path.exists():
        return []
    stem = (output_stem or file_path.stem).strip() or file_path.stem
    output_dir = mineru_out_dir / stem
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        run_kw: dict = {"shell": sys.platform == "win32"}
        if mineru_stream_output:
            pass  # 不 capture，子进程输出直接进当前终端
        else:
            run_kw["capture_output"] = True
            run_kw["text"] = True
        if mineru_timeout is not None:
            run_kw["timeout"] = mineru_timeout
        result = subprocess.run(
            ["mineru", "-p", str(file_path), "-o", str(output_dir)],
            **run_kw,
        )
        if result.returncode != 0:
            err_tail = (
                (result.stderr or "")[:200]
                if result.stderr is not None
                else "(已开启实时输出，见上方 MinerU 日志)"
            )
            warnings.warn(
                f"MinerU 转换失败: {file_path.name} (returncode={result.returncode}). "
                f"stderr: {err_tail or 'none'}",
                UserWarning,
            )
            return []
    except FileNotFoundError:
        warnings.warn(
            "未检测到 MinerU (magic-pdf)。请安装后使用或回退到 PyPDF。",
            UserWarning,
        )
        return []
    except subprocess.TimeoutExpired:
        warnings.warn(
            f"MinerU 转换超时（>{mineru_timeout}s）: {file_path.name}，已跳过。",
            UserWarning,
        )
        return []
    md_paths = [p for p in output_dir.rglob("*.md") if p.is_file()]
    return sorted(md_paths)


def load_markdown_text(md_path: Path) -> str:
    """Read single .md file as text. Returns empty string on error."""
    try:
        return md_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        warnings.warn(f"读取 Markdown 失败 {md_path}: {e}", UserWarning)
        return ""


def load_pdf_fallback(pdf_path: Path, chunk_size: int, chunk_overlap: int) -> List[Document]:
    """Load PDF with PyPDFLoader and split with RecursiveCharacterTextSplitter."""
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    loader = PyPDFLoader(str(pdf_path))
    docs = loader.load()
    for d in docs:
        d.metadata["source_file"] = pdf_path.name
        if "page" not in d.metadata and "page_number" in d.metadata:
            d.metadata["page"] = d.metadata["page_number"]
    if not docs:
        return []
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
    )
    return splitter.split_documents(docs)

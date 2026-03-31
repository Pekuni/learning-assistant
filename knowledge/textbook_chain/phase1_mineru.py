"""Phase 1：MinerU 将 PDF 转为 Markdown，输出到 ``data/processed/textbooks/_mineru_out/<stem>/``。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from knowledge.ingest.loaders import convert_to_md
from knowledge.textbook_chain.mineru_cloud import convert_pdf_via_cloud_api
from knowledge.textbook_chain.paths import TEXTBOOK_MINERU_OUT


def _use_cloud_api() -> bool:
    if os.getenv("MINERU_FORCE_LOCAL", "").strip().lower() in ("1", "true", "yes"):
        return False
    tok = (os.getenv("MINERU_API") or os.getenv("MINERU_API_TOKEN") or "").strip()
    return bool(tok)


def run_mineru_for_textbook(
    pdf_path: Path,
    *,
    repo_root: Path,
    output_stem: Optional[str] = None,
    page_ranges: Optional[str] = None,
    use_local_cli: bool = False,
) -> List[Path]:
    """
    调用 ``convert_to_md``，``mineru_out_dir`` 固定为教科书 processed 根。

    ``output_stem``：MinerU 子目录名；默认用 PDF 文件名 stem（子集 PDF 时请显式传原书名 stem）。

    **云端**：若已设置 ``MINERU_API``（或 ``MINERU_API_TOKEN``）且未 ``use_local_cli``、且未设
    ``MINERU_FORCE_LOCAL=1``，则走官网 API（本地上传 batch，无需本机 ``mineru`` CLI）。

    **本地**：``use_local_cli=True`` 或 ``MINERU_FORCE_LOCAL=1`` 或未配置 Token 时，调用本机 ``mineru``。
    """
    pdf_path = pdf_path.expanduser().resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    mineru_root = (repo_root / TEXTBOOK_MINERU_OUT).resolve()
    stem = (output_stem or pdf_path.stem).strip() or pdf_path.stem

    if _use_cloud_api() and not use_local_cli:
        print("使用 MinerU 云端 API（MINERU_API）…", flush=True)
        md_paths = convert_pdf_via_cloud_api(
            pdf_path,
            mineru_root=mineru_root,
            output_stem=stem,
            page_ranges=page_ranges,
        )
    else:
        print("正在调用本机 MinerU CLI（下方为子进程实时输出；默认最长等待 2 小时）…", flush=True)
        md_paths = convert_to_md(
            pdf_path,
            mineru_root,
            output_stem=stem,
            mineru_timeout=7200,
            mineru_stream_output=True,
        )
    if not md_paths:
        print("MinerU 未返回任何 .md（检查 mineru 是否安装、命令是否成功）。")
    else:
        print(f"MinerU 完成，共 {len(md_paths)} 个 md 文件，主输出目录: {mineru_root / stem}")
    return md_paths

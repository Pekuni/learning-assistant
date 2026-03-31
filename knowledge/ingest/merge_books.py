"""兼容入口：``merge_by_book_cleaned`` 委托给 ``merge_corpus``。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.ingest.merge_corpus import merge_corpus


def sanitize_book_id(book_id: str) -> str:
    s = (book_id or "").strip()
    if not s:
        raise ValueError("book_id 不能为空")
    if not re.match(r"^[a-zA-Z0-9._-]+$", s) or ".." in s:
        raise ValueError("book_id 仅允许字母数字及 ._-，且不能含 ..")
    return s


def merge_by_book_cleaned(
    *,
    processed_dir: Path | None = None,
    config: Config | None = None,
    out_name: str = "cleaned_chunks.json",
) -> tuple[Path, int]:
    """
    已合并至 **merge-corpus**：从 ``corpus/textbook``、``corpus/lecture`` 及旧路径合并为 ``cleaned_chunks.json``。
    ``out_name`` 仅当为 ``cleaned_chunks.json`` 时生效（否则忽略）。
    返回 (输出路径, 总条数)。
    """
    if out_name != "cleaned_chunks.json":
        pass  # 保持签名；统一输出根目录 cleaned_chunks.json
    path, _n_tb, _n_le, total = merge_corpus(processed_dir=processed_dir, config=config)
    return path, total

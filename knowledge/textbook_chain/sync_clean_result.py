"""将 ``ingest --llm-clean --book-id`` 产出的按书 cleaned JSON 复制到 textbooks/clean-result（可选）。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from knowledge.textbook_chain.paths import TEXTBOOK_CHUNKS, TEXTBOOK_CLEAN_RESULT


def copy_cleaned_book_json(repo_root: Path, book_id: str) -> Optional[Path]:
    """若存在 ``data/processed/textbooks/chunks/cleaned_<book_id>.json``（或旧版 ``by_book/``）则复制到 clean-result/。"""
    src = (repo_root / TEXTBOOK_CHUNKS / f"cleaned_{book_id}.json").resolve()  # corpus/textbook
    if not src.is_file():
        legacy = (repo_root / "data" / "processed" / "by_book" / f"cleaned_{book_id}.json").resolve()
        if legacy.is_file():
            src = legacy.resolve()
        else:
            return None
    dest_dir = (repo_root / TEXTBOOK_CLEAN_RESULT).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    shutil.copy2(src, dest)
    return dest

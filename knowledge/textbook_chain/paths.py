"""教科书链路径约定（相对项目根）。"""

from __future__ import annotations

from pathlib import Path

DATA_RAW_TEXTBOOKS = Path("data") / "raw" / "textbooks"
TEXTBOOK_WORK = Path("data") / "processed" / "textbooks" / "work"
TEXTBOOK_MINERU_OUT = Path("data") / "processed" / "textbooks" / "_mineru_out"
TEXTBOOK_COMPLETE = Path("data") / "processed" / "textbooks" / "complete"
# 课本按书清洗结果（与 ingest --book-id 写入位置一致）
TEXTBOOK_CHUNKS = Path("data") / "processed" / "corpus" / "textbook"
TEXTBOOK_CLEAN_RESULT = Path("data") / "processed" / "textbooks" / "clean-result"

IMAGE_CAPTIONS_FILENAME = "image_captions.json"


def mineru_stem_dir(repo_root: Path, stem: str) -> Path:
    return (repo_root / TEXTBOOK_MINERU_OUT / stem).resolve()


def complete_md_path(repo_root: Path, stem: str) -> Path:
    """与现有命名一致：`<stem>-Complete.md`。"""
    return (repo_root / TEXTBOOK_COMPLETE / f"{stem}-Complete.md").resolve()

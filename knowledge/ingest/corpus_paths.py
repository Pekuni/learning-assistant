"""统一语料目录：``data/processed/corpus/`textbook` | `lecture``。"""
from __future__ import annotations

from pathlib import Path


def corpus_root(processed_dir: Path) -> Path:
    return processed_dir / "corpus"


def corpus_textbook_dir(processed_dir: Path) -> Path:
    return processed_dir / "corpus" / "textbook"


def corpus_lecture_dir(processed_dir: Path) -> Path:
    return processed_dir / "corpus" / "lecture"

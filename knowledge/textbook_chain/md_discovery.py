"""定位 MinerU 产出的主 Markdown 文件。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def find_primary_md(mineru_stem_dir: Path, stem: str) -> Optional[Path]:
    """
    优先 ``hybrid_auto/<stem>.md``，否则在 stem 目录下 ``rglob *.md``，
    取与 stem 同名 basename，再取路径最长者（通常为主文档）。
    """
    mineru_stem_dir = mineru_stem_dir.resolve()
    if not mineru_stem_dir.is_dir():
        return None

    preferred = mineru_stem_dir / "hybrid_auto" / f"{stem}.md"
    if preferred.is_file():
        return preferred

    candidates = sorted(mineru_stem_dir.rglob("*.md"), key=lambda p: str(p))
    same_name = [p for p in candidates if p.stem == stem]
    if same_name:
        return max(same_name, key=lambda p: len(str(p)))
    if candidates:
        return max(candidates, key=lambda p: len(str(p)))
    return None

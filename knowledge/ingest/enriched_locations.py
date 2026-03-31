"""讲义数据路径约定。

- **原始 PDF**：``data/raw/ppt/``
- **讲义 bundle（主目录）**：``data/processed/ppt/<stem>/`` — 分页 ``pages/``、``page_index.json``、以及 **Phase1 起即落盘的统一 schema**（``<stem>.enriched.json``）。后续 vision / sync / llm 只更新该文件，不要求跑字稿对齐。
- **字稿对齐**：可选；alignment 文件通常仍在 ``data/transcripts/alignments/``。
- **旧版 enriched 扁平目录**：``data/transcripts/enriched/`` 仅兼容迁移；同一 ``enriched_id`` 以 ``processed/ppt`` 为准。
"""

from __future__ import annotations

import re
from pathlib import Path

# 约定：未处理 PDF → data/raw/ppt；分页与 enriched → data/processed/ppt/<stem>/
DATA_RAW_PPT = Path("data") / "raw" / "ppt"
DATA_PROCESSED_PPT = Path("data") / "processed" / "ppt"
# 旧版 enriched 扁平目录（仍支持 merge / Web 枚举）
_LEGACY_ENRICHED = Path("data") / "transcripts" / "enriched"


def default_scaffold_enriched_path(repo_root: Path, lecture_stem: str) -> Path:
    """scaffold 默认输出：``data/processed/ppt/<stem>/<stem>.enriched.json``。"""
    stem = lecture_stem.strip()
    if not stem:
        raise ValueError("lecture_stem 不能为空")
    return (repo_root / DATA_PROCESSED_PPT / stem / f"{stem}.enriched.json").resolve()


def validate_enriched_id(enriched_id: str) -> None:
    if not enriched_id or len(enriched_id) > 512:
        raise ValueError("invalid enriched_id")
    if re.search(r'[<>:"/\\|?*\x00]', enriched_id) or ".." in enriched_id:
        raise ValueError("invalid enriched_id")


def resolve_enriched_json_path(repo_root: Path, enriched_id: str) -> Path | None:
    """按 id 解析唯一文件：优先 ``data/processed/ppt/**``（讲义主目录），再 ``data/transcripts/enriched``。"""
    validate_enriched_id(enriched_id)
    name = f"{enriched_id}.enriched.json"
    ppt_root = repo_root / DATA_PROCESSED_PPT
    if ppt_root.is_dir():
        found = sorted(ppt_root.rglob(name))
        if found:
            return found[0].resolve()
    leg = (repo_root / _LEGACY_ENRICHED / name).resolve()
    if leg.is_file():
        return leg
    return None


def iter_enriched_json_paths(repo_root: Path) -> list[Path]:
    """
    枚举项目中所有 ``*.enriched.json``。
    同一 ``enriched_id`` 只保留一条：优先 ``data/processed/ppt``（讲义 bundle），再 ``transcripts/enriched``。
    """
    by_id: dict[str, Path] = {}
    ppt = repo_root / DATA_PROCESSED_PPT
    if ppt.is_dir():
        for p in sorted(ppt.rglob("*.enriched.json")):
            eid = p.name[: -len(".enriched.json")]
            by_id[eid] = p.resolve()
    leg = repo_root / _LEGACY_ENRICHED
    if leg.is_dir():
        for p in sorted(leg.glob("*.enriched.json")):
            eid = p.name[: -len(".enriched.json")]
            if eid not in by_id:
                by_id[eid] = p.resolve()
    return sorted(by_id.values(), key=lambda x: (x.name.lower(), str(x).lower()))

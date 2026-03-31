"""
扫描人工维护目录相对上次记录的变更，用于增量维护知识库。

支持两套约定（可同时存在）：
- data/sources/textbooks|lectures/<id>/raw/
- data/raw/textbooks/<id>/raw/ 、data/raw/ppt/<id>/raw/（ppt 视为讲义类 lecture）

与 ingest 约定一致：仅监视各资料根目录**顶层**的 .md / .pdf / .ppt / .pptx（与 pipeline 的 glob 行为一致）。

教师端 Web 上传走 material_jobs + append_structured_chunks_to_index，不经过本模块。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from knowledge.config import Config, get_config

SOURCE_STATE_NAME = "source_state.json"

# 与 run_ingest_with_llm_clean 收集源文件方式一致（非递归）
_TRACKED_GLOBS = ("*.md", "*.pdf", "*.ppt", "*.pptx")


def _processed_dir(config: Config) -> Path:
    d = config.data_dir / "processed"
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_state_path(config: Config | None = None) -> Path:
    cfg = config or get_config()
    return _processed_dir(cfg) / SOURCE_STATE_NAME


def _rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _fingerprint(p: Path) -> dict[str, int]:
    st = p.stat()
    mtime_ns = getattr(st, "st_mtime_ns", None)
    if mtime_ns is None:
        mtime_ns = int(st.st_mtime * 1_000_000_000)
    return {"size": int(st.st_size), "mtime_ns": int(mtime_ns)}


def _iter_tracked_files(raw_dir: Path) -> list[Path]:
    out: list[Path] = []
    for pat in _TRACKED_GLOBS:
        out.extend(sorted(raw_dir.glob(pat)))
    return [p for p in out if p.is_file()]


def discover_source_roots(sources_dir: Path) -> list[tuple[Literal["textbook", "lecture"], str, Path]]:
    """仅扫描 legacy data/sources/ 下（兼容旧调用）。"""
    if not sources_dir.is_dir():
        return []
    return _discover_under_parent(sources_dir, ("textbooks", "lectures"))


def _discover_under_parent(
    data_sub: Path,
    subnames: tuple[str, ...],
) -> list[tuple[Literal["textbook", "lecture"], str, Path]]:
    out: list[tuple[Literal["textbook", "lecture"], str, Path]] = []
    kind_map = {"textbooks": "textbook", "lectures": "lecture"}
    for sub in subnames:
        base = data_sub / sub
        kind_lit: Literal["textbook", "lecture"] = kind_map[sub]  # type: ignore[assignment]
        if not base.is_dir():
            continue
        for d in sorted(base.glob("*")):
            if not d.is_dir() or d.name.startswith("."):
                continue
            raw = d / "raw"
            if raw.is_dir():
                out.append((kind_lit, d.name, raw))
            elif _iter_tracked_files(d):
                out.append((kind_lit, d.name, d))
    return out


def discover_all_source_roots(data_dir: Path) -> list[tuple[Literal["textbook", "lecture"], str, Path]]:
    """
    合并扫描 data/sources 与 data/raw 下的教科书/讲义根目录。
    同一物理目录只出现一次（按 resolve 去重）。
    """
    seen: set[str] = set()
    merged: list[tuple[Literal["textbook", "lecture"], str, Path]] = []

    def add(kind: Literal["textbook", "lecture"], source_id: str, raw_dir: Path) -> None:
        if not raw_dir.is_dir():
            return
        key = str(raw_dir.resolve())
        if key in seen:
            return
        seen.add(key)
        merged.append((kind, source_id, raw_dir))

    for kind, sid, raw_dir in _discover_under_parent(data_dir / "sources", ("textbooks", "lectures")):
        add(kind, sid, raw_dir)

    # 用户自定义：data/raw/textbooks/<id>/raw 、data/raw/ppt/<id>/raw（讲义 PDF 池）
    for kind, sid, raw_dir in _discover_under_parent(data_dir / "raw", ("textbooks",)):
        add(kind, sid, raw_dir)

    ppt_base = data_dir / "raw" / "ppt"
    if ppt_base.is_dir():
        for d in sorted(ppt_base.glob("*")):
            if not d.is_dir() or d.name.startswith("."):
                continue
            raw = d / "raw"
            if raw.is_dir():
                add("lecture", d.name, raw)
            elif _iter_tracked_files(d):
                add("lecture", d.name, d)

    return merged


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "files": {}}
    if not isinstance(data, dict):
        return {"version": 1, "files": {}}
    data.setdefault("version", 1)
    data.setdefault("files", {})
    if not isinstance(data["files"], dict):
        data["files"] = {}
    return data


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


@dataclass
class RootDelta:
    kind: Literal["textbook", "lecture"]
    source_id: str
    raw_dir: Path
    new: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged_count: int = 0

    @property
    def has_changes(self) -> bool:
        return bool(self.new or self.modified or self.removed)

    def to_dict(self, repo_root: Path) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "source_id": self.source_id,
            "raw_dir": _rel_posix(self.raw_dir, repo_root),
            "new": self.new,
            "modified": self.modified,
            "removed": self.removed,
            "unchanged_count": self.unchanged_count,
            "has_changes": self.has_changes,
        }


def compare_root_to_state(
    repo_root: Path,
    kind: Literal["textbook", "lecture"],
    source_id: str,
    raw_dir: Path,
    state_files: dict[str, Any],
) -> RootDelta:
    delta = RootDelta(kind=kind, source_id=source_id, raw_dir=raw_dir)
    current: dict[str, dict[str, int]] = {}
    for fp in _iter_tracked_files(raw_dir):
        rel = _rel_posix(fp, repo_root)
        current[rel] = _fingerprint(fp)

    prefix = _rel_posix(raw_dir, repo_root).rstrip("/") + "/"
    for rel, finfo in current.items():
        old = state_files.get(rel)
        if old is None:
            delta.new.append(rel)
        elif isinstance(old, dict) and old.get("size") == finfo["size"] and old.get("mtime_ns") == finfo["mtime_ns"]:
            delta.unchanged_count += 1
        else:
            delta.modified.append(rel)

    for rel in state_files:
        if rel in current:
            continue
        if rel.startswith(prefix):
            delta.removed.append(rel)

    return delta


def scan_manual_sources(
    repo_root: Path,
    *,
    config: Config | None = None,
    state_path: Path | None = None,
) -> tuple[list[RootDelta], dict[str, Any]]:
    """
    对比磁盘与 source_state.json，返回各根目录 delta 与完整 state 副本（用于写回）。
    """
    cfg = config or get_config()
    sp = state_path or default_state_path(cfg)
    state = load_state(sp)
    sfiles: dict[str, Any] = state.get("files") or {}

    roots = discover_all_source_roots(cfg.data_dir)
    deltas: list[RootDelta] = []
    for kind, sid, raw_dir in roots:
        d = compare_root_to_state(repo_root, kind, sid, raw_dir, sfiles)
        deltas.append(d)
    return deltas, state


def build_state_from_disk(repo_root: Path, *, config: Config | None = None) -> dict[str, Any]:
    """当前磁盘全量指纹（用于 --mark-seen）。"""
    cfg = config or get_config()
    files: dict[str, dict[str, int]] = {}
    for _kind, _sid, raw_dir in discover_all_source_roots(cfg.data_dir):
        for fp in _iter_tracked_files(raw_dir):
            rel = _rel_posix(fp, repo_root)
            files[rel] = _fingerprint(fp)
    return {"version": 1, "files": files}



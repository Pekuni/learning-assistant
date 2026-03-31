"""
资料根目录登记库（SQLite）：记录「教科书 / 讲义池」等人工目录，便于查询与对账。

- 库文件：data/metadata/sources_registry.sqlite（相对 KNOWLEDGE_DATA_DIR）
- 与文件系统关系：sync 时扫描磁盘并更新 file_count；不替代文件，只作索引说明。
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from knowledge.config import Config, get_config
from knowledge.ingest.source_scan import _iter_tracked_files, discover_all_source_roots

REGISTRY_DB_NAME = "sources_registry.sqlite"


def registry_db_path(config: Optional[Config] = None) -> Path:
    cfg = config or get_config()
    p = cfg.data_dir / "metadata" / REGISTRY_DB_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def connect(config: Optional[Config] = None) -> sqlite3.Connection:
    path = registry_db_path(config)
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS data_source_roots (
            rel_path TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            source_id TEXT NOT NULL,
            title TEXT,
            notes TEXT,
            file_count INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dsr_kind ON data_source_roots(kind);
        CREATE INDEX IF NOT EXISTS idx_dsr_source_id ON data_source_roots(source_id);
        """
    )


def list_roots(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    cur = conn.execute(
        """SELECT rel_path, kind, source_id, title, notes, file_count, updated_at
           FROM data_source_roots ORDER BY kind, source_id, rel_path"""
    )
    return [dict(r) for r in cur.fetchall()]


def upsert_root(
    conn: sqlite3.Connection,
    *,
    rel_path: str,
    kind: str,
    source_id: str,
    title: Optional[str],
    notes: Optional[str],
    file_count: int,
    updated_at: float,
) -> None:
    conn.execute(
        """INSERT INTO data_source_roots (rel_path, kind, source_id, title, notes, file_count, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(rel_path) DO UPDATE SET
             kind = excluded.kind,
             source_id = excluded.source_id,
             title = COALESCE(excluded.title, data_source_roots.title),
             notes = COALESCE(excluded.notes, data_source_roots.notes),
             file_count = excluded.file_count,
             updated_at = excluded.updated_at""",
        (rel_path, kind, source_id, title, notes, file_count, updated_at),
    )


def sync_from_filesystem(repo_root: Path, *, config: Optional[Config] = None) -> int:
    """根据 discover_all_source_roots 扫描结果更新登记库，返回写入行数。"""
    cfg = config or get_config()
    conn = connect(cfg)
    try:
        init_schema(conn)
        now = time.time()
        n = 0
        repo_root = repo_root.resolve()
        for kind, source_id, raw_dir in discover_all_source_roots(cfg.data_dir):
            raw_dir = raw_dir.resolve()
            try:
                rel = raw_dir.relative_to(repo_root).as_posix()
            except ValueError:
                rel = str(raw_dir)
            fc = len(_iter_tracked_files(raw_dir))
            upsert_root(
                conn,
                rel_path=rel,
                kind=kind,
                source_id=source_id,
                title=None,
                notes=None,
                file_count=fc,
                updated_at=now,
            )
            n += 1
        return n
    finally:
        conn.close()


def add_manual(
    repo_root: Path,
    *,
    rel_path: str,
    kind: str,
    source_id: str,
    title: Optional[str] = None,
    notes: Optional[str] = None,
    config: Optional[Config] = None,
) -> None:
    """手工登记一行（路径可尚未存在）。"""
    cfg = config or get_config()
    conn = connect(cfg)
    init_schema(conn)
    abs_p = (repo_root / rel_path).resolve()
    fc = len(_iter_tracked_files(abs_p)) if abs_p.is_dir() else 0
    upsert_root(
        conn,
        rel_path=rel_path.replace("\\", "/"),
        kind=kind,
        source_id=source_id,
        title=title,
        notes=notes,
        file_count=fc,
        updated_at=time.time(),
    )
    conn.close()

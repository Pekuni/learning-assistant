"""
课程 SQLite：上传任务、问答埋点、教师备忘。
线程安全：短事务 + 锁（与 asyncio.to_thread 配合）。
"""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from nanobot.utils.runtime_paths import course_sqlite_path

_lock = threading.Lock()


def _db_path(repo_root: Path) -> Path:
    return course_sqlite_path(repo_root)


def connect(repo_root: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(_db_path(repo_root)),
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS material_jobs (
            id TEXT PRIMARY KEY,
            course_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            error TEXT,
            created_by TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            storage_path TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_material_jobs_course ON material_jobs(course_id);
        CREATE INDEX IF NOT EXISTS idx_material_jobs_status ON material_jobs(status);

        CREATE TABLE IF NOT EXISTS analytics_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id TEXT NOT NULL,
            ts REAL NOT NULL,
            user_id TEXT NOT NULL,
            event TEXT NOT NULL,
            session_key TEXT,
            message_len INTEGER NOT NULL,
            text_preview TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_analytics_course_ts ON analytics_events(course_id, ts);

        CREATE TABLE IF NOT EXISTS teacher_reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id TEXT NOT NULL,
            student_id TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual',
            resolved INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_reminders_course ON teacher_reminders(course_id, resolved);

        CREATE TABLE IF NOT EXISTS student_notices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id TEXT NOT NULL,
            student_id TEXT NOT NULL,
            category TEXT NOT NULL,
            summary TEXT NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'unread',
            session_key TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_notices_course_status
            ON student_notices(course_id, status, created_at DESC);

        CREATE TABLE IF NOT EXISTS teacher_stats_jobs (
            id TEXT PRIMARY KEY,
            course_id TEXT NOT NULL,
            teacher_id TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'class_overview',
            status TEXT NOT NULL,
            error TEXT,
            result_markdown TEXT,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_teacher_stats_jobs_teacher
            ON teacher_stats_jobs(course_id, teacher_id, created_at DESC);
        """
    )


# --- material jobs ---

def job_create(
    conn: sqlite3.Connection,
    *,
    course_id: str,
    filename: str,
    kind: str,
    created_by: str,
    storage_path: str,
    job_id: Optional[str] = None,
) -> str:
    jid = job_id if job_id else str(uuid.uuid4())
    now = time.time()
    with _lock:
        conn.execute(
            """INSERT INTO material_jobs
            (id, course_id, filename, kind, status, error, created_by, created_at, updated_at, storage_path)
            VALUES (?, ?, ?, ?, 'queued', NULL, ?, ?, ?, ?)""",
            (jid, course_id, filename, kind, created_by, now, now, storage_path),
        )
    return jid


def job_update_status(
    conn: sqlite3.Connection,
    job_id: str,
    status: str,
    error: Optional[str] = None,
) -> None:
    now = time.time()
    with _lock:
        conn.execute(
            "UPDATE material_jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            (status, error, now, job_id),
        )


def job_list(conn: sqlite3.Connection, course_id: str, limit: int = 50) -> list[dict[str, Any]]:
    with _lock:
        cur = conn.execute(
            """SELECT id, course_id, filename, kind, status, error, created_by, created_at, updated_at, storage_path
               FROM material_jobs WHERE course_id = ? ORDER BY created_at DESC LIMIT ?""",
            (course_id, limit),
        )
        rows = cur.fetchall()
    return [dict(r) for r in rows]


def job_get(conn: sqlite3.Connection, job_id: str) -> Optional[dict[str, Any]]:
    with _lock:
        cur = conn.execute("SELECT * FROM material_jobs WHERE id = ?", (job_id,))
        row = cur.fetchone()
    return dict(row) if row else None


def jobs_list_queued(conn: sqlite3.Connection, course_id: str) -> list[dict[str, Any]]:
    with _lock:
        cur = conn.execute(
            """SELECT * FROM material_jobs
               WHERE course_id = ? AND status = 'queued' ORDER BY created_at ASC""",
            (course_id,),
        )
        rows = cur.fetchall()
    return [dict(r) for r in rows]


# --- analytics ---

def analytics_insert(
    conn: sqlite3.Connection,
    *,
    course_id: str,
    user_id: str,
    event: str,
    session_key: Optional[str],
    message_len: int,
    text_preview: Optional[str],
) -> None:
    with _lock:
        conn.execute(
            """INSERT INTO analytics_events
            (course_id, ts, user_id, event, session_key, message_len, text_preview)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (course_id, time.time(), user_id, event, session_key, message_len, text_preview),
        )


def analytics_summary(conn: sqlite3.Connection, course_id: str) -> dict[str, Any]:
    with _lock:
        cur = conn.execute(
            """SELECT COUNT(*) AS n,
                      COUNT(DISTINCT user_id) AS active_users
               FROM analytics_events WHERE course_id = ?""",
            (course_id,),
        )
        row = cur.fetchone()
        n = int(row[0]) if row else 0
        active = int(row[1]) if row else 0

        cur = conn.execute(
            """SELECT date(ts, 'unixepoch', 'localtime') AS d, COUNT(*) AS c
               FROM analytics_events WHERE course_id = ?
               GROUP BY d ORDER BY d DESC LIMIT 14""",
            (course_id,),
        )
        by_day = [{"date": r[0], "count": r[1]} for r in cur.fetchall()]

        cur = conn.execute(
            """SELECT user_id, event, ts, message_len, text_preview, session_key
               FROM analytics_events WHERE course_id = ?
               ORDER BY ts DESC LIMIT 30""",
            (course_id,),
        )
        recent = [
            {
                "user_id": r[0],
                "event": r[1],
                "ts": r[2],
                "message_len": r[3],
                "text_preview": r[4],
                "session_key": r[5],
            }
            for r in cur.fetchall()
        ]

    return {
        "total_events": n,
        "active_users_all_time": active,
        "by_day": by_day,
        "recent": recent,
    }


def analytics_events_iter_csv(conn: sqlite3.Connection, course_id: str):
    with _lock:
        cur = conn.execute(
            """SELECT ts, user_id, event, session_key, message_len, text_preview
               FROM analytics_events WHERE course_id = ? ORDER BY ts ASC""",
            (course_id,),
        )
        rows = cur.fetchall()
    for r in rows:
        yield r


# --- reminders ---

def reminder_create(
    conn: sqlite3.Connection,
    *,
    course_id: str,
    student_id: str,
    body: str,
    source: str = "manual",
) -> int:
    now = time.time()
    with _lock:
        cur = conn.execute(
            """INSERT INTO teacher_reminders (course_id, student_id, body, created_at, source, resolved)
               VALUES (?, ?, ?, ?, ?, 0)""",
            (course_id, student_id, body, now, source),
        )
        return int(cur.lastrowid)


def reminder_list(
    conn: sqlite3.Connection,
    course_id: str,
    *,
    include_resolved: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    with _lock:
        if include_resolved:
            cur = conn.execute(
                """SELECT * FROM teacher_reminders WHERE course_id = ?
                   ORDER BY created_at DESC LIMIT ?""",
                (course_id, limit),
            )
        else:
            cur = conn.execute(
                """SELECT * FROM teacher_reminders WHERE course_id = ? AND resolved = 0
                   ORDER BY created_at DESC LIMIT ?""",
                (course_id, limit),
            )
        rows = cur.fetchall()
    return [dict(r) for r in rows]


def reminder_set_resolved(conn: sqlite3.Connection, reminder_id: int, resolved: bool) -> None:
    with _lock:
        conn.execute(
            "UPDATE teacher_reminders SET resolved = ? WHERE id = ?",
            (1 if resolved else 0, reminder_id),
        )


def reminder_delete(conn: sqlite3.Connection, reminder_id: int) -> None:
    with _lock:
        conn.execute("DELETE FROM teacher_reminders WHERE id = ?", (reminder_id,))


# --- teacher background stats jobs ---


def stats_job_create(
    conn: sqlite3.Connection,
    *,
    job_id: str,
    course_id: str,
    teacher_id: str,
    kind: str = "class_overview",
) -> None:
    now = time.time()
    with _lock:
        conn.execute(
            """INSERT INTO teacher_stats_jobs
               (id, course_id, teacher_id, kind, status, error, result_markdown, created_at, updated_at)
               VALUES (?, ?, ?, ?, 'queued', NULL, NULL, ?, ?)""",
            (job_id, course_id, teacher_id, kind, now, now),
        )


def stats_job_update(
    conn: sqlite3.Connection,
    job_id: str,
    *,
    status: str,
    error: Optional[str] = None,
    result_markdown: Optional[str] = None,
) -> None:
    now = time.time()
    with _lock:
        if result_markdown is not None:
            conn.execute(
                """UPDATE teacher_stats_jobs SET status = ?, error = ?, result_markdown = ?, updated_at = ?
                   WHERE id = ?""",
                (status, error, result_markdown, now, job_id),
            )
        else:
            conn.execute(
                """UPDATE teacher_stats_jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?""",
                (status, error, now, job_id),
            )


def stats_job_get(conn: sqlite3.Connection, job_id: str) -> Optional[dict[str, Any]]:
    with _lock:
        cur = conn.execute("SELECT * FROM teacher_stats_jobs WHERE id = ?", (job_id,))
        row = cur.fetchone()
    return dict(row) if row else None


def stats_job_list(
    conn: sqlite3.Connection,
    course_id: str,
    teacher_id: str,
    *,
    limit: int = 30,
) -> list[dict[str, Any]]:
    with _lock:
        cur = conn.execute(
            """SELECT id, course_id, teacher_id, kind, status, error,
                      length(result_markdown) AS result_chars,
                      created_at, updated_at
               FROM teacher_stats_jobs WHERE course_id = ? AND teacher_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (course_id, teacher_id, limit),
        )
        rows = cur.fetchall()
    return [dict(r) for r in rows]

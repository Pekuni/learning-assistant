"""SQLite helpers for student → teacher inbox (shared with web_app.course_db schema init)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

import threading

_lock = threading.Lock()

_CATEGORY_LABEL = {
    "leave": "请假",
    "attendance": "考勤/打卡",
    "academic": "教务",
    "unresolved": "未解决/需介入",
    "message": "留言",
    "other": "其他",
}


def init_notices_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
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
        """
    )


def notice_insert(
    conn: sqlite3.Connection,
    *,
    course_id: str,
    student_id: str,
    category: str,
    summary: str,
    detail: str,
    session_key: str | None,
) -> int:
    now = time.time()
    with _lock:
        cur = conn.execute(
            """INSERT INTO student_notices
               (course_id, student_id, category, summary, detail, status, session_key, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 'unread', ?, ?, ?)""",
            (course_id, student_id, category, summary, detail, session_key, now, now),
        )
        return int(cur.lastrowid)


def notice_list(
    conn: sqlite3.Connection,
    course_id: str,
    *,
    unread_only: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    with _lock:
        if unread_only:
            cur = conn.execute(
                """SELECT id, course_id, student_id, category, summary, detail, status, session_key, created_at, updated_at
                   FROM student_notices WHERE course_id = ? AND status = 'unread'
                   ORDER BY created_at DESC LIMIT ?""",
                (course_id, limit),
            )
        else:
            cur = conn.execute(
                """SELECT id, course_id, student_id, category, summary, detail, status, session_key, created_at, updated_at
                   FROM student_notices WHERE course_id = ?
                   ORDER BY
                     CASE status WHEN 'unread' THEN 0 WHEN 'read' THEN 1 ELSE 2 END,
                     created_at DESC
                   LIMIT ?""",
                (course_id, limit),
            )
        rows = cur.fetchall()
    return [dict(r) for r in rows]


def notice_get(conn: sqlite3.Connection, notice_id: int, course_id: str) -> dict[str, Any] | None:
    with _lock:
        cur = conn.execute(
            """SELECT id, course_id, student_id, category, summary, detail, status, session_key, created_at, updated_at
               FROM student_notices WHERE id = ? AND course_id = ?""",
            (notice_id, course_id),
        )
        row = cur.fetchone()
    return dict(row) if row else None


def notice_update_status(conn: sqlite3.Connection, notice_id: int, course_id: str, status: str) -> int:
    now = time.time()
    with _lock:
        cur = conn.execute(
            """UPDATE student_notices SET status = ?, updated_at = ?
               WHERE id = ? AND course_id = ?""",
            (status, now, notice_id, course_id),
        )
        return cur.rowcount


def notice_count_unread(conn: sqlite3.Connection, course_id: str) -> int:
    with _lock:
        cur = conn.execute(
            "SELECT COUNT(*) FROM student_notices WHERE course_id = ? AND status = 'unread'",
            (course_id,),
        )
        row = cur.fetchone()
        return int(row[0]) if row else 0


def rewrite_teacher_inbox_markdown(
    conn: sqlite3.Connection, course_id: str, repo_root: Path
) -> Path:
    """写入 TEACHER_INBOX.md（默认 data/course/；见 TEACHER_INBOX_MARKDOWN / DEFAULT_TEACHER_ID）。"""
    from nanobot.utils.runtime_paths import teacher_inbox_markdown_path

    out = teacher_inbox_markdown_path(repo_root)
    out.parent.mkdir(parents=True, exist_ok=True)

    unread = notice_list(conn, course_id, unread_only=True, limit=200)
    recent_done = notice_list(conn, course_id, unread_only=False, limit=80)
    recent_done = [r for r in recent_done if r["status"] != "unread"][:25]
    n_unread = notice_count_unread(conn, course_id)
    now_s = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())

    lines: list[str] = [
        "# 教师待办收件箱（学生提交）",
        "",
        f"- **未读条数**：{n_unread}",
        f"- **自动生成时间**：{now_s}",
        "- 数据库表：`student_notices`（课程 SQLite，默认 `data/course/rl_assistant.sqlite`，可用 `COURSE_SQLITE_PATH` 覆盖）",
        "- 教师可在 **工作台** 标记已读，或使用助教工具 `list_teacher_inbox` / `update_teacher_inbox_item`。",
        "",
        "## 未读",
        "",
    ]

    if not unread:
        lines.append("（暂无未读）")
        lines.append("")
    else:
        for r in unread:
            lab = _CATEGORY_LABEL.get(r["category"], r["category"])
            lines.append(f"### [#{r['id']}] [{lab}] 学号 {r['student_id']}")
            lines.append(f"- **摘要**：{r['summary']}")
            lines.append(f"- **详情**：{r['detail']}")
            lines.append("")

    lines.extend(["---", "", "## 最近已处理（参考）", ""])
    if not recent_done:
        lines.append("（无）")
    else:
        for r in recent_done:
            lab = _CATEGORY_LABEL.get(r["category"], r["category"])
            lines.append(
                f"- [#{r['id']}] [{lab}] {r['student_id']} · {r['status']} · {r['summary'][:80]}"
            )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out

"""按环境变量解析教师 workspace 下的运行时文件路径（与 web_app 共用约定）。"""

from __future__ import annotations

import os
from pathlib import Path


def course_sqlite_path(repo_root: Path) -> Path:
    """课程库 SQLite：默认 data/course/rl_assistant.sqlite；可用 COURSE_SQLITE_PATH 覆盖。"""
    env = os.getenv("COURSE_SQLITE_PATH", "").strip()
    if env:
        p = Path(env)
        if not p.is_absolute():
            p = repo_root / p
    else:
        p = repo_root / "data" / "course" / "rl_assistant.sqlite"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _teacher_workspace_dir() -> Path | None:
    tid = os.getenv("DEFAULT_TEACHER_ID", "").strip()
    if not tid:
        return None
    try:
        from nanobot.utils.helpers import get_data_path

        p = get_data_path() / "workspace" / "memory" / "teachers" / tid
        p.mkdir(parents=True, exist_ok=True)
        return p
    except Exception:
        return None


def teacher_inbox_markdown_path(repo_root: Path) -> Path:
    override = os.getenv("TEACHER_INBOX_MARKDOWN", "").strip()
    if override:
        return Path(override)
    d = _teacher_workspace_dir()
    if d is not None:
        return d / "TEACHER_INBOX.md"
    return repo_root / "data" / "course" / "TEACHER_INBOX.md"


def internal_ux_signals_jsonl_path(repo_root: Path, filename: str = "internal_ux_signals.jsonl") -> Path:
    d = _teacher_workspace_dir()
    if d is not None:
        sub = d / "course"
        sub.mkdir(parents=True, exist_ok=True)
        return sub / filename
    return repo_root / "data" / "course" / filename


def default_rag_evaluation_report_path(data_dir: Path) -> Path:
    """评测报告默认路径：设 DEFAULT_TEACHER_ID 时写入该教师 workspace/reports/。"""
    if _teacher_workspace_dir() is not None:
        try:
            from nanobot.utils.helpers import get_data_path

            tid = os.getenv("DEFAULT_TEACHER_ID", "").strip()
            p = get_data_path() / "workspace" / "memory" / "teachers" / tid / "reports"
            p.mkdir(parents=True, exist_ok=True)
            return p / "evaluation_report.txt"
        except Exception:
            pass
    return data_dir / "evaluation_report.txt"

"""学生 → 教师收件箱：请假、留言、未解决问题等；教师查询与标记已读。"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from nanobot.agent.tool_request_context import tool_request_context_get
from nanobot.agent.tools.base import Tool
from nanobot.utils.helpers import get_data_path
from nanobot.utils.runtime_paths import course_sqlite_path, teacher_inbox_markdown_path

COURSE_ID = os.environ.get("COURSE_ID", "rl")

_VALID_CATEGORIES = frozenset(
    {"leave", "attendance", "academic", "unresolved", "message", "other"}
)
_VALID_STATUS = frozenset({"unread", "read", "done", "archived"})


def _repo_root() -> Path:
    return Path.cwd().resolve()


def _db_connect() -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(course_sqlite_path(_repo_root())),
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    return conn


def _student_display_name(student_id: str) -> str:
    users_file = get_data_path() / "students" / "users.jsonl"
    if not users_file.is_file():
        return student_id
    for line in users_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            if str(rec.get("id", "")) == student_id:
                return str(rec.get("name", student_id))
        except Exception:
            pass
    return student_id


class SubmitToTeacherInboxTool(Tool):
    """学生将请假、留言、未解决问题等提交给教师收件箱（写入数据库并更新 TEACHER_INBOX.md）。"""

    @property
    def name(self) -> str:
        return "submit_to_teacher_inbox"

    @property
    def description(self) -> str:
        return (
            "将需要老师处理的事项写入教师收件箱：请假、教务咨询、对助教回答仍不理解、给老师的留言等。"
            "仅学生账号可调用；提交后告知学生「已转达老师，请留意课程通知」之类，勿编造老师已回复。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "leave=请假, attendance=考勤/打卡/迟到等, academic=其他教务, unresolved=仍未解决/需老师介入, message=留言, other=其他",
                    "enum": ["leave", "attendance", "academic", "unresolved", "message", "other"],
                },
                "summary": {
                    "type": "string",
                    "description": "一句话标题，便于教师扫一眼",
                },
                "detail": {
                    "type": "string",
                    "description": "完整说明：时间、原因、课程班、希望老师做什么等",
                },
            },
            "required": ["category", "summary", "detail"],
        }

    async def execute(self, category: str, summary: str, detail: str, **_: Any) -> str:
        ctx = tool_request_context_get() or {}
        uid = ctx.get("user_id")
        role = ctx.get("user_role", "unknown")
        sk = ctx.get("session_key")

        if role == "teacher":
            return json.dumps({"ok": False, "error": "教师账号请用 list_teacher_inbox 查看收件箱，勿使用本工具提交。"}, ensure_ascii=False)
        if not uid:
            return json.dumps({"ok": False, "error": "无法识别用户身份，请登录后再试。"}, ensure_ascii=False)

        cat = (category or "").strip().lower()
        if cat not in _VALID_CATEGORIES:
            return json.dumps({"ok": False, "error": f"无效 category，应为: {sorted(_VALID_CATEGORIES)}"}, ensure_ascii=False)

        summary = (summary or "").strip()
        detail = (detail or "").strip()
        if not summary or not detail:
            return json.dumps({"ok": False, "error": "summary 与 detail 不能为空。"}, ensure_ascii=False)

        from nanobot.agent.tools.teacher_inbox_db import (
            init_notices_schema,
            notice_insert,
            rewrite_teacher_inbox_markdown,
        )

        try:
            conn = _db_connect()
            init_notices_schema(conn)
            nid = notice_insert(
                conn,
                course_id=COURSE_ID,
                student_id=str(uid),
                category=cat,
                summary=summary[:500],
                detail=detail[:8000],
                session_key=str(sk) if sk else None,
            )
            rewrite_teacher_inbox_markdown(conn, COURSE_ID, _repo_root())
            conn.close()
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

        return json.dumps(
            {
                "ok": True,
                "notice_id": nid,
                "message": "已记入教师待办收件箱，老师可在工作台查看或通过助教查询。",
            },
            ensure_ascii=False,
        )


class ListTeacherInboxTool(Tool):
    """教师列出学生提交到收件箱的事项（未读优先）。"""

    @property
    def name(self) -> str:
        return "list_teacher_inbox"

    @property
    def description(self) -> str:
        return (
            "列出学生提交的请假、留言、教务与未解决问题等待办。"
            "可筛选 unread_only；返回 id、学号、姓名、类别、摘要、状态、时间。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "unread_only": {
                    "type": "boolean",
                    "description": "为 true 时仅返回未读",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多条数，默认 30",
                },
            },
            "required": [],
        }

    async def execute(self, unread_only: bool = False, limit: int = 30, **_: Any) -> str:
        ctx = tool_request_context_get() or {}
        if ctx.get("user_role") != "teacher":
            return json.dumps({"ok": False, "error": "仅教师可使用此工具。"}, ensure_ascii=False)

        lim = max(1, min(int(limit or 30), 100))
        from nanobot.agent.tools.teacher_inbox_db import init_notices_schema, notice_list

        try:
            conn = _db_connect()
            init_notices_schema(conn)
            rows = notice_list(conn, COURSE_ID, unread_only=unread_only, limit=lim)
            conn.close()
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

        out = []
        for r in rows:
            sid = r["student_id"]
            out.append(
                {
                    "id": r["id"],
                    "student_id": sid,
                    "student_name": _student_display_name(sid),
                    "category": r["category"],
                    "summary": r["summary"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                }
            )
        unread_n = sum(1 for x in out if x["status"] == "unread")
        hint_path = str(teacher_inbox_markdown_path(_repo_root()))
        return json.dumps(
            {"ok": True, "items": out, "unread_in_batch": unread_n, "hint": f"可用 read_file 查看 {hint_path}"},
            ensure_ascii=False,
        )


class UpdateTeacherInboxItemTool(Tool):
    """教师将收件箱条目标为已读/已处理/归档。"""

    @property
    def name(self) -> str:
        return "update_teacher_inbox_item"

    @property
    def description(self) -> str:
        return "更新学生提交事项的 status：read（已读）、done（已处理）、archived（归档）；unread 可用于重新标未读。"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "notice_id": {"type": "integer", "description": "条目 id（list_teacher_inbox 返回）"},
                "status": {
                    "type": "string",
                    "enum": ["unread", "read", "done", "archived"],
                },
            },
            "required": ["notice_id", "status"],
        }

    async def execute(self, notice_id: int, status: str, **_: Any) -> str:
        ctx = tool_request_context_get() or {}
        if ctx.get("user_role") != "teacher":
            return json.dumps({"ok": False, "error": "仅教师可更新收件箱。"}, ensure_ascii=False)

        st = (status or "").strip().lower()
        if st not in _VALID_STATUS:
            return json.dumps({"ok": False, "error": "无效 status"}, ensure_ascii=False)

        from nanobot.agent.tools.teacher_inbox_db import (
            init_notices_schema,
            notice_update_status,
            rewrite_teacher_inbox_markdown,
        )

        try:
            conn = _db_connect()
            init_notices_schema(conn)
            n = notice_update_status(conn, int(notice_id), COURSE_ID, st)
            rewrite_teacher_inbox_markdown(conn, COURSE_ID, _repo_root())
            conn.close()
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

        if n == 0:
            return json.dumps({"ok": False, "error": "未找到该 id 或课程不匹配"}, ensure_ascii=False)
        return json.dumps({"ok": True, "notice_id": notice_id, "status": st}, ensure_ascii=False)

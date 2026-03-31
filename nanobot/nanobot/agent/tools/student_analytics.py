"""Teacher-only tools: student analytics for the course instructor."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from nanobot.agent.tools.base import Tool
from nanobot.utils.helpers import get_data_path


def _iter_student_session_jsonl(data_path: Path, student_id: str):
    """新分区 sessions/web/students/{id}/*.jsonl + 旧扁平 sessions/*.jsonl（文件名含学号）。"""
    sessions_dir = data_path / "sessions"
    if not sessions_dir.is_dir():
        return
    partitioned = sessions_dir / "web" / "students" / student_id
    if partitioned.is_dir():
        for f in sorted(partitioned.glob("*.jsonl")):
            yield f
    for f in sessions_dir.glob("*.jsonl"):
        fname = f.stem.replace("_", ":")
        if student_id not in fname:
            continue
        yield f


def _load_users() -> list[dict]:
    users_file = get_data_path() / "students" / "users.jsonl"
    if not users_file.exists():
        return []
    results = []
    for line in users_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            results.append(json.loads(line))
        except Exception:
            pass
    return results


def _get_session_last_active(student_id: str) -> str | None:
    """Return ISO timestamp of the most recent message in any session for this student."""
    data_path = get_data_path()
    latest = None
    for f in _iter_student_session_jsonl(data_path, student_id):
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
            for line in reversed(lines):
                rec = json.loads(line.strip())
                ts = rec.get("timestamp")
                if ts:
                    if latest is None or ts > latest:
                        latest = ts
                    break
        except Exception:
            pass
    return latest


def summarize_student_sessions(
    student_id: str, *, nanobot_root: Path | None = None
) -> dict[str, Any]:
    """统计学生在 `.nanobot/sessions` 下的 jsonl 文件数与消息行数（与 MEMORY.md 是否整合无关）。"""
    root = nanobot_root if nanobot_root is not None else get_data_path()
    n_files = 0
    n_lines = 0
    names: list[str] = []
    for f in _iter_student_session_jsonl(root, student_id):
        n_files += 1
        names.append(f.name)
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    json.loads(line)
                    n_lines += 1
                except Exception:
                    pass
        except Exception:
            pass
    return {
        "session_file_count": n_files,
        "session_message_lines": n_lines,
        "session_file_names": names[:12],
    }


class ListStudentsTool(Tool):
    """List all registered students with their last active time."""

    @property
    def name(self) -> str:
        return "list_students"

    @property
    def description(self) -> str:
        return "列出所有注册学生，包括学号、姓名、班级和最后活跃时间。帮助老师快速了解谁在使用助教、谁长期未互动。"

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, **_: Any) -> str:
        users = _load_users()
        students = [u for u in users if u.get("role", "student") == "student"]
        if not students:
            return json.dumps({"students": [], "total": 0}, ensure_ascii=False)

        result = []
        for s in students:
            sid = str(s["id"])
            last_active = _get_session_last_active(sid)
            result.append({
                "student_id": sid,
                "name": s.get("name", sid),
                "class": s.get("class", ""),
                "last_active": last_active or "从未互动",
            })

        result.sort(key=lambda x: x["last_active"] if x["last_active"] != "从未互动" else "", reverse=True)
        return json.dumps({"students": result, "total": len(result)}, ensure_ascii=False)


class StudentDetailTool(Tool):
    """Get detailed learning profile and recent conversations for a specific student."""

    @property
    def name(self) -> str:
        return "student_detail"

    @property
    def description(self) -> str:
        return (
            "查看某个学生的详细学情：学生档案(USER.md)、长期记忆(MEMORY.md)、"
            "历史摘要(HISTORY.md)以及最近的对话消息。需要提供学生学号。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "学生学号，如 2026001",
                },
                "recent_messages": {
                    "type": "integer",
                    "description": "获取最近 N 条对话消息（默认 20）",
                    "minimum": 1,
                    "maximum": 100,
                },
            },
            "required": ["student_id"],
        }

    async def execute(self, student_id: str, recent_messages: int = 20, **_: Any) -> str:
        data_path = get_data_path()
        workspace = data_path / "workspace"
        student_dir = workspace / "memory" / "students" / student_id

        # Basic info from users.jsonl
        users = _load_users()
        user_info = None
        for u in users:
            if str(u.get("id", "")) == student_id:
                user_info = {"name": u.get("name"), "class": u.get("class")}
                break

        result: dict[str, Any] = {
            "student_id": student_id,
            "info": user_info or {"name": "未知", "class": "未知"},
        }

        # USER.md (profile)
        profile_file = student_dir / "USER.md"
        if profile_file.exists():
            result["profile"] = profile_file.read_text(encoding="utf-8").strip()
        else:
            result["profile"] = "（尚未创建学生档案）"

        # MEMORY.md (long-term memory)
        memory_file = student_dir / "MEMORY.md"
        if memory_file.exists():
            result["memory"] = memory_file.read_text(encoding="utf-8").strip()
        else:
            result["memory"] = "（暂无长期记忆）"

        # HISTORY.md (conversation history log)
        history_file = student_dir / "HISTORY.md"
        if history_file.exists():
            content = history_file.read_text(encoding="utf-8").strip()
            result["history"] = content[-3000:] if len(content) > 3000 else content
        else:
            result["history"] = "（暂无历史记录）"

        # Recent session messages（分区目录 + 旧扁平）
        recent = []
        for f in _iter_student_session_jsonl(data_path, student_id):
            try:
                lines = f.read_text(encoding="utf-8").splitlines()
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    if rec.get("content"):
                        recent.append({
                            "role": rec.get("role", "?"),
                            "content": rec["content"][:300],
                            "timestamp": rec.get("timestamp", ""),
                        })
            except Exception:
                pass

        recent.sort(key=lambda x: x.get("timestamp", ""))
        result["recent_messages"] = recent[-recent_messages:]
        result["total_messages_in_session"] = len(recent)

        return json.dumps(result, ensure_ascii=False)


class ClassOverviewTool(Tool):
    """Generate a class-wide learning overview from all students' memory data."""

    @property
    def name(self) -> str:
        return "class_overview"

    @property
    def description(self) -> str:
        return (
            "生成全班学情概览：汇总所有学生的长期记忆(MEMORY.md)和档案(USER.md)数据，"
            "帮助老师了解全班整体学习状况、共性问题和个体差异。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, **_: Any) -> str:
        data_path = get_data_path()
        workspace = data_path / "workspace"
        students_dir = workspace / "memory" / "students"

        users = _load_users()
        student_map = {}
        for u in users:
            if u.get("role", "student") == "student":
                student_map[str(u["id"])] = u

        summaries = []
        if students_dir.exists():
            for sid_dir in sorted(students_dir.iterdir()):
                if not sid_dir.is_dir():
                    continue
                sid = sid_dir.name
                user = student_map.get(sid, {})
                name = user.get("name", sid)

                entry: dict[str, Any] = {
                    "student_id": sid,
                    "name": name,
                    "class": user.get("class", ""),
                }

                memory_file = sid_dir / "MEMORY.md"
                if memory_file.exists():
                    content = memory_file.read_text(encoding="utf-8").strip()
                    entry["memory"] = content[:1500] if content else "（空）"
                else:
                    entry["memory"] = "（暂无记忆）"

                last_active = _get_session_last_active(sid)
                entry["last_active"] = last_active or "从未互动"

                summaries.append(entry)

        # Also list students with no memory directory yet
        for sid, user in student_map.items():
            if not any(s["student_id"] == sid for s in summaries):
                summaries.append({
                    "student_id": sid,
                    "name": user.get("name", sid),
                    "class": user.get("class", ""),
                    "memory": "（尚未使用助教）",
                    "last_active": "从未互动",
                })

        return json.dumps({
            "total_students": len(summaries),
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "students": summaries,
        }, ensure_ascii=False)

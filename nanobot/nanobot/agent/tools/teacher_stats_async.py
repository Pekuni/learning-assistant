"""教师后台学情统计：提交异步任务 + 查询结果（与 web_app 共用 SQLite）。"""

from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from nanobot.agent.tool_request_context import tool_request_context_get
from nanobot.agent.tools.base import Tool

COURSE_ID = os.environ.get("COURSE_ID", "rl")


class StartBackgroundStatsJobTool(Tool):
    """提交后台统计任务（不阻塞当前对话），完成后可查询或在工作台查看。"""

    @property
    def name(self) -> str:
        return "start_background_stats_job"

    @property
    def description(self) -> str:
        return (
            "当教师需要「全班学情 + 提问埋点」等综合报表且数据量大、不想卡住当前对话时，"
            "提交后台任务。返回 job_id；完成后用 get_background_stats_job 取结果，"
            "或到 Web 教师工作台「统计任务」查看。任务会合并 class_overview 与课程埋点摘要。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "description": "任务类型，目前仅支持 class_overview",
                    "default": "class_overview",
                },
            },
            "required": [],
        }

    async def execute(self, kind: str = "class_overview", **_: Any) -> str:
        ctx = tool_request_context_get() or {}
        if ctx.get("user_role") != "teacher":
            return json.dumps(
                {"ok": False, "error": "仅教师可提交后台统计任务。"}, ensure_ascii=False
            )
        tid = ctx.get("user_id")
        if not tid:
            return json.dumps({"ok": False, "error": "无法识别教师账号。"}, ensure_ascii=False)

        k = (kind or "class_overview").strip() or "class_overview"
        job_id = str(uuid.uuid4())
        repo = Path.cwd().resolve()

        try:
            from web_app import course_db
        except ImportError as e:
            return json.dumps(
                {"ok": False, "error": f"未加载 web_app 模块（需在项目根运行）: {e}"},
                ensure_ascii=False,
            )

        conn = course_db.connect(repo)
        course_db.init_schema(conn)
        try:
            course_db.stats_job_create(
                conn,
                job_id=job_id,
                course_id=COURSE_ID,
                teacher_id=str(tid),
                kind=k,
            )
        finally:
            conn.close()

        try:
            from web_app.teacher_stats_jobs import run_teacher_stats_job
        except ImportError as e:
            return json.dumps(
                {"ok": False, "error": f"无法加载统计任务执行器: {e}"}, ensure_ascii=False
            )

        threading.Thread(
            target=run_teacher_stats_job,
            args=(job_id, repo, COURSE_ID),
            daemon=True,
        ).start()

        return json.dumps(
            {
                "ok": True,
                "job_id": job_id,
                "kind": k,
                "message": (
                    "已提交后台统计任务。"
                    "完成后会在 memory/teachers/您的工号/STATS_NOTIFICATIONS.md 追加提示；"
                    "请稍后使用 get_background_stats_job 读取结果，或打开教师工作台「统计任务」。"
                ),
            },
            ensure_ascii=False,
        )


class GetBackgroundStatsJobTool(Tool):
    """按 job_id 查询后台统计任务状态与报告正文。"""

    @property
    def name(self) -> str:
        return "get_background_stats_job"

    @property
    def description(self) -> str:
        return "查询 start_background_stats_job 返回的任务：status 为 done 时含 result_markdown（全文可能较长，可分页查看工作台）。"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "description": "任务 UUID"},
                "max_chars": {
                    "type": "integer",
                    "description": "result 最大返回字符数，默认 32000",
                    "default": 32000,
                },
            },
            "required": ["job_id"],
        }

    async def execute(self, job_id: str, max_chars: int = 32000, **_: Any) -> str:
        ctx = tool_request_context_get() or {}
        if ctx.get("user_role") != "teacher":
            return json.dumps({"ok": False, "error": "仅教师可查询。"}, ensure_ascii=False)
        tid = ctx.get("user_id")
        if not tid:
            return json.dumps({"ok": False, "error": "无法识别教师账号。"}, ensure_ascii=False)

        try:
            from web_app import course_db
        except ImportError as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

        jid = (job_id or "").strip()
        mc = max(4000, min(int(max_chars or 32000), 200_000))

        conn = course_db.connect(Path.cwd().resolve())
        course_db.init_schema(conn)
        try:
            row = course_db.stats_job_get(conn, jid)
        finally:
            conn.close()

        if not row or str(row.get("teacher_id")) != str(tid):
            return json.dumps(
                {"ok": False, "error": "任务不存在或无权查看。"}, ensure_ascii=False
            )

        status = row.get("status", "")
        out: dict[str, Any] = {
            "ok": True,
            "job_id": jid,
            "status": status,
            "kind": row.get("kind"),
            "updated_at": row.get("updated_at"),
        }
        if status == "done":
            md = row.get("result_markdown") or ""
            out["result_markdown"] = md[:mc]
            if len(md) > mc:
                out["truncated"] = True
                out["total_chars"] = len(md)
        elif status == "error":
            out["error"] = row.get("error")
        else:
            out["hint"] = "任务排队或运行中，请稍后重试。"
        return json.dumps(out, ensure_ascii=False)

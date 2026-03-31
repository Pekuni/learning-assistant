"""
教师后台学情统计任务：在独立线程中跑全班概览 + 埋点摘要，写入 SQLite，并追加教师通知文件。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

logger = logging.getLogger("web_app.teacher_stats_jobs")


def _class_overview_json_sync() -> str:
    from nanobot.agent.tools.student_analytics import ClassOverviewTool

    async def _run() -> str:
        return await ClassOverviewTool().execute()

    return asyncio.run(_run())


def build_stats_report_markdown(repo_root: Path, course_id: str, overview_json: str) -> str:
    """将 class_overview JSON 与 analytics_summary 合并为 Markdown。"""
    from web_app import course_db
    from nanobot.agent.tools.student_analytics import summarize_student_sessions

    data = json.loads(overview_json)
    nanobot_root = repo_root / ".nanobot"
    lines: list[str] = [
        "# 全班学情统计报表（后台任务）",
        "",
        f"- **生成时间**：{data.get('generated_at', '')}",
        f"- **学生数**：{data.get('total_students', 0)}",
        "",
        "> **数据说明（三块来源不同）**",
        "> 1. **会话 / 最后活跃**：扫描 `.nanobot/sessions/` 下该学生的 `*.jsonl`（含 `web/students/{学号}/` 与旧扁平文件）。",
        "> 2. **长期记忆正文**：读 `workspace/memory/students/{学号}/MEMORY.md`，仅在有**自动整合**写入后才有内容；轮次不足阈值时常显示「暂无记忆」。",
        "> 3. **提问埋点**：来自 SQLite `analytics_events`，仅当学生通过 Web 的 `/api/chat`、`/api/chat/stream`、`/api/lecture-chat` 发消息时写入。若始终为 0，请确认是否走了上述接口、以及 `data/course/rl_assistant.sqlite` 是否为当前运行环境使用的库。",
        "",
        "## 各生长期记忆摘要（MEMORY.md）",
        "",
    ]
    for s in data.get("students", []):
        sid = s.get("student_id", "")
        name = s.get("name", sid)
        cls = s.get("class", "")
        lines.append(f"### {name}（{sid}）· {cls}")
        lines.append(f"- 最后活跃（来自 session 文件）：{s.get('last_active', '')}")
        try:
            sess = summarize_student_sessions(sid, nanobot_root=nanobot_root)
            lines.append(
                f"- **会话文件数**：{sess['session_file_count']}；"
                f"**jsonl 消息行数**：{sess['session_message_lines']}"
            )
            if sess.get("session_file_names"):
                shown = "`, `".join(sess["session_file_names"][:6])
                lines.append(f"- 会话文件（节选）：`{shown}`")
        except Exception as ex:
            lines.append(f"- （会话统计失败：{ex}）")
        lines.append("")
        mem = (s.get("memory") or "").strip()
        if len(mem) > 2500:
            mem = mem[:2500] + "\n\n…（已截断）"
        lines.append(mem or "（暂无记忆）")
        lines.append("")

    conn = course_db.connect(repo_root)
    course_db.init_schema(conn)
    try:
        sm = course_db.analytics_summary(conn, course_id)
    finally:
        conn.close()

    lines.extend(["---", "", "## 提问埋点（课程级）", ""])
    lines.append(
        f"- 累计事件：**{sm.get('total_events', 0)}**；参与学号数：**{sm.get('active_users_all_time', 0)}**"
    )
    lines.append("")
    lines.append("| 日期 | 次数 |")
    lines.append("|------|------|")
    for d in sm.get("by_day", [])[:14]:
        lines.append(f"| {d.get('date', '')} | {d.get('count', 0)} |")
    lines.append("")
    lines.append("### 最近 30 条埋点摘要")
    lines.append("")
    for r in sm.get("recent", [])[:30]:
        ts = r.get("ts")
        try:
            tss = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts))) if ts else ""
        except Exception:
            tss = str(ts)
        prev = (r.get("text_preview") or "").replace("\n", " ")[:120]
        lines.append(
            f"- `{tss}` **{r.get('user_id', '')}** [{r.get('event', '')}] {prev}"
        )
    lines.append("")
    if int(sm.get("total_events") or 0) == 0:
        lines.extend(
            [
                "> **提示**：埋点条数为 0 时，常见原因包括：尚未通过本 Web 应用发聊天、使用了其它入口（如仅 CLI/飞书且未写同一库）、或数据库文件路径与当前服务不一致。",
                "",
            ]
        )
    return "\n".join(lines)


def _append_teacher_notification(teacher_id: str, job_id: str) -> None:
    try:
        from nanobot.utils.helpers import get_data_path

        d = get_data_path() / "workspace" / "memory" / "teachers" / str(teacher_id)
        d.mkdir(parents=True, exist_ok=True)
        p = d / "STATS_NOTIFICATIONS.md"
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        block = (
            f"\n## {stamp} 后台统计已完成\n\n"
            f"- 任务 ID：`{job_id}`\n"
            f"- 在 **教师工作台 → 统计任务** 查看全文，或在对话中使用工具 `get_background_stats_job`。\n"
        )
        with open(p, "a", encoding="utf-8") as f:
            f.write(block)
    except Exception as e:
        logger.warning("append STATS_NOTIFICATIONS.md failed: %s", e)


def run_teacher_stats_job(job_id: str, repo_root: Path, course_id: str) -> None:
    from web_app import course_db

    conn = course_db.connect(repo_root)
    course_db.init_schema(conn)
    try:
        row = course_db.stats_job_get(conn, job_id)
        if not row:
            logger.error("teacher stats job not found: %s", job_id)
            return
        teacher_id = str(row["teacher_id"])
        course_db.stats_job_update(conn, job_id, status="running")
    finally:
        conn.close()

    try:
        overview_json = _class_overview_json_sync()
        md = build_stats_report_markdown(repo_root, course_id, overview_json)
    except Exception as e:
        logger.exception("teacher stats job %s", job_id)
        conn = course_db.connect(repo_root)
        course_db.init_schema(conn)
        try:
            course_db.stats_job_update(conn, job_id, status="error", error=str(e)[:4000])
        finally:
            conn.close()
        return

    conn = course_db.connect(repo_root)
    course_db.init_schema(conn)
    try:
        course_db.stats_job_update(
            conn,
            job_id,
            status="done",
            error=None,
            result_markdown=md[:500_000],
        )
    finally:
        conn.close()

    if teacher_id:
        _append_teacher_notification(teacher_id, job_id)

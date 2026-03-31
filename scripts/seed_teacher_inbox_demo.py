"""
向 student_notices 写入几条演示数据，便于本地看教师工作台「学生收件箱」。

用法（在项目根目录）:
  python scripts/seed_teacher_inbox_demo.py

依赖：已存在 data/course/rl_assistant.sqlite（启动过一次 web 即可）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "nanobot"))

from web_app.course_constants import COURSE_ID  # noqa: E402


def main() -> None:
    import sqlite3

    from nanobot.agent.tools.teacher_inbox_db import (
        init_notices_schema,
        notice_insert,
        rewrite_teacher_inbox_markdown,
    )

    db = ROOT / "data" / "course" / "rl_assistant.sqlite"
    if not db.is_file():
        print("请先启动一次 web 以创建数据库:", db)
        sys.exit(1)

    conn = sqlite3.connect(str(db), isolation_level=None)
    conn.row_factory = sqlite3.Row
    init_notices_schema(conn)

    demos = [
        (
            "2026001",
            "leave",
            "申请 3/30 病假一天",
            "因急性肠胃炎需休息，已附医院证明照片在飞书（如有）。请老师准假并告知作业补交流程。",
        ),
        (
            "2026002",
            "unresolved",
            "作业3 第2问与课件例5结论矛盾",
            "助教解释后仍不理解符号约定，请老师上课或书面统一一下。",
        ),
        (
            "2026003",
            "message",
            "希望增加一次习题课",
            "期中前希望能安排 RL-2026-B 班线上答疑，谢谢老师。",
        ),
    ]

    for sid, cat, summ, det in demos:
        nid = notice_insert(
            conn,
            course_id=COURSE_ID,
            student_id=sid,
            category=cat,
            summary=summ,
            detail=det,
            session_key="seed:demo",
        )
        print(f"  inserted notice id={nid} student={sid} category={cat}")

    path = rewrite_teacher_inbox_markdown(conn, COURSE_ID, ROOT)
    conn.close()
    print("已更新:", path)


if __name__ == "__main__":
    main()

"""
学生消息侧关键词兜底：
- 教务/考勤向：写入 student_notices（教师工作台与 TEACHER_INBOX.md 可见）
- 体验/未解决向：仅追加 internal_ux_signals.jsonl（不进入教师端，供产品/助教复盘；默认 data/course/，若设置 DEFAULT_TEACHER_ID 则写入该教师 workspace）
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("web_app.student_signals")

# (关键词列表, 入库 category) — 命中即视为需教师知晓
_TEACHER_KEYWORD_GROUPS: list[tuple[list[str], str]] = [
    (
        [
            "请假",
            "病假",
            "事假",
            "调休",
            "缓考",
            "免测",
            "申请假",
        ],
        "leave",
    ),
    (
        [
            "考勤",
            "打卡",
            "迟到",
            "早退",
            "缺勤",
            "补打卡",
            "改考勤",
            "出勤",
            "全勤",
            "签退",
            "签到",
            "签到异常",
            "考勤异常",
        ],
        "attendance",
    ),
]

# 体验差 / 未解决 — 只写内部文件
_INTERNAL_UX_KEYWORDS = [
    "没解决",
    "还是不懂",
    "看不懂",
    "不明白",
    "听不懂",
    "答非所问",
    "文不对题",
    "跑题",
    "没回答",
    "没有回答",
    "没有回答我的问题",
    "体验不好",
    "不好用",
    "难用",
    "没用",
    "胡说",
    "乱说",
    "助教没听懂",
    "理解错了",
    "完全不是我问的",
    "越讲越糊涂",
    "解决不了我的问题",
]

INTERNAL_UX_FILENAME = "internal_ux_signals.jsonl"
DEDUPE_TTL_SEC = 600
_MIN_MSG_LEN = 5

_dedupe_lock = threading.Lock()
# key -> last unix time
_dedupe_store: dict[str, float] = {}


def _purge_dedupe(now: float) -> None:
    cutoff = now - DEDUPE_TTL_SEC
    dead = [k for k, ts in _dedupe_store.items() if ts < cutoff]
    for k in dead:
        del _dedupe_store[k]


def _dedupe_hit(key: str) -> bool:
    """若 key 在 TTL 内已出现过，返回 True（应跳过写入）。"""
    now = time.time()
    with _dedupe_lock:
        _purge_dedupe(now)
        if key in _dedupe_store:
            return True
        _dedupe_store[key] = now
        return False


def _msg_fingerprint(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:20]


def _hits_in_text(text: str, keywords: list[str]) -> list[str]:
    return [k for k in keywords if k in text]


def classify_teacher_keywords(message: str) -> tuple[str, list[str]] | None:
    """若命中教务向关键词，返回 (category, 命中的词)。"""
    for kws, cat in _TEACHER_KEYWORD_GROUPS:
        hit = _hits_in_text(message, kws)
        if hit:
            return cat, hit
    return None


def classify_internal_ux(message: str) -> list[str]:
    return _hits_in_text(message, _INTERNAL_UX_KEYWORDS)


def append_internal_ux_signal(
    repo_root: Path,
    *,
    course_id: str,
    user_id: str,
    session_key: str,
    source: str,
    message: str,
    matched: list[str],
) -> None:
    from nanobot.utils.runtime_paths import internal_ux_signals_jsonl_path

    path = internal_ux_signals_jsonl_path(repo_root, INTERNAL_UX_FILENAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": time.time(),
        "course_id": course_id,
        "user_id": user_id,
        "session_key": session_key,
        "source": source,
        "matched_keywords": matched,
        "message": (message or "")[:4000],
    }
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
    logger.info(
        "internal_ux_signal user=%s matched=%s source=%s",
        user_id,
        matched,
        source,
    )


def apply_student_message_signals(
    repo_root: Path,
    course_id: str,
    user_id: str,
    user_role: str,
    session_key: str,
    message: str,
    source: str,
) -> None:
    """
    仅学生账号执行。教师、空消息、过短消息跳过。
    source: chat | chat_stream | lecture_chat
    """
    if user_role == "teacher":
        return
    text = (message or "").strip()
    if len(text) < _MIN_MSG_LEN:
        return

    fp = _msg_fingerprint(text)

    # --- 内部体验信号（不进教师端）---
    ux_hits = classify_internal_ux(text)
    if ux_hits:
        dk = f"i:{user_id}:{fp}"
        if not _dedupe_hit(dk):
            try:
                append_internal_ux_signal(
                    repo_root,
                    course_id=course_id,
                    user_id=user_id,
                    session_key=session_key,
                    source=source,
                    message=text,
                    matched=ux_hits,
                )
            except Exception as e:
                logger.warning("append_internal_ux_signal failed: %s", e)

    # --- 教师可见：请假 / 考勤等 ---
    tc = classify_teacher_keywords(text)
    if not tc:
        return
    category, hits = tc
    dk = f"t:{user_id}:{category}:{fp}"
    if _dedupe_hit(dk):
        return

    try:
        from nanobot.agent.tools.teacher_inbox_db import (
            init_notices_schema,
            notice_insert,
            rewrite_teacher_inbox_markdown,
        )
        import sqlite3

        from nanobot.utils.runtime_paths import course_sqlite_path

        db_path = course_sqlite_path(repo_root)
        if not db_path.is_file():
            return
        conn = sqlite3.connect(str(db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        init_notices_schema(conn)
        label = "请假" if category == "leave" else "考勤/打卡"
        summary = f"[关键词]{label}：" + "、".join(hits[:5])
        if len(summary) > 400:
            summary = summary[:397] + "…"
        notice_insert(
            conn,
            course_id=course_id,
            student_id=str(user_id),
            category=category,
            summary=summary,
            detail=f"[系统自动检测关键词：{', '.join(hits)}]\n\n{text}"[:8000],
            session_key=f"{session_key}|kw:{source}",
        )
        rewrite_teacher_inbox_markdown(conn, course_id, repo_root)
        conn.close()
        logger.info(
            "auto_teacher_notice user=%s category=%s hits=%s",
            user_id,
            category,
            hits,
        )
    except Exception as e:
        logger.warning("auto teacher notice failed: %s", e)

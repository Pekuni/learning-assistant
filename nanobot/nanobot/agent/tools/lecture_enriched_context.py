"""Per-request context for Web 讲义学习：enriched_id + 当前页（asyncio-safe contextvars）。"""

from __future__ import annotations

import contextvars
from typing import Any

_lecture_ctx: contextvars.ContextVar[tuple[str, int] | None] = contextvars.ContextVar(
    "nanobot_lecture_enriched", default=None
)


def attach_lecture_context(metadata: dict[str, Any] | None) -> contextvars.Token | None:
    """若 metadata 含讲义信息则写入 contextvars，返回 reset token。"""
    md = metadata or {}
    eid = md.get("lecture_enriched_id")
    if not eid:
        return None
    page = md.get("lecture_page_idx", 0)
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 0
    return _lecture_ctx.set((str(eid), page))


def detach_lecture_context(token: contextvars.Token | None) -> None:
    if token is not None:
        _lecture_ctx.reset(token)


def get_lecture_context() -> tuple[str | None, int]:
    v = _lecture_ctx.get()
    if v is None:
        return None, 0
    return v[0], v[1]

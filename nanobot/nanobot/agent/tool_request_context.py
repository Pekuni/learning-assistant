"""Per-request context for tools (user_id / role from session key)."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

_ctx: ContextVar[dict[str, Any] | None] = ContextVar("nanobot_tool_request", default=None)


def tool_request_context_set(
    user_id: str | None, user_role: str, session_key: str | None
) -> Any:
    return _ctx.set(
        {
            "user_id": user_id,
            "user_role": user_role or "unknown",
            "session_key": session_key,
        }
    )


def tool_request_context_reset(token: Any) -> None:
    _ctx.reset(token)


def tool_request_context_get() -> dict[str, Any] | None:
    return _ctx.get()

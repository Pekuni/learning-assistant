"""Session management for conversation history."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from nanobot.utils.helpers import ensure_dir, safe_filename


@dataclass
class Session:
    """
    A conversation session.

    Stores messages in JSONL format for easy reading and persistence.

    Important: Messages are append-only for LLM cache efficiency.
    The consolidation process writes summaries to MEMORY.md/HISTORY.md
    but does NOT modify the messages list or get_history() output.
    """

    key: str  # channel:chat_id
    messages: list[dict[str, Any]] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    metadata: dict[str, Any] = field(default_factory=dict)
    last_consolidated: int = 0  # Number of messages already consolidated to files

    def add_message(self, role: str, content: str, **kwargs: Any) -> None:
        """Add a message to the session."""
        msg = {
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat(),
            **kwargs,
        }
        self.messages.append(msg)
        self.updated_at = datetime.now()

    def get_history(self, max_messages: int = 500) -> list[dict[str, Any]]:
        """Get recent messages in LLM format (role + content only)."""
        return [{"role": m["role"], "content": m["content"]} for m in self.messages[-max_messages:]]

    def clear(self) -> None:
        """Clear all messages and reset session to initial state."""
        self.messages = []
        self.last_consolidated = 0
        self.updated_at = datetime.now()


class SessionManager:
    """
    Manages conversation sessions.

    Sessions are stored as JSONL files. Web 会话可分区到
    sessions/web/{students|teachers}/{user_id}/；旧版扁平 sessions/*.jsonl 仍可读。
    """

    def __init__(
        self,
        workspace: Path,
        session_subdir_for_key: Callable[[str], Path | None] | None = None,
    ):
        self.workspace = workspace
        from nanobot.utils.helpers import get_data_path

        self.sessions_dir = ensure_dir(get_data_path() / "sessions")
        self._session_subdir_for_key = session_subdir_for_key
        self._cache: dict[str, Session] = {}

    def _legacy_flat_path(self, key: str) -> Path:
        safe_key = safe_filename(key.replace(":", "_"))
        return self.sessions_dir / f"{safe_key}.jsonl"

    def _primary_path(self, key: str) -> Path:
        """写入路径；Web 用户为分区目录下文件，否则为扁平。"""
        safe_key = safe_filename(key.replace(":", "_"))
        if self._session_subdir_for_key:
            subdir = self._session_subdir_for_key(key)
            if subdir is not None:
                ensure_dir(subdir)
                return subdir / f"{safe_key}.jsonl"
        return self._legacy_flat_path(key)

    def _load_paths_in_order(self, key: str) -> list[Path]:
        primary = self._primary_path(key)
        legacy = self._legacy_flat_path(key)
        if primary.resolve() == legacy.resolve():
            return [primary]
        return [primary, legacy]

    def get_or_create(self, key: str) -> Session:
        """
        Get an existing session or create a new one.

        Args:
            key: Session key (usually channel:chat_id).

        Returns:
            The session.
        """
        if key in self._cache:
            return self._cache[key]

        session = self._load(key)
        if session is None:
            session = Session(key=key)

        self._cache[key] = session
        return session

    def _load(self, key: str) -> Session | None:
        """Load a session from disk (分区路径优先，其次旧扁平)."""
        for path in self._load_paths_in_order(key):
            loaded = self._load_from_path(key, path)
            if loaded is not None:
                return loaded
        return None

    def _load_from_path(self, key: str, path: Path) -> Session | None:
        if not path.exists():
            return None

        try:
            messages = []
            metadata = {}
            created_at = None
            last_consolidated = 0

            with open(path, encoding="utf-8") as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError as e:
                        logger.error(
                            f"JSON解析错误 - 会话key: {key} | 文件路径: {path} | 行号: {line_num} \n"
                            f"非法行内容: {repr(line)} \n"
                            f"错误详情: {str(e)}"
                        )
                        return None

                    if data.get("_type") == "metadata":
                        metadata = data.get("metadata", {})
                        created_at = (
                            datetime.fromisoformat(data["created_at"]) if data.get("created_at") else None
                        )
                        last_consolidated = data.get("last_consolidated", 0)
                    else:
                        messages.append(data)

            return Session(
                key=key,
                messages=messages,
                created_at=created_at or datetime.now(),
                metadata=metadata,
                last_consolidated=last_consolidated,
            )
        except Exception as e:
            logger.error(
                f"加载会话失败（非JSON解析错误）- 会话key: {key} | 文件路径: {path} | 错误详情: {str(e)}"
            )
            return None

    def save(self, session: Session) -> None:
        """Save a session to disk (始终写入分区主路径)."""
        path = self._primary_path(session.key)
        path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "w", encoding="utf-8") as f:
            metadata_line = {
                "_type": "metadata",
                "created_at": session.created_at.isoformat(),
                "updated_at": session.updated_at.isoformat(),
                "metadata": session.metadata,
                "last_consolidated": session.last_consolidated,
            }
            f.write(json.dumps(metadata_line, ensure_ascii=False) + "\n")
            for msg in session.messages:
                f.write(json.dumps(msg, ensure_ascii=False) + "\n")

        self._cache[session.key] = session

    def invalidate(self, key: str) -> None:
        """Remove a session from the in-memory cache."""
        self._cache.pop(key, None)

    def list_sessions(self) -> list[dict[str, Any]]:
        """
        List all sessions (扁平 + web 分区下所有 jsonl).
        """
        seen: set[Path] = set()
        paths: list[Path] = []
        for p in self.sessions_dir.glob("*.jsonl"):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                paths.append(p)
        web_root = self.sessions_dir / "web"
        if web_root.is_dir():
            for p in web_root.rglob("*.jsonl"):
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    paths.append(p)

        sessions: list[dict[str, Any]] = []
        for path in paths:
            try:
                with open(path, encoding="utf-8") as f:
                    first_line = f.readline().strip()
                    if first_line:
                        data = json.loads(first_line)
                        if data.get("_type") == "metadata":
                            sessions.append({
                                "key": path.stem.replace("_", ":"),
                                "created_at": data.get("created_at"),
                                "updated_at": data.get("updated_at"),
                                "path": str(path),
                            })
            except Exception:
                continue

        return sorted(sessions, key=lambda x: x.get("updated_at", ""), reverse=True)

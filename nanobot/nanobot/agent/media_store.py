"""Store for image (and other media) descriptions: path -> description + timestamp + metadata.

When the user sends an image, we call the vision tool once, then save the text description
with time and other details. Later the agent sees this packed text instead of raw image,
so it knows when the image was sent and what it contains without calling the vision tool again.
"""

import json
from pathlib import Path
from typing import Any

from nanobot.utils.helpers import ensure_dir


# Record stored per image path (one description per path, keyed by path)
MEDIA_RECORD_KEYS = ("path", "message_id", "channel", "sender_id", "timestamp_iso", "description")
FILENAME = "media_records.json"


class MediaStore:
    """Maps image path -> { path, message_id, channel, sender_id, timestamp_iso, description }."""

    def __init__(self, workspace: Path):
        self._dir = ensure_dir(workspace / "memory")
        self._file = self._dir / FILENAME
        self._cache: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self._file.exists():
            try:
                data = json.loads(self._file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._cache = data
                else:
                    self._cache = {}
            except Exception:
                self._cache = {}

    def _save(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps(self._cache, ensure_ascii=False, indent=2), encoding="utf-8")

    def get(self, path: str) -> dict[str, Any] | None:
        """Return stored record for this path, or None."""
        key = str(Path(path).resolve())
        return self._cache.get(key)

    def set(
        self,
        path: str,
        description: str,
        message_id: str | None = None,
        channel: str | None = None,
        sender_id: str | None = None,
        timestamp_iso: str | None = None,
    ) -> None:
        """Store or overwrite record for this path."""
        from datetime import datetime
        key = str(Path(path).resolve())
        record = {
            "path": path,
            "message_id": message_id or "",
            "channel": channel or "",
            "sender_id": sender_id or "",
            "timestamp_iso": timestamp_iso or datetime.utcnow().isoformat() + "Z",
            "description": description,
        }
        self._cache[key] = record
        self._save()

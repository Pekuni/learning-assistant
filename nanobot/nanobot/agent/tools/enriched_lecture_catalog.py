"""列出已发布的 enriched 讲义（供普通聊天里选用 enriched_lecture_read）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from nanobot.agent.tools.base import Tool

try:
    from knowledge.ingest.enriched_locations import iter_enriched_json_paths
except ImportError:
    iter_enriched_json_paths = None  # type: ignore[misc, assignment]


def _repo_with_enriched_dir() -> Path | None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "transcripts" / "enriched").is_dir():
            return parent
        if (parent / "data" / "processed" / "ppt").is_dir():
            return parent
    return None


class ListEnrichedLecturesTool(Tool):
    """枚举 enriched 讲义（transcripts/enriched 与 data/processed/ppt 下），便于传入 enriched_id。"""

    @property
    def name(self) -> str:
        return "list_enriched_lectures"

    @property
    def description(self) -> str:
        return (
            "列出当前项目中的讲义 enriched JSON（旧：data/transcripts/enriched；新：data/processed/ppt/<stem>/）。"
            "每条含 enriched_id（调用 enriched_lecture_read 时用）、lecture_stem、页数。"
            "普通「课程聊天」未绑定讲义页时应先调用本工具再 enriched_lecture_read。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    async def execute(self, **_: Any) -> str:
        root = _repo_with_enriched_dir()
        if not root:
            return json.dumps(
                {
                    "items": [],
                    "hint": "未找到 data/transcripts/enriched 或 data/processed/ppt 目录。",
                },
                ensure_ascii=False,
            )
        items: list[dict[str, Any]] = []
        if iter_enriched_json_paths is not None:
            paths = iter_enriched_json_paths(root)
        else:
            d = root / "data" / "transcripts" / "enriched"
            paths = sorted(d.glob("*.enriched.json")) if d.is_dir() else []
        for p in paths:
            eid = p.name[: -len(".enriched.json")]
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            pages = data.get("items") or []
            rel = str(p.relative_to(root)).replace("\\", "/")
            items.append({
                "enriched_id": eid,
                "lecture_stem": data.get("lecture_stem", ""),
                "page_count": len(pages),
                "filename": p.name,
                "path_relative": rel,
            })
        return json.dumps(
            {
                "items": items,
                "data_dir_relative": "data/transcripts/enriched 与 data/processed/ppt",
                "hint": "用户提到「PPT/讲义第几章」时，用 lecture_stem 或文件名语义选对 enriched_id，再调用 enriched_lecture_read（需显传 enriched_id）。",
            },
            ensure_ascii=False,
        )

"""Slide query tool: search and browse PPT slides with image references."""

import json
from pathlib import Path
from typing import Any

from nanobot.agent.tools.base import Tool


def _load_slide_index() -> list[dict]:
    """Load slide_index.json from data/processed/."""
    candidates = [
        Path("data/processed/slide_index.json"),
        Path(__file__).resolve().parents[4] / "data" / "processed" / "slide_index.json",
    ]
    for p in candidates:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return []


class SlideQueryTool(Tool):
    """Query PPT slides: by name, slide number, or keyword search."""

    @property
    def name(self) -> str:
        return "slide_query"

    @property
    def description(self) -> str:
        return (
            "查询 PPT 幻灯片：可按文件名、页码精确查找，或按关键词搜索所有幻灯片。"
            "返回幻灯片的文本内容和图片路径（如有），Agent 可用图片路径在回答中引用。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "搜索关键词（在标题、正文、备注中匹配）",
                },
                "ppt_name": {
                    "type": "string",
                    "description": "PPT 文件名（如 lecture01.pptx），留空搜索所有",
                },
                "slide_number": {
                    "type": "integer",
                    "description": "指定页码（从1开始），与 ppt_name 配合使用",
                },
                "top_k": {
                    "type": "integer",
                    "description": "返回的最大结果数（默认5）",
                    "minimum": 1,
                    "maximum": 20,
                },
            },
            "required": [],
        }

    async def execute(
        self,
        query: str = "",
        ppt_name: str = "",
        slide_number: int | None = None,
        top_k: int = 5,
        **_: Any,
    ) -> str:
        slides = _load_slide_index()
        if not slides:
            return json.dumps(
                {
                    "error": "未找到幻灯片索引（data/processed/slide_index.json 不存在或为空）",
                    "hint": (
                        "本工具依赖从 PPTX 导出的 slide 提取管线生成的索引，与 "
                        "MinerU 讲义 enriched（data/transcripts/enriched/*.enriched.json，用 enriched_lecture_read）"
                        "是不同数据源。若仅有 enriched 讲义，请用 list_enriched_lectures + enriched_lecture_read。"
                    ),
                },
                ensure_ascii=False,
            )

        results = slides

        if ppt_name:
            ppt_name_lower = ppt_name.lower()
            results = [s for s in results if ppt_name_lower in s.get("source_file", "").lower()]

        if slide_number is not None:
            results = [s for s in results if s.get("slide_number") == slide_number]

        if query and not slide_number:
            query_lower = query.lower()
            scored = []
            for s in results:
                searchable = " ".join([
                    s.get("title", ""),
                    s.get("body_text", ""),
                    s.get("notes", ""),
                ]).lower()
                score = sum(1 for kw in query_lower.split() if kw in searchable)
                if score > 0:
                    scored.append((score, s))
            scored.sort(key=lambda x: x[0], reverse=True)
            results = [s for _, s in scored[:top_k]]
        else:
            results = results[:top_k]

        output = []
        for s in results:
            img_path = s.get("image_path")
            item = {
                "source_file": s.get("source_file", ""),
                "slide_number": s.get("slide_number"),
                "title": s.get("title", ""),
                "body_text": s.get("body_text", "")[:500],
                "notes": s.get("notes", "")[:200],
                "slide_image_url": f"/{img_path}" if img_path else None,
            }
            output.append(item)

        return json.dumps(
            {"total_slides": len(slides), "results": output, "query": query},
            ensure_ascii=False,
        )

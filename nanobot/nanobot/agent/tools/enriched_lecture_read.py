"""读取讲义 enriched JSON 多页内容，供讲义对话按需拉取上下文。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from nanobot.agent.tools.base import Tool
from nanobot.agent.tools.lecture_enriched_context import get_lecture_context

try:
    from knowledge.ingest.enriched_locations import resolve_enriched_json_path
except ImportError:
    resolve_enriched_json_path = None  # type: ignore[misc, assignment]


def _find_repo_root() -> Path | None:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "transcripts" / "enriched").is_dir():
            return parent
        if (parent / "data" / "processed" / "ppt").is_dir():
            return parent
    return None


def _validate_enriched_id(enriched_id: str) -> None:
    if not enriched_id or len(enriched_id) > 512:
        raise ValueError("invalid enriched_id")
    if re.search(r'[<>:"/\\|?*\x00]', enriched_id) or ".." in enriched_id:
        raise ValueError("invalid enriched_id")


def _load_enriched(root: Path, enriched_id: str) -> dict[str, Any]:
    _validate_enriched_id(enriched_id)
    if resolve_enriched_json_path is not None:
        path = resolve_enriched_json_path(root, enriched_id)
        if path is None or not path.is_file():
            raise FileNotFoundError(enriched_id)
    else:
        path = root / "data" / "transcripts" / "enriched" / f"{enriched_id}.enriched.json"
        if not path.is_file():
            raise FileNotFoundError(str(path))
    return json.loads(path.read_text(encoding="utf-8"))


def _requested_id_matches_session(
    ctx_id: str,
    requested: str,
    root: Path,
) -> bool:
    """模型常把 lecture_stem 误当成 enriched_id；在已绑定 Web 会话时视为同一讲义即放行。"""
    if requested == ctx_id:
        return True
    try:
        data = _load_enriched(root, ctx_id)
    except (ValueError, FileNotFoundError):
        return False
    stem = str(data.get("lecture_stem", "")).strip()
    if stem and requested == stem:
        return True
    if ctx_id.startswith(requested + "_"):
        return True
    return False


def _items_by_page(data: dict[str, Any]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for it in data.get("items") or []:
        try:
            pi = int(it.get("page_idx", -1))
        except (TypeError, ValueError):
            continue
        out[pi] = it
    return out


def _format_page(
    lecture_stem: str,
    page_idx: int,
    item: dict[str, Any],
    field_set: set[str],
) -> str:
    lines = [
        f"### 第 {page_idx + 1} 页 (page_idx={page_idx})",
        f"课程：{lecture_stem}",
        "",
    ]
    if "slide_description" in field_set:
        lines.append("【幻灯片要点】")
        lines.append((item.get("slide_description") or "").strip())
        lines.append("")
    if "cleaned_transcript" in field_set:
        lines.append("【清洗后口述】")
        lines.append((item.get("cleaned_transcript") or "").strip())
        lines.append("")
    if "teaching_narration" in field_set:
        lines.append("【教学讲解】")
        lines.append((item.get("teaching_narration") or "").strip())
        lines.append("")
    if "raw_annotation" in field_set:
        lines.append("【原始对齐口述】")
        lines.append((item.get("raw_annotation") or "").strip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


class EnrichedLectureReadTool(Tool):
    """按 scope 读取 enriched 讲义 JSON 中的页面文本（本页/邻页/区间/全书）。"""

    @property
    def name(self) -> str:
        return "enriched_lecture_read"

    @property
    def description(self) -> str:
        return (
            "读取当前或指定讲义的 enriched JSON（幻灯片要点、清洗口述、教学讲解）。"
            "在 Web 讲义页（/lecture）对话时通常已绑定讲义与当前页，可省略 enriched_id；"
            "在普通课程聊天中必须先传 enriched_id（与 *.enriched.json 文件名前缀一致；见 transcripts/enriched 或 processed/ppt），"
            "不确定有哪些讲义时先调用 list_enriched_lectures。"
            "总结整章、多页对比、邻页关系等问题请用 scope=neighbor/range/all。"
            "全书内容可能很长，受 max_chars 截断。"
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "scope": {
                    "type": "string",
                    "enum": ["current", "neighbor", "range", "all"],
                    "description": "current=单页；neighbor=上一页+本页+下一页；range=闭区间页码；all=全书（易截断）",
                },
                "enriched_id": {
                    "type": "string",
                    "description": "讲义 ID（与 *.enriched.json 文件名前缀一致）。"
                    "Web 讲义页已绑定时请省略本参数；勿仅用课程简称 lecture_stem。",
                },
                "page_idx": {
                    "type": "integer",
                    "description": "0-based 页码。省略则用 Web 当前页或 0。",
                    "minimum": 0,
                },
                "from_page": {
                    "type": "integer",
                    "description": "scope=range 时起始 page_idx（含）",
                    "minimum": 0,
                },
                "to_page": {
                    "type": "integer",
                    "description": "scope=range 时结束 page_idx（含）",
                    "minimum": 0,
                },
                "fields": {
                    "type": "string",
                    "description": "逗号分隔：slide_description,cleaned_transcript,teaching_narration,raw_annotation",
                },
                "max_chars": {
                    "type": "integer",
                    "description": "返回文本最大字符数，默认 48000",
                    "minimum": 2000,
                    "maximum": 200000,
                },
            },
            "required": ["scope"],
        }

    async def execute(
        self,
        scope: str,
        enriched_id: str | None = None,
        page_idx: int | None = None,
        from_page: int | None = None,
        to_page: int | None = None,
        fields: str = "slide_description,cleaned_transcript,teaching_narration",
        max_chars: int = 48000,
        **_: Any,
    ) -> str:
        ctx_id, ctx_page = get_lecture_context()
        req = (enriched_id or "").strip()

        root = _find_repo_root()
        if not root:
            return "Error: 未找到项目根目录（缺少 data/transcripts/enriched 或 data/processed/ppt）。"

        if ctx_id:
            if not req:
                eid = ctx_id
            elif req == ctx_id or _requested_id_matches_session(ctx_id, req, root):
                eid = ctx_id
            else:
                return (
                    f"Error: 参数 enriched_id 与当前讲义会话不一致（会话={ctx_id!r}）。"
                    "请省略 enriched_id，或使用与当前讲义数据文件一致的前缀。"
                )
        else:
            eid = req
            if not eid:
                return (
                    "Error: 未指定 enriched_id，且当前请求无 Web 讲义绑定。"
                    "请在讲义学习页提问，或在参数中传入 enriched_id。"
                )

        try:
            data = _load_enriched(root, eid)
        except (ValueError, FileNotFoundError) as e:
            return f"Error: 无法加载讲义 — {e}"

        lecture_stem = str(data.get("lecture_stem", ""))
        by_page = _items_by_page(data)
        if not by_page:
            return "Error: 讲义 JSON 中无 items。"

        all_pages = sorted(by_page.keys())
        p_default = ctx_page if page_idx is None else int(page_idx)
        if page_idx is None and ctx_id is None:
            p_default = 0

        field_set = {x.strip() for x in fields.split(",") if x.strip()}
        if not field_set:
            field_set = {"slide_description", "cleaned_transcript", "teaching_narration"}

        pick_pages: list[int] = []
        if scope == "current":
            pick_pages = [p_default] if p_default in by_page else []
            if not pick_pages:
                nearest = min(all_pages, key=lambda p: abs(p - p_default))
                pick_pages = [nearest]
        elif scope == "neighbor":
            for p in (p_default - 1, p_default, p_default + 1):
                if p in by_page:
                    pick_pages.append(p)
            pick_pages = sorted(set(pick_pages))
        elif scope == "range":
            if from_page is None or to_page is None:
                return "Error: scope=range 时必须提供 from_page 与 to_page（0-based page_idx）。"
            lo, hi = int(from_page), int(to_page)
            if lo > hi:
                lo, hi = hi, lo
            pick_pages = [p for p in all_pages if lo <= p <= hi]
        elif scope == "all":
            pick_pages = list(all_pages)
        else:
            return f"Error: 未知 scope={scope!r}"

        parts: list[str] = [
            f"# enriched_lecture_read",
            f"enriched_id: {eid}",
            f"lecture_stem: {lecture_stem}",
            f"scope: {scope}",
            "",
        ]
        total = 0
        truncated = False
        for p in pick_pages:
            block = _format_page(lecture_stem, p, by_page[p], field_set)
            if total + len(block) > max_chars:
                remain = max_chars - total
                if remain > 200:
                    parts.append(block[:remain])
                    parts.append("\n…（本页起截断，可缩小 scope 或提高 max_chars）\n")
                truncated = True
                break
            parts.append(block)
            total += len(block)

        if truncated:
            parts.append(f"\n（已截断，共约 {max_chars} 字符上限）")
        if not pick_pages:
            parts.append("（无匹配页）")
        return "".join(parts)

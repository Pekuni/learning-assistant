"""
枚举与读取讲义 enriched JSON（``data/transcripts/enriched`` 与 ``data/processed/ppt/<stem>/``），
安全解析页图路径，拼接讲义对话上下文。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from knowledge.ingest.enriched_locations import iter_enriched_json_paths, resolve_enriched_json_path

REPO_ROOT = Path(__file__).resolve().parent.parent

LECTURE_CONTEXT_MAX_CHARS = int(os.getenv("LECTURE_CONTEXT_MAX_CHARS", "24000"))

_SLIDE_IMAGE_ROOTS = (
    REPO_ROOT / "data" / "pdfs" / "_mineru_out",
    REPO_ROOT / "data" / "processed" / "ppt",
)


def enriched_dir() -> Path:
    """旧版扁平目录（仍存在时用于展示路径；新讲义在 ``data/processed/ppt``）。"""
    return REPO_ROOT / "data" / "transcripts" / "enriched"


def list_catalog() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in iter_enriched_json_paths(REPO_ROOT):
        eid = p.name[: -len(".enriched.json")]
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        items = data.get("items") or []
        out.append({
            "id": eid,
            "lecture_stem": data.get("lecture_stem", ""),
            "page_count": len(items),
            "source_alignment": data.get("source_alignment", ""),
            "filename": p.name,
            "path_relative": str(p.relative_to(REPO_ROOT)).replace("\\", "/"),
        })
    return out


def validate_enriched_id(enriched_id: str) -> None:
    if not enriched_id or len(enriched_id) > 512:
        raise ValueError("invalid enriched_id")
    if re.search(r'[<>:"/\\|?*\x00]', enriched_id):
        raise ValueError("invalid enriched_id")
    if ".." in enriched_id:
        raise ValueError("invalid enriched_id")


def load_enriched(enriched_id: str) -> tuple[Path, dict[str, Any]]:
    validate_enriched_id(enriched_id)
    path = resolve_enriched_json_path(REPO_ROOT, enriched_id)
    if path is None or not path.is_file():
        raise FileNotFoundError(enriched_id)
    return path, json.loads(path.read_text(encoding="utf-8"))


def get_item_by_page(data: dict[str, Any], page_idx: int) -> dict[str, Any] | None:
    for it in data.get("items") or []:
        if int(it.get("page_idx", -1)) == int(page_idx):
            return it
    return None


def resolve_safe_mineru_image(rel_posix: str) -> Path:
    """仅允许 MinerU 输出或 ``data/processed/ppt`` 下的讲义页图。"""
    rel = rel_posix.replace("\\", "/").strip().lstrip("/")
    if ".." in rel:
        raise PermissionError("path traversal")
    full = (REPO_ROOT / rel).resolve()
    for root in _SLIDE_IMAGE_ROOTS:
        try:
            full.relative_to(root.resolve())
            break
        except ValueError:
            continue
    else:
        raise PermissionError("outside allowed slide image roots")
    if not full.is_file():
        raise FileNotFoundError(str(full))
    return full


def pdf_path_for_lecture(lecture_stem: str) -> Path | None:
    candidates = (
        REPO_ROOT / "data" / "raw" / "ppt" / f"{lecture_stem}.pdf",
        REPO_ROOT / "data" / "pdfs" / f"{lecture_stem}.pdf",
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def build_lecture_stub_context(
    data: dict[str, Any],
    page_idx: int,
    *,
    enriched_catalog_id: str,
) -> str:
    """讲义对话预注入：仅摘要，促使模型用 enriched_lecture_read 拉取正文。"""
    stem = data.get("lecture_stem", "")
    n = int(page_idx) + 1
    total = len(data.get("items") or [])
    return (
        f"【讲义摘要】课程（lecture_stem）：{stem}；"
        f"**讲义数据 ID（调用工具 enriched_lecture_read 时请省略 enriched_id 或使用此值）**：{enriched_catalog_id}；"
        f"当前 UI：第 {n}/{total} 页（page_idx={page_idx}）。\n"
        "幻灯片要点、清洗口述与教学讲解未在此展开。回答前请用工具 `enriched_lecture_read`："
        "`scope=current` 读本页，`neighbor` 读邻页，`range`/`all` 读多页或全书（受 max_chars 限制）。"
    )


def build_page_context(data: dict[str, Any], page_idx: int) -> str:
    stem = data.get("lecture_stem", "")
    it = get_item_by_page(data, page_idx)
    if not it:
        return f"课程：{stem}\n页码：第 {page_idx + 1} 页（未找到该页教材条目）\n"
    sd = (it.get("slide_description") or "").strip()
    ct = (it.get("cleaned_transcript") or "").strip()
    tn = (it.get("teaching_narration") or "").strip()
    n = page_idx + 1
    parts = [
        f"课程讲义：{stem}",
        f"当前页码：第 {n} 页（page_idx={page_idx}）",
        "",
        "【幻灯片要点（多模态提取）】",
        sd,
        "",
        "【清洗后口述】",
        ct,
        "",
        "【教学式讲解（参考）】",
        tn,
    ]
    text = "\n".join(parts)
    if len(text) > LECTURE_CONTEXT_MAX_CHARS:
        text = text[:LECTURE_CONTEXT_MAX_CHARS] + "\n…（上下文已截断）"
    return text


def build_lecture_prompt_message(context: str, student_message: str) -> str:
    return (
        "【本页教材上下文】\n"
        f"{context}\n\n"
        "【学生问题】\n"
        f"{student_message}\n\n"
        "请结合上述教材上下文，用清晰、教学化的方式回答学生问题。"
    )

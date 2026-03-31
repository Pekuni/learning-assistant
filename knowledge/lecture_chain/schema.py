"""讲义 enriched JSON schema 与 transcript 状态推断。

**实例文件（统一 schema）** 由 Phase1 scaffold 写入并在后续阶段原地更新，默认路径：
``data/processed/ppt/<lecture_stem>/<lecture_stem>.enriched.json``（见 ``knowledge.ingest.enriched_locations``）。
有 PPT/页图即可生成；字稿对齐为可选，不影响该文件所在目录约定。
"""

from __future__ import annotations

import os
from typing import Any, Literal

LECTURE_ENRICHED_VERSION = 2

TranscriptStatus = Literal["pending", "ok", "partial", "missing", "skipped"]

TRANSCRIPT_PARTIAL_MAX_CHARS = int(os.getenv("TRANSCRIPT_PARTIAL_MAX_CHARS", "40"))


def infer_transcript_status_from_annotation(page_meta: dict[str, Any]) -> Literal["ok", "partial", "missing", "skipped"]:
    """根据 alignment 单页元数据推断口述状态（不含 pending；pending 仅用于 scaffold 未同步 alignment 前）。"""
    if page_meta.get("skip_transcript") is True:
        return "skipped"
    ann = page_meta.get("annotation")
    if not isinstance(ann, str):
        ann = ""
    ann = ann.strip()
    if ann == "[skipped]":
        return "skipped"
    if not ann:
        return "missing"
    if len(ann) < TRANSCRIPT_PARTIAL_MAX_CHARS:
        return "partial"
    return "ok"


def new_empty_item(page_idx: int, image_relative_path: str) -> dict[str, Any]:
    rel = image_relative_path.replace("\\", "/")
    return {
        "page_idx": page_idx,
        "image_relative_path": rel,
        "slide_description": "",
        "raw_annotation": "",
        "cleaned_transcript": "",
        "teaching_narration": "",
        "transcript_status": "pending",
    }


def new_payload(
    *,
    lecture_stem: str,
    pages_dir_relative: str,
    source_alignment: str | None,
    items: list[dict[str, Any]],
    pipeline_stage: str,
) -> dict[str, Any]:
    pdir = pages_dir_relative.replace("\\", "/")
    return {
        "version": LECTURE_ENRICHED_VERSION,
        "lecture_stem": lecture_stem,
        "source_alignment": source_alignment,
        "pages_dir_relative": pdir,
        "models": {},
        "pipeline_stage": pipeline_stage,
        "items": items,
    }

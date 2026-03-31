"""为 enriched 各页填充 slide_description（豆包视觉）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.llm.ark_responses import ARK_BASE_URL_DEFAULT, ARK_VISION_MODEL_DEFAULT
from knowledge.lecture_chain.io_utils import atomic_write_json, merge_items_by_page
from knowledge.lecture_chain.slide_vision import vision_slide_description


def run_vision_phase(
    enriched_path: Path,
    *,
    repo_root: Path | None = None,
    config: Config | None = None,
    limit: int | None = None,
    resume: bool = False,
    max_retries: int = 5,
    force: bool = False,
) -> Path:
    cfg = config or get_config()
    root = Path(repo_root) if repo_root else cfg.project_root
    enriched_path = enriched_path.expanduser().resolve()
    if not enriched_path.is_file():
        raise FileNotFoundError(enriched_path)

    ark_key = (os.getenv("ARK_API_KEY") or "").strip()
    if not ark_key:
        raise RuntimeError("未设置 ARK_API_KEY，无法调用豆包视觉。")
    ark_base = (os.getenv("ARK_BASE_URL") or ARK_BASE_URL_DEFAULT).strip()
    ark_model = (os.getenv("ARK_VISION_MODEL") or ARK_VISION_MODEL_DEFAULT).strip()

    data = json.loads(enriched_path.read_text(encoding="utf-8"))
    items = list(data.get("items") or [])
    by_idx: dict[int, dict[str, Any]] = {int(x["page_idx"]): dict(x) for x in items}

    pages_dir_rel = str(data.get("pages_dir_relative") or "").replace("\\", "/")
    pages_dir_abs = (root / pages_dir_rel.replace("/", os.sep)).resolve()

    ordered = merge_items_by_page(items)
    if limit is not None:
        ordered = ordered[: max(0, int(limit))]

    data.setdefault("models", {})
    data["models"]["vision"] = ark_model
    data["pipeline_stage"] = "vision_done"

    for i, it in enumerate(ordered):
        page_idx = int(it["page_idx"])
        fn = Path(it["image_relative_path"]).name
        img_abs = (pages_dir_abs / fn).resolve()
        if not img_abs.is_file():
            raise FileNotFoundError(f"找不到页图: {img_abs}")

        sd = (it.get("slide_description") or "").strip()
        if resume and sd and not force:
            print(f"[resume] page_idx={page_idx} 已有 slide_description，跳过")
            continue

        print(f"[vision {i + 1}/{len(ordered)}] page_idx={page_idx} {fn}")
        slide_desc = vision_slide_description(
            img_abs,
            ark_key=ark_key,
            ark_base=ark_base,
            ark_model=ark_model,
            max_retries=max_retries,
        )
        it["slide_description"] = slide_desc
        by_idx[page_idx] = it
        data["items"] = merge_items_by_page(list(by_idx.values()))
        atomic_write_json(enriched_path, data)
        print(f"  -> 已写入 {enriched_path.relative_to(root)}")

    data["items"] = merge_items_by_page(list(by_idx.values()))
    atomic_write_json(enriched_path, data)
    return enriched_path

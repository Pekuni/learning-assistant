"""DeepSeek：清洗口述 + 教学讲解；pending 无稿按 missing 处理；支持前 x 页上下文。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from knowledge.config import Config, get_config
from knowledge.lecture_chain.io_utils import atomic_write_json, merge_items_by_page
from knowledge.lecture_chain.llm_text import (
    build_prior_context_block,
    effective_llm_status,
    enrich_clean_and_teach,
    llm_phase_done,
)


def run_llm_phase(
    enriched_path: Path,
    *,
    repo_root: Path | None = None,
    config: Config | None = None,
    context_pages: int = 0,
    limit: int | None = None,
    resume: bool = False,
    max_retries: int = 5,
) -> Path:
    cfg = config or get_config()
    root = Path(repo_root) if repo_root else cfg.project_root
    enriched_path = enriched_path.expanduser().resolve()
    if not enriched_path.is_file():
        raise FileNotFoundError(enriched_path)

    data = json.loads(enriched_path.read_text(encoding="utf-8"))
    working: dict[int, dict[str, Any]] = {
        int(x["page_idx"]): dict(x) for x in merge_items_by_page(list(data.get("items") or []))
    }
    ordered_indices = sorted(working.keys())
    ordered = [working[k] for k in ordered_indices]
    if limit is not None:
        ordered = ordered[: max(0, int(limit))]

    data.setdefault("models", {})
    data["models"]["text_clean"] = cfg.model_name
    data["models"]["text_teach"] = cfg.model_name
    data["pipeline_stage"] = "llm_done"

    for it in ordered:
        page_idx = int(it["page_idx"])
        slide_desc = (it.get("slide_description") or "").strip()
        if not slide_desc:
            raise ValueError(f"page_idx={page_idx} 缺少 slide_description，请先运行 lecture-chain vision")

        raw_ann = (it.get("raw_annotation") or "").strip() if isinstance(it.get("raw_annotation"), str) else ""
        ts = str(it.get("transcript_status") or "pending")
        eff = effective_llm_status(ts, raw_ann)

        if resume and llm_phase_done(working[page_idx], eff):
            print(f"[resume] page_idx={page_idx} LLM 阶段已完成，跳过")
            continue

        pos = ordered_indices.index(page_idx)
        prior_idxs = ordered_indices[max(0, pos - int(context_pages)) : pos]
        prior = [working[k] for k in prior_idxs]
        prior_block = build_prior_context_block(prior)

        print(f"[llm] page_idx={page_idx} transcript_status={ts} effective={eff} context_pages={context_pages}")
        cleaned, teaching = enrich_clean_and_teach(
            cfg,
            slide_desc=slide_desc,
            raw_ann=raw_ann,
            effective=eff,
            prior_context_user_block=prior_block,
            max_retries=max_retries,
        )
        item = dict(working[page_idx])
        item["cleaned_transcript"] = cleaned
        item["teaching_narration"] = teaching
        working[page_idx] = item
        data["items"] = merge_items_by_page([working[k] for k in sorted(working.keys())])
        atomic_write_json(enriched_path, data)
        print(f"  -> 已写入 {enriched_path.relative_to(root)}")

    data["items"] = merge_items_by_page([working[k] for k in sorted(working.keys())])
    atomic_write_json(enriched_path, data)
    return enriched_path

"""Phase 3：将 md 中 ``![](...)`` 替换为图注文字，写入 complete/。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, Optional

from knowledge.textbook_chain.md_discovery import find_primary_md
from knowledge.textbook_chain.paths import IMAGE_CAPTIONS_FILENAME, complete_md_path, mineru_stem_dir

from knowledge.textbook_chain.phase2_image_caption import normalize_image_rel

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*([^)]+?)\s*\)")


def build_caption_lookup(items: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    for it in items:
        r = normalize_image_rel(str(it.get("rel_path", "")))
        c = (it.get("caption") or "").strip()
        if r and c:
            out[r] = c
    return out


def replace_markdown_images(
    md_text: str,
    lookup: dict[str, str],
    *,
    missing: Optional[Callable[[str, str], str]] = None,
) -> str:
    """
    将每个 ``![](ref)`` 替换为 Markdown 段落。
    ``missing`` 接收 (full_match, ref) 无 caption 时的替换文本；默认保留原 ``![](...)``。
    """

    def repl(m: re.Match[str]) -> str:
        raw_ref = m.group(1)
        rel = normalize_image_rel(raw_ref)
        cap = lookup.get(rel)
        if not cap:
            if missing:
                return missing(m.group(0), raw_ref)
            return m.group(0)
        # 保留原路径便于溯源；多行 caption 转为同一段落内换行转空格或保留 \n 用块引用
        safe_rel = rel.replace("\n", " ")
        cap_lines = [ln.strip() for ln in cap.split("\n") if ln.strip()]
        body = "\n> ".join(cap_lines) if cap_lines else cap.strip()
        return f"\n\n> **插图**（`{safe_rel}`）\n> {body}\n\n"

    return _MD_IMAGE.sub(repl, md_text)


def run_inline_md(*, repo_root: Path, stem: str) -> Path:
    """读主 md + image_captions.json，写出 ``complete/<stem>-Complete.md``。"""
    mroot = mineru_stem_dir(repo_root, stem)
    md_path = find_primary_md(mroot, stem)
    if md_path is None:
        raise FileNotFoundError(f"未找到 {stem} 的主 md")

    cap_path = mroot / IMAGE_CAPTIONS_FILENAME
    if not cap_path.is_file():
        raise FileNotFoundError(f"未找到 {cap_path}（先运行 caption-images）")

    data = json.loads(cap_path.read_text(encoding="utf-8"))
    lookup = build_caption_lookup(list(data.get("items") or []))
    md_text = md_path.read_text(encoding="utf-8", errors="replace")
    new_text = replace_markdown_images(md_text, lookup)

    out = complete_md_path(repo_root, stem)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(new_text, encoding="utf-8")
    print(f"已写入 {out.relative_to(repo_root)}")
    return out

"""Phase 2：对 MinerU md 中引用的图片做视觉描述，写入 image_captions.json。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

from knowledge.llm.ark_responses import ARK_BASE_URL_DEFAULT, ARK_VISION_MODEL_DEFAULT
from knowledge.llm.vision_image import vision_describe_image
from knowledge.textbook_chain.md_discovery import find_primary_md
from knowledge.textbook_chain.paths import IMAGE_CAPTIONS_FILENAME, mineru_stem_dir

# 与幻灯片区分：侧重教材插图、公式图、图表说明
TEXTBOOK_FIGURE_PROMPT = """你是教材排版助手。请根据这张图片来自教材的插图或截图，用结构化中文描述：
- 若是图表：说明坐标轴、曲线/柱状含义、关键趋势或对比
- 若是公式或定理框：尽量按图中形式写出主要公式或命题（看不清处标「字迹模糊」）
- 若是示意图：说明各部件与箭头/标注含义
不要编造图中没有的内容；非图类页面误识别时请简要说明「非信息图」。只输出正文，不要寒暄。"""

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*([^)]+?)\s*\)")


def _default_context_lines() -> tuple[int, int]:
    """环境变量 TEXTBOOK_CAPTION_CONTEXT_LINES（前后相同）或 BEFORE/AFTER 分别指定。"""
    def _one(name: str, default: int) -> int:
        v = (os.getenv(name) or "").strip()
        if not v:
            return default
        try:
            return max(0, int(v))
        except ValueError:
            return default

    same = (os.getenv("TEXTBOOK_CAPTION_CONTEXT_LINES") or "").strip()
    if same:
        try:
            n = max(0, int(same))
            return (n, n)
        except ValueError:
            pass
    return (_one("TEXTBOOK_CAPTION_CONTEXT_BEFORE", 3), _one("TEXTBOOK_CAPTION_CONTEXT_AFTER", 3))


def find_first_image_match_for_rel(md_text: str, rel: str) -> Optional[re.Match[str]]:
    """``rel`` 为 normalize 后的路径键，匹配 md 中第一次出现的 ``![](...)``。"""
    for m in _MD_IMAGE.finditer(md_text):
        if normalize_image_rel(m.group(1)) == rel:
            return m
    return None


def extract_md_lines_around_match(
    md_text: str,
    match: re.Match[str],
    *,
    lines_before: int,
    lines_after: int,
    max_chars: int = 6000,
) -> str:
    """取匹配所在行及其前后若干行（用于视觉 prompt 语境）。"""
    lines = md_text.splitlines()
    prefix = md_text[: match.start()]
    line_idx = prefix.count("\n")
    start = max(0, line_idx - lines_before)
    end = min(len(lines), line_idx + lines_after + 1)
    chunk = "\n".join(lines[start:end])
    if len(chunk) > max_chars:
        chunk = chunk[:max_chars] + "\n…（上下文已截断）"
    return chunk


def build_figure_prompt_with_md_context(
    base_prompt: str,
    md_context: str,
    *,
    had_adjacent_figure_lines: bool = False,
) -> str:
    ctx = md_context.strip()
    if not ctx:
        return base_prompt
    peer_note = ""
    if had_adjacent_figure_lines:
        peer_note = (
            "上下文中若出现「邻图」占位，表示排版上与当前图紧挨的另一张插图；"
            "请**只描述本次传入的这一张图像**，不要合并描述两张图，也不要把邻图内容张冠李戴。\n\n"
        )
    return (
        peer_note
        + "以下是与该插图在教材 Markdown 中紧邻的正文摘录（帮助理解术语与章节语境；"
        "描述图像时仍以图内可见内容为准，勿把上下文中未在图中出现的论断当成图的内容）：\n\n"
        "---上下文---\n"
        f"{ctx}\n"
        "---上下文结束---\n\n"
        f"{base_prompt}"
    )


def _strip_path(p: str) -> str:
    p = p.strip()
    if p.startswith("<") and p.endswith(">"):
        p = p[1:-1].strip()
    if (p.startswith('"') and p.endswith('"')) or (p.startswith("'") and p.endswith("'")):
        p = p[1:-1].strip()
    return p


def normalize_image_rel(ref: str) -> str:
    """统一为 posix 相对路径键（相对 md 所在目录）。"""
    p = _strip_path(ref)
    if not p or p.startswith("http://") or p.startswith("https://"):
        return ""
    p = p.replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p


def extract_image_refs(md_text: str) -> list[str]:
    seen: list[str] = []
    found: set[str] = set()
    for m in _MD_IMAGE.finditer(md_text):
        rel = normalize_image_rel(m.group(1))
        if not rel:
            continue
        if rel not in found:
            found.add(rel)
            seen.append(rel)
    return seen


def mask_other_images_in_context(chunk: str, focus_rel: str) -> tuple[str, bool]:
    """
    将上下文中**非当前**的 ``![](...)`` 替换为「邻图」占位，避免两张图紧挨时
    视觉模型把相邻插图误当成当前要描述的对象（仍保留当前图对应的那一行链接）。
    """
    if not chunk.strip():
        return chunk, False
    saw_peer = False
    out_lines: list[str] = []
    for line in chunk.splitlines():
        new_line, had = _mask_peer_images_on_line(line, focus_rel)
        if had:
            saw_peer = True
        out_lines.append(new_line)
    return "\n".join(out_lines), saw_peer


def _mask_peer_images_on_line(line: str, focus_rel: str) -> tuple[str, bool]:
    had_peer = False
    parts: list[str] = []
    last = 0
    for m in _MD_IMAGE.finditer(line):
        ref = normalize_image_rel(m.group(1))
        if not ref:
            parts.append(line[last : m.end()])
            last = m.end()
            continue
        if ref == focus_rel:
            parts.append(line[last : m.end()])
            last = m.end()
            continue
        had_peer = True
        parts.append(line[last : m.start()])
        parts.append("[邻图：非当前请求描述的这一张，仅表示与当前图排版相邻]")
        last = m.end()
    parts.append(line[last:])
    return "".join(parts), had_peer


def captions_json_path(repo_root: Path, stem: str) -> Path:
    return mineru_stem_dir(repo_root, stem) / IMAGE_CAPTIONS_FILENAME


def run_caption_images(
    *,
    repo_root: Path,
    stem: str,
    limit: Optional[int] = None,
    resume: bool = False,
    force: bool = False,
    max_retries: int = 5,
    context_lines_before: Optional[int] = None,
    context_lines_after: Optional[int] = None,
    context_max_chars: int = 6000,
) -> Path:
    """扫描主 md 中图片，调用 ARK，写入 ``_mineru_out/<stem>/image_captions.json``。"""
    mdir = mineru_stem_dir(repo_root, stem)
    md_path = find_primary_md(mdir, stem)
    if md_path is None:
        raise FileNotFoundError(f"未找到 {stem} 的主 md（先运行 mineru）")

    md_text = md_path.read_text(encoding="utf-8", errors="replace")
    md_rel0 = str(md_path.relative_to(repo_root)).replace("\\", "/")

    d_before, d_after = _default_context_lines()
    lb = d_before if context_lines_before is None else max(0, int(context_lines_before))
    la = d_after if context_lines_after is None else max(0, int(context_lines_after))

    refs = extract_image_refs(md_text)
    if not refs:
        payload: dict[str, Any] = {
            "version": 1,
            "stem": stem,
            "primary_md": str(md_path.relative_to(repo_root)).replace("\\", "/"),
            "items": [],
        }
        out = captions_json_path(repo_root, stem)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("未发现内嵌图片引用，已写入空 captions。")
        return out

    ark_key = (os.getenv("ARK_API_KEY") or "").strip()
    if not ark_key:
        raise RuntimeError("未设置 ARK_API_KEY，无法调用视觉模型。")
    ark_base = (os.getenv("ARK_BASE_URL") or ARK_BASE_URL_DEFAULT).strip()
    ark_model = (os.getenv("ARK_VISION_MODEL") or ARK_VISION_MODEL_DEFAULT).strip()

    md_dir = md_path.parent.resolve()
    by_rel: dict[str, str] = {}
    out = captions_json_path(repo_root, stem)
    if resume and out.is_file():
        try:
            prev = json.loads(out.read_text(encoding="utf-8"))
            for it in prev.get("items") or []:
                r = (it.get("rel_path") or "").replace("\\", "/")
                c = (it.get("caption") or "").strip()
                if r and c:
                    by_rel[r] = c
        except Exception:
            pass

    to_run = refs if limit is None else refs[: max(0, int(limit))]
    for i, rel in enumerate(to_run):
        img_abs = (md_dir / rel).resolve()
        if not img_abs.is_file():
            print(f"[skip] 文件不存在: {img_abs}")
            continue
        if resume and rel in by_rel and not force:
            print(f"[resume] 已有 {rel}，跳过")
            continue
        print(f"[caption {i + 1}/{len(to_run)}] {rel}")
        prompt = TEXTBOOK_FIGURE_PROMPT
        if lb > 0 or la > 0:
            mm = find_first_image_match_for_rel(md_text, rel)
            if mm is not None:
                ctx = extract_md_lines_around_match(
                    md_text,
                    mm,
                    lines_before=lb,
                    lines_after=la,
                    max_chars=context_max_chars,
                )
                ctx, adj = mask_other_images_in_context(ctx, rel)
                prompt = build_figure_prompt_with_md_context(
                    TEXTBOOK_FIGURE_PROMPT,
                    ctx,
                    had_adjacent_figure_lines=adj,
                )
        cap = vision_describe_image(
            img_abs,
            prompt=prompt,
            ark_key=ark_key,
            ark_base=ark_base,
            ark_model=ark_model,
            max_retries=max_retries,
        )
        by_rel[rel] = cap.strip()
        items = [{"rel_path": k, "caption": v} for k, v in sorted(by_rel.items(), key=lambda x: x[0])]
        payload = {
            "version": 1,
            "stem": stem,
            "primary_md": md_rel0,
            "items": items,
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  -> 已写入 {out.relative_to(repo_root)}")

    items = [{"rel_path": k, "caption": v} for k, v in sorted(by_rel.items(), key=lambda x: x[0])]
    payload = {
        "version": 1,
        "stem": stem,
        "primary_md": md_rel0,
        "items": items,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out

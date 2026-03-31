"""
Streamlit UI: align full transcript text to each slide PNG (per-page paste annotations).

Run from project root:
    streamlit run knowledge/tools/transcript_align_app.py

Or: python -m knowledge align-ui
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure project root is importable / cwd-independent
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _list_transcripts() -> list[Path]:
    d = _REPO_ROOT / "data" / "transcripts"
    if not d.is_dir():
        return []
    return sorted(d.glob("*.txt"))


def _list_lectures() -> list[str]:
    base = _REPO_ROOT / "data" / "pdfs" / "_mineru_out"
    if not base.is_dir():
        return []
    names: list[str] = []
    for p in sorted(base.iterdir()):
        if not p.is_dir():
            continue
        idx = p / "page_index.json"
        pages = p / "pages"
        if idx.is_file() and pages.is_dir():
            names.append(p.name)
    return names


def _alignment_path(lecture_stem: str, transcript_path: Path) -> Path:
    out_dir = _REPO_ROOT / "data" / "transcripts" / "alignments"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{lecture_stem}_{transcript_path.stem}.alignment.json"
    return out_dir / name


def _load_page_index(lecture_stem: str) -> dict:
    p = _REPO_ROOT / "data" / "pdfs" / "_mineru_out" / lecture_stem / "page_index.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _save_alignment(
    lecture_stem: str,
    transcript_path: Path,
    transcript_rel: str,
    pages_meta: list[dict],
    annotations: dict[int, str],
) -> Path:
    out: list[dict] = []
    for pm in pages_meta:
        idx = pm["page_idx"]
        fn = pm.get("filename", f"page_{idx:03d}.png")
        out.append({
            "page_idx": idx,
            "image_file": fn,
            "annotation": annotations.get(idx, ""),
        })
    payload = {
        "version": 2,
        "transcript_path": transcript_rel.replace("\\", "/"),
        "lecture_stem": lecture_stem,
        "pages_dir_relative": f"data/pdfs/_mineru_out/{lecture_stem}/pages",
        "pages": out,
    }
    path = _alignment_path(lecture_stem, transcript_path)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load_existing_annotations(lecture_stem: str, transcript_path: Path) -> dict[int, str]:
    path = _alignment_path(lecture_stem, transcript_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    ann: dict[int, str] = {}
    for item in data.get("pages", []):
        ann[int(item["page_idx"])] = item.get("annotation", "") or ""
    return ann


def main() -> None:
    import streamlit as st

    st.set_page_config(page_title="语音稿 ↔ 幻灯片对齐", layout="wide")
    st.title("语音稿与 PPT 页面对齐")
    st.caption(
        "左侧为完整字稿，请复制片段；右侧为当前页幻灯片，在文本框中粘贴与该页对应的口述内容。"
        " 翻页前请先保存当前页（点击「下一页」会自动带上当前标注）。"
    )

    transcripts = _list_transcripts()
    lectures = _list_lectures()

    with st.sidebar:
        st.subheader("数据源")
        if not transcripts:
            st.warning("未找到 data/transcripts/*.txt")
            t_path: Path | None = None
        else:
            labels = [str(p.relative_to(_REPO_ROOT)) for p in transcripts]
            choice = st.selectbox("逐字稿文件", range(len(transcripts)), format_func=lambda i: labels[i])
            t_path = transcripts[choice]

        if not lectures:
            st.warning("未找到含 page_index.json + pages/ 的讲义目录（data/pdfs/_mineru_out/*）")
            lecture = None
        else:
            lecture = st.selectbox("讲义（MinerU 输出目录名）", lectures)

        load_btn = st.button("加载", type="primary")

    if load_btn and t_path and lecture:
        st.session_state.loaded_transcript = t_path
        st.session_state.loaded_lecture = lecture
        st.session_state.full_text = t_path.read_text(encoding="utf-8", errors="replace")
        idx_data = _load_page_index(lecture)
        st.session_state.pages_meta = idx_data.get("pages", [])
        st.session_state.n_pages = len(st.session_state.pages_meta)
        ann = _load_existing_annotations(lecture, t_path)
        st.session_state.annotations = ann
        st.session_state.page_idx = 0
        st.session_state._need_sync_ann = True
        st.success(f"已加载 {st.session_state.n_pages} 页，逐字稿 {t_path.name}")

    if "loaded_transcript" not in st.session_state or not st.session_state.get("pages_meta"):
        st.info("请在侧栏选择逐字稿与讲义，点击「加载」。")
        return

    t_path = st.session_state.loaded_transcript
    lecture = st.session_state.loaded_lecture
    pages_meta = st.session_state.pages_meta
    n_pages = st.session_state.n_pages

    if st.session_state.get("_need_sync_ann", False):
        st.session_state.ann_input = st.session_state.annotations.get(st.session_state.page_idx, "")
        st.session_state._need_sync_ann = False

    col_left, col_right = st.columns([1, 1])

    with col_left:
        st.subheader("完整字稿（可复制）")
        st.code(st.session_state.full_text, language=None)

    with col_right:
        st.subheader("当前页幻灯片与标注")
        pi = st.session_state.page_idx
        st.caption(f"第 {pi + 1} / {n_pages} 页（page_idx={pi}，0 起）")

        img_dir = _REPO_ROOT / "data" / "pdfs" / "_mineru_out" / lecture / "pages"
        fn = f"page_{pi:03d}.png"
        img_path = img_dir / fn
        if img_path.is_file():
            st.image(str(img_path), use_container_width=True)
        else:
            st.error(f"找不到图片: {img_path}")

        st.text_area(
            "本页标注（粘贴与当前页对应的字稿片段）",
            key="ann_input",
            height=220,
            placeholder="从左侧复制内容后粘贴到此处…",
        )

        def _save_current_to_annotations() -> None:
            st.session_state.annotations[st.session_state.page_idx] = st.session_state.get(
                "ann_input", ""
            )

        def _go_prev() -> None:
            _save_current_to_annotations()
            st.session_state.page_idx = max(0, st.session_state.page_idx - 1)
            st.session_state._need_sync_ann = True

        def _go_next() -> None:
            _save_current_to_annotations()
            st.session_state.page_idx = min(
                st.session_state.n_pages - 1, st.session_state.page_idx + 1
            )
            st.session_state._need_sync_ann = True

        c1, c2, c3 = st.columns([1, 1, 2])
        with c1:
            st.button("上一页", on_click=_go_prev, disabled=pi <= 0, use_container_width=True)
        with c2:
            st.button(
                "下一页",
                on_click=_go_next,
                disabled=pi >= n_pages - 1,
                use_container_width=True,
            )
        with c3:
            j = st.number_input(
                "跳转到页（从 1 开始）",
                min_value=1,
                max_value=n_pages,
                value=pi + 1,
                key="jump_page_num",
            )
            if st.button("跳转"):
                _save_current_to_annotations()
                st.session_state.page_idx = int(j) - 1
                st.session_state._need_sync_ann = True
                st.rerun()

    st.divider()
    rel_transcript = str(t_path.relative_to(_REPO_ROOT))

    if st.button("保存标注到 JSON", type="primary"):
        st.session_state.annotations[st.session_state.page_idx] = st.session_state.get(
            "ann_input", ""
        )
        out_path = _save_alignment(
            lecture,
            t_path,
            rel_transcript,
            pages_meta,
            st.session_state.annotations,
        )
        st.success(f"已保存: {out_path.relative_to(_REPO_ROOT)}")


if __name__ == "__main__":
    main()

# 检索效果可视化界面（Streamlit）
# 运行: 在项目根目录执行 streamlit run knowledge/retrieve/retrieve_ui.py
"""Retrieval debug UI: query, top-k, mode switch, timing, results with scores."""
import streamlit as st

from knowledge.config import get_config
from knowledge.retrieve.pipeline import run_retrieve_detailed


def main() -> None:
    st.set_page_config(page_title="检索效果查看", page_icon="🔍", layout="wide")
    st.title("🔍 检索效果可视化")
    st.caption("查看检索耗时、Top-K、检索方式及每条结果的相关性得分与内容")

    with st.expander("📖 检索模式说明", expanded=False):
        st.markdown("""
        - **仅向量**：在 Chroma 里做语义相似度检索，返回 Top-K。库里既有**叶子节点**（每段正文+摘要的 embedding），也有 **RAPTOR 摘要节点**（对多个 description 聚类后的高层摘要），所以可能命中段落级或章节级语义。
        - **混合（向量 + BM25）**：向量检索与 BM25 关键词检索各取候选，按 **RRF（Reciprocal Rank Fusion）** 合并：每条结果的得分 = 向量 RRF + BM25 RRF。**得分比例**可看出该条更多是语义命中还是关键词命中。
        - **RAPTOR 的作用**：RAPTOR 节点只存在于向量库中（无 centext 故不参与 BM25）。若 query 与某章节主题相似，可能先命中 RAPTOR 摘要，提供“章节级”上下文；叶子则提供具体段落。检索结果里 `type=raptor_node` 即来自 RAPTOR。
        """)

    cfg = get_config()
    with st.sidebar:
        st.subheader("检索参数")
        query = st.text_input("查询", value="什么是最优策略？", key="query")
        top_k = st.number_input("Top-K", min_value=1, max_value=50, value=cfg.rag_top_k, key="top_k")
        hybrid = st.radio("检索方式", ["仅向量 (vector)", "混合 (向量 + BM25)"], index=1, key="mode")
        use_hybrid = hybrid.startswith("混合")
        run_clicked = st.button("执行检索", type="primary")

    if not run_clicked:
        st.info("在左侧输入查询并点击「执行检索」。")
        return

    with st.spinner("检索中..."):
        out = run_retrieve_detailed(
            query=query,
            k=top_k,
            hybrid=use_hybrid,
            config=cfg,
        )

    st.success(f"检索完成，耗时 **{out['time_seconds']}** 秒")

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("检索方式", out["retrieval_mode"])
    with col2:
        st.metric("Top-K", out["top_k"])
    with col3:
        st.metric("耗时 (秒)", out["time_seconds"])

    st.subheader("检索结果")
    results = out.get("results") or []
    if not results:
        st.warning("未检索到任何结果，请确认已执行 index 且向量库有数据。")
        return

    score_label = (results[0].get("score_label") or "得分") if results else "得分"
    for r in results:
        score_line = f"#{r['rank']} · {r['score_label']}: {r['score']:.4f}"
        if r.get("score_vector_rrf") is not None and r.get("score_bm25_rrf") is not None:
            v, b = r["score_vector_rrf"], r["score_bm25_rrf"]
            total = v + b
            if total > 0:
                score_line += f" （向量 {v:.4f} / BM25 {b:.4f}，约 {100*v/total:.0f}% : {100*b/total:.0f}%）"
            else:
                score_line += f" （向量 {v:.4f} / BM25 {b:.4f}）"
        score_line += f" · {r.get('H2') or r.get('H1') or r.get('chunk_id', '')[:20]}"
        with st.expander(score_line, expanded=(r["rank"] <= 2)):
            st.markdown(f"**chunk_id** `{r.get('chunk_id', '')}`")
            st.markdown(f"**类型** {r.get('type', 'leaf')} | **来源** {r.get('source_file', '')}")
            if r.get("type") == "raptor_node":
                st.caption("↑ RAPTOR 节点：仅参与向量检索，提供章节级摘要。")
            st.markdown(f"**H1** {r.get('H1', '')} | **H2** {r.get('H2', '')} | **H3** {r.get('H3', '')}")
            st.markdown(f"**{score_label}** `{r['score']:.6f}`")
            if r.get("score_vector_rrf") is not None and r.get("score_bm25_rrf") is not None:
                v, b = r["score_vector_rrf"], r["score_bm25_rrf"]
                st.markdown(f"得分构成：**向量 RRF** {v:.6f} · **BM25 RRF** {b:.6f}")
            st.divider()
            if r.get("description"):
                st.markdown("**摘要**")
                st.text_area("", value=r["description"], height=60, key=f"desc_{r['rank']}_{r.get('chunk_id','')[:8]}", disabled=True)
            if r.get("major_equation"):
                st.markdown("**公式**")
                st.code(r["major_equation"], language="latex")
            if r.get("pseudocode"):
                st.markdown("**伪代码**")
                st.code(r["pseudocode"], language=None)
            st.markdown("**正文预览**")
            st.text_area("", value=r.get("content_preview", ""), height=120, key=f"preview_{r['rank']}_{r.get('chunk_id','')[:8]}", disabled=True)
            st.markdown("**完整块（摘要 + 正文 + 公式 + 伪代码）**")
            st.text_area("", value=r.get("content_full", ""), height=320, key=f"full_{r['rank']}_{r.get('chunk_id','')[:8]}", disabled=True)


if __name__ == "__main__":
    main()

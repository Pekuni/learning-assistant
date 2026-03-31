# CLI: ingest / query subcommands for E2E testing.
import argparse
import json
import subprocess
import sys
from pathlib import Path

from knowledge.config import Config, get_config
from knowledge.ingest import (
    run_ingest,
    run_ingest_with_llm_clean,
    load_cleaned_chunks_from_processed,
    merge_lecture_chunks_into_cleaned_file,
)
from knowledge.ingest.merge_corpus import merge_corpus
from knowledge.index import run_index, run_index_structured
from knowledge.retrieve import run_retrieve, run_retrieve_hybrid
from knowledge.generate import run_generate


def cmd_render_pages(args: argparse.Namespace, config: Config) -> None:
    """将 PDF 每页渲染为整页 PNG，写入 _mineru_out/<stem>/pages/page_000.png 并生成 page_index.json。"""
    from knowledge.ingest.pdf_page_render import render_pdf_pages_to_png

    pdf = Path(args.pdf).resolve()
    out = Path(args.out_dir).resolve() if args.out_dir else None
    summary = render_pdf_pages_to_png(
        pdf_path=pdf,
        output_base=out,
        dpi=float(args.dpi),
    )
    print(f"已渲染 {summary['page_count']} 页")
    print(f"PNG 目录: {summary['pages_dir']}")
    print(f"索引文件: {summary['page_index_path']}")


def cmd_ingest(args: argparse.Namespace, config: Config) -> None:
    if getattr(args, "index", False):
        print(
            "错误: ingest 已不再支持 --index。请先合并语料再建索引，例如:\n"
            "  python -m knowledge merge-corpus\n"
            "  python -m knowledge index",
            file=sys.stderr,
        )
        sys.exit(2)
    docs_dir = Path(args.docs_dir) if args.docs_dir else config.docs_dir
    if getattr(args, "llm_clean", False):
        book_id = getattr(args, "book_id", None)
        chunks = run_ingest_with_llm_clean(
            docs_dir=docs_dir,
            use_mineru=args.mineru,
            show_progress=True,
            config=config,
            save_to_processed=True,
            sub_chunk_max_chars=getattr(args, "sub_chunk_max_chars", None),
            book_id=book_id,
        )
        print(f"Ingest (LLM clean): {len(chunks)} structured chunks from {docs_dir}")
        if not chunks:
            return
        if book_id:
            print(
                "已写入 corpus/textbook/。下一步请执行: python -m knowledge merge-corpus"
                "（再按需 merge-enriched / index）"
            )
    else:
        chunks = run_ingest(
            docs_dir=docs_dir,
            use_mineru=args.mineru,
            show_progress=True,
            config=config,
        )
        print(f"Ingest: {len(chunks)} chunks from {docs_dir}")
        if not chunks:
            return


def cmd_index(args: argparse.Namespace, config: Config) -> None:
    """从 data/processed/cleaned_chunks.json 读取清洗后的块并建索引（向量 + RAPTOR + BM25）。"""
    chunks = load_cleaned_chunks_from_processed(config=config)
    if not chunks:
        print(
            "未找到 data/processed/cleaned_chunks.json。单批清洗请运行: "
            "python -m knowledge ingest --llm-clean；若使用 --book-id 请先: "
            "python -m knowledge merge-corpus"
        )
        return
    print(f"已加载 {len(chunks)} 条清洗块，开始建索引...")
    n = run_index_structured(chunks, show_progress=True, config=config)
    print(f"Index: {n} documents (leaves + RAPTOR) written to {config.chroma_dir}")


def cmd_query(args: argparse.Namespace, config: Config) -> None:
    query = args.query or "什么是强化学习？"
    corpus = getattr(args, "corpus", None) or None
    if getattr(args, "hybrid", False):
        docs = run_retrieve_hybrid(query, k=args.k, config=config, corpus=corpus)
    else:
        docs = run_retrieve(query, k=args.k, config=config, corpus=corpus)
    print(f"Retrieve: {len(docs)} docs for query: {query!r}")
    if not docs:
        print("No documents found. Run ingest + index first.")
        return
    answer, sources = run_generate(query, docs, config=config)
    print("\n--- Answer ---")
    print(answer)
    print("\n--- Sources ---")
    for s in sources:
        print(f"  - {s}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Knowledge RAG pipeline CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    # ingest
    p_ingest = sub.add_parser("ingest", help="加载、切块与清洗（不写向量库；建索引请用 merge-corpus 再 index）")
    p_ingest.add_argument("--docs-dir", type=str, default=None, help="Documents directory")
    p_ingest.add_argument("--no-mineru", action="store_false", dest="mineru", help="Skip MinerU PDF conversion")
    p_ingest.add_argument(
        "--llm-clean",
        action="store_true",
        dest="llm_clean",
        help="LLM 清洗，产出 structured chunks（写入 processed/corpus/textbook/ 若带 --book-id）",
    )
    p_ingest.add_argument("--sub-chunk", type=int, default=None, dest="sub_chunk_max_chars", metavar="N", help="大块内子块最大字符数，超过则再切子块（默认 0 不切）。可用环境变量 SUB_CHUNK_MAX_CHARS")
    p_ingest.add_argument(
        "--book-id",
        type=str,
        default=None,
        help="教科书批次 ID（仅 --llm-clean）：写入 data/processed/corpus/textbook/cleaned_<id>.json（需再 merge-corpus）",
    )
    p_ingest.add_argument(
        "--index",
        action="store_true",
        help="已移除：若指定则报错退出；请使用 merge-corpus 与 index",
    )
    p_merge_corpus = sub.add_parser(
        "merge-corpus",
        help="合并 corpus/textbook 与 corpus/lecture（及旧路径）为 data/processed/cleaned_chunks.json",
    )
    p_merge_corpus.add_argument("--processed-dir", type=str, default=None, help="processed 目录，默认 data/processed")
    p_merge_books = sub.add_parser(
        "merge-cleaned-books",
        help="已委托 merge-corpus：合并课本/讲义分片为 cleaned_chunks.json",
    )
    p_merge_books.add_argument("--processed-dir", type=str, default=None, help="processed 目录，默认 data/processed")
    p_scan = sub.add_parser(
        "scan-sources",
        help="对比 data/sources 或 data/raw 下资料目录与 source_state.json（教师端上传不走此命令）",
    )
    p_scan.add_argument("--json", action="store_true", help="输出 JSON")
    p_scan.add_argument(
        "--mark-seen",
        action="store_true",
        help="将当前磁盘指纹写入 source_state.json（处理完变更后执行，避免重复提示）",
    )
    p_scan.add_argument("--state-path", type=str, default=None, help="状态文件路径，默认 data/processed/source_state.json")
    p_ingest_chg = sub.add_parser(
        "ingest-changed-sources",
        help="仅对 scan-sources 判定有变更的 raw 目录执行 ingest --llm-clean --book-id（再合并 cleaned）",
    )
    p_ingest_chg.add_argument("--dry-run", action="store_true", help="只打印建议命令，不调用 LLM")
    p_ingest_chg.add_argument("--index", action="store_true", help="全部 ingest 合并后对 cleaned_chunks.json 全量建索引")
    p_ingest_chg.add_argument(
        "--kind",
        choices=["all", "textbook", "lecture"],
        default="all",
        help="只处理教科书或讲座目录",
    )
    p_ingest_chg.add_argument(
        "--mark-seen",
        action="store_true",
        help="成功后写入 source_state.json（与 scan-sources --mark-seen 相同）",
    )
    p_ingest_chg.add_argument("--state-path", type=str, default=None, help="状态文件路径")
    p_ingest_chg.add_argument("--no-mineru", action="store_false", dest="mineru", help="跳过 MinerU")
    p_ingest_chg.add_argument("--sub-chunk", type=int, default=None, dest="sub_chunk_max_chars", metavar="N", help="子块最大字符数")
    p_data_sources = sub.add_parser(
        "data-sources",
        help="资料根目录登记（SQLite）与推荐子目录初始化；详见 data/README.md",
    )
    ds_sub = p_data_sources.add_subparsers(dest="ds_command", required=True)
    ds_sub.add_parser("init-dirs", help="创建推荐的 data/ 子目录并初始化 sources_registry 表结构")
    ds_sub.add_parser("sync", help="扫描 data/sources 与 data/raw 下教科书/讲义目录，写入登记库")
    ds_sub.add_parser("list", help="打印登记库中的资料根目录")
    p_ds_add = ds_sub.add_parser("add", help="手工登记一条（便于先记计划再放文件）")
    p_ds_add.add_argument("--kind", required=True, choices=["textbook", "lecture"], help="类型")
    p_ds_add.add_argument("--id", required=True, dest="source_id", help="与 --book-id 一致的 id")
    p_ds_add.add_argument(
        "--path",
        required=True,
        dest="rel_path",
        help="相对项目根的路径，如 data/raw/textbooks/my_book/raw",
    )
    p_ds_add.add_argument("--title", default=None, help="可选标题")
    p_ds_add.add_argument("--notes", default=None, help="可选备注")
    # index: read cleaned_chunks.json and build index
    p_index = sub.add_parser("index", help="Load cleaned_chunks.json from data/processed and build index (vector+RAPTOR+BM25)")
    # query
    p_query = sub.add_parser("query", help="Retrieve + generate answer")
    p_query.add_argument("--query", "-q", type=str, default=None, help="Question")
    p_query.add_argument("--k", type=int, default=None, help="Top-k (default from config)")
    p_query.add_argument("--hybrid", action="store_true", help="Use hybrid retrieval (vector + BM25)")
    p_query.add_argument(
        "--corpus",
        type=str,
        default=None,
        help="限定语料分区（textbook、lecture_slide 等），需索引 metadata 含 corpus",
    )
    p_export_lec = sub.add_parser(
        "export-enriched-lecture",
        help="将 *.enriched.json 转为 structured chunk 并写入 corpus/lecture/<id>.json",
    )
    p_export_lec.add_argument("--processed-dir", type=str, default=None, help="processed 目录，默认 data/processed")
    p_export_lec.add_argument(
        "--enriched-dir",
        type=str,
        default=None,
        help="仅扫描该目录下（递归）*.enriched.json；省略则与 merge-enriched 相同默认两处",
    )
    p_merge = sub.add_parser(
        "merge-enriched",
        help="导出 enriched → corpus/lecture/ 并执行 merge-corpus（写入 cleaned_chunks.json）。可用 --legacy 恢复旧合并逻辑",
    )
    p_merge.add_argument(
        "--legacy",
        action="store_true",
        help="旧行为：直接读 enriched 并入 cleaned_chunks.json（不写 corpus/lecture 分片）",
    )
    p_merge.add_argument(
        "--no-replace-lecture",
        action="store_true",
        help="（仅 --legacy）不移除已有 corpus=lecture_slide 的块",
    )
    p_merge.add_argument("--processed-dir", type=str, default=None, help="processed 目录，默认 data/processed")
    p_merge.add_argument(
        "--enriched-dir",
        type=str,
        default=None,
        help="仅扫描该目录下（递归）*.enriched.json；省略则合并 transcripts/enriched 与 processed/ppt 两处",
    )
    p_retrieve_ui = sub.add_parser("retrieve-ui", help="Launch retrieval debug UI (Streamlit)")
    p_pages = sub.add_parser(
        "render-pages",
        help="将 PDF 每页导出为整页 PNG（page_000.png 起，0 基页码），写入 _mineru_out/<stem>/pages/ 与 page_index.json",
    )
    p_pages.add_argument("--pdf", "-p", type=str, required=True, help="输入 PDF 路径")
    p_pages.add_argument(
        "--out-dir",
        "-o",
        type=str,
        default=None,
        help="输出根目录（默认：与 PDF 同目录下的 _mineru_out，即 .../_mineru_out/<stem>/）",
    )
    p_pages.add_argument("--dpi", type=float, default=150.0, help="渲染 DPI，默认 150")
    sub.add_parser(
        "align-ui",
        help="启动语音稿与幻灯片按页对齐界面（复制字稿片段粘贴到每页）",
    )
    p_lc = sub.add_parser(
        "lecture-chain",
        help="讲义链：render-pdf（可选）→ scaffold → vision → sync-alignment（可选）→ llm；或 run-all",
    )
    lc_sub = p_lc.add_subparsers(dest="lc_command", required=True)

    p_rpdf = lc_sub.add_parser(
        "render-pdf",
        help="将 PDF 按页渲染为 PNG，默认写入 data/processed/ppt/<stem>/pages/（0 基页码，供 scaffold）",
    )
    p_rpdf.add_argument("--pdf", "-p", type=str, required=True, help="输入 PDF 路径（相对项目根或绝对路径）")
    p_rpdf.add_argument("--repo-root", type=str, default=None, help="项目根目录")
    p_rpdf.add_argument("--dpi", type=float, default=150.0, help="渲染 DPI，默认 150")
    p_rpdf.add_argument(
        "--output-base",
        type=str,
        default=None,
        help="输出根目录（其下会创建 <PDF stem>/pages/），默认 data/processed/ppt",
    )
    p_rpdf.add_argument(
        "--pattern",
        type=str,
        default=None,
        dest="filename_pattern",
        metavar="FMT",
        help='文件名格式，须含 {idx}，默认 page_{idx:03d}.png（与 scaffold 一致）',
    )

    p_scaff = lc_sub.add_parser(
        "scaffold",
        help="根据 pages 目录生成 enriched 模板（slide / 字稿为空，transcript_status=pending）",
    )
    p_scaff.add_argument("--lecture-stem", type=str, required=True, help="讲义 stem，用于默认输出文件名")
    p_scaff.add_argument("--pages-dir", type=str, required=True, help="含 page_*.png 的目录（相对项目根或绝对路径）")
    p_scaff.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="输出 enriched.json（默认 data/processed/ppt/<lecture-stem>/<lecture-stem>.enriched.json）",
    )
    p_scaff.add_argument("--repo-root", type=str, default=None, help="项目根目录（默认 knowledge 包上级）")
    p_scaff.add_argument(
        "--source-alignment",
        type=str,
        default=None,
        help="可选：将使用的 alignment 相对路径写入 JSON（仅元数据，不读文件）",
    )

    p_vis = lc_sub.add_parser("vision", help="豆包视觉填充各页 slide_description")
    p_vis.add_argument("--enriched", "-e", type=str, required=True, help="enriched.json 路径")
    p_vis.add_argument("--repo-root", type=str, default=None)
    p_vis.add_argument("--limit", type=int, default=None, metavar="N")
    p_vis.add_argument("--resume", action="store_true")
    p_vis.add_argument("--force", action="store_true", help="与 --resume 联用时仍重跑视觉")
    p_vis.add_argument("--max-retries", type=int, default=5)

    p_syn = lc_sub.add_parser("sync-alignment", help="从 alignment v2 写入 raw_annotation 并重算 transcript_status")
    p_syn.add_argument("--enriched", "-e", type=str, required=True)
    p_syn.add_argument("--alignment", "-a", type=str, required=True, help="alignment.json（version 2）")
    p_syn.add_argument("--repo-root", type=str, default=None)

    p_llm = lc_sub.add_parser("llm", help="DeepSeek 清洗口述与教学讲解（需已有 slide_description）")
    p_llm.add_argument("--enriched", "-e", type=str, required=True)
    p_llm.add_argument("--repo-root", type=str, default=None)
    p_llm.add_argument("--context-pages", type=int, default=0, help="注入前 N 页摘要（要点+清洗稿截断）")
    p_llm.add_argument("--limit", type=int, default=None, metavar="N")
    p_llm.add_argument("--resume", action="store_true")
    p_llm.add_argument("--max-retries", type=int, default=5)

    p_all = lc_sub.add_parser(
        "run-all",
        help="顺序：vision → 若提供 -a 则 sync-alignment → llm（需已有 scaffold 的 enriched）",
    )
    p_all.add_argument("--enriched", "-e", type=str, required=True)
    p_all.add_argument("--alignment", "-a", type=str, default=None)
    p_all.add_argument("--repo-root", type=str, default=None)
    p_all.add_argument("--context-pages", type=int, default=0)
    p_all.add_argument("--vision-limit", type=int, default=None)
    p_all.add_argument("--vision-resume", action="store_true")
    p_all.add_argument("--vision-force", action="store_true")
    p_all.add_argument("--llm-limit", type=int, default=None)
    p_all.add_argument("--llm-resume", action="store_true")
    p_all.add_argument("--max-retries", type=int, default=5)

    p_batch = lc_sub.add_parser(
        "batch-from-raw",
        help="扫描 data/raw/ppt 下 PDF：对新增项 render-pdf → scaffold → vision → llm（跳过字稿对齐）",
    )
    p_batch.add_argument("--repo-root", type=str, default=None)
    p_batch.add_argument(
        "--raw-dir",
        type=str,
        default="data/raw/ppt",
        dest="batch_raw_dir",
        help="原始 PDF 目录（相对项目根），默认 data/raw/ppt",
    )
    p_batch.add_argument(
        "--recursive",
        action="store_true",
        help="递归扫描子目录中的 *.pdf（默认仅当前目录一层）",
    )
    p_batch.add_argument("--dry-run", action="store_true", help="只列出待处理/跳过，不执行")
    p_batch.add_argument("--force", action="store_true", help="即使已有 enriched 也重跑全流程")
    p_batch.add_argument("--dpi", type=float, default=150.0)
    p_batch.add_argument("--context-pages", type=int, default=0)
    p_batch.add_argument("--fail-fast", action="store_true", help="遇错即停止（默认继续处理后续 PDF）")
    p_batch.add_argument("--vision-resume", action="store_true")
    p_batch.add_argument("--llm-resume", action="store_true")
    p_batch.add_argument("--vision-force", action="store_true")
    p_batch.add_argument("--max-retries", type=int, default=5)

    p_tb = sub.add_parser(
        "textbook-chain",
        help="课本链：subset-pdf → mineru → caption-images → inline-md；或 run-md-pipeline",
    )
    tb_sub = p_tb.add_subparsers(dest="tb_command", required=True)

    p_tbsub = tb_sub.add_parser("subset-pdf", help="Phase0：按 1-based 页码导出子 PDF 到 processed/textbooks/work")
    p_tbsub.add_argument("--pdf", "-p", type=str, required=True)
    p_tbsub.add_argument("--stem", type=str, required=True, help="书名 stem，用于输出文件名")
    p_tbsub.add_argument("--pages", type=str, required=True, help="页码，如 10-200 或 1,3,5-10（1-based）")
    p_tbsub.add_argument("--output", "-o", type=str, default=None)
    p_tbsub.add_argument("--repo-root", type=str, default=None)

    p_tbm = tb_sub.add_parser("mineru", help="Phase1：MinerU 输出到 data/processed/textbooks/_mineru_out/<stem>/")
    p_tbm.add_argument("--pdf", "-p", type=str, required=True)
    p_tbm.add_argument("--stem", type=str, default=None, help="输出子目录名；子集 PDF 时必须指定原书名")
    p_tbm.add_argument(
        "--page-ranges",
        type=str,
        default=None,
        dest="mineru_page_ranges",
        help="仅 MinerU 云端 API：页码范围，如 2,4-6（已设置 MINERU_API 时生效）",
    )
    p_tbm.add_argument(
        "--local-mineru",
        action="store_true",
        help="强制使用本机 mineru CLI（忽略环境变量 MINERU_API）",
    )
    p_tbm.add_argument("--repo-root", type=str, default=None)

    p_tbc = tb_sub.add_parser("caption-images", help="Phase2：ARK 视觉生成 image_captions.json")
    p_tbc.add_argument("--stem", type=str, required=True)
    p_tbc.add_argument("--repo-root", type=str, default=None)
    p_tbc.add_argument("--limit", type=int, default=None)
    p_tbc.add_argument("--resume", action="store_true")
    p_tbc.add_argument("--force", action="store_true")
    p_tbc.add_argument("--max-retries", type=int, default=5)
    p_tbc.add_argument(
        "--caption-context-lines",
        type=int,
        default=None,
        dest="caption_context_lines",
        help="插图前后各取多少行 Markdown 一并送入视觉 prompt（默认 3；0 表示不要上下文）",
    )
    p_tbc.add_argument(
        "--caption-context-before",
        type=int,
        default=None,
        dest="caption_context_before",
        help="仅前侧行数（覆盖 --caption-context-lines 的「前」半）",
    )
    p_tbc.add_argument(
        "--caption-context-after",
        type=int,
        default=None,
        dest="caption_context_after",
        help="仅后侧行数（覆盖 --caption-context-lines 的「后」半）",
    )

    p_tbi = tb_sub.add_parser("inline-md", help="Phase3：替换图片链接，写入 complete/<stem>-Complete.md")
    p_tbi.add_argument("--stem", type=str, required=True)
    p_tbi.add_argument("--repo-root", type=str, default=None)

    p_tbsync = tb_sub.add_parser(
        "sync-clean-result",
        help="将 data/processed/corpus/textbook/cleaned_<book_id>.json 复制到 textbooks/clean-result/",
    )
    p_tbsync.add_argument("--book-id", type=str, required=True, dest="book_id")
    p_tbsync.add_argument("--repo-root", type=str, default=None)

    p_tbr = tb_sub.add_parser("run-md-pipeline", help="串联 Phase0（可选）→1→2→3")
    p_tbr.add_argument("--pdf", "-p", type=str, required=True)
    p_tbr.add_argument("--stem", type=str, required=True)
    p_tbr.add_argument("--pages", type=str, default=None, help="若指定则先执行 subset-pdf（1-based）")
    p_tbr.add_argument(
        "--mineru-page-ranges",
        type=str,
        default=None,
        help="未使用 --pages 时：传给 MinerU 云端的页码范围（如 10-200）",
    )
    p_tbr.add_argument(
        "--local-mineru",
        action="store_true",
        help="Phase1 强制本机 mineru CLI",
    )
    p_tbr.add_argument("--repo-root", type=str, default=None)
    p_tbr.add_argument("--caption-limit", type=int, default=None)
    p_tbr.add_argument("--caption-resume", action="store_true")
    p_tbr.add_argument("--caption-force", action="store_true")
    p_tbr.add_argument("--max-retries", type=int, default=5)
    p_tbr.add_argument(
        "--caption-context-lines",
        type=int,
        default=None,
        dest="caption_context_lines",
        help="Phase2：插图前后各几行 md 送入 ARK（默认 3）",
    )

    args = parser.parse_args()
    config = get_config()
    if args.command == "ingest":
        cmd_ingest(args, config)
    elif args.command == "index":
        cmd_index(args, config)
    elif args.command == "query":
        cmd_query(args, config)
    elif args.command == "retrieve-ui":
        cmd_retrieve_ui(args, config)
    elif args.command == "render-pages":
        cmd_render_pages(args, config)
    elif args.command == "align-ui":
        cmd_align_ui(args, config)
    elif args.command == "lecture-chain":
        cmd_lecture_chain(args, config)
    elif args.command == "textbook-chain":
        cmd_textbook_chain(args, config)
    elif args.command == "merge-corpus":
        cmd_merge_corpus(args, config)
    elif args.command == "export-enriched-lecture":
        cmd_export_enriched_lecture(args, config)
    elif args.command == "merge-enriched":
        cmd_merge_enriched(args, config)
    elif args.command == "merge-cleaned-books":
        cmd_merge_cleaned_books(args, config)
    elif args.command == "scan-sources":
        cmd_scan_sources(args, config)
    elif args.command == "ingest-changed-sources":
        cmd_ingest_changed_sources(args, config)
    elif args.command == "data-sources":
        cmd_data_sources(args, config)


def cmd_lecture_chain(args: argparse.Namespace, config: Config) -> None:
    """讲义 render-pdf / scaffold / vision / sync / llm / run-all。"""
    from knowledge.lecture_chain import run_all
    from knowledge.lecture_chain.io_utils import posix_rel
    from knowledge.ingest.enriched_locations import default_scaffold_enriched_path
    from knowledge.lecture_chain.phase0_render_pdf import run_render_pdf_to_pages
    from knowledge.lecture_chain.phase1_scaffold import run_scaffold
    from knowledge.lecture_chain.phase2_sync import run_sync_alignment
    from knowledge.lecture_chain.phase2_vision import run_vision_phase
    from knowledge.lecture_chain.phase3_llm import run_llm_phase

    root = Path(args.repo_root).resolve() if getattr(args, "repo_root", None) else config.project_root
    cmd = args.lc_command

    if cmd == "render-pdf":
        pdf = Path(args.pdf).expanduser()
        if not pdf.is_absolute():
            pdf = (root / pdf).resolve()
        else:
            pdf = pdf.resolve()
        ob = getattr(args, "output_base", None)
        output_base = Path(ob).expanduser() if ob else None
        if output_base is not None and not output_base.is_absolute():
            output_base = (root / output_base).resolve()
        pat = getattr(args, "filename_pattern", None) or "page_{idx:03d}.png"
        summary = run_render_pdf_to_pages(
            pdf,
            repo_root=root,
            output_base=output_base,
            dpi=float(args.dpi),
            filename_pattern=pat,
        )
        print(f"已渲染 {summary['page_count']} 页")
        print(f"页图目录: {summary['pages_dir']}")
        print(f"索引文件: {summary['page_index_path']}")
        return

    if cmd == "scaffold":
        pages = Path(args.pages_dir).expanduser()
        if not pages.is_absolute():
            pages = (root / pages).resolve()
        else:
            pages = pages.resolve()
        out = (
            Path(args.output).expanduser().resolve()
            if args.output
            else default_scaffold_enriched_path(root, args.lecture_stem)
        )
        src = args.source_alignment
        if src:
            sp = Path(src).expanduser()
            if sp.is_absolute():
                src = posix_rel(root, sp.resolve())
            else:
                src = posix_rel(root, (root / sp).resolve())
        path = run_scaffold(
            repo_root=root,
            lecture_stem=args.lecture_stem,
            pages_dir=pages,
            output_path=out,
            source_alignment=src,
        )
        print(f"完成: {path}")
        return

    def _resolve_enriched(p: str) -> Path:
        ep = Path(p).expanduser()
        if not ep.is_absolute():
            ep = (root / ep).resolve()
        else:
            ep = ep.resolve()
        return ep

    if cmd == "vision":
        path = run_vision_phase(
            _resolve_enriched(args.enriched),
            repo_root=root,
            config=config,
            limit=args.limit,
            resume=args.resume,
            max_retries=max(1, int(args.max_retries)),
            force=bool(getattr(args, "force", False)),
        )
        print(f"完成: {path}")
        return

    if cmd == "sync-alignment":
        align = Path(args.alignment).expanduser()
        if not align.is_absolute():
            align = (root / align).resolve()
        else:
            align = align.resolve()
        path = run_sync_alignment(_resolve_enriched(args.enriched), align, repo_root=root, config=config)
        print(f"完成: {path}")
        return

    if cmd == "llm":
        path = run_llm_phase(
            _resolve_enriched(args.enriched),
            repo_root=root,
            config=config,
            context_pages=max(0, int(args.context_pages)),
            limit=args.limit,
            resume=args.resume,
            max_retries=max(1, int(args.max_retries)),
        )
        print(f"完成: {path}")
        return

    if cmd == "batch-from-raw":
        from knowledge.lecture_chain.batch_from_raw import run_batch_from_raw

        raw_rel = Path(getattr(args, "batch_raw_dir", "data/raw/ppt"))
        rc = run_batch_from_raw(
            root,
            raw_relative=raw_rel,
            recursive=bool(getattr(args, "recursive", False)),
            dry_run=bool(args.dry_run),
            force=bool(args.force),
            dpi=float(args.dpi),
            context_pages=int(args.context_pages),
            continue_on_error=not bool(getattr(args, "fail_fast", False)),
            vision_resume=bool(getattr(args, "vision_resume", False)),
            llm_resume=bool(getattr(args, "llm_resume", False)),
            vision_force=bool(getattr(args, "vision_force", False)),
            max_retries=max(1, int(args.max_retries)),
            config=config,
        )
        raise SystemExit(rc)

    if cmd == "run-all":
        align_path = None
        if getattr(args, "alignment", None):
            ap = Path(args.alignment).expanduser()
            if not ap.is_absolute():
                ap = (root / ap).resolve()
            else:
                ap = ap.resolve()
            align_path = ap
        path = run_all(
            _resolve_enriched(args.enriched),
            alignment_path=align_path,
            repo_root=root,
            config=config,
            context_pages=max(0, int(args.context_pages)),
            vision_limit=args.vision_limit,
            vision_resume=bool(getattr(args, "vision_resume", False)),
            vision_force=bool(getattr(args, "vision_force", False)),
            llm_limit=args.llm_limit,
            llm_resume=bool(getattr(args, "llm_resume", False)),
            max_retries=max(1, int(args.max_retries)),
        )
        print(f"完成: {path}")
        return

    raise ValueError(f"未知 lecture-chain 子命令: {cmd!r}")


def cmd_textbook_chain(args: argparse.Namespace, config: Config) -> None:
    from knowledge.textbook_chain import copy_cleaned_book_json, run_md_pipeline
    from knowledge.textbook_chain.phase0_pdf_subset import run_subset_pdf
    from knowledge.textbook_chain.phase1_mineru import run_mineru_for_textbook
    from knowledge.textbook_chain.phase2_image_caption import run_caption_images
    from knowledge.textbook_chain.phase3_md_inline import run_inline_md

    root = Path(args.repo_root).resolve() if getattr(args, "repo_root", None) else config.project_root
    cmd = args.tb_command

    def _rpdf(p: str) -> Path:
        pdf = Path(p).expanduser()
        return pdf.resolve() if pdf.is_absolute() else (root / pdf).resolve()

    if cmd == "subset-pdf":
        out = None
        if getattr(args, "output", None):
            out = Path(args.output).expanduser()
            if not out.is_absolute():
                out = (root / out).resolve()
            else:
                out = out.resolve()
        path = run_subset_pdf(
            _rpdf(args.pdf),
            repo_root=root,
            pages_spec=args.pages,
            stem=args.stem,
            output_path=out,
        )
        print(f"完成: {path}")
        return

    if cmd == "mineru":
        stem = getattr(args, "stem", None) or None
        paths = run_mineru_for_textbook(
            _rpdf(args.pdf),
            repo_root=root,
            output_stem=stem,
            page_ranges=getattr(args, "mineru_page_ranges", None),
            use_local_cli=bool(getattr(args, "local_mineru", False)),
        )
        print(f"完成，md 文件数: {len(paths)}")
        return

    if cmd == "caption-images":
        ccl = getattr(args, "caption_context_lines", None)
        ccb = getattr(args, "caption_context_before", None)
        cca = getattr(args, "caption_context_after", None)
        if ccl is not None and ccb is None and cca is None:
            ccb, cca = int(ccl), int(ccl)
        path = run_caption_images(
            repo_root=root,
            stem=args.stem,
            limit=args.limit,
            resume=bool(getattr(args, "resume", False)),
            force=bool(getattr(args, "force", False)),
            max_retries=max(1, int(args.max_retries)),
            context_lines_before=ccb,
            context_lines_after=cca,
        )
        print(f"完成: {path}")
        return

    if cmd == "inline-md":
        path = run_inline_md(repo_root=root, stem=args.stem)
        print(f"完成: {path}")
        return

    if cmd == "sync-clean-result":
        dest = copy_cleaned_book_json(root, args.book_id)
        if dest is None:
            print(f"未找到 textbooks/chunks/cleaned_{args.book_id}.json，请先 ingest --llm-clean --book-id")
        else:
            print(f"已复制: {dest}")
        return

    if cmd == "run-md-pipeline":
        pages = getattr(args, "pages", None)
        pages_spec = pages.strip() if isinstance(pages, str) and pages.strip() else None
        ccl = getattr(args, "caption_context_lines", None)
        path = run_md_pipeline(
            _rpdf(args.pdf),
            repo_root=root,
            stem=args.stem,
            pages_spec=pages_spec,
            caption_limit=getattr(args, "caption_limit", None),
            caption_resume=bool(getattr(args, "caption_resume", False)),
            caption_force=bool(getattr(args, "caption_force", False)),
            max_retries=max(1, int(args.max_retries)),
            use_local_mineru=bool(getattr(args, "local_mineru", False)),
            mineru_page_ranges=getattr(args, "mineru_page_ranges", None),
            caption_context_lines=ccl,
        )
        print(f"完成: {path}")
        return

    raise ValueError(f"未知 textbook-chain 子命令: {cmd!r}")


def cmd_data_sources(args: argparse.Namespace, config: Config) -> None:
    from knowledge.ingest.data_sources_db import (
        add_manual,
        connect,
        init_schema,
        list_roots,
        registry_db_path,
        sync_from_filesystem,
    )

    root = config.project_root
    cmd = args.ds_command
    if cmd == "init-dirs":
        data = config.data_dir
        for sub in (
            data / "metadata",
            data / "transcripts" / "alignments",
            data / "transcripts" / "enriched",
            data / "processed",
            data / "processed" / "textbooks" / "work",
            data / "processed" / "textbooks" / "_mineru_out",
            data / "processed" / "textbooks" / "complete",
            data / "processed" / "corpus" / "textbook",
            data / "processed" / "corpus" / "lecture",
            data / "processed" / "textbooks" / "clean-result",
            data / "vector_db",
            data / "course",
            data / "uploads",
            data / "raw" / "textbooks",
            data / "raw" / "ppt",
            data / "raw" / "transcripts",
            data / "sources" / "textbooks",
            data / "sources" / "lectures",
        ):
            sub.mkdir(parents=True, exist_ok=True)
        conn = connect(config)
        init_schema(conn)
        conn.close()
        print(f"已创建/确认目录结构；登记库: {registry_db_path(config)}")
        print("说明见项目内 data/README.md")
        return
    if cmd == "sync":
        n = sync_from_filesystem(root, config=config)
        print(f"已同步 {n} 条资料根目录 → {registry_db_path(config)}")
        return
    if cmd == "list":
        conn = connect(config)
        init_schema(conn)
        rows = list_roots(conn)
        conn.close()
        if not rows:
            print("（登记库为空，可先 data-sources sync 或 data-sources add）")
            return
        for r in rows:
            print(
                f"[{r['kind']}] {r['source_id']}\n"
                f"  path: {r['rel_path']}\n"
                f"  files: {r['file_count']}  updated: {r['updated_at']}"
            )
            if r.get("title"):
                print(f"  title: {r['title']}")
        return
    if cmd == "add":
        add_manual(
            root,
            rel_path=args.rel_path.replace("\\", "/"),
            kind=args.kind,
            source_id=args.source_id,
            title=args.title,
            notes=args.notes,
            config=config,
        )
        print(f"已登记: {args.rel_path} ({args.kind} / {args.source_id})")
        return


def cmd_scan_sources(args: argparse.Namespace, config: Config) -> None:
    from knowledge.ingest.source_scan import (
        build_state_from_disk,
        default_state_path,
        save_state,
        scan_manual_sources,
    )

    repo_root = config.project_root
    state_path = Path(args.state_path).resolve() if args.state_path else default_state_path(config)
    deltas, _ = scan_manual_sources(repo_root, config=config, state_path=state_path)
    if args.mark_seen:
        save_state(state_path, build_state_from_disk(repo_root, config=config))
    if args.json:
        payload = {
            "state_path": str(state_path),
            "mark_seen": bool(args.mark_seen),
            "any_changes": any(d.has_changes for d in deltas),
            "roots": [d.to_dict(repo_root) for d in deltas],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if args.mark_seen:
        print(f"已写入指纹: {state_path}")
    if not any(d.has_changes for d in deltas):
        print("未发现相对上次记录的变更（data/sources/.../raw）。")
        print(f"指纹文件: {state_path}")
        return
    for d in deltas:
        if not d.has_changes:
            continue
        label = "教科书" if d.kind == "textbook" else "讲座"
        print(f"\n[{label}] {d.source_id}  ←  {d.raw_dir}")
        if d.new:
            print("  新增:", ", ".join(Path(p).name for p in d.new))
        if d.modified:
            print("  变更:", ", ".join(Path(p).name for p in d.modified))
        if d.removed:
            print("  删除:", ", ".join(Path(p).name for p in d.removed))
        print(f"  未改动文件数: {d.unchanged_count}")
    print(f"\n指纹文件: {state_path}")
    print("处理完成后可执行: python -m knowledge scan-sources --mark-seen")
    print("或一键: python -m knowledge ingest-changed-sources [--index]")


def cmd_ingest_changed_sources(args: argparse.Namespace, config: Config) -> None:
    from knowledge.ingest.source_scan import (
        build_state_from_disk,
        default_state_path,
        save_state,
        scan_manual_sources,
    )

    repo_root = config.project_root
    state_path = Path(args.state_path).resolve() if args.state_path else default_state_path(config)
    deltas, _ = scan_manual_sources(repo_root, config=config, state_path=state_path)
    kind = args.kind
    todo = [d for d in deltas if d.has_changes and (kind == "all" or d.kind == kind)]
    if not todo:
        print("无变更（相对 source_state.json），无需 ingest。")
        return
    for d in todo:
        label = "教科书" if d.kind == "textbook" else "讲座"
        print(f"\n[{label}] {d.source_id}  {d.raw_dir}")
        if args.dry_run:
            print(
                f"  python -m knowledge ingest --llm-clean --book-id {d.source_id} "
                f"--docs-dir {d.raw_dir}"
            )
            continue
        chunks = run_ingest_with_llm_clean(
            docs_dir=d.raw_dir,
            use_mineru=args.mineru,
            show_progress=True,
            config=config,
            save_to_processed=True,
            sub_chunk_max_chars=getattr(args, "sub_chunk_max_chars", None),
            book_id=d.source_id,
        )
        print(f"  已生成 {len(chunks)} 条（已写入 corpus/textbook/）")
    if args.dry_run:
        if args.index:
            print("\n（dry-run）完成后可: python -m knowledge merge-corpus 然后 python -m knowledge index")
        return
    if todo and not args.dry_run:
        try:
            path, n_tb, n_le, total = merge_corpus(config=config)
            print(f"\n已 merge-corpus → {path}（课本 {n_tb} + 讲义 {n_le} = {total} 条）")
        except FileNotFoundError as e:
            print(f"\nmerge-corpus 跳过: {e}")
    if args.index:
        chunks = load_cleaned_chunks_from_processed(config=config)
        if not chunks:
            print("未找到 cleaned_chunks.json，请先 merge-corpus。")
            return
        print(f"\n全量建索引，共 {len(chunks)} 条清洗块…")
        n = run_index_structured(chunks, show_progress=True, config=config)
        print(f"Index: {n} documents (leaves + RAPTOR) → {config.chroma_dir}")
    if args.mark_seen:
        save_state(state_path, build_state_from_disk(repo_root, config=config))
        print(f"已更新指纹: {state_path}")


def cmd_merge_corpus(args: argparse.Namespace, config: Config) -> None:
    proc = Path(args.processed_dir).resolve() if args.processed_dir else None
    path, n_tb, n_le, total = merge_corpus(processed_dir=proc, config=config)
    print(
        f"已写入 {path}：课本 {n_tb} 条 + 讲义 {n_le} 条，共 {total} 条。"
        f" 下一步: python -m knowledge index"
    )


def cmd_export_enriched_lecture(args: argparse.Namespace, config: Config) -> None:
    from knowledge.ingest.enriched_to_chunks import export_enriched_lecture_shards

    proc = Path(args.processed_dir).resolve() if args.processed_dir else None
    enr = Path(args.enriched_dir).resolve() if args.enriched_dir else None
    le_dir, n_files, n_chunks = export_enriched_lecture_shards(
        processed_dir=proc,
        enriched_dir=enr,
        config=config,
    )
    print(f"已导出 {n_files} 个文件至 {le_dir}，共 {n_chunks} 条 chunk。下一步: python -m knowledge merge-corpus")


def cmd_merge_cleaned_books(args: argparse.Namespace, config: Config) -> None:
    cmd_merge_corpus(args, config)


def cmd_merge_enriched(args: argparse.Namespace, config: Config) -> None:
    proc = Path(args.processed_dir).resolve() if args.processed_dir else None
    enr = Path(args.enriched_dir).resolve() if args.enriched_dir else None
    if getattr(args, "legacy", False):
        n_keep, n_lec, path = merge_lecture_chunks_into_cleaned_file(
            processed_dir=proc,
            enriched_dir=enr,
            replace_existing_lecture=not args.no_replace_lecture,
            config=config,
        )
        print(f"已写入 {path}（legacy）：保留 {n_keep} 条 + 讲义 {n_lec} 条。请运行: python -m knowledge index")
        return
    from knowledge.ingest.enriched_to_chunks import export_enriched_lecture_shards

    le_dir, n_files, n_chunks = export_enriched_lecture_shards(
        processed_dir=proc,
        enriched_dir=enr,
        config=config,
    )
    print(f"已导出讲义分片至 {le_dir}（{n_files} 文件，{n_chunks} 条）。")
    path, n_tb, n_le, total = merge_corpus(processed_dir=proc, config=config)
    print(
        f"已写入 {path}：课本 {n_tb} 条 + 讲义 {n_le} 条，共 {total} 条。"
        f" 下一步: python -m knowledge index"
    )


def cmd_align_ui(args: argparse.Namespace, config: Config) -> None:
    """启动语音稿与幻灯片按页对齐工具（Streamlit）。"""
    ui_path = Path(__file__).resolve().parent / "tools" / "transcript_align_app.py"
    if not ui_path.is_file():
        print(f"未找到 {ui_path}，请检查安装。")
        return
    try:
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", str(ui_path), "--server.headless", "true"],
            check=True,
        )
    except FileNotFoundError:
        print("未检测到 streamlit，请先安装: pip install streamlit")
        sys.exit(1)


def cmd_retrieve_ui(args: argparse.Namespace, config: Config) -> None:
    """启动检索效果可视化界面（Streamlit）。"""
    ui_path = Path(__file__).resolve().parent / "retrieve" / "retrieve_ui.py"
    if not ui_path.is_file():
        print(f"未找到 {ui_path}，请检查安装。")
        return
    try:
        subprocess.run(
            [sys.executable, "-m", "streamlit", "run", str(ui_path), "--server.headless", "true"],
            check=True,
        )
    except FileNotFoundError:
        print("未检测到 streamlit，请先安装: pip install streamlit")
        sys.exit(1)


if __name__ == "__main__":
    main()

"""
教师上传 PDF：在独立线程中跑 knowledge ingest + 增量索引（append_structured_chunks_to_index）。

与「人工维护 data/sources/.../raw」不同：上传不走 scan-sources / source_state.json，
由 material_jobs 直接解析并写入向量库与 cleaned_chunks 合并。
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from pathlib import Path

logger = logging.getLogger("web_app.teacher_jobs")


def run_material_job_sync(repo_root: Path, job_id: str, course_id: str) -> None:
    """同步执行单个任务（供 asyncio.to_thread 调用；自开 SQLite 连接）。"""
    from web_app import course_db

    conn = course_db.connect(repo_root)
    course_db.init_schema(conn)
    try:
        row = course_db.job_get(conn, job_id)
        if not row or row["status"] != "queued":
            return

        storage = Path(row["storage_path"])
        if not storage.is_file():
            course_db.job_update_status(conn, job_id, "failed", error="文件不存在")
            return

        course_db.job_update_status(conn, job_id, "running")

        tmp = Path(tempfile.mkdtemp(prefix="ingest_"))
        try:
            pdf_copy = tmp / "upload.pdf"
            shutil.copy2(storage, pdf_copy)

            from knowledge.config import get_config
            from knowledge.ingest.pipeline import run_ingest_with_llm_clean
            from knowledge.index.incremental import append_structured_chunks_to_index

            cfg = get_config()
            chunks = run_ingest_with_llm_clean(
                docs_dir=tmp,
                save_to_processed=False,
                show_progress=False,
                config=cfg,
            )
            if not chunks:
                course_db.job_update_status(
                    conn, job_id, "failed", error="未能从 PDF 解析出任何文本块"
                )
                return

            fn = row.get("filename") or "upload.pdf"
            kind = row.get("kind") or "pdf_book"
            for ch in chunks:
                meta = ch.setdefault("metadata", {})
                meta["course_id"] = course_id
                meta["material_job_id"] = job_id
                meta["material_kind"] = kind
                meta["material_source_filename"] = fn

            stats = append_structured_chunks_to_index(
                chunks,
                show_progress=False,
                config=cfg,
                with_raptor=True,
            )
            logger.info(
                "Material job %s done: leaves=%s raptor=%s bm25_total=%s",
                job_id,
                stats.get("n_leaves"),
                stats.get("n_raptor"),
                stats.get("n_bm25_rows"),
            )
            course_db.job_update_status(conn, job_id, "succeeded")
        except Exception as e:
            logger.exception("Material job %s failed", job_id)
            course_db.job_update_status(conn, job_id, "failed", error=str(e)[:2000])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        conn.close()

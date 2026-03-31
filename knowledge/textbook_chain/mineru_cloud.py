"""MinerU 官网云端 API：本地上传 → 轮询 → 下载 zip → 落盘为与 CLI 类似的 ``hybrid_auto/`` 结构。"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, List, Optional

import requests

API_BASE = os.getenv("MINERU_API_BASE", "https://mineru.net/api/v4").rstrip("/")


def _token() -> str:
    return (os.getenv("MINERU_API") or os.getenv("MINERU_API_TOKEN") or "").strip()


def _headers(tok: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {tok}",
        "Accept": "*/*",
    }


def _safe_data_id(stem: str) -> str:
    s = re.sub(r"[^0-9A-Za-z._-]", "_", stem.strip())[:128]
    return s or "doc"


def _find_full_md(root: Path) -> Optional[Path]:
    for p in root.rglob("full.md"):
        if p.is_file():
            return p
    return None


def _extract_zip_to_stem_layout(
    zip_path: Path,
    dest_stem_dir: Path,
    stem: str,
) -> List[Path]:
    """
    将官方 zip（含 ``full.md``、``images/`` 等）整理为
    ``dest_stem_dir/hybrid_auto/<stem>.md`` + ``hybrid_auto/images/``。
    """
    dest_stem_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="mineru_zip_"))
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp)
        full_md = _find_full_md(tmp)
        if full_md is None:
            raise FileNotFoundError(f"zip 内未找到 full.md: {zip_path}")
        base = full_md.parent
        hybrid = dest_stem_dir / "hybrid_auto"
        hybrid.mkdir(parents=True, exist_ok=True)
        out_md = hybrid / f"{stem}.md"
        shutil.copy2(full_md, out_md)
        images_src = base / "images"
        if images_src.is_dir():
            images_dst = hybrid / "images"
            if images_dst.exists():
                shutil.rmtree(images_dst)
            shutil.copytree(images_src, images_dst)
        else:
            # 部分包体把图放在与 full.md 同级的其它目录
            for sub in base.iterdir():
                if sub.is_dir() and sub.name.lower() == "images":
                    images_dst = hybrid / "images"
                    if images_dst.exists():
                        shutil.rmtree(images_dst)
                    shutil.copytree(sub, images_dst)
                    break
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return sorted(p for p in dest_stem_dir.rglob("*.md") if p.is_file())


def _download_file(url: str, dest: Path, timeout: int = 600) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 512):
                if chunk:
                    f.write(chunk)


def convert_pdf_via_cloud_api(
    pdf_path: Path,
    *,
    mineru_root: Path,
    output_stem: str,
    page_ranges: Optional[str] = None,
    poll_interval_sec: float = 3.0,
    max_wait_sec: int = 7200,
) -> List[Path]:
    """
    使用 ``/file-urls/batch`` 上传本地 PDF，轮询 ``/extract-results/batch/{id}``，
    下载 ``full_zip_url`` 并解压到 ``mineru_root / output_stem /``。

    需环境变量 ``MINERU_API``（或 ``MINERU_API_TOKEN``）为官网 Token。
    可选 ``MINERU_MODEL_VERSION``（默认 ``vlm``）。
    """
    tok = _token()
    if not tok:
        raise RuntimeError("未设置 MINERU_API（或 MINERU_API_TOKEN），无法调用 MinerU 云端 API")

    pdf_path = pdf_path.expanduser().resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(pdf_path)

    stem = output_stem.strip() or pdf_path.stem
    model_version = (os.getenv("MINERU_MODEL_VERSION") or "vlm").strip() or "vlm"
    data_id = _safe_data_id(stem)

    file_entry: dict[str, Any] = {"name": pdf_path.name, "data_id": data_id}
    if page_ranges and page_ranges.strip():
        file_entry["page_ranges"] = page_ranges.strip()

    batch_url = f"{API_BASE}/file-urls/batch"
    r = requests.post(
        batch_url,
        headers=_headers(tok),
        json={"files": [file_entry], "model_version": model_version},
        timeout=120,
    )
    r.raise_for_status()
    body = r.json()
    if body.get("code") != 0:
        raise RuntimeError(f"申请上传 URL 失败: {body.get('msg', body)}")

    data = body.get("data") or {}
    batch_id = data.get("batch_id")
    file_urls = data.get("file_urls") or []
    if not batch_id or not file_urls:
        raise RuntimeError(f"响应缺少 batch_id 或 file_urls: {body}")

    upload_url = file_urls[0]
    size_b = pdf_path.stat().st_size
    size_mb = size_b / (1024 * 1024)
    print(
        f"MinerU 云端：上传 {pdf_path.name}（约 {size_mb:.2f} MB）…\n"
        "  （整文件 PUT，上传期间无进度条；大文件请耐心等待）",
        flush=True,
    )
    with open(pdf_path, "rb") as f:
        up = requests.put(upload_url, data=f, timeout=600)
    up.raise_for_status()
    print("上传完成，等待解析（可轮询数分钟）…", flush=True)

    result_url = f"{API_BASE}/extract-results/batch/{batch_id}"
    deadline = time.time() + max_wait_sec
    last_state = ""

    while time.time() < deadline:
        gr = requests.get(result_url, headers=_headers(tok), timeout=120)
        gr.raise_for_status()
        gbody = gr.json()
        if gbody.get("code") != 0:
            raise RuntimeError(f"查询任务失败: {gbody.get('msg', gbody)}")

        gdata = gbody.get("data") or {}
        raw_er = gdata.get("extract_result")
        if isinstance(raw_er, dict):
            results = [raw_er]
        elif isinstance(raw_er, list):
            results = raw_er
        else:
            results = []
        # 单文件时取与 pdf 同名或唯一一条
        entry = None
        for e in results:
            if e.get("file_name") == pdf_path.name:
                entry = e
                break
        if entry is None and len(results) == 1:
            entry = results[0]

        if entry is None:
            time.sleep(poll_interval_sec)
            continue

        state = (entry.get("state") or "").strip()
        if state != last_state:
            print(f"MinerU 状态: {state}", flush=True)
            last_state = state

        if state == "done":
            zip_url = entry.get("full_zip_url")
            if not zip_url:
                raise RuntimeError("任务完成但未返回 full_zip_url")
            out_dir = (mineru_root / stem).resolve()
            if out_dir.exists():
                shutil.rmtree(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)

            zpath = Path(tempfile.mkdtemp(prefix="mineru_dl_")) / "result.zip"
            try:
                print("正在下载解析结果 zip …", flush=True)
                _download_file(zip_url, zpath)
                md_paths = _extract_zip_to_stem_layout(zpath, out_dir, stem)
                print(f"MinerU 云端完成，输出目录: {out_dir}", flush=True)
                return md_paths
            finally:
                shutil.rmtree(zpath.parent, ignore_errors=True)

        if state == "failed":
            msg = entry.get("err_msg") or "unknown"
            raise RuntimeError(f"MinerU 解析失败: {msg}")

        prog = entry.get("extract_progress") or {}
        if prog and state == "running":
            ep = prog.get("extracted_pages")
            tp = prog.get("total_pages")
            if ep is not None and tp is not None:
                print(f"  进度: {ep}/{tp} 页", flush=True)

        time.sleep(poll_interval_sec)

    raise TimeoutError(f"MinerU 云端任务超时（>{max_wait_sec}s），batch_id={batch_id}")

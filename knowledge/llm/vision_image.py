"""通用：本地图片 + 豆包 ARK 视觉描述（供 lecture_chain、textbook_chain 等复用）。"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from knowledge.llm.ark_responses import call_ark_vision, image_file_to_data_url

T = TypeVar("T")


def _is_retriable(exc: BaseException) -> bool:
    name = type(exc).__name__
    if "RateLimit" in name or "Timeout" in name or "Connection" in name:
        return True
    code = getattr(exc, "status_code", None)
    if code is None and hasattr(exc, "response"):
        code = getattr(getattr(exc, "response", None), "status_code", None)
    if code in (429, 500, 502, 503, 504):
        return True
    return False


def with_retry(fn: Callable[[], T], *, max_retries: int, label: str) -> T:
    last: BaseException | None = None
    for attempt in range(max_retries):
        try:
            return fn()
        except BaseException as e:
            last = e
            if attempt == max_retries - 1 or not _is_retriable(e):
                raise
            delay = min(60.0, (2**attempt) + random.uniform(0, 1.5))
            print(f"[retry] {label} 第 {attempt + 1} 次失败 ({e!r})，{delay:.1f}s 后重试…")
            time.sleep(delay)
    assert last is not None
    raise last


def vision_describe_image(
    img_abs: Path,
    *,
    prompt: str,
    ark_key: str,
    ark_base: str,
    ark_model: str,
    max_retries: int,
) -> str:
    """对单张图片调用 ARK 视觉，返回模型输出的纯文本。"""
    data_url = image_file_to_data_url(img_abs)

    def do_vision() -> str:
        return call_ark_vision(
            api_key=ark_key,
            base_url=ark_base,
            model=ark_model,
            image_data_url=data_url,
            prompt=prompt,
        )

    return with_retry(do_vision, max_retries=max_retries, label="ARK vision")

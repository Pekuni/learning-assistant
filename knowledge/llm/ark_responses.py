"""
火山方舟豆包视觉：OpenAI SDK responses.create + 本地图 base64 data URL。
与 nanobot describe_image 逻辑一致，供 knowledge 包独立使用。
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

# 默认与用户对齐的 Lite 视觉模型（可通过环境变量 ARK_VISION_MODEL 覆盖）
ARK_BASE_URL_DEFAULT = "https://ark.cn-beijing.volces.com/api/v3"
ARK_VISION_MODEL_DEFAULT = "doubao-seed-2-0-lite-260215"


def image_file_to_data_url(path: Path) -> str:
    """读取本地图片为 data:image/...;base64,... URL。"""
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Image not found: {path}")
    mime, _ = mimetypes.guess_type(str(path))
    if not mime or not mime.startswith("image/"):
        ext = path.suffix.lower()
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}.get(
            ext, "image/png"
        )
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _parse_responses_output_text(response: Any) -> str:
    """从火山方舟 Responses 返回对象中取出文本（多结构兼容）。"""

    def _get_text(obj: Any, *keys: str) -> str | None:
        for k in keys:
            if obj is None:
                return None
            if isinstance(obj, dict):
                obj = obj.get(k)
            else:
                obj = getattr(obj, k, None)
        return (obj or "").strip() if isinstance(obj, str) else None

    if hasattr(response, "output") and response.output is not None:
        out = response.output
        if isinstance(out, list) and len(out) > 0:
            last = out[-1]
            content = last.get("content", []) if isinstance(last, dict) else getattr(last, "content", None)
            if isinstance(content, list) and len(content) > 0:
                first = content[0]
                text = first.get("text", "") if isinstance(first, dict) else getattr(first, "text", None)
                if text and isinstance(text, str):
                    return text.strip()
        if not isinstance(out, list):
            t = _get_text(out, "text")
            if t:
                return t
            choices = out.get("choices", []) if isinstance(out, dict) else getattr(out, "choices", None)
            if choices and len(choices) > 0:
                msg = choices[0].get("message", choices[0]) if isinstance(choices[0], dict) else getattr(
                    choices[0], "message", choices[0]
                )
                t = _get_text(msg, "content")
                if t:
                    return t
    if hasattr(response, "choices") and response.choices:
        return (getattr(response.choices[0].message, "content", "") or "").strip()
    return ""


def call_ark_vision(
    *,
    api_key: str,
    base_url: str,
    model: str,
    image_data_url: str,
    prompt: str,
) -> str:
    """同步调用豆包视觉，返回描述文本。"""
    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key)
    response = client.responses.create(
        model=model,
        input=[
            {
                "role": "user",
                "content": [
                    {"type": "input_image", "image_url": image_data_url},
                    {"type": "input_text", "text": prompt},
                ],
            }
        ],
    )
    text = _parse_responses_output_text(response)
    return text if text else "(No description returned)"

"""Vision tool: describe image using a vision-capable LLM (Volcengine 豆包 / ARK)."""

import asyncio
import base64
import mimetypes
import os
from io import BytesIO
from pathlib import Path
from typing import Any

from nanobot.agent.tools.base import Tool

# Windows 等环境下 mimetypes 可能不识别 .webp，显式注册
mimetypes.add_type("image/webp", ".webp")

# 豆包视觉可能不接收 webp，转为 PNG 再请求
CONVERT_TO_PNG_EXTENSIONS = (".webp",)

# 火山方舟（豆包）默认配置
ARK_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
ARK_DEFAULT_MODEL = "doubao-seed-1-6-flash-250828"


def _resolve_image_path(
    path: str,
    allowed_dirs: list[Path] | None = None,
) -> Path:
    """Resolve path and optionally enforce directory restriction."""
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    if allowed_dirs:
        ok = False
        for d in allowed_dirs:
            try:
                resolved.relative_to(d.resolve())
                ok = True
                break
            except ValueError:
                continue
        if not ok:
            raise PermissionError(f"Path {path} is outside allowed directories")
    return resolved


def _image_to_png_bytes(path: Path) -> bytes:
    """将图片转为 PNG 字节（用于豆包等不接 webp 的视觉接口）。"""
    from PIL import Image

    img = Image.open(path)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGBA")
    else:
        img = img.convert("RGB")
    out = BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _read_image_for_vision(path: Path, mime: str) -> tuple[bytes, str]:
    """
    读取图片字节及 MIME。若为 webp 等需转换的格式，先转为 PNG 再返回。
    """
    if path.suffix.lower() in CONVERT_TO_PNG_EXTENSIONS:
        raw = _image_to_png_bytes(path)
        return raw, "image/png"
    raw = path.read_bytes()
    return raw, mime


def _call_ark_vision_sync(
    api_key: str,
    base_url: str,
    model: str,
    image_data_url: str,
    prompt: str,
) -> str:
    """Synchronous call to Volcengine ARK vision API (blocking)."""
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
    # 火山方舟 Responses API 多种返回结构兼容
    def _get_text(obj: Any, *keys: str) -> str | None:
        """从对象或 dict 中按属性/键取字符串。"""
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
        # output 可能是 list：output[-1].content[0].text（豆包常见）
        if isinstance(out, list) and len(out) > 0:
            last = out[-1]
            content = last.get("content", []) if isinstance(last, dict) else getattr(last, "content", None)
            if isinstance(content, list) and len(content) > 0:
                first = content[0]
                text = first.get("text", "") if isinstance(first, dict) else getattr(first, "text", None)
                if text and isinstance(text, str):
                    return text.strip()
        # output 为对象：output.text 或 output.choices
        if not isinstance(out, list):
            t = _get_text(out, "text")
            if t:
                return t
            choices = out.get("choices", []) if isinstance(out, dict) else getattr(out, "choices", None)
            if choices and len(choices) > 0:
                msg = choices[0].get("message", choices[0]) if isinstance(choices[0], dict) else getattr(choices[0], "message", choices[0])
                t = _get_text(msg, "content")
                if t:
                    return t
    if hasattr(response, "choices") and response.choices:
        return (getattr(response.choices[0].message, "content", "") or "").strip()
    return "(No description returned)"


class DescribeImageTool(Tool):
    """Tool to describe image content using Volcengine ARK (豆包) vision model."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        allowed_dirs: list[Path] | None = None,
    ):
        self.api_key = api_key or os.environ.get("ARK_API_KEY")
        self.base_url = base_url or os.environ.get("ARK_BASE_URL", ARK_BASE_URL)
        self.model = model or os.environ.get("ARK_VISION_MODEL", ARK_DEFAULT_MODEL)
        self.allowed_dirs = allowed_dirs

    @property
    def name(self) -> str:
        return "describe_image"

    @property
    def description(self) -> str:
        return (
            "Describe what is in an image using vision AI (豆包). Use this when the user sends an image "
            "or references an image path. Returns a text description of the image content."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "image_path": {
                    "type": "string",
                    "description": "Local file path to the image (e.g. from user message or media).",
                },
                "prompt": {
                    "type": "string",
                    "description": "Optional question or instruction for what to describe (default: 你看见了什么？).",
                },
            },
            "required": ["image_path"],
        }

    async def execute(
        self,
        image_path: str,
        prompt: str | None = None,
        **kwargs: Any,
    ) -> str:
        if not self.api_key:
            return "Error: Vision not configured. Set ARK_API_KEY (火山方舟 API Key)."

        prompt = prompt or "你看见了什么？请详细描述图片内容。"
        try:
            path = _resolve_image_path(image_path, self.allowed_dirs)
        except (FileNotFoundError, PermissionError) as e:
            return f"Error: {e}"

        mime, _ = mimetypes.guess_type(str(path))
        if not mime and path.suffix:
            mime = {".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}.get(path.suffix.lower(), "")
        if not mime or not mime.startswith("image/"):
            return f"Error: Not an image file or unknown type: {image_path}"

        try:
            raw, mime = _read_image_for_vision(path, mime)
            b64 = base64.b64encode(raw).decode()
            data_url = f"data:{mime};base64,{b64}"
        except Exception as e:
            return f"Error reading image: {e}"

        try:
            # 同步 OpenAI 客户端在异步里用 to_thread 避免阻塞
            content = await asyncio.to_thread(
                _call_ark_vision_sync,
                self.api_key,
                self.base_url,
                self.model,
                data_url,
                prompt,
            )
            return content or "(No description returned)"
        except Exception as e:
            return f"Error calling vision model: {e}"

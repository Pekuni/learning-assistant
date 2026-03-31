"""豆包视觉：单页 slide_description。"""

from __future__ import annotations

from pathlib import Path

from knowledge.llm.vision_image import vision_describe_image, with_retry

VISION_PROMPT = """你是课程助教。请根据这张课程幻灯片截图，用结构化中文提取可见内容，包括：
- 标题与小节名
- 要点列表（条列）
- 可见的公式、符号与记号（尽量按图中形式写出）
- 图表或示意图的说明

要求：不要编造图片中看不清或不存在的内容；模糊处请标注「字迹模糊」。只输出整理后的正文，不要寒暄。"""


def vision_slide_description(
    img_abs: Path,
    *,
    ark_key: str,
    ark_base: str,
    ark_model: str,
    max_retries: int,
) -> str:
    return vision_describe_image(
        img_abs,
        prompt=VISION_PROMPT,
        ark_key=ark_key,
        ark_base=ark_base,
        ark_model=ark_model,
        max_retries=max_retries,
    )


__all__ = ["VISION_PROMPT", "with_retry", "vision_slide_description"]

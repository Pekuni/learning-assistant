"""DeepSeek：清洗口述 + 教学讲解；支持前序页摘要上下文。"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from typing import Any, Literal, TypeVar

from knowledge.config import Config

from knowledge.lecture_chain.schema import infer_transcript_status_from_annotation

T = TypeVar("T")

CLEAN_SYSTEM = """你是专业口述稿整理助手。你会同时看到「幻灯片要点」与「原始口述文本」。
请结合幻灯片信息纠正明显的语音识别错误，去除口语赘余、重复、口癖、无意义的填充词；删除时间戳、说话人标记（如「老师(00:12:34):」这类）。
输出通顺的书面中文段落。若原始口述为空或仅有空白，输出空字符串。
只输出清洗后的正文，不要加「清洗后：」等前缀，不要使用 Markdown 标题包装。"""

TEACH_SYSTEM = """你是经验丰富的讲师。你会看到「前几页的简要摘要」（若有）、本页「幻灯片要点」与「本页清洗后的口述」。
请根据这些信息写一段面向学生的教学讲解：
- 先帮助学生理解本页在讲什么，再展开关键定义或步骤
- 可适当参考前几页摘要以保持叙述连贯，但不要编造未出现的内容
- 结构清晰，可适当分段；语言自然、严谨
- 不要编造幻灯片与口述中均未出现的定理或数据
若清洗后口述为空，则主要依据幻灯片要点做简明讲解，并说明本页缺少对应口述。"""

EffectiveStatus = Literal["ok", "partial", "missing", "skipped"]


def _context_slide_max() -> int:
    return max(80, int(os.getenv("LECTURE_CONTEXT_SLIDE_MAX", "600")))


def _context_cleaned_max() -> int:
    return max(40, int(os.getenv("LECTURE_CONTEXT_CLEANED_MAX", "400")))


def build_prior_context_block(prior_items: list[dict[str, Any]]) -> str:
    """将前若干页的要点与清洗稿压缩为 user 块中的「前序摘要」。"""
    if not prior_items:
        return ""
    smax = _context_slide_max()
    cmax = _context_cleaned_max()
    lines: list[str] = ["【前几页的简要摘要（供衔接用，请仅作参考）】"]
    for it in prior_items:
        p = int(it["page_idx"])
        sd = (it.get("slide_description") or "").strip().replace("\n", " ")
        if len(sd) > smax:
            sd = sd[:smax] + "…"
        ct = (it.get("cleaned_transcript") or "").strip().replace("\n", " ")
        if len(ct) > cmax:
            ct = ct[:cmax] + "…"
        lines.append(f"- 第{p}页 幻灯片要点：{sd or '（空）'}")
        lines.append(f"  清洗口述：{ct or '（空）'}")
    return "\n".join(lines) + "\n\n"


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


def _with_retry(fn: Callable[[], T], *, max_retries: int, label: str) -> T:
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


def _deepseek_client(cfg: Config):
    from openai import OpenAI

    key = (cfg.openai_api_key or "").strip()
    if not key:
        raise RuntimeError("未设置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY，无法调用 DeepSeek。")
    return OpenAI(api_key=key, base_url=cfg.openai_api_base)


def deepseek_chat(cfg: Config, system: str, user: str, *, max_retries: int) -> str:
    client = _deepseek_client(cfg)
    model = cfg.model_name

    def call() -> str:
        r = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.3,
            stream=False,
        )
        msg = r.choices[0].message.content
        return (msg or "").strip()

    return _with_retry(call, max_retries=max_retries, label="DeepSeek")


def effective_llm_status(transcript_status: str, raw_annotation: str) -> EffectiveStatus:
    """pending 且无字稿时按 missing 处理；pending 有字稿则按 annotation 规则推断。"""
    ts = (transcript_status or "").strip()
    raw = (raw_annotation or "").strip()
    if ts == "pending":
        if not raw:
            return "missing"
        return infer_transcript_status_from_annotation({"annotation": raw})
    if ts in ("ok", "partial", "missing", "skipped"):
        return ts  # type: ignore[return-value]
    return "missing"


def enrich_clean_and_teach(
    cfg: Config,
    *,
    slide_desc: str,
    raw_ann: str,
    effective: EffectiveStatus,
    prior_context_user_block: str,
    max_retries: int,
) -> tuple[str, str]:
    if effective == "skipped":
        return "", ""
    if effective == "missing":
        teach_user = (
            f"{prior_context_user_block}"
            f"【幻灯片要点】\n{slide_desc}\n\n【本页清洗后口述】\n\n"
            f"（本页无对齐口述，请主要依据幻灯片要点写简明教学讲解，并说明本页缺少对应口述。）\n\n"
            f"请写本页的教学讲解："
        )
        teaching = deepseek_chat(cfg, TEACH_SYSTEM, teach_user, max_retries=max_retries)
        return "", teaching
    clean_user = (
        f"{prior_context_user_block}"
        f"【幻灯片要点】\n{slide_desc}\n\n【原始口述】\n{raw_ann}\n\n请输出清洗后的口述正文："
    )
    cleaned = deepseek_chat(cfg, CLEAN_SYSTEM, clean_user, max_retries=max_retries)
    teach_user = (
        f"{prior_context_user_block}"
        f"【幻灯片要点】\n{slide_desc}\n\n【本页清洗后口述】\n{cleaned}\n\n请写本页的教学讲解："
    )
    teaching = deepseek_chat(cfg, TEACH_SYSTEM, teach_user, max_retries=max_retries)
    return cleaned, teaching


def llm_phase_done(item: dict[str, Any], effective: EffectiveStatus) -> bool:
    if effective == "skipped":
        return True
    if effective == "missing":
        return bool((item.get("teaching_narration") or "").strip())
    return bool((item.get("cleaned_transcript") or "").strip()) and bool(
        (item.get("teaching_narration") or "").strip()
    )

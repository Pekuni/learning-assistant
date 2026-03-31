"""Organize raw lecture transcripts into structured knowledge chunks.

Two-stage pipeline inspired by OpenMAIC:
  Stage 1 (Outline): LLM segments raw text by topic and generates H1/H2/H3 headers.
  Stage 2 (Refine):  LLM cleans each segment (remove fillers, polish prose).
  Stage 3 (Align):   Match segments to PPT slides by keyword overlap (no LLM needed).

Output is compatible with cleaned_chunks.json for indexing alongside other content.
"""

import json
import logging
import re
import uuid
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional

from knowledge.config import Config, get_config
from knowledge.ingest.cleaners import _extract_json_from_response

logger = logging.getLogger(__name__)

OUTLINE_PROMPT = """你是一位教学内容整理专家。你的任务是将老师的**课堂口述/录音转文字**文本，按知识点分段并添加层级标题。

**处理规则：**
1. 按知识主题/概念将文本切分成若干段落（通常 3-10 段）。
2. 每段添加 H1（课程主题）、H2（知识点）、H3（具体细节，可选）层级标题。
3. 保留核心内容，但去除口语填充词（"嗯"、"那个"、"就是说"、"好的"等）。
4. 保留公式、算法名称等专业内容的完整表述。
5. 如果文本中出现明确的过渡标记（"接下来"、"然后我们看"），以此为分段依据。

**输出格式（JSON 数组，只输出 JSON）：**
[
  {
    "H1": "课程大主题",
    "H2": "知识点名称",
    "H3": "可选的子标题",
    "content": "整理后的段落正文（保持原意，去除口语冗余）",
    "keywords": ["关键词1", "关键词2"]
  }
]"""

REFINE_PROMPT = """你是一位教学内容编辑。请将下面这段从课堂录音整理出的文本进一步精炼，输出结构化 JSON。

**处理规则：**
1. **centext**：精炼后的正文。去除残余口语化表达，使行文流畅、条理清晰。保留全部专业术语和公式。
2. **description**：一句话摘要，概括这段内容的核心。
3. **artifacts**：提取独立公式（major_equation）或算法伪代码（pseudocode），没有则留空。

**输出格式（JSON，只输出 JSON）：**
{
  "centext": "...",
  "description": "...",
  "artifacts": {
    "major_equation": "",
    "pseudocode": ""
  }
}"""


class TranscriptOrganizer:
    """Organize raw lecture transcripts into structured, indexed chunks."""

    def __init__(self, config: Optional[Config] = None) -> None:
        self._config = config or get_config()
        self._llm = None
        self._api_ok = bool((self._config.openai_api_key or "").strip())

    def _get_llm(self):
        if self._llm is None:
            from langchain_openai import ChatOpenAI
            cfg = self._config
            self._llm = ChatOpenAI(
                model=cfg.cleaner_model,
                openai_api_key=cfg.openai_api_key,
                openai_api_base=cfg.openai_api_base,
                temperature=0.3,
            )
        return self._llm

    def _call_llm(self, system: str, user: str) -> str:
        from langchain_core.messages import HumanMessage, SystemMessage
        llm = self._get_llm()
        resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user[:12000])])
        return getattr(resp, "content", None) or str(resp)

    # ------------------------------------------------------------------
    # Stage 1: Outline — segment + add headers
    # ------------------------------------------------------------------

    def segment(self, raw_text: str) -> List[Dict[str, Any]]:
        """Segment raw transcript into topic-based sections with headers."""
        text = (raw_text or "").strip()
        if not text:
            return []

        if not self._api_ok:
            return self._segment_fallback(text)

        try:
            raw = self._call_llm(OUTLINE_PROMPT, text)
            parsed = self._parse_segment_response(raw)
            if parsed:
                return parsed
        except Exception as e:
            logger.warning("LLM segmentation failed: %s, using fallback", e)

        return self._segment_fallback(text)

    def _parse_segment_response(self, raw: str) -> List[Dict[str, Any]]:
        text = (raw or "").strip()
        m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if m:
            text = m.group(1).strip()
        if not text.startswith("["):
            start = text.find("[")
            if start >= 0:
                text = text[start:]
        try:
            data = json.loads(text)
            if isinstance(data, list) and len(data) > 0:
                return data
        except json.JSONDecodeError:
            pass
        return []

    def _segment_fallback(self, text: str) -> List[Dict[str, Any]]:
        """Rule-based fallback: split by blank lines or paragraph breaks."""
        paragraphs = re.split(r"\n\s*\n", text)
        segments = []
        for i, para in enumerate(paragraphs):
            para = para.strip()
            if not para:
                continue
            segments.append({
                "H1": "课堂录音",
                "H2": f"段落 {i + 1}",
                "H3": "",
                "content": para,
                "keywords": [],
            })
        return segments if segments else [{"H1": "课堂录音", "H2": "全文", "H3": "", "content": text, "keywords": []}]

    # ------------------------------------------------------------------
    # Stage 2: Refine — polish each segment
    # ------------------------------------------------------------------

    def refine_segment(self, segment: Dict[str, Any]) -> Dict[str, Any]:
        """Refine a single segment: clean prose, extract artifacts."""
        content = segment.get("content", "").strip()
        if not content:
            return {
                "centext": "",
                "description": "",
                "artifacts": {"major_equation": "", "pseudocode": ""},
            }

        if not self._api_ok:
            return self._refine_fallback(content)

        try:
            raw = self._call_llm(REFINE_PROMPT, content)
            parsed = _extract_json_from_response(raw)
            return {
                "centext": parsed.get("centext", content),
                "description": parsed.get("description", ""),
                "artifacts": {
                    "major_equation": (parsed.get("artifacts") or {}).get("major_equation", ""),
                    "pseudocode": (parsed.get("artifacts") or {}).get("pseudocode", ""),
                },
            }
        except Exception as e:
            logger.warning("LLM refine failed: %s, using fallback", e)
            return self._refine_fallback(content)

    @staticmethod
    def _refine_fallback(content: str) -> Dict[str, Any]:
        cleaned = re.sub(r"[嗯啊那个就是说好的呢]+[，,。]?\s*", "", content)
        return {
            "centext": cleaned.strip() or content.strip(),
            "description": "",
            "artifacts": {"major_equation": "", "pseudocode": ""},
        }

    # ------------------------------------------------------------------
    # Stage 3: Align — match segments to PPT slides
    # ------------------------------------------------------------------

    @staticmethod
    def _tokenize(text: str) -> set:
        """Tokenize text using jieba (Chinese) + regex (English/symbols)."""
        words: set = set()
        try:
            import jieba
            words.update(w for w in jieba.cut(text) if len(w) >= 2)
        except ImportError:
            words.update(w for w in re.findall(r"[\u4e00-\u9fff]{2,}", text))
        words.update(w for w in re.findall(r"[A-Za-z][\w-]*", text) if len(w) >= 2)
        return words

    @staticmethod
    def align_to_slides(
        segments: List[Dict[str, Any]],
        slide_index: List[Dict[str, Any]],
        min_overlap: int = 2,
    ) -> None:
        """Match transcript segments to PPT slides by keyword overlap (in-place)."""
        if not slide_index:
            return

        slide_keywords: List[set] = []
        for slide in slide_index:
            words: set = set()
            for field in ("title", "body_text", "notes"):
                text = slide.get(field, "")
                words.update(TranscriptOrganizer._tokenize(text))
            slide_keywords.append(words)

        for seg in segments:
            seg_words: set = set()
            for field in ("content", "centext"):
                text = seg.get(field, "")
                seg_words.update(TranscriptOrganizer._tokenize(text))
            seg_words.update(seg.get("keywords", []))

            best_idx, best_overlap = -1, 0
            for i, skw in enumerate(slide_keywords):
                overlap = len(seg_words & skw)
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_idx = i

            if best_overlap >= min_overlap and best_idx >= 0:
                slide = slide_index[best_idx]
                seg["linked_slide"] = {
                    "source_file": slide.get("source_file", ""),
                    "slide_number": slide["slide_number"],
                    "image_path": slide.get("image_path"),
                }

    # ------------------------------------------------------------------
    # Full pipeline
    # ------------------------------------------------------------------

    def process(
        self,
        raw_text: str,
        source_file: str = "transcript.txt",
        slide_index: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Full pipeline: segment -> refine -> align -> output as cleaned_chunks format.

        Returns list of dicts compatible with cleaned_chunks.json.
        """
        segments = self.segment(raw_text)

        for seg in segments:
            refined = self.refine_segment(seg)
            seg.update(refined)

        if slide_index:
            self.align_to_slides(segments, slide_index)

        stem = Path(source_file).stem
        chunks: List[Dict[str, Any]] = []
        for i, seg in enumerate(segments):
            chunk_id = f"transcript_{stem}_{i:03d}"
            meta: Dict[str, Any] = {
                "chunk_id": chunk_id,
                "source_type": "transcript",
            }
            if "linked_slide" in seg:
                linked = seg["linked_slide"]
                meta["linked_slide_number"] = linked["slide_number"]
                meta["linked_slide_image"] = linked.get("image_path")
                meta["linked_slide_source"] = linked.get("source_file", "")

            chunk = {
                "H1": seg.get("H1", stem),
                "H2": seg.get("H2", f"段落 {i + 1}"),
                "H3": seg.get("H3", ""),
                "centext": seg.get("centext", seg.get("content", "")),
                "description": seg.get("description", ""),
                "metadata": meta,
                "source_file": source_file,
                "artifacts": seg.get("artifacts", {}),
            }
            if "linked_slide" in seg:
                chunk["linked_slide"] = seg["linked_slide"]

            chunks.append(chunk)

        return chunks


def process_transcript_file(
    transcript_path: Path,
    slide_index_path: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    config: Optional[Config] = None,
) -> List[Dict[str, Any]]:
    """
    Convenience: process a single transcript file, optionally linking to slides.

    If output_dir is given, writes transcript_chunks.json.
    """
    transcript_path = Path(transcript_path)
    text = transcript_path.read_text(encoding="utf-8")

    slide_index = None
    if slide_index_path and Path(slide_index_path).exists():
        slide_index = json.loads(Path(slide_index_path).read_text(encoding="utf-8"))

    organizer = TranscriptOrganizer(config=config)
    chunks = organizer.process(text, source_file=transcript_path.name, slide_index=slide_index)

    if output_dir:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        out_path = out / "transcript_chunks.json"
        if out_path.exists():
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        else:
            existing = []
        existing_ids = {c.get("metadata", {}).get("chunk_id") for c in existing}
        for ch in chunks:
            if ch.get("metadata", {}).get("chunk_id") not in existing_ids:
                existing.append(ch)
        out_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Written %d chunks to %s", len(existing), out_path)

    return chunks


def process_all_transcripts(
    transcripts_dir: Path,
    slide_index_path: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    config: Optional[Config] = None,
) -> List[Dict[str, Any]]:
    """Process all .txt/.md transcript files in a directory."""
    transcripts_dir = Path(transcripts_dir)
    all_chunks: List[Dict[str, Any]] = []

    files = sorted(transcripts_dir.glob("*.txt")) + sorted(transcripts_dir.glob("*.md"))
    for f in files:
        try:
            chunks = process_transcript_file(
                f, slide_index_path=slide_index_path, output_dir=output_dir, config=config
            )
            all_chunks.extend(chunks)
            logger.info("Processed %s: %d chunks", f.name, len(chunks))
        except Exception as e:
            logger.error("Failed to process %s: %s", f.name, e)

    return all_chunks

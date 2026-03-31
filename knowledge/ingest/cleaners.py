# LLM-based chunk cleaning: migrate from assignment deepseek_processor.
# Output structure matches cleaned_chunks.json (H1/H2/H3, metadata.chunk_id, centext, description, artifacts).
import json
import re
import uuid
import warnings
from typing import Any, Dict, List, Optional

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter
from langchain_openai import ChatOpenAI

from knowledge.config import Config, get_config


HEADERS_TO_SPLIT_ON = [
    ("#", "H1"),
    ("##", "H2"),
    ("###", "H3"),
]

SYSTEM_PROMPT = """你是一个专业的强化学习教材整理专家。你的任务是将输入的文本块转化为结构化的 JSON 数据。

**处理规则：**
1. **centext (清洗后的正文)**:
   - 去除冗余的换行符、页码、页眉等噪音。
   - 保持原意，但使语言更通顺。
   - **不要**删除正文中的行内公式（如 $S \\in \\mathcal{S}$）。
2. **description (摘要)**:
   - 用一句话简要概括这段文本的核心内容（例如："本节介绍了Dyna-Q算法的伪代码"）。
3. **artifacts (关键提取物)**:
   - 提取文本中出现的**独立**公式（Block Math）或**伪代码/算法流程**。
   - 字段名为 `pseudocode` 或 `major_equation`。
   - **注意**：不要提取简单的行内变量定义（如 "S是状态"），只提取核心数学模型或算法逻辑。
   - 如果没有，该字段留空。

**输出格式 (JSON)，且只输出这一份 JSON，不要其他说明或 markdown 标记：**
{
  "centext": "...",
  "description": "...",
  "artifacts": {
    "pseudocode": "",
    "major_equation": ""
  }
}
"""


def split_block_into_sub_chunks(
    text: str,
    max_chars: int,
    overlap: int = 150,
) -> List[str]:
    """
    将一个大块（已按标题切出）按长度再切成子块，尽量保持段落完整。
    max_chars 为 0 或大于等于 len(text) 时返回 [text]。
    """
    if not (text or "").strip():
        return []
    if max_chars <= 0 or len(text) <= max_chars:
        return [text.strip()]
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=max_chars,
        chunk_overlap=overlap,
        length_function=len,
        separators=["\n\n", "\n", "。", " ", ""],
    )
    parts = splitter.split_text(text)
    return [p.strip() for p in parts if p.strip()]


def _is_valid_json_escape_after_backslash(s: str, i: int) -> bool:
    """判断 s[i] 是否为 JSON 字符串里合法的转义后续字符（s[i-1] 为反斜杠）。"""
    if i >= len(s):
        return False
    c = s[i]
    if c in '"\\/bfnrt':
        return True
    if c == "u" and i + 4 <= len(s) and all(
        x in "0123456789abcdefABCDEF" for x in s[i + 1 : i + 5]
    ):
        return True
    return False


def _fix_invalid_backslashes_in_json_strings(s: str) -> str:
    """
    LLM 常在 JSON 字符串内输出 LaTeX（如 \\mathcal），其中 \\c 不是合法 JSON 转义。
    在字符串字面量内为非法的 \\ 前再插入一个 \\，使 json.loads 能解析。
    """
    out: list[str] = []
    i = 0
    n = len(s)
    in_string = False
    escape = False
    while i < n:
        ch = s[i]
        if not in_string:
            if ch == '"':
                in_string = True
            out.append(ch)
            i += 1
            continue
        if escape:
            escape = False
            if _is_valid_json_escape_after_backslash(s, i):
                out.append(ch)
                if ch == "u" and i + 4 <= n:
                    out.extend(s[i + 1 : i + 5])
                    i += 5
                    continue
                i += 1
                continue
            # 非法转义：再补一个反斜杠（等价于 LaTeX 在 JSON 里应写成 \\\\）
            out.append("\\")
            out.append(ch)
            i += 1
            continue
        if ch == "\\":
            escape = True
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_string = False
        out.append(ch)
        i += 1
    return "".join(out)


def _extract_json_from_response(raw: str) -> Dict[str, Any]:
    """从 LLM 返回中解析 JSON：支持纯 JSON 或 ```json ... ``` 代码块。"""
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if m:
        text = m.group(1).strip()

    def _try_load(blob: str) -> Dict[str, Any]:
        try:
            return json.loads(blob)
        except json.JSONDecodeError:
            fixed = _fix_invalid_backslashes_in_json_strings(blob)
            return json.loads(fixed)

    try:
        return _try_load(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start != -1:
            depth = 0
            for i in range(start, len(text)):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return _try_load(text[start : i + 1])
                        except json.JSONDecodeError:
                            break
        return {
            "centext": text[:5000] if len(text) > 5000 else text,
            "description": "",
            "artifacts": {"pseudocode": "", "major_equation": ""},
        }


class LLMChunkCleaner:
    """将按层级切分后的 Markdown 文本块，经 LLM 清洗与结构化，输出与 cleaned_chunks.json 一致的 dict。"""

    def __init__(self, config: Optional[Config] = None) -> None:
        cfg = config or get_config()
        self._config = cfg
        if not (cfg.openai_api_key or "").strip():
            warnings.warn(
                "未检测到 OPENAI_API_KEY / DEEPSEEK_API_KEY，大模型清洗将无法调用 API，会退回为仅保留原文、description/artifacts 为空。请在 .env 中设置。",
                UserWarning,
                stacklevel=2,
            )
        model = getattr(cfg, "cleaner_model", None) or cfg.model_name
        self._llm = ChatOpenAI(
            model=model,
            openai_api_key=cfg.openai_api_key,
            openai_api_base=cfg.openai_api_base,
            temperature=0.2,
        )
        self._api_key_ok = bool((cfg.openai_api_key or "").strip())
        self._warned_failure = False

    def pre_split(self, markdown_text: str) -> List[Document]:
        """使用 MarkdownHeaderTextSplitter 按 # / ## / ### 预切分，不做长度切。"""
        splitter = MarkdownHeaderTextSplitter(headers_to_split_on=HEADERS_TO_SPLIT_ON)
        return splitter.split_text(markdown_text)

    def process_chunk(self, text: str, metadata: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """
        对单块文本调用 LLM，返回结构化 dict（H1/H2/H3, metadata.chunk_id, centext, description, artifacts）。
        """
        metadata = dict(metadata or {})
        chunk_id = metadata.get("chunk_id") or str(uuid.uuid4())
        if not (text or "").strip():
            return {
                "H1": metadata.get("H1", ""),
                "H2": metadata.get("H2", ""),
                "H3": metadata.get("H3", ""),
                "metadata": {"chunk_id": chunk_id},
                "centext": "",
                "description": "",
                "artifacts": {"pseudocode": "", "major_equation": ""},
            }
        try:
            if not self._api_key_ok:
                raise ValueError("API key 未配置，跳过 LLM 调用")
            response = self._llm.invoke([
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=text.strip()[:12000]),
            ])
            raw = getattr(response, "content", None) or str(response)
            parsed = _extract_json_from_response(raw)
        except Exception as e:
            if not self._warned_failure:
                self._warned_failure = True
                warnings.warn(
                    f"大模型清洗失败（后续块将静默退回）。原因: {e!r}。请检查 .env 中 OPENAI_API_KEY / DEEPSEEK_API_KEY 及 OPENAI_API_BASE。",
                    UserWarning,
                    stacklevel=1,
                )
            parsed = {
                "centext": text.strip()[:5000],
                "description": "",
                "artifacts": {"pseudocode": "", "major_equation": ""},
            }
        return {
            "H1": metadata.get("H1", ""),
            "H2": metadata.get("H2", ""),
            "H3": metadata.get("H3", ""),
            "metadata": {"chunk_id": chunk_id},
            "centext": parsed.get("centext", ""),
            "description": parsed.get("description", ""),
            "artifacts": {
                "pseudocode": (parsed.get("artifacts") or {}).get("pseudocode", ""),
                "major_equation": (parsed.get("artifacts") or {}).get("major_equation", ""),
            },
        }

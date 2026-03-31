# RAG evaluation: generate test set from cleaned_chunks, evaluate retrieval via knowledge package.
import argparse
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
NANOBOT_PKG = ROOT / "nanobot"
if str(NANOBOT_PKG) not in sys.path:
    sys.path.insert(0, str(NANOBOT_PKG))

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from knowledge.config import get_config
from knowledge.retrieve import search, search_with_scores, run_retrieve_hybrid
from nanobot.utils.runtime_paths import default_rag_evaluation_report_path


TESTSET_PROMPT = (
    "你是一个考官。请根据以下文本生成一个具有挑战性的问题。"
    "问题必须依赖文本中的具体细节（如公式、定义、代码参数）才能回答。"
    "返回 JSON: {{'question': '...', 'chunk_id': '...'}}，不要输出其他内容。\n\n"
    "文本：\n{context}\n\nchunk_id: {chunk_id}"
)

TESTSET_PROMPT_MULTI = (
    "你是一个考官。请根据以下文本生成 **{num_questions} 个** 不同的、具有挑战性的问题。"
    "每个问题必须依赖文本中的具体细节（如公式、定义、代码参数）才能回答，且角度或侧重点不同。"
    "只返回一个 JSON 对象，格式为: {{\"questions\": [\"问题1\", \"问题2\", ...]}}，不要其他内容。\n\n"
    "文本：\n{context}\n\n请生成 {num_questions} 个问题。"
)


def _fix_invalid_json_escapes(s: str) -> str:
    res: List[str] = []
    i = 0
    while i < len(s):
        if s[i] != "\\" or i + 1 >= len(s):
            res.append(s[i])
            i += 1
            continue
        n = s[i + 1]
        if n in '"\\/bfnrt':
            res.append(s[i])
            res.append(s[i + 1])
            i += 2
            continue
        if n == "u" and i + 5 < len(s):
            hex_part = s[i + 2 : i + 6]
            if all(c in "0123456789abcdefABCDEF" for c in hex_part):
                res.append(s[i : i + 6])
                i += 6
                continue
        res.append(s[i + 1])
        i += 2
    return "".join(res)


def _extract_json(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if m:
        text = m.group(1).strip()
    for candidate in [text, _fix_invalid_json_escapes(text)]:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    if start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    segment = text[start : i + 1]
                    for seg in [segment, _fix_invalid_json_escapes(segment)]:
                        try:
                            return json.loads(seg)
                        except json.JSONDecodeError:
                            pass
                    break
    return {}


class TestSetGenerator:
    def __init__(self, cleaned_path: Path, llm: ChatOpenAI) -> None:
        self.cleaned_path = cleaned_path
        self._llm = llm

    def _load_cleaned(self) -> List[dict]:
        if not self.cleaned_path.is_file():
            return []
        return json.loads(self.cleaned_path.read_text(encoding="utf-8"))

    def generate(
        self,
        n: int = 10,
        questions_per_chunk: int = 1,
        out_path: Optional[Path] = None,
    ) -> List[dict]:
        chunks = self._load_cleaned()
        if not chunks:
            raise FileNotFoundError(f"未找到清洗结果: {self.cleaned_path}")
        n = max(1, min(n, len(chunks)))
        questions_per_chunk = max(1, questions_per_chunk)
        sampled = random.sample(chunks, n)
        results: List[dict] = []
        for chunk in sampled:
            meta = chunk.get("metadata") or {}
            chunk_id = meta.get("chunk_id") or chunk.get("chunk_id") or ""
            context = (chunk.get("centext") or chunk.get("content") or "").strip()
            if not context:
                continue
            if questions_per_chunk == 1:
                resp = self._llm.invoke([
                    SystemMessage(content=TESTSET_PROMPT.format(context=context[:2000], chunk_id=chunk_id)),
                    HumanMessage(content="请输出 JSON。"),
                ])
                parsed = _extract_json(getattr(resp, "content", None) or str(resp))
                question = (parsed.get("question") or "").strip()
                if not question:
                    question = f"请基于该段文本回答一个细节问题（chunk_id={chunk_id}）。"
                results.append({"question": question, "chunk_id": chunk_id})
            else:
                resp = self._llm.invoke([
                    SystemMessage(content=TESTSET_PROMPT_MULTI.format(
                        context=context[:3000],
                        num_questions=questions_per_chunk,
                    )),
                    HumanMessage(content=f"请生成 {questions_per_chunk} 个问题的 JSON。"),
                ])
                parsed = _extract_json(getattr(resp, "content", None) or str(resp))
                qlist = parsed.get("questions")
                if isinstance(qlist, list):
                    for q in qlist[:questions_per_chunk]:
                        q = (q or "").strip()
                        if q:
                            results.append({"question": q, "chunk_id": chunk_id})
                if len([r for r in results if r["chunk_id"] == chunk_id]) == 0:
                    results.append({
                        "question": f"请基于该段文本回答一个细节问题（chunk_id={chunk_id}）。",
                        "chunk_id": chunk_id,
                    })
        out_path = out_path or (self.cleaned_path.parent.parent / "test_dataset.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        return results


class RetrievalEvaluator:
    """Evaluate retrieval: vector-only or hybrid (vector+BM25)."""

    def __init__(
        self,
        dataset_path: Path,
        chroma_dir: Optional[Path] = None,
        collection_name: str = "knowledge",
        hybrid: bool = False,
    ) -> None:
        self.dataset_path = dataset_path
        self._chroma_dir = chroma_dir
        self._collection_name = collection_name
        self._hybrid = hybrid
        self._config = get_config()

    def _load_dataset(self) -> List[dict]:
        if not self.dataset_path.is_file():
            return []
        return json.loads(self.dataset_path.read_text(encoding="utf-8"))

    def evaluate(self, k: int = 5, out_report: Optional[Path] = None) -> float:
        dataset = self._load_dataset()
        if not dataset:
            raise FileNotFoundError(f"未找到测试集: {self.dataset_path}")
        hits = 0
        report_lines: List[str] = []
        mode = "hybrid（向量+BM25）" if self._hybrid else "vector（仅向量）"
        report_lines.append(f"检索模式: {mode} | Top-K: {k}")
        report_lines.append("")
        persist_dir = self._chroma_dir or self._config.chroma_dir
        for idx, item in enumerate(dataset, 1):
            question = item.get("question", "")
            expected_id = item.get("chunk_id", "")
            if self._hybrid:
                docs = run_retrieve_hybrid(
                    question,
                    k=k,
                    persist_dir=persist_dir,
                    collection_name=self._collection_name,
                    config=self._config,
                )
            else:
                docs = search(
                    question,
                    k=k,
                    persist_directory=persist_dir,
                    collection_name=self._collection_name,
                    config=self._config,
                )
            rank = None
            for i, d in enumerate(docs, 1):
                if d.metadata.get("chunk_id") == expected_id:
                    rank = i
                    break
            if rank is not None:
                hits += 1
                result_line = f"[结果]: 成功命中 (Rank {rank})"
            else:
                result_line = "[结果]: 未命中"
            report_lines.append(f"=== Q{idx}: {question} ===")
            report_lines.append(result_line)
            report_lines.append(f"[预期 ID]: {expected_id}")
            report_lines.append("[检索结果]:")
            if self._hybrid:
                from knowledge.retrieve.search import search_hybrid_with_scores
                pairs = search_hybrid_with_scores(
                    question,
                    k=k,
                    persist_directory=persist_dir,
                    collection_name=self._collection_name,
                    config=self._config,
                )
                for i, (d, tot, v, b) in enumerate(pairs, 1):
                    desc = (d.metadata.get("description") or d.page_content or "")[:60].replace("\n", " ")
                    report_lines.append(
                        f"  {i}. {d.metadata.get('chunk_id', 'N/A')} (RRF: {tot:.4f} 向量:{v:.4f} BM25:{b:.4f}) - {desc}"
                    )
            else:
                scored = search_with_scores(
                    question,
                    k=k,
                    persist_directory=persist_dir,
                    collection_name=self._collection_name,
                    config=self._config,
                )
                for i, (d, score) in enumerate(scored, 1):
                    desc = (d.metadata.get("description") or d.page_content or "")[:60].replace("\n", " ")
                    report_lines.append(
                        f"  {i}. {d.metadata.get('chunk_id', 'N/A')} (Score: {score}) - {desc}"
                    )
            report_lines.append("-" * 48)
        hit_rate = hits / len(dataset)
        out_report = out_report or default_rag_evaluation_report_path(self.dataset_path.parent)
        out_report = Path(out_report)
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text("\n".join(report_lines), encoding="utf-8")
        return hit_rate


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG 评测（使用 knowledge 包）")
    parser.add_argument("--generate", type=int, default=0, help="抽取 N 个文本块用于出题")
    parser.add_argument(
        "--per-chunk",
        type=int,
        default=1,
        dest="questions_per_chunk",
        help="每个文本块生成的问题数量",
    )
    parser.add_argument("--evaluate", action="store_true", help="执行检索评测")
    parser.add_argument("--hybrid", action="store_true", help="评测时使用混合检索（向量+BM25），否则仅向量")
    parser.add_argument("--k", type=int, default=5, help="检索 Top-K（默认 5）")
    parser.add_argument("--data-dir", type=str, default=None, help="Data dir (default: config.data_dir)")
    parser.add_argument("--chroma-dir", type=str, default=None, help="Chroma 目录")
    parser.add_argument("--collection", type=str, default="knowledge", help="Collection 名称")
    parser.add_argument(
        "--report",
        type=str,
        default=None,
        help="报告输出路径（默认 data/evaluation_report.txt；若设置 DEFAULT_TEACHER_ID 则默认到该教师 workspace/reports/）",
    )
    args = parser.parse_args()

    cfg = get_config()
    data_dir = Path(args.data_dir) if args.data_dir else cfg.data_dir
    chroma_dir = Path(args.chroma_dir) if args.chroma_dir else cfg.chroma_dir
    cleaned_path = data_dir / "processed" / "cleaned_chunks.json"
    dataset_path = data_dir / "test_dataset.json"

    if args.generate:
        llm = ChatOpenAI(
            model=cfg.model_name,
            openai_api_key=cfg.openai_api_key,
            openai_api_base=cfg.openai_api_base,
            temperature=0.3,
        )
        gen = TestSetGenerator(cleaned_path=cleaned_path, llm=llm)
        results = gen.generate(
            n=args.generate,
            questions_per_chunk=args.questions_per_chunk,
            out_path=dataset_path,
        )
        print(f"已生成测试集: {dataset_path}（共 {len(results)} 题）")

    if args.evaluate:
        evaluator = RetrievalEvaluator(
            dataset_path=dataset_path,
            chroma_dir=chroma_dir,
            collection_name=args.collection,
            hybrid=getattr(args, "hybrid", False),
        )
        report_path = Path(args.report) if args.report else None
        hit_rate = evaluator.evaluate(k=args.k, out_report=report_path)
        mode = "混合检索" if getattr(args, "hybrid", False) else "仅向量"
        print(f"评测完成（{mode}，Top-{args.k}），Hit Rate = {hit_rate:.2%}")
        print(f"报告已写入: {report_path or default_rag_evaluation_report_path(dataset_path.parent)}")


if __name__ == "__main__":
    main()

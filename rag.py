"""轻量级本地 RAG 检索模块：按 Markdown 二级标题切片，使用中文字符二元词组 + 关键词 BM25 排序。"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path


def _tokenize(text: str) -> list[str]:
    """无需分词库的轻量中英混合分词器（英文/数字按词，中文按单字 + 相邻二元字组）。"""
    text = text.lower()
    tokens: list[str] = []
    # 英文/数字词
    for m in re.finditer(r"[a-z0-9_]+", text):
        tokens.append(m.group(0))
    # 中文片段提取单字与二元词组
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        for ch in seg:
            tokens.append(ch)
        for i in range(len(seg) - 1):
            tokens.append(seg[i : i + 2])
    return tokens


class LocalTipsRAG:
    """基于 BM25 的本地旅行贴士知识库检索器。"""

    def __init__(self, md_path: Path, k1: float = 1.5, b: float = 0.75) -> None:
        self.md_path = md_path
        self.k1 = k1
        self.b = b
        self.chunks: list[dict] = []
        self.doc_tokens: list[Counter[str]] = []
        self.doc_lens: list[int] = []
        self.df: Counter[str] = Counter()
        self.avgdl: float = 0.0
        self._load_and_index()

    def _load_and_index(self) -> None:
        raw = self.md_path.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^##\s+", raw)
        for idx, sec in enumerate(sections):
            sec = sec.strip()
            if not sec:
                continue
            lines = sec.splitlines()
            if idx == 0 and lines[0].startswith("#"):
                continue
            title = lines[0].strip()
            body = "\n".join(lines[1:]).strip()
            full_text = f"{title}\n{body}"
            toks = _tokenize(full_text)
            counts = Counter(toks)
            self.chunks.append(
                {
                    "chunk_id": f"TIP_{len(self.chunks) + 1:02d}",
                    "title": title,
                    "content": body,
                    "source": self.md_path.name,
                }
            )
            self.doc_tokens.append(counts)
            self.doc_lens.append(len(toks))
            for t in counts.keys():
                self.df[t] += 1

        self.avgdl = sum(self.doc_lens) / max(1, len(self.doc_lens))

    def search(self, query: str, top_k: int = 3) -> list[dict]:
        """按 BM25 相似度返回最相关的 top_k 个知识切片。"""
        q_tokens = _tokenize(query)
        if not q_tokens or not self.chunks:
            return []

        n_docs = len(self.chunks)
        scores: list[tuple[float, int]] = []
        for i, counts in enumerate(self.doc_tokens):
            score = 0.0
            dl = self.doc_lens[i]
            for qt in q_tokens:
                tf = counts.get(qt, 0)
                if tf == 0:
                    continue
                df = self.df.get(qt, 0)
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                # 二元中文词组权重略高于单字，提升专名命中精度
                weight = 1.6 if len(qt) >= 2 else 0.7
                denom = tf + self.k1 * (1.0 - self.b + self.b * dl / max(1.0, self.avgdl))
                score += weight * idf * (tf * (self.k1 + 1.0)) / denom
            if score > 0:
                scores.append((score, i))

        scores.sort(key=lambda x: x[0], reverse=True)
        results: list[dict] = []
        for score, idx in scores[: max(1, min(top_k, 5))]:
            chunk = self.chunks[idx]
            results.append(
                {
                    "chunk_id": chunk["chunk_id"],
                    "title": chunk["title"],
                    "source": chunk["source"],
                    "score": round(score, 3),
                    "content": chunk["content"],
                }
            )
        return results

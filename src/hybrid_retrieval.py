"""Hybrid retrieval: BM25 + dense/TF-IDF similarity with Reciprocal Rank Fusion and optional cross-encoder reranker."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

from src.llm.base import LLMProvider
from src.llm.embeddings import rank_by_embedding_similarity

TOKEN_RE = re.compile(r"[a-zA-Z0-9+#.-]{2,}|[\u0600-\u06FF]{2,}")


def bm25_scores(query: str, documents: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Compute Okapi BM25 scores for each document against the query."""
    if not documents:
        return []
    q_tokens = TOKEN_RE.findall((query or "").lower())
    if not q_tokens:
        return [0.0] * len(documents)

    tokenized_docs = [TOKEN_RE.findall((d or "").lower()) for d in documents]
    n_docs = len(tokenized_docs)
    avgdl = sum(len(d) for d in tokenized_docs) / max(1, n_docs)

    df: Counter[str] = Counter()
    for doc in tokenized_docs:
        for tok in set(doc):
            df[tok] += 1

    scores: list[float] = []
    for doc in tokenized_docs:
        tf = Counter(doc)
        dl = len(doc)
        score = 0.0
        for tok in q_tokens:
            freq = tf.get(tok, 0)
            if freq == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[tok] + 0.5) / (df[tok] + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))
        scores.append(score)
    return scores


def reciprocal_rank_fusion(rank_lists: list[list[int]], k: int = 60) -> list[float]:
    """Combine multiple ranked index lists via Reciprocal Rank Fusion (RRF)."""
    if not rank_lists:
        return []
    n = len(rank_lists[0])
    fused = [0.0] * n
    for ranking in rank_lists:
        for pos, idx in enumerate(ranking):
            if 0 <= idx < n:
                fused[idx] += 1.0 / (k + pos + 1)
    return fused


def hybrid_retrieve(
    query: str,
    documents: list[str],
    provider: LLMProvider | None = None,
    reranker: Callable[[str, list[str]], list[float]] | None = None,
    top_k: int = 24,
) -> tuple[list[float], str]:
    """Run BM25 + Embedding/TF-IDF fusion, optionally reranking top_k with a cross-encoder."""
    if not documents:
        return [], "none"

    bm25 = bm25_scores(query, documents)
    emb, emb_method = rank_by_embedding_similarity(query, documents, provider=provider)

    bm25_order = sorted(range(len(documents)), key=lambda i: bm25[i], reverse=True)
    emb_order = sorted(range(len(documents)), key=lambda i: emb[i], reverse=True)
    fused = reciprocal_rank_fusion([bm25_order, emb_order])

    max_f = max(fused) if fused else 1.0
    norm_fused = [s / max_f if max_f > 0 else 0.0 for s in fused]
    method = f"hybrid_bm25+{emb_method}"

    if reranker is not None:
        top_indices = sorted(range(len(documents)), key=lambda i: norm_fused[i], reverse=True)[:top_k]
        top_docs = [documents[i] for i in top_indices]
        ce_scores = reranker(query, top_docs)
        if len(ce_scores) == len(top_indices):
            out = list(norm_fused)
            for idx, ce in zip(top_indices, ce_scores, strict=True):
                out[idx] = float(ce)
            return out, f"{method}+cross_encoder"

    return norm_fused, method

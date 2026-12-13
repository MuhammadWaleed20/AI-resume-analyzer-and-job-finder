"""Embedding-based shortlisting with cosine similarity and TF-IDF fallback."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Sequence

from src.llm.base import LLMProvider

TOKEN_RE = re.compile(r"[a-zA-Z0-9+#.-]{2,}")


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _tfidf_vectors(texts: list[str]) -> list[dict[str, float]]:
    docs = [TOKEN_RE.findall((t or "").lower()) for t in texts]
    n_docs = len(docs)
    df: Counter[str] = Counter()
    for tokens in docs:
        for tok in set(tokens):
            df[tok] += 1

    vecs: list[dict[str, float]] = []
    for tokens in docs:
        tf = Counter(tokens)
        total = max(1, len(tokens))
        vec = {tok: (cnt / total) * (math.log((n_docs + 1) / (df[tok] + 1)) + 1.0) for tok, cnt in tf.items()}
        vecs.append(vec)
    return vecs


def _sparse_cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def rank_by_embedding_similarity(
    query_text: str,
    candidate_texts: list[str],
    provider: LLMProvider | None = None,
) -> tuple[list[float], str]:
    """Return (similarity_scores_0_to_1, method_name) using provider embeddings or local TF-IDF cosine."""
    if not candidate_texts:
        return [], "none"

    if provider is not None:
        dense = provider.embed_texts([query_text] + candidate_texts)
        if dense and len(dense) == len(candidate_texts) + 1:
            q_vec = dense[0]
            scores = [max(0.0, cosine_similarity(q_vec, c_vec)) for c_vec in dense[1:]]
            return scores, f"{provider.provider_name}_embeddings"

    # Local deterministic TF-IDF cosine similarity fallback (fast, zero-cost, measurable)
    vecs = _tfidf_vectors([query_text] + candidate_texts)
    q_sparse = vecs[0]
    scores = [max(0.0, _sparse_cosine(q_sparse, c_sparse)) for c_sparse in vecs[1:]]
    return scores, "tfidf_cosine"

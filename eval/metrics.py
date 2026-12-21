"""Ranking evaluation metrics: Precision@K (P@3, P@5, P@10) and graded NDCG@K."""

from __future__ import annotations

import math
from typing import Sequence


def precision_at_k(relevances: Sequence[int], k: int = 10, threshold: int = 1) -> float:
    """Fraction of top-k ranked items with relevance >= threshold."""
    if k <= 0 or not relevances:
        return 0.0
    top = relevances[:k]
    hits = sum(1 for r in top if r >= threshold)
    return hits / len(top)


def dcg_at_k(relevances: Sequence[int], k: int = 10) -> float:
    top = relevances[:k]
    return sum((2**rel - 1) / math.log2(idx + 2) for idx, rel in enumerate(top))


def ndcg_at_k(relevances: Sequence[int], k: int = 10) -> float:
    """Normalized Discounted Cumulative Gain at k (supports graded labels 0, 1, 2, 3)."""
    if k <= 0 or not relevances:
        return 0.0
    actual = dcg_at_k(relevances, k)
    ideal = dcg_at_k(sorted(relevances, reverse=True), k)
    return (actual / ideal) if ideal > 0 else 0.0

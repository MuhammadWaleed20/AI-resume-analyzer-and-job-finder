"""Tests for evaluation metrics and optional local dataset validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.metrics import ndcg_at_k, precision_at_k
from eval.run_eval import evaluate_dataset


def test_precision_and_ndcg_metrics():
    assert precision_at_k([2, 1, 0, 0], k=2) == 1.0
    assert precision_at_k([2, 0, 1, 0], k=4) == 0.5
    assert precision_at_k([2, 1, 0, 0, 0], k=3) == pytest.approx(2 / 3)
    assert ndcg_at_k([2, 1, 0], k=3) == pytest.approx(1.0)
    assert ndcg_at_k([0, 0, 2], k=3) < 0.6


def test_eval_dataset_runs_if_present():
    dataset = Path("eval/sample_dataset.jsonl")
    if not dataset.exists():
        pytest.skip("Local eval/sample_dataset.jsonl not yet restored (excluded by old .gitignore).")
    report = evaluate_dataset(dataset)
    assert report["pairs"] >= 1
    assert 0.0 <= report["keyword_baseline"]["ndcg_at_10"] <= 1.0
    assert 0.0 <= report["hybrid_bm25_tfidf"]["ndcg_at_10"] <= 1.0

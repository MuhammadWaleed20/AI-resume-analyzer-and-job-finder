from pathlib import Path

from eval.metrics import ndcg_at_k, precision_at_k
from eval.run_eval import evaluate_dataset


def test_precision_and_ndcg_perfect_order():
    assert precision_at_k([2, 2, 1, 0, 0], k=3, threshold=1) == 1.0
    assert ndcg_at_k([2, 2, 1, 0, 0], k=5) == 1.0
    assert ndcg_at_k([0, 0, 1, 2, 2], k=5) < 0.7


def test_eval_dataset_has_50_pairs_and_runs():
    dataset = Path("eval/sample_dataset.jsonl")
    lines = [ln for ln in dataset.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) >= 50
    res = evaluate_dataset(dataset)
    assert res["embedding_weighted"]["ndcg_at_10"] > 0.75

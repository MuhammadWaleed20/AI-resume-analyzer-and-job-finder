"""Offline evaluation runner comparing Keyword, TF-IDF, Hybrid BM25+TF-IDF, and optional LLM scoring.

Reports P@3, P@5, NDCG@10, latency, prompt version, and worst ranking failures.
Run: python -m eval.run_eval eval/sample_dataset.jsonl
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from eval.metrics import ndcg_at_k, precision_at_k
from src.hybrid_retrieval import hybrid_retrieve
from src.llm.embeddings import rank_by_embedding_similarity
from src.models import CandidateProfile, JobItem
from src.prompts import PROMPT_VERSION
from src.scoring import keyword_fallback_rank


def _summarize(rels_list: list[list[int]], latencies_ms: list[float]) -> dict[str, float]:
    n = max(1, len(rels_list))
    return {
        "p_at_3": round(sum(precision_at_k(r, 3) for r in rels_list) / n, 3),
        "p_at_5": round(sum(precision_at_k(r, 5) for r in rels_list) / n, 3),
        "p_at_10": round(sum(precision_at_k(r, 10) for r in rels_list) / n, 3),
        "ndcg_at_10": round(sum(ndcg_at_k(r, 10) for r in rels_list) / n, 3),
        "avg_latency_ms": round(sum(latencies_ms) / max(1, len(latencies_ms)), 2),
    }


def evaluate_dataset(dataset_path: Path) -> dict[str, Any]:
    if not dataset_path.exists():
        raise FileNotFoundError(
            f"Evaluation dataset not found at {dataset_path}. "
            "Restore your local copy of eval/sample_dataset.jsonl (never auto-invent labels)."
        )

    rows = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_cand: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_cand[row["candidate_id"]].append(row)

    kw_rels_all, tfidf_rels_all, hybrid_rels_all = [], [], []
    kw_lat, tfidf_lat, hybrid_lat = [], [], []
    worst_failures: list[dict[str, Any]] = []

    for cand_id, items in by_cand.items():
        profile = CandidateProfile.model_validate(items[0]["profile"])
        jobs = [JobItem.model_validate(x["job"]) for x in items]
        rel_map = {x["job"]["job_id"]: int(x["relevance"]) for x in items}
        q_blob = f"{profile.field} {' '.join(profile.target_roles)} {' '.join(profile.skills)} {profile.summary}"
        j_blobs = [f"{j.title} {j.location} {j.description}" for j in jobs]

        t0 = time.perf_counter()
        kw_ranked = sorted([keyword_fallback_rank(j, profile, embed_sim=0.0) for j in jobs], key=lambda r: r.match_score, reverse=True)
        kw_lat.append((time.perf_counter() - t0) * 1000)
        kw_rels_all.append([rel_map[r.job.job_id] for r in kw_ranked])

        t0 = time.perf_counter()
        sims, _ = rank_by_embedding_similarity(q_blob, j_blobs, provider=None)
        tfidf_ranked = sorted(
            [keyword_fallback_rank(j, profile, embed_sim=s) for j, s in zip(jobs, sims, strict=True)],
            key=lambda r: r.match_score,
            reverse=True,
        )
        tfidf_lat.append((time.perf_counter() - t0) * 1000)
        tfidf_rels_all.append([rel_map[r.job.job_id] for r in tfidf_ranked])

        t0 = time.perf_counter()
        h_scores, _ = hybrid_retrieve(q_blob, j_blobs, provider=None)
        hybrid_ranked = sorted(
            [keyword_fallback_rank(j, profile, embed_sim=s) for j, s in zip(jobs, h_scores, strict=True)],
            key=lambda r: r.match_score,
            reverse=True,
        )
        hybrid_lat.append((time.perf_counter() - t0) * 1000)
        hybrid_rels_all.append([rel_map[r.job.job_id] for r in hybrid_ranked])

        for rank_idx, r in enumerate(hybrid_ranked[:3], start=1):
            if rel_map[r.job.job_id] == 0:
                worst_failures.append(
                    {
                        "candidate_id": cand_id,
                        "rank": rank_idx,
                        "job_id": r.job.job_id,
                        "title": r.job.title,
                        "score": r.match_score,
                        "true_relevance": 0,
                    }
                )

    return {
        "prompt_version": PROMPT_VERSION,
        "pairs": len(rows),
        "candidates": len(by_cand),
        "keyword_baseline": _summarize(kw_rels_all, kw_lat),
        "tfidf_weighted": _summarize(tfidf_rels_all, tfidf_lat),
        "hybrid_bm25_tfidf": _summarize(hybrid_rels_all, hybrid_lat),
        "worst_failures": worst_failures[:10],
    }


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("eval/sample_dataset.jsonl")
    print(json.dumps(evaluate_dataset(path), indent=2))

"""Measure ranking quality (Precision@10 and NDCG@10) across the 50-pair evaluation dataset."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.metrics import ndcg_at_k, precision_at_k
from src.llm.embeddings import rank_by_embedding_similarity
from src.models import CandidateProfile, JobItem
from src.scoring import keyword_fallback_rank


def evaluate_dataset(dataset_path: Path) -> dict[str, dict[str, float]]:
    records = [json.loads(line) for line in dataset_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_cand: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_cand[r["candidate_id"]].append(r)

    kw_p10, kw_ndcg10 = [], []
    emb_p10, emb_ndcg10 = [], []

    for cid, items in by_cand.items():
        profile = CandidateProfile.model_validate(items[0]["profile"])
        jobs = [JobItem.model_validate(x["job"]) for x in items]
        rel_map = {x["job"]["job_id"]: int(x["relevance"]) for x in items}

        # 1. Baseline: simple keyword-overlap ranking
        kw_ranked = [keyword_fallback_rank(j, profile, embed_sim=0.0) for j in jobs]
        kw_ranked.sort(key=lambda r: r.match_score, reverse=True)
        kw_rels = [rel_map[r.job.job_id] for r in kw_ranked]
        kw_p10.append(precision_at_k(kw_rels, k=10, threshold=1))
        kw_ndcg10.append(ndcg_at_k(kw_rels, k=10))

        # 2. Upgraded: TF-IDF / Embedding similarity + weighted multi-component formula
        q_blob = f"{profile.field} {' '.join(profile.target_roles)} {' '.join(profile.skills)} {profile.summary}"
        j_blobs = [f"{j.title} {j.location} {j.description}" for j in jobs]
        sims, _ = rank_by_embedding_similarity(q_blob, j_blobs, provider=None)
        emb_ranked = [keyword_fallback_rank(j, profile, embed_sim=s) for j, s in zip(jobs, sims)]
        emb_ranked.sort(key=lambda r: r.match_score, reverse=True)
        emb_rels = [rel_map[r.job.job_id] for r in emb_ranked]
        emb_p10.append(precision_at_k(emb_rels, k=10, threshold=1))
        emb_ndcg10.append(ndcg_at_k(emb_rels, k=10))

    n = max(1, len(by_cand))
    return {
        "keyword_baseline": {
            "precision_at_10": round(sum(kw_p10) / n, 4),
            "ndcg_at_10": round(sum(kw_ndcg10) / n, 4),
        },
        "embedding_weighted": {
            "precision_at_10": round(sum(emb_p10) / n, 4),
            "ndcg_at_10": round(sum(emb_ndcg10) / n, 4),
        },
    }


if __name__ == "__main__":
    results = evaluate_dataset(ROOT / "eval/sample_dataset.jsonl")
    print(json.dumps(results, indent=2))

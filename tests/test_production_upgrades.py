"""Tests covering Phase 0 privacy guards, all Phase 1 bug fixes, and Phase 3-7 production upgrades."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from eval.metrics import ndcg_at_k, precision_at_k
from server import create_app
from src.config import ConfigurationError, reset_settings_cache
from src.database import Database
from src.hybrid_retrieval import bm25_scores, hybrid_retrieve
from src.llm.gemini_provider import MAX_EMBED_BATCH_SIZE, GeminiProvider
from src.models import CandidateProfile, JobItem
from src.sample_data import SAMPLE_CVS
from src.scoring import find_evidence_line, keyword_fallback_rank
from src.security import is_safe_external_url, sign_token, verify_token
from src.skills_normalizer import find_semantic_skill_matches, normalize_skill, skill_matches_text
from src.sources.indeed import _detect_country
from src.tailor_check import verify_tailored_cv


def test_gitignore_blocks_databases_and_allows_eval_dataset():
    gi = Path(".gitignore").read_text(encoding="utf-8")
    assert "data/*.db" in gi
    assert "!eval/sample_dataset.jsonl" in gi


def test_whole_term_skill_matching_handles_edge_cases():
    text_no_c_or_r = "We build React applications with Google Cloud, MongoDB, and Research pipelines."
    assert not skill_matches_text("C", text_no_c_or_r)
    assert not skill_matches_text("R", text_no_c_or_r)
    assert not skill_matches_text("Go", text_no_c_or_r)
    assert not skill_matches_text("C++", text_no_c_or_r)
    assert not skill_matches_text("C#", text_no_c_or_r)
    assert not skill_matches_text(".NET", text_no_c_or_r)

    text_with_specials = "Stack: C, C++, C#, R, Go, and .NET Core microservices."
    for skill in ["C", "C++", "C#", "R", "Go", ".NET"]:
        assert skill_matches_text(skill, text_with_specials), f"Expected {skill} to match"

    # C should NOT match C++ or C# alone
    assert not skill_matches_text("C", "We only use C++ and C# here.")
    # Urdu / Roman Urdu normalization
    assert normalize_skill("masnooi zahanat") == "Artificial Intelligence"
    assert normalize_skill("مصنوعی ذہانت") == "Artificial Intelligence"


def test_indeed_country_detection_fixes_us_states_and_unknown_countries():
    assert _detect_country(["San Jose, CA"])[1] == "USA"
    assert _detect_country(["Indianapolis, IN"])[1] == "USA"
    assert _detect_country(["Toronto, Canada"])[1] == "Canada"
    assert _detect_country(["Bengaluru, India"])[1] == "India"
    assert _detect_country(["Lahore, Pakistan"])[1] == "Pakistan"
    # Unknown country should NOT silently map to USA
    _, country, _ = _detect_country(["Lagos, Nigeria"])
    assert country == ""


def test_delete_all_user_data_purges_llm_cache(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    db.set_llm_cache("k_user1", "mock", '{"ok": 1}', user_id="usr_1")
    db.set_llm_cache("k_user2", "mock", '{"ok": 2}', user_id="usr_2")

    summary = db.delete_all_user_data("usr_1")
    assert summary["llm_cache_deleted"] == 1
    assert db.get_llm_cache("k_user1") is None
    assert db.get_llm_cache("k_user2") == '{"ok": 2}'


def test_public_mode_refuses_default_or_missing_secret(monkeypatch, tmp_path):
    monkeypatch.setattr("src.config._load_env_file", lambda: None)
    monkeypatch.setenv("PUBLIC_MODE", "true")
    monkeypatch.delenv("APP_SECRET", raising=False)
    reset_settings_cache()
    with pytest.raises(ConfigurationError):
        create_app(db_path=str(tmp_path / "pub.db"))

    monkeypatch.setenv("APP_SECRET", "a-very-strong-random-production-secret-123456")
    reset_settings_cache()
    app = create_app(db_path=str(tmp_path / "pub2.db"))
    assert app is not None


def test_gemini_embed_texts_batches_above_100():
    provider = GeminiProvider(api_key="fake-key-for-unit-test")
    mock_client = MagicMock()

    def fake_embed(model: str, contents: list[str]):
        assert len(contents) <= MAX_EMBED_BATCH_SIZE
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2]) for _ in contents])

    mock_client.models.embed_content.side_effect = fake_embed
    provider._client = mock_client

    texts = [f"job description {i}" for i in range(235)]
    vecs = provider.embed_texts(texts)
    assert vecs is not None
    assert len(vecs) == 235
    assert mock_client.models.embed_content.call_count == 3


def test_rate_limit_persists_by_ip_when_cookies_cleared(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("PUBLIC_MODE", "false")
    monkeypatch.setenv("RATE_LIMIT_PER_HOUR", "2")
    reset_settings_cache()

    app = create_app(db_path=str(tmp_path / "rl.db"))
    client = TestClient(app)

    r1 = client.post("/api/analyze-cv", data={"sample_id": next(iter(SAMPLE_CVS.keys()))})
    assert r1.status_code == 200
    client.cookies.clear()

    r2 = client.post("/api/analyze-cv", data={"sample_id": next(iter(SAMPLE_CVS.keys()))})
    assert r2.status_code == 200
    client.cookies.clear()

    # Third request from same IP with cleared cookies MUST be rate-limited
    r3 = client.post("/api/analyze-cv", data={"sample_id": next(iter(SAMPLE_CVS.keys()))})
    assert r3.status_code == 429


def test_ssrf_guard_and_strict_expiring_tokens():
    assert is_safe_external_url("https://boards.greenhouse.io/acme")
    assert not is_safe_external_url("http://127.0.0.1:8000/admin")
    assert not is_safe_external_url("http://169.254.169.254/latest/meta-data/")
    assert not is_safe_external_url("http://localhost/secret")
    assert not is_safe_external_url("javascript:alert(1)")

    tok = sign_token("usr_abc", "supersecret", ttl=60)
    assert verify_token(tok, "supersecret") == "usr_abc"
    # Legacy 2-part non-expiring token must be rejected
    assert verify_token("usr_abc.deadbeef", "supersecret") is None


def test_tailored_cv_verifier_flags_hallucinations():
    original = "Built NLP pipelines in Python and FastAPI at DataWorks for 2 years."
    tailored = "Built NLP pipelines in Python, Rust, and Kubernetes at FakeCorp increasing revenue by 45% over 2 years."
    report = verify_tailored_cv(original, tailored)
    assert not report.is_grounded
    assert "Kubernetes" in report.unverified_skills
    assert "45%" in report.unverified_numbers
    assert "FakeCorp" in report.unverified_employers


def test_hybrid_retrieval_semantic_skills_and_evidence_lines():
    docs = [
        "Senior Accountant with IFRS and QuickBooks experience in Lahore.",
        "Junior Python NLP Engineer working with PyTorch, FastAPI, and RAG.",
    ]
    bm = bm25_scores("Python NLP FastAPI RAG", docs)
    assert bm[1] > bm[0]
    fused, method = hybrid_retrieve("Python NLP FastAPI RAG", docs, provider=None)
    assert "hybrid_bm25" in method
    assert fused[1] > fused[0]

    sem = find_semantic_skill_matches(["PyTorch"], "Experience with TensorFlow required")
    assert ("PyTorch", "TensorFlow") in sem

    line = find_evidence_line("FastAPI", "Line 1: Hello\nLine 2: We use FastAPI in production.\nLine 3: Bye")
    assert "FastAPI" in line

    profile = CandidateProfile(skills=["R", "Python"], location="Remote")
    job = JobItem(job_id="j1", portal="test", title="Backend Dev", description="We build React apps in Python.")
    ranked = keyword_fallback_rank(job, profile)
    assert "Python" in ranked.matched_skills
    assert "R" not in ranked.matched_skills


def test_feedback_unseen_jobs_and_graded_metrics(tmp_path):
    db = Database(str(tmp_path / "feat.db"))
    fb = db.record_match_feedback("usr_1", "run_1", "job_1", "good", "Great fit")
    assert fb["label"] == "good"

    first = db.filter_unseen_jobs("usr_1", ["j1", "j2", "j3"])
    assert first == ["j1", "j2", "j3"]
    second = db.filter_unseen_jobs("usr_1", ["j2", "j3", "j4"])
    assert second == ["j4"]

    assert precision_at_k([2, 1, 0, 0, 0], k=3) == pytest.approx(2 / 3)
    assert ndcg_at_k([2, 1, 0], k=3) == pytest.approx(1.0)

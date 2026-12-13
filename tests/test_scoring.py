from src.dedupe import deduplicate_jobs
from src.llm.mock_provider import MockProvider
from src.models import CandidateProfile, JobItem
from src.scoring import compute_weighted_score, keyword_fallback_rank, score_and_split_jobs, verify_evidence_quotes
from src.skills_normalizer import extract_key_jd_sections, normalize_skill_list


def test_skill_normalization_tech_and_nontech():
    skills = normalize_skill_list(["JS", "JavaScript", "py", "Python3", "MS Excel", "excel", "GA4", "k8s"])
    assert skills == ["JavaScript", "Python", "Excel", "Google Analytics", "Kubernetes"]


def test_extract_key_jd_sections_preserves_requirements():
    filler = "About our company culture and perks. " * 80
    req = "Requirements: 2+ years Python, NLP, PyTorch, and FastAPI experience."
    extracted = extract_key_jd_sections(filler + "\n" + req, max_chars=900)
    assert "PyTorch" in extracted
    assert "FastAPI" in extracted


def test_weighted_formula_exact():
    # 0.45*100 + 0.25*80 + 0.15*60 + 0.15*100 = 45 + 20 + 9 + 15 = 89
    assert compute_weighted_score(100, 80, 60, 100) == 89


def test_quote_verification():
    jd = "We need strong Python and FastAPI skills to build NLP pipelines."
    verified = verify_evidence_quotes(
        [
            {"skill": "py", "status": "matched", "quote": "Python and FastAPI"},
            {"skill": "Rust", "status": "missing", "quote": "5 years Rust required"},
        ],
        jd,
    )
    assert verified[0].skill == "Python"
    assert verified[0].verified is True
    assert verified[1].skill == "Rust"
    assert verified[1].verified is False


def test_keyword_fallback_is_honestly_labeled():
    profile = CandidateProfile(skills=["Python", "NLP"], location="Islamabad")
    job = JobItem(job_id="j1", portal="test", title="NLP Engineer", location="Remote", description="Python and NLP role")
    ranked = keyword_fallback_rank(job, profile)
    assert ranked.scoring_method == "keyword_fallback"
    assert ranked.is_ai_verdict is False
    assert "Keyword overlap estimate" in ranked.verdict


def test_strict_min_match_split():
    profile = CandidateProfile(skills=["Python", "NLP"], location="Islamabad", target_roles=["AI Engineer"])
    jobs = [
        JobItem(job_id="j1", portal="test", title="AI Engineer", location="Remote", description="Python and NLP"),
        JobItem(job_id="j2", portal="test", title="Pastry Chef", location="Paris", description="French croissants"),
    ]
    primary, other, _ = score_and_split_jobs(jobs, profile, provider=None, min_match=70)
    assert all(r.match_score >= 70 for r in primary)
    assert all(r.match_score < 70 for r in other)


def test_deduplicate_across_portals():
    j1 = JobItem(job_id="a", portal="linkedin", title="AI Engineer", company="Acme Inc.", location="Remote", description="Short")
    j2 = JobItem(job_id="b", portal="remotive", title="AI Engineer", company="Acme", location="Remote", description="Much longer description", contact_email="hr@acme.com")
    deduped = deduplicate_jobs([j1, j2])
    assert len(deduped) == 1
    assert deduped[0].job_id == "b"


def test_mock_llm_scoring_produces_verified_results():
    profile = CandidateProfile(skills=["Python", "NLP"], location="Remote", target_roles=["AI Engineer"])
    jobs = [JobItem(job_id="j1", portal="test", title="AI Engineer", location="Remote", description="Python and NLP experience")]
    primary, other, _ = score_and_split_jobs(jobs, profile, provider=MockProvider(), min_match=65)
    assert len(primary) == 1
    assert primary[0].scoring_method == "llm"
    assert primary[0].is_ai_verdict is True
    assert primary[0].evidence[0].verified is True

"""Transparent, verifiable job scoring engine:
- Hybrid / embedding / TF-IDF shortlisting -> LLM multi-component scoring
- Formula: 0.45*skills + 0.25*experience + 0.15*level + 0.15*location
- Whole-term skill matching (C, C++, C#, R, Go, .NET safe) + semantic cluster matching
- Evidence quote verification and source line highlighting against actual JD text
- Prompt-injection defense (untrusted data delimiters)
- Honest labeling of keyword fallback scores (never disguised as AI verdicts)
- Strict minimum score split into primary_matches and other_possibilities
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal

from pydantic import BaseModel, Field

from src.llm.base import LLMProvider
from src.llm.embeddings import rank_by_embedding_similarity
from src.models import CandidateProfile, EvidenceQuote, JobItem, RankedJob, ScoreBreakdown
from src.prompts import SYSTEM_PROMPT_DEFENSE
from src.security import wrap_untrusted_text
from src.skills_normalizer import (
    find_semantic_skill_matches,
    normalize_skill,
    normalize_skill_list,
    skill_matches_text,
)

logger = logging.getLogger(__name__)

WEIGHTS = {
    "skills": 0.45,
    "experience": 0.25,
    "level": 0.15,
    "location": 0.15,
}


class _LLMJobScoreItem(BaseModel):
    job_id: str
    skills_score: int = Field(ge=0, le=100)
    experience_score: int = Field(ge=0, le=100)
    level_score: int = Field(ge=0, le=100)
    location_score: int = Field(ge=0, le=100)
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    evidence: list[dict[str, str]] = Field(default_factory=list)
    verdict: str = ""
    resume_tweaks: list[str] = Field(default_factory=list)
    interview_focus: list[str] = Field(default_factory=list)


class _LLMBatchScoreResponse(BaseModel):
    results: list[_LLMJobScoreItem] = Field(default_factory=list)


def compute_weighted_score(skills: int, experience: int, level: int, location: int) -> int:
    raw = (
        WEIGHTS["skills"] * max(0, min(100, skills))
        + WEIGHTS["experience"] * max(0, min(100, experience))
        + WEIGHTS["level"] * max(0, min(100, level))
        + WEIGHTS["location"] * max(0, min(100, location))
    )
    return int(round(raw))


def find_evidence_line(quote: str, job_text: str) -> str:
    """Return the exact line from the job post containing the evidence quote (for UI highlighting)."""
    norm_quote = re.sub(r"\s+", " ", (quote or "").strip().lower())
    if not norm_quote:
        return ""
    for line in (job_text or "").splitlines():
        clean_line = line.strip()
        if clean_line and norm_quote in re.sub(r"\s+", " ", clean_line.lower()):
            return clean_line[:240]
    return ""


def verify_evidence_quotes(raw_evidence: list[dict[str, str]], job_text: str) -> list[EvidenceQuote]:
    """Verify that each quoted snippet from the LLM actually exists in the job description."""
    norm_job = re.sub(r"\s+", " ", (job_text or "").lower())
    verified_list: list[EvidenceQuote] = []
    for item in raw_evidence:
        skill = normalize_skill(item.get("skill", ""))
        status: Literal["matched", "missing"] = (
            "missing" if str(item.get("status", "")).lower() == "missing" else "matched"
        )
        quote = (item.get("quote") or "").strip()
        if not skill:
            continue
        norm_quote = re.sub(r"\s+", " ", quote.lower())
        exists = bool(norm_quote and len(norm_quote) >= 2 and norm_quote in norm_job)
        verified_list.append(EvidenceQuote(skill=skill, status=status, quote=quote, verified=exists))
    return verified_list


def keyword_fallback_rank(job: JobItem, profile: CandidateProfile, embed_sim: float = 0.0) -> RankedJob:
    """Honest, clearly labeled whole-term keyword-overlap estimate when LLM scoring is unavailable."""
    norm_skills = normalize_skill_list(profile.skills)
    job_blob = f"{job.title}\n{job.key_sections or job.description}"
    matched = [s for s in norm_skills if skill_matches_text(s, job_blob)]
    semantic_hits = find_semantic_skill_matches(norm_skills, job_blob)

    effective_matches = len(matched) + 0.5 * len(semantic_hits)
    skills_score = min(100, int(round((effective_matches / max(1, min(6, len(norm_skills)))) * 85 + embed_sim * 25)))
    loc_targets = [loc.lower() for loc in ([profile.location] + profile.target_locations) if loc]
    job_loc = f"{job.location} {job.work_type}".lower()
    location_score = 90 if ("remote" in job_loc or any(t.split(",")[0] in job_loc for t in loc_targets)) else 55
    experience_score = min(90, int(round(50 + embed_sim * 40)))
    level_score = 70

    total = compute_weighted_score(skills_score, experience_score, level_score, location_score)
    evidence: list[EvidenceQuote] = []
    for s in matched[:5]:
        line = find_evidence_line(s, job_blob) or s
        evidence.append(EvidenceQuote(skill=s, status="matched", quote=line, verified=skill_matches_text(s, job_blob)))

    return RankedJob(
        match_score=total,
        scoring_method="keyword_fallback",
        is_ai_verdict=False,
        bucket="similarity_only",
        breakdown=ScoreBreakdown(
            skills_score=skills_score,
            experience_score=experience_score,
            level_score=level_score,
            location_score=location_score,
        ),
        matched_skills=matched[:6],
        missing_skills=[],
        evidence=evidence,
        verdict="Keyword overlap estimate only (AI scoring unavailable for this posting).",
        resume_tweaks=[],
        interview_focus=[],
        job=job,
    )


def score_and_split_jobs(
    jobs: list[JobItem],
    profile: CandidateProfile,
    provider: LLMProvider | None,
    min_match: int = 65,
    shortlist_size: int = 24,
) -> tuple[list[RankedJob], list[RankedJob], str]:
    """Shortlist with embeddings, score top jobs with LLM, and split strictly by min_match.

    Returns (primary_matches, other_possibilities, shortlist_method).
    """
    if not jobs:
        return [], [], "none"

    norm_profile_skills = normalize_skill_list(profile.skills)
    query_blob = (
        f"Field: {profile.field}. Roles: {', '.join(profile.target_roles)}. "
        f"Skills: {', '.join(norm_profile_skills)}. Summary: {profile.summary}"
    )
    job_blobs = [f"{j.title} {j.company} {j.location} {j.key_sections or j.description[:1500]}" for j in jobs]

    sims, shortlist_method = rank_by_embedding_similarity(query_blob, job_blobs, provider=provider)
    indexed = sorted(zip(sims, jobs, strict=False), key=lambda pair: pair[0], reverse=True)
    top_pairs = indexed[:shortlist_size]
    overflow_pairs = indexed[shortlist_size:]

    score_map: dict[str, _LLMJobScoreItem] = {}
    if provider is not None:
        batch_size = 8
        batches = [top_pairs[i : i + batch_size] for i in range(0, len(top_pairs), batch_size)]

        def _score_batch(batch: list[tuple[float, JobItem]]) -> list[_LLMJobScoreItem]:
            compact = [
                {
                    "job_id": j.job_id,
                    "title": j.title,
                    "company": j.company,
                    "location": j.location,
                    "work_type": j.work_type,
                    "seniority": j.seniority,
                    "key_sections": (j.key_sections or j.description)[:2000],
                }
                for _, j in batch
            ]
            profile_json = json.dumps(
                {
                    "field": profile.field,
                    "experience_level": profile.experience_level,
                    "years_experience": profile.years_experience,
                    "location": profile.location,
                    "target_locations": profile.target_locations,
                    "target_roles": profile.target_roles,
                    "skills": norm_profile_skills[:25],
                },
                ensure_ascii=False,
            )
            prompt = f"""Score each job on four separate 0-100 dimensions for this candidate.
Require a short exact quote copied verbatim from the job description for each matched or missing skill.

{wrap_untrusted_text("candidate_profile", profile_json, max_chars=2500)}

{wrap_untrusted_text("job_listings", json.dumps(compact, ensure_ascii=False), max_chars=18000)}

Return ONLY valid JSON:
{{
  "results": [
    {{
      "job_id": "string",
      "skills_score": 0-100,
      "experience_score": 0-100,
      "level_score": 0-100,
      "location_score": 0-100,
      "matched_skills": ["canonical skill names"],
      "missing_skills": ["canonical skill names"],
      "evidence": [{{"skill": "string", "status": "matched|missing", "quote": "exact short quote from job text"}}],
      "verdict": "1-2 clear sentences explaining the score",
      "resume_tweaks": ["2 specific CV improvements for this role"],
      "interview_focus": ["2 likely interview topics for this role"]
    }}
  ]
}}
"""
            parsed = provider.generate_structured(
                prompt=prompt,
                schema=_LLMBatchScoreResponse,
                system_instruction=SYSTEM_PROMPT_DEFENSE,
            )
            return parsed.results

        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = [ex.submit(_score_batch, b) for b in batches]
            for fut in as_completed(futs):
                try:
                    for item in fut.result():
                        score_map[item.job_id] = item
                except Exception as exc:
                    logger.warning("LLM scoring batch failed; falling back to keyword estimate: %s", exc)

    all_ranked: list[RankedJob] = []
    for sim, job in top_pairs:
        sc = score_map.get(job.job_id)
        if sc is not None:
            total = compute_weighted_score(sc.skills_score, sc.experience_score, sc.level_score, sc.location_score)
            verified_evidence = verify_evidence_quotes(sc.evidence, f"{job.title}\n{job.description}")
            all_ranked.append(
                RankedJob(
                    match_score=total,
                    scoring_method="llm",
                    is_ai_verdict=True,
                    bucket="ai_verified",
                    breakdown=ScoreBreakdown(
                        skills_score=sc.skills_score,
                        experience_score=sc.experience_score,
                        level_score=sc.level_score,
                        location_score=sc.location_score,
                    ),
                    matched_skills=normalize_skill_list(sc.matched_skills)[:8],
                    missing_skills=normalize_skill_list(sc.missing_skills)[:6],
                    evidence=verified_evidence,
                    verdict=sc.verdict or "Evaluated across skills, experience, level, and location.",
                    resume_tweaks=sc.resume_tweaks[:4],
                    interview_focus=sc.interview_focus[:4],
                    job=job,
                )
            )
        else:
            all_ranked.append(keyword_fallback_rank(job, profile, embed_sim=sim))

    for sim, job in overflow_pairs:
        all_ranked.append(keyword_fallback_rank(job, profile, embed_sim=sim))

    all_ranked.sort(key=lambda r: (r.match_score, r.is_ai_verdict), reverse=True)

    primary = [r for r in all_ranked if r.match_score >= min_match]
    other = [r for r in all_ranked if r.match_score < min_match]
    return primary, other, shortlist_method

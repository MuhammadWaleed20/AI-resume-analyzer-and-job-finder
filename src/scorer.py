"""Score and rank scraped jobs against a parsed ResumeProfile."""

from __future__ import annotations

import re

from src.analyzer import extract_skills
from src.models import JobListing, MatchedJob, ResumeProfile

LEVEL_RANK = {
    "internship": 1,
    "entry": 2,
    "associate": 3,
    "mid": 4,
    "director": 5,
    "executive": 6,
}


def _infer_job_level(job: JobListing) -> str:
    blob = f"{job.seniority} {job.title}".lower()
    if any(k in blob for k in ("intern", "internship")):
        return "internship"
    if any(k in blob for k in ("entry", "junior", "jr.", "graduate", "fresher")):
        return "entry"
    if any(k in blob for k in ("associate",)):
        return "associate"
    if any(k in blob for k in ("director", "vp", "head of", "principal", "staff")):
        return "director"
    if any(k in blob for k in ("chief", "cto", "ceo", "executive")):
        return "executive"
    if any(k in blob for k in ("senior", "sr.", "mid-senior", "lead")):
        return "mid"
    return ""


def _score_skills(cv_skills: list[str], job: JobListing) -> tuple[int, list[str], list[str]]:
    job_blob = f"{job.title} {job.description}"
    job_skills = extract_skills(job_blob)
    cv_set = set(cv_skills)
    job_set = set(job_skills)

    matched = sorted(cv_set & job_set)
    missing = sorted(job_set - cv_set)

    if not job_set:
        title_hits = [s for s in cv_skills if re.search(rf"\b{re.escape(s.lower())}\b", job.title.lower())]
        return (65 if title_hits else 45), title_hits, []

    ratio = len(matched) / len(job_set)
    bonus = min(15, len(matched) * 3)
    return min(100, int(round(ratio * 85 + bonus))), matched, missing[:8]


def _score_title(target_roles: list[str], job_title: str) -> int:
    jt = job_title.lower()
    if not target_roles:
        return 60
    best = 0
    for role in target_roles:
        tokens = [t for t in re.findall(r"[a-z0-9+#]+", role.lower()) if len(t) > 1]
        if not tokens:
            continue
        hits = sum(1 for t in tokens if t in jt)
        score = int(round((hits / len(tokens)) * 100))
        best = max(best, score)
    return max(best, 20)


def _score_level(cv_level: str, job: JobListing) -> int:
    job_level = _infer_job_level(job)
    if not job_level:
        return 75
    diff = abs(LEVEL_RANK.get(cv_level, 2) - LEVEL_RANK.get(job_level, 2))
    return {0: 100, 1: 80, 2: 50}.get(diff, 20)


def _score_location(profile: ResumeProfile, job: JobListing) -> int:
    if job.work_type == "remote" or "remote" in job.location.lower():
        return 100 if profile.remote_preferred else 85
    if not profile.location:
        return 75
    if profile.location.lower() in job.location.lower():
        return 100
    return 45


def score_jobs(profile: ResumeProfile, jobs: list[JobListing]) -> list[MatchedJob]:
    """Score and sort jobs descending by weighted match score."""
    ranked: list[MatchedJob] = []
    for job in jobs:
        s_skill, matched, missing = _score_skills(profile.skills, job)
        s_title = _score_title(profile.target_roles, job.title)
        s_level = _score_level(profile.experience_level, job)
        s_loc = _score_location(profile, job)

        overall = int(round(s_skill * 0.50 + s_title * 0.25 + s_level * 0.15 + s_loc * 0.10))
        ranked.append(
            MatchedJob(
                match_score=overall,
                skill_score=s_skill,
                title_score=s_title,
                level_score=s_level,
                location_score=s_loc,
                matched_skills=matched,
                missing_skills=missing,
                job=job,
            )
        )

    ranked.sort(key=lambda m: (m.match_score, len(m.matched_skills)), reverse=True)
    return ranked

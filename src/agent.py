"""High-Precision Autonomous Gemini Job Hunt & Email Application Agent."""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from google import genai
from google.genai import types

from src.models import CandidateProfile, JobItem, RankedJob
from src.scrapers import (
    scrape_greenhouse,
    scrape_himalayas,
    scrape_indeed,
    scrape_linkedin,
    scrape_remoteok,
    scrape_remotive,
    scrape_rozee,
    scrape_wwr,
)

FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-flash-lite"]
MIN_SIMILARITY_SCORE = 70  # Strict threshold: only highly relevant jobs pass
MAX_FINAL_JOBS = 15        # Keep the list focused, clean, and high-signal


def _get_client() -> tuple[genai.Client, str]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        raise RuntimeError("Missing GEMINI_API_KEY in .env. Get a free key at https://aistudio.google.com/apikey")
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
    return genai.Client(api_key=api_key), model


def _clean_json(text: str) -> str:
    return re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()


def _is_retryable(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(code in msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "OVERLOADED"))


def _call_with_fallback(
    fn: Callable[[str], Any],
    primary_model: str,
    on_retry: Callable[[str], None] | None = None,
) -> Any:
    models = [primary_model] + [m for m in FALLBACK_MODELS if m != primary_model]
    last_err: Exception | None = None
    for idx, m in enumerate(models):
        for attempt in range(2):
            try:
                return fn(m)
            except Exception as exc:
                last_err = exc
                if not _is_retryable(exc):
                    raise
                if attempt == 0:
                    if on_retry:
                        on_retry(f"Model {m} busy (503/429), retrying in 2s...")
                    time.sleep(2)
                elif idx + 1 < len(models) and on_retry:
                    on_retry(f"Model {m} unavailable, switching to {models[idx + 1]}...")
                    time.sleep(1)
    if last_err:
        raise last_err
    raise RuntimeError("All Gemini models failed.")


def _pre_filter_candidates(jobs: list[JobItem], profile: CandidateProfile) -> list[tuple[int, list[str], JobItem]]:
    """Fast local relevance filter to discard unrelated jobs before Gemini deep scoring."""
    skill_lower = [(s, s.lower()) for s in profile.skills if len(s.strip()) > 1]
    role_words = {
        w.lower()
        for r in (profile.target_roles + profile.search_queries)
        for w in re.findall(r"[a-zA-Z0-9+#]+", r)
        if len(w) > 2 and w.lower() not in {"and", "the", "for", "with", "engineer", "developer", "senior", "junior", "lead"}
    }

    scored: list[tuple[int, list[str], JobItem]] = []
    for job in jobs:
        title_low = job.title.lower()
        blob = f"{title_low} {job.description.lower()}"
        matched = [orig for orig, low in skill_lower if low in blob]
        title_hits = sum(1 for w in role_words if w in title_low)

        # Must have at least 1 skill match OR a direct role keyword in the title
        if len(matched) < 1 and title_hits == 0:
            continue

        prelim_score = min(95, 35 + len(matched) * 10 + title_hits * 18)
        scored.append((prelim_score, matched[:6], job))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:24]  # Send only the top 24 most promising jobs to Gemini for deep scoring


def run_job_agent(
    resume_text: str,
    portals: list[str],
    location_override: str = "",
    work_type: str = "",
    date_posted: str = "week",
    limit_per_portal: int = 10,
    min_match: int = MIN_SIMILARITY_SCORE,
    emit: Callable[[str, dict[str, Any]], None] | None = None,
) -> tuple[CandidateProfile, list[RankedJob]]:
    def _send(event: str, payload: dict[str, Any]) -> None:
        if emit:
            emit(event, payload)

    def _note(msg: str) -> None:
        _send("thought", {"text": msg})

    client, model = _get_client()

    # ── Phase 1: Deep Resume Analysis ──
    _note("Analyzing your CV to extract skills, seniority, location, and exact target roles...")

    profile_prompt = f"""Analyze this resume and return ONLY valid JSON:
{{
  "name": "string",
  "email": "string",
  "phone": "string",
  "location": "city or country string",
  "years_experience": float,
  "experience_level": "one of: internship, entry, associate, mid, director, executive",
  "target_roles": ["2-3 concise, exact job titles matching this CV"],
  "skills": ["list of key technical skills"],
  "search_queries": ["2 concise 2-word job search queries like 'AI Engineer' or 'Python Developer'"],
  "summary": "2-sentence professional summary of candidate strengths"
}}

RESUME:
{resume_text[:8000]}
"""
    prof_resp = _call_with_fallback(
        lambda m: client.models.generate_content(
            model=m,
            contents=profile_prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        ),
        primary_model=model,
        on_retry=_note,
    )
    profile = CandidateProfile(**json.loads(_clean_json(prof_resp.text or "{}")))
    if location_override.strip():
        profile.location = location_override.strip()

    _send("profile", profile.model_dump())

    primary_query = (
        profile.search_queries[0]
        if profile.search_queries
        else (profile.target_roles[0] if profile.target_roles else "Software Engineer")
    )
    _note(
        f"Profile locked: {profile.experience_level.title()} ({profile.years_experience} yrs) in "
        f"{profile.location or 'Worldwide'}. Hunting strictly for '{primary_query}'..."
    )

    # ── Phase 2: Direct Parallel Portal Scraping ──
    selected = {p.lower().strip() for p in portals if p.strip()}
    if not selected:
        raise RuntimeError("Select at least one job portal.")

    collected: dict[str, JobItem] = {}

    def _store(jobs: list[JobItem]) -> tuple[int, int]:
        added = 0
        emails = 0
        for j in jobs:
            key = f"{j.title.lower().strip()}::{j.company.lower().strip()}" if j.company else j.job_id
            if key not in collected:
                collected[key] = j
                added += 1
            if j.contact_email:
                emails += 1
        return added, emails

    portal_tasks: dict[str, Callable[[], tuple[list[JobItem], str]]] = {
        "linkedin": lambda: (
            scrape_linkedin(
                keywords=primary_query,
                location=profile.location,
                limit=limit_per_portal,
                date_posted=date_posted,
                work_type=work_type,
                experience=profile.experience_level,
                include_details=True,
            ),
            "ok",
        ),
        "indeed": lambda: scrape_indeed(
            keywords=primary_query,
            location=profile.location,
            limit=limit_per_portal,
            date_posted=date_posted,
        ),
        "remoteok": lambda: (scrape_remoteok(primary_query, limit=limit_per_portal), "ok"),
        "remotive": lambda: (scrape_remotive(primary_query, limit=limit_per_portal), "ok"),
        "himalayas": lambda: (scrape_himalayas(primary_query, limit=limit_per_portal), "ok"),
        "wwr": lambda: (scrape_wwr(primary_query, limit=limit_per_portal), "ok"),
        "greenhouse": lambda: (scrape_greenhouse(primary_query, limit=limit_per_portal), "ok"),
        "rozee": lambda: (scrape_rozee(primary_query, location=profile.location, limit=limit_per_portal), "ok"),
    }

    active_tasks = [(name, fn) for name, fn in portal_tasks.items() if name in selected]
    _send("tool_call", {"tool": "parallel_portal_search", "args": {"query": primary_query, "portals": [n for n, _ in active_tasks]}})

    with ThreadPoolExecutor(max_workers=min(8, len(active_tasks))) as ex:
        fut_map = {ex.submit(fn): name for name, fn in active_tasks}
        try:
            for fut in as_completed(fut_map, timeout=35):
                name = fut_map[fut]
                try:
                    jobs, status = fut.result(timeout=1)
                except Exception as exc:
                    jobs, status = [], f"error: {exc}"
                added, emails = _store(jobs)
                summary = f"{name.title()}: {len(jobs)} scanned ({added} unique)" if jobs else f"{name.title()}: 0 ({status})"
                _send("tool_result", {"tool": name, "summary": summary})
        except Exception:
            _note("Some slow portals timed out — filtering collected jobs.")

    all_jobs = list(collected.values())
    if not all_jobs:
        _note("No jobs found. Try broadening location or enabling more portals.")
        _send("jobs", {"items": []})
        return profile, []

    # ── Phase 3: Strict Pre-Filter + Deep Gemini Similarity Scoring ──
    candidates = _pre_filter_candidates(all_jobs, profile)
    if not candidates:
        candidates = [(50, [], j) for j in all_jobs[:12]]

    _note(f"Scanned {len(all_jobs)} jobs. Strictly evaluating the top {len(candidates)} closest matches with Gemini...")

    score_map: dict[str, dict[str, Any]] = {}
    batch_size = 12
    cand_jobs = [j for _, _, j in candidates]
    batches = [cand_jobs[i : i + batch_size] for i in range(0, len(cand_jobs), batch_size)]

    def _score_batch(batch: list[JobItem]) -> list[dict[str, Any]]:
        compact = [
            {
                "job_id": j.job_id,
                "portal": j.portal,
                "title": j.title,
                "company": j.company,
                "location": j.location,
                "seniority": j.seniority,
                "description": j.description[:450],
            }
            for j in batch
        ]
        rank_prompt = f"""You are an experienced technical recruiter. Score each job from 0 to 100 based on how well it matches this candidate's role, tech stack, and experience level.
Scoring guide:
- 80-100: Strong direct match on role and core skills.
- 65-79: Good relevant match with transferable skills or minor gaps.
- 50-64: Partial match (related domain, fewer overlapping tools).
- Below 50: Unrelated role or domain.

Candidate:
- Level: {profile.experience_level} ({profile.years_experience} yrs)
- Location: {profile.location}
- Target Roles: {', '.join(profile.target_roles)}
- Core Skills: {', '.join(profile.skills[:20])}

Jobs:
{json.dumps(compact, ensure_ascii=False)}

Return ONLY a valid JSON array:
[
  {{
    "job_id": "string",
    "match_score": integer 0-100,
    "matched_skills": ["up to 6 matched skills"],
    "missing_skills": ["up to 4 missing skills"],
    "ai_verdict": "1-2 clear, specific sentences explaining why this role fits this candidate"
  }}
]
"""
        resp = _call_with_fallback(
            lambda m: client.models.generate_content(
                model=m,
                contents=rank_prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            ),
            primary_model=model,
        )
        return json.loads(_clean_json(resp.text or "[]"))

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_score_batch, b) for b in batches]
        try:
            for fut in as_completed(futs, timeout=30):
                try:
                    for s in fut.result(timeout=1):
                        if isinstance(s, dict) and "job_id" in s:
                            score_map[s["job_id"]] = s
                except Exception:
                    pass
        except Exception:
            pass

    ranked: list[RankedJob] = []
    for prelim_score, prelim_skills, job in candidates:
        sc = score_map.get(job.job_id)
        if sc:
            ranked.append(
                RankedJob(
                    match_score=int(sc.get("match_score", prelim_score)),
                    matched_skills=sc.get("matched_skills", prelim_skills),
                    missing_skills=sc.get("missing_skills", []),
                    ai_verdict=sc.get("ai_verdict", "Strong alignment with candidate skills and role."),
                    job=job,
                )
            )
        else:
            ranked.append(
                RankedJob(
                    match_score=prelim_score,
                    matched_skills=prelim_skills,
                    missing_skills=[],
                    ai_verdict="Matched based on core CV skill overlap.",
                    job=job,
                )
            )

    ranked.sort(key=lambda r: r.match_score, reverse=True)

    # BALANCED HIGH-PRECISION FILTER: keep all jobs >= min_match, and guarantee at least 8 relevant jobs (>= 50%)
    threshold = max(50, min(90, int(min_match)))
    strict_matches = [r for r in ranked if r.match_score >= threshold][:MAX_FINAL_JOBS]

    if len(strict_matches) < 8:
        relevant_pool = [r for r in ranked if r.match_score >= 50]
        strict_matches = (relevant_pool[:10] if relevant_pool else ranked[:6])
        _note(f"Selected the top {len(strict_matches)} most relevant matches from {len(all_jobs)} scanned jobs.")
    else:
        _note(f"Filtered {len(all_jobs)} scraped jobs down to {len(strict_matches)} high-similarity matches ({threshold}%+).")

    _send("jobs", {"items": [r.model_dump() for r in strict_matches]})
    return profile, strict_matches


def draft_application_email(resume_text: str, profile: CandidateProfile, job: JobItem) -> dict[str, Any]:
    """Generate a simple, human, genuinely professional job application email."""
    client, model = _get_client()
    prompt = f"""Write a clean, simple, human-sounding job application email for the candidate below.

STRICT WRITING RULES (IMPORTANT):
1. Sound like a real, confident professional — NOT an AI template.
2. NEVER use cliches or robotic filler like: "I am thrilled to express my keen interest", "I am writing to express my enthusiasm", "leverage", "synergy", "dynamic", "cutting-edge", "passionate professional", "delve", or "aligns seamlessly".
3. Keep it short and easy to read: 120-160 words max, 3 short paragraphs separated by blank lines:
   - Paragraph 1: State the exact role you are applying for and a 1-sentence summary of your relevant background ({profile.experience_level} level, {profile.years_experience} years).
   - Paragraph 2: Share 2 concrete skills/projects from the resume that directly match the job requirements.
   - Paragraph 3: Mention that your CV is attached and invite a brief conversation.
4. Sign off cleanly with "Best regards," followed by the candidate's name, email, and phone (only include phone/email if present).
5. Subject line format: "Application for {job.title} - {profile.name or 'Candidate'}"

Return ONLY valid JSON:
{{
  "subject": "clean subject line",
  "body": "the email body with \\n\\n between paragraphs",
  "resume_tweaks": ["3 short, practical CV edits for this role"],
  "interview_focus": ["3 likely interview topics"]
}}

CANDIDATE:
Name: {profile.name}
Email: {profile.email}
Phone: {profile.phone}
Experience: {profile.experience_level} ({profile.years_experience} years)

RESUME:
{resume_text[:4500]}

JOB:
Title: {job.title}
Company: {job.company}
Location: {job.location}
Description: {job.description[:2200]}
"""
    resp = _call_with_fallback(
        lambda m: client.models.generate_content(
            model=m,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        ),
        primary_model=model,
    )
    return json.loads(_clean_json(resp.text or "{}"))

"""Autonomous Gemini Tool-Calling Job Hunt Agent (LinkedIn + Indeed) with auto-retry & model fallback."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Callable

from google import genai
from google.genai import types

from src.models import CandidateProfile, JobItem, RankedJob
from src.scrapers import scrape_indeed, scrape_linkedin

FALLBACK_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-flash-lite"]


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
    """Call Gemini with automatic retry and model fallback on 503/429 spikes."""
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
                    on_retry(f"Model {m} still unavailable, switching to {models[idx + 1]}...")
                    time.sleep(1)

    if last_err:
        raise last_err
    raise RuntimeError("All Gemini models failed.")


def run_job_agent(
    resume_text: str,
    use_linkedin: bool = True,
    use_indeed: bool = True,
    location_override: str = "",
    work_type: str = "",
    date_posted: str = "week",
    limit_per_portal: int = 20,
    emit: Callable[[str, dict[str, Any]], None] | None = None,
) -> tuple[CandidateProfile, list[RankedJob]]:
    """Run the autonomous Gemini agent loop and stream events via `emit(event_type, payload)`."""

    def _send(event: str, payload: dict[str, Any]) -> None:
        if emit:
            emit(event, payload)

    def _note(msg: str) -> None:
        _send("thought", {"text": msg})

    client, model = _get_client()

    # ── Phase 1: Deep Resume Analysis ──
    _note("Reading your CV and extracting skills, seniority, location, and optimal search strategy...")

    profile_prompt = f"""Analyze this resume and return ONLY valid JSON matching this schema:
{{
  "name": "string",
  "email": "string",
  "location": "city or country string",
  "years_experience": float,
  "experience_level": "one of: internship, entry, associate, mid, director, executive",
  "target_roles": ["2-3 concise job titles"],
  "skills": ["list of key technical skills"],
  "search_queries": ["2 concise LinkedIn/Indeed job search queries tailored to their level"],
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
    prof_data = json.loads(_clean_json(prof_resp.text or "{}"))
    profile = CandidateProfile(**prof_data)
    if location_override.strip():
        profile.location = location_override.strip()

    _send("profile", profile.model_dump())
    _note(
        f"Profile locked: {profile.experience_level.title()} level ({profile.years_experience} yrs) in "
        f"{profile.location or 'Worldwide'}. Target roles: {', '.join(profile.target_roles)}."
    )

    # ── Phase 2: Autonomous Gemini Tool-Calling Loop ──
    collected: dict[str, JobItem] = {}

    def search_linkedin_jobs(keywords: str, location: str = "", experience_level: str = "") -> str:
        """Search live job postings on LinkedIn matching keywords, location, and experience level."""
        _send(
            "tool_call",
            {
                "tool": "search_linkedin_jobs",
                "args": {"keywords": keywords, "location": location, "experience_level": experience_level},
            },
        )
        jobs = scrape_linkedin(
            keywords=keywords,
            location=location,
            limit=limit_per_portal,
            date_posted=date_posted,
            work_type=work_type,
            experience=experience_level or profile.experience_level,
            include_details=True,
        )
        added = 0
        for j in jobs:
            if j.job_id not in collected:
                collected[j.job_id] = j
                added += 1
        emails_found = sum(1 for j in jobs if j.contact_email)
        _send(
            "tool_result",
            {
                "tool": "search_linkedin_jobs",
                "summary": f"Found {len(jobs)} LinkedIn jobs ({added} new, {emails_found} with emails).",
            },
        )
        return json.dumps({"portal": "linkedin", "found": len(jobs), "sample_titles": [j.title for j in jobs[:5]]})

    def search_indeed_jobs(keywords: str, location: str = "") -> str:
        """Search live job postings on Indeed matching keywords and location."""
        _send("tool_call", {"tool": "search_indeed_jobs", "args": {"keywords": keywords, "location": location}})
        jobs, status = scrape_indeed(
            keywords=keywords,
            location=location,
            limit=limit_per_portal,
            date_posted=date_posted,
        )
        added = 0
        for j in jobs:
            if j.job_id not in collected:
                collected[j.job_id] = j
                added += 1
        msg = f"Found {len(jobs)} Indeed jobs ({added} new)." if jobs else f"Indeed returned 0 jobs ({status})."
        _send("tool_result", {"tool": "search_indeed_jobs", "summary": msg})
        return json.dumps({"portal": "indeed", "found": len(jobs), "status": status, "sample_titles": [j.title for j in jobs[:5]]})

    enabled_tools = []
    if use_linkedin:
        enabled_tools.append(search_linkedin_jobs)
    if use_indeed:
        enabled_tools.append(search_indeed_jobs)

    if not enabled_tools:
        raise RuntimeError("Enable at least one portal (LinkedIn or Indeed).")

    agent_prompt = f"""You are an autonomous Job Hunting AI Agent.
Candidate Profile:
- Level: {profile.experience_level} ({profile.years_experience} years)
- Location: {profile.location or 'Worldwide'}
- Target Roles: {', '.join(profile.target_roles)}
- Core Skills: {', '.join(profile.skills[:15])}
- Suggested Queries: {', '.join(profile.search_queries)}

Instructions:
1. Call the available job search tools (LinkedIn and/or Indeed) using 1-2 focused queries tailored to the candidate's roles and location.
2. If a location-specific search returns 0 jobs, try a broader query (e.g., country-wide or without junior/senior prefix).
3. Once you have collected jobs, stop calling tools and write a concise 2-sentence summary of what you found.
"""

    _note("Agent planning live search strategy across enabled portals...")

    def _run_chat(m: str):
        chat = client.chats.create(
            model=m,
            config=types.GenerateContentConfig(
                tools=enabled_tools,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=False, maximum_remote_calls=4),
            ),
        )
        return chat.send_message(agent_prompt)

    agent_summary = _call_with_fallback(_run_chat, primary_model=model, on_retry=_note)
    if agent_summary.text:
        _note(agent_summary.text.strip())

    all_jobs = list(collected.values())
    if not all_jobs:
        _send("jobs", {"items": []})
        return profile, []

    # ── Phase 3: AI-Powered Job Ranking (up to 50 jobs) ──
    _note(f"Evaluating {len(all_jobs)} scraped jobs against your CV for skill fit and seniority match...")

    compact_jobs = [
        {
            "job_id": j.job_id,
            "portal": j.portal,
            "title": j.title,
            "company": j.company,
            "location": j.location,
            "seniority": j.seniority,
            "description": j.description[:600],
        }
        for j in all_jobs[:50]
    ]

    rank_prompt = f"""Score each job from 0 to 100 for this candidate.
Candidate:
- Level: {profile.experience_level} ({profile.years_experience} yrs)
- Location: {profile.location}
- Skills: {', '.join(profile.skills)}
- Target Roles: {', '.join(profile.target_roles)}

Jobs:
{json.dumps(compact_jobs, ensure_ascii=False)}

Return ONLY valid JSON array of objects, one per job_id:
[
  {{
    "job_id": "string",
    "match_score": integer 0-100,
    "matched_skills": ["up to 6 matched skills"],
    "missing_skills": ["up to 5 missing skills from the JD"],
    "ai_verdict": "1 concise sentence explaining why this is a strong/weak fit"
  }}
]
"""
    rank_resp = _call_with_fallback(
        lambda m: client.models.generate_content(
            model=m,
            contents=rank_prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        ),
        primary_model=model,
        on_retry=_note,
    )
    scores_list = json.loads(_clean_json(rank_resp.text or "[]"))
    score_map = {item["job_id"]: item for item in scores_list if isinstance(item, dict) and "job_id" in item}

    ranked: list[RankedJob] = []
    for job in all_jobs:
        sc = score_map.get(job.job_id, {})
        ranked.append(
            RankedJob(
                match_score=int(sc.get("match_score", 50)),
                matched_skills=sc.get("matched_skills", []),
                missing_skills=sc.get("missing_skills", []),
                ai_verdict=sc.get("ai_verdict", "Evaluated against candidate profile."),
                job=job,
            )
        )

    ranked.sort(key=lambda r: r.match_score, reverse=True)
    _send("jobs", {"items": [r.model_dump() for r in ranked]})
    return profile, ranked


def tailor_for_job(resume_text: str, job: JobItem) -> dict[str, Any]:
    """Generate a tailored cover letter pitch and 3 resume bullet tweaks for a specific job."""
    client, model = _get_client()
    prompt = f"""You are an expert technical career coach.
Given the candidate's resume and target job below, return ONLY valid JSON:
{{
  "cover_letter": "A punchy, 150-word tailored cover letter / recruiter message",
  "resume_tweaks": ["3 specific, actionable edits to tailor their CV for this role"],
  "interview_focus": ["3 likely technical interview topics for this role"]
}}

CANDIDATE RESUME:
{resume_text[:5000]}

TARGET JOB:
Title: {job.title}
Company: {job.company}
Location: {job.location}
Description: {job.description[:2500]}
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

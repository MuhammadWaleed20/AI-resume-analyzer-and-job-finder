"""Autonomous Gemini Tool-Calling Job Hunt & Email Application Agent."""

from __future__ import annotations

import json
import os
import re
import time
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


def run_job_agent(
    resume_text: str,
    portals: list[str],
    location_override: str = "",
    work_type: str = "",
    date_posted: str = "week",
    limit_per_portal: int = 15,
    emit: Callable[[str, dict[str, Any]], None] | None = None,
) -> tuple[CandidateProfile, list[RankedJob]]:
    def _send(event: str, payload: dict[str, Any]) -> None:
        if emit:
            emit(event, payload)

    def _note(msg: str) -> None:
        _send("thought", {"text": msg})

    client, model = _get_client()

    # ── Phase 1: Deep Resume Analysis ──
    _note("Analyzing your CV with Gemini to extract seniority, core stack, location, and search strategy...")

    profile_prompt = f"""Analyze this resume and return ONLY valid JSON:
{{
  "name": "string",
  "email": "string",
  "phone": "string",
  "location": "city or country string",
  "years_experience": float,
  "experience_level": "one of: internship, entry, associate, mid, director, executive",
  "target_roles": ["2-3 concise job titles"],
  "skills": ["list of key technical skills"],
  "search_queries": ["2 concise job search queries tailored to their level"],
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
    _note(
        f"Profile ready: {profile.experience_level.title()} ({profile.years_experience} yrs) in "
        f"{profile.location or 'Worldwide'}. Target roles: {', '.join(profile.target_roles)}."
    )

    # ── Phase 2: Autonomous Multi-Portal Tool Calling ──
    collected: dict[str, JobItem] = {}
    selected = {p.lower().strip() for p in portals}
    if not selected:
        raise RuntimeError("Select at least one job portal.")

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

    def search_linkedin_jobs(keywords: str, location: str = "", experience_level: str = "") -> str:
        """Search live job postings on LinkedIn."""
        _send("tool_call", {"tool": "search_linkedin_jobs", "args": {"keywords": keywords, "location": location, "experience_level": experience_level}})
        jobs = scrape_linkedin(
            keywords=keywords,
            location=location,
            limit=limit_per_portal,
            date_posted=date_posted,
            work_type=work_type,
            experience=experience_level or profile.experience_level,
            include_details=True,
        )
        added, emails = _store(jobs)
        _send("tool_result", {"tool": "search_linkedin_jobs", "summary": f"LinkedIn: {len(jobs)} jobs ({added} new, {emails} with emails)."})
        return json.dumps({"portal": "linkedin", "found": len(jobs), "sample": [j.title for j in jobs[:4]]})

    def search_indeed_jobs(keywords: str, location: str = "") -> str:
        """Search live job postings on Indeed."""
        _send("tool_call", {"tool": "search_indeed_jobs", "args": {"keywords": keywords, "location": location}})
        jobs, status = scrape_indeed(keywords=keywords, location=location, limit=limit_per_portal, date_posted=date_posted)
        added, emails = _store(jobs)
        msg = f"Indeed: {len(jobs)} jobs ({added} new, {emails} with emails)." if jobs else f"Indeed: 0 jobs ({status})."
        _send("tool_result", {"tool": "search_indeed_jobs", "summary": msg})
        return json.dumps({"portal": "indeed", "found": len(jobs), "status": status})

    def search_global_remote_portals(keywords: str) -> str:
        """Search enabled global remote & direct ATS portals (RemoteOK, Remotive, Himalayas, WWR, Greenhouse, Rozee.pk)."""
        _send("tool_call", {"tool": "search_global_remote_portals", "args": {"keywords": keywords}})
        counts: dict[str, int] = {}
        dispatch = [
            ("remoteok", lambda: scrape_remoteok(keywords, limit=limit_per_portal)),
            ("remotive", lambda: scrape_remotive(keywords, limit=limit_per_portal)),
            ("himalayas", lambda: scrape_himalayas(keywords, limit=limit_per_portal)),
            ("wwr", lambda: scrape_wwr(keywords, limit=limit_per_portal)),
            ("greenhouse", lambda: scrape_greenhouse(keywords, limit=limit_per_portal)),
            ("rozee", lambda: scrape_rozee(keywords, location=profile.location, limit=limit_per_portal)),
        ]
        for name, fn in dispatch:
            if name in selected:
                found = fn()
                _store(found)
                counts[name] = len(found)
        summary = ", ".join(f"{k}: {v}" for k, v in counts.items()) or "none enabled"
        _send("tool_result", {"tool": "search_global_remote_portals", "summary": f"Portals -> {summary}"})
        return json.dumps(counts)

    tools = []
    if "linkedin" in selected:
        tools.append(search_linkedin_jobs)
    if "indeed" in selected:
        tools.append(search_indeed_jobs)
    if selected - {"linkedin", "indeed"}:
        tools.append(search_global_remote_portals)

    agent_prompt = f"""You are an autonomous Job Hunting AI Agent.
Candidate:
- Level: {profile.experience_level} ({profile.years_experience} yrs)
- Location: {profile.location or 'Worldwide'}
- Target Roles: {', '.join(profile.target_roles)}
- Core Skills: {', '.join(profile.skills[:15])}
- Suggested Queries: {', '.join(profile.search_queries)}

Instructions:
1. Call EVERY available search tool at least once with focused queries tailored to the candidate's roles and location.
2. If a city-specific LinkedIn search returns 0 jobs, retry with a broader query.
3. After gathering jobs, stop calling tools and give a crisp 2-sentence summary of what you found.
"""
    _note(f"Agent dispatching live searches across {len(selected)} selected portals...")

    def _run_chat(m: str):
        chat = client.chats.create(
            model=m,
            config=types.GenerateContentConfig(
                tools=tools,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=False, maximum_remote_calls=6),
            ),
        )
        return chat.send_message(agent_prompt)

    summary_resp = _call_with_fallback(_run_chat, primary_model=model, on_retry=_note)
    if summary_resp.text:
        _note(summary_resp.text.strip())

    all_jobs = list(collected.values())
    if not all_jobs:
        _send("jobs", {"items": []})
        return profile, []

    # ── Phase 3: AI-Powered Ranking (up to 60 jobs) ──
    _note(f"Scoring {len(all_jobs)} unique jobs against your CV for skill alignment and seniority fit...")

    compact = [
        {
            "job_id": j.job_id,
            "portal": j.portal,
            "title": j.title,
            "company": j.company,
            "location": j.location,
            "seniority": j.seniority,
            "description": j.description[:550],
        }
        for j in all_jobs[:60]
    ]

    rank_prompt = f"""Score each job from 0 to 100 for this candidate.
Candidate:
- Level: {profile.experience_level} ({profile.years_experience} yrs)
- Location: {profile.location}
- Skills: {', '.join(profile.skills)}
- Target Roles: {', '.join(profile.target_roles)}

Jobs:
{json.dumps(compact, ensure_ascii=False)}

Return ONLY a valid JSON array:
[
  {{
    "job_id": "string",
    "match_score": integer 0-100,
    "matched_skills": ["up to 6 matched skills"],
    "missing_skills": ["up to 5 missing skills"],
    "ai_verdict": "1 concise sentence explaining the fit"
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
    scores = json.loads(_clean_json(rank_resp.text or "[]"))
    score_map = {s["job_id"]: s for s in scores if isinstance(s, dict) and "job_id" in s}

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


def draft_application_email(resume_text: str, profile: CandidateProfile, job: JobItem) -> dict[str, Any]:
    """Generate a tailored, experience-level-appropriate professional application email + CV tips."""
    client, model = _get_client()
    prompt = f"""You are an executive career strategist writing a real job application email on behalf of the candidate.
Tailor the tone, positioning, and emphasis strictly to the candidate's experience level ({profile.experience_level}, {profile.years_experience} years):
- For internship/entry: emphasize strong fundamentals, rapid learning, hands-on projects, and enthusiasm.
- For associate/mid: emphasize production impact, ownership, measurable outcomes, and relevant stack depth.
- For director/executive: emphasize architectural leadership, team/business impact, and strategic alignment.

Return ONLY valid JSON:
{{
  "subject": "Professional email subject line (e.g., Application for <Role> — <Candidate Name>)",
  "body": "Polished, concise (160-220 words), natural-sounding professional application email mentioning that their CV is attached, highlighting 2-3 specific achievements from the resume that match the job, and ending with a clear sign-off using the candidate's real name and contact details.",
  "resume_tweaks": ["3 specific, actionable edits to tailor their CV for this role"],
  "interview_focus": ["3 likely technical interview topics for this role"]
}}

CANDIDATE PROFILE:
Name: {profile.name}
Email: {profile.email}
Phone: {profile.phone}
Level: {profile.experience_level} ({profile.years_experience} yrs)

CANDIDATE RESUME:
{resume_text[:5000]}

TARGET JOB:
Title: {job.title}
Company: {job.company}
Location: {job.location}
Seniority: {job.seniority}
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

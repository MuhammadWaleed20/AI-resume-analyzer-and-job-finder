"""Cross-source job deduplication using normalized title, company, and location."""

from __future__ import annotations

import re

from src.models import JobItem

CORP_SUFFIX_RE = re.compile(r"\b(inc|llc|ltd|limited|corp|corporation|pvt|private|plc|gmbh|co)\b\.?", re.I)


def _norm_text(value: str) -> str:
    s = CORP_SUFFIX_RE.sub("", (value or "").lower())
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _dedupe_key(job: JobItem) -> str:
    title = _norm_text(job.title)
    company = _norm_text(job.company)
    # Normalize location to primary city/country token or 'remote'
    loc_raw = _norm_text(job.location)
    loc = "remote" if "remote" in loc_raw else (loc_raw.split()[0] if loc_raw else "")
    if company:
        return f"{title}::{company}::{loc}"
    return f"{title}::{job.url or job.job_id}"


def deduplicate_jobs(jobs: list[JobItem]) -> list[JobItem]:
    """Remove duplicates across portals, preferring the entry with richer description or contact email."""
    best: dict[str, JobItem] = {}
    for job in jobs:
        key = _dedupe_key(job)
        existing = best.get(key)
        if existing is None:
            best[key] = job
            continue
        # Keep whichever posting has more useful information (email + longer description)
        existing_richness = (1000 if existing.contact_email else 0) + len(existing.description)
        new_richness = (1000 if job.contact_email else 0) + len(job.description)
        if new_richness > existing_richness:
            best[key] = job
    return list(best.values())

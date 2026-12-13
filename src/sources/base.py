"""Base interface and shared normalization helpers for all job source adapters."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from src.models import JobItem, SourceStatus
from src.security import detect_scam_signals, sanitize_job_url
from src.skills_normalizer import extract_key_jd_sections

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
VISA_YES_RE = re.compile(r"(visa\s+sponsor(ship|ed)?\s+(available|provided|offered)|we\s+sponsor\s+visas?)", re.I)
VISA_NO_RE = re.compile(r"(no\s+visa\s+sponsor(ship)?|unable\s+to\s+sponsor|cannot\s+sponsor\s+visas?)", re.I)


@dataclass
class SearchRequest:
    queries: list[str]
    locations: list[str] = field(default_factory=list)
    work_type: str = ""  # remote | hybrid | onsite | ""
    date_posted: str = "week"  # 24h | week | month | any
    experience_level: str = ""
    limit: int = 12
    custom_boards: dict[str, list[str]] = field(default_factory=dict)  # {"greenhouse": [...], "lever": [...], "ashby": [...]}


@dataclass
class SourceResult:
    jobs: list[JobItem]
    status: SourceStatus


def extract_emails(text: str) -> str:
    found = sorted(set(EMAIL_RE.findall(text or "")))
    clean = [
        e
        for e in found
        if not e.lower().startswith(("noreply", "no-reply", "donotreply", "example@"))
        and not e.lower().endswith((".png", ".jpg", ".jpeg", ".svg", ".webp"))
    ]
    return "; ".join(clean)


def strip_html(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True) if html else ""


def detect_visa_sponsorship(text: str, explicit_flag: bool | None = None) -> bool | None:
    if explicit_flag is not None:
        return explicit_flag
    if VISA_NO_RE.search(text or ""):
        return False
    if VISA_YES_RE.search(text or ""):
        return True
    return None


def finalize_job(job: JobItem) -> JobItem:
    """Apply URL safety, extract key JD sections, and attach cautious scam warnings."""
    job.url = sanitize_job_url(job.url)
    if not job.contact_email and job.description:
        job.contact_email = extract_emails(job.description)
    if job.visa_sponsorship is None and job.description:
        job.visa_sponsorship = detect_visa_sponsorship(job.description)
    job.key_sections = extract_key_jd_sections(job.description, max_chars=2400)
    job.scam_warnings = detect_scam_signals(job)
    return job


class JobSourceAdapter(ABC):
    name: str = ""
    label: str = ""
    supports_non_tech: bool = True

    @abstractmethod
    def search(self, req: SearchRequest) -> SourceResult:
        """Fetch jobs for the request and always return an explicit SourceStatus."""

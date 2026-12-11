"""LinkedIn public guest job board adapter (no cookies required)."""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobListing, ResumeProfile
from src.portals.base import BasePortal, create_session, get_with_retry, pace

DATE_MAP = {"24h": "r86400", "week": "r604800", "month": "r2592000"}
WORK_TYPE_MAP = {"onsite": "1", "remote": "2", "hybrid": "3"}
EXPERIENCE_MAP = {"internship": "1", "entry": "2", "associate": "3", "mid": "4", "director": "5", "executive": "6"}


def _infer_work_type(text: str) -> str:
    low = text.lower()
    if "remote" in low:
        return "remote"
    if "hybrid" in low:
        return "hybrid"
    if "on-site" in low or "onsite" in low:
        return "onsite"
    return ""


class LinkedInPortal(BasePortal):
    name = "linkedin"
    label = "LinkedIn (Guest)"
    category = "Global & Local"

    def fetch(
        self,
        profile: ResumeProfile,
        limit: int = 10,
        date_posted: str = "week",
        work_type: str = "",
        include_details: bool = True,
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[JobListing]:
        session = create_session()
        jobs: list[JobListing] = []
        seen: set[str] = set()
        queries = profile.search_queries[:2] or ["Software Engineer"]

        try:
            for kw in queries:
                if len(jobs) >= limit:
                    break
                params = [f"keywords={quote_plus(kw)}", "start=0"]
                if profile.location:
                    params.append(f"location={quote_plus(profile.location)}")
                if date_posted in DATE_MAP:
                    params.append(f"f_TPR={DATE_MAP[date_posted]}")
                if work_type in WORK_TYPE_MAP:
                    params.append(f"f_WT={WORK_TYPE_MAP[work_type]}")
                if profile.experience_level in EXPERIENCE_MAP:
                    params.append(f"f_E={EXPERIENCE_MAP[profile.experience_level]}")

                url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + "&".join(params)
                if progress_cb:
                    progress_cb(f"[LinkedIn] Searching '{kw}' ({profile.location or 'Worldwide'})...")

                resp = get_with_retry(session, url)
                if not resp or resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                for card in soup.select("li"):
                    if len(jobs) >= limit:
                        break
                    base = card.select_one("div.base-card, div.job-search-card")
                    urn = (base.get("data-entity-urn") if base else "") or ""
                    link_el = card.select_one("a.base-card__full-link")
                    job_url = link_el.get("href", "").split("?")[0] if link_el else ""
                    m = re.search(r"(\d{6,})", urn or job_url)
                    if not m or m.group(1) in seen:
                        continue
                    jid = m.group(1)
                    seen.add(jid)

                    title_el = card.select_one("h3.base-search-card__title")
                    company_el = card.select_one("h4.base-search-card__subtitle")
                    loc_el = card.select_one("span.job-search-card__location")
                    date_el = card.select_one("time")
                    title = title_el.get_text(strip=True) if title_el else ""
                    if not title:
                        continue

                    desc, seniority, emp_type = "", "", ""
                    if include_details:
                        pace(0.6, 1.3)
                        d_resp = get_with_retry(session, f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}")
                        if d_resp and d_resp.status_code == 200:
                            dsoup = BeautifulSoup(d_resp.text, "html.parser")
                            desc_el = dsoup.select_one("div.show-more-less-html__markup, div.description__text")
                            desc = desc_el.get_text(" ", strip=True) if desc_el else ""
                            for item in dsoup.select("li.description__job-criteria-item"):
                                h, v = item.select_one("h3"), item.select_one("span")
                                if h and v:
                                    lbl = h.get_text(strip=True).lower()
                                    if "seniority" in lbl:
                                        seniority = v.get_text(strip=True)
                                    elif "employment" in lbl:
                                        emp_type = v.get_text(strip=True)

                    loc_text = loc_el.get_text(strip=True) if loc_el else profile.location
                    jobs.append(
                        JobListing(
                            job_id=f"li_{jid}",
                            source="linkedin",
                            title=title,
                            company=company_el.get_text(strip=True) if company_el else "",
                            location=loc_text,
                            posted_date=(date_el.get("datetime") or date_el.get_text(strip=True)) if date_el else "",
                            work_type=work_type or _infer_work_type(f"{title} {loc_text} {desc[:300]}"),
                            seniority=seniority,
                            employment_type=emp_type,
                            url=job_url or f"https://www.linkedin.com/jobs/view/{jid}/",
                            description=desc,
                            search_query=kw,
                        )
                    )
        finally:
            session.close()
        return jobs

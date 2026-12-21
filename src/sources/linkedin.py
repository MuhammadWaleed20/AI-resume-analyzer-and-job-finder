"""LinkedIn public guest job search adapter — never widens filters silently."""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job
from src.sources.http_client import http_get

logger = logging.getLogger(__name__)

LI_DATE_MAP = {"24h": "r86400", "week": "r604800", "month": "r2592000"}
LI_WORK_MAP = {"onsite": "1", "remote": "2", "hybrid": "3"}
LI_EXP_MAP = {"internship": "1", "entry": "2", "associate": "3", "mid": "4", "senior": "4", "director": "5", "executive": "6"}


class LinkedInAdapter(JobSourceAdapter):
    name = "linkedin"
    label = "LinkedIn"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        jobs: list[JobItem] = []
        seen: set[str] = set()
        locations = req.locations or [""]
        last_state = "empty"
        last_detail = ""

        for query in req.queries[:3]:
            for loc in locations[:2]:
                if len(jobs) >= req.limit:
                    break
                params = [f"keywords={quote_plus(query)}", "start=0"]
                if loc and loc.lower() != "remote":
                    params.append(f"location={quote_plus(loc)}")
                if req.date_posted in LI_DATE_MAP:
                    params.append(f"f_TPR={LI_DATE_MAP[req.date_posted]}")
                if req.work_type in LI_WORK_MAP:
                    params.append(f"f_WT={LI_WORK_MAP[req.work_type]}")
                elif loc.lower() == "remote":
                    params.append("f_WT=2")
                if req.experience_level in LI_EXP_MAP:
                    params.append(f"f_E={LI_EXP_MAP[req.experience_level]}")

                url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + "&".join(params)
                resp = http_get(url, headers={"Referer": "https://www.linkedin.com/jobs/search"}, retries=2, timeout=10)
                if not resp.ok:
                    last_state = resp.state
                    last_detail = resp.error_detail
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                for card in soup.select("li"):
                    if len(jobs) >= req.limit:
                        break
                    base = card.select_one("div.base-card, div.job-search-card")
                    urn = (base.get("data-entity-urn") if base else "") or ""
                    link_el = card.select_one("a.base-card__full-link")
                    href = str(link_el.get("href") or "").split("?")[0] if link_el else ""
                    m = re.search(r"(\d{6,})", str(urn or href))
                    if not m or m.group(1) in seen:
                        continue
                    jid = m.group(1)
                    seen.add(jid)

                    title_el = card.select_one("h3.base-search-card__title")
                    title = title_el.get_text(strip=True) if title_el else ""
                    if not title:
                        continue
                    comp_el = card.select_one("h4.base-search-card__subtitle")
                    loc_el = card.select_one("span.job-search-card__location")
                    t_el = card.select_one("time")

                    # Fetch job posting detail for full description
                    desc, seniority = "", ""
                    d_resp = http_get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}", retries=1, timeout=7)
                    if d_resp.ok:
                        ds = BeautifulSoup(d_resp.text, "html.parser")
                        d_el = ds.select_one("div.show-more-less-html__markup, div.description__text")
                        desc = d_el.get_text(" ", strip=True) if d_el else ""
                        for item in ds.select("li.description__job-criteria-item"):
                            h, v = item.select_one("h3"), item.select_one("span")
                            if h and v and "seniority" in h.get_text(strip=True).lower():
                                seniority = v.get_text(strip=True)

                    loc_text = loc_el.get_text(strip=True) if loc_el else loc
                    wt = req.work_type or (
                        "remote" if "remote" in f"{title} {loc_text}".lower()
                        else ("hybrid" if "hybrid" in f"{title} {loc_text}".lower() else "")
                    )
                    jobs.append(
                        finalize_job(
                            JobItem(
                                job_id=f"li_{jid}",
                                portal=self.name,
                                title=title,
                                company=comp_el.get_text(strip=True) if comp_el else "",
                                location=loc_text,
                                posted_date=str((t_el.get("datetime") or t_el.get_text(strip=True)) if t_el else ""),
                                work_type=wt,
                                seniority=seniority,
                                url=href or f"https://www.linkedin.com/jobs/view/{jid}/",
                                description=desc,
                                search_query=query,
                            )
                        )
                    )

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))

        suggestion = ""
        if last_state == "empty":
            suggestion = "No LinkedIn jobs matched your exact filters. Try changing Date Posted to 'Past Month' or broadening Location."
        return SourceResult(
            [],
            SourceStatus(
                source=self.name,
                status=last_state if last_state in {"blocked", "timeout", "error"} else "empty",  # type: ignore[arg-type]
                jobs_found=0,
                duration_ms=ms,
                detail=last_detail or "0 postings matched exact filters (filters were NOT widened silently).",
                widened_suggestion=suggestion,
            ),
        )

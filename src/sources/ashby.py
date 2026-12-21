"""Ashby public job board API adapter — supports user-added company slugs."""

from __future__ import annotations

import re
import time

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get

DEFAULT_ASHBY_BOARDS = ["linear", "notion", "ramp"]


class AshbyAdapter(JobSourceAdapter):
    name = "ashby"
    label = "Ashby ATS"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        slugs = req.custom_boards.get("ashby") or DEFAULT_ASHBY_BOARDS
        tokens = {t.lower() for q in req.queries for t in re.findall(r"[a-zA-Z0-9+#]+", q) if len(t) > 1}
        jobs: list[JobItem] = []
        last_state = "empty"
        last_detail = ""

        for slug in slugs[:10]:
            if len(jobs) >= req.limit:
                break
            clean_slug = re.sub(r"[^a-zA-Z0-9_-]", "", slug.strip())
            if not clean_slug:
                continue
            resp = http_get(
                f"https://api.ashbyhq.com/posting-api/job-board/{clean_slug}?includeCompensation=true",
                retries=1,
                timeout=8,
                expect_json=True,
            )
            if not resp.ok:
                last_state = resp.state
                last_detail = f"{clean_slug}: {resp.error_detail}"
                continue

            for item in (resp.json_data or {}).get("jobs", []):
                title = str(item.get("title", "")).strip()
                desc = str(item.get("descriptionPlain") or strip_html(str(item.get("descriptionHtml", "")))).strip()
                if tokens and not any(t in f"{title} {desc[:600]}".lower() for t in tokens):
                    continue
                loc = str(item.get("location") or "").strip()
                wt_raw = str(item.get("workplaceType") or "").lower()
                wt = "remote" if wt_raw == "remote" or item.get("isRemote") else ("hybrid" if wt_raw == "hybrid" else ("onsite" if wt_raw == "onsite" else ""))
                comp = item.get("compensation") or {}
                salary = str(comp.get("compensationTierSummary") or "").strip()
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"ash_{clean_slug}_{item.get('id', len(jobs))}",
                            portal=self.name,
                            title=title,
                            company=clean_slug.title(),
                            location=loc,
                            posted_date=str(item.get("publishedAt", ""))[:10],
                            work_type=wt,
                            salary=salary,
                            url=str(item.get("jobUrl") or item.get("applyUrl") or ""),
                            description=desc,
                            search_query=", ".join(req.queries[:2]),
                        )
                    )
                )
                if len(jobs) >= req.limit:
                    break

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))
        return SourceResult([], SourceStatus(source=self.name, status=last_state, duration_ms=ms, detail=last_detail))  # type: ignore[arg-type]

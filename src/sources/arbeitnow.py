"""Arbeitnow public job board API adapter (supports general/non-tech roles and visa sponsorship metadata)."""

from __future__ import annotations

import re
import time

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get


class ArbeitnowAdapter(JobSourceAdapter):
    name = "arbeitnow"
    label = "Arbeitnow"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        resp = http_get("https://www.arbeitnow.com/api/job-board-api", retries=1, timeout=9, expect_json=True)
        ms = int((time.perf_counter() - t0) * 1000)
        if not resp.ok:
            return SourceResult([], SourceStatus(source=self.name, status=resp.state, duration_ms=ms, detail=resp.error_detail))  # type: ignore[arg-type]

        tokens = {t.lower() for q in req.queries for t in re.findall(r"[a-zA-Z0-9+#]+", q) if len(t) > 1}
        jobs: list[JobItem] = []
        for item in (resp.json_data or {}).get("data", []):
            title = str(item.get("title", "")).strip()
            desc = strip_html(str(item.get("description", "")))
            tags = " ".join(item.get("tags") or [])
            if tokens and not any(t in f"{title} {tags} {desc[:500]}".lower() for t in tokens):
                continue
            jobs.append(
                finalize_job(
                    JobItem(
                        job_id=f"arb_{item.get('slug', len(jobs))}",
                        portal=self.name,
                        title=title,
                        company=str(item.get("company_name", "")).strip(),
                        location=str(item.get("location") or "").strip(),
                        work_type="remote" if item.get("remote") else "",
                        visa_sponsorship=bool(item.get("visa_sponsorship")) if item.get("visa_sponsorship") is not None else None,
                        url=str(item.get("url", "")),
                        description=desc,
                        search_query=", ".join(req.queries[:2]),
                    )
                )
            )
            if len(jobs) >= req.limit:
                break

        status = "success" if jobs else "empty"
        return SourceResult(jobs, SourceStatus(source=self.name, status=status, jobs_found=len(jobs), duration_ms=ms))  # type: ignore[arg-type]

"""Remotive public API adapter."""

from __future__ import annotations

import time
from urllib.parse import quote_plus

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get


class RemotiveAdapter(JobSourceAdapter):
    name = "remotive"
    label = "Remotive"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        jobs: list[JobItem] = []
        seen: set[str] = set()
        last_err_state = "empty"
        last_detail = ""

        for q in req.queries[:3]:
            if len(jobs) >= req.limit:
                break
            resp = http_get(f"https://remotive.com/api/remote-jobs?search={quote_plus(q)}&limit={req.limit}", retries=1, timeout=9, expect_json=True)
            if not resp.ok:
                last_err_state = resp.state
                last_detail = resp.error_detail
                continue
            for item in (resp.json_data or {}).get("jobs", []):
                jid = f"rem_{item.get('id', len(jobs))}"
                if jid in seen:
                    continue
                seen.add(jid)
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=jid,
                            portal=self.name,
                            title=str(item.get("title", "")).strip(),
                            company=str(item.get("company_name", "")).strip(),
                            location=str(item.get("candidate_required_location") or "Remote").strip(),
                            posted_date=str(item.get("publication_date", ""))[:10],
                            work_type="remote",
                            salary=str(item.get("salary") or "").strip(),
                            url=str(item.get("url", "")),
                            description=strip_html(str(item.get("description", ""))),
                            search_query=q,
                        )
                    )
                )
                if len(jobs) >= req.limit:
                    break

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))
        return SourceResult([], SourceStatus(source=self.name, status=last_err_state, duration_ms=ms, detail=last_detail))  # type: ignore[arg-type]

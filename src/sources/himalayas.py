"""Himalayas public API adapter."""

from __future__ import annotations

import time
from urllib.parse import quote_plus

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get


class HimalayasAdapter(JobSourceAdapter):
    name = "himalayas"
    label = "Himalayas"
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
            resp = http_get(f"https://himalayas.app/jobs/api/search?q={quote_plus(q)}&sort=recent", retries=1, timeout=9, expect_json=True)
            if not resp.ok:
                last_err_state = resp.state
                last_detail = resp.error_detail
                continue
            for item in (resp.json_data or {}).get("jobs", []):
                jid = f"him_{item.get('guid', len(jobs))}"
                if jid in seen:
                    continue
                seen.add(jid)
                locs = item.get("locationRestrictions") or ["Worldwide"]
                sen = item.get("seniority") or []
                min_s, max_s, cur = item.get("minSalary"), item.get("maxSalary"), item.get("currency", "USD")
                salary = f"{cur} {min_s:,}-{max_s:,}" if min_s and max_s else ""
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=jid,
                            portal=self.name,
                            title=str(item.get("title", "")).strip(),
                            company=str(item.get("companyName", "")).strip(),
                            location=", ".join(locs[:3]) if isinstance(locs, list) else str(locs),
                            posted_date=str(item.get("pubDate", ""))[:10],
                            work_type="remote",
                            seniority=", ".join(sen) if isinstance(sen, list) else str(sen),
                            salary=salary,
                            url=str(item.get("applicationLink") or item.get("guid") or ""),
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

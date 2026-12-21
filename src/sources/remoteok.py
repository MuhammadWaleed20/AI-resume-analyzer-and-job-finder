"""RemoteOK public JSON API adapter."""

from __future__ import annotations

import re
import time

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get


class RemoteOKAdapter(JobSourceAdapter):
    name = "remoteok"
    label = "RemoteOK"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        resp = http_get("https://remoteok.com/api", retries=1, timeout=9, expect_json=True)
        ms = int((time.perf_counter() - t0) * 1000)
        if not resp.ok:
            return SourceResult([], SourceStatus(source=self.name, status=resp.state, duration_ms=ms, detail=resp.error_detail))  # type: ignore[arg-type]

        tokens = {
            t.lower()
            for q in req.queries
            for t in re.findall(r"[a-zA-Z0-9+#]+", q)
            if len(t) > 1
        }
        jobs: list[JobItem] = []
        raw_list = resp.json_data[1:] if isinstance(resp.json_data, list) and len(resp.json_data) > 1 else []
        for item in raw_list:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            blob = f"{item.get('position', '')} {' '.join(item.get('tags', []))} {item.get('description', '')}".lower()
            if tokens and not any(t in blob for t in tokens):
                continue
            sal_min, sal_max = item.get("salary_min"), item.get("salary_max")
            salary = f"${sal_min:,}-${sal_max:,}" if sal_min and sal_max else ""
            jobs.append(
                finalize_job(
                    JobItem(
                        job_id=f"rok_{item.get('id', len(jobs))}",
                        portal=self.name,
                        title=str(item.get("position", "")).strip(),
                        company=str(item.get("company", "")).strip(),
                        location=str(item.get("location") or "Remote").strip(),
                        posted_date=str(item.get("date", ""))[:10],
                        work_type="remote",
                        salary=salary,
                        url=str(item.get("url") or item.get("apply_url") or ""),
                        description=strip_html(str(item.get("description", ""))),
                        search_query=", ".join(req.queries[:2]),
                    )
                )
            )
            if len(jobs) >= req.limit:
                break

        status = "success" if jobs else "empty"
        return SourceResult(jobs, SourceStatus(source=self.name, status=status, jobs_found=len(jobs), duration_ms=ms))  # type: ignore[arg-type]

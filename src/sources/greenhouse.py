"""Greenhouse public job board API adapter — supports user-added company slugs."""

from __future__ import annotations

import re
import time

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get

DEFAULT_GREENHOUSE_BOARDS = ["stripe", "cloudflare", "gitlab", "vercel", "anthropic"]


class GreenhouseAdapter(JobSourceAdapter):
    name = "greenhouse"
    label = "Greenhouse ATS"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        slugs = req.custom_boards.get("greenhouse") or DEFAULT_GREENHOUSE_BOARDS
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
                f"https://boards-api.greenhouse.io/v1/boards/{clean_slug}/jobs?content=true",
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
                desc = strip_html(str(item.get("content", "")))
                if tokens and not any(t in f"{title} {desc[:600]}".lower() for t in tokens):
                    continue
                loc = (item.get("location") or {}).get("name", "")
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"gh_{clean_slug}_{item.get('id', len(jobs))}",
                            portal=self.name,
                            title=title,
                            company=clean_slug.title(),
                            location=loc,
                            posted_date=str(item.get("updated_at", ""))[:10],
                            work_type="remote" if "remote" in loc.lower() else "",
                            url=str(item.get("absolute_url", "")),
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

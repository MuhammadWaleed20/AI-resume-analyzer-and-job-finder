"""Lever public postings API adapter — supports user-added company slugs."""

from __future__ import annotations

import re
import time

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get

DEFAULT_LEVER_BOARDS = ["netflix", "palantir", "spotify"]


class LeverAdapter(JobSourceAdapter):
    name = "lever"
    label = "Lever ATS"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        slugs = req.custom_boards.get("lever") or DEFAULT_LEVER_BOARDS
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
            resp = http_get(f"https://api.lever.co/v0/postings/{clean_slug}?mode=json", retries=1, timeout=8, expect_json=True)
            if not resp.ok:
                last_state = resp.state
                last_detail = f"{clean_slug}: {resp.error_detail}"
                continue
            if not isinstance(resp.json_data, list):
                continue

            for item in resp.json_data:
                title = str(item.get("text", "")).strip()
                desc = strip_html(str(item.get("description", ""))) + " " + strip_html(str(item.get("additional", "")))
                if tokens and not any(t in f"{title} {desc[:600]}".lower() for t in tokens):
                    continue
                cats = item.get("categories") or {}
                loc = str(cats.get("location") or "").strip()
                wt_raw = str(item.get("workplaceType") or "").lower()
                wt = "remote" if "remote" in wt_raw or "remote" in loc.lower() else ("hybrid" if "hybrid" in wt_raw else "")
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"lev_{clean_slug}_{item.get('id', len(jobs))}",
                            portal=self.name,
                            title=title,
                            company=clean_slug.title(),
                            location=loc,
                            work_type=wt,
                            url=str(item.get("hostedUrl") or item.get("applyUrl") or ""),
                            description=desc.strip(),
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

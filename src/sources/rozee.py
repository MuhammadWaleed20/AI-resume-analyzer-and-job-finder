"""Rozee.pk public search adapter (Pakistan — supports tech and non-tech fields)."""

from __future__ import annotations

import re
import time
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job
from src.sources.http_client import http_get


class RozeeAdapter(JobSourceAdapter):
    name = "rozee"
    label = "Rozee.pk (Pakistan)"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        jobs: list[JobItem] = []
        seen: set[str] = set()
        last_state = "empty"
        last_detail = ""

        for q in req.queries[:2]:
            if len(jobs) >= req.limit:
                break
            resp = http_get(f"https://www.rozee.pk/job/jsearch/q/{quote_plus(q)}", retries=1, timeout=9)
            if not resp.ok:
                last_state = resp.state
                last_detail = resp.error_detail
                continue

            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.select("a[href*='-jobs-']"):
                href = str(a.get("href") or "")
                if not href or href in seen:
                    continue
                title = a.get_text(" ", strip=True)
                if len(title) < 4:
                    continue
                seen.add(href)
                full_url = href if href.startswith("http") else f"https://www.rozee.pk{href}"
                m = re.search(r"-(\d+)(?:\.html)?$", full_url)
                jid = m.group(1) if m else str(len(jobs))
                card = a.find_parent(["div", "article", "li"])
                card_text = card.get_text(" | ", strip=True) if card else ""
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"roz_{jid}",
                            portal=self.name,
                            title=title,
                            company="",
                            location=(req.locations[0] if req.locations else "Pakistan"),
                            work_type="remote" if "remote" in card_text.lower() else "",
                            url=full_url,
                            description=card_text[:1200],
                            search_query=q,
                        )
                    )
                )
                if len(jobs) >= req.limit:
                    break

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))
        return SourceResult([], SourceStatus(source=self.name, status=last_state, duration_ms=ms, detail=last_detail))  # type: ignore[arg-type]

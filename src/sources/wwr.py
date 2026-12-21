"""We Work Remotely public RSS adapter (covers programming, marketing, finance, design, support)."""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import http_get

logger = logging.getLogger(__name__)

WWR_FEEDS = [
    "https://weworkremotely.com/remote-jobs.rss",
]


class WeWorkRemotelyAdapter(JobSourceAdapter):
    name = "wwr"
    label = "We Work Remotely"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        jobs: list[JobItem] = []
        seen: set[str] = set()
        tokens = {t.lower() for q in req.queries for t in re.findall(r"[a-zA-Z0-9+#]+", q) if len(t) > 1}
        last_state = "empty"
        last_detail = ""

        for feed_url in WWR_FEEDS:
            resp = http_get(feed_url, retries=1, timeout=9)
            if not resp.ok:
                last_state = resp.state
                last_detail = resp.error_detail
                continue
            try:
                xml_root = ET.fromstring(resp.text)
            except ET.ParseError as exc:
                logger.warning("WWR RSS parse error: %s", exc)
                last_state = "error"
                last_detail = f"RSS parse error: {exc}"
                continue

            for item in xml_root.findall(".//item"):
                if len(jobs) >= req.limit:
                    break
                raw_title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not raw_title or link in seen:
                    continue
                seen.add(link)
                company, title = ([p.strip() for p in raw_title.split(":", 1)] if ":" in raw_title else ("", raw_title))
                desc = strip_html(item.findtext("description") or "")
                if tokens and not any(t in f"{title} {desc[:600]}".lower() for t in tokens):
                    continue
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"wwr_{abs(hash(link)) % 10**9}",
                            portal=self.name,
                            title=title,
                            company=company,
                            location=(item.findtext("region") or "Remote").strip(),
                            posted_date=(item.findtext("pubDate") or "")[:16],
                            work_type="remote",
                            url=link,
                            description=desc,
                            search_query=", ".join(req.queries[:2]),
                        )
                    )
                )

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))
        return SourceResult([], SourceStatus(source=self.name, status=last_state, duration_ms=ms, detail=last_detail))  # type: ignore[arg-type]

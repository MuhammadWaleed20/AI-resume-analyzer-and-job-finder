"""Indeed job search adapter with regional domain routing, TLS impersonation, and optional local headed browser fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job, strip_html
from src.sources.http_client import DEFAULT_HEADERS, http_get

logger = logging.getLogger(__name__)

INDEED_DATE_MAP = {"24h": "1", "week": "7", "month": "30"}


def _indeed_domain(location: str) -> str:
    low = (location or "").lower()
    if any(k in low for k in ("pakistan", "islamabad", "lahore", "karachi", "rawalpindi", "peshawar")):
        return "https://pk.indeed.com"
    if any(k in low for k in ("uk", "united kingdom", "london", "manchester")):
        return "https://uk.indeed.com"
    if any(k in low for k in ("canada", "toronto", "vancouver")):
        return "https://ca.indeed.com"
    if any(k in low for k in ("uae", "dubai", "abu dhabi")):
        return "https://ae.indeed.com"
    return "https://www.indeed.com"


def _parse_indeed_html(html: str, base_domain: str, query: str, limit: int) -> list[JobItem]:
    jobs: list[JobItem] = []
    seen: set[str] = set()

    m = re.search(r'window\.mosaic\.providerData\["mosaic-provider-jobcards"\]\s*=\s*(\{.*?\});', html, re.S)
    if m:
        try:
            payload = json.loads(m.group(1))
            results = payload.get("metaData", {}).get("mosaicProviderJobCardsModel", {}).get("results", [])
            for r in results:
                jk = str(r.get("jobkey") or "")
                if not jk or jk in seen:
                    continue
                seen.add(jk)
                snippet = strip_html(str(r.get("snippet", "")))
                loc = str(r.get("formattedLocation") or "").strip()
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=f"ind_{jk}",
                            portal="indeed",
                            title=str(r.get("title") or r.get("displayTitle") or "").strip(),
                            company=str(r.get("company") or "").strip(),
                            location=loc,
                            posted_date=str(r.get("formattedRelativeTime") or "").strip(),
                            work_type="remote" if "remote" in loc.lower() else "",
                            url=f"{base_domain}/viewjob?jk={jk}",
                            description=snippet,
                            search_query=query,
                        )
                    )
                )
                if len(jobs) >= limit:
                    return jobs
        except Exception as exc:
            logger.debug("Indeed mosaic JSON parse skipped: %s", exc)

    soup = BeautifulSoup(html, "html.parser")
    for card in soup.select("div.job_seen_beacon, td.resultContent"):
        if len(jobs) >= limit:
            break
        a = card.select_one("a[data-jk], h2.jobTitle a")
        if not a:
            continue
        jk = a.get("data-jk") or ""
        href = a.get("href") or ""
        if not jk:
            km = re.search(r"jk=([a-zA-Z0-9]+)", href)
            jk = km.group(1) if km else str(len(jobs))
        if jk in seen:
            continue
        seen.add(jk)
        comp = card.select_one("span[data-testid='company-name'], span.companyName")
        loc_el = card.select_one("div[data-testid='text-location'], div.companyLocation")
        snip = card.select_one("div.job-snippet, ul")
        loc_text = loc_el.get_text(strip=True) if loc_el else ""
        snip_text = snip.get_text(" ", strip=True) if snip else ""
        jobs.append(
            finalize_job(
                JobItem(
                    job_id=f"ind_{jk}",
                    portal="indeed",
                    title=a.get_text(" ", strip=True),
                    company=comp.get_text(strip=True) if comp else "",
                    location=loc_text,
                    work_type="remote" if "remote" in loc_text.lower() else "",
                    url=f"{base_domain}/viewjob?jk={jk}",
                    description=snip_text,
                    search_query=query,
                )
            )
        )
    return jobs


def _fetch_with_curl_cffi(url: str, base_domain: str) -> tuple[bool, str, bool]:
    """Attempt Chrome TLS impersonation via curl_cffi if installed. Returns (ok, html, is_challenge)."""
    try:
        from curl_cffi import requests as curl_requests

        with curl_requests.Session(impersonate="chrome") as s:
            resp = s.get(url, headers={**DEFAULT_HEADERS, "Referer": base_domain + "/"}, timeout=10)
            body = resp.text or ""
            is_challenge = (
                resp.status_code in {403, 429}
                or "challenge-platform" in body
                or "cf-turnstile" in body
                or "verify you are human" in body.lower()
            )
            return (resp.status_code == 200 and not is_challenge), body, is_challenge
    except Exception:
        return False, "", False


def _fetch_with_headed_browser(url: str) -> str:
    """Optional local headed Chrome window so the user can complete human verification once."""
    try:
        # Windows fix: uvicorn --reload uses SelectorEventLoop, which breaks Playwright subprocesses
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

        try:
            from patchright.sync_api import sync_playwright
        except ImportError:
            from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=False, channel="chrome")
            except Exception:
                browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            try:
                page.wait_for_selector("div.job_seen_beacon, td.resultContent", timeout=25000)
            except Exception:
                pass
            html = page.content()
            browser.close()
            return html
    except Exception as exc:
        logger.warning("Indeed headed browser fallback failed: %s", exc)
        return ""


class IndeedAdapter(JobSourceAdapter):
    name = "indeed"
    label = "Indeed"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        loc = next((l for l in req.locations if l and l.lower() != "remote"), "")
        base = _indeed_domain(loc)
        query = req.queries[0] if req.queries else "Software Engineer"

        params = [f"q={quote_plus(query)}"]
        if loc:
            params.append(f"l={quote_plus(loc)}")
        if req.date_posted in INDEED_DATE_MAP:
            params.append(f"fromage={INDEED_DATE_MAP[req.date_posted]}")
        url = f"{base}/jobs?" + "&".join(params)

        # 1. Try curl_cffi Chrome TLS impersonation first
        ok, html, is_challenge = _fetch_with_curl_cffi(url, base)
        if ok:
            jobs = _parse_indeed_html(html, base, query, req.limit)
            if jobs:
                ms = int((time.perf_counter() - t0) * 1000)
                return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))

        # 2. Fallback to standard shared HTTP client
        if not is_challenge:
            resp = http_get(url, headers={"Referer": base + "/"}, retries=1, timeout=9)
            if resp.ok:
                jobs = _parse_indeed_html(resp.text, base, query, req.limit)
                if jobs:
                    ms = int((time.perf_counter() - t0) * 1000)
                    return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))
            elif resp.state == "blocked":
                is_challenge = True

        # 3. Optional local headed browser fallback (set INDEED_HEADED_FALLBACK=1 in .env for local use)
        if is_challenge and os.getenv("INDEED_HEADED_FALLBACK", "0").strip() == "1" and os.getenv("PUBLIC_MODE", "false").lower() != "true":
            headed_html = _fetch_with_headed_browser(url)
            if headed_html:
                jobs = _parse_indeed_html(headed_html, base, query, req.limit)
                if jobs:
                    ms = int((time.perf_counter() - t0) * 1000)
                    return SourceResult(jobs, SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms))

        ms = int((time.perf_counter() - t0) * 1000)
        return SourceResult(
            [],
            SourceStatus(
                source=self.name,
                status="blocked" if is_challenge else "empty",
                jobs_found=0,
                duration_ms=ms,
                detail="Blocked by human verification challenge." if is_challenge else "No jobs returned.",
            ),
        )
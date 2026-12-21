"""Indeed adapter — uses python-jobspy (Indeed mobile/GraphQL API, no CAPTCHA) with curl_cffi/RSS fallback."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.config import get_settings
from src.models import JobItem, SourceStatus
from src.sources.base import JobSourceAdapter, SearchRequest, SourceResult, finalize_job

logger = logging.getLogger(__name__)

try:
    from curl_cffi import requests as cffi_requests

    _IMPERSONATE = True
except ImportError:
    import requests as cffi_requests  # type: ignore[import-untyped,no-redef]

    _IMPERSONATE = False

US_STATE_ABBRS = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "in",
    "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv",
    "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd", "tn",
    "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
}

US_STATE_RE = re.compile(r",\s*([a-z]{2})(?:\s+\d{5})?$", re.I)

COUNTRY_KEYWORDS: list[tuple[tuple[str, ...], str, str]] = [
    (("usa", "united states", "u.s.", "u.s.a.", "new york", "san francisco", "san jose", "seattle", "austin", "chicago", "boston", "indianapolis"), "USA", "www.indeed.com"),
    (("pakistan", "islamabad", "lahore", "karachi", "rawalpindi", "peshawar", "faisalabad", "multan", "pk"), "Pakistan", "pk.indeed.com"),
    (("uk", "united kingdom", "london", "manchester", "birmingham", "england"), "UK", "uk.indeed.com"),
    (("canada", "toronto", "vancouver", "montreal", "ottawa", "calgary"), "Canada", "ca.indeed.com"),
    (("uae", "united arab emirates", "dubai", "abu dhabi", "sharjah", "ae"), "United Arab Emirates", "ae.indeed.com"),
    (("india", "bangalore", "bengaluru", "mumbai", "delhi", "hyderabad", "pune", "chennai"), "India", "in.indeed.com"),
    (("germany", "berlin", "munich", "hamburg"), "Germany", "de.indeed.com"),
    (("australia", "sydney", "melbourne", "brisbane"), "Australia", "au.indeed.com"),
    (("saudi", "saudi arabia", "riyadh", "jeddah"), "Saudi Arabia", "sa.indeed.com"),
    (("singapore", "sg"), "Singapore", "sg.indeed.com"),
    (("netherlands", "amsterdam", "rotterdam"), "Netherlands", "nl.indeed.com"),
    (("ireland", "dublin"), "Ireland", "ie.indeed.com"),
    (("france", "paris", "lyon"), "France", "fr.indeed.com"),
]

HOURS_MAP = {"24h": 24, "week": 168, "month": 720}
FROMAGE = {"24h": "1", "week": "7", "month": "30"}
BLOCK_MARKERS = ("are you a robot", "hcaptcha", "cf-challenge", "challenge-platform", "verify you are human")

HEADERS = {
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "accept-language": "en-US,en;q=0.9",
    "cache-control": "no-cache",
    "pragma": "no-cache",
}

_tls = threading.local()


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s.lower() in {"nan", "none", "nat"} else s


def _detect_country(locations: list[str]) -> tuple[str, str, str]:
    """Return (location_query, country_indeed, domain) without misclassifying US states or unknown countries."""
    for loc in locations:
        clean = (loc or "").strip()
        low = clean.lower()
        if not low or low == "remote":
            continue
        # 1. Check explicit US "City, ST" pattern first (prevents San Jose, CA -> Canada and Indianapolis, IN -> India)
        m = US_STATE_RE.search(low)
        if m and m.group(1).lower() in US_STATE_ABBRS and "canada" not in low and "india" not in low:
            return clean, "USA", "www.indeed.com"
        # 2. Match explicit country/city keywords
        for keys, country_name, domain in COUNTRY_KEYWORDS:
            if any(re.search(rf"\b{re.escape(k)}\b", low) for k in keys):
                return clean, country_name, domain
        # 3. Unknown country: do NOT silently force USA
        return clean, "", "www.indeed.com"
    return "", "", "www.indeed.com"


def _format_salary(row: dict[str, Any]) -> str:
    lo = _clean_str(row.get("min_amount"))
    hi = _clean_str(row.get("max_amount"))
    cur = _clean_str(row.get("currency")) or "$"
    interval = _clean_str(row.get("interval"))
    if lo and hi:
        return f"{cur} {lo}-{hi} {interval}".strip()
    if lo:
        return f"{cur} {lo} {interval}".strip()
    return ""


def _fetch_via_jobspy(req: SearchRequest, loc: str, country: str) -> tuple[list[JobItem], str]:
    """Fetch Indeed jobs via python-jobspy (uses Indeed's GraphQL API — no CAPTCHA)."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return [], "jobspy_not_installed"

    cfg = get_settings()
    proxies = [cfg.indeed_proxy] if cfg.indeed_proxy else None
    hours_old = HOURS_MAP.get(req.date_posted)
    is_remote = req.work_type == "remote" or any(x.lower() == "remote" for x in req.locations)

    jobs: list[JobItem] = []
    seen: set[str] = set()

    for query in req.queries[:2]:
        if len(jobs) >= req.limit:
            break
        try:
            kwargs: dict[str, Any] = {
                "site_name": ["indeed"],
                "search_term": query,
                "results_wanted": max(1, req.limit - len(jobs)),
                "country_indeed": country,
                "verbose": 0,
            }
            if loc:
                kwargs["location"] = loc
            if hours_old:
                kwargs["hours_old"] = hours_old
            if is_remote and not loc:
                kwargs["is_remote"] = True
            if proxies:
                kwargs["proxies"] = proxies

            df = scrape_jobs(**kwargs)
            if df is None or df.empty:
                continue

            for row in df.to_dict(orient="records"):
                url = _clean_str(row.get("job_url")) or _clean_str(row.get("job_url_direct"))
                title = _clean_str(row.get("title"))
                if not title:
                    continue
                m = re.search(r"jk=([0-9a-zA-Z]+)", url)
                raw_id = _clean_str(row.get("id")) or (m.group(1) if m else str(len(jobs)))
                jid = f"in_{raw_id}"
                if jid in seen:
                    continue
                seen.add(jid)

                job_loc = _clean_str(row.get("location")) or loc
                remote_flag = row.get("is_remote") is True or "remote" in job_loc.lower()
                jobs.append(
                    finalize_job(
                        JobItem(
                            job_id=jid,
                            portal="indeed",
                            title=title,
                            company=_clean_str(row.get("company")),
                            location=job_loc,
                            posted_date=_clean_str(row.get("date_posted")),
                            work_type="remote" if remote_flag else "",
                            salary=_format_salary(row),
                            url=url,
                            description=_clean_str(row.get("description")),
                            search_query=query,
                        )
                    )
                )
                if len(jobs) >= req.limit:
                    break
        except Exception as exc:
            logger.warning("Indeed jobspy fetch failed for '%s': %s", query, exc)

    return jobs, f"via jobspy ({country})" if jobs else "jobspy_empty"


def _session():
    s = getattr(_tls, "session", None)
    if s is None:
        if _IMPERSONATE:
            s = cffi_requests.Session(impersonate="chrome")
        else:
            s = cffi_requests.Session()
            s.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    )
                }
            )
        s.headers.update(HEADERS)
        _tls.session = s
    return s


def _get(url: str, timeout: int = 12) -> tuple[int, str]:
    p = get_settings().indeed_proxy
    proxies = {"http": p, "https": p} if p else None
    try:
        r = _session().get(url, timeout=timeout, proxies=proxies, allow_redirects=True)
        return r.status_code, (r.text or "")
    except Exception as exc:
        logger.warning("Indeed request failed %s: %s", url, exc)
        return 0, ""


def _is_blocked(status: int, body: str) -> bool:
    if status in (403, 429, 999):
        return True
    if status == 200:
        head = body[:4000].lower()
        return any(m in head for m in BLOCK_MARKERS) and "jobKey" not in body
    return False


def _extract_json_after(text: str, marker: str) -> dict | None:
    i = text.find(marker)
    if i < 0:
        return None
    j = text.find("{", i)
    if j < 0:
        return None
    depth, in_str, esc = 0, False, False
    for k in range(j, min(len(text), j + 4_000_000)):
        ch = text[k]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[j : k + 1])
                except ValueError:
                    return None
    return None


def _parse_cards(body: str, domain: str, query: str, limit: int) -> list[JobItem]:
    blob = (
        _extract_json_after(body, "mosaic-provider-jobcards")
        or _extract_json_after(body, "window._initialData")
        or {}
    )
    cards = (
        (blob.get("metaData") or {}).get("mosaicProviderJobCardsModel", {}).get("results")
        or blob.get("results")
        or []
    )
    jobs: list[JobItem] = []
    for c in cards:
        jk = str(c.get("jobKey") or "").strip()
        title = str(c.get("title") or "").strip()
        if not jk or not title:
            continue
        loc = str(c.get("formattedLocation") or c.get("remoteLocation") or "").strip()
        jobs.append(
            finalize_job(
                JobItem(
                    job_id=f"in_{jk}",
                    portal="indeed",
                    title=title,
                    company=str(c.get("company") or "").strip(),
                    location=loc,
                    posted_date=str(c.get("formattedRelativeTime") or ""),
                    work_type="remote" if "remote" in loc.lower() else "",
                    url=f"https://{domain}/viewjob?jk={jk}",
                    description=str(c.get("jobDescription") or "").strip(),
                    search_query=query,
                )
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


def _parse_rss(body: str, query: str, limit: int) -> list[JobItem]:
    soup = BeautifulSoup(body, "xml")
    jobs: list[JobItem] = []
    for item in soup.find_all("item"):
        link_el = item.find("link")
        link = link_el.get_text(strip=True) if link_el else ""
        m = re.search(r"[?&]jk=([0-9a-f]+)", link)
        title_el = item.find("title")
        title = title_el.get_text(strip=True) if title_el else ""
        if not m or not title:
            continue
        src_el, date_el, desc_el = item.find("source"), item.find("pubDate"), item.find("description")
        jobs.append(
            finalize_job(
                JobItem(
                    job_id=f"in_{m.group(1)}",
                    portal="indeed",
                    title=title,
                    company=src_el.get_text(strip=True) if src_el else "",
                    location="",
                    posted_date=date_el.get_text(strip=True) if date_el else "",
                    url=link,
                    description=BeautifulSoup(desc_el.get_text(), "html.parser").get_text(" ", strip=True) if desc_el else "",
                    search_query=query,
                )
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


class IndeedAdapter(JobSourceAdapter):
    name = "indeed"
    label = "Indeed"
    supports_non_tech = True

    def search(self, req: SearchRequest) -> SourceResult:
        t0 = time.perf_counter()
        loc, country, domain = _detect_country(req.locations)
        cfg = get_settings()
        if cfg.indeed_domain:
            domain = cfg.indeed_domain

        # 1. Primary path: python-jobspy (uses Indeed's mobile GraphQL API — no CAPTCHA)
        js_jobs, js_note = _fetch_via_jobspy(req, loc, country)
        if js_jobs:
            ms = int((time.perf_counter() - t0) * 1000)
            return SourceResult(
                js_jobs,
                SourceStatus(source=self.name, status="success", jobs_found=len(js_jobs), duration_ms=ms, detail=js_note),
            )

        # 2. Fallback: direct curl_cffi HTML + RSS
        jobs: list[JobItem] = []
        seen: set[str] = set()
        state, detail = "empty", ""
        query = req.queries[0] if req.queries else "Software Engineer"

        qs = [f"q={quote_plus(query)}", "start=0"]
        if loc:
            qs.append(f"l={quote_plus(loc)}")
        if req.date_posted in FROMAGE:
            qs.append(f"fromage={FROMAGE[req.date_posted]}")
        if req.work_type == "remote":
            qs.append("sc=0kf%3Aattr(DSQF7)%3B")

        status, body = _get(f"https://{domain}/jobs?{'&'.join(qs)}")
        if _is_blocked(status, body):
            state, detail = "blocked", f"{domain} served a challenge page"
        elif status == 200:
            for j in _parse_cards(body, domain, query, req.limit):
                if j.job_id not in seen:
                    seen.add(j.job_id)
                    jobs.append(j)
            if jobs:
                state, detail = "success", f"via {domain}"

        if not jobs:
            status, body = _get(f"https://{domain}/rss?{'&'.join(qs)}")
            if status == 200 and "<item>" in body:
                for j in _parse_rss(body, query, req.limit):
                    if j.job_id not in seen:
                        seen.add(j.job_id)
                        jobs.append(j)
                if jobs:
                    state, detail = "success", "via RSS fallback"

        ms = int((time.perf_counter() - t0) * 1000)
        if jobs:
            return SourceResult(
                jobs,
                SourceStatus(source=self.name, status="success", jobs_found=len(jobs), duration_ms=ms, detail=detail),
            )

        suggestion = (
            "Run 'pip install -U python-jobspy' to fetch Indeed jobs without CAPTCHA."
            if js_note == "jobspy_not_installed"
            else ("Set INDEED_PROXY to a residential proxy if this persists." if state == "blocked" else "")
        )
        return SourceResult(
            [],
            SourceStatus(
                source=self.name,
                status=state,  # type: ignore[arg-type]
                jobs_found=0,
                duration_ms=ms,
                detail=detail or "0 postings matched exact filters.",
                widened_suggestion=suggestion,
            ),
        )
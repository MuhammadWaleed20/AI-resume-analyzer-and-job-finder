"""Dedicated LinkedIn (paginated guest API) and Indeed (L2 + Patchright fallback) scrapers with email extraction."""

from __future__ import annotations

import json
import os
import random
import re
import time
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobItem

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

LI_DATE_MAP = {"24h": "r86400", "week": "r604800", "month": "r2592000"}
LI_WORK_MAP = {"onsite": "1", "remote": "2", "hybrid": "3"}
LI_EXP_MAP = {"internship": "1", "entry": "2", "associate": "3", "mid": "4", "director": "5", "executive": "6"}
INDEED_DATE_MAP = {"24h": "1", "week": "7", "month": "30"}

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def _extract_emails(text: str) -> str:
    """Extract unique public contact emails from job descriptions, skipping noreply/placeholder addresses."""
    found = sorted(set(EMAIL_RE.findall(text or "")))
    clean = [
        e
        for e in found
        if not e.lower().startswith(("noreply", "no-reply", "donotreply", "example@"))
        and not e.lower().endswith((".png", ".jpg", ".jpeg", ".svg", ".webp"))
    ]
    return "; ".join(clean)


def _session():
    try:
        from curl_cffi import requests as curl_requests

        return curl_requests.Session(impersonate="chrome124")
    except Exception:
        import requests

        s = requests.Session()
        s.headers.update(HEADERS)
        return s


def _pace(lo: float = 0.7, hi: float = 1.6) -> None:
    time.sleep(random.uniform(lo, hi))


def _get(session, url: str, extra_headers: dict | None = None, retries: int = 3):
    proxy = os.getenv("HTTP_PROXY", "").strip()
    proxies = {"http": proxy, "https": proxy} if proxy else None
    headers = {**HEADERS, **(extra_headers or {})}
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, headers=headers, proxies=proxies, timeout=22)
            if resp.status_code == 200:
                return resp
            if resp.status_code in {429, 503, 999}:
                time.sleep(attempt * 2.2 + random.uniform(0.3, 1.0))
                continue
            return resp
        except Exception:
            time.sleep(attempt * 1.2)
    return None


def scrape_linkedin(
    keywords: str,
    location: str = "",
    limit: int = 20,
    date_posted: str = "week",
    work_type: str = "",
    experience: str = "",
    include_details: bool = True,
) -> list[JobItem]:
    """Scrape public LinkedIn job postings with pagination (start=0, 25, 50...) and email extraction."""
    s = _session()
    jobs: list[JobItem] = []
    seen: set[str] = set()
    try:
        start = 0
        while len(jobs) < limit and start < 150:
            params = [f"keywords={quote_plus(keywords)}", f"start={start}"]
            if location:
                params.append(f"location={quote_plus(location)}")
            if date_posted in LI_DATE_MAP:
                params.append(f"f_TPR={LI_DATE_MAP[date_posted]}")
            if work_type in LI_WORK_MAP:
                params.append(f"f_WT={LI_WORK_MAP[work_type]}")
            if experience in LI_EXP_MAP:
                params.append(f"f_E={LI_EXP_MAP[experience]}")

            url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + "&".join(params)
            resp = _get(s, url, extra_headers={"Referer": "https://www.linkedin.com/jobs/search"})
            if not resp or resp.status_code != 200 or not resp.text.strip():
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select("li")
            if not cards:
                break

            added_this_page = 0
            for card in cards:
                if len(jobs) >= limit:
                    break
                base = card.select_one("div.base-card, div.job-search-card")
                urn = (base.get("data-entity-urn") if base else "") or ""
                link_el = card.select_one("a.base-card__full-link")
                href = link_el.get("href", "").split("?")[0] if link_el else ""
                m = re.search(r"(\d{6,})", urn or href)
                if not m or m.group(1) in seen:
                    continue
                jid = m.group(1)
                seen.add(jid)

                title_el = card.select_one("h3.base-search-card__title")
                title = title_el.get_text(strip=True) if title_el else ""
                if not title:
                    continue
                comp_el = card.select_one("h4.base-search-card__subtitle")
                company = comp_el.get_text(strip=True) if comp_el else ""
                loc_el = card.select_one("span.job-search-card__location")
                loc = loc_el.get_text(strip=True) if loc_el else location
                t_el = card.select_one("time")
                posted = (t_el.get("datetime") or t_el.get_text(strip=True)) if t_el else ""

                desc, seniority = "", ""
                if include_details:
                    _pace(0.6, 1.3)
                    d_resp = _get(s, f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}")
                    if d_resp and d_resp.status_code == 200:
                        ds = BeautifulSoup(d_resp.text, "html.parser")
                        d_el = ds.select_one("div.show-more-less-html__markup, div.description__text")
                        desc = d_el.get_text(" ", strip=True) if d_el else ""
                        for item in ds.select("li.description__job-criteria-item"):
                            h, v = item.select_one("h3"), item.select_one("span")
                            if h and v and "seniority" in h.get_text(strip=True).lower():
                                seniority = v.get_text(strip=True)

                wt = work_type or (
                    "remote"
                    if "remote" in f"{title} {loc} {desc[:250]}".lower()
                    else ("hybrid" if "hybrid" in f"{title} {loc}".lower() else "")
                )
                jobs.append(
                    JobItem(
                        job_id=f"li_{jid}",
                        portal="linkedin",
                        title=title,
                        company=company,
                        location=loc,
                        posted_date=posted,
                        work_type=wt,
                        seniority=seniority,
                        contact_email=_extract_emails(desc),
                        url=href or f"https://www.linkedin.com/jobs/view/{jid}/",
                        description=desc,
                        search_query=keywords,
                    )
                )
                added_this_page += 1

            if added_this_page == 0:
                break
            start += 25
            _pace(1.0, 2.0)
    finally:
        s.close()
    return jobs


def _indeed_domain(location: str) -> str:
    low = location.lower()
    if any(k in low for k in ("pakistan", "islamabad", "lahore", "karachi", "rawalpindi", "peshawar")):
        return "https://pk.indeed.com"
    if any(k in low for k in ("uk", "united kingdom", "london", "manchester")):
        return "https://uk.indeed.com"
    if any(k in low for k in ("canada", "toronto", "vancouver")):
        return "https://ca.indeed.com"
    if any(k in low for k in ("uae", "dubai", "abu dhabi")):
        return "https://ae.indeed.com"
    return "https://www.indeed.com"


def _parse_indeed_html(html: str, base_domain: str, keywords: str, limit: int) -> list[JobItem]:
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
                snippet = BeautifulSoup(str(r.get("snippet", "")), "html.parser").get_text(" ", strip=True)
                salary = ""
                if isinstance(r.get("extractedSalary"), dict):
                    es = r["extractedSalary"]
                    if es.get("min") or es.get("max"):
                        salary = f"{es.get('min', '')}-{es.get('max', '')} {es.get('type', '')}".strip()
                jobs.append(
                    JobItem(
                        job_id=f"ind_{jk}",
                        portal="indeed",
                        title=str(r.get("title") or r.get("displayTitle") or "").strip(),
                        company=str(r.get("company") or "").strip(),
                        location=str(r.get("formattedLocation") or "").strip(),
                        posted_date=str(r.get("formattedRelativeTime") or "").strip(),
                        work_type="remote" if "remote" in str(r.get("formattedLocation", "")).lower() else "",
                        salary=salary,
                        contact_email=_extract_emails(snippet),
                        url=f"{base_domain}/viewjob?jk={jk}",
                        description=snippet,
                        search_query=keywords,
                    )
                )
                if len(jobs) >= limit:
                    return jobs
        except Exception:
            pass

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
        title = a.get_text(" ", strip=True)
        comp = card.select_one("span[data-testid='company-name'], span.companyName")
        loc = card.select_one("div[data-testid='text-location'], div.companyLocation")
        snip = card.select_one("div.job-snippet, ul")
        snip_text = snip.get_text(" ", strip=True) if snip else ""
        jobs.append(
            JobItem(
                job_id=f"ind_{jk}",
                portal="indeed",
                title=title,
                company=comp.get_text(strip=True) if comp else "",
                location=loc.get_text(strip=True) if loc else "",
                work_type="remote" if "remote" in (loc.get_text(strip=True).lower() if loc else "") else "",
                contact_email=_extract_emails(snip_text),
                url=f"{base_domain}/viewjob?jk={jk}",
                description=snip_text,
                search_query=keywords,
            )
        )
    return jobs


def scrape_indeed(
    keywords: str,
    location: str = "",
    limit: int = 20,
    date_posted: str = "week",
) -> tuple[list[JobItem], str]:
    """Scrape Indeed via curl_cffi L2, with stealth Patchright + real Chrome fallback if Cloudflare blocks."""
    base = _indeed_domain(location)
    params = [f"q={quote_plus(keywords)}"]
    if location:
        params.append(f"l={quote_plus(location)}")
    if date_posted in INDEED_DATE_MAP:
        params.append(f"fromage={INDEED_DATE_MAP[date_posted]}")
    url = f"{base}/jobs?" + "&".join(params)

    s = _session()
    try:
        resp = _get(s, url, extra_headers={"Referer": base + "/"})
        if resp and resp.status_code == 200 and "challenge-platform" not in resp.text:
            parsed = _parse_indeed_html(resp.text, base, keywords, limit)
            if parsed:
                return parsed, "ok"
    finally:
        s.close()

    headed = os.getenv("INDEED_HEADED_FALLBACK", "0").strip() == "1"
    if not headed:
        return [], "blocked_by_cloudflare (set INDEED_HEADED_FALLBACK=1 in .env to solve Turnstile)"

    try:
        try:
            from patchright.sync_api import sync_playwright
            engine = "patchright"
        except ImportError:
            from playwright.sync_api import sync_playwright
            engine = "playwright"

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=False, channel="chrome")
            except Exception:
                browser = p.chromium.launch(headless=False)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_selector("div.job_seen_beacon, td.resultContent", timeout=30000)
            except Exception:
                pass
            html = page.content()
            browser.close()
            parsed = _parse_indeed_html(html, base, keywords, limit)
            return parsed, (f"ok_{engine}" if parsed else f"cloudflare_not_passed ({engine})")
    except Exception as exc:
        return [], f"browser_fallback_error: {exc}"
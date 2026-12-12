"""Fast, resilient multi-portal scrapers: LinkedIn, Indeed, RemoteOK, Remotive, Himalayas, WWR, Greenhouse, Rozee.pk."""

from __future__ import annotations

import json
import os
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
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
GREENHOUSE_COMPANIES = ["stripe", "cloudflare", "gitlab", "vercel", "anthropic"]
WWR_FEEDS = [
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
]

STOP_WORDS = {"senior", "sr", "jr", "junior", "lead", "principal", "staff", "mid", "level", "intern", "associate", "i", "ii", "iii"}


def _short_query(keywords: str) -> str:
    """Simplify a long role title like 'Senior AI Tech Lead Engineer' -> 'AI Engineer' for strict APIs."""
    words = [w for w in re.findall(r"[a-zA-Z0-9+#.-]+", keywords) if w.lower() not in STOP_WORDS]
    return " ".join(words[:2]) if words else keywords.strip()


def _extract_emails(text: str) -> str:
    found = sorted(set(EMAIL_RE.findall(text or "")))
    clean = [
        e
        for e in found
        if not e.lower().startswith(("noreply", "no-reply", "donotreply", "example@"))
        and not e.lower().endswith((".png", ".jpg", ".jpeg", ".svg", ".webp"))
    ]
    return "; ".join(clean)


def _strip_html(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True) if html else ""


def _session():
    try:
        from curl_cffi import requests as curl_requests

        return curl_requests.Session(impersonate="chrome")
    except Exception:
        import requests

        s = requests.Session()
        s.headers.update(HEADERS)
        return s


def _get(session, url: str, extra_headers: dict | None = None, retries: int = 1, timeout: int = 9):
    proxy = os.getenv("HTTP_PROXY", "").strip()
    proxies = {"http": proxy, "https": proxy} if proxy else None
    headers = {**HEADERS, **(extra_headers or {})}
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, headers=headers, proxies=proxies, timeout=timeout)
            if resp.status_code == 200:
                return resp
            if resp.status_code in {429, 503, 999} and attempt < retries:
                time.sleep(1.2 * attempt)
                continue
            return resp
        except Exception:
            if attempt < retries:
                time.sleep(0.5)
    return None


def _fetch_linkedin_detail(jid: str) -> tuple[str, str, str]:
    s = _session()
    try:
        d_resp = _get(s, f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}", retries=1, timeout=7)
        if not d_resp or d_resp.status_code != 200:
            return jid, "", ""
        ds = BeautifulSoup(d_resp.text, "html.parser")
        d_el = ds.select_one("div.show-more-less-html__markup, div.description__text")
        desc = d_el.get_text(" ", strip=True) if d_el else ""
        seniority = ""
        for item in ds.select("li.description__job-criteria-item"):
            h, v = item.select_one("h3"), item.select_one("span")
            if h and v and "seniority" in h.get_text(strip=True).lower():
                seniority = v.get_text(strip=True)
        return jid, desc, seniority
    except Exception:
        return jid, "", ""
    finally:
        s.close()


def _scrape_linkedin_once(
    keywords: str,
    location: str,
    limit: int,
    date_posted: str,
    work_type: str,
    experience: str,
) -> list[tuple[str, JobItem]]:
    s = _session()
    raw_jobs: list[tuple[str, JobItem]] = []
    seen: set[str] = set()
    try:
        start = 0
        while len(raw_jobs) < limit and start < 50:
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
            resp = _get(s, url, extra_headers={"Referer": "https://www.linkedin.com/jobs/search"}, retries=2, timeout=9)
            if not resp or resp.status_code != 200 or not resp.text.strip():
                break

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select("li")
            if not cards:
                break

            added = 0
            for card in cards:
                if len(raw_jobs) >= limit:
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

                wt = work_type or (
                    "remote" if "remote" in f"{title} {loc}".lower()
                    else ("hybrid" if "hybrid" in f"{title} {loc}".lower() else "")
                )
                raw_jobs.append(
                    (
                        jid,
                        JobItem(
                            job_id=f"li_{jid}",
                            portal="linkedin",
                            title=title,
                            company=company,
                            location=loc,
                            posted_date=posted,
                            work_type=wt,
                            url=href or f"https://www.linkedin.com/jobs/view/{jid}/",
                            search_query=keywords,
                        ),
                    )
                )
                added += 1

            if added == 0:
                break
            start += 25
            time.sleep(0.3)
    finally:
        s.close()
    return raw_jobs


def scrape_linkedin(
    keywords: str,
    location: str = "",
    limit: int = 15,
    date_posted: str = "week",
    work_type: str = "",
    experience: str = "",
    include_details: bool = True,
) -> list[JobItem]:
    """Scrape LinkedIn with automatic broader fallback if strict filters return 0 jobs."""
    short_kw = _short_query(keywords)
    raw_jobs = _scrape_linkedin_once(short_kw, location, limit, date_posted, work_type, experience)

    # Fallback 1: drop experience filter and broaden location to country/worldwide
    if not raw_jobs and (experience or "," in location):
        broad_loc = location.split(",")[-1].strip() if "," in location else location
        raw_jobs = _scrape_linkedin_once(short_kw, broad_loc, limit, "month", work_type, "")

    # Fallback 2: global search with short keyword
    if not raw_jobs:
        raw_jobs = _scrape_linkedin_once(short_kw, "", limit, "month", "", "")

    if include_details and raw_jobs:
        detail_map: dict[str, tuple[str, str]] = {}
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = [ex.submit(_fetch_linkedin_detail, jid) for jid, _ in raw_jobs[:15]]
            try:
                for fut in as_completed(futs, timeout=14):
                    try:
                        jid, desc, sen = fut.result(timeout=1)
                        detail_map[jid] = (desc, sen)
                    except Exception:
                        pass
            except Exception:
                pass
        for jid, item in raw_jobs:
            desc, sen = detail_map.get(jid, ("", ""))
            item.description = desc
            item.seniority = sen
            item.contact_email = _extract_emails(desc)
            if not item.work_type and "remote" in desc[:250].lower():
                item.work_type = "remote"

    return [item for _, item in raw_jobs]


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
                snippet = _strip_html(str(r.get("snippet", "")))
                jobs.append(
                    JobItem(
                        job_id=f"ind_{jk}",
                        portal="indeed",
                        title=str(r.get("title") or r.get("displayTitle") or "").strip(),
                        company=str(r.get("company") or "").strip(),
                        location=str(r.get("formattedLocation") or "").strip(),
                        posted_date=str(r.get("formattedRelativeTime") or "").strip(),
                        work_type="remote" if "remote" in str(r.get("formattedLocation", "")).lower() else "",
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
        comp = card.select_one("span[data-testid='company-name'], span.companyName")
        loc = card.select_one("div[data-testid='text-location'], div.companyLocation")
        snip = card.select_one("div.job-snippet, ul")
        snip_text = snip.get_text(" ", strip=True) if snip else ""
        jobs.append(
            JobItem(
                job_id=f"ind_{jk}",
                portal="indeed",
                title=a.get_text(" ", strip=True),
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


def scrape_indeed(keywords: str, location: str = "", limit: int = 15, date_posted: str = "week") -> tuple[list[JobItem], str]:
    base = _indeed_domain(location)
    short_kw = _short_query(keywords)
    params = [f"q={quote_plus(short_kw)}"]
    if location:
        params.append(f"l={quote_plus(location)}")
    if date_posted in INDEED_DATE_MAP:
        params.append(f"fromage={INDEED_DATE_MAP[date_posted]}")
    url = f"{base}/jobs?" + "&".join(params)

    s = _session()
    try:
        resp = _get(s, url, extra_headers={"Referer": base + "/"}, retries=1, timeout=9)
        if resp and resp.status_code == 200 and "challenge-platform" not in resp.text:
            parsed = _parse_indeed_html(resp.text, base, short_kw, limit)
            if parsed:
                return parsed, "ok"
    finally:
        s.close()

    if os.getenv("INDEED_HEADED_FALLBACK", "0").strip() != "1":
        return [], "blocked_by_cloudflare"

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
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            try:
                page.wait_for_selector("div.job_seen_beacon, td.resultContent", timeout=15000)
            except Exception:
                pass
            html = page.content()
            browser.close()
            parsed = _parse_indeed_html(html, base, short_kw, limit)
            return parsed, (f"ok_{engine}" if parsed else f"cloudflare_not_passed ({engine})")
    except Exception as exc:
        return [], f"fallback_error: {exc}"


def scrape_remoteok(keywords: str, limit: int = 15) -> list[JobItem]:
    s = _session()
    try:
        resp = _get(s, "https://remoteok.com/api", retries=1, timeout=8)
        if not resp or resp.status_code != 200:
            return []
        tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9+#]+", _short_query(keywords)) if len(t) > 1]
        out: list[JobItem] = []
        for item in resp.json()[1:]:
            if not isinstance(item, dict) or not item.get("position"):
                continue
            blob = f"{item.get('position', '')} {' '.join(item.get('tags', []))} {item.get('description', '')}".lower()
            if tokens and not any(t in blob for t in tokens):
                continue
            desc = _strip_html(str(item.get("description", "")))
            out.append(
                JobItem(
                    job_id=f"rok_{item.get('id', len(out))}",
                    portal="remoteok",
                    title=str(item.get("position", "")).strip(),
                    company=str(item.get("company", "")).strip(),
                    location=str(item.get("location") or "Remote").strip(),
                    posted_date=str(item.get("date", ""))[:10],
                    work_type="remote",
                    contact_email=_extract_emails(desc),
                    url=str(item.get("url") or item.get("apply_url") or ""),
                    description=desc,
                    search_query=keywords,
                )
            )
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []
    finally:
        s.close()


def scrape_remotive(keywords: str, limit: int = 15) -> list[JobItem]:
    s = _session()
    try:
        short_kw = _short_query(keywords).split()[0] if _short_query(keywords) else keywords
        resp = _get(s, f"https://remotive.com/api/remote-jobs?search={quote_plus(short_kw)}&limit={limit}", retries=1, timeout=8)
        if not resp or resp.status_code != 200:
            return []
        out: list[JobItem] = []
        for item in resp.json().get("jobs", [])[:limit]:
            desc = _strip_html(str(item.get("description", "")))
            out.append(
                JobItem(
                    job_id=f"rem_{item.get('id', len(out))}",
                    portal="remotive",
                    title=str(item.get("title", "")).strip(),
                    company=str(item.get("company_name", "")).strip(),
                    location=str(item.get("candidate_required_location") or "Remote").strip(),
                    posted_date=str(item.get("publication_date", ""))[:10],
                    work_type="remote",
                    contact_email=_extract_emails(desc),
                    url=str(item.get("url", "")),
                    description=desc,
                    search_query=short_kw,
                )
            )
        return out
    except Exception:
        return []
    finally:
        s.close()


def scrape_himalayas(keywords: str, limit: int = 15) -> list[JobItem]:
    s = _session()
    try:
        short_kw = _short_query(keywords)
        resp = _get(s, f"https://himalayas.app/jobs/api/search?q={quote_plus(short_kw)}&sort=recent", retries=1, timeout=8)
        if not resp or resp.status_code != 200:
            return []
        out: list[JobItem] = []
        for item in resp.json().get("jobs", [])[:limit]:
            desc = _strip_html(str(item.get("description", "")))
            locs = item.get("locationRestrictions") or ["Worldwide"]
            sen = item.get("seniority") or []
            out.append(
                JobItem(
                    job_id=f"him_{item.get('guid', len(out))}",
                    portal="himalayas",
                    title=str(item.get("title", "")).strip(),
                    company=str(item.get("companyName", "")).strip(),
                    location=", ".join(locs[:3]) if isinstance(locs, list) else str(locs),
                    posted_date=str(item.get("pubDate", ""))[:10],
                    work_type="remote",
                    seniority=", ".join(sen) if isinstance(sen, list) else str(sen),
                    contact_email=_extract_emails(desc),
                    url=str(item.get("applicationLink") or item.get("guid") or ""),
                    description=desc,
                    search_query=short_kw,
                )
            )
        return out
    except Exception:
        return []
    finally:
        s.close()


def scrape_wwr(keywords: str, limit: int = 15) -> list[JobItem]:
    s = _session()
    out: list[JobItem] = []
    seen: set[str] = set()
    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9+#]+", _short_query(keywords)) if len(t) > 1]
    try:
        for feed_url in WWR_FEEDS:
            if len(out) >= limit:
                break
            resp = _get(s, feed_url, retries=1, timeout=8)
            if not resp or resp.status_code != 200:
                continue
            xml_root = ET.fromstring(resp.text)
            for item in xml_root.findall(".//item"):
                if len(out) >= limit:
                    break
                raw_title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not raw_title or link in seen:
                    continue
                seen.add(link)
                company, title = ([p.strip() for p in raw_title.split(":", 1)] if ":" in raw_title else ("", raw_title))
                desc = _strip_html(item.findtext("description") or "")
                if tokens and not any(t in f"{title} {desc[:500]}".lower() for t in tokens):
                    continue
                out.append(
                    JobItem(
                        job_id=f"wwr_{abs(hash(link)) % 10**9}",
                        portal="wwr",
                        title=title,
                        company=company,
                        location=(item.findtext("region") or "Remote").strip(),
                        posted_date=(item.findtext("pubDate") or "")[:16],
                        work_type="remote",
                        contact_email=_extract_emails(desc),
                        url=link,
                        description=desc,
                        search_query=keywords,
                    )
                )
    except Exception:
        pass
    finally:
        s.close()
    return out


def scrape_greenhouse(keywords: str, limit: int = 15) -> list[JobItem]:
    s = _session()
    out: list[JobItem] = []
    tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9+#]+", _short_query(keywords)) if len(t) > 1]
    try:
        for slug in GREENHOUSE_COMPANIES:
            if len(out) >= limit:
                break
            resp = _get(s, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", retries=1, timeout=6)
            if not resp or resp.status_code != 200:
                continue
            for item in resp.json().get("jobs", []):
                title = str(item.get("title", "")).strip()
                desc = _strip_html(str(item.get("content", "")))
                if tokens and not any(t in f"{title} {desc[:500]}".lower() for t in tokens):
                    continue
                loc = (item.get("location") or {}).get("name", "")
                out.append(
                    JobItem(
                        job_id=f"gh_{slug}_{item.get('id', len(out))}",
                        portal="greenhouse",
                        title=title,
                        company=slug.title(),
                        location=loc,
                        posted_date=str(item.get("updated_at", ""))[:10],
                        work_type="remote" if "remote" in loc.lower() else "",
                        contact_email=_extract_emails(desc),
                        url=str(item.get("absolute_url", "")),
                        description=desc,
                        search_query=keywords,
                    )
                )
                if len(out) >= limit:
                    break
    except Exception:
        pass
    finally:
        s.close()
    return out


def scrape_rozee(keywords: str, location: str = "", limit: int = 15) -> list[JobItem]:
    s = _session()
    out: list[JobItem] = []
    try:
        short_kw = _short_query(keywords)
        resp = _get(s, f"https://www.rozee.pk/job/jsearch/q/{quote_plus(short_kw)}", retries=1, timeout=8)
        if not resp or resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "html.parser")
        seen: set[str] = set()
        for a in soup.select("a[href*='-jobs-']"):
            href = a.get("href", "")
            if not href or href in seen:
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 4:
                continue
            seen.add(href)
            full_url = href if href.startswith("http") else f"https://www.rozee.pk{href}"
            m = re.search(r"-(\d+)(?:\.html)?$", full_url)
            jid = m.group(1) if m else str(len(out))
            card = a.find_parent(["div", "article", "li"])
            card_text = card.get_text(" | ", strip=True) if card else ""
            out.append(
                JobItem(
                    job_id=f"roz_{jid}",
                    portal="rozee",
                    title=title,
                    company="",
                    location=location or "Pakistan",
                    work_type="remote" if "remote" in card_text.lower() else "",
                    contact_email=_extract_emails(card_text),
                    url=full_url,
                    description=card_text[:500],
                    search_query=short_kw,
                )
            )
            if len(out) >= limit:
                break
    except Exception:
        pass
    finally:
        s.close()
    return out

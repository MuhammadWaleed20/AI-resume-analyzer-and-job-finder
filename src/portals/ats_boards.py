"""Direct company ATS boards (Greenhouse, Lever, Ashby) — zero CAPTCHAs, keyless JSON."""

from __future__ import annotations

from typing import Callable

from src.models import JobListing, ResumeProfile
from src.portals.base import BasePortal, create_session, get_with_retry, strip_html

DEFAULT_GREENHOUSE_SLUGS = ["stripe", "airbnb", "cloudflare", "gitlab", "vercel", "anthropic"]
DEFAULT_LEVER_SLUGS = ["netflix", "palantir", "figma", "plaid"]
DEFAULT_ASHBY_SLUGS = ["openai", "notion", "linear", "ramp", "perplexity"]


def _matches_profile(blob: str, profile: ResumeProfile) -> bool:
    low = blob.lower()
    tokens = {s.lower() for s in profile.skills[:8]} | {w.lower() for r in profile.target_roles for w in r.split() if len(w) > 2}
    return not tokens or any(t in low for t in tokens)


class GreenhousePortal(BasePortal):
    name = "greenhouse"
    label = "Greenhouse ATS"
    category = "Direct Company ATS"

    def __init__(self, companies: list[str] | None = None):
        self.companies = companies or DEFAULT_GREENHOUSE_SLUGS

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        out: list[JobListing] = []
        try:
            for slug in self.companies:
                if len(out) >= limit:
                    break
                if progress_cb:
                    progress_cb(f"[Greenhouse] Checking {slug}...")
                resp = get_with_retry(session, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
                if not resp or resp.status_code != 200:
                    continue
                for item in resp.json().get("jobs", []):
                    title = str(item.get("title", "")).strip()
                    desc = strip_html(str(item.get("content", "")))
                    if not _matches_profile(f"{title} {desc[:600]}", profile):
                        continue
                    loc = (item.get("location") or {}).get("name", "")
                    out.append(
                        JobListing(
                            job_id=f"gh_{slug}_{item.get('id', len(out))}",
                            source=f"greenhouse:{slug}",
                            title=title,
                            company=slug.title(),
                            location=loc,
                            posted_date=str(item.get("updated_at", ""))[:10],
                            work_type="remote" if "remote" in loc.lower() else "",
                            url=str(item.get("absolute_url", "")),
                            description=desc,
                            search_query=slug,
                        )
                    )
                    if len(out) >= limit:
                        break
        except Exception:
            pass
        finally:
            session.close()
        return out


class LeverPortal(BasePortal):
    name = "lever"
    label = "Lever ATS"
    category = "Direct Company ATS"

    def __init__(self, companies: list[str] | None = None):
        self.companies = companies or DEFAULT_LEVER_SLUGS

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        out: list[JobListing] = []
        try:
            for slug in self.companies:
                if len(out) >= limit:
                    break
                if progress_cb:
                    progress_cb(f"[Lever] Checking {slug}...")
                resp = get_with_retry(session, f"https://api.lever.co/v0/postings/{slug}?mode=json")
                if not resp or resp.status_code != 200:
                    continue
                data = resp.json()
                if not isinstance(data, list):
                    continue
                for item in data:
                    title = str(item.get("text", "")).strip()
                    desc = strip_html(str(item.get("descriptionPlain") or item.get("description") or ""))
                    if not _matches_profile(f"{title} {desc[:600]}", profile):
                        continue
                    cats = item.get("categories") or {}
                    loc = str(cats.get("location", ""))
                    out.append(
                        JobListing(
                            job_id=f"lev_{slug}_{item.get('id', len(out))}",
                            source=f"lever:{slug}",
                            title=title,
                            company=slug.title(),
                            location=loc,
                            work_type="remote" if "remote" in loc.lower() else "",
                            employment_type=str(cats.get("commitment", "")),
                            url=str(item.get("hostedUrl") or item.get("applyUrl") or ""),
                            description=desc,
                            search_query=slug,
                        )
                    )
                    if len(out) >= limit:
                        break
        except Exception:
            pass
        finally:
            session.close()
        return out


class AshbyPortal(BasePortal):
    name = "ashby"
    label = "Ashby ATS"
    category = "Direct Company ATS"

    def __init__(self, companies: list[str] | None = None):
        self.companies = companies or DEFAULT_ASHBY_SLUGS

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        out: list[JobListing] = []
        try:
            for slug in self.companies:
                if len(out) >= limit:
                    break
                if progress_cb:
                    progress_cb(f"[Ashby] Checking {slug}...")
                resp = get_with_retry(
                    session,
                    f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
                )
                if not resp or resp.status_code != 200:
                    continue
                for item in resp.json().get("jobs", []):
                    if item.get("isListed") is False:
                        continue
                    title = str(item.get("title", "")).strip()
                    desc = str(item.get("descriptionPlain") or strip_html(str(item.get("descriptionHtml", ""))))
                    if not _matches_profile(f"{title} {desc[:600]}", profile):
                        continue
                    loc = str(item.get("location") or "")
                    wtype = str(item.get("workplaceType") or "").lower()
                    if not wtype and item.get("isRemote"):
                        wtype = "remote"
                    out.append(
                        JobListing(
                            job_id=f"ash_{slug}_{item.get('id', len(out))}",
                            source=f"ashby:{slug}",
                            title=title,
                            company=slug.title(),
                            location=loc,
                            posted_date=str(item.get("publishedAt", ""))[:10],
                            work_type=wtype,
                            employment_type=str(item.get("employmentType", "")),
                            url=str(item.get("jobUrl") or item.get("applyUrl") or ""),
                            description=desc,
                            search_query=slug,
                        )
                    )
                    if len(out) >= limit:
                        break
        except Exception:
            pass
        finally:
            session.close()
        return out

"""Keyless public JSON job board APIs: RemoteOK, Remotive, Himalayas, Jobicy, Arbeitnow."""

from __future__ import annotations

from typing import Callable
from urllib.parse import quote_plus

from src.models import JobListing, ResumeProfile
from src.portals.base import BasePortal, create_session, get_with_retry, strip_html


def _matches_skills(blob: str, skills: list[str], roles: list[str]) -> bool:
    low = blob.lower()
    tokens = {s.lower() for s in skills[:10]} | {w.lower() for r in roles for w in r.split() if len(w) > 2}
    return not tokens or any(tok in low for tok in tokens)


class RemoteOKPortal(BasePortal):
    name = "remoteok"
    label = "RemoteOK"
    category = "Remote API"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        try:
            if progress_cb:
                progress_cb("[RemoteOK] Fetching live remote jobs...")
            resp = get_with_retry(session, "https://remoteok.com/api")
            if not resp or resp.status_code != 200:
                return []
            out: list[JobListing] = []
            for item in resp.json()[1:]:
                if not isinstance(item, dict) or not item.get("position"):
                    continue
                blob = f"{item.get('position', '')} {' '.join(item.get('tags', []))} {item.get('description', '')}"
                if not _matches_skills(blob, profile.skills, profile.target_roles):
                    continue
                out.append(
                    JobListing(
                        job_id=f"rok_{item.get('id', len(out))}",
                        source="remoteok",
                        title=str(item.get("position", "")).strip(),
                        company=str(item.get("company", "")).strip(),
                        location=str(item.get("location") or "Remote").strip(),
                        posted_date=str(item.get("date", ""))[:10],
                        work_type="remote",
                        employment_type="Full-time",
                        url=str(item.get("url") or item.get("apply_url") or ""),
                        description=strip_html(str(item.get("description", ""))),
                        search_query="remoteok",
                    )
                )
                if len(out) >= limit:
                    break
            return out
        except Exception:
            return []
        finally:
            session.close()


class RemotivePortal(BasePortal):
    name = "remotive"
    label = "Remotive"
    category = "Remote API"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        try:
            kw = (profile.target_roles[0] if profile.target_roles else (profile.skills[0] if profile.skills else "developer"))
            if progress_cb:
                progress_cb(f"[Remotive] Searching '{kw}'...")
            url = f"https://remotive.com/api/remote-jobs?search={quote_plus(kw)}&limit={limit}"
            resp = get_with_retry(session, url)
            if not resp or resp.status_code != 200:
                return []
            out: list[JobListing] = []
            for item in resp.json().get("jobs", [])[:limit]:
                out.append(
                    JobListing(
                        job_id=f"rem_{item.get('id', len(out))}",
                        source="remotive",
                        title=str(item.get("title", "")).strip(),
                        company=str(item.get("company_name", "")).strip(),
                        location=str(item.get("candidate_required_location") or "Remote").strip(),
                        posted_date=str(item.get("publication_date", ""))[:10],
                        work_type="remote",
                        employment_type=str(item.get("job_type", "")),
                        url=str(item.get("url", "")),
                        description=strip_html(str(item.get("description", ""))),
                        search_query=kw,
                    )
                )
            return out
        except Exception:
            return []
        finally:
            session.close()


class HimalayasPortal(BasePortal):
    name = "himalayas"
    label = "Himalayas"
    category = "Remote API"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        try:
            kw = profile.target_roles[0] if profile.target_roles else "software engineer"
            if progress_cb:
                progress_cb(f"[Himalayas] Searching '{kw}'...")
            url = f"https://himalayas.app/jobs/api/search?q={quote_plus(kw)}&sort=recent"
            resp = get_with_retry(session, url)
            if not resp or resp.status_code != 200:
                return []
            out: list[JobListing] = []
            for item in resp.json().get("jobs", [])[:limit]:
                locs = item.get("locationRestrictions") or ["Worldwide"]
                sen = item.get("seniority") or []
                out.append(
                    JobListing(
                        job_id=f"him_{item.get('guid', len(out))}",
                        source="himalayas",
                        title=str(item.get("title", "")).strip(),
                        company=str(item.get("companyName", "")).strip(),
                        location=", ".join(locs[:3]) if isinstance(locs, list) else str(locs),
                        posted_date=str(item.get("pubDate", ""))[:10],
                        work_type="remote",
                        seniority=", ".join(sen) if isinstance(sen, list) else str(sen),
                        employment_type=str(item.get("employmentType", "")),
                        url=str(item.get("applicationLink") or item.get("guid") or ""),
                        description=strip_html(str(item.get("description", ""))),
                        search_query=kw,
                    )
                )
            return out
        except Exception:
            return []
        finally:
            session.close()


class JobicyPortal(BasePortal):
    name = "jobicy"
    label = "Jobicy"
    category = "Remote API"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        try:
            tag = (profile.skills[0].lower() if profile.skills else "python")
            if progress_cb:
                progress_cb(f"[Jobicy] Fetching remote jobs for '{tag}'...")
            url = f"https://jobicy.com/api/v2/remote-jobs?count={min(limit, 50)}&tag={quote_plus(tag)}"
            resp = get_with_retry(session, url)
            if not resp or resp.status_code != 200:
                return []
            out: list[JobListing] = []
            for item in resp.json().get("jobs", [])[:limit]:
                out.append(
                    JobListing(
                        job_id=f"jcy_{item.get('id', len(out))}",
                        source="jobicy",
                        title=str(item.get("jobTitle", "")).strip(),
                        company=str(item.get("companyName", "")).strip(),
                        location=str(item.get("jobGeo") or "Remote").strip(),
                        posted_date=str(item.get("pubDate", ""))[:10],
                        work_type="remote",
                        seniority=str(item.get("jobLevel", "")),
                        employment_type=", ".join(item.get("jobType", [])) if isinstance(item.get("jobType"), list) else str(item.get("jobType", "")),
                        url=str(item.get("url", "")),
                        description=strip_html(str(item.get("jobDescription") or item.get("jobExcerpt") or "")),
                        search_query=tag,
                    )
                )
            return out
        except Exception:
            return []
        finally:
            session.close()


class ArbeitnowPortal(BasePortal):
    name = "arbeitnow"
    label = "Arbeitnow (EU/UK)"
    category = "Europe & Remote"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        try:
            if progress_cb:
                progress_cb("[Arbeitnow] Fetching EU/Remote tech jobs...")
            resp = get_with_retry(session, "https://www.arbeitnow.com/api/job-board-api")
            if not resp or resp.status_code != 200:
                return []
            out: list[JobListing] = []
            for item in resp.json().get("data", []):
                blob = f"{item.get('title', '')} {' '.join(item.get('tags', []))} {item.get('description', '')}"
                if not _matches_skills(blob, profile.skills, profile.target_roles):
                    continue
                out.append(
                    JobListing(
                        job_id=f"arb_{item.get('slug', len(out))}",
                        source="arbeitnow",
                        title=str(item.get("title", "")).strip(),
                        company=str(item.get("company_name", "")).strip(),
                        location=str(item.get("location") or "Europe").strip(),
                        posted_date=str(item.get("created_at", ""))[:10],
                        work_type="remote" if item.get("remote") else "onsite",
                        employment_type=", ".join(item.get("job_types", [])) if isinstance(item.get("job_types"), list) else "",
                        url=str(item.get("url", "")),
                        description=strip_html(str(item.get("description", ""))),
                        search_query="arbeitnow",
                    )
                )
                if len(out) >= limit:
                    break
            return out
        except Exception:
            return []
        finally:
            session.close()

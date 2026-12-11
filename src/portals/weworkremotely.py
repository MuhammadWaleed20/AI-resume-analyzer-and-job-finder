"""We Work Remotely (WWR) adapter using official public RSS feeds."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Callable

from src.models import JobListing, ResumeProfile
from src.portals.base import BasePortal, create_session, get_with_retry, strip_html

WWR_FEEDS = [
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
]


def _matches_profile(blob: str, profile: ResumeProfile) -> bool:
    low = blob.lower()
    tokens = {s.lower() for s in profile.skills[:10]} | {w.lower() for r in profile.target_roles for w in r.split() if len(w) > 2}
    return not tokens or any(t in low for t in tokens)


class WeWorkRemotelyPortal(BasePortal):
    name = "wwr"
    label = "We Work Remotely"
    category = "Remote Board"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        out: list[JobListing] = []
        seen: set[str] = set()
        try:
            for feed_url in WWR_FEEDS:
                if len(out) >= limit:
                    break
                if progress_cb:
                    progress_cb("[We Work Remotely] Fetching official RSS feed...")
                resp = get_with_retry(session, feed_url)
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

                    # WWR titles are formatted as "Company: Job Title"
                    if ":" in raw_title:
                        company, title = [p.strip() for p in raw_title.split(":", 1)]
                    else:
                        company, title = "", raw_title

                    desc = strip_html(item.findtext("description") or "")
                    if not _matches_profile(f"{title} {desc[:600]}", profile):
                        continue

                    region = (item.findtext("region") or "Remote").strip()
                    pub = (item.findtext("pubDate") or "")[:16]
                    out.append(
                        JobListing(
                            job_id=f"wwr_{abs(hash(link)) % 10**9}",
                            source="weworkremotely",
                            title=title,
                            company=company,
                            location=region,
                            posted_date=pub,
                            work_type="remote",
                            url=link,
                            description=desc,
                            search_query="wwr",
                        )
                    )
        except Exception:
            pass
        finally:
            session.close()
        return out

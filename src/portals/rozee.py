"""Rozee.pk public job search scraper for Pakistan local & hybrid tech roles."""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from src.models import JobListing, ResumeProfile
from src.portals.base import BasePortal, create_session, get_with_retry


class RozeePortal(BasePortal):
    name = "rozee"
    label = "Rozee.pk (Pakistan)"
    category = "Pakistan Local"

    def fetch(self, profile: ResumeProfile, limit: int = 10, date_posted: str = "week", work_type: str = "", include_details: bool = True, progress_cb: Callable[[str], None] | None = None) -> list[JobListing]:
        session = create_session()
        out: list[JobListing] = []
        kw = profile.target_roles[0] if profile.target_roles else "python developer"
        try:
            if progress_cb:
                progress_cb(f"[Rozee.pk] Searching '{kw}'...")
            url = f"https://www.rozee.pk/job/jsearch/q/{quote_plus(kw)}"
            resp = get_with_retry(session, url)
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
                    JobListing(
                        job_id=f"roz_{jid}",
                        source="rozee.pk",
                        title=title,
                        company="",
                        location=profile.location or "Pakistan",
                        work_type="remote" if "remote" in card_text.lower() else "",
                        url=full_url,
                        description=card_text[:500],
                        search_query=kw,
                    )
                )
                if len(out) >= limit:
                    break
        except Exception:
            pass
        finally:
            session.close()
        return out

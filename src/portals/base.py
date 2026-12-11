"""Shared HTTP session, pacing, retry helper, and BasePortal interface."""

from __future__ import annotations

import os
import random
import time
from abc import ABC, abstractmethod
from typing import Callable

from bs4 import BeautifulSoup

from src.models import JobListing, ResumeProfile

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def create_session():
    """Prefer curl_cffi Chrome TLS impersonation; fall back to requests."""
    try:
        from curl_cffi import requests as curl_requests

        return curl_requests.Session(impersonate="chrome124")
    except Exception:
        import requests

        s = requests.Session()
        s.headers.update(HEADERS)
        return s


def pace(min_s: float = 0.6, max_s: float = 1.5) -> None:
    delay = max(min_s, min(max_s, random.gauss((min_s + max_s) / 2, 0.25)))
    time.sleep(delay)


def get_with_retry(session, url: str, timeout: int = 20, max_attempts: int = 3, extra_headers: dict | None = None):
    proxy = os.getenv("HTTP_PROXY", "").strip()
    proxies = {"http": proxy, "https": proxy} if proxy else None
    headers = {**HEADERS, **(extra_headers or {})}

    for attempt in range(1, max_attempts + 1):
        try:
            resp = session.get(url, headers=headers, proxies=proxies, timeout=timeout)
            if resp.status_code == 200:
                return resp
            if resp.status_code in {429, 503, 999}:
                time.sleep(attempt * 2.0 + random.uniform(0.3, 1.0))
                continue
            return resp
        except Exception:
            time.sleep(attempt * 1.2)
    return None


def strip_html(html: str) -> str:
    if not html:
        return ""
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)


class BasePortal(ABC):
    """Base interface implemented by every job portal adapter."""

    name: str = "base"
    label: str = "Base Portal"
    category: str = "Global"

    @abstractmethod
    def fetch(
        self,
        profile: ResumeProfile,
        limit: int = 10,
        date_posted: str = "week",
        work_type: str = "",
        include_details: bool = True,
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[JobListing]:
        ...

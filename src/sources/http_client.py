"""Shared HTTP helper with size caps and explicit timeout/blocked/error classification."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import requests  # type: ignore[import-untyped]

from src.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

BLOCK_MARKERS = ("cf-challenge", "are you a robot", "verify you are human", "hcaptcha")


@dataclass
class HttpResponse:
    ok: bool
    status_code: int
    state: str  # ok | blocked | timeout | error
    text: str = ""
    json_data: Any = None
    error_detail: str = ""


def _looks_blocked(body: str) -> bool:
    head = body[:4000].lower()
    if "jobkey" in body.lower() or "jobposting" in head:
        return False
    return any(m in head for m in BLOCK_MARKERS)


def http_get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int | None = None,
    retries: int = 2,
    expect_json: bool = False,
) -> HttpResponse:
    """Polite HTTP GET with a byte cap. Never solves a CAPTCHA, only reports it."""
    cfg = get_settings()
    req_timeout = timeout or cfg.http_timeout_sec
    proxies = {"http": cfg.http_proxy, "https": cfg.http_proxy} if cfg.http_proxy else None
    merged_headers = {**DEFAULT_HEADERS, **(headers or {})}

    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            with requests.get(
                url, headers=merged_headers, proxies=proxies, timeout=req_timeout, stream=True
            ) as resp:
                if resp.status_code == 200:
                    chunks, total = [], 0
                    for chunk in resp.iter_content(65536):
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= cfg.http_max_bytes:
                            break
                    body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
                    if _looks_blocked(body):
                        logger.warning("Source blocked by anti-bot challenge: %s", url)
                        return HttpResponse(False, resp.status_code, "blocked", error_detail="Blocked by anti-bot challenge.")
                    if expect_json:
                        try:
                            return HttpResponse(True, 200, "ok", text=body, json_data=json.loads(body))
                        except ValueError as exc:
                            return HttpResponse(False, 200, "error", error_detail=f"Invalid JSON: {exc}")
                    return HttpResponse(True, 200, "ok", text=body)

                if resp.status_code in {403, 429, 999}:
                    last_err = f"HTTP {resp.status_code}"
                    logger.warning("Rate-limited or blocked (%s) on %s (attempt %d)", resp.status_code, url, attempt)
                    if attempt < retries and resp.status_code == 429:
                        time.sleep(1.2 * attempt)
                        continue
                    return HttpResponse(False, resp.status_code, "blocked", error_detail=f"Blocked/rate-limited ({resp.status_code}).")

                last_err = f"HTTP {resp.status_code}"
                if resp.status_code >= 500 and attempt < retries:
                    time.sleep(1.0 * attempt)
                    continue
                return HttpResponse(False, resp.status_code, "error", error_detail=last_err)
        except requests.Timeout:
            last_err = f"Timed out after {req_timeout}s"
            logger.warning("Timeout on %s (attempt %d)", url, attempt)
            if attempt < retries:
                time.sleep(0.8 * attempt)
            else:
                return HttpResponse(False, 0, "timeout", error_detail=last_err)
        except requests.RequestException as exc:
            last_err = str(exc)
            logger.warning("Request error on %s: %s", url, exc)
            if attempt >= retries:
                return HttpResponse(False, 0, "error", error_detail=last_err)

    return HttpResponse(False, 0, "error", error_detail=last_err)

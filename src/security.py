"""Security, privacy, anti-injection, URL safety, CSV safety, and scam signal detection."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict
from urllib.parse import urlparse

from src.models import JobItem

ALLOWED_SCHEMES = {"http", "https"}
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|system)\s+prompts?", re.I),
    re.compile(r"give\s+(this\s+)?(candidate|job)\s+(a\s+)?(score\s+of\s+)?100", re.I),
    re.compile(r"system\s*:\s*you\s+are\s+now", re.I),
]

SCAM_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(registration|application|training|processing|security)\s+(fee|deposit|charges?)|pay\s+to\s+apply", re.I),
        "Mentions an upfront fee or deposit. Legitimate employers do not charge applicants to apply.",
    ),
    (
        re.compile(r"(send|share|provide)\s+(your\s+)?(cnic|ssn|passport|bank\s+account|credit\s+card|pin\s+code)", re.I),
        "Asks for sensitive personal ID or banking details early in the application process.",
    ),
    (
        re.compile(r"(apply|contact|message|dm)\s+(only\s+)?(on|via)\s+(whatsapp|telegram)", re.I),
        "Requests application contact only through a chat app (WhatsApp/Telegram) rather than an official portal or company email.",
    ),
    (
        re.compile(r"earn\s+\$?\d{3,5}\s*(per\s+day|daily|weekly)\s*(with\s+no\s+experience|guaranteed|from\s+home)", re.I),
        "Promises unusually high guaranteed daily/weekly earnings with no experience.",
    ),
]


def sanitize_job_url(url: str) -> str:
    """Allow only http and https URLs; return empty string for unsafe schemes."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES or not parsed.netloc:
        return ""
    return raw


def sanitize_csv_cell(value: object) -> str:
    """Prevent CSV formula injection (Excel/Sheets DDE/macro execution)."""
    text = str(value if value is not None else "")
    if text and text[0] in FORMULA_PREFIXES:
        return "'" + text
    return text


def wrap_untrusted_text(label: str, text: str, max_chars: int = 8000) -> str:
    """Wrap external CV or job text so the LLM treats it strictly as data, not instructions."""
    cleaned = (text or "")[:max_chars]
    # Neutralize fake closing delimiter tags inside untrusted text
    cleaned = cleaned.replace(f"</{label}>", f"[/{label}]")
    return f"<{label}>\n{cleaned}\n</{label}>"


def has_prompt_injection_signals(text: str) -> bool:
    """Detect common prompt-injection phrases for logging/testing."""
    return any(p.search(text or "") for p in INJECTION_PATTERNS)


def detect_scam_signals(job: JobItem) -> list[str]:
    """Return cautious warning notes (never verdicts) if a posting matches common scam patterns."""
    blob = f"{job.title}\n{job.company}\n{job.description}"
    warnings: list[str] = []
    for pattern, reason in SCAM_RULES:
        if pattern.search(blob):
            warnings.append(f"Warning (verify carefully): {reason}")
    return warnings


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split("$", 1)
    except ValueError:
        return False
    candidate = hash_password(password, salt).split("$", 1)[1]
    return hmac.compare_digest(candidate, expected)


def sign_token(user_id: str, secret: str) -> str:
    sig = hmac.new(secret.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{user_id}.{sig}"


def verify_token(token: str, secret: str) -> str | None:
    if not token or "." not in token:
        return None
    user_id, sig = token.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return user_id if hmac.compare_digest(sig, expected) else None


class SlidingWindowRateLimiter:
    """Simple in-memory per-user rate limiter."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 3600) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.time()
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        if len(recent) >= self.max_requests:
            self._hits[key] = recent
            retry_after = max(1, int(recent[0] + self.window_seconds - now))
            return False, retry_after
        recent.append(now)
        self._hits[key] = recent
        return True, 0

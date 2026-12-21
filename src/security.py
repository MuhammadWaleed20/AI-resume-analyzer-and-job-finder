"""Security, privacy, SSRF defense, anti-injection, URL safety, CSV safety, and scam signal detection."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
import time
from collections import defaultdict
from urllib.parse import urlparse

from src.models import JobItem

ALLOWED_SCHEMES = {"http", "https"}
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

PBKDF2_ITERATIONS = 600_000
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 14

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|system)\s+prompts?", re.I),
    re.compile(r"give\s+(this\s+)?(candidate|job)\s+(a\s+)?(score\s+of\s+)?100", re.I),
    re.compile(r"system\s*:\s*you\s+are\s+now", re.I),
]

SCAM_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"(registration|application|training|processing|security)\s+(fee|deposit|charges?)|pay\s+to\s+apply",
            re.I,
        ),
        "Mentions an upfront fee or deposit. Legitimate employers do not charge applicants to apply.",
    ),
    (
        re.compile(
            r"(send|share|provide)\s+(your\s+)?(cnic|ssn|passport|bank\s+account|credit\s+card|pin\s+code)",
            re.I,
        ),
        "Asks for sensitive personal ID or banking details early in the application process.",
    ),
    (
        re.compile(r"(apply|contact|message|dm)\s+(only\s+)?(on|via)\s+(whatsapp|telegram)", re.I),
        "Requests application contact only through a chat app (WhatsApp/Telegram) rather than an official portal or company email.",
    ),
    (
        re.compile(
            r"earn\s+\$?\d{3,5}\s*(per\s+day|daily|weekly)\s*(with\s+no\s+experience|guaranteed|from\s+home)",
            re.I,
        ),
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


def is_safe_external_url(url: str, resolve_dns: bool = False) -> bool:
    """SSRF guard: reject non-HTTP(S), localhost, and private/loopback/link-local IP ranges."""
    clean = sanitize_job_url(url)
    if not clean:
        return False
    parsed = urlparse(clean)
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "0.0.0.0"} or host.endswith(".local") or host.endswith(".internal"):
        return False

    def _is_blocked_ip(ip_str: str) -> bool:
        try:
            ip = ipaddress.ip_address(ip_str)
            return (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            )
        except ValueError:
            return False

    try:
        ipaddress.ip_address(host)
        return not _is_blocked_ip(host)
    except ValueError:
        pass

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                addr = str(info[4][0])
                if _is_blocked_ip(addr):
                    return False
        except OSError:
            return False
    return True


def sanitize_csv_cell(value: object) -> str:
    """Prevent CSV formula injection (Excel/Sheets DDE/macro execution)."""
    text = str(value if value is not None else "")
    if text and text[0] in FORMULA_PREFIXES:
        return "'" + text
    return text


def wrap_untrusted_text(label: str, text: str, max_chars: int = 8000) -> str:
    """Wrap external CV or job text so the LLM treats it strictly as data, not instructions."""
    cleaned = (text or "")[:max_chars]
    cleaned = re.sub(rf"</\s*{re.escape(label)}\s*>", f"[/{label}]", cleaned, flags=re.I)
    cleaned = re.sub(rf"<\s*{re.escape(label)}\s*>", f"[{label}]", cleaned, flags=re.I)
    return f"<{label}>\n{cleaned}\n</{label}>"


def has_prompt_injection_signals(text: str) -> bool:
    return any(p.search(text or "") for p in INJECTION_PATTERNS)


def detect_scam_signals(job: JobItem) -> list[str]:
    blob = f"{job.title}\n{job.company}\n{job.description}"
    warnings: list[str] = []
    for pattern, reason in SCAM_RULES:
        if pattern.search(blob):
            warnings.append(f"Warning (verify carefully): {reason}")
    return warnings


# ── Passwords ──
def hash_password(password: str, salt: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def _parse_hash(stored: str) -> tuple[str, str, int]:
    if stored.startswith("pbkdf2_sha256$"):
        _, iterations, salt, digest = stored.split("$", 3)
        return salt, digest, int(iterations)
    salt, digest = stored.split("$", 1)
    return salt, digest, 120_000


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, expected, iterations = _parse_hash(stored)
    except (ValueError, IndexError):
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()
    return hmac.compare_digest(candidate, expected)


def needs_rehash(stored: str) -> bool:
    try:
        return _parse_hash(stored)[2] < PBKDF2_ITERATIONS
    except (ValueError, IndexError):
        return True


# ── Session tokens (signed, expiring) ──
def sign_token(user_id: str, secret: str, ttl: int = TOKEN_TTL_SECONDS) -> str:
    expires = int(time.time()) + ttl
    payload = f"{user_id}.{expires}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_token(token: str, secret: str) -> str | None:
    if not token or "." not in token:
        return None
    parts = token.rsplit(".", 2)
    if len(parts) != 3:
        return None
    user_id, expires, sig = parts
    try:
        if int(expires) < time.time():
            return None
    except ValueError:
        return None
    expected = hmac.new(secret.encode("utf-8"), f"{user_id}.{expires}".encode("utf-8"), hashlib.sha256).hexdigest()
    return user_id if hmac.compare_digest(sig, expected) else None


class SlidingWindowRateLimiter:
    """In-memory per-key rate limiter with periodic stale-key eviction."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 3600) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = defaultdict(list)

    def _sweep(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for key in [k for k, v in self._hits.items() if not v or v[-1] < cutoff]:
            self._hits.pop(key, None)

    def allow(self, key: str) -> tuple[bool, int]:
        now = time.time()
        if len(self._hits) > 2000:
            self._sweep(now)
        cutoff = now - self.window_seconds
        recent = [t for t in self._hits[key] if t > cutoff]
        if len(recent) >= self.max_requests:
            self._hits[key] = recent
            retry_after = max(1, int(recent[0] + self.window_seconds - now))
            return False, retry_after
        recent.append(now)
        self._hits[key] = recent
        return True, 0

    def allow_all(self, keys: list[str]) -> tuple[bool, int]:
        """Check and consume against ALL keys (e.g. both user session and client IP)."""
        now = time.time()
        if len(self._hits) > 2000:
            self._sweep(now)
        cutoff = now - self.window_seconds
        for key in keys:
            recent = [t for t in self._hits[key] if t > cutoff]
            self._hits[key] = recent
            if len(recent) >= self.max_requests:
                retry_after = max(1, int(recent[0] + self.window_seconds - now))
                return False, retry_after
        for key in keys:
            self._hits[key].append(now)
        return True, 0

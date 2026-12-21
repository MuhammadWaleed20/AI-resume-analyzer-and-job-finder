"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv as _dotenv_load
except ImportError:
    _dotenv_load = None  # type: ignore[assignment]

DEFAULT_SECRET = "dev-local-secret-change-in-prod"


def _load_env_file() -> None:
    if _dotenv_load is not None:
        _dotenv_load()


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    gemini_api_key: str
    gemini_model: str
    gemini_embed_model: str
    ollama_base_url: str
    ollama_model: str
    public_mode: bool
    app_secret: str
    max_upload_mb: int
    max_pdf_pages: int
    max_docx_unzipped_mb: int
    cv_retention_hours: int
    rate_limit_per_hour: int
    db_path: str
    http_proxy: str
    http_timeout_sec: int
    http_max_bytes: int
    indeed_proxy: str
    indeed_domain: str
    cookie_secure: bool
    app_secret_is_default: bool


class ConfigurationError(RuntimeError):
    """Raised when required production configuration is missing or insecure."""


def validate_settings(cfg: Settings) -> None:
    """Fail fast in PUBLIC_MODE if APP_SECRET is missing, default, or too short."""
    if cfg.public_mode:
        if cfg.app_secret_is_default or not cfg.app_secret or len(cfg.app_secret) < 16:
            raise ConfigurationError(
                "PUBLIC_MODE=true requires a strong non-default APP_SECRET (at least 16 characters). "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_env_file()
    raw_secret = os.getenv("APP_SECRET", "").strip()
    secret = raw_secret or DEFAULT_SECRET
    public_mode = _env_bool("PUBLIC_MODE", False)
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip() or "gemini-2.5-flash-lite",
        gemini_embed_model=os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001").strip(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
        public_mode=public_mode,
        app_secret=secret,
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "5") or "5"),
        max_pdf_pages=int(os.getenv("MAX_PDF_PAGES", "15") or "15"),
        max_docx_unzipped_mb=int(os.getenv("MAX_DOCX_UNZIPPED_MB", "40") or "40"),
        cv_retention_hours=int(os.getenv("CV_RETENTION_HOURS", "24") or "24"),
        rate_limit_per_hour=int(os.getenv("RATE_LIMIT_PER_HOUR", "20") or "20"),
        db_path=os.getenv("DB_PATH", "data/jobhunt.db").strip(),
        http_proxy=os.getenv("HTTP_PROXY", "").strip(),
        http_timeout_sec=int(os.getenv("HTTP_TIMEOUT_SEC", "10") or "10"),
        http_max_bytes=int(os.getenv("HTTP_MAX_BYTES", "3000000") or "3000000"),
        indeed_proxy=os.getenv("INDEED_PROXY", "").strip(),
        indeed_domain=os.getenv("INDEED_DOMAIN", "").strip(),
        cookie_secure=_env_bool("COOKIE_SECURE", public_mode),
        app_secret_is_default=(not raw_secret or secret == DEFAULT_SECRET),
    )


def reset_settings_cache() -> None:
    get_settings.cache_clear()


def ensure_data_dir(db_path: str) -> Path:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _unused_helper(_: Any = None) -> None:
    return None

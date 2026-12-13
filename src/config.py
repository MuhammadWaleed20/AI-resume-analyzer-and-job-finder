"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv() -> bool:
        return False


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
    cv_retention_hours: int
    rate_limit_per_hour: int
    db_path: str
    http_proxy: str
    http_timeout_sec: int


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "gemini").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
        gemini_embed_model=os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004").strip(),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip(),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
        public_mode=_env_bool("PUBLIC_MODE", False),
        app_secret=os.getenv("APP_SECRET", "dev-local-secret-change-in-prod").strip(),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "5") or "5"),
        max_pdf_pages=int(os.getenv("MAX_PDF_PAGES", "15") or "15"),
        cv_retention_hours=int(os.getenv("CV_RETENTION_HOURS", "24") or "24"),
        rate_limit_per_hour=int(os.getenv("RATE_LIMIT_PER_HOUR", "20") or "20"),
        db_path=os.getenv("DB_PATH", "data/jobhunt.db").strip(),
        http_proxy=os.getenv("HTTP_PROXY", "").strip(),
        http_timeout_sec=int(os.getenv("HTTP_TIMEOUT_SEC", "10") or "10"),
    )


def ensure_data_dir(db_path: str) -> Path:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p

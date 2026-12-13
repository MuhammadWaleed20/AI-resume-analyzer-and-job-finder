"""Swappable LLM provider factory."""

from __future__ import annotations

from src.config import Settings, get_settings
from src.database import Database
from src.llm.base import LLMProvider
from src.llm.gemini_provider import GeminiProvider
from src.llm.mock_provider import MockProvider
from src.llm.ollama_provider import OllamaProvider


def create_llm_provider(settings: Settings | None = None, db: Database | None = None) -> LLMProvider:
    cfg = settings or get_settings()
    if cfg.llm_provider == "mock":
        return MockProvider(db=db)
    if cfg.llm_provider == "ollama":
        return OllamaProvider(base_url=cfg.ollama_base_url, model=cfg.ollama_model, db=db)
    # Default: Gemini (falls back to MockProvider if explicitly configured or key missing only when requested)
    return GeminiProvider(
        api_key=cfg.gemini_api_key,
        model=cfg.gemini_model,
        embed_model=cfg.gemini_embed_model,
        db=db,
    )

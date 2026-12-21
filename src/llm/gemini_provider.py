"""Google Gemini provider using the official google-genai SDK."""

from __future__ import annotations

import logging
import time
from typing import Any

from src.llm.base import LLMProvider

logger = logging.getLogger(__name__)
FALLBACK_MODELS = ["gemini-2.5-flash-lite", "gemini-2.0-flash-lite"]
MAX_EMBED_BATCH_SIZE = 100


def _is_retryable(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(code in msg for code in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "OVERLOADED"))


class GeminiProvider(LLMProvider):
    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash-lite",
        embed_model: str = "gemini-embedding-001",
        db: Any | None = None,
        user_id: str = "",
    ) -> None:
        super().__init__(model=model, db=db, user_id=user_id)
        self.api_key = api_key.strip()
        self.embed_model = embed_model
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if not self.api_key or self.api_key == "your_gemini_api_key_here":
            raise RuntimeError("Missing GEMINI_API_KEY in .env (or set LLM_PROVIDER=ollama / mock).")
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def _generate_raw(self, prompt: str, system_instruction: str = "", json_mode: bool = True) -> tuple[str, int, int]:
        from google.genai import types

        client = self._get_client()
        models = [self.model] + [m for m in FALLBACK_MODELS if m != self.model]
        last_err: Exception | None = None

        for m in models:
            for attempt in range(2):
                try:
                    cfg = types.GenerateContentConfig(
                        response_mime_type="application/json" if json_mode else "text/plain",
                        system_instruction=system_instruction or None,
                    )
                    resp = client.models.generate_content(model=m, contents=prompt, config=cfg)
                    usage = getattr(resp, "usage_metadata", None)
                    p_toks = int(getattr(usage, "prompt_token_count", 0) or 0)
                    c_toks = int(getattr(usage, "candidates_token_count", 0) or 0)
                    return (resp.text or ""), p_toks, c_toks
                except Exception as exc:
                    last_err = exc
                    if not _is_retryable(exc):
                        raise
                    logger.warning("Gemini model %s busy (attempt %d): %s", m, attempt + 1, exc)
                    time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"All Gemini models failed: {last_err}")

    def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
        """Embed texts in batches of <= 100 (Gemini batchEmbedContents API limit)."""
        if not self.api_key or not texts:
            return None
        try:
            client = self._get_client()
            all_vectors: list[list[float]] = []
            for i in range(0, len(texts), MAX_EMBED_BATCH_SIZE):
                chunk = texts[i : i + MAX_EMBED_BATCH_SIZE]
                resp = client.models.embed_content(model=self.embed_model, contents=chunk)
                embeddings = getattr(resp, "embeddings", None)
                if not embeddings or len(embeddings) != len(chunk):
                    return None
                all_vectors.extend(list(e.values) for e in embeddings)
            return all_vectors
        except Exception as exc:
            logger.warning("Gemini embeddings unavailable, falling back to local TF-IDF: %s", exc)
            return None

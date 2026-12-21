"""Abstract LLM provider interface with user-scoped caching, token/cost tracking, and Pydantic retry validation."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass
class TokenUsageTracker:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_hits: int = 0
    calls: int = 0
    input_cost_per_m: float = 0.10
    output_cost_per_m: float = 0.40

    def add(self, prompt_toks: int, completion_toks: int, cached: bool = False) -> None:
        if cached:
            self.cache_hits += 1
            return
        self.calls += 1
        self.prompt_tokens += max(0, prompt_toks)
        self.completion_tokens += max(0, completion_toks)

    @property
    def estimated_cost_usd(self) -> float:
        return round(
            (self.prompt_tokens / 1_000_000) * self.input_cost_per_m
            + (self.completion_tokens / 1_000_000) * self.output_cost_per_m,
            6,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "calls": self.calls,
            "cache_hits": self.cache_hits,
            "estimated_cost_usd": self.estimated_cost_usd,
        }


def clean_json_text(text: str) -> str:
    cleaned = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    return cleaned


class LLMProvider(ABC):
    provider_name: str = "base"

    def __init__(self, model: str = "", db: Any | None = None, user_id: str = "") -> None:
        self.model = model
        self.db = db
        self.user_id = user_id
        self.usage = TokenUsageTracker()

    def _cache_key(self, kind: str, prompt: str, system: str) -> str:
        raw = f"{self.user_id}|{self.provider_name}|{self.model}|{kind}|{system}|{prompt}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @abstractmethod
    def _generate_raw(self, prompt: str, system_instruction: str = "", json_mode: bool = True) -> tuple[str, int, int]:
        """Return (raw_text, prompt_tokens, completion_tokens)."""

    def generate_json_text(self, prompt: str, system_instruction: str = "", use_cache: bool = True) -> str:
        key = self._cache_key("json", prompt, system_instruction)
        if use_cache and self.db is not None:
            cached = self.db.get_llm_cache(key)
            if cached is not None:
                self.usage.add(0, 0, cached=True)
                return cached

        text, p_toks, c_toks = self._generate_raw(prompt, system_instruction=system_instruction, json_mode=True)
        self.usage.add(p_toks, c_toks, cached=False)
        cleaned = clean_json_text(text)
        if use_cache and self.db is not None and cleaned:
            self.db.set_llm_cache(key, self.model, cleaned, user_id=self.user_id)
        return cleaned

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_instruction: str = "",
        use_cache: bool = True,
    ) -> T:
        """Validate LLM JSON against a Pydantic model, retrying ONCE on invalid JSON/schema."""
        last_err: Exception | None = None
        for attempt in range(2):
            cur_prompt = prompt if attempt == 0 else (
                f"{prompt}\n\nIMPORTANT: Your previous response failed JSON/schema validation ({last_err}). "
                "Return ONLY valid JSON matching the exact requested keys."
            )
            raw = self.generate_json_text(
                cur_prompt, system_instruction=system_instruction, use_cache=(use_cache and attempt == 0)
            )
            try:
                data = json.loads(raw)
                return schema.model_validate(data)
            except (json.JSONDecodeError, ValidationError, TypeError) as exc:
                last_err = exc
                logger.warning("LLM structured output validation failed (attempt %d): %s", attempt + 1, exc)
        raise ValueError(f"LLM failed to produce valid {schema.__name__} JSON after retry: {last_err}")

    def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
        """Optional embedding API; returns None if provider does not support embeddings."""
        return None

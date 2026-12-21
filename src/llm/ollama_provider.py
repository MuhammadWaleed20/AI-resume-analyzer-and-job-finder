"""Optional local LLM provider using Ollama (no cloud API key required)."""

from __future__ import annotations

import logging
from typing import Any

import requests  # type: ignore[import-untyped]

from src.llm.base import LLMProvider

logger = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):
    provider_name = "ollama"

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "llama3.1",
        db: Any | None = None,
        user_id: str = "",
    ) -> None:
        super().__init__(model=model, db=db, user_id=user_id)
        self.base_url = base_url.rstrip("/")
        self.usage.input_cost_per_m = 0.0
        self.usage.output_cost_per_m = 0.0

    def _generate_raw(self, prompt: str, system_instruction: str = "", json_mode: bool = True) -> tuple[str, int, int]:
        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"

        resp = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=90)
        resp.raise_for_status()
        data = resp.json()
        text = data.get("message", {}).get("content", "")
        p_toks = int(data.get("prompt_eval_count", 0) or 0)
        c_toks = int(data.get("eval_count", 0) or 0)
        return text, p_toks, c_toks

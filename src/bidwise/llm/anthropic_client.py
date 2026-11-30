"""Anthropic Messages API backend using structured outputs (JSON schema)."""

from __future__ import annotations

import json
import os
from typing import Any

from bidwise.llm.base import LLMResult, Usage

EXTRACT_MODEL = os.environ.get("BIDWISE_EXTRACT_MODEL", "claude-sonnet-5-5")
FAST_MODEL = os.environ.get("BIDWISE_FAST_MODEL", "claude-haiku-5-5")


def has_api_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, default_model: str = EXTRACT_MODEL, max_tokens: int = 16000) -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - optional extra
            raise RuntimeError("install the llm extra: uv sync --extra llm") from exc
        self._client = anthropic.Anthropic()
        self.default_model = default_model
        self.max_tokens = max_tokens
        self.usage = Usage()

    def complete_json(
        self, task: str, system: str, user: str, schema: dict[str, Any], model: str | None = None
    ) -> LLMResult:
        response = self._client.messages.create(
            model=model or self.default_model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason == "refusal":
            raise RuntimeError(f"model declined task {task!r}")
        if response.stop_reason == "max_tokens":
            raise RuntimeError(f"task {task!r} hit max_tokens; split the input")
        text = next((b.text for b in response.content if b.type == "text"), "{}")
        self.usage.calls += 1
        self.usage.input_tokens += response.usage.input_tokens
        self.usage.output_tokens += response.usage.output_tokens
        return LLMResult(
            json.loads(text),
            response.usage.input_tokens,
            response.usage.output_tokens,
            meta={"request_id": getattr(response, "_request_id", None)},
        )

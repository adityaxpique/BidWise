"""LLM layer: protocol, Anthropic backend, deterministic fake, SQLite cache."""

from __future__ import annotations

from pathlib import Path

from bidwise.llm.base import LLM, LLMBudgetExceeded, LLMResult, Usage
from bidwise.llm.cache import CachedLLM, LLMCache
from bidwise.llm.fake import FakeLLM

__all__ = [
    "LLM",
    "CachedLLM",
    "FakeLLM",
    "LLMBudgetExceeded",
    "LLMCache",
    "LLMResult",
    "Usage",
    "get_llm",
]


def get_llm(
    kind: str = "auto",
    cache_path: Path | str = "data/llm_cache.sqlite",
    max_calls: int | None = None,
) -> LLM:
    """`auto` uses Anthropic when a key is present, otherwise the deterministic FakeLLM."""
    from bidwise.llm.anthropic_client import AnthropicLLM, has_api_key

    if kind == "fake" or (kind == "auto" and not has_api_key()):
        return FakeLLM()
    return CachedLLM(AnthropicLLM(), LLMCache(cache_path), max_calls=max_calls)

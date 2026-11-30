"""LLM protocol: every backend returns JSON that matches a schema, plus usage counters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class Usage:
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "calls": self.calls,
            "cache_hits": self.cache_hits,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


@dataclass
class LLMResult:
    data: dict[str, Any]
    input_tokens: int = 0
    output_tokens: int = 0
    cached: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


class LLM(Protocol):
    """A JSON-in/JSON-out model. `task` lets fakes and caches route requests."""

    name: str
    usage: Usage

    def complete_json(
        self, task: str, system: str, user: str, schema: dict[str, Any], model: str | None = None
    ) -> LLMResult: ...


class LLMBudgetExceeded(RuntimeError):
    """Raised when a capped run would exceed its call budget."""

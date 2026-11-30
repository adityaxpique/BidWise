"""Deterministic FakeLLM: routes each task to a Python handler. No network, no key."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bidwise.llm.base import LLMResult, Usage

Handler = Callable[[str, str], dict[str, Any]]

_DEFAULT_HANDLERS: dict[str, Handler] = {}


def register_default(task: str, handler: Handler) -> None:
    """Modules call this at import time to give FakeLLM a sensible default for a task."""
    _DEFAULT_HANDLERS[task] = handler


class FakeLLM:
    """Handlers receive (system, user) and return the JSON payload.

    The modules that own each task register a default handler (e.g. the requirement
    extractor registers a rules-backed one), so the LLM code path is testable offline.
    """

    name = "fake"
    default_model = "fake"

    def __init__(self, handlers: dict[str, Handler] | None = None) -> None:
        self.handlers: dict[str, Handler] = dict(handlers or {})
        self.usage = Usage()
        self.calls: list[tuple[str, str]] = []

    def register(self, task: str, handler: Handler) -> None:
        self.handlers[task] = handler

    def complete_json(
        self, task: str, system: str, user: str, schema: dict[str, Any], model: str | None = None
    ) -> LLMResult:
        self.calls.append((task, user))
        self.usage.calls += 1
        handler = self.handlers.get(task) or _DEFAULT_HANDLERS.get(task)
        data = handler(system, user) if handler else {}
        tokens_in = len(system.split()) + len(user.split())
        tokens_out = len(str(data).split())
        self.usage.input_tokens += tokens_in
        self.usage.output_tokens += tokens_out
        return LLMResult(data, tokens_in, tokens_out)

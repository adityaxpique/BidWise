"""SQLite cache for LLM responses, keyed on (model, task, system, user, schema)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from bidwise.llm.base import LLMBudgetExceeded, LLMResult, Usage


def cache_key(model: str, task: str, system: str, user: str, schema: dict[str, Any]) -> str:
    blob = json.dumps([model, task, system, user, schema], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


class LLMCache:
    def __init__(self, path: Path | str = "data/llm_cache.sqlite") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path))
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS llm_cache (key TEXT PRIMARY KEY, model TEXT, task TEXT,"
            " response TEXT, input_tokens INT, output_tokens INT)"
        )

    def get(self, key: str) -> LLMResult | None:
        row = self._db.execute(
            "SELECT response, input_tokens, output_tokens FROM llm_cache WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        return LLMResult(json.loads(row[0]), row[1], row[2], cached=True)

    def put(self, key: str, model: str, task: str, result: LLMResult) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO llm_cache VALUES (?, ?, ?, ?, ?, ?)",
            (key, model, task, json.dumps(result.data), result.input_tokens, result.output_tokens),
        )
        self._db.commit()


class CachedLLM:
    """Wrap any LLM with the cache and an optional hard call cap."""

    def __init__(self, inner: Any, cache: LLMCache, max_calls: int | None = None) -> None:
        self.inner = inner
        self.cache = cache
        self.max_calls = max_calls
        self.name = f"cached:{inner.name}"
        self.usage = Usage()

    def complete_json(
        self, task: str, system: str, user: str, schema: dict[str, Any], model: str | None = None
    ) -> LLMResult:
        model_name = model or getattr(self.inner, "default_model", self.inner.name)
        key = cache_key(model_name, task, system, user, schema)
        hit = self.cache.get(key)
        if hit is not None:
            self.usage.cache_hits += 1
            return hit
        if self.max_calls is not None and self.usage.calls >= self.max_calls:
            raise LLMBudgetExceeded(f"LLM call cap of {self.max_calls} reached")
        result = self.inner.complete_json(task, system, user, schema, model=model)
        self.usage.calls += 1
        self.usage.input_tokens += result.input_tokens
        self.usage.output_tokens += result.output_tokens
        self.cache.put(key, model_name, task, result)
        return result

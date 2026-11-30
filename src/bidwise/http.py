"""Polite HTTP: per-host throttling (<= 1 req/s), retries with backoff, on-disk cache."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

USER_AGENT = (
    "bidwise/0.1 (open-data tender research tool; +https://github.com/adityaxpique/BidWise)"
)
DEFAULT_CACHE = Path("data/cache")


class PoliteClient:
    """A small wrapper around httpx with throttle, retry and cache.

    `clock` and `sleep` are injectable so tests can verify throttling without waiting.
    """

    def __init__(
        self,
        cache_dir: Path | str = DEFAULT_CACHE,
        min_interval: float = 1.0,
        retries: int = 3,
        backoff: float = 2.0,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        use_cache: bool = True,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.min_interval = min_interval
        self.retries = retries
        self.backoff = backoff
        self.use_cache = use_cache
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self.network_calls = 0
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    # ------------------------------------------------------------ cache

    def _key(self, method: str, url: str, params: dict | None, body: Any) -> Path:
        blob = json.dumps([method, url, params or {}, body], sort_keys=True, default=str)
        digest = hashlib.sha256(blob.encode()).hexdigest()[:32]
        host = urlparse(url).netloc.replace(":", "_") or "local"
        return self.cache_dir / host / digest

    def _throttle(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = self.min_interval - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last[host] = self._clock()

    # ------------------------------------------------------------ requests

    def request(
        self,
        method: str,
        url: str,
        params: dict | None = None,
        json_body: Any = None,
        refresh: bool = False,
    ) -> bytes:
        path = self._key(method, url, params, json_body)
        if self.use_cache and not refresh and path.exists():
            return path.read_bytes()
        host = urlparse(url).netloc
        error: Exception | None = None
        for attempt in range(self.retries + 1):
            self._throttle(host)
            try:
                self.network_calls += 1
                resp = self._client.request(method, url, params=params, json=json_body)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(
                        f"retryable status {resp.status_code}", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                content = resp.content
                if self.use_cache:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                return content
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                error = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status is not None and status < 500 and status != 429:
                    break  # a client error will not fix itself
                if attempt < self.retries:
                    self._sleep(self.backoff**attempt)
        raise RuntimeError(f"{method} {url} failed: {error}") from error

    def get(self, url: str, params: dict | None = None, refresh: bool = False) -> bytes:
        return self.request("GET", url, params=params, refresh=refresh)

    def get_json(self, url: str, params: dict | None = None, refresh: bool = False) -> Any:
        return json.loads(self.get(url, params=params, refresh=refresh))

    def post_json(self, url: str, body: Any, refresh: bool = False) -> Any:
        return json.loads(self.request("POST", url, json_body=body, refresh=refresh))

    def download(self, url: str, dest: Path) -> Path:
        """Fetch a (possibly large) file to `dest`, streaming, throttled, not cached twice."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        self._throttle(urlparse(url).netloc)
        self.network_calls += 1
        with self._client.stream("GET", url) as resp:
            resp.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            with tmp.open("wb") as fh:
                for chunk in resp.iter_bytes(1 << 16):
                    fh.write(chunk)
        tmp.replace(dest)
        return dest

    def close(self) -> None:
        self._client.close()

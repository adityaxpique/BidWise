from datetime import date, datetime

import httpx
import pytest

from bidwise.http import PoliteClient
from bidwise.ingest.store import Store
from bidwise.llm import CachedLLM, FakeLLM, LLMBudgetExceeded, LLMCache
from bidwise.models import Award, Company, Criterion, Notice


class FakeClock:
    def __init__(self) -> None:
        self.t = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


def _client(tmp_path, handler, clock=None):
    clock = clock or FakeClock()
    return (
        PoliteClient(
            cache_dir=tmp_path,
            transport=httpx.MockTransport(handler),
            clock=clock.clock,
            sleep=clock.sleep,
        ),
        clock,
    )


def test_http_throttles_same_host(tmp_path):
    client, clock = _client(tmp_path, lambda r: httpx.Response(200, content=b"ok"))
    client.get("https://a.example/x")
    client.get("https://a.example/y")
    client.get("https://b.example/z")  # other host: no wait
    assert clock.sleeps == [pytest.approx(1.0)]


def test_http_caches_responses(tmp_path):
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(200, json={"n": len(calls)})

    client, _ = _client(tmp_path, handler)
    assert client.get_json("https://a.example/data", params={"q": 1}) == {"n": 1}
    assert client.get_json("https://a.example/data", params={"q": 1}) == {"n": 1}
    assert len(calls) == 1
    assert client.get_json("https://a.example/data", params={"q": 2}) == {"n": 2}


def test_http_retries_server_errors_then_succeeds(tmp_path):
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(503) if len(attempts) < 3 else httpx.Response(200, content=b"x")

    client, _ = _client(tmp_path, handler)
    assert client.get("https://a.example/") == b"x"
    assert len(attempts) == 3


def test_http_does_not_retry_404(tmp_path):
    attempts = []

    def handler(request):
        attempts.append(1)
        return httpx.Response(404)

    client, _ = _client(tmp_path, handler)
    with pytest.raises(RuntimeError):
        client.get("https://a.example/missing")
    assert len(attempts) == 1


def test_user_agent_is_descriptive(tmp_path):
    seen = {}

    def handler(request):
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200)

    client, _ = _client(tmp_path, handler)
    client.get("https://a.example/")
    assert seen["ua"].startswith("bidwise/")


def test_fake_llm_routes_by_task():
    llm = FakeLLM({"echo": lambda s, u: {"text": u.upper()}})
    assert llm.complete_json("echo", "sys", "hi", {}).data == {"text": "HI"}
    assert llm.complete_json("unknown", "sys", "hi", {}).data == {}
    assert llm.usage.calls == 2


def test_cached_llm_hits_cache_and_caps_calls():
    inner = FakeLLM({"t": lambda s, u: {"u": u}})
    llm = CachedLLM(inner, LLMCache(":memory:"), max_calls=1)
    assert llm.complete_json("t", "s", "a", {}).data == {"u": "a"}
    assert llm.complete_json("t", "s", "a", {}).cached
    assert llm.usage.cache_hits == 1
    with pytest.raises(LLMBudgetExceeded):
        llm.complete_json("t", "s", "b", {})


def test_store_round_trip_and_idempotent():
    store = Store(":memory:")
    notice = Notice(
        notice_id="123-2025",
        source="ted",
        title="IT services",
        cpv_codes=["72000000"],
        published=date(2025, 1, 2),
        deadline=datetime(2025, 2, 1, 12, 0),
        criteria=[Criterion(kind="award", type="quality", name="Quality", weight=60)],
    )
    store.upsert_notices([notice])
    store.upsert_notices([notice])
    assert store.count("notices") == 1
    assert store.count("criteria") == 1
    got = store.get_notice("123-2025")
    assert got is not None and got.criteria[0].weight == 60 and got.deadline == notice.deadline

    store.upsert_awards([Award(notice_id="1", supplier_name="Acme Ltd", value=10.0)], "etenders")
    store.upsert_awards([Award(notice_id="1", supplier_name="Acme Ltd", value=10.0)], "etenders")
    assert store.count("awards") == 1

    store.upsert_companies(
        [Company(company_num="42", name="Acme Limited", financials={2023: {"turnover": 5.0}})]
    )
    company = store.get_company("42")
    assert company is not None and company.financials[2023]["turnover"] == 5.0

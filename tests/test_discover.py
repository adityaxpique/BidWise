from datetime import date, datetime
from pathlib import Path

from bidwise.config import Settings
from bidwise.discover.bm25 import BM25, tokenize
from bidwise.discover.fit import (
    cpv_component,
    deadline_component,
    region_component,
    score_notices,
    value_component,
)
from bidwise.ingest import etenders
from bidwise.matching import same_org
from bidwise.models import Award, CompanyProfile, Notice, PastContract
from bidwise.profile.company import load_profile

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 11, 30)


def _profile() -> CompanyProfile:
    return load_profile(ROOT / "examples/company_profile.yaml")


def _notice(**kw) -> Notice:
    base = {"notice_id": "n1", "source": "etenders", "title": "Software development services"}
    base.update(kw)
    return Notice(**base)


def test_example_profile_loads():
    p = _profile()
    assert p.name and p.turnover_by_year[2025] == 2_400_000
    assert "ISO 27001:2022" in p.certifications


def test_bm25_ranks_relevant_doc_first():
    idx = BM25(["cloud migration services", "road resurfacing works", "migration of data"])
    top = idx.top("cloud migration", k=3)
    assert top[0][0] == 0
    assert idx.matched_terms("cloud migrations", 0) == ["cloud", "migration"]
    assert tokenize("Services and the Supplies") == ["service", "supply"]


def test_cpv_exact_prefix_and_partial_credit():
    p = _profile()
    assert cpv_component(_notice(cpv_codes=["72212000"]), p)[0] == 1.0
    partial, reason = cpv_component(_notice(cpv_codes=["79400000"]), p)
    assert partial == 0.0 and "no shared" in reason
    p2 = CompanyProfile(name="x", cpv_interests=["72212000"])
    score, _ = cpv_component(_notice(cpv_codes=["72267000"]), p2)
    assert 0.25 <= score < 1.0


def test_value_flags_rather_than_excludes():
    p = _profile()
    score, reason, flags = value_component(_notice(estimated_value=6_000_000), p, Settings())
    assert 0 < score < 1 and flags
    assert value_component(_notice(estimated_value=None), p, Settings())[0] == 0.5


def test_region_and_province():
    p = _profile()
    assert region_component(_notice(location="Kildare"), p)[0] == 1.0  # Leinster
    assert region_component(_notice(location="Galway"), p)[0] == 1.0
    assert 0.5 <= region_component(_notice(location="Kerry"), p)[0] < 1.0


def test_deadline_feasibility():
    s = Settings(min_prep_days=14)
    assert deadline_component(_notice(deadline=datetime(2026, 12, 30)), s, TODAY)[0] == 1.0
    score, _, flags = deadline_component(_notice(deadline=datetime(2026, 12, 7)), s, TODAY)
    assert score == 0.5 and flags
    assert deadline_component(_notice(deadline=datetime(2026, 11, 1)), s, TODAY)[2] == ["closed"]


def test_buyer_familiarity_uses_past_contracts_and_awards():
    p = CompanyProfile(
        name="Us Ltd",
        cpv_interests=["72000000"],
        past_contracts=[PastContract(client="Health Service Executive", year=2024)],
    )
    awards = [
        Award(
            notice_id="a",
            supplier_name="Other Ltd",
            buyer="Cork City Council",
            cpv_codes=["72200000"],
            is_sme=True,
        )
    ]
    hse = _notice(buyer="Health Service Executive (HSE)")
    cork = _notice(notice_id="n2", buyer="Cork City Council")
    results = {
        r.notice.notice_id: r for r in score_notices([hse, cork], p, Settings(), awards, TODAY)
    }
    assert results["n1"].component("buyer").score == 1.0
    assert results["n2"].component("buyer").score == 0.5


def test_same_org():
    assert same_org("Health Service Executive (HSE)", "Health Service Executive")
    assert same_org("Galway Co. Council", "Galway Co Council")
    assert not same_org("Cork City Council", "Cork County Council")


def test_discover_on_fixtures_ranks_it_notices_high():
    notices, awards = etenders.load(ROOT / "fixtures/etenders_sample.csv")
    results = score_notices(notices, _profile(), Settings(), awards, TODAY)
    assert results[0].total >= results[-1].total
    top10 = results[:10]
    assert sum(1 for r in top10 if any(c.startswith(("72", "48")) for c in r.notice.cpv_codes)) >= 7
    assert all(len(r.components) == 6 for r in results)

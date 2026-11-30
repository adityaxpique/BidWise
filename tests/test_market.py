from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from rich.console import Console

import bidwise.matching as adapter
from bidwise.evaluate.label import (
    label_matches,
    label_requirements,
    read_jsonl,
    stratified_sample,
    write_todo,
)
from bidwise.evaluate.matching_eval import evaluate_matching
from bidwise.evaluate.vs_gold import evaluate_gold
from bidwise.ingest import cro, etenders
from bidwise.ingest.store import Store
from bidwise.market.intel import build_intel, filter_awards
from bidwise.market.resolve import clean_supplier, resolve_suppliers, split_members
from bidwise.matching import fallback
from bidwise.models import Award, Company
from bidwise.report.html import render
from bidwise.synth.tender_docs import generate

FIX = Path(__file__).parent.parent / "fixtures"
QUIET = Console(quiet=True)


@pytest.fixture(scope="module")
def store() -> Store:
    s = Store(":memory:")
    notices, awards = etenders.load(FIX / "etenders_sample.csv")
    s.upsert_notices(notices)
    s.upsert_awards(awards, "etenders")
    cro.load_companies(FIX / "cro_companies_sample.csv", s, name_norm=adapter.org_key)
    return s


QUERY = pd.DataFrame(
    {"id": [1, 2, 3], "name": ["Acme IT Solutions Ltd", "Bród Teoranta", "Nothing Alike"]}
)
REF = pd.DataFrame({
    "num": ["10", "20", "30"],
    "name": ["ACME IT SOLUTIONS LIMITED", "BROD TEORANTA", "ZEBRA HOLDINGS DAC"],
})  # fmt: skip


@pytest.mark.parametrize("impl", [adapter, fallback], ids=["tributary", "fallback"])
def test_matching_adapter_interface(impl):
    config = impl.MatchConfig(
        fields=[impl.FieldRule(query="name", reference="name", comparator="org_name")],
        method="weighted", upper=0.9, lower=0.75,
    )  # fmt: skip
    results = impl.match_to_reference(QUERY, REF, config, query_id="id", reference_id="num")
    assert [r.query_id for r in results] == [1, 2, 3]
    assert results[0].reference_id == "10" and results[0].decision == "match"
    assert results[1].reference_id == "20"
    assert results[2].decision == "no_match"
    assert (
        impl.normalise.org_name("ACME IT SOLUTIONS LIMITED t/a Acme").registered
        == "acme it solutions"
    )


def test_adapter_reports_backend():
    assert adapter.BACKEND in ("tributary", "fallback")


def test_consortium_split_only_with_signal():
    assert split_members("Smith & Jones Ltd") == ["Smith & Jones Ltd"]
    assert split_members("Colas JV") == ["Colas"]
    assert split_members("Acme Ltd and Beta Teoranta Joint Venture") == [
        "Acme Ltd",
        "Beta Teoranta",
    ]
    assert split_members("Consortium of Alpha Ltd / Beta DAC") == ["Alpha Ltd", "Beta DAC"]
    assert clean_supplier("PFH Technology Group_17679") == "PFH Technology Group"
    assert clean_supplier("Accenture Limited (Primary Account)") == "Accenture Limited"


def test_resolution_on_fixtures(store):
    res = resolve_suppliers(store)
    assert len(res) >= 300
    matched = [r for r in res if r.decision == "match"]
    assert len(matched) > 100
    for r in matched[:20]:
        assert r.company_num and r.candidates
        assert (
            adapter.org_key(r.candidates[0]["name"]).split()[0]
            == adapter.org_key(r.member_name).split()[0]
        )


def test_resolution_uses_cro_number_from_award():
    s = Store(":memory:")
    s.upsert_companies(
        [Company(company_num="241278", name="JOHN SISK AND SON (HOLDINGS) LIMITED")],
        name_norm=adapter.org_key,
    )
    s.upsert_awards([Award(notice_id="1", supplier_name="Sisk", supplier_id_raw="241278")], "ted")
    (r,) = resolve_suppliers(s)
    assert r.method == "id" and r.company_num == "241278" and r.candidates


def test_market_intel_and_report(store, tmp_path):
    res = resolve_suppliers(store)
    intel = build_intel(store, res)
    assert intel.awards > 300 and intel.top_buyers and intel.top_winners
    assert intel.unresolved_rate is not None and 0 <= intel.unresolved_rate <= 1
    it = build_intel(store, res, cpv="72000000", since=2022)
    assert 0 < it.awards < intel.awards
    out = render(
        "market.html", tmp_path / "m.html", m=intel, bins=[1e5, 1e6, 1e12], backend="tributary"
    )
    assert "Top winners" in out.read_text(encoding="utf-8")


def test_filter_awards():
    awards = [
        Award(notice_id="1", supplier_name="A", buyer="Galway County Council", cpv_codes=["72200000"], award_date=date(2023, 1, 1)),
        Award(notice_id="2", supplier_name="B", buyer="HSE", cpv_codes=["45000000"], award_date=date(2020, 1, 1)),
    ]  # fmt: skip
    assert [a.notice_id for a in filter_awards(awards, cpv="72000000")] == ["1"]
    assert [a.notice_id for a in filter_awards(awards, buyer="galway county council")] == ["1"]
    assert [a.notice_id for a in filter_awards(awards, since=2022)] == ["1"]


def test_stratified_sample_and_labelling_session(store, tmp_path):
    res = resolve_suppliers(store)
    items = stratified_sample(res, n=50)
    assert len(items) == 50
    assert len({i["band"] for i in items}) >= 2
    todo = write_todo(items, tmp_path / "todo.jsonl")
    out = tmp_path / "labels.jsonl"
    answers = iter(["1", "n", "s", "q"])
    n = label_matches(todo, out, ask=lambda *a, **k: next(answers), console=QUIET)
    rows = read_jsonl(out)
    assert n == 2 and len(rows) == 2
    assert rows[0]["company_num"] == items[0]["candidates"][0]["company_num"]
    assert rows[1]["company_num"] is None
    # resuming skips what is already labelled
    answers2 = iter(["q"])
    assert label_matches(todo, out, ask=lambda *a, **k: next(answers2), console=QUIET) == 0


def test_matching_eval_without_and_with_labels(store, tmp_path):
    res = resolve_suppliers(store)
    none = evaluate_matching(res, tmp_path / "missing.jsonl")
    assert none["status"].startswith("no labels yet") and none["unresolved_rate"] is not None
    hit = next(r for r in res if r.decision == "match")
    miss = next(r for r in res if r.decision == "no_match")
    labels = tmp_path / "l.jsonl"
    labels.write_text(
        f'{{"supplier_name": "{hit.supplier_name}", "member_name": "{hit.member_name}", "company_num": "{hit.company_num}"}}\n'
        f'{{"supplier_name": "{miss.supplier_name}", "member_name": "{miss.member_name}", "company_num": "999999"}}\n',
        encoding="utf-8",
    )
    got = evaluate_matching(res, labels)
    assert got["strict"]["precision"] == 1.0 and got["strict"]["recall"] == 0.5


def test_gold_labelling_and_eval(tmp_path):
    folder = generate(3, tmp_path / "synth-003")
    gold = tmp_path / "gold"
    assert evaluate_gold(folder, gold)["status"].startswith("no gold labels")
    answers = iter(["y", "y", "n", "y", "q"])
    n = label_requirements(
        folder, gold / "synth-003.jsonl", ask=lambda *a, **k: next(answers), console=QUIET
    )
    assert n == 4
    result = evaluate_gold(folder, gold)
    assert result["recall"] is not None and 0 <= result["precision"] <= 1

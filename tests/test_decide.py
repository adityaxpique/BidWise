import re
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from openpyxl import load_workbook

from bidwise.analyse import analyse
from bidwise.config import Settings
from bidwise.decide.bidno import decide
from bidwise.decide.gap import assess, assess_all
from bidwise.decide.outline import allocate, build_outline
from bidwise.dissect.pipeline import dissect
from bidwise.models import Anchor, CompanyProfile, GapItem, PastContract, Requirement
from bidwise.profile.company import load_profile
from bidwise.report.xlsx import COLUMNS, write_matrix
from bidwise.synth.tender_docs import generate

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 11, 30)


def req(
    rid="R001",
    kind="pass_fail",
    category="other",
    threshold=None,
    text="Tenderers must comply.",
    weight=None,
):
    anchor = Anchor(doc="d.pdf", page=1, start=0, end=len(text), quote=text)
    return Requirement(
        req_id=rid,
        text=text,
        kind=kind,
        category=category,
        threshold=threshold,
        anchors=[anchor],
        weight=weight,
    )


@pytest.fixture
def profile() -> CompanyProfile:
    return CompanyProfile(
        name="Test Co Ltd",
        turnover_by_year={2023: 900_000, 2024: 1_200_000, 2025: 1_500_000},
        certifications=["ISO 9001:2015"],
        insurance={"public_liability": 6_500_000, "professional indemnity": 1_000_000},
        tax_clearance=True,
        past_contracts=[
            PastContract(client="A Council", year=2025, value=100_000, reference_available=True, description="case management system"),
            PastContract(client="B Agency", year=2023, value=50_000, reference_available=True, description="data platform"),
            PastContract(client="C Board", year=2019, value=70_000, reference_available=True, description="website"),
        ],
    )  # fmt: skip


# ---------------------------------------------------------------- thresholds


def test_turnover_over_n_years(profile):
    t = {"type": "min_turnover", "amount": 1_000_000, "currency": "EUR"}
    met = assess(req(threshold={**t, "years": 2}, category="financial_standing"), profile, TODAY)
    assert met.status == "met" and met.evidence == "turnover_by_year.2024,2025"
    gap = assess(req(threshold={**t, "years": 3}, category="financial_standing"), profile, TODAY)
    assert gap.status == "gap" and "2023" in gap.reason
    short = assess(req(threshold={**t, "years": 5}, category="financial_standing"), profile, TODAY)
    assert short.status == "needs_evidence"


def test_insurance_cover(profile):
    pl = {"type": "insurance", "insurance_type": "public_liability", "amount": 6_500_000}
    assert assess(req(threshold=pl, category="insurance"), profile, TODAY).status == "met"
    pi = {"type": "insurance", "insurance_type": "professional_indemnity", "amount": 2_000_000}
    g = assess(req(threshold=pi, category="insurance"), profile, TODAY)
    assert g.status == "gap" and "1,000,000" in g.reason
    el = {"type": "insurance", "insurance_type": "employers_liability", "amount": 13_000_000}
    assert assess(req(threshold=el, category="insurance"), profile, TODAY).status == "gap"


def test_certifications(profile):
    ok = assess(req(threshold={"type": "certification", "name": "ISO 9001"}), profile, TODAY)
    assert ok.status == "met" and ok.evidence == "certifications[0]"
    assert (
        assess(req(threshold={"type": "certification", "name": "ISO 27001"}), profile, TODAY).status
        == "gap"
    )


def test_references_within_years(profile):
    two_in_three = {"type": "references", "count": 2, "within_years": 3}
    g = assess(req(threshold=two_in_three), profile, TODAY)
    assert g.status == "met" and g.evidence == "past_contracts[0,1]"
    three_in_three = {"type": "references", "count": 3, "within_years": 3}
    assert assess(req(threshold=three_in_three), profile, TODAY).status == "gap"
    assert (
        assess(
            req(threshold={"type": "references", "count": 3, "within_years": 10}), profile, TODAY
        ).status
        == "met"
    )


def test_never_met_without_a_profile_field(profile):
    reqs = [req(f"R{i}", threshold=None, text=t) for i, t in enumerate([
        "The solution must be hosted in the EEA.",
        "All staff must be Garda vetted.",
        "The system must integrate with SAP.",
    ])]  # fmt: skip
    for g in assess_all(reqs, profile, TODAY):
        assert g.status != "met"


# ---------------------------------------------------------------- bid / no-bid


def _gap(rid, status):
    return GapItem(req_id=rid, status=status, reason="")


def test_unmet_turnover_is_no_bid():
    r = [
        req(
            "R1",
            category="financial_standing",
            threshold={"type": "min_turnover", "amount": 1, "years": 1},
        )
    ]
    d = decide(
        r,
        [_gap("R1", "gap")],
        fit_score=90,
        threshold=55,
        deadline=datetime(2027, 6, 1),
        today=TODAY,
    )
    assert d.call == "no_bid" and d.hard_fails == ["R1"]


def test_insurance_gap_with_time_is_bid_with_conditions():
    r = [req("R1", category="insurance", threshold={"type": "insurance", "amount": 1})]
    d = decide(r, [_gap("R1", "gap")], 90, 55, datetime(2027, 1, 30), TODAY)
    assert d.call == "bid_with_conditions"
    rushed = decide(r, [_gap("R1", "gap")], 90, 55, datetime(2026, 12, 5), TODAY)
    assert rushed.call == "no_bid"


def test_certification_gap_is_not_fixable_in_weeks():
    r = [
        req(
            "R1", category="certification", threshold={"type": "certification", "name": "ISO 27001"}
        )
    ]
    assert decide(r, [_gap("R1", "gap")], 90, 55, datetime(2027, 1, 30), TODAY).call == "no_bid"


def test_fit_threshold_and_unknowns():
    r = [req("R1"), req("R2", kind="submission_rule")]
    gaps = [_gap("R1", "unknown"), _gap("R2", "needs_evidence")]
    low = decide(r, gaps, 40, 55, None, TODAY)
    assert low.call == "no_bid" and low.risky_unknowns == ["R1"]
    high = decide(r, gaps, 70, 55, None, TODAY)
    assert high.call == "bid" and "R2" not in high.gaps_to_close


# ---------------------------------------------------------------- outline


def test_allocation_is_weight_proportional():
    crits = [req("A", "award_criterion", weight=40, text="Award criterion: Quality (40%)"),
             req("B", "award_criterion", weight=20, text="Award criterion: Delivery (20%)"),
             req("C", "award_criterion", weight=40, text="Award criterion: Price (40%)")]  # fmt: skip
    alloc = allocate(crits, 12)
    assert alloc == {"A": 8.0, "B": 4.0}
    assert allocate(crits, 10, per_criterion=True) == {"A": 10.0, "B": 5.0}


NUMBER_RE = re.compile(r"\d[\d,.]*")
CLAIM_RE = re.compile(
    r"\b(we have|our team|we are|we hold|years of experience|award-winning|market leader)\b", re.I
)


def _numbers(text: str) -> set[str]:
    return {n.rstrip(".,").replace(",", "") for n in NUMBER_RE.findall(text)}


def scan_for_invented_facts(
    outline: str, profile_text: str, tender_text: str, n_contracts: int
) -> list[str]:
    """Return lines that state a number or claim found in neither the profile nor the tender."""
    allowed = (
        _numbers(profile_text) | _numbers(tender_text) | {str(i) for i in range(n_contracts + 1)}
    )
    problems = []
    for line in outline.splitlines():
        if line.startswith(
            ("Allocation:", "> ", "#")
        ):  # computed sizes, verbatim tender quotes, headings
            continue
        stripped = re.sub(r"\[EVIDENCE NEEDED:[^\]]*\]", "", line)
        stripped = re.sub(
            r"\bR\d{3}\b|certifications\[\d+\]|past_contracts\[[\d,]+\]", "", stripped
        )
        if CLAIM_RE.search(stripped):
            problems.append(line)
        for n in _numbers(stripped):
            if n not in allowed:
                problems.append(f"{line}  <- {n}")
    return problems


@pytest.mark.parametrize("seed", [1, 4, 7])
def test_outline_contains_no_facts_absent_from_profile(seed, tmp_path):
    folder = generate(seed, tmp_path / f"s{seed}")
    profile_path = ROOT / "examples/company_profile.yaml"
    profile = load_profile(profile_path)
    result = dissect(folder)
    gaps = assess_all(result.requirements, profile, TODAY)
    outline = build_outline("T", result.requirements, gaps, profile)
    tender_text = "\n".join(p.text for d in result.docs for p in d.pages)
    profile_text = yaml.safe_dump(profile.model_dump()) + profile_path.read_text(encoding="utf-8")
    assert (
        scan_for_invented_facts(outline, profile_text, tender_text, len(profile.past_contracts))
        == []
    )
    assert "[EVIDENCE NEEDED:" in outline


def test_fact_scanner_catches_an_invented_number():
    bad = "- We delivered 47 similar projects for the HSE."
    assert scan_for_invented_facts(bad, "name: x", "tender", 2)


# ---------------------------------------------------------------- XLSX + end-to-end


def test_compliance_matrix_xlsx(tmp_path, profile):
    reqs = [req("R1", threshold={"type": "certification", "name": "ISO 9001"}), req("R2")]
    gaps = assess_all(reqs, profile, TODAY)
    path = write_matrix(tmp_path / "m.xlsx", reqs, gaps, [("d.pdf", 2, "Tenderers must x.")])
    wb = load_workbook(path)
    ws = wb["Compliance matrix"]
    assert [c.value for c in ws[1]] == COLUMNS
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref.startswith("A1:L")
    assert len(ws.conditional_formatting) >= 1
    assert ws["I2"].value == "met" and ws["G2"].value == "d.pdf p.1"
    assert wb["Possible missed"].max_row == 2


def test_analyse_writes_bid_pack(tmp_path):
    folder = generate(1, tmp_path / "synth-001")
    profile = load_profile(ROOT / "examples/company_profile.yaml")
    a = analyse(folder, profile, Settings(), reports_root=tmp_path / "reports", today=TODAY)
    for name in ("report.html", "compliance_matrix.xlsx", "outline.md", "result.json"):
        assert (a.out_dir / name).exists()
    html = (a.out_dir / "report.html").read_text(encoding="utf-8")
    assert "Disclaimer" in html and "<svg" in html
    assert f'class="pill c-{a.decision.call}"' in html
    assert all(f"<strong>{r.req_id}</strong>" in html for r in a.result.requirements)
    assert a.fit is not None and a.decision.call in ("bid", "no_bid", "bid_with_conditions")

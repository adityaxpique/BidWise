from pathlib import Path

import pytest

from bidwise.dissect.anchor import anchor_quote, find_in_text, normalise, verify
from bidwise.dissect.extract import Candidate, extract_rules, rules_from_sentence, sentences
from bidwise.dissect.merge import merge
from bidwise.dissect.parse import heading_level, parse_folder
from bidwise.dissect.pipeline import anchor_candidates, dissect_docs
from bidwise.dissect.rules import extract_threshold, parse_datetime, parse_money
from bidwise.dissect.text import is_buyer_obligation, split_sentences
from bidwise.evaluate.vs_synthetic import score_pack, summarise
from bidwise.models import Anchor, Requirement
from bidwise.synth.tender_docs import generate


@pytest.fixture(scope="module")
def packs(tmp_path_factory) -> list[Path]:
    root = tmp_path_factory.mktemp("packs")
    return [generate(seed, root / f"synth-{seed:03d}") for seed in range(1, 11)]


# ---------------------------------------------------------------- anchoring


def test_normalise_maps_back_to_original_offsets():
    text = "Tenders  must\nbe   received by noon."
    norm, index = normalise(text)
    assert norm == "Tenders must be received by noon."
    start, end = find_in_text("must be received by", text)
    assert text[start:end] == "must\nbe   received by"
    assert index[0] == 0


def test_typographic_quotes_still_anchor():
    text = "The project manager must have 5 years’ experience."
    assert find_in_text("5 years' experience", text) is not None


def test_anchor_and_verify():
    pages = [(1, "Intro text."), (2, "Tenderers must hold ISO 9001 certification.")]
    a = anchor_quote("must hold ISO 9001", "doc.pdf", pages)
    assert a is not None and a.page == 2 and verify(a, pages[1][1])
    assert anchor_quote("must hold ISO 14001", "doc.pdf", pages) is None
    bad = Anchor(doc="doc.pdf", page=2, start=0, end=5, quote="nope!")
    assert not verify(bad, pages[1][1])


def test_unverifiable_quotes_are_dropped(packs):
    docs = parse_folder(packs[0])
    real = extract_rules(docs[0])[0]
    fake = Candidate(
        doc=docs[0].name,
        quote="Tenderers must own a yacht.",
        text="x",
        kind="pass_fail",
        category="other",
    )
    reqs, dropped = anchor_candidates([real, fake], docs)
    assert len(reqs) == 1 and dropped == [fake]
    result = dissect_docs(
        docs, extractor=lambda d: extract_rules(d) + ([fake] if d is docs[0] else [])
    )
    assert fake in result.dropped_unanchored
    assert all(
        verify(a, next(d for d in docs if d.name == a.doc).page(a.page).text)
        for r in result.requirements
        for a in r.anchors
    )


# ---------------------------------------------------------------- parsing


def test_parse_keeps_page_offsets_for_pdf_and_docx(packs):
    docs = parse_folder(packs[1])
    assert {d.path.suffix for d in docs} == {".pdf", ".docx"}
    for d in docs:
        for b in d.blocks:
            assert d.page(b.page).text[b.start : b.end] == b.text
    itt = docs[0]
    assert len(itt.pages) >= 2
    assert any(b.kind == "heading" and b.level == 2 for b in itt.blocks)
    assert any(b.section.startswith("3.") or "> 3." in b.section for b in itt.blocks)


def test_award_table_rows_have_headers(packs):
    award = next(d for d in parse_folder(packs[0]) if d.name.startswith("03"))
    rows = [b for b in award.blocks if b.kind == "table_row"]
    assert rows and "Weighting:" in rows[0].text_with_headers


def test_heading_detection():
    assert heading_level("3.2.1 Insurance Requirements") == 3
    assert heading_level("SELECTION CRITERIA") == 1
    assert heading_level("Tenderers must provide three references.") == 0


# ---------------------------------------------------------------- rules


def test_sentence_split_keeps_abbreviations_and_amounts():
    text = "Cover of €6,500,000 is required, e.g. for public liability. See No. 4 below. Turnover 1.5m."
    parts = [s.text for s in split_sentences(text)]
    assert parts[0] == "Cover of €6,500,000 is required, e.g. for public liability."
    assert len(parts) == 3


def test_buyer_obligations_are_not_requirements():
    assert is_buyer_obligation("The evaluation committee shall consist of at least three members.")
    assert is_buyer_obligation(
        "The Contracting Authority will notify all tenderers of the outcome."
    )
    assert not is_buyer_obligation("The successful tenderer must hold insurance.")
    assert not is_buyer_obligation("We expect the project manager to bring 5 years' experience.")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tenderers must demonstrate a minimum annual turnover of €1,500,000 in each of the last 3 financial years.",
         {"type": "min_turnover", "amount": 1_500_000, "currency": "EUR", "years": 3}),
        ("Public Liability insurance cover of not less than €6,500,000 is mandatory.",
         {"type": "insurance", "insurance_type": "public_liability", "amount": 6_500_000, "currency": "EUR"}),
        ("Tenderers must hold current ISO 27001 certification.", {"type": "certification", "name": "ISO 27001"}),
        ("Tenderers must provide at least 3 references for contracts of a similar nature delivered within the last 5 years.",
         {"type": "references", "count": 3, "within_years": 5}),
        ("The response to each award criterion must not exceed 15 A4 pages.", {"type": "page_limit", "pages": 15}),
    ],
)  # fmt: skip
def test_threshold_extraction(text, expected):
    from bidwise.dissect.rules import classify_category, classify_kind

    kind = classify_kind(text)
    assert extract_threshold(text, kind, classify_category(text, kind)) == expected


def test_money_and_dates():
    assert parse_money("cover of €2m") == 2_000_000
    assert parse_money("€13,000,000 minimum") == 13_000_000
    dt = parse_datetime("no later than 12:00 noon on 25 February 2027")
    assert (dt.year, dt.month, dt.day, dt.hour) == (2027, 2, 25, 12)


def test_rules_pass_fail_recall_on_synthetic_packs(packs):
    scores = [score_pack(dissect_docs(parse_folder(p)), p) for p in packs]
    summary = summarise(scores)
    assert summary["pass_fail_recall"] >= 0.9, summary
    assert summary["precision"] >= 0.9
    assert summary["recall_by_kind"]["award_criterion"] == 1.0


# ---------------------------------------------------------------- sweep and merge


def test_sweep_flags_a_buried_requirement_the_extractor_missed(packs):
    docs = parse_folder(packs[2])
    target = "Garda vett"

    def blind_extractor(doc):
        return [c for c in extract_rules(doc) if target not in c.quote]

    full = dissect_docs(docs)
    blind = dissect_docs(docs, extractor=blind_extractor)
    buried = [
        s for s in sentences(next(d for d in docs if d.name.startswith("02"))) if target in s.text
    ]
    if not buried or not rules_from_sentence(buried[0]):
        pytest.skip("this seed used held-out phrasing for the buried item")
    assert any(target in s.text for s in blind.sweep.possible_missed)
    assert blind.sweep.coverage < full.sweep.coverage
    assert any(
        "evaluation committee" in s.text.lower() or "contracting authority" in s.text.lower()
        for s in full.sweep.buyer_side
    )


def test_merge_deduplicates_across_documents():
    def req(doc, start, text="Tenderers must hold ISO 9001 certification."):
        return Requirement(
            req_id="", text=text, kind="pass_fail", category="certification",
            threshold={"type": "certification", "name": "ISO 9001"},
            anchors=[Anchor(doc=doc, page=1, start=start, end=start + 10, quote="x" * 10)],
        )  # fmt: skip

    merged, folded = merge(
        [
            req("a.pdf", 0),
            req("b.docx", 40, "Current ISO 9001 certification is required."),
            req("a.pdf", 0),
        ]
    )
    assert len(merged) == 1 and folded == 2
    assert {a.doc for a in merged[0].anchors} == {"a.pdf", "b.docx"}

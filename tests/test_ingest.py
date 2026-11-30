import json
from pathlib import Path

import pandas as pd

from bidwise.ingest import cro, etenders, fts, ted
from bidwise.ingest.common import resolve_columns
from bidwise.ingest.store import Store

FIX = Path(__file__).parent.parent / "fixtures"


def test_resolve_columns_tolerates_mangled_euro_sign():
    cols = ["Tender ID", "Sum of Awarded Value (�)", "contracting authority"]
    got = resolve_columns(
        cols,
        {"id": ["Tender ID"], "v": ["Sum of Awarded Value*"], "b": ["Contracting Authority"]},
    )
    assert got == {"id": "Tender ID", "v": cols[1], "b": "contracting authority"}


def test_etenders_fixture_parses_notices_and_awards():
    notices, awards = etenders.load(FIX / "etenders_sample.csv")
    assert 150 <= len(notices) <= 200
    assert all(n.source == "etenders" for n in notices)
    assert any(n.cpv_codes and n.cpv_codes[0].startswith("72") for n in notices)
    assert any(n.deadline is not None for n in notices)
    assert awards and all(not a.supplier_name.startswith(("|", " ")) for a in awards)
    # Galway City Council etc. should yield a county location
    assert any(n.location for n in notices)


def test_etenders_multi_supplier_rows_split_and_values_not_double_counted():
    df = pd.DataFrame(
        {
            "Tender ID": ["1", "2"],
            "Contracting Authority": ["Cork County Council", "HSE"],
            "Tender/Contract Name": ["Framework", "Single"],
            "Awarded Suppliers": ["| A Ltd | B Ltd", " C Ltd"],
            "Sum of Awarded Value (€)": ["1000", "500"],
            "Sum of No of Awarded SMEs": ["2", "1"],
        }
    )
    notices, awards = etenders.parse_frame(df)
    by = {a.supplier_name: a for a in awards}
    assert set(by) == {"A Ltd", "B Ltd", "C Ltd"}
    assert by["A Ltd"].value is None and by["C Ltd"].value == 500
    assert notices[0].location == "Cork"


def test_etenders_ingest_is_idempotent():
    store = Store(":memory:")
    notices, awards = etenders.load(FIX / "etenders_sample.csv")
    for _ in range(2):
        store.upsert_notices(notices)
        store.upsert_awards(awards, "etenders")
    assert store.count("notices") == len(notices)
    assert store.count("awards") == len(awards)


def test_cro_fixture_loads_into_store():
    store = Store(":memory:")
    n = cro.load_companies(FIX / "cro_companies_sample.csv", store, chunksize=100)
    assert n == 500 and store.count("companies") == 500
    company = next(store.iter_companies())
    assert company.name and company.company_num


def test_cro_financial_filings(tmp_path):
    path = tmp_path / "fin.csv"
    path.write_text(
        "file_name,company_num,company_name,submissions_accounts_to_date\n"
        "a.pdf,42,ACME LIMITED,2024-04-30T00:00:00\n",
        encoding="utf-8",
    )
    store = Store(":memory:")
    assert cro.load_financial_filings(path, store) == 1


def test_ted_award_criteria_from_text_weights():
    notice, awards = ted.parse_notice((FIX / "ted/534590-2026.xml").read_bytes(), "534590-2026")
    award = [c for c in notice.criteria if c.kind == "award"]
    assert {(c.type, c.weight) for c in award} == {("quality", 60.0), ("price", 40.0)}
    assert notice.cpv_codes[0] == "45210000"
    assert notice.estimated_value == 39_000_000
    assert awards and awards[0].supplier_name == "John Sisk and Son (Holdings) Ltd"
    assert awards[0].supplier_id_raw == "241278" and awards[0].value == 38_415_300
    assert awards[0].is_sme is False


def test_ted_numeric_weight_parameter():
    notice, _ = ted.parse_notice((FIX / "ted/755875-2026.xml").read_bytes(), "755875-2026")
    weights = [c.weight for c in notice.criteria if c.kind == "award"]
    assert weights and all(w == 100.0 for w in weights)
    assert len(notice.lots) >= 2


def test_ted_selection_criteria_and_deadline():
    notice, awards = ted.parse_notice((FIX / "ted/533550-2026.xml").read_bytes(), "533550-2026")
    sel = [c for c in notice.criteria if c.kind == "selection"]
    assert sel and sel[0].type == "slc-abil-staff-qual"
    assert notice.deadline is not None and notice.deadline.hour == 17
    assert notice.documents and "etenders" in notice.documents[0]
    assert awards == []


def test_ted_weight_regex():
    assert ted.weight_from_text("Price at 40%") == 40.0
    assert ted.weight_from_text("Quality 55 per cent") == 55.0
    assert ted.weight_from_text("no weight") is None


def test_fts_fixture_parses():
    package = json.loads((FIX / "fts_releases_sample.json").read_text(encoding="utf-8"))
    notices, _ = fts.parse_package(package)
    assert len(notices) == 3
    assert all(n.source == "fts" and n.notice_id.startswith("ocds-") for n in notices)
    assert any(n.deadline for n in notices)


def test_fts_attachment_discovery():
    release = {
        "ocid": "ocds-x-1",
        "tender": {
            "title": "T",
            "documents": [
                {"id": "1", "url": "https://buyer.example/docs/ITT.pdf"},
                {"id": "2", "documentType": "technicalSelectionCriteria"},
            ],
            "lots": [{"id": "1", "documents": [{"url": "https://buyer.example/spec.docx"}]}],
        },
    }
    notice, _ = fts.parse_release(release)
    assert notice.documents == [
        "https://buyer.example/docs/ITT.pdf",
        "https://buyer.example/spec.docx",
    ]
    assert fts.is_document_url(notice.documents[0])
    assert not fts.is_document_url("https://buyer.example/portal")

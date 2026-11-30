"""eTenders open-data CSV → Notice and Award rows. Schema documented in docs/data-sources.md."""

from __future__ import annotations

import re
from datetime import datetime, time
from pathlib import Path

import pandas as pd

from bidwise.http import PoliteClient
from bidwise.ingest.common import (
    clean,
    county_in,
    read_csv_any,
    resolve_columns,
    split_cpv,
    stable_id,
    to_date,
    to_float,
)
from bidwise.models import Award, Notice

CKAN_PACKAGE = (
    "https://data.gov.ie/api/3/action/package_show?id=contract-notices-published-on-etenders"
)
FALLBACK_URL = (
    "https://assets.gov.ie/static/documents/edf2df28/Public_Procurement_Opendata_Dataset.csv"
)

ALIASES: dict[str, list[str]] = {
    "tender_id": ["Tender ID", "TenderID"],
    "buyer": ["Contracting Authority"],
    "client": ["Name of Client Contracting Authority"],
    "title": ["Tender/Contract Name", "Tender Name", "Contract Name"],
    "published": ["Notice Published Date / Contract Created Date", "Notice Published Date*"],
    "main_cpv": ["Main Cpv Code"],
    "extra_cpv": ["Additional CPV Codes on CFT", "Additional CPV Codes*"],
    "contract_type": ["Contract Type"],
    "procedure": ["Procedure"],
    "deadline": ["Tender Submission Deadline"],
    "evaluation": ["Evaluation Type"],
    "estimated_value": ["Sum of Notice Estimated Value*", "Notice Estimated Value*"],
    "duration_months": ["Sum of Contract Duration (Months)*"],
    "cancelled": ["Cancelled Date"],
    "award_published": ["Award Published"],
    "awarded_value": ["Sum of Awarded Value*", "Awarded Value*"],
    "bids": ["Sum of No of Bids Received"],
    "sme_bids": ["Sum of No of SMEs Bids Received"],
    "suppliers": ["Awarded Suppliers"],
    "awarded_smes": ["Sum of No of Awarded SMEs"],
    "ted_link": ["TED Notice Link"],
    "ted_can_link": ["TED CAN Link"],
    "source_feed": ["Source"],
    "spend_category": ["Spend Category"],
}


def discover_download_url(client: PoliteClient) -> str:
    """The CSV URL changes between releases; read it from the CKAN package metadata."""
    try:
        meta = client.get_json(CKAN_PACKAGE, refresh=True)
        for res in meta["result"]["resources"]:
            if str(res.get("format", "")).lower().strip(".") == "csv" and res.get("url"):
                return res["url"]
    except (RuntimeError, KeyError, ValueError):
        pass
    return FALLBACK_URL


def download(client: PoliteClient, dest_dir: Path = Path("data/raw/etenders")) -> Path:
    url = discover_download_url(client)
    return client.download(url, dest_dir / Path(url).name)


def split_suppliers(cell: str | None) -> list[str]:
    """`| A Ltd | B Ltd` → ['A Ltd', 'B Ltd'] (the CSV's own list delimiter)."""
    return [p.strip() for p in (cell or "").split("|") if p.strip()]


def _ted_id(link: str | None) -> str | None:
    m = re.search(r"(\d{5,8}-\d{4})", link or "")
    return m.group(1) if m else None


def _deadline(v: str | None) -> datetime | None:
    d = to_date(v)
    return datetime.combine(d, time(23, 59)) if d else None


def _notice_id(row: dict, col: dict[str, str | None]) -> str:
    tid = clean(row.get(col["tender_id"])) if col["tender_id"] else None
    if tid:
        return tid
    return stable_id(row.get(col["source_feed"]), row.get(col["title"]), row.get(col["published"]))


def parse_frame(df: pd.DataFrame) -> tuple[list[Notice], list[Award]]:
    col = resolve_columns(list(df.columns), ALIASES)
    get = lambda row, f: clean(row.get(col[f])) if col[f] else None  # noqa: E731
    notices: dict[str, Notice] = {}
    supplier_rows: dict[str, list[tuple[str, float | None, dict]]] = {}
    for row in df.to_dict(orient="records"):
        nid = _notice_id(row, col)
        buyer = get(row, "buyer")
        if nid not in notices:
            notices[nid] = Notice(
                notice_id=nid,
                source="etenders",
                title=get(row, "title") or "",
                buyer=buyer,
                buyer_type=None,
                cpv_codes=split_cpv(get(row, "main_cpv"), get(row, "extra_cpv")),
                procedure=get(row, "procedure"),
                estimated_value=to_float(get(row, "estimated_value")),
                currency="EUR",
                published=to_date(get(row, "published")),
                deadline=_deadline(get(row, "deadline")),
                location=county_in(buyer) or county_in(get(row, "client")),
                url=get(row, "ted_link"),
                raw={k: v for k, v in row.items() if clean(v) is not None},
            )
        for name in split_suppliers(get(row, "suppliers")):
            supplier_rows.setdefault(nid, []).append(
                (name, to_float(get(row, "awarded_value")), row)
            )

    awards: list[Award] = []
    for nid, rows in supplier_rows.items():
        notice = notices[nid]
        names = list(dict.fromkeys(name for name, _, _ in rows))
        shared = len(names) > 1  # framework/multi-supplier: the value is a shared total
        for name, value, row in rows:
            awarded_smes = to_float(get(row, "awarded_smes"))
            awards.append(
                Award(
                    notice_id=nid,
                    supplier_name=name,
                    value=None if shared or not value else value,
                    currency="EUR",
                    award_date=to_date(get(row, "award_published")),
                    buyer=notice.buyer,
                    cpv_codes=notice.cpv_codes,
                    is_sme=(awarded_smes or 0) > 0
                    if not shared and awarded_smes is not None
                    else None,
                )
            )
    # dedupe identical (notice, supplier) pairs that came from repeated rows
    unique = {(a.notice_id, a.supplier_name): a for a in awards}
    return list(notices.values()), list(unique.values())


def load(path: Path) -> tuple[list[Notice], list[Award]]:
    return parse_frame(read_csv_any(path))


def ted_link_ids(notices: list[Notice]) -> dict[str, str]:
    """eTenders notice_id → TED publication number, when the CSV links to TED."""
    return {n.notice_id: tid for n in notices if (tid := _ted_id(n.url))}

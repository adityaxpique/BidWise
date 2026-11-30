"""CRO register (companies.csv.zip) and financial-statement filings → Company rows."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pandas as pd

from bidwise.http import PoliteClient
from bidwise.ingest.common import clean, resolve_columns, to_date
from bidwise.ingest.store import Store
from bidwise.models import Company

CKAN = "https://opendata.cro.ie/api/3/action/package_show?id={name}"

ALIASES: dict[str, list[str]] = {
    "company_num": ["company_num", "Company Number", "company_number"],
    "name": ["company_name", "Company Name"],
    "status": ["company_status", "Company Status"],
    "type": ["company_type", "Company Type"],
    "incorporated": ["company_reg_date", "Registration Date", "incorporation_date"],
    "addr1": ["company_address_1"],
    "addr2": ["company_address_2"],
    "addr3": ["company_address_3"],
    "addr4": ["company_address_4"],
    "eircode": ["eircode"],
    "last_accounts": ["last_accounts_date"],
    "nace": ["nace_v2_code"],
}

FIN_ALIASES: dict[str, list[str]] = {
    "company_num": ["company_num"],
    "accounts_to": ["submissions_accounts_to_date", "accounts_to_date"],
}


def resource_urls(client: PoliteClient, package: str) -> list[str]:
    meta = client.get_json(CKAN.format(name=package), refresh=True)
    return [r["url"] for r in meta["result"]["resources"] if r.get("url")]


def download(client: PoliteClient, dest_dir: Path = Path("data/raw/cro")) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = {}
    for package in ("companies", "financial-statements"):
        out[package] = [
            client.download(url, dest_dir / Path(url).name)
            for url in resource_urls(client, package)
        ]
    return out


def _address(row: dict, col: dict[str, str | None]) -> str | None:
    parts = [
        clean(row.get(col[k])) for k in ("addr1", "addr2", "addr3", "addr4", "eircode") if col[k]
    ]
    return ", ".join(p for p in parts if p) or None


def parse_frame(df: pd.DataFrame) -> Iterator[Company]:
    col = resolve_columns(list(df.columns), ALIASES)
    for row in df.to_dict(orient="records"):
        num = clean(row.get(col["company_num"]))
        name = clean(row.get(col["name"]))
        if not num or not name:
            continue
        yield Company(
            company_num=num,
            name=name,
            status=clean(row.get(col["status"])) if col["status"] else None,
            type=clean(row.get(col["type"])) if col["type"] else None,
            incorporated=to_date(row.get(col["incorporated"])) if col["incorporated"] else None,
            address=_address(row, col),
        )


def load_companies(
    path: Path, store: Store, name_norm=None, chunksize: int = 50_000, limit: int | None = None
) -> int:
    """Stream the register into SQLite in chunks (the full file is ~200 MB)."""
    total = 0
    reader = pd.read_csv(path, dtype=str, chunksize=chunksize, encoding="utf-8", nrows=limit)
    for chunk in reader:
        total += store.upsert_companies(parse_frame(chunk), name_norm=name_norm)
    return total


def load_financial_filings(path: Path, store: Store) -> int:
    """Record which years each company filed accounts for (the CSVs carry no figures)."""
    df = pd.read_csv(path, dtype=str, encoding="utf-8")
    col = resolve_columns(list(df.columns), FIN_ALIASES)
    rows = []
    for row in df.to_dict(orient="records"):
        num = clean(row.get(col["company_num"]))
        d = to_date(row.get(col["accounts_to"]))
        if num and d:
            rows.append((num, d.year, "accounts_filed", 1.0))
    return store.upsert_financials(rows)

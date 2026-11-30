"""Build the small committed fixtures from raw downloads in data/raw/ (gitignored).

Usage: uv run python scripts/make_fixtures.py

Inputs (fetched during M2 data discovery, see docs/data-sources.md):
  data/raw/etenders/etenders.csv        eTenders open data CSV (cp1252)
  data/raw/cro/unz/companies.csv        CRO companies register
  data/raw/ted/*.xml                    TED eForms notices
  data/raw/fts/page0.json               UK Find a Tender OCDS release package
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
from tributary import normalise

RAW = Path("data/raw")
OUT = Path("fixtures")
TODAY = pd.Timestamp("2026-11-30")
TED_IDS = ["533550-2026", "534590-2026", "533686-2026", "755875-2026", "534689-2026"]


def norm(name: str) -> str:
    parsed = normalise.org_name(name)
    return parsed.registered if parsed else ""


def etenders_sample() -> pd.DataFrame:
    df = pd.read_csv(RAW / "etenders/etenders.csv", encoding="cp1252", dtype=str)
    deadline = pd.to_datetime(df["Tender Submission Deadline"], format="%d/%m/%Y", errors="coerce")
    cpv = df["Main Cpv Code"].fillna("") + ";" + df["Additional CPV Codes on CFT"].fillna("")
    it = cpv.str.contains(r"(?:^|;)72\d{6}|(?:^|;)48\d{6}", regex=True)
    awarded = df["Awarded Suppliers"].notna()
    multi = df["Awarded Suppliers"].fillna("").str.contains(r"\|.*\|", regex=True)
    jv = df["Awarded Suppliers"].fillna("").str.contains("JV|onsortium|t/a|T/A", regex=True)
    open_ = deadline >= TODAY
    parts = [
        df[open_ & it].head(40),
        df[open_ & ~it].sample(min(20, int((open_ & ~it).sum())), random_state=1),
        df[awarded & it].sample(50, random_state=2),
        df[awarded & multi].sample(10, random_state=3),
        df[awarded & jv].sample(10, random_state=4),
        df[awarded].sample(50, random_state=5),
        df.sample(40, random_state=6),
    ]
    sample = pd.concat(parts).drop_duplicates().head(200)
    return sample


def cro_sample(suppliers: list[str]) -> pd.DataFrame:
    cro = pd.read_csv(RAW / "cro/unz/companies.csv", dtype=str, encoding="utf-8")
    cro["_norm"] = cro["company_name"].map(norm)
    wanted = {norm(s) for s in suppliers if s}
    wanted.discard("")
    first_tokens = {w.split()[0] for w in wanted if w}
    exact = cro[cro["_norm"].isin(wanted)]
    exact = exact.sort_values("company_status").drop_duplicates("_norm").head(220)
    near = cro[
        ~cro.index.isin(exact.index) & cro["_norm"].str.split().str[0].isin(first_tokens)
    ].sample(130, random_state=7)
    rest = cro[~cro.index.isin(exact.index) & ~cro.index.isin(near.index)].sample(
        500 - len(exact) - len(near), random_state=8
    )
    return pd.concat([exact, near, rest]).drop(columns="_norm")


def split_suppliers(cell: str) -> list[str]:
    return [p.strip() for p in str(cell).split("|") if p.strip()]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    et = etenders_sample()
    et.to_csv(OUT / "etenders_sample.csv", index=False, encoding="cp1252")
    suppliers = [s for cell in et["Awarded Suppliers"].dropna() for s in split_suppliers(cell)]
    cro_sample(suppliers).to_csv(OUT / "cro_companies_sample.csv", index=False, encoding="utf-8")

    ted_dir = OUT / "ted"
    ted_dir.mkdir(exist_ok=True)
    for pid in TED_IDS:
        shutil.copy(RAW / "ted" / f"{pid}.xml", ted_dir / f"{pid}.xml")

    package = json.loads((RAW / "fts/page0.json").read_text(encoding="utf-8"))
    package["releases"] = package["releases"][:3]
    package.pop("links", None)
    (OUT / "fts_releases_sample.json").write_text(
        json.dumps(package, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(f"eTenders rows: {len(et)}; suppliers: {len(suppliers)}")


if __name__ == "__main__":
    main()

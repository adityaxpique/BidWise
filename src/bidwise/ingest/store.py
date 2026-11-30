"""SQLite store for notices, criteria, awards and companies. All writes are upserts."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

from bidwise.models import Award, Company, Criterion, Notice

DEFAULT_DB = Path("data/bidwise.sqlite")

SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    source TEXT NOT NULL,
    notice_id TEXT NOT NULL,
    title TEXT,
    buyer TEXT,
    buyer_type TEXT,
    cpv_codes TEXT,
    procedure TEXT,
    estimated_value REAL,
    currency TEXT,
    published TEXT,
    deadline TEXT,
    lots TEXT,
    location TEXT,
    url TEXT,
    description TEXT,
    documents TEXT,
    raw TEXT,
    PRIMARY KEY (source, notice_id)
);
CREATE INDEX IF NOT EXISTS idx_notices_deadline ON notices(deadline);
CREATE TABLE IF NOT EXISTS criteria (
    source TEXT NOT NULL,
    notice_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    kind TEXT,
    type TEXT,
    name TEXT,
    description TEXT,
    weight REAL,
    lot TEXT,
    PRIMARY KEY (source, notice_id, idx)
);
CREATE TABLE IF NOT EXISTS awards (
    source TEXT NOT NULL,
    notice_id TEXT NOT NULL,
    lot TEXT NOT NULL DEFAULT '',
    supplier_name TEXT NOT NULL,
    supplier_id_raw TEXT,
    value REAL,
    currency TEXT,
    award_date TEXT,
    buyer TEXT,
    cpv_codes TEXT,
    is_sme INTEGER,
    PRIMARY KEY (source, notice_id, lot, supplier_name)
);
CREATE INDEX IF NOT EXISTS idx_awards_buyer ON awards(buyer);
CREATE TABLE IF NOT EXISTS companies (
    company_num TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_norm TEXT,
    status TEXT,
    type TEXT,
    incorporated TEXT,
    address TEXT
);
CREATE INDEX IF NOT EXISTS idx_companies_name_norm ON companies(name_norm);
CREATE TABLE IF NOT EXISTS financials (
    company_num TEXT NOT NULL,
    year INTEGER NOT NULL,
    metric TEXT NOT NULL,
    value REAL,
    PRIMARY KEY (company_num, year, metric)
);
"""


def _iso(v: date | datetime | None) -> str | None:
    return v.isoformat() if v else None


def _parse_date(v: str | None) -> date | None:
    return date.fromisoformat(v[:10]) if v else None


def _parse_dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------ notices

    def upsert_notices(self, notices: Iterable[Notice]) -> int:
        n = 0
        for nt in notices:
            self.db.execute(
                "INSERT OR REPLACE INTO notices VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    nt.source,
                    nt.notice_id,
                    nt.title,
                    nt.buyer,
                    nt.buyer_type,
                    json.dumps(nt.cpv_codes),
                    nt.procedure,
                    nt.estimated_value,
                    nt.currency,
                    _iso(nt.published),
                    _iso(nt.deadline),
                    json.dumps(nt.lots),
                    nt.location,
                    nt.url,
                    nt.description,
                    json.dumps(nt.documents),
                    json.dumps(nt.raw, default=str),
                ),
            )
            self.db.execute(
                "DELETE FROM criteria WHERE source = ? AND notice_id = ?", (nt.source, nt.notice_id)
            )
            for i, c in enumerate(nt.criteria):
                self.db.execute(
                    "INSERT INTO criteria VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        nt.source,
                        nt.notice_id,
                        i,
                        c.kind,
                        c.type,
                        c.name,
                        c.description,
                        c.weight,
                        c.lot,
                    ),
                )
            n += 1
        self.db.commit()
        return n

    def _row_to_notice(self, r: sqlite3.Row) -> Notice:
        crit = self.db.execute(
            "SELECT * FROM criteria WHERE source = ? AND notice_id = ? ORDER BY idx",
            (r["source"], r["notice_id"]),
        ).fetchall()
        return Notice(
            notice_id=r["notice_id"],
            source=r["source"],
            title=r["title"] or "",
            buyer=r["buyer"],
            buyer_type=r["buyer_type"],
            cpv_codes=json.loads(r["cpv_codes"] or "[]"),
            procedure=r["procedure"],
            estimated_value=r["estimated_value"],
            currency=r["currency"],
            published=_parse_date(r["published"]),
            deadline=_parse_dt(r["deadline"]),
            lots=json.loads(r["lots"] or "[]"),
            location=r["location"],
            url=r["url"],
            description=r["description"],
            documents=json.loads(r["documents"] or "[]"),
            criteria=[
                Criterion(
                    kind=c["kind"],
                    type=c["type"],
                    name=c["name"],
                    description=c["description"],
                    weight=c["weight"],
                    lot=c["lot"],
                )
                for c in crit
            ],
            raw=json.loads(r["raw"] or "{}"),
        )

    def notices(self, source: str | None = None) -> list[Notice]:
        sql, args = "SELECT * FROM notices", ()
        if source:
            sql, args = sql + " WHERE source = ?", (source,)
        return [self._row_to_notice(r) for r in self.db.execute(sql, args).fetchall()]

    def get_notice(self, notice_id: str) -> Notice | None:
        r = self.db.execute("SELECT * FROM notices WHERE notice_id = ?", (notice_id,)).fetchone()
        return self._row_to_notice(r) if r else None

    # ------------------------------------------------------------ awards

    def upsert_awards(self, awards: Iterable[Award], source: str) -> int:
        n = 0
        for a in awards:
            self.db.execute(
                "INSERT OR REPLACE INTO awards VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    source,
                    a.notice_id,
                    a.lot or "",
                    a.supplier_name,
                    a.supplier_id_raw,
                    a.value,
                    a.currency,
                    _iso(a.award_date),
                    a.buyer,
                    json.dumps(a.cpv_codes),
                    None if a.is_sme is None else int(a.is_sme),
                ),
            )
            n += 1
        self.db.commit()
        return n

    def awards(self) -> list[Award]:
        rows = self.db.execute("SELECT * FROM awards").fetchall()
        return [
            Award(
                notice_id=r["notice_id"],
                lot=r["lot"] or None,
                supplier_name=r["supplier_name"],
                supplier_id_raw=r["supplier_id_raw"],
                value=r["value"],
                currency=r["currency"],
                award_date=_parse_date(r["award_date"]),
                buyer=r["buyer"],
                cpv_codes=json.loads(r["cpv_codes"] or "[]"),
                is_sme=None if r["is_sme"] is None else bool(r["is_sme"]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------ companies

    def upsert_companies(self, companies: Iterable[Company], name_norm: Any = None) -> int:
        n = 0
        for c in companies:
            norm = name_norm(c.name) if name_norm else c.name.lower()
            self.db.execute(
                "INSERT OR REPLACE INTO companies VALUES (?,?,?,?,?,?,?)",
                (c.company_num, c.name, norm, c.status, c.type, _iso(c.incorporated), c.address),
            )
            for year, metrics in c.financials.items():
                for metric, value in metrics.items():
                    self.db.execute(
                        "INSERT OR REPLACE INTO financials VALUES (?,?,?,?)",
                        (c.company_num, year, metric, value),
                    )
            n += 1
        self.db.commit()
        return n

    def upsert_financials(self, rows: Iterable[tuple[str, int, str, float]]) -> int:
        rows = list(rows)
        self.db.executemany("INSERT OR REPLACE INTO financials VALUES (?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def iter_companies(self) -> Iterator[Company]:
        for r in self.db.execute("SELECT * FROM companies"):
            yield Company(
                company_num=r["company_num"],
                name=r["name"],
                status=r["status"],
                type=r["type"],
                incorporated=_parse_date(r["incorporated"]),
                address=r["address"],
            )

    def get_company(self, company_num: str) -> Company | None:
        r = self.db.execute(
            "SELECT * FROM companies WHERE company_num = ?", (str(company_num),)
        ).fetchone()
        if r is None:
            return None
        fin: dict[int, dict[str, float]] = {}
        for f in self.db.execute(
            "SELECT year, metric, value FROM financials WHERE company_num = ?", (str(company_num),)
        ):
            fin.setdefault(f["year"], {})[f["metric"]] = f["value"]
        return Company(
            company_num=r["company_num"],
            name=r["name"],
            status=r["status"],
            type=r["type"],
            incorporated=_parse_date(r["incorporated"]),
            address=r["address"],
            financials=fin,
        )

    def count(self, table: str) -> int:
        assert table in {"notices", "criteria", "awards", "companies", "financials"}
        return self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

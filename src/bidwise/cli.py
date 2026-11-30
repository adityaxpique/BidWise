"""Bidwise command-line interface."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import typer
from rich.console import Console

from bidwise.ingest.store import DEFAULT_DB, Store

app = typer.Typer(help="Bidwise: Irish public tender intelligence for SMEs.", no_args_is_help=True)
ingest_app = typer.Typer(help="Load open data into the local SQLite store.", no_args_is_help=True)
app.add_typer(ingest_app, name="ingest")
console = Console()

DB_OPTION = typer.Option(DEFAULT_DB, "--db", help="SQLite database path.")


def _client():
    from bidwise.http import PoliteClient

    return PoliteClient()


def _since(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


# ---------------------------------------------------------------- ingest


@ingest_app.command("etenders")
def ingest_etenders(
    file: Path | None = typer.Option(None, help="Local CSV (skips download)."),
    db: Path = DB_OPTION,
) -> None:
    """eTenders open-data CSV (notices + awards). Downloads the current release if no --file."""
    from bidwise.ingest import etenders

    path = file or etenders.download(_client())
    notices, awards = etenders.load(path)
    store = Store(db)
    store.upsert_notices(notices)
    store.upsert_awards(awards, "etenders")
    console.print(f"eTenders: {len(notices)} notices, {len(awards)} awards from {path}")


@ingest_app.command("cro")
def ingest_cro(
    file: Path | None = typer.Option(None, help="Local companies CSV or .zip (skips download)."),
    financials: list[Path] = typer.Option([], help="Local financial-statement CSVs."),
    limit: int | None = typer.Option(None, help="Only load the first N companies."),
    db: Path = DB_OPTION,
) -> None:
    """CRO companies register (+ financial-statement filing years)."""
    from bidwise.ingest import cro
    from bidwise.matching import org_key

    if file is None:
        downloaded = cro.download(_client())
        file = downloaded["companies"][0]
        financials = financials or downloaded["financial-statements"]
    store = Store(db)
    n = cro.load_companies(file, store, name_norm=org_key, limit=limit)
    f = sum(cro.load_financial_filings(p, store) for p in financials)
    console.print(f"CRO: {n} companies, {f} filing rows")


@ingest_app.command("ted")
def ingest_ted(
    country: str = typer.Option("IRL"),
    since: str | None = typer.Option(None, help="YYYY-MM-DD"),
    limit: int = typer.Option(100),
    xml_dir: Path | None = typer.Option(None, help="Parse local eForms XML files instead."),
    db: Path = DB_OPTION,
) -> None:
    """TED eForms notices (incl. award and selection criteria, award results)."""
    from bidwise.ingest import ted

    store = Store(db)
    if xml_dir:
        notices, awards = ted.load_dir(xml_dir)
    else:
        client = _client()
        notices, awards = [], []
        for pid in ted.search(client, country=country, since=_since(since), limit=limit):
            n, a = ted.parse_notice(ted.fetch_xml(client, pid), pid)
            notices.append(n)
            awards += a
    store.upsert_notices(notices)
    store.upsert_awards(awards, "ted")
    n_crit = sum(len(n.criteria) for n in notices)
    console.print(f"TED: {len(notices)} notices, {n_crit} criteria, {len(awards)} awards")


@ingest_app.command("fts")
def ingest_fts(
    since: str | None = typer.Option(None, help="YYYY-MM-DD"),
    limit: int = typer.Option(100),
    file: Path | None = typer.Option(None, help="Local OCDS release package JSON."),
    db: Path = DB_OPTION,
) -> None:
    """UK Find a Tender OCDS releases (records attachment URLs for fetch-docs)."""
    from bidwise.ingest import fts

    if file:
        notices, awards = fts.parse_package(json.loads(file.read_text(encoding="utf-8")))
    else:
        releases = fts.fetch_releases(_client(), since=_since(since), limit=limit)
        notices, awards = fts.parse_package({"releases": releases})
    store = Store(db)
    store.upsert_notices(notices)
    store.upsert_awards(awards, "fts")
    with_docs = sum(1 for n in notices if n.documents)
    console.print(
        f"FTS: {len(notices)} notices ({with_docs} with attachments), {len(awards)} awards"
    )


@app.command("fetch-docs")
def fetch_docs(notice_id: str, db: Path = DB_OPTION) -> None:
    """Download a notice's attachments into data/docs/<notice_id>/ (gitignored)."""
    from bidwise.ingest import fts

    notice = Store(db).get_notice(notice_id)
    if notice is None:
        raise typer.BadParameter(f"unknown notice {notice_id}")
    if not notice.documents:
        console.print("No attachment URLs recorded for this notice.")
        raise typer.Exit(1)
    paths = fts.download_documents(_client(), notice)
    console.print(f"Downloaded {len(paths)} file(s) to data/docs/{notice_id}/")


if __name__ == "__main__":
    app()

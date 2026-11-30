"""Bidwise command-line interface."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import typer
from rich.console import Console

from bidwise.ingest.store import DEFAULT_DB, Store

app = typer.Typer(help="Bidwise: Irish public tender intelligence for SMEs.", no_args_is_help=True)
ingest_app = typer.Typer(help="Load open data into the local SQLite store.", no_args_is_help=True)
app.add_typer(ingest_app, name="ingest")
synth_app = typer.Typer(help="Generate synthetic test data.", no_args_is_help=True)
app.add_typer(synth_app, name="synth")
console = Console(width=None if sys.stdout.isatty() else 160)

for _stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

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


# ---------------------------------------------------------------- init + discover

EXAMPLE_PROFILE = Path(__file__).resolve().parents[2] / "examples" / "company_profile.yaml"


@app.command()
def init(force: bool = typer.Option(False, help="Overwrite existing files.")) -> None:
    """Scaffold bidwise.yaml (settings) and company_profile.yaml (edit this for your firm)."""
    from bidwise.config import DEFAULT_CONFIG_PATH, default_yaml

    for path, content in [
        (DEFAULT_CONFIG_PATH, default_yaml()),
        (Path("company_profile.yaml"), _example_profile_text()),
    ]:
        if path.exists() and not force:
            console.print(f"[yellow]exists, skipped:[/] {path}")
            continue
        path.write_text(content, encoding="utf-8")
        console.print(f"[green]wrote[/] {path}")
    for folder in ("data/manual", "reports", "labels/gold"):
        Path(folder).mkdir(parents=True, exist_ok=True)


def _example_profile_text() -> str:
    if EXAMPLE_PROFILE.exists():
        return EXAMPLE_PROFILE.read_text(encoding="utf-8")
    return "name: Your Company Ltd\ncpv_interests: []\nkeywords: []\n"


@app.command()
def discover(
    profile: Path = typer.Option(..., help="company_profile.yaml"),
    open_only: bool = typer.Option(False, "--open-only", help="Only notices still open."),
    top: int = typer.Option(20),
    today: str | None = typer.Option(None, help="Override today's date (YYYY-MM-DD)."),
    out: Path = typer.Option(Path("reports/discover.html")),
    db: Path = DB_OPTION,
) -> None:
    """Rank notices against your profile with an explainable fit score."""
    from rich.table import Table

    from bidwise.config import load_settings
    from bidwise.discover.fit import is_open, score_notices
    from bidwise.profile.company import load_profile
    from bidwise.report.html import render

    prof = load_profile(profile)
    settings = load_settings()
    store = Store(db)
    day = _since(today) or date.today()
    notices = store.notices()
    if open_only:
        notices = [n for n in notices if is_open(n, day)]
    results = score_notices(notices, prof, settings, awards=store.awards(), today=day)[:top]

    table = Table(title=f"Top {len(results)} notices for {prof.name}", show_lines=False)
    table.add_column("#", justify="right")
    table.add_column("Fit", justify="right", style="bold")
    table.add_column("Title", max_width=48, overflow="ellipsis", no_wrap=True)
    table.add_column("Buyer", max_width=24, overflow="ellipsis", no_wrap=True)
    table.add_column("Deadline", no_wrap=True)
    for col in ("CPV", "KW", "Val", "Reg", "DL", "Buy"):
        table.add_column(col, justify="right", no_wrap=True)
    for i, r in enumerate(results, 1):
        comps = [f"{c.score:.2f}" for c in r.components]
        table.add_row(
            str(i),
            f"{r.total:.0f}",
            ("! " if r.flags else "") + r.notice.title,
            r.notice.buyer or "",
            r.notice.deadline.strftime("%Y-%m-%d") if r.notice.deadline else "-",
            *comps,
        )
    console.print(table)
    weights = list(settings.fit_weights.model_dump().items())
    render(
        "discover.html",
        out,
        results=results,
        profile=prof,
        today=day,
        open_only=open_only,
        weights=weights,
    )
    console.print(f"Report: {out}")


@app.command()
def analyse(
    tender_folder: Path = typer.Argument(..., help="Folder with the tender's PDF/DOCX files."),
    profile: Path = typer.Option(..., help="company_profile.yaml"),
    mode: str = typer.Option("rules", help="rules | llm"),
    today: str | None = typer.Option(None, help="Override today's date (YYYY-MM-DD)."),
    reports: Path = typer.Option(Path("reports"), help="Output root."),
    db: Path = DB_OPTION,
) -> None:
    """Extract every requirement, check it against your profile, and write the bid pack."""
    from bidwise.analyse import analyse as run
    from bidwise.config import load_settings
    from bidwise.profile.company import load_profile

    if mode not in ("rules", "llm"):
        raise typer.BadParameter("mode must be rules or llm")
    settings = load_settings()
    store = Store(db) if db.exists() else None
    a = run(tender_folder, load_profile(profile), settings, mode=mode, store=store,
            reports_root=reports, today=_since(today))  # fmt: skip
    s = a.result.stats
    colour = {"bid": "green", "no_bid": "red", "bid_with_conditions": "yellow"}[a.decision.call]
    console.print(f"[bold {colour}]{a.decision.call.upper()}[/]  {a.title}")
    for line in a.decision.rationale:
        console.print(f"  - {line}")
    console.print(
        f"{s['requirements']} requirements ({s.get('kind_pass_fail', 0)} pass/fail), "
        f"coverage {s['coverage']:.0%}, {s['possible_missed']} possibly missed, "
        f"{s['dropped_unanchored']} unanchored dropped"
    )
    console.print(f"Wrote {a.out_dir}/report.html, compliance_matrix.xlsx, outline.md")


@app.command()
def report(
    tender_id: str,
    open_: bool = typer.Option(False, "--open", help="Open in the browser."),
    reports: Path = typer.Option(Path("reports")),
) -> None:
    """Re-render reports/<tender-id>/report.html from its saved result.json."""
    import webbrowser

    from bidwise.analyse import render_report

    folder = reports / tender_id
    result = folder / "result.json"
    if not result.exists():
        raise typer.BadParameter(f"no analysis found at {result}; run `bidwise analyse` first")
    out = render_report(json.loads(result.read_text(encoding="utf-8")), folder / "report.html")
    console.print(f"Report: {out}")
    if open_:
        webbrowser.open(out.resolve().as_uri())


@app.command()
def market(
    cpv: str | None = typer.Option(None, help="CPV code; matches on its significant prefix."),
    buyer: str | None = typer.Option(None),
    since: int | None = typer.Option(None, help="Award year from."),
    out: Path = typer.Option(Path("reports/market.html")),
    todo_size: int = typer.Option(200, help="Size of the stratified labelling sample."),
    refresh_todo: bool = typer.Option(
        False, help="Rewrite labels/matches_todo.jsonl from this run."
    ),
    db: Path = DB_OPTION,
) -> None:
    """Who wins what: buyers, winners (resolved to CRO via Tributary), values, incumbency."""
    from bidwise.evaluate.label import TODO, stratified_sample, write_todo
    from bidwise.market import resolve
    from bidwise.market.intel import VALUE_BINS, build_intel
    from bidwise.matching import BACKEND
    from bidwise.report.html import render

    store = Store(db)
    resolutions = resolve.resolve_suppliers(store)
    resolve.save(store, resolutions)
    intel = build_intel(store, resolutions, cpv=cpv, buyer=buyer, since=since)
    render("market.html", out, m=intel, bins=VALUE_BINS, backend=BACKEND)
    if refresh_todo or not TODO.exists():
        write_todo(stratified_sample(resolutions, todo_size))
        console.print(f"Wrote labelling sample: {TODO}")
    rate = f"{intel.unresolved_rate:.0%}" if intel.unresolved_rate is not None else "n/a"
    console.print(
        f"{intel.awards} awards, {intel.suppliers} suppliers, unresolved {rate} (matcher: {BACKEND})"
    )
    for w in intel.top_winners[:5]:
        console.print(f"  {w.wins:>3} wins  {w.name}  ->  {w.company_name or 'unresolved'}")
    console.print(f"Report: {out}")


label_app = typer.Typer(help="Hand-label data for evaluation.", no_args_is_help=True)
app.add_typer(label_app, name="label")


@label_app.command("matches")
def label_matches_cmd(db: Path = DB_OPTION) -> None:
    """Review supplier → CRO candidates (labels/matches_todo.jsonl → labels/matches.jsonl)."""
    from bidwise.evaluate.label import TODO, label_matches, stratified_sample, write_todo
    from bidwise.market import resolve

    if not TODO.exists():
        write_todo(stratified_sample(resolve.load(Store(db))))
    n = label_matches(console=console)
    console.print(f"Labelled {n} pair(s).")


@label_app.command("requirements")
def label_requirements_cmd(
    tender_folder: Path,
    all_sentences: bool = typer.Option(
        False, "--all", help="Label every sentence, not just likely ones."
    ),
) -> None:
    """Label gold requirements for a tender (labels/gold/<folder>.jsonl)."""
    from bidwise.evaluate.label import label_requirements

    n = label_requirements(tender_folder, console=console, all_sentences=all_sentences)
    console.print(f"Labelled {n} sentence(s).")


eval_app = typer.Typer(help="Measure extraction and matching quality.", no_args_is_help=True)
app.add_typer(eval_app, name="evaluate")


@eval_app.command("synthetic")
def evaluate_synthetic(
    packs: int = typer.Option(20, help="Number of synthetic packs (seeds 1..N)."),
    llm: bool = typer.Option(
        False, "--llm", help="Also run LLM mode (Anthropic if keyed, else FakeLLM)."
    ),
) -> None:
    """Precision/recall vs synthetic answer keys, by kind, category and phrasing pool."""
    from bidwise.config import load_settings
    from bidwise.evaluate.run import run_synthetic, synthetic_markdown
    from bidwise.llm import get_llm

    settings = load_settings()
    model = get_llm("auto", max_calls=settings.llm_max_calls * packs) if llm else None
    report = run_synthetic(
        list(range(1, packs + 1)), model, settings.llm_extract_model, settings.llm_fast_model
    )
    console.print(synthetic_markdown(report))
    for mode, summary in report.items():
        console.print(f"[bold]{mode}[/] recall by category: {summary['recall_by_category']}")
        if "cost" in summary:
            console.print(f"[bold]{mode}[/] cost: {summary['cost']}")
    console.print("Wrote reports/evaluation/synthetic.json")


@eval_app.command("ted")
def evaluate_ted_cmd(mode: str = typer.Option("rules"), db: Path = DB_OPTION) -> None:
    """Extracted award criteria vs TED eForms criteria, for notices whose documents you have."""
    from bidwise.evaluate.run import write
    from bidwise.evaluate.vs_ted import evaluate_ted

    summary = evaluate_ted(Store(db), mode=mode)
    write("ted", summary)
    console.print_json(data=summary)


@eval_app.command("gold")
def evaluate_gold_cmd(mode: str = typer.Option("rules")) -> None:
    """Precision/recall vs hand-labelled requirements (labels/gold/*.jsonl)."""
    from bidwise.evaluate.label import GOLD_DIR
    from bidwise.evaluate.run import write
    from bidwise.evaluate.vs_gold import evaluate_gold

    files = sorted(GOLD_DIR.glob("*.jsonl"))
    if not files:
        console.print("No gold labels yet. Run `bidwise label requirements <tender-folder>` first.")
        write("gold", {"status": "no gold labels yet"})
        return
    results = []
    for f in files:
        folder = next(
            (
                r / f.stem
                for r in (Path("data/manual"), Path("data/synthetic"), Path("data/docs"))
                if (r / f.stem).exists()
            ),
            None,
        )
        results.append(
            evaluate_gold(folder, mode=mode)
            if folder
            else {"tender": f.stem, "status": "documents not found"}
        )
    write("gold", {"results": results})
    console.print_json(data=results)


@eval_app.command("matching")
def evaluate_matching_cmd(db: Path = DB_OPTION) -> None:
    """Supplier→CRO precision/recall vs labels/matches.jsonl; unresolved rate always."""
    from bidwise.evaluate.matching_eval import evaluate_matching
    from bidwise.evaluate.run import write
    from bidwise.market import resolve

    store = Store(db)
    resolutions = resolve.load(store) or resolve.resolve_suppliers(store)
    summary = evaluate_matching(resolutions)
    write("matching", summary)
    console.print_json(data=summary)


@app.command()
def demo(kind: str = typer.Argument("offline", help="offline | live | llm")) -> None:
    """Run an end-to-end demo. offline: fixtures + synthetic packs, no key, no network."""
    from bidwise import demo as demo_mod
    from bidwise.llm.anthropic_client import has_api_key

    if kind not in demo_mod.STEPS:
        raise typer.BadParameter("choose offline, live or llm")
    if kind == "llm" and not has_api_key():
        console.print(
            "[yellow]No ANTHROPIC_API_KEY: the LLM demo will use the deterministic FakeLLM.[/]"
        )

    def invoke(args: list[str]) -> None:
        app(args, standalone_mode=False)

    demo_mod.run(kind, invoke, lambda s: console.print(f"\n[bold cyan]{s}[/]"))
    console.print("\n[bold green]Done.[/] Open reports/ to see the HTML reports.")


@app.command()
def diff(
    old_folder: Path = typer.Argument(..., help="Earlier version of the tender pack."),
    new_folder: Path = typer.Argument(..., help="Later version (e.g. after an addendum)."),
    mode: str = typer.Option("rules", help="rules | llm"),
) -> None:
    """What changed between two versions of a tender pack: added, removed, changed requirements."""
    from bidwise.config import load_settings
    from bidwise.dissect.diff import diff_requirements
    from bidwise.dissect.pipeline import dissect

    settings = load_settings()
    old = dissect(old_folder, mode=mode, settings=settings).requirements
    new = dissect(new_folder, mode=mode, settings=settings).requirements
    d = diff_requirements(old, new)
    colours = {"added": "green", "removed": "red", "changed": "yellow"}
    for kind in ("changed", "added", "removed"):
        for c in d.of(kind):
            r = c.new or c.old
            quote = " ".join(r.anchors[0].quote.split())
            extra = f"  [dim]{c.detail}[/]" if c.detail else ""
            console.print(f"[{colours[kind]}]{kind:8}[/] {r.kind:15} {quote[:110]}{extra}")
    console.print(
        f"{len(d.of('changed'))} changed, {len(d.of('added'))} added, "
        f"{len(d.of('removed'))} removed, {d.unchanged} unchanged"
    )


@synth_app.command("tender")
def synth_tender(
    seed: int = typer.Option(1),
    out: Path | None = typer.Option(
        None, "-o", "--out", help="Default data/synthetic/synth-<seed>/"
    ),
) -> None:
    """Generate a synthetic tender pack (PDF + DOCX) with answer_key.json."""
    from bidwise.synth.tender_docs import generate, load_answer_key

    folder = generate(seed, out or Path(f"data/synthetic/synth-{seed:03d}"))
    key = load_answer_key(folder)
    pf = sum(1 for k in key if k.kind == "pass_fail")
    console.print(f"Wrote {folder}: {len(key)} requirements in answer key ({pf} pass/fail)")


if __name__ == "__main__":
    app()

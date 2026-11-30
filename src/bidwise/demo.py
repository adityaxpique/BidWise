"""Cross-platform demos (`bidwise demo offline|live|llm`); the Makefile targets call these."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

PROFILE = "examples/company_profile.yaml"
DEMO_TODAY = "2026-11-30"  # pinned so fixture deadlines and synthetic packs stay "open"


def _steps_offline(db: str) -> list[list[str]]:
    return [
        ["ingest", "etenders", "--file", "fixtures/etenders_sample.csv", "--db", db],
        ["ingest", "cro", "--file", "fixtures/cro_companies_sample.csv", "--db", db],
        ["ingest", "ted", "--xml-dir", "fixtures/ted", "--db", db],
        ["ingest", "fts", "--file", "fixtures/fts_releases_sample.json", "--db", db],
        ["synth", "tender", "--seed", "3", "-o", "data/synthetic/synth-003"],
        ["synth", "tender", "--seed", "20", "-o", "data/synthetic/synth-020"],
        ["discover", "--profile", PROFILE, "--open-only", "--top", "20", "--today", DEMO_TODAY,
         "--db", db, "--out", "reports/discover.html"],
        ["analyse", "data/synthetic/synth-003", "--profile", PROFILE, "--today", DEMO_TODAY, "--db", db],
        ["analyse", "data/synthetic/synth-020", "--profile", PROFILE, "--today", DEMO_TODAY, "--db", db],
        ["market", "--db", db, "--out", "reports/market.html"],
        ["market", "--cpv", "72000000", "--since", "2022", "--db", db, "--out", "reports/market_it.html"],
        ["evaluate", "synthetic", "--packs", "10"],
    ]  # fmt: skip


def _steps_live(db: str) -> list[list[str]]:
    return [
        ["ingest", "etenders", "--db", db],
        ["ingest", "cro", "--db", db],
        ["ingest", "ted", "--country", "IRL", "--since", "2025-01-01", "--limit", "200", "--db", db],
        ["ingest", "fts", "--limit", "100", "--db", db],
        ["discover", "--profile", PROFILE, "--open-only", "--top", "20", "--db", db,
         "--out", "reports/live/discover.html"],
        ["market", "--cpv", "72000000", "--since", "2022", "--refresh-todo", "--db", db,
         "--out", "reports/live/market.html"],
        ["evaluate", "matching", "--db", db],
        ["evaluate", "ted", "--db", db],
    ]  # fmt: skip


def _steps_llm(db: str) -> list[list[str]]:
    steps = [["evaluate", "synthetic", "--packs", "5", "--llm"]]
    manual = Path("data/manual")
    real = sorted(p for p in manual.iterdir() if p.is_dir())[:3] if manual.exists() else []
    for folder in real:
        steps.append(["analyse", str(folder), "--profile", PROFILE, "--mode", "llm", "--db", db])
    return steps


STEPS: dict[str, Callable[[str], list[list[str]]]] = {
    "offline": _steps_offline,
    "live": _steps_live,
    "llm": _steps_llm,
}
DEFAULT_DB = {"offline": "data/demo.sqlite", "live": "data/live.sqlite", "llm": "data/demo.sqlite"}


def run(kind: str, invoke: Callable[[list[str]], None], echo: Callable[[str], None]) -> None:
    db = DEFAULT_DB[kind]
    for args in STEPS[kind](db):
        echo("$ bidwise " + " ".join(args))
        invoke(args)

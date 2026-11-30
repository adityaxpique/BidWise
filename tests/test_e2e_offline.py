"""End-to-end offline demo: every report is produced with no key and no network."""

import shutil
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from bidwise.cli import app

ROOT = Path(__file__).parent.parent


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted during the offline demo")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)


def test_offline_demo_produces_all_reports(tmp_path, monkeypatch, no_network):
    for name in ("fixtures", "examples"):
        shutil.copytree(ROOT / name, tmp_path / name)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["demo", "offline"])
    assert result.exit_code == 0, result.output
    reports = tmp_path / "reports"
    for path in [
        "discover.html",
        "market.html",
        "market_it.html",
        "synth-003/report.html",
        "synth-003/compliance_matrix.xlsx",
        "synth-003/outline.md",
        "synth-020/report.html",
        "evaluation/synthetic.json",
    ]:
        assert (reports / path).exists(), path
    assert (tmp_path / "labels/matches_todo.jsonl").exists()
    html = (reports / "synth-020/report.html").read_text(encoding="utf-8")
    assert (
        "Disclaimer" in html and "http" not in html.split("<main>")[0]
    )  # no external assets in <head>

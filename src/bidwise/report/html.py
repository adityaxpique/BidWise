"""Render single-file HTML reports with Jinja2 (inline CSS + SVG, no external assets)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from bidwise.report import svg

DISCLAIMER = (
    "Decision support only. Bidwise reads documents automatically and can miss or misread "
    "requirements. Verify every item against the official tender documents and the buyer's "
    "clarifications before you bid. This is not legal or procurement advice."
)


def _env() -> Environment:
    env = Environment(
        loader=PackageLoader("bidwise.report", "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["money"] = money
    env.filters["pct"] = lambda v: "" if v is None else f"{v:.0f}%"
    env.globals["svg"] = svg
    env.globals["disclaimer"] = DISCLAIMER
    return env


def money(v: float | None, currency: str | None = "EUR") -> str:
    if v is None:
        return "—"
    symbol = {"EUR": "€", "GBP": "£"}.get(currency or "EUR", (currency or "") + " ")
    return f"{symbol}{v:,.0f}"


def render(template: str, out_path: Path, **context: Any) -> Path:
    html = (
        _env()
        .get_template(template)
        .render(generated=datetime.now().strftime("%Y-%m-%d %H:%M"), **context)
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path

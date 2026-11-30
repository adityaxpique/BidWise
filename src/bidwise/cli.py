"""Bidwise command-line interface."""

from __future__ import annotations

import typer

app = typer.Typer(help="Bidwise: Irish public tender intelligence for SMEs.", no_args_is_help=True)


@app.command()
def init() -> None:
    """Scaffold config and an example company profile."""
    typer.echo("not implemented yet")


if __name__ == "__main__":
    app()

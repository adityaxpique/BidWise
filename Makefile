.PHONY: test lint fmt demo-offline demo-live demo-llm fixtures

test:
	uv run pytest

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

fmt:
	uv run ruff format src tests scripts
	uv run ruff check --fix src tests scripts

# Fixtures + synthetic tender packs -> discover, analyse, market and evaluation reports.
# No API key, no network.
demo-offline:
	uv run bidwise demo offline

# Real open data with small limits (eTenders CSV, CRO register, TED 200 notices, FTS 100 releases).
demo-live:
	uv run bidwise demo live

# LLM extraction on 5 synthetic packs plus up to 3 folders in data/manual/ (capped calls).
demo-llm:
	uv sync --extra llm
	uv run bidwise demo llm

# Rebuild committed fixtures from raw downloads in data/raw/ (see docs/data-sources.md).
fixtures:
	uv run python scripts/make_fixtures.py

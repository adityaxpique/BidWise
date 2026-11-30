"""Tunable settings with defaults; `bidwise.yaml` in the working directory overrides them."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class FitWeights(BaseModel):
    cpv: float = 0.30
    keywords: float = 0.25
    value: float = 0.15
    region: float = 0.10
    deadline: float = 0.10
    buyer: float = 0.10


class Settings(BaseModel):
    fit_weights: FitWeights = Field(default_factory=FitWeights)
    min_prep_days: int = 14  # days needed to prepare a decent bid
    bid_fit_threshold: float = 55.0  # fit score (0-100) at or above which we recommend bidding
    turnover_multiple: float = 2.0  # buyers commonly ask turnover >= 2x annual contract value
    llm_extract_model: str = "claude-sonnet-5-5"
    llm_fast_model: str = "claude-haiku-5-5"
    llm_max_calls: int = 60


DEFAULT_CONFIG_PATH = Path("bidwise.yaml")


def load_settings(path: Path | None = None) -> Settings:
    path = path or DEFAULT_CONFIG_PATH
    if path.exists():
        return Settings.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    return Settings()


def default_yaml() -> str:
    return yaml.safe_dump(Settings().model_dump(), sort_keys=False)

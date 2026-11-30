"""company_profile.yaml: schema, loader, helpers and optional CRO enrichment."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from bidwise.ingest.store import Store
from bidwise.models import Company, CompanyProfile


def load_profile(path: Path) -> CompanyProfile:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return CompanyProfile.model_validate(data)


def enrich_from_cro(profile: CompanyProfile, store: Store) -> Company | None:
    """Look the bidder up in the CRO register (status, incorporation, filing years)."""
    if not profile.cro_number:
        return None
    return store.get_company(profile.cro_number)


def average_turnover(profile: CompanyProfile, years: int = 3) -> float | None:
    recent = sorted(profile.turnover_by_year.items())[-years:]
    if not recent:
        return None
    return sum(v for _, v in recent) / len(recent)


def recent_references(
    profile: CompanyProfile, within_years: int, today: date | None = None
) -> list[Any]:
    today = today or date.today()
    return [
        c
        for c in profile.past_contracts
        if c.reference_available and today.year - c.year <= within_years
    ]


def has_certification(profile: CompanyProfile, cert: str) -> str | None:
    """Return the profile's matching certification string, if any (e.g. 'ISO 27001:2022')."""
    key = cert.lower().replace(" ", "").replace(":", "")
    for held in profile.certifications:
        h = held.lower().replace(" ", "").replace(":", "")
        if key in h or (key.startswith("iso") and key[3:] in h):
            return held
    return None


INSURANCE_ALIASES = {
    "public_liability": ["public liability", "public", "pl"],
    "employers_liability": ["employer's liability", "employers liability", "employers", "el"],
    "professional_indemnity": ["professional indemnity", "professional", "pi"],
    "product_liability": ["product liability", "product"],
    "cyber": ["cyber"],
}


def canonical_insurance(name: str) -> str:
    n = name.lower().replace("_", " ").replace("’", "'")
    for canon, aliases in INSURANCE_ALIASES.items():
        if canon.replace("_", " ") in n or any(a in n for a in aliases if len(a) > 2):
            return canon
    return n.replace(" ", "_")


def insurance_cover(profile: CompanyProfile, kind: str) -> float | None:
    want = canonical_insurance(kind)
    for name, amount in profile.insurance.items():
        if canonical_insurance(name) == want:
            return amount
    return None

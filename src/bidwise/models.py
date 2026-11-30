"""Core data models shared across Bidwise stages."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Source = Literal["etenders", "ted", "fts"]
RequirementKind = Literal[
    "pass_fail", "award_criterion", "information", "submission_rule", "deadline"
]
RequirementCategory = Literal[
    "eligibility",
    "financial_standing",
    "insurance",
    "certification",
    "experience_references",
    "technical",
    "staffing",
    "pricing",
    "submission_format",
    "timeline",
    "other",
]
GapStatus = Literal["met", "gap", "unknown", "needs_evidence"]
BidCall = Literal["bid", "no_bid", "bid_with_conditions"]
Extractor = Literal["llm", "rules", "human"]

KINDS: tuple[str, ...] = RequirementKind.__args__  # type: ignore[attr-defined]
CATEGORIES: tuple[str, ...] = RequirementCategory.__args__  # type: ignore[attr-defined]


# ---------------------------------------------------------------- notices and companies


class Criterion(BaseModel):
    """An award or selection criterion as published in a structured notice (eForms)."""

    kind: Literal["award", "selection"]
    type: str | None = None  # eForms: quality | price | cost | sui-act | ef-stand | tp-abil ...
    name: str | None = None
    description: str | None = None
    weight: float | None = None  # percent, when given
    lot: str | None = None


class Notice(BaseModel):
    notice_id: str
    source: Source
    title: str
    buyer: str | None = None
    buyer_type: str | None = None
    cpv_codes: list[str] = Field(default_factory=list)
    procedure: str | None = None
    estimated_value: float | None = None
    currency: str | None = None
    published: date | None = None
    deadline: datetime | None = None
    lots: list[str] = Field(default_factory=list)
    location: str | None = None
    url: str | None = None
    description: str | None = None
    criteria: list[Criterion] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)  # attachment URLs (FTS)
    raw: dict[str, Any] = Field(default_factory=dict)


class Award(BaseModel):
    notice_id: str
    lot: str | None = None
    supplier_name: str
    supplier_id_raw: str | None = None
    value: float | None = None
    currency: str | None = None
    award_date: date | None = None
    buyer: str | None = None
    cpv_codes: list[str] = Field(default_factory=list)
    is_sme: bool | None = None


class Company(BaseModel):
    company_num: str
    name: str
    status: str | None = None
    type: str | None = None
    incorporated: date | None = None
    address: str | None = None
    financials: dict[int, dict[str, float]] = Field(default_factory=dict)


# ---------------------------------------------------------------- bidder profile


class PastContract(BaseModel):
    client: str
    value: float | None = None
    year: int
    description: str = ""
    reference_available: bool = False
    cpv_codes: list[str] = Field(default_factory=list)


class CompanyProfile(BaseModel):
    name: str
    cro_number: str | None = None
    cpv_interests: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    turnover_by_year: dict[int, float] = Field(default_factory=dict)
    employees: int | None = None
    certifications: list[str] = Field(default_factory=list)
    insurance: dict[str, float] = Field(default_factory=dict)
    past_contracts: list[PastContract] = Field(default_factory=list)
    capabilities: str = ""
    max_contract_value_comfort: float | None = None
    tax_clearance: bool | None = None
    currency: str = "EUR"


# ---------------------------------------------------------------- requirements


class Anchor(BaseModel):
    doc: str
    page: int  # 1-based
    start: int  # char offset within the page text
    end: int
    quote: str  # exact substring of the page text [start:end]


class Requirement(BaseModel):
    req_id: str
    text: str
    kind: RequirementKind
    category: RequirementCategory = "other"
    weight: float | None = None
    threshold: dict[str, Any] | None = None
    anchors: list[Anchor] = Field(default_factory=list)
    confidence: float = 0.5
    extracted_by: Extractor = "rules"
    section: str | None = None


class GapItem(BaseModel):
    req_id: str
    status: GapStatus
    evidence: str | None = None
    reason: str = ""


class BidDecision(BaseModel):
    call: BidCall
    hard_fails: list[str] = Field(default_factory=list)
    gaps_to_close: list[str] = Field(default_factory=list)
    risky_unknowns: list[str] = Field(default_factory=list)
    fit_score: float | None = None
    rationale: list[str] = Field(default_factory=list)

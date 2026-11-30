"""Requirement × profile → met / gap / unknown / needs_evidence, with the evidence pointer.

Structured thresholds are compared deterministically. Everything else defaults to
`needs_evidence` or `unknown`; an optional LLM judgement may only downgrade, never claim `met`
(D-008: never `met` without a profile field to point at).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from bidwise.discover.bm25 import tokenize
from bidwise.models import CompanyProfile, GapItem, Requirement
from bidwise.profile.company import (
    has_certification,
    insurance_cover,
    recent_references,
)

ACTION_KINDS = ("submission_rule", "deadline", "information")
DECLARATIONS = (
    "espd",
    "form of tender",
    "collusion",
    "conflict of interest",
    "declaration",
    "sign",
)


def _eur(v: float) -> str:
    return f"€{v:,.0f}"


def check_turnover(t: dict[str, Any], p: CompanyProfile) -> GapItem:
    amount, years = float(t["amount"]), int(t.get("years") or 1)
    recent = sorted(p.turnover_by_year.items(), reverse=True)[:years]
    if len(recent) < years:
        return GapItem(req_id="", status="needs_evidence", evidence="turnover_by_year",
                       reason=f"profile lists {len(recent)} of the {years} years required")  # fmt: skip
    short = [(y, v) for y, v in recent if v < amount]
    path = "turnover_by_year." + ",".join(str(y) for y, _ in sorted(recent))
    if short:
        detail = "; ".join(f"{y}: {_eur(v)}" for y, v in sorted(short))
        return GapItem(
            req_id="", status="gap", evidence=path, reason=f"below {_eur(amount)} in {detail}"
        )
    return GapItem(req_id="", status="met", evidence=path,
                   reason=f"≥ {_eur(amount)} in each of {', '.join(str(y) for y, _ in sorted(recent))}")  # fmt: skip


def check_insurance(t: dict[str, Any], p: CompanyProfile) -> GapItem:
    kind, amount = t.get("insurance_type") or "unspecified", float(t["amount"])
    if kind == "unspecified":
        return GapItem(req_id="", status="needs_evidence", evidence="insurance",
                       reason=f"insurance type not stated; confirm which policy must be ≥ {_eur(amount)}")  # fmt: skip
    cover = insurance_cover(p, kind)
    label = kind.replace("_", " ")
    if cover is None:
        return GapItem(
            req_id="",
            status="gap",
            evidence=f"insurance.{kind}",
            reason=f"no {label} cover in profile",
        )
    if cover < amount:
        return GapItem(req_id="", status="gap", evidence=f"insurance.{kind}",
                       reason=f"{label} cover {_eur(cover)} < required {_eur(amount)}")  # fmt: skip
    return GapItem(
        req_id="",
        status="met",
        evidence=f"insurance.{kind}",
        reason=f"{label} cover {_eur(cover)} ≥ {_eur(amount)}",
    )


def check_certification(t: dict[str, Any], p: CompanyProfile) -> GapItem:
    name = t.get("name") or ""
    held = has_certification(p, name)
    if held:
        i = p.certifications.index(held)
        return GapItem(
            req_id="", status="met", evidence=f"certifications[{i}]", reason=f"holds {held}"
        )
    return GapItem(
        req_id="", status="gap", evidence="certifications", reason=f"{name} not in profile"
    )


def check_references(t: dict[str, Any], p: CompanyProfile, today: date) -> GapItem:
    count = int(t.get("count") or 1)
    within = int(t.get("within_years") or 99)
    refs = recent_references(p, within, today)
    idx = [i for i, c in enumerate(p.past_contracts) if c in refs]
    path = "past_contracts[" + ",".join(map(str, idx)) + "]" if idx else "past_contracts"
    window = f" in the last {within} years" if within < 99 else ""
    if len(refs) >= count:
        return GapItem(req_id="", status="met", evidence=path,
                       reason=f"{len(refs)} referenceable contracts{window} (need {count}); confirm they are of similar nature")  # fmt: skip
    return GapItem(
        req_id="",
        status="gap",
        evidence=path,
        reason=f"only {len(refs)} referenceable contracts{window}, need {count}",
    )


def check_deadline(t: dict[str, Any], today: date) -> GapItem:
    try:
        when = datetime.fromisoformat(t["datetime"])
    except (KeyError, ValueError):
        return GapItem(
            req_id="", status="needs_evidence", reason="check the deadline in the documents"
        )
    days = (when.date() - today).days
    if days < 0:
        return GapItem(
            req_id="",
            status="gap",
            reason=f"deadline passed {-days} days ago ({when:%d %b %Y %H:%M})",
        )
    return GapItem(
        req_id="", status="needs_evidence", reason=f"{days} days left: {when:%d %b %Y %H:%M}"
    )


def check_tax(p: CompanyProfile) -> GapItem:
    if p.tax_clearance is True:
        return GapItem(
            req_id="",
            status="met",
            evidence="tax_clearance",
            reason="profile confirms tax clearance",
        )
    if p.tax_clearance is False:
        return GapItem(
            req_id="",
            status="gap",
            evidence="tax_clearance",
            reason="profile says no current tax clearance",
        )
    return GapItem(
        req_id="",
        status="needs_evidence",
        evidence="tax_clearance",
        reason="tax clearance status not in profile",
    )


def _capability_overlap(req: Requirement, p: CompanyProfile) -> list[str]:
    words = set(tokenize(req.text)) - {
        "tenderer",
        "contract",
        "service",
        "provide",
        "solution",
        "requirement",
    }
    profile_words = set(tokenize(p.capabilities + " " + " ".join(p.keywords)))
    return sorted(words & profile_words)


def assess(req: Requirement, p: CompanyProfile, today: date | None = None) -> GapItem:
    today = today or date.today()
    t = req.threshold or {}
    kind = t.get("type")
    if req.kind == "award_criterion":
        item = GapItem(
            req_id="", status="needs_evidence", reason="scored: plan the response in outline.md"
        )
    elif kind in ("deadline", "clarification_deadline"):
        item = check_deadline(t, today)
    elif req.kind in ACTION_KINDS:
        item = GapItem(
            req_id="",
            status="needs_evidence",
            reason="bid team action: comply when preparing the submission",
        )
    elif kind == "min_turnover" and t.get("amount"):
        item = check_turnover(t, p)
    elif kind == "insurance" and t.get("amount"):
        item = check_insurance(t, p)
    elif kind == "certification":
        item = check_certification(t, p)
    elif kind == "references":
        item = check_references(t, p, today)
    elif kind == "tax_clearance":
        item = check_tax(p)
    elif any(d in req.text.lower() for d in DECLARATIONS):
        item = GapItem(
            req_id="", status="needs_evidence", reason="declaration to complete and sign"
        )
    elif kind == "min_experience_years":
        item = GapItem(req_id="", status="needs_evidence", evidence=None,
                       reason=f"name a person with {t.get('years')}+ years' experience (staff not in profile)")  # fmt: skip
    else:
        overlap = _capability_overlap(req, p)
        if overlap:
            item = GapItem(req_id="", status="needs_evidence", evidence="capabilities",
                           reason=f"capabilities mention {', '.join(overlap[:4])}; provide evidence")  # fmt: skip
        else:
            item = GapItem(
                req_id="", status="unknown", reason="nothing in the profile addresses this"
            )
    item.req_id = req.req_id
    return item


def assess_all(
    reqs: list[Requirement], p: CompanyProfile, today: date | None = None
) -> list[GapItem]:
    return [assess(r, p, today) for r in reqs]

"""What changed between two versions of a tender pack (e.g. after an addendum)?

Requirements are paired by structured threshold type first (a turnover requirement stays the
same requirement even if the amount changes), then by text similarity.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz

from bidwise.dissect.anchor import norm
from bidwise.models import Requirement

UNIQUE_TYPES = {"min_turnover", "page_limit", "deadline", "clarification_deadline", "references"}


@dataclass
class Change:
    kind: str  # added | removed | changed
    old: Requirement | None
    new: Requirement | None
    detail: str = ""


@dataclass
class TenderDiff:
    changes: list[Change] = field(default_factory=list)
    unchanged: int = 0

    def of(self, kind: str) -> list[Change]:
        return [c for c in self.changes if c.kind == kind]


def _key(r: Requirement) -> str | None:
    t = r.threshold or {}
    if t.get("type") in UNIQUE_TYPES:
        return t["type"]
    if t.get("type") == "insurance":
        return f"insurance:{t.get('insurance_type')}"
    if t.get("type") == "certification":
        return f"certification:{t.get('name')}"
    if r.kind == "award_criterion":
        return "award:" + norm(r.text.rsplit(" (", 1)[0]).lower()
    return None


def _similar(a: Requirement, b: Requirement) -> float:
    return fuzz.token_set_ratio(norm(a.text).lower(), norm(b.text).lower())


def _describe(old: Requirement, new: Requirement) -> str:
    parts = []
    if (old.threshold or {}) != (new.threshold or {}):
        before = {
            k: v for k, v in (old.threshold or {}).items() if (new.threshold or {}).get(k) != v
        }
        after = {
            k: v for k, v in (new.threshold or {}).items() if (old.threshold or {}).get(k) != v
        }
        parts.append(f"threshold {before} -> {after}")
    if old.weight != new.weight:
        parts.append(
            f"weight {old.weight:g}% -> {new.weight:g}%"
            if old.weight and new.weight
            else "weight changed"
        )
    if old.kind != new.kind:
        parts.append(f"kind {old.kind} -> {new.kind}")
    if not parts and norm(old.text) != norm(new.text):
        parts.append("wording changed")
    return "; ".join(parts)


def diff_requirements(
    old: list[Requirement], new: list[Requirement], similarity: float = 85
) -> TenderDiff:
    result = TenderDiff()
    remaining = list(new)
    for o in old:
        match = None
        key = _key(o)
        if key:
            match = next((n for n in remaining if _key(n) == key), None)
        if match is None:
            best = max(remaining, key=lambda n: _similar(o, n), default=None)
            if best is not None and _similar(o, best) >= similarity and best.kind == o.kind:
                match = best
        if match is None:
            result.changes.append(Change("removed", o, None))
            continue
        remaining.remove(match)
        detail = _describe(o, match)
        if detail:
            result.changes.append(Change("changed", o, match, detail))
        else:
            result.unchanged += 1
    result.changes += [Change("added", None, n) for n in remaining]
    return result

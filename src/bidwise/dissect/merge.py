"""Deduplicate near-identical requirements across chunks and documents, keeping all anchors."""

from __future__ import annotations

from rapidfuzz import fuzz

from bidwise.dissect.anchor import norm
from bidwise.models import Requirement

SIMILARITY = 90.0


def _compatible_thresholds(a: dict | None, b: dict | None) -> bool:
    if a is None or b is None:
        return True
    return a == b


def _same(a: Requirement, b: Requirement) -> bool:
    if a.kind != b.kind or not _compatible_thresholds(a.threshold, b.threshold):
        return False
    if a.kind == "award_criterion":
        return norm(a.text).lower() == norm(b.text).lower()
    if a.threshold and b.threshold and a.threshold == b.threshold and a.threshold.get("type") in (
        "min_turnover", "insurance", "certification", "references", "page_limit", "deadline",
        "clarification_deadline",
    ):  # fmt: skip
        return True  # the same structured threshold stated twice is one requirement
    return fuzz.token_set_ratio(norm(a.text).lower(), norm(b.text).lower()) >= SIMILARITY


def merge(requirements: list[Requirement]) -> tuple[list[Requirement], int]:
    """Return merged requirements (first occurrence wins) and how many were folded in."""
    kept: list[Requirement] = []
    folded = 0
    for req in requirements:
        twin = next((k for k in kept if _same(k, req)), None)
        if twin is None:
            kept.append(req.model_copy(deep=True))
            continue
        folded += 1
        for anchor in req.anchors:
            if all(
                (anchor.doc, anchor.page, anchor.start) != (x.doc, x.page, x.start)
                for x in twin.anchors
            ):
                twin.anchors.append(anchor)
        twin.confidence = max(twin.confidence, req.confidence)
        if twin.threshold is None and req.threshold is not None:
            twin.threshold = req.threshold
    return kept, folded

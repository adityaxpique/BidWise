"""Bid / no-bid: hard fails first, then fit. Always lists gaps to close and risky unknowns."""

from __future__ import annotations

from datetime import date, datetime

from bidwise.models import BidDecision, GapItem, Requirement

# Days a typical SME needs to close a gap of this kind before the deadline.
FIX_DAYS = {"insurance": 14, "eligibility": 10, "staffing": 30, "certification": 150}


def _fixable(req: Requirement, gap: GapItem, days_left: int | None) -> bool:
    if (req.threshold or {}).get("type") in ("min_turnover", "references", "deadline"):
        return False  # history can't be changed before the deadline
    needed = FIX_DAYS.get(req.category)
    if needed is None:
        return False
    return days_left is None or days_left >= needed


def decide(
    reqs: list[Requirement],
    gaps: list[GapItem],
    fit_score: float | None,
    threshold: float,
    deadline: datetime | None = None,
    today: date | None = None,
) -> BidDecision:
    today = today or date.today()
    by_id = {r.req_id: r for r in reqs}
    days_left = (deadline.date() - today).days if deadline else None
    hard, fixable, rationale = [], [], []
    for g in gaps:
        r = by_id[g.req_id]
        if r.kind == "pass_fail" and g.status == "gap":
            hard.append(g.req_id)
            if _fixable(r, g, days_left):
                fixable.append(g.req_id)
        if (
            r.kind == "deadline"
            and g.status == "gap"
            and (r.threshold or {}).get("type") == "deadline"
        ):
            hard.append(g.req_id)
    to_close = [
        g.req_id
        for g in gaps
        if g.status == "gap"
        or (g.status == "needs_evidence" and by_id[g.req_id].kind == "pass_fail")
    ]
    unknowns = [
        g.req_id for g in gaps if g.status == "unknown" and by_id[g.req_id].kind == "pass_fail"
    ]

    if hard and len(fixable) == len(hard):
        call = "bid_with_conditions"
        rationale.append(
            f"{len(hard)} pass/fail requirement(s) not met, all fixable before the deadline: {', '.join(hard)}"
        )
    elif hard:
        call = "no_bid"
        blocking = [h for h in hard if h not in fixable]
        rationale.append(
            f"pass/fail requirement(s) not met and not fixable in time: {', '.join(blocking)}"
        )
    elif fit_score is not None and fit_score < threshold:
        call = "no_bid"
        rationale.append(
            f"all known pass/fail items met, but fit score {fit_score:.0f} < threshold {threshold:.0f}"
        )
    else:
        call = "bid"
        rationale.append("no unmet pass/fail requirements found")
        if fit_score is not None:
            rationale.append(f"fit score {fit_score:.0f} ≥ threshold {threshold:.0f}")
    if unknowns:
        rationale.append(
            f"{len(unknowns)} pass/fail item(s) the profile can't answer: verify before committing"
        )
    if days_left is not None:
        rationale.append(f"{days_left} days to the deadline")
    return BidDecision(
        call=call,  # type: ignore[arg-type]
        hard_fails=hard,
        gaps_to_close=to_close,
        risky_unknowns=unknowns[:8],
        fit_score=fit_score,
        rationale=rationale,
    )

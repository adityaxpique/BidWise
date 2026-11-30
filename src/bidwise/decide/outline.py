"""Response outline: one section per award criterion, sized by weight, evidence from the profile.

No invented facts: every company fact in the outline is copied from the profile; anything
missing becomes an `[EVIDENCE NEEDED: …]` placeholder. Lines that state allocations start
with "Allocation:" so the fact-scanner test can tell computed numbers from claims.
"""

from __future__ import annotations

import re

from bidwise.discover.bm25 import tokenize
from bidwise.models import CompanyProfile, GapItem, Requirement

WORDS_PER_PAGE = 500
DEFAULT_PAGES = 20  # used only when the documents state no page limit
PRICE_RE = re.compile(r"\b(price|cost|pricing)\b", re.I)
GENERIC = {
    "quality",
    "proposed",
    "approach",
    "plan",
    "service",
    "services",
    "requirement",
    "tender",
    "contract",
}


def _criterion(r: Requirement) -> str:
    return r.text.removeprefix("Award criterion: ").rsplit(" (", 1)[0]


def _quote(r: Requirement) -> str:
    return " ".join(r.anchors[0].quote.split()) if r.anchors else r.text


def page_limit(reqs: list[Requirement]) -> tuple[int | None, bool]:
    """(pages, per_criterion). 'each criterion must not exceed 10 pages' is per criterion."""
    limits = [r for r in reqs if (r.threshold or {}).get("type") == "page_limit"]
    if not limits:
        return None, False
    r = min(limits, key=lambda x: int(x.threshold["pages"]))
    return int(r.threshold["pages"]), bool(re.search(r"\beach\b|\bper\b", _quote(r), re.I))


def allocate(
    criteria: list[Requirement], total_pages: float, per_criterion: bool = False
) -> dict[str, float]:
    """Pages per criterion proportional to weight, excluding price (answered in the pricing
    schedule), rounded to half pages. With a per-criterion limit the heaviest criterion gets
    the full limit and the others scale down by weight."""
    quality = [c for c in criteria if not PRICE_RE.search(_criterion(c))]
    if not quality:
        return {}
    if per_criterion:
        top = max(c.weight or 0 for c in quality) or 1
        return {
            c.req_id: max(0.5, round(2 * total_pages * (c.weight or 0) / top) / 2) for c in quality
        }
    weight_sum = sum(c.weight or 0 for c in quality) or 1
    return {
        c.req_id: max(0.5, round(2 * total_pages * (c.weight or 0) / weight_sum) / 2)
        for c in quality
    }


def _overlap(a: str, b: str) -> int:
    return len((set(tokenize(a)) - GENERIC) & (set(tokenize(b)) - GENERIC))


def assign_requirements(
    criteria: list[Requirement], reqs: list[Requirement]
) -> dict[str, list[str]]:
    """Map each substantive requirement to the award criterion it most resembles."""
    quality = [c for c in criteria if not PRICE_RE.search(_criterion(c))]
    out: dict[str, list[str]] = {c.req_id: [] for c in quality}
    if not quality:
        return out
    for r in reqs:
        if r.kind != "pass_fail" or r.category not in (
            "technical",
            "staffing",
            "experience_references",
        ):
            continue
        best = max(quality, key=lambda c: (_overlap(_criterion(c), r.text), c.weight or 0))
        out[best.req_id].append(r.req_id)
    return out


def evidence_for(text: str, profile: CompanyProfile, limit: int = 2) -> list[str]:
    scored = []
    for c in profile.past_contracts:
        score = _overlap(text, f"{c.description} {c.client}")
        if score:
            value = f", €{c.value:,.0f}" if c.value else ""
            ref = "reference available" if c.reference_available else "no reference on file"
            scored.append((score, f"{c.client} ({c.year}{value}): {c.description} [{ref}]"))
    return [s for _, s in sorted(scored, key=lambda t: -t[0])[:limit]]


def certifications_for(text: str, profile: CompanyProfile) -> list[str]:
    t = text.lower()
    out = []
    for cert in profile.certifications:
        if ("27001" in cert and re.search(r"security|data|information|continuity", t)) or (
            "9001" in cert and re.search(r"quality|methodolog|delivery|management", t)
        ):
            out.append(cert)
    return out


def build_outline(
    title: str,
    reqs: list[Requirement],
    gaps: list[GapItem],
    profile: CompanyProfile,
) -> str:
    by_id = {r.req_id: r for r in reqs}
    gap_by_id = {g.req_id: g for g in gaps}
    criteria = sorted(
        (r for r in reqs if r.kind == "award_criterion"), key=lambda r: -(r.weight or 0)
    )
    limit, per_criterion = page_limit(reqs)
    total = limit or DEFAULT_PAGES
    alloc = allocate(criteria, total, per_criterion)
    assigned = assign_requirements(criteria, reqs)

    lines = [f"# Response outline: {title}", ""]
    lines.append(f"Prepared for {profile.name}. Company facts below are copied from the company profile; "
                 "anything missing is marked [EVIDENCE NEEDED: …]. Verify every point against the tender documents.")  # fmt: skip
    lines.append("")
    if limit and per_criterion:
        lines.append(
            f"Allocation: page limit {limit} pages per criterion; sections scale with award-criterion weight (price is answered in the pricing schedule)."
        )
    elif limit:
        lines.append(
            f"Allocation: page limit {limit} pages, split by award-criterion weight (price is answered in the pricing schedule)."
        )
    else:
        lines.append(
            f"Allocation: no page limit found; sizes assume {DEFAULT_PAGES} pages in total."
        )
    lines.append("")
    if not criteria:
        lines += [
            "No award criteria were extracted. [EVIDENCE NEEDED: award criteria and weights from the tender documents]",
            "",
        ]

    for c in criteria:
        name = _criterion(c)
        lines.append(f"## {name} ({c.weight:g}%) [{c.req_id}]")
        if PRICE_RE.search(name):
            lines += [
                "Allocation: answered in the pricing schedule.",
                "",
                "- Complete the pricing schedule exactly as instructed.",
                "",
            ]
            continue
        pages = alloc.get(c.req_id, 0.5)
        lines.append(f"Allocation: {pages:g} pages (about {int(pages * WORDS_PER_PAGE)} words).")
        req_ids = assigned.get(c.req_id, [])
        if req_ids:
            lines.append(f"Must address: {', '.join(req_ids)}")
            for rid in req_ids:
                lines.append(f"> {rid}: {_quote(by_id[rid])}")
        context = name + " " + " ".join(by_id[r].text for r in req_ids)
        evidence = evidence_for(context, profile)
        certs = certifications_for(context, profile)
        lines.append("")
        lines.append("Evidence from your profile:")
        for e in evidence:
            lines.append(f"- {e}")
        for cert in certs:
            lines.append(f"- Certification: {cert}")
        if not evidence:
            lines.append(f"- [EVIDENCE NEEDED: a comparable project or case study for '{name}']")
        lines.append(f"- [EVIDENCE NEEDED: your specific approach to '{name}']")
        lines.append("")

    lines += ["## Pass/fail items to evidence", ""]
    for r in reqs:
        if r.kind != "pass_fail":
            continue
        g = gap_by_id.get(r.req_id)
        status = g.status if g else "unknown"
        if status == "met":
            lines.append(f"- {r.req_id} (met): {g.reason} [from {g.evidence}]")
        elif status == "gap":
            lines.append(
                f"- {r.req_id} (GAP): {g.reason}. Close this before bidding or do not bid."
            )
        else:
            reason = g.reason if g else ""
            lines.append(f"- {r.req_id} ({status}): [EVIDENCE NEEDED: {reason or r.text}]")
    lines += ["", "## Submission checklist", ""]
    for r in reqs:
        if r.kind in ("submission_rule", "deadline"):
            lines.append(f"- [ ] {r.req_id}: {_quote(r)}")
    lines.append("")
    return "\n".join(lines)

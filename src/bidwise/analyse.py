"""`bidwise analyse`: dissect a tender folder, decide, and write the bid pack."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from bidwise.config import Settings
from bidwise.decide.bidno import decide
from bidwise.decide.gap import assess_all
from bidwise.decide.outline import build_outline
from bidwise.discover.fit import FitResult, score_notices
from bidwise.dissect.pipeline import DissectResult, dissect
from bidwise.ingest.store import Store
from bidwise.models import BidDecision, CompanyProfile, GapItem, Notice
from bidwise.report.html import render
from bidwise.report.ical import deadlines_ics
from bidwise.report.xlsx import write_matrix

CONTEXT_CHARS = 220


@dataclass
class Analysis:
    tender_id: str
    title: str
    result: DissectResult
    gaps: list[GapItem]
    decision: BidDecision
    fit: FitResult | None
    out_dir: Path


def tender_meta(folder: Path) -> dict[str, Any]:
    path = folder / "tender.json"
    meta = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    meta.setdefault("tender_id", folder.name)
    meta.setdefault("title", folder.name.replace("_", " "))
    return meta


def notice_for(meta: dict[str, Any], store: Store | None) -> Notice | None:
    """Prefer the ingested notice (by notice_id); else build one from tender.json."""
    if store is not None:
        for key in (meta.get("notice_id"), meta.get("tender_id")):
            if key and (n := store.get_notice(str(key))):
                return n
    if not meta.get("cpv_codes") and not meta.get("buyer"):
        return None
    deadline = datetime.fromisoformat(meta["deadline"]) if meta.get("deadline") else None
    return Notice(
        notice_id=str(meta["tender_id"]),
        source="etenders",
        title=meta.get("title", ""),
        buyer=meta.get("buyer"),
        cpv_codes=meta.get("cpv_codes", []),
        estimated_value=meta.get("estimated_value"),
        currency="EUR",
        deadline=deadline,
        location=meta.get("location"),
    )


def context(result: DissectResult, doc: str, page: int, start: int, end: int) -> dict[str, str]:
    d = next(x for x in result.docs if x.name == doc)
    text = d.page(page).text
    a, b = max(0, start - CONTEXT_CHARS), min(len(text), end + CONTEXT_CHARS)
    clean = lambda s: " ".join(s.split())  # noqa: E731
    return {
        "before": ("…" if a else "") + clean(text[a:start]),
        "quote": clean(text[start:end]),
        "after": clean(text[end:b]) + ("…" if b < len(text) else ""),
    }


def analyse(
    folder: Path,
    profile: CompanyProfile,
    settings: Settings,
    mode: str = "rules",
    store: Store | None = None,
    reports_root: Path = Path("reports"),
    today: date | None = None,
    llm=None,
) -> Analysis:
    today = today or date.today()
    meta = tender_meta(folder)
    result = dissect(folder, mode=mode, llm=llm, settings=settings)
    gaps = assess_all(result.requirements, profile, today)
    notice = notice_for(meta, store)
    fit = None
    if notice is not None:
        awards = store.awards() if store is not None else []
        fit = score_notices([notice], profile, settings, awards, today)[0]
    deadline = notice.deadline if notice and notice.deadline else _deadline_from(result)
    decision = decide(
        result.requirements,
        gaps,
        fit.total if fit else None,
        settings.bid_fit_threshold,
        deadline,
        today,
    )
    out = reports_root / str(meta["tender_id"])
    analysis = Analysis(str(meta["tender_id"]), meta["title"], result, gaps, decision, fit, out)
    write_outputs(analysis, profile, meta)
    return analysis


def _deadline_from(result: DissectResult) -> datetime | None:
    for r in result.requirements:
        if (r.threshold or {}).get("type") == "deadline":
            try:
                return datetime.fromisoformat(r.threshold["datetime"])
            except (KeyError, ValueError):
                continue
    return None


def write_outputs(a: Analysis, profile: CompanyProfile, meta: dict[str, Any]) -> None:
    a.out_dir.mkdir(parents=True, exist_ok=True)
    missed = [(s.doc, s.page, s.text) for s in a.result.sweep.possible_missed]
    write_matrix(
        a.out_dir / "compliance_matrix.xlsx", a.result.requirements, a.gaps, missed, a.title
    )
    (a.out_dir / "outline.md").write_text(
        build_outline(a.title, a.result.requirements, a.gaps, profile), encoding="utf-8"
    )
    payload = to_json(a, profile, meta)
    (a.out_dir / "result.json").write_text(
        json.dumps(payload, indent=1, default=str), encoding="utf-8"
    )
    (a.out_dir / "deadlines.ics").write_text(
        deadlines_ics(a.tender_id, a.title, payload["requirements"]), encoding="utf-8", newline=""
    )
    render_report(payload, a.out_dir / "report.html")


def to_json(a: Analysis, profile: CompanyProfile, meta: dict[str, Any]) -> dict[str, Any]:
    gap_by_id = {g.req_id: g for g in a.gaps}
    reqs = []
    for r in a.result.requirements:
        anchor = r.anchors[0]
        reqs.append(
            {
                **r.model_dump(),
                "gap": gap_by_id[r.req_id].model_dump(),
                "context": context(a.result, anchor.doc, anchor.page, anchor.start, anchor.end),
            }
        )
    return {
        "tender_id": a.tender_id,
        "title": a.title,
        "meta": meta,
        "profile_name": profile.name,
        "mode": a.result.mode,
        "stats": a.result.stats,
        "llm_usage": a.result.llm_usage,
        "decision": a.decision.model_dump(),
        "fit": None
        if a.fit is None
        else {
            "total": a.fit.total,
            "components": [vars(c) for c in a.fit.components],
            "flags": a.fit.flags,
        },
        "requirements": reqs,
        "possible_missed": [vars(s) for s in a.result.sweep.possible_missed],
        "buyer_side": [vars(s) for s in a.result.sweep.buyer_side],
        "dropped_unanchored": [
            {"doc": c.doc, "quote": c.quote, "kind": c.kind} for c in a.result.dropped_unanchored
        ],
        "documents": [{"name": d.name, "pages": len(d.pages)} for d in a.result.docs],
    }


KIND_ORDER = ["pass_fail", "award_criterion", "submission_rule", "deadline", "information"]
KIND_LABEL = {
    "pass_fail": "Pass/fail requirements",
    "award_criterion": "Award criteria (scored)",
    "submission_rule": "Submission rules",
    "deadline": "Deadlines",
    "information": "Information",
}


def render_report(payload: dict[str, Any], out: Path) -> Path:
    groups = []
    for kind in KIND_ORDER:
        items = [r for r in payload["requirements"] if r["kind"] == kind]
        if not items:
            continue
        by_cat: dict[str, list] = {}
        for r in items:
            by_cat.setdefault(r["category"], []).append(r)
        groups.append(
            {"kind": kind, "label": KIND_LABEL[kind], "categories": sorted(by_cat.items())}
        )
    awards = [
        (r["text"].removeprefix("Award criterion: ").rsplit(" (", 1)[0], r["weight"] or 0)
        for r in payload["requirements"]
        if r["kind"] == "award_criterion"
    ]
    by_id = {r["req_id"]: r for r in payload["requirements"]}
    status_counts: dict[str, int] = {}
    for r in payload["requirements"]:
        status_counts[r["gap"]["status"]] = status_counts.get(r["gap"]["status"], 0) + 1
    return render(
        "report.html",
        out,
        p=payload,
        groups=groups,
        awards=sorted(awards, key=lambda t: -t[1]),
        by_id=by_id,
        status_counts=status_counts,
    )

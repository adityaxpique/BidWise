"""Extracted award criteria vs TED eForms structured criteria (the buyer-authored answer key)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from bidwise.dissect.pipeline import DissectResult, dissect
from bidwise.ingest.store import Store
from bidwise.models import Criterion, Requirement

DOC_ROOTS = (Path("data/manual"), Path("data/docs"))
PRICE_RE = re.compile(r"\b(price|cost|pricing|tender sum)\b", re.I)


@dataclass
class TedComparison:
    notice_id: str
    folder: str
    ted: list[Criterion]
    extracted: list[Requirement]
    matched: list[tuple[Criterion, Requirement]] = field(default_factory=list)

    @property
    def recall(self) -> float | None:
        return len(self.matched) / len(self.ted) if self.ted else None

    @property
    def weight_accuracy(self) -> float | None:
        weighted = [(c, r) for c, r in self.matched if c.weight is not None]
        if not weighted:
            return None
        return sum(
            1 for c, r in weighted if r.weight is not None and abs(c.weight - r.weight) <= 0.5
        ) / len(weighted)


def _name(r: Requirement) -> str:
    return r.text.removeprefix("Award criterion: ").rsplit(" (", 1)[0]


def _similar(c: Criterion, r: Requirement) -> float:
    name = _name(r)
    label = " ".join(x for x in (c.name, c.description) if x)
    score = fuzz.token_set_ratio(label.lower(), name.lower()) if label else 0
    if c.type in ("price", "cost") and PRICE_RE.search(name):
        score = max(score, 90)
    return score


def compare_criteria(
    ted: list[Criterion], extracted: list[Requirement], threshold: float = 75
) -> list[tuple[Criterion, Requirement]]:
    """Greedy one-to-one matching by name similarity (price/cost types match price rows)."""
    pairs = sorted(
        ((_similar(c, r), i, j) for i, c in enumerate(ted) for j, r in enumerate(extracted)),
        reverse=True,
    )
    used_c, used_r, out = set(), set(), []
    for score, i, j in pairs:
        if score < threshold or i in used_c or j in used_r:
            continue
        used_c.add(i)
        used_r.add(j)
        out.append((ted[i], extracted[j]))
    return out


def find_doc_folders(roots: tuple[Path, ...] = DOC_ROOTS) -> dict[str, Path]:
    """notice_id → folder, from folder names or tender.json {"notice_id": ...}."""
    out = {}
    for root in roots:
        if not root.exists():
            continue
        for folder in root.iterdir():
            if not folder.is_dir():
                continue
            meta = folder / "tender.json"
            nid = (
                json.loads(meta.read_text(encoding="utf-8")).get("notice_id")
                if meta.exists()
                else None
            )
            out[str(nid or folder.name)] = folder
    return out


def compare_notice(
    notice_id: str, ted: list[Criterion], result: DissectResult, folder: str
) -> TedComparison:
    extracted = [r for r in result.requirements if r.kind == "award_criterion"]
    award = [c for c in ted if c.kind == "award"]
    return TedComparison(notice_id, folder, award, extracted, compare_criteria(award, extracted))


def evaluate_ted(
    store: Store, roots: tuple[Path, ...] = DOC_ROOTS, mode: str = "rules", llm=None
) -> dict[str, Any]:
    with_criteria = [n for n in store.notices("ted") if any(c.kind == "award" for c in n.criteria)]
    folders = find_doc_folders(roots)
    comparisons = []
    for notice in with_criteria:
        folder = folders.get(notice.notice_id)
        if folder is None:
            continue
        result = dissect(folder, mode=mode, llm=llm)
        comparisons.append(compare_notice(notice.notice_id, notice.criteria, result, str(folder)))
    summary: dict[str, Any] = {
        "ted_notices_with_award_criteria": len(with_criteria),
        "with_documents": len(comparisons),
    }
    if not comparisons:
        summary["status"] = (
            "no TED notices with documents available: drop a tender pack into data/manual/<publication-number>/"
        )
        summary["candidates"] = [n.notice_id for n in with_criteria[:20]]
        return summary
    criteria = sum(len(c.ted) for c in comparisons)
    matched = sum(len(c.matched) for c in comparisons)
    weighted = [(t, r) for c in comparisons for t, r in c.matched if t.weight is not None]
    summary.update(
        {
            "status": f"{len(comparisons)} notice(s) compared",
            "criteria_recall": round(matched / criteria, 3) if criteria else None,
            "weight_match_accuracy": round(
                sum(
                    1
                    for t, r in weighted
                    if r.weight is not None and abs(t.weight - r.weight) <= 0.5
                )
                / len(weighted),
                3,
            )
            if weighted
            else None,  # fmt: skip
            "per_notice": [
                {
                    "notice_id": c.notice_id,
                    "ted_criteria": len(c.ted),
                    "extracted": len(c.extracted),
                    "matched": len(c.matched),
                    "recall": c.recall,
                    "weight_accuracy": c.weight_accuracy,
                }
                for c in comparisons
            ],  # fmt: skip
        }
    )
    return summary

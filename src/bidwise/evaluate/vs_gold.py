"""Precision/recall against hand-labelled requirements in labels/gold/<tender-id>.jsonl."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bidwise.dissect.pipeline import dissect
from bidwise.evaluate.label import GOLD_DIR, read_jsonl


def _overlaps(a: dict[str, Any], doc: str, page: int, start: int, end: int) -> bool:
    return a["doc"] == doc and a["page"] == page and a["start"] < end and start < a["end"]


def evaluate_gold(
    folder: Path, gold_dir: Path = GOLD_DIR, mode: str = "rules", llm=None
) -> dict[str, Any]:
    labels = read_jsonl(gold_dir / f"{folder.name}.jsonl")
    if not labels:
        return {
            "tender": folder.name,
            "status": "no gold labels yet: run `bidwise label requirements`",
        }
    result = dissect(folder, mode=mode, llm=llm)
    gold = [g for g in labels if g["is_requirement"]]
    negatives = [g for g in labels if not g["is_requirement"]]
    found = [
        g
        for g in gold
        if any(
            _overlaps(g, a.doc, a.page, a.start, a.end)
            for r in result.requirements
            for a in r.anchors
        )
    ]
    in_labelled = [
        r for r in result.requirements
        if any(_overlaps(g, a.doc, a.page, a.start, a.end) for g in labels for a in r.anchors)
    ]  # fmt: skip
    correct = [
        r
        for r in in_labelled
        if any(_overlaps(g, a.doc, a.page, a.start, a.end) for g in gold for a in r.anchors)
    ]
    pf = [g for g in gold if g.get("kind") == "pass_fail"]
    pf_found = [g for g in pf if g in found]
    return {
        "tender": folder.name,
        "status": f"{len(labels)} labelled sentences ({len(gold)} requirements, {len(negatives)} not)",
        "recall": round(len(found) / len(gold), 3) if gold else None,
        "precision": round(len(correct) / len(in_labelled), 3) if in_labelled else None,
        "pass_fail_recall": round(len(pf_found) / len(pf), 3) if pf else None,
        "missed": [g["text"] for g in gold if g not in found][:20],
    }

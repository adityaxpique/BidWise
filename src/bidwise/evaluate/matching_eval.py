"""Supplier→CRO matching precision/recall against hand labels (once they exist)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bidwise.evaluate.label import MATCH_LABELS, read_jsonl
from bidwise.market.resolve import Resolution


def evaluate_matching(
    resolutions: list[Resolution], labels_path: Path = MATCH_LABELS
) -> dict[str, Any]:
    total = len(resolutions)
    unresolved = sum(1 for r in resolutions if r.decision == "no_match")
    out: dict[str, Any] = {
        "suppliers": total,
        "unresolved_rate": round(unresolved / total, 3) if total else None,
        "decisions": {
            d: sum(1 for r in resolutions if r.decision == d)
            for d in ("match", "possible", "no_match")
        },
    }
    labels = read_jsonl(labels_path)
    if not labels:
        out["status"] = "no labels yet: run `bidwise label matches` (labels/matches_todo.jsonl)"
        return out
    by_key = {(r.supplier_name, r.member_name): r for r in resolutions}
    for name, accept in (("strict", {"match"}), ("with_possible", {"match", "possible"})):
        tp = fp = fn = 0
        for lab in labels:
            r = by_key.get((lab["supplier_name"], lab["member_name"]))
            predicted = r.company_num if r and r.decision in accept else None
            truth = lab.get("company_num")
            if predicted and predicted == truth:
                tp += 1
            elif predicted:
                fp += 1
                if truth:
                    fn += 1
            elif truth:
                fn += 1
        out[name] = {
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "tp": tp, "fp": fp, "fn": fn,
        }  # fmt: skip
    out["status"] = f"{len(labels)} labelled pairs"
    return out

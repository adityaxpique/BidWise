"""Coverage proxy: share of obligation sentences covered by an anchored requirement."""

from __future__ import annotations

from typing import Any

from bidwise.dissect.pipeline import DissectResult


def coverage_summary(results: list[DissectResult], examples: int = 10) -> dict[str, Any]:
    total = sum(r.sweep.total for r in results)
    covered = sum(r.sweep.covered for r in results)
    missed = [s for r in results for s in r.sweep.possible_missed]
    return {
        "obligation_sentences": total,
        "covered": covered,
        "coverage": round(covered / total, 3) if total else None,
        "uncovered_examples": [
            f"{s.doc} p.{s.page}: {' '.join(s.text.split())}" for s in missed[:examples]
        ],
        "buyer_side_skipped": sum(len(r.sweep.buyer_side) for r in results),
    }

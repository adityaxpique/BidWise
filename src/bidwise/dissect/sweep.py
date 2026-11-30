"""Coverage sweep: every obligation sentence not overlapped by an anchored requirement."""

from __future__ import annotations

from dataclasses import dataclass, field

from bidwise.dissect.extract import SentenceRef, sentences
from bidwise.dissect.parse import ParsedDoc
from bidwise.dissect.text import has_obligation, is_buyer_obligation
from bidwise.models import Requirement


@dataclass
class SweepResult:
    total: int  # obligation sentences that could bind the tenderer
    covered: int
    possible_missed: list[SentenceRef] = field(default_factory=list)
    buyer_side: list[SentenceRef] = field(default_factory=list)  # listed, not counted

    @property
    def coverage(self) -> float:
        return 1.0 if self.total == 0 else self.covered / self.total


def _overlaps(s: SentenceRef, spans: dict[tuple[str, int], list[tuple[int, int]]]) -> bool:
    return any(a < s.end and s.start < b for a, b in spans.get((s.doc, s.page), []))


def sweep(docs: list[ParsedDoc], requirements: list[Requirement]) -> SweepResult:
    spans: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for r in requirements:
        for a in r.anchors:
            spans.setdefault((a.doc, a.page), []).append((a.start, a.end))
    result = SweepResult(total=0, covered=0)
    for doc in docs:
        for s in sentences(doc):
            if not has_obligation(s.text):
                continue
            if is_buyer_obligation(s.text):
                if not _overlaps(s, spans):
                    result.buyer_side.append(s)
                continue
            result.total += 1
            if _overlaps(s, spans):
                result.covered += 1
            else:
                result.possible_missed.append(s)
    return result

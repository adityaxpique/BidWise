"""Dissect pipeline: parse → extract (rules | llm) → anchor & verify → merge → sweep."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from bidwise.dissect.anchor import anchor_quote, verify
from bidwise.dissect.extract import Candidate, extract_rules
from bidwise.dissect.merge import merge
from bidwise.dissect.parse import ParsedDoc, parse_folder
from bidwise.dissect.sweep import SweepResult, sweep
from bidwise.models import Requirement

Extractor = Callable[[ParsedDoc], list[Candidate]]


@dataclass
class DissectResult:
    docs: list[ParsedDoc]
    requirements: list[Requirement]
    sweep: SweepResult
    candidates: int = 0
    dropped_unanchored: list[Candidate] = field(default_factory=list)
    merged: int = 0
    mode: str = "rules"
    llm_usage: dict[str, int] = field(default_factory=dict)

    @property
    def stats(self) -> dict[str, float | int]:
        by_kind: dict[str, int] = {}
        for r in self.requirements:
            by_kind[r.kind] = by_kind.get(r.kind, 0) + 1
        return {
            "documents": len(self.docs),
            "pages": sum(len(d.pages) for d in self.docs),
            "candidates": self.candidates,
            "dropped_unanchored": len(self.dropped_unanchored),
            "merged_duplicates": self.merged,
            "requirements": len(self.requirements),
            "coverage": round(self.sweep.coverage, 3),
            "possible_missed": len(self.sweep.possible_missed),
            **{f"kind_{k}": v for k, v in sorted(by_kind.items())},
        }


def anchor_candidates(
    candidates: list[Candidate], docs: list[ParsedDoc]
) -> tuple[list[Requirement], list[Candidate]]:
    """Turn candidates into requirements only if their quote is found verbatim (modulo whitespace)."""
    by_name = {d.name: d for d in docs}
    reqs: list[Requirement] = []
    dropped: list[Candidate] = []
    for c in candidates:
        doc = by_name.get(c.doc)
        anchor = None
        if doc is not None:
            pages = doc.page_texts()
            if c.page_hint:  # try the hinted page first
                pages = sorted(pages, key=lambda p: p[0] != c.page_hint)
            anchor = anchor_quote(c.quote, doc.name, pages)
        if anchor is None or not verify(anchor, by_name[c.doc].page(anchor.page).text):
            dropped.append(c)
            continue
        reqs.append(
            Requirement(
                req_id="",
                text=c.text,
                kind=c.kind,  # type: ignore[arg-type]
                category=c.category,  # type: ignore[arg-type]
                weight=c.weight,
                threshold=c.threshold,
                anchors=[anchor],
                confidence=c.confidence,
                extracted_by=c.extracted_by,  # type: ignore[arg-type]
                section=c.section or None,
            )
        )
    return reqs, dropped


def number(requirements: list[Requirement], docs: list[ParsedDoc]) -> list[Requirement]:
    order = {d.name: i for i, d in enumerate(docs)}
    requirements.sort(
        key=lambda r: (order.get(r.anchors[0].doc, 99), r.anchors[0].page, r.anchors[0].start)
    )
    for i, r in enumerate(requirements, 1):
        r.req_id = f"R{i:03d}"
    return requirements


def dissect_docs(
    docs: list[ParsedDoc], extractor: Extractor = extract_rules, mode: str = "rules"
) -> DissectResult:
    candidates = [c for doc in docs for c in extractor(doc)]
    reqs, dropped = anchor_candidates(candidates, docs)
    merged, folded = merge(reqs)
    merged = number(merged, docs)
    return DissectResult(
        docs=docs,
        requirements=merged,
        sweep=sweep(docs, merged),
        candidates=len(candidates),
        dropped_unanchored=dropped,
        merged=folded,
        mode=mode,
    )


def dissect_folder(
    folder: Path, extractor: Extractor = extract_rules, mode: str = "rules"
) -> DissectResult:
    return dissect_docs(parse_folder(folder), extractor, mode)


def dissect_llm(
    docs: list[ParsedDoc],
    llm,
    extract_model: str | None = None,
    classify_model: str | None = None,
    second_pass: bool = True,
) -> DissectResult:
    """LLM extraction, then (optionally) a second pass on the sentences the sweep flagged."""
    from bidwise.dissect.llm_extract import classify_missed, extract_llm

    result = dissect_docs(docs, extractor=lambda d: extract_llm(d, llm, extract_model), mode="llm")
    if second_pass and result.sweep.possible_missed:
        extra = classify_missed(result.sweep.possible_missed, llm, classify_model)
        if extra:
            reqs, dropped = anchor_candidates(extra, docs)
            merged, folded = merge(result.requirements + reqs)
            result.requirements = number(merged, docs)
            result.sweep = sweep(docs, result.requirements)
            result.candidates += len(extra)
            result.dropped_unanchored += dropped
            result.merged += folded
    result.llm_usage = llm.usage.as_dict()
    return result


def dissect(folder: Path, mode: str = "rules", llm=None, settings=None) -> DissectResult:
    """Entry point used by the CLI: `mode` is rules | llm."""
    docs = parse_folder(folder)
    if mode == "rules":
        return dissect_docs(docs)
    if llm is None:
        from bidwise.llm import get_llm

        llm = get_llm("auto", max_calls=getattr(settings, "llm_max_calls", None))
    return dissect_llm(
        docs,
        llm,
        extract_model=getattr(settings, "llm_extract_model", None),
        classify_model=getattr(settings, "llm_fast_model", None),
    )

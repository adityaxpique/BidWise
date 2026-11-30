"""Requirement extraction. Rules mode is the offline default and the baseline.

Both modes emit `Candidate`s with an exact supporting quote; the pipeline then anchors each
quote in the parsed page text and drops anything it can't verify.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from bidwise.dissect.parse import Block, ParsedDoc
from bidwise.dissect.rules import (
    PERCENT_RE,
    classify_category,
    classify_kind,
    extract_threshold,
    weight_cell,
)
from bidwise.dissect.text import has_obligation, is_buyer_obligation, split_sentences


@dataclass
class Candidate:
    doc: str
    quote: str
    text: str
    kind: str
    category: str
    threshold: dict[str, Any] | None = None
    weight: float | None = None
    confidence: float = 0.6
    extracted_by: str = "rules"
    section: str = ""
    page_hint: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class SentenceRef:
    doc: str
    page: int
    start: int
    end: int
    text: str
    section: str


def sentences(doc: ParsedDoc) -> list[SentenceRef]:
    """Every sentence in paragraph blocks, with page offsets and section context."""
    out = []
    for b in doc.blocks:
        if b.kind != "paragraph":
            continue
        for s in split_sentences(b.text, offset=b.start):
            out.append(SentenceRef(doc.name, b.page, s.start, s.end, s.text, b.section))
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


INFO_RE = re.compile(r"will be for a period of|contract (?:term|duration) (?:is|will be)", re.I)


def rules_from_sentence(s: SentenceRef) -> Candidate | None:
    text = _clean(s.text)
    if not has_obligation(text) and not INFO_RE.search(text):
        return None
    if is_buyer_obligation(text):
        return None
    kind = classify_kind(text)
    category = classify_category(text, kind)
    threshold = extract_threshold(text, kind, category)
    confidence = 0.75 if threshold else 0.6
    return Candidate(
        doc=s.doc, quote=s.text, text=text, kind=kind, category=category,
        threshold=threshold, confidence=confidence, section=s.section, page_hint=s.page,
    )  # fmt: skip


# ---------------------------------------------------------------- award-criteria tables


def _table_groups(doc: ParsedDoc) -> list[list[Block]]:
    groups: dict[int, list[Block]] = {}
    for b in doc.blocks:
        if b.kind == "table_row" and b.table_id is not None:
            groups.setdefault(b.table_id, []).append(b)
    return list(groups.values())


def award_rows_from_tables(doc: ParsedDoc) -> list[Candidate]:
    """A table whose weights column sums to ~100 is an award-criteria table."""
    out = []
    for rows in _table_groups(doc):
        ncols = max(len(r.cells) for r in rows)
        for col in range(1, ncols):
            weights = [weight_cell(r.cells[col]) if col < len(r.cells) else None for r in rows]
            body = [
                (r, w)
                for r, w in zip(rows, weights, strict=True)
                if w is not None and not _is_total(r)
            ]
            if len(body) < 2:
                continue
            total = sum(w for _, w in body)
            if not 95 <= total <= 105:
                continue
            for r, w in body:
                name = r.cells[0]
                out.append(_award_candidate(doc.name, r.text, name, w, r.section, r.page, 0.85))
            break
    return out


def _is_total(row: Block) -> bool:
    return bool(row.cells) and row.cells[0].strip().lower() in ("total", "totals", "overall total")


AWARD_LINE_RE = re.compile(
    r"^(?P<name>[A-Z][^\n%]{2,80}?)\s+(?P<w>\d{1,3}(?:\.\d+)?)\s?%(?:\s+\d+)?\s*$"
)


def award_rows_from_lines(doc: ParsedDoc) -> list[Candidate]:
    """Fallback for PDFs where no table was detected: consecutive 'Name 40% 400' lines."""
    out = []
    for page in doc.pages:
        run: list[tuple[str, str, float]] = []
        for line in page.text.split("\n") + [""]:
            m = AWARD_LINE_RE.match(line.strip())
            if m and m.group("name").strip().lower() not in ("total",):
                run.append((line.strip(), m.group("name").strip(), float(m.group("w"))))
                continue
            if len(run) >= 2 and 95 <= sum(w for *_, w in run) <= 105:
                out += [
                    _award_candidate(doc.name, q, n, w, "", page.number, 0.7) for q, n, w in run
                ]
            if not (m and m.group("name").strip().lower() == "total"):
                run = []
    return out


def _award_candidate(
    doc: str, quote: str, name: str, weight: float, section: str, page: int, conf: float
) -> Candidate:
    category = "pricing" if re.search(r"\b(price|cost|pricing)\b", name, re.I) else "technical"
    return Candidate(
        doc=doc, quote=quote, text=f"Award criterion: {name} ({weight:g}%)", kind="award_criterion",
        category=category, weight=weight, confidence=conf, section=section, page_hint=page,
        meta={"criterion": name},
    )  # fmt: skip


def extract_rules(doc: ParsedDoc) -> list[Candidate]:
    out = [c for s in sentences(doc) if (c := rules_from_sentence(s))]
    awards = award_rows_from_tables(doc)
    if not awards:
        awards = award_rows_from_lines(doc)
    return out + awards


def percent_values(text: str) -> list[float]:
    return [float(m.group(1)) for m in PERCENT_RE.finditer(text)]

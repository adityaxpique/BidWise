"""LLM requirement extraction (structured output) and the second pass over sweep misses.

The FakeLLM gets rules-backed handlers for both tasks, so this code path is exercised in
offline tests; with an API key the same code calls Claude.
"""

from __future__ import annotations

import json
import re
from typing import Any

from bidwise.dissect.chunk import chunk_document
from bidwise.dissect.extract import (
    AWARD_LINE_RE,
    Candidate,
    SentenceRef,
    rules_from_sentence,
)
from bidwise.dissect.parse import ParsedDoc
from bidwise.dissect.text import has_obligation, is_buyer_obligation, split_sentences
from bidwise.llm import LLM
from bidwise.llm.fake import register_default
from bidwise.models import CATEGORIES, KINDS

EXTRACT_TASK = "extract_requirements"
CLASSIFY_TASK = "classify_sentence"

_NULLABLE_STR = {"type": ["string", "null"]}
_NULLABLE_NUM = {"type": ["number", "null"]}
THRESHOLD_SCHEMA = {
    "type": ["object", "null"],
    "additionalProperties": False,
    "properties": {
        "type": {
            "type": "string",
            "enum": [
                "min_turnover", "insurance", "certification", "references", "min_experience_years",
                "page_limit", "file_format", "deadline", "clarification_deadline", "tax_clearance",
                "vetting", "data_residency", "standard", "service_level", "min_quality_score",
                "contract_duration", "other",
            ],
        },
        "amount": _NULLABLE_NUM, "currency": _NULLABLE_STR, "years": _NULLABLE_NUM,
        "count": _NULLABLE_NUM, "within_years": _NULLABLE_NUM, "insurance_type": _NULLABLE_STR,
        "name": _NULLABLE_STR, "pages": _NULLABLE_NUM, "datetime": _NULLABLE_STR,
        "percent": _NULLABLE_NUM,
    },
    "required": [
        "type", "amount", "currency", "years", "count", "within_years", "insurance_type",
        "name", "pages", "datetime", "percent",
    ],
}  # fmt: skip
EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "quote": {"type": "string"},
                    "statement": {"type": "string"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "weight": _NULLABLE_NUM,
                    "page": {"type": ["integer", "null"]},
                    "threshold": THRESHOLD_SCHEMA,
                },
                "required": [
                    "quote",
                    "statement",
                    "kind",
                    "category",
                    "weight",
                    "page",
                    "threshold",
                ],
            },
        }
    },
    "required": ["requirements"],
}
CLASSIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "is_requirement": {"type": "boolean"},
        "kind": {"type": "string", "enum": list(KINDS)},
        "category": {"type": "string", "enum": list(CATEGORIES)},
    },
    "required": ["is_requirement", "kind", "category"],
}

EXTRACT_SYSTEM = """You extract requirements from public tender documents for a small company deciding whether to bid.

Return every requirement that binds the TENDERER (bidder, supplier, contractor), including ones phrased informally ("we expect", "has to", "is a precondition", "will not progress"). Do not return obligations of the buyer/contracting authority/evaluation committee, background, or general information.

For each requirement:
- quote: copy the shortest contiguous span of the chunk text that states the requirement, character for character (it will be machine-checked as an exact substring; do not paraphrase, fix typos or join separate lines' words differently). Usually one full sentence. Do not include the "[page N]" or "[table row]" markers.
- statement: a short normalised restatement.
- kind: pass_fail (must be met or the bid fails: eligibility, financial/insurance minimums, certifications, references, mandatory technical/staffing conditions), award_criterion (a scored criterion; give its weight in percent), submission_rule (format, page limits, portal, language, pricing format), deadline (tender or clarification deadline), information (contract duration, value, other facts a bidder must know).
- category: one of the allowed categories.
- threshold: structured data when the text states one (turnover amount and years, insurance type and amount, certification name like "ISO 27001", number of references and years, years of experience, page limit, file format, deadline as ISO 8601 datetime). Otherwise null.
- page: the number from the nearest preceding [page N] marker.

For award-criteria tables, return one award_criterion per scored row (not the Total row), with the row's text as quote.
If the chunk contains no requirements, return an empty list."""

CLASSIFY_SYSTEM = """You classify one sentence from a public tender document. is_requirement is true only if the sentence imposes an obligation, condition or deadline on the TENDERER (not on the buyer). Give its kind and category."""


# ---------------------------------------------------------------- real extraction


def _threshold(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if not raw:
        return None
    clean = {k: v for k, v in raw.items() if v is not None}
    for k in ("years", "count", "within_years", "pages"):
        if isinstance(clean.get(k), float) and clean[k].is_integer():
            clean[k] = int(clean[k])
    return clean if clean.get("type") else None


def extract_llm(doc: ParsedDoc, llm: LLM, model: str | None = None) -> list[Candidate]:
    out = []
    for chunk in chunk_document(doc):
        user = f"Document: {doc.name}\nSection: {chunk.section}\n<chunk>\n{chunk.text}\n</chunk>"
        result = llm.complete_json(EXTRACT_TASK, EXTRACT_SYSTEM, user, EXTRACT_SCHEMA, model=model)
        for item in result.data.get("requirements", []):
            quote = (item.get("quote") or "").strip()
            if not quote:
                continue
            out.append(
                Candidate(
                    doc=doc.name,
                    quote=quote,
                    text=item.get("statement") or quote,
                    kind=item.get("kind", "pass_fail"),
                    category=item.get("category", "other"),
                    threshold=_threshold(item.get("threshold")),
                    weight=item.get("weight"),
                    confidence=0.8,
                    extracted_by="llm",
                    section=chunk.section,
                    page_hint=item.get("page") or (chunk.pages[0] if chunk.pages else None),
                )
            )
    return out


def classify_missed(
    sentences: list[SentenceRef], llm: LLM, model: str | None = None
) -> list[Candidate]:
    """Second pass: ask the model about each sentence the sweep flagged."""
    out = []
    for s in sentences:
        result = llm.complete_json(
            CLASSIFY_TASK, CLASSIFY_SYSTEM, s.text, CLASSIFY_SCHEMA, model=model
        )
        if not result.data.get("is_requirement"):
            continue
        out.append(
            Candidate(
                doc=s.doc, quote=s.text, text=re.sub(r"\s+", " ", s.text).strip(),
                kind=result.data.get("kind", "pass_fail"), category=result.data.get("category", "other"),
                confidence=0.65, extracted_by="llm", section=s.section, page_hint=s.page,
            )
        )  # fmt: skip
    return out


# ---------------------------------------------------------------- FakeLLM handlers


def _fake_extract(_system: str, user: str) -> dict[str, Any]:
    """Rules-backed stand-in: same JSON shape the real model returns."""
    m = re.search(r"<chunk>\n(.*)\n</chunk>", user, re.S)
    text = m.group(1) if m else user
    out = []
    page = None
    for line in text.split("\n"):
        if pm := re.fullmatch(r"\[page (\d+)\]", line.strip()):
            page = int(pm.group(1))
            continue
        if line.startswith("[table row] "):
            row = line[len("[table row] ") :].split("  (", 1)[0]
            cells = re.split(r"\s+\|\s+|\s{2,}", row)
            am = AWARD_LINE_RE.match(row.replace(" | ", " ")) if cells else None
            if am and am.group("name").strip().lower() != "total":
                out.append(
                    _item(
                        row,
                        f"Award criterion: {am.group('name').strip()}",
                        "award_criterion",
                        "technical",
                        float(am.group("w")),
                        page,
                        None,
                    )
                )
            continue
        for s in split_sentences(line):
            cand = rules_from_sentence(SentenceRef("", page or 0, s.start, s.end, s.text, ""))
            if cand:
                out.append(
                    _item(s.text, cand.text, cand.kind, cand.category, None, page, cand.threshold)
                )
    return {"requirements": out}


def _item(
    quote: str,
    statement: str,
    kind: str,
    category: str,
    weight: float | None,
    page: int | None,
    threshold: dict | None,
) -> dict[str, Any]:
    return {"quote": quote, "statement": statement, "kind": kind, "category": category, "weight": weight, "page": page, "threshold": threshold}  # fmt: skip


def _fake_classify(_system: str, user: str) -> dict[str, Any]:
    from bidwise.dissect.rules import classify_category, classify_kind

    is_req = has_obligation(user) and not is_buyer_obligation(user)
    kind = classify_kind(user)
    return {"is_requirement": is_req, "kind": kind, "category": classify_category(user, kind)}


register_default(EXTRACT_TASK, _fake_extract)
register_default(CLASSIFY_TASK, _fake_classify)


def dumps_usage(llm: LLM) -> str:
    return json.dumps(llm.usage.as_dict())

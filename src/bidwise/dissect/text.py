"""Sentence segmentation with character offsets, and the obligation patterns we look for."""

from __future__ import annotations

import re
from dataclasses import dataclass

ABBREVIATIONS = {
    "e.g", "i.e", "etc", "no", "nos", "st", "ltd", "approx", "incl", "min", "max", "ref", "fig",
    "para", "sect", "vs", "co", "dept", "mr", "mrs", "ms", "dr", "art", "reg", "cl", "pp", "p",
}  # fmt: skip

_BOUNDARY = re.compile(r"[.!?](?=[\s\"')\]]|$)|\n\s*\n")

# Obligation language. Broad on purpose: the sweep uses it to find anything that might bind.
MODAL_RE = re.compile(
    r"\b(must|shall|is required|are required|required to|is mandatory|are mandatory|mandatory|"
    r"will be excluded|will be eliminated|will be disqualified|will be rejected|"
    r"will not be (?:accepted|considered|evaluated)|only tenderers|pass\s?/\s?fail|"
    r"condition of (?:participation|contract|award)|no later than|not later than|"
    r"not less than|no less than|at least|a minimum of|minimum (?:annual )?turnover|"
    r"will be required to|is a requirement|are expected to|closing date|deadline for|"
    r"prerequisite|not permitted|not allowed|needs? to (?:be|have|hold|provide|submit|demonstrate)|"
    r"(?:is|are) to be|cannot be (?:awarded|accepted|considered)|due by|please confirm|we expect|"
    r"should (?:accompany|be (?:submitted|provided|included|enclosed))|or fewer)\b"
    r"|(?:€|£)\s?[\d,.]+\s*(?:minimum|or more|or above)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Sentence:
    start: int
    end: int
    text: str


def _is_abbreviation(text: str, dot: int) -> bool:
    """True when the '.' at `dot` ends an abbreviation or sits inside a number (1.5, 3.2.1)."""
    m = re.search(r"([A-Za-z][A-Za-z.]*)$", text[max(0, dot - 12) : dot])
    if m and m.group(1).lower().rstrip(".") in ABBREVIATIONS:
        return True
    before = text[dot - 1] if dot > 0 else ""
    after = text[dot + 1] if dot + 1 < len(text) else ""
    return before.isdigit() and after.isdigit()


def split_sentences(text: str, offset: int = 0) -> list[Sentence]:
    """Split a block of text into sentences, keeping offsets relative to the page."""
    out: list[Sentence] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        end = m.end()
        if m.group(0) == "." and _is_abbreviation(text, m.start()):
            continue
        _emit(text, start, end, offset, out)
        start = end
    _emit(text, start, len(text), offset, out)
    return out


def _emit(text: str, start: int, end: int, offset: int, out: list[Sentence]) -> None:
    chunk = text[start:end]
    stripped = chunk.strip()
    if len(stripped) < 3:
        return
    lead = len(chunk) - len(chunk.lstrip())
    s = start + lead
    out.append(Sentence(offset + s, offset + s + len(stripped), stripped))


def has_obligation(text: str) -> bool:
    return bool(MODAL_RE.search(text))


BUYER_SUBJECT_RE = re.compile(
    r"^\s*(?:the\s+)?(?:contracting\s+authority|authority|evaluation\s+(?:committee|panel|team)|"
    r"client|council|buyer|board|department|purchaser|we)\b",
    re.IGNORECASE,
)


BUYER_MODAL_RE = re.compile(
    r"^\W*(?:the\s+)?[\w\s]{0,40}?\b(must|shall|will|may|reserves|is required|intends)\b",
    re.IGNORECASE,
)


def is_buyer_obligation(text: str) -> bool:
    """'The evaluation committee shall...' binds the buyer, not the tenderer.

    The buyer must be the grammatical subject of the modal: 'We expect the project manager
    to...' is a requirement on the tenderer, not on the buyer.
    """
    if not BUYER_SUBJECT_RE.search(text):
        return False
    subject_end = BUYER_SUBJECT_RE.search(text).end()
    if not re.match(
        r"\s+(?:\w+\s+){0,2}?(must|shall|will|may|reserves|is|are|intends)\b",
        text[subject_end:],
        re.IGNORECASE,
    ):
        return False
    return not re.search(
        r"\b(tenderers?|bidders?|candidates?|suppliers?|contractors?)\s+(must|shall|will)",
        text,
        re.IGNORECASE,
    )

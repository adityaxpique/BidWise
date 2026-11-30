"""Rules: classify a requirement sentence (kind, category) and pull structured thresholds."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20,
}  # fmt: skip
NUM = r"(\d+|" + "|".join(NUMBER_WORDS) + r")"
MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], 1)}  # fmt: skip

MONEY_RE = re.compile(
    r"(?:€|EUR\s?|euro\s?|£|GBP\s?)\s?(\d{1,3}(?:[,\s]\d{3})+|\d+(?:\.\d+)?)\s*(m\b|million|k\b)?",
    re.IGNORECASE,
)
ISO_RE = re.compile(r"\bISO(?:/IEC)?\s?(\d{4,5})\b", re.IGNORECASE)
DATE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(MONTHS) + r")\s+(\d{4})\b", re.IGNORECASE
)
NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
TIME_RE = re.compile(r"\b(\d{1,2})[:.](\d{2})\b|\b(12)\s*(?:noon|midday)\b", re.IGNORECASE)
PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?%")

KIND_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "deadline",
        re.compile(
            r"closing date|deadline|no later than|not later than|received by|submitted by|late tenders|due by",
            re.I,
        ),
    ),
    (
        "submission_rule",
        re.compile(
            r"\bpages?\b|page limit|font|\bformat\b|\bpdf\b|portal|postbox|submitted electronically|"
            r"hard cop|english|irish language|in english|quoted in euro|exclusive of vat|pricing schedule|"
            r"word count|\bwords\b|file size|upload",
            re.I,
        ),
    ),  # fmt: skip
    (
        "information",
        re.compile(
            r"will be for a period|contract (?:term|period|duration) (?:is|will be)|estimated (?:contract )?value",
            re.I,
        ),
    ),
]

CATEGORY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("insurance", re.compile(r"insurance|indemnity|liability", re.I)),
    (
        "financial_standing",
        re.compile(
            r"turnover|financial standing|audited accounts|credit rating|balance sheet", re.I
        ),
    ),
    (
        "eligibility",
        re.compile(
            r"tax clearance|espd|exclusion|declaration|form of tender|collusion|conflict of interest|registered|regulation 57",
            re.I,
        ),
    ),
    ("certification", re.compile(r"\biso\b|certif|accredit|cyber essentials", re.I)),
    (
        "staffing",
        re.compile(
            r"project manager|personnel|staff\b|vetting|vetted|\bcvs?\b|key person|team member|qualified",
            re.I,
        ),
    ),
    (
        "experience_references",
        re.compile(
            r"reference|similar (?:nature|contracts|services|projects)|comparable|track record|case stud",
            re.I,
        ),
    ),
    (
        "timeline",
        re.compile(
            r"closing date|deadline|no later than|period of|commence|\b\d{1,2}:\d{2}\b", re.I
        ),
    ),
    ("pricing", re.compile(r"\bprices?\b|pricing|\bvat\b|\bcosts?\b|rates", re.I)),
    (
        "submission_format",
        re.compile(r"\bpages?\b|format|pdf|portal|postbox|language|english|font|upload", re.I),
    ),
    (
        "technical",
        re.compile(
            r"solution|system|hosted|hosting|data|availability|wcag|security|accessib|software|service level|interface|integrat",
            re.I,
        ),
    ),
]


def classify_kind(text: str) -> str:
    for kind, pattern in KIND_RULES:
        if pattern.search(text):
            if kind == "deadline" and not (
                DATE_RE.search(text) or TIME_RE.search(text) or "late" in text.lower()
            ):
                continue
            return kind
    return "pass_fail"


def classify_category(text: str, kind: str | None = None) -> str:
    if kind == "deadline":
        return "timeline"
    for category, pattern in CATEGORY_RULES:
        if pattern.search(text):
            if kind == "submission_rule" and category in (
                "staffing",
                "technical",
                "experience_references",
            ):
                continue
            return category
    return "submission_format" if kind == "submission_rule" else "other"


# ---------------------------------------------------------------- thresholds


def _num(token: str) -> int:
    return int(token) if token.isdigit() else NUMBER_WORDS[token.lower()]


def parse_money(text: str) -> float | None:
    m = MONEY_RE.search(text)
    if not m:
        return None
    value = float(re.sub(r"[,\s]", "", m.group(1)))
    unit = (m.group(2) or "").lower()
    if unit in ("m", "million"):
        value *= 1_000_000
    elif unit == "k":
        value *= 1000
    return value


def parse_datetime(text: str) -> datetime | None:
    m = DATE_RE.search(text)
    if m:
        day, month, year = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
    elif m := NUMERIC_DATE_RE.search(text):
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        return None
    hour, minute = 23, 59
    t = TIME_RE.search(text)
    if t:
        if t.group(3):
            hour, minute = 12, 0
        else:
            hour, minute = int(t.group(1)), int(t.group(2))
    try:
        return datetime(year, month, day, hour % 24, minute % 60)
    except ValueError:
        return None


def insurance_type(text: str) -> str | None:
    t = text.lower()
    if "public liability" in t:
        return "public_liability"
    if "employer" in t:
        return "employers_liability"
    if "professional indemnity" in t:
        return "professional_indemnity"
    if "product liability" in t:
        return "product_liability"
    return "unspecified" if "insurance" in t else None


def extract_threshold(text: str, kind: str, category: str) -> dict[str, Any] | None:
    t = text.lower()
    if kind == "deadline":
        dt = parse_datetime(text)
        key = "clarification_deadline" if "clarification" in t else "deadline"
        return {"type": key, "datetime": dt.isoformat()} if dt else None
    if category == "financial_standing" and "turnover" in t:
        amount = parse_money(text)
        years = re.search(NUM + r"\s+(?:\(\d+\)\s+)?(?:financial\s+|full\s+)?years", t)
        if amount:
            return {"type": "min_turnover", "amount": amount, "currency": "EUR",
                    "years": _num(years.group(1)) if years else 1}  # fmt: skip
    if category == "insurance":
        amount = parse_money(text)
        if amount:
            return {
                "type": "insurance",
                "insurance_type": insurance_type(text),
                "amount": amount,
                "currency": "EUR",
            }
    if category == "certification" and (m := ISO_RE.search(text)):
        return {"type": "certification", "name": f"ISO {m.group(1)}"}
    if category == "experience_references" and "reference" in t:
        count = re.search(
            NUM + r"\s+(?:\(\d+\)\s+)?(?:client\s+|satisfactory\s+|relevant\s+)?references", t
        )
        within = re.search(r"(?:last|past|previous)\s+" + NUM + r"\s+years", t)
        if count:
            return {"type": "references", "count": _num(count.group(1)),
                    "within_years": _num(within.group(1)) if within else None}  # fmt: skip
    if category == "staffing" and (
        m := re.search(
            NUM + r"\s+years'?\s+(?:of\s+)?(?:relevant\s+)?(?:project management\s+)?experience", t
        )
    ):
        return {"type": "min_experience_years", "years": _num(m.group(1))}
    if kind == "submission_rule" and (m := re.search(r"(\d+)\s+(?:a4\s+)?pages?", t)):
        return {"type": "page_limit", "pages": int(m.group(1))}
    if kind == "submission_rule" and re.search(r"\bpdf\b", t):
        return {"type": "file_format", "format": "PDF"}
    if "tax clearance" in t:
        return {"type": "tax_clearance"}
    if "vetting" in t or "vetted" in t:
        return {"type": "vetting"}
    if "economic area" in t or re.search(r"\beea\b", t):
        return {"type": "data_residency", "region": "EEA"}
    if "wcag" in t:
        return {"type": "standard", "name": "WCAG 2.1 AA"}
    if "availability" in t and (m := PERCENT_RE.search(text)):
        return {"type": "service_level", "availability": m.group(0).replace(" ", "")}
    if re.search(r"marks|score", t) and (m := PERCENT_RE.search(text)):
        return {"type": "min_quality_score", "percent": float(m.group(1))}
    if kind == "information" and (m := re.search(NUM + r"\s+years", t)):
        return {"type": "contract_duration", "years": _num(m.group(1))}
    return None


def weight_cell(cell: str) -> float | None:
    m = re.fullmatch(r"\s*(\d{1,3}(?:\.\d+)?)\s*%?\s*(?:marks)?\s*", cell or "")
    if not m:
        return None
    return float(m.group(1))

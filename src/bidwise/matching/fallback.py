"""Minimal stand-in for Tributary's public API (same names and signatures).

Used only if `tributary` can't be installed. Scoring is a weighted average of rapidfuzz
similarities with simple token blocking; no Fellegi-Sunter, no learned weights.
"""

from __future__ import annotations

import re
import unicodedata
from types import SimpleNamespace
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field
from rapidfuzz import fuzz

Decision = Literal["match", "possible", "no_match"]

_LEGAL = [
    "designated activity company", "company limited by guarantee", "public limited company",
    "unlimited company", "limited", "ltd", "dac", "plc", "clg", "uc", "ulc", "teoranta", "teo",
    "llp", "inc", "llc", "co", "company",
]  # fmt: skip
_TRADING_RE = re.compile(r"\s+(?:t/a|ta|trading as)\s+", re.IGNORECASE)


class OrgName(BaseModel):
    registered: str
    trading: str | None = None


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _clean(text: str) -> str:
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_suffix(text: str) -> str:
    changed = True
    while changed:
        changed = False
        for suffix in _LEGAL:
            if text.endswith(" " + suffix):
                text = text[: -len(suffix) - 1].strip()
                changed = True
    return text


def org_name(value: str | None) -> OrgName | None:
    if not value or not str(value).strip():
        return None
    text = fold(str(value))
    text = re.sub(r"\b([a-z])\.(?=[a-z]\.)", r"\1", text)
    parts = _TRADING_RE.split(text, maxsplit=1)
    registered = _strip_suffix(_clean(parts[0]))
    trading = _strip_suffix(_clean(parts[1])) if len(parts) > 1 else None
    if not registered and trading:
        registered, trading = trading, None
    return OrgName(registered=registered, trading=trading or None)


normalise = SimpleNamespace(org_name=org_name, fold=fold, OrgName=OrgName)


class FieldRule(BaseModel):
    query: str
    reference: str | None = None
    comparator: str = "jaro_winkler"
    weight: float = 1.0
    optional: bool = False

    @property
    def ref_column(self) -> str:
        return self.reference or self.query


class MatchConfig(BaseModel):
    fields: list[FieldRule]
    blocking: list[str] = Field(default_factory=list)
    method: Literal["fellegi_sunter", "weighted", "lr"] = "weighted"
    upper: float = 0.85
    lower: float = 0.55
    top_k: int = 3
    region: str = "IE"
    max_block: int = 1000


class MatchCandidate(BaseModel):
    reference_id: Any
    score: float


class MatchResult(BaseModel):
    query_id: Any
    reference_id: Any | None
    score: float
    decision: Decision
    candidates: list[MatchCandidate] = Field(default_factory=list)
    features: dict[str, float | None] = Field(default_factory=dict)
    explanation: str = ""


def _norm(comparator: str, value: Any) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if comparator == "org_name":
        parsed = org_name(str(value))
        return parsed.registered if parsed else None
    return _clean(fold(str(value))) or None


def _sim(comparator: str, a: str | None, b: str | None) -> float | None:
    if a is None or b is None:
        return None
    if comparator == "exact":
        return float(a == b)
    if comparator in ("org_name", "token_set"):
        return fuzz.token_set_ratio(a, b) / 100 * 0.5 + fuzz.ratio(a, b) / 100 * 0.5
    return fuzz.WRatio(a, b) / 100


def match_to_reference(
    query_df: pd.DataFrame,
    reference_df: pd.DataFrame,
    config: MatchConfig,
    query_id: str | None = None,
    reference_id: str | None = None,
    labels: list[tuple[Any, Any, bool]] | None = None,
) -> list[MatchResult]:
    rules = config.fields
    q_ids = query_df[query_id].tolist() if query_id else query_df.index.tolist()
    r_ids = reference_df[reference_id].tolist() if reference_id else reference_df.index.tolist()
    q_vals = [
        [_norm(r.comparator, row.get(r.query)) for r in rules] for _, row in query_df.iterrows()
    ]
    r_vals = [
        [_norm(r.comparator, row.get(r.ref_column)) for r in rules]
        for _, row in reference_df.iterrows()
    ]
    index: dict[str, set[int]] = {}
    for j, vals in enumerate(r_vals):
        for tok in (vals[0] or "").split():
            index.setdefault(tok, set()).add(j)
    results = []
    for i, qid in enumerate(q_ids):
        cands: set[int] = set()
        for tok in (q_vals[i][0] or "").split():
            block = index.get(tok, set())
            if len(block) <= config.max_block:
                cands |= block
        scored = []
        for j in cands:
            num = den = 0.0
            feats = {}
            for k, rule in enumerate(rules):
                s = _sim(rule.comparator, q_vals[i][k], r_vals[j][k])
                if s is None and not rule.optional:
                    s = 0.0
                feats[rule.query] = s
                if s is not None:
                    num += rule.weight * s
                    den += rule.weight
            scored.append((num / den if den else 0.0, j, feats))
        scored.sort(key=lambda t: -t[0])
        if not scored:
            results.append(
                MatchResult(query_id=qid, reference_id=None, score=0.0, decision="no_match",
                            explanation="no candidate shared a name token")
            )  # fmt: skip
            continue
        best, j, feats = scored[0]
        decision: Decision = (
            "match" if best >= config.upper else "possible" if best >= config.lower else "no_match"
        )
        results.append(
            MatchResult(
                query_id=qid,
                reference_id=r_ids[j] if decision != "no_match" else None,
                score=round(best, 4),
                decision=decision,
                candidates=[
                    MatchCandidate(reference_id=r_ids[jj], score=round(s, 4))
                    for s, jj, _ in scored[: config.top_k]
                ],
                features=feats,
                explanation=f"fallback weighted: {best:.3f} -> {decision}",
            )
        )
    return results

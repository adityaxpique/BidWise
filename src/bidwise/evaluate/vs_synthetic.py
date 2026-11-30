"""Precision/recall of extraction against synthetic answer keys, by kind and category."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bidwise.dissect.anchor import anchor_quote, norm
from bidwise.dissect.pipeline import DissectResult
from bidwise.models import Requirement
from bidwise.synth.tender_docs import KeyRequirement, load_answer_key


@dataclass
class PackScore:
    tender_id: str
    key: list[KeyRequirement]
    matched: dict[str, list[str]]  # key_id -> req_ids
    true_positive_reqs: set[str]
    total_reqs: int
    kind_correct: int = 0
    threshold_checked: int = 0
    threshold_correct: int = 0
    missed: list[KeyRequirement] = field(default_factory=list)
    false_positives: list[Requirement] = field(default_factory=list)


def _criterion_name(r: Requirement) -> str:
    text = r.text.removeprefix("Award criterion: ")
    return norm(text.rsplit(" (", 1)[0]).lower()


def _threshold_matches(key: dict[str, Any], got: dict[str, Any] | None) -> bool:
    if not got or got.get("type") != key.get("type"):
        return False
    for field_name, value in key.items():
        if field_name in ("currency",):
            continue
        if field_name == "datetime":
            if str(got.get("datetime", ""))[:16] != str(value)[:16]:
                return False
        elif got.get(field_name) != value:
            return False
    return True


def score_pack(result: DissectResult, folder: Path) -> PackScore:
    key = load_answer_key(folder)
    docs = {d.name: d for d in result.docs}
    matched: dict[str, list[str]] = {}
    tp_reqs: set[str] = set()
    for k in key:
        hits: list[Requirement] = []
        if k.kind == "award_criterion":
            hits = [
                r
                for r in result.requirements
                if r.kind == "award_criterion" and _criterion_name(r) == norm(k.text).lower()
            ]
        else:
            doc = docs.get(k.doc)
            span = anchor_quote(k.text, k.doc, doc.page_texts()) if doc else None
            if span:
                hits = [
                    r for r in result.requirements
                    if any(a.doc == span.doc and a.page == span.page and a.start < span.end and span.start < a.end for a in r.anchors)
                ]  # fmt: skip
        matched[k.key_id] = [r.req_id for r in hits]
        tp_reqs.update(r.req_id for r in hits)
    score = PackScore(folder.name, key, matched, tp_reqs, len(result.requirements))
    by_id = {r.req_id: r for r in result.requirements}
    for k in key:
        hits = [by_id[i] for i in matched[k.key_id]]
        if not hits:
            score.missed.append(k)
            continue
        if any(h.kind == k.kind for h in hits):
            score.kind_correct += 1
        if k.threshold:
            score.threshold_checked += 1
            if any(_threshold_matches(k.threshold, h.threshold) for h in hits):
                score.threshold_correct += 1
    score.false_positives = [r for r in result.requirements if r.req_id not in tp_reqs]
    return score


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 3) if b else None


def summarise(scores: list[PackScore]) -> dict[str, Any]:
    keys = [(s, k) for s in scores for k in s.key]
    found = sum(1 for s, k in keys if s.matched[k.key_id])
    by_kind: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_cat: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_pool: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for s, k in keys:
        by_pool[k.phrasing][0] += int(bool(s.matched[k.key_id]))
        by_pool[k.phrasing][1] += 1
        hit = int(bool(s.matched[k.key_id]))
        by_kind[k.kind][0] += hit
        by_kind[k.kind][1] += 1
        by_cat[k.category][0] += hit
        by_cat[k.category][1] += 1
    buried = [(s, k) for s, k in keys if k.buried]
    total_reqs = sum(s.total_reqs for s in scores)
    tp = sum(len(s.true_positive_reqs) for s in scores)
    matched_keys = found or 1
    return {
        "packs": len(scores),
        "key_requirements": len(keys),
        "extracted": total_reqs,
        "recall": _ratio(found, len(keys)),
        "precision": _ratio(tp, total_reqs),
        "pass_fail_recall": _ratio(*by_kind.get("pass_fail", [0, 0])),
        "buried_recall": _ratio(sum(1 for s, k in buried if s.matched[k.key_id]), len(buried)),
        "kind_accuracy": _ratio(sum(s.kind_correct for s in scores), matched_keys),
        "threshold_accuracy": _ratio(
            sum(s.threshold_correct for s in scores), sum(s.threshold_checked for s in scores)
        ),
        "recall_by_kind": {k: _ratio(*v) for k, v in sorted(by_kind.items())},
        "recall_by_category": {k: _ratio(*v) for k, v in sorted(by_cat.items())},
        "recall_by_phrasing": {
            k: {"recall": _ratio(*v), "n": v[1]} for k, v in sorted(by_pool.items())
        },
    }

"""Rich TUIs for labelling supplier→CRO match pairs and gold requirements.

Both loops take an `ask` callable (defaults to Rich's Prompt.ask) so tests can drive them.
Labels are appended to JSONL files, so a session can stop and resume at any point.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.prompt import Prompt
from rich.table import Table

from bidwise.market.resolve import Resolution

Ask = Callable[..., str]
TODO = Path("labels/matches_todo.jsonl")
MATCH_LABELS = Path("labels/matches.jsonl")
GOLD_DIR = Path("labels/gold")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- match pairs


def _band(r: Resolution) -> str:
    if r.method == "id":
        return "id"
    if r.score >= 0.92:
        return "high"
    if r.score >= 0.8:
        return "possible"
    if r.score >= 0.6:
        return "near-miss"
    return "low"


def stratified_sample(
    resolutions: list[Resolution], n: int = 200, seed: int = 7
) -> list[dict[str, Any]]:
    """Sample across score bands so labels measure both precision and recall. Items with no
    candidates can't be labelled against the register and are skipped."""
    rng = random.Random(seed)
    usable = [r for r in resolutions if r.candidates or r.method == "id"]
    bands: dict[str, list[Resolution]] = {}
    for r in usable:
        bands.setdefault(_band(r), []).append(r)
    for items in bands.values():
        rng.shuffle(items)
    picked: list[Resolution] = []
    per_band = max(1, n // max(1, len(bands)))
    for items in bands.values():
        picked += items[:per_band]
    leftovers = [r for items in bands.values() for r in items[per_band:]]
    rng.shuffle(leftovers)
    picked += leftovers[: max(0, n - len(picked))]
    return [
        {
            "supplier_name": r.supplier_name,
            "member_name": r.member_name,
            "band": _band(r),
            "decision": r.decision,
            "score": r.score,
            "predicted": r.company_num,
            "candidates": r.candidates[:3],
        }
        for r in picked[:n]
    ]


def write_todo(items: list[dict[str, Any]], path: Path = TODO) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8"
    )
    return path


def label_matches(
    todo: Path = TODO,
    out: Path = MATCH_LABELS,
    ask: Ask = Prompt.ask,
    console: Console | None = None,
) -> int:
    """Show each supplier with its top-3 CRO candidates; record the correct one (or none)."""
    console = console or Console()
    done = {(r["supplier_name"], r["member_name"]) for r in read_jsonl(out)}
    items = [i for i in read_jsonl(todo) if (i["supplier_name"], i["member_name"]) not in done]
    labelled = 0
    for n, item in enumerate(items, 1):
        table = Table(
            title=f"[{n}/{len(items)}] {item['member_name']}  (published as: {item['supplier_name']})"
        )
        table.add_column("#")
        table.add_column("CRO company")
        table.add_column("Number")
        table.add_column("Status")
        table.add_column("Score", justify="right")
        for i, c in enumerate(item["candidates"], 1):
            table.add_row(
                str(i), c["name"], c["company_num"], c.get("status", ""), f"{c['score']:.2f}"
            )
        console.print(table)
        choices = [str(i) for i in range(1, len(item["candidates"]) + 1)] + ["n", "s", "q"]
        answer = ask(
            "Correct company? number, n = none of these, s = skip, q = quit",
            choices=choices,
            default="s",
        )
        if answer == "q":
            break
        if answer == "s":
            continue
        chosen = None if answer == "n" else item["candidates"][int(answer) - 1]["company_num"]
        append_jsonl(out, {
            "supplier_name": item["supplier_name"], "member_name": item["member_name"],
            "company_num": chosen, "labelled_at": datetime.now().isoformat(timespec="seconds"),
        })  # fmt: skip
        labelled += 1
    return labelled


# ---------------------------------------------------------------- gold requirements


def label_requirements(
    folder: Path,
    out: Path | None = None,
    ask: Ask = Prompt.ask,
    console: Console | None = None,
    all_sentences: bool = False,
) -> int:
    """Walk the tender's sentences (obligation sentences and extracted ones by default) and
    record whether each is a tenderer requirement, with kind and category."""
    from bidwise.dissect.extract import sentences
    from bidwise.dissect.pipeline import dissect_folder
    from bidwise.dissect.text import has_obligation
    from bidwise.models import CATEGORIES, KINDS

    console = console or Console()
    out = out or GOLD_DIR / f"{folder.name}.jsonl"
    result = dissect_folder(folder)
    spans = {(a.doc, a.page, a.start, a.end): r for r in result.requirements for a in r.anchors}
    done = {(r["doc"], r["page"], r["start"]) for r in read_jsonl(out)}
    queue = []
    for doc in result.docs:
        for s in sentences(doc):
            proposed = next(
                (
                    r
                    for (d, p, a, b), r in spans.items()
                    if d == s.doc and p == s.page and a < s.end and s.start < b
                ),
                None,
            )
            if (all_sentences or proposed or has_obligation(s.text)) and (
                s.doc,
                s.page,
                s.start,
            ) not in done:
                queue.append((s, proposed))
    labelled = 0
    for n, (s, proposed) in enumerate(queue, 1):
        hint = f"proposed: {proposed.kind} / {proposed.category}" if proposed else "not extracted"
        console.print(
            f"\n[bold][{n}/{len(queue)}][/] {s.doc} p.{s.page}  [dim]{hint}[/]\n{' '.join(s.text.split())}"
        )
        answer = ask("Tenderer requirement? y = yes (accept proposal), e = yes (edit), n = no, s = skip, q = quit",
                     choices=["y", "e", "n", "s", "q"], default="y" if proposed else "n")  # fmt: skip
        if answer == "q":
            break
        if answer == "s":
            continue
        row = {"doc": s.doc, "page": s.page, "start": s.start, "end": s.end, "text": s.text,
               "is_requirement": answer in ("y", "e"), "kind": None, "category": None}  # fmt: skip
        if answer == "y" and proposed:
            row["kind"], row["category"] = proposed.kind, proposed.category
        elif answer in ("y", "e"):
            row["kind"] = ask(
                "kind", choices=list(KINDS), default=proposed.kind if proposed else "pass_fail"
            )
            row["category"] = ask(
                "category",
                choices=list(CATEGORIES),
                default=proposed.category if proposed else "other",
            )
        append_jsonl(out, row)
        labelled += 1
    return labelled

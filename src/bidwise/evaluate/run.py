"""Evaluation runners used by `bidwise evaluate ...`; each writes JSON + Markdown to reports/evaluation/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bidwise.dissect.parse import parse_folder
from bidwise.dissect.pipeline import dissect_docs, dissect_llm
from bidwise.evaluate.coverage import coverage_summary
from bidwise.evaluate.vs_synthetic import score_pack, summarise
from bidwise.synth.tender_docs import generate

OUT = Path("reports/evaluation")


def ensure_packs(seeds: list[int], root: Path = Path("data/synthetic")) -> list[Path]:
    folders = []
    for seed in seeds:
        folder = root / f"synth-{seed:03d}"
        key = folder / "answer_key.json"
        if not key.exists() or "phrasing" not in key.read_text(encoding="utf-8"):
            generate(seed, folder)
        folders.append(folder)
    return folders


def run_synthetic(
    seeds: list[int],
    llm=None,
    extract_model=None,
    classify_model=None,
    root: Path = Path("data/synthetic"),
    out: Path = OUT,
) -> dict[str, Any]:
    """Rules always; LLM too when an LLM is given (rules vs LLM comparison). The LLM column
    is labelled with the backend, so a FakeLLM run reads 'llm (fake)'."""
    folders = ensure_packs(seeds, root)
    report: dict[str, Any] = {}
    llm_label = f"llm ({getattr(llm, 'name', 'llm').replace('cached:', '')})"
    modes = [("rules", None)] + ([(llm_label, llm)] if llm is not None else [])
    for mode, model in modes:
        scores, results = [], []
        for folder in folders:
            docs = parse_folder(folder)
            result = (
                dissect_docs(docs)
                if model is None
                else dissect_llm(docs, model, extract_model, classify_model)
            )
            results.append(result)
            scores.append(score_pack(result, folder))
        summary = summarise(scores)
        summary["coverage"] = coverage_summary(results)
        summary["dropped_unanchored"] = sum(len(r.dropped_unanchored) for r in results)
        if model is not None:
            summary["cost"] = model.usage.as_dict()
        report[mode] = summary
    write("synthetic", report, out)
    return report


def write(name: str, data: dict[str, Any], out: Path = OUT) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return out / f"{name}.json"


def synthetic_markdown(report: dict[str, Any]) -> str:
    """A compact table for the README and the console."""
    modes = list(report)
    rows = [
        ("Packs", "packs"), ("Key requirements", "key_requirements"), ("Extracted", "extracted"),
        ("Recall", "recall"), ("Precision", "precision"), ("**Pass/fail recall**", "pass_fail_recall"),
        ("Buried-item recall", "buried_recall"), ("Kind accuracy", "kind_accuracy"),
        ("Threshold accuracy", "threshold_accuracy"),
    ]  # fmt: skip
    lines = ["| Metric | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for label, key in rows:
        lines.append(f"| {label} | " + " | ".join(str(report[m].get(key)) for m in modes) + " |")
    for pool in ("standard", "hard_a", "hard_b"):
        vals = [report[m]["recall_by_phrasing"].get(pool, {}) for m in modes]
        lines.append(
            f"| Recall, {pool} phrasing | "
            + " | ".join(f"{v.get('recall')} (n={v.get('n')})" for v in vals)
            + " |"
        )
    lines.append(
        "| Coverage proxy | "
        + " | ".join(str(report[m]["coverage"]["coverage"]) for m in modes)
        + " |"
    )
    return "\n".join(lines)

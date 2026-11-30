import json

from bidwise.dissect.pipeline import dissect
from bidwise.evaluate.coverage import coverage_summary
from bidwise.evaluate.run import run_synthetic, synthetic_markdown
from bidwise.evaluate.vs_ted import compare_criteria, evaluate_ted
from bidwise.ingest.store import Store
from bidwise.llm import FakeLLM
from bidwise.models import Criterion, Notice
from bidwise.synth.tender_docs import generate, load_answer_key


def _ted_criteria(folder):
    out = []
    for k in load_answer_key(folder):
        if k.kind == "award_criterion":
            is_price = k.text in ("Price", "Cost")
            out.append(
                Criterion(
                    kind="award",
                    type="price" if is_price else "quality",
                    name=None if is_price else k.text,
                    weight=k.weight,
                )
            )
    return out


def test_compare_criteria_matches_names_and_price_type(tmp_path):
    folder = generate(5, tmp_path / "synth-005")
    result = dissect(folder)
    extracted = [r for r in result.requirements if r.kind == "award_criterion"]
    ted = _ted_criteria(folder)
    pairs = compare_criteria(ted, extracted)
    assert len(pairs) == len(ted)
    assert all(abs(c.weight - r.weight) < 0.01 for c, r in pairs)


def test_evaluate_ted_with_a_local_document_folder(tmp_path):
    root = tmp_path / "manual"
    folder = generate(6, root / "999999-2026")
    store = Store(":memory:")
    store.upsert_notices(
        [Notice(notice_id="999999-2026", source="ted", title="t", criteria=_ted_criteria(folder))]
    )
    summary = evaluate_ted(store, roots=(root,))
    assert summary["with_documents"] == 1
    assert summary["criteria_recall"] == 1.0 and summary["weight_match_accuracy"] == 1.0


def test_evaluate_ted_without_documents_explains_what_to_do(tmp_path):
    store = Store(":memory:")
    store.upsert_notices(
        [
            Notice(
                notice_id="1-2026",
                source="ted",
                title="t",
                criteria=[Criterion(kind="award", type="price", weight=100)],
            )
        ]
    )
    summary = evaluate_ted(store, roots=(tmp_path,))
    assert summary["with_documents"] == 0 and "data/manual" in summary["status"]


def test_run_synthetic_rules_vs_fake_llm(tmp_path):
    report = run_synthetic([1, 2], FakeLLM(), root=tmp_path / "packs", out=tmp_path / "eval")
    assert set(report) == {"rules", "llm (fake)"}
    assert report["rules"]["pass_fail_recall"] is not None
    assert report["llm (fake)"]["cost"]["calls"] > 0
    table = synthetic_markdown(report)
    assert "Pass/fail recall" in table and "hard_b" in table
    assert json.loads((tmp_path / "eval/synthetic.json").read_text(encoding="utf-8"))


def test_coverage_summary(tmp_path):
    folder = generate(8, tmp_path / "p")
    summary = coverage_summary([dissect(folder)])
    assert summary["obligation_sentences"] > 10 and 0 <= summary["coverage"] <= 1

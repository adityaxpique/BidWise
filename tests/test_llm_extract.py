from pathlib import Path

import pytest

from bidwise.dissect.chunk import chunk_document
from bidwise.dissect.llm_extract import EXTRACT_TASK, _fake_extract
from bidwise.dissect.parse import parse_folder
from bidwise.dissect.pipeline import dissect, dissect_docs, dissect_llm
from bidwise.llm import CachedLLM, FakeLLM, LLMCache
from bidwise.synth.tender_docs import generate


@pytest.fixture(scope="module")
def pack(tmp_path_factory) -> Path:
    return generate(2, tmp_path_factory.mktemp("p") / "synth-002")


def test_chunks_respect_sections_and_mark_pages(pack):
    doc = parse_folder(pack)[0]
    chunks = chunk_document(doc, max_chars=800)
    assert len(chunks) >= 2
    assert all(c.text.startswith("[page ") for c in chunks)
    assert "[page 2]" in "\n".join(c.text for c in chunks)


def test_modes_are_switchable_offline(pack):
    rules = dissect(pack, mode="rules")
    llm = dissect(pack, mode="llm", llm=FakeLLM())
    assert rules.mode == "rules" and llm.mode == "llm"
    assert {r.extracted_by for r in llm.requirements} == {"llm"}
    assert llm.llm_usage["calls"] >= len(llm.docs)
    assert len(llm.requirements) == len(rules.requirements)


def test_llm_hallucinated_quotes_are_dropped(pack):
    def inventive(system, user):
        data = _fake_extract(system, user)
        data["requirements"].append(
            {"quote": "Tenderers must have offices on the Moon.", "statement": "moon office",
             "kind": "pass_fail", "category": "other", "weight": None, "page": 1, "threshold": None}
        )  # fmt: skip
        return data

    result = dissect_llm(parse_folder(pack), FakeLLM({EXTRACT_TASK: inventive}), second_pass=False)
    assert len(result.dropped_unanchored) == len(result.docs)
    assert not any("Moon" in r.text for r in result.requirements)


def test_second_pass_recovers_sentences_the_first_pass_missed(pack):
    def forgetful(system, user):
        data = _fake_extract(system, user)
        data["requirements"] = [
            r for r in data["requirements"] if "turnover" not in r["quote"].lower()
        ]
        return data

    docs = parse_folder(pack)
    first_only = dissect_llm(docs, FakeLLM({EXTRACT_TASK: forgetful}), second_pass=False)
    with_second = dissect_llm(docs, FakeLLM({EXTRACT_TASK: forgetful}), second_pass=True)
    assert not any("turnover" in r.text.lower() for r in first_only.requirements)
    assert any("turnover" in r.anchors[0].quote.lower() for r in with_second.requirements)
    assert with_second.sweep.coverage > first_only.sweep.coverage


def test_cached_llm_reuses_results(pack, tmp_path):
    docs = parse_folder(pack)
    cache = LLMCache(tmp_path / "c.sqlite")
    first = CachedLLM(FakeLLM(), cache)
    dissect_llm(docs, first, second_pass=False)
    second = CachedLLM(FakeLLM(), cache)
    dissect_llm(docs, second, second_pass=False)
    assert first.usage.calls > 0 and second.usage.calls == 0
    assert second.usage.cache_hits == first.usage.calls


def test_rules_and_fake_llm_agree(pack):
    docs = parse_folder(pack)
    a = {r.anchors[0].quote for r in dissect_docs(docs).requirements}
    b = {r.anchors[0].quote for r in dissect_llm(docs, FakeLLM()).requirements}
    assert a == b

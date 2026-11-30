import json

from bidwise.synth.tender_docs import build_pack, generate, load_answer_key


def test_pack_is_deterministic_per_seed():
    _, meta_a, pack_a = build_pack(3)
    _, meta_b, pack_b = build_pack(3)
    assert meta_a == meta_b
    assert [k.text for k in pack_a.key] == [k.text for k in pack_b.key]
    _, _, pack_c = build_pack(4)
    assert [k.text for k in pack_a.key] != [k.text for k in pack_c.key]


def test_answer_key_has_required_shapes():
    _, meta, pack = build_pack(5)
    kinds = {k.kind for k in pack.key}
    assert {"pass_fail", "award_criterion", "submission_rule", "deadline"} <= kinds
    award = [k for k in pack.key if k.kind == "award_criterion"]
    assert abs(sum(k.weight for k in award) - 100) < 0.01
    types = {(k.threshold or {}).get("type") for k in pack.key}
    assert {"min_turnover", "insurance", "page_limit", "references", "certification"} <= types
    assert any(k.buried for k in pack.key)
    assert len(meta["documents"]) == 4


def test_phrasing_varies_across_seeds():
    turnover_sentences = set()
    for seed in range(1, 15):
        _, _, pack = build_pack(seed)
        k = next(k for k in pack.key if (k.threshold or {}).get("type") == "min_turnover")
        turnover_sentences.add(k.text.split(" of ")[0])
    assert len(turnover_sentences) >= 3


def test_generate_writes_documents_and_key(tmp_path):
    folder = generate(7, tmp_path / "pack")
    names = {p.name for p in folder.iterdir()}
    assert "answer_key.json" in names
    assert any(n.endswith(".pdf") for n in names) and any(n.endswith(".docx") for n in names)
    data = json.loads((folder / "answer_key.json").read_text(encoding="utf-8"))
    assert data["synthetic"] is True
    assert len(load_answer_key(folder)) == len(data["requirements"])


def test_pdf_bytes_are_reproducible(tmp_path):
    a = generate(9, tmp_path / "a")
    b = generate(9, tmp_path / "b")
    for pdf in a.glob("*.pdf"):
        assert pdf.read_bytes() == (b / pdf.name).read_bytes()

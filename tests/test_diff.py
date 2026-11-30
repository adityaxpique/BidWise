from bidwise.dissect.diff import diff_requirements
from bidwise.models import Anchor, Requirement


def r(text, kind="pass_fail", threshold=None, weight=None):
    a = Anchor(doc="d.pdf", page=1, start=0, end=len(text), quote=text)
    return Requirement(
        req_id="", text=text, kind=kind, threshold=threshold, weight=weight, anchors=[a]
    )


def test_diff_detects_changed_thresholds_weights_added_and_removed():
    old = [
        r(
            "Turnover of €500,000 required.",
            threshold={"type": "min_turnover", "amount": 500000, "years": 2},
        ),
        r("Award criterion: Price (40%)", kind="award_criterion", weight=40),
        r(
            "Tenderers must hold ISO 9001 certification.",
            threshold={"type": "certification", "name": "ISO 9001"},
        ),
        r("All staff must be Garda vetted."),
    ]
    new = [
        r(
            "Turnover of €750,000 required.",
            threshold={"type": "min_turnover", "amount": 750000, "years": 2},
        ),
        r("Award criterion: Price (30%)", kind="award_criterion", weight=30),
        r("All staff must be Garda vetted."),
        r("The solution must comply with WCAG 2.1 AA."),
    ]
    d = diff_requirements(old, new)
    changed = {c.old.text: c.detail for c in d.of("changed")}
    assert (
        "500000" in changed["Turnover of €500,000 required."]
        and "750000" in changed["Turnover of €500,000 required."]
    )
    assert changed["Award criterion: Price (40%)"] == "weight 40% -> 30%"
    assert [c.old.text for c in d.of("removed")] == ["Tenderers must hold ISO 9001 certification."]
    assert [c.new.text for c in d.of("added")] == ["The solution must comply with WCAG 2.1 AA."]
    assert d.unchanged == 1

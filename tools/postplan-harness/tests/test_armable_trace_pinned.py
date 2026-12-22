"""Arming condition (5) with trace-pinned evidence.

The evidence lifts the golden hold only when its value from harness.trace_pinned is
"ok" and no raw JSB capture changed. Any other shape keeps the hold.
"""
from harness.armable import evaluate
from harness.classify import classify

from tests.test_armable import inputs

GOLDEN = "engine/internal/sim/testdata/golden.json"
SEEDS = "engine/internal/sim/testdata/golden_seeds.sha256"
CAPTURE = "engine/testdata/jsb-captures/foul-roll.jsonl"
GO_FILE = "engine/internal/sim/foul.go"


def _holds(decision):
    return {c.number for c in decision.holds}


def _cond(decision, number):
    return next(c for c in decision.conditions if c.number == number)


def _golden_inputs(evidence="ok", files=(GO_FILE, GOLDEN), **kw):
    cls = classify(list(files), "")
    return inputs(classification=cls, trace_pinned_evidence=evidence, **kw)


def test_c5_lifted_by_trace_pinned_ok():
    decision = evaluate(_golden_inputs())
    c5 = _cond(decision, 5)
    assert not c5.blocked
    assert c5.warning == "golden change cleared by trace-pinned evidence (harness.trace_pinned)"
    assert 5 not in _holds(decision)


def test_trace_pinned_ok_arms_the_golden_change():
    decision = evaluate(_golden_inputs())
    assert decision.armed
    assert not decision.holds


def test_c5_held_when_evidence_not_ok():
    for evidence in ("test-fail", "unchecked", "evidence-missing", "not-applicable"):
        inp = _golden_inputs(evidence=evidence)
        decision = evaluate(inp)
        assert not decision.armed
        assert 5 in _holds(decision), evidence
        assert _cond(decision, 5).reason == "golden snapshot changed in headless mode"


def test_golden_seeds_only_triggers_c5():
    cls = classify([GO_FILE, SEEDS], "")
    assert cls.golden_changed
    decision = evaluate(inputs(classification=cls))
    assert _holds(decision) == {5}
    assert _cond(decision, 5).reason == "golden snapshot changed in headless mode"


def test_golden_seeds_only_interactive_warns():
    cls = classify([SEEDS], "")
    decision = evaluate(inputs(classification=cls, headless=False))
    assert not _cond(decision, 5).blocked
    assert _cond(decision, 5).warning


def test_capture_dir_change_triggers_c5_and_is_not_liftable():
    cls = classify([CAPTURE], "")
    assert cls.jsb_capture_changed and not cls.golden_changed
    held = evaluate(inputs(classification=cls))
    assert _holds(held) == {5}
    assert _cond(held, 5).reason == "JSB capture changed in headless mode"
    inp = _golden_inputs(files=(GO_FILE, GOLDEN, CAPTURE))
    decision = evaluate(inp)
    assert _cond(decision, 5).reason == "golden snapshot and JSB capture changed in headless mode"
    assert not decision.armed
    assert 5 in _holds(decision)


def test_unrelated_engine_file_is_not_golden():
    cls = classify([GO_FILE], "")
    assert not cls.golden_changed and not cls.jsb_capture_changed
    assert 5 not in _holds(evaluate(inputs(classification=cls)))

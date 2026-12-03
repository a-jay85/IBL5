"""Phase 6.5 condition (18): the Merge danger door. Only a well-formed two-way line arms.

The shell twin is `pr_merge_danger_hold` in `bin/lib/pr-armable.sh`, exercised by
`bin/test-postplan-arm-conditions` (run_cond18)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.armable import ArmInputs, evaluate
from harness.state import Classification

from harness import merge_danger as md
from harness.gate_backtest import _ARMING_PATHS, detect_gate_changes
from tests.test_armable import BODY_CLEARED, _CHARACTERIZATION_FIXTURES, inputs
from tests.test_merge_danger import _clear, _derive


def _cond(decision, number):
    return next(c for c in decision.conditions if c.number == number)


def test_two_way_state_does_not_block():
    d = evaluate(inputs(merge_danger_state="TWO-WAY"))
    assert d.armed
    assert not _cond(d, 18).blocked


def test_one_way_state_blocks_condition_18():
    d = evaluate(inputs(merge_danger_state="ONE-WAY"))
    assert not d.armed
    assert {c.number for c in d.holds} == {18}
    assert _cond(d, 18).reason == "state=ONE-WAY"


@pytest.mark.parametrize("state", ["MISSING", "MALFORMED", "UNREADABLE", "default"])
def test_missing_malformed_unreadable_block(state):
    if state == "default":
        inp = ArmInputs(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                        classification=Classification(), findings=[], unresolved_conformance=[], exec_mutations_holding=(), exec_mutations_tree_suspect=False, plan_checks_holding=(),
                        phase5_status="pass", plan_auto_merge_false=False, headless=True,
                        dep_state_lookup=lambda n: "MERGED", fidelity_verdict="READY",
                        unresolved_findings=[], conflict_resolved=False)   # merge_danger_state omitted
        expected = "MISSING"
    else:
        inp = inputs(merge_danger_state=state)
        expected = state
    d = evaluate(inp)
    assert not d.armed
    assert 18 in {c.number for c in d.holds}
    assert _cond(d, 18).reason == f"state={expected}"


_BASES = [("armed-base", {})] + [(f[0], f[1]) for f in _CHARACTERIZATION_FIXTURES]


@pytest.mark.parametrize("label,kwargs", _BASES, ids=[b[0] for b in _BASES])
def test_conditions_1_to_17_unchanged_by_new_field(label, kwargs):
    two = evaluate(inputs(**kwargs, merge_danger_state="TWO-WAY"))
    one = evaluate(inputs(**kwargs, merge_danger_state="ONE-WAY"))
    # The second-reviewer note differs by design: a lone (10) is a candidate, (10)+(18) is not.
    def _early(d):
        return [(c.number, c.blocked, c.warning, c.reason.split("; second reviewer:")[0])
                for c in d.conditions if c.number != 18]
    early_two = _early(two)
    early_one = _early(one)
    assert early_two == early_one
    assert [c.number for c in two.conditions if c.number == 18] == [18]
    assert not _cond(two, 18).blocked and _cond(one, 18).blocked
    # the new entry can only add a hold, never clear one
    assert {c.number for c in two.holds} <= {c.number for c in one.holds}
    assert one.armed is False


def test_arming_paths_include_ui_classifier():
    path = "bin/lib/ui-change-classifier.sh"
    assert path in _ARMING_PATHS
    d = _derive([("M", path)])
    assert d.door == "two-way"
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers
    two_way_body = "**Merge danger:** Door: two-way · Blast radius: module · Why: twenty chars of reason here"
    state = md.classify_with_floor(two_way_body, d)
    assert state == "SELF-GOVERNING"
    decision = evaluate(inputs(merge_danger_state=state))
    assert not decision.armed
    assert _cond(decision, 18).blocked
    assert _cond(decision, 18).reason == "state=SELF-GOVERNING"


_ADDED_ARMING_PATHS = (
    "tools/postplan-harness/harness/labels.py",
    "tools/postplan-harness/harness/merge_danger.py",
    "tools/postplan-harness/harness/workflow_scope.py",
    "tools/postplan-harness/harness/external_scope.py",
    "tools/postplan-harness/harness/sql_comments.py",
    "tools/postplan-harness/harness/rebuildable.py",
    "tools/postplan-harness/harness/arming_replay.py",
    "tools/postplan-harness/harness/gate_backtest.py",
    "bin/text-hold-recheck",
    "bin/lib/text-hold-recheck.sh",
    ".github/workflows/text-hold-recheck.yml",
    ".github/workflows/text-hold-recheck-run.yml",
    "bin/lib/armed-push-recheck.sh",
    ".github/workflows/armed-push-recheck.yml",
)


@pytest.mark.parametrize("path", _ADDED_ARMING_PATHS)
def test_added_arming_paths_set_self_governing(path):
    assert path in _ARMING_PATHS
    d = _derive([("M", path)])
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers


@pytest.mark.parametrize("path", [
    "tools/postplan-harness/harness/state.py",
    "tools/postplan-harness/harness/manual_rows.py",
    "bin/text-hold-recheck-extra",
])
def test_unlisted_harness_module_is_not_self_governing(path):
    # Exact-path match: a helper on the allowlist and a lookalike name stay out.
    d = _derive([("M", path)])
    assert d.self_governing is False
    assert not any(t.startswith("arming-path:") for t in d.triggers)


def test_rearm_bin_path_is_arming_harness_not_replayable():
    [g] = detect_gate_changes([("M", "bin/text-hold-recheck")], lambda p: None, {})
    assert (g.kind, g.state) == ("arming-harness", "not-replayable")


def test_rearm_workflow_path_stays_ci_workflow():
    [g] = detect_gate_changes([("M", ".github/workflows/text-hold-recheck.yml")], lambda p: None, {})
    assert g.kind == "ci-workflow"


@pytest.mark.parametrize("path", [
    ".claude/agents/pr-second-reviewer.md",
    ".claude/review-shared/_engineering-principles.md",
])
def test_review_seat_prose_alone_is_a_held_arming_change(path):
    changed = [("M", path)]
    gates = detect_gate_changes(changed, lambda p: None, {})
    assert [(g.path, g.kind, g.state) for g in gates] == [(path, "arming-harness", "not-replayable")]
    # No gate changes passed, so the trigger must come from the _ARMING_PATHS listing. A replay
    # that would clear everything must not drop it.
    d = md.derive_merge_danger(changed, "", [], lambda p: None, replay=_clear)
    assert d.door == "two-way"
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers
    assert d.replay_note.startswith("replay not run (")
    two_way_body = "**Merge danger:** Door: two-way · Blast radius: module · Why: twenty chars of reason here"
    state = md.classify_with_floor(two_way_body, _derive(changed, gates=gates))
    assert state == "SELF-GOVERNING"
    decision = evaluate(inputs(merge_danger_state=state))
    assert not decision.armed
    assert _cond(decision, 18).blocked

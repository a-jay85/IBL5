"""Arming condition (22) and the LiveGh.pr_merge_auto outcome guard (ADR-0336)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import outcome_verdict
from harness.adapters import ghad
from harness.adapters.ghad import LiveGh
from harness.armable import ArmInputs, evaluate
from harness.state import Classification, HarnessError

BODY_CLEARED = "## Summary\nx\n\n## Manual Testing\n\nNo manual testing needed — covered.\n"
BEHAVIOR = ["ibl5/classes/Trade/TradeService.php"]
HEAD = "0123456789abcdef0123456789abcdef01234567"


def inputs(files=BEHAVIOR, **kw):
    base = dict(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                classification=Classification(files=list(files)), unresolved_conformance=[],
                exec_mutations_holding=(), exec_mutations_tree_suspect=False,
                plan_checks_holding=(), phase5_status="pass", plan_auto_merge_false=False,
                headless=True, dep_state_lookup=lambda n: "MERGED", review_terminal="READY",
                unresolved_findings=[], conflict_resolved=False, merge_danger_state="TWO-WAY")
    base.update(kw)
    return ArmInputs(**base)


def _c22(decision):
    return [c for c in decision.conditions if c.number == 22]


def _assert_holds_on(state):
    d = evaluate(inputs(outcome_state=state))
    (c,) = _c22(d)
    assert c.blocked and not d.armed
    assert f"outcome verdict is {state} on this head" in c.reason
    assert "the outcome bot must report Works first" in c.reason


def test_condition_22_holds_on_missing():
    # The default is "missing": a caller that never sets the field holds.
    d = evaluate(inputs())
    (c,) = _c22(d)
    assert c.blocked and not d.armed
    assert "outcome verdict is missing on this head" in c.reason


def test_condition_22_holds_on_stale():
    _assert_holds_on("stale")


def test_condition_22_holds_on_could_not_check():
    _assert_holds_on("could-not-check")


def test_condition_22_holds_on_broken_and_garbled():
    _assert_holds_on("broken")
    _assert_holds_on("garbled")


def test_condition_22_passes_on_works():
    d = evaluate(inputs(outcome_state="works"))
    (c,) = _c22(d)
    assert not c.blocked
    assert d.armed


@pytest.mark.parametrize("state", ["works", "broken", "could-not-check", "missing", "stale"])
def test_condition_22_plan_blind_arms_only_on_works(state):
    """A plan-blind PR (no plan, so no plan token or auto_merge value) gets no looser rule."""
    d = evaluate(inputs(outcome_state=state, plan_auto_merge_value=None, plan_hold_triggers=()))
    (c,) = _c22(d)
    assert c.blocked is (state != "works")
    assert d.armed is (state == "works")


def test_condition_22_skips_docs_only():
    d = evaluate(inputs(files=["ibl5/docs/x.md", "bin/check-plan"], outcome_state="missing"))
    (c,) = _c22(d)
    assert not c.blocked


def _live(tmp_path, monkeypatch, files, state):
    gh = LiveGh(str(tmp_path / "out"), str(tmp_path), "b")
    calls = []

    def fake_gh(*args, input_text=None):
        calls.append(args)
        if args[:2] == ("pr", "view"):
            return HEAD + "\n"
        return ""
    monkeypatch.setattr(gh, "_gh", fake_gh)
    monkeypatch.setattr(outcome_verdict, "changed_files", lambda pr, gh="gh": list(files))
    monkeypatch.setattr(outcome_verdict, "state_for_pr", lambda pr, head, gh="gh": state)
    return gh, calls


@pytest.mark.parametrize("state", ["missing", "stale", "broken", "could-not-check", "garbled"])
def test_pr_merge_auto_refuses_non_works(tmp_path, monkeypatch, state):
    gh, calls = _live(tmp_path, monkeypatch, BEHAVIOR, state)
    with pytest.raises(HarnessError) as ei:
        gh.pr_merge_auto(7)
    assert "outcome-hold" in str(ei.value)
    assert not any(a[:2] == ("pr", "merge") for a in calls)
    assert not any(a.get("action") == "pr_merge_auto" for a in gh.actions())


def test_pr_merge_auto_arms_on_works(tmp_path, monkeypatch):
    gh, calls = _live(tmp_path, monkeypatch, BEHAVIOR, "works")
    gh.pr_merge_auto(7)
    assert ("pr", "merge", "7", "--squash", "--auto") in calls


def test_pr_merge_auto_skips_docs_only(tmp_path, monkeypatch):
    gh, calls = _live(tmp_path, monkeypatch, ["ibl5/docs/a.md"], "missing")
    gh.pr_merge_auto(7)
    assert ("pr", "merge", "7", "--squash", "--auto") in calls


def test_pr_merge_auto_raises_on_file_read_failure(tmp_path, monkeypatch):
    gh, calls = _live(tmp_path, monkeypatch, BEHAVIOR, "works")

    def boom(pr, gh="gh"):
        raise outcome_verdict.OutcomeFetchError("api down")
    monkeypatch.setattr(outcome_verdict, "changed_files", boom)
    with pytest.raises(HarnessError):
        gh.pr_merge_auto(7)
    assert not any(a[:2] == ("pr", "merge") for a in calls)


def _armed_live(tmp_path, monkeypatch, files, state):
    """A LiveGh whose PR is already armed: `_arm_open_pr` never calls pr_merge_auto."""
    import runner
    gh, calls = _live(tmp_path, monkeypatch, files, state)
    disarms = []
    monkeypatch.setattr(gh, "pr_auto_merge_armed", lambda pr: not disarms)
    monkeypatch.setattr(gh, "pr_disable_auto_merge", lambda pr: disarms.append(pr))
    monkeypatch.setattr(runner.review_done, "gate_state",
                        lambda gh, pr, log: {"state": "pass", "why": "test"})
    lines = []
    ok = runner._arm_open_pr(gh, 7, lines.append, verdict="READY", source="test",
                             slim={"held": False, "important": 0, "degraded": False, "why": ""})
    return ok, disarms, calls, "\n".join(lines)


@pytest.mark.parametrize("state", ["broken", "could-not-check", "stale", "missing"])
def test_already_armed_pr_is_disarmed_without_works(tmp_path, monkeypatch, state):
    ok, disarms, calls, log = _armed_live(tmp_path, monkeypatch, BEHAVIOR, state)
    assert ok is False and disarms == [7]
    assert "OUTCOME HOLD on armed PR #7" in log
    assert not any(a[:2] == ("pr", "merge") for a in calls)


def test_already_armed_pr_stays_armed_on_works(tmp_path, monkeypatch):
    ok, disarms, _, _ = _armed_live(tmp_path, monkeypatch, BEHAVIOR, "works")
    assert ok is True and disarms == []


def test_already_armed_docs_only_pr_stays_armed(tmp_path, monkeypatch):
    ok, disarms, _, _ = _armed_live(tmp_path, monkeypatch, ["ibl5/docs/a.md"], "missing")
    assert ok is True and disarms == []

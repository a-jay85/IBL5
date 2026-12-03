import os
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.gitad import LiveGit
from harness.armable import (ArmInputs, SENTINEL_RE, dep_numbers, evaluate, resolve_owner_label, ui_hold,
                             manual_testing_clearance, all_rows_ticked)
from harness import removed_guards
from harness.classify import _neutralize_checkboxes
from harness.classify import classify, GOLDEN_PATH as CLS_GOLDEN_PATH, JSB_CAPTURE_PREFIX
from harness.manual_rows import ManualRow, _assert_no_sentinel, render_rows
from harness.state import Classification, Finding, HarnessError

BODY_CLEARED = "## Summary\nx\n\n## Manual Testing\n\nNo manual testing needed — covered.\n"
BODY_HELD = "## Summary\nx\n\n## Manual Testing\n\n- [ ] eyeball the layout\n"


def inputs(**kw):
    base = dict(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                classification=Classification(files=["ibl5/classes/Trade/TradeService.php"]), findings=[], unresolved_conformance=[], exec_mutations_holding=(), exec_mutations_tree_suspect=False, plan_checks_holding=(),
                phase5_status="pass", plan_auto_merge_false=False, headless=True,
                dep_state_lookup=lambda n: "MERGED", fidelity_verdict="READY",
                unresolved_findings=[], conflict_resolved=False, merge_danger_state="TWO-WAY",
                removed_guards_holds=[])
    base.update(kw)
    return ArmInputs(**base)


def test_clearance_states():
    assert manual_testing_clearance(BODY_CLEARED) == "CLEARED"
    assert manual_testing_clearance(BODY_HELD) == "HELD"
    assert manual_testing_clearance("## Summary\nonly\n") == "UNKNOWN"


def test_all_pass_arms():
    d = evaluate(inputs())
    assert d.armed and not d.holds


def test_each_condition_blocks():
    cases = [
        inputs(pr_body=BODY_HELD),                                          # (1)
        inputs(findings=[Finding("code-review", "A", "f.php", 1, "bug", 85)]),  # (2)
        inputs(unresolved_conformance=["MISSING: t.php"]),                  # (3)
        inputs(phase5_status="fail"),                                       # (4)
        inputs(classification=Classification(golden_changed=True, files=["ibl5/classes/Trade/TradeService.php"])),         # (5) headless
        inputs(dep_state_lookup=lambda n: "OPEN",
               pr_body=BODY_CLEARED + "\nDepends-on: #1400\n"),             # (6)
        inputs(plan_auto_merge_false=True),                                 # (7)
        inputs(classification=Classification(files=["ibl5/design/input.css"])),                      # (8)
        inputs(llm_safety_holds=["new UI needs visual judgment"]),          # (9)
        inputs(pr_labels=["pipeline-authored"]),                            # (10)
    ]
    for i, inp in enumerate(cases, 1):
        d = evaluate(inp)
        assert not d.armed, f"condition {i} should block"
        assert any(c.number == i for c in d.holds), f"condition {i} not the blocker"


def test_fail_closed_on_unknown_dep():
    d = evaluate(inputs(pr_body=BODY_CLEARED + "\nDepends-on: #999\n",
                        dep_state_lookup=lambda n: "UNKNOWN"))
    assert not d.armed and any(c.number == 6 for c in d.holds)


def test_golden_interactive_warns_not_blocks():
    d = evaluate(inputs(classification=Classification(golden_changed=True, files=["ibl5/classes/Trade/TradeService.php"]), headless=False))
    assert d.armed
    c5 = next(c for c in d.conditions if c.number == 5)
    assert c5.warning and not c5.blocked


BACKEND_FILES = ["ibl5/classes/Trade/TradeService.php"]


def test_ui_hold_css_change_holds():
    assert ui_hold(["ibl5/design/input.css"], []) == "UI-touching PR awaiting human-signoff: ibl5/design/input.css"
    d = evaluate(inputs(classification=Classification(files=["ibl5/design/input.css"])))
    c8 = next(c for c in d.conditions if c.number == 8)
    assert c8.name == "ui-review-floor" and c8.blocked


def test_ui_hold_human_approved_clears():
    assert ui_hold(["ibl5/design/input.css"], ["human-approved"]) == ""


def test_ui_hold_backend_only_passes():
    assert ui_hold(BACKEND_FILES, []) == ""
    d = evaluate(inputs(pr_title="feat: x", classification=Classification(files=BACKEND_FILES)))
    assert not next(c for c in d.conditions if c.number == 8).blocked


def test_ui_paths_rename_source_holds_condition_8():
    cls = Classification(files=["ibl5/classes/X.php"])
    d = evaluate(inputs(classification=cls,
                        ui_paths=["ibl5/classes/X.php", "ibl5/design/input.css"]))
    assert next(c for c in d.conditions if c.number == 8).blocked


def test_ui_paths_absent_falls_back_to_classification_files():
    d = evaluate(inputs(classification=Classification(files=["ibl5/classes/X.php"])))
    assert not next(c for c in d.conditions if c.number == 8).blocked


BODY_E2E_CLAIM = ("## Summary\nx\n\n## Manual Testing\n\n"
                  "No manual testing needed — covered by e2e tests\n"
                  "- [ ] eyeball the trade page\n")
SPEC_OLD = "ibl5/tests/e2e/trades/submit-trade.spec.ts"
SPEC_NEW = "ibl5/docs/submit-trade-notes.md"


def test_clearance_renamed_away_e2e_spec_stays_held():
    # The spec moved away from the e2e tree. Only ui_paths lists its old path.
    d = evaluate(inputs(pr_body=BODY_E2E_CLAIM,
                        classification=Classification(files=[SPEC_NEW]),
                        ui_paths=[SPEC_OLD, SPEC_NEW]))
    c1 = next(c for c in d.conditions if c.number == 1)
    assert c1.blocked and "state=HELD" in c1.reason


def test_clearance_e2e_spec_in_classification_files_clears():
    d = evaluate(inputs(pr_body=BODY_E2E_CLAIM,
                        classification=Classification(files=[SPEC_OLD])))
    assert not next(c for c in d.conditions if c.number == 1).blocked


JSB_OLD = JSB_CAPTURE_PREFIX + "foul-roll.jsonl"
JSB_NEW = "engine/testdata/retired/foul-roll.jsonl"
GOLDEN_NEW = "engine/internal/sim/testdata/golden-retired.json"


def _c5(d):
    return next(c for c in d.conditions if c.number == 5)


def test_c5_golden_renamed_away_holds_via_ui_paths():
    d = evaluate(inputs(classification=classify([GOLDEN_NEW], ""),
                        ui_paths=[CLS_GOLDEN_PATH, GOLDEN_NEW]))
    assert _c5(d).blocked and "golden snapshot" in _c5(d).reason


def test_c5_jsb_capture_renamed_away_holds_via_ui_paths():
    d = evaluate(inputs(classification=classify([JSB_NEW], ""),
                        ui_paths=[JSB_OLD, JSB_NEW]))
    assert _c5(d).blocked and "JSB capture" in _c5(d).reason


def test_trace_pinned_not_lifted_when_jsb_capture_renamed_away():
    files = [CLS_GOLDEN_PATH, JSB_NEW]
    d = evaluate(inputs(classification=classify(files, ""),
                        ui_paths=[CLS_GOLDEN_PATH, JSB_OLD, JSB_NEW],
                        plan_hold_triggers=("trace-pinned",),
                        trace_pinned_evidence="ok"))
    assert _c5(d).blocked


def test_c5_interactive_jsb_rename_away_warns_not_blocks():
    d = evaluate(inputs(classification=classify([JSB_NEW], ""),
                        ui_paths=[JSB_OLD, JSB_NEW], headless=False))
    assert not _c5(d).blocked and _c5(d).warning


def test_c5_near_miss_paths_do_not_hold():
    near = ["engine/testdata/jsb-captures-old/x.jsonl",
            "engine/internal/sim/testdata/golden.json.bak",
            "engine/golden.json"]
    d = evaluate(inputs(classification=classify(near, ""), ui_paths=near))
    assert not _c5(d).blocked


def test_c5_classification_flag_alone_still_holds():
    cls = Classification(files=["engine/internal/sim/foul.go"], golden_changed=True)
    assert _c5(evaluate(inputs(classification=cls))).blocked


def test_ui_hold_empty_files_fails_closed():
    assert ui_hold([], []) == "ui classifier error"


def test_dep_numbers_anchored_only():
    body = "Depends-on: #1400, #1401\nsee also #999 in prose\n  depends-on: #7\n"
    assert dep_numbers(body) == [1400, 1401, 7]


def test_findings_below_80_do_not_block():
    d = evaluate(inputs(findings=[Finding("code-review", "A", "f.php", 1, "meh", 79)]))
    assert d.armed


def _labeled(label):
    f = Finding("code-review", "A", "f.php", 1, "bug", 85)
    f.label = label
    return f


@pytest.mark.parametrize("label", ["blocker", "Nit", "PRE-EXISTING", "", None])
def test_unknown_label_holds_condition_2(label):
    d = evaluate(inputs(findings=[_labeled(label)]))
    assert not d.armed and any(c.number == 2 for c in d.holds)


@pytest.mark.parametrize("label", ["nit", "pre-existing"])
def test_nit_and_preexisting_labels_do_not_hold_condition_2(label):
    assert evaluate(inputs(findings=[_labeled(label)])).armed


def test_phase5_skipped_does_not_block():
    assert evaluate(inputs(phase5_status="skipped")).armed


def test_phase5_none_holds():
    """None (absent status file) is indeterminate — holds (backlog #654)."""
    d = evaluate(inputs(phase5_status=None))
    assert not d.armed
    c4 = next(c for c in d.conditions if c.number == 4)
    assert c4.blocked
    assert "indeterminate" in c4.reason.lower() or "never recorded" in c4.reason.lower()


def test_render_rows_never_emits_sentinel():
    row = ManualRow(number="1", text="No manual testing needed - looks fine",
                    raw="1 | No manual testing needed - looks fine | Truly-manual | post-impl | none")
    rendered = render_rows([row])
    assert not SENTINEL_RE.match(rendered)
    assert manual_testing_clearance("## Manual Testing\n\n" + rendered + "\n") == "HELD"


def test_assert_no_sentinel_has_teeth():
    with pytest.raises(ValueError, match="sentinel"):
        _assert_no_sentinel("No manual testing needed\n")


@pytest.mark.parametrize("verdict,expect_armed", [
    ("READY", True),
    ("READY WITH NOTES", True),
    ("READY  ", True),            # trailing whitespace, as the skill's sed strips it
    ("NOT READY", False),
    (None, False),                # Phase 5.5 never ran — indeterminate, fail-closed
    ("", False),
    ("   ", False),
    ("ready", False),             # case-sensitive, matching the skill's grep exactly
    ("READY, mostly", False),     # not the bare verdict word
])
def test_fidelity_verdict_states(verdict, expect_armed):
    d = evaluate(inputs(fidelity_verdict=verdict))
    assert d.armed is expect_armed
    if not expect_armed:
        assert [c.number for c in d.holds] == [12]


def test_fidelity_default_is_fail_closed():
    """A construction site that omits the field must HOLD, never arm."""
    base = dict(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                classification=Classification(), findings=[], unresolved_conformance=[],
                phase5_status="pass", plan_auto_merge_false=False, headless=True,
                dep_state_lookup=lambda n: "MERGED")
    d = evaluate(ArmInputs(**base))          # fidelity_verdict deliberately omitted
    assert not d.armed
    assert any(c.number == 12 for c in d.holds)


def test_condition_set_is_skill_numbered():
    """The set is {1..21} with no gaps. The numbers track the SKILL's condition numbers,
    not this list's position: (11) shells out to bin/lib/pr-armable.sh for unresolved
    review-thread findings, (14) reads the conflict-resolved flag, (15) checks for
    already-red CI checks on the PR head at arm time, and (16) checks the pre-push
    local meta-check gate. (17) holds when the gate backtest flagged clean PRs or could
    not run. (18) holds unless the body's Merge danger line is well-formed and two-way.
    (19) holds unless every executable mutation tripped and the tree verified clean.
    (20) holds unless every flagged guard removal carries a substantive Reason.
    (21) holds when the Phase 5.5 reviewer's typed block says hold."""
    nums = sorted(c.number for c in evaluate(inputs()).conditions)
    assert nums == list(range(1, 22))   # [1..21], one entry per SKILL condition


def test_condition_removed_guards_uncomputed_blocks():
    """`removed_guards_holds=None` means the run never computed (20): fail closed.

    Catches `rg is None or len(rg) > 0` rewritten as `bool(rg)`, which would arm on None.
    """
    d = evaluate(inputs(removed_guards_holds=None))
    assert not d.armed
    c20 = [c for c in d.conditions if c.number == 20]
    assert len(c20) == 1 and c20[0].blocked and c20[0].reason == "state=UNCOMPUTED"


def test_condition_removed_guards_hold_lines_block():
    holds = ["removed-guards:UNJUSTIFIED:try@a.php#1a2b3c4d", "removed-guards:UNLISTED:lock@b.php#0badc0de"]
    d = evaluate(inputs(removed_guards_holds=holds))
    assert not d.armed
    c20 = [c for c in d.conditions if c.number == 20][0]
    assert c20.blocked and c20.name == "removed-guards"
    assert c20.reason == "; ".join(holds)


def test_condition_20_blocks_on_unfilled():
    """A lone UNFILLED line (a placeholder or filler reason) holds (20) on its own."""
    holds = removed_guards.classify_body(
        removed_guards.render_block([("try@a.php#1a2b3c4d", "a.php", "try", "try {")], {}),
        ["try@a.php#1a2b3c4d"])
    assert holds == ["removed-guards:UNFILLED:try@a.php#1a2b3c4d"]
    d = evaluate(inputs(removed_guards_holds=holds))
    assert not d.armed
    c20 = [c for c in d.conditions if c.number == 20][0]
    assert c20.blocked and c20.reason == holds[0]


def test_condition_removed_guards_empty_arms():
    d = evaluate(inputs(removed_guards_holds=[]))
    assert d.armed
    assert not [c for c in d.conditions if c.number == 20][0].blocked


def test_conditions_1_to_19_unchanged_by_removed_guards():
    """(20) adds a hold; it never moves conditions 1-19, armed or held."""
    for kw in ({}, dict(merge_danger_state="ONE-WAY"), dict(phase5_status="fail"),
               dict(pr_title="feat: x")):
        clean = evaluate(inputs(removed_guards_holds=[], **kw))
        held = evaluate(inputs(removed_guards_holds=["removed-guards:MALFORMED"], **kw))
        before = [(c.number, c.blocked, c.reason) for c in clean.conditions if c.number <= 19]
        after = [(c.number, c.blocked, c.reason) for c in held.conditions if c.number <= 19]
        assert before == after
        assert [c.number for c in clean.conditions][-1] == 21


def test_fidelity_is_additive_and_releases_nothing():
    """(12) may add a hold; it may never clear one."""
    feat = inputs(classification=Classification(files=["ibl5/design/input.css"]))          # (8) holds
    assert {c.number for c in evaluate(feat).holds} == {8}
    both = inputs(classification=Classification(files=["ibl5/design/input.css"]), fidelity_verdict=None)
    assert {c.number for c in evaluate(both).holds} == {8, 12}
    cleared = inputs(classification=Classification(files=["ibl5/design/input.css"]), fidelity_verdict="READY")
    assert 8 in {c.number for c in evaluate(cleared).holds}      # (12) did not release (8)
    assert not evaluate(cleared).armed


@pytest.mark.parametrize("status,expected", [
    ("NOT-APPLICABLE", True), ("CLEARED", True), ("HELD", False), ("UNKNOWN", False),
    ("", False), ("cleared", False),
])
def test_gate_backtest_condition_states(status, expected):
    d = evaluate(inputs(gate_backtest_status=status))
    assert d.armed is expected
    if not expected:
        assert {c.number for c in d.holds} == {17}


def test_gate_backtest_reason_surfaces():
    d = evaluate(inputs(gate_backtest_status="HELD",
                        gate_backtest_reason="bin/check-foo flagged 3 clean PRs"))
    c17 = next(c for c in d.conditions if c.number == 17)
    assert "state=HELD" in c17.reason and "bin/check-foo" in c17.reason


def test_gate_backtest_is_additive_and_releases_nothing():
    """(17) may add a hold; it may never clear one."""
    feat = Classification(files=["ibl5/design/input.css"])
    assert {c.number for c in evaluate(inputs(classification=feat, gate_backtest_status="CLEARED")).holds} == {8}
    assert {c.number for c in evaluate(inputs(classification=feat, gate_backtest_status="HELD")).holds} == {8, 17}
    both = inputs(meta_checks_status="HELD", gate_backtest_status="CLEARED")
    assert {c.number for c in evaluate(both).holds} == {16}


def test_gate_backtest_unknown_replay_failure_holds_condition_17():
    """A replay that still times out at the raised bound stays UNKNOWN and holds (17)."""
    from harness.gate_backtest import (REPLAY_SPECS, GateChange, ReplayResult, Truth,
                                       compute_verdict)
    g = GateChange("bin/check-plan", "check-script", "replayable",
                   REPLAY_SPECS["bin/check-plan"], "registry")
    results = [ReplayResult(n, "bin/check-plan", "timeout", "180s") for n in range(1, 31)]
    truth = {n: Truth("clean") for n in range(1, 31)}
    v = compute_verdict([g], results, truth)
    assert v.state == "UNKNOWN"
    assert "replay failed (timeout: 180s)" in v.reason
    d = evaluate(inputs(gate_backtest_status=v.state, gate_backtest_reason=v.reason))
    assert d.armed is False
    assert {c.number for c in d.holds} == {17}
    c17 = next(c for c in d.conditions if c.number == 17)
    assert c17.reason.startswith("state=UNKNOWN")


# Frozen from the evaluate() on master before condition (17) existed. A new condition that
# blocks on its default flips all-pass; one that releases another hold flips feat-plus-meta-held.
_CHARACTERIZATION_FIXTURES = [
    ("all-pass", {}, True, set()),
    ("pr-body-held", dict(pr_body=BODY_HELD), False, {1}),
    ("finding-85", dict(findings=[Finding("code-review", "A", "f.php", 1, "bug", 85)]), False, {2}),
    ("unresolved-conformance", dict(unresolved_conformance=["MISSING: t.php"]), False, {3}),
    ("phase5-fail", dict(phase5_status="fail"), False, {4}),
    ("golden-headless", dict(classification=Classification(golden_changed=True, files=["ibl5/classes/Trade/TradeService.php"])), False, {5}),
    ("dep-open", dict(dep_state_lookup=lambda n: "OPEN",
                      pr_body=BODY_CLEARED + "\nDepends-on: #1400\n"), False, {6}),
    ("plan-auto-merge-false", dict(plan_auto_merge_false=True), False, {7}),
    ("ui-css-files", dict(classification=Classification(files=["ibl5/design/input.css"])), False, {8}),
    ("llm-safety", dict(llm_safety_holds=["new UI needs visual judgment"]), False, {9}),
    ("pipeline-authored", dict(pr_labels=["pipeline-authored"]), False, {10}),
    ("fidelity-none", dict(fidelity_verdict=None), False, {12}),
    ("unresolved-findings-none", dict(unresolved_findings=None), False, {11}),
    ("slug-drift", dict(plan_slug_drift="other-slug"), False, {13}),
    ("conflict-none", dict(conflict_resolved=None), False, {14}),
    ("red-check", dict(failed_checks=["php-tests"]), False, {15}),
    ("meta-held", dict(meta_checks_status="HELD"), False, {16}),
    ("meta-unknown", dict(meta_checks_status="UNKNOWN"), False, {16}),
    ("ui-plus-meta-held", dict(classification=Classification(files=["ibl5/design/input.css"]),
                                 meta_checks_status="HELD"), False, {8, 16}),
]


@pytest.mark.parametrize("label,kwargs,expected_armed,expected_holds", _CHARACTERIZATION_FIXTURES,
                         ids=[f[0] for f in _CHARACTERIZATION_FIXTURES])
def test_arm_outcomes_characterization(label, kwargs, expected_armed, expected_holds):
    d = evaluate(inputs(**kwargs))
    assert d.armed is expected_armed
    assert {c.number for c in d.holds} == expected_holds


# ---------------------------------------------------------------------------
# Condition (11) — slug-drift hold tests (f, g)
# ---------------------------------------------------------------------------

def test_slug_drift_blocks_arm():
    """(f) plan_slug_drift set -> condition 11 blocked, decision.armed False."""
    d = evaluate(inputs(plan_slug_drift="plan-x.md"))
    assert not d.armed
    assert any(c.number == 13 for c in d.holds)


def test_slug_drift_empty_does_not_block():
    """(g) plan_slug_drift="" on otherwise-armable input -> condition 11 not blocked."""
    d = evaluate(inputs(plan_slug_drift=""))
    assert d.armed
    assert not any(c.number == 13 and c.blocked for c in d.conditions)


# sect-7d -- Autonomy-contract arming integration


def test_armable_unmet_contract_blocks_arming():
    """UNMET-CONTRACT: items in unresolved_conformance block arming via condition (3).

    Two assertions are required:
    1. An UNMET-CONTRACT: item routes through condition (3) -- not a new condition.
    2. phase5_status='skipped' alone (empty unresolved_conformance) still arms,
       pinning that condition (4) was not touched.
    """
    # An UNMET-CONTRACT: item in unresolved_conformance blocks via condition (3).
    d = evaluate(inputs(unresolved_conformance=[
        "UNMET-CONTRACT: stop_condition tests-green declared but PHASE5_VERIFY_STATUS=skipped",
    ]))
    assert not d.armed
    assert any(c.blocked and c.name == "unresolved-MISSING-items" for c in d.conditions)

    # phase5_status='skipped' with empty unresolved_conformance still arms (condition (4) not touched).
    d2 = evaluate(inputs(phase5_status="skipped", unresolved_conformance=[]))
    assert d2.armed


# ---------------------------------------------------------------------------
# Condition (15) — red-ci-check hold tests
# ---------------------------------------------------------------------------

def test_red_ci_check_blocks_arm():
    """(15) non-empty failed_checks blocks arming."""
    d = evaluate(inputs(failed_checks=["pytest (stdlib harness)"]))
    assert not d.armed
    assert any(c.number == 15 for c in d.holds)


def test_red_ci_check_empty_does_not_block():
    """(15) empty failed_checks (fail-open on pending) does not block."""
    d = evaluate(inputs(failed_checks=[]))
    assert d.armed
    assert not any(c.number == 15 and c.blocked for c in d.conditions)


def test_red_ci_check_aggregator_required_false_blocks():
    """(15) explicit aggregator_required=False keeps the hold."""
    d = evaluate(inputs(failed_checks=["x"], aggregator_required=False))
    assert not d.armed
    assert any(c.number == 15 and c.blocked for c in d.conditions)


def test_red_ci_check_aggregator_required_true_warns():
    """(15) aggregator_required=True demotes the hold to a warning."""
    d = evaluate(inputs(failed_checks=["x"], aggregator_required=True))
    c15 = next(c for c in d.conditions if c.number == 15)
    assert not c15.blocked
    assert "x" in c15.warning
    assert "All checks settled" in c15.warning


def test_red_ci_check_reason_lists_names():
    """(15) reason string joins all failing check names."""
    d = evaluate(inputs(failed_checks=["check-a", "check-b"]))
    c15 = next(c for c in d.conditions if c.number == 15)
    assert c15.blocked
    assert "check-a" in c15.reason
    assert "check-b" in c15.reason


# ── Condition (14) — scenarios 4-7 ────────────────────────────────────────────

def test_cond14_flag_without_verdict_blocks():
    """Scenario 4: flag written (conflict_resolved=True), verdict absent -> blocked."""
    d = evaluate(inputs(conflict_resolved=True))
    assert not d.armed
    assert any(c.number == 14 and c.blocked for c in d.conditions)


def test_cond14_clean_verdict_clears():
    """Scenario 5: flag + CONFLICT-REVIEW=CLEAN -> condition (14) not blocked, arm passes."""
    d = evaluate(inputs(conflict_resolved=True, conflict_verdict="CONFLICT-REVIEW=CLEAN"))
    assert d.armed
    assert not any(c.number == 14 and c.blocked for c in d.conditions)


def test_cond14_found_problem_blocks():
    """Scenario 6: FOUND-PROBLEM verdict -> blocked, verdict value appears in reason."""
    d = evaluate(inputs(conflict_resolved=True,
                        conflict_verdict="CONFLICT-REVIEW=FOUND-PROBLEM"))
    assert not d.armed
    c14 = next(c for c in d.conditions if c.number == 14)
    assert c14.blocked
    assert "FOUND-PROBLEM" in c14.reason


def test_cond14_no_autoresolve():
    """Scenario 7: no flag (conflict_resolved=False) -> condition (14) not blocked."""
    d = evaluate(inputs(conflict_resolved=False))
    assert d.armed
    assert not any(c.number == 14 and c.blocked for c in d.conditions)

    # Row 31 second arm: a None flag means the flag was never consulted, which must
    # fail closed rather than read as "no auto-resolve".
    d_none = evaluate(inputs(conflict_resolved=None))
    assert not d_none.armed
    assert any(c.number == 14 and c.blocked for c in d_none.conditions)


def test_rebase_conflict_fails_the_run_before_evaluate():
    """A conflicted rebase raises HarnessError('rebase-conflict') and aborts before
    evaluate() is ever reached, so THIS run never auto-resolves. Condition (14) covers
    the other case: a flag an EARLIER skill run left on the same branch."""
    import shutil
    d = tempfile.mkdtemp(prefix="postplan-arm-test-")
    try:
        git_env = {**os.environ,
                   "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

        def sh(*a):
            subprocess.run(["git", "-C", d, *a], check=True, capture_output=True,
                           env=git_env)

        subprocess.run(["git", "init", "-b", "master", d],
                       check=True, capture_output=True)
        subprocess.run(["git", "-C", d, "config", "user.email", "t@t"],
                       check=True, capture_output=True)
        subprocess.run(["git", "-C", d, "config", "user.name", "t"],
                       check=True, capture_output=True)

        # Base commit: a file both branches will edit
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("original line\n")
        sh("add", "-A")
        sh("commit", "-m", "base")

        # Feature branch: edit the same line
        sh("checkout", "-b", "feature")
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("feature change\n")
        sh("add", "-A")
        sh("commit", "-m", "feature edit")

        # Master: conflicting edit on the same line
        sh("checkout", "master")
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("master change\n")
        sh("add", "-A")
        sh("commit", "-m", "master edit")

        # Return to feature and attempt rebase — must conflict
        sh("checkout", "feature")
        with pytest.raises(HarnessError) as exc:
            LiveGit(d).rebase_onto("master")
        assert exc.value.kind == "rebase-conflict"

        # Prove git rebase --abort actually ran: no in-progress rebase in the tree.
        # `git status --porcelain=v2` never emits the word "rebase" — mid-rebase it
        # prints only `# branch.oid`, `# branch.head (detached)` and the unmerged rows —
        # so a substring probe of that output is vacuous. The state directories are the
        # predicate git itself uses, and exactly one of them exists mid-rebase.
        for state_dir in ("rebase-merge", "rebase-apply"):
            assert not os.path.exists(os.path.join(d, ".git", state_dir)), (
                "git rebase --abort did not run: .git/%s still present" % state_dir)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# Phase 4a characterization — pin today's behavior before the widening edit.
# Rows 27 and 28 in the Verification Matrix.

_BODY_ALL_TICKED = "## Manual Testing\n\n- [x] **Row 1** — a\n"
_BODY_BARE_BULLET = "## Manual Testing\n\n- [x] bin/test-foo - all cases PASS\n"


def test_all_ticked_characterization():
    """manual_testing_clearance returns HELD for an all-ticked harness body (no sentinel),
    but evaluate() does NOT block condition (1) — the ticked_clear path clears it."""
    assert manual_testing_clearance(_BODY_ALL_TICKED) == "HELD"
    result = evaluate(inputs(pr_body=_BODY_ALL_TICKED))
    cond1 = next(c for c in result.conditions if c.number == 1)
    assert not cond1.blocked, "post-widening: condition (1) must be cleared for all-ticked body"


def test_bare_bullet_characterization():
    """A ticked bullet with no **id** span returns HELD — must survive Phase 4c unchanged."""
    assert manual_testing_clearance(_BODY_BARE_BULLET) == "HELD"


# Phase 4c post-widening tests — Verification Matrix rows 14–18.

def test_all_ticked_clears():
    """evaluate() condition (1) is NOT blocked when every harness-shaped row is ticked."""
    body = "## Manual Testing\n\n- [x] **Row 1** — a\n- [x] **Row 2** — b\n"
    result = evaluate(inputs(pr_body=body))
    cond1 = next(c for c in result.conditions if c.number == 1)
    assert not cond1.blocked
    assert all_rows_ticked(body)


def test_one_unticked_holds():
    """One surviving unticked row keeps condition (1) blocked."""
    body = "## Manual Testing\n\n- [x] **Row 1** — a\n- [ ] **Row 2** — b\n"
    result = evaluate(inputs(pr_body=body))
    cond1 = next(c for c in result.conditions if c.number == 1)
    assert cond1.blocked
    assert not all_rows_ticked(body)


def test_unknown_holds():
    """A body with no ## Manual Testing heading stays UNKNOWN and blocks condition (1)."""
    body = "## Summary\nno manual section\n"
    assert manual_testing_clearance(body) == "UNKNOWN"
    assert not all_rows_ticked(body)
    result = evaluate(inputs(pr_body=body))
    cond1 = next(c for c in result.conditions if c.number == 1)
    assert cond1.blocked


def test_empty_section_holds():
    """An empty section and a prose-only section both block condition (1)."""
    for body in (
        "## Manual Testing\n\n## Next\n",
        "## Manual Testing\n\nSome prose here\n",
    ):
        assert not all_rows_ticked(body)
        result = evaluate(inputs(pr_body=body))
        cond1 = next(c for c in result.conditions if c.number == 1)
        assert cond1.blocked


def test_narrow_row_shape():
    """A bare - [x] bin/test-foo bullet and a neutralized reviewer-verification bullet
    do not flip all_rows_ticked, and condition (1) stays blocked for both."""
    # bare ticked bullet with no **id** span
    assert not all_rows_ticked(_BODY_BARE_BULLET)
    cond1 = next(c for c in evaluate(inputs(pr_body=_BODY_BARE_BULLET)).conditions
                 if c.number == 1)
    assert cond1.blocked
    # Neutralized bullet: run the real classify transform instead of hand-writing the
    # `- (x)` form, so a change to _neutralize_checkboxes' output shape fails here
    # rather than leaving the predicate silently untested.
    neutralized = _neutralize_checkboxes("## Manual Testing\n\n- [x] **Row 1** — a\n")
    assert "- (x) **Row 1**" in neutralized
    assert not all_rows_ticked(neutralized)
    cond1 = next(c for c in evaluate(inputs(pr_body=neutralized)).conditions
                 if c.number == 1)
    assert cond1.blocked


def test_feat_pr_with_clean_remediation_loop_still_holds():
    """A Phase 5.5 loop that cleared every machine hold never clears the UI floor.

    This plan never edits armable.py, so the only way this row fails is a later diff
    weakening ui_hold.
    """
    d = evaluate(inputs(classification=Classification(files=["ibl5/design/input.css"]),
                        pr_title="chore: add thing", fidelity_verdict="READY",
                        unresolved_conformance=[], findings=[],
                        plan_auto_merge_false=False))
    assert d.armed is False
    c8 = next(c for c in d.holds if c.number == 8)
    assert c8.blocked is True
    assert c8.reason == "UI-touching PR awaiting human-signoff: ibl5/design/input.css"


def test_auto_merge_false_plan_with_clean_loop_still_holds():
    """Same clean loop, and a plan that asked not to auto-merge still holds on (7)."""
    d = evaluate(inputs(pr_title="fix: x", fidelity_verdict="READY",
                        unresolved_conformance=[], findings=[],
                        plan_auto_merge_false=True))
    assert d.armed is False
    assert any(c.number == 7 for c in d.holds)


def _sentinel_body(tail: str) -> str:
    return f"## Summary\nx\n\n## Manual Testing\n\nNo manual testing needed — {tail}\n"


def test_manual_testing_clearance_keyword_clears_with_file():
    body = _sentinel_body("covered by the Playwright e2e spec.")
    assert manual_testing_clearance(body, ["ibl5/tests/e2e/trade.spec.ts"]) == "CLEARED"


def test_manual_testing_clearance_keyword_held_without_file():
    body = _sentinel_body("covered by the Playwright e2e spec.")
    assert manual_testing_clearance(body, ["ibl5/classes/Trade/TradeService.php"]) == "HELD"
    # boundary: a spec path outside tests/e2e/ does not satisfy the pattern
    assert manual_testing_clearance(body, ["ibl5/e2e/trade.spec.ts"]) == "HELD"  # (example)


def test_manual_testing_clearance_no_keyword_always_clears():
    body = _sentinel_body("internal refactor, behavior pinned elsewhere.")
    assert manual_testing_clearance(body, []) == "CLEARED"
    assert manual_testing_clearance(body) == "CLEARED"
    # no keyword + non-empty files still clears
    assert manual_testing_clearance(body, ["ibl5/classes/Foo.php"]) == "CLEARED"
    # empty list skips the tail check even when a keyword is present
    assert manual_testing_clearance(_sentinel_body("covered by e2e."), []) == "CLEARED"


def test_manual_testing_clearance_and_semantics_and_word_boundary():
    body = _sentinel_body("covered by unit and integration tests.")
    assert manual_testing_clearance(body, ["ibl5/tests/Trade/TradeServiceTest.php"]) == "HELD"
    assert manual_testing_clearance(body, [
        "ibl5/tests/Trade/TradeServiceTest.php",
        "ibl5/tests/DatabaseIntegration/TradeRepoTest.php",
    ]) == "CLEARED"
    # `community` must not match the `unit` keyword
    assert manual_testing_clearance(_sentinel_body("community page copy only."),
                                    ["ibl5/classes/Foo.php"]) == "CLEARED"


def test_evaluate_passes_files_to_clearance():
    body = _sentinel_body("covered by the e2e spec.")
    d = evaluate(inputs(pr_body=body,
                        classification=Classification(files=["ibl5/classes/Foo.php"])))
    assert not d.armed and any(c.number == 1 for c in d.holds)
    ok = evaluate(inputs(pr_body=body,
                         classification=Classification(files=["ibl5/tests/e2e/foo.spec.ts"])))
    assert ok.armed and not ok.holds


def test_condition_3_blocks_on_missing_phase_item():
    """MISSING-PHASE: entry in unresolved_conformance → condition (3) blocked.

    Mutation caught: a future filter that only counts MISSING:/MISSING-FILE: prefixes
    fails the block assertion.
    """
    # Build a minimal ArmInputs with a MISSING-PHASE entry — copy keyword pattern from a
    # neighbouring condition-(3) test, changing only unresolved_conformance.
    blocked_inputs = inputs(
        unresolved_conformance=[
            "MISSING-PHASE: 2 — B (phase cites harness/b.py; none appeared in the diff)"
        ],
    )
    result_blocked = evaluate(blocked_inputs)
    cond3 = next(c for c in result_blocked.conditions if c.number == 3)
    assert cond3.blocked is True
    assert "MISSING-PHASE: 2" in cond3.reason

    clean_inputs = inputs(unresolved_conformance=[])
    result_clean = evaluate(clean_inputs)
    cond3_clean = next(c for c in result_clean.conditions if c.number == 3)
    assert cond3_clean.blocked is False


# --- Condition (19): executable mutation claims (ADR-0199) ---------------------------

def _c19(d):
    return next(c for c in d.conditions if c.number == 19)


def test_condition_19_passes_when_all_tripped():
    assert _c19(evaluate(inputs(exec_mutations_holding=(),
                                exec_mutations_tree_suspect=False))).blocked is False


def test_condition_19_holds_on_held_row():
    c = _c19(evaluate(inputs(
        exec_mutations_holding=("row 20 HELD — x still exited 0 under mutation",))))
    assert c.blocked is True
    assert "row 20 HELD" in c.reason


def test_condition_19_holds_when_step_did_not_run():
    base = dict(pr_body=BODY_CLEARED, pr_title="chore: x", pr_labels=[],
                classification=Classification(), findings=[], unresolved_conformance=[],
                phase5_status="pass", plan_auto_merge_false=False, headless=True,
                dep_state_lookup=lambda n: "MERGED", fidelity_verdict="READY",
                unresolved_findings=[], conflict_resolved=False, merge_danger_state="TWO-WAY")
    d = evaluate(ArmInputs(**base))   # exec_mutations_* deliberately omitted
    c = _c19(d)
    assert c.blocked is True and "did not run" in c.reason
    assert d.armed is False


def test_condition_19_holds_on_tree_suspect():
    c = _c19(evaluate(inputs(exec_mutations_holding=(), exec_mutations_tree_suspect=True)))
    assert c.blocked is True
    assert "tree not verified clean" in c.reason


def test_condition_19_holds_on_plan_checks_ci_failure():
    c = _c19(evaluate(inputs(plan_checks_holding=("Plan checks CI job concluded FAILURE",))))
    assert c.blocked is True
    assert "Plan checks CI job concluded FAILURE" in c.reason


def test_condition_19_holds_when_plan_checks_step_did_not_run():
    d = evaluate(inputs(plan_checks_holding=None))
    c = _c19(d)
    assert c.blocked is True and "plan-checks step did not run" in c.reason
    assert d.armed is False


def test_condition_19_passes_with_empty_plan_checks_holding():
    assert _c19(evaluate(inputs(plan_checks_holding=()))).blocked is False


def test_condition_19_never_releases_other_holds():
    d = evaluate(inputs(unresolved_conformance=["MISSING: x"],
                        exec_mutations_holding=(), exec_mutations_tree_suspect=False))
    assert d.armed is False
    assert {c.number for c in d.holds} == {3}


# --- condition (9): up-migration-only scan with merge-danger deference ---------------------------

_C9_HOLD = ["destructive/schema-tightening migration in realized diff"]


def _c9_cls(*files):
    """files: (path, [added lines]). Real headers, built through classify()."""
    from harness.classify import classify, files_from_diff
    diff = "".join(
        f"diff --git a/{p} b/{p}\n+++ b/{p}\n@@ -0,0 +1,{len(ls)} @@\n" + "".join(f"+{l}\n" for l in ls)
        for p, ls in files)
    return classify(files_from_diff(diff), diff)


def _c9(*files, state="ONE-WAY"):
    from harness.armable import deterministic_safety_holds
    return deterministic_safety_holds(_c9_cls(*files), "chore: x", merge_danger_state=state)


_C9_ADDITIVE = ("ibl5/migrations/300_x.sql", ["CREATE TABLE x (id INT);"])


def test_condition_9_ignores_schema_dump_drop_with_additive_migration():
    assert _c9(_C9_ADDITIVE,
               ("ibl5/docs/schema/current-schema.sql", ["DROP TABLE IF EXISTS `x`;"])) == []


def test_condition_9_ignores_destructive_text_in_php_and_md():
    assert _c9(_C9_ADDITIVE,
               ("ibl5/classes/X.php", ['$db->query("DROP TABLE x");']),
               ("ibl5/docs/x.md", ["DROP COLUMN y"])) == []


def test_condition_9_ignores_rollback_line_comment():
    assert _c9(("ibl5/migrations/300_x.sql",
                ["CREATE TABLE x (id INT);", "-- Rollback: DROP TABLE x;"])) == []


def test_condition_9_ignores_block_comments():
    assert _c9(("ibl5/migrations/300_x.sql",
                ["/* DROP COLUMN y */", "/*", "DROP TABLE x;", "*/"])) == []


def test_condition_9_ignores_down_file():
    assert _c9(_C9_ADDITIVE,
               ("ibl5/migrations/300_x.down.sql", ["DROP TABLE x;"])) == []


def test_condition_9_holds_real_drop_table():
    assert _c9(("ibl5/migrations/300_x.sql", ["DROP TABLE x;"])) == _C9_HOLD


def test_condition_9_holds_drop_column():
    assert _c9(("ibl5/migrations/300_x.sql", ["ALTER TABLE t DROP COLUMN c;"])) == _C9_HOLD


def test_condition_9_holds_truncate_after_trailing_comment():
    assert _c9(("ibl5/migrations/300_x.sql", ["SELECT 1; -- keep", "TRUNCATE t;"])) == _C9_HOLD


def test_condition_9_holds_teardown_named_migration():
    assert _c9(("ibl5/migrations/300_teardown.sql", ["DROP TABLE x;"])) == _C9_HOLD


def test_condition_9_holds_drop_inside_string_literal():
    assert _c9(("ibl5/migrations/300_x.sql",
                ["INSERT INTO t VALUES ('DROP TABLE x');"])) == _C9_HOLD


def test_condition_9_holds_unterminated_block_comment():
    assert _c9(("ibl5/migrations/300_x.sql", ["/* DROP TABLE x;"])) == _C9_HOLD


def test_condition_9_defers_to_two_way():
    assert _c9(("ibl5/migrations/300_x.sql", ["DROP TABLE x;"]), state="TWO-WAY") == []


def test_condition_9_default_state_fails_closed():
    from harness.armable import deterministic_safety_holds
    cls = _c9_cls(("ibl5/migrations/300_x.sql", ["DROP TABLE x;"]))
    assert deterministic_safety_holds(cls, "chore: x") == _C9_HOLD


def test_evaluate_condition_9_reads_merge_danger_state():
    cls = _c9_cls(("ibl5/migrations/300_x.sql", ["DROP TABLE x;"]))
    one = evaluate(inputs(classification=cls, merge_danger_state="ONE-WAY"))
    two = evaluate(inputs(classification=cls, merge_danger_state="TWO-WAY"))
    assert 9 in {c.number for c in one.holds}
    assert 9 not in {c.number for c in two.holds}


# --- condition (2): only Important findings hold ---------------------------------

def test_preexisting_labeled_90_does_not_block_condition_2():
    """Mutation: delete the label conjunct in condition (2) => this holds and fails."""
    f = Finding("code-review", "A", "f.php", 1, "x", 90, label="pre-existing")
    assert evaluate(inputs(findings=[f])).armed


def test_nit_labeled_finding_does_not_block_condition_2():
    """Mutation: lower the floor to score >= 60 => the nit holds and this fails."""
    f = Finding("code-review", "A", "f.php", 1, "x", 79, label="nit")
    d = evaluate(inputs(findings=[f]))
    c2 = [c for c in d.conditions if c.number == 2][0]
    assert d.armed
    assert not c2.blocked
    assert c2.reason == ""


def test_important_labeled_90_blocks_condition_2():
    """Mutation: compare the label to "nit" instead of "important" => armed, fails."""
    f = Finding("code-review", "A", "f.php", 1, "x", 90, label="important")
    assert not evaluate(inputs(findings=[f])).armed


def test_unlabeled_90_still_blocks_condition_2():
    """Fail-closed pin. Mutation: `(f.label or "nit")` => armed, fails."""
    f = Finding("code-review", "A", "f.php", 1, "x", 90, label=None)
    d = evaluate(inputs(findings=[f]))
    c2 = [c for c in d.conditions if c.number == 2][0]
    assert not d.armed
    assert c2.blocked
    assert "f.php:1 score=90" in c2.reason


def test_finding_without_label_attribute_still_blocks_condition_2():
    """A stub with no `label` attribute reads as Important via getattr's default."""
    class _Stub:
        source, agent, path, line, body, score = "code-review", "A", "f.php", 1, "x", 90
    assert not evaluate(inputs(findings=[_Stub()])).armed


def test_security_76_important_does_not_block_condition_2():
    """Characterization of the >= 80 floor. Mutation: lower it to 75 => fails."""
    f = Finding("security-audit", "security", "f.php", 1, "x", 76, label="important")
    assert evaluate(inputs(findings=[f])).armed


def test_condition3_hold_line_carries_fixer_note():
    """The fixer note decorates a condition-(3) hold line; it never creates or clears one.

    Mutation: append the note without the `unresolved_conformance` guard => the empty-items
    assertion fails.
    """
    held = evaluate(inputs(unresolved_conformance=["MISSING-METHOD: testFoo (plan required a test method the diff never wrote)"],
                           conformance_fix_note="rejected (vacuous-test)"))
    cond3 = next(c for c in held.conditions if c.number == 3)
    assert cond3.blocked is True
    assert cond3.reason.endswith(" [conformance-fix: rejected (vacuous-test)]")

    clean = evaluate(inputs(unresolved_conformance=[], conformance_fix_note="rejected (vacuous-test)"))
    cond3_clean = next(c for c in clean.conditions if c.number == 3)
    assert cond3_clean.blocked is False
    assert cond3_clean.reason == ""


def test_condition18_holds_self_governing_state():
    d = evaluate(inputs(merge_danger_state="SELF-GOVERNING"))
    assert not d.armed
    [c18] = [c for c in d.holds if c.number == 18]
    assert "state=SELF-GOVERNING" in c18.reason


# --- condition (8): CI workflow floor and the owner-label check ----------------------------------

WORKFLOW_FILE = ".github/workflows/ci.yml"
UI_FILE = "ibl5/design/input.css"


def _c8(d):
    return next(c for c in d.conditions if c.number == 8)


def test_ci_workflow_change_without_label_blocks_condition_8():
    d = evaluate(inputs(classification=Classification(files=[WORKFLOW_FILE])))
    assert _c8(d).blocked
    assert _c8(d).reason == f"CI workflow change awaiting human-signoff: {WORKFLOW_FILE}"


def test_ci_workflow_change_with_owner_label_clears_condition_8():
    d = evaluate(inputs(classification=Classification(files=[WORKFLOW_FILE]),
                        pr_labels=["human-approved"], owner_label="owner"))
    assert not _c8(d).blocked


@pytest.mark.parametrize("files", [[UI_FILE], [WORKFLOW_FILE]])
@pytest.mark.parametrize("owner_label", ["not-owner", "error", "unchecked"])
def test_label_from_a_non_owner_does_not_clear_condition_8(files, owner_label):
    """A forged label next to a green status: arming reads no status, only who labeled."""
    d = evaluate(inputs(classification=Classification(files=files),
                        pr_labels=["human-approved"], owner_label=owner_label))
    assert _c8(d).blocked


def test_ui_files_with_owner_label_clear_condition_8():
    d = evaluate(inputs(classification=Classification(files=[UI_FILE]),
                        pr_labels=["human-approved"], owner_label="owner"))
    assert not _c8(d).blocked


def _event(login, type_="User", app=None):
    return {"event": "labeled", "label": {"name": "human-approved"},
            "actor": {"login": login, "type": type_}, "performed_via_github_app": app,
            "created_at": "2026-11-01T00:00:00Z"}


class _EventsGh:
    def __init__(self, events=None, exc=None):
        self.events, self.exc = events, exc

    def pr_events_json(self, pr):
        if self.exc:
            raise self.exc
        return self.events


def test_resolve_owner_label_owner_event():
    assert resolve_owner_label(_EventsGh([_event("a-jay85")]), 1, ["human-approved"]) == "owner"


def test_resolve_owner_label_bot_event():
    gh = _EventsGh([_event("github-actions[bot]", "Bot", {"slug": "github-actions"})])
    assert resolve_owner_label(gh, 1, ["human-approved"]) == "not-owner"


def test_resolve_owner_label_adapter_error():
    gh = _EventsGh(exc=HarnessError("gh", "events read failed"))
    assert resolve_owner_label(gh, 1, ["human-approved"]) == "error"


def test_resolve_owner_label_non_array_payload():
    assert resolve_owner_label(_EventsGh({"event": "labeled"}), 1, ["human-approved"]) == "error"


def test_resolve_owner_label_no_label():
    assert resolve_owner_label(_EventsGh(exc=RuntimeError("never read")), 1, []) == "unchecked"

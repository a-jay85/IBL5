import copy
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import pathlib
import time as time_mod

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness.adapters.llm import FixtureLlm, extract_json
from harness.state import HarnessError, TerminalState, UsageLedger
from harness import cifix, ciwatch, schemas
from harness.armable import manual_testing_clearance, manual_testing_verdict
from harness.classify import MANUAL_TESTING_SENTINEL, MANUAL_TESTING_SENTINEL_STATIC, classify
from tests.arming_scenarios import (docs_only_fixture, run_scenario, visual_manual_fixture)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Replay runs reach fidelity's procedure lookup; see tests/conftest.py.
pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")


def _all_real(count): return json.dumps([{"n": i, "verdict": "real", "reason": "verified"} for i in range(1, count + 1)])


CANNED = {
    "pr-copy": {"type": "chore", "title": "chore: replay", "commit_subject": "chore: replay commit", "summary_md": "## Summary\n- x\n"},
    "review-agent-a": [], "review-agent-b": [], "review-agent-d": [],
    "security-audit": [],
    "manual-classify": [],
}


def test_replay_mode_skips_manual_testing_and_leaves_empty_dict():
    """Row 19: replay run has skipped_reason 'replay-mode'; manual_testing stays absent from JSON."""
    res, out = _run_inline()
    assert res.manual_testing == {}
    with open(os.path.join(out, "result.json")) as fh:
        blob = json.load(fh)
    assert "manual_testing" not in blob


def test_docs_only_arms_no_review_calls():
    res, out = run_scenario(docs_only_fixture(), CANNED)
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert res.classification.docs_only and res.classification.non_code_only
    purposes = [c.purpose for c in res.ledger.calls]
    assert "review-agent-a" not in purposes and "security-audit" not in purposes
    actions = [a["action"] for a in _actions(out)]
    assert "pr_merge_auto" in actions


def test_manual_held_visual_pr():
    res, _ = run_scenario(visual_manual_fixture(), CANNED)
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert {c.number for c in res.arm.holds} >= {1}


def test_replay_helpers_leave_canned_replies_untouched():
    # A docs-only run rewrites commit_subject on whatever object FixtureLlm hands back.
    canned = copy.deepcopy(CANNED)
    canned["pr-copy"]["commit_subject"] = "chore: replay commit"
    run_scenario(docs_only_fixture(), canned)
    assert canned["pr-copy"]["commit_subject"] == "chore: replay commit"


def test_fixture_llm_call_returns_fresh_copy():
    canned = {"pr-copy": {"commit_subject": "chore: a", "tags": ["x"]}}
    llm = FixtureLlm(UsageLedger(), canned)
    first = llm.call("pr-copy", "sonnet", "prompt", lambda d: None)
    first["commit_subject"] = "changed"
    first["tags"].append("y")
    second = llm.call("pr-copy", "sonnet", "prompt", lambda d: None)
    assert second == {"commit_subject": "chore: a", "tags": ["x"]}
    assert canned["pr-copy"] == {"commit_subject": "chore: a", "tags": ["x"]}


def test_fixture_llm_call_missing_purpose_raises():
    llm = FixtureLlm(UsageLedger(), {})
    with pytest.raises(HarnessError) as exc:
        llm.call("pr-copy", "sonnet", "prompt", lambda d: None)
    assert "llm-fixture-missing" in f"{exc.value} {exc.value.args} {getattr(exc.value, 'code', '')}"


def test_no_mutating_gh_commands_ever_executed():
    """The whole point: every side effect is a recorded intent."""
    _, out = run_scenario(docs_only_fixture(), CANNED)
    acts = _actions(out)
    assert acts   # an empty list would pass the loop below vacuously
    for a in acts:
        assert set(a) >= {"ts", "action"}   # typed records, not shell strings


def _fixture(**over):
    fx = {
        "slug": "synthetic-degrade",
        "diff": "diff --git a/ibl5/classes/Trade/TradeService.php b/ibl5/classes/Trade/TradeService.php\n+<?php echo 1;\n",
        "pr_number": 9999,
        "pr_meta": {"number": 9999, "title": "fix: synthetic",
                    "body": "## Manual Testing\n\nNo manual testing needed\n\n**Merge danger:** Door: two-way · Blast radius: localized · Why: mechanical: no one-way trigger in the realized diff\n",
                    "headRefOid": "deadbeef"},
        "labels": [],
        "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors"},
        "plan_content": "# Synthetic plan\n\nBody with no matrix and no frontmatter.\n",
    }
    fx.update(over)
    return fx


class DegradingLlm(FixtureLlm):
    """FixtureLlm that raises llm-invalid-output for one purpose, exactly as the live bug does."""
    def __init__(self, ledger, canned, bad_purposes, kind="llm-invalid-output"):
        super().__init__(ledger, canned)
        self.bad, self.kind = set(bad_purposes), kind

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        if purpose in self.bad:
            raise HarnessError(self.kind, f"{purpose}: schema: findings must be a JSON array")
        return super().call(purpose, model, prompt, validate, max_retries, normalizer)


def _capture_git(monkeypatch):
    captured = []

    class _CapturingReplayGit(runner.ReplayGit):
        def __init__(self, fixture):
            super().__init__(fixture)
            captured.append(self)

    monkeypatch.setattr(runner, "ReplayGit", _CapturingReplayGit)
    return captured


def test_clean_rerun_with_open_pr_skips_pr_copy():
    """No pr-copy canned: calling it would raise llm-fixture-missing and fail the run."""
    out = tempfile.mkdtemp()
    canned = {k: v for k, v in CANNED.items() if k != "pr-copy"}
    fx = _fixture(clean_tree=True, head_subject="feat: add widget", diff=_UI_DIFF)
    fx["pr_meta"] = dict(fx["pr_meta"], title="feat: synthetic")
    res = runner.run(fx, out, FixtureLlm(UsageLedger(), canned), mode="replay")
    assert res.terminal != TerminalState.FAILED, res.error
    assert "pr-copy" not in [c.purpose for c in res.ledger.calls]
    assert "pr-copy skipped" in "\n".join(res.audit)
    assert "stripped model-authored" not in "\n".join(res.audit)
    # the live PR's feat: title still trips the human-signoff hold
    assert 8 in {c.number for c in res.arm.holds}


def test_clean_rerun_copy_carries_the_live_pr_title():
    class _Gh:
        def pr_exists(self): return True
        def pr_title(self): return "feat: x"

    class _Git:
        def has_changes_to_commit(self): return False
        def branch_head_subject(self): return "chore: last commit"

    copy, degraded = runner._pr_copy(None, _Git(), _Gh(), None, "slug", None, None,
                                     lambda m: None)
    assert copy == {"title": "feat: x", "commit_subject": "chore: last commit",
                    "summary_md": ""}
    assert degraded is False      # a skip is not a degradation; it must not hold arming


def test_replay_run_without_outcomes_writes_one_cycle_marker():
    from harness import outcome_log as ol
    out = tempfile.mkdtemp()
    runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    events = ol.read_events(os.path.join(out, "state", ol.LOG_BASENAME))
    markers = [e for e in events if ol.is_cycle_marker(e)]
    assert len(markers) == 1
    assert markers[0]["pr"] == 9999
    assert [e for e in events if e.get("source") == "phase4.5" and not ol.is_cycle_marker(e)] == []


def test_dirty_rerun_with_open_pr_still_calls_pr_copy():
    out = tempfile.mkdtemp()
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert "pr-copy" in [c.purpose for c in res.ledger.calls]


def test_bad_pr_copy_json_falls_back_to_commit_subject(monkeypatch):
    captured = _capture_git(monkeypatch)
    out = tempfile.mkdtemp()
    llm = DegradingLlm(UsageLedger(), CANNED, {"pr-copy"})
    res = runner.run(_fixture(head_subject="fix: real subject"), out, llm, mode="replay")
    assert captured[0].commit_messages[0].split("\n", 1)[0] == "fix: real subject"
    assert "pr-copy DEGRADED" in "\n".join(res.audit)
    assert "pr_merge_auto" in [a["action"] for a in _actions(out)]


def test_bad_pr_copy_json_without_subject_opens_feat_pr():
    """No branch commit to borrow: the fallback title is feat:, so condition (8) holds."""
    out = tempfile.mkdtemp()
    llm = DegradingLlm(UsageLedger(), CANNED, {"pr-copy"})
    res = runner.run(_fixture(pr_number=None, pr_meta=None), out, llm, mode="replay")
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert creates and creates[-1]["title"] == "feat: synthetic-degrade"


def _created_base(**fixture_over):
    out = tempfile.mkdtemp()
    llm = FixtureLlm(UsageLedger(), CANNED)
    runner.run(_fixture(pr_number=None, pr_meta=None, **fixture_over), out, llm, mode="replay")
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert creates
    return creates[-1]["base"]


def test_new_pr_on_unstacked_branch_opens_against_master():
    assert _created_base() == "master"


def test_new_pr_on_stacked_branch_opens_against_its_parent():
    assert _created_base(merge_target="origin/parent-branch") == "parent-branch"


_UI_DIFF = "diff --git a/ibl5/design/input.css b/ibl5/design/input.css\n+a{}\n"
_TOOLING_DIFF = "diff --git a/bin/fleet-status b/bin/fleet-status\n+echo 1\n"


def _feat_pr_copy_canned():
    canned = dict(CANNED)
    canned["pr-copy"] = {"type": "feat", "title": "feat: synthetic",
                         "commit_subject": "feat: synthetic", "summary_md": "## Summary\n- x\n"}
    return canned


def test_model_feat_copy_on_tooling_diff_opens_chore_pr_and_clears_condition_8():
    out = tempfile.mkdtemp()
    llm = FixtureLlm(UsageLedger(), _feat_pr_copy_canned())
    res = runner.run(_fixture(pr_number=None, pr_meta=None, diff=_TOOLING_DIFF), out, llm,
                     mode="replay")
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert creates and creates[-1]["title"] == "chore: synthetic"
    assert 8 not in {c.number for c in res.arm.holds}
    assert res.terminal != TerminalState.FAILED


def test_model_feat_copy_on_runtime_diff_still_opens_feat_pr_and_holds_condition_8():
    out = tempfile.mkdtemp()
    llm = FixtureLlm(UsageLedger(), _feat_pr_copy_canned())
    res = runner.run(_fixture(pr_number=None, pr_meta=None, diff=_UI_DIFF), out, llm, mode="replay")
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert creates and creates[-1]["title"] == "feat: synthetic"
    assert 8 in {c.number for c in res.arm.holds}


def test_bad_pr_copy_json_without_subject_on_tooling_diff_opens_chore_pr_and_stays_held():
    out = tempfile.mkdtemp()
    llm = DegradingLlm(UsageLedger(), CANNED, {"pr-copy"})
    res = runner.run(_fixture(pr_number=None, pr_meta=None, diff=_TOOLING_DIFF), out, llm,
                     mode="replay")
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert creates and creates[-1]["title"] == "chore: synthetic-degrade"
    assert 8 not in {c.number for c in res.arm.holds}


def test_clean_rerun_live_feat_title_on_tooling_diff_is_not_retyped():
    class _Gh:
        def pr_exists(self): return True
        def pr_title(self): return "feat: x"

    class _Git:
        def has_changes_to_commit(self): return False
        def branch_head_subject(self): return "chore: last commit"

    cls = classify(["bin/fleet-status"], "")
    copy, degraded = runner._pr_copy(None, _Git(), _Gh(), None, "slug", cls, None,
                                     lambda m: None)
    assert copy["title"] == "feat: x"
    assert degraded is False


def test_other_pr_copy_errors_still_fail():
    out = tempfile.mkdtemp()
    llm = DegradingLlm(UsageLedger(), CANNED, {"pr-copy"}, kind="llm-timeout")
    res = runner.run(_fixture(), out, llm, mode="replay")
    assert res.terminal == TerminalState.FAILED


def test_fenced_array_still_parses():
    fenced = "```json\n[{\"path\": \"a.php\", \"line\": 1, \"body\": \"x\"}]\n```"
    assert isinstance(extract_json(fenced), list)


def test_prose_then_array_still_parses():
    prose = "Findings:\n[{\"path\": \"a.php\", \"line\": 1, \"body\": \"x\"}]"
    assert isinstance(extract_json(prose), list)


def test_empty_reply_still_fails():
    import pytest
    with pytest.raises(ValueError, match="no parseable JSON in model reply"):
        extract_json("")


def test_prose_only_reply_still_fails():
    import pytest
    with pytest.raises(ValueError, match="no parseable JSON in model reply"):
        extract_json("I found no issues.")


def test_wrong_envelope_key_still_fails():
    data = schemas.unwrap_findings_envelope({"not_findings": []})
    try:
        schemas.validate_findings(data)
        assert False, "expected HarnessError"
    except HarnessError as e:
        assert e.kind == "schema" and "findings must be a JSON array" in str(e)


def test_string_findings_value_still_fails():
    data = schemas.unwrap_findings_envelope({"findings": "none"})
    try:
        schemas.validate_findings(data)
        assert False, "expected HarnessError"
    except HarnessError as e:
        assert e.kind == "schema" and "findings must be a JSON array" in str(e)


def test_clean_run_still_arms(tmp_path):
    out = str(tmp_path / "out")
    llm = FixtureLlm(UsageLedger(), CANNED)
    res = runner.run(_fixture(), out, llm, mode="replay")
    assert res.terminal == TerminalState.SHIPPED_ARMED
    acts = _actions(out)
    assert any(a["action"] == "pr_merge_auto" for a in acts)


def test_conflict_resolved_fixture_holds_condition_14(tmp_path):
    """4f replay hold — a branch carrying an auto-resolved rebase conflict never arms.

    Every other input is the clean fixture that arms in test_clean_run_still_arms, so the
    only thing separating the two runs is the conflict-resolved flag.
    """
    out = str(tmp_path / "out")
    res = runner.run(_fixture(conflict_resolved=True), out,
                     FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert 14 in {c.number for c in res.arm.holds}
    assert any(a["action"] == "pr_merge_auto" for a in _actions(out))
    with open(os.path.join(out, "result.json")) as fh:
        blob = json.load(fh)
    c14 = [c for c in blob["arm"]["conditions"] if c["number"] == 14][0]
    assert c14["blocked"] is True
    assert "auto-resolved rebase conflict" in c14["reason"]


def test_conflict_verdict_fixture(tmp_path):
    """A CONFLICT-REVIEW=CLEAN verdict alongside the conflict flag clears condition 14.

    Pairs with test_conflict_resolved_fixture_holds_condition_14: same inputs except
    conflict_verdict is set, so condition (14) clears and the run arms.
    """
    out = str(tmp_path / "out")
    res = runner.run(
        _fixture(conflict_resolved=True, conflict_verdict="CONFLICT-REVIEW=CLEAN"),
        out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert 14 not in {c.number for c in res.arm.holds}
    assert any(a["action"] == "pr_merge_auto" for a in _actions(out))
    with open(os.path.join(out, "result.json")) as fh:
        blob = json.load(fh)
    c14 = [c for c in blob["arm"]["conditions"] if c["number"] == 14][0]
    assert c14["blocked"] is False


def test_red_ci_checks_fixture_holds_condition_15(tmp_path):
    """4g replay hold — already-red CI checks at arm time hold auto-merge.

    Every other input is the clean fixture that arms in the baseline, so the only
    thing separating the two runs is the red_ci_checks seam value.
    """
    out = str(tmp_path / "out")
    res = runner.run(
        _fixture(red_ci_checks=["pytest (stdlib harness)"]), out,
        FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert 15 in {c.number for c in res.arm.holds}
    assert any(a["action"] == "pr_merge_auto" for a in _actions(out))
    with open(os.path.join(out, "result.json")) as fh:
        blob = json.load(fh)
    c15 = [c for c in blob["arm"]["conditions"] if c["number"] == 15][0]
    assert c15["blocked"] is True
    assert "pytest (stdlib harness)" in c15["reason"]


def test_red_ci_checks_warns_not_blocks_when_aggregator_required(tmp_path):
    """Condition (15) demotes to a warning when master requires the aggregator context."""
    out = str(tmp_path / "out")
    res = runner.run(
        _fixture(red_ci_checks=["pytest (stdlib harness)"], aggregator_required=True), out,
        FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert 15 not in {c.number for c in res.arm.holds}
    with open(os.path.join(out, "result.json")) as fh:
        blob = json.load(fh)
    c15 = [c for c in blob["arm"]["conditions"] if c["number"] == 15][0]
    assert c15["blocked"] is False
    c15_live = [c for c in res.arm.conditions if c.number == 15][0]
    assert "pytest (stdlib harness)" in c15_live.warning
    assert "All checks settled" in c15_live.warning


def test_red_ci_checks_no_warning_when_green(tmp_path):
    out = str(tmp_path / "out")
    res = runner.run(
        _fixture(red_ci_checks=[], aggregator_required=True), out,
        FixtureLlm(UsageLedger(), CANNED), mode="replay")
    c15 = [c for c in res.arm.conditions if c.number == 15][0]
    assert c15.blocked is False
    assert c15.warning == ""


def test_conformance_handoff_clean_run_writes_empty_bridge(tmp_path):
    out = str(tmp_path / "out")
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.unresolved_conformance == []
    assert os.path.exists(os.path.join(out, runner.CONFORMANCE_DONE_NAME))
    bridge = os.path.join(out, runner.CONFORMANCE_BRIDGE_NAME)
    assert os.path.exists(bridge)
    # Phase 6.5 condition (3) tests the bridge with `[ -s "$BRIDGE" ]`. A
    # newline-only file is 1 byte and reads as "unresolved items exist".
    assert os.path.getsize(bridge) == 0


def test_conformance_handoff_lists_unresolved_items(tmp_path, monkeypatch):
    out = str(tmp_path / "out")
    items = [
        "MISSING: ibl5/tests/Http/FooTest.php (matrix planned a test the diff never wrote)",
        "MISSING-FILE: bin/check-plan (plan Critical File never appeared in the diff)",
    ]
    monkeypatch.setattr(runner.conformance, "check", lambda *a, **k: list(items))
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert os.path.exists(os.path.join(out, runner.CONFORMANCE_DONE_NAME))
    with open(os.path.join(out, runner.CONFORMANCE_BRIDGE_NAME)) as fh:
        lines = fh.read().splitlines()
    assert lines == items
    assert lines == res.unresolved_conformance


def test_conformance_handoff_absent_when_phase5_never_ran(tmp_path):
    out = str(tmp_path / "out")
    res = runner.run(_fixture(diff=""), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.terminal == TerminalState.NOTHING_TO_SHIP
    assert os.path.exists(os.path.join(out, "result.json"))
    assert not os.path.exists(os.path.join(out, runner.CONFORMANCE_DONE_NAME))
    assert not os.path.exists(os.path.join(out, runner.CONFORMANCE_BRIDGE_NAME))


def test_conformance_handoff_absent_when_conformance_raises(tmp_path, monkeypatch):
    out = str(tmp_path / "out")
    def boom(*a, **k):
        raise HarnessError("conformance-failed", "synthetic")
    monkeypatch.setattr(runner.conformance, "check", boom)
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert res.terminal == TerminalState.FAILED
    assert not os.path.exists(os.path.join(out, runner.CONFORMANCE_DONE_NAME))


def _actions(out):
    p = os.path.join(out, "actions.jsonl")
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [json.loads(l) for l in fh if l.strip()]


# ---------------------------------------------------------------------------
# Phase 6 inline tests — no load() / no gitignored fixture files
# ---------------------------------------------------------------------------

_INLINE_DIFF = """\
diff --git a/ibl5/classes/SomeService.php b/ibl5/classes/SomeService.php
new file mode 100644
--- /dev/null
+++ b/ibl5/classes/SomeService.php
@@ -0,0 +1,3 @@
+<?php
+class SomeService {}
"""

_INLINE_PLAN = """\
## Verification Matrix

| # | Test | Test type | Timing | Planned tests |
|---|------|-----------|--------|---------------|
| 1 | Eyeball the widget | Truly-manual | post-impl | none |
| 2 | Confirm the page loads | Truly-manual | post-impl | none |
"""

_AUTOMATED_PLAN = """\
## Verification Matrix

| # | What | Test type | Timing | Location |
|---|------|-----------|--------|----------|
| 1 | Unit behaviour | PHPUnit | pre-impl | tests/FooTest.php |
| 2 | Command output | CLI-executable | post-impl | bin/test-foo |
"""

_STATIC_PLAN = """\
## Verification Matrix

| # | What | Test type | Timing | Location |
|---|------|-----------|--------|----------|
| 1 | Read the doc | Doc review | post-impl | docs/foo.md |
| 2 | Wording check | Static | post-impl | docs/bar.md |
"""

_NO_MATRIX_PLAN = "## Phase 1: edit a doc\n\nBody text.\n"

_INLINE_FIXTURE = {
    "slug": "inline-phase6-test",
    "diff": _INLINE_DIFF,
    "plan_content": _INLINE_PLAN,
    "pr_number": 999,
    "pr_meta": {"number": 999, "title": "chore: inline test", "body": "",
                "headRefOid": "abc123"},
    "verify": {"phpunit": None, "phpstan": None, "go": None},
    "checks_outcome": {"exit": 0, "failed": []},
    "probes": {},
}


def test_replay_commit_subject_is_not_the_pr_title(monkeypatch):
    """The commit subject comes from copy['commit_subject']; the PR title from copy['title'].

    CANNED deliberately sets the two to different strings, so this fails if runner.py is
    reverted to committing copy['title'], or if the two schema fields are collapsed into
    one. _INLINE_FIXTURE's diff is a production .php file, so no *_only flag is set and
    coerce_commit_subject returns the subject unchanged — the value asserted here is the
    fixture's, not a coercion artifact.
    """
    captured = []

    class _CapturingReplayGit(runner.ReplayGit):
        def __init__(self, fixture):
            super().__init__(fixture)
            captured.append(self)

    monkeypatch.setattr(runner, "ReplayGit", _CapturingReplayGit)
    res, out = _run_inline()

    assert len(captured) == 1, f"expected one ReplayGit instance, got {len(captured)}"
    messages = captured[0].commit_messages
    assert messages, "commit_all was never called — the commit path did not run"
    subject = messages[0].split("\n", 1)[0]

    assert subject == CANNED["pr-copy"]["commit_subject"] == "chore: replay commit"
    assert subject != CANNED["pr-copy"]["title"]
    assert not messages[0].startswith("chore: replay\n"), \
        "commit subject is the PR title — the two fields have been collapsed"

    # The PR-creation site deliberately keeps using copy['title'].
    creates = [a for a in _actions(out) if a.get("action") == "pr_create"]
    if creates:
        assert creates[-1].get("title") == CANNED["pr-copy"]["title"]


def test_a_manual_testing_example_in_the_copy_is_not_a_heading_in_the_pr_body():
    """Later readers go line by line and would take a column-0 heading for the section."""
    copy = dict(CANNED["pr-copy"], summary_md=(
        "## Summary\n\n```markdown\n## Manual Testing\n- [ ] **Row 9** — example\n```\n"))
    fx = _fixture()
    fx["pr_meta"] = None
    out = tempfile.mkdtemp()
    runner.run(fx, out, FixtureLlm(UsageLedger(), {**CANNED, "pr-copy": copy}), mode="replay")
    bodies = [a["body"] for a in _actions(out) if a.get("body")]
    assert any("\n ## Manual Testing\n- [ ] **Row 9**" in b for b in bodies), _actions(out)
    assert not any("\n## Manual Testing\n- [ ] **Row 9**" in b for b in bodies)


def _run_inline(canned_extra=None, probes=None, plan_content=None):
    fixture = dict(_INLINE_FIXTURE)
    if probes is not None:
        fixture = dict(fixture, probes=probes)
    if plan_content is not None:
        fixture = dict(fixture, plan_content=plan_content)
    canned = dict(CANNED)
    if canned_extra:
        canned.update(canned_extra)
    out = tempfile.mkdtemp(prefix="postplan-test-inline-")
    from harness.adapters.probe import FixtureProbe
    probe = FixtureProbe(fixture)
    llm = FixtureLlm(UsageLedger(), canned)
    res = runner.run(fixture, out, llm, mode="replay", headless=True, probe=probe)
    return res, out


def _phase6_body(out):
    """Body of the last pr_edit_body action; asserts one exists (no vacuous pass)."""
    body_edits = [a for a in _actions(out) if a.get("action") == "pr_edit_body"]
    assert body_edits, "no pr_edit_body action was recorded"
    return body_edits[-1]["body"]


def _audit(out):
    with open(os.path.join(out, "audit.log")) as fh:
        return fh.read()


def test_phase6_all_rows_demoted_clears():
    """Test A: both rows probed and pass -> clearance CLEARED, body has sentinel,
    manual_demotions has two entries."""
    probes = {
        "bin/test-widget": True,
        "bin/test-page-load": True,
    }
    canned_recheck = [
        {"n": 1, "probe": ["bin/test-widget"]},
        {"n": 2, "probe": ["bin/test-page-load"]},
    ]
    res, out = _run_inline(
        canned_extra={"manual-recheck": canned_recheck},
        probes=probes,
    )
    # Both rows demoted -> sentinel
    assert "No manual testing needed" in (res.arm.conditions[0].name if res.arm else "")  \
        or res.terminal != TerminalState.FAILED  # ran without crash
    assert len(res.manual_demotions) == 2
    for dem in res.manual_demotions:
        assert dem["exit_ok"] is True
        assert "argv" in dem
    # PR body should contain sentinel, no checkbox line
    body = _phase6_body(out)
    assert "No manual testing needed" in body
    assert "- [ ]" not in body
    # Zero executable rows here, but demoted rows keep the covered-by sentinel.
    assert MANUAL_TESTING_SENTINEL in body
    assert MANUAL_TESTING_SENTINEL_STATIC not in body


def test_phase6_all_automated_keeps_covered_sentinel():
    """Row 12: a matrix with executable rows keeps the covered-by sentinel."""
    res, out = _run_inline(plan_content=_AUTOMATED_PLAN)
    body = _phase6_body(out)
    assert MANUAL_TESTING_SENTINEL in body
    assert MANUAL_TESTING_SENTINEL_STATIC not in body
    assert "plan matrix fully automated" in _audit(out)


def test_phase6_no_matrix_plan_keeps_covered_sentinel():
    """Row 13: a found plan with no matrix must not claim a matrix exists."""
    res, out = _run_inline(plan_content=_NO_MATRIX_PLAN)
    body = _phase6_body(out)
    assert MANUAL_TESTING_SENTINEL in body
    assert MANUAL_TESTING_SENTINEL_STATIC not in body


def test_phase6_plan_blind_keeps_covered_sentinel(monkeypatch, tmp_path):
    """Row 14: plan-blind run with no manual items keeps the covered-by sentinel."""
    monkeypatch.setenv("PLANS_DIR", str(tmp_path))
    res, out = _run_inline(plan_content="")
    body = _phase6_body(out)
    assert MANUAL_TESTING_SENTINEL in body
    assert MANUAL_TESTING_SENTINEL_STATIC not in body
    assert "phase6 (plan-blind)" in _audit(out)


def test_phase6_zero_executable_rows_writes_static_wording():
    """Row 11: zero executable rows -> static wording, one heading, CLEARED, audit line."""
    res, out = _run_inline(plan_content=_STATIC_PLAN)
    body = _phase6_body(out)
    assert MANUAL_TESTING_SENTINEL_STATIC in body
    assert MANUAL_TESTING_SENTINEL not in body
    assert body.count("## Manual Testing") == 1
    assert manual_testing_clearance(body) == "CLEARED"
    assert "zero executable rows" in _audit(out)


def test_phase6_one_hold_stays_held():
    """Test B: one row holds, one demoted -> HELD, exactly one checkbox line,
    manual_demotions has exactly one entry."""
    probes = {
        "bin/test-page-load": True,
    }
    canned_recheck = [
        {"n": 1, "hold": True},
        {"n": 2, "probe": ["bin/test-page-load"]},
    ]
    res, out = _run_inline(
        canned_extra={"manual-recheck": canned_recheck},
        probes=probes,
    )
    assert len(res.manual_demotions) == 1
    assert res.manual_demotions[0]["exit_ok"] is True
    # PR body should have exactly one checkbox
    actions = _actions(out)
    body_edits = [a for a in actions if a.get("action") == "pr_edit_body"]
    if body_edits:
        body = body_edits[-1].get("body", "")
        assert "No manual testing needed" not in body
        checkboxes = [ln for ln in body.splitlines() if ln.strip().startswith("- [ ]")]
        assert len(checkboxes) == 1


def _run_inline_body(monkeypatch, body, render_ok):
    """_run_inline with a starting PR body; render_ok=False makes every GitHub render fail."""
    from harness import manual_html
    if not render_ok:
        monkeypatch.setattr(manual_html, "render_markdown", lambda *a, **k: None)
    fixture = dict(_INLINE_FIXTURE, pr_meta=dict(_INLINE_FIXTURE["pr_meta"], body=body))
    canned = dict(CANNED, **{"manual-recheck": [{"n": 1, "hold": True}, {"n": 2, "hold": True}]})
    out = tempfile.mkdtemp(prefix="postplan-test-inline-")
    from harness.adapters.probe import FixtureProbe
    llm = FixtureLlm(UsageLedger(), canned)
    runner.run(fixture, out, llm, mode="replay", headless=True, probe=FixtureProbe(fixture))
    return out


def test_phase6_failed_render_still_writes_the_manual_rows(monkeypatch):
    """A failed render must not drop the plan's manual rows from a body with no section."""
    out = _run_inline_body(monkeypatch, "Summary of the change.\n", render_ok=False)
    body = _phase6_body(out)
    assert body.count("## Manual Testing") == 1
    assert "Eyeball the widget" in body and "Confirm the page loads" in body
    assert "No manual testing needed" not in body
    audit = _audit(out)
    assert "render failed — Manual Testing section written, state kept HELD" in audit
    assert "already carries clearance state" not in audit


@pytest.mark.parametrize("example", [
    "```markdown\n## Manual Testing\n- [ ] **Row 9** — example\n```\n",
    "```markdown\n ## Manual Testing\n- [ ] **Row 9** — example\n```\n",
    "<!-- example\nManual Testing\n---\n-->\n",
])
def test_phase6_failed_render_writes_the_rows_after_an_example_heading(monkeypatch, example):
    """A heading in a fence or HTML block is not the section, so the plan's rows still go in."""
    out = _run_inline_body(monkeypatch, "Summary of the change.\n\n" + example, render_ok=False)
    body = _phase6_body(out)
    assert "Eyeball the widget" in body and "Confirm the page loads" in body
    assert "render failed — Manual Testing section written, state kept HELD" in _audit(out)


def test_phase6_failed_render_keeps_an_existing_section(monkeypatch):
    """A body that already has a Manual Testing heading gets no second section."""
    start = "Summary.\n\n## Manual Testing\n\n- [ ] **Check it** by hand\n"
    out = _run_inline_body(monkeypatch, start, render_ok=False)
    body = _phase6_body(out)
    assert body.count("## Manual Testing") == 1
    assert "Eyeball the widget" not in body
    assert "phase6: PR body already carries clearance state HELD" in _audit(out)


# --- An open box outside the section Phase 6 writes ---------------------------


def _run_automated_with_body(body):
    """_run_inline on the fully automated plan, with a starting PR body."""
    fixture = dict(_INLINE_FIXTURE, plan_content=_AUTOMATED_PLAN,
                   pr_meta=dict(_INLINE_FIXTURE["pr_meta"], body=body))
    out = tempfile.mkdtemp(prefix="postplan-test-inline-")
    from harness.adapters.probe import FixtureProbe
    llm = FixtureLlm(UsageLedger(), dict(CANNED))
    runner.run(fixture, out, llm, mode="replay", headless=True, probe=FixtureProbe(fixture))
    return out


@pytest.mark.parametrize("lead", ["### Manual Testing", "## manual testing", "## Testing by hand"])
def test_phase6_open_box_under_near_miss_heading_holds(lead):
    out = _run_automated_with_body(f"{lead}\n\n- [ ] open\n")
    body = _phase6_body(out)
    assert MANUAL_TESTING_SENTINEL in body
    assert manual_testing_verdict(body) == "HELD"
    assert "outside Manual Testing — state kept HELD" in _audit(out)


def test_phase6_ticked_box_under_near_miss_heading_clears():
    out = _run_automated_with_body("### Manual Testing\n\n- [x] open\n")
    assert manual_testing_verdict(_phase6_body(out)) == "CLEARED"
    assert "outside Manual Testing — state kept HELD" not in _audit(out)


# --- Phase 5: the sticky verdict comment, end to end -------------------------

class ScriptedToolLlm(FixtureLlm):
    """FixtureLlm whose tooled calls follow a script: one reply per purpose, in order.

    `review()` and `re_review()` both go through `call_tooled`, so a per-purpose list is
    what lets one run hand back verdict 1 and then a different verdict 2.
    """
    def __init__(self, ledger, canned, scripts):
        super().__init__(ledger, dict(canned))
        self.scripts = {k: list(v) for k, v in scripts.items()}

    def call_tooled(self, purpose, model, prompt, **kw):
        queue = self.scripts.get(purpose)
        if queue:
            self.canned[purpose] = queue.pop(0)
        return super().call_tooled(purpose, model, prompt, **kw)


@pytest.fixture
def sticky_tmp():
    """Yields a fresh pr number and removes the /tmp verdict files it leaves behind."""
    used = []

    def _next(n):
        used.append(n)
        return n

    yield _next
    for n in used:
        for path in glob.glob(f"/tmp/post-plan-fidelity-*-{n}*"):
            try:
                os.unlink(path)
            except OSError:
                pass


def _sticky_run(tmp_path, pr, scripts, **over):
    out = str(tmp_path / f"out{pr}")
    canned = dict(CANNED)
    llm = ScriptedToolLlm(UsageLedger(), canned, scripts)
    fx = _fixture(pr_number=pr, **over)
    fx["pr_meta"] = dict(fx["pr_meta"], number=pr)
    res = runner.run(fx, out, llm, mode="replay")
    return res, out


def _sticky_body(out):
    posts = [a for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert len(posts) == 1, posts
    return posts[0]["body"]


def test_replay_a_clean_run_posts_the_sticky_then_arms(tmp_path, sticky_tmp):
    """(a) The comment is posted BEFORE `--auto`, because `--auto` can merge instantly."""
    pr = sticky_tmp(7101)
    res, out = _sticky_run(tmp_path, pr,
                           {})
    assert res.terminal == TerminalState.SHIPPED_ARMED
    acts = [a["action"] for a in _actions(out)]
    assert acts.count("pr_merge_auto") >= 1
    assert acts.index("pr_sticky_verdict") < acts.index("pr_merge_auto")
    assert _sticky_body(out).splitlines()[-1] == "<!-- pr-ready-verdict -->"


class _TwoShaGit(runner.ReplayGit):
    """commit_all hands back a distinct sha per commit, so the Phase-2 commit can
    be told apart from any later one (ReplayGit returns the same sha for both)."""

    def commit_all(self, message):
        super().commit_all(message)
        return f"replay-sha-{len(self.commit_messages)}"


def test_replay_g_phase7_keys_ci_on_the_phase2_commit(tmp_path, sticky_tmp, monkeypatch):
    monkeypatch.setattr(runner, "ReplayGit", _TwoShaGit)
    pr = sticky_tmp(7107)
    res, _ = _sticky_run(tmp_path, pr, {})
    assert res.ci_head == "replay-sha-1"


def test_replay_a_failed_sticky_post_does_not_change_arming(tmp_path, sticky_tmp):
    """The skill's own post is `|| true`. A new hold here would change what arming means."""
    pr = sticky_tmp(7106)
    res, out = _sticky_run(tmp_path, pr,
                           {},
                           sticky_comment_id="")
    assert res.sticky_error == "sticky-post-failed"
    assert res.sticky_comment_id is None
    assert res.terminal == TerminalState.SHIPPED_ARMED
    assert [a["action"] for a in _actions(out)].count("pr_merge_auto") >= 1


def test_sticky_bodies_are_gitignored():
    """LiveGh writes the body under the run dir; it must never show up as a repo change."""
    proc = subprocess.run(
        ["git", "check-ignore", "-q", "tools/postplan-harness/out/run/sticky-verdict-1.md"],
        cwd=os.path.join(ROOT, "..", ".."),
    )
    assert proc.returncode == 0


# ---------------------------------------------------------------------------
# Phase 10 / 11 tests
# ---------------------------------------------------------------------------

def test_phase10_and_11_logged(tmp_path, sticky_tmp):
    """Phase 10 log line precedes Phase 11; Phase 11 logs even on a failed run."""
    # (a) clean run
    pr = sticky_tmp(7108)
    res, out = _sticky_run(tmp_path, pr,
                           {})
    with open(os.path.join(out, "audit.log")) as fh:
        log_lines = fh.read().splitlines()

    phase10_idx = next(i for i, l in enumerate(log_lines)
                       if "phase10: preview environment skipped" in l)
    phase11_idx = next(i for i, l in enumerate(log_lines)
                       if "phase11: no adapter scratch to remove" in l)
    assert phase10_idx < phase11_idx

    # Failed run: pr-copy missing causes HarnessError -> FAILED terminal
    pr2 = sticky_tmp(7109)
    out2 = str(tmp_path / f"out{pr2}")
    canned_no_copy = {k: v for k, v in CANNED.items() if k != "pr-copy"}
    llm2 = ScriptedToolLlm(UsageLedger(), canned_no_copy, {})
    fx2 = _fixture(pr_number=pr2)
    fx2["pr_meta"] = dict(fx2["pr_meta"], number=pr2)
    res2 = runner.run(fx2, out2, llm2, mode="replay")
    assert res2.terminal == TerminalState.FAILED
    with open(os.path.join(out2, "audit.log")) as fh:
        log2 = fh.read()
    assert "phase11: no adapter scratch to remove" in log2


def test_phase11_cleanup_error_ignored(tmp_path, sticky_tmp):
    """close() raising must not change the terminal state."""
    pr = sticky_tmp(7110)
    out = str(tmp_path / f"out{pr}")

    class BoomLlm(ScriptedToolLlm):
        def close(self):
            raise RuntimeError("boom")

    canned = dict(CANNED)
    llm = BoomLlm(UsageLedger(), canned,
                  {})
    fx = _fixture(pr_number=pr)
    fx["pr_meta"] = dict(fx["pr_meta"], number=pr)
    res = runner.run(fx, out, llm, mode="replay")

    assert res.terminal == TerminalState.SHIPPED_ARMED
    with open(os.path.join(out, "audit.log")) as fh:
        log = fh.read()
    assert "phase11: cleanup error ignored" in log
# ---------------------------------------------------------------------------
# Phase 2 background CI watch — replay cases (a)–(e). See plan phase 6.3.
# ---------------------------------------------------------------------------


class _LiveShapedGit(runner.ReplayGit):
    """ReplayGit plus the two methods runner.run only calls when live=True.

    head() deliberately returns a different value than commit_all(), so case (b)
    proves the background watch is keyed on the POST-rebase head SHA.
    """

    POST_REBASE_SHA = "postrebase0000000000000000000000000000ab"

    def rebase_onto(self, base="origin/master"):
        return

    def head(self):
        return self.POST_REBASE_SHA


class _FakePopen:
    """gh pr checks stand-in for the live-shaped run: always green, never spawns."""

    def __init__(self, *a, **k):
        self.returncode = 0
        self.args = a[0] if a else []

    # Phase 5 posts the sticky verdict through subprocess.run, which uses Popen as a
    # context manager. Without these the fake stands in only for the direct Popen calls.
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def communicate(self, input=None, timeout=None):
        return "", ""

    def poll(self):
        return self.returncode

    def terminate(self):
        return

    def kill(self):
        return

    def wait(self, timeout=None):
        return self.returncode


def _run_live_shaped(monkeypatch, out, canned_extra=None, fixture=None):
    """Replay fixtures driven down the live-shaped arm of runner.run.

    mode="replay" keeps git/gh fake (no network, no pushes) while live=True turns
    on exactly the branches this plan touches: the Phase 2 watch start, the
    Phase 7 reuse, and the reap in the finally.
    """
    from harness.adapters.probe import FixtureProbe

    fx = fixture if fixture is not None else _INLINE_FIXTURE
    monkeypatch.setattr(runner, "ReplayGit", _LiveShapedGit)
    canned = dict(CANNED)
    if canned_extra:
        canned.update(canned_extra)
    llm = FixtureLlm(UsageLedger(), canned)
    return runner.run(fx, out, llm, mode="replay", headless=True,
                      live=True, probe=FixtureProbe(fx),
                      state_dir=os.path.join(out, "state"))


def _ci_files(out):
    return [f for f in os.listdir(out) if f.startswith("ci-") and f.endswith(".json")]


def test_replay_starts_no_background_watch(monkeypatch, tmp_path):
    """(a) A plain replay run never touches CI: no watch, no outcome file."""
    started = []
    monkeypatch.setattr(ciwatch, "start_background_watch",
                        lambda *a, **k: started.append(a))

    out = str(tmp_path / "out")
    from harness.adapters.probe import FixtureProbe
    llm = FixtureLlm(UsageLedger(), CANNED)
    runner.run(_INLINE_FIXTURE, out, llm, mode="replay", headless=True,
               probe=FixtureProbe(_INLINE_FIXTURE))

    assert started == [], "a replay run started a background CI watch"
    assert _ci_files(out) == []


def test_live_push_starts_background_watch_with_head_sha(monkeypatch, tmp_path):
    """(b) The watch is keyed on the post-rebase head, not the pre-rebase commit."""
    seen = []
    monkeypatch.setattr(ciwatch, "start_background_watch",
                        lambda w, pr, sha, out_dir, **k: seen.append((pr, sha, out_dir)))
    monkeypatch.setattr(ciwatch, "watch_live",
                        lambda *a, **k: ciwatch.CiOutcome(0, [], "stub watch_live"))

    out = str(tmp_path / "out")
    _run_live_shaped(monkeypatch, out)

    assert len(seen) == 1, f"expected exactly one background watch, got {len(seen)}"
    pr, sha, out_dir = seen[0]
    assert pr == _INLINE_FIXTURE["pr_number"]
    assert sha == _LiveShapedGit.POST_REBASE_SHA
    assert not sha.startswith("replay-sha-"), "keyed on the pre-rebase commit SHA"
    assert out_dir == out


def _live_arm_c15(monkeypatch, tmp_path, probe_result, bg=None):
    """Run the live-shaped arm and return condition (15)'s ConditionResult."""
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: bg)
    monkeypatch.setattr(ciwatch, "watch_live",
                        lambda *a, **k: ciwatch.CiOutcome(0, [], "stub watch_live"))
    monkeypatch.setattr(ciwatch, "probe_failed_checks", lambda w, pr: list(probe_result))
    monkeypatch.setattr(ciwatch, "reap_background_watch", lambda *a, **k: None)
    res = _run_live_shaped(monkeypatch, str(tmp_path / "out"))
    return [c for c in res.arm.conditions if c.number == 15][0]


def test_live_probe_failure_holds_condition_15(monkeypatch, tmp_path):
    """The live arm actually calls probe_failed_checks.

    runner.py's condition-(15) block is inside `if live and pr:` and is wrapped in a
    broad try/except that falls back to []. Every other test in this file runs
    live=False, so without this case a typo in an attribute name would degrade the
    condition to a silent no-op in production while the suite stayed green.
    """
    c15 = _live_arm_c15(monkeypatch, tmp_path, ["pytest (stdlib harness)"])
    assert c15.blocked is True
    assert "pytest (stdlib harness)" in c15.reason


def test_live_arm_consults_aggregator_required(monkeypatch, tmp_path):
    """The live arm reads master protection once, for the exact aggregator context."""
    from harness.adapters.ghad import RecordingGh
    calls = []

    def _fake(self, context):
        calls.append(context)
        return True

    monkeypatch.setattr(RecordingGh, "aggregator_required", _fake)
    c15 = _live_arm_c15(monkeypatch, tmp_path, ["pytest (stdlib harness)"])
    assert calls == ["All checks settled"]
    assert c15.blocked is False
    assert "pytest (stdlib harness)" in c15.warning


def test_live_probe_clean_clears_condition_15(monkeypatch, tmp_path):
    """Negative control: an empty probe must not manufacture a hold."""
    c15 = _live_arm_c15(monkeypatch, tmp_path, [])
    assert c15.blocked is False


def test_live_finished_background_watch_feeds_condition_15(monkeypatch, tmp_path):
    """A background watch that already resolved to `failure` contributes its names.

    Exercises the bg_ci.done / bg_ci.status / bg_ci.failed attribute reads, which the
    bg=None cases above short-circuit past. A rename on any of the three raises inside
    the try/except and silently clears the hold; this case fails instead.
    """
    bg = ciwatch.BackgroundWatch(sha="deadbeef", pr=_INLINE_FIXTURE["pr_number"],
                                 worktree=".", path=str(tmp_path / "ci.json"),
                                 started=0.0)
    bg.status, bg.failed = "failure", ["E2E Tests"]
    bg.done.set()
    c15 = _live_arm_c15(monkeypatch, tmp_path, [], bg=bg)
    assert c15.blocked is True
    assert "E2E Tests" in c15.reason


def test_phase7_reuses_background_outcome(monkeypatch, tmp_path):
    """(c) A terminal outcome for this head makes Phase 7 a lookup, not a watch."""
    out = tmp_path / "out"
    out.mkdir()
    sha = _LiveShapedGit.POST_REBASE_SHA
    (out / f"ci-{sha}.json").write_text(json.dumps({
        "sha": sha, "pr": _INLINE_FIXTURE["pr_number"], "status": "success",
        "exit_code": 0, "failed_checks": [], "probe": [],
        "evidence": "seeded", "started": 0.0, "finished": 1.0,
    }, indent=2, sort_keys=True))

    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)

    def boom(*a, **k):
        raise AssertionError("watch_live ran despite a reusable outcome on disk")

    monkeypatch.setattr(ciwatch, "watch_live", boom)

    res = _run_live_shaped(monkeypatch, str(out))
    assert res.ci_outcome == "green"


def test_background_watch_is_reaped_on_harness_error(monkeypatch, tmp_path):
    """(d) A failure after the push still reaps the watcher and still reports."""
    handle = types.SimpleNamespace(
        path="/tmp/ci-sentinel.json", sha=_LiveShapedGit.POST_REBASE_SHA)
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: handle)
    reaped = []
    monkeypatch.setattr(ciwatch, "reap_background_watch",
                        lambda bg, **k: reaped.append(bg))

    def _boom(*a, **k):
        raise HarnessError("forced-failure", "raised after the phase 2 push")

    monkeypatch.setattr(runner, "_review_base", _boom)

    out = str(tmp_path / "out")
    res = _run_live_shaped(monkeypatch, out)

    assert reaped == [handle], "the watcher was not reaped on the error path"
    assert res.terminal == TerminalState.FAILED
    assert res.error_kind == "forced-failure"
    assert os.path.exists(os.path.join(out, "result.json"))


def test_background_watch_is_reaped_on_normal_completion(monkeypatch, tmp_path):
    """(e) The happy path reaps exactly once and leaves a settled outcome file.

    Paired with (d): (e) alone still passes if the reap sits inside the try body,
    so the pair is what pins it to the finally.
    """
    monkeypatch.setattr(ciwatch.subprocess, "Popen", _FakePopen)
    reaped = []
    real_reap = ciwatch.reap_background_watch

    def counting_reap(bg, **k):
        reaped.append(bg)
        return real_reap(bg, **k)

    monkeypatch.setattr(ciwatch, "reap_background_watch", counting_reap)

    out = str(tmp_path / "out")
    res = _run_live_shaped(monkeypatch, out)

    assert len(reaped) == 1 and reaped[0] is not None
    path = os.path.join(out, f"ci-{_LiveShapedGit.POST_REBASE_SHA}.json")
    data = json.loads(open(path).read())
    assert data["status"] in ("success", "failure", "timeout")
    assert res.ci_outcome == "green"


# ---------------------------------------------------------------------------
# audit.log as a LIVE progress signal. bin/fleet-status reads this file to render
# a harness row mid-run; before it was written incrementally, every harness row
# showed "(no output yet — headless runs flush at exit)" for the whole run,
# because the other two sources fleet-status tries are both empty on this engine
# (the harness prints nothing until exit, and its bounded `claude -p` calls carry
# no --session-id for the transcript glob to key on).
# ---------------------------------------------------------------------------


class _AuditSnoopLlm(ScriptedToolLlm):
    """Snapshots audit.log ON DISK at the first LLM call, i.e. while run() is mid-flight.

    Reading the file after run() returns would pass even with the old exit-time-only
    write, so the assertion has to happen from inside the run. An LLM call is the
    hook because it is the only harness seam a test can occupy mid-phase.
    """

    def __init__(self, ledger, canned, scripts, audit_path):
        super().__init__(ledger, canned, scripts)
        self._audit_path = audit_path
        self.snapshot = None

    def _snap(self):
        if self.snapshot is not None:
            return
        try:
            with open(self._audit_path) as fh:
                self.snapshot = fh.read()
        except OSError:
            self.snapshot = ""

    def call(self, purpose, model, prompt, *a, **kw):
        self._snap()
        return super().call(purpose, model, prompt, *a, **kw)

    def call_tooled(self, purpose, model, prompt, **kw):
        self._snap()
        return super().call_tooled(purpose, model, prompt, **kw)


def _snoop_run(tmp_path, pr, scripts, **over):
    """_sticky_run with an LLM that captures the on-disk audit.log mid-run."""
    out = str(tmp_path / f"out{pr}")
    canned = dict(CANNED)
    llm = _AuditSnoopLlm(UsageLedger(), canned, scripts,
                         os.path.join(out, "audit.log"))
    fx = _fixture(pr_number=pr, **over)
    fx["pr_meta"] = dict(fx["pr_meta"], number=pr)
    res = runner.run(fx, out, llm, mode="replay")
    return res, out, llm


def test_audit_log_is_populated_mid_run(tmp_path, sticky_tmp):
    """audit.log carries phase lines BEFORE the run ends — the whole point of the mirror."""
    pr = sticky_tmp(7130)
    res, out, llm = _snoop_run(tmp_path, pr,
                               {})
    assert llm.snapshot is not None, "the run made no LLM call, so nothing was sampled"
    assert "phase1 plan:" in llm.snapshot, llm.snapshot
    # The sampled text must match the format bin/fleet-status greps for: `[HH:MM:SS] phase…`
    # The leading `postplan: fired-by=` attribution line is not a phase line; skip it.
    first = next(ln for ln in llm.snapshot.splitlines() if "postplan: fired-by=" not in ln)
    assert re.match(r"^\[\d{2}:\d{2}:\d{2}\] phase", first), first


def test_audit_log_truncated_for_a_reused_out_dir(tmp_path, sticky_tmp):
    """A stale tail read as live progress is worse than the placeholder — so truncate."""
    pr = sticky_tmp(7132)
    out = str(tmp_path / f"out{pr}")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "audit.log"), "w") as fh:
        fh.write("[00:00:00] phase9: LEFTOVER FROM A PREVIOUS RUN\n")

    canned = dict(CANNED)
    llm = _AuditSnoopLlm(UsageLedger(), canned,
                         {},
                         os.path.join(out, "audit.log"))
    fx = _fixture(pr_number=pr)
    fx["pr_meta"] = dict(fx["pr_meta"], number=pr)
    runner.run(fx, out, llm, mode="replay")

    assert "LEFTOVER" not in (llm.snapshot or ""), llm.snapshot
    with open(os.path.join(out, "audit.log")) as fh:
        assert "LEFTOVER" not in fh.read()


# ---------------------------------------------------------------------------
# Phase 2c: conformance reader seams
# ---------------------------------------------------------------------------

_PLAN_WITH_TEST_FOO = (
    "# Synthetic conformance re-run test plan\n\n"
    "## Verification Matrix\n\n"
    "| # | What | Test type | Timing | Test file |\n"
    "|---|------|-----------|--------|----------|\n"
    "| 1 | foo passes | PHPUnit | post-impl | `tests/test_foo.py` |\n"
)


_PLAN_RENAMED_AGENT = (
    "# Synthetic rename-source conformance plan\n\n"
    "## Critical Files\n\n"
    "- `.claude/agents/sonnet-4-6.md` — renamed to sonnet-5-5.md\n"
)

_PLAN_RENAME_TARGET_ONLY = (
    "# Synthetic scope-conformance plan\n\n"
    "## Critical Files\n\n"
    "- `.claude/agents/sonnet-5-5.md` — the rename target\n"
)


class _RenameGit(runner.ReplayGit):
    """changed_files lists only the rename target; conformance_files adds the source."""
    def changed_files(self, base="origin/master"):
        return [".claude/agents/sonnet-5-5.md"]

    def conformance_files(self, base="origin/master"):
        return [".claude/agents/sonnet-5-5.md", ".claude/agents/sonnet-4-6.md"]


def test_conformance_reads_rename_sources_not_changed_files(tmp_path, monkeypatch):
    """PR #2514 shape: the plan names the rename source as a Critical File, only the
    target is in `changed_files`. The conformance check must read `conformance_files`.

    Mutation caught: revert either `conformance.check(plan, conf_files, ...)` or
    `_inject_residual_phases(copy, plan, conf_files, log)` to `files` and
    `MISSING-FILE: .claude/agents/sonnet-4-6.md` reappears.
    """
    monkeypatch.setattr(runner, "ReplayGit", _RenameGit)
    seen: list[list[str]] = []
    real_inject = runner._inject_residual_phases

    def _spy(copy, plan, files, log):
        seen.append(list(files))
        return real_inject(copy, plan, files, log)

    monkeypatch.setattr(runner, "_inject_residual_phases", _spy)
    out = str(tmp_path / "out")
    os.makedirs(out)
    fx = _fixture(plan_content=_PLAN_RENAMED_AGENT)
    res = runner.run(fx, out, FixtureLlm(UsageLedger(), CANNED), mode="replay")

    assert res.unresolved_conformance == []
    assert not any("MISSING-FILE" in line for line in res.audit)
    assert seen and ".claude/agents/sonnet-4-6.md" in seen[0]


def test_scope_conformance_still_reads_changed_files_not_rename_sources(tmp_path, monkeypatch):
    """Scope conformance keeps `changed_files`, so a rename source never shows up as
    an unplanned file and creates a new hold.

    Mutation caught: pass `conf_files` to `scope_conformance.scope_notes` and the old
    path is handed to the unplanned-file check.
    """
    monkeypatch.setattr(runner, "ReplayGit", _RenameGit)
    seen: list[list[str]] = []
    real_notes = runner.scope_conformance.scope_notes

    def _spy(plan, changed_files, diff_body, pr_body, *a, **kw):
        seen.append(list(changed_files))
        return real_notes(plan, changed_files, diff_body, pr_body, *a, **kw)

    monkeypatch.setattr(runner.scope_conformance, "scope_notes", _spy)
    out = str(tmp_path / "out")
    os.makedirs(out)
    fx = _fixture(plan_content=_PLAN_RENAME_TARGET_ONLY)
    runner.run(fx, out, FixtureLlm(UsageLedger(), CANNED), mode="replay")

    assert seen, "scope_notes was never called"
    assert all(".claude/agents/sonnet-4-6.md" not in files for files in seen)
    assert ".claude/agents/sonnet-5-5.md" in seen[0]


# ---------------------------------------------------------------------------
# Live-shaped Phase 6.7 ticking seam
# ---------------------------------------------------------------------------

_TICK_ROW_BODY = "## Manual Testing\n\n- [ ] **Row 1** — `bin/test-foo`\n"


def _run_live_shaped_ticking(monkeypatch, tmp_path, *, llm, github_ticks=True):
    """Live-shaped run with Phase 6.7 faked. The tick step rewrites the body GitHub
    holds (RecordingGh.fixture['pr_meta']['body']) from the harness's own last write and
    leaves _body_override alone, which is the state LiveGh is in after tick-rows.sh."""
    import copy
    from pathlib import Path
    from harness import manual_testing as mt
    from harness.adapters.ghad import RecordingGh
    from harness.adapters.probe import FixtureProbe

    fx = copy.deepcopy(_INLINE_FIXTURE)
    fx["pr_meta"]["body"] = _TICK_ROW_BODY
    created = []

    class _CapturingGh(RecordingGh):
        def __init__(self, out_dir, fixture=None):
            super().__init__(out_dir, fixture)
            created.append(self)

    def fake_run_script(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            if github_ticks:
                gh = created[0]
                gh.fixture["pr_meta"]["body"] = (gh._body_override or "").replace(
                    "- [ ] **Row 1**", "- [x] **Row 1**")
            return 0, "TICKED: 1\nTICKED-ROW: Row 1\nTICK-COMPLETE\n", ""
        return 0, "ROW Row 1 PASS\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(runner, "ReplayGit", _LiveShapedGit)
    monkeypatch.setattr(runner, "RecordingGh", _CapturingGh)
    monkeypatch.setattr(mt, "_run_script", fake_run_script)
    monkeypatch.setattr(mt, "_load_script", lambda show, sha, paths, pr: Path(paths[0]))
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("inline-phase6-test", ""))
    monkeypatch.setattr(mt, "ROWS_TMPFILE", str(tmp_path / "rows-{pr}.txt"))
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    monkeypatch.setattr(ciwatch, "watch_live",
                        lambda *a, **k: ciwatch.CiOutcome(0, [], "stub watch_live"))
    monkeypatch.setattr(ciwatch, "probe_failed_checks", lambda w, pr: [])
    monkeypatch.setattr(ciwatch, "reap_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    res = runner.run(fx, out, llm, mode="replay", headless=True, live=True,
                     probe=FixtureProbe(fx), state_dir=str(tmp_path / "state"))
    return res, out


def test_live_shaped_out_of_band_tick_clears_condition_1(monkeypatch, tmp_path):
    res, _ = _run_live_shaped_ticking(
        monkeypatch, tmp_path, llm=FixtureLlm(UsageLedger(), CANNED))
    c1 = next(c for c in res.arm.conditions if c.number == 1)
    assert c1.blocked is False
    assert res.manual_testing["all_ticked"] is True


def test_live_shaped_unconfirmed_tick_keeps_condition_1_held(monkeypatch, tmp_path):
    res, _ = _run_live_shaped_ticking(
        monkeypatch, tmp_path, llm=FixtureLlm(UsageLedger(), CANNED), github_ticks=False)
    c1 = next(c for c in res.arm.conditions if c.number == 1)
    assert c1.blocked is True
    assert res.manual_testing["all_ticked"] is False
    assert "tick-unconfirmed:Row 1" in res.manual_testing["errors"]


# ---- Phase 7 CI fix loop ----

_INCIDENT_FAILED = ["Shell harness regression tests", "Tests and Analysis"]
_CHECKS = [{"name": n, "state": "FAILURE",
            "link": f"https://github.com/o/r/actions/runs/9{i}/job/8{i}"}
           for i, n in enumerate(_INCIDENT_FAILED)]


def _red_fixture(**extra):
    fx = json.loads(json.dumps(_INLINE_FIXTURE))
    fx["checks_outcome"] = {"exit": 8, "failed": list(_INCIDENT_FAILED)}
    fx.update(extra)
    return fx


def _audit(out):
    with open(os.path.join(out, "audit.log")) as f:
        return f.read()


class _TwoShaLiveGit(_LiveShapedGit):
    instances: list = []

    def __init__(self, fixture):
        super().__init__(fixture)
        _TwoShaLiveGit.instances.append(self)

    def commit_all(self, message):
        super(_LiveShapedGit, self).commit_all(message)
        return f"replay-sha-{len(self.commit_messages)}"


class _NoEditLiveGit(_LiveShapedGit):
    """_LiveShapedGit whose fix-commit path records the message but returns '' (no change)."""

    def commit_all(self, message):
        if message.startswith("fix: address Phase 7 CI failures"):
            self.commit_messages.append(message)
            return ""
        return super(_LiveShapedGit, self).commit_all(message)


def _run_live_shaped_with(monkeypatch, out, *, git_cls, fixture, canned_extra=None, llm=None):
    from harness.adapters.probe import FixtureProbe
    if hasattr(git_cls, "instances"):
        git_cls.instances.clear()
    monkeypatch.setattr(runner, "ReplayGit", git_cls)
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    canned = dict(CANNED)
    if canned_extra:
        canned.update(canned_extra)
    if llm is None:
        llm = FixtureLlm(UsageLedger(), canned)
    fx = fixture if fixture is not None else _INLINE_FIXTURE
    res = runner.run(fx, out, llm, mode="replay", headless=True,
                     live=True, probe=FixtureProbe(fx),
                     state_dir=os.path.join(out, "state"))
    return res, llm


def test_phase7_green_ci_makes_no_ci_fix_call(monkeypatch, tmp_path):
    class _RecordingLiveShapedGit(_LiveShapedGit):
        instances: list = []

        def __init__(self, fixture):
            super().__init__(fixture)
            type(self).instances.append(self)

    out = str(tmp_path / "out")
    _run_live_shaped_with(monkeypatch, out, git_cls=_RecordingLiveShapedGit,
                          fixture=_INLINE_FIXTURE)
    audit = _audit(out)
    assert "phase7 ci-fix" not in audit
    assert "fix: address Phase 7 CI failures" not in audit
    assert len(_RecordingLiveShapedGit.instances) == 1
    commits = _RecordingLiveShapedGit.instances[0].commit_messages
    assert commits, "ReplayGit recorded no commits; the check below would be vacuous"
    assert not any("fix: address Phase 7 CI failures" in m for m in commits)


def test_phase7_red_ci_without_rewatch_script_passes_through(monkeypatch, tmp_path):
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    res = _run_live_shaped(monkeypatch, out, fixture=_red_fixture())
    assert res.ci_outcome == "failed"
    assert "phase7 ci-fix" not in _audit(out)


def test_phase7_incident_red_ci_is_fixed_and_rewatched(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=_red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}]),
    )
    assert res.ci_outcome == "green"
    assert res.ci_head == "replay-sha-2"
    audit = _audit(out)
    assert "phase7 ci-fix attempt 1: model=claude-opus-5-6 outcome=fixed" in audit
    git = _TwoShaLiveGit.instances[-1]
    assert any(m.startswith("fix: address Phase 7 CI failures (attempt 1)")
               for m in git.commit_messages)


def test_phase7_ci_fix_usage_pause_still_fails_run(monkeypatch, tmp_path):
    """A usage pause in ci-fix stays FAILED/75."""
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": {"kind": "usage-pause"}},
        fixture=_red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}]),
    )
    assert res.terminal == TerminalState.FAILED
    assert res.error_kind == "usage-pause"
    assert res.error == "usage-pause: ci-fix"
    assert runner.exit_code_for(res) == 75
    audit = _audit(out)
    assert "PAUSED: usage-pause: ci-fix" in audit


def test_replay_pr_merged_before_cifix_ends_already_shipped(monkeypatch, tmp_path):
    """The PR merged before attempt 1: no ci-fix call, ALREADY_SHIPPED, exit 0."""
    out = str(tmp_path / "out")
    fx = _red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}])
    fx["merged_pr"] = {"number": fx["pr_number"], "url": "https://example.invalid/pr"}
    res, llm = _run_live_shaped_with(
        monkeypatch, out, git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]}, fixture=fx)
    assert res.terminal == TerminalState.ALREADY_SHIPPED
    assert res.final_pr_state == "MERGED"
    assert res.pr_number == fx["pr_number"]
    assert runner.exit_code_for(res) == 0
    assert not os.path.exists(os.path.join(out, "ci-fix-1"))
    assert "merged before attempt 1" in _audit(out)


def test_phase7_signoff_only_red_is_green(monkeypatch, tmp_path):
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    fx = _red_fixture(
        checks_outcome={"exit": 8, "failed": ["human-signoff"]},
        ci_fix_rewatch=[],
    )
    res = _run_live_shaped(monkeypatch, out, fixture=fx)
    assert res.ci_outcome == "green"
    audit = _audit(out)
    assert "only human-signoff failed" in audit
    assert "ci-fix attempt" not in audit


def test_phase7_exit8_without_names_is_not_washed_green(monkeypatch, tmp_path):
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    fx = _red_fixture(
        checks_outcome={"exit": 8, "failed": []},
        ci_fix_rewatch=[],
    )
    res = _run_live_shaped(monkeypatch, out, fixture=fx)
    assert res.ci_outcome == "failed"


def test_phase7_rollup_only_never_calls_fixer(monkeypatch, tmp_path):
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    fx = _red_fixture(
        checks_outcome={"exit": 8, "failed": ["Tests and Analysis"]},
        ci_checks=_CHECKS,
        ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]}],
    )
    res = _run_live_shaped(monkeypatch, out, fixture=fx)
    acts = _actions(out)
    assert sum(1 for a in acts if a.get("action") == "run_rerun_failed") == 1
    audit = _audit(out)
    assert "ci-fix attempt" not in audit
    assert any(a.get("action") == "pr_comment" and a.get("title") == cifix.SURVIVOR_TITLE
               for a in acts)


def test_phase7_ceiling_is_three_attempts_then_survivor_comment(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    incident_red = {"exit": 8, "failed": list(_INCIDENT_FAILED)}
    fx = _red_fixture(ci_checks=_CHECKS,
                      ci_fix_rewatch=[incident_red, incident_red, incident_red])
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=fx,
    )
    audit = _audit(out)
    assert "ci-fix attempt 1:" in audit and "outcome=still-red" in audit
    assert "ci-fix attempt 2:" in audit
    assert "ci-fix attempt 3:" in audit
    assert "ci-fix attempt 4:" not in audit
    acts = _actions(out)
    survivor_acts = [a for a in acts if a.get("action") == "pr_comment"
                     and a.get("title") == cifix.SURVIVOR_TITLE]
    assert len(survivor_acts) == 1
    assert "Shell harness regression tests" in survivor_acts[0].get("body", "")
    assert res.ci_outcome == "failed"


def test_phase7_no_change_probes_rerun_and_clears_flaky(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    fx = _red_fixture(
        ci_checks=_CHECKS,
        ci_fix_rewatch=[{"exit": 0, "failed": []}],
    )
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_NoEditLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=fx,
    )
    audit = _audit(out)
    assert "attempt 1: model=claude-opus-5-6 outcome=no-change" in audit
    assert "rerun probe: outcome=flaky-green" in audit
    acts = _actions(out)
    rerun_ids = {a.get("run_id") for a in acts if a.get("action") == "run_rerun_failed"}
    assert rerun_ids == {"90", "91"}
    assert any(a.get("action") == "pr_comment" and a.get("title") == cifix.FLAKY_TITLE
               for a in acts)
    assert res.ci_outcome == "green"


def test_phase7_rerun_probe_runs_at_most_once(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    incident_red = {"exit": 8, "failed": list(_INCIDENT_FAILED)}
    fx = _red_fixture(ci_checks=_CHECKS, ci_fix_rewatch=[incident_red])
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_NoEditLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=fx,
    )
    audit = _audit(out)
    assert audit.count("rerun probe") == 1
    assert re.search(r"phase7 ci-fix attempt 1: .*outcome=no-change", audit)
    assert "phase7 ci-fix attempt 2: model=" not in audit
    assert "ci-fix stopped - attempt 1 changed nothing" in audit
    acts = _actions(out)
    rerun_count = sum(1 for a in acts if a.get("action") == "run_rerun_failed")
    assert rerun_count == 2
    assert any(a.get("action") == "pr_comment" and a.get("title") == cifix.SURVIVOR_TITLE
               for a in acts)


def test_phase7_fix_call_uses_opus_5_5(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    llm = FixtureLlm(UsageLedger(), dict(CANNED, **{"ci-fix": ["edits made"]}))
    _, llm_out = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        fixture=_red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}]),
        llm=llm,
    )
    ci_fix_argvs = [argv for purpose, argv in llm_out.tooled_argvs if purpose == "ci-fix"]
    assert ci_fix_argvs, "no ci-fix call was made"
    for argv in ci_fix_argvs:
        assert "claude-opus-5-6" in argv
        assert all("claude-sonnet" not in a for a in argv)


def test_phase7_fix_push_is_one_lease_push(monkeypatch, tmp_path):
    green_out = str(tmp_path / "green")
    red_out = str(tmp_path / "red")
    _run_live_shaped_with(
        monkeypatch, green_out,
        git_cls=_TwoShaLiveGit,
        fixture=_INLINE_FIXTURE,
    )
    green_git = _TwoShaLiveGit.instances[-1]
    _run_live_shaped_with(
        monkeypatch, red_out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=_red_fixture(ci_fix_rewatch=[{"exit": 0, "failed": []}]),
    )
    incident_git = _TwoShaLiveGit.instances[-1]
    # The ci-fix push goes through the lease push (stale-base catch-up), never push_ff.
    assert incident_git.ff_pushes == 0
    assert incident_git.pushes == green_git.pushes + 1


def test_phase7_fix_loop_error_does_not_fail_run(monkeypatch, tmp_path):
    from harness.state import TerminalState as TS
    out = str(tmp_path / "out")

    real_push = runner._push_with_adr_draft

    def _boom_phase7_push(git, log, phase, **kw):
        if phase == "phase7":
            raise HarnessError("local-gate", "pre-push denied")
        return real_push(git, log, phase, **kw)

    monkeypatch.setattr(runner, "_push_with_adr_draft", _boom_phase7_push)
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=_red_fixture(ci_checks=_CHECKS,
                             ci_fix_rewatch=[{"exit": 0, "failed": []}]),
    )
    assert res.terminal != TS.FAILED
    audit = _audit(out)
    assert "outcome=error:local-gate" in audit
    assert "ci-fix commit is LOCAL and unpushed" in audit
    acts = _actions(out)
    assert any(a.get("action") == "pr_comment" and a.get("title") == cifix.SURVIVOR_TITLE
               for a in acts)


def test_phase7_budget_exhausted_makes_no_attempt(monkeypatch, tmp_path):
    out = str(tmp_path / "out")
    monkeypatch.setattr(runner, "_CI_FIX_WALL_BUDGET_SECS", 0)
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        fixture=_red_fixture(ci_checks=_CHECKS,
                             ci_fix_rewatch=[{"exit": 0, "failed": []}]),
    )
    audit = _audit(out)
    assert "wall-clock budget exhausted" in audit
    assert "ci-fix attempt" not in audit
    acts = _actions(out)
    assert any(a.get("action") == "pr_comment" and a.get("title") == cifix.SURVIVOR_TITLE
               for a in acts)


def test_ci_fix_budget_below_max_pp_secs():
    test_dir = pathlib.Path(__file__).resolve().parent
    repo_root = test_dir
    for _ in range(10):
        candidate = repo_root / "bin" / "automouse" / "run"
        if candidate.exists():
            break
        repo_root = repo_root.parent
    else:
        pytest.fail("Could not locate bin/automouse/run from test file location")
    import re as _re
    text = candidate.read_text()
    m = _re.search(r"^MAX_PP_SECS=(\d+)", text, _re.MULTILINE)
    assert m, "MAX_PP_SECS not found in bin/automouse/run"
    max_pp = int(m.group(1))
    assert runner._CI_FIX_WALL_BUDGET_SECS < max_pp
    assert max_pp - runner._CI_FIX_WALL_BUDGET_SECS >= 600


def test_phase7_fix_loop_divergence_fails_closed(monkeypatch, tmp_path):
    from harness.adapters.ghad import RecordingGh
    out = str(tmp_path / "out")
    os.makedirs(out, exist_ok=True)
    monkeypatch.setattr(
        runner.gitutil, "reconcile_remote_head",
        lambda *a, **k: types.SimpleNamespace(action="diverged",
                                               evidence="remote moved", remote_sha="",
                                               error_kind="remote-head-diverged"),
    )
    _TwoShaLiveGit.instances.clear()
    git = _TwoShaLiveGit(_INLINE_FIXTURE)
    gh = RecordingGh(out)
    llm = FixtureLlm(UsageLedger(), dict(CANNED, **{"ci-fix": ["edits made"]}))
    res = types.SimpleNamespace(ci_head=None)
    with pytest.raises(HarnessError) as exc_info:
        runner._ci_fix_loop(
            git, gh, llm, lambda *a: None, res,
            worktree=".", pr=_INLINE_FIXTURE["pr_number"],
            sha="sha0",
            outcome=ciwatch.CiOutcome(8, list(_INCIDENT_FAILED), "t"),
            out_dir=out, mode="live", fixture=_INLINE_FIXTURE,
            run_started=time_mod.time(),
        )
    assert exc_info.value.kind == "remote-head-diverged"
    acts = gh.actions()
    assert any(a.get("action") == "pr_disable_auto_merge" for a in acts)


def test_phase7_watch_timeout_uses_fresh_remaining(monkeypatch, tmp_path):
    from harness.adapters.ghad import RecordingGh
    out = str(tmp_path / "out")
    os.makedirs(out, exist_ok=True)
    monkeypatch.setattr(
        runner.gitutil, "reconcile_remote_head",
        lambda *a, **k: types.SimpleNamespace(action="ok"),
    )
    recorded_timeouts = []

    def fake_watch_or_reuse(*a, timeout=0, **k):
        recorded_timeouts.append(timeout)
        return ciwatch.CiOutcome(0, [], "stub")

    monkeypatch.setattr(ciwatch, "watch_or_reuse", fake_watch_or_reuse)
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    monkeypatch.setattr(ciwatch, "reap_background_watch", lambda *a, **k: None)

    call_count = [0]
    fake_time_values = [0.0, 0.0, 0.0, 600.0, 600.0, 600.0]

    def fake_time():
        idx = min(call_count[0], len(fake_time_values) - 1)
        call_count[0] += 1
        return fake_time_values[idx]

    monkeypatch.setattr(runner.time, "time", fake_time)

    _TwoShaLiveGit.instances.clear()
    git = _TwoShaLiveGit(_INLINE_FIXTURE)
    gh = RecordingGh(out)
    llm = FixtureLlm(UsageLedger(), dict(CANNED, **{"ci-fix": ["edits made"]}))
    res = types.SimpleNamespace(ci_head=None)

    runner._ci_fix_loop(
        git, gh, llm, lambda *a: None, res,
        worktree=".", pr=_INLINE_FIXTURE["pr_number"],
        sha="sha0",
        outcome=ciwatch.CiOutcome(8, list(_INCIDENT_FAILED), "t"),
        out_dir=out, mode="live", fixture=None,
        run_started=0.0,
    )

    assert recorded_timeouts, "watch_or_reuse was not called"
    assert recorded_timeouts[0] <= runner._CI_FIX_WALL_BUDGET_SECS - 600


def test_phase7_rewatch_timeout_is_indeterminate_not_green(monkeypatch, tmp_path):
    """A re-watch timeout (exit -1, failed=[]) must not be washed green.

    The fix: the loop checks outcome.exit_code != 8 before the triage-green path,
    so a timeout with no failed names returns (sha, outcome) unchanged instead of
    synthesizing a CiOutcome(0, ...) green.
    """
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    out = str(tmp_path / "out")
    fx = _red_fixture(
        ci_checks=_CHECKS,
        ci_fix_rewatch=[{"exit": -1, "failed": []}],
    )
    res, _ = _run_live_shaped_with(
        monkeypatch, out,
        git_cls=_TwoShaLiveGit,
        canned_extra={"ci-fix": ["edits made"]},
        fixture=fx,
    )
    assert res.ci_outcome == "indeterminate"
    acts = _actions(out)
    assert not any(a.get("action") == "pr_comment" and a.get("title") == cifix.FLAKY_TITLE
                   for a in acts), "flaky comment must not be posted on a timeout"


# ---------------------------------------------------------------------------
# MISSING-METHOD changed-file reader seam
# ---------------------------------------------------------------------------

_PLAN_REQUIRES_METHOD = (
    _PLAN_WITH_TEST_FOO
    + "\n## Required Test Methods\n\n- `test_never_declared_anywhere`\n"
)


def test_runner_conformance_reader_is_worktree_read_at_both_sites(tmp_path, monkeypatch):
    """Both `conformance.check(` calls get the adapter's bound `read_worktree_file`.

    The two sites are the Phase 5.0-pre pre-verify check (`_conformance_items_pre_verify`)
    and the Phase 5 check.

    Mutation caught: dropping `read_file=` at any call site fails the key lookup;
    a lambda wrapper has no `__self__` and fails the bound-method check.
    """
    calls: list[dict] = []
    real = runner.conformance.check

    def _spy(*a, **kw):
        calls.append(kw)
        return real(*a, **kw)

    monkeypatch.setattr(runner.conformance, "check", _spy)
    out = str(tmp_path / "out")
    os.makedirs(out)
    runner.run(_fixture(plan_content=_PLAN_WITH_TEST_FOO), out,
               FixtureLlm(UsageLedger(), CANNED), mode="replay")

    assert len(calls) == 2
    for kw in calls:
        reader = kw["read_file"]
        assert isinstance(reader.__self__, runner.ReplayGit)
        assert reader.__func__ is runner.ReplayGit.read_worktree_file
    assert len({id(kw["read_file"].__self__) for kw in calls}) == 1


def test_replay_runner_missing_method_stays_held(tmp_path):
    """Replay has no tree, so an undeclared required method stays MISSING-METHOD.

    Mutation caught: a ReplayGit reader that returns a stub declaration.
    """
    out = str(tmp_path / "out")
    os.makedirs(out)
    res = runner.run(_fixture(plan_content=_PLAN_REQUIRES_METHOD), out,
                     FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert any(i.startswith("MISSING-METHOD: test_never_declared_anywhere")
               for i in res.unresolved_conformance)


_PHASE2_STARTS = ("phase2: starting scope check",
                  "phase2: starting commit ADR gate",
                  "phase2: starting commit (pre-commit hook)")


def test_phase2_logs_step_starts_in_order(tmp_path):
    """audit.log names each Phase 2 step before it runs, in execution order, so a hang
    is attributable to the last `phase2: starting` line.

    Mutation caught: delete or reorder any of the three `log(...)` calls in runner.run.
    """
    out = str(tmp_path / "out")
    os.makedirs(out)
    runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    audit = _audit(out)
    positions = [audit.find(line) for line in _PHASE2_STARTS]
    assert all(p >= 0 for p in positions), (positions, audit)
    assert positions == sorted(positions), positions
    # REBASE= is not an audit.log line in replay mode; the PR-exists/create line is the
    # first later Phase 2 log, so the three starts must precede whichever of these exist.
    later = [p for p in (audit.find("REBASE="), audit.find("phase2: PR #")) if p >= 0]
    assert all(p > positions[-1] for p in later), (positions, later)


def test_scope_check_timeout_fails_run_closed_with_named_step(tmp_path, monkeypatch):
    """A scope-check hang fails the run closed (exit 3), and audit.log's last
    `phase2: starting` line names the scope check.

    Mutation caught: drop SUBPROCESS_TIMEOUT from _FAIL_CLOSED_KINDS (exit 1), or swallow
    the error in _inject_scope_notes (the run proceeds and the terminal is not FAILED).
    """
    def _hang(*a, **kw):
        raise HarnessError(runner.SUBPROCESS_TIMEOUT,
                           "step 'scope-check' timed out after 120s",
                           cmd="bin/lib/plan-scope-conformance")

    monkeypatch.setattr(runner.scope_conformance, "scope_notes", _hang)
    out = str(tmp_path / "out")
    os.makedirs(out)
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")

    assert res.terminal == TerminalState.FAILED
    assert res.error_kind == runner.SUBPROCESS_TIMEOUT
    assert runner.exit_code_for(res) == 3
    assert "scope-check" in runner.verdict_line(res, 3)
    starts = [ln for ln in _audit(out).splitlines() if "phase2: starting" in ln]
    assert starts, "no phase2 step-start line was logged"
    assert starts[-1].endswith("phase2: starting scope check"), starts
    assert not any("phase2: starting commit" in ln for ln in starts), starts


def test_replay_phase2_logs_how_to_revert_once(tmp_path):
    """Phase 2 logs one `how-to-revert source=` line, between the merge danger line and the
    commit ADR gate, and the advisory field never produces a phase2 finding.

    Mutation caught: delete the `_inject_how_to_revert(...)` call in runner.run.
    """
    out = str(tmp_path / "out")
    os.makedirs(out)
    runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")
    lines = _audit(out).splitlines()
    htr_idx = [i for i, ln in enumerate(lines) if "phase2: how-to-revert source=" in ln]
    assert len(htr_idx) == 1, lines
    md_idx = [i for i, ln in enumerate(lines) if "phase2: merge danger Door=" in ln]
    adr_idx = [i for i, ln in enumerate(lines) if "phase2: starting commit ADR gate" in ln]
    assert md_idx and adr_idx, lines
    assert md_idx[0] < htr_idx[0] < adr_idx[0], (md_idx, htr_idx, adr_idx)
    assert not any("phase2 finding: how-to-revert" in ln for ln in lines), lines


def test_precommit_hang_fails_run_closed_no_push_no_gatefix(tmp_path, monkeypatch):
    """A pre-commit hook hang fails the run closed (exit 3) before push and arming, and
    neither the gate fixer nor doc remediation runs on it.

    Mutation caught: drop PRECOMMIT_HANG from _FAIL_CLOSED_KINDS (exit 1); admit it in
    _attempt_gate_fix (the recorder fires); swallow it in _commit_with_gate_fix (the run
    reaches `phase2: PR #`).
    """
    from harness.adapters import gitad

    def _hang(*a, **kw):
        raise HarnessError(runner.PRECOMMIT_HANG,
                           "pre-commit hook hung past 300s and was killed "
                           "(step 'commit (pre-commit hook)')",
                           cmd="git commit")

    gatefix_calls: list = []
    remediate_calls: list = []
    monkeypatch.setattr(gitad.ReplayGit, "commit_all", _hang)
    monkeypatch.setattr(runner.gatefix, "attempt_gate_fix",
                        lambda *a, **k: gatefix_calls.append(a))
    monkeypatch.setattr(runner, "_remediate_doc_staleness",
                        lambda *a, **k: remediate_calls.append(a))
    out = str(tmp_path / "out")
    os.makedirs(out)
    res = runner.run(_fixture(), out, FixtureLlm(UsageLedger(), CANNED), mode="replay")

    assert res.terminal == TerminalState.FAILED
    assert res.error_kind == "precommit-hang"
    assert runner.exit_code_for(res) == 3
    assert "kind=precommit-hang" in runner.verdict_line(res, 3)
    assert gatefix_calls == []
    assert remediate_calls == []
    audit = _audit(out)
    assert "phase2: PR #" not in audit
    assert "REBASE=" not in audit
    assert "phase6.5" not in audit


class _UiRenameGit(runner.ReplayGit):
    """A UI file renamed to a non-UI path: changed_files lists only the new path."""
    def changed_files(self, base="origin/master"):
        return ["ibl5/classes/Moved.php"]

    def conformance_files(self, base="origin/master"):
        return ["ibl5/classes/Moved.php", "ibl5/design/input.css"]


def test_arm_inputs_ui_paths_carry_rename_source(tmp_path, monkeypatch):
    """The UI floor must see a rename's old path, so ArmInputs.ui_paths reads
    `conformance_files`.

    Mutation caught: drop `ui_paths=git.conformance_files()` from the ArmInputs
    build and ui_paths is None, so condition (8) reads only the new path.
    """
    monkeypatch.setattr(runner, "ReplayGit", _UiRenameGit)
    seen = []
    real_evaluate = runner.evaluate

    def _spy(inputs):
        seen.append(inputs.ui_paths)
        return real_evaluate(inputs)

    monkeypatch.setattr(runner, "evaluate", _spy)
    out = str(tmp_path / "out")
    os.makedirs(out)
    res = runner.run(_fixture(plan_content=_PLAN_RENAME_TARGET_ONLY), out,
                     FixtureLlm(UsageLedger(), CANNED), mode="replay")
    assert seen and "ibl5/design/input.css" in seen[0]
    assert 8 in {c.number for c in res.arm.holds}

"""Post-plan arms a PR only on a passing plan-fidelity verdict; `evaluate()`'s decision is advisory only.

Each test pins one arm site (Phase 6.5, Phase 7 re-arm, final arm after a red fix loop,
red-CI rescue) or one removed hold behaviour (hold-repeat short-circuit, disarm line,
bin/post-plan-now exit-8 declines). The live-shaped runs reuse the replay fakes from
test_runner_replay.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import types

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(HARNESS_ROOT))
sys.path.insert(0, HARNESS_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
import sticky_shapes
from harness import ciwatch, fidelity, heldmarker, holdrepeat, slim_review
from harness.ciwatch import CiOutcome
from harness.state import RunResult, TerminalState
from test_runner_replay import (CANNED, _LiveShapedGit, _actions, _audit, _red_fixture,
                                _run_live_shaped_with)

PPN = os.path.join(REPO_ROOT, "bin", "post-plan-now")
HELD_HEADING = "Advisory review notes (these do not hold the merge):"


@pytest.fixture(autouse=True)
def _stateful_armed(monkeypatch):
    """Replay gh reports the fixture flag; make it follow the recorded arm and disarm
    actions, as a real PR does, so `_arm_open_pr` sees the PR the way production does."""
    from harness.adapters import ghad

    def armed(self, pr):
        state = False
        for a in self.actions():
            if a.get("action") == "pr_merge_auto":
                state = True
            elif a.get("action") == "pr_disable_auto_merge":
                state = False
        return state

    monkeypatch.setattr(ghad.RecordingGh, "pr_auto_merge_armed", armed)


def _acts(out):
    return [a["action"] for a in _actions(out)]


def _live_stubs(monkeypatch, tmp_path, fx, *, verdict="READY"):
    """Make a live-shaped replay able to reach Phase 6.5 without real subprocess calls.

    Same stubs as test_rearm_after_ci_fix._install_stubs: the post-pr meta-checks rc and
    the slim review seat are faked. `verdict` "NOT READY" makes the seat report one
    important finding; any other verdict leaves the conftest's clean seat reply.
    """
    from harness.armable import meta_checks_flag_path  # noqa: F401  (import check only)
    monkeypatch.setattr(runner, "META_CHECKS_TMP_DIR", str(tmp_path))
    real_run = runner.subprocess.run

    def fake_run(argv, *a, **k):
        if (isinstance(argv, (list, tuple)) and "run-meta-checks-local" in str(argv[0])
                and "post-pr" in argv):
            return types.SimpleNamespace(returncode=int(fx.get("meta_checks_post_rc", 0)),
                                         stdout="", stderr="")
        return real_run(argv, *a, **k)

    monkeypatch.setattr(runner, "SLIM_DONE_DIR", str(tmp_path))
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    if verdict == "NOT READY":
        # The slim seat is the only reviewer: a failing verdict is an important finding.
        held = slim_review.parse("VERDICT: NOT READY\nIMPORTANT:\n"
                                 "- `ibl5/a.php:3` Banner and footer disagree\nNITS: none\n")
        monkeypatch.setattr(runner.slim_review, "run", lambda *a, **k: dict(held))


def _armable_fixture(**extra):
    fx = _red_fixture(meta_checks_post_rc=0, **extra)
    fx["pr_meta"]["body"] = ("## Manual Testing\n\nNo manual testing needed\n\n"
                             "**Merge danger:** Door: two-way · Blast radius: localized · "
                             "Why: mechanical: no one-way trigger in the realized diff\n")
    return fx


# ---------------------------------------------------------------------------
# 1. A NOT READY run is held, findings still go to a follow-up issue
# ---------------------------------------------------------------------------

def test_main_path_not_ready_ends_shipped_held(monkeypatch, tmp_path):
    fx = _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx, verdict="NOT READY")
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx)
    acts = _actions(out)
    names = [a["action"] for a in acts]
    assert names.count("pr_merge_auto") == 0, names
    assert res.terminal == TerminalState.SHIPPED_HELD, res.terminal
    assert "arm: HELD PR" in _audit(out)


def test_main_path_ready_with_notes_ends_shipped_armed(monkeypatch, tmp_path):
    fx = _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx, verdict="READY WITH NOTES")
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx)
    names = _acts(out)
    assert names.count("pr_merge_auto") == 1, names
    assert res.terminal == TerminalState.SHIPPED_ARMED, res.terminal
    assert "arm: ARMED PR" in _audit(out)


# ---------------------------------------------------------------------------
# 2. A repeated hold fingerprint no longer short-circuits
# ---------------------------------------------------------------------------

def test_repeat_run_arms_and_records_no_hold(monkeypatch, tmp_path):
    slug = "arm-uncond-repeat"
    log = tmp_path / "dm.log"
    script = tmp_path / "fake-dm"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\nexit 0\n")
    script.chmod(0o755)
    monkeypatch.setenv("HOLDREPEAT_DM_CMD", str(script))
    monkeypatch.setattr(holdrepeat, "fingerprint", lambda *a, **k: "fp-const")
    state = tmp_path / "state"
    cond3 = [types.SimpleNamespace(number=3, name="unresolved-MISSING-items", blocked=True,
                                   reason="MISSING: t.php")]
    # The state a prior held run (two observations, DM already sent) leaves behind.
    for n in (1, 2):
        holdrepeat.observe(str(state), slug, armed=False, conditions=cond3,
                           fingerprint="fp-const", pr=1, now=f"2026-10-02T00:00:0{n}Z")
    holdrepeat.mark_dm_sent(str(state), slug, holdrepeat.structural_key(cond3))
    before = holdrepeat.load_record(str(state), slug)
    assert before is not None

    fx = {
        "slug": slug,
        "diff": "diff --git a/ibl5/classes/Trade/TradeService.php "
                "b/ibl5/classes/Trade/TradeService.php\n+<?php echo 1;\n",
        "pr_number": 4242,
        "pr_meta": {"number": 4242, "title": "fix: synthetic",
                    "body": "## Manual Testing\n\nNo manual testing needed\n",
                    "headRefOid": "deadbeef"},
        "labels": [], "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors"},
        "plan_content": "---\nstatus: ready\n---\n# Synthetic plan\n\n## Verification Matrix\n\n| Behavior | Test type | Test |\n|---|---|---|\n| saves | PHPUnit | `ibl5/tests/Unit/MissingTest.php` |\n",
    }
    from harness.adapters.llm import FixtureLlm
    from harness.state import UsageLedger
    llm = FixtureLlm(UsageLedger(), dict(CANNED))
    out = str(tmp_path / "out")
    res = runner.run(fx, out, llm, mode="replay", live=False, state_dir=str(state))
    names = _acts(out)
    assert res.arm.armed is False and any(c.number == 3 for c in res.arm.holds)
    assert names.count("pr_merge_auto") == 1
    assert res.terminal != TerminalState.HOLD_REPEAT_DECLINED, res.terminal
    assert getattr(res, "hold_repeat", None) in (None, {}), res.hold_repeat
    assert holdrepeat.load_record(str(state), slug) == before, "a held run must not touch the record"
    assert not os.path.exists(heldmarker.marker_path(str(state), slug))
    assert not log.exists() or log.read_text() == "", "no DM may be sent"


# ---------------------------------------------------------------------------
# 3. Phase 7 re-arm arms a held decision
# ---------------------------------------------------------------------------

def test_rearm_after_ci_fix_arms_when_held(monkeypatch, tmp_path):
    from harness.armable import meta_checks_flag_path
    # The first re-watch answers the flaky-check probe, the second the fix push.
    fx = _armable_fixture(ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]}, {"exit": 0, "failed": []}],
                          meta_checks_post_rc_after_fix=1, head_trees=["a" * 40])
    _live_stubs(monkeypatch, tmp_path, fx)
    # Hold on (16) at Phase 6.5 via the pre-push flag file, kept by the rc=1 re-run.
    flag = meta_checks_flag_path(fx["slug"], str(tmp_path))
    with open(flag, "w") as fh:
        fh.write("check-docs-since\n")
    real_run = runner.subprocess.run

    def fake_run(argv, *a, **k):
        if (isinstance(argv, (list, tuple)) and "run-meta-checks-local" in str(argv[0])
                and "post-pr" in argv):
            rc = 0 if not calls else 1
            calls.append(rc)
            return types.SimpleNamespace(returncode=rc, stdout="", stderr="")
        return real_run(argv, *a, **k)

    calls: list[int] = []
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    seen = []
    real_rearm = runner._rearm_after_ci_fix

    def spy(*a, **k):
        d = real_rearm(*a, **k)
        seen.append(d)
        return d

    monkeypatch.setattr(runner, "_rearm_after_ci_fix", spy)
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                   canned_extra={"ci-fix": ["edits made"]})
    assert seen, "the Phase 7 re-arm never ran"
    assert seen[0].armed is False, "the re-arm decision must still be held"
    assert res.rearm["outcome"] == "held"
    names = _acts(out)
    # One arm at Phase 6.5, one after the fix push disarmed it.
    assert names.count("pr_merge_auto") == 2, names
    assert names.count("pr_disable_auto_merge") == 1
    last_sticky = max(i for i, n in enumerate(names) if n == "pr_sticky_verdict")
    assert last_sticky < len(names) - 1 - names[::-1].index("pr_merge_auto")


# ---------------------------------------------------------------------------
# 4. No PR, no arm
# ---------------------------------------------------------------------------

def test_no_arm_without_pr(monkeypatch, tmp_path):
    gh = types.SimpleNamespace(calls=[])
    gh.pr_merge_auto = lambda pr: gh.calls.append(pr)
    gh.pr_auto_merge_armed = lambda pr: False
    gh.pr_arm_sticky_body = lambda pr: ""
    lines: list[str] = []
    runner._arm_open_pr(gh, None, lines.append, verdict="READY", source="t")
    runner._arm_open_pr(gh, 0, lines.append, verdict="READY", source="t")
    assert gh.calls == []
    runner._arm_open_pr(gh, 12, lines.append, verdict="READY", source="t")
    assert gh.calls == [12]

    # A run whose PR create fails (replay: no fixture pr_number, so create returns 0).
    fx = _armable_fixture()
    fx.pop("pr_number", None)
    fx.pop("pr_meta", None)
    _live_stubs(monkeypatch, tmp_path, fx)
    out = str(tmp_path / "out")
    try:
        _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx)
    except Exception:
        pass  # a run with no PR may end in an error; the arm count is the claim
    names = _acts(out) if os.path.exists(os.path.join(out, "actions.jsonl")) else []
    assert "pr_create" in names, "the run never reached PR creation"
    assert "pr_merge_auto" not in names


# ---------------------------------------------------------------------------
# 5. Final arm after a red fix loop and after a red-CI rescue
# ---------------------------------------------------------------------------

def test_final_arm_after_red_fix_loop(monkeypatch, tmp_path):
    fx = _armable_fixture(ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]}] * 3)
    _live_stubs(monkeypatch, tmp_path, fx)
    out = str(tmp_path / "out")
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                   canned_extra={"ci-fix": ["edits made"]})
    names = _acts(out)
    assert res.ci_outcome != "green"
    assert "pr_disable_auto_merge" in names, "the fix push must have disarmed the PR"
    last = len(names) - 1 - names[::-1].index("pr_merge_auto")
    assert last > names.index("pr_disable_auto_merge"), names
    assert names.count("pr_merge_auto") == 2, names
    _rescue_ends_armed(monkeypatch, tmp_path)


class _RescueGit:
    def branch(self): return "arm-uncond-rescue"
    def head(self): return "a" * 40
    def is_dirty(self): return False
    def diff_vs_base(self): return "diff --git a/x b/x\n"
    def changed_files(self, ref=None): return ["ibl5/classes/X.php"]
    def push(self): return ""
    push_ff = push
    def capture_lostwork_pre(self, key): return True
    def fetch_base(self, base="origin/master"): pass
    def rebase_onto(self, base="origin/master"): pass
    def prove_lostwork(self, key): return True, "TREE-EQUIVALENT"


class _RescueGh:
    def __init__(self):
        self.order: list[str] = []

    def pr_has_label_fresh(self, pr, label): return False
    def e2e_runs_for_sha(self, sha): return []
    def pr_comments_json(self, pr): return []
    def pr_label_remove(self, pr, label): return True
    def pr_label_add_checked(self, pr, label): return True
    def post_review_summary(self, pr, title, body): pass
    def pr_edit_body(self, pr, body): pass
    def pr_checks_json(self, pr):
        return [{"name": "Lint", "state": "FAILURE"}, {"name": "PHPUnit", "state": "SUCCESS"}]
    def run_log_failed(self, run_id, job_id, dest): pass
    def run_rerun_failed(self, run_id): pass
    def pr_body_fresh(self, *a, **kw): return ""
    def merge_state_status(self, pr): return "CLEAN"
    def pr_auto_merge_armed(self, pr): return False
    def pr_sticky_body(self, pr): return None
    def pr_arm_sticky_body(self, pr): return f"READY\n{fidelity.STICKY_MARKER}\n"
    def pr_sticky_verdict(self, pr, body): return "1"
    def pr_disable_auto_merge(self, pr): self.order.append("disarm")
    def pr_merge_auto(self, pr): self.order.append("arm")


class _RescueLlm:
    def call_tooled(self, purpose, model, prompt, **kw):
        return ""


def _rescue_ends_armed(monkeypatch, base):
    tmp_path = base / "rescue"
    tmp_path.mkdir()
    state = tmp_path / "state"
    (tmp_path / "out").mkdir()
    holdrepeat._save_record(str(state), "arm-uncond-rescue", {
        "schema_version": holdrepeat.SCHEMA_VERSION, "hold_set": [[7, "cond-7", "r"]],
        "hold_kinds": [], "fingerprint": "fp1", "repeat_count": 1, "dm_sent_key": ""})
    outcomes = [CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")]
    ro = {"eligible": True, "hold": "7", "pre_patch_id": "pid", "post_patch_id": "pid",
          "pushed": True, "noop": False, "record_refreshed": True,
          "rebase_line": "REBASE=rebased onto origin/master"}
    monkeypatch.setattr(runner.holdrepeat, "fingerprint", lambda *a, **k: "fp1")
    monkeypatch.setattr(runner, "_rebase_only_push", lambda *a, **k: dict(ro))
    monkeypatch.setattr(runner.ciwatch, "start_background_watch", lambda *a, **k: object())
    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse",
                        lambda *a, **k: outcomes.pop(0) if outcomes
                        else CiOutcome(-1, [], "exhausted"))
    monkeypatch.setattr(runner.ciwatch, "reap_background_watch", lambda *a, **k: None)
    commits = ["b" * 40]
    monkeypatch.setattr(runner, "_commit_with_gate_remediation",
                        lambda *a, **k: commits.pop(0) if commits else "")
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head",
                        lambda *a, **kw: types.SimpleNamespace(action="noop", remote_sha="",
                                                               evidence=""))
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    monkeypatch.setattr(runner.ciwatch, "watch_live",
                        lambda *a, **kw: CiOutcome(-1, [], "probe not scripted"))
    gh = _RescueGh()
    res = RunResult(terminal=TerminalState.FAILED)
    out = runner._red_ci_rescue(
        res, _RescueGit(), gh, _RescueLlm(), 4242, "7", None, "diff", lambda m: None,
        str(tmp_path / "out"), slug="arm-uncond-rescue", live=False, state_dir=str(state),
        plan=None, mode="live", fixture={}, run_started=time.time())
    assert out.red_ci_rescue["outcome"] == "ci-fixed"
    assert gh.order == ["disarm", "arm"], gh.order


# ---------------------------------------------------------------------------
# 6. Sticky wording
# ---------------------------------------------------------------------------

def test_sticky_says_armed_with_advisory_notes(tmp_path):
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    held = types.SimpleNamespace(armed=False, holds=[types.SimpleNamespace(
        number=3, name="unresolved-MISSING-items", reason="MISSING: t.php")])
    inputs["decision"] = held
    body = sticky_shapes.render_sticky(inputs)
    assert "auto-merge armed" in body
    assert HELD_HEADING in body
    low = body.lower()
    assert "turned off" not in low
    assert "now turned off" not in low
    assert "disarm" not in low
    assert "Any auto-merge already set on this PR" not in body
    assert "auto-merge off" not in low


# ---------------------------------------------------------------------------
# 7. bin/post-plan-now no longer declines on an old hold record
# ---------------------------------------------------------------------------

def test_post_plan_now_ignores_old_hold_record(tmp_path):
    from test_post_plan_now_fallback import _holdrepeat_harness, _run_ppn
    slug = "arm-uncond-ppn-slug"
    state = tmp_path / "state"
    state.mkdir()
    cond3 = [{"number": 3, "name": "tests", "blocked": True,
              "reason": "MISSING: ibl5/tests/Cli/CheckE2eHygieneCliTest.php"}]
    for n in (1, 2):
        holdrepeat.observe(str(state), slug, armed=False, conditions=cond3, fingerprint="fp",
                           pr=1, now=f"2026-10-02T00:00:0{n}Z")
    holdrepeat.mark_dm_sent(str(state), slug, holdrepeat.structural_key(cond3))
    plan = tmp_path / "plan.md"
    plan.write_text("# plan\n")
    assert heldmarker.write(str(state), slug, plan_path=str(plan), now="t0") is not None
    # The stub harness answers every `holdrepeat check` with the old DECLINE (exit 10).
    h = _holdrepeat_harness(tmp_path)
    r = _run_ppn(tmp_path, extra_env={"HARNESS": str(h), "HOLDREPEAT_STATE_DIR": str(state)})
    assert r.returncode != 8, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "post-plan DECLINED" not in r.stdout
    assert "SUPPRESSED" not in r.stdout
    text = open(PPN, encoding="utf-8").read()
    assert "postplan_holdrepeat_decline" not in text
    assert "postplan_heldmarker_decline" not in text


# ---------------------------------------------------------------------------
# 8. The arming-verdict helper and the last-sticky reader
# ---------------------------------------------------------------------------

def _armed_inputs(tmp_path, v1, v2=None):
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1=v1, v2=v2)
    inputs["decision"] = types.SimpleNamespace(armed=True, holds=[])
    return inputs


def _terminal_body(line):
    return f"banner\n\n{line}\n{fidelity.STICKY_MARKER}\n"


def test_verdict_allows_arm_passing_set():
    assert fidelity.verdict_allows_arm("READY") is True
    assert fidelity.verdict_allows_arm("READY WITH NOTES") is True


def test_verdict_allows_arm_rejects_failing_and_missing():
    """A body of `return bool(verdict)` would arm NOT READY and INDETERMINATE; this fails it."""
    for v in ("NOT READY", None, "", "INDETERMINATE", "ready"):
        assert fidelity.verdict_allows_arm(v) is False, v


def test_sticky_arming_verdict_round_trips_compose_sticky(tmp_path):
    for i, v in enumerate(("READY", "READY WITH NOTES", "NOT READY")):
        one = tmp_path / f"v1-{i}"
        one.mkdir()
        body = sticky_shapes.render_sticky(_armed_inputs(one, v))
        assert fidelity.sticky_arming_verdict(body) == v, body.splitlines()[-3:]
        two = tmp_path / f"v2-{i}"
        two.mkdir()
        body = sticky_shapes.render_sticky(_armed_inputs(two, "NOT READY", v))
        assert fidelity.sticky_arming_verdict(body) == v, body.splitlines()[-3:]


def test_sticky_arming_verdict_reads_pr3267_fixture():
    path = os.path.join(REPO_ROOT, "bin", "fixtures", "review-shared",
                        "post-plan-sticky-pr3267-v2.json")
    with open(path, encoding="utf-8") as fh:
        comments = json.load(fh)["comments"]
    body = [c["body"] for c in comments if fidelity.STICKY_MARKER in c["body"]][-1]
    assert fidelity.sticky_arming_verdict(body) == "READY WITH NOTES"


def test_sticky_arming_verdict_legacy_with_notes_prefix():
    body = _terminal_body("READY WITH NOTES ... the compiled harness remediates only NOT READY")
    assert fidelity.sticky_arming_verdict(body) == "READY WITH NOTES"


def test_sticky_arming_verdict_near_miss_returns_none():
    for line in ("None of these READY checks ran", "Not ready yet", "Verdict: READY",
                 "READYING"):
        assert fidelity.sticky_arming_verdict(_terminal_body(line)) is None, line


def test_sticky_arming_verdict_uses_last_marker():
    body = ("NOT READY\n" + fidelity.STICKY_MARKER + "\n\nlater\n\nREADY\n"
            + fidelity.STICKY_MARKER + "\n")
    assert fidelity.sticky_arming_verdict(body) == "READY"
    assert fidelity.sticky_arming_verdict("READY\nno marker here\n") is None
    assert fidelity.sticky_arming_verdict(None) is None


def test_sticky_arming_verdict_held_marker_returns_none(tmp_path):
    body = sticky_shapes.render_sticky(_armed_inputs(tmp_path, "READY"))
    assert fidelity.sticky_arming_verdict(body) == "READY"
    lines = body.splitlines()
    lines.insert(1, fidelity.ARM_HELD_MARKER)
    assert fidelity.sticky_arming_verdict("\n".join(lines) + "\n") is None


def test_sticky_arming_verdict_survives_red_ci_mark(tmp_path):
    body = sticky_shapes.render_sticky(_armed_inputs(tmp_path, "READY"))
    assert runner.RED_CI_STICKY_ANCHOR in body.splitlines()
    written: list[str] = []
    gh = types.SimpleNamespace(pr_sticky_body=lambda pr: body,
                               pr_sticky_verdict=lambda pr, b: written.append(b) or "1")
    runner._red_ci_mark_sticky(gh, lambda m: None, 7, "### Red CI\n\nci-fix pushed abc")
    assert len(written) == 1 and "ci-fix pushed abc" in written[0]
    assert fidelity.sticky_arming_verdict(written[0]) == "READY"


# ---------------------------------------------------------------------------
# 9. `_arm_open_pr`, `_selected_verdict` and the declined-arm sticky rewrite
# ---------------------------------------------------------------------------

class _ArmGh:
    def __init__(self, *, armed=False, sticky=None, disarm_raises=False):
        self.armed, self.sticky, self.disarm_raises = armed, sticky, disarm_raises
        self.merges: list[int] = []
        self.disarms: list[int] = []
        self.stickies: list[str] = []

    def pr_auto_merge_armed(self, pr): return self.armed
    def pr_merge_auto(self, pr): self.merges.append(pr)
    def pr_arm_sticky_body(self, pr): return self.sticky

    def pr_disable_auto_merge(self, pr):
        if self.disarm_raises:
            raise RuntimeError("gh down")
        self.disarms.append(pr)

    def pr_sticky_verdict(self, pr, body):
        self.stickies.append(body)
        return "1"


def _arm(gh, verdict, source="verdict-1"):
    lines: list[str] = []
    ok = runner._arm_open_pr(gh, 7, lines.append, verdict=verdict, source=source)
    return ok, "\n".join(lines)


def test_arm_open_pr_holds_on_not_ready_and_logs_verdict():
    gh = _ArmGh()
    ok, log = _arm(gh, "NOT READY")
    assert ok is False and gh.merges == []
    assert "review verdict NOT READY" in log


def test_arm_open_pr_holds_on_missing_verdict():
    gh = _ArmGh()
    ok, log = _arm(gh, None)
    assert ok is False and gh.merges == []
    assert "review verdict none" in log


def test_arm_open_pr_arms_on_ready_with_notes():
    gh = _ArmGh()
    ok, log = _arm(gh, "READY WITH NOTES")
    assert ok is True and gh.merges == [7]
    assert "ARMED" in log


def test_arm_open_pr_logs_an_already_armed_pr():
    """bin/post-plan-fleet reads a killed run's arm outcome from the `arm: ARMED ` line."""
    gh = _ArmGh(armed=True)
    ok, log = _arm(gh, "READY")
    assert ok is True and gh.merges == []
    assert any(ln.startswith("arm: ARMED PR #7 already") for ln in log.splitlines())


def test_arm_open_pr_disarms_armed_pr_on_failing_verdict():
    gh = _ArmGh(armed=True)
    ok, _ = _arm(gh, "NOT READY")
    assert ok is False and gh.disarms == [7] and gh.merges == []


def test_arm_open_pr_never_raises_on_disarm_failure():
    gh = _ArmGh(armed=True, disarm_raises=True)
    ok, log = _arm(gh, "NOT READY")
    assert ok is False
    assert "disarm FAILED" in log


def test_outcome_sticky_no_longer_holds():
    """An old Could-not-check outcome comment on the PR no longer holds the arm."""
    gh = _ArmGh()
    gh.pr_comments = lambda pr: [{
        "author_association": "OWNER",
        "body": "<!-- outcome-verdict -->\n**Outcome verdict:** Could not check: no stack\n",
    }]
    ok, log = _arm(gh, "READY")
    assert ok is True and gh.merges == [7]
    assert "OUTCOME HOLD" not in log


def test_already_armed_pr_returns_true_without_guard():
    class _Gh(_ArmGh):
        def pr_auto_merge_armed(self, pr): return True

        def _outcome_guard(self, pr):
            raise AssertionError("the outcome guard is gone")

    gh = _Gh()
    ok, _ = _arm(gh, "READY")
    assert ok is True and gh.merges == [] and gh.disarms == []


def _passing_sticky_with_record(tmp_path):
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    body = sticky_shapes.render_sticky(inputs)
    assert "· auto-merge armed" in body
    legacy = f"<!-- pr-ready-holds: v1 diff={'a' * 40} held=8 -->"
    assert "<!-- pr-ready-holds:" not in body
    # The old writer put the record in the audit trail, under the reviewed-tree line. The
    # verdict reader needs the terminal line to stay next to the marker.
    lines = body.splitlines()
    at = next(i for i, ln in enumerate(lines) if ln.startswith("**Reviewed tree:**"))
    lines.insert(at + 1, legacy)
    body = "\n".join(lines) + "\n"
    assert legacy in body.splitlines()
    return body


def test_decline_rewrites_passing_sticky(tmp_path):
    gh = _ArmGh(sticky=_passing_sticky_with_record(tmp_path))
    ok, _ = _arm(gh, "NOT READY")
    assert ok is False and len(gh.stickies) == 1
    new = gh.stickies[0]
    assert "· auto-merge held" in new and "· auto-merge armed" not in new
    assert fidelity.ARM_HELD_MARKER in new.splitlines()
    assert "<!-- pr-ready-holds:" not in new
    assert fidelity.sticky_arming_verdict(new) is None


def test_decline_leaves_non_passing_sticky_untouched(tmp_path):
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="NOT READY", v2=None)
    for sticky in (sticky_shapes.render_sticky(inputs), None):
        gh = _ArmGh(sticky=sticky)
        ok, _ = _arm(gh, "NOT READY")
        assert ok is False and gh.stickies == []


def test_no_sticky_writes_a_hold_record(tmp_path):
    for i, selected in enumerate(("READY", "NOT READY", None)):
        d = tmp_path / str(i)
        d.mkdir()
        inputs = sticky_shapes.pr3267_inputs(d, v1="READY", v2=None)
        inputs["fid"]["selected"] = selected
        body = sticky_shapes.render_sticky(inputs)
        assert "<!-- pr-ready-holds:" not in body, selected


def test_compose_sticky_banner_held_on_not_ready(tmp_path):
    for i, (selected, word) in enumerate((("NOT READY", "held"), ("READY", "armed"))):
        d = tmp_path / str(i)
        d.mkdir()
        inputs = sticky_shapes.pr3267_inputs(d, v1="READY", v2=None)
        inputs["fid"]["selected"] = selected
        body = sticky_shapes.render_sticky(inputs)
        assert f"auto-merge {word}" in body, selected
        other = "armed" if word == "held" else "held"
        assert f"auto-merge {other}" not in body, selected


# ---------------------------------------------------------------------------
# 10. The banner reports the real arm result (ADR-0351)
# ---------------------------------------------------------------------------

def _gate(monkeypatch, state, why="no /pr-review done marker for the current tree"):
    monkeypatch.setattr(runner.review_done, "gate_state",
                        lambda gh, pr, log: {"state": state, "why": why})


def _pending_sticky(tmp_path, why="waiting for /pr-review (x)"):
    gh = _ArmGh(sticky=_passing_sticky_with_record(tmp_path))
    runner._mark_sticky_unarmed(gh, 7, lambda m: None, why)
    assert gh.stickies, "the pending mark wrote nothing"
    return gh.stickies[-1]


def test_settle_arms_after_waiting_banner(monkeypatch, tmp_path):
    body = _pending_sticky(tmp_path)
    assert fidelity.ARM_PENDING_BANNER in body
    _gate(monkeypatch, "pass")
    gh = _ArmGh(sticky=body)
    review = {"degraded": False, "important": 0, "findings": []}
    ok = runner._arm_after_delta_review(gh, 7, lambda m: None, review, "delta review",
                                        verdict=fidelity.sticky_arming_verdict(body))
    assert ok is True and gh.merges == [7]


def test_wait_marks_banner_not_armed(monkeypatch, tmp_path):
    _gate(monkeypatch, "wait")
    gh = _ArmGh(sticky=_passing_sticky_with_record(tmp_path))
    ok, _ = _arm(gh, "READY")
    assert ok is False and gh.merges == []
    body = gh.stickies[-1]
    assert fidelity.ARM_PENDING_BANNER in body
    assert fidelity.ARM_PENDING_PREFIX + "waiting for /pr-review (" in body
    assert fidelity.ARM_HELD_MARKER not in body
    assert body.rstrip("\n").splitlines()[-1] == "<!-- pr-ready-verdict -->"
    held = _ArmGh(sticky=body)
    runner._mark_sticky_held(held, 7, lambda m: None, "owner hold")
    after = held.stickies[-1]
    assert "not armed yet" not in after
    assert fidelity.ARM_PENDING_PREFIX not in after
    assert "· auto-merge held" in after and fidelity.ARM_HELD_MARKER in after


def test_arm_call_failure_marks_banner_not_armed(monkeypatch, tmp_path):
    _gate(monkeypatch, "pass")

    class _Gh(_ArmGh):
        def pr_merge_auto(self, pr): raise RuntimeError("gh down")

    gh = _Gh(sticky=_passing_sticky_with_record(tmp_path))
    ok, log = _arm(gh, "READY")
    assert ok is False and "phase7 final arm: FAILED" in log
    body = gh.stickies[-1]
    assert fidelity.ARM_PENDING_BANNER in body
    assert fidelity.ARM_PENDING_PREFIX + "the arm call failed (RuntimeError)" in body
    assert fidelity.ARM_HELD_MARKER not in body


def test_successful_arm_restores_banner_and_marks_armed(monkeypatch, tmp_path):
    _gate(monkeypatch, "pass")
    gh = _ArmGh(sticky=_pending_sticky(tmp_path))
    ok, _ = _arm(gh, "READY")
    assert ok is True and gh.merges == [7]
    lines = gh.stickies[-1].rstrip("\n").splitlines()
    at = next(i for i, ln in enumerate(lines) if "· auto-merge " in ln)
    assert "· auto-merge armed" in lines[at]
    assert fidelity.ARM_PENDING_BANNER not in lines[at]
    assert lines[at + 1] == fidelity.ARM_DONE_MARKER
    assert not any(ln.startswith(fidelity.ARM_PENDING_PREFIX) for ln in lines)
    assert lines[-1] == "<!-- pr-ready-verdict -->"


def test_already_armed_and_marked_writes_no_sticky(monkeypatch, tmp_path):
    _gate(monkeypatch, "pass")
    first = _ArmGh(sticky=_passing_sticky_with_record(tmp_path))
    runner._mark_sticky_armed(first, 7, lambda m: None)
    marked = first.stickies[-1]
    gh = _ArmGh(armed=True, sticky=marked)
    ok, _ = _arm(gh, "READY")
    assert ok is True and gh.merges == [] and gh.stickies == []

"""Red-CI rescue mode: `runner._red_ci_rescue_gate`, `runner._red_ci_rescue` and its notice.

The gate reads real hold records in a tmp state dir. The mode tests drive the rescue with
scripted fakes copied from test_cifix_ship.py: a fake git, a fake gh, a scripted LLM, and
monkeypatched CI watches. `_rebase_only_push` is faked so no merge or push runs.
"""
from __future__ import annotations

import inspect
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(HARNESS_ROOT))
sys.path.insert(0, HARNESS_ROOT)

import runner
from harness import fidelity, holdrepeat
from harness.adapters.ghad import LiveGh
from harness.ciwatch import CiOutcome
from harness.state import HarnessError, RunResult, TerminalState

SLUG = "red-ci-rescue-slug"
PR = 4242


# ---------------------------------------------------------------------------
# result.json field
# ---------------------------------------------------------------------------

def test_result_json_omits_red_ci_rescue_when_unset():
    d = json.loads(RunResult(terminal=TerminalState.REBASED_HELD).to_json())
    assert "red_ci_rescue" not in d


def test_result_json_keeps_red_ci_rescue_when_set():
    res = RunResult(terminal=TerminalState.REBASED_HELD,
                    red_ci_rescue={"outcome": "green", "ci_fix_ran": False})
    d = json.loads(res.to_json())
    assert d["red_ci_rescue"] == {"outcome": "green", "ci_fix_ran": False}


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------

def _record(state, nums, *, kinds=None, fp="fp1", reason="r", extra=None):
    rec = {"schema_version": holdrepeat.SCHEMA_VERSION,
           "hold_set": [[n, f"cond-{n}", reason] for n in nums],
           "hold_kinds": list(kinds or []),
           "fingerprint": fp, "repeat_count": 1, "dm_sent_key": ""}
    rec.update(extra or {})
    holdrepeat._save_record(str(state), SLUG, rec)


class _StubGit:
    def branch(self):
        return SLUG

    def head(self):
        return "0" * 40


@pytest.fixture
def gate_env(monkeypatch):
    monkeypatch.setattr(runner.holdrepeat, "fingerprint", lambda *a, **k: "fp1")
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, b"", b""))
    monkeypatch.setattr(runner.gitutil, "tracking_sha", lambda *a, **k: None)


def _gate(tmp_path, gh=None, *, live=False):
    lines: list[str] = []
    out = runner._red_ci_rescue_gate(
        _StubGit(), gh, SLUG, str(tmp_path), str(tmp_path / "out"), live,
        str(tmp_path / "state"), "live", lines.append, None)
    return out, lines


def test_gate_accepts_owner_only_self_governing_kind(tmp_path, gate_env):
    _record(tmp_path / "state", [7, 18], kinds=[holdrepeat.KIND_SELF_GOVERNING])
    (ok, why, _pr, hold, fp), _ = _gate(tmp_path)
    assert ok is True and why == "eligible"
    assert hold == "7,18" and fp == "fp1"


@pytest.mark.parametrize("nums", [[7], [1, 7], [3, 8]])
def test_gate_accepts_human_only_sets(tmp_path, gate_env, nums):
    _record(tmp_path / "state", nums)
    (ok, _why, _pr, hold, _fp), _ = _gate(tmp_path)
    assert ok is True
    assert hold == ",".join(str(n) for n in nums)


@pytest.mark.parametrize("reason", ["MISSING", "MALFORMED"])
def test_gate_rejects_18_without_kind(tmp_path, gate_env, reason):
    _record(tmp_path / "state", [18], reason=reason)
    (ok, why, _pr, _hold, _fp), lines = _gate(tmp_path)
    assert ok is False
    assert "not owner-only or human-only" in why
    assert any("running full path" in ln for ln in lines)


def test_gate_rejects_mixed_machine_condition(tmp_path, gate_env):
    _record(tmp_path / "state", [7, 15])
    (ok, _why, *_), _ = _gate(tmp_path)
    assert ok is False


def test_gate_rejects_absent_record(tmp_path, gate_env):
    (ok, _why, *_), _ = _gate(tmp_path)
    assert ok is False


def test_gate_rejects_malformed_record(tmp_path, gate_env):
    _record(tmp_path / "state", [7], extra={"hold_set": [["x"]]})
    (ok, _why, *_), _ = _gate(tmp_path)
    assert ok is False


def test_gate_rejects_stale_fingerprint(tmp_path, gate_env):
    _record(tmp_path / "state", [7, 8], fp="fp0")
    (ok, why, *_), _ = _gate(tmp_path)
    assert ok is False
    assert "stale" in why


def test_gate_rejects_after_prior_attempt_marker(tmp_path, gate_env):
    _record(tmp_path / "state", [7, 8],
            extra={holdrepeat.RED_CI_ATTEMPT_KEY: "fp1"})
    (ok, why, *_), _ = _gate(tmp_path)
    assert ok is False
    assert why == "ci-fix-only already ran on this tree"


def test_gate_rejects_armed_pr(tmp_path, gate_env):
    _record(tmp_path / "state", [7, 8])
    armed = types.SimpleNamespace(pr_exists=lambda: True, pr_number=lambda: 7,
                                  pr_auto_merge_armed=lambda pr: True)
    (ok, why, pr, *_), _ = _gate(tmp_path, armed, live=True)
    assert ok is False and pr is None
    assert why == "auto-merge is armed or unreadable"
    unarmed = types.SimpleNamespace(pr_exists=lambda: True, pr_number=lambda: 7,
                                    pr_auto_merge_armed=lambda pr: False)
    (ok, _why, pr, *_), _ = _gate(tmp_path, unarmed, live=True)
    assert ok is True and pr == 7


def test_gate_fails_closed_on_error(tmp_path, gate_env, monkeypatch):
    _record(tmp_path / "state", [7, 8])

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(runner.holdrepeat, "human_only_names", boom)
    (ok, why, *_), lines = _gate(tmp_path)
    assert ok is False
    assert why.startswith("gate error")
    assert any("running full path" in ln for ln in lines)


# ---------------------------------------------------------------------------
# Mode fakes (copied from test_cifix_ship.py)
# ---------------------------------------------------------------------------

class RescueGit:
    def __init__(self, head="a" * 40):
        self._head = head
        self.pushes = 0

    def branch(self): return SLUG
    def head(self): return self._head
    def is_dirty(self): return False
    def diff_vs_base(self): return "diff --git a/x b/x\n"
    def changed_files(self, ref): return ["ibl5/classes/X.php"]
    def push(self):
        self.pushes += 1
        return ""
    push_ff = push
    def capture_lostwork_pre(self, key): return True
    def fetch_base(self, base="origin/master"): pass
    def rebase_onto(self, base="origin/master"): pass
    def prove_lostwork(self, key): return True, "TREE-EQUIVALENT"


class RescueGh:
    def __init__(self, checks=None, armed=False, sticky=None):
        self.checks = list(checks or [])
        self.armed = armed
        self.sticky = sticky
        self.comments: list[tuple] = []
        self.stickies: list[str] = []
        self.disarmed: list = []
        self.merges: list = []
        self.order: list[str] = []

    def pr_has_label_fresh(self, pr, label): return False
    def e2e_runs_for_sha(self, sha): return []
    def pr_comments_json(self, pr): return []
    def pr_label_remove(self, pr, label): return True
    def pr_label_add_checked(self, pr, label): return True
    def post_review_summary(self, pr, title, body):
        self.order.append("comment")
        self.comments.append((pr, title, body))
    def pr_edit_body(self, pr, body): pass
    def pr_checks_json(self, pr): return list(self.checks)
    def run_log_failed(self, run_id, job_id, dest): pass
    def run_rerun_failed(self, run_id): pass
    def pr_body_fresh(self, *a, **kw): return ""
    def merge_state_status(self, pr): return "CLEAN"
    def pr_auto_merge_armed(self, pr): return self.armed
    def pr_sticky_body(self, pr): return self.sticky
    def pr_arm_sticky_body(self, pr): return self.sticky
    def pr_sticky_verdict(self, pr, body):
        self.stickies.append(body)
        return "1"
    def pr_disable_auto_merge(self, pr):
        self.order.append("disarm")
        self.disarmed.append(pr)
    def pr_merge_auto(self, pr): self.merges.append(pr)


class RecordingGh:
    """Wraps a gh fake and records every method name the rescue reaches."""

    def __init__(self, inner):
        self._inner = inner
        self.seen: list[str] = []

    def __getattr__(self, name):
        self.seen.append(name)
        return getattr(self._inner, name)


class ScriptedLlm:
    def __init__(self):
        self.calls: list[tuple] = []

    def call_tooled(self, purpose, model, prompt, **kw):
        self.calls.append((purpose, prompt, kw))
        return ""


SETTLED_RED = [{"name": "Lint", "state": "FAILURE"}, {"name": "PHPUnit", "state": "SUCCESS"}]


def _ro(*, pushed=True, noop=False, pre="pid", post="pid"):
    return {"eligible": True, "hold": "7", "pre_patch_id": pre, "post_patch_id": post,
            "pushed": pushed, "noop": noop, "record_refreshed": pre == post,
            "rebase_line": "REBASE=rebased onto origin/master"}


@pytest.fixture
def dm_log(tmp_path, monkeypatch):
    log = tmp_path / "dm.log"
    script = tmp_path / "fake-dm"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n---\\n' \"$3\" >> '{log}'\nexit 0\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("HOLDREPEAT_DM_CMD", str(script))
    return log


_REAL_RESCUE_REVIEW = runner._rescue_interdiff_review


@pytest.fixture(autouse=True)
def _clean_rescue_review(monkeypatch):
    """Tests not about the rescue arm get a clean slim review; `_interdiff_stub` restores it."""
    monkeypatch.setattr(runner, "_rescue_interdiff_review",
                        lambda *a, **k: {"files": [], "important": 0, "degraded": False,
                                         "skipped": "stubbed"})


def _rescue(monkeypatch, tmp_path, *, watch=(), gh=None, ro=None, llm=None,
            commits=("b" * 40,), seed=True, git=None):
    """Run `_red_ci_rescue` with every external call faked. `watch` is the list of
    CiOutcomes the CI watch hands back: the rescue's own watch first, then the ci-fix
    loop's re-watches."""
    state = tmp_path / "state"
    (tmp_path / "out").mkdir(exist_ok=True)
    if seed:
        _record(state, [7])
    outcomes = list(watch)
    queued = list(commits)
    monkeypatch.setattr(runner.holdrepeat, "fingerprint", lambda *a, **k: "fp1")
    monkeypatch.setattr(runner, "_rebase_only_push", lambda *a, **k: dict(ro or _ro()))
    monkeypatch.setattr(runner.ciwatch, "start_background_watch", lambda *a, **k: object())
    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse",
                        lambda *a, **k: outcomes.pop(0) if outcomes
                        else CiOutcome(-1, [], "exhausted"))
    monkeypatch.setattr(runner.ciwatch, "reap_background_watch", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_commit_with_gate_remediation",
                        lambda *a, **k: queued.pop(0) if queued else "")
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head",
                        lambda *a, **kw: types.SimpleNamespace(action="noop", remote_sha="",
                                                               evidence=""))
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    monkeypatch.setattr(runner.ciwatch, "watch_live",
                        lambda *a, **kw: CiOutcome(-1, [], "probe not scripted"))
    gh = gh if gh is not None else RescueGh()
    llm = llm if llm is not None else ScriptedLlm()
    lines: list[str] = []
    res = RunResult(terminal=TerminalState.FAILED)
    out = runner._red_ci_rescue(
        res, git if git is not None else RescueGit(), gh, llm, PR, "7", None, "diff", lines.append,
        str(tmp_path / "out"), slug=SLUG, live=False, state_dir=str(state), plan=None,
        mode="live", fixture={}, run_started=time.time())
    return types.SimpleNamespace(res=out, gh=gh, llm=llm, lines=lines, state=str(state))


def _purposes(llm):
    return [c[0] for c in llm.calls]


def _dms(dm_log):
    return dm_log.read_text() if dm_log.exists() else ""


# ---------------------------------------------------------------------------
# Mode branches
# ---------------------------------------------------------------------------

def test_rescue_green_after_rebase_skips_ci_fix(monkeypatch, tmp_path, dm_log):
    r = _rescue(monkeypatch, tmp_path, watch=[CiOutcome(0, [], "green")])
    assert r.res.terminal == TerminalState.REBASED_HELD
    assert r.res.red_ci_rescue["outcome"] == "green"
    assert r.res.red_ci_rescue["ci_fix_ran"] is False
    assert _purposes(r.llm) == []


def test_rescue_signoff_only_red_skips_ci_fix(monkeypatch, tmp_path, dm_log):
    gh = RescueGh(checks=[{"name": "human-signoff", "state": "FAILURE"}])
    r = _rescue(monkeypatch, tmp_path, gh=gh,
                watch=[CiOutcome(8, ["human-signoff"], "red")])
    assert r.res.terminal == TerminalState.REBASED_HELD
    assert r.res.red_ci_rescue["outcome"] == "signoff-only"
    assert _purposes(r.llm) == []
    assert gh.disarmed == []


def test_rescue_lint_red_runs_ci_fix_only(monkeypatch, tmp_path, dm_log):
    gh = RescueGh(checks=SETTLED_RED)
    r = _rescue(monkeypatch, tmp_path, gh=gh,
                watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")])
    assert r.res.terminal == TerminalState.REBASED_HELD
    assert r.res.red_ci_rescue["outcome"] == "ci-fixed"
    assert r.res.red_ci_rescue["ci_fix_ran"] is True
    purposes = _purposes(r.llm)
    assert purposes.count("ci-fix") == 1
    for banned in ("review", "fidelity", "pr-copy", "safety", "security"):
        assert not any(banned in p for p in purposes), purposes
    assert r.res.red_ci_rescue["attempt_marked"] is True
    assert holdrepeat.red_ci_attempted(r.state, SLUG, "fp1") is True


def test_rescue_unsettled_checks_fail_closed(monkeypatch, tmp_path, dm_log):
    r = _rescue(monkeypatch, tmp_path, gh=RescueGh(checks=SETTLED_RED),
                watch=[CiOutcome(-1, [], "timeout")])
    assert r.res.red_ci_rescue["outcome"] == "unsettled"
    assert _purposes(r.llm) == []
    assert holdrepeat.red_ci_attempted(r.state, SLUG, "fp1") is True
    assert r.res.terminal == TerminalState.REBASED_HELD


def test_rescue_pending_checks_never_trigger_ci_fix(monkeypatch, tmp_path, dm_log):
    gh = RescueGh(checks=[{"name": "Lint", "state": "FAILURE"},
                          {"name": "E2E", "state": "IN_PROGRESS"}])
    r = _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(8, ["Lint"], "red")])
    assert r.res.red_ci_rescue["outcome"] == "unsettled"
    assert _purposes(r.llm) == []
    assert gh.disarmed == []


def test_rescue_patch_id_changed_skips_ci_fix(monkeypatch, tmp_path, dm_log):
    r = _rescue(monkeypatch, tmp_path, ro=_ro(pre="p1", post="p2"),
                watch=[CiOutcome(8, ["Lint"], "red")])
    assert r.res.red_ci_rescue["outcome"] == "patch-id-changed"
    assert _purposes(r.llm) == []
    assert r.res.red_ci_rescue["final_ci_exit"] is None


def test_rescue_marker_failure_skips_ci_fix(monkeypatch, tmp_path, dm_log):
    monkeypatch.setattr(runner.holdrepeat, "mark_red_ci_attempt", lambda *a, **k: False)
    r = _rescue(monkeypatch, tmp_path, gh=RescueGh(checks=SETTLED_RED),
                watch=[CiOutcome(8, ["Lint"], "red")])
    assert r.res.red_ci_rescue["outcome"] == "marker-failed"
    assert _purposes(r.llm) == []
    assert r.gh.disarmed == []


def test_rescue_armed_during_wait_skips_ci_fix(monkeypatch, tmp_path, dm_log):
    gh = RescueGh(checks=SETTLED_RED, armed=True)
    r = _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(8, ["Lint"], "red")])
    assert r.res.red_ci_rescue["outcome"] == "armed"
    assert _purposes(r.llm) == []
    assert holdrepeat.red_ci_attempted(r.state, SLUG, "fp1") is True
    assert gh.disarmed == []


_BRANCHES = {
    "green": dict(watch=[CiOutcome(0, [], "green")]),
    "signoff-only": dict(watch=[CiOutcome(8, ["human-signoff"], "red")]),
    "unsettled": dict(watch=[CiOutcome(-1, [], "timeout")]),
    "patch-id-changed": dict(ro=_ro(pre="p1", post="p2")),
    "push-failed": dict(ro=_ro(pushed=False)),
    "armed": dict(watch=[CiOutcome(8, ["Lint"], "red")], armed=True),
    "ci-fixed": dict(watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")]),
    "ci-fix-failed": dict(watch=[CiOutcome(8, ["Lint"], "red")] * 8, commits=()),
}


_ARMS_AT_END = {"ci-fixed", "ci-fix-failed"}


@pytest.mark.parametrize("branch", sorted(_BRANCHES) + ["marker-failed"])
def test_rescue_arms_only_after_ci_fix(monkeypatch, tmp_path, dm_log, branch):
    """With a passing sticky and a clean interdiff review, the rescue's final arm fires
    once a ci-fix loop ran (green or red); every other branch leaves the PR as it found it."""
    spec = dict(_BRANCHES.get(branch, {"watch": [CiOutcome(8, ["Lint"], "red")]}))
    if branch == "marker-failed":
        monkeypatch.setattr(runner.holdrepeat, "mark_red_ci_attempt", lambda *a, **k: False)
    _interdiff_stub(monkeypatch)
    inner = ReviewRescueGh(checks=SETTLED_RED, armed=spec.pop("armed", False),
                           sticky=READY_STICKY)
    gh = RecordingGh(inner)
    r = _rescue(monkeypatch, tmp_path, gh=gh, git=ReviewRescueGit(), **spec)
    assert r.res.red_ci_rescue["outcome"] == branch
    if branch in _ARMS_AT_END:
        assert inner.merges == [PR]
    else:
        assert "pr_merge_auto" not in gh.seen
        assert inner.merges == []
    assert not r.res.arm
    assert r.res.rearm is None
    assert r.res.terminal == TerminalState.REBASED_HELD


@pytest.mark.parametrize("raises", [False, True])
def test_rescue_disarms_after_ci_fix_pushes(monkeypatch, tmp_path, dm_log, raises):
    def fake_loop(*a, **k):
        if raises:
            raise HarnessError("merged-mid-fix", "PR merged during ci-fix")
        return "b" * 40, CiOutcome(0, [], "green")
    monkeypatch.setattr(runner, "_ci_fix_loop", fake_loop)
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda *a, **k: ["bbbbbbb fix: lint"])
    gh = RescueGh(checks=SETTLED_RED)
    if raises:
        with pytest.raises(HarnessError):
            _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(8, ["Lint"], "red")])
    else:
        r = _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(8, ["Lint"], "red")])
        assert r.res.red_ci_rescue["outcome"] == "ci-fixed"
    assert gh.disarmed == [PR]
    assert gh.order[0] == "disarm"
    assert runner._active_rescue_cleanup is None
    assert [c[1] for c in gh.comments] == [runner.RED_CI_UNREVIEWED_TITLE]
    assert "red-CI rescue on" in _dms(dm_log)


def test_rescue_sigterm_during_ci_fix_runs_cleanup(monkeypatch, tmp_path, dm_log):
    handlers: dict = {}
    monkeypatch.setattr(signal, "signal", lambda num, fn: handlers.__setitem__(num, fn))
    runner._install_sigterm_handler()
    monkeypatch.setattr(runner, "_active_git", None)
    monkeypatch.setattr(runner, "reap_live_groups", lambda: None)
    monkeypatch.setattr(runner, "_write_killed_line", lambda signum: None)

    class Killed(BaseException):
        pass

    gh = RescueGh(checks=SETTLED_RED)
    at_exit: dict = {}

    def fake_exit(code):
        at_exit.update(code=code, disarmed=list(gh.disarmed),
                       titles=[c[1] for c in gh.comments], dms=_dms(dm_log))
        raise Killed

    monkeypatch.setattr(runner.os, "_exit", fake_exit)
    monkeypatch.setattr(runner, "_ci_fix_loop",
                        lambda *a, **k: handlers[signal.SIGTERM](signal.SIGTERM, None))
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda *a, **k: ["bbbbbbb fix: lint"])
    with pytest.raises(Killed):
        _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(8, ["Lint"], "red")])
    assert at_exit["code"] == 128 + signal.SIGTERM
    assert at_exit["disarmed"] == [PR]
    assert at_exit["titles"] == [runner.RED_CI_UNREVIEWED_TITLE]
    assert "red-CI rescue on" in at_exit["dms"]
    assert runner._active_rescue_cleanup is None


def test_pr_auto_merge_armed_fails_closed(monkeypatch):
    g = LiveGh(tempfile.mkdtemp(), REPO_ROOT, "master")

    def answer(text=None, exc=None):
        def _gh(self, *a, **k):
            if exc is not None:
                raise exc
            return text
        return _gh
    monkeypatch.setattr(LiveGh, "_gh", answer('{"autoMergeRequest": null}'))
    assert g.pr_auto_merge_armed(1) is False
    for text in ('{"autoMergeRequest": {"mergeMethod": "SQUASH"}}', "{}", "not json"):
        monkeypatch.setattr(LiveGh, "_gh", answer(text))
        assert g.pr_auto_merge_armed(1) is True, text
    monkeypatch.setattr(LiveGh, "_gh", answer(exc=HarnessError("gh-failed", "boom")))
    assert g.pr_auto_merge_armed(1) is True


# ---------------------------------------------------------------------------
# Notice: comment, sticky block, DM
# ---------------------------------------------------------------------------

STICKY = "\n".join([
    "<!-- pr-ready-verdict -->",
    "## Plan fidelity",
    "**Reviewed diff:** abc123",
    "",
    "<details><summary>Audit trail</summary>",
    "",
    "line one",
    "</details>",
    "",
    "READY",
    "<!-- marker -->",
])


def test_rescue_ci_fix_posts_unreviewed_comment_and_dm(monkeypatch, tmp_path, dm_log):
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda *a, **k: ["bbbbbbb fix: lint", "ccccccc fix: types"])
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    r = _rescue(monkeypatch, tmp_path, gh=gh,
                watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")])
    assert r.res.red_ci_rescue["ci_fix_commits"] == ["bbbbbbb fix: lint",
                                                     "ccccccc fix: types"]
    assert len(gh.comments) == 1
    _pr, title, body = gh.comments[0]
    assert title == runner.RED_CI_UNREVIEWED_TITLE
    assert "- `bbbbbbb` fix: lint" in body and "- `ccccccc` fix: types" in body
    assert "the sticky comment's **Reviewed diff:** line" in body
    assert len(gh.stickies) == 1
    dms = _dms(dm_log)
    assert dms.count("red-CI rescue on") == 1
    assert "Unreviewed ci-fix commits (2):" in dms
    assert "bbbbbbb fix: lint" in dms and "ccccccc fix: types" in dms
    assert "CI after ci-fix: green" in dms
    assert f"{runner.HOLD_REPEAT_PR_URL}{PR}" in dms


def test_rescue_green_sends_no_comment_or_dm(monkeypatch, tmp_path, dm_log):
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    _rescue(monkeypatch, tmp_path, gh=gh, watch=[CiOutcome(0, [], "green")])
    assert gh.comments == []
    assert gh.stickies == []
    assert _dms(dm_log) == ""


def test_rescue_marks_sticky_above_audit_trail(monkeypatch, tmp_path, dm_log):
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda *a, **k: ["bbbbbbb fix: lint"])
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    _rescue(monkeypatch, tmp_path, gh=gh,
            watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")])
    assert len(gh.stickies) == 1
    new = gh.stickies[0].splitlines()
    heading = "### " + runner.RED_CI_UNREVIEWED_TITLE
    assert heading in new
    assert new.index(heading) < new.index(runner.RED_CI_STICKY_ANCHOR)
    assert "this comment's **Reviewed diff:** line" in gh.stickies[0]
    # every original line survives, in order
    it = iter(new)
    assert all(any(ln == orig for ln in it) for orig in STICKY.splitlines())
    assert new[-2:] == ["READY", "<!-- marker -->"]


def test_rescue_sticky_without_anchor_posts_comment_only(monkeypatch, tmp_path, dm_log):
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda *a, **k: ["bbbbbbb fix: lint"])
    gh = RescueGh(checks=SETTLED_RED, sticky="<!-- pr-ready-verdict -->\nREADY\n")
    r = _rescue(monkeypatch, tmp_path, gh=gh,
                watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")])
    assert gh.stickies == []
    assert len(gh.comments) == 1
    assert any("sticky not marked" in ln for ln in r.lines)


def test_red_ci_sticky_anchor_matches_composer():
    assert runner.RED_CI_STICKY_ANCHOR in inspect.getsource(fidelity.compose_sticky)


_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _git(d, *args):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(d), *args],
                          check=True, capture_output=True, text=True, env=_ENV)


def _commit(d, rel, text, msg):
    (Path(d) / rel).write_text(text)
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", msg)
    return _git(d, "rev-parse", "HEAD").stdout.strip()


def test_first_parent_commits_skips_master_merge(tmp_path):
    repo = tmp_path / "repo"
    _git(tmp_path, "init", "-q", "-b", "master", str(repo))
    _commit(repo, "a.txt", "base\n", "base")
    _git(repo, "checkout", "-qb", "feature")
    base = _commit(repo, "f.txt", "branch\n", "chore: branch work")
    _git(repo, "checkout", "-q", "master")
    _commit(repo, "m.txt", "master\n", "master moved")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--no-edit", "master")
    head = _commit(repo, "fix.txt", "fix\n", "fix: ci lint")
    got = runner._first_parent_commits(str(repo), base, head)
    assert len(got) == 1
    assert got[0].endswith(" fix: ci lint")
    assert runner._first_parent_commits(str(repo), base, base) == []
    assert runner._first_parent_commits(str(repo), "", head) == []


def test_first_parent_commits_error_is_visible(tmp_path):
    not_repo = tmp_path / "plain"
    not_repo.mkdir()
    got = runner._first_parent_commits(str(not_repo), "a" * 40, "b" * 40)
    assert got == [runner.RED_CI_COMMITS_UNKNOWN]


# ---------------------------------------------------------------------------
# RESULT line
# ---------------------------------------------------------------------------

UNCHANGED_LINE = ("RESULT: post-plan REBASED — terminal=rebased-held; rebased onto "
                  "origin/master and pushed; held for a human (prior hold 7,8); no review "
                  "run, auto-merge not armed.")


def test_result_line_unchanged_without_red_ci_rescue():
    res = RunResult(terminal=TerminalState.REBASED_HELD,
                    rebase_only={"noop": False, "hold": "7,8"})
    assert runner._base_verdict_line(res, 0) == UNCHANGED_LINE


def test_result_line_names_red_ci_rescue():
    res = RunResult(terminal=TerminalState.REBASED_HELD,
                    rebase_only={"noop": False, "hold": "7,8"},
                    red_ci_rescue={"outcome": "ci-fixed", "ci_fix_commits": ["a x", "b y"]})
    line = runner._base_verdict_line(res, 0)
    assert line.startswith(UNCHANGED_LINE)
    assert line.endswith(" red-CI rescue: ci-fixed; ci-fix pushed 2 unreviewed commits.")
    res.red_ci_rescue = {"outcome": "green", "ci_fix_commits": []}
    assert runner._base_verdict_line(res, 0).endswith(" red-CI rescue: green.")


def test_result_line_does_not_claim_a_push_that_did_not_happen():
    res = RunResult(terminal=TerminalState.REBASED_HELD,
                    rebase_only={"noop": False, "pushed": False, "hold": "7,8"},
                    red_ci_rescue={"outcome": "push-failed", "ci_fix_commits": []})
    line = runner._base_verdict_line(res, 0)
    assert "rebased onto origin/master, not pushed;" in line
    assert "and pushed" not in line
    assert line.endswith(" red-CI rescue: push-failed.")


def test_first_parent_commits_skips_master_after_rebase(tmp_path):
    """A catch-up rebase rewrites the PR commits and puts new master commits under
    them. Only the ci-fix commit is new work."""
    repo = tmp_path / "repo"
    _git(tmp_path, "init", "-q", "-b", "master", str(repo))
    _commit(repo, "a.txt", "base\n", "base")
    _git(repo, "checkout", "-qb", "feature")
    _commit(repo, "p1.txt", "one\n", "chore: pr one")
    pre_fix = _commit(repo, "p2.txt", "two\n", "chore: pr two")
    _git(repo, "checkout", "-q", "master")
    _commit(repo, "m1.txt", "m1\n", "master one")
    _commit(repo, "m2.txt", "m2\n", "master two")
    _git(repo, "update-ref", "refs/remotes/origin/master", "master")
    _git(repo, "checkout", "-q", "feature")
    _commit(repo, "fix.txt", "fix\n", "fix: ci lint")
    _git(repo, "rebase", "-q", "origin/master")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    got = runner._first_parent_commits(str(repo), pre_fix, head, master="origin/master")
    assert [ln.split(" ", 1)[1] for ln in got] == ["fix: ci lint"]


def test_first_parent_commits_without_master_ref_still_lists(tmp_path):
    repo = tmp_path / "repo"
    _git(tmp_path, "init", "-q", "-b", "master", str(repo))
    base = _commit(repo, "a.txt", "base\n", "base")
    head = _commit(repo, "fix.txt", "fix\n", "fix: ci lint")
    got = runner._first_parent_commits(str(repo), base, head, master="origin/master")
    assert [ln.split(" ", 1)[1] for ln in got] == ["fix: ci lint"]


class PushingRescueGit(RescueGit):
    push_remote = "origin"


def test_rescue_reports_unpushed_ci_fix_commit_as_local(monkeypatch, tmp_path, dm_log):
    """A gate-path edit or a failed push leaves the ci-fix commit local. Only commits
    up to the pushed head count as pushed. The rest are named as local."""
    pushed, local = "p" * 40, "l" * 40
    git = PushingRescueGit(head="a" * 40)

    def fake_loop(*a, **k):
        git._head = local  # the gate-path fix commit stays local
        return pushed, CiOutcome(8, ["Lint"], "red")
    monkeypatch.setattr(runner, "_ci_fix_loop", fake_loop)
    monkeypatch.setattr(runner.gitutil, "tracking_sha",
                        lambda branch, wt, **k: pushed if k.get("remote") == "origin" else "")
    ranges = {("a" * 40, pushed): ["ppppppp fix: lint"],
              (pushed, local): ["lllllll fix: gate path"]}
    monkeypatch.setattr(runner, "_first_parent_commits",
                        lambda wt, base, head, **k: list(ranges.get((base, head), [])))
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    r = _rescue(monkeypatch, tmp_path, gh=gh, git=git,
                watch=[CiOutcome(8, ["Lint"], "red")])
    rc = r.res.red_ci_rescue
    assert rc["ci_fix_commits"] == ["ppppppp fix: lint"]
    assert rc["ci_fix_local_commits"] == ["lllllll fix: gate path"]
    body = gh.comments[0][2]
    assert "fix: lint" in body and "fix: gate path" not in body
    dms = _dms(dm_log)
    assert "Unreviewed ci-fix commits (1):" in dms
    assert "not pushed" in dms and "lllllll fix: gate path" in dms
    line = runner._base_verdict_line(r.res, 0)
    assert "ci-fix pushed 1 unreviewed commits" in line
    assert "1 ci-fix commits local, not pushed" in line


def test_result_line_names_local_only_ci_fix_commits():
    res = RunResult(terminal=TerminalState.REBASED_HELD,
                    rebase_only={"noop": False, "hold": "7,8"},
                    red_ci_rescue={"outcome": "ci-fix-failed", "ci_fix_commits": [],
                                   "ci_fix_local_commits": ["l x"]})
    line = runner._base_verdict_line(res, 0)
    assert "ci-fix pushed" not in line
    assert line.endswith(" red-CI rescue: ci-fix-failed; 1 ci-fix commits local, not pushed.")


# ---------------------------------------------------------------------------
# CLI and budget
# ---------------------------------------------------------------------------

def test_cli_rejects_red_ci_rescue_without_live(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["runner.py", "--mode", "isolated", "--worktree",
                                      str(tmp_path), "--red-ci-rescue"])
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2


def test_cli_rejects_red_ci_rescue_with_rebase_only(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["runner.py", "--mode", "isolated", "--worktree",
                                      str(tmp_path), "--live", "--red-ci-rescue",
                                      "--rebase-only"])
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    assert "mutually exclusive" in capsys.readouterr().err


def test_rescue_budget_fits_fleet_timeout():
    text = Path(REPO_ROOT, "bin", "post-plan-fleet").read_text()
    m = re.search(r"^PPN_TIMEOUT_SECS=(\d+)", text, re.M)
    assert m, "PPN_TIMEOUT_SECS not found in bin/post-plan-fleet"
    assert runner._CI_FIX_WALL_BUDGET_SECS + 300 <= int(m.group(1))


# ---------------------------------------------------------------------------
# The rescue arm: the sticky's slim hold line plus a slim review of the fix's files
# ---------------------------------------------------------------------------

READY_STICKY = f"READY\n{fidelity.STICKY_MARKER}\n"
HELD_STICKY = READY_STICKY + "<!-- slim-review: v1 important=1 degraded=0 -->\n"


class ReviewRescueGit(RescueGit):
    """A git fake the slim review can read: one PR file, `fix_file`."""

    def __init__(self, fix_file="ibl5/classes/X.php"):
        super().__init__()
        self.fix_file = fix_file


class ReviewRescueGh(RescueGh):
    def pr_meta(self): return {"number": PR, "title": "fix: x", "body": ""}
    def pr_body(self): return ""


def _interdiff_stub(monkeypatch, *, important=0, degraded=False, diff_tree_raises=False,
                    fix_file="ibl5/classes/X.php", pr_diff=True):
    """Stub the slim seat, the git calls and the ci-fix commit list; keep the rescue's logic."""
    calls: list[dict] = []

    def fake_slim(llm, worktree, diff, plan, pr, title, body, branch, log, master_context="",
                  harness_checks=""):
        calls.append({"diff": diff, "master_context": master_context})
        return {"verdict": "", "important": [""] * important, "nits": [],
                "degraded": "x" if degraded else None}

    real_run = runner.subprocess.run
    f = fix_file
    diff_text = f"diff --git a/{f} b/{f}\n--- a/{f}\n+++ b/{f}\n@@ -1 +1 @@\n-a\n+b\n"

    def fake_run(argv, *a, **k):
        if isinstance(argv, (list, tuple)) and "diff-tree" in argv:
            if diff_tree_raises:
                raise subprocess.CalledProcessError(128, argv)
            return types.SimpleNamespace(returncode=0, stdout=fix_file + "\0", stderr="")
        if isinstance(argv, (list, tuple)) and "diff" in argv:
            return types.SimpleNamespace(returncode=0, stdout=diff_text if pr_diff else "",
                                         stderr="")
        return real_run(argv, *a, **k)

    monkeypatch.setattr(runner, "_rescue_interdiff_review", _REAL_RESCUE_REVIEW)
    monkeypatch.setattr(runner.slim_review, "run", fake_slim)
    monkeypatch.setattr(runner, "_merge_target", lambda git: "origin/master")
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "_first_parent_commits", lambda *a, **k: ["bbbbbbb fix: lint"])
    return calls


def _fixed(monkeypatch, tmp_path, *, sticky=READY_STICKY, fix_file="ibl5/classes/X.php"):
    gh = ReviewRescueGh(checks=SETTLED_RED, sticky=sticky)
    r = _rescue(monkeypatch, tmp_path, gh=gh, git=ReviewRescueGit(fix_file),
                watch=[CiOutcome(8, ["Lint"], "red"), CiOutcome(0, [], "green")])
    assert r.res.red_ci_rescue["outcome"] == "ci-fixed"
    return r, gh


def test_rescue_holds_on_important_interdiff_finding(monkeypatch, tmp_path, dm_log):
    _interdiff_stub(monkeypatch, important=1)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert gh.merges == []
    assert r.res.red_ci_rescue["armed"] is False
    assert any("found 1 important finding(s)" in ln for ln in r.lines)


def test_rescue_arms_with_no_finding_and_no_hold_line(monkeypatch, tmp_path, dm_log):
    calls = _interdiff_stub(monkeypatch)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert len(calls) == 1 and "ibl5/classes/X.php" in calls[0]["diff"]
    assert gh.merges == [PR]
    assert r.res.red_ci_rescue["armed"] is True


def test_rescue_holds_on_degraded_interdiff(monkeypatch, tmp_path, dm_log):
    _interdiff_stub(monkeypatch, degraded=True)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert gh.merges == []
    assert any("interdiff review degraded" in ln for ln in r.lines)


def test_rescue_holds_on_slim_hold_line_without_findings(monkeypatch, tmp_path, dm_log):
    calls = _interdiff_stub(monkeypatch)
    r, gh = _fixed(monkeypatch, tmp_path, sticky=HELD_STICKY)
    assert calls == []
    assert gh.merges == []
    assert r.res.red_ci_rescue["armed"] is False


def test_rescue_skips_review_when_pr_does_not_change_the_files(monkeypatch, tmp_path, dm_log):
    calls = _interdiff_stub(monkeypatch, pr_diff=False)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert calls == []
    assert r.res.red_ci_rescue["interdiff"]["skipped"] == "no PR change in these files"
    assert gh.merges == [PR]


def test_rescue_interdiff_failure_holds(monkeypatch, tmp_path, dm_log):
    calls = _interdiff_stub(monkeypatch, diff_tree_raises=True)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert calls == []
    assert r.res.red_ci_rescue["interdiff"]["degraded"] is True
    assert gh.merges == []


def test_rescue_hold_writes_slim_line_on_sticky(monkeypatch, tmp_path, dm_log):
    import sticky_shapes
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    body = sticky_shapes.render_sticky(inputs)
    _interdiff_stub(monkeypatch, important=1)
    r, gh = _fixed(monkeypatch, tmp_path, sticky=body)
    held = gh.stickies[-1]
    assert runner.slim_review.HOLD_LINE_RE.findall(held)[-1] == ("1", "0")


# Restored from master: the plan-fidelity verdict on the last sticky gates arming.
NOT_READY_STICKY = f"NOT READY\n{fidelity.STICKY_MARKER}\n"


def test_rescue_arms_with_no_finding_and_passing_sticky(monkeypatch, tmp_path, dm_log):
    calls = _interdiff_stub(monkeypatch, important=0)
    r, gh = _fixed(monkeypatch, tmp_path)
    assert len(calls) == 1 and "ibl5/classes/X.php" in calls[0]["diff"]
    assert gh.merges == [PR]
    assert r.res.red_ci_rescue["armed"] is True


def test_rescue_holds_on_failing_sticky_without_findings(monkeypatch, tmp_path, dm_log):
    _interdiff_stub(monkeypatch)
    r, gh = _fixed(monkeypatch, tmp_path, sticky=NOT_READY_STICKY)
    assert gh.merges == []
    assert r.res.red_ci_rescue["armed"] is False


def test_rescue_hold_rewrites_passing_sticky(monkeypatch, tmp_path, dm_log):
    import sticky_shapes
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    body = sticky_shapes.render_sticky(inputs)
    _interdiff_stub(monkeypatch, important=1)
    r, gh = _fixed(monkeypatch, tmp_path, sticky=body)
    held = gh.stickies[-1]
    assert "· auto-merge held" in held
    assert fidelity.sticky_arming_verdict(held) is None


# ---------------------------------------------------------------------------
# Stacked child adopted during ci-fix (backlog#2181)
# ---------------------------------------------------------------------------

CHILD_SUBJECT = "feat: stacked child (#41)"


def _adopt_during_ci_fix(monkeypatch, tmp_path, *, fixes):
    """Branch head, `fixes` pushed ci-fix commits, then child PR #41's squash commit.
    The faked loop moves HEAD to the child, as the adoption's reset does, and raises."""
    d = tmp_path / "adoption"
    d.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
            check=True, capture_output=True, text=True).stdout.strip()

    def commit(name, subject):
        (d / name).write_text(name)
        git("add", name)
        git("commit", "-q", "-m", subject)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    pre_fix = prior = commit("base", "feat: branch work")
    for n in range(1, fixes + 1):
        prior = commit(f"fix{n}", f"fix: ci-fix attempt {n}")
    child = commit("child", CHILD_SUBJECT)
    monkeypatch.chdir(d)
    fake_git = RescueGit(head=pre_fix)

    def fake_loop(*a, **k):
        fake_git._head = child
        raise runner.StackedChildAdopted("phase7", child, (41,), "ev", prior)

    monkeypatch.setattr(runner, "_ci_fix_loop", fake_loop)
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    with pytest.raises(runner.StackedChildAdopted):
        _rescue(monkeypatch, tmp_path, gh=gh, git=fake_git,
                watch=[CiOutcome(8, ["Lint"], "red")])
    old_list = runner._first_parent_commits(str(d), pre_fix, child)
    return gh, old_list


@pytest.mark.parametrize("fixes", [0, 1, 2])
def test_rescue_adoption_drops_only_the_child_commit(monkeypatch, tmp_path, dm_log, fixes):
    gh, old_list = _adopt_during_ci_fix(monkeypatch, tmp_path, fixes=fixes)
    # The old range (pre_fix..child) listed the child on top of the ci-fix commits.
    assert len(old_list) == fixes + 1
    assert old_list[0].endswith(CHILD_SUBJECT)
    posted = "\n".join([c[2] for c in gh.comments] + gh.stickies)
    dms = _dms(dm_log)
    assert CHILD_SUBJECT not in posted + dms
    assert len(gh.comments) == (1 if fixes else 0)
    for n in range(1, fixes + 1):
        assert f"fix: ci-fix attempt {n}" in posted
        assert f"fix: ci-fix attempt {n}" in dms
    if fixes:
        assert f"Unreviewed ci-fix commits ({fixes}):" in dms
    else:
        assert gh.stickies == []
        assert "ci-fix pushed no commits." in dms


def test_rescue_adoption_reports_no_local_commits(monkeypatch, tmp_path, dm_log):
    _adopt_during_ci_fix(monkeypatch, tmp_path, fixes=1)
    assert "red-CI rescue on" in _dms(dm_log)
    assert "local to the worktree only" not in _dms(dm_log)


def test_rescue_adoption_dm_announces_the_restart(monkeypatch, tmp_path, dm_log):
    gh, _ = _adopt_during_ci_fix(monkeypatch, tmp_path, fixes=1)
    dms = _dms(dm_log)
    assert "Stacked child PR(s) #41 merged into this branch during ci-fix" in dms
    assert "starts over on the new head" in dms
    assert "The next post-plan cycle" not in dms
    assert gh.disarmed == [PR]
    assert gh.merges == []
    assert runner._active_rescue_cleanup is None


def test_rescue_adoption_comment_and_sticky_announce_the_restart(monkeypatch, tmp_path, dm_log):
    gh, _ = _adopt_during_ci_fix(monkeypatch, tmp_path, fixes=1)
    assert len(gh.comments) == 1
    assert len(gh.stickies) == 1
    for body in (gh.comments[0][2], gh.stickies[0]):
        assert "Stacked child PR(s) #41 merged into this branch during ci-fix" in body
        assert "starts over on the new head" in body
        # The restarted pass may arm, so neither place may promise a hold.
        assert "stays held" not in body
        assert "The next post-plan cycle" not in body


def test_rescue_other_stop_keeps_the_next_cycle_line(monkeypatch, tmp_path, dm_log):
    def fake_loop(*a, **k):
        raise HarnessError("merged-mid-fix", "PR merged during ci-fix")
    monkeypatch.setattr(runner, "_ci_fix_loop", fake_loop)
    with pytest.raises(HarnessError):
        _rescue(monkeypatch, tmp_path, gh=RescueGh(checks=SETTLED_RED),
                watch=[CiOutcome(8, ["Lint"], "red")])
    dms = _dms(dm_log)
    assert ("The PR stays held and auto-merge is not armed. "
            "The next post-plan cycle runs the full path.\n") in dms
    assert "starts over" not in dms

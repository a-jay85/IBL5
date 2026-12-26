"""Tests for the stacked-child restart: post-review call sites raise StackedChildAdopted,
run() re-runs one pass, the pre-push site never opts in, and the evidence reaches the
DM block and the RESULT line."""
from __future__ import annotations

import ast
import inspect
import os
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import gitutil
from harness.adapters.ghad import RecordingGh
from harness.adapters.llm import FixtureLlm
from harness.adapters.probe import FixtureProbe
from harness.adapters.verify import ReplayVerify
from harness.ciwatch import CiOutcome
from harness.state import HarnessError, RunResult, TerminalState, UsageLedger
from test_runner_replay import CANNED, _INLINE_FIXTURE, _LiveShapedGit, _actions

SHA = "a" * 40
CHILD_SHA = "b" * 40


class FakeGit:
    def __init__(self):
        self.pushes = 0
        self.rebases = 0

    def branch(self): return "wt-slug"
    def head(self): return SHA
    def is_dirty(self): return False
    def push(self): self.pushes += 1
    def capture_lostwork_pre(self, key): return True
    def fetch_base(self, base="origin/master"): pass
    def rebase_onto(self, base="origin/master"): self.rebases += 1
    def prove_lostwork(self, key): return (True, "TREE-EQUIVALENT")


class FakeGh:
    def __init__(self, states=("CLEAN",)):
        self.states = list(states)
        self.disarms = []

    def branch_protection_strict(self): return True
    def merge_state_status(self, pr=None): return self.states[0]
    def pr_disable_auto_merge(self, pr): self.disarms.append(pr)


def _fake_reconcile(calls=None):
    def fake(pr, expected, local, branch, worktree, *, allow_stacked_child=False, **kw):
        if calls is not None:
            calls.append(allow_stacked_child)
        if allow_stacked_child:
            return gitutil.Reconcile("stacked-child", CHILD_SHA, "ev", child_prs=(41,))
        return gitutil.Reconcile("diverged", CHILD_SHA, "ev")
    return fake


@pytest.fixture
def stacked(monkeypatch, tmp_path):
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head", _fake_reconcile())
    verdict = tmp_path / "verdict.md"
    verdict.write_text("VERDICT: READY\n")
    monkeypatch.setattr(runner.fidelity, "verdict_path", lambda pr: str(verdict))
    reaped = []
    monkeypatch.setattr(runner.ciwatch, "reap_background_watch",
                        lambda bg, timeout=None: reaped.append(bg))
    return types.SimpleNamespace(verdict=verdict, reaped=reaped, logs=[])


def _before_arm(stacked, gh, *, stacked_restarts=0, bg="bg-watch"):
    return runner._reconcile_before_arm(FakeGit(), stacked.logs.append, gh, "/wt", 7, SHA,
                                        bg, "/out", stacked_restarts=stacked_restarts)


def test_phase65_restart_raises(stacked):
    with pytest.raises(runner.StackedChildAdopted) as exc:
        _before_arm(stacked, FakeGh())
    assert exc.value.child_prs == (41,)
    assert exc.value.phase == "phase6.5"
    assert not isinstance(exc.value, HarnessError)


def test_phase65_restart_disarms(stacked):
    gh = FakeGh()
    with pytest.raises(runner.StackedChildAdopted):
        _before_arm(stacked, gh)
    assert gh.disarms == [7]


def test_phase65_restart_reaps_ci_watch(stacked):
    with pytest.raises(runner.StackedChildAdopted):
        _before_arm(stacked, FakeGh(), bg="the-old-watch")
    assert "the-old-watch" in stacked.reaped


def test_phase65_restart_drops_old_tree_review_marker(stacked):
    marker = os.path.join(runner.SLIM_DONE_DIR, "post-plan-slim-review-7.done")
    open(marker, "a").close()
    with pytest.raises(runner.StackedChildAdopted):
        _before_arm(stacked, FakeGh())
    assert not os.path.exists(marker)


def test_resolve_behind_restart_propagates(stacked, monkeypatch):
    pushed = []
    monkeypatch.setattr(runner, "_push_with_lease_retry", lambda *a, **k: pushed.append(1) or SHA)
    gh = FakeGh(states=("BEHIND",))
    with pytest.raises(runner.StackedChildAdopted):
        runner._resolve_behind(FakeGit(), gh, stacked.logs.append, RunResult(terminal=TerminalState.SHIPPED_ARMED),
                               "/tmp", 7, SHA, CiOutcome(0, []), "/out")
    assert pushed == []


def test_ci_fix_loop_restart_propagates(stacked, monkeypatch):
    monkeypatch.setattr(runner, "_stale_red_regrace", lambda log, wt, pr, sha, outcome, *a: outcome)
    monkeypatch.setattr(runner, "_meta_check_skip", lambda *a, **k: [])
    res = types.SimpleNamespace(ci_head=None)
    with pytest.raises(runner.StackedChildAdopted):
        runner._ci_fix_loop(FakeGit(), FakeGh(), None, stacked.logs.append, res,
                            worktree="/wt", pr=7, sha=SHA, outcome=CiOutcome(8, ["PHPUnit"], "t"),
                            out_dir="/out", mode="live", fixture=None,
                            run_started=time.time())


def test_ci_fix_loop_restart_carries_prior_sha(stacked, monkeypatch):
    monkeypatch.setattr(runner, "_stale_red_regrace", lambda log, wt, pr, sha, outcome, *a: outcome)
    monkeypatch.setattr(runner, "_meta_check_skip", lambda *a, **k: [])
    known = "c" * 40  # differs from FakeGit.head() and from CHILD_SHA
    with pytest.raises(runner.StackedChildAdopted) as exc:
        runner._ci_fix_loop(FakeGit(), FakeGh(), None, stacked.logs.append,
                            types.SimpleNamespace(ci_head=None), worktree="/wt", pr=7,
                            sha=known, outcome=CiOutcome(8, ["PHPUnit"], "t"),
                            out_dir="/out", mode="live", fixture=None,
                            run_started=time.time())
    assert exc.value.prior_sha == known
    assert exc.value.remote_sha == CHILD_SHA


def test_every_restart_site_passes_prior_sha():
    tree = ast.parse(inspect.getsource(runner))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "_restart_for_stacked_child"]
    assert calls
    for c in calls:
        value = {k.arg: ast.unparse(k.value) for k in c.keywords}.get("prior_sha", "")
        assert value, f"runner.py:{c.lineno} passes no prior_sha"
        assert "remote_sha" not in value and "stacked_child" not in value, value


def test_second_move_after_restart_fails_closed(stacked):
    with pytest.raises(HarnessError) as exc:
        _before_arm(stacked, FakeGh(), stacked_restarts=1)
    assert exc.value.kind == "remote-head-diverged"


def test_record_stacked_child_fails_closed():
    sc = runner.StackedChildAdopted("phase7", CHILD_SHA, (41,), "ev", SHA)
    res = types.SimpleNamespace()
    runner._record_stacked_child(res, sc)
    assert res.error_kind == "stacked-child-restart"
    assert res.terminal == TerminalState.FAILED
    assert "#41" in res.stacked_child_restart


def test_restart_log_names_child_prs(stacked):
    with pytest.raises(runner.StackedChildAdopted):
        _before_arm(stacked, FakeGh())
    assert any("#41" in line for line in stacked.logs)


# --- stacked child seen by the CI watch (BEHIND loop) -----------------------

def _stub_behind_loop_ciwatch(monkeypatch):
    """The pre-push reconcile sees no move, so only the CI watch reports the child.
    Returns the kwargs each watch_or_reuse call received."""
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head",
                        lambda *a, **k: gitutil.Reconcile("match", SHA, ""))
    monkeypatch.setattr(runner, "_refresh_and_reprove", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_push_with_lease_retry", lambda *a, **k: SHA)
    monkeypatch.setattr(runner.ciwatch, "start_background_watch", lambda *a, **k: "behind-bg")
    seen = []

    def fake_watch(worktree, pr, sha, out_dir, bg, **kw):
        seen.append(kw)
        if kw.get("allow_stacked_child"):
            child = gitutil.Reconcile("stacked-child", CHILD_SHA, "ev", child_prs=(4340,))
            return CiOutcome(-1, [], "ev", head_sha=CHILD_SHA, stacked_child=child)
        return CiOutcome(-1, [], "ev", head_sha=CHILD_SHA, diverged=True)

    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse", fake_watch)
    return seen


def _behind_loop(stacked, gh, worktree, *, stacked_restarts):
    return runner._resolve_behind(
        FakeGit(), gh, stacked.logs.append, RunResult(terminal=TerminalState.SHIPPED_ARMED),
        worktree, 7, SHA, CiOutcome(0, []), "/out", stacked_restarts=stacked_restarts)


def test_ciwatch_stacked_child_restarts_review(stacked, monkeypatch, tmp_path):
    seen = _stub_behind_loop_ciwatch(monkeypatch)
    gh = FakeGh(states=("BEHIND",))
    with pytest.raises(runner.StackedChildAdopted) as exc:
        _behind_loop(stacked, gh, str(tmp_path), stacked_restarts=0)
    assert exc.value.child_prs == (4340,)
    assert exc.value.phase == "phase7"
    assert [kw["allow_stacked_child"] for kw in seen] == [True]
    assert gh.disarms == [7]
    assert "behind-bg" in stacked.reaped
    assert exc.value.prior_sha == SHA


def test_ciwatch_stacked_child_on_restart_pass_fails_closed(stacked, monkeypatch, tmp_path):
    seen = _stub_behind_loop_ciwatch(monkeypatch)
    gh = FakeGh(states=("BEHIND",))
    with pytest.raises(HarnessError) as exc:
        _behind_loop(stacked, gh, str(tmp_path), stacked_restarts=1)
    assert exc.value.kind == "remote-head-diverged"
    assert [kw["allow_stacked_child"] for kw in seen] == [False]
    assert gh.disarms == [7]


# --- stacked child seen by the Phase 7 watches ------------------------------

def _stacked_watch(monkeypatch, bg):
    """Stub the CI watch to report a merged stacked child. Returns the kwargs each
    watch_or_reuse call received."""
    monkeypatch.setattr(runner.ciwatch, "start_background_watch", lambda *a, **k: bg)
    seen = []

    def fake_watch(worktree, pr, sha, out_dir, bg, **kw):
        seen.append(kw)
        child = gitutil.Reconcile("stacked-child", CHILD_SHA, "ev", child_prs=(4340,))
        return CiOutcome(-1, [], "ev", head_sha=CHILD_SHA, stacked_child=child)

    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse", fake_watch)
    return seen


class _LiveModeGit(_LiveShapedGit):
    """_LiveShapedGit plus what _run_pass calls only when mode is not replay."""

    def stage_all(self): pass
    def fetch_base(self, base="origin/master"): pass
    def predict_rebase_conflict(self): return ()


class _LiveGitStandIn:
    """Replaces runner.LiveGit. A class, because _run_pass runs isinstance(git, LiveGit);
    the instance is deliberately not one, which skips the jsb-native proof."""

    def __new__(cls, worktree, **kw):
        return _LiveModeGit(_INLINE_FIXTURE)


def test_phase7_main_watch_stacked_child_restarts_review(stacked, monkeypatch, tmp_path):
    """A live-mode pass over fake git/gh: every earlier reconcile matches, so only the
    Phase 7 watch reports the child."""
    fx = _INLINE_FIXTURE
    out = str(tmp_path / "out")
    monkeypatch.setattr(runner, "LiveGit", _LiveGitStandIn)
    monkeypatch.setattr(runner, "LiveGh", lambda od, worktree, slug: RecordingGh(od, fx))
    monkeypatch.setattr(runner, "LiveVerify", lambda worktree: ReplayVerify(fx))
    monkeypatch.setattr(runner, "_dm", lambda *a, **k: None)
    # tmp_path carries no bin/ gate scripts.
    monkeypatch.setattr(runner, "_commit_with_adr_draft", lambda *a, **k: None)
    monkeypatch.setattr(runner, "run_meta_checks_local", lambda *a, **k: True)
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head",
                        lambda pr, expected, *a, **k: gitutil.Reconcile("match", expected, ""))
    bg = types.SimpleNamespace(sha=_LiveShapedGit.POST_REBASE_SHA, status="", failed=[],
                               done=types.SimpleNamespace(is_set=lambda: False),
                               path="ci.json")
    seen = _stacked_watch(monkeypatch, bg)

    res = runner._run_pass(fx, out, FixtureLlm(UsageLedger(), dict(CANNED)), mode="live",
                           live=True, worktree=str(tmp_path), probe=FixtureProbe(fx),
                           plans_dir=str(tmp_path / "plans"),
                           state_dir=str(tmp_path / "state"))

    assert [kw["allow_stacked_child"] for kw in seen] == [True]
    assert res.error_kind == "stacked-child-restart", res.error
    assert "#4340" in res.stacked_child_restart
    assert "(phase7)" in res.stacked_child_restart
    assert _actions(out)[-1]["action"] == "pr_disable_auto_merge"


def test_phase7_rewatch_stacked_child_restarts_review(stacked, monkeypatch):
    seen = _stacked_watch(monkeypatch, "rewatch-bg")
    gh = FakeGh()
    with pytest.raises(runner.StackedChildAdopted) as exc:
        runner._phase7_rewatch(gh, stacked.logs.append, types.SimpleNamespace(ci_head=None),
                               "/wt", 7, SHA, "/out", time.time())
    assert [kw["allow_stacked_child"] for kw in seen] == [True]
    assert exc.value.child_prs == (4340,)
    assert exc.value.phase == "phase7"
    assert gh.disarms == [7]
    assert "rewatch-bg" in stacked.reaped


# --- run() wrapper ----------------------------------------------------------

def _patch_passes(monkeypatch, results, out_dir=None, audit_line=None):
    calls = []

    def fake_pass(fixture, od, llm, **kw):
        calls.append(kw)
        if audit_line is not None and len(calls) == 1:
            with open(os.path.join(od, "audit.log"), "w") as fh:
                fh.write(audit_line + "\n")
        return results[len(calls) - 1]

    monkeypatch.setattr(runner, "_run_pass", fake_pass)
    return calls


def _restart_res(**kw):
    return types.SimpleNamespace(error_kind="stacked-child-restart",
                                 stacked_child_restart="#41 merged into this branch at bbbbbbbb (phase7)",
                                 error="stacked-child-restart: x", **kw)


def test_run_wrapper_reruns_once_and_carries_evidence(monkeypatch, tmp_path):
    pass2 = types.SimpleNamespace(error_kind=None, stacked_child_restart=None)
    calls = _patch_passes(monkeypatch, [_restart_res(), pass2])
    out = runner.run(None, str(tmp_path), types.SimpleNamespace(ledger=None))
    assert len(calls) == 2
    assert calls[0]["stacked_restarts"] == 0
    assert calls[1]["stacked_restarts"] == 1
    assert out is pass2
    assert out.stacked_child_restart.startswith("#41")


def test_run_wrapper_single_pass_when_no_restart(monkeypatch, tmp_path):
    only = types.SimpleNamespace(error_kind=None, stacked_child_restart=None)
    calls = _patch_passes(monkeypatch, [only])
    out = runner.run(None, str(tmp_path), types.SimpleNamespace(ledger=None))
    assert len(calls) == 1
    assert out is only


def test_run_wrapper_second_restart_fails_closed(monkeypatch, tmp_path):
    calls = _patch_passes(monkeypatch, [_restart_res(), _restart_res()])
    out = runner.run(None, str(tmp_path), types.SimpleNamespace(ledger=None))
    assert len(calls) == 2
    assert out.error_kind == "remote-head-diverged"


def test_restart_pass_carries_audit(monkeypatch, tmp_path):
    pass2 = types.SimpleNamespace(error_kind=None, stacked_child_restart=None)
    calls = _patch_passes(monkeypatch, [_restart_res(), pass2], audit_line="[00:00:00] pass one line")
    runner.run(None, str(tmp_path), types.SimpleNamespace(ledger=None))
    assert calls[1]["prior_audit"] == ["[00:00:00] pass one line"]


def test_pre_push_site_never_opts_in(monkeypatch):
    calls = []
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head", _fake_reconcile(calls))
    monkeypatch.setattr(runner.gitutil, "tracking_sha", lambda *a, **k: SHA)
    git = FakeGit()
    with pytest.raises(HarnessError) as exc:
        runner._push_with_lease_retry(git, lambda m: None, "phase2", pr=7, worktree="/wt")
    assert exc.value.kind == "remote-head-diverged"
    assert calls == [False]
    assert git.pushes == 0


# --- DM block and RESULT line -----------------------------------------------

def test_human_block_names_child_prs():
    r = RunResult(terminal=TerminalState.FAILED)
    r.error_kind = "remote-head-diverged"
    r.error = "remote-head-diverged: phase7: remote moved again"
    r.slug = "feat/thing"
    r.stacked_child_restart = "#41 merged into this branch at bbbbbbbb (phase7)"
    block = runner.human_block(r, 3, "/Users/x/IBL5-worktrees/feat-thing", "/tmp/log")
    assert "Stacked child: #41" in block


def test_verdict_line_names_child_prs():
    r = RunResult(terminal=TerminalState.SHIPPED_ARMED, pr_number=42)
    r.stacked_child_restart = "#41 merged into this branch at bbbbbbbb (phase7)"
    line = runner.verdict_line(r, 0, "https://github.com/o/r/pull")
    assert "Stacked child: #41" in line
    assert "\n" not in line


def test_restart_pass_keeps_llm_workdir(monkeypatch, tmp_path):
    """Pass 1 must not close the adapter that pass 2 reuses (close() removes its temp cwd)."""
    pass2 = types.SimpleNamespace(error_kind=None, stacked_child_restart=None)
    calls = _patch_passes(monkeypatch, [_restart_res(), pass2])
    runner.run(None, str(tmp_path), types.SimpleNamespace(ledger=None))
    assert calls[0]["defer_llm_close"] is True
    assert "defer_llm_close" not in calls[1]
    restart = types.SimpleNamespace(error_kind="stacked-child-restart")
    done = types.SimpleNamespace(error_kind=None)
    assert runner._should_close_llm(True, restart) is False
    assert runner._should_close_llm(True, done) is True
    assert runner._should_close_llm(False, restart) is True

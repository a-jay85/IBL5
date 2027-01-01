"""backlog#2441: the pre-push plan-row refusal maps to kind plan-rows and never reaches
the gatefix seat, while a local-gate refusal still does."""
from __future__ import annotations

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import netretry
from harness.adapters.gitad import LiveGit, PLAN_ROWS_KIND, PLAN_ROWS_MARKER
from harness.state import HarnessError, RunResult, TerminalState


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(netretry.time, "sleep", lambda *_: None)


def _stub_git():
    return types.SimpleNamespace(is_dirty=lambda: False)


def _run_gate_fix_site(monkeypatch, err):
    calls = []
    logs = []

    def _raise(*_a, **_k):
        raise err

    def _gate_fix(e, **_k):
        calls.append(e.kind)
        return None   # ineligible: the wrapper re-raises the original error

    monkeypatch.setattr(runner, "_push_with_adr_draft", _raise)
    monkeypatch.setattr(runner, "_attempt_gate_fix", _gate_fix)
    with pytest.raises(HarnessError) as ei:
        runner._push_with_gate_fix(_stub_git(), logs.append, "phase2", llm=object(),
                                   worktree="/tmp/wt", out_dir="/tmp/out", res=RunResult(TerminalState.FAILED))
    return ei.value, calls, logs


def test_local_gate_refusal_still_reaches_gatefix(monkeypatch):
    err, calls, _ = _run_gate_fix_site(
        monkeypatch, HarnessError("local-gate", "git push: pre-push-adr-hook: denied"))
    assert calls == ["local-gate"]
    assert err.kind == "local-gate"


def test_plan_rows_refusal_skips_gatefix(monkeypatch):
    err, calls, logs = _run_gate_fix_site(
        monkeypatch, HarnessError(PLAN_ROWS_KIND, f"git push: {PLAN_ROWS_MARKER} row 3"))
    assert calls == []
    assert err.kind == PLAN_ROWS_KIND
    assert any("plan rows NOT-APPLIED; gatefix skipped" in line for line in logs)


def _live_git(monkeypatch, push_out):
    git = LiveGit("/nonexistent", push_remote="origin")
    monkeypatch.setattr(git, "branch", lambda: "b")
    monkeypatch.setattr(git, "head", lambda: "a" * 40)
    monkeypatch.setattr(git, "_run", lambda *a, check=True: "c" * 40)
    monkeypatch.setattr(git, "_remote_tip_is_head", lambda *a: False)
    monkeypatch.setattr(git, "_commits_push_would_drop", lambda *a: [])
    monkeypatch.setattr(git, "_run_out", lambda *a: (1, push_out))
    return git


def test_hook_marker_maps_to_plan_rows_kind(monkeypatch, no_sleep):
    # The marker sits past the 600-character slice the error detail keeps.
    out = "x" * 700 + "\n" + PLAN_ROWS_MARKER + " this push leaves plan mutation rows unmatched\n"
    git = _live_git(monkeypatch, out)
    with pytest.raises(HarnessError) as ei:
        git.push()
    assert ei.value.kind == PLAN_ROWS_KIND
    assert PLAN_ROWS_MARKER in ei.value.output
    with pytest.raises(HarnessError) as ei2:
        git.push_ff()
    assert ei2.value.kind == PLAN_ROWS_KIND


def test_hook_marker_absent_keeps_local_gate(monkeypatch, no_sleep):
    git = _live_git(monkeypatch, "pre-push-adr-hook: a decision-trigger surface is being pushed")
    with pytest.raises(HarnessError) as ei:
        git.push()
    assert ei.value.kind == "local-gate"

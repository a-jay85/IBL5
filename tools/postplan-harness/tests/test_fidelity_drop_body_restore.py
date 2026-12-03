"""Phase 5.5 drop paths restore the pre-round PR body (backlog#2166)."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import fix_round, usage_pause
from harness.classify import MANUAL_TESTING_SENTINEL
from harness.adapters.ghad import RecordingGh
from harness.state import HarnessError, UsageLedger

from test_fidelity_rounds import (NOT_READY, TREE_1, _ScriptedLlm,  # noqa: F401
                                   _cleanup, _counting_git, _plan, _Res,
                                   git_shim)

_PRE = ("## Summary\n\nOriginal summary.\n\n## Manual Testing\n\n"
        f"{MANUAL_TESTING_SENTINEL}\n")
_CLAIM = _PRE.replace("Original summary.", "Fixer also edited bin/check-plan.")
_CLAIM_MT = _CLAIM.replace(MANUAL_TESTING_SENTINEL, "Fixer rewrote this section.")
_GATE_PATH = ".claude/rules/agent-tiering.md"


class _DropGh(RecordingGh):
    """One live body. The fake fixer sets `live` directly, so `writes` holds runner writes only."""

    def __init__(self, out_dir, live, **kw):
        super().__init__(out_dir, **kw)
        self.live = live
        self.writes: list[str] = []

    def pr_edit_body(self, pr, body):
        super().pr_edit_body(pr, body)
        self.live = body
        self.writes.append(body)

    def pr_body_fresh(self):
        self._body_override = None
        return self.live


def _drive(tmp_path, monkeypatch, pr, fake, expect_raise=None, with_push=False):
    gh = _DropGh(str(tmp_path), _PRE, fixture={"pr_number": pr})
    git = _counting_git()
    calls: list[int] = []

    def _fake(*a, **kw):
        calls.append(1)
        extra = (kw["push"],) if with_push else ()
        return fake(len(calls), gh, git, kw["outcome"], *extra)

    monkeypatch.setattr(runner.fidelity, "remediate", _fake)
    llm = _ScriptedLlm(UsageLedger(), {"plan-fidelity-review": [NOT_READY]})
    lines: list[str] = []
    res = _Res()
    try:
        args = (llm, str(tmp_path), str(tmp_path), git, gh, _plan(), "diff", _PRE, pr,
                "dead" * 10, TREE_1, False, lines.append, res)
        if expect_raise:
            with pytest.raises((HarnessError, usage_pause.UsagePause)) as ei:
                runner._run_fidelity(*args)
            assert getattr(ei.value, "kind", "usage-pause") == expect_raise
        else:
            runner._run_fidelity(*args)
    finally:
        _cleanup(pr, f"{pr}-2", f"{pr}-3")
    return gh, res, lines, calls


def _strip(outcome):
    outcome["gate_reverted"] = [_GATE_PATH]
    outcome["gate_hold"] = [{"path": _GATE_PATH, "finding": None}]
    outcome["reason"] = "gate-path-edit"
    return None


def _claim_then_raise(kind, body=_CLAIM):
    def fake(n, gh, git, outcome):
        gh.live = body
        raise HarnessError(kind, "boom")
    return fake


def test_gate_only_strip_restores_body_and_is_not_body_only(tmp_path, git_shim, monkeypatch):
    def fake(n, gh, git, outcome):
        gh.live = _CLAIM
        return _strip(outcome)

    gh, res, lines, calls = _drive(tmp_path, monkeypatch, 99601, fake)
    assert gh.live == _PRE
    assert any("gate-path-edit stripped the whole remediation" in ln for ln in lines)
    assert not any("body-only fix detected" in ln for ln in lines)
    assert res.fidelity["rounds"][0]["outcome"] == "gate-path-edit"
    assert [h["path"] for h in res.fidelity["gate_path_hold"]] == [_GATE_PATH]
    assert len(calls) == 1


def test_gate_only_strip_with_untouched_body_writes_nothing(tmp_path, git_shim, monkeypatch):
    gh, res, _lines, _calls = _drive(tmp_path, monkeypatch, 99602,
                                     lambda n, gh, git, outcome: _strip(outcome))
    assert gh.writes == []
    assert res.fidelity["rounds"][0]["outcome"] == "gate-path-edit"


def test_terminal_harness_error_restores_full_body_when_head_unmoved(tmp_path, git_shim,
                                                                    monkeypatch):
    gh, res, _lines, _calls = _drive(tmp_path, monkeypatch, 99603,
                                     _claim_then_raise("rebase-conflict"))
    assert gh.live == _PRE
    assert res.fidelity["rounds"][0]["outcome"] == "rebase-conflict"


def test_push_failed_restores_full_body_before_reraise(tmp_path, git_shim, monkeypatch):
    gh, _res, _lines, _calls = _drive(tmp_path, monkeypatch, 99604,
                                      _claim_then_raise("push-failed"),
                                      expect_raise="push-failed")
    assert gh.live == _PRE


def test_transient_harness_error_restores_body_before_retry(tmp_path, git_shim, monkeypatch):
    def fake(n, gh, git, outcome):
        if n == 1:
            gh.live = _CLAIM
            raise HarnessError("llm-invalid-output", "flaked")
        outcome["reason"] = "no-edits"
        return None

    gh, _res, lines, _calls = _drive(tmp_path, monkeypatch, 99605, fake)
    assert gh.live == _PRE
    assert not any("body-only fix detected" in ln for ln in lines)


def test_harness_error_after_landed_commit_reverts_only_manual_testing(tmp_path, git_shim,
                                                                       monkeypatch):
    monkeypatch.setattr(runner, "_push_with_gate_fix", lambda *a, **kw: "b" * 40)

    def fake(n, gh, git, outcome, push):
        push()
        gh.live = _CLAIM_MT
        raise HarnessError("rebase-conflict", "boom")

    gh, _res, _lines, _calls = _drive(tmp_path, monkeypatch, 99606, fake, with_push=True)
    assert gh.live == _CLAIM


def test_push_failed_after_local_commit_restores_full_body(tmp_path, git_shim, monkeypatch):
    def refuse(*a, **kw):
        raise HarnessError("push-failed", "boom")

    monkeypatch.setattr(runner, "_push_with_gate_fix", refuse)

    def fake(n, gh, git, outcome, push):
        # Patched inside the fake, so the runner has already read head_before.
        monkeypatch.setattr(git, "head", lambda: "b" * 40)
        gh.live = _CLAIM
        push()

    gh, _res, _lines, _calls = _drive(tmp_path, monkeypatch, 99608, fake,
                                      expect_raise="push-failed", with_push=True)
    assert gh.live == _PRE


def test_dropped_body_saved_under_phase55_attempt_dir(tmp_path, git_shim, monkeypatch):
    _drive(tmp_path, monkeypatch, 99607, _claim_then_raise("rebase-conflict"))
    saved = tmp_path / "phase5.5-round1-attempt1" / fix_round.BODY_DISCARD_BASENAME
    assert saved.read_text() == _CLAIM
    assert not (tmp_path / fix_round.BODY_DISCARD_BASENAME).exists()


def test_usage_pause_restores_full_body_before_propagating(tmp_path, git_shim, monkeypatch):
    def fake(n, gh, git, outcome):
        gh.live = _CLAIM
        raise usage_pause.UsagePause("fidelity-remediation")

    gh, _res, _lines, _calls = _drive(tmp_path, monkeypatch, 99609, fake,
                                      expect_raise="usage-pause")
    assert gh.live == _PRE


def test_usage_pause_after_push_reverts_only_manual_testing(tmp_path, git_shim, monkeypatch):
    monkeypatch.setattr(runner, "_push_with_gate_fix", lambda *a, **kw: "b" * 40)

    def fake(n, gh, git, outcome, push):
        push()
        gh.live = _CLAIM_MT
        raise usage_pause.UsagePause("fidelity-remediation")

    gh, _res, _lines, _calls = _drive(tmp_path, monkeypatch, 99610, fake,
                                      expect_raise="usage-pause", with_push=True)
    assert gh.live == _CLAIM


def test_partial_strip_drops_only_fixer_lines_naming_stripped_path(tmp_path, git_shim,
                                                                   monkeypatch):
    claim = f"Fixer also edited `{_GATE_PATH}`."
    kept = "Fixer fixed `ibl5/x.php`."
    after = _PRE.replace("Original summary.", f"Original summary.\n{claim}\n{kept}")
    monkeypatch.setattr(runner, "_push_with_gate_fix", lambda *a, **kw: "b" * 40)

    def fake(n, gh, git, outcome, push):
        gh.live = after
        _strip(outcome)
        outcome["reason"] = "committed"
        return push()

    gh, res, lines, _calls = _drive(tmp_path, monkeypatch, 99611, fake, with_push=True)
    assert res.fidelity["rounds"][0]["remediation_sha"] == "b" * 40
    assert claim not in gh.live
    assert kept in gh.live
    assert "Original summary." in gh.live
    assert any("dropped 1 fixer body line(s)" in ln for ln in lines)


def test_stripped_path_claim_filter_keeps_preexisting_and_lookalike_lines():
    before = f"Diff edits `{_GATE_PATH}`.\n"
    body = before + "Added test_agent-tiering.md.\nSee agent-tiering.md too.\n"
    out, dropped = runner._drop_stripped_path_claims(body, before, [_GATE_PATH])
    assert out == before + "Added test_agent-tiering.md.\n"
    assert dropped == 1

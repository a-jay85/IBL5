"""The slim reviewer inside the runner: the hold at every arm site, the one DM, the issue.

Live-shaped replay runs reuse the fakes from test_arm_unconditional.py and
test_runner_replay.py. The DM command is a script that appends one line per call.
"""
from __future__ import annotations

import os
import sys
import types

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from harness import slim_review
from harness.state import TerminalState
from test_arm_unconditional import (_armable_fixture, _live_stubs,  # noqa: F401
                                    _stateful_armed)
from test_runner_replay import _LiveShapedGit, _actions, _run_live_shaped_with

IMPORTANT_REPLY = ("VERDICT: NOT READY\nIMPORTANT:\n- `ibl5/a.php:3` SQL built by concat\n"
                   "NITS:\n- `b.md:1` typo\n")
NITS_REPLY = "VERDICT: READY\nIMPORTANT: none\nNITS:\n- `b.md:1` typo\n"


def _dm_log(monkeypatch, tmp_path):
    log = tmp_path / "dm.log"
    script = tmp_path / "fake-dm"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\nexit 0\n")
    script.chmod(0o755)
    monkeypatch.setenv("HOLDREPEAT_DM_CMD", str(script))
    return log


def _dm_lines(log):
    return log.read_text().splitlines() if log.exists() else []


def _names(out):
    return [a["action"] for a in _actions(out)]


def _run(monkeypatch, tmp_path, reply, fx=None, extra=None):
    fx = fx or _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx)
    out = str(tmp_path / "out")
    canned = {"slim-review": reply}
    canned.update(extra or {})
    res, llm = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                     canned_extra=canned)
    return res, llm, out


def test_important_finding_unarmed_one_dm(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    names = _names(out)
    assert "pr_merge_auto" not in names, names
    assert res.slim_review["important"] == ["`ibl5/a.php:3` SQL built by concat"]
    assert res.terminal == TerminalState.SHIPPED_HELD
    lines = _dm_lines(log)
    assert len(lines) == 1, lines
    assert "held PR #" in lines[0] and "1 important finding" in lines[0]
    stickies = [a for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert stickies and "· auto-merge held" in stickies[-1]["body"]
    assert slim_review.hold_line(res.slim_review) in stickies[-1]["body"]


def test_nit_only_arms(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, NITS_REPLY)
    names = _names(out)
    assert names.count("pr_merge_auto") >= 1, names
    assert res.slim_review["nits"] == ["`b.md:1` typo"]
    assert _dm_lines(log) == []
    assert "followup_upsert" not in names
    stickies = [a for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert "<details><summary>Nits (1)" in stickies[-1]["body"]
    assert "· auto-merge armed" in stickies[-1]["body"]


def test_phase7_rearm_stays_unarmed_no_second_dm(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    fx = _armable_fixture(ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]},
                                          {"exit": 0, "failed": []}],
                          head_trees=["a" * 40])
    seen = []
    real_rearm = runner._rearm_after_ci_fix

    def spy(*a, **k):
        d = real_rearm(*a, **k)
        seen.append(d)
        return d

    monkeypatch.setattr(runner, "_rearm_after_ci_fix", spy)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY,
                          fx=fx, extra={"ci-fix": ["edits made"]})
    assert seen, "the Phase 7 re-arm never ran"
    assert res.rearm and res.rearm.get("outcome") in ("armed", "held"), res.rearm
    names = _names(out)
    assert "pr_merge_auto" not in names, names
    assert len(_dm_lines(log)) == 1, _dm_lines(log)


def _gh(sticky=None, raises=False):
    gh = types.SimpleNamespace(calls=[])
    gh.pr_merge_auto = lambda pr: gh.calls.append(pr)
    gh.pr_auto_merge_armed = lambda pr: False

    def body(pr):
        if raises:
            raise OSError("gh down")
        return sticky
    gh.pr_sticky_body = body
    return gh


def test_arm_open_pr_reads_slim_hold_line():
    held = "x\n<!-- slim-review: v1 important=2 degraded=0 -->\nNOT READY\n<!-- pr-ready-verdict -->"
    gh = _gh(held)
    lines: list[str] = []
    assert runner._arm_open_pr(gh, 12, lines.append) is True
    assert gh.calls == [], "an important finding on the sticky must keep the PR unarmed"

    degraded = "<!-- slim-review: v1 important=0 degraded=1 -->\n<!-- pr-ready-verdict -->"
    gh = _gh(degraded)
    runner._arm_open_pr(gh, 12, lines.append)
    assert gh.calls == []

    # The last hold line wins, and a tree move between runs changes nothing.
    cleared = held + "\n<!-- slim-review: v1 important=0 degraded=0 -->\n"
    gh = _gh(cleared)
    runner._arm_open_pr(gh, 12, lines.append)
    assert gh.calls == [12]

    # A sticky saved with CRLF line endings still holds.
    gh = _gh(held.replace("\n", "\r\n"))
    runner._arm_open_pr(gh, 12, lines.append)
    assert gh.calls == [], "a CRLF sticky must keep the hold"

    # The terminal NOT READY line alone never holds.
    gh = _gh("NOT READY\n<!-- pr-ready-verdict -->")
    runner._arm_open_pr(gh, 12, lines.append)
    assert gh.calls == [12]


def test_conflict_sticky_without_slim_line_arms():
    conflict = ("## Conflict report\n\nresolved `a.php`\n\nREADY\n<!-- pr-ready-verdict -->")
    gh = _gh(conflict)
    lines: list[str] = []
    runner._arm_open_pr(gh, 7, lines.append)
    assert gh.calls == [7]
    gh = _gh(None)
    runner._arm_open_pr(gh, 7, lines.append)
    assert gh.calls == [7]
    gh = _gh(raises=True)
    runner._arm_open_pr(gh, 7, lines.append)
    assert gh.calls == [7], "a sticky read error arms (fail-open)"
    assert any("slim-hold: sticky unreadable; arming" in ln for ln in lines), lines


def test_slim_review_step_makes_no_commit(monkeypatch, tmp_path):
    marks: list[str] = []
    real_run = slim_review.run

    def spy(*a, **k):
        marks.append("seat")
        return real_run(*a, **k)

    monkeypatch.setattr(runner.slim_review, "run", spy)
    res, llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    assert marks == ["seat"]
    argvs = [argv for purpose, argv in llm.tooled_argvs if purpose == slim_review.STAGE]
    assert len(argvs) == 1
    argv = " ".join(argvs[0])
    denied = argvs[0][argvs[0].index("--disallowedTools") + 1].split(",")
    # A literal list: reading DENIED_TOOLS here would follow a mutated tuple.
    for tool in ("Bash", "Write", "Edit", "NotebookEdit", "Agent", "Skill"):
        assert tool in denied, tool
    assert "pr-slim-reviewer" in argv
    # Every git write the run makes happens before the seat; none sits between the
    # seat's review and the first sticky post.
    acts = _actions(out)
    names = [a["action"] for a in acts]
    first_sticky = names.index("pr_sticky_verdict")
    review_edit = max(i for i, n in enumerate(names[:first_sticky]) if n == "pr_edit_body")
    between = names[review_edit:first_sticky]
    for write in ("git_commit", "commit", "git_push", "push", "push_ff"):
        assert write not in between, between


def test_degraded_seat_holds_without_issue(monkeypatch, tmp_path):
    log = _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path,
                          {"raise": {"kind": "llm-tooled-timeout", "detail": "slow"}})
    names = _names(out)
    assert res.slim_review["degraded"]
    assert "pr_merge_auto" not in names, names
    assert "followup_upsert" not in names, names
    lines = _dm_lines(log)
    assert len(lines) == 1 and "did not complete" in lines[0], lines

    # A reply the parser cannot read holds the same way.
    res2 = types.SimpleNamespace(slim_review=None)
    res2.slim_review = slim_review.parse("VERDICT: READY\nIMPORTANT: None of these\nNITS: none")
    assert runner._slim_hold(_gh(), 1, res2, lambda m: None) is True


def test_unfixed_findings_important_only(monkeypatch, tmp_path):
    _dm_log(monkeypatch, tmp_path)
    res, _llm, out = _run(monkeypatch, tmp_path, IMPORTANT_REPLY)
    upserts = [a for a in _actions(out) if a["action"] == "followup_upsert"]
    assert len(upserts) == 1
    assert "SQL built by concat" in upserts[0]["body"]
    assert "typo" not in upserts[0]["body"], "nits never go to the issue"

    res2 = types.SimpleNamespace(slim_review=None)
    res2.slim_review = {"verdict": "READY", "important": [], "nits": ["n"], "degraded": ""}
    assert runner._unfixed_finding_items(res2, None) == []

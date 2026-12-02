#!/usr/bin/env python3
"""Repeat-hold DM skip: no DM while an owner-approve waiter is live or an approval armed the PR.

The hold, the record and the RESULT note stay. Only the DM send is gated, and a skipped DM is
never marked sent, so it goes out once when the waiter exits without arming.
"""
import json
import os
import stat
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import holdrepeat
from harness.adapters.ghad import LiveGh
from harness.adapters.llm import FixtureLlm
from harness.state import HarnessError, TerminalState, UsageLedger

pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

SLUG = "holdrepeat-dmskip"
PR = 4242
HEAD = "a" * 40
OLD = "b" * 40
TREE = "c" * 40

CANNED = {
    "pr-copy": {"type": "chore", "title": "chore: replay", "commit_subject": "chore: replay commit",
                "summary_md": "## Summary\n- x\n"},
    "review-agent-a": [], "review-agent-b": [], "review-agent-d": [],
    "security-audit": [],
    "safety-verdict": {"holds": []},
    "manual-classify": [],
    "retrospective": {"save": False},
}

HOLD_7_PLAN = "---\nauto_merge: false\n---\n# Synthetic plan\n\nBody with no matrix.\n"


def _fixture(**over):
    fx = {
        "slug": SLUG,
        "diff": "diff --git a/ibl5/classes/Trade/TradeService.php b/ibl5/classes/Trade/TradeService.php\n+<?php echo 1;\n",
        "pr_number": PR,
        "pr_meta": {"number": PR, "title": "fix: synthetic",
                    "body": "## Manual Testing\n\nNo manual testing needed\n\n**Merge danger:** Door: two-way · Blast radius: localized · Why: mechanical: no one-way trigger in the realized diff\n",
                    "headRefOid": HEAD},
        "labels": [],
        "final_state": "OPEN",
        "checks_outcome": {"exit": 0, "failed": []},
        "verify": {"phpunit": "OK (1 test)", "phpstan": "[OK] No errors"},
        "plan_content": HOLD_7_PLAN,
    }
    fx.update(over)
    return fx


@pytest.fixture(autouse=True)
def _const_fingerprint(monkeypatch):
    monkeypatch.setattr(holdrepeat, "fingerprint", lambda *a, **k: "fp-const")


@pytest.fixture
def dm(tmp_path, monkeypatch):
    """Fake DM command: appends argv to a file, exits per HOLDREPEAT_FAKE_RC."""
    log = tmp_path / "dm.log"
    script = tmp_path / "fake-dm"
    script.write_text(f'#!/bin/sh\nprintf \'%s\\n---\\n\' "$*" >> "{log}"\n'
                      'exit "${HOLDREPEAT_FAKE_RC:-0}"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("HOLDREPEAT_DM_CMD", str(script))
    monkeypatch.setenv("HOLDREPEAT_FAKE_RC", "0")

    def invocations():
        if not log.exists():
            return 0
        return log.read_text().count("---\n")

    return types.SimpleNamespace(log=log, count=invocations)


@pytest.fixture
def launchctl(tmp_path, monkeypatch):
    """Stub launchctl: logs its argv and exits FAKE_LAUNCHCTL_RC (default 1, label absent)."""
    log = tmp_path / "launchctl.log"
    script = tmp_path / "fake-launchctl"
    script.write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{log}"\nexit "${{FAKE_LAUNCHCTL_RC:-1}}"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(runner, "OA_LAUNCHCTL", str(script))
    monkeypatch.setenv("FAKE_LAUNCHCTL_RC", "1")

    def set_rc(n):
        monkeypatch.setenv("FAKE_LAUNCHCTL_RC", str(n))

    def calls():
        return log.read_text().splitlines() if log.exists() else []

    return types.SimpleNamespace(set_rc=set_rc, calls=calls, script=script)


def _armed(head, *, assoc="OWNER", utype="User", tree=TREE):
    return {"user": {"type": utype, "login": "owner"}, "author_association": assoc,
            "body": (f"Armed by bin/owner-approve: READY verdict on tree {tree}, head {head}. "
                     "Added human-approved and ran gh pr merge --squash --auto.\n"
                     "<!-- owner-approve:armed -->")}


def _refused():
    return {"user": {"type": "User", "login": "owner"}, "author_association": "OWNER",
            "body": "Refused by bin/owner-approve: verdict changed.\n<!-- owner-approve:refused -->"}


class _StubGh:
    def __init__(self, state, comments, *, comments_error=False):
        self.state = state
        self.comments = comments
        self.comments_error = comments_error

    def pr_arm_state_fresh(self, pr):
        return self.state

    def pr_comments_json(self, pr):
        if self.comments_error:
            raise HarnessError("gh", "x")
        return self.comments

    def pr_number(self):
        return PR


ARMED_STATE = {"head": HEAD, "auto_merge": True}
UNARMED_STATE = {"head": HEAD, "auto_merge": False}


def _hold_conds():
    return [{"number": 8, "name": "ui_review_floor", "blocked": True,
             "reason": "UI-touching PR awaiting human-signoff"}]


def _call(tmp_path, gh, log=None):
    res = types.SimpleNamespace(plan=None, pr_number=PR)
    decision = types.SimpleNamespace(armed=False, conditions=_hold_conds())
    return runner._record_hold_repeat(res, decision, SLUG, str(tmp_path), str(tmp_path / "state"),
                                      log or (lambda m: None), gh=gh)


def _repeat(tmp_path, gh, log=None):
    """Run the hold twice and return the second record (the repeat-dm observation)."""
    first = _call(tmp_path, gh, log)
    assert first["action"] == "recorded"
    return _call(tmp_path, gh, log)


def _record_file(tmp_path):
    return tmp_path / "state" / f"{SLUG}.holdrepeat.json"


def _run(tmp_path, n, fixture):
    out = str(tmp_path / f"out{n}")
    llm = FixtureLlm(UsageLedger(), dict(CANNED))
    return runner.run(fixture, out, llm, mode="replay", live=False, state_dir=str(tmp_path / "state"))


def test_waiter_live_suppresses_repeat_dm(tmp_path, dm, launchctl):
    launchctl.set_rc(0)
    out = _repeat(tmp_path, _StubGh(UNARMED_STATE, []))
    assert out["action"] == "repeat-dm"
    assert dm.count() == 0
    assert any(c == f"list com.ibl5.owner-approve-{PR}" for c in launchctl.calls())


def test_waiter_live_replay_holds_without_dm(tmp_path, dm, launchctl):
    launchctl.set_rc(0)
    res1 = _run(tmp_path, 1, _fixture())
    res2 = _run(tmp_path, 2, _fixture())
    assert res1.terminal == TerminalState.SHIPPED_HELD
    assert res2.terminal == TerminalState.SHIPPED_HELD
    assert any(c.number == 7 for c in res2.arm.holds)
    assert res2.hold_repeat["dm_skip"] == "waiter-live"
    assert dm.count() == 0


def test_owner_armed_on_current_head_suppresses_repeat_dm(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [_armed(HEAD)]))
    assert out["dm"] == "skipped"
    assert out["dm_skip"] == "armed-on-head"
    assert dm.count() == 0


def test_owner_armed_replay_threads_gh(tmp_path, dm, launchctl):
    """RecordingGh.pr_arm_state_fresh serves the fixture's arm state; the run must pass gh through."""
    fx = _fixture(arm_state_fresh=dict(ARMED_STATE), pr_comments_json=[_armed(HEAD)])
    _run(tmp_path, 1, fx)
    res2 = _run(tmp_path, 2, fx)
    assert res2.hold_repeat["dm_skip"] == "armed-on-head"
    assert dm.count() == 0


def test_armed_comment_on_older_head_still_dms(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [_armed(OLD)]))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_no_waiter_not_armed_still_dms(tmp_path, dm, launchctl):
    launchctl.set_rc(1)
    out = _repeat(tmp_path, _StubGh(UNARMED_STATE, []))
    assert out["dm"] == "sent"
    assert "dm_skip" not in out
    assert dm.count() == 1


@pytest.mark.parametrize("kind", ["missing-binary", "non-executable"])
def test_launchctl_failure_still_dms(tmp_path, dm, monkeypatch, kind):
    if kind == "missing-binary":
        monkeypatch.setattr(runner, "OA_LAUNCHCTL", str(tmp_path / "does-not-exist"))
    else:
        plain = tmp_path / "plain-file"
        plain.write_text("not a program\n")
        plain.chmod(0o644)
        monkeypatch.setattr(runner, "OA_LAUNCHCTL", str(plain))
    out = _repeat(tmp_path, _StubGh(UNARMED_STATE, []))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_waiter_probe_reads_exit_codes(tmp_path, launchctl, monkeypatch):
    launchctl.set_rc(0)
    assert runner._owner_approve_waiter_live(4242) is True
    launchctl.set_rc(113)
    assert runner._owner_approve_waiter_live(4242) is False
    monkeypatch.setattr(runner, "OA_LAUNCHCTL", str(tmp_path / "does-not-exist"))
    assert runner._owner_approve_waiter_live(4242) is None


def test_comment_read_failure_still_dms(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [], comments_error=True))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_live_arm_state_fresh_error_returns_none():
    def boom(*a, **k):
        raise HarnessError("gh", "x")

    gh = object.__new__(LiveGh)
    gh._gh = boom
    assert gh.pr_arm_state_fresh(PR) is None
    ok = object.__new__(LiveGh)
    ok._gh = lambda *a, **k: json.dumps({"headRefOid": HEAD, "autoMergeRequest": {}})
    assert ok.pr_arm_state_fresh(PR) == {"head": HEAD, "auto_merge": True}


def test_armed_comment_without_auto_merge_still_dms(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(UNARMED_STATE, [_armed(HEAD)]))
    assert out["dm"] == "sent"
    assert dm.count() == 1


@pytest.mark.parametrize("who", [{"assoc": "CONTRIBUTOR"}, {"utype": "Bot"}],
                         ids=["contributor", "bot"])
def test_stranger_armed_comment_does_not_suppress(tmp_path, dm, launchctl, who):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [_armed(HEAD, **who)]))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_newer_refusal_overrides_armed_comment(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [_armed(HEAD), _refused()]))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_armed_comment_tree_sha_match_only_still_dms(tmp_path, dm, launchctl):
    out = _repeat(tmp_path, _StubGh(ARMED_STATE, [_armed(OLD, tree=HEAD)]))
    assert out["dm"] == "sent"
    assert dm.count() == 1


def test_skipped_dm_sends_after_waiter_exits_then_silent(tmp_path, dm, launchctl):
    gh = _StubGh(UNARMED_STATE, [])
    launchctl.set_rc(0)
    assert _call(tmp_path, gh)["action"] == "recorded"
    out2 = _call(tmp_path, gh)
    assert out2["action"] == "repeat-dm" and out2["dm"] == "skipped"
    assert dm.count() == 0
    assert json.loads(_record_file(tmp_path).read_text())["dm_sent_key"] is None
    launchctl.set_rc(1)
    out3 = _call(tmp_path, gh)
    assert out3["action"] == "repeat-dm" and out3["dm"] == "sent"
    assert dm.count() == 1
    out4 = _call(tmp_path, gh)
    assert out4["action"] == "repeat-silent"
    assert dm.count() == 1


def test_skip_logs_reason_and_pr(tmp_path, dm, launchctl):
    launchctl.set_rc(0)
    lines = []
    _repeat(tmp_path, _StubGh(UNARMED_STATE, []), lines.append)
    assert f"hold-repeat dm: skipped (waiter-live) PR #{PR}" in lines


def test_skip_records_reason_in_hold_repeat(tmp_path, dm, launchctl):
    launchctl.set_rc(0)
    out = _repeat(tmp_path, _StubGh(UNARMED_STATE, []))
    assert out["dm"] == "skipped"
    assert out["dm_skip"] == "waiter-live"

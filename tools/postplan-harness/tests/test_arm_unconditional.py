"""Post-plan arms every PR it opens; `evaluate()`'s decision is advisory only.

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
from harness import ciwatch, fidelity, heldmarker, holdrepeat
from harness.ciwatch import CiOutcome
from harness.state import RunResult, TerminalState
from test_runner_replay import (CANNED, _LiveShapedGit, _actions, _red_fixture,
                                _run_live_shaped_with, _verdict_doc)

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
    the Phase 5.5 fidelity reviewer are faked. `verdict` and `findings` set what the faked
    reviewer leaves behind.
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

    verdict_path = sticky_shapes.write_verdict_file(
        tmp_path, verdict, ["Banner and footer disagree"] if verdict == "NOT READY" else [],
        ["A note"], name="verdict-1.md")

    def fake_fidelity(llm, out_dir, worktree, git, gh, plan, diff, body, pr, master_sha,
                      reviewed_tree, live, log, res, **kw):
        res.fidelity = {"verdict_1": verdict, "error_kind": None,
                        "reviewed_tree": reviewed_tree, "verdict_path": verdict_path,
                        "remediation_sha": None, "verdict_2": None,
                        "reviewed_tree_2": None, "findings_round": 0, "rounds": [],
                        "rounds_completed": 0, "backlog_issue_numbers": [],
                        "diff_id": "", "plan_hash": "", "models": []}
        return verdict, ""

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "_run_fidelity", fake_fidelity)
    monkeypatch.setattr(runner.fidelity, "re_review", lambda *a, **k: (None, None, None))


def _armable_fixture(**extra):
    fx = _red_fixture(meta_checks_post_rc=0, **extra)
    fx["pr_meta"]["body"] = ("## Manual Testing\n\nNo manual testing needed\n\n"
                             "**Merge danger:** Door: two-way · Blast radius: localized · "
                             "Why: mechanical: no one-way trigger in the realized diff\n")
    return fx


# ---------------------------------------------------------------------------
# 1. Phase 6.5 arms a NOT READY run, findings go to a follow-up issue
# ---------------------------------------------------------------------------

def test_arms_when_verdict_not_ready(monkeypatch, tmp_path):
    fx = _armable_fixture()
    _live_stubs(monkeypatch, tmp_path, fx, verdict="NOT READY")
    # Silence the final arm so only the Phase 6.5 arm site is under test.
    monkeypatch.setattr(runner, "_arm_open_pr", lambda *a, **k: None)
    out = str(tmp_path / "out")
    real = json.dumps([{"n": 1, "verdict": "real", "reason": "confirmed at line 2"}])
    canned = {"review-agent-a": [{"path": "ibl5/classes/SomeService.php", "line": 2,
                                  "body": "unbounded query"}],
              "verify-findings-1": real, "verify-findings-2": real}
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit, fixture=fx,
                                   canned_extra=canned)
    acts = _actions(out)
    names = [a["action"] for a in acts]
    assert res.arm.armed is False, "the decision must still record the hold"
    assert names.count("pr_merge_auto") == 1
    upserts = [a for a in acts if a["action"] == "followup_upsert"]
    assert len(upserts) == 1, names
    assert "SomeService.php:2" in upserts[0]["body"]
    assert "unbounded query" in upserts[0]["body"]
    # Findings go out as one summary comment, never as a review with threads.
    assert names.count("pr_review_findings") == 1
    assert not any("/reviews" in json.dumps(a) for a in acts)
    from harness.adapters.ghad import LiveGh
    live = object.__new__(LiveGh)
    posted, api = [], []
    live._post_summary_comment = lambda pr, text: posted.append(text)
    live._gh = lambda *a, **k: api.append(a) or ""
    live.record = lambda *a, **k: None
    live.post_review_findings(999, "abc123", "Review", [res.findings[0]])
    assert len(posted) == 1 and "unbounded query" in posted[0]
    assert not any("reviews" in " ".join(map(str, a)) for a in api)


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
    cond7 = [types.SimpleNamespace(number=7, name="plan_auto_merge_false", blocked=True,
                                   reason="plan sets auto_merge: false")]
    # The state a prior held run (two observations, DM already sent) leaves behind.
    for n in (1, 2):
        holdrepeat.observe(str(state), slug, armed=False, conditions=cond7,
                           fingerprint="fp-const", pr=1, now=f"2026-10-02T00:00:0{n}Z")
    holdrepeat.mark_dm_sent(str(state), slug, holdrepeat.structural_key(cond7))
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
        "plan_content": "---\nauto_merge: false\n---\n# Synthetic plan\n\nBody.\n",
    }
    from harness.adapters.llm import FixtureLlm
    from harness.state import UsageLedger
    llm = FixtureLlm(UsageLedger(), dict(CANNED))
    out = str(tmp_path / "out")
    res = runner.run(fx, out, llm, mode="replay", live=False, state_dir=str(state))
    names = _acts(out)
    assert res.arm.armed is False and any(c.number == 7 for c in res.arm.holds)
    assert names.count("pr_merge_auto") == 1
    assert res.terminal != TerminalState.DECLINED if hasattr(TerminalState, "DECLINED") else True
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
    # Silence the final arm so only the re-arm's own merge call is counted.
    monkeypatch.setattr(runner, "_arm_open_pr", lambda *a, **k: None)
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
    lines: list[str] = []
    runner._arm_open_pr(gh, None, lines.append)
    runner._arm_open_pr(gh, 0, lines.append)
    assert gh.calls == []
    runner._arm_open_pr(gh, 12, lines.append)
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
    def pr_comments_text(self, pr): return ""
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
        number=7, name="plan-auto-merge-hold", reason="plan sets auto_merge: false")])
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

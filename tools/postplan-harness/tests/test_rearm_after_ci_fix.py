"""Phase 7 re-arm after the CI fix loop turns a run green.

A run held at Phase 6.5 only on condition (16) (the pre-push meta-checks flag) used to stay
held after the Phase 7 fix loop made CI green, with the flag still on disk. These tests drive
the live-shaped replay path and pin that flow.
"""
from __future__ import annotations

import inspect
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import runner
from harness import ciwatch
from harness.adapters.llm import FixtureLlm
from harness.armable import meta_checks_flag_path
from harness.state import UsageLedger
from test_runner_replay import (CANNED, _LiveShapedGit, _actions, _audit, _red_fixture,
                                _run_live_shaped_with)


def _install_stubs(monkeypatch, fx):
    """Make a live-shaped replay able to arm.

    The live-shaped run reads the post-pr meta-checks rc from a subprocess, runs the real
    Phase 5.5 reviewer, and holds on the manual-testing box, so a bare `_red_fixture` can
    never arm. These stubs clear exactly those three, leaving every other condition real.
    The first post-pr call returns fixture `meta_checks_post_rc` (Phase 6.5); a later one
    returns `meta_checks_post_rc_after_fix`, 2 (UNKNOWN) when the key is absent.
    """
    real_run = runner.subprocess.run
    rcs = [int(fx.get("meta_checks_post_rc", 0)),
           int(fx.get("meta_checks_post_rc_after_fix", 2))]
    calls = []

    def fake_run(argv, *a, **k):
        if (isinstance(argv, (list, tuple)) and "run-meta-checks-local" in str(argv[0])
                and "post-pr" in argv):
            rc = rcs[min(len(calls), len(rcs) - 1)]
            calls.append(rc)
            return types.SimpleNamespace(returncode=rc, stdout="", stderr="")
        return real_run(argv, *a, **k)

    def fake_fidelity(llm, out_dir, worktree, git, gh, plan, diff, body, pr, master_sha,
                      reviewed_tree, live, log, res, **kw):
        res.fidelity = {"verdict_1": fx.get("fidelity_verdict_1", "READY"),
                        "error_kind": None,
                        "reviewed_tree": fx.get("fidelity_reviewed_tree", reviewed_tree),
                        "verdict_path": "",
                        "remediation_sha": None, "verdict_2": None,
                        "reviewed_tree_2": None, "findings_round": 0, "rounds": [],
                        "rounds_completed": 0, "backlog_issue_numbers": [],
                        "diff_id": "", "plan_hash": "", "models": []}
        if fx.get("fidelity_verdict_2"):
            res.fidelity["verdict_2"] = fx["fidelity_verdict_2"]
            res.fidelity["reviewed_tree_2"] = reviewed_tree
            res.fidelity["reviewed_tree"] = "0" * 40
        return "READY", ""

    rereview_calls = []

    def fake_re_review(*a, **k):
        rereview_calls.append((a, k))
        rr = fx.get("ci_fix_rereview")
        if rr:
            return rr["verdict"], rr["tree"], "rereview.md"
        return None, None, None

    fx["_rereview_calls"] = rereview_calls
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "_run_fidelity", fake_fidelity)
    monkeypatch.setattr(runner.fidelity, "re_review", fake_re_review)
    return calls


def _armable_fixture(monkeypatch, tmp_path, **extra):
    monkeypatch.setattr(runner, "META_CHECKS_TMP_DIR", str(tmp_path))
    fx = _red_fixture(meta_checks_post_rc=0, **extra)
    fx["pr_meta"]["body"] = ("## Manual Testing\n\nNo manual testing needed\n\n"
                             "**Merge danger:** Door: two-way · Blast radius: localized · "
                             "Why: mechanical: no one-way trigger in the realized diff\n")
    _install_stubs(monkeypatch, fx)
    return fx


def _held16_fixture(monkeypatch, tmp_path, **extra):
    """A fixture whose Phase 6.5 holds on (16) via the pre-push flag file only."""
    fx = _armable_fixture(monkeypatch, tmp_path, **extra)
    flag = meta_checks_flag_path(fx["slug"], str(tmp_path))
    with open(flag, "w") as fh:
        fh.write("check-docs-since\n")
    return fx, flag


def _merge_count(out):
    return [a["action"] for a in _actions(out)].count("pr_merge_auto")


def _acts(out):
    return [a["action"] for a in _actions(out)]


def _ends_armed_after_disarm(out):
    """The fix push disarmed the PR and the run's last gh write re-armed it."""
    acts = _acts(out)
    assert "pr_disable_auto_merge" in acts
    assert acts[-1] == "pr_merge_auto"
    assert acts.index("pr_disable_auto_merge") < len(acts) - 1


def _drive(monkeypatch, out, fx, canned_extra=None):
    res, _ = _run_live_shaped_with(monkeypatch, out, git_cls=_LiveShapedGit,
                                   fixture=fx, canned_extra=canned_extra)
    return res


# ---------------------------------------------------------------------------
# Characterization (pre-impl): invariants the re-arm must not disturb
# ---------------------------------------------------------------------------

def test_char_held16_plain_replay_stays_held_flag_kept(monkeypatch, tmp_path):
    fx, flag = _held16_fixture(monkeypatch, tmp_path)
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx)
    assert res.arm.armed is False
    assert "phase6.5: HELD — (16)" in _audit(out)
    # The hold is advisory: the run arms anyway and never disarms (no fix push).
    assert res.terminal.name == "SHIPPED_ARMED"
    assert _acts(out)[-1] == "pr_merge_auto"
    assert "pr_disable_auto_merge" not in _acts(out)
    assert os.path.exists(flag)
    assert res.ci_outcome == "failed"


def test_char_held16_fix_loop_still_red_stays_held_flag_kept(monkeypatch, tmp_path):
    fx, flag = _held16_fixture(
        monkeypatch, tmp_path,
        ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]}])
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert res.arm.armed is False
    assert os.path.exists(flag)
    _ends_armed_after_disarm(out)
    assert "outcome=still-red" in _audit(out)
    assert res.ci_outcome != "green"


def test_char_armed_at_65_fix_green_disarms_once_and_rearms(monkeypatch, tmp_path):
    fx = _armable_fixture(monkeypatch, tmp_path,
                          ci_fix_rewatch=[{"exit": 0, "failed": []}])
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert res.ci_outcome == "green"
    assert _acts(out).count("pr_disable_auto_merge") == 1
    _ends_armed_after_disarm(out)


# ---------------------------------------------------------------------------
# Re-arm scenarios
# ---------------------------------------------------------------------------

_TREE = "a" * 40
_GREEN = [{"exit": 0, "failed": []}]


def _run_held(monkeypatch, out, fixture, canned_extra=None, **run_kw):
    """`_drive` plus the state_dir seam, so hold-repeat records can be asserted."""
    from harness.adapters.probe import FixtureProbe
    monkeypatch.setattr(runner, "ReplayGit", _LiveShapedGit)
    monkeypatch.setattr(ciwatch, "start_background_watch", lambda *a, **k: None)
    canned = dict(CANNED)
    canned.update(canned_extra or {"ci-fix": ["edits made"]})
    llm = FixtureLlm(UsageLedger(), canned)
    return runner.run(fixture, out, llm, mode="replay", headless=True, live=True,
                      probe=FixtureProbe(fixture), **run_kw)


def _scenario(monkeypatch, tmp_path, *, same_tree=True, rewatch=None, **extra):
    extra.setdefault("ci_fix_rewatch", rewatch if rewatch is not None else _GREEN)
    if same_tree:
        extra.setdefault("head_trees", [_TREE])
    fx, flag = _held16_fixture(monkeypatch, tmp_path, **extra)
    out = str(tmp_path / "out")
    state_dir = str(tmp_path / "state")
    res = _run_held(monkeypatch, out, fx, state_dir=state_dir)
    return res, out, fx, flag, state_dir


def test_rearm_held16_fix_green_rc0_arms_and_deletes_flag(monkeypatch, tmp_path):
    res, out, fx, flag, state_dir = _scenario(
        monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0)
    audit = _audit(out)
    assert res.arm.armed is True
    assert res.rearm["outcome"] == "armed"
    assert not os.path.exists(flag)
    acts = _acts(out)
    last_sticky = max(i for i, a in enumerate(acts) if a == "pr_sticky_verdict")
    assert last_sticky < max(i for i, a in enumerate(acts) if a == "pr_merge_auto")
    sticky_bodies = [a["body"] for a in _actions(out) if a["action"] == "pr_sticky_verdict"]
    assert "review notes re-evaluated" in sticky_bodies[-1]
    assert "phase6.5: HELD — (16)" in audit
    assert "phase7 re-arm advisory: ARMED" in audit
    assert res.terminal.name == "SHIPPED_ARMED"


def test_rearm_held16_post_fix_rc1_stays_held_flag_kept(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(monkeypatch, tmp_path, meta_checks_post_rc_after_fix=1)
    assert res.arm.armed is False
    assert res.rearm == {"outcome": "held", "post_fix_meta_rc": 1, "holds": [16],
                         "armed": True}
    assert os.path.exists(flag)
    _ends_armed_after_disarm(out)
    assert "phase7 re-arm advisory: HELD — (16)" in _audit(out)


def test_rearm_held16_cleared_but_plan_auto_merge_false_holds_on_7(monkeypatch, tmp_path):
    from test_runner_replay import _INLINE_FIXTURE
    plan = "---\nauto_merge: false\n---\n" + _INLINE_FIXTURE["plan_content"]
    res, out, fx, flag, state_dir = _scenario(
        monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0, plan_content=plan)
    audit = _audit(out)
    assert res.arm.armed is False
    assert res.rearm["holds"] == [7]
    assert not os.path.exists(flag)
    _ends_armed_after_disarm(out)
    assert "phase7 re-arm advisory: HELD — (7)" in audit
    assert "re-arm: HELD — (16)" not in audit


def test_rearm_held16_post_fix_rc2_unknown_stays_held(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(monkeypatch, tmp_path, meta_checks_post_rc_after_fix=2)
    assert res.arm.armed is False
    assert res.rearm["holds"] == [16]
    assert os.path.exists(flag)
    _ends_armed_after_disarm(out)
    assert "rc=2 on current head; pre-push flag kept" in _audit(out)


def test_rearm_absent_after_fix_key_defaults_unknown(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(monkeypatch, tmp_path)
    assert res.arm.armed is False
    assert res.rearm["holds"] == [16]
    assert res.rearm["post_fix_meta_rc"] == 2
    assert os.path.exists(flag)
    _ends_armed_after_disarm(out)


def test_rearm_refused_when_fix_loop_moved_tree(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, same_tree=False, meta_checks_post_rc_after_fix=0)
    acts = _acts(out)
    assert res.rearm["outcome"] == "refused-tree-moved"
    assert res.rearm["tree_65"] != res.rearm["tree_now"]
    assert res.arm.armed is False
    assert [c.number for c in res.arm.holds] == [16]
    assert not os.path.exists(flag)
    # A refused re-arm posts no second sticky, yet the run still ends armed.
    assert acts.count("pr_sticky_verdict") == 1
    _ends_armed_after_disarm(out)
    assert "phase7 re-arm: REFUSED" in _audit(out)


def test_rearm_failed_check_in_green_rewatch_holds_on_15(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0,
        rewatch=[{"exit": 0, "failed": ["Static guards"]}])
    assert res.arm.armed is False
    assert 15 in res.rearm["holds"]
    _ends_armed_after_disarm(out)


def test_rearm_call_site_is_load_bearing(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_rearm_after_ci_fix", lambda *a, **k: a[7])
    res, out, fx, flag, _ = _scenario(monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0)
    assert res.arm.armed is False
    assert os.path.exists(flag)
    assert res.rearm is None
    # No re-arm call: no second sticky. `_arm_open_pr` still arms at the end.
    assert _acts(out).count("pr_sticky_verdict") == 1
    _ends_armed_after_disarm(out)


# ---------------------------------------------------------------------------
# _post_fix_meta_checks unit tests
# ---------------------------------------------------------------------------

def _post_fix(tmp_path, fixture, *, live=False, pr=7):
    flag = tmp_path / "flag.failed"
    flag.write_text("check-docs-since\n")
    logged = []
    rc = runner._post_fix_meta_checks(None, pr, str(flag), live=live,
                                      fixture=fixture, log=logged.append)
    return rc, str(flag), logged


def test_post_fix_meta_checks_rc0_deletes_flag(tmp_path):
    rc, flag, logged = _post_fix(tmp_path, {"meta_checks_post_rc_after_fix": 0})
    assert rc == 0
    assert not os.path.exists(flag)
    assert any("pre-push flag deleted" in m for m in logged)


def test_post_fix_meta_checks_rc1_keeps_flag(tmp_path):
    rc, flag, logged = _post_fix(tmp_path, {"meta_checks_post_rc_after_fix": 1})
    assert rc == 1
    assert os.path.exists(flag)
    assert any("rc=1 on current head; pre-push flag kept" in m for m in logged)


def test_post_fix_meta_checks_rc2_keeps_flag(tmp_path):
    rc, flag, _ = _post_fix(tmp_path, {"meta_checks_post_rc_after_fix": 2})
    assert rc == 2
    assert os.path.exists(flag)


def test_post_fix_meta_checks_absent_key_is_unknown(tmp_path):
    rc, flag, _ = _post_fix(tmp_path, {})
    assert rc == 2
    assert os.path.exists(flag)


def test_post_fix_meta_checks_live_oserror_is_unknown(tmp_path):
    import unittest.mock as mock
    with mock.patch.object(runner.subprocess, "run", side_effect=OSError):
        rc, flag, _ = _post_fix(tmp_path, {}, live=True, pr=7)
    assert rc == 2
    assert os.path.exists(flag)


# ---------------------------------------------------------------------------
# Armed run whose Phase 7 fix loop pushes (backlog#2069)
# ---------------------------------------------------------------------------

def _armed_fix_fixture(monkeypatch, tmp_path, **extra):
    extra.setdefault("ci_fix_rewatch", [{"exit": 0, "failed": []}])
    return _armable_fixture(monkeypatch, tmp_path, **extra)


def test_armed_fix_push_disarms_once_then_rearms(monkeypatch, tmp_path):
    fx = _armed_fix_fixture(monkeypatch, tmp_path)
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert _acts(out).count("pr_disable_auto_merge") == 1
    _ends_armed_after_disarm(out)
    assert res.terminal.name == "SHIPPED_ARMED"


def test_armed_fix_push_red_ci_still_ends_armed(monkeypatch, tmp_path):
    fx = _armed_fix_fixture(
        monkeypatch, tmp_path,
        ci_fix_rewatch=[{"exit": 8, "failed": ["Tests and Analysis"]}])
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert _acts(out).count("pr_disable_auto_merge") == 1
    assert res.ci_outcome != "green"
    _ends_armed_after_disarm(out)


def test_armed_fix_loop_without_push_never_disarms(monkeypatch, tmp_path):
    fx = _armed_fix_fixture(monkeypatch, tmp_path)
    monkeypatch.setattr(
        runner, "_ci_fix_loop",
        lambda *a, **k: (k["sha"], ciwatch.CiOutcome(0, [], "stub: no push")))
    out = str(tmp_path / "out")
    res = _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert _acts(out).count("pr_disable_auto_merge") == 0
    assert _acts(out)[-1] == "pr_merge_auto"
    assert res.terminal.name == "SHIPPED_ARMED"


def test_armed_fix_push_disarm_precedes_push(monkeypatch, tmp_path):
    fx = _armed_fix_fixture(monkeypatch, tmp_path)
    out = str(tmp_path / "out")
    seen = []
    real_push = runner._push_with_gate_fix

    def spy(*a, **k):
        seen.append(_acts(out).count("pr_disable_auto_merge"))
        return real_push(*a, **k)

    monkeypatch.setattr(runner, "_push_with_gate_fix", spy)
    _drive(monkeypatch, out, fx, canned_extra={"ci-fix": ["edits made"]})
    assert seen, "the fix loop never reached a push"
    assert seen[-1] == 1


def test_held_fix_push_disarms_only_once(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, same_tree=False, meta_checks_post_rc_after_fix=0)
    assert res.rearm["outcome"] == "refused-tree-moved"
    assert _acts(out).count("pr_disable_auto_merge") == 1


def test_every_fix_loop_push_runs_before_push():
    lines = inspect.getsource(runner._ci_fix_loop).splitlines()
    pushes = [i for i, ln in enumerate(lines) if "_push_with_gate_fix(" in ln]
    assert len(pushes) >= 2
    for i in pushes:
        assert any("before_push()" in ln for ln in lines[max(0, i - 4):i]), lines[i]


# ---------------------------------------------------------------------------
# The re-arm follows the selected plan-fidelity verdict
# ---------------------------------------------------------------------------

def test_rearm_holds_on_not_ready_rereview(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0,
        fidelity_verdict_1="READY", fidelity_verdict_2="NOT READY")
    assert res.rearm["armed"] is False
    assert "pr_merge_auto" not in _acts(out)
    assert "plan-fidelity verdict NOT READY" in _audit(out)


def test_rearm_arms_on_ready_rereview_replacing_not_ready(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, meta_checks_post_rc_after_fix=0,
        fidelity_verdict_1="NOT READY", fidelity_verdict_2="READY")
    assert res.rearm["armed"] is True
    _ends_armed_after_disarm(out)
    assert "arm: ARMED PR" in _audit(out)

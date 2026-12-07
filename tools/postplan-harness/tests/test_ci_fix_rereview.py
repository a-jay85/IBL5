"""Phase 7 plan-fidelity re-review after the CI fix loop moved the tree.

`_rereview_fidelity_after_ci_fix` runs when the re-arm refused with `refused-tree-moved`.
These tests drive the live-shaped replay with a stubbed `fidelity.re_review`.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from test_rearm_after_ci_fix import _ends_armed_after_disarm, _scenario
from test_runner_replay import _actions, _audit

HEAD2 = "c1" * 20


def _moved(monkeypatch, tmp_path, **extra):
    return _scenario(monkeypatch, tmp_path, same_tree=False,
                     meta_checks_post_rc_after_fix=0, **extra)


def _stickies(out):
    return [a["body"] for a in _actions(out) if a["action"] == "pr_sticky_verdict"]


def test_ci_fix_rereview_verdict1_only_reposts_sticky_on_head(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    stickies = _stickies(out)
    assert res.rearm["outcome"] == "refused-tree-moved"
    assert res.rearm["fidelity_rereview"]["outcome"] == "re-reviewed"
    assert res.fidelity["verdict_2"] == "READY"
    assert res.fidelity["reviewed_tree_2"] == HEAD2
    assert len(stickies) == 2
    assert f"**Re-reviewed tree:** {HEAD2} (READY)" in stickies[-1]


def test_ci_fix_rereview_keeps_hold_advisory_and_ends_armed(monkeypatch, tmp_path):
    """The re-review never clears hold 16, and the hold no longer stops the arm:
    the run's final `_arm_open_pr` re-arms after the fix push disarmed it."""
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    assert res.arm.armed is False
    assert [c.number for c in res.arm.holds] == [16]
    _ends_armed_after_disarm(out)


def test_ci_fix_rereview_repins_existing_verdict2(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, fidelity_verdict_2="READY WITH NOTES",
        ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    assert len(fx["_rereview_calls"]) == 1
    assert res.fidelity["verdict_2"] == "READY"
    assert res.fidelity["reviewed_tree_2"] == HEAD2
    assert len(_stickies(out)) == 2


def test_ci_fix_rereview_indeterminate_leaves_sticky_stale(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(monkeypatch, tmp_path)
    assert len(fx["_rereview_calls"]) == 1
    assert res.fidelity["verdict_2"] is None
    assert res.rearm["fidelity_rereview"]["outcome"] == "indeterminate"
    assert len(_stickies(out)) == 1
    assert "phase7 re-review: indeterminate" in _audit(out)


def test_ci_fix_rereview_not_ready_never_posts_ready(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, ci_fix_rereview={"verdict": "NOT READY", "tree": HEAD2})
    last = _stickies(out)[-1]
    assert res.fidelity["verdict_2"] == "NOT READY"
    assert f"**Re-reviewed tree:** {HEAD2} (NOT READY)" in last
    assert f"{HEAD2} (READY)" not in last


def test_ci_fix_rereview_skips_when_verdict_tree_not_phase65_tree(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, fidelity_reviewed_tree="f" * 40,
        ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    assert len(fx["_rereview_calls"]) == 0
    assert res.rearm["fidelity_rereview"]["outcome"] == "skipped-tree-mismatch"
    assert len(_stickies(out)) == 1


def test_ci_fix_rereview_skips_when_verdict1_not_ready(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _moved(
        monkeypatch, tmp_path, fidelity_verdict_1="NOT READY",
        ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    assert len(fx["_rereview_calls"]) == 0
    assert res.rearm["fidelity_rereview"]["outcome"] == "skipped-verdict-not-passing"
    assert len(_stickies(out)) == 1


def test_ci_fix_rereview_skips_when_tree_unchanged(monkeypatch, tmp_path):
    res, out, fx, flag, _ = _scenario(
        monkeypatch, tmp_path, same_tree=True, meta_checks_post_rc_after_fix=1,
        ci_fix_rereview={"verdict": "READY", "tree": HEAD2})
    assert len(fx["_rereview_calls"]) == 0
    assert "fidelity_rereview" not in (res.rearm or {})

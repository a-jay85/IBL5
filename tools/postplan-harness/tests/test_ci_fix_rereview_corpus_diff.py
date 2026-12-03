"""The Phase 7 fidelity re-review must not change the sticky on runs where no ci-fix
commit moved the tree: each case runs once with the real helper and once with it stubbed
to master's no-op, and the posted sticky bodies must match byte for byte (the posted-at
stamp in the banner line aside)."""
from __future__ import annotations

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import runner
from test_rearm_after_ci_fix import _GREEN, _TREE, _drive, _held16_fixture, _run_held
from test_runner_replay import _actions

EXPECTED_STICKY_COUNTS = {"plain": 1, "same_red": 1, "same_rc0": 2, "same_rc1": 2}
_REREVIEW = {"verdict": "READY", "tree": "c1" * 20}
_STAMP = re.compile(r" — \d{4}-\d\d-\d\d \d\d:\d\d:\d\d \S+")
_RED = [{"exit": 8, "failed": ["Tests and Analysis"]}]


def _run_case(monkeypatch, root, case):
    root.mkdir()
    extra = {"ci_fix_rereview": _REREVIEW}
    if case == "plain":
        fx, _ = _held16_fixture(monkeypatch, root, **extra)
        out = str(root / "out")
        res = _drive(monkeypatch, out, fx)
    else:
        extra["ci_fix_rewatch"] = _RED if case == "same_red" else _GREEN
        extra["head_trees"] = [_TREE]
        if case == "same_rc0":
            extra["meta_checks_post_rc_after_fix"] = 0
        if case == "same_rc1":
            extra["meta_checks_post_rc_after_fix"] = 1
        fx, _ = _held16_fixture(monkeypatch, root, **extra)
        out = str(root / "out")
        res = _run_held(monkeypatch, out, fx, state_dir=str(root / "state"))
    bodies = [_STAMP.sub("", a["body"]) for a in _actions(out)
              if a["action"] == "pr_sticky_verdict"]
    return res, bodies


@pytest.mark.parametrize("case", sorted(EXPECTED_STICKY_COUNTS))
def test_ci_fix_rereview_corpus_sticky_byte_identical(monkeypatch, tmp_path, case):
    res_new, new = _run_case(monkeypatch, tmp_path / "new", case)
    monkeypatch.setattr(runner, "_rereview_fidelity_after_ci_fix", lambda *a, **k: False)
    res_old, old = _run_case(monkeypatch, tmp_path / "old", case)
    assert new == old
    assert res_new.rearm == res_old.rearm
    assert len(new) == EXPECTED_STICKY_COUNTS[case]

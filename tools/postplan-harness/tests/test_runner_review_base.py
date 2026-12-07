"""runner routes reviewer-facing diffs through LiveGit.review_base(); arming reads stay on master except the planned-landed filter, which also checks the review base."""
from __future__ import annotations

import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness.adapters import gitad
from harness.adapters.gitad import MASTER_REVIEW_BASE, ReviewBase
from test_review_cache_runner import _FakeGit, _plan, _section

# Replay runs reach fidelity's procedure lookup; see tests/conftest.py.
pytestmark = pytest.mark.usefixtures("stub_ambient_git_show")

SHA = "p" * 40
MASTER = "m" * 40


def _stacked_git(bases=None):
    bases = [] if bases is None else bases

    def changed_files(base="origin/master"):
        bases.append(base)
        return ["B.txt"] if base == SHA else ["A.txt", "B.txt"]

    return types.SimpleNamespace(
        review_base=lambda: ReviewBase(SHA, "parent"),
        diff_vs_base=lambda base="origin/master": "diff",
        changed_files=changed_files)


def test_review_base_logs_parent_line():
    logs = []
    runner._review_base(types.SimpleNamespace(review_base=lambda: ReviewBase(SHA, "parent")),
                        logs.append, "phase5.5")
    assert logs == [f"phase5.5: review base: parent parent@{SHA[:12]}"]


def test_review_base_logs_master_line():
    logs = []
    runner._review_base(types.SimpleNamespace(review_base=lambda: MASTER_REVIEW_BASE),
                        logs.append, "phase5.5")
    assert logs == ["phase5.5: review base: master"]


def test_landed_later_review_inputs_master_base_is_none():
    def boom(*a, **k):
        raise AssertionError("must not read git on the master base")

    git = types.SimpleNamespace(conformance_files=boom, diff_vs_base=boom)
    logs = []
    assert runner._landed_later_review_inputs(git, MASTER_REVIEW_BASE, logs.append) is None
    assert logs == []


def test_landed_later_review_inputs_stacked_reads_parent_ref():
    bases = []

    def files(base="origin/master"):
        bases.append(base)
        return ["child.py"]

    def diff(base="origin/master"):
        bases.append(base)
        return "<diff>"

    git = types.SimpleNamespace(conformance_files=files, diff_vs_base=diff)
    out = runner._landed_later_review_inputs(git, ReviewBase(SHA, "parent"), [].append)
    assert out == (["child.py"], "<diff>")
    assert bases == [SHA, SHA]


def test_landed_later_review_inputs_git_error_keeps_holds():
    def files(base="origin/master"):
        raise RuntimeError("boom")

    git = types.SimpleNamespace(conformance_files=files, diff_vs_base=lambda base="x": "")
    logs = []
    assert runner._landed_later_review_inputs(git, ReviewBase(SHA, "parent"), logs.append) == ((), "")
    assert len(logs) == 1 and "keeping planned-landed holds" in logs[0]



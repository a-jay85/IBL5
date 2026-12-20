"""A refused conflict resolution must remove the files the resolver created (backlog#2357).

Every test runs real git against a temp repo, never a run stub.
"""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.conflict import abort_and_restore
from harness.state import HarnessError


def _git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check).stdout


def _runner(repo):
    def run(*args, check=True):
        return _git(repo, *args, check=check)
    return run


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "wt"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / ".gitignore").write_text("*.log\n")
    (r / "a.txt").write_text("a\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    (r / "pre-existing.txt").write_text("keep\n")   # untracked before the run
    (r / "ignored.log").write_text("keep\n")        # ignored before the run
    return r


def _start_conflicting_merge(r):
    """Leave r mid-merge with MERGE_HEAD set and a.txt conflicted. Returns the pre SHA."""
    _git(r, "checkout", "-qb", "other")
    (r / "a.txt").write_text("other\n")
    _git(r, "commit", "-qam", "other")
    _git(r, "checkout", "-q", "main")
    (r / "a.txt").write_text("main\n")
    _git(r, "commit", "-qam", "main")
    pre = _git(r, "rev-parse", "HEAD").strip()
    _git(r, "merge", "other", check=False)
    return pre


def test_abort_without_baseline_keeps_new_untracked_file(repo):
    pre = _git(repo, "rev-parse", "HEAD").strip()
    (repo / "model-made.txt").write_text("new\n")

    with pytest.raises(HarnessError) as exc:
        abort_and_restore(_runner(repo), worktree=str(repo), pre_rebase_sha=pre,
                          reason="refused")

    assert exc.value.detail == "refused"
    assert (repo / "model-made.txt").exists()
    assert (repo / "pre-existing.txt").exists()
    assert (repo / "ignored.log").exists()

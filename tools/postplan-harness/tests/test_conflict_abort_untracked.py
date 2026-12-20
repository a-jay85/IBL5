"""A refused conflict resolution must remove the files the resolver created (backlog#2357).

Every test runs real git against a temp repo, never a run stub.
"""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.conflict import _untracked_now, abort_and_restore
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


def _abort_with_baseline(repo, pre, base):
    with pytest.raises(HarnessError) as exc:
        abort_and_restore(_runner(repo), worktree=str(repo), pre_rebase_sha=pre,
                          reason="refused", untracked_before=base)
    return exc.value.detail


def _write_model_files(repo):
    (repo / "model-made.txt").write_text("new\n")
    (repo / "new dir").mkdir()
    (repo / "new dir" / "model made.txt").write_text("new\n")


def test_abort_removes_untracked_files_created_after_baseline(repo):
    pre = _git(repo, "rev-parse", "HEAD").strip()
    base = _untracked_now(_runner(repo))
    _write_model_files(repo)

    assert _abort_with_baseline(repo, pre, base) == "refused"
    assert not (repo / "model-made.txt").exists()
    assert not (repo / "new dir" / "model made.txt").exists()


def test_abort_keeps_preexisting_untracked_file(repo):
    pre = _git(repo, "rev-parse", "HEAD").strip()
    base = _untracked_now(_runner(repo))
    _write_model_files(repo)

    _abort_with_baseline(repo, pre, base)

    assert (repo / "pre-existing.txt").read_text() == "keep\n"


def test_abort_keeps_ignored_file_created_after_baseline(repo):
    pre = _git(repo, "rev-parse", "HEAD").strip()
    base = _untracked_now(_runner(repo))
    (repo / "new.log").write_text("keep\n")

    _abort_with_baseline(repo, pre, base)

    assert (repo / "new.log").exists()
    assert (repo / "ignored.log").exists()


def test_abort_fails_loudly_when_new_file_cannot_be_removed(repo, monkeypatch):
    pre = _git(repo, "rev-parse", "HEAD").strip()
    base = _untracked_now(_runner(repo))
    (repo / "model-made.txt").write_text("new\n")

    def raising_fn(path, *args, **kwargs):
        raise PermissionError(path)

    monkeypatch.setattr(os, "remove", raising_fn)

    detail = _abort_with_baseline(repo, pre, base)

    assert detail.startswith("RESTORE-FAILED: new untracked files left after reset: ")
    assert "model-made.txt" in detail

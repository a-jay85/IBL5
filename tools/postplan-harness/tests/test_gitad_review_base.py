"""LiveGit.review_base(): the base a stacked PR's review-facing diff starts from."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.gitad import MASTER_REVIEW_BASE, LiveGit, ReviewBase
from harness.state import HarnessError

_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
_REAL_MERGE_TARGET = LiveGit.merge_target


def _sh(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                          text=True, env={**os.environ, **_ENV}).stdout.strip()


def _commit(repo, name, text):
    (repo / name).write_text(text)
    _sh(repo, "add", "-A")
    _sh(repo, "commit", "-m", f"add {name}")
    return _sh(repo, "rev-parse", "HEAD")


@pytest.fixture()
def stacked(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "master", str(repo)], check=True, capture_output=True)
    _sh(repo, "config", "user.email", "t@t")
    _sh(repo, "config", "user.name", "t")
    c0 = _commit(repo, "base.txt", "base\n")
    _sh(repo, "checkout", "-b", "parent")
    _commit(repo, "A.txt", "a\n")
    p = _commit(repo, "E.txt", "e\n")
    _sh(repo, "checkout", "-b", "child")
    c = _commit(repo, "B.txt", "b\n")
    _sh(repo, "checkout", "master")
    _commit(repo, "D.txt", "d\n")
    m = _commit(repo, "E.txt", "e\n")
    _sh(repo, "update-ref", "refs/remotes/origin/master", m)
    _sh(repo, "update-ref", "refs/remotes/origin/parent", p)
    _sh(repo, "config", "branch.child.iblBase", p)
    _sh(repo, "checkout", "child")
    monkeypatch.setattr(LiveGit, "merge_target", lambda self: "origin/parent")
    return LiveGit(str(repo)), repo, {"c0": c0, "P": p, "C": c, "M": m}


def test_master_diff_still_lists_parent_and_child_files(stacked):
    git, _, _ = stacked
    assert git.changed_files() == ["A.txt", "B.txt", "E.txt"]


def test_review_base_stacked_parent_resolves_parent_tip(stacked):
    git, _, shas = stacked
    rb = git.review_base()
    assert rb.ref == shas["P"]
    assert len(rb.ref) == 40
    assert rb.parent == "parent"


def test_review_base_review_diff_lists_only_child_files(stacked):
    git, _, _ = stacked
    rb = git.review_base()
    assert git.changed_files(rb.ref) == ["B.txt"]
    diff = git.diff_vs_base(rb.ref)
    assert "A.txt" not in diff
    assert "E.txt" not in diff


def test_review_base_rebased_parent_uses_recorded_tip(stacked):
    git, repo, shas = stacked
    _sh(repo, "checkout", "--detach", shas["M"])
    p2 = _commit(repo, "A.txt", "a\n")
    _sh(repo, "update-ref", "refs/remotes/origin/parent", p2)
    _sh(repo, "checkout", "child")
    rb = git.review_base()
    assert rb.ref == shas["P"]
    assert git.changed_files(rb.ref) == ["B.txt"]


def test_review_base_without_iblbase_uses_parent_merge_base(stacked):
    git, repo, shas = stacked
    _sh(repo, "config", "--unset", "branch.child.iblBase")
    assert git.review_base().ref == shas["P"]


def test_review_base_unstacked_branch_is_master(stacked, monkeypatch):
    git, _, _ = stacked
    monkeypatch.setattr(LiveGit, "merge_target", lambda self: "origin/master")
    assert git.review_base() == MASTER_REVIEW_BASE


def test_review_base_merge_target_error_is_master(stacked, monkeypatch):
    git, _, _ = stacked

    def boom(self):
        raise HarnessError("base-resolve", "boom")

    monkeypatch.setattr(LiveGit, "merge_target", boom)
    assert git.review_base() == MASTER_REVIEW_BASE


def test_review_base_squash_merged_parent_is_master(stacked):
    git, repo, _ = stacked
    _sh(repo, "checkout", "master")
    m2 = _commit(repo, "A.txt", "a\n")
    _sh(repo, "update-ref", "refs/remotes/origin/master", m2)
    _sh(repo, "checkout", "child")
    assert git.review_base() == MASTER_REVIEW_BASE


def test_review_base_missing_parent_ref_is_master(stacked):
    git, repo, _ = stacked
    _sh(repo, "update-ref", "-d", "refs/remotes/origin/parent")
    assert git.review_base() == MASTER_REVIEW_BASE


def test_review_base_parent_contains_head_is_master(stacked):
    git, repo, shas = stacked
    _sh(repo, "update-ref", "refs/remotes/origin/parent", shas["C"])
    assert git.review_base() == MASTER_REVIEW_BASE


def test_review_base_describe_forms():
    assert MASTER_REVIEW_BASE.describe() == "master"
    assert ReviewBase("a" * 40, "parent").describe() == f"parent parent@{'a' * 12}"


def _dirty_at_parent_tip(repo, shas):
    _sh(repo, "checkout", "-B", "child", shas["P"])
    (repo / "child.txt").write_text("child\n")
    _sh(repo, "add", "-A")


def test_copy_base_dirty_head_at_parent_tip_uses_parent(stacked):
    git, repo, shas = stacked
    _dirty_at_parent_tip(repo, shas)
    rb = git.copy_base()
    assert rb != MASTER_REVIEW_BASE
    assert rb.ref == shas["P"]
    child = git.diff_vs_base(rb.ref)
    assert "child.txt" in child
    assert "A.txt" not in child
    assert "A.txt" in git.diff_vs_base(), "the master diff still carries the parent's file"


def test_review_base_dirty_head_at_parent_tip_stays_master(stacked):
    git, repo, shas = stacked
    _dirty_at_parent_tip(repo, shas)
    assert git.review_base() == MASTER_REVIEW_BASE


def test_copy_base_landed_parent_uses_parent_tip(stacked):
    git, repo, shas = stacked
    # squash-land the parent: its files reach master byte for byte, without its commits
    _sh(repo, "checkout", "master")
    _commit(repo, "A.txt", "a\n")
    _sh(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    _sh(repo, "checkout", "child")
    assert git.review_base() == MASTER_REVIEW_BASE
    rb = git.copy_base()
    assert rb.ref == _sh(repo, "merge-base", "HEAD", shas["P"])
    assert rb.parent == "parent"


def _record(repo, shas, parent="parent", tip="P"):
    """What bin/wt-new writes: the parent NAME and the parent tip SHA."""
    _sh(repo, "config", "branch.child.iblBase", parent)
    _sh(repo, "config", "branch.child.iblBaseTip", shas[tip])


def _drop_parent_ref(repo):
    _sh(repo, "update-ref", "-d", "refs/remotes/origin/parent")


def _target_master(monkeypatch):
    monkeypatch.setattr(LiveGit, "merge_target", lambda self: "origin/master")


def test_copy_base_parent_ref_gone_uses_recorded_tip(stacked):
    git, repo, shas = stacked
    _record(repo, shas)
    _drop_parent_ref(repo)
    rb = git.copy_base()
    assert rb == ReviewBase(shas["P"], "parent")
    assert git.changed_files(rb.ref) == ["B.txt"]


def test_copy_base_legacy_sha_record_is_labelled(stacked):
    git, repo, shas = stacked   # the fixture records iblBase as the SHA itself
    _drop_parent_ref(repo)
    assert git.copy_base() == ReviewBase(shas["P"], "recorded-tip")


def test_copy_base_retargeted_to_master_uses_recorded_tip(stacked, monkeypatch):
    git, repo, shas = stacked
    _record(repo, shas)
    _target_master(monkeypatch)
    assert git.copy_base() == ReviewBase(shas["P"], "parent")


@pytest.mark.parametrize("kind", ["base-resolve", "remote-unreachable"])
def test_copy_base_resolver_error_uses_recorded_tip(stacked, monkeypatch, kind):
    git, repo, shas = stacked
    _record(repo, shas)

    def boom(self):
        raise HarnessError(kind, "x")

    monkeypatch.setattr(LiveGit, "merge_target", boom)
    assert git.copy_base() == ReviewBase(shas["P"], "parent")


def test_copy_base_real_resolver_deleted_parent_uses_recorded_tip(stacked, tmp_path, monkeypatch):
    """No stub: a real origin without the parent branch, resolved by branch-base.sh."""
    git, repo, shas = stacked
    _record(repo, shas)
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    _sh(repo, "remote", "add", "origin", str(bare))
    _sh(repo, "push", "origin", "master", "child")
    _drop_parent_ref(repo)
    monkeypatch.setenv("BRANCH_BASE_OFFLINE", "1")   # skip the gh layer
    monkeypatch.setattr(LiveGit, "merge_target", _REAL_MERGE_TARGET)
    with pytest.raises(HarnessError):
        git.merge_target()
    assert git.copy_base() == ReviewBase(shas["P"], "parent")


def test_copy_base_rewritten_parent_uses_recorded_tip(stacked):
    """The parent was rebased and no local parent ref is left: only the record knows P."""
    git, repo, shas = stacked
    _record(repo, shas)
    _sh(repo, "checkout", "--detach", shas["M"])
    p2 = _commit(repo, "A.txt", "a2\n")
    _sh(repo, "update-ref", "refs/remotes/origin/parent", p2)
    _sh(repo, "checkout", "child")
    _sh(repo, "branch", "-D", "parent")
    assert git.copy_base() == ReviewBase(shas["P"], "parent")


def test_copy_base_amended_parent_tip_uses_recorded_tip(stacked):
    """The parent amends only its last commit before the child is restacked. The
    resolver then answers the commit below it, which still lists the parent's E.txt."""
    git, repo, shas = stacked
    _record(repo, shas)
    _sh(repo, "checkout", "parent")
    (repo / "E.txt").write_text("e2\n")
    _sh(repo, "commit", "-a", "--amend", "-m", "add E.txt, amended")
    _sh(repo, "update-ref", "refs/remotes/origin/parent", "HEAD")
    _sh(repo, "checkout", "child")
    assert git.review_base().ref == _sh(repo, "rev-parse", f"{shas['P']}~1")
    rb = git.copy_base()
    assert rb == ReviewBase(shas["P"], "parent")
    assert git.changed_files(rb.ref) == ["B.txt"]


def test_copy_base_stale_record_below_resolver_base_keeps_resolver(stacked):
    """A record older than the resolver's base must not widen the writer's diff."""
    git, repo, shas = stacked
    _record(repo, shas)
    _sh(repo, "config", "branch.child.iblBaseTip", _sh(repo, "rev-parse", f"{shas['P']}~1"))
    assert git.copy_base().ref == shas["P"]


@pytest.mark.parametrize("parent", [None, "master"])
def test_copy_base_unstacked_ignores_stale_tip(stacked, monkeypatch, parent):
    git, repo, shas = stacked
    _record(repo, shas, parent=parent or "x")
    if parent is None:
        _sh(repo, "config", "--unset", "branch.child.iblBase")
    _target_master(monkeypatch)
    assert git.copy_base() == MASTER_REVIEW_BASE


def test_copy_base_no_recorded_tip_is_master(stacked):
    """A local parent branch still exists; it is not a record and must not be used."""
    git, repo, shas = stacked
    _sh(repo, "config", "branch.child.iblBase", "parent")
    _drop_parent_ref(repo)
    assert _sh(repo, "rev-parse", "parent") == shas["P"]
    assert git.copy_base() == MASTER_REVIEW_BASE


def test_copy_base_tip_outside_branch_is_master(stacked, monkeypatch):
    git, repo, shas = stacked
    _record(repo, shas, tip="M")
    _target_master(monkeypatch)
    assert git.copy_base() == MASTER_REVIEW_BASE


def test_copy_base_tip_at_master_fork_is_master(stacked, monkeypatch):
    git, repo, shas = stacked
    _record(repo, shas, tip="c0")
    _target_master(monkeypatch)
    assert git.copy_base() == MASTER_REVIEW_BASE


def test_copy_base_tip_behind_merged_master_is_master(stacked, monkeypatch):
    """After master is merged in, P..HEAD would list master's own files."""
    git, repo, shas = stacked
    _record(repo, shas)
    _target_master(monkeypatch)
    _sh(repo, "merge", "--no-edit", "origin/master")
    assert "D.txt" in _sh(repo, "diff", "--name-only", shas["P"], "HEAD").splitlines()
    assert git.copy_base() == MASTER_REVIEW_BASE


def test_review_base_ignores_recorded_tip(stacked, monkeypatch):
    git, repo, shas = stacked
    _record(repo, shas)
    _drop_parent_ref(repo)
    assert git.copy_base() != MASTER_REVIEW_BASE
    assert git.review_base() == MASTER_REVIEW_BASE
    _target_master(monkeypatch)
    assert git.review_base() == MASTER_REVIEW_BASE

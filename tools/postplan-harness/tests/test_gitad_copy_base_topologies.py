"""LiveGit.copy_base() over real stacked-branch topologies (backlog#2747)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness.adapters.gitad import MASTER_REVIEW_BASE, LiveGit
from harness.state import HarnessError

_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
TRACKING = "refs/remotes/origin/parent"


class Stack:
    """A clone and a bare origin. Every push and fetch is real, so the reflogs are too."""

    def __init__(self, root):
        self.root, self.repo = root, root / "repo"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(root / "origin.git")], check=True)
        subprocess.run(["git", "init", "-q", "-b", "master", str(self.repo)], check=True)
        self.git("remote", "add", "origin", str(root / "origin.git"))
        self.git("config", "core.logAllRefUpdates", "true")
        self.commit("base.txt")
        self.git("push", "-q", "origin", "master")
        self.git("checkout", "-q", "-b", "parent")
        self.commit("A.txt")

    def git(self, *a, cwd=None):
        return subprocess.run(["git", "-C", str(cwd or self.repo), *a], check=True, capture_output=True,
                              text=True, env={**os.environ, **_ENV}).stdout.strip()

    def commit(self, *names, cwd=None):
        for n in names:
            (Path(cwd or self.repo) / n).write_text(f"{n}\n")
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-q", "-m", f"add {' '.join(names)}", cwd=cwd)

    def push(self):
        self.git("push", "-q", "--force", "origin", "parent")

    def child(self):
        self.git("checkout", "-q", "-b", "child", "parent")
        self.git("config", "branch.child.iblBase", "parent")
        self.git("config", "branch.child.iblBaseTip", self.git("rev-parse", "HEAD"))
        self.commit("B.txt")
        self.git("checkout", "-q", "master")
        self.commit("D.txt")
        self.git("push", "-q", "origin", "master")
        self.git("checkout", "-q", "parent")

    def published(self):
        """Parent [A, E] on origin, child [B] on top."""
        self.commit("E.txt")
        self.push()
        self.child()
        return self

    def unpushed(self):
        """Origin holds A. The local parent holds [A, E]. Child [B] on top."""
        self.push()
        self.commit("E.txt")
        self.child()
        return self

    def drop(self, n=1):
        self.git("reset", "-q", "--hard", f"HEAD~{n}")

    def drop_elsewhere(self, fetch=True):
        """Another clone force-pushes the drop. The local parent still holds E."""
        other = self.root / "other"
        subprocess.run(["git", "clone", "-q", "-b", "parent", str(self.root / "origin.git"), str(other)], check=True)
        self.git("reset", "-q", "--hard", "HEAD~1", cwd=other)
        self.git("push", "-q", "--force", "origin", "parent", cwd=other)
        if fetch:
            self.git("fetch", "-q", "origin")

    def amend(self):
        (self.repo / "E.txt").write_text("e2\n")
        self.git("commit", "-q", "-a", "--amend", "-m", "add E.txt, amended")

    def no_reflog(self):
        self.git("config", "core.logAllRefUpdates", "false")
        self.git("reflog", "expire", "--expire=all", TRACKING)
        (self.repo / ".git" / "logs" / TRACKING).unlink(missing_ok=True)


def pushed_parent(s): s.published()
def parent_advanced(s): s.published(); s.commit("F.txt"); s.push()
def parent_reverts(s): s.published(); s.git("revert", "--no-edit", "HEAD"); s.push()
def amended(s): s.published(); s.amend(); s.push()
def amended_no_local_parent(s): amended(s); s.git("checkout", "-q", "child"); s.git("branch", "-D", "parent")
def rewritten(s): s.published(); s.git("rebase", "-q", "master"); s.push()
def rewritten_no_local_parent(s): rewritten(s); s.git("checkout", "-q", "child"); s.git("branch", "-D", "parent")
def amended_mode_only(s): s.published(); s.git("update-index", "--chmod=+x", "E.txt"); s.git("commit", "-q", "--amend", "--no-edit"); s.git("reset", "-q", "--hard"); s.push()
def unpushed_at_tip(s): s.unpushed()
def unpushed_advanced(s): s.unpushed(); s.commit("F.txt")
def unpushed_amended(s): s.unpushed(); s.amend()
def unpushed_advanced_no_reflog(s): unpushed_advanced(s); s.no_reflog()
def parent_ref_gone(s): s.published(); s.git("push", "-q", "origin", "--delete", "parent")


def landed_parent(s):
    s.published()
    s.git("checkout", "-q", "master")
    s.git("merge", "-q", "--squash", "parent")
    s.git("commit", "-q", "-m", "parent (#1)")
    s.git("push", "-q", "origin", "master")


def unstacked(s):
    s.git("checkout", "-q", "-b", "child", "master")
    s.commit("B.txt")


def dropped(s): s.published(); s.drop(); s.push()
def dropped_no_reflog(s): dropped(s); s.no_reflog()
def dropped_elsewhere(s): s.published(); s.drop_elsewhere()


def dropped_elsewhere_first_reflog_entry(s):
    s.published()
    s.git("reflog", "expire", "--expire=all", TRACKING)
    s.drop_elsewhere()


def dropped_then_new_commit(s): s.published(); s.drop(); s.commit("F.txt"); s.push()
def dropped_to_master_fork(s): s.published(); s.drop(2); s.push()
def dropped_after_later_push(s): s.unpushed(); s.commit("F.txt"); s.push(); s.git("branch", "keep"); s.drop(2); s.push(); s.git("reset", "-q", "--hard", "keep")
def dropped_unpushed_locally(s): s.unpushed(); s.drop()


def dropped_middle_commit(s):
    s.commit("E.txt"); s.commit("G.txt"); s.push(); s.child()
    s.git("rebase", "-q", "--onto", "HEAD~2", "HEAD~1"); s.push()


def dropped_then_new_commit_unpushed(s):
    """Origin has the drop but not yet F, so HEAD still holds origin/parent."""
    dropped(s); s.commit("F.txt")


def dropped_middle_commit_unpushed(s):
    """Origin went back to A. The rebuilt G is still only in the local parent."""
    s.commit("E.txt"); s.commit("G.txt"); s.push(); s.child()
    s.git("rebase", "-q", "--onto", "HEAD~2", "HEAD~1")
    s.git("push", "-q", "--force", "origin", "HEAD~1:parent")


def unpushed_above_dropped(s):
    """The parent pushed E but not G. Another clone then dropped E on origin."""
    s.commit("E.txt"); s.push(); s.commit("G.txt"); s.child(); s.drop_elsewhere()


def unpushed_above_amended(s):
    """The parent pushed E but not G. Another clone then amended E on origin."""
    s.commit("E.txt"); s.push(); s.commit("G.txt"); s.child()
    s.git("checkout", "-q", "-b", "scratch", "HEAD~1")
    s.amend()
    s.git("push", "-q", "--force", "origin", "scratch:parent")
    s.git("checkout", "-q", "parent")


def unpushed_above_amended_record_moved(s):
    """As above, after a run that moved the record below both parent commits."""
    unpushed_above_amended(s)
    s.git("config", "branch.child.iblBaseTip", s.git("rev-parse", "HEAD~2"))


def unpushed_above_pushed(s):
    """The parent pushed E but not G, and dropped nothing."""
    s.commit("E.txt"); s.push(); s.commit("G.txt"); s.child()


def restacked_then_parent_moved(s):
    """A run after the drop left E in the branch and moved the record to origin/parent.
    The parent then pushed F from the other clone."""
    dropped_elsewhere(s)
    s.git("config", "branch.child.iblBaseTip", s.git("rev-parse", TRACKING))
    other = s.root / "other"
    s.commit("F.txt", cwd=other)
    s.git("push", "-q", "origin", "parent", cwd=other)
    s.git("fetch", "-q", "origin")


def amended_file_removed(s):
    s.commit("E.txt", "X.txt"); s.push(); s.child()
    s.git("rm", "-q", "X.txt"); s.git("commit", "-q", "--amend", "--no-edit"); s.push()


KEPT = {f.__name__: (f, ["B.txt"]) for f in (
    pushed_parent, parent_advanced, parent_reverts, amended, amended_no_local_parent, amended_mode_only,
    rewritten,
    rewritten_no_local_parent, unpushed_at_tip, unpushed_advanced, unpushed_amended,
    unpushed_advanced_no_reflog, parent_ref_gone, landed_parent, unstacked,
    unpushed_above_pushed, unpushed_above_amended, unpushed_above_amended_record_moved,
    # HEAD does not hold origin/parent: the restack replays only B
    dropped_then_new_commit, dropped_middle_commit, amended_file_removed)}
DROPPED = {f.__name__: (f, files) for f, files in (
    (dropped, ["B.txt", "E.txt"]),
    (dropped_no_reflog, ["B.txt", "E.txt"]),
    (dropped_elsewhere, ["B.txt", "E.txt"]),
    (dropped_elsewhere_first_reflog_entry, ["B.txt", "E.txt"]),
    (dropped_to_master_fork, ["A.txt", "B.txt", "E.txt"]),
    (dropped_after_later_push, ["B.txt", "E.txt"]),
    (dropped_unpushed_locally, ["B.txt", "E.txt"]),
    (dropped_then_new_commit_unpushed, ["B.txt", "E.txt"]),
    (dropped_middle_commit_unpushed, ["B.txt", "E.txt", "G.txt"]),
    (unpushed_above_dropped, ["B.txt", "E.txt", "G.txt"]),
    (restacked_then_parent_moved, ["B.txt", "E.txt"]))}


def child_git(root, build):
    s = Stack(root)
    build(s)
    s.git("checkout", "-q", "child")
    return LiveGit(str(s.repo))


def writer_files(root, build):
    git = child_git(root, build)
    return git.changed_files(git.copy_base().ref)


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("BRANCH_BASE_OFFLINE", "1")   # skip the gh layer


@pytest.mark.parametrize("case", KEPT)
def test_topology_kept(tmp_path, case):
    build, want = KEPT[case]
    assert writer_files(tmp_path, build) == want


@pytest.mark.parametrize("case", DROPPED)
def test_topology_dropped(tmp_path, case):
    build, want = DROPPED[case]
    assert writer_files(tmp_path, build) == want


@pytest.mark.parametrize("case", DROPPED)
def test_review_base_covers_a_dropped_commit(tmp_path, case):
    """The review must see every file that merges with the PR."""
    build, want = DROPPED[case]
    git = child_git(tmp_path, build)
    assert set(want) <= set(git.changed_files(git.review_base().ref))


def test_second_run_lists_what_the_restack_replays(tmp_path, monkeypatch):
    """Two real runs. The first restack moves the record down to origin/parent."""
    for key, value in _ENV.items():  # a CI runner has no git identity for the rebase
        monkeypatch.setenv(key, value)
    s = Stack(tmp_path)
    dropped_elsewhere(s)
    s.git("checkout", "-q", "child")
    git = LiveGit(str(s.repo))
    git.rebase_onto("origin/parent")
    other = tmp_path / "other"
    s.commit("F.txt", cwd=other)
    s.git("push", "-q", "origin", "parent", cwd=other)
    s.git("fetch", "-q", "origin")
    copied = git.changed_files(git.copy_base().ref)
    git.rebase_onto("origin/parent")
    assert copied == git.changed_files("origin/parent") == ["B.txt", "E.txt"]


def test_review_base_moves_to_origin_parent_for_a_stale_local_parent(tmp_path):
    git = child_git(tmp_path, dropped_elsewhere)
    base = git.review_base()
    assert base.parent == "parent"
    assert git.changed_files(base.ref) == ["B.txt", "E.txt"]


def test_review_base_dropped_check_error_answers_master(tmp_path, monkeypatch):
    git = child_git(tmp_path, dropped_elsewhere)

    def boom(self, tip, ref):
        raise HarnessError("git", "boom")

    monkeypatch.setattr(LiveGit, "_holds_changes", boom)
    assert git.review_base() == MASTER_REVIEW_BASE


def test_dropped_with_an_older_sha_record_uses_the_resolved_parent(tmp_path, monkeypatch):
    """An old-style iblBase holds a SHA. Here it is older than iblBaseTip, so it names no
    branch. Only GitHub knows the parent then, and the stub gives that answer."""
    monkeypatch.setattr(LiveGit, "merge_target", lambda self: "origin/parent")

    def legacy(s):
        dropped(s)
        s.git("config", "branch.child.iblBase", s.git("rev-parse", "child~2"))

    build, want = DROPPED["dropped"]
    assert build is dropped
    assert writer_files(tmp_path, legacy) == want


def dropped_then_landed(s):
    """The parent drops E, lands on master, and its branch is deleted elsewhere. The local
    origin/parent ref is stale."""
    dropped(s)
    s.git("push", "-q", "origin", "--delete", "parent", cwd=_clone(s))
    s.git("checkout", "-q", "master")
    s.git("merge", "-q", "--squash", "parent")
    s.git("commit", "-q", "-m", "parent (#1)")
    s.git("push", "-q", "origin", "master")


def _clone(s):
    other = s.root / "other"
    subprocess.run(["git", "clone", "-q", str(s.root / "origin.git"), str(other)], check=True)
    return other


def test_stale_ref_of_a_deleted_parent_is_not_the_base(tmp_path):
    git = child_git(tmp_path, dropped_then_landed)
    assert git._run("rev-parse", "--verify", TRACKING).strip()   # the stale ref is there
    assert git.changed_files(git.copy_base().ref) == ["B.txt"]


def test_retargeted_pr_does_not_use_the_stale_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(LiveGit, "merge_target", lambda self: "origin/master")
    assert writer_files(tmp_path, dropped_then_landed) == ["B.txt"]


def test_dropped_to_master_fork_answers_master(tmp_path):
    assert child_git(tmp_path, dropped_to_master_fork).copy_base() == MASTER_REVIEW_BASE


def test_dropped_master_merge_still_uses_the_parent(tmp_path):
    """The parent merged master, the child was cut from that merge, and the parent then
    dropped the merge. The parent still has A.txt, so the diff must leave it out."""
    def build(s):
        s.push()
        s.git("checkout", "-q", "master")
        s.commit("M.txt")
        s.git("push", "-q", "origin", "master")
        s.git("checkout", "-q", "parent")
        s.git("merge", "-q", "--no-ff", "--no-edit", "master")
        s.push()
        s.child()
        s.drop()
        s.push()

    git = child_git(tmp_path, build)
    base = git.copy_base()
    assert base.parent == "parent"
    assert git.changed_files(base.ref) == ["B.txt", "M.txt"]


def test_rebased_parent_that_dropped_a_later_edit_does_not_hold_it(tmp_path):
    """The parent keeps A.txt, so the file names alone look unchanged."""
    def build(s):
        (s.repo / "A.txt").write_text("edited\n")
        s.git("commit", "-q", "-a", "-m", "edit A.txt")
        s.push()
        s.child()
        s.drop()
        s.git("rebase", "-q", "master")
        s.push()

    git = child_git(tmp_path, build)
    recorded = git._run("config", "--get", "branch.child.iblBaseTip").strip()
    assert not git._holds_changes("origin/parent", recorded)
    assert git.changed_files(git.copy_base().ref) == ["B.txt"]  # the restack drops the edit


def test_amended_file_removed_does_not_hold_it(tmp_path):
    """The amend keeps E.txt and drops X.txt. One shared file is not enough."""
    git = child_git(tmp_path, amended_file_removed)
    recorded = git._run("config", "--get", "branch.child.iblBaseTip").strip()
    assert not git._holds_changes("origin/parent", recorded)


def test_ownership_check_error_keeps_recorded_tip(tmp_path, monkeypatch):
    def boom(self, tip, ref):
        raise HarnessError("git", "x")

    monkeypatch.setattr(LiveGit, "_holds_changes", boom)
    git = child_git(tmp_path, dropped)
    assert git.changed_files(git.copy_base().ref) == ["B.txt"]


if __name__ == "__main__":   # prints the case table for the before/after corpus diff
    os.environ["BRANCH_BASE_OFFLINE"] = "1"
    for name, (fn, _) in {**KEPT, **DROPPED}.items():
        with tempfile.TemporaryDirectory() as d:
            print(f"{name}: {' '.join(writer_files(Path(d), fn))}")


def phase2_writer(root, build, push_remote="origin"):
    """The writer's files and the log, by way of the Phase 2 step a live run takes."""
    s = Stack(root)
    build(s)
    s.git("checkout", "-q", "child")
    git, lines = LiveGit(str(s.repo), push_remote=push_remote), []
    diff, files = git.diff_vs_base(), git.changed_files()
    _rb, _cls, got, _diff = runner._copy_inputs(git, None, files, diff, lines.append)
    return got, lines


def dropped_elsewhere_not_fetched(s): s.published(); s.drop_elsewhere(fetch=False)


def test_phase2_fetches_a_parent_that_moved_elsewhere(tmp_path):
    """origin/parent is stale until the run fetches it; the writer must still see E."""
    got, lines = phase2_writer(tmp_path, dropped_elsewhere_not_fetched)
    assert got == ["B.txt", "E.txt"], lines


def test_phase2_does_not_fetch_when_the_run_may_not_push(tmp_path):
    got, _ = phase2_writer(tmp_path, dropped_elsewhere_not_fetched, push_remote=None)
    assert got == ["B.txt"]


def test_phase2_parent_fetch_failure_keeps_the_local_answer(tmp_path, monkeypatch):
    def refuse(self, base="origin/master"):
        raise HarnessError("git", f"cannot fetch {base}")
    monkeypatch.setattr(LiveGit, "fetch_base", refuse)
    got, lines = phase2_writer(tmp_path, pushed_parent)
    assert got == ["B.txt"]
    assert any("parent refresh failed" in ln for ln in lines), lines


def test_phase2_unstacked_branch_fetches_nothing(tmp_path, monkeypatch):
    fetched = []
    monkeypatch.setattr(LiveGit, "fetch_base", lambda self, base="origin/master": fetched.append(base))
    phase2_writer(tmp_path, unstacked)
    assert fetched == []

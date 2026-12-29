"""LiveGit.push() must not erase remote commits this branch never held (backlog#2685).

Every case runs real git in tmp_path. SCENARIOS is the corpus: each row builds a
worktree that is ready to push and names the verdict before and after the guard.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import secret_scan
from harness.adapters.gitad import LiveGit, is_stale_lease
from harness.state import HarnessError


def _sh(cwd, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], check=check,
                          capture_output=True, text=True)


def _out(cwd, *args: str) -> str:
    return _sh(cwd, *args).stdout.strip()


class Fx:
    """A bare origin, a main clone, a linked worktree on `feat`, and an outside writer."""

    def __init__(self, root):
        self.origin = root / "origin.git"
        self.main = root / "main"
        self.wt = root / "wt"
        self.other = root / "other"
        hooks = root / "no-hooks"
        hooks.mkdir()
        _sh(root, "init", "--bare", "-b", "master", str(self.origin))
        _sh(root, "clone", str(self.origin), str(self.main))
        self._configure(self.main, hooks)
        _sh(self.main, "checkout", "-B", "master")
        for name in ("a", "b", "c"):
            body = "".join(f"{name}{i}\n" for i in range(1, 13))
            (self.main / f"{name}.txt").write_text(body)
        # the push scan reads it at HEAD
        shutil.copy(secret_scan.DEFAULT_CONFIG, self.main / ".gitleaks.toml")
        self.commit(self.main, "base")
        _sh(self.main, "push", "-u", "origin", "master")
        _sh(self.main, "worktree", "add", "-b", "feat", str(self.wt))
        self.edit(self.wt, "a.txt", 2, "a2 from P")
        self.commit(self.wt, "feat: P")
        _sh(self.wt, "push", "-u", "origin", "feat")
        _sh(root, "clone", str(self.origin), str(self.other))
        self._configure(self.other, hooks)

    @staticmethod
    def _configure(repo, hooks):
        for key, value in (("user.name", "t"), ("user.email", "t@t"),
                           ("commit.gpgsign", "false"), ("rerere.enabled", "false"),
                           ("core.hooksPath", str(hooks))):
            _sh(repo, "config", key, value)

    @staticmethod
    def edit(repo, name: str, line: int, text: str) -> None:
        path = repo / name
        lines = path.read_text().splitlines()
        lines[line - 1] = text
        path.write_text("\n".join(lines) + "\n")

    @staticmethod
    def commit(repo, subject: str) -> None:
        _sh(repo, "add", "-A")
        _sh(repo, "commit", "-m", subject)

    def edit_commit(self, repo, name: str, line: int, text: str, subject: str) -> None:
        self.edit(repo, name, line, text)
        self.commit(repo, subject)

    def other_on(self, branch: str) -> None:
        """Put the outside writer on the current remote tip of `branch`."""
        _sh(self.other, "fetch", "origin")
        _sh(self.other, "checkout", "-B", branch, f"origin/{branch}")

    def other_moves_master(self, name: str = "c.txt", line: int = 3,
                           text: str = "c3 on master") -> None:
        self.other_on("master")
        self.edit_commit(self.other, name, line, text, "master moved")
        _sh(self.other, "push", "origin", "master")

    def other_pushes_child(self, name: str = "a.txt", line: int = 10) -> list[str]:
        self.other_on("feat")
        self.edit_commit(self.other, name, line, "from the child", "child: C")
        _sh(self.other, "push", "origin", "feat")
        return ["child: C"]

    def fetch(self) -> None:
        _sh(self.wt, "fetch", "origin")

    def remote_tip(self) -> str:
        return _out(self.origin, "rev-parse", "refs/heads/feat")

    def remote_subjects(self) -> list[str]:
        return _out(self.origin, "log", "--format=%s", "refs/heads/feat").splitlines()

    def head(self) -> str:
        return _out(self.wt, "rev-parse", "HEAD")

    def git(self) -> LiveGit:
        return LiveGit(str(self.wt), push_remote="origin")


@pytest.fixture
def fx(tmp_path, monkeypatch):
    # No developer or CI git config may change a verdict.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_EDITOR", "true")
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(var, raising=False)
    return Fx(tmp_path)


# --- scenario builders: leave fx.wt ready to push, return the outside subjects ---

def _already_pushed(fx: Fx) -> list[str]:
    return []


def _ff_commit(fx: Fx) -> list[str]:
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return []


def _amend(fx: Fx) -> list[str]:
    fx.edit(fx.wt, "a.txt", 2, "a2 amended")
    _sh(fx.wt, "commit", "-a", "--amend", "--no-edit")
    return []


def _clean_rebase(fx: Fx) -> list[str]:
    fx.other_moves_master()
    fx.fetch()
    _sh(fx.wt, "rebase", "origin/master")
    return []


def _conflict_rebase(fx: Fx) -> list[str]:
    fx.other_moves_master("a.txt", 2, "a2 on master")
    fx.fetch()
    stopped = _sh(fx.wt, "rebase", "origin/master", check=False)
    assert stopped.returncode != 0, "the rebase was meant to conflict"
    # Overwrite the whole file, which drops the conflict markers.
    body ="".join(f"a{i}\n" for i in range(1, 13)).replace("a2\n", "a2 resolved\n")
    (fx.wt / "a.txt").write_text(body)
    _sh(fx.wt, "add", "a.txt")
    _sh(fx.wt, "rebase", "--continue")
    return []


def _local_squash(fx: Fx) -> list[str]:
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 one", "feat: one")
    fx.edit_commit(fx.wt, "b.txt", 8, "b8 two", "feat: two")
    _sh(fx.wt, "push", "origin", "feat")
    _sh(fx.wt, "reset", "--soft", "HEAD~2")
    _sh(fx.wt, "commit", "-m", "feat: squashed")
    return []


def _stack_on_parent(fx: Fx, ib_base: str = "parent") -> None:
    """Re-seat `feat` on a pushed `parent` branch and record it as iblBase."""
    _sh(fx.wt, "checkout", "-b", "parent", "origin/master")
    fx.edit_commit(fx.wt, "b.txt", 6, "b6 parent", "parent: Q")
    _sh(fx.wt, "push", "-u", "origin", "parent")
    _sh(fx.wt, "checkout", "feat")
    _sh(fx.wt, "reset", "--hard", "parent")
    fx.edit_commit(fx.wt, "a.txt", 2, "a2 from P", "feat: P")
    _sh(fx.wt, "push", "--force", "origin", "feat")
    _sh(fx.wt, "config", "branch.feat.iblBase", ib_base)


def _stacked_rebase(fx: Fx) -> list[str]:
    _stack_on_parent(fx)
    # Squash-merge of the parent with a changed patch.
    fx.other_moves_master("b.txt", 6, "b6 parent, reviewed")
    fx.fetch()
    _sh(fx.wt, "rebase", "--onto", "origin/master", "parent")
    return []


def _update_branch_merge(fx: Fx) -> list[str]:
    fx.other_moves_master()
    fx.other_on("feat")
    _sh(fx.other, "merge", "--no-ff", "-m", "Merge master into feat", "origin/master")
    _sh(fx.other, "push", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return []


def _stacked_parent_update_merge(fx: Fx) -> list[str]:
    _stack_on_parent(fx)
    fx.other_on("parent")
    fx.edit_commit(fx.other, "c.txt", 9, "c9 parent", "parent: R")
    _sh(fx.other, "push", "origin", "parent")
    _sh(fx.other, "checkout", "-B", "feat", "origin/feat")
    _sh(fx.other, "merge", "--no-ff", "-m", "Merge parent into feat", "parent")
    _sh(fx.other, "push", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 11, "b11 local", "feat: more")
    return []


def _remote_rewrite(fx: Fx) -> list[str]:
    fx.other_moves_master()
    fx.other_on("feat")
    _sh(fx.other, "rebase", "origin/master")
    _sh(fx.other, "push", "--force", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return []


def _remote_same_tree(fx: Fx) -> list[str]:
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 one", "feat: one")
    fx.edit_commit(fx.wt, "b.txt", 8, "b8 two", "feat: two")
    _sh(fx.wt, "push", "origin", "feat")
    fx.other_on("feat")
    _sh(fx.other, "reset", "--soft", "HEAD~2")
    _sh(fx.other, "commit", "-m", "feat: squashed on the remote")
    _sh(fx.other, "push", "--force", "origin", "feat")
    fx.fetch()
    return []


def _remote_squash_then_local_rebase(fx: Fx) -> list[str]:
    """The remote tip has the tree of a past local tip, and HEAD has moved on since."""
    _remote_same_tree(fx)
    fx.other_moves_master()
    fx.fetch()
    _sh(fx.wt, "rebase", "origin/master")
    return []


def _remote_rewrite_then_context_change(fx: Fx) -> list[str]:
    """Master changes the lines around P after the remote rebase, so HEAD's patch id moves."""
    fx.other_moves_master()
    fx.other_on("feat")
    _sh(fx.other, "rebase", "origin/master")
    _sh(fx.other, "push", "--force", "origin", "feat")
    fx.other_moves_master("a.txt", 5, "a5 from master")
    fx.fetch()
    _sh(fx.wt, "rebase", "origin/master")
    return []


def _child_on_remote_squash(fx: Fx) -> list[str]:
    """A child's commit on top of the remote squash gives a tree no local tip ever had."""
    _remote_same_tree(fx)
    outside = fx.other_pushes_child("c.txt", 10)
    fx.fetch()
    fx.other_moves_master()
    fx.fetch()
    _sh(fx.wt, "rebase", "origin/master")
    return ["feat: squashed on the remote", *outside]


def _revert_on_remote(fx: Fx, count: int) -> list[str]:
    """The outside writer reverts the newest `count` commits, and HEAD moves on."""
    fx.other_on("feat")
    _sh(fx.other, "revert", "--no-edit", *(f"HEAD~{i}" for i in range(count)))
    _sh(fx.other, "push", "origin", "feat")
    reverts = _out(fx.other, "log", f"-{count}", "--format=%s").splitlines()
    fx.fetch()
    fx.edit_commit(fx.wt, "c.txt", 10, "c10 local", "feat: R")
    return reverts


def _remote_revert(fx: Fx) -> list[str]:
    """The revert gives the remote the tree of P, an older tip the remote builds on."""
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: Q")
    _sh(fx.wt, "push", "origin", "feat")
    return _revert_on_remote(fx, 1)


def _remote_revert_all(fx: Fx) -> list[str]:
    """Reverting everything gives the remote the tree of master."""
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: Q")
    _sh(fx.wt, "push", "origin", "feat")
    return _revert_on_remote(fx, 2)


def _remote_revert_after_reword(fx: Fx) -> list[str]:
    """The tree also equals P before its reword, a tip the remote does not build on."""
    _sh(fx.wt, "commit", "--amend", "-m", "feat: P reworded")
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: Q")
    _sh(fx.wt, "push", "--force", "origin", "feat")
    return _revert_on_remote(fx, 1)


def _remote_squash_after_reset(fx: Fx) -> list[str]:
    """A reset to master on the local branch must not hide the squashed older tip."""
    _remote_same_tree(fx)
    _sh(fx.wt, "reset", "--hard", "origin/master")
    fx.edit_commit(fx.wt, "c.txt", 10, "c10 local", "feat: R")
    return []


def _child_declined_sync(fx: Fx) -> list[str]:
    outside = fx.other_pushes_child("a.txt", 10)
    fx.edit(fx.wt, "a.txt", 5, "a5 uncommitted")
    fx.fetch()
    declined = _sh(fx.wt, "merge", "--ff-only", "origin/feat", check=False)
    assert declined.returncode != 0, "the sync was meant to decline"
    fx.git().commit_all("feat: owner edit")
    return outside


def _child_fetched_mid_run(fx: Fx) -> list[str]:
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    outside = fx.other_pushes_child("c.txt", 10)
    _sh(fx.wt, "fetch", "origin", "feat")
    return outside


def _child_detached_visit(fx: Fx) -> list[str]:
    outside = _child_fetched_mid_run(fx)
    _sh(fx.wt, "checkout", "--detach", "origin/feat")
    _sh(fx.wt, "checkout", "feat")
    return outside


def _child_merge_commit(fx: Fx) -> list[str]:
    fx.other_on("feat")
    _sh(fx.other, "checkout", "-b", "child")
    fx.edit_commit(fx.other, "c.txt", 10, "from the child", "child: C")
    _sh(fx.other, "checkout", "feat")
    _sh(fx.other, "merge", "--no-ff", "-m", "Merge child", "child")
    _sh(fx.other, "push", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return ["child: C"]


def _hand_edit_in_merge(fx: Fx) -> list[str]:
    """The merge of master is clean, and the outside writer adds an edit to it."""
    fx.other_moves_master()
    fx.other_on("feat")
    _sh(fx.other, "merge", "--no-ff", "--no-commit", "origin/master")
    fx.edit(fx.other, "a.txt", 10, "typed into the merge")
    fx.commit(fx.other, "Merge master into feat, with a hand edit")
    _sh(fx.other, "push", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return ["Merge master into feat, with a hand edit"]


def _conflict_resolved_in_merge(fx: Fx) -> list[str]:
    fx.other_moves_master("a.txt", 2, "a2 from master")
    fx.other_on("feat")
    assert _sh(fx.other, "merge", "--no-ff", "origin/master", check=False).returncode != 0
    body = "".join(f"a{i}\n" for i in range(1, 13)).replace("a2\n", "a2 from both\n")
    (fx.other / "a.txt").write_text(body)
    fx.commit(fx.other, "Merge master into feat, conflict resolved")
    _sh(fx.other, "push", "origin", "feat")
    fx.fetch()
    fx.edit_commit(fx.wt, "b.txt", 4, "b4 local", "feat: more")
    return ["Merge master into feat, conflict resolved"]


def _hand_edit_in_merge_held_locally(fx: Fx) -> list[str]:
    """This branch has already taken the edited merge, so a later amend may replace it."""
    _hand_edit_in_merge(fx)
    _sh(fx.wt, "reset", "--hard", "origin/feat")
    fx.edit_commit(fx.wt, "b.txt", 5, "b5 local", "feat: on top")
    _sh(fx.wt, "reset", "--soft", "origin/master")
    fx.commit(fx.wt, "feat: squashed")
    return []


def _amend_reflog_expired(fx: Fx) -> list[str]:
    _amend(fx)
    _sh(fx.wt, "reflog", "expire", "--expire=all", "refs/heads/feat")
    return []


# (id, build, verdict before the guard, verdict with the guard)
SCENARIOS = [
    ("already_pushed", _already_pushed, "pushed", "pushed"),
    ("ff_commit", _ff_commit, "pushed", "pushed"),
    ("amend", _amend, "pushed", "pushed"),
    ("clean_rebase", _clean_rebase, "pushed", "pushed"),
    ("conflict_rebase", _conflict_rebase, "pushed", "pushed"),
    ("local_squash", _local_squash, "pushed", "pushed"),
    ("stacked_rebase", _stacked_rebase, "pushed", "pushed"),
    ("update_branch_merge", _update_branch_merge, "pushed", "pushed"),
    ("stacked_parent_update_merge", _stacked_parent_update_merge, "pushed", "pushed"),
    ("remote_rewrite", _remote_rewrite, "pushed", "pushed"),
    ("remote_same_tree", _remote_same_tree, "pushed", "pushed"),
    ("remote_squash_then_local_rebase", _remote_squash_then_local_rebase, "pushed", "pushed"),
    ("remote_rewrite_then_context_change", _remote_rewrite_then_context_change,
     "pushed", "pushed"),
    ("child_on_remote_squash", _child_on_remote_squash, "pushed", "refused"),
    ("remote_squash_after_reset", _remote_squash_after_reset, "pushed", "pushed"),
    ("remote_revert", _remote_revert, "pushed", "refused"),
    ("remote_revert_all", _remote_revert_all, "pushed", "refused"),
    ("remote_revert_after_reword", _remote_revert_after_reword, "pushed", "refused"),
    ("child_declined_sync", _child_declined_sync, "pushed", "refused"),
    ("child_fetched_mid_run", _child_fetched_mid_run, "pushed", "refused"),
    ("child_detached_visit", _child_detached_visit, "pushed", "refused"),
    ("child_merge_commit", _child_merge_commit, "pushed", "refused"),
    ("hand_edit_in_merge", _hand_edit_in_merge, "pushed", "refused"),
    ("conflict_resolved_in_merge", _conflict_resolved_in_merge, "pushed", "refused"),
    ("hand_edit_in_merge_held_locally", _hand_edit_in_merge_held_locally, "pushed", "pushed"),
    ("amend_reflog_expired", _amend_reflog_expired, "pushed", "refused"),
]
_IDS = [row[0] for row in SCENARIOS]


@pytest.mark.parametrize("_name,build,old,_new", SCENARIOS, ids=_IDS)
def test_push_corpus_old_verdicts(fx, monkeypatch, _name, build, old, _new):
    monkeypatch.setattr(LiveGit, "_commits_push_would_drop",
                        lambda *a, **k: [], raising=False)
    outside = build(fx)

    fx.git().push()

    assert old == "pushed"
    assert fx.remote_tip() == fx.head()
    for subject in outside:
        assert subject not in fx.remote_subjects()  # the reported loss


@pytest.mark.parametrize("_name,build,_old,new", SCENARIOS, ids=_IDS)
def test_push_corpus_new_verdicts(fx, _name, build, _old, new):
    outside = build(fx)
    before = fx.remote_tip()

    if new == "pushed":
        fx.git().push()
        assert fx.remote_tip() == fx.head()
        return

    with pytest.raises(HarnessError) as exc:
        fx.git().push()
    assert exc.value.kind == "remote-head-diverged"
    assert fx.remote_tip() == before
    for subject in outside:
        assert subject in fx.remote_subjects()


def test_child_tip_refusal_is_not_retried(fx):
    _child_declined_sync(fx)
    before = fx.remote_tip()
    git = fx.git()
    real_push = git.push
    calls = []

    def counting_push():
        calls.append(1)
        real_push()

    git.push = counting_push

    with pytest.raises(HarnessError) as exc:
        runner._push_with_lease_retry(git, lambda _msg: None, "phase2")

    assert exc.value.kind == "remote-head-diverged"
    assert len(calls) == 1
    assert fx.remote_tip() == before


def test_unreadable_range_refuses_push(fx):
    _child_declined_sync(fx)
    before = fx.remote_tip()
    git = fx.git()
    real_run_out = git._run_out

    def broken_rev_list(*args):
        if args and args[0] == "rev-list":
            return 128, "fatal: bad object"
        return real_run_out(*args)

    git._run_out = broken_rev_list

    with pytest.raises(HarnessError) as exc:
        git.push()

    assert exc.value.kind == "push-failed"
    assert not is_stale_lease(exc.value)
    assert fx.remote_tip() == before


def test_unreadable_merge_refuses_push(fx):
    _update_branch_merge(fx)
    before = fx.remote_tip()
    git = fx.git()
    real_run = git._run

    def broken_show(*args, **kwargs):
        if args and args[0] == "show":
            raise HarnessError("git", "git show: unrecognized argument: --remerge-diff")
        return real_run(*args, **kwargs)

    git._run = broken_show

    with pytest.raises(HarnessError) as exc:
        git.push()

    assert exc.value.kind == "push-failed"
    assert not is_stale_lease(exc.value)
    assert fx.remote_tip() == before

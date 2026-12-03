"""A fix made after the owner approved a PR goes to <branch>-after-approval, stacked on
the approved head. The approved branch never moves. A HEAD that does not descend from
the approved head, or a failed stack, files one backlog issue and sends one DM."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness.adapters.gitad import ApprovalFrozen, LiveGit
from harness.state import HarnessError, RunResult, TerminalState

_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
STACK = "feat-after-approval"


def _git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True,
                          text=True, env=_ENV).stdout.strip()


def _commit(work, line, msg):
    open(os.path.join(work, "a.txt"), "a").write(line + "\n")
    _git(work, "commit", "-am", msg)
    return _git(work, "rev-parse", "HEAD")


def _remote_tip(remote, branch):
    out = subprocess.run(["git", "ls-remote", remote, f"refs/heads/{branch}"],
                         check=True, capture_output=True, text=True).stdout.strip()
    return out.split()[0] if out else ""


@pytest.fixture()
def repo(tmp_path):
    """Bare remote with master and the approved branch feat at tip A; a clone on feat.
    Returns (clone_dir, remote_dir, A)."""
    remote = str(tmp_path / "remote.git")
    seed = str(tmp_path / "seed")
    work = str(tmp_path / "clone")
    subprocess.run(["git", "init", "--bare", "-b", "master", remote], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "master", seed], check=True, capture_output=True)
    open(os.path.join(seed, "a.txt"), "w").write("base\n")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", "base")
    _git(seed, "checkout", "-b", "feat")
    _commit(seed, "approved", "approved work")
    _git(seed, "remote", "add", "origin", remote)
    _git(seed, "push", "-q", "origin", "master", "feat")
    subprocess.run(["git", "clone", "-q", "-b", "feat", remote, work], check=True,
                   capture_output=True, env=_ENV)
    _git(work, "config", "user.email", "t@t")
    _git(work, "config", "user.name", "t")
    _git(work, "config", "core.hooksPath", "/dev/null")
    return work, remote, _git(work, "rev-parse", "HEAD")


class _Calls:
    def __init__(self):
        self.pr_create = []   # (branch, title, body, base)
        self.dms = []
        self.filed = []


@pytest.fixture()
def calls(monkeypatch):
    c = _Calls()

    class FakeLiveGh:
        fail = False

        def __init__(self, out_dir, worktree, branch, timeout=120):
            self.branch = branch

        def pr_create(self, title, body, base):
            c.pr_create.append((self.branch, title, body, base))
            if FakeLiveGh.fail:
                raise HarnessError("pr-create-failed", "gh: HTTP 502")
            return 901

    c.gh_cls = FakeLiveGh
    monkeypatch.setattr(runner, "LiveGh", FakeLiveGh)
    monkeypatch.setattr(runner, "_dm", lambda msg: c.dms.append(msg) or True)

    def filer(title, body):
        c.filed.append((title, body))
        return "https://github.com/a-jay85/IBL5-backlog/issues/77"
    monkeypatch.setattr(runner, "_file_after_approval_backlog", filer)
    return c


class _ApprovedGh:
    def pr_number(self):
        return 55


def _frozen_push(work):
    """Push through the real choke point with the approval probe on; return the exception."""
    g = LiveGit(work, push_remote="origin")
    g.approval_probe = lambda: True
    with pytest.raises(ApprovalFrozen) as ei:
        g.push()
    return g, ei.value


def _handle(git, frozen, tmp_path):
    res = RunResult(terminal=TerminalState.FAILED)
    res.pr_number = 55
    runner._stack_after_approval(_ApprovedGh(), git, res, frozen, lambda *_a, **_k: None,
                                 out_dir=str(tmp_path), worktree=git.worktree)
    return res


def test_fix_lands_on_stacked_branch_approved_head_unchanged(repo, calls, tmp_path):
    work, remote, a = repo
    b = _commit(work, "fix B", "fix B")
    git, frozen = _frozen_push(work)
    res = _handle(git, frozen, tmp_path)
    assert _remote_tip(remote, "feat") == a
    assert _remote_tip(remote, STACK) == b
    assert len(calls.pr_create) == 1
    branch, title, body, base = calls.pr_create[0]
    assert (branch, base) == (STACK, "feat")
    assert title == "fix: post-plan follow-up to #55"
    assert "fix B" in body
    assert len(calls.dms) == 1 and "#901" in calls.dms[0] and STACK in calls.dms[0]
    assert calls.filed == []
    assert res.terminal == TerminalState.APPROVED_STACKED
    assert res.after_approval["stack_pr"] == 901
    assert res.error_kind is None or res.error_kind != "approved-stack-fallback"
    assert _git(work, "config", f"branch.{STACK}.iblBase") == "feat"
    assert runner.exit_code_for(res) == 0


def test_rerun_fast_forwards_stack_branch(repo, calls, tmp_path):
    work, remote, a = repo
    _commit(work, "fix B", "fix B")
    git, frozen = _frozen_push(work)
    _handle(git, frozen, tmp_path)
    c = _commit(work, "fix C", "fix C")
    git, frozen = _frozen_push(work)
    res = _handle(git, frozen, tmp_path)
    assert _remote_tip(remote, STACK) == c
    assert _remote_tip(remote, "feat") == a
    assert res.after_approval["stack_pr"] == 901


def test_push_stack_refuses_approved_branch(repo):
    work, remote, a = repo
    _commit(work, "fix B", "fix B")
    g = LiveGit(work, push_remote="origin")
    with pytest.raises(HarnessError) as ei:
        g.push_stack(g.branch())
    assert ei.value.kind == "push-failed"
    assert _remote_tip(remote, "feat") == a


def test_non_descendant_head_takes_backlog_fallback(repo, calls, tmp_path):
    work, remote, a = repo
    # Rebase off A: rebuild the fix on master so HEAD no longer contains the approved head.
    _git(work, "reset", "-q", "--hard", "origin/master")
    _commit(work, "rebased fix", "rebased fix")
    git, frozen = _frozen_push(work)
    assert frozen.lease == a
    res = _handle(git, frozen, tmp_path)
    assert _remote_tip(remote, STACK) == ""
    assert _remote_tip(remote, "feat") == a
    assert calls.pr_create == []
    assert len(calls.filed) == 1
    title, body = calls.filed[0]
    assert title == "post-plan fix for owner-approved #55 could not stack"
    assert body.startswith("https://github.com/a-jay85/IBL5/pull/55")
    assert "runner.py:" in body
    assert len(calls.dms) == 1 and "issues/77" in calls.dms[0]
    assert res.terminal == TerminalState.APPROVED_STACKED
    assert res.error_kind == "approved-stack-fallback"


def test_stack_failure_dms_once_without_retry(repo, calls, tmp_path):
    work, remote, a = repo
    _commit(work, "fix B", "fix B")
    calls.gh_cls.fail = True
    git, frozen = _frozen_push(work)
    res = _handle(git, frozen, tmp_path)
    assert len(calls.pr_create) == 1
    assert len(calls.filed) == 1
    assert len(calls.dms) == 1
    assert res.error_kind == "approved-stack-fallback"
    assert _remote_tip(remote, "feat") == a

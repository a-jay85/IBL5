"""An owner approval freezes a PR: post-plan never pushes to it.

LiveGit.push() is the single push choke point. Its approval probe raises ApprovalFrozen
on an approved PR and fails closed (approval-unread) when the label read fails.
ApprovalFrozen sits outside the HarnessError tree, so no inner push wrapper swallows it.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS_ROOT = os.path.dirname(HERE)
REPO_ROOT = os.path.dirname(os.path.dirname(HARNESS_ROOT))
sys.path.insert(0, HARNESS_ROOT)

import runner
from harness.adapters.gitad import ApprovalFrozen, LiveGit
from harness.adapters.ghad import RecordingGh
from harness.state import HarnessError, RunResult, TerminalState

_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True,
                          text=True, env=_ENV).stdout.strip()


@pytest.fixture()
def clone(tmp_path):
    """A bare remote with a pushed feature branch, and a clone on that branch with one
    local commit the remote lacks. Returns (clone_dir, remote_dir, remote_tip)."""
    remote = str(tmp_path / "remote.git")
    seed = str(tmp_path / "seed")
    work = str(tmp_path / "clone")
    subprocess.run(["git", "init", "--bare", "-b", "master", remote], check=True, capture_output=True)
    subprocess.run(["git", "init", "-b", "master", seed], check=True, capture_output=True)
    open(os.path.join(seed, "a.txt"), "w").write("base\n")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", "base")
    _git(seed, "checkout", "-b", "feat")
    open(os.path.join(seed, "a.txt"), "a").write("approved\n")
    _git(seed, "commit", "-am", "approved work")
    _git(seed, "remote", "add", "origin", remote)
    _git(seed, "push", "-q", "origin", "master", "feat")
    subprocess.run(["git", "clone", "-q", "-b", "feat", remote, work], check=True,
                   capture_output=True, env=_ENV)
    _git(work, "config", "user.email", "t@t")
    _git(work, "config", "user.name", "t")
    _git(work, "config", "core.hooksPath", "/dev/null")
    tip = _git(work, "rev-parse", "HEAD")
    open(os.path.join(work, "a.txt"), "a").write("post-approval fix\n")
    _git(work, "commit", "-am", "fix after approval")
    return work, remote, tip


def _remote_tip(remote, branch="feat"):
    out = subprocess.run(["git", "ls-remote", remote, f"refs/heads/{branch}"],
                         check=True, capture_output=True, text=True).stdout.strip()
    return out.split()[0] if out else ""


def test_push_refused_when_approved(clone):
    work, remote, tip = clone
    g = LiveGit(work, push_remote="origin")
    g.approval_probe = lambda: True
    with pytest.raises(ApprovalFrozen) as ei:
        g.push()
    assert _remote_tip(remote) == tip
    assert ei.value.branch == "feat"
    assert ei.value.lease == tip
    assert ei.value.head == _git(work, "rev-parse", "HEAD")
    assert not isinstance(ei.value, HarnessError)


def test_noop_push_on_approved_pr_is_not_frozen(clone):
    work, remote, tip = clone
    _git(work, "reset", "-q", "--hard", "origin/feat")
    g = LiveGit(work, push_remote="origin")
    g.approval_probe = lambda: True
    g.push()  # HEAD equals the lease: nothing to push, so nothing to stack
    assert _remote_tip(remote) == tip


def test_push_goes_out_when_not_approved(clone):
    work, remote, tip = clone
    g = LiveGit(work, push_remote="origin")
    g.approval_probe = lambda: False
    g.push()
    assert _remote_tip(remote) == _git(work, "rev-parse", "HEAD") != tip


def test_probe_error_fails_closed(clone):
    work, remote, tip = clone
    g = LiveGit(work, push_remote="origin")

    def boom():
        raise RuntimeError("gh: HTTP 502")
    g.approval_probe = boom
    with pytest.raises(HarnessError) as ei:
        g.push()
    assert ei.value.kind == "approval-unread"
    assert _remote_tip(remote) == tip


class _FrozenGit:
    """A git whose push hits the approval freeze."""
    pushes = 0

    def branch(self):
        return "feat"

    def head(self):
        return "b" * 40

    def is_dirty(self):
        return False

    def push(self):
        self.pushes += 1
        raise ApprovalFrozen(branch="feat", lease="a" * 40, head="b" * 40)


def test_frozen_escapes_push_with_gate_fix(tmp_path):
    git = _FrozenGit()
    res = RunResult(terminal=TerminalState.FAILED)
    with pytest.raises(ApprovalFrozen):
        runner._push_with_gate_fix(git, lambda *_a, **_k: None, "phase7", llm=None,
                                   worktree=None, out_dir=str(tmp_path), res=res)
    assert git.pushes == 1  # no retry loop ate it


class _LabelGh(RecordingGh):
    def __init__(self, out_dir, labels):
        super().__init__(out_dir)
        self._labels = labels

    def pr_labels(self):
        return self._labels


def test_phase2_should_rebase_false_when_approved(tmp_path):
    assert runner._phase2_should_rebase(_LabelGh(str(tmp_path), ["human-approved"])) is False
    assert runner._phase2_should_rebase(_LabelGh(str(tmp_path), ["bug"])) is True


_PUSH_FUNCS = {"push", "_push_once", "push_stack"}


def _push_sites(path):
    """(lineno, enclosing class, enclosing function) for every git push argv in path."""
    tree = ast.parse(open(path).read(), filename=path)
    sites = []

    def is_push_call(node):
        return (isinstance(node, ast.Call) and node.args
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == "push")

    def is_git_push_seq(node):
        if not isinstance(node, (ast.List, ast.Tuple)):
            return False
        vals = [e.value if isinstance(e, ast.Constant) else None for e in node.elts]
        return any(a == "git" and "push" in vals[i + 1:] for i, a in enumerate(vals))

    def walk(node, cls, fn):
        for child in ast.iter_child_nodes(node):
            c, f = cls, fn
            if isinstance(child, ast.ClassDef):
                c = child.name
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                f = child.name
            if is_push_call(child) or is_git_push_seq(child):
                sites.append((child.lineno, c, f))
            walk(child, c, f)
    walk(tree, None, None)
    return sites


def test_every_git_push_argv_is_in_livegit():
    files = [os.path.join(HARNESS_ROOT, "runner.py")]
    for root, _dirs, names in os.walk(os.path.join(HARNESS_ROOT, "harness")):
        files += [os.path.join(root, n) for n in names if n.endswith(".py")]
    bad, ok = [], []
    for path in files:
        for line, cls, fn in _push_sites(path):
            rel = os.path.relpath(path, HARNESS_ROOT)
            if cls == "LiveGit" and fn in _PUSH_FUNCS:
                ok.append(f"{rel}:{line}")
            else:
                bad.append(f"{rel}:{line} ({cls}.{fn})")
    assert not bad, f"git push outside LiveGit.push/_push_once/push_stack: {bad}"
    assert ok, "the walker found no push at all, so it is not reading the adapter"

    lines = open(os.path.join(REPO_ROOT, "bin", "postplan-fix")).read().splitlines()
    pushes = [i for i, l in enumerate(lines) if 'git -C "$WT" push' in l]
    assert len(pushes) == 2, [lines[i] for i in pushes]
    guarded = [i for i in pushes if "--force-with-lease" not in lines[i]]
    assert len(guarded) == 1, "expected one restore push and one main push"
    window = lines[max(0, guarded[0] - 6):guarded[0]]
    assert any(re.search(r"\bhuman-approved\b", l) for l in window), window


def _raise_frozen(*_a, **_k):
    raise ApprovalFrozen(branch="feat", lease="a" * 40, head="b" * 40)


def test_phase4_5_wrapper_lets_frozen_escape(monkeypatch, tmp_path):
    """Phase 4.5 swallows other faults, but a frozen push must reach run() so the fix stacks."""
    monkeypatch.setattr(runner, "run_thread_ingestion", _raise_frozen)
    with pytest.raises(ApprovalFrozen):
        runner._run_thread_ingestion_phase(RecordingGh(str(tmp_path)), None, None, str(tmp_path), 7, set(),
                                           str(tmp_path), lambda _m: None, RunResult(terminal=TerminalState.FAILED))


def test_same_run_pass_lets_frozen_escape(monkeypatch, tmp_path):
    from harness import same_run_threads, reviewcache

    class _Gh(RecordingGh):
        def pr_thread_ids(self, pr):
            return {11}

        def actions(self):
            return [{"op": "post_review_findings"}]

    class _Git:
        def diff_vs_base(self):
            return ""

    monkeypatch.setattr(same_run_threads, "posted_keys", lambda _a: {("a.py", "x")})
    monkeypatch.setattr(reviewcache, "per_file_patch_ids", lambda _d: {})
    monkeypatch.setattr(same_run_threads.thread_ingestion, "run_thread_ingestion", _raise_frozen)
    with pytest.raises(ApprovalFrozen):
        same_run_threads.run_same_run_pass(
            _Gh(str(tmp_path)), None, _Git(), str(tmp_path), 7, set(), str(tmp_path), lambda _m: None,
            commit=lambda _m: "", push=lambda: "", outcome_log_path=None,
            review_delta=lambda _d: 0)


def test_nit_round_reraises_frozen_before_broad_handler():
    """nit_round.maybe_run's broad handler must sit behind an ApprovalFrozen re-raise."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "harness", "nit_round.py")).read()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "maybe_run")
    broad = []
    for t in (n for n in ast.walk(fn) if isinstance(n, ast.Try)):
        hs = [ast.unparse(h.type) if h.type else "" for h in t.handlers]
        if "Exception" in hs:
            broad.append(hs)
    assert broad, "maybe_run lost its broad handler"
    for hs in broad:
        assert "ApprovalFrozen" in hs and hs.index("ApprovalFrozen") < hs.index("Exception"), hs

"""A refused conflict resolution must remove the files the resolver created (backlog#2357).

Every test runs real git against a temp repo, never a run stub.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.gitad import LiveGit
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


def test_gitad_abort_calls_route_through_helper():
    source = Path(__file__).resolve().parents[1] / "harness" / "adapters" / "gitad.py"
    direct: list[tuple] = []   # (enclosing function, call node)
    routed: list[int] = []

    def walk(node, stack):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack = stack + [node.name]
        if isinstance(node, ast.Call):
            callee = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if callee == "abort_and_restore":
                direct.append((stack[-1] if stack else "", node))
            elif callee == "_abort_restore":
                routed.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child, stack)

    walk(ast.parse(source.read_text()), [])

    assert [fn for fn, _ in direct] == ["_abort_restore"]
    assert "untracked_before" in [kw.arg for kw in direct[0][1].keywords]
    assert routed


def test_abort_restore_helper_leaves_clean_tree_after_refused_merge(repo):
    """LiveGit._abort_restore on a real refused merge leaves no resolver-made file."""
    (repo / "pre-existing.txt").unlink()
    g = LiveGit(str(repo))
    g._untracked0 = g._untracked()
    pre = _start_conflicting_merge(repo)
    _write_model_files(repo)

    with pytest.raises(HarnessError) as exc:
        g._abort_restore(pre_rebase_sha=pre, reason="refused")

    assert exc.value.detail == "refused"
    assert not (repo / "model-made.txt").exists()
    assert not (repo / "new dir" / "model made.txt").exists()
    assert _git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False) == ""
    assert g.is_dirty() is False


@pytest.mark.parametrize("public, inner", [
    ("rebase_onto", "_rebase_onto"),
    ("autoresolve_stacked_rebase", "_autoresolve_stacked_rebase"),
], ids=["rebase_onto", "stacked"])
def test_entry_points_arm_and_clear_untracked_snapshot(repo, monkeypatch, public, inner):
    """The entry snapshot is exposed as _untracked0 during the run and cleared after it."""
    g = LiveGit(str(repo))
    seen = []

    def fake(*args, **kwargs):
        seen.append(getattr(g, "_untracked0", None))
        raise HarnessError("rebase-conflict", "x")

    monkeypatch.setattr(g, inner, fake)

    with pytest.raises(HarnessError):
        getattr(g, public)()

    assert seen == [frozenset({"pre-existing.txt"})]
    assert getattr(g, "_untracked0", None) is None


def test_untracked_snapshot_raises_when_git_cannot_list(repo):
    """LiveGit._untracked must not turn a failed listing into an empty snapshot."""
    g = LiveGit(str(repo))
    (repo / ".git" / "index").write_bytes(b"garbage")

    with pytest.raises(HarnessError):
        g._untracked()


def _sigterm_setup(repo, arm):
    g = LiveGit(str(repo))
    if arm:
        g._untracked0 = g._untracked()
    pre = _start_conflicting_merge(repo)
    g._pre_rebase_sha = pre
    (repo / "model-made.txt").write_text("new\n")
    return g, pre


def test_emergency_abort_removes_file_created_after_snapshot(repo):
    g, pre = _sigterm_setup(repo, arm=True)

    g.emergency_abort()

    assert not (repo / "model-made.txt").exists()
    assert (repo / "pre-existing.txt").exists()
    assert (repo / "ignored.log").exists()
    assert _git(repo, "rev-parse", "HEAD").strip() == pre


def test_emergency_abort_without_snapshot_keeps_untracked_files(repo):
    g, pre = _sigterm_setup(repo, arm=False)

    g.emergency_abort()

    assert (repo / "model-made.txt").exists()
    assert _git(repo, "rev-parse", "HEAD").strip() == pre


def _assert_left_in_place(repo, capsys):
    assert (repo / "model-made.txt").read_text() == "new\n"
    err = capsys.readouterr().err
    assert "untracked files left in place" in err
    assert ", restored to " not in err


def test_emergency_abort_keeps_untracked_files_when_reset_fails(repo, capsys):
    """backlog#2553: a held index.lock makes both aborts and `reset --hard` exit nonzero."""
    g, pre = _sigterm_setup(repo, arm=True)
    lock = repo / ".git" / "index.lock"
    lock.write_text("")

    g.emergency_abort()

    assert lock.exists()
    assert _git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False) != ""
    _assert_left_in_place(repo, capsys)


def test_emergency_abort_keeps_untracked_files_when_rebase_dir_remains(
        repo, monkeypatch, capsys):
    """`reset --hard` exits 0 but `rebase --abort` failed, so the rebase is still open."""
    g = LiveGit(str(repo))
    g._untracked0 = g._untracked()
    _git(repo, "checkout", "-qb", "other")
    (repo / "a.txt").write_text("other\n")
    _git(repo, "commit", "-qam", "other")
    _git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("main\n")
    _git(repo, "commit", "-qam", "main")
    g._pre_rebase_sha = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "rebase", "other", check=False)
    assert (repo / ".git" / "rebase-merge").exists()
    (repo / "model-made.txt").write_text("new\n")

    real = g._emergency_git

    def failing_rebase_abort(*args):
        if args == ("rebase", "--abort"):
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return real(*args)

    monkeypatch.setattr(g, "_emergency_git", failing_rebase_abort)

    g.emergency_abort()

    assert (repo / ".git" / "rebase-merge").exists()
    _assert_left_in_place(repo, capsys)


@pytest.mark.parametrize("probe", [
    ("rev-parse", "-q", "--verify", "MERGE_HEAD"),
    ("rev-parse", "--git-path", "rebase-merge"),
], ids=["merge-head", "rebase-dir"])
def test_emergency_abort_keeps_untracked_files_when_post_check_hangs(
        repo, monkeypatch, capsys, probe):
    """A state check that cannot answer after the reset counts as not restored."""
    g, _pre = _sigterm_setup(repo, arm=True)
    real = g._emergency_git
    reset_done = []

    def hung_after_reset(*args):
        if args[0] == "reset":
            reset_done.append(args)
        elif reset_done and args == probe:
            return None
        return real(*args)

    monkeypatch.setattr(g, "_emergency_git", hung_after_reset)

    g.emergency_abort()

    assert reset_done
    _assert_left_in_place(repo, capsys)


@pytest.mark.parametrize("answer", [
    subprocess.CompletedProcess(("ls-files",), 128, "", "fatal"),
    None,
], ids=["nonzero", "hang"])
def test_emergency_abort_reports_unlistable_untracked_files(
        repo, monkeypatch, capsys, answer):
    """backlog#2722: restored, but the leftover listing failed."""
    g, pre = _sigterm_setup(repo, arm=True)
    real = g._emergency_git

    def failing_ls_files(*args):
        return answer if args[0] == "ls-files" else real(*args)

    monkeypatch.setattr(g, "_emergency_git", failing_ls_files)

    g.emergency_abort()

    assert (repo / "model-made.txt").exists()
    err = capsys.readouterr().err
    assert f", restored to {pre[:12]}" in err
    assert "new untracked files could not be listed and may remain" in err
    assert ("(timed out or failed to run: ls-files)" in err) is (answer is None)


@pytest.mark.parametrize("extra, suffix", [
    (0, ""),
    (11, " (+2 more)"),
], ids=["one", "capped"])
def test_emergency_abort_names_files_it_cannot_remove(
        repo, monkeypatch, capsys, extra, suffix):
    g, pre = _sigterm_setup(repo, arm=True)
    for i in range(extra):
        (repo / f"new-{i:02}.txt").write_text("new\n")
    names = sorted(["model-made.txt", *(f"new-{i:02}.txt" for i in range(extra))])
    real_remove = os.remove

    def raising_remove(path, *args, **kwargs):
        if os.path.basename(path) in names:
            raise PermissionError(path)
        real_remove(path, *args, **kwargs)

    monkeypatch.setattr(os, "remove", raising_remove)

    g.emergency_abort()

    err = capsys.readouterr().err
    assert f", restored to {pre[:12]}" in err
    assert err.endswith("could not be removed: " + ", ".join(names[:10]) + suffix + "\n")

"""Phase 2 replays the branch onto origin/master with `git rebase --onto`.

These tests drive LiveGit.rebase_onto() against scratch repos and pin the rebase
shape: the branch stays linear on top of origin/master, a resolved conflict lands as
one replayed commit, and every failure path leaves no rebase or merge state behind.
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness.adapters.gitad import LiveGit
from harness.armable import (
    conflict_flag_path,
    conflict_verdict_for,
    evaluate,
    record_conflict_resolution,
)
from harness.conflict import prior_sidecar_path, verdict_ok_path
from harness.state import HarnessError
from test_armable_phase4 import _held, inputs
from runner import _conflict_key
from test_gitad_stacked_rebase import (
    _LOSTWORK_EQUIV,
    _WritingLlm,
    _cleanup_full,
    _make_modify_conflict_repo,
    _make_simple_conflict_repo,
    _rev,
    _sh,
)


def _merge_head(d):
    return _sh(d, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).stdout.strip()


def _parents(d, ref="HEAD"):
    return _sh(d, "rev-list", "--parents", "-n", "1", ref).stdout.split()[1:]


def _is_ancestor(d, a, b):
    return _sh(d, "merge-base", "--is-ancestor", a, b, check=False).returncode == 0


def _make_clean_repo():
    """Master and branch touch different files, so the merge has no conflict.

    Returns (d, key, branch, branch_shas, master_sha).
    """
    branch = f"feature-cl-{uuid.uuid4().hex[:8]}"
    d = tempfile.mkdtemp(prefix="postplan-cl-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")
    base_sha = _rev(d, "HEAD")

    open(os.path.join(d, "m.txt"), "w").write("master\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: master work")
    master_sha = _rev(d, "HEAD")
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)

    _sh(d, "checkout", "-b", branch, base_sha)
    branch_shas = []
    for step in ("one", "two"):
        open(os.path.join(d, "b.txt"), "w").write(f"{step}\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", f"feat: step {step}")
        branch_shas.append(_rev(d, "HEAD"))
    return d, branch, branch, branch_shas, master_sha


def test_rebase_onto_replays_branch_commits_on_top_of_master():
    d, key, branch, branch_shas, master_sha = _make_clean_repo()
    try:
        LiveGit(d).rebase_onto()
        assert _is_ancestor(d, master_sha, "HEAD")
        for sha in branch_shas:
            assert not _is_ancestor(d, sha, "HEAD"), f"branch commit {sha} was not replayed"
        assert _parents(d) != [branch_shas[-1], master_sha]
        assert len(_parents(d)) == 1
        assert _sh(d, "rev-list", "--merges", f"{master_sha}..HEAD").stdout.strip() == ""
        assert _merge_head(d) == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_already_up_to_date_is_noop():
    d, key, branch, _branch_shas, _master_sha = _make_clean_repo()
    try:
        _sh(d, "merge", "--no-edit", "origin/master")
        before = _rev(d, "HEAD")
        LiveGit(d).rebase_onto()
        assert _rev(d, "HEAD") == before
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_conflict_without_llm_restores():
    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    try:
        g = LiveGit(d)
        with pytest.raises(HarnessError) as exc:
            g.rebase_onto()
        assert exc.value.kind == "rebase-conflict"
        assert "feature.txt" in g.last_conflict_files
        assert _merge_head(d) == ""
        assert _rev(d, "HEAD") == pre
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_conflict_resolved_lands_linear_history():
    d, _base, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    from harness.armable import conflict_flag_path
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        g = LiveGit(d, llm=llm)
        g.rebase_onto()
        assert g.last_conflict_resolution is not None
        assert g.last_conflict_resolution.auto_resolved is True
        assert g.last_conflict_resolution.manifest_path
        assert os.path.exists(conflict_flag_path(branch))
        assert open(conflict_flag_path(branch)).read() == _rev(d, "HEAD") + "\n"
        assert _sh(d, "rev-list", "--merges", f"{master_sha}..HEAD").stdout.strip() == ""
        assert _parents(d) == [master_sha]
        assert _merge_head(d) == ""
        assert open(os.path.join(d, "feature.txt")).read() == "merged content\n"
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_continue_failure_restores(monkeypatch):
    import harness.adapters.gitad as gitad

    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    real = gitad.run_bounded

    def failing_continue(argv, **kw):
        if "--continue" in argv:
            return subprocess.CompletedProcess(argv, 1, "", "pre-commit-adr-gate: write the ADR")
        return real(argv, **kw)

    monkeypatch.setattr(gitad, "run_bounded", failing_continue)
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).rebase_onto()
        assert "rebase --continue failed" in exc.value.detail
        assert "pre-commit-adr-gate: write the ADR" in exc.value.detail
        assert _merge_head(d) == ""
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
        assert _rev(d, "HEAD") == pre
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def _install_precommit_hook(d, body):
    """Point the fixture repo at a private hooks dir so a global core.hooksPath is never
    written to. Returns the dir; the caller removes it."""
    hooks_dir = tempfile.mkdtemp(prefix="pp-hook-")
    path = os.path.join(hooks_dir, "pre-commit")
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)
    _sh(d, "config", "core.hooksPath", hooks_dir)
    return hooks_dir


def test_rebase_onto_real_precommit_hook_denial_restores():
    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    hooks_dir = _install_precommit_hook(
        d,
        'if [ -d "$(git rev-parse --git-path rebase-merge)" ]; then\n'
        '  echo "HOOKDENY-1763: resolution rejected by real hook" >&2\n'
        '  exit 1\n'
        'fi\n'
        'exit 0\n',
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).rebase_onto()
        assert "pre-commit hook denied the resolution" in exc.value.detail
        assert "HOOKDENY-1763: resolution rejected by real hook" in exc.value.detail
        assert _rev(d, "HEAD") == pre
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
        assert _merge_head(d) == ""
    finally:
        shutil.rmtree(hooks_dir, ignore_errors=True)
        _cleanup_full(key, branch, d)


def test_rebase_onto_real_precommit_hook_pass_lands(monkeypatch):
    # Negative control. The marker proves the harness ran the real hook: if the hook name in
    # the `git hook run` argv became `pre-commit-disabled`, the marker would never be written.
    d, _base, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    marker_dir = tempfile.mkdtemp(prefix="pp-hook-marker-")
    marker = os.path.join(marker_dir, "ran")
    monkeypatch.setenv("PP_HOOK_MARKER", marker)
    hooks_dir = _install_precommit_hook(
        d,
        'if [ -d "$(git rev-parse --git-path rebase-merge)" ]; then\n'
        '  : > "$PP_HOOK_MARKER"\n'
        'fi\n'
        'exit 0\n',
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        g = LiveGit(d, llm=llm)
        g.rebase_onto()
        assert os.path.exists(marker), "the real hook never ran during the resolution"
        assert _parents(d) == [master_sha]
        assert _merge_head(d) == ""
    finally:
        shutil.rmtree(hooks_dir, ignore_errors=True)
        shutil.rmtree(marker_dir, ignore_errors=True)
        _cleanup_full(key, branch, d)


def _carried_flag_setup(monkeypatch):
    """A repo whose HEAD moved past `pre`, a LiveGit that carries a condition-(14) flag, and
    a marker write that fails with OSError."""
    import harness.armable as armable

    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    _sh(d, "commit", "--allow-empty", "-m", "replayed")
    g = LiveGit(d)
    g.last_conflict_flag_state = armable.FLAG_CARRIED

    def failing_write(*_args, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(armable, "record_conflict_resolution", failing_write)
    return d, key, branch, pre, g


def test_rebind_carried_flag_write_failure_restores_head(monkeypatch):
    d, key, branch, pre, g = _carried_flag_setup(monkeypatch)
    try:
        with pytest.raises(HarnessError) as exc:
            g._rebind_carried_flag(branch, pre_rebase_sha=pre)
        assert "could not re-bind conflict flag" in exc.value.detail
        assert "OSError: disk full" in exc.value.detail
        assert _rev(d, "HEAD") == pre
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebind_carried_flag_write_failure_without_pre_sha_reraises(monkeypatch):
    d, key, branch, pre, g = _carried_flag_setup(monkeypatch)
    try:
        with pytest.raises(OSError, match="disk full"):
            g._rebind_carried_flag(branch)
        assert _rev(d, "HEAD") != pre
    finally:
        _cleanup_full(key, branch, d)


def test_emergency_abort_clears_merge_head():
    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    pre = _rev(d, "HEAD")
    try:
        _sh(d, "merge", "--no-edit", "origin/master", check=False)
        assert _merge_head(d) != "", "fixture must stop mid-merge"
        g = LiveGit(d)
        g._pre_rebase_sha = pre
        g.emergency_abort()
        assert _merge_head(d) == ""
        assert _rev(d, "HEAD") == pre
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_resolve_all_orientation_per_path(monkeypatch):
    import harness.conflict as conflict

    seen = []

    def recording_resolve_all(llm, run, **kwargs):
        seen.append(kwargs)
        return conflict.ConflictResolutionResult(False, "stub: stop after recording")

    monkeypatch.setattr(conflict, "resolve_all", recording_resolve_all)

    d, _base, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    try:
        with pytest.raises(HarnessError):
            LiveGit(d, llm=_WritingLlm(d, "feature.txt")).rebase_onto()
    finally:
        _cleanup_full(key, branch, d)
    assert seen[-1]["branch_stage"] == 3
    assert seen[-1]["master_sha"] == master_sha

    d, _tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    try:
        with pytest.raises(HarnessError):
            LiveGit(d, llm=_WritingLlm(d, "feature.txt")).autoresolve_stacked_rebase()
    finally:
        _cleanup_full(key, branch, d)
    assert seen[-1]["branch_stage"] == 3
    assert seen[-1]["master_sha"] == master_sha
    assert len(seen) == 2


def test_stacked_resolve_all_scopes_decline_retry_to_the_branch_own_commits(monkeypatch):
    """Stacked parent tip not on master: replay_base is the parent tip, so the decline-retry
    prompt omits the parent's lines. An iblBase already on master passes no replay_base."""
    import harness.conflict as conflict

    seen = []

    def recording_resolve_all(llm, run, **kwargs):
        seen.append(kwargs)
        return conflict.ConflictResolutionResult(False, "stub: stop after recording")

    monkeypatch.setattr(conflict, "resolve_all", recording_resolve_all)

    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    try:
        g = LiveGit(d, llm=_WritingLlm(d, "feature.txt"))
        pre_sha = _rev(d, "HEAD")
        with pytest.raises(HarnessError):
            g.autoresolve_stacked_rebase()
        assert seen[-1]["replay_base"] == parent_tip

        prompt = conflict.decline_retry_context(
            g._run, path="parent.txt", pre_sha=pre_sha, master_sha=master_sha,
            prior_reason="resolver declined: x", replay_base=seen[-1]["replay_base"])
        unscoped = conflict.decline_retry_context(
            g._run, path="parent.txt", pre_sha=pre_sha, master_sha=master_sha,
            prior_reason="resolver declined: x")
        # Master's own section carries the squashed parent; only the branch section is scoped.
        branch_side = lambda text: text.split("Master's whole change")[0]
        assert "+step2" not in branch_side(prompt)
        assert "+step2" in branch_side(unscoped)
    finally:
        _cleanup_full(key, branch, d)

    d, _tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    try:
        on_master = _sh(d, "merge-base", branch, master_sha).stdout.strip()
        _sh(d, "config", f"branch.{branch}.iblBase", on_master)
        with pytest.raises(HarnessError):
            LiveGit(d, llm=_WritingLlm(d, "feature.txt")).autoresolve_stacked_rebase()
    finally:
        _cleanup_full(key, branch, d)
    assert seen[-1]["replay_base"] == ""
    assert len(seen) == 2


# ── Condition (14) marker reconcile at rebase start ───────────────────────────

def _legacy_marker(branch, mtime):
    """An empty marker (skill or pre-SHA harness shape) stamped at mtime."""
    p = conflict_flag_path(branch)
    open(p, "w").close()
    os.utime(p, (mtime, mtime))
    return p


def _held_14(branch):
    """Condition 14 as the runner's read site sees it: flag existence plus the verdict file."""
    dec = evaluate(inputs(conflict_resolved=os.path.exists(conflict_flag_path(branch)),
                          conflict_verdict=conflict_verdict_for(branch)))
    return 14 in _held(dec)


def test_rebase_onto_drops_legacy_marker_after_history_rewrite(capsys):
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        flag = _legacy_marker(branch, time.time() - 86400)
        _sh(d, "reset", "--soft", "origin/master")      # squash the branch ...
        _sh(d, "commit", "-m", "squashed onto master")  # ... onto master (fresh %ct)
        g = LiveGit(d)
        g.rebase_onto()
        assert not os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag dropped as stale: " + flag)
        assert f"postplan: conflict flag dropped as stale: {flag}" in capsys.readouterr().err
        assert not _held_14(branch)
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_keeps_recorded_marker_still_in_history():
    d, _base, _master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        LiveGit(d, llm=llm).rebase_onto()
        flag = conflict_flag_path(branch)
        assert os.path.exists(flag)
        open(os.path.join(d, "extra.txt"), "w").write("later\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", "feat: later work")
        g = LiveGit(d)
        g.rebase_onto()
        assert os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag carried")
        assert conflict_verdict_for(branch) is None
        assert _held_14(branch)
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_fresh_resolution_holds_until_reviewed():
    d, _base, _master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        LiveGit(d, llm=llm).rebase_onto()
        flag = conflict_flag_path(branch)
        assert open(flag).read().split() == [_rev(d, "HEAD")]
        dec = evaluate(inputs(conflict_resolved=os.path.exists(flag), conflict_verdict=None))
        assert 14 in _held(dec)
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_keeps_legacy_marker_with_merge_commit():
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        flag = _legacy_marker(branch, time.time() - 86400)
        _sh(d, "merge", "--no-edit", "origin/master")
        g = LiveGit(d)
        g.rebase_onto()
        assert os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag kept (unknown)")
        assert _held_14(branch)
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_keeps_legacy_marker_not_newer_than_branch_commit():
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        ct = int(_sh(d, "log", "-1", "--format=%ct").stdout)
        flag = _legacy_marker(branch, ct)
        g = LiveGit(d)
        g.rebase_onto()
        assert os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag kept (unknown)")
        assert _held_14(branch)
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_keeps_malformed_marker():
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        flag = conflict_flag_path(branch)
        open(flag, "w").write("hello\n")
        g = LiveGit(d)
        g.rebase_onto()
        assert os.path.exists(flag)
        assert "malformed marker line" in g.last_conflict_flag_note
        assert _held_14(branch)
    finally:
        _cleanup_full(key, branch, d)


def test_reconcile_keeps_legacy_marker_when_base_ref_missing():
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        flag = _legacy_marker(branch, time.time() - 86400)
        g = LiveGit(d)
        g._reconcile_conflict_flag(branch, key, "refs/remotes/origin/does-not-exist")
        assert os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag kept (unknown)")
    finally:
        _cleanup_full(key, branch, d)


def test_reconcile_drops_sha_marker_whose_object_is_gone():
    d, key, branch, _shas, _master = _make_clean_repo()
    try:
        flag = conflict_flag_path(branch)
        open(flag, "w").write("a" * 40 + "\n")  # well-formed SHA, no such object
        g = LiveGit(d)
        g._reconcile_conflict_flag(branch, key, "origin/master")
        assert not os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag dropped as stale")
    finally:
        _cleanup_full(key, branch, d)


def test_reconcile_keeps_sha_marker_when_git_fails(tmp_path):
    branch = "feature-broken-worktree"
    flag = conflict_flag_path(branch)
    open(flag, "w").write("a" * 40 + "\n")
    try:
        g = LiveGit(str(tmp_path / "no-such-worktree"))
        g._reconcile_conflict_flag(branch, "broken-key", "origin/master")
        assert os.path.exists(flag)
        assert g.last_conflict_flag_note.startswith("conflict flag kept (unknown)")
    finally:
        if os.path.exists(flag):
            os.unlink(flag)


# ── Prior conflict review across a clean re-run (backlog#1778) ────────────────

def _purge_keep_repo(*, contain_master):
    """A _make_clean_repo scratch repo on a fresh `purge-keep-*` branch.

    contain_master=True merges origin/master first, so the plain rebase takes its
    no-op exit; False leaves origin/master one commit ahead on a file the branch never
    touches, so the replay is clean and HEAD moves.
    """
    d, _key, old_branch, _shas, _master = _make_clean_repo()
    branch = f"purge-keep-{uuid.uuid4().hex[:10]}"
    _sh(d, "branch", "-m", old_branch, branch)
    if contain_master:
        _sh(d, "merge", "--no-edit", "origin/master")
    return d, branch, _conflict_key(branch)


def _seed_prior_clean_review(branch, key, head):
    """The state a prior run leaves after a reviewed conflict resolution at head."""
    record_conflict_resolution(branch, head)
    with open(f"/tmp/postplan-conflict-sha-{key}.txt", "w") as fh:
        fh.write(head)
    with open(verdict_ok_path(key, head), "w") as fh:
        fh.write("CONFLICT-REVIEW=CLEAN\nreply\n")


def _purge_keep_cleanup(d, branch, key):
    for path in (conflict_flag_path(branch),
                 f"/tmp/postplan-conflict-sha-{key}.txt",
                 prior_sidecar_path(key),
                 *glob.glob(f"/tmp/postplan-conflict-verdict-{key}-*.ok")):
        if os.path.exists(path):
            os.unlink(path)
    _cleanup_full(key, branch, d)


def test_plain_rebase_noop_restores_prior_verdict():
    d, branch, key = _purge_keep_repo(contain_master=True)
    try:
        head = _rev(d, "HEAD")
        _seed_prior_clean_review(branch, key, head)
        assert conflict_verdict_for(branch) == "CONFLICT-REVIEW=CLEAN"

        LiveGit(d).rebase_onto()

        assert _rev(d, "HEAD") == head
        assert conflict_verdict_for(branch) == "CONFLICT-REVIEW=CLEAN"
        assert not os.path.exists(prior_sidecar_path(key))
        with open(conflict_flag_path(branch)) as fh:
            assert head in fh.read()
    finally:
        _purge_keep_cleanup(d, branch, key)


def test_plain_rebase_moving_head_reads_absent():
    d, branch, key = _purge_keep_repo(contain_master=False)
    try:
        head = _rev(d, "HEAD")
        _seed_prior_clean_review(branch, key, head)
        assert conflict_verdict_for(branch) == "CONFLICT-REVIEW=CLEAN"

        LiveGit(d).rebase_onto()

        assert _rev(d, "HEAD") != head
        assert conflict_verdict_for(branch) is None
    finally:
        _purge_keep_cleanup(d, branch, key)


# ── A usage pause mid-rebase leaves no rebase behind ──────────────────────────
# UsagePause is a BaseException, so no `except` in the rebase path restores on a pause.
# On 2026-12-07 one left plan-now-always-queue mid-rebase on a detached HEAD, and every
# `bin/post-plan-now --resume-paused` refused it ("refusing to run on 'HEAD'").

def _pausing_resolve_all(d, *, new_file=False):
    from harness.usage_pause import UsagePause

    def resolve_all(llm, run, **kwargs):
        open(os.path.join(d, "feature.txt"), "w").write("half merged\n")
        if new_file:
            open(os.path.join(d, "resolver-scratch.txt"), "w").write("x\n")
        raise UsagePause("conflict-resolve:feature.txt", dirty=True, cwd=d)
    return resolve_all


def _rebase_dirs(d):
    return [s for s in ("rebase-merge", "rebase-apply")
            if os.path.exists(os.path.join(
                d, _sh(d, "rev-parse", "--git-path", s).stdout.strip()))]


def _assert_restored(d, branch, pre):
    assert _rebase_dirs(d) == []
    assert _merge_head(d) == ""
    assert _sh(d, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == branch
    assert _rev(d, "HEAD") == pre
    assert _sh(d, "status", "--porcelain").stdout.strip() == ""


@pytest.mark.parametrize("stacked", [False, True])
def test_usage_pause_mid_rebase_restores_branch_and_pauses_clean(monkeypatch, stacked):
    import harness.conflict as conflict
    import runner
    from harness.state import RunResult, TerminalState
    from harness.usage_pause import UsagePause

    make = _make_modify_conflict_repo if stacked else _make_simple_conflict_repo
    d, _tip, _master, key, branch = make(lostwork_script=_LOSTWORK_EQUIV)
    monkeypatch.setattr(conflict, "resolve_all", _pausing_resolve_all(d))
    pre = _rev(d, "HEAD")
    try:
        g = LiveGit(d, llm=_WritingLlm(d, "feature.txt"))
        with pytest.raises(UsagePause) as exc:
            (g.autoresolve_stacked_rebase if stacked else g.rebase_onto)()
        _assert_restored(d, branch, pre)
        # The re-raised pause is clean, so the runner exits 75 (resumable), not 3.
        assert exc.value.dirty is False
        assert exc.value.purpose == "conflict-resolve:feature.txt"
        assert runner._classify_pause(exc.value, None, RunResult(TerminalState.FAILED), lambda _m: None) == "usage-pause"
    finally:
        _cleanup_full(key, branch, d)


def test_usage_pause_mid_rebase_new_file_fails_closed(monkeypatch):
    """A file the resolver created survives `reset --hard`, and a resumed run's
    `git add -A` would ship it, so the restore refuses instead of pausing."""
    import harness.conflict as conflict

    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    monkeypatch.setattr(conflict, "resolve_all", _pausing_resolve_all(d, new_file=True))
    pre = _rev(d, "HEAD")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=_WritingLlm(d, "feature.txt")).rebase_onto()
        assert exc.value.kind == "rebase-conflict"
        assert "RESTORE-FAILED after usage pause" in exc.value.detail
        assert "resolver-scratch.txt" in exc.value.detail
        assert _rebase_dirs(d) == []
        assert _rev(d, "HEAD") == pre
    finally:
        _cleanup_full(key, branch, d)

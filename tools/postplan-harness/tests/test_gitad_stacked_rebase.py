import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import threading
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.llm import reap_live_groups, run_bounded
from harness.adapters.gitad import LiveGit, _OPEN_CLOSE_MARKER_RE, _SEPARATOR_MARKER_RE
from harness.state import HarnessError


def _any_marker(line):
    return bool(re.search(_OPEN_CLOSE_MARKER_RE, line) or re.search(_SEPARATOR_MARKER_RE, line))


_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
_LOSTWORK = os.path.join(
    _REPO_ROOT, ".claude", "review-shared", "scripts", "lostwork.sh"
)
_COLLAPSE = os.path.join(
    _REPO_ROOT, ".claude", "review-shared", "scripts", "collapse-guard.sh"
)


def _sh(d, *args, check=True):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    return subprocess.run(
        ["git", "-C", d, *args], check=check, capture_output=True, text=True, env=env
    )


def _rev(d, ref):
    return subprocess.run(
        ["git", "-C", d, "rev-parse", ref],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _make_squash_repo(
    suffix=None,
    feature_branch=None,
    include_lostwork=True,
    lostwork_script=None,
    include_collapse_guard=True,
):
    """Build a squash-trap fixture. Returns (d, parent_tip, master_sha, key, branch)."""
    if suffix is None:
        suffix = uuid.uuid4().hex[:8]
    if feature_branch is None:
        feature_branch = f"feature-{suffix}"
    key = feature_branch.replace("/", "-")

    d = tempfile.mkdtemp(prefix="postplan-sq-test-")

    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    # Step 1: base commit
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    # Step 2: commit real scripts so git show <master_sha>:<path> exercises them
    scripts_dir = os.path.join(d, ".claude", "review-shared", "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    if include_lostwork:
        if lostwork_script is not None:
            open(os.path.join(scripts_dir, "lostwork.sh"), "w").write(lostwork_script)
        else:
            shutil.copy(_LOSTWORK, os.path.join(scripts_dir, "lostwork.sh"))
    if include_collapse_guard:
        shutil.copy(_COLLAPSE, os.path.join(scripts_dir, "collapse-guard.sh"))
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: proof scripts")

    # Step 3: parent branch with two commits so the squash-trap fires.
    # P1 adds parent.txt at "step1"; P2 rewrites it to "step2".
    # The squash nets parent.txt="step2", but replaying P1 against that
    # squash sees base=<absent>, ours="step2", theirs="step1" -> ADD/ADD conflict.
    _sh(d, "checkout", "-b", "parent")
    open(os.path.join(d, "parent.txt"), "w").write("step1\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: parent step1")
    open(os.path.join(d, "parent.txt"), "w").write("step2\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: parent step2")
    parent_tip = _rev(d, "HEAD")

    # Step 4: squash merge parent into master
    _sh(d, "checkout", "master")
    _sh(d, "merge", "--squash", "parent")
    _sh(d, "commit", "-m", "squash: parent")
    master_sha = _rev(d, "HEAD")

    # Step 5: feature branch from parent_tip
    _sh(d, "checkout", "-b", feature_branch, parent_tip)
    open(os.path.join(d, "feature.txt"), "w").write("feature content\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: feature work")

    # Step 6: wire origin/master ref and iblBase config
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)
    _sh(d, "config", f"branch.{feature_branch}.iblBase", parent_tip)

    # Step 7: ensure HEAD is on the feature branch
    _sh(d, "checkout", feature_branch)
    return d, parent_tip, master_sha, key, feature_branch


def _cleanup_tmp(key):
    """Remove /tmp files written by the resolver and the proof scripts."""
    safe = key  # key already has / replaced by -
    patterns = [
        f"/tmp/postplan-conflict-files-{key}.txt",
        f"/tmp/postplan-conflict-resolution-{key}.md",
        f"/tmp/postplan-lostwork-{key}.sh",
        f"/tmp/postplan-collapse-guard-{key}.sh",
        f"/tmp/pr-ready-diff-pre-{key}.patch",
        f"/tmp/pr-ready-diff-post-{key}.patch",
        f"/tmp/pr-ready-numstat-pre-{key}.txt",
        f"/tmp/pr-ready-numstat-post-{key}.txt",
        f"/tmp/pr-ready-collapse-guard-{key}-{safe}.meta",
    ]
    for p in patterns:
        if os.path.exists(p):
            os.unlink(p)


@pytest.fixture()
def squash_repo():
    d, parent_tip, master_sha, key, branch = _make_squash_repo()
    yield d, parent_tip, master_sha, key, branch
    _cleanup_tmp(key)
    shutil.rmtree(d, ignore_errors=True)


def test_plain_sync_is_clean_on_the_squash_fixture(squash_repo):
    """rebase_onto replays only the branch's own commits (iblBase..HEAD) onto master, so the
    squashed parent's commits never replay. The squash trap a plain rebase hits never fires."""
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    g.rebase_onto()
    assert not g.is_dirty()
    assert _sh(d, "merge-base", "--is-ancestor", master_sha, "HEAD", check=False).returncode == 0
    assert _sh(d, "merge-base", "--is-ancestor", parent_tip, "HEAD", check=False).returncode != 0


def test_stacked_conflict_auto_resolves_and_proves_tree_equivalent(squash_repo):
    """Happy path: resolved=True, base_sha == parent_tip, only the feature commit above master."""
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    pre_head = g.head()
    result = g.autoresolve_stacked_rebase()
    assert result.resolved is True
    assert result.reason == ""
    assert result.base_sha == parent_tip
    assert len(result.post_resolution_sha) == 40
    assert result.post_resolution_sha != pre_head
    log_out = _sh(d, "log", "--format=%s", "origin/master..HEAD").stdout.strip()
    assert log_out == "feat: feature work"


def test_carried_conflict_flag_is_rebound_to_the_rewritten_head(squash_repo):
    """A carried condition-(14) marker must survive the stacked path's own rewrite: the
    old SHA leaves history, so the new HEAD is recorded or the next run drops the hold."""
    from harness.armable import conflict_flag_path, record_conflict_resolution
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    flag = conflict_flag_path(branch)
    old_head = g.head()
    record_conflict_resolution(branch, old_head)
    try:
        result = g.autoresolve_stacked_rebase()
        assert result.resolved is True
        assert g.last_conflict_flag_state == "carried"
        recorded = open(flag).read().split()
        assert recorded == [old_head, g.head()]
        assert _sh(d, "merge-base", "--is-ancestor", old_head, "HEAD", check=False).returncode != 0
        g._reconcile_conflict_flag(branch, key, "origin/master")
        assert os.path.exists(flag)
    finally:
        if os.path.exists(flag):
            os.unlink(flag)


def test_rebind_keys_on_flag_state_not_the_log_note(squash_repo, monkeypatch):
    """The note is log text only. Rewording it must not stop the re-bind, or the hold drops."""
    from harness.armable import conflict_flag_path, record_conflict_resolution
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    flag = conflict_flag_path(branch)
    old_head = g.head()
    record_conflict_resolution(branch, old_head)
    real_reconcile = g._reconcile_conflict_flag

    def reworded(*args, **kwargs):
        real_reconcile(*args, **kwargs)
        g.last_conflict_flag_note = "reworded log line"

    monkeypatch.setattr(g, "_reconcile_conflict_flag", reworded)
    try:
        result = g.autoresolve_stacked_rebase()
        assert result.resolved is True
        assert open(flag).read().split() == [old_head, g.head()]
    finally:
        if os.path.exists(flag):
            os.unlink(flag)


def test_pre_side_patch_is_captured_against_ibl_base(squash_repo):
    """Pre-side patch uses iblBase, not origin/master, so TREE-EQUIVALENT does not false-diverge."""
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    # Capture expected pre-side before autoresolve moves HEAD
    expected_pre = subprocess.run(
        ["git", "-C", d, "diff", f"{parent_tip}...HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout
    result = g.autoresolve_stacked_rebase()
    assert result.resolved is True
    pre_patch_path = f"/tmp/pr-ready-diff-pre-{key}.patch"
    assert os.path.exists(pre_patch_path)
    assert open(pre_patch_path).read() == expected_pre


def test_resolution_keeps_both_sides_of_the_tree(squash_repo):
    """After resolution, a.txt, parent.txt and feature.txt all exist with expected contents."""
    d, parent_tip, master_sha, key, branch = squash_repo
    g = LiveGit(d)
    g.autoresolve_stacked_rebase()
    assert open(os.path.join(d, "a.txt")).read() == "base\n"
    assert open(os.path.join(d, "parent.txt")).read() == "step2\n"
    assert open(os.path.join(d, "feature.txt")).read() == "feature content\n"


def test_diverged_proof_declines_and_writes_no_manifest():
    """A proof that outputs TREE DIVERGED and exits 0 is still a decline -- the gate is conjunctive."""
    DIVERGED_STUB = (
        "#!/usr/bin/env bash\n"
        "echo 'TREE DIVERGED -- inspect before pushing'\n"
        "exit 0\n"
    )
    d, parent_tip, master_sha, key, branch = _make_squash_repo(lostwork_script=DIVERGED_STUB)
    manifest = f"/tmp/postplan-conflict-files-{key}.txt"
    if os.path.exists(manifest):
        os.unlink(manifest)
    try:
        result = LiveGit(d).autoresolve_stacked_rebase()
        assert result.resolved is False
        assert "TREE DIVERGED" in result.reason
        assert not os.path.exists(manifest)
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)


def test_missing_proof_script_declines():
    """If lostwork.sh is absent from master, the resolver declines loudly."""
    d, parent_tip, master_sha, key, branch = _make_squash_repo(include_lostwork=False)
    manifest = f"/tmp/postplan-conflict-files-{key}.txt"
    notes = f"/tmp/postplan-conflict-resolution-{key}.md"
    for p in (manifest, notes):
        if os.path.exists(p):
            os.unlink(p)
    try:
        result = LiveGit(d).autoresolve_stacked_rebase()
        assert result.resolved is False
        assert not os.path.exists(manifest)
        assert not os.path.exists(notes)
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)


def test_onto_rebase_that_still_conflicts_declines_and_leaves_history_untouched():
    """A genuine content conflict after --onto: declined, history untouched, tree clean."""
    d, parent_tip, master_sha, key, branch = _make_squash_repo()
    try:
        g = LiveGit(d)
        pre_head = g.head()
        # Add a conflicting commit on master: feature.txt with different content
        _sh(d, "checkout", "master")
        open(os.path.join(d, "feature.txt"), "w").write("master version\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", "chore: conflict seed")
        new_master = _rev(d, "HEAD")
        _sh(d, "update-ref", "refs/remotes/origin/master", new_master)
        _sh(d, "checkout", branch)
        result = g.autoresolve_stacked_rebase()
        assert result.resolved is False
        assert "still conflicts" in result.reason
        assert g.head() == pre_head
        assert not g.is_dirty()
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)


def test_tmp_state_shape_matches_what_the_reviewer_reads():
    """Branch with / in name: paths use safe key, manifest is exactly ['feature.txt']."""
    suffix = uuid.uuid4().hex[:8]
    feature_branch = f"feat/stacked-thing-{suffix}"
    d, parent_tip, master_sha, key, branch = _make_squash_repo(
        suffix=suffix, feature_branch=feature_branch
    )
    try:
        result = LiveGit(d).autoresolve_stacked_rebase()
        assert result.resolved is True
        expected_key = feature_branch.replace("/", "-")
        assert result.manifest_path == f"/tmp/postplan-conflict-files-{expected_key}.txt"
        assert result.notes_path == f"/tmp/postplan-conflict-resolution-{expected_key}.md"
        assert os.path.exists(result.manifest_path)
        assert os.path.exists(result.notes_path)
        manifest_lines = open(result.manifest_path).read().strip().splitlines()
        assert manifest_lines == ["feature.txt"]
        notes_body = open(result.notes_path).read()
        assert parent_tip in notes_body
        assert "TREE-EQUIVALENT" in notes_body
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)


def test_collapse_guard_warn_is_carried_into_the_notes():
    """COLLAPSE-GUARD: WARN reaches collapse_warn and the notes body; absent on a clean run."""
    d, parent_tip, master_sha, key, branch = _make_squash_repo()
    try:
        # First pass: no prior rewrite in reflog -> warn empty
        result1 = LiveGit(d).autoresolve_stacked_rebase()
        assert result1.resolved is True
        assert result1.collapse_warn == ""
        assert "COLLAPSE-GUARD" not in open(result1.notes_path).read()

        # Set up WARN: create a second feature branch, add a commit, reset it, so
        # the reflog has a "reset:" rewrite entry with a partially-lost prior tip.
        suffix2 = uuid.uuid4().hex[:8]
        branch2 = f"feature-warn-{suffix2}"
        key2 = branch2.replace("/", "-")
        _cleanup_tmp(key2)
        # Branch from parent_tip (still has the squash trap since origin/master unchanged)
        _sh(d, "checkout", "-b", branch2, parent_tip)
        open(os.path.join(d, "feature.txt"), "w").write("feature content\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", "feat: feature work")
        # Second commit adds extra.txt only (does NOT modify feature.txt)
        open(os.path.join(d, "extra.txt"), "w").write("extra\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", "feat: add extra")
        # Reset to first commit: "reset:" in reflog; extra.txt lost, feature.txt survives -> WARN
        _sh(d, "reset", "--hard", "HEAD^")
        _sh(d, "config", f"branch.{branch2}.iblBase", parent_tip)
        result2 = LiveGit(d).autoresolve_stacked_rebase()
        assert result2.resolved is True
        assert "COLLAPSE-GUARD: WARN" in result2.collapse_warn
        assert "COLLAPSE-GUARD" in open(result2.notes_path).read()
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)
        for p in glob.glob("/tmp/postplan-conflict-*feature-warn-*.txt"):
            os.unlink(p)
        for p in glob.glob("/tmp/postplan-conflict-*feature-warn-*.md"):
            os.unlink(p)
        for p in glob.glob("/tmp/pr-ready-*feature-warn-*"):
            os.unlink(p)
        for p in glob.glob("/tmp/postplan-*feature-warn-*"):
            if os.path.exists(p):
                os.unlink(p)


def test_onto_conflict_declines_today():
    """Characterization: --onto rebase that conflicts pins the exact reason prefix and leaves no rebase dir."""
    d, parent_tip, master_sha, key, branch = _make_squash_repo()
    try:
        g = LiveGit(d)
        pre_head = g.head()
        # Plant a conflicting change on master so the --onto replay conflicts
        _sh(d, "checkout", "master")
        open(os.path.join(d, "feature.txt"), "w").write("master version\n")
        _sh(d, "add", "-A")
        _sh(d, "commit", "-m", "chore: conflict seed")
        new_master = _rev(d, "HEAD")
        _sh(d, "update-ref", "refs/remotes/origin/master", new_master)
        _sh(d, "checkout", branch)
        result = g.autoresolve_stacked_rebase()
        assert result.resolved is False
        assert result.reason.startswith("--onto rebase still conflicts:")
        assert g.head() == pre_head
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
        assert not os.path.exists(os.path.join(d, ".git", "rebase-apply"))
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)


# ── LLM-driven resolution tests (scenarios 1-3, 8) ───────────────────────────

_LOSTWORK_EQUIV = (
    "#!/usr/bin/env bash\n"
    "echo 'TREE-EQUIVALENT'\n"
    "exit 0\n"
)
_LOSTWORK_DIVERGED = (
    "#!/usr/bin/env bash\n"
    "echo 'TREE DIVERGED -- inspect before pushing'\n"
    "exit 0\n"
)
_CONFLICT_MARKERS = "<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n"


class _WritingLlm:
    """Stub LLM: writes a fixed content to a pre-configured path on each resolve call.

    Avoids parsing the prompt so a prompt reword does not break the test.
    """

    def __init__(self, worktree: str, resolve_path: str, *,
                 content: str = "merged content\n",
                 review_reply: str = "CONFLICT-REVIEW=CLEAN\n"):
        self.calls: list[dict] = []
        self._full_path = os.path.join(worktree, resolve_path)
        self._content = content
        self._review_reply = review_reply

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools,
                    denied_tools=(), add_dirs=(), max_turns=None, **_):
        self.calls.append({"purpose": purpose, "allowed_tools": allowed_tools,
                           "denied_tools": denied_tools})
        if purpose == "conflict-review":
            return self._review_reply
        # conflict-resolve:<path>: write the configured content
        with open(self._full_path, "w") as fh:
            fh.write(self._content)
        return "RESOLVED"


def _make_modify_conflict_repo(lostwork_script: str = None):
    """Squash-trap fixture where feature.txt exists from the base commit.

    Stage 1 (base = parent_tip): "base content"
    Stage 2 (ours = master):     "master version"
    Stage 3 (theirs = feature):  "feature version"

    All three stages present -> classify() allows resolution.
    Returns (d, parent_tip, master_sha, key, branch).
    """
    suffix = uuid.uuid4().hex[:8]
    branch = f"feature-mc-{suffix}"
    key = branch  # no / or :

    d = tempfile.mkdtemp(prefix="postplan-mc-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    # Base commit: feature.txt present so both sides can MODIFY it
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    open(os.path.join(d, "feature.txt"), "w").write("base content\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    # Proof scripts committed to master
    scripts_dir = os.path.join(d, ".claude", "review-shared", "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    open(os.path.join(scripts_dir, "lostwork.sh"), "w").write(
        lostwork_script or _LOSTWORK_EQUIV
    )
    shutil.copy(_COLLAPSE, os.path.join(scripts_dir, "collapse-guard.sh"))
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: proof scripts")

    # Parent branch: squash-trap on parent.txt (does not touch feature.txt)
    _sh(d, "checkout", "-b", "parent")
    open(os.path.join(d, "parent.txt"), "w").write("step1\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: parent step1")
    open(os.path.join(d, "parent.txt"), "w").write("step2\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: parent step2")
    parent_tip = _rev(d, "HEAD")

    # Squash merge parent; add conflict seed on master
    _sh(d, "checkout", "master")
    _sh(d, "merge", "--squash", "parent")
    _sh(d, "commit", "-m", "squash: parent")
    open(os.path.join(d, "feature.txt"), "w").write("master version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: master version of feature")
    master_sha = _rev(d, "HEAD")
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)

    # Feature branch from parent_tip: modifies feature.txt
    _sh(d, "checkout", "-b", branch, parent_tip)
    open(os.path.join(d, "feature.txt"), "w").write("feature version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: feature work")
    _sh(d, "config", f"branch.{branch}.iblBase", parent_tip)

    return d, parent_tip, master_sha, key, branch


def _make_simple_conflict_repo(lostwork_script: str = None):
    """Plain modify/modify conflict against origin/master, with no squash trap.

    rebase_onto() runs `git rebase origin/master`, so the squash-trap fixtures replay
    the already-squashed parent commits and hit the class gate on a delete/add pair
    before the resolver is reached. This fixture leaves feature.txt as the only
    conflicted path, with all three stages present so classify() allows resolution.
    Returns (d, base_sha, master_sha, key, branch).
    """
    suffix = uuid.uuid4().hex[:8]
    branch = f"feature-sc-{suffix}"
    key = branch  # no / or :

    d = tempfile.mkdtemp(prefix="postplan-sc-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    open(os.path.join(d, "a.txt"), "w").write("base\n")
    open(os.path.join(d, "feature.txt"), "w").write("base content\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    scripts_dir = os.path.join(d, ".claude", "review-shared", "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    open(os.path.join(scripts_dir, "lostwork.sh"), "w").write(
        lostwork_script or _LOSTWORK_EQUIV
    )
    shutil.copy(_COLLAPSE, os.path.join(scripts_dir, "collapse-guard.sh"))
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: proof scripts")
    base_sha = _rev(d, "HEAD")

    open(os.path.join(d, "feature.txt"), "w").write("master version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: master version of feature")
    master_sha = _rev(d, "HEAD")
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)

    _sh(d, "checkout", "-b", branch, base_sha)
    open(os.path.join(d, "feature.txt"), "w").write("feature version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: feature work")

    return d, base_sha, master_sha, key, branch


def _make_migration_conflict_repo():
    """Minimal repo with an add-add conflict on a SQL migration file.

    The migration class gate in classify() fires before stages are checked,
    so stages {2, 3} triggers abort_and_restore() with zero LLM calls.
    Returns (d, key, branch).
    """
    migration = "ibl5/migrations/20240101_test.sql"
    suffix = uuid.uuid4().hex[:8]
    branch = f"feature-sql-{suffix}"
    key = branch  # no / or :

    d = tempfile.mkdtemp(prefix="postplan-sql-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    # Base commit
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")
    base_sha = _rev(d, "HEAD")

    # Proof scripts
    scripts_dir = os.path.join(d, ".claude", "review-shared", "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    open(os.path.join(scripts_dir, "lostwork.sh"), "w").write(_LOSTWORK_EQUIV)
    shutil.copy(_COLLAPSE, os.path.join(scripts_dir, "collapse-guard.sh"))
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: proof scripts")

    # Master adds the SQL migration
    os.makedirs(os.path.join(d, "ibl5", "migrations"), exist_ok=True)
    open(os.path.join(d, migration), "w").write("-- master schema\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: master migration")
    master_sha = _rev(d, "HEAD")
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)

    # Feature branch from base_sha: adds the same migration file (add-add conflict)
    _sh(d, "checkout", "-b", branch, base_sha)
    os.makedirs(os.path.join(d, "ibl5", "migrations"), exist_ok=True)
    open(os.path.join(d, migration), "w").write("-- feature schema\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: feature migration")
    _sh(d, "config", f"branch.{branch}.iblBase", base_sha)

    return d, key, branch


def _cleanup_full(key: str, branch: str, d: str) -> None:
    """Full cleanup: standard /tmp files + verdict artifacts + flag + dirs + worktree."""
    from harness.armable import conflict_flag_path as _cfp
    from harness.conflict import purge_verdict_artifacts

    _cleanup_tmp(key)
    purge_verdict_artifacts(key)
    flag = _cfp(branch)
    if os.path.exists(flag):
        os.unlink(flag)
    for extra in [f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"]:
        if os.path.exists(extra):
            os.unlink(extra)
    for dpath in [
        f"/tmp/postplan-conflict-review-{key}",
        f"/tmp/postplan-conflict-stages-{key}",
    ]:
        if os.path.exists(dpath):
            shutil.rmtree(dpath, ignore_errors=True)
    if d and os.path.exists(d):
        shutil.rmtree(d, ignore_errors=True)


def test_autoresolve_llm_happy_path():
    """Scenario 1: resolve+proof+clean-review yields resolved=True, flag and verdict written."""
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt",
                      content="merged content\n",
                      review_reply="CONFLICT-REVIEW=CLEAN\n")
    try:
        pre_head = _rev(d, "HEAD")
        result = LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert result.resolved is True
        assert result.auto_resolved is True
        assert result.post_resolution_sha != pre_head
        from harness.armable import conflict_flag_path, conflict_verdict_for
        assert os.path.exists(conflict_flag_path(branch))
        recorded = open(conflict_flag_path(branch)).read().split()
        assert len(recorded) == 1 and len(recorded[0]) == 40
        assert _sh(d, "merge-base", "--is-ancestor", recorded[0], "HEAD",
                   check=False).returncode == 0
        assert conflict_verdict_for(branch) == "CONFLICT-REVIEW=CLEAN"
        sidecar = f"/tmp/postplan-conflict-sha-{key}.txt"
        assert open(sidecar).read().strip() == result.post_resolution_sha
    finally:
        _cleanup_full(key, branch, d)


def test_autoresolve_llm_proof_failure_rc0():
    """Scenario 2: conjunctive gate — TREE DIVERGED with rc 0 still aborts+restores."""
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_DIVERGED
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        pre_head = _rev(d, "HEAD")
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert _rev(d, "HEAD") == pre_head
        status = subprocess.run(
            ["git", "-C", d, "status", "--porcelain"],
            capture_output=True, text=True, check=True
        ).stdout
        tracked = [l for l in status.splitlines() if l.strip() and not l.startswith("?? ")]
        assert not tracked
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
        assert not os.path.exists(os.path.join(d, ".git", "rebase-apply"))
        from harness.armable import conflict_flag_path
        assert not os.path.exists(conflict_flag_path(branch))
    finally:
        _cleanup_full(key, branch, d)


@pytest.mark.parametrize("site", ["ladder", "adaptation-review"])
def test_autoresolve_refusal_keeps_its_kind(monkeypatch, site):
    """A refused model call after the replay restores the branch and stays llm-refusal."""
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_DIVERGED
    )

    def refused(*a, **k):
        raise HarnessError("llm-refusal", "refused")

    live = LiveGit(d, llm=_WritingLlm(d, "feature.txt", content="merged content\n"))
    if site == "ladder":
        monkeypatch.setattr("harness.conflict_ladder.make_opus_rung",
                            lambda: ("opus", refused))
    else:
        monkeypatch.setattr(live, "_prove_with_adaptations", refused)
    try:
        pre_head = _rev(d, "HEAD")
        with pytest.raises(HarnessError) as exc:
            live.autoresolve_stacked_rebase()
        assert exc.value.kind == "llm-refusal"
        assert _rev(d, "HEAD") == pre_head
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_full(key, branch, d)


def test_autoresolve_llm_round_cap():
    """Scenario 3: stub leaves markers every round; after MAX_RESOLVE_ROUNDS calls, abort+restore."""
    from harness.conflict import MAX_RESOLVE_ROUNDS
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt", content=_CONFLICT_MARKERS)
    try:
        pre_head = _rev(d, "HEAD")
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert _rev(d, "HEAD") == pre_head
        resolve_calls = [c for c in llm.calls
                         if c["purpose"].startswith("conflict-resolve:")]
        assert len(resolve_calls) == MAX_RESOLVE_ROUNDS
        from harness.armable import conflict_flag_path
        assert not os.path.exists(conflict_flag_path(branch))
    finally:
        _cleanup_full(key, branch, d)


def test_autoresolve_llm_unresolvable_migration():
    """Scenario 8: migration class gate fires before LLM — abort+restore, zero call_tooled calls."""
    d, key, branch = _make_migration_conflict_repo()
    llm = _WritingLlm(d, "ibl5/migrations/20240101_test.sql", content="-- merged\n")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert len(llm.calls) == 0
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_full(key, branch, d)


def test_proof_gate_is_conjunctive():
    """rc≠0 with TREE-EQUIVALENT in stdout is still a decline — gate requires BOTH rc=0 AND stdout."""
    EQUIV_BUT_FAILING = (
        "#!/usr/bin/env bash\n"
        "echo 'TREE-EQUIVALENT'\n"
        "exit 1\n"
    )
    d, parent_tip, master_sha, key, branch = _make_squash_repo(lostwork_script=EQUIV_BUT_FAILING)
    manifest = f"/tmp/postplan-conflict-files-{key}.txt"
    if os.path.exists(manifest):
        os.unlink(manifest)
    try:
        result = LiveGit(d).autoresolve_stacked_rebase()
        assert result.resolved is False
        assert "tree proof failed" in result.reason
        assert not os.path.exists(manifest)
    finally:
        _cleanup_tmp(key)
        shutil.rmtree(d, ignore_errors=True)

    # Row 20's second arm: rc 0 with TREE DIVERGED in stdout is also a decline.
    # This is the arm a non-conjunctive gate would wrongly admit, since rc says pass.
    d2, _, _, key2, _ = _make_squash_repo(lostwork_script=_LOSTWORK_DIVERGED)
    manifest2 = f"/tmp/postplan-conflict-files-{key2}.txt"
    if os.path.exists(manifest2):
        os.unlink(manifest2)
    try:
        result2 = LiveGit(d2).autoresolve_stacked_rebase()
        assert result2.resolved is False
        assert "tree proof failed" in result2.reason
        assert not os.path.exists(manifest2)
    finally:
        _cleanup_tmp(key2)
        shutil.rmtree(d2, ignore_errors=True)


def test_simple_path_pre_patch():
    """rebase_onto() captures the pre-patch before aborting on conflict."""
    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV)
    patch_path = f"/tmp/pr-ready-diff-pre-{key}.patch"
    if os.path.exists(patch_path):
        os.unlink(patch_path)
    try:
        g = LiveGit(d)
        with pytest.raises(HarnessError) as exc:
            g.rebase_onto()
        assert exc.value.kind == "rebase-conflict"
        assert os.path.exists(patch_path), "pre-patch was not written before abort"
        assert "feature.txt" in open(patch_path).read()
    finally:
        _cleanup_full(key, branch, d)


def test_whole_tree_sweep_live():
    """Whole-tree sweep aborts+restores when a committed file outside the conflict set has markers."""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    # Plant a conflict marker in a committed file that is outside the conflict set.
    outside_path = os.path.join(d, "outside.txt")
    with open(outside_path, "w") as fh:
        fh.write("<<<<<<< HEAD\npre-existing marker\n")
    subprocess.run(["git", "-C", d, "add", "outside.txt"],
                   check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", d, "commit", "--amend", "--no-edit"],
                   check=True, capture_output=True, env=env)
    pre_head = _rev(d, "HEAD")
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert "conflict markers survive" in exc.value.detail
        assert _rev(d, "HEAD") == pre_head
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_full(key, branch, d)


def test_marker_sweep_rc_failure_fails_closed(monkeypatch):
    """A marker sweep that fails with rc >= 2 must abort and restore, not pass.

    Mutation it catches: read the sweep through `self._run(..., check=False)`, which
    returns stdout and discards the return code. A rejected argv writes to stderr, so
    stdout is empty and the gate passes vacuously with markers unexamined.
    """
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    pre_head = _rev(d, "HEAD")
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")

    real_run_out = LiveGit._run_out

    def patched_run_out(self, *args):
        # Only intercept the grep sweep call (identified by "grep" and "HEAD" in args)
        if args[0] == "grep" and "HEAD" in args:
            return (129, "error: unknown option")
        return real_run_out(self, *args)

    monkeypatch.setattr(LiveGit, "_run_out", patched_run_out)

    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert "marker sweep failed rc=129" in exc.value.detail
        assert _rev(d, "HEAD") == pre_head
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_autoresolve_happy_path():
    """rebase_onto()'s auto-resolve branch runs end to end when an LLM is present.

    Every other auto-resolve test drives autoresolve_stacked_rebase(), so without this
    the sweep triage, the UTF-8 assertion and the _record_resolution restore wrap that
    rebase_onto() also carries would ship unexercised.
    """
    d, base_sha, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    from harness.armable import conflict_flag_path
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        g = LiveGit(d, llm=llm)
        g.rebase_onto()
        assert g.last_conflict_resolution is not None
        assert g.last_conflict_resolution.auto_resolved is True
        assert "feature.txt" in g.last_conflict_resolution.resolved_files
        assert os.path.exists(conflict_flag_path(branch))
        assert _rev(d, "HEAD") != base_sha
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_marker_sweep_rc_failure_fails_closed(monkeypatch):
    """rebase_onto()'s sweep must fail closed on rc >= 2, the same as the stacked path.

    Mutation it catches: read the sweep through `self._run(..., check=False)`, which
    returns stdout and discards the return code. A rejected argv writes to stderr, so
    stdout is empty and the gate passes vacuously with markers unexamined.
    """
    d, base_sha, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    pre_head = _rev(d, "HEAD")
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")

    real_run_out = LiveGit._run_out

    def patched_run_out(self, *args):
        if args[0] == "grep" and "HEAD" in args:
            return (129, "error: unknown option")
        return real_run_out(self, *args)

    monkeypatch.setattr(LiveGit, "_run_out", patched_run_out)

    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).rebase_onto()
        assert exc.value.kind == "rebase-conflict"
        assert "marker sweep failed rc=129" in exc.value.detail
        assert _rev(d, "HEAD") == pre_head
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_full(key, branch, d)


# ── backlog#1614: bare separators are swept on conflicted paths only ──────────

_SETEXT_HEADING = "Title\n=======\n"
_FULL_HUNK = "<<<<<<< HEAD\nx\n=======\ny\n>>>>>>> topic\n"


def _plant(d, rel, text):
    """Amend HEAD to carry a committed file that is outside the conflict set."""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }
    with open(os.path.join(d, rel), "w") as fh:
        fh.write(text)
    subprocess.run(["git", "-C", d, "add", rel],
                   check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", d, "commit", "--amend", "--no-edit"],
                   check=True, capture_output=True, env=env)


def _record_sweeps(monkeypatch):
    """Record the argv of every marker-sweep grep, then run the real one."""
    calls = []
    real_run_out = LiveGit._run_out

    def recording_run_out(self, *args):
        if args[0] == "grep" and "HEAD" in args:
            calls.append(args)
        return real_run_out(self, *args)

    monkeypatch.setattr(LiveGit, "_run_out", recording_run_out)
    return calls


def test_rebase_onto_ignores_setext_heading_outside_inventory():
    d, base_sha, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        _plant(d, "notes.md", _SETEXT_HEADING)
        g = LiveGit(d, llm=llm)
        g.rebase_onto()
        assert g.last_conflict_resolution is not None
        assert g.last_conflict_resolution.auto_resolved is True
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_marker_hunk_outside_inventory_aborts():
    d, base_sha, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        _plant(d, "outside.txt", _FULL_HUNK)
        pre_head = _rev(d, "HEAD")
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).rebase_onto()
        assert exc.value.kind == "rebase-conflict"
        assert "conflict markers survive" in exc.value.detail
        assert _rev(d, "HEAD") == pre_head
    finally:
        _cleanup_full(key, branch, d)


def test_rebase_onto_sweep_scopes_separator_to_inventory(monkeypatch):
    d, base_sha, master_sha, key, branch = _make_simple_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    calls = _record_sweeps(monkeypatch)
    try:
        LiveGit(d, llm=llm).rebase_onto()
        assert any(_SEPARATOR_MARKER_RE in c and ":(literal)feature.txt" in c
                   for c in calls), calls
    finally:
        _cleanup_full(key, branch, d)


def test_stacked_rebase_ignores_setext_heading_outside_inventory():
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt",
                      content="merged content\n",
                      review_reply="CONFLICT-REVIEW=CLEAN\n")
    try:
        _plant(d, "notes.md", _SETEXT_HEADING)
        pre_head = _rev(d, "HEAD")
        result = LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert result.resolved is True
        assert result.auto_resolved is True
        assert result.post_resolution_sha != pre_head
    finally:
        _cleanup_full(key, branch, d)


def test_stacked_rebase_marker_hunk_outside_inventory_aborts():
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        _plant(d, "outside.txt", _FULL_HUNK)
        pre_head = _rev(d, "HEAD")
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert "conflict markers survive" in exc.value.detail
        assert _rev(d, "HEAD") == pre_head
    finally:
        _cleanup_full(key, branch, d)


def test_stacked_rebase_sweep_scopes_separator_to_inventory(monkeypatch):
    d, parent_tip, master_sha, key, branch = _make_modify_conflict_repo(
        lostwork_script=_LOSTWORK_EQUIV
    )
    llm = _WritingLlm(d, "feature.txt",
                      content="merged content\n",
                      review_reply="CONFLICT-REVIEW=CLEAN\n")
    calls = _record_sweeps(monkeypatch)
    try:
        LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert any(_SEPARATOR_MARKER_RE in c and ":(literal)feature.txt" in c
                   for c in calls), calls
    finally:
        _cleanup_full(key, branch, d)


# ── Bug 1: conflict marker regex tightness ────────────────────────────────────

def test_conflict_marker_re_rejects_80char_equals_separator():
    """80-char === separator (sim-recap-exemplar.txt) must NOT be a conflict marker.

    The old pattern ^={7} matched any line starting with 7+ = signs, so the
    80-char separator fired a false-positive that blocked PRs #2453 and #2465.
    """
    separator = "=" * 80
    assert not _any_marker(separator), (
        f"_any_marker should not match 80-char separator: {separator!r}"
    )


def test_conflict_marker_re_matches_real_markers():
    """Real git conflict markers must still be detected."""
    real_markers = [
        "<<<<<<< HEAD",
        "<<<<<<< ",
        "=======",
        ">>>>>>> branch-name",
        ">>>>>>> ",
        "||||||| base",
    ]
    for line in real_markers:
        assert _any_marker(line), (
            f"_any_marker should match real conflict marker: {line!r}"
        )


def test_conflict_marker_re_rejects_non_marker_equals_prefixed():
    """Lines with more than 7 = signs that are not exactly 7 should not match."""
    non_markers = [
        "=" * 8,    # 8 = signs (too many for exact-7)
        "=" * 20,   # 20 = signs
        "=" * 79,   # 79 = signs
        "=" * 80,   # 80 = signs (the separator from sim-recap-exemplar.txt)
        "======= with text",  # 7 = followed by space then text (not an exact-7-alone line)
    ]
    for line in non_markers:
        assert not _any_marker(line), (
            f"_any_marker should not match non-marker line: {line!r}"
        )


# ── emergency_abort: SIGTERM restore of a stopped rebase ─────────────────────

def _stopped_rebase_repo():
    """A branch stopped mid-rebase on a modify/modify conflict.
    Returns (d, branch, pre_sha)."""
    d, _base, _master, _key, branch = _make_simple_conflict_repo()
    pre = _rev(d, "HEAD")
    r = _sh(d, "rebase", "origin/master", check=False)
    assert r.returncode != 0, "fixture must stop on a conflict"
    return d, branch, pre


def _rebase_in_progress(d):
    for name in ("rebase-merge", "rebase-apply"):
        p = _sh(d, "rev-parse", "--git-path", name).stdout.strip()
        if os.path.exists(os.path.join(d, p)):
            return True
    return False


def test_emergency_abort_restores_stopped_rebase():
    d, branch, pre = _stopped_rebase_repo()
    try:
        g = LiveGit(d)
        g._pre_rebase_sha = pre
        g.emergency_abort()
        assert not _rebase_in_progress(d)
        assert _sh(d, "symbolic-ref", "--short", "HEAD").stdout.strip() == branch
        assert _rev(d, "HEAD") == pre
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _kill_git_child_holding_lock(d, tmp_path):
    """Run a stand-in `git -C d rebase` that takes index.lock and hangs, then reap it
    the way the SIGTERM handler does. Returns reap_live_groups()'s result."""
    lock = os.path.join(d, ".git", "index.lock")
    ready = tmp_path / "ready"
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    # exec leaves one process to kill: a SIGKILL during a fork can miss the new child.
    # The sleep keeps the lock's mtime clear of the coarse filesystem clock at start.
    fake.write_text(f"#!/bin/sh\nsleep 0.2\n[ -e {lock} ] || : > {lock}\n: > {ready}\nexec sleep 300\n")
    fake.chmod(0o755)
    argv = ["git", "-C", d, "rebase", "--continue"]
    env = {**os.environ, "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"}
    t = threading.Thread(
        target=lambda: run_bounded(argv, step="git rebase", timeout=60, env=env), daemon=True)
    t.start()
    deadline = time.monotonic() + 10
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready.exists()
    killed = reap_live_groups()
    t.join(10)
    assert [a for a, _ in killed] == [argv]
    return killed


def test_emergency_abort_clears_the_killed_childs_index_lock(tmp_path):
    d, branch, pre = _stopped_rebase_repo()
    try:
        killed = _kill_git_child_holding_lock(d, tmp_path)
        lock = os.path.join(d, ".git", "index.lock")
        assert os.path.exists(lock)
        g = LiveGit(d)
        g._pre_rebase_sha = pre
        g.killed_children = killed
        g.emergency_abort()
        assert not os.path.exists(lock)
        assert not _rebase_in_progress(d)
        assert _rev(d, "HEAD") == pre
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_emergency_abort_keeps_a_lock_older_than_the_killed_child(tmp_path):
    d, _branch, pre = _stopped_rebase_repo()
    try:
        lock = os.path.join(d, ".git", "index.lock")
        open(lock, "w").close()
        os.utime(lock, (time.time() - 60,) * 2)
        killed = _kill_git_child_holding_lock(d, tmp_path)
        g = LiveGit(d)
        g._pre_rebase_sha = pre
        g.killed_children = killed
        g.emergency_abort()
        assert os.path.exists(lock)
        assert _rebase_in_progress(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize("sub", [["rev-parse", "HEAD"], ["show", "HEAD"], ["fetch", "origin"],
                                 ["grep", "-l", "x"], ["ls-tree", "-z", "HEAD"], ["config", "--get", "x.y"],
                                 ["update-ref", "HEAD", "HEAD"]])
def test_emergency_abort_keeps_a_lock_a_killed_reader_cannot_have_taken(sub):
    d, _branch, pre = _stopped_rebase_repo()
    try:
        lock = os.path.join(d, ".git", "index.lock")
        open(lock, "w").close()
        g = LiveGit(d)
        g._pre_rebase_sha = pre
        g.killed_children = [(["git", "-C", d, *sub], time.time() - 60)]
        g.emergency_abort()
        assert os.path.exists(lock)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_emergency_abort_is_noop_when_not_armed():
    d, _branch, _pre = _stopped_rebase_repo()
    try:
        LiveGit(d).emergency_abort()
        assert _rebase_in_progress(d), "an unarmed abort must not touch the tree"
    finally:
        _sh(d, "rebase", "--abort", check=False)
        shutil.rmtree(d, ignore_errors=True)


def test_rebase_onto_disarms_after_a_raise():
    d, _base, _master, key, branch = _make_simple_conflict_repo(
        lostwork_script="#!/usr/bin/env bash\nexit 1\n")
    try:
        g = LiveGit(d)
        with pytest.raises(HarnessError):
            g.rebase_onto()
        assert g._pre_rebase_sha is None
    finally:
        _cleanup_full(key, branch, d)

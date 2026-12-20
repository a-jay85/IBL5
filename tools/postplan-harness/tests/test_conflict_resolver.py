"""Unit and negative-path tests for conflict.py resolver, abort/restore, and verdict."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.adapters.gitad import LiveGit
from harness.conflict import (
    MAX_RESOLVE_ROUNDS,
    ConflictInventory,
    ConflictResolutionResult,
    _nul_paths,
    _other_path_digests,
    _other_path_edits,
    _status_entries,
    _status_line,
    _unmerged_paths,
    abort_and_restore,
    inventory_conflicts,
    parse_verdict,
    purge_verdict_artifacts,
    resolve_all,
    resolve_one,
    review_resolution,
)
from harness.state import HarnessError

_REPO_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
_COLLAPSE = os.path.join(
    _REPO_ROOT, ".claude", "review-shared", "scripts", "collapse-guard.sh"
)
_LOSTWORK_EQUIV = (
    "#!/usr/bin/env bash\n"
    "echo 'TREE-EQUIVALENT'\n"
    "exit 0\n"
)


# ── Stub helpers ──────────────────────────────────────────────────────────────

class _StubLlm:
    """Records call_tooled kwargs; replies are driven by a list — strings or exceptions."""
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools,
                    denied_tools=(), add_dirs=(), max_turns=None, **_):
        self.calls.append({
            "purpose": purpose, "model": model,
            "allowed_tools": allowed_tools, "denied_tools": denied_tools,
            "add_dirs": add_dirs, "prompt": prompt,
        })
        if not self.replies:
            return "FAILED"
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class _StubRun:
    """Minimal git-run stub for resolver unit tests."""
    def __init__(self, worktree: str, porcelain_before="", porcelain_after=""):
        self.worktree = worktree
        self._status_calls = 0
        self.porcelain_before = porcelain_before
        self.porcelain_after = porcelain_after
        self.calls: list[tuple] = []

    def __call__(self, *args, check=True) -> str:
        self.calls.append(args)
        first = args[0] if args else ""
        if first == "status":
            self._status_calls += 1
            return self.porcelain_after if self._status_calls > 1 else self.porcelain_before
        if first == "add":
            return ""
        if first == "ls-files":
            return ""
        if first == "show":
            return "base content\n"
        if first == "rev-parse":
            if "--git-path" in args:
                return "/nonexistent/path"
            return "abc1234"
        if first in ("rebase", "reset"):
            return ""
        return ""


class _WritingLlm:
    """Stub LLM that writes fixed content to a pre-configured path on resolve calls."""
    def __init__(self, worktree: str, resolve_path: str, *,
                 content: str = "merged content\n",
                 review_reply: str = "CONFLICT-REVIEW=CLEAN\n"):
        self.calls: list[dict] = []
        self._full_path = os.path.join(worktree, resolve_path)
        self._content = content
        self._review_reply = review_reply

    def call_tooled(self, purpose, model, prompt, *, cwd, allowed_tools,
                    denied_tools=(), add_dirs=(), max_turns=None, **_):
        self.calls.append({"purpose": purpose})
        if purpose == "conflict-review":
            return self._review_reply
        with open(self._full_path, "w") as fh:
            fh.write(self._content)
        return "RESOLVED"


def _make_temp_file(worktree: str, path: str, content: str) -> None:
    full = os.path.join(worktree, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as fh:
        fh.write(content)


# ── Phase 2e: resolver unit tests ──────────────────────────────────────────────

def test_happy_path(tmp_path):
    """Resolver stub replying RESOLVED with clean content succeeds in one round."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved content\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    success, reason = resolve_one(llm, run, worktree=worktree, key="test-key", path=path)
    assert success is True
    assert reason == ""
    assert any(c[0] == "add" for c in run.calls)
    assert len(llm.calls) == 1


def test_round_cap(tmp_path):
    """Surviving conflict marker consumes all rounds then returns round cap exceeded."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n")

    llm = _StubLlm(["RESOLVED"] * MAX_RESOLVE_ROUNDS)
    run = _StubRun(worktree)
    success, reason = resolve_one(llm, run, worktree=worktree, key="test-key", path=path)
    assert success is False
    assert reason.startswith(f"round cap exceeded: {path}")
    assert len(llm.calls) == MAX_RESOLVE_ROUNDS


def test_resolver_declines(tmp_path):
    """FAILED reply returns resolver declined: after exactly one call."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "content\n")

    llm = _StubLlm(["FAILED"])
    run = _StubRun(worktree)
    success, reason = resolve_one(llm, run, worktree=worktree, key="test-key", path=path)
    assert success is False
    assert reason == f"resolver declined: {path}"
    assert len(llm.calls) == 1


def test_decline_reason_carries_model_text(tmp_path):
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "content\n")

    llm = _StubLlm(["line a\n\nwhy: both sides rewrote X\nFAILED"])
    success, reason = resolve_one(llm, _StubRun(worktree), worktree=worktree, key="test-key", path=path)
    assert success is False
    assert reason == "resolver declined: app/foo.py (model: line a why: both sides rewrote X)"


def test_decline_reason_is_capped_and_cannot_mimic_tree_proof(tmp_path):
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "content\n")

    llm = _StubLlm(["x" * 1000 + " tree proof failed\nFAILED"])
    success, reason = resolve_one(llm, _StubRun(worktree), worktree=worktree, key="test-key", path=path)
    assert success is False
    prefix = f"resolver declined: {path} (model: "
    assert reason.startswith(prefix) and reason.endswith(")")
    assert len(reason[len(prefix):-1]) <= 300
    assert "tree proof failed" not in reason


def test_blast_radius(tmp_path):
    """Stub dirtying a second path is refused on the first round."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    other = "app/other.py"
    _make_temp_file(worktree, path, "resolved\n")

    run = _StubRun(worktree, porcelain_before="", porcelain_after=f" M {other}\0")
    llm = _StubLlm(["RESOLVED"] * MAX_RESOLVE_ROUNDS)
    success, reason = resolve_one(llm, run, worktree=worktree, key="test-key", path=path)
    assert success is False
    assert reason.startswith("resolver edited other paths: app/foo.py: app/other.py")
    assert len(llm.calls) == 1


def test_nul_paths_keeps_spaced_arrow_and_quote_names():
    out = 'a b.txt\0x -> y.txt\0q"t.txt\0'
    assert _nul_paths(out) == ["a b.txt", "x -> y.txt", 'q"t.txt']
    assert _nul_paths("") == []


def test_unmerged_paths_reads_name_after_first_tab():
    out = "100644 aaa 1\tsp ace.txt\x00100644 bbb 3\ttab\there.txt\x00junk-no-tab\x00"
    assert _unmerged_paths(out) == ["sp ace.txt", "tab\there.txt"]


def test_resolver_tool_allowlist(tmp_path):
    """Recorded kwargs carry allowed_tools == ('Read', 'Write', 'Edit') and a non-empty add_dirs."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    resolve_one(llm, run, worktree=worktree, key="test-key", path=path)
    assert llm.calls[0]["allowed_tools"] == ("Read", "Write", "Edit")
    assert len(llm.calls[0]["add_dirs"]) > 0


def test_resolver_add_dirs_is_exactly_stage_dir(tmp_path):
    """add_dirs stays the stage dir: citations.txt and the whole-file fallback need it."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    resolve_one(llm, run, worktree=worktree, key="pin-key", path=path)
    assert llm.calls[0]["add_dirs"] == ("/tmp/postplan-conflict-stages-pin-key",)


def test_resolver_denied_tools_unchanged(tmp_path):
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    resolve_one(llm, run, worktree=worktree, key="pin-key", path=path)
    assert llm.calls[0]["denied_tools"] == ("Bash", "Agent")
    assert llm.calls[0]["allowed_tools"] == ("Read", "Write", "Edit")


def test_resolver_modify_delete_keeps_whole_file_prompt(tmp_path):
    """A modify/delete conflict keeps the whole-file prompt with the stage path."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    resolve_one(
        llm, run, worktree=worktree, key="md-key", path=path,
        stages=frozenset({1, 2}), branch_stage=2,
    )
    prompt = llm.calls[0]["prompt"]
    assert "Read all three before deciding" in prompt
    assert "(absent: this side deleted the file)" in prompt
    assert "/tmp/postplan-conflict-stages-md-key/base/app__foo.py" in prompt


def test_resolver_identical_stages_keeps_whole_file_prompt(tmp_path):
    """Identical stages have no real conflict, so the whole-file prompt stays."""
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    run = _StubRun(worktree)
    resolve_one(llm, run, worktree=worktree, key="same-key", path=path)
    prompt = llm.calls[0]["prompt"]
    assert "Read all three before deciding" in prompt
    assert "hunk context" not in prompt


# ── Phase 3e: negative-path restore tests (real temp git repo) ──────────────

def _sh(d, *args, check=True):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", d, *args], check=check,
                          capture_output=True, text=True, env=env)


def _make_conflict_repo():
    """Temp repo with a genuine rebase conflict. Returns (d, pre_sha, branch)."""
    d = tempfile.mkdtemp(prefix="conflict-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    open(os.path.join(d, "a.txt"), "w").write("base\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    _sh(d, "checkout", "-b", "feat")
    open(os.path.join(d, "a.txt"), "w").write("feature version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: change a.txt")
    pre_sha = _sh(d, "rev-parse", "HEAD").stdout.strip()

    _sh(d, "checkout", "master")
    open(os.path.join(d, "a.txt"), "w").write("master version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "master change")
    _sh(d, "update-ref", "refs/remotes/origin/master",
        _sh(d, "rev-parse", "HEAD").stdout.strip())
    _sh(d, "checkout", "feat")
    return d, pre_sha, "feat"


def _live_run(d):
    def run(*args, check=True):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        r = subprocess.run(["git", "-C", d, *args], capture_output=True,
                           text=True, errors="replace", env=env)
        if check and r.returncode != 0:
            raise HarnessError("git", r.stderr or r.stdout)
        return r.stdout
    return run


def _start_conflicting_rebase(d):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", d, "rebase", "origin/master"],
                   capture_output=True, text=True, env=env)  # expected rc!=0


def _sh_rev(d, ref):
    return subprocess.run(["git", "-C", d, "rev-parse", ref],
                          check=True, capture_output=True, text=True).stdout.strip()


def _make_migration_conflict_repo():
    """Temp repo with a rebase conflict on a SQL migration file.
    Returns (d, pre_sha, branch).
    """
    d = tempfile.mkdtemp(prefix="conflict-migration-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    # Base commit: just a.txt
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    # Feature branch: add ibl5/migrations/0001_x.sql
    _sh(d, "checkout", "-b", "feat")
    os.makedirs(os.path.join(d, "ibl5", "migrations"), exist_ok=True)
    open(os.path.join(d, "ibl5", "migrations", "0001_x.sql"), "w").write(
        "-- feature schema\n"
    )
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: add migration")
    pre_sha = _sh_rev(d, "HEAD")

    # Master: add same migration file with different content (add-add conflict)
    _sh(d, "checkout", "master")
    os.makedirs(os.path.join(d, "ibl5", "migrations"), exist_ok=True)
    open(os.path.join(d, "ibl5", "migrations", "0001_x.sql"), "w").write(
        "-- master schema\n"
    )
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "master: add migration")
    _sh(d, "update-ref", "refs/remotes/origin/master", _sh_rev(d, "HEAD"))
    _sh(d, "checkout", "feat")
    return d, pre_sha, "feat"


def _make_marker_planted_repo():
    """Squash-trap fixture where outside.txt has a committed conflict marker.

    feature.txt is the actual conflicted file; outside.txt is committed with a
    `<<<<<<< HEAD` marker line already in it. After auto-resolution and
    `rebase --continue`, the whole-tree sweep fires on the committed marker.
    Returns (d, key, branch).
    """
    suffix = uuid.uuid4().hex[:8]
    branch = f"feature-mp-{suffix}"
    key = branch

    d = tempfile.mkdtemp(prefix="postplan-mp-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")

    # Base: feature.txt and outside.txt
    open(os.path.join(d, "feature.txt"), "w").write("base content\n")
    open(os.path.join(d, "outside.txt"), "w").write("normal\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")

    # Proof scripts committed to master
    scripts_dir = os.path.join(d, ".claude", "review-shared", "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    open(os.path.join(scripts_dir, "lostwork.sh"), "w").write(_LOSTWORK_EQUIV)
    shutil.copy(_COLLAPSE, os.path.join(scripts_dir, "collapse-guard.sh"))
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: proof scripts")

    # Parent branch (squash-trap setup)
    _sh(d, "checkout", "-b", "parent")
    open(os.path.join(d, "parent.txt"), "w").write("step\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: parent step")
    parent_tip = _sh_rev(d, "HEAD")

    # Squash merge parent; add conflict seed on master
    _sh(d, "checkout", "master")
    _sh(d, "merge", "--squash", "parent")
    _sh(d, "commit", "-m", "squash: parent")
    open(os.path.join(d, "feature.txt"), "w").write("master version\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "chore: master version of feature")
    master_sha = _sh_rev(d, "HEAD")
    _sh(d, "update-ref", "refs/remotes/origin/master", master_sha)

    # Feature branch from parent_tip: modifies feature.txt AND commits a marker in outside.txt
    _sh(d, "checkout", "-b", branch, parent_tip)
    open(os.path.join(d, "feature.txt"), "w").write("feature version\n")
    open(os.path.join(d, "outside.txt"), "w").write("<<<<<<< HEAD\npre-existing marker\n")
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "feat: feature work with planted marker")
    _sh(d, "config", f"branch.{branch}.iblBase", parent_tip)

    return d, key, branch


def _cleanup_marker_repo(key: str, branch: str, d: str) -> None:
    from harness.armable import conflict_flag_path as _cfp
    from harness.conflict import purge_verdict_artifacts
    purge_verdict_artifacts(key)
    flag = _cfp(branch)
    if os.path.exists(flag):
        os.unlink(flag)
    for dpath in [
        f"/tmp/postplan-conflict-review-{key}",
        f"/tmp/postplan-conflict-stages-{key}",
    ]:
        if os.path.exists(dpath):
            shutil.rmtree(dpath, ignore_errors=True)
    for extra in [
        f"/tmp/postplan-conflict-files-{key}-autoresolved.txt",
        f"/tmp/postplan-conflict-files-{key}.txt",
        f"/tmp/pr-ready-diff-pre-{key}.patch",
        f"/tmp/postplan-lostwork-{key}.sh",
    ]:
        if os.path.exists(extra):
            os.unlink(extra)
    if d and os.path.exists(d):
        shutil.rmtree(d, ignore_errors=True)


def test_proof_failure_restores():
    """Proof failure restores pre_rebase_sha, leaves no rebase-merge dir."""
    d, pre_sha, branch = _make_conflict_repo()
    try:
        _start_conflicting_rebase(d)
        run = _live_run(d)
        with pytest.raises(HarnessError) as exc:
            abort_and_restore(run, worktree=d, pre_rebase_sha=pre_sha,
                              reason="tree proof failed: TREE DIVERGED")
        assert exc.value.kind == "rebase-conflict"
        assert _sh(d, "rev-parse", "HEAD").stdout.strip() == pre_sha
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_round_cap_restores():
    """Round-cap path restores pre_rebase_sha with empty porcelain and no rebase dir."""
    d, pre_sha, branch = _make_conflict_repo()
    try:
        _start_conflicting_rebase(d)
        run = _live_run(d)
        with pytest.raises(HarnessError) as exc:
            abort_and_restore(run, worktree=d, pre_rebase_sha=pre_sha,
                              reason="round cap exceeded: a.txt")
        assert exc.value.kind == "rebase-conflict"
        assert _sh(d, "rev-parse", "HEAD").stdout.strip() == pre_sha
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_unresolvable_class_restores():
    """Matrix row 18: a migration file in the conflict set raises and restores with zero LLM calls.

    The class gate in classify() fires before any model sees the file.
    """
    d, pre_sha, branch = _make_migration_conflict_repo()
    llm = _StubLlm([])
    try:
        _start_conflicting_rebase(d)
        run = _live_run(d)

        inventory = inventory_conflicts(run)
        assert inventory.unresolvable_reason is not None
        assert inventory.unresolvable_reason.startswith("migration file:")

        # gitad.py's branch verbatim: the class gate aborts BEFORE resolve_all is
        # ever reached, so the resolve_all call below is unreachable and the
        # zero-calls assertion is earned rather than vacuous.
        with pytest.raises(HarnessError) as exc:
            if inventory.unresolvable_reason:
                abort_and_restore(run, worktree=d, pre_rebase_sha=pre_sha,
                                  reason=inventory.unresolvable_reason)
            resolve_all(llm, run, worktree=d, key="k", inventory=inventory)
        assert exc.value.kind == "rebase-conflict"
        assert _sh(d, "rev-parse", "HEAD").stdout.strip() == pre_sha
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
        assert len(llm.calls) == 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_tree_marker_sweep():
    """Matrix row 19: a marker planted outside inventory.files aborts and restores.

    A `<<<<<<< HEAD` line in a COMMITTED file that is not in the conflict set must
    cause abort_and_restore() after rebase --continue, not silently pass.
    """
    d, key, branch = _make_marker_planted_repo()
    pre_head = subprocess.run(
        ["git", "-C", d, "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    llm = _WritingLlm(d, "feature.txt", content="merged content\n")
    try:
        with pytest.raises(HarnessError) as exc:
            LiveGit(d, llm=llm).autoresolve_stacked_rebase()
        assert exc.value.kind == "rebase-conflict"
        assert "conflict markers survive" in exc.value.detail
        assert _sh_rev(d, "HEAD") == pre_head
        assert _sh(d, "status", "--porcelain").stdout.strip() == ""
        assert not os.path.exists(os.path.join(d, ".git", "rebase-merge"))
    finally:
        _cleanup_marker_repo(key, branch, d)


# ── Phase 5f: verdict tests ────────────────────────────────────────────────────

# Verbatim model reply from PR #2587 (branch evidence-path-line-suffix), whose
# verdict file recorded CONFLICT-REVIEW=ABSENT under the old line-1-only parser.
# Line 1 is a summary sentence containing a non-ASCII en dash; the token is line 3.
# No trailing newline: the real reply ended on the final period.
_PR2587_REPLY = (
    "The new test from the patch is at lines 1620–1632 in the file. "
    "It matches exactly what the patch added. The assertions are correct. "
    "Nothing is dropped, duplicated, or invented.\n"
    "\n"
    "CONFLICT-REVIEW=CLEAN\n"
    "\n"
    "The resolved file has the new test "
    "(`test_parse_phases_strips_line_suffix_from_evidence_paths`) with the exact "
    "same plan string, `parse_phases` call, and two assertions as in the pre-rebase "
    "patch. No content was lost or changed."
)


def test_parse_verdict_line_one_clean():
    assert parse_verdict("CONFLICT-REVIEW=CLEAN\nLooked good.\n") == "CONFLICT-REVIEW=CLEAN"
    assert (
        parse_verdict("CONFLICT-REVIEW=FOUND-PROBLEM\ndropped hunk\n")
        == "CONFLICT-REVIEW=FOUND-PROBLEM"
    )


def test_parse_verdict_preamble_then_clean():
    reply = "One summary sentence.\n\nCONFLICT-REVIEW=CLEAN\n\nReasoning.\n"
    assert parse_verdict(reply) == "CONFLICT-REVIEW=CLEAN"


def test_parse_verdict_preamble_then_found_problem():
    reply = "One summary sentence.\n\nCONFLICT-REVIEW=FOUND-PROBLEM\n\nReasoning.\n"
    assert parse_verdict(reply) == "CONFLICT-REVIEW=FOUND-PROBLEM"


@pytest.mark.parametrize("reply", [
    "CONFLICT-REVIEW=CLEAN\nbut also\nCONFLICT-REVIEW=FOUND-PROBLEM\n",
    "CONFLICT-REVIEW=FOUND-PROBLEM\nbut also\nCONFLICT-REVIEW=CLEAN\n",
    "CONFLICT-REVIEW=CLEAN\nCONFLICT-REVIEW=FOUND-PROBLEM\n",
    "CONFLICT-REVIEW=FOUND-PROBLEM\nCONFLICT-REVIEW=CLEAN\n",
])
def test_parse_verdict_both_tokens_fail_closed(reply):
    assert parse_verdict(reply) == "CONFLICT-REVIEW=FOUND-PROBLEM"


@pytest.mark.parametrize("reply", [
    "not CONFLICT-REVIEW=CLEAN",
    "CONFLICT-REVIEW=CLEAN extra",
    "I would say CONFLICT-REVIEW=CLEAN.",
    "`CONFLICT-REVIEW=CLEAN`",
    "- CONFLICT-REVIEW=CLEAN",
    "CONFLICT-REVIEW=CLEAN CONFLICT-REVIEW=FOUND-PROBLEM",
])
def test_parse_verdict_token_inside_prose_is_absent(reply):
    assert parse_verdict(reply) == "CONFLICT-REVIEW=ABSENT"


@pytest.mark.parametrize("reply", [
    "",
    "\n\n",
    "other",
    "conflict-review=clean",
    "CONFLICT-REVIEW=ABSENT",
])
def test_parse_verdict_empty_and_noise_absent(reply):
    assert parse_verdict(reply) == "CONFLICT-REVIEW=ABSENT"


@pytest.mark.parametrize("reply", [
    " CONFLICT-REVIEW=CLEAN",
    "CONFLICT-REVIEW=CLEAN\r\n",
    "\tCONFLICT-REVIEW=CLEAN  \n",
    " CONFLICT-REVIEW=CLEAN",
])
def test_parse_verdict_whitespace_variants_are_stripped(reply):
    assert parse_verdict(reply) == "CONFLICT-REVIEW=CLEAN"


def test_nbsp_fixture_survives_editor_normalization():
    """The raw NBSP in the whitespace-variants fixture above must stay a real U+00A0.

    An editor that normalizes it to a plain space leaves the parametrized case green
    while it stops testing NBSP stripping."""
    source = open(__file__, encoding="utf-8").read()
    assert '"\u00a0CONFLICT-REVIEW=CLEAN"' in source


def test_parse_verdict_fenced_token_is_not_skipped():
    assert parse_verdict("```\nCONFLICT-REVIEW=CLEAN\n```\n") == "CONFLICT-REVIEW=CLEAN"
    fenced_plus_real = "```\nCONFLICT-REVIEW=CLEAN\n```\nCONFLICT-REVIEW=FOUND-PROBLEM\n"
    assert parse_verdict(fenced_plus_real) == "CONFLICT-REVIEW=FOUND-PROBLEM"


def test_parse_verdict_long_reply():
    filler = ["filler line"] * 10_000
    assert parse_verdict("\n".join(filler) + "\nCONFLICT-REVIEW=CLEAN") == "CONFLICT-REVIEW=CLEAN"
    early_clean = ["CONFLICT-REVIEW=CLEAN", *filler, "CONFLICT-REVIEW=FOUND-PROBLEM"]
    assert parse_verdict("\n".join(early_clean)) == "CONFLICT-REVIEW=FOUND-PROBLEM"


def _make_review_run(sha="abc1234"):
    def run(*args, check=True):
        if args[0] == "rev-parse":
            return sha
        return ""
    return run


def _cleanup_verdict(key: str, sha: str) -> None:
    for p in [f"/tmp/postplan-conflict-sha-{key}.txt",
              f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"]:
        if os.path.exists(p):
            os.unlink(p)


def test_verdict_clean(tmp_path):
    """Reply CONFLICT-REVIEW=CLEAN writes that exact literal as verdict line 1 plus SHA sidecar."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "deadbeef"
    llm = _StubLlm(["CONFLICT-REVIEW=CLEAN\nLooked good.\n"])
    run = _make_review_run(sha)

    verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                resolved_files=("app/foo.py",), proof_out="TREE-EQUIVALENT\n")
    assert verdict == "CONFLICT-REVIEW=CLEAN"
    verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
    assert os.path.exists(verdict_file)
    assert open(verdict_file).readline().rstrip() == "CONFLICT-REVIEW=CLEAN"
    assert open(f"/tmp/postplan-conflict-sha-{key}.txt").read().strip() == sha
    _cleanup_verdict(key, sha)


def test_verdict_found_problem(tmp_path):
    """FOUND-PROBLEM is recorded verbatim, never silently upgraded."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "cafebabe"
    llm = _StubLlm(["CONFLICT-REVIEW=FOUND-PROBLEM\ndropped hunk\n"])
    run = _make_review_run(sha)

    verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                resolved_files=(), proof_out="")
    assert verdict == "CONFLICT-REVIEW=FOUND-PROBLEM"
    assert open(f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok").readline().rstrip() == "CONFLICT-REVIEW=FOUND-PROBLEM"
    _cleanup_verdict(key, sha)


def test_verdict_malformed_is_absent(tmp_path):
    """Trailing suffix, empty reply, noise, and a token buried in a prose line each record CONFLICT-REVIEW=ABSENT."""
    sha = "00000000"
    for bad in ["CONFLICT-REVIEW=CLEAN extra", "", "other", "Looks fine. CONFLICT-REVIEW=CLEAN"]:
        key = f"test-{uuid.uuid4().hex[:8]}"
        llm = _StubLlm([bad])
        run = _make_review_run(sha)
        verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                    resolved_files=(), proof_out="")
        assert verdict == "CONFLICT-REVIEW=ABSENT", f"bad={bad!r}"
        _cleanup_verdict(key, sha)


def test_verdict_outage_is_absent(tmp_path):
    """call_tooled raising records ABSENT rather than propagating."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "11111111"
    llm = _StubLlm([HarnessError("llm-tooled-error", "outage")])
    run = _make_review_run(sha)
    verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                resolved_files=(), proof_out="")
    assert verdict == "CONFLICT-REVIEW=ABSENT"
    _cleanup_verdict(key, sha)


def test_verdict_leading_space_is_clean(tmp_path):
    """A leading-space token is accepted and normalized to a bare line 1."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "33333333"
    llm = _StubLlm([" CONFLICT-REVIEW=CLEAN\n"])
    run = _make_review_run(sha)
    try:
        verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                    resolved_files=(), proof_out="")
        assert verdict == "CONFLICT-REVIEW=CLEAN"
        verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
        assert open(verdict_file).readline().rstrip() == "CONFLICT-REVIEW=CLEAN"
    finally:
        _cleanup_verdict(key, sha)


def test_verdict_preamble_then_clean_writes_normalized_line_one(tmp_path):
    """Preamble-wrapped CLEAN: line 1 normalized, raw reply follows, armable reads CLEAN."""
    from harness import armable
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "44444444"
    reply = "Summary sentence.\n\nCONFLICT-REVIEW=CLEAN\n\nReasoning.\n"
    llm = _StubLlm([reply])
    run = _make_review_run(sha)
    try:
        verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                    resolved_files=(), proof_out="")
        assert verdict == "CONFLICT-REVIEW=CLEAN"
        verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
        assert open(verdict_file).read() == "CONFLICT-REVIEW=CLEAN\n" + reply
        assert armable.conflict_verdict_for(key) == "CONFLICT-REVIEW=CLEAN"
    finally:
        _cleanup_verdict(key, sha)


def test_verdict_both_tokens_end_to_end_fails_closed(tmp_path):
    """Both tokens in one reply record FOUND-PROBLEM and armable reads FOUND-PROBLEM."""
    from harness.armable import conflict_verdict_for
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "55555555"
    reply = "CONFLICT-REVIEW=CLEAN\nOn reflection:\nCONFLICT-REVIEW=FOUND-PROBLEM\n"
    llm = _StubLlm([reply])
    run = _make_review_run(sha)
    try:
        verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                    resolved_files=(), proof_out="")
        assert verdict == "CONFLICT-REVIEW=FOUND-PROBLEM"
        verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
        assert open(verdict_file).readline().rstrip() == "CONFLICT-REVIEW=FOUND-PROBLEM"
        assert conflict_verdict_for(key) == "CONFLICT-REVIEW=FOUND-PROBLEM"
    finally:
        _cleanup_verdict(key, sha)


def test_verdict_replay_pr2587_is_clean(tmp_path):
    """The exact PR #2587 reply, rejected by the line-1-only parser, now records CLEAN."""
    from harness.armable import conflict_verdict_for
    assert "–" in _PR2587_REPLY
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "d5400802"
    llm = _StubLlm([_PR2587_REPLY])
    run = _make_review_run(sha)
    try:
        verdict = review_resolution(llm, run, worktree=str(tmp_path), key=key,
                                    resolved_files=(), proof_out="")
        assert verdict == "CONFLICT-REVIEW=CLEAN"
        verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
        assert open(verdict_file).readline().rstrip() == "CONFLICT-REVIEW=CLEAN"
        assert conflict_verdict_for(key) == "CONFLICT-REVIEW=CLEAN"
        assert open(verdict_file).read() == "CONFLICT-REVIEW=CLEAN\n" + _PR2587_REPLY
    finally:
        _cleanup_verdict(key, sha)


def test_reviewer_prompt_demands_line_one_verdict(tmp_path):
    """The reviewer prompt asks for the token on line 1, once, and drops the old FIRST-line wording."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "66666666"
    llm = _StubLlm(["CONFLICT-REVIEW=CLEAN\n"])
    run = _make_review_run(sha)
    try:
        review_resolution(llm, run, worktree=str(tmp_path), key=key,
                          resolved_files=(), proof_out="")
        p = llm.calls[0]["prompt"]
        assert "Line 1 of your reply is exactly" in p
        assert "`CONFLICT-REVIEW=CLEAN`" in p
        assert "`CONFLICT-REVIEW=FOUND-PROBLEM`" in p
        assert "Write the verdict token exactly once" in p
        assert "Reply with a FIRST line" not in p
    finally:
        _cleanup_verdict(key, sha)


def test_reviewer_is_read_only(tmp_path):
    """Reviewer kwargs carry allowed_tools == ('Read',) with Write and Edit denied."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "22222222"
    llm = _StubLlm(["CONFLICT-REVIEW=CLEAN\n"])
    run = _make_review_run(sha)
    review_resolution(llm, run, worktree=str(tmp_path), key=key,
                      resolved_files=(), proof_out="")
    assert llm.calls[0]["allowed_tools"] == ("Read",)
    assert "Write" in llm.calls[0]["denied_tools"]
    assert "Edit" in llm.calls[0]["denied_tools"]
    _cleanup_verdict(key, sha)


def test_flag_precedes_review(tmp_path):
    """The conflict flag file exists before review_resolution is called."""
    from harness.armable import conflict_flag_path
    key = f"test-{uuid.uuid4().hex[:8]}"
    branch = key
    flag = conflict_flag_path(branch)

    # Simulate _record_resolution writing the flag before calling review_resolution
    open(flag, "w").close()
    assert os.path.exists(flag)

    sha = "33333333"
    llm = _StubLlm(["CONFLICT-REVIEW=CLEAN\n"])
    run = _make_review_run(sha)
    review_resolution(llm, run, worktree=str(tmp_path), key=key,
                      resolved_files=(), proof_out="")
    assert os.path.exists(flag)
    os.unlink(flag)
    _cleanup_verdict(key, sha)


def test_purge_spares_flag(tmp_path):
    """purge_verdict_artifacts removes sidecar and verdict files but leaves the flag file."""
    from harness.armable import conflict_flag_path
    key = f"test-{uuid.uuid4().hex[:8]}"
    sha = "44444444"

    sidecar = f"/tmp/postplan-conflict-sha-{key}.txt"
    verdict_file = f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"
    flag = conflict_flag_path(key)

    open(sidecar, "w").write(sha)
    open(verdict_file, "w").write("CONFLICT-REVIEW=CLEAN\n")
    open(flag, "w").close()

    purge_verdict_artifacts(key)

    assert not os.path.exists(sidecar)
    assert not os.path.exists(verdict_file)
    assert os.path.exists(flag)
    os.unlink(flag)


def test_purge_verdict_artifacts_keeps_autoresolved_file():
    """purge_verdict_artifacts (per-rebase) must NOT remove the autoresolved list."""
    key = f"test-{uuid.uuid4().hex[:8]}"
    autoresolved = f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"
    with open(autoresolved, "w") as fh:
        fh.write("earlier.php\n")
    try:
        purge_verdict_artifacts(key)
        assert os.path.exists(autoresolved)
    finally:
        if os.path.exists(autoresolved):
            os.unlink(autoresolved)


def test_purge_autoresolved_list_removes_stale_file():
    """The run-start purge clears a stale autoresolved list from a previous run."""
    from harness.conflict import purge_autoresolved_list
    key = f"test-{uuid.uuid4().hex[:8]}"
    autoresolved = f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"
    with open(autoresolved, "w") as fh:
        fh.write("stale.php\n")
    try:
        purge_autoresolved_list(key)
        assert not os.path.exists(autoresolved)
        purge_autoresolved_list(key)  # idempotent when absent
    finally:
        if os.path.exists(autoresolved):
            os.unlink(autoresolved)


def test_behind_retry_keeps_first_pass_autoresolved_files(tmp_path):
    """Two rebase passes in one run: pass 1 auto-resolves a.php; pass 2 (BEHIND retry)
    runs the per-rebase purge and auto-resolves b.php. The list the RESULT line reads must
    still carry a.php (union, de-duplicated, order preserved). No hand-created list."""
    import runner
    from harness.armable import conflict_flag_path
    from harness.conflict import purge_autoresolved_list
    from harness.state import RunResult, TerminalState

    key = f"test-{uuid.uuid4().hex[:8]}"
    autoresolved = f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"
    git = LiveGit(str(tmp_path))
    git._run = lambda *a, **k: ("a" * 40 + "\n") if a[:1] == ("rev-parse",) else "changed.php\n"
    try:
        purge_autoresolved_list(key)  # run start
        git._record_resolution(key, key, "m1", ("a.php",))
        purge_verdict_artifacts(key)  # BEHIND retry: start of second rebase
        git._record_resolution(key, key, "m2", ("b.php", "a.php"))
        with open(autoresolved) as fh:
            assert fh.read().split() == ["a.php", "b.php"]
        res = RunResult(terminal=TerminalState.SHIPPED_ARMED, slug=key)
        res.pr_number = 1
        line = runner.verdict_line(res, 0)
        assert "auto-resolved conflict in a.php, b.php" in line
    finally:
        for p in (autoresolved, f"/tmp/postplan-conflict-files-{key}.txt",
                  f"/tmp/postplan-conflict-resolution-{key}.md", conflict_flag_path(key)):
            if os.path.exists(p):
                os.unlink(p)


# ── Bug 1: _CONFLICT_MARKER_PAT tightness ─────────────────────────────────────

def test_conflict_marker_pat_rejects_80char_separator():
    """80-char === separator (sim-recap-exemplar.txt) must NOT be detected as a marker.

    The old `l.startswith("=======")` check was True for any line STARTING WITH 7+
    = signs, so the 80-char separator falsely flagged resolved files as still conflicted.
    """
    from harness.conflict import _CONFLICT_MARKER_PAT
    separator = "=" * 80
    assert _CONFLICT_MARKER_PAT.match(separator) is None, (
        f"_CONFLICT_MARKER_PAT should not match 80-char separator: {separator!r}"
    )


def test_conflict_marker_pat_matches_real_conflict_markers():
    """Real git conflict markers must still be detected as unresolved."""
    from harness.conflict import _CONFLICT_MARKER_PAT
    real_markers = [
        "<<<<<<< HEAD",
        "<<<<<<< ",
        "=======",
        ">>>>>>> branch-name",
        ">>>>>>> ",
        "||||||| base",
    ]
    for line in real_markers:
        assert _CONFLICT_MARKER_PAT.match(line) is not None, (
            f"_CONFLICT_MARKER_PAT should match real marker: {line!r}"
        )


def test_conflict_marker_pat_rejects_long_equals_lines():
    """Lines with more than 7 = signs are NOT conflict markers (they are separators)."""
    from harness.conflict import _CONFLICT_MARKER_PAT
    non_markers = ["=" * 8, "=" * 20, "=" * 79, "=" * 80]
    for line in non_markers:
        assert _CONFLICT_MARKER_PAT.match(line) is None, (
            f"_CONFLICT_MARKER_PAT should not match separator line: {line!r}"
        )


def test_resolve_one_does_not_false_positive_on_separator_line(tmp_path):
    """After resolution, a file containing an 80-char === separator line must pass
    the marker check and count as resolved, not as still-conflicted."""
    from harness.conflict import _CONFLICT_MARKER_PAT
    # Simulate a resolved file that contains a separator (e.g. sim-recap-exemplar.txt style)
    content_with_separator = "header\n" + "=" * 80 + "\nfooter\n"
    marker_lines = [
        l for l in content_with_separator.splitlines()
        if _CONFLICT_MARKER_PAT.match(l)
    ]
    assert marker_lines == [], (
        f"Separator line should not be treated as conflict marker, got: {marker_lines}"
    )


# ── Resolver per-line justification (adaptations sink) ───────────────────────

def _adapted(frm, to, old="/tmp/", new='"$RL"/'):
    import json as _json
    return "ADAPTED-LINE: " + _json.dumps({"from": frm, "to": to, "old": old, "new": new})


def test_resolve_one_prompt_carries_adaptation_instructions(tmp_path):
    from harness.adaptations import RESOLVER_ADAPTATION_INSTRUCTIONS
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(["RESOLVED"])
    resolve_one(llm, _StubRun(worktree), worktree=worktree, key="test-key", path=path)
    prompt = llm.calls[0]["prompt"]
    assert RESOLVER_ADAPTATION_INSTRUCTIONS in prompt
    assert prompt.endswith("exactly `RESOLVED` or exactly `FAILED`.")


def test_resolve_one_collects_well_formed_adapted_line_justifications(tmp_path):
    from harness.adaptations import Justification
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    reply = "\n".join([
        "Merged.",
        _adapted("run /tmp/a", 'run "$RL"/a'),
        _adapted("run /tmp/b", 'run "$RL"/b'),
        "RESOLVED",
    ])
    sink: list = []
    ok, reason = resolve_one(
        _StubLlm([reply]), _StubRun(worktree),
        worktree=worktree, key="test-key", path=path, adaptations=sink,
    )
    assert (ok, reason) == (True, "")
    assert sink == [
        Justification(path, "run /tmp/a", 'run "$RL"/a', "/tmp/", '"$RL"/'),
        Justification(path, "run /tmp/b", 'run "$RL"/b', "/tmp/", '"$RL"/'),
    ]


def test_resolve_one_malformed_justification_fails_the_round(tmp_path):
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm(['ADAPTED-LINE: {"from": "x"}\nRESOLVED', "RESOLVED"])
    run = _StubRun(worktree)
    sink: list = []
    result = resolve_one(
        llm, run, worktree=worktree, key="test-key", path=path, adaptations=sink,
    )
    assert result == (True, "")
    assert len(llm.calls) == 2
    assert "malformed ADAPTED-LINE justification" in llm.calls[1]["prompt"]
    assert sink == []


def test_resolve_one_ignores_justifications_on_failed_reply(tmp_path):
    worktree = str(tmp_path)
    path = "app/foo.py"
    _make_temp_file(worktree, path, "resolved\n")

    llm = _StubLlm([_adapted("run /tmp/a", 'run "$RL"/a') + "\nFAILED"])
    sink: list = []
    result = resolve_one(
        llm, _StubRun(worktree), worktree=worktree, key="test-key", path=path,
        adaptations=sink,
    )
    assert result[0] is False and result[1].startswith(f"resolver declined: {path} (model: ")
    assert sink == []


def test_resolve_all_returns_adaptations_across_files(tmp_path):
    worktree = str(tmp_path)
    _make_temp_file(worktree, "app/a.py", "resolved a\n")
    _make_temp_file(worktree, "app/b.py", "resolved b\n")
    inventory = ConflictInventory(files=("app/a.py", "app/b.py"))

    replies = [
        _adapted("run /tmp/a", 'run "$RL"/a') + "\nRESOLVED",
        _adapted("run /tmp/b", 'run "$RL"/b') + "\nRESOLVED",
    ]
    result = resolve_all(
        _StubLlm(replies), _StubRun(worktree),
        worktree=worktree, key="test-key", inventory=inventory,
    )
    assert result.success is True
    assert [j.path for j in result.adaptations] == ["app/a.py", "app/b.py"]
    assert [j.original for j in result.adaptations] == ["run /tmp/a", "run /tmp/b"]

    declined = resolve_all(
        _StubLlm([replies[0], "FAILED"]), _StubRun(worktree),
        worktree=worktree, key="test-key", inventory=inventory,
    )
    assert declined.success is False
    assert declined.adaptations == ()


# ── Porcelain parsing: non-ASCII names and renames (backlog#2382) ────────────

def _make_quoting_repo(files):
    """Committed temp repo that quotes non-ASCII names in plain porcelain output."""
    d = tempfile.mkdtemp(prefix="conflict-quoting-test-")
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    _sh(d, "config", "user.email", "t@t")
    _sh(d, "config", "user.name", "t")
    _sh(d, "config", "core.quotePath", "true")
    for name, text in files.items():
        _make_temp_file(d, name, text)
    _sh(d, "add", "-A")
    _sh(d, "commit", "-m", "base")
    return d


def test_clean_tree_non_ascii_target_is_not_another_path():
    """The Opus fallback rung resolves on a clean tree with explicit stage revs."""
    d = _make_quoting_repo({"café.txt": "base\n"})
    key = f"t-{uuid.uuid4().hex}"
    try:
        base = _sh_rev(d, "HEAD")
        _make_temp_file(d, "café.txt", "master\n")
        _sh(d, "commit", "-am", "master")
        master = _sh_rev(d, "HEAD")
        _sh(d, "checkout", "-b", "feat", base)
        _make_temp_file(d, "café.txt", "branch\n")
        _sh(d, "commit", "-am", "branch")
        branch = _sh_rev(d, "HEAD")

        result = resolve_one(
            _WritingLlm(d, "café.txt"), _live_run(d), worktree=d, key=key,
            path="café.txt", branch_stage=3, master_sha=master, pre_sha=branch,
            stage_revs={1: base, 2: master, 3: branch}, max_rounds=1,
        )
        assert result == (True, "")
    finally:
        shutil.rmtree(f"/tmp/postplan-conflict-stages-{key}", ignore_errors=True)
        shutil.rmtree(d, ignore_errors=True)


def test_other_path_edits_rename_to_non_ascii_target():
    """A rename onto the target reports only the old name, never an escaped target."""
    d = _make_quoting_repo({"old.txt": "body\n"})
    try:
        run = _live_run(d)
        before = _other_path_digests(run, d, "café.txt")
        before_status = run("status", "--porcelain", "-z")
        _sh(d, "mv", "old.txt", "café.txt")
        assert _other_path_edits(run, d, "café.txt", before, before_status) == ["old.txt"]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_status_entries_reads_real_rename_with_non_ascii_old_name():
    d = _make_quoting_repo({"café.txt": "body\n", "z.txt": "z\n"})
    try:
        _sh(d, "mv", "café.txt", "b.txt")
        _make_temp_file(d, "z.txt", "changed\n")
        entries = _status_entries(_live_run(d)("status", "--porcelain", "-z"))
        assert entries == [("R ", "b.txt", "café.txt"), (" M", "z.txt", "")]
        assert _status_line(entries[0]) == "R  café.txt -> b.txt"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_status_entries_consumes_rename_and_copy_source_in_either_column():
    out = ("R  new.txt\0café.txt\0 R moved.txt\0ab\0C  copy.txt\0src.txt\0"
           " C c2.txt\0s2\0UU x -> y.txt\0?? z.txt\0")
    assert _status_entries(out) == [
        ("R ", "new.txt", "café.txt"), (" R", "moved.txt", "ab"),
        ("C ", "copy.txt", "src.txt"), (" C", "c2.txt", "s2"),
        ("UU", "x -> y.txt", ""), ("??", "z.txt", ""),
    ]
    assert _status_entries("") == []


def test_abort_and_restore_ignores_untracked_and_prints_readable_status():
    def run_with(status):
        def run(*args, check=True):
            if args[0] == "status":
                return status
            if "--git-path" in args:
                return "/nonexistent/path"
            return "" if "MERGE_HEAD" in args else "abc1234"
        return run

    with pytest.raises(HarnessError) as exc:
        abort_and_restore(run_with("?? café.txt\0"), worktree="/x",
                          pre_rebase_sha="abc1234", reason="why")
    assert exc.value.detail == "why"

    with pytest.raises(HarnessError) as exc:
        abort_and_restore(run_with("R  café.txt\0old.txt\0?? u.txt\0"), worktree="/x",
                          pre_rebase_sha="abc1234", reason="why")
    assert "status='R  old.txt -> café.txt\\n?? u.txt\\n'; why" in exc.value.detail

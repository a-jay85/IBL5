"""Tests for update-branch merge detection in reconcile_remote_head.

Phase 1: Characterization test (RED until Phase 3).
Phase 2: Fake-run_git unit tests for update_branch_merge_equivalent.
Phase 4: Negative-path and boundary scenario tests.
Phase 5: Runner-level replay tests via ciwatch.watch_or_reuse.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import runner
from harness import gitutil, ciwatch, secret_scan
from harness.state import HarnessError
from harness.ciwatch import BackgroundWatch, _write_outcome


# ---------------------------------------------------------------------------
# Shared helpers (copied verbatim from test_patch_series_equivalence.py)
# ---------------------------------------------------------------------------

def _fake_gh(tmp_path, outputs, rc=0):
    """Write an executable script that appends one line per call and prints outputs[n]."""
    script = tmp_path / "gh"
    script.write_text(
        f"#!/usr/bin/env bash\n"
        f"echo \"$@\" >> \"{tmp_path}/gh.calls\"\n"
        f"N=$(wc -l < \"{tmp_path}/gh.calls\" 2>/dev/null || echo 0)\n"
        f"N=$((N - 1))\n"
        f"OUTPUTS=({' '.join(repr(str(o)) for o in outputs)})\n"
        f"IDX=$N\n"
        f"MAX=$(( {len(outputs)} - 1 ))\n"
        f"[ $IDX -gt $MAX ] && IDX=$MAX\n"
        f"echo \"${{OUTPUTS[$IDX]}}\"\n"
        f"exit {rc}\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return [str(script)]


@pytest.fixture(autouse=True)
def patch_sleep(monkeypatch):
    """Neutralize all confirm waits."""
    monkeypatch.setattr(gitutil.time, "sleep", lambda s: None)


def _sh(*args, cwd=None):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                           "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _commit_file(repo, name, content, msg):
    (pathlib.Path(repo) / name).write_text(content)
    _sh("add", name, cwd=repo)
    _sh("commit", "-q", "-m", msg, cwd=repo)
    return _sh("rev-parse", "HEAD", cwd=repo)


def _build_scenario(tmp_path):
    bare = str(tmp_path / "origin.git"); wt = str(tmp_path / "wt"); peer = str(tmp_path / "peer")
    _sh("init", "-q", "--bare", "-b", "master", bare)
    _sh("clone", "-q", bare, wt)
    # LiveGit runs plain git in wt (no -c flags), so its rebase needs a repo-local identity.
    # CI runners have no global git identity.
    for key, val in (("user.email", "t@t"), ("user.name", "t"), ("commit.gpgsign", "false")):
        _sh("config", key, val, cwd=wt)
    shutil.copy(secret_scan.DEFAULT_CONFIG, pathlib.Path(wt) / ".gitleaks.toml")   # the push scan reads it at HEAD
    _sh("add", ".gitleaks.toml", cwd=wt)
    m_minus1 = _commit_file(wt, "root.txt", "root\n", "root")          # M-1
    m0 = _commit_file(wt, "m0.txt", "m0\n", "M0")                       # M0 (branch point)
    _sh("push", "-q", "origin", "master", cwd=wt)
    _sh("checkout", "-q", "-b", "feat", cwd=wt)
    c = [_commit_file(wt, f"{n}.txt", f"{n}\n", f"c{n}") for n in ("a", "b", "c")]
    _sh("push", "-q", "-u", "origin", "feat", cwd=wt)
    old_head = c[-1]
    _sh("clone", "-q", bare, peer)                                      # peer = "someone on GitHub"
    m1 = _commit_file(peer, "m1.txt", "m1\n", "M1 (#2382)")             # master advances
    _sh("push", "-q", "origin", "master", cwd=peer)
    _sh("fetch", "-q", "origin", cwd=wt)                                # wt sees new origin/master, HEAD still old_head
    return {"bare": bare, "wt": wt, "peer": peer, "old_head": old_head,
            "m_minus1": m_minus1, "m0": m0, "m1": m1, "commits": c}


def _force_push_peer_head(s):
    _sh("push", "-q", "--force", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    return _sh("rev-parse", "HEAD", cwd=s["peer"])


def _reconcile(s, remote_sha, tmp_path, run_git=None):
    gh_cmd = _fake_gh(tmp_path, [remote_sha])
    return gitutil.reconcile_remote_head(42, s["old_head"], s["old_head"], "feat", s["wt"],
                                         gh_cmd=gh_cmd, run_git=run_git)   # None → real git


def _update_branch_merge(s, *, message="Merge branch 'master' into feat"):
    """Reproduce what .github/workflows/update-behind-prs.yml / the GitHub 'Update branch'
    button does: on the peer, check out origin/feat and merge origin/master with a real
    merge commit (never fast-forward), then push to origin/feat. Returns the merge sha."""
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("merge", "-q", "--no-ff", "--no-edit", "-m", message, "origin/master", cwd=s["peer"])
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    return _sh("rev-parse", "HEAD", cwd=s["peer"])


def _advance_master(s, name):
    """Peer lands one more commit on origin/master so the next update-branch merge is real."""
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "master", "origin/master", cwd=s["peer"])
    sha = _commit_file(s["peer"], f"{name}.txt", f"{name}\n", name.upper())
    _sh("push", "-q", "origin", "master", cwd=s["peer"])
    return sha


def _evil_update_branch_merge(s, extra_name):
    """An update-branch-shaped merge (parents feat-tip + master) that ALSO adds a file:
    its tree differs from the mechanical merge-tree result."""
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("merge", "-q", "--no-ff", "--no-commit", "origin/master", cwd=s["peer"])
    _commit_file(s["peer"], f"{extra_name}.txt", "evil\n", "Merge branch 'master' into feat")
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    return _sh("rev-parse", "HEAD", cwd=s["peer"])


def _side_branch_merge(s, name):
    """A clean two-parent merge into feat whose second parent is a branch NOT on master."""
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", name, "origin/master", cwd=s["peer"])
    _commit_file(s["peer"], f"{name}.txt", f"{name}\n", name)
    _sh("push", "-q", "origin", f"HEAD:refs/heads/{name}", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("merge", "-q", "--no-ff", "--no-edit", f"origin/{name}", cwd=s["peer"])
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    return _sh("rev-parse", "HEAD", cwd=s["peer"])


def _stack_clean_merges(s, n):
    """n clean update-branch merges stacked on old_head; returns the list of merge shas."""
    shas = []
    for i in range(n):
        if i:
            _advance_master(s, f"m{i + 1}")
        shas.append(_update_branch_merge(s))
    return shas


def _predicate(s, expected, remote, run_git=None):
    return gitutil.update_branch_merge_equivalent(expected, remote, s["wt"], run_git=run_git)


# ---------------------------------------------------------------------------
# Phase 1: Characterization test (RED until Phase 3)
# ---------------------------------------------------------------------------

def test_update_branch_merge_of_master_syncs(tmp_path):
    """GitHub 'Update branch' merged master into the PR head. Phase 3 makes this 'synced';
    before Phase 3 it returns 'diverged' (the 2026-09-28 exit-3 incident)."""
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    # Sanity: the scenario really built a 2-parent merge whose first parent is old_head.
    parents = _sh("rev-list", "--parents", "-n", "1", merge_sha, cwd=s["peer"]).split()[1:]
    assert parents == [s["old_head"], s["m1"]]
    r = _reconcile(s, merge_sha, tmp_path)
    assert r.action == "synced"
    assert r.remote_sha == merge_sha
    assert "update-branch merge of master" in r.evidence
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == merge_sha


# ---------------------------------------------------------------------------
# Phase 2: Fake-run_git unit tests for update_branch_merge_equivalent
# ---------------------------------------------------------------------------


class _R:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _script_run_git(script):
    """run_git stub: script maps the git subcommand (args[0]) to a _R or an exception."""
    def _run(args, cwd):
        v = script.get(args[0], _R(1))
        if isinstance(v, BaseException):
            raise v
        return v
    return _run


def test_predicate_fetch_failure_fails_closed():
    run = _script_run_git({"fetch": _R(128, err="could not resolve host")})
    assert gitutil.update_branch_merge_equivalent("a" * 40, "b" * 40, "/nowhere", run_git=run) is False


def test_predicate_timeout_fails_closed():
    run = _script_run_git({"fetch": subprocess.TimeoutExpired(cmd="git", timeout=1)})
    assert gitutil.update_branch_merge_equivalent("a" * 40, "b" * 40, "/nowhere", run_git=run) is False


def test_predicate_empty_sha_fails_closed():
    calls = []
    def run(args, cwd):
        calls.append(args)
        return _R(0, "")
    assert gitutil.update_branch_merge_equivalent("", "b" * 40, "/nowhere", run_git=run) is False
    assert gitutil.update_branch_merge_equivalent("a" * 40, "", "/nowhere", run_git=run) is False
    assert calls == []   # short-circuits before any git call


# ---------------------------------------------------------------------------
# Phase 4: Negative-path and boundary scenario tests
# ---------------------------------------------------------------------------


def _sh_rc(*args, cwd=None):
    """Like _sh but never raises; returns the CompletedProcess."""
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                           "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, capture_output=True, text=True)


def _assert_diverged(s, r):
    assert r.action == "diverged"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# Arm 5 (tree equality). Mutation: drop the merged_tree == remote_tree comparison.
def test_evil_merge_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _update_branch_merge(s)
    (pathlib.Path(s["peer"]) / "a.txt").write_text("tampered\n")
    _sh("add", "a.txt", cwd=s["peer"])
    _sh("commit", "-q", "--amend", "--no-edit", cwd=s["peer"])   # still 2 parents, p1 == old_head
    evil = _sh("push", "-q", "--force", "origin", "HEAD:refs/heads/feat", cwd=s["peer"]) or \
           _sh("rev-parse", "HEAD", cwd=s["peer"])
    r = _reconcile(s, evil, tmp_path)
    _assert_diverged(s, r)
    assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]


# Arm 5 (merge-tree rc). Mutation: drop the `mt.returncode != 0` check.
def test_conflict_resolved_merge_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    # master gains its own a.txt → add/add conflict with feat's a.txt
    _sh("checkout", "-q", "master", cwd=s["peer"])
    _commit_file(s["peer"], "a.txt", "master-a\n", "M2 conflicting a.txt")
    _sh("push", "-q", "origin", "master", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    assert _sh_rc("merge", "--no-ff", "--no-edit", "origin/master", cwd=s["peer"]).returncode != 0
    _sh("checkout", "--ours", "a.txt", cwd=s["peer"])
    _sh("add", "a.txt", cwd=s["peer"])
    _sh("commit", "-q", "--no-edit", cwd=s["peer"])
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    resolved = _sh("rev-parse", "HEAD", cwd=s["peer"])
    r = _reconcile(s, resolved, tmp_path)
    _assert_diverged(s, r)


# Stacked update-branch merges are absorbed. Mutation: restore the one-level
# `p1 != expected_sha` early return at the top of the walk (action goes back to diverged).
def test_stacked_second_update_branch_merge_syncs(tmp_path):
    s = _build_scenario(tmp_path)
    _update_branch_merge(s)                                        # merge 1 (would sync alone)
    _sh("checkout", "-q", "master", cwd=s["peer"])
    _commit_file(s["peer"], "m2.txt", "m2\n", "M2")
    _sh("push", "-q", "origin", "master", cwd=s["peer"])
    merge2 = _update_branch_merge(s)                               # merge 2 on top of merge 1
    parents = _sh("rev-list", "--parents", "-n", "1", merge2, cwd=s["peer"]).split()[1:]
    assert parents[0] != s["old_head"]                 # really stacked: merge2 sits on merge1
    r = _reconcile(s, merge2, tmp_path)
    assert r.action == "synced"
    assert r.remote_sha == merge2
    assert "update-branch merge of master" in r.evidence
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == merge2


# Arm 4 (p2 on master). Mutation: drop the merge-base --is-ancestor check.
def test_merge_of_non_master_branch_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("checkout", "-q", "-b", "other", s["m0"], cwd=s["peer"])
    _commit_file(s["peer"], "o.txt", "o\n", "other work")
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("merge", "-q", "--no-ff", "--no-edit", "other", cwd=s["peer"])
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    bad = _sh("rev-parse", "HEAD", cwd=s["peer"])
    r = _reconcile(s, bad, tmp_path)
    _assert_diverged(s, r)


# Arms 3+4 together (parent order). Mutation: a symmetric rewrite — `expected_sha in
# (p1, p2)` plus "either parent is an ancestor of master" — accepts this shape.
def test_reversed_parent_order_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("checkout", "-q", "master", cwd=s["peer"])                  # HEAD = m1
    _sh("merge", "-q", "--no-ff", "--no-edit", "origin/feat", cwd=s["peer"])   # p1 = m1, p2 = old_head
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    reversed_sha = _sh("rev-parse", "HEAD", cwd=s["peer"])
    r = _reconcile(s, reversed_sha, tmp_path)
    _assert_diverged(s, r)


# Arm 2 (exactly two parents), single-parent side. Mutation: relax `len(parts) != 3`
# to `len(parts) < 2` (also exercises that the unpack cannot raise out of the predicate).
def test_plain_commit_on_top_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    extra = _commit_file(s["peer"], "d.txt", "d\n", "cd")
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    r = _reconcile(s, extra, tmp_path)
    _assert_diverged(s, r)


# Arm 2, octopus side. Mutation: relax `len(parts) != 3` to `len(parts) < 3`.
def test_octopus_merge_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("checkout", "-q", "-b", "other", s["m0"], cwd=s["peer"])
    _commit_file(s["peer"], "o.txt", "o\n", "other work")
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("merge", "-q", "--no-ff", "--no-edit", "origin/master", "other", cwd=s["peer"])
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    octo = _sh("rev-parse", "HEAD", cwd=s["peer"])
    assert len(_sh("rev-list", "--parents", "-n", "1", octo, cwd=s["peer"]).split()) == 4
    r = _reconcile(s, octo, tmp_path)
    _assert_diverged(s, r)


# Arm 1 (fetch must succeed), isolated on the predicate. Objects are fetched first so
# the only thing the broken URL changes is the fetch rc. Mutation: drop the fetch rc check.
def test_predicate_fetch_failure_on_real_repo_is_false(tmp_path):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    assert gitutil.update_branch_merge_equivalent(s["old_head"], merge_sha, s["wt"]) is True
    _sh("remote", "set-url", "origin", str(tmp_path / "does-not-exist.git"), cwd=s["wt"])
    assert gitutil.update_branch_merge_equivalent(s["old_head"], merge_sha, s["wt"]) is False


# Boundary accept: master advanced again AFTER the update-branch merge; p2 is an older
# master commit but still an ancestor. Mutation: replace --is-ancestor with `p2 == master tip`.
def test_master_advanced_after_merge_still_syncs(tmp_path):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    _sh("checkout", "-q", "master", cwd=s["peer"])
    _commit_file(s["peer"], "m2.txt", "m2\n", "M2 after merge")
    _sh("push", "-q", "origin", "master", cwd=s["peer"])
    r = _reconcile(s, merge_sha, tmp_path)
    assert r.action == "synced" and r.remote_sha == merge_sha


# Boundary accept: the predicate keys on expected_sha, not local_sha. Mutation: pass
# local_sha to the predicate in reconcile_remote_head.
def test_first_parent_must_equal_expected_sha_not_local_sha(tmp_path):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    r = gitutil.reconcile_remote_head(42, s["old_head"], s["m0"], "feat", s["wt"], gh_cmd=gh_cmd)
    assert r.action == "synced" and r.remote_sha == merge_sha


# Mutation: drop the `current = p1` step, so the second iteration re-checks the top commit
# and never reaches expected.
def test_predicate_accepts_two_stacked_merges(tmp_path, caplog):
    s = _build_scenario(tmp_path)
    shas = _stack_clean_merges(s, 2)
    caplog.set_level(logging.INFO, logger=gitutil.log.name)
    assert _predicate(s, s["old_head"], shas[-1]) is True
    assert "absorbed 2 stacked update-branch merges" in caplog.text


# Mutation: drop the `merged_tree != current_tree` comparison.
def test_stacked_evil_second_merge_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _update_branch_merge(s)
    _advance_master(s, "m2")
    evil = _evil_update_branch_merge(s, "extra2")
    _assert_diverged(s, _reconcile(s, evil, tmp_path))


# Mutation: run arms 2-4 only on the top commit (the remote_sha iteration) and just follow
# parents[0] below it.
def test_stacked_evil_first_merge_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _evil_update_branch_merge(s, "extra1")
    _advance_master(s, "m2")
    top = _update_branch_merge(s)
    assert _predicate(s, s["old_head"], top) is False
    _assert_diverged(s, _reconcile(s, top, tmp_path))


# Mutation: drop the `merge-base --is-ancestor` check inside the loop.
def test_stacked_non_master_side_in_chain_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _side_branch_merge(s, "side")
    _advance_master(s, "m2")
    top = _update_branch_merge(s)
    assert _predicate(s, s["old_head"], top) is False


# Mutation: return True when the walk bottoms out on a non-merge commit instead of
# requiring `p1 == expected_sha`.
def test_stacked_chain_not_reaching_expected_sha_is_false(tmp_path):
    s = _build_scenario(tmp_path)
    shas = _stack_clean_merges(s, 2)
    assert _predicate(s, s["commits"][0], shas[-1]) is False


# Mutation: `range(1, CAP)` (cap off by one, low).
def test_stacked_chain_at_cap_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(gitutil, "UPDATE_BRANCH_MERGE_CHAIN_CAP", 2)
    s = _build_scenario(tmp_path)
    shas = _stack_clean_merges(s, 2)
    assert _predicate(s, s["old_head"], shas[-1]) is True


# Mutation: `range(1, CAP + 2)` (cap off by one, high) or a `while True` with no cap.
def test_stacked_chain_over_cap_is_false(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(gitutil, "UPDATE_BRANCH_MERGE_CHAIN_CAP", 2)
    s = _build_scenario(tmp_path)
    shas = _stack_clean_merges(s, 3)
    assert _predicate(s, s["old_head"], shas[-1]) is False
    assert "exceeds cap 2" in caplog.text


# Mutation: changing the constant.
def test_chain_cap_default_is_ten():
    assert gitutil.UPDATE_BRANCH_MERGE_CHAIN_CAP == 10


# Mutation: treat a non-zero rc or empty output as "skip this arm" on later iterations, or
# narrow the `except` so TimeoutExpired/OSError escapes.
@pytest.mark.parametrize("subcmd,failure", [
    ("rev-list", _R(1)),
    ("merge-base", _R(1)),
    ("merge-tree", subprocess.TimeoutExpired(cmd="git", timeout=1)),
    ("rev-parse", OSError("boom")),
    ("merge-tree", _R(0, out="")),
])
def test_predicate_mid_walk_failure_fails_closed(tmp_path, subcmd, failure):
    s = _build_scenario(tmp_path)
    shas = _stack_clean_merges(s, 2)
    assert _predicate(s, s["old_head"], shas[-1]) is True            # sanity: the chain is valid
    calls = {"n": 0}

    def run(args, cwd):
        if args[0] == subcmd:
            calls["n"] += 1
            if calls["n"] == 2:
                if isinstance(failure, BaseException):
                    raise failure
                return failure
        return gitutil._default_run_git(args, cwd)

    assert _predicate(s, s["old_head"], shas[-1], run_git=run) is False
    assert calls["n"] >= 2                             # failure really landed mid-walk


# ---------------------------------------------------------------------------
# Phase 5: Runner-level replay tests via ciwatch.watch_or_reuse
# ---------------------------------------------------------------------------


def _seed_outcome(out_dir, sha, status="success"):
    bg = BackgroundWatch(sha=sha, pr=42, worktree="", path=os.path.join(out_dir, f"ci-{sha}.json"),
                         started=time.time(), verify_head=True)
    _write_outcome(bg, status, [], "seeded")


# Happy path at the phase7 seam. Mutation: delete the Phase 3 arm ⇒ outcome.diverged is
# True and head_sha is the merge sha with exit_code -1 (the 2026-09-28 incident replayed).
def test_watch_or_reuse_rekeys_to_update_branch_merge(tmp_path):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, merge_sha)          # CI for the merge commit is green
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is False
    assert outcome.head_sha == merge_sha
    assert outcome.exit_code == 0
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == merge_sha
    # The seeded outcome for the OLD sha must not exist: CI was read under the merge sha.
    assert not os.path.exists(os.path.join(out, f"ci-{s['old_head']}.json"))


# Negative path at the same seam: an evil merge still surfaces as diverged so runner.py
# reaches _fail_closed_on_divergence(disarm=True). Mutation: drop the tree comparison
# in the predicate ⇒ diverged is False here.
def test_watch_or_reuse_evil_merge_still_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _update_branch_merge(s)
    (pathlib.Path(s["peer"]) / "a.txt").write_text("tampered\n")
    _sh("add", "a.txt", cwd=s["peer"])
    _sh("commit", "-q", "--amend", "--no-edit", cwd=s["peer"])
    _sh("push", "-q", "--force", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
    evil = _sh("rev-parse", "HEAD", cwd=s["peer"])
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, evil)               # even a green CI on the evil sha must not be adopted
    gh_cmd = _fake_gh(tmp_path, [evil])
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is True
    assert outcome.exit_code == -1
    assert outcome.head_sha == evil
    assert "diverged" in outcome.evidence
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]   # no reset on diverged


# ---------------------------------------------------------------------------
# backlog#2036: an Update-branch click between a local commit and its push
# ---------------------------------------------------------------------------

def _local_commit_past_old_head(s):
    """The harness commits locally (a fix round, a re-run Phase 2, Phase 7) and has not pushed."""
    return _commit_file(s["wt"], "fix.txt", "fix\n", "local fix")


# Mutation: drop the local_has_nothing_unpushed gate in reconcile_remote_head.
def test_update_branch_merge_with_local_commit_ahead_stays_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    local = _local_commit_past_old_head(s)
    merge_sha = _update_branch_merge(s)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    r = gitutil.reconcile_remote_head(42, s["old_head"], local, "feat", s["wt"], gh_cmd=gh_cmd)
    assert r.action == "diverged"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == local


# backlog#2161: a ciwatch reconcile must read the worktree HEAD. Mutation: watch_or_reuse
# passes sha as local_sha again, the update-branch arm adopts merge_sha, and
# sync_to_remote resets the unpushed local commit away.
def test_watch_or_reuse_keeps_unpushed_local_commit(tmp_path):
    s = _build_scenario(tmp_path)
    local = _local_commit_past_old_head(s)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, merge_sha)          # a green merge CI must not be adopted
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is True
    assert outcome.head_sha == merge_sha
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == local


# Mutation: start_background_watch passes sha as local_sha again, so the watch
# re-keys to merge_sha and the worktree HEAD moves to the merge commit.
def test_start_background_watch_keeps_unpushed_local_commit(tmp_path):
    s = _build_scenario(tmp_path)
    local = _local_commit_past_old_head(s)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    bg = ciwatch.start_background_watch(s["wt"], 42, s["old_head"], out, timeout=5,
                                        settle_tries=1, settle_wait=0,
                                        verify_head=True, gh_cmd=gh_cmd)
    try:
        assert bg is not None
        assert bg.sha == s["old_head"]      # not re-keyed to the merge commit
        assert bg.remote_sha == merge_sha
        assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == local
    finally:
        thread = getattr(bg, "thread", None) if bg is not None else None
        if thread is not None:
            bg.done.wait(timeout=10)       # the pre-fix RED run starts a watch thread


# "" from a git error must fail closed through the real reconcile. Mutation:
# watch_or_reuse passes sha as local_sha, so the helper's "" is ignored and the
# update-branch arm adopts merge_sha.
def test_watch_or_reuse_empty_local_head_stays_diverged(tmp_path, monkeypatch):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, merge_sha)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    monkeypatch.setattr(ciwatch, "_local_head", lambda wt, run_git=None: "")
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is True
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# A commit made and pushed from this worktree during the watch: local and remote agree,
# but the reviewed head never had it. Mutation: drop carries_expected in
# reconcile_remote_head, and the watch adopts the unreviewed commit as "tree-equivalent".
@pytest.mark.parametrize("rebased", [False, True], ids=["same-sha", "rebased-by-peer"])
def test_watch_or_reuse_commit_pushed_during_watch_stays_diverged(tmp_path, rebased):
    s = _build_scenario(tmp_path)
    local = remote = _local_commit_past_old_head(s)
    _sh("push", "-q", "--force", "origin", "HEAD:refs/heads/feat", cwd=s["wt"])
    if rebased:
        _sh("fetch", "-q", "origin", cwd=s["peer"])
        _sh("checkout", "-q", "-B", "feat", local, cwd=s["peer"])
        _sh("rebase", "-q", "origin/master", cwd=s["peer"])
        _sh("push", "-q", "--force", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
        remote = _sh("rev-parse", "HEAD", cwd=s["peer"])
        assert remote != local
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, remote)             # green CI on the unreviewed head must not count
    gh_cmd = _fake_gh(tmp_path, [remote])
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is True
    assert outcome.head_sha == remote
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == local


# runner.py starts the background watch, then calls watch_or_reuse with the same old sha.
# The first call already moved the worktree to the update-branch merge. Mutation: the
# update-branch arm compares local with expected_sha, and a clean master merge ends diverged.
@pytest.mark.parametrize("second_merge", [False, True], ids=["one-merge", "two-merges"])
def test_background_then_watch_or_reuse_keeps_update_branch_merge(tmp_path, second_merge):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, merge_sha)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    bg = ciwatch.start_background_watch(s["wt"], 42, s["old_head"], out, timeout=5,
                                        settle_tries=1, settle_wait=0,
                                        verify_head=True, gh_cmd=gh_cmd)
    assert bg is not None and bg.sha == merge_sha
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == merge_sha
    bg.done.wait(timeout=10)
    if second_merge:                       # another click lands between the two calls
        _advance_master(s, "m2")
        merge_sha = _update_branch_merge(s)
        gh_cmd = _fake_gh(tmp_path, [merge_sha])
    _seed_outcome(out, merge_sha)
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None,
                                     timeout=30, verify_head=True, gh_cmd=gh_cmd)
    assert outcome.diverged is False
    assert outcome.head_sha == merge_sha
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == merge_sha


# The same reviewed work rebased, with local already on the rebased head, still syncs.
# Mutation: make carries_expected only accept local_sha == expected_sha.
def test_rebased_reviewed_head_with_local_on_it_still_syncs(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _sh("rebase", "-q", "origin/master", cwd=s["peer"])
    _force_push_peer_head(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    _sh("reset", "-q", "--hard", "origin/feat", cwd=s["wt"])
    remote = _sh("rev-parse", "HEAD", cwd=s["wt"])
    assert remote != s["old_head"]
    r = gitutil.reconcile_remote_head(42, s["old_head"], remote, "feat", s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [remote]))
    assert r.action == "synced"
    assert r.remote_sha == remote


def test_local_has_nothing_unpushed(tmp_path):
    s = _build_scenario(tmp_path)
    wt, old = s["wt"], s["old_head"]
    assert gitutil.local_has_nothing_unpushed(old, old, wt)
    assert gitutil.local_has_nothing_unpushed(s["m0"], old, wt)        # local older than pushed
    local = _local_commit_past_old_head(s)
    assert not gitutil.local_has_nothing_unpushed(local, old, wt)     # local ahead
    assert not gitutil.local_has_nothing_unpushed("", old, wt)
    assert not gitutil.local_has_nothing_unpushed(local, "", wt)


def test_local_has_nothing_unpushed_git_error_is_false():
    def _boom(args, cwd):
        raise OSError("git missing")
    assert not gitutil.local_has_nothing_unpushed("a" * 40, "b" * 40, "/wt", run_git=_boom)


# Mutation: delete the local-ahead branch in runner._push_with_lease_retry. The pre-push
# reconcile then resets the worktree to the merge and the fix never reaches the remote.
def test_pre_push_keeps_local_commit_across_update_branch_click(tmp_path):
    from harness.adapters.gitad import LiveGit
    import runner
    s = _build_scenario(tmp_path)
    _local_commit_past_old_head(s)
    merge_sha = _update_branch_merge(s)
    gh_cmd = _fake_gh(tmp_path, [merge_sha])
    logs = []
    git = LiveGit(s["wt"], push_remote="origin")
    # The lost-work proof runs bin/lostwork.sh from master, which this scratch repo lacks.
    # The rebase stays real; the assertions below check the content directly.
    git.capture_lostwork_pre = lambda key: True
    git.prove_lostwork = lambda key: (True, "stub")
    pushed = runner._push_with_lease_retry(git, logs.append,
                                           "phase7", pr=42, worktree=s["wt"], gh_cmd=gh_cmd)
    remote = _sh("ls-remote", "origin", "refs/heads/feat", cwd=s["wt"]).split()[0]
    assert pushed == remote
    files = _sh("ls-tree", "-r", "--name-only", remote, cwd=s["wt"]).split()
    assert "fix.txt" in files        # the local commit reached the remote
    assert "m1.txt" in files         # and the branch still carries the master it was updated to
    assert any("pushing under the lease" in m for m in logs)


# The pre-push reconcile (#2362) was the check that refused to push over a foreign commit.
# With local commits ahead it is now skipped, so the lease path must refuse instead.
def test_pre_push_with_local_commit_ahead_still_refuses_foreign_push(tmp_path):
    from harness.adapters.gitad import LiveGit
    from harness.state import HarnessError
    import runner
    s = _build_scenario(tmp_path)
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _commit_file(s["peer"], "foreign.txt", "foreign\n", "someone else's commit")
    foreign = _force_push_peer_head(s)
    _local_commit_past_old_head(s)
    git = LiveGit(s["wt"], push_remote="origin")
    git.capture_lostwork_pre = lambda key: True
    git.prove_lostwork = lambda key: (True, "stub")
    with pytest.raises(HarnessError) as ei:
        runner._push_with_lease_retry(git, lambda m: None, "phase7", pr=42, worktree=s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [foreign]))
    assert ei.value.kind == "remote-head-diverged"
    assert _sh("ls-remote", "origin", "refs/heads/feat", cwd=s["wt"]).split()[0] == foreign


# ---------------------------------------------------------------------------
# backlog#2674: uncommitted work in the worktree must survive the adopt.
# ---------------------------------------------------------------------------

# Mutation: drop the tracked_tree_is_clean check in _adopt.
@pytest.mark.parametrize("staged", [False, True])
def test_dirty_tracked_edit_declines_adopt(tmp_path, staged):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    edited = pathlib.Path(s["wt"]) / "a.txt"
    edited.write_text("uncommitted edit\n")
    if staged:
        _sh("add", "a.txt", cwd=s["wt"])
    r = _reconcile(s, remote, tmp_path)
    assert r.action == "diverged"
    assert r.remote_sha == remote
    assert "uncommitted" in r.evidence
    assert r.error_kind == "uncommitted-edits"
    assert edited.read_text() == "uncommitted edit\n"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]
    # A later push must still lease on the old head, so it cannot overwrite the remote.
    assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]


def test_untracked_file_does_not_block_adopt(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    (pathlib.Path(s["wt"]) / "scratch.txt").write_text("untracked\n")
    assert _reconcile(s, remote, tmp_path).action == "synced"


# Mutation: sync_to_remote uses reset --hard, which overwrites the untracked file.
def test_untracked_file_colliding_with_remote_is_not_overwritten(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    local_file = pathlib.Path(s["wt"]) / "m1.txt"     # the remote head tracks m1.txt
    local_file.write_text("untracked local work\n")
    r = _reconcile(s, remote, tmp_path)
    assert (r.action, r.error_kind) == ("diverged", "uncommitted-edits")
    assert local_file.read_text() == "untracked local work\n"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]
    assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]


# git words a modified tracked file as "not uptodate"; it is still local work.
def test_sync_refused_by_modified_tracked_file_is_uncommitted_edits(tmp_path):
    s = _build_scenario(tmp_path)
    _update_branch_merge(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    changed = _sh("diff", "--name-only", "HEAD", "origin/feat", cwd=s["wt"]).splitlines()[0]
    (pathlib.Path(s["wt"]) / changed).parent.mkdir(parents=True, exist_ok=True)
    (pathlib.Path(s["wt"]) / changed).write_text("local edit\n")
    with pytest.raises(gitutil.HarnessError) as ei:
        gitutil.sync_to_remote("feat", s["wt"])
    assert ei.value.kind == "uncommitted-edits"


# Mutation: drop "would lose untracked files" from _LOCAL_WORK_REFUSALS.
def test_untracked_folder_where_remote_tracks_a_file_is_uncommitted_edits(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    local_file = pathlib.Path(s["wt"]) / "m1.txt" / "notes.txt"   # the remote tracks a file m1.txt
    local_file.parent.mkdir()
    local_file.write_text("untracked local work\n")
    r = _reconcile(s, remote, tmp_path)
    assert (r.action, r.error_kind) == ("diverged", "uncommitted-edits")
    assert local_file.read_text() == "untracked local work\n"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# With no branch checked out, git names the branch "HEAD", and origin/HEAD is origin/master.
@pytest.mark.parametrize("foreign", [False, True])
def test_detached_head_leaves_origin_master_and_the_folder_alone(tmp_path, foreign):
    s = _build_scenario(tmp_path)
    if foreign:
        _sh("fetch", "-q", "origin", cwd=s["peer"])
        _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
        _commit_file(s["peer"], "foreign.txt", "foreign\n", "someone else's commit")
        remote = _force_push_peer_head(s)
    else:
        remote = _update_branch_merge(s)
    _sh("remote", "set-head", "origin", "master", cwd=s["wt"])
    _sh("checkout", "-q", "--detach", cwd=s["wt"])

    def reconcile():
        return gitutil.reconcile_remote_head(42, s["old_head"], s["old_head"], None, s["wt"],
                                             gh_cmd=_fake_gh(tmp_path, [remote]))

    r = reconcile()
    assert r.action == "diverged"
    assert r.error_kind == ("remote-head-diverged" if foreign else "sync-failed")
    assert _sh("rev-parse", "origin/master", cwd=s["wt"]) == s["m1"]
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# Callers pass git.branch(), which is the literal "HEAD" on a detached checkout.
def test_detached_head_passed_as_branch_leaves_origin_master_alone(tmp_path):
    s = _build_scenario(tmp_path)
    _sh("fetch", "-q", "origin", cwd=s["peer"])
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=s["peer"])
    _commit_file(s["peer"], "foreign.txt", "foreign\n", "someone else's commit")
    remote = _force_push_peer_head(s)
    _sh("remote", "set-head", "origin", "master", cwd=s["wt"])
    _sh("checkout", "-q", "--detach", cwd=s["wt"])
    r = gitutil.reconcile_remote_head(42, s["old_head"], s["old_head"], "HEAD", s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [remote]))
    assert r.action == "diverged"
    assert _sh("rev-parse", "origin/master", cwd=s["wt"]) == s["m1"]
    assert _sh("rev-parse", "origin/HEAD", cwd=s["wt"]) == s["m1"]


# Nothing to sync, so uncommitted edits are not a reason to refuse.
def test_dirty_tree_already_at_remote_head_is_synced(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    _sh("reset", "-q", "--hard", "origin/feat", cwd=s["wt"])
    edited = pathlib.Path(s["wt"]) / "a.txt"
    edited.write_text("uncommitted edit\n")
    r = gitutil.reconcile_remote_head(42, s["old_head"], remote, "feat", s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [remote]))
    assert (r.action, r.remote_sha) == ("synced", remote)
    assert edited.read_text() == "uncommitted edit\n"


# A clean tree whose reset fails must not be reported as uncommitted edits.
def test_stale_index_lock_is_sync_failed_with_gits_message(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    (pathlib.Path(s["wt"]) / ".git" / "index.lock").write_text("")

    def run_git(args, cwd):
        if args[0] == "status":   # the lock must reach the reset, not the status check
            return subprocess.CompletedProcess(args, 0, "", "")
        return gitutil._default_run_git(args, cwd)

    r = _reconcile(s, remote, tmp_path, run_git=run_git)
    assert (r.action, r.error_kind) == ("diverged", "sync-failed")
    assert "index.lock" in r.evidence and "File exists" in r.evidence
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]
    assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]


# A sync that times out says nothing about the remote head, so it must not be
# reported as a divergence, which advises `git reset --hard` (backlog#2780).
@pytest.mark.parametrize("command", ["fetch", "reset"])
@pytest.mark.parametrize("exc,says", [
    (subprocess.TimeoutExpired(["git", "reset", "--keep", "origin/feat"], 120),
     "git did not finish within 120 seconds"),
    (OSError("boom"), "boom"),
])
def test_sync_timeout_or_oserror_is_sync_failed(tmp_path, command, exc, says):
    def run_git(args, cwd):
        if args[0] == command:
            raise exc
        return subprocess.CompletedProcess(args, 0, "", "")

    with pytest.raises(HarnessError) as ei:
        gitutil.sync_to_remote("feat", str(tmp_path), run_git=run_git)
    assert ei.value.kind == "sync-failed"
    # The owner reads this text, so it names the cause and never the command.
    assert "could not update to origin/feat: " + says in str(ei.value)
    assert "--keep" not in str(ei.value) and "'git'" not in str(ei.value)


# An unread HEAD must not come back as "" (synced, or push disabled) (backlog#2803).
@pytest.mark.parametrize("rc,out,err,says", [
    (128, "", "fatal: bad object HEAD\nhint: advice\n", "fatal: bad object HEAD"),
    (128, "", "", "git exited 128"),
    (128, "HEAD\n", "", "git exited 128"),
    (0, " \n", "", "git printed no commit id"),
])
def test_sync_unreadable_head_is_sync_failed(tmp_path, rc, out, err, says):
    def run_git(args, cwd):
        if args[0] == "rev-parse":
            return subprocess.CompletedProcess(args, rc, out, err)
        return subprocess.CompletedProcess(args, 0, "", "")

    with pytest.raises(HarnessError) as ei:
        gitutil.sync_to_remote("feat", str(tmp_path), run_git=run_git)
    assert ei.value.kind == "sync-failed"
    assert str(ei.value) == ("sync-failed: could not update to origin/feat: "
                             "could not read HEAD after the update: " + says)


# Mutation: treat a failed `git status` as a clean tree.
@pytest.mark.parametrize("failure", ["rc", "timeout", "oserror"])
def test_git_status_failure_declines_adopt(tmp_path, failure):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)

    def run_git(args, cwd):
        if args[0] == "status":
            if failure == "timeout":
                raise subprocess.TimeoutExpired(args, 1)
            if failure == "oserror":
                raise OSError("boom")
            return subprocess.CompletedProcess(args, 128, "", "fatal")
        return gitutil._default_run_git(args, cwd)

    r = gitutil.reconcile_remote_head(42, s["old_head"], s["old_head"], "feat", s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [remote]), run_git=run_git)
    assert r.action == "diverged"
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# A failed `git status` is not a divergence, so it must not get the reset advice.
def test_failed_git_status_declines_as_uncommitted_edits(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)

    def run_git(args, cwd):
        if args[0] == "status":
            return subprocess.CompletedProcess(args, 128, "", "fatal: index file corrupt")
        return gitutil._default_run_git(args, cwd)

    r = _reconcile(s, remote, tmp_path, run_git=run_git)
    assert (r.action, r.error_kind) == ("diverged", "uncommitted-edits")


# The kind survives each route from Reconcile to the raised error.
def test_dirty_tree_kind_reaches_raise_log_and_ci_outcome(tmp_path, monkeypatch):
    why = "remote head moved; not synced: tracked files have uncommitted edits"
    declined = gitutil.Reconcile("diverged", "b" * 40, why, error_kind="uncommitted-edits")
    monkeypatch.setattr(gitutil, "reconcile_remote_head", lambda *a, **k: declined)
    bg = ciwatch.start_background_watch(str(tmp_path), 7, "a" * 40, str(tmp_path),
                                        verify_head=True)
    assert (bg.status, bg.error_kind) == ("diverged", "uncommitted-edits")
    out = ciwatch.watch_or_reuse(str(tmp_path), 7, "a" * 40, str(tmp_path), None,
                                 verify_head=True)
    assert (out.diverged, out.error_kind) == (True, "uncommitted-edits")
    logs = []
    with pytest.raises(HarnessError) as ei:
        runner._fail_closed_on_divergence(None, logs.append, None, "phase7", why,
                                          disarm=False, kind=out.error_kind)
    assert ei.value.kind == "uncommitted-edits"
    assert "remote-head-diverged" not in logs[0]

    logs.clear()
    with pytest.raises(HarnessError) as ei:
        runner._fail_closed_on_phase2_watch(logs.append, bg, "a" * 40)
    assert ei.value.kind == "uncommitted-edits"
    assert logs == [f"phase2: ERROR {why}; failing closed"]


# The owner reads the stage from the error text, so every kind must name the phase.
@pytest.mark.parametrize("kind", gitutil.REMOTE_HEAD_KINDS)
def test_phase2_watch_error_names_the_phase(tmp_path, kind):
    bg = BackgroundWatch(sha="a" * 40, pr=7, worktree=str(tmp_path), path="", started=0.0,
                         remote_sha="b" * 40, error_kind=kind, evidence="remote head moved")
    with pytest.raises(HarnessError) as ei:
        runner._fail_closed_on_phase2_watch(lambda m: None, bg, "a" * 40)
    assert ei.value.kind == kind
    res = runner.RunResult(terminal=runner.TerminalState.FAILED)
    res.slug, res.error_kind, res.error = "feat", kind, str(ei.value)
    assert runner._stage_of(res) == "phase2"
    assert "Stopped during: phase2" in runner.human_block(res, 3, "/w", "/l")
    assert " at phase2" in runner.verdict_line(res, 3, "")


# An armed PR must not stay armed when the pre-arm sync is refused: the remote head
# may hold a merged stacked child this run never reviewed.
@pytest.mark.parametrize("kind,disarms", [("uncommitted-edits", [7]), ("sync-failed", [7]),
                                          ("remote-head-diverged", []),
                                          ("unchecked-remote-head", [])])
def test_refused_sync_before_arm_disarms(monkeypatch, kind, disarms):
    monkeypatch.setattr(gitutil, "reconcile_remote_head", lambda *a, **k: gitutil.Reconcile(
        "diverged", "b" * 40, "remote head moved", error_kind=kind))
    monkeypatch.setattr(ciwatch, "reap_background_watch", lambda bg: None)

    class Git:
        def head(self): return "a" * 40
        def branch(self): return "feat"

    class Gh:
        calls = []
        def pr_disable_auto_merge(self, pr): self.calls.append(pr)

    Gh.calls = []
    with pytest.raises(HarnessError) as ei:
        runner._reconcile_before_arm(Git(), lambda m: None, Gh(), "/w", 7, "a" * 40, None, "/o")
    assert ei.value.kind == kind
    assert Gh.calls == disarms


# reconcile_remote_head promises a verdict; a raw exception skips the caller's disarm.
@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("git", 1), OSError("boom")])
def test_dirty_tree_with_unreadable_head_declines(tmp_path, exc):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    (pathlib.Path(s["wt"]) / "a.txt").write_text("uncommitted edit\n")

    def run_git(args, cwd):
        if args == ["rev-parse", "HEAD"]:
            raise exc
        return gitutil._default_run_git(args, cwd)

    r = _reconcile(s, remote, tmp_path, run_git=run_git)
    assert (r.action, r.error_kind) == ("diverged", "uncommitted-edits")


# A branch name git could not read once is not asked for again: the second answer
# can be "HEAD", which would reset the folder to origin/master.
def test_unreadable_branch_name_is_sync_failed(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_merge(s)
    _sh("remote", "set-head", "origin", "master", cwd=s["wt"])
    _sh("checkout", "-q", "--detach", cwd=s["wt"])
    asked = []

    def run_git(args, cwd):
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            asked.append(1)
            if len(asked) == 1:
                raise subprocess.TimeoutExpired("git", 1)
        return gitutil._default_run_git(args, cwd)

    r = gitutil.reconcile_remote_head(42, s["old_head"], s["old_head"], None, s["wt"],
                                      gh_cmd=_fake_gh(tmp_path, [remote]), run_git=run_git)
    assert (r.action, r.error_kind) == ("diverged", "sync-failed")
    assert _sh("rev-parse", "HEAD", cwd=s["wt"]) == s["old_head"]


# backlog#2676. Mutation: drop the `new_sha != remote` check in _adopt.
def test_push_between_check_and_sync_is_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    checked = _update_branch_merge(s)
    pushed = []

    def run_git(args, cwd):
        if args[0] == "status":   # every check has passed and the sync has not fetched yet
            pushed.append(_commit_file(s["peer"], "late.txt", "late\n", "unchecked"))
            _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["peer"])
        return gitutil._default_run_git(args, cwd)

    r = _reconcile(s, checked, tmp_path, run_git=run_git)
    assert (r.action, r.error_kind, r.remote_sha) == ("diverged", "unchecked-remote-head", checked)
    # The owner's command must list the push. HEAD..origin/feat would be empty.
    cmd = runner._unchecked_log_cmd(r.evidence)
    assert "unchecked" in _sh(*cmd.split()[1:], cwd=s["wt"])
    assert checked[:8] in r.evidence and pushed[0][:8] in r.evidence
    assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]
